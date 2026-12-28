# SPDX-License-Identifier: MIT
"""The org-wide Sprite concurrency gate: one process runs at most its
share of the org's running Sprites, and a create the org refuses with a
429 is waited out, not failed.

One review starts one Sprite per lens, so a review whose planned lenses
outnumber the org's running limit alone asks for more Sprites than the
org allows, and two reviews -- the service and a bench probe, or two
pull requests -- compete for the same slots whatever either does alone.
The 2026-12-08 live review showed the shape: its creates drew
`concurrent_sprite_limit_exceeded` 429s while another review held the
org's running Sprites, lenses that exhausted their waits were never run,
and the review still posted with incomplete coverage.

The gate has two halves, both below the runner so the runner's own
lifecycle and schedules are untouched:

- `SpriteSlotLimiter` caps the lens Sprites one process holds at once.
  A lens worker acquires its slot before it provisions and holds it to
  the attempt's end, so both in-flight creates and running lens Sprites
  stay under the cap, and lenses beyond it queue in arrival order
  instead of all hammering create. The cap is the
  `ATLAS_SPRITES_RUNNING_LIMIT` setting when one is set, else the org's
  `running_limit` read off `GET /v1/sprites` when the client can read
  it, else the plan's default -- and a headroom
  (`ATLAS_SPRITES_HEADROOM`) is left for the reviews another
  process runs, because two processes share no memory: the limiter is
  shared across every review in one process, keyed by the org identity
  the live client carries, and across processes the honest sharing is
  the 429 wait below, not a lock this process cannot see the others
  through.
- `ReviewGate` wraps the Sprites API and waits a create out: every 429
  is a rate refusal the server can lift, never a verdict on the
  request, so the create retries on the create backoff's schedule --
  bounded waits, jitter, the server's own wait honored when it names
  one worth pacing by, at or above the schedule's base; a smaller named
  wait, a 0 included, paces nothing, and the schedule's own jittered
  wait stands in -- until the org frees a slot or the review's remaining
  time can no longer fund the lens's own work. The body's `error` code
  says which scarcity the wait is against --
  `concurrent_sprite_limit_exceeded` is the org's running Sprites full,
  `sprite_creation_rate_limited` names `retry_after_seconds`, which is
  the wait when it names one worth pacing by -- and the code is
  recorded on every wait event; an unclassified 429 waits on the same
  schedule with its code recorded as unknown. When the wait runs out,
  the lens counts as not run with its honest reason; a body whose own
  `retryable` is false is final without a wait, the #1034 rule.

The per-process cap keeps a review's own fan-out inside the org's
limits; the headroom is what keeps a second process's reviews possible;
the 429 wait is what keeps any review -- here or in another process --
from failing lenses over a busy org that is about to free a slot.

The fork-per-lens flow's base Sprite rides this gate too: its create
waits the org's 429s out, and it holds one slot, taken in the fleet's
`start()` on the caller's thread, before the prepare thread and the lens
fan-out, and released when the base is disposed (or sooner, when its
prepare did not complete). The base is skipped -- the
lenses provision their own Sprites -- when the cap is below 2, so a cap
of 1 is never held by a base while every lens queues, and when the queue
runs past the review's remaining time. Only the background sweep's runner
takes no slot.
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence

from atlas_reviewer.ports import (
    BoundaryError,
    Clock,
    Json,
    RateLimitedError,
    SpritesApi,
)
from atlas_reviewer.runner import (
    _QUEUED_NOTE_S,
    CREATE_BACKOFF,
    CreateRefusedError,
    _delete_settle_rechecks,
    guest_lockdown_of,
    wakefulness_of,
)
from atlas_reviewer.telemetry import ERROR, Telemetry, failure_evidence

# The two 429 codes the Sprites create-a-sprite document defines. The
# gate waits out every 429 whatever the code -- a 429 is for rate, never
# a verdict on the request -- and records the code it saw on every wait
# event; these name the documented shapes for the tests and the readers.
CONCURRENT_LIMIT_CODE = "concurrent_sprite_limit_exceeded"
RATE_LIMIT_CODE = "sprite_creation_rate_limited"
RUNNING_LIMIT_ENV = "ATLAS_SPRITES_RUNNING_LIMIT"
HEADROOM_ENV = "ATLAS_SPRITES_HEADROOM"
DEFAULT_RUNNING_LIMIT = 10
DEFAULT_HEADROOM = 2
# The slot queue's wake poll: a release notifies, and the poll is the
# safety net for a waiter whose notify raced the queue's front, bounded
# so a wait never overshoots its caller's remaining time by much.
SLOT_POLL_S = 0.2


def _sleep(seconds: float) -> None:
    """The gate's own sleep, as a module function so the tests can
    advance a fake clock through it the way they do the runner's."""
    time.sleep(seconds)


class SpriteQueueExhausted(CreateRefusedError):
    """The create waited out every org capacity 429 and the review's
    remaining time can no longer fund the lens's own work: the lens
    counts as not run, the caller's fixed reason says why, and the
    details stay on the trace and the telemetry."""


def org_key(api: SpritesApi) -> str | None:
    """The org identity the client carries, or None when it names none:
    a fake, a local runner or an api from another path is gated by its
    own object, not by an org it cannot name."""
    key = getattr(api, "org_key", None)
    return key if isinstance(key, str) and key else None


def running_limit_of(api: SpritesApi) -> int | None:
    """The org's `running_limit` read off the api's org-limits call, or
    None when the client carries no such read, the read fails, or the
    body does not name a positive integer limit -- a read the gate
    cannot trust is a read it does not use."""
    source = getattr(api, "org_limits", None)
    if source is None:
        return None
    try:
        limits = source()
    except BoundaryError:
        return None
    if not isinstance(limits, Mapping):
        return None
    value = limits.get("running_limit")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


class SpriteSlotLimiter:
    """A fair FIFO cap on the lens Sprites one process holds against one
    org: `acquire` queues the caller behind the waiters already in line
    and serves the front of the line when a slot frees; a release wakes
    the queue. A waiter whose caller's remaining time runs out leaves
    the line and reports it, so a queued lens's own deadline is honest
    about the wait instead of unbounded."""

    def __init__(self, limit: int) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("the Sprite slot limit must be a positive integer")
        self._limit = limit
        self._held = 0
        self._cond = threading.Condition()
        self._line: deque[object] = deque()

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def waiting(self) -> int:
        with self._cond:
            return len(self._line)

    def acquire(self, remaining: Callable[[], float]) -> bool:
        """Take a slot, in queue order, or report the queue ran past the
        caller's remaining time. `remaining` is read fresh on every
        wait, so a caller whose deadline moves out from under it -- the
        review's clock -- waits against the time it actually has."""
        ticket: object = object()
        with self._cond:
            self._line.append(ticket)
        try:
            while True:
                with self._cond:
                    # This waiter's own ticket is in the line for the
                    # whole loop -- it leaves only at the grant or in the
                    # finally below -- so the front of the line is the
                    # whole grant condition beyond a free slot.
                    if self._held < self._limit and self._line[0] is ticket:
                        self._held += 1
                        if self._line and self._line[0] is ticket:
                            self._line.popleft()
                        return True
                    left = remaining()
                    if left <= 0:
                        return False
                    self._cond.wait(timeout=min(left, SLOT_POLL_S))
        finally:
            with self._cond:
                if ticket in self._line:
                    self._line.remove(ticket)
                self._cond.notify_all()

    def release(self) -> None:
        """Give the slot back and wake the queue. A release with no slot
        held is a programming error this class refuses to absorb: the
        count would fall under what is really held and the process would
        run more Sprites than the cap with nothing saying so -- it raises
        instead."""
        with self._cond:
            if self._held <= 0:
                raise ValueError("released a Sprite slot that was not held")
            self._held -= 1
            self._cond.notify_all()


_limiters: dict[str, SpriteSlotLimiter] = {}
_key_locks: dict[str, threading.Lock] = {}
_registry_lock = threading.Lock()


def limiter_for(
    key: str,
    running_limit: Callable[[], int | None] | None = None,
    telemetry: Telemetry | None = None,
) -> SpriteSlotLimiter:
    """The org's limiter for this process: the first caller resolves the
    cap and every later caller shares it, so concurrent reviews in one
    process queue on one line. Resolution is single-flight per org -- a
    per-key lock is held across the probe and the insert, and the
    registry lock only guards the dicts -- so concurrent first-touches of
    one org fire one fleet read and record one `cap resolved` event, not
    one apiece, while another org's first touch does not wait on this
    org's probe; the probe is one bounded control call, and only the same
    org's first-touch waits on it. The cap that landed, and the source
    that set it, are that one event, so a cap pinned by a failed probe is
    visible as the default it fell back to."""
    with _registry_lock:
        found = _limiters.get(key)
        if found is not None:
            return found
        key_lock = _key_locks.setdefault(key, threading.Lock())
    with key_lock:
        with _registry_lock:
            found = _limiters.get(key)
        if found is not None:
            return found
        limit, source = _resolve_cap(running_limit)
        limiter = SpriteSlotLimiter(limit)
        with _registry_lock:
            _limiters[key] = limiter
        if telemetry is not None:
            telemetry.record(
                "sprite slot",
                "cap resolved",
                {"org": key, "limit": limit, "source": source},
            )
    return limiter


def _resolve_cap(running_limit: Callable[[], int | None] | None) -> tuple[int, str]:
    """The per-process share of the org's running limit, and the source
    that set it: the setting first, else the API's read, else the plan's
    default, less the headroom left for the reviews other processes run,
    never below one."""
    raw = os.environ.get(RUNNING_LIMIT_ENV)
    if raw is not None:
        limit = _int_at_least(RUNNING_LIMIT_ENV, raw, 1, "a positive integer")
        return max(1, limit - _headroom()), "setting"
    read = running_limit() if running_limit is not None else None
    if read is not None:
        return max(1, read - _headroom()), "api"
    return max(1, DEFAULT_RUNNING_LIMIT - _headroom()), "default"


def _headroom() -> int:
    raw = os.environ.get(HEADROOM_ENV)
    if raw is None:
        return DEFAULT_HEADROOM
    return _int_at_least(HEADROOM_ENV, raw, 0, "a non-negative integer")


def _int_at_least(name: str, raw: str, minimum: int, kind: str) -> int:
    """The setting `name` read from `raw`; a value that is no integer or is
    under `minimum` is refused as not being `kind`."""
    refusal = f"{name} must be {kind}"
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(refusal) from exc
    if value < minimum:
        raise ValueError(refusal)
    return value


class SpriteSlot:
    """One lens's held slot; released when the lens's attempt ends,
    whatever ended it. A release is once: a second one is a no-op, so a
    caller that both releases explicitly and releases in a `finally`
    cannot decrement another lens's live slot."""

    def __init__(self, limiter: SpriteSlotLimiter) -> None:
        self._limiter = limiter
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._limiter.release()


class ReviewGate:
    """One review's gate over one Sprites API: the create waits the
    org's 429s out under the review's own deadline, and the lens
    workers take their slots from the org limiter in fair order.

    The slot is held by the lens worker from before its first create to
    the attempt's end, so the cap counts a lens's whole Sprite life --
    the create, the runner, the destroy -- and an in-flight create is
    never a second count on top of the Sprite it becomes."""

    def __init__(
        self,
        api: SpritesApi,
        limiter: SpriteSlotLimiter,
        clock: Clock,
        deadline: float,
        reserve_s: float,
        telemetry: Telemetry | None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._api = api
        self._limiter = limiter
        self._clock = clock
        self._deadline = deadline
        self._reserve_s = reserve_s
        self._telemetry = telemetry
        self._sleep = sleep or _sleep

    @property
    def limit(self) -> int:
        return self._limiter.limit

    def remaining(self) -> float:
        """The time left that may be spent waiting: the review's wall
        less the reserve the lens's own work needs, so queueing never
        spends the room a lens attempt would run in."""
        return self._deadline - self._clock.monotonic() - self._reserve_s

    def acquire_slot(self, purpose: str) -> SpriteSlot | None:
        """Take the next slot for one lens, queued in fair order, or
        None when the queue ran past the review's remaining time. The
        wait, when it was one worth naming, is the event's own record,
        tagged with the lens that waited."""
        queued_at = self._clock.monotonic()
        if not self._limiter.acquire(self.remaining):
            if self._telemetry is not None:
                self._telemetry.record(
                    "sprite slot",
                    "queue exhausted",
                    {"purpose": purpose},
                    status=ERROR,
                )
            return None
        waited = self._clock.monotonic() - queued_at
        if self._telemetry is not None and waited >= _QUEUED_NOTE_S:
            self._telemetry.record(
                "sprite slot",
                "waited",
                {"purpose": purpose, "waited_s": round(waited, 1)},
            )
        return SpriteSlot(self._limiter)

    def create(self, name: str) -> None:
        """The create, with the org's 429s waited out: every 429 is a
        rate refusal the server can lift, never a verdict on the
        request, so the create retries on the create backoff's schedule
        -- bounded waits with jitter, the server's own wait honored when
        it names one worth pacing by, at or above the schedule's base; a
        smaller named wait, a 0 included, paces nothing and the
        schedule's own jittered wait stands in -- until the org frees a
        slot or the review's remaining time can no longer fund the
        lens's own work; a body whose `error` is
        `sprite_creation_rate_limited` names `retry_after_seconds`,
        which is the wait when it names one worth pacing by. An
        unclassified 429 waits the same schedule, its code recorded as
        unknown. A body whose own `retryable` is false is final without
        a wait. When the wait runs out the lens counts as not run with
        its honest reason, and the refusal keeps the runner's own
        cleanup rules."""
        attempt = 0
        while True:
            try:
                self._api.create(name)
                return
            except RateLimitedError as exc:
                if exc.retryable is False:
                    raise
                # The server's own wait is honored when it names a real
                # one; a named wait below the schedule's base paces
                # nothing -- a 0-named wait would otherwise turn the
                # create into an unbounded request spin against the very
                # scarcity this gate waits out -- so the schedule stands
                # in, and its own jitter keeps pooled callers from
                # retrying in step.
                delay = CREATE_BACKOFF.wait(attempt)
                if (
                    exc.retry_after is not None
                    and exc.retry_after >= CREATE_BACKOFF.base_s
                ):
                    delay = CREATE_BACKOFF.wait(attempt, exc.retry_after)
                left = self.remaining()
                if left <= 0:
                    self._exhausted(name, exc, attempt)
                waited = min(delay, left)
                self._waited(name, exc, attempt, waited)
                self._sleep(waited)
                attempt += 1

    def _waited(
        self, name: str, exc: RateLimitedError, attempt: int, waited: float
    ) -> None:
        if self._telemetry is None:
            return
        self._telemetry.record(
            "create",
            "sprites 429 wait",
            {
                "runner": name,
                "code": exc.error_code or "unclassified",
                "attempt": attempt + 1,
                "wait_s": round(waited, 1),
                "retry_after_s": (
                    None if exc.retry_after is None else round(exc.retry_after, 1)
                ),
                **failure_evidence(exc),
            },
        )

    def _exhausted(self, name: str, exc: RateLimitedError, attempt: int) -> None:
        if self._telemetry is not None:
            self._telemetry.record(
                "create",
                "sprite queue exhausted",
                {
                    "runner": name,
                    "code": exc.error_code or "unclassified",
                    "attempts": attempt + 1,
                    **failure_evidence(exc),
                },
                status=ERROR,
                error=str(exc),
            )
        raise SpriteQueueExhausted(
            f"no Sprite slot freed for runner {name} before the review's "
            "deadline reserved for the lens's own work"
        ) from exc

    def set_network_policy(self, name: str, rules: Sequence[Json]) -> None:
        self._api.set_network_policy(name, rules)

    def get_network_policy(self, name: str) -> Json:
        return self._api.get_network_policy(name)

    def set_memory_limit(self, name: str, limit_mb: int) -> None:
        self._api.set_memory_limit(name, limit_mb)

    def exec(
        self,
        name: str,
        argv: Sequence[str],
        stdin: bytes,
        timeout_s: float,
        first_byte_s: float | None = None,
    ) -> bytes:
        return self._api.exec(name, argv, stdin, timeout_s, first_byte_s)

    def write_file(
        self, name: str, path: str, data: bytes, timeout_s: float | None = None
    ) -> int | None:
        return self._api.write_file(name, path, data, timeout_s)

    def delete(self, name: str) -> None:
        self._api.delete(name)

    def exists(self, name: str) -> bool:
        return self._api.exists(name)

    def names(self, prefix: str) -> tuple[str, ...]:
        return self._api.names(prefix)

    # The fork-flow operations: the gate delegates them to the api it
    # wraps, so a gated review on a backend that carries them (the beta)
    # forks through the gate, and one that does not (Sprites 1) answers
    # with the adapter's own typed refusal.
    def checkpoint(self, name: str, checkpoint_id: str, timeout_s: float) -> str:
        return self._api.checkpoint(name, checkpoint_id, timeout_s)

    def fork(
        self, name: str, checkpoint_id: str, new_name: str, timeout_s: float
    ) -> str:
        return self._api.fork(name, checkpoint_id, new_name, timeout_s)

    def keep_awake(self, name: str, duration_ms: int) -> None:
        self._api.keep_awake(name, duration_ms)

    # The backend markers the runner reads off the api it is handed --
    # `wakefulness_of`, `_delete_settle_rechecks`, `guest_lockdown_of` -- must answer through
    # this wrapper: the review's runners run on the gate, so a marker the
    # wrapper swallowed would silently revert that backend's behavior
    # (the 2026-12-09 round-1 review's Major). A new backend marker needs
    # its property here beside these two.
    @property
    def wakefulness(self) -> str:
        """The wakefulness mechanism of the adapter this gate wraps: a
        wrapper answers for the backend it wraps, so a caller that reads
        the gate sees the same answer the adapter's own marker gives."""
        return wakefulness_of(self._api)

    @property
    def guest_lockdown(self) -> bool:
        """Whether the adapter this gate wraps needs the in-guest
        lockdown: a wrapper that swallowed this marker would run a
        Sprites 2 review with raw-IP egress open."""
        return guest_lockdown_of(self._api)

    @property
    def delete_settle_rechecks(self) -> int:
        """The delete settle re-checks of the adapter this gate wraps,
        validated the way the runner's own read validates them."""
        return _delete_settle_rechecks(self._api)


def review_gate(
    api: SpritesApi,
    *,
    clock: Clock,
    deadline: float,
    reserve_s: float,
    telemetry: Telemetry | None,
    sleep: Callable[[float], None] | None = None,
) -> ReviewGate | None:
    """The review's gate over `api`, or None when the api is not a live
    Sprites client: a client that names no org gets no gate, so the
    fakes and the local runner keep the behavior they test, and the
    gate's own tests bring the gate in through the org identity they
    name. The limiter is the org's shared one for this process; the cap
    it was built with stands for the process's lifetime, because a cap
    that moves under queued reviews is not a cap."""
    key = org_key(api)
    if key is None:
        return None
    limiter = limiter_for(
        key, running_limit=lambda: running_limit_of(api), telemetry=telemetry
    )
    return ReviewGate(api, limiter, clock, deadline, reserve_s, telemetry, sleep=sleep)


def reset_registry() -> None:
    """Empty the limiter registry: the tests' seam, the same shape
    `call_facts.reset_events` gives the suite -- a per-process registry
    needs a per-test emptying, and the seam lives beside the state it
    empties."""
    with _registry_lock:
        _limiters.clear()
        _key_locks.clear()
