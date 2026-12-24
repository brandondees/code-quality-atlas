# SPDX-License-Identifier: MIT
"""A repo-audit shard as a fixture the existing review path can run.

A repo audit has no pull request. This module writes one shard of a
checkout as a synthetic one: the pull request "adds" every file of the
shard to a tree that lacks them, so `pull.diff` is an all-added diff, the
head tree is the whole checkout and the base tree is the checkout without
the shard's files. The result is an ordinary fixture directory
(`github_fixture.FixtureGitHub`), so `eval-run --fixture` reviews the
shard with the product's own lens loop, picker, coverage accounting and
budget limits, with no second review engine to keep in step.

It writes files only: no model call, no network, nothing spent. Running
the fixture with `--allow-live-inference` (and `--provider openrouter` or
`--provider tenant`; the default provider is offline) is what spends, and is the
operator's to start after reading the estimate `audit-fixture` prints.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from atlas_reviewer.bridge_staging import HISTORY_BUNDLE_MAX_BYTES, HISTORY_REF
from atlas_reviewer.repo_config import MAX_CHECKED_BYTES, parse_setup_commands
from atlas_reviewer.runner import SETUP_FILE_MAX_BYTES

DEFAULT_REPO = "local/audit"
_EMPTY_BASE_PLACEHOLDER = ".atlas-audit-base"


def _sha(label: str) -> str:
    return hashlib.sha1(label.encode(), usedforsecurity=False).hexdigest()


# Repository-location overrides an operator's environment may carry: any of
# them would point these git calls at another repository, index or object
# store than the checkout (or the temporary repository) they name.
_GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_GRAFT_FILE",
    "GIT_NAMESPACE",
)


def _git(root: Path, *args: str) -> str | None:
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LOCATION_VARS}
    try:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def write_history(root: Path, out: Path, shard_name: str) -> tuple[str, str] | str:
    """Write the checkout's real git history as the fixture's history bundle,
    so the lenses' `git_log`, `git_show` and `git_blame` answer instead of
    reporting the no-history gap. Returns (head, base): the base is the
    checkout's HEAD, with all its real ancestry for `git_blame` and
    `git_show`, and the head is one synthetic commit "Audit <shard>" on top of
    it with the same tree, so `git_log` over the tools' `base..head` range
    shows exactly the one commit `pull-commits.json` describes and not the
    repo's whole history as the change's own. Returns a short reason string,
    with nothing written, when there is no usable history: a shallow clone
    (its bundle could not be fetched), uncommitted changes to tracked files
    (blame would attribute different lines from the ones the lenses read), a
    single commit, a git failure, or a bundle over the runner's cap. The
    caller keeps the synthetic commits and the review reports the gap."""
    if _git(root, "rev-parse", "--is-shallow-repository") != "false":
        return "not a complete git checkout (shallow clone or no git)"
    status = _git(root, "status", "--porcelain", "--untracked-files=no")
    if status is None:
        return "git failed"
    if status != "":
        return "uncommitted changes to tracked files"
    real = _git(root, "rev-parse", "HEAD")
    if not real:
        return "no HEAD commit"
    if _git(root, "rev-list", "--count", "HEAD") == "1":
        return "the checkout has a single commit"
    with tempfile.TemporaryDirectory(prefix="atlas-audit-history-") as tmp:
        side = Path(tmp)
        # Built inside the temporary directory and moved into `out` only
        # after it exists and fits, so a failure or timeout leaves nothing
        # (not even a git lock file) in the fixture.
        bundle = side / "history.bundle"
        if _git(side, "init", "--bare", "-q") is None:
            return "git failed"
        if (
            _git(side, "fetch", "-q", str(root.resolve()), "HEAD:refs/heads/real")
            is None
        ):
            return "git failed"
        head = _git(
            side,
            "-c",
            "user.name=atlas-audit",
            "-c",
            "user.email=atlas-audit@invalid",
            "commit-tree",
            f"{real}^{{tree}}",
            "-p",
            real,
            "-m",
            f"Audit {shard_name}",
        )
        if not head or _git(side, "update-ref", HISTORY_REF, head) is None:
            return "git failed"
        if _git(side, "bundle", "create", str(bundle), HISTORY_REF) is None:
            return "git failed"
        if bundle.stat().st_size > HISTORY_BUNDLE_MAX_BYTES:
            return (
                "the history bundle is over the runner's "
                f"{HISTORY_BUNDLE_MAX_BYTES // 1_000_000} MB cap"
            )
        shutil.move(str(bundle), str(out / "history.bundle"))
    (out / "history-base.txt").write_text(real + "\n", encoding="utf-8")
    return head, real


def added_file_diff(path: str, text: str) -> str:
    """One new-file section of a unified diff. A file that does not end in
    a newline carries git's marker, so line counts stay exact."""
    if text == "":
        return (
            f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
            f"--- /dev/null\n+++ b/{path}\n"
        )
    lines = text.split("\n")
    trailing_newline = text.endswith("\n")
    if trailing_newline:
        lines.pop()
    head = (
        f"diff --git a/{path} b/{path}\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/{path}\n"
    )
    body = "".join(f"+{line}\n" for line in lines)
    if not trailing_newline:
        body += "\\ No newline at end of file\n"
    return f"{head}@@ -0,0 +1,{len(lines)} @@\n{body}"


def round_ceiling(ceiling_usd: Decimal) -> Decimal:
    """The ceiling as the fixture stores it: rounded down to whole cents. A
    ceiling under one cent is refused, because the product reads `0.00` as
    unusable and would fall back to its default."""
    rounded = ceiling_usd.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    if rounded <= 0:
        raise ValueError("the audit budget is under one cent; no run is allowed")
    return rounded


def with_ceiling(review_md: str, ceiling_usd: Decimal) -> str:
    """`review_md` with its `review_ceiling_usd:` lines replaced by one. The
    product reads the line from the merge-base REVIEW.md, lets it win over the
    operator's own ceiling and clamps it only to the operator max, so the
    caller passes a value already no higher than the operator's ceiling. Lines
    are split as the reader splits them (`splitlines`, so a Unicode line
    separator counts), and a result over the reader's size bound is refused:
    the reader would drop the whole file, ceiling included."""
    ceiling_usd = round_ceiling(ceiling_usd)
    kept = [
        line
        for line in review_md.splitlines(keepends=True)
        if not line.startswith("review_ceiling_usd:")
    ]
    rest = "".join(kept)
    if rest and not rest.endswith("\n"):
        rest += "\n"
    out = f"{rest}review_ceiling_usd: {ceiling_usd:.2f}\n"
    if len(out.encode("utf-8", "surrogateescape")) > MAX_CHECKED_BYTES:
        raise ValueError(
            "REVIEW.md would exceed the reader's size bound with the ceiling line"
        )
    return out


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def is_inside_checkout(root: Path, rel: str) -> bool:
    """A tracked path that is a plain file within the checkout. A symlink,
    or anything that resolves outside `root`, is refused: following it
    would copy a file the repo does not hold (and a live run would send it
    to the model provider)."""
    src = root / rel
    if src.is_symlink() or not src.is_file():
        return False
    try:
        src.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _copy_tree(root: Path, paths: Sequence[str], dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for rel in paths:
        if not is_inside_checkout(root, rel):
            continue
        src = root / rel
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, target)
        # Keep the exec bits, but never a read-only copy the fixture must rewrite.
        target.chmod(target.stat().st_mode | 0o200)


def write_setup_files(root: Path, out: Path, tracked: Sequence[str]) -> str:
    """Copy the files REVIEW.md's `review_setup_files:` names to the fixture
    root, where the reader serves them as the default branch's files. The
    service reads the setup spec from the default branch; a declared file
    the default branch does not have turns the whole setup phase off ("no
    setup phase runs and the runner stays deny-all from the start"), so the
    grounding tools exit 127 and every `run_tests` call is refused. That is
    what happened in every shard of the first 15-shard pass. Returns one
    line for the command's output."""
    review = root / "REVIEW.md"
    text = None
    if "REVIEW.md" in tracked and is_inside_checkout(root, "REVIEW.md"):
        try:
            if review.stat().st_size > MAX_CHECKED_BYTES:
                # The service's read refuses a file over the bound and runs no
                # setup at all.
                return (
                    "setup: REVIEW.md is over the reader's size bound, so the "
                    "service runs no setup phase and tests and tools stay unavailable"
                )
            with review.open(encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            text = None
    setup = parse_setup_commands(text)
    if not setup.commands:
        if setup.notes:
            return (
                "setup: REVIEW.md declares a setup the service will drop, so tests "
                "and tools stay unavailable: " + "; ".join(setup.notes)
            )
        return "setup: none declared in REVIEW.md"
    missing: list[str] = []
    for name in setup.files:
        src = root / name
        if (
            name not in tracked
            or not is_inside_checkout(root, name)
            or src.stat().st_size > SETUP_FILE_MAX_BYTES
        ):
            missing.append(name)
            continue
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, dest)
    if missing:
        return (
            "setup: declared file(s) not copied, so the setup phase will not run "
            f"and tests and tools stay unavailable: {', '.join(missing)}"
        )
    return f"setup: included ({', '.join(setup.files) or 'no files declared'})"


def _write_review_md(base_dir: Path, text: str) -> None:
    """The base tree's REVIEW.md carries the audit's ceiling; the product reads
    it from there. The head tree stays the real checkout: rewriting it made
    this repo's own REVIEW.md tests fail inside the audit (`pull.json`'s body
    tells the lenses the base file's ceiling line is audit plumbing)."""
    base_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "REVIEW.md").write_text(
        text, encoding="utf-8", errors="surrogateescape", newline=""
    )


def build_shard_fixture(
    root: Path,
    tracked: Sequence[str],
    shard_name: str,
    shard_paths: Sequence[str],
    out: Path,
    *,
    repo: str = DEFAULT_REPO,
    ceiling_usd: Decimal | None = None,
    history_note: list[str] | None = None,
) -> tuple[Path, tuple[str, ...]]:
    """Write the fixture for one shard under `out` (created; refused when
    it already holds files, so a rerun never mixes two shards). Returns the
    directory and the shard paths left out (not UTF-8 text, or a symlink or
    a path outside the checkout): the caller must report them as not
    reviewed, never as clean. `ceiling_usd` is written into the base tree's
    REVIEW.md, so the run's per-review ceiling is the audit's budget and
    not the repo's PR-review ceiling. `history_note`, when given, receives one
    line saying whether the git history was written or why not, then one
    saying whether the setup files were."""
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty")
    in_shard = set(shard_paths)
    base_paths = [p for p in tracked if p not in in_shard]
    base_review_md = None
    if ceiling_usd is not None:
        # Built, and refused if unusable, before anything is written.
        text = ""
        if "REVIEW.md" in base_paths and is_inside_checkout(root, "REVIEW.md"):
            try:
                with (root / "REVIEW.md").open(
                    encoding="utf-8", errors="surrogateescape", newline=""
                ) as fh:
                    text = fh.read()
            except OSError:
                text = ""
        base_review_md = with_ceiling(text, ceiling_usd)
    out.mkdir(parents=True, exist_ok=True)
    head_sha = _sha(f"audit-head:{repo}:{shard_name}")
    base_sha = _sha(f"audit-base:{repo}:{shard_name}")
    real = write_history(root, out, shard_name)
    if isinstance(real, str):
        note = f"history: none ({real}); the history tools will report a gap"
    else:
        head_sha, base_sha = real
        note = "history: included (real history, one synthetic audit commit on top)"
    setup_line = write_setup_files(root, out, tracked)
    if history_note is not None:
        history_note.extend([note, setup_line])

    sections: list[str] = []
    unreadable: list[str] = []
    for rel in shard_paths:
        if not is_inside_checkout(root, rel):
            unreadable.append(rel)
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable.append(rel)
            continue
        sections.append(added_file_diff(rel, text))
    (out / "pull.diff").write_text("".join(sections), encoding="utf-8")

    _write_json(
        out / "event.json", {"repo": repo, "pr_number": 1, "head_sha": head_sha}
    )
    _write_json(
        out / "pull.json",
        {
            "number": 1,
            "title": f"Audit of {shard_name}",
            "body": (
                f"A synthetic pull request: a repo audit of the shard {shard_name!r}, "
                "presented as the addition of its files. There is no author to "
                "persuade and no earlier version; review the code as it stands. "
                "Blame will show older commits for these lines: that does not make "
                "a defect pre-existing, so report every defect in the shard."
                + (
                    " The base tree's REVIEW.md carries an audit-only "
                    "review_ceiling_usd line; a difference in that line from the "
                    "head's REVIEW.md is audit plumbing, not part of the change."
                    if ceiling_usd is not None
                    else ""
                )
            ),
            "user": {"login": "atlas-audit"},
            "head": {"sha": head_sha, "ref": "atlas-audit/shard"},
            "base": {"ref": "main", "sha": base_sha},
            "changed_files": len(sections),
            "labels": [],
            "requested_reviewers": [],
            "requested_teams": [],
            "draft": False,
        },
    )
    _write_json(
        out / "pull-commits.json",
        [
            {
                "sha": head_sha,
                "parents": [{"sha": base_sha}],
                "commit": {
                    "message": f"Audit {shard_name}",
                    "committer": {"date": "2026-01-01T00:00:00Z"},
                },
            }
        ],
    )
    for name in ("issue-comments.json", "review-comments.json", "reviews.json"):
        _write_json(out / name, [])
    _write_json(out / "check-runs.json", {"total_count": 0, "check_runs": []})
    _write_json(out / "workflow-runs.json", {"total_count": 0, "workflow_runs": []})
    _write_json(
        out / "compare.json",
        {
            "status": "ahead",
            "ahead_by": 1,
            "behind_by": 0,
            "merge_base_commit": {"sha": base_sha},
        },
    )
    _write_json(out / "repository.json", {"default_branch": "main"})
    for name, target in (("REVIEW.md", "REVIEW.md"), ("AGENTS.md", "agents-md.txt")):
        if is_inside_checkout(root, name):
            shutil.copyfile(root / name, out / target)

    _copy_tree(root, tracked, out / "source")
    _copy_tree(root, base_paths, out / f"source-{base_sha[:7]}")
    base_dir = out / f"source-{base_sha[:7]}"
    if base_review_md is not None:
        _write_review_md(base_dir, base_review_md)
    elif not base_paths:
        base_dir.mkdir(parents=True, exist_ok=True)
        (base_dir / _EMPTY_BASE_PLACEHOLDER).write_text("", encoding="utf-8")
    return out, tuple(unreadable)
