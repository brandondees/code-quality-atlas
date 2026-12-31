"""The lens loop's limits: the default constants, `AgenticLimits` and the
`Limits` a review runs on, their checks, and the per-call bounds derived
from the model's terms. Moved out of `lens_loop` (#1394) so that a module
that only needs a limit does not import the whole loop."""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from decimal import Decimal
from typing import Literal

from atlas_reviewer.attestation import RETRIES
from atlas_reviewer.limit_stop import SETTINGS, LimitRefused, hit
from atlas_reviewer.pricing import ModelTerms
from atlas_reviewer.runner import DEFAULT_CREATE_CONCURRENCY, DEFAULT_CREATE_RETRIES

POOL_SIZE = 1
# Brandon's provisional defaults, 2026-11-11: headroom, configurable,
# to be revisited after live runs.
DEFAULT_RESERVATION_USD = Decimal(5)
DEFAULT_MAX_CALLS = 50
DEFAULT_MAX_TURNS = 50
DEFAULT_LENS_WALL_S = 1200
DEFAULT_REVIEW_WALL_S = 3600
# The no-progress detector's thresholds (D58, D66): `no_progress_turns`
# consecutive turns that brought the lens nothing new -- no successful
# call the attempt has not made before, no new verified finding -- or
# `duplicate_calls` identical calls at any coverage, inject one finalize
# nudge. The window is the same on the paged and the shared-prefix path.
DEFAULT_NO_PROGRESS_TURNS = 6
DEFAULT_DUPLICATE_CALLS = 3
# The share of the resolved per-call input cap the shared diff prefix may
# take (D65, issue #696). The rest is the lens's work: tool results,
# history and the reply. 0 turns the shared prefix off and every review
# pages, as before the prefix existed.
DEFAULT_DIFF_PREFIX_SHARE = 0.5
# Masking read diff pages (D1085, Q26). On the paged path every page a
# lens reads is resent on every later turn, so a diff larger than the
# model's window cannot be finished. Once the next request's input bound
# reaches `page_mask_share` of the resolved per-call input cap, the pages
# of files whose `diff_file` chain is complete are replaced, in the
# conversation only, by a short controller note; the read record stays
# the controller's (`_DiffPages`). Every number is a share of the room
# the model itself names, so nothing here is sized for one model. 0
# turns masking off and the conversation only grows, as before.
DEFAULT_PAGE_MASK_SHARE = 0.5
# The room masking measures itself against is at most this many tokens
# when it is set (issue #1093 cost work, D1302). The Haiku 5.5 endpoint
# bills every token of a call at five times the rate once its prompt passes
# 100,000 tokens, and a paged conversation on a million-token window grows
# far past that before the first mask. With the share at 0.5, a 200,000
# cap masks finished files' pages when the next request nears 100,000
# tokens. It is off by default: a paired live review of #1093 on the BYOK
# Anthropic route found no saving, because every mask pass rewrites the
# provider's cache from the first changed message and the review took
# longer. 0 leaves the room as the model names it.
DEFAULT_PAGE_MASK_TOKENS = 0
# The quote-repair turn (D64): one bounded repair turn per attempt when
# the quote checker rejects a quote, and the ±-lines window the checker
# searches around a citation. Both are guards against runaway repair
# loops and against a window wide enough to verify a quote far from its
# citation, not levers to make reviews cheaper.
DEFAULT_QUOTE_REPAIRS = 1
DEFAULT_QUOTE_TOLERANCE = 3

# D68: the per-lens values a multi-lens review's review-wide limits
# derive from, and the absolute per-review dollar ceiling they clamp to.
# The per-lens defaults are the 2026-11-11 review-wide defaults
# re-scoped per lens, so an unconfigured one-lens review keeps the same
# numbers it always had. None on the `AgenticLimits` field means the
# default here applies.
DEFAULT_PER_LENS_CALLS = DEFAULT_MAX_CALLS
DEFAULT_PER_LENS_USD = DEFAULT_RESERVATION_USD
DEFAULT_REVIEW_CEILING_USD = Decimal("10.00")
DEFAULT_CALL_RETRIES = 1
MAX_CALL_RETRIES = 3
DEFAULT_MIN_OUTPUT_TOKENS = 16_000
# D1255: the lens system prompt's framing. "routine" opens with the
# /atlas-review-pr command's reviewer role and an explore-the-checkout
# walk; "gated" is the earlier gate-first prompt, kept for A/B runs and
# as the rollback (`ATLAS_LENS_FRAMING=gated`).
ROUTINE_FRAMING = "routine"
GATED_FRAMING = "gated"
# The routine framing with the sweep's hits reported as findings of their
# own (a sibling per finding, not a note under the first), so each site is
# a finding a reader and the parity grader can act on separately.
SIBLING_FRAMING = "routine-sibling-findings"
LENS_FRAMINGS = (ROUTINE_FRAMING, GATED_FRAMING, SIBLING_FRAMING)
DEFAULT_LENS_FRAMING = ROUTINE_FRAMING


class LimitsUnsetError(ValueError):
    """A limit was cleared to unset, so the run is refused."""


# None on these three means "derive from the endpoint terms at the call".
# None on the five review limits means unset, which `resolve` refuses.
# None on the three D68 knobs means "the default applies", which the
# review-wide derivation substitutes.
_DERIVED = frozenset({"max_input_tokens", "max_output_tokens", "reasoning_max_tokens"})
_DEFAULTED = frozenset({"per_lens_calls", "per_lens_usd", "review_ceiling_usd"})

# The reasoning effort sent when no token hint was configured (parity
# slice 2, #970): the Claude Code routine the service is brought level
# with runs Sonnet 5.5 at medium thinking, and OpenRouter's reasoning
# parameter takes either `effort` or `max_tokens`, never both
# (https://openrouter.ai/docs/guides/best-practices/reasoning-tokens,
# fetched 2026-12-03). Only the three levels the routine's session moves
# between are offered; the document also lists `max`, `xhigh`, `minimal`
# and `none` for the models that take them, which this setting does not
# expose.
ReasoningEffort = Literal["low", "medium", "high"]
REASONING_EFFORTS: tuple[ReasoningEffort, ...] = ("low", "medium", "high")
DEFAULT_REASONING_EFFORT: ReasoningEffort = "medium"


@dataclass(frozen=True)
class ReasoningSetting:
    """What a request asks the model to think with. OpenRouter's
    `reasoning` parameter accepts either `effort` or `max_tokens`, not
    both (https://openrouter.ai/docs/guides/best-practices/reasoning-tokens,
    fetched 2026-12-03), so exactly one of the two is sent: the configured
    effort, or, when the operator overrode the token hint
    (`reasoning_max_tokens`), that hint -- and in the hint's case the
    tightened value the bounds carry, since a smaller output cap must
    still leave the reply room."""

    effort: ReasoningEffort = DEFAULT_REASONING_EFFORT
    max_tokens: int | None = None


@dataclass(frozen=True)
class Limits:
    reservation_usd: Decimal
    max_calls: int
    max_turns: int
    lens_wall_s: float
    review_wall_s: float
    retries: int
    pool_size: int
    no_progress_turns: int
    duplicate_calls: int
    diff_prefix_share: float
    quote_repairs: int
    quote_tolerance: int
    page_mask_share: float = DEFAULT_PAGE_MASK_SHARE
    page_mask_tokens: int = DEFAULT_PAGE_MASK_TOKENS
    call_retries: int = DEFAULT_CALL_RETRIES
    min_output_tokens: int = DEFAULT_MIN_OUTPUT_TOKENS
    create_retries: int = DEFAULT_CREATE_RETRIES
    create_concurrency: int = DEFAULT_CREATE_CONCURRENCY
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    reasoning_max_tokens: int | None = None
    reasoning_effort: ReasoningEffort = DEFAULT_REASONING_EFFORT
    # The D68 knobs as configured: None keeps that knob's default, which
    # `review_wide.derive_review_wide` substitutes.
    per_lens_calls: int | None = None
    per_lens_usd: Decimal | None = None
    review_ceiling_usd: Decimal | None = None
    # D1252's second-look turn: how many a lens attempt earns (0 or 1).
    second_looks: int = 0
    # D1255: which lens system prompt the review sends -- the routine's
    # framing (the default) or the earlier gate-first one.
    lens_framing: str = DEFAULT_LENS_FRAMING
    # D1328: whether lenses may offer a one-click fix per finding.
    suggest_fixes: bool = False


@dataclass(frozen=True)
class AgenticLimits:
    """`reservation_usd`: the most a review may commit across every model
    call. `max_calls`: model calls per review. `max_turns`: model turns per
    lens attempt. A turn that brings a new page of a file's diff past
    the file's first is counted in neither (D1091). `lens_wall_s` and
    `review_wall_s`: wall clocks, per lens attempt and for the whole
    review (the runner's deadline). The five
    defaults are Brandon's headroom (2026-11-11); pass a value to override
    one, or None to clear it, which `resolve` refuses. `retries` is 0 or
    1. `pool_size` is how many lenses run at once (1 to 16; the default
    is one). `call_retries` is how many times a failed model call is sent
    again within one turn (0 to 3; the default is one).
    `min_output_tokens` is the smallest output cap a call may be fitted
    to when the reservation cannot cover its full cap (2 or more).
    `no_progress_turns`
    and `duplicate_calls` are the no-progress
    detector's thresholds (D58, D66): consecutive turns without new
    content -- a successful call the attempt has not made before, or a new
    verified finding -- and identical calls, before one finalize nudge is
    injected. `diff_prefix_share` is the share of the model's resolved
    per-call input cap the shared diff prefix may take (D65); 0 turns the
    shared prefix off and every review pages. `page_mask_share` is the
    share of the same input cap at which read diff pages are replaced by
    a controller note on the paged path (D1085); 0 turns masking off.
    `page_mask_tokens` caps that input cap for masking at this many
    tokens (`DEFAULT_PAGE_MASK_TOKENS`); 0 leaves it as the model names it.
    `create_retries` is how
    many times a 429'd Sprite create
    waits and retries before giving up (#690; the waits double from 2s,
    capped at 60s, and a Retry-After the server names is honored up to its
    own cap). `create_concurrency` is how many Sprite creates one review
    may have in flight at once. `quote_repairs` bounds the quote-repair
    turns (D64): how many repair turns a quote failure earns per attempt,
    0 to 3, default 1; `quote_tolerance` is the window, in lines either
    side of the citation's first line, that the quote checker searches
    (D64), 0 to 8, default 3. D68: a multi-lens review derives its three
    review-wide limits from the planned lens count
    (`review_wide.derive_review_wide`), and the knobs are `per_lens_calls`
    and `per_lens_usd` -- the per-lens call and dollar budgets -- under
    `review_ceiling_usd`, the absolute per-review dollar ceiling. None on
    any of the three keeps that default. An explicit `max_calls`,
    `reservation_usd` or `review_wall_s` still wins for that one limit,
    which is what `explicit` records: the review-wide limit names the
    operator set through a flag or an `ATLAS_*` variable, which the
    derivation leaves alone. The per-call token fields are None until
    `resolve_per_call` fills them from the model, and an int tightens.
    `reasoning_effort` is the effort sent on the request when no token
    hint was configured (parity slice 2, #970); an explicit
    `reasoning_max_tokens` sends the hint instead, the two being
    alternatives on OpenRouter's `reasoning` parameter."""

    reservation_usd: Decimal | None = DEFAULT_RESERVATION_USD
    max_calls: int | None = DEFAULT_MAX_CALLS
    max_turns: int | None = DEFAULT_MAX_TURNS
    lens_wall_s: float | None = DEFAULT_LENS_WALL_S
    review_wall_s: float | None = DEFAULT_REVIEW_WALL_S
    retries: int = RETRIES
    pool_size: int = POOL_SIZE
    no_progress_turns: int | None = DEFAULT_NO_PROGRESS_TURNS
    duplicate_calls: int | None = DEFAULT_DUPLICATE_CALLS
    diff_prefix_share: float = DEFAULT_DIFF_PREFIX_SHARE
    page_mask_share: float = DEFAULT_PAGE_MASK_SHARE
    page_mask_tokens: int = DEFAULT_PAGE_MASK_TOKENS
    create_retries: int = DEFAULT_CREATE_RETRIES
    create_concurrency: int = DEFAULT_CREATE_CONCURRENCY
    quote_repairs: int = DEFAULT_QUOTE_REPAIRS
    quote_tolerance: int = DEFAULT_QUOTE_TOLERANCE
    second_looks: int = 0
    per_lens_calls: int | None = None
    per_lens_usd: Decimal | None = None
    review_ceiling_usd: Decimal | None = None
    call_retries: int = DEFAULT_CALL_RETRIES
    min_output_tokens: int = DEFAULT_MIN_OUTPUT_TOKENS
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    reasoning_max_tokens: int | None = None
    reasoning_effort: ReasoningEffort = DEFAULT_REASONING_EFFORT
    lens_framing: str = DEFAULT_LENS_FRAMING
    suggest_fixes: bool = False
    # The review-wide limit names the operator set through a flag or an
    # `ATLAS_*` variable (D68), which the review-wide derivation leaves
    # alone. Empty when the limits were built directly, so every
    # derivation applies.
    explicit: frozenset[str] = frozenset()
    # The lenses whose findings are optional for this review: reported in
    # full, but never setting the verdict. The linked-issue check is the
    # one today, unless the repo's `review_issue_requirements:` says
    # `required`. Empty when the limits were built directly.
    advisory_lenses: frozenset[str] = frozenset()

    def resolve(self, *, cross_limits: bool = True) -> Limits:
        """Resolve and validate. `cross_limits=False` skips the two
        per-lens-against-review-wide relations, for a caller that
        re-checks them against the limits the review actually runs on:
        the multi-lens derivation raises the review-wide totals above the
        configured ones (D68) and re-checks there."""
        unset = [
            f.name
            for f in fields(self)
            if f.name not in _DERIVED
            and f.name not in _DEFAULTED
            and getattr(self, f.name) is None
        ]  # fmt: skip
        if unset:
            raise LimitsUnsetError("agentic limits are not set: " + ", ".join(unset))
        names = {f.name for f in fields(Limits)}
        resolved = Limits(
            **{f.name: getattr(self, f.name) for f in fields(self) if f.name in names}
        )
        _check_limits(resolved, cross_limits=cross_limits)
        return resolved


def _check_in_range(limits: Limits, name: str, low: int, high: int) -> None:
    value = getattr(limits, name)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not low <= value <= high
    ):
        raise ValueError(f"{name} must be an integer from {low} to {high}")


def _check_positive_int(limits: Limits, name: str) -> None:
    value = getattr(limits, name)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _check_positive_usd(limits: Limits, name: str) -> None:
    value = getattr(limits, name)
    if not (isinstance(value, Decimal) and value.is_finite() and value > 0):
        raise ValueError(f"{name} must be a positive Decimal")


def _check_diff_prefix_share(limits: Limits) -> None:
    """The shared diff prefix's share of the model's input room (D65): a
    number from 0 to 1, where 0 turns the shared prefix off and every
    review pages. Split from `_check_limits` so each stays under the
    complexity gate."""
    share = limits.diff_prefix_share
    if (
        isinstance(share, bool)
        or not isinstance(share, int | float)
        or not math.isfinite(share)
        or not 0 <= share <= 1
    ):
        raise ValueError(
            "diff_prefix_share must be a number from 0 to 1 "
            "(0 turns the shared diff prefix off)"
        )


def _check_page_mask_share(limits: Limits) -> None:
    """The page mask's trigger share of the model's input room (D1085): a
    number from 0 to 1, where 0 turns masking off."""
    share = limits.page_mask_share
    if (
        isinstance(share, bool)
        or not isinstance(share, int | float)
        or not math.isfinite(share)
        or not 0 <= share <= 1
    ):
        raise ValueError(
            "page_mask_share must be a number from 0 to 1 "
            "(0 turns the masking of read diff pages off)"
        )


def _check_page_mask_tokens(limits: Limits) -> None:
    """The cap on the page mask's room (D1302): a count of tokens from 0
    to 10,000,000, where 0 leaves the model's own cap. Split from
    `_check_limits` so each stays under the complexity gate."""
    value = limits.page_mask_tokens
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not 0 <= value <= 10_000_000
    ):
        raise ValueError(
            "page_mask_tokens must be an integer from 0 to 10000000 "
            "(0 leaves the model's own input cap)"
        )


def _check_min_output_tokens(limits: Limits) -> None:
    """The smallest output cap a reservation-short call may be fitted to
    (D50): at least 2, so a fitted call can still carry a reply. Split
    from `_check_limits` so each stays under the complexity gate."""
    value = limits.min_output_tokens
    if isinstance(value, bool) or not isinstance(value, int) or value < 2:
        raise ValueError("min_output_tokens must be an integer of at least 2")


def _check_limits(limits: Limits, *, cross_limits: bool = True) -> None:
    _check_positive_usd(limits, "reservation_usd")
    for name in ("max_calls", "max_turns", "no_progress_turns", "duplicate_calls"):
        _check_positive_int(limits, name)
    for name in ("lens_wall_s", "review_wall_s"):
        value = getattr(limits, name)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ValueError(f"{name} must be a positive finite number of seconds")
    if cross_limits:
        _check_cross_limits(limits)
    if isinstance(limits.retries, bool) or limits.retries not in range(2):
        raise ValueError("retries must be 0 or 1")
    _check_in_range(limits, "pool_size", 1, 16)
    _check_diff_prefix_share(limits)
    _check_page_mask_share(limits)
    _check_page_mask_tokens(limits)
    for name, low, high in (
        ("create_retries", 0, 24),
        ("create_concurrency", 1, 64),
        ("call_retries", 0, MAX_CALL_RETRIES),
    ):
        _check_in_range(limits, name, low, high)
    _check_min_output_tokens(limits)
    for name in _DERIVED:
        if getattr(limits, name) is not None:
            _check_positive_int(limits, name)
    if (
        limits.max_output_tokens is not None
        and limits.reasoning_max_tokens is not None
        and limits.reasoning_max_tokens >= limits.max_output_tokens
    ):
        raise ValueError("reasoning_max_tokens must be less than max_output_tokens")
    if limits.reasoning_effort not in REASONING_EFFORTS:
        raise ValueError("reasoning_effort must be one of low, medium, high")
    _check_quote_limits(limits)
    _check_review_wide(limits)


def _check_review_wide(limits: Limits) -> None:
    """The D68 knobs, validated when set: a positive per-lens call budget
    and positive per-lens and ceiling dollar amounts. Split from
    `_check_limits` so each stays under the complexity gate. None keeps
    the knob's default, which the review-wide derivation substitutes."""
    if limits.lens_framing not in LENS_FRAMINGS:
        raise ValueError(
            f"lens_framing must be one of {', '.join(LENS_FRAMINGS)}, "
            f"not {limits.lens_framing!r}"
        )
    if limits.per_lens_calls is not None:
        _check_positive_int(limits, "per_lens_calls")
    for name in ("per_lens_usd", "review_ceiling_usd"):
        if getattr(limits, name) is not None:
            _check_positive_usd(limits, name)


def _check_cross_limits(limits: Limits) -> None:
    """A per-lens limit no greater than its per-review limit (D40's rule).
    Split from `_check_limits` so the multi-lens derivation can re-check
    the relations against the totals the review actually runs on (D68):
    the derivation raises the review-wide values above the configured
    ones, so the configured comparison would refuse configurations the
    derived review accepts."""
    if limits.max_turns > limits.max_calls:
        raise ValueError("max_turns must be no greater than max_calls")
    if limits.lens_wall_s > limits.review_wall_s:
        raise ValueError("lens_wall_s must be no greater than review_wall_s")


def _check_quote_limits(limits: Limits) -> None:
    """The quote-repair turn and window are bounded (D64): 0 disables
    each; a value past the bound is the runaway the guard exists to
    prevent. A non-int -- a float passes `in range(...)` -- is refused
    here, before it can break the window search mid-review."""
    for name, hi in (("quote_repairs", 3), ("quote_tolerance", 8), ("second_looks", 1)):
        _check_in_range(limits, name, 0, hi)


@dataclass(frozen=True)
class Derivation:
    """D68's derivation record: what a multi-lens review's review-wide
    limits were derived from, so a limit stop can name the derived values,
    the absolute ceiling, the observed value and the knob. The formulas
    are the published ones: `max_calls` is `per_lens_calls x planned
    lenses + picker calls`, `reservation_usd` is `per_lens_usd x planned
    lenses + the picker's committed dollars` clamped to `ceiling`, and
    `review_wall_s` is the standing review wall raised to `lens_wall_s x
    waves`, where a wave is one pool-full of planned lenses. A limit whose
    operator set it explicitly (`calls_derived` or `reservation_derived`
    False) keeps the configured value instead of its formula, and the
    ceiling clamps the reservation either way, which `clamped` records
    from the value the clamp bit on -- the derived formula's value, or
    the configured reservation."""

    planned_lenses: int
    waves: int
    per_lens_calls: int
    per_lens_usd: Decimal
    picker_calls: int
    picker_usd: Decimal
    ceiling: Decimal
    max_calls: int
    reservation_usd: Decimal
    review_wall_s: float
    calls_derived: bool
    reservation_derived: bool
    clamped: bool
    ceiling_note: str = ""
    wall_note: str = ""
    """D1165: controller text naming a repo wall
    (`review_wall_seconds:`) that was moved to fit the operator's
    bounds."""
    diff_bytes: int = 0
    size_factor: Decimal = Decimal(1)
    """D1163: the diff's size past the base size the per-lens budgets
    were set for, as the multiplier on the derived call budget, the
    derived reservation, the default ceiling and the derived wall. 1 for
    a diff at or under the base size."""
    ceiling_scaled: bool = False
    """True when `ceiling` is the default ceiling raised by `size_factor`
    or `tier_usd_factor` (capped at the operator's max per review)."""
    tier: str = ""
    tier_usd_factor: Decimal = Decimal(1)
    """D1177: the model tier the review runs on, and how many times its
    model costs what the standard model costs, as the multiplier on the
    derived reservation and the default ceiling. 1 when the review runs
    on the standard model or the tier's model costs no more."""

    def _tier_term(self) -> str:
        """The tier's price multiplier as a term of the derived
        reservation, empty when the tier did not scale it."""
        if self.tier_usd_factor <= 1:
            return ""
        return f" x {self.tier_usd_factor} for the {self.tier} model tier's price"

    def _size_term(self) -> str:
        """The size multiplier as a term of a derived formula, empty for
        a diff the derivation did not scale."""
        if self.size_factor <= 1:
            return ""
        return (
            f" x {self.size_factor} for a "
            f"{self.diff_bytes / (1024 * 1024):.2f} MiB diff"
        )

    def calls_configured(self) -> str:
        """The configured value a `max_calls` stop names: the number, and
        where it came from when it was derived."""
        if not self.calls_derived:
            return str(self.max_calls)
        picker = (
            f" + {self.picker_calls} picker call"
            + ("s" if self.picker_calls != 1 else "")
            if self.picker_calls
            else ""
        )
        lens = "lens" if self.planned_lenses == 1 else "lenses"
        return (
            f"{self.max_calls} ({self.per_lens_calls} per lens x "
            f"{self.planned_lenses} planned {lens}{self._size_term()}{picker}; the "
            f"${self.ceiling:.2f} per-review dollar ceiling bounds the spend)"
        )

    def calls_setting(self) -> str:
        """The knob a `max_calls` stop names: the per-lens budget when the
        total was derived, the review-wide override when it was not."""
        if not self.calls_derived:
            return SETTINGS["max_calls"]
        return (
            "--per-lens-calls or ATLAS_PER_LENS_CALLS (D68 derives the review "
            "total from the planned lens count; --max-calls sets it outright)"
        )

    def reservation_configured(self) -> str:
        """The configured value a `reservation_usd` stop names: the effective
        reservation, with its derivation and the absolute ceiling."""
        derived = (
            self.per_lens_usd
            * self.planned_lenses
            * self.size_factor
            * self.tier_usd_factor
            + self.picker_usd
        )
        lens = "lens" if self.planned_lenses == 1 else "lenses"
        if self.reservation_derived:
            formula = (
                f"derived ${derived:.2f} = ${self.per_lens_usd:.2f} per lens x "
                f"{self.planned_lenses} planned {lens}{self._size_term()}"
                f"{self._tier_term()}"
                + (
                    f" + ${self.picker_usd:.2f} the picker committed"
                    if self.picker_usd
                    else ""
                )
            )
        else:
            formula = "the configured reservation"
        if self.clamped:
            tail = f", clamped to the ${self.ceiling:.2f} per-review ceiling"
        elif self.reservation_usd < self.ceiling:
            tail = f"; the ${self.ceiling:.2f} per-review ceiling is above it"
        else:
            tail = f", which is the ${self.ceiling:.2f} per-review ceiling"
        if self.ceiling_scaled:
            by = " and ".join(
                what
                for scaled, what in (
                    (self.size_factor > 1, "the diff's size"),
                    (self.tier_usd_factor > 1, "the model tier's price"),
                )
                if scaled
            )
            tail += (
                f" (the default ceiling scaled by {by}, up to the "
                "operator's max per review, ATLAS_REPO_CEILING_MAX_USD)"
            )
        return f"${self.reservation_usd:.2f} ({formula}{tail})"

    def reservation_setting(self) -> str:
        """The knob a `reservation_usd` stop names: the per-lens budget when
        the total was derived, the review-wide override when it was not;
        the ceiling is named either way."""
        ceiling = (
            "--review-ceiling-usd or ATLAS_REVIEW_CEILING_USD, or the reviewed "
            "repo's REVIEW.md, or the installation's settings-page default"
        )
        if not self.reservation_derived:
            return f"{SETTINGS['reservation_usd']}; the ceiling: {ceiling}"
        return (
            "--per-lens-usd or ATLAS_PER_LENS_USD (D68 derives the review total "
            f"from the planned lens count); the ceiling: {ceiling}"
        )


# The reasoning hint an open-weight model gets by default (D58). The
# 2026-11-13 trials measured the open-weight candidates spending up to 96%
# of each turn's completion tokens on reasoning at the half-output hint,
# at 31-46 s a turn, until the lens clock ran out; 8,192 keeps a turn's
# thinking bounded so the reply and the next tool call still fit.
REASONING_HINT_CAP = 8_192

# The ceiling on the default per-call output cap (issue #959, owner
# decision). Observed completions are 0.5k-2.3k tokens, but the fence
# prices a call at its output cap, so a 128,000-token default priced one
# call near $2.2 and stopped lenses after two turns on a $5 reservation.
# Only the default is clamped: an explicit `--max-output-tokens` or
# `ATLAS_MAX_OUTPUT_TOKENS` is not.
DEFAULT_OUTPUT_CEILING = 16_000


def default_reasoning_tokens(output: int, model_id: str = "") -> int:
    """Half of `output`, so the reply has the other half -- capped at
    `REASONING_HINT_CAP` for every model outside `anthropic/`, the
    open-weight and other-provider ids the trials measured looping on
    reasoning. An override (`reasoning_max_tokens`) always wins.

    OpenRouter counts reasoning tokens against `max_tokens`. A hint one
    under the cap leaves one token for the tool call or the final reply,
    and that turn stops with `finish_reason=length`.
    """
    half = output // 2
    if model_id.startswith("anthropic/"):
        return half
    return min(half, REASONING_HINT_CAP)


@dataclass(frozen=True)
class ResolvedCall:
    """The per-call bounds for one request, after the endpoint terms are known."""

    max_input_tokens: int
    max_output_tokens: int
    reasoning_max_tokens: int


def default_output_tokens(context_length: int, max_completion_tokens: int) -> int:
    """Output tokens to reserve when no cap was configured.

    A review turn needs the diff, the lens, and tool results in the
    input. When the endpoint's completion limit is larger than a quarter
    of its context, the default is that quarter (at least 2, and never
    above the completion limit). Otherwise the default is the completion
    limit itself. Either result is then held to `DEFAULT_OUTPUT_CEILING`
    (16,000), so a 262,144-token context and a 1,000,000-token context
    with a 128,000 completion limit both default to 16,000, while a
    4,000-token quarter stays 4,000. `ATLAS_MAX_OUTPUT_TOKENS` is not
    held to the ceiling: it can set a larger cap, up to the completion
    limit, as long as one input token remains.
    """
    quarter = context_length // 4
    cap = max(quarter, 2) if max_completion_tokens > quarter else max_completion_tokens
    cap = min(cap, max_completion_tokens)
    return min(cap, DEFAULT_OUTPUT_CEILING)


def resolve_per_call(limits: Limits, terms: ModelTerms) -> ResolvedCall:
    """The per-call bounds for this model.

    Hard caps exist to stop a runaway call, not to make a review shallow.
    With no override, the output cap is `default_output_tokens`: the
    completion limit, unless that limit would leave less than three
    quarters of the context for input, and never above 16,000. The input cap is the context that
    cap leaves. The reasoning value defaults to half that output cap
    (`default_reasoning_tokens`), capped at `REASONING_HINT_CAP` for a
    model outside `anthropic/`, so the reply has the other half.
    OpenRouter counts reasoning tokens against `max_tokens`, and the
    reservation does not depend on the hint. An override may be larger
    than the quarter and may not exceed the model's context. The output
    override may not exceed the model's completion limit. An unknown
    context never reaches here: the endpoint rows have already refused it.
    """
    output = (
        default_output_tokens(terms.context_length, terms.max_completion_tokens)
        if limits.max_output_tokens is None
        else limits.max_output_tokens
    )
    if output > terms.max_completion_tokens:
        raise LimitRefused(
            hit(
                "max_output_tokens",
                output,
                terms.max_completion_tokens,
                bound_by=terms.completion_limit_tags,
            )
        )
    if output < 2:
        raise LimitRefused(hit("max_output_tokens", output, "at least 2"))
    reasoning = (
        default_reasoning_tokens(output, terms.model_id)
        if limits.reasoning_max_tokens is None
        else limits.reasoning_max_tokens
    )
    if reasoning < 1 or reasoning >= output:
        raise LimitRefused(hit("reasoning_max_tokens", reasoning, f"1..{output - 1}"))
    context_room = terms.context_length - output
    if context_room < 1:
        raise LimitRefused(
            hit(
                "context_length",
                terms.context_length,
                f"output reserve {output}",
                bound_by=terms.context_limit_tags,
            )
        )
    room = context_room
    if terms.max_prompt_tokens is not None:
        room = min(room, terms.max_prompt_tokens)
    prompt_binds = (
        terms.max_prompt_tokens is not None and terms.max_prompt_tokens < context_room
    )
    if limits.max_input_tokens is None:
        input_cap = room
    elif limits.max_input_tokens > room:
        raise LimitRefused(
            hit(
                "max_prompt_tokens" if prompt_binds else "max_input_tokens",
                limits.max_input_tokens,
                room,
                bound_by=terms.prompt_limit_tags if prompt_binds else "",
            )
        )
    else:
        input_cap = limits.max_input_tokens
    return ResolvedCall(input_cap, output, reasoning)
