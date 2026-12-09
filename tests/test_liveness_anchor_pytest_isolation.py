# SPDX-License-Identifier: MIT
# tests/test_liveness_anchor_pytest_isolation.py
"""The liveness harness's anchor-suite subprocess must not inherit the live
repo's pytest config.

The anchor worktrees live under this repo's `.git/`, nested inside the live
checkout. pytest finds no ini in a worktree of an older commit -- those
pyprojects carry no `[tool.pytest.ini_options]` -- and keeps searching
upward, so once the live repo's `pyproject.toml` gained a pytest section,
every anchor-suite subprocess adopted it as configfile and rootdir: the
sharding PR's repo-wide
`error::pytest.PytestUnhandledThreadExceptionWarning` filter reached the
anchor commits' own pre-fix, racy leak that way, erroring only in the
mutant runs (the mutant's timing shift is what fired the race) and staling
the mutant spans -- plus any future repo-level pytest option would leak
into every anchor run the same way. The harness ends the upward search
with an empty `pytest.ini` in each worktree root; these guards pin that
mechanism in the repo's established `test_ci_*` shape."""

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HARNESS = ROOT / "atlas_reviewer" / "liveness" / "test_parity_key_liveness.py"

PARENT_CONFIG = """\
[tool.pytest.ini_options]
filterwarnings = [
    "error::pytest.PytestUnhandledThreadExceptionWarning",
]
"""


def _isolate_pytest_config(worktree: Path) -> None:
    """The harness's own isolator, imported and exercised for real."""
    from atlas_reviewer.liveness.test_parity_key_liveness import (
        _isolate_pytest_config as isolate,
    )

    isolate(worktree)


def test_the_worktree_factory_calls_the_isolator():
    """The isolation must be wired where every worktree is created, so a
    baseline and its mutant (and every spec sharing the commit) all run
    under the same, self-contained config -- a dropped call would reopen
    the leak while every other test here stays green."""
    tree = ast.parse(HARNESS.read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_isolate_pytest_config"
    ]
    assert len(calls) == 1, (
        "the harness's worktree factory must call `_isolate_pytest_config` "
        "exactly once -- the anchor-suite subprocesses must never reach "
        "pytest config above their own worktree"
    )


def test_the_sentinel_stops_upward_discovery(tmp_path):
    """The real behavioral check, on the real discovery mechanism: a nested
    tree whose parent carries the live repo's pytest section must run under
    its own config once the isolator has run -- rootdir and configfile in
    the nested tree, the parent's `filterwarnings` out of reach."""
    parent = tmp_path / "code-quality-atlas"
    nested = parent / ".git" / "liveness-worktrees" / "abc123def456"
    nested.mkdir(parents=True)
    (parent / "pyproject.toml").write_text(PARENT_CONFIG, encoding="utf-8")
    (nested / "pyproject.toml").write_text(
        "# an anchor-era pyproject: no pytest section\n",
        encoding="utf-8",
    )
    (nested / "test_x.py").write_text(
        "def test_x():\n    assert True\n", encoding="utf-8"
    )
    _isolate_pytest_config(nested)
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "--co", "-p", "no:cacheprovider"],
        cwd=nested,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    header = completed.stdout
    assert f"rootdir: {nested}" in header, header
    assert "configfile: pytest.ini" in header, header
    # The anchor tree's own tests collect, and nothing above it does.
    assert "test_x.py" in completed.stdout, completed.stdout


def test_an_anchor_commit_tracking_its_own_ini_keeps_it(tmp_path):
    """The isolator must be a no-op when the anchor commit already tracks a
    `pytest.ini`: that file is part of the tree the anchor suite tests, and
    overwriting it would change the tested behavior, not just the
    discovery."""
    nested = tmp_path / "liveness-worktrees" / "abc123def456"
    nested.mkdir(parents=True)
    existing = "[pytest]\naddopts = -q\n"
    (nested / "pytest.ini").write_text(existing, encoding="utf-8")
    _isolate_pytest_config(nested)
    assert (nested / "pytest.ini").read_text(encoding="utf-8") == existing
