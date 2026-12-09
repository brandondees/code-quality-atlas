# SPDX-License-Identifier: MIT
# tests/test_ci_reviewer_shard_guard.py
"""The reviewer suite's CI shards are a partition of the suite, proved
mechanically.

The `reviewer-tests` job runs the reviewer suite as a matrix of shards
selected by `--shard=I/N`, whose split lives in
`atlas_reviewer/tests/conftest.py` as a stable hash of the node id. A
partition has two directions to fail in, and both are silent at the CI
layer: a test no shard selects is never run (the suite shrinks while every
shard goes green), and a test two shards select runs twice (wasted runner
time, and a green whose meaning drifts). The same failure shapes apply to
the honest anchor eval-run specifically: a dropped honest run would let
the push arm pass without ever executing the anchor's declared commands,
and a duplicated one would pay it twice. These guards pin the partition
over the suite's real collected node ids, the plugin hook that enforces
it, and the matrix/invocation lockstep in ci.yml -- in the repo's
established `test_ci_*` shape."""

import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest
import yaml

from atlas_reviewer.tests.conftest import shard_of

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
SMALL_MODULE = "atlas_reviewer/tests/test_tracing.py"
E2E_ID = (
    "atlas_reviewer/tests/test_snapshot.py"
    "::test_the_anchor_fixture_runs_offline_through_eval_run"
)
_INVOCATION = re.compile(r"^python -m pytest atlas_reviewer/tests(?:\s|$)")


@lru_cache(maxsize=1)
def _collected_ids(target: str) -> tuple[str, ...]:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            target,
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert completed.returncode == 0, (
        f"collecting {target} failed:\n{completed.stdout}\n{completed.stderr}"
    )
    ids = tuple(
        line.strip() for line in completed.stdout.splitlines() if "::" in line.strip()
    )
    assert ids, f"collecting {target} yielded no node ids -- parse drift"
    assert len(ids) == len(set(ids)), "collection itself produced duplicate ids"
    return ids


def _reviewer_tests_job() -> dict:
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    job = ci["jobs"]["reviewer-tests"]
    assert isinstance(job, dict), "the reviewer-tests job moved or reshaped"
    return job


def _matrix_shards() -> list[int]:
    shards = _reviewer_tests_job()["strategy"]["matrix"]["shard"]
    assert shards == list(range(len(shards))), (
        f"the reviewer-tests matrix's shard list is {shards!r} -- expected "
        "the 0-based contiguous range the --shard=I/N invocations name"
    )
    return shards


def test_the_matrix_and_the_invocations_agree_on_the_shard_count():
    """The matrix's `shard:` list and every suite invocation's
    `--shard=I/N` must name the same count: a drift would make the
    selected slices stop tiling the suite -- one slice no matrix entry
    selects (never run), or two entries selecting the same slice (run
    twice)."""
    count = len(_matrix_shards())
    invocations = _suite_invocations()
    for run in invocations:
        assert f"--shard=${{{{ matrix.shard }}}}/{count}" in run, (
            f"the invocation no longer selects one of {count} matrix "
            f"shards: {run!r} -- update the matrix and the invocations "
            "together"
        )


def _suite_invocations() -> list[str]:
    """The reviewer-tests job's suite commands, matched exactly: a step's
    `run` counts here only where a line opens with the literal interpreter
    plus module plus path -- a mention in prose, an option value or a
    differently rooted invocation must not inflate the count the guards
    below walk."""
    invocations = []
    for step in _reviewer_tests_job()["steps"]:
        for line in (step.get("run") or "").splitlines():
            if _INVOCATION.match(line.strip()):
                invocations.append(line.strip())
    assert invocations, "the reviewer-tests job carries no suite invocation"
    assert len(invocations) == 2, (
        f"the reviewer-tests job carries {len(invocations)} suite "
        "invocations, expected 2 (the pull-request arm and the full-suite "
        "arm) -- a re-spelled invocation dropped out of every guard's walk "
        "below; update this count with the invocations together"
    )
    return invocations


def test_every_shard_invocation_defers_the_floor_to_the_combine_job():
    """Every suite invocation must carry `--cov-fail-under=0`: pytest-cov
    applies the pyproject `fail_under` to the data a run just wrote even
    when the report itself is suppressed (`--cov-report=`), so a shard
    without the flag exits nonzero on its own partial data -- every shard
    red, the combine job never reached, and the gate red on every PR
    (reproduced in the round-1 review of the sharding PR). Only the
    `reviewer-coverage` combine job may judge coverage."""
    for run in _suite_invocations():
        assert "--cov-fail-under=0" in run, (
            f"the invocation lost `--cov-fail-under=0` -- pytest-cov will "
            f"enforce the pyproject floor against this shard's partial "
            f"data and fail it: {run!r}"
        )
        assert "--cov-report=" in run, (
            f"the invocation lost `--cov-report=` -- the shard would print "
            f"and enforce a partial-suite report alongside the flag above: "
            f"{run!r}"
        )


def test_every_matrix_shard_receives_tests():
    """Each matrix shard must own at least one of the suite's collected
    node ids. Completeness and disjointness of the assignment are
    structural -- `shard_of` is a pure function of the node id, so one id
    maps to one shard everywhere -- but an empty shard is real: it is a
    matrix entry that proves nothing while costing a runner, and it is
    also the visible symptom of a count that has outgrown the suite."""
    shards = _matrix_shards()
    ids = _collected_ids("atlas_reviewer/tests")
    covered = {shard_of(node_id, len(shards)) for node_id in ids}
    assert covered == set(shards), (
        f"the {len(shards)} matrix shards do not all receive tests "
        f"(covered: {sorted(covered)}) -- resize the matrix or the "
        "invocations together"
    )


def test_the_honest_anchor_eval_run_still_collects_under_its_ci_id():
    """The honest anchor eval-run is one node among the suite's, so the
    partition places it in exactly one shard: on the push arm it runs once
    across the matrix -- not sharded away, not run twice. (The PR arm's
    per-shard deselection of the same id is
    tests/test_ci_reviewer_e2e_selection.py's pin; the bare-id deselect
    only matches a non-parametrized, unmarked node, which a real
    collection here confirms.)"""
    assert E2E_ID in _collected_ids("atlas_reviewer/tests"), (
        "the honest anchor eval-run id no longer collects -- update this "
        "guard and the deselect it shares with "
        "test_ci_reviewer_e2e_selection.py together"
    )


def test_the_hook_enforces_the_partition_it_defines():
    """The conftest hook, not just the pure function, must do the
    splitting: collection with `--shard` on a real module must reproduce
    `shard_of`'s assignment. A hook bug -- filtering by the wrong key, or
    not at all -- would make CI's shards run overlapping or empty sets
    while the pure-function proofs above stay green, and this is also the
    cross-process determinism check: the hook runs in the CI shard's fresh
    interpreter, this test's `shard_of` in this one. A module-sized target
    keeps it cheap; the full-suite proof is the test above."""
    full = list(_collected_ids(SMALL_MODULE))
    halves = []
    for shard in (0, 1):
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                SMALL_MODULE,
                "--collect-only",
                "-q",
                "--shard",
                f"{shard}/2",
                "-p",
                "no:cacheprovider",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        assert completed.returncode == 0, (
            f"shard {shard} collection failed:\n{completed.stdout}\n{completed.stderr}"
        )
        halves.append(
            [
                line.strip()
                for line in completed.stdout.splitlines()
                if "::" in line.strip()
            ]
        )
    first, second = halves
    assert sorted(first + second) == sorted(full), (
        "the plugin hook's shards do not reassemble the module's tests "
        "exactly once -- a dropped or duplicated test here is the CI "
        "failure mode, reproduced locally"
    )
    assert not set(first) & set(second), "the hook's two shards overlap"
    for node_id in full:
        assert shard_of(node_id, 2) == (0 if node_id in first else 1), node_id


@pytest.mark.parametrize(
    "spec",
    [
        "7/6",  # index past the total
        "6/6",  # the first invalid index a count drift would produce
        "0/0",  # a zero-shard total
        "2/0",  # the same, written the way a matrix edit might leave it
        "x/6",  # a non-integer index
        "1/x",  # a non-integer total
        "1",  # a bare index with no total
        "/6",  # a bare total with no index
        "1/",  # a trailing separator with no total
    ],
)
def test_the_hook_rejects_a_malformed_shard_spec(spec):
    """A malformed `--shard` -- out-of-range index, zero total, non-integer
    half, missing half -- must be a usage error, not a silently full or
    silently empty run: an empty run would report a green shard that
    tested nothing, and a full run would quietly drop the split."""
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            SMALL_MODULE,
            "--collect-only",
            "-q",
            "--shard",
            spec,
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == pytest.ExitCode.USAGE_ERROR, (
        f"--shard={spec!r} exited {completed.returncode}, not a usage "
        f"error:\n{completed.stdout}\n{completed.stderr}"
    )


def test_the_zero_based_boundary_spec_is_valid():
    """`0/6` is the valid lower boundary of the 0-based split -- pinned
    here so a future validation tightening cannot turn the first shard
    into a usage error and empty the matrix's first entry."""
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            SMALL_MODULE,
            "--collect-only",
            "-q",
            "--shard",
            "0/6",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_the_gate_requires_the_shards_and_the_combine_job():
    """The `gate` aggregator must name both the sharded matrix and the
    coverage-combine job in `needs` and treat their failure or cancellation
    as its own -- the combine job is where the coverage floor is enforced,
    so a gate that ignored it would let coverage drop while every shard
    stayed green. A skipped job still counts as passing (per #339), which
    is what keeps the docs-only and restack-skip paths green."""
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    gate = ci["jobs"]["gate"]
    assert "reviewer-tests" in gate["needs"], "the gate dropped reviewer-tests"
    assert "reviewer-coverage" in gate["needs"], (
        "the gate no longer requires the reviewer-coverage combine job -- "
        "the coverage floor would stop being enforced in CI"
    )
    combine = ci["jobs"]["reviewer-coverage"]
    assert combine["needs"] == "reviewer-tests", (
        "the combine job must key off the reviewer-tests matrix's result "
        "directly, so it skips exactly when the shards skip and runs "
        "exactly when they all pass"
    )
    fail_step = next(
        step
        for step in gate["steps"]
        if (step.get("name") or "").startswith("Fail if any needed job")
    )
    condition = " ".join((fail_step.get("if") or "").split())
    for result in ("failure", "cancelled"):
        assert f"needs.reviewer-coverage.result == '{result}'" in condition, (
            f"the gate's fail-check ignores a {result} reviewer-coverage "
            "job -- a coverage-floor regression would not fail the gate"
        )


def test_the_combine_job_combines_and_reports_from_the_config_floor():
    """The combine job's enforcement step must stay exactly the pair that
    makes the combined total the floor's judge: a `coverage combine` over
    the uploaded shard files, then a bare `coverage report` that reads
    `fail_under` from pyproject.toml. A dropped combine would report one
    shard's partial data; a `--fail-under` flag on the report would let
    the CI floor drift from the config table the local gate reads -- the
    single source of truth this wiring exists to keep."""
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    steps = {
        step.get("name", ""): step for step in ci["jobs"]["reviewer-coverage"]["steps"]
    }
    enforce = next(
        (name for name in steps if name.startswith("Combine the shards' coverage")),
        None,
    )
    assert enforce is not None, (
        "the reviewer-coverage job no longer carries the combine-and-enforce "
        "step -- the coverage floor has no CI enforcement point"
    )
    run_text = steps[enforce].get("run") or ""
    lines = [line.strip() for line in run_text.splitlines() if line.strip()]
    assert "coverage combine coverage-shards/coverage-shard-*.coverage" in lines, (
        f"the combine step no longer folds the uploaded shard files: {lines!r}"
    )
    assert "coverage report" in lines, (
        f"the combine step no longer runs the report that enforces the floor: {lines!r}"
    )
    assert not any("--fail-under" in line for line in lines), (
        "the combine step carries a --fail-under flag -- the floor must come "
        "from pyproject.toml's [tool.coverage.report], the same table the "
        "local gate reads, not from a ci.yml literal that can drift"
    )
