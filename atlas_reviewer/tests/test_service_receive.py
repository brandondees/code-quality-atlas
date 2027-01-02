# SPDX-License-Identifier: MIT
"""Webhook admission: signature, allowlist, duplicate delivery, and a moved head."""

import contextlib
import dataclasses
import errno
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import replace as dataclass_replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from http.client import BadStatusLine, HTTPConnection, IncompleteRead
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet

from atlas_reviewer.budget import DailySpend, no_installation_cap, spend_file
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ledger import FileLedger, carry_runner_ledger
from atlas_reviewer.ports import KEY_AUTH_REFUSED, KEY_OUT_OF_CREDIT, BoundaryError
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import event_runner_name
from atlas_reviewer.service import (
    _BODY_BUDGET_S,
    _HEADER_BUDGET_S,
    _MAX_BODY_READS,
    _MAX_CLIENT_BODY_READS,
    _MAX_HTTP_HANDLERS,
    NO_ADMISSION_DEPS,
    PostAuthError,
    PostNotCurrent,
    RateLimited,
    ReviewServer,
    ServiceConfig,
    ServiceError,
    Worker,
    _Handler,
    _state_is_writable,
    before_send,
    config_from_env,
    handle_delivery,
    main,
    read_bounded,
    serve,
    status_body,
)
from atlas_reviewer.service_admit import signature_matches
from atlas_reviewer.service_queue import Board, Enqueue, JobState, QueueError
from atlas_reviewer.service_run import APP_KEY_ENV, ReviewReport, ReviewRun, run_dir
from atlas_reviewer.telemetry import JsonlSink, Telemetry

from .helpers import UNREADABLE_BODIES

SECRET = "webhook-secret-value"
SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40
REPO = "brandondees/code-quality-atlas"
OTHER = "other/repo"
REPORT = ReviewReport(
    ("tracing",),
    ("concurrency: over budget",),
    "note",
    (),
    (),
    (),
    "COMMENT",
    coverage_complete=True,
)


def _body(
    action="opened",
    *,
    draft=False,
    include_draft=True,
    repo=REPO,
    base_repo=None,
    number=7,
    sha=SHA_A,
    updated_at="2026-11-12T20:00:00Z",
):
    pull = {
        "number": number,
        "updated_at": updated_at,
        "head": {"sha": sha},
        "base": {"repo": {"full_name": repo if base_repo is None else base_repo}},
    }
    if include_draft:
        pull["draft"] = draft
    return json.dumps(
        {
            "action": action,
            "repository": {"full_name": repo},
            "pull_request": pull,
        }
    ).encode()


def _sign(body: bytes, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _config(tmp_path: Path) -> ServiceConfig:
    return ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
    )


def _deliver(
    config,
    board,
    body,
    *,
    signature=None,
    event="pull_request",
    method="POST",
    path="/webhook",
    worker=None,
    classifier=None,
    telemetry=None,
    admission_reader=None,
    spend=None,
    installations=None,
):
    headers = {"X-GitHub-Event": event}
    if signature is None:
        headers["X-Hub-Signature-256"] = _sign(body)
    elif signature:
        headers["X-Hub-Signature-256"] = signature
    return handle_delivery(
        method,
        path,
        headers,
        body,
        config,
        board,
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS,
            worker=worker,
            classifier=classifier,
            telemetry=telemetry,
            admission_reader=admission_reader,
            spend=spend,
            installations=installations,
        ),
    )


def _worker(
    board,
    runner,
    publisher=None,
    root=None,
    telemetry=None,
    spend=None,
    funding=None,
    tenant_active=None,
):
    return Worker(
        board,
        runner,
        telemetry or Telemetry(SystemClock()),
        publisher,
        state_root=root,
        spend=spend,
        funding=funding,
        tenant_active=tenant_active,
    )


def test_a_bad_signature_is_refused(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _body()
    flipped = bytes([body[0] ^ 0x01]) + body[1:]
    refused = _deliver(config, board, body, signature=_sign(flipped))
    missing = _deliver(config, board, body, signature="")
    assert refused.status == 401
    assert missing.status == 401
    assert board.states() == ()
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert not signature_matches(body, "sha1=" + digest, SECRET)
    assert not signature_matches(body, "sha1=" + "ab" * 32, SECRET)
    assert not signature_matches(body, "sha256=abcd", SECRET)
    tiny = ServiceConfig(
        secret=SECRET, allowlist=frozenset({REPO}), state_dir=tmp_path, max_body_bytes=4
    )
    assert (
        handle_delivery(
            "POST", "/webhook", {}, b"12345", tiny, board, deps=NO_ADMISSION_DEPS
        ).status
        == 413
    )
    assert (
        handle_delivery(
            "GET", "/nope", {}, b"", config, board, deps=NO_ADMISSION_DEPS
        ).status
        == 404
    )


def test_the_signature_compare_is_constant_time_behind_a_length_gate(monkeypatch):
    """`signature_matches` called directly. A 64-character digest goes
    through `hmac.compare_digest` once, with the presented and computed
    digests; a 63- or 65-character one is refused before any compare. A
    plain `==` in place of the compare makes no call, and a deleted
    length gate makes one for the short and long headers."""
    from atlas_reviewer import service_admit

    calls: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def recording(a, b):
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(service_admit.hmac, "compare_digest", recording)
    body = _body()
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert signature_matches(body, "sha256=" + digest, SECRET) is True
    assert calls == [(digest, digest)]
    wrong = "0" * 64
    assert signature_matches(body, "sha256=" + wrong, SECRET) is False
    assert calls == [(digest, digest), (wrong, digest)]
    calls.clear()
    assert signature_matches(body, "sha256=" + digest[:-1], SECRET) is False
    assert signature_matches(body, "sha256=" + digest + "0", SECRET) is False
    assert calls == []


def test_a_non_ascii_signature_of_the_right_length_is_refused(tmp_path):
    """`hmac.compare_digest` raises TypeError on a non-ASCII `str`, and
    nothing between it and the socket catches that. 64 non-ASCII
    characters pass the length gate, so without the ASCII check
    `signature_matches` raises instead of returning False, and the
    delivery raises instead of answering 401."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _body()
    header = "sha256=" + "\u00e9" * 64
    assert signature_matches(body, header, SECRET) is False
    refused = _deliver(config, board, body, signature=header)
    assert refused.status == 401
    assert board.states() == ()


def test_a_non_allowlisted_repo_is_ignored(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(config, board, _body(repo=OTHER))
    assert result.status == 202
    assert result.body == b"ignored\n"
    assert board.states() == ()


def test_a_missing_draft_and_a_different_base_repo_are_ignored(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    missing = _deliver(config, board, _body(include_draft=False))
    forked = _deliver(config, board, _body(base_repo=OTHER))
    assert missing.body == b"ignored\n"
    assert forked.body == b"ignored\n"
    assert board.states() == ()


def test_a_draft_and_an_unwanted_action_are_ignored(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    assert _deliver(config, board, _body(draft=True)).body == b"ignored\n"
    assert _deliver(config, board, _body(action="closed")).body == b"ignored\n"
    assert _deliver(config, board, _body(), event="ping").body == b"pong\n"
    assert _deliver(config, board, b"[]").body == b"ignored\n"
    assert board.states() == ()


def test_a_duplicate_delivery_is_a_no_op(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _body()
    calls = []

    def runner(event, cancel):
        calls.append(event.head_sha)
        return ReviewRun(True, REPORT)

    assert _deliver(config, board, body).body == b"queued\n"
    assert _deliver(config, board, body).body == b"duplicate\n"
    worker = _worker(board, runner)
    assert worker.run_one() is True
    assert worker.run_one() is False
    assert calls == [SHA_A]
    reloaded = Board(tmp_path / "queue.json")
    assert reloaded.enqueue(PrEvent(REPO, 7, SHA_A)) is Enqueue.DUPLICATE


def test_a_moved_head_supersedes_the_old_review(tmp_path):
    board = Board(tmp_path / "queue.json")
    started = threading.Event()
    posted: list[str] = []

    cancelled: list[bool] = []

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            cancel.wait(2)
            cancelled.append(cancel.is_set())
            return ReviewRun(True, REPORT)
        return ReviewRun(True, REPORT)

    def publish(event, report):
        posted.append(event.head_sha)
        return False

    worker = _worker(board, runner, publish, tmp_path)
    worker.start()
    try:
        earlier = datetime(2026, 11, 12, 19, 0, tzinfo=UTC)
        later = datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier) is Enqueue.QUEUED
        assert started.wait(2)
        assert board.enqueue(PrEvent(REPO, 7, SHA_B), at=later) is Enqueue.QUEUED
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and posted != [SHA_B]:
            time.sleep(0.01)
    finally:
        worker.stop()
    assert cancelled == [True]
    assert posted == [SHA_B]
    assert (SHA_A, JobState.SUPERSEDED) in board.states()
    assert (SHA_B, JobState.DONE) in board.states()
    assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier) is Enqueue.STALE


def test_an_older_redelivery_does_not_cancel_the_newer_head(tmp_path):
    board = Board(tmp_path / "queue.json")
    started = threading.Event()
    older_arrived = threading.Event()
    posted: list[str] = []
    earlier = datetime(2026, 11, 12, 19, 0, tzinfo=UTC)
    later = datetime(2026, 11, 12, 20, 0, tzinfo=UTC)

    still_running: list[bool] = []

    def runner(event, cancel):
        if event.head_sha == SHA_B:
            started.set()
            older_arrived.wait(2)
            still_running.append(not cancel.is_set())
            return ReviewRun(True, REPORT)
        return ReviewRun(True, REPORT)

    def publish(event, report):
        posted.append(event.head_sha)
        return False

    worker = _worker(board, runner, publish, tmp_path)
    worker.start()
    try:
        assert board.enqueue(PrEvent(REPO, 7, SHA_B), at=later) is Enqueue.QUEUED
        assert started.wait(2)
        assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier) is Enqueue.STALE
        older_arrived.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and posted != [SHA_B]:
            time.sleep(0.01)
    finally:
        worker.stop()
    assert still_running == [True]
    assert posted == [SHA_B]
    assert (SHA_B, JobState.DONE) in board.states()
    assert SHA_A not in [sha for sha, _state in board.states()]
    reloaded = Board(tmp_path / "queue.json")
    assert reloaded.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier) is Enqueue.STALE
    config = _config(tmp_path)
    hooked = Board(tmp_path / "hook.json")
    assert (
        _deliver(
            config, hooked, _body(sha=SHA_B, updated_at="2026-11-12T20:00:00Z")
        ).body
        == b"queued\n"
    )
    assert (
        _deliver(
            config, hooked, _body(sha=SHA_A, updated_at="2026-11-12T19:00:00Z")
        ).body
        == b"stale\n"
    )
    assert hooked.states() == ((SHA_B, JobState.QUEUED),)


# ------------------------------------------ a head gone back to (#1469)

A, B, C = (PrEvent(REPO, 7, sha) for sha in (SHA_A, SHA_B, SHA_C))


def _at(minute: int) -> datetime:
    return datetime(2026, 12, 1, 12, minute, tzinfo=UTC)


def test_a_push_back_to_a_superseded_head_reviews_it(tmp_path):
    """Push A, push B, force-push back to A: A was never reviewed and is
    the commit that will be merged, so it is queued and B is not run."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    board.enqueue(B, at=_at(1))
    superseded: list[Any] = []
    assert board.enqueue(A, at=_at(2), superseded=superseded) is Enqueue.QUEUED
    assert [job.event for job in superseded] == [B]
    assert board.states() == (
        (SHA_B, JobState.SUPERSEDED),
        (SHA_A, JobState.QUEUED),
    )
    # And back again, after a restart: B is as unreviewed as A was.
    board = Board(tmp_path / "queue.json")
    assert board.enqueue(A, at=_at(2)) is Enqueue.DUPLICATE
    assert board.enqueue(B, at=_at(3)) is Enqueue.QUEUED
    job = board.claim()
    assert job is not None and job.event == B
    assert board.claim() is None


@pytest.mark.parametrize("at", [None, _at(0), _at(1)])
def test_a_replay_of_a_superseded_head_stays_stale(tmp_path, at):
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    board.enqueue(B, at=_at(1))
    assert board.enqueue(A, at=at) is Enqueue.STALE
    assert board.keep_head(A, at=at) is Enqueue.STALE
    assert board.head_change_candidate(A, at=at) is None
    # A comment older than the head the queue accepted read an older head.
    assert board.enqueue(A, at=_at(0), request_id=9) is Enqueue.STALE
    assert board.states()[1] == (SHA_B, JobState.QUEUED)


@pytest.mark.parametrize("cancelled", [True, False])
def test_a_push_back_to_a_reviewed_head_does_not_review_it_twice(tmp_path, cancelled):
    """The running review of the dropped head goes through the ordinary
    keep-or-cancel decision, and the head returned to has its review."""
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    telemetry = Telemetry(SystemClock())

    def deliver(sha: str, minute: int) -> bytes:
        return _deliver(
            config,
            board,
            _body(sha=sha, updated_at=_at(minute).isoformat()),
            classifier=_code_push if cancelled else _docs_push,
            telemetry=telemetry,
        ).body

    assert deliver(SHA_A, 0) == b"queued\n"
    first = board.claim()
    assert first is not None
    board.settle(first, JobState.DONE)
    assert deliver(SHA_B, 1) == b"queued\n"
    second = board.claim()
    assert second is not None
    assert deliver(SHA_A, 2) == b"duplicate\n"
    assert second.cancel.is_set() is cancelled
    (decision,) = [e for e in telemetry.events if e.step == "head change"]
    assert decision.fields["from"] == SHA_B[:12]
    board.settle(second, JobState.DONE)
    assert board.claim() is None
    # A comment can now review it again, as it can any current head.
    assert board.enqueue(A, at=_at(3), request_id=9) is Enqueue.QUEUED
    again = board.claim()
    assert again is not None and again.event == dataclass_replace(A, rerun=9)


def test_a_comment_on_a_reviewed_head_gone_back_to_reviews_it_again(tmp_path):
    """The comment is the first delivery to name the head: no push event
    moved the queue back to it."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    first = board.claim()
    assert first is not None
    board.settle(first, JobState.DONE)
    board.enqueue(B, at=_at(1))
    running = board.claim()
    assert running is not None
    assert board.head_change_candidate(A, at=_at(2), request_id=9) is None
    assert board.enqueue(A, at=_at(2), request_id=9) is Enqueue.QUEUED
    assert running.cancel.is_set()
    again = board.claim()
    assert again is not None and again.event == dataclass_replace(A, rerun=9)
    assert board.enqueue(A, at=_at(2), request_id=9) is Enqueue.DUPLICATE


def test_a_push_back_to_the_running_head_drops_the_follow_up(tmp_path):
    """A is running and B waits as its follow-up. Back at A, A's review is
    the one the pull request needs, and B is not reviewed after it."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    running = board.claim()
    assert running is not None
    assert board.keep_head(B, at=_at(1)) is Enqueue.KEPT
    assert board.head_change_candidate(A, at=_at(2)) is None
    assert board.enqueue(A, at=_at(2)) is Enqueue.DUPLICATE
    assert board.pending_heads() == ()
    assert board.still_current(running)
    assert board.settle(running, JobState.DONE) == (JobState.DONE, None)
    assert board.recover_pending() == ()


def test_a_push_back_to_a_follow_up_a_newer_push_replaced_queues_it(tmp_path):
    """B waited behind A, then C cancelled A. Going back to B before A has
    settled queues B: the entry that held it back went with C's push."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    running = board.claim()
    assert running is not None
    board.keep_head(B, at=_at(1))
    assert board.enqueue(C, at=_at(2)) is Enqueue.QUEUED
    assert board.pending_heads() == ()
    assert board.enqueue(B, at=_at(3)) is Enqueue.QUEUED
    board.settle(running, JobState.SUPERSEDED)
    job = board.claim()
    assert job is not None and job.event == B
    assert board.claim() is None


@pytest.mark.parametrize("b_runs", [False, True])
def test_a_head_whose_cancelled_run_is_ending_waits_for_it(tmp_path, b_runs):
    """The cancelled run of A still has A's run directory, so the new
    review of A starts only once that run has settled."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    ending = board.claim()
    assert ending is not None
    board.enqueue(B, at=_at(1))
    second = board.claim() if b_runs else None
    # Asked twice, the way a redelivery would.
    assert board.enqueue(A, at=_at(2)) is Enqueue.KEPT
    assert board.enqueue(A, at=_at(2)) is Enqueue.DUPLICATE
    if second is not None:
        assert second.cancel.is_set()
        board.settle(second, JobState.DONE)
    assert board.claim() is None
    assert board.recover_pending() == ()
    assert board.pending_heads() == ((REPO, 7, SHA_A),)
    board.settle(ending, JobState.DONE)
    assert board.recover_pending() == (A,)
    job = board.claim()
    assert job is not None and job.event == A
    assert [sha for sha, _state in board.states()].count(SHA_A) == 1


def test_a_kept_review_settling_first_leaves_the_waiting_head_waiting(tmp_path):
    """Two workers: A's cancelled run is still ending when the review of B,
    kept through the push back to A, settles."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    ending = board.claim()
    board.enqueue(B, at=_at(1))
    kept = board.claim()
    assert ending is not None and kept is not None
    assert board.head_change_candidate(A, at=_at(2)) is kept
    assert board.keep_head(A, at=_at(2)) is Enqueue.KEPT
    assert board.settle(kept, JobState.DONE) == (JobState.DONE, None)
    assert board.pending_heads() == ((REPO, 7, SHA_A),)
    board.settle(ending, JobState.SUPERSEDED)
    assert board.recover_pending() == (A,)


def test_a_kept_review_queues_the_head_gone_back_to_as_its_follow_up(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    board.enqueue(B, at=_at(1))
    kept = board.claim()
    assert kept is not None and kept.event == B
    assert board.keep_head(A, at=_at(2)) is Enqueue.KEPT
    assert not kept.cancel.is_set()
    _state, follow_up = board.settle(kept, JobState.DONE)
    assert follow_up == dataclass_replace(A, delta_from=SHA_B)


def test_a_cancelled_runs_directory_goes_before_its_settle_is_stored(
    tmp_path, monkeypatch
):
    """From the settle on, another worker may start the same head."""
    board = Board(tmp_path / "queue.json")
    found: list[bool] = []
    settle = board.settle

    def recorded(job, state, **kwargs):
        found.append(run_dir(tmp_path, job.event).is_dir())
        return settle(job, state, **kwargs)

    def runner(event, cancel):
        run_dir(tmp_path, event).mkdir(parents=True)
        board.enqueue(B, at=_at(1))
        return ReviewRun(True, REPORT)

    monkeypatch.setattr(board, "settle", recorded)
    board.enqueue(A, at=_at(0))
    assert _worker(board, runner, root=tmp_path).run_one() is True
    assert found == [False]


@pytest.mark.parametrize("finished", [False, True])
def test_a_newer_head_during_a_failed_save_still_clears_the_directory_first(
    tmp_path, monkeypatch, finished
):
    """The settle's first save fails and a newer head lands before the
    retry. The directory goes before the retry is stored."""
    monkeypatch.setattr("atlas_reviewer.service.SAVE_BACKOFF_S", 0.001)
    board = Board(tmp_path / "queue.json")
    found: list[bool] = []
    settle = board.settle

    def flaky(job, state, **kwargs):
        found.append(run_dir(tmp_path, job.event).is_dir())
        if len(found) == 1:
            board.enqueue(B, at=_at(1))
            raise OSError("queue store is down")
        return settle(job, state, **kwargs)

    def runner(event, cancel):
        run_dir(tmp_path, event).mkdir(parents=True)
        # A failed run settles through `_settle`; a good one with no
        # publisher settles in `_publish`.
        return ReviewRun(True, REPORT) if finished else ReviewRun(False, None, "x")

    monkeypatch.setattr(board, "settle", flaky)
    board.enqueue(A, at=_at(0))
    assert _worker(board, runner, root=tmp_path).run_one() is True
    assert found == [True, False]


def _refused_newer_head(board: Board, monkeypatch) -> threading.Thread:
    """A newer head is marking the running review when this returns, and
    its save fails a moment later, so the review is not replaced."""
    marked = threading.Event()
    save = board._save

    def failing():
        monkeypatch.setattr(board, "_save", save)
        marked.set()
        time.sleep(0.2)
        raise OSError("queue store is down")

    def deliver():
        with contextlib.suppress(OSError):
            board.enqueue(B, at=_at(1))

    monkeypatch.setattr(board, "_save", failing)
    thread = threading.Thread(target=deliver)
    thread.start()
    assert marked.wait(5)
    return thread


def test_a_newer_head_whose_save_fails_does_not_end_the_finished_review(
    tmp_path, monkeypatch
):
    board = Board(tmp_path / "queue.json")
    threads: list[threading.Thread] = []

    def runner(event, cancel):
        run_dir(tmp_path, event).mkdir(parents=True)
        threads.append(_refused_newer_head(board, monkeypatch))
        return ReviewRun(True, REPORT)

    board.enqueue(A, at=_at(0))
    assert _worker(board, runner, root=tmp_path).run_one() is True
    threads[0].join()
    assert [job.state for job in board._jobs] == [JobState.DONE]
    assert run_dir(tmp_path, A).is_dir()


def test_a_newer_head_whose_save_fails_does_not_drop_a_post_to_retry(
    tmp_path, monkeypatch
):
    board = Board(tmp_path / "queue.json")
    board.enqueue(A, at=_at(0))
    job = board.claim()
    assert job is not None
    assert board.begin_post(job)
    run_dir(tmp_path, A).mkdir(parents=True)
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    thread = _refused_newer_head(board, monkeypatch)
    worker._defer_post(job, "the post failed")
    thread.join()
    assert job.state is JobState.POST_PENDING
    assert job.attempts == 1
    assert run_dir(tmp_path, A).is_dir()


def test_a_log_that_cannot_be_written_is_not_a_failed_save(tmp_path, monkeypatch):
    """The directory of a replaced review is removed inside the retried
    step: an error there must not keep the settle from being stored."""
    board = Board(tmp_path / "queue.json")

    def runner(event, cancel):
        run_dir(tmp_path, event).mkdir(parents=True)
        board.enqueue(B, at=_at(1))
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    record = worker._telemetry.record

    def full(kind, step, *args, **kwargs):
        if step == "run dir not removed":
            raise OSError("no space left")
        return record(kind, step, *args, **kwargs)

    def stuck(path):
        raise OSError("no space left")

    monkeypatch.setattr(worker._telemetry, "record", full)
    monkeypatch.setattr("atlas_reviewer.service.shutil.rmtree", stuck)
    # One round only: a failed save would wait here for ever.
    monkeypatch.setattr(
        worker._stop, "wait", lambda _s: pytest.fail("the settle was retried")
    )
    board.enqueue(A, at=_at(0))
    assert worker.run_one() is True
    assert board._jobs[0].state is JobState.SUPERSEDED


def test_two_workers_run_a_head_gone_back_to_in_a_clean_directory(tmp_path):
    """The cancelled run's directory is gone before the head's new review
    starts, and nothing removes the new one's directory under it."""
    board = Board(tmp_path / "queue.json")
    started = threading.Event()
    finish = threading.Event()
    seen: list[tuple[str, list[str]]] = []
    kept: list[bool] = []

    def runner(event, cancel):
        run = run_dir(tmp_path, event)
        seen.append((event.head_sha, sorted(p.name for p in run.glob("*"))))
        run.mkdir(parents=True, exist_ok=True)
        (run / f"run-{len(seen)}").touch()
        if len(seen) == 1:
            started.set()
            finish.wait(5)
        else:
            time.sleep(0.05)
            kept.append(run.is_dir())
        return ReviewRun(True, REPORT)

    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        None,
        state_root=tmp_path,
        concurrency=2,
    )
    worker.start()
    try:
        board.enqueue(A, at=_at(0))
        assert started.wait(5)
        board.enqueue(B, at=_at(1))
        assert board.enqueue(A, at=_at(2)) is Enqueue.KEPT
        finish.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and (
            (SHA_A, JobState.DONE) not in board.states()
        ):
            time.sleep(0.01)
    finally:
        finish.set()
        worker.stop()
    assert [files for sha, files in seen if sha == SHA_A] == [[], []]
    assert kept and all(kept)


def test_a_failed_save_does_not_go_back(tmp_path, monkeypatch):
    """Each way back rolls back to the accepted head: a reviewed head, one
    that is queued again, and one whose cancelled run is ending."""

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    for reviewed, ending in ((True, False), (False, False), (False, True)):
        path = tmp_path / f"queue-{reviewed}-{ending}.json"
        board = Board(path)
        board.enqueue(A, at=_at(0))
        if reviewed or ending:
            first = board.claim()
            assert first is not None
            if reviewed:
                board.settle(first, JobState.DONE)
        board.enqueue(B, at=_at(1))
        with monkeypatch.context() as patch:
            patch.setattr(board._store, "write", boom)
            with pytest.raises(OSError, match="disk"):
                board.enqueue(A, at=_at(2))
        assert board.pending_heads() == ()
        assert board._heads[(REPO, 7)] == (SHA_B, _at(1))
        board._save_retry_at = 0.0
        # The retried delivery is accepted, and until then B is the head.
        assert (SHA_B, JobState.QUEUED) in board.states()
        assert board.enqueue(A, at=_at(2)) is not Enqueue.STALE


def test_a_full_queue_refuses_the_head_gone_back_to(tmp_path):
    board = Board(tmp_path / "queue.json", max_remembered=1)
    board.enqueue(A, at=_at(0))
    board.enqueue(B, at=_at(1))
    job = board.claim()
    assert job is not None
    board.settle(job, JobState.DONE)
    assert board.enqueue(PrEvent(REPO, 8, SHA_C), at=_at(1)) is Enqueue.QUEUED
    assert board.enqueue(A, at=_at(2)) is Enqueue.FULL
    other = board.claim()
    assert other is not None
    board.settle(other, JobState.DONE)
    # Its superseded record has been trimmed by now. It was never reviewed,
    # so the delivery is still a new head and not a duplicate.
    assert board.enqueue(A, at=_at(2)) is Enqueue.QUEUED


def test_a_failed_review_is_recorded_and_not_published(tmp_path):
    board = Board(tmp_path / "queue.json")
    published: list[str] = []
    telemetry = Telemetry(SystemClock())

    def runner(event, cancel):
        raise RuntimeError("runner blew up")

    worker = _worker(
        board,
        runner,
        lambda event, report: published.append(event.head_sha) or False,
        tmp_path,
        telemetry=telemetry,
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    assert published == []
    assert board.states() == ((SHA_A, JobState.FAILED),)
    failed = [event for event in telemetry.events if event.step == "review failed"]
    assert failed and failed[0].status == "error"
    assert "RuntimeError" in failed[0].error


@pytest.mark.file_queue
def test_a_running_job_is_queued_again_after_a_restart(tmp_path):
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert board.claim() is not None
    assert board.states() == ((SHA_A, JobState.RUNNING),)
    restarted = Board(path)
    assert restarted.states() == ((SHA_A, JobState.QUEUED),)
    path.write_text("{", encoding="utf-8")
    with pytest.raises(QueueError):
        Board(path)


def test_health_and_the_socket_refuse_a_bad_signature(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    log_lines: list[str] = []
    server = ReviewServer(config, board, log_lines.append)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    body = _body()
    try:
        health = HTTPConnection(host, port, timeout=2)
        health.request("GET", "/health")
        assert health.getresponse().status == 200
        health.close()
        bad = HTTPConnection(host, port, timeout=2)
        bad.request(
            "POST",
            "/webhook",
            body=body,
            headers={
                "Content-Length": str(len(body)),
                "X-Hub-Signature-256": _sign(body, "not-the-real-secret"),
                "X-GitHub-Event": "pull_request",
            },
        )
        assert bad.getresponse().status == 401
        bad.close()
        good = HTTPConnection(host, port, timeout=2)
        good.request(
            "POST",
            "/webhook",
            body=body,
            headers={
                "Content-Length": str(len(body)),
                "X-Hub-Signature-256": _sign(body),
                "X-GitHub-Event": "pull_request",
            },
        )
        accepted = good.getresponse()
        assert accepted.status == 202
        assert accepted.read() == b"queued\n"
        good.close()
        sock = socket.create_connection((host, port), timeout=2)
        sock.sendall(
            b"POST /webhook HTTP/1.1\r\nHost: localhost\r\n"
            b"X-Hub-Signature-256: sha256=" + b"0" * 64 + b"\r\n"
            b"Connection: close\r\n\r\n"
        )
        assert b"411" in sock.recv(200)
        sock.close()
        huge = socket.create_connection((host, port), timeout=2)
        huge.sendall(
            b"POST /webhook HTTP/1.1\r\nHost: localhost\r\n"
            b"X-Hub-Signature-256: sha256=" + b"0" * 64 + b"\r\n"
            b"Content-Length: 99999999\r\nConnection: close\r\n\r\n"
        )
        assert b"413" in huge.recv(200)
        huge.close()
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
    assert board.states() == ((SHA_A, JobState.QUEUED),)
    # The handler logs after it sends the response, in the same request
    # thread, with no signal back to this thread -- recv() returning only
    # proves the response landed, not that the log call after it has run
    # yet. Poll with a bound instead of asserting immediately.
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not (
        any("411" in line for line in log_lines)
        and any("413" in line for line in log_lines)
    ):
        time.sleep(0.01)
    # The 411 (missing/invalid Content-Length) and 413 (body too large)
    # early returns must write to the result log like every other path
    # in the handler (401, 202, 429, 503, 408) does.
    assert any("411" in line for line in log_lines)
    assert any("413" in line for line in log_lines)


def test_a_post_is_not_retried_immediately_or_without_a_budget(tmp_path):
    board = Board(tmp_path / "queue.json")
    calls: list[float] = []
    clock = {"t": 1_000.0}

    def publish(event, report):
        calls.append(clock["t"])
        raise RuntimeError("github down")

    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        publish,
        tmp_path,
    )
    worker._now = lambda: clock["t"]
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    worker._retry_post()
    assert len(calls) == 1
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)
    from atlas_reviewer.service_run import run_dir

    draft = run_dir(tmp_path, PrEvent(REPO, 7, SHA_A))
    draft.mkdir(parents=True)
    (draft / "draft.md").write_text("no sections\n", encoding="utf-8")
    for _ in range(6):
        clock["t"] += 10_000
        worker._retry_post()
    assert board.states() == ((SHA_A, JobState.FAILED),)
    assert len(calls) == 5


def test_stop_cancels_the_review_child(tmp_path):
    board = Board(tmp_path / "queue.json")
    started = threading.Event()

    cancelled: list[bool] = []

    def runner(event, cancel):
        started.set()
        cancel.wait(2)
        cancelled.append(cancel.is_set())
        return ReviewRun(False, error="superseded")

    worker = _worker(board, runner)
    worker.start()
    try:
        board.enqueue(PrEvent(REPO, 7, SHA_A))
        assert started.wait(2)
    finally:
        worker.stop()
    assert cancelled == [True]
    assert board.states() == ((SHA_A, JobState.QUEUED),)


def test_a_stopped_review_is_queued_again_after_reload(tmp_path):
    board = Board(tmp_path / "queue.json")
    started = threading.Event()

    def runner(event, cancel):
        started.set()
        cancel.wait(2)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    moment = datetime(2026, 11, 12, 20, tzinfo=UTC)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment)
    worker.start()
    try:
        assert started.wait(2)
    finally:
        worker.stop()
    reloaded = Board(tmp_path / "queue.json")
    assert reloaded.states() == ((SHA_A, JobState.QUEUED),)
    later = datetime(2026, 11, 12, 21, tzinfo=UTC)
    assert reloaded.enqueue(PrEvent(REPO, 7, SHA_A), at=later) is Enqueue.DUPLICATE


def test_a_trimmed_commit_and_a_pre_attempts_queue_stay_duplicates(tmp_path):
    board = Board(tmp_path / "queue.json", max_remembered=1)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    claimed = board.claim()
    assert claimed is not None
    board.finish(claimed, JobState.DONE)
    assert board.enqueue(PrEvent(REPO, 8, SHA_B)) is Enqueue.QUEUED
    assert board.enqueue(PrEvent(REPO, 7, SHA_A)) is Enqueue.DUPLICATE
    legacy = tmp_path / "legacy.json"
    legacy.write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "repo": REPO,
                        "pr": 7,
                        "sha": SHA_A,
                        "state": "failed",
                        "superseded": False,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    loaded = Board(legacy)
    # A failed head is not a duplicate: the delivery was already
    # acknowledged, so this is the retry.
    assert loaded.enqueue(PrEvent(REPO, 7, SHA_A)) is Enqueue.QUEUED


def test_seen_keeps_current_heads_and_drops_the_oldest_other_keys(tmp_path):
    board = Board(tmp_path / "queue.json", max_remembered=1, max_seen=2)
    base = datetime(2026, 11, 12, 18, tzinfo=UTC)
    shas = [f"{number}" * 40 for number in range(1, 5)]
    for index, sha in enumerate(shas):
        moment = base.replace(hour=18 + index)
        assert board.enqueue(PrEvent(REPO, 7, sha), at=moment) is Enqueue.QUEUED
        job = board.claim()
        assert job is not None
        board.finish(job, JobState.DONE)
    later = datetime(2026, 11, 12, 23, tzinfo=UTC)
    # The current head and the newest trimmed keys stay duplicates. The
    # oldest trimmed key can be admitted again, which is the cap.
    assert board.enqueue(PrEvent(REPO, 7, shas[3]), at=later) is Enqueue.DUPLICATE
    assert board.enqueue(PrEvent(REPO, 7, shas[2]), at=later) is Enqueue.DUPLICATE
    assert board.enqueue(PrEvent(REPO, 7, shas[1]), at=later) is Enqueue.DUPLICATE
    assert board.enqueue(PrEvent(REPO, 7, shas[0]), at=later) is Enqueue.QUEUED


def test_a_finished_review_removes_its_run_directory_and_is_logged(tmp_path):
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("kept until the job ends\n", encoding="utf-8")
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(False, error="no"),
            Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    assert not directory.exists()
    assert "review failed" in (tmp_path / "service.jsonl").read_text(encoding="utf-8")


def test_a_finished_review_carries_its_leftover_runners_to_the_service_ledger(
    tmp_path,
):
    """A runner the review could not verify gone stays in its run's
    ledger. Removing the run directory used to delete that record with
    it, leaving a billed Sprite no sweep could find: 64 such Sprites from
    Nov 18 to Dec 2 were found only by listing the organization."""
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    (directory / "state").mkdir(parents=True)
    (directory / "state" / "runners.ledger").write_text(
        "cqa-rev-pr7-left-a sprites2\ncqa-rev-pr7-left-b\ncqa-rev-pr7-left-b\n",
        encoding="utf-8",
    )
    (tmp_path / "runners.ledger").write_text("cqa-rev-pr6-older\n", encoding="utf-8")
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(False, error="no"),
            Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    assert not directory.exists()
    ledger = FileLedger(tmp_path / "runners.ledger")
    assert ledger.backends() == {
        "cqa-rev-pr6-older": None,
        "cqa-rev-pr7-left-a": "sprites2",
        "cqa-rev-pr7-left-b": None,
    }
    lines = (tmp_path / "service.jsonl").read_text(encoding="utf-8").splitlines()
    left = [json.loads(line) for line in lines if '"runners left"' in line]
    assert len(left) == 1
    assert left[0]["runners"] == "cqa-rev-pr7-left-a cqa-rev-pr7-left-b"


def test_a_record_the_service_ledger_already_holds_is_not_appended_again(
    tmp_path,
):
    source = tmp_path / "run" / "runners.ledger"
    source.parent.mkdir()
    source.write_text("cqa-rev-pr7-a sprites2\ncqa-rev-pr7-b\n", encoding="utf-8")
    target = tmp_path / "runners.ledger"
    target.write_text("cqa-rev-pr7-a sprites2\n", encoding="utf-8")
    assert carry_runner_ledger(source, target) == ("cqa-rev-pr7-b",)
    assert carry_runner_ledger(source, target) == ()
    assert target.read_text(encoding="utf-8") == (
        "cqa-rev-pr7-a sprites2\ncqa-rev-pr7-b\n"
    )


def test_a_run_whose_ledger_is_not_utf8_keeps_its_directory(tmp_path):
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    (directory / "state").mkdir(parents=True)
    (directory / "state" / "runners.ledger").write_bytes(b"cqa-rev-pr7-\xff\n")
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(False, error="no"),
            Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    assert (directory / "state" / "runners.ledger").is_file()
    assert "runner ledger not carried" in (tmp_path / "service.jsonl").read_text(
        encoding="utf-8"
    )


def test_a_finished_review_with_a_clean_ledger_carries_nothing(tmp_path):
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    (directory / "state").mkdir(parents=True)
    (directory / "state" / "runners.ledger").write_text("", encoding="utf-8")
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(False, error="no"),
            Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    assert not directory.exists()
    assert not (tmp_path / "runners.ledger").exists()
    assert "runners left" not in (tmp_path / "service.jsonl").read_text(
        encoding="utf-8"
    )


def test_a_run_whose_ledger_cannot_be_carried_keeps_its_directory(tmp_path):
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    (directory / "state").mkdir(parents=True)
    (directory / "state" / "runners.ledger").write_text(
        "cqa-rev-pr7-left\n", encoding="utf-8"
    )
    # A directory where the service ledger belongs: the append fails.
    (tmp_path / "runners.ledger").mkdir()
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(False, error="no"),
            Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    assert (directory / "state" / "runners.ledger").read_text(
        encoding="utf-8"
    ) == "cqa-rev-pr7-left\n"
    assert "runner ledger not carried" in (tmp_path / "service.jsonl").read_text(
        encoding="utf-8"
    )


def test_a_post_that_finds_the_head_moved_is_not_retried(tmp_path):
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    calls = []

    def publish(reviewed, report):
        calls.append(reviewed.head_sha)
        for job in board._jobs:
            if job.event.head_sha == reviewed.head_sha:
                job.superseded = True
        raise PostNotCurrent("moved")

    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    board.enqueue(event)
    assert worker.run_one() is True
    worker._retry_post()
    assert calls == [SHA_A]
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)
    assert not directory.exists()


def test_a_stop_during_the_post_keeps_the_draft(tmp_path):
    """A stubbed stop is not a moved head.

    The draft stays, and the job goes back to pending. The real listing
    path is ``test_a_stop_during_the_listing_does_not_post``. A moved
    head still removes the directory in
    ``test_a_post_that_finds_the_head_moved_is_not_retried``.
    """
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    (directory / "stderr.txt").write_text("plainchildsecretvalue\n", encoding="utf-8")

    def publish(_event, _report):
        for job in board._jobs:
            if job.event.head_sha == SHA_A:
                job.cancel.set()
        raise PostNotCurrent("stopped")

    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    board.enqueue(event)
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)
    assert (directory / "draft.md").is_file()
    assert (directory / "stderr.txt").is_file()


def test_the_send_rechecks_the_head_before_it_leaves(tmp_path):
    board = Board(tmp_path / "queue.json")
    earlier = datetime(2026, 11, 12, 20, tzinfo=UTC)
    later = datetime(2026, 11, 12, 21, tzinfo=UTC)
    verdict = []

    def publish(event, report):
        board.enqueue(PrEvent(REPO, 7, SHA_B), at=later)
        check = before_send.get()
        assert check is not None
        verdict.append(check())
        if not verdict[-1]:
            raise PostNotCurrent("moved")

    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier)
    assert worker.run_one() is True
    assert verdict == [False]
    assert board.states()[0] == (SHA_A, JobState.SUPERSEDED)


def test_an_auth_refusal_fails_the_post_without_a_retry(tmp_path):
    board = Board(tmp_path / "queue.json")
    calls = []

    def publish(event, report):
        calls.append(1)
        raise PostAuthError("HTTP 401")

    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    worker._retry_post()
    assert calls == [1]
    assert board.states() == ((SHA_A, JobState.FAILED),)


def test_a_rate_limit_waits_at_least_as_long_as_github_asked(tmp_path):
    board = Board(tmp_path / "queue.json")
    clock = {"t": 1_000.0}
    calls = []

    def publish(event, report):
        calls.append(clock["t"])
        raise RateLimited("slow down", 50)

    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    worker._now = lambda: clock["t"]
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    clock["t"] += 49
    worker._retry_post()
    assert calls == [1_000.0]
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)


def test_a_failed_head_can_be_queued_again(tmp_path):
    board = Board(tmp_path / "queue.json", max_remembered=1)
    moment = datetime(2026, 11, 12, 20, tzinfo=UTC)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment)
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.FAILED)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment) is Enqueue.QUEUED
    # Trim the failure out of the file, then deliver the same SHA again.
    other = board.claim()
    assert other is not None
    board.finish(other, JobState.FAILED)
    assert board.enqueue(PrEvent(REPO, 8, SHA_B), at=moment) is Enqueue.QUEUED
    trimmed = board.claim()
    assert trimmed is not None
    board.finish(trimmed, JobState.DONE)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment) is Enqueue.QUEUED


def test_the_current_head_stays_a_duplicate_after_the_seen_cap(tmp_path):
    board = Board(tmp_path / "queue.json", max_remembered=1, max_seen=1)
    base = datetime(2026, 11, 12, 18, tzinfo=UTC)
    later = datetime(2026, 11, 12, 23, tzinfo=UTC)
    first = "1" * 40
    second = "2" * 40
    third = "3" * 40
    assert board.enqueue(PrEvent(REPO, 7, first), at=base) is Enqueue.QUEUED
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.DONE)
    assert (
        board.enqueue(PrEvent(REPO, 8, second), at=base.replace(hour=19))
        is Enqueue.QUEUED
    )
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.DONE)
    assert (
        board.enqueue(PrEvent(REPO, 9, third), at=base.replace(hour=20))
        is Enqueue.QUEUED
    )
    assert board.enqueue(PrEvent(REPO, 7, first), at=later) is Enqueue.DUPLICATE


def test_active_jobs_stop_at_the_cap(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json", max_remembered=1)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A)) is Enqueue.QUEUED
    assert board.enqueue(PrEvent(REPO, 8, SHA_B)) is Enqueue.FULL
    # The same pull request number in another repository holds no slot
    # here. An ``enqueue`` whose slot check compared the number alone
    # would take this head as a replacement and queue it.
    assert board.enqueue(PrEvent(OTHER, 7, SHA_B)) is Enqueue.FULL
    refused = _deliver(config, board, _body(number=9, sha="9" * 40))
    assert refused.status == 503
    assert refused.body == b"full\n"


def test_a_save_error_does_not_kill_the_worker(tmp_path):
    board = Board(tmp_path / "queue.json")
    ran: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(False, error="no")

    worker = _worker(board, runner, root=tmp_path)
    original = board.finish

    def finish(job, state):
        if job.event.head_sha == SHA_A:
            raise OSError("disk")
        return original(job, state)

    board.finish = finish
    worker.start()
    try:
        board.enqueue(PrEvent(REPO, 7, SHA_A))
        board.enqueue(PrEvent(REPO, 8, SHA_B))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and SHA_B not in ran:
            time.sleep(0.01)
        assert SHA_B in ran
        assert worker.healthy()
    finally:
        worker.stop()


def test_a_dead_worker_fails_health(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    server = ReviewServer(config, board, lambda line: None)
    worker = _worker(board, lambda event, cancel: ReviewRun(False, error="no"))
    thread = threading.Thread(target=lambda: None)
    thread.start()
    thread.join()
    worker._threads.append(thread)
    server.deps = dataclasses.replace(NO_ADMISSION_DEPS, worker=worker)
    server.timeout = 0.2
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    host, port = server.server_address
    try:
        health = HTTPConnection(host, port, timeout=2)
        health.request("GET", "/health")
        assert health.getresponse().status == 503
        health.close()
    finally:
        server.shutdown()
        listener.join(timeout=2)
        server.server_close()


def test_the_service_log_rotates_and_names_the_head(tmp_path):
    from atlas_reviewer.telemetry import JsonlSink

    with JsonlSink(tmp_path / "service.jsonl", max_bytes=1) as sink:
        telemetry = Telemetry(SystemClock(), sink=sink, scrub=lambda text: text)
        telemetry.record(
            "service",
            "review failed",
            {"pr": 7, "sha12": "a" * 12, "attempts": 2, "retry_s": 5},
            status="error",
            error="HTTP 500",
        )
        telemetry.record("service", "review posted", {"pr": 7, "sha12": "b" * 12})
    assert (tmp_path / "service.jsonl.1").is_file()
    assert [event.step for event in telemetry.events] == [
        "review failed",
        "review posted",
    ]
    bounded = Telemetry(SystemClock(), max_kept=2)
    for number in range(4):
        bounded.record("service", f"step-{number}", {})
    assert [event.step for event in bounded.events] == ["step-2", "step-3"]


def test_the_service_log_cap_holds_days_of_events_not_one_megabyte():
    """The cap sits on a 1 GB-class volume beside the run directories;
    Fly's own log retention is about a minute, so the operator log is
    where an incident's evidence has to live. A one-megabyte cap rotated
    it away mid-incident."""
    from atlas_reviewer import service

    assert service._SERVICE_LOG_BYTES >= 32 * 1024 * 1024


def _sprites_failure_line(
    seq: int,
    *,
    step: str = "resolve python",
    http_status: int | None = 500,
    request_id: str = "",
    attempt: int | None = None,
    duration_s: float = 5.1,
) -> str:
    """One child event line as `Event.as_json` writes it, with the
    evidence fields the Sprites adapter's errors carry. The event's own
    `status` is ok/error and the field `http_status` is the HTTP one."""
    event: dict[str, Any] = {
        "seq": seq,
        "phase": "exec",
        "step": step,
        "status": "error",
        "start_s": 1.0,
        "duration_s": duration_s,
        "endpoint": "POST https://api.sprites.dev/v1/sprites/x/exec",
    }
    if http_status is not None:
        event["http_status"] = http_status
    if request_id:
        event["request_id"] = request_id
    if attempt is not None:
        event["attempt"] = attempt
    return json.dumps(event)


def test_the_failure_relay_reads_the_launch_anchored_runs_failures(tmp_path):
    """The events file is append-only across a head's runs; the byte
    offset it stood at when the child launched delimits this run's span,
    so an earlier attempt's failures -- before the offset -- are not
    relayed a second time, and the fields are trimmed to what names the
    failure."""
    from atlas_reviewer.service_run import sprites_failures

    earlier = _sprites_failure_line(1, request_id="old")
    retried = json.dumps(
        {
            "seq": 9,
            "phase": "exec",
            "step": "retried",
            "status": "error",
            "attempt": 2,
            "wait_s": 1.0,
            "endpoint": "POST https://api.sprites.dev/v1/sprites/x/exec",
            "http_status": 500,
            "request_id": "01ABC",
            "error": "Sprites HTTP 500 for POST",
        }
    )
    path = tmp_path / "events.jsonl"
    content = (
        earlier
        + "\n"
        + '{"seq": 1, "phase": "run", "step": "start"}\n'
        + _sprites_failure_line(2)
        + "\n"
        + _sprites_failure_line(3, http_status=None, request_id="01ABC")
        + "\n"
        + _sprites_failure_line(4, request_id="01DEF")
        + "\n"
        + retried
        + "\n"
    )
    path.write_text(content, encoding="utf-8")
    # The anchor is the offset the file stood at when this run launched:
    # after the earlier attempt's own failure, before this run's first.
    anchor = content.index('{"seq": 1, "phase": "run"')
    failures = sprites_failures(
        path.with_name(path.name + ".1"), path, start_offsets=(0, anchor)
    )
    assert [f.get("request_id", "") for f in failures] == [
        "",
        "01ABC",
        "01DEF",
        "01ABC",
    ]
    assert failures[0] == {
        "sprites_step": "resolve python",
        "endpoint": "POST https://api.sprites.dev/v1/sprites/x/exec",
        "http_status": 500,
        "latency_s": 5.1,
        "error": "",
    }
    assert failures[-1]["attempt"] == 2
    assert failures[-1]["error"] == "Sprites HTTP 500 for POST"
    # A transport failure carries no HTTP status and none is invented.
    assert "http_status" not in failures[1]


def test_the_failure_relay_carries_the_endpoint_a_transport_failure_hides(tmp_path):
    """A transport failure's error text never names the endpoint -- the
    reset connection or the cut SSL read raised before any response, and
    the boundary error's text is about the transport. The relayed record
    carries the `endpoint` field the adapter's marker put on the event,
    so the service log names what was being called regardless."""
    from atlas_reviewer.service_run import sprites_failures

    path = tmp_path / "events.jsonl"
    transport = json.dumps(
        {
            "seq": 1,
            "phase": "exec",
            "step": "resolve python",
            "status": "error",
            "start_s": 1.0,
            "duration_s": 90.2,
            "endpoint": "POST https://api.sprites.dev/v1/sprites/x/exec",
            "error": "the connection was reset while the request ran",
        }
    )
    path.write_text(transport + "\n", encoding="utf-8")
    (failures,) = sprites_failures(path, start_offsets=(0,))
    assert "http_status" not in failures
    assert failures["endpoint"] == "POST https://api.sprites.dev/v1/sprites/x/exec"
    assert failures["error"] == "the connection was reset while the request ran"


def test_the_failure_relay_bounds_its_memory_while_scanning(tmp_path):
    """The kept failures are bounded while the file is scanned, not
    accumulated and trimmed at the end: a span with tens of thousands of
    failures costs the cap's memory, not every failure it saw."""
    import tracemalloc

    from atlas_reviewer.service_run import _SPRITES_FAILURES_KEPT, sprites_failures

    path = tmp_path / "events.jsonl"
    count = 30_000
    line = _sprites_failure_line(0) + "\n"
    with path.open("w", encoding="utf-8") as handle:
        for n in range(count):
            handle.write(line)
    tracemalloc.start()
    try:
        failures = sprites_failures(path, start_offsets=(0,))
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(failures) == _SPRITES_FAILURES_KEPT
    # Twenty kept dicts cost kilobytes; the accumulate-then-trim shape
    # this replaces holds all `count` of them, megabytes.
    assert peak < 1_000_000, peak


def test_the_failure_relay_needs_no_seq_anchor_and_no_tail_window(tmp_path):
    """The old read cut each file to its newest window and anchored on the
    last `seq: 1` line -- a failure-heavy run could push its own span out
    of the window (evidence silently lost) or leave an earlier run's
    anchor in it (a double relay). The launch offset removes both: a
    failure at the very start of a long span and one at its end are both
    relayed, and nothing before the offset is."""
    from atlas_reviewer.service_run import sprites_failures

    path = tmp_path / "events.jsonl"
    first = _sprites_failure_line(1, request_id="early")
    filler = "\n".join(
        json.dumps({"seq": n, "phase": "tool", "step": f"tool {n}", "status": "ok"})
        for n in range(2, 20000)
    )
    last = _sprites_failure_line(20001, request_id="late")
    path.write_text(first + "\n" + filler + "\n" + last + "\n", encoding="utf-8")
    failures = sprites_failures(path, start_offsets=(len(first) + 1,))
    assert [f["request_id"] for f in failures] == ["late"]


def test_the_failure_relay_relays_only_sprites_shaped_errors(tmp_path):
    """A failure event is one whose `endpoint` field is filled -- the
    marker the Sprites adapter leaves on every error it raises. A model
    call's or a GitHub read's error event in the same span is not a
    Sprites failure and is not relayed."""
    from atlas_reviewer.service_run import sprites_failures

    path = tmp_path / "events.jsonl"
    model_error = json.dumps(
        {
            "seq": 1,
            "phase": "model",
            "step": "lens turn",
            "status": "error",
            "error": "model refused",
        }
    )
    github_error = json.dumps(
        {"seq": 2, "phase": "fetch", "step": "checks", "status": "error"}
    )
    sprites_error = _sprites_failure_line(3, request_id="01ABC")
    path.write_text(
        model_error + "\n" + github_error + "\n" + sprites_error + "\n",
        encoding="utf-8",
    )
    failures = sprites_failures(path, start_offsets=(0,))
    assert [f["request_id"] for f in failures] == ["01ABC"]


def test_the_failure_relay_is_capped_at_the_newest_events(tmp_path):
    """The relay carries at most the newest events of one run into the
    service log, so a pathology cannot balloon it."""
    from atlas_reviewer.service_run import _SPRITES_FAILURES_KEPT, sprites_failures

    path = tmp_path / "events.jsonl"
    lines = [
        _sprites_failure_line(n, request_id=f"id{n:03d}")
        for n in range(1, _SPRITES_FAILURES_KEPT + 5)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    failures = sprites_failures(path, start_offsets=(0,))
    assert len(failures) == _SPRITES_FAILURES_KEPT
    assert [f["request_id"] for f in failures] == [
        f"id{n:03d}" for n in range(5, _SPRITES_FAILURES_KEPT + 5)
    ]


def test_the_failure_relay_reads_nothing_from_a_file_it_cannot_parse(tmp_path):
    from atlas_reviewer.service_run import sprites_failures

    (tmp_path / "events.jsonl").write_text("not json\n\xfe\n", encoding="utf-8")
    assert sprites_failures(tmp_path / "events.jsonl") == ()
    assert sprites_failures(tmp_path / "absent.jsonl") == ()


def test_the_worker_relays_the_childs_sprites_failures_to_the_service_log(tmp_path):
    """A review whose Sprites calls failed -- whether or not the review
    itself posted -- leaves every failed call on the service JSONL and
    stderr, where the operator looks first."""
    from atlas_reviewer.service_run import ReviewRun

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("kept until the job ends\n", encoding="utf-8")
    failure = {
        "sprites_step": "resolve python",
        "http_status": 500,
        "request_id": "01ABC",
        "latency_s": 5.1,
        "error": "Sprites HTTP 500 for POST https://api.sprites.dev/v1/sprites/x/exec",
    }
    lines: list[str] = []

    from atlas_reviewer.service import _LoggingSink

    with JsonlSink(tmp_path / "service.jsonl") as sink:
        telemetry = Telemetry(
            SystemClock(),
            sink=_LoggingSink(sink, lines.append),
            scrub=lambda text: text,
        )
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(
                False, error="no", sprites_failures=(failure,)
            ),
            telemetry,
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    logged = (tmp_path / "service.jsonl").read_text(encoding="utf-8")
    assert '"step": "sprites failure"' in logged
    assert '"request_id": "01ABC"' in logged
    assert '"http_status": 500' in logged
    assert '"sprites_step": "resolve python"' in logged
    assert any("sprites failure" in line and "01ABC" in line for line in lines), lines


def test_a_failed_service_log_write_costs_no_review(tmp_path):
    """Issue #1414: a finished, billed review was thrown away because its
    `review cost` line could not be written, and the operator log lost the
    line with the file."""
    from atlas_reviewer.service import _LoggingSink

    class FullDisk:
        def emit(self, event):
            if event.step == "review cost":
                raise OSError(errno.ENOSPC, "No space left on device")

    board = Board(tmp_path / "queue.json")
    lines: list[str] = []
    posted: list[str] = []
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(
            SystemClock(), sink=_LoggingSink(FullDisk(), lines.append), scrub=str
        ),
        lambda event, report: posted.append(event.head_sha) or True,
        state_root=tmp_path,
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    assert posted == [SHA_A]
    assert board.states() == ((SHA_A, JobState.DONE),)
    cost = [line for line in lines if "review cost" in line]
    assert len(cost) == 2
    assert "status=ok" in cost[0]
    assert "No space left on device" in cost[1]


def test_the_worker_relays_the_childs_stderr_when_no_lens_ran(tmp_path):
    """A review that finished clean with no lens run leaves the end of
    the child's stderr on the service log: the draft names no cause."""
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.service_run import ReviewRun

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("kept until the job ends\n", encoding="utf-8")
    lines: list[str] = []
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        telemetry = Telemetry(
            SystemClock(),
            sink=_LoggingSink(sink, lines.append),
            scrub=lambda text: text,
        )
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(
                False, error="no", stderr_tail="Traceback: the lens pool never started"
            ),
            telemetry,
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    logged = (tmp_path / "service.jsonl").read_text(encoding="utf-8")
    assert '"step": "review stderr"' in logged
    assert "the lens pool never started" in logged


def test_the_worker_relays_the_childs_events_with_child_fields_on_the_log_line(
    tmp_path,
):
    """A finished review that ran no lens relays the child's last events,
    each with its own fields prefixed `child_` -- in the JSONL and on the
    operator log line, where a platform log reader sees them."""
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.service_run import ReviewRun

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("kept until the job ends\n", encoding="utf-8")
    lines: list[str] = []
    with JsonlSink(tmp_path / "service.jsonl") as sink:
        telemetry = Telemetry(
            SystemClock(),
            sink=_LoggingSink(sink, lines.append),
            scrub=lambda text: text,
        )
        worker = Worker(
            board,
            lambda event, cancel: ReviewRun(
                False,
                error="no",
                events_trail=({"step": "lens pool", "reason": "no tool bridge"},),
            ),
            telemetry,
            state_root=tmp_path,
        )
        board.enqueue(event)
        assert worker.run_one() is True
    logged = (tmp_path / "service.jsonl").read_text(encoding="utf-8")
    assert '"step": "review event"' in logged
    assert '"child_step": "lens pool"' in logged
    line = next(entry for entry in lines if " review event " in entry)
    assert 'child_step="lens pool"' in line
    assert 'child_reason="no tool bridge"' in line


def test_a_failing_relay_record_does_not_cost_the_review_its_settling(tmp_path):
    """The relay is evidence, not a gate. `Telemetry.record` propagates
    sink errors, so a service-log write that fails while a relayed
    Sprites failure is being recorded must not skip the settle, cost or
    outcome handling of the review that already finished: the log itself
    failed; the decision stands."""
    from atlas_reviewer.service_run import ReviewRun

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    failure = {
        "sprites_step": "resolve python",
        "http_status": 500,
        "request_id": "01ABC",
        "latency_s": 5.1,
        "error": "Sprites HTTP 500 for POST https://api.sprites.dev/v1/sprites/x/exec",
    }
    emitted: list[str] = []

    class _FailingOnRelay:
        def emit(self, event):
            if event.step == "sprites failure":
                raise RuntimeError("the log disk is full")
            emitted.append(event.step)

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(False, error="no", sprites_failures=(failure,)),
        Telemetry(SystemClock(), sink=_FailingOnRelay(), scrub=lambda text: text),
        state_root=tmp_path,
    )
    board.enqueue(event)
    assert worker.run_one() is True
    # The relay's record was lost to the failing sink, and everything
    # the review's outcome owes still happened after it.
    assert "sprites failure" not in emitted
    assert "review failed" in emitted


def test_the_module_refuses_a_port_other_than_8080(tmp_path):
    with pytest.raises(ServiceError, match="8080"):
        config_from_env(
            {
                "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
                "ATLAS_SERVICE_PROVIDER": "offline",
                "ATLAS_SERVICE_PORT": "8081",
                "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
            }
        )
    config = config_from_env(
        {
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        }
    )
    assert config.host == "127.0.0.1"
    assert config.port == 8080


def test_a_publisher_that_ignores_the_recheck_is_not_called_once_superseded(tmp_path):
    board = Board(tmp_path / "queue.json")
    called: list[str] = []

    def publish(event, report):
        called.append(event.head_sha)
        return False

    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    job.superseded = True
    worker._send(job, REPORT)
    assert called == []
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)


def test_a_review_logs_the_prefix_of_its_runners_names(tmp_path):
    """A runner's name goes on past what the event gives, so the log does not
    call this the runner: `sweep --runner` with it finds nothing (#1460)."""
    board = Board(tmp_path / "queue.json")
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    event = PrEvent(REPO, 7, SHA_A)
    board.enqueue(event)
    job = board.claim()
    assert job is not None
    worker._execute(job)
    named = [item for item in worker._telemetry.events if item.step == "runner named"]
    assert [item.fields["runner_prefix"] for item in named] == [
        event_runner_name(event)
    ]
    assert "runner" not in named[0].fields


def test_a_supersede_during_finish_is_what_the_log_says(tmp_path):
    board = Board(tmp_path / "queue.json")
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    real = board.still_current

    def still(current):
        ok = real(current)
        current.superseded = True
        return ok

    board.still_current = still
    worker._execute(job)
    finished = [event.step for event in worker._telemetry.events]
    assert "review finished" not in finished
    assert "review superseded" in finished
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)


def test_a_log_error_after_a_settled_review_does_not_fail_the_job(tmp_path):
    """The silent-failures case: the review settled DONE, then the log
    write raised. The head must stay DONE, not become a retry."""

    class RaisingSink:
        def emit(self, event):
            if event.step == "review finished":
                raise OSError("log full")

    board = Board(tmp_path / "queue.json")
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock(), sink=RaisingSink(), scrub=lambda text: text),
        state_root=tmp_path,
    )
    moment = datetime(2026, 11, 12, 20, tzinfo=UTC)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment)
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment) is Enqueue.DUPLICATE


def test_a_newer_head_replaces_the_slot_when_the_queue_is_full(tmp_path):
    board = Board(tmp_path / "queue.json", max_remembered=1)
    earlier = datetime(2026, 11, 12, 19, tzinfo=UTC)
    later = datetime(2026, 11, 12, 20, tzinfo=UTC)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier) is Enqueue.QUEUED
    old = board._jobs[0]
    assert board.enqueue(PrEvent(REPO, 7, SHA_B), at=later) is Enqueue.QUEUED
    assert old.cancel.is_set()
    assert old.state is JobState.SUPERSEDED
    assert dict(board.states())[SHA_B] is JobState.QUEUED
    running = Board(tmp_path / "running.json", max_remembered=1)
    assert running.enqueue(PrEvent(REPO, 7, SHA_A), at=earlier) is Enqueue.QUEUED
    claimed = running.claim()
    assert claimed is not None
    assert running.enqueue(PrEvent(REPO, 7, SHA_B), at=later) is Enqueue.QUEUED
    assert claimed.cancel.is_set()
    assert claimed.superseded is True


def test_stop_does_not_start_a_queued_review(tmp_path):
    board = Board(tmp_path / "queue.json")
    entered = threading.Event()
    release = threading.Event()
    started: list[bool] = []
    real = board.claim

    def claim():
        entered.set()
        assert release.wait(2)
        return real()

    board.claim = claim

    def runner(event, cancel):
        started.append(cancel.is_set())
        return ReviewRun(False, error="ran")

    worker = _worker(board, runner, root=tmp_path)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker.start()
    assert entered.wait(2)

    def release_after_stop_begins():
        assert worker._stop.wait(2)
        release.set()

    threading.Thread(target=release_after_stop_begins).start()
    worker.stop(timeout=2)
    assert started == []
    assert board.states() == ((SHA_A, JobState.QUEUED),)
    assert board._jobs[0].cancel.is_set() is False


def test_a_failed_claim_save_leaves_the_job_queued(tmp_path):
    board = Board(tmp_path / "queue.json")
    real = board._save
    calls = {"n": 0}

    def save():
        calls["n"] += 1
        if calls["n"] > 1:
            raise OSError("disk")
        return real()

    board._save = save
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    with pytest.raises(OSError, match="disk"):
        board.claim()
    assert board.states() == ((SHA_A, JobState.QUEUED),)
    board._save = real
    claimed = board.claim()
    assert claimed is not None
    assert claimed.state is JobState.RUNNING


def test_a_supersede_during_a_deferred_post_is_not_logged_as_a_retry(tmp_path):
    board = Board(tmp_path / "queue.json")
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    directory = run_dir(tmp_path, job.event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("unpublished\n", encoding="utf-8")
    real = board.settle

    def settle(current, state, **kw):
        current.superseded = True
        return real(current, state, **kw)

    board.settle = settle
    worker._defer_post(job, "github down")
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)
    # The settle asked for POST_PENDING, which keeps the draft, and the
    # Board stored SUPERSEDED. A cleanup keyed on the requested state
    # would leave the directory behind.
    assert not directory.exists()
    steps = [event.step for event in worker._telemetry.events]
    assert "review post failed" not in steps
    assert "review superseded" in steps


def test_finish_stores_superseded_when_the_flag_is_already_set(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    job.superseded = True
    assert board.finish(job, JobState.DONE) is JobState.SUPERSEDED
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)


def test_the_post_backoff_includes_jitter(tmp_path):
    board = Board(tmp_path / "queue.json")
    clock = {"t": 1_000.0}
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        lambda event, report: (_ for _ in ()).throw(RuntimeError("down")),
        tmp_path,
    )
    worker._now = lambda: clock["t"]
    worker._random = lambda: 1.0
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    job = board._jobs[0]
    assert job.retry_at == 1_000.0 + 5.0 * 1.2


def test_a_log_error_after_a_defer_leaves_the_post_pending(tmp_path):
    """A sink error after the post is deferred must not mark the job
    FAILED, or the same commit is reviewed again."""
    from atlas_reviewer.service_run import run_dir

    class RaisingSink:
        def emit(self, event):
            if event.step == "review post failed":
                raise OSError("log full")

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    draft = run_dir(tmp_path, event)
    draft.mkdir(parents=True)
    (draft / "draft.md").write_text("kept while the post waits\n", encoding="utf-8")
    moment = datetime(2026, 11, 12, 20, tzinfo=UTC)

    def publish(event, report):
        raise RuntimeError("github down")

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock(), sink=RaisingSink(), scrub=lambda text: text),
        publish,
        state_root=tmp_path,
    )
    board.enqueue(event, at=moment)
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)
    assert (draft / "draft.md").is_file()
    assert board.enqueue(event, at=moment) is Enqueue.DUPLICATE


def test_a_log_error_after_failure_or_supersede_leaves_that_state(tmp_path):
    def drive(root, step, runner):
        class RaisingSink:
            def emit(self, event):
                if event.step == step:
                    raise OSError("log full")

        board = Board(root / "queue.json")
        finishes: list[JobState] = []
        real = board.settle

        def settle(job, state, **kw):
            committed, _follow_up = real(job, state)
            finishes.append(committed)
            return committed, _follow_up

        board.settle = settle
        worker = Worker(
            board,
            runner,
            Telemetry(SystemClock(), sink=RaisingSink(), scrub=lambda text: text),
            state_root=root,
        )
        board.enqueue(PrEvent(REPO, 7, SHA_A))
        assert worker.run_one() is True
        return board, finishes

    failed, failed_calls = drive(
        tmp_path / "failed",
        "review failed",
        lambda event, cancel: ReviewRun(False, error="no"),
    )
    assert failed.states() == ((SHA_A, JobState.FAILED),)
    assert failed_calls == [JobState.FAILED]

    board_box: dict[str, Board] = {}

    def mark_runner(event, cancel):
        for job in board_box["board"]._jobs:
            job.superseded = True
            job.cancel.set()
        return ReviewRun(True, REPORT)

    class RaisingSink:
        def emit(self, event):
            if event.step == "review superseded":
                raise OSError("log full")

    board = Board(tmp_path / "superseded" / "queue.json")
    board_box["board"] = board
    finishes: list[JobState] = []
    real = board.settle

    def settle(job, state, **kw):
        committed, _follow_up = real(job, state)
        finishes.append(committed)
        return committed, _follow_up

    board.settle = settle
    worker = Worker(
        board,
        mark_runner,
        Telemetry(SystemClock(), sink=RaisingSink(), scrub=lambda text: text),
        state_root=tmp_path / "superseded",
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)
    assert JobState.FAILED not in finishes


def test_stop_before_claim_does_not_claim(tmp_path):
    board = Board(tmp_path / "queue.json")
    calls: list[int] = []
    real = board.claim

    def claim():
        calls.append(1)
        return real()

    board.claim = claim
    worker = _worker(board, lambda event, cancel: ReviewRun(False, error="no"))
    worker._stop.set()
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is False
    assert calls == []
    assert board.states() == ((SHA_A, JobState.QUEUED),)


def test_a_failed_post_claim_save_stays_pending(tmp_path, monkeypatch):

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.POST_PENDING)
    job.retry_at = 0

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError, match="disk"):
        board.claim_post(1.0)
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)
    assert board.saves_ok() is False


def test_a_persistent_save_failure_does_not_hot_loop(tmp_path, monkeypatch):

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    started = time.monotonic()
    real = board._store.write

    def boom(*args, **kwargs):
        if time.monotonic() - started < 1.0:
            raise OSError("disk")
        return real(*args, **kwargs)

    monkeypatch.setattr(board._store, "write", boom)
    claims = {"n": 0, "at": []}
    real_claim = board.claim

    def claim():
        claims["at"].append(time.monotonic())
        claims["n"] += 1
        return real_claim()

    board.claim = claim
    worker = _worker(
        board, lambda event, cancel: ReviewRun(False, error="no"), root=tmp_path
    )
    config = _config(tmp_path)
    server = ReviewServer(config, board, lambda line: None)
    server.deps = dataclasses.replace(NO_ADMISSION_DEPS, worker=worker)
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    host, port = server.server_address
    worker.start()
    try:
        time.sleep(0.3)
        health = HTTPConnection(host, port, timeout=2)
        health.request("GET", "/health")
        assert health.getresponse().status == 503
        health.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not board.saves_ok():
            time.sleep(0.05)
        recovered = HTTPConnection(host, port, timeout=2)
        recovered.request("GET", "/health")
        assert recovered.getresponse().status == 200
        recovered.close()
        gaps = [
            claims["at"][index] - claims["at"][index - 1]
            for index in range(1, len(claims["at"]))
        ]
        assert gaps
        assert min(gaps) >= 0.8
    finally:
        worker.stop()
        server.shutdown()
        listener.join(timeout=2)
        server.server_close()


def _failing_store(board, monkeypatch, wanted, times):
    """The next ``times`` queue writes that hold a job in a ``wanted``
    state fail with a full disk; every other write works. The backoff is
    short, so a test does not sleep a second per failure."""
    monkeypatch.setattr("atlas_reviewer.service_queue.SAVE_BACKOFF_S", 0.05)
    monkeypatch.setattr("atlas_reviewer.service.SAVE_BACKOFF_S", 0.05)
    real, left = board._store.write, [times]

    def write(doc):
        if left[0] and wanted & {job["state"] for job in doc["jobs"]}:
            left[0] -= 1
            raise OSError(28, "No space left on device")
        real(doc)

    monkeypatch.setattr(board._store, "write", write)
    return left


class _Phases:
    """A status sink that keeps each published phase and reason."""

    def __init__(self):
        self.seen = []

    def publish(self, event, phase, reason="", *, covered_by_post=False):
        self.seen.append((event.head_sha, phase, reason))
        return ""


@pytest.mark.parametrize("times", [1, 3])
@pytest.mark.parametrize("state", ["posting", "done"])
def test_a_failed_save_never_costs_a_finished_review(
    tmp_path, monkeypatch, state, times
):
    """Issue #1472: one failed write as the post begins stored the paid
    review FAILED, unposted, with its draft deleted; one as it settled
    called a posted review failed. Two failed writes in a row left the job
    in flight for good."""
    board = Board(tmp_path / "queue.json")
    left = _failing_store(board, monkeypatch, {state, "failed"}, times)
    posts, drafts, status = [], [], _Phases()
    draft = run_dir(tmp_path, PrEvent(REPO, 7, SHA_A)) / "draft.md"

    def runner(_event, _cancel):
        draft.parent.mkdir(parents=True)
        draft.write_text("the review\n", encoding="utf-8")
        return ReviewRun(True, REPORT)

    def publish(event, _report):
        posts.append(event.head_sha)
        drafts.append(draft.is_file())
        return False

    worker = Worker(
        board, runner, Telemetry(SystemClock()), publish, state_root=tmp_path,
        status=status,
    )  # fmt: skip
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one()
    assert left == [0]
    assert (posts, drafts) == ([SHA_A], [True])
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert [phase for _sha, phase, _why in status.seen] == ["started", "completed"]
    assert board.saves_ok()
    assert not draft.exists()
    steps = [event.step for event in worker._telemetry.events]
    assert steps.count("queue save failed, trying again") == 1
    assert steps.count("queue save recovered") == 1


@pytest.mark.parametrize("path", ["the review failed", "no publisher", "advance"])
def test_the_other_settles_wait_out_a_failed_save_too(tmp_path, monkeypatch, path):
    """The sweep of issue #1472: every change of a claimed job takes the
    same retry, so none of them ends FAILED for the store's sake."""
    from types import SimpleNamespace

    board = Board(tmp_path / "queue.json")
    wanted = {
        "the review failed": JobState.FAILED,
        "no publisher": JobState.DONE,
        "advance": JobState.QUEUED,
    }[path]
    run = ReviewRun(path != "the review failed", REPORT, error="it broke")
    worker = _worker(board, lambda _event, _cancel: run, root=tmp_path)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    left = _failing_store(board, monkeypatch, {wanted.value}, 2)
    if path == "advance":
        job = board.claim()
        assert job is not None
        worker._funding = SimpleNamespace(mark_refused=lambda _name, _why: True)
        report = dataclasses.replace(REPORT, review_error=KEY_OUT_OF_CREDIT)
        choice = SimpleNamespace(name="first")
        assert worker._advance_on_refusal(job, report, choice)
    else:
        assert worker.run_one()
    assert left == [0]
    assert board.states() == ((SHA_A, wanted),)


@pytest.mark.parametrize("state", [JobState.FAILED, JobState.DONE])
def test_a_failed_settle_keeps_the_job_of_a_full_queue(tmp_path, monkeypatch, state):
    """A save first trims the settled jobs of a queue over its cap. A failed
    write rolled the job's state back and not the trim, so a job whose settle
    is being retried had left the queue. Its head could then be queued again,
    and the retry deletes the run directory the two reviews share."""
    board = Board(tmp_path / "queue.json", max_remembered=2)
    first, late = (datetime(2026, 11, 12, hour, tzinfo=UTC) for hour in (20, 21))
    event = PrEvent(REPO, 7, SHA_A)
    board.enqueue(event, at=first)
    board.enqueue(PrEvent(REPO, 8, SHA_A), at=first)
    job, other = board.claim(), board.claim()
    assert job is not None and other is not None
    # A newer head of the other pull request puts the queue over its cap.
    assert board.enqueue(PrEvent(REPO, 8, SHA_B), at=late) is Enqueue.QUEUED
    before = board.states()

    def refuse(_doc):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as down:
        down.setattr(board._store, "write", refuse)
        with pytest.raises(OSError, match="No space"):
            board.settle(job, state)
    assert board.states() == before
    board.settle(other, JobState.DONE)
    assert board.enqueue(event, at=first) is Enqueue.DUPLICATE
    assert board.settle(job, state) == (state, None)
    assert (SHA_A, state) in board.states()


def _health(server):
    connection = HTTPConnection(*server.server_address, timeout=2)
    try:
        connection.request("GET", "/health")
        return connection.getresponse().status
    finally:
        connection.close()


@contextlib.contextmanager
def _serving(tmp_path, board, worker):
    server = ReviewServer(_config(tmp_path), board, lambda line: None)
    server.deps = dataclasses.replace(NO_ADMISSION_DEPS, worker=worker)
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    worker.start()
    try:
        yield server
    finally:
        worker.stop(2)
        server.shutdown()
        listener.join(timeout=2)
        server.server_close()


def _becomes_true(condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and not condition():
        time.sleep(0.01)
    return condition()


def test_the_service_heals_after_a_settles_saves_fail_with_nothing_else_queued(
    tmp_path, monkeypatch
):
    """Issue #1472: with both the settle and the fail-closed save lost, the
    job stayed posting, ``/health`` stayed 503 after the store was back, so
    no webhook could reach it, and a held-back push was never reviewed. It
    took a restart."""
    board = Board(tmp_path / "queue.json")
    down = threading.Event()
    posts = []

    def publish(event, _report):
        posts.append(event.head_sha)
        if event.head_sha == SHA_A:
            kept = board.keep_head(
                PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 21, tzinfo=UTC)
            )
            assert kept is Enqueue.KEPT
            down.set()
        return False

    worker = _worker(
        board, lambda _event, _cancel: ReviewRun(True, REPORT), publish, tmp_path
    )
    monkeypatch.setattr("atlas_reviewer.service_queue.SAVE_BACKOFF_S", 0.05)
    monkeypatch.setattr("atlas_reviewer.service.SAVE_BACKOFF_S", 0.05)
    real = board._store.write

    def write(doc):
        if down.is_set():
            raise OSError(28, "No space left on device")
        real(doc)

    monkeypatch.setattr(board._store, "write", write)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    with _serving(tmp_path, board, worker) as server:
        assert _becomes_true(lambda: down.is_set() and not board.saves_ok())
        time.sleep(0.2)  # several failed saves
        assert _health(server) == 503
        assert board.states() == ((SHA_A, JobState.POSTING),)
        down.clear()
        assert _becomes_true(
            lambda: board.states() == ((SHA_A, JobState.DONE), (SHA_B, JobState.DONE))
        )
        assert _health(server) == 200
        assert json.loads(status_body(board, worker))["idle"] is True
    assert posts == [SHA_A, SHA_B]


def test_health_recovers_after_a_refused_delivery_leaves_the_queue_empty(
    tmp_path, monkeypatch
):
    """The enqueue's own save fails and rolls back, so nothing is queued and
    nothing would save again."""
    board = Board(tmp_path / "queue.json")
    left = _failing_store(board, monkeypatch, {"queued"}, 1)
    with pytest.raises(OSError, match="No space"):
        board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert left == [0]
    worker = _worker(board, lambda _e, _c: ReviewRun(True, REPORT), root=tmp_path)
    with _serving(tmp_path, board, worker) as server:
        assert _becomes_true(board.saves_ok)
        assert _health(server) == 200
    assert board.states() == ()


def test_an_idle_worker_does_not_log_every_retry_of_a_failed_save(
    tmp_path, monkeypatch
):
    """The log is on the volume that may be full, and `/health` already
    reports the store. The next save that works still turns it healthy."""
    board = Board(tmp_path / "queue.json")
    monkeypatch.setattr("atlas_reviewer.service_queue.SAVE_BACKOFF_S", 0.05)
    tries: list[int] = []
    down = threading.Event()
    real = board._store.write

    def write(doc):
        if down.is_set():
            tries.append(1)
            raise OSError(28, "No space left on device")
        real(doc)

    monkeypatch.setattr(board._store, "write", write)
    down.set()
    with pytest.raises(OSError, match="No space"):
        board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(board, lambda _e, _c: ReviewRun(True, REPORT), root=tmp_path)
    with _serving(tmp_path, board, worker) as server:
        assert _becomes_true(lambda: len(tries) >= 4)
        assert _health(server) == 503
        down.clear()
        assert _becomes_true(board.saves_ok)
    steps = [event.step for event in worker._telemetry.events]
    assert "worker error" not in steps


def test_a_stop_while_a_settle_waits_keeps_the_posted_reviews_job_and_draft(
    tmp_path, monkeypatch
):
    """After the post the review may not become FAILED, whatever the store
    does. A stop leaves the job posting with its draft; the next boot finds
    the review on the pull request and settles it done."""
    board = Board(tmp_path / "queue.json")
    _failing_store(board, monkeypatch, {"done", "failed"}, 10_000)
    event = PrEvent(REPO, 7, SHA_A)
    draft = run_dir(tmp_path, event) / "draft.md"
    posted = threading.Event()

    def runner(_event, _cancel):
        draft.parent.mkdir(parents=True)
        draft.write_text("the review\n", encoding="utf-8")
        return ReviewRun(True, REPORT)

    def publish(_event, _report):
        posted.set()
        return False

    worker = _worker(board, runner, publish, tmp_path)
    board.enqueue(event)
    worker.start()
    try:
        assert posted.wait(5)
        assert _becomes_true(lambda: not board.saves_ok())
    finally:
        worker.stop(5)
    assert not worker.healthy()
    assert board.states() == ((SHA_A, JobState.POSTING),)
    assert draft.is_file()
    rebooted = Board(tmp_path / "queue.json")
    assert rebooted.states() == ((SHA_A, JobState.POST_PENDING),)


def test_a_failed_save_rolls_back_enqueue_finish_and_begin_post(tmp_path, monkeypatch):

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError, match="disk"):
        board.enqueue(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 21, tzinfo=UTC)
        )
    assert job.superseded is False
    assert job.cancel.is_set() is False
    assert board.states() == ((SHA_A, JobState.RUNNING),)
    with pytest.raises(OSError, match="disk"):
        board.begin_post(job)
    assert board.states() == ((SHA_A, JobState.RUNNING),)
    with pytest.raises(OSError, match="disk"):
        board.finish(job, JobState.DONE)
    assert board.states() == ((SHA_A, JobState.RUNNING),)


def test_a_claim_save_error_names_the_job(tmp_path, monkeypatch):

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    holder: dict[str, Worker] = {}

    class Sink:
        def emit(self, event):
            if event.step == "worker error":
                holder["worker"]._stop.set()

    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(False, error="no"),
        Telemetry(SystemClock(), sink=Sink(), scrub=lambda text: text),
        state_root=tmp_path,
    )
    holder["worker"] = worker
    worker._loop()
    errors = [
        event for event in worker._telemetry.events if event.step == "worker error"
    ]
    assert errors
    assert errors[0].fields["pr"] == 7
    assert errors[0].fields["repo"] == REPO
    assert errors[0].fields["sha12"] == SHA_A[:12]


@pytest.mark.parametrize("body", [b"[" * 10_000 + b"]" * 10_000, *UNREADABLE_BODIES])
def test_a_body_the_parser_refuses_is_ignored(tmp_path, body):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(config, board, body)
    assert result.status == 202
    assert board.states() == ()


def test_the_same_second_with_a_different_sha_is_not_stale(tmp_path):
    board = Board(tmp_path / "queue.json")
    moment = datetime(2026, 11, 12, 20, tzinfo=UTC)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment) is Enqueue.QUEUED
    assert board.enqueue(PrEvent(REPO, 7, SHA_B), at=moment) is Enqueue.QUEUED
    assert board.states()[0] == (SHA_A, JobState.SUPERSEDED)
    assert board.states()[1] == (SHA_B, JobState.QUEUED)


def test_a_post_claim_waits_out_a_failed_save(tmp_path, monkeypatch):

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.POST_PENDING)
    job.retry_at = 0

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError):
        board._save()
    assert board.claim_post(time.time()) is None
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)


def test_a_due_post_does_not_spin_without_a_publisher(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.POST_PENDING)
    job.retry_at = 0
    started = time.monotonic()
    board.wait_for_work(0.4, threading.Event(), time.time(), posts=False)
    assert time.monotonic() - started >= 0.3


def test_a_log_that_always_raises_does_not_kill_the_worker(tmp_path):
    class Boom:
        def emit(self, event):
            raise OSError("log")

    board = Board(tmp_path / "queue.json")
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(False, error="no"),
        Telemetry(SystemClock(), sink=Boom(), scrub=lambda text: text),
        state_root=tmp_path,
    )
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker.start()
    try:
        time.sleep(0.3)
        assert worker.healthy()
    finally:
        worker.stop()


def test_a_slow_body_is_refused(tmp_path, monkeypatch):
    import atlas_reviewer.service as service_mod

    clock = {"t": 0.0}

    def now() -> float:
        clock["t"] += 25
        return clock["t"]

    monkeypatch.setattr(service_mod, "_monotonic", now)

    class Reader:
        def read(self, _n: int) -> bytes:
            return b"x"

        def read1(self, n: int) -> bytes:
            return self.read(n)

    class Conn:
        def gettimeout(self) -> float:
            return 20.0

        def settimeout(self, value: float) -> None:
            return None

    handler = _Handler.__new__(_Handler)
    handler.rfile = Reader()
    handler.connection = Conn()
    handler.headers = {"Content-Length": "40"}
    handler.timeout = 20.0
    sent: list[int] = []
    handler._send = lambda status, body: sent.append(status)  # type: ignore[method-assign]
    handler.server = type(
        "S",
        (),
        {
            "config": type("C", (), {"max_body_bytes": 1_000_000})(),
            "log": staticmethod(lambda line: None),
        },
    )()
    handler._read_post()
    assert sent == [408]


def test_read_bounded_stops_at_the_deadline():
    def read(_n: int) -> bytes:
        return b"x"

    clock = iter((0.0, 0.0, 100.0))
    assert read_bounded(read, 40, 20.0, lambda: next(clock)) is None


def test_a_full_connection_table_refuses_the_next_client(tmp_path):
    board = Board(tmp_path / "queue.json")
    server = ReviewServer(_config(tmp_path), board, lambda line: None)
    held = [
        server.connections.acquire(blocking=False) for _ in range(_MAX_HTTP_HANDLERS)
    ]
    assert all(held)
    sent: list[bytes] = []

    class Sock:
        def sendall(self, data: bytes) -> None:
            sent.append(data)

        def close(self) -> None:
            return None

    server.process_request(Sock(), ("127.0.0.1", 9))  # type: ignore[arg-type]
    assert sent and b"429" in sent[0]
    for _ in held:
        server.connections.release()
    server.server_close()


def test_main_scrubs_the_child_secrets(tmp_path, monkeypatch):
    import atlas_reviewer.service as service_mod

    seen: dict[str, object] = {}

    def serve(config, env, **kwargs):
        seen["sources"] = kwargs.get("secret_sources", ())
        # `serve` binds these to the log's scrubber itself.
        seen["known"] = service_mod._service_secrets(config, env)
        return 0

    monkeypatch.setattr(service_mod, "serve", serve)
    # On the posting branch, main mints a publisher and a status
    # publisher before serve. That construction needs App env this test
    # does not set, and it is not what the assertion checks.
    try:
        import atlas_reviewer.service_post as post_mod
    except ImportError:
        post_mod = None
    if post_mod is not None and hasattr(post_mod, "publisher_from_env"):

        class _Poster:
            def post(self, event, report):
                return False

            def credential_secrets(self):
                return ("minted-app-credential",)

            def remove_requested_reviewer(self, repo, number, identity):
                return None

            def publish_fallback(self, event, report):
                return (), ""

        monkeypatch.setattr(
            post_mod, "publisher_from_env", lambda *args, **kwargs: _Poster()
        )
        import atlas_reviewer.service_status as status_mod

        class _Status:
            def publish(self, *args, **kwargs):
                return ""

            def secrets(self):
                return ()

        monkeypatch.setattr(
            status_mod,
            "status_publisher_from_env",
            lambda *args, **kwargs: _Status(),
        )
    sprite = "sprite-token-value"
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": "webhook-secret-value",
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "ATLAS_SPRITES_TOKEN": sprite,
    }
    assert main(env=env) == 0
    sources = seen["sources"]
    assert isinstance(sources, tuple) and sources
    scrubbed = Redactor(known_secrets=seen["known"], sources=sources)(
        f"stderr saw {sprite} and minted-app-credential"
    )
    assert sprite not in scrubbed.text
    assert "minted-app-credential" not in scrubbed.text


def test_a_finished_review_keeps_its_draft_when_nothing_is_posted(tmp_path):
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    (directory / "stderr.txt").write_text("plainchildsecretvalue\n", encoding="utf-8")
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    board.enqueue(event)
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert (directory / "draft.md").is_file()
    assert not (directory / "stderr.txt").exists()


def test_a_supersede_during_release_removes_the_run_directory(tmp_path, monkeypatch):
    """The worker reads ``superseded`` before ``release_claim``.

    A newer head in that window makes the Board store SUPERSEDED. The
    run directory, including the child's stderr, has to be removed, and
    the supersede has to be logged.
    """
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))

    def runner(_event, cancel):
        directory.mkdir(parents=True)
        (directory / "draft.md").write_text("the review\n", encoding="utf-8")
        (directory / "stderr.txt").write_text(
            "plainchildsecretvalue\n", encoding="utf-8"
        )
        cancel.set()
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    real = board.release_claim

    def release(job):
        assert (
            board.enqueue(
                PrEvent(REPO, 7, SHA_B),
                at=datetime(2026, 11, 12, 21, tzinfo=UTC),
            )
            is Enqueue.QUEUED
        )
        return real(job)

    monkeypatch.setattr(board, "release_claim", release)
    assert worker.run_one() is True
    assert (SHA_A, JobState.SUPERSEDED) in board.states()
    assert not directory.exists()
    assert any(
        record.step == "review superseded" for record in worker._telemetry.events
    )


def test_a_newer_head_removes_a_queued_run_directory(tmp_path):
    """A queued job is stored SUPERSEDED inside enqueue.

    It never returns to the worker, so the delivery has to remove the
    run directory and log the supersede.
    """
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    (directory / "stderr.txt").write_text("plainchildsecretvalue\n", encoding="utf-8")
    assert board.release_claim(job) is JobState.QUEUED
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    delivered = _deliver(
        _config(tmp_path),
        board,
        _body(sha=SHA_B, updated_at="2026-11-12T21:00:00Z"),
        worker=worker,
    )
    assert delivered.status == 202
    assert job.state is JobState.SUPERSEDED
    assert not directory.exists()
    assert any(
        record.step == "review superseded" for record in worker._telemetry.events
    )


def test_a_newer_head_removes_a_pending_post_directory(tmp_path):
    """A post waiting to retry is stored SUPERSEDED inside enqueue.

    The draft and the child's stderr are on disk, and this job does not
    go back through the worker.
    """
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    assert board.finish(job, JobState.POST_PENDING) is JobState.POST_PENDING
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    (directory / "stderr.txt").write_text("plainchildsecretvalue\n", encoding="utf-8")
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    delivered = _deliver(
        _config(tmp_path),
        board,
        _body(sha=SHA_B, updated_at="2026-11-12T21:00:00Z"),
        worker=worker,
    )
    assert delivered.status == 202
    assert job.state is JobState.SUPERSEDED
    assert not directory.exists()
    assert any(
        record.step == "review superseded" for record in worker._telemetry.events
    )


def test_a_bad_status_line_removes_the_run_directory(tmp_path):
    """``parse_status`` raises on a status wrapper that is not JSON.

    ``_publish_saved`` does not catch that, so ``_fail_closed`` has to
    settle the job and remove the directory.
    """
    from atlas_reviewer.verdict import STATUS_PREFIX

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    board.enqueue(event)
    job = board.claim()
    assert job is not None
    assert board.finish(job, JobState.POST_PENDING) is JobState.POST_PENDING
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text(
        f"{STATUS_PREFIX}not-json -->\n", encoding="utf-8"
    )
    (directory / "stderr.txt").write_text("plainchildsecretvalue\n", encoding="utf-8")
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        publisher=lambda event, report: False,
        root=tmp_path,
    )
    worker._retry_post()
    assert job.state is JobState.FAILED
    assert not directory.exists()


def test_a_supersede_during_finish_removes_the_draft(tmp_path, monkeypatch):
    """A no-publisher finish that stores SUPERSEDED drops the directory.

    The draft stays only when the stored state is DONE.
    """
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    board.enqueue(event)

    def runner(_event, _cancel):
        directory.mkdir(parents=True)
        (directory / "draft.md").write_text("the review\n", encoding="utf-8")
        (directory / "stderr.txt").write_text(
            "plainchildsecretvalue\n", encoding="utf-8"
        )
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    real = board.settle

    def settle(job, state, **kw):
        job.superseded = True
        return real(job, state)

    monkeypatch.setattr(board, "settle", settle)
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.SUPERSEDED),)
    assert not directory.exists()


def test_a_supersede_that_wins_the_pause_race_is_not_left_pending(tmp_path):
    """The worker reads ``superseded`` outside the lock, then parks the post.

    A newer head can set the flag in that window. ``pause_post`` has to
    store SUPERSEDED under the lock, or the job stays pending and holds
    an active slot ``claim_post`` will not take.
    """
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    saw_clear = threading.Event()
    landed = threading.Event()

    def worker() -> None:
        superseded = job.superseded
        saw_clear.set()
        assert landed.wait(2)
        if superseded:
            board.finish(job, JobState.SUPERSEDED)
            return
        board.pause_post(job)

    thread = threading.Thread(target=worker)
    thread.start()
    assert saw_clear.wait(2)
    assert (
        board.enqueue(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 21, tzinfo=UTC)
        )
        is Enqueue.QUEUED
    )
    assert job.superseded and job.state is JobState.POSTING
    landed.set()
    thread.join(2)
    assert not thread.is_alive()
    assert job.state is JobState.SUPERSEDED
    loaded = Board(tmp_path / "queue.json")
    assert (SHA_A, JobState.SUPERSEDED) in loaded.states()


def test_a_supersede_during_pause_removes_the_run_directory(tmp_path, monkeypatch):
    """The worker reads ``superseded`` before ``pause_post``.

    A newer head in that window makes the Board store SUPERSEDED. The
    run directory has to be removed, and the supersede has to be logged.
    """
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    (directory / "stderr.txt").write_text("plainchildsecretvalue\n", encoding="utf-8")
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    job.cancel.set()
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    real = board.pause_post

    def pause(claimed):
        assert (
            board.enqueue(
                PrEvent(REPO, 7, SHA_B),
                at=datetime(2026, 11, 12, 21, tzinfo=UTC),
            )
            is Enqueue.QUEUED
        )
        return real(claimed)

    monkeypatch.setattr(board, "pause_post", pause)
    worker._stopped_or_superseded(job, {"pr": 7, "sha12": SHA_A[:12], "repo": REPO})
    assert job.state is JobState.SUPERSEDED
    assert not directory.exists()
    assert any(
        record.step == "review superseded" for record in worker._telemetry.events
    )


def test_a_failed_pause_save_restores_a_superseded_post(tmp_path, monkeypatch):

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    job.cancel.set()
    assert (
        board.enqueue(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 21, tzinfo=UTC)
        )
        is Enqueue.QUEUED
    )
    assert job.state is JobState.POSTING
    assert job.superseded and job.cancel.is_set()

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError, match="disk"):
        board.pause_post(job)
    assert job.state is JobState.POSTING
    assert job.superseded
    assert job.cancel.is_set()


def test_a_failed_pause_save_keeps_the_draft_and_the_posting_job(tmp_path, monkeypatch):
    """``_stopped_or_superseded`` logs a failed stop save and returns.

    A mutant that drops the ``try`` lets the OSError reach ``_fail_closed``
    through ``run_one``, which settles the job FAILED and deletes draft.md.
    Here the call is made directly, so the claim is only that hop: the
    job stays POSTING, the draft stays, and a worker error is recorded.
    """

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    job.cancel.set()
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    worker._stopped_or_superseded(job, {"pr": 7, "sha12": SHA_A[:12], "repo": REPO})
    assert job.state is JobState.POSTING
    assert (directory / "draft.md").exists()
    assert any(
        record.step == "worker error" and "stop save failed" in (record.error or "")
        for record in worker._telemetry.events
    )


def test_a_failed_release_save_keeps_the_running_job(tmp_path, monkeypatch):
    """The RUNNING half of the stop guard: a stop whose `release_claim`
    save fails leaves the job claimed and logs the failure. A mutant that
    guards only the POSTING branch lets the OSError escape here."""

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    job.cancel.set()
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    worker._stopped_or_superseded(job, {"pr": 7, "sha12": SHA_A[:12], "repo": REPO})
    assert job.state is JobState.RUNNING
    assert any(
        record.step == "worker error" and "stop save failed" in (record.error or "")
        for record in worker._telemetry.events
    )


def test_a_job_superseded_during_a_failed_stop_save_still_settles(
    tmp_path, monkeypatch
):
    """A job superseded after the early check, whose pause save then
    fails, is settled SUPERSEDED rather than left POSTING: the guard that
    protects a plain stop's draft must not strand a superseded job. A
    mutant that swallows every failure leaves it POSTING with its run
    directory."""

    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    board.enqueue(event, at=datetime(2026, 11, 12, 20, tzinfo=UTC))
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    calls = {"n": 0}

    def flip_then_boom(*_args, **_kwargs):
        # The supersede lands between the early check and the save.
        job.superseded = True
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk")

    monkeypatch.setattr(board._store, "write", flip_then_boom)
    worker._stopped_or_superseded(job, {"pr": 7, "sha12": SHA_A[:12], "repo": REPO})
    assert (SHA_A, JobState.SUPERSEDED) in board.states()


def test_releasing_a_superseded_claim_does_not_leave_it_queued(tmp_path):
    board = Board(tmp_path / "queue.json")
    moment = datetime(2026, 11, 12, 20, tzinfo=UTC)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=moment)
    job = board.claim()
    assert job is not None
    board.enqueue(PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 21, tzinfo=UTC))
    board.release_claim(job)
    assert (SHA_A, JobState.SUPERSEDED) in board.states()
    claimed = board.claim()
    assert claimed is not None
    assert claimed.event.head_sha == SHA_B


def test_a_superseded_running_job_reloads_as_superseded(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    job.superseded = True
    board._save()
    loaded = Board(tmp_path / "queue.json")
    assert loaded.states() == ((SHA_A, JobState.SUPERSEDED),)


@pytest.mark.file_queue
def test_a_corrupt_queue_exits_2(tmp_path, capsys, monkeypatch):
    # Posting builds a publisher and a status publisher before it opens
    # the queue. Stub both so this test reaches the corrupt file.
    try:
        import atlas_reviewer.service_post as post_mod
    except ImportError:
        post_mod = None
    if post_mod is not None and hasattr(post_mod, "publisher_from_env"):

        class _Poster:
            def post(self, event, report):
                return False

            def credential_secrets(self):
                return ()

            def remove_requested_reviewer(self, repo, number, identity):
                return None

            def publish_fallback(self, event, report):
                return (), ""

        monkeypatch.setattr(
            post_mod, "publisher_from_env", lambda *args, **kwargs: _Poster()
        )
        import atlas_reviewer.service_status as status_mod

        class _Status:
            def publish(self, *args, **kwargs):
                return ""

            def secrets(self):
                return ()

        monkeypatch.setattr(
            status_mod,
            "status_publisher_from_env",
            lambda *args, **kwargs: _Status(),
        )
    (tmp_path / "queue.json").write_text("{", encoding="utf-8")
    code = main(
        env={
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        }
    )
    assert code == 2
    assert "queue" in capsys.readouterr().err


def test_serve_scrubs_a_child_secret_from_the_log(tmp_path, monkeypatch):
    import atlas_reviewer.service as service_mod

    secret = "plainchildsecretvalue"
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))

    def runner(event, cancel):
        return ReviewRun(False, error=f"child said {secret}")

    def serve_forever(self, poll_interval=0.5):
        path = tmp_path / "service.jsonl"
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if path.is_file() and "review failed" in path.read_text(encoding="utf-8"):
                return
            time.sleep(0.02)

    monkeypatch.setattr(service_mod.ReviewServer, "serve_forever", serve_forever)
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
    )
    assert (
        serve(
            config,
            {"ATLAS_SPRITES_TOKEN": secret},
            runner=runner,
            log=lambda line: None,
            secret_sources=(lambda: (secret,),),
        )
        == 0
    )
    text = (tmp_path / "service.jsonl").read_text(encoding="utf-8")
    assert "review failed" in text
    assert secret not in text


def test_the_body_read_restores_the_handler_timeout(monkeypatch):
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(service_mod, "_BODY_BUDGET_S", 0.4)

    class Conn:
        def __init__(self) -> None:
            self.calls: list[float | None] = []
            self._timeout: float | None = 20.0

        def gettimeout(self) -> float | None:
            return self._timeout

        def settimeout(self, value: float | None) -> None:
            self._timeout = value
            self.calls.append(value)

    class Reader:
        def read1(self, _n: int) -> bytes:
            return b""

    handler = _Handler.__new__(_Handler)
    handler.rfile = Reader()
    handler.connection = Conn()
    handler.headers = {"Content-Length": "40"}
    sent: list[int] = []
    handler._send = lambda status, body: sent.append(status)  # type: ignore[method-assign]
    handler.server = type(
        "S",
        (),
        {
            "config": type("C", (), {"max_body_bytes": 1_000_000})(),
            "log": staticmethod(lambda line: None),
        },
    )()
    handler._read_post()
    assert sent == [408]
    assert handler.connection.calls
    assert min(c for c in handler.connection.calls if c is not None) < 1
    assert handler.connection.calls[-1] == 20.0


def test_the_body_read_restores_the_timeout_when_the_read_raises(monkeypatch):
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(service_mod, "_BODY_BUDGET_S", 0.4)

    class Conn:
        def __init__(self) -> None:
            self.calls: list[float | None] = []
            self._timeout: float | None = 20.0

        def gettimeout(self) -> float | None:
            return self._timeout

        def settimeout(self, value: float | None) -> None:
            self._timeout = value
            self.calls.append(value)

    class Reader:
        def read1(self, _n: int) -> bytes:
            raise OSError("reset")

    handler = _Handler.__new__(_Handler)
    handler.rfile = Reader()
    handler.connection = Conn()
    handler.headers = {"Content-Length": "40"}
    handler.server = type(
        "S",
        (),
        {
            "config": type("C", (), {"max_body_bytes": 1_000_000})(),
            "log": staticmethod(lambda line: None),
        },
    )()
    with pytest.raises(OSError, match="reset"):
        handler._read_post()
    assert handler.connection.calls
    assert handler.connection.calls[-1] == 20.0


def test_a_continuous_trickle_is_refused_before_the_body_ends(tmp_path, monkeypatch):
    """Bytes that keep arriving inside the socket timeout must still 408.

    ``BufferedReader.read`` would collect the whole body, because each
    byte lands before the timeout ``arm`` set once. ``read1`` returns
    after the bytes already buffered, so the deadline is checked again.
    """
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(service_mod, "_BODY_BUDGET_S", 0.4)
    board = Board(tmp_path / "queue.json")
    server = ReviewServer(_config(tmp_path), board, lambda line: None)
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    host, port = server.server_address
    sock = socket.create_connection((host, port), timeout=2)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        length = 20
        sock.sendall(
            b"POST /webhook HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Content-Length: 20\r\n"
            b"X-GitHub-Event: pull_request\r\n"
            b"X-Hub-Signature-256: sha256=" + b"0" * 64 + b"\r\n"
            b"\r\n"
        )
        sock.settimeout(0.05)
        started = time.monotonic()
        sent = 0
        data = b""
        while sent < length and b"408" not in data and time.monotonic() - started < 3:
            try:
                sock.sendall(b"x")
            except OSError:
                break
            sent += 1
            try:
                while True:
                    chunk = sock.recv(1024)
                    if not chunk:
                        break
                    data += chunk
            except TimeoutError:
                pass
            time.sleep(0.12)
        assert b"408" in data
        assert sent < length
        assert time.monotonic() - started < 2
    finally:
        sock.close()
        server.shutdown()
        listener.join(timeout=2)
        server.server_close()


def test_a_trickled_body_is_refused_on_the_socket(tmp_path, monkeypatch):
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(service_mod, "_BODY_BUDGET_S", 0.4)
    board = Board(tmp_path / "queue.json")
    server = ReviewServer(_config(tmp_path), board, lambda line: None)
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    host, port = server.server_address
    sock = socket.create_connection((host, port), timeout=2)
    try:
        sock.sendall(
            b"POST /webhook HTTP/1.1\r\n"
            b"Host: localhost\r\n"
            b"Content-Length: 8\r\n"
            b"X-GitHub-Event: pull_request\r\n"
            b"X-Hub-Signature-256: sha256=" + b"0" * 64 + b"\r\n"
            b"\r\nx"
        )
        started = time.monotonic()
        sock.settimeout(2)
        data = b""
        while b"\r\n\r\n" not in data and time.monotonic() - started < 1.5:
            try:
                chunk = sock.recv(1024)
            except TimeoutError:
                break
            if not chunk:
                break
            data += chunk
        assert b"408" in data
        assert time.monotonic() - started < 1.2
    finally:
        sock.close()
        server.shutdown()
        listener.join(timeout=2)
        server.server_close()


def _post_head(client: str, *, path: str = "/webhook", signature: str = "") -> bytes:
    """The headers of a POST whose body is not sent yet."""
    return (
        f"POST {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: 100\r\n"
        f"Fly-Client-IP: {client}\r\n"
        f"X-Hub-Signature-256: {signature or 'sha256=' + '0' * 64}\r\n\r\n"
    ).encode()


def _status_line(sock: socket.socket) -> bytes:
    """The response's first line, or empty when none came in time."""
    data = b""
    try:
        while b"\r\n" not in data:
            chunk = sock.recv(1024)
            if not chunk:
                break
            data += chunk
    except (TimeoutError, ConnectionResetError):
        pass
    return data.split(b"\r\n", 1)[0]


def _until(condition) -> None:
    deadline = time.monotonic() + 2
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


@contextmanager
def _listening(tmp_path):
    board = Board(tmp_path / "queue.json")
    lines: list[str] = []
    server = ReviewServer(_config(tmp_path), board, lines.append)
    server.lines = lines
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    socks: list[socket.socket] = []

    def send(data: bytes) -> socket.socket:
        sock = socket.create_connection(server.server_address, timeout=2)
        socks.append(sock)
        sock.sendall(data)
        return sock

    try:
        yield server, send
    finally:
        for sock in socks:
            sock.close()
        server.shutdown()
        listener.join(timeout=2)
        server.server_close()


def _get_health(server) -> int:
    conn = HTTPConnection(*server.server_address, timeout=2)
    try:
        conn.request("GET", "/health")
        return conn.getresponse().status
    finally:
        conn.close()


def _post_delivery(server, client: str) -> int:
    body = _body()
    conn = HTTPConnection(*server.server_address, timeout=2)
    try:
        conn.request(
            "POST",
            "/webhook",
            body=body,
            headers={
                "Fly-Client-IP": client,
                "X-Hub-Signature-256": _sign(body),
                "X-GitHub-Event": "pull_request",
            },
        )
        return conn.getresponse().status
    finally:
        conn.close()


def test_unfinished_bodies_leave_room_for_other_requests(tmp_path):
    with _listening(tmp_path) as (server, send):
        for _ in range(16):
            send(_post_head("203.0.113.7"))
        _until(lambda: server.body_reads.total() == _MAX_CLIENT_BODY_READS)
        assert _post_delivery(server, "192.0.2.1") == 202
        assert _get_health(server) == 200


def test_one_client_is_held_to_its_share_of_body_reads(tmp_path):
    with _listening(tmp_path) as (server, send):
        held = [send(_post_head("203.0.113.7")) for _ in range(_MAX_CLIENT_BODY_READS)]
        _until(lambda: server.body_reads.total() == _MAX_CLIENT_BODY_READS)
        assert b" 429 " in _status_line(send(_post_head("203.0.113.7")))
        # A place comes back when its request ends.
        held[0].close()
        _until(lambda: server.body_reads.total() < _MAX_CLIENT_BODY_READS)
        assert _post_delivery(server, "203.0.113.7") == 202


def test_health_answers_while_every_body_read_is_taken(tmp_path):
    with _listening(tmp_path) as (server, send):
        for n in range(_MAX_BODY_READS):
            send(_post_head(f"203.0.113.{n // _MAX_CLIENT_BODY_READS}"))
        _until(lambda: server.body_reads.total() == _MAX_BODY_READS)
        assert b" 429 " in _status_line(send(_post_head("192.0.2.1")))
        assert _get_health(server) == 200


@pytest.mark.parametrize(
    ("head", "status"),
    [
        (_post_head("192.0.2.1", path="/elsewhere"), b" 404 "),
        (_post_head("192.0.2.1", signature="sha256=abc"), b" 401 "),
        (_post_head("192.0.2.1", signature="sha1=" + "0" * 64), b" 401 "),
    ],
)
def test_a_post_its_headers_rule_out_is_answered_without_its_body(
    tmp_path, head, status
):
    with _listening(tmp_path) as (_server, send):
        assert status in _status_line(send(head))


def test_headers_that_keep_trickling_are_cut_off(tmp_path, monkeypatch):
    """Each byte lands well inside the socket's idle timeout, so only the
    deadline on the headers as a whole can end the request."""
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(service_mod, "_HEADER_BUDGET_S", 0.4)
    with _listening(tmp_path) as (server, send):
        sock = send(b"GET /health HTTP/1.1\r\nX-Slow: ")
        sock.settimeout(0.05)
        started = time.monotonic()
        closed = False
        while not closed and time.monotonic() - started < 3:
            try:
                sock.sendall(b"x")
                closed = sock.recv(1024) == b""
            except TimeoutError:
                continue
            except OSError:
                closed = True
        assert closed
        assert time.monotonic() - started < 2
        _until(lambda: server.lines == ["atlas-reviewer: http timeout slow headers"])


def test_a_body_after_slow_headers_still_gets_its_own_time(tmp_path, monkeypatch):
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(service_mod, "_HEADER_BUDGET_S", 0.5)
    body = _body()
    head = (
        f"POST /webhook HTTP/1.1\r\nContent-Length: {len(body)}\r\n"
        f"X-Hub-Signature-256: {_sign(body)}\r\n"
        "X-GitHub-Event: pull_request\r\n\r\n"
    ).encode()
    with _listening(tmp_path) as (_server, send):
        sock = send(head)
        time.sleep(0.7)
        sock.sendall(body)
        assert b" 202 " in _status_line(sock)


def test_a_signature_is_checked_before_the_body_gives_up_its_place(
    tmp_path, monkeypatch
):
    import atlas_reviewer.service as service_mod

    held: list[int] = []
    with _listening(tmp_path) as (server, send):

        def matches(*args) -> bool:
            held.append(server.body_reads.total())
            return signature_matches(*args)

        monkeypatch.setattr(service_mod, "signature_matches", matches)
        sock = send(_post_head("192.0.2.1") + b"x" * 100)
        assert b" 401 " in _status_line(sock)
        assert held == [1]
        _until(lambda: server.body_reads.total() == 0)


def test_a_request_is_given_less_time_than_github_waits():
    assert _HEADER_BUDGET_S + _BODY_BUDGET_S < 10


@pytest.mark.parametrize(
    ("named", "client"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:3::4", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff::", "2001:db8:1:2::/64"),
        ("::ffff:203.0.113.7", "203.0.113.7"),
        ("not an address", "127.0.0.1"),
        (None, "127.0.0.1"),
    ],
)
def test_the_client_a_request_is_counted_under(named, client):
    handler = _Handler.__new__(_Handler)
    handler.headers = {} if named is None else {"Fly-Client-IP": named}
    handler.client_address = ("127.0.0.1", 4321)
    assert handler._client() == client


def test_the_module_entry_shares_the_poster_hook():
    """``python -m atlas_reviewer.service`` must use one module object.

    The worker sets ``before_send`` and catches the poster's exceptions.
    A second import of this file leaves the poster's hook unset and its
    exception classes unmatched.
    """
    root = Path(__file__).resolve().parents[2]
    script = """
import sys
from runpy import _run_module_as_main

import atlas_reviewer.service as canonical

def wrapped():
    import tempfile
    from pathlib import Path

    import atlas_reviewer.service_post as poster_mod
    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.domain import PrEvent
    from atlas_reviewer.http import HttpResponse
    from atlas_reviewer.service_queue import Board
    from atlas_reviewer.service_run import ReviewReport, ReviewRun, run_dir
    from atlas_reviewer.telemetry import Telemetry

    poster = poster_mod
    token = canonical.before_send.set(lambda: False)
    try:
        hook = poster.before_send.get()
        fired = hook is not None and hook() is False
        same = (
            poster.before_send is canonical.before_send
            and poster.PostNotCurrent is canonical.PostNotCurrent
            and poster.PostAuthError is canonical.PostAuthError
            and poster.PostRejected is canonical.PostRejected
            and poster.RateLimited is canonical.RateLimited
            and poster.PostHookMissing is canonical.PostHookMissing
        )
    finally:
        canonical.before_send.reset(token)
    root = Path(tempfile.mkdtemp())
    board = Board(root / "queue.json")
    event = PrEvent("brandondees/code-quality-atlas", 7, "d" * 40)
    directory = run_dir(root, event)
    calls = []

    class GitHub:
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            calls.append(method)
            if method == "GET":
                board.cancel_active()
                return HttpResponse(200, {}, b"[]")
            return HttpResponse(200, {}, b'{"id": 9}')

    class Tokens:
        def token(self):
            return "ghs_test"

    review_poster = poster.ReviewPoster(
        GitHub(),
        Tokens(),
        poster.PostLedger(root / "posted.json"),
        lambda text: text,
    )
    report = ReviewReport(("tracing",), (), "note", (), (), (), "COMMENT")

    def runner(_event, _cancel):
        directory.mkdir(parents=True)
        (directory / "draft.md").write_text("the review\\n", encoding="utf-8")
        return ReviewRun(True, report)

    worker = canonical.Worker(
        board, runner, Telemetry(SystemClock()), review_poster.post, state_root=root
    )
    board.enqueue(event)
    worker.run_one()
    posted = calls.count("POST")
    kept = (directory / "draft.md").is_file()
    print(f"fired={fired} same={same} posted={posted} kept={kept}")
    return 0 if fired and same and posted == 0 and kept else 1

canonical.main = wrapped

def capture(code=0):
    raise SystemExit(code)

sys.exit = capture
try:
    _run_module_as_main("atlas_reviewer.service")
except SystemExit as exc:
    raise SystemExit(exc.code)
"""
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("ATLAS_")
    }
    env["PYTHONPATH"] = str(root)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "fired=True same=True posted=0 kept=True" in proc.stdout


def test_the_module_refuses_to_start_without_a_secret():
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("ATLAS_")
    }
    proc = subprocess.run(
        [sys.executable, "-m", "atlas_reviewer.service"],
        env=env,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 2
    assert b"webhook secret" in proc.stderr


def test_a_file_is_not_a_writable_state_dir(tmp_path):
    target = tmp_path / "not-a-directory"
    target.write_text("x", encoding="utf-8")
    assert _state_is_writable(target) is False


def test_config_rejects_a_short_secret_and_reads_the_allowlist(tmp_path):
    with pytest.raises(ServiceError):
        ServiceConfig(secret="short", allowlist=frozenset({REPO}))
    config = config_from_env(
        {
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_REVIEW_REPOS": f"{REPO}, {OTHER}",
            "ATLAS_REVIEW_CONCURRENCY": "2",
            "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
            "ATLAS_SERVICE_PROVIDER": "offline",
        }
    )
    assert config.allowlist == frozenset({REPO, OTHER})
    assert config.concurrency == 2
    assert config.provider == "offline"
    assert config.state_dir == tmp_path
    with pytest.raises(ServiceError, match="live inference"):
        config_from_env(
            {
                "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
                "ATLAS_SERVICE_PROVIDER": "openrouter",
            }
        )
    with pytest.raises(ServiceError):
        config_from_env({})


def test_the_mode_defaults_to_agentic_and_an_unknown_mode_refuses_startup():
    base = {"ATLAS_GITHUB_WEBHOOK_SECRET": SECRET, "ATLAS_SERVICE_PROVIDER": "offline"}
    assert config_from_env(base).mode == "agentic"
    assert config_from_env({**base, "ATLAS_SERVICE_MODE": "oneshot"}).mode == "oneshot"
    with pytest.raises(ServiceError) as refused:
        config_from_env({**base, "ATLAS_SERVICE_MODE": "fast"})
    assert "ATLAS_SERVICE_MODE" in str(refused.value)
    with pytest.raises(ServiceError):
        ServiceConfig(
            secret=SECRET,
            allowlist=frozenset({REPO}),
            mode="fast",
        )


def test_the_review_deadline_is_read_and_bounded():
    base = {"ATLAS_GITHUB_WEBHOOK_SECRET": SECRET, "ATLAS_SERVICE_PROVIDER": "offline"}
    from atlas_reviewer.service_run import MAX_SERVICE_DEADLINE_S

    # The agentic default is the bound's ceiling: a backstop, not the
    # child's real limit (its derived wall is).
    assert config_from_env(base).deadline_s == MAX_SERVICE_DEADLINE_S
    oneshot = config_from_env({**base, "ATLAS_SERVICE_MODE": "oneshot"})
    assert oneshot.deadline_s == 1200.0
    long = config_from_env({**base, "ATLAS_SERVICE_DEADLINE_S": "7200"})
    assert long.deadline_s == 7200.0
    # In agentic mode a value below the child's configured wall refuses,
    # and so does an invalid child wall -- naming the variable.
    for raw in ("0", "30", "1200", "abc", "20000"):
        with pytest.raises(ServiceError):
            config_from_env({**base, "ATLAS_SERVICE_DEADLINE_S": raw})
    with pytest.raises(ServiceError):
        ServiceConfig(secret=SECRET, allowlist=frozenset({REPO}), deadline_s=10.0)


# --------------------------------------------------- keep or cancel (#702)

REPORT_COST = ReviewReport(
    ("tracing",),
    (),
    "note",
    (),
    (),
    ("Model calls: 12; settled: $3.40; held at reservation: $0.",),
    "COMMENT",
)


def _newer_body(sha: str, updated_at: str) -> bytes:
    return _body(sha=sha, updated_at=updated_at)


def _code_push(running: PrEvent, new: PrEvent):
    from atlas_reviewer.head_change import PushClass, PushKind

    return PushClass(PushKind.CODE, ("src/x.py",))


def _docs_push(running: PrEvent, new: PrEvent):
    from atlas_reviewer.head_change import PushClass, PushKind

    return PushClass(PushKind.DOCS_TESTS, ("docs/a.md",))


def test_a_push_mid_review_is_kept_and_queued_as_the_follow_up(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()
    seen: list[tuple[str, str]] = []

    def runner(event, cancel):
        seen.append((event.head_sha, event.delta_from))
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        # The classifier is None: an unclassifiable push keeps the
        # review, the owner's default. The response names the keep.
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        assert (REPO, 7, SHA_B) in board.pending_heads()
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and (SHA_B, SHA_A) not in seen:
            time.sleep(0.01)
    finally:
        worker.stop()
    # Mutant: the pending head never materialized, or materialized
    # without its delta base -- either drops the follow-up review or
    # detaches it from the head it builds on.
    assert seen == [(SHA_A, ""), (SHA_B, SHA_A)]
    assert board.pending_heads() == ()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert [event.fields["decision"] for event in decisions] == ["keep"]


def test_an_early_code_push_cancels_the_running_review(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()
    seen: list[str] = []

    def runner(event, cancel):
        seen.append(event.head_sha)
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=_code_push,
                telemetry=telemetry,
            ).body
            == b"queued\n"
        )
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and seen != [SHA_A, SHA_B]:
            time.sleep(0.01)
    finally:
        worker.stop()
    # Mutant: the cancel branch dropped (or the classifier ignored), so
    # a push that changes code under review never restarts early.
    assert seen == [SHA_A, SHA_B]
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields["decision"] == "cancel"
    assert decisions[0].fields["kind"] == "code"
    # No progress events exist, so the fractions read as early.
    assert decisions[0].fields["lens_fraction"] == "0.00"


def test_a_docs_push_is_kept_without_any_progress(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=_docs_push,
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        release.set()
    finally:
        worker.stop()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields["decision"] == "keep"
    assert decisions[0].fields["kind"] == "docs or tests only"


def test_a_classification_failure_keeps_the_review_and_records_the_gap(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    def broken(running: PrEvent, new: PrEvent):
        raise RuntimeError("github unreachable")

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=broken,
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        release.set()
    finally:
        worker.stop()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert len(decisions) == 1
    assert decisions[0].fields["decision"] == "keep"
    assert decisions[0].status == "error"
    assert "RuntimeError" in decisions[0].error


def test_a_posting_review_is_never_cancelled(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A)) is Enqueue.QUEUED
    claimed = board.claim()
    assert claimed is not None
    assert board.begin_post(claimed) is True
    telemetry = Telemetry(SystemClock())
    result = _deliver(
        config,
        board,
        _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
        classifier=_code_push,
        telemetry=telemetry,
    )
    assert result.body == b"kept\n"
    # Mutant: a posting review treated like an early one, which would
    # cancel a review whose spend is fully spent.
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields["decision"] == "keep"
    assert "posting" in decisions[0].fields["reason"]


def test_a_redelivery_of_the_pending_head_is_a_duplicate(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    assert board.enqueue(PrEvent(REPO, 7, SHA_A)) is Enqueue.QUEUED
    claimed = board.claim()
    assert claimed is not None
    assert (
        _deliver(config, board, _newer_body(SHA_B, "2026-11-12T20:00:00Z")).body
        == b"kept\n"
    )
    again = _deliver(config, board, _newer_body(SHA_B, "2026-11-12T20:00:00Z"))
    assert again.body == b"duplicate\n"
    older = _deliver(config, board, _newer_body(SHA_C, "2026-11-12T19:30:00Z"))
    assert older.body == b"stale\n"
    assert (REPO, 7, SHA_B) in board.pending_heads()


def test_a_newer_push_while_a_delta_is_queued_inherits_its_delta_from(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()
    seen: list[tuple[str, str]] = []

    def runner(event, cancel):
        seen.append((event.head_sha, event.delta_from))
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)

    assert (
        _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
        == b"queued\n"
    )
    runner_thread = threading.Thread(target=worker.run_one)
    runner_thread.start()
    try:
        assert started.wait(2)
        assert (
            _deliver(config, board, _newer_body(SHA_B, "2026-11-12T20:00:00Z")).body
            == b"kept\n"
        )
        release.set()
        runner_thread.join(2)
        # A settled; its pending head B is queued as the follow-up, and
        # the worker is not looping, so B stays queued for this push.
        assert board.pending_heads() == ()
        assert (
            _deliver(config, board, _newer_body(SHA_C, "2026-11-12T21:00:00Z")).body
            == b"queued\n"
        )
        # Mutant: the superseded queued follow-up's delta base dropped,
        # so the replacement review would build on nothing and re-review
        # the whole pull request.
        assert worker.run_one() is True
    finally:
        release.set()
        runner_thread.join(2)
    assert seen == [(SHA_A, ""), (SHA_C, SHA_A)]


def test_a_kept_head_is_materialized_as_a_full_review_when_the_review_fails(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()
    seen: list[tuple[str, str]] = []

    def runner(event, cancel):
        seen.append((event.head_sha, event.delta_from))
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
            return ReviewRun(False, error="boom")
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(config, board, _newer_body(SHA_B, "2026-11-12T20:00:00Z")).body
            == b"kept\n"
        )
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and (SHA_B, "") not in seen:
            time.sleep(0.01)
    finally:
        worker.stop()
    # Mutant: the failed review materialized a delta review anyway,
    # building on a review that never posted.
    assert seen == [(SHA_A, ""), (SHA_B, "")]


def test_the_pending_head_survives_a_restart(tmp_path):
    path = tmp_path / "queue.json"
    board = Board(path)
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(5)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(config, board, _newer_body(SHA_B, "2026-11-12T20:00:00Z")).body
            == b"kept\n"
        )
    finally:
        # A stop cancels the running review without settling it. What it
        # had done is gone, so the pending head takes its place (#1468).
        worker.stop()
        release.set()
    reloaded = Board(path)
    assert (SHA_B, JobState.QUEUED) in reloaded.states()
    seen: list[tuple[str, str]] = []

    def rerun(event, cancel):
        seen.append((event.head_sha, event.delta_from))
        return ReviewRun(True, REPORT)

    worker2 = _worker(reloaded, rerun, root=tmp_path)
    assert worker2.run_one() is True
    assert worker2.run_one() is False
    assert seen == [(SHA_B, "")]


def test_the_cancel_policy_restores_the_blanket_supersede(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
        head_change_policy="cancel",
    )
    started = threading.Event()
    release = threading.Event()
    cancelled: list[bool] = []

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
            cancelled.append(cancel.is_set())
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(config, board, _newer_body(SHA_B, "2026-11-12T20:00:00Z")).body
            == b"queued\n"
        )
        release.set()
    finally:
        worker.stop()
    assert cancelled == [True]
    assert board.pending_heads() == ()


def test_a_progress_record_lets_a_late_code_push_keep_the_review(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            # The child's events file, as the coordinator's progress
            # records land in it: three of the four planned lenses have
            # settled, most of the budget spent, nothing left reading
            # but a file the push never touches.
            run = run_dir(tmp_path, event)
            run.mkdir(parents=True, exist_ok=True)
            lines = [
                json.dumps(
                    {
                        "seq": index,
                        "phase": "progress",
                        "step": "lens settled",
                        "status": "ok",
                        "lens": lens,
                        "lenses_done": index,
                        "lenses_total": 4,
                        "calls": 3 * index,
                        "settled_usd": str(2 * index),
                        "reservation_usd": "10",
                        "reading": "src/untouched.py",
                    }
                )
                for index, lens in enumerate(("tracing", "security", "hygiene"), 1)
            ]
            (run / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=_code_push,
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        release.set()
    finally:
        worker.stop()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    # Mutant: the progress read dropped, so the decision cancels on the
    # zero-progress default instead of reading the review's real state.
    assert decisions[0].fields["decision"] == "keep"
    assert decisions[0].fields["lens_fraction"] == "0.75"


def test_a_finished_review_logs_one_summary_line_per_lens(tmp_path):
    """Each lens's record is logged when the review settles (D1105), with
    the pull request's own fields and the trace id, so the per-lens detail
    outlives the run directory."""
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    report = dataclasses.replace(
        REPORT_COST,
        trace_id="c" * 32,
        lens_summaries=(
            {"lens": "tracing", "state": "partial", "turns": 7, "nudges": "input-room"},
            {"lens": "security", "state": "clean", "turns": 3},
        ),
    )
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, report),
        root=tmp_path,
        telemetry=telemetry,
    )
    _deliver(_config(tmp_path), board, _body())
    assert worker.run_one() is True
    lines = [e for e in telemetry.events if e.step == "lens summary"]
    assert [e.fields["lens"] for e in lines] == ["tracing", "security"]
    assert lines[0].fields["turns"] == 7
    assert lines[0].fields["nudges"] == "input-room"
    assert lines[0].fields["pr"] == 7
    assert lines[0].fields["trace_id"] == "c" * 32


def test_a_failing_summary_write_still_publishes_the_review(tmp_path):
    """The summary line is a log, not a gate: a sink that raises on it
    costs the line, and the finished review is published as before."""

    class _SummaryFails(Telemetry):
        def record(self, phase, step, fields=None, **kw):
            if step == "lens summary":
                raise OSError("disk full")
            return super().record(phase, step, fields, **kw)

    board = Board(tmp_path / "queue.json")
    telemetry = _SummaryFails(SystemClock())
    report = dataclasses.replace(
        REPORT_COST, lens_summaries=({"lens": "tracing", "turns": 7},)
    )
    published = []
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, report),
        publisher=lambda event, got: published.append(got) or False,
        root=tmp_path,
        telemetry=telemetry,
    )
    _deliver(_config(tmp_path), board, _body())
    assert worker.run_one() is True
    # Mutant: the bare telemetry call restored, which fails the job closed
    # before the publish.
    assert published == [report]
    assert [e for e in telemetry.events if e.step == "lens summary"] == []


def test_a_report_with_no_lens_records_logs_no_summary_line(tmp_path):
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT_COST),
        root=tmp_path,
        telemetry=telemetry,
    )
    _deliver(_config(tmp_path), board, _body())
    assert worker.run_one() is True
    assert [e for e in telemetry.events if e.step == "lens summary"] == []
    assert [e for e in telemetry.events if e.step == "review cost"] != []


def test_a_finished_review_logs_its_cost(tmp_path):
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT_COST),
        root=tmp_path,
        telemetry=telemetry,
    )
    _deliver(_config(tmp_path), board, _body())
    assert worker.run_one() is True
    costs = [e for e in telemetry.events if e.step == "review cost"]
    # Mutant: the cost logging dropped, which loses the measure-first
    # numbers the decision's tuning reads.
    assert costs[0].fields["calls"] == 12
    assert costs[0].fields["billed_usd"] == "3.40"
    assert costs[0].fields["held_usd"] == "0"
    assert costs[0].fields["committed_usd"] == "3.40"
    assert costs[0].fields["measured"] == "final"


def test_a_cancelled_review_logs_the_cost_its_progress_recorded(tmp_path):
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            run = run_dir(tmp_path, event)
            run.mkdir(parents=True, exist_ok=True)
            (run / "events.jsonl").write_text(
                json.dumps(
                    {
                        "seq": 1,
                        "phase": "progress",
                        "step": "lens settled",
                        "status": "ok",
                        "lens": "tracing",
                        "lenses_done": 1,
                        "lenses_total": 4,
                        "calls": 3,
                        "settled_usd": "1.10",
                        "committed_usd": "2.20",
                        "reservation_usd": "10",
                        "reading": "src/x.py",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=_code_push,
                telemetry=telemetry,
            ).body
            == b"queued\n"
        )
        release.set()
    finally:
        worker.stop()
    costs = [e for e in telemetry.events if e.step == "review cost"]
    # Mutant: the cost event read after the run directory was dropped,
    # which would log every cancelled review as unknown.
    assert costs[0].fields["calls"] == 3
    assert costs[0].fields["measured"] == "partial"
    # committed_usd stays the ceiling figure ($2.20, in-flight included).
    # billed_usd is the settled bill ($1.10). Kills writing the bill into
    # the committed field (round-1 review of #799).
    assert costs[0].fields["committed_usd"] == "2.20"
    assert costs[0].fields["billed_usd"] == "1.10"
    assert costs[0].fields["settled_usd"] == "1.10"


def test_a_review_whose_cost_is_nowhere_is_logged_as_unknown(tmp_path):
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        telemetry=telemetry,
    )
    _deliver(_config(tmp_path), board, _body())
    assert worker.run_one() is True
    costs = [e for e in telemetry.events if e.step == "review cost"]
    assert costs[0].fields["measured"] == "unknown"


def test_the_head_change_settings_are_validated_at_boot():
    base = {"ATLAS_GITHUB_WEBHOOK_SECRET": SECRET, "ATLAS_SERVICE_PROVIDER": "offline"}
    defaults = config_from_env(base)
    assert defaults.head_change_policy == "keep"
    assert defaults.cancel_fraction == 0.5
    assert (
        config_from_env(
            {**base, "ATLAS_HEAD_CHANGE_POLICY": "cancel"}
        ).head_change_policy
        == "cancel"
    )
    assert (
        config_from_env(
            {**base, "ATLAS_HEAD_CHANGE_CANCEL_FRACTION": "0.25"}
        ).cancel_fraction
        == 0.25
    )
    with pytest.raises(ServiceError):
        config_from_env({**base, "ATLAS_HEAD_CHANGE_POLICY": "maybe"})
    for raw in ("1.5", "-0.1", "half"):
        with pytest.raises(ServiceError):
            config_from_env({**base, "ATLAS_HEAD_CHANGE_CANCEL_FRACTION": raw})


# ------------------------------------------------- round-1 fixes (#747)


def test_a_kept_head_with_no_running_review_is_installed_not_dropped(tmp_path):
    """The race branch (round-1 F2): the review settled between
    `head_change_candidate` and `keep_head` -- up to three GitHub reads
    later -- and `keep_head` must install the head under the same lock,
    because a 202 `queued` is an acknowledgment GitHub will not
    redeliver. Mutant: the branch answers QUEUED and installs nothing,
    which drops the pushed head permanently."""
    board = Board(tmp_path / "queue.json")
    result = board.keep_head(
        PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
    )
    assert result is Enqueue.QUEUED
    # The head is a real queued job now, not a lost acknowledgment.
    assert (SHA_B, JobState.QUEUED) in board.states()
    job = board.claim()
    assert job is not None
    assert job.event.head_sha == SHA_B
    # A full review, with no delta base to build on, and no pending
    # record left behind.
    assert job.event.delta_from == ""
    assert board.pending_heads() == ()


def test_a_delivery_through_the_race_path_queues_the_new_head(tmp_path):
    """The same race through `handle_delivery`: nothing running, so the
    keep decision's keep path installs and answers queued -- the head
    the next worker claims is the pushed one."""
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    result = _deliver(
        config, board, _body(sha=SHA_B, updated_at="2026-11-12T20:00:00Z")
    )
    assert result.body == b"queued\n"
    assert (SHA_B, JobState.QUEUED) in board.states()


def test_a_no_classifier_decision_records_the_gap_with_an_error_status(tmp_path):
    """A deployment with no classifier (round-1 F3) keeps every push --
    the owner's default -- but the decision event carries the gap with
    an error status, so the lost cancel branch is visible in the
    telemetry instead of reading as a normal keep. Mutant: the gap
    dropped (status ok, no gap), which is the defect."""
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        release.set()
    finally:
        worker.stop()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields["decision"] == "keep"
    assert decisions[0].status == "error"
    assert "no head-change classifier" in decisions[0].error
    # The decision's own duration is on the event (round-1 F8).
    assert decisions[0].duration_s >= 0.0


def test_a_timing_out_classification_is_marked_on_the_event(tmp_path):
    """A classification that runs past its transport timeout is recorded
    with the `timed_out` flag, so GitHub-side delivery failures
    correlate with classifications (round-1 F8)."""
    from atlas_reviewer.ports import TransportTimeoutError

    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    def slow(running: PrEvent, new: PrEvent):
        raise TransportTimeoutError("the compare read timed out")

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=slow,
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        release.set()
    finally:
        worker.stop()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields.get("timed_out") == "1"
    assert decisions[0].status == "error"


def test_a_stranded_pending_head_is_recovered_at_boot(tmp_path):
    """The crash window (round-1 F7): a kept head whose review finished
    and whose materialization never ran -- the process died, or the
    save failed -- is queued by `recover_pending`, as an ordinary review
    (what it should have built on is not knowable there). Mutant: the
    recovery dropped, which leaves the head stranded forever, with its
    redelivery answered duplicate."""
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )
    board.finish(job, JobState.DONE)
    # The materialization never ran (the crash window): the pending head
    # is stranded, and its PR has no active job.
    assert (REPO, 7, SHA_B) in board.pending_heads()
    reloaded = Board(path)
    recovered = reloaded.recover_pending()
    assert [(event.head_sha, event.delta_from) for event in recovered] == [(SHA_B, "")]
    assert (SHA_B, JobState.QUEUED) in reloaded.states()
    assert reloaded.pending_heads() == ()
    # A worker claims and runs it.
    worker = _worker(
        reloaded, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    assert worker.run_one() is True


def test_a_pending_head_on_a_full_queue_waits_for_the_recovery(tmp_path):
    """`take_pending` does not append past the queue's cap (round-1
    F13): the finished job's freed slot can be taken by another thread's
    enqueue in between, so a full queue leaves the pending head recorded
    for the recovery to retry when there is room."""
    path = tmp_path / "queue.json"
    board = Board(path, max_remembered=2)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )
    # While the review runs, another PR's job fills the second slot.
    assert board.enqueue(PrEvent(OTHER, 8, SHA_B)) is Enqueue.QUEUED
    assert board.finish(job, JobState.DONE) is JobState.DONE
    # Another enqueue takes the slot the settled job freed, before the
    # materialization runs -- the interleaving the cap check exists for.
    assert board.enqueue(PrEvent(OTHER, 9, SHA_C)) is Enqueue.QUEUED
    assert board.take_pending(PrEvent(REPO, 7, SHA_A), succeeded=True) is None
    assert (REPO, 7, SHA_B) in board.pending_heads()
    # The worker's own idle pass retries it once there is room: the
    # second pass's recovery installs B while the queue is under the cap.
    worker = _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )
    assert (
        worker.run_one() is True
    )  # runs one OTHER job; the recovery is still capped out
    assert (REPO, 7, SHA_B) in board.pending_heads()
    assert worker.run_one() is True  # runs the other; the recovery installs B
    assert (REPO, 7, SHA_B) not in board.pending_heads()
    assert (SHA_B, JobState.QUEUED) in board.states()


def test_the_worker_loop_recovers_a_stranded_pending_head(tmp_path):
    """The idle recovery (round-1 F7): a worker pass finds the stranded
    pending head and queues it, with the follow-up telemetry naming it."""
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    telemetry = Telemetry(SystemClock())
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        telemetry=telemetry,
    )
    assert (
        _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
        == b"queued\n"
    )
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )
    board.finish(job, JobState.DONE)
    # One worker pass: the recovery installs the stranded head, and the
    # same pass claims and runs it.
    assert worker.run_one() is True
    assert (REPO, 7, SHA_B) not in board.pending_heads()
    assert (SHA_B, JobState.DONE) in board.states()
    queued = [e for e in telemetry.events if e.step == "follow-up queued"]
    assert [e.fields["sha12"] for e in queued] == [SHA_B[:12]]


@pytest.mark.file_queue
def test_a_stale_pending_head_is_dropped_not_installed_by_the_recovery(tmp_path):
    """The recovery's stale window (round-2 R2-F4): a pending head the
    pull request has moved past must not be installed -- it would
    review, and post for, a head that is no longer the PR's head
    (`still_current` compares nothing against the accepted heads). The
    recovery drops the stale record, the way `take_pending` drops one.
    The state is built directly -- a pending entry outliving its head is
    the crash/recovery shape the check exists for. Mutant: the check
    dropped, which installs the stale head."""
    path = tmp_path / "queue.json"
    stamp = datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
    path.write_text(
        json.dumps(
            {
                "jobs": [],
                "seen": [],
                "heads": [
                    {"repo": REPO, "pr": 7, "sha": SHA_C, "at": stamp.isoformat()}
                ],
                "pending": [
                    {"repo": REPO, "pr": 7, "sha": SHA_B, "at": stamp.isoformat()}
                ],
            }
        ),
        encoding="utf-8",
    )
    board = Board(path)
    assert (REPO, 7, SHA_B) in board.pending_heads()
    # Mutant target: B installed (and eventually posted) though C is the
    # pull request's head.
    assert board.recover_pending() == ()
    assert board.pending_heads() == ()
    assert board.states() == ()


def test_a_classification_past_its_budget_is_unclassifiable_and_flagged(
    tmp_path, monkeypatch
):
    """The classification's overall budget (round-2 R2-F8): a fetch that
    runs past `_READ_BUDGET_S` is given up on inside the webhook
    handler -- the push is unclassifiable (the owner's keep default),
    the gap names the budget, and the `timed_out` flag is on -- so the
    handler's occupancy is bounded. Mutant: the budget wait removed
    (the handler blocks on the classifier), which hangs this test's
    slow classifier past the budget."""
    import atlas_reviewer.service as service_module

    # Read the shipped budget before the monkeypatch is active (round-3
    # R3-F4): the final assertion must judge the constant that ships,
    # not the patched 0.2 s this test installs.
    shipped_budget = service_module._READ_BUDGET_S
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    def slow(running: PrEvent, new: PrEvent):
        release.wait(30)
        return _code_push(running, new)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        result = _deliver(
            config,
            board,
            _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
            classifier=slow,
            telemetry=telemetry,
        )
        # The past-budget classification is the keep default, flagged.
        assert result.body == b"kept\n"
        decisions = [e for e in telemetry.events if e.step == "head change"]
        assert decisions[0].fields["decision"] == "keep"
        assert decisions[0].fields.get("timed_out") == "1"
        assert "budget" in decisions[0].error
        # The gap names the classification, the text the pre-generalization
        # helper carried (round-1 review of #756, Nit 6).
        assert decisions[0].error.startswith("the classification exceeded")
    finally:
        release.set()
        worker.stop()
    # The bounded budget is the shipped constant, read before this
    # test's monkeypatch was active, small enough to sit inside
    # GitHub's response window.
    assert shipped_budget <= 10.0


def test_the_decision_duration_pin_uses_a_clock_that_advances(tmp_path):
    """The duration pin made real (round-2 R2-F11): the classification
    consumes clock time, so a recorded `start_s` yields the decision's
    own duration, while a dropped `start_s` (the mutant) measures from
    the record's own moment and reads about zero. The decision here is
    the classifier's code push with no progress recorded, so it cancels
    -- and the event's duration is what is pinned."""
    from atlas_reviewer.tests.helpers import FakeClock

    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()
    clock = FakeClock()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(clock, scrub=lambda text: text)
    clock.advance(100.0)

    def slow_clock(running: PrEvent, new: PrEvent):
        # The classification consumes clock time: the recorded duration
        # is the decision's own only when `start_s` names when it began.
        clock.advance(50.0)
        return _code_push(running, new)

    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                classifier=slow_clock,
                telemetry=telemetry,
            ).body
            == b"queued\n"
        )
        release.set()
    finally:
        worker.stop()
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields["decision"] == "cancel"
    # Mutant: `start_s` dropped -- the duration then reads from the
    # record's own moment (about zero), not the decision's 50 advanced
    # seconds.
    assert decisions[0].duration_s >= 40.0


# ------------------------------------------------- round-3 fixes (#747)


def test_a_failed_save_rolls_back_keep_head(tmp_path, monkeypatch):
    """The keep path's rollback (round-3 R3-F2): a failed save inside
    `keep_head` puts the pending record, the head pointer and any
    touched job's flags back, the way the enqueue/finish/begin-post
    rollback does. Mutant: the rollback dropped, which leaves a pending
    head recorded for a push the queue never acknowledged."""

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError, match="disk"):
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
    assert board.states() == ((SHA_A, JobState.RUNNING),)
    assert board.pending_heads() == ()
    assert job.superseded is False
    assert job.cancel.is_set() is False


def test_a_failed_save_rolls_back_settle(tmp_path, monkeypatch):
    """The settle rollback (round-3 R3-F2): a failed save inside
    `settle` puts the job's terminal state, the installed follow-up and
    the pending record back together -- the one-save atomicity the
    two-step path could not give, which this failing save is also what
    pins structurally (round-3 R3-F10). Mutant: the rollback dropped,
    which leaves a queued follow-up whose review never settled."""

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError, match="disk"):
        board.settle(job, JobState.DONE)
    assert job.state is JobState.RUNNING
    assert board.states() == ((SHA_A, JobState.RUNNING),)
    assert (REPO, 7, SHA_B) in board.pending_heads()


def test_a_failed_save_rolls_back_the_recovery(tmp_path, monkeypatch):
    """The recovery's rollback (round-3 R3-F2): a failed save inside
    `recover_pending` pops the job it appended and puts the pending
    record back, so a stranded head stays recorded for the next pass
    instead of half-installed in memory while absent from the queue
    file. Mutant: the rollback dropped, which leaves the appended job
    and the lost pending entry."""

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )
    board.finish(job, JobState.DONE)
    assert (REPO, 7, SHA_B) in board.pending_heads()

    def boom(*_args, **_kwargs):
        raise OSError("disk")

    monkeypatch.setattr(board._store, "write", boom)
    with pytest.raises(OSError, match="disk"):
        board.recover_pending()
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert (REPO, 7, SHA_B) in board.pending_heads()


def test_a_queued_delta_job_survives_a_queue_file_reload_with_its_delta_base(
    tmp_path,
):
    """The wire path (round-3 R3-F3): a queued delta job's `delta_from`
    survives the queue-file save and reload -- a dropped field in
    `as_dict` or in the reload parser would strand the delta base
    silently across a restart. Mutant: the field dropped from the
    record."""
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )
    committed, follow_up = board.settle(job, JobState.DONE)
    assert committed is JobState.DONE
    assert follow_up is not None
    assert follow_up.head_sha == SHA_B
    reloaded = Board(path)
    requeued = reloaded.claim()
    assert requeued is not None
    assert requeued.event.head_sha == SHA_B
    assert requeued.event.delta_from == SHA_A


def test_the_childs_event_file_carries_the_delta_base_round_trip(tmp_path):
    """The wire path (round-3 R3-F3): the run child's event file carries
    `delta_from` and `load_event` reads it back; a malformed value is
    refused rather than silently dropped."""
    from atlas_reviewer.cli import UsageError, load_event
    from atlas_reviewer.service_run import _write_event

    path = tmp_path / "event.json"
    _write_event(path, PrEvent(REPO, 7, SHA_B, delta_from=SHA_A))
    assert load_event(path).delta_from == SHA_A
    path.write_text(
        json.dumps(
            {"repo": REPO, "pr_number": 7, "head_sha": SHA_B, "delta_from": "abc"}
        ),
        encoding="utf-8",
    )
    with pytest.raises(UsageError, match="invalid event"):
        load_event(path)


def test_a_candidate_that_crosses_into_posting_during_the_window_is_kept(
    tmp_path,
):
    """The posting snapshot re-check (round-3 R3-F5): the snapshot is
    read before the <=8s classification window; a review that crosses
    into posting during it is decided on the re-read state, so the
    recorded verdict and the action the caller takes agree. Mutant: the
    re-check dropped -- the stale snapshot decides, and a code push
    against a review that is already posting its comment cancels."""
    from atlas_reviewer.service import _head_change_decision

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    telemetry = Telemetry(SystemClock())

    def late_posting(running: PrEvent, new: PrEvent):
        # The review's lens loop ended and it began posting while the
        # classification ran.
        job.state = JobState.POSTING
        return _code_push(running, new)

    verdict = _head_change_decision(
        job,
        PrEvent(REPO, 7, SHA_B),
        _config(tmp_path),
        late_posting,
        telemetry,
    )
    assert verdict.cancel is False
    assert verdict.reason == "the review was already posting its comment"
    decisions = [e for e in telemetry.events if e.step == "head change"]
    assert decisions[0].fields["decision"] == "keep"


# ------------------------------------------------- round-5 fixes (#748)


def test_an_incomplete_reviews_follow_up_queues_as_a_full_review(tmp_path):
    """The follow-up's shape (round-5 review of #748, Major 1): a
    finished review whose coverage was incomplete cannot stand in for
    the files it never read, so the kept head queues as an ordinary
    full review of the pull request, not as a delta on top of it -- the
    delta's narrowing would leave exactly those files to no review at
    all. Mutant: the covered flag dropped from settle, which queues a
    delta over an unread base."""
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    job = board.claim()
    assert job is not None
    assert (
        board.keep_head(
            PrEvent(REPO, 7, SHA_B), at=datetime(2026, 11, 12, 20, 0, tzinfo=UTC)
        )
        is Enqueue.KEPT
    )
    committed, follow_up = board.settle(job, JobState.DONE, covered=False)
    assert committed is JobState.DONE
    assert follow_up is not None
    # Mutant target: a delta base on top of an unread review.
    assert follow_up.delta_from == ""
    reloaded = Board(path)
    requeued = reloaded.claim()
    assert requeued is not None
    assert requeued.event.head_sha == SHA_B
    assert requeued.event.delta_from == ""


def test_the_worker_keys_the_followup_on_the_reports_coverage(tmp_path):
    """The worker passes its report's coverage flag into the settle
    (round-5 review of #748, Major 1): an incomplete report's follow-up
    runs as an ordinary review, with no delta base on the event. Mutant:
    the flag not threaded from the report, which queues the follow-up
    as a delta."""
    from dataclasses import replace

    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()
    seen: list[tuple[str, str]] = []
    incomplete = replace(REPORT, coverage_complete=False)

    def runner(event, cancel):
        seen.append((event.head_sha, event.delta_from))
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, incomplete)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert (
            _deliver(config, board, _body(updated_at="2026-11-12T19:00:00Z")).body
            == b"queued\n"
        )
        assert started.wait(2)
        assert (
            _deliver(
                config,
                board,
                _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
                telemetry=telemetry,
            ).body
            == b"kept\n"
        )
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(seen) < 2:
            time.sleep(0.01)
    finally:
        worker.stop()
    # Mutant target: the follow-up ran as a delta on the unread base.
    assert seen == [(SHA_A, ""), (SHA_B, "")]
    queued = [e for e in telemetry.events if e.step == "follow-up queued"]
    assert [e.fields["sha12"] for e in queued] == [SHA_B[:12]]
    assert all("delta_from" not in e.fields for e in queued)


# ------------------------------------------------------------------
# The repo's own narrowing (config slice S4): the base-ref REVIEW.md
# narrows what the operator's envelope already admits, and can never
# widen it. A skipped delivery is logged with its reason and never
# queued or posted; a read that fails stands on the operator's envelope.


def _labeled_body(
    *labels, base_ref="main", action="opened", sha=SHA_A, default_branch="trunk"
):
    pull = {
        "number": 7,
        "updated_at": "2026-11-12T20:00:00Z",
        "draft": False,
        "head": {"sha": sha},
        "base": {"ref": base_ref, "repo": {"full_name": REPO}},
        "labels": [{"name": label} for label in labels],
    }
    repository = {"full_name": REPO}
    if default_branch:
        repository["default_branch"] = default_branch
    return json.dumps(
        {
            "action": action,
            # The default branch differs from the base ref the fixtures
            # deliver, so a read of the base ref cannot pass for a read
            # of the default branch (round-1 review of #756, Major 1).
            "repository": repository,
            "pull_request": pull,
        }
    ).encode()


def _admission_reader(text, seen=None):
    def read(repo: str, ref: str):
        if seen is not None:
            seen.append((repo, ref))
        return None if text is None else text.encode()

    return read


def test_a_repo_skip_event_is_ignored_and_logged_not_queued(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[str, str]] = []
    reader = _admission_reader("review_skip_events: synchronize\n", seen)
    result = _deliver(
        config,
        board,
        _labeled_body(action="synchronize"),
        admission_reader=reader,
        telemetry=telemetry,
    )
    assert result.status == 202
    assert result.body == b"ignored\n"
    assert result.detail == "ignored:repo-skip-event"
    assert board.states() == ()
    # The config is read from the repository's default branch, never the
    # PR head and never the PR's own base branch.
    assert seen == [(REPO, "trunk")]
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert [e.fields["reason"] for e in skips] == ["repo-skip-event"]
    assert [e.fields["pr"] for e in skips] == [7]
    # The other accepted events still queue under the same config.
    queued = _deliver(config, board, _labeled_body(), admission_reader=reader)
    assert queued.body == b"queued\n"
    assert len(board.states()) == 1


def test_the_config_is_read_from_the_default_branch_not_the_base_ref(tmp_path):
    """Major 1 (round-1 review of #756): a same-repo PR's author controls
    its base branch, so reading the config from it would let the author
    opt their own PR out of review. The delivery's base ref here differs
    from the repository's default branch, so a mutant that reads the
    base ref dies on the pin."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, str]] = []
    reader = _admission_reader("review_base_include: main\n", seen)
    result = _deliver(
        config,
        board,
        _labeled_body(base_ref="feature/x"),
        admission_reader=reader,
    )
    assert seen == [(REPO, "trunk")]
    assert result.detail == "ignored:repo-base-branch"
    assert board.states() == ()


def test_a_label_rule_cannot_narrow_and_the_envelope_stands(tmp_path):
    """The label filters are deliberately absent (the plan-review scope
    change): the PR author can set labels, so a skip rule on them would
    let an author opt their own PR out of review. A label line is not an
    admission key -- the delivery is queued either way."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _labeled_body("wip"),
        admission_reader=_admission_reader(
            "review_required_labels: priority\nreview_skip_labels: wip\n"
        ),
    )
    assert result.body == b"queued\n"
    assert len(board.states()) == 1


def test_a_base_branch_outside_the_include_list_is_skipped(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _admission_reader("review_base_include: main, release*\n")
    outside = _deliver(
        config, board, _labeled_body(base_ref="feature/x"), admission_reader=reader
    )
    assert outside.detail == "ignored:repo-base-branch"
    assert board.states() == ()
    prefix = _deliver(
        config, board, _labeled_body(base_ref="release-1"), admission_reader=reader
    )
    assert prefix.body == b"queued\n"


def test_no_review_md_on_the_base_ref_leaves_the_envelope_standing(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    result = _deliver(
        config,
        board,
        _labeled_body(),
        admission_reader=_admission_reader(None),
        telemetry=telemetry,
    )
    assert result.body == b"queued\n"
    assert len(board.states()) == 1
    assert [e for e in telemetry.events if e.step == "repo admission"] == []


def test_a_failed_admission_read_is_a_recorded_gap_and_not_a_skip(tmp_path):
    """Mutant: a read failure that skipped instead of standing on the
    operator's envelope would empty the board here; the gap is recorded
    so the lost read is visible, not silent."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())

    def broken(repo: str, ref: str) -> bytes:
        raise RuntimeError("the read failed")

    result = _deliver(
        config,
        board,
        _labeled_body(),
        admission_reader=broken,
        telemetry=telemetry,
    )
    assert result.body == b"queued\n"
    assert len(board.states()) == 1
    gaps = [e for e in telemetry.events if e.step == "repo admission"]
    assert len(gaps) == 1
    assert gaps[0].status == "error"
    assert "RuntimeError" in gaps[0].error


def test_an_unusable_admission_line_is_named_and_narrows_nothing(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    result = _deliver(
        config,
        board,
        _labeled_body(),
        admission_reader=_admission_reader("review_base_include:\n"),
        telemetry=telemetry,
    )
    assert result.body == b"queued\n"
    assert len(board.states()) == 1
    notes = [e for e in telemetry.events if e.step == "repo admission"]
    assert len(notes) == 1
    assert notes[0].status == "error"
    assert "review_base_include" in notes[0].error
    assert "ignored" in notes[0].error


def test_the_admission_reader_needs_the_app_credentials(tmp_path):
    import atlas_reviewer.service as service_module

    config = _config(tmp_path)
    reader, reason = service_module._repo_admission_reader(config, {})
    assert reader is None
    assert "ATLAS_GITHUB_APP_ID" in reason


def test_the_admission_reader_reads_one_bounded_file(tmp_path, monkeypatch):
    import atlas_reviewer.service as service_module
    from atlas_reviewer.ports import NotFoundError
    from atlas_reviewer.service_admit import MAX_ADMISSION_BYTES, REVIEW_MD

    calls: list[tuple[str, str, str, int]] = []

    class _Client:
        def __init__(self, result):
            self.result = result

        def get_file(self, repo, ref, path, max_bytes):
            calls.append((repo, ref, path, max_bytes))
            if self.result is None:
                raise NotFoundError("GitHub 404")
            return self.result

    for missing, expected in ((b"config", b"config"), (None, None)):
        client = _Client(missing)
        monkeypatch.setattr(
            service_module, "_read_client", lambda config, env, c=client: (c, "")
        )
        reader, reason = service_module._repo_admission_reader(_config(tmp_path), {})
        assert reason == ""
        # The file is the default-branch REVIEW.md under the shipped read bound.
        assert reader("o/r", "main") is expected
        assert calls[-1] == ("o/r", "main", REVIEW_MD, MAX_ADMISSION_BYTES)
        assert calls[-1][3] == 64 * 1024


def test_the_admission_reader_recovers_an_unnamed_default_branch(tmp_path, monkeypatch):
    """Major 1's fallback (round-1 review of #756): a payload shape that
    does not carry the default branch is recovered with one read-only
    lookup. A lookup that fails -- a 404 or a reply without a usable
    name -- is the recorded gap, not a guess and not a silent
    stand-down (round-2 nit on #756)."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.ports import BoundaryError, NotFoundError
    from atlas_reviewer.service_admit import MAX_ADMISSION_BYTES, REVIEW_MD

    calls: list[tuple[object, ...]] = []

    class _Client:
        def __init__(self, repo_json, file_result=b"config"):
            self.repo_json = repo_json
            self.file_result = file_result

        def get_repository(self, repo):
            calls.append(("repo", repo))
            if self.repo_json is None:
                raise NotFoundError("GitHub 404")
            return self.repo_json

        def get_file(self, repo, ref, path, max_bytes):
            calls.append(("file", repo, ref, path, max_bytes))
            return self.file_result

    found = _Client({"default_branch": "trunk"})
    monkeypatch.setattr(service_module, "_read_client", lambda config, env: (found, ""))
    reader, _ = service_module._repo_admission_reader(_config(tmp_path), {})
    assert reader("o/r", "") == b"config"
    assert calls[-2:] == [
        ("repo", "o/r"),
        ("file", "o/r", "trunk", REVIEW_MD, MAX_ADMISSION_BYTES),
    ]
    # A payload that names the branch reads no lookup at all.
    calls.clear()
    assert reader("o/r", "main") == b"config"
    assert calls == [("file", "o/r", "main", REVIEW_MD, MAX_ADMISSION_BYTES)]
    # A lookup that 404s is a recorded gap, not the silent unconfigured
    # repo (round-2 nit on #756): the NotFoundError propagates to the
    # caller, which records it on a `repo admission` event.
    missing = _Client(None)
    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (missing, "")
    )
    reader, _ = service_module._repo_admission_reader(_config(tmp_path), {})
    with pytest.raises(NotFoundError):
        reader("o/r", "")
    # A reply without a usable default branch is the gap, not a guess.
    nameless = _Client({})
    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (nameless, "")
    )
    reader, _ = service_module._repo_admission_reader(_config(tmp_path), {})
    with pytest.raises(BoundaryError):
        reader("o/r", "")


def test_the_operator_log_line_carries_a_skip_reason():
    """A skip's one-line reason reaches the operator log, not only the
    JSONL sink, so a rule-based skip can be told apart from the service
    being down. Mutant: the reason dropped from the line."""
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.telemetry import Event, NullSink

    lines: list[str] = []
    sink = _LoggingSink(NullSink(), lines.append)
    sink.emit(
        Event(
            seq=1,
            phase="service",
            step="review skipped",
            status="ok",
            start_s=0.0,
            duration_s=0.0,
            fields={"pr": 7, "sha12": "aaaaaaaaaaaa", "reason": "repo-skip-event"},
        )
    )
    assert len(lines) == 1
    assert "review skipped" in lines[0]
    assert "reason=repo-skip-event" in lines[0]


def test_the_operator_log_line_carries_its_fields_in_one_order():
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.telemetry import Event, NullSink

    lines: list[str] = []
    _LoggingSink(NullSink(), lines.append).emit(
        Event(
            seq=1,
            phase="service",
            step="review skipped",
            status="ok",
            start_s=0.0,
            duration_s=0.0,
            fields={
                "reason": "r",
                "retry_s": 0,
                "attempts": 3,
                "latency_s": 1.5,
                "attempt": 2,
                "request_id": "q",
                "http_status": 500,
                "endpoint": "e",
                "sha12": "abc",
                "pr": 7,
            },
        )
    )
    assert lines == [
        (
            "atlas-reviewer: review skipped status=ok pr=7 sha=abc endpoint=e "
            "http_status=500 request_id=q attempt=2 latency_s=1.5 attempts=3 "
            "retry_s=0 reason=r"
        )
    ]


def _summary_line(fields):
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.telemetry import Event, NullSink

    lines: list[str] = []
    _LoggingSink(NullSink(), lines.append).emit(
        Event(
            seq=1,
            phase="service",
            step="lens summary",
            status="ok",
            start_s=0.0,
            duration_s=0.0,
            fields={"pr": 7, "sha12": "aaaaaaaaaaaa", **fields},
        )
    )
    assert len(lines) == 1
    return lines[0]


def test_the_operator_log_line_carries_the_lens_summary_record():
    """The platform's log is where a live run is read from, and the line
    there held only `attempts=` (the third and fourth #1093 runs could
    not read deferral or the mask tier from it). The record's own keys
    reach the line, a value with spaces as one quoted field. Mutant: the
    record left off the line, as before."""
    line = _summary_line(
        {
            "lens": "tracing",
            "index": 3,
            "state": "partial",
            "attempts": 1,
            "turns": 7,
            "unread_files": 8,
            "causes": "files_unread,tool_gap",
            "tool_gaps": "run_tests:unavailable",
            "limit": "",
            "page_masks": "2 pass(es) masked 9 page(s)",
            "trace_id": "c" * 32,
        }
    )
    assert line.startswith(
        "atlas-reviewer: lens summary status=ok pr=7 sha=aaaaaaaaaaaa attempts=1"
    )
    assert " lens=tracing index=3 state=partial turns=7 unread_files=8" in line
    assert " causes=files_unread,tool_gap tool_gaps=run_tests:unavailable" in line
    assert ' page_masks="2 pass(es) masked 9 page(s)"' in line
    assert line.endswith(" trace_id=" + "c" * 32)
    # An empty value prints nothing, and attempts prints once.
    assert "limit=" not in line
    assert line.count("attempts=") == 1


def test_the_lens_summary_line_prints_only_the_records_own_keys():
    """The line is built from the record's fixed key list, so a field the
    event carries that is not one of them stays off it. Mutant: every
    field of the event printed."""
    line = _summary_line({"lens": "tracing", "detail": "model text", "turns": 0})
    assert "detail" not in line and "model text" not in line
    assert " lens=tracing turns=0" in line


def test_another_step_does_not_print_lens_summary_keys():
    """Only the `lens summary` step prints the record: another event that
    happens to carry one of its keys keeps its line as it was."""
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.telemetry import Event, NullSink

    lines: list[str] = []
    _LoggingSink(NullSink(), lines.append).emit(
        Event(
            seq=1,
            phase="service",
            step="review cost",
            status="ok",
            start_s=0.0,
            duration_s=0.0,
            fields={"pr": 7, "sha12": "aaaaaaaaaaaa", "state": "x", "turns": 3},
        )
    )
    assert lines == ["atlas-reviewer: review cost status=ok pr=7 sha=aaaaaaaaaaaa"]


@pytest.mark.parametrize(
    ("step", "fields", "printed"),
    [
        (
            "review cost",
            {"calls": 52, "billed_usd": "9.84", "held_usd": "0.7",
             "measured": "final", "committed_usd": "10.54"},
            " calls=52 billed_usd=9.84 held_usd=0.7 measured=final",
        ),
        (
            "runners left",
            {"runners": "cqa-rev-aaa cqa-rev-bbb"},
            ' runners="cqa-rev-aaa cqa-rev-bbb"',
        ),
    ],
)  # fmt: skip
def test_the_operator_log_line_says_what_was_spent_and_left_behind(
    step, fields, printed
):
    """Issue #1413: both were only in the file, which needs a shell on the
    Machine."""
    from atlas_reviewer.service import _LoggingSink
    from atlas_reviewer.telemetry import NullSink

    lines: list[str] = []
    telemetry = Telemetry(SystemClock(), _LoggingSink(NullSink(), lines.append), str)
    telemetry.record("service", step, {"pr": 7, "sha12": "a" * 12, **fields})
    assert lines == [f"atlas-reviewer: {step} status=ok pr=7 sha={'a' * 12}{printed}"]


def test_the_admission_read_shares_the_handlers_read_budget(tmp_path, monkeypatch):
    """Minor 2 (round-1 review of #756): the admission read and the
    head-change classification share one handler read budget, so the two
    together cannot hold the handler for two full budgets. An admission
    read that spends the budget leaves the classification none: the keep
    verdict is the owner's default and the spent budget is the named
    gap. Mutant: a second full budget for the classification would run
    it and record the classification's own timeout text instead."""
    import atlas_reviewer.service as service_module

    shipped_budget = service_module._READ_BUDGET_S
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    def slow_read(repo: str, ref: str):
        time.sleep(0.5)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    try:
        assert _deliver(config, board, _labeled_body()).body == b"queued\n"
        assert started.wait(2)
        result = _deliver(
            config,
            board,
            _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
            admission_reader=slow_read,
            classifier=_code_push,
            telemetry=telemetry,
        )
        # The spent budget is the keep default, flagged as the gap.
        assert result.body == b"kept\n"
        decisions = [e for e in telemetry.events if e.step == "head change"]
        assert decisions[0].fields["decision"] == "keep"
        assert "spent on the admission read" in decisions[0].error
    finally:
        release.set()
        worker.stop()
    # The shared budget is the shipped constant, read before this test's
    # monkeypatch was active, small enough to sit inside GitHub's
    # response window even with both reads stacked.
    assert shipped_budget <= 10.0


def test_a_misbehaving_classifier_is_unclassifiable_not_a_crash(tmp_path):
    """Nit 5 (round-1 review of #756): the generalized read helper no
    longer type-checks its result, so the classification call site
    carries the guard the pre-generalization helper had -- a classifier
    whose answer is not a PushClass is unclassifiable (the keep
    default), never a verdict and never a handler crash."""
    board = Board(tmp_path / "queue.json")
    config = _config(tmp_path)
    started = threading.Event()
    release = threading.Event()

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    telemetry = Telemetry(SystemClock())
    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry)
    worker.start()
    try:
        assert _deliver(config, board, _body()).body == b"queued\n"
        assert started.wait(2)
        result = _deliver(
            config,
            board,
            _newer_body(SHA_B, "2026-11-12T20:00:00Z"),
            classifier=lambda running, new: "not a push class",
            telemetry=telemetry,
        )
        assert result.body == b"kept\n"
        decisions = [e for e in telemetry.events if e.step == "head change"]
        assert decisions[0].fields["decision"] == "keep"
        assert "kind" not in decisions[0].fields
    finally:
        release.set()
        worker.stop()


def test_a_fallback_lookup_404_is_a_recorded_gap_and_not_a_stand_down(
    tmp_path, monkeypatch
):
    """The fallback lookup's own 404 (a payload without the default
    branch, and a repository the API cannot find) is a gap on a
    `repo admission` event, and the delivery still queues on the
    operator's envelope -- not the silent unconfigured case, which is
    the file read's 404 only (round-2 nit on #756)."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.ports import NotFoundError

    class _Repo404:
        def get_repository(self, repo):
            raise NotFoundError("GitHub 404 for /repos/o/r")

    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (_Repo404(), "")
    )
    reader, _ = service_module._repo_admission_reader(_config(tmp_path), {})
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    result = _deliver(
        config,
        board,
        _labeled_body(default_branch=""),
        admission_reader=reader,
        telemetry=telemetry,
    )
    assert result.body == b"queued\n"
    assert len(board.states()) == 1
    gaps = [e for e in telemetry.events if e.step == "repo admission"]
    assert len(gaps) == 1
    assert gaps[0].status == "error"
    assert "NotFoundError" in gaps[0].error


# ------------------------------------------------------------------
# The retarget re-admission (#758): a base-change `edited` delivery
# re-runs admission against the base the PR now targets. A title or
# body edit stays outside the envelope. A retarget into an excluded
# base is skipped with the usual reason and leaves a review already
# running for the head alone -- it was admitted under the old base and
# is advisory -- and nothing new is queued or posted.


def _retarget_body(
    *,
    from_ref,
    base_ref,
    sha=SHA_A,
    updated_at="2026-11-12T21:00:00Z",
):
    body = json.loads(_labeled_body(base_ref=base_ref, sha=sha).decode())
    body["action"] = "edited"
    body["changes"] = {"base": {"ref": {"from": from_ref}}}
    body["pull_request"]["updated_at"] = updated_at
    body["pull_request"]["state"] = "open"
    return json.dumps(body).encode()


def test_a_retarget_into_an_included_base_is_queued_against_the_new_base(tmp_path):
    """The gap #758 closes: a PR opened against a base the narrowing
    excludes is picked up when it is retargeted onto an included one,
    without waiting for its next push. The config is still read from the
    repository's default branch -- the retarget changes the match
    target, never the config's source."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, str]] = []
    reader = _admission_reader("review_base_include: main\n", seen)
    before = _deliver(
        config,
        board,
        _labeled_body(base_ref="feature/x"),
        admission_reader=reader,
    )
    assert before.detail == "ignored:repo-base-branch"
    assert board.states() == ()
    result = _deliver(
        config,
        board,
        _retarget_body(from_ref="feature/x", base_ref="main"),
        admission_reader=reader,
    )
    assert result.body == b"queued\n"
    assert board.states() == ((SHA_A, JobState.QUEUED),)
    assert seen == [(REPO, "trunk"), (REPO, "trunk")]


def test_a_title_or_body_edit_is_ignored(tmp_path):
    """The widening is one event shape, not the ``edited`` family: an
    edit that carries no ``changes.base`` re-enters nothing, with or
    without an admission reader on the deployment."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _admission_reader("review_base_include: main\n")
    for changes in (
        {"title": {"from": "old"}},
        {"body": {"from": "old"}},
        {"title": {"from": "a"}, "body": {"from": "b"}},
    ):
        body = json.loads(_retarget_body(from_ref="main", base_ref="main").decode())
        body["changes"] = changes
        result = _deliver(
            config, board, json.dumps(body).encode(), admission_reader=reader
        )
        assert result.detail == "ignored:action"
    assert board.states() == ()


def test_a_retarget_into_an_excluded_base_is_skipped_with_the_usual_reason(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    reader = _admission_reader("review_base_include: main\n")
    result = _deliver(
        config,
        board,
        _retarget_body(from_ref="main", base_ref="feature/x"),
        admission_reader=reader,
        telemetry=telemetry,
    )
    assert result.detail == "ignored:repo-base-branch"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert [e.fields["reason"] for e in skips] == ["repo-base-branch"]


def test_a_retarget_to_an_excluded_base_leaves_a_running_review_alone(tmp_path):
    """The in-flight case, defined: the running review was admitted under
    the base it was reviewed against and is advisory (the service is
    COMMENT-only), so the skip acts on the delivery only -- the review
    finishes and posts, and nothing new is queued. Mutant: a skip that
    superseded the running job would leave nothing posted."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    started = threading.Event()
    release = threading.Event()
    posted: list[str] = []

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    def publish(event, report):
        posted.append(event.head_sha)
        return False

    worker = _worker(board, runner, publish, tmp_path)
    worker.start()
    try:
        assert (
            _deliver(
                config,
                board,
                _labeled_body(base_ref="main", sha=SHA_A),
                admission_reader=_admission_reader("review_base_include: main\n"),
            ).body
            == b"queued\n"
        )
        assert started.wait(2)
        result = _deliver(
            config,
            board,
            _retarget_body(from_ref="main", base_ref="feature/x"),
            admission_reader=_admission_reader("review_base_include: main\n"),
        )
        assert result.detail == "ignored:repo-base-branch"
        assert board.states() == ((SHA_A, JobState.RUNNING),)
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not posted:
            time.sleep(0.01)
        assert posted == [SHA_A]
    finally:
        worker.stop()


def test_a_retarget_while_a_review_runs_dedupes_against_it(tmp_path):
    """A retarget onto an included base while a review of the same head
    runs is a duplicate, not a supersede: the head did not move, so the
    running review keeps its post."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    started = threading.Event()
    release = threading.Event()
    posted: list[str] = []

    def runner(event, cancel):
        if event.head_sha == SHA_A:
            started.set()
            release.wait(2)
        return ReviewRun(True, REPORT)

    def publish(event, report):
        posted.append(event.head_sha)
        return False

    worker = _worker(board, runner, publish, tmp_path)
    worker.start()
    try:
        assert (
            _deliver(
                config,
                board,
                _labeled_body(base_ref="main", sha=SHA_A),
                admission_reader=_admission_reader("review_base_include: main\n"),
            ).body
            == b"queued\n"
        )
        assert started.wait(2)
        result = _deliver(
            config,
            board,
            _retarget_body(from_ref="feature/x", base_ref="main"),
            admission_reader=_admission_reader("review_base_include: main\n"),
        )
        assert result.body == b"duplicate\n"
        assert board.states() == ((SHA_A, JobState.RUNNING),)
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not posted:
            time.sleep(0.01)
        assert posted == [SHA_A]
    finally:
        worker.stop()


def test_a_retarget_of_a_draft_is_still_ignored(tmp_path):
    """The retarget widening touches the event set only; the draft rule
    of the operator envelope stands."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = json.loads(_retarget_body(from_ref="main", base_ref="main").decode())
    body["pull_request"]["draft"] = True
    result = _deliver(config, board, json.dumps(body).encode())
    assert result.detail == "ignored:draft"
    assert board.states() == ()


def test_a_retarget_of_a_closed_pr_is_ignored(tmp_path):
    """GitHub sends a base change only for an open PR's retarget; the
    state guard is defense-in-depth, so an anomalous closed-PR delivery
    costs no review and posts no comment."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = json.loads(_retarget_body(from_ref="main", base_ref="main").decode())
    body["pull_request"]["state"] = "closed"
    result = _deliver(config, board, json.dumps(body).encode())
    assert result.detail == "ignored:state"
    assert board.states() == ()


def test_a_repo_can_opt_out_of_retarget_reviews(tmp_path):
    """``edited`` is a legal ``review_skip_events`` value, so the
    documented invariant holds: a repo that skips every skippable event
    is never reviewed. Skipping ``edited`` suppresses the
    retarget-triggered review only -- the delivery is skipped with the
    usual reason -- and a skip set that does not name it leaves the
    retarget queued."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    opt_out = _admission_reader("review_skip_events: edited\n")
    result = _deliver(
        config,
        board,
        _retarget_body(from_ref="feature/x", base_ref="main"),
        admission_reader=opt_out,
        telemetry=telemetry,
    )
    assert result.detail == "ignored:repo-skip-event"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert [e.fields["reason"] for e in skips] == ["repo-skip-event"]
    # A skip set that does not name `edited` leaves the retarget queued.
    other = _admission_reader("review_skip_events: synchronize\n")
    queued = _deliver(
        config,
        board,
        _retarget_body(from_ref="feature/x", base_ref="main"),
        admission_reader=other,
    )
    assert queued.body == b"queued\n"
    assert len(board.states()) == 1


def test_a_settled_review_is_not_re_run_by_a_retarget(tmp_path):
    """The settled half of the dedupe: once the head's review has settled
    and posted, a retarget of the same head is a duplicate -- the queue's
    key remembers the head -- and nothing is posted twice."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    posted: list[str] = []

    def runner(event, cancel):
        return ReviewRun(True, REPORT)

    def publish(event, report):
        posted.append(event.head_sha)
        return False

    worker = _worker(board, runner, publish, tmp_path)
    worker.start()
    try:
        assert (
            _deliver(
                config,
                board,
                _labeled_body(base_ref="main", sha=SHA_A),
                admission_reader=_admission_reader("review_base_include: main\n"),
            ).body
            == b"queued\n"
        )
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not posted:
            time.sleep(0.01)
        assert posted == [SHA_A]
        result = _deliver(
            config,
            board,
            _retarget_body(from_ref="feature/x", base_ref="main"),
            admission_reader=_admission_reader("review_base_include: main\n"),
        )
        assert result.body == b"duplicate\n"
        assert posted == [SHA_A]
    finally:
        worker.stop()


# ------------------------------- the repo's own post settings (S3, D84)


def test_the_post_config_fetcher_needs_the_app_credentials(tmp_path):
    import atlas_reviewer.service as service_module

    config = _config(tmp_path)
    fetcher, reason = service_module._post_config_fetcher(config, {})
    assert fetcher is None
    assert "ATLAS_GITHUB_APP_ID" in reason


def test_the_post_config_fetcher_recovers_the_default_branch_then_reads_the_file(
    tmp_path, monkeypatch
):
    """At post time no payload carries the default branch, so the fetch
    recovers it with one read-only lookup and then reads the file under
    the same 64 KiB bound the admission read uses. A missing file is the
    ordinary unconfigured repo (None); the lookup's own 404 propagates
    as the gap."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.ports import NotFoundError
    from atlas_reviewer.service_admit import MAX_ADMISSION_BYTES, REVIEW_MD

    calls: list[tuple[object, ...]] = []

    class _Client:
        def __init__(self, repo_json, file_result=b"config"):
            self.repo_json = repo_json
            self.file_result = file_result

        def get_repository(self, repo):
            calls.append(("repo", repo))
            if self.repo_json is None:
                raise NotFoundError("GitHub 404")
            return self.repo_json

        def get_file(self, repo, ref, path, max_bytes):
            calls.append(("file", repo, ref, path, max_bytes))
            if self.file_result is None:
                raise NotFoundError("GitHub 404")
            return self.file_result

    found = _Client({"default_branch": "trunk"})
    monkeypatch.setattr(service_module, "_read_client", lambda config, env: (found, ""))
    fetcher, reason = service_module._post_config_fetcher(_config(tmp_path), {})
    assert reason == ""
    assert fetcher("o/r") == b"config"
    assert calls == [
        ("repo", "o/r"),
        ("file", "o/r", "trunk", REVIEW_MD, MAX_ADMISSION_BYTES),
    ]

    # No file on the default branch: None, not an error.
    unconfigured = _Client({"default_branch": "trunk"}, None)
    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (unconfigured, "")
    )
    fetcher, _ = service_module._post_config_fetcher(_config(tmp_path), {})
    assert fetcher("o/r") is None

    # A lookup that 404s propagates: the caller records it as the gap.
    missing = _Client(None)
    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (missing, "")
    )
    fetcher, _ = service_module._post_config_fetcher(_config(tmp_path), {})
    with pytest.raises(NotFoundError):
        fetcher("o/r")


def test_the_post_config_source_fails_open_to_the_default_and_records_the_gap():
    """A fetch that fails or times out leaves the default standing -- the
    protective direction: a lost read can only make the post more
    complete, never less -- and the gap is on the telemetry. A no-file
    repo is the ordinary unconfigured case: the default, silently."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.repo_config import DEFAULT_POST_CONFIG
    from atlas_reviewer.telemetry import Telemetry

    telemetry = Telemetry(SystemClock())
    event = PrEvent("o/r", 7, "a" * 40)

    def broken(repo: str) -> bytes:
        raise RuntimeError("the fetch blew up")

    source = service_module._post_config_source(broken, event, telemetry)
    assert source() == DEFAULT_POST_CONFIG
    gaps = [event for event in telemetry.events if event.step == "post config"]
    assert len(gaps) == 1 and "RuntimeError" in gaps[0].error

    def no_file(repo: str) -> bytes | None:
        return None

    source = service_module._post_config_source(no_file, event, telemetry)
    assert source() == DEFAULT_POST_CONFIG
    assert len([e for e in telemetry.events if e.step == "post config"]) == 1


def test_the_post_config_source_parses_and_records_unusable_lines():
    import atlas_reviewer.service as service_module
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.telemetry import Telemetry

    telemetry = Telemetry(SystemClock())
    event = PrEvent("o/r", 7, "a" * 40)

    def configured(repo: str) -> bytes | None:
        return b"review_severity_floor: major\nreview_post_verbosity: terse\n"

    source = service_module._post_config_source(configured, event, telemetry)
    config = source()
    assert config.floor is Severity("major")
    # The unusable dial line fails open on its own key; the floor stands.
    assert config.verbosity == "full"
    assert len(config.notes) == 1 and "review_post_verbosity:" in config.notes[0]
    named = [event for event in telemetry.events if event.step == "post config"]
    assert len(named) == 1 and "review_post_verbosity:" in named[0].error


def test_the_post_config_source_survives_a_timeout(monkeypatch):
    """A read past its budget is the recorded gap and the default, and
    the source never raises into the post path."""
    import threading

    import atlas_reviewer.service as service_module
    from atlas_reviewer.repo_config import DEFAULT_POST_CONFIG
    from atlas_reviewer.telemetry import Telemetry

    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    telemetry = Telemetry(SystemClock())
    event = PrEvent("o/r", 7, "a" * 40)
    release = threading.Event()

    def slow(repo: str) -> bytes | None:
        release.wait(5)
        return b"review_severity_floor: major\n"

    source = service_module._post_config_source(slow, event, telemetry)
    assert source() == DEFAULT_POST_CONFIG
    release.set()
    gaps = [event for event in telemetry.events if event.step == "post config"]
    assert len(gaps) == 1 and "budget" in gaps[0].error


def test_the_wrapped_publisher_resolves_the_config_and_hands_the_source():
    """`_post_config_publisher` wraps the publisher so each post resolves
    the repo's post configuration lazily -- the source the poster reads
    after its own dedupe checks -- and passes everything through when
    there is no publisher or no fetcher."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.lens_contract import Severity
    from atlas_reviewer.repo_config import PostConfigRead

    seen: list[tuple[object, ...]] = []

    def publisher(event, report, source, stale_report=None):
        seen.append((event, report, source, stale_report))
        return False

    def fetcher(repo: str) -> bytes | None:
        return b"review_severity_floor: minor\n"

    wrapped = service_module._post_config_publisher(publisher, fetcher, None)
    assert wrapped is not None
    event = PrEvent("o/r", 7, "a" * 40)
    report = ReviewReport((), (), "", (), (), (), "COMMENT")
    wrapped(event, report)
    assert len(seen) == 1
    source = seen[0][2]
    config = source()
    assert config == PostConfigRead(Severity("minor"), "full", ())
    # No telemetry configured: the stale-thread report's log sink is
    # None, and the wrapper still hands the poster the slot (issue #889).
    assert seen[0][3] is None

    # No publisher, or no fetcher: pass-through, the same object.
    assert service_module._post_config_publisher(None, fetcher, None) is None
    assert service_module._post_config_publisher(publisher, None, None) is publisher


def test_serve_installs_the_post_config_wrapper_and_the_post_honors_it(
    tmp_path, monkeypatch
):
    """The r1 Minor's seam, driven end to end: `serve` wraps the
    publisher with the post-config source when a fetcher is configured,
    the worker posts through the wrapped publisher, and the real poster
    reads the source after its dedupe checks -- a below-floor
    preference-tier finding never reaches the body, the blocker does,
    and the floor key is named. Kills the mutant that deletes the
    wrapper's installation in `serve`."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.http import HttpResponse
    from atlas_reviewer.service_post import PostLedger, ReviewPoster

    class _ConfigClient:
        def get_repository(self, repo: str):
            return {"default_branch": "main"}

        def get_file(self, repo: str, ref: str, path: str, max_bytes: int) -> bytes:
            return b"review_severity_floor: major\n"

    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (_ConfigClient(), "")
    )

    findings = (
        (
            "**L1-F1** [blocker, defect, route: eng, introduced] `a.py:1` "
            "(reviewing-api-contract-safety): breaks callers"
        ),
        (
            "**L1-F2** [minor, defect, route: eng, introduced] `a.py:3` "
            "(checking-restraint): naming"
        ),
    )
    report = dataclass_replace(
        REPORT,
        findings=findings,
        coverage_complete=True,
        lenses_run=("tracing-correctness-and-invariants",),
    )

    class _GitHub:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, bytes | None]] = []
            self.reviews: list[dict[str, object]] = []

        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            self.calls.append((method, url, body))
            # The inline-comment reads this poster grew (issue #889) are
            # refused here, the way a token without those grants would
            # be: the poster degrades to the body-only post and the
            # counts below stay the review's alone.
            if method == "POST" and url.endswith("/graphql"):
                return HttpResponse(403, {}, b"")
            if method == "GET" and (
                url.endswith("/comments?per_page=100")
                or headers.get("Accept") == "application/vnd.github.diff"
            ):
                return HttpResponse(404, {}, b"")
            if method == "GET":
                return HttpResponse(200, {}, json.dumps(self.reviews).encode())
            payload = json.loads(body)
            self.reviews.append(
                {
                    "id": 9,
                    "body": payload["body"],
                    "commit_id": payload["commit_id"],
                    "user": {"login": "code-quality-atlas[bot]", "type": "Bot"},
                }
            )
            return HttpResponse(200, {}, b'{"id": 9}')

    class _Tokens:
        def token(self) -> str:
            return "ghs_test"

    github = _GitHub()
    poster = ReviewPoster(
        github,
        _Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
    )
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
    )
    board = Board(tmp_path / "queue.json")
    event = PrEvent(REPO, 7, SHA_A)
    board.enqueue(event)

    def serve_forever(self, poll_interval=0.5):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if github.reviews:
                return
            time.sleep(0.02)

    monkeypatch.setattr(service_module.ReviewServer, "serve_forever", serve_forever)
    assert (
        serve(
            config,
            {},
            runner=lambda _event, _cancel: ReviewRun(True, report),
            publisher=poster.post,
            post_config_fetcher=service_module._post_config_fetcher(config, {})[0],
            log=lambda line: None,
        )
        == 0
    )
    posts = [
        call for call in github.calls if call[0] == "POST" and "/reviews?" in call[1]
    ]
    assert len(posts) == 1
    body = json.loads(posts[0][2] or b"")["body"]
    assert "`review_severity_floor: major`" in body
    assert findings[0] in body
    assert findings[1] not in body
    assert "[1 below-floor finding(s) from preference-tier lenses" in body


def test_the_wrapped_publisher_hands_the_poster_a_post_config_read():
    """The wrapper's own contract at the composition seam: the lazy
    source it hands the poster parses the fetcher's bytes, so the poster
    never sees the raw file."""
    import atlas_reviewer.service as service_module
    from atlas_reviewer.repo_config import PostConfigRead

    seen: list[object] = []

    def publisher(event, report, source, stale_report=None):
        seen.append(source())
        return False

    def fetcher(repo: str) -> bytes | None:
        return b"review_post_verbosity: brief\n"

    wrapped = service_module._post_config_publisher(publisher, fetcher, None)
    assert wrapped is not None
    wrapped(PrEvent(REPO, 7, SHA_A), REPORT)
    assert seen == [PostConfigRead(None, "brief", ())]


# -------------------------------- the per-tenant daily bounds (S9, issue 767)


_BUDGET_DAY = date(2026, 11, 19)


def _spend(tmp_path, *, budget=Decimal("100.00"), cap=None):
    """`cap` is an installation-id-keyed dict, the test double for S10's
    installation store; None is the S9 production provider (no cap)."""
    caps = cap or {}
    return DailySpend(
        tmp_path,
        budget,
        cap_for=caps.get if cap is not None else no_installation_cap,
        today=lambda: _BUDGET_DAY,
    )


def test_a_repo_over_its_daily_budget_is_refused_at_admission(tmp_path):
    """The done-when: a repo over its daily budget is refused with the
    plain record -- the fixed reason label, the plain refusal text -- and
    the delivery is acknowledged and ignored, never queued."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    spend = _spend(tmp_path)
    spend.record(REPO, Decimal("100.0000"), 4)
    result = _deliver(config, board, _body(), telemetry=telemetry, spend=spend)
    assert result.status == 202
    assert result.detail == "ignored:daily-budget"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert skips and skips[0].fields["reason"] == "daily-budget"
    assert "skipped: daily budget reached" in skips[0].error


def test_a_repo_under_its_daily_budget_is_queued(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)
    spend.record(REPO, Decimal("99.9900"), 4)
    assert _deliver(config, board, _body(), spend=spend).body == b"queued\n"
    assert board.states() == ((SHA_A, JobState.QUEUED),)


def test_the_budget_check_runs_before_the_admission_read(tmp_path):
    """A repo over its budget costs no GitHub read: the delivery is
    refused before the default-branch REVIEW.md is fetched."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reads = []

    def reader(repo, branch):
        reads.append(repo)

    spend = _spend(tmp_path)
    spend.record(REPO, Decimal("100.0000"), 4)
    _deliver(config, board, _body(), admission_reader=reader, spend=spend)
    assert reads == []


def test_an_installation_over_its_daily_cap_is_refused_the_same_way(tmp_path):
    """The cap double (S10's store stands in): an installation over its
    admin's cap is refused with the cap's own plain record, and an
    installation with no cap is not refused by one that has one."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    spend = _spend(tmp_path, cap={"1234": Decimal("50.00")})
    spend.record(REPO, Decimal("50.0000"), 2)
    body = json.dumps(
        {
            "action": "opened",
            "installation": {"id": 1234},
            "repository": {"full_name": REPO},
            "pull_request": {
                "number": 7,
                "draft": False,
                "updated_at": "2026-11-12T20:00:00Z",
                "head": {"sha": SHA_A},
                "base": {"repo": {"full_name": REPO}},
            },
        }
    ).encode()
    result = _deliver(config, board, body, telemetry=telemetry, spend=spend)
    assert result.detail == "ignored:daily-budget"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert "skipped: installation daily cap reached" in skips[0].error
    # A different installation with no cap set: none applies.
    body_other = json.loads(body)
    body_other["installation"] = {"id": 5678}
    assert (
        _deliver(
            config,
            board,
            json.dumps(body_other).encode(),
            spend=spend,
        ).body
        == b"queued\n"
    )


def test_an_unset_cap_leaves_the_budget_the_only_bound(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)
    spend.record(REPO, Decimal("99.0000"), 1)
    assert _deliver(config, board, _body(), spend=spend).body == b"queued\n"


def test_an_unreadable_spend_file_refuses_and_names_the_gap(tmp_path):
    """Fail closed: a spend file the service cannot parse holds the
    budget until it is repaired, and the record names the ledger, not a
    spent budget, with the gap beside it (issue #1381)."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    path = spend_file(tmp_path, REPO, _BUDGET_DAY)
    path.parent.mkdir(parents=True)
    path.write_text("not a record\n", encoding="utf-8")
    result = _deliver(
        config, board, _body(), telemetry=telemetry, spend=_spend(tmp_path)
    )
    assert result.detail == "ignored:spend-ledger"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert "skipped: spend ledger unreadable" in skips[0].error
    assert "unreadable record" in skips[0].error


def test_a_queued_review_is_refused_again_at_preflight(tmp_path):
    """The re-check: a delivery admitted while the day had room is
    refused in the worker before the review starts, when the day's total
    was spent in between. The runner never runs, nothing is posted, and
    the record says plainly what refused it."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    spend = _spend(tmp_path)
    assert _deliver(config, board, _body(), spend=spend).body == b"queued\n"
    spend.record(REPO, Decimal("100.0000"), 4)
    ran = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry, spend=spend)
    assert worker.run_one() is True
    assert ran == []
    assert board.states() == ((SHA_A, JobState.FAILED),)
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert skips and skips[0].fields["reason"] == "daily-budget"
    assert "skipped: daily budget reached" in skips[0].error
    published = [e for e in telemetry.events if e.step == "review finished"]
    assert published == []


def test_a_settled_review_records_its_settled_bill_on_the_days_ledger(tmp_path):
    """The counting: the finished review's settled bill -- the child's
    own token-counts-times-price-table figure from the draft's cost line
    -- is appended to the day's file, and the next admission sees it. The
    finished draft's settled figure is the one recorded, not a stale
    progress record's partial and not the reservation that record holds."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)

    def runner(event, cancel):
        run = run_dir(tmp_path, event)
        run.mkdir(parents=True, exist_ok=True)
        (run / "events.jsonl").write_text(
            json.dumps(
                {
                    "seq": 1,
                    "phase": "progress",
                    "step": "lens settled",
                    "status": "ok",
                    "lens": "tracing",
                    "lenses_done": 1,
                    "lenses_total": 4,
                    "calls": 3,
                    "settled_usd": "1.10",
                    "committed_usd": "2.20",
                    "reservation_usd": "10",
                    "reading": "src/x.py",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        return ReviewRun(True, REPORT_COST)

    worker = _worker(board, runner, root=tmp_path, spend=spend)
    _deliver(config, board, _body(), spend=spend)
    assert worker.run_one() is True
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("3.40")
    # The committed spend governs the next admission: enough reviews at
    # the ceiling spend the day.
    spend.record(REPO, Decimal("99.9900"), 1)
    assert _deliver(config, board, _body(sha=SHA_B), spend=spend).detail == (
        "ignored:daily-budget"
    )


def test_a_failed_review_records_the_settled_bill_its_progress_recorded(tmp_path):
    """The progress record's committed figure still includes an in-flight
    reservation ($2.20). The ledger records the settled bill ($1.10).
    Kills the backfill that still books `committed_usd`."""
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)

    def runner(event, cancel):
        run = run_dir(tmp_path, event)
        run.mkdir(parents=True, exist_ok=True)
        (run / "events.jsonl").write_text(
            json.dumps(
                {
                    "seq": 1,
                    "phase": "progress",
                    "step": "lens settled",
                    "status": "ok",
                    "lens": "tracing",
                    "lenses_done": 1,
                    "lenses_total": 4,
                    "calls": 3,
                    "settled_usd": "1.10",
                    "committed_usd": "2.20",
                    "reservation_usd": "10",
                    "reading": "src/x.py",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        raise RuntimeError("runner blew up")

    worker = _worker(board, runner, root=tmp_path, spend=spend)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.10")


def test_refused_calls_add_nothing_to_the_daily_ledger(tmp_path):
    """Issue #797: a finished review whose calls were refused records the
    settled figure, $0, and not the reservation the cost line holds.
    Kills a parser that books the held amount, and one that adds held
    to settled."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)
    refused = dataclass_replace(
        REPORT_COST,
        cost_lines=("Model calls: 15; settled: $0; held at reservation: $24.90.",),
    )
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, refused),
        root=tmp_path,
        spend=spend,
    )
    _deliver(config, board, _body(), spend=spend)
    assert worker.run_one() is True
    assert spend.committed(REPO) == (Decimal(0), "")


def test_a_served_call_with_no_usage_counts_on_the_daily_ledger(tmp_path):
    """A 200 with no usage is settled at its reservation and held $0
    (what the one-shot and lens paths write). The ledger records that
    reservation. Kills a backfill that records $0 whenever settled
    equals the reservation, and one that subtracts a hold the record
    does not carry (round-1 review of #799)."""
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)

    def runner(event, cancel):
        run = run_dir(tmp_path, event)
        run.mkdir(parents=True, exist_ok=True)
        (run / "events.jsonl").write_text(
            json.dumps(
                {
                    "seq": 1,
                    "phase": "progress",
                    "step": "lens settled",
                    "status": "ok",
                    "lens": "tracing",
                    "lenses_done": 1,
                    "lenses_total": 4,
                    "calls": 1,
                    "settled_usd": "1.68",
                    "held_usd": "0",
                    "committed_usd": "1.68",
                    "reservation_usd": "25",
                    "reading": "src/x.py",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        raise RuntimeError("runner blew up")

    worker = _worker(board, runner, root=tmp_path, spend=spend)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    assert spend.committed(REPO) == (Decimal("1.68"), "")


def test_a_finished_review_logs_the_bill_apart_from_what_it_holds(tmp_path):
    """The cost event's committed_usd stays the ceiling (bill plus
    hold). billed_usd is what the ledger records, and the hold is not
    added to it. Kills writing the bill into committed_usd, and a
    parser that adds the hold to the ledger."""
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    spend = _spend(tmp_path)
    mixed = dataclass_replace(
        REPORT_COST,
        cost_lines=("Model calls: 4; settled: $1.10; held at reservation: $0.50.",),
    )
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, mixed),
        root=tmp_path,
        telemetry=telemetry,
        spend=spend,
    )
    _deliver(_config(tmp_path), board, _body(), spend=spend)
    assert worker.run_one() is True
    assert spend.committed(REPO) == (Decimal("1.10"), "")
    costs = [e for e in telemetry.events if e.step == "review cost"]
    assert costs[0].fields["billed_usd"] == "1.10"
    assert costs[0].fields["held_usd"] == "0.50"
    assert costs[0].fields["committed_usd"] == "1.60"


def test_a_crashed_review_of_only_held_reservations_adds_nothing(tmp_path):
    """A crash whose progress is all held reservations -- settled equal
    to held, the in-flight-inclusive committed figure beside them --
    records $0. Kills the backfill that still books `committed_usd`, and
    one that books `settled_usd` without subtracting held."""
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path)

    def runner(event, cancel):
        run = run_dir(tmp_path, event)
        run.mkdir(parents=True, exist_ok=True)
        (run / "events.jsonl").write_text(
            json.dumps(
                {
                    "seq": 1,
                    "phase": "progress",
                    "step": "lens settled",
                    "status": "ok",
                    "lens": "tracing",
                    "lenses_done": 1,
                    "lenses_total": 4,
                    "calls": 15,
                    "settled_usd": "24.90",
                    "held_usd": "24.90",
                    "committed_usd": "24.90",
                    "reservation_usd": "25",
                    "reading": "src/x.py",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        raise RuntimeError("runner blew up")

    worker = _worker(board, runner, root=tmp_path, spend=spend)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    assert spend.committed(REPO) == (Decimal(0), "")


def test_a_review_with_no_cost_figure_records_nothing(tmp_path):
    """The amount is never guessed: a review whose cost is in neither the
    draft nor a progress record records nothing, and the gap the cost
    event carries is where the miss stays visible."""
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    spend = _spend(tmp_path)

    def runner(event, cancel):
        raise RuntimeError("runner blew up")

    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry, spend=spend)
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert worker.run_one() is True
    assert spend.committed(REPO) == (Decimal(0), "")
    costs = [e for e in telemetry.events if e.step == "review cost"]
    assert costs and costs[0].fields["measured"] == "unknown"


def test_the_spend_records_survive_a_service_restart(tmp_path):
    """The total lives on the state volume: a DailySpend built fresh over
    the same state root -- what a restarted service constructs -- reads
    the spend the previous process recorded."""
    _spend(tmp_path).record(REPO, Decimal("40.0000"), 2)
    spend = DailySpend(
        tmp_path,
        Decimal("100.00"),
        today=lambda: _BUDGET_DAY,
    )
    assert spend.committed(REPO) == (Decimal("40.0000"), "")
    assert spend.refusal(REPO, "") == ("", "")
    spend.record(REPO, Decimal("60.0000"), 2)
    assert spend.refusal(REPO, "") == ("skipped: daily budget reached", "")


def test_config_from_env_parses_the_per_tenant_bounds(tmp_path):
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "ATLAS_SERVICE_PROVIDER": "offline",
    }
    config = config_from_env(env)
    assert config.repo_daily_budget_usd == Decimal("100.00")
    custom = {**env, "ATLAS_REPO_DAILY_BUDGET_USD": "40"}
    assert config_from_env(custom).repo_daily_budget_usd == Decimal(40)
    for bad in ("abc", "0", "-5"):
        with pytest.raises(ServiceError, match="ATLAS_REPO_DAILY_BUDGET_USD"):
            config_from_env({**env, "ATLAS_REPO_DAILY_BUDGET_USD": bad})
    # The child's clamp variable is validated at boot too.
    with pytest.raises(ServiceError, match="ATLAS_REPO_CEILING_MAX_USD"):
        config_from_env({**env, "ATLAS_REPO_CEILING_MAX_USD": "abc"})
    ok = config_from_env({**env, "ATLAS_REPO_CEILING_MAX_USD": "30"})
    assert ok.repo_daily_budget_usd == Decimal("100.00")


# ------------------------------------------------- the crash backfill (M1)


def _progress_record(committed: str, calls: int, seq: int = 2, source: str = "") -> str:
    fields: dict[str, object] = {
        "seq": seq,
        "phase": "progress",
        "step": "lens settled",
        "status": "ok",
        "lens": "tracing",
        "lenses_done": 1,
        "lenses_total": 4,
        "calls": calls,
        "settled_usd": "1.10",
        "committed_usd": committed,
        "reservation_usd": "10",
        "reading": "src/x.py",
    }
    if source:
        fields["source"] = source
    return json.dumps(fields)


def _run_start_record(attempt: int = 1) -> str:
    """One run's own first event: `seq` restarts at 1 per run, and the
    monotonic `start_s` differs per run, so two attempts' start lines
    never read the same."""
    return json.dumps(
        {
            "seq": 1,
            "phase": "review",
            "step": "review started",
            "status": "ok",
            "start_s": 100.0 * attempt,
            "duration_s": 0.0,
        }
    )


def _append_events(path: Path, *lines: str) -> None:
    """The way the real child writes: the telemetry sink opens the
    events file `O_APPEND` and appends; nothing truncates."""
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("".join(line + "\n" for line in lines))


def test_a_crashed_attempt_s_spend_is_backfilled_and_the_retry_s_is_added(tmp_path):
    """M1: a review whose process died before the worker could settle it
    never reached the settle-time spend recording. The retry's pre-runner
    pass reads the progress the crash left in the run directory and
    backfills the settled bill ($1.10) onto the day's ledger once -- not
    the committed figure ($2.20) that still includes an in-flight
    reservation -- before the retry appends its own run's events; the
    retry's own settled bill is then added on top."""
    path = tmp_path / "queue.json"
    board = Board(path)
    spend = _spend(tmp_path)
    # The crashed attempt: head A was claimed (left running) and wrote
    # progress before the process died.
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert board.claim() is not None
    run = run_dir(tmp_path, PrEvent(REPO, 7, SHA_A))
    run.mkdir(parents=True, exist_ok=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(attempt=1),
        _progress_record("2.20", 3),
    )
    # Restart: the reloaded board queues the crashed head again, and the
    # retry's child appends its own run's events to the same file.
    reloaded = Board(path)
    telemetry = Telemetry(SystemClock())
    ran = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        _append_events(
            run / "events.jsonl",
            _run_start_record(attempt=2),
            _progress_record("3.00", 4),
        )
        return ReviewRun(True, REPORT_COST)

    worker = _worker(reloaded, runner, root=tmp_path, telemetry=telemetry, spend=spend)
    assert worker.run_one() is True
    assert ran == [SHA_A]
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.10") + Decimal("3.40")
    backs = [e for e in telemetry.events if e.step == "crashed spend"]
    assert backs and backs[0].fields["measured"] == "backfilled"
    assert backs[0].fields["committed_usd"] == "2.20"
    assert backs[0].fields["billed_usd"] == "1.10"


def test_a_backfilled_crash_keeps_the_source_the_progress_named(tmp_path):
    """The crash backfill attributes the bill to the source the progress
    record named, and a record with no source writes no source field.
    Kills dropping the name on the way into the ledger."""
    from atlas_reviewer.service import _backfill_crashed_spend

    spend = _spend(tmp_path)
    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(),
        _progress_record("2.20", 3, source="subs-a"),
    )
    _backfill_crashed_spend(spend, tmp_path, event, Telemetry(SystemClock()))
    groups, gap = spend.by_source(REPO)
    assert gap == ""
    assert groups == (("subs-a", Decimal("1.10")),)
    bare = PrEvent(OTHER, 9, SHA_B)
    other = run_dir(tmp_path, bare)
    other.mkdir(parents=True)
    _append_events(
        other / "events.jsonl",
        _run_start_record(),
        _progress_record("2.20", 3),
    )
    _backfill_crashed_spend(spend, tmp_path, bare, Telemetry(SystemClock()))
    line = json.loads(spend.file(OTHER).read_text(encoding="utf-8").splitlines()[-1])
    assert "source" not in line
    assert spend.committed(OTHER) == (Decimal("1.10"), "")


def test_a_backfill_that_drops_a_bad_source_still_calls_the_bill_backfilled(
    tmp_path,
):
    """When the ledger refuses the source name, the bill is written
    without it and the record stays a backfill. Kills marking that bill
    as an unknown measurement."""
    from atlas_reviewer.budget import SourceNameError
    from atlas_reviewer.service import _backfill_crashed_spend

    class _RefuseNamed(DailySpend):
        def record_once(self, repo, amount_usd, calls, key, *, at=None, source=""):
            if source:
                raise SourceNameError("funding source")
            return super().record_once(
                repo, amount_usd, calls, key, at=at, source=source
            )

    spend = _RefuseNamed(
        tmp_path,
        Decimal("100.00"),
        cap_for=no_installation_cap,
        today=lambda: _BUDGET_DAY,
    )
    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(),
        _progress_record("2.20", 3, source="subs-a"),
    )
    telemetry = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert spend.committed(REPO) == (Decimal("1.10"), "")
    line = json.loads(spend.file(REPO).read_text(encoding="utf-8"))
    assert "source" not in line
    recorded = [item for item in telemetry.events if item.step == "crashed spend"]
    assert recorded[-1].fields["measured"] == "backfilled"
    assert "subs-a" in recorded[-1].error


def test_a_second_backfill_of_the_same_crash_adds_nothing(tmp_path):
    """The once is the ledger's own: the dedupe key is the evidence's
    content hash, so a recovery that runs twice against the same crashed
    attempt -- a failed queue save puts the head back -- appends nothing
    the second time."""
    from atlas_reviewer.service import _backfill_crashed_spend

    spend = _spend(tmp_path)
    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True, exist_ok=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(attempt=1),
        _progress_record("2.20", 3),
    )
    telemetry = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert spend.committed(REPO) == (Decimal("1.10"), "")
    backs = [e for e in telemetry.events if e.step == "crashed spend"]
    assert len(backs) == 2
    assert backs[0].fields["measured"] == "backfilled"
    assert backs[1].fields["measured"] == "already recorded"


def test_a_crash_with_no_progress_figure_records_nothing_and_names_the_gap(
    tmp_path,
):
    """A run directory left behind with no readable progress figure --
    the child died before its first progress record -- records nothing,
    and the gap is named on the recovery's telemetry rather than silent.
    An ordinary first run (no run directory at all) stays silent."""
    from atlas_reviewer.service import _backfill_crashed_spend

    spend = _spend(tmp_path)
    event = PrEvent(REPO, 7, SHA_A)
    run_dir(tmp_path, event).mkdir(parents=True, exist_ok=True)
    telemetry = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert spend.committed(REPO) == (Decimal(0), "")
    backs = [e for e in telemetry.events if e.step == "crashed spend"]
    assert backs and "no progress figure" in backs[0].error
    # No run directory: the ordinary first run -- no event, no note.
    quiet = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, PrEvent(REPO, 7, SHA_B), quiet)
    assert [e for e in quiet.events if e.step == "crashed spend"] == []


def test_a_queued_review_is_refused_at_preflight_by_the_installation_cap(tmp_path):
    """N3: the cap double is enforced at the preflight re-check too, not
    only at admission -- a delivery admitted under an unset-spent cap is
    refused in the worker when the cap is spent by the time it claims."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    spend = _spend(tmp_path, cap={"": Decimal("10.00")})
    assert _deliver(config, board, _body(), spend=spend).body == b"queued\n"
    spend.record(REPO, Decimal("10.0000"), 4)
    ran = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, root=tmp_path, telemetry=telemetry, spend=spend)
    assert worker.run_one() is True
    assert ran == []
    assert board.states() == ((SHA_A, JobState.FAILED),)
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert "skipped: installation daily cap reached" in skips[0].error


def test_a_boolean_installation_id_is_not_an_installation_id(tmp_path):
    """N2: the payload's installation id is read only when it is a real
    integer -- a boolean is not one -- so a cap keyed on its string form
    is never consulted."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    spend = _spend(tmp_path, cap={"True": Decimal("0.01")})
    spend.record(REPO, Decimal("0.0100"), 1)
    body = json.dumps(
        {
            "action": "opened",
            "installation": {"id": True},
            "repository": {"full_name": REPO},
            "pull_request": {
                "number": 7,
                "draft": False,
                "updated_at": "2026-11-12T20:00:00Z",
                "head": {"sha": SHA_A},
                "base": {"repo": {"full_name": REPO}},
            },
        }
    ).encode()
    assert _deliver(config, board, body, spend=spend).body == b"queued\n"


def test_a_progress_less_retry_does_not_re_backfill_the_stale_tail(tmp_path):
    """M-R2-1: the events file is append-only across a head's attempts,
    so a retry that appends its startup events and dies before its first
    progress record leaves the previous attempt's figure as the file's
    newest progress line. The backfill keys on the crashed attempt's own
    span -- its run-start line plus its progress records -- so the stale
    tail is not that attempt's figure and records nothing: one crashed
    attempt's spend lands exactly once, however many progress-less
    retries follow."""
    from atlas_reviewer.service import _backfill_crashed_spend

    spend = _spend(tmp_path)
    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True, exist_ok=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(attempt=1),
        _progress_record("2.20", 3),
    )
    telemetry = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert spend.committed(REPO) == (Decimal("1.10"), "")
    # Two further attempts append their startup events and die
    # progress-less; neither re-arms the backfill on the stale tail.
    for attempt in (2, 3):
        _append_events(run / "events.jsonl", _run_start_record(attempt=attempt))
        _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert spend.committed(REPO) == (Decimal("1.10"), "")
    backs = [e for e in telemetry.events if e.step == "crashed spend"]
    assert len(backs) == 3
    assert backs[0].fields["measured"] == "backfilled"
    assert "no progress figure" in backs[1].error
    assert "no progress figure" in backs[2].error


def test_a_retry_s_identical_looking_progress_is_still_its_own(tmp_path):
    """The dedupe is attempt-scoped, not figure-scoped: a second attempt
    whose progress record is byte-identical to the first attempt's --
    `seq` restarts per run, so the fields can repeat exactly -- is a
    different attempt's spend, keyed by its own run-start line, and is
    recorded rather than deduplicated away."""
    from atlas_reviewer.service import _backfill_crashed_spend

    spend = _spend(tmp_path)
    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True, exist_ok=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(attempt=1),
        _progress_record("2.20", 3),
    )
    telemetry = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert spend.committed(REPO) == (Decimal("1.10"), "")
    # The second attempt dies after writing a byte-identical progress
    # record: a different attempt, a different key, its own record.
    # Each records its settled bill ($1.10), not the committed figure
    # ($2.20) that still includes an in-flight reservation.
    _append_events(
        run / "events.jsonl",
        _run_start_record(attempt=2),
        _progress_record("2.20", 3),
    )
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("2.20")


# ------------------------------- the installation store path (S10, part A)

_TENANT_KEY = "sk-tenant-fixture-not-a-real-key"
_INSTALLATION = 12345


def _installation_store(tmp_path: Path):
    from cryptography.fernet import Fernet

    from atlas_reviewer.installation_store import InstallationStore

    env = {"ATLAS_INSTALLATION_STORE_KEY": Fernet.generate_key().decode("ascii")}
    return InstallationStore.open(tmp_path, env)


def _installation_body(action="deleted", installation=_INSTALLATION):
    return json.dumps({"action": action, "installation": {"id": installation}}).encode()


def test_an_installation_deleted_delivery_deletes_the_stored_state(tmp_path):
    """The uninstall rule (D81 §7 decision 8): the webhook deletes the
    installation's stored state -- credentials, cap and consent."""

    store = _installation_store(tmp_path)
    store.record_consent(str(_INSTALLATION))
    store.store_credentials(
        str(_INSTALLATION),
        "https://models.example.invalid/api/v1",
        _TENANT_KEY,
        "openai/gpt-4o",
    )
    store.set_cap(str(_INSTALLATION), Decimal("8.00"))
    store.record_consent(str(_INSTALLATION))
    result = _deliver(
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        _installation_body(),
        event="installation",
        installations=store,
    )
    assert result.status == 200
    assert store.load(str(_INSTALLATION)) is None


@pytest.mark.parametrize(
    ("event", "action"),
    [
        ("installation", "created"),
        ("installation", "suspend"),
        ("installation", "unsuspend"),
        ("installation", "new_permissions_accepted"),
        ("installation", None),
        ("installation_repositories", "deleted"),
    ],
)
def test_only_an_uninstall_deletes_the_stored_state(tmp_path, event, action):
    """Issue #1408: matching the `installation` event alone would delete a
    live installation's key on every other action GitHub sends with it."""
    store = _installation_store(tmp_path)
    store.set_cap(str(_INSTALLATION), Decimal("8.00"))
    result = _deliver(
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        _installation_body(action=action),
        event=event,
        installations=store,
    )
    assert result.status == 202
    assert store.load(str(_INSTALLATION)) is not None


def test_an_installation_deleted_delivery_without_an_id_is_ignored_and_named(
    tmp_path,
):
    from atlas_reviewer.telemetry import Telemetry

    store = _installation_store(tmp_path)
    telemetry = Telemetry(SystemClock())
    result = _deliver(
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        _installation_body(installation=None),
        event="installation",
        telemetry=telemetry,
        installations=store,
    )
    assert result.status == 202
    assert result.detail == "ignored:shape"
    events = [e for e in telemetry.events if e.step == "installation deleted"]
    assert events and events[0].fields.get("reason") == "no-installation-id"


def test_an_installation_deleted_delivery_on_a_broken_store_answers_500(
    tmp_path,
):
    """A store the service cannot read right now must not swallow the
    deletion: the 500 is what the intake inbox retries, and the gap is on
    the telemetry."""
    # A record on disk with no key configured: the broken store.
    from atlas_reviewer.installation_store import InstallationStore, store_root
    from atlas_reviewer.ledger import make_private_dirs
    from atlas_reviewer.telemetry import Telemetry

    make_private_dirs(store_root(tmp_path))
    (store_root(tmp_path) / f"{_INSTALLATION}.json").write_text("{}", encoding="utf-8")
    store = InstallationStore.open(tmp_path, {})
    assert store.broken_reason
    telemetry = Telemetry(SystemClock())
    result = _deliver(
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        _installation_body(),
        event="installation",
        telemetry=telemetry,
        installations=store,
    )
    assert result.status == 500
    events = [e for e in telemetry.events if e.step == "installation deleted"]
    assert events and events[0].status == "error"


def test_an_installation_deleted_delivery_on_an_unconfigured_store_answers_ok(
    tmp_path,
):
    """The unconfigured store never stored anything, so the deletion is
    already true and the answer is 200."""
    from atlas_reviewer.installation_store import InstallationStore

    store = InstallationStore.open(tmp_path, {})
    result = _deliver(
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        _installation_body(),
        event="installation",
        installations=store,
    )
    assert result.status == 200
    assert result.detail == "deleted:none-stored"


def test_a_pull_request_delivery_is_unaffected_by_the_store(tmp_path):
    store = _installation_store(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(_config(tmp_path), board, _body(), installations=store)
    assert result.status == 202
    assert result.detail == "queued"


def test_the_tenant_resolver_answers_none_without_credentials(tmp_path):
    from atlas_reviewer.service import _tenant_credentials_source

    store = _installation_store(tmp_path)
    source = _tenant_credentials_source(
        store, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    assert source() is None


def test_the_tenant_resolver_answers_the_stored_credentials_with_consent(tmp_path):
    from atlas_reviewer.service import _tenant_credentials_source

    store = _installation_store(tmp_path)
    store.record_consent(str(_INSTALLATION))
    store.store_credentials(
        str(_INSTALLATION),
        "https://models.example.invalid/api/v1",
        _TENANT_KEY,
        "openai/gpt-4o",
    )
    store.record_consent(str(_INSTALLATION))
    source = _tenant_credentials_source(
        store, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    credentials = source()
    assert credentials is not None
    assert credentials.key == _TENANT_KEY
    assert credentials.model == "openai/gpt-4o"


def test_the_tenant_resolver_refuses_credentials_without_consent(tmp_path):
    from atlas_reviewer.installation_store import ConsentNotAcknowledgedError
    from atlas_reviewer.service import _tenant_credentials_source

    store = _installation_store(tmp_path)
    # A credentials-without-consent record cannot be built through the
    # store's own API any more -- the commit refuses it -- so the
    # record is written through the store's document shape directly,
    # the way an old record from before the rule would look.
    from atlas_reviewer.installation_store import InstallationRecord

    store._write_record(
        str(_INSTALLATION),
        lambda _current: InstallationRecord(
            str(_INSTALLATION),
            "https://models.example.invalid/api/v1",
            _TENANT_KEY,
            "openai/gpt-4o",
            None,
            None,
            datetime.now(UTC),
        ),
    )
    source = _tenant_credentials_source(
        store, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    with pytest.raises(ConsentNotAcknowledgedError) as exc:
        source()
    assert "consent" in str(exc.value)


def test_the_tenant_resolver_fails_closed_on_a_broken_store(tmp_path):
    from atlas_reviewer.installation_store import (
        InstallationStore,
        InstallationStoreError,
        store_root,
    )
    from atlas_reviewer.ledger import make_private_dirs
    from atlas_reviewer.service import _tenant_credentials_source

    make_private_dirs(store_root(tmp_path))
    (store_root(tmp_path) / f"{_INSTALLATION}.json").write_text("{}", encoding="utf-8")
    store = InstallationStore.open(tmp_path, {})
    source = _tenant_credentials_source(
        store, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    with pytest.raises(InstallationStoreError):
        source()


def test_a_broken_store_refuses_a_delivery_at_admission(tmp_path):
    """The cap check rides the admission: a store that cannot be read is
    an unknown cap, so the delivery is refused there, with the store's
    own label, and nothing reads like a clean review."""
    from atlas_reviewer.budget import DailySpend
    from atlas_reviewer.installation_store import (
        InstallationStore,
        store_root,
    )
    from atlas_reviewer.ledger import make_private_dirs

    make_private_dirs(store_root(tmp_path))
    (store_root(tmp_path) / f"{_INSTALLATION}.json").write_text("{}", encoding="utf-8")
    store = InstallationStore.open(tmp_path, {})
    assert store.broken_reason
    spend = DailySpend(tmp_path, Decimal("100.00"), cap_for=store.installation_cap())
    result = _deliver(
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        _body(),
        spend=spend,
    )
    assert result.status == 202
    assert result.detail == "ignored:installation-store"


def test_the_serve_log_scrubs_the_store_key(tmp_path):
    """The store key is a service secret: it is in the parent env only,
    and the log scrubber covers it like the other credentials."""
    from cryptography.fernet import Fernet

    import atlas_reviewer.service as service_mod

    key = Fernet.generate_key().decode("ascii")
    scrubbed = service_mod._service_secrets(
        _config(tmp_path), {"ATLAS_INSTALLATION_STORE_KEY": key}
    )
    assert key in scrubbed


def test_the_parent_record_loses_a_child_stderr_tenant_key(tmp_path, monkeypatch):
    """The Major-1 pin (r1 review of #776): the child's stderr tail lands
    in the `review failed` record, and the parent's redaction must lose
    the tenant key from it even though the key is not in the parent
    env -- the run registers it with the shared holder before the child
    starts, and the fake child here writes the key unscrubbed."""
    import atlas_reviewer.service as service_mod
    from atlas_reviewer.installation_store import InstallationStore
    from atlas_reviewer.service_run import RunConfig, RunSecrets, make_runner

    tenant_key = "sk-tenant-fixture-not-a-real-key"
    env = {
        "ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION),
        "ATLAS_INSTALLATION_STORE_KEY": Fernet.generate_key().decode("ascii"),
        "PATH": "/usr/bin",
    }
    store = InstallationStore.open(tmp_path, env)
    store.record_consent(str(_INSTALLATION))
    store.store_credentials(
        str(_INSTALLATION),
        "https://models.example.invalid/api/v1",
        tenant_key,
        "openai/gpt-4o",
    )

    class _Proc:
        def __init__(self) -> None:
            self._polls = 0

        def poll(self):
            self._polls += 1
            if self._polls > 1:
                return 3
            return None

        def send_signal(self, _sig):
            return None

        def wait(self, timeout=None):
            return 3

        def kill(self):
            return None

    def fake_popen(argv, env, stdout, stderr):
        stderr.write(
            "Traceback (most recent call last): the tenant endpoint served "
            f"'{tenant_key}', not 'openai/gpt-4o'\n".encode()
        )
        stderr.flush()
        return _Proc()

    holder = RunSecrets()
    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        env,
        popen=fake_popen,
        read_token=lambda _env, _event: ("ghs_readonly", ""),
        tenant_source=service_mod._tenant_credentials_source(store, env),
        tenant_secrets=holder,
    )
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))

    def serve_forever(self, poll_interval=0.5):
        path = tmp_path / "service.jsonl"
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if path.is_file() and "review failed" in path.read_text(encoding="utf-8"):
                return
            time.sleep(0.02)

    monkeypatch.setattr(service_mod.ReviewServer, "serve_forever", serve_forever)
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
    )
    assert (
        serve(config, env, runner=runner, log=lambda line: None, run_secrets=holder)
        == 0
    )
    text = (tmp_path / "service.jsonl").read_text(encoding="utf-8")
    assert "review failed" in text
    assert tenant_key not in text
    assert "[REDACTED" in text


def test_the_sweep_boot_log_names_the_skipped_strays(tmp_path):
    """The Minor-2 pin at the boot level: the sweep's log names both the
    records it deleted and the non-record entries it skipped, and the
    sweep still runs past them."""
    from atlas_reviewer.installation_store import InstallationRecord, store_root
    from atlas_reviewer.service import _retention_sweep

    store = _installation_store(tmp_path)
    store.record_consent(str(_INSTALLATION))
    record = store.store_credentials(
        str(_INSTALLATION),
        "https://models.example.invalid/api/v1",
        _TENANT_KEY,
        "openai/gpt-4o",
    )

    store._write_record(
        str(_INSTALLATION),
        lambda _current: InstallationRecord(
            record.installation_id,
            record.base_url,
            record.key,
            record.model,
            None,
            None,
            record.updated_at - timedelta(days=31),
        ),
    )
    (store_root(tmp_path) / f"{_INSTALLATION}.json.writing").write_text(
        "{torn", encoding="utf-8"
    )
    config = dataclass_replace(_config(tmp_path), installation_retention_days=30)
    lines: list[str] = []
    _retention_sweep(
        store, config, lines.append, _uninstall_check(_AppApi({"/app": 200}))
    )
    assert any("deleted 1 record(s)" in line for line in lines)
    assert any("skipped 1 non-record file(s)" in line for line in lines)
    assert store.load(str(_INSTALLATION)) is None


class _AppApi:
    """GitHub's `/app` routes: a status per path, 404 for any other
    installation, or an exception to raise."""

    def __init__(self, answers, app_id=77):
        self.answers = answers
        self.app_id = app_id
        self.asked: list[str] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        assert method == "GET" and headers["Authorization"] == "Bearer app-jwt"
        path = url.removeprefix("https://api.github.com")
        self.asked.append(path)
        answer = self.answers.get(path, 404)
        if isinstance(answer, Exception):
            raise answer
        return HttpResponse(answer, {}, json.dumps({"id": self.app_id}).encode())


def _uninstall_check(api):
    from atlas_reviewer.uninstall_check import UninstallCheck

    return UninstallCheck(api, lambda: "app-jwt", "77")


def _month_old_store(tmp_path):
    """A tenant's record last saved 31 days ago."""
    store = _installation_store(tmp_path)
    clock = store.clock
    store.clock = lambda: clock() - timedelta(days=31)
    store.record_consent(str(_INSTALLATION))
    store.store_credentials(
        str(_INSTALLATION),
        "https://models.example.invalid/api/v1",
        _TENANT_KEY,
        "openai/gpt-4o",
    )
    store.clock = clock
    return store


_INSTALLATION_PATH = f"/app/installations/{_INSTALLATION}"


def test_the_sweep_asks_github_before_it_deletes_a_record(tmp_path):
    """Issue #1407: 404 for the installation, from the App GitHub
    confirmed, is what deletes; a live installation keeps its record."""
    from atlas_reviewer.service import _retention_sweep

    store = _month_old_store(tmp_path)
    config = dataclass_replace(_config(tmp_path), installation_retention_days=30)
    lines: list[str] = []
    installed = _AppApi({"/app": 200, _INSTALLATION_PATH: 200})
    _retention_sweep(store, config, lines.append, _uninstall_check(installed))
    assert installed.asked == ["/app", _INSTALLATION_PATH]
    assert store.load(str(_INSTALLATION)) is not None
    assert lines == []

    gone = _AppApi({"/app": 200, _INSTALLATION_PATH: 404})
    _retention_sweep(store, config, lines.append, _uninstall_check(gone))
    assert store.load(str(_INSTALLATION)) is None
    assert len(lines) == 1 and "deleted 1 record(s)" in lines[0]


@pytest.mark.parametrize(
    ("api", "reason"),
    [
        (_AppApi({"/app": 200, _INSTALLATION_PATH: 500}), "HTTP 500"),
        (
            _AppApi({"/app": 200, _INSTALLATION_PATH: BoundaryError("timed out")}),
            "could not be asked",
        ),
        (
            _AppApi({"/app": 200, _INSTALLATION_PATH: BadStatusLine("garbage")}),
            "could not be asked (BadStatusLine)",
        ),
        (_AppApi({"/app": IncompleteRead(b"")}), "could not be asked"),
        (_AppApi({"/app": 401}), "HTTP 401 for the App itself"),
        (_AppApi({"/app": BoundaryError("timed out")}), "could not be asked"),
        # The credentials work, for some other App: its 404 says nothing.
        (_AppApi({"/app": 200}, app_id=78), "did not confirm the configured App"),
        (None, "no usable App credentials"),
    ],
    ids=[
        "500",
        "timeout",
        "garbled",
        "app cut",
        "app 401",
        "app timeout",
        "another app",
        "no credentials",
    ],
)
def test_the_sweep_keeps_a_record_when_github_cannot_tell(tmp_path, api, reason):
    from atlas_reviewer.service import _retention_sweep

    store = _month_old_store(tmp_path)
    config = dataclass_replace(_config(tmp_path), installation_retention_days=30)
    lines: list[str] = []
    check = None if api is None else _uninstall_check(api)
    _retention_sweep(store, config, lines.append, check)
    record = store.load(str(_INSTALLATION))
    assert record is not None and record.key == _TENANT_KEY
    assert len(lines) == 1
    assert "kept 1 record(s)" in lines[0] and reason in lines[0]
    for value in (_TENANT_KEY, "models.example.invalid", str(_INSTALLATION)):
        assert value not in lines[0]


def test_one_unanswered_question_ends_the_asking():
    """A GitHub that does not answer costs one timeout, not one per
    record."""
    api = _AppApi({"/app": 200, "/app/installations/1": BoundaryError("timed out")})
    check = _uninstall_check(api)
    assert check("1") is None
    assert check("2") is None
    assert api.asked == ["/app", "/app/installations/1"]


def test_the_uninstall_check_needs_the_app_credentials():
    from atlas_reviewer.service import _uninstall_check as from_env

    assert from_env({}) is None
    assert from_env({"ATLAS_GITHUB_APP_ID": "77"}) is None
    assert (
        from_env({"ATLAS_GITHUB_APP_ID": "77", APP_KEY_ENV: "not-a-real-key"})
        is not None
    )


def test_the_boot_sweep_is_given_the_uninstall_check(tmp_path, monkeypatch):
    """The wiring from `main` to the sweep: with it dropped, the boot
    would keep every record and never catch a missed uninstall."""
    import atlas_reviewer.service as service_mod

    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "ATLAS_GITHUB_APP_ID": "77",
        "ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION),
        "ATLAS_GITHUB_APP_SLUG": "atlas-test",
        APP_KEY_ENV: "not-a-real-key",
        "ATLAS_INSTALLATION_STORE_KEY": Fernet.generate_key().decode("ascii"),
    }
    check = _uninstall_check(_AppApi({}))
    served: dict[str, object] = {}
    with monkeypatch.context() as patched:
        patched.setattr(service_mod, "_uninstall_check", lambda given: check)
        patched.setattr(
            service_mod, "serve", lambda config, env, **kwargs: served.update(kwargs)
        )
        main(env=env)
    assert served["uninstall_check"] is check

    # The sweep must not hold up the start: GitHub can take seconds for each
    # record, so this one ends only once the service is serving.
    serving, swept = threading.Event(), threading.Event()
    given: list[object] = []

    def slow_sweep(store, config, log, check=None):
        given.append((check, serving.wait(5)))
        swept.set()

    def serve_forever(self):
        serving.set()
        assert swept.wait(5)

    monkeypatch.setattr(service_mod, "_retention_sweep", slow_sweep)
    monkeypatch.setattr(ReviewServer, "serve_forever", serve_forever)
    config = dataclass_replace(config_from_env(env), host="127.0.0.1", port=0)
    assert serve(config, env, log=lambda line: None, uninstall_check=check) == 0
    assert given == [(check, True)]


def test_a_sweep_that_breaks_is_named_without_a_stored_value(tmp_path):
    """It runs on its own thread, where an error would only reach stderr."""
    from atlas_reviewer.service import _retention_sweep

    store = _month_old_store(tmp_path)
    config = dataclass_replace(_config(tmp_path), installation_retention_days=30)
    lines: list[str] = []

    def broken(_ident):
        raise ValueError(_TENANT_KEY)

    _retention_sweep(store, config, lines.append, broken)
    assert lines == [
        "atlas-reviewer: the installation retention sweep failed: ValueError"
    ]
    assert store.load(str(_INSTALLATION)) is not None


def test_the_service_names_its_installation_on_the_ledger(tmp_path, monkeypatch):
    """Issue #1380: the cap adds up the lines of one installation, so the
    service's own ledger must name the one it reviews for."""
    given: list[DailySpend] = []
    real_init = Worker.__init__

    def init(self, *args, **kwargs):
        given.append(kwargs["spend"])
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(Worker, "__init__", init)
    monkeypatch.setattr(ReviewServer, "serve_forever", lambda self: None)
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION),
    }
    config = dataclass_replace(config_from_env(env), host="127.0.0.1", port=0)
    assert serve(config, env, log=lambda line: None) == 0
    assert [spend.installation for spend in given] == [str(_INSTALLATION)]


def test_the_worker_runs_on_the_source_chosen_at_claim_time(tmp_path):
    """The runner sees the chosen source, and the context is clear again
    after the review. Kills a worker that probes and then forgets to hand
    the choice to the child."""
    from atlas_reviewer.funding import (
        FundingSelector,
        active_choice,
        load_funding_sources,
    )
    from atlas_reviewer.pricing import KeyStatus

    document = json.dumps(
        [
            {
                "name": "subs-a",
                "key_env": "ATLAS_FUNDING_SUBS_A",
                "providers": ["anthropic"],
                "require_zdr": False,
                "model_filter": "*",
                "key_ceiling_usd": "195",
                "byok": True,
            }
        ]
    )
    env = {
        "ATLAS_FUNDING_SOURCES": document,
        "ATLAS_FUNDING_SUBS_A": "sk-or-v1-subs-a",
    }
    sources = load_funding_sources(env)
    assert sources is not None
    selector = FundingSelector(
        sources,
        env,
        lambda key: KeyStatus(Decimal(50), Decimal(40), Decimal(0), True),
        "anthropic/claude-sonnet-5.5",
    )
    seen: list[object] = []

    def runner(event, cancel):
        seen.append(active_choice.get())
        return ReviewRun(True, REPORT)

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    assert _worker(board, runner, root=tmp_path, funding=selector).run_one() is True
    choice = seen[0]
    assert choice is not None
    assert choice.name == "subs-a"  # type: ignore[attr-defined]
    assert choice.key == "sk-or-v1-subs-a"  # type: ignore[attr-defined]
    assert active_choice.get() is None


def test_a_tenant_claim_does_not_probe_the_operator_list(tmp_path):
    """A tenant run never reads the operator source list. Kills a worker
    that selects an operator source and then also runs the tenant path."""
    from atlas_reviewer.funding import (
        FundingSelector,
        active_choice,
        load_funding_sources,
    )

    document = json.dumps(
        [
            {
                "name": "subs-a",
                "key_env": "ATLAS_FUNDING_SUBS_A",
                "providers": ["anthropic"],
                "require_zdr": False,
                "model_filter": "*",
                "key_ceiling_usd": "195",
                "byok": True,
            }
        ]
    )
    env = {
        "ATLAS_FUNDING_SOURCES": document,
        "ATLAS_FUNDING_SUBS_A": "sk-or-v1-subs-a",
    }
    sources = load_funding_sources(env)
    assert sources is not None

    def probe(key):
        raise AssertionError(f"a tenant claim probed {key}")

    seen: list[object] = []

    def runner(event, cancel):
        seen.append(active_choice.get())
        return ReviewRun(True, REPORT)

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board,
        runner,
        root=tmp_path,
        funding=FundingSelector(sources, env, probe, "anthropic/claude-sonnet-5.5"),
        tenant_active=lambda: True,
    )
    assert worker.run_one() is True
    assert seen == [None]


def test_every_source_refused_posts_the_error_and_does_not_start_a_child(tmp_path):
    """No source has credit, so the D92 error is posted and the runner
    never starts. The post names the source and its cause. Kills starting
    a child on a dry list, failing the job with no post, and posting only
    the bare cause."""
    from atlas_reviewer.funding import FundingSelector, load_funding_sources
    from atlas_reviewer.pricing import KeyStatus

    document = json.dumps(
        [
            {
                "name": "subs-a",
                "key_env": "ATLAS_FUNDING_SUBS_A",
                "providers": ["anthropic"],
                "require_zdr": False,
                "model_filter": "*",
                "key_ceiling_usd": "195",
                "byok": True,
            }
        ]
    )
    env = {
        "ATLAS_FUNDING_SOURCES": document,
        "ATLAS_FUNDING_SUBS_A": "sk-or-v1-subs-a",
    }
    sources = load_funding_sources(env)
    assert sources is not None
    posted: list[str] = []
    started: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    def runner(event, cancel):
        started.append("child")
        return ReviewRun(True, REPORT)

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board,
        runner,
        publisher=publisher,
        root=tmp_path,
        funding=FundingSelector(
            sources,
            env,
            lambda key: KeyStatus(Decimal(10), Decimal(0), Decimal(10), True),
            "anthropic/claude-sonnet-5.5",
        ),
    )
    assert worker.run_one() is True
    assert posted == ["no funding source is available: subs-a: model key out of credit"]
    assert "sk-or" not in posted[0]
    assert started == []
    assert board.states() == ((SHA_A, JobState.DONE),)


def test_an_unreadable_installation_store_does_not_select_an_operator_source(
    tmp_path,
):
    """A store the parent cannot read fails the review. It does not fall
    through to the operator list. Kills that fallback: the probe and the
    runner record calls instead of raising, because the worker's broad
    ``except Exception`` would swallow an AssertionError and still fail
    the job."""
    from atlas_reviewer.funding import FundingSelector, load_funding_sources
    from atlas_reviewer.installation_store import InstallationStoreError
    from atlas_reviewer.pricing import KeyStatus

    document = json.dumps(
        [
            {
                "name": "subs-a",
                "key_env": "ATLAS_FUNDING_SUBS_A",
                "providers": ["anthropic"],
                "require_zdr": False,
                "model_filter": "*",
                "key_ceiling_usd": "195",
                "byok": True,
            }
        ]
    )
    env = {
        "ATLAS_FUNDING_SOURCES": document,
        "ATLAS_FUNDING_SUBS_A": "sk-or-v1-subs-a",
    }
    sources = load_funding_sources(env)
    assert sources is not None
    probed: list[str] = []
    started: list[str] = []

    def probe(key):
        probed.append(key)
        return KeyStatus(Decimal(10), Decimal(10), Decimal(0), True)

    def runner(event, cancel):
        started.append("child")
        return ReviewRun(True, REPORT)

    def tenant_active():
        raise InstallationStoreError("the installation record did not decrypt")

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board,
        runner,
        root=tmp_path,
        funding=FundingSelector(sources, env, probe, "anthropic/claude-sonnet-5.5"),
        tenant_active=tenant_active,
    )
    assert worker.run_one() is True
    assert probed == []
    assert started == []
    assert board.states() == ((SHA_A, JobState.FAILED),)


def _two_sources(
    *,
    subs_a: str = "sk-or-v1-subs-a",
    subs_b: str = "sk-or-v1-subs-b",
) -> tuple[object, dict[str, str]]:
    from atlas_reviewer.funding import load_funding_sources

    document = json.dumps(
        [
            {
                "name": name,
                "key_env": f"ATLAS_FUNDING_{name.upper().replace('-', '_')}",
                "providers": ["anthropic"],
                "require_zdr": False,
                "model_filter": "*",
                "key_ceiling_usd": "195",
                "byok": True,
            }
            for name in ("subs-a", "subs-b")
        ]
    )
    env = {
        "ATLAS_FUNDING_SOURCES": document,
        "ATLAS_FUNDING_SUBS_A": subs_a,
        "ATLAS_FUNDING_SUBS_B": subs_b,
    }
    sources = load_funding_sources(env)
    assert sources is not None
    return sources, env


def test_an_unrecognized_review_error_stays_out_of_the_log(tmp_path):
    """A draft whose review_error is a key fails the review. The
    review-failed record names the field's type and length, and the
    key is absent. Kills logging the unrecognized text."""
    from atlas_reviewer.service_run import MODE_AGENTIC, RunConfig, make_runner

    key = "sk-or-v1-secretsecret"
    draft = (
        "<!-- atlas-review-status: "
        + json.dumps(
            {
                "coverage_complete": False,
                "mode": "agentic",
                "review_error": key,
            }
        )
        + " -->\n"
    )

    class _Proc:
        def __init__(self, code: int) -> None:
            self._code = code
            self._polls = 0

        def poll(self):
            self._polls += 1
            return self._code if self._polls > 1 else None

        def send_signal(self, signum):
            return None

        def kill(self):
            return None

        def wait(self, timeout=None):
            return self._code

    def popen(argv, env, stdout, stderr):
        Path(argv[argv.index("--out") + 1]).write_text(draft, encoding="utf-8")
        return _Proc(0)

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    runner = make_runner(
        RunConfig("offline", False, tmp_path, MODE_AGENTIC), {}, popen=popen
    )
    worker = _worker(board, runner, root=tmp_path)
    assert worker.run_one() is True
    failed = [
        event for event in worker._telemetry.events if event.step == "review failed"
    ]
    assert len(failed) == 1
    assert key not in failed[0].error
    assert "sk-or" not in failed[0].error
    assert "not a cause this service knows" in failed[0].error
    assert f"length {len(key)}" in failed[0].error
    assert board.states() == ((SHA_A, JobState.FAILED),)


def test_a_probe_failure_fails_the_review_and_names_each_source(tmp_path):
    """Every probe fails, so the job fails, nothing is posted, and the
    error names each source and the probe failure. The sources stay
    eligible: a probe failure does not mark one unavailable, so the next
    claim can try it, and a post would say the sources are exhausted
    when they are not. Kills posting a D92 cause for a transient probe
    error, starting a child anyway, and collapsing every skip into one
    unattributed string."""
    from atlas_reviewer.funding import FundingSelector
    from atlas_reviewer.ports import BoundaryError

    sources, env = _two_sources()
    posted: list[str] = []
    started: list[str] = []

    def probe(key):
        raise BoundaryError("OpenRouter HTTP 500")

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    def runner(event, cancel):
        started.append("child")
        return ReviewRun(True, REPORT)

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board,
        runner,
        publisher=publisher,
        root=tmp_path,
        funding=FundingSelector(sources, env, probe, "anthropic/claude-sonnet-5.5"),
    )
    assert worker.run_one() is True
    assert posted == []
    assert started == []
    assert board.states() == ((SHA_A, JobState.FAILED),)
    failed = [
        event for event in worker._telemetry.events if event.step == "review failed"
    ]
    assert failed
    assert "subs-a: the key probe failed" in failed[0].error
    assert "subs-b: the key probe failed" in failed[0].error
    assert "sk-or" not in failed[0].error


def test_a_raised_runner_clears_the_funding_choice(tmp_path):
    """The choice is cleared when the runner raises, not only when it
    returns. Kills deleting the ``finally`` that resets the context, which
    would hand the previous review's key to the next claim on this thread."""
    from atlas_reviewer.funding import FundingSelector, active_choice
    from atlas_reviewer.pricing import KeyStatus

    sources, env = _two_sources()

    def runner(event, cancel):
        raise RuntimeError("runner blew up")

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board,
        runner,
        root=tmp_path,
        funding=FundingSelector(
            sources,
            env,
            lambda key: KeyStatus(Decimal(50), Decimal(40), Decimal(0), True),
            "anthropic/claude-sonnet-5.5",
        ),
    )
    try:
        assert worker.run_one() is True
        assert board.states() == ((SHA_A, JobState.FAILED),)
        assert active_choice.get() is None
    finally:
        if active_choice.get() is not None:
            active_choice.set(None)


def _funding_pair(probe=None):
    """The two-source selector the later tests share. The secrets stay
    the longer pair; `_two_sources` on its own keeps the short ones."""
    from atlas_reviewer.funding import FundingSelector
    from atlas_reviewer.pricing import KeyStatus

    sources, env = _two_sources(
        subs_a="sk-or-v1-subs-a-secret",
        subs_b="sk-or-v1-subs-b-secret",
    )
    if probe is None:

        def probe(key):
            return KeyStatus(Decimal(50), Decimal(40), Decimal(0), True)

    return FundingSelector(sources, env, probe, "anthropic/claude-sonnet-5.5")


def _refused_report(settled: str, cause: str = KEY_OUT_OF_CREDIT) -> ReviewReport:
    return ReviewReport(
        (),
        (),
        "",
        (),
        (),
        (f"Model calls: 1; settled: ${settled}; held at reservation: $0.",),
        "",
        review_error=cause,
        coverage_complete=False,
    )


@pytest.mark.parametrize("cause", [KEY_OUT_OF_CREDIT, KEY_AUTH_REFUSED])
def test_a_key_refusal_requeues_once_and_posts_only_when_every_source_refused(
    tmp_path, cause
):
    """One claim tries one source. A refusal records the bill, puts the
    same head back, and posts nothing. The next claim uses the next
    source. The last refusal is the D92 post. Both D92 causes advance.
    Kills trying the next source inside the same claim, posting the
    intermediate error, and dropping ``KEY_AUTH_REFUSED`` from the
    advance gate."""
    from atlas_reviewer.funding import active_choice

    seen: list[str] = []

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        seen.append(choice.name)
        settled = "1.00" if choice.name == "subs-a" else "0.25"
        return ReviewRun(True, _refused_report(settled, cause))

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    spend = _spend(tmp_path)
    worker = _worker(
        board,
        runner,
        publisher=publisher,
        root=tmp_path,
        spend=spend,
        funding=_funding_pair(),
    )
    assert worker.run_one() is True
    assert seen == ["subs-a"]
    assert posted == []
    assert board.states() == ((SHA_A, JobState.QUEUED),)
    assert worker.run_one() is True
    assert seen == ["subs-a", "subs-b"]
    assert posted == [cause]
    assert board.states() == ((SHA_A, JobState.DONE),)
    advances = [
        event for event in worker._telemetry.events if event.step == "refusal advance"
    ]
    assert len(advances) == 1
    assert advances[0].fields["source"] == "subs-a"
    assert advances[0].fields["cause"] == cause
    assert "sk-or" not in str(advances[0].fields)
    skipped = [
        event
        for event in worker._telemetry.events
        if event.step == "funding source skipped"
    ]
    assert len(skipped) == 1
    assert skipped[0].fields["sources"] == "subs-a"
    assert "sk-or" not in str(skipped[0].fields)
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.25")
    groups, group_gap = spend.by_source(REPO)
    assert group_gap == ""
    assert groups == (("subs-a", Decimal("1.00")), ("subs-b", Decimal("0.25")))


def test_a_progress_bill_keeps_its_source_when_the_choice_name_is_empty(tmp_path):
    """A claim with no choice name bills the progress record's source.
    An explicit source wins over that record. Kills dropping
    ``progress.source`` and ignoring the choice name."""
    from atlas_reviewer.head_change import Progress
    from atlas_reviewer.service_queue import Job

    spend = _spend(tmp_path)
    worker = _worker(
        Board(tmp_path / "queue.json"),
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        spend=spend,
    )
    job = Job(PrEvent(REPO, 7, SHA_A), JobState.RUNNING)
    progress = Progress(calls=2, settled_usd=Decimal("1.10"), source="subs-a")
    worker._record_spend(job, None, progress, {"repo": REPO})
    groups, gap = spend.by_source(REPO)
    assert gap == ""
    assert groups == (("subs-a", Decimal("1.10")),)
    worker._record_spend(job, None, progress, {"repo": REPO}, "subs-b")
    groups, gap = spend.by_source(REPO)
    assert gap == ""
    assert groups == (("subs-a", Decimal("1.10")), ("subs-b", Decimal("1.10")))


def test_a_source_name_the_ledger_refuses_still_records_the_bill(tmp_path):
    """A source name the ledger rejects does not drop the settled bill.
    The line is written with no source. Kills letting ``SourceNameError``
    escape and leaving the day's total short."""
    from atlas_reviewer.service_queue import Job

    spend = _spend(tmp_path)
    worker = _worker(
        Board(tmp_path / "queue.json"),
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        spend=spend,
    )
    worker._record_spend(
        Job(PrEvent(REPO, 7, SHA_A), JobState.RUNNING),
        (2, "1.25", "0"),
        None,
        {"repo": REPO},
        "Not A Name",
    )
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.25")
    line = json.loads(spend.file(REPO).read_text(encoding="utf-8"))
    assert "source" not in line


def test_a_keyed_settlement_keeps_its_source_and_is_not_recorded_twice(tmp_path):
    """The attempt key and the source are one record. A second
    settlement of the same key adds nothing, and a name the ledger
    refuses still records that bill once, with no source. Kills billing
    the keyed path through an undefined name, and dropping the source
    on that path."""
    from atlas_reviewer.service_queue import Job

    spend = _spend(tmp_path)
    worker = _worker(
        Board(tmp_path / "queue.json"),
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        spend=spend,
    )
    job = Job(PrEvent(REPO, 7, SHA_A), JobState.RUNNING)
    worker._record_spend(
        job, (1, "1.00", "0"), None, {"repo": REPO}, "subs-a", "attempt-1"
    )
    worker._record_spend(
        job, (1, "1.00", "0"), None, {"repo": REPO}, "subs-a", "attempt-1"
    )
    assert spend.committed(REPO) == (Decimal("1.00"), "")
    groups, gap = spend.by_source(REPO)
    assert gap == ""
    assert groups == (("subs-a", Decimal("1.00")),)
    worker._record_spend(
        job, (1, "0.40", "0"), None, {"repo": REPO}, "Not A Name", "attempt-2"
    )
    assert spend.committed(REPO) == (Decimal("1.40"), "")
    written = json.loads(spend.file(REPO).read_text(encoding="utf-8").splitlines()[-1])
    assert "source" not in written
    assert any(
        event.step == "spend source dropped" for event in worker._telemetry.events
    )


def test_a_negative_bill_is_not_logged_as_a_dropped_source(tmp_path):
    """A negative amount is a ``ValueError``, not a refused source name.
    Kills catching every ``ValueError`` and logging ``spend source
    dropped`` for it."""
    from atlas_reviewer.service_queue import Job

    spend = _spend(tmp_path)
    worker = _worker(
        Board(tmp_path / "queue.json"),
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        spend=spend,
    )
    with pytest.raises(ValueError, match="negative"):
        worker._record_spend(
            Job(PrEvent(REPO, 7, SHA_A), JobState.RUNNING),
            (-2, "-1.25", "0"),
            None,
            {"repo": REPO},
            "subs-a",
        )
    assert not any(
        event.step == "spend source dropped" for event in worker._telemetry.events
    )
    assert spend.committed(REPO) == (Decimal(0), "")


def test_a_negative_backfill_is_not_logged_as_a_dropped_source(tmp_path, monkeypatch):
    """The crash backfill lets a negative bill raise. Kills the same
    broad ``ValueError`` catch on that path."""
    from atlas_reviewer.head_change import Progress
    from atlas_reviewer.service import _backfill_crashed_spend

    monkeypatch.setattr(Progress, "billed_usd", property(lambda self: Decimal("-1.25")))
    spend = _spend(tmp_path)
    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(),
        _progress_record("2.20", 3, source="subs-a"),
    )
    telemetry = Telemetry(SystemClock())
    with pytest.raises(ValueError, match="negative"):
        _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    assert not any("not a source name" in event.error for event in telemetry.events)


def test_a_dropped_source_whose_retry_cannot_be_written_is_named(tmp_path):
    """The retry after a refused name has its own write-error record.
    Kills deleting the inner ``OSError`` handler."""
    from atlas_reviewer.budget import DailySpend, SourceNameError
    from atlas_reviewer.service import _backfill_crashed_spend
    from atlas_reviewer.service_queue import Job

    class _DiskOnBlank(DailySpend):
        def record(self, repo, amount_usd, calls, *, at=None, source=""):
            if source:
                raise SourceNameError("funding source 'x' is not a source name")
            raise OSError("disk")

        def record_once(self, repo, amount_usd, calls, key, *, at=None, source=""):
            if source:
                raise SourceNameError("funding source 'x' is not a source name")
            raise OSError("disk")

    spend = _DiskOnBlank(
        tmp_path,
        Decimal("100.00"),
        cap_for=no_installation_cap,
        today=lambda: _BUDGET_DAY,
    )
    worker = _worker(
        Board(tmp_path / "queue.json"),
        lambda event, cancel: ReviewRun(True, REPORT),
        root=tmp_path,
        spend=spend,
    )
    worker._record_spend(
        Job(PrEvent(REPO, 7, SHA_A), JobState.RUNNING),
        (2, "1.25", "0"),
        None,
        {"repo": REPO},
        "Not A Name",
    )
    steps = [event.step for event in worker._telemetry.events]
    assert "spend source dropped" in steps
    assert "spend not recorded" in steps
    event = PrEvent(REPO, 9, SHA_B)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(),
        _progress_record("2.20", 3, source="subs-a"),
    )
    telemetry = Telemetry(SystemClock())
    _backfill_crashed_spend(spend, tmp_path, event, telemetry)
    crashed = [item for item in telemetry.events if item.step == "crashed spend"]
    assert crashed[-1].error.startswith("OSError:")


def test_a_requeued_refusal_does_not_bill_the_first_attempt_again(tmp_path):
    """Attempt 1 leaves progress in the run dir and is billed from the
    draft. The re-queue drops that dir. Attempt 2 dies before its own
    progress record, and the ledger stays at attempt 1's bill. Kills
    the crash backfill and the failed-attempt progress read both
    counting attempt 1 a second time."""
    from atlas_reviewer.funding import active_choice

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        if choice.name == "subs-a":
            run = run_dir(tmp_path, event)
            run.mkdir(parents=True, exist_ok=True)
            _append_events(
                run / "events.jsonl",
                _run_start_record(),
                _progress_record("2.20", 3),
            )
            return ReviewRun(True, _refused_report("1.00"))
        return ReviewRun(False, error="died before a progress record")

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    spend = _spend(tmp_path)
    worker = _worker(board, runner, root=tmp_path, spend=spend, funding=_funding_pair())
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.QUEUED),)
    assert not run_dir(tmp_path, PrEvent(REPO, 7, SHA_A)).exists()
    first, first_gap = spend.committed(REPO)
    assert first_gap == ""
    assert first == Decimal("1.00")
    assert worker.run_one() is True
    assert board.states() == ((SHA_A, JobState.FAILED),)
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.00")


def test_a_tenant_refusal_and_a_failed_run_do_not_advance_to_another_source(
    tmp_path,
):
    """A tenant review's key refusal is posted, not moved onto an
    operator source. A run that failed for another reason stays failed.
    Kills advancing either of those."""
    from atlas_reviewer.funding import active_choice

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    def tenant_runner(event, cancel):
        assert active_choice.get() is None
        return ReviewRun(True, _refused_report("0.10"))

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    selector = _funding_pair()
    worker = _worker(
        board,
        tenant_runner,
        publisher=publisher,
        root=tmp_path,
        funding=selector,
        tenant_active=lambda: True,
    )
    assert worker.run_one() is True
    assert posted == [KEY_OUT_OF_CREDIT]
    assert board.states() == ((SHA_A, JobState.DONE),)

    def failed(event, cancel):
        return ReviewRun(False, error="review exited 1")

    other = Board(tmp_path / "other.json")
    other.enqueue(PrEvent(REPO, 8, SHA_B))
    failed_worker = _worker(other, failed, root=tmp_path, funding=selector)
    assert failed_worker.run_one() is True
    assert other.states() == ((SHA_B, JobState.FAILED),)


def test_a_finished_review_on_a_funding_source_is_not_requeued(tmp_path):
    """A review that ran is posted. A 429, or any other non-refusal,
    does not move the head to the next source. Kills advancing every
    finished review."""
    calls = {"n": 0}

    def runner(event, cancel):
        calls["n"] += 1
        return ReviewRun(True, REPORT)

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board, runner, publisher=publisher, root=tmp_path, funding=_funding_pair()
    )
    assert worker.run_one() is True
    assert calls["n"] == 1
    assert posted == [""]
    assert board.states() == ((SHA_A, JobState.DONE),)


def test_a_later_probe_failure_posts_the_remembered_refusal(tmp_path):
    """subs-a refuses and the re-queued claim's probe of subs-b fails.
    The job posts the remembered D92 cause. Kills failing that claim
    with no post."""
    from atlas_reviewer.funding import active_choice
    from atlas_reviewer.ports import BoundaryError
    from atlas_reviewer.pricing import KeyStatus

    def probe(key):
        if "subs-b" in key:
            raise BoundaryError("OpenRouter HTTP 500")
        return KeyStatus(Decimal(50), Decimal(40), Decimal(0), True)

    funding = _funding_pair(probe)
    started: list[str] = []

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        started.append(choice.name)
        return ReviewRun(True, _refused_report("1.00"))

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(board, runner, publisher=publisher, root=tmp_path, funding=funding)
    assert worker.run_one() is True
    assert started == ["subs-a"]
    assert posted == []
    assert worker.run_one() is True
    assert started == ["subs-a"]
    assert posted == [KEY_OUT_OF_CREDIT]
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert "sk-or" not in posted[0]


def test_a_budget_stop_after_a_refusal_posts_the_remembered_cause(tmp_path):
    """The re-queued claim is over the day's budget. It posts the
    remembered refusal instead of failing with no post. A budget stop
    with nothing remembered still posts nothing. Kills both directions."""
    from atlas_reviewer.funding import active_choice

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        return ReviewRun(True, _refused_report("1.00"))

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    spend = _spend(tmp_path, budget=Decimal("0.50"))
    worker = _worker(
        board,
        runner,
        publisher=publisher,
        root=tmp_path,
        spend=spend,
        funding=_funding_pair(),
    )
    assert worker.run_one() is True
    assert posted == []
    assert worker.run_one() is True
    assert posted == [KEY_OUT_OF_CREDIT]
    assert board.states() == ((SHA_A, JobState.DONE),)

    fresh = Board(tmp_path / "fresh.json")
    fresh.enqueue(PrEvent(REPO, 8, SHA_A))
    quiet = _spend(tmp_path / "quiet", budget=Decimal("0.50"))
    quiet.record(REPO, Decimal("1.00"), 1)
    called = {"n": 0}

    def untouched(event, cancel):
        called["n"] += 1
        return ReviewRun(True, REPORT)

    silent: list[str] = []
    other = _worker(
        fresh,
        untouched,
        publisher=lambda event, report: silent.append(report.review_error) or True,
        root=tmp_path / "quiet-root",
        spend=quiet,
        funding=_funding_pair(),
    )
    assert other.run_one() is True
    assert called["n"] == 0
    assert silent == []
    assert fresh.states() == ((SHA_A, JobState.FAILED),)


def test_another_repository_does_not_post_this_heads_refusal(tmp_path):
    """Job X refuses and advances, and its cause stays recorded. While
    that record is live, an unrelated repository over its budget, a
    repository whose probe fails, the same repository on another pull
    request, and the same pull request on another SHA each reach their
    own budget or probe check and post nothing. X's own later probe
    failure then posts X's cause, and the record is gone once X
    settles. Kills posting a process-wide remembered cause, and kills
    clearing the cause before the unrelated jobs run."""
    from atlas_reviewer.funding import active_choice
    from atlas_reviewer.ports import BoundaryError
    from atlas_reviewer.pricing import KeyStatus
    from atlas_reviewer.service_queue import Job

    def probe(key):
        if "subs-b" in key:
            raise BoundaryError("OpenRouter HTTP 500")
        return KeyStatus(Decimal(50), Decimal(40), Decimal(0), True)

    funding = _funding_pair(probe)
    started: list[str] = []

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        started.append(event.repo)
        return ReviewRun(True, _refused_report("1.00"))

    posted: list[tuple[str, int, str, str]] = []

    def publisher(event, report):
        posted.append(
            (event.repo, event.pr_number, event.head_sha, report.review_error)
        )
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    spend = _spend(tmp_path, budget=Decimal(100))
    spend.record(OTHER, Decimal(100), 1)
    worker = _worker(
        board,
        runner,
        publisher=publisher,
        root=tmp_path,
        spend=spend,
        funding=funding,
    )
    assert worker.run_one() is True
    assert started == [REPO]
    assert posted == []
    cause = {(REPO, 7, SHA_A): KEY_OUT_OF_CREDIT}
    assert worker._head_causes == cause
    # claim() takes the first QUEUED job, and the advance left X there.
    # Hold it off the queue so the unrelated jobs run while its cause
    # is still recorded.
    held = board._jobs[0]
    assert held.key() == (REPO, 7, SHA_A)
    held.state = JobState.POST_PENDING
    assert board.enqueue(PrEvent(OTHER, 9, SHA_B)) is Enqueue.QUEUED
    assert board.enqueue(PrEvent("third/repo", 9, SHA_B)) is Enqueue.QUEUED
    assert board.enqueue(PrEvent(REPO, 8, SHA_A)) is Enqueue.QUEUED
    # A newer SHA of X's pull request would supersede X. Append it as
    # its own queued job so this claim reaches the budget and probe
    # checks while X's cause is still the recorded one.
    board._jobs.append(Job(PrEvent(REPO, 7, SHA_B), JobState.QUEUED))
    for _ in range(4):
        job_y = next(job for job in board._jobs if job.state is JobState.QUEUED)
        assert worker.run_one() is True
        # While X's cause is still recorded. A cause written for this
        # unrelated head and cleared before the final dict check fails here.
        assert worker._head_cause(job_y) == ""
    assert posted == []
    assert started == [REPO]
    assert worker._head_causes == cause
    assert [job.state for job in board._jobs[1:]] == [JobState.FAILED] * 4
    held.state = JobState.QUEUED
    assert worker.run_one() is True
    assert posted == [(REPO, 7, SHA_A, KEY_OUT_OF_CREDIT)]
    assert worker._head_causes == {}
    assert "sk-or" not in posted[0][3]


def test_a_failed_run_dir_drop_does_not_bill_the_attempt_twice(tmp_path, monkeypatch):
    """The refusal records its bill, then the run directory cannot be
    removed. The next claim backfills that same progress span. The
    ledger still holds the one bill, not the bill plus the span's
    settled figure. Kills recording the settlement with `record`,
    which the backfill's `record_once` cannot see."""
    import atlas_reviewer.service as service_mod
    from atlas_reviewer.funding import active_choice

    def boom(*_args, **_kwargs):
        raise OSError("directory busy")

    monkeypatch.setattr(service_mod.shutil, "rmtree", boom)

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        run = run_dir(tmp_path, event)
        run.mkdir(parents=True, exist_ok=True)
        _append_events(
            run / "events.jsonl",
            _run_start_record(),
            _progress_record("2.20", 3),
        )
        return ReviewRun(True, _refused_report("1.00"))

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    spend = _spend(tmp_path, budget=Decimal("0.50"))
    worker = _worker(
        board,
        runner,
        publisher=publisher,
        root=tmp_path,
        spend=spend,
        funding=_funding_pair(),
    )
    assert worker.run_one() is True
    assert posted == []
    assert run_dir(tmp_path, PrEvent(REPO, 7, SHA_A)).is_dir()
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.00")
    assert worker.run_one() is True
    assert posted == [KEY_OUT_OF_CREDIT]
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.00")


def test_an_unreadable_ledger_is_not_appended_when_the_attempt_has_progress(
    tmp_path,
):
    """Settlement of an attempt that left progress evidence goes through
    `record_once`. An unreadable day's file is left as it is, and the
    gap is named. The claim itself never reaches this: an unreadable
    file already holds the budget. Kills appending that bill with
    `record`."""
    from atlas_reviewer.service_queue import Job

    event = PrEvent(REPO, 7, SHA_A)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True)
    _append_events(
        run / "events.jsonl",
        _run_start_record(),
        _progress_record("2.20", 3),
    )
    spend = _spend(tmp_path)
    ledger = spend.file(REPO)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("{not a record\n", encoding="utf-8")
    before = ledger.read_bytes()
    worker = _worker(
        Board(tmp_path / "queue.json"),
        lambda event, cancel: ReviewRun(True, _refused_report("1.00")),
        root=tmp_path,
        spend=spend,
        funding=_funding_pair(),
    )
    worker._cost_event(Job(event, JobState.RUNNING), _refused_report("1.00"))
    assert ledger.read_bytes() == before
    named = [
        event
        for event in worker._telemetry.events
        if event.step == "spend not recorded"
    ]
    assert named
    assert "unreadable record" in named[0].error


def test_a_failed_later_attempt_does_not_rebill_the_kept_span(tmp_path, monkeypatch):
    """The directory stays after a failed drop. The next attempt writes
    only its own run-start line and fails before a progress record.
    The ledger stays at the first attempt's bill. Kills billing that
    failure from the merge of every progress record in the file."""
    import atlas_reviewer.service as service_mod
    from atlas_reviewer.funding import active_choice

    def boom(*_args, **_kwargs):
        raise OSError("directory busy")

    monkeypatch.setattr(service_mod.shutil, "rmtree", boom)
    calls = {"n": 0}

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        calls["n"] += 1
        run = run_dir(tmp_path, event)
        run.mkdir(parents=True, exist_ok=True)
        if calls["n"] == 1:
            _append_events(
                run / "events.jsonl",
                _run_start_record(1),
                _progress_record("2.20", 3),
            )
            return ReviewRun(True, _refused_report("1.00"))
        _append_events(run / "events.jsonl", _run_start_record(2))
        return ReviewRun(False, error="review exited 1")

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    spend = _spend(tmp_path)
    worker = _worker(board, runner, root=tmp_path, spend=spend, funding=_funding_pair())
    assert worker.run_one() is True
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.00")
    assert worker.run_one() is True
    assert calls["n"] == 2
    assert board.states() == ((SHA_A, JobState.FAILED),)
    total, gap = spend.committed(REPO)
    assert gap == ""
    assert total == Decimal("1.00")


def test_the_selector_notice_is_a_cause_the_draft_reader_accepts():
    """The notice the selector builds is a cause the draft reader
    accepts, including a source with no recorded cause. Kills a second
    copy of that grammar that the selector's own notice no longer
    matches."""
    from atlas_reviewer.funding import NOTICE_PREFIX
    from atlas_reviewer.service_run import known_review_error

    funding = _funding_pair()
    assert funding.mark_refused("subs-a", KEY_OUT_OF_CREDIT) is True
    assert funding.mark_refused("subs-b", KEY_AUTH_REFUSED) is False
    notice = funding.unavailable_notice()
    assert notice.startswith(NOTICE_PREFIX)
    assert known_review_error(notice) is True
    assert "sk-or" not in notice
    quiet = _funding_pair()
    assert quiet.mark_refused("subs-a", KEY_OUT_OF_CREDIT) is True
    assert quiet.mark_refused("subs-b", "probe failed") is False
    unmarked = quiet.unavailable_notice()
    assert known_review_error(unmarked) is True
    assert unmarked.endswith("subs-b: unavailable")


def test_a_rate_limited_refusal_retries_the_saved_cause(tmp_path):
    """The remembered cause's post is rate-limited. The retry posts
    that same cause from the draft the first attempt saved. Kills
    publishing the synthetic report without a draft, which leaves the
    retry with nothing to post."""
    from atlas_reviewer.funding import active_choice

    clock = {"t": 1_000_000.0}

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        return ReviewRun(True, _refused_report("1.00"))

    posted: list[str] = []
    calls = {"n": 0}

    def publisher(event, report):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RateLimited("slow down", 1.0)
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board, runner, publisher=publisher, root=tmp_path, funding=_funding_pair()
    )
    worker._now = lambda: clock["t"]
    assert worker.run_one() is True
    assert posted == []
    assert worker.run_one() is True
    assert posted == []
    assert (run_dir(tmp_path, PrEvent(REPO, 7, SHA_A)) / "draft.md").is_file()
    assert board.states() == ((SHA_A, JobState.POST_PENDING),)
    clock["t"] += 10_000
    worker._retry_post()
    assert posted == [KEY_OUT_OF_CREDIT]
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert "sk-or" not in posted[0]


def test_a_kept_draft_retries_the_new_cause(tmp_path, monkeypatch):
    """A failed drop keeps attempt 1's draft. Attempt 2 posts a
    different cause and is rate-limited. The retry posts attempt 2's
    cause. Kills keeping whatever draft is already in the directory."""
    import atlas_reviewer.service as service_mod
    from atlas_reviewer.funding import active_choice
    from atlas_reviewer.verdict import STATUS_PREFIX

    def boom(*_args, **_kwargs):
        raise OSError("directory busy")

    monkeypatch.setattr(service_mod.shutil, "rmtree", boom)

    def status(cause: str) -> str:
        body = json.dumps(
            {"coverage_complete": False, "mode": "agentic", "review_error": cause},
            sort_keys=True,
        )
        return f"{STATUS_PREFIX}{body} -->\n"

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        if choice.name == "subs-a":
            run = run_dir(tmp_path, event)
            run.mkdir(parents=True, exist_ok=True)
            (run / "draft.md").write_text(status(KEY_OUT_OF_CREDIT), encoding="utf-8")
            return ReviewRun(True, _refused_report("1.00", KEY_OUT_OF_CREDIT))
        return ReviewRun(True, _refused_report("0.25", KEY_AUTH_REFUSED))

    clock = {"t": 1_000_000.0}
    posted: list[str] = []
    calls = {"n": 0}

    def publisher(event, report):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RateLimited("slow down", 1.0)
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board, runner, publisher=publisher, root=tmp_path, funding=_funding_pair()
    )
    worker._now = lambda: clock["t"]
    assert worker.run_one() is True
    assert posted == []
    assert worker.run_one() is True
    assert posted == []
    draft = (run_dir(tmp_path, PrEvent(REPO, 7, SHA_A)) / "draft.md").read_text(
        encoding="utf-8"
    )
    assert KEY_AUTH_REFUSED in draft
    assert KEY_OUT_OF_CREDIT not in draft
    clock["t"] += 10_000
    worker._retry_post()
    assert posted == [KEY_AUTH_REFUSED]
    assert "sk-or" not in posted[0]


def test_a_rate_limited_exhaustion_notice_retries_the_same_notice(tmp_path):
    """Every source has refused, and the next head's notice post is
    rate-limited. The retry reads the saved draft and posts the same
    notice. Kills leaving that draft unwritten, and kills a parser
    that accepts only the two fixed causes."""
    from atlas_reviewer.funding import active_choice

    clock = {"t": 1_000_000.0}
    started: list[str] = []

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        started.append(choice.name)
        cause = KEY_OUT_OF_CREDIT if choice.name == "subs-a" else KEY_AUTH_REFUSED
        return ReviewRun(True, _refused_report("1.00", cause))

    notice = (
        "no funding source is available: "
        "subs-a: model key out of credit; subs-b: model key refused"
    )
    posted: list[str] = []
    held = {"raise": False}

    def publisher(event, report):
        if held["raise"]:
            held["raise"] = False
            raise RateLimited("slow down", 1.0)
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board, runner, publisher=publisher, root=tmp_path, funding=_funding_pair()
    )
    worker._now = lambda: clock["t"]
    assert worker.run_one() is True
    assert worker.run_one() is True
    assert posted == [KEY_AUTH_REFUSED]
    board.enqueue(PrEvent(OTHER, 9, SHA_B))
    held["raise"] = True
    assert worker.run_one() is True
    assert posted == [KEY_AUTH_REFUSED]
    assert started == ["subs-a", "subs-b"]
    draft = run_dir(tmp_path, PrEvent(OTHER, 9, SHA_B)) / "draft.md"
    assert draft.is_file()
    assert notice in draft.read_text(encoding="utf-8")
    assert board.states()[-1] == (SHA_B, JobState.POST_PENDING)
    clock["t"] += 10_000
    worker._retry_post()
    assert posted == [KEY_AUTH_REFUSED, notice]
    assert board.states()[-1] == (SHA_B, JobState.DONE)
    assert "sk-or" not in posted[1]


def test_a_model_no_source_matches_posts_nothing(tmp_path):
    """No source's filter matches the model. The notice is empty and
    the claim fails without a post. Kills treating that empty match as
    exhaustion and posting the notice."""
    from atlas_reviewer.funding import FundingSelector, load_funding_sources

    document = json.dumps(
        [
            {
                "name": "subs-a",
                "key_env": "ATLAS_FUNDING_SUBS_A",
                "providers": ["anthropic"],
                "require_zdr": False,
                "model_filter": "anthropic/*",
                "key_ceiling_usd": "195",
                "byok": True,
            }
        ]
    )
    env = {
        "ATLAS_FUNDING_SOURCES": document,
        "ATLAS_FUNDING_SUBS_A": "sk-or-v1-subs-a-secret",
    }
    sources = load_funding_sources(env)
    assert sources is not None
    probed: list[str] = []

    def probe(key):
        probed.append(key)
        raise AssertionError(key)

    funding = FundingSelector(sources, env, probe, "google/gemini-pro")
    assert funding.unavailable_notice() == ""
    posted: list[str] = []
    started: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    def runner(event, cancel):
        started.append(event.repo)
        return ReviewRun(True, REPORT)

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(board, runner, publisher=publisher, root=tmp_path, funding=funding)
    assert worker.run_one() is True
    assert posted == []
    assert started == []
    assert probed == []
    assert board.states() == ((SHA_A, JobState.FAILED),)
    assert "sk-or" not in worker._telemetry.events[-1].error


def test_a_later_head_posts_the_exhausted_funding_state(tmp_path):
    """PR A exhausts both sources by refusing each one. PR B's first
    claim posts that no funding source is available and names each
    source with its cause, in spend order. The text is the selector's
    state, and it goes out on the D92 error post. Kills dropping that
    post, and kills posting only the first cause."""
    from atlas_reviewer.funding import active_choice
    from atlas_reviewer.service_post import render_comment

    started: list[str] = []

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        started.append(event.repo)
        cause = KEY_OUT_OF_CREDIT if choice.name == "subs-a" else KEY_AUTH_REFUSED
        settled = "1.00" if choice.name == "subs-a" else "0.25"
        return ReviewRun(True, _refused_report(settled, cause))

    posted: list[tuple[str, ReviewReport]] = []

    def publisher(event, report):
        posted.append((event.repo, report))
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(
        board, runner, publisher=publisher, root=tmp_path, funding=_funding_pair()
    )
    assert worker.run_one() is True
    assert posted == []
    assert worker.run_one() is True
    assert [item[0] for item in posted] == [REPO]
    assert posted[0][1].review_error == KEY_AUTH_REFUSED
    board.enqueue(PrEvent(OTHER, 9, SHA_B))
    assert worker.run_one() is True
    assert started == [REPO, REPO]
    assert [item[0] for item in posted] == [REPO, OTHER]
    notice = posted[1][1].review_error
    assert notice == (
        "no funding source is available: "
        "subs-a: model key out of credit; subs-b: model key refused"
    )
    assert "sk-or" not in notice
    assert (SHA_B, JobState.DONE) in board.states()
    body = render_comment(posted[1][1], f"{OTHER}#9#{SHA_B}", lambda text: text)
    assert "Review skipped -- not a review" in body
    assert f"Cause: {notice}." in body
    assert "error -->" in body
    assert "sk-or" not in body


def test_a_heads_recorded_cause_wins_over_the_exhausted_notice(tmp_path):
    """subs-a refuses, then both sources are unavailable before the
    re-queued claim. That claim posts the cause recorded for this head,
    not the selector's notice. Kills posting the notice on a head that
    already advanced."""
    from atlas_reviewer.funding import active_choice

    funding = _funding_pair()
    started: list[str] = []

    def runner(event, cancel):
        choice = active_choice.get()
        assert choice is not None
        started.append(choice.name)
        return ReviewRun(True, _refused_report("1.00"))

    posted: list[str] = []

    def publisher(event, report):
        posted.append(report.review_error)
        return True

    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A))
    worker = _worker(board, runner, publisher=publisher, root=tmp_path, funding=funding)
    assert worker.run_one() is True
    assert posted == []
    assert funding.mark_refused("subs-b", KEY_AUTH_REFUSED) is False
    assert worker.run_one() is True
    assert started == ["subs-a"]
    assert posted == [KEY_OUT_OF_CREDIT]
    assert "no funding source is available" not in posted[0]
    assert board.states() == ((SHA_A, JobState.DONE),)


def test_a_missing_app_slug_names_the_guard_gap_at_boot(tmp_path, monkeypatch):
    """The self-loop guard derives the service's own bot login from
    ``ATLAS_GITHUB_APP_SLUG``; a deployment that names none has no bot
    login to block, and the gap is named at boot rather than letting the
    bot's own deliveries be judged by policy alone, silently. Mutant:
    the boot log dropped, which hides a deployment that never said who
    it is."""
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(
        service_mod.ReviewServer,
        "serve_forever",
        lambda self, poll_interval=0.5: None,
    )
    lines: list[str] = []
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
    )
    assert serve(config, {}, runner=lambda event, cancel: None, log=lines.append) == 0
    assert any("self-loop guard is off" in line for line in lines)


def test_a_set_app_slug_leaves_no_guard_gap_at_boot(tmp_path, monkeypatch):
    """The gap is the unset slug's alone: a deployment that named its
    slug boots without the guard's warning line."""
    import atlas_reviewer.service as service_mod

    monkeypatch.setattr(
        service_mod.ReviewServer,
        "serve_forever",
        lambda self, poll_interval=0.5: None,
    )
    lines: list[str] = []
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
        app_slug="code-quality-atlas",
    )
    assert serve(config, {}, runner=lambda event, cancel: None, log=lines.append) == 0
    assert not any("self-loop guard is off" in line for line in lines)


def test_the_limits_resolver_answers_the_stored_review_limits(tmp_path):
    """D1169: the stored defaults, with or without credentials; nothing
    for an installation with no record, an unconfigured store, or a
    deployment with no installation id."""
    from atlas_reviewer.installation_store import InstallationStore
    from atlas_reviewer.review_wide import InstallationLimits
    from atlas_reviewer.service import _installation_limits_source

    store = _installation_store(tmp_path)
    env = {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    assert _installation_limits_source(store, env)() == InstallationLimits()
    store.set_review_limits(str(_INSTALLATION), Decimal("15.00"), 5400)
    assert _installation_limits_source(store, env)() == InstallationLimits(
        Decimal("15.00"), 5400.0
    )
    assert _installation_limits_source(store, {})() == InstallationLimits()
    unconfigured = InstallationStore.open(tmp_path / "empty", {})
    assert _installation_limits_source(unconfigured, env)() == InstallationLimits()


def test_the_limits_resolver_raises_on_a_broken_store(tmp_path):
    from atlas_reviewer.installation_store import (
        InstallationStore,
        InstallationStoreError,
    )
    from atlas_reviewer.service import _installation_limits_source

    store = _installation_store(tmp_path)
    store.set_review_limits(str(_INSTALLATION), Decimal("15.00"), None)
    keyless = InstallationStore.open(tmp_path, {})
    assert keyless.broken_reason
    source = _installation_limits_source(
        keyless, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    with pytest.raises(InstallationStoreError):
        source()


def test_the_limits_resolver_answers_the_stored_tier_floor(tmp_path):
    """D1173."""
    from atlas_reviewer.service import _installation_limits_source

    store = _installation_store(tmp_path)
    store.set_tier_floor(str(_INSTALLATION), "strong")
    source = _installation_limits_source(
        store, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    assert source().tier_floor == "strong"


def test_the_limits_resolver_answers_the_stored_mode_cap(tmp_path):
    """D1304."""
    from atlas_reviewer.service import _installation_limits_source

    store = _installation_store(tmp_path)
    store.set_review_mode_cap(str(_INSTALLATION), "quick")
    source = _installation_limits_source(
        store, {"ATLAS_GITHUB_INSTALLATION_ID": str(_INSTALLATION)}
    )
    assert source().mode_cap == "quick"


_DELIVERY_ID = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"


def _context_of(tmp_path, body, *, event="pull_request", delivery=_DELIVERY_ID):
    """handle_delivery's result for a correctly signed delivery."""
    headers = {"X-GitHub-Event": event, "X-Hub-Signature-256": _sign(body)}
    if delivery is not None:
        headers["X-GitHub-Delivery"] = delivery
    board = Board(tmp_path / "queue.json")
    return handle_delivery(
        "POST",
        "/webhook",
        headers,
        body,
        _config(tmp_path),
        board,
        deps=NO_ADMISSION_DEPS,
    )


def test_an_ignored_delivery_carries_its_event_action_and_delivery(tmp_path):
    """handle_delivery only: a mutant that leaves context empty fails."""
    body = json.dumps({"action": "labeled", "pull_request": {"number": 7}})
    result = _context_of(tmp_path, body.encode(), event="issues")
    assert result.detail == "ignored:event"
    assert result.context == f"event=issues action=labeled delivery={_DELIVERY_ID} pr=7"


def test_the_context_names_which_edited_fields_changed_and_none_of_their_text(tmp_path):
    """Only the known keys are named; a mutant that echoes the keys or
    values from the sender fails here."""
    body = json.dumps(
        {
            "action": "edited",
            "changes": {"title": {"from": "secret old"}, "evil key": 1, "base": {}},
            "pull_request": {"number": 7},
        }
    ).encode()
    result = _context_of(tmp_path, body, event="issues")
    assert "changes=base,title" in result.context
    assert "secret" not in result.context
    assert "evil" not in result.context
    empty = json.dumps({"action": "edited", "changes": {"x": 1}}).encode()
    assert "changes=none" in _context_of(tmp_path, empty, event="issues").context


def test_the_context_replaces_sender_text_that_does_not_fit_its_shape(tmp_path):
    """A mutant that drops the shape checks puts the raw text in the log."""
    body = json.dumps(
        {"action": "x\ninjected", "pull_request": {"number": "7; drop"}}
    ).encode()
    result = _context_of(tmp_path, body, event="Bad Event\n", delivery="not-a-uuid")
    assert result.context == "event=other action=other delivery=none"


def test_the_context_survives_a_body_that_is_not_a_json_object(tmp_path):
    """A mutant that indexes the payload without checking it raises."""
    result = _context_of(tmp_path, b"[1, 2]", event="issues", delivery=None)
    assert result.context == "event=issues action=none delivery=none"


def test_a_bool_is_not_a_pull_request_number(tmp_path):
    """bool is an int subclass; a mutant without the bool guard logs pr=True."""
    body = json.dumps({"action": "opened", "pull_request": {"number": True}}).encode()
    assert "pr=" not in _context_of(tmp_path, body, event="issues").context


def test_the_replies_sent_before_the_signature_check_carry_no_context(tmp_path):
    """A mutant that computes the context ahead of the signature check
    would give the 401 and 413 a context."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _body()
    bad = handle_delivery(
        "POST",
        "/webhook",
        {"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": "sha256=00"},
        body,
        config,
        board,
        deps=NO_ADMISSION_DEPS,
    )
    assert (bad.status, bad.context) == (401, "")
    big = handle_delivery(
        "POST",
        "/webhook",
        {"X-GitHub-Event": "pull_request"},
        b"x" * (config.max_body_bytes + 1),
        config,
        board,
        deps=NO_ADMISSION_DEPS,
    )
    assert (big.status, big.context) == (413, "")
    assert (
        handle_delivery(
            "GET", "/health", {}, b"", config, board, deps=NO_ADMISSION_DEPS
        ).context
        == ""
    )


def test_the_http_log_line_ends_with_the_context(tmp_path):
    """Through the socket: _respond must append the context to the line."""
    log_lines: list[str] = []
    server = ReviewServer(
        _config(tmp_path), Board(tmp_path / "q.json"), log_lines.append
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    body = _body()
    try:
        conn = HTTPConnection(host, port, timeout=2)
        conn.request(
            "POST",
            "/webhook",
            body=body,
            headers={
                "Content-Length": str(len(body)),
                "X-Hub-Signature-256": _sign(body),
                "X-GitHub-Event": "issues",
                "X-GitHub-Delivery": _DELIVERY_ID,
            },
        )
        assert conn.getresponse().status == 202
        conn.close()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not log_lines:
            time.sleep(0.01)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()
    expected = (
        "atlas-reviewer: http 202 POST /webhook ignored:event "
        f"event=issues action=opened delivery={_DELIVERY_ID} pr=7"
    )
    assert log_lines == [expected]


def test_the_events_trail_keeps_the_runs_last_events_cut_to_scalars(tmp_path):
    import json

    from atlas_reviewer.service_run import events_trail

    path = tmp_path / "events.jsonl"
    old = json.dumps({"step": "before the launch"})
    lines = [
        json.dumps({"step": f"s{n}", "text": "x" * 900, "nest": {"a": 1}})
        for n in range(60)
    ]
    path.write_text(old + "\n" + "\n".join(lines) + "\nnot json\n", encoding="utf-8")
    trail = events_trail(path, start_offsets=(len(old) + 1,))
    assert [e["step"] for e in trail] == [f"s{n}" for n in range(20, 60)]
    assert all(len(e["text"]) == 300 and "nest" not in e for e in trail)
    assert events_trail(tmp_path / "absent.jsonl") == ()


def test_giving_up_on_a_crashing_head_books_the_last_crashed_runs_spend(tmp_path):
    """D1359: the give-up path never reaches the pre-runner backfill, and its
    settle drops the run directory, so it books the third crashed run itself."""
    path = tmp_path / "queue.json"
    event = PrEvent(REPO, 7, SHA_A)
    Board(path).enqueue(event)
    run = run_dir(tmp_path, event)
    run.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        assert Board(path).claim() is not None
    _append_events(
        run / "events.jsonl", _run_start_record(), _progress_record("2.20", 3)
    )
    spend = _spend(tmp_path)
    ran = []
    worker = _worker(
        Board(path),
        lambda e, cancel: ran.append(e) or ReviewRun(True, REPORT_COST),
        root=tmp_path,
        spend=spend,
    )
    assert worker.run_one() is True
    assert ran == []
    total, gap = spend.committed(REPO)
    assert gap == "" and total == Decimal("1.10")
    assert not run.exists()


@pytest.mark.parametrize(
    ("model", "filtered", "refused"),
    [
        ("anthropic/claude-sonnet-5.6", True, "does not allow"),
        ("not a model id", False, "not an OpenRouter model id"),
    ],
)
def test_boot_refuses_a_reading_pass_model_it_cannot_use(model, filtered, refused):
    """D1694, through `config_from_env`: a source limited to the standard
    model, and a malformed value with no sources."""
    from atlas_reviewer.openrouter import MODEL_ID

    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": "s" * 32,
        "ATLAS_READING_PASS_MODEL": model,
        "ATLAS_SERVICE_PROVIDER": "offline",
    }
    if filtered:
        source = {
            "name": "subs-a",
            "key_env": "ATLAS_FUNDING_SUBS_A",
            "providers": ["anthropic"],
            "require_zdr": False,
            "model_filter": MODEL_ID,
            "key_ceiling_usd": "195",
            "byok": True,
        }
        env["ATLAS_FUNDING_SOURCES"] = json.dumps([source])
        env["ATLAS_FUNDING_SUBS_A"] = "sk-or-v1-subs-a"
    with pytest.raises(ServiceError, match=refused):
        config_from_env(env)
    del env["ATLAS_READING_PASS_MODEL"]
    config_from_env(env)
