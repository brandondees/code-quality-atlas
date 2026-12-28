# SPDX-License-Identifier: MIT
"""Lifecycle telemetry: one structured event per step of a review or probe.

Every event is kept in memory for the summary table that the draft and
`probe-runner` print, up to 500 events, and goes to one `EventSink` (a
JSONL file in live use, nothing in tests). Past that cap the oldest
in-memory events are dropped. An event recorded after the sink has
closed stays in memory only. Field values are numbers,
booleans or labels the controller chose. Free text (error messages, which
can quote URLs or runner output) goes through `scrub`, the controller's
redactor, before any sink sees it, so no event carries a credential; a
sink cannot be attached without one.

`span` times one step. A `BoundaryError` raised inside it is re-raised as
the same object, its message prefixed with the phase, the step, how long
the step took and how far into the run it failed, so no failure surfaces
as a bare "The read operation timed out". The innermost span labels the
error; any enclosing span records its own event but keeps that label.
Raising the same object again later labels it afresh, never stacking
labels.

An optional second sink, `mirror`, receives every event the primary one
does, unchanged -- the setup spans the trace exports are fed from the
same events the JSONL file holds, never from a parallel record.
"""

from __future__ import annotations

import itertools
import json
import os
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, Self, TextIO

from atlas_reviewer.ledger import make_private_dirs
from atlas_reviewer.ports import BoundaryError, Clock
from atlas_reviewer.redact import redact

FieldValue = str | int | float | bool | None
Fields = Mapping[str, FieldValue]
OK, ERROR = "ok", "error"
_LABELLED_AT = "atlas_step_labelled_at"
_UNLABELLED = "atlas_step_unlabelled"
_STEP = "atlas_step_name"
_SPAN_SEQUENCE = itertools.count()


@dataclass(frozen=True)
class Event:
    seq: int
    phase: str
    step: str
    status: str
    start_s: float
    duration_s: float
    fields: Fields = field(default_factory=dict)
    error: str = ""
    at: str = ""
    """When it was recorded, in UTC as RFC 3339. `seq` and `start_s` start
    again in every process, and the service's processes share one file."""

    def as_json(self) -> dict[str, FieldValue]:
        head: dict[str, FieldValue] = {
            "seq": self.seq,
            "phase": self.phase,
            "step": self.step,
            "status": self.status,
            "start_s": self.start_s,
            "duration_s": self.duration_s,
            **({"at": self.at} if self.at else {}),
        }
        return {**head, **self.fields, **({"error": self.error} if self.error else {})}


class EventSink(Protocol):
    def emit(self, event: Event) -> None: ...


class NullSink:
    def emit(self, event: Event) -> None:
        return None


class JsonlSink:
    """Appends one JSON object per line through one descriptor, held from
    entering the sink as a context manager until it exits, and flushes
    each line, so a crashed or killed run still leaves every event up to
    the crash on disk. Holding the descriptor means a file deleted
    mid-run is never recreated outside its claim. A file it creates is
    0600, and each directory it creates 0700."""

    def __init__(self, path: Path, *, max_bytes: int | None = None) -> None:
        self.path = path
        self._max_bytes = max_bytes
        self._out: TextIO | None = None
        self._entered = False
        self._closed = False
        self._lock = threading.Lock()

    def __enter__(self) -> Self:
        self._out = self._open()
        self._entered = True
        return self

    def _open(self) -> TextIO:
        make_private_dirs(self.path.parent)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        return os.fdopen(fd, "a", encoding="utf-8")

    def __exit__(self, *_exc: object) -> None:
        # The same lock as `emit`: the runner watchdog can still be
        # writing when the CLI leaves this sink, and a close landing
        # mid-write would raise on that thread.
        with self._lock:
            if self._out is not None:
                self._out.close()
                self._out = None
            self._closed = True

    def emit(self, event: Event) -> None:
        with self._lock:
            if self._out is None:
                # Closed, not merely unopened. `runner.py` returns from the
                # final destroy while the watchdog may still be inside
                # delete; that late record is dropped, not raised.
                if self._closed:
                    return
                if not self._entered:
                    raise RuntimeError(f"telemetry sink {self.path} is not open")
                # A rotation failed part-way: the event it was for raised,
                # and this one opens the file again (issue #1414).
                self._out = self._open()
            if self._max_bytes is not None and self._out.tell() >= self._max_bytes:
                self._rotate()
            assert self._out is not None
            self._out.write(json.dumps(event.as_json()) + "\n")
            self._out.flush()

    def _rotate(self) -> None:
        """Called with the sink lock held. Keeps one previous file."""
        if self._out is not None:
            # Forgotten before the close, which can raise and still leave
            # the file closed.
            out, self._out = self._out, None
            out.close()
        backup = self.path.with_name(self.path.name + ".1")
        if backup.exists():
            backup.unlink()
        if self.path.exists():
            os.replace(self.path, backup)
        self._out = self._open()


def _redact_shapes(text: str) -> str:
    return redact(text).text


def failure_evidence(exc: BaseException) -> Fields:
    """The request evidence a failed call carries, as the fields one event
    records it with: the endpoint, the HTTP status when a response arrived
    (a streamed failure's own `response_status` when the adapter had not
    already set one), and the request id that response named. Empty for a
    failure that names none of these -- the ordinary model- or GitHub-side
    boundary error, which records nothing new. The status is recorded as
    `http_status`, because an event's own `status` is ok/error and the
    event's fields overwrite its head in the JSON line."""
    fields: dict[str, FieldValue] = {}
    endpoint = getattr(exc, "endpoint", "")
    if endpoint:
        fields["endpoint"] = str(endpoint)
    status = getattr(exc, "http_status", None)
    if status is None:
        status = getattr(exc, "response_status", None)
    if status is not None:
        fields["http_status"] = status
    request_id = getattr(exc, "request_id", "")
    if request_id:
        fields["request_id"] = str(request_id)
    return fields


def _stderr_failure_line(
    scrub: Callable[[str], str], phase: str, step: str, exc: BoundaryError
) -> None:
    """One scrubbed stderr line per Sprites-shaped failure (the adapter
    named its endpoint), so an operator tailing logs -- or a service
    capturing its review child's stderr -- sees the endpoint, status,
    request id and error as it happens, not only in the events file."""
    fields = failure_evidence(exc)
    if not fields:
        return
    parts = [
        f"{key}={fields[key]}"
        for key in ("endpoint", "http_status", "request_id")
        if key in fields
    ]
    line = f"atlas-sprites: {phase} / {step} failed: " + " ".join(parts)
    error = str(exc)
    if error:
        line += f" error={scrub(error)}"
    try:
        print(scrub(line), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass  # a closed stderr is not a review failure


def _rfc3339(moment: datetime) -> str:
    utc = moment.astimezone(UTC).isoformat(timespec="milliseconds")
    return utc.replace("+00:00", "Z")


def _no_fields(_result: object) -> Fields:
    return {}


class Telemetry:
    """Thread-safe: the runner watchdog destroys from its own thread.

    Writing events anywhere needs `scrub`, the controller's redactor bound
    to its own credentials. Without a sink, events stay in memory and are
    still scrubbed of secret-shaped values by pattern."""

    def __init__(
        self,
        clock: Clock,
        sink: EventSink | None = None,
        scrub: Callable[[str], str] | None = None,
        max_kept: int = 500,
        mirror: EventSink | None = None,
    ) -> None:
        if (sink is not None or mirror is not None) and scrub is None:
            raise TypeError(
                "a telemetry sink needs scrub, the controller's redactor bound "
                "to its credentials"
            )
        self._clock = clock
        self._sink = sink or NullSink()
        self._scrub = scrub or _redact_shapes
        self._mirror = mirror
        self._start = clock.monotonic()
        self._events: list[Event] = []
        self._seq = 0
        # The in-memory list feeds the draft summary. A long-lived process
        # keeps only the newest events; the sink has the rest.
        self._max_kept = max_kept
        self._lock = threading.Lock()

    @property
    def sink(self) -> EventSink:
        return self._sink

    @property
    def mirror(self) -> EventSink | None:
        return self._mirror

    @property
    def events(self) -> tuple[Event, ...]:
        with self._lock:
            return tuple(self._events)

    def elapsed(self) -> float:
        return self._clock.monotonic() - self._start

    def scrub(self, text: str) -> str:
        """The same redaction events get, for text leaving by another way
        (a runner report's note)."""
        return self._scrub(text)

    def record(
        self,
        phase: str,
        step: str,
        fields: Fields | None = None,
        *,
        status: str = OK,
        start_s: float | None = None,
        error: str = "",
    ) -> Event:
        start = self.elapsed() if start_s is None else start_s
        duration = max(self.elapsed() - start, 0.0)
        clean = {k: self._clean(v) for k, v in (fields or {}).items()}
        with self._lock:
            self._seq += 1
            event = Event(
                self._seq,
                phase,
                step,
                status,
                round(start, 3),
                round(duration, 3),
                clean,
                self._scrub(error),
                _rfc3339(self._clock.now()),
            )
            self._events.append(event)
            if len(self._events) > self._max_kept:
                del self._events[: len(self._events) - self._max_kept]
            self._sink.emit(event)
            if self._mirror is not None:
                self._mirror.emit(event)
        return event

    def span[T](
        self,
        phase: str,
        step: str,
        fn: Callable[[], T],
        fields: Fields | None = None,
        after: Callable[[T], Fields] = _no_fields,
    ) -> T:
        start = self.elapsed()
        result = self._recording_failure(phase, step, fn, fields, start)
        self.record(phase, step, {**(fields or {}), **after(result)}, start_s=start)
        return result

    def _clean(self, value: FieldValue) -> FieldValue:
        return self._scrub(value) if isinstance(value, str) else value

    def span_quiet[T](
        self,
        phase: str,
        step: str,
        fn: Callable[[], T],
        fields: Fields | None = None,
    ) -> T:
        """Like `span`, but a success is not recorded: a detached run's
        steady-state poll is not an event, or a long command's polls
        would drown the summary the draft prints. A failure is recorded
        exactly as `span` records one, evidence and stderr line
        included."""
        return self._recording_failure(phase, step, fn, fields, self.elapsed())

    def _recording_failure[T](
        self,
        phase: str,
        step: str,
        fn: Callable[[], T],
        fields: Fields | None,
        start: float,
    ) -> T:
        """Return `fn()`. If it raises, record the error event and re-raise;
        only a `BoundaryError` is labelled with the phase and step."""
        opened = next(_SPAN_SEQUENCE)
        try:
            return fn()
        except BoundaryError as exc:
            _label(exc, phase, step, start, self.elapsed(), opened)
            evidence = failure_evidence(exc)
            self.record(
                phase,
                step,
                {**(fields or {}), **evidence},
                status=ERROR,
                start_s=start,
                error=str(exc),
            )
            if evidence:
                _stderr_failure_line(self._scrub, phase, step, exc)
            raise
        except Exception as exc:
            self.record(
                phase, step, fields, status=ERROR, start_s=start,
                error=f"{type(exc).__name__}: {exc}",
            )  # fmt: skip
            raise


def _label(
    exc: BoundaryError, phase: str, step: str, start: float, now: float, opened: int
) -> None:
    """Relabels `exc` itself rather than building a copy: a copy loses the
    attributes a subclass promises (`StreamTimeoutError.received`) and
    cannot be built at all when its constructor needs more arguments.

    A label added after this span opened came from a span nested in it, so
    the innermost label stands. One added before it opened is from an
    earlier raise of the same object (a fake or caching adapter), so this
    span relabels it, from the message as first raised."""
    labelled_at = getattr(exc, _LABELLED_AT, None)
    if labelled_at is not None and labelled_at > opened:
        return
    if labelled_at is None:
        setattr(exc, _UNLABELLED, str(exc))
    prefix = (
        f"{phase} / {step} failed after {now - start:.1f}s ({now:.1f}s into the run): "
    )
    exc.args = (f"{prefix}{getattr(exc, _UNLABELLED)}",)
    setattr(exc, _STEP, f"{phase} / {step}")
    setattr(exc, _LABELLED_AT, next(_SPAN_SEQUENCE))


def failure_step(exc: BaseException) -> str:
    """The `phase / step` of the span that labelled `exc`, or empty when
    no span did. Both halves are the controller's own span names, never
    the error's text."""
    step = getattr(exc, _STEP, "")
    return step if isinstance(step, str) else ""


SUMMARY_HEADERS = (
    "#",
    "Phase",
    "Step",
    "Status",
    "Start (s)",
    "Duration (s)",
    "Detail",
)


def summary_rows(events: tuple[Event, ...]) -> tuple[tuple[str, ...], ...]:
    return tuple(
        (
            str(e.seq),
            e.phase,
            e.step,
            e.status.upper() if e.status == ERROR else e.status,
            f"{e.start_s:.1f}",
            f"{e.duration_s:.1f}",
            _detail(e),
        )
        for e in events
    )


def _detail(event: Event) -> str:
    pairs = "; ".join(f"{k}={v}" for k, v in event.fields.items())
    return "; ".join(part for part in (pairs, event.error) if part)
