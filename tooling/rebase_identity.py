# SPDX-License-Identifier: MIT
# tooling/rebase_identity.py
"""The docs-only rebase path's proof step (AGENTS.md's "Docs-only rebases"):
before a rebased head is pushed, everything outside docs/ must be exactly what
a clean rebase of the approved head gives. The rebase may resolve conflicts
under docs/, but the code the review approved must arrive on the new main
unchanged.

The proof compares trees, not diff text. `git merge-tree` merges the approved
head onto the new base; that tree is what the rebase had to produce. Every
non-docs path in HEAD must hold the same blob, with the same mode, as it does
there. So line endings, control characters, binary files, submodule pointers
and a change re-applied at another place all count, nothing is decoded, and the
machine's diff settings have no say. A conflict outside docs/ is never proven.

Run on the rebased branch, with the approved head's SHA (the head as it was
*before* the rebase) and the ref rebased onto:

    python -m tooling.rebase_identity <approved-head-sha> origin/main

Exit 0: identical -- the fast path may push. Exit 1: the non-docs content is
not the clean rebase's, or HEAD is not even rebased onto the new base -- push
nothing, hand the branch back. Exit 2: the check cannot prove anything (an
unknown ref, an old head that is not a pre-rebase head, git older than 2.38, an
unreadable repository) -- treat exactly like exit 1: fail closed.

"Non-docs" is everything outside the root docs/ directory, the only place the
docs-only procedure permits conflicts -- and therefore the only place where the
rebased head may differ from the clean rebase."""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_DOCS = "docs/"
# Pinned against the machine's git configuration: rename settings change what a
# merge does, `diff.relative` and `diff.ignoreSubmodules` (or .gitmodules) hide
# paths from a comparison. The values are git's own defaults for a rebase.
_MERGE_PIN = ["-c", "merge.renames=true", "-c", "merge.directoryRenames=conflict"]
_DIFF_FLAGS = ["--no-renames", "--no-relative", "--ignore-submodules=none"]


class IdentityError(Exception):
    """The check could not run (unknown refs, a git failure, an old head that
    is not a pre-rebase head) -- distinct from a proven mismatch, which is a
    normal report result. Fails closed."""


def _run(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Git's output with every byte kept: text mode would rewrite line endings
    in a path."""
    done = subprocess.run(
        ["git", *args], capture_output=True, cwd=str(repo), check=False
    )
    return subprocess.CompletedProcess(
        done.args,
        done.returncode,
        done.stdout.decode("utf-8", "surrogateescape"),
        done.stderr.decode("utf-8", "surrogateescape"),
    )


def _toplevel(repo: Path) -> Path:
    """The checkout's root, so a `repo` naming a subdirectory still checks all
    of it."""
    result = _run(repo, ["rev-parse", "--show-toplevel"])
    if result.returncode != 0:
        raise IdentityError(f"not a git checkout: {repo}: {result.stderr.strip()}")
    return Path(result.stdout.removesuffix("\n"))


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


def _differing(repo: Path, one: str, other: str) -> set[str]:
    """The non-docs paths whose blob or mode differs between two trees."""
    args = ["diff-tree", "-r", "--name-only", "-z", *_DIFF_FLAGS, one, other]
    result = _run(repo, args)
    if result.returncode != 0:
        raise IdentityError(
            f"git diff-tree {one} {other} failed: {result.stderr.strip()}"
        )
    return _non_docs(result.stdout.split("\0"))


def _non_docs(paths: list[str]) -> set[str]:
    return {path for path in paths if path and not path.startswith(_DOCS)}


def _clean_rebase(repo: Path, new_base: str, old_head: str) -> tuple[str, set[str]]:
    """The tree a rebase of `old_head` onto `new_base` gives, and the non-docs
    paths that conflict on the way."""
    result = _run(
        repo,
        [
            *_MERGE_PIN,
            "merge-tree",
            "--write-tree",
            "--name-only",
            "--no-messages",
            "-z",
            new_base,
            old_head,
        ],
    )
    # 0: a clean merge. 1: conflicts, listed after the tree.
    if result.returncode not in (0, 1):
        raise IdentityError(
            f"git merge-tree {new_base} {old_head} failed (it needs git 2.38 or "
            f"newer): {result.stderr.strip()}"
        )
    tree, *conflicts = result.stdout.split("\0")
    return tree, _non_docs(conflicts)


@dataclass
class IdentityReport:
    ok: bool
    detail: str


def check(old_head: str, new_base: str, repo: Path = ROOT) -> IdentityReport:
    """Whether HEAD holds, outside docs/, exactly what a clean rebase of the
    approved head gives.

    `old_head` is the approved head as it was *before* the rebase; `new_base`
    is what it was rebased onto."""
    repo = _toplevel(repo)
    # Resolved once: a ref that moves mid-check (an advancing origin/main, a
    # commit on HEAD) cannot make two steps measure different commits.
    old_head_sha = _require_ref(repo, old_head)
    new_base_sha = _require_ref(repo, new_base)
    head_sha = _require_ref(repo, "HEAD")
    if not _is_ancestor(repo, new_base_sha, head_sha):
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
    expected, conflicts = _clean_rebase(repo, new_base_sha, old_head_sha)
    if conflicts:
        return IdentityReport(
            ok=False,
            detail=(
                f"rebasing {old_head} onto {new_base} conflicts outside docs/: "
                f"{sorted(conflicts)}"
            ),
        )
    moved = _differing(repo, expected, head_sha)
    new_paths = _differing(repo, new_base_sha, head_sha)
    if not moved:
        files = len(new_paths)
        return IdentityReport(
            ok=True,
            detail=(
                f"outside docs/, HEAD is the clean rebase of {old_head} onto "
                f"{new_base} ({files} file{'s' if files != 1 else ''})"
            ),
        )
    old_paths = _differing(repo, old_base, old_head_sha)
    detail = (
        f"HEAD is not the clean rebase of {old_head} onto {new_base}: "
        f"{sorted(moved)} differ{'s' if len(moved) == 1 else ''} in content or mode"
    )
    if only_old := sorted(moved & old_paths - new_paths):
        detail += f"; only the approved head changed {only_old}"
    if only_new := sorted(moved & new_paths - old_paths):
        detail += f"; only the rebased head changed {only_new}"
    return IdentityReport(ok=False, detail=detail)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tooling.rebase_identity",
        description=(
            "Prove a rebased head is, outside docs/, the clean rebase of the "
            "approved head (the docs-only rebase path's gate)."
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
