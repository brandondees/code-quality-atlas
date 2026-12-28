# SPDX-License-Identifier: MIT
# tests/test_ci_gates_stay_on.py
"""ci.yml's checks must keep running where a green run is trusted.

A push to main runs every path-gated job and step (#1494). On a push the
path filter compares only that push's own commits, and a newer push replaces
a pending one. So a docs-only push could replace a code push, skip `lint` and
`tests`, go green and be deployed, with nothing on main having checked the
code."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"

_ON_PUSH = "github.event_name == 'push'"
# True on a push: tests/test_ci_pass_marker_guard.py pins the marker's lookup
# to pull requests.
_SKIP_ARM = "needs.changes.outputs.already_passed != 'true' && "
_PATH_OUTPUT = re.compile(r"needs\.changes\.outputs\.(?!already_passed\b)\w+")
# Not path-gated: `gate` always reports, `reviewer-coverage` follows its shards.
_OTHER_CONDITION = {
    "gate": "always()",
    "reviewer-coverage": "needs.reviewer-tests.result == 'success'",
}


def _jobs() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]


def _flat(expression: str) -> str:
    return " ".join(expression.split())


def _arms(condition: str) -> list[str]:
    """The `||` arms of a condition, without the pass marker's leading arm."""
    condition = _flat(condition)
    if condition.startswith(_SKIP_ARM):
        condition = condition.removeprefix(_SKIP_ARM)
        if condition.startswith("(") and condition.endswith(")"):
            condition = condition[1:-1]
    return [arm.strip() for arm in condition.split("||")]


def _skippable_on_a_push(jobs: dict) -> list[str]:
    """Every job, and every step gated on a changed path, whose condition a
    push to main does not make true by itself."""
    always = {_ON_PUSH}
    for name, value in jobs["changes"]["outputs"].items():
        if _ON_PUSH in _arms(value.removeprefix("${{").removesuffix("}}")):
            always.add(f"needs.changes.outputs.{name} == 'true'")
    gates = [
        (job_name, job["if"])
        for job_name, job in jobs.items()
        if "if" in job and _flat(str(job["if"])) != _OTHER_CONDITION.get(job_name)
    ]
    gates += [
        (f"{job_name}: {step.get('name') or step.get('uses') or step['run']}", gate)
        for job_name, job in jobs.items()
        for step in job["steps"]
        if _PATH_OUTPUT.search(gate := str(step.get("if", "")))
    ]
    return [name for name, gate in gates if always.isdisjoint(_arms(str(gate)))]


def test_no_path_filter_skips_a_job_or_step_on_a_push_to_main() -> None:
    assert _skippable_on_a_push(_jobs()) == []


def test_a_gate_that_a_push_could_skip_is_noticed() -> None:
    jobs = _jobs()
    jobs["changes"]["outputs"]["markdown"] = (
        "${{ steps.filter.outputs.markdown == 'true' }}"
    )
    jobs["tests"]["if"] = False
    jobs["liveness"]["if"] = jobs["liveness"]["if"].replace(_ON_PUSH, "false")
    assert _skippable_on_a_push(jobs) == ["tests", "liveness", "lint: markdownlint"]
