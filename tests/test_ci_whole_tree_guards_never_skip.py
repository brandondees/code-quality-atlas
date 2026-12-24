# SPDX-License-Identifier: MIT
# tests/test_ci_whole_tree_guards_never_skip.py
"""The guards whose input no path filter covers must run on every change.

Some tests read the whole tracked tree, every workflow file, or docs that no
filter in ci.yml lists. In the path-filtered `tests` job alone, a pull
request that touched only such a file skipped its own guard and `gate`
counted the skip as passing (#1495). So each one below must also run in a
job with no condition on it, and `gate` must fail when that job does."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"

_NEVER_SKIPPED = (
    "tests/test_decision_citations_resolve.py",
    "tests/test_no_private_repo_names_in_runner_docs.py",
    "tests/test_no_conflict_markers_are_committed.py",
    "tests/test_source_limit_docs_match_code.py",
    "tests/test_learnings_abstraction_sync.py",
    "tests/test_map_citations.py",
    "tests/test_agent_orientation_paths.py",
    "tests/test_ci_runners_are_github_hosted.py",
    "tests/test_ci_actions_are_sha_pinned.py",
)


def _jobs() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]


def _unconditional_jobs_running(test_file: str, jobs: dict) -> list[str]:
    """The jobs that run `test_file` by name whatever changed: neither the
    job nor the step has an `if:`, and neither shrugs off a failure."""
    return [
        name
        for name, job in jobs.items()
        if "if" not in job and "continue-on-error" not in job
        for step in job.get("steps", [])
        if "if" not in step
        and "continue-on-error" not in step
        and "pytest" in step.get("run", "")
        and test_file in step["run"].split()
    ]


@pytest.mark.parametrize("test_file", _NEVER_SKIPPED)
def test_whole_tree_guard_runs_on_every_change_and_gates_the_merge(
    test_file: str,
) -> None:
    assert (ROOT / test_file).is_file(), f"{test_file} moved; update this list"
    jobs = _jobs()
    runners = _unconditional_jobs_running(test_file, jobs)
    assert runners, (
        f"no unconditional job in ci.yml runs {test_file}: a change to a file "
        "outside the path filters would skip its own guard"
    )
    gate = jobs["gate"]
    fail_check = next(
        step["if"]
        for step in gate["steps"]
        if step.get("name", "").startswith("Fail if any needed job")
    )
    assert any(
        job in gate["needs"]
        and f"needs.{job}.result == 'failure'" in fail_check
        and f"needs.{job}.result == 'cancelled'" in fail_check
        for job in runners
    ), f"`gate` does not fail when {runners} (running {test_file}) does"
