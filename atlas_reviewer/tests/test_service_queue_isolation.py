# SPDX-License-Identifier: MIT
"""One pull request's queue calls leave every other one alone (#1470).

Mutants these kill, each on its own: the repository and pull request
filter dropped from either loop of `keep_head`, from
`_queued_delta_from`, from `head_change_candidate` or from the active
check of `recover_pending`; the job key dropped from
`attach_requested_reviewer`; the age check dropped from `_known_head`; the
superseded check dropped from `still_current`."""

from pathlib import Path

import pytest

from atlas_reviewer.service_queue import Board, Enqueue, FileStore, JobState

from .crowded_board import CALLS, JOB_CALLS, MINE, NEXT, at, cases, check, event_methods


@pytest.mark.parametrize(
    ("call", "start"), [pytest.param(c, s, id=name) for name, c, s in cases()]
)
def test_a_call_for_one_pull_request_leaves_the_others_alone(tmp_path, call, start):
    names = iter(("alone.json", "crowded.json"))
    check(lambda: FileStore(tmp_path / next(names)), call, start)


def test_every_board_method_for_one_pull_request_is_checked():
    """A new `Board` method that takes an event or a job belongs in
    `crowded_board.CALLS` or `JOB_CALLS`."""
    assert event_methods() == (CALLS.keys() | JOB_CALLS.keys()) - {"recover_pending"}


def test_a_push_older_than_the_head_under_review_is_stale(tmp_path: Path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(2))
    job = board.claim()
    assert job is not None
    assert board.keep_head(NEXT, at=at(1)) is Enqueue.STALE
    assert board.pending_heads() == ()
    board.settle(job, JobState.DONE)
    assert board.claim() is None


def test_a_superseded_review_is_not_current(tmp_path: Path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None and board.still_current(job)
    board.enqueue(NEXT, at=at(2))
    assert job.state is JobState.RUNNING
    assert not board.still_current(job)
