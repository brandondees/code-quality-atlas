# SPDX-License-Identifier: MIT
"""The intake inbox: a verified delivery is kept on the volume before it
is answered, and admitted afterwards by one intake thread.

The webhook handler used to admit a delivery inside GitHub's 10-second
window: its GitHub reads (the repo's ``REVIEW.md``, a comment's pull
request head) had to finish under an 8-second budget, and a read that
overran it ignored the request. On 2026-12-10 two concurrent reviews
starved the handler's CPU, a `/atlas review` comment's head read
overran, and the request was lost (plan
``docs/plans/2026-12-11-demand-scaled-review-workers.md``, slice 1).

With the inbox, the handler checks only what needs no read -- the route,
the body size and the signature -- writes the delivery to its own file
under ``<state>/inbox`` (mode 0600, fsynced, renamed into place), and
answers 202. ``IntakeLoop`` then admits each entry with the same
``handle_delivery`` logic, under a longer read budget, and retries an
entry whose outcome was a failed read or a full queue. An entry is
deleted only once it has a final outcome, so a restart replays what was
accepted and not yet admitted. Admission is idempotent per head (the
queue's dedupe), so a replay of an entry that was admitted just before a
crash is a duplicate, not a second review.

The inbox holds at most ``MAX_ENTRIES`` deliveries. Past that, the
handler answers 503, which GitHub records as a failed delivery.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from atlas_reviewer.ledger import make_private_dirs

MAX_ENTRIES = 1000
# Retry delays for an entry whose outcome is retryable, in seconds. After
# the last one the entry is dropped with its last outcome logged. The
# total, about 34 minutes, outlasts a burst of reviews holding the CPU.
RETRY_DELAYS_S = (30.0, 120.0, 600.0, 1200.0)
# The only request headers admission reads. Nothing else is kept.
KEPT_HEADERS = ("X-GitHub-Event", "X-GitHub-Delivery", "X-Hub-Signature-256")
_NAME = re.compile(r"\A[0-9]{20}-[0-9a-zA-Z-]{0,64}\.json\Z")
_SAFE_ID = re.compile(r"[^0-9a-zA-Z-]")


@dataclass(frozen=True)
class Entry:
    """One stored delivery. ``name`` sorts in arrival order."""

    name: str
    headers: dict[str, str]
    body: bytes
    attempts: int = 0
    retry_at: float = 0.0


@dataclass(frozen=True)
class Outcome:
    """What admitting an entry came to: ``retry`` keeps the entry for a
    later attempt; ``line`` is the log line for this attempt."""

    retry: bool
    line: str


class InboxError(OSError):
    """The inbox cannot be written: the delivery is not kept."""


class Inbox:
    def __init__(self, directory: Path, *, max_entries: int = MAX_ENTRIES) -> None:
        self._dir = directory
        self._max = max_entries
        self._lock = threading.Lock()
        self._seq = 0
        self.arrived = threading.Event()

    @property
    def directory(self) -> Path:
        return self._dir

    def put(self, headers: Mapping[str, str], body: bytes) -> bool:
        """Keep one verified delivery. False when the inbox is full.
        Raises ``InboxError`` when it cannot be written."""
        kept = {
            name: value
            for name in KEPT_HEADERS
            if (value := _header(headers, name)) is not None
        }
        delivery = _SAFE_ID.sub("", kept.get("X-GitHub-Delivery", ""))[:64]
        with self._lock:
            try:
                make_private_dirs(self._dir)
                if len(self._names()) >= self._max:
                    return False
                stamp = max(time.time_ns(), self._seq + 1)
                self._seq = stamp
                name = f"{stamp:020d}-{delivery}.json"
                _write(
                    self._dir / name,
                    {
                        "headers": kept,
                        "body": base64.b64encode(body).decode("ascii"),
                        "attempts": 0,
                        "retry_at": 0.0,
                    },
                )
            except OSError as exc:
                raise InboxError(str(exc)) from exc
        self.arrived.set()
        return True

    def entries(self) -> list[Entry]:
        """Every readable entry, oldest first. An unreadable file is
        renamed aside (``.bad``) so it is not retried forever."""
        out: list[Entry] = []
        with self._lock:
            names = self._names()
        for name in names:
            path = self._dir / name
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                headers = raw["headers"]
                if not isinstance(headers, dict) or not all(
                    isinstance(k, str) and isinstance(v, str)
                    for k, v in headers.items()
                ):
                    raise TypeError("headers")
                attempts = raw["attempts"]
                retry_at = raw["retry_at"]
                if (
                    isinstance(attempts, bool)
                    or not isinstance(attempts, int)
                    or attempts < 0
                ):
                    raise TypeError("attempts")
                if isinstance(retry_at, bool) or not isinstance(retry_at, (int, float)):
                    raise TypeError("retry_at")
                body = base64.b64decode(raw["body"], validate=True)
            except FileNotFoundError:
                continue
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                binascii.Error,
            ):
                self._set_aside(path)
                continue
            out.append(Entry(name, headers, body, attempts, float(retry_at)))
        return out

    def done(self, entry: Entry) -> None:
        with self._lock:
            try:
                (self._dir / entry.name).unlink()
            except FileNotFoundError:
                pass

    def again(self, entry: Entry, retry_at: float) -> Entry:
        """Record one more attempt and when the next is due."""
        updated = Entry(
            entry.name, entry.headers, entry.body, entry.attempts + 1, retry_at
        )
        with self._lock:
            _write(
                self._dir / entry.name,
                {
                    "headers": updated.headers,
                    "body": base64.b64encode(updated.body).decode("ascii"),
                    "attempts": updated.attempts,
                    "retry_at": updated.retry_at,
                },
            )
        return updated

    def __len__(self) -> int:
        with self._lock:
            return len(self._names())

    def _names(self) -> list[str]:
        try:
            return sorted(name for name in os.listdir(self._dir) if _NAME.match(name))
        except FileNotFoundError:
            return []

    def _set_aside(self, path: Path) -> None:
        with self._lock:
            try:
                os.replace(path, path.with_name(path.name + ".bad"))
            except OSError:
                pass


Admit = Callable[[Entry], Outcome]


class IntakeLoop:
    """One thread that admits inbox entries in arrival order.

    ``admit`` returns the entry's outcome. A retryable outcome is
    rescheduled after ``RETRY_DELAYS_S[attempt]``; past the last delay,
    or on a final outcome, the entry is deleted. ``admit`` raising is a
    retryable outcome too: the entry stays, so a bug cannot drop a
    request it was in the middle of admitting."""

    def __init__(
        self,
        inbox: Inbox,
        admit: Admit,
        log: Callable[[str], None],
        *,
        clock: Callable[[], float] = time.time,
        delays: tuple[float, ...] = RETRY_DELAYS_S,
        idle_s: float = 30.0,
    ) -> None:
        self._inbox = inbox
        self._admit = admit
        self._log = log
        self._clock = clock
        self._delays = delays
        self._idle_s = idle_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="atlas-intake", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._inbox.arrived.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def run_once(self) -> float | None:
        """Admit every due entry once. Returns the seconds until the
        next retry is due, or None when nothing waits."""
        next_due: float | None = None
        for entry in self._inbox.entries():
            if self._stop.is_set():
                break
            now = self._clock()
            if entry.retry_at > now:
                wait = entry.retry_at - now
                next_due = wait if next_due is None else min(next_due, wait)
                continue
            try:
                outcome = self._admit(entry)
            except Exception as exc:  # noqa: BLE001 -- keep the entry; never drop on a bug
                outcome = Outcome(
                    True,
                    f"atlas-reviewer: intake error {type(exc).__name__}: {exc}",
                )
            self._log(outcome.line)
            if outcome.retry and entry.attempts < len(self._delays):
                delay = self._delays[entry.attempts]
                try:
                    self._inbox.again(entry, self._clock() + delay)
                except OSError as exc:
                    self._log(f"atlas-reviewer: intake could not reschedule: {exc}")
                    continue
                self._log(
                    "atlas-reviewer: intake will retry"
                    f" {entry.name} in {delay:.0f}s"
                    f" (attempt {entry.attempts + 2} of {len(self._delays) + 1})"
                )
                next_due = delay if next_due is None else min(next_due, delay)
                continue
            if outcome.retry:
                self._log(
                    f"atlas-reviewer: intake gave up on {entry.name}"
                    f" after {entry.attempts + 1} attempts"
                )
            self._inbox.done(entry)
        return next_due

    def _run(self) -> None:
        while not self._stop.is_set():
            self._inbox.arrived.clear()
            try:
                wait = self.run_once()
            except Exception as exc:  # noqa: BLE001 -- the loop must outlive one bad pass
                self._log(f"atlas-reviewer: intake pass failed: {exc}")
                wait = self._idle_s
            if self._stop.is_set():
                break
            self._inbox.arrived.wait(
                self._idle_s if wait is None else min(wait, self._idle_s)
            )


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def _write(path: Path, payload: dict[str, object]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    dir_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)
