# SPDX-License-Identifier: MIT
"""What a restart does with the reviews the dead process left, and what a
worker does first."""

import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer import budget
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.head_change import PushClass, PushKind
from atlas_reviewer.ledger import FileLedger
from atlas_reviewer.service import Worker, _admit_to_queue, _head_change_decision
from atlas_reviewer.service_admit import Admitted
from atlas_reviewer.service_queue import Board, Enqueue, Job, JobState
from atlas_reviewer.service_run import ReviewRun, run_dir
from atlas_reviewer.telemetry import Telemetry

from .crowded_board import MINE, NEXT, at
from .test_service_receive import (
    REPORT,
    _append_events,
    _config,
    _funding_pair,
    _progress_record,
    _refused_report,
    _run_start_record,
    _spend,
)

DRAFT = (
    '<!-- atlas-review-status: {"review_event": "COMMENT", "proposed_event":'
    ' "COMMENT", "coverage_complete": true, "changed_files": 1,'
    ' "unreviewed_files": 0} -->\n'
)


class _Statuses:
    def __init__(self) -> None:
        self.told: list[tuple[str, str]] = []

    def publish(self, event, phase, reason="", *, covered_by_post=False) -> str:
        self.told.append((event.head_sha, phase))
        return ""


def _left_run(root: Path, event: PrEvent) -> Path:
    """A run directory as a killed process leaves it: what it spent, and a
    runner it could not verify gone."""
    directory = run_dir(root, event)
    (directory / "state").mkdir(parents=True)
    _append_events(
        directory / "events.jsonl", _run_start_record(), _progress_record("2.20", 7)
    )
    (directory / "state" / "runners.ledger").write_text(
        "cqa-rev-pr7-left sprites2\n", encoding="utf-8"
    )
    return directory


def _booted(root: Path, board: Board, ran: list[str], **options) -> Worker:
    """The worker threads started, and stopped once the queue is empty."""

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(False, error="not run here")

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        state_root=root,
        spend=_spend(root),
        **options,
    )
    worker.start()
    try:
        assert _until(
            lambda: all(
                state not in (JobState.QUEUED, JobState.RUNNING)
                for _sha, state in board.states()
            )
        )
    finally:
        worker.stop()
    return worker


def _until(condition) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_a_review_superseded_before_the_crash_is_cleared_at_boot(tmp_path):
    """#1467: no worker ever saw the job again, so its spend was not
    booked, its runner was in no ledger the sweep reads, and its directory
    stayed."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    assert board.claim() is not None
    left = _left_run(tmp_path, MINE)
    board.enqueue(NEXT, at=at(2))
    ran: list[str] = []
    statuses = _Statuses()
    _booted(tmp_path, Board(tmp_path / "queue.json"), ran, status=statuses)
    assert ran == [NEXT.head_sha]
    assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")
    assert FileLedger(tmp_path / "runners.ledger").backends() == {
        "cqa-rev-pr7-left": "sprites2"
    }
    assert not left.exists()
    # Its check run would stay in progress for good.
    assert (MINE.head_sha, "superseded") in statuses.told


def _full_volume(path, data):
    raise OSError("disk full")


@pytest.mark.parametrize("ledger", ["full volume", "unreadable"])
def test_a_directory_whose_spend_is_not_booked_stays_for_the_next_boot(
    tmp_path, monkeypatch, ledger
):
    """The directory is the only record of the bill, so it goes only once
    the bill is in the ledger."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    assert board.claim() is not None
    left = _left_run(tmp_path, MINE)
    board.enqueue(NEXT, at=at(2))
    spent = _spend(tmp_path).file("o/a")
    with monkeypatch.context() as patch:
        if ledger == "unreadable":
            spent.parent.mkdir()
            spent.write_text("half a li", encoding="utf-8")
        else:
            patch.setattr(budget, "_append_line", _full_volume)
        _booted(tmp_path, Board(tmp_path / "queue.json"), [])
    assert left.exists()
    spent.unlink(missing_ok=True)
    _booted(tmp_path, Board(tmp_path / "queue.json"), [])
    assert not left.exists()
    assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")


def test_a_failed_review_keeps_its_directory_while_its_spend_is_not_booked(
    tmp_path, monkeypatch
):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))

    def runner(event, cancel):
        _left_run(tmp_path, event)
        return ReviewRun(False, error="no")

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        state_root=tmp_path,
        spend=_spend(tmp_path),
    )
    with monkeypatch.context() as patch:
        patch.setattr(budget, "_append_line", _full_volume)
        worker.run_one()
    assert board.states() == ((MINE.head_sha, JobState.FAILED),)
    assert run_dir(tmp_path, MINE).exists()
    _booted(tmp_path, Board(tmp_path / "queue.json"), [])
    assert not run_dir(tmp_path, MINE).exists()
    assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")


def test_a_directory_left_between_the_settle_and_its_removal_goes_at_boot(tmp_path):
    """The spend was booked before that settle, and is not booked again."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None
    left = _left_run(tmp_path, MINE)
    board.settle(job, JobState.FAILED)
    for _boot in range(2):
        _booted(tmp_path, Board(tmp_path / "queue.json"), [])
        assert not left.exists()
        assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")
        _left_run(tmp_path, MINE)
    assert "cqa-rev-pr7-left" in FileLedger(tmp_path / "runners.ledger").backends()


@pytest.mark.parametrize("publishes", [False, True])
def test_a_kept_draft_survives_a_restart_when_nothing_is_published(tmp_path, publishes):
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None
    left = _left_run(tmp_path, MINE)
    board.settle(job, JobState.DONE)
    publisher = (lambda event, report: False) if publishes else None
    _booted(tmp_path, Board(tmp_path / "queue.json"), [], publisher=publisher)
    assert left.exists() is not publishes


def test_a_review_a_push_replaced_after_the_crash_is_booked_too(tmp_path):
    """The restart queued the head again, so a push that replaces it before
    its claim settles it with no worker to book what the dead run spent."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    assert board.claim() is not None
    left = _left_run(tmp_path, MINE)
    board = Board(tmp_path / "queue.json")
    assert board.states() == ((MINE.head_sha, JobState.QUEUED),)
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        state_root=tmp_path,
        spend=_spend(tmp_path),
    )
    _admit_to_queue(
        Admitted(NEXT, at(2)),
        _config(tmp_path),
        board,
        worker=worker,
        classifier=None,
        telemetry=None,
    )
    assert not left.exists()
    assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")


def _kept(path: Path) -> tuple[Board, Job]:
    """`MINE` under review, and a newer push held back until it ends."""
    board = Board(path)
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None
    assert board.keep_head(NEXT, at=at(2)) is Enqueue.KEPT
    return board, job


@pytest.mark.parametrize("how", ["crash", "stop"])
def test_a_review_that_must_start_over_gives_way_to_the_waiting_head(tmp_path, how):
    """#1468: the held push waited for a review worth finishing. Once that
    progress is gone, a full review of the old commit is only money."""
    board, job = _kept(tmp_path / "queue.json")
    if how == "stop":
        assert board.release_claim(job) is JobState.SUPERSEDED
    for boot in (board, Board(tmp_path / "queue.json")):
        if boot is board and how == "crash":
            continue
        assert boot.states() == (
            (MINE.head_sha, JobState.SUPERSEDED),
            (NEXT.head_sha, JobState.QUEUED),
        )
        assert boot.pending_heads() == ()
    boot = Board(tmp_path / "queue.json")
    claimed = boot.claim()
    assert claimed is not None and claimed.event == NEXT
    assert claimed.event.delta_from == ""
    boot.settle(claimed, JobState.DONE)
    assert boot.claim() is None


@pytest.mark.parametrize("how", ["crash", "stop"])
def test_the_waiting_head_takes_the_slot_of_the_review_it_replaces(tmp_path, how):
    """A push that replaces a running review can take the queue past its
    cap for a moment. The exchange needs no slot more than there was."""
    board = Board(tmp_path / "queue.json", max_remembered=2)
    board.enqueue(MINE, at=at(1))
    job = board.claim()
    assert job is not None
    assert board.keep_head(NEXT, at=at(2)) is Enqueue.KEPT
    other = PrEvent("o/b", 9, "3" * 40)
    board.enqueue(other, at=at(1))
    assert board.claim() is not None
    # Its first review runs on until it sees the cancel: three active jobs.
    newer = PrEvent("o/b", 9, "4" * 40)
    assert board.enqueue(newer, at=at(2)) is Enqueue.QUEUED
    if how == "stop":
        assert board.release_claim(job) is JobState.SUPERSEDED
    else:
        # The reload ends the cancelled review, so the cap is one lower.
        board = Board(tmp_path / "queue.json", max_remembered=1)
    states = dict(board.states())
    assert states[NEXT.head_sha] is JobState.QUEUED
    # A save may have trimmed the ended job.
    assert states.get(MINE.head_sha, JobState.SUPERSEDED) is JobState.SUPERSEDED


@pytest.mark.parametrize("how", ["crash", "stop"])
def test_the_waiting_head_keeps_the_review_request_of_the_one_it_replaces(
    tmp_path, how
):
    """The request is still pending on the pull request, and only the post
    of a job that carries it takes it off."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1), requested_reviewer="decoy")
    job = board.claim()
    assert job is not None
    assert board.keep_head(NEXT, at=at(2)) is Enqueue.KEPT
    if how == "stop":
        board.release_claim(job)
    claimed = Board(tmp_path / "queue.json").claim()
    assert claimed is not None and claimed.event == NEXT
    assert claimed.requested_reviewer == "decoy"


def test_a_refused_funding_source_gives_way_to_the_waiting_head(tmp_path):
    """The next source would run the old commit from the start too."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    ran: list[str] = []
    posted: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        _left_run(tmp_path, event)
        if event == MINE:
            assert board.keep_head(NEXT, at=at(2)) is Enqueue.KEPT
            return ReviewRun(True, _refused_report("1.00"))
        return ReviewRun(True, REPORT)

    def publisher(event, report):
        posted.append(event.head_sha)
        return True

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        publisher,
        state_root=tmp_path,
        spend=_spend(tmp_path),
        funding=_funding_pair(),
    )
    while worker.run_one():
        pass
    assert ran == [MINE.head_sha, NEXT.head_sha]
    assert posted == [NEXT.head_sha]
    assert dict(board.states())[MINE.head_sha] is JobState.SUPERSEDED
    assert not run_dir(tmp_path, MINE).exists()


def test_a_failed_save_of_the_exchange_keeps_the_running_review(tmp_path, monkeypatch):
    board, job = _kept(tmp_path / "queue.json")

    def full(doc):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(board._store, "write", full)
        with pytest.raises(OSError, match="disk full"):
            board.release_claim(job)
    assert board.states() == ((MINE.head_sha, JobState.RUNNING),)
    assert board.pending_heads() == (("o/a", 7, NEXT.head_sha),)
    assert board.marks(job) == (False, False)
    assert board.still_current(job)


def test_a_finished_review_still_posts_before_the_waiting_head(tmp_path):
    board, job = _kept(tmp_path / "queue.json")
    assert board.begin_post(job)
    again = Board(tmp_path / "queue.json")
    assert again.states() == ((MINE.head_sha, JobState.POST_PENDING),)
    assert again.claim() is None
    posting = again.claim_post(0.0)
    assert posting is not None and posting.event == MINE
    again.settle(posting, JobState.DONE)
    follow_up = again.claim()
    assert follow_up is not None
    assert follow_up.event.head_sha == NEXT.head_sha
    assert follow_up.event.delta_from == MINE.head_sha


@pytest.mark.parametrize("how", ["crash", "stop"])
def test_what_the_old_run_spent_is_booked_once_when_it_gives_way(tmp_path, how):
    board, _job = _kept(tmp_path / "queue.json")
    if how == "crash":
        left = _left_run(tmp_path, MINE)
    else:
        board = Board(tmp_path / "other.json")
        board.enqueue(MINE, at=at(1))
        left = run_dir(tmp_path, MINE)

        def runner(event, cancel):
            _left_run(tmp_path, event)
            assert board.keep_head(NEXT, at=at(2)) is Enqueue.KEPT
            cancel.set()
            return ReviewRun(False, error="stopped")

        worker = Worker(
            board,
            runner,
            Telemetry(SystemClock()),
            state_root=tmp_path,
            spend=_spend(tmp_path),
        )
        worker.run_one()
    ran: list[str] = []
    name = "queue.json" if how == "crash" else "other.json"
    _booted(tmp_path, Board(tmp_path / name), ran)
    assert ran == [NEXT.head_sha]
    assert not left.exists()
    assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")
    assert "cqa-rev-pr7-left" in FileLedger(tmp_path / "runners.ledger").backends()


def test_due_posts_go_out_before_the_next_review_starts(tmp_path):
    """#1471: a post that failed once was due after seconds, and waited for
    a whole other review."""
    board = Board(tmp_path / "queue.json")
    waiting = [PrEvent("o/a", number, "1" * 40) for number in (1, 2)]
    for event in waiting:
        board.enqueue(event, at=at(1))
        job = board.claim()
        assert job is not None
        directory = run_dir(tmp_path, event)
        directory.mkdir(parents=True)
        (directory / "draft.md").write_text(DRAFT, encoding="utf-8")
        board.settle(job, JobState.POST_PENDING)
    board.enqueue(MINE, at=at(1))
    done: list[str] = []

    def runner(event, cancel):
        done.append(f"review {event.pr_number}")
        return ReviewRun(False, error="no")

    def publisher(event, report):
        done.append(f"post {event.pr_number}")
        return False

    worker = Worker(
        board, runner, Telemetry(SystemClock()), publisher, state_root=tmp_path
    )
    worker.start()
    try:
        assert _until(lambda: len(done) == 3)
    finally:
        worker.stop()
    assert done == ["post 1", "post 2", "review 7"]


@pytest.mark.parametrize("died_mid_line", [False, True])
def test_a_retry_that_has_recorded_nothing_yet_is_early(tmp_path, died_mid_line):
    """The dead attempt was at nine of ten lenses. Until its retry writes a
    line of its own, that is not how far the retry is (#1478)."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    assert board.claim() is not None
    events = _left_run(tmp_path, MINE) / "events.jsonl"
    record = json.loads(_progress_record("2.20", 7))
    record |= {"seq": 3, "lenses_done": 9, "lenses_total": 10}
    with events.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n" + '{"seq": 4, "ph' * died_mid_line)
    board = Board(tmp_path / "queue.json")
    decided = []

    def runner(event, cancel):
        (job,) = board._jobs
        decided.append(
            _head_change_decision(
                job,
                NEXT,
                _config(tmp_path),
                lambda running, new: PushClass(PushKind.CODE, ("src/x.py",)),
                None,
            )
        )
        return ReviewRun(False, error="no")

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        state_root=tmp_path,
        spend=_spend(tmp_path),
    )
    assert worker.run_one()
    assert decided[0].cancel is True
    assert decided[0].lens_fraction == 0.0
    # What the dead attempt spent was booked before that.
    assert _spend(tmp_path).committed("o/a") == (Decimal("1.10"), "")


@pytest.mark.parametrize("retry_records", [False, True])
@pytest.mark.parametrize("full_until", ["the claim", "the reboot"])
def test_a_bill_the_claim_could_not_book_outlives_its_retry(
    tmp_path, monkeypatch, retry_records, full_until
):
    """Two attempts die, and the ledger takes neither bill while the next
    one is claimed. Their records are the only ones of those bills after a
    restart, so what the retry writes must not hide them."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(MINE, at=at(1))
    events = run_dir(tmp_path, MINE) / "events.jsonl"

    with monkeypatch.context() as patch:

        def killed(event, cancel):
            if not events.parent.is_dir():
                _left_run(tmp_path, event)
            else:
                _append_events(
                    events, _run_start_record(2), _progress_record("4.40", 8)
                )
            raise SystemExit

        def retry(event, cancel):
            if retry_records:
                _append_events(
                    events, _run_start_record(3), _progress_record("8.80", 9)
                )
            if full_until == "the claim":
                patch.undo()
            return ReviewRun(False, error="no")

        patch.setattr(budget, "_append_line", _full_volume)
        for runner in (killed, killed, retry):
            # Each a new process: what the one before kept in memory is gone.
            worker = Worker(
                Board(tmp_path / "queue.json"),
                runner,
                Telemetry(SystemClock()),
                state_root=tmp_path,
                spend=_spend(tmp_path),
            )
            if runner is killed:
                with pytest.raises(SystemExit):
                    worker.run_one()
            else:
                assert worker.run_one()
    for _boot in range(2):
        _booted(tmp_path, Board(tmp_path / "queue.json"), [])
        spent = Decimal("3.30") if retry_records else Decimal("2.20")
        assert _spend(tmp_path).committed("o/a") == (spent, "")
        assert not events.parent.exists()
