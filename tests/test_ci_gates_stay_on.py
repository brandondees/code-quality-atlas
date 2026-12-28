# SPDX-License-Identifier: MIT
# tests/test_ci_gates_stay_on.py
"""ci.yml's checks must keep running where a green run is trusted.

A push to main runs every path-gated job and step (#1494). On a push the
path filter compares only that push's own commits, and a newer push replaces
a pending one. So a docs-only push could replace a code push, skip `lint` and
`tests`, go green and be deployed, with nothing on main having checked the
code.

And each check still counts (#1493): `gate`, the one result that stands for
the run, fails with any other job, and the steps behind it keep their command
and their exit code. This is a short list of facts, not a copy of the
workflow: a deliberate change to a gate changes its line here too."""

import re
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"
PYPROJECT = ROOT / "pyproject.toml"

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


def _workflow() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))


def _jobs() -> dict:
    return _workflow()["jobs"]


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


def test_every_push_to_main_and_every_pull_request_starts_a_run() -> None:
    # PyYAML reads the bare `on:` key as True. No `paths:` here (#339), and
    # the two schedules are the audit and the liveness run no diff starts.
    assert _workflow()[True] == {
        "pull_request": None,
        "push": {"branches": ["main"]},
        "schedule": [{"cron": "0 6 * * 1"}, {"cron": "30 6 * * *"}],
        "workflow_dispatch": None,
    }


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


# The filter outputs that open each job on a pull request.
_OPENED_BY = {
    "lint": {"python", "requirements", "markdown", "shell", "workflows"},
    "tests": {"python", "requirements"},
    "reviewer-tests": {"reviewer", "requirements"},
    "reviewer-queue-postgres": {"reviewer", "requirements"},
    "liveness": {"liveness"},
    "sweep-plan-pins": {"sweep_plan_pins"},
}

_PYTHON = (
    "needs.changes.outputs.python == 'true' || "
    "needs.changes.outputs.requirements == 'true'"
)
_SHARD = (
    "python -m pytest atlas_reviewer/tests -q --cov=atlas_reviewer "
    "--cov-fail-under=0 --cov-report= -n auto --dist loadgroup "
    "--shard=${{ matrix.shard }}/6"
)

# By job and the step's whole `if`: each step, and the lines its script must hold.
_GATE_STEPS = {
    ("lint", _PYTHON): {
        "dependency vulnerability audit": "pip-audit --requirement requirements.txt",
        "lint (ruff)": "ruff check .",
        "format (ruff)": "ruff format --check .",
        "lint (ruff preview rules)": "ruff check --preview --select RUF027 .",
        "type-check (mypy)": "mypy",
        "reviewer service dry run (offline fixture PR event)": (
            'test "$code" -eq 4\n'
            'grep -q \'"coverage_complete": false\' <<<"$status"\n'
            '! grep -q \'"review_event": "APPROVE"\' <<<"$status"'
        ),
        "eval structure (all skills)": "python -m tooling.cli eval",
        "eval structure (collapsed entrypoints)": (
            "python -m tooling.cli eval --skills-root collapsed/skills"
        ),
        "provenance drift": "python -m tooling.cli drift",
        "Generated trees are in sync": '[ "$ok" -eq 1 ]',
        "requirements.txt is in sync with requirements.in": (
            '( cd "$work" && pip-compile --generate-hashes '
            "--output-file=requirements.txt requirements.in )\n"
            "diff -u <(grep -v '^#' requirements.txt) "
            "<(grep -v '^#' \"$work/requirements.txt\") || {\n"
            "exit 1"
        ),
    },
    (
        "lint",
        (
            "needs.changes.outputs.shell == 'true' || "
            "needs.changes.outputs.workflows == 'true'"
        ),
    ): {
        "shellcheck": (
            '"$RUNNER_TEMP/bin/shellcheck" --source-path=SCRIPTDIR -x '
            "tooling/**/*.sh hooks/**/*.sh collapsed/hooks/**/*.sh "
            "atlas_reviewer/**/*.sh"
        ),
    },
    ("lint", "needs.changes.outputs.workflows == 'true'"): {
        "actionlint": '"$RUNNER_TEMP/bin/actionlint" -color',
    },
    ("tests", _PYTHON): {
        "tests": "python -m pytest tests/ -q --cov=tooling",
        "settings page tests (atlas_settings)": (
            "python -m pytest atlas_settings/tests -q --cov=atlas_settings"
        ),
        "review environment validation (REVIEW.md)": (
            "python -m atlas_reviewer.env_validate --repo-root . "
            '--python "$RUNNER_TEMP/review-env/bin/python" --require'
        ),
    },
    ("reviewer-tests", "github.event_name == 'pull_request'"): {
        "reviewer service tests (atlas_reviewer)": (
            f'{_SHARD} --deselect "atlas_reviewer/tests/test_snapshot.py'
            '::test_the_anchor_fixture_runs_offline_through_eval_run"'
        ),
    },
    ("reviewer-tests", "github.event_name != 'pull_request'"): {
        "reviewer service tests (atlas_reviewer, with the honest anchor eval-run)": (
            _SHARD
        ),
    },
    ("reviewer-queue-postgres", ""): {
        "reviewer queue tests on Postgres": (
            "python -m pytest -q -n auto -p no:cacheprovider "
            "atlas_reviewer/tests/test_service_pg.py "
            'atlas_reviewer/tests/test_service_dispatch.py "${files[@]}"'
        ),
    },
    ("reviewer-coverage", ""): {
        "Combine the shards' coverage and enforce the floor": "coverage report",
    },
    ("liveness", ""): {
        "parity-key liveness (anchor suites, sharded)": (
            "python -m pytest atlas_reviewer/liveness -q"
        ),
    },
    ("sweep-plan-pins", ""): {
        "sweep-plan anchor pins": (
            "python -m pytest atlas_reviewer/liveness/test_sweep_plan_anchors.py -q"
        ),
    },
}


def _step(job: str, name: str) -> dict:
    return next(step for step in _jobs()[job]["steps"] if step.get("name") == name)


def _commands(step: dict) -> list[str]:
    """The step's script, one command a line: wrapped lines joined, comments
    and blank lines dropped."""
    script = re.sub(r"\\\n", " ", step.get("run", ""))
    lines = (_flat(line) for line in script.splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def test_the_gate_fails_with_any_other_job() -> None:
    jobs = _jobs()
    gate = jobs.pop("gate")
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == set(jobs)
    fail_step = gate["steps"][0]
    assert _flat(fail_step["if"]) == (
        "contains(needs.*.result, 'failure') || "
        "contains(needs.*.result, 'cancelled') || "
        "needs.changes.result != 'success' || "
        "needs.liveness-shards.result != 'success'"
    )
    assert _commands(fail_step)[-1] == "exit 1"


def test_nothing_shrugs_off_a_failure() -> None:
    # A `shell:` of its own can drop the `-e` that stops a script at its first
    # failure; `defaults` sets one for a whole job or the whole workflow.
    assert "defaults" not in _workflow()
    for job_name, job in _jobs().items():
        assert job.keys().isdisjoint({"continue-on-error", "defaults"}), job_name
        for step in job["steps"]:
            assert "shell" not in step, f"{job_name}: {step}"
            # The marker lookup may fail: a miss only means a full run.
            assert ("continue-on-error" in step) == (step.get("id") == "pass-marker"), (
                f"{job_name}: {step}"
            )
            for command in _commands(step):
                assert not re.search(r"\|\| *(true|:)(\s|$)|\bset \+e", command), (
                    f"{job_name}: {command}"
                )


@pytest.mark.parametrize(("job", "outputs"), _OPENED_BY.items())
def test_a_job_opens_for_every_path_it_checks(job: str, outputs: set[str]) -> None:
    arms = {f"needs.changes.outputs.{name} == 'true'" for name in outputs}
    assert arms <= set(_arms(_jobs()[job]["if"]))


@pytest.mark.parametrize(
    ("job", "condition", "name", "commands"),
    [
        (job, condition, name, commands)
        for (job, condition), steps in _GATE_STEPS.items()
        for name, commands in steps.items()
    ],
)
def test_a_gate_step_keeps_its_condition_and_its_commands(
    job: str, condition: str, name: str, commands: str
) -> None:
    step = _step(job, name)
    assert _flat(str(step.get("if", ""))) == condition
    assert set(commands.splitlines()) <= set(_commands(step))


def test_the_dry_run_ends_on_the_check_that_nothing_was_approved() -> None:
    """`set -e` ignores a command after `!`, so it fails the step only as the
    script's last one."""
    step = _step("lint", "reviewer service dry run (offline fixture PR event)")
    assert _commands(step)[-1].startswith("! grep -q '\"review_event\"")


def test_the_generated_tree_step_keeps_its_whole_script() -> None:
    """Its last line alone is not enough: with the `generate` line, a diff or an
    `ok=0` gone, the step passes on a stale tree. Only the messages may change."""
    script = [
        re.sub(r'"::error::[^"]*"', '"..."', command)
        for command in _commands(_step("lint", "Generated trees are in sync"))
    ]
    assert script == [
        (
            "python -m tooling.cli generate --manifest skills/manifest.yaml "
            "--docs-root . --skills-root skills --collapsed-root collapsed"
        ),
        "ok=1",
        "git add -A -- skills/ collapsed/",
        (
            "git diff --cached --exit-code -- skills/ || "
            '{ git diff --cached --stat -- skills/; echo "..."; ok=0; }'
        ),
        (
            "git diff --cached --exit-code -- collapsed/ || "
            '{ git diff --cached --stat -- collapsed/; echo "..."; ok=0; }'
        ),
        'counted="$(python -m tooling.generate_doc_counts)"',
        'mapfile -t rendered <<<"$counted"',
        "rendered+=(hooks/lens-coverage/lenses.txt)",
        (
            'git diff --exit-code -- "${rendered[@]}" || '
            '{ git diff --stat -- "${rendered[@]}"; echo "..."; ok=0; }'
        ),
        '[ "$ok" -eq 1 ]',
    ]


def test_markdownlint_reads_every_markdown_file() -> None:
    step = _step("lint", "markdownlint")
    assert step["uses"].startswith("DavidAnson/markdownlint-cli2-action@")
    assert _flat(step["if"]) == "needs.changes.outputs.markdown == 'true'"
    assert step["with"] == {"globs": "**/*.md"}


def test_the_license_gate_matches_whole_license_names() -> None:
    step = _step("lint", "license compatibility")
    assert _flat(step["if"]) == _PYTHON
    # One quoted list and nothing after it: `--partial-match` lets an
    # incompatible license pass on a substring (see the step's comment).
    assert re.fullmatch(r'pip-licenses --allow-only="[^"]+"', _commands(step)[-1])


def test_every_install_of_the_lockfile_checks_every_hash() -> None:
    installs = [
        command
        for job in _jobs().values()
        for step in job["steps"]
        for command in _commands(step)
        if "pip install" in command and "requirements.txt" in command
    ]
    assert installs
    assert set(installs) == {
        "pip install --require-hashes --ignore-installed -r requirements.txt"
    }


def test_the_type_check_and_the_coverage_floor_keep_their_reach() -> None:
    tool = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["tool"]
    assert {"tooling", "atlas_reviewer", "atlas_settings"} <= set(tool["mypy"]["files"])
    assert tool["coverage"]["report"]["fail_under"] >= 94
