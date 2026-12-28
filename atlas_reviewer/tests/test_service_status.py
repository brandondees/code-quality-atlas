# SPDX-License-Identifier: MIT
"""Review status on the pull request (issue #910): the ack before the
child runs, the refusal and failure notices with their reason class, the
completion tied to the posted review, and a status failure that is never
a review failure."""

import ast
import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

import pytest

from atlas_reviewer import service_status
from atlas_reviewer.budget import DailySpend, no_installation_cap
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
from atlas_reviewer.ports import BoundaryError, TransportTimeoutError
from atlas_reviewer.service import MAX_POST_ATTEMPTS, Worker
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.service_run import ReviewReport, ReviewRun, run_dir
from atlas_reviewer.service_status import (
    _MAX_LIST_BYTES,
    BUDGET,
    CHECK_NAME,
    COMPLETED,
    DEADLINE,
    FAILED,
    INCOMPLETE,
    INTERNAL_ERROR,
    KEY_REFUSED,
    KILLED,
    LEDGER_UNREADABLE,
    LIMITS_UNREADABLE,
    NO_LENS,
    NO_WORKER,
    POST_FAILED,
    POST_REFUSED,
    REFUSED,
    SIZE_CAP,
    STAGING_REFUSED,
    STARTED,
    STATUS_TIMEOUT_S,
    SUPERSEDED,
    WORKER_LOST,
    StatusPublisher,
    check_summary,
    conclusion_for,
    is_refusal,
    phase_for_error,
    reason_class,
    status_body,
    status_final_marker_for,
    status_key,
    status_marker_for,
    status_publisher_from_env,
)
from atlas_reviewer.telemetry import Telemetry

from .helpers import UNREADABLE_BODIES

SHA_A = "a" * 40
SHA_B = "b" * 40
REPO = "brandondees/code-quality-atlas"
OWNER, NAME = REPO.split("/", 1)
BOT = "code-quality-atlas[bot]"
APP_ID = "12345"
EVENT = PrEvent(REPO, 7, SHA_A)
REPORT = ReviewReport(
    ("hunting-silent-failures",),
    (),
    "Diff coverage after the model calls: COMPLETE.",
    (),
    (),
    (),
    "COMMENT",
    coverage_complete=True,
)
_BASE = f"https://api.github.com/repos/{quote(OWNER, safe='')}/{quote(NAME, safe='')}"
_REVIEWS_URL = f"{_BASE}/pulls/7/reviews?per_page=100"
_CHECK_LIST_URL = f"{_BASE}/commits/{SHA_A}/check-runs?per_page=100"


class Tokens:
    """The review-tier token source the publisher is constructed with.
    Like the live `AppInstallationTokens`, it can report what it holds
    for the log scrubber."""

    def token(self) -> str:
        return "ghs_post"

    def secrets(self) -> tuple[str, ...]:
        return ("ghs_post",)


class ChecksTokens:
    """The checks:write mint the publisher builds lazily, stubbed at the
    class boundary: no live JWT, no live mint."""

    def token(self) -> str:
        return "ghs_checks"

    def secrets(self) -> tuple[str, ...]:
        return ("ghs_checks",)


class RefusedChecks:
    """The mint an App without `checks: write` produces: the token comes
    back without the write -- the capability-shaped refusal."""

    def token(self) -> str:
        raise PermissionRefusedError("minted token did not grant checks=write")

    def secrets(self) -> tuple[str, ...]:
        return ()


class TransientMintChecks:
    """The mint a network blip produces: the transport fails under it."""

    def token(self) -> str:
        raise TransportTimeoutError("the mint socket timed out")

    def secrets(self) -> tuple[str, ...]:
        return ()


class MintRefusedChecks:
    """The mint GitHub answers with an HTTP response of the test's
    choosing -- the capability verdict lives in that status, and a rate
    limit in the response's headers or body reclassifies it."""

    def __init__(
        self,
        status: int,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> None:
        self._response = HttpResponse(status, headers or {}, body)

    def token(self) -> str:
        raise MintError(
            f"GitHub App token mint: HTTP {self._response.status}", self._response
        )

    def secrets(self) -> tuple[str, ...]:
        return ()


class UnreadableMintChecks:
    """A mint that answered 201 but whose answer this caller cannot
    read: not a verdict about the permission."""

    def token(self) -> str:
        raise BoundaryError("GitHub App token mint returned non-JSON")

    def secrets(self) -> tuple[str, ...]:
        return ()


class GitHub:
    """The status endpoints' HTTP fake. Only what the status layer sends
    is served; everything else is a 404 the tests should not reach.
    `overrides` maps a URL substring to an HTTP status or an exception the
    matching call raises, for the defensive branches."""

    def __init__(
        self,
        *,
        check_list_status: int = 200,
        review_list_status: int = 200,
        review_create_status: int = 200,
        review_update_status: int = 200,
        review_pages_forever: bool = False,
        check_pages_forever: bool = False,
        overrides: dict[str, object] | None = None,
    ) -> None:
        self.calls: list[tuple[str, str, bytes | None]] = []
        self.limits: list[tuple[str, int | None]] = []
        self.check_runs: list[dict[str, object]] = []
        self.reviews: list[dict[str, object]] = []
        self.check_list_status = check_list_status
        self.review_list_status = review_list_status
        self.review_create_status = review_create_status
        self.review_update_status = review_update_status
        self.review_pages_forever = review_pages_forever
        self.check_pages_forever = check_pages_forever
        self.overrides = overrides or {}

    def _overridden(self, url: str):
        for fragment, override in self.overrides.items():
            if fragment in url:
                if isinstance(override, Exception):
                    return override
                if isinstance(override, tuple):
                    status, headers, payload = override
                    return HttpResponse(status, headers, payload)
                return HttpResponse(override, {}, b"")
        return None

    def _patch_check(self, url, body):
        check_id = int(url.rsplit("/", 1)[1])
        for run in self.check_runs:
            if run["id"] == check_id:
                run["status"] = json.loads(body).get("status", run.get("status"))
        return HttpResponse(200, {}, json.dumps({"id": check_id}).encode())

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls.append((method, url, body))
        self.limits.append((url, max_bytes))
        hit = self._overridden(url)
        if hit is not None:
            if isinstance(hit, Exception):
                raise hit
            return hit
        if method == "GET" and "/check-runs?" in url:
            if self.check_list_status != 200:
                return HttpResponse(self.check_list_status, {}, b"")
            headers_out = (
                {"Link": f'<{_CHECK_LIST_URL}&page=2>; rel="next"'}
                if self.check_pages_forever
                else {}
            )
            return HttpResponse(
                200,
                headers_out,
                json.dumps(
                    {
                        "total_count": len(self.check_runs),
                        "check_runs": self.check_runs,
                    }
                ).encode(),
            )
        if method == "POST" and url.endswith("/check-runs"):
            payload = json.loads(body)
            # The first run keeps the id the older tests name; a head
            # reviewed again (#1112) gains a second, newer run.
            check_id = 55 + len(self.check_runs)
            self.check_runs.append(
                {
                    "id": check_id,
                    "name": payload["name"],
                    "head_sha": payload["head_sha"],
                    "app": {"id": int(APP_ID)},
                    "status": payload.get("status", "queued"),
                }
            )
            return HttpResponse(201, {}, json.dumps({"id": check_id}).encode())
        if method == "PATCH" and "/check-runs/" in url:
            return self._patch_check(url, body)
        if method == "GET" and _is_review_list(url):
            if self.review_list_status != 200:
                return HttpResponse(self.review_list_status, {}, b"")
            headers_out = (
                {"Link": f'<{_REVIEWS_URL}&page=2>; rel="next"'}
                if self.review_pages_forever
                else {}
            )
            return HttpResponse(200, headers_out, json.dumps(self.reviews).encode())
        if method == "POST" and _is_review_list(url):
            if self.review_create_status != 200:
                return HttpResponse(self.review_create_status, {}, b"")
            payload = json.loads(body)
            self.reviews.append(
                {
                    "id": 9,
                    "body": payload["body"],
                    "commit_id": payload["commit_id"],
                    "user": {"login": BOT, "type": "Bot"},
                }
            )
            return HttpResponse(200, {}, b'{"id": 9}')
        if method == "PUT" and "/reviews/" in url:
            if self.review_update_status != 200:
                return HttpResponse(self.review_update_status, {}, b"")
            payload = json.loads(body)
            review_id = int(url.rsplit("/", 1)[1])
            for review in self.reviews:
                if review["id"] == review_id:
                    review["body"] = payload["body"]
            return HttpResponse(200, {}, b'{"id": 9}')
        return HttpResponse(404, {}, b"")


def _is_review_list(url: str) -> bool:
    return url.startswith(f"{_BASE}/pulls/7/reviews")


def _publisher(
    github: GitHub,
    monkeypatch,
    *,
    tier: str = "comment",
    checks_factory: Callable[[], object] = ChecksTokens,
    tokens: object | None = None,
):
    """A publisher with one tier forced, so no test writes the tier
    flag by hand. ``tier="comment"`` is the state a degraded publisher
    is in after its first capability refusal -- the check tier off, the
    comment path the only writer. ``tier="checks"`` leaves the tier up,
    minting through `checks_factory` -- what each test varies: the
    permission refusal, a rate-limited mint, a transient transport.
    ``tokens`` replaces the review-tier token source, the way the
    factory hands the publisher its own mint."""
    monkeypatch.setattr(
        service_status,
        "AppInstallationTokens",
        lambda *args, **kwargs: checks_factory(),
    )
    publisher = StatusPublisher(
        github,
        tokens if tokens is not None else Tokens(),
        SystemClock(),
        bot_login=BOT,
        app_id=APP_ID,
        private_key="key",
        installation_id=1,
        repositories=(NAME,),
    )
    publisher._checks = tier == "checks"
    return publisher


def _check_calls(github: GitHub) -> list[tuple[str, str]]:
    return [(method, url) for method, url, _ in github.calls if "/check-runs" in url]


def _review_calls(github: GitHub) -> list[tuple[str, str]]:
    return [(method, url) for method, url, _ in github.calls if "/reviews" in url]


def _review_writes(github: GitHub) -> list[str]:
    return [method for method, _url in _review_calls(github) if method != "GET"]


def _review_bodies(github: GitHub, method: str) -> list[dict[str, object]]:
    return [
        json.loads(body)
        for call_method, url, body in github.calls
        if call_method == method and _is_review_list(url)
    ]


# -------------------------------- the reason classes and their phases


def test_reason_class_reads_only_the_fixed_labels():
    cap = (
        "review exited 3: \natlas-reviewer: source tree refused: "
        "BASE is 134217729 bytes, over the 134217728-byte upload cap"
    )
    assert reason_class("superseded") == SUPERSEDED
    assert reason_class("review deadline") == "deadline"
    assert reason_class(cap) == SIZE_CAP
    assert (
        reason_class(
            "review exited 3: source tree refused: HEAD is refused: not an archive"
        )
        == STAGING_REFUSED
    )
    assert reason_class("the tenant path refused: store closed") == "tenant-refused"
    assert reason_class("could not mint a read token (OSError): no") == (
        "credentials-refused"
    )
    assert (
        reason_class(
            "no funding source is available for this review: a: the key probe failed"
        )
        == "funding-unavailable"
    )
    assert reason_class("review exited 1: anything at all") == INTERNAL_ERROR
    assert reason_class("RuntimeError: review blew up") == INTERNAL_ERROR


def test_no_part_of_the_childs_stderr_reaches_a_status_body():
    """The mapping picks a class from the tail by pattern; the tail's own
    text -- where a secret or a path could sit -- is never returned."""
    tail = (
        "review exited 3: source tree refused: BASE is 134217729 bytes, over "
        "the 134217728-byte upload cap; SECRET_TOKEN_VALUE was here"
    )
    reason = reason_class(tail)
    body = status_body(EVENT, REFUSED, reason)
    assert reason == SIZE_CAP
    assert "SECRET_TOKEN_VALUE" not in body
    assert "BASE is 134217729" not in body
    assert "134217728" not in body


def test_phase_for_error_sorts_refusals_from_failures():
    assert phase_for_error("superseded") == (SUPERSEDED, "")
    for error, reason in (
        ("review exited 3: source tree refused: BASE is 9 bytes", SIZE_CAP),
        ("the tenant path refused: x", "tenant-refused"),
        (
            "no funding source is available for this review: a: the probe failed",
            "funding-unavailable",
        ),
    ):
        phase, classified = phase_for_error(error)
        assert (phase, classified) == (REFUSED, reason)
        assert is_refusal(classified)
    for error, reason in (
        ("review deadline", "deadline"),
        ("review exited -9: ", KILLED),
        ("draft parse failed: DraftParseError: x", INTERNAL_ERROR),
    ):
        phase, classified = phase_for_error(error)
        assert (phase, classified) == (FAILED, reason)
        assert not is_refusal(classified)


@pytest.mark.parametrize(
    ("reason", "phase", "says"),
    [
        (LIMITS_UNREADABLE, REFUSED, "review limits could not be read"),
        (NO_WORKER, REFUSED, "no review worker was available"),
        (WORKER_LOST, FAILED, "the worker that ran it stopped"),
        (STAGING_REFUSED, REFUSED, "within the service's archive limits"),
        (SIZE_CAP, REFUSED, "larger than the service's upload cap"),
        (SUPERSEDED, SUPERSEDED, "a newer push on this pull request took over"),
    ],
)
def test_a_runs_own_reason_decides_and_its_error_is_never_shown(reason, phase, says):
    """#1382. The error text here would be read as another cause."""
    error = "review exited 3: source tree refused: SECRET is 9 bytes"
    published, shown = phase_for_error(error, reason)
    assert (published, shown) == (phase, "" if reason == SUPERSEDED else reason)
    assert conclusion_for(published) == ("failure" if phase == FAILED else "neutral")
    body = status_body(EVENT, published, shown)
    assert says in " ".join(body.replace("\n> ", " ").split())
    assert "SECRET" not in body
    assert "internal error" not in body


def test_a_run_without_a_known_reason_is_read_by_its_error():
    """A worker of an older or a newer release than the service."""
    for reason in ("", "a class from another release"):
        assert phase_for_error("review deadline", reason) == (FAILED, "deadline")


def test_every_failed_run_is_built_with_its_reason():
    """Kills a new failure that reaches the pull request as "internal
    error" because nobody named it."""
    unnamed = []
    for path in sorted(Path(service_status.__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", ""))
                == "ReviewRun"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value is False
                and all(keyword.arg != "reason" for keyword in node.keywords)
            ):
                unnamed.append(f"{path.name}:{node.lineno}")
    assert unnamed == []


def test_a_kill_from_outside_the_service_is_its_own_class():
    """An exit the parent's own stops never produce (they return the
    deadline and superseded labels) names the host's kill -- on Fly, the
    OOM killer -- and its sentence says so, not "internal error"."""
    assert reason_class("review exited -9: ") == KILLED
    assert reason_class("review exited -9: Traceback SECRET") == KILLED
    assert reason_class("review exited -15: ") == INTERNAL_ERROR
    assert reason_class("review exited 9: ") == INTERNAL_ERROR
    body = status_body(EVENT, FAILED, KILLED)
    assert "ran out of memory" in body
    assert "internal error" not in body
    assert "SECRET" not in body


def test_the_conclusions_map_the_outcomes():
    assert conclusion_for(COMPLETED) == "success"
    assert conclusion_for(FAILED) == "failure"
    assert conclusion_for(REFUSED) == "neutral"
    assert conclusion_for(SUPERSEDED) == "neutral"


def test_the_partial_reviews_map_to_the_honest_conclusions():
    """The 2026-12-09 live review's honesty rule: a review that posted
    with every lens unrun never concludes success, and one that posted
    with some lenses run but files unread is neutral -- partially judged,
    the same convention that makes a refusal neutral."""
    assert conclusion_for(NO_LENS) == "failure"
    assert conclusion_for(INCOMPLETE) == "neutral"


def test_the_partial_reviews_have_their_own_fixed_sentences():
    for phase in (INCOMPLETE, NO_LENS):
        body = status_body(EVENT, phase)
        assert EVENT.head_sha[:12] in body
        assert status_marker_for(status_key(EVENT)) in body
    assert "no lens" in check_summary(EVENT, NO_LENS).lower()
    assert "incomplete" in check_summary(EVENT, INCOMPLETE).lower()


def test_the_status_body_is_fixed_text_and_the_marker():
    body = status_body(EVENT, REFUSED, SIZE_CAP)
    assert status_marker_for(status_key(EVENT)) in body
    assert EVENT.head_sha[:12] in body
    assert body == status_body(EVENT, REFUSED, SIZE_CAP)
    assert check_summary(EVENT, STARTED) in status_body(EVENT, STARTED)


def test_publish_refuses_an_unknown_phase_or_a_reasonless_refusal(monkeypatch):
    publisher = _publisher(GitHub(), monkeypatch)
    with pytest.raises(ValueError):
        publisher.publish(EVENT, "queued")
    with pytest.raises(ValueError):
        publisher.publish(EVENT, REFUSED)
    with pytest.raises(ValueError):
        publisher.publish(EVENT, FAILED)


def test_the_status_timeout_is_bounded():
    """A hung status write must not hold the worker's review past a few
    seconds; the bound is a module constant the tests pin."""
    assert STATUS_TIMEOUT_S <= 15.0


# -------------------------------- the check-run tier


def test_the_ack_creates_one_in_progress_check_run(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    posts = [
        json.loads(body)
        for method, url, body in github.calls
        if method == "POST" and url.endswith("/check-runs")
    ]
    assert len(posts) == 1
    assert posts[0]["name"] == CHECK_NAME
    assert posts[0]["head_sha"] == SHA_A
    assert posts[0]["status"] == "in_progress"
    assert EVENT.head_sha[:12] in posts[0]["output"]["summary"]
    # With the check tier up, the conversation stays clean: no review.
    assert _review_calls(github) == []


def test_a_review_asked_for_again_starts_its_own_check_run(monkeypatch):
    """#1112: the head's finished run stays as the first review's result;
    the second review's ack creates a new run, and its own terminal
    state updates that new run, not the first."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, COMPLETED) == ""
    again = replace(EVENT, rerun=31)
    assert publisher.publish(again, STARTED) == ""
    assert [run["id"] for run in github.check_runs] == [55, 56]
    assert publisher.publish(again, COMPLETED) == ""
    assert _check_calls(github).count(("POST", f"{_BASE}/check-runs")) == 2
    patched = [
        url.rsplit("/", 1)[1]
        for method, url, _body in github.calls
        if method == "PATCH" and "/check-runs/" in url
    ]
    assert patched == ["55", "56"]
    assert [run["status"] for run in github.check_runs] == ["completed", "completed"]


def test_a_retry_of_a_review_asked_for_again_keeps_its_run(monkeypatch):
    """The second review's own retry finds its run still in progress and
    updates it; only a completed run is left behind."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, COMPLETED) == ""
    again = replace(EVENT, rerun=31)
    assert publisher.publish(again, STARTED) == ""
    assert publisher.publish(again, STARTED) == ""
    assert [run["id"] for run in github.check_runs] == [55, 56]


def test_a_first_review_never_starts_a_second_check_run(monkeypatch):
    """Without the re-review mark a completed run is updated in place, as
    a redelivered or retried head always was."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, COMPLETED) == ""
    assert publisher.publish(EVENT, STARTED) == ""
    assert [run["id"] for run in github.check_runs] == [55]


def test_a_review_asked_for_again_has_its_own_status_key():
    again = replace(EVENT, rerun=31)
    assert status_key(again) == f"{status_key(EVENT)}#rerun-31"
    assert status_marker_for(status_key(EVENT)) not in status_marker_for(
        status_key(again)
    )


def test_a_terminal_state_updates_the_same_check_run(monkeypatch):
    """A retry or a redelivered webhook finds the run the ack created and
    updates it -- never a second run at the same head."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    assert _check_calls(github).count(("POST", f"{_BASE}/check-runs")) == 1
    patches = [
        json.loads(body)
        for method, url, body in github.calls
        if method == "PATCH" and "/check-runs/" in url
    ]
    assert len(patches) == 1
    assert patches[0]["status"] == "completed"
    assert patches[0]["conclusion"] == "neutral"
    assert "upload cap" in patches[0]["output"]["summary"]


def test_a_failure_closes_the_check_run_as_failure(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, FAILED, "deadline") == ""
    patch = next(
        json.loads(body)
        for method, url, body in github.calls
        if method == "PATCH" and "/check-runs/" in url
    )
    assert patch["conclusion"] == "failure"


def test_a_posted_review_closes_the_check_run_as_success(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, COMPLETED) == ""
    created = next(
        json.loads(body)
        for method, url, body in github.calls
        if method == "POST" and url.endswith("/check-runs")
    )
    assert created["conclusion"] == "success"
    assert created["status"] == "completed"


def test_the_partial_completions_close_the_status_review(monkeypatch):
    """A partial completion is a completion: on the comment path it
    updates the head's status review in place with its own sentence --
    never a second entry, and never a review where none exists."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="comment")
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, NO_LENS) == ""
    assert publisher.publish(EVENT, INCOMPLETE) == ""
    puts = [
        json.loads(body)
        for method, url, body in github.calls
        if method == "PUT" and "/reviews/" in url
    ]
    assert [body["body"] for body in puts] == [
        status_body(EVENT, NO_LENS),
        status_body(EVENT, INCOMPLETE),
    ]
    # And no second status review was ever created.
    assert _review_calls(github).count(("POST", _REVIEWS_URL)) == 1


def test_a_refused_check_run_write_degrades_to_the_comment_path(monkeypatch):
    """A 403 on the check-run list is the App missing the permission, not
    a lost update: the publisher degrades for the rest of the process, and
    the ack still lands on the pull request as a review."""
    github = GitHub(check_list_status=403)
    publisher = _publisher(github, monkeypatch, tier="checks")
    error = publisher.publish(EVENT, STARTED)
    assert "check-run" in error and "403" in error
    assert ("POST", _REVIEWS_URL) in _review_calls(github)
    # The degradation is permanent: the next update never touches the
    # check-run endpoints again.
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    assert _check_calls(github) == [("GET", _CHECK_LIST_URL)]


def test_a_refused_checks_mint_degrades_the_same_way(monkeypatch):
    github = GitHub()
    publisher = _publisher(
        github, monkeypatch, tier="checks", checks_factory=RefusedChecks
    )
    error = publisher.publish(EVENT, STARTED)
    assert "minted" in error
    assert ("POST", _REVIEWS_URL) in _review_calls(github)
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    assert _check_calls(github) == []


def test_a_mint_refused_with_403_degrades_the_tier(monkeypatch):
    """The mint's own HTTP status is the capability verdict: a 403 is
    GitHub refusing the permission."""
    github = GitHub()
    publisher = _publisher(
        github,
        monkeypatch,
        tier="checks",
        checks_factory=lambda: MintRefusedChecks(403),
    )
    error = publisher.publish(EVENT, STARTED)
    assert "check-run status is off" in error
    assert publisher._checks is False
    assert ("POST", _REVIEWS_URL) in _review_calls(github)


def test_a_mint_refused_with_500_does_not_degrade_the_tier(monkeypatch):
    """A server-side mint error is GitHub having a moment, not the
    permission's absence: the tier stays up for the next update."""
    github = GitHub()
    publisher = _publisher(
        github,
        monkeypatch,
        tier="checks",
        checks_factory=lambda: MintRefusedChecks(500),
    )
    assert "HTTP 500" in publisher.publish(EVENT, STARTED)
    assert publisher._checks is True


def test_a_transient_mint_failure_does_not_degrade_the_tier(monkeypatch):
    """A transport blip during the mint is this update's error, never the
    permission's: degrading here would latch one blip over a long-lived
    process's remaining reviews."""
    github = GitHub()
    publisher = _publisher(
        github, monkeypatch, tier="checks", checks_factory=TransientMintChecks
    )
    assert "could not be minted" in publisher.publish(EVENT, STARTED)
    assert publisher._checks is True
    # The next update retries the mint -- the same transient error, not
    # the degradation notice a latched tier would answer with.
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "could not be minted" in error
    assert "check-run status is off" not in error
    assert publisher._checks is True


@pytest.mark.parametrize(
    ("headers", "body"),
    [
        ({"Retry-After": "30"}, b""),
        ({"x-ratelimit-remaining": "0"}, b""),
        ({}, b"You have exceeded a secondary rate limit for this request"),
    ],
)
def test_a_rate_limited_mint_does_not_degrade_the_tier(
    monkeypatch, headers: dict[str, str], body: bytes
):
    """A rate-limited 403 is GitHub having a moment, not the permission's
    absence -- the shape the secondary limits and an exhausted primary
    limit both take -- so it must not latch the tier off."""
    github = GitHub()
    publisher = _publisher(
        github,
        monkeypatch,
        tier="checks",
        checks_factory=lambda: MintRefusedChecks(403, headers, body),
    )
    assert "rate limited" in publisher.publish(EVENT, STARTED)
    assert publisher._checks is True
    # The next update retries the mint instead of reporting the tier off.
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "check-run status is off" not in error
    assert publisher._checks is True


def test_an_unreadable_mint_response_does_not_degrade_the_tier(monkeypatch):
    """A mint that answered but whose answer cannot be read -- a non-JSON
    body, or an expiry behind a skewed local clock -- says nothing about
    the permission, so it is this update's error and the next update
    retries the tier."""
    github = GitHub()
    publisher = _publisher(
        github, monkeypatch, tier="checks", checks_factory=UnreadableMintChecks
    )
    assert "could not be minted" in publisher.publish(EVENT, STARTED)
    assert publisher._checks is True
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "check-run status is off" not in error
    assert publisher._checks is True


def test_a_mint_refusal_with_no_readable_body_still_degrades(monkeypatch):
    """No rate-limit signal in the headers and no readable body: the 403
    is the capability refusal it looks like."""
    github = GitHub()
    publisher = _publisher(
        github,
        monkeypatch,
        tier="checks",
        checks_factory=lambda: MintRefusedChecks(403, None, None),
    )
    assert "check-run status is off" in publisher.publish(EVENT, STARTED)
    assert publisher._checks is False


def test_a_rate_limited_check_run_write_does_not_degrade_the_tier(monkeypatch):
    """A rate-limited 403 on the write -- the shape the secondary limits
    fire on content-creating calls -- is this update's error, not the
    permission's absence."""
    github = GitHub(
        overrides={"/check-runs": (403, {"Retry-After": "30"}, b"rate limited")}
    )
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert "rate limited" in publisher.publish(EVENT, STARTED)
    assert publisher._checks is True
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) != ""
    assert publisher._checks is True


def test_a_transient_check_run_failure_falls_back_for_that_update(monkeypatch):
    """A 500 is this update's failure, not the permission's: the next
    update tries the check run again, and the refused head still sees the
    refusal on the comment path."""
    github = GitHub(check_list_status=500)
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert "500" in publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert ("POST", _REVIEWS_URL) in _review_calls(github)
    assert publisher.publish(EVENT, COMPLETED) != ""
    assert len(_check_calls(github)) == 2


def test_the_ack_rides_the_comment_tier_when_the_check_write_fails(monkeypatch):
    """A transient check failure on the acknowledgement would leave the
    ack nowhere -- the error string reaches telemetry only -- so the ack
    rides the comment tier for that update, and the tier stays up for the
    next one."""
    github = GitHub(check_list_status=500)
    publisher = _publisher(github, monkeypatch, tier="checks")
    error = publisher.publish(EVENT, STARTED)
    assert "check run:" in error
    assert ("POST", _REVIEWS_URL) in _review_calls(github)
    assert publisher._checks is True


def test_the_check_run_is_found_across_pages(monkeypatch):
    """A head with more check runs than one page holds still finds the
    App's run on a later page: every update must not create a duplicate
    run because the first page missed."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and url.endswith("&page=2"):
            github.check_runs = [
                {"id": 55, "name": CHECK_NAME, "app": {"id": int(APP_ID)}}
            ]
            return HttpResponse(
                200,
                {},
                json.dumps(
                    {"total_count": 1, "check_runs": github.check_runs}
                ).encode(),
            )
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    github.check_pages_forever = True
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", f"{_BASE}/check-runs") not in _check_calls(github)
    assert ("PATCH", f"{_BASE}/check-runs/55") in _check_calls(github)


def test_a_check_run_list_cut_off_at_the_page_cap_creates_nothing(monkeypatch):
    """A truncated check-run list cannot prove the run absent, so the
    update is an error, never a duplicate create."""
    github = GitHub(check_pages_forever=True)
    publisher = _publisher(github, monkeypatch, tier="checks")
    error = publisher.publish(EVENT, STARTED)
    assert error != ""
    assert ("POST", f"{_BASE}/check-runs") not in _check_calls(github)


def test_the_response_cap_scopes_to_the_check_run_list(monkeypatch):
    """The 1 MiB cap serves the check-run list, whose response is bounded
    by construction; the status review's list carries whole review bodies
    and keeps the transport's default -- a cap there breaks the comment
    tier on exactly the busy PRs a reviewer service serves."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    github.check_runs = [{"id": 55, "name": CHECK_NAME, "app": {"id": int(APP_ID)}}]
    assert publisher.publish(EVENT, STARTED) == ""
    # The completion reaches the comment tier, whose list read is the one
    # a cap would break.
    assert publisher.publish(EVENT, COMPLETED) == ""
    review_caps = [cap for url, cap in github.limits if "/reviews" in url]
    check_caps = [cap for url, cap in github.limits if "/check-runs?" in url]
    assert review_caps and all(cap is None for cap in review_caps)
    assert check_caps and all(cap == _MAX_LIST_BYTES for cap in check_caps)


def test_a_covered_refusal_adds_no_conversation_entry(monkeypatch):
    """The refused key's error post is on the pull request already; the
    check run closes neutral and the comment path stays silent."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, REFUSED, KEY_REFUSED, covered_by_post=True) == ""
    assert _review_writes(github) == []


# -------------------------------- the comment path (the status review)


def test_the_ack_is_one_comment_review_with_the_marker(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    posts = _review_bodies(github, "POST")
    assert len(posts) == 1
    assert posts[0]["commit_id"] == SHA_A
    assert posts[0]["event"] == "COMMENT"
    assert "comments" not in posts[0]
    assert status_marker_for(status_key(EVENT)) in posts[0]["body"]
    assert EVENT.head_sha[:12] in posts[0]["body"]


def test_a_redelivered_ack_updates_in_place(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, STARTED) == ""
    # list, create, list, update-in-place: never a second ack review.
    assert ("PUT", f"{_BASE}/pulls/7/reviews/9") in _review_calls(github)
    assert len(_review_bodies(github, "POST")) == 1


def test_a_refusal_updates_the_ack_in_place(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    assert ("PUT", f"{_BASE}/pulls/7/reviews/9") in _review_calls(github)
    assert len(_review_bodies(github, "POST")) == 1
    body = json.loads(
        next(body for method, _url, body in github.calls if method == "PUT")
    )["body"]
    assert "upload cap" in body
    assert status_marker_for(status_key(EVENT)) in body


def test_a_refused_update_falls_back_to_one_final_review(monkeypatch):
    """When the in-place update is refused, the refusal is still visible:
    one further review with the final marker, and never a third."""
    github = GitHub(review_update_status=422)
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    creates = _review_bodies(github, "POST")
    assert len(creates) == 2
    assert status_final_marker_for(status_key(EVENT)) in creates[1]["body"]
    assert status_marker_for(status_key(EVENT)) not in creates[1]["body"]
    # A retry of the same refusal finds the final review and posts
    # nothing third.
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    assert len(_review_bodies(github, "POST")) == 2


def test_a_refusal_without_an_ack_posts_its_own_notice(monkeypatch):
    """A refusal that lands before any ack -- a funding or budget refusal
    never started a child -- is still on the pull request."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, REFUSED, BUDGET) == ""
    creates = _review_bodies(github, "POST")
    assert len(creates) == 1
    assert "review budget" in creates[0]["body"]


def test_a_superseded_head_without_a_status_review_gains_none(monkeypatch):
    """A head whose review never started leaves no conversation entry
    behind when it is superseded; its check run is what closes."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, SUPERSEDED) == ""
    assert [call for call in _review_calls(github) if call[0] in {"POST", "PUT"}] == []


def test_a_superseded_head_with_a_status_review_is_updated(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, SUPERSEDED) == ""
    body = json.loads(
        next(body for method, _url, body in github.calls if method == "PUT")
    )["body"]
    assert "newer push" in body


def test_a_completed_status_updates_the_ack_in_place(monkeypatch):
    """The posted review is the completion's content, but the status
    entry above it must not keep claiming a review is running: the ack is
    updated in place -- no second conversation entry."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, COMPLETED) == ""
    body = json.loads(
        next(body for method, _url, body in github.calls if method == "PUT")
    )["body"]
    assert "finished and its advisory COMMENT review" in body
    assert status_marker_for(status_key(EVENT)) in body
    assert len(_review_bodies(github, "POST")) == 1


def test_a_completed_status_without_a_status_review_creates_none(monkeypatch):
    """A head the ack never reached gains no completion entry: the posted
    review itself is what the conversation shows."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, COMPLETED) == ""
    assert [call for call in _review_calls(github) if call[0] in {"POST", "PUT"}] == []


def test_a_refused_completion_update_stays_one_review(monkeypatch):
    """A completion whose in-place update is refused never posts a second
    review: the posted review beneath the entry is the content either
    way, and the error is the worker's telemetry event."""
    github = GitHub(review_update_status=422)
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    error = publisher.publish(EVENT, COMPLETED)
    assert "422" in error
    assert len(github.reviews) == 1


def test_a_planted_marker_on_another_review_suppresses_nothing(monkeypatch):
    """The marker has to sit on this App's review of this head: a review
    by another author, or attached to another commit, is not the status."""
    github = GitHub()
    github.reviews = [
        {
            "id": 3,
            "body": status_marker_for(status_key(EVENT)),
            "commit_id": SHA_A,
            "user": {"login": "someone-else", "type": "Bot"},
        },
        {
            "id": 4,
            "body": status_marker_for(status_key(EVENT)),
            "commit_id": SHA_B,
            "user": {"login": BOT, "type": "Bot"},
        },
        {
            "id": 5,
            "body": status_marker_for(status_key(EVENT)),
            "commit_id": SHA_A,
            "user": {"login": BOT, "type": "User"},
        },
    ]
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", _REVIEWS_URL) in _review_calls(github)


def test_a_review_list_cut_off_at_the_page_cap_posts_nothing(monkeypatch):
    """A truncated list cannot prove the head unposted, so the update is
    an error, never a second status review."""
    github = GitHub(review_pages_forever=True)
    publisher = _publisher(github, monkeypatch)
    error = publisher.publish(EVENT, STARTED)
    assert error != ""
    assert ("POST", _REVIEWS_URL) not in _review_calls(github)


def test_the_marker_is_found_across_pages(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET" and url.endswith("&page=2"):
            github.reviews = [
                {
                    "id": 9,
                    "body": status_marker_for(status_key(EVENT)),
                    "commit_id": SHA_A,
                    "user": {"login": BOT, "type": "Bot"},
                }
            ]
            return HttpResponse(200, {}, json.dumps(github.reviews).encode())
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    github.review_pages_forever = True
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("PUT", f"{_BASE}/pulls/7/reviews/9") in _review_calls(github)


def test_a_failed_review_write_is_an_error_string_never_a_raise(monkeypatch):
    github = GitHub(review_list_status=503)
    publisher = _publisher(github, monkeypatch)
    error = publisher.publish(EVENT, STARTED)
    assert error != ""
    assert "503" in error


def test_a_dying_transport_is_an_error_string_never_a_raise(monkeypatch):
    github = GitHub(overrides={"/reviews": BoundaryError("socket hung up")})
    publisher = _publisher(github, monkeypatch)
    error = publisher.publish(EVENT, STARTED)
    assert "status review list failed" in error
    assert ("POST", _REVIEWS_URL) not in _review_calls(github)


def test_a_create_that_dies_mid_call_is_an_error_string(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "POST":
            raise BoundaryError("socket hung up")
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    assert "status review failed" in publisher.publish(EVENT, STARTED)


def test_an_update_that_dies_mid_call_is_an_error_string(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "PUT":
            raise BoundaryError("socket hung up")
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    # A started update stays an error string, never a second ack review.
    error = publisher.publish(EVENT, STARTED)
    assert "status review update failed" in error
    assert len(github.reviews) == 1


def test_a_failing_fallback_list_boundary_is_named_with_the_update(monkeypatch):
    github = GitHub(review_update_status=422)
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    original = github.request
    gets = {"count": 0}

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET":
            gets["count"] += 1
            if gets["count"] > 1:
                raise BoundaryError("socket hung up")
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "422" in error and "fallback" in error


def test_a_covered_refusal_with_the_tier_off_adds_no_entry(monkeypatch):
    """The refused key's error post is on the pull request already; the
    comment path stays silent for it -- the pin that holds with the check
    tier off from the start, not only after a degradation."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, REFUSED, KEY_REFUSED, covered_by_post=True) == ""
    assert _review_writes(github) == []


# -------------------------------- the defensive reads


@pytest.mark.parametrize("body", [b"not json", *UNREADABLE_BODIES])
def test_a_non_json_check_run_list_is_an_error_and_falls_back(monkeypatch, body):
    github = GitHub(overrides={"/check-runs?": (200, {}, body)})
    publisher = _publisher(github, monkeypatch, tier="checks")
    # A refusal falls back to the comment path for this update; the
    # non-capability failure leaves the check tier up for the next one.
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "check run:" in error
    assert ("POST", _REVIEWS_URL) in _review_calls(github)
    assert publisher._checks is True


def test_a_check_run_list_without_the_array_is_an_error(monkeypatch):
    github = GitHub(overrides={"/check-runs?": (200, {}, b'{"nope": []}')})
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert "check run:" in publisher.publish(EVENT, STARTED)


def test_a_check_run_of_another_app_is_not_reused(monkeypatch):
    """The name alone does not identify the run: another App's check run
    at the same head stays theirs, and ours is created beside it."""
    github = GitHub()
    github.check_runs = [{"id": 1, "name": CHECK_NAME, "app": {"id": 999}}]
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", f"{_BASE}/check-runs") in _check_calls(github)


def test_a_check_run_of_another_name_is_skipped(monkeypatch):
    """The head carries every CI's check runs; only the App's own
    `atlas-reviewer` run is the status layer's."""
    github = GitHub()
    github.check_runs = [{"id": 2, "name": "ci/unit", "app": {"id": int(APP_ID)}}]
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", f"{_BASE}/check-runs") in _check_calls(github)


def test_a_check_run_with_an_unusable_id_is_an_error(monkeypatch):
    github = GitHub()
    github.check_runs = [{"id": "55", "name": CHECK_NAME, "app": {"id": int(APP_ID)}}]
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert "check run:" in publisher.publish(EVENT, STARTED)


def test_a_dying_transport_is_an_error_string_on_both_tiers(monkeypatch):
    github = GitHub(
        overrides={
            "/check-runs?": TransportTimeoutError("hung"),
            "/reviews": TransportTimeoutError("hung"),
        }
    )
    publisher = _publisher(github, monkeypatch, tier="checks")
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "check run:" in error
    assert "pull-request review:" in error


def test_a_degraded_tier_reports_itself_once_for_a_covered_refusal(monkeypatch):
    github = GitHub()
    publisher = _publisher(
        github, monkeypatch, tier="checks", checks_factory=RefusedChecks
    )
    error = publisher.publish(EVENT, REFUSED, KEY_REFUSED, covered_by_post=True)
    # The check tier cannot run and the conversation is already covered:
    # the degradation notice is the whole answer.
    assert "check-run status is off" in error
    assert _review_writes(github) == []


def test_a_covered_refusal_after_degradation_adds_no_entry(monkeypatch):
    """The tier went off on an earlier update; a covered refusal still
    adds no conversation entry -- the check tier's absence does not
    resurrect one the caller says is already there."""
    github = GitHub()
    publisher = _publisher(
        github, monkeypatch, tier="checks", checks_factory=RefusedChecks
    )
    # The acknowledgement lands on the comment path as the tier degrades.
    assert "check-run status is off" in publisher.publish(EVENT, STARTED)
    assert publisher.publish(EVENT, REFUSED, KEY_REFUSED, covered_by_post=True) == ""
    # The acknowledgement is updated, and nothing is posted beside it.
    assert _review_writes(github) == ["POST", "PUT"]
    assert len(github.reviews) == 1


_MIDWAY = [
    ("comment", REFUSED, KEY_REFUSED, True),
    ("comment", FAILED, POST_REFUSED, True),
    ("checks", FAILED, DEADLINE, False),
    ("checks", REFUSED, KEY_REFUSED, True),
    ("checks", SUPERSEDED, "", False),
    ("checks", COMPLETED, "", False),
]


@pytest.mark.parametrize(("tier", "phase", "reason", "covered"), _MIDWAY)
def test_no_ended_review_goes_on_saying_it_runs(
    monkeypatch, tier, phase, reason, covered
):
    """#1525: the acknowledgement is a status review, because the App has no
    `checks: write` or its first check write failed. The end was then shown
    only by the check run or the post, and the entry said "is running" for
    good."""
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier=tier)
    github.overrides = {"/check-runs": TransportTimeoutError("timed out")}
    publisher.publish(EVENT, STARTED)
    assert "is running" in github.reviews[0]["body"]
    github.overrides = {}
    assert publisher.publish(EVENT, phase, reason, covered_by_post=covered) == ""
    assert len(github.reviews) == 1
    assert github.reviews[0]["body"] == status_body(EVENT, phase, reason)
    assert "is running" not in github.reviews[0]["body"]
    # One status, wherever it is: a refused update posts no second entry.
    github.review_update_status = 422
    assert "422" in publisher.publish(EVENT, phase, reason, covered_by_post=covered)
    assert len(github.reviews) == 1


def test_a_covered_refusal_after_a_failed_ack_create_posts_nothing(monkeypatch):
    """The degraded tier and a refused ack create left no status review in
    place; a covered refusal still adds none rather than creating the
    entry the caller says exists."""
    github = GitHub(review_create_status=422)
    publisher = _publisher(
        github, monkeypatch, tier="checks", checks_factory=RefusedChecks
    )
    assert publisher.publish(EVENT, STARTED) != ""
    github.review_create_status = 200
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP, covered_by_post=True) == ""
    assert github.reviews == []


def test_a_failing_fallback_list_is_named_with_the_update(monkeypatch):
    github = GitHub(review_update_status=422, overrides={"/page=2": 503})
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    # The PUT is refused and the fallback's own list read fails too.
    github.review_pages_forever = True
    github.overrides = {"/reviews?per_page=100&page=2": 503}
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "update was refused with HTTP 422" in error
    assert "fallback" in error and "503" in error


def test_a_failing_fallback_create_is_named_with_the_update(monkeypatch):
    github = GitHub(review_update_status=422)
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    # Only the fallback's create is refused this time.
    github.review_create_status = 422
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "422" in error
    # The fallback's create attempt was refused: still one review posted.
    assert len(github.reviews) == 1


@pytest.mark.parametrize("body", [b"not json", *UNREADABLE_BODIES])
def test_a_non_json_review_list_is_an_error(monkeypatch, body):
    github = GitHub(overrides={"/pulls/7/reviews": (200, {}, body)})
    publisher = _publisher(github, monkeypatch)
    assert "non-JSON" in publisher.publish(EVENT, STARTED)


def test_a_non_array_review_list_is_an_error(monkeypatch):
    github = GitHub(overrides={"/pulls/7/reviews": (200, {}, b'{"x": 1}')})
    publisher = _publisher(github, monkeypatch)
    assert "non-array" in publisher.publish(EVENT, STARTED)


def test_a_review_list_link_off_the_api_is_refused(monkeypatch):
    github = GitHub()
    github.review_pages_forever = True
    publisher = _publisher(github, monkeypatch)

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "GET":
            return HttpResponse(
                200,
                {"Link": '<https://evil.example/runs?page=2>; rel="next"'},
                json.dumps(github.reviews).encode(),
            )
        return GitHub.request(github, method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    error = publisher.publish(EVENT, STARTED)
    assert "status review list failed" in error
    assert ("POST", _REVIEWS_URL) not in _review_calls(github)


def test_a_review_with_an_unusable_id_is_not_the_status(monkeypatch):
    """A marked review whose id is not an integer does not count -- the
    poster's own dedupe rule; the ack is posted rather than guessed."""
    github = GitHub()
    github.reviews = [
        {
            "id": "9",
            "body": status_marker_for(status_key(EVENT)),
            "commit_id": SHA_A,
            "user": {"login": BOT, "type": "Bot"},
        }
    ]
    publisher = _publisher(github, monkeypatch)
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", _REVIEWS_URL) in _review_calls(github)


def test_the_checks_token_source_is_built_once(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.publish(EVENT, STARTED) == ""
    first = publisher._checks_tokens
    assert publisher.publish(EVENT, COMPLETED) == ""
    assert publisher._checks_tokens is first


def test_the_factory_refuses_a_bad_installation_id_or_slug():
    base = {
        "ATLAS_GITHUB_APP_ID": "1",
        "ATLAS_GITHUB_APP_PRIVATE_KEY": "k",
        "ATLAS_GITHUB_INSTALLATION_ID": "1",
        "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
    }
    with pytest.raises(ValueError, match="INSTALLATION_ID"):
        status_publisher_from_env(
            {**base, "ATLAS_GITHUB_INSTALLATION_ID": "zero"},
            (),
            transport=GitHub(),
            clock=SystemClock(),
        )
    with pytest.raises(ValueError, match="SLUG"):
        status_publisher_from_env(
            {**base, "ATLAS_GITHUB_APP_SLUG": "not a slug!"},
            (),
            transport=GitHub(),
            clock=SystemClock(),
        )


def test_the_factory_refuses_a_non_numeric_app_id():
    """The check-run tier matches its own runs by the App's numeric id; a
    client id (`Iv1...`) is a valid-looking env value whose acceptance
    would silently drop the ownership match and adopt another App's
    run."""
    with pytest.raises(ValueError, match="numeric id"):
        status_publisher_from_env(
            {
                "ATLAS_GITHUB_APP_ID": "Iv1abcdefgh",
                "ATLAS_GITHUB_APP_PRIVATE_KEY": "k",
                "ATLAS_GITHUB_INSTALLATION_ID": "1",
                "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
            },
            (),
            transport=GitHub(),
            clock=SystemClock(),
        )


# -------------------------------- the factory


def test_the_factory_builds_the_publisher_from_the_documented_env():
    env = {
        "ATLAS_GITHUB_APP_ID": APP_ID,
        "ATLAS_GITHUB_APP_PRIVATE_KEY": "key",
        "ATLAS_GITHUB_INSTALLATION_ID": "7",
        "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
    }
    publisher = status_publisher_from_env(
        env, (NAME,), transport=GitHub(), clock=SystemClock()
    )
    assert isinstance(publisher, StatusPublisher)
    assert publisher._bot_login == BOT


def test_the_factory_refuses_the_same_missing_env_the_poster_refuses():
    with pytest.raises(ValueError, match="ATLAS_GITHUB_APP_SLUG"):
        status_publisher_from_env(
            {
                "ATLAS_GITHUB_APP_ID": "1",
                "ATLAS_GITHUB_APP_PRIVATE_KEY": "k",
                "ATLAS_GITHUB_INSTALLATION_ID": "1",
            },
            (),
            transport=GitHub(),
            clock=SystemClock(),
        )


def _mint_reply() -> bytes:
    """A 201 access-token mint reply the review tier's own source reads:
    one hour out, the posting permission and nothing else."""
    return json.dumps(
        {
            "token": "ghs_review",
            "expires_at": (SystemClock().now() + timedelta(hours=1)).isoformat(),
            "permissions": {"pull_requests": "write"},
        }
    ).encode()


def _review_tokens(github: GitHub) -> AppInstallationTokens:
    """The review tier's own mint, the shape the factory builds: the
    posting permission from the same App credentials, its own cache."""
    return AppInstallationTokens(
        github,
        SystemClock(),
        app_id=APP_ID,
        private_key="key",
        installation_id=7,
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        repositories=(NAME,),
        encode=lambda claims, key: "jwt",
    )


def test_secrets_reports_the_checks_tokens_the_scrubber_needs(monkeypatch):
    github = GitHub()
    publisher = _publisher(github, monkeypatch, tier="checks")
    assert publisher.secrets() == ("ghs_post",)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.secrets() == ("ghs_post", "ghs_checks")


def test_secrets_reports_the_review_tier_mint_the_scrubber_needs(monkeypatch):
    """The status publisher's review-tier token source is its own mint of
    the posting permission -- the poster's cached token is not shared
    with it -- so a token that mint produces reaches the log scrubber
    through the same `secrets()` source the checks tier's tokens do."""
    github = GitHub(overrides={"/access_tokens": (201, {}, _mint_reply())})
    tokens = _review_tokens(github)
    publisher = _publisher(github, monkeypatch, tokens=tokens)
    assert publisher.secrets() == ("key",)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.secrets() == ("key", "ghs_review")


# -------------------------------- the worker's hooks


class RecordingStatus:
    def __init__(self, *, raises: bool = False, error: str = "") -> None:
        self.updates: list[tuple[str, str, str, bool]] = []
        self.raises = raises
        self.error = error

    def publish(self, event, phase, reason="", *, covered_by_post=False):
        if self.raises:
            raise RuntimeError("the status endpoint is down")
        self.updates.append((event.head_sha, phase, reason, covered_by_post))
        return self.error


class StatusLogFails:
    """A telemetry sink whose writes fail on the status layer's events
    and nowhere else -- a full disk where only the status log lands."""

    def emit(self, event) -> None:
        if event.step.startswith("review status"):
            raise OSError("the status log's disk is full")


def _worker(
    board,
    runner,
    *,
    publisher=None,
    status=None,
    telemetry=None,
    spend=None,
    root=None,
):
    return Worker(
        board,
        runner,
        telemetry or Telemetry(SystemClock()),
        publisher,
        state_root=root,
        spend=spend,
        status=status,
    )


def test_the_ack_precedes_the_child_so_a_staging_refusal_is_visible(tmp_path):
    """The done-when's shape: the exit-3 refusal of 2026-11-30 now leaves
    the ack *and* the refusal class on the pull request, in that order."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()

    def runner(event, cancel):
        return ReviewRun(
            False,
            error=(
                "review exited 3: \natlas-reviewer: source tree refused: "
                "BASE is 134217729 bytes, over the 134217728-byte upload cap"
            ),
        )

    _worker(board, runner, status=status, root=tmp_path).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, REFUSED, SIZE_CAP, False),
    ]
    assert board.states() == ((SHA_A, JobState.FAILED),)


def test_a_deadline_failure_names_the_deadline_class(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    _worker(
        board,
        lambda event, cancel: ReviewRun(False, error="review deadline"),
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, FAILED, "deadline", False),
    ]


def test_a_posted_review_completes_the_status(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, COMPLETED, "", False),
    ]


def test_a_review_that_ran_no_lens_closes_failure_not_success(tmp_path):
    """The 2026-12-09 live review's honesty defect, through the worker's
    observable output: a review whose every lens failed to run posted
    through exit 4 (a postable exit) and its check run concluded
    success. A posted draft that names no lens run closes the check run
    `failure` -- the service ran nothing that judged the code."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    ran_none = replace(REPORT, lenses_run=(), coverage_complete=False)
    _worker(
        board,
        lambda event, cancel: ReviewRun(True, ran_none),
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, NO_LENS, "", False),
    ]


class _ListSink:
    def __init__(self):
        self.events = []

    def emit(self, event) -> None:
        self.events.append(event)


def test_an_incomplete_review_closes_neutral(tmp_path):
    """Some lenses ran and the draft's coverage flag says files were
    left unread: the check run is `neutral` -- partially judged -- the
    convention the refusal phases already keep."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    sink = _ListSink()
    partial = replace(REPORT, coverage_complete=False)
    _worker(
        board,
        lambda event, cancel: ReviewRun(True, partial),
        publisher=lambda event, report: False,
        status=status,
        telemetry=Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
        root=tmp_path,
    ).run_one()
    # Never an empty reason (D1358): the report names no gap, so the
    # update says none was recorded.
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, INCOMPLETE, "no reason was recorded", False),
    ]
    assert "incomplete review without a recorded reason" in [
        e.step for e in sink.events
    ]


def test_an_incomplete_review_names_its_coverage_gap(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    partial = replace(
        REPORT, coverage_complete=False, coverage_gap="the merge step did not apply"
    )
    _worker(
        board,
        lambda event, cancel: ReviewRun(True, partial),
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates[-1] == (
        SHA_A,
        INCOMPLETE,
        "the merge step did not apply",
        False,
    )


def test_the_incomplete_check_summary_states_the_gap():
    from atlas_reviewer.service_status import check_summary

    text = check_summary(EVENT, INCOMPLETE, "the merge step did not apply")
    assert "Why it is incomplete: the merge step did not apply." in text


def test_a_draft_that_does_not_say_coverage_still_completes(tmp_path):
    """A pre-#702 draft's status line names no coverage flag: the
    completed review it always was, the report's unknown coverage not
    turned into a verdict the draft never made."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    unsaid = replace(REPORT, coverage_complete=None)
    _worker(
        board,
        lambda event, cancel: ReviewRun(True, unsaid),
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, COMPLETED, "", False),
    ]


def test_a_superseded_running_review_closes_its_status(tmp_path):
    """A push that lands mid-review takes over; the superseded head's
    status says so, and the newer head's own review starts its own."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()

    def runner(event, cancel):
        board.enqueue(
            PrEvent(REPO, 7, SHA_B),
            at=datetime.now(UTC) + timedelta(seconds=1),
        )
        return ReviewRun(True, REPORT)

    worker = _worker(
        board,
        runner,
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    )
    assert worker.run_one() is True
    assert worker.run_one() is True
    # The superseded head stays in the queue's list until the trim; its
    # state is what the status closed on.
    assert board.states() == (
        (SHA_A, JobState.SUPERSEDED),
        (SHA_B, JobState.DONE),
    )
    assert [update[:3] for update in status.updates] == [
        (SHA_A, STARTED, ""),
        (SHA_A, SUPERSEDED, ""),
        (SHA_B, STARTED, ""),
        (SHA_B, COMPLETED, ""),
    ]


def test_a_key_refusal_rides_the_error_post_that_carries_it(tmp_path):
    """The D92 error post is on the pull request; the status closes the
    check run and adds no second conversation entry."""
    from atlas_reviewer.service import _key_refusal_report

    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    _worker(
        board,
        lambda event, cancel: ReviewRun(
            True, _key_refusal_report("model key out of credit")
        ),
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, REFUSED, KEY_REFUSED, True),
    ]


def test_a_budget_refusal_is_refused_budget_on_the_pr(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    spend = DailySpend(
        tmp_path,
        Decimal("100.00"),
        cap_for=no_installation_cap,
        today=lambda: date(2026, 11, 30),
    )
    spend.record(REPO, Decimal("100.0000"), 4)
    ran: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    _worker(
        board,
        runner,
        status=status,
        root=tmp_path,
        spend=spend,
    ).run_one()
    assert ran == []
    assert status.updates == [(SHA_A, REFUSED, BUDGET, False)]
    assert board.states() == ((SHA_A, JobState.FAILED),)


def test_an_unreadable_ledger_is_not_reported_as_a_spent_budget(tmp_path):
    """Issue #1381: the pull request said the day's budget was spent, and
    sent the operator to the wrong setting."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    day = date(2026, 11, 30)
    spend = DailySpend(tmp_path, Decimal("100.00"), today=lambda: day)
    path = spend.file(REPO)
    path.parent.mkdir(parents=True)
    path.write_text('{"recorded_at": "202\n', encoding="utf-8")
    ran: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    _worker(board, runner, status=status, root=tmp_path, spend=spend).run_one()
    assert ran == []
    assert status.updates == [(SHA_A, REFUSED, LEDGER_UNREADABLE, False)]


class RacingSpend:
    """A day's ledger whose refusal races a newer head's install: the
    claimed job is superseded while the preflight is deciding."""

    def __init__(self, board: Board) -> None:
        self._board = board

    def refusal(self, repo: str, installation: str) -> tuple[str, str]:
        self._board.enqueue(
            PrEvent(REPO, 7, SHA_B),
            at=datetime.now(UTC) + timedelta(seconds=1),
        )
        return ("daily budget reached", "")


def test_a_budget_refusal_for_a_superseded_head_is_superseded_only(tmp_path):
    """The settle comes first, the way every other terminal path orders
    it: a head the budget refusal finds already superseded is announced
    as superseded, never also as budget-refused -- one status, not a
    self-contradicting pair."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()

    def runner(event, cancel):
        return ReviewRun(True, REPORT)

    worker = _worker(
        board,
        runner,
        status=status,
        root=tmp_path,
        spend=RacingSpend(board),
    )
    assert worker.run_one() is True
    # The superseded head's status is the supersede alone.
    assert [update[:3] for update in status.updates] == [(SHA_A, SUPERSEDED, "")]
    # The newer head takes the slot and gets the budget refusal of its
    # own, settled before it is announced.
    assert worker.run_one() is True
    assert [update[:3] for update in status.updates] == [
        (SHA_A, SUPERSEDED, ""),
        (SHA_B, REFUSED, BUDGET),
    ]
    assert board.states() == (
        (SHA_A, JobState.SUPERSEDED),
        (SHA_B, JobState.FAILED),
    )


def test_a_raising_status_never_fails_the_review(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus(raises=True)
    telemetry = Telemetry(SystemClock())
    posted: list[str] = []

    _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        publisher=lambda event, report: posted.append(event.head_sha) or False,
        status=status,
        telemetry=telemetry,
        root=tmp_path,
    ).run_one()
    assert posted == [SHA_A]
    assert board.states() == ((SHA_A, JobState.DONE),)
    failures = [
        event for event in telemetry.events if event.step == "review status not posted"
    ]
    assert failures and "RuntimeError" in failures[-1].error


def test_a_status_error_is_a_telemetry_event_not_a_failure(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus(error="the check-run write failed with HTTP 500")
    telemetry = Telemetry(SystemClock())
    _worker(
        board,
        lambda event, cancel: ReviewRun(False, error="review deadline"),
        status=status,
        telemetry=telemetry,
        root=tmp_path,
    ).run_one()
    failures = [
        event for event in telemetry.events if event.step == "review status not posted"
    ]
    assert failures and failures[-1].fields["phase"] == FAILED
    assert board.states() == ((SHA_A, JobState.FAILED),)


def test_a_successful_status_update_is_recorded(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    telemetry = Telemetry(SystemClock())
    _worker(
        board,
        lambda event, cancel: ReviewRun(False, error="review deadline"),
        status=status,
        telemetry=telemetry,
        root=tmp_path,
    ).run_one()
    events = [event for event in telemetry.events if event.step == "review status"]
    assert [event.fields["phase"] for event in events] == [STARTED, FAILED]


def test_a_failing_status_log_never_stops_the_review(tmp_path):
    """The status layer's own telemetry is advisory end to end: a sink
    that fails on the status events -- the STARTED one included, which
    runs inside the review-or-fail try -- must not stop the review, fail
    the job, or block the post."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    telemetry = Telemetry(SystemClock(), sink=StatusLogFails(), scrub=lambda text: text)
    status = RecordingStatus()
    posted: list[str] = []

    _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        publisher=lambda event, report: posted.append(event.head_sha) or False,
        status=status,
        telemetry=telemetry,
        root=tmp_path,
    ).run_one()
    assert posted == [SHA_A]
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, COMPLETED, "", False),
    ]
    assert board.states() == ((SHA_A, JobState.DONE),)


def test_a_worker_crash_fails_the_status_as_an_internal_error(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()

    def runner(event, cancel):
        raise RuntimeError("exploded")

    _worker(board, runner, status=status, root=tmp_path).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, FAILED, INTERNAL_ERROR, False),
    ]


def test_an_already_posted_review_still_completes_the_status(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()

    def runner(event, cancel):
        directory = run_dir(tmp_path, event)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "draft.md").write_text("draft\n", encoding="utf-8")
        return ReviewRun(True, REPORT)

    _worker(
        board,
        runner,
        publisher=lambda event, report: True,
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, COMPLETED, "", False),
    ]


def test_a_post_failure_fails_the_status_as_post_failed(tmp_path):
    """A post refused by GitHub leaves the review finished but unposted;
    the status names that, not an internal error."""
    from atlas_reviewer.service import PostAuthError, _key_refusal_report

    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()
    _worker(
        board,
        lambda event, cancel: ReviewRun(
            True, _key_refusal_report("model key out of credit")
        ),
        publisher=_raising_publisher(PostAuthError("GitHub review post HTTP 401")),
        status=status,
        root=tmp_path,
    ).run_one()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, FAILED, POST_FAILED, False),
    ]
    assert board.states() == ((SHA_A, JobState.FAILED),)


def _raising_publisher(exception):
    def publisher(event, report):
        raise exception

    return publisher


def test_exhausted_post_retries_fail_the_status_as_post_failed(tmp_path):
    """A post that keeps failing transiently is retried up to
    MAX_POST_ATTEMPTS; when the attempts run out the review stays
    unpublished and the status names post-failed. This is the exhaustion
    branch of `_defer_post`, not the refused-key path the PostAuthError
    test drives."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    status = RecordingStatus()

    def runner(event, cancel):
        directory = run_dir(tmp_path, event)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "draft.md").write_text("draft\n", encoding="utf-8")
        return ReviewRun(True, REPORT)

    def publisher(event, report):
        raise RuntimeError("the post endpoint timed out")

    # A clock the test advances past each attempt's backoff, so the
    # worker's own retry loop drives the attempts -- no wait, no queue
    # internals.
    now = {"t": 1000.0}
    worker = Worker(
        board,
        runner,
        Telemetry(SystemClock()),
        publisher,
        state_root=tmp_path,
        now=lambda: now["t"],
        status=status,
    )
    assert worker.run_one() is True
    for _ in range(MAX_POST_ATTEMPTS - 1):
        now["t"] += 200.0  # past any backoff the retry schedule can pick
        worker._retry_post()
    assert status.updates == [
        (SHA_A, STARTED, "", False),
        (SHA_A, FAILED, POST_FAILED, False),
    ]
    assert board.states() == ((SHA_A, JobState.FAILED),)


def test_a_post_retry_without_a_draft_fails_the_status_as_an_internal_error(
    tmp_path,
):
    """A job waiting to post whose draft never landed -- the crash window
    between the run settling and the draft write -- posts no review: the
    post attempt never happens, and the status says internal error, not
    post-failed."""
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    assert job is not None
    board.finish(job, JobState.POST_PENDING)
    status = RecordingStatus()

    def publisher(event, report):
        raise AssertionError("no draft to post must not reach the publisher")

    worker = _worker(
        board,
        lambda event, cancel: pytest.fail("the review must not run again"),
        publisher=publisher,
        status=status,
        root=tmp_path,
    )
    worker._retry_post()
    assert status.updates == [(SHA_A, FAILED, INTERNAL_ERROR, False)]
    assert board.states() == ((SHA_A, JobState.FAILED),)


# -------------------------------- the runbook's own claims


def test_the_runbook_documents_the_status_mechanism_and_its_permission():
    """The deploy runbook is where the App's permissions are recorded; the
    status layer's claims live there and stay pinned here."""
    runbook = (
        Path(__file__).parents[2] / "atlas_reviewer/deploy-service.md"
    ).read_text(encoding="utf-8")
    assert "issue #910" in runbook
    assert "atlas-reviewer" in runbook and "check run" in runbook
    assert "checks: write" in runbook
    assert "pull_requests: write" in runbook


def test_an_unrecorded_gap_is_logged_even_beside_a_shared_skip_cause(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    sink = _ListSink()
    worker = _worker(
        board,
        lambda event, cancel: ReviewRun(True, REPORT),
        telemetry=Telemetry(SystemClock(), sink=sink, scrub=lambda text: text),
        root=tmp_path,
    )
    unrecorded = replace(REPORT, coverage_gap="no reason was recorded")
    cause = worker._incomplete_cause(job, unrecorded, INCOMPLETE, "some-cause")
    assert cause == "some-cause"
    assert "incomplete review without a recorded reason" in [
        e.step for e in sink.events
    ]


def test_the_refusal_draft_names_its_gap(tmp_path):
    from atlas_reviewer.verdict import parse_status

    board = Board(tmp_path / "queue.json")
    board.enqueue(EVENT)
    job = board.claim()
    _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    )._save_refusal_draft(job, "model key refused")
    draft = (run_dir(tmp_path, EVENT) / "draft.md").read_text(encoding="utf-8")
    status = parse_status(draft)
    assert status["coverage_complete"] is False
    assert status["coverage_gap"] == "the review stopped on an error"


def _crash_and_reload(path, times):
    """Simulate the process dying mid-review `times` times: claim the job
    (RUNNING is saved), then reload the queue file as a fresh boot does."""
    for _ in range(times):
        board = Board(path)
        assert board.claim() is not None
    return Board(path)


def test_a_head_the_service_died_on_three_times_is_not_run_again(tmp_path):
    """The replay cap: three interrupted runs end the head with the
    `crash-loop` reason, and the runner is never started a fourth time."""
    path = tmp_path / "queue.json"
    Board(path).enqueue(EVENT)
    board = _crash_and_reload(path, 3)
    status = RecordingStatus()
    ran = []
    assert _worker(
        board,
        lambda event, cancel: ran.append(event) or ReviewRun(True, REPORT),
        status=status,
        root=tmp_path,
    ).run_one()
    assert ran == []
    assert status.updates == [(SHA_A, FAILED, "crash-loop", False)]
    assert "`/atlas review`" in check_summary(EVENT, FAILED, "crash-loop")


def test_two_interrupted_runs_are_still_replayed(tmp_path):
    path = tmp_path / "queue.json"
    Board(path).enqueue(EVENT)
    board = _crash_and_reload(path, 2)
    status = RecordingStatus()
    ran = []
    _worker(
        board,
        lambda event, cancel: ran.append(event) or ReviewRun(True, REPORT),
        publisher=lambda event, report: False,
        status=status,
        root=tmp_path,
    ).run_one()
    assert len(ran) == 1


def test_a_graceful_stop_does_not_use_up_a_replay(tmp_path):
    """A stop releases the claim back to queued before the process exits,
    so a deploy restart never counts as a crash."""
    path = tmp_path / "queue.json"
    Board(path).enqueue(EVENT)
    for _ in range(4):
        board = Board(path)
        job = board.claim()
        assert job is not None
        board.release_claim(job)
    reloaded = Board(path)
    job = reloaded.claim()
    assert job is not None and job.interruptions == 0


def test_a_worker_stop_mid_review_releases_the_claim_and_costs_no_replay(tmp_path):
    """The deploy-drain path itself, through the worker: a stop that lands
    during a review puts the job back to queued, so the next boot finds it
    queued, not running, and the cap never counts it."""
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(EVENT)
    holder = []

    def runner(event, cancel):
        cancel.set()
        holder[0]._stop.set()
        return ReviewRun(False, REPORT)

    worker = _worker(board, runner, root=tmp_path)
    holder.append(worker)
    for _ in range(4):
        holder[0]._stop.clear()
        worker.run_one()
        reloaded = Board(path)
        assert reloaded.states() == ((SHA_A, JobState.QUEUED),)
        board = reloaded
        worker._board = board
    job = board.claim()
    assert job is not None and job.interruptions == 0


def test_a_new_request_after_a_crash_loop_starts_with_a_fresh_count(tmp_path):
    path = tmp_path / "queue.json"
    Board(path).enqueue(EVENT)
    board = _crash_and_reload(path, 3)
    _worker(
        board, lambda event, cancel: ReviewRun(True, REPORT), root=tmp_path
    ).run_one()
    assert board.states() == ((SHA_A, JobState.FAILED),)
    board.enqueue(replace(EVENT, rerun=1), request_id=1)
    fresh = Board(path).claim()
    assert fresh is not None and fresh.interruptions == 0


def test_with_several_reviews_running_no_death_is_counted_against_one(tmp_path):
    path = tmp_path / "queue.json"
    board = Board(path)
    board.enqueue(EVENT)
    board.enqueue(PrEvent(EVENT.repo, EVENT.pr_number + 1, "b" * 40))
    assert board.claim() is not None
    assert board.claim() is not None
    reloaded = Board(path)
    assert [j.interruptions for j in reloaded._jobs] == [0, 0]
