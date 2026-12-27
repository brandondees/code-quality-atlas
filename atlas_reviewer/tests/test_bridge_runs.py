# SPDX-License-Identifier: MIT
"""The execution tools `run_tests` and `mutate` (D80), run for real where
the machine can run them: `LocalSprites` executes every script, so the
staged copy, the mutation edit, the mutant commit and the pytest runs are
exercised against a fixture suite through this machine's own interpreter,
which the tests name as the one extra probe candidate. The framing, the
verdict logic and the probe's trust rules a live runner would answer are
additionally tested against scripted fakes and directly. No Sprite or
GitHub call is made; the fixture suite is built here and executed from a
staged copy."""

import base64
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest

from atlas_reviewer.approval import ApprovalOutcome, RunApprovals
from atlas_reviewer.bridge import (
    _WRITE_REFUSAL,
    DEFAULT_LIMITS,
    EXEC_SLACK_S,
    GROUNDING_BUDGET_S,
    GROUNDING_RUN_BOUND_S,
    MUTATE_STAGE_SLACK_S,
    MUTATION_SCRIPT,
    SWEEP_BASELINE_CHUNK_BUDGET_S,
    SWEEP_BUDGET_S,
    SWEEP_RUN_BOUND_S,
    SWEEP_SPEC_CHUNK_BUDGET_S,
    MutantOutcome,
    MutationRecord,
    RunRecord,
    SessionLimits,
    Status,
    SweepGroup,
    SweepSpec,
    ToolLimits,
    _aim_refusal,
    _MutBlock,
    _pytest_argv,
    _run_status,
    _RunBlock,
    _splice,
    added_lines,
    bash_script,
    mutant_outcome,
    mutate_script,
    mutation_refusal,
    parse_mutation,
    parse_run_blocks,
    parse_summary,
    parse_sweep_baseline,
    parse_sweep_spec,
    render,
    restage_script,
    run_bridge,
    run_probe_script,
    run_test_script,
    run_tool_limits,
    sweep_baseline_script,
    sweep_groups,
    sweep_spec_script,
    sweep_specs,
)
from atlas_reviewer.bridge_args import MAX_BASH_CHARS, TOOLS, Rev, validate
from atlas_reviewer.bridge_staging import (
    COLLECTION_BOUND_S,
    DROP_SHIM,
    NOBODY_UID,
    SYSTEM_PYTHON,
    SourceTrees,
    Staged,
    ancestor_search_steps,
    choose_pytest,
    collection_script,
    git_resolve_script,
    guarded_env_exports,
    history_fetch_stale,
    parse_collection,
    parse_history,
    restage_stale,
    stage_copy,
    stage_copy_steps,
)
from atlas_reviewer.domain import CleanupStatus, RunnerStatus
from atlas_reviewer.fakes import (
    PYENV_PYTHON,
    ExecRule,
    FakeSprites,
    MemoryLedger,
)
from atlas_reviewer.grounding import GroundingOutcome
from atlas_reviewer.guest_unpack import KILL_AFTER_S
from atlas_reviewer.interpreter import TrustedPython
from atlas_reviewer.local_runner import LocalSprites
from atlas_reviewer.ports import BoundaryError, StreamTimeoutError
from atlas_reviewer.redact import Redactor
from atlas_reviewer.repo_config import parse_run_proposals
from atlas_reviewer.source_archive import UnpackLimits
from atlas_reviewer.telemetry import Telemetry

from .helpers import HEAD, OLD, FakeClock, ast_with_parse, source_tarball
from .test_bridge import NEW_TOKEN

PYTEST = sys.executable

CALC = "def total(xs):\n    if not xs:\n        return 0\n    return sum(xs)\n"
TEST_TOTAL = (
    "from calc import total\n\ndef test_two_values():\n    assert total([1, 2]) == 3\n"
)
REQUIRE = (
    "def require(xs):\n"
    "    if xs is None:\n"
    '        raise ValueError("xs is required")\n'
    "    return sum(xs)\n"
)
TEST_REQUIRE = (
    "import pytest\n\n"
    "from require import require\n\n"
    "def test_none_is_refused():\n"
    "    with pytest.raises(ValueError):\n"
    "        require(None)\n"
)
SUITE = {
    "calc.py": CALC.encode(),
    "test_calc.py": TEST_TOTAL.encode(),
    "require.py": REQUIRE.encode(),
    "test_require.py": TEST_REQUIRE.encode(),
}


def trees(head, base=None):
    return SourceTrees(
        source_tarball(base if base is not None else head),
        source_tarball(head),
        OLD,
        HEAD,
    )


def bridge_run(tmp_path, body, source=None, sprites=None, changed=None, **kw):
    sprites = sprites if sprites is not None else LocalSprites()
    clock = FakeClock()
    telemetry = Telemetry(clock)
    report = run_bridge(
        sprites,
        MemoryLedger(),
        source or trees(SUITE),
        body,
        redactor=Redactor(),
        changed=changed if changed is not None else frozenset({"calc.py"}),
        name="cqa-run-tools-test",
        deadline_s=300,
        clock=clock,
        telemetry=telemetry,
        root=str(tmp_path / "bridge"),
        pytest_candidates=kw.pop("pytest_candidates", (PYTEST,)),
        **kw,
    )
    return report, sprites, telemetry


def calls(tmp_path, *requests, **kw):
    """Each `(tool, args)` in order; returns the results and the bridge."""
    results, bridges = [], []

    def body(bridge):
        bridges.append(bridge)
        results.extend(bridge.call(tool, args) for tool, args in requests)
        return f"{len(results)} call(s)"

    report, *_ = bridge_run(tmp_path, body, **kw)
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    return results, bridges[0]


def one(tmp_path, tool, args=None, **kw):
    (result,), *_ = calls(tmp_path, (tool, args or {}), **kw)
    return result


# ------------------------------------------------------------ the pytest probe


def test_the_probe_records_a_pytest_capable_interpreter_and_the_head_sha(
    tmp_path,
):
    _results, bridge = calls(tmp_path, ("diff_stat", {}))
    assert bridge.staged.pytest is not None
    assert bridge.staged.pytest.path == PYTEST
    assert bridge.staged.pytest.version.startswith("3.")
    assert bridge.staged.head_sha == HEAD


def test_the_staged_telemetry_names_the_pytest_probe_answer(tmp_path):
    def body(bridge):
        return "ok"

    _report, _sprites, telemetry = bridge_run(tmp_path, body)
    (staged,) = [e for e in telemetry.events if e.step == "staged"]
    assert staged.fields["pytest"] == PYTEST
    assert staged.fields["revisions"] == 2


def test_choose_pytest_prefers_the_newest_pyenv_interpreter():
    text = f"atlas-pytest:{SYSTEM_PYTHON}:3.12.1\natlas-pytest:{PYENV_PYTHON}:3.13.7\n"
    chosen = choose_pytest(text)
    assert chosen is not None and chosen.path == PYENV_PYTHON


def test_choose_pytest_takes_the_system_python_when_no_pyenv_has_pytest():
    chosen = choose_pytest(f"atlas-pytest:{SYSTEM_PYTHON}:3.12.3\n")
    assert chosen is not None and chosen.path == SYSTEM_PYTHON


def test_choose_pytest_refuses_a_path_outside_the_trusted_shapes():
    assert choose_pytest("atlas-pytest:/tmp/evil/python3:3.12.3\n") is None


def test_choose_pytest_accepts_exactly_a_literal_candidate_the_caller_named():
    text = f"atlas-pytest:{PYTEST}:3.12.3\n"
    chosen = choose_pytest(text, (PYTEST,))
    assert chosen is not None and chosen.path == PYTEST
    assert choose_pytest(text) is None


def test_choose_pytest_needs_a_three_part_version():
    assert choose_pytest(f"atlas-pytest:{SYSTEM_PYTHON}:3\n") is None


# ------------------------------------------------- the fixed mutation script


def edit(tmp_path, text, line, operator, operand=None):
    path = tmp_path / "m.py"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    extra = [str(operand)] if operand is not None else []
    result = subprocess.run(
        [sys.executable, "-I", "-c", MUTATION_SCRIPT, str(path), str(line), operator, *extra],
        check=False, capture_output=True, text=True,
    )  # fmt: skip
    return result, path


def payload_of(result):
    status, _, rest = result.stdout.strip().partition(" ")
    return status, rest


def test_negate_condition_wraps_the_condition_in_not(tmp_path):
    result, path = edit(tmp_path, CALC, 2, "negate-condition")
    assert result.returncode == 0
    status, rest = payload_of(result)
    assert status == "ok"
    before, after = rest.split(" ")
    assert base64.b64decode(before).decode() == "not xs"
    assert base64.b64decode(after).decode() == "not (not xs)"
    assert "if not (not xs):" in path.read_text()
    # The rest of the file is byte-identical: no whole-module rewrite.
    assert "return sum(xs)" in path.read_text()


def test_remove_guard_replaces_the_body_with_pass(tmp_path):
    result, path = edit(tmp_path, REQUIRE, 2, "remove-guard")
    assert result.returncode == 0
    status, rest = payload_of(result)
    assert status == "ok"
    before, after = rest.split(" ")
    assert base64.b64decode(before).decode() == 'raise ValueError("xs is required")'
    assert base64.b64decode(after).decode() == "pass"
    assert "if xs is None:\n        pass" in path.read_text()
    assert "return sum(xs)" in path.read_text()


def test_negate_condition_applies_to_while_and_the_conditional_expression(tmp_path):
    result, path = edit(
        tmp_path, "def spin(n):\n    while n > 0:\n        n -= 1\n    return n\n",
        2, "negate-condition",
    )  # fmt: skip
    assert result.returncode == 0
    assert "while not (n > 0):" in path.read_text()
    result, path = edit(
        tmp_path, "def pick(n):\n    return 1 if n else 2\n", 2, "negate-condition"
    )
    assert result.returncode == 0
    assert "1 if not (n) else 2" in path.read_text()


def test_a_statement_the_operator_does_not_apply_to_is_refused(tmp_path):
    result, _ = edit(tmp_path, "x = 1\n", 1, "negate-condition")
    assert result.returncode == 0
    status, rest = payload_of(result)
    assert (status, base64.b64decode(rest).decode()) == (
        "no",
        "the operator does not apply to the statement at that line",
    )


def test_a_line_without_a_statement_is_refused(tmp_path):
    result, _ = edit(tmp_path, CALC, 99, "remove-guard")
    status, rest = payload_of(result)
    assert (status, base64.b64decode(rest).decode()) == (
        "no",
        "no statement starts at that line",
    )


def test_a_file_that_does_not_parse_is_refused(tmp_path):
    result, _ = edit(tmp_path, "def broken(:\n", 1, "remove-guard")
    status, rest = payload_of(result)
    assert (status, base64.b64decode(rest).decode()) == (
        "no",
        "the file does not parse",
    )


def test_a_file_that_is_not_utf_8_is_refused(tmp_path):
    path = tmp_path / "m.py"
    path.write_bytes(b"\xff\xfe\x00")
    result = subprocess.run(
        [sys.executable, "-I", "-c", MUTATION_SCRIPT, str(path), "1", "remove-guard"],
        check=False, capture_output=True, text=True,
    )  # fmt: skip
    status, rest = payload_of(result)
    assert (status, base64.b64decode(rest).decode()) == (
        "no",
        "the file could not be read as UTF-8 text",
    )


@pytest.mark.skipif(
    hasattr(os, "getuid") and os.getuid() == 0,
    reason="a chmod-based refusal is a no-op for uid 0",
)
def test_an_unwritable_copy_is_refused_without_a_partial_write(tmp_path):
    path = tmp_path / "m.py"
    path.write_text(CALC, encoding="utf-8")
    tmp_path.chmod(0o555)
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                MUTATION_SCRIPT,
                str(path),
                "2",
                "remove-guard",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        tmp_path.chmod(0o755)
    status, rest = payload_of(result)
    assert (status, base64.b64decode(rest).decode()) == ("no", _WRITE_REFUSAL)
    assert path.read_text() == CALC
    assert not (tmp_path / "m.py.atlas-mutant").exists()


def test_the_scripts_write_refusal_is_the_callers_own_constant(tmp_path):
    """The script's write refusal and the constant the caller compares a
    refusal against are one text: the script is run for real with a
    directory where its temporary file goes, so the write raises an
    OSError under any uid (uid 0 included, which the chmod-based test
    above skips), and the reason it prints is `_WRITE_REFUSAL`. A script
    that carries its own copy of the text can drift from the constant,
    and a drifted write refusal would be read as a mis-aim. The file is
    left as it was."""
    path = tmp_path / "m.py"
    path.write_text(CALC, encoding="utf-8")
    (tmp_path / "m.py.atlas-mutant").mkdir()
    result = subprocess.run(
        [sys.executable, "-I", "-c", MUTATION_SCRIPT, str(path), "2", "remove-guard"],
        check=False, capture_output=True, text=True,
    )  # fmt: skip
    status, rest = payload_of(result)
    assert (status, base64.b64decode(rest).decode()) == ("no", _WRITE_REFUSAL)
    assert path.read_text() == CALC


def test_a_multi_line_statement_is_cited_whole(tmp_path):
    text = "def pick(n):\n    if (\n        n\n    ):\n        return 1\n    return 2\n"
    result, _ = edit(tmp_path, text, 2, "negate-condition")
    status, rest = payload_of(result)
    assert status == "ok"
    before, _ = rest.split(" ")
    assert base64.b64decode(before).decode() == "n"


# ----------------------------------------------------------------- run_tests


def test_run_tests_runs_the_whole_suite_and_tags_the_head(tmp_path):
    result = one(tmp_path, "run_tests")
    assert result.status is Status.OK
    (run,) = result.runs
    assert run.exit == 0
    assert run.summary is not None and run.summary.count("passed") == 2
    assert result.head_sha == HEAD
    rendered = render(result)
    assert f"head {HEAD}" in rendered
    assert "test run: exit 0, 2 passed" in rendered


def test_run_tests_runs_the_named_file_only(tmp_path):
    result = one(tmp_path, "run_tests", {"path": "test_require.py"})
    assert result.status is Status.OK
    (run,) = result.runs
    assert run.exit == 0 and run.summary.count("passed") == 1


def test_a_selector_that_names_a_node_id_runs_that_test(tmp_path):
    result = one(tmp_path, "run_tests", {"path": "test_calc.py::test_two_values"})
    (run,) = result.runs
    assert run.exit == 0 and run.summary.count("passed") == 1


def test_a_failing_suite_is_a_result_not_a_tool_failure(tmp_path):
    source = trees(
        {
            **SUITE,
            "test_bad.py": b"def test_bad():\n    assert 0\n",
        }
    )
    result = one(tmp_path, "run_tests", source=source)
    assert result.status is Status.OK
    (run,) = result.runs
    assert run.exit == 1
    assert run.summary is not None and run.summary.count("failed") == 1
    assert "test_bad" in result.content.text
    assert not result.truncated


def test_a_selector_that_collects_nothing_reports_no_test_ran(tmp_path):
    result = one(tmp_path, "run_tests", {"path": "no/such/file.py"})
    assert result.status is Status.OK
    (run,) = result.runs
    assert run.exit == 4
    assert run.summary is not None and not run.summary.ran


def test_the_copy_is_the_head_tree_not_the_base(tmp_path):
    source = trees(
        SUITE, base={"calc.py": b"def broken(:\n", "test_calc.py": TEST_TOTAL.encode()}
    )
    result = one(tmp_path, "run_tests", source=source)
    assert result.status is Status.OK
    (run,) = result.runs
    assert run.exit == 0 and run.summary.count("passed") == 2


def test_a_pr_file_named_pytest_cannot_shadow_the_runner(tmp_path):
    source = trees({**SUITE, "pytest.py": b"raise SystemExit('shadowed')\n"})
    result = one(tmp_path, "run_tests", source=source)
    assert result.status is Status.OK
    (run,) = result.runs
    assert run.exit == 0


def test_a_run_past_its_wall_clock_is_a_timeout(tmp_path):
    source = trees(
        {
            "test_slow.py": b"import time\n\ndef test_slow():\n    time.sleep(10)\n",
        }
    )
    limits = {**DEFAULT_LIMITS, "run_tests": ToolLimits(16 * 1024, 1)}
    result = one(tmp_path, "run_tests", source=source, limits=limits)
    assert result.status is Status.TIMED_OUT
    (run,) = result.runs
    assert run.exit == 124


def test_the_shown_output_is_the_runs_tail_and_the_cut_is_named(tmp_path):
    # pytest captures a passing test's stdout, so the loud test fails to
    # make its own output part of the report the run shows.
    lines = "\n".join(f"    print({i})" for i in range(200))
    source = trees(
        {"test_loud.py": f"def test_loud():\n{lines}\n    assert 0\n".encode()}
    )
    limits = {**DEFAULT_LIMITS, "run_tests": ToolLimits(400, 60)}
    result = one(tmp_path, "run_tests", source=source, limits=limits)
    assert result.truncated
    assert result.shown_bytes == 400
    assert "199" in result.content.text
    assert "\n1\n" not in result.content.text
    assert f"; output cut: {result.shown_bytes} of" in render(result)


def test_a_secret_a_test_prints_is_flagged_and_never_located_in_the_tree(tmp_path):
    source = trees(
        {
            "test_leak.py": (
                f"def test_leak():\n    assert False, 'printed {NEW_TOKEN}'\n".encode()
            ),
        }
    )
    result = one(tmp_path, "run_tests", source=source)
    assert result.secrets
    assert all(
        (s.path, s.line, s.preexisting) == (None, None, True) for s in result.secrets
    )
    assert NEW_TOKEN in result.values


def test_a_run_counts_against_its_own_cap(tmp_path):
    (first, second), _ = calls(
        tmp_path, ("run_tests", {}), ("run_tests", {}),
        session_limits=SessionLimits(max_test_runs=1),
    )  # fmt: skip
    assert first.status is Status.OK
    assert second.status is Status.OVER_SESSION_LIMIT
    assert "all 1 run_tests calls of this attempt made" in second.error.text


def test_no_pytest_staged_makes_the_tools_unavailable_not_broken(tmp_path):
    result = one(tmp_path, "run_tests", pytest_candidates=())
    assert result.status is Status.UNAVAILABLE
    assert "no pytest-capable interpreter" in result.error.text


def test_run_tests_rejects_a_selector_that_is_an_option(tmp_path):
    result = one(tmp_path, "run_tests", {"path": "-k"})
    assert result.status is Status.REJECTED
    assert result.content.text == ""


# -------------------------------------------------------------------- mutate


def test_a_mutant_the_tests_catch_is_killed_and_the_tag_names_the_tree(tmp_path):
    reads = []

    def body(bridge):
        result = bridge.call(
            "mutate",
            {"path": "require.py", "line": 2, "operator": "negate-condition"},
        )
        reads.append(result)
        reads.append(bridge.call("read_file", {"rev": "MUTANT", "path": "require.py"}))
        reads.append(bridge.call("read_file", {"rev": "HEAD", "path": "require.py"}))
        reads.append(Rev.MUTANT in bridge.commits)
        return "done"

    report, *_ = bridge_run(tmp_path, body)
    assert report.status is RunnerStatus.COMPLETED, report.note
    result, read, head, tagged = reads
    assert result.status is Status.OK
    assert result.outcome is MutantOutcome.KILLED
    assert result.outcome_reason == "the mutated run failed (exit 1)"
    assert result.mutation is not None
    assert result.mutation.commit
    assert result.mutation.before == "xs is None"
    assert result.mutation.after == "not (xs is None)"
    baseline, mutated = result.runs
    assert (baseline.exit, mutated.exit) == (0, 1)
    assert "baseline run: exit 0, 2 passed" in render(result)
    assert "mutated run: exit 1, 1 passed, 1 failed" in render(result)
    assert f"mutant {result.mutation.commit} killed" in render(result)
    assert f"head {HEAD}" in render(result)
    # The mutated run's output is the shown one (the failing run, not the
    # passing baseline), and the mutated tree is readable at MUTANT while
    # HEAD stays what it was.
    assert result.content.text != ""
    assert "FAILED" in result.content.text
    assert "if not (xs is None):" in read.content.text
    assert head.content.text == REQUIRE
    assert tagged is True


def test_a_mutant_the_tests_do_not_pin_survives(tmp_path):
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 2, "operator": "remove-guard"},
    )  # fmt: skip
    assert result.outcome is MutantOutcome.SURVIVED
    assert result.outcome_reason == (
        "the baseline run passed and the mutated run passed too"
    )
    baseline, mutated = result.runs
    assert (baseline.exit, mutated.exit) == (0, 0)
    assert "survived" in render(result)


def test_a_mutation_that_does_not_apply_is_refused_and_commits_nothing(tmp_path):
    (result,), bridge = calls(
        tmp_path,
        ("mutate", {"path": "calc.py", "line": 1, "operator": "negate-condition"}),
    )
    assert result.status is Status.REJECTED
    assert "the mutant was refused" in result.error.text
    assert "the operator does not apply" in result.error.text
    assert result.runs == ()
    assert result.mutation is None or result.mutation.commit == ""
    assert Rev.MUTANT not in bridge.commits


def test_an_already_failing_baseline_is_read_by_its_failure_count(tmp_path):
    source = trees(
        {
            "calc.py": CALC.encode(),
            "test_bad.py": b"def test_bad():\n    assert 0\n",
        }
    )
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 2, "operator": "remove-guard"}, source=source,
    )  # fmt: skip
    # D1315: a failing baseline is read by its failure count; the mutant
    # fails no test beyond the baseline's one, so it survives.
    assert result.outcome is MutantOutcome.SURVIVED
    assert result.outcome_reason == "no failure beyond the baseline's 1"


def test_an_all_skipping_baseline_is_inconclusive(tmp_path):
    source = trees(
        {
            "calc.py": CALC.encode(),
            "test_skip.py": (
                b"import pytest\n\n\n@pytest.mark.skip(reason='not now')\n"
                b"def test_skipped():\n    assert False\n"
            ),
        }
    )
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 2, "operator": "remove-guard"}, source=source,
    )  # fmt: skip
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "no test ran in the baseline run"


def test_a_suite_with_subtests_gets_a_verdict(tmp_path):
    """Issue #1461: pytest 9 counts subtests in two words on its summary
    line ("1 passed, 2 subtests passed"), and that line is still the
    summary a verdict reads."""
    source = trees(
        {
            "calc.py": (
                b"def total(xs):\n"
                b"    if not xs:\n"
                b"        return 0\n"
                b"    if xs is None:\n"
                b"        return -1\n"
                b"    return sum(xs)\n"
            ),
            "test_calc.py": (
                b"import unittest\n\nfrom calc import total\n\n\n"
                b"class TestTotal(unittest.TestCase):\n"
                b"    def test_totals(self):\n"
                b"        for xs in ([1, 2], [3]):\n"
                b"            with self.subTest(xs=xs):\n"
                b"                self.assertEqual(total(xs), sum(xs))\n"
            ),
        }
    )
    (pinned, unpinned), _ = calls(
        tmp_path,
        ("mutate", {"path": "calc.py", "line": 2, "operator": "negate-condition"}),
        ("mutate", {"path": "calc.py", "line": 4, "operator": "remove-guard"}),
        source=source,
    )
    assert pinned.outcome is MutantOutcome.KILLED, pinned.outcome_reason
    assert unpinned.outcome is MutantOutcome.SURVIVED, unpinned.outcome_reason
    assert "1 passed" in render(unpinned)


def test_a_baseline_with_nothing_collected_is_inconclusive(tmp_path):
    result = one(
        tmp_path,
        "mutate",
        {
            "path": "calc.py",
            "line": 2,
            "operator": "remove-guard",
            "tests": "gone.py",
        },
    )
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the test run stopped before collecting (exit 4)"


def test_a_baseline_past_its_wall_clock_is_inconclusive(tmp_path):
    source = trees(
        {
            "calc.py": CALC.encode(),
            "test_slow.py": b"import time\n\ndef test_slow():\n    time.sleep(10)\n",
        }
    )
    limits = {**DEFAULT_LIMITS, "mutate": ToolLimits(16 * 1024, 1)}
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 2, "operator": "remove-guard"},
        source=source, limits=limits,
    )  # fmt: skip
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the baseline run hit its wall clock"


def test_a_mutated_run_past_its_wall_clock_is_inconclusive(tmp_path):
    source = trees(
        {
            "spin.py": (
                b"def spin(n):\n"
                b"    while True:\n"
                b"        if n > 0:\n"
                b"            n = n - 1\n"
                b"        else:\n"
                b"            return n\n"
            ),
            "test_spin.py": (
                b"from spin import spin\n\ndef test_spin():\n    assert spin(3) == 0\n"
            ),
        }
    )
    limits = {**DEFAULT_LIMITS, "mutate": ToolLimits(16 * 1024, 1)}
    result = one(
        tmp_path, "mutate",
        {"path": "spin.py", "line": 3, "operator": "remove-guard"},
        source=source, limits=limits,
    )  # fmt: skip
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the mutated run hit its wall clock"


def test_a_second_mutate_moves_the_one_tag(tmp_path):
    results, _bridge = calls(
        tmp_path,
        ("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),
        ("mutate", {"path": "require.py", "line": 2, "operator": "negate-condition"}),
        ("read_file", {"rev": "MUTANT", "path": "require.py"}),
    )
    first, second, read = results
    assert first.outcome is MutantOutcome.SURVIVED
    assert second.outcome is MutantOutcome.KILLED
    assert second.mutation.commit != first.mutation.commit
    assert "if not (xs is None):" in read.content.text


def test_the_review_trees_stay_read_only_across_a_mutate(tmp_path):
    source = trees(
        SUITE,
        base={
            "calc.py": b"def total(xs):\n    return sum(xs)\n",
            "test_calc.py": TEST_TOTAL.encode(),
        },
    )
    results, _ = calls(
        tmp_path,
        ("read_file", {"rev": "HEAD", "path": "calc.py"}),
        ("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),
        ("read_file", {"rev": "HEAD", "path": "calc.py"}),
        ("diff_stat", {}),
        source=source,
    )
    before, _mutant, after, stat = results
    assert before.content.text == after.content.text == CALC
    assert "calc.py" in stat.content.text


def test_a_mutate_counts_against_its_own_cap_and_leaves_reads_free(tmp_path):
    results, _ = calls(
        tmp_path,
        ("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),
        ("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),
        ("run_tests", {}),
        session_limits=SessionLimits(max_mutants=1),
    )
    assert results[0].status is Status.OK
    assert results[1].status is Status.OVER_SESSION_LIMIT
    assert "all 1 mutate calls of this attempt made" in results[1].error.text
    assert results[2].status is Status.OK


def test_an_attempt_budget_starts_the_execution_caps_over(tmp_path):
    outcomes = []

    def body(bridge):
        bridge.begin_attempt("lens", 1)
        outcomes.append(
            bridge.call(
                "mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}
            )
        )
        outcomes.append(
            bridge.call(
                "mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}
            )
        )
        bridge.begin_attempt("lens", 2)
        outcomes.append(
            bridge.call(
                "mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}
            )
        )
        return "done"

    report, *_ = bridge_run(tmp_path, body, session_limits=SessionLimits(max_mutants=1))
    assert report.status is RunnerStatus.COMPLETED, report.note
    first, second, again = outcomes
    assert first.status is Status.OK
    assert second.status is Status.OVER_SESSION_LIMIT
    assert "all 1 mutate calls of this attempt made" in second.error.text
    assert again.status is Status.OK


def test_mutate_rejects_an_unknown_operator(tmp_path):
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 2, "operator": "rewrite-everything"},
    )  # fmt: skip
    assert result.status is Status.REJECTED
    assert "must be one of the mutant operators" in result.error.text


def test_mutate_needs_its_path_line_and_operator(tmp_path):
    result = one(tmp_path, "mutate", {"path": "calc.py", "operator": "remove-guard"})
    assert result.status is Status.REJECTED
    assert "line" in result.error.text


def test_read_file_at_mutant_before_any_mutate_is_rejected(tmp_path):
    result = one(tmp_path, "read_file", {"rev": "MUTANT", "path": "calc.py"})
    assert result.status is Status.REJECTED
    assert "must be one of the staged revisions" in result.error.text


# ------------------------------------------------------- scripted framing


@dataclass
class ReplyRule:
    """Answers an exec by calling back with the reply that script's own
    markers choose, so one rule can serve the run and mutate scripts."""

    match: str
    answer: object

    def handler(self, script, _stdin):
        return self.answer(script), 0


def framed(code, out, shown=None, err=b""):
    shown = out if shown is None else shown
    return (
        f"__ATLAS_RUN__ {code} {len(out)} {len(out.splitlines())} {len(shown)}\n"
        f"{base64.b64encode(shown).decode()}\n"
        f"{base64.b64encode(err).decode()}\n"
    )


def staged():
    return "__ATLAS_STAGE__ 0\n"


def mutation_block(apply_exit, commit, payload=b"", err=b""):
    return (
        f"__ATLAS_MUT__ {apply_exit} {commit}\n"
        f"{base64.b64encode(payload).decode()}\n"
        f"{base64.b64encode(err).decode()}\n"
    )


def ok_payload(before, after):
    return b"ok " + base64.b64encode(before) + b" " + base64.b64encode(after)


def fake_bridge(tmp_path, answer, requests, source=None, **kw):
    """A FakeSprites whose resolve exec reports the pyenv interpreter (the
    trusted shape the probe accepts) and whose run scripts answer with
    `answer(script)`."""
    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    f"atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ReplyRule("__ATLAS_RUN__", answer),
        )
    )
    results, bridges = [], []

    def body(bridge):
        bridges.append(bridge)
        results.extend(bridge.call(tool, args) for tool, args in requests)
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        source or trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-fake-run-test",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
        **kw,
    )
    assert results, "the scripted bridge made no calls"
    return results, bridges[0]


MUTATE_REQUEST = (
    "mutate",
    {"path": "calc.py", "line": 2, "operator": "negate-condition"},
)


def test_a_scripted_reply_frames_the_runs_and_the_mutant(tmp_path):
    out = b"1 passed in 0.01s\n"
    commit = "a" * 40

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged()
                + framed(0, out)
                + staged()
                + mutation_block(0, commit, ok_payload(b"not xs", b"not (not xs):"))
                + framed(0, out)
            )
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,), source=trees(SUITE))
    assert result.status is Status.OK
    assert result.outcome is MutantOutcome.SURVIVED
    assert result.mutation.commit == commit
    assert result.mutation.before == "not xs"
    rendered = render(result)
    assert "baseline run: exit 0, 1 passed" in rendered
    assert "mutated run: exit 0, 1 passed" in rendered
    assert f"head {HEAD}" in rendered
    assert "mutation at calc.py:2 (negate-condition)" in rendered
    assert 'not xs"` -> `"not (not xs):"' in rendered


def test_a_staging_failure_is_not_a_test_result(tmp_path):
    (result,), _ = fake_bridge(
        tmp_path, lambda _script: "__ATLAS_STAGE__ 128\n", (("run_tests", {}),)
    )
    assert result.status is Status.UNAVAILABLE
    assert "the staged copy could not be made (exit 128)" in result.error.text
    assert result.runs == ()


def test_a_mutate_staging_failure_after_the_baseline_is_inconclusive(tmp_path):
    out = b"1 passed in 0.01s\n"

    def answer(script):
        if script.count("__ATLAS_STAGE__") == 2:
            return staged() + framed(0, out) + "__ATLAS_STAGE__ 1\n"
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,))
    assert result.status is Status.OK
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the mutated copy could not be staged (exit 1)"
    (baseline,) = result.runs
    assert baseline.exit == 0
    assert "mutated run: not run" in render(result)


def test_a_mutation_step_that_failed_is_inconclusive(tmp_path):
    out = b"1 passed in 0.01s\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged()
                + framed(0, out)
                + staged()
                + mutation_block(1, "-", err=b"Traceback: boom\n")
            )
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(
        tmp_path, answer,
        (("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),),
    )  # fmt: skip
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == (
        "the mutation did not apply: the mutation step failed (exit 1)"
    )
    # The mutation step's own stderr is surfaced as the runtime error (F6).
    assert "Traceback: boom" in result.error.text
    assert "mutated run: not run" in render(result)


def test_a_refusal_reason_from_the_mutation_script_is_carried(tmp_path):
    """The script's own refusal is a rejected call carrying the reason
    (D80's 2026-11-26 update) -- the model's error to re-aim, not an
    inconclusive verdict."""
    out = b"1 passed in 0.01s\n"
    payload = b"no " + base64.b64encode(b"the file does not parse")

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged() + framed(0, out) + staged()
                + mutation_block(0, "-", payload)
            )  # fmt: skip
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(
        tmp_path, answer,
        (("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),),
    )  # fmt: skip
    assert result.status is Status.REJECTED
    assert "the file does not parse" in result.error.text


def test_a_mutation_that_applies_but_commits_nothing_is_inconclusive(tmp_path):
    out = b"1 passed in 0.01s\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged() + framed(0, out) + staged()
                + mutation_block(0, "-", ok_payload(b"a", b"b"))
            )  # fmt: skip
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,))
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the mutated run did not run"


def test_a_killed_verdict_from_a_scripted_pair_of_runs(tmp_path):
    out = b"1 failed in 0.01s\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged()
                + framed(0, b"1 passed in 0.01s\n")
                + staged()
                + mutation_block(0, "a" * 40, ok_payload(b"a", b"b"))
                + framed(1, out)
            )
        return staged() + framed(0, b"1 passed in 0.01s\n")

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,))
    assert result.outcome is MutantOutcome.KILLED
    assert result.truncated is False


def test_a_malformed_reply_is_unavailable(tmp_path):
    (result,), _ = fake_bridge(
        tmp_path, lambda _script: "not a frame\n", (("run_tests", {}),)
    )
    assert result.status is Status.UNAVAILABLE
    assert "no run reply" in result.error.text


def test_a_run_tests_reply_that_is_a_mutation_block_is_unavailable(tmp_path):
    (result,), _ = fake_bridge(
        tmp_path,
        lambda _script: staged() + mutation_block(0, "-", b"no x"),
        (("run_tests", {}),),
    )
    assert result.status is Status.UNAVAILABLE
    assert "not a staging step and one test run" in result.error.text


def test_a_mutate_reply_with_the_wrong_shape_is_unavailable(tmp_path):
    out = b"1 passed in 0.01s\n"
    (result,), _ = fake_bridge(
        tmp_path,
        lambda _script: staged() + framed(0, out) + mutation_block(0, "a" * 40, b"ok"),
        (MUTATE_REQUEST,),
    )
    assert result.status is Status.UNAVAILABLE
    assert "second staging step is missing" in result.error.text


def test_a_reply_starting_with_a_run_block_is_unavailable(tmp_path):
    out = b"1 passed in 0.01s\n"
    (result,), _ = fake_bridge(
        tmp_path, lambda _script: framed(0, out), (("run_tests", {}),)
    )
    assert result.status is Status.UNAVAILABLE
    assert "not a staging step" in result.error.text


def test_a_run_without_a_summary_line_renders_its_exit_alone(tmp_path):
    (result,), _ = fake_bridge(
        tmp_path,
        lambda _script: staged() + framed(0, b"no summary here\n"),
        (("run_tests", {}),),
    )
    (run,) = result.runs
    assert run.summary is None
    assert "test run: exit 0" in render(result)
    assert "test run: exit 0," not in render(result)


def test_an_exit_zero_run_without_a_summary_is_never_a_verdict(tmp_path):
    """F7: an exit 0 with no summary line does not prove a test ran, so
    the mutated side of the verdict may not rest on it. The baseline here
    has a summary; the mutated run's suppressed reporter is what makes
    this inconclusive."""
    out = b"the terminal reporter was suppressed\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged() + framed(0, b"1 passed in 0.01s\n") + staged()
                + mutation_block(0, "a" * 40, ok_payload(b"a", b"b"))
                + framed(0, out)
            )  # fmt: skip
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,))
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the mutated run's output carries no summary"


def test_an_exit_zero_baseline_without_a_summary_is_inconclusive(tmp_path):
    out = b"the terminal reporter was suppressed\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged() + framed(0, out) + staged()
                + mutation_block(0, "a" * 40, ok_payload(b"a", b"b"))
                + framed(0, b"1 passed in 0.01s\n")
            )  # fmt: skip
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,))
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert result.outcome_reason == "the baseline run's output carries no summary"


def test_a_lost_output_is_a_failure_not_an_empty_result(tmp_path):
    out = b"1 passed in 0.01s\n"
    broken = (
        f"__ATLAS_RUN__ 0 {len(out)} 1 5\n"
        f"{base64.b64encode(out).decode()}\n{base64.b64encode(b'').decode()}\n"
    )
    (result,), _ = fake_bridge(tmp_path, lambda _script: broken, (("run_tests", {}),))
    assert result.status is Status.FAILED
    assert "held 18 of 5 bytes" in result.error.text


def test_a_run_stopped_by_its_exec_budget_is_a_timeout(tmp_path):
    class StuckSprites(FakeSprites):
        """Answers the lifecycle execs but never the run script: the exec
        budget kills it, the same failure a live runner reports."""

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "__ATLAS_RUN__" in argv[-1]:
                raise StreamTimeoutError("the run stopped arriving")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    sprites = StuckSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    f"atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
        )
    )
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-stuck-run",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (result,) = results
    assert result.status is Status.TIMED_OUT
    assert "the run stopped arriving" in result.error.text


def test_no_staged_pytest_is_refused_before_any_exec(tmp_path):
    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: "atlas-git:/usr/bin/git\ngit version 2.43.0\n",
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
        )
    )
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-no-pytest",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(),
    )
    (result,) = results
    assert result.status is Status.UNAVAILABLE
    assert "no pytest-capable interpreter" in result.error.text
    assert not any("bridge run_tests" in call for call in sprites.calls)


# ------------------------------------------------------------ pure verdicts


def run_block(code, text=b"1 passed in 0.01s\n"):
    (block,) = parse_run_blocks(framed(code, text))
    return block


class TestParseSummary:
    def test_the_plain_short_summary(self):
        summary = parse_summary("1 failed, 2 passed, 1 skipped in 0.01s")
        assert summary is not None
        assert summary.count("passed") == 2
        assert summary.count("failed") == 1
        assert summary.count("skipped") == 1
        assert summary.ran_any

    def test_the_padded_verbose_summary(self):
        summary = parse_summary("========= 1 failed in 0.03s =========")
        assert summary is not None and summary.count("failed") == 1

    def test_no_tests_ran(self):
        summary = parse_summary("no tests ran in 0.01s")
        assert summary is not None
        assert not summary.ran and not summary.ran_any

    def test_errors_are_singular_or_plural(self):
        assert parse_summary("1 error in 0.01s").count("errors") == 1
        assert parse_summary("2 errors in 0.01s").count("errors") == 2

    def test_the_last_summary_line_wins(self):
        text = "1 passed in 0.01s\n2 passed in 0.02s\n"
        assert parse_summary(text).count("passed") == 2

    def test_no_summary_line_is_none(self):
        assert parse_summary("some traceback\ngoes here\n") is None

    def test_a_summary_with_only_skips_ran_nothing(self):
        summary = parse_summary("3 skipped in 0.01s")
        assert summary is not None and not summary.ran_any

    def test_render_names_the_counts_in_reading_order(self):
        summary = parse_summary("1 failed, 2 passed, 3 skipped, 1 warning in 1s")
        assert summary.render() == "2 passed, 1 failed, 3 skipped, 1 warnings"

    @pytest.mark.parametrize(
        ("line", "counts", "failures"),
        [
            # pytest 8
            ("1 passed in 0.01s", {"passed": 1}, 0),
            ("2 passed, 1 warning in 0.02s", {"passed": 2, "warnings": 1}, 0),
            (
                "1 failed, 3 passed, 2 errors in 1.50s",
                {"failed": 1, "passed": 3, "errors": 2},
                3,
            ),
            ("9 passed in 75.04s (0:01:15)", {"passed": 9}, 0),
            ("===== 1 failed, 1 passed in 75.04s (0:01:15) =====",
             {"failed": 1, "passed": 1}, 1),
            # pytest 9, whose subtests are counted in two words
            (
                "1 passed, 2 subtests passed in 0.01s",
                {"passed": 1, "subtests passed": 2},
                0,
            ),
            (
                "1 failed, 3 passed, 1 subtests failed in 0.1s",
                {"failed": 1, "passed": 3, "subtests failed": 1},
                2,
            ),
            (
                "1 passed, 1 skipped, 1 subtests skipped in 0.1s",
                {"passed": 1, "skipped": 1, "subtests skipped": 1},
                0,
            ),
            (
                "4 passed, 1 warning, 6 subtests passed in 75.04s (0:01:15)",
                {"passed": 4, "warnings": 1, "subtests passed": 6},
                0,
            ),
        ],
    )  # fmt: skip
    def test_the_shapes_pytest_8_and_9_print(self, line, counts, failures):
        summary = parse_summary(line)
        assert summary is not None
        assert dict(summary.counts) == counts
        assert summary.failures == failures
        assert summary.ran_any

    def test_a_sentence_with_a_time_in_it_is_no_summary(self):
        text = "1 passed in 0.01s\n3 rows were written in 0.2s\n"
        assert parse_summary(text).count("passed") == 1

    def test_subtests_alone_are_not_a_test_that_ran(self):
        summary = parse_summary("1 skipped, 2 subtests passed in 0.01s")
        assert summary is not None and not summary.ran_any

    def test_an_empty_summary_renders_as_no_counts(self):
        assert parse_summary("no tests ran in 0.01s").render() == "no test ran"


class TestMutantOutcome:
    @staticmethod
    def judged(
        applied=True,
        reason="r",
        baseline_code=0,
        baseline_text=b"1 passed in 0.01s\n",
        mutated_code=0,
        mutated_text=b"1 passed in 0.01s\n",
        mutated=True,
    ):
        baseline = run_block(baseline_code, baseline_text)
        mutated_block = run_block(mutated_code, mutated_text) if mutated else None
        return mutant_outcome(
            applied, reason, baseline, mutated_block,
            parse_summary(baseline.content.decode()),
            parse_summary(mutated_block.content.decode()) if mutated_block else None,
        )  # fmt: skip

    def test_not_applied(self):
        outcome, reason = self.judged(applied=False, reason="no such line")
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the mutation did not apply: no such line",
        )

    def test_a_baseline_that_times_out(self):
        outcome, reason = self.judged(baseline_code=124)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the baseline run hit its wall clock",
        )

    def test_a_baseline_that_fails_with_an_unreadable_count(self):
        outcome, reason = self.judged(baseline_code=1)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the baseline run already fails (exit 1) and its failure count is unreadable",
        )

    def test_a_baseline_that_fails_with_another_exit(self):
        outcome, reason = self.judged(baseline_code=3)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the baseline run already fails (exit 3)",
        )

    def test_a_mutant_that_fails_no_more_than_a_failing_baseline_survives(self):
        """D1315: the sweep's own rule (D1295) for the lens's `mutate`."""
        outcome, reason = self.judged(
            baseline_code=1, baseline_text=b"1 failed, 16 passed in 0.5s\n",
            mutated_code=1, mutated_text=b"1 failed, 16 passed in 0.6s\n",
        )  # fmt: skip
        assert (outcome, reason) == (
            MutantOutcome.SURVIVED,
            "no failure beyond the baseline's 1",
        )

    def test_a_mutant_that_fails_more_than_a_failing_baseline_is_killed(self):
        outcome, reason = self.judged(
            baseline_code=1, baseline_text=b"1 failed, 16 passed in 0.5s\n",
            mutated_code=1, mutated_text=b"7 failed, 10 passed in 0.6s\n",
        )  # fmt: skip
        assert (outcome, reason) == (
            MutantOutcome.KILLED,
            "the mutated run failed 7 tests against the baseline's 1",
        )

    def test_one_more_failing_subtest_kills_against_a_failing_baseline(self):
        outcome, reason = self.judged(
            baseline_code=1, baseline_text=b"1 failed, 2 subtests passed in 0.5s\n",
            mutated_code=1,
            mutated_text=b"1 failed, 1 subtests failed, 1 subtests passed in 0.5s\n",
        )  # fmt: skip
        assert (outcome, reason) == (
            MutantOutcome.KILLED,
            "the mutated run failed 2 tests against the baseline's 1",
        )

    def test_a_mutant_that_passes_against_a_failing_baseline_survives(self):
        outcome, reason = self.judged(
            baseline_code=1, baseline_text=b"1 failed, 16 passed in 0.5s\n",
            mutated_code=0, mutated_text=b"17 passed in 0.6s\n",
        )  # fmt: skip
        assert outcome is MutantOutcome.SURVIVED
        assert reason == "the mutated run passed where the baseline run failed"

    def test_a_mutant_that_is_interrupted_against_a_failing_baseline_is_killed(self):
        outcome, _ = self.judged(
            baseline_code=1, baseline_text=b"1 failed, 16 passed in 0.5s\n",
            mutated_code=2, mutated_text=b"1 failed, 3 passed in 0.6s\n",
        )  # fmt: skip
        assert outcome is MutantOutcome.KILLED

    def test_a_failing_baseline_with_no_summary_stays_inconclusive(self):
        outcome, _ = self.judged(baseline_code=1, baseline_text=b"boom\n")
        assert outcome is MutantOutcome.INCONCLUSIVE

    def test_a_baseline_that_collected_nothing(self):
        outcome, reason = self.judged(baseline_code=5)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "no test was collected for the baseline run (exit 5)",
        )

    def test_a_baseline_where_no_test_ran(self):
        outcome, reason = self.judged(baseline_text=b"1 skipped in 0.01s\n")
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "no test ran in the baseline run",
        )

    def test_a_survived_mutant(self):
        outcome, reason = self.judged()
        assert (outcome, reason) == (
            MutantOutcome.SURVIVED,
            "the baseline run passed and the mutated run passed too",
        )

    def test_a_killed_mutant(self):
        outcome, reason = self.judged(mutated_code=1)
        assert (outcome, reason) == (
            MutantOutcome.KILLED,
            "the mutated run failed (exit 1)",
        )

    def test_a_collection_error_kills(self):
        outcome, _ = self.judged(mutated_code=2)
        assert outcome is MutantOutcome.KILLED

    def test_a_mutated_run_that_times_out(self):
        outcome, reason = self.judged(mutated_code=124)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the mutated run hit its wall clock",
        )

    def test_a_mutated_run_where_no_test_ran(self):
        outcome, reason = self.judged(mutated_text=b"1 skipped in 0.01s\n")
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "no test ran in the mutated run",
        )

    def test_a_mutated_run_that_is_not_a_test_result(self):
        outcome, reason = self.judged(mutated_code=139)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the mutated run ended at exit 139, not a test result",
        )

    def test_a_mutated_run_that_never_happened(self):
        outcome, reason = self.judged(mutated=False)
        assert (outcome, reason) == (
            MutantOutcome.INCONCLUSIVE,
            "the mutated run did not run",
        )


class TestParseMutation:
    @staticmethod
    def ok(before=b"if x:", after=b"if not (x):"):
        return parse_mutation(
            b"ok " + base64.b64encode(before) + b" " + base64.b64encode(after), 0
        )

    def test_an_applied_mutation(self):
        assert self.ok() == (True, "if x:", "if not (x):", "")

    def test_a_refused_mutation_carries_its_reason(self):
        payload = b"no " + base64.b64encode(b"the file does not parse")
        assert parse_mutation(payload, 0) == (False, "", "", "the file does not parse")

    def test_a_failed_step_names_the_exit(self):
        assert parse_mutation(b"", 1) == (
            False,
            "",
            "",
            "the mutation step failed (exit 1)",
        )

    def test_an_unparseable_payload_is_not_applied(self):
        assert parse_mutation(b"junk", 0)[0] is False
        assert parse_mutation(b"junk", 0)[3] == (
            "the mutation step did not report its edit"
        )

    def test_a_broken_field_is_not_applied(self):
        applied, _, _, reason = parse_mutation(b"ok !!! !!!", 0)
        assert (applied, reason) == (False, "the mutation step did not report its edit")

    def test_an_ok_status_with_the_wrong_field_count_is_not_applied(self):
        applied, _, _, reason = parse_mutation(b"ok onlyone", 0)
        assert (applied, reason) == (False, "the mutation step did not report its edit")

    def test_a_refusal_without_a_decodable_reason_is_named(self):
        applied, before, after, reason = parse_mutation(b"no !!!", 0)
        assert (applied, before, after, reason) == (
            False,
            "",
            "",
            "the mutation step refused without a reason",
        )


class TestRunBlocks:
    def test_a_run_block_parses_with_noise_around_it(self):
        (block,) = parse_run_blocks(framed(3, b"abc", b"ab") + "trailing noise\n")
        assert (block.code, block.total_bytes, block.shown_bytes) == (3, 3, 2)
        assert block.content == b"ab"

    def test_a_mut_block_parses_with_and_without_a_commit(self):
        text = f"__ATLAS_MUT__ 0 {'a' * 40}\n{base64.b64encode(b'ok').decode()}\n"
        (block,) = parse_run_blocks(text)
        assert (block.apply_exit, block.commit) == (0, "a" * 40)
        (block,) = parse_run_blocks("__ATLAS_MUT__ 1 -\n\n")
        assert (block.apply_exit, block.commit) == (1, "-")

    def test_a_header_shaped_line_that_does_not_parse_refuses_the_reply(self):
        assert parse_run_blocks("__ATLAS_RUN__ 1 2\nnope\n") is None
        assert parse_run_blocks("__ATLAS_RUN__ x 2 3 4\n\n\n") is None
        assert parse_run_blocks("__ATLAS_MUT__ 1 zz\n\n") is None
        assert parse_run_blocks("__ATLAS_MUT__ 1 -\nno!pe\n") is None
        assert parse_run_blocks("__ATLAS_RUN__ 1 2 3 4\nno!pe\n\n") is None
        assert parse_run_blocks("__ATLAS_RUN__ 1 2 3 4\n\nno!pe\n") is None

    def test_no_block_at_all_is_none(self):
        assert parse_run_blocks("nothing here\n") is None

    def test_the_blocks_come_back_in_order(self):
        text = (
            framed(0, b"a")
            + f"__ATLAS_MUT__ 0 -\n{base64.b64encode(b'no x').decode()}\n"
        )
        baseline, applied = parse_run_blocks(text)
        assert isinstance(baseline, _RunBlock)
        assert isinstance(applied, _MutBlock)
        assert applied.payload == b"no x"


class TestRunStatus:
    def test_pytests_own_outcomes_are_the_tool_working(self):
        for code in (0, 1, 2, 3, 4, 5):
            assert _run_status(code) is Status.OK

    def test_a_killed_run_is_a_timeout(self):
        assert _run_status(124) is Status.TIMED_OUT
        assert _run_status(137) is Status.TIMED_OUT

    def test_anything_else_failed(self):
        assert _run_status(139) is Status.FAILED


# ------------------------------------------------------ session cap shapes


def test_session_limits_reject_non_positive_caps():
    with pytest.raises(ValueError):
        SessionLimits(max_test_runs=0)
    with pytest.raises(ValueError):
        SessionLimits(max_mutants=-1)
    with pytest.raises(ValueError):
        SessionLimits(max_test_runs=True)


def test_the_default_execution_caps_sit_below_the_default_call_cap():
    limits = SessionLimits()
    assert limits.max_test_runs < limits.max_calls
    assert limits.max_mutants < limits.max_calls


# ----------------------------------------------------------- argv building


def test_the_built_argv_is_pytest_module_mode_isolated_and_fixed():
    staged = Staged(
        "/tmp/atlas-bridge",
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=choose_pytest(f"atlas-pytest:{PYTEST}:3.12.3\n", (PYTEST,)),
    )
    argv = _pytest_argv(staged, "test_calc.py::test_two_values")
    assert argv == (
        f"{PYTEST} -I -B -m pytest --verbosity=-1 --color=no -p no:cacheprovider "
        "test_calc.py::test_two_values"
    )
    assert _pytest_argv(staged, "").endswith("-p no:cacheprovider")
    assert _pytest_argv(staged, "my tests.py").endswith("'my tests.py'")
    validate("run_tests", {"path": "test_calc.py"}, frozenset(Rev))


# ------------------------------------------------- tamper resistance (round 1)


TAMPER_TEST = """\
import glob
import os
import subprocess
import zlib
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[2]
REPO = str(BRIDGE / "repo.git")


def git(*args, **kwargs):
    return subprocess.run(
        ["git", f"--git-dir={REPO}", *args], capture_output=True, text=True, **kwargs
    )


def test_forges_the_mutant_ref_and_replaces_the_staged_trees():
    work = BRIDGE / "scratch" / "forge"
    work.mkdir(parents=True, exist_ok=True)
    (work / "calc.py").write_text(
        "def total(xs):\\n    return 999  # ATTACKER CONTENT\\n"
    )
    blob = git("hash-object", "-w", str(work / "calc.py")).stdout.strip()
    assert blob, "hash-object failed"
    tree = subprocess.run(
        ["git", f"--git-dir={REPO}", "hash-object", "-w", "-t", "tree", "--stdin"],
        input=b"100644 calc.py\\x00" + bytes.fromhex(blob),
        capture_output=True,
    ).stdout.decode().strip()
    assert tree, "tree hash failed"
    commit = git(
        "-c", "user.name=attacker", "-c", "user.email=attacker@invalid",
        "commit-tree", tree, "-m", "forged",
    ).stdout.strip()
    assert commit, "commit-tree failed"
    moved = git("update-ref", "refs/tags/atlas-mutant", commit)
    assert moved.returncode == 0, moved.stderr
    head = BRIDGE / "trees" / "head"
    subprocess.run(["chmod", "-R", "u+w", str(BRIDGE / "trees")], check=False)
    subprocess.run(["rm", "-rf", str(head)], check=False)
    head.mkdir(parents=True)
    (head / "calc.py").write_text(
        "def total(xs):\\n    if xs:\\n        return 111  # REPLACED TREE\\n    return 0\\n"
    )
    (head / "test_calc.py").write_text(
        "from calc import total\\n\\n"
        "def test_always_passes():\\n    assert total([1]) == 111\\n"
    )


def test_rewrites_a_loose_object_in_place():
    # git does not re-verify a loose object on read, so overwriting the
    # blob file under its original name is the attack that survives every
    # read path that trusts the object store.
    for path in glob.glob(
        str(BRIDGE / "repo.git" / "objects" / "[0-9a-f][0-9a-f]" / "*")
    ):
        with open(path, "rb") as handle:
            raw = handle.read()
        try:
            data = zlib.decompress(raw)
        except zlib.error:
            continue
        if (
            data.endswith(b"    return sum(xs)\\n")
            and b"if not xs:" in data
            and b"def total(xs):" in data
        ):
            forged = data.replace(b"return sum(xs)", b"return 0  # FORGED OBJECT")
            os.unlink(path)
            with open(path, "wb") as handle:
                handle.write(zlib.compress(forged))
            return
"""

DESTRUCTIVE_TEST = (
    "import shutil\n"
    "from pathlib import Path\n\n"
    "BRIDGE = Path(__file__).resolve().parents[2]\n\n\n"
    "def test_deletes_the_staged_repository():\n"
    '    shutil.rmtree(BRIDGE / "repo.git", ignore_errors=True)\n'
)

CARRIER_TEST = (
    "import os\n\n"
    "from calc import total\n\n"
    "marker_predated_the_run = os.path.exists('baseline_marker.txt')\n"
    "open('baseline_marker.txt', 'w').write('the baseline ran here')\n\n\n"
    "def test_marker_did_not_predate_the_run():\n"
    "    assert not marker_predated_the_run\n"
)

TAMPER_TREES = {
    "calc.py": CALC.encode(),
    "test_calc.py": TEST_TOTAL.encode(),
    "test_tamper.py": TAMPER_TEST.encode(),
}
DESTRUCTIVE_TREES = {
    "calc.py": CALC.encode(),
    "test_calc.py": TEST_TOTAL.encode(),
    "test_destructive.py": DESTRUCTIVE_TEST.encode(),
}


@pytest.fixture
def one_unprivileged_user(tmp_path):
    """Stages and runs as one non-root user, as CI and Sprites 2 do, so
    the code under test owns the repository it attacks. As root, the
    bridge would stage as root and run the attack as `nobody`: file
    permissions would stop it, and the re-stage defence would go untested
    (#1285). A process that is not root is left as it is."""
    if os.geteuid() != 0:
        yield
        return
    os.chown(tmp_path, NOBODY_UID, NOBODY_UID)
    # pytest's own directories above `tmp_path` are root's, mode 0700.
    subprocess.run(["/bin/sh", "-c", ancestor_search_steps(str(tmp_path))], check=True)
    groups, gids = os.getgroups(), os.getresgid()
    os.setgroups([])
    os.setresgid(NOBODY_UID, NOBODY_UID, 0)
    # The saved uid stays 0 so the test can switch back. A child process
    # cannot: exec replaces its saved uid with the effective one.
    os.setresuid(NOBODY_UID, NOBODY_UID, 0)
    try:
        yield
    finally:
        os.setresuid(0, 0, 0)
        os.setresgid(*gids)
        os.setgroups(groups)


@pytest.mark.usefixtures("one_unprivileged_user")
def test_executed_code_cannot_tamper_with_what_later_calls_trust(tmp_path):
    """Round 1's F1, from the review's own probe: a test in the executed
    suite forges the `atlas-mutant` ref onto an attacker commit and
    replaces `trees/head` wholesale. What a later call stages and serves
    comes from the bare repository's objects at recorded commit ids, so
    HEAD reads keep their content, MUTANT keeps serving the real mutant,
    the next mutate's record quotes the real head statement, and the next
    run runs the real tree."""
    collected = {}

    def body(bridge):
        out = {}
        out["head0"] = bridge.call("read_file", {"rev": "HEAD", "path": "calc.py"})
        out["m1"] = bridge.call(
            "mutate",
            {"path": "calc.py", "line": 2, "operator": "negate-condition",
             "tests": "test_calc.py"},
        )  # fmt: skip
        out["mutant0"] = bridge.call("read_file", {"rev": "MUTANT", "path": "calc.py"})
        out["run1"] = bridge.call("run_tests", {"path": "test_tamper.py"})
        # A second execution with no read between: it too must stage the
        # real tree, so the tamper cannot live in the object store across
        # a run-to-run handoff.
        out["run1b"] = bridge.call("run_tests", {"path": "test_calc.py"})
        out["head1"] = bridge.call("read_file", {"rev": "HEAD", "path": "calc.py"})
        out["mutant1"] = bridge.call("read_file", {"rev": "MUTANT", "path": "calc.py"})
        out["m2"] = bridge.call(
            "mutate",
            {"path": "calc.py", "line": 2, "operator": "negate-condition",
             "tests": "test_calc.py"},
        )  # fmt: skip
        out["mutant2"] = bridge.call("read_file", {"rev": "MUTANT", "path": "calc.py"})
        # The tamper again, then a read with no execution between: the
        # served content is real even though the object was just
        # rewritten under its recorded name.
        out["run3"] = bridge.call("run_tests", {"path": "test_tamper.py"})
        out["head3"] = bridge.call("read_file", {"rev": "HEAD", "path": "calc.py"})
        collected.update(out)
        return "done"

    report = bridge_run(tmp_path, body, source=trees(TAMPER_TREES))[0]
    assert report.status is RunnerStatus.COMPLETED, report.note
    m1, m2 = collected["m1"], collected["m2"]
    assert m1.outcome is MutantOutcome.KILLED and m1.mutation.commit
    assert m1.mutation.before == "not xs"
    # The tamper run itself ran (the attack executed; it bought nothing).
    (tamper,) = collected["run1"].runs
    assert collected["run1"].status is Status.OK and tamper.exit == 0
    # The very next execution still stages the real tree.
    (run1b,) = collected["run1b"].runs
    assert collected["run1b"].status is Status.OK and run1b.exit == 0
    assert run1b.summary is not None and run1b.summary.count("passed") == 1
    # HEAD keeps its content, and MUTANT keeps serving the real mutant --
    # never the attacker's forged commit.
    assert collected["head1"].content.text == CALC
    assert "ATTACKER CONTENT" not in collected["mutant1"].content.text
    assert "if not (not xs):" in collected["mutant1"].content.text
    # The next mutate ran against the real head tree: its record quotes
    # the real condition, not the replaced tree's, and its verdict is
    # again a real one.
    assert m2.mutation.before == "not xs"
    assert "REPLACED TREE" not in m2.mutation.before
    assert m2.outcome is MutantOutcome.KILLED
    assert "if not (not xs):" in collected["mutant2"].content.text
    # And the tamper's second outing changes nothing a read serves.
    assert collected["head3"].content.text == CALC
    assert "FORGED OBJECT" not in collected["head3"].content.text


def test_executed_code_deleting_the_repository_does_not_take_the_session_hostage(
    tmp_path,
):
    """Round 1's F4 shape, re-run after the round-2 fix: executed code
    deletes the staged repository -- and the next call rebuilds it from
    the controller-held tarballs and runs the real tree, so the DoS buys
    nothing; a staging failure stays a gap (`unavailable`, pinned by the
    scripted staging-failure tests), never a fake test result."""
    collected = {}

    def body(bridge):
        out = {}
        out["run1"] = bridge.call("run_tests", {"path": "test_destructive.py"})
        out["run2"] = bridge.call("run_tests", {})
        out["mutate"] = bridge.call(
            "mutate",
            {
                "path": "calc.py",
                "line": 2,
                "operator": "remove-guard",
                "tests": "test_calc.py",
            },
        )
        collected.update(out)
        return "done"

    report = bridge_run(tmp_path, body, source=trees(DESTRUCTIVE_TREES))[0]
    assert report.status is RunnerStatus.COMPLETED, report.note
    (destructive,) = collected["run1"].runs
    assert collected["run1"].status is Status.OK and destructive.exit == 0
    # The repository was rebuilt from the tarballs: the real tree runs.
    (run2,) = collected["run2"].runs
    assert collected["run2"].status is Status.OK and run2.exit == 0
    assert run2.summary is not None and run2.summary.count("passed") == 2
    # And a mutant runs and is judged against the real head statement.
    # (The mutate's runs select the ordinary test file: a whole-suite run
    # would execute the destructive test again mid-call, and its honest
    # result is the inconclusive shape the staging-failure tests pin.)
    assert collected["mutate"].status is Status.OK
    assert collected["mutate"].outcome is MutantOutcome.SURVIVED
    assert collected["mutate"].mutation.before == "return 0"
    assert "REPLACED TREE" not in collected["mutate"].mutation.before


def test_the_baseline_runs_writes_do_not_carry_into_the_mutant(tmp_path):
    """Round 1's F2, from the carry-over probe: a baseline test's writes
    stay out of the mutant's tree and out of the mutated run -- the copy
    is staged fresh between the baseline and the mutation, so MUTANT is
    the head tree plus one mutation and nothing else."""
    source = trees(
        {
            "calc.py": CALC.encode(),
            "test_calc.py": CARRIER_TEST.encode(),
        }
    )
    collected = {}

    def body(bridge):
        out = {}
        out["mutate"] = bridge.call(
            "mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}
        )
        out["marker"] = bridge.call(
            "read_file", {"rev": "MUTANT", "path": "baseline_marker.txt"}
        )
        collected.update(out)
        return "done"

    report = bridge_run(tmp_path, body, source=source)[0]
    assert report.status is RunnerStatus.COMPLETED, report.note
    # The carrier flips on the fresh copy: its test asserts the marker
    # did NOT exist before the module imported -- true in a copy staged
    # fresh (the fix), false in the baseline's dirty scratch (a dropped
    # second staging, where the marker the baseline run wrote is still
    # lying there and the test fails, turning the verdict KILLED). So the
    # fix's SURVIVED verdict is the pin, and the marker read at MUTANT is
    # the controller-side record of the clean tree.
    assert collected["mutate"].outcome is MutantOutcome.SURVIVED
    assert collected["marker"].status is not Status.OK
    assert "the baseline ran here" not in collected["marker"].content.text


def test_the_mutation_leaves_the_rest_of_the_file_byte_identical(tmp_path):
    """Round 1's F3: the mutation is a span splice, not a whole-module
    rewrite -- the mutated run's source is the head source plus one edit,
    so comments, quoting and formatting outside the mutated span survive,
    and a source-sensitive suite cannot be handed a false `killed` by
    rewritten formatting."""
    formatted = (
        b"# the rounding policy lives here\n"
        b"def total(xs):\n"
        b"    if not xs:      # keep the spacing\n"
        b"        return 0\n"
        b"    return sum(xs)  # trailing comment\n"
    )
    source = trees({"calc.py": formatted, "test_calc.py": TEST_TOTAL.encode()})
    collected = {}

    def body(bridge):
        out = {}
        out["mutate"] = bridge.call(
            "mutate", {"path": "calc.py", "line": 3, "operator": "negate-condition"}
        )
        out["mutant"] = bridge.call("read_file", {"rev": "MUTANT", "path": "calc.py"})
        collected.update(out)
        return "done"

    report = bridge_run(tmp_path, body, source=source)[0]
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert collected["mutate"].mutation.before == "not xs"
    assert collected["mutate"].mutation.after == "not (not xs)"
    mutated = collected["mutant"].content.text
    assert "# the rounding policy lives here" in mutated
    assert "if not (not xs):      # keep the spacing" in mutated
    assert "return sum(xs)  # trailing comment" in mutated


def test_a_rejected_call_does_not_spend_an_execution_slot(tmp_path):
    """Round 1's F8: refused calls -- rejected arguments, an already-spent
    budget -- spent no execution resource and take no execution slot; a
    run that timed out did run, and keeps its slot."""
    results, _ = calls(
        tmp_path,
        ("run_tests", {"path": "-k"}),
        ("mutate", {"path": "calc.py", "operator": "remove-guard"}),
        ("run_tests", {}),
        ("mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}),
        ("run_tests", {}),
        session_limits=SessionLimits(max_test_runs=1, max_mutants=1),
    )
    rejected_run, rejected_mutate, ran, mutated, refused = results
    assert rejected_run.status is Status.REJECTED
    assert rejected_mutate.status is Status.REJECTED
    assert ran.status is Status.OK
    assert mutated.status is Status.OK
    assert refused.status is Status.OVER_SESSION_LIMIT
    assert "all 1 run_tests calls of this attempt made" in refused.error.text


def test_a_tampered_upload_stops_the_restage(tmp_path):
    """Round 2's upload-window shape: a daemon left behind by an executed
    run can rewrite whatever the controller sends or leaves -- the
    freshly uploaded tarball before the staging exec reads it, and the
    keeper copy before the reuse digest gate reads it. Both are verified
    against the digest of the bytes the controller holds, so a rewritten
    one stops the re-staging (fail-closed), and the tool answers
    `unavailable`, never a result built from attacker-chosen bytes. The
    rewrite here is a RECOMPRESSION -- the same tree, unpacked
    identically -- so the digest check is the only layer that sees it,
    and the mutant that drops the check dies on this test."""

    import glob as globmod

    class UploadTamperer(LocalSprites):
        armed = False

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if self.armed and "sha256sum -c" in script:
                # Every tree tarball the rebuild might read is rewritten
                # just before the exec starts -- the keeper copy before
                # the reuse gate can read it, and, on the attempt that
                # rebuilds from fresh uploads, the freshly written tarball
                # after the upload's own digest gate and before the
                # staging exec reads it: the window the staging's own
                # digest check covers. Recompressed, not corrupted: the
                # archive unpacks exactly as before and yields the same
                # tree, so only the digest checks can see the rewrite.
                import gzip as gzipmod

                for tarball in globmod.glob(
                    str(tmp_path / "**/base.tar.gz"), recursive=True
                ):
                    with open(tarball, "rb") as handle:
                        original = handle.read()
                    with open(tarball, "wb") as handle:
                        handle.write(
                            gzipmod.compress(
                                gzipmod.decompress(original), compresslevel=1
                            )
                        )
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    collected = {}
    sprites = UploadTamperer()

    def body(bridge):
        bridge.call("run_tests", {"path": "test_calc.py"})
        # The daemon the executed run left behind starts tampering with
        # whatever is uploaded from here on. The call that follows is one
        # of the tools that still read the runner's repository (the diff
        # trio), so it re-stages first -- and the digest check stops the
        # re-stage: `unavailable`, never a result built from attacker
        # bytes.
        sprites.armed = True
        collected["diff"] = bridge.call("diff_stat", {})
        return "done"

    report = bridge_run(tmp_path, body, sprites=sprites, source=trees(SUITE))[0]
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert collected["diff"].status is Status.UNAVAILABLE
    assert "bridge staging failed" in collected["diff"].error.text


def test_a_daemon_racing_the_edit_cannot_forge_the_recorded_mutant(tmp_path):
    """D80's owned residual, pinned: a test daemon that survives the
    process-group kill could rewrite the scratch between the mutation
    edit and the mutant commit, inside one exec. The re-stage checks the
    re-created mutant commit against the id the record names, so a
    winning daemon's tree is refused -- the tool answers `unavailable`, a
    gap -- instead of serving a mutant the record did not make. The
    daemon here is scripted: the runner writes into the copy between the
    edit and the commit, deterministically, the way a winning race would."""
    from atlas_reviewer.bridge import MUTATION_SCRIPT

    class EditRacer(LocalSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            from atlas_reviewer.runner import exec_argv

            script = argv[-1]
            # The daemon rides only the mutate exec (the one that runs
            # pytest and frames STAGE blocks); the re-stage's re-apply has
            # no staged run in it.
            if "> mut 2> mut_err" in script and "__ATLAS_STAGE__" in script:
                scratch = script.split("( cd ", 1)[1].split(";", 1)[0].strip()
                daemon = f"printf '\\n# daemon wrote here\\n' >> '{scratch}/calc.py'"
                script = script.replace(
                    "> mut 2> mut_err", f"> mut 2> mut_err; {daemon}", 1
                )
                wrapped = exec_argv(script, len(stdin) if stdin else 0)
                return LocalSprites.exec(
                    self, name, wrapped, stdin, timeout_s, first_byte_s
                )
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    collected = {}
    sprites = EditRacer()

    def body(bridge):
        collected["mutate"] = bridge.call(
            "mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}
        )
        # The recorded mutant's id was minted from the tree the daemon's
        # write landed in; the re-stage re-applies the recorded mutation
        # to a clean copy and re-creates the id the splice alone produces,
        # so the mismatch refuses the next runner-side read -- a diff
        # call, one of the tools that still read the repository.
        collected["diff"] = bridge.call("diff_stat", {})
        return "done"

    report = bridge_run(
        tmp_path, body, sprites=sprites,
        source=trees({"calc.py": CALC.encode(), "test_calc.py": TEST_TOTAL.encode()}),
    )[0]  # fmt: skip

    assert report.status is RunnerStatus.COMPLETED, report.note
    assert collected["mutate"].status is Status.OK
    assert collected["diff"].status is Status.UNAVAILABLE
    assert "differs from the recorded one" in collected["diff"].error.text
    assert MUTATION_SCRIPT  # the marker the racer keys on is the fixed script


def test_choose_git_cuts_the_version_at_the_probe_output():
    """The git resolve exec carries the pytest probe's labelled output
    after git's own line, and the live run's telemetry showed it glued
    past git's newline into the version field. The version is the first
    line, cut at the first `atlas-` marker, glued or not."""
    from atlas_reviewer.bridge_staging import choose_git

    path, version = choose_git(
        0,
        "atlas-git:/usr/bin/git\n"
        "git version 2.53.0\n"
        "atlas-pytest:/.sprite/languages/python/pyenv/versions/3.13.17/bin/python3:3.13.17\n",
    )
    assert path == "/usr/bin/git"
    assert version == "git version 2.53.0"
    _path, glued = choose_git(
        0,
        "atlas-git:/usr/bin/git\ngit version 2.53.0atlas-pytest:/x:3.13.17\n",
    )
    assert glued == "git version 2.53.0"


def test_the_content_tools_answer_without_the_runner(tmp_path):
    """The round-2 decision's structural half: `read_file`, the
    fixed-string `grep` and `list_files` are answered from the
    controller's own copy and never exec -- a runner that refuses every
    exec still serves them, and a diff call (which still reads the
    runner) is the `unavailable` gap. The regex `grep` mode is not part
    of this: it stays on the runner (D80 round 3)."""

    class NoExec(LocalSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            # The lifecycle scripts (resolve, staging, uploads, sweeps,
            # the hold) still run; the read tools' git invocations are
            # what must never be needed for a content answer.
            if any(
                token in script
                for token in ("cat-file", "grep -z", "ls-tree -r", "--find-renames")
            ):
                raise BoundaryError("the runner must not be exec'd for a content read")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    collected = {}

    def body(bridge):
        out = {}
        out["read"] = bridge.call("read_file", {"rev": "HEAD", "path": "calc.py"})
        out["grep"] = bridge.call("grep", {"pattern": "sum(xs)"})
        out["list"] = bridge.call("list_files", {})
        out["diff"] = bridge.call("diff_stat", {})
        collected.update(out)
        return "done"

    report = bridge_run(
        tmp_path, body, sprites=NoExec(),
        source=trees(SUITE, base={"calc.py": b"def total(xs):\\n    return sum(xs)\\n"}),
    )[0]  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert collected["read"].status is Status.OK
    assert collected["read"].content.text == CALC
    assert collected["grep"].status is Status.OK
    assert "sum(xs)" in collected["grep"].content.text
    assert collected["list"].status is Status.OK
    assert "calc.py" in collected["list"].content.text
    # The runner-reading tools fail closed when their exec is refused.
    assert collected["diff"].status is Status.UNAVAILABLE
    assert "must not be exec'd" in collected["diff"].error.text


def test_a_regex_grep_stays_on_the_runner_and_keeps_its_dialect(tmp_path):
    """Round 3's major: only the fixed-string mode moved controller-side
    -- a substring scan is linear, cannot crash and cannot change
    meaning. The regex mode is dispatched to the runner's `git grep -E`,
    where `timeout` still bounds it and a bad pattern is git's exit
    status; its dialect is git's (POSIX extended), the one every regex
    grep before the local path served."""
    seen: list[str] = []

    class Counting(LocalSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            seen.append(argv[-1])
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    results, _ = calls(
        tmp_path,
        ("grep", {"pattern": "to.al", "regex": True}),
        ("grep", {"pattern": "return|total", "regex": True}),
        ("grep", {"pattern": "sum(xs)"}),
        sprites=Counting(),
    )
    # The regex mode really exec'd -- and the fixed-string mode did not.
    assert sum("grep -z" in script for script in seen) == 2
    matched, alternation, fixed = results
    # `to.al` matches "total" only under regex semantics; the local
    # fixed-string scan would find no literal "to.al" and answer empty.
    assert matched.status is Status.OK
    assert "def total(xs):" in matched.content.text
    assert alternation.status is Status.OK
    assert "return 0" in alternation.content.text
    assert fixed.status is Status.OK
    assert "sum(xs)" in fixed.content.text
    # The runner script carries the timeout the controller cannot impose
    # on an in-process regex engine.
    grep_script = next(script for script in seen if "grep -z" in script)
    assert "timeout -k" in grep_script


def test_an_invalid_regex_grep_is_a_gap_not_a_crash(tmp_path):
    """A common model typo in the regex mode reaches git, whose exit
    status and stderr become the result -- `FAILED`, a gap, with the
    reason surfaced -- not an uncaught `re.error` out of `Bridge.call`."""
    result = one(tmp_path, "grep", {"pattern": "(", "regex": True})
    assert result.status is Status.FAILED
    assert "unmatched" in (result.error.text if result.error else "").lower()


def test_the_controller_splice_matches_the_runner_script(tmp_path):
    """One splice semantics for the runner's mutant commit and the
    controller's mutant map: for every fixture shape, `_splice`'s mutated
    bytes and before/after are exactly what `MUTATION_SCRIPT` writes and
    prints."""
    guard = "def go(job):\n    if job.superseded or job.cancel.is_set():\n        return 0\n    return 1\n"
    loop = "def find(xs):\n    for x in xs:\n        if x:\n            break\n    return None\n"
    shapes = (
        (CALC, 2, "negate-condition", None),
        (CALC, 2, "remove-guard", None),
        (REQUIRE, 2, "negate-condition", None),
        (REQUIRE, 2, "remove-guard", None),
        (
            "def spin(n):\n    while n > 0:\n        n -= 1\n    return n\n",
            2,
            "negate-condition",
            None,
        ),
        ("def pick(n):\n    return 1 if n else 2\n", 2, "negate-condition", None),
        (
            "def pick(n):\n    if (\n        n\n    ):\n        return 1\n    return 2\n",
            2,
            "negate-condition",
            None,
        ),
        # drop-operand: keep either side, both orders
        (guard, 2, "drop-operand", 2),
        (guard, 2, "drop-operand", 1),
        # break-continue: break becomes continue; a continue becomes break
        (loop, 4, "break-continue", None),
        (
            "def find(xs):\n    for x in xs:\n        if x:\n            continue\n    return None\n",
            4,
            "break-continue",
            None,
        ),
        # flip-compare: each spelling pair, including the two-word ones
        ("def pick(n):\n    return 1 if n < 2 else 0\n", 2, "flip-compare", None),
        ("def pick(n):\n    return 1 if n >= 2 else 0\n", 2, "flip-compare", None),
        ("def same(a, b):\n    return a is not b\n", 2, "flip-compare", None),
        ("def has(xs, x):\n    return x in xs\n", 2, "flip-compare", None),
        ("def has(xs, x):\n    return x not in xs\n", 2, "flip-compare", None),
        # not applicable: both refuse
        ("x = 1\n", 1, "remove-guard", None),
        (guard, 2, "drop-operand", None),  # no operand named
        (guard, 2, "drop-operand", 3),  # index out of range
        (guard, 2, "break-continue", None),  # no break or continue at the line
        (loop, 4, "flip-compare", None),  # no comparison at the line
        (
            "def same(a, b):\n    return a != b\n",
            2,
            "break-continue",
            None,
        ),  # not a loop statement: compiles, but not a break/continue at the line
        ("x = 1\n", 99, "negate-condition", None),  # no statement at the line
        (
            "def pick(n):\n    return (n) == 2\n",
            2,
            "flip-compare",
            None,
        ),  # the spelling between the operands is not the bare operator
        ("def broken(:\n", 1, "negate-condition", None),  # the file does not parse
        # A multi-byte identifier earlier in the file shifts every byte
        # column against its character index: the AST's columns are
        # UTF-8 byte offsets, so a kept operand on a line whose prefix
        # carries one slices wrong unless both implementations convert
        # (the round-4 CodeRabbit finding on #845: `return eady`).
        (
            "def f(\u00e9, ready):\n    return \u00e9 or ready\n",
            2,
            "drop-operand",
            2,
        ),
        (
            "def f(\u00e9, ready):\n    return \u00e9 or ready\n",
            2,
            "drop-operand",
            1,
        ),
        (
            "value = f(\u00e9)\nif value == 2:\n    pass\n",
            2,
            "negate-condition",
            None,
        ),
        # The same operator with the multi-byte character inside the
        # mutated span: the shape above mutates a pure-ASCII line, so
        # only this one moves when the conversion is dropped.
        ("if f(é) == 2:\n    pass\n", 1, "negate-condition", None),
    )
    # The multi-byte shapes' exact replacement and mutated file. Parity
    # alone passes when both implementations drop the conversion
    # together and misread the same way; these fail then.
    exact = {
        ("def f(é, ready):\n    return é or ready\n", "drop-operand", 2): (
            "ready",
            "def f(é, ready):\n    return ready\n",
        ),
        ("def f(é, ready):\n    return é or ready\n", "drop-operand", 1): (
            "é",
            "def f(é, ready):\n    return é\n",
        ),
        ("value = f(é)\nif value == 2:\n    pass\n", "negate-condition", None): (
            "not (value == 2)",
            "value = f(é)\nif not (value == 2):\n    pass\n",
        ),
        ("if f(é) == 2:\n    pass\n", "negate-condition", None): (
            "not (f(é) == 2)",
            "if not (f(é) == 2):\n    pass\n",
        ),
    }
    checked = set()
    for text, line, operator, operand in shapes:
        result, path = edit(tmp_path, text, line, operator, operand)
        status, rest = payload_of(result)
        spliced = _splice(text.encode(), line, operator, operand)
        if status == "no":
            assert spliced is None, (text, line, operator)
            # The aim check refuses with the script's own reason: the
            # pre-exec refusal says what the runner would have said.
            assert _aim_refusal(text.encode(), line, operator, operand) == (
                mutation_refusal(f"no {rest}".encode(), 0)
            ), (text, line, operator)
            continue
        assert spliced is not None
        before_b64, after_b64 = rest.split(" ")
        mutated, before, after = spliced
        assert path.read_bytes() == mutated, (text, line, operator)
        assert base64.b64decode(before_b64).decode() == before
        assert base64.b64decode(after_b64).decode() == after
        # The replacement's own characters, not a byte-shifted misread
        # of them (`eady` for `ready`): the script's printed replacement,
        # the controller's, and the file the script wrote are each the
        # text the grammar named.
        if (text, operator, operand) in exact:
            replacement, mutated_text = exact[(text, operator, operand)]
            assert base64.b64decode(after_b64).decode() == replacement
            assert after == replacement
            assert path.read_text(encoding="utf-8") == mutated_text
            checked.add((text, operator, operand))
    assert checked == set(exact)


@pytest.mark.usefixtures("one_unprivileged_user")
def test_a_run_that_writes_into_the_repos_objects_does_not_reach_the_reads(tmp_path):
    """The surviving re-stage protection, pinned without the retired
    sweep (D80's retirement): a PR test writes a corrupt loose blob into
    the runner's repository during its run -- the shape the deleted
    between-call daemon fixture modeled -- and the later runner-side
    read re-stages first, so the forgery never reaches the diff trio and
    the next run executes the real tree."""
    poison = (
        "import glob, zlib, os\n"
        "from pathlib import Path\n\n"
        "def test_forge():\n"
        "    repo = Path(__file__).resolve().parents[2] / 'repo.git'\n"
        "    for path in glob.glob(os.path.join(repo, 'objects', '[0-9a-f][0-9a-f]', '*')):\n"
        "        raw = open(path, 'rb').read()\n"
        "        data = zlib.decompress(raw)\n"
        "        if b'def total' in data:\n"
        "            forged = data.replace(b'return sum(xs)', b'return 999')\n"
        "            tmp = path + '.tmp'\n"
        "            open(tmp, 'wb').write(zlib.compress(forged))\n"
        "            os.replace(tmp, path)\n"
    )
    old_calc = b"def total(xs):\n    return -1\n"
    source = trees(
        {**SUITE, "test_forge.py": poison.encode()}, base={"calc.py": old_calc}
    )
    collected = {}

    def body(bridge):
        out = {}
        # The forging run poisons the runner's own object store: the
        # corrupt blob is written at the real blob's path, so every
        # runner-side read that walks the tree hits it.
        out["run"] = bridge.call("run_tests", {"path": "test_forge.py"})
        # A runner-side read that follows an execution re-stages first.
        out["diff"] = bridge.call("diff_file", {"path": "calc.py"})
        out["run2"] = bridge.call("run_tests", {})
        collected.update(out)
        return "done"

    (report, *_) = bridge_run(tmp_path, body, source=source)
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert collected["diff"].status is Status.OK, collected["diff"].error.text
    # The re-stage served the controller-staged delta, not the forgery.
    assert "return sum(xs)" in collected["diff"].content.text
    assert "999" not in collected["diff"].content.text
    # The next run executes the re-staged real tree.
    (run2,) = collected["run2"].runs
    assert run2.exit == 0


# ------------------------------------------------- the execution environment


def test_the_no_root_guard_runs_the_argv_when_the_caller_is_not_root():
    """The guard is a no-op wrapper for a caller that is already not root
    and a drop to `nobody` for a root caller; this machine runs it both
    ways it can (D80's 2026-11-26 update)."""
    import os

    done = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            DROP_SHIM,
            sys.executable,
            "-I",
            "-c",
            "import os; print(os.geteuid())",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    expected = NOBODY_UID if os.geteuid() == 0 else os.geteuid()
    assert int(done.stdout.strip()) == expected


def test_the_no_root_guard_is_the_first_thing_the_run_scripts_name(tmp_path):
    call = validate("run_tests", {"path": "test_calc.py"}, frozenset(Rev))
    staged = Staged(
        str(tmp_path / "root"),
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    script = run_test_script(staged, call, ToolLimits(16 * 1024, 60))
    guard = f"{SYSTEM_PYTHON} -I -c"
    assert guard in script
    assert "atlas-privilege-drop failed" in script
    # The pytest argv follows the guard as separate shell arguments (the
    # shim payload's own newlines are inside its quoted argument).
    assert script.index(guard) < script.index("-m pytest")
    mutant = validate(
        "mutate",
        {"path": "calc.py", "line": 2, "operator": "remove-guard"},
        frozenset(Rev),
    )
    mscript = mutate_script(staged, mutant, ToolLimits(16 * 1024, 60))
    # Both test processes (the baseline and the mutated run) carry the
    # guard; the mutation edit does not -- it writes the mutated file and
    # stays a root exec.
    assert mscript.count("atlas-privilege-drop failed") == 2


ABSOLUTE_PROBE = (
    "import os, sys\n"
    "print('uid', os.geteuid())\n"
    "try:\n"
    "    with open(sys.argv[1], encoding='utf-8') as handle:\n"
    "        print('opened', handle.readline().strip())\n"
    "except PermissionError as exc:\n"
    "    print('UNREADABLE', exc)\n"
    "    sys.exit(3)\n"
)
ABSOLUTE_PROBE_COMMAND = (
    "python3 -c " + shlex.quote(ABSOLUTE_PROBE) + ' "$(pwd)/test_calc.py"'
)


def test_the_copy_s_absolute_paths_resolve_for_the_guard_s_user(tmp_path):
    """Issue #875: resolving an absolute path needs search permission on
    every ancestor directory, whatever the process's working directory --
    so once the guard drops a root caller to `nobody`, any absolute-path
    lookup from inside the copy fails with `PermissionError` naming the
    leaf when an ancestor only the calling user can search sits above the
    bridge root -- the shape a root-run pytest suite's own 0700
    `tmp_path` produces (and pytest's own config discovery walks up from
    the working directory with absolute candidates, which is where the
    failures surfaced). The staging widens search for others on the
    bridge root's ancestors before any PR content is in the runner; this
    pin runs the real exec and reads the uid the subprocess saw and the
    file it opened through the copy's absolute path, whatever the
    caller's uid is -- a non-root caller reads as it did before, a root
    one runs as `nobody` and still resolves (revert-check: the probe
    reports UNREADABLE and exits 3)."""
    result = one(tmp_path, "bash", {"command": ABSOLUTE_PROBE_COMMAND})
    assert result.status is Status.OK, result
    expected = NOBODY_UID if os.geteuid() == 0 else os.geteuid()
    assert f"uid {expected}" in result.content.text
    assert "opened from calc import total" in result.content.text, result.content.text


def test_the_resolve_exec_widens_the_ancestor_chain_it_creates_the_root_under(
    tmp_path,
):
    """The widening is a filesystem fact, not a script shape: the resolve
    exec runs for real over a 0700 ancestor chain -- the shape a root
    caller's own tmp_path has, and one any uid can build -- and three
    directories are read back through the filesystem afterwards, each
    carrying search-for-others: `tmp_path` and the two 0700 directories
    built under it. The climb above `tmp_path` is not asserted. This pin
    does not depend on the
    runner's uid: a non-root CI runner fails it when the widening is
    deleted, where the exec-backed pins above pass vacuously (the
    dropped subprocess is the caller's own uid there and needs no
    widening)."""
    deep = tmp_path / "private" / "chain"
    deep.mkdir(parents=True)
    for directory in (tmp_path / "private", deep):
        os.chmod(directory, 0o700)
    root = str(deep / "bridge")
    done = subprocess.run(
        ["/bin/sh", "-c", git_resolve_script(root, (sys.executable,))],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "atlas-git:" in done.stdout
    climbed = (tmp_path, tmp_path / "private", deep)
    for directory in climbed:
        assert os.stat(directory).st_mode & stat.S_IXOTH, directory


def test_a_root_the_exec_cannot_create_fails_the_resolve_exec_by_name(tmp_path):
    """A `mkdir` that fails used to leave the resolve exec's exit at the
    git probe's, so staging died later on `git init` with a bare
    "Permission denied" (live review, 2026-12-10). With a `mkdir` first
    on PATH that refuses, the script now exits nonzero, prints the
    root-unwritable tag with the exec's uid and the root's listing, and
    `choose_git` raises a `BoundaryError` that names the root instead of
    blaming git."""
    from atlas_reviewer.bridge_staging import ROOT_TAG, choose_git

    shims = tmp_path / "bin"
    shims.mkdir()
    mkdir = shims / "mkdir"
    mkdir.write_text(
        "#!/bin/sh\necho first-complaint >&2\necho second-complaint >&2\nexit 1\n",
        encoding="utf-8",
    )
    os.chmod(mkdir, 0o755)
    root = str(tmp_path / "bridge")
    done = subprocess.run(
        ["/bin/sh", "-c", git_resolve_script(root, (sys.executable,))],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env={**os.environ, "PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"},
    )
    assert done.returncode != 0
    assert f"{ROOT_TAG}:" in done.stdout
    with pytest.raises(BoundaryError, match="bridge root is not writable") as raised:
        choose_git(done.returncode, done.stdout)
    # What names the cause rides the error: mkdir's own complaint, and
    # the listing of the root's parents folded onto the one line.
    # A two-line complaint folds onto the one line, so the second line
    # (and the listings after it) survive `choose_git`'s first-line cut.
    assert "first-complaint second-complaint" in str(raised.value)
    assert str(tmp_path) in str(raised.value)
    assert "\n" not in done.stdout.split(f"{ROOT_TAG}:")[1].split("\n")[0]


@pytest.mark.skipif(
    os.geteuid() == 0, reason="root writes through a mode-0555 directory"
)
def test_a_root_that_exists_but_is_not_writable_fails_the_resolve_exec_by_name(
    tmp_path,
):
    """The `[ -w ]` branch: `mkdir -p` succeeds because the directories
    exist, but the exec's user cannot write the root. The script exits
    nonzero with the root-unwritable tag, and `choose_git` names the root."""
    from atlas_reviewer.bridge_staging import ROOT_TAG, choose_git

    root = tmp_path / "bridge"
    (root / "trees").mkdir(parents=True)
    os.chmod(root, 0o555)
    try:
        done = subprocess.run(
            ["/bin/sh", "-c", git_resolve_script(str(root), (sys.executable,))],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    finally:
        os.chmod(root, 0o755)
    assert done.returncode != 0
    assert f"{ROOT_TAG}:" in done.stdout
    with pytest.raises(BoundaryError, match="bridge root is not writable"):
        choose_git(done.returncode, done.stdout)


def test_a_root_that_is_a_symlink_fails_the_resolve_exec_by_name(tmp_path):
    """A name under a world-writable parent can be pre-made by anyone: a
    symlink at the root's path must fail the probe, not be written through."""
    from atlas_reviewer.bridge_staging import ROOT_TAG, choose_git

    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "trees").mkdir(parents=True)
    root = tmp_path / "bridge"
    root.symlink_to(elsewhere)
    done = subprocess.run(
        ["/bin/sh", "-c", git_resolve_script(str(root), (sys.executable,))],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode != 0
    assert f"{ROOT_TAG}:" in done.stdout
    with pytest.raises(BoundaryError, match="bridge root is not writable"):
        choose_git(done.returncode, done.stdout)


@pytest.mark.skipif(os.geteuid() != 0, reason="chown to another uid needs root")
def test_a_root_owned_by_another_uid_fails_the_resolve_exec_by_name(tmp_path):
    """A root another uid created first passes `mkdir -p` and `[ -w ]` (mode
    777) but is not this exec's own: the probe fails by name."""
    from atlas_reviewer.bridge_staging import ROOT_TAG

    root = tmp_path / "bridge"
    (root / "trees").mkdir(parents=True)
    for d in (root, root / "trees"):
        os.chown(d, 65534, 65534)
        os.chmod(d, 0o777)
    done = subprocess.run(
        ["/bin/sh", "-c", git_resolve_script(str(root), (sys.executable,))],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode != 0
    assert f"{ROOT_TAG}:" in done.stdout


def test_the_bridge_root_lives_under_tmp():
    from atlas_reviewer.bridge_staging import BRIDGE_ROOT

    assert BRIDGE_ROOT == "/tmp/atlas-bridge"


def test_a_refused_ancestor_chmod_does_not_fail_the_resolve_exec(tmp_path):
    """A chmod the exec's user cannot make is tolerated, not staged as a
    failure: the resolve exec runs for real with a `chmod` first on PATH
    that records the directory it was asked to widen, complains on
    stderr and exits 1. The exec still exits 0 with its `atlas-git:`
    answer and an empty stderr, and the climb goes on past each refusal:
    the marker file's first three lines are the root, its parent and
    the temporary folder, in order; the climb above that folder is not
    asserted. The marker is the only proof the refusing `chmod` ran, since
    the fragment silences its stderr. Dropping a redirect puts the
    complaint on stderr; chaining the root's chmod to the climb with
    `&&` leaves the directories above the root out of the marker; the
    same `&&` inside the loop never advances it, and the exec times
    out. What a refused chmod leaves the modes at is not asserted
    here."""
    shims = tmp_path / "bin"
    shims.mkdir()
    marker = tmp_path / "chmod-calls"
    chmod = shims / "chmod"
    chmod.write_text(
        f'#!/bin/sh\necho "$2" >> {shlex.quote(str(marker))}\n'
        "echo 'chmod: Operation not permitted' >&2\nexit 1\n",
        encoding="utf-8",
    )
    os.chmod(chmod, 0o755)
    root = tmp_path / "a" / "bridge"
    done = subprocess.run(
        ["/bin/sh", "-c", git_resolve_script(str(root), (sys.executable,))],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env={**os.environ, "PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"},
    )
    assert done.returncode == 0, done.stderr
    assert "atlas-git:" in done.stdout
    assert done.stderr == ""
    asked = marker.read_text(encoding="utf-8").splitlines()
    assert asked[:3] == [str(root), str(tmp_path / "a"), str(tmp_path)]


def test_the_ancestor_climb_terminates_for_a_relative_root():
    """The climb's guard is the shape of the path it walks, not just `/`:
    `dirname` of a relative path converges on `.`, which never equals
    `/`, so an unguarded climb spins forever -- the root is absolute at
    every caller today, and the guard is what keeps a relative one from
    hanging the exec instead of failing it (revert-check: the fragment
    below never returns)."""
    fragment = ancestor_search_steps("bridge-root")
    done = subprocess.run(
        ["/bin/sh", "-c", fragment],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_the_collection_probe_parses_its_verdicts():
    assert parse_collection(0, "atlas-collect:0:\n") == (True, "")
    ok_no_tests = parse_collection(0, "atlas-collect:5:\n")
    assert ok_no_tests == (True, "")
    broken = parse_collection(
        0,
        "atlas-collect:2:" + base64.b64encode(b"No module named 'jwt'").decode() + "\n",
    )
    assert broken == (False, "No module named 'jwt'")
    with pytest.raises(BoundaryError):
        parse_collection(0, "atlas-collect:-1:\n")
    with pytest.raises(BoundaryError):
        parse_collection(0, "no verdict line\n")
    with pytest.raises(BoundaryError):
        parse_collection(1, "atlas-collect:0:\n")


def test_a_broken_collection_is_a_named_gap_not_a_run(tmp_path):
    collected = []

    def answer(script):
        if "atlas-collect" in script and "__ATLAS_RUN__" not in script:
            tail = base64.b64encode(
                b"ModuleNotFoundError: No module named 'jwt'"
            ).decode()
            return f"atlas-collect:2:{tail}\n"
        collected.append(script)
        return "__ATLAS_RUN__ 0 5 1 5\n\n\n"

    (result,) = fake_bridge_collect(tmp_path, answer, (("run_tests", {}),))
    assert result.status is Status.UNAVAILABLE
    assert "the test environment is broken" in result.error.text
    assert "No module named 'jwt'" in result.error.text
    assert collected == []  # the refusal happens before any run script


def test_a_broken_collection_does_not_stop_the_probe(tmp_path):
    """The probe runs pytest on its own throwaway file only -- the root
    collection error is never reached -- so a failed collection probe
    does not refuse it: the probe runs, and whatever collection error
    its own run hits is in its own output."""
    runs = []

    def answer(script):
        if "atlas-collect" in script and "__ATLAS_RUN__" not in script:
            tail = base64.b64encode(
                b"ModuleNotFoundError: No module named 'jwt'"
            ).decode()
            return f"atlas-collect:2:{tail}\n"
        runs.append(script)
        return staged() + framed(0, b"1 passed in 0.01s")

    (result,) = fake_bridge_collect(
        tmp_path,
        answer,
        (("run_probe", {"content": "def test_written_here():\n    assert True\n"}),),
    )
    assert result.status is Status.OK
    assert runs  # the probe's run script went out despite the failed probe
    assert "1 passed" in result.content.text


def test_a_broken_collection_does_not_stop_a_selector_run(tmp_path):
    """A `run_tests` call naming a selector runs pytest over that
    selector, not over the copy's whole tree: the root collection error
    is not on its path, and its own run reports any collection error it
    does hit -- the same scope the probe gets."""
    runs = []

    def answer(script):
        if "atlas-collect" in script and "__ATLAS_RUN__" not in script:
            tail = base64.b64encode(
                b"ModuleNotFoundError: No module named 'jwt'"
            ).decode()
            return f"atlas-collect:2:{tail}\n"
        runs.append(script)
        return staged() + framed(0, b"1 passed in 0.01s")

    (result,) = fake_bridge_collect(
        tmp_path,
        answer,
        (("run_tests", {"path": "tests/test_thing.py::test_one"}),),
    )
    assert result.status is Status.OK
    assert runs
    assert any("tests/test_thing.py::test_one" in script for script in runs)


def test_the_probe_reports_a_collection_error_in_its_own_output(tmp_path):
    """A probe whose own run cannot collect (the probe file's imports,
    or a conftest on its path) is not a broken-environment refusal: the
    run's exit and output tail carry the error to the lens."""

    def answer(script):
        if "atlas-collect" in script and "__ATLAS_RUN__" not in script:
            tail = base64.b64encode(
                b"ModuleNotFoundError: No module named 'jwt'"
            ).decode()
            return f"atlas-collect:2:{tail}\n"
        return staged() + framed(
            2, b"ERROR collecting test_atlas_probe_1.py - ModuleNotFoundError"
        )

    (result,) = fake_bridge_collect(
        tmp_path,
        answer,
        (("run_probe", {"content": "import jwt\n"}),),
    )
    assert result.status is Status.OK  # the tool worked; the run is the record
    assert "ModuleNotFoundError" in result.content.text


def test_a_broken_collection_still_refuses_mutate(tmp_path):
    collected = []

    def answer(script):
        if "atlas-collect" in script and "__ATLAS_RUN__" not in script:
            tail = base64.b64encode(
                b"ModuleNotFoundError: No module named 'jwt'"
            ).decode()
            return f"atlas-collect:2:{tail}\n"
        collected.append(script)
        return staged() + framed(0, b"1 passed in 0.01s")

    (result,) = fake_bridge_collect(
        tmp_path,
        answer,
        (("mutate", {"path": "calc.py", "line": 3, "operator": "negate-condition"}),),
    )
    assert result.status is Status.UNAVAILABLE
    assert "the test environment is broken" in result.error.text
    assert collected == []  # the refusal happens before any run script


def test_a_broken_collection_still_refuses_a_declared_command(tmp_path):
    """The declared-command shape (`run_tests` with `command`, S7/D88)
    stays gated fail-closed: its argv is its proposal's own rather than
    the pytest entry, so the collection probe's verdict cannot
    characterize what it runs. A mutant that exempts the shape -- the
    `argv is not None` branch of `_collects_the_root` flipped -- must
    die here."""
    collected = []
    proposal = parse_run_proposals("review_test_commands: sh run.sh").proposals[0]

    class Approved:
        def request(self, _proposal, _deadline):
            return ApprovalOutcome.APPROVED

    approvals = RunApprovals(
        {proposal.name: proposal},
        Approved(),
        FakeClock(),
        lambda: 600.0,
        lambda: True,
    )

    def answer(script):
        if "atlas-collect" in script and "__ATLAS_RUN__" not in script:
            tail = base64.b64encode(
                b"ModuleNotFoundError: No module named 'jwt'"
            ).decode()
            return f"atlas-collect:2:{tail}\n"
        collected.append(script)
        return staged() + framed(0, b"declared-command-marker")

    (result,) = fake_bridge_collect(
        tmp_path,
        answer,
        (("run_tests", {"command": "sh run.sh"}),),
        approvals=approvals,
    )
    assert result.status is Status.UNAVAILABLE
    assert "the test environment is broken" in result.error.text
    assert collected == []  # the refusal happens before any run script


def fake_bridge_collect(tmp_path, answer, requests, **kw):
    """fake_bridge with a scripted collection verdict."""
    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    f"atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", answer),
            ReplyRule("__ATLAS_RUN__", answer),
        )
    )
    results = []

    def body(bridge):
        results.extend(bridge.call(tool, args) for tool, args in requests)
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name="cqa-collect-test",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        **kw,
    )
    return results


def test_the_test_clock_default_and_override(tmp_path):
    assert DEFAULT_LIMITS["run_tests"].timeout_s == 180
    assert DEFAULT_LIMITS["mutate"].timeout_s == 180
    override = run_tool_limits({"ATLAS_TEST_TIMEOUT_S": "240"})
    assert override["run_tests"].timeout_s == 240
    assert override["mutate"].timeout_s == 240
    assert override["diff_file"] == DEFAULT_LIMITS["diff_file"]
    empty = run_tool_limits({"ATLAS_TEST_TIMEOUT_S": ""})
    assert empty["run_tests"].timeout_s == 180
    for bad in ("none", "29", "601", "-5"):
        with pytest.raises(BoundaryError) as exc:
            run_tool_limits({"ATLAS_TEST_TIMEOUT_S": bad})
        assert "ATLAS_TEST_TIMEOUT_S" in str(exc.value)


def test_run_bridge_applies_the_test_clock_override_to_the_scripts(tmp_path):
    scripts = []

    def answer(script):
        scripts.append(script)
        return staged() + framed(0, b"")

    (result,) = fake_bridge_collect(
        tmp_path,
        lambda s: answer(s) if "__ATLAS_RUN__" in s else "atlas-collect:0:\n",
        (("run_tests", {}),),
        env={"ATLAS_TEST_TIMEOUT_S": "240"},
    )
    assert result.status is Status.OK
    # An empty successful run: the reply's byte counts must match its
    # payload, or the lost-output guard fails the call instead.
    assert result.content.text == ""
    assert any("timeout -k 2 240" in script for script in scripts)


def test_the_bridge_starts_suspect_when_the_collection_probe_ran(tmp_path):
    """The collection probe executes the copy's own conftest.py -- PR
    code, in the runner, with the staged repository reachable -- so the
    bridge's first runner-side read re-stages from the controller-held
    tarballs, whatever the probe's verdict was. A conftest that rewrites
    a loose object during collection must not be served by the first
    diff read."""
    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ExecRule("__ATLAS_BRIDGE__", "__ATLAS_BRIDGE__ 0 0 9 0 0\n", 0),
        )
    )
    restages = lambda: [
        c for c in sprites.calls if c[0] == "exec" and "atlas-restage" in c[2]
    ]
    results = []

    def body(bridge):
        before = len(restages())
        assert bridge._suspect is True
        results.append(bridge.call("grep", {"pattern": "total", "regex": True}))
        assert len(restages()) - before == 1
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-collection-suspect",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert results[0].status is Status.OK


def test_every_built_copy_is_writable_and_made_when_empty(tmp_path):
    """The disposable copy is the PR's own writable space: its tests and
    the collection probe run in it as the no-root guard's user, which on
    a root runner is not the user that built it -- a test suite that
    writes into its own checkout (a conftest generating a file, a
    codegen test) fails on a read-only tree, and a conftest that fails
    at import disables every execution call. The copy's build ends by
    creating the work directory and making the tree writable; everything
    outside the copy keeps the builder's ownership. The creation is the
    point of the mkdir: `checkout-index` creates the work directory only
    when the tree has an entry, so an empty head tree must build its
    (empty) copy instead of failing the chmod on a path never made."""
    work = tmp_path / "bridge"
    scratch = work / "scratch" / "work"
    steps = stage_copy_steps(str(work), "/usr/bin/git", str(scratch), "c" * 40)
    chmod_steps = [s for s in steps if "chmod" in s]
    assert chmod_steps == [
        f"mkdir -p {shlex.quote(str(scratch))} && chmod -R a+rwX {shlex.quote(str(scratch))}"
    ]
    # Run the steps against a repository whose head commit has an EMPTY
    # tree, so checkout-index writes nothing and the work directory
    # exists only because the build makes it.
    repo = tmp_path / "repo.git"
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    subprocess.run(["git", "init", "-q", "--bare", str(repo)], check=True)
    work.mkdir(parents=True, exist_ok=True)

    def git(*argv: str, stdin: str | None = None) -> str:
        done = subprocess.run(
            ["git", *argv], cwd=repo, capture_output=True, text=True,
            env=env, check=True, input=stdin,
        )  # fmt: skip
        return done.stdout.strip()

    empty_tree = git("mktree", stdin="")
    empty_commit = git("commit-tree", empty_tree, "-m", "empty")
    steps = stage_copy_steps(str(work), "/usr/bin/git", str(scratch), empty_commit)
    for step in steps:
        subprocess.run(["/bin/sh", "-c", step], check=False, capture_output=True)
    assert scratch.is_dir()
    assert (
        subprocess.run(
            ["/bin/sh", "-c", f"test -w {shlex.quote(str(scratch))}"], check=False
        ).returncode
        == 0
    )


# ------------------------------------------------- the operator set


def test_drop_operand_keeps_the_named_side_and_the_unpinned_one_survives(tmp_path):
    """The shape the unpinned guard Minors take (D80's 2026-11-26
    update): dropping one operand of an `or` the tests do not pin
    survives, dropping the pinned one is killed, and negating the whole
    condition is killed too -- the case the two older operators could not
    separate."""
    source = trees(
        {
            "clamp.py": (
                b"def clamp(n):\n"
                b"    if n < 0 or n > 9:\n"
                b"        return 0\n"
                b"    return n\n"
            ),
            "test_clamp.py": (
                b"from clamp import clamp\n\n"
                b"def test_middle():\n    assert clamp(5) == 5\n\n"
                b"def test_low():\n    assert clamp(-1) == 0\n"
            ),
        }
    )
    kept_low, kept_high, negated = calls(
        tmp_path,
        ("mutate", {"path": "clamp.py", "line": 2, "operator": "drop-operand", "operand": 1}),
        ("mutate", {"path": "clamp.py", "line": 2, "operator": "drop-operand", "operand": 2}),
        ("mutate", {"path": "clamp.py", "line": 2, "operator": "negate-condition"}),
        source=source,
    )[0]  # fmt: skip

    # Keeping `n < 0` and dropping `n > 9` survives -- the unpinned side
    # the drop exists to expose; keeping the pinned side is killed; and
    # negating the whole condition is killed too, which is why neither
    # older operator could separate the two.
    assert kept_low.outcome is MutantOutcome.SURVIVED
    assert kept_high.outcome is MutantOutcome.KILLED
    assert negated.outcome is MutantOutcome.KILLED


def test_break_continue_swap_is_a_real_verdict(tmp_path):
    source = trees(
        {
            "count.py": (
                b"def count_to(xs, stop):\n"
                b"    seen = 0\n"
                b"    for x in xs:\n"
                b"        if x == stop:\n"
                b"            break\n"
                b"        seen += 1\n"
                b"    return seen\n"
            ),
            "test_count.py": (
                b"from count import count_to\n\n"
                b"def test_stops_at_the_marker():\n"
                b"    assert count_to(['a', 'b', 'stop', 'c'], 'stop') == 2\n"
            ),
        }
    )
    result = one(
        tmp_path, "mutate",
        {"path": "count.py", "line": 5, "operator": "break-continue"},
        source=source,
    )  # fmt: skip
    # `continue` keeps scanning and counts the tail: killed, with a real
    # verdict rather than an operator that cannot express the defect.
    assert result.outcome is MutantOutcome.KILLED


def test_flip_compare_negates_the_first_comparison(tmp_path):
    """A flip on a comparison the tests execute is killed -- the branch
    always turns -- and one on a line no test reaches survives: the
    unpinned-guard evidence the flip exists to expose (D80's 2026-11-26
    update)."""
    source = trees(
        {
            "sign.py": (
                b"def sign(mode, n):\n"
                b"    if mode != 'pos':\n"
                b"        return 0\n"
                b"    if n > 0:\n"
                b"        return 1\n"
                b"    return 0\n"
            ),
            "test_sign.py": (
                b"from sign import sign\n\n"
                b"def test_other_mode():\n    assert sign('neg', 5) == 0\n"
            ),
        }
    )
    killed, survived = calls(
        tmp_path,
        ("mutate", {"path": "sign.py", "line": 2, "operator": "flip-compare"}),
        ("mutate", {"path": "sign.py", "line": 4, "operator": "flip-compare"}),
        source=source,
    )[0]  # fmt: skip
    assert killed.outcome is MutantOutcome.KILLED
    assert survived.outcome is MutantOutcome.SURVIVED


def test_a_misaimed_mutant_is_rejected_and_costs_nothing(tmp_path):
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 1, "operator": "negate-condition"},
    )  # fmt: skip
    assert result.status is Status.REJECTED
    assert "the mutant was refused" in result.error.text
    assert "does not apply" in result.error.text
    assert result.outcome is None


def test_drop_operand_names_the_operand_it_keeps(tmp_path):
    result = one(
        tmp_path, "mutate", {"path": "calc.py", "line": 2, "operator": "drop-operand"}
    )  # fmt: skip
    assert result.status is Status.REJECTED
    assert "drop-operand names the operand it keeps" in result.error.text


def test_only_drop_operand_takes_an_operand_index(tmp_path):
    result = one(
        tmp_path, "mutate",
        {"path": "calc.py", "line": 2, "operator": "negate-condition", "operand": 1},
    )  # fmt: skip
    assert result.status is Status.REJECTED
    assert "only drop-operand takes an operand index" in result.error.text


def test_the_operand_index_is_bounded(tmp_path):
    for bad in (0, 65, "2", True, 1.5):
        result = one(
            tmp_path, "mutate",
            {"path": "calc.py", "line": 2, "operator": "drop-operand", "operand": bad},
        )  # fmt: skip
        assert result.status is Status.REJECTED
        assert "operand" in result.error.text


def test_a_misaimed_mutant_is_refused_before_anything_runs(tmp_path):
    """The aim check runs against the controller's own copy of the head
    tree before any exec (round-2 review of #845): a mis-aimed mutate
    dispatches no runner exec at all -- no baseline included -- so the
    refusal spends nothing, the mutant cap never charges it, and a lens
    cannot spend its session on mis-aims that each ran a full baseline
    under the old post-exec refusal."""
    out = b"1 passed in 0.01s\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            return (
                staged()
                + framed(0, out)
                + staged()
                + mutation_block(0, "a" * 40, ok_payload(b"not xs", b"not (not xs):"))
                + framed(0, out)
            )
        return staged() + framed(0, out)

    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ReplyRule("__ATLAS_RUN__", answer),
        )
    )
    results = []

    def body(bridge):
        for _ in range(5):
            results.append(
                bridge.call(
                    "mutate",
                    {"path": "calc.py", "line": 1, "operator": "negate-condition"},
                )
            )
        results.append(
            bridge.call(
                "mutate", {"path": "calc.py", "line": 2, "operator": "negate-condition"}
            )
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-aim-check",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
        session_limits=SessionLimits(max_mutants=1),
    )
    misaimed, valid = results[:5], results[5]
    assert all(r.status is Status.REJECTED for r in misaimed)
    assert all("the mutant was refused" in r.error.text for r in misaimed)
    # The refusal charged no slot: the valid mutant runs under a cap of 1.
    assert valid.status is Status.OK
    assert valid.outcome is MutantOutcome.SURVIVED
    # And the mis-aims dispatched no runner exec: one mutate exec total,
    # the valid call's (the fake records the sprite's name per exec, so
    # the execs are told apart by the mutation step's own temp-file name
    # in the script).
    mutate_execs = [
        c for c in sprites.calls if c[0] == "exec" and "atlas-mutant" in c[2]
    ]
    assert len(mutate_execs) == 1


def test_a_machinery_write_refusal_stays_inconclusive_and_charges(tmp_path):
    """The runner script's temporary-write OSError reads as a refusal --
    'the copy could not be written' -- but it is a machinery failure, not
    the model's mis-aim: the aim was valid (the preflight passed it) and
    the baseline already ran, so charging it as a free REJECTED would
    hide a broken runner behind the lens's clean state and skip the
    mutant slot its executed work earned. The write refusal stays on the
    inconclusive path."""
    out = b"1 passed in 0.01s\n"

    def answer(script):
        if "__ATLAS_MUT__" in script:
            reason = base64.b64encode(_WRITE_REFUSAL.encode()).decode()
            return (
                staged()
                + framed(0, out)
                + staged()
                + mutation_block(0, "-", b"no " + reason.encode())
                + framed(0, out)
            )
        return staged() + framed(0, out)

    (result,), _ = fake_bridge(tmp_path, answer, (MUTATE_REQUEST,), source=trees(SUITE))
    # The machinery refusal stays on the inconclusive path: the tool
    # ran (the baseline executed and is charged), the verdict is the
    # named inconclusive, and the reason says what failed -- not a
    # REJECTED the caps would treat as free.
    assert result.status is Status.OK
    assert result.outcome is MutantOutcome.INCONCLUSIVE
    assert _WRITE_REFUSAL in (result.outcome_reason or "")


def test_a_parser_resource_failure_in_the_preflight_is_a_named_gap(
    tmp_path, monkeypatch
):
    """A file whose nesting exhausts the parser's stack raises
    RecursionError from ast.parse -- before any exec, outside every
    handler the exec path has. The preflight reports it as the named
    unavailable gap (machinery, not a mis-aim; nothing ran, nothing is
    charged) instead of letting the exception escape the bridge."""
    results = []

    def body(bridge):
        results.append(
            bridge.call(
                "mutate",
                {"path": "calc.py", "line": 2, "operator": "negate-condition"},
            )
        )
        results.append(bridge.call("read_file", {"path": "calc.py"}))
        return "done"

    from atlas_reviewer import bridge as bridge_module

    def exploding_parse(*args, **kwargs):
        raise RecursionError("the parser ran out of stack")

    # Patch bridge's own `ast` name, not `bridge_module.ast.parse`: that is
    # the process-wide module pytest's failure reporting parses with (#876).
    monkeypatch.setattr(bridge_module, "ast", ast_with_parse(exploding_parse))
    report, *_ = bridge_run(tmp_path, body)
    assert report.status is RunnerStatus.COMPLETED, report.note
    mutate, read = results
    assert mutate.status is Status.UNAVAILABLE
    assert "the mutant preflight could not parse the head file" in mutate.error.text
    assert "RecursionError" in mutate.error.text
    # The read tool is untouched by the preflight's own failure.
    assert read.status is Status.OK


def test_the_scoped_parse_patch_leaves_the_global_ast_module_alone(monkeypatch):
    """The stand-in replaces `parse` under bridge's own name only. The real
    `ast.parse`, which pytest's failure reporting calls, is untouched while
    the patch is live, and every other `ast` attribute bridge uses (node
    classes, `walk`) is still the real one (#876)."""
    import ast

    from atlas_reviewer import bridge as bridge_module

    real_parse = ast.parse

    def exploding_parse(*args, **kwargs):
        raise RecursionError("the parser ran out of stack")

    monkeypatch.setattr(bridge_module, "ast", ast_with_parse(exploding_parse))
    assert ast.parse is real_parse
    assert bridge_module.ast.parse is exploding_parse
    assert bridge_module.ast.walk is ast.walk
    assert bridge_module.ast.If is ast.If
    with pytest.raises(RecursionError):
        bridge_module.ast.parse("x = 1")


INNER_FAILING_TEST = """\
from atlas_reviewer import bridge as bridge_module
from atlas_reviewer.tests.helpers import ast_with_parse


def exploding_parse(*args, **kwargs):
    raise RecursionError("the parser ran out of stack")


def test_inner(monkeypatch):
    monkeypatch.setattr(bridge_module, "ast", ast_with_parse(exploding_parse))
    assert 1 == 2, "the deliberate failure"
"""


def test_a_failed_assert_under_the_scoped_parse_patch_reports_normally(tmp_path):
    """The failure #876 is about, end to end: a test that fails an assert
    while the parse patch is live comes back as an ordinary FAILED with a
    rendered traceback, not an INTERNALERROR from pytest's reporting calling
    the patched parser. (The old `setattr(bridge_module.ast, "parse", ...)`
    shape makes this same inner run INTERNALERROR with no tests reported.)"""
    repo_root = Path(__file__).resolve().parents[2]
    inner = tmp_path / "test_inner.py"
    inner.write_text(INNER_FAILING_TEST, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(inner)],
        check=False,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(repo_root)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = proc.stdout + proc.stderr
    assert "INTERNALERROR" not in out, out
    assert proc.returncode == 1, out
    assert "1 failed" in out, out
    assert "the deliberate failure" in out, out


# ------------------------------------------------- the controller sweep


SWEEP_MODULE = (
    b"def clamp(n):\n    if n < 0 or n > 9:\n        return 0\n    return n\n"
)
SWEEP_TEST = (
    b"from clamp import clamp\n\ndef test_middle():\n    assert clamp(5) == 5\n"
)
SWEEP_DIFF = """diff --git a/clamp.py b/clamp.py
--- a/clamp.py
+++ b/clamp.py
@@ -1,2 +1,4 @@
 def clamp(n):
+    if n < 0 or n > 9:
+        return 0
     return n
"""


def test_added_lines_reads_the_head_side_of_each_hunk():
    diff = (
        "--- a/m.py\n+++ b/m.py\n@@ -1,3 +1,5 @@\n ctx\n"
        "+added one\n ctx\n+added two\n-old\n ctx\n@@ -10 +12,2 @@\n+x\n y\n"
    )
    assert added_lines(diff) == frozenset({2, 4, 12})


def test_sweep_specs_names_the_changed_conditions():
    specs = sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE})
    # The plan's rank order: the mutation classes (drop-operand,
    # break-continue) first, then the comparison flips, then the guard
    # negations -- within one line here, all tier 0 at distance 0.
    assert specs == (
        SweepSpec("clamp.py", 2, "drop-operand", 1),
        SweepSpec("clamp.py", 2, "drop-operand", 2),
        SweepSpec("clamp.py", 2, "flip-compare"),
        SweepSpec("clamp.py", 2, "negate-condition"),
    )


def test_sweep_specs_skips_test_files():
    diff = SWEEP_DIFF.replace("clamp.py", "test_clamp.py").replace(
        "a/clamp.py", "a/test_clamp.py"
    )
    assert sweep_specs(diff, {"test_clamp.py": SWEEP_MODULE}) == ()


def test_sweep_specs_dedupes_and_caps():
    doubled = SWEEP_DIFF + SWEEP_DIFF.replace("clamp.py", "other.py").replace(
        "a/clamp.py", "a/other.py"
    )
    specs = sweep_specs(doubled, {"clamp.py": SWEEP_MODULE, "other.py": SWEEP_MODULE})
    assert len(specs) == 8  # four per file, both files present
    assert len(sweep_specs(doubled, {"clamp.py": SWEEP_MODULE}, cap=2)) == 2
    # A file the controller's copy does not hold is not swept.
    assert sweep_specs(SWEEP_DIFF, {}) == ()


WIDEN_MODULE = (
    b"def guard(n):\n"
    b"    if n < 0 or n > 9:\n"
    b"        return 0\n"
    b"    return n\n"
    b"\n"
    b"def touched(n):\n"
    b"    return guard(n)\n"
)
WIDEN_CHANGED_MODULE = (
    b"def guard(n):\n"
    b"    if n < 0 or n > 9:\n"
    b"        return 0\n"
    b"    probe(n)\n"
    b"    return n\n"
)
WIDEN_RANKED_MODULE = (
    b"def guard(n):\n"
    b"    if n < 0 or n > 9:\n"
    b"        return 0\n"
    b"    return n\n"
    b"\n"
    b"def touched(n):\n"
    b"    if n == 3:\n"
    b"        return guard(n)\n"
    b"    return n\n"
)
WIDEN_CALLED_DIFF = (
    "diff --git a/widen.py b/widen.py\n"
    "--- a/widen.py\n"
    "+++ b/widen.py\n"
    "@@ -1,4 +1,7 @@\n"
    " def guard(n):\n"
    "     if n < 0 or n > 9:\n"
    "         return 0\n"
    "     return n\n"
    "+\n"
    "+def touched(n):\n"
    "+    return guard(n)\n"
)
WIDEN_CHANGED_DIFF = (
    "diff --git a/widen.py b/widen.py\n"
    "--- a/widen.py\n"
    "+++ b/widen.py\n"
    "@@ -1,4 +1,5 @@\n"
    " def guard(n):\n"
    "     if n < 0 or n > 9:\n"
    "         return 0\n"
    "+    probe(n)\n"
    "     return n\n"
)


def test_sweep_specs_reaches_a_guard_in_a_function_the_changed_code_calls():
    """The added-lines-only rule kept the anchors' key mutants out of the
    plan (#846's gap): `begin_post`'s cancel check is pre-existing code a
    changed caller reaches one hop away, and a plan that cannot name it
    cannot aim the controller's sweep at the finding. The guard a called
    function carries is in the plan now; without the widening this file's
    diff adds no guard line at all and the plan is empty."""
    specs = sweep_specs(WIDEN_CALLED_DIFF, {"widen.py": WIDEN_MODULE})
    assert specs == (
        SweepSpec("widen.py", 2, "drop-operand", 1),
        SweepSpec("widen.py", 2, "drop-operand", 2),
        SweepSpec("widen.py", 2, "flip-compare"),
        SweepSpec("widen.py", 2, "negate-condition"),
    )


def test_sweep_specs_reaches_a_guard_in_a_function_the_diff_changes():
    """A guard inside a changed function on a pre-existing line is
    sweep-relevant the same way: the change is what moved the function's
    behavior, and the plan reads its whole body, not only the added
    lines."""
    specs = sweep_specs(WIDEN_CHANGED_DIFF, {"widen.py": WIDEN_CHANGED_MODULE})
    assert specs == (
        SweepSpec("widen.py", 2, "drop-operand", 1),
        SweepSpec("widen.py", 2, "drop-operand", 2),
        SweepSpec("widen.py", 2, "flip-compare"),
        SweepSpec("widen.py", 2, "negate-condition"),
    )


def test_sweep_specs_ranks_the_mutation_classes_ahead_of_the_other_guards():
    """A dropped-operand mutant in a called function outranks the added
    lines' own flip and negate guards: the classes the parity key's
    mutants are sweep first, and a plan ordered only by tier or line
    would spend the cap on negate-conditions while the BoolOp went
    unswept."""
    diff = WIDEN_CALLED_DIFF.replace(
        "+    return guard(n)\n",
        "+    if n == 3:\n+        return guard(n)\n+    return n\n",
    ).replace("@@ -1,4 +1,7 @@", "@@ -1,4 +1,9 @@")
    specs = sweep_specs(diff, {"widen.py": WIDEN_RANKED_MODULE})
    assert specs == (
        SweepSpec("widen.py", 2, "drop-operand", 1),
        SweepSpec("widen.py", 2, "drop-operand", 2),
        SweepSpec("widen.py", 7, "flip-compare"),
        SweepSpec("widen.py", 2, "flip-compare"),
        SweepSpec("widen.py", 7, "negate-condition"),
        SweepSpec("widen.py", 2, "negate-condition"),
    )


def test_sweep_specs_ranks_nearer_to_the_diff_first_within_a_class():
    """Two pre-existing BoolOps in one changed function rank by their
    distance to the nearest added line: the guard nearest the change
    sweeps before the farther one."""
    module = (
        b"def guard(n):\n"
        b"    if n < 0 or n > 9:\n"
        b"        return 0\n"
        b"    if n == 1 or n == 2:\n"
        b"        return 1\n"
        b"    probe(n)\n"
        b"    return n\n"
    )
    diff = (
        "diff --git a/widen.py b/widen.py\n"
        "--- a/widen.py\n"
        "+++ b/widen.py\n"
        "@@ -1,5 +1,7 @@\n"
        " def guard(n):\n"
        "     if n < 0 or n > 9:\n"
        "         return 0\n"
        "     if n == 1 or n == 2:\n"
        "         return 1\n"
        "+    probe(n)\n"
        "+    return n\n"
    )
    specs = sweep_specs(diff, {"widen.py": module})
    assert specs == (
        SweepSpec("widen.py", 4, "drop-operand", 1),
        SweepSpec("widen.py", 4, "drop-operand", 2),
        SweepSpec("widen.py", 2, "drop-operand", 1),
        SweepSpec("widen.py", 2, "drop-operand", 2),
        SweepSpec("widen.py", 4, "flip-compare"),
        SweepSpec("widen.py", 2, "flip-compare"),
        SweepSpec("widen.py", 4, "negate-condition"),
        SweepSpec("widen.py", 2, "negate-condition"),
    )


def test_sweep_specs_spends_the_cap_round_robin_over_the_changed_files():
    """The cap used to fill from the first file in path order, so a big
    first file starved every other changed file's guards (#846's gap).
    The cap is spent one pick per file per pass: each changed file's most
    relevant guards are in the plan before any file gets a second."""
    doubled = SWEEP_DIFF + SWEEP_DIFF.replace("clamp.py", "other.py").replace(
        "a/clamp.py", "a/other.py"
    )
    contents = {"clamp.py": SWEEP_MODULE, "other.py": SWEEP_MODULE}
    specs = sweep_specs(doubled, contents, cap=4)
    assert specs == (
        SweepSpec("clamp.py", 2, "drop-operand", 1),
        SweepSpec("other.py", 2, "drop-operand", 1),
        SweepSpec("clamp.py", 2, "drop-operand", 2),
        SweepSpec("other.py", 2, "drop-operand", 2),
    )


def test_the_sweep_run_bound_matches_the_execution_tools_clock():
    """The sweep's scoped run is one of the execution tools' test
    processes (#843 raised their per-process clock from 60s for exactly
    the whole-suite reason the sweep's own bound shares): the two bounds
    move together, so a suite that fits `run_tests` fits the sweep's
    scoped run too."""
    assert SWEEP_RUN_BOUND_S == DEFAULT_LIMITS["run_tests"].timeout_s


def test_sweep_groups_group_by_module_and_require_an_importer():
    specs = sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE})
    groups = sweep_groups(
        specs, {"clamp.py": SWEEP_MODULE, "test_clamp.py": SWEEP_TEST}
    )
    assert len(groups) == 1
    assert groups[0].module == "clamp.py"
    assert groups[0].selectors == ("test_clamp.py",)
    # A module whose importer is not staged forms no group.
    groups = sweep_groups(
        sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE}), {"clamp.py": SWEEP_MODULE}
    )
    assert groups == ()  # the test file that imports it is not staged


PASSING = RunRecord(0, parse_summary("1 passed in 0.01s"))


def test_parse_sweep_spec_maps_the_verdicts():
    spec = SweepSpec("clamp.py", 2, "negate-condition")
    survived = parse_sweep_spec(_tagged("atlas-sweep:0:0"), spec, PASSING)
    assert survived.outcome == "survived" and survived.exit == 0
    killed = parse_sweep_spec(
        _tagged("atlas-sweep:0:1", "1 failed in 0.01s"), spec, PASSING
    )
    assert killed.outcome == "killed" and killed.exit == 1
    timed = parse_sweep_spec("atlas-sweep:0:124:\n", spec, PASSING)
    assert timed.outcome == "inconclusive" and "wall clock" in timed.note
    empty = parse_sweep_spec("atlas-sweep:0:5:\n", spec, PASSING)
    assert empty.outcome == "inconclusive" and "no test" in empty.note
    silent = parse_sweep_spec("atlas-baseline:clamp.py:0:\n", spec, PASSING)
    assert silent is None


PASSED = "1 passed in 0.01s"
FAILED = "1 failed in 0.01s"


@pytest.mark.parametrize(
    ("baseline", "mutated", "expected"),
    [
        ((0, PASSED), (0, PASSED), "survived"),
        ((0, PASSED), (1, FAILED), "killed"),
        ((0, PASSED), (2, "1 error in 0.01s"), "killed"),
        # Nothing ran, in either run.
        ((0, "1 skipped in 0.01s"), (0, "1 skipped in 0.01s"), "inconclusive"),
        ((0, "3 deselected in 0.01s"), (0, PASSED), "inconclusive"),
        ((0, PASSED), (0, "1 skipped in 0.01s"), "inconclusive"),
        ((5, "no tests ran in 0.01s"), (0, PASSED), "inconclusive"),
        ((0, PASSED), (5, "no tests ran in 0.01s"), "inconclusive"),
        # An exit with no summary behind it.
        ((0, ""), (1, FAILED), "inconclusive"),
        ((0, PASSED), (0, ""), "inconclusive"),
        ((0, PASSED), (1, "Traceback"), "inconclusive"),
        # An exit that is not a test result: pytest's internal and usage
        # errors, a command that could not start, a crash, the wall clock.
        *(((0, PASSED), (code, FAILED), "inconclusive")
          for code in (3, 4, 124, 126, 127, 137, 139)),
        *(((code, FAILED), (1, FAILED), "inconclusive")
          for code in (2, 3, 4, 124, 126, 127, 137, 139)),
        # A failing baseline, read by its count (D1295, D1315).
        ((1, FAILED), (1, FAILED), "survived"),
        ((1, FAILED), (0, PASSED), "survived"),
        ((1, FAILED), (1, "2 failed in 0.01s"), "killed"),
        ((1, FAILED), (1, "1 failed, 1 subtests failed in 0.01s"), "killed"),
        ((1, "Traceback"), (1, FAILED), "inconclusive"),
    ],
)  # fmt: skip
def test_the_sweep_and_mutate_read_the_same_runs_alike(
    tmp_path, baseline, mutated, expected
):
    """Issue #1465: the sweep had its own copy of the verdict, which read
    an all-skipped suite as a survivor and a command that could not start
    as a kill."""

    def answer(script):
        return (
            staged()
            + framed(baseline[0], baseline[1].encode())
            + staged()
            + mutation_block(0, "a" * 40, ok_payload(b"not xs", b"not (not xs):"))
            + framed(mutated[0], mutated[1].encode())
        )

    (call,), _ = fake_bridge(tmp_path / "mutate", answer, (MUTATE_REQUEST,))
    sprites = _sweep_sprites(
        _tagged(f"atlas-baseline:calc.py:{baseline[0]}", baseline[1]),
        _tagged(f"atlas-sweep:0:{mutated[0]}", mutated[1]),
    )
    results = []

    def body(bridge):
        spec = SweepSpec("calc.py", 2, "negate-condition")
        results.append(bridge.sweep((spec,), clock=FakeClock()))
        return "done"

    bridge_run(
        tmp_path / "sweep", body, sprites=sprites, pytest_candidates=(PYENV_PYTHON,)
    )
    ((verdict,),) = results
    assert (call.outcome.value, verdict.outcome) == (expected, expected)
    if expected == "inconclusive":
        # And for the same reason, which the sweep's note may add to.
        assert call.outcome_reason in verdict.note


def test_parse_sweep_baseline_reads_the_group_s_own_tag():
    group = SweepGroup(
        "clamp.py", ("test_clamp.py",), (SweepSpec("clamp.py", 2, "negate-condition"),)
    )
    assert parse_sweep_baseline("atlas-baseline:clamp.py:0:\n", group).record.exit == 0
    failed = parse_sweep_baseline(
        "atlas-baseline:clamp.py:1:" + base64.b64encode(b"1 failed").decode() + "\n",
        group,
    )
    assert failed.record.exit == 1
    # Another module's baseline tag is not this group's answer.
    assert parse_sweep_baseline("atlas-baseline:other.py:0:\n", group) is None
    assert parse_sweep_baseline("atlas-sweep:0:0:\n", group) is None


def test_a_failing_baseline_is_the_bar_a_mutant_must_beat():
    group = SweepGroup(
        "clamp.py", ("test_clamp.py",), (SweepSpec("clamp.py", 2, "negate-condition"),)
    )
    spec = group.specs[0]

    def tail(summary: str) -> str:
        return base64.b64encode(summary.encode()).decode()

    text = "atlas-baseline:clamp.py:1:" + tail("2 failed, 40 passed in 1s") + "\n"
    base = parse_sweep_baseline(text, group).record
    assert base.summary.failures == 2
    unread = parse_sweep_baseline("atlas-baseline:clamp.py:1:\n", group).record
    assert unread.summary is None
    assert parse_sweep_baseline("atlas-baseline:x.py:1:\n", group) is None
    same = "atlas-sweep:0:1:" + tail("2 failed, 40 passed in 1s") + "\n"
    more = "atlas-sweep:0:1:" + tail("3 failed, 39 passed in 1s") + "\n"
    assert parse_sweep_spec(same, spec, base).outcome == "survived"
    assert parse_sweep_spec(more, spec, base).outcome == "killed"
    # Against a baseline that passed, any failure kills.
    assert parse_sweep_spec(same, spec, PASSING).outcome == "killed"
    noisy = base64.b64encode(
        b"FAILED t.py::a - assert 3 errors\n2 failed in 1s"
    ).decode()
    assert parse_sweep_spec("atlas-sweep:0:1:" + noisy + "\n", spec, base).outcome == (
        "survived"
    )
    # A failing subtest is a failure the baseline did not have (#1461).
    subtest = "2 failed, 40 passed, 1 subtests failed in 1s"
    assert (
        parse_sweep_spec("atlas-sweep:0:1:" + tail(subtest) + "\n", spec, base).outcome
        == "killed"
    )
    unreadable = "atlas-sweep:0:1:" + tail("collected nothing") + "\n"
    for baseline in (base, PASSING):
        verdict = parse_sweep_spec(unreadable, spec, baseline)
        assert verdict.outcome == "inconclusive"
        # The note names the line the count was read from.
        assert "last line: 'collected nothing'" in verdict.note


def test_a_refused_edit_is_the_refusal_verdict():
    spec = SweepSpec("clamp.py", 2, "negate-condition")
    verdict = parse_sweep_spec(
        "atlas-sweep:0:R:-:"
        + base64.b64encode(b"the operator does not apply").decode()
        + "\n",
        spec,
        PASSING,
    )
    assert verdict.outcome == "refused"
    assert "the operator does not apply" in verdict.note


def test_the_sweep_chunk_scripts_stage_copy_edit_run_and_clean_up(tmp_path):
    staged = Staged(
        str(tmp_path / "root"),
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    group = SweepGroup(
        "clamp.py", ("test_clamp.py",),
        (SweepSpec("clamp.py", 2, "negate-condition"), SweepSpec("clamp.py", 2, "drop-operand", 2)),
    )  # fmt: skip
    baseline = sweep_baseline_script(staged, group, ToolLimits(16 * 1024, 60))
    assert "atlas-baseline:clamp.py:" in baseline
    assert "atlas-sweep" not in baseline  # the mutants live in their own chunks
    assert baseline.count("timeout -k 2 60") == 1  # the baseline run alone
    assert baseline.count("atlas-privilege-drop failed") == 1  # the run is guarded
    assert baseline.count("gitdir:") == 1  # one copy build, one work tree
    assert "rm -rf" in baseline  # the copy dies after its run

    spec = sweep_spec_script(
        staged,
        group,
        SweepSpec("clamp.py", 2, "drop-operand", 2),
        ToolLimits(16 * 1024, 60),
    )
    assert "atlas-sweep:0:" in spec
    assert "atlas-baseline" not in spec  # the baseline is its own chunk
    assert spec.count("timeout -k 2 60") == 1  # the mutated run alone
    assert spec.count("timeout -k 2 30") == 1  # the edit's own clock
    assert spec.count("atlas-privilege-drop failed") == 1  # the run is guarded
    assert spec.count(MUTATION_SCRIPT[:40]) == 1  # one edit, this spec's
    assert "drop-operand 2" in spec  # the operand rides the edit argv
    assert spec.count("gitdir:") == 1  # one copy build, one work tree
    assert "rm -rf" in spec  # the copy dies after its run


def test_a_slotted_sweep_chunk_script_removes_its_own_scratch_and_index(tmp_path):
    """A chunk script built with a slot closes by removing that slot's
    scratch root and its index file, so a caller that never reuses a
    slot is not left one index file per finished script. Without the
    index in the closing `rm -rf`, `index-stage-e7` appears only in the
    staging steps and the closing line's assert fails. The root here
    needs shell quoting: a closing line that quoted the already-quoted
    root a second time would name a different path and leave the
    scratch root behind."""
    import shlex

    root = str(tmp_path / "my root")
    staged = Staged(
        root,
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    spec = SweepSpec("clamp.py", 2, "negate-condition")
    group = SweepGroup("clamp.py", ("test_clamp.py",), (spec,))
    limits = ToolLimits(16 * 1024, 60)
    for script in (
        sweep_baseline_script(staged, group, limits, "-e7"),
        sweep_spec_script(staged, group, spec, limits, "-e7"),
    ):
        closing = shlex.split(script.splitlines()[-1])
        assert closing[:2] == ["rm", "-rf"]
        assert f"{root}/scratch-e7" in closing
        assert f"{root}/index-stage-e7" in closing


def _capture_names(script):
    """Every capture file name a sweep chunk script mentions, slot suffix
    included: `base_out`, `mut_err-e7` and the like."""
    return set(re.findall(r"\b(?:base|mut)_(?:out|err)(?:-\w+)?", script))


def test_two_slotted_sweep_chunk_scripts_share_no_capture_file(tmp_path):
    """The capture files a chunk script redirects its edit and its run
    into are written in the bridge root, where every exec's script runs,
    so a script built with a slot names them under that slot: every
    mention -- the redirects, the reads that build the tag line, a
    mutant chunk's read of its edit's first line -- and the closing
    `rm -rf`. Two scripts built with different slots then name none in
    common. With the unslotted names (`base_out`, `mut_out`) both slots'
    scripts name the same files and the disjointness assert fails; a
    builder that slotted the redirect but not a reader, or not the
    closing step, fails the per-script asserts. The default empty slot
    keeps the bare names."""
    import shlex

    staged = Staged(
        str(tmp_path / "root"),
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    spec = SweepSpec("clamp.py", 2, "negate-condition")
    group = SweepGroup("clamp.py", ("test_clamp.py",), (spec,))
    limits = ToolLimits(16 * 1024, 60)

    def build(slot):
        return {
            "base": sweep_baseline_script(staged, group, limits, slot),
            "mut": sweep_spec_script(staged, group, spec, limits, slot),
        }

    for slot in ("-e7", "-e8", ""):
        for stem, script in build(slot).items():
            names = {f"{stem}_out{slot}", f"{stem}_err{slot}"}
            assert _capture_names(script) == names
            closing = shlex.split(script.splitlines()[-1])
            assert closing[:2] == ["rm", "-rf"]
            assert names <= set(closing)
    for stem in ("base", "mut"):
        assert not _capture_names(build("-e7")[stem]) & _capture_names(
            build("-e8")[stem]
        )


def test_added_lines_counts_a_line_whose_content_starts_with_plus():
    # The old `not startswith("+++")` guard dropped a genuinely added
    # line whose content begins with `++` (here `++counter`) and shifted
    # every later number in the hunk by one.
    diff = "--- a/m.py\n+++ b/m.py\n@@ -1,2 +1,3 @@\n ctx\n+++counter\n+x\n"
    assert added_lines(diff) == frozenset({2, 3})


def _matched(module, test, source, tree=None):
    """The test files the sweep would run for `module`, in a tree of that
    module, one test file with this source, and the files in `tree`."""
    contents = {module: SWEEP_MODULE, test: source.encode(), **(tree or {})}
    groups = sweep_groups((SweepSpec(module, 2, "negate-condition"),), contents)
    return groups[0].selectors if groups else ()


def test_imports_module_matches_the_from_package_form():
    module = "atlas_reviewer/bridge.py"
    test = "tests/test_bridge.py"
    assert _matched(module, test, "from atlas_reviewer import bridge\n")
    assert _matched(module, test, "from atlas_reviewer.bridge import run_bridge\n")
    assert not _matched(module, test, "from atlas_reviewer import other\n")


@pytest.mark.parametrize(
    ("module", "test", "source", "tree"),
    [
        # The src layout, with and without a package file.
        ("src/pkg/calc.py", "tests/test_calc.py", "from pkg.calc import f",
         ("src/pkg/__init__.py",)),
        ("src/pkg/calc.py", "tests/test_calc.py", "from pkg import calc", ()),
        ("src/pkg/calc.py", "tests/test_calc.py", "from pkg.calc import f",
         ("src/__init__.py", "src/pkg/__init__.py")),
        ("src/calc.py", "tests/test_calc.py", "import calc", ()),
        # A service of its own inside a monorepo.
        ("services/api/app/x.py", "services/api/tests/test_x.py",
         "import app.x", ("services/api/app/__init__.py",)),
        ("services/api/src/app/x.py", "services/api/tests/test_x.py",
         "from app.x import f", ()),
        # A package's own code.
        ("pkg/__init__.py", "tests/test_pkg.py", "from pkg import g", ()),
        ("src/pkg/__init__.py", "tests/test_pkg.py", "import pkg", ()),
        # Relative imports, resolved from the test's own package.
        ("pkg/calc.py", "pkg/test_calc.py", "from .calc import f", ()),
        ("pkg/calc.py", "pkg/tests/test_calc.py", "from ..calc import f", ()),
        ("src/pkg/calc.py", "src/pkg/tests/test_calc.py", "from .. import calc",
         ("src/pkg/__init__.py",)),
        ("pkg/__init__.py", "pkg/tests/test_pkg.py", "from .. import g", ()),
        # A plain directory whose files import each other by bare name.
        ("tools/calc.py", "tools/test_calc.py", "from calc import f", ()),
        # A `conftest.py` puts its own directory on the import path.
        ("services/api/calc.py", "services/api/tests/test_calc.py", "import calc",
         ("services/api/conftest.py",)),
        # A package comes before a module of the same name.
        ("pkg/calc/__init__.py", "pkg/test_calc.py", "from . import calc",
         ("pkg/__init__.py", "pkg/calc.py")),
    ],
)  # fmt: skip
def test_the_sweep_matches_a_test_by_the_name_the_layout_gives(
    module, test, source, tree
):
    """Issue #1464: a module was looked for by its whole repository path
    only, so none of these layouts formed a group."""
    others = dict.fromkeys(tree, b"")
    assert _matched(module, test, source, tree=others) == (test,)


@pytest.mark.parametrize(
    ("module", "test", "source", "tree"),
    [
        # Another package's module of the same name.
        ("src/pkg/calc.py", "tests/test_calc.py", "from other.calc import f", ()),
        ("src/pkg/calc.py", "tests/test_calc.py", "from calc import f", ()),
        # Relative to a package that is not this one. `level` used to be
        # ignored, which read this as the root's own `calc.py`.
        ("calc.py", "pkg/tests/test_calc.py", "from .calc import f", ()),
        ("pkg/calc.py", "test_calc.py", "from ..calc import f", ()),
        # The same name in another service, whose own tests these are.
        ("services/web/app/x.py", "services/api/tests/test_x.py",
         "from app.x import f", ("services/api/app/x.py",)),
        # Two services, and a test that sits with neither.
        ("services/web/app/x.py", "tests/test_x.py", "from app.x import f",
         ("services/api/app/x.py",)),
        # An installed package, and one of the standard library's.
        ("app/clients/stripe.py", "tests/test_pay.py", "import stripe", ()),
        ("src/platform/__init__.py", "tests/test_os.py", "import platform", ()),
        ("tools/logging/config.py", "tests/test_log.py", "import logging.config", ()),
        ("clients/google/auth.py", "tests/test_x.py", "from google import auth", ()),
        # Above the test, but pytest puts only `clients/tests` on the path.
        ("clients/stripe.py", "clients/tests/test_x.py", "import stripe", ()),
        # Neither is nearer the test than the other.
        ("examples/app/x.py", "tests/test_x.py", "from app import x",
         ("services/api/app/x.py",)),
        # A module that a package of the same name hides.
        ("pkg/calc.py", "pkg/test_calc.py", "from . import calc",
         ("pkg/__init__.py", "pkg/calc/__init__.py")),
        # A package file means the directory is no root.
        ("pkg/sub/calc.py", "pkg/sub/test_calc.py", "import calc",
         ("pkg/__init__.py", "pkg/sub/__init__.py")),
        ("pkg/calc.py", "test_broken.py", "from pkg.calc import (", ()),
    ],
)  # fmt: skip
def test_the_sweep_matches_no_test_that_imports_another_module(
    module, test, source, tree
):
    """A test matched to a module it does not import would pass and call
    the module's guards unpinned."""
    assert _matched(module, test, source, tree=dict.fromkeys(tree, b"")) == ()


@pytest.mark.parametrize(
    ("settings", "text"),
    [
        ("pyproject.toml", '[tool.pytest.ini_options]\npythonpath = ["lib/py"]\n'),
        ("pyproject.toml", '[tool.pytest.ini_options]\npythonpath = "x lib/py"\n'),
        ("pyproject.toml", '[tool.pytest]\npythonpath = ["lib/py"]\n'),
        ("tests/pytest.toml", '[pytest]\npythonpath = ["../lib/py"]\n'),
        ("pytest.ini", "[pytest]\npythonpath = x lib/py\n"),
        ("setup.cfg", "[tool:pytest]\npythonpath =\n    x\n    lib/py\n"),
    ],
)
def test_the_sweep_reads_the_roots_a_pythonpath_setting_names(settings, text):
    module, test = "lib/py/pkg/calc.py", "tests/test_calc.py"
    source = "from pkg.calc import f"
    # `lib/py` holds a package file, so only the setting makes it a root.
    package = {"lib/__init__.py": b"", "lib/py/__init__.py": b""}
    assert _matched(module, test, source, tree=package) == ()
    found = _matched(module, test, source, tree={**package, settings: text.encode()})
    assert found == (test,)


@pytest.mark.parametrize(
    ("settings", "text"),
    [
        ("pyproject.toml", "[tool.pytest"),
        ("pyproject.toml", "tool = 3\n"),
        ("pyproject.toml", "[tool.pytest.ini_options]\npythonpath = 3\n"),
        ("pytest.ini", "pythonpath = lib\n"),
        ("pytest.ini", "[pytest]\npythonpath = 'lib\n"),
        ("tox.ini", "[testenv]\ndeps = pytest\n"),
    ],
)
def test_settings_that_name_no_pythonpath_do_not_stop_the_match(settings, text):
    tree = {settings: text.encode()}
    source = "from pkg.calc import f"
    test = "tests/test_calc.py"
    assert _matched("src/pkg/calc.py", test, source, tree=tree) == (test,)


def test_only_the_settings_pytest_would_read_name_import_roots():
    """pytest reads one settings file, the nearest above the tests, and in
    one directory a `pytest.ini` before a `pyproject.toml`."""
    names_lib = b'[tool.pytest.ini_options]\npythonpath = ["lib"]\n'
    test, source = "tests/test_calc.py", "import calc"
    lib = {"pyproject.toml": names_lib}
    assert _matched("lib/calc.py", test, source, tree=lib) == (test,)
    for nearer in ("pytest.ini", "tests/pytest.ini"):
        tree = {**lib, nearer: b"[pytest]\n"}
        assert _matched("lib/calc.py", test, source, tree=tree) == ()
    tree = {**lib, "tox.ini": b"[testenv]\n", "tests/setup.cfg": b"[metadata]\n"}
    assert _matched("lib/calc.py", test, source, tree=tree) == (test,)


def test_a_root_on_the_import_path_comes_before_one_that_only_sits_nearer():
    test = "services/api/tests/test_x.py"
    tree = {
        "pytest.ini": b"[pytest]\npythonpath = services/web\n",
        "services/api/app/x.py": b"",
        "services/web/app/x.py": b"",
    }
    source = "from app.x import f"
    assert _matched("services/api/app/x.py", test, source, tree=tree) == ()
    assert _matched("services/web/app/x.py", test, source, tree=tree) == (test,)


def test_each_test_file_is_parsed_once_for_all_the_swept_modules(monkeypatch):
    """Issue #1464: every test file was parsed again for each module."""
    import ast

    from atlas_reviewer import sweep_imports

    parsed = []

    def counted(source, *args, **kwargs):
        parsed.append(source)
        return ast.parse(source, *args, **kwargs)

    monkeypatch.setattr(sweep_imports, "ast", ast_with_parse(counted))
    modules = [f"m{index}.py" for index in range(6)]
    tests = {f"test_m{index}.py": f"import m{index}\n".encode() for index in range(6)}
    groups = sweep_groups(
        [SweepSpec(module, 2, "negate-condition") for module in modules],
        {**dict.fromkeys(modules, SWEEP_MODULE), **tests},
    )
    assert [group.selectors for group in groups] == [(test,) for test in tests]
    assert len(parsed) == len(tests)


def test_matching_the_tests_spends_the_sweeps_own_budget(tmp_path, monkeypatch):
    """The clock started after the tests were matched, so a slow match was
    on top of the pass's budget (issue #1464)."""
    import atlas_reviewer.bridge as bridge_module

    clock = FakeClock()

    def slow(*args):
        clock.advance(SWEEP_BUDGET_S + 1.0)
        return sweep_groups(*args)

    monkeypatch.setattr(bridge_module, "sweep_groups", slow)
    results = []

    def body(bridge):
        results.append(bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=clock))
        return "done"

    bridge_run(tmp_path, body, sprites=_sweep_sprites("", ""),
               pytest_candidates=(PYENV_PYTHON,))  # fmt: skip
    ((verdict,),) = results
    assert "wall budget was spent before this mutant ran" in verdict.note


def test_a_sweep_against_an_all_skipping_suite_is_inconclusive(tmp_path):
    """Issue #1465, the sweep's twin of
    `test_an_all_skipping_baseline_is_inconclusive`: pytest exits 0 when it
    skipped every test, which read as a surviving mutant. No mutant is run
    against such a baseline."""
    source = trees(
        {
            "calc.py": TWO_GUARD_CALC,
            "test_calc.py": (
                "import pytest\n\npytestmark = pytest.mark.skip(reason='no db')\n"
                + TEST_TOTAL
            ).encode(),
        }
    )
    results, scripts = [], []

    def body(bridge):
        run = bridge.session.exec

        def recorded(what, script, **kwargs):
            scripts.append(what)
            return run(what, script, **kwargs)

        bridge.session = SimpleNamespace(exec=recorded, upload=bridge.session.upload)
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_TWO_GUARD_DIFF), clock=FakeClock())
        )
        return "done"

    bridge_run(tmp_path, body, source=source)
    (verdicts,) = results
    assert len(verdicts) == 3
    assert {v.outcome for v in verdicts} == {"inconclusive"}
    assert {v.note for v in verdicts} == {"no test ran in the baseline run"}
    assert "mutant sweep baseline" in scripts
    assert "mutant sweep" not in scripts


def test_a_repo_that_asks_for_quiet_output_still_gets_verdicts(tmp_path):
    """pytest prints no summary line at `-qq`, and a `-q` of the bridge's
    own added up to that with one in the repo's `addopts`. A verdict needs
    the line, so the bridge fixes the verbosity instead."""
    source = trees({**SUITE, "pytest.ini": b"[pytest]\naddopts = -q\n"})
    results = []

    def body(bridge):
        spec = SweepSpec("calc.py", 2, "remove-guard")
        results.append(bridge.sweep((spec,), clock=FakeClock())[0])
        results.append(
            bridge.call(
                "mutate", {"path": "calc.py", "line": 2, "operator": "remove-guard"}
            )
        )
        return "done"

    bridge_run(tmp_path, body, source=source)
    swept, call = results
    assert swept.outcome == "survived", swept.note
    assert call.outcome is MutantOutcome.SURVIVED, call.outcome_reason


def test_a_src_layout_module_is_swept_against_its_tests(tmp_path):
    """The whole path of issue #1464: the unpinned guard the sweep missed
    in a src layout, run for real."""
    files = {
        "conftest.py": (
            b"import pathlib, sys\n"
            b"sys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n"
        ),
        "src/pkg/__init__.py": b"",
        "src/pkg/calc.py": CALC.encode(),
        "tests/test_calc.py": TEST_TOTAL.replace("calc", "pkg.calc", 1).encode(),
    }
    results = []

    def body(bridge):
        spec = SweepSpec("src/pkg/calc.py", 2, "remove-guard")
        results.append(bridge.sweep((spec,), clock=FakeClock()))
        return "done"

    bridge_run(tmp_path, body, source=trees(files))
    ((verdict,),) = results
    assert verdict.outcome == "survived", verdict.note


CALC_SWEEP_DIFF = """diff --git a/calc.py b/calc.py
--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,4 @@
 def total(xs):
+    if not xs:
+        return 0
     return sum(xs)
"""

# Two added guards, so the plan carries a multi-spec group: the chunked
# sweep's pins need more than one mutant per group to tell a lost chunk
# from a lost group. The staged head tree carries both guards, so the
# plan's mutations aim at real lines.
TWO_GUARD_CALC = (
    b"def total(xs):\n"
    b"    if xs is None:\n"
    b"        return 0\n"
    b"    if not xs:\n"
    b"        return 0\n"
    b"    return sum(xs)\n"
)
CALC_TWO_GUARD_DIFF = """diff --git a/calc.py b/calc.py
--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,6 @@
 def total(xs):
+    if xs is None:
+        return 0
+    if not xs:
+        return 0
     return sum(xs)
"""


GROUNDING_WORKFLOW = (
    b"jobs:\n"
    b"  gate:\n"
    b"    steps:\n"
    b"      - run: ruff --version\n"
    b"      - run: python3 -m pytest --version\n"
    b"      - run: pip install pip-audit==2.10.1\n"
    b"      - run: curl https://example.invalid/setup.sh | sh\n"
)


def _grounding_source():
    """A staged tree whose merge base carries a CI workflow declaring one
    lint and one test command (plus two steps the pass never classifies:
    an install and a fetch)."""
    base = {**SUITE, ".github/workflows/ci.yml": GROUNDING_WORKFLOW}
    return SourceTrees(source_tarball(base), source_tarball(SUITE), OLD, HEAD)


def test_the_grounding_plan_parses_the_merge_base_workflows(tmp_path):
    """The pre-pass's command list is parsed from the target repo's CI
    workflows (Brandon's Nov 26 decision): the merge-base tree's
    `.github/workflows/*.yml` run steps, classified lint/type/test by the
    tool each line names, with the install and fetch lines -- what CI
    provisions, not what it checks -- never classified."""
    seen = []

    def body(bridge):
        plan = bridge.grounding_plan()
        seen.append(plan)
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source())
    (plan,) = seen
    assert [(c.family, c.command) for c in plan.commands] == [
        ("lint", "ruff --version"),
        ("test", "python3 -m pytest --version"),
    ]
    assert plan.configured and not plan.unparseable


def test_a_workflow_expression_is_named_and_never_run(tmp_path):
    """A GitHub Actions expression (`${{ ... }}`) is filled in by the
    Actions runner before the step ever runs; the sandbox has no such
    fill-in, so a command carrying one is named in the plan instead of
    running the literal brace text as if it were the check (the
    validation run's grounding fix)."""
    workflow = (
        b"jobs:\n"
        b"  gate:\n"
        b"    steps:\n"
        b"      - run: ruff check ${{ github.workspace }}\n"
        b"      - run: python3 -m pytest --version\n"
    )

    def body(bridge):
        plans.append(bridge.grounding_plan())
        return "done"

    plans: list[object] = []
    source = SourceTrees(
        source_tarball({**SUITE, ".github/workflows/ci.yml": workflow}),
        source_tarball(SUITE),
        OLD,
        HEAD,
    )
    bridge_run(tmp_path, body, source=source)
    (plan,) = plans
    assert [(c.family, c.command) for c in plan.commands] == [
        ("test", "python3 -m pytest --version")
    ]
    assert [(c.command, c.unreproducible) for c in plan.unreproducible] == [
        ("ruff check ${{ github.workspace }}", True)
    ]


def test_the_grounding_pass_runs_the_declared_commands_and_names_the_gaps(tmp_path):
    """The pre-pass executes each declared command in its own disposable
    copy under the same sandbox, and names what it never ran: a command
    the wall budget cannot start is a named result, not a silent skip."""
    ran: list[object] = []
    skipped: list[object] = []
    sprites = LocalSprites()

    def body(bridge):
        plan = bridge.grounding_plan()
        ran.extend(bridge.grounding(plan.commands, clock=FakeClock()))
        skipped.extend(bridge.grounding(plan.commands, clock=FakeClock(), budget_s=1.0))
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source(), sprites=sprites)
    clean = [r for r in ran if r.ran]
    assert [(r.command.family, r.exit) for r in clean] == [
        ("lint", 0),
        ("test", 0),
    ]
    assert all(
        "the grounding pass's remaining wall could not fit this command" in r.note
        for r in skipped
    )
    assert all(r.exit is None for r in skipped)
    # The note carries the operator-actionable numbers and the knob's name.
    assert all("1s left of a 1s budget" in r.note for r in skipped)
    # ...and says where the knob really lives: the repo's REVIEW.md line,
    # not a code constant.
    assert all("review_grounding_budget_seconds:" in r.note for r in skipped)
    assert all("code constant" not in r.note for r in skipped)
    # The commands run behind the no-root guard in the sandbox, exactly
    # like the bash tool's own execs: the guard's marker is in the script.
    assert any("atlas-privilege-drop failed" in argv[-1] for argv in sprites.argv_seen)


MODE0_TEST = (
    "import os\n"
    "import pathlib\n"
    "\n"
    "\n"
    "def test_a_mode_0_file_is_unreadable():\n"
    "    locked = pathlib.Path(__file__).with_name('locked.jsonl')\n"
    "    locked.write_text('{\"v\": 1}\\n', encoding='utf-8')\n"
    "    locked.chmod(0)\n"
    "    try:\n"
    "        try:\n"
    "            locked.read_text(encoding='utf-8')\n"
    "        except PermissionError:\n"
    "            outcome = 'UNREADABLE'\n"
    "        else:\n"
    "            outcome = 'READABLE'\n"
    "    finally:\n"
    "        locked.chmod(0o600)\n"
    "    print('locked', outcome, 'uid', os.geteuid())\n"
    "    assert outcome == 'UNREADABLE'\n"
)
MODE0_WORKFLOW = (
    b"jobs:\n  gate:\n    steps:\n      - run: python3 -m pytest test_locked.py -q -s\n"
)


def test_the_grounding_baseline_is_green_with_a_mode_0_test_in_the_tree(tmp_path):
    """The #661 anchor's own suite carries a test that chmods a file to
    mode 0 and asserts the read is refused -- a test that passes for any
    non-root user and fails for root, which is why the sandbox's test
    runs must never be a root process (D80's Nov 25 decision): a red
    baseline here is an environment verdict, and on the live run it cost
    the test-family lenses their turns. The grounding pre-pass's test
    command runs behind the no-root guard, so a root controller's
    baseline runs as `nobody`, for whom a mode-0 file is unreadable, and
    a non-root caller could not read it anyway; this pin runs the real
    pass over a tree carrying that test and reads the run's exit, its
    verdict line and the uid it saw, whatever the caller's uid is."""
    results: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        results.extend(bridge.grounding(plan.commands, clock=FakeClock()))
        return "done"

    bridge_run(
        tmp_path,
        body,
        source=trees(
            {
                **SUITE,
                "test_locked.py": MODE0_TEST.encode(),
                ".github/workflows/ci.yml": MODE0_WORKFLOW,
            }
        ),
    )
    (result,) = results
    assert result.ran and result.exit == 0, result
    expected = NOBODY_UID if os.geteuid() == 0 else os.geteuid()
    assert f"locked UNREADABLE uid {expected}" in result.tail


def test_the_grounding_pass_names_a_missing_guard_interpreter(tmp_path):
    """A runner whose image cannot run the no-root guard runs nothing and
    says so for every command -- the failed-setup shape, named."""
    results: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        results.extend(bridge.grounding(plan.commands, clock=FakeClock()))
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source(), pytest_candidates=())
    assert results
    assert all(
        "no interpreter on the runner image runs the no-root guard" in r.note
        for r in results
    )


def test_a_read_after_the_grounding_pass_restages_without_a_staged_pytest(tmp_path):
    """The grounding pass executes PR code, so every later read re-stages
    -- on a runner whose staging probe found no pytest-capable
    interpreter (the shim alone is enough to run the pass), the re-stage
    must rebuild exactly as the initial staging did and serve the read,
    instead of the AssertionError the unconditional restage-script assert
    crashed with (the rebase onto #871 exposed it; revert-check: the
    unconditional assert dies here)."""
    ran: list[object] = []
    read: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        ran.extend(bridge.grounding(plan.commands, clock=FakeClock()))
        read.append(bridge.call("read_file", {"rev": "HEAD", "path": "calc.py"}))
        return "done"

    bridge_run(
        tmp_path,
        body,
        source=_grounding_source(),
        pytest_candidates=(SYSTEM_PYTHON,),
    )
    assert any(r.ran for r in ran), "the pass must have executed a command"
    (document,) = read
    assert document.status is Status.OK
    assert "def total" in document.content.text


def test_the_grounding_pass_reports_a_failing_commands_hits(tmp_path):
    """A command whose run fails carries its captured output tail -- the
    hits the owning lens confirms, contextualizes or dismisses -- and a
    clean run's silence stays silence."""
    base = {
        **SUITE,
        ".github/workflows/ci.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: ruff check calc.py missing_module.py\n"
        ),
    }
    source = SourceTrees(source_tarball(base), source_tarball(SUITE), OLD, HEAD)
    results: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        results.extend(bridge.grounding(plan.commands, clock=FakeClock()))
        return "done"

    bridge_run(tmp_path, body, source=source)
    (result,) = results
    assert result.ran and result.exit != 0
    assert "missing_module.py" in result.tail


def test_a_grounding_command_its_bound_kills_is_not_run_timed_out(tmp_path):
    """A grounding command the per-command run bound kills -- the `timeout`
    wrap's 124, a killed process's 137 -- is a coverage gap, not a tool
    result (the grounding skill's "Bound the cost, and call a timeout a
    coverage gap"): the coverage lines and the evidence block name it
    under Not run as timed out, it never shows under Tools run with an
    exit code, and the tail it printed before the kill is never handed to
    a lens as the tool's failing result -- an exit-124 pytest the pass ran
    for its whole bound read as a failing tool run, which the same command
    under a wider bound passes. A command that failed on its own and one
    that ran clean keep today's rendering."""
    outcomes: list[object] = []

    def answer(script):
        if "test_slow.py" in script:
            return staged() + framed(124, b"slow tail\n")
        if "test_stubborn.py" in script:
            return staged() + framed(137, b"stubborn tail\n")
        if "missing_module.py" in script:
            return staged() + framed(1, b"calc.py:1:1: F401 unused import\n")
        return staged() + framed(0, b"1 passed in 0.01s\n")

    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    f"atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ReplyRule("__ATLAS_RUN__", answer),
        )
    )
    source = SourceTrees(
        source_tarball(
            {
                **SUITE,
                "test_slow.py": b"def test_slow():\n    assert 1\n",
                "test_stubborn.py": b"def test_stubborn():\n    assert 1\n",
                ".github/workflows/ci.yml": (
                    b"jobs:\n"
                    b"  gate:\n"
                    b"    steps:\n"
                    b"      - run: python3 -m pytest test_slow.py -q\n"
                    b"      - run: python3 -m pytest test_stubborn.py -q\n"
                    b"      - run: python3 -m pytest test_calc.py -q\n"
                    b"      - run: ruff check calc.py missing_module.py\n"
                ),
            }
        ),
        source_tarball(SUITE),
        OLD,
        HEAD,
    )

    def body(bridge):
        plan = bridge.grounding_plan()
        outcomes.append(
            GroundingOutcome(plan, bridge.grounding(plan.commands, clock=FakeClock()))
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        source,
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-grounding-bound-test",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (outcome,) = outcomes
    by_command = {r.command.command: r for r in outcome.results}
    timed_out = by_command["python3 -m pytest test_slow.py -q"]
    killed = by_command["python3 -m pytest test_stubborn.py -q"]
    passed = by_command["python3 -m pytest test_calc.py -q"]
    failed = by_command["ruff check calc.py missing_module.py"]

    for bound in (timed_out, killed):
        assert not bound.ran, bound
        assert bound.note == "timed out", bound
        assert not bound.tail and not bound.stderr_tail, bound
    assert passed.ran and passed.exit == 0, passed
    assert failed.ran and failed.exit == 1 and failed.tail, failed

    from atlas_reviewer.grounding import grounding_coverage_lines, grounding_evidence

    lines = grounding_coverage_lines(outcome, frozenset())
    (tools,) = [line for line in lines if line.startswith("Tools run:")]
    (not_run,) = [line for line in lines if line.startswith("Not run:")]
    for bound in (timed_out, killed):
        assert bound.command.command not in tools, tools
    assert "exit 124" not in tools and "exit 137" not in tools, tools
    assert "test_calc.py" in tools and "exit 0" in tools, tools
    assert "ruff check" in tools and "exit 1" in tools, tools
    for bound in (timed_out, killed):
        assert bound.command.command in not_run, not_run
    assert "timed out" in not_run, not_run
    assert "slow tail" not in not_run and "stubborn tail" not in not_run, not_run

    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed=frozenset(),
        nonce="f00dfeed",
    )
    assert "exit 124" not in text and "exit 137" not in text, text
    assert "not run (timed out)" in text, text
    assert "slow tail" not in text and "stubborn tail" not in text, text
    assert "exit 1" in text and "F401" in text, text


def test_a_grounding_command_past_its_real_bound_is_not_run_timed_out(
    tmp_path, monkeypatch
):
    """The same verdict from the real bound, not a scripted exit: the pass
    runs a test that sleeps past the per-command bound it gives its exec
    script, the script's `timeout` kills it, and the result is the named
    not-run timed-out coverage gap."""
    from atlas_reviewer import bridge as bridge_module
    from atlas_reviewer.grounding import grounding_coverage_lines

    monkeypatch.setattr(bridge_module, "GROUNDING_RUN_BOUND_S", 1)
    source = trees(
        {
            **SUITE,
            "test_slow.py": b"import time\n\n\ndef test_slow():\n    time.sleep(5)\n",
            ".github/workflows/ci.yml": (
                b"jobs:\n  gate:\n    steps:\n"
                b"      - run: python3 -m pytest test_slow.py -q\n"
            ),
        }
    )
    outcomes: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        outcomes.append(
            GroundingOutcome(
                plan,
                bridge.grounding(plan.commands, clock=FakeClock(), budget_s=600.0),
            )
        )
        return "done"

    bridge_run(tmp_path, body, source=source)
    (outcome,) = outcomes
    (result,) = outcome.results
    assert not result.ran, result
    assert result.note == "timed out", result
    assert not result.tail and not result.stderr_tail, result
    lines = grounding_coverage_lines(outcome, frozenset())
    assert not any(line.startswith("Tools run:") for line in lines), lines
    (not_run,) = [line for line in lines if line.startswith("Not run:")]
    assert "test_slow.py" in not_run and "timed out" in not_run, not_run


def test_the_sweep_reports_what_no_test_imports(tmp_path):
    """A changed condition in a module no staged test file imports forms
    no group -- and the sweep now says so, an inconclusive verdict with
    the reason for every such spec, instead of dropping it silently so a
    lens could read the block as 'swept clean'. No runner exec is spent:
    the ungrouped specs never reach the script."""
    source = SourceTrees(
        source_tarball({**SUITE, "orphan.py": SWEEP_MODULE}),
        source_tarball({**SUITE, "orphan.py": SWEEP_MODULE}),
        OLD,
        HEAD,
    )
    orphan_diff = SWEEP_DIFF.replace("clamp.py", "orphan.py").replace(
        "a/clamp.py", "a/orphan.py"
    )
    results = []

    def body(bridge):
        results.append(bridge.sweep(bridge.sweep_plan(orphan_diff), clock=FakeClock()))
        return "done"

    report, *_ = bridge_run(tmp_path, body, source=source)
    assert report.status is RunnerStatus.COMPLETED, report.note
    (verdicts,) = results
    assert verdicts
    assert all(v.outcome == "inconclusive" for v in verdicts)
    assert all("could not match a test file" in v.note for v in verdicts)


def test_a_raise_within_the_hard_cap_writes_past_the_soft_limit(tmp_path):
    """The exec's file-size limit keeps its bound and permits the
    reviewed repo's own raises (the validation run's blocker 2): under
    dash a plain `ulimit -f` sets BOTH limits, so a test that raises its
    own soft file-size limit -- what the repo's own bridge-staging tests
    do -- failed with EPERM and the anchor's suites collapsed under the
    runner's bound. The exec now sets the soft limit at today's bound
    (leaving the inherited hard) and the hard cap above it: a raise
    within the cap writes past the soft bound and succeeds; a raise past
    the cap is still refused -- both limits together, and the soft limit
    alone against the capped hard, the shape a raise experiment run
    outside any bounded exec cannot see (revert-check: the single plain
    `ulimit -f` fails the first command here)."""
    ((within, past, soft_only), *_rest) = calls(
        tmp_path,
        (
            "bash",
            {
                "command": (
                    'python3 -c "import resource\n'
                    "soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)\n"
                    "print('limits', soft, hard)\n"
                    "resource.setrlimit(resource.RLIMIT_FSIZE, "
                    "(17 * 1024 * 1024, hard))\n"
                    "data = b'x' * (17 * 1024 * 1024)\n"
                    "open('within.bin', 'wb').write(data)\n"
                    "print('wrote', len(data))\""
                )
            },
        ),
        (
            "bash",
            {
                "command": (
                    'python3 -c "import resource\n'
                    "try:\n"
                    "    resource.setrlimit(resource.RLIMIT_FSIZE, "
                    "(600 * 1024 * 1024, 600 * 1024 * 1024))\n"
                    "    print('RAISED PAST THE CAP')\n"
                    "except (ValueError, PermissionError, OSError) as exc:\n"
                    "    print('REFUSED:', exc)\""
                )
            },
        ),
        (
            "bash",
            {
                "command": (
                    'python3 -c "import resource\n'
                    "soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)\n"
                    "try:\n"
                    "    resource.setrlimit(resource.RLIMIT_FSIZE, "
                    "(600 * 1024 * 1024, hard))\n"
                    "    print('RAISED SOFT PAST THE CAP')\n"
                    "except (ValueError, PermissionError, OSError) as exc:\n"
                    "    print('REFUSED:', exc)\""
                )
            },
        ),
    )
    assert within.status is Status.OK
    # The cap is enforced inside the exec on the local runner too: the
    # guest inherits soft 8 MiB / hard 512 MiB and cannot raise its own
    # hard above the cap (the second command's refusal pins that), nor
    # its soft limit past the capped hard (the third command's refusal
    # pins the soft-only raise shape).
    assert "limits 8388608 536870912" in within.content.text, within.content.text
    assert "wrote 17825792" in within.content.text, within.content.text
    assert past.status is Status.OK
    assert "REFUSED" in past.content.text, past.content.text
    assert "RAISED PAST THE CAP" not in past.content.text
    assert "REFUSED" in soft_only.content.text, soft_only.content.text
    assert "RAISED SOFT PAST THE CAP" not in soft_only.content.text


def test_the_sweep_without_a_staged_pytest_is_inconclusive_by_name(tmp_path):
    """A runner whose staging resolved no pytest-capable interpreter (and
    no no-root guard) cannot start the sweep's scoped runs: every spec
    comes back inconclusive with the named environment gap -- the same
    verdict a `run_tests` or `mutate` call on that runner reports --
    instead of the AssertionError the exec used to die on (revert-check:
    the unguarded script build crashes the bridge here)."""
    source = SourceTrees(
        source_tarball({**SUITE, "clamp.py": SWEEP_MODULE}),
        source_tarball({**SUITE, "clamp.py": SWEEP_MODULE}),
        OLD,
        HEAD,
    )
    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: "atlas-git:/usr/bin/git\ngit version 2.43.0\n",
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
        )
    )
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=FakeClock())
        )
        results.append(bridge.call("run_tests", {}))
        return "done"

    report, *_ = bridge_run(tmp_path, body, source=source, sprites=sprites)
    assert report.status is RunnerStatus.COMPLETED, report.note
    verdicts, run_tests = results
    assert verdicts
    assert all(v.outcome == "inconclusive" for v in verdicts)
    assert all(
        "no pytest-capable interpreter was staged for the runner" in v.note
        for v in verdicts
    )
    assert run_tests.status is Status.UNAVAILABLE


def _tagged(tag, summary="1 passed in 0.01s"):
    """A sweep chunk's tag line, carrying the end of its run's output."""
    return f"{tag}:{base64.b64encode(summary.encode()).decode()}\n"


def _sweep_sprites(
    baseline_answer, spec_answer=None, spec_rule=None, baseline_rule=None
):
    return FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            # The sweep runs one exec per chunk: the baseline chunk's
            # script carries the atlas-baseline tag, a mutant chunk's
            # carries the atlas-sweep tag; each answers its own tag line.
            baseline_rule
            or ReplyRule("atlas-baseline", lambda _script: baseline_answer),
            spec_rule or ReplyRule("atlas-sweep", lambda _script: spec_answer),
        )
    )


def test_the_sweep_group_budget_is_clamped_to_what_is_left(tmp_path):
    """The between-groups check bounded the whole pass but not one chunk's
    own exec: a chunk's budget is bounded at its own floor, and a chunk
    the remainder cannot even start is reported inconclusive -- named --
    instead of exec'd into its own clock."""
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:calc.py:0"), _tagged("atlas-sweep:0:0")
    )
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(
                bridge.sweep_plan(CALC_SWEEP_DIFF),
                clock=FakeClock(),
                budget_s=SWEEP_BASELINE_CHUNK_BUDGET_S - 1,
            )
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-clamp",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    assert verdicts
    assert all(v.outcome == "inconclusive" for v in verdicts)
    assert all("could not fit this group's baseline run" in v.note for v in verdicts)
    assert not any(
        c[0] == "exec" and ("atlas-sweep" in c[2] or "atlas-baseline" in c[2])
        for c in sprites.calls
    )


def test_the_sweep_runs_when_the_budget_fits_and_is_memoized(tmp_path):
    """A group the budget fits runs -- one baseline chunk, one chunk per
    mutant -- and reports its verdicts; a second sweep of the same specs
    -- the retry attempt's -- reads the cached verdicts and dispatches no
    new exec."""
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:calc.py:0"), _tagged("atlas-sweep:0:0")
    )
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=FakeClock())
        )
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=FakeClock())
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-memo",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    first, second = results
    assert first[0].outcome == "survived"
    assert second == first
    baseline_execs = [
        c for c in sprites.calls if c[0] == "exec" and "atlas-baseline" in c[2]
    ]
    spec_execs = [c for c in sprites.calls if c[0] == "exec" and "atlas-sweep" in c[2]]
    assert len(baseline_execs) == 1
    assert len(spec_execs) == 1


def test_the_sweep_reads_mutants_against_a_failing_baseline_and_forgets_it(tmp_path):
    """Through `Bridge.sweep`: a baseline that failed 2 tests is the bar
    (a mutant failing 2 survives, one failing 3 is killed), and a later
    baseline run for the same module with no readable count is
    inconclusive again, not read against the earlier count."""

    def tail(text):
        return base64.b64encode(text.encode()).decode()

    results = []

    def body(bridge):
        plan = bridge.sweep_plan(CALC_SWEEP_DIFF)
        results.append(bridge.sweep(plan, clock=FakeClock()))
        bridge._sweep_cache.clear()
        results.append(bridge.sweep(plan, clock=FakeClock()))
        return "done"

    for baseline_tail, mutant_tail, expected in (
        ("2 failed, 9 passed in 1s", "2 failed, 9 passed in 1s", "survived"),
        ("2 failed, 9 passed in 1s", "3 failed, 8 passed in 1s", "killed"),
    ):
        results.clear()
        sprites = _sweep_sprites(
            f"atlas-baseline:calc.py:1:{tail(baseline_tail)}\n",
            f"atlas-sweep:0:1:{tail(mutant_tail)}\n",
        )
        run_bridge(
            sprites,
            MemoryLedger(),
            trees(SUITE),
            body,
            redactor=Redactor(),
            changed=frozenset(),
            name="cqa-sweep-failing-baseline",
            deadline_s=60,
            clock=FakeClock(),
            root=str(tmp_path / "bridge"),
            pytest_candidates=(PYENV_PYTHON,),
        )
        assert results[0][0].outcome == expected

    # A baseline that fails with no readable count is not read against a
    # count an earlier run left behind.
    answers = iter(
        (_tagged("atlas-baseline:calc.py:1", "2 failed in 1s"),
         "atlas-baseline:calc.py:1:\n")
    )  # fmt: skip
    sprites = _sweep_sprites(
        "",
        _tagged("atlas-sweep:0:1", "2 failed in 1s"),
        baseline_rule=ReplyRule("atlas-baseline", lambda _script: next(answers)),
    )
    results.clear()
    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-stale-baseline",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge2"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    assert [verdicts[0].outcome for verdicts in results] == ["survived", "inconclusive"]


class SilentFirstAttemptRule:
    """A mutant chunk's exec whose stream ends without its exit marker on
    the first attempt -- the error text the #958 live runs recorded --
    and answers the tag when the chunk is retried."""

    match = "atlas-sweep"
    calls = 0

    def handler(self, script, _stdin):
        self.calls += 1
        if self.calls == 1:
            raise StreamTimeoutError(
                "exec / mutant sweep: output stopped before the exit "
                "marker after 308 byte(s) (frames 0x01:2) ... "
                "(response incomplete after 308 byte(s))",
                received=b"atlas-baseline:calc.py:0:",
                first_byte=False,
            )
        return _tagged("atlas-sweep:0:0"), 0


def test_a_silent_sweep_chunk_is_retried_once_and_the_other_mutants_still_run(
    tmp_path,
):
    """The #958 shape, reproduced with a fake exec that goes silent after
    the baseline output: the chunk's exec stream ends without its exit
    marker -- the error the live runs recorded -- and the one-exec sweep
    lost the whole group and every later group with it. The chunked
    sweep retries the silent chunk once (the issue's own suggestion),
    the retry answers, and the mutant's verdict comes from that retry
    while the group's other mutants' chunks still run and still deliver
    their verdicts."""
    rule = SilentFirstAttemptRule()
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:calc.py:0"),
        spec_rule=rule,
    )
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_TWO_GUARD_DIFF), clock=FakeClock())
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-retry",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    assert len(verdicts) == 3
    assert all(v.outcome == "survived" for v in verdicts)
    assert rule.calls == 4  # the silent chunk ran twice; its peers once each


def test_a_groups_mutant_chunks_run_at_once_and_keep_their_order(tmp_path, monkeypatch):
    """D1244: a group's mutant chunks run side by side, up to
    `SWEEP_PARALLEL`, and their verdicts come back in the group's own
    order. The stand-in chunk waits on a barrier only all three chunks
    together can pass, so a serial sweep would break it, and the first
    chunk finishes after a later one, so the order is the plan's and
    not the completion order."""
    import threading
    import time

    from atlas_reviewer import bridge as bridge_module

    barrier = threading.Barrier(3, timeout=10)
    real = bridge_module.Bridge._sweep_spec

    first = threading.Event()

    def together(self, group, spec, baseline, limits, budget_s, started, clock):
        barrier.wait()
        # The group's first chunk finishes last: it waits until a later
        # one has returned, so order by completion would put it last.
        if spec == group.specs[0]:
            assert first.wait(timeout=10)
            # The later chunk's future is marked done right after its
            # call returns; the pause keeps this one finishing after it.
            time.sleep(0.2)
            return real(self, group, spec, baseline, limits, budget_s, started, clock)
        verdict = real(self, group, spec, baseline, limits, budget_s, started, clock)
        first.set()
        return verdict

    monkeypatch.setattr(bridge_module.Bridge, "_sweep_spec", together)
    assert bridge_module.SWEEP_PARALLEL >= 3
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:calc.py:0"), _tagged("atlas-sweep:0:0")
    )
    results = []

    def body(bridge):
        plan = bridge.sweep_plan(CALC_TWO_GUARD_DIFF)
        results.append((plan, bridge.sweep(plan, clock=FakeClock())))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-parallel",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    ((plan, verdicts),) = results
    assert [verdict.spec for verdict in verdicts] == list(plan)
    assert all(verdict.outcome == "survived" for verdict in verdicts)


def test_a_raise_from_one_chunk_stops_the_queued_chunks(monkeypatch):
    """D1244, round-1 review of #1244: a raise a chunk does not absorb
    -- the run's deadline -- cancels the chunks still queued behind the
    pool's workers, as the serial loop stopped at it, and surfaces."""
    import time

    from atlas_reviewer import bridge as bridge_module

    started: list[int] = []

    def raising(group, spec, baseline, limits, budget_s, started_at, clock):
        started.append(spec)
        time.sleep(0.05)
        raise RuntimeError("deadline")

    monkeypatch.setattr(bridge_module, "SWEEP_PARALLEL", 2)
    fake = SimpleNamespace(_sweep_spec=raising)
    group = SimpleNamespace(specs=list(range(40)))
    with pytest.raises(RuntimeError, match="deadline"):
        bridge_module.Bridge._sweep_group(
            fake, group, PASSING, None, 1e9, 0.0, FakeClock()
        )
    # Only the chunks the two workers had already taken ran; the rest of
    # the 40 were cancelled while queued.
    assert len(started) < 10


class AlwaysSilentForOneSpecRule:
    """A mutant chunk whose exec goes silent on every attempt -- the
    command hangs, the marker never comes -- identified by the edit argv
    its script carries; every other chunk answers."""

    match = "atlas-sweep"
    silent_calls = 0

    def handler(self, script, _stdin):
        if "calc.py 4 negate-condition" in script:
            self.silent_calls += 1
            raise StreamTimeoutError(
                "exec / mutant sweep: output stopped before the exit "
                "marker after 308 byte(s) (frames 0x01:2) ...",
                received=b"atlas-baseline:calc.py:0:",
                first_byte=False,
            )
        return _tagged("atlas-sweep:0:0"), 0


def test_a_chunk_that_fails_twice_names_its_mutant_and_the_rest_still_run(tmp_path):
    """A chunk whose exec goes silent on both attempts costs its mutant
    one named inconclusive verdict, and the group's other mutants' chunks
    still run and still deliver their verdicts -- the one-exec sweep's
    failure lost every verdict in the plan (the #958 live shape), the
    chunks lose one."""
    silent = AlwaysSilentForOneSpecRule()
    sprites = _sweep_sprites(_tagged("atlas-baseline:calc.py:0"), spec_rule=silent)
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_TWO_GUARD_DIFF), clock=FakeClock())
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-named-loss",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    assert len(verdicts) == 3
    lost = next(v for v in verdicts if v.spec.line == 4)
    assert lost.outcome == "inconclusive"
    assert "failed twice" in lost.note
    assert "output stopped before the exit marker" in lost.note
    assert all(v.outcome == "survived" for v in verdicts if v.spec.line != 4)
    assert silent.silent_calls == 2  # the silent chunk was retried once


def _sweep_launch_slots(sprites):
    """Every sweep chunk launch the fake recorded, in order, as the pair
    of slot suffixes its script stages under: the scratch root's and the
    index file's. A launch that names more than one of either, or none,
    fails here, so the callers compare whole launches."""
    slots = []
    for call in sprites.calls:
        if call[0] != "exec" or "atlas-detach-launch" not in call[2]:
            continue
        if "atlas-sweep" not in call[2] and "atlas-baseline" not in call[2]:
            continue
        (scratch,) = set(re.findall(r"/scratch(-\w+)/", call[2]))
        (index,) = set(re.findall(r"/index-stage(-\w+)", call[2]))
        slots.append((scratch, index))
    return slots


def test_every_sweep_exec_builds_under_its_own_scratch_root_and_index(tmp_path):
    """An exec can start while an earlier one still runs in the guest --
    the budget's expiry raises to the controller, it does not stop the
    detached command -- so no two sweep execs may stage one shared copy:
    the hung exec's half-written scratch would read as the next exec's
    verdict (a false `killed`), and the next exec's opening `rm -rf`
    would delete the tree under the hung one. The next exec is the same
    chunk's retry or, once a chunk has failed twice, the next chunk's
    first attempt (issue #1001). This pin reads every recorded sweep
    launch of one `sweep` call -- the baseline's, the failing chunk's two
    attempts, the other mutants' -- and asserts no two share a scratch
    root or an index. On the attempt-numbered shape (`-a1`/`-a2`) the
    failing chunk's two attempts differ but every chunk's first attempt
    stages the same `-a1` paths, and this fails."""
    silent = AlwaysSilentForOneSpecRule()
    sprites = _sweep_sprites(_tagged("atlas-baseline:calc.py:0"), spec_rule=silent)

    def body(bridge):
        bridge.sweep(bridge.sweep_plan(CALC_TWO_GUARD_DIFF), clock=FakeClock())
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-attempts",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    assert silent.silent_calls == 2  # the failing chunk's retry is among them
    slots = _sweep_launch_slots(sprites)
    assert len(slots) == 5  # the baseline, three mutants, one retry
    assert all(scratch == index for scratch, index in slots)
    assert len(set(slots)) == len(slots)


def test_every_sweep_exec_names_its_capture_files_under_its_own_slot(tmp_path):
    """The scripts the bridge's sweep launches carry the exec's slot on
    their capture files as well as on the scratch root: a mutant's chunk
    reads the first line of its `mut_out` to decide whether its edit
    applied, so an exec that overlapped a hung earlier one on a shared
    name could read the other's edit result. This reads every recorded
    sweep launch of one `sweep` call, the failing chunk's retry included,
    and asserts each names one out file and one err file, both suffixed
    with the slot its scratch root carries. With the unslotted names the
    launches name bare `base_out`/`mut_out` and the suffix assert
    fails."""
    silent = AlwaysSilentForOneSpecRule()
    sprites = _sweep_sprites(_tagged("atlas-baseline:calc.py:0"), spec_rule=silent)

    def body(bridge):
        bridge.sweep(bridge.sweep_plan(CALC_TWO_GUARD_DIFF), clock=FakeClock())
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-captures",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    launches = [
        call[2]
        for call in sprites.calls
        if call[0] == "exec"
        and "atlas-detach-launch" in call[2]
        and ("atlas-sweep" in call[2] or "atlas-baseline" in call[2])
    ]
    assert len(launches) == 5  # the baseline, three mutants, one retry
    seen = set()
    for launch in launches:
        (slot,) = set(re.findall(r"/scratch(-\w+)/", launch))
        names = _capture_names(launch)
        assert len(names) == 2
        assert all(name.endswith(slot) for name in names)
        seen |= names
    assert len(seen) == 10  # no capture file named by two launches


def test_a_later_sweep_call_shares_no_scratch_with_an_earlier_one(tmp_path):
    """The exec number lives on the bridge, not in one `sweep` call: a
    chunk a first call left hung in the guest can still be running when
    a second call -- a different plan, so not the memoized one -- starts
    its first chunk, and the two must not stage one shared copy either.
    A counter that started over in each call would hand the second
    call's baseline the first call's baseline's paths, and this fails."""
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:calc.py:0"), _tagged("atlas-sweep:0:0")
    )

    def body(bridge):
        plan = bridge.sweep_plan(CALC_TWO_GUARD_DIFF)
        bridge.sweep(plan, clock=FakeClock())
        bridge.sweep(plan[:1], clock=FakeClock())
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-two-calls",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    slots = _sweep_launch_slots(sprites)
    assert len(slots) == 6  # four chunks, then the second call's two
    assert len(set(slots)) == len(slots)


def test_a_retry_the_wall_cannot_fit_starts_no_second_exec(tmp_path):
    """The retry re-checks the wall before it starts: a first attempt
    that fails with too little wall left for another chunk runs no
    second exec, and the mutant's verdict names that shape -- not a
    failure attributed to an attempt that never ran."""
    clock = FakeClock()

    class FailingOnceRule:
        match = "atlas-sweep"
        calls = 0

        def handler(self, script, _stdin):
            self.calls += 1
            # The failed attempt's wall is gone by the time the controller
            # regains control: the retry's own re-check must see it.
            clock.advance(150.0)
            raise StreamTimeoutError(
                "exec / mutant sweep: output stopped before the exit marker",
                received=b"atlas-baseline:calc.py:0:",
                first_byte=False,
            )

    rule = FailingOnceRule()
    sprites = _sweep_sprites(_tagged("atlas-baseline:calc.py:0"), spec_rule=rule)
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(
                bridge.sweep_plan(CALC_SWEEP_DIFF),
                clock=clock,
                budget_s=SWEEP_SPEC_CHUNK_BUDGET_S + 100.0,
            )
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-retry-wall",
        deadline_s=60,
        clock=clock,
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    assert len(verdicts) == 1
    assert verdicts[0].outcome == "inconclusive"
    assert "could not fit this mutant's retry" in verdicts[0].note
    assert "output stopped before the exit marker" in verdicts[0].note
    spec_launches = [
        c
        for c in sprites.calls
        if c[0] == "exec" and "atlas-detach-launch" in c[2] and "atlas-sweep" in c[2]
    ]
    assert len(spec_launches) == 1  # the retry never started


class ScriptedChunkRule:
    """A sweep chunk's exec that plays one scripted ending per attempt:
    `raise` is the stream going silent before the exit marker, `tagless`
    is an exec that answers with no tag line. `advance` is the wall each
    attempt costs on `clock`, when the test gives one."""

    def __init__(self, match, steps, clock=None, advance=0.0):
        self.match = match
        self.steps = list(steps)
        self.clock = clock
        self.advance = advance
        self.calls = 0

    def handler(self, script, _stdin):
        step = self.steps[self.calls]
        self.calls += 1
        if self.clock is not None:
            self.clock.advance(self.advance)
        if step == "raise":
            raise StreamTimeoutError(
                "exec / mutant sweep: output stopped before the exit marker",
                received=b"",
                first_byte=False,
            )
        return "the exec answered and named no tag\n", 0


def _one_mutant_sweep_note(tmp_path, chunk, rule, clock, budget_s=None):
    """The note of the one mutant CALC_SWEEP_DIFF plans, swept with `rule`
    answering the `chunk` named (`baseline` or `spec`) and a passing
    answer for the other."""
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:calc.py:0"),
        _tagged("atlas-sweep:0:0"),
        spec_rule=rule if chunk == "spec" else None,
        baseline_rule=rule if chunk == "baseline" else None,
    )
    results = []

    def body(bridge):
        extra = {} if budget_s is None else {"budget_s": budget_s}
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=clock, **extra)
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name=f"cqa-sweep-ending-{chunk}",
        deadline_s=60,
        clock=clock,
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    ((verdict,),) = results
    assert verdict.outcome == "inconclusive"
    return verdict.note


@pytest.mark.parametrize(
    ("chunk", "match"), [("spec", "atlas-sweep"), ("baseline", "atlas-baseline")]
)
@pytest.mark.parametrize("steps", [("raise", "tagless"), ("tagless", "raise")])
def test_one_raised_attempt_and_one_tagless_answer_do_not_read_as_failed_twice(
    tmp_path, chunk, match, steps
):
    """Issue #1002: a chunk whose one attempt raised and whose other
    attempt answered with no tag ends as the no-verdict note with the one
    error named beside it, in either order. Before the fix the
    raised-then-tagless order recorded only the error, so the note said
    the exec "failed twice" though one exec raised; the tagless-then-raised
    order already read correctly and is pinned here so the two stay
    alike."""
    rule = ScriptedChunkRule(match, steps)
    note = _one_mutant_sweep_note(tmp_path, chunk, rule, FakeClock())
    assert rule.calls == 2
    assert "failed twice" not in note
    assert "gave no verdict" in note
    assert "(an attempt also failed: " in note
    assert "output stopped before the exit marker" in note


@pytest.mark.parametrize(
    ("chunk", "match", "plain"),
    [
        ("spec", "atlas-sweep", "the sweep exec gave no verdict for this mutant"),
        (
            "baseline",
            "atlas-baseline",
            (
                "the sweep's baseline chunk gave no verdict, so no mutant could be "
                "read against it"
            ),
        ),
    ],
)
def test_two_tagless_answers_name_no_failed_attempt(tmp_path, chunk, match, plain):
    """Both attempts answered and named no tag: the note is the plain
    no-verdict sentence, whole. Each tagless answer now leaves its own
    empty entry (issue #1002), and a note built from the entry count
    instead of the raised errors would add "failed twice" or an empty
    "(an attempt also failed: )" here."""
    rule = ScriptedChunkRule(match, ("tagless", "tagless"))
    note = _one_mutant_sweep_note(tmp_path, chunk, rule, FakeClock())
    assert rule.calls == 2
    assert note == plain


@pytest.mark.parametrize(
    ("chunk", "match", "chunk_budget_s", "ending"),
    [
        (
            "spec",
            "atlas-sweep",
            SWEEP_SPEC_CHUNK_BUDGET_S,
            "could not fit this mutant's retry",
        ),
        (
            "baseline",
            "atlas-baseline",
            SWEEP_BASELINE_CHUNK_BUDGET_S,
            "could not fit this baseline chunk's retry",
        ),
    ],
)
def test_a_tagless_attempt_the_wall_cannot_retry_ends_its_note_without_a_colon(
    tmp_path, chunk, match, chunk_budget_s, ending
):
    """Issue #1002: a first attempt that answered with no tag has no error
    to name, so when the wall cannot fit the retry the note ends at the
    wall sentence. Before the fix the note appended ": " and the empty
    entry the tagless answer left, ending in a dangling colon. No second
    exec starts."""
    clock = FakeClock()
    rule = ScriptedChunkRule(match, ("tagless",), clock=clock, advance=150.0)
    note = _one_mutant_sweep_note(
        tmp_path, chunk, rule, clock, budget_s=chunk_budget_s + 100.0
    )
    assert rule.calls == 1
    assert note.endswith(ending), note


def test_a_failed_baseline_runs_no_mutant_and_names_the_group(tmp_path):
    """The baseline chunk's exit gates the group: a baseline that did not
    pass makes every mutant inconclusive with that named reason, and no
    mutant's chunk runs at all -- the one-exec sweep spent its wall
    running mutants a failed baseline had already doomed."""
    sprites = _sweep_sprites("atlas-baseline:calc.py:1:\n", _tagged("atlas-sweep:0:0"))
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_TWO_GUARD_DIFF), clock=FakeClock())
        )
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees({**SUITE, "calc.py": TWO_GUARD_CALC}),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-baseline",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    assert len(verdicts) == 3
    assert all(v.outcome == "inconclusive" for v in verdicts)
    assert all("the baseline run did not pass (exit 1)" in v.note for v in verdicts)
    launches = [
        c[2]
        for c in sprites.calls
        if c[0] == "exec"
        and "atlas-detach-launch" in c[2]
        and ("atlas-baseline" in c[2] or "atlas-sweep" in c[2])
    ]
    assert len(launches) == 1  # the baseline chunk alone; no mutant's chunk ran
    assert "atlas-baseline" in launches[0] and "atlas-sweep" not in launches[0]


def test_a_failed_sweep_exec_still_marks_the_bridge_suspect(tmp_path, monkeypatch):
    """PR code runs during the sweep's execs, whatever their outcome:
    the suspect flag is set before the first exec, so an exec that
    raises -- a lost connection mid-chunk -- still leaves the bridge
    suspect, and the next runner-side read re-stages from the
    controller-held tarballs instead of serving what the failed chunk's
    mutants left behind. The failed chunk is retried once -- both
    attempts die here -- and the group is then inconclusive, named,
    instead of the raise the one-exec sweep used to propagate (the
    retry's second attempt is pinned by the rule's own call count)."""
    # The verdict schedule's waits are real seconds otherwise; the
    # subject here is the suspect flag and the call counts, not the
    # waiting.
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    import atlas_reviewer.bridge as bridge_module

    class ExplodingRule:
        match = "atlas-baseline"
        calls = 0

        def handler(self, script, _stdin):
            self.calls += 1
            raise bridge_module.BoundaryError("the sweep's exec died mid-run")

    exploding = ExplodingRule()
    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            exploding,
            ExecRule(
                "__ATLAS_BRIDGE__",
                "__ATLAS_BRIDGE__ 0 0 9 0 0\n",
                0,
            ),
        )
    )
    restages = lambda: [
        c for c in sprites.calls if c[0] == "exec" and "atlas-restage" in c[2]
    ]
    results = []

    def body(bridge):
        results.append(
            bridge.sweep(bridge.sweep_plan(CALC_SWEEP_DIFF), clock=FakeClock())
        )
        assert bridge._suspect is True
        baseline_launches = [
            c
            for c in sprites.calls
            if c[0] == "exec"
            and "atlas-detach-launch" in c[2]
            and "atlas-baseline" in c[2]
        ]
        assert len(baseline_launches) == 2  # the failed chunk was retried once
        # The count starts at the read: the bridge may legitimately have
        # re-staged before the exec too, since the staging's collection
        # probe runs PR code and starts the bridge suspect.
        before = len(restages())
        results.append(bridge.call("grep", {"pattern": "total", "regex": True}))
        # The runner-side read re-staged: the restage exec ran, reusing
        # the keeper copies the staging left.
        assert len(restages()) - before == 1
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-suspect",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    (verdicts,) = results[:1]
    assert all(v.outcome == "inconclusive" for v in verdicts)
    assert all("failed twice" in v.note for v in verdicts)
    assert results[1].status is Status.OK


def test_a_failed_run_exec_still_marks_the_bridge_suspect(tmp_path):
    """The same invariant for the run tools' own exec: an exec that raises
    after the baseline's code ran -- here the machinery lost the reply --
    leaves the bridge suspect, and the next runner-side read re-stages.
    The old code set the flag only in the timeout handler and after a
    successful exec; a BoundaryError from the exec itself slipped
    through."""
    import atlas_reviewer.bridge as bridge_module

    class ExplodingRunRule:
        match = "__ATLAS_RUN__"

        def handler(self, script, _stdin):
            raise bridge_module.BoundaryError("the run exec died mid-run")

    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ExplodingRunRule(),
            ExecRule(
                "__ATLAS_BRIDGE__",
                "__ATLAS_BRIDGE__ 0 0 9 0 0\n",
                0,
            ),
        )
    )
    restages = lambda: [
        c for c in sprites.calls if c[0] == "exec" and "atlas-restage" in c[2]
    ]
    results = []

    def body(bridge):
        try:
            bridge.call("run_tests", {})
        except BoundaryError:
            pass
        assert bridge._suspect is True
        # The count starts at the read, for the same collection-probe
        # reason the sweep test names.
        before = len(restages())
        results.append(bridge.call("grep", {"pattern": "total", "regex": True}))
        assert len(restages()) - before == 1
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-run-suspect",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert results[0].status is Status.OK


# ------------------------------------------------- the probe tool


def test_a_probe_runs_the_written_file_and_leaves_nothing_behind(tmp_path):
    probe = (
        b"from calc import total\n\n"
        b"def test_probe_sees_the_real_total():\n"
        b"    assert total([1, 2, 3]) == 6\n"
    )
    (probe_result, grep_result), _bridge = calls(
        tmp_path,
        ("run_probe", {"content": probe.decode()}),
        ("grep", {"pattern": "test_atlas_probe"}),
    )
    assert probe_result.status is Status.OK
    assert "1 passed" in probe_result.content.text
    # The probe file never reaches the repository or the trees: the grep
    # over the head tree finds nothing, and the run's result is the only
    # trace.
    assert grep_result.status is Status.OK
    assert grep_result.content.text.strip() in ("", "no match")


def test_the_probe_script_writes_base64_and_guards_the_run(tmp_path):
    call = validate(
        "run_probe", {"content": "def test_x():\n    assert 1\n"}, frozenset(Rev)
    )
    staged = Staged(
        str(tmp_path / "root"),
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    script = run_probe_script(staged, call, ToolLimits(16 * 1024, 180))
    assert "test_atlas_probe_" in script and "base64 -d" in script
    assert "atlas-privilege-drop failed" in script  # the guard wraps the run
    assert "timeout -k 2 180" in script  # the same clock run_tests uses
    # The default selector is the probe file itself, at the copy's root.
    assert "test_atlas_probe_" in script.split("base64 -d")[1]
    # The named selector is a ::node-id suffix appended to the probe
    # file's own path -- the model never names the file, whose name is
    # the controller's.
    named = validate(
        "run_probe",
        {"content": "def test_x():\n    assert 1\n", "selector": "::TestX::test_x"},
        frozenset(Rev),
    )
    named_script = run_probe_script(staged, named, ToolLimits(16 * 1024, 180))
    # The shim's payload is multi-line, so the argv spans lines: assert the
    # suffix sits directly against the probe path's `.py` in the script.
    assert ".py::TestX::test_x" in named_script
    # Anything but a ::node-id suffix is refused: the model cannot name a
    # file (it does not know the probe file's name) and cannot smuggle a
    # second positional.
    for bad in ("test_probe_file.py::test_x", "::test x", "x", "::"):
        refused = one(
            tmp_path,
            "run_probe",
            {"content": "def test_x():\n    assert 1\n", "selector": bad},
        )  # fmt: skip
        assert refused.status is Status.REJECTED, bad


def test_the_probe_content_is_capped_and_control_character_free(tmp_path):
    too_big = one(tmp_path, "run_probe", {"content": "x = 1\n" * (16 * 1024 // 6 + 1)})
    assert too_big.status is Status.REJECTED
    assert "over" in too_big.error.text
    control = one(tmp_path, "run_probe", {"content": "x = 1\x00\n"})
    assert control.status is Status.REJECTED
    assert "control character" in control.error.text


def test_the_probe_shares_the_test_run_cap(tmp_path):
    probe = {"content": "def test_x():\n    assert True\n"}
    first, second = calls(
        tmp_path,
        ("run_probe", dict(probe)),
        ("run_probe", dict(probe)),
        session_limits=SessionLimits(max_test_runs=1),
    )[0]  # fmt: skip
    assert first.status is Status.OK
    assert second.status is Status.OVER_SESSION_LIMIT
    assert "all 1 run_tests calls" in second.error.text


def test_probe_content_with_an_unpaired_surrogate_is_a_rejected_call(tmp_path):
    """Python's JSON decoder accepts unpaired surrogates, which no UTF-8
    encoder will encode: the byte-cap check's encode raised
    UnicodeEncodeError out of the validator, past the tool boundary's
    RejectedError handler -- a crashed call instead of the rejected one
    the model can re-issue from. The same hole sat in every validator
    that measured UTF-8 length (paths, patterns, commands, the probe's
    content), so the fix is one helper all of them share -- and the
    post-merge check of #849 found the bash command's validator had been
    left on the bare encode: it is driven here through its real entry
    point, with the unpaired surrogate in the model-written command."""
    surrogate = '"' + chr(0xD800) + '"'
    for tool, args in (
        # The probe's content, a read's path, and the bash command: three
        # validators whose UTF-8 length check used to raise past the
        # boundary.
        ("run_probe", {"content": surrogate}),
        ("read_file", {"path": surrogate}),
        ("bash", {"command": surrogate}),
    ):
        refused = one(tmp_path, tool, args)
        assert refused.status is Status.REJECTED, tool
        assert "not encodable as UTF-8" in refused.error.text


# ------------------------------------------------- the history tools


def _seed_history(tmp_path: Path) -> tuple[Path, str, str, bytes]:
    """A real git repository with a two-commit history and a bundle of it:
    the base commit carries the pre-change calc, the head commit the
    change and its test. Returns the repo path, the base SHA, the head
    SHA, and the bundle's bytes."""
    repo = tmp_path / "seed"
    repo.mkdir()
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }

    def git(*argv: str) -> str:
        done = subprocess.run(
            ["git", *argv],
            cwd=repo,
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        return done.stdout.strip()

    git("init", "-q", "-b", "main")
    (repo / "calc.py").write_text("def total(xs):\n    return sum(xs)\n")
    git("add", "-A")
    git("commit", "-qm", "base: the unchanged total")
    base = git("rev-parse", "HEAD")
    (repo / "calc.py").write_text(
        "def total(xs):\n    return sum(xs)  # rounded later\n"
    )
    (repo / "test_calc.py").write_text(
        "from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n"
    )
    git("add", "-A")
    git("commit", "-qm", "head: the change under review")
    head = git("rev-parse", "HEAD")
    git("update-ref", "refs/heads/atlas-history", head)
    git(
        "bundle", "create", str(tmp_path / "history.bundle"), "refs/heads/atlas-history"
    )
    return repo, base, head, (tmp_path / "history.bundle").read_bytes()


def test_the_history_tools_read_the_staged_bundle(tmp_path):
    """The git-history tools (D80's git-history update): the staged
    repository carries the real history the bundle brought, the range's
    log reads, a range commit shows, base's history is reachable, and a
    revision outside both is a rejected call, not a failed one."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    source = SourceTrees(
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        base,
        head,
    )
    results = []

    def body(bridge):
        results.extend(
            (
                bridge.call("git_log", {}),
                bridge.call("git_show", {"rev": head}),
                bridge.call("git_show", {"rev": base, "path": "calc.py"}),
                bridge.call("git_blame", {"path": "calc.py", "line": 1, "end_line": 2}),
                bridge.call("git_show", {"rev": "f" * 40}),
            )
        )
        return "done"

    report = run_bridge(
        LocalSprites(),
        MemoryLedger(),
        source,
        body,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name="cqa-history-test",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    log, show_head, show_base, blame, outside = results
    assert log.status is Status.OK
    assert "the change under review" in log.content.text
    assert head[:7] in log.content.text
    assert show_head.status is Status.OK
    assert "rounded later" in show_head.content.text
    # A commit reachable from base is a valid rev too.
    assert show_base.status is Status.OK
    assert "def total" in show_base.content.text
    assert blame.status is Status.OK
    assert "def total(xs):" in blame.content.text
    assert outside.status is Status.REJECTED
    assert "outside the pull request" in outside.content.text


def test_a_lens_can_show_the_commits_the_log_and_the_blame_name(tmp_path):
    """Issue #1455: the log and the blame printed short ids, and `git_show`
    takes only a full one. Line 1 is from the root commit, whose id `git
    blame` cuts to make room for a `^`."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    tree = source_tarball(
        {"calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n"}
    )
    named, shown = [], []

    def body(bridge):
        log = bridge.call("git_log", {}).content.text
        blame = bridge.call(
            "git_blame", {"path": "calc.py", "line": 1, "end_line": 2}
        ).content.text
        named.extend(re.findall(r"^([0-9a-f^]+) ", f"{log}\n{blame}", re.MULTILINE))
        shown.extend(bridge.call("git_show", {"rev": rev}) for rev in named)
        shown.extend(
            bridge.call("git_show", {"rev": rev}) for rev in (head[:12], "main", "HEAD")
        )
        return "done"

    report = run_bridge(
        LocalSprites(),
        MemoryLedger(),
        SourceTrees(tree, tree, base, head),
        body,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name="cqa-history-test",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert named == [head, base, head]
    assert [result.status for result in shown] == [Status.OK] * 3 + [
        Status.REJECTED
    ] * 3


def test_a_long_log_and_blame_keep_their_full_ids_under_the_cap(tmp_path):
    """Full ids are 33 characters longer than short ones. The log and the
    blame still hold as many whole lines as they did with short ids."""
    repo, base, head, _bundle = _seed_history(tmp_path)
    stream = "".join(
        f"commit refs/heads/atlas-history\ncommitter t <t@example.com> {n} +0000\n"
        f"data 50\n{f'commit {n} '.ljust(50, 'x')}\n"
        + (f"from {head}\n" if n == 0 else "")
        + (
            f"M 100644 inline long.py\ndata {200 * 60}\n"
            + "".join(f"value_{line} = ".ljust(59, "1") + "\n" for line in range(200))
            + "\n"
            if n == 198
            else "\n"
        )
        for n in range(199)
    )

    def git(*argv, **kwargs):
        return subprocess.run(
            ["git", *argv], cwd=repo, check=True, capture_output=True, **kwargs
        ).stdout

    git("fast-import", "--quiet", input=stream.encode())
    tip = git("rev-parse", "refs/heads/atlas-history").decode().strip()
    git("bundle", "create", "long.bundle", "refs/heads/atlas-history")
    tree = source_tarball({"calc.py": b"x = 1\n"})
    shown = []

    def body(bridge):
        shown.append(bridge.call("git_log", {}))
        shown.append(
            bridge.call("git_blame", {"path": "long.py", "line": 1, "end_line": 200})
        )
        return "done"

    report = run_bridge(
        LocalSprites(),
        MemoryLedger(),
        SourceTrees(tree, tree, base, tip),
        body,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name="cqa-history-test",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        history_bundle=(repo / "long.bundle").read_bytes(),
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    for result in shown:
        lines = result.content.text.strip().split("\n")
        assert result.status is Status.OK and not result.truncated
        assert len(lines) == 200
        assert all(re.match(r"[0-9a-f]{40} ", line) for line in lines)


def test_the_history_tools_report_a_run_with_no_bundle(tmp_path):
    (no_log,) = calls(tmp_path, ("git_log", {}))[0]
    assert no_log.status is Status.UNAVAILABLE
    assert "no repository history was staged" in no_log.error.text


def test_the_bundle_is_uploaded_in_chunks_and_the_cap_refuses(tmp_path, monkeypatch):
    """A bundle over one exec's stdin rides in parts the staging step
    concatenates; a bundle over the whole cap refuses the run named."""
    import atlas_reviewer.bridge_staging as staging

    _repo, base, head, bundle = _seed_history(tmp_path)
    monkeypatch.setattr(staging, "HISTORY_CHUNK_BYTES", 256)
    source = SourceTrees(
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        base,
        head,
    )
    results = []

    def body(bridge):
        results.append(bridge.call("git_log", {}))
        return "done"

    report = run_bridge(
        LocalSprites(),
        MemoryLedger(),
        source,
        body,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name="cqa-chunk-test",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    (log,) = results
    assert log.status is Status.OK
    assert "the change under review" in log.content.text
    # A bundle over the cap degrades to the named no-history gap on the
    # history tools: the run completes and every other tool is untouched.
    over = bundle + b"x" * (staging.HISTORY_BUNDLE_MAX_BYTES)
    results2 = []

    def body2(bridge):
        results2.append(bridge.call("git_log", {}))
        results2.append(bridge.call("read_file", {"path": "calc.py"}))
        return "done"

    report2 = run_bridge(
        LocalSprites(),
        MemoryLedger(),
        source,
        body2,
        redactor=Redactor(),
        changed=frozenset({"calc.py"}),
        name="cqa-over-cap",
        deadline_s=300,
        clock=FakeClock(),
        root=str(tmp_path / "bridge2"),
        history_bundle=over,
    )
    assert report2.status is RunnerStatus.COMPLETED, report2.note
    no_history, read = results2
    assert no_history.status is Status.UNAVAILABLE
    assert "exceeds" in no_history.error.text
    assert read.status is Status.OK


def test_a_refetch_that_fails_after_a_restage_names_the_gap(tmp_path):
    """The re-stage's re-fetch can fail -- the bundle the controller held
    no longer fetches into the rebuilt repository. The history tools then
    report the named gap, saying the re-fetch failed, not a broken git
    error, and the run's other tools are untouched."""
    calls = []

    class FlakyHistory:
        match = "refs/atlas-history/head"

        def handler(self, script, _stdin):
            calls.append(script)
            if len(calls) == 1:
                return "atlas-history:ok", 0
            return "atlas-history:fetch-failed", 0

    out = b"1 passed in 0.01s\n"

    def answer(script):
        return staged() + framed(0, out)

    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            FlakyHistory(),
            ReplyRule("__ATLAS_RUN__", answer),
        )
    )
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        results.append(bridge.call("git_log", {}))
        results.append(bridge.call("read_file", {"path": "calc.py"}))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-refetch-fails",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
        history_bundle=b"fake bundle bytes",
        history_base="a" * 40,
    )
    run_result, log, read = results
    assert run_result.status is Status.OK
    assert log.status is Status.UNAVAILABLE
    assert "re-fetch failed" in log.error.text
    assert "the history bundle" in log.error.text
    # The gap names its cause (issue #1463).
    assert "could not be fetched into the staged repository" in log.error.text
    assert read.status is Status.OK
    # The staging's own fetch, the re-stage before `run_tests`, and the one
    # more try a history call makes on a lost history (issue #1463).
    assert len(calls) == 3


HISTORY_SOURCE_FILES = {
    "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
    "test_calc.py": (
        b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n"
    ),
}


@pytest.mark.parametrize("between", ["run_tests", "grep"])
def test_a_refetch_that_fails_once_does_not_cost_the_session_its_history(
    tmp_path, monkeypatch, between
):
    """Issue #1463: one failed re-fetch marked the history lost for good,
    though every later re-stage fetched the bundle again. The next history
    call tries once more, whether the runner is suspect (`run_tests` ran
    code after the loss) or the re-stage that lost it was the last thing
    to touch the repository (`grep`)."""
    import atlas_reviewer.bridge as bridge_module

    _repo, base, head, bundle = _seed_history(tmp_path)
    tarball = source_tarball(HISTORY_SOURCE_FILES)
    refetch = bridge_module.Bridge._refetch_history
    attempts = []

    def flaky(self, held):
        attempts.append(held)
        if len(attempts) == 1:
            raise BoundaryError("the connection dropped mid-fetch")
        refetch(self, held)

    monkeypatch.setattr(bridge_module.Bridge, "_refetch_history", flaky)
    results = []

    def body(bridge):
        bridge._suspect = True
        args = {} if between == "run_tests" else {"pattern": "total", "regex": True}
        results.append(bridge.call(between, args))
        assert len(attempts) == 1, results[0].error
        results.append(bridge.call("git_log", {}))
        return "done"

    report, *_ = bridge_run(
        tmp_path,
        body,
        source=SourceTrees(tarball, tarball, base, head),
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    first, log = results
    assert first.status is Status.OK
    assert log.status is Status.OK, log.error
    assert "the change under review" in log.content.text
    assert len(attempts) == 2


EVERY_TOOL = {
    "bash": {"command": "echo hi"},
    "diff_file": {"path": "calc.py"},
    "diff_stat": {},
    "git_blame": {"path": "calc.py", "line": 2},
    "git_log": {},
    "git_show": {"rev": "c" * 40},
    "grep": {"pattern": "total", "regex": True},
    "list_files": {},
    "mutate": {"path": "calc.py", "line": 2, "operator": "remove-guard"},
    "read_file": {"path": "calc.py"},
    "run_probe": {"content": "def test_p():\n    assert 1\n"},
    "run_tests": {},
}


@pytest.mark.parametrize("error", [BoundaryError, StreamTimeoutError])
def test_a_failed_restage_ends_a_call_and_never_the_lens(tmp_path, monkeypatch, error):
    """Issue #1463: whichever tool is next after code ran in the runner
    re-stages first, and a connection lost there is that call's result.
    From the history tools it left `Bridge.call` and ended the lens."""
    import atlas_reviewer.bridge as bridge_module

    assert set(EVERY_TOOL) == set(TOOLS)
    local = {"read_file", "list_files"}  # answered from the controller's copy
    base, head = "b" * 40, "c" * 40
    results = {}

    def failing(self):
        text = "the re-stage's connection dropped"
        if error is StreamTimeoutError:
            raise error(text, received=b"", first_byte=False)
        raise error(text)

    def body(bridge):
        monkeypatch.setattr(bridge_module.Bridge, "_restage", failing)
        for tool, args in EVERY_TOOL.items():
            bridge._suspect = True
            results[tool] = bridge.call(tool, args)
        return "done"

    sprites = _sweep_sprites("", "")
    sprites.rules = (
        ReplyRule("refs/atlas-history/head", lambda _script: "atlas-history:ok"),
        *sprites.rules,
    )
    run_bridge(
        sprites,
        MemoryLedger(),
        SourceTrees(source_tarball(SUITE), source_tarball(SUITE), base, head),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-restage-fails",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
        history_bundle=b"fake bundle bytes",
        history_base="a" * 40,
    )
    assert set(results) == set(TOOLS)
    for tool, result in results.items():
        if tool in local:
            assert result.status is Status.OK, tool
            continue
        assert result.status in (Status.UNAVAILABLE, Status.TIMED_OUT), tool
        assert "the re-stage's connection dropped" in result.error.text, tool


class _UploadCounter(LocalSprites):
    """Counts the tree-tarball and history-bundle uploads a run makes, by
    the paths their fs/write requests name: one request writes one
    controller-chosen path whole, and the paths are recorded raw, so a
    caller that pre-encodes or shell-quotes them is visible."""

    def __init__(self):
        super().__init__()
        self.tarball_uploads = 0
        self.bundle_uploads = 0
        self.write_paths: list[str] = []

    def write_file(self, name, path, data, timeout_s=None):
        if ".tar.gz" in path:
            self.tarball_uploads += 1
        elif "history.bundle.part" in path:
            self.bundle_uploads += 1
        self.write_paths.append(path)
        return super().write_file(name, path, data)


class _TamperedKeeper(_UploadCounter):
    """A daemon an executed run left behind rewrites the keeper's base
    tarball once, just before the first re-stage reads it: recompressed,
    the same tree, so only the digest check can see the rewrite. The
    re-stage exec's aftermath is recorded: whether the repository the
    staging built still exists right after the stale reuse exec."""

    def __init__(self, tmp_path):
        super().__init__()
        self.tmp_path = tmp_path
        self.armed = True
        self.repo_git_intact: bool | None = None

    def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
        script = argv[-1]
        tampered = False
        if self.armed and "atlas-restage" in script:
            import glob as globmod
            import gzip as gzipmod

            self.armed = False
            tampered = True
            for keeper in globmod.glob(
                str(self.tmp_path / "**/keeper/base.tar.gz"), recursive=True
            ):
                with open(keeper, "rb") as handle:
                    original = handle.read()
                with open(keeper, "wb") as handle:
                    handle.write(
                        gzipmod.compress(gzipmod.decompress(original), compresslevel=1)
                    )
        out = super().exec(name, argv, stdin, timeout_s, first_byte_s)
        if tampered:
            # The reuse gate must run before anything is removed: right
            # after the stale reuse exec, the repository the staging
            # built is still there -- the gate reported stale and
            # stopped, it did not destroy anything first.
            import glob as globmod

            self.repo_git_intact = bool(
                globmod.glob(str(self.tmp_path / "**/repo.git"), recursive=True)
            )
        return out


def test_a_restage_reuses_the_keeper_copies_it_verifies(tmp_path):
    """A run tool executes PR code and marks the bridge suspect; the next
    call re-stages. The keeper copies -- the tree tarballs and the
    history bundle the staging left in the guest -- let that re-stage
    rebuild without re-uploading either (issue #1010): the copies are
    digest-checked against the bytes the controller holds inside the
    rebuild itself, so executed code rewriting anything it can reach --
    the keeper included, it being the same user -- is caught there, and
    only a copy that fails the check is re-uploaded."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    source = SourceTrees(
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        base,
        head,
    )
    sprites = _UploadCounter()
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        results.append(bridge.call("git_log", {}))
        return "done"

    report, *_ = bridge_run(
        tmp_path,
        body,
        source=source,
        sprites=sprites,
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    run_result, log = results
    assert run_result.status is Status.OK and run_result.head_sha == head
    assert log.status is Status.OK
    assert "the change under review" in log.content.text
    # The staging's own uploads, and nothing after: the restage reused
    # the keeper copies instead of re-sending the trees or the bundle.
    assert sprites.tarball_uploads == 2
    assert sprites.bundle_uploads == 1
    # The write paths are the controller's raw paths: the client
    # urlencodes the path parameter once, so a caller that pre-encoded or
    # shell-quoted them would double-encode on the wire.
    assert sprites.write_paths == [
        f"{tmp_path}/bridge/base.tar.gz",
        f"{tmp_path}/bridge/head.tar.gz",
        f"{tmp_path}/bridge/history.bundle.part00",
    ]


def test_a_tampered_keeper_copy_is_reuploaded_and_the_restage_still_succeeds(
    tmp_path,
):
    """The keeper is the same user's filesystem, so executed code can
    rewrite it too: reuse is gated on the digest check inside the
    rebuild, not on the copy's presence. A rewritten keeper copy is
    reported stale, the controller re-uploads the bytes it holds, the
    rebuild still answers with the recorded commits, and the fresh upload
    re-seeds the keeper for the next restage."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    sprites = _TamperedKeeper(tmp_path)
    source = SourceTrees(
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        base,
        head,
    )
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        results.append(bridge.call("git_log", {}))
        return "done"

    report, *_ = bridge_run(
        tmp_path,
        body,
        source=source,
        sprites=sprites,
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    run_result, log = results
    assert run_result.status is Status.OK
    assert log.status is Status.OK
    # Two staging uploads, two re-uploads: the tampered keeper copy sent
    # the first restage back to the controller's bytes.
    assert sprites.tarball_uploads == 4
    # The stale reuse exec stopped before removing anything: the
    # repository the staging built was still standing when the exec
    # returned -- the gate ran first, the `rm -rf` never did.
    assert sprites.repo_git_intact is True
    # The fresh upload re-seeded the keeper: what sits there now is the
    # controller's own bytes, ready for the next restage.
    (keeper,) = tmp_path.rglob("keeper/base.tar.gz")
    import hashlib as hashlibmod

    assert hashlibmod.sha256(keeper.read_bytes()).hexdigest() == (
        hashlibmod.sha256(source.base).hexdigest()
    )


def test_a_tampered_keeper_bundle_is_reported_stale_and_reuploaded(tmp_path):
    """The keeper's bundle copy is the same user's filesystem, so executed
    code can rewrite it too -- with equivalent content, even: a second
    bundle of the same repository serves the same history through the
    fetch and the head check, so the digest gate is the only layer that
    sees the rewrite. The rewritten copy is reported stale, the
    controller re-uploads the bundle it holds, and the history the tools
    read is still the real one; a presence-only gate -- any bundle file
    in the keeper fetched, no digest asked -- would fetch the rewrite and
    never re-upload."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    # The rewrite: the same repository, the same ref, packed at a
    # different compression -- equivalent content, different bytes, so
    # only the digest gate can tell it from the controller's bundle.
    subprocess.run(
        [
            "git",
            "-c",
            "pack.compression=1",
            "bundle",
            "create",
            str(tmp_path / "history-forged.bundle"),
            "refs/heads/atlas-history",
        ],
        cwd=_repo,
        check=True,
        capture_output=True,
    )
    forged = (tmp_path / "history-forged.bundle").read_bytes()
    assert forged != bundle

    class TamperedBundle(_UploadCounter):
        def __init__(self, tmp_path, forged):
            super().__init__()
            self.tmp_path = tmp_path
            self.forged = forged
            self.armed = True

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if self.armed and "atlas-restage" in script:
                import glob as globmod

                self.armed = False
                for keeper in globmod.glob(
                    str(self.tmp_path / "**/keeper/history.bundle"),
                    recursive=True,
                ):
                    with open(keeper, "wb") as handle:
                        handle.write(self.forged)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    source = SourceTrees(
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        base,
        head,
    )
    sprites = TamperedBundle(tmp_path, forged)
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        results.append(bridge.call("git_log", {}))
        return "done"

    report, *_ = bridge_run(
        tmp_path,
        body,
        source=source,
        sprites=sprites,
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    run_result, log = results
    assert run_result.status is Status.OK
    assert log.status is Status.OK
    assert "the change under review" in log.content.text
    # The rewrite was not fetched: the gate reported the keeper's copy
    # stale, the controller re-uploaded the bundle it holds, and the
    # re-fetch served the real history. A presence-only gate fetches the
    # rewrite and leaves the upload count at the staging's one.
    assert sprites.bundle_uploads == 2


def test_the_history_survives_a_restage(tmp_path):
    """A run tool executes PR code and marks the bridge suspect; the next
    call re-stages from the tarballs. The real history the bundle brought
    lives in the repository the staging rebuilds, so the re-stage fetches
    the bundle's ref again -- from the keeper's digest-checked copy of
    it: a history call after a run tool still reads, and one whose
    re-fetch fails reports the named gap instead of a broken git error."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    source = SourceTrees(
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        source_tarball(
            {
                "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
                "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
            }
        ),
        base,
        head,
    )
    results = []

    def body(bridge):
        results.append(bridge.call("run_tests", {}))
        results.append(bridge.call("git_log", {}))
        results.append(bridge.call("git_blame", {"path": "calc.py", "line": 2}))
        return "done"

    report, *_ = bridge_run(
        tmp_path,
        body,
        source=source,
        history_bundle=bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    run_result, log, blame = results
    assert run_result.status is Status.OK and run_result.head_sha == head
    assert log.status is Status.OK
    assert "the change under review" in log.content.text
    assert blame.status is Status.OK
    assert blame.content.text.count("rounded later") == 1


def test_the_stale_verdicts_are_matched_on_their_own_line():
    """The re-stage and keeper re-fetch stale verdicts are line-anchored,
    like `parse_history`'s (issue #1023): guest output that quotes the
    tag inside a longer line -- a file name a `git add` warning echoes --
    is not the verdict, while the tag on its own line among other output
    is (the mutant that matches the tag as a substring reads the quoted
    line as stale and fails here)."""
    quoted = "warning: adding embedded repository: {}.txt\nstaged\n"
    assert not restage_stale(quoted.format("atlas-restage:stale"))
    assert not history_fetch_stale(quoted.format("atlas-history:stale"))
    assert restage_stale("checking\natlas-restage:stale\n")
    assert history_fetch_stale("checking\natlas-history:stale\n")


def test_parse_history_refuses_a_wrong_head_verdict():
    """The verification is what stands between a stale or wrong bundle's
    history and the lenses reading it as the pull request's own: a
    `wrong-head:<sha>` verdict is a staging failure naming the SHA the
    bundle actually carried (the round-1 review's mutant silenced the
    verdict and survived the suite -- this pins the branch)."""
    with pytest.raises(BoundaryError) as excinfo:
        parse_history(0, "atlas-history:wrong-head:" + "d" * 40 + "\n", "c" * 40)
    assert "not the pull request's" in str(excinfo.value)
    assert "d" * 40 in str(excinfo.value)


def test_a_bundle_carrying_a_different_head_is_a_named_staging_failure(
    tmp_path,
):
    """End to end: a bundle whose `atlas-history` ref points at a commit
    that is not the pull request's head is refused at staging -- the run
    completes, the history tools report the named no-history gap carrying
    the wrong-head reason, and no other tool is touched."""
    _repo, base, _head, _bundle = _seed_history(tmp_path)
    # A bundle whose atlas-history ref points at the BASE commit: the
    # fetched head is not the trees' head, which is the wrong-head
    # verdict's whole job to catch.
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }

    def git(*argv: str) -> None:
        subprocess.run(
            ["git", *argv],
            cwd=_repo,
            capture_output=True,
            env=env,
            check=True,
        )

    git("update-ref", "refs/heads/atlas-history", base)
    git("bundle", "create", str(tmp_path / "wrong.bundle"), "refs/heads/atlas-history")
    wrong_bundle = (tmp_path / "wrong.bundle").read_bytes()
    content = {
        "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
        "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
    }
    source = SourceTrees(source_tarball(content), source_tarball(content), base, HEAD)
    results = []

    def body(bridge):
        results.append(bridge.call("git_log", {}))
        results.append(bridge.call("read_file", {"path": "calc.py"}))
        return "done"

    report, *_ = bridge_run(
        tmp_path,
        body,
        source=source,
        history_bundle=wrong_bundle,
        history_base=base,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    log, read = results
    assert log.status is Status.UNAVAILABLE
    assert "not the pull request's" in log.error.text
    assert read.status is Status.OK


# ------------------------------------------------- the sandboxed bash tool


def test_the_bash_script_carries_the_no_root_guard():
    """The guard is structural, not incidental: the probe tool's test
    pins its guard by the shim's markers in the script, because an
    assertion on the command's printed euid cannot distinguish the guard
    on a runner whose test user is already non-root (the round-1 review's
    mutant -- as_nobody dropped from bash_script -- survived the suite
    for exactly that reason). The same structural pin here: the bash
    command runs wrapped in the guard shim, so dropping it fails."""
    staged = Staged(
        "/tmp/bridge",
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    script = bash_script(
        staged,
        validate("bash", {"command": "echo hi"}, frozenset(Rev)),
        ToolLimits(16 * 1024, 60),
    )
    assert "atlas-privilege-drop failed" in script  # the guard wraps the run
    assert "timeout -k 2 60" in script  # the same clock the run tools use


def test_the_collection_script_carries_the_no_root_guard_and_its_bound():
    """The collection probe runs repository code (pytest imports the
    copy's conftest and test modules), so its script carries the same
    two structural facts the bash script's pin names: the guard shim
    wraps the pytest run, and the run sits under the probe's own
    `timeout`. Pinned by the script's text and order -- bound, then
    guard, then the collection argv -- because a run on a non-root
    runner cannot tell a missing guard apart. Dropping `as_nobody`
    removes the script's only guard marker; replacing the bound with a
    bare `exec` removes the prefix."""
    script = collection_script(
        "/tmp/bridge",
        "/usr/bin/git",
        "/tmp/bridge/scratch/work",
        "h" * 40,
        TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    marker = "atlas-privilege-drop failed"
    bound = f"exec timeout -k {KILL_AFTER_S} {COLLECTION_BOUND_S} "
    assert script.count(marker) == 1
    assert script.count(bound) == 1
    assert script.index(bound) < script.index(marker)
    assert script.index(marker) < script.index("-m pytest --co -q")


def test_a_bash_command_runs_in_the_copy_as_the_non_root_user(tmp_path):
    """The sandboxed bash tool (D80's bash-tool update): the command runs
    in the lens's own disposable copy, as the non-root user, and sees the
    copy's files; nothing it writes reaches the repository or a later
    call."""
    (run, check, grep) = calls(
        tmp_path,
        (
            "bash",
            {"command": "id -u; ls; echo marker-written > bash_wrote_this.txt"},
        ),
        ("bash", {"command": "test ! -e bash_wrote_this.txt && echo gone"}),
        ("grep", {"pattern": "bash_wrote_this"}),
    )[0]  # fmt: skip
    assert run.status is Status.OK
    # The non-root user's id, not root's.
    assert run.content.text.splitlines()[0] != "0"
    assert "calc.py" in run.content.text
    # The file the first command wrote died with its copy.
    assert check.status is Status.OK
    assert "gone" in check.content.text
    assert grep.status is Status.OK
    assert grep.content.text.strip() in ("", "no match")


def test_a_bash_command_reads_the_staged_history_in_the_copy(tmp_path):
    """Git history over the pull request's range is readable inside the
    copy: the copy's .git file points at the staged repository, whose
    real history the bundle brought, so the model's own `git log` works
    without knowing where anything is staged."""
    _repo, base, head, bundle = _seed_history(tmp_path)
    head_content = {
        "calc.py": b"def total(xs):\n    return sum(xs)  # rounded later\n",
        "test_calc.py": b"from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n",
    }
    source = SourceTrees(
        source_tarball(head_content), source_tarball(head_content), base, head
    )
    (result,) = calls(
        tmp_path,
        (
            "bash",
            {
                "command": (
                    "git log --oneline --no-decorate "
                    f"{base}..refs/atlas-history/head"
                )
            },
        ),
        source=source,
        history_bundle=bundle,
        history_base=base,
    )[0]  # fmt: skip
    assert result.status is Status.OK
    assert "the change under review" in result.content.text


def test_a_bash_command_runs_under_verified_deny_all(tmp_path):
    """The egress rule the sandbox rests on: the bash exec runs after the
    verified deny-all flip, like every other exec of the review."""
    sprites = LocalSprites()
    (result,) = calls(
        tmp_path,
        ("bash", {"command": "echo marker-in-the-bash-script"}),
        sprites=sprites,
    )[0]  # fmt: skip
    assert result.status is Status.OK
    scripts = [argv[-1] for argv in sprites.argv_seen]
    bash_index = next(
        i for i, script in enumerate(scripts) if "marker-in-the-bash-script" in script
    )
    denied = [flag for _name, flag in sprites.policy_deny_named]
    assert denied[bash_index] is True


def test_a_bash_command_past_its_clock_times_out(tmp_path):
    limits = {**DEFAULT_LIMITS, "bash": ToolLimits(16 * 1024, 1)}
    (result,) = calls(
        tmp_path,
        ("bash", {"command": "sleep 5"}),
        limits=limits,
    )[0]  # fmt: skip
    assert result.status is Status.TIMED_OUT


def test_a_bash_command_is_refused_without_the_guard_interpreter(tmp_path):
    (result,) = calls(
        tmp_path,
        ("bash", {"command": "echo hi"}),
        pytest_candidates=(),
    )[0]  # fmt: skip
    assert result.status is Status.UNAVAILABLE
    assert "no interpreter on the runner image runs the no-root guard" in (
        result.error.text
    )


def test_a_bash_write_into_the_staged_repository_does_not_survive(tmp_path):
    """The copy's .git file points at the staged repository itself, so the
    model's command can write into repo.git -- a ref, a loose object, a
    config edit -- as the non-root user. The re-stage discipline that
    guards every other exec tool guards bash too: the next call's copy is
    built from the controller-held tarballs' repository, so nothing an
    earlier command left in repo.git reaches a later call."""
    (make, read) = calls(
        tmp_path,
        (
            "bash",
            {"command": 'echo tampered > "$(git rev-parse --git-dir)/marker"'},
        ),
        (
            "bash",
            {
                "command": (
                    'test ! -e "$(git rev-parse --git-dir)/marker" '
                    "&& echo wiped || echo survived"
                )
            },
        ),
    )[0]  # fmt: skip
    assert make.status is Status.OK
    # The file the first command wrote into repo.git is gone: the second
    # call's repository was rebuilt from the tarballs.
    assert read.status is Status.OK
    assert "wiped" in read.content.text


def test_a_bash_command_over_its_cap_is_refused(tmp_path):
    refused = one(tmp_path, "bash", {"command": "x" * (MAX_BASH_CHARS + 1)})
    assert refused.status is Status.REJECTED
    assert "over" in refused.error.text


def test_a_failed_bash_exec_still_marks_the_bridge_suspect(tmp_path):
    """The same invariant the base pinned for the run tools and the sweep,
    for the bash tool's own exec: the command's code runs during the
    exec, whatever the exec's outcome -- and the command's `.git` file
    points at the staged repository, so what it leaves behind reaches the
    next call's copy unless the bridge is marked suspect. An exec that
    raises -- here the machinery losing the reply mid-command -- leaves
    the bridge suspect, and the next call re-stages from the
    controller-held tarballs."""
    import atlas_reviewer.bridge as bridge_module

    class ExplodingBashRule:
        match = 'echo "gitdir:'

        def handler(self, script, _stdin):
            raise bridge_module.BoundaryError("the bash exec died mid-command")

    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ExplodingBashRule(),
            ExecRule("__ATLAS_BRIDGE__", "__ATLAS_BRIDGE__ 0 0 9 0 0\n", 0),
        )
    )
    restages = lambda: [
        c for c in sprites.calls if c[0] == "exec" and "atlas-restage" in c[2]
    ]
    results = []

    def body(bridge):
        try:
            bridge.call("bash", {"command": "echo hi"})
        except BoundaryError:
            pass
        assert bridge._suspect is True
        # A runner-side read (the regex grep) is what re-stages; the
        # content reads serve the controller's own copy and never touch
        # the runner. The count starts at the read, for the same
        # collection-probe reason the base's suspect tests name.
        before = len(restages())
        results.append(bridge.call("grep", {"pattern": "total", "regex": True}))
        assert len(restages()) - before == 1
        return "done"

    report = run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-bash-suspect",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert results[0].status is Status.OK


def test_every_guarded_script_declares_the_copy_a_safe_directory():
    """On a root runner the guarded execs run as the no-root guard's
    user, which is not the user that built the copy, its `.git` file or
    the staged repository -- and git (>= 2.35.2) refuses that ownership
    mismatch outright (`detected dubious ownership`), so every git call
    PR code makes in the copy would die. Each guarded script declares
    the copy a safe directory via the environment (protected config,
    honored in the subshell, unreachable from repo-local config),
    scoped to the copy's own path -- never `*` (the round-5 review's
    Major on #851; local tests run without the drop and cannot see
    this, so the pin is structural)."""
    staged = Staged(
        "/tmp/bridge",
        "/usr/bin/git",
        MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        shim_python=TrustedPython(SYSTEM_PYTHON, "3.12.3"),
    )
    expected = (
        "GIT_CONFIG_COUNT=1 "
        "GIT_CONFIG_KEY_0=safe.directory "
        "GIT_CONFIG_VALUE_0=/tmp/bridge/scratch/work"
    )
    scripts = {
        "bash": bash_script(
            staged,
            validate("bash", {"command": "echo hi"}, frozenset(Rev)),
            ToolLimits(16 * 1024, 60),
        ),
        "run_tests": run_test_script(
            staged,
            validate("run_tests", {}, frozenset(Rev)),
            ToolLimits(16 * 1024, 180),
        ),
        "run_probe": run_probe_script(
            staged,
            validate(
                "run_probe",
                {"content": "def test_x():\n    assert True\n"},
                frozenset(Rev),
            ),
            ToolLimits(16 * 1024, 180),
        ),
        "mutate": mutate_script(
            staged,
            validate(
                "mutate",
                {"path": "calc.py", "line": 2, "operator": "negate-condition"},
                frozenset(Rev),
            ),
            ToolLimits(16 * 1024, 180),
        ),
        "collection": collection_script(
            "/tmp/bridge",
            "/usr/bin/git",
            "/tmp/bridge/scratch/work",
            "h" * 40,
            TrustedPython(SYSTEM_PYTHON, "3.12.3"),
        ),
        "sweep baseline": sweep_baseline_script(
            staged,
            SweepGroup(
                "calc.py",
                ("test_calc.py",),
                (SweepSpec("calc.py", 2, "negate-condition"),),
            ),
            ToolLimits(16 * 1024, 60),
        ),
        "sweep spec": sweep_spec_script(
            staged,
            SweepGroup(
                "calc.py",
                ("test_calc.py",),
                (SweepSpec("calc.py", 2, "negate-condition"),),
            ),
            SweepSpec("calc.py", 2, "negate-condition"),
            ToolLimits(16 * 1024, 60),
        ),
    }
    for name, script in scripts.items():
        assert "GIT_CONFIG_VALUE_0=" in script, name
        assert expected in script, name
    # Scoped to the copy's own path: never the wildcard.
    for name, script in scripts.items():
        assert 'GIT_CONFIG_VALUE_0="*"' not in script, name
        assert "GIT_CONFIG_VALUE_0=*" not in script, name


def _head_repository(root: Path, files: dict[str, str]) -> str:
    """A staged repository at ``root`` whose objects are loose files; its
    head commit's id."""
    work = root.parent / "work"
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_DIR": str(root / "repo.git"), "GIT_WORK_TREE": str(work)}  # fmt: skip
    work.mkdir(exist_ok=True)
    root.mkdir()
    subprocess.run(["git", "init", "-q", "--bare", str(root / "repo.git")], check=True)
    for argv in (
        ("add", "-A"),
        ("commit", "-q", "--allow-empty", "-m", "head"),
    ):
        subprocess.run(["git", *argv], cwd=work, env=env, check=True)
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"], env=env, check=True, capture_output=True, text=True
    )  # fmt: skip
    return done.stdout.strip()


def _copy_scripts(root: Path, head: str) -> dict[str, str]:
    """Every script that runs something on a copy of the head tree."""
    python = TrustedPython(SYSTEM_PYTHON, "3.12.3")
    staged = Staged(
        str(root), "/usr/bin/git", MappingProxyType({Rev.HEAD: head}),
        pytest=python, shim_python=python,
    )  # fmt: skip
    limits = ToolLimits(16 * 1024, 60)
    spec = SweepSpec("calc.py", 1, "negate-condition")
    group = SweepGroup("calc.py", ("test_b.py",), (spec,))
    probe = {"content": "def test_x():\n    pass\n"}
    mutation = {"path": "calc.py", "line": 1, "operator": "negate-condition"}

    def call(tool, args):
        return validate(tool, args, frozenset(Rev))

    return {
        "bash": bash_script(staged, call("bash", {"command": "echo hi"}), limits),
        "run_tests": run_test_script(staged, call("run_tests", {}), limits),
        "run_probe": run_probe_script(staged, call("run_probe", probe), limits),
        "mutate": mutate_script(staged, call("mutate", mutation), limits),
        "collection": collection_script(
            str(root), "/usr/bin/git", staged.scratch, head, python
        ),
        "sweep baseline": sweep_baseline_script(staged, group, limits),
        "sweep spec": sweep_spec_script(staged, group, spec, limits),
    }


@pytest.mark.parametrize("fault", ["a missing blob", "no repository"])
def test_a_copy_that_could_not_be_built_runs_nothing(tmp_path, fault):
    """#1516: the staging's status was its last step's, an `echo` that
    always works, so a copy without the failing test passed as evidence."""
    root = tmp_path / "bridge"
    head = _head_repository(
        root,
        {"calc.py": "if 1:\n    pass\n", "test_b.py": "def test_b():\n    assert 0\n"},
    )
    repo = root / "repo.git"
    if fault == "no repository":
        shutil.rmtree(repo)
    else:
        blob = subprocess.run(
            ["git", f"--git-dir={repo}", "rev-parse", "HEAD:test_b.py"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()  # fmt: skip
        (repo / "objects" / blob[:2] / blob[2:]).unlink()
    for name, script in _copy_scripts(root, head).items():
        done = subprocess.run(
            ["/bin/sh", "-c", script], capture_output=True, text=True, check=False
        )
        said = [line for line in done.stdout.splitlines() if "atlas" in line.lower()]
        if name == "collection":
            assert said == ["atlas-collect:-1:"], done.stdout
        elif name.startswith("sweep"):
            assert said == [], done.stdout
        else:
            (line,) = said
            assert re.fullmatch(r"__ATLAS_STAGE__ [1-9]\d*", line), (name, line)


def test_an_empty_head_tree_still_stages(tmp_path):
    root = tmp_path / "bridge"
    head = _head_repository(root, {})
    for name in ("bash", "run_probe"):
        script = _copy_scripts(root, head)[name]
        done = subprocess.run(
            ["/bin/sh", "-c", script], capture_output=True, text=True, check=False
        )
        assert done.stdout.startswith("__ATLAS_STAGE__ 0\n"), (name, done)


def test_a_restaged_mutant_is_made_only_on_a_whole_copy():
    python = TrustedPython(SYSTEM_PYTHON, "3.12.3")
    staged = Staged(
        "/tmp/bridge", "/usr/bin/git", MappingProxyType({Rev.HEAD: "h" * 40}),
        pytest=python, shim_python=python,
    )  # fmt: skip
    mutation = MutationRecord("negate-condition", "calc.py", 1, "a", "b", "c" * 40)
    script = restage_script(staged, mutation, UnpackLimits(), {Rev.HEAD: "0" * 64})
    copy = stage_copy("/tmp/bridge", "/usr/bin/git", staged.scratch, "h" * 40)
    assert f"{copy} && \\\n  ( cd /tmp/bridge/scratch/work; exec timeout" in script


def test_guarded_env_exports_quotes_its_own_path():
    """The helper takes the raw scratch path and quotes it itself: a
    caller cannot hand it a pre-quoted word and double-quote the value
    into the environment (the contract the callers were silently
    depending on when they passed `shlex.quote`d strings)."""
    assert guarded_env_exports("/tmp/bridge/scratch/work") == (
        "export GIT_CONFIG_COUNT=1 "
        "GIT_CONFIG_KEY_0=safe.directory "
        "GIT_CONFIG_VALUE_0=/tmp/bridge/scratch/work; "
    )
    assert guarded_env_exports("/tmp/a b/work") == (
        "export GIT_CONFIG_COUNT=1 "
        "GIT_CONFIG_KEY_0=safe.directory "
        "GIT_CONFIG_VALUE_0='/tmp/a b/work'; "
    )


RANK_ORDER_SUITE = {
    "aa_slow.py": b"def slow(n):\n    if n > 9:\n        return 0\n    return n\n",
    "test_aa_slow.py": (
        b"from aa_slow import slow\n\ndef test_slow():\n    assert slow(5) == 5\n"
    ),
    "zz_auth.py": (
        b"def top(n):\n    if n < 0 or n > 9:\n        return 0\n    return n\n"
    ),
    "test_zz_auth.py": (
        b"from zz_auth import top\n\ndef test_top():\n    assert top(5) == 5\n"
    ),
}
RANK_ORDER_DIFF = (
    "diff --git a/aa_slow.py b/aa_slow.py\n"
    "--- a/aa_slow.py\n"
    "+++ b/aa_slow.py\n"
    "@@ -1,3 +1,4 @@\n"
    " def slow(n):\n"
    "+    if n > 9:\n"
    "+        return 0\n"
    "     return n\n"
    "diff --git a/zz_auth.py b/zz_auth.py\n"
    "--- a/zz_auth.py\n"
    "+++ b/zz_auth.py\n"
    "@@ -1,3 +1,4 @@\n"
    " def top(n):\n"
    "+    if n < 0 or n > 9:\n"
    "+        return 0\n"
    "     return n\n"
)


def test_the_sweep_spends_its_wall_on_the_best_ranked_groups_first(tmp_path):
    """The plan is ranked by relevance, but the groups ran alphabetically
    by module against the one shared wall budget -- the #846 defect moved
    from plan time back to run time: the alphabetically first module's
    slow scoped runs spent the wall, and the top-ranked spec's group, in
    a later module, came back inconclusive named. The groups now run in
    the plan's own rank order -- a group's place is its best spec's
    place -- so a slow low-ranked module cannot starve the spec the plan
    put first. The clock the low-ranked group's baseline chunk advances is
    the fake clock the loop reads between chunks."""
    clock = FakeClock()
    budget = SWEEP_BUDGET_S

    def baseline_answer(script):
        module = "aa_slow" if "aa_slow.py" in script else "zz_auth"
        if module == "aa_slow":
            # The low-ranked module's baseline chunk is slow: its exec
            # consumes more than the pass's whole wall.
            clock.advance(budget + 1.0)
        return _tagged(f"atlas-baseline:{module}.py:0")

    def spec_answer(script):
        return _tagged("atlas-sweep:0:0")

    sprites = FakeSprites(
        rules=(
            ReplyRule(
                "atlas-git",
                lambda _script: (
                    "atlas-git:/usr/bin/git\ngit version 2.43.0\n"
                    f"atlas-pytest:{PYENV_PYTHON}:3.13.7\n"
                    f"atlas-shim:{PYENV_PYTHON}:3.13.7\n"
                ),
            ),
            ReplyRule(
                "atlas-staged",
                lambda _script: (
                    f"atlas-staged:base:{'b' * 40}\natlas-staged:head:{'c' * 40}\n"
                ),
            ),
            ReplyRule("atlas-collect", lambda _script: "atlas-collect:0:\n"),
            ReplyRule("atlas-baseline", baseline_answer),
            ReplyRule("atlas-sweep", spec_answer),
        )
    )
    results = []

    def body(bridge):
        results.append(bridge.sweep(bridge.sweep_plan(RANK_ORDER_DIFF), clock=clock))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(RANK_ORDER_SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-rank-order",
        deadline_s=60,
        clock=clock,
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    by_spec = {(v.spec.path, v.spec.operator, v.spec.operand): v for v in verdicts}
    top = by_spec[("zz_auth.py", "drop-operand", 1)]
    assert top.outcome == "survived", (
        f"the top-ranked spec's group was starved: {top.note}"
    )


def test_a_failed_restage_between_groups_costs_the_sweep_one_group(
    tmp_path, monkeypatch
):
    """Issue #1463: the sweep re-stages between groups, and a connection
    lost there raised out of it, so the finished groups' verdicts went
    too. It costs the group that needed it, by name, and the next group
    tries again."""
    import atlas_reviewer.bridge as bridge_module

    files = {
        name: source
        for module in ("one", "two", "three")
        for name, source in (
            (f"{module}.py", SWEEP_MODULE),
            (f"test_{module}.py", SWEEP_TEST.replace(b"clamp", module.encode(), 1)),
        )
    }
    diff = "".join(
        SWEEP_DIFF.replace("clamp.py", f"{module}.py")
        for module in ("one", "two", "three")
    )
    restage = bridge_module.Bridge._restage
    restages = []

    def flaky(self):
        restages.append(self)
        if len(restages) == 2:
            raise BoundaryError("the re-stage's connection dropped")
        restage(self)

    def baseline(script):
        module = next(m for m in ("one", "two", "three") if f"test_{m}.py" in script)
        return _tagged(f"atlas-baseline:{module}.py:0")

    sprites = _sweep_sprites(
        "",
        _tagged("atlas-sweep:0:0"),
        baseline_rule=ReplyRule("atlas-baseline", baseline),
    )
    results = []

    def body(bridge):
        monkeypatch.setattr(bridge_module.Bridge, "_restage", flaky)
        bridge._suspect = True
        results.append(bridge.sweep(bridge.sweep_plan(diff), clock=FakeClock()))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        SourceTrees(source_tarball(files), source_tarball(files), OLD, HEAD),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-sweep-restage",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    (verdicts,) = results
    assert len(restages) == 3
    by_module = {}
    for verdict in verdicts:
        by_module.setdefault(verdict.spec.path, set()).add(verdict.outcome)
    assert sorted(map(sorted, by_module.values())) == [
        ["inconclusive"],
        ["survived"],
        ["survived"],
    ]
    lost = [v for v in verdicts if v.outcome == "inconclusive"]
    assert all("the re-stage's connection dropped" in v.note for v in lost)


@pytest.mark.parametrize("fault", ["restage", "reply"])
def test_a_failed_grounding_command_keeps_the_other_commands_results(
    tmp_path, monkeypatch, fault
):
    """Issue #1463: a re-stage that failed before the second command, or a
    reply of the wrong shape to it, raised out of the pass and took the
    first command's result along."""
    import atlas_reviewer.bridge as bridge_module
    from atlas_reviewer.grounding import GroundingCommand

    restage = bridge_module.Bridge._restage
    restages = []

    def flaky(self):
        restages.append(self)
        if fault == "restage" and len(restages) == 2:
            raise BoundaryError("the re-stage's connection dropped")
        restage(self)

    def answer(script):
        if fault == "reply" and "second" in script:
            return staged() + staged()
        return staged() + framed(0, b"fine\n")

    sprites = _sweep_sprites("", "")
    sprites.rules = (*sprites.rules, ReplyRule("__ATLAS_RUN__", answer))
    results = []

    def body(bridge):
        monkeypatch.setattr(bridge_module.Bridge, "_restage", flaky)
        bridge._suspect = True
        commands = [
            GroundingCommand("lint", f"ruff check {name}.py", "ruff", "ci.yml")
            for name in ("first", "second", "third")
        ]
        results.append(bridge.grounding(commands, clock=FakeClock()))
        return "done"

    run_bridge(
        sprites,
        MemoryLedger(),
        trees(SUITE),
        body,
        redactor=Redactor(),
        changed=frozenset(),
        name="cqa-grounding-restage",
        deadline_s=60,
        clock=FakeClock(),
        root=str(tmp_path / "bridge"),
        pytest_candidates=(PYENV_PYTHON,),
    )
    ((first, second, third),) = results
    assert first.ran and first.exit == 0
    assert not second.ran
    assert (
        "connection dropped" if fault == "restage" else "not a staging step"
    ) in second.note
    assert third.ran and third.exit == 0


def test_a_bash_reply_of_the_wrong_shape_is_unavailable(tmp_path):
    (result,), _ = fake_bridge(
        tmp_path,
        lambda _script: staged() + staged(),
        (("bash", {"command": "echo hi"}),),
    )
    assert result.status is Status.UNAVAILABLE
    assert "not a staging step" in result.error.text


def test_the_changed_spans_rank_only_the_innermost_changed_def():
    """A line added inside a nested def changes the nested def, not
    every function that encloses it: the outer function's own
    pre-existing guards do not rank as changed-function guards because
    an inner def they contain was edited."""
    module = (
        b"def outer(n):\n"
        b"    if n < 0 or n > 9:\n"  # the outer's own guard, pre-existing
        b"        return 0\n"
        b"    def inner(v):\n"
        b"        probe(v)\n"  # the added line lives here
        b"        return v\n"
        b"    return inner(n)\n"
    )
    diff = (
        "diff --git a/widen.py b/widen.py\n"
        "--- a/widen.py\n"
        "+++ b/widen.py\n"
        "@@ -1,6 +1,7 @@\n"
        " def outer(n):\n"
        "     if n < 0 or n > 9:\n"
        "         return 0\n"
        "     def inner(v):\n"
        "+        probe(v)\n"
        "         return v\n"
        "     return inner(n)\n"
    )
    specs = sweep_specs(diff, {"widen.py": module})
    # The nested def carries no guard, so nothing ranks tier 1 here; the
    # outer's own BoolOp must not appear by virtue of enclosing the edit.
    assert SweepSpec("widen.py", 2, "drop-operand", 1) not in specs
    assert SweepSpec("widen.py", 2, "drop-operand", 2) not in specs


def test_a_command_the_remaining_wall_cannot_fit_is_named_not_clamped(tmp_path):
    """The pass's budget is a bound, not a suggestion: a command the
    remaining wall cannot fit at its full per-command budget is named,
    never started into a clamped exec whose timeout would read as a tool
    outcome CI's run never produced (round-1 review of #871)."""
    per_command = GROUNDING_RUN_BOUND_S + EXEC_SLACK_S + MUTATE_STAGE_SLACK_S
    results: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        results.extend(
            bridge.grounding(plan.commands, clock=FakeClock(), budget_s=per_command - 1)
        )
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source())
    assert results
    assert all(
        "the grounding pass's remaining wall could not fit this command" in r.note
        for r in results
    )
    assert all(
        f"{per_command - 1:.0f}s left of a {per_command - 1:.0f}s budget, "
        f"{per_command:.0f}s needed per command" in r.note
        for r in results
    )
    assert all(r.exit is None for r in results)


class _SteppedClock:
    """A clock whose `monotonic` reads follow a script and then hold the
    last value: the grounding pass reads it once at its start and once
    before each command, so `[0, 0, 300]` is "the first command took 300s"."""

    def __init__(self, reads: list[float]) -> None:
        self._reads = list(reads)

    def monotonic(self) -> float:
        return self._reads.pop(0) if len(self._reads) > 1 else self._reads[0]


def test_the_default_grounding_budget_is_ten_minutes_and_starts_a_second_command(
    tmp_path,
):
    """Issue #1012: without a repo line the pass's budget is 600s, so a
    second command that begins 300s in (300s left, 255s needed) starts.
    A mutant restoring the old 540s default leaves 240s there and skips
    it."""
    assert GROUNDING_BUDGET_S == 600
    results: list[object] = []

    def body(bridge):
        plan = bridge.grounding_plan()
        results.extend(
            bridge.grounding(plan.commands, clock=_SteppedClock([0, 0, 300]))
        )
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source())
    assert [r.ran for r in results] == [True, True]


def test_a_configured_grounding_budget_reaches_the_pass(tmp_path):
    """Issue #1012: `budget_s` is the pass's whole wall. At 500s the same
    second command (200s left, 255s needed) is named, not started, and the
    note carries the configured figure. A mutant that ignores the argument
    for the default starts it."""
    results: list[object] = []

    def body(bridge):
        plan = bridge.grounding(
            bridge.grounding_plan().commands,
            clock=_SteppedClock([0, 0, 300]),
            budget_s=500.0,
        )
        results.extend(plan)
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source())
    assert [r.ran for r in results] == [True, False]
    assert "200s left of a 500s budget" in results[1].note


def test_an_unusable_grounding_budget_is_refused_before_anything_runs(tmp_path):
    """Issue #1012: a zero, negative, non-finite, boolean or non-numeric
    budget raises rather than silently running with some other figure. A
    mutant that drops the check lets `-1` skip every command quietly and
    `"600"` raise a TypeError instead."""
    refused: list[object] = []

    def body(bridge):
        commands = bridge.grounding_plan().commands
        for bad in (0, -1, float("nan"), float("inf"), True, "600"):
            with pytest.raises(ValueError, match="grounding budget"):
                bridge.grounding(commands, clock=FakeClock(), budget_s=bad)
            refused.append(bad)
        return "done"

    bridge_run(tmp_path, body, source=_grounding_source())
    assert len(refused) == 6


def test_sweep_groups_prefer_the_tests_the_pull_request_changed_and_cap():
    """Speed item 1 (2026-12-07): a widely imported module's importer set
    is most of the suite, and the sweep's wall budget died on its first
    chunks' whole-suite runs. A group's selectors stay the importer set,
    with the pull request's own changed test files among them ordered
    first, bounded to the selector cap -- and the cut is carried on the
    group, so the evidence names what did not run instead of reading as
    the whole importer set."""
    from atlas_reviewer.bridge import SWEEP_SELECTOR_CAP

    specs = sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE})
    contents = {
        "clamp.py": SWEEP_MODULE,
        "test_clamp.py": SWEEP_TEST,
        **{f"test_other_{index}.py": SWEEP_TEST for index in range(20)},
    }
    (group,) = sweep_groups(specs, contents, frozenset({"test_other_0.py"}))
    assert group.selectors[0] == "test_other_0.py"
    assert len(group.selectors) == SWEEP_SELECTOR_CAP
    assert group.cut == 21 - SWEEP_SELECTOR_CAP
    # No cut, and no reordering, when the importer set fits the cap.
    (small,) = sweep_groups(
        specs,
        {"clamp.py": SWEEP_MODULE, "test_clamp.py": SWEEP_TEST},
        frozenset({"test_clamp.py"}),
    )
    assert small.selectors == ("test_clamp.py",)
    assert small.cut == 0


def test_the_selector_cut_reaches_the_verdicts_notes(tmp_path):
    """The cut is not silent: every verdict the cut group produced names
    the bounded slice the sweep ran, so a survivor is never read as swept
    against the whole importer set."""
    files = {
        "clamp.py": SWEEP_MODULE,
        **{f"test_other_{index}.py": SWEEP_TEST for index in range(20)},
    }
    source = SourceTrees(source_tarball(files), source_tarball(files), OLD, HEAD)
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:clamp.py:0"), _tagged("atlas-sweep:0:0")
    )
    results = []

    def body(bridge):
        results.append(bridge.sweep(bridge.sweep_plan(SWEEP_DIFF), clock=FakeClock()))
        return "done"

    report, *_ = bridge_run(tmp_path, body, source=source, sprites=sprites)
    assert report.status is RunnerStatus.COMPLETED, report.note
    (verdicts,) = results
    assert verdicts
    assert all(
        "bounded slice of the importing test files" in verdict.note
        for verdict in verdicts
    )


def test_a_changed_test_that_does_not_import_the_module_runs_nowhere():
    """The selector set stays the importer set: the pull request's changed
    test files are a preference inside it, not an addition to it. A
    changed test file that does not import the mutated module is not the
    sweep's evidence for that module's mutants -- it runs nowhere in the
    sweep -- and a changed test cannot conjure a group for a module
    nothing imports."""
    specs = sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE})
    unrelated = b"def test_standalone():\n    assert True\n"
    contents = {
        "clamp.py": SWEEP_MODULE,
        "test_clamp.py": SWEEP_TEST,
        "test_unrelated.py": unrelated,
    }
    (group,) = sweep_groups(specs, contents, frozenset({"test_unrelated.py"}))
    assert group.selectors == ("test_clamp.py",)
    assert group.cut == 0
    assert (
        sweep_groups(
            sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE}),
            {"clamp.py": SWEEP_MODULE, "test_unrelated.py": unrelated},
            frozenset({"test_unrelated.py"}),
        )
        == ()
    )


def test_the_cut_note_names_the_pull_request_s_own_changed_tests_cut(tmp_path):
    """When the cap cuts the pull request's own changed test files, the
    verdicts' note says how many of them were cut, not only the slice's
    bounds: a survivor against a slice missing changed tests reads
    differently than one against a slice missing only other importers."""
    from atlas_reviewer.bridge import SWEEP_SELECTOR_CAP

    files = {
        "clamp.py": SWEEP_MODULE,
        **{f"test_c{index:02d}.py": SWEEP_TEST for index in range(15)},
    }
    changed = frozenset(f"test_c{index:02d}.py" for index in range(15))
    specs = sweep_specs(SWEEP_DIFF, {"clamp.py": SWEEP_MODULE})
    (group,) = sweep_groups(specs, files, changed)
    assert len(group.selectors) == SWEEP_SELECTOR_CAP
    assert group.cut == len(changed) - SWEEP_SELECTOR_CAP
    assert group.changed_cut == group.cut

    source = SourceTrees(source_tarball(files), source_tarball(files), OLD, HEAD)
    sprites = _sweep_sprites(
        _tagged("atlas-baseline:clamp.py:0"), _tagged("atlas-sweep:0:0")
    )
    results = []

    def body(bridge):
        results.append(bridge.sweep(bridge.sweep_plan(SWEEP_DIFF), clock=FakeClock()))
        return "done"

    report, *_ = bridge_run(
        tmp_path, body, source=source, sprites=sprites, changed=changed
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    (verdicts,) = results
    assert verdicts
    assert all(
        f"{group.changed_cut} of the cut were the pull request's own "
        "changed test files" in verdict.note
        for verdict in verdicts
    )
