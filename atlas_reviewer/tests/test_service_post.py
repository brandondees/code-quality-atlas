# SPDX-License-Identifier: MIT
"""COMMENT-only posting: a failure publishes nothing, and a retry does not
post a second review."""

import contextvars
import dataclasses
import inspect
import json
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from atlas_reviewer import coordinator
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_auth import (
    POST_PERMISSIONS,
    POST_WRITABLE,
    AppInstallationTokens,
)
from atlas_reviewer.grounding import (
    OUT_OF_TIME_NOTE,
    GroundingCommand,
    GroundingOutcome,
    GroundingPlan,
    GroundingResult,
)
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.lens_contract import Severity
from atlas_reviewer.notes import quote_untrusted
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.post_markdown import render_quoted
from atlas_reviewer.repo_config import PostConfigRead
from atlas_reviewer.service import (
    PostAuthError,
    PostNotCurrent,
    PostRejected,
    RateLimited,
    ReviewServer,
    Worker,
    before_send,
    config_from_env,
    main,
    serve,
)
from atlas_reviewer.service_post import (
    _OPTIONAL_READS_BUDGET_S,
    _STALE_HEADING,
    MAX_INLINE_COMMENTS,
    PostLedger,
    RefusedReviewEvent,
    ReviewPoster,
    _created_id,
    comment_only,
    comment_payload,
    error_marker_for,
    inline_body,
    marker_for,
    post_key,
    render_comment,
    repository_names,
)
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.service_run import (
    MAX_SETTINGS_NOTES,
    ParsedFinding,
    ReviewReport,
    ReviewRun,
    run_dir,
    summarize_draft,
)
from atlas_reviewer.service_status import app_review_id
from atlas_reviewer.telemetry import Telemetry
from atlas_reviewer.threads import finding_marker
from atlas_reviewer.verdict import STATUS_PREFIX

from .helpers import UNREADABLE_BODIES

SECRET = "webhook-secret-value"
SHA = "d" * 40
REPO = "brandondees/code-quality-atlas"
EVENT = PrEvent(REPO, 7, SHA)
REPORT = ReviewReport(
    lenses_run=("tracing-correctness-and-invariants",),
    lenses_not_run=("reviewing-concurrency-and-async: over the character budget",),
    files_note="Diff coverage after the model calls: PARTIAL. 1 of 2 file(s) in full.",
    files_not_read=("src/a.py",),
    limit_stops=("pull request diff | too large for one review pass | kept 1",),
    cost_lines=("reserved $1.00 actual $0.10",),
    recommended_event="APPROVE",
    coverage_complete=False,
)


EMPTY_THREADS = {
    "data": {
        "repository": {
            "pullRequest": {
                "reviewThreads": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [],
                }
            }
        }
    }
}


class GitHub:
    def __init__(
        self,
        *,
        post_status: int = 200,
        diff: str | None = None,
        reject_once_with_comments: bool = False,
        review_comments: list[dict[str, object]] | None = None,
        graphql: dict[str, object] | None = None,
        comments_status: int = 200,
    ) -> None:
        self.post_status = post_status
        self.diff = diff
        self.reject_once_with_comments = reject_once_with_comments
        self.review_comments = review_comments
        self.graphql = graphql
        self.comments_status = comments_status
        self.calls: list[tuple[str, str, bytes | None]] = []
        self.reviews: list[dict[str, object]] = []
        self.auth_seen: list[tuple[str, str]] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls.append((method, url, body))
        self.auth_seen.append((url, headers.get("Authorization", "")))
        if method == "GET":
            if headers.get("Accept") == "application/vnd.github.diff":
                if self.diff is None:
                    return HttpResponse(404, {}, b"")
                return HttpResponse(200, {}, self.diff.encode("utf-8"))
            if url.endswith("/comments?per_page=100"):
                if self.comments_status != 200:
                    return HttpResponse(self.comments_status, {}, b"")
                return HttpResponse(
                    200, {}, json.dumps(self.review_comments or []).encode()
                )
            if url.endswith("/pulls/7"):
                return HttpResponse(
                    200, {}, json.dumps({"base": {"sha": "c" * 40}}).encode()
                )
            return HttpResponse(200, {}, json.dumps(self.reviews).encode())
        if method == "POST" and url.endswith("/graphql"):
            return HttpResponse(
                200, {}, json.dumps(self.graphql or EMPTY_THREADS).encode()
            )
        payload = json.loads(body)
        if self.post_status != 200:
            return HttpResponse(self.post_status, {}, b"")
        if self.reject_once_with_comments and payload.get("comments"):
            self.reject_once_with_comments = False
            return HttpResponse(422, {}, b"")
        self.reviews.append(
            {
                "id": 9,
                "body": payload["body"],
                "commit_id": payload["commit_id"],
                "user": {"login": "code-quality-atlas[bot]", "type": "Bot"},
            }
        )
        return HttpResponse(200, {}, b'{"id": 9}')


class Tokens:
    def token(self) -> str:
        return "ghs_test"


class DiffTokens:
    """The diff reads' own token source, the way the factory mints it:
    read-only, a different token than the posting one."""

    def token(self) -> str:
        return "ghs_diff"


@pytest.fixture(autouse=True)
def _pre_create_hook_is_set():
    """Direct poster calls are not the worker. The worker installs the
    real check; these tests allow the create unless they clear the hook."""
    token = before_send.set(lambda: True)
    yield
    before_send.reset(token)


def _poster(
    tmp_path: Path, github: GitHub | None = None
) -> tuple[ReviewPoster, GitHub]:
    github = github or GitHub()
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
    )
    return poster, github


def _posted_body(github: GitHub) -> dict[str, str]:
    """The one review-create POST's payload; the GraphQL reads a post can
    also send are not review creates."""
    posts = [
        call for call in github.calls if call[0] == "POST" and "/reviews?" in call[1]
    ]
    assert len(posts) == 1
    payload = json.loads(posts[0][2] or b"")
    assert isinstance(payload, dict)
    return payload


def test_a_stop_during_the_listing_does_not_post(tmp_path):
    """A real poster, with only GitHub's HTTP faked.

    ``stop`` sets the job's cancel during the review list. ``begin_post``
    then refuses, so no create POST is sent and the draft stays. Removing
    the cancel check from ``begin_post`` lets the create through.
    """
    board = Board(tmp_path / "queue.json")
    directory = run_dir(tmp_path, EVENT)
    github = GitHub()
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET":
            board.cancel_active()
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    poster, _ = _poster(tmp_path, github)

    def runner(_event, _cancel):
        directory.mkdir(parents=True)
        (directory / "draft.md").write_text("the review\n", encoding="utf-8")
        return ReviewRun(True, REPORT)

    worker = Worker(
        board, runner, Telemetry(SystemClock()), poster.post, state_root=tmp_path
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert [call for call in github.calls if call[0] == "POST"] == []
    assert (directory / "draft.md").is_file()
    assert board.states() == ((SHA, JobState.POST_PENDING),)
    assert any(record.step == "review stopped" for record in worker._telemetry.events)


def test_begin_post_refuses_a_job_that_is_not_running_or_posting(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board._jobs[0]
    assert job.state is JobState.QUEUED
    assert board.begin_post(job) is False
    assert job.state is JobState.QUEUED


def test_a_non_bot_review_does_not_count_as_this_apps_post():
    marker = marker_for(post_key(EVENT))
    item = {
        "commit_id": SHA,
        "body": f"note {marker}",
        "id": 9,
        "user": {"login": "code-quality-atlas[bot]", "type": "User"},
    }
    assert app_review_id(item, (marker,), SHA, "code-quality-atlas[bot]") is None


def test_a_repeat_post_is_logged_as_already_posted(tmp_path):
    board = Board(tmp_path / "queue.json")
    github = GitHub()
    poster, _ = _poster(tmp_path, github)
    assert poster.post(EVENT, REPORT) is False
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        poster.post,
        state_root=tmp_path,
    )
    worker._publish(job, REPORT)
    assert (
        len(
            [
                call
                for call in github.calls
                if call[0] == "POST" and "/reviews?" in call[1]
            ]
        )
        == 1
    )
    assert any(
        record.step == "review already posted" for record in worker._telemetry.events
    )


def test_a_review_asked_for_again_posts_beside_the_first(tmp_path):
    """#1112: the head's first post does not answer for the review the
    requester asked for again -- it has its own ledger key and marker --
    and that second post is itself posted once."""
    github = GitHub()
    poster, _ = _poster(tmp_path, github)
    again = replace(EVENT, rerun=31)
    assert post_key(again) == f"{post_key(EVENT)}#rerun-31"
    assert poster.post(EVENT, REPORT) is False
    assert poster.post(again, REPORT) is False
    assert poster.post(again, REPORT) is True
    assert poster.post(EVENT, REPORT) is True
    bodies = [
        json.loads(call[2])["body"]
        for call in github.calls
        if call[0] == "POST" and "/reviews?" in call[1]
    ]
    assert len(bodies) == 2
    assert marker_for(post_key(EVENT)) in bodies[0]
    assert marker_for(post_key(again)) in bodies[1]
    assert marker_for(post_key(EVENT)) not in bodies[1]


def test_a_marker_already_on_the_pr_is_logged_as_already_posted(tmp_path):
    board = Board(tmp_path / "queue.json")
    github = GitHub()
    marker = marker_for(post_key(EVENT))
    github.reviews.append(
        {
            "id": 4,
            "body": marker,
            "commit_id": SHA,
            "user": {"login": "code-quality-atlas[bot]", "type": "Bot"},
        }
    )
    poster, _ = _poster(tmp_path, github)
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        poster.post,
        state_root=tmp_path,
    )
    worker._publish(job, REPORT)
    assert [call for call in github.calls if call[0] == "POST"] == []
    assert any(
        record.step == "review already posted" for record in worker._telemetry.events
    )


def test_a_stop_before_the_review_runs_is_logged(tmp_path):
    """``_stopped_or_superseded`` called directly on a claimed job: this
    pins that helper's log line only. The two tests below reach the
    worker's own early stops through ``run_one``."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    job.cancel.set()
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        lambda event, report: False,
        state_root=tmp_path,
    )
    worker._stopped_or_superseded(job, {"pr": 7, "sha12": SHA[:12], "repo": REPO})
    assert job.state is JobState.QUEUED
    assert any(record.step == "review stopped" for record in worker._telemetry.events)


def _stopped_lines(worker: Worker) -> list[dict[str, object]]:
    return [
        dict(record.fields)
        for record in worker._telemetry.events
        if record.step == "review stopped"
    ]


def test_a_stop_between_the_claim_and_the_run_is_logged(tmp_path):
    """Issue #675, through ``run_one``: the stop lands after its first
    stop check and before the review runs, so the claim is released
    without the runner. The job goes back to queued and the log says so.
    Dropping the record from ``_release_stopped`` leaves this stop with
    no line at all."""
    board = Board(tmp_path / "queue.json")
    ran: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        lambda event, report: False,
        state_root=tmp_path,
    )
    claim = board.claim

    def claim_then_stop():
        job = claim()
        worker._stop.set()
        return job

    board.claim = claim_then_stop
    board.enqueue(EVENT)
    assert worker.run_one() is False
    assert ran == []
    assert board.states() == ((SHA, JobState.QUEUED),)
    assert _stopped_lines(worker) == [{"pr": 7, "sha12": SHA[:12], "repo": REPO}]


def test_a_stop_while_the_review_runs_is_logged(tmp_path):
    """Issue #675, through ``run_one``: the job's cancel is set while the
    runner runs, the way ``stop`` sets it, and no newer head arrived. The
    job goes back to queued, nothing is published, and the log says the
    review stopped. Dropping the record from ``_release_stopped`` leaves
    this stop with no line at all."""
    board = Board(tmp_path / "queue.json")
    published: list[str] = []

    def runner(event, cancel):
        board.cancel_active()
        return ReviewRun(False, error="cancelled")

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        lambda event, report: published.append(event.head_sha) or False,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert published == []
    assert board.states() == ((SHA, JobState.QUEUED),)
    assert _stopped_lines(worker) == [{"pr": 7, "sha12": SHA[:12], "repo": REPO}]


def test_a_stop_whose_queue_save_fails_once_does_not_fail_the_job(
    tmp_path, monkeypatch
):
    """Issue #672, through ``run_one``: a stop cancels a running review and
    the one save that puts the job back to queued fails. The next save
    would work, so an error that reaches the fail-closed settle stores the
    job FAILED and no restart reviews that head. The job stays running, the
    failure is logged, and a reload queues it again. Mutant: the guard in
    ``_release_stopped`` removed."""
    board = Board(tmp_path / "queue.json")
    write = board._store.write
    failures = [OSError("disk")]

    def fail_once(*args, **kwargs):
        if failures:
            raise failures.pop()
        return write(*args, **kwargs)

    def runner(event, cancel):
        board.cancel_active()
        monkeypatch.setattr(board._store, "write", fail_once)
        return ReviewRun(False, error="cancelled")

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        lambda event, report: False,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert failures == []
    assert board.states() == ((SHA, JobState.RUNNING),)
    assert _stopped_lines(worker) == []
    assert any(
        record.step == "worker error" and "stop save failed" in (record.error or "")
        for record in worker._telemetry.events
    )
    assert Board(tmp_path / "queue.json").states() == ((SHA, JobState.QUEUED),)


def test_a_stop_line_the_log_cannot_take_leaves_the_job_queued(tmp_path):
    """The stop's log line is written after the claim is released, inside
    the worker's fail-closed scope: a sink that raises on it must not
    turn the requeued job into a failed one. Without the guard around
    the record in ``_release_stopped`` the error reaches the fail-closed
    settle and the job is stored FAILED."""
    board = Board(tmp_path / "queue.json")

    def runner(event, cancel):
        board.cancel_active()
        return ReviewRun(False, error="cancelled")

    class StopLineFails(Telemetry):
        def record(self, component, step, fields=None, **kwargs):
            if step == "review stopped":
                raise OSError("no space left on device")
            return super().record(component, step, fields, **kwargs)

    worker = Worker(
        board,
        runner,
        StopLineFails(SystemClock()),
        lambda event, report: False,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    worker.run_one()
    assert board.states() == ((SHA, JobState.QUEUED),)


def test_a_missing_pre_create_hook_does_not_post(tmp_path):
    board = Board(tmp_path / "queue.json")
    github = GitHub()
    poster, _ = _poster(tmp_path, github)

    def publish(event, report):
        token = before_send.set(None)
        try:
            return poster.post(event, report)
        finally:
            before_send.reset(token)

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        publish,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert [call for call in github.calls if call[0] == "POST"] == []
    assert board.states() == ((SHA, JobState.FAILED),)
    assert any(
        "pre-create check" in (record.error or "")
        for record in worker._telemetry.events
    )


def test_approve_and_request_changes_cannot_be_sent(tmp_path):
    poster, github = _poster(tmp_path)
    assert "event" not in inspect.signature(comment_payload).parameters
    for event in ("APPROVE", "REQUEST_CHANGES"):
        with pytest.raises(RefusedReviewEvent):
            comment_only(event)
        with pytest.raises(RefusedReviewEvent):
            poster._create(EVENT, {"commit_id": SHA, "body": "x", "event": event})
    assert github.calls == []
    payload = comment_payload(SHA, "hello")
    assert payload["event"] == "COMMENT"
    assert set(payload) == {"commit_id", "body", "event"}


def test_a_finished_review_is_one_comment_with_the_banner_and_the_lists(tmp_path):
    poster, github = _poster(tmp_path)
    poster.post(EVENT, REPORT)
    assert "per_page=100" in github.calls[0][1]
    payload = _posted_body(github)
    assert payload["event"] == "COMMENT"
    assert payload["commit_id"] == SHA
    body = payload["body"]
    assert "Advisory only" in body
    assert "not a substitute for the full Claude Code protocol review" in body
    assert "The draft recommended `APPROVE`" in body
    assert "That event was not sent" in body
    for text in (
        "tracing-correctness-and-invariants",
        "reviewing-concurrency-and-async",
        "PARTIAL",
        "src/a.py",
        "too large for one review pass",
        r"actual \$0.10",
        "## Findings",
        "## Lenses run",
        "## Lenses not run",
        "## Files read",
        "## Limit stops",
        "## Cost",
    ):
        assert text in body, text
    assert marker_for(post_key(EVENT)) in body
    poster.post(EVENT, REPORT)
    assert (
        len(
            [
                call
                for call in github.calls
                if call[0] == "POST" and "/reviews?" in call[1]
            ]
        )
        == 1
    )


def test_a_retry_finds_the_marker_when_the_local_record_was_lost(tmp_path):
    github = GitHub()
    first, _ = _poster(tmp_path, github)
    first.post(EVENT, REPORT)
    second = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "fresh.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
    )
    before = len(github.calls)
    second.post(EVENT, REPORT)
    assert [call[0] for call in github.calls[before:]] == ["GET"]
    assert second._ledger.seen(post_key(EVENT)) == 9


def test_a_failed_post_records_nothing(tmp_path):
    poster, github = _poster(tmp_path, GitHub(post_status=500))
    with pytest.raises(BoundaryError, match="HTTP 500"):
        poster.post(EVENT, REPORT)
    assert poster._ledger.seen(post_key(EVENT)) is None
    assert github.reviews == []


def test_a_failed_review_posts_nothing(tmp_path):
    board = Board(tmp_path / "queue.json")
    poster, github = _poster(tmp_path)

    def runner(event, cancel):
        raise RuntimeError("runner blew up")

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        poster.post,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert github.calls == []
    assert board.states() == ((SHA, JobState.FAILED),)


def test_a_post_failure_stays_unposted_until_a_later_try(tmp_path):
    board = Board(tmp_path / "queue.json")
    github = GitHub(post_status=500)
    poster, _ = _poster(tmp_path, github)
    clock = {"t": 1_000.0}
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        poster.post,
        state_root=tmp_path,
        now=lambda: clock["t"],
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.POST_PENDING),)
    assert poster._ledger.seen(post_key(EVENT)) is None
    github.post_status = 200
    directory = run_dir(tmp_path, EVENT)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text(
        "<!-- atlas-review-status: "
        '{"review_event": "COMMENT", "proposed_event": "COMMENT",'
        ' "coverage_complete": true, "changed_files": 1, "unreviewed_files": 0} -->\n'
        "\n## Model usage\n\n- actual $0.10\n",
        encoding="utf-8",
    )
    clock["t"] += 10_000
    worker._retry_post()
    assert board.states() == ((SHA, JobState.DONE),)
    posts = [call for call in github.calls if call[0] == "POST"]
    assert json.loads(posts[-1][2] or b"")["event"] == "COMMENT"


def test_a_human_review_with_the_marker_does_not_suppress_the_post(tmp_path):
    github = GitHub()
    github.reviews.append(
        {
            "id": 3,
            "body": marker_for(post_key(EVENT)),
            "commit_id": SHA,
            "user": {"login": "brandondees", "type": "User"},
        }
    )
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, REPORT)
    assert (
        len(
            [
                call
                for call in github.calls
                if call[0] == "POST" and "/reviews?" in call[1]
            ]
        )
        == 1
    )
    other = GitHub()
    other.reviews.append(
        {
            "id": 4,
            "body": marker_for(post_key(EVENT)),
            "commit_id": "e" * 40,
            "user": {"login": "code-quality-atlas[bot]", "type": "Bot"},
        }
    )
    again, _ = _poster(tmp_path / "other", other)
    again.post(EVENT, REPORT)
    assert (
        len(
            [
                call
                for call in other.calls
                if call[0] == "POST" and "/reviews?" in call[1]
            ]
        )
        == 1
    )


def test_a_huge_comment_keeps_the_idempotency_marker():
    report = ReviewReport(
        tuple(f"item-{i:04d}" for i in range(6000)), (), "note", (), (), (), "COMMENT"
    )
    key = post_key(EVENT)
    text = render_comment(report, key, lambda item: item)
    assert text.endswith(marker_for(key))
    assert "comment cut to fit the post limit" in text
    assert len(text) <= 65_000


FINDING = (
    "**L1-F1** [minor, defect, route: eng, introduced] calc.py:2 "
    "(tracing-correctness-and-invariants): rounds before summing. "
    "Fix: sum first"
)
SECOND_FINDING = "**L1-F2** [nit] calc.py:9 (lens): a magic constant. Fix: name it"


def test_the_findings_reach_the_post_whole_with_the_recommended_line():
    report = ReviewReport(
        (),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
        findings=(FINDING, SECOND_FINDING),
    )
    key = post_key(EVENT)
    body = render_comment(report, key, lambda item: item)
    findings = body.split("## Findings", 1)[1].split("## Lenses run", 1)[0]
    assert FINDING in findings
    assert SECOND_FINDING in findings
    # The section sits right after the recommended-event line. A tail that
    # overflows on its own forces the cut past every finding: they are
    # dropped whole, named in the section, and the marker survives the
    # hard cut that the overflowing tail still needs.
    huge = ReviewReport(
        (),
        (),
        "note",
        (),
        tuple(f"stop-{i:04d}" for i in range(6000)),
        (),
        "COMMENT",
        findings=(FINDING, SECOND_FINDING),
    )
    cut = render_comment(huge, key, lambda item: item)
    # The review is incomplete (no status flag), so the incomplete note
    # wins the emptied section (the #757 composition's precedence, the
    # fix brief's call) and the cut count folds into it -- the section
    # never reads as a plain cut note on an incomplete review.
    assert "None -- the review is incomplete" in cut
    assert "All 2 findings were cut to fit the post limit." in cut
    assert FINDING not in cut and "L1-F2" not in cut
    assert "[comment cut to fit the post limit]" in cut
    assert cut.endswith(marker_for(key))
    assert len(cut) <= 65_000


def test_the_cut_note_stands_alone_on_a_complete_review():
    """The same overflow on a complete review keeps the cut note as
    #757's Findings section wrote it: incompleteness only ever displaces
    the cut note, it does not reshape the complete review's."""
    report = ReviewReport(
        (),
        (),
        "note",
        (),
        tuple(f"stop-{i:04d}" for i in range(6000)),
        (),
        "COMMENT",
        findings=(FINDING, SECOND_FINDING),
        coverage_complete=True,
    )
    cut = render_comment(report, post_key(EVENT), lambda item: item)
    assert "[all 2 findings cut to fit the post limit]" in cut
    assert "the review is incomplete" not in cut


def test_a_long_non_finding_item_is_still_cut_at_the_two_hundred_default():
    """The findings are uncapped because they are already the controller's
    inert rendering; every other section keeps the 200-character quote
    default, pinned here so a raised default cannot pass unnoticed."""
    report = ReviewReport(
        (),
        (),
        "note",
        (),
        ("x" * 300,),
        (),
        "COMMENT",
    )
    body = render_comment(report, post_key(EVENT), lambda item: item)
    stops = body.split("## Limit stops", 1)[1].split("## Cost", 1)[0]
    assert "x" * 200 + "..." in stops
    assert "x" * 201 not in stops


_SPAN_FILLER = "stop-00000 | too large for one review pass | kept 1"


def _span_finding(n: int) -> str:
    return (
        f'**L1-F{n}** [minor, defect, route: eng, introduced] `"calc.py:2"` '
        "(tracing-correctness-and-invariants): the retry loop re-arms the "
        "wall timer before the ledger write lands, and a crash in between "
        "leaves the job unclaimed and unstuck until the next deploy, while "
        "the queue grows without bound and every later enqueue is silently "
        f"superseded for job {n}. "
        'Fix: `"record the ledger write before re-arming the timer"`'
    )


def test_the_cut_drops_whole_findings_and_never_splits_a_span():
    """Round 2 nit: the hard cut could land inside a finding's inner code
    span and leave an unclosed backtick run. The cut now drops whole
    findings from the end -- the draft lists them most severe first --
    and names the drops; reverting to the hard cut fails here on the span
    parity and on the kept findings' integrity."""
    key = post_key(EVENT)
    mark = marker_for(key)
    identity = lambda item: item
    findings = tuple(_span_finding(i) for i in (1, 2, 3))

    def base_part(stops: tuple) -> int:
        report = ReviewReport(
            (), (), "note", (), stops, (), "COMMENT", coverage_complete=True
        )
        out = render_comment(report, key, identity)
        assert out.endswith("\n\n" + mark)
        return len(out) - 2 - len(mark) - len("## Findings\n\nNone.")

    seed = (_SPAN_FILLER,) * 10
    per_item = (base_part((_SPAN_FILLER,) * 30) - base_part(seed)) // 20
    fs = lambda kept, note=0: (
        13 + sum(2 + len(f) for f in findings[:kept]) + max(kept - 1, 0) + note
    )
    drop_note = "[1 of 3 findings cut to fit the post limit]"
    upper = 65_000 - (fs(2, 1 + len(drop_note)) + 2 + len(mark))
    lower = 65_000 - (fs(3) + 2 + 2 + len(mark)) + 1
    target = (lower + upper) // 2
    stops = (_SPAN_FILLER,) * (10 + (target - base_part(seed)) // per_item)

    # Scenario preconditions: three findings overflow the limit, two plus
    # the in-section drop note fit -- the assertions below test the cut,
    # not the fixture arithmetic.
    assert base_part(stops) + fs(3) + 2 + 2 + len(mark) > 65_000
    assert base_part(stops) + fs(2, 1 + len(drop_note)) + 2 + len(mark) <= 65_000

    report = ReviewReport(
        (), (), "note", (), stops, (), "COMMENT", findings=findings,
        coverage_complete=True,
    )  # fmt: skip
    cut = render_comment(report, key, identity)
    assert cut.endswith("\n\n" + mark)
    assert len(cut) <= 65_000
    shown = [render_quoted(f) for f in findings]
    assert shown[0] in cut and shown[1] in cut
    assert shown[2] not in cut
    findings_part = cut.split("## Findings", 1)[1].split("## Lenses run", 1)[0]
    assert drop_note in findings_part
    assert "[comment cut to fit the post limit]" not in cut
    assert cut.count("`") % 2 == 0


_SPAN_ITEM = 'stop-{i:04d} | `"detail {i:04d} span"` | kept'


def test_the_hard_cut_fallback_lands_on_a_line_boundary():
    """Round 3 nit: the plain hard cut (a tail that overflows with no
    finding left to drop) could slice inside a quoted item's code span
    and leave an unclosed backtick run. The fallback now cuts at the last
    whole line, dropping the split line whole; the mid-line-cut mutant
    dies here on the last kept line's integrity."""
    key = post_key(EVENT)
    mark = marker_for(key)
    identity = lambda item: item

    # A tail of span-carrying one-line items sized to overflow the limit:
    # every rendered line is whole, so the cut must land between lines.
    stops = tuple(_SPAN_ITEM.format(i=i) for i in range(2000))
    report = ReviewReport(
        (), (), "note", (), stops, (), "COMMENT", coverage_complete=True
    )
    cut = render_comment(report, key, identity)
    assert cut.endswith("\n\n[comment cut to fit the post limit]\n\n" + mark)
    assert len(cut) <= 65_000
    assert cut.count("`") % 2 == 0
    content = cut.split("\n\n[comment cut", 1)[0]
    last = content.rstrip("\n").splitlines()[-1]

    expected = {
        f"- {render_quoted(quote_untrusted(_SPAN_ITEM.format(i=i), scrub=identity))}"
        for i in range(2000)
    }
    assert last in expected, last


def test_a_report_without_findings_posts_the_incomplete_none():
    """Issue #750: an incomplete review's empty Findings section read as a
    clean bill. The none names the incompleteness and the sections that
    record the stop; a complete review's none stays plain."""
    body = render_comment(REPORT, post_key(EVENT), lambda item: item)
    assert (
        "## Findings\n\nNone -- the review is incomplete, so this is not a "
        "clean bill; see Lenses not run and Limit stops." in body
    )
    assert "## Findings\n\nNone." not in body
    complete = replace(REPORT, coverage_complete=True)
    assert "## Findings\n\nNone." in render_comment(
        complete, post_key(EVENT), lambda item: item
    )


def test_an_incomplete_review_posts_the_stop_banner():
    """Issue #750: a budget-stopped review's post said 'Findings: None'
    under the advisory banner, and read as a clean review. A report whose
    coverage is not complete -- or that the status line cannot show
    complete -- carries the incompleteness banner above the findings; a
    complete report does not."""
    body = render_comment(REPORT, post_key(EVENT), lambda item: item)
    assert "REVIEW INCOMPLETE -- not a clean review" in body
    assert "An empty Findings section below means nothing was" in body
    # The banner sits above the Findings section, so a reader cannot reach
    # the empty findings without passing it.
    assert body.index("REVIEW INCOMPLETE") < body.index("## Findings")
    complete = replace(REPORT, coverage_complete=True)
    clean = render_comment(complete, post_key(EVENT), lambda item: item)
    assert "REVIEW INCOMPLETE" not in clean
    unknown = replace(REPORT, coverage_complete=None)
    assert "REVIEW INCOMPLETE -- not a clean review" in render_comment(
        unknown, post_key(EVENT), lambda item: item
    )


def test_a_review_whose_setup_failed_posts_the_no_tool_evidence_banner():
    """D1203's follow-up slice: the post names the lenses whose runner's
    declared setup failed, read from the status line's per-lens records,
    above the findings -- a lens with two such runs is named once. A
    report with no flagged record, or from before the record carried the
    flag, posts no banner."""
    flagged = replace(
        REPORT,
        coverage_complete=True,
        lens_summaries=(
            {
                "lens": "tracing",
                "attempts": 1,
                "attestation": "attested",
                "setup_failed": 1,
            },
            {
                "lens": "tracing",
                "attempts": 1,
                "attestation": "attested",
                "setup_failed": 1,
            },
            {
                "lens": "security",
                "attempts": 1,
                "attestation": "attested",
                "setup_failed": 0,
            },
            {"lens": "naming", "attempts": 0},
        ),
    )
    body = render_comment(flagged, post_key(EVENT), lambda item: item)
    banner = "> **NO TOOL EVIDENCE on 1 of 2 lens(es) (tracing).**"
    assert banner in body
    assert body.index(banner) < body.index("## Findings")
    # A review that stopped early after its lenses ran posts the partial
    # head, and the banner rides on that head too.
    stopped = replace(flagged, review_error="model key out of credit")
    partial = render_comment(stopped, post_key(EVENT), lambda item: item)
    assert "REVIEW PARTIAL" in partial
    assert banner in partial
    assert partial.index(banner) < partial.index("## Findings")
    old = replace(flagged, lens_summaries=({"lens": "tracing", "attempts": 1},))
    assert "NO TOOL EVIDENCE" not in render_comment(
        old, post_key(EVENT), lambda item: item
    )


def test_an_error_post_does_not_block_a_later_review_of_the_same_head(tmp_path):
    """D92's fix round: an error post dedupes under its own ledger key and
    its own marker, so a head whose review was refused is reviewable again
    once the key is served. Kills the plain-marker mutant (the error post
    recorded under the head's key and marker, which would make every later
    post of that head -- including the real review -- skip)."""
    key = post_key(EVENT)
    poster, github = _poster(tmp_path)
    error = replace(REPORT, review_error="model key out of credit", findings=())
    assert poster.post(EVENT, error) is False
    body = _posted_body(github)["body"]
    assert error_marker_for(key) in body
    assert marker_for(key) not in body
    # A retried error post dedupes against its own marker.
    assert poster.post(EVENT, error) is True
    # The head's own review is not blocked by the error post.
    assert poster.post(EVENT, REPORT) is False
    posts = [call for call in github.calls if call[0] == "POST"]
    review_body = json.loads(posts[-1][2] or b"")["body"]
    assert marker_for(key) in review_body
    assert error_marker_for(key) not in review_body
    assert poster.post(EVENT, REPORT) is True


def test_a_partial_refusal_post_keeps_the_findings_and_names_the_stop():
    """D92's fix round: a review whose lenses ran clean before the refusal
    posts as a partial review -- the findings stand, the banner names the
    fixed cause and what did not run -- never as the error post that says
    the review could not run, and never as an ordinary review. Kills the
    findings-dropping mutant (any review_error posting the error body) and
    the unnamed-stop mutant."""
    key = post_key(EVENT)
    report = replace(
        REPORT,
        review_error="model key out of credit",
        findings=("L1-F1 major `src/a.py:2` the loop drops the last item",),
        lenses_run=("tracing-correctness-and-invariants",),
    )
    body = render_comment(report, key, lambda item: item)
    assert "REVIEW PARTIAL -- not a clean review" in body
    assert "model key out of credit" in body
    assert "1 lens(es) did not run to their end" in body
    assert "L1-F1" in body
    assert "Review skipped -- not a review" not in body
    assert error_marker_for(key) in body


def test_a_partial_lens_ran_before_the_halt_posts_the_partial_banner():
    """D92's fix round 3: the service post reads the same set from the
    draft's ledger -- a PARTIAL lens counts as run (`_AGENTIC_RUN_STATES`
    is clean and partial) -- so a review with a partial lens and no
    verified finding posts the partial banner, not the error body that
    says the review could not run. Kills the error-body mutant (the post
    ignoring `lenses_run`) on the same case the coordinator's predicate
    test pins."""

    key = post_key(EVENT)
    report = replace(
        REPORT,
        review_error="model key out of credit",
        findings=(),
        lenses_run=("tracing-correctness-and-invariants",),
    )
    body = render_comment(report, key, lambda item: item)
    assert "REVIEW PARTIAL -- not a clean review" in body
    assert "Review skipped -- not a review" not in body
    assert error_marker_for(key) in body


def test_a_refusal_after_the_lenses_ran_names_no_not_run_lens():
    """D92's fix round: the re-assessment-after-clean case has no lens
    that failed to run, and the partial banner says so instead of naming
    a lens that did not run. Kills the count-of-zero mutant, which would
    claim a lens did not run when the stop came after the lenses."""
    key = post_key(EVENT)
    report = replace(
        REPORT,
        review_error="model key refused",
        findings=("L1-F1 major `src/a.py:2` the loop drops the last item",),
        lenses_not_run=(),
    )
    body = render_comment(report, key, lambda item: item)
    assert "REVIEW PARTIAL -- not a clean review" in body
    assert "the stop came after the lenses ran" in body
    assert "did not run to their end" not in body


def test_a_secret_and_markup_in_the_report_do_not_reach_the_comment(tmp_path):
    secret = "super-secret-value"
    report = ReviewReport(
        (f"see {secret} <!-- hide -->",),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
        findings=(f"see {secret} again",),
    )
    poster, github = _poster(tmp_path)
    poster._scrub = lambda text: text.replace(secret, "[REDACTED]")
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert secret not in body
    assert "<!-- hide" not in body
    assert r"\<\!-- hide" in body
    assert r"\[REDACTED\]" in body


def test_a_failed_lens_reason_does_not_carry_its_secret_to_the_comment(tmp_path):
    """Every report field goes through the poster's scrub -- the layer
    that does not have to trust the child's own scrubbing. The "Lenses
    not run" line is name-only now (issue #926), and the guard holds for
    whatever the field carries."""
    secret = "super-secret-value"
    reason = (
        "tracing-correctness-and-invariants: a model call failed; "
        f'detail `"endpoint refused {secret}"`'
    )
    report = ReviewReport((), (reason,), "note", (), (), (), "COMMENT")
    poster, github = _poster(tmp_path)
    poster._scrub = lambda text: text.replace(secret, "[REDACTED]")
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert secret not in body
    assert "a model call failed" in body
    assert "tracing-correctness-and-invariants" in body


def test_the_post_carries_the_trace_id_and_no_error_text(tmp_path):
    """#926, Brandon's scope: the posted comment names the failed lens and
    the run's trace id -- the handle to look the run up by -- and carries
    no error message, exception text, URL or provider detail. The
    failure's own text stays in the draft, the telemetry and the trace."""
    report = ReviewReport(
        (),
        ("tracing-correctness-and-invariants",),
        "note",
        (),
        (),
        (),
        "COMMENT",
        trace_id="c" * 32,
    )
    poster, github = _poster(tmp_path)
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert f"Trace id: `{'c' * 32}`" in body
    assert "tracing-correctness-and-invariants" in body


def test_the_error_post_carries_the_trace_id_too(tmp_path):
    """Review round 1 on #1042: a halted review's error post keeps its
    fixed shape -- the banner, the fixed cause, the idempotency marker,
    no findings and no coverage claim -- and still names the run's trace
    id when the draft's status line carried one: the halt is exactly when
    the handle matters. An empty trace id still produces no line."""
    report = ReviewReport(
        (),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
        review_error="model key refused",
        trace_id="c" * 32,
    )
    poster, github = _poster(tmp_path / "traced")
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert f"Trace id: `{'c' * 32}`" in body
    assert "model key refused" in body
    assert "## Findings" not in body

    untraced = ReviewReport(
        (),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
        review_error="model key refused",
    )
    poster, github = _poster(tmp_path / "untraced")
    poster.post(EVENT, untraced)
    assert "Trace id" not in _posted_body(github)["body"]


def test_a_post_without_a_trace_id_carries_no_trace_line(tmp_path):
    """A review that ran untraced posts no trace line: the placeholder
    would be a lie about a handle that does not exist."""
    report = ReviewReport(
        ("tracing-correctness-and-invariants",),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
    )
    poster, github = _poster(tmp_path)
    poster.post(EVENT, report)
    assert "Trace id" not in _posted_body(github)["body"]


def test_an_off_api_link_is_refused_and_not_followed(tmp_path):
    class OffApi(GitHub):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            self.calls.append((method, url, body))
            return HttpResponse(
                200,
                {"Link": '<https://evil.example/reviews>; rel="next"'},
                b"[]",
            )

    poster, github = _poster(tmp_path, OffApi())
    with pytest.raises(BoundaryError, match="off the API"):
        poster.post(EVENT, REPORT)
    assert [call[0] for call in github.calls] == ["GET"]


def _review_creates(github: GitHub) -> list[tuple[str, str, bytes | None]]:
    return [
        call for call in github.calls if call[0] == "POST" and "/reviews?" in call[1]
    ]


def test_a_post_the_ledger_already_holds_sends_no_request(tmp_path):
    """`ReviewPoster.post` twice on one poster. The second call returns
    True and adds no entry to the fake's call list, not even the review
    list GET: the ledger answers before any request. With the ledger
    check removed the marker scan still returns True, after a GET."""
    poster, github = _poster(tmp_path)
    assert poster.post(EVENT, REPORT) is False
    sent = len(github.calls)
    assert len(_review_creates(github)) == 1
    assert poster.post(EVENT, REPORT) is True
    assert len(github.calls) == sent


def test_a_review_list_past_the_page_cap_stops_the_post(tmp_path):
    """`max_pages=1` and a review list whose every page names a next
    one: the post raises instead of taking the unread pages as holding
    no earlier post, and no review is created. Without the raise the
    scan returns nothing found and the create is sent."""

    class Paged(GitHub):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            response = super().request(method, url, headers, body, timeout_s, max_bytes)
            if method == "GET" and "/reviews?" in url:
                link = f'<{url}&page=2>; rel="next"'
                return HttpResponse(200, {"Link": link}, response.body)
            return response

    github = Paged()
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        max_pages=1,
    )
    with pytest.raises(BoundaryError, match="cut off"):
        poster.post(EVENT, REPORT)
    assert [call[0] for call in github.calls] == ["GET"]


def test_a_ledger_write_that_fails_after_the_create_does_not_post_twice(
    tmp_path, monkeypatch
):
    """The ledger file's `os.replace` fails once, after GitHub accepted
    the review. `post` raises that OSError: `PostLedger.record` has no
    handler, and one that swallowed it would let `post` return False.
    The ledger file is not on disk, so a poster built on a fresh `PostLedger` at the
    same path -- the state after a restart -- has no ledger entry. It
    finds the review by its marker in the review list, returns True and
    sends no second create; with the marker scan removed it would."""
    from atlas_reviewer import service_post

    real = service_post.os.replace
    failures = [OSError(28, "No space left on device")]

    def replace_once(src, dst):
        if failures:
            raise failures.pop()
        return real(src, dst)

    monkeypatch.setattr(service_post.os, "replace", replace_once)
    poster, github = _poster(tmp_path)
    with pytest.raises(OSError, match="No space left"):
        poster.post(EVENT, REPORT)
    assert len(_review_creates(github)) == 1
    assert not (tmp_path / "posted.json").exists()
    restarted, _ = _poster(tmp_path, github)
    assert restarted.post(EVENT, REPORT) is True
    assert len(_review_creates(github)) == 1
    assert PostLedger(tmp_path / "posted.json").seen(post_key(EVENT)) == 9


def test_a_rate_limit_is_not_retried_as_a_server_error(tmp_path):
    github = GitHub(post_status=429)
    github_headers = {"Retry-After": "12", "x-ratelimit-reset": "1"}

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(429, github_headers, b"")

    github.request = request
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(RateLimited) as caught:
        poster.post(EVENT, REPORT)
    assert caught.value.retry_after == 12


def test_a_403_with_a_reset_header_and_budget_left_is_auth(tmp_path):
    github = GitHub()
    reset = str(int(time.time()) + 30)

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(
            403, {"x-ratelimit-reset": reset, "x-ratelimit-remaining": "12"}, b""
        )

    github.request = request
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(PostAuthError):
        poster.post(EVENT, REPORT)


def test_a_403_with_no_budget_left_waits_for_the_reset(tmp_path):
    github = GitHub()
    reset = str(int(time.time()) + 30)

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(
            403, {"x-ratelimit-reset": reset, "x-ratelimit-remaining": "0"}, b""
        )

    github.request = request
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(RateLimited) as caught:
        poster.post(EVENT, REPORT)
    assert 0 < caught.value.retry_after <= 30


def test_a_retry_after_above_15_minutes_is_capped_and_a_bare_403_is_auth(tmp_path):
    github = GitHub()

    def limited(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(429, {"Retry-After": "100000"}, b"")

    github.request = limited
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(RateLimited) as caught:
        poster.post(EVENT, REPORT)
    assert caught.value.retry_after == 900

    def bare(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(403, {}, b"")

    github.request = bare
    poster, _ = _poster(tmp_path / "bare", github)
    with pytest.raises(PostAuthError):
        poster.post(EVENT, REPORT)


def test_a_secondary_limit_with_no_headers_waits_a_minute(tmp_path):
    github = GitHub()

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(403, {}, b"You have exceeded a secondary rate limit")

    github.request = request
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(RateLimited) as caught:
        poster.post(EVENT, REPORT)
    assert caught.value.retry_after == 60


def _create_answers(github: GitHub, status: int, body: bytes) -> None:
    def request(method, url, headers, body_sent, timeout_s, max_bytes=None):
        github.calls.append((method, url, body_sent))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(status, {}, body)

    github.request = request


@pytest.mark.parametrize("body", UNREADABLE_BODIES, ids=["deep", "long-integer"])
@pytest.mark.parametrize(
    "read",
    [
        lambda poster: poster._prior_comments(EVENT),
        lambda poster: poster._graphql(EVENT, None),
        lambda poster: poster._pull_head(EVENT),
        lambda poster: poster._pull_base(EVENT),
        lambda poster: poster._create(EVENT, {"event": "COMMENT"}),
        lambda poster: poster._find(EVENT, "marker"),
        lambda poster: _created_id(poster._request("GET", "url", None), "comment"),
    ],
    ids=["comments", "graphql", "head", "base", "create", "find", "created-id"],
)
def test_a_reply_the_parser_refuses_is_a_boundary_error(
    tmp_path, monkeypatch, read, body
):
    """Issue #1612: neither body raises a `JSONDecodeError`."""
    poster, _ = _poster(tmp_path)
    monkeypatch.setattr(poster, "_request", lambda *a, **k: HttpResponse(200, {}, body))
    with pytest.raises(BoundaryError, match="returned non-JSON"):
        read(poster)


def test_a_401_that_mentions_a_secondary_limit_is_an_auth_error(tmp_path):
    """Issue #675: the review create answers 401 with the secondary-limit
    phrase in its body. That is a refused credential, so the post raises
    ``PostAuthError``. Testing the body before the status raises
    ``RateLimited`` here, and the worker would retry a bad credential."""
    github = GitHub()
    _create_answers(github, 401, b"You have exceeded a secondary rate limit")
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(PostAuthError):
        poster.post(EVENT, REPORT)


def test_a_429_secondary_limit_with_no_headers_waits_a_minute(tmp_path):
    """The other status the secondary-limit floor covers. Limiting the
    body check to 403 leaves this 429 a rate limit with a zero wait."""
    github = GitHub()
    _create_answers(github, 429, b"You have exceeded a secondary rate limit")
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(RateLimited) as caught:
        poster.post(EVENT, REPORT)
    assert caught.value.retry_after == 60


def test_a_head_in_the_ledger_is_answered_without_a_github_call(tmp_path):
    """A second ``post`` of a head this poster's ledger already holds
    returns True and sends nothing. Removing the ledger check still
    returns True, through the marker lookup, and spends a review-list
    GET to get there."""
    poster, github = _poster(tmp_path)
    assert poster.post(EVENT, REPORT) is False
    sent = len(github.calls)
    assert sent > 0
    assert poster.post(EVENT, REPORT) is True
    assert len(github.calls) == sent


def test_a_422_is_not_retried(tmp_path):
    github = GitHub()

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(422, {}, b"")

    github.request = request
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(PostRejected):
        poster.post(EVENT, REPORT)


def test_a_refused_token_mint_is_an_auth_failure(tmp_path):
    class Refused:
        def token(self) -> str:
            raise BoundaryError(
                "GitHub App token mint: HTTP 401 for https://api.github.com/x"
            )

    github = GitHub()
    poster = ReviewPoster(
        github, Refused(), PostLedger(tmp_path / "posted.json"), lambda text: text
    )
    with pytest.raises(PostAuthError):
        poster.post(EVENT, REPORT)
    assert github.calls == []


def test_an_auth_refusal_is_not_a_retryable_post_error(tmp_path):
    github = GitHub(post_status=401)

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        github.calls.append((method, url, body))
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        return HttpResponse(401, {}, b"")

    github.request = request
    poster, _ = _poster(tmp_path, github)
    with pytest.raises(PostAuthError):
        poster.post(EVENT, REPORT)
    assert [call[0] for call in github.calls if "/graphql" not in call[1]] == [
        "GET",
        "POST",
    ]


def test_a_moved_head_is_not_created(tmp_path):
    poster, github = _poster(tmp_path)
    token = before_send.set(lambda: False)
    try:
        with pytest.raises(PostNotCurrent):
            poster.post(EVENT, REPORT)
    finally:
        before_send.reset(token)
    assert [call[0] for call in github.calls] == ["GET"]


def test_a_post_attempt_stops_at_its_deadline(tmp_path):
    ticks = {"n": 0}

    def now() -> float:
        ticks["n"] += 1
        return 0.0 if ticks["n"] == 1 else 100.0

    github = GitHub()
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        now=now,
    )
    with pytest.raises(BoundaryError, match="deadline"):
        poster.post(EVENT, REPORT)
    assert github.calls == []


def test_another_apps_bot_does_not_suppress_the_post(tmp_path):
    github = GitHub()
    github.reviews.append(
        {
            "id": 4,
            "body": marker_for(post_key(EVENT)),
            "commit_id": SHA,
            "user": {"login": "evil-app[bot]", "type": "Bot"},
        }
    )
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, REPORT)
    assert (
        len(
            [
                call
                for call in github.calls
                if call[0] == "POST" and "/reviews?" in call[1]
            ]
        )
        == 1
    )


def test_sprites_and_openrouter_secrets_do_not_reach_the_comment(tmp_path):
    sprite = "org/1/sprites-secret-value"
    model = "sk-or-v1-secret-value"
    report = ReviewReport(
        (f"see {sprite} and {model}",), (), "note", (), (), (), "COMMENT"
    )
    poster, github = _poster(tmp_path)
    poster._scrub = lambda text: text.replace(sprite, "[REDACTED]").replace(
        model, "[REDACTED]"
    )
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert sprite not in body
    assert model not in body


def test_a_minted_token_in_the_report_does_not_reach_the_comment(tmp_path, monkeypatch):
    minted = "ghs_minted_value"

    class Minted:
        def __init__(self, *args, **kwargs):
            self._values: list[str] = []

        def token(self) -> str:
            self._values.append(minted)
            return minted

        def secrets(self) -> tuple[str, ...]:
            return tuple(self._values)

        def limit_timeout(self, seconds: float) -> None:
            return None

    monkeypatch.setattr("atlas_reviewer.service_post.AppInstallationTokens", Minted)
    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.service_post import publisher_from_env

    github = GitHub()
    poster = publisher_from_env(
        {
            "ATLAS_GITHUB_APP_ID": "5648875",
            "ATLAS_GITHUB_APP_PRIVATE_KEY": "pem-secret-value",
            "ATLAS_GITHUB_INSTALLATION_ID": "1",
            "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SPRITES_TOKEN": "org/1/sprites-secret-value",
            "ATLAS_SPRITES2_TOKEN": "org2-beta-secret-value",
            "ATLAS_OPENROUTER_API_KEY": "sk-or-v1-secret-value",
        },
        frozenset({REPO}),
        tmp_path,
        transport=github,
        clock=SystemClock(),
    )
    report = ReviewReport(
        (
            (
                f"leaked {minted} org/1/sprites-secret-value "
                "org2-beta-secret-value sk-or-v1-secret-value"
            ),
        ),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
    )
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert minted not in body
    assert "sprites-secret-value" not in body
    assert "org2-beta-secret-value" not in body
    assert "sk-or-v1-secret-value" not in body


def test_the_deadline_includes_the_token_mint(tmp_path):
    clock = {"t": 0.0}
    seen: list[float] = []

    class Mint:
        def token(self) -> str:
            clock["t"] = 100.0
            return "ghs_test"

        def limit_timeout(self, seconds: float) -> None:
            seen.append(seconds)

    github = GitHub()
    poster = ReviewPoster(
        github,
        Mint(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        now=lambda: clock["t"],
        bot_login="code-quality-atlas[bot]",
    )
    with pytest.raises(BoundaryError, match="deadline"):
        poster.post(EVENT, REPORT)
    assert github.calls == []
    assert seen and seen[0] <= 45


def test_a_corrupt_post_ledger_exits_2(tmp_path, capsys):
    (tmp_path / "posted.json").write_text("{", encoding="utf-8")
    code = main(
        env={
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
            "ATLAS_GITHUB_APP_ID": "5648875",
            "ATLAS_GITHUB_APP_PRIVATE_KEY": "pem-secret-value",
            "ATLAS_GITHUB_INSTALLATION_ID": "1",
            "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
        }
    )
    assert code == 2
    assert "post ledger" in capsys.readouterr().err


def test_stop_does_not_send_a_deferred_post(tmp_path):
    board = Board(tmp_path / "queue.json")
    posted: list[str] = []
    in_post = threading.Event()
    release = threading.Event()
    other = "e" * 40

    def publish(event, report):
        posted.append(event.head_sha)
        if event.head_sha == SHA:
            in_post.set()
            release.wait(2)
        return False

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        publish,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    board.enqueue(PrEvent(REPO, 8, other))
    worker.start()
    assert in_post.wait(2)
    for job in board._jobs:
        if job.event.head_sha == other:
            job.state = JobState.POST_PENDING
            job.retry_at = 0
    from atlas_reviewer.service_run import run_dir

    draft = run_dir(tmp_path, PrEvent(REPO, 8, other))
    draft.mkdir(parents=True)
    (draft / "draft.md").write_text("a deferred review\n", encoding="utf-8")

    def release_after_stop_begins():
        assert worker._stop.wait(2)
        release.set()

    helper = threading.Thread(target=release_after_stop_begins)
    helper.start()
    worker.stop(timeout=2)
    helper.join(timeout=2)
    assert posted == [SHA]
    assert other not in posted


def test_stop_after_the_post_is_claimed_does_not_send(tmp_path):
    board = Board(tmp_path / "queue.json")
    posted: list[str] = []

    def publish(event, report):
        posted.append(event.head_sha)
        return False

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        publish,
        state_root=tmp_path,
    )
    real = board.begin_post

    def begin_post(job):
        ok = real(job)
        worker._stop.set()
        job.cancel.set()
        return ok

    board.begin_post = begin_post
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert posted == []
    assert board.states() == ((SHA, JobState.POST_PENDING),)


def test_limit_timeout_stays_on_the_calling_thread():
    seen: dict[str, float] = {}

    class Transport:
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            seen["timeout"] = timeout_s
            payload = {
                "token": "ghs_minted_value",
                "expires_at": "2099-01-01T00:00:00Z",
                "permissions": {"pull_requests": "write"},
            }
            return HttpResponse(201, {}, json.dumps(payload).encode())

    tokens = AppInstallationTokens(
        Transport(),
        SystemClock(),
        app_id="5648875",
        private_key="not-used",
        installation_id=1,
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        encode=lambda claims, key: "jwt",
    )
    tokens.limit_timeout(7.5)

    def other() -> None:
        tokens.limit_timeout(1.0)

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert tokens.token() == "ghs_minted_value"
    assert seen["timeout"] == 7.5
    tokens._cached = None
    assert tokens.token() == "ghs_minted_value"
    assert seen["timeout"] == 30.0


def test_one_workers_deadline_does_not_clear_anothers(tmp_path):
    poster, _github = _poster(tmp_path)
    blocked = threading.Event()
    release = threading.Event()
    gate = threading.Lock()
    seen: dict[str, float | None] = {}

    class Transport:
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if method == "GET":
                return HttpResponse(200, {}, b"[]")
            with gate:
                first = "first" not in seen
                if first:
                    seen["first"] = 1.0
            if first:
                blocked.set()
                assert release.wait(2)
                seen["remaining"] = poster._remaining()
            review_id = 1 if first else 2
            return HttpResponse(201, {}, json.dumps({"id": review_id}).encode())

    poster._transport = Transport()
    other = PrEvent(REPO, 8, "e" * 40)
    # A new thread does not inherit the context. Copy it so the
    # pre-create hook set for this test is the one each post reads.
    first = threading.Thread(
        target=contextvars.copy_context().run, args=(poster.post, EVENT, REPORT)
    )
    second_ctx = contextvars.copy_context()
    second = threading.Thread(target=second_ctx.run, args=(poster.post, other, REPORT))
    first.start()
    assert blocked.wait(2)
    second.start()
    second.join(2)
    release.set()
    first.join(2)
    assert seen["remaining"] is not None
    assert seen["remaining"] > 0


def test_a_hostile_narrative_is_not_posted():
    secret = "sprt_secret_shaped_value"
    mention = "@everyone"
    image = "https://evil.example/tracker.png"
    draft = f"""\
## Review lenses

| Lens | Status | Characters | Chosen as | Why not run |
| --- | --- | --- | --- | --- |
| tracing-correctness-and-invariants | run whole | 10 | critical |  |

## Review narrative

{secret} {mention} ![]({image})
"""
    body = render_comment(summarize_draft(draft), post_key(EVENT), lambda text: text)
    payload = comment_payload(SHA, body)
    assert secret not in body
    assert mention not in body
    assert image not in body
    assert payload["event"] == "COMMENT"


def test_claim_post_refuses_a_stopped_worker(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.POST_PENDING)
    job.retry_at = 0
    stop = threading.Event()
    stop.set()
    assert board.claim_post(time.time(), stop=stop) is None
    assert board.states() == ((SHA, JobState.POST_PENDING),)


@pytest.mark.parametrize("stopped_by", ["retry", "run"])
def test_the_loop_starts_nothing_after_a_stop(tmp_path, stopped_by):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        lambda event, report: False,
        state_root=tmp_path,
    )
    calls: list[str] = []

    def step(name: str) -> bool:
        calls.append(name)
        if name == stopped_by:
            worker._stop.set()
        return False

    worker.run_one = lambda: step("run")  # type: ignore[method-assign]
    worker._retry_post = lambda: step("retry")  # type: ignore[method-assign]
    worker._loop()
    assert calls == (["retry"] if stopped_by == "retry" else ["retry", "run"])


def test_retry_post_does_not_claim_after_stop(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.POST_PENDING)
    job.retry_at = 0
    claimed: list[str] = []

    def claim_post(*_args, **_kwargs):
        claimed.append("claim")

    board.claim_post = claim_post  # type: ignore[method-assign]
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        lambda event, report: False,
        state_root=tmp_path,
    )
    worker._stop.set()
    worker._retry_post()
    assert claimed == []


def test_a_rejected_post_fails_without_a_retry(tmp_path):
    board = Board(tmp_path / "queue.json")
    calls: list[int] = []

    def publish(event, report):
        calls.append(1)
        raise PostRejected("HTTP 422")

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        publish,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    worker._retry_post()
    assert calls == [1]
    assert board.states() == ((SHA, JobState.FAILED),)
    refused = [event for event in worker._telemetry.events if "422" in event.error]
    assert refused
    assert refused[0].error.startswith("post rejected:")
    assert "post auth refused" not in refused[0].error


def test_the_service_log_scrubs_the_sprites_and_openrouter_secrets(
    tmp_path, monkeypatch, capsys
):
    """One event carrying both secrets, in its error text and in a
    field, is recorded on the telemetry `serve` built, while its sink
    is open. Neither secret is in the `service.jsonl` line or in the
    stderr line of the default `log`. A `serve` that built its
    telemetry without the scrub would write both to both."""
    captured: dict[str, object] = {}

    def fake_init(self, config, board, log):
        self.config = config
        self.board = board
        self.log = log
        self.worker = None

    sprite = "org/1/sprites-secret-value"
    model = "sk-or-v1-secret-value"

    def plant(self):
        # Stands in for the serving loop: the sink is open only while
        # `serve` is inside it.
        self.telemetry.record(
            "service",
            "planted",
            {"reason": f"field {sprite} {model}"},
            status="error",
            error=f"boom {sprite} {model}",
        )

    monkeypatch.setattr(ReviewServer, "__init__", fake_init)
    monkeypatch.setattr(ReviewServer, "serve_forever", plant)
    monkeypatch.setattr(ReviewServer, "server_close", lambda self: None)
    monkeypatch.setattr(Worker, "start", lambda self: None)
    monkeypatch.setattr(Worker, "stop", lambda self, timeout=30: None)
    real = Telemetry

    def capture(clock, sink=None, scrub=None, max_kept=500):
        captured["scrub"] = scrub
        return real(clock, sink=sink, scrub=scrub, max_kept=max_kept)

    monkeypatch.setattr("atlas_reviewer.service.Telemetry", capture)
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "ATLAS_SPRITES_TOKEN": sprite,
        "ATLAS_OPENROUTER_API_KEY": model,
    }
    assert serve(config_from_env(env), env) == 0
    scrub = captured["scrub"]
    assert callable(scrub)
    text = scrub(f"see {sprite} and {model}")
    assert sprite not in text
    assert model not in text
    written = (tmp_path / "service.jsonl").read_text(encoding="utf-8")
    printed = capsys.readouterr().err
    for output in (written, printed):
        assert "planted" in output
        assert "boom" in output
        assert "field" in output
        assert sprite not in output
        assert model not in output


def _minting_poster(tmp_path: Path, status: int, body: bytes) -> ReviewPoster:
    class Transport:
        def request(self, method, url, headers, body_bytes, timeout_s, max_bytes=None):
            if str(url).endswith("/access_tokens"):
                return HttpResponse(status, {}, body)
            return HttpResponse(200, {}, b"[]")

    tokens = AppInstallationTokens(
        Transport(),
        SystemClock(),
        app_id="5648875",
        private_key="not-used",
        installation_id=1,
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        encode=lambda claims, key: "jwt",
    )
    return ReviewPoster(
        Transport(),
        tokens,
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
    )


def test_a_mint_secondary_limit_is_retried(tmp_path):
    poster = _minting_poster(
        tmp_path, 403, b'{"message":"You have exceeded a secondary rate limit."}'
    )
    board = Board(tmp_path / "queue.json")
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        poster.post,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.POST_PENDING),)


def test_a_mint_401_is_not_retried(tmp_path):
    poster = _minting_poster(tmp_path, 401, b"")
    board = Board(tmp_path / "queue.json")
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        poster.post,
        state_root=tmp_path,
    )
    board.enqueue(EVENT)
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.FAILED),)


def test_an_allowlist_entry_without_an_owner_is_refused():
    with pytest.raises(ValueError, match="owner/name"):
        repository_names(frozenset({"noslash"}))


def test_the_posting_token_covers_one_account():
    with pytest.raises(ValueError, match="one GitHub account"):
        repository_names(frozenset({"alice/shared", "bob/shared"}))
    assert repository_names(frozenset({"alice/shared", "alice/other"})) == (
        "other",
        "shared",
    )


def test_limit_timeout_is_the_mint_socket_timeout():
    seen: dict[str, float] = {}

    class Transport:
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            seen["timeout"] = timeout_s
            payload = {
                "token": "ghs_minted_value",
                "expires_at": "2099-01-01T00:00:00Z",
                "permissions": {"pull_requests": "write"},
            }
            return HttpResponse(201, {}, json.dumps(payload).encode())

    tokens = AppInstallationTokens(
        Transport(),
        SystemClock(),
        app_id="5648875",
        private_key="not-used",
        installation_id=1,
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        encode=lambda claims, key: "jwt",
        timeout_s=30.0,
    )
    tokens.limit_timeout(7.5)
    assert tokens.token() == "ghs_minted_value"
    assert seen["timeout"] == 7.5


def test_main_does_not_listen_without_a_posting_token(tmp_path, capsys):
    code = main(
        env={
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        }
    )
    assert code == 2
    assert "ATLAS_GITHUB_APP_ID" in capsys.readouterr().err


# --------------------------------------------------- the delta post (#702)


def test_a_delta_post_cites_the_review_it_builds_on_and_shows_the_carry():
    report = ReviewReport(
        ("tracing-correctness-and-invariants",),
        (),
        "note",
        (),
        (),
        ("Model calls: 4; settled: $0.12; held at reservation: $0.",),
        "COMMENT",
        findings=("**P1** [carried, blocker] calc.py:4 (lens): rounds per line",),
        resolved=(
            (
                '**P2** calc.py:9: "the secret is logged". '
                'Reason, quoted: "the delta deletes the log line"'
            ),
        ),
        carried_unverified=('**P3** docs/x.md:2: "stale example"',),
    )
    key = post_key(EVENT)
    body = render_comment(report, key, lambda item: item, delta_from=EVENT.head_sha)
    # Mutant: the citation dropped -- the post would not say which earlier
    # review its carried findings build on, which the issue's contract
    # promises.
    assert f"Follows the review of `{EVENT.head_sha[:12]}`" in body
    assert "carried forward" in body
    assert "## Resolved by the new commits" in body
    assert "the delta deletes the log line" in body
    assert "## Carried, not re-verified" in body
    assert "stale example" in body
    # The carried finding rides in the Findings section like any other.
    assert (
        "rounds per line" in body.split("## Findings", 1)[1].split("## Resolved", 1)[0]
    )


def test_a_delta_post_lists_the_lens_decisions():
    """The posted comment summarizes the coordinator's per-lens decisions
    (D83): which lenses the follow-up re-ran and which it reused, each
    with the reason. Mutant: the section dropped -- the post would show
    the decision's outcome (lenses run / not run) without the judgment
    that decided it, and a reused lens would be invisible in the post
    entirely."""
    report = ReviewReport(
        ("sweeping-for-security",),
        (),
        "note",
        (),
        (),
        ("Model calls: 2; settled: $0.04; held at reservation: $0.",),
        "COMMENT",
        lens_decisions=(
            "`sweeping-for-security`: re-ran -- the delta touches the code",
            "`tracing-correctness-and-invariants`: reused -- the incoming changes only merge the base branch",
        ),
    )
    body = render_comment(
        report, post_key(EVENT), lambda item: item, delta_from=EVENT.head_sha
    )
    assert "## Lens decisions" in body
    assert "re-ran -- the delta touches the code" in body
    assert "reused -- the incoming changes only merge the base branch" in body
    # The decisions sit with the lens lists, before the files section.
    assert body.index("## Lens decisions") < body.index("## Files read")


def test_a_full_post_has_no_lens_decisions_section():
    report = ReviewReport(("lens",), (), "note", (), (), (), "COMMENT")
    body = render_comment(report, post_key(EVENT), lambda item: item)
    assert "## Lens decisions" not in body


def test_a_full_post_has_no_delta_citation_or_sections():
    report = ReviewReport(("lens",), (), "note", (), (), (), "COMMENT")
    body = render_comment(report, post_key(EVENT), lambda item: item)
    assert "Follows the review of" not in body
    assert "## Resolved by the new commits" not in body
    assert "## Carried, not re-verified" not in body


# ------------------------------------------------- round-5 fixes (#748)


def test_the_post_quotes_the_carry_note_instead_of_claiming_a_carry(tmp_path):
    """The follow-up line is honest about what the carry-forward did
    (round-5 review of #748): the draft's delta note rides through
    `ReviewReport`, and a note that says the round record could not be
    read replaces the carried-forward claim -- an unreadable record is
    not a review with no prior findings. Mutant: the note ignored, which
    posts the false carried-forward sentence over a lost chain."""
    from atlas_reviewer.verdict import STATUS_PREFIX

    draft = (
        f'{STATUS_PREFIX}{{"mode": "agentic", "review_event": "COMMENT", '
        f'"coverage_complete": false, "delta_note": "the round log file '
        f'could not be read, so no earlier findings could be carried"}}'
        " -->\n\n"
        "## Findings\n\nNone.\n"
    )
    report = summarize_draft(draft)
    assert report.coverage_complete is False
    assert "could not be read" in report.delta_note
    old, new = "3" * 40, "4" * 40
    body = render_comment(report, post_key(report_event(old, new)), str, delta_from=old)
    assert "could not be read" in body
    # Mutant target: the carried-forward claim over the unread record.
    assert "carried forward below" not in body


def test_a_resolution_reason_longer_than_the_quoting_default_survives():
    """The resolved and carried sections post the controller's bullets
    scrubbed and uncapped (round-5 review of #748): the bullets were
    already quoted when the draft was written, and re-quoting them cut a
    resolution's reason at 200 characters well below the post limit.
    Mutant: the ordinary `_section` rendering restored, which cuts the
    reason."""
    reason = (
        "P1: the follow-up replaced the per-line rounding with one single "
        "round over the cart's aggregate total, so the quoted drift line "
        "no longer exists at this head, and the release note documents "
        "how the historical stored totals stay comparable across the change"
    )
    assert len(reason) > 200
    report = ReviewReport((), (), "note", (), (), (), "COMMENT", resolved=(reason,))
    body = render_comment(report, post_key(EVENT), str)
    assert reason in body


def report_event(old: str, new: str):
    from atlas_reviewer.domain import PrEvent

    return PrEvent("example-org/example-app", 42, new, delta_from=old)


# --------------------------------------------- the repo's post settings (S3)


def _findings_report(findings: tuple[str, ...]) -> ReviewReport:
    return dataclasses.replace(REPORT, findings=findings)


def _floor(**overrides: object) -> PostConfigRead:

    fields: dict[str, object] = {
        "floor": None,
        "verbosity": "full",
        "notes": (),
        **overrides,
    }
    return PostConfigRead(**fields)  # type: ignore[arg-type]


_BLOCKER = (
    "**L1-F1** [blocker, defect, route: eng, introduced] `a.py:1` "
    "(reviewing-api-contract-safety): breaks callers"
)
_MAJOR = (
    "**L1-F2** [major, defect, route: eng, introduced] `a.py:2` "
    "(checking-restraint): overbuilt"
)
_MINOR = (
    "**L1-F3** [minor, defect, route: eng, introduced] `a.py:3` "
    "(checking-restraint): naming"
)
_NIT = (
    "**L1-F4** [nit, defect, route: eng, introduced] `a.py:4` "
    "(checking-restraint): wording"
)
_FLOOR_TIER_NIT = (
    "**L1-F5** [nit, defect, route: eng, introduced] `a.py:5` "
    "(hunting-silent-failures): the swallowed OSError hides the refusal"
)


def test_a_post_without_the_post_config_is_the_unchanged_body():
    """None and the parsed default render the body the service has always
    sent: the floor's default posts everything and the full body stands."""
    from atlas_reviewer.repo_config import DEFAULT_POST_CONFIG

    body = render_comment(REPORT, "k", lambda text: text)
    assert (render_comment(REPORT, "k", lambda text: text, post=None) == body) and (
        render_comment(REPORT, "k", lambda text: text, post=DEFAULT_POST_CONFIG) == body
    )


def test_the_floor_holds_below_floor_findings_and_names_the_key():
    """The repo's floor took effect and the post says so: the key and the
    level in the head, the held count in the Findings section."""
    from atlas_reviewer.lens_contract import Severity

    report = _findings_report((_BLOCKER, _MAJOR, _MINOR, _NIT))
    body = render_comment(
        report, "k", lambda text: text, post=_floor(floor=Severity("major"))
    )
    assert "`review_severity_floor: major`" in body
    assert "held in the draft, not this post" in body
    assert _BLOCKER in body and _MAJOR in body
    assert _MINOR not in body and _NIT not in body
    assert "[2 below-floor finding(s) from preference-tier lenses" in body


def test_an_emptied_findings_section_cannot_read_clean():
    """A floor above every finding leaves no bullet -- and no plain
    `None.`. The fixture report's coverage flag is absent, so the review
    is incomplete and the incomplete note wins the empty section (the
    #757 composition's precedence), with the held count folded into it:
    both truths, in one section."""
    from atlas_reviewer.lens_contract import Severity

    report = _findings_report((_MINOR, _NIT))
    body = render_comment(
        report, "k", lambda text: text, post=_floor(floor=Severity("blocker"))
    )
    findings = body.split("## Findings\n\n", 1)[1].split("\n\n## ", 1)[0]
    assert "the review is incomplete" in findings
    assert "not a clean bill" in findings
    assert "The repo's severity floor also held 2 below-floor finding(s)" in findings
    assert findings.strip() != "None."


def test_an_emptied_findings_section_on_a_complete_review_names_the_hold():
    """The same floor on a complete review -- coverage flag true -- gets
    the hold note as its own: the incompleteness note is the incomplete
    review's, not the complete review's."""
    from atlas_reviewer.lens_contract import Severity

    report = dataclasses.replace(
        _findings_report((_MINOR, _NIT)), coverage_complete=True
    )
    body = render_comment(
        report, "k", lambda text: text, post=_floor(floor=Severity("blocker"))
    )
    findings = body.split("## Findings\n\n", 1)[1].split("\n\n## ", 1)[0]
    assert "no finding at or above the repo's severity floor" in findings
    assert "2 below-floor finding(s)" in findings
    assert "the review is incomplete" not in findings


def test_a_floor_tier_lens_finding_survives_any_floor_in_the_post():
    """The tier rule carries over unchanged (D81 Q3): the post never
    holds a floor-tier lens's finding, whatever the repo raised its
    floor to."""
    from atlas_reviewer.lens_contract import Severity

    report = _findings_report((_FLOOR_TIER_NIT, _MINOR))
    body = render_comment(
        report, "k", lambda text: text, post=_floor(floor=Severity("blocker"))
    )
    assert _FLOOR_TIER_NIT in body
    assert _MINOR not in body


def test_a_fail_open_post_line_is_named_and_never_echoes_the_value():
    """An unusable floor line took nothing down with it -- the default
    stands, every finding posts -- and the post names the condition
    without echoing the rejected value."""
    report = _findings_report((_MINOR,))
    body = render_comment(
        report,
        "k",
        lambda text: text,
        post=_floor(
            notes=(
                (
                    "the reviewed repo's default-branch REVIEW.md carries a "
                    "review_severity_floor: line that is not one of the "
                    "severity names; it is ignored and the default "
                    "(post every finding) stands"
                ),
            )
        ),
    )
    assert "review_severity_floor:" in body
    assert "ignored and the default" in body
    assert _MINOR in body


def _settings_draft(tmp_path, monkeypatch) -> str:
    """A real offline review's draft, of a repo whose merge-base REVIEW.md
    names a tier, a mode above the operator's cap and an unknown key, and
    whose default-branch copy holds a test-commands line it cannot use. One
    of its declared commands did not fit the grounding pass's budget."""
    from .helpers import FIXTURE
    from .test_cli import run_cli

    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURE, fixtures)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_model_tier: fast\nreview_mode: deep\nreview_wibble: on\n",
        encoding="utf-8",
    )
    (fixtures / "REVIEW.md").write_text(
        "review_test_commands: rm -rf / && true\n", encoding="utf-8"
    )
    command = GroundingCommand("lint", "npm run lint", "npm", "ci.yml")
    late = GroundingResult(command, note=f"{OUT_OF_TIME_NOTE} (3s left)")
    lost = GroundingResult(command, note="the exec failed: https://internal.example")
    monkeypatch.setattr(
        coordinator,
        "synthesize",
        lambda *args, _real=coordinator.synthesize, **kwargs: _real(
            *args,
            **{
                **kwargs,
                "grounding": GroundingOutcome(GroundingPlan((command,)), (late, lost)),
            },
        ),
    )
    code, draft, err = run_cli(
        "--state-dir", str(tmp_path / "state"), "agentic-review", "--dry-run",
        "--event", str(FIXTURE / "event.json"), "--fixtures", str(fixtures),
        "--pool-size", "1", "--depth", "review",
        "--lens-script", str(FIXTURE / "scenarios" / "approve.json"),
    )  # fmt: skip
    assert code == 0, err
    return draft


def test_the_post_says_how_the_repos_settings_were_read(tmp_path, monkeypatch):
    """#1415: the notes were in the draft alone, which the service deletes.
    The severity floor and the brief dial hide none of them. Mutants: the
    status line without its notes, the report without them, and a brief
    post that drops the section."""
    report = summarize_draft(_settings_draft(tmp_path, monkeypatch))
    for config in (None, _floor(floor=Severity.BLOCKER), _floor(verbosity="brief")):
        body = render_comment(report, "k", identity, post=config)
        notes = body.split("## Review settings\n\n", 1)[1].replace("\\", "")
        for said in (
            "review_test_commands:",
            "review_wibble:",
            "is ignored",
            "review_model_tier:",
            "the deep review mode was asked for",
            "caps reviews at quick",
            "the review's risk level was",
            "the declared command npm run lint was not run",
        ):
            assert said in notes, said
        # The picker's reply is model text, and a lost command's note quotes
        # an error: both stay in the draft. So does the rejected value.
        assert "Lens selection" not in body
        assert "internal.example" not in body
        assert "rm -rf" not in body


def test_a_draft_without_settings_notes_posts_no_section():
    """An older draft, and a field no coordinator writes."""
    status = {"mode": "agentic", "review_event": "COMMENT", "coverage_complete": True}
    for extra in (
        {},
        {"settings_notes": []},
        {"settings_notes": "x"},
        {"settings_notes": [1, None, ""]},
    ):
        line = f"{STATUS_PREFIX}{json.dumps({**status, **extra})} -->"
        report = summarize_draft(f"{line}\n\nhead\n")
        assert report.notes == ()
        assert "Review settings" not in render_comment(report, "k", identity)


def test_the_settings_notes_are_bounded_and_inert():
    status = {
        "mode": "agentic",
        "review_event": "COMMENT",
        "settings_notes": ["<b>@owner</b> " + "x" * 5000, *["note"] * 30],
    }
    report = summarize_draft(f"{STATUS_PREFIX}{json.dumps(status)} -->\n\nhead\n")
    assert len(report.notes) == MAX_SETTINGS_NOTES + 1
    assert report.notes[-1] == "11 more note(s) are not shown"
    body = render_comment(report, "k", identity)
    assert "\\<b\\>`@owner`" in body
    assert len(max(body.splitlines(), key=len)) < 1_100


def test_a_post_over_the_limit_gives_up_the_settings_before_a_finding():
    finding = inline_finding("L1-F1", "calc.py:2", "y" * 500, fix="z" * 90)
    body = ""
    count = 0
    while "Left out to fit" not in body:
        count += 1
        report = dataclasses.replace(
            _inline_report(*[finding] * count), notes=("a note " * 100,) * 20
        )
        body = render_comment(report, "k", identity)
        assert body.count("y" * 500) == count
    assert "a note" not in body.split("## Review settings", 1)[1]
    assert len(body) <= 65_000


def test_the_brief_post_drops_the_bookkeeping_and_keeps_the_protected():
    """The verbosity dial's one lower position: the lens bookkeeping and
    the cost lines go; the Findings section, the coverage note, the
    limit stops and the delta's carried record stay. The fixture
    report's coverage flag is made complete so this pins the dial alone;
    the incomplete interaction has its own test."""
    from atlas_reviewer.repo_config import POST_VERBOSITY_BRIEF

    report = dataclasses.replace(REPORT, coverage_complete=True)
    body = render_comment(
        report, "k", lambda text: text, post=_floor(verbosity=POST_VERBOSITY_BRIEF)
    )
    assert "## Lenses run" not in body
    assert "## Lenses not run" not in body
    assert "## Cost" not in body
    for kept in ("## Findings", "## Files read", "## Limit stops"):
        assert kept in body, kept
    assert REPORT.files_note in body
    assert "`review_post_verbosity: brief`" in body


def _secret_bullets(count):
    return tuple(
        f'possible committed secret (github-token) in `"config/k{n:03d}.py:1"`, '
        "introduced; rotate if real"
        for n in range(count)
    )


def test_the_secrets_section_survives_the_floor_the_brief_form_and_the_cut():
    """Issue #1417: a committed secret is the controller's finding, so none
    of the settings that lower the post removes it, and a tail that cuts
    every finding out of the body does not reach it."""
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.repo_config import POST_VERBOSITY_BRIEF

    report = dataclasses.replace(
        REPORT,
        limit_stops=tuple(f"stop-{i:04d}" for i in range(6000)),
        findings=(FINDING, SECOND_FINDING),
        secrets=_secret_bullets(1),
    )
    post = _floor(floor=Severity.BLOCKER, verbosity=POST_VERBOSITY_BRIEF)
    body = render_comment(report, "k", lambda text: text, post=post)
    assert "comment cut to fit the post limit" in body
    assert FINDING not in body
    assert "## Possible committed secrets" in body
    assert "(github-token) in `config/k000.py:1`, introduced; rotate if real" in body


def test_a_long_list_of_secrets_is_capped_and_the_rest_counted():
    from atlas_reviewer.service_post import MAX_POSTED_SECRETS

    report = dataclasses.replace(REPORT, secrets=_secret_bullets(MAX_POSTED_SECRETS))
    body = render_comment(report, "k", lambda text: text)
    assert body.count("rotate if real") == MAX_POSTED_SECRETS
    assert "more in the draft" not in body
    report = dataclasses.replace(
        REPORT, secrets=_secret_bullets(MAX_POSTED_SECRETS + 3)
    )
    body = render_comment(report, "k", lambda text: text)
    assert body.count("rotate if real") == MAX_POSTED_SECRETS
    assert "[3 more in the draft]" in body


def test_a_partial_post_names_a_committed_secret_and_an_error_post_does_not():
    """Issue #1417: a review a refused key stopped part-way still posts what
    the scan found. One that never ran posts only that it was not a review
    (D92); its draft lists the secret, and a later review posts it."""
    refused = ReviewReport(
        (), (), "", (), (), (), "", review_error="model key out of credit",
        coverage_complete=False, secrets=_secret_bullets(1),
    )  # fmt: skip
    body = render_comment(refused, "k", lambda text: text)
    assert "not a review" in body
    assert "committed secret" not in body
    partial = dataclasses.replace(refused, lenses_run=("tracing",))
    body = render_comment(partial, "k", lambda text: text)
    assert "REVIEW PARTIAL" in body
    assert "config/k000.py:1" in body


def test_an_incomplete_brief_post_keeps_lenses_not_run():
    """The #757 composition's brief-aware pointer (the fix brief's
    call): an incomplete review's banner and its Findings note point the
    reader at "Lenses not run" by name, so an incomplete brief post
    keeps that section -- the pointer resolves, never dangles. Kills the
    mutant that drops it from the incomplete brief post."""
    from atlas_reviewer.repo_config import POST_VERBOSITY_BRIEF

    report = dataclasses.replace(
        REPORT,
        coverage_complete=False,
        lenses_not_run=("reviewing-concurrency-and-async: over the budget",),
    )
    body = render_comment(
        report, "k", lambda text: text, post=_floor(verbosity=POST_VERBOSITY_BRIEF)
    )
    assert "## Lenses not run" in body
    assert "reviewing-concurrency-and-async: over the budget" in body
    assert "REVIEW INCOMPLETE" in body
    # The bookkeeping the dial still drops on the incomplete post.
    assert "## Lenses run" not in body
    assert "## Cost" not in body


def test_the_floor_on_an_incomplete_review_never_hides_the_incompleteness():
    """Held-count does not beat the incomplete note (the fix brief's
    call): a floor above every finding on an incomplete review renders
    the incomplete note, with the held count folded into it. Kills the
    mutant that lets the held note win the section."""
    from atlas_reviewer.lens_contract import Severity

    report = dataclasses.replace(
        _findings_report((_MINOR, _NIT)), coverage_complete=False
    )
    body = render_comment(
        report, "k", lambda text: text, post=_floor(floor=Severity("blocker"))
    )
    findings = body.split("## Findings\n\n", 1)[1].split("\n\n## ", 1)[0]
    assert findings.startswith("None -- the review is incomplete")
    assert "not a clean bill" in findings
    assert "The repo's severity floor also held 2 below-floor finding(s)" in findings


def test_the_floor_and_the_brief_dial_compose_on_an_incomplete_review():
    """All three at once: incomplete, every finding held by a blocker
    floor, and the brief dial. The banner and the incomplete note stand,
    the held count is named, and both pointed-at sections render."""
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.repo_config import POST_VERBOSITY_BRIEF

    report = dataclasses.replace(
        _findings_report((_MINOR, _NIT)),
        coverage_complete=False,
        lenses_not_run=("reviewing-concurrency-and-async: over the budget",),
    )
    body = render_comment(
        report,
        "k",
        lambda text: text,
        post=_floor(floor=Severity("blocker"), verbosity=POST_VERBOSITY_BRIEF),
    )
    findings = body.split("## Findings\n\n", 1)[1].split("\n\n## ", 1)[0]
    assert findings.startswith("None -- the review is incomplete")
    assert "The repo's severity floor also held 2 below-floor finding(s)" in findings
    assert "## Lenses not run" in body
    assert "## Limit stops" in body
    assert "## Files read" in body
    assert "## Lenses run" not in body
    assert "## Cost" not in body


def test_the_brief_post_keeps_the_delta_sections_and_decisions_go():
    """A delta review's resolved and carried sections are finding-bearing
    and stay in the brief body; the per-lens decisions are bookkeeping
    and go."""
    from atlas_reviewer.repo_config import POST_VERBOSITY_BRIEF

    report = dataclasses.replace(
        REPORT,
        resolved=("**L1-F1** [major, defect] resolved by the new commit",),
        carried_unverified=("**L1-F2** [carried, minor] not re-verified",),
        lens_decisions=("reused L1: the delta touched none of its paths",),
    )
    body = render_comment(
        report,
        "k",
        lambda text: text,
        delta_from="a" * 40,
        post=_floor(verbosity=POST_VERBOSITY_BRIEF),
    )
    assert "## Resolved by the new commits" in body
    assert "## Carried, not re-verified" in body
    assert "## Lens decisions" not in body


def test_the_floor_and_the_brief_dial_compose():
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.repo_config import POST_VERBOSITY_BRIEF

    report = _findings_report((_MAJOR, _MINOR, _NIT))
    body = render_comment(
        report,
        "k",
        lambda text: text,
        post=_floor(floor=Severity("major"), verbosity=POST_VERBOSITY_BRIEF),
    )
    assert "`review_severity_floor: major`" in body
    assert "`review_post_verbosity: brief`" in body
    assert _MAJOR in body and _MINOR not in body
    assert "## Cost" not in body and "## Limit stops" in body


def test_the_poster_reads_its_post_config_source(tmp_path):
    """The r1 Minor's seam: the poster's `post` reads the source it is
    handed -- the floor reaches the rendered body through the poster
    itself, not only through `render_comment`. Kills the mutant that
    ignores the source."""
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.repo_config import PostConfigRead

    poster, github = _poster(tmp_path)
    source_calls: list[int] = []

    def source() -> PostConfigRead:
        source_calls.append(1)
        return PostConfigRead(Severity("major"), "full", ())

    poster.post(EVENT, _findings_report((_BLOCKER, _MINOR)), post_config=source)
    body = _posted_body(github)["body"]
    assert "`review_severity_floor: major`" in body
    assert _BLOCKER in body
    assert _MINOR not in body
    assert "[1 below-floor finding(s) from preference-tier lenses" in body
    assert source_calls == [1]


def test_an_already_posted_head_never_reads_the_post_config_source(tmp_path):
    """The source is lazy on purpose: the poster reads it after its own
    dedupe checks, so an already-posted head spends no read."""
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.repo_config import PostConfigRead

    poster, _github = _poster(tmp_path)
    source_calls: list[int] = []

    def source() -> PostConfigRead:
        source_calls.append(1)
        return PostConfigRead(Severity("major"), "full", ())

    poster.post(EVENT, REPORT, post_config=source)
    poster.post(EVENT, REPORT, post_config=source)
    assert source_calls == [1]


def test_the_cut_and_the_hold_compose_and_both_are_named():
    """Nit 1 (r1 review of #770): a post that overflowed and cut every
    kept finding, on a complete review with a floor that also held
    findings, names both -- the cut note carries the held count, so the
    corner cannot hide what the floor kept out."""
    from atlas_reviewer.lens_contract import Severity

    report = ReviewReport(
        (),
        (),
        "note",
        (),
        tuple(f"stop-{i:04d}" for i in range(6000)),
        (),
        "COMMENT",
        findings=(_BLOCKER, _MAJOR, _MINOR, _NIT),
        coverage_complete=True,
    )
    body = render_comment(
        report, "k", lambda text: text, post=_floor(floor=Severity("major"))
    )
    findings = body.split("## Findings\n\n", 1)[1].split("\n\n## ", 1)[0]
    assert "[all 2 findings cut to fit the post limit]" in findings
    assert "The repo's severity floor also held 2 below-floor finding(s)" in findings
    assert findings.strip() != "None."


def test_the_tenant_key_does_not_reach_the_comment(tmp_path, monkeypatch):
    """The poster's half of the Major-1 fix (r1 review of #776): the
    poster's redactor reads the runs' holder, so a report field that
    somehow carries the tenant key the run resolved is redacted from the
    comment too -- the poster's redaction is the layer that does not
    have to trust the child's own scrubbing."""
    minted = "ghs_minted_value"
    tenant_key = "sk-tenant-fixture-not-a-real-key"

    class Minted:
        def __init__(self, *args, **kwargs):
            self._values: list[str] = []

        def token(self) -> str:
            self._values.append(minted)
            return minted

        def secrets(self) -> tuple[str, ...]:
            return tuple(self._values)

        def limit_timeout(self, seconds: float) -> None:
            return None

    monkeypatch.setattr("atlas_reviewer.service_post.AppInstallationTokens", Minted)
    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.service_post import publisher_from_env
    from atlas_reviewer.service_run import RunSecrets

    holder = RunSecrets()
    holder.register(tenant_key)
    github = GitHub()
    poster = publisher_from_env(
        {
            "ATLAS_GITHUB_APP_ID": "5648875",
            "ATLAS_GITHUB_APP_PRIVATE_KEY": "pem-secret-value",
            "ATLAS_GITHUB_INSTALLATION_ID": "1",
            "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SPRITES_TOKEN": "org/1/sprites-secret-value",
            "ATLAS_OPENROUTER_API_KEY": "sk-or-v1-secret-value",
        },
        frozenset({REPO}),
        tmp_path,
        transport=github,
        clock=SystemClock(),
        run_secrets=holder,
    )
    report = ReviewReport(
        (f"the tenant endpoint served '{tenant_key}'",),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
    )
    poster.post(EVENT, report)
    body = _posted_body(github)["body"]
    assert tenant_key not in body
    assert "[REDACTED" in body


# ------------------------------------------------------- inline comments

# The diff the fake GitHub serves: one hunk on calc.py whose right side
# holds the context line 1 and the added lines 2-3. Every expected
# position below is read off this text, not off the placement code.
SERVICE_DIFF = """\
diff --git a/calc.py b/calc.py
--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,3 @@
 def total(xs):
-    return sum(xs)
+    cleaned = [round(x, 2) for x in xs]
+    return sum(cleaned)
"""


def inline_finding(
    identifier: str,
    location: str,
    text: str,
    *,
    fix: str = "",
    evidence: str = "",
    carried: bool = False,
    severity: str = "minor",
    lens: str = "tracing-correctness-and-invariants",
) -> str:
    """One finding line in the controller's own rendered shape, the one
    `summarize_draft` hands the poster. A non-carried line always
    carries its `. Fix: ` span -- the renderer writes it even when the
    fix is empty -- and the evidence rides one whitespace-collapsed
    span, `quote_untrusted`'s shape, so the parse reaches it exactly as
    a real draft's would."""
    tags = f"carried, {severity}" if carried else severity
    line = f"**{identifier}** [{tags}] `{location}` ({lens}): `{text}`"
    if not carried:
        line += f". Fix: `{fix}`"
    if evidence:
        line += f". Evidence: `{' '.join(evidence.split())}`"
    return line


PLACED = inline_finding(
    "L1-F1",
    "calc.py:2",
    "the sum rounds before it accumulates",
    fix="sum first, round last",
    evidence="cleaned = [round(x, 2) for x in xs]",
)
UNPLACED = inline_finding(
    "L1-F2", "calc.py:9", "a finding no hunk shows", evidence="no such line here"
)
CARRIED = inline_finding(
    "P1",
    "calc.py:3",
    "carried from the earlier review, re-anchored",
    carried=True,
)


def identity(text: str) -> str:
    return text


def _key(finding: str) -> str:
    """The hidden last line an inline comment on `finding` ends with."""
    return f"\n\n{finding_marker(finding, identity)}"


def _inline_report(*findings: str) -> ReviewReport:
    return ReviewReport(
        (),
        (),
        "note",
        (),
        (),
        (),
        "COMMENT",
        findings=findings,
        coverage_complete=True,
    )


def test_the_payload_gains_the_comments_array(tmp_path):
    """One placed finding posts one inline comment beside the summary
    body, on the side and line the quote sits at; the unplaced one stays
    in the body, and the body names both moves."""
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED, UNPLACED))
    payload = _posted_body(github)
    assert payload["event"] == "COMMENT"
    # The review is pinned to the head the review ran at: the payload's
    # commit_id is the event's own, never whatever the diff read met.
    assert payload["commit_id"] == SHA
    assert payload["comments"] == [
        {
            "path": "calc.py",
            "side": "RIGHT",
            "line": 2,
            "body": "**L1-F1** (minor): the sum rounds before it accumulates "
            "Fix: sum first, round last" + _key("the sum rounds before it accumulates"),
        }
    ]
    body = payload["body"]
    assert "(posted inline on `calc.py:2`)" in body
    assert (
        "(kept in this list: the quote does not sit at or near the cited "
        "lines inside the pull request's diff hunks)" in body
    )
    assert (
        "[1 finding(s) also posted as inline review comments on the lines "
        "they quote]" in body
    )


def test_a_multiline_quote_spans_its_range_in_the_payload(tmp_path):
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    spanning = inline_finding(
        "L1-F1",
        "calc.py:2-3",
        "spans both added lines",
        evidence="cleaned = [round(x, 2) for x in xs]\n    return sum(cleaned)",
    )
    poster.post(EVENT, _inline_report(spanning))
    comments = _posted_body(github)["comments"]
    assert comments == [
        {
            "path": "calc.py",
            "side": "RIGHT",
            "start_line": 2,
            "start_side": "RIGHT",
            "line": 3,
            "body": "**L1-F1** (minor): spans both added lines"
            + _key("spans both added lines"),
        }
    ]


def test_a_carried_delta_finding_anchors_to_the_new_head(tmp_path):
    """A delta review's carried finding quotes no code; its location is
    the one the carry-forward verified against the new head, and the
    diff served here is that head's."""
    github = GitHub(diff=SERVICE_DIFF)
    event = PrEvent(REPO, 7, SHA, "e" * 40)
    poster, _ = _poster(tmp_path, github)
    poster.post(event, _inline_report(CARRIED))
    comments = _posted_body(github)["comments"]
    assert comments[0]["line"] == 3
    assert comments[0]["side"] == "RIGHT"
    assert "(posted inline on `calc.py:3`)" in _posted_body(github)["body"]


def test_a_held_finding_neither_posts_inline_nor_counts(tmp_path):
    """A below-floor preference-tier finding is not in this post in any
    form: no inline comment, and the inline count does not name it."""
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    held = inline_finding(
        "L1-F3",
        "calc.py:2",
        "below the floor",
        evidence="cleaned = [round(x, 2) for x in xs]",
        severity="nit",
        lens="checking-restraint",
    )
    from atlas_reviewer.lens_contract import Severity

    config = PostConfigRead(floor=Severity.MINOR, verbosity="full", notes=())
    poster.post(EVENT, _inline_report(PLACED, UNPLACED, held), lambda: config)
    payload = _posted_body(github)
    comments = payload["comments"]
    assert all("L1-F3" not in c["body"] for c in comments)
    assert len(comments) == 1
    assert (
        "[1 finding(s) also posted as inline review comments on the lines "
        "they quote]" in payload["body"]
    )
    assert "L1-F3" not in payload["body"]


def test_a_rejected_inline_comment_retries_once_as_body_only(tmp_path):
    """GitHub refuses the review over its inline comments; the one retry
    posts the body-only review with every finding, and nothing loops."""
    github = GitHub(diff=SERVICE_DIFF, reject_once_with_comments=True)
    poster, _ = _poster(tmp_path, github)
    assert poster.post(EVENT, _inline_report(PLACED, UNPLACED)) is False
    posts = [
        call for call in github.calls if call[0] == "POST" and "/reviews?" in call[1]
    ]
    assert len(posts) == 2
    first, second = (json.loads(call[2] or b"") for call in posts)
    assert first["comments"]
    assert first["commit_id"] == SHA and second["commit_id"] == SHA
    assert "comments" not in second
    assert "(posted inline on" not in second["body"]
    assert PLACED in second["body"] and UNPLACED in second["body"]
    assert second["event"] == "COMMENT"
    assert poster.post(EVENT, _inline_report(PLACED, UNPLACED)) is True


class _Refusing(GitHub):
    """GitHub, refusing one read or the first review with comments."""

    def __init__(self, step: str, status: int) -> None:
        super().__init__(diff=SERVICE_DIFF)
        self.step, self.status = step, status

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        steps = {
            "diff-read": headers.get("Accept") == "application/vnd.github.diff",
            "prior-comments": url.endswith("/comments?per_page=100"),
            "review-threads": url.endswith("/graphql"),
            "inline-refused": bool(body) and bool(json.loads(body).get("comments")),
        }
        if steps[self.step]:
            return HttpResponse(self.status, {}, b"SECRET-MARKER")
        return super().request(method, url, headers, body, timeout_s, max_bytes)


@pytest.mark.parametrize(
    ("step", "status"),
    [
        ("diff-read", 406),
        ("prior-comments", 500),
        ("review-threads", 502),
        ("inline-refused", 422),
    ],
)
def test_a_post_that_loses_an_inline_feature_says_so_once(
    tmp_path, capsys, step, status
):
    """#1385: the review still posts, so nothing else shows the feature is
    off."""
    poster, github = _poster(tmp_path, _Refusing(step, status))
    assert poster.post(EVENT, _inline_report(PLACED, UNPLACED)) is False
    assert len(github.reviews) == 1
    err = capsys.readouterr().err
    (line,) = [x for x in err.splitlines() if "inline comments degraded" in x]
    assert f": {step} " in line and f" http={status} " in line
    assert f"repo={REPO} pr=7 sha={SHA[:12]}" in line
    assert ("dropped=1" in line) == (step == "inline-refused")
    assert "SECRET-MARKER" not in err


def test_a_read_that_never_answers_is_named_without_its_text(tmp_path, capsys):
    class Down(_Refusing):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if headers.get("Accept") == "application/vnd.github.diff":
                raise OSError("SECRET-MARKER")
            return super().request(method, url, headers, body, timeout_s, max_bytes)

    poster, github = _poster(tmp_path, Down("inline-refused", 422))
    poster.post(EVENT, _inline_report(PLACED))
    assert len(github.reviews) == 1
    err = capsys.readouterr().err
    assert "degraded: diff-read " in err and "http=" not in err
    assert "SECRET-MARKER" not in err


@pytest.mark.parametrize("findings", [(), (PLACED,), (UNPLACED,)])
def test_a_healthy_post_logs_no_degradation(tmp_path, capsys, findings):
    poster, _ = _poster(tmp_path, GitHub(diff=SERVICE_DIFF))
    poster.post(EVENT, _inline_report(*findings))
    assert "degraded" not in capsys.readouterr().err


def test_a_review_rejected_without_comments_is_not_retried(tmp_path):
    github = GitHub(post_status=422, diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    report = _inline_report(UNPLACED)
    with pytest.raises(PostRejected):
        poster.post(EVENT, report)
    assert (
        len(
            [
                call
                for call in github.calls
                if call[0] == "POST" and "/reviews?" in call[1]
            ]
        )
        == 1
    )


def test_a_diff_the_poster_cannot_read_leaves_the_body_only_post(tmp_path):
    github = GitHub(diff=None)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    payload = _posted_body(github)
    assert "comments" not in payload
    assert PLACED in payload["body"]
    assert "posted inline" not in payload["body"]


def test_a_report_with_no_findings_fetches_no_diff(tmp_path):
    github = GitHub()
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, REPORT)
    assert not [
        call
        for call in github.calls
        if "pulls/7" in call[1] and "reviews" not in call[1]
    ]


def test_the_error_post_fetches_no_diff(tmp_path):
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    report = ReviewReport(
        (), (), "note", (), (), (), "COMMENT", review_error="model key out of credit"
    )
    poster.post(EVENT, report)
    payload = _posted_body(github)
    assert "comments" not in payload
    assert "Review skipped -- not a review" in payload["body"]


def test_the_inline_batch_caps_and_names_the_overflow(tmp_path):
    """The over-cap finding stays in the body, named there: the payload
    carries at most `MAX_INLINE_COMMENTS` comments, the body's count is
    the payload's own, and a placement past the cap reads as kept -- the
    finding is not lost and not silently moved."""
    findings = tuple(
        inline_finding(
            f"L1-F{n}",
            "calc.py:2",
            f"the {n}th finding",
            evidence="cleaned = [round(x, 2) for x in xs]",
        )
        for n in range(1, MAX_INLINE_COMMENTS + 3)
    )
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(*findings))
    payload = _posted_body(github)
    comments = payload["comments"]
    assert len(comments) == MAX_INLINE_COMMENTS
    assert "(kept in this list: the review's inline batch is full)" in payload["body"]
    assert (
        f"[{MAX_INLINE_COMMENTS} finding(s) also posted as inline review "
        "comments on the lines they quote]" in payload["body"]
    )
    # The batch is the draft's first placed findings, in order; the
    # overflow is the tail.
    assert "L1-F1" in comments[0]["body"]
    assert f"L1-F{MAX_INLINE_COMMENTS}" in comments[-1]["body"]
    assert f"L1-F{MAX_INLINE_COMMENTS + 1}" not in json.dumps(comments)
    assert f"L1-F{MAX_INLINE_COMMENTS + 1}" in payload["body"]


def test_the_diff_read_is_pinned_to_the_reviewed_commit(tmp_path):
    """The placements' diff and the payload's `commit_id` describe the
    same tree: the read is the comparison of the pull request's own base
    tip against the event's head SHA -- not the pull request's current
    diff, which is whatever head GitHub serves at read time."""
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    gets = [call[1] for call in github.calls if call[0] == "GET"]
    pr_reads = [url for url in gets if url.endswith("/pulls/7")]
    compare_reads = [url for url in gets if "/compare/" in url]
    assert len(pr_reads) == 1
    assert len(compare_reads) == 1
    assert compare_reads[0].endswith(f"/compare/{'c' * 40}...{SHA}")
    assert _posted_body(github)["commit_id"] == SHA


def test_a_pull_read_that_fails_leaves_the_body_only_post(tmp_path):
    """The base tip the comparison pins to comes from one pull-request
    read; a read that fails there costs the inline comments, never the
    post."""
    github = GitHub(diff=SERVICE_DIFF)
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and url.endswith("/pulls/7"):
            return HttpResponse(500, {}, b"")
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    payload = _posted_body(github)
    assert "comments" not in payload
    assert PLACED in payload["body"]


def test_a_slow_diff_read_costs_the_inline_comments_not_the_review(tmp_path):
    """The optional reads run inside their own share of the attempt: a
    diff read whose budget is spent degrades to the body-only post, and
    the review create still runs -- the summary review is never the
    thing a slow diff read costs."""
    github = GitHub(diff=SERVICE_DIFF)
    original = github.request
    clock = {"t": 0.0}

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and url.endswith("/pulls/7"):
            clock["t"] += _OPTIONAL_READS_BUDGET_S + 5
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        now=lambda: clock["t"],
    )
    poster.post(EVENT, _inline_report(PLACED))
    payload = _posted_body(github)
    assert "comments" not in payload
    assert payload["commit_id"] == SHA
    assert payload["event"] == "COMMENT"
    assert PLACED in payload["body"]
    assert "posted inline" not in payload["body"]


def test_the_diff_reads_carry_their_own_token(tmp_path):
    """The comparison's fine-grained permission is Contents read, which
    the posting token does not ask for: the diff reads are minted their
    own read-only token, and the create still carries the posting one."""
    github = GitHub(diff=SERVICE_DIFF)
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        diff_tokens=DiffTokens(),
    )
    poster.post(EVENT, _inline_report(PLACED))
    payload = _posted_body(github)
    assert payload["comments"]
    auths = github.auth_seen
    diff_auths = [
        a for url, a in auths if "/compare/" in url or url.endswith("/pulls/7")
    ]
    create_auths = [a for url, a in auths if "/reviews?" in url and a]
    assert set(diff_auths) == {"Bearer ghs_diff"}
    assert set(create_auths) == {"Bearer ghs_test"}


def test_a_multiline_evidence_that_is_not_the_cited_lines_does_not_anchor(tmp_path):
    """The anchor comes from the quote, not from the cited span: a
    finding whose location sits inside a hunk but whose multiline
    evidence is not those lines stays in the body, named."""
    misplaced = inline_finding(
        "L1-F1",
        "calc.py:2-3",
        "a finding whose quote is elsewhere",
        evidence="line one\nline two",
    )
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(misplaced))
    payload = _posted_body(github)
    assert "comments" not in payload
    assert (
        "(kept in this list: the quote does not sit at or near the cited "
        "lines inside the pull request's diff hunks)" in payload["body"]
    )


# ------------------------------------------- dedupe and stale threads


def rest_comment(**overrides: object) -> dict[str, object]:
    """One review comment as the REST list serves it: the bot's own, on
    calc.py's RIGHT line 2."""
    shape: dict[str, object] = {
        "id": 11,
        "user": {"login": "code-quality-atlas[bot]", "type": "Bot"},
        "path": "calc.py",
        "side": "RIGHT",
        "line": 2,
        "start_line": None,
        "in_reply_to_id": None,
        "body": inline_body(
            ParsedFinding(
                "L1-F0",
                Severity.MINOR,
                "calc.py:2",
                "the sum rounds before it accumulates",
                "sum first, round last",
            ),
            identity,
        ),
    }
    shape.update(overrides)
    return shape


def graphql_page(**thread_overrides: object) -> dict[str, object]:
    """One recorded GraphQL page: the bot's own thread on calc.py's line
    5 -- a line no finding here covers."""
    node: dict[str, object] = {
        "id": "PRRT_1",
        "isOutdated": True,
        "isResolved": False,
        "path": "calc.py",
        "line": 5,
        "startLine": None,
        "comments": {
            "pageInfo": {"hasNextPage": False},
            "nodes": [
                {"author": {"login": "code-quality-atlas[bot]", "__typename": "Bot"}}
            ],
        },
    }
    node.update(thread_overrides)
    return {
        "data": {
            "repository": {
                "pullRequest": {
                    "reviewThreads": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [node],
                    }
                }
            }
        }
    }


def test_the_bots_own_prior_comment_suppresses_the_repeat(tmp_path):
    """An earlier comment by the service's own bot covering the same
    path, side and lines suppresses the new inline comment; the finding
    stays in the body, marked as already raised."""
    github = GitHub(
        diff=SERVICE_DIFF,
        review_comments=[rest_comment()],
    )
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED, UNPLACED))
    payload = _posted_body(github)
    assert "comments" not in payload
    assert (
        "(kept in this list: already raised by an earlier comment on "
        "`calc.py:2`)" in payload["body"]
    )


@pytest.mark.parametrize(
    "text",
    [
        "the sum rounds before it accumulates",
        "`compute` returns None when `a` is empty",
        "a_b < c * d is never true for __init__",
        "compute",
    ],
)
@pytest.mark.parametrize("carried", [False, True])
def test_a_second_review_does_not_repeat_its_own_comment(tmp_path, text, carried):
    """The comment the poster itself writes, served back as the pull
    request's existing comment: the next head's review keeps the finding in
    its body and posts no second thread, whether it found the defect again
    or carried it. Mutant: `inline_body` without its key line, or a reader
    that parses the prose."""

    def finding(identifier: str, **kwargs: object) -> str:
        line = inline_finding(
            identifier,
            "calc.py:2",
            "",
            evidence="cleaned = [round(x, 2) for x in xs]",
            **kwargs,
        )
        return line.replace("): ``", f"): {quote_untrusted(text, scrub=identity)}")

    first = GitHub(diff=SERVICE_DIFF)
    _poster(tmp_path / "one", first)[0].post(
        EVENT, _inline_report(finding("L1-F1", severity="major", fix="do it"))
    )
    (comment,) = _posted_body(first)["comments"]
    second = GitHub(diff=SERVICE_DIFF, review_comments=[rest_comment(**comment)])
    again = finding("P1", severity="major", carried=carried)
    _poster(tmp_path / "two", second)[0].post(EVENT, _inline_report(again))
    payload = _posted_body(second)
    assert "comments" not in payload
    assert (
        "(kept in this list: already raised by an earlier comment on `calc.py:2`)"
        in payload["body"]
    )


def test_a_human_comment_on_the_same_lines_never_suppresses(tmp_path):
    github = GitHub(
        diff=SERVICE_DIFF,
        review_comments=[rest_comment(user={"login": "brandondees", "type": "User"})],
    )
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    comments = _posted_body(github)["comments"]
    assert len(comments) == 1


def test_another_bots_comment_on_the_same_lines_never_suppresses(tmp_path):
    github = GitHub(
        diff=SERVICE_DIFF,
        review_comments=[
            rest_comment(user={"login": "coderabbit[bot]", "type": "Bot"})
        ],
    )
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    assert len(_posted_body(github)["comments"]) == 1


def test_a_suppressed_finding_is_not_in_the_inline_count(tmp_path):
    github = GitHub(diff=SERVICE_DIFF, review_comments=[rest_comment()])
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    assert "posted as inline review comments" not in _posted_body(github)["body"]


def test_stale_threads_are_reported_and_nothing_resolves(tmp_path):
    """The bot's own outdated thread no human replied to and no finding
    covers is reported to the sink and the run's draft; the only GraphQL
    sent is the read, and no resolve mutation is sent anywhere."""
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page())
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        state_dir=tmp_path,
    )
    draft = run_dir(tmp_path, EVENT) / "draft.md"
    draft.parent.mkdir(parents=True)
    draft.write_text("the review\n", encoding="utf-8")
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT, _inline_report(PLACED), None, lambda lines: reported.append(tuple(lines))
    )
    assert len(reported) == 1
    assert "PRRT_1" in reported[0][0]
    text = draft.read_text(encoding="utf-8")
    assert text.count(_STALE_HEADING) == 1
    assert "PRRT_1" in text
    graphql_posts = [call for call in github.calls if "/graphql" in call[1]]
    assert len(graphql_posts) == 1
    assert b"reviewThreads" in (graphql_posts[0][2] or b"")
    assert not any(b"resolveReviewThread" in (call[2] or b"") for call in github.calls)


def test_a_thread_a_current_finding_covers_is_not_reported(tmp_path):
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page(line=2))
    poster, _ = _poster(tmp_path, github)
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT, _inline_report(PLACED), None, lambda lines: reported.append(tuple(lines))
    )
    assert reported == []


def test_a_thread_a_human_replied_to_is_not_reported(tmp_path):
    github = GitHub(
        diff=SERVICE_DIFF,
        graphql=graphql_page(
            comments={
                "pageInfo": {"hasNextPage": False},
                "nodes": [
                    {
                        "author": {
                            "login": "code-quality-atlas[bot]",
                            "__typename": "Bot",
                        }
                    },
                    {"author": {"login": "brandondees", "__typename": "User"}},
                ],
            }
        ),
    )
    poster, _ = _poster(tmp_path, github)
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT, _inline_report(PLACED), None, lambda lines: reported.append(tuple(lines))
    )
    assert reported == []


def test_the_report_appends_once_and_reads_a_retry_cleanly(tmp_path):
    """A draft that already carries the section is not appended to again,
    so a retry that re-reads the draft re-summarizes the same file."""
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page())
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        state_dir=tmp_path,
    )
    draft = run_dir(tmp_path, EVENT) / "draft.md"
    draft.parent.mkdir(parents=True)
    draft.write_text(
        "the review\n\n## Stale threads (report only)\n\n- an earlier report\n",
        encoding="utf-8",
    )
    poster.post(EVENT, _inline_report(PLACED), None, lambda lines: None)
    text = draft.read_text(encoding="utf-8")
    # The pre-existing section was written under an older release's
    # shorter heading; the append-once guard matches the heading's
    # stable prefix, so the newer report does not double it.
    assert text.count("## Stale threads") == 1
    assert "PRRT_1" not in text


def test_a_failing_threads_read_leaves_the_post_standing(tmp_path):
    github = GitHub(diff=SERVICE_DIFF, graphql={"errors": [{"message": "no"}]})
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED), None, lambda lines: None)
    payload = _posted_body(github)
    assert payload["comments"]
    assert "## Stale threads" not in payload["body"]


def test_the_worker_publishes_the_stale_report_to_the_log(tmp_path):
    """The service's own wrapper carries the report's log sink: a post
    that finds stale threads records them on the service log."""
    from atlas_reviewer.service import _post_config_publisher

    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page())
    poster, _ = _poster(tmp_path, github)
    telemetry = Telemetry(SystemClock())
    wrapped = _post_config_publisher(poster.post, lambda repo: None, telemetry)
    wrapped(EVENT, _inline_report(PLACED))
    assert any(record.step == "stale review threads" for record in telemetry.events)


def test_a_failing_comments_read_still_posts_the_findings(tmp_path):
    """A dedupe read that fails costs the dedupe, never the post: the
    inline comments still go out, un-suppressed."""
    github = GitHub(diff=SERVICE_DIFF, comments_status=500)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(PLACED))
    assert _posted_body(github)["comments"]


# ------------------------------------- the CodeRabbit round's conditions


def test_a_clean_review_still_reports_stale_threads(tmp_path):
    """The report is the review's own hygiene, not the inline comments':
    a review with no findings -- the review where yesterday's threads
    have just gone stale -- still reads the threads and reports them."""
    github = GitHub(graphql=graphql_page())
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        state_dir=tmp_path,
    )
    draft = run_dir(tmp_path, EVENT) / "draft.md"
    draft.parent.mkdir(parents=True)
    draft.write_text("the review\n", encoding="utf-8")
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT,
        _inline_report(),
        None,
        lambda lines: reported.append(tuple(lines)),
    )
    assert len(reported) == 1 and "PRRT_1" in reported[0][0]
    assert "## Stale threads" in draft.read_text(encoding="utf-8")


def test_coverage_reaches_findings_that_cannot_go_inline(tmp_path):
    """A finding the summary keeps -- its lines outside the diff hunks --
    still covers its subject: a stale thread on those lines stays off the
    report, because the review is still speaking about them."""
    outside = inline_finding(
        "L1-F1",
        "calc.py:9",
        "a finding the hunks cannot anchor",
        evidence="no such line here",
    )
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page(line=9))
    poster, _ = _poster(tmp_path, github)
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT,
        _inline_report(outside),
        None,
        lambda lines: reported.append(tuple(lines)),
    )
    payload = _posted_body(github)
    assert "comments" not in payload
    assert reported == []


@pytest.mark.parametrize(("kept_at", "stale"), [("calc.py:5", False), ("", True)])
def test_a_kept_citation_covers_its_thread(tmp_path, kept_at, stale):
    """A merged finding's kept citations (D1210) still speak for their
    lines: the bot's earlier thread on calc.py:5, where a merged-away
    member was cited, stays off the stale report while the merged
    finding at calc.py:9 stands. Without the kept citation the same
    thread is reported. Mutant: `_coverage` reading only the finding's
    own location, which calls the thread stale although its defect is
    still listed."""
    line = inline_finding(
        "L1-F1",
        "calc.py:9",
        "a finding the hunks cannot anchor",
        evidence="no such line here",
    )
    if kept_at:
        line += f'. Also cited at: `"{kept_at}"`. Also reported: `"L2-F1: the same"`'
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page())
    poster, _ = _poster(tmp_path, github)
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT,
        _inline_report(line),
        None,
        lambda lines: reported.append(tuple(lines)),
    )
    assert bool(reported) is stale


def test_a_merged_findings_inline_comment_names_its_kept_citations(tmp_path):
    """One thread per defect (issue #822): a merged finding posts one
    inline comment at its own lines, and that comment names the kept
    citations (D1210) a merged-away member cited, so the author sees
    every line the defect touches without a second thread. Mutant: the
    kept citations left off the comment body, which posts the thread
    with no pointer to calc.py:9."""
    merged = PLACED + '. Also cited at: `"calc.py:9"`. Also reported: `"L2-F1: same"`'
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(merged))
    payload = _posted_body(github)
    assert [c["body"] for c in payload["comments"]] == [
        (
            "**L1-F1** (minor): the sum rounds before it accumulates "
            "Fix: sum first, round last Also cited at: `calc.py:9`"
            + _key("the sum rounds before it accumulates")
        )
    ]


def test_a_raising_sink_costs_the_report_not_the_post(tmp_path):
    """The report is best-effort at both destinations: a sink that
    raises after GitHub accepted the review costs the log line, and the
    draft append -- the other destination -- still runs."""
    github = GitHub(graphql=graphql_page())
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        state_dir=tmp_path,
    )
    draft = run_dir(tmp_path, EVENT) / "draft.md"
    draft.parent.mkdir(parents=True)
    draft.write_text("the review\n", encoding="utf-8")

    def raising_sink(lines):
        raise RuntimeError("the log is down")

    assert poster.post(EVENT, _inline_report(PLACED), None, raising_sink) is False
    text = draft.read_text(encoding="utf-8")
    assert text.count("## Stale threads") == 1
    assert "PRRT_1" in text


def test_the_threads_read_spends_the_optional_budget_and_the_post_stands(tmp_path):
    """The report's own read runs inside the optional reads' budget: a
    threads read whose budget is spent degrades to no report, and the
    review -- inline comments included -- still posts."""
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page())
    original = github.request
    clock = {"t": 0.0}

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and url.endswith("/comments?per_page=100"):
            clock["t"] += _OPTIONAL_READS_BUDGET_S + 5
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        now=lambda: clock["t"],
    )
    reported: list[tuple[str, ...]] = []
    assert (
        poster.post(
            EVENT,
            _inline_report(PLACED),
            None,
            lambda lines: reported.append(tuple(lines)),
        )
        is False
    )
    assert reported == []
    assert _posted_body(github)["comments"]


class CountingTokens:
    """A token source that counts its mints, so a test can see which
    reads reached the mint and which were refused before it."""

    def __init__(self) -> None:
        self.count = 0

    def token(self) -> str:
        self.count += 1
        return "ghs_test"


def test_an_optional_read_the_budget_cannot_serve_mints_no_token(tmp_path):
    """The optional reads' budget is checked before the mint: a read the
    spent budget cannot serve raises before a token is minted and before
    any request is sent -- the read costs the read, not a mint the
    request never uses -- and the post stands without it."""
    github = GitHub(diff=SERVICE_DIFF)
    original = github.request
    clock = {"t": 0.0}

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and url.endswith("/pulls/7"):
            clock["t"] += _OPTIONAL_READS_BUDGET_S + 5
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    mints = CountingTokens()
    poster = ReviewPoster(
        github,
        mints,
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        now=lambda: clock["t"],
    )
    assert poster.post(EVENT, _inline_report(PLACED)) is False
    # One mint per read that ran: the review list, the base read, and the
    # create. The comparison and every later optional read were refused
    # before their mint, so no compare or GraphQL request was sent.
    assert mints.count == 3
    sent = [call[1] for call in github.calls]
    assert not any("/compare/" in url for url in sent)
    assert not any(url.endswith("/comments?per_page=100") for url in sent)
    assert not any(url.endswith("/graphql") for url in sent)
    assert "comments" not in _posted_body(github)


def test_the_diff_tokens_secrets_join_the_scrubbers_sources(tmp_path, monkeypatch):
    """The diff reads' own mint is a second token source, and its secrets
    join the scrubber's sources beside the posting token's: a diff-read
    token quoted into a finding is redacted like any other minted value.
    The posting mint's own join is pinned elsewhere; only a test whose
    two mints return different values can tell this join apart from
    dropping the diff source."""
    from atlas_reviewer.service_post import publisher_from_env

    class DistinctMints:
        """One token source per construction, each minting a value of its
        own: the factory builds the posting token first, the diff token
        second, so the slot names the source a minted value belongs to."""

        next_slot = 0

        def __init__(self, *args, **kwargs) -> None:
            DistinctMints.next_slot += 1
            self._slot = DistinctMints.next_slot
            self._values: list[str] = []

        def token(self) -> str:
            value = f"ghs_mint{self._slot}secretvalue"
            self._values.append(value)
            return value

        def secrets(self) -> tuple[str, ...]:
            return tuple(self._values)

        def limit_timeout(self, seconds: float) -> None:
            return None

    DistinctMints.next_slot = 0
    monkeypatch.setattr(
        "atlas_reviewer.service_post.AppInstallationTokens", DistinctMints
    )
    posting, diff_read = "ghs_mint1secretvalue", "ghs_mint2secretvalue"
    report = _inline_report(
        inline_finding(
            "L1-F1",
            "calc.py:2",
            f"leaked {posting} and {diff_read}",
            fix="sum first, round last",
            evidence="cleaned = [round(x, 2) for x in xs]",
        )
    )
    github = GitHub(diff=SERVICE_DIFF)
    poster = publisher_from_env(
        {
            "ATLAS_GITHUB_APP_ID": "5648875",
            "ATLAS_GITHUB_APP_PRIVATE_KEY": "pem-secret-value",
            "ATLAS_GITHUB_INSTALLATION_ID": "1",
            "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        },
        frozenset({REPO}),
        tmp_path,
        transport=github,
        clock=SystemClock(),
    )
    poster.post(EVENT, report)
    # The diff read ran, so the diff mint happened and its value is the
    # one the finding carried; a vacuous pass here would mean the read
    # never minted.
    assert any("/compare/" in call[1] for call in github.calls)
    payload = _posted_body(github)
    assert diff_read not in payload["body"]
    assert posting not in payload["body"]
    for comment in payload["comments"]:
        assert diff_read not in str(comment["body"])


def test_the_comments_read_spends_the_optional_budget_and_the_post_stands(tmp_path):
    """The dedupe's read runs inside the optional reads' budget: a read
    whose budget is spent degrades to no dedupe -- a maybe-missed repeat
    -- and the review posts with its inline comments, never suppressed
    by a read that did not happen."""
    github = GitHub(diff=SERVICE_DIFF, review_comments=[rest_comment()])
    original = github.request
    clock = {"t": 0.0}

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and "/compare/" in url:
            clock["t"] += _OPTIONAL_READS_BUDGET_S + 5
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        now=lambda: clock["t"],
    )
    poster.post(EVENT, _inline_report(PLACED))
    comments = _posted_body(github)["comments"]
    assert len(comments) == 1
    assert "(kept in this list: already raised" not in _posted_body(github)["body"]


def test_the_stale_report_heading_names_its_scope():
    """The heading says what the report is and how far the page walk
    that produced it reached."""
    assert _STALE_HEADING == (
        "## Stale threads (report only, as far as the page walk reached)"
    )


# --------------------------------- the routine review's conditions


def test_a_different_finding_on_the_same_lines_still_posts(tmp_path):
    """The repeat is the finding's own claim on the same lines: a
    different finding -- a regression -- on the span the earlier comment
    holds is a new defect, and it posts instead of reading as already
    raised."""
    github = GitHub(diff=SERVICE_DIFF, review_comments=[rest_comment()])
    poster, _ = _poster(tmp_path, github)
    regression = inline_finding(
        "L1-F9",
        "calc.py:2",
        "the rounding now double-counts the carry",
        fix="mask the carry",
        evidence="cleaned = [round(x, 2) for x in xs]",
    )
    poster.post(EVENT, _inline_report(regression))
    payload = _posted_body(github)
    assert len(payload["comments"]) == 1
    assert "L1-F9" in payload["comments"][0]["body"]
    assert "already raised" not in payload["body"]


def test_a_finding_quoting_the_heading_does_not_silence_the_report(tmp_path):
    """The append-once guard is a heading line, not a substring: a
    finding whose text quotes "## Stale threads" does not own a heading,
    and the report still lands in the draft once."""
    github = GitHub(diff=SERVICE_DIFF, graphql=graphql_page())
    poster = ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        state_dir=tmp_path,
    )
    quoting = inline_finding(
        "L1-F1",
        "calc.py:2",
        "the draft says ## Stale threads at the top, which is misleading",
        evidence="cleaned = [round(x, 2) for x in xs]",
    )
    draft = run_dir(tmp_path, EVENT) / "draft.md"
    draft.parent.mkdir(parents=True)
    # A real draft carries the finding's own line, so the quoted heading
    # rides inside it; the guard must not read that as the section's.
    draft.write_text(
        "the review\n\n## Findings (verified quotes only)\n\n- " + quoting + "\n",
        encoding="utf-8",
    )
    reported: list[tuple[str, ...]] = []
    poster.post(
        EVENT,
        _inline_report(quoting),
        None,
        lambda lines: reported.append(tuple(lines)),
    )
    assert len(reported) == 1
    text = draft.read_text(encoding="utf-8")
    # One heading LINE: the appended section's own. The finding's quoted
    # mention of the heading's words is text, not a heading.
    headings = [
        line
        for line in text.splitlines()
        if line.strip().startswith("## Stale threads")
    ]
    assert len(headings) == 1
    assert headings[0].strip() == _STALE_HEADING


def _suggested(suggestion: str, location: str = "calc.py:2") -> str:
    """PLACED's line with a `. Suggestion: ` span after its fix, in the
    shape the renderer writes (a JSON string literal keeps newlines)."""
    head, evidence = PLACED.split(". Evidence: ")
    head = head.replace("`calc.py:2`", f"`{location}`")
    return f"{head}. Suggestion: `{json.dumps(suggestion)}`. Evidence: {evidence}"


def test_a_checked_suggestion_posts_as_a_suggestion_block(tmp_path):
    """D1328: a replacement that passes the checks rides the inline
    comment as a GitHub suggestion fence. Mutant: the block left off."""
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(
        EVENT, _inline_report(_suggested("cleaned = [round(x, 4) for x in xs]"))
    )
    (comment,) = _posted_body(github)["comments"]
    assert comment["body"].endswith(
        "\n\n```suggestion\n    cleaned = [round(x, 4) for x in xs]\n```"
        + _key("the sum rounds before it accumulates")
    )


def test_a_suggestion_that_fails_a_check_leaves_only_the_prose_fix(tmp_path):
    """A replacement that breaks the Python it replaces, or one cited at a
    range other than the one posted, is not offered as a one-click edit;
    the comment keeps its written fix."""
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(_suggested("cleaned = [round(x, 4 for x in xs]")))
    (comment,) = _posted_body(github)["comments"]
    assert "suggestion" not in comment["body"]
    assert "Fix: sum first, round last" in comment["body"]
    # The summary never shows a replacement that failed a check.
    assert "Suggestion" not in _posted_body(github)["body"]


def test_an_optional_findings_suggestion_posts_as_a_block(tmp_path):
    """Issue #1412: the optional tag is one more tag on the line, not a sign
    that the quote check moved the finding."""
    from atlas_reviewer.coordinator import OPTIONAL_TAG

    optional = _suggested("cleaned = [round(x, 4) for x in xs]").replace(
        "[minor]", f"[minor, defect, route: eng, introduced, {OPTIONAL_TAG}]"
    )
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(optional))
    (comment,) = _posted_body(github)["comments"]
    assert (
        "```suggestion\n    cleaned = [round(x, 4) for x in xs]\n```" in comment["body"]
    )


def test_a_relocated_finding_gets_no_suggestion_block(tmp_path):
    """A finding whose quote moved (a drift tag) was written against other
    lines than it posts on, so its replacement is not offered."""
    relocated = _suggested("cleaned = []").replace(
        "[minor]", "[minor, defect, route: eng, introduced, drifted]"
    )
    github = GitHub(diff=SERVICE_DIFF)
    poster, _ = _poster(tmp_path, github)
    poster.post(EVENT, _inline_report(relocated))
    (comment,) = _posted_body(github)["comments"]
    assert "suggestion" not in comment["body"]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ATLAS_GITHUB_INSTALLATION_ID", "zero"),
        ("ATLAS_GITHUB_INSTALLATION_ID", "0"),
        ("ATLAS_GITHUB_APP_SLUG", "not a slug!"),
    ],
)
def test_the_poster_factory_refuses_a_bad_installation_id_or_slug(
    name, value, tmp_path
):
    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.service_post import publisher_from_env

    env = {
        "ATLAS_GITHUB_APP_ID": "1",
        "ATLAS_GITHUB_APP_PRIVATE_KEY": "k",
        "ATLAS_GITHUB_INSTALLATION_ID": "1",
        "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
        name: value,
    }
    with pytest.raises(ValueError, match=name):
        publisher_from_env(
            env,
            frozenset({REPO}),
            tmp_path,
            transport=GitHub(),
            clock=SystemClock(),
        )
