import dataclasses
import hashlib
import hmac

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
from datetime import UTC, datetime, timedelta

import pytest

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.service import (
    NO_ADMISSION_DEPS,
    CommentHead,
    PostAuthError,
    ServiceConfig,
    Worker,
    handle_delivery,
)
from atlas_reviewer.service_post import PostLedger, ReviewPoster, post_key
from atlas_reviewer.service_queue import Board, Enqueue, JobState, QueueError
from atlas_reviewer.service_run import ReviewReport, ReviewRun, run_dir
from atlas_reviewer.telemetry import ERROR, Telemetry

SECRET = "webhook-secret-value"
SHA = "b" * 40
REPO = "brandondees/code-quality-atlas"
DECOY = "code-quality-atlas"
APP_SLUG = "code-quality-atlas"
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
    """One recorded request per call, one canned reply. The pull read
    answers with the current head the currency gate compares against."""

    def __init__(self, status: int = 204, head_sha: str = SHA) -> None:
        self.status = status
        self.head_sha = head_sha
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
        if method == "GET" and "/pulls/" in url:
            return HttpResponse(
                200,
                {"Content-Type": "application/json"},
                json.dumps({"head": {"sha": self.head_sha}}).encode(),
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


def _poster(tmp_path, transport, *, posted: bool = True):
    """A poster over a fake transport, whose ledger records the head's
    review as posted when ``posted`` is set -- the state the cleanup's
    own gate reads."""
    poster = ReviewPoster(
        transport,
        _Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
    )
    if posted:
        poster._ledger.record(post_key(EVENT), 9)
    return poster


def _native_headers(body: bytes) -> dict[str, str]:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {
        "X-GitHub-Event": "pull_request",
        "X-Hub-Signature-256": f"sha256={digest}",
    }


def _deliver_native(
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker,
    telemetry: Telemetry,
    sha: str = SHA,
):
    """One native ``review_requested`` delivery for the test's head,
    whose sender passes a policy line that needs no lookup."""
    payload = {
        "action": "review_requested",
        "pull_request": {
            "number": 7,
            "state": "open",
            "draft": False,
            "head": {"sha": sha},
            "base": {"ref": "main", "repo": {"full_name": REPO}},
            "updated_at": "2026-12-02T20:00:00Z",
        },
        "repository": {
            "full_name": REPO,
            "default_branch": "main",
            "owner": {"login": "brandondees", "type": "User"},
        },
        "sender": {"login": "maintainer-1"},
        "requested_reviewer": {"login": DECOY},
        "installation": {"id": 42},
    }
    body = json.dumps(payload).encode()
    return handle_delivery(
        "POST",
        "/webhook",
        _native_headers(body),
        body,
        config,
        board,
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS,
            worker=worker,
            comment_head_reader=lambda repo, number: CommentHead(SHA, "open", False),
            admission_reader=lambda repo, branch: (
                b"review_requesters: user:maintainer-1\n"
            ),
            telemetry=telemetry,
        ),
    )


def _queued_job(board, *, requested_reviewer: str | None = DECOY):
    board.enqueue(EVENT, requested_reviewer=requested_reviewer or "")
    job = board.claim()
    assert job is not None
    return job


def test_a_successful_post_removes_the_pending_request(tmp_path):
    """The head the native request triggered is served: the decoy's
    pending review request is removed with the posting token, best
    effort, and the removal is recorded. The removal runs before the
    settle: a crash between the two leaves the job posting, and the
    already-posted retry heals it -- the reverse order would lose the
    identity to the trimmed job and leave the pin forever. Mutant: no
    cleanup call, which leaves the decoy pinned as \"review
    requested\" forever; the cleanup after the settle, which the state
    snapshot catches."""
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[PrEvent, str]] = []
    states: list[tuple] = []
    telemetry = Telemetry(SystemClock())

    def cleaner(event, identity):
        seen.append((event, identity))
        states.append(board.states())
        return True

    job = _queued_job(board)
    worker = _worker(board, tmp_path, cleaner=cleaner, telemetry=telemetry)
    worker._publish(job, REPORT)
    assert job.state is JobState.DONE
    assert seen == [(EVENT, DECOY)]
    # The pin came off while the job was still posting -- before the
    # settle that would otherwise lose the identity on a crash.
    assert states == [((SHA, JobState.POSTING),)]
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


def test_a_refused_send_records_the_request_it_keeps(tmp_path):
    """A refused send that carries a requested identity names the pin it
    leaves (issue #1087): one \"review request kept\" record with the
    reviewer, and no call to the cleaner. Mutant: the refused branch
    returning with no record, which leaves the last word on the pin to
    whatever \"attached\" record came before it."""
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    job = _queued_job(board)
    refused = replace(REPORT, review_error="KEY_AUTH_REFUSED")
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    worker._publish(job, refused)
    assert job.state is JobState.DONE
    assert seen == []
    kept = [e for e in telemetry.events if e.step == "review request kept"]
    assert len(kept) == 1
    assert kept[0].fields.get("reviewer") == DECOY


def test_an_attach_after_a_refused_sends_read_goes_to_the_remover(tmp_path):
    """A refused send closes the attach decision like a served one
    (issue #1087): a re-request landing after its cleanup step, while
    the job is still posting, is not recorded as attached to a send
    that removes nothing. It goes to the remover, whose answer is the
    record. Mutant: the refused branch returning before the final read,
    which records \"review request attached\" and never asks the
    remover."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: seen.append((event, identity)) and False,
        telemetry=telemetry,
    )
    assert board.begin_post(job) is True
    refused = replace(REPORT, review_error="KEY_AUTH_REFUSED")
    worker._cleanup_request(job, refused, {})
    assert job.state is JobState.POSTING
    worker.attach_or_remove_request(EVENT, DECOY)
    assert job.requested_reviewer == ""
    assert seen == [(EVENT, DECOY)]
    steps = [e.step for e in telemetry.events]
    assert "review request attached" not in steps
    assert steps.count("review request kept") == 1


def test_a_cleanup_failure_is_recorded_and_settles_nothing_else(tmp_path):
    """A failing removal is the telemetry's problem, not the review's:
    the post stays posted, the job settles DONE, and the gap is named on
    the record. Mutant: the failure propagated, which would fail a
    review whose comment already landed."""
    board = Board(tmp_path / "queue.json")
    telemetry = Telemetry(SystemClock())

    def broken(event: PrEvent, identity: str) -> None:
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
    seen: list[tuple[PrEvent, str]] = []
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
    )
    worker._publish(job, REPORT)
    assert seen == []


def test_an_already_posted_head_still_removes_the_request(tmp_path):
    """A head whose review landed in a previous run -- the process died
    between the post and the cleanup -- still gets its pending request
    removed when the retry finds the review already there: the request
    has been served."""
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[PrEvent, str]] = []
    job = _queued_job(board)
    worker = _worker(
        board,
        tmp_path,
        publisher=lambda event, report: True,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
    )
    worker._publish(job, REPORT)
    assert seen == [(EVENT, DECOY)]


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
    poster = _poster(tmp_path, transport)
    assert poster.remove_requested_reviewer(EVENT, DECOY) is True
    deletes = [call for call in transport.calls if call[0] == "DELETE"]
    assert len(deletes) == 1
    delete = deletes[0]
    assert delete[1].endswith(f"/repos/{REPO}/pulls/7/requested_reviewers")
    body = json.loads(delete[2] or "{}")
    assert body == {"reviewers": [DECOY]}
    assert delete[3].get("Authorization") == "Bearer ghs_posting"


def test_the_poster_removes_a_team_request_by_slug(tmp_path):
    transport = _Transport()
    poster = _poster(tmp_path, transport)
    assert poster.remove_requested_reviewer(EVENT, "team:my-org/atlas-review") is True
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
        poster = _poster(tmp_path, transport)
        assert poster.remove_requested_reviewer(EVENT, DECOY) is True
    transport = _Transport(status=403)
    poster = _poster(tmp_path, transport)
    try:
        poster.remove_requested_reviewer(EVENT, DECOY)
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

        def remove_requested_reviewer(self, event, identity):
            return True

        def publish_fallback(self, event, report):
            return (), ""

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
    fallback = seen.get("post_fallback")
    assert fallback is not None
    assert fallback.__name__ == "publish_fallback"


def test_the_removal_fires_only_for_a_posted_head(tmp_path):
    """The remover's own gate: a head whose review the poster has not
    recorded as posted -- a duplicate re-request of a superseded or
    failed head, a retry that never landed -- removes nothing and says
    so, so the caller cannot un-pin a request nobody answered. Mutant:
    the gate removed, which deletes a reviewer request for a head the
    service never reviewed."""
    transport = _Transport()
    poster = _poster(tmp_path, transport, posted=False)
    assert poster.remove_requested_reviewer(EVENT, DECOY) is False
    assert [c for c in transport.calls if c[0] == "DELETE"] == []


def test_a_duplicate_request_attaches_to_the_active_job(tmp_path):
    """A native re-request of a head the queue already holds -- the
    comment-triggered job that is queued for the same commit -- is a
    duplicate delivery, and the identity it named rides to the active
    job: that job's own post removes the pin. Mutant: the identity
    dropped on the duplicate path, which leaves the pin on a head the
    service is about to review anyway."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    telemetry = Telemetry(SystemClock())
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: True,
        telemetry=telemetry,
    )
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
        app_slug=APP_SLUG,
        request_logins=frozenset({DECOY}),
    )
    result = _deliver_native(config, board, worker=worker, telemetry=telemetry)
    assert result.body == b"duplicate\n"
    assert job.requested_reviewer == DECOY
    records = [e for e in telemetry.events if e.step == "review request attached"]
    assert len(records) == 1


def test_a_re_request_of_a_settled_head_goes_to_the_cleaner(tmp_path):
    """A native re-request of a head with no active job -- its review
    already settled -- goes straight to the remover, which fires only
    when the poster has the head's review recorded as posted. The
    remover's own ledger gate decides; this test pins that the handler
    hands the settled head to it instead of dropping the identity."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    assert board.settle(job, JobState.DONE)[0] is JobState.DONE
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
        app_slug=APP_SLUG,
        request_logins=frozenset({DECOY}),
    )
    result = _deliver_native(config, board, worker=worker, telemetry=telemetry)
    assert result.body == b"duplicate\n"
    assert seen == [(EVENT, DECOY)]
    records = [e for e in telemetry.events if e.step == "review request removed"]
    assert len(records) == 1


def test_a_stale_re_request_leaves_the_request_alone(tmp_path):
    """A native re-request of a superseded head is stale: a newer head
    owns the pull request's review queue, and the pin is that head's
    question -- the identity is deliberately not attached and the
    remover is not called. The case is named in the decision record and
    the runbook rather than plumbed."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    newer = PrEvent(REPO, 7, "c" * 40)
    assert board.enqueue(newer, at=datetime.now(UTC) + timedelta(seconds=1)) is (
        Enqueue.QUEUED
    )
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    config = ServiceConfig(
        secret=SECRET,
        allowlist=frozenset({REPO}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
        app_slug=APP_SLUG,
        request_logins=frozenset({DECOY}),
    )
    result = _deliver_native(config, board, worker=worker, telemetry=telemetry)
    assert result.body == b"stale\n"
    assert seen == []


def test_the_kept_heads_race_install_carries_the_identity(tmp_path):
    """When the keep decision races a review that settled first, the
    head is installed on the spot -- and the identity the native
    request named rides into that install, so the post that serves the
    head removes the pin. Mutant: the race branch installing without
    the identity, which posts for the requested head and leaves the
    request pinned."""
    board = Board(tmp_path / "queue.json")
    assert board.keep_head(EVENT, requested_reviewer=DECOY) is Enqueue.QUEUED
    job = board.claim()
    assert job is not None
    assert job.requested_reviewer == DECOY


@pytest.mark.file_queue
def test_a_bad_requested_reviewer_record_names_itself(tmp_path):
    """A queue file whose job carries a non-string pending-reviewer
    field is refused with its own message, not the retry record's: the
    operator reading the error should see which field is bad."""
    path = tmp_path / "queue.json"
    path.write_text(
        json.dumps(
            {
                "jobs": [
                    {
                        "repo": REPO,
                        "pr": 7,
                        "sha": SHA,
                        "state": "queued",
                        "superseded": False,
                        "attempts": 0,
                        "retry_at": 0,
                        "delta_from": "",
                        "requested_reviewer": 42,
                    }
                ],
                "seen": [],
                "heads": [],
                "pending": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(QueueError) as excinfo:
        Board(path)
    assert "requested-reviewer" in str(excinfo.value)


def test_an_attach_mid_send_is_honored_before_the_final_read(tmp_path):
    """A native request landing while the job is inside its send, but
    before the send has taken its final read, attaches: the in-flight
    send's own final read carries it. This replaces the round-2
    refusal, whose kept-pin window round 4 closed. Mutant: the POSTING
    refusal kept, which leaves the pin pending after the review
    posts."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT, requested_reviewer="")
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    assert board.attach_requested_reviewer(EVENT, DECOY) == ("attached", "")
    assert job.requested_reviewer == DECOY


def test_an_attach_does_not_overwrite_a_different_identity(tmp_path):
    """Two configured identities can be requested on the same head, and
    the second attach must not silently overwrite the first: the job's
    post removes the identity it carries, so an overwrite would leave
    the first identity's pin behind. The refused identity is the
    caller's to name on the telemetry. Mutant: the overwrite, which
    trades one surviving pin for another silently."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT, requested_reviewer="first-decoy")
    job = board.claim()
    assert job is not None
    assert board.attach_requested_reviewer(EVENT, DECOY) == (
        "conflict",
        "first-decoy",
    )
    assert job.requested_reviewer == "first-decoy"


def test_an_attach_of_the_carried_identity_still_attaches(tmp_path):
    """A re-request of the identity the job already carries is the same
    request delivered twice: it attaches cleanly, and the save is the
    only cost."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT, requested_reviewer=DECOY)
    job = board.claim()
    assert job is not None
    assert board.attach_requested_reviewer(EVENT, DECOY) == ("attached", "")
    assert job.requested_reviewer == DECOY


def test_a_conflicting_request_names_the_identity_it_drops(tmp_path):
    """The duplicate path's conflict outcome: the job keeps the identity
    its post will remove, the refused one is named on the telemetry
    beside the decision, and the remover is not called -- the head is
    not settled, so the ledger gate would only refuse. Mutant: the
    conflict silently overwritten, or silently dropped without a
    record."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT, requested_reviewer="first-decoy")
    job = board.claim()
    assert job is not None
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    worker.attach_or_remove_request(EVENT, DECOY)
    assert job.requested_reviewer == "first-decoy"
    assert seen == []
    conflicts = [e for e in telemetry.events if e.step == "review request conflict"]
    assert len(conflicts) == 1
    assert conflicts[0].fields.get("reviewer") == DECOY
    assert conflicts[0].fields.get("held") == "first-decoy"


def test_an_attach_after_the_send_read_is_refused_into_the_remover(tmp_path):
    """The duplicate path on a posting job once the send has taken its
    final read: the attach is refused -- the decision is closed -- into
    the remover, whose ledger gate, the head having just posted,
    removes the pin the refused request left. Mutant: the attach
    allowed after the read, which records \"attached\" over a pin
    nothing will remove."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    worker = _worker(
        board,
        tmp_path,
        publisher=lambda event, report: False,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    assert board.begin_post(job) is True
    assert board.begin_cleanup(job) == ""
    worker.attach_or_remove_request(EVENT, DECOY)
    assert seen == [(EVENT, DECOY)]
    records = [e for e in telemetry.events if e.step == "review request removed"]
    assert len(records) == 1


def test_a_kept_pin_is_recorded(tmp_path):
    """A remover that reports the pin untouched -- the head's review is
    not in the posted ledger -- records the survival as a decision, not
    a silence: the pin's fate is visible on the telemetry either way.
    Mutant: the False answer swallowed, which records \"removed\" over a
    pin that is still there."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    assert board.settle(job, JobState.DONE)[0] is JobState.DONE
    telemetry = Telemetry(SystemClock())
    worker = _worker(
        board, tmp_path, cleaner=lambda event, identity: False, telemetry=telemetry
    )
    worker.attach_or_remove_request(EVENT, DECOY)
    kept = [e for e in telemetry.events if e.step == "review request kept"]
    assert len(kept) == 1
    assert kept[0].fields.get("reviewer") == DECOY


def test_a_failed_heads_re_request_rides_the_retry_install(tmp_path):
    """A native re-request of a failed head is not a duplicate at all:
    the retry install takes the identity, so the re-run's post removes
    the pin -- which is why the settled path's docstring must not claim
    a failed head's pin stays. Mutant: the retry install dropping the
    identity, which leaves the pin after the re-run posts."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    assert board.settle(job, JobState.FAILED)[0] is JobState.FAILED
    assert board.enqueue(EVENT, requested_reviewer=DECOY) is Enqueue.QUEUED
    retry = next(j for j in board._jobs if j.state is JobState.QUEUED)
    assert retry.requested_reviewer == DECOY


class _RaisingTelemetry(Telemetry):
    """A telemetry whose log write dies on one step: the cleanup
    records must survive it, because a decision a log failure can
    overturn is not a decision."""

    def __init__(self, boom_step: str) -> None:
        super().__init__(SystemClock())
        self.boom_step = boom_step

    def record(self, service, step, fields, **kwargs):
        if step == self.boom_step:
            raise RuntimeError("sink full")
        return super().record(service, step, fields, **kwargs)


def test_a_cleanup_record_failure_does_not_unsettle_the_post(tmp_path):
    """The telemetry record that says the pin came off must not be able
    to change the posted review's terminal outcome: a log write that
    raises leaves the job DONE, not FAILED with an internal error over
    a review that is already on the pull request. Mutant: the record
    unguarded, which fails the job after its review posted."""
    board = Board(tmp_path / "queue.json")
    job = _queued_job(board)
    telemetry = _RaisingTelemetry("review request removed")
    worker = _worker(
        board,
        tmp_path,
        cleaner=lambda event, identity: True,
        telemetry=telemetry,
    )
    worker._publish(job, REPORT)
    assert job.state is JobState.DONE


def test_a_cleanup_failure_record_failure_also_keeps_the_post_done(tmp_path):
    """The failure branch's own record is inside the same isolation: a
    log write that raises while recording the removal's failure still
    leaves the job DONE. Mutant: the except branch's record unguarded,
    which turns a swallowed cleanup failure back into a job failure."""
    board = Board(tmp_path / "queue.json")
    job = _queued_job(board)
    telemetry = _RaisingTelemetry("review request removal failed")

    def broken(event: PrEvent, identity: str) -> None:
        raise RuntimeError("github down")

    worker = _worker(board, tmp_path, cleaner=broken, telemetry=telemetry)
    worker._publish(job, REPORT)
    assert job.state is JobState.DONE


def test_an_old_ledger_entry_cannot_authorize_a_newer_requests_cleanup(tmp_path):
    """The ledger records that a head was once posted; removal also
    needs that head to still be the pull request's current one. A
    delayed re-request of an old head must not remove the pin a newer
    request left pending -- the requested-reviewers list is the pull
    request's, not a commit's. Mutant: the current-head gate removed,
    which deletes the newer request's pin on the old head's
    authorization."""
    transport = _Transport(head_sha="c" * 40)
    poster = _poster(tmp_path, transport)
    assert poster.remove_requested_reviewer(EVENT, DECOY) is False
    assert [call for call in transport.calls if call[0] == "DELETE"] == []


def test_the_remover_still_fires_for_the_current_head(tmp_path):
    """The current-head gate preserves the ordinary removal: the head
    the ledger names is still the pull request's head, the read
    confirms it, and the DELETE goes out."""
    transport = _Transport()
    poster = _poster(tmp_path, transport)
    assert poster.remove_requested_reviewer(EVENT, DECOY) is True
    assert len([call for call in transport.calls if call[0] == "DELETE"]) == 1


def test_an_attach_mid_send_is_honored_by_the_sends_final_read(tmp_path):
    """A native request landing while the job is inside its send
    attaches: the send's final read of the identity is the queue's own
    -- taken under the queue lock together with the decision that the
    read is final -- so an attach landing before that read is honored
    and removed by the in-flight send itself. Mutant: the POSTING
    refusal kept, which leaves the pin pending after the review
    posts."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT, requested_reviewer="")
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    assert board.attach_requested_reviewer(EVENT, DECOY) == ("attached", "")
    assert job.requested_reviewer == DECOY


def test_an_attach_after_the_final_read_falls_to_the_remover(tmp_path):
    """Once the send has taken its final read, the decision is closed:
    the attach is refused into the remover, whose ledger gate -- the
    head was just posted -- removes the pin the refused request left.
    Mutant: the attach allowed after the read, which records
    \"attached\" over a pin nothing will remove."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    assert board.begin_post(job) is True
    assert board.begin_cleanup(job) == ""
    assert board.attach_requested_reviewer(EVENT, DECOY) == ("none", "")
    assert job.requested_reviewer == ""


def test_a_mid_send_attach_is_removed_by_the_send(tmp_path):
    """The end-to-end shape of the coordination: an attach landing
    while the publisher runs is on the job by the time the send takes
    its final read, and the send itself removes the pin before it
    settles. Mutant: the final read taken before the publisher ran, or
    the attach refused mid-send -- either leaves the pin on a posted
    review."""
    board = Board(tmp_path / "queue.json")
    job = _queued_job(board, requested_reviewer="")
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []

    def publisher(event, report):
        assert board.attach_requested_reviewer(EVENT, DECOY) == ("attached", "")
        return False

    worker = _worker(
        board,
        tmp_path,
        publisher=publisher,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    worker._publish(job, REPORT)
    assert seen == [(EVENT, DECOY)]
    assert job.state is JobState.DONE


def test_an_attach_after_the_send_read_is_removed_by_the_remover(tmp_path):
    """The worker-level fall-through: a duplicate whose attach lands
    after the send's final read goes to the remover, which -- the head
    being posted by then -- removes the pin the request left."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    telemetry = Telemetry(SystemClock())
    seen: list[tuple[PrEvent, str]] = []
    worker = _worker(
        board,
        tmp_path,
        publisher=lambda event, report: False,
        cleaner=lambda event, identity: seen.append((event, identity)) or True,
        telemetry=telemetry,
    )
    assert board.begin_post(job) is True
    assert board.begin_cleanup(job) == ""
    worker.attach_or_remove_request(EVENT, DECOY)
    assert seen == [(EVENT, DECOY)]
    records = [e for e in telemetry.events if e.step == "review request removed"]
    assert len(records) == 1
