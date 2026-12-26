# SPDX-License-Identifier: MIT
"""The grounding pre-pass's pure half: the CI-workflow parse and
classification (Brandon's Nov 26 decision -- the command list is parsed
from the target repo's `.github/workflows` run steps), the evidence
block's family routing and named gaps, and the draft's coverage lines.
The pass's execution half is pinned in test_bridge_runs and
test_lens_loop."""

import json

import pytest

from atlas_reviewer.grounding import (
    FAMILIES,
    GROUNDING_MAX_COMMANDS,
    GroundingCommand,
    GroundingOutcome,
    GroundingPlan,
    GroundingResult,
    Scope,
    ci_backed_results,
    grounding_coverage_lines,
    grounding_evidence,
    grounding_plan,
    scope_commands,
    scoped_results,
    skip_own_environment,
)

WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  gate:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: |\n"
        b"          ruff check .\n"
        b"      - run: mypy\n"
        b"      - run: python3 -m pytest tests/ -q\n"
        b"      - run: pip install pip-audit==2.10.1\n"
        b"      - run: curl https://example.invalid/setup.sh | sh\n"
        b"      - run: '# a commented-out ruff check'\n"
        b"  second:\n"
        b"    steps:\n"
        b"      - run: ruff check .\n"
    ),
    "README.md": b"not a workflow\n",
}


def test_the_plan_parses_the_declared_lint_type_and_test_commands():
    plan = grounding_plan(WORKFLOW)
    assert [(c.family, c.command, c.tool) for c in plan.commands] == [
        ("lint", "ruff check .", "ruff"),
        ("type", "mypy", "mypy"),
        ("test", "python3 -m pytest tests/ -q", "pytest"),
    ]
    assert plan.configured and not plan.unparseable


def test_the_plan_names_a_workflow_it_cannot_parse():
    plan = grounding_plan(
        {**WORKFLOW, ".github/workflows/broken.yml": b"jobs: [not, a, mapping"}
    )
    assert plan.unparseable == (".github/workflows/broken.yml",)


def test_a_value_that_only_looks_like_a_date_does_not_lose_the_file():
    """Issue #1535: PyYAML raises a plain `ValueError` on `2024-02-30`, and
    no pull request of that repo could be reviewed."""
    data = (
        b"on: push\n"
        b"jobs:\n  test:\n    steps:\n"
        b"      - run: pytest\n"
        b"        env:\n          DAY: 2024-02-30\n          REAL: 2024-02-28\n"
    )
    plan = grounding_plan({".github/workflows/ci.yml": data})
    assert plan.unparseable == ()
    (command,) = plan.commands
    assert command.command == "export DAY=2024-02-30 REAL=2024-02-28; pytest"


@pytest.mark.parametrize(
    "data",
    [
        b"a: " + b"[" * 5000 + b"]" * 5000,
        b"a: !!timestamp 2024-02-30",
        b"a: !!bool perhaps",
        b"a: 0x_",
    ],
)
def test_a_workflow_the_parser_raises_on_is_named_not_raised(data):
    path = ".github/workflows/odd.yml"
    good = b"jobs:\n  test:\n    steps:\n      - run: pytest\n"
    plan = grounding_plan({path: data, ".github/workflows/ci.yml": good})
    assert plan.unparseable == (path,)
    assert [command.command for command in plan.commands] == ["pytest"]
    assert plan.configured


def test_a_repo_with_no_workflows_has_an_empty_inventory():
    plan = grounding_plan({"calc.py": b"def total(xs):\n    return sum(xs)\n"})
    assert not plan.configured and not plan.unparseable


def test_the_plan_runs_at_most_its_command_cap_and_names_the_rest():
    """The cap bounds the pass's staging cost, not the record: every
    distinct command past it is carried in the plan's `dropped`, so the
    evidence block and the coverage lines can name what the cap never
    ran -- a family whose only commands fell past the cap must not read
    as one the repo never configured."""
    steps = "".join(f"      - run: ruff check f{i}.py\n" for i in range(20))
    contents = {
        ".github/workflows/many.yml": ("jobs:\n  gate:\n    steps:\n" + steps).encode()
    }
    plan = grounding_plan(contents)
    assert len(plan.commands) == GROUNDING_MAX_COMMANDS
    assert [c.command for c in plan.dropped] == [
        f"ruff check f{i}.py" for i in range(GROUNDING_MAX_COMMANDS, 20)
    ]
    outcome = GroundingOutcome(plan, tuple(GroundingResult(c) for c in plan.commands))
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert (
        f"Commands past the pass's {GROUNDING_MAX_COMMANDS}-command cap, not run: "
        "ruff check f12.py; ruff check f13.py" in text
    )
    lines = grounding_coverage_lines(outcome, set())
    assert any(
        "ruff check f19.py (past the pass's command cap)" in line for line in lines
    )
    # The lint family's commands were all dropped, not never configured.
    assert not any("lint (no configured command)" in line for line in lines)


def test_a_failed_pass_is_not_reported_as_an_unconfigured_family():
    """A pass that ended on an error stores an empty plan; the coverage
    line must say the pass failed, not "no configured command" (a mutant
    that drops the failure branch turns every family back into the
    unconfigured wording), and must not list every changed type as
    having no configured tool."""
    outcome = GroundingOutcome(GroundingPlan((), ()), (), failure="503 from sprites")
    lines = grounding_coverage_lines(outcome, {"a.py"})
    assert lines == (
        "The pre-pass itself failed: 503 from sprites",
        "No deterministic coverage: "
        + "; ".join(f"{family} (not run: the pass failed)" for family in FAMILIES)
        + ".",
    )


def test_the_plan_joins_continuations_and_classifies_by_segment():
    """A run step is a shell script, not a list of lines: a backslash or
    operator continuation joins, and each `&&`/`||`/`;` segment of the
    joined line classifies on its own tool, so `cd package && pytest`
    classifies by the check it chains to -- and the command that runs is
    the whole chain, with the step's `working-directory` and `env`
    carried in front of it. A `cargo test`/`go test` subcommand is the
    check its workflow runs; the same tool's build verb is not."""
    contents = {
        ".github/workflows/shaped.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: |\n"
            b"          ruff check \\\n"
            b"            --select E501 .\n"
            b"      - run: cd package && python3 -m pytest -q\n"
            b"      - working-directory: app\n"
            b"        env:\n"
            b"          PYTHONDONTWRITEBYTECODE: '1'\n"
            b"        run: mypy src\n"
            b"      - run: cargo test --release\n"
            b"      - run: cargo build --release\n"
        )
    }
    plan = grounding_plan(contents)
    assert [(c.family, c.command, c.tool) for c in plan.commands] == [
        ("lint", "ruff check --select E501 .", "ruff"),
        ("test", "cd package && python3 -m pytest -q", "pytest"),
        (
            "type",
            "cd app && export PYTHONDONTWRITEBYTECODE=1; mypy src",
            "mypy",
        ),
        ("test", "cargo test --release", "cargo"),
    ]


def test_the_classifier_knows_the_documented_entry_points():
    from atlas_reviewer.grounding import _classify

    assert _classify("npm test") == ("test", "npm")
    assert _classify("npm run lint") == ("lint", "npm")
    assert _classify("npx markdownlint-cli2 '**/*.md'") == (
        "lint",
        "markdownlint-cli2",
    )
    assert _classify("make lint") == ("lint", "make")
    assert _classify("make test") == ("test", "make")
    assert _classify("pip install ruff") is None
    assert _classify("cargo build --release") is None
    assert _classify("echo hello") is None
    assert _classify("ruff check .") == ("lint", "ruff")
    assert _classify("python3 -m pytest -q") == ("test", "pytest")
    assert _classify("cargo test --release") == ("test", "cargo")
    assert _classify("go test ./...") == ("test", "go")
    assert _classify("cargo build --release") is None
    assert _classify("") is None


def _plan_of(*lines, checkout="      - uses: actions/checkout@v4\n"):
    steps = "".join(f"      - run: {json.dumps(line)}\n" for line in lines)
    text = f"name: ci\njobs:\n  gate:\n    steps:\n{checkout}{steps}"
    return grounding_plan({".github/workflows/ci.yml": text.encode()})


@pytest.mark.parametrize(
    ("line", "family", "tool", "own_environment"),
    [
        ("uv run pytest", "test", "pytest", True),
        ("uv run --frozen pytest -q", "test", "pytest", True),
        ("uv run --with pytest-cov --extra=dev pytest", "test", "pytest", True),
        ("uv run -- ruff check .", "lint", "ruff", True),
        ("uv run -m pytest", "test", "pytest", True),
        ("uv run python -m pytest", "test", "pytest", True),
        ("uv run coverage run -m pytest", "test", "pytest", True),
        ("poetry run mypy src", "type", "mypy", True),
        ("pipenv run flake8", "lint", "flake8", True),
        ("hatch run pytest", "test", "pytest", True),
        ("hatch run test:pytest -q", "test", "pytest", True),
        ("bundle exec rubocop", "lint", "rubocop", True),
        ("coverage run -m pytest", "test", "pytest", False),
        ("coverage run --branch --source=src -m pytest", "test", "pytest", False),
        ("PYTHONPATH=. pytest", "test", "pytest", False),
        ("A=1 OPTS='-q -x' poetry run pytest", "test", "pytest", True),
        ("python3.12 -m pytest", "test", "pytest", False),
        ("npx eslint .", "lint", "eslint", False),
        ("npx jest-cli", "test", "jest-cli", False),
        ("npx markdownlint-cli2@0.13 README.md", "lint", "markdownlint-cli2@0.13", False),
    ],
)  # fmt: skip
def test_a_check_behind_a_runner_or_an_assignment_is_recognised(
    line, family, tool, own_environment
):
    """Issue #1533: only the first word was read. The command stays the
    workflow's own text, which CI results and the round log are keyed by."""
    plan = _plan_of(line)
    [command] = plan.commands
    assert (command.family, command.tool, command.command) == (family, tool, line)
    assert command.own_environment is own_environment
    assert plan.unrecognised == ()


@pytest.mark.parametrize(
    ("line", "names"),
    [
        # Not `ty`: a package is matched whole.
        ("npx typedoc --out docs", ()),
        ('echo "run pytest locally"', ()),
        ("pip install pytest mypy", ()),
        ("uv tool install ruff", ()),
        ("uv run alembic upgrade head", ()),
        ("coverage run manage.py test", ()),
        # An unknown flag may take the next word as its value.
        ("uv run --unknown pytest", (("test", "pytest"),)),
        ("tools/with-env.sh pytest -q", (("test", "pytest"),)),
        ("./node_modules/.bin/eslint .", (("lint", "eslint"),)),
    ],
)
def test_an_unrecognised_line_is_not_run_and_is_named_when_it_names_a_tool(line, names):
    plan = _plan_of(line)
    assert plan.commands == () and plan.unrecognised == names
    lines = " ".join(grounding_coverage_lines(GroundingOutcome(plan), {"a.py"}))
    for family, tool in names:
        said = f"{family} (a line that names {tool} was not recognised)"
        assert said in lines and f"{family} (no configured command)" not in lines
    assert ("types with no configured tool: .py" in lines) is (
        ("test", "pytest") not in names
    )


@pytest.mark.parametrize(
    "install",
    [
        "PIP_NO_CACHE_DIR=1 pip install requests",
        "A=1 npm ci",
        "uv run pip install requests",
        "python3.12 -m pip install requests",
    ],
)
def test_an_install_behind_a_prefix_still_makes_the_chain_unreproducible(install):
    """The check behind it is recognised past its own prefix, so the install
    has to be too: run here, its failure would be the check's exit."""
    plan = _plan_of(f"{install} && PYTHONPATH=. pytest")
    assert plan.commands == ()
    assert [command.tool for command in plan.unreproducible] == ["pytest"]


def test_a_line_that_only_looks_for_a_tool_names_no_check():
    """A probe or a path runs nothing: the types stay named as uncovered."""
    plan = _plan_of(
        "command -v shellcheck",
        "if ! command -v eslint; then echo none; fi",
        "test -x tools/mypy || exit 1",
        "[ -f node_modules/.bin/jest ]",
        "mkdir -p reports/pytest",
        "rm -rf build/ruff",
        "which black",
    )
    assert plan.commands == () and plan.unrecognised == ()
    lines = " ".join(grounding_coverage_lines(GroundingOutcome(plan), {"a.sh", "b.py"}))
    assert "not recognised" not in lines
    assert "types with no configured tool: .py, .sh" in lines
    # `command` without a query flag runs the tool.
    assert _plan_of("command shellcheck a.sh").unrecognised == (("lint", "shellcheck"),)


@pytest.mark.parametrize(
    ("line", "scoped_line"),
    [
        ("uv run ruff check .", "uv run ruff check --force-exclude -- a.py"),
        ("uv run -- ruff check .", "uv run -- ruff check --force-exclude -- a.py"),
        ("uv run -m ruff check .", "uv run -m ruff check --force-exclude -- a.py"),
        ("hatch run lint:ruff check .", "hatch run lint:ruff check --force-exclude -- a.py"),
        ("poetry run ruff format --check .", "poetry run ruff format --check --force-exclude -- a.py"),
        ('X="$HOME/a b" ruff check .', 'X="$HOME/a b" ruff check --force-exclude -- a.py'),
        ("python3.12 -m ruff check .", "python3.12 -m ruff check --force-exclude -- a.py"),
        ("cd pkg && uv run ruff check .", "cd pkg && uv run ruff check --force-exclude -- b.py"),
        # The tool runs in another directory than the changed paths are named from.
        ("uv run --directory pkg ruff check .", None),
        ("uv run --unknown ruff check . && mypy", None),
    ],
)  # fmt: skip
def test_a_check_behind_a_prefix_is_scoped_to_the_changed_files(line, scoped_line):
    [scoped] = scope_commands(_plan_of(line).commands, {"a.py", "pkg/b.py"})
    if scoped_line is None:
        assert (scoped.scope, scoped.command.command) == (Scope.TREE, line)
        return
    assert scoped.scope is Scope.CHANGED
    expected = scoped_line.replace("-- a.py", "-- a.py pkg/b.py")
    assert scoped.command.command == expected


def test_a_command_with_its_own_environment_counts_only_through_ci():
    """`uv run` would build an environment in a sandbox with no network, and
    fail for a reason that has nothing to do with the change."""
    plan = _plan_of("uv run pytest", "mypy")
    head = {(".github/workflows/ci.yml", "ci / gate"): Conclusion.SUCCESS}
    backed, remaining = ci_backed_results(plan.commands, head)
    assert remaining == () and backed[plan.commands[0]].via == "ci / gate"
    lines = grounding_coverage_lines(
        GroundingOutcome(plan, tuple(backed.values())), set()
    )
    assert (
        "test uv run pytest the CI job passed (ran over the tree; in CI: ci / gate)"
        in lines[0]
    )

    named, remaining = skip_own_environment(plan.commands, repo_setup=False)
    assert remaining == (plan.commands[1],)
    note = "needs its own environment, not reproducible here"
    assert [result.note for result in named.values()] == [note]
    # A declared setup may have prepared it.
    assert skip_own_environment(plan.commands, repo_setup=True) == ({}, plan.commands)


def test_a_red_run_in_its_own_environment_says_that_it_may_not_be_the_check():
    """A declared setup need not have prepared the environment `uv run`
    builds. The exit and the output stay, so a real failure is not hidden."""
    plan = _plan_of("uv run pytest", "mypy")
    own, plain = plan.commands
    doubt = "may be the environment"

    def shown(*results):
        outcome = GroundingOutcome(plan, results)
        block = grounding_evidence(
            outcome, lens="reviewing-test-quality", changed=set(), nonce="f00dfeed"
        )
        return block, " ".join(grounding_coverage_lines(outcome, set()))

    red = "error: No solution found when resolving dependencies"
    for text in shown(
        GroundingResult(own, exit=1, stderr_tail=red), GroundingResult(plain, exit=1)
    ):
        assert text.count(doubt) == 1
        assert "uv run pytest" in text.split(doubt)[0] and "exit 1" in text
    block, _lines = shown(GroundingResult(own, exit=1, stderr_tail=red))
    assert red in block
    for result in (
        GroundingResult(own, exit=0),
        GroundingResult(own, exit=0, via="ci / gate"),
        GroundingResult(own, note="timed out"),
        GroundingResult(plain, exit=1),
    ):
        assert not any(doubt in text for text in shown(result))


def test_the_evidence_block_routes_the_results_by_family():
    plan = grounding_plan(WORKFLOW)
    lint, mypy_type, test = plan.commands
    outcome = GroundingOutcome(
        plan,
        (
            GroundingResult(lint, exit=1, tail="F401 unused import\n"),
            GroundingResult(mypy_type, exit=0),
            GroundingResult(test, note="the grounding pass's wall budget was spent"),
        ),
    )
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "<untrusted-data" in text or "tool-evidence" in text
    assert "lint:" in text
    assert "- ruff check . -- exit 1" in text and "F401 unused import" in text
    assert "- mypy -- exit 0 (clean, ran over the tree)" in text
    assert (
        "test: python3 -m pytest tests/ -q -- not run (the grounding pass's "
        "wall budget was spent)" in text
    )


CLEAN_COV_TAIL = (
    "14 passed in 0.02s\n"
    "\n"
    "---------- coverage: platform linux, python 3.12 ----------\n"
    "Name              Stmts   Miss  Cover   Missing\n"
    "------------------------------------------------------\n"
    "calc.py              10      1    90%   7\n"
    "TOTAL                10      1    90%\n"
)


def test_a_clean_test_run_carries_the_coverage_summary_it_printed():
    """The test family's evidence is the repo's own test runner plus its
    coverage config (`grounding-review-in-tool-output`, Tests & coverage):
    a declared test command that runs its coverage config prints the
    summary table at the output's end, and a clean run's line in the
    evidence block used to read `(clean)` with none of it -- so the
    summary reached the lenses only when the run failed, the one case
    where it matters least. The block now carries the table beside the
    clean line, when the command printed one: the summary is the
    command's own output, not a second run or a new tool."""
    plan = grounding_plan(WORKFLOW)
    lint, mypy_type, test = plan.commands
    outcome = GroundingOutcome(
        plan,
        (
            GroundingResult(lint, exit=0),
            GroundingResult(mypy_type, exit=0),
            GroundingResult(test, exit=0, tail=CLEAN_COV_TAIL),
        ),
    )
    text = grounding_evidence(
        outcome, lens="reviewing-test-quality", changed=set(), nonce="f00dfeed"
    )
    assert "- python3 -m pytest tests/ -q -- exit 0 (clean, ran over the tree)" in text
    assert "Name              Stmts   Miss  Cover   Missing" in text
    assert "TOTAL                10      1    90%" in text


def test_a_clean_run_that_printed_no_coverage_summary_reads_clean_alone():
    """A clean run whose output carries no coverage table -- a runner
    without a coverage config, a lint or type command -- reads `(clean)`
    and nothing more: the block carries what the command printed, never
    an invented summary."""
    plan = grounding_plan(WORKFLOW)
    lint, mypy_type, test = plan.commands
    outcome = GroundingOutcome(
        plan,
        (
            GroundingResult(lint, exit=0),
            GroundingResult(mypy_type, exit=0),
            GroundingResult(test, exit=0, tail="14 passed in 0.02s\n"),
        ),
    )
    text = grounding_evidence(
        outcome, lens="reviewing-test-quality", changed=set(), nonce="f00dfeed"
    )
    assert (
        "- python3 -m pytest tests/ -q -- exit 0 (clean, ran over the tree)\n" in text
    )
    assert "TOTAL" not in text


def _coverage_table(rows: int) -> str:
    """A coverage.py-shaped summary table with `rows` file rows: the
    header and separator the tool prints, one row per file, and the
    `TOTAL` row at the end -- the shape the repo's own `--cov` run
    prints."""
    lines = [
        "14 passed in 0.02s",
        "",
        "---------- coverage: platform linux, python 3.12 ----------",
        "Name              Stmts   Miss  Cover   Missing",
        "------------------------------------------------------",
    ]
    lines.extend(f"module_{i:03d}.py        10      1    90%   7" for i in range(rows))
    lines.append(f"TOTAL              {10 * rows:6}    {rows}    90%")
    return "\n".join(lines) + "\n"


def _cov_outcome(test_tail: str, ran=(0, 0)):
    plan = grounding_plan(WORKFLOW)
    lint, mypy_type, test = plan.commands
    return GroundingOutcome(
        plan,
        (
            GroundingResult(lint, exit=ran[0]),
            GroundingResult(mypy_type, exit=ran[1]),
            GroundingResult(test, exit=0, tail=test_tail),
        ),
    )


def test_a_many_row_coverage_table_extracts_its_header_and_total():
    """A realistic table -- the gate's own `--cov` summary, one row per
    module -- sits far more than a screen above its `TOTAL` row: the
    header search must reach it with no arbitrary window, or a table of
    the size the repo's own command prints yields no summary and the
    line falls back to `(clean)` (fix round 1: the first cut searched
    only a few rows back and missed every real table)."""
    text = grounding_evidence(
        _cov_outcome(_coverage_table(90)),
        lens="reviewing-test-quality",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "- python3 -m pytest tests/ -q -- exit 0 (clean, ran over the tree)" in text
    assert "Name              Stmts   Miss  Cover   Missing" in text
    assert "TOTAL" in text


def test_a_huge_coverage_table_is_bounded_and_the_gaps_stay_named():
    """A table longer than the block's own cap must not push the trailing
    gap lines -- the not-run notes, the unparseable-workflow names --
    past the block's cap, where the block's truncation would cut them
    silently: a gap is named, never cut. The table keeps its header and
    its total row with the cut named between them, and whatever the
    block's budget would have cut is still on the page."""
    plan = grounding_plan(WORKFLOW)
    outcome = GroundingOutcome(
        plan,
        (
            GroundingResult(plan.commands[0], note="the wall budget was spent"),
            GroundingResult(plan.commands[2], exit=0, tail=_coverage_table(400)),
        ),
    )
    text = grounding_evidence(
        outcome, lens="reviewing-test-quality", changed=set(), nonce="f00dfeed"
    )
    assert "TOTAL" in text
    assert "[... file rows cut ...]" in text
    named = text.index("not run (the wall budget was spent)")
    assert named > text.index("TOTAL"), text[named - 200 : named + 80]


def test_a_table_whose_header_names_no_cover_column_prints_no_summary():
    """The header must name the columns coverage.py's report carries:
    a table whose header carries `Name` and `Stmts` but no `Cover` is
    some other tool's table, and presenting it as the coverage summary
    would be output the command did not print (the recognition's
    no-Cover mutant dies here)."""
    tail = (
        "14 passed in 0.02s\n"
        "Name              Stmts   Miss\n"
        "--------------------------------------\n"
        "calc.py              10      1\n"
        "TOTAL                10      1\n"
    )
    text = grounding_evidence(
        _cov_outcome(tail),
        lens="reviewing-test-quality",
        changed=set(),
        nonce="f00dfeed",
    )
    assert (
        "- python3 -m pytest tests/ -q -- exit 0 (clean, ran over the tree)\n" in text
    )
    assert "TOTAL" not in text


def test_the_summary_is_the_last_table_s_own_not_a_splice_of_two():
    """Two coverage tables in one captured tail -- a rerun, a retry, a
    spliced capture -- must not read as one table spanning both: the
    header pairs with the last table's own `TOTAL` row, so the summary
    is the run's final table and never a hybrid (the first-`TOTAL`
    mutant and the across-tables pairing die here)."""
    first = (
        "---------- coverage: the first run ----------\n"
        "Name              Stmts   Miss  Cover   Missing\n"
        "------------------------------------------------------\n"
        "alpha.py             10      5    50%   1-5\n"
        "TOTAL                10      5    50%\n"
    )
    second = (
        "---------- coverage: the rerun ----------\n"
        "Name              Stmts   Miss  Cover   Missing\n"
        "------------------------------------------------------\n"
        "beta.py              10      1    90%   7\n"
        "TOTAL                10      1    90%\n"
    )
    text = grounding_evidence(
        _cov_outcome(first + "\n" + second),
        lens="reviewing-test-quality",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "TOTAL                10      1    90%" in text
    assert "alpha.py" not in text


def test_a_total_without_its_own_header_prints_no_summary():
    """A stray `TOTAL` row with no header above it -- the last table's
    header scrolled out of the capture, say -- prints no summary even
    when an earlier table's header sits higher in the tail: the scan
    stops at the previous `TOTAL` row, so the earlier table's header is
    never paired across the boundary with a total it did not close."""
    first = (
        "Name              Stmts   Miss  Cover   Missing\n"
        "------------------------------------------------------\n"
        "alpha.py             10      5    50%   1-5\n"
        "TOTAL                10      5    50%\n"
    )
    filler = "\n".join(f"collected {i} files" for i in range(12)) + "\n"
    text = grounding_evidence(
        _cov_outcome(first + filler + "TOTAL                99      0   100%\n"),
        lens="reviewing-test-quality",
        changed=set(),
        nonce="f00dfeed",
    )
    assert (
        "- python3 -m pytest tests/ -q -- exit 0 (clean, ran over the tree)\n" in text
    )
    assert "alpha.py" not in text


def test_the_evidence_block_names_an_empty_inventory_and_a_failed_pass():
    text = grounding_evidence(
        GroundingOutcome(GroundingPlan((), ()), ()),
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "declare no lint, type or test command" in text
    text = grounding_evidence(
        GroundingOutcome(GroundingPlan((), ()), (), failure="the exec died"),
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "The pass itself failed: the exec died" in text


def test_the_coverage_lines_state_the_four_honest_facts():
    plan = grounding_plan(WORKFLOW)
    lint, _type, test = plan.commands
    outcome = GroundingOutcome(
        plan,
        (
            GroundingResult(lint, exit=0),
            GroundingResult(test, note="the wall budget was spent"),
        ),
    )
    lines = grounding_coverage_lines(outcome, {"calc.py", "README.md"})
    assert len(lines) == 4
    assert lines[0].startswith(
        "Tools run: lint ruff check . exit 0 (ran over the tree) -- in the"
    )
    assert (
        lines[1] == "Not run: python3 -m pytest tests/ -q (the wall budget was spent)."
    )
    assert "No deterministic coverage: type (configured, none ran)" in lines[2]
    # The changed `.md` file has no configured tool; the `.py` files do.
    assert lines[3] == "Changed file types with no configured tool: .md."


def test_the_coverage_lines_name_every_family_when_nothing_ran():
    outcome = GroundingOutcome(GroundingPlan((), ()), ())
    lines = grounding_coverage_lines(outcome, set())
    assert lines == (
        "No deterministic coverage: "
        + "; ".join(f"{family} (no configured command)" for family in FAMILIES)
        + ".",
    )


def test_a_changed_file_type_line_is_silent_without_changed_paths():
    plan = grounding_plan(WORKFLOW)
    outcome = GroundingOutcome(plan, (GroundingResult(plan.commands[0], exit=0),))
    lines = grounding_coverage_lines(outcome, set())
    assert not any(line.startswith("Changed file types") for line in lines)


def test_the_families_are_the_skills_three_check_families():
    assert FAMILIES == ("lint", "type", "test")
    assert not GroundingResult(
        GroundingCommand("lint", "ruff check .", "ruff", "w.yml")
    ).ran


def test_an_over_cap_evidence_block_names_its_cut():
    """The block's cap cuts from the tail -- where the later families and
    the gap notes sit -- and the cut carries the repo's own truncation
    marker, so a reader can tell the block ended from the block said
    nothing (round-1 review of #871, the unmarked tail cut)."""
    plan = GroundingPlan(
        tuple(
            GroundingCommand("lint", f"ruff check f{i}.py", "ruff", "ci.yml")
            for i in range(12)
        )
    )
    tail = "E501 line too long " * 60
    outcome = GroundingOutcome(
        plan,
        tuple(GroundingResult(c, exit=1, tail=tail) for c in plan.commands),
    )
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "[... truncated by atlas_reviewer ...]" in text


def test_the_cap_cuts_evidence_never_the_gap_lines():
    """The named gap lines sit after the family tails, so a cap-hungry set
    of failure tails must spend its room under the marker instead of
    pushing the gaps past the cut: the timeout, budget, dropped,
    unreproducible and unparseable notes survive the cap whole -- "a gap
    is named, never silent" holds under the cap, not only under it."""
    plan = GroundingPlan(
        tuple(
            GroundingCommand("lint", f"ruff check f{i}.py", "ruff", "ci.yml")
            for i in range(12)
        ),
        dropped=(GroundingCommand("lint", "ruff check dropped.py", "ruff", "ci.yml"),),
        unreproducible=(
            GroundingCommand(
                "lint", "pip install ruff && ruff check .", "ruff", "ci.yml"
            ),
        ),
        unparseable=(".github/workflows/broken.yml",),
    )
    outcome = GroundingOutcome(
        plan,
        (
            *(
                GroundingResult(command, exit=1, tail="E501 line too long " * 70)
                for command in list(plan.commands)[:11]
            ),
            GroundingResult(plan.commands[11], note="timed out"),
            GroundingResult(
                GroundingCommand(
                    "test", "python3 -m pytest test_rest.py", "pytest", "ci.yml"
                ),
                note="the wall budget was spent",
            ),
        ),
    )
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "[... truncated by atlas_reviewer ...]" in text
    assert "not run (timed out)" in text
    assert "the wall budget was spent" in text
    assert "ruff check dropped.py" in text
    assert "pip install ruff && ruff check ." in text
    assert ".github/workflows/broken.yml" in text
    assert "E501 line too long" in text


def test_the_script_and_target_names_match_as_delimited_stems():
    """A script or make target's name declares its family when a
    delimited part of the name starts with it -- `typecheck`, `tests`,
    `test_unit` and `test:unit` all classify, the stems the usual script
    names are built from -- while a family name buried inside another
    word (`attest`, `latest`) does not. The stem prefix is what round 2's
    word-boundary match got wrong: it dropped the most common check
    names, silently, and the coverage section then reported the family
    as unconfigured."""
    from atlas_reviewer.grounding import _classify

    assert _classify("npm run typecheck") == ("type", "npm")
    assert _classify("pnpm typecheck") == ("type", "pnpm")
    assert _classify("make typecheck") == ("type", "make")
    assert _classify("make tests") == ("test", "make")
    assert _classify("npm run tests") == ("test", "npm")
    assert _classify("make test_unit") == ("test", "make")
    assert _classify("npm run test:unit") == ("test", "npm")
    assert _classify("npm run testing") == ("test", "npm")
    assert _classify("npm run typechecker") == ("type", "npm")
    # A stem after a first part that names something else, or a stem whose
    # remainder is not a connector, runs a generator or an installer, not
    # a check (round-4 review: testdata, build:types, install-test-deps).
    assert _classify("make testdata") is None
    assert _classify("npm run build:types") is None
    assert _classify("make install-test-deps") is None
    assert _classify("npm run attest") is None
    assert _classify("make latest") is None
    assert _classify("make lint") == ("lint", "make")


def test_a_chain_that_provisions_before_its_check_is_named_not_run():
    """`pip install x && pytest` is what CI runs, but the sandbox's
    deny-all egress fails the install the chain runs first -- and that
    failure must not reach a lens as the test run's own. The check is
    carried as `unreproducible`, named in the evidence block and the
    coverage lines, and counted as the configured tool it is; a chain of
    harmless context (`cd`, `export`) and its check still runs whole."""
    contents = {
        ".github/workflows/mixed.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: pip install -r requirements.txt && python3 -m pytest -q\n"
            b"      - run: cd package && python3 -m pytest -q\n"
        )
    }
    plan = grounding_plan(contents)
    assert [c.command for c in plan.commands] == ["cd package && python3 -m pytest -q"]
    assert [(c.family, c.command) for c in plan.unreproducible] == [
        (
            "test",
            "pip install -r requirements.txt && python3 -m pytest -q",
        )
    ]


def test_the_provisioning_verbs_are_the_ones_egress_fails():
    """The round-4 narrowing kept the check-shaped package-manager verbs
    but dropped the install shapes that deny-all egress actually fails:
    `npm i`, `pnpm i`, a bare `yarn` (its no-argument default IS the
    install), and git's network verbs (`fetch`, `clone`, `pull`,
    `submodule`, `lfs`). A chain with one of those and a check is
    unreproducible; the same chain with an offline verb (`git diff`,
    `npm test`) runs whole."""
    from atlas_reviewer.grounding import _provisions

    assert _provisions("npm i")
    assert _provisions("pnpm i")
    assert _provisions("yarn")
    assert _provisions("yarn install")
    assert _provisions("git fetch origin main")
    assert _provisions("git submodule update --init")
    assert _provisions("git lfs fetch")
    assert not _provisions("git diff --exit-code")
    assert not _provisions("npm test")
    assert not _provisions("npm run typecheck")
    contents = {
        ".github/workflows/chains.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: npm i && npm test\n"
            b"      - run: git fetch origin main && ruff check .\n"
        )
    }
    plan = grounding_plan(contents)
    assert [(c.family, c.command) for c in plan.unreproducible] == [
        ("test", "npm i && npm test"),
        ("lint", "git fetch origin main && ruff check ."),
    ]


def test_an_expression_in_the_steps_env_prefix_is_named_not_run():
    """The parity anchors' `tests/` step -- the pinned commits this repo is
    reviewed at, whose ci.yml still carries the env the old session-log
    currency gate needed -- exports its filter variables from
    workflow expressions:
    `env: CI_EVENT_NAME: ${{ github.event_name }}` over
    `run: python -m pytest tests/ ...`. The expression is filled in by
    the Actions runner, and it lives in the step's env prefix, not the
    run line: the first cut of the expression check read only the run
    line, so the pass ran the literal `export CI_EVENT_NAME='...'` as a
    live command and reported the tests/ command as a real exit 1 on
    both green anchors. The check reads the whole prefixed command (env
    plus run) and names it instead."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - env:\n"
            b"          CI_EVENT_NAME: ${{ github.event_name }}\n"
            b"        run: python -m pytest tests/ -q --cov=tooling\n"
        )
    }
    plan = grounding_plan(contents)
    assert [(c.family, c.command) for c in plan.unreproducible] == [
        (
            "test",
            (
                "export CI_EVENT_NAME='${{ github.event_name }}'; "
                "python -m pytest tests/ -q --cov=tooling"
            ),
        )
    ]
    assert plan.commands == ()


def test_an_all_unreproducible_block_does_not_contradict_itself():
    """A repo whose every declared check sits in a provisioning chain
    still declared them: the block must not open with 'the workflows
    declare no lint, type or test command' and then list the checks it
    just named (round-3 review of #871)."""
    contents = {
        ".github/workflows/provisioned.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: pip install -r requirements.txt && python3 -m pytest -q\n"
        )
    }
    plan = grounding_plan(contents)
    assert not plan.configured and plan.unreproducible
    text = grounding_evidence(
        GroundingOutcome(plan, ()),
        lens="checking-idioms-and-consistency",
        changed=set(),
        nonce="f00dfeed",
    )
    assert "declare no lint, type or test command" not in text
    assert (
        "Checks the sandbox cannot reproduce" in text and "python3 -m pytest -q" in text
    )
    lines = grounding_coverage_lines(GroundingOutcome(plan, ()), set())
    assert any("Not run:" in line and "not reproducible here" in line for line in lines)
    assert any("type (no configured command)" in line for line in lines)


# -------------------------------------------- scoping to the changed files


def test_a_tabled_whole_tree_command_is_rewritten_to_the_changed_files():
    """The skill's step 2: scope each run to what is under review through
    the tool's own scope mechanism. A command whose own CLI takes the
    file list in the whole-tree form (`ruff check .`) is rewritten to the
    changed files of the types the tool covers; every other command runs
    exactly as its workflow writes it -- mypy's scope is the repo's own
    config, pytest's is the directories the workflow names."""
    plan = grounding_plan(WORKFLOW)
    scoped = scope_commands(plan.commands, {"calc.py", "README.md"})
    assert [(s.command.command, s.command.scope) for s in scoped] == [
        ("ruff check --force-exclude -- calc.py", Scope.CHANGED),
        ("mypy", Scope.TREE),
        ("python3 -m pytest tests/ -q", Scope.TREE),
    ]


def test_both_ruff_whole_tree_forms_scope():
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: ruff check .\n"
            b"      - run: ruff format --check .\n"
            b"      - run: ruff format .\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py", "b.pyi"})
    assert [(s.command.command, s.command.scope) for s in scoped] == [
        ("ruff check --force-exclude -- a.py b.pyi", Scope.CHANGED),
        ("ruff format --check --force-exclude -- a.py b.pyi", Scope.CHANGED),
        # A bare `ruff format .` reformats rather than checks; only the
        # forms the table names scope, and this one runs as written.
        ("ruff format .", Scope.TREE),
    ]


def test_a_whole_tree_command_with_flags_scopes_and_one_without_the_tree_path_does_not():
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: ruff check --select E501 .\n"
            b"      - run: ruff check . --fix\n"
            b"      - run: ruff check src/\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert [(s.command.command, s.command.scope) for s in scoped] == [
        ("ruff check --select E501 --force-exclude -- a.py", Scope.CHANGED),
        # A flag after the tree path, or a scope the workflow named
        # itself, is the scope the repo chose: it runs as written.
        ("ruff check . --fix", Scope.TREE),
        ("ruff check src/", Scope.TREE),
    ]


def test_a_scoped_tool_with_no_changed_file_of_its_types_is_named_not_run():
    """The skill's step 2 again: a tool with nothing under review to run
    over is named as not run for lack of a changed file -- never run over
    nothing and never silently skipped."""
    plan = grounding_plan(WORKFLOW)
    scoped = scope_commands(plan.commands, {"README.md"})
    assert scoped[0].scope is None
    assert scoped[0].note == "no changed .py, .pyi file to check"
    # mypy's and pytest's scopes are the workflow's own; they still run.
    assert [s.command.command for s in scoped[1:]] == [
        "mypy",
        "python3 -m pytest tests/ -q",
    ]


def test_the_scoped_commands_run_in_one_batch_and_the_named_one_does_not():
    """The pass's wall budget and shared memo are unchanged by scoping:
    the runnable commands go to the runner in one batch in workflow
    order, and a command with nothing to check comes back as the named
    not-run result the block and the coverage lines already render."""
    plan = grounding_plan(WORKFLOW)
    batches: list[list[str]] = []

    def run(commands):
        batches.append([command.command for command in commands])
        return tuple(GroundingResult(command, exit=0) for command in commands)

    results = scoped_results(plan.commands, {"README.md"}, run)
    assert batches == [["mypy", "python3 -m pytest tests/ -q"]]
    assert not results[0].ran
    assert "no changed .py, .pyi file to check" in results[0].note
    assert results[1].ran and results[2].ran


def test_a_scoped_segment_of_a_chain_scopes_and_the_rest_runs_whole():
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n"
            b"  gate:\n"
            b"    steps:\n"
            b"      - run: cd package && ruff check . && python3 -m pytest -q\n"
        )
    }
    scoped = scope_commands(
        grounding_plan(contents).commands, {"package/a.py", "other/b.py"}
    )
    assert scoped[0].command.command == (
        "cd package && ruff check --force-exclude -- a.py && python3 -m pytest -q"
    )
    assert scoped[0].command.scope is Scope.CHANGED


def test_the_scoping_tool_is_the_segments_own_not_the_commands_classified_one():
    """A chain's classified token is its first check tool's; the scoping
    rewrite keys on the segment it rewrites, so a tsc-led chain still
    scopes its ruff segment by ruff's file types -- not the classified
    tool's."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n      - run: tsc --noEmit && ruff check .\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py", "b.ts"})
    assert (
        scoped[0].command.command
        == "tsc --noEmit && ruff check --force-exclude -- a.py"
    )


def test_the_module_form_of_a_tabled_tool_scopes():
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n      - run: python3 -m ruff check .\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert scoped[0].command.command == "python3 -m ruff check --force-exclude -- a.py"


def test_a_segment_that_does_not_tokenize_leaves_its_command_unscoped():
    """The boundary's fail-open: a command segment the shell's own
    tokenizer rejects (an unclosed quote the shell would also reject) is
    never rewritten on a guess -- it runs exactly as the workflow wrote
    it, a tree run, and the block says so."""
    contents = {
        ".github/workflows/ci.yml": (
            b'jobs:\n  gate:\n    steps:\n      - run: ruff check "oops .\n'
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert [(s.command.command, s.command.scope) for s in scoped] == [
        ('ruff check "oops .', Scope.TREE)
    ]


def test_the_block_says_what_each_command_ran_over():
    """The skill's step 2: 'ran over the tree' is a different fact from
    'ran over the changed files', and only one of them says anything
    about the rest of the repo -- each command's line in the block states
    which it was."""
    plan = grounding_plan(WORKFLOW)

    def run(commands):
        return tuple(
            GroundingResult(
                command,
                exit=1 if command.family == "lint" else 0,
                tail="F401 unused import\n",
            )
            for command in commands
        )

    results = scoped_results(plan.commands, {"calc.py"}, run)
    text = grounding_evidence(
        GroundingOutcome(plan, results),
        lens="checking-idioms-and-consistency",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert (
        "- ruff check --force-exclude -- calc.py -- exit 1 (ran over the changed files)"
        in text
    )
    assert "- mypy -- exit 0 (clean, ran over the tree)" in text


def test_a_tree_runs_output_lines_on_changed_paths_are_marked():
    """A tree run's hits can sit anywhere in the repo, so each output line
    shaped `path:line:` whose path the diff touches is marked -- the
    skill's step 2: filter the output to what the change touches rather
    than pretending the run was scoped. A run actually scoped to the
    changed files needs no marking; its every line is already about the
    diff."""
    tree = GroundingCommand("lint", "ruff check .", "ruff", "ci.yml")
    changed_run = GroundingCommand(
        "lint",
        "ruff check --force-exclude -- calc.py",
        "ruff",
        "ci.yml",
        scope=Scope.CHANGED,
    )
    tail = "calc.py:10:1: F401 unused\nother.py:20:1: E501 too long\n"
    text = grounding_evidence(
        GroundingOutcome(
            GroundingPlan((tree, changed_run)),
            (
                GroundingResult(tree, exit=1, tail=tail),
                GroundingResult(changed_run, exit=1, tail=tail),
            ),
        ),
        lens="checking-idioms-and-consistency",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "  [changed] calc.py:10:1: F401 unused" in text
    assert "  [changed] other.py:20:1: E501 too long" not in text
    assert text.count("  [changed] ") == 1
    # The legend rides the tree run's tail label only; the changed-files
    # run's tail is about the diff by construction.
    assert text.count("(hits on changed paths marked [changed])") == 1


def test_the_coverage_lines_carry_each_commands_scope():
    plan = grounding_plan(WORKFLOW)

    def run(commands):
        return tuple(
            GroundingResult(command, exit=0) if command.family != "test"
            else GroundingResult(command, note="the wall budget was spent")
            for command in commands
        )  # fmt: skip

    results = scoped_results(plan.commands, {"calc.py", "README.md"}, run)
    lines = grounding_coverage_lines(
        GroundingOutcome(plan, results), {"calc.py", "README.md"}
    )
    assert lines[0].startswith(
        "Tools run: lint ruff check --force-exclude -- calc.py exit 0 "
        "(ran over the changed files)"
    )


def test_a_changed_path_absent_from_the_head_is_not_handed_to_the_tool():
    """The rewrite's file arguments run in the head checkout, and the diff's
    changed paths include deletions (a deletion's path is its old path), so
    a path absent from the head is dropped from the rewrite: handed to ruff
    it would be an E902 I/O error for the missing file -- a red run whose
    hit is the deletion itself, labelled as the change's lint. A diff of
    only deletions leaves the tool nothing to check, named as such."""
    plan = grounding_plan(WORKFLOW)
    present = {"a.py"}

    def exists(path: str) -> bool:
        return path in present

    scoped = scope_commands(plan.commands, {"a.py", "gone.py"}, exists)
    assert scoped[0].command.command == "ruff check --force-exclude -- a.py"
    assert scoped[0].command.scope is Scope.CHANGED
    only_gone = scope_commands(plan.commands, {"gone.py"}, exists)
    assert only_gone[0].scope is None
    assert "no changed .py, .pyi file to check" in only_gone[0].note


def test_the_rewritten_ruff_command_keeps_the_repos_exclusions_authoritative():
    """ruff lints files passed on the command line even when the repo's own
    exclude config names them, unless `--force-exclude` is set -- so the
    rewritten command carries it, keeping the repo's exclusions the
    authority over what the scoped run checks (the skill's step 2: use the
    repo's config, never your own defaults). A workflow line that already
    carries the flag is not given it twice."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b"      - run: ruff check .\n"
            b"      - run: ruff format --check .\n"
            b"      - run: ruff check --force-exclude .\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert scoped[0].command.command == "ruff check --force-exclude -- a.py"
    assert scoped[1].command.command == "ruff format --check --force-exclude -- a.py"
    assert scoped[2].command.command == "ruff check --force-exclude -- a.py"


def test_a_working_directory_steps_scoped_paths_are_relative_to_it():
    """A `working-directory:` step's prefix is `cd <dir> && `, and the tool
    runs from that directory: the rewrite relativizes the changed files to
    it and drops the ones outside it -- `cd pkg && ruff check pkg/a.py`
    asks ruff for `pkg/pkg/a.py`, an E902 for a file that does not exist
    there. The dropped paths are still the diff's; the tool scoped to the
    step's own directory cannot check them."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b"      - working-directory: pkg\n"
            b"        run: ruff check .\n"
        )
    }
    scoped = scope_commands(
        grounding_plan(contents).commands,
        {"pkg/a.py", "pkg/sub/b.py", "other/c.py"},
        lambda path: True,
    )
    assert scoped[0].command.command == (
        "cd pkg && ruff check --force-exclude -- a.py sub/b.py"
    )
    assert scoped[0].command.scope is Scope.CHANGED


def test_a_working_directory_step_with_nothing_under_it_is_named_not_run():
    """Every changed file of the tool's types sitting outside the step's
    directory leaves it nothing to check from where it runs -- named as
    the not-run result, never run over a directory that holds none."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b"      - working-directory: pkg\n"
            b"        run: ruff check .\n"
        )
    }
    scoped = scope_commands(
        grounding_plan(contents).commands,
        {"other/c.py"},
        lambda path: True,
    )
    assert scoped[0].scope is None
    assert "no changed .py, .pyi file to check" in scoped[0].note


def test_a_scoped_list_that_does_not_fit_the_bound_falls_back_to_the_tree():
    """The rewritten command rides in one `/bin/sh -c` argv string and one
    exec request's query parameter, so the scoped file list is bounded by
    length: a list that does not fit falls back to the tree run -- the
    command exactly as the workflow wrote it -- and the evidence names the
    fallback, like the command cap names what it never ran. A list under
    the bound still scopes."""
    from atlas_reviewer.grounding import SCOPED_LIST_BOUND_CHARS

    plan = grounding_plan(WORKFLOW)
    long_name = "x" * SCOPED_LIST_BOUND_CHARS + ".py"
    scoped = scope_commands(plan.commands, {long_name, "a.py"}, lambda path: True)
    assert scoped[0].command.command == "ruff check ."
    assert scoped[0].command.scope is Scope.TREE
    assert scoped[0].note == "the changed-file list did not fit the command bound"
    under = scope_commands(plan.commands, {"a.py"}, lambda path: True)
    assert under[0].command.command == "ruff check --force-exclude -- a.py"
    assert under[0].note == ""


def test_the_fallback_gap_is_named_in_the_evidence_and_the_coverage_lines():
    from atlas_reviewer.grounding import SCOPED_LIST_BOUND_CHARS

    plan = grounding_plan(WORKFLOW)
    long_name = "x" * SCOPED_LIST_BOUND_CHARS + ".py"

    def run(commands):
        return tuple(GroundingResult(command, exit=0) for command in commands)

    results = scoped_results(plan.commands, {long_name, "a.py"}, run)
    outcome = GroundingOutcome(plan, results)
    text = grounding_evidence(
        GroundingOutcome(plan, results),
        lens="checking-idioms-and-consistency",
        changed={long_name, "a.py"},
        nonce="f00dfeed",
    )
    assert (
        "Commands whose changed-file list did not fit the command bound, "
        "run over the tree instead: ruff check ." in text
    )
    lines = grounding_coverage_lines(outcome, {long_name, "a.py"})
    assert any(
        "Run over the tree instead (the changed-file list did not fit the "
        "command bound): ruff check ." in line
        for line in lines
    )


def test_a_tree_run_under_a_working_directory_marks_its_cwd_relative_hits():
    """The `[changed]` marking assumed repo-root-relative output paths, but
    a tree run under a `working-directory:` step prints paths relative to
    that directory: `pkg/a.py` changed and `a.py:1:` printed is the same
    hit. The marking matches both, from the `cd` the command's own text
    carries."""
    command = GroundingCommand("lint", "cd pkg && ruff check .", "ruff", "ci.yml")
    outcome = GroundingOutcome(
        GroundingPlan((command,)),
        (GroundingResult(command, exit=1, tail="a.py:1:1: F401 unused\n"),),
    )
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed={"pkg/a.py"},
        nonce="f00dfeed",
    )
    assert "  [changed] a.py:1:1: F401 unused" in text


def test_force_exclude_keeps_the_repos_exclusions_authoritative_in_ruff_itself():
    """The flag's semantics, not just its presence in the rewritten text:
    ruff lints a file passed on the command line even when the repo's own
    exclude config names it, and `--force-exclude` restores the config's
    authority -- run against the real ruff the repo pins."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    ruff = shutil.which("ruff")
    if ruff is None:
        pytest.skip("no ruff binary on PATH (the pinned venv carries it)")
    with tempfile.TemporaryDirectory() as root:
        Path(root, "pyproject.toml").write_text('[tool.ruff]\nexclude = ["vendored"]\n')
        vendored = Path(root, "vendored")
        vendored.mkdir()
        (vendored / "a.py").write_bytes(b"import os\n")
        plain = subprocess.run(
            [ruff, "check", "vendored/a.py"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        forced = subprocess.run(
            [ruff, "check", "--force-exclude", "vendored/a.py"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    assert plain.returncode != 0
    assert forced.returncode == 0


# ------------------------------------------------- routing to the owners


def _routed_outcome():
    """One outcome whose three families all failed with tails, so every
    lens's block either carries a family's tail or shows the exit only."""
    plan = grounding_plan(WORKFLOW)

    tails = {
        "lint": "calc.py:10:1: F401 unused import\n",
        "type": "calc.py:20: error: unused type ignore\n",
        "test": "FAILED tests/test_calc.py::test_total - assert 5 == 4\n",
    }

    def run(commands):
        return tuple(
            GroundingResult(command, exit=1, tail=tails[command.family])
            for command in commands
        )

    results = scoped_results(plan.commands, {"calc.py"}, run)
    return GroundingOutcome(plan, results)


def test_a_fallback_command_that_never_ran_keeps_its_own_not_run_note():
    """The bound fallback's note names why the changed files were not
    handed over; a run the pass never executed has its own reason -- the
    budget, a lost runner -- and that reason is the one the gap carries:
    the fallback's would read as the command having run over the tree
    when it ran nowhere."""
    from atlas_reviewer.grounding import SCOPED_LIST_BOUND_CHARS

    plan = grounding_plan(WORKFLOW)
    long_name = "x" * SCOPED_LIST_BOUND_CHARS + ".py"

    def run(commands):
        return tuple(
            GroundingResult(command, note="the exec failed: lost runner")
            for command in commands
        )

    results = scoped_results(plan.commands, {long_name, "a.py"}, run)
    not_run = [result for result in results if not result.ran]
    assert not_run
    assert all(result.note == "the exec failed: lost runner" for result in not_run)
    text = grounding_evidence(
        GroundingOutcome(plan, results),
        lens="checking-idioms-and-consistency",
        changed={long_name, "a.py"},
        nonce="f00dfeed",
    )
    assert "not run (the exec failed: lost runner)" in text
    assert "run over the tree instead: ruff check ." not in text


def test_accumulated_cd_targets_reach_the_scoping_segment():
    """`cd pkg && cd sub && ruff check .` runs ruff from `pkg/sub`: the
    rewrite's paths are relative to the directory accumulated up to the
    scoping segment, not the last `cd` target alone -- the last-target
    reading drops every changed file and names a not-run the run would
    not have had."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b"      - run: cd pkg && cd sub && ruff check .\n"
        )
    }
    scoped = scope_commands(
        grounding_plan(contents).commands, {"pkg/sub/a.py", "other/b.py"}
    )
    assert scoped[0].command.command == (
        "cd pkg && cd sub && ruff check --force-exclude -- a.py"
    )
    assert scoped[0].command.scope is Scope.CHANGED


def test_a_cd_after_the_check_segment_is_not_the_checks_directory():
    """`ruff check . && cd docs` changes directory for what follows the
    check; the check's own output paths stay root-relative, so neither the
    scoping rewrite nor the `[changed]` marking reads the later `cd` as
    the check's directory."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b"      - run: ruff check . && cd docs && make html\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert (
        scoped[0].command.command
        == "ruff check --force-exclude -- a.py && cd docs && make html"
    )
    command = GroundingCommand("lint", "ruff check . && cd docs", "ruff", "ci.yml")
    outcome = GroundingOutcome(
        GroundingPlan((command,)),
        (GroundingResult(command, exit=1, tail="a.py:1:1: F401 unused\n"),),
    )
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed={"docs/a.py"},
        nonce="f00dfeed",
    )
    assert "  [changed] a.py:1:1: F401 unused" not in text
    root = grounding_evidence(
        GroundingOutcome(
            GroundingPlan((command,)),
            (GroundingResult(command, exit=1, tail="a.py:1:1: F401 unused\n"),),
        ),
        lens="checking-idioms-and-consistency",
        changed={"a.py"},
        nonce="f00dfeed",
    )
    assert "  [changed] a.py:1:1: F401 unused" in root


def test_a_tree_run_under_accumulated_directories_marks_its_hits():
    """A tree run under `cd pkg && cd sub` prints paths relative to
    `pkg/sub`, and the marking reads the accumulated directory -- the same
    walk the scoping rewrite uses -- so the hit is marked."""
    command = GroundingCommand(
        "lint", "cd pkg && cd sub && ruff check .", "ruff", "ci.yml"
    )
    outcome = GroundingOutcome(
        GroundingPlan((command,)),
        (GroundingResult(command, exit=1, tail="a.py:1:1: F401 unused\n"),),
    )
    text = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed={"pkg/sub/a.py"},
        nonce="f00dfeed",
    )
    assert "  [changed] a.py:1:1: F401 unused" in text


def test_an_unresolvable_working_directory_runs_the_command_as_written():
    """A `cd` the pass cannot resolve to a repo-relative prefix -- an
    unexpanded shell variable, a parent walk, an absolute path (where the
    checkout sits on the runner's disk is unknown) -- leaves the directory
    unknown: the honest answer is that the scoping cannot say, so the
    command runs exactly as its workflow wrote it, a tree run, and never
    as a rewrite against a guessed directory and never as a not-run named
    for changed files that exist. Each shape previously came back as the
    false `no changed .py file to check` not-run. (A `cd` whose target is
    an uninterpolated workflow expression never reaches the scoping at
    all: the pass names the whole command unreproducible, never run.)"""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b'      - run: cd "$MATRIX_DIR" && ruff check .\n'
            b"      - run: cd pkg && cd .. && ruff check .\n"
            b"      - run: cd /home/runner/work/x && ruff check .\n"
            b"      - run: cd '${{ matrix.dir }}' && ruff check .\n"
        )
    }
    plan = grounding_plan(contents)
    assert [c.command for c in plan.unreproducible] == [
        "cd '${{ matrix.dir }}' && ruff check ."
    ]
    scoped = scope_commands(plan.commands, {"pkg/a.py", "b.py"})
    assert [(s.command.command, s.command.scope, s.note) for s in scoped] == [
        ('cd "$MATRIX_DIR" && ruff check .', Scope.TREE, ""),
        ("cd pkg && cd .. && ruff check .", Scope.TREE, ""),
        ("cd /home/runner/work/x && ruff check .", Scope.TREE, ""),
    ]


def test_the_rewritten_command_ends_its_options_before_the_file_list():
    """The changed files ride after an end-of-options separator: a path the
    pull request controls may be named like an option (`--config=x.py`),
    and ruff parses an option-shaped token as the option it names -- the
    scoped run would die as a CLI error instead of linting the file."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n      - run: ruff check .\n"
        )
    }
    scoped = scope_commands(
        grounding_plan(contents).commands,
        {"--config=x.py", "a.py"},
        lambda path: True,
    )
    assert scoped[0].command.command == (
        "ruff check --force-exclude -- --config=x.py a.py"
    )


def test_the_separator_holds_against_ruff_itself():
    """The separator's semantics against the real ruff the repo pins: an
    option-shaped path is read as the path it is when it rides behind the
    end-of-options separator, and as the option it names without it (the
    exclude semantics are the earlier test's own subject)."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path

    ruff = shutil.which("ruff")
    if ruff is None:
        pytest.skip("no ruff binary on PATH (the pinned venv carries it)")
    with tempfile.TemporaryDirectory() as root:
        (Path(root, "--config=x.py")).write_bytes(b"import sys\n")
        separated = subprocess.run(
            [ruff, "check", "--force-exclude", "--", "--config=x.py"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        unseparated = subprocess.run(
            [ruff, "check", "--force-exclude", "--config=x.py"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    assert unseparated.returncode != 0
    assert separated.returncode != 0
    assert "--config=x.py" in separated.stdout


def test_a_workflow_that_already_writes_the_separator_keeps_one_and_the_flag_leads():
    """A workflow whose own whole-tree form already carries the end-of-
    options separator (`ruff check -- .`) must not grow a second one
    behind the flag: `ruff check -- --force-exclude a.py` makes ruff read
    the flag as a path -- an E902 reported as the change's lint, with the
    repo's exclusions unenforced. The rewritten command carries the flag
    first and exactly one separator before the files."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n"
            b"      - run: ruff check -- .\n"
            b"      - run: ruff check --force-exclude -- .\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert scoped[0].command.command == "ruff check --force-exclude -- a.py"
    assert scoped[1].command.command == "ruff check --force-exclude -- a.py"


def test_a_home_relative_working_directory_runs_the_command_as_written():
    """A home-relative `cd` target (`cd ~/w`) names a directory the pass
    cannot place relative to the repository root -- the same
    unresolvable shape as an absolute path, and previously the same false
    not-run about changed files that exist. The command runs exactly as
    its workflow wrote it."""
    contents = {
        ".github/workflows/ci.yml": (
            b"jobs:\n  gate:\n    steps:\n      - run: cd ~/w && ruff check .\n"
        )
    }
    scoped = scope_commands(grounding_plan(contents).commands, {"a.py"})
    assert [(s.command.command, s.command.scope, s.note) for s in scoped] == [
        ("cd ~/w && ruff check .", Scope.TREE, "")
    ]


def test_the_block_hands_each_family_to_the_lenses_that_own_it():
    """The skill's step 3: each family's hits go to the lenses that own
    the family -- the lint family to checking-idioms-and-consistency and
    reviewing-naming-and-readability, types to
    tracing-correctness-and-invariants and hunting-silent-failures, tests
    and coverage to reviewing-test-quality -- and every other lens sees
    the command and exit only."""
    outcome = _routed_outcome()
    lint_owner = grounding_evidence(
        outcome,
        lens="checking-idioms-and-consistency",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "F401 unused import" in lint_owner
    assert "unused type ignore" not in lint_owner
    assert "FAILED tests/test_calc.py" not in lint_owner
    assert "- mypy -- exit 1 (ran over the tree)" in lint_owner
    second_lint_owner = grounding_evidence(
        outcome,
        lens="reviewing-naming-and-readability",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "F401 unused import" in second_lint_owner
    type_owner = grounding_evidence(
        outcome,
        lens="tracing-correctness-and-invariants",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "unused type ignore" in type_owner
    assert "F401 unused import" not in type_owner
    test_owner = grounding_evidence(
        outcome,
        lens="reviewing-test-quality",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "FAILED tests/test_calc.py" in test_owner
    assert "F401 unused import" not in test_owner


def test_a_non_owner_sees_exit_lines_and_the_owners_sentence():
    """A lens the table does not name -- the hygiene lens, or any lens an
    `eval-run --lenses` list forces -- is a non-owner: every family's
    command and exit line, no output tail, and one sentence saying the
    owners received the output."""
    outcome = _routed_outcome()
    text = grounding_evidence(
        outcome,
        lens="auditing-documentation-health",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert (
        "- ruff check --force-exclude -- calc.py -- exit 1 (ran over the changed files)"
        in text
    )
    assert "- mypy -- exit 1 (ran over the tree)" in text
    assert "- python3 -m pytest tests/ -q -- exit 1 (ran over the tree)" in text
    for tail in ("F401 unused import", "unused type ignore", "FAILED tests/"):
        assert tail not in text
    assert "went to the lenses that own them" in text
    # A lens name the table does not carry at all is a non-owner too.
    forced = grounding_evidence(
        outcome, lens="made-up-lens", changed={"calc.py"}, nonce="f00dfeed"
    )
    assert "went to the lenses that own them" in forced
    assert "F401 unused import" not in forced


def test_the_cap_holds_per_lens_with_a_cut_named():
    """Each lens's block is capped at the same evidence size, cut from the
    tail with the repo's own truncation marker -- owner and non-owner
    alike -- so no lens reads an uncapped dump however many families it
    owns."""
    plan = GroundingPlan(
        tuple(
            GroundingCommand("lint", f"ruff check {'x' * 700}{i}.py", "ruff", "ci.yml")
            for i in range(12)
        )
    )
    tail = "E501 line too long " * 60
    outcome = GroundingOutcome(
        plan, tuple(GroundingResult(c, exit=1, tail=tail) for c in plan.commands)
    )
    for lens in ("checking-idioms-and-consistency", "auditing-documentation-health"):
        text = grounding_evidence(outcome, lens=lens, changed=set(), nonce="f00dfeed")
        assert "[... truncated by atlas_reviewer ...]" in text


def test_an_owned_clean_run_shows_its_exit_only():
    """A clean run's silence is not evidence: the owning lens's block ends
    the command at its exit line and drops the passing output the tool
    printed -- pytest's pass summary would otherwise spend the block's
    evidence budget on output that says nothing. The one thing a clean
    run still carries, in its owning lens's block, is the coverage
    summary its own coverage config printed (D110); this run printed
    none."""
    plan = grounding_plan(WORKFLOW)

    def run(commands):
        return tuple(
            GroundingResult(command, exit=0, tail="All checks passed!\n")
            for command in commands
        )

    results = scoped_results(plan.commands, {"calc.py"}, run)
    text = grounding_evidence(
        GroundingOutcome(plan, results),
        lens="checking-idioms-and-consistency",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert (
        "- ruff check --force-exclude -- calc.py -- exit 0 "
        "(clean, ran over the changed files)\n" in text
    )
    assert "All checks passed!" not in text
    assert "no output captured" not in text


def test_the_owners_sentence_names_a_delivery_that_happened():
    """The sentence says the output tails went to the lenses that own them,
    so it appears exactly when some family the lens does not own actually
    failed with output -- not over a run where no family's tail exists to
    hand anyone."""
    plan = grounding_plan(WORKFLOW)

    def run(commands):
        return tuple(GroundingResult(command, exit=0) for command in commands)

    results = scoped_results(plan.commands, {"calc.py"}, run)
    outcome = GroundingOutcome(plan, results)
    text = grounding_evidence(
        outcome,
        lens="auditing-documentation-health",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "went to the lenses that own them" not in text
    # With a failing family the lens does not own, the sentence is true.
    failing = GroundingOutcome(
        plan,
        tuple(
            GroundingResult(command, exit=1, tail="x.py:1: oops\n")
            for command in plan.commands
        ),
    )
    text = grounding_evidence(
        failing,
        lens="auditing-documentation-health",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert "went to the lenses that own them" in text


def test_an_orphan_familys_tail_is_passed_to_the_nearest_selected_lens():
    """The skill's trailing note: a hit in a family no selected lens owns is
    still worth passing along to the lens nearest it -- not dropped when the
    review's selection names no owner for the family. The service reads
    `nearest` as the nearest family in the pass's own family order that a
    selected lens owns: the type owner sits next to lint, the test owner
    does not."""
    outcome = _routed_outcome()
    selected = frozenset(
        {"tracing-correctness-and-invariants", "reviewing-test-quality"}
    )
    tracing = grounding_evidence(
        outcome,
        lens="tracing-correctness-and-invariants",
        changed={"calc.py"},
        nonce="f00dfeed",
        selected=selected,
    )
    assert "F401 unused import" in tracing
    assert "unused type ignore" in tracing
    assert "FAILED tests/test_calc.py" not in tracing
    assert "The lint family has no owning lens in this review's selection" in tracing
    assert "passed along to the lens nearest it" in tracing
    assert "never becomes a finding on its own authority" in tracing
    test_quality = grounding_evidence(
        outcome,
        lens="reviewing-test-quality",
        changed={"calc.py"},
        nonce="f00dfeed",
        selected=selected,
    )
    assert "FAILED tests/test_calc.py" in test_quality
    assert "F401 unused import" not in test_quality
    assert "has no owning lens in this review's selection" not in test_quality


def test_an_orphan_tail_reaches_every_selected_lens_when_none_owns_a_family():
    """With no selected lens owning any family there is no near family to be
    near, so the pass-along goes to every lens the review selected -- the
    tail is still not dropped, and the block says so in the degenerate
    case's own words, not the nearest lens's."""
    outcome = _routed_outcome()
    text = grounding_evidence(
        outcome,
        lens="auditing-documentation-health",
        changed={"calc.py"},
        nonce="f00dfeed",
        selected=frozenset({"auditing-documentation-health", "made-up-lens"}),
    )
    for tail in (
        "F401 unused import",
        "unused type ignore",
        "FAILED tests/test_calc.py",
    ):
        assert tail in text
    assert (
        "The lint, test and type families have no owning lens in this "
        "review's selection" in text
    )
    assert "passed along to every lens selected for this review" in text
    assert "the lens nearest it" not in text
    assert "never becomes a finding on its own authority" in text


def test_the_selection_known_the_owners_sentence_is_true_by_construction():
    """With the review's selection in hand, the owners sentence appears only
    when a family the lens does not own actually failed with output AND that
    family's owner is selected -- the delivery the sentence names is the one
    that happened."""
    outcome = _routed_outcome()
    text = grounding_evidence(
        outcome,
        lens="reviewing-test-quality",
        changed={"calc.py"},
        nonce="f00dfeed",
        selected=frozenset({"reviewing-test-quality"}),
    )
    # lint and type both failed; neither's owner is selected, so both are
    # orphans passed along to this lens -- the nearest family owner here --
    # and no owners sentence claims a delivery to anyone else.
    assert "F401 unused import" in text
    assert "unused type ignore" in text
    assert "went to the lenses that own them" not in text
    assert (
        "The lint and type families have no owning lens in this review's "
        "selection" in text
    )


def test_a_mixed_selections_non_owner_block_carries_no_degenerate_sentence():
    """A selection where some lens owns a family is not the degenerate case,
    even for the selected lens that owns none: the orphan tail goes to the
    nearest family owner, and the non-owner's block says neither the
    degenerate sentence nor the nearest-lens one -- it carries no orphan
    sentence at all, and no orphan tail."""
    outcome = _routed_outcome()
    text = grounding_evidence(
        outcome,
        lens="auditing-documentation-health",
        changed={"calc.py"},
        nonce="f00dfeed",
        selected=frozenset(
            {"tracing-correctness-and-invariants", "auditing-documentation-health"}
        ),
    )
    assert "no selected lens owns any family" not in text
    assert "passed along to every lens selected for this review" not in text
    assert "passed along to the lens nearest it" not in text
    assert "F401 unused import" not in text


# ------------------------------------------------------------- CI-backed runs

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from atlas_reviewer.domain import (
    Conclusion,
    EvidenceItem,
    Provenance,
    SourceKey,
    SourceKind,
    ToolInfo,
)
from atlas_reviewer.redact import redact
from atlas_reviewer.tests.helpers import HEAD, NOW

CI_BACKED_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  test:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests/ -q\n"
        b"  lint:\n"
        b"    name: lint gate\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: ruff check .\n"
    ),
}


def _raw_item(
    name: str,
    *,
    sha: str = HEAD,
    kind: SourceKind = SourceKind.JOB,
    conclusion: Conclusion = Conclusion.SUCCESS,
    when: datetime = NOW,
    path: str | None = None,
) -> EvidenceItem:
    detail = f"{path}@{HEAD[:12]}" if path is not None else "unreported"
    return EvidenceItem(
        head_sha=sha,
        provenance=Provenance(SourceKey(kind, name), f"{kind.value}:{name}"),
        tool=ToolInfo("github-actions", detail),
        fetched_at=when,
        conclusion=conclusion,
        detail=redact(""),
    )


def test_a_workflow_without_a_name_is_listed_under_its_path():
    workflow = CI_BACKED_WORKFLOW[".github/workflows/ci.yml"].replace(
        b"name: ci\n", b""
    )
    plan = grounding_plan({".github/workflows/ci.yml": workflow})
    assert all(
        command.ci_job.split(" / ")[0] == ".github/workflows/ci.yml"
        for command in plan.commands
    )


def test_the_ci_backing_holds_the_head_sha_jobs_keyed_by_workflow_and_job():
    from atlas_reviewer.grounding import ci_backing

    items = (
        _raw_item("ci / test", path=".github/workflows/ci.yml"),
        _raw_item(
            "ci / test",
            sha="1" * 40,
            conclusion=Conclusion.FAILURE,
            path=".github/workflows/ci.yml",
        ),
        _raw_item(
            "ci / lint gate",
            conclusion=Conclusion.FAILURE,
            path=".github/workflows/ci.yml",
        ),
    )
    backing = ci_backing(items, HEAD)
    assert set(backing) == {(".github/workflows/ci.yml", "ci / test")}
    assert backing[(".github/workflows/ci.yml", "ci / test")] is Conclusion.SUCCESS


def test_a_key_with_mixed_conclusions_backs_nothing():
    """A display key two head-SHA jobs share backs only when every one of
    them concluded success -- one red or unfinished run under a shared
    name backs nothing, rather than the first item's conclusion winning."""
    from atlas_reviewer.grounding import ci_backing

    items = (
        _raw_item("ci / test", path=".github/workflows/ci.yml"),
        _raw_item(
            "ci / test",
            conclusion=Conclusion.FAILURE,
            path=".github/workflows/ci.yml",
        ),
    )
    assert ci_backing(items, HEAD) == {}


def test_a_shared_display_name_across_files_backs_only_its_own_path():
    """The backing key carries the workflow's file path beside the display
    name -- the job's own tool detail carries the path -- so two
    workflows, or two jobs, sharing a `name:` cannot back each other's
    commands."""
    from atlas_reviewer.grounding import (
        GroundingCommand,
        ci_backed_results,
        ci_backing,
    )

    items = (
        _raw_item("ci / test", path=".github/workflows/a.yml"),
        _raw_item(
            "ci / test",
            conclusion=Conclusion.FAILURE,
            path=".github/workflows/b.yml",
        ),
    )
    backing = ci_backing(items, HEAD)
    assert set(backing) == {(".github/workflows/a.yml", "ci / test")}
    theirs = GroundingCommand(
        "test", "python3 -m pytest tests/", "pytest", ".github/workflows/a.yml",
        ci_job="ci / test",
    )  # fmt: skip
    other = GroundingCommand(
        "test", "python3 -m pytest tests/", "pytest", ".github/workflows/b.yml",
        ci_job="ci / test",
    )  # fmt: skip
    backed, remaining = ci_backed_results((theirs, other), backing)
    assert theirs in backed and other in remaining


def test_the_backing_reads_log_items_and_skips_unmatched_kinds():
    """A job's log item carries its job's key and conclusion beside the
    job's own listing item; an item of a kind that is not a job's -- a
    check run, an artifact -- backs nothing, and its key appears
    nowhere."""
    from atlas_reviewer.grounding import ci_backing

    items = (
        _raw_item(
            "ci / test", kind=SourceKind.WORKFLOW_LOG, path=".github/workflows/ci.yml"
        ),
        _raw_item(
            "ci / other-run",
            kind=SourceKind.CHECK_RUN,
            path=".github/workflows/ci.yml",
        ),
    )
    backing = ci_backing(items, HEAD)
    assert set(backing) == {(".github/workflows/ci.yml", "ci / test")}


def test_a_green_head_job_backs_its_command_without_a_run():
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(CI_BACKED_WORKFLOW)
    backing = {(".github/workflows/ci.yml", "ci / test"): Conclusion.SUCCESS}
    backed, remaining = ci_backed_results(plan.commands, backing)
    assert [command.command for command in remaining] == ["ruff check ."]
    (result,) = backed.values()
    assert result.ran and result.exit == 0
    assert result.via == "ci / test"
    assert result.tail == ""
    assert result.command.command == "python3 -m pytest tests/ -q"


def test_a_red_or_unfinished_head_job_does_not_back_its_command():
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(CI_BACKED_WORKFLOW)
    for conclusion in (Conclusion.FAILURE, Conclusion.PENDING, Conclusion.SKIPPED):
        _backed, remaining = ci_backed_results(
            plan.commands,
            {(".github/workflows/ci.yml", "ci / test"): conclusion},
        )
        assert "python3 -m pytest tests/ -q" in [c.command for c in remaining]


def test_an_empty_backing_backs_nothing():
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(CI_BACKED_WORKFLOW)
    backed, remaining = ci_backed_results(plan.commands, {})
    assert not backed
    assert len(remaining) == len(plan.commands)


def test_the_block_marks_a_ci_backed_result_and_says_why_it_did_not_rerun():
    from atlas_reviewer.grounding import GroundingOutcome, ci_backed_results

    plan = grounding_plan(CI_BACKED_WORKFLOW)
    backed, remaining = ci_backed_results(
        plan.commands,
        {(".github/workflows/ci.yml", "ci / test"): Conclusion.SUCCESS},
    )
    ran = (GroundingResult(remaining[0], exit=1, tail="F401 unused"),)
    results = [
        backed[command] if command in backed else ran[0] for command in plan.commands
    ]
    text = grounding_evidence(
        GroundingOutcome(plan, tuple(results)),
        lens="reviewing-test-quality",
        changed={"calc.py"},
        nonce="f00dfeed",
    )
    assert (
        "- python3 -m pytest tests/ -q -- the CI job passed "
        "(clean, ran over the tree; in CI: ci / test)" in text
    )
    assert "was not run again here" in text
    assert "ruff check . -- exit 1" in text


def test_the_coverage_lines_render_a_ci_backed_command_honestly():
    from atlas_reviewer.grounding import GroundingOutcome, ci_backed_results

    plan = grounding_plan(CI_BACKED_WORKFLOW)
    backed, remaining = ci_backed_results(
        plan.commands,
        {(".github/workflows/ci.yml", "ci / test"): Conclusion.SUCCESS},
    )
    results = [
        *(backed[command] for command in plan.commands if command in backed),
        GroundingResult(remaining[0], exit=1, tail="F401 unused"),
    ]
    lines = grounding_coverage_lines(
        GroundingOutcome(plan, tuple(results)), {"calc.py"}
    )
    joined = "\n".join(lines)
    assert (
        "python3 -m pytest tests/ -q the CI job passed "
        "(ran over the tree; in CI: ci / test)" in joined
    )
    # The closing sentence must not claim the CI-backed command ran in the
    # runner's copy.
    assert "each in the runner's disposable copy" not in joined
    assert "the pull request's own CI ran at the reviewed head SHA" in joined


SWALLOW_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  plain:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests/ -q\n"
        b"  step-swallowed:\n"
        b"    steps:\n"
        b"      - continue-on-error: true\n"
        b"        run: python3 -m pytest tests_step/ -q\n"
        b"  job-swallowed:\n"
        b"    continue-on-error: true\n"
        b"    steps:\n"
        b"      - run: python3 -m pytest tests_job/ -q\n"
        b"  trailing-swallow:\n"
        b"    steps:\n"
        b"      - run: python3 -m pytest tests_or/ -q || true\n"
        b"  colon-swallow:\n"
        b"    steps:\n"
        b'      - run: "python3 -m pytest tests_colon/ -q || :"\n'
        b"  errexit-swallowed:\n"
        b"    steps:\n"
        b"      - run: |\n"
        b"          set +e\n"
        b"          python3 -m pytest tests_set/ -q\n"
    ),
}


def test_a_failure_swallowing_step_or_job_is_not_backable():
    """A green job conclusion is not a per-command exit when the workflow
    swallows the failure: a step or job with `continue-on-error`, a run
    line ending in `|| true` or `|| :`, and an explicit `set +e` wrapper
    all mean the job can be green over a red command. The parse marks
    such commands, and the backing lookup skips them -- they rerun in
    the runner, where the command's own exit is the evidence -- while a
    plain step's command still backs."""
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(SWALLOW_WORKFLOW)
    by_command = {command.command: command for command in plan.commands}
    assert by_command["python3 -m pytest tests/ -q"].failure_swallowed is False
    for swallowed in (
        "python3 -m pytest tests_step/ -q",
        "python3 -m pytest tests_job/ -q",
        "python3 -m pytest tests_or/ -q || true",
        "python3 -m pytest tests_colon/ -q || :",
        "python3 -m pytest tests_set/ -q",
    ):
        assert by_command[swallowed].failure_swallowed is True, swallowed

    backing = {
        (".github/workflows/ci.yml", "ci / plain"): Conclusion.SUCCESS,
        (".github/workflows/ci.yml", "ci / step-swallowed"): Conclusion.SUCCESS,
        (".github/workflows/ci.yml", "ci / job-swallowed"): Conclusion.SUCCESS,
        (".github/workflows/ci.yml", "ci / trailing-swallow"): Conclusion.SUCCESS,
        (".github/workflows/ci.yml", "ci / colon-swallow"): Conclusion.SUCCESS,
        (".github/workflows/ci.yml", "ci / errexit-swallowed"): Conclusion.SUCCESS,
    }
    backed, remaining = ci_backed_results(plan.commands, backing)
    assert [command.command for command in backed] == ["python3 -m pytest tests/ -q"]
    assert "python3 -m pytest tests/ -q" not in [c.command for c in remaining]
    assert set(remaining) == set(plan.commands) - set(backed)


def test_an_item_whose_tool_names_no_path_backs_nothing():
    """The backing key needs the workflow's file path, which the job's
    own tool detail carries (`<path>@<sha>`); an item whose tool names no
    path -- or whose tool is not the workflow listing's -- backs nothing,
    the fail-open reading that leaves the command to the runner's own
    run."""
    from atlas_reviewer.grounding import ci_backing

    items = (
        _raw_item("ci / test"),
        _raw_item("ci / other", path=".github/workflows/ci.yml"),
    )
    backing = ci_backing(items, HEAD)
    assert set(backing) == {(".github/workflows/ci.yml", "ci / other")}


def test_the_coverage_line_says_the_job_passed_for_a_backed_command():
    from atlas_reviewer.grounding import GroundingOutcome, ci_backed_results

    plan = grounding_plan(CI_BACKED_WORKFLOW)
    backed, remaining = ci_backed_results(
        plan.commands,
        {(".github/workflows/ci.yml", "ci / test"): Conclusion.SUCCESS},
    )
    results = [
        *(backed[command] for command in plan.commands if command in backed),
        GroundingResult(remaining[0], exit=1, tail="F401 unused"),
    ]
    lines = grounding_coverage_lines(
        GroundingOutcome(plan, tuple(results)), {"calc.py"}
    )
    joined = "\n".join(lines)
    assert (
        "python3 -m pytest tests/ -q the CI job passed "
        "(ran over the tree; in CI: ci / test)" in joined
    )
    assert "exit 0" not in joined


IF_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  gated:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - if: github.event_name == 'push'\n"
        b"        run: python3 -m pytest tests_if/ -q\n"
        b'      - if: "true"\n'
        b"        run: python3 -m pytest tests_if2/ -q\n"
    ),
}

CONSTRUCT_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  shapes:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests_plain/ -q\n"
        b"      - run: python3 -m pytest tests_a/ -q||true\n"
        b'      - run: "python3 -m pytest tests_b/ -q ||:"\n'
        b"      - run: python3 -m pytest tests_c/ -q || exit 0\n"
        b"      - run: python3 -m pytest tests_d/ -q || echo x\n"
        b"      - run: python3 -m pytest tests_e/ -q; true\n"
        b"      - run: python3 -m pytest tests_f/ -q || true\n"
        b"      - run: |\n"
        b"          set +o errexit\n"
        b"          python3 -m pytest tests_g/ -q\n"
    ),
}

PIPELINE_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  tee-default-shell:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests_tee/ -q | tee out.txt\n"
        b"  tee-bash-shell:\n"
        b"    steps:\n"
        b"      - shell: bash\n"
        b"        run: python3 -m pytest tests_teebash/ -q | tee out.txt\n"
        b"  sh-override:\n"
        b"    steps:\n"
        b"      - shell: pwsh\n"
        b"        run: python3 -m pytest tests_sh/ -q\n"
        b"  pipefail-explicit:\n"
        b"    steps:\n"
        b"      - run: |\n"
        b"          set -o pipefail\n"
        b"          python3 -m pytest tests_pf/ -q | tee out.txt\n"
    ),
}


def _swallow_shapes(plan_commands: Sequence[GroundingCommand]) -> dict[str, bool]:
    return {
        command.command: (command.failure_swallowed or command.step_skipped)
        for command in plan_commands
    }


def test_a_step_level_if_condition_is_not_backable():
    """A step-level `if:` can skip the step -- the job ends green over a
    command that never ran at the head -- so its commands are no
    evidence, whatever the condition reads, and they rerun in the
    runner. A job-level `if:` needs no rule: a skipped job concludes
    `skipped`, which backs nothing."""
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(IF_WORKFLOW)
    shapes = _swallow_shapes(plan.commands)
    assert all(shapes.values()), shapes

    backing = {(".github/workflows/ci.yml", "ci / gated"): Conclusion.SUCCESS}
    backed, remaining = ci_backed_results(plan.commands, backing)
    assert not backed and len(remaining) == len(plan.commands)


def test_a_continuation_construct_swallows_whatever_follows_it():
    """The swallow rule is the construct, not two literals: any `||`
    after the classified segment -- whatever runs on that arm, `true`,
    `:`, `exit 0`, `echo x`, a trailing comment -- and any later segment
    in a `;` chain -- the step's exit is the later segment's -- mark the
    command, as does the errexit family (`set +e`, `set +o errexit`)
    anywhere. A plain step's command stays backable."""
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(CONSTRUCT_WORKFLOW)
    shapes = _swallow_shapes(plan.commands)
    assert shapes["python3 -m pytest tests_plain/ -q"] is False
    for swallowed in (
        "python3 -m pytest tests_a/ -q||true",
        "python3 -m pytest tests_b/ -q ||:",
        "python3 -m pytest tests_c/ -q || exit 0",
        "python3 -m pytest tests_d/ -q || echo x",
        "python3 -m pytest tests_e/ -q; true",
        "python3 -m pytest tests_f/ -q || true",
        "python3 -m pytest tests_g/ -q",
    ):
        assert shapes[swallowed] is True, swallowed

    backing = {(".github/workflows/ci.yml", "ci / shapes"): Conclusion.SUCCESS}
    backed, _remaining = ci_backed_results(plan.commands, backing)
    assert [command.command for command in backed] == [
        "python3 -m pytest tests_plain/ -q"
    ]


def test_pipelines_and_shell_overrides_read_by_their_own_semantics():
    """A pipeline's exit is its last command's unless pipefail is on:
    GitHub's `shell: bash` sets it, the default shell does not, and an
    explicit `set -o pipefail` in the run text does -- so `| tee` marks
    the command under the default shell and under an unknown override
    (`shell: pwsh` marks the step's commands outright, its semantics the
    parse cannot know), while the same pipeline under `shell: bash` or
    under an explicit pipefail stays backable."""
    plan = grounding_plan(PIPELINE_WORKFLOW)
    shapes = _swallow_shapes(plan.commands)
    assert shapes["python3 -m pytest tests_tee/ -q | tee out.txt"] is True
    assert shapes["python3 -m pytest tests_teebash/ -q | tee out.txt"] is False
    assert shapes["python3 -m pytest tests_sh/ -q"] is True
    assert shapes["python3 -m pytest tests_pf/ -q | tee out.txt"] is False


def test_an_unevaluable_continue_on_error_reads_as_swallowing():
    """A `continue-on-error` the parse cannot evaluate -- an expression
    the runner would fill in -- reads as swallowing, the fail-closed
    reading of a value whose runtime answer is unknown here."""
    plan = grounding_plan(
        {
            ".github/workflows/ci.yml": (
                b"name: ci\n"
                b"jobs:\n"
                b"  gated:\n"
                b"    steps:\n"
                b"      - continue-on-error: ${{ github.event_name == 'push' }}\n"
                b"        run: python3 -m pytest tests_expr/ -q\n"
            )
        }
    )
    (command,) = plan.commands
    assert command.failure_swallowed is True


def test_the_repo_s_own_ci_yml_s_gated_commands_are_not_backable():
    """The shape that motivated the rule, on the file that has it: this
    repo's own ci.yml gates its ruff, format, mypy and pytest steps on
    the paths filter and its pytest steps on the event, so every command
    the parse lifts from it must be marked not CI-backable -- a green job
    there never proved any of them ran at the head.

    The expectation is read from the file, not from literal step texts
    (issue #1092): each lifted command -- the ones the pass cannot
    reproduce included, since the reviewer suite's `${{ matrix.shard }}`
    steps land there -- is mapped back to the steps whose `run:` has the
    line the command ends with, and a command all of whose steps carry
    an `if:` must be marked. A command that maps to no step fails, and so
    does a file with no gated command, so a reworded ci.yml cannot empty
    the loop. Making the parse's `step_skipped` False fails here. The
    unmarked direction is asserted only while the file has a plain step
    -- no `if:`, no `shell:`, a one-line run that is the whole command
    with no chain or pipe in it (`||`, `&&`, `;`, `|`), which the parse
    rightly marks as swallowed."""
    import yaml

    repo = Path(__file__).resolve().parents[2]
    data = (repo / ".github/workflows/ci.yml").read_bytes()
    plan = grounding_plan({".github/workflows/ci.yml": data})
    workflow = yaml.safe_load(data)
    steps = [
        (job, step)
        for job in workflow["jobs"].values()
        for step in job.get("steps", ())
        if isinstance(step.get("run"), str)
    ]
    gated: list[str] = []
    for command in (*plan.commands, *plan.unreproducible):
        text = command.command
        owners = [
            (job, step)
            for job, step in steps
            if any(
                line.strip() and text.endswith(line.strip())
                for line in step["run"].split("\n")
            )
        ]
        assert owners, f"no ci.yml step owns the lifted command {text!r}"
        marked = command.failure_swallowed or command.step_skipped
        if all("if" in step for _, step in owners):
            gated.append(text)
            assert marked, text
        # A plain step's green job is its command's own evidence: it
        # stays unmarked.
        if all(
            "if" not in step
            and "shell" not in step
            and "continue-on-error" not in step
            and "continue-on-error" not in job
            and "defaults" not in job
            and step["run"].strip() == text
            and not any(mark in text for mark in ("|", "&&", ";"))
            for job, step in owners
        ):
            assert "defaults" not in workflow
            assert not marked, text
    assert gated, "the repo's own ci.yml must lift a command from an `if:` step"


def test_the_backing_gates_on_listing_completeness_and_block_presence():
    """The backing decision's fail-closed gates, in one place: a run
    listing the gather could not read whole (a cap cut, a fetch failure)
    can hide a newer red run of the same workflow, so it backs nothing;
    and a backed command points the lens at the CI evidence block, so a
    room-omitted block backs nothing either."""
    from atlas_reviewer.grounding import grounding_backing

    items = (_raw_item("ci / test", path=".github/workflows/ci.yml"),)
    full = grounding_backing(items, HEAD, listing_complete=True, block_present=True)
    assert set(full) == {(".github/workflows/ci.yml", "ci / test")}
    assert (
        grounding_backing(items, HEAD, listing_complete=False, block_present=True) == {}
    )
    assert (
        grounding_backing(items, HEAD, listing_complete=True, block_present=False) == {}
    )


CHECKOUT_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  plain-checkout:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests_plain/ -q\n"
        b"  pinned-ref:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"        with:\n"
        b"          ref: main\n"
        b"      - run: python3 -m pytest tests_ref/ -q\n"
        b"  pinned-repository:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"        with:\n"
        b"          repository: other-org/other-repo\n"
        b"      - run: python3 -m pytest tests_repo/ -q\n"
        b"  no-checkout:\n"
        b"    steps:\n"
        b"      - run: python3 -m pytest tests_nocheckout/ -q\n"
    ),
}


def test_a_workflow_whose_checkout_is_not_proven_reruns():
    """A green job at the head SHA proves the workflow ran there, not
    that its checkout took the head: a checkout step pinning its own
    `ref` or `repository` could have tested a different tree, and a job
    with no checkout at all tests nothing. The parse marks such
    workflows' commands (`checkout_unproven`), the backing skips them,
    and they rerun in the runner; a plain checkout -- the triggering ref
    -- stays backable."""
    from atlas_reviewer.grounding import ci_backed_results

    plan = grounding_plan(CHECKOUT_WORKFLOW)
    shapes = {command.command: command.checkout_unproven for command in plan.commands}
    assert shapes["python3 -m pytest tests_plain/ -q"] is False
    for unproven in (
        "python3 -m pytest tests_ref/ -q",
        "python3 -m pytest tests_repo/ -q",
        "python3 -m pytest tests_nocheckout/ -q",
    ):
        assert shapes[unproven] is True, unproven

    backing = {(".github/workflows/ci.yml", "ci / plain-checkout"): Conclusion.SUCCESS}
    backed, _remaining = ci_backed_results(plan.commands, backing)
    assert [command.command for command in backed] == [
        "python3 -m pytest tests_plain/ -q"
    ]


DEFAULTS_SHELL_WORKFLOW = {
    ".github/workflows/ci.yml": (
        b"name: ci\n"
        b"jobs:\n"
        b"  job-overrides:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests_jobdef/ -q\n"
        b"    defaults:\n"
        b"      run:\n"
        b"        shell: pwsh\n"
        b"  workflow-bash:\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@v4\n"
        b"      - run: python3 -m pytest tests_wfdef/ -q | tee out.txt\n"
    ),
}


def test_the_effective_shell_resolves_through_the_defaults():
    """The shell a step runs under is the step's own `shell:`, else the
    job's `defaults.run.shell`, else the workflow's -- and the pipeline
    rule reads that effective shell: `bash` anywhere in the chain makes
    the pipeline's exit the check's, an override marks the step, and a
    step's own `shell:` still wins."""
    plan = grounding_plan(DEFAULTS_SHELL_WORKFLOW)
    shapes = _swallow_shapes(plan.commands)
    # The job's `defaults.run.shell: pwsh` is an override the parse cannot
    # know the semantics of: the step's commands are marked even without
    # a pipeline in them.
    assert shapes["python3 -m pytest tests_jobdef/ -q"] is True
    # The workflow-level default does not name a shell, so the default
    # bash applies -- without pipefail, so the pipeline marks.
    assert shapes["python3 -m pytest tests_wfdef/ -q | tee out.txt"] is True


def test_a_workflow_defaults_bash_shell_keeps_pipelines_backable():
    plan = grounding_plan(
        {
            ".github/workflows/ci.yml": (
                b"name: ci\n"
                b"jobs:\n"
                b"  gated:\n"
                b"    steps:\n"
                b"      - run: python3 -m pytest tests_wf/ -q | tee out.txt\n"
            ),
            ".github/workflows/other.yml": (
                b"defaults:\n  run:\n    shell: bash\n"
                b"jobs:\n"
                b"  gated:\n"
                b"    steps:\n"
                b"      - run: python3 -m pytest tests_wfbash/ -q | tee out.txt\n"
            ),
        }
    )
    shapes = {command.command: command.failure_swallowed for command in plan.commands}
    assert shapes["python3 -m pytest tests_wf/ -q | tee out.txt"] is True
    assert shapes["python3 -m pytest tests_wfbash/ -q | tee out.txt"] is False


def test_pipefail_counts_only_from_earlier_lines():
    """`set -o pipefail` governs the pipelines AFTER it, not the one on
    its own or an earlier line: a pipeline before the setting marks, and
    the same pipeline after it stays backable."""
    plan = grounding_plan(
        {
            ".github/workflows/ci.yml": (
                b"name: ci\njobs:\n  gated:\n    steps:\n"
                b"      - run: |\n"
                b"          python3 -m pytest tests_before/ -q | tee out.txt\n"
                b"          set -o pipefail\n"
                b"          python3 -m pytest tests_after/ -q | tee out.txt\n"
            )
        }
    )
    shapes = {command.command: command.failure_swallowed for command in plan.commands}
    assert shapes["python3 -m pytest tests_before/ -q | tee out.txt"] is True
    assert shapes["python3 -m pytest tests_after/ -q | tee out.txt"] is False


def test_pipefail_is_positional_within_a_line_and_last_set_wins():
    """A `set -o pipefail` covers a pipeline only when it comes before it:
    a same-line trailing set does not cover the pipe on its left (that
    line is also marked by the `;` after the check), a leading same-line
    set does, and the LAST setting before the pipe wins in either order:
    set then `set +o pipefail` leaves it off, `set +o pipefail` then set
    leaves it on. A mutant that takes the first setting on the line
    instead of the last backs the first pipeline and marks the second."""
    trail = "python3 -m pytest tests_trail/ -q | tee o; set -o pipefail"
    lead = "set -o pipefail; python3 -m pytest tests_lead/ -q | tee o"
    off_same = (
        "set -o pipefail; set +o pipefail; python3 -m pytest tests_off1/ -q | tee o"
    )
    on_again = (
        "set +o pipefail; set -o pipefail; python3 -m pytest tests_on/ -q | tee o"
    )
    off_lines = "python3 -m pytest tests_off/ -q | tee o"
    plan = grounding_plan(
        {
            ".github/workflows/ci.yml": (
                "name: ci\njobs:\n  gated:\n    steps:\n"
                f"      - run: {trail}\n"
                f"      - run: {lead}\n"
                "      - run: |\n"
                "          set -o pipefail\n"
                "          set +o pipefail\n"
                f"          {off_lines}\n"
                f"      - run: {off_same}\n"
                f"      - run: {on_again}\n"
            ).encode()
        }
    )
    shapes = {command.command: command.failure_swallowed for command in plan.commands}
    assert shapes[trail] is True
    assert shapes[lead] is False
    assert shapes[off_lines] is True
    assert shapes[off_same] is True
    assert shapes[on_again] is False


def test_a_set_that_is_a_pipeline_element_sets_nothing():
    """A `set -o pipefail` joined to its neighbour by `|` runs in a
    subshell, so it does not cover the pipeline it is part of: both the
    trailing form (`check | set -o pipefail`) and the leading form
    (`set -o pipefail | check`) still mark. A mutant that reads every
    `set` segment whatever its separators backs both pipelines."""
    trail = "python3 -m pytest tests_ptrail/ -q | set -o pipefail"
    lead = "set -o pipefail | python3 -m pytest tests_plead/ -q"
    plan = grounding_plan(
        {
            ".github/workflows/ci.yml": (
                "name: ci\njobs:\n  gated:\n    steps:\n"
                f"      - run: {trail}\n"
                f"      - run: {lead}\n"
            ).encode()
        }
    )
    shapes = {command.command: command.failure_swallowed for command in plan.commands}
    assert shapes[trail] is True
    assert shapes[lead] is True


def test_a_check_left_of_any_continuation_is_not_proven():
    """bash's errexit does not exit on a non-final left-side failure --
    `check && next` with a red check runs `next` and ends green -- so a
    check with ANY operator after it in its line (`&&` included, beside
    the `||` and `;` the earlier rounds named) is not proven to fail the
    step, and marks; a check that is its line's last segment stays
    backable."""
    plan = grounding_plan(
        {
            ".github/workflows/ci.yml": (
                b"name: ci\njobs:\n  gated:\n    steps:\n"
                b"      - run: python3 -m pytest tests_and/ -q && make html\n"
                b"      - run: python3 -m pytest tests_last/ -q\n"
            )
        }
    )
    shapes = {command.command: command.failure_swallowed for command in plan.commands}
    assert shapes["python3 -m pytest tests_and/ -q && make html"] is True
    assert shapes["python3 -m pytest tests_last/ -q"] is False


def test_workflows_touched_in_diff_reads_both_sides_of_a_rename():
    """The gate reads both sides of every `diff --git` header: a rename
    that MOVES a workflow out of `.github/workflows` has its new path
    outside the directory, and the merge-base parse still declares the
    old file's commands -- so the old side gates the same way an
    in-place edit does."""
    from atlas_reviewer.grounding import workflows_touched_in_diff

    diff = (
        "diff --git a/.github/workflows/ci.yml b/docs/ci.yml\n"
        "index 1111111..2222222 100644\n"
        "--- a/.github/workflows/ci.yml\n"
        "+++ b/docs/ci.yml\n"
        "@@ -1,2 +1,2 @@\n"
        " name: ci\n"
        "+jobs:\n"
    )
    assert ".github/workflows/ci.yml" in workflows_touched_in_diff(diff)
    assert workflows_touched_in_diff("diff --git a/calc.py b/calc.py\n") == frozenset()


def test_the_completeness_gate_counts_only_listing_failures():
    """The completeness gate reads the gather's keyed failures and counts
    only listing ones: a cut jobs or runs listing -- or a failed listing
    fetch -- can hide a job, so it backs nothing; a job-log cap cut hides
    log text, not the job, and does not disable the backing."""
    from atlas_reviewer.domain import Missing
    from atlas_reviewer.grounding import listing_completeness

    log_cut = Missing(SourceKey(SourceKind.WORKFLOW_LOG, "ci / test"), "not read: cap")
    listing_cut = Missing(
        SourceKey(SourceKind.LISTING, "(jobs of ci)"), "not read: cap"
    )
    assert listing_completeness([]) is True
    assert listing_completeness([log_cut]) is True
    assert listing_completeness([listing_cut]) is False
    assert listing_completeness([log_cut, listing_cut]) is False


def test_the_backing_gate_wires_the_listing_completeness():
    """`grounding_backing`'s listing-complete flag flows from
    `listing_completeness`: a log cut keeps the backing, a listing cut
    kills it."""
    from atlas_reviewer.domain import Missing
    from atlas_reviewer.grounding import grounding_backing, listing_completeness

    items = (_raw_item("ci / test", path=".github/workflows/ci.yml"),)
    log_cut = Missing(SourceKey(SourceKind.WORKFLOW_LOG, "ci / test"), "not read: cap")
    backing = grounding_backing(
        items,
        HEAD,
        listing_complete=listing_completeness([log_cut]),
        block_present=True,
    )
    assert set(backing) == {(".github/workflows/ci.yml", "ci / test")}


QUOTED_RENAME_DIFF = (
    'diff --git "a/.github/workflows/my ci.yml" "b/docs/my ci.yml"\n'
    "index 1111111..2222222 100644\n"
    '--- "a/.github/workflows/my ci.yml"\n'
    '+++ "b/docs/my ci.yml"\n'
    "@@ -1,2 +1,2 @@\n"
    " name: ci\n"
    "+jobs:\n"
)


def test_a_quoted_rename_header_gates_too():
    """git quotes a path with spaces in the `diff --git` header; the
    quoted form gates the same as the plain form -- the old side is the
    workflow the merge-base parse still declares."""
    from atlas_reviewer.grounding import workflows_touched_in_diff

    touched = workflows_touched_in_diff(QUOTED_RENAME_DIFF)
    assert ".github/workflows/my ci.yml" in touched


def test_an_unparseable_header_fails_closed():
    """A `diff --git` header that parses to neither form -- exotic
    quoting the gate cannot read -- is a header whose sides are UNKNOWN:
    fail closed, the header's own line names what fired."""
    from atlas_reviewer.grounding import workflows_touched_in_diff

    diff = (
        'diff --git "a/.github/workflows/we\\"ird.yml" b/.github/workflows/we"ird.yml\n'
        "index 1111111..2222222 100644\n"
    )
    touched = workflows_touched_in_diff(diff)
    assert touched


def _shapes(workflow: bytes) -> dict[str, bool]:
    plan = grounding_plan({".github/workflows/ci.yml": workflow})
    return _swallow_shapes(plan.commands)


def test_shell_control_flow_around_a_check_marks_it():
    """A check inside `if`/`for`/`while`/`case` may not have run, so its
    command is marked. Multi-line blocks mark the lines inside, a
    `do`-led line is never lifted as unmarked, a one-line block is not
    lifted as unmarked either, a balanced block's
    depth does not leak onto the plain line after it, and a plain line
    before one stays unmarked. A mutant that drops the control term from
    `failure_swallowed` fails the marked lines."""
    shapes = _shapes(
        b"name: ci\n"
        b"jobs:\n"
        b"  j:\n"
        b"    steps:\n"
        b"      - run: |\n"
        b"          python3 -m pytest tests_before/ -q\n"
        b'          if [ -n "$X" ]; then\n'
        b"            python3 -m pytest tests_inside/ -q\n"
        b"          fi\n"
        b"          for d in a b\n"
        b"          do python3 -m pytest tests_do/ -q\n"
        b"          done\n"
        b"          if true; then python3 -m pytest tests_oneline/ -q; fi\n"
        b"          python3 -m pytest tests_after/ -q\n"
    )
    assert shapes["python3 -m pytest tests_before/ -q"] is False
    assert shapes["python3 -m pytest tests_inside/ -q"] is True
    assert shapes["python3 -m pytest tests_after/ -q"] is False
    assert not [
        c for c, swallowed in shapes.items() if "tests_oneline/" in c and not swallowed
    ]
    # A `do`-led line is not classified as a check at all, which also
    # fails safe: no unmarked command carries it.
    assert not [
        c for c, swallowed in shapes.items() if "tests_do/" in c and not swallowed
    ]


def test_a_nested_opener_after_then_do_or_else_keeps_the_depth():
    """Round-1 review of the #1092 follow-up: an opener that follows
    `then`, `do` or `else` on the same line (`if a; then if b; then`,
    `else if c`, `do while d`) used to be missed, so the inner `fi` or
    `done` cancelled the outer opener and a check still inside the outer
    block read as unmarked. A mutant that drops the prefix stripping
    leaves `tests_after_*` unmarked."""
    shapes = _shapes(
        b"name: ci\n"
        b"jobs:\n"
        b"  j:\n"
        b"    steps:\n"
        b"      - run: |\n"
        b"          if a; then if b; then\n"
        b"            true\n"
        b"          fi\n"
        b"          python3 -m pytest tests_after_then/ -q\n"
        b"          fi\n"
        b"          if a; then\n"
        b"            true\n"
        b"          else if c; then\n"
        b"            true\n"
        b"          fi\n"
        b"          python3 -m pytest tests_after_else/ -q\n"
        b"          fi\n"
        b"          for x in 1\n"
        b"          do while d; do\n"
        b"            true\n"
        b"          done\n"
        b"          python3 -m pytest tests_after_do/ -q\n"
        b"          done\n"
        b"          python3 -m pytest tests_plain/ -q\n"
    )
    for name in ("tests_after_then/", "tests_after_else/", "tests_after_do/"):
        assert [c for c in shapes if name in c], name
        assert all(s for c, s in shapes.items() if name in c), name
    assert shapes["python3 -m pytest tests_plain/ -q"] is False


def test_a_pipe_earlier_in_a_chain_does_not_mark_a_later_check():
    """`a | b; pytest`: the pipe ends before the check starts, so the
    check is not a pipeline's element. A pipe after the check, or joining
    it to the segment before it, still marks. A mutant that reads every
    separator of the line marks the first."""
    shapes = _shapes(
        b"name: ci\n"
        b"jobs:\n"
        b"  j:\n"
        b"    steps:\n"
        b"      - run: |\n"
        b"          echo a | cat; python3 -m pytest tests_semi/ -q\n"
        b"          python3 -m pytest tests_after_pipe/ -q | tee o\n"
        b"          echo a | python3 -m pytest tests_before_pipe/ -q\n"
    )
    assert shapes["echo a | cat; python3 -m pytest tests_semi/ -q"] is False
    assert shapes["python3 -m pytest tests_after_pipe/ -q | tee o"] is True
    assert shapes["echo a | python3 -m pytest tests_before_pipe/ -q"] is True


def test_sh_shell_is_the_default_shell_and_an_if_that_cannot_skip_is_ignored():
    """`shell: sh` runs `sh -e`: errexit on, no pipefail, the default
    shell's semantics, so a plain command is unmarked and a pipeline still
    marks. An `if:` of `always()` or `success()` (bare or wrapped) cannot
    skip the step, while any other condition still does."""
    shapes = _shapes(
        b"name: ci\n"
        b"jobs:\n"
        b"  j:\n"
        b"    steps:\n"
        b"      - shell: sh\n"
        b"        run: python3 -m pytest tests_sh_plain/ -q\n"
        b"      - shell: sh\n"
        b"        run: python3 -m pytest tests_sh_pipe/ -q | tee o\n"
        b"      - if: always()\n"
        b"        run: python3 -m pytest tests_always/ -q\n"
        b"      - if: ${{ success() }}\n"
        b"        run: python3 -m pytest tests_success/ -q\n"
        b"      - if: ${{ always() && x }}\n"
        b"        run: python3 -m pytest tests_cond/ -q\n"
    )
    assert shapes["python3 -m pytest tests_sh_plain/ -q"] is False
    assert shapes["python3 -m pytest tests_sh_pipe/ -q | tee o"] is True
    assert shapes["python3 -m pytest tests_always/ -q"] is False
    assert shapes["python3 -m pytest tests_success/ -q"] is False
    assert shapes["python3 -m pytest tests_cond/ -q"] is True


# ------------------------- the directory and environment CI ran in (#1534)


def _planned(workflow: str):
    return grounding_plan({".github/workflows/ci.yml": workflow.encode()})


def _runs(run: str, **levels: str) -> tuple[list[str], list[str]]:
    """The commands a one-step workflow declares, those that run and those
    the sandbox cannot reproduce."""
    plan = _planned(
        f"{levels.get('workflow', '')}\n"
        f"jobs:\n  test:\n{levels.get('job', '')}\n    steps:\n"
        f"      - run: |\n"
        + "".join(f"          {line}\n" for line in run.splitlines())
        + f"{levels.get('step', '')}\n"
    )
    assert plan.unparseable == ()
    return [c.command for c in plan.commands], [c.command for c in plan.unreproducible]


WORKFLOW_DIR = "defaults: {run: {working-directory: backend}}"
JOB_DIR = "    defaults: {run: {working-directory: web}}"


@pytest.mark.parametrize(
    ("levels", "directory"),
    [
        ({"workflow": WORKFLOW_DIR}, "backend"),
        ({"workflow": WORKFLOW_DIR, "job": JOB_DIR}, "web"),
        (
            {
                "workflow": WORKFLOW_DIR,
                "job": JOB_DIR,
                "step": "        working-directory: docs",
            },
            "docs",
        ),
    ],
)
def test_a_command_runs_in_the_directory_ci_resolves_for_it(levels, directory):
    assert _runs("pytest", **levels) == ([f"cd {directory} && pytest"], [])
    plan = _planned(
        "defaults: {run: {working-directory: backend}}\n"
        "jobs:\n  lint:\n    steps:\n      - run: ruff check .\n"
    )
    (scoped,) = scope_commands(plan.commands, {"backend/a.py", "web/b.py"})
    assert scoped.command.command == (
        "cd backend && ruff check --force-exclude -- a.py"
    )


def test_a_command_gets_the_env_of_its_workflow_job_and_step():
    ran, _ = _runs(
        "pytest",
        workflow="env: {A: workflow, B: workflow, C: workflow, D: '${{ github.sha }}'}",
        job="    env: {B: job, C: job, D2: '${{ secrets.X }}', A-B: x, L: [1]}",
        step="        env: {C: step}",
    )
    assert ran == ["export A=workflow B=job C=step; pytest"]


def test_a_job_expression_hides_the_value_it_replaces():
    ran, _ = _runs(
        "pytest", workflow="env: {A: old}", job="    env: {A: '${{ matrix.a }}'}"
    )
    assert ran == ["pytest"]


@pytest.mark.parametrize(
    ("written", "exported"),
    [
        ("0", "0"), ("1.50", "1.50"), ("0755", "0755"), ("12:30", "12:30"),
        ("true", "true"), ("False", "false"), ("yes", "yes"), ("on", "on"),
        ("", "''"), ("null", "''"), ("'0'", "0"),
    ],
)  # fmt: skip
def test_an_env_value_is_exported_as_github_writes_it(written, exported):
    ran, _ = _runs("pytest", step=f"        env:\n          V: {written}")
    assert ran == [f"export V={exported}; pytest"]


@pytest.mark.parametrize(
    ("run", "command"),
    [
        ("cd backend\npytest -q", "cd backend && pytest -q"),
        ("cd backend || exit 1\npytest -q", "cd backend && pytest -q"),
        ("set -e\ncd a\ncd 'b c'; \npytest", "cd a && cd 'b c' && pytest"),
        ("export X='a b' Y=2\npytest", "export X='a b' Y=2 && pytest"),
        ("(cd web && true)\npytest", "pytest"),
        ("X=$(cd web && pwd)\npytest", "pytest"),
        ("export A=1\nB=2\npytest", "export A=1 && pytest"),
        ("python tools/export.py\necho 'then cd'\npytest", "pytest"),
        ("(\n  true\n)\npytest", "pytest"),
        ("echo hi\nmkdir out\npytest", "pytest"),
        (". .venv/bin/activate\npytest", "pytest"),
    ],
)
def test_a_check_keeps_what_the_steps_earlier_lines_changed(run, command):
    assert _runs(run) == ([command], [])


@pytest.mark.parametrize(
    "line",
    [
        "cd $DIR", "cd `pwd`/x", "cd /opt/x", "cd ~", "cd -", "pushd web",
        "export PATH=$HOME/bin:$PATH", "export X", "mkdir b && cd b", "cd a | true",
        "cd a || cd b", "cd a || true", "cd a && ruff check .", "set -e; cd a",
        "export A=1\nunset A", "export A=1\nA=2", "cd pkg*", "time cd a",
        "setup() { cd a; }", "case $X in a) cd a ;; esac",
        "if [ -d a ]; then cd a; fi", "if [ -d a ]\nthen\ncd a\nfi",
    ],
)  # fmt: skip
def test_a_check_after_a_change_the_parse_cannot_carry_is_named(line):
    """A red result from the wrong directory reads as the change's fault."""
    ran, named = _runs(f"{line}\npytest")
    assert (len(named), named[0].endswith("pytest")) == (1, True)
    assert not any(command.endswith("pytest") for command in ran)
    assert _runs(f"pytest\n{line}")[0][0] == "pytest"


@pytest.mark.parametrize(
    "block",
    [
        "(\n  cd backend\n  true\n)",
        "(cd backend\ntrue)",
        "setup() {\n  cd backend\n}",
        "setup()\n{\n  export A=1\n}",
        "{\n  cd backend\n}",
        "cat <<EOF > x\ncd backend\nEOF",
        'echo "\n  cd backend\n"',
        "echo '\nexport A=1\n'",
        "case $X in\na)\n  cd backend\n  ;;\nesac",
    ],
)
def test_a_change_inside_a_longer_block_is_never_carried_out_of_it(block):
    """CI may run what follows at the root: it is not rerun in `backend`."""
    assert _runs(f"{block}\nruff check .") == ([], ["ruff check ."])


@pytest.mark.parametrize(
    "level", ["env: {SETUP: 'echo; cd backend; echo'}", 'env: {SETUP: "a\'; cd b;"}']
)
def test_an_operator_inside_an_env_value_is_text(level):
    plan = _planned(f"{level}\n{_one('ruff check .')}")
    (scoped,) = scope_commands(plan.commands, {"a.py"})
    assert scoped.command.command.endswith("; ruff check --force-exclude -- a.py")


def test_an_env_key_that_is_no_variable_name_is_not_written_into_the_command():
    ran, _ = _runs("pytest", workflow='env: {"A=1; exit 0; B": x, "C\\n": y, D: z}')
    assert ran == ["export D=z; pytest"]


def test_a_step_after_that_one_starts_afresh():
    plan = _planned(
        "jobs:\n  test:\n    steps:\n"
        "      - run: |\n          cd backend\n          pushd x\n"
        "      - run: pytest\n"
    )
    assert [c.command for c in plan.commands] == ["pytest"]


@pytest.mark.parametrize("word", ["$RUFF_ARGS", "`cat args`", "--exclude=*.pyi"])
def test_a_command_the_shell_still_fills_in_is_not_rewritten(word):
    line = f"ruff check {word} ."
    (scoped,) = scope_commands(_planned(_one(line)).commands, {"a.py"})
    assert scoped.command.command == line and scoped.scope is Scope.TREE


def test_a_line_with_another_check_runs_when_its_linter_has_nothing_to_check():
    line = "ruff check . && pytest"
    (scoped,) = scope_commands(_planned(_one(line)).commands, {"a.yaml"})
    assert scoped.command.command == line and scoped.scope is Scope.TREE
    (alone,) = scope_commands(_planned(_one("ruff check .")).commands, {"a.yaml"})
    assert alone.scope is None


def _one(line: str) -> str:
    return f"jobs:\n  test:\n    steps:\n      - run: |\n          {line}\n"
