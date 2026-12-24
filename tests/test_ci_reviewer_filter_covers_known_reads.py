# SPDX-License-Identifier: MIT
# tests/test_ci_reviewer_filter_covers_known_reads.py
"""The `reviewer` path filter's own read inventory, the counterpart of
`test_ci_python_filter_covers_known_reads.py` for the reviewer suite: a
review round on the PR that split `reviewer` out of `python` found the
first inventory missing two docs the suite reads and content-pins through
bare repo-root-relative `Path("...")` calls (`test_rounds.py`'s guide and
plan reads), paths a sweep keyed on `ROOT /`-style expressions walks past.
This asserts every path this file knows `atlas_reviewer/tests` actually
reads resolves under the `reviewer`/`requirements` filter globs that gate
the `reviewer-tests` job, so a future gap is a failing test here rather
than a docs-only PR that silently skips the suite while the gate stays
green.

Like its sibling, this is a maintained inventory of the *known* external
reads, not an AST sweep -- widen `_KNOWN_EXTERNAL_READS` when a reviewer
test starts reading a new repo path outside the trees the filter's broad
directory globs already cover (`atlas_reviewer/**`, `atlas_settings/**`,
`tooling/**`, `skills/**`, `collapsed/**`, `templates/**`, and the
root-level `*.py`)."""

from tests.test_ci_python_filter_covers_known_reads import (
    _load_filter_globs,
    _matches_any_glob,
)

ROOT_INVENTORY = (
    # The repo-level files the suite's tests open or content-pin.
    "REVIEW.md",  # test_repo_config.py, test_service_admission.py
    "templates/REVIEW.md",  # test_repo_config.py
    "docs/open-questions.md",  # test_openrouter.py, test_service_deploy.py
    "docs/agentic-reviewer.md",  # test_rounds.py (a bare relative Path read)
    "docs/plans/2026-11-12-webhook-service-mode.md",  # test_service_deploy.py
    "docs/plans/2026-11-12-full-pr-context-rounds.md",  # test_rounds.py
    "atlas_reviewer/README.md",  # test_rounds.py's bare relative Path read
    "Dockerfile",  # test_fly_deploy.py
    "fly.toml",  # test_fly_deploy.py, test_service_deploy.py
    "fly.service.toml",  # test_service_deploy.py
    "fly.workers.toml",  # test_service_pool.py
    ".dockerignore",  # test_fly_deploy.py
    ".gitignore",  # test_fly_deploy.py
    # The environment the suite runs under.
    "conftest.py",  # pytest loads it for the rootdir
    "pyproject.toml",  # the coverage config the floor is enforced from
    ".github/workflows/ci.yml",  # decides how the suite is invoked
)


def test_reviewer_filter_covers_every_known_external_read():
    filters = _load_filter_globs()
    # `reviewer`/`requirements` jointly gate the `reviewer-tests` job (see
    # that job's `if:` in ci.yml) -- a path covered only by another output
    # doesn't count here.
    covering_globs = filters["reviewer"] + filters.get("requirements", [])
    uncovered = [
        rel for rel in ROOT_INVENTORY if not _matches_any_glob(rel, covering_globs)
    ]
    assert not uncovered, (
        "the following path(s) are read by atlas_reviewer/tests but aren't "
        "covered by ci.yml's `reviewer`/`requirements` path filters (a PR "
        f"touching only one would silently skip the `reviewer-tests` job): "
        f"{uncovered} -- add them to the `reviewer` filter in "
        ".github/workflows/ci.yml"
    )
