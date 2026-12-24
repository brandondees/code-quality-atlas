# SPDX-License-Identifier: MIT
"""Pure readings of an OpenAI-compatible chat completion exchange, shared
by the operator-key client (`openrouter.py`) and the tenant-endpoint
client (`tenant_provider.py`): the reply's text and finish reason, the
output side of the settle, and the wait before a retry. Nothing here
reads a key, sends a request or holds state.
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from atlas_reviewer.ports import Json
from atlas_reviewer.pricing import ModelTerms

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


def retry_wait(header: str | None, attempt: int) -> float:
    """Seconds before the next attempt: a numeric Retry-After, capped, else
    exponential backoff. An HTTP-date or a negative value is not numeric."""
    backoff = 2.0**attempt
    if header is None:
        return backoff
    try:
        seconds = float(header.strip())
    except ValueError:
        return backoff
    if seconds < 0 or not math.isfinite(seconds):
        return backoff
    return min(seconds, MAX_RETRY_WAIT)
