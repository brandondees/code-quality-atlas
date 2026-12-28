# SPDX-License-Identifier: MIT
"""A failed save, or a full queue, leaves the queue as it was: the paths of
`service_queue` that supersede a pull request's jobs."""

from dataclasses import replace
from pathlib import Path

import pytest

from atlas_reviewer.service_queue import Board, Enqueue, Job, JobState

from .crowded_board import MINE, NEXT, at


def _fail_saves(board: Board, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_doc: dict[str, object]) -> None:
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", refuse)


def test_a_failed_save_puts_back_the_queued_job_keep_head_superseded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    assert board.claim() is not None
    # A review of an older head still waits beside the running one.
    queued = Job(replace(MINE, head_sha="4" * 40), JobState.QUEUED)
    board._jobs.append(queued)
    head = board._heads[("o/a", 7)]
    _fail_saves(board, monkeypatch)

    with pytest.raises(OSError, match="disk"):
        board.keep_head(NEXT, at=at(2))

    assert (queued.state, queued.superseded, queued.cancel.is_set()) == (
        JobState.QUEUED,
        False,
        False,
    )
    assert board._heads[("o/a", 7)] == head
    assert board.pending_heads() == ()


def test_a_failed_save_puts_back_the_earlier_pending_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    assert board.claim() is not None
    assert board.keep_head(NEXT, at=at(2)) is Enqueue.KEPT
    _fail_saves(board, monkeypatch)

    with pytest.raises(OSError, match="disk"):
        board.keep_head(replace(NEXT, head_sha="3" * 40), at=at(3))

    assert board.pending_heads() == (("o/a", 7, NEXT.head_sha),)
    assert board._heads[("o/a", 7)] == (NEXT.head_sha, at(2))


def test_a_failed_save_leaves_a_review_that_was_already_cancelled_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None
    job.cancel.set()
    _fail_saves(board, monkeypatch)

    with pytest.raises(OSError, match="disk"):
        board.enqueue(NEXT, at=at(2))

    assert (job.state, job.superseded, job.cancel.is_set()) == (
        JobState.RUNNING,
        False,
        True,
    )


def test_a_full_queue_refuses_a_kept_push_of_another_pull_request(tmp_path: Path):
    board = Board(tmp_path / "queue.json", max_remembered=1)
    board.enqueue(MINE, at=at(1))

    other = replace(MINE, pr_number=9)

    assert board.keep_head(other, at=at(2)) is Enqueue.FULL
    assert board.keep_head(NEXT, at=at(2)) is Enqueue.QUEUED


def test_a_full_queue_refuses_a_second_review_of_a_reviewed_head(tmp_path: Path):
    board = Board(tmp_path / "queue.json", max_remembered=1)
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None
    board.settle(job, JobState.DONE)
    assert board.enqueue(replace(MINE, pr_number=9), at=at(2)) is Enqueue.QUEUED

    assert board.enqueue(MINE, at=at(3), request_id=4) is Enqueue.FULL
