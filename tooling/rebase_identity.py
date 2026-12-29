# SPDX-License-Identifier: MIT
# tooling/rebase_identity.py
"""The docs-only rebase path's proof step (AGENTS.md's "Docs-only rebases"):
before a rebased head is pushed, everything outside docs/ must be exactly the
new main plus the approved head's own change. The rebase may resolve conflicts
under docs/, but the code the review approved must arrive on the new main
unchanged.

One rule, applied to every non-docs path under its own name:

- the approved head did not change it: HEAD holds what the new main holds;
- only the approved head changed it: HEAD holds what the approved head holds,
  or neither has it;
- both changed it: HEAD holds the clean text merge of the two edits.

Everything else is refused. The change is the approved head's net one, from
the branch point to its last commit, not commit by commit. Renames are not
followed, so a file one side moved and the other edited is refused even where
git would carry the edit over. Blobs and modes are compared, never diff text,
and no merge driver, attribute, rename or diff setting has a say (#1542).

Run on the rebased branch, with the approved head's SHA (the head as it was
*before* the rebase) and the ref rebased onto:

    python -m tooling.rebase_identity <approved-head-sha> origin/main

Exit 0: identical -- the fast path may push. Exit 1: the rule above does not
hold, or HEAD is not even rebased onto the new base -- push nothing, hand the
branch back. Exit 2: the check cannot prove anything (an unknown ref, an old
head that is not a pre-rebase head, an unreadable repository) -- treat exactly
like exit 1: fail closed.

"Non-docs" is everything outside the root docs/ directory, the only place the
docs-only procedure permits conflicts -- and therefore the only place where the
rebased head may hold anything else."""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tooling.git_env import git_env

ROOT = Path(__file__).resolve().parent.parent
_DOCS = "docs/"
# The file modes a text merge applies to; not a symlink, not a submodule.
_FILE_MODES = ("100644", "100755")
# What a tree holds at one path: its mode and object id.
_Entry = tuple[str, str]


class IdentityError(Exception):
    """The check could not run (unknown refs, a git failure, an old head that
    is not a pre-rebase head) -- distinct from a proven mismatch, which is a
    normal report result. Fails closed."""


def _run(
    repo: Path, args: list[str], stdin: bytes = b""
) -> subprocess.CompletedProcess[bytes]:
    """Git's output as bytes: text mode would rewrite line endings."""
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        cwd=str(repo),
        check=False,
        input=stdin,
        env=git_env(),
    )


def _text(output: bytes) -> str:
    return output.decode("utf-8", "surrogateescape")


def _git(repo: Path, args: list[str], stdin: bytes = b"") -> bytes:
    """The output of a git command that has no failure but a real one."""
    result = _run(repo, args, stdin)
    if result.returncode != 0:
        raise IdentityError(
            f"git {' '.join(args)} failed: {_text(result.stderr).strip()}"
        )
    return result.stdout


def _toplevel(repo: Path) -> Path:
    """The checkout's root, so a `repo` naming a subdirectory still checks all
    of it."""
    result = _run(repo, ["rev-parse", "--show-toplevel"])
    if result.returncode != 0:
        raise IdentityError(
            f"not a git checkout: {repo}: {_text(result.stderr).strip()}"
        )
    return Path(_text(result.stdout).removesuffix("\n"))


def _merge_base(repo: Path, a: str, b: str) -> str:
    """The merge-base SHA, or "" when the two histories share none (git
    merge-base's own exit-1 semantic, not a failure)."""
    result = _run(repo, ["merge-base", a, b])
    if result.returncode == 0:
        return _text(result.stdout).strip()
    if result.returncode == 1:
        return ""
    raise IdentityError(
        f"git merge-base {a} {b} failed: {_text(result.stderr).strip()}"
    )


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    result = _run(repo, ["merge-base", "--is-ancestor", ancestor, descendant])
    if result.returncode > 1:
        raise IdentityError(
            f"git merge-base --is-ancestor {ancestor} {descendant} failed: "
            f"{_text(result.stderr).strip()}"
        )
    return result.returncode == 0


def _require_ref(repo: Path, ref: str) -> str:
    """The ref's commit SHA, failing on a ref that does not resolve, so a
    typo'd or un-fetched name reads as "cannot verify" rather than
    masquerading as a verdict."""
    result = _run(repo, ["rev-parse", "--verify", "--quiet", ref + "^{commit}"])
    if result.returncode != 0:
        raise IdentityError(f"unknown ref: {ref}")
    return _text(result.stdout).strip()


def _non_docs(repo: Path, commit: str) -> dict[str, _Entry]:
    """Every path outside docs/ in the commit's tree."""
    listing = _git(repo, ["ls-tree", "-r", "-z", "--full-tree", commit])
    entries: dict[str, _Entry] = {}
    for line in _text(listing).split("\0")[:-1]:
        meta, _, path = line.partition("\t")
        mode, _kind, oid = meta.split(" ")
        if not path.startswith(_DOCS):
            entries[path] = (mode, oid)
    return entries


def _differing(one: dict[str, _Entry], other: dict[str, _Entry]) -> set[str]:
    return {path for path in one.keys() | other if one.get(path) != other.get(path)}


def _merged(
    repo: Path, main: _Entry | None, base: _Entry | None, approved: _Entry | None
) -> _Entry | None:
    """The clean text merge of one path that both sides changed, or None when
    there is none. `git merge-file` reads neither attributes nor merge drivers,
    and refuses a binary file."""
    if main is None or base is None or approved is None:
        return None
    mode = main[0]
    if mode not in _FILE_MODES or {base[0], approved[0]} != {mode}:
        return None
    with tempfile.TemporaryDirectory() as folder:
        names = []
        for name, (_mode, oid) in zip("abc", (main, base, approved), strict=True):
            Path(folder, name).write_bytes(_git(repo, ["cat-file", "blob", oid]))
            names.append(str(Path(folder, name)))
        # Above 0: that many conflicts, or an error. Neither proves anything.
        result = _run(repo, ["merge-file", "-p", "--quiet", *names])
    if result.returncode != 0:
        return None
    return mode, _text(_git(repo, ["hash-object", "--stdin"], result.stdout)).strip()


def _expected(
    repo: Path,
    main: dict[str, _Entry],
    base: dict[str, _Entry],
    approved: dict[str, _Entry],
) -> tuple[dict[str, _Entry], set[str]]:
    """What HEAD must hold outside docs/ (the module's rule), and the paths for
    which there is no answer."""
    expected = dict(main)
    conflicts = set()
    for path in _differing(base, approved):
        entry = approved.get(path)
        if main.get(path) not in (base.get(path), entry):
            entry = _merged(repo, main.get(path), base.get(path), entry)
            if entry is None:
                conflicts.add(path)
        if entry is None:
            expected.pop(path, None)
        else:
            expected[path] = entry
    return expected, conflicts


@dataclass
class IdentityReport:
    ok: bool
    detail: str


def check(old_head: str, new_base: str, repo: Path = ROOT) -> IdentityReport:
    """Whether HEAD holds, outside docs/, exactly the new base plus the
    approved head's change.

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
    main = _non_docs(repo, new_base_sha)
    base = _non_docs(repo, old_base)
    approved = _non_docs(repo, old_head_sha)
    head = _non_docs(repo, head_sha)
    expected, conflicts = _expected(repo, main, base, approved)
    if conflicts:
        return IdentityReport(
            ok=False,
            detail=(
                f"rebasing {old_head} onto {new_base} conflicts outside docs/ "
                f"(both sides changed these, with no clean merge): {sorted(conflicts)}"
            ),
        )
    moved = _differing(expected, head)
    new_paths = _differing(main, head)
    if not moved:
        files = len(new_paths)
        return IdentityReport(
            ok=True,
            detail=(
                f"outside docs/, HEAD is {new_base} plus the change of {old_head} "
                f"({files} file{'s' if files != 1 else ''})"
            ),
        )
    old_paths = _differing(base, approved)
    detail = (
        f"HEAD is not {new_base} plus the change of {old_head}: "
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
            "Prove a rebased head is, outside docs/, the new base plus the "
            "approved head's change (the docs-only rebase path's gate)."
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
