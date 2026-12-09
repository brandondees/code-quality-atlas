# SPDX-License-Identifier: MIT
"""The org-wide Sprite gate: the slot cap, its fair queue, the 429
waits the gate hangs on a review's create, and where the cap's number
comes from. Unit tests on the gate itself; every test here is offline
-- no network, no live model, no Sprite."""

from __future__ import annotations

import threading
import time

import pytest

from atlas_reviewer import sprite_gate
from atlas_reviewer.ports import RateLimitedError
from atlas_reviewer.runner import RETRY_AFTER_CAP_S
from atlas_reviewer.sprite_gate import (
    CONCURRENT_LIMIT_CODE,
    RATE_LIMIT_CODE,
    ReviewGate,
    SpriteSlot,
    SpriteSlotLimiter,
    limiter_for,
    org_key,
    reset_registry,
    review_gate,
    running_limit_of,
)
from atlas_reviewer.telemetry import Telemetry

from .helpers import FakeClock, LocalSprites


@pytest.fixture(autouse=True)
def _fresh_org_registry(monkeypatch):
    """Each test's org starts from a fresh registry and no sprite env:
    a limiter a previous test built must not hand this test its cap."""
    monkeypatch.delenv(sprite_gate.RUNNING_LIMIT_ENV, raising=False)
    monkeypatch.delenv(sprite_gate.HEADROOM_ENV, raising=False)
    reset_registry()
    yield
    reset_registry()


class OrgSprites(LocalSprites):
    """A local runner that names its org, so a review gates it, and can
    name (or refuse to name) the org's running limit the way the live
    `GET /v1/sprites` body does."""

    org_key = "sprites-org-under-test"

    def __init__(self, running_limit=None):
        super().__init__()
        self._running_limit = running_limit

    def org_limits(self):
        if self._running_limit is None:
            return {"sprites": [], "warm_limit": 5}
        return {
            "sprites": [],
            "running_limit": self._running_limit,
            "warm_limit": 5,
        }


def test_the_gate_waits_a_concurrent_429_out_and_tries_again():
    """A concurrent-capacity 429 is waited out on the create backoff's
    schedule -- bounded waits, half-jitter -- and the same create is
    tried again; the create that succeeds ends the loop."""
    attempts: list[str] = []
    waits: list[float] = []

    class Busy:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            attempts.append(name)
            if len(attempts) == 1:
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    error_code=CONCURRENT_LIMIT_CODE,
                )

    gate = ReviewGate(
        Busy(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
        sleep=waits.append,
    )  # fmt: skip
    gate.create("cqa-rev-x")
    # The first scheduled wait: 2s, half-jittered into [1, 2].
    assert attempts == ["cqa-rev-x", "cqa-rev-x"]
    assert len(waits) == 1 and 1.0 <= waits[0] <= 2.0, waits


def test_a_creation_rate_429_waits_what_the_body_names():
    """A `sprite_creation_rate_limited` 429 names `retry_after_seconds`,
    and that -- not the schedule -- is the wait, honored to at most a
    tenth more so pooled callers do not retry in step."""
    waits: list[float] = []
    state = {"n": 0}

    class Throttled:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            state["n"] += 1
            if state["n"] == 1:
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    retry_after=7.0,
                    error_code=RATE_LIMIT_CODE,
                )

    gate = ReviewGate(
        Throttled(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
        sleep=waits.append,
    )  # fmt: skip
    gate.create("cqa-rev-x")
    assert state["n"] == 2
    assert len(waits) == 1 and 7.0 <= waits[0] <= 7.7, waits


def test_a_creation_rate_429s_huge_wait_is_capped():
    """One huge `retry_after_seconds` cannot park the lens's whole
    deadline in a single wait: the same cap the create schedule honors
    (`RETRY_AFTER_CAP_S`) bounds the gate's wait too."""
    waits: list[float] = []
    state = {"n": 0}

    class Throttled:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            state["n"] += 1
            if state["n"] == 1:
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    retry_after=100_000.0,
                    error_code=RATE_LIMIT_CODE,
                )

    gate = ReviewGate(
        Throttled(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
        sleep=waits.append,
    )  # fmt: skip
    gate.create("cqa-rev-x")
    assert len(waits) == 1 and waits[0] <= RETRY_AFTER_CAP_S * 1.1, waits


def test_a_body_whose_retryable_is_false_is_final_without_a_wait():
    """The server's own word that no retry would succeed ends the create
    at once -- the #1034 rule the gate keeps, however full the org is."""
    attempts: list[str] = []
    waits: list[float] = []

    class Final:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            attempts.append(name)
            exc = RateLimitedError(
                "Sprites HTTP 429 for POST /v1/sprites",
                error_code=CONCURRENT_LIMIT_CODE,
            )
            exc.retryable = False
            raise exc

    gate = ReviewGate(
        Final(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
        sleep=waits.append,
    )  # fmt: skip
    with pytest.raises(RateLimitedError):
        gate.create("cqa-rev-x")
    assert attempts == ["cqa-rev-x"] and waits == []


def test_a_create_that_outlives_the_reserve_is_exhausted():
    """When the queue's time runs out -- the review's wall less the
    reserve the lens's own work needs -- the create stops waiting and
    raises the queue's own refusal, however many 429s came before."""
    clock = FakeClock()
    attempts: list[str] = []

    class Full:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            attempts.append(name)
            raise RateLimitedError(
                "Sprites HTTP 429 for POST /v1/sprites",
                error_code=CONCURRENT_LIMIT_CODE,
            )

    gate = ReviewGate(
        Full(), SpriteSlotLimiter(1), clock, 600.0, 300.0, None,
        sleep=clock.advance,
    )  # fmt: skip
    with pytest.raises(sprite_gate.SpriteQueueExhausted):
        gate.create("cqa-rev-x")
    # The waits double from 2s capped at 60s, each half-jittered, so the
    # clock crosses the reserve somewhere in the schedule's second
    # minute of waits; the exact count is the jitter's, the exhaustion
    # is not.
    assert 2 <= len(attempts) <= 20, len(attempts)
    assert clock.monotonic() >= 300.0, clock.monotonic()


# ------------------------------------------------------------- the limiter


def test_the_slot_queue_is_served_in_arrival_order():
    """A slot freed goes to the waiter that queued first, not to the
    caller that happened to wake first -- the fair order the lens queue
    stands on."""
    limiter = SpriteSlotLimiter(1)
    assert limiter.acquire(lambda: 10.0)
    order: list[str] = []
    lock = threading.Lock()
    arrived_second, arrived_third = threading.Event(), threading.Event()
    done_second, done_third = threading.Event(), threading.Event()

    def waiter(name, arrived, done):
        arrived.set()
        got = limiter.acquire(lambda: 10.0)
        with lock:
            order.append(name if got else f"{name}-refused")
        done.set()

    second = threading.Thread(
        target=waiter, args=("second", arrived_second, done_second)
    )
    third = threading.Thread(target=waiter, args=("third", arrived_third, done_third))
    second.start()
    arrived_second.wait(5)
    while limiter.waiting < 1:
        time.sleep(0.01)
    third.start()
    arrived_third.wait(5)
    while limiter.waiting < 2:
        time.sleep(0.01)
    limiter.release()
    done_second.wait(5)
    limiter.release()
    done_third.wait(5)
    second.join(5)
    third.join(5)
    assert order == ["second", "third"], order


def test_a_zero_named_wait_paces_on_the_schedule():
    """A server-named wait below the schedule's base paces nothing -- a
    0-named wait would turn the create into an unbounded request spin
    against the very scarcity the gate waits out -- so the schedule's
    own jittered wait stands in. Kills the raw honor: the wait would be
    exactly the server's 0 and the create would spin."""
    waits: list[float] = []
    state = {"n": 0}

    class ZeroNamed:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            state["n"] += 1
            if state["n"] == 1:
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    retry_after=0.0,
                    error_code=RATE_LIMIT_CODE,
                )

    gate = ReviewGate(
        ZeroNamed(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
        sleep=waits.append,
    )  # fmt: skip
    gate.create("cqa-rev-x")
    assert state["n"] == 2
    assert len(waits) == 1 and 1.0 <= waits[0] <= 2.0, waits


def test_a_named_wait_at_or_above_the_schedule_base_is_honored():
    """The floor is the schedule's base, not a clamp on every server
    number: a creation-rate 429 naming 3s is waited 3s (to a tenth more),
    not the schedule's shorter wait."""
    waits: list[float] = []
    state = {"n": 0}

    class ThreeNamed:
        org_key = "sprites-org-unit"

        def org_limits(self):
            return {"running_limit": 10}

        def create(self, name):
            state["n"] += 1
            if state["n"] == 1:
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    retry_after=3.0,
                    error_code=RATE_LIMIT_CODE,
                )

    gate = ReviewGate(
        ThreeNamed(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
        sleep=waits.append,
    )  # fmt: skip
    gate.create("cqa-rev-x")
    assert len(waits) == 1 and 3.0 <= waits[0] <= 3.3, waits


def test_concurrent_first_touch_fires_one_probe_and_one_event():
    """Concurrent first-touches of one org resolve the cap single-flight:
    one fleet read, one `cap resolved` event, one limiter -- not one
    apiece per racing review."""
    probes = {"n": 0}
    lock = threading.Lock()

    def probe():
        with lock:
            probes["n"] += 1
        time.sleep(0.05)
        return 6

    telemetry = Telemetry(FakeClock(), None)
    results: list[object] = []

    def touch():
        results.append(
            limiter_for("sprites-org-race", running_limit=probe, telemetry=telemetry)
        )

    threads = [threading.Thread(target=touch) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert probes["n"] == 1, probes
    events = [
        event for event in telemetry.events if event.step == "cap resolved"
    ]  # fmt: skip
    assert len(events) == 1
    assert all(same is results[0] for same in results)


def test_a_waiter_whose_time_runs_out_leaves_the_line():
    """A queued lens whose remaining time is gone leaves the queue and
    reports it, so its own NOT RUN handling owns the wait's end instead
    of parking on a slot that never frees."""
    limiter = SpriteSlotLimiter(1)
    assert limiter.acquire(lambda: 10.0)
    checks = {"n": 0}

    def remaining():
        checks["n"] += 1
        return 1.0 if checks["n"] == 1 else 0.0

    assert limiter.acquire(remaining) is False
    assert limiter.waiting == 0
    limiter.release()
    assert limiter.acquire(lambda: 1.0)


def test_a_double_release_cannot_steal_another_lens_slot():
    """A slot's release is once: a caller that both releases explicitly
    and releases in a `finally` must not decrement the slot another lens
    holds -- the old clamping release absorbed the second call and lent
    the difference to the next acquirer, so the process ran past its cap
    with nothing saying so."""
    limiter = SpriteSlotLimiter(2)
    assert limiter.acquire(lambda: 1.0)
    assert limiter.acquire(lambda: 1.0)
    slot = SpriteSlot(limiter)
    slot.release()
    slot.release()  # the second is a no-op, not another decrement
    third = limiter.acquire(lambda: 1.0)
    fourth = limiter.acquire(lambda: 0.0)
    assert third and fourth is False


def test_a_release_with_nothing_held_is_refused():
    """A release with no slot held is a programming error the limiter
    refuses to absorb: the count falling under what is really held would
    run the process past its cap with nothing saying so."""
    limiter = SpriteSlotLimiter(1)
    with pytest.raises(ValueError, match="not held"):
        limiter.release()


def test_the_cap_resolution_names_its_source_once():
    """The cap that landed, and the source that set it, are one telemetry
    event at the limiter's creation -- so a cap pinned by a failed probe
    is visible as the default it fell back to -- and a later review that
    shares the limiter resolves nothing again."""
    telemetry = Telemetry(FakeClock(), None)
    limiter_for("sprites-org-src", running_limit=lambda: 6, telemetry=telemetry)
    events = [
        event for event in telemetry.events if event.step == "cap resolved"
    ]  # fmt: skip
    assert len(events) == 1
    assert events[0].fields["source"] == "api"
    assert events[0].fields["limit"] == 4  # the org's 6 less 2 of headroom
    limiter_for("sprites-org-src", running_limit=lambda: 6, telemetry=telemetry)
    assert len(events) == 1


def test_the_cap_resolution_names_the_default_a_failed_probe_fell_back_to():
    telemetry = Telemetry(FakeClock(), None)
    limiter_for("sprites-org-src2", running_limit=lambda: None, telemetry=telemetry)
    events = [
        event for event in telemetry.events if event.step == "cap resolved"
    ]  # fmt: skip
    assert len(events) == 1
    assert events[0].fields["source"] == "default"
    assert events[0].fields["limit"] == 8  # the default 10 less 2 of headroom


# ------------------------------------------------------- the cap's source


def test_the_cap_comes_from_the_api_read_when_the_setting_is_unset():
    """`GET /v1/sprites` names the org's `running_limit`, and that read
    -- less the headroom -- is the process's cap when no setting says
    otherwise."""
    limiter = limiter_for("sprites-org-read", running_limit=lambda: 6)
    assert limiter.limit == 4  # the org's 6 less 2 of headroom


def test_the_setting_wins_over_the_api_read(monkeypatch):
    """An operator's own number for the org beats the API's read: the
    setting is how a deployment says what the API cannot be trusted to
    say about its own plan."""
    monkeypatch.setenv(sprite_gate.RUNNING_LIMIT_ENV, "3")
    limiter = limiter_for("sprites-org-read", running_limit=lambda: 6)
    assert limiter.limit == 1  # the setting's 3 less 2 of headroom


def test_an_api_read_that_fails_falls_back_to_the_default():
    """A fleet read the client cannot make -- or one whose body names no
    readable limit -- is no cap at all: the plan's default stands, and
    the review is not lost to a failed probe."""
    assert running_limit_of(OrgSprites(running_limit=None)) is None
    limiter = limiter_for("sprites-org-fallback", running_limit=lambda: None)
    assert limiter.limit == 8  # the default 10 less 2 of headroom


def test_a_body_without_a_readable_limit_is_not_used():
    """`running_limit` must be a positive integer for the gate to cap on
    it: a null (the document types the field integer-or-null), a string,
    a boolean, a missing key or a failed read all leave the read
    unused."""

    class Shaped:
        org_key = "sprites-org-shaped"

        def __init__(self, body):
            self._body = body

        def org_limits(self):
            return self._body

    for body in (
        {},
        {"running_limit": None},
        {"running_limit": "6"},
        {"running_limit": True},
        {"running_limit": 0},
        {"running_limit": -2},
    ):
        assert running_limit_of(Shaped(body)) is None, body
    assert running_limit_of(Shaped({"running_limit": 6})) == 6


def test_the_headroom_setting_is_validated(monkeypatch):
    monkeypatch.setenv(sprite_gate.HEADROOM_ENV, "-1")
    with pytest.raises(ValueError, match="ATLAS_SPRITES_HEADROOM"):
        limiter_for("sprites-org-headroom")
    monkeypatch.setenv(sprite_gate.HEADROOM_ENV, "not-a-number")
    with pytest.raises(ValueError, match="ATLAS_SPRITES_HEADROOM"):
        limiter_for("sprites-org-headroom")
    monkeypatch.setenv(sprite_gate.HEADROOM_ENV, "0")
    assert limiter_for("sprites-org-headroom").limit == 10


def test_a_running_limit_setting_is_validated(monkeypatch):
    monkeypatch.setenv(sprite_gate.RUNNING_LIMIT_ENV, "0")
    with pytest.raises(ValueError, match="ATLAS_SPRITES_RUNNING_LIMIT"):
        limiter_for("sprites-org-zero")
    monkeypatch.setenv(sprite_gate.RUNNING_LIMIT_ENV, "ten")
    with pytest.raises(ValueError, match="ATLAS_SPRITES_RUNNING_LIMIT"):
        limiter_for("sprites-org-zero")


def test_one_org_shares_one_limiter_and_another_gets_its_own():
    """The registry is keyed by the org: two reviews of one org queue on
    one line; a second org's reviews -- the fork flow's -- queue on
    their own and never wait on the first org's slots."""
    first = limiter_for("sprites-org-a")
    second = limiter_for("sprites-org-a")
    other = limiter_for("sprites-org-b")
    assert first is second and first is not other


def test_a_client_that_names_no_org_gets_no_gate():
    """A fake or the local runner names no org, so it gets no gate and
    keeps the behavior the rest of the suite tests it for."""
    assert org_key(LocalSprites()) is None
    gateless = review_gate(
        LocalSprites(), clock=FakeClock(), deadline=1.0, reserve_s=0.0,
        telemetry=None,
    )  # fmt: skip
    assert gateless is None


def test_a_slot_worth_naming_is_recorded():
    """A wait the queue granted after real time is the telemetry's: one
    event with the wait's own seconds, tagged with the lens that
    waited."""
    clock = FakeClock()

    class SlowLimiter:
        limit = 1

        def acquire(self, remaining):
            clock.advance(5.0)
            return True

        def release(self):
            pass

    telemetry = Telemetry(clock, None)
    gate = ReviewGate(
        LocalSprites(), SlowLimiter(), clock, 600.0, 300.0, telemetry,
    )  # fmt: skip
    slot = gate.acquire_slot("tracing-correctness-and-invariants")
    assert slot is not None
    waited = [
        event for event in telemetry.events
        if event.phase == "sprite slot" and event.step == "waited"
    ]  # fmt: skip
    assert len(waited) == 1
    assert waited[0].fields["waited_s"] == 5.0
    assert waited[0].fields["purpose"] == "tracing-correctness-and-invariants"
    slot.release()


def test_a_queue_that_runs_out_records_its_exhaustion():
    clock = FakeClock()

    class FullLimiter:
        limit = 1

        def acquire(self, remaining):
            return False

        def release(self):
            pass

    telemetry = Telemetry(clock, None)
    gate = ReviewGate(
        LocalSprites(), FullLimiter(), clock, 600.0, 300.0, telemetry,
    )  # fmt: skip
    assert gate.acquire_slot("tracing-correctness-and-invariants") is None
    exhausted = [
        event for event in telemetry.events
        if event.phase == "sprite slot" and event.step == "queue exhausted"
    ]  # fmt: skip
    assert len(exhausted) == 1
