# SPDX-License-Identifier: MIT
"""Bounded retries for requests that are safe to repeat: the shared
`Backoff` schedule, how GitHub says "wait", and a transport that applies
both. Nothing here holds a credential or reads an environment.
"""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPException

from atlas_reviewer.http import HttpResponse, Transport
from atlas_reviewer.ports import (
    BoundaryError,
    RateLimitedError,
    ResponseTooLargeError,
    TransportError,
)
from atlas_reviewer.sprites_api import parse_retry_after


@dataclass(frozen=True)
class Backoff:
    """One retry contract's shape -- the parameters every retry loop
    shares instead of each carrying its own schedule (#943): `retries`
    waits after the first attempt, each doubling from `base_s` and capped
    at `cap_s`; a scheduled wait is drawn under jitter so pooled callers
    do not retry in step, half-jitter (half to the whole of the wait) by
    default and full jitter (uniform from zero up to the wait) when
    `full_jitter` is set; and a Retry-After the server named is honored
    over the schedule, never earlier than it says (at most a tenth more,
    so pooled callers still do not retry in step), clamped to
    `retry_after_cap_s` when the contract sets one and to `cap_s`
    otherwise."""

    retries: int
    base_s: float
    cap_s: float
    full_jitter: bool = False
    retry_after_cap_s: float | None = None

    def waits(self) -> tuple[float, ...]:
        """The scheduled wait ceilings, one per retry."""
        return tuple(
            min(self.base_s * 2**i, self.cap_s) for i in range(max(self.retries, 0))
        )

    def wait(self, attempt: int, retry_after: float | None = None) -> float:
        """The wait before retry number `attempt` (0-based): the server's
        Retry-After when it named one, else the scheduled wait, jittered."""
        if retry_after is not None:
            cap = (
                self.retry_after_cap_s
                if self.retry_after_cap_s is not None
                else self.cap_s
            )
            base = min(max(retry_after, 0.0), cap)
            return base * random.uniform(1.0, 1.1)
        scheduled = min(self.base_s * 2 ** max(attempt, 0), self.cap_s)
        if self.full_jitter:
            return random.uniform(0.0, scheduled)
        return scheduled * random.uniform(0.5, 1.0)


GITHUB_BACKOFF = Backoff(retries=2, base_s=1.0, cap_s=8.0, retry_after_cap_s=60.0)
"""Two retries for a GitHub read or token mint."""

RETRY_TOTAL_S = 120.0
"""What one `RetryingTransport` may add to its caller's run by default, over
all its requests: a review makes dozens of reads, and an outage must not
cost each of them a full schedule. It decides whether another retry starts,
not how long one may take: a retry sent just before the total runs out still
has its caller's own timeout."""

PASSING_STATUSES = frozenset({502, 503, 504})
"""A gateway's answer for a server that could not be reached in time."""

_UNNAMED_LIMIT_WAIT_S = 60.0
"""GitHub's own rule for a rate limit that names no time: wait a minute
(docs.github.com, "Best practices for using the REST API")."""


def rate_limited(response: HttpResponse) -> bool:
    """Whether GitHub refused for rate, not for the request itself: a 429,
    or a 403 that names a wait, has no requests left, or says "secondary
    rate limit". Any other 403 is a missing permission."""
    if response.status == 429:
        return True
    return response.status == 403 and (
        response.header("Retry-After") is not None
        or response.header("x-ratelimit-remaining") == "0"
        or b"secondary rate limit" in response.body.lower()
    )


def rate_limit_wait(
    response: HttpResponse, now: Callable[[], float] = time.time
) -> float:
    """Seconds until a rate-limited request may be sent again: the
    `Retry-After`, or the reset time once no request is left, or GitHub's
    own minute when it named neither."""
    named = parse_retry_after(response.header("Retry-After"))
    if named is not None:
        return named
    reset = response.header("x-ratelimit-reset") or ""
    if response.header("x-ratelimit-remaining") == "0" and (
        reset.isascii() and reset.isdigit()
    ):
        return max(float(reset) - now(), 0.0)
    return _UNNAMED_LIMIT_WAIT_S


def may_pass(exc: BaseException) -> bool:
    """Whether a failed GitHub read may succeed later (#1383): no answer
    arrived, or GitHub answered with a 5xx or a rate limit. Any other
    refusal, and an answer this service cannot use, stay as they are."""
    refused = getattr(exc, "response", None)
    if isinstance(refused, HttpResponse):
        # A token mint names its answer, not its status.
        return refused.status >= 500 or rate_limited(refused)
    if isinstance(exc, (OSError, TransportError, RateLimitedError)):
        return True
    status = exc.http_status if isinstance(exc, BoundaryError) else None
    if status is not None:
        return status >= 500
    # `http.transport_error` names a lost connection by its cause.
    return isinstance(exc.__cause__, (OSError, HTTPException))


class RetryingTransport:
    """Sends a request again when it was lost or refused in passing: a
    transport error, a 502, 503 or 504, or a rate limit. Only `methods` are
    repeated, so the caller names what is safe to send twice.

    A wait the server named is kept, never shortened: one longer than the
    backoff allows, or than what is left of `total_s`, ends the retries, and
    the caller gets the answer it had. A request that never got an answer
    raises `TransportError` (a timeout stays a `TransportTimeoutError`). An
    error answer whose body was cut is judged by its status, like a whole
    one, and raises with that status still on it."""

    def __init__(
        self,
        inner: Transport,
        *,
        methods: frozenset[str] = frozenset({"GET"}),
        backoff: Backoff = GITHUB_BACKOFF,
        total_s: float = RETRY_TOTAL_S,
        sleep: Callable[[float], object] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._inner = inner
        self._methods = methods
        self._backoff = backoff
        self._left = total_s
        self._lock = threading.Lock()
        self._sleep = sleep
        self._monotonic, self._now = monotonic, now

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_s: float,
        max_bytes: int | None = None,
    ) -> HttpResponse:
        def attempt() -> HttpResponse | TransportError:
            try:
                return self._inner.request(
                    method, url, headers, body, timeout_s, max_bytes
                )
            except ResponseTooLargeError:
                raise
            except TransportError as exc:
                return exc
            except BoundaryError as exc:
                lost = TransportError(str(exc))
                lost.cut_answer, lost.http_status = exc.cut_answer, exc.http_status
                lost.__cause__ = exc
                return lost

        result = attempt()
        retries = self._backoff.retries if method in self._methods else 0
        for number in range(retries):
            wait = self._wait(result, number)
            if wait is None:
                break
            started = self._monotonic()
            try:
                (self._sleep or time.sleep)(wait)
                result = attempt()
            finally:
                with self._lock:
                    self._left -= self._monotonic() - started
        if isinstance(result, TransportError):
            raise result
        return result

    def _wait(self, result: HttpResponse | TransportError, number: int) -> float | None:
        """Seconds before the next attempt, or None when there is none."""
        named: float | None = None
        answer = result if isinstance(result, HttpResponse) else result.cut_answer
        if answer is not None:
            if rate_limited(answer):
                named = rate_limit_wait(answer, self._now)
            elif answer.status in PASSING_STATUSES:
                # A zero names no wait, so the schedule's own stands.
                named = parse_retry_after(answer.header("Retry-After")) or None
            else:
                return None
            cap = self._backoff.retry_after_cap_s
            if cap is not None and named is not None and named > cap:
                return None
        wait = self._backoff.wait(number, named)
        with self._lock:
            if named is not None and named <= self._left:
                # Only the jitter may be cut to fit, never the named wait.
                wait = min(wait, self._left)
            return wait if wait <= self._left else None
