# SPDX-License-Identifier: MIT
"""The org-wide Sprite gate: the slot cap, its fair queue, and the 429
waits the gate hangs on a review's create. The integration tests run
real reviews through the coordinator against a fake Sprites org; every
test here is offline -- no network, no live model, no Sprite."""

from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest

from atlas_reviewer import sprite_gate
from atlas_reviewer.attestation import LensState
from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.coordinator import (
    HALTED_REASON,
    SPRITE_QUEUE_REASON,
    SPRITE_QUEUE_REPROVISION_REASON,
    _provisioned_report,
    _start_background_sweep,
)
from atlas_reviewer.domain import (
    CleanupStatus,
    RunnerReport,
    RunnerStatus,
)
from atlas_reviewer.fakes import MemoryLedger, ScriptedLensModel
from atlas_reviewer.lens_loop import SharedSweep, Spend
from atlas_reviewer.ports import (
    BoundaryError,
    ByokRefusedError,
    RateLimitedError,
    RefusedError,
)
from atlas_reviewer.redact import Redactor, redact
from atlas_reviewer.runner import (
    RETRY_AFTER_CAP_S,
    TOOLCHAIN_ROOT,
    CreateRefusedError,
    lens_runner_name,
)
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

from .agentic import BODY, LENS, LIMITS, READ_ALL, TOP, tools
from .helpers import HEAD, OLD, FakeClock, LocalSprites, StubLibrary, source_tarball
from .test_coordinator import (
    EVENT,
    OTHER,
    OTHER_BODY,
    PLAN,
    PLAN_BODIES,
    _acknowledge,
    _lenses,
)


@pytest.fixture(autouse=True)
def _fresh_org_registry(monkeypatch):
    """Each test's org starts from a fresh registry and no sprite env:
    a limiter a previous test built must not hand this test its cap."""
    monkeypatch.delenv(sprite_gate.RUNNING_LIMIT_ENV, raising=False)
    monkeypatch.delenv(sprite_gate.HEADROOM_ENV, raising=False)
    reset_registry()
    yield
    reset_registry()


def _scripted(count):
    return [ScriptedLensModel([READ_ALL, _acknowledge]) for _ in range(count)]


class OrgSprites(LocalSprites):
    """A local runner that names its org, so a review gates it, and can
    name (or refuse to name) the org's running limit the way the live
    `GET /v1/sprites` body does. `alive` is the Sprites created and not
    yet deleted -- the org's running count as its own API would see it."""

    org_key = "sprites-org-under-test"

    def __init__(self, running_limit=None, hold=None):
        super().__init__()
        self._running_limit = running_limit
        self._hold = hold
        self.alive: set[str] = set()
        self.peak = 0

    def org_limits(self):
        if self._running_limit is None:
            return {"sprites": [], "warm_limit": 5}
        return {
            "sprites": [],
            "running_limit": self._running_limit,
            "warm_limit": 5,
        }

    def create(self, name):
        super().create(name)
        with self._lock:
            self.alive.add(name)
            self.peak = max(self.peak, len(self.alive))
        if self._hold is not None:
            self._hold.wait(30)

    def delete(self, name):
        super().delete(name)
        with self._lock:
            self.alive.discard(name)

    def alive_count(self) -> int:
        with self._lock:
            return len(self.alive)


# ----------------------------------------------------------------- the cap


def test_a_plan_wider_than_the_cap_runs_every_lens_under_the_cap(tmp_path, monkeypatch):
    """The org allows fewer running Sprites than the plan has lenses:
    every lens still runs to completion, and no moment holds more than
    the cap's Sprites alive at once -- the lenses beyond the cap queue
    on the gate's line instead of all hammering create. Kills the
    ungated fan-out: with the gate reverted, the plan's creates are all
    in flight together and the peak passes the cap."""
    cap = 2
    monkeypatch.setenv(sprite_gate.RUNNING_LIMIT_ENV, "4")
    hold = threading.Event()
    reached = threading.Event()
    sprites = OrgSprites(hold=hold)  # the org's 4 less 2 of headroom
    limiter = limiter_for(sprites.org_key)
    models = _scripted(len(PLAN))

    watcher_started = threading.Event()

    def watcher():
        watcher_started.set()
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if sprites.alive_count() == cap and limiter.waiting == len(PLAN) - cap:
                reached.set()
                hold.set()
                return
            time.sleep(0.01)

    thread = threading.Thread(target=watcher)
    thread.start()
    watcher_started.wait(30)
    try:
        result, _ = _lenses(
            tmp_path, PLAN, models[0], models=models,
            limits=replace(LIMITS, pool_size=len(PLAN)),
            library=StubLibrary(PLAN_BODIES), sprites=sprites,
        )  # fmt: skip
    finally:
        hold.set()
        thread.join(30)
    assert reached.is_set(), (sprites.peak, limiter.waiting)
    assert sprites.peak == cap, sprites.peak
    assert result.coverage_complete
    assert all(lens.state is LensState.CLEAN for lens in result.lenses)
    created = [call for call in sprites.calls if call[0] == "create"]
    assert len(created) == len(PLAN)


def test_two_reviews_in_one_process_queue_on_one_limiter(tmp_path, monkeypatch):
    """Two reviews running in one process against one org share the
    gate's limiter: between them, never more than the cap's Sprites at
    once, and every lens of both reviews still runs. Kills a limiter
    per review: with each review capping itself alone, the two reviews'
    creates overlap past the org's cap and the peak assertion fails."""
    monkeypatch.setenv(sprite_gate.RUNNING_LIMIT_ENV, "1")
    monkeypatch.setenv(sprite_gate.HEADROOM_ENV, "0")
    hold = threading.Event()
    reached = threading.Event()
    sprites = OrgSprites(hold=hold)
    limiter = limiter_for(sprites.org_key)

    watcher_started = threading.Event()

    def watcher():
        watcher_started.set()
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if sprites.alive_count() == 1 and limiter.waiting == 3:
                reached.set()
                hold.set()
                return
            time.sleep(0.01)

    def one_review(root):
        root.mkdir()
        result, _ = _lenses(
            root, [LENS, OTHER], _scripted(2)[0], models=_scripted(2), pool=2,
            library=StubLibrary({LENS: BODY, OTHER: OTHER_BODY}), sprites=sprites,
        )  # fmt: skip
        return result

    outcomes: dict[str, object] = {}
    errors: list[BaseException] = []

    def review(name, root):
        try:
            outcomes[name] = one_review(root)
        except BaseException as exc:  # noqa: BLE001 - reported, not swallowed
            errors.append(exc)

    watcher_thread = threading.Thread(target=watcher)
    watcher_thread.start()
    watcher_started.wait(30)
    first = threading.Thread(target=review, args=("first", tmp_path / "first"))
    second = threading.Thread(target=review, args=("second", tmp_path / "second"))
    try:
        first.start()
        second.start()
        first.join(60)
        second.join(60)
    finally:
        hold.set()
        watcher_thread.join(30)
    assert not errors, errors
    assert reached.is_set(), (sprites.peak, limiter.waiting)
    assert sprites.peak == 1, sprites.peak
    for name in ("first", "second"):
        result = outcomes[name]
        assert result.coverage_complete
        assert all(lens.state is LensState.CLEAN for lens in result.lenses)


def test_a_lens_whose_slot_queue_runs_out_never_starts(tmp_path):
    """The org's cap is held elsewhere for the whole queue window: the
    lens is NOT RUN with the queue's reason and never provisions -- it
    does not run on outside the cap the queue exists to keep. Kills the
    fall-through: with the slot's None read as merely 'no release
    needed', this lens provisions and runs with no slot held, outside
    the cap, and its create calls appear."""
    clock = FakeClock()

    class FullLimiter(SpriteSlotLimiter):
        def __init__(self):
            super().__init__(1)

        def acquire(self, remaining):
            return False

    sprite_gate._limiters[OrgSprites.org_key] = FullLimiter()
    sprites = OrgSprites()
    models = _scripted(3)
    telemetry = Telemetry(clock, None)
    result, _ = _lenses(
        tmp_path, [LENS], models[0], models=models,
        sprites=sprites, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    lens = result.lenses[0]
    assert lens.state is LensState.NOT_RUN
    assert lens.reason == SPRITE_QUEUE_REASON
    assert result.coverage_complete is False
    assert [call for call in sprites.calls if call[0] == "create"] == []
    exhausted = [
        event for event in telemetry.events
        if event.phase == "sprite slot" and event.step == "queue exhausted"
    ]  # fmt: skip
    assert len(exhausted) >= 1


def test_a_queue_that_runs_out_on_the_reprovision_says_the_reprovision(
    tmp_path, monkeypatch
):
    """The lens's first runner provisions, then fails before the lens's
    first model call; the re-provision's create waits out an org that
    stays full and runs out of queue time: the lens is NOT RUN with the
    re-provision's own reason -- "not started" would be false for a lens
    whose first runner ran -- and the note naming the first runner is
    what the draft keeps. Kills the bare re-raise: the queue's
    not-started reason rendered for a lens that ran, and the first
    runner's note was dropped."""
    clock = FakeClock()
    state = {"creates": 0, "write_refusals": 1}

    class FirstFailsThenFull(OrgSprites):
        def create(self, name):
            state["creates"] += 1
            if state["creates"] == 1:
                return super().create(name)
            # The re-provision's create: the org stays full to the end
            # of the queue's time, and the Sprite is never made.
            self._record("create", name)
            raise RateLimitedError(
                "Sprites HTTP 429 for POST /v1/sprites",
                error_code=CONCURRENT_LIMIT_CODE,
            )

        def write_file(self, name, path, data, timeout_s=None):
            if state["write_refusals"] > 0 and ".tar.gz" in path:
                state["write_refusals"] -= 1
                self._record("write_file", name, path)
                raise RefusedError("Sprites HTTP 403 for PUT /v1/sprites/x/fs/write")
            return super().write_file(name, path, data, timeout_s)

    def fake_sleep(seconds):
        clock.advance(seconds)

    monkeypatch.setattr(sprite_gate, "_sleep", fake_sleep)
    telemetry = Telemetry(clock, None)
    models = _scripted(3)
    result, _ = _lenses(
        tmp_path, [LENS], models[0], models=models,
        sprites=FirstFailsThenFull(), clock=clock, telemetry=telemetry,
    )  # fmt: skip
    lens = result.lenses[0]
    assert lens.state is LensState.NOT_RUN
    assert lens.reason == SPRITE_QUEUE_REPROVISION_REASON
    assert "re-provision" in (lens.reprovision_note or ""), lens.reprovision_note
    # The first runner ran and was destroyed verified; the re-provision's
    # queued-out create made nothing and cleans up as NOT_CREATED -- and
    # neither runner reports the DESTROY_UNVERIFIED an unknown outcome
    # would render for the queue's exhaustion.
    destroy_outcomes = [
        event.fields["cleanup"]
        for event in telemetry.events
        if event.phase == "destroy" and event.step == "outcome"
    ]  # fmt: skip
    assert CleanupStatus.NOT_CREATED.value in destroy_outcomes, destroy_outcomes
    assert CleanupStatus.DESTROY_UNVERIFIED.value not in destroy_outcomes, (
        destroy_outcomes
    )  # fmt: skip


def test_a_halted_review_spends_no_reprovision():
    """A halt that lands between the first runner's failure and the
    re-provision leaves the re-provision unspent: no second create is
    even attempted, and the note names the halt instead of a fresh
    Sprite. Kills the unguarded re-provision: the second provision call
    would run and the halt note would never appear."""
    spend = Spend(LIMITS.resolve())
    provisioned: list[int] = []

    def provision():
        provisioned.append(1)
        return RunnerReport(
            RunnerStatus.FAILED,
            CleanupStatus.DESTROYED_VERIFIED,
            "cqa-rev-x",
            "the runner failed",
        )

    spend.halt("model key out of credit")
    report, note, earlier = _provisioned_report(
        provision,
        turns=(),
        deadline=FakeClock().monotonic() + 600.0,
        clock=FakeClock(),
        scrub=redact,
        telemetry=None,
        lens=LENS,
        spend=spend,
    )
    assert provisioned == [1]
    assert report.status is RunnerStatus.FAILED
    assert "halted" in note, note
    # The standing report is not also an earlier one: it would be listed twice.
    assert earlier == ()


def test_a_halted_review_spends_no_reprovision_on_a_refused_first_create():
    """A halt that lands before a refused first create is answered leaves
    the re-provision unspent: the refusal propagates as the first
    create's own, and no second create is attempted. Kills the refused
    branch's halt clause: without it the second provision call runs, so
    two creates are counted and the refusal that propagates is the
    re-provision's own subclass -- which a bare `pytest.raises` on the
    base class would still accept, so the count and the exact type are
    what fail."""
    spend = Spend(LIMITS.resolve())
    provisioned: list[int] = []

    def provision():
        provisioned.append(1)
        raise CreateRefusedError("refused")

    spend.halt("model key out of credit")
    with pytest.raises(CreateRefusedError) as excinfo:
        _provisioned_report(
            provision,
            turns=(),
            deadline=FakeClock().monotonic() + 600.0,
            clock=FakeClock(),
            scrub=redact,
            telemetry=None,
            lens=LENS,
            spend=spend,
        )
    assert provisioned == [1]
    assert type(excinfo.value) is CreateRefusedError


def test_a_sweep_thread_starting_after_a_halt_creates_nothing():
    """A halt that lands between the review's off-decision and the sweep
    thread's start stops the sweep too: no Sprite is created for an
    optional pre-pass of a review that stopped, and the waiting lenses
    read a finished memo instead of parking."""
    spend = Spend(LIMITS.resolve())
    sprites = OrgSprites()
    telemetry = Telemetry(FakeClock(), None)
    trees = SourceTrees(
        source_tarball(SWEEP_BASE_FILES, TOP),
        source_tarball(SWEEP_HEAD_FILES, TOP),
        OLD,
        HEAD,
    )

    class HaltingClaim(SharedSweep):
        """The memo whose claim is the moment the halt lands: the review's
        own off-decision has already passed, so the thread launch is the
        next reader of the halt."""

        def claim_background(self):
            spend.halt("model key out of credit")
            return True

    shared = HaltingClaim()
    _start_background_sweep(
        EVENT,
        SWEEP_DIFF,
        trees,
        (LENS,),
        shared,
        sprites=sprites,
        runner_ledger=MemoryLedger(),
        redactor=Redactor(),
        clock=FakeClock(),
        telemetry=telemetry,
        deadline=FakeClock().monotonic() + 600.0,
        gate=None,
        create_retries=0,
        bridge_root="/tmp/does-not-matter",
        setup=None,
        python_candidates=None,
        toolchain=None,
        toolchain_root=TOOLCHAIN_ROOT,
        spend=spend,
        changed=frozenset({"clamp.py"}),
    )
    for thread in threading.enumerate():
        if thread.name == "atlas-mutant-sweep":
            thread.join(30)
    assert [call for call in sprites.calls if call[0] == "create"] == []
    skipped = [
        event for event in telemetry.events
        if event.phase == "mutant sweep" and event.step == "background skipped"
    ]  # fmt: skip
    assert len(skipped) == 1, [event.step for event in telemetry.events]


def test_a_halt_that_lands_during_the_slot_wait_never_provisions(tmp_path, monkeypatch):
    """A halt that lands while a lens queues for its slot is observed at
    the grant: the granted lens is NOT RUN with the halt's reason and
    provisions no Sprite -- the review that stopped does not spend the
    org's capacity on a run it will never use. Kills the grant-time gap:
    with the halt check left at the worker's start only, the queued lens
    provisions and creates the moment its slot frees."""
    monkeypatch.setenv(sprite_gate.RUNNING_LIMIT_ENV, "1")
    monkeypatch.setenv(sprite_gate.HEADROOM_ENV, "0")
    refusal = ByokRefusedError("refusing the review: byok")
    sprites = OrgSprites()
    models = [ScriptedLensModel([refusal]), ScriptedLensModel([refusal])]
    result, _ = _lenses(
        tmp_path, [LENS, OTHER], models[0], models=models, pool=2,
        library=StubLibrary({LENS: BODY, OTHER: OTHER_BODY}), sprites=sprites,
    )  # fmt: skip
    created = [call for call in sprites.calls if call[0] == "create"]
    # One lens reached its provisioning before the halt; the queued one
    # was granted its slot after the stop and never provisioned.
    assert len(created) == 1, created
    not_run = [lens for lens in result.lenses if lens.state is LensState.NOT_RUN]
    failed = [lens for lens in result.lenses if lens.state is LensState.FAILED]
    assert len(not_run) == 1 and len(failed) == 1
    assert not_run[0].reason == HALTED_REASON


# ------------------------------------------------------- the 429 wait path


def test_a_concurrent_limit_429_that_clears_runs_the_lens(tmp_path, monkeypatch):
    """The org answers the create with `concurrent_sprite_limit_exceeded`
    twice, then has a slot: the lens waits the 429s out on the backoff's
    schedule and runs -- it is not skipped, and the waits are the
    telemetry's. Kills the old give-up: failing the create on the first
    429 leaves this lens NOT RUN and every assertion under it fails."""
    clock = FakeClock()
    waits: list[float] = []
    state = {"refusals": 2}

    class Busy(OrgSprites):
        def create(self, name):
            if state["refusals"] > 0:
                state["refusals"] -= 1
                # The attempt is seen, the Sprite is not made: a 429 is
                # the server declining to act, so the fake materializes
                # nothing for it -- the wrapper's retry finds the name
                # free, as the live server leaves it.
                self._record("create", name)
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    error_code=CONCURRENT_LIMIT_CODE,
                )
            return super().create(name)

    def fake_sleep(seconds):
        waits.append(seconds)
        clock.advance(seconds)

    monkeypatch.setattr(sprite_gate, "_sleep", fake_sleep)
    telemetry = Telemetry(clock, None)
    result, _ = _lenses(
        tmp_path, [LENS], _scripted(1)[0], models=_scripted(1),
        sprites=Busy(), clock=clock, telemetry=telemetry,
    )  # fmt: skip
    assert result.coverage_complete
    assert result.lenses[0].state is LensState.CLEAN
    # The create backoff's first two waits: 2s and 4s, half-jittered, so
    # the lens waited at least 3 of the clock's seconds before it ran.
    assert len(waits) == 2 and sum(waits) >= 3.0, waits
    waits_events = [
        event for event in telemetry.events
        if event.phase == "create" and event.step == "sprites 429 wait"
    ]  # fmt: skip
    assert [event.fields["attempt"] for event in waits_events] == [1, 2]
    assert all(event.fields["code"] == CONCURRENT_LIMIT_CODE for event in waits_events)


def test_a_429_that_never_clears_is_not_run_with_its_reason(tmp_path, monkeypatch):
    """The org stays full to the end of the queue's time: the lens counts
    as not run, its reason says the slot queue and not a failure, and the
    review cannot approve over it (`coverage_complete` false). The
    re-provision is not spent on a wall that cannot fund it. Kills the
    old shape: a lens that fails its creates with the same 429s renders
    the sandbox reason, or the review posts as if coverage held."""
    clock = FakeClock()

    class Full(OrgSprites):
        def create(self, name):
            # The attempt is seen, the Sprite is never made: the org
            # stays full, so the fake materializes nothing and every
            # retry finds the name free, as the live server leaves it.
            self._record("create", name)
            raise RateLimitedError(
                "Sprites HTTP 429 for POST /v1/sprites",
                error_code=CONCURRENT_LIMIT_CODE,
            )

    def fake_sleep(seconds):
        clock.advance(seconds)

    monkeypatch.setattr(sprite_gate, "_sleep", fake_sleep)
    telemetry = Telemetry(clock, None)
    result, _ = _lenses(
        tmp_path, [LENS], _scripted(3)[0], models=_scripted(3),
        sprites=Full(), clock=clock, telemetry=telemetry,
    )  # fmt: skip
    lens = result.lenses[0]
    assert lens.state is LensState.NOT_RUN
    assert lens.reason == SPRITE_QUEUE_REASON
    assert result.coverage_complete is False
    exhausted = [
        event for event in telemetry.events
        if event.phase == "create" and event.step == "sprite queue exhausted"
    ]  # fmt: skip
    assert len(exhausted) >= 1, [event.step for event in telemetry.events]
    # The exhausted create is definitive that nothing was made: the
    # destroyer reports NOT_CREATED -- the outcome returned to `not
    # started` on the refusal -- not the DESTROY_UNVERIFIED an unknown
    # outcome would render, and the ledger entry clears with it (the
    # runner's own suite pins that pairing), so no phantom may-exist
    # name and no `sweep --force-live` target survives a Sprite no 429
    # ever made.
    destroy_outcomes = [
        event.fields["cleanup"]
        for event in telemetry.events
        if event.phase == "destroy" and event.step == "outcome"
    ]  # fmt: skip
    assert destroy_outcomes and all(
        cleanup == CleanupStatus.NOT_CREATED.value for cleanup in destroy_outcomes
    ), destroy_outcomes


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


def test_another_orgs_first_touch_is_not_blocked_by_a_slow_probe():
    """One org's cap probe in flight does not hold up a different org's
    first touch: a mutant that holds the registry lock across the probe
    leaves org B waiting until org A's probe returns."""
    in_probe = threading.Event()
    release = threading.Event()

    def slow_probe():
        in_probe.set()
        release.wait(10)
        return 6

    slow = threading.Thread(
        target=limiter_for, args=("sprites-org-slow",), kwargs={"running_limit": slow_probe}
    )  # fmt: skip
    slow.start()
    try:
        assert in_probe.wait(10)
        done: list[object] = []
        other = threading.Thread(
            target=lambda: done.append(
                limiter_for("sprites-org-other", running_limit=lambda: 4)
            )
        )
        other.start()
        other.join(2)
        assert done, "org B's first touch waited on org A's probe"
    finally:
        release.set()
        slow.join(10)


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
    one line; a second org's key -- what the fork-per-lens flow's client
    will carry when its layers wire it -- queues on its own line and
    never waits on the first org's slots."""
    first = limiter_for("sprites-org-a")
    second = limiter_for("sprites-org-a")
    other = limiter_for("sprites-org-b")
    assert first is second and first is not other


def test_the_gate_delegates_the_fork_flow_operations():
    """The gate wraps the review's api without hiding it: the fork flow's
    three operations -- checkpoint, fork, keep-awake -- delegate to the
    wrapped api, so a gated beta review forks through the gate, and a
    Sprites 1 api's own typed refusal reaches the caller as itself
    instead of the gate inventing an answer."""
    calls: list[str] = []

    class Recording:
        org_key = "sprites-org-unit"

        def checkpoint(self, name, checkpoint_id, timeout_s):
            calls.append(("checkpoint", checkpoint_id))
            return checkpoint_id

        def fork(self, name, checkpoint_id, new_name, timeout_s):
            calls.append(("fork", new_name))
            return new_name

        def keep_awake(self, name, duration_ms):
            calls.append(("keep-awake", duration_ms))

    gate = ReviewGate(
        Recording(), SpriteSlotLimiter(1), FakeClock(), 600.0, 300.0, None,
    )  # fmt: skip
    assert gate.checkpoint("cqa-rev-x", "review", 60.0) == "review"
    assert gate.fork("cqa-rev-x", "review", "cqa-rev-y", 60.0) == "cqa-rev-y"
    gate.keep_awake("cqa-rev-x", 600_000)
    assert calls == [
        ("checkpoint", "review"),
        ("fork", "cqa-rev-y"),
        ("keep-awake", 600_000),
    ]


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


# The sweep test's own change: a module whose `if` line the diff rewrites,
# so the review's background sweep has a spec to run.
SWEEP_BASE_FILES = {
    "clamp.py": b"def clamp(x):\n    if x > 10:\n        return 10\n    return x\n"
}
SWEEP_HEAD_FILES = {
    "clamp.py": b"def clamp(x):\n    if x >= 10:\n        return 10\n    return x\n"
}
SWEEP_DIFF = """diff --git a/clamp.py b/clamp.py
index 1111111..2222222 100644
--- a/clamp.py
+++ b/clamp.py
@@ -1,4 +1,4 @@
 def clamp(x):
-    if x > 10:
+    if x >= 10:
         return 10
     return x
"""
READ_CLAMP = tools(("diff_file", {"path": "clamp.py"}))


def test_the_bases_create_rides_the_gate_too(tmp_path, monkeypatch):
    """The base's own create -- the one the whole flow depends on -- goes
    through the same org gate as every lens's: a capacity 429 on the
    base's create waits the schedule out under the review's deadline and
    names the base in its event, instead of failing the prepare at the
    first 429 and silently dropping every lens to the per-lens path
    exactly when the org is loaded."""
    monkeypatch.setattr(sprite_gate, "_sleep", lambda seconds: None)
    base_name = lens_runner_name(EVENT, "fleet-base")
    state = {"base_refused": False}

    class BaseBusy(OrgSprites):
        def create(self, name):
            if name.startswith(base_name) and not state["base_refused"]:
                state["base_refused"] = True
                self._record("create", name)
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    error_code=CONCURRENT_LIMIT_CODE,
                )
            return super().create(name)

        def checkpoint(self, name, checkpoint_id, timeout_s):
            from atlas_reviewer.ports import BoundaryError

            raise BoundaryError("the test ends at the checkpoint")

    from atlas_reviewer.fleet import ReviewFleet

    clock = FakeClock()
    telemetry = Telemetry(clock, None)
    sprite_gate._limiters[OrgSprites.org_key] = SpriteSlotLimiter(10)
    fleet = ReviewFleet(BaseBusy(), MemoryLedger(), clock=clock, base_name=base_name)
    try:
        _result, _ = _lenses(
            tmp_path, [LENS], ScriptedLensModel([READ_ALL, _acknowledge]),
            diff=SWEEP_DIFF,
            the_trees=SourceTrees(
                source_tarball(SWEEP_BASE_FILES, TOP),
                source_tarball(SWEEP_HEAD_FILES, TOP),
                OLD,
                HEAD,
            ),
            library=StubLibrary({LENS: BODY}), sprites=BaseBusy(), fleet=fleet,
            telemetry=telemetry,
        )  # fmt: skip
    finally:
        fleet.dispose()
    waits = [
        event
        for event in telemetry.events
        if event.phase == "create"
        and event.step == "sprites 429 wait"
        and str(event.fields.get("runner", "")).startswith(base_name)
    ]
    assert len(waits) == 1, [
        (event.phase, event.step, dict(event.fields)) for event in telemetry.events
    ]


def test_a_gated_fleet_review_runs_checkpoint_fork_and_keep_awake_through_the_gate(
    tmp_path,
):
    """A fleet review of a gated org api drives the fork flow's three
    operations end to end: the base is checkpointed and leased awake, the
    lens's runner is forked from that checkpoint naming the base, and the
    fork is leased awake -- in that order -- and the api the fleet holds is the review's
    gate, not the raw client. Kills the wiring revert that drops the
    `fleet.api = sprites` hand-off: the operations would still run, but
    on the ungated client, and the fleet's api would not be the gate."""
    from atlas_reviewer.fleet import ReviewFleet

    base_name = lens_runner_name(EVENT, "fleet-base")
    ops: list[tuple[str, ...]] = []

    class Recording(OrgSprites):
        def checkpoint(self, name, checkpoint_id, timeout_s):
            ops.append(("checkpoint", name, checkpoint_id))
            return super().checkpoint(name, checkpoint_id, timeout_s)

        def fork(self, name, checkpoint_id, new_name, timeout_s):
            ops.append(("fork", name, checkpoint_id))
            return super().fork(name, checkpoint_id, new_name, timeout_s)

        def keep_awake(self, name, duration_ms):
            ops.append(("keep_awake", name))
            super().keep_awake(name, duration_ms)

    sprites = Recording()
    sprite_gate._limiters[OrgSprites.org_key] = SpriteSlotLimiter(10)
    fleet = ReviewFleet(sprites, MemoryLedger(), clock=FakeClock(), base_name=base_name)
    try:
        _lenses(
            tmp_path, [LENS], ScriptedLensModel([READ_ALL, _acknowledge]),
            diff=SWEEP_DIFF,
            the_trees=SourceTrees(
                source_tarball(SWEEP_BASE_FILES, TOP),
                source_tarball(SWEEP_HEAD_FILES, TOP),
                OLD,
                HEAD,
            ),
            library=StubLibrary({LENS: BODY}), sprites=sprites, fleet=fleet,
        )  # fmt: skip
        assert isinstance(fleet.api, ReviewGate)
        assert fleet.slot_gate is fleet.api
    finally:
        fleet.dispose()
    # The base is checkpointed and leased awake, then the lens's fork is
    # taken from that checkpoint and leased awake in turn.
    assert [op[0] for op in ops] == [
        "checkpoint", "keep_awake", "fork", "keep_awake",
    ], ops  # fmt: skip
    checkpoint, base_lease, fork, fork_lease = ops
    assert checkpoint[1].startswith(base_name)
    assert base_lease[1] == checkpoint[1]
    assert fork_lease[1] != checkpoint[1], "the fork is leased, not the base again"
    assert fork[1:] == checkpoint[1:], ops


def _base_fleet(sprites, limit, tmp_path, *, deadline_s=600.0):
    """A fleet over the gated `sprites`, its slot gate the review's own
    gate over a limiter of `limit`, started on the sweep fixtures."""
    from atlas_reviewer.fleet import ReviewFleet
    from atlas_reviewer.source_archive import DEFAULT_UNPACK

    clock = FakeClock()
    limiter = SpriteSlotLimiter(limit)
    sprite_gate._limiters[OrgSprites.org_key] = limiter
    gate = review_gate(
        sprites, clock=clock, deadline=clock.monotonic() + 600.0,
        reserve_s=0.0, telemetry=None,
    )  # fmt: skip
    assert gate is not None
    fleet = ReviewFleet(
        gate, MemoryLedger(), clock=clock,
        base_name=lens_runner_name(EVENT, "fleet-base"),
    )  # fmt: skip
    fleet.slot_gate = gate
    fleet.start(
        trees=SourceTrees(
            source_tarball(SWEEP_BASE_FILES, TOP),
            source_tarball(SWEEP_HEAD_FILES, TOP),
            OLD,
            HEAD,
        ),
        root=str(tmp_path / "base-root"),
        unpack=DEFAULT_UNPACK,
        deadline_s=deadline_s,
    )
    return fleet, limiter


def test_a_prepared_base_holds_one_org_slot_until_dispose(tmp_path):
    """The base is a running Sprite for the whole fan-out, so a completed
    base holds one slot of the org limiter while the lenses run and gives
    it back when the fleet is disposed -- once, so a second dispose frees
    nothing more. Kills dropping the slot take (held stays 0 with the
    base up) and dropping the release in dispose (held stays 1)."""
    sprites = OrgSprites()
    fleet, limiter = _base_fleet(sprites, 4, tmp_path)
    try:
        assert fleet.base() is not None
        assert limiter._held == 1
    finally:
        fleet.dispose()
    assert limiter._held == 0
    fleet.dispose()
    assert limiter._held == 0


def test_a_failed_prepare_frees_the_bases_slot_and_the_lenses_fall_back(tmp_path):
    """A prepare that ends without completing destroyed its own runner,
    so its slot is free as soon as the fleet settles, before any
    dispose, and `base()` answers None so the lenses provision their
    own. Kills a release left to dispose alone (held is still 1 here)."""
    from atlas_reviewer.ports import BoundaryError

    class CheckpointFails(OrgSprites):
        def checkpoint(self, name, checkpoint_id, timeout_s):
            raise BoundaryError("the test ends at the checkpoint")

    fleet, limiter = _base_fleet(CheckpointFails(), 4, tmp_path)
    try:
        assert fleet.base() is None
        assert limiter._held == 0
    finally:
        fleet.dispose()
    assert limiter._held == 0


def test_a_prepare_that_raises_frees_the_bases_slot_at_once(tmp_path):
    """A prepare that raises (not one that returns a failed report) made
    nothing to dispose, so its slot is free once the fleet settles, before
    any dispose. Kills releasing only on the non-completed return path
    (held stays 1 until dispose)."""

    class CreateRaises(OrgSprites):
        def create(self, name):
            raise RuntimeError("an unexpected create failure")

    fleet, limiter = _base_fleet(CreateRaises(), 4, tmp_path)
    try:
        assert fleet.base() is None
        assert limiter._held == 0
    finally:
        fleet.dispose()
    assert limiter._held == 0


def test_a_cap_below_two_skips_the_base_instead_of_starving_the_lenses(tmp_path):
    """With a cap of 1 the base would hold the only slot to the review's
    end while every lens queued behind it, so the base is skipped: no
    create for it, no slot held, the lens path left open, and the reason
    named. Kills dropping the cap floor (the base takes the one slot)."""
    sprites = OrgSprites()
    fleet, limiter = _base_fleet(sprites, 1, tmp_path)
    try:
        assert fleet.base() is None
        assert "cap is 1" in fleet.failure_note()
        assert limiter._held == 0
        assert not sprites.alive
    finally:
        fleet.dispose()
    assert limiter._held == 0


def test_a_base_whose_slot_never_frees_is_skipped(tmp_path):
    """A base queued behind a full org gives up when the review's time
    runs out and leaves the lenses to provision their own, holding
    nothing. Kills treating a None slot as a grant."""
    from atlas_reviewer.fleet import ReviewFleet
    from atlas_reviewer.source_archive import DEFAULT_UNPACK

    sprites = OrgSprites()
    clock = FakeClock()
    limiter = SpriteSlotLimiter(2)
    sprite_gate._limiters[OrgSprites.org_key] = limiter
    gate = review_gate(
        sprites, clock=clock, deadline=clock.monotonic() - 1.0,
        reserve_s=0.0, telemetry=None,
    )  # fmt: skip
    assert gate is not None
    # The limiter is full: two lens slots are held, so the base cannot
    # be granted and its queue is already past the review's time.
    assert limiter.acquire(lambda: 1.0) and limiter.acquire(lambda: 1.0)
    fleet = ReviewFleet(
        gate, MemoryLedger(), clock=clock,
        base_name=lens_runner_name(EVENT, "fleet-base"),
    )  # fmt: skip
    fleet.slot_gate = gate
    fleet.start(
        trees=SourceTrees(
            source_tarball(SWEEP_BASE_FILES, TOP),
            source_tarball(SWEEP_HEAD_FILES, TOP),
            OLD,
            HEAD,
        ),
        root=str(tmp_path / "base-root"),
        unpack=DEFAULT_UNPACK,
        deadline_s=60.0,
    )
    try:
        assert fleet.base() is None
        assert "no org slot" in fleet.failure_note()
        assert limiter._held == 2
        assert not sprites.alive
    finally:
        fleet.dispose()
    assert limiter._held == 2


def test_disposing_while_the_base_prepares_frees_its_slot_once(tmp_path):
    """A review that ends while the prepare is still running joins it,
    ends what it made, and only then frees the slot: the slot is still
    held while the create is blocked and free after dispose returns.
    Kills releasing before the join (held reads 0 mid-prepare)."""
    created = threading.Event()
    release = threading.Event()

    class SlowCreate(OrgSprites):
        def create(self, name):
            created.set()
            release.wait(10)
            return super().create(name)

    fleet, limiter = _base_fleet(SlowCreate(), 4, tmp_path)
    assert created.wait(5)
    assert limiter._held == 1
    disposer = threading.Thread(target=fleet.dispose)
    disposer.start()
    time.sleep(0.3)
    assert limiter._held == 1
    release.set()
    disposer.join(10)
    assert not disposer.is_alive()
    assert limiter._held == 0


def test_the_sweeps_create_rides_the_gate_while_the_lenses_queue(tmp_path, monkeypatch):
    """The background sweep's runner shares the gated api and takes no
    slot: its create waits the org's 429 out through the gate -- the
    `sprites 429 wait` event names the sweep's runner -- and the sweep
    still runs while every lens is queued out by the full cap. Kills the
    wiring's two reverts: with the sweep built before the gate wraps the
    api, the sweep's 429 goes to the runner's own count-bounded loop and
    no gate wait event names it; with the sweep taking a slot, the full
    cap queues the sweep out too and no sweep create happens at all."""
    clock = FakeClock()

    class FullLimiter(SpriteSlotLimiter):
        def __init__(self):
            super().__init__(1)

        def acquire(self, remaining):
            return False

    sprite_gate._limiters[OrgSprites.org_key] = FullLimiter()
    sweep_base = lens_runner_name(EVENT, "mutant-sweep")
    state = {"sweep_refused": False}

    class SweepBusy(OrgSprites):
        def create(self, name):
            if name.startswith(sweep_base) and not state["sweep_refused"]:
                state["sweep_refused"] = True
                self._record("create", name)
                raise RateLimitedError(
                    "Sprites HTTP 429 for POST /v1/sprites",
                    error_code=CONCURRENT_LIMIT_CODE,
                )
            return super().create(name)

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if name.startswith(sweep_base):
                # The sweep's body ends at its first exec, so this test
                # measures the create's path, not the mutation run.
                raise BoundaryError("Sprites HTTP 500 for POST (the sweep ends here)")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    monkeypatch.setattr(sprite_gate, "_sleep", lambda seconds: None)
    telemetry = Telemetry(clock, None)
    trees = SourceTrees(
        source_tarball(SWEEP_BASE_FILES, TOP),
        source_tarball(SWEEP_HEAD_FILES, TOP),
        OLD,
        HEAD,
    )
    result, sprites = _lenses(
        tmp_path, [LENS], ScriptedLensModel([READ_CLAMP, _acknowledge]),
        models=[ScriptedLensModel([READ_CLAMP, _acknowledge])],
        diff=SWEEP_DIFF, the_trees=trees, library=StubLibrary({LENS: BODY}),
        sprites=SweepBusy(), clock=clock, telemetry=telemetry,
    )  # fmt: skip
    # The sweep runs in a daemon thread that races the review's own
    # return -- and this review returns early, the lens queued out with
    # no model call -- so the sweep's effects are waited for before they
    # are read, the way the coordinator's own sweep tests poll for them.
    for thread in threading.enumerate():
        if thread.name == "atlas-mutant-sweep":
            thread.join(30)
    sweep_waits = [
        event for event in telemetry.events
        if event.phase == "create"
        and event.step == "sprites 429 wait"
        and str(event.fields.get("runner", "")).startswith(sweep_base)
    ]  # fmt: skip
    assert len(sweep_waits) == 1, [
        (event.step, dict(event.fields))
        for event in telemetry.events
        if event.phase == "create"
    ]
    created = [call[1] for call in sprites.calls if call[0] == "create"]
    assert any(name.startswith(sweep_base) for name in created), created
    lens = result.lenses[0]
    assert lens.state is LensState.NOT_RUN
    assert lens.reason == SPRITE_QUEUE_REASON


def test_the_gate_answers_the_backend_markers_its_wrapped_client_names(
    tmp_path, monkeypatch
):
    """The review's runners run on the gated api, so the backend markers
    the wakefulness strategy and the destroy verification read must come
    through the wrapper: a marker the gate swallowed leaves a live
    Sprites 2 review leasing nothing awake and checking its deletes
    exactly once -- the read-after-delete lag answering destroy NOT
    verified for every runner again. The round-1 review's Major, pinned
    both at the wrapper and through a whole review's destroys."""
    from atlas_reviewer.fakes import ScriptedLensModel
    from atlas_reviewer.ports import WAKEFULNESS_LEASE

    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
    lag_checks: list[str] = []

    class BetaOrgSprites(OrgSprites):
        wakefulness = WAKEFULNESS_LEASE
        delete_settle_rechecks = 2

        def exists(self, name):
            # The beta's read-after-delete lag: a name's first check says
            # present, the next says gone.
            lag_checks.append(name)
            if lag_checks.count(name) == 1:
                return True
            return OrgSprites.exists(self, name)

    api = BetaOrgSprites()
    gate = review_gate(
        api,
        clock=FakeClock(),
        deadline=FakeClock().monotonic() + 600.0,
        reserve_s=0.0,
        telemetry=None,
    )
    assert gate is not None
    assert gate.wakefulness == WAKEFULNESS_LEASE
    assert gate.delete_settle_rechecks == 2
    result, _sprites = _lenses(
        tmp_path, [LENS], ScriptedLensModel([READ_ALL, _acknowledge]),
        sprites=api,
    )  # fmt: skip
    assert result.coverage_complete
    # The runner's destroy verification asked through the gate and
    # re-checked the lagging answer: two checks for the one runner.
    assert len(lag_checks) >= 2, lag_checks
