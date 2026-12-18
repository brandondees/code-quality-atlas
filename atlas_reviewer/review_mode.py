# SPDX-License-Identifier: MIT
"""Review modes (D1301): how deep a review goes, and who may deepen it.

A mode is a step on an ordered ladder, `quick` below `deep`. `quick` is
the default and is exactly what a review did before modes existed: the
repo's own model tier, the standard model unless the repo asked
otherwise. `deep` runs the review on the **strong** model tier
(`model_tier.STRONG`), which the operator names with `ATLAS_MODEL_STRONG`.

Who asks for a mode, all read from trusted places, never from the pull
request under review:

- the repo's merge-base `REVIEW.md`: `review_mode:` is the mode its
  reviews start from, and `review_deep_paths:` lists path patterns whose
  changes run `deep`;
- a risk assessment (`risk_policy.RiskAssessment`, the sibling module
  that scores blast radius, size, security and intent): `elevated`
  steps one mode up, `critical` goes to the deepest mode allowed;
- nothing lowers a mode. A `trivial` assessment, and a repo whose paths
  all look low-risk, leave a requested mode where it is.

Who bounds it: the operator's maximum (`ATLAS_REVIEW_MODE_MAX`, default
`quick`, so nothing deepens until an operator opts in, because a deeper
mode costs more) and the installation's own cap (settable per
organization). The effective mode is the requested one clipped to the
lower of the two caps, and the review's posted notes say so: the mode
that ran, why it was asked for, and the cap that held it back.

Everything fails soft. An unusable operator value is a usage error at
boot; an unusable repo line is ignored with a named note; a risk
assessment that is missing or has a level this module does not know
means no escalation.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from atlas_reviewer.model_tier import STRONG, ChangedFile, matching_paths

QUICK = "quick"
DEEP = "deep"
# Ordered: a later mode is deeper than an earlier one.
MODES = (QUICK, DEEP)

ENV_MODE_MAX = "ATLAS_REVIEW_MODE_MAX"
DEFAULT_MODE_MAX = QUICK

# The model tier each mode runs on at least. `quick` has no floor of its
# own: the repo's tier line and path rules decide.
MODE_TIER_FLOOR: Mapping[str, str | None] = {QUICK: None, DEEP: STRONG}

_ELEVATED = "elevated"
_CRITICAL = "critical"
_HIGH = "high"


def operator_mode_cap(env: Mapping[str, str]) -> str:
    """The operator's maximum mode. An unset or empty variable is the
    default, `quick`; a value that is not a mode name raises
    `ValueError` naming the variable."""
    raw = env.get(ENV_MODE_MAX, "").strip().lower()
    if not raw:
        return DEFAULT_MODE_MAX
    if raw not in MODES:
        raise ValueError(f"{ENV_MODE_MAX} must be one of {', '.join(MODES)}")
    return raw


@dataclass(frozen=True)
class ModeChoice:
    """The mode one review runs in. `requested` is what the repo and the
    risk assessment asked for before any cap. `note` is text for the
    draft: empty when nothing asked for a mode and nothing capped it."""

    mode: str
    requested: str
    note: str

    @property
    def tier_floor(self) -> str | None:
        """The lowest model tier this mode runs on, or None."""
        return MODE_TIER_FLOOR[self.mode]


def _deeper(mode: str, steps: int = 1) -> str:
    return MODES[min(MODES.index(mode) + steps, len(MODES) - 1)]


def _risk_steps(risk: object) -> tuple[int, str]:
    """How many modes up a risk assessment asks for, and the reason. An
    object without a known level asks for none: a missing or garbled
    assessment never deepens (or fails) a review."""
    level = getattr(risk, "level", None)
    if level == _CRITICAL:
        return len(MODES), "the risk assessment rated the change critical"
    if level == _ELEVATED:
        return 1, "the risk assessment rated the change elevated"
    signal = getattr(risk, "signal", None)
    if level is None and getattr(signal, "level", None) == _HIGH:
        return 1, "the risk assessment rated the change high"
    return 0, ""


def choose_mode(
    repo_mode: str | None,
    deep_paths: Sequence[str],
    paths: Sequence[ChangedFile],
    *,
    operator_cap: str = DEFAULT_MODE_MAX,
    org_cap: str | None = None,
    risk: object | None = None,
) -> ModeChoice:
    """The mode for one review.

    The repo's `review_mode:` is the start, `quick` when it set none.
    A changed path matching `review_deep_paths:` makes it at least
    `deep`. The risk assessment may step it up. The result is clipped to
    the lower of the operator's cap and the installation's cap, and the
    note says what was asked, what ran, and which cap held it back. A
    review that asked for nothing and was capped by nothing has an empty
    note: `quick` is the default and needs no explanation."""
    wanted = repo_mode or QUICK
    reasons: list[str] = []
    if repo_mode is not None and repo_mode != QUICK:
        reasons.append("the reviewed repo's merge-base REVIEW.md sets review_mode:")
    hits = matching_paths(paths, deep_paths) if deep_paths else 0
    if hits and MODES.index(wanted) < MODES.index(DEEP):
        wanted = DEEP
        reasons.append(
            f"{hits} changed file(s) match the reviewed repo's merge-base "
            "REVIEW.md review_deep_paths:"
        )
    steps, why = _risk_steps(risk)
    if steps and _deeper(wanted, steps) != wanted:
        wanted = _deeper(wanted, steps)
        reasons.append(why)
    cap, cap_name = operator_cap, ENV_MODE_MAX
    if org_cap is not None and MODES.index(org_cap) < MODES.index(cap):
        cap, cap_name = org_cap, "the installation's review-mode cap"
    mode = wanted if MODES.index(wanted) <= MODES.index(cap) else cap
    if mode == wanted and not reasons:
        return ModeChoice(mode, wanted, "")
    because = "; ".join(reasons)
    if mode != wanted:
        note = (
            f"the {wanted} review mode was asked for ({because}), but "
            f"{cap_name} caps reviews at {cap}, so the review ran in "
            f"{mode} mode"
        )
    else:
        note = f"the review ran in {mode} mode ({because})"
    return ModeChoice(mode, wanted, note)
