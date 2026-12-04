# SPDX-License-Identifier: MIT
# tests/test_ci_reviewer_e2e_selection.py
"""The `reviewer-tests` job's pull-request arm deselects the honest anchor
eval-run (`atlas_reviewer/tests/test_snapshot.py`'s
`test_the_anchor_fixture_runs_offline_through_eval_run`) and its other arm
runs the whole suite with it included. A `--deselect` names a test id as a
string, and pytest says nothing about ids it does not find -- so a rename
would leave the pull-request arm deselecting a test that no longer exists
and quietly paying the anchor's own declared CI commands again, and a
parametrization of the honest test would make the bare id match no node at
all. This pins the coupling both ways, in the repo's established
`test_ci_*` shape."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
SNAPSHOT = ROOT / "atlas_reviewer" / "tests" / "test_snapshot.py"
E2E_NAME = "test_the_anchor_fixture_runs_offline_through_eval_run"
E2E_ID = f"atlas_reviewer/tests/test_snapshot.py::{E2E_NAME}"


def _pytest_steps() -> list[tuple[str, str, str]]:
    """The reviewer-tests job's suite steps as `(name, if, run)` triples."""
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    steps = ci["jobs"]["reviewer-tests"]["steps"]
    return [
        (step.get("name", ""), step.get("if", "") or "", step["run"])
        for step in steps
        if "pytest atlas_reviewer/tests" in (step.get("run") or "")
    ]


def test_the_pull_request_arm_deselects_the_honest_e2e_and_nothing_else():
    steps = _pytest_steps()
    assert len(steps) == 2, "the reviewer-tests job's suite steps changed"
    deselected = [(name, gate, run) for name, gate, run in steps if "--deselect" in run]
    plain = [(name, gate, run) for name, gate, run in steps if "--deselect" not in run]
    assert len(deselected) == 1 and len(plain) == 1
    deselect_name, deselect_gate, deselect_run = deselected[0]
    full_name, full_gate, full_run = plain[0]
    assert deselect_name != full_name
    assert f'--deselect "{E2E_ID}"' in deselect_run, (
        "the pull-request arm's deselect no longer names the honest anchor "
        "eval-run -- update E2E_ID here and the step in ci.yml together"
    )
    assert E2E_ID not in full_run, (
        "the full-suite arm must run the honest anchor eval-run, not deselect it"
    )
    # The deselect belongs to the pull-request arm only: the other arm runs
    # on every non-PR trigger, where the honest run's failure must be a
    # failing job, never a silent skip.
    assert "pull_request" in deselect_gate, deselect_gate
    assert "pull_request" in full_gate and "!=" in full_gate, full_gate


def test_the_deselected_id_is_a_real_unparametrized_test():
    text = SNAPSHOT.read_text(encoding="utf-8")
    match = re.search(rf"^def {E2E_NAME}\(", text, re.MULTILINE)
    assert match is not None, (
        f"{E2E_NAME} no longer exists in test_snapshot.py -- the "
        "reviewer-tests job's pull-request arm deselects its id; update "
        "E2E_ID in this file and the step in ci.yml together"
    )
    decorators = text[: match.start()].rstrip().split("\n")[-1]
    assert "parametrize" not in decorators, (
        f"{E2E_NAME} became parametrized: a bare --deselect id then matches "
        "no collected node and the pull-request arm silently stops "
        "deselecting anything -- give the parametrized variants their own "
        "test and keep the honest run a single node"
    )
