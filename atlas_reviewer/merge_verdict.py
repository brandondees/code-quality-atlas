# SPDX-License-Identifier: MIT
"""A merge verdict decided by rules, not by the model (D1326).

A repo that opts in (`review_merge_verdict: on` in the merge-base
REVIEW.md) gets one more answer from a review: `clean`, `needs_review`
or `changes_requested`. The answer is built from facts the model cannot
see or change: CI results at the reviewed head, whether the head has the
base's latest commits, whether every author account is a person, whether
the change touches sensitive files, and how large it is. Each fact is a
`Check`. A check that could not be read counts as failed: an unknown is
never a pass.

The model can only veto. `decide` starts from the checks; a review whose
own event is not APPROVE (a verified Blocker, Major or Minor)
or whose coverage is incomplete turns a clean result into `needs_review`
(or `changes_requested` for REQUEST_CHANGES). `decide` also vetoes a review
that stopped on a refused key, but the poster publishes no status for an
errored review, so that result is never seen on GitHub.
Nothing the model says clears a failed check.

Pure apart from `gather`, which reads GitHub through the read-only port
and degrades every failed read into an unevaluated check.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.ports import GitHubReader
from atlas_reviewer.risk_policy import CRITICAL, ELEVATED, RiskAssessment

CLEAN = "clean"
NEEDS_REVIEW = "needs_review"
CHANGES_REQUESTED = "changes_requested"
STATES = (CLEAN, NEEDS_REVIEW, CHANGES_REQUESTED)

DEFAULT_MAX_LINES = 100

STATUS_CONTEXT = "atlas/verdict"
# GitHub caps a commit status description at 140 characters.
_DESCRIPTION_MAX = 140

# The commit-status state each verdict publishes. `needs_review` is
# `pending`: nothing failed, a person has to look, and a required status
# in that state keeps the merge button closed until they do.
STATUS_STATE = {CLEAN: "success", NEEDS_REVIEW: "pending", CHANGES_REQUESTED: "failure"}

# The check names, fixed text a status line and a note may carry.
CI = "check runs passed on the reviewed head"
UP_TO_DATE = "the head has the base's latest commits"
HUMAN = "every author account is a person"
SENSITIVE = "no sensitive file is touched"
SIZE = "the change is under the size cap"

_PASS_CONCLUSIONS = frozenset({"success", "neutral", "skipped"})
# Our own check runs are not CI: a verdict that waited on the review's own
# check would wait on itself. Exact names only (service_status.CHECK_NAME and
# service_post.FALLBACK_CHECK_NAME), so a repo's own job that merely starts
# with the same words still counts.
_OWN_CHECK_NAMES = frozenset({"atlas-reviewer", "atlas-reviewer review"})

# Paths whose change can run code at deploy time, alter what is installed,
# change stored data or change the review's own rules. A match makes the
# change not clean whatever its size. `_SENSITIVE_PATH_GLOBS` match the
# whole lowercase path; `_SENSITIVE_NAME_GLOBS` match the file name at any
# depth, so a nested lock file counts the same as a root one.
_SENSITIVE_PATH_GLOBS = (
    ".github/workflows/*",
    ".github/actions/*",
    ".circleci/*",
    "*/migrations/*",
    "migrations/*",
    "db/migrate/*",
    "*/db/migrate/*",
    "commands/*",
    "*/commands/*",
    ".claude/*",
    ".code-quality-atlas/*",
)
_SENSITIVE_NAME_GLOBS = (
    "*.tf",
    "*.tfvars",
    "dockerfile",
    "*.dockerfile",
    "docker-compose*",
    "fly*.toml",
    "package.json",
    "package-lock.json",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "makefile",
    "cargo.toml",
    "gemfile",
    "pipfile",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "composer.json",
    "justfile",
    ".gitlab-ci.yml",
    "jenkinsfile",
    "*.lock",
    "pnpm-lock.yaml",
    "go.mod",
    "go.sum",
    "requirements*.txt",
    "*.sql",
    "review.md",
    "preferences.md",
    "skill.md",
    "agents.md",
    "claude.md",
)


@dataclass(frozen=True)
class Check:
    """One fact. `passed` is None when it could not be read; `detail` is
    fixed controller text that names no path and no user."""

    name: str
    passed: bool | None
    detail: str

    @property
    def ok(self) -> bool:
        return self.passed is True


@dataclass(frozen=True)
class MergeVerdict:
    state: str
    checks: tuple[Check, ...]
    vetoed_by: str = ""
    """What the model-side veto was, empty when it changed nothing."""

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"unknown merge verdict state {self.state!r}")

    @property
    def blockers(self) -> tuple[Check, ...]:
        return tuple(c for c in self.checks if not c.ok)

    @property
    def note(self) -> str:
        """One sentence for the posted review. Names no path."""
        if self.state == CLEAN:
            return (
                "merge verdict: clean -- every rule-based check passed and the "
                "review raised nothing that sets a verdict"
            )
        reasons = [f"{c.name}: {c.detail}" for c in self.blockers]
        if self.vetoed_by:
            reasons.append(self.vetoed_by)
        return f"merge verdict: {self.state.replace('_', ' ')} -- " + "; ".join(reasons)

    def status_field(self) -> dict[str, object]:
        """The draft status line's value: controller-made strings and counts
        only, so PR text cannot reach it."""
        return {
            "state": self.state,
            "failed": [c.name for c in self.blockers],
            "vetoed": bool(self.vetoed_by),
        }


_CHECK_NAMES = (CI, UP_TO_DATE, HUMAN, SENSITIVE, SIZE)


def status_payload(field: object) -> dict[str, str] | None:
    """The commit-status body for a draft status line's `merge_verdict`
    value, or None for anything this module did not write. The draft is a
    file a child process wrote, so every part is checked against the fixed
    vocabulary and nothing else reaches GitHub."""
    if not isinstance(field, dict):
        return None
    state = field.get("state")
    failed = field.get("failed")
    if (
        state not in STATES
        or not isinstance(failed, list)
        or any(name not in _CHECK_NAMES for name in failed)
    ):
        return None
    if state == CLEAN:
        # A clean review can still list Nits and optional findings.
        text = (
            "clean: every rule-based check passed and the review raised nothing "
            "that sets a verdict"
        )
    else:
        reasons = list(dict.fromkeys(failed))
        if field.get("vetoed") is True:
            reasons.append("the review's own result")
        label = str(state).replace("_", " ")
        text = f"{label}: " + ("; ".join(reasons) or "see the review")
    return {
        "state": STATUS_STATE[str(state)],
        "context": STATUS_CONTEXT,
        "description": text[:_DESCRIPTION_MAX],
    }


def decide(
    checks: Sequence[Check],
    *,
    event: str,
    coverage_complete: bool,
    review_error: str = "",
) -> MergeVerdict:
    """The verdict. `event` is the review's own event value (`APPROVE`,
    `COMMENT` or `REQUEST_CHANGES`). The checks decide whether a clean
    result is possible; the review can only take it away."""
    checks = tuple(checks)
    if event == "REQUEST_CHANGES":
        return MergeVerdict(CHANGES_REQUESTED, checks, "the review requested changes")
    vetoed = ""
    if review_error:
        vetoed = "the review did not complete"
    elif not coverage_complete:
        vetoed = "the review did not cover every changed file"
    elif event != "APPROVE":
        vetoed = "the review raised findings that set a verdict"
    if any(not c.ok for c in checks) or vetoed:
        # A veto that only matters because every check passed is named;
        # when a check failed anyway, the failed check is the reason.
        passed_alone = all(c.ok for c in checks)
        return MergeVerdict(NEEDS_REVIEW, checks, vetoed if passed_alone else "")
    return MergeVerdict(CLEAN, checks)


_BINARY = re.compile(r"^(Binary files .* differ|GIT binary patch)", re.MULTILINE)


def has_binary_section(diff: str) -> bool:
    """True when the diff holds a binary change, whose size the line
    counts cannot see."""
    return _BINARY.search(diff) is not None


def _sensitive_paths(paths: Sequence[str]) -> list[str]:
    return [
        p
        for p in paths
        if any(fnmatch.fnmatchcase(p.lower(), g) for g in _SENSITIVE_PATH_GLOBS)
        or any(
            fnmatch.fnmatchcase(p.lower().rsplit("/", 1)[-1], g)
            for g in _SENSITIVE_NAME_GLOBS
        )
    ]


def sensitive_check(paths: Sequence[str], risk: RiskAssessment | None) -> Check:
    if risk is None:
        return Check(SENSITIVE, None, "the change's risk could not be assessed")
    if not paths:
        return Check(SENSITIVE, None, "the diff names no changed file")
    hits = _sensitive_paths(paths)
    if hits:
        return Check(
            SENSITIVE,
            False,
            f"{len(hits)} changed file(s) are workflow, build, lock, data or review-policy files",
        )
    if risk.level in (ELEVATED, CRITICAL):
        return Check(SENSITIVE, False, f"the change's risk level is {risk.level}")
    return Check(SENSITIVE, True, "no sensitive file or risk signal")


def size_check(lines: int | None, cap: int) -> Check:
    if lines is None:
        return Check(SIZE, None, "the changed-line count could not be read")
    if lines > cap:
        return Check(SIZE, False, f"{lines} changed lines, over the cap of {cap}")
    return Check(SIZE, True, f"{lines} changed lines, within the cap of {cap}")


def ci_check(items: Sequence[Mapping[str, Any]] | None, *, truncated: bool) -> Check:
    if items is None:
        return Check(CI, None, "the head's check runs could not be read")
    runs = [r for r in items if str(r.get("name") or "") not in _OWN_CHECK_NAMES]
    if truncated:
        return Check(CI, None, "the head has more check runs than were read")
    if not runs:
        return Check(CI, None, "no CI result exists at the reviewed head")
    waiting = sum(1 for r in runs if r.get("status") != "completed")
    failed = sum(
        1
        for r in runs
        if r.get("status") == "completed"
        and r.get("conclusion") not in _PASS_CONCLUSIONS
    )
    if failed:
        return Check(CI, False, f"{failed} of {len(runs)} check run(s) did not pass")
    if waiting:
        return Check(
            CI, False, f"{waiting} of {len(runs)} check run(s) are not finished"
        )
    return Check(CI, True, f"all {len(runs)} check run(s) passed")


def up_to_date_check(behind_by: object) -> Check:
    if isinstance(behind_by, bool) or not isinstance(behind_by, int):
        return Check(UP_TO_DATE, None, "the comparison with the base could not be read")
    if behind_by > 0:
        return Check(
            UP_TO_DATE, False, f"the head is {behind_by} commit(s) behind the base"
        )
    return Check(UP_TO_DATE, True, "the head is not behind the base")


def human_check(
    pull_author_type: object, commit_author_types: Sequence[object] | None
) -> Check:
    """Account type is what GitHub reports: `User` is a person, `Bot` is an
    app. A commit whose author maps to no account has no type and is
    unknown. Co-author trailers are not read."""
    if commit_author_types is None:
        return Check(HUMAN, None, "the pull request's commits could not be read")
    types = [pull_author_type, *commit_author_types]
    if any(t == "Bot" for t in types):
        return Check(
            HUMAN, False, "a bot account authored the pull request or a commit"
        )
    if any(t != "User" for t in types):
        return Check(HUMAN, None, "an author's account type could not be read")
    return Check(
        HUMAN, True, "the pull request and its commits are from person accounts"
    )


def gather(
    github: GitHubReader,
    repo: str,
    number: int,
    head_sha: str,
    pull: Mapping[str, Any],
    *,
    paths: Sequence[str],
    lines: int | None,
    risk: RiskAssessment | None,
    max_lines: int = DEFAULT_MAX_LINES,
    log: Callable[[str], None] = lambda _: None,
) -> tuple[Check, ...]:
    """Every check, each read guarded: a failed read is an unevaluated
    check, never an exception into the review."""

    def attempt(what: str, read: Callable[[], Any]) -> Any:
        try:
            return read()
        except Exception as exc:  # noqa: BLE001 -- a failed read is an unknown
            status = getattr(exc, "http_status", None)
            why = f" (HTTP {status})" if status else ""
            if status == 401:
                why = " (HTTP 401: the read token was refused; it has expired or was revoked)"
            log(f"merge verdict: {what} read failed: {type(exc).__name__}{why}")
            return None

    listing = attempt("check runs", lambda: github.list_check_runs(repo, head_sha))
    ci = (
        ci_check(None, truncated=False)
        if listing is None
        else ci_check(
            [i for i in listing.items if isinstance(i, dict)],
            truncated=listing.truncated,
        )
    )
    base = pull.get("base")
    ref = base.get("ref") if isinstance(base, dict) else None
    compare = (
        attempt("compare", lambda: github.get_compare(repo, ref, head_sha))
        if isinstance(ref, str) and ref
        else None
    )
    behind = compare.get("behind_by") if isinstance(compare, dict) else None
    commits = attempt("commits", lambda: github.list_pull_commits(repo, number))
    commit_types: list[object] | None = None
    expected = pull.get("commits")
    # GitHub lists at most 250 commits and does not mark that cut, so the
    # count read must match the count the pull request reports.
    if (
        commits is not None
        and not commits.truncated
        and isinstance(expected, int)
        and not isinstance(expected, bool)
        and len(commits.items) == expected
    ):
        commit_types = [
            (c.get("author") or {}).get("type") if isinstance(c, dict) else None
            for c in commits.items
        ]
    user = pull.get("user")
    return (
        ci,
        up_to_date_check(behind),
        human_check(user.get("type") if isinstance(user, dict) else None, commit_types),
        sensitive_check(paths, risk),
        size_check(lines, max_lines),
    )
