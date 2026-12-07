# SPDX-License-Identifier: MIT
"""The pending-request cleanup (issue #1052, slice 4): a native request
leaves the decoy or team pinned as \"review requested\" on GitHub, and
after a successful post on the head that request triggered, the service
removes it -- best-effort, with the posting token's own pull_requests:
write, a 404 or 422 read as \"already gone\", and every other failure on
the telemetry only. A refused or failed review removes nothing, so the
pull request keeps showing the request was not served."""

import json
from collections.abc import Mapping
from dataclasses import replace

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.service import PostAuthError, Worker
from atlas_reviewer.service_post import PostLedger, ReviewPoster
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.service_run import ReviewReport, ReviewRun, run_dir
from atlas_reviewer.telemetry import ERROR, Telemetry

SECRET = "webhook-secret-value"
SHA = "b" * 40
REPO = "brandondees/code-quality-atlas"
DECOY = "code-quality-atlas"
EVENT = PrEvent(REPO, 7, SHA)
REPORT = ReviewReport(
    ("tracing-correctness-and-invariants",),
    ("reviewing-concurrency-and-async: over the character budget",),
    "Diff coverage after the model calls: FULL.",
    (),
    (),
    ("reserved $1.00 actual $0.10",),
    "COMMENT",
    coverage_complete=True,
)


class _Transport:
    """One recorded request per call, one canned reply."""

    def __init__(self, status: int = 204) -> None:
        self.status = status
        self.calls: list[tuple[str, str, str | None, Mapping[str, str]]] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls.append(
            (method, url, None if body is None else body.decode(), dict(headers))
        )
        if url.endswith("/access_tokens"):
            return HttpResponse(
                201,
                {"Content-Type": "application/json"},
                json.dumps({"token": "ghs_new", "expires_at": "2026-12-08T00:00:00Z"}),
            )
        return HttpResponse(self.status, {}, b"")


class _Tokens:
    def token(self) -> str:
        return "ghs_posting"

    def secrets(self) -> tuple[str, ...]:
        return ("pem-secret", "ghs_posting")


def _worker(board, tmp_path, *, publisher=None, cleaner=None, telemetry=None):
    directory = run_dir(tmp_path, EVENT)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "draft.md").write_text("the review\n", encoding="utf-8")
    return Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        telemetry or Telemetry(SystemClock()),
        publisher or (lambda event, report: False),
        state_root=tmp_path,
        request_cleaner=cleaner,
    )


def _queued_job(board, *, requested_reviewer: str | None = DECOY):
    board.enqueue(EVENT, requested_reviewer=requested_reviewer or "")
    job = board.claim()
    assert job is not None
    return job


def test_a_successful_post_removes_the_pending_request(tmp_path):
    """The head the native request triggered is served: the decoy's
    pending review request is removed with the posting token, best
    effort, and the removal is recorded. Mutant: no cleanup call, which
    leaves the decoy pinned as \"review requested\" forever."""
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int, str]] = []
    telemetry = Telemetry(SystemClock())
    job = _queued_job(board)
    worker = _worker(
        board, tmp_path, cleaner=lambda *call: seen.append(call), telemetry=telemetry
    )
    worker._publish(job, REPORT)
    assert job.state is JobState.DONE
    assert seen == [(REPO, 7, DECOY)]
    records = [e for e in telemetry.events if e.step == "review request removed"]
    assert len(records) == 1
    assert records[0].fields.get("reviewer") == DECOY


def test_a_refused_review_leaves_the_request_pending(tmp_path):
    """The review was refused and its error post landed instead: the
    request stays pending, so the pull request still shows it was not
    served. Mutant: the cleanup after the error post, which un-pins a
    request nobody answered."""
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int, str]] = []
    job = _queued_job(board)
    refused = replace(REPORT, review_error="KEY_AUTH_REFUSED")
    worker = _worker(
        board,
        tmp_path,
        publisher=lambda event, report: False,
        cleaner=lambda *call: seen.append(call),
    )
    worker._publish(job, refused)
    assert seen == []


def test_a_cleanup_failure_is_recorded_and_settles_nothing_else(tmp_path):
    """A failing removal is the telemetry's problem, not the review's:
    the post stays posted, the job settles DONE, and the gap is named on
    the record. Mutant: the failure propagated, which would fail a
    review whose comment already landed."""
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())

    def broken(repo: str, number: int, identity: str) -> None:
        raise RuntimeError("github down")

    job = _queued_job(board)
    worker = _worker(board, tmp_path, cleaner=broken, telemetry=telemetry)
    worker._publish(job, REPORT)
    assert job.state is JobState.DONE
    failures = [
        e for e in telemetry.events if e.step == "review request removal failed"
    ]
    assert len(failures) == 1
    assert failures[0].status == ERROR
    assert "github down" in failures[0].error


def test_a_job_without_a_request_removes_nothing(tmp_path):
    """The event-driven reviews and the comment-triggered ones carry no
    pending review request: no removal call, no record."""
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int, str]] = []
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    worker = _worker(board, tmp_path, cleaner=lambda *call: seen.append(call))
    worker._publish(job, REPORT)
    assert seen == []


def test_an_already_posted_head_still_removes_the_request(tmp_path):
    """A head whose review landed in a previous run -- the process died
    between the post and the cleanup -- still gets its pending request
    removed when the retry finds the review already there: the request
    has been served."""
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int, str]] = []
    job = _queued_job(board)
    worker = _worker(
        board,
        tmp_path,
        publisher=lambda event, report: True,
        cleaner=lambda *call: seen.append(call),
    )
    worker._publish(job, REPORT)
    assert seen == [(REPO, 7, DECOY)]


def test_no_cleaner_configured_removes_nothing(tmp_path):
    """A deployment whose publisher is not the cleanup-capable poster --
    or the tests' direct constructions -- removes nothing, and the
    review posts exactly as before."""
    board = Board(tmp_path / "queue.json")
    job = _queued_job(board)
    worker = _worker(board, tmp_path)
    worker._publish(job, REPORT)
    assert job.state is JobState.DONE


def test_the_requested_reviewer_survives_a_save_and_reload(tmp_path):
    """The identity rides the queue file: a process restart between the
    request and the post still knows which pending request the finished
    review owns. Mutant: the field dropped from the persisted job,
    which forgets the cleanup across a restart."""
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(EVENT, requested_reviewer="team:my-org/atlas-review")
    reloaded = Board(path)
    job = reloaded.claim()
    assert job is not None
    assert job.requested_reviewer == "team:my-org/atlas-review"


def test_the_poster_removes_a_login_request_with_the_posting_token(tmp_path):
    """The removal is a DELETE of the requested reviewer, sent with the
    posting token's pull_requests: write -- the only write the token
    holds, and the only one the removal needs."""
    transport = _Transport()
    poster = ReviewPoster(
        transport,
        _Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
    )
    poster.remove_requested_reviewer(REPO, 7, DECOY)
    deletes = [call for call in transport.calls if call[0] == "DELETE"]
    assert len(deletes) == 1
    delete = deletes[0]
    assert delete[1].endswith(f"/repos/{REPO}/pulls/7/requested_reviewers")
    body = json.loads(delete[2] or "{}")
    assert body == {"reviewers": [DECOY]}
    assert delete[3].get("Authorization") == "Bearer ghs_posting"


def test_the_poster_removes_a_team_request_by_slug(tmp_path):
    transport = _Transport()
    poster = ReviewPoster(
        transport,
        _Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
    )
    poster.remove_requested_reviewer(REPO, 7, "team:my-org/atlas-review")
    delete = next(call for call in transport.calls if call[0] == "DELETE")
    body = json.loads(delete[2] or "{}")
    assert body == {"team_reviewers": ["atlas-review"]}


def test_a_request_already_gone_is_silence_and_a_real_failure_raises(tmp_path):
    """404 and 422 mean the pending request is already gone -- the
    ordinary race, not a failure. Any other refusal raises, and the
    worker records it. Mutant: every status swallowed, which would hide
    a permission loss behind success-looking silence."""
    for status in (404, 422):
        transport = _Transport(status=status)
        poster = ReviewPoster(
            transport,
            _Tokens(),
            PostLedger(tmp_path / f"posted-{status}.json"),
            lambda text: text,
        )
        poster.remove_requested_reviewer(REPO, 7, DECOY)
    transport = _Transport(status=403)
    poster = ReviewPoster(
        transport,
        _Tokens(),
        PostLedger(tmp_path / "posted-403.json"),
        lambda text: text,
    )
    try:
        poster.remove_requested_reviewer(REPO, 7, DECOY)
    except PostAuthError:
        pass
    else:
        raise AssertionError("a 403 removal must not pass as done")


def test_main_hands_the_serve_the_posters_cleanup(tmp_path, monkeypatch):
    """The wiring: the cleaner serve gives the worker is the poster's
    own removal method, so the token that posted the review is the one
    that un-pins the request. Mutant: a serve call with no cleaner,
    where every native request's pin survives its own review."""
    import atlas_reviewer.service as service_mod
    import atlas_reviewer.service_post as post_mod

    seen: dict[str, object] = {}

    def serve_stub(config, env, **kwargs):
        seen.update(kwargs)
        return 0

    class _Poster:
        def post(self, event, report):
            return False

        def credential_secrets(self):
            return ()

        def remove_requested_reviewer(self, repo, number, identity):
            return None

    monkeypatch.setattr(service_mod, "serve", serve_stub)
    monkeypatch.setattr(post_mod, "publisher_from_env", lambda *a, **k: _Poster())
    import atlas_reviewer.service_status as status_mod

    class _Status:
        def publish(self, *args, **kwargs):
            return ""

        def secrets(self):
            return ()

    monkeypatch.setattr(
        status_mod, "status_publisher_from_env", lambda *a, **k: _Status()
    )
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": "webhook-secret-value",
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
    }
    assert service_mod.main(env=env) == 0
    cleaner = seen.get("request_cleaner")
    assert cleaner is not None
    assert cleaner.__name__ == "remove_requested_reviewer"
