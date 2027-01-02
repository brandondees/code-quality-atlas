# SPDX-License-Identifier: MIT
"""Reading the parity key's anchor commits, for the liveness test modules.

The parity-key checks (`test_parity_key_liveness.py`) and the sweep-plan
pins (`test_sweep_plan_anchors.py`) both read anchor commits out of this
checkout, so a fix to how they are read belongs here, once."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def git(*args: str, cwd: Path | None = None) -> str:
    """`git *args` in `cwd` (default: this checkout), returning stdout."""
    done = subprocess.run(  # noqa: CQA007 -- inherits GIT_DIR, as before (#1680)
        ["git", *args],
        cwd=REPO if cwd is None else cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def ensure_commit(commit: str) -> None:
    """The anchor commit's objects are in the local object store: CI's
    checkout is shallow (`fetch-depth: 2`), so a commit the store lacks
    is fetched from origin by SHA before anything reads against it. In
    the parity-key checks the mutant specs fetched while building their
    worktree but the quote and absent specs read the commit directly, and
    a quote that ran before the first mutant spec had fetched its anchor died on the
    shallow checkout's missing object (round-4 CI on #846, the two
    661-m2 quote specs) -- so every reader goes through here."""
    missing = subprocess.run(  # noqa: CQA007 -- same environment as `git`
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=REPO,
        capture_output=True,
        check=False,
    )
    if missing.returncode != 0:
        git("fetch", "origin", commit)
