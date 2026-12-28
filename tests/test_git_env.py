# SPDX-License-Identifier: MIT
"""tooling.git_env: the environment a git subprocess that names its own
repository runs with (CQA007's remedy)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tooling.git_env import GIT_LOCATION_VARS, git_env


def test_the_location_variables_are_dropped_and_the_rest_kept() -> None:
    base = {name: "/elsewhere" for name in GIT_LOCATION_VARS}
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
