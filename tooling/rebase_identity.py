# SPDX-License-Identifier: MIT
# tooling/rebase_identity.py
"""The docs-only rebase path's proof step (AGENTS.md's "Docs-only rebases"):
before a rebased head is pushed, its non-docs patch must be identical to the
approved head's. The rebase may resolve conflicts under docs/, but the code
the review approved must arrive on the new main unchanged -- byte for byte,
changed line for changed line.

Run from the repo root, on the rebased branch, with the approved head's SHA
(the head as it was *before* the rebase) and the ref rebased onto:

    python -m tooling.rebase_identity <approved-head-sha> origin/main

Exit 0: identical -- the fast path may push. Exit 1: the non-docs patch
moved, or HEAD is not even rebased onto the new base -- push nothing, hand
the branch back. Exit 2: the check cannot prove anything (a bad ref, a
binary non-docs change) -- treat exactly like exit 1: fail closed.

"Non-docs" is everything outside the docs/ tree, the only place the
docs-only procedure permits conflicts (and therefore the only place a
resolved conflict may legitimately change the branch's diff).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_DOCS_EXCLUSION = ":!docs"
_BINARY = "-"


class IdentityError(Exception):
    """The check could not run (unknown refs, a git failure, a binary
    non-docs change it cannot compare) -- distinct from a proven mismatch,
    which is a normal report result. Fails closed."""


def _git(repo: Path, args: list[str]) -> str:
    result = subprocess.run(
        ["git", *args], capture_output=True, text=True, cwd=str(repo), check=False
    )
    if result.returncode != 0:
        raise IdentityError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _merge_base(repo: Path, a: str, b: str) -> str:
    """The merge-base SHA, or "" when the two histories share none (git
    merge-base's own exit-1 semantic, not a failure)."""
    result = subprocess.run(
        ["git", "merge-base", a, b],
        capture_output=True,
        text=True,
        cwd=str(repo),
        check=False,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    if result.returncode == 1:
        return ""
    raise IdentityError(f"git merge-base {a} {b} failed: {result.stderr.strip()}")


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        capture_output=True,
        text=True,
        cwd=str(repo),
        check=False,
    )
    return result.returncode == 0


def _require_ref(repo: Path, ref: str) -> None:
    """Fail on a ref that does not resolve, so a typo'd or un-fetched name
    reads as "cannot verify" rather than masquerading as a verdict."""
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", ref + "^{commit}"],
        capture_output=True,
        text=True,
        cwd=str(repo),
        check=False,
    )
    if result.returncode != 0:
        raise IdentityError(f"unknown ref: {ref}")


def _numstat(repo: Path, base: str, head: str) -> list[tuple[str, str, str]]:
    """One (added, deleted, path) row per changed non-docs file. `--no-renames`
    keeps the rows deterministic -- rename detection recomputes similarity
    against the new base's content and could name the same branch change
    differently on each side."""
    out = _git(
        repo,
        ["diff", "--no-renames", "--numstat", base, head, "--", ".", _DOCS_EXCLUSION],
    )
    rows = []
    for line in out.splitlines():
        if not line:
            continue
        added, deleted, path = line.split("\t", 2)
        rows.append((added, deleted, path))
    return rows


def _changed_lines(repo: Path, base: str, head: str) -> list[str]:
    """Every changed line of the non-docs diff, add/delete prefixes and the
    per-file `+++`/`---` headers included, context (`-U0`) and hunk headers
    excluded: the patch's own bytes, not where it happens to sit."""
    out = _git(
        repo, ["diff", "--no-renames", "-U0", base, head, "--", ".", _DOCS_EXCLUSION]
    )
    return [line for line in out.splitlines() if line[:1] in ("+", "-")]


@dataclass
class IdentityReport:
    ok: bool
    detail: str


def check(old_head: str, new_base: str, repo: Path = ROOT) -> IdentityReport:
    """Whether the rebased HEAD's non-docs patch equals the approved head's.

    `old_head` is the approved head as it was before the rebase; `new_base`
    is what it was rebased onto. The approved head's patch is measured
    against the merge-base of the two, which the rebase made equal to the
    point the branch grew from."""
    _require_ref(repo, old_head)
    _require_ref(repo, new_base)
    if not _is_ancestor(repo, new_base, "HEAD"):
        return IdentityReport(
            ok=False,
            detail=f"HEAD is not rebased onto {new_base}; rebase first, then check",
        )
    old_base = _merge_base(repo, old_head, new_base)
    if not old_base:
        raise IdentityError(f"no merge-base for {old_head} and {new_base}")
    old_rows = _numstat(repo, old_base, old_head)
    new_rows = _numstat(repo, new_base, "HEAD")
    binary = sorted(
        {
            path
            for added, deleted, path in old_rows + new_rows
            if added == _BINARY or deleted == _BINARY
        }
    )
    if binary:
        return IdentityReport(
            ok=False,
            detail=f"binary non-docs change(s) {binary} cannot be proven identical",
        )
    if old_rows == new_rows and _changed_lines(
        repo, old_base, old_head
    ) == _changed_lines(repo, new_base, "HEAD"):
        files = len(new_rows)
        return IdentityReport(
            ok=True,
            detail=(
                f"the non-docs patch of {old_head} vs {old_base} is identical "
                f"to HEAD's vs {new_base} ({files} file{'s' if files != 1 else ''})"
            ),
        )
    old_paths = {row[2] for row in old_rows}
    new_paths = {row[2] for row in new_rows}
    only_old = sorted(old_paths - new_paths)
    only_new = sorted(new_paths - old_paths)
    detail = (
        f"the non-docs patch moved: {old_head} vs {old_base} differs from "
        f"HEAD vs {new_base}"
    )
    if only_old:
        detail += f"; only the approved head changed {only_old}"
    if only_new:
        detail += f"; only the rebased head changed {only_new}"
    if not only_old and not only_new:
        detail += "; the same files, with different changed lines"
    return IdentityReport(ok=False, detail=detail)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tooling.rebase_identity",
        description=(
            "Prove a rebased head's non-docs patch is identical to the "
            "approved head's (the docs-only rebase path's gate)."
        ),
    )
    parser.add_argument(
        "old_head", help="the approved head's SHA, as it was before the rebase"
    )
    parser.add_argument("new_base", help="the ref rebased onto, e.g. origin/main")
    parser.add_argument(
        "--repo",
        type=Path,
        default=ROOT,
        help="the git checkout to check (default: this repo's root)",
    )
    args = parser.parse_args(argv)
    try:
        report = check(args.old_head, args.new_base, args.repo)
    except IdentityError as error:
        print(f"rebase-identity: cannot verify: {error}", file=sys.stderr)
        return 2
    verdict = "IDENTICAL" if report.ok else "NOT IDENTICAL"
    print(f"rebase-identity: {verdict} -- {report.detail}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
