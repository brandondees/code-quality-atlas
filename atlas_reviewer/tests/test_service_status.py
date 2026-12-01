# SPDX-License-Identifier: MIT
"""Review status on the pull request (issue #910): the status-review
comment tier -- the ack, the refusal and failure notices with their reason
class, update in place, and the final-review fallback. The worker's hooks
and the check-run tier land in their own slices."""

import json
from urllib.parse import quote

import pytest

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.service_status import (
    BUDGET,
    COMPLETED,
    FAILED,
    INTERNAL_ERROR,
    KEY_REFUSED,
    REFUSED,
    SIZE_CAP,
    STAGING_REFUSED,
    STARTED,
    STATUS_TIMEOUT_S,
    SUPERSEDED,
    StatusPublisher,
    check_summary,
    is_refusal,
    phase_for_error,
    reason_class,
    status_body,
    status_final_marker_for,
    status_key,
    status_marker_for,
    status_publisher_from_env,
)

SHA_A = "a" * 40
SHA_B = "b" * 40
REPO = "brandondees/code-quality-atlas"
OWNER, NAME = REPO.split("/", 1)
BOT = "code-quality-atlas[bot]"
APP_ID = "12345"
EVENT = PrEvent(REPO, 7, SHA_A)
_BASE = f"https://api.github.com/repos/{quote(OWNER, safe='')}/{quote(NAME, safe='')}"
_REVIEWS_URL = f"{_BASE}/pulls/7/reviews?per_page=100"


class Tokens:
    def token(self) -> str:
        return "ghs_post"


class GitHub:
    """The status endpoints' HTTP fake. Only what the status layer sends
    is served; everything else is a 404 the tests should not reach.
    `overrides` maps a URL substring to an HTTP status or an exception the
    matching call raises, for the defensive branches."""

    def __init__(
        self,
        *,
        review_list_status: int = 200,
        review_create_status: int = 200,
        review_update_status: int = 200,
        review_pages_forever: bool = False,
        overrides: dict[str, object] | None = None,
    ) -> None:
        self.calls: list[tuple[str, str, bytes | None]] = []
        self.reviews: list[dict[str, object]] = []
        self.review_list_status = review_list_status
        self.review_create_status = review_create_status
        self.review_update_status = review_update_status
        self.review_pages_forever = review_pages_forever
        self.overrides = overrides or {}

    def _overridden(self, url: str):
        for fragment, override in self.overrides.items():
            if fragment in url:
                if isinstance(override, Exception):
                    return override
                if isinstance(override, tuple):
                    status, payload = override
                    return HttpResponse(status, {}, payload)
                return HttpResponse(override, {}, b"")
        return None

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls.append((method, url, body))
        hit = self._overridden(url)
        if hit is not None:
            if isinstance(hit, Exception):
                raise hit
            return hit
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


def _publisher(github: GitHub) -> StatusPublisher:
    return StatusPublisher(
        github,
        Tokens(),
        bot_login=BOT,
    )


def _review_calls(github: GitHub) -> list[tuple[str, str]]:
    return [(method, url) for method, url, _ in github.calls if "/reviews" in url]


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
        "BASE is 9500 bytes, over the 9437184-byte upload cap"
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
        "review exited 3: source tree refused: BASE is 9500 bytes, over "
        "the 9437184-byte upload cap; SECRET_TOKEN_VALUE was here"
    )
    reason = reason_class(tail)
    body = status_body(EVENT, REFUSED, reason)
    assert reason == SIZE_CAP
    assert "SECRET_TOKEN_VALUE" not in body
    assert "BASE is 9500" not in body
    assert "9437184" not in body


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
        ("draft parse failed: DraftParseError: x", INTERNAL_ERROR),
    ):
        phase, classified = phase_for_error(error)
        assert (phase, classified) == (FAILED, reason)
        assert not is_refusal(classified)


def test_the_status_body_is_fixed_text_and_the_marker():
    body = status_body(EVENT, REFUSED, SIZE_CAP)
    assert status_marker_for(status_key(EVENT)) in body
    assert EVENT.head_sha[:12] in body
    assert body == status_body(EVENT, REFUSED, SIZE_CAP)
    assert check_summary(EVENT, STARTED) in status_body(EVENT, STARTED)
    assert check_summary(EVENT, COMPLETED) == (
        "The review of head `aaaaaaaaaaaa` finished and its "
        "advisory COMMENT review is posted on this pull request."
    )


def test_publish_refuses_an_unknown_phase_or_a_reasonless_refusal():
    publisher = _publisher(GitHub())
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


# -------------------------------- the comment path (the status review)


def test_the_ack_is_one_comment_review_with_the_marker():
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    posts = _review_bodies(github, "POST")
    assert len(posts) == 1
    assert posts[0]["commit_id"] == SHA_A
    assert posts[0]["event"] == "COMMENT"
    assert "comments" not in posts[0]
    assert status_marker_for(status_key(EVENT)) in posts[0]["body"]
    assert EVENT.head_sha[:12] in posts[0]["body"]


def test_a_redelivered_ack_updates_in_place():
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, STARTED) == ""
    # list, create, list, update-in-place: never a second ack review.
    assert ("PUT", f"{_BASE}/pulls/7/reviews/9") in _review_calls(github)
    assert len(_review_bodies(github, "POST")) == 1


def test_a_refusal_updates_the_ack_in_place():
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, REFUSED, SIZE_CAP) == ""
    assert ("PUT", f"{_BASE}/pulls/7/reviews/9") in _review_calls(github)
    assert len(_review_bodies(github, "POST")) == 1
    body = json.loads(
        next(body for method, _url, body in github.calls if method == "PUT")
    )["body"]
    assert "upload cap" in body
    assert status_marker_for(status_key(EVENT)) in body


def test_a_refused_update_falls_back_to_one_final_review():
    """When the in-place update is refused, the refusal is still visible:
    one further review with the final marker, and never a third."""
    github = GitHub(review_update_status=422)
    publisher = _publisher(github)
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


def test_a_refusal_without_an_ack_posts_its_own_notice():
    """A refusal that lands before any ack -- a funding or budget refusal
    never started a child -- is still on the pull request."""
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, REFUSED, BUDGET) == ""
    creates = _review_bodies(github, "POST")
    assert len(creates) == 1
    assert "review budget" in creates[0]["body"]


def test_a_superseded_head_without_a_status_review_gains_none():
    """A head whose review never started leaves no conversation entry
    behind when it is superseded."""
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, SUPERSEDED) == ""
    assert [call for call in _review_calls(github) if call[0] in {"POST", "PUT"}] == []


def test_a_superseded_head_with_a_status_review_is_updated():
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, SUPERSEDED) == ""
    body = json.loads(
        next(body for method, _url, body in github.calls if method == "PUT")
    )["body"]
    assert "newer push" in body


def test_a_completed_status_updates_the_ack_in_place():
    """The posted review is the completion's content, but the status
    entry above it must not keep claiming a review is running: the ack is
    updated in place -- no second conversation entry."""
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    assert publisher.publish(EVENT, COMPLETED) == ""
    body = json.loads(
        next(body for method, _url, body in github.calls if method == "PUT")
    )["body"]
    assert "finished and its advisory COMMENT review" in body
    assert status_marker_for(status_key(EVENT)) in body
    assert len(_review_bodies(github, "POST")) == 1


def test_a_completed_status_without_a_status_review_creates_none():
    """A head the ack never reached gains no completion entry: the posted
    review itself is what the conversation shows."""
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, COMPLETED) == ""
    assert [call for call in _review_calls(github) if call[0] in {"POST", "PUT"}] == []


def test_a_refused_completion_update_stays_one_review():
    """A completion whose in-place update is refused never posts a second
    review: the posted review beneath the entry is the content either
    way, and the error is the worker's telemetry event."""
    github = GitHub(review_update_status=422)
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    error = publisher.publish(EVENT, COMPLETED)
    assert "422" in error
    assert len(github.reviews) == 1


def test_a_covered_refusal_adds_no_conversation_entry():
    """The refused key's error post is on the pull request already; the
    comment path stays silent for it."""
    github = GitHub()
    publisher = _publisher(github)
    assert publisher.publish(EVENT, REFUSED, KEY_REFUSED, covered_by_post=True) == ""
    assert _review_calls(github) == []


def test_a_planted_marker_on_another_review_suppresses_nothing():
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
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", _REVIEWS_URL) in _review_calls(github)


def test_a_review_list_cut_off_at_the_page_cap_posts_nothing():
    """A truncated list cannot prove the head unposted, so the update is
    an error, never a second status review."""
    github = GitHub(review_pages_forever=True)
    publisher = _publisher(github)
    error = publisher.publish(EVENT, STARTED)
    assert error != ""
    assert ("POST", _REVIEWS_URL) not in _review_calls(github)


def test_the_marker_is_found_across_pages():
    github = GitHub()
    publisher = _publisher(github)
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


def test_a_failed_review_write_is_an_error_string_never_a_raise():
    github = GitHub(review_list_status=503)
    publisher = _publisher(github)
    error = publisher.publish(EVENT, STARTED)
    assert error != ""
    assert "503" in error


# -------------------------------- the defensive reads


def test_a_non_json_review_list_is_an_error():
    github = GitHub(overrides={"/pulls/7/reviews": (200, b"not json")})
    publisher = _publisher(github)
    assert "non-JSON" in publisher.publish(EVENT, STARTED)


def test_a_non_array_review_list_is_an_error():
    github = GitHub(overrides={"/pulls/7/reviews": (200, b'{"x": 1}')})
    publisher = _publisher(github)
    assert "non-array" in publisher.publish(EVENT, STARTED)


def test_a_review_list_link_off_the_api_is_refused():
    github = GitHub()
    github.review_pages_forever = True
    publisher = _publisher(github)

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


def test_a_review_with_an_unusable_id_is_not_the_status():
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
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    assert ("POST", _REVIEWS_URL) in _review_calls(github)


def test_a_dying_transport_is_an_error_string_never_a_raise():
    github = GitHub(overrides={"/reviews": BoundaryError("socket hung up")})
    publisher = _publisher(github)
    error = publisher.publish(EVENT, STARTED)
    assert "status review list failed" in error
    assert ("POST", _REVIEWS_URL) not in _review_calls(github)


def test_a_failing_fallback_list_is_named_with_the_update():
    github = GitHub(review_update_status=422)
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    # The PUT is refused and the fallback's own list read fails too.
    github.review_pages_forever = True
    github.overrides = {"/reviews?per_page=100&page=2": 503}
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "update was refused with HTTP 422" in error
    assert "fallback" in error and "503" in error


def test_a_failing_fallback_create_is_named_with_the_update():
    github = GitHub(review_update_status=422)
    publisher = _publisher(github)
    assert publisher.publish(EVENT, STARTED) == ""
    # Only the fallback's create is refused this time.
    github.review_create_status = 422
    error = publisher.publish(EVENT, REFUSED, SIZE_CAP)
    assert "422" in error
    # The fallback's create attempt was refused: still one review posted.
    assert len(github.reviews) == 1


def test_a_create_that_dies_mid_call_is_an_error_string():
    github = GitHub()
    publisher = _publisher(github)
    original = github.request

    def request(method, url, headers, body, timeout_s, max_bytes=None):
        if method == "POST":
            raise BoundaryError("socket hung up")
        return original(method, url, headers, body, timeout_s, max_bytes)

    github.request = request
    error = publisher.publish(EVENT, STARTED)
    assert "status review failed" in error


def test_an_update_that_dies_mid_call_is_an_error_string():
    github = GitHub()
    publisher = _publisher(github)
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


def test_a_failing_fallback_list_boundary_is_named_with_the_update():
    github = GitHub(review_update_status=422)
    publisher = _publisher(github)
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
