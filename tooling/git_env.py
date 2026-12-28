# SPDX-License-Identifier: MIT
# tooling/git_env.py
"""The environment for a git subprocess that names its own repository
(D<PR>): the caller's, minus the variables that point git at another
repository, index or object store. Run from a git hook, a linked worktree or
another repository's session, `git -C <root>` or `cwd=<root>` alone still
obeys an inherited `GIT_DIR` or `GIT_INDEX_FILE`, so the command reads that
repository instead. `tooling.pattern_checks` CQA007 flags a git subprocess
that passes no `env=`; this is the environment to pass. The reviewer service
keeps its own copy (`atlas_reviewer.snapshot.checkout_git_env`), since the
two packages do not import each other."""

from __future__ import annotations

import os
from collections.abc import Mapping

GIT_LOCATION_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_GRAFT_FILE",
    "GIT_NAMESPACE",
)


def git_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """`base` (default: this process's environment) without the
    repository-location variables."""
    source = os.environ if base is None else base
    return {k: v for k, v in source.items() if k not in GIT_LOCATION_VARS}
