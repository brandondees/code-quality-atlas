# SPDX-License-Identifier: MIT
"""The retrying transport (issue #1392): what is sent again, how long it
waits, and what bounds it. No test here sleeps or touches the network."""

import pytest

from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ports import (
    BoundaryError,
    ResponseTooLargeError,
    TransportError,
    TransportTimeoutError,
)
from atlas_reviewer.retry import (
    GITHUB_BACKOFF,
    RETRY_TOTAL_S,
    RetryingTransport,
    rate_limit_wait,
    rate_limited,
)

from .helpers import FakeClock, cut_answer, ok

URL = "https://api.github.com/x"
FINE = ok({"x": 1})


class Scripted:
    """Answers each request with the next entry, raising an exception one.
    `takes_s` is the time every attempt takes on the clock."""

    def __init__(self, *answers, clock=None, takes_s=0.0):
        self.answers, self.calls = list(answers), 0
        self.clock, self.takes_s = clock or FakeClock(), takes_s

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls += 1
        self.clock.advance(self.takes_s)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def send(*answers, method="GET", takes_s=0.0, **kw):
    """One request through the transport: its answer or error, how many
    times it was sent, and the waits between."""
    inner = Scripted(*answers, takes_s=takes_s)
    waits: list[float] = []

    def sleep(seconds):
        waits.append(seconds)
        inner.clock.advance(seconds)

    transport = RetryingTransport(
        inner, sleep=sleep, monotonic=inner.clock.monotonic, now=lambda: 1000.0, **kw
    )
    try:
        result = transport.request(method, URL, {}, None, 30.0)
    except BoundaryError as exc:
        result = exc
    return result, inner.calls, waits


@pytest.mark.parametrize(
    "passing",
    [
        ok(status=502),
        ok(status=503),
        ok(status=504),
        BoundaryError("connection refused"),
        TransportTimeoutError("timed out"),
    ],
)
def test_a_passing_failure_is_sent_again(passing):
    result, calls, waits = send(passing, FINE)
    assert (result, calls) == (FINE, 2)
    assert 0 < waits[0] <= GITHUB_BACKOFF.base_s


def test_the_last_answer_stands_once_the_retries_are_spent():
    result, calls, _ = send(*[ok(status=502)] * 5)
    assert isinstance(result, HttpResponse) and result.status == 502
    assert calls == 1 + GITHUB_BACKOFF.retries


def test_a_request_never_answered_ends_as_a_transport_error():
    result, _, _ = send(*[BoundaryError("connection refused")] * 3)
    assert isinstance(result, TransportError)
    assert str(result) == "connection refused"
    result, _, _ = send(*[TransportTimeoutError("timed out")] * 3)
    assert isinstance(result, TransportTimeoutError)


@pytest.mark.parametrize("status", [200, 302, 400, 401, 403, 404, 406, 422, 500])
def test_any_other_answer_stands_at_once(status):
    _, calls, _ = send(ok(status=status))
    assert calls == 1


def test_an_answer_whose_body_was_cut_is_judged_by_its_status():
    """A refusal stands at once and keeps its status for the caller; a
    gateway error or a rate limit is waited out like a whole one."""
    result, calls, _ = send(cut_answer(422), method="GET")
    assert isinstance(result, TransportError) and calls == 1
    assert result.cut_answer is not None and result.cut_answer.status == 422
    assert result.http_status == 422
    result, calls, _ = send(cut_answer(503), FINE)
    assert (result, calls) == (FINE, 2)
    result, calls, waits = send(cut_answer(429, {"Retry-After": "30"}), FINE)
    assert (result, calls) == (FINE, 2) and waits[0] >= 30
    _, calls, _ = send(cut_answer(429, {"Retry-After": "600"}))
    assert calls == 1


def test_a_response_over_its_cap_is_not_fetched_again():
    result, calls, _ = send(ResponseTooLargeError("over"))
    assert isinstance(result, ResponseTooLargeError)
    assert calls == 1


def test_only_the_named_methods_are_repeated():
    _, calls, _ = send(ok(status=502), method="POST")
    assert calls == 1
    _, calls, _ = send(ok(status=502), FINE, method="POST", methods=frozenset({"POST"}))
    assert calls == 2


@pytest.mark.parametrize(
    ("limited", "least"),
    [
        (ok(status=429, headers={"Retry-After": "30"}), 30.0),
        (ok(status=403, headers={"Retry-After": "5"}), 5.0),
        (
            ok(
                status=403,
                headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1040"},
            ),
            40.0,
        ),
        (ok(status=403, body=b"You exceeded a Secondary Rate Limit."), 60.0),
    ],
    ids=["429", "403 with a wait", "none left", "secondary"],
)
def test_a_rate_limit_waits_as_long_as_github_asks(limited, least):
    result, calls, waits = send(limited, FINE)
    assert (result, calls) == (FINE, 2)
    assert least <= waits[0] <= least * 1.1


@pytest.mark.parametrize("status", [502, 503, 504])
def test_a_gateway_error_that_names_a_wait_is_given_it(status):
    named = ok(status=status, headers={"Retry-After": "30"})
    result, calls, waits = send(named, FINE)
    assert (result, calls) == (FINE, 2)
    assert 30.0 <= waits[0] <= 33.0
    too_long = ok(status=status, headers={"Retry-After": "600"})
    assert send(too_long) == (too_long, 1, [])
    unreadable = ok(status=status, headers={"Retry-After": "soon"})
    _, _, waits = send(unreadable, FINE)
    assert waits[0] <= GITHUB_BACKOFF.base_s


@pytest.mark.parametrize("draw", [1.0, 1.1])
def test_a_wait_that_just_fits_the_total_is_not_lost_to_its_jitter(monkeypatch, draw):
    """GitHub's own minute against the mint's one-minute total: the jitter
    is there to spread callers, not to refuse the wait."""
    monkeypatch.setattr("atlas_reviewer.retry.random.uniform", lambda _a, _b: draw)
    limited = ok(status=429)
    assert send(limited, FINE, total_s=60.0) == (FINE, 2, [60.0])
    assert send(limited, total_s=59.9) == (limited, 1, [])


@pytest.mark.parametrize(
    "limited",
    [
        ok(status=429, headers={"Retry-After": "600"}),
        ok(
            status=403,
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "4600"},
        ),
    ],
)
def test_a_wait_longer_than_the_cap_is_never_cut_short(limited):
    result, calls, waits = send(limited)
    assert (result, calls, waits) == (limited, 1, [])


def test_the_total_bounds_every_request_the_transport_makes():
    """An outage must not cost each of a review's dozens of reads a full
    schedule: once the total is spent, a read fails on its first answer."""
    clock = FakeClock()
    inner = Scripted(
        *[TransportTimeoutError("timed out")] * 100, clock=clock, takes_s=30
    )
    transport = RetryingTransport(
        inner, sleep=clock.advance, monotonic=clock.monotonic, now=lambda: 0.0
    )
    for _ in range(20):
        with pytest.raises(TransportTimeoutError):
            transport.request("GET", URL, {}, None, 30.0)
    extra = clock.monotonic() - 20 * 30
    # The attempt that crosses the total still ends.
    assert RETRY_TOTAL_S - 10 <= extra <= RETRY_TOTAL_S + 31
    assert inner.calls < 26


def test_a_retry_that_raises_is_charged_to_the_total():
    """Log collection skips an oversized log and reads the next one, so an
    uncharged wait would be free every time."""
    clock = FakeClock()
    limited = ok(status=429, headers={"Retry-After": "30"})
    inner = Scripted(*[limited, ResponseTooLargeError("over")] * 10, clock=clock)
    transport = RetryingTransport(
        inner, sleep=clock.advance, monotonic=clock.monotonic, now=lambda: 0.0
    )
    for _ in range(10):
        try:
            transport.request("GET", URL, {}, None, 30.0)
        except ResponseTooLargeError:
            continue
        break
    assert clock.monotonic() <= RETRY_TOTAL_S


def test_an_ordinary_403_with_requests_left_is_not_a_rate_limit():
    plain = ok(status=403, headers={"x-ratelimit-remaining": "4999"})
    assert not rate_limited(plain)
    assert rate_limited(ok(status=429))
    assert rate_limit_wait(ok(status=429)) == 60.0
