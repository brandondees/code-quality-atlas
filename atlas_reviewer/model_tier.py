# SPDX-License-Identifier: MIT
"""Model tiers (D1172, D1175, D1177): three names for the model a review runs on.

The operator names the models. `ATLAS_MODEL` is the **standard** tier, as
it always was; `ATLAS_MODEL_FAST` and `ATLAS_MODEL_STRONG` name a cheaper
and a stronger one. A tier the operator did not set has no model of its
own, and a review that asks for it runs on the standard model and says
so.

The reviewed repo asks for a tier by name, never for a model id, in its
merge-base `REVIEW.md` (`repo_config.ModelTierRead`):

- `review_model_tier:` is the tier its reviews run on.
- `review_strong_paths:` lists path patterns. A change that touches a
  matching path runs on the strong tier whatever the first line says.
- `review_fast_paths:` (D1175) lists the low-risk path patterns. A
  change whose every changed path matches one runs on the fast tier
  whatever the first line says. A strong path wins over it, and so
  does the installation's tier floor.

All three are read from the merge-base tree, so a pull request cannot lower
the tier of its own review. One model serves the whole review: the tier
is chosen once, before the picker runs.

The provider pin is not per tier. `ATLAS_PROVIDERS`, `--providers` and a
funding source's providers apply to whichever model the tier names.
D1178: the service checks at boot that each tier's model has an
eligible endpoint on every route a review may take (`tier_check`), and
does not start when one has none. Where that check could not read the
endpoint list, or outside the service, a tier model those providers do
not serve fails the review at the endpoint check, before any lens runs.

D1177: the review's dollar limits follow the tier's price. The per-lens
dollar budget and the default ceiling were set for the standard model,
so a review on a tier whose model costs more gets them multiplied by
`price_factor`, the tier model's price over the standard model's. The
wall follows an operator factor (`ATLAS_MODEL_FAST_WALL_FACTOR`,
`ATLAS_MODEL_STRONG_WALL_FACTOR`), because no price says how fast a
model answers. Both only raise (`TierScale`).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from fnmatch import fnmatchcase

from atlas_reviewer.model_ids import MODEL_ID_PATTERN

FAST = "fast"
STANDARD = "standard"
STRONG = "strong"
TIERS = (FAST, STANDARD, STRONG)

ENV_MODEL_FAST = "ATLAS_MODEL_FAST"
ENV_MODEL_STRONG = "ATLAS_MODEL_STRONG"
TIER_ENV = {FAST: ENV_MODEL_FAST, STRONG: ENV_MODEL_STRONG}
# D1694: a model for the line-reading lens alone. Unset or empty is off.
ENV_READING_PASS_MODEL = "ATLAS_READING_PASS_MODEL"

ENV_FAST_WALL_FACTOR = "ATLAS_MODEL_FAST_WALL_FACTOR"
ENV_STRONG_WALL_FACTOR = "ATLAS_MODEL_STRONG_WALL_FACTOR"
TIER_WALL_ENV = {FAST: ENV_FAST_WALL_FACTOR, STRONG: ENV_STRONG_WALL_FACTOR}
# The most an operator factor may multiply the wall by. The operator's
# longest wall (`ATLAS_REVIEW_WALL_MAX_S`) still caps the result.
MAX_WALL_FACTOR = 10.0


def tier_models(env: Mapping[str, str]) -> dict[str, str]:
    """The models the operator set for the fast and strong tiers, by tier
    name. An unset or empty variable leaves its tier out. A set value
    that is not an OpenRouter model id raises `ValueError` naming the
    variable."""
    models: dict[str, str] = {}
    for tier, name in TIER_ENV.items():
        raw = env.get(name, "").strip()
        if not raw:
            continue
        if MODEL_ID_PATTERN.fullmatch(raw) is None:
            raise ValueError(f"{name} is not an OpenRouter model id")
        models[tier] = raw
    return models


@dataclass(frozen=True)
class TierScale:
    """How far a review's limits are raised for the tier it runs on
    (D1177). `usd` multiplies the per-lens dollar budget and the default
    ceiling; `wall` multiplies the derived review wall. Both are at
    least 1: a tier never lowers a limit. `tier` names the tier in a
    limit stop's text."""

    tier: str = STANDARD
    usd: Decimal = Decimal(1)
    wall: float = 1.0

    def __post_init__(self) -> None:
        if self.tier not in TIERS:
            raise ValueError(f"unknown model tier {self.tier!r}")
        if not self.usd.is_finite() or self.usd < 1:
            raise ValueError("a tier's dollar factor must be at least 1")
        if not math.isfinite(self.wall) or self.wall < 1:
            raise ValueError("a tier's wall factor must be at least 1")


def tier_wall_factors(env: Mapping[str, str]) -> dict[str, float]:
    """The operator's wall factors for the fast and strong tiers, by tier
    name. An unset or empty variable leaves its tier out, which means 1.
    A set value that is not a number from 1 to `MAX_WALL_FACTOR` raises
    `ValueError` naming the variable."""
    factors: dict[str, float] = {}
    for tier, name in TIER_WALL_ENV.items():
        raw = env.get(name, "").strip()
        if not raw:
            continue
        try:
            value = float(raw)
        except ValueError:
            value = float("nan")
        if not math.isfinite(value) or not 1 <= value <= MAX_WALL_FACTOR:
            raise ValueError(
                f"{name} must be a number from 1 to {MAX_WALL_FACTOR:g}, not {raw!r}"
            )
        factors[tier] = value
    return factors


def price_factor(
    standard: tuple[Decimal, Decimal], tier: tuple[Decimal, Decimal]
) -> Decimal:
    """How many times the tier's model costs what the standard model
    costs: the higher of the input-rate ratio and the completion-rate
    ratio, rounded up to a hundredth, and never below 1. Each pair is
    (input rate, completion rate). A standard rate that is not positive
    raises `ValueError`: there is nothing to compare against."""
    if any(not rate.is_finite() or rate <= 0 for rate in standard):
        raise ValueError("the standard model has no positive price to compare")
    if any(not rate.is_finite() or rate < 0 for rate in tier):
        raise ValueError("the tier's model has no usable price to compare")
    ratio = max(tier[0] / standard[0], tier[1] / standard[1])
    return max(Decimal(1), ratio.quantize(Decimal("0.01"), rounding=ROUND_CEILING))


@dataclass(frozen=True)
class TierChoice:
    """The tier one review runs on. `model` is the model id to switch
    the review to, or None when the configured model stands. `note` is
    controller text for the draft: empty when nothing asked for a tier."""

    tier: str
    model: str | None
    note: str
    # D1308: the review mode that ran, so the caller can tie the sibling
    # search to it. Empty when the tier was not chosen through a mode.
    mode: str = ""


ChangedFile = str | tuple[str, ...]


def _file_matches(
    files: Sequence[ChangedFile], patterns: Sequence[str]
) -> list[tuple[bool, bool]]:
    """For each changed file, whether any and whether all of the paths it
    touches match any of `patterns`. A file is one path, or the new and
    old paths of a rename or copy."""
    lowered = [pattern.lower() for pattern in patterns]
    found = []
    for entry in files:
        hits = [
            any(fnmatchcase(path.lower(), pattern) for pattern in lowered)
            for path in ((entry,) if isinstance(entry, str) else entry)
        ]
        found.append((any(hits), all(hits)))
    return found


def matching_paths(paths: Sequence[ChangedFile], patterns: Sequence[str]) -> int:
    """How many changed files touch a path that matches any of
    `patterns`: fnmatch globs, case-insensitive, `*` crossing `/`, the
    same match the path-ranking lines use. A rename or copy counts once,
    by either of its two paths."""
    return sum(1 for touched, _ in _file_matches(paths, patterns) if touched)


def wholly_matching(paths: Sequence[ChangedFile], patterns: Sequence[str]) -> bool:
    """Whether there is a changed file and every path of every changed
    file matches one of `patterns`. A rename or copy must match on both
    its paths, so moving a file into a matching directory does not make
    the change match."""
    return bool(paths) and all(whole for _, whole in _file_matches(paths, patterns))


def choose_tier(
    repo_tier: str | None,
    strong_paths: Sequence[str],
    paths: Sequence[ChangedFile],
    env: Mapping[str, str],
    *,
    model_flag: bool = False,
    tenant: bool = False,
    floor: str | None = None,
    fast_paths: Sequence[str] = (),
    mode_floor: str | None = None,
    mode_why: str = "",
) -> TierChoice:
    """The tier for one review, and the model to switch to.

    The repo's `review_model_tier:` is the starting tier, standard when
    it set none. D1175: when every changed path matches
    `review_fast_paths:`, the change is low-risk by the repo's own rule
    and the tier is fast. A changed path that matches
    `review_strong_paths:` makes it strong, over both. A rename or copy
    is judged by both its paths. Then the tier needs a model: the
    operator's for that tier, or the standard model when the operator
    set none, with a note that says the tier was asked for and not
    served. `model_flag` (an explicit `--model`) and `tenant` (the
    installation's own endpoint, which has one model) both leave the
    model alone and say so. The note names tiers, counts and operator
    settings only, never a path or a pattern.

    D1173: `floor` is the installation's tier floor, set by its admin on
    the settings page. It is applied last and only raises: a repo below
    the floor runs at the floor, and a repo at or above it is left
    alone. A repo cannot lower it.

    D1303: `mode_floor` is the lowest tier the review's mode runs on
    (`review_mode.MODE_TIER_FLOOR`), applied like `floor` and with the
    same raise-only rule; `mode_why` names the mode for the note."""
    wanted = repo_tier or STANDARD
    why = "the reviewed repo's merge-base REVIEW.md sets review_model_tier:"
    if fast_paths and wholly_matching(paths, fast_paths):
        wanted = FAST
        why = (
            f"all {len(paths)} changed file(s) match the reviewed repo's "
            "merge-base REVIEW.md review_fast_paths:"
        )
    sensitive = matching_paths(paths, strong_paths)
    if sensitive:
        wanted = STRONG
        why = (
            f"{sensitive} changed file(s) match the reviewed repo's "
            "merge-base REVIEW.md review_strong_paths:"
        )
    if mode_floor is not None and TIERS.index(mode_floor) > TIERS.index(wanted):
        wanted = mode_floor
        why = f"{mode_why or 'the review mode'} runs on the {mode_floor} tier at least"
    if floor is not None and TIERS.index(floor) > TIERS.index(wanted):
        why = (
            f"the installation's settings-page tier floor is {floor}, above "
            f"the {wanted} tier asked for: {why}"
        )
        if floor == STANDARD:
            return TierChoice(
                STANDARD, None, f"the review ran on the standard model ({why})"
            )
        wanted = floor
    if wanted == STANDARD:
        return TierChoice(STANDARD, None, "")
    asked = f"the {wanted} model tier was asked for ({why})"
    if tenant:
        return TierChoice(
            wanted,
            None,
            f"{asked}, but the review's endpoint has one model, "
            "so the review ran on it",
        )
    if model_flag:
        return TierChoice(
            wanted,
            None,
            f"{asked}, but --model names the model, so the tier was not applied",
        )
    model = tier_models(env).get(wanted)
    if model is None:
        return TierChoice(
            wanted,
            None,
            f"{asked}, but the operator has set no model for it "
            f"({TIER_ENV[wanted]}), so the review ran on the standard model",
        )
    return TierChoice(
        wanted, model, f"the review ran on the {wanted} model tier, {model} ({why})"
    )


def reading_pass_model(
    env: Mapping[str, str],
    standard: str,
    allows: Sequence[Callable[[str], bool]],
) -> str:
    """The line-reading lens's own model (D1694), or "" when unset. Held
    to what a tier model is held to: an OpenRouter model id, which every
    funding source serving the standard model allows."""
    raw = env.get(ENV_READING_PASS_MODEL, "").strip()
    if not raw:
        return ""
    if MODEL_ID_PATTERN.fullmatch(raw) is None:
        raise ValueError(f"{ENV_READING_PASS_MODEL} is not an OpenRouter model id")
    for allow in allows:
        if allow(standard) and not allow(raw):
            raise ValueError(
                f"{ENV_READING_PASS_MODEL} names a model that a funding source "
                "serving the standard model does not allow"
            )
    return raw


def tiers_fit_sources(
    standard: str,
    models: Mapping[str, str],
    allows: Sequence[Callable[[str], bool]],
) -> None:
    """Fail when a funding source that may serve the standard model may
    not serve a tier's model. The service picks a review's funding
    source before the review knows its diff, by the standard model, so
    every source it can pick must also be able to pay for the tier the
    review may switch to. `allows` holds the sources' `allows(model_id)`
    methods."""
    for tier, model in models.items():
        for allow in allows:
            if allow(standard) and not allow(model):
                raise ValueError(
                    f"{TIER_ENV[tier]} names a model that a funding source "
                    "serving the standard model does not allow; every such "
                    "source must allow each tier's model"
                )
