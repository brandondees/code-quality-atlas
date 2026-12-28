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
    "tests/test_ci_gates_stay_on.py",
)


def _jobs() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]


def _never_skips(name: str, jobs: dict) -> bool:
    """No `if:` on the job or on any job it needs: a job is skipped along
    with one it waits for."""
    job = jobs[name]
    needs = job.get("needs", [])
    return "if" not in job and all(
        _never_skips(need, jobs)
        for need in ([needs] if isinstance(needs, str) else needs)
    )


def _unconditional_jobs_running(test_file: str, jobs: dict) -> list[str]:
    """The jobs that run `test_file` by name whatever changed: neither the
    job, a job it needs, nor the step has an `if:`, and neither the job nor
    the step shrugs off a failure."""
    return [
        name
        for name, job in jobs.items()
        if _never_skips(name, jobs) and "continue-on-error" not in job
        for step in job.get("steps", [])
        if "if" not in step
        and "continue-on-error" not in step
        and "pytest" in step.get("run", "")
        and test_file in step["run"].split()
    ]


def _guard_gap(test_file: str, jobs: dict) -> str | None:
    """Why a failure of `test_file` could still merge, or None."""
    runners = _unconditional_jobs_running(test_file, jobs)
    if not runners:
        return (
            f"no unconditional job in ci.yml runs {test_file}: a change to a file "
            "outside the path filters would skip its own guard"
        )
    gate = jobs["gate"]
    fail_step = next(
        step
        for step in gate["steps"]
        if step.get("name", "").startswith("Fail if any needed job")
    )
    if "continue-on-error" in gate or "continue-on-error" in fail_step:
        return "`gate` shrugs off its own failure"
    if not any(
        job in gate["needs"]
        and "contains(needs.*.result, 'failure')" in fail_step["if"]
        and "contains(needs.*.result, 'cancelled')" in fail_step["if"]
        for job in runners
    ):
        return f"`gate` does not fail when {runners} (running {test_file}) does"
    return None


@pytest.mark.parametrize("test_file", _NEVER_SKIPPED)
def test_whole_tree_guard_runs_on_every_change_and_gates_the_merge(
    test_file: str,
) -> None:
    assert (ROOT / test_file).is_file(), f"{test_file} moved; update this list"
    assert _guard_gap(test_file, _jobs()) is None


def _wait_for_a_skippable_job(jobs: dict) -> None:
    jobs["decision-citations"]["needs"] = "tests"


def _shrug_off_the_gate(jobs: dict) -> None:
    for step in jobs["gate"]["steps"]:
        if step.get("name", "").startswith("Fail if any needed job"):
            step["continue-on-error"] = True


@pytest.mark.parametrize("change", [_wait_for_a_skippable_job, _shrug_off_the_gate])
def test_a_job_that_could_skip_or_pass_anyway_is_noticed(change) -> None:
    jobs = _jobs()
    change(jobs)
    assert _guard_gap("tests/test_decision_citations_resolve.py", jobs)
