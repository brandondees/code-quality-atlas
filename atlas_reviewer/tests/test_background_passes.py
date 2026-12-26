# SPDX-License-Identifier: MIT
"""The review's background passes, the mutant sweep and the grounding pass,
end with the review (issue #1429). Each has a runner of its own on a daemon
thread, and the service runs a review in a process that exits right after
it: a pass still running then leaves its Sprite up. Real bridge over
`LocalSprites`, scripted or refused models."""

import threading
from types import SimpleNamespace

import pytest

from atlas_reviewer import coordinator
from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.coordinator import render_draft
from atlas_reviewer.domain import CleanupStatus, RunnerReport, RunnerStatus
from atlas_reviewer.fakes import FakeSprites, MemoryLedger, ScriptedLensModel
from atlas_reviewer.ports import BoundaryError, KeyRefusedError
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import (
    CreateRefusedError,
    ReviewRunners,
    RunnerStop,
    lens_runner_name,
    run_session,
)
from atlas_reviewer.telemetry import ERROR, Telemetry

from .agentic import LENS, final
from .helpers import FakeClock, LocalSprites, source_tarball
from .test_coordinator import (
    _LINT_WORKFLOW,
    EVENT,
    HEAD,
    OLD,
    OTHER,
    _lenses,
    _sweep_diff_and_trees,
)

_WAIT_S = 20.0
SWEEP = lens_runner_name(EVENT, "mutant-sweep")
GROUNDING = lens_runner_name(EVENT, "grounding")


def _both_passes():
    """A change with a condition to mutate, in a repository whose workflow
    declares a command to run: the review starts both passes."""
    diff, trees = _sweep_diff_and_trees()
    from atlas_reviewer.bridge import tree_files
    from atlas_reviewer.bridge_args import Rev

    base, head = tree_files(trees, Rev.BASE), tree_files(trees, Rev.HEAD)
    return diff, SourceTrees(
        source_tarball({**base, **_LINT_WORKFLOW}),
        source_tarball({**head, **_LINT_WORKFLOW}),
        OLD,
        HEAD,
    )


class _SlowPasses(LocalSprites):
    """The passes' runners hang in their first command until their Sprite is
    deleted, as a live exec does; the lenses' work. `keep` names a pass
    whose delete does not take effect."""

    def __init__(self, keep="nothing"):
        super().__init__()
        self.keep = keep
        self.hung = {SWEEP: threading.Event(), GROUNDING: threading.Event()}
        self.gone = {SWEEP: threading.Event(), GROUNDING: threading.Event()}

    def _pass(self, name):
        return next((base for base in self.hung if name.startswith(base)), None)

    def exec(self, name, *args, **kwargs):
        base = self._pass(name)
        if base is None:
            return super().exec(name, *args, **kwargs)
        self.hung[base].set()
        assert self.gone[base].wait(_WAIT_S), "nothing deleted the Sprite"
        raise BoundaryError("Sprites closed the exec: sprite deleted")

    def delete(self, name):
        base = self._pass(name)
        if base is None or base != self.keep:
            super().delete(name)
        if base is not None:
            self.gone[base].set()


class _RefusedKey(ScriptedLensModel):
    """The key is refused at the first turn, with both passes under way."""

    def __init__(self, sprites, error):
        super().__init__([])
        self.sprites, self.error = sprites, error

    def turn(self, request):
        for hung in self.sprites.hung.values():
            assert hung.wait(_WAIT_S), "the pass never started"
        raise self.error


_REFUSED = KeyRefusedError(
    "OpenRouter HTTP 402", review_error="model key out of credit"
)


def test_a_review_unpacks_each_tree_once(tmp_path, monkeypatch):
    """Issue #1371: two lenses, both passes and the coordinator's own reads
    each unpacked the trees they needed."""
    from atlas_reviewer import bridge

    unpacked = []
    real = bridge.tree_entries
    diff, trees = _both_passes()
    monkeypatch.setattr(
        bridge, "tree_entries", lambda data: unpacked.append(data) or real(data)
    )
    models = [ScriptedLensModel([final()] * 4) for _ in range(4)]
    result, _sprites = _lenses(
        tmp_path,
        [LENS, OTHER],
        models[0],
        pool=2,
        models=models,
        diff=diff,
        the_trees=trees,
    )
    assert {lens.lens for lens in result.lenses} == {LENS, OTHER}
    assert sorted(unpacked) == sorted((trees.base, trees.head))


def test_a_halted_review_deletes_both_runners_before_it_returns(tmp_path):
    diff, trees = _both_passes()
    sprites, telemetry = _SlowPasses(), Telemetry(FakeClock())
    result, _ = _lenses(
        tmp_path, [LENS], _RefusedKey(sprites, _REFUSED), diff=diff, the_trees=trees,
        sprites=sprites, telemetry=telemetry,
    )  # fmt: skip
    assert result.review_error == "model key out of credit"
    assert sprites.live_names() == ()
    reports = {
        base: [r for r in result.runners if (r.runner_name or "").startswith(base)]
        for base in (SWEEP, GROUNDING)
    }
    for base, ended in reports.items():
        assert [r.cleanup for r in ended] == [CleanupStatus.DESTROYED_VERIFIED], base
    # Ended by the review, which is not a failure of the pass.
    steps = [(e.phase, e.step) for e in telemetry.events]
    for phase in ("mutant sweep", "grounding"):
        assert (phase, "background stopped") in steps
        assert (phase, "background failed") not in steps
    # The commands the stopped grounding pass did not run are named.
    assert result.grounding is not None and result.grounding.plan.configured


def test_a_pass_whose_delete_is_not_verified_is_named_in_the_draft(tmp_path):
    diff, trees = _both_passes()
    sprites = _SlowPasses(keep=SWEEP)
    result, _ = _lenses(
        tmp_path, [LENS], _RefusedKey(sprites, _REFUSED), diff=diff, the_trees=trees,
        sprites=sprites,
    )  # fmt: skip
    (left,) = sprites.live_names()
    assert left.startswith(SWEEP)
    assert f"Runner delete NOT verified for `{left}`;" in render_draft(
        result, Redactor()
    )


def test_a_pass_that_does_not_end_in_time_is_named_and_not_waited_for(
    tmp_path, monkeypatch
):
    """A create still in flight has nothing to delete yet, and the review
    does not wait for it past the cleanup budget."""
    monkeypatch.setattr(coordinator, "CLEANUP_BUDGET_S", 0.3)
    land = threading.Event()

    class HeldCreate(_SlowPasses):
        def create(self, name):
            if name.startswith(SWEEP):
                self.hung[SWEEP].set()
                land.wait(_WAIT_S)
            super().create(name)

    diff, trees = _both_passes()
    sprites = HeldCreate()
    before = set(threading.enumerate())
    try:
        result, _ = _lenses(
            tmp_path, [LENS], _RefusedKey(sprites, _REFUSED), diff=diff,
            the_trees=trees, sprites=sprites,
        )  # fmt: skip
        assert not land.is_set()
        (held,) = [r for r in result.runners if (r.runner_name or "").startswith(SWEEP)]
        assert held.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    finally:
        land.set()
        for thread in set(threading.enumerate()) - before:
            thread.join(_WAIT_S)
    # Its own thread deletes the Sprite once the create lands.
    assert sprites.live_names() == ()


def test_a_review_that_raises_deletes_both_runners_too(tmp_path):
    diff, trees = _both_passes()
    sprites = _SlowPasses()
    with pytest.raises(RuntimeError, match="a defect"):
        _lenses(
            tmp_path, [LENS], _RefusedKey(sprites, RuntimeError("a defect")),
            diff=diff, the_trees=trees, sprites=sprites,
        )  # fmt: skip
    assert sprites.live_names() == ()


@pytest.mark.parametrize("where", ["a lens", "between the phases"])
def test_a_stopped_review_waits_for_its_runners_and_passes_within_one_budget(
    tmp_path, monkeypatch, where
):
    """The stop already waited for every runner, the passes' included, so
    their reports are not waited for on a budget that starts after it."""
    stops: list[float] = []
    waits: list[float] = []
    real_stop = ReviewRunners.stop
    real_report = coordinator._BackgroundPass.report
    real_review = coordinator._review_lenses

    def stop(self, until):
        stops.append(until)
        real_stop(self, until)

    def report(self, until):
        waits.append(until)
        return real_report(self, until)

    def review(*args, **kwargs):
        if where == "a lens":
            return real_review(*args, **kwargs)
        kwargs["background"].add(coordinator._BackgroundPass("grounding", None))
        raise RuntimeError("a defect")

    monkeypatch.setattr(ReviewRunners, "stop", stop)
    monkeypatch.setattr(coordinator._BackgroundPass, "report", report)
    monkeypatch.setattr(coordinator, "_review_lenses", review)
    diff, trees = _both_passes()
    sprites = _SlowPasses()
    with pytest.raises(RuntimeError, match="a defect"):
        _lenses(
            tmp_path, [LENS], _RefusedKey(sprites, RuntimeError("a defect")),
            diff=diff, the_trees=trees, sprites=sprites,
        )  # fmt: skip
    assert waits and max(waits) <= stops[0]
    assert sprites.live_names() == ()


@pytest.mark.parametrize("ending", ["refused", "raised", "incomplete", "no thread"])
@pytest.mark.parametrize("phase", ["mutant sweep", "grounding"])
def test_every_failed_pass_is_an_error_and_releases_the_lenses(
    tmp_path, monkeypatch, phase, ending
):
    """Whatever ends a pass before its evidence is in, its event says ERROR
    and the lens goes on without waiting out the review's wall."""
    base = {"mutant sweep": SWEEP, "grounding": GROUNDING}[phase]
    real_bridge, real_start = coordinator.run_bridge, threading.Thread.start
    failures = {
        "refused": CreateRefusedError("Sprites refused to create the runner"),
        "raised": OSError("disk full"),
    }

    def bridge(*args, **kwargs):
        if kwargs["name"] != base or ending == "no thread":
            return real_bridge(*args, **kwargs)
        if ending in failures:
            raise failures[ending]
        return RunnerReport(
            RunnerStatus.FAILED, CleanupStatus.NOT_CREATED, base, "over the cap"
        )

    def start(thread):
        if ending == "no thread" and thread.name == f"atlas-{phase.replace(' ', '-')}":
            raise RuntimeError("can't start new thread")
        real_start(thread)

    monkeypatch.setattr(coordinator, "run_bridge", bridge)
    monkeypatch.setattr(threading.Thread, "start", start)
    diff, trees = _both_passes()
    telemetry = Telemetry(FakeClock())
    result, _ = _lenses(
        tmp_path, [LENS], ScriptedLensModel([final()] * 6), diff=diff,
        the_trees=trees, telemetry=telemetry,
    )  # fmt: skip
    failed = [
        e.status
        for e in telemetry.events
        if (e.phase, e.step) == (phase, "background failed")
    ]
    assert failed == [ERROR]
    assert result.lenses[0].outcome is not None


def test_a_runner_queued_for_a_create_slot_when_stopped_creates_nothing():
    gate = threading.Semaphore(0)
    queued = threading.Event()
    sprites, stop = FakeSprites(), RunnerStop()
    ended = SimpleNamespace(report=None)

    class Gate:
        def acquire(self, timeout):
            queued.set()
            return gate.acquire(timeout=timeout)

        def release(self):
            gate.release()

    def run():
        with stop.covering():
            ended.report = run_session(
                sprites, MemoryLedger(), lambda session: "ran", name="cqa-rev-queued",
                deadline_s=600.0, clock=FakeClock(), create_gate=Gate(),
            )  # fmt: skip

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert queued.wait(_WAIT_S)
    stop.stop()
    # Not yet: its own thread could still be about to send the create.
    assert stop.left_behind == "cqa-rev-queued"
    gate.release()
    thread.join(_WAIT_S)
    assert ended.report.cleanup is CleanupStatus.NOT_CREATED
    assert sprites.calls == []
    assert stop.left_behind == ""


def test_a_runner_started_after_the_stop_creates_nothing():
    sprites, stop = FakeSprites(), RunnerStop()
    stop.stop()
    with stop.covering():
        report = run_session(
            sprites, MemoryLedger(), lambda session: "ran", name="cqa-rev-late",
            deadline_s=600.0, clock=FakeClock(),
        )  # fmt: skip
    assert report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert report.cleanup is CleanupStatus.NOT_CREATED
    assert sprites.calls == []
