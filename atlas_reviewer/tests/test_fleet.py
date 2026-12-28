# SPDX-License-Identifier: MIT
"""The review's base Sprite when its checkpoint or its prepare goes wrong
(issue #1530). The fan-out itself is tested through the coordinator."""

import pytest

from atlas_reviewer import fleet as fleet_module
from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.domain import CleanupStatus
from atlas_reviewer.fakes import FakeSprites, MemoryLedger
from atlas_reviewer.fleet import CHECKPOINT_BUDGET_S, ReviewFleet
from atlas_reviewer.ports import BoundaryError, RateLimitedError
from atlas_reviewer.source_archive import DEFAULT_UNPACK

from .helpers import FakeClock
from .test_guest_lockdown import CLEAN_EGRESS

BASE = "cqa-rev-20261228-120000-abcdef"


class ScriptedCheckpoint(FakeSprites):
    """Each checkpoint call first raises the next scripted answer, if any."""

    def __init__(self, *answers: BoundaryError) -> None:
        super().__init__(rules=(CLEAN_EGRESS,))
        self.answers = list(answers)
        self.windows: list[float] = []

    def checkpoint(self, name, checkpoint_id, timeout_s):
        self.windows.append(timeout_s)
        if self.answers:
            raise self.answers.pop(0)
        return super().checkpoint(name, checkpoint_id, timeout_s)


@pytest.fixture
def clock(monkeypatch):
    """A clock that every wait of the runner moves."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    monkeypatch.setattr(fleet_module, "stage", lambda *a, **k: object())
    monkeypatch.setattr(fleet_module, "seal_before_checkpoint", lambda run: None)
    return clock


def _started(api, clock) -> ReviewFleet:
    fleet = ReviewFleet(api, MemoryLedger(), clock=clock, base_name=BASE)
    fleet.start(
        trees=SourceTrees(b"", b"", "a" * 40, "b" * 40), root="/work",
        unpack=DEFAULT_UNPACK, deadline_s=600.0, pytest_candidates=(),
    )  # fmt: skip
    return fleet


def test_a_rate_limited_checkpoint_is_sent_again_within_its_budget(clock):
    """One 429 threw away a base whose setup can take minutes."""
    api = ScriptedCheckpoint(RateLimitedError("busy", retry_after=7.0))
    fleet = _started(api, clock)
    try:
        assert fleet.base() is not None, fleet.failure_note()
        first, second = api.windows
        assert first == CHECKPOINT_BUDGET_S
        assert second <= CHECKPOINT_BUDGET_S - 7.0
    finally:
        fleet.dispose()


@pytest.mark.parametrize(
    "answer",
    [
        # The server asks for a longer wait than the call has left.
        RateLimitedError("busy", retry_after=CHECKPOINT_BUDGET_S),
        # The checkpoint may exist: the adapter's read-back decides that,
        # and a second request must not.
        BoundaryError("the answer was lost"),
    ],
)
def test_any_other_failed_checkpoint_is_sent_once(clock, answer):
    api = ScriptedCheckpoint(answer)
    fleet = _started(api, clock)
    try:
        assert fleet.base() is None
        assert len(api.windows) == 1
    finally:
        fleet.dispose()


def test_a_wait_that_overruns_the_budget_ends_the_retries(clock, monkeypatch):
    """A busy machine can wake late: no second request in a window of nothing."""
    late = lambda delay: clock.advance(delay + CHECKPOINT_BUDGET_S)
    monkeypatch.setattr("atlas_reviewer.runner._sleep", late)
    api = ScriptedCheckpoint(RateLimitedError("busy", retry_after=7.0))
    fleet = _started(api, clock)
    try:
        assert fleet.base() is None
        assert len(api.windows) == 1
    finally:
        fleet.dispose()


def test_a_failed_prepare_leaves_no_base_to_dispose(clock):
    """It destroyed its own runner, so there is no report to give."""
    api = ScriptedCheckpoint(BoundaryError("the answer was lost"))
    fleet = _started(api, clock)
    assert fleet.dispose() is None
    assert [call[0] for call in api.calls].count("delete") == 1


def test_a_failed_prepare_whose_delete_is_unverified_is_still_named(clock):
    """The draft names the runner that may still be up from this report."""

    class DeleteFails(ScriptedCheckpoint):
        def delete(self, name):
            raise BoundaryError("Sprites HTTP 503 for DELETE")

    fleet = _started(DeleteFails(BoundaryError("the answer was lost")), clock)
    report = fleet.dispose()
    assert report is not None
    assert report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert fleet.dispose() is None
