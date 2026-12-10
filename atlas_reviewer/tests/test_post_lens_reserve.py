# SPDX-License-Identifier: MIT
"""D1215: the review wall keeps time for the merge call, and a
continuation round runs its lenses side by side.

On #1093's Dec 9 runs the continuation rounds ran one lens at a time up
to the 3,600-second wall: the merge call that dedupes one defect several
lenses reported was refused for the deadline (60 posts for 16 defects),
and the lenses handed off last lost their final continuations."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from atlas_reviewer.coordinator import (
    POST_LENS_RESERVE_MAX_SHARE,
    _reserve_note,
    _run_round,
    post_lens_reserve_s,
    render_draft,
)
from atlas_reviewer.redact import Redactor

from .agentic import LENS, LIMITS, READ_DIFF, final, finding
from .helpers import FakeClock
from .test_coordinator import _lenses, merge_model


class _Timed:
    """A model that names its request timeout, as the live provider does."""

    def __init__(self, timeout_s):
        self.timeout_s = timeout_s


def test_the_reserve_is_one_request_timeout_for_the_merge_call():
    assert post_lens_reserve_s(_Timed(300.0), 3600.0, delta=False) == 300.0


def test_a_delta_review_reserves_the_carry_forward_call_too():
    assert post_lens_reserve_s(_Timed(300.0), 3600.0, delta=True) == 600.0


def test_the_reserve_never_takes_more_than_its_share_of_a_short_wall():
    """A short wall is not handed mostly to calls that may not run.
    Mutant: the cap dropped, which reserves 600 of an 800-second wall."""
    assert post_lens_reserve_s(_Timed(300.0), 800.0, delta=True) == (
        800.0 * POST_LENS_RESERVE_MAX_SHARE
    )


def test_a_model_that_names_no_timeout_reserves_nothing():
    """The lens loop's own clock checks do not gate such a model either,
    so the lens phase keeps the whole wall."""
    assert post_lens_reserve_s(object(), 3600.0, delta=True) == 0.0
    assert post_lens_reserve_s(_Timed(0), 3600.0, delta=False) == 0.0


def test_the_reserve_note_names_the_held_seconds_and_is_empty_without_one():
    note = _reserve_note(300.0, 3600.0)
    assert "300s before the 3600s review wall" in note
    assert "merge call" in note
    assert _reserve_note(0.0, 3600.0) == ""


def test_a_continuation_due_inside_the_reserve_leaves_the_merge_call_its_time(
    tmp_path, monkeypatch
):
    """The lens's first run ends 50 seconds before the wall, inside the
    100-second reserve: its continuation is not handed out, and the merge
    call still runs and is applied. Mutant: no reserve, which starts the
    continuation, lets it run to the wall, and refuses the merge call for
    the deadline -- the #1093 shape, every finding posted unmerged."""
    from atlas_reviewer import coordinator

    clock = FakeClock()
    real = coordinator.run_bridge
    runs = []

    def near_the_wall(*args, **kwargs):
        report = real(*args, **kwargs)
        runs.append(clock.monotonic())
        clock.t = (
            LIMITS.review_wall_s - 50 if len(runs) == 1 else LIMITS.review_wall_s + 1
        )
        return report

    monkeypatch.setattr(coordinator, "run_bridge", near_the_wall)
    # The first final leaves config/keys.py unread; the nudged final
    # ignores the nudge, so the attempt ends partial and a continuation
    # is due (D44, D58).
    model = merge_model([READ_DIFF, final(finding()), final(finding())])
    model.timeout_s = 100.0
    result, _sprites = _lenses(tmp_path, [LENS], model, clock=clock)
    assert len(result.lenses) == 1
    assert len(runs) == 1
    assert result.merge is not None and result.merge.applied, result.merge
    draft = render_draft(result, Redactor())
    assert "100s before the 600s review wall" in draft


def test_a_continuation_round_runs_its_lenses_side_by_side():
    """Two continuations in one round meet at a barrier only both can
    reach while both are running. Mutant: the round run one lens after
    another, which leaves the first waiting alone until the barrier
    times out and breaks."""
    barrier = threading.Barrier(2, timeout=10)
    entered = []

    def run(lens, paths, index, at):
        entered.append(lens)
        barrier.wait()
        return SimpleNamespace(result=SimpleNamespace(index=index, lens=lens))

    earlier = [SimpleNamespace(result=SimpleNamespace(index=1, lens="a"))]
    batch = [("a", frozenset({"x"}), ()), ("b", frozenset({"y"}), ())]
    runs = _run_round(earlier, batch, run, 4, None, ("a", "b"), None, frozenset(), "")
    assert not barrier.broken
    assert sorted(entered) == ["a", "b"]
    # Hand-off order and the indices the one-at-a-time loop assigned.
    assert [(r.result.index, r.result.lens) for r in runs] == [
        (1, "a"),
        (2, "a"),
        (3, "b"),
    ]


def test_a_pool_of_one_runs_the_round_one_lens_at_a_time():
    """`pool_size` 1 keeps the serial order the single-lens path tests:
    one continuation is running at any moment."""
    running = []
    peak = []
    lock = threading.Lock()

    def run(lens, paths, index, at):
        with lock:
            running.append(lens)
            peak.append(len(running))
        with lock:
            running.remove(lens)
        return SimpleNamespace(result=SimpleNamespace(index=index, lens=lens))

    batch = [(name, frozenset({"x"}), ()) for name in ("a", "b", "c")]
    runs = _run_round([], batch, run, 1, None, ("a", "b", "c"), None, frozenset(), "")
    assert max(peak) == 1
    assert [r.result.lens for r in runs] == ["a", "b", "c"]


def test_an_empty_round_returns_the_runs_unchanged():
    earlier = [SimpleNamespace(result=SimpleNamespace(index=1, lens="a"))]
    assert _run_round(earlier, [], None, 4, None, (), None, frozenset(), "") is earlier
