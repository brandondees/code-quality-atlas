# SPDX-License-Identifier: MIT
"""tooling.git_env: the environment a git subprocess that names its own
repository runs with (CQA007's remedy)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tooling.git_env import GIT_LOCATION_VARS, git_env

# Spelled out, not read from GIT_LOCATION_VARS: a variable dropped from the
# tuple must fail this test, not shrink its input.
_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_GRAFT_FILE",
    "GIT_NAMESPACE",
)


def test_the_location_variables_are_dropped_and_the_rest_kept() -> None:
    base = {name: "/elsewhere" for name in _LOCATION_VARS}
    base |= {"PATH": "/usr/bin", "GIT_AUTHOR_NAME": "A"}
    assert git_env(base) == {"PATH": "/usr/bin", "GIT_AUTHOR_NAME": "A"}


def test_git_reads_the_named_repository_despite_an_inherited_git_dir(
    tmp_path: Path, monkeypatch
) -> None:
    mine, other = tmp_path / "mine", tmp_path / "other"
    for repo in (mine, other):
        subprocess.run(["git", "init", "-q", str(repo)], check=True, env=git_env())
    (mine / "here.txt").write_text("x\n")
    subprocess.run(
        ["git", "-C", str(mine), "add", "here.txt"], check=True, env=git_env()
    )
    # Only the GIT_DIR this test sets may reach the unscrubbed call: an
    # inherited GIT_INDEX_FILE would make it read some other index.
    for name in set(_LOCATION_VARS) | set(GIT_LOCATION_VARS):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    inherited = subprocess.run(
        ["git", "-C", str(mine), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=False,
    )
    scrubbed = subprocess.run(
        ["git", "-C", str(mine), "ls-files", "-z"],
        capture_output=True,
        text=True,
        check=False,
        env=git_env(),
    )
    assert inherited.stdout == ""
    assert scrubbed.stdout == "here.txt\0"
