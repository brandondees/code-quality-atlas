# SPDX-License-Identifier: MIT
"""A review the App may not post degrades instead of failing (D1262):
the refusal is not retried, the review goes to a check run or a commit
status where the App still may, and the service log keeps the gap -- and
the findings, when no channel took them."""

import json
from pathlib import Path

import pytest

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_auth import (
    POST_PERMISSIONS,
    POST_WRITABLE,
    AppInstallationTokens,
    MintError,
    PermissionRefusedError,
)
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.service import (
    PostAuthError,
    PostPermissionRefused,
    RateLimited,
    Worker,
    _logged_findings,
    before_send,
)
from atlas_reviewer.service_post import (
    FALLBACK_CHECK_NAME,
    FALLBACK_STATUS_CONTEXT,
    PostLedger,
    ReviewPoster,
)
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.service_run import ReviewReport, ReviewRun
from atlas_reviewer.service_status import FAILED, POST_REFUSED, STARTED
from atlas_reviewer.telemetry import Telemetry

SHA = "e" * 40
REPO = "brandondees/code-quality-atlas"
EVENT = PrEvent(REPO, 7, SHA)
FINDING = "**L1-F1** [minor, defect] calc.py:2 (lens): rounds before summing."
REPORT = ReviewReport(
    lenses_run=("tracing-correctness-and-invariants",),
    lenses_not_run=(),
    files_note="Diff coverage after the model calls: FULL.",
    files_not_read=(),
    limit_stops=(),
    cost_lines=(),
    recommended_event="COMMENT",
    coverage_complete=True,
    findings=(FINDING,),
)


@pytest.fixture(autouse=True)
def _pre_create_hook_is_set():
    token = before_send.set(lambda: True)
    yield
    before_send.reset(token)


class Tokens:
    def __init__(self, value: str = "ghs_test", error: Exception | None = None):
        self.value, self.error = value, error
        self.minted = 0

    def token(self) -> str:
        self.minted += 1
        if self.error is not None:
            raise self.error
        return self.value


class GitHub:
    """GitHub's REST surface the poster touches, with each write's answer
    set per endpoint."""

    def __init__(self, *, review=200, check=201, status=201, mint=None):
        self.review, self.check, self.status = review, check, status
        self.mint = mint
        self.calls: list[tuple[str, str, dict[str, object] | None, str]] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        payload = json.loads(body) if body else None
        self.calls.append((method, url, payload, headers.get("Authorization", "")))
        if url.endswith("/access_tokens"):
            status, data = self.mint
            return HttpResponse(status, {}, json.dumps(data).encode())
        if method == "GET":
            return HttpResponse(200, {}, b"[]")
        if url.endswith("/check-runs"):
            return HttpResponse(self.check, {}, b'{"id": 41}')
        if "/statuses/" in url:
            return HttpResponse(self.status, {}, b'{"id": 42}')
        return HttpResponse(self.review, {}, b'{"id": 9}')

    def writes(self, fragment: str) -> list[dict[str, object]]:
        return [
            payload or {}
            for method, url, payload, _ in self.calls
            if method == "POST" and fragment in url
        ]


def _poster(tmp_path: Path, github: GitHub, **kwargs) -> ReviewPoster:
    return ReviewPoster(
        github,
        kwargs.pop("tokens", Tokens()),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text.replace("sk-secret", "[redacted]"),
        bot_login="code-quality-atlas[bot]",
        **kwargs,
    )


def _minting_tokens(github: GitHub) -> AppInstallationTokens:
    return AppInstallationTokens(
        github,
        SystemClock(),
        app_id="5648875",
        private_key="not-used",
        installation_id=1,
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        encode=lambda claims, key: "jwt",
    )


# -- the poster names the refusal --


def test_a_token_minted_without_the_write_is_a_permission_refusal(tmp_path):
    """The installation narrowed its grant: the mint is served, read-only.
    Mutant: the refusal left a plain BoundaryError, which the worker
    retries five times over two minutes and then loses."""
    github = GitHub(
        mint=(
            201,
            {
                "token": "ghs_x",
                "expires_at": "2999-01-01T00:00:00Z",
                "permissions": {"pull_requests": "read"},
            },
        )
    )
    poster = _poster(tmp_path, github, tokens=_minting_tokens(github))
    with pytest.raises(PostPermissionRefused, match="pull_requests=write"):
        poster.post(EVENT, REPORT)
    assert github.writes("/reviews") == []


@pytest.mark.parametrize("status", [403, 404, 422])
def test_a_mint_the_installation_refuses_is_a_permission_refusal(tmp_path, status):
    """422 is GitHub's answer to a permission the installation was not
    granted; 403 and 404 a refused or missing installation."""
    github = GitHub(mint=(status, {"message": "refused"}))
    poster = _poster(tmp_path, github, tokens=_minting_tokens(github))
    with pytest.raises(PostPermissionRefused, match=f"HTTP {status}"):
        poster.post(EVENT, REPORT)


def test_a_mint_secondary_limit_still_waits(tmp_path):
    github = GitHub(mint=(403, {"message": "You have exceeded a secondary rate limit"}))
    poster = _poster(tmp_path, github, tokens=_minting_tokens(github))
    with pytest.raises(RateLimited):
        poster.post(EVENT, REPORT)


def test_a_mint_401_stays_an_auth_failure_and_is_not_a_permission_refusal(tmp_path):
    """A bad App key fails every channel's mint alike; it is not degraded."""
    github = GitHub(mint=(401, {}))
    poster = _poster(tmp_path, github, tokens=_minting_tokens(github))
    with pytest.raises(PostAuthError) as caught:
        poster.post(EVENT, REPORT)
    assert not isinstance(caught.value, PostPermissionRefused)


def test_a_403_on_the_review_create_is_a_permission_refusal(tmp_path):
    """ "Resource not accessible by integration": GitHub refusing this token
    the endpoint, with no rate-limit header."""
    github = GitHub(review=403)
    with pytest.raises(PostPermissionRefused, match="HTTP 403"):
        _poster(tmp_path, github).post(EVENT, REPORT)


# -- the fallback channels --


def test_the_fallback_publishes_the_scrubbed_review_as_a_neutral_check_run(tmp_path):
    github = GitHub()
    report = ReviewReport(**{**REPORT.__dict__, "findings": (FINDING + " sk-secret",)})
    poster = _poster(
        tmp_path, github, check_tokens=Tokens("ghs_check"), status_tokens=Tokens()
    )
    landed, errors = poster.publish_fallback(EVENT, report)
    assert (landed, errors) == (("check run",), "")
    [check] = github.writes("/check-runs")
    assert check["name"] == FALLBACK_CHECK_NAME
    assert check["head_sha"] == SHA
    assert check["conclusion"] == "neutral"
    output = check["output"]
    assert isinstance(output, dict)
    assert "rounds before summing" in output["text"]
    assert "sk-secret" not in json.dumps(check)
    assert github.calls[-1][1].startswith(
        "https://api.github.com/repos/brandondees/code-quality-atlas/"
    )
    assert github.calls[-1][3] == "Bearer ghs_check"
    # The commit status is the next channel, not a second copy.
    assert github.writes("/statuses/") == []


def test_an_oversized_review_is_cut_to_the_check_run_cap_in_bytes(tmp_path):
    """The cap's unit may be bytes, so multi-byte text is cut by bytes, on
    a line boundary."""
    github = GitHub()
    finding = "é" * 200
    report = ReviewReport(
        **{**REPORT.__dict__, "findings": tuple(finding for _ in range(300))}
    )
    poster = _poster(tmp_path, github, check_tokens=Tokens())
    poster.publish_fallback(EVENT, report)
    [check] = github.writes("/check-runs")
    output = check["output"]
    assert isinstance(output, dict)
    text = output["text"]
    assert isinstance(text, str)
    assert len(text.encode("utf-8")) <= 65535
    assert len(text) > 1000
    assert text.endswith("the rest is not shown._")


def test_a_transient_check_run_failure_does_not_fall_through(tmp_path):
    """A 5xx is not a refusal: the count-only commit status must not stand
    in for a check run that could carry the findings. Mutant: every
    failure falls through, and the job settles done with the findings in
    neither GitHub nor the log."""
    github = GitHub(check=502)
    poster = _poster(tmp_path, github, check_tokens=Tokens(), status_tokens=Tokens())
    landed, errors = poster.publish_fallback(EVENT, REPORT)
    assert landed == ()
    assert errors == "check run: BoundaryError: HTTP 502"
    assert github.writes("/statuses/") == []


def test_a_refused_checks_mint_falls_through_to_the_commit_status(tmp_path):
    github = GitHub(mint=(422, {"message": "not granted"}))
    poster = _poster(
        tmp_path, github, check_tokens=_minting_tokens(github), status_tokens=Tokens()
    )
    landed, errors = poster.publish_fallback(EVENT, REPORT)
    assert landed == ("commit status",)
    assert errors == "check run: refused: token mint HTTP 422"


def test_a_head_the_check_run_already_took_is_not_written_again(tmp_path):
    github = GitHub()
    poster = _poster(tmp_path, github, check_tokens=Tokens())
    poster.publish_fallback(EVENT, REPORT)
    assert poster.publish_fallback(EVENT, REPORT) == (("check run",), "")
    assert len(github.writes("/check-runs")) == 1


def test_a_refused_check_run_falls_back_to_a_commit_status(tmp_path):
    github = GitHub(check=403)
    poster = _poster(tmp_path, github, check_tokens=Tokens(), status_tokens=Tokens())
    landed, errors = poster.publish_fallback(EVENT, REPORT)
    assert landed == ("commit status",)
    assert errors == "check run: refused: HTTP 403"
    [status] = github.writes(f"/statuses/{SHA}")
    assert status["context"] == FALLBACK_STATUS_CONTEXT
    assert status["state"] == "success"
    description = status["description"]
    assert isinstance(description, str)
    assert len(description) <= 140
    assert "1 finding(s)" in description


def test_no_channel_the_app_grants_returns_every_refusal(tmp_path):
    github = GitHub()
    poster = _poster(
        tmp_path,
        github,
        check_tokens=Tokens(
            error=PermissionRefusedError("minted token did not grant checks=write")
        ),
        status_tokens=Tokens(
            error=MintError(
                "GitHub App token mint: HTTP 422", HttpResponse(422, {}, b"")
            )
        ),
    )
    landed, errors = poster.publish_fallback(EVENT, REPORT)
    assert landed == ()
    assert "check run: refused: minted token did not grant checks=write" in errors
    assert "commit status: refused: token mint HTTP 422" in errors
    assert [c for c in github.calls if c[0] == "POST"] == []


# -- the worker degrades instead of retrying --


class RecordingStatus:
    def __init__(self) -> None:
        self.updates: list[tuple[str, str, bool]] = []

    def publish(self, event, phase, reason="", *, covered_by_post=False):
        self.updates.append((phase, reason, covered_by_post))
        return ""


def _worker(tmp_path, publisher, fallback, status=None):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    worker = Worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        Telemetry(SystemClock()),
        publisher,
        state_root=tmp_path,
        status=status,
        post_fallback=fallback,
    )
    return board, worker


def _refusing(event, report):
    raise PostPermissionRefused("GitHub App token mint HTTP 422")


def _refused_events(worker):
    return [e for e in worker._telemetry.events if e.step == "review post refused"]


def test_a_refused_post_that_a_fallback_took_settles_done_without_a_retry(tmp_path):
    calls: list[int] = []

    def fallback(event, report):
        calls.append(1)
        return ("check run",), ""

    status = RecordingStatus()
    board, worker = _worker(tmp_path, _refusing, fallback, status)
    assert worker.run_one() is True
    worker._retry_post()
    assert calls == [1]
    assert board.states() == ((SHA, JobState.DONE),)
    [event] = _refused_events(worker)
    assert event.fields["fallback"] == "check run"
    assert "findings_text" not in event.fields
    assert event.error == "GitHub App token mint HTTP 422"
    # The comment path needs the refused permission, so it is skipped.
    assert status.updates == [(STARTED, "", False), (FAILED, POST_REFUSED, True)]


def test_a_refused_post_the_commit_status_took_still_logs_the_findings(tmp_path):
    """The commit status carries only a count, so the log keeps the
    findings."""
    board, worker = _worker(
        tmp_path, _refusing, lambda event, report: (("commit status",), "")
    )
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.DONE),)
    [event] = _refused_events(worker)
    assert FINDING in str(event.fields["findings_text"])


def test_a_refused_post_no_channel_took_keeps_the_findings_in_the_log(tmp_path):
    board, worker = _worker(
        tmp_path, _refusing, lambda event, report: ((), "check run: HTTP 403")
    )
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.FAILED),)
    [event] = _refused_events(worker)
    assert event.fields["fallback"] == "none"
    assert event.fields["fallback_errors"] == "check run: HTTP 403"
    assert FINDING in str(event.fields["findings_text"])


def test_a_fallback_that_raises_does_not_crash_the_worker(tmp_path):
    def fallback(event, report):
        raise RuntimeError("boom")

    board, worker = _worker(tmp_path, _refusing, fallback)
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.FAILED),)
    [event] = _refused_events(worker)
    assert event.fields["fallback_errors"] == "RuntimeError: boom"


def test_a_real_poster_with_a_read_only_grant_degrades_end_to_end(tmp_path):
    """The live shape: the posting mint comes back read-only, the checks
    mint is served. Before D1262 this job sat POST_PENDING for five
    retries and then failed with the review lost."""
    github = GitHub(
        mint=(
            201,
            {
                "token": "ghs_x",
                "expires_at": "2999-01-01T00:00:00Z",
                "permissions": {"pull_requests": "read"},
            },
        )
    )
    poster = _poster(
        tmp_path,
        github,
        tokens=_minting_tokens(github),
        check_tokens=Tokens("ghs_check"),
    )
    board, worker = _worker(tmp_path, poster.post, poster.publish_fallback)
    assert worker.run_one() is True
    assert board.states() == ((SHA, JobState.DONE),)
    assert len(github.writes("/check-runs")) == 1
    assert github.writes("/reviews") == []


def test_the_logged_findings_are_capped_at_a_line_boundary():
    long = "x" * 9000
    report = ReviewReport(**{**REPORT.__dict__, "findings": (long, long, long)})
    text = _logged_findings(report)
    assert text.splitlines() == [long, "... 2 more finding(s) cut from this log line"]
