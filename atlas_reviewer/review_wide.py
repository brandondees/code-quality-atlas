# SPDX-License-Identifier: MIT
"""D68: a multi-lens agentic review's review-wide limits, derived from the
planned lens count under one absolute per-review dollar ceiling.

The flat review-wide defaults -- 50 calls and a $5 reservation shared by
every lens, the picker and the continuations (D44) -- stopped a 12-lens
review near 50 calls with lenses unrun: a missing-lens failure. The
review-wide values are now derived from the per-lens values and the
planned lens count, so scaling the review scales its limits:

- `max_calls = per_lens_calls x planned lenses + the picker's calls`.
- `reservation_usd = per_lens_usd x planned lenses + the picker's
  committed dollars`, clamped to the absolute per-review ceiling.
- `review_wall_s` is the configured review wall raised to
  `lens_wall_s x waves`, where a wave is one pool-full of planned
  lenses. Never lowered: the derivation scales a review up, and a
  review that stops because its limits were not scaled is the
  missing-lens failure this exists to prevent.

The ceiling is the runaway guard, not a budget -- with one qualification
the clamp forces (round-1 review of #717, M-1): the reservation bounds
the review's worst-case *projections*, and a pool of concurrent first
turns projects several worst cases at once, so a clamped reservation can
be smaller than one wave's worst-case reservations. It does not stop a
lens for that: `Spend.reserve` waits, bounded by the review wall, for an
in-flight call to settle -- the wait's real-time backstop arms only when
the review clock itself stops moving across wakeups (round-2 review of
#717, M-1R), so on a healthy clock the wall is the bound, however long a
turn takes -- and only stops when the settled spend plus the
call's own worst case cannot fit even with nothing in flight. Total
spend never passes the ceiling. What the limits never do is size a
review cheaper than thoroughness needs. The default ceiling is $10
(`DEFAULT_REVIEW_CEILING_USD`); `ATLAS_REVIEW_CEILING_USD` or
`--review-ceiling-usd` sets it for the deployment, and the reviewed
repo's own `REVIEW.md` overrides both with a `review_ceiling_usd:` line,
read from the merge-base tree by `repo_config.review_md_ceiling` (D81's
S1 moved the `REVIEW.md` reads there, beside the lens-preference lines'
D69 read). A line that is present but not a positive dollar amount fails
open to the default, with a note the draft carries so it can be told
apart from no line at all.

The resolution is one pure function (`resolve_ceiling`) that takes the
configured value and the repo override and returns the ceiling: a later
per-run policy adjusts the ceiling by computing the value it passes
there, with no redesign -- that is the seam, and no policy engine is
built here. The per-tenant spend bounds (config slice S9, D81's 3:39 PM
CT update) use the seam: a repo may raise its ceiling, but
`clamp_repo_ceiling` caps the raise at the operator's max per review
(`ATLAS_REPO_CEILING_MAX_USD`, default $25) and names the clamp, and the
clamped value is what the derivation receives.

D1163 adds the diff's size. The formulas above were set for a diff of
about a megabyte; past `SIZE_BASE_BYTES` (1 MiB) the derived call
budget, the derived reservation and the derived wall are multiplied by
`size_factor` -- the diff's bytes over the base size. The wall that is
multiplied is the whole count-derived one, standing default included: a
review whose lenses all start together has one wave, and scaling only
`lens_wall_s x waves` would leave its wall at the default.
The default ceiling is multiplied by it too, up to the operator's max
per review; a ceiling the operator configured or the repo set is not
scaled. The wall's size-scaled value is capped at the operator's
longest wall (`ATLAS_REVIEW_WALL_MAX_S`, default three hours), and that
cap bounds the raise only: the wall is never below what the lens count
derives. A diff at or under the base size derives what it always did.

D1177 adds the model tier. The per-lens dollar budget and the default
ceiling were set for the standard model, so a review that runs on a
tier whose model costs more has the derived reservation and the default
ceiling multiplied by `TierScale.usd`, the tier model's price over the
standard model's. The derived wall is multiplied by `TierScale.wall`,
an operator factor. The same caps hold as for size, the call budget is
not scaled, and a ceiling or a wall someone set is not scaled.

An operator-set `--max-calls`, `--reservation-usd` or
`--review-wall-seconds` still wins for that one limit
(`AgenticLimits.explicit` records which), and the ceiling clamps the
reservation even then. The per-lens values stay the knobs. Every stop
the derived limits produce names the derived values, the ceiling, the
observed value and the knob (`lens_limits.Derivation`).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import ROUND_CEILING, Decimal, InvalidOperation

from atlas_reviewer.budget import positive_dollars
from atlas_reviewer.lens_limits import (
    DEFAULT_MAX_CALLS,
    DEFAULT_RESERVATION_USD,
    AgenticLimits,
    Derivation,
    Limits,
    _check_cross_limits,
)
from atlas_reviewer.model_tier import TIERS, TierScale
from atlas_reviewer.review_mode import MODES

# The per-lens defaults are the 2026-11-11 review-wide defaults re-scoped
# per lens, so an unconfigured one-lens review keeps the numbers it always
# had.
DEFAULT_PER_LENS_CALLS = DEFAULT_MAX_CALLS
DEFAULT_PER_LENS_USD = DEFAULT_RESERVATION_USD
DEFAULT_REVIEW_CEILING_USD = Decimal("10.00")


def resolve_ceiling(
    configured: Decimal | None, repo_override: Decimal | None
) -> Decimal:
    """The review's absolute dollar ceiling (D68): the reviewed repo's
    `REVIEW.md` value wins over the operator's `ATLAS_REVIEW_CEILING_USD`
    or `--review-ceiling-usd`, which wins over the $10 default. A later
    per-run policy adjusts the ceiling by computing the value it passes
    here -- the documented seam, no policy engine. The per-tenant bounds
    (config slice S9) use that seam: `clamp_repo_ceiling` computes the
    value this function receives when a repo raised its ceiling."""
    if repo_override is not None:
        return repo_override
    if configured is not None:
        return configured
    return DEFAULT_REVIEW_CEILING_USD


# The operator max per review (config slice S9, D81's 3:39 PM CT update):
# the value a repo's own `review_ceiling_usd:` raise is clamped to. The
# decided default is $25.
ENV_REPO_CEILING_MAX_USD = "ATLAS_REPO_CEILING_MAX_USD"
DEFAULT_REPO_CEILING_MAX_USD = Decimal("25.00")


def operator_repo_ceiling_max(env: Mapping[str, str]) -> Decimal:
    """The operator's max per review, `ATLAS_REPO_CEILING_MAX_USD` (S9):
    the decided $25 default when unset, and a `ValueError` naming the
    variable when a set value is not a positive dollar amount -- an
    unusable operator setting stops the deployment rather than silently
    unbounding what a repo may raise its ceiling to."""
    return positive_dollars(env, ENV_REPO_CEILING_MAX_USD, DEFAULT_REPO_CEILING_MAX_USD)


# Who set a ceiling or a wall that replaces the operator's (D1169): the
# words a clamp note opens with. The reviewed repo's line wins over the
# installation's default.
REPO_SOURCE = "the reviewed repo's merge-base REVIEW.md"
INSTALLATION_SOURCE = "the installation's settings-page default"

# The installation's review-limit defaults (D1169), as the service hands
# them to the review it starts. The service reads them from the
# installation store; they are not operator settings, so the service
# does not pass through a value it finds in its own environment.
ENV_INSTALLATION_CEILING_USD = "ATLAS_INSTALLATION_REVIEW_CEILING_USD"
ENV_INSTALLATION_WALL_S = "ATLAS_INSTALLATION_REVIEW_WALL_S"
# The installation's model-tier floor (D1173), handed over the same way.
ENV_INSTALLATION_TIER_FLOOR = "ATLAS_INSTALLATION_MODEL_TIER_FLOOR"
# The installation's review-mode cap (D1304), handed over the same way.
ENV_INSTALLATION_MODE_CAP = "ATLAS_INSTALLATION_REVIEW_MODE_CAP"


@dataclass(frozen=True)
class InstallationLimits:
    """The review-limit defaults an installation's admin set on the
    settings page (D1169): the per-review dollar ceiling and the review
    wall, each None when not set. They apply to every repo the
    installation covers whose own `REVIEW.md` does not set that value."""

    ceiling: Decimal | None = None
    wall_s: float | None = None
    # D1173: the lowest model tier the installation's reviews may run
    # on, one of `model_tier.TIERS`. Unlike the two defaults above it
    # binds: a repo's own tier line cannot go below it.
    tier_floor: str | None = None
    # D1304: the deepest review mode the installation's reviews may run
    # in, one of `review_mode.MODES`. It binds like the operator's cap:
    # a repo's own mode line cannot go above it.
    mode_cap: str | None = None


def installation_limits(env: Mapping[str, str]) -> InstallationLimits:
    """The installation's defaults from the review's environment
    (D1169). An unset or empty variable is "none set"; a set value that
    is not a positive figure raises `ValueError` naming the variable."""
    ceiling: Decimal | None = None
    raw = env.get(ENV_INSTALLATION_CEILING_USD, "")
    if raw:
        try:
            ceiling = Decimal(raw)
        except InvalidOperation:
            ceiling = Decimal("NaN")
        if not ceiling.is_finite() or ceiling <= 0:
            raise ValueError(
                f"{ENV_INSTALLATION_CEILING_USD} must be a positive dollar "
                f"amount, not {raw!r}"
            )
    wall: float | None = None
    raw = env.get(ENV_INSTALLATION_WALL_S, "")
    if raw:
        try:
            wall = float(raw)
        except ValueError:
            wall = float("nan")
        if not math.isfinite(wall) or wall <= 0:
            raise ValueError(
                f"{ENV_INSTALLATION_WALL_S} must be a positive number of "
                f"seconds, not {raw!r}"
            )
    floor = env.get(ENV_INSTALLATION_TIER_FLOOR, "") or None
    if floor is not None and floor not in TIERS:
        raise ValueError(
            f"{ENV_INSTALLATION_TIER_FLOOR} must be one of "
            f"{', '.join(TIERS)}, not {floor!r}"
        )
    mode_cap = env.get(ENV_INSTALLATION_MODE_CAP, "") or None
    if mode_cap is not None and mode_cap not in MODES:
        raise ValueError(
            f"{ENV_INSTALLATION_MODE_CAP} must be one of "
            f"{', '.join(MODES)}, not {mode_cap!r}"
        )
    return InstallationLimits(ceiling, wall, floor, mode_cap)


def pick_ceiling(
    repo_ceiling: Decimal | None, installation: InstallationLimits | None
) -> tuple[Decimal | None, str]:
    """The ceiling that replaces the operator's, with who set it
    (D1169): the reviewed repo's own, else the installation's default,
    else None."""
    if repo_ceiling is not None or installation is None:
        return repo_ceiling, REPO_SOURCE
    return installation.ceiling, INSTALLATION_SOURCE


def pick_wall(
    repo_wall_s: float | None, installation: InstallationLimits | None
) -> tuple[float | None, str]:
    """The wall that replaces the operator's, with who set it (D1169):
    the reviewed repo's own, else the installation's default, else
    None."""
    if repo_wall_s is not None or installation is None:
        return repo_wall_s, REPO_SOURCE
    return installation.wall_s, INSTALLATION_SOURCE


_CLAMP_NOTE = (
    "{source} ceiling ${repo} was clamped "
    "to the operator's ${max} maximum per review "
    f"({ENV_REPO_CEILING_MAX_USD})"
)


def clamp_repo_ceiling(
    repo_ceiling: Decimal | None,
    operator_max: Decimal | None,
    source: str = REPO_SOURCE,
) -> tuple[Decimal | None, str]:
    """The clamp beside the ceiling resolution (config slice S9, D81's
    3:39 PM CT update): a repo may raise its own
    `review_ceiling_usd:` (D81 Q2 keeps D68's semantics), but the value
    the review actually runs under cannot pass the operator's max per
    review. Returns the effective repo ceiling and the note naming the
    clamp, empty when nothing was clamped.

    Only a ceiling a **repo or its installation** set runs through here
    (D1169 adds the installation's default; `source` names which): the
    operator's own configured ceiling and the default are the operator's
    own choices, and this knob bounds what a repo or an installation may
    raise *to*, not what the operator may configure. Both figures the
    note names are schema-validated numbers (the parsed ceiling, the
    operator's own setting) and `source` is one of this module's two
    constants, so the note is controller text that carries no
    author-controlled value."""
    if repo_ceiling is None or operator_max is None or repo_ceiling <= operator_max:
        return repo_ceiling, ""
    return operator_max, _CLAMP_NOTE.format(
        source=source, repo=f"{repo_ceiling:.2f}", max=f"{operator_max:.2f}"
    )


# The diff size the per-lens budgets and the default ceiling were set
# for (D1163). Up to this size nothing scales. Past it the derived call
# budget, the derived reservation, the default ceiling and the derived
# wall all grow by `diff bytes / SIZE_BASE_BYTES`. The figure is
# provisional and comes from one pull request: in Q26's third live run a
# lens that read a 2.08 MB diff in full took 21 to 38 calls, $0.99 to
# $1.90 and 666 to 937 seconds across its runs, so one lens's standing
# budget (50 calls, $5, a 1,200-second lens wall) covers about a megabyte
# with room to spare, and the review-wide wall and ceiling are what ran
# out.
SIZE_BASE_BYTES = 1024 * 1024

# The operator's longest size-scaled review wall (D1163): the bound on
# what a big diff may raise the derived wall to. It never lowers the wall
# the lens count alone derives.
ENV_REVIEW_WALL_MAX_S = "ATLAS_REVIEW_WALL_MAX_S"
DEFAULT_REVIEW_WALL_MAX_S = 10800.0

_WALL_RAISED_NOTE = (
    "{source} review wall of {repo} s is below one lens's wall and was raised to {to} s"
)
_WALL_CLAMP_NOTE = (
    "{source} review wall of {repo} s was "
    "clamped to {to} s, the longest this review may run "
    f"({ENV_REVIEW_WALL_MAX_S})"
)


def clamp_repo_wall(
    repo_wall_s: float,
    lens_wall_s: float,
    longest_s: float,
    source: str = REPO_SOURCE,
) -> tuple[float, str]:
    """The reviewed repo's wall, held inside what the operator allows
    (D1165). Below `lens_wall_s` it is raised to it: the review wall must
    cover one lens attempt (D40's cross-limit rule), and a repo that
    wants a shorter review still gets the shortest one that can run.
    Above `longest_s` it is clamped to it. Returns the wall and the note
    naming the move, empty when the value stood. The figures the note
    names are the parsed number and the operator's settings, and
    `source` (D1169: the repo, or its installation's default) is one of
    this module's two constants, so it is controller text."""
    if repo_wall_s < lens_wall_s:
        return lens_wall_s, _WALL_RAISED_NOTE.format(
            source=source, repo=f"{repo_wall_s:.0f}", to=f"{lens_wall_s:.0f}"
        )
    if repo_wall_s > longest_s:
        return longest_s, _WALL_CLAMP_NOTE.format(
            source=source, repo=f"{repo_wall_s:.0f}", to=f"{longest_s:.0f}"
        )
    return repo_wall_s, ""


def operator_review_wall_max(env: Mapping[str, str]) -> float:
    """The operator's longest size-scaled review wall,
    `ATLAS_REVIEW_WALL_MAX_S` (D1163): three hours when unset, and a
    `ValueError` naming the variable when a set value is not a positive
    number of seconds."""
    raw = env.get(ENV_REVIEW_WALL_MAX_S)
    if raw is None or raw == "":
        return DEFAULT_REVIEW_WALL_MAX_S
    try:
        value = float(raw)
    except ValueError:
        value = float("nan")
    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            f"{ENV_REVIEW_WALL_MAX_S} must be a positive number of seconds, not {raw!r}"
        )
    return value


def size_factor(diff_bytes: int) -> Decimal:
    """How far past `SIZE_BASE_BYTES` the diff is, as the multiplier the
    derivation scales by (D1163): 1 up to the base size, then the ratio,
    rounded up to a hundredth so the figure a stop names reproduces the
    limits it explains."""
    if (
        isinstance(diff_bytes, bool)
        or not isinstance(diff_bytes, int)
        or diff_bytes < 0
    ):
        raise ValueError("diff_bytes must be a non-negative integer")
    ratio = Decimal(diff_bytes) / Decimal(SIZE_BASE_BYTES)
    return max(Decimal(1), ratio.quantize(Decimal("0.01"), rounding=ROUND_CEILING))


def _scale_ceiling(
    configured: Decimal | None,
    repo_ceiling: Decimal | None,
    usd_factor: Decimal,
    ceiling_max: Decimal | None,
) -> tuple[Decimal, bool]:
    """The review's dollar ceiling and whether scaling raised it. Only the
    default ceiling scales: one the operator, the repo or the installation
    set is that party's own figure (D1163, D1177)."""
    ceiling = resolve_ceiling(configured, repo_ceiling)
    if repo_ceiling is not None or configured is not None or usd_factor <= 1:
        return ceiling, False
    cap = DEFAULT_REPO_CEILING_MAX_USD if ceiling_max is None else ceiling_max
    scaled = max(ceiling, min(ceiling * usd_factor, cap))
    return scaled, scaled > ceiling


def _review_wall(
    resolved: Limits,
    waves: int,
    *,
    derived: bool,
    size: float,
    tier: float,
    wall_max_s: float | None,
    repo_wall_s: float | None,
    repo_wall_source: str,
) -> tuple[float, str]:
    """The review wall in seconds, and the note naming a repo wall that was
    moved (`""` otherwise). A `derived` wall is the count-derived one raised
    by the `size` and `tier` factors up to the cap; else it is the explicit one.
    A `repo_wall_s` then replaces either (D1165)."""
    cap_s = DEFAULT_REVIEW_WALL_MAX_S if wall_max_s is None else wall_max_s
    unscaled = resolved.review_wall_s
    wall_s = unscaled
    if derived:
        unscaled = max(resolved.review_wall_s, resolved.lens_wall_s * waves)
        wall_s = max(unscaled, min(unscaled * size * tier, cap_s))
    if repo_wall_s is None:
        return wall_s, ""
    # The lens wall is in the bound: an explicit review wall and a cap both
    # below it would otherwise clamp a usable repo wall under one lens
    # attempt (review round 2).
    return clamp_repo_wall(
        repo_wall_s,
        resolved.lens_wall_s,
        max(unscaled, resolved.lens_wall_s, cap_s),
        repo_wall_source,
    )


def derive_review_wide(
    limits: AgenticLimits,
    planned_lenses: int,
    picker_calls: int = 0,
    picker_usd: Decimal = Decimal(0),
    repo_ceiling: Decimal | None = None,
    repo_ceiling_note: str = "",
    *,
    diff_bytes: int = 0,
    ceiling_max: Decimal | None = None,
    wall_max_s: float | None = None,
    repo_wall_s: float | None = None,
    repo_wall_source: str = REPO_SOURCE,
    tier_scale: TierScale | None = None,
) -> tuple[Limits, Derivation]:
    """The review-wide limits a multi-lens review runs on (D68), derived
    from `limits`' per-lens values and `planned_lenses`, with the picker's
    already-committed calls and dollars added and the reservation clamped
    to the ceiling (`repo_ceiling` wins, then the configured
    `review_ceiling_usd`, then the default). Returns the derived limits --
    every field but the three review-wide ones is the resolved value
    unchanged -- with the `Derivation` record the limit stops read.

    An operator-set `max_calls`, `reservation_usd` or `review_wall_s`
    (`limits.explicit`) wins for that one limit; the reservation is still
    clamped to the ceiling, which is absolute. A derived call budget below
    the per-lens turn cap is refused before any lens runs: the limits
    guard against runaway loops and costly failures, never against
    thoroughness. Every refusal this function can raise is planned-count
    independent -- the same refusal a one-planned-lens derivation raises
    -- so a caller can validate before its picker spends (round-1 review
    of #717, m-3).

    D1163: `diff_bytes` scales the derived values for a diff past
    `SIZE_BASE_BYTES` by `size_factor`. The derived call budget and the
    derived reservation are multiplied by it. The default ceiling is
    multiplied by it and capped at `ceiling_max`, the operator's max per
    review; a ceiling the operator or the repo set is that party's own
    figure and is not scaled. The derived wall is raised to the
    count-derived wall times the factor, capped at `wall_max_s`; the cap bounds only that
    raise, so the wall is never below what the lens count alone derives.
    An explicit review-wide value still wins for its limit, and size
    never lowers anything.

    D1165: `repo_wall_s` is the reviewed repo's own wall
    (`review_wall_seconds:`). It replaces the wall this function would
    otherwise return, the operator's explicit one included, the way the
    repo's ceiling replaces the configured ceiling, and it is not scaled
    by the diff's size. It is held between the lens wall, so one lens
    attempt always fits, and the higher of `wall_max_s` and the wall the
    review would have had without it; `Derivation.wall_note` names a
    value that was moved.

    D1169: `repo_ceiling` and `repo_wall_s` are also where an
    installation's settings-page default arrives when the repo set none
    (`pick_ceiling`, `pick_wall`); it is treated exactly as the repo's
    own value is, and `repo_wall_source` names who set the wall in the
    note.

    D1177: `tier_scale` raises the dollar limits and the wall for the
    model tier the review runs on. Its `usd` multiplies the derived
    reservation's per-lens part and the default ceiling, under the same
    `ceiling_max` cap size has. Its `wall` multiplies the derived wall,
    under the same `wall_max_s` cap. It does not scale the call budget,
    a ceiling the operator, the repo or the installation set, an
    explicit reservation or wall, or the repo's own wall."""
    scale = TierScale() if tier_scale is None else tier_scale
    resolved = limits.resolve(cross_limits=False)
    if (
        isinstance(planned_lenses, bool)
        or not isinstance(planned_lenses, int)
        or planned_lenses < 1
    ):
        raise ValueError("planned_lenses must be a positive integer")
    if picker_calls < 0 or picker_usd < 0:
        raise ValueError("the picker's committed spend cannot be negative")
    factor = size_factor(diff_bytes)
    usd_factor = factor * scale.usd
    ceiling, ceiling_scaled = _scale_ceiling(
        resolved.review_ceiling_usd, repo_ceiling, usd_factor, ceiling_max
    )
    waves = -(-planned_lenses // resolved.pool_size)
    per_lens_calls = resolved.per_lens_calls or DEFAULT_PER_LENS_CALLS
    per_lens_usd = resolved.per_lens_usd or DEFAULT_PER_LENS_USD
    calls_derived = "max_calls" not in limits.explicit
    if calls_derived:
        if per_lens_calls < resolved.max_turns:
            raise ValueError(
                f"per_lens_calls ({per_lens_calls}) must be at least "
                f"max_turns ({resolved.max_turns}), so one attempt always fits"
            )
        max_calls = math.ceil(per_lens_calls * planned_lenses * factor) + picker_calls
    else:
        max_calls = resolved.max_calls
    reservation_derived = "reservation_usd" not in limits.explicit
    derived_usd = per_lens_usd * planned_lenses * usd_factor + picker_usd
    raw_reservation = derived_usd if reservation_derived else resolved.reservation_usd
    clamped = raw_reservation > ceiling
    reservation = min(raw_reservation, ceiling)
    review_wall_s, wall_note = _review_wall(
        resolved,
        waves,
        derived="review_wall_s" not in limits.explicit,
        size=float(factor),
        tier=scale.wall,
        wall_max_s=wall_max_s,
        repo_wall_s=repo_wall_s,
        repo_wall_source=repo_wall_source,
    )
    derived = replace(
        resolved,
        max_calls=max_calls,
        reservation_usd=reservation,
        review_wall_s=review_wall_s,
    )
    # The per-lens-against-review-wide relations, checked against the
    # totals this review runs on: structurally satisfied by a derived
    # call budget (it is at least the per-lens budget) and a derived wall
    # (at least lens_wall_s x waves), and refused here when an explicit
    # review-wide value sits below its per-lens budget.
    _check_cross_limits(derived)
    record = Derivation(
        planned_lenses=planned_lenses,
        waves=waves,
        per_lens_calls=per_lens_calls,
        per_lens_usd=per_lens_usd,
        picker_calls=picker_calls,
        picker_usd=picker_usd,
        ceiling=ceiling,
        max_calls=max_calls,
        reservation_usd=reservation,
        review_wall_s=review_wall_s,
        calls_derived=calls_derived,
        reservation_derived=reservation_derived,
        clamped=clamped,
        ceiling_note=repo_ceiling_note,
        diff_bytes=diff_bytes,
        size_factor=factor,
        ceiling_scaled=ceiling_scaled,
        wall_note=wall_note,
        tier=scale.tier,
        tier_usd_factor=scale.usd,
    )
    return derived, record
