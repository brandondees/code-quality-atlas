# SPDX-License-Identifier: MIT
"""Risk-based review policy (D1301): one score for how risky a change is.

The score reads only what the diff shows: the paths a change touches,
how many lines it adds and removes, and the pull request's own words
for what it is. It never reads a file the pull request could write to
steer its own review; the repo's extra sensitive paths come from the
merge-base `REVIEW.md` (`repo_config.RiskRead`).

The result is a `RiskAssessment`. Its `level` is one of `trivial`,
`normal`, `elevated`, `critical`. Its `signal` is the three-valued
`RiskSignal` (`low`, `medium`, `high`) that the review-mode escalation
reads (`review_mode`). This module chooses no model and no mode. It
only says how risky the change looks and why.

Recall comes first. Anything this module cannot classify scores
`normal`, never `trivial`; `trivial` needs a positive reason (every
changed file is documentation or a test, the change is small, and no
sensitive signal fired). `trivial` never lowers a review's depth. It
only makes the change eligible for the optional CI-bypass
*recommendation*, and only where the repo opted in and no org policy
forbids it (`ci_bypass_decision`).

Any error reading the inputs gives `None`, which callers treat as "no
risk signal": the review runs at the depth it was asked for.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from atlas_reviewer.model_tier import ChangedFile, matching_paths

TRIVIAL = "trivial"
NORMAL = "normal"
ELEVATED = "elevated"
CRITICAL = "critical"
LEVELS = (TRIVIAL, NORMAL, ELEVATED, CRITICAL)

LOW = "low"
MEDIUM = "medium"
HIGH = "high"
_SIGNAL_OF = {TRIVIAL: LOW, NORMAL: MEDIUM, ELEVATED: HIGH, CRITICAL: HIGH}

SOURCE = "risk_policy"

# CI-bypass settings. The repo owner sets `review_ci_bypass:` in the
# merge-base REVIEW.md; the operator sets the org's in the environment.
BYPASS_ALLOW = "allow"
BYPASS_NEVER = "never"
BYPASS_VALUES = (BYPASS_ALLOW, BYPASS_NEVER)
ENV_ORG_CI_BYPASS = "ATLAS_ORG_CI_BYPASS"

# A change is "small" up to this many added plus removed lines.
SMALL_LINES = 60
LARGE_LINES = 400
HUGE_LINES = 1500
LARGE_FILES = 25

_DOC_EXT = (".md", ".rst", ".adoc")
_DOC_DIRS = ("docs/", "doc/")
_TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$"
)
_LOCKFILES = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "cargo.lock",
    "gemfile.lock",
    "go.sum",
    "composer.lock",
    "requirements.txt",
)
_REQUIREMENTS = re.compile(r"requirements[^/]*\.(txt|in)|constraints[^/]*\.txt")
_MANIFESTS = (
    "package.json",
    "pyproject.toml",
    "cargo.toml",
    "go.mod",
    "gemfile",
    "composer.json",
    "pom.xml",
    "build.gradle",
)

# Security and legal signals, from the path alone. Each is one reason in
# the note. A security stem counts anywhere in a word of the path, so a
# joined name (`webauthn`, `authtoken`, `signingkey`) needs no list of its
# own; `_ORDINARY` is taken out first, so a name that no list knows is
# flagged rather than missed (#1450). The two shortest stems are in too many
# ordinary words for that: `sso` counts at an end of a word or before a usual
# joined ending ("processor", "lesson"), `acl` not before a vowel inside a
# word ("oracle", "dataclass").
_SECURITY = re.compile(
    r"auth|login|logout(?!put)|session|passw|credential|secret|token|crypt|signing|"
    r"permission|rbac|jwt|saml|csrf|cors|saniti[sz]|escap|payment|billing|"
    r"checkout|invoice|webhook|"
    r"^sso|sso(?=$|client|config|controller|handler|manager|middleware|"
    r"provider|service)|"
    r"^acl|acl(?![aeiou])"
)
# Ordinary words that hold a stem. A shape that a joined security name can
# also have stays out of these: `authorization`, `authority`, `authorigin`,
# `loginform`, `jobsession`, `secretarn`, `tokenissuer`, `codesigning`.
_ORDINARY = re.compile(
    r"author(?!g(?:s?$|an)|i[gstz])|login(?:fo$|dex|put)|^(?:ob|(?:re|dis)?pos)session|"
    r"secretar(?:y|ies|ia)|tokeni(?:z|s(?:er|ed|es|ing|ation|e$))|"
    r"^(?:de|rede|as|reas|unas|con)signing|^(?:espre|la|pica)sso|corsair|corset"
)
_PATH_WORD = re.compile(r"[A-Z]+s?(?![a-z])|[A-Z]?[a-z]+")
# `JWThelper` splits as `JW` and `Thelper`, so a run of capitals is read whole
# as well.
_CAPITALS = re.compile(r"[A-Z]{3,}")
# A security word that is often written as two (`WebHook`, `onLogIn`), which
# the split at case changes takes apart.
_TWO_WORDS = re.compile(
    r"(?:Web|(?<![A-Za-z])web)Hook|(?:Log|(?<![A-Za-z])log)(?:In|Out)(?![a-z])|"
    r"(?:Check|(?<![A-Za-z])check)Out(?![a-z])|(?:Pass|(?<![A-Za-z])pass)Word"
)
# The other signals' patterns match the lower-cased path anywhere in it.
_LEGAL_PATH = re.compile(
    r"(^|/)(license|licence|copying|notice|patents|privacy|gdpr|consent|"
    r"terms|security\.md|codeowners)([^/]*)$"
)
_INFRA_PATH = re.compile(
    r"(^|/)(\.github/workflows/|\.circleci/|\.gitlab-ci|dockerfile|"
    r"docker-compose|terraform/|[^/]*\.tf$|k8s/|helm/|deploy|fly\.[^/]*\.toml)"
)
_MIGRATION_PATH = re.compile(r"(^|/)(migrations?|alembic|schema)(/|\.)")
_CODE_IN_DIFF = re.compile(
    r"^\+.*\b(subprocess|os\.system|eval\s*\(|exec\s*\(|pickle\.loads|"
    r"yaml\.load\s*\(|verify\s*=\s*False|chmod\s+777|DROP\s+TABLE|"
    r"DELETE\s+FROM)",
    re.IGNORECASE,
)

_BINARY = re.compile(r"^(Binary files .* differ|GIT binary patch)", re.MULTILINE)

_INTENT_WORDS = {
    "hotfix": re.compile(r"\b(hot-?fix|security fix|cve-\d|vulnerab)", re.IGNORECASE),
    "breaking": re.compile(
        # A squash commit's body lists its commits as bullets.
        r"\bbreaking[ -]change\b|\bbreaking:|"
        r"^[ \t]*(?:[-*+][ \t]+)?\w+(?:\([^)\n]*\))?!:",
        re.IGNORECASE | re.MULTILINE,
    ),
}


@dataclass(frozen=True)
class RiskSignal:
    """The three-valued signal the review-mode escalation reads: `level`
    is `low`, `medium` or `high`; `reasons` say why in words that name no
    path; `source` names the producer."""

    level: str
    reasons: tuple[str, ...]
    source: str = SOURCE

    def __post_init__(self) -> None:
        if self.level not in (LOW, MEDIUM, HIGH):
            raise ValueError(f"unknown risk signal level {self.level!r}")


@dataclass(frozen=True)
class RiskAssessment:
    """One change's risk. `score` is 0 to 100. `intent` is what the
    change looks like it does: `docs`, `tests`, `dependency`, `rename`,
    `config`, `behavior`. `reasons` hold one short clause per signal,
    never a path or a pattern. `trivial_ok` is true only when `level`
    is `trivial`."""

    score: int
    level: str
    intent: str
    reasons: tuple[str, ...]
    files: int = 0
    lines: int = 0

    def __post_init__(self) -> None:
        if self.level not in LEVELS:
            raise ValueError(f"unknown risk level {self.level!r}")
        if not 0 <= self.score <= 100:
            raise ValueError("a risk score is from 0 to 100")

    @property
    def signal(self) -> RiskSignal:
        return RiskSignal(_SIGNAL_OF[self.level], self.reasons)

    @property
    def trivial_ok(self) -> bool:
        return self.level == TRIVIAL

    @property
    def note(self) -> str:
        """One sentence for the posted review: the level, the score and
        the signals behind it. Names no path."""
        why = "; ".join(self.reasons) or "no risk signal fired"
        return (
            f"the review's risk level was {self.level} (score {self.score} of 100; "
            f"{self.files} file(s), {self.lines} changed line(s); intent: "
            f"{self.intent}): {why}"
        )


# Files that read like documentation but steer behaviour: the review
# policy, agent prompts and agent instructions. Never "docs".
_POLICY_NAMES = (
    "review.md",
    "preferences.md",
    "skill.md",
    "agents.md",
    "claude.md",
)


def _is_policy(path: str) -> bool:
    low = path.lower()
    return (
        _base(low) in _POLICY_NAMES
        or low.startswith(("commands/", ".claude/", ".code-quality-atlas/"))
        or "/commands/" in low
    )


def path_words(path: str) -> tuple[str, ...]:
    """The path's words, lower-cased: split at everything that is not a
    letter and at case changes (`AuthService` is auth and service,
    `SSOLogin` is sso and login, `JWTs` is jwts)."""
    return tuple(word.lower() for word in _PATH_WORD.findall(path))


def is_security_path(path: str) -> bool:
    """Whether a word of the path names security, access or payment code.
    The one list both the risk score and the audit's ranking read."""
    words = (*path_words(path), *map(str.lower, _CAPITALS.findall(path)))
    return _TWO_WORDS.search(path) is not None or any(
        _SECURITY.search(_ORDINARY.sub(" ", word)) for word in words
    )


def _is_doc(path: str) -> bool:
    """Documentation proper: a doc extension, and not a policy or prompt
    file. A `docs/` directory alone does not make a file documentation."""
    return path.lower().endswith(_DOC_EXT) and not _is_policy(path)


def _is_test(path: str) -> bool:
    return _TEST_PATH.search(path.lower()) is not None


def _base(path: str) -> str:
    return path.lower().rsplit("/", 1)[-1]


def _touched(entry: ChangedFile) -> tuple[str, ...]:
    """Every path one changed file touches: one, or a rename's two."""
    return (entry,) if isinstance(entry, str) else tuple(entry)


def _new_paths(files: Sequence[ChangedFile]) -> list[str]:
    return [f if isinstance(f, str) else f[0] for f in files]


def _all_paths(files: Sequence[ChangedFile]) -> list[str]:
    return [p for f in files for p in _touched(f)]


def diff_line_counts(diff: str) -> tuple[int, int, bool]:
    """(added, removed, risky) for a unified diff: the `+` and `-` body
    lines, and whether any added line holds a risky call (a subprocess,
    `eval`, `verify=False`, a destructive SQL statement). A file's header
    lines (before its first hunk) are not counted; body lines that merely
    start with `++` or `--` are."""
    added = removed = 0
    risky = False
    in_hunk = False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            continue
        elif line.startswith("+"):
            added += 1
            if not risky and _CODE_IN_DIFF.match(line):
                risky = True
        elif line.startswith("-"):
            removed += 1
    return added, removed, risky


def _is_dependency_file(path: str) -> bool:
    name = _base(path)
    return (
        name in _LOCKFILES or name in _MANIFESTS or bool(_REQUIREMENTS.fullmatch(name))
    )


def _intent(paths: Sequence[str], all_paths: Sequence[str], pr_text: str) -> str:
    """What the change looks like it does. Docs and tests are judged on
    every touched path, so a rename out of a policy or source file into
    `docs/` is not documentation."""
    if all_paths and all(_is_dependency_file(p) for p in all_paths):
        return "dependency"
    if any(_is_policy(p) for p in all_paths):
        return "behavior"
    if all_paths and all(_is_doc(p) for p in all_paths):
        return "docs"
    if all_paths and all(_is_test(p) or _is_doc(p) for p in all_paths):
        return "tests"
    if len(all_paths) > len(paths):
        return "rename"
    if paths and all(_INFRA_PATH.search(p.lower()) for p in paths):
        return "config"
    return "behavior"


def _path_signals(
    paths: Sequence[ChangedFile], sensitive: Sequence[str]
) -> list[tuple[int, int, str, str]]:
    """(count, weight, floor, reason) per path signal that fired."""
    # One count per changed file: a rename touches two paths but is one
    # file, and either path may carry the sensitivity.
    files = [_touched(f) for f in paths]

    def hits(pattern: re.Pattern[str]) -> int:
        return sum(
            1 for touched in files if any(pattern.search(p.lower()) for p in touched)
        )

    security = sum(
        1
        for touched in files
        if any(is_security_path(p) and not _is_doc(p) for p in touched)
    )

    custom = matching_paths(paths, sensitive) if sensitive else 0
    found = (
        (
            security,
            35,
            ELEVATED,
            "{} changed file(s) touch security-relevant code",
        ),
        (
            hits(_LEGAL_PATH),
            30,
            ELEVATED,
            "{} changed file(s) carry legal or licence meaning",
        ),
        (
            hits(_INFRA_PATH),
            20,
            NORMAL,
            "{} changed file(s) are CI, build or deploy wiring",
        ),
        (
            hits(_MIGRATION_PATH),
            25,
            ELEVATED,
            "{} changed file(s) are migrations or schema",
        ),
        (
            custom,
            40,
            ELEVATED,
            "{} changed file(s) match the repo's own risk paths (review_risk_paths:)",
        ),
    )
    return [(n, w, f, msg.format(n)) for n, w, f, msg in found if n]


def _size_signal(lines: int, files: int) -> list[tuple[int, int, str, str]]:
    out: list[tuple[int, int, str, str]] = []
    if lines >= HUGE_LINES:
        out.append((1, 30, ELEVATED, f"a very large change ({lines} lines)"))
    elif lines >= LARGE_LINES:
        out.append((1, 20, NORMAL, f"a large change ({lines} lines)"))
    elif lines > SMALL_LINES:
        out.append((1, 8, TRIVIAL, ""))
    if files >= LARGE_FILES:
        out.append((1, 10, NORMAL, f"it spans {files} files"))
    return out


def _text_signals(
    dependency_files: bool, risky_code: bool, pr_text: str
) -> list[tuple[int, int, str, str]]:
    out: list[tuple[int, int, str, str]] = []
    if risky_code:
        out.append(
            (
                1,
                20,
                ELEVATED,
                "added lines call a risky API (a subprocess, eval, or destructive SQL)",
            )
        )
    if dependency_files:
        out.append((1, 15, NORMAL, "a dependency manifest or lockfile changed"))
    for pattern, message in (
        (_INTENT_WORDS["hotfix"], "the pull request describes a security fix"),
        (_INTENT_WORDS["breaking"], "the pull request describes a breaking change"),
    ):
        if pattern.search(pr_text):
            out.append((1, 15, ELEVATED, message))
    return out


def assess_risk(
    paths: Sequence[ChangedFile],
    *,
    added: int = 0,
    removed: int = 0,
    risky_code: bool = False,
    pr_text: str = "",
    sensitive_paths: Sequence[str] = (),
    unmeasured: bool = False,
) -> RiskAssessment:
    """Score one change. `unmeasured` marks a diff with a part the line
    counts cannot see (a binary file): the change is at least normal.

    `paths` is what `diffs.diff_file_paths` returns: one entry per file,
    a tuple of new and old path for a rename or copy. `sensitive_paths`
    are the repo's own globs, from its merge-base REVIEW.md; a match
    makes the change at least elevated. The score adds, per signal:
    sensitivity (security, legal, infra, migration, repo globs), size,
    spread, and intent. The level follows the score and the hard floors
    below. No input gives `normal`, never `trivial`."""
    if not paths:
        return RiskAssessment(
            40, NORMAL, "behavior", ("the diff names no changed file",), 0, 0
        )
    new = _new_paths(paths)
    every = _all_paths(paths)
    lines = max(0, added) + max(0, removed)
    intent = _intent(new, every, pr_text)
    signals = (
        _path_signals(paths, sensitive_paths)
        + _text_signals(any(map(_is_dependency_file, every)), risky_code, pr_text)
        + _size_signal(lines, len(paths))
        + (
            [
                (
                    1,
                    10,
                    NORMAL,
                    "part of the change (a binary file) could not be measured",
                )
            ]
            if unmeasured
            else []
        )
    )
    score = sum(weight for _, weight, _, _ in signals)
    reasons = [reason for _, _, _, reason in signals if reason]
    floor = max((f for _, _, f, _ in signals), key=LEVELS.index, default=TRIVIAL)
    if intent in ("docs", "tests"):
        score = max(0, score - 10)
    else:
        score += 12 if intent == "behavior" else 5 if intent == "rename" else 0
        if intent in ("behavior", "rename") and floor == TRIVIAL:
            floor = NORMAL
    score = min(100, score)
    if floor == TRIVIAL and not (intent in ("docs", "tests") and lines <= SMALL_LINES):
        floor = NORMAL
    level = (
        CRITICAL
        if score >= 70
        else ELEVATED
        if score >= 40
        else NORMAL
        if score >= 15
        else TRIVIAL
    )
    level = max(level, floor, key=LEVELS.index)
    if level == TRIVIAL:
        reasons.append(f"a small {intent}-only change with no sensitive signal")
    elif not reasons:
        reasons.append(f"a {intent} change")
    if any("security-relevant" in r for r in reasons) and (
        score >= 60 or any("risk paths" in r or "migrations" in r for r in reasons)
    ):
        level = CRITICAL
    return RiskAssessment(score, level, intent, tuple(reasons), len(paths), lines)


def assess_risk_from_diff(
    diff: str,
    paths: Sequence[ChangedFile],
    *,
    pr_text: str = "",
    sensitive_paths: Sequence[str] = (),
) -> RiskAssessment | None:
    """`assess_risk` with the line counts read off the unified diff.
    Any failure reading the inputs gives None, which callers treat as no
    risk signal: the review runs at the depth it was asked for."""
    try:
        added, removed, risky = diff_line_counts(diff)
        return assess_risk(
            paths,
            added=added,
            removed=removed,
            risky_code=risky,
            pr_text=pr_text,
            sensitive_paths=sensitive_paths,
            unmeasured=_BINARY.search(diff) is not None,
        )
    except (ValueError, TypeError):
        return None


def org_ci_bypass(env: Mapping[str, str]) -> str | None:
    """The org's CI-bypass setting from the operator's environment:
    `never`, `allow`, or None when unset. A value that is neither is
    read as `never`: a typo must not open a bypass the org did not
    mean to allow."""
    raw = env.get(ENV_ORG_CI_BYPASS, "").strip().lower()
    if not raw:
        return None
    return raw if raw in BYPASS_VALUES else BYPASS_NEVER


@dataclass(frozen=True)
class BypassDecision:
    """Whether a change may be recommended for an expedited merge
    process. `eligible` is true only when the repo opted in, the org
    does not forbid it, and the change is trivial. `note` says which."""

    eligible: bool
    note: str


def ci_bypass_decision(
    assessment: RiskAssessment | None,
    repo_setting: str | None,
    org_setting: str | None,
) -> BypassDecision | None:
    """The optional CI-bypass recommendation (Brandon, 2026-12-16).
    Off by default: with no repo opt-in there is nothing to say, and the
    result is None so the review stays silent. An org-level `never`
    overrides a repo-level `allow`. This only ever recommends; the
    reviewer never skips a check."""
    if repo_setting != BYPASS_ALLOW or assessment is None:
        return None
    if org_setting == BYPASS_NEVER:
        return BypassDecision(
            False,
            "the repo allows an expedited process for trivial changes, but the "
            "org's policy forbids it, so none is recommended",
        )
    if not assessment.trivial_ok:
        return BypassDecision(
            False,
            f"the change is {assessment.level}, not trivial, so no expedited "
            "process is recommended",
        )
    return BypassDecision(
        True,
        "this trivial change is eligible for the repo's opt-in expedited "
        "merge process (a recommendation; no check was skipped)",
    )


__all__ = [
    "BYPASS_ALLOW",
    "BYPASS_NEVER",
    "ENV_ORG_CI_BYPASS",
    "LEVELS",
    "BypassDecision",
    "RiskAssessment",
    "RiskSignal",
    "assess_risk",
    "assess_risk_from_diff",
    "ci_bypass_decision",
    "diff_line_counts",
    "org_ci_bypass",
]
