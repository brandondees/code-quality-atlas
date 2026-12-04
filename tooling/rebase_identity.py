# SPDX-License-Identifier: MIT
# tooling/rebase_identity.py
"""The docs-only rebase path's proof step (AGENTS.md's "Docs-only rebases"):
before a rebased head is pushed, its non-docs patch must be identical to the
approved head's. The rebase may resolve conflicts under docs/, but the code
the review approved must arrive on the new main unchanged -- identical as a
diff: file modes, hunk positions, changed lines, and end-of-file newline
markers are all compared. Two artifacts that measure the bases rather than
the patch are excluded: the `index` lines (blob SHAs, each measured against
its own side's base) and the funcname suffix git appends to a `@@` header
(the text enclosing the hunk, which the same patch can inherit differently
from two bases). Both sides' diffs run hermetically (--no-ext-diff
--no-textconv --no-renames, diff.external cleared), so ambient git
configuration cannot reshape or empty either side of the comparison.

Run from the repo root, on the rebased branch, with the approved head's SHA
(the head as it was *before* the rebase) and the ref rebased onto:

    python -m tooling.rebase_identity <approved-head-sha> origin/main

Exit 0: identical -- the fast path may push. Exit 1: the non-docs patch
moved, or HEAD is not even rebased onto the new base -- push nothing, hand
the branch back. Exit 2: the check cannot prove anything (an unknown ref,
a binary non-docs change, an old head that is not a pre-rebase head, an
unreadable repository) -- treat exactly like exit 1: fail closed.

"Non-docs" is everything outside the docs/ tree (the `:!docs/` pathspec
excludes the directory only), the only place the docs-only procedure permits
conflicts -- and therefore the only place a resolved conflict may
legitimately change the branch's diff."""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_DOCS_EXCLUSION = ":!docs/"
_BINARY = "-"
# The comparison must not depend on the machine's git configuration: an
# external diff driver or textconv filter can change or empty a diff's text
# (a repo-local `diff.external = /bin/true` made both sides empty), and
# rename detection recomputes similarity against whichever base each side
# measures from, so the same rename could be named differently on each side.
# The config pin sits before the subcommand; the rest are diff options.
_CONFIG_PIN = ["-c", "diff.external="]
_DIFF_FLAGS = ["--no-ext-diff", "--no-textconv", "--no-renames"]


class IdentityError(Exception):
    """The check could not run (unknown refs, a git failure, a binary
    non-docs change it cannot compare, an old head that is not a pre-rebase
    head) -- distinct from a proven mismatch, which is a normal report
    result. Fails closed."""


def _diff_argv(base: str, head: str, kinds: list[str]) -> list[str]:
    """The git-diff argv (after the leading `git`) for one side of the
    comparison, hermetic flags and the docs/ exclusion pinned in
    construction."""
    return [
        *_CONFIG_PIN,
        "diff",
        *_DIFF_FLAGS,
        *kinds,
        base,
        head,
        "--",
        ".",
        _DOCS_EXCLUSION,
    ]


def _run(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, cwd=str(repo), check=False
    )


def _merge_base(repo: Path, a: str, b: str) -> str:
    """The merge-base SHA, or "" when the two histories share none (git
    merge-base's own exit-1 semantic, not a failure)."""
    result = _run(repo, ["merge-base", a, b])
    if result.returncode == 0:
        return result.stdout.strip()
    if result.returncode == 1:
        return ""
    raise IdentityError(f"git merge-base {a} {b} failed: {result.stderr.strip()}")


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    result = _run(repo, ["merge-base", "--is-ancestor", ancestor, descendant])
    if result.returncode > 1:
        raise IdentityError(
            f"git merge-base --is-ancestor {ancestor} {descendant} failed: "
            f"{result.stderr.strip()}"
        )
    return result.returncode == 0


def _require_ref(repo: Path, ref: str) -> str:
    """The ref's commit SHA, failing on a ref that does not resolve, so a
    typo'd or un-fetched name reads as "cannot verify" rather than
    masquerading as a verdict."""
    result = _run(repo, ["rev-parse", "--verify", "--quiet", ref + "^{commit}"])
    if result.returncode != 0:
        raise IdentityError(f"unknown ref: {ref}")
    return result.stdout.strip()


def _numstat(repo: Path, base: str, head: str) -> list[tuple[str, str, str]]:
    """One (added, deleted, path) row per changed non-docs file."""
    result = _run(repo, _diff_argv(base, head, ["--numstat"]))
    if result.returncode != 0:
        raise IdentityError(
            f"git diff --numstat {base} {head} failed: {result.stderr.strip()}"
        )
    rows = []
    for line in result.stdout.splitlines():
        if not line:
            continue
        added, deleted, path = line.split("\t", 2)
        rows.append((added, deleted, path))
    return rows


def _hunk_header(line: str) -> str:
    """A `@@` hunk header stripped of its funcname suffix: `@@ -1 +1 @@`
    stays; `@@ -1 +1 @@ def renamed():` becomes `@@ -1 +1 @@`. The suffix is
    git's derived context -- the nearest enclosing section heading -- so the
    same patch against two bases carries different suffixes when main
    renamed the heading above the hunk; content lines never start with
    `@@` (they carry their own `+`/`-` prefix)."""
    if not line.startswith("@@"):
        return line
    _, spans, _ = line.split("@@", 2)
    return "@@" + spans + "@@"


def _diff_text(repo: Path, base: str, head: str) -> list[str]:
    r"""The whole raw `-U0` diff of the non-docs change -- mode lines, `@@`
    hunk positions, `+`/`-` content, and `\ No newline at end of file`
    markers included -- with the base-measuring artifacts excluded: the
    `index` lines, whose blob SHAs agree when neither side's base moved the
    file and disagree when one did (so they measure the bases, not the
    patch), and the funcname suffix of each `@@` header, which is the same
    patch's derived context, not its content."""
    result = _run(repo, _diff_argv(base, head, ["-U0"]))
    if result.returncode != 0:
        raise IdentityError(
            f"git diff -U0 {base} {head} failed: {result.stderr.strip()}"
        )
    return [
        _hunk_header(line)
        for line in result.stdout.splitlines()
        if not line.startswith("index ")
    ]


@dataclass
class IdentityReport:
    ok: bool
    detail: str


def check(old_head: str, new_base: str, repo: Path = ROOT) -> IdentityReport:
    """Whether the rebased HEAD's non-docs patch equals the approved head's.

    `old_head` is the approved head as it was *before* the rebase; `new_base`
    is what it was rebased onto. The approved head's patch is measured
    against the merge-base of the two, which the rebase made equal to the
    point the branch grew from."""
    old_head_sha = _require_ref(repo, old_head)
    new_base_sha = _require_ref(repo, new_base)
    # The ancestry proof and every diff below measure the resolved SHA, so a
    # ref that moves mid-check (an advancing origin/main) cannot make the
    # proof and the patches disagree about which commit they measured.
    if not _is_ancestor(repo, new_base_sha, "HEAD"):
        return IdentityReport(
            ok=False,
            detail=f"HEAD is not rebased onto {new_base}; rebase first, then check",
        )
    old_base = _merge_base(repo, old_head_sha, new_base_sha)
    if not old_base:
        raise IdentityError(f"no merge-base for {old_head} and {new_base}")
    if old_base == new_base_sha:
        raise IdentityError(
            f"{old_head} sits on or after {new_base}, so it is not a pre-rebase "
            "head; pass the head as it was before the rebase -- passing the "
            "rebased head (or main itself) compares the head with itself and "
            "proves nothing"
        )
    if old_base == old_head_sha:
        raise IdentityError(
            f"{old_head} is an ancestor of {new_base}, so it predates the "
            "branch and is not a pre-rebase head; pass the head as it was "
            "before the rebase -- its diff against itself is empty, which a "
            "docs-only branch would vacuously prove identical"
        )
    old_rows = _numstat(repo, old_base, old_head_sha)
    new_rows = _numstat(repo, new_base_sha, "HEAD")
    binary = sorted(
        {
            path
            for added, deleted, path in old_rows + new_rows
            if added == _BINARY or deleted == _BINARY
        }
    )
    if binary:
        raise IdentityError(
            f"binary non-docs change(s) {binary}: the check cannot compare "
            "binary content, so it cannot prove identity"
        )
    if old_rows == new_rows and _diff_text(repo, old_base, old_head_sha) == _diff_text(
        repo, new_base_sha, "HEAD"
    ):
        files = len(new_rows)
        return IdentityReport(
            ok=True,
            detail=(
                f"the non-docs diff of {old_head} vs {old_base} is identical "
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
        detail += (
            "; the same files, with diffs that differ in changed lines, mode "
            "bits, hunk positions, or end-of-file newline markers"
        )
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
    except (IdentityError, OSError) as error:
        print(f"rebase-identity: cannot verify: {error}", file=sys.stderr)
        return 2
    verdict = "IDENTICAL" if report.ok else "NOT IDENTICAL"
    print(f"rebase-identity: {verdict} -- {report.detail}")
    return 0 if report.ok else 1


if __name__ == "__main__":  # pragma: no cover
    import sys

    sys.exit(main())
