# SPDX-License-Identifier: MIT
"""The one place the controller and the CLI read agentic limits.

A flag wins over its environment variable, and an unset value keeps the
default. The five review limits refuse a cleared or unparseable value.
The three per-call token limits stay unset here when the operator does
not name them; `resolve_per_call` then takes them from the model.
`diff_prefix_share` (D65) is the share of the model's input room the
shared diff prefix may take; 0 turns the shared prefix off.
`page_mask_share` (D1085) is the share of the same room at which read
diff pages are replaced by a controller note; 0 never masks. That room
is held to `page_mask_tokens` (D1302) at most. The
quote-repair bound and the quote-checker window (D64) are bounded here
too: `ATLAS_QUOTE_REPAIRS` is 0 to 3 repair turns per attempt, and
`ATLAS_QUOTE_TOLERANCE` is the window in lines, 0 to 8; 0 also turns off the whole-file
relocation of a quote found elsewhere in its file (D1294).
`ATLAS_SECOND_LOOKS` (D1252) is 0 or 1 second-look turns per lens
attempt, default 0. The reasoning
the request asks for is parsed here too: `ATLAS_LENS_FRAMING` (D1255)
is `routine` (default) or `gated`, and `ATLAS_REASONING_EFFORT` is
`low`, `medium` or `high` (default `medium`), and an explicit
`ATLAS_REASONING_MAX_TOKENS` sends the token hint instead. D68 adds the
three review-wide derivation knobs: `ATLAS_PER_LENS_CALLS` and
`ATLAS_PER_LENS_USD` are the per-lens call and dollar budgets a
multi-lens review's review-wide limits derive from, and
`ATLAS_REVIEW_CEILING_USD` is the absolute per-review dollar ceiling
the derived reservation clamps to. The one-shot review does not read
this: its 3 calls, $3 and 200k input cap stay D25's.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from atlas_reviewer.lens_loop import (
    LENS_FRAMINGS,
    MAX_CALL_RETRIES,
    REASONING_EFFORTS,
    AgenticLimits,
    ReasoningEffort,
)

# The closed set the effort's parse accepts, keyed by the exact strings
# the flag and the variable take, derived from the type's own tuple so
# the two cannot drift. A mapping keeps the parse's return a
# `ReasoningEffort` for the type checker without a second membership
# test downstream.
_EFFORT_LEVELS: Mapping[str, ReasoningEffort] = {
    level: level for level in REASONING_EFFORTS
}

ENV = {
    "reservation_usd": "ATLAS_RESERVATION_USD",
    "max_calls": "ATLAS_MAX_CALLS",
    "max_turns": "ATLAS_MAX_TURNS",
    "lens_wall_s": "ATLAS_LENS_WALL_S",
    "review_wall_s": "ATLAS_REVIEW_WALL_S",
    "no_progress_turns": "ATLAS_NO_PROGRESS_TURNS",
    "duplicate_calls": "ATLAS_DUPLICATE_CALLS",
    "quote_repairs": "ATLAS_QUOTE_REPAIRS",
    "quote_tolerance": "ATLAS_QUOTE_TOLERANCE",
    "second_looks": "ATLAS_SECOND_LOOKS",
    "max_input_tokens": "ATLAS_MAX_INPUT_TOKENS",
    "max_output_tokens": "ATLAS_MAX_OUTPUT_TOKENS",
    "reasoning_max_tokens": "ATLAS_REASONING_MAX_TOKENS",
    "reasoning_effort": "ATLAS_REASONING_EFFORT",
    "pool_size": "ATLAS_POOL_SIZE",
    "diff_prefix_share": "ATLAS_DIFF_PREFIX_SHARE",
    "page_mask_share": "ATLAS_PAGE_MASK_SHARE",
    "page_mask_tokens": "ATLAS_PAGE_MASK_TOKENS",
    "create_retries": "ATLAS_CREATE_RETRIES",
    "create_concurrency": "ATLAS_CREATE_CONCURRENCY",
    "per_lens_calls": "ATLAS_PER_LENS_CALLS",
    "per_lens_usd": "ATLAS_PER_LENS_USD",
    "review_ceiling_usd": "ATLAS_REVIEW_CEILING_USD",
    "call_retries": "ATLAS_CALL_RETRIES",
    "min_output_tokens": "ATLAS_MIN_OUTPUT_TOKENS",
    "lens_framing": "ATLAS_LENS_FRAMING",
}

# The review-wide limits whose configured value wins over D68's
# derivation when the operator set it here (`review_wide` reads this).
_REVIEW_WIDE = frozenset({"max_calls", "reservation_usd", "review_wall_s"})


def load_agentic_limits(
    env: Mapping[str, str],
    **flags: str | None,
) -> AgenticLimits:
    """`flags` are the CLI strings, keyed by the limit name. None means
    the flag was omitted, so the environment variable is read. An empty
    flag is a value and is refused, so it cannot fall through to the
    variable. An empty variable is still omitted. `resolve` then refuses
    a value that is not a usable limit. The returned limits carry in
    `explicit` the review-wide limit names that were set here, so
    `review_wide.derive_review_wide` leaves those alone (D68)."""
    unknown = set(flags) - set(ENV)
    if unknown:
        raise ValueError("unknown agentic limit: " + ", ".join(sorted(unknown)))
    limits = AgenticLimits()
    explicit: set[str] = set()
    for name, variable in ENV.items():
        if name in flags:
            raw = flags[name]
            if raw is None:
                raw = env.get(variable)
            elif raw == "":
                raise ValueError(f"{name} was given an empty value")
        else:
            raw = env.get(variable)
        if raw is None or raw == "":
            continue
        explicit.add(name)
        limits = _apply(limits, name, raw)
    limits = replace(limits, explicit=frozenset(explicit) & _REVIEW_WIDE)
    # The per-lens-against-review-wide relations are not checked here: on
    # the multi-lens path the review-wide values are derived above the
    # configured ones (D68), and the derivation re-checks the relations
    # against the totals it produces. The single-lens path re-resolves
    # with them on.
    limits.resolve(cross_limits=False)
    return limits


def _apply(limits: AgenticLimits, name: str, raw: str) -> AgenticLimits:
    if name == "reservation_usd":
        return replace(limits, reservation_usd=_amount(name, raw))
    if name == "per_lens_usd":
        return replace(limits, per_lens_usd=_amount(name, raw))
    if name == "review_ceiling_usd":
        return replace(limits, review_ceiling_usd=_amount(name, raw))
    applied = _apply_positive_int(limits, name, raw)
    if applied is not None:
        return applied
    if name == "lens_wall_s":
        return replace(limits, lens_wall_s=_positive_seconds(name, raw))
    if name == "review_wall_s":
        return replace(limits, review_wall_s=_positive_seconds(name, raw))
    if name == "quote_repairs":
        return replace(limits, quote_repairs=_bounded_int(name, raw, 3))
    if name == "quote_tolerance":
        return replace(limits, quote_tolerance=_bounded_int(name, raw, 8))
    if name == "second_looks":
        return replace(limits, second_looks=_bounded_int(name, raw, 1))
    if name in ("reasoning_effort", "lens_framing"):
        return _apply_choice(limits, name, raw)
    if name == "create_retries":
        return replace(limits, create_retries=_int_in_range(name, raw, 0, 24))
    if name == "create_concurrency":
        return replace(limits, create_concurrency=_int_in_range(name, raw, 1, 64))
    if name == "diff_prefix_share":
        return replace(limits, diff_prefix_share=_share(name, raw))
    if name == "page_mask_share":
        return replace(limits, page_mask_share=_share(name, raw))
    raise ValueError(f"unknown agentic limit {name}")  # pragma: no cover


def _apply_choice(limits: AgenticLimits, name: str, raw: str) -> AgenticLimits:
    """The closed-set limits, applied. Split from `_apply` so each stays
    under the complexity gate."""
    if name == "reasoning_effort":
        return replace(limits, reasoning_effort=_reasoning_effort(name, raw))
    return replace(limits, lens_framing=_lens_framing(name, raw))


def _lens_framing(name: str, raw: str) -> str:
    """D1255's closed set of lens prompt framings, refused by name."""
    if raw not in LENS_FRAMINGS:
        raise ValueError(
            f"{name} must be one of {', '.join(LENS_FRAMINGS)}, not {raw!r} "
            f"(set it with {ENV[name]})"
        )
    return raw


def _reasoning_effort(name: str, raw: str) -> ReasoningEffort:
    """The closed set of effort levels the request may name. An unknown
    value is refused with the flag and the variable that set it, like the
    other limits' refusals name their setting."""
    value = _EFFORT_LEVELS.get(raw)
    if value is None:
        raise ValueError(
            f"{name} must be one of low, medium, high, not {raw!r} "
            f"(set it with --{name.replace('_', '-')} or {ENV[name]})"
        )
    return value


def _apply_positive_int(
    limits: AgenticLimits, name: str, raw: str
) -> AgenticLimits | None:
    """The plain positive-integer limits, applied; None for any other
    name. Split from `_apply` so each stays under the complexity gate."""
    if name == "max_calls":
        return replace(limits, max_calls=_positive_int(name, raw))
    if name == "max_turns":
        return replace(limits, max_turns=_positive_int(name, raw))
    if name == "no_progress_turns":
        return replace(limits, no_progress_turns=_positive_int(name, raw))
    if name == "duplicate_calls":
        return replace(limits, duplicate_calls=_positive_int(name, raw))
    if name == "max_input_tokens":
        return replace(limits, max_input_tokens=_positive_int(name, raw))
    if name == "max_output_tokens":
        return replace(limits, max_output_tokens=_positive_int(name, raw))
    if name == "reasoning_max_tokens":
        return replace(limits, reasoning_max_tokens=_positive_int(name, raw))
    if name == "pool_size":
        return replace(limits, pool_size=_positive_int(name, raw))
    if name == "per_lens_calls":
        return replace(limits, per_lens_calls=_positive_int(name, raw))
    if name == "page_mask_tokens":
        return replace(limits, page_mask_tokens=_bounded_int(name, raw, 10_000_000))
    if name == "call_retries":
        return replace(limits, call_retries=_bounded_int(name, raw, MAX_CALL_RETRIES))
    if name == "min_output_tokens":
        return replace(limits, min_output_tokens=_positive_int(name, raw))
    return None


def _amount(name: str, raw: str) -> Decimal:
    try:
        return Decimal(raw)
    except InvalidOperation:
        raise ValueError(f"{name} must be a positive amount, not {raw!r}") from None


def _positive_int(name: str, raw: str) -> int:
    return _int_in_range(name, raw, 1, None)


def _int_in_range(name: str, raw: str, low: int, high: int | None) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, not {raw!r}") from None
    if value < low or (high is not None and value > high):
        span = f"from {low} to {high}" if high is not None else f"of at least {low}"
        raise ValueError(f"{name} must be an integer {span}, not {raw!r}")
    return value


def _bounded_int(name: str, raw: str, hi: int) -> int:
    """A non-negative integer at most `hi` (D64): 0 disables the guard it
    bounds, and a value past `hi` is the runaway the guard exists to
    prevent."""
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(
            f"{name} must be an integer from 0 to {hi}, not {raw!r}"
        ) from None
    if not 0 <= value <= hi:
        raise ValueError(f"{name} must be an integer from 0 to {hi}, not {raw!r}")
    return value


def _positive_seconds(name: str, raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(
            f"{name} must be a positive number of seconds, not {raw!r}"
        ) from None
    if value <= 0:
        raise ValueError(f"{name} must be a positive number of seconds, not {raw!r}")
    return value


def _share(name: str, raw: str) -> float:
    """A share of the model's input room: the shared diff prefix's
    (D65), or the page mask's trigger (D1085). 0 turns the feature off;
    nothing above 1 is a share."""
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number from 0 to 1, not {raw!r}") from None
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be a number from 0 to 1, not {raw!r}")
    return value
