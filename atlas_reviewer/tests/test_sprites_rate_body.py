# SPDX-License-Identifier: MIT
"""The Sprites adapter's 429 body and org-fleet read: the `error` code
and `retry_after_seconds` a 429 body carries, the fleet limits `GET
/v1/sprites` names, and the org identity a client carries. Driven
through a recording transport; no test here touches the network."""

from __future__ import annotations

import json

import pytest

from atlas_reviewer.ports import BoundaryError, RateLimitedError, RefusedError
from atlas_reviewer.sprites_api import SpritesClient

from .helpers import Recorder, ok

_CONCURRENT = "concurrent_sprite_limit_exceeded"
_RATE = "sprite_creation_rate_limited"


def test_a_429_body_names_its_error_code():
    transport = Recorder(
        ok({"error": _CONCURRENT, "current_count": 10, "limit": 10}, status=429)
    )
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code == _CONCURRENT
    assert caught.value.retry_after is None


def test_a_creation_rate_429s_retry_after_seconds_is_carried():
    transport = Recorder(
        ok(
            {
                "error": _RATE,
                "limit": 10,
                "window_seconds": 60,
                "retry_after_seconds": 30,
            },
            status=429,
        )
    )
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code == _RATE
    assert caught.value.retry_after == 30.0


def test_the_retry_after_header_wins_over_the_body_seconds():
    transport = Recorder(
        ok(
            {"error": _RATE, "retry_after_seconds": 30},
            status=429,
            headers={"Retry-After": "45"},
        )
    )
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.retry_after == 45.0


def test_an_unreadable_429_body_carries_no_code_and_no_seconds():
    transport = Recorder(ok(body=b"gateway timed out", status=429))
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code is None
    assert caught.value.retry_after is None


@pytest.mark.parametrize("body", [[], None, "x", 5, True])
def test_a_429_body_that_is_not_an_object_carries_neither_field(body):
    transport = Recorder(ok(body=json.dumps(body).encode(), status=429))
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code is None
    assert caught.value.retry_after is None


@pytest.mark.parametrize("seconds", [True, False, -1, "soon", None])
def test_a_retry_after_seconds_that_is_not_a_finite_wait_is_not_carried(seconds):
    transport = Recorder(
        ok({"error": _RATE, "retry_after_seconds": seconds}, status=429)
    )
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code == _RATE
    assert caught.value.retry_after is None


def test_a_429s_infinity_and_nan_seconds_are_not_a_wait():
    # `json.loads` accepts the non-standard Infinity/NaN literals; no
    # wait can honor either, so neither is carried.
    for literal in (b"Infinity", b"-Infinity", b"NaN"):
        transport = Recorder(
            ok(body=b'{"error": "' + _RATE.encode() + b'", "retry_after_seconds": '
               + literal + b"}", status=429)
        )  # fmt: skip
        with pytest.raises(RateLimitedError) as caught:
            SpritesClient(transport, "t").create("cqa-rev-x")
        assert caught.value.retry_after is None, literal


@pytest.mark.parametrize("code", [5, "", None, True])
def test_an_error_code_that_is_not_a_string_is_not_carried(code):
    transport = Recorder(ok({"error": code}, status=429))
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code is None


def test_an_unknown_string_error_code_is_still_carried():
    """The two documented codes are what the document names, not all the
    server may ever say: a string code the parser does not know is still
    the server's own word, and it travels on the error for the caller to
    see and record."""
    transport = Recorder(ok({"error": "warm_pool_exhausted"}, status=429))
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code == "warm_pool_exhausted"


def test_a_body_nested_too_deep_for_the_parser_is_an_unreadable_body():
    """A hostile or misbehaving proxy's deeply nested 429 body is an
    unreadable body -- a rate signal with no readable shape -- not an
    unclassified crash: the parser's recursion limit is one more shape
    the read fails closed on."""
    deep = b"[" * 20000 + b"0" + b"]" * 20000
    transport = Recorder(ok(body=deep, status=429))
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code is None
    assert caught.value.retry_after is None


def test_an_unreadable_retry_after_header_leaves_the_body_seconds_the_wait():
    """The body's `retry_after_seconds` is the wait when the header is
    absent *or unreadable* -- a header that names no readable wait is no
    read at all, not a reason to ignore the body's own number."""
    transport = Recorder(
        ok(
            {"error": _RATE, "retry_after_seconds": 30},
            status=429,
            headers={"Retry-After": "soon"},
        )
    )
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.retry_after == 30.0


def test_a_429_body_with_an_unreadable_seconds_is_carried_as_none():
    transport = Recorder(
        ok({"error": _RATE, "retry_after_seconds": "soon"}, status=429)
    )
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(transport, "t").create("cqa-rev-x")
    assert caught.value.error_code == _RATE
    assert caught.value.retry_after is None


def test_org_limits_read_carries_the_fleet_limits():
    transport = Recorder(ok({"sprites": [], "running_limit": 10, "warm_limit": 10}))
    client = SpritesClient(transport, "t")
    assert client.org_limits() == {
        "sprites": [],
        "running_limit": 10,
        "warm_limit": 10,
    }
    method, url = transport.requests[0][0], transport.requests[0][1]
    assert (method, url) == ("GET", "https://api.sprites.dev/v1/sprites")


def _page(*names, following=None):
    body = {"sprites": [{"name": name} for name in names], "has_more": False}
    if following is not None:
        body |= {"has_more": True, "next_continuation_token": following}
    return ok(body)


def test_the_names_read_follows_the_list_to_its_end():
    """The server is asked for the names that start this way, in its largest
    pages, and what it answers is still filtered here."""
    listed = "https://api.sprites.dev/v1/sprites"
    transport = Recorder(
        _page("cqa-rev-a-1", "someone-elses", following="t/2"),
        _page("cqa-rev-b-1", "cqa-rev-a-2"),
    )
    assert SpritesClient(transport, "t").names("cqa-rev-a") == (
        "cqa-rev-a-1",
        "cqa-rev-a-2",
    )
    assert [(sent[0], sent[1]) for sent in transport.requests] == [
        ("GET", f"{listed}?prefix=cqa-rev-a&max_results=500"),
        (
            "GET",
            f"{listed}?prefix=cqa-rev-a&max_results=500&continuation_token=t%2F2",
        ),
    ]


@pytest.mark.parametrize(
    "answer",
    [
        ok(body=b"not json"),
        ok(["cqa-rev-a"]),
        ok({"has_more": False}),
        ok({"sprites": []}),
        ok({"sprites": ["cqa-rev-a"], "has_more": False}),
        ok({"sprites": [{"id": "x"}], "has_more": False}),
        ok({"sprites": [], "has_more": True}),
    ],
    ids=[
        "not-json", "not-an-object", "no-list", "no-end-mark", "bare-entries",
        "nameless-entry", "no-next-page",
    ],
)  # fmt: skip
def test_a_list_that_is_not_read_whole_is_never_an_empty_one(answer):
    """The caller takes an empty answer as "no such Sprite is left"."""
    with pytest.raises(BoundaryError):
        SpritesClient(Recorder(answer), "t").names("cqa-rev-a")


def test_a_list_that_never_ends_is_refused():
    from atlas_reviewer.sprites_api import LIST_MAX_PAGES

    transport = Recorder(*[_page(following="same")] * (LIST_MAX_PAGES + 1))
    with pytest.raises(BoundaryError, match="did not end"):
        SpritesClient(transport, "t").names("cqa-rev-a")
    assert len(transport.requests) == LIST_MAX_PAGES


def test_an_unreadable_org_limits_body_is_a_boundary_error():
    transport = Recorder(ok(body=b"not json"))
    with pytest.raises(BoundaryError):
        SpritesClient(transport, "t").org_limits()


def test_an_org_limits_body_that_is_not_an_object_is_a_boundary_error():
    transport = Recorder(ok(body=b"[]"))
    with pytest.raises(BoundaryError):
        SpritesClient(transport, "t").org_limits()


def test_an_org_limits_read_refused_is_its_own_refusal():
    transport = Recorder(ok(status=403))
    with pytest.raises(RefusedError):
        SpritesClient(transport, "t").org_limits()


def test_the_org_key_is_a_digest_and_never_the_token():
    one = SpritesClient(Recorder(), "org/1/secret-token")
    again = SpritesClient(Recorder(), "org/1/secret-token")
    different = SpritesClient(Recorder(), "org/2/other-token")
    assert one.org_key == again.org_key
    assert one.org_key != different.org_key
    assert "secret-token" not in one.org_key
    assert json.dumps(one.org_key)  # a plain string, safe to log
