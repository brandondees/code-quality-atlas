# SPDX-License-Identifier: MIT
"""Pure readings of an OpenAI-compatible chat completion exchange, shared
by the operator-key client (`openrouter.py`) and the tenant-endpoint
client (`tenant_provider.py`): the reply's text and finish reason, the
output side of the settle, the wait before a retry, and the repeat of a
price or key read. Nothing here reads a key or holds state.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from atlas_reviewer.http import HttpResponse, answered
from atlas_reviewer.ports import (
    BoundaryError,
    Json,
    ResponseTooLargeError,
    TransportTimeoutError,
)
from atlas_reviewer.pricing import ModelTerms

# The answers that a later try of the same request may not get again.
RETRYABLE = frozenset({408, 429, 500, 502, 503, 504})
READ_RETRIES = 2

# A numeric Retry-After above this waits this long; the 3-call cap still bounds
# how many waits a review can make.
MAX_RETRY_WAIT = 8.0


def completion_message(data: Json) -> tuple[str, str]:
    choices = data.get("choices")
    first: Any = choices[0] if isinstance(choices, list) and choices else {}
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    finish = first.get("finish_reason") if isinstance(first, dict) else None
    return (content if isinstance(content, str) else ""), str(finish)


def output_cost(
    completion_t: int, reasoning_t: int | None, terms: ModelTerms
) -> Decimal | None:
    """Price the turn's output tokens when `usage.cost` is absent.

    The reported reasoning count is a subset of `completion_tokens` on the
    providers whose usage OpenRouter normalizes (OpenRouter's
    reasoning-tokens guide, fetched 2026-11-18: subtract
    `completion_tokens_details.reasoning_tokens` from `completion_tokens`
    to get the visible tokens; reasoning tokens "are considered output
    tokens and charged accordingly"), so a reported count inside the
    completion count splits it: the rest at the completion rate, the
    reasoning tokens at the reasoning rate -- or, when the catalog lists
    no reasoning rate, at the completion rate that absence stands for
    (reasoning tokens are billed as output tokens; a missing rate is not a
    free one). A count that claims to be
    larger than the completion count it sits in is not a usable split and
    reads as None -- the caller keeps the reservation, the way
    `_prompt_cost` treats counts that sum past `prompt_tokens`. With no
    reported count the whole completion count is priced at the higher of
    the two rates -- an upper bound that never undercounts a reasoning
    token billed above the completion rate and never exceeds the
    reservation's own per-token worst case (`budget.worst_case_usd` prices
    the same maximum), so a call whose reasoning count a response omits
    settles instead of keeping its full reservation as spent (issue #750:
    those keeps held the ceiling at a few calls on a large pull
    request)."""
    reasoning_rate = (
        terms.reasoning_rate if terms.reasoning_rate > 0 else terms.completion_rate
    )
    if reasoning_t is None:
        return completion_t * max(terms.completion_rate, reasoning_rate)
    if reasoning_t > completion_t:
        return None
    return (completion_t - reasoning_t) * terms.completion_rate + (
        reasoning_t * reasoning_rate
    )


def named_wait(header: str | None) -> float | None:
    """The seconds a numeric Retry-After names, capped, or None. An
    HTTP-date or a negative value is not numeric."""
    if header is None:
        return None
    try:
        seconds = float(header.strip())
    except ValueError:
        return None
    if seconds < 0 or not math.isfinite(seconds):
        return None
    return min(seconds, MAX_RETRY_WAIT)


def retry_wait(header: str | None, attempt: int) -> float:
    """Seconds before the next attempt: a numeric Retry-After, capped, else
    exponential backoff."""
    named = named_wait(header)
    return 2.0**attempt if named is None else named


def read_again(
    send: Callable[[], HttpResponse], sleep: Callable[[float], None]
) -> HttpResponse:
    """The answer to a price or key read, sent up to `READ_RETRIES` times
    more while the connection fails or the answer is a `RETRYABLE` one, so
    one blip before the first model call doesn't end the review. A read that
    timed out isn't repeated: it already had its whole time."""
    for attempt in range(1, READ_RETRIES + 1):
        named: str | None = None
        try:
            resp = answered(send)
        except (TransportTimeoutError, ResponseTooLargeError):
            raise
        except BoundaryError:
            pass
        else:
            if resp.status not in RETRYABLE:
                return resp
            named = resp.header("Retry-After")
        sleep(retry_wait(named, attempt))
    return answered(send)
