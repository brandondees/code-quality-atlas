# SPDX-License-Identifier: MIT
"""Review runs handed to worker Machines through Postgres (D1230, plan
§7.5 slice 3).

With ``ATLAS_REVIEW_DISPATCH=postgres`` the coordinator's worker threads
do not start the review child themselves. :class:`RemoteRunner` -- the
same ``(event, cancel) -> ReviewRun`` callable ``make_runner`` returns --
writes one ``atlas_runs`` row for the review and waits on it, and a
worker process (``atlas-reviewer worker``, :func:`serve_worker`) claims
the row, runs the ordinary review child through ``make_runner`` on its
own disk, and writes the result back. Everything after the run -- the
queue, the spend, the post -- stays on the coordinator, unchanged.

The coordinator reads more of a run than its result: the head-change
decision reads the child's progress while it runs, the post reads the
draft, the spend backfill reads the progress of a crashed attempt, and
the Sprite ledger is carried off the run directory when it is dropped.
So the worker streams the run's files back as appended chunks while the
child runs (``atlas_run_chunks``), and the coordinator writes them into
its own run directory as they arrive. Its run directory stays the
faithful record every reader already uses, and a runner a worker could
not verify gone reaches the coordinator's ledger through the same
``carry_runner_ledger`` path as a local run -- even when the worker's
Machine is gone, since the chunk landed before the run ended.

A claim is a lease. The worker renews it while the child runs; a lease
that lapses (the worker's Machine died) ends the review as failed on the
coordinator, as a crashed child does today. It is not handed to a second
worker: a second run would create a second set of Sprites and pay for
the review twice, and the queue's own failure handling already decides
what happens to a failed head. A coordinator that starts abandons every
run a previous process left open, because its queue re-runs those jobs.

Not yet here (plan §7.5): the per-job token endpoint, so a worker that
holds no GitHub App key can still read the pull request, and the tenant
and funding credentials it would carry. Until then a worker mints its
read token from its own environment, and the coordinator refuses this
dispatch mode when a funding selector or the installation store is
configured (`service.py`).

The rows hold the event, the round log and the run files, which is what
the coordinator's volume holds for a local run: the child's stderr is
not scrubbed on either. The connection string is never logged.
"""

from __future__ import annotations

import contextvars
import dataclasses
import itertools
import json
import math
import os
import shutil
import signal
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from atlas_reviewer import service_status
from atlas_reviewer.domain import InvalidEventError, PrEvent
from atlas_reviewer.funding import active_choice
from atlas_reviewer.ledger import RUNNER_LEDGER, make_private_dirs
from atlas_reviewer.service_jobinputs import (
    COORDINATOR_URL_ENV,
    JobInputs,
    JobInputsError,
    JobRegistry,
    Resolver,
    fetch_inputs,
)
from atlas_reviewer.service_pg import (
    DATABASE_URL_ENV,
    Connect,
    _close_quietly,
    _Connection,
    _Cursor,
    _open_migrated,
    _transaction,
)
from atlas_reviewer.service_run import (
    CHILD_SETTINGS,
    MODEL_KEY_ENV,
    ReviewReport,
    ReviewRun,
    RunConfig,
    RunSecrets,
    RunTrace,
    make_runner,
    round_log_path,
    run_dir,
    service_deadline,
    service_mode,
)
from atlas_reviewer.service_status import (
    DEADLINE,
    INTERNAL_ERROR,
    SUPERSEDED,
    reason_class,
)

DISPATCH_ENV = "ATLAS_REVIEW_DISPATCH"
DISPATCHES = ("local", "postgres")

QUEUED = "queued"
CLAIMED = "claimed"
DONE = "done"
ABANDONED = "abandoned"

# A worker renews its lease every RENEW_S; a lease lapses LEASE_S after
# the last renewal, so a worker can miss five renewals (a Developer
# cluster waking, a slow network) before its run is given up.
LEASE_S = 90.0
RENEW_S = 15.0
# How often a waiting coordinator thread reads its run's row.
POLL_S = 2.0
# How long a worker with nothing to claim keeps polling before it exits
# and its Machine stops (plan §7.3).
IDLE_EXIT_S = 60.0
# How long a worker keeps trying when every claim fails (the database is
# unreachable) before it gives up with a failure exit. A failed claim is
# not an empty queue, so it never counts toward IDLE_EXIT_S.
CLAIM_FAIL_EXIT_S = 300.0
# How often a worker looks at the run's Sprite ledger between renewals.
# The child records a Sprite's name before it creates it; a new record
# is sent within this long rather than at the next renewal, so a worker
# that dies right after a create has most likely already sent it.
LEDGER_CHECK_S = 1.0
# How long after a failed renewal the next one goes. Waiting RENEW_S again
# could let the lease lapse after the store is back.
RENEW_RETRY_S = 5.0
# How long a queued run may wait for a worker, with no worker busy, before
# the coordinator gives it up, on top of the review's own deadline.
CLAIM_WAIT_S = 600.0
# How long a queued run may wait in all, while the workers are busy with
# other runs. Without it a run could hold one of the service's review
# threads for as long as reviews keep coming.
QUEUE_WAIT_S = 6 * 3600.0
# The fewest times the coordinator tries a store call before it gives its
# run up. Outside a cancel it also keeps trying for LEASE_S: until then the
# worker holds the run and goes on with it.
RETRY_ATTEMPTS = 5
# How often a worker tries to hand in a finished review. The waits between
# (2, 4 and then RENEW_RETRY_S each) cover LEASE_S, and none is long
# enough for the lease to lapse with the store back.
FINISH_ATTEMPTS = 20
# The most of one file a single renewal carries; the rest goes with the
# next one, so a large events file cannot make one row huge.
CHUNK_BYTES = 512 * 1024
# Chunks one poll reads at most.
POLL_CHUNKS = 200

ROUND_LOG = "@round-log"
# Which lenses of the head are finished, and with what (`attestation`).
LENS_LEDGER = "state/attestation.ledger"
# The largest one a claim carries. A run without it only pays again for the
# lenses in it, and a row has to stay small enough to send.
LENS_LEDGER_BYTES = 16 * 1024 * 1024
# The run files the worker streams back, relative to the run directory.
# An APPEND file keeps what the coordinator's copy already held from an
# earlier attempt of the same head (the events trail, stderr and the
# ledger are append-only there too); a REPLACE file is the worker's
# whole file. The round log and the lens ledger are replaced because the
# claim hands the worker the coordinator's copy to go on from.
APPEND_FILES = ("events.jsonl", "stderr.txt", f"state/{RUNNER_LEDGER}")
REPLACE_FILES = ("draft.md", "events.jsonl.1", ROUND_LOG, LENS_LEDGER)
RUN_FILES = APPEND_FILES + REPLACE_FILES

WORKER_STOPPED = "the review worker was stopped"
WORKER_LOST = "the review worker stopped answering"
NO_WORKER = "no review worker claimed the review"


class DispatchError(RuntimeError):
    """The dispatch store could not be read or written."""


class LeaseLost(DispatchError):
    """The worker no longer holds the run: it lapsed, or was abandoned."""


class DataRefused(DispatchError):
    """The server refused the data itself: sending it again cannot help."""


@dataclass(frozen=True)
class Chunk:
    name: str
    offset: int
    data: bytes


@dataclass(frozen=True)
class Claim:
    run_id: int
    lease_id: str
    event: PrEvent
    round_log: bytes
    # The run's submit token: what the worker shows the coordinator to
    # get the run's inputs (D1232). A bearer credential: never repr'd.
    token: str = dataclasses.field(default="", repr=False)
    # The lenses earlier runs of the head finished (#1526). None from a
    # coordinator that does not take the file back.
    lens_ledger: bytes | None = None


@dataclass(frozen=True)
class RunState:
    state: str
    lapsed: bool
    result: object
    chunks: tuple[tuple[int, Chunk], ...]


def dispatch_from_env(env: Mapping[str, str]) -> str:
    """``local`` (the default) or ``postgres``; anything else is an error."""
    value = (env.get(DISPATCH_ENV) or "local").strip().lower()
    if value not in DISPATCHES:
        raise ValueError(f"{DISPATCH_ENV} must be one of {', '.join(DISPATCHES)}")
    return value


# -- the codecs ---------------------------------------------------------------


def event_to_json(event: PrEvent) -> dict[str, object]:
    return {
        "repo": event.repo,
        "pr_number": event.pr_number,
        "head_sha": event.head_sha,
        "delta_from": event.delta_from,
        "rerun": event.rerun,
    }


def event_from_json(raw: object) -> PrEvent:
    if not isinstance(raw, dict):
        raise DispatchError("a run's event is not an object")
    try:
        return PrEvent(
            repo=raw.get("repo", ""),
            pr_number=raw.get("pr_number", 0),
            head_sha=raw.get("head_sha", ""),
            delta_from=raw.get("delta_from", "") or "",
            rerun=raw.get("rerun", 0),
        )
    except InvalidEventError as exc:
        raise DispatchError(f"a run's event is invalid: {exc}") from exc


def _storable(value: object) -> object:
    """``value`` as ``jsonb`` takes it. A NUL and half of a surrogate pair,
    which a provider's or a runner's raw error text can hold, become
    U+FFFD, and a number that is not finite becomes null: `json.dumps`
    writes all three and the server refuses the whole document (#1520)."""
    if isinstance(value, str):
        paired = value.encode("utf-16-le", "surrogatepass")
        return paired.decode("utf-16-le", "replace").replace("\x00", "\ufffd")
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(_storable(key)): _storable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_storable(item) for item in value]
    return value


def run_to_json(run: ReviewRun) -> dict[str, object]:
    report = None if run.report is None else dataclasses.asdict(run.report)
    fields = {
        "ok": run.ok,
        "report": report,
        "error": run.error,
        "reason": run.reason,
        "sprites_failures": [dict(item) for item in run.sprites_failures],
        "stderr_tail": run.stderr_tail,
        "events_trail": [dict(item) for item in run.events_trail],
    }
    return {name: _storable(value) for name, value in fields.items()}


def _tupled(value: object) -> Any:
    return tuple(value) if isinstance(value, list) else value


def run_from_json(raw: object) -> ReviewRun:
    """The worker's result. Anything that does not decode is a failed
    review, never a post."""
    if not isinstance(raw, dict):
        return ReviewRun(
            False,
            error="the review worker's result is not an object",
            reason=INTERNAL_ERROR,
        )
    try:
        report_raw = raw.get("report")
        report = None
        if report_raw is not None:
            if not isinstance(report_raw, dict):
                raise TypeError("report is not an object")
            names = {field.name for field in dataclasses.fields(ReviewReport)}
            unknown = set(report_raw) - names
            if unknown:
                raise TypeError(f"unknown report fields {sorted(unknown)}")
            report = ReviewReport(
                **{key: _tupled(value) for key, value in report_raw.items()}
            )
        ok = raw.get("ok")
        if not isinstance(ok, bool):
            raise TypeError("ok is not a boolean")
        return ReviewRun(
            ok,
            report,
            error=str(raw.get("error", "")),
            reason=str(raw.get("reason", "")),
            sprites_failures=tuple(raw.get("sprites_failures") or ()),
            stderr_tail=str(raw.get("stderr_tail", "")),
            events_trail=tuple(raw.get("events_trail") or ()),
        )
    except (TypeError, ValueError) as exc:
        return ReviewRun(
            False,
            error=f"the review worker's result did not decode: {exc}",
            reason=INTERNAL_ERROR,
        )


# -- the store ------------------------------------------------------------------


class PgDispatch:
    """The ``atlas_runs`` rows, over one connection shared under a lock
    (the coordinator's worker threads all wait through one store)."""

    def __init__(self, dsn: str, *, connector: Connect | None = None) -> None:
        if not dsn:
            raise DispatchError(f"{DISPATCH_ENV}=postgres needs {DATABASE_URL_ENV}")
        self._dsn = dsn
        self._connector = connector
        self._conn: _Connection | None = None
        self._lock = threading.Lock()

    # coordinator side

    def submit(
        self, event: PrEvent, round_log: bytes, token: str, lens_ledger: bytes = b""
    ) -> int:
        """A new queued run. ``token`` is the caller's own id for it, so a
        submit whose reply was lost can still be found and cancelled
        (`cancel_token`)."""
        with self._session("submit a review run") as cur:
            # Finished rows are kept a day for the record, then dropped,
            # and so is a claimed row nothing has renewed for a day: its
            # worker died after a cancel or an abandon_open, when no
            # coordinator thread was left waiting to give it up.
            cur.execute(
                "DELETE FROM atlas_runs WHERE state IN (%s, %s, %s)"
                " AND updated_at < now() - interval '1 day'",
                (DONE, ABANDONED, CLAIMED),
            )
            cur.execute(
                "INSERT INTO atlas_runs (token, event, round_log, lens_ledger)"
                " VALUES (%s, %s::jsonb, %s, %s) RETURNING id",
                (token, json.dumps(event_to_json(event)), round_log, lens_ledger),
            )
            return int(cur.fetchone()[0])

    def poll(self, run_id: int, after: int) -> RunState:
        with self._session("read a review run") as cur:
            cur.execute(
                "SELECT state, lease_until < now(), result FROM atlas_runs"
                " WHERE id = %s",
                (run_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise DispatchError(f"review run {run_id} is gone")
            cur.execute(
                "SELECT seq, name, at_offset, data FROM atlas_run_chunks"
                " WHERE run_id = %s AND seq > %s ORDER BY seq LIMIT %s",
                (run_id, after, POLL_CHUNKS),
            )
            chunks = tuple(
                (int(seq), Chunk(str(name), int(offset), bytes(data)))
                for seq, name, offset, data in cur.fetchall()
            )
        return RunState(str(row[0]), bool(row[1]), row[2], chunks)

    def cancel(self, run_id: int) -> None:
        """Ask the worker to stop; a run no worker has claimed yet is
        abandoned at once."""
        with self._session("cancel a review run") as cur:
            cur.execute(
                "UPDATE atlas_runs SET cancel = true, updated_at = now(),"
                " state = CASE WHEN state = %s THEN %s ELSE state END"
                " WHERE id = %s",
                (QUEUED, ABANDONED, run_id),
            )

    def cancel_token(self, token: str) -> bool:
        """`cancel` for a run known only by its submit token. True when no
        worker had claimed it, or there is no such run."""
        with self._session("cancel a review run") as cur:
            cur.execute(
                "UPDATE atlas_runs SET cancel = true, updated_at = now(),"
                " state = CASE WHEN state = %s THEN %s ELSE state END"
                " WHERE token = %s RETURNING state",
                (QUEUED, ABANDONED, token),
            )
            return all(state == ABANDONED for (state,) in cur.fetchall())

    def demand(self) -> int:
        """How many runs need a worker now: queued and not cancelled, or
        claimed under a live lease (the pool scaler, plan §7.4)."""
        with self._session("count review runs") as cur:
            cur.execute(
                "SELECT count(*) FROM atlas_runs WHERE (state = %s AND NOT cancel)"
                " OR (state = %s AND lease_until >= now())",
                (QUEUED, CLAIMED),
            )
            return int(cur.fetchone()[0])

    def busy(self) -> bool:
        """Whether a worker holds any run now, under a live lease."""
        with self._session("look for a busy worker") as cur:
            cur.execute(
                "SELECT 1 FROM atlas_runs WHERE state = %s"
                " AND lease_until >= now() LIMIT 1",
                (CLAIMED,),
            )
            return cur.fetchone() is not None

    def held(self, token: str) -> bool:
        """Whether the run with this submit token is claimed now, under a
        live lease, and not cancelled: the only time its worker may read
        the run's inputs (D1232)."""
        with self._session("check a review run's lease") as cur:
            cur.execute(
                "SELECT 1 FROM atlas_runs WHERE token = %s AND state = %s"
                " AND NOT cancel AND lease_until >= now()",
                (token, CLAIMED),
            )
            return cur.fetchone() is not None

    def abandon(self, run_id: int) -> bool:
        """Give up a run that is still queued or whose lease lapsed. False
        when the run moved on first (a worker claimed or finished it)."""
        with self._session("abandon a review run") as cur:
            cur.execute(
                "UPDATE atlas_runs SET state = %s, cancel = true, updated_at = now()"
                " WHERE id = %s AND (state = %s"
                " OR (state = %s AND lease_until < now()))",
                (ABANDONED, run_id, QUEUED, CLAIMED),
            )
            return bool(cur.rowcount == 1)

    def abandon_open(self) -> int:
        """At coordinator start: every run a previous process left open.
        Its queue re-runs those jobs, so a worker still on one is told to
        stop, and a run that is queued or whose lease has lapsed (its
        worker is gone) is abandoned outright.

        This cancels *every* open run, so it is only safe with a single
        coordinator, which is the design (plan §3): a second one starting
        beside a live one (an overlapping deploy) would cancel the live
        one's runs. `fly.service.toml` deploys with `--ha=false` and a
        single Machine for that reason."""
        with self._session("abandon open review runs") as cur:
            cur.execute(
                "UPDATE atlas_runs SET cancel = true, updated_at = now(),"
                " state = CASE WHEN state = %s OR lease_until < now()"
                " THEN %s ELSE state END"
                " WHERE state IN (%s, %s)",
                (QUEUED, ABANDONED, QUEUED, CLAIMED),
            )
            return int(cur.rowcount)

    def forget(self, run_id: int) -> None:
        with self._session("drop a review run") as cur:
            cur.execute("DELETE FROM atlas_runs WHERE id = %s", (run_id,))

    # worker side

    def claim(self, worker: str, lease_s: float = LEASE_S) -> Claim | None:
        """The oldest queued run, unless another run of the same head is
        still held under a live lease: after a coordinator restart the
        old run is cancelled but its worker stops only at its next
        renewal, and the re-queued run must not start a second review
        beside it."""
        with self._session("claim a review run") as cur:
            cur.execute(
                "UPDATE atlas_runs SET state = %s, worker = %s, lease_id = %s,"
                " lease_until = now() + %s * interval '1 second',"
                " updated_at = now()"
                " WHERE id = (SELECT r.id FROM atlas_runs r"
                " WHERE r.state = %s AND NOT r.cancel AND NOT EXISTS ("
                " SELECT 1 FROM atlas_runs o WHERE o.state = %s"
                " AND o.lease_until >= now()"
                " AND o.event->>'repo' = r.event->>'repo'"
                " AND o.event->>'pr_number' = r.event->>'pr_number'"
                " AND o.event->>'head_sha' = r.event->>'head_sha')"
                " ORDER BY r.id LIMIT 1 FOR UPDATE OF r SKIP LOCKED)"
                " RETURNING id, lease_id, event, round_log, token, lens_ledger",
                (CLAIMED, worker, uuid.uuid4().hex, lease_s, QUEUED, CLAIMED),
            )
            row = cur.fetchone()
        if row is None:
            return None
        return Claim(
            int(row[0]),
            str(row[1]),
            event_from_json(row[2]),
            bytes(row[3]),
            str(row[4] or ""),
            None if row[5] is None else bytes(row[5]),
        )

    def renew(
        self,
        claim: Claim,
        chunks: Sequence[Chunk],
        lease_s: float = LEASE_S,
        *,
        finishing: bool = False,
    ) -> bool:
        """Extend the lease and store ``chunks``, in one transaction.
        Returns whether the coordinator asked the run to stop. A lapsed
        lease is refused, unless the review is over and only its files are
        left to send (``finishing``): then, as in `finish`, it holds until
        the coordinator gives the run up."""
        with self._session("renew a review run") as cur:
            cur.execute(
                "UPDATE atlas_runs SET lease_until = now() + %s * interval '1 second',"
                " updated_at = now()"
                " WHERE id = %s AND lease_id = %s AND state = %s"
                " AND (%s OR lease_until >= now()) RETURNING cancel",
                (lease_s, claim.run_id, claim.lease_id, CLAIMED, finishing),
            )
            row = cur.fetchone()
            if row is None:
                raise LeaseLost(f"review run {claim.run_id} is no longer held")
            self._store_chunks(cur, claim.run_id, chunks)
            return bool(row[0])

    def finish(
        self, claim: Claim, result: Mapping[str, object], chunks: Sequence[Chunk]
    ) -> None:
        """The last chunks and the result, in one transaction. A lapsed
        lease the coordinator has not given up yet still finishes:
        finishing beats failing."""
        with self._session("finish a review run") as cur:
            cur.execute(
                "UPDATE atlas_runs SET state = %s, result = %s::jsonb,"
                " lease_until = NULL, updated_at = now()"
                " WHERE id = %s AND lease_id = %s AND state = %s RETURNING id",
                (
                    DONE,
                    json.dumps(result, allow_nan=False),
                    claim.run_id,
                    claim.lease_id,
                    CLAIMED,
                ),
            )
            if cur.fetchone() is None:
                raise LeaseLost(f"review run {claim.run_id} is no longer held")
            self._store_chunks(cur, claim.run_id, chunks)

    @staticmethod
    def _store_chunks(cur: _Cursor, run_id: int, chunks: Sequence[Chunk]) -> None:
        for chunk in chunks:
            cur.execute(
                "INSERT INTO atlas_run_chunks (run_id, name, at_offset, data)"
                " VALUES (%s, %s, %s, %s)",
                (run_id, chunk.name, chunk.offset, chunk.data),
            )

    def close(self) -> None:
        with self._lock:
            self._drop()

    @contextmanager
    def _session(self, what: str) -> Iterator[Any]:
        with self._lock:
            try:
                if self._conn is None:
                    self._conn = _open_migrated(self._connector, self._dsn)
                with _transaction(self._conn) as cur:
                    yield cur
            except DispatchError:
                raise
            except Exception as exc:
                self._drop()
                name = f"could not {what}: {type(exc).__name__}"
                code = _sqlstate(exc)
                if code.startswith("22"):
                    raise DataRefused(f"{name} (SQLSTATE {code})") from exc
                raise DispatchError(name) from exc

    def _drop(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            _close_quietly(conn)


def _sqlstate(exc: Exception) -> str:
    """The server's error code, or "" for an error of the client's own.
    pg8000 raises with the error's fields as the one argument, the code
    under ``C``."""
    fields = exc.args[0] if exc.args else None
    return str(fields.get("C", "")) if isinstance(fields, dict) else ""


# -- the files --------------------------------------------------------------------


class FileTail:
    """What of one file has not been sent yet. A file replaced or cut
    short (a rotation, a rewrite) is sent again from its start, as a
    chunk at offset 0."""

    def __init__(self, path: Path, name: str, *, sent: int = 0) -> None:
        self.path = path
        self.name = name
        self._sent = sent
        self._ino: int | None = None
        if sent:
            try:
                self._ino = os.stat(path).st_ino
            except OSError:
                self._sent = 0
        self._mark: tuple[int, int | None] = (self._sent, self._ino)

    def take(self, limit: int | None = None) -> Chunk | None:
        limit = CHUNK_BYTES if limit is None else limit
        self._mark = (self._sent, self._ino)
        try:
            stat = os.stat(self.path)
        except OSError:
            return None
        reset = (self._ino is not None and stat.st_ino != self._ino) or (
            stat.st_size < self._sent
        )
        if reset:
            self._sent = 0
        self._ino = stat.st_ino
        if stat.st_size == self._sent and not reset:
            return None
        try:
            with open(self.path, "rb") as handle:
                handle.seek(self._sent)
                data = handle.read(min(limit, stat.st_size - self._sent))
        except OSError:
            return None
        chunk = Chunk(self.name, self._sent, data)
        self._sent += len(data)
        return chunk

    def rewind(self) -> None:
        """Undo the last `take`: its chunk was not stored."""
        self._sent, self._ino = self._mark

    @property
    def pending(self) -> bool:
        try:
            stat = os.stat(self.path)
        except OSError:
            return False
        return stat.st_ino != self._ino or stat.st_size != self._sent


def take_chunks(tails: Sequence[FileTail], limit: int | None = None) -> list[Chunk]:
    return [chunk for tail in tails if (chunk := tail.take(limit)) is not None]


class RunMirror:
    """The coordinator's copy of one remote run's files. An APPEND file
    keeps what the local copy held before this run; the worker's offsets
    count from there."""

    def __init__(self, state_root: Path, event: PrEvent) -> None:
        self._dir = run_dir(state_root, event)
        self._round_log = round_log_path(state_root, event)
        self._bases: dict[str, int] = {}
        for name in APPEND_FILES:
            try:
                self._bases[name] = os.stat(self._dir / name).st_size
            except OSError:
                self._bases[name] = 0

    def path(self, name: str) -> Path:
        if name == ROUND_LOG:
            return self._round_log
        if name not in RUN_FILES:
            raise DispatchError(
                f"a worker sent a file this run does not keep: {name!r}"
            )
        return self._dir / name

    def apply(self, chunk: Chunk) -> None:
        path = self.path(chunk.name)
        if chunk.offset < 0:
            raise DispatchError(f"a worker sent a negative offset for {chunk.name!r}")
        at = self._bases.get(chunk.name, 0) + chunk.offset
        make_private_dirs(path.parent)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            # Chunks arrive in order with no gaps, so one past the end of
            # the local copy is a worker bug, not a sparse file to make.
            if chunk.offset and at > os.fstat(fd).st_size:
                raise DispatchError(
                    f"a worker sent {chunk.name!r} past the end of the copy"
                )
            if chunk.offset == 0:
                os.ftruncate(fd, at)
            os.lseek(fd, at, os.SEEK_SET)
            view = memoryview(chunk.data)
            while view:
                view = view[os.write(fd, view) :]
        finally:
            os.close(fd)


# -- the coordinator side ---------------------------------------------------------


def _lens_ledger(path: Path) -> bytes:
    """What an interrupted run of the same head left finished, or nothing:
    a file that cannot be read or sent costs those lenses, not the review.
    One that cannot be read is removed: the worker's own goes there."""
    try:
        if os.stat(path).st_size > LENS_LEDGER_BYTES:
            return b""
        return path.read_bytes()
    except OSError:
        with suppress(OSError):
            path.unlink(missing_ok=True)
        return b""


class RemoteRunner:
    """``make_runner``'s callable, run by a worker Machine instead of a
    child of this process (see the module docstring)."""

    def __init__(
        self,
        store: PgDispatch,
        state_root: Path,
        *,
        deadline_s: float,
        claim_wait_s: float = CLAIM_WAIT_S,
        queue_wait_s: float = QUEUE_WAIT_S,
        poll_s: float = POLL_S,
        outage_s: float = LEASE_S,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
        log: Callable[[str], None] = lambda line: print(line, file=sys.stderr),
        resolver: Resolver | None = None,
        registry: JobRegistry | None = None,
        token_source: Callable[[PrEvent], str] | None = None,
        wake: Callable[[], object] | None = None,
    ) -> None:
        if (resolver is None) != (registry is None):
            raise ValueError("a resolver and a registry go together")
        self._store = store
        self._state_root = state_root
        self._resolver = resolver
        self._registry = registry
        self._token_source = token_source
        # The pool scaler (`service_pool.PoolScaler.nudge`): called after
        # a submit and on each poll that finds the run still queued. It
        # returns at once (the look runs on its own thread), throttles
        # itself, and never raises.
        self._wake = wake
        self._listener: Any = None
        self._log = log
        self._wait_s = deadline_s + claim_wait_s
        self._claim_wait_s = claim_wait_s
        self._queue_wait_s = queue_wait_s
        self._poll_s = poll_s
        self._outage_s = outage_s
        self._clock = clock
        self._sleep = sleeper
        self._recovered = False
        self._recover_lock = threading.Lock()

    def attach_listener(self, listener: Any) -> None:
        """The inputs listener serving this runner's registry, closed by
        `close`."""
        self._listener = listener

    def close(self) -> None:
        """Stop the inputs listener, when one is attached."""
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.shutdown()
            listener.server_close()

    def recover(self) -> int:
        """Abandon what an earlier coordinator left open (`abandon_open`).
        Every submit waits for this to have succeeded once, so a run the
        earlier process left queued is never claimable beside this
        process's own re-run of it, even when the database was down at
        boot."""
        with self._recover_lock:
            # Two threads can both see the flag unset and queue here; the
            # second must not abandon the run the first just submitted.
            if self._recovered:
                return 0
            left = self._store.abandon_open()
            self._recovered = True
            return left

    def __call__(self, event: PrEvent, cancel: threading.Event) -> ReviewRun:
        mirror = RunMirror(self._state_root, event)
        make_private_dirs(run_dir(self._state_root, event))
        trace = RunTrace(run_dir(self._state_root, event))
        try:
            round_log = mirror.path(ROUND_LOG).read_bytes()
        except FileNotFoundError:
            round_log = b""
        except OSError as exc:
            return ReviewRun(
                False,
                error=f"could not read the round log: {type(exc).__name__}",
                reason=INTERNAL_ERROR,
            )
        token = uuid.uuid4().hex
        if self._resolver is not None and self._registry is not None:
            # Resolved here, in the queue's worker thread, at the moment a
            # local run would resolve them: the funding choice made at
            # claim time lives in this thread's context (D1232).
            inputs = self._resolver(event, active_choice.get())
            if isinstance(inputs, str):
                # The resolver's own fixed texts, as a local run words them.
                return ReviewRun(False, error=inputs, reason=reason_class(inputs))
            source = self._token_source
            refresh = None if source is None else partial(source, event)
            self._registry.put(token, inputs, refresh)
        try:
            lens_ledger = _lens_ledger(mirror.path(LENS_LEDGER))
            run = self._dispatch(event, cancel, mirror, round_log, token, lens_ledger)
            if run.ok or run.stderr_tail or run.events_trail:
                return run
            # The worker's own account is lost with the worker: what it sent
            # before that is in the copy here (#1378).
            return trace.explain(run)
        finally:
            if self._registry is not None:
                self._registry.drop(token)

    def _dispatch(
        self,
        event: PrEvent,
        cancel: threading.Event,
        mirror: RunMirror,
        round_log: bytes,
        token: str,
        lens_ledger: bytes,
    ) -> ReviewRun:
        submitted = False
        try:
            if not self._recovered:
                self.recover()
            submitted = True
            run_id = self._store.submit(event, round_log, token, lens_ledger)
            if self._wake is not None:
                self._wake()
        except DispatchError as exc:
            # The insert may have committed with its reply lost: cancel it
            # by its token, so no worker runs a review nobody waits for.
            # A worker may have claimed it already, and only `NO_WORKER`
            # tells the pull request that no review ran.
            never_ran = not submitted or self._stop_worker(token=token)
            return ReviewRun(
                False,
                error=f"could not dispatch the review: {exc}",
                reason=service_status.NO_WORKER if never_ran else INTERNAL_ERROR,
            )
        try:
            return self._wait(run_id, mirror, cancel)
        except (DispatchError, OSError) as exc:
            # This thread gives the run up (its store reads failed, or its
            # run directory cannot be written), so its worker must stop
            # too: a run left uncancelled goes on spending on a review the
            # queue already counts as failed.
            self._stop_worker(run_id)
            if isinstance(exc, OSError):
                return ReviewRun(
                    False,
                    error=f"could not write the review's files: {type(exc).__name__}",
                    reason=INTERNAL_ERROR,
                )
            return ReviewRun(
                False,
                error=f"the review run was lost: {exc}",
                reason=service_status.WORKER_LOST,
            )

    def _stop_worker(self, run_id: int | None = None, *, token: str = "") -> bool:
        """Ask a run's worker to stop, once more, after this thread gave
        the run up. A cancel that does not land is logged: that worker
        runs to the end of its review, and its row is purged by the first
        submit made a day or more after its last renewal. True only when a
        cancel by token found that no worker had the run."""
        try:
            if run_id is None:
                return self._store.cancel_token(token)
            self._store.cancel(run_id)
        except DispatchError as exc:
            name = f"review run {run_id}" if run_id is not None else "a review run"
            self._log(
                f"atlas-reviewer: the cancel of {name} did not"
                f" land ({exc}); its worker may run the review to the end"
            )
        return False

    def _wait(
        self, run_id: int, mirror: RunMirror, cancel: threading.Event
    ) -> ReviewRun:
        submitted = started = self._clock()
        until = started + self._wait_s
        seq = 0
        cancelled = False
        while True:
            if cancel.is_set() and not cancelled:
                self._retrying(lambda: self._store.cancel(run_id), until, cancel)
                cancelled = True
            state = self._retrying(
                partial(self._store.poll, run_id, seq), until, cancel
            )
            for seq, chunk in state.chunks:
                mirror.apply(chunk)
            if len(state.chunks) == POLL_CHUNKS:
                continue
            if state.state in (DONE, ABANDONED):
                return self._ended(run_id, state, cancelled)
            now = self._clock()
            overdue = now - submitted >= self._queue_wait_s
            may_wait = state.state == QUEUED and not overdue
            if may_wait and self._retrying(self._store.busy, until, cancel):
                # The workers are alive and on other reviews (#1522): neither
                # the wait for one nor the review's own time has begun.
                started = now
                until = started + self._wait_s
            waited = now - started
            if state.state == CLAIMED and state.lapsed:
                if self._store.abandon(run_id):
                    return ReviewRun(
                        False, error=WORKER_LOST, reason=service_status.WORKER_LOST
                    )
                continue
            if state.state == QUEUED and (overdue or waited >= self._claim_wait_s):
                if self._store.abandon(run_id):
                    return ReviewRun(
                        False, error=NO_WORKER, reason=service_status.NO_WORKER
                    )
                continue
            if state.state == QUEUED and self._wake is not None:
                # A start that failed, or a worker that exited idle just
                # before this run arrived: look at the pool again.
                self._wake()
            if waited >= self._wait_s:
                self._stop_worker(run_id)
                return ReviewRun(False, error="review deadline", reason=DEADLINE)
            # The last poll falls at the deadline, never after it.
            self._sleep(min(self._poll_s, max(0.0, until - self._clock())))

    def _ended(self, run_id: int, state: RunState, cancelled: bool) -> ReviewRun:
        """What a run that is done or abandoned means to the coordinator.
        After a cancel, a run that did not succeed was superseded."""
        if state.state == DONE:
            run = self._collect(run_id, state)
            if cancelled and not run.ok:
                return ReviewRun(
                    False,
                    error="superseded",
                    reason=SUPERSEDED,
                    sprites_failures=run.sprites_failures,
                )
            return run
        return ReviewRun(
            False,
            error="superseded" if cancelled else WORKER_LOST,
            reason=SUPERSEDED if cancelled else service_status.WORKER_LOST,
        )

    def _collect(self, run_id: int, state: RunState) -> ReviewRun:
        """A finished run's result; its row is dropped."""
        run = run_from_json(state.result)
        try:
            self._store.forget(run_id)
        except DispatchError as exc:
            # The result is already read; the row is left for the
            # day-old purge rather than costing the review its post.
            self._log(f"atlas-reviewer: review run {run_id} not dropped: {exc}")
        return run

    def _retrying(
        self, call: Callable[[], Any], until: float, cancel: threading.Event
    ) -> Any:
        """A store call, retried through an outage: the run goes on on the
        worker whether or not this thread can read it, for as long as its
        lease lasts, so the call is retried for that long too
        (``outage_s``, #1523) and `RETRY_ATTEMPTS` times at least. After a
        cancel nobody waits for the review, so the count alone decides. The
        waits between attempts stop at ``until``, the run's own deadline,
        and there is none after the last attempt. A wait that reaches
        ``until`` ends the retries: no call starts after the deadline."""
        failing_since: float | None = None
        for attempt in itertools.count(1):
            try:
                return call()
            except DispatchError:
                now = self._clock()
                failing_since = now if failing_since is None else failing_since
                given_up = attempt >= RETRY_ATTEMPTS and (
                    cancel.is_set() or now - failing_since >= self._outage_s
                )
                if given_up or now >= until:
                    raise
                backoff = self._poll_s * 2 ** min(attempt - 1, 5)
                self._sleep(min(30.0, backoff, until - now))
                if self._clock() >= until:
                    raise
        raise AssertionError("unreachable")  # pragma: no cover


# -- the worker side --------------------------------------------------------------

Runner = Callable[[PrEvent, threading.Event], ReviewRun]
current_token: contextvars.ContextVar[str] = contextvars.ContextVar(
    "atlas_run_token", default=""
)


def serve_worker(
    store: PgDispatch,
    runner: Runner,
    state_root: Path,
    *,
    worker: str,
    stop: threading.Event | None = None,
    idle_exit_s: float = IDLE_EXIT_S,
    fail_exit_s: float = CLAIM_FAIL_EXIT_S,
    poll_s: float = POLL_S,
    renew_s: float = RENEW_S,
    lease_s: float = LEASE_S,
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda line: print(line, file=sys.stderr),
) -> int:
    """Claim and run reviews until none has been claimable for
    ``idle_exit_s`` (or ``stop`` is set), then return 0 so the Machine
    stops. A failed claim is not an empty queue: only answered claims
    count toward idle, and claims that fail for ``fail_exit_s`` on end
    end the worker with 1."""
    stop = stop or threading.Event()
    idle_since = clock()
    failing_since: float | None = None
    while not stop.is_set():
        try:
            claim = store.claim(worker, lease_s)
        except DispatchError as exc:
            log(f"atlas-reviewer worker: {exc}")
            now = clock()
            failing_since = now if failing_since is None else failing_since
            if now - failing_since >= fail_exit_s:
                log("atlas-reviewer worker: the run store is unreachable, exiting")
                return 1
            sleeper(poll_s)
            continue
        if failing_since is not None:
            # Idle time counts again from the first answered claim.
            failing_since = None
            idle_since = clock()
        if claim is None:
            if clock() - idle_since >= idle_exit_s:
                log("atlas-reviewer worker: idle, exiting")
                return 0
            sleeper(poll_s)
            continue
        log(f"atlas-reviewer worker: claimed run {claim.run_id}")
        run_claimed(
            store,
            runner,
            state_root,
            claim,
            stop=stop,
            renew_s=renew_s,
            lease_s=lease_s,
            clock=clock,
            sleeper=sleeper,
            log=log,
        )
        idle_since = clock()
    return 0


def run_claimed(
    store: PgDispatch,
    runner: Runner,
    state_root: Path,
    claim: Claim,
    *,
    stop: threading.Event,
    renew_s: float = RENEW_S,
    lease_s: float = LEASE_S,
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda line: print(line, file=sys.stderr),
) -> None:
    """Run one claimed review: the child in a thread, the lease renewed
    and the files streamed back while it runs, then the result. A run
    that cannot be set up on this disk is a failed review, and the
    worker goes on to the next claim."""
    event = claim.event
    directory = run_dir(state_root, event)
    round_log = round_log_path(state_root, event)
    tails = [
        FileTail(directory / name, name)
        for name in RUN_FILES
        if name not in (ROUND_LOG, LENS_LEDGER)
    ]
    try:
        _set_up(directory, round_log, claim)
    except OSError as exc:
        failed = ReviewRun(
            False,
            error=f"the worker could not set up the run: {type(exc).__name__}",
            reason=service_status.NO_WORKER,
        )
        _finish(store, claim, failed, [], sleeper=sleeper, log=log)
        _clean(directory, round_log)
        return
    tails.append(FileTail(round_log, ROUND_LOG, sent=len(claim.round_log)))
    if claim.lens_ledger is not None:
        path, given = directory / LENS_LEDGER, len(claim.lens_ledger)
        tails.append(FileTail(path, LENS_LEDGER, sent=given))
    cancel = threading.Event()
    outcome: list[ReviewRun] = []

    def child() -> None:
        # The runner learns which run it serves from this context, set in
        # its own thread: `main`'s runner shows the token to the
        # coordinator for the run's inputs (D1232).
        current_token.set(claim.token)
        try:
            outcome.append(runner(event, cancel))
        except Exception as exc:  # noqa: BLE001 - a runner bug is a failed review
            outcome.append(
                ReviewRun(
                    False,
                    error=f"{type(exc).__name__}: {exc}",
                    reason=INTERNAL_ERROR,
                )
            )

    thread = threading.Thread(
        target=child, name=f"atlas-run-{claim.run_id}", daemon=True
    )
    thread.start()
    lost = _renew_while_running(
        store,
        claim,
        thread,
        tails,
        stop=stop,
        cancel=cancel,
        renew_s=renew_s,
        lease_s=lease_s,
        clock=clock,
        log=log,
    )
    thread.join()
    run = (
        outcome[0]
        if outcome
        else ReviewRun(False, error="the review did not return", reason=INTERNAL_ERROR)
    )
    if stop.is_set() and not run.ok:
        run = dataclasses.replace(
            run, error=WORKER_STOPPED, reason=service_status.WORKER_LOST
        )
    if not lost:
        _finish(store, claim, run, tails, sleeper=sleeper, log=log)
    _clean(directory, round_log)


def _renew_while_running(
    store: PgDispatch,
    claim: Claim,
    thread: threading.Thread,
    tails: Sequence[FileTail],
    *,
    stop: threading.Event,
    cancel: threading.Event,
    renew_s: float,
    lease_s: float,
    clock: Callable[[], float],
    log: Callable[[str], None],
) -> bool:
    """Renew the claim's lease and stream its files until the child's
    thread ends, setting ``cancel`` when the worker or the coordinator
    says to stop. Returns whether the lease was lost."""
    ledger = next(tail for tail in tails if tail.name == f"state/{RUNNER_LEDGER}")
    lost = False
    renew_at = clock() + renew_s
    retry_at = 0.0
    while thread.is_alive():
        thread.join(min(LEDGER_CHECK_S, renew_s))
        if stop.is_set():
            cancel.set()
        if not thread.is_alive():
            break
        # A new Sprite record goes at once; the rest waits for the
        # renewal it rides on.
        # After a failed renewal everything waits RENEW_RETRY_S, so
        # a store outage is not retried (and reconnected) every second.
        early = ledger.pending and clock() >= retry_at
        if clock() < renew_at and not early:
            continue
        renew_at = clock() + renew_s
        try:
            if store.renew(claim, take_chunks(tails), lease_s):
                cancel.set()
        except LeaseLost as exc:
            log(f"atlas-reviewer worker: {exc}; stopping the review")
            cancel.set()
            lost = True
        except DispatchError as exc:
            # The lease outlasts several missed renewals; the chunks not
            # sent are read again next time from the same offsets.
            log(f"atlas-reviewer worker: {exc}")
            retry_at = clock() + RENEW_RETRY_S
            renew_at = min(renew_at, retry_at)
            for tail in tails:
                tail.rewind()
    return lost


def _set_up(directory: Path, round_log: Path, claim: Claim) -> None:
    # A worker's disk holds only the run in hand: a directory left by
    # an earlier run of the same head on this Machine is not this run's.
    shutil.rmtree(directory, ignore_errors=True)
    make_private_dirs(directory)
    _write_private(round_log, claim.round_log)
    if claim.lens_ledger:
        _write_private(directory / LENS_LEDGER, claim.lens_ledger)


def _write_private(path: Path, data: bytes) -> None:
    make_private_dirs(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def _clean(directory: Path, round_log: Path) -> None:
    shutil.rmtree(directory, ignore_errors=True)
    try:
        round_log.unlink()
    except OSError:
        pass


def _finish(
    store: PgDispatch,
    claim: Claim,
    run: ReviewRun,
    tails: Sequence[FileTail],
    *,
    sleeper: Callable[[float], None],
    log: Callable[[str], None],
) -> None:
    """Send what is left of the files, then the result with the last
    chunk. Earlier slices go as renewals, so the result's transaction
    stays one chunk per file. A file that still has bytes to send but
    yields none (it cannot be opened) ends the sending: the result goes
    without the rest of that file, named in the log, rather than the
    worker renewing a finished run for ever. A result the server refuses as
    data is not sent again: the run finishes at once as a failed review
    that names the cause, before its lease lapses."""
    result = run_to_json(run)
    refused = False
    failed_calls = 0
    while failed_calls < FINISH_ATTEMPTS:
        try:
            while True:
                chunks = take_chunks(tails)
                stuck = [tail.name for tail in tails if tail.pending]
                if not chunks or not stuck:
                    if stuck:
                        log(
                            f"atlas-reviewer worker: run {claim.run_id} finishes"
                            f" without the rest of {', '.join(stuck)}"
                        )
                    store.finish(claim, result, chunks)
                    return
                store.renew(claim, chunks, finishing=True)
        except LeaseLost as exc:
            log(f"atlas-reviewer worker: {exc}; the result is dropped")
            return
        except DataRefused as exc:
            log(f"atlas-reviewer worker: {exc}")
            if refused:
                break
            refused = True
            result = run_to_json(
                ReviewRun(
                    False,
                    error=f"the review's result was refused: {exc}",
                    reason=INTERNAL_ERROR,
                )
            )
            for tail in tails:
                tail.rewind()
        except DispatchError as exc:
            log(f"atlas-reviewer worker: {exc}")
            for tail in tails:
                tail.rewind()
            failed_calls += 1
            if failed_calls < FINISH_ATTEMPTS:
                sleeper(min(RENEW_RETRY_S, 2.0**failed_calls))
    log(f"atlas-reviewer worker: could not finish run {claim.run_id}")


def worker_name(env: Mapping[str, str]) -> str:
    return env.get("FLY_MACHINE_ID") or f"{socket.gethostname()}-{os.getpid()}"


def worker_runner(
    config: RunConfig,
    env: Mapping[str, str],
    coordinator: str,
    *,
    deadline_s: float,
    fetch: Callable[[str, str], JobInputs] = fetch_inputs,
    attempts: int = 3,
    sleeper: Callable[[float], Any] | None = None,
    **runner_kwargs: Any,
) -> Runner:
    """The worker's runner: the ordinary child, with the run's token,
    tenant credentials, limits and funding choice as the coordinator
    resolved them for this run (D1232), never from this Machine's own
    environment. The service's review settings win over this Machine's
    (#1473), so a review is the same wherever it runs. A run whose inputs
    cannot be had is a failed review."""
    secrets = RunSecrets()

    def run(event: PrEvent, cancel: threading.Event) -> ReviewRun:
        token = current_token.get()
        inputs: JobInputs | None = None
        error = "the run has no token"
        # A cancel (the coordinator gave the run up, or the lease is
        # lost) ends the asking: no new attempt, no child started.
        wait = sleeper if sleeper is not None else cancel.wait
        for attempt in range(attempts if token else 0):
            if cancel.is_set():
                break
            try:
                inputs = fetch(coordinator, token)
                break
            except JobInputsError as exc:
                error = str(exc)
                if attempt < attempts - 1:
                    wait(2.0 * (attempt + 1))
        if cancel.is_set():
            return ReviewRun(
                False, error="cancelled before the review started", reason=SUPERSEDED
            )
        if inputs is None:
            return ReviewRun(
                False,
                error=f"the worker has no run inputs: {error}",
                reason=service_status.NO_WORKER,
            )
        got = inputs
        # Only names this release knows as settings: never this Machine's
        # own paths, nor a credential.
        run_env = {
            **env,
            **{k: v for k, v in got.settings.items() if k in CHILD_SETTINGS},
        }
        if got.operator_key:
            # The coordinator's own key for an operator run with no named
            # source, as a local child would inherit it.
            run_env[MODEL_KEY_ENV] = got.operator_key

        def renewed(_env: Mapping[str, str], _event: PrEvent) -> tuple[str, str]:
            """The coordinator mints a new token at each ask. When it could
            not, it answers with the one it held at submit."""
            try:
                again = fetch(coordinator, token)
            except JobInputsError as exc:
                return "", str(exc)
            if not again.token_is_new:
                return "", "the coordinator could not mint a new one"
            return again.token, ""

        child = make_runner(
            config,
            run_env,
            deadline_s=deadline_s,
            read_token=lambda _env, _event: (got.token, ""),
            refresh_token=renewed,
            tenant_source=lambda: got.tenant,
            tenant_secrets=secrets,
            limits_source=lambda: got.installation,
            **runner_kwargs,
        )
        pinned = active_choice.set(got.funding)
        try:
            return child(event, cancel)
        finally:
            active_choice.reset(pinned)

    return run


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """``atlas-reviewer worker``: claim and run reviews until idle."""
    del argv
    env = os.environ if env is None else env
    try:
        mode = service_mode(env)
        deadline = service_deadline(env, mode=mode)
        state = Path(env.get("ATLAS_REVIEWER_STATE_DIR", ".atlas-reviewer-state"))
        coordinator = env.get(COORDINATOR_URL_ENV, "").strip()
        if not coordinator:
            raise ValueError(
                f"{COORDINATOR_URL_ENV} is required: a worker gets each run's"
                " token, credentials and limits from the coordinator"
            )
        runner = worker_runner(
            RunConfig(
                env.get("ATLAS_SERVICE_PROVIDER", "openrouter"),
                env.get("ATLAS_ALLOW_LIVE_INFERENCE", "") == "1",
                state,
                mode,
            ),
            env,
            coordinator,
            deadline_s=deadline,
        )
        store = PgDispatch(env.get(DATABASE_URL_ENV, ""))
    except (ValueError, DispatchError) as exc:
        print(f"atlas-reviewer worker: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()

    def on_signal(signum: int, frame: object) -> None:
        del signum, frame
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        return serve_worker(store, runner, state, worker=worker_name(env), stop=stop)
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
