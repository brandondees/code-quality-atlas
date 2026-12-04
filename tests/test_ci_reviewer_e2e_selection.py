# SPDX-License-Identifier: MIT
# tests/test_ci_reviewer_e2e_selection.py
"""The `reviewer-tests` job's pull-request arm deselects the honest anchor
eval-run (`atlas_reviewer/tests/test_snapshot.py`'s
`test_the_anchor_fixture_runs_offline_through_eval_run`) and its other arm
runs the whole suite with it included. A `--deselect` names a test id as a
string, and pytest says nothing about ids it does not find -- so a rename
would leave the pull-request arm deselecting a test that no longer exists
and quietly paying the anchor's own declared CI commands again, a
parametrization of the honest test would make the bare id match no node at
all, and a skip marker on it would let the full-suite arm report green
with the honest run never having executed. This pins the coupling in all
of those directions, in the repo's established `test_ci_*` shape."""

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
SNAPSHOT = ROOT / "atlas_reviewer" / "tests" / "test_snapshot.py"
E2E_NAME = "test_the_anchor_fixture_runs_offline_through_eval_run"
E2E_ID = f"atlas_reviewer/tests/test_snapshot.py::{E2E_NAME}"

# The decorators that change which node a bare id matches or whether the
# node runs at all: a parametrization splits the id into per-param ids the
# bare deselect matches none of, and a skip marker makes the full-suite
# arm's green mean nothing ran.
_NODE_CHANGING_MARKER = re.compile(r"parametrize|\bskip|xfail")


def _pytest_steps() -> list[tuple[str, str, str]]:
    """The reviewer-tests job's suite steps as `(name, if, run)` triples."""
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    steps = ci["jobs"]["reviewer-tests"]["steps"]
    return [
        (step.get("name", ""), step.get("if", "") or "", step["run"])
        for step in steps
        if "pytest atlas_reviewer/tests" in (step.get("run") or "")
    ]


def _decorators(text: str, name: str) -> list[str]:
    """The decorators of the function `text` defines as `name`, as their
    own source segments -- the parsed decorator list, so a decorator
    stacked above another one, or wrapped across lines, is read whole
    where a last-line-before-the-def check would read only its tail."""
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return [
                ast.get_source_segment(text, decorator) or ast.unparse(decorator)
                for decorator in node.decorator_list
            ]
    raise AssertionError(f"no function named {name} in the given text")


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


def test_the_full_suite_arm_runs_on_pushes_to_main_and_dispatch():
    """The push/workflow_dispatch clauses that make "the full suite, honest
    eval-run included, runs where merges land" true are the job gate's own
    event arms -- unpinned, a reworded `if` could drop one and every main
    push would silently fall back to the deselected pull-request shape."""
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    job_if = ci["jobs"]["reviewer-tests"].get("if", "") or ""
    assert "github.event_name == 'push'" in job_if, job_if
    assert "github.event_name == 'workflow_dispatch'" in job_if, job_if
    assert "needs.changes.outputs.reviewer" in job_if, job_if
    assert "needs.changes.outputs.requirements" in job_if, job_if


def test_the_deselected_id_is_a_real_unmarked_test():
    text = SNAPSHOT.read_text(encoding="utf-8")
    match = re.search(rf"^def {E2E_NAME}\(", text, re.MULTILINE)
    assert match is not None, (
        f"{E2E_NAME} no longer exists in test_snapshot.py -- the "
        "reviewer-tests job's pull-request arm deselects its id; update "
        "E2E_ID in this file and the step in ci.yml together"
    )
    for decorator in _decorators(text, E2E_NAME):
        flagged = _NODE_CHANGING_MARKER.search(decorator)
        assert flagged is None, (
            f"{E2E_NAME} carries `{decorator.strip()}`: a parametrization "
            "makes the bare --deselect id match no collected node and the "
            "pull-request arm silently stops deselecting anything, and a "
            "skip marker lets the full-suite arm pass with the honest run "
            "never having executed -- give the variants their own test and "
            "keep the honest run one plain node"
        )


def test_the_decorator_scan_catches_the_whole_stack():
    """The scan reads the parsed decorator list, not the last line above
    the def: a parametrize stacked above another decorator, one wrapped
    across lines, and any skip/xfail marker anywhere in the stack are all
    flagged -- each shape here is one a last-line check would have
    missed."""
    plain = "def test_x():\n    pass\n"
    assert _decorators(plain, "test_x") == []

    stacked = (
        "@pytest.mark.usefixtures('clean')\n"
        "@pytest.mark.parametrize('fixture_dir', [PR640])\n"
        "def test_x(fixture_dir):\n    pass\n"
    )
    assert "parametrize" in "".join(_decorators(stacked, "test_x"))

    wrapped = (
        "@pytest.mark.parametrize(\n"
        "    'fixture_dir', [PR640]\n"
        ")\n"
        "def test_x(fixture_dir):\n    pass\n"
    )
    assert "parametrize" in "".join(_decorators(wrapped, "test_x"))

    skipped = (
        "@pytest.mark.skipif(condition, reason='slow elsewhere')\n"
        "@pytest.mark.usefixtures('clean')\n"
        "def test_x():\n    pass\n"
    )
    assert _NODE_CHANGING_MARKER.search("".join(_decorators(skipped, "test_x")))

    xfailed = (
        "@pytest.mark.xfail\n@pytest.mark.usefixtures('c')\ndef test_x():\n    pass\n"
    )
    assert _NODE_CHANGING_MARKER.search("".join(_decorators(xfailed, "test_x")))

    # A decorator-shaped assignment near the def is not a decorator of it:
    # only the function's own decorator list counts.
    separated = (
        'OLD = pytest.mark.parametrize("x", [1])\n'
        "\n"
        "def _helper():\n    pass\n"
        "\n"
        "def test_x():\n    pass\n"
    )
    assert _decorators(separated, "test_x") == []
