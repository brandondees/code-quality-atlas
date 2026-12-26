# SPDX-License-Identifier: MIT
"""The grounding pre-pass (the protocol's step 4.3, the harness gap
audit's blocker 4): before any lens judges, the controller runs the
deterministic tools the reviewed repository already gates its merges on
and hands each lens the hits in the families it owns as evidence, each
command scoped to what is under review where the tool's own CLI takes
the file list and its line in the block saying which it was.

The command list is parsed from the target repo's CI workflows (Brandon's
Nov 26 decision): the `.github/workflows/*.yml`/`*.yaml` files' `run:`
steps, line by line, classified into the lint, type and test families by
the tool each line names. Nothing is installed or introduced: a command
this list does not name is not run, and a repo whose workflows name no
lint/type/test command gets an empty inventory -- a valid, reportable
result, not a skip. The pass runs each command in the lens runner's own
disposable copy of the head tree under the same sandbox every execution
tool uses (deny-all egress, the non-root guard, a bounded clock), so the
repo's tooling executes the way CI executes it, and every hit is evidence
the owning lens confirms, contextualizes or dismisses -- a clean run
clears nothing.

Every gap is named: a workflow file that does not parse, a command past
the pass's command cap, a command the pass's wall budget never reached,
a family with no configured command, and a changed file type no
configured tool covers all reach the evidence block and the draft's
coverage lines, never a silent pass."""

from __future__ import annotations

import enum
import hashlib
import re
import shlex
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

import yaml

from atlas_reviewer.domain import (
    Conclusion,
    EvidenceItem,
    Missing,
    SourceKind,
    ToolInfo,
)
from atlas_reviewer.prompt import RepoText, UntrustedBlock, fence
from atlas_reviewer.redact import TRUNCATION_MARKER, TRUNCATION_MARKER_CHARS

# The families the pre-pass runs, in the skill's own grouping; a hit is
# routed to the lens that owns the family, and a family no command covers
# is named as having no deterministic coverage.
FAMILIES = ("lint", "type", "test")


class Scope(enum.Enum):
    """What a command's run covered, the skill's step-2 distinction the
    block must state: the changed files the tool's own CLI took, or the
    whole tree the workflow's line names -- a different fact about the
    rest of the repo, and only one of them says anything about it."""

    CHANGED = "ran over the changed files"
    TREE = "ran over the tree"


# The skill's routing table (step 3), reduced to the families this pass
# runs: each family grounds the lenses whose checklist its hits feed, and
# a lens the table does not name -- the hygiene lens, or any lens an
# `eval-run --lenses` list forces -- owns none. Copied from the skill's
# table; a family or lens mapping the skill does not carry is not added
# here.
FAMILY_LENSES: Mapping[str, frozenset[str]] = {
    "lint": frozenset(
        {"checking-idioms-and-consistency", "reviewing-naming-and-readability"}
    ),
    "type": frozenset(
        {"tracing-correctness-and-invariants", "hunting-silent-failures"}
    ),
    "test": frozenset({"reviewing-test-quality"}),
}


# The run steps the pass executes, at most: each command stages its own
# disposable copy before it runs, so an unbounded list would spend its
# wall on staging; a workflow with more lint/type/test lines than the cap
# has the remainder named in the evidence block, never silently dropped.
GROUNDING_MAX_COMMANDS = 12

# The evidence block's own cap, the sweep's own size: the block is
# evidence beside the lens's own reads, never a second diff.
GROUNDING_EVIDENCE_CHARS = 6144

# One failing command's captured output tail in the block, from the end
# where pytest's summary and the linters' hit lists sit; a clean run's
# silence is not evidence worth bytes.
_TAIL_CHARS = 1_200
_STDERR_TAIL_CHARS = 600

# The workflow files the pass reads, under the directory GitHub reserves
# for them.
_WORKFLOW_DIR = ".github/workflows/"
_DIFF_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$")
_DIFF_HEADER_QUOTED = re.compile(r'^diff --git "a/(.+)" "b/(.+)"$')
_WORKFLOW_SUFFIXES = (".yml", ".yaml")

# The tool each classified command names, and the file types it covers,
# for the coverage line naming the changed file types nothing configured
# reaches. Recognition aids over the repo's own inventory, never a list
# to install.
_TOOL_TYPES: Mapping[str, frozenset[str]] = {
    "ruff": frozenset({".py", ".pyi"}),
    "flake8": frozenset({".py", ".pyi"}),
    "pylint": frozenset({".py", ".pyi"}),
    "black": frozenset({".py", ".pyi"}),
    "isort": frozenset({".py", ".pyi"}),
    "mypy": frozenset({".py", ".pyi"}),
    "pyright": frozenset({".py", ".pyi"}),
    "tsc": frozenset({".ts", ".tsx", ".js", ".jsx"}),
    "eslint": frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}),
    "shellcheck": frozenset({".sh", ".bash"}),
    "markdownlint": frozenset({".md"}),
    "actionlint": frozenset({".yml", ".yaml"}),
    "yamllint": frozenset({".yml", ".yaml"}),
    "pytest": frozenset({".py"}),
    "jest": frozenset({".js", ".jsx", ".ts", ".tsx"}),
    "vitest": frozenset({".js", ".jsx", ".ts", ".tsx"}),
    "go": frozenset({".go"}),
    "cargo": frozenset({".rs"}),
}

# The tools whose own CLI takes a file list in the whole-tree form the
# workflows write (`ruff check .`, `ruff format --check .`), so the pass
# can hand each the changed files of the types the tool covers instead
# (skill step 2: scope each run through the tool's own scope mechanism).
# Each entry's tuples are the subcommand forms that take the trailing
# tree path. A command whose scope the repo's own config or workflow
# sets otherwise (mypy's configured `files`, pytest's directory
# arguments) is never rewritten: the line as written is the scope the
# repo chose.
_SCOPING_FORMS: Mapping[str, frozenset[tuple[str, ...]]] = {
    "ruff": frozenset({("check",), ("format", "--check")}),
}

# The rewritten command's flag that keeps the repo's own exclude config the
# authority when the tool checks command-line files over its exclusions:
# ruff lints a file passed on the command line even when the repo's
# `exclude`/`extend-exclude` names it, unless `--force-exclude` is set, so a
# rewritten `ruff check` without the flag would surface the exact noise the
# repo deliberately silenced.
_FORCE_EXCLUDE_TOOLS = frozenset({"ruff"})

# The rewritten command rides in one `/bin/sh -c` argv string and one exec
# request's query parameter, so the scoped file list is bounded by length:
# a list that does not fit falls back to the tree run, named in the evidence
# like the command cap -- an over-long list would otherwise fail the whole
# pre-pass's exec and cost every lens its grounding.
SCOPED_LIST_BOUND_CHARS = 2048
_LIST_BOUND_NOTE = "the changed-file list did not fit the command bound"

# Lines that install, fetch or otherwise change state instead of checking:
# the pass reproduces what CI checks, not what it provisions, and the
# sandbox's deny-all egress would fail them anyway. `python -m pytest`
# still classifies -- the module names the tool -- and so does a
# `cargo test` / `go test` subcommand: the test verb is the check, while
# the same tool's build or provision verbs are not.
_STATE_CHANGING = frozenset(
    {
        "pip", "pip3", "python", "python3", "npm", "yarn", "pnpm",
        "apt", "apt-get", "brew", "curl", "wget", "git",
        "docker", "sudo", "cd", "echo", "export", "sleep",
    }
)  # fmt: skip

_FAMILY_OF: Mapping[str, str] = {
    "ruff": "lint",
    "flake8": "lint",
    "pylint": "lint",
    "black": "lint",
    "isort": "lint",
    "eslint": "lint",
    "shellcheck": "lint",
    "markdownlint": "lint",
    "actionlint": "lint",
    "yamllint": "lint",
    "rubocop": "lint",
    "golangci-lint": "lint",
    "prettier": "lint",
    "mypy": "type",
    "pyright": "type",
    "pytype": "type",
    "tsc": "type",
    "ty": "type",
    "pytest": "test",
    "jest": "test",
    "vitest": "test",
    "tox": "test",
    "nox": "test",
}


@dataclass(frozen=True)
class GroundingCommand:
    """One declared check the pass runs: the family its tool belongs to,
    the shell line exactly as the workflow writes it (the step's own
    `working-directory` and `env` prefixed) -- or that line with its
    trailing tree path replaced by the changed files when the pass
    scoped it, the `scope` field saying which -- the tool token that
    classified it, the workflow file it came from, and whether the chain
    it sits in provisions before it checks -- a chain the sandbox's
    deny-all egress cannot reproduce, so the pass names it instead of
    running its provisioning failure as the check's own."""

    family: str
    command: str
    tool: str
    workflow: str
    unreproducible: bool = False
    scope: Scope = Scope.TREE
    # The display name the job's runs are listed under in the pull
    # request's own CI evidence -- "<workflow name> / <job name>" -- half
    # of the key the CI-backed result lookup matches against (the
    # workflow's file path is the other half). The parser always names
    # the job, by its `name:` key or its id; empty only on a hand-built
    # command, which backs nothing.
    ci_job: str = ""
    # The step or job this command sits in swallows its failure -- a
    # `continue-on-error`, any `||` or `;` continuation after the check
    # in the step's own line, a pipeline without pipefail, an explicit
    # errexit-off -- so the job's green conclusion is not this command's
    # exit: the command is never CI-backed and reruns in the runner,
    # where its own exit is the evidence.
    failure_swallowed: bool = False
    # The step can be skipped at run time -- a step-level `if:` condition
    # other than `always()` or `success()`, or a `shell:` override other
    # than `bash` and `sh` whose failure semantics the parse cannot know
    # -- so the job's green conclusion says nothing
    # about whether this command ran at all: the command is never
    # CI-backed and reruns in the runner.
    step_skipped: bool = False
    # The workflow does not provably check out the ref that triggered the
    # run: it has no `actions/checkout` step, or one of them pins its own
    # `ref` or `repository` -- so the job's green conclusion may describe
    # a different tree than the reviewed head. The command is never
    # CI-backed and reruns in the runner.
    checkout_unproven: bool = False
    # The check runs through a tool that first builds an environment of its
    # own (`uv run`, `poetry run`), which the sandbox, with no network,
    # cannot (issue #1533). Its CI result counts like any other; without one
    # the command runs only when the repo declares a setup.
    own_environment: bool = False


@dataclass(frozen=True)
class GroundingPlan:
    """The pass's parsed inventory: the commands to run, the workflow
    files that did not parse (named, never silently skipped), the distinct
    commands past the command cap (named the same way, in workflow order),
    the checks a provisioning chain would have run but the sandbox cannot
    reproduce (named, never run as a failure they are not), the
    `(family, tool)` of each run line that names a check tool in a form the
    parse does not know, so a gap is not read as nothing configured, and
    whether the repo's workflows carried any lint/type/test step at all."""

    commands: tuple[GroundingCommand, ...]
    unparseable: tuple[str, ...] = ()
    dropped: tuple[GroundingCommand, ...] = ()
    unreproducible: tuple[GroundingCommand, ...] = ()
    unrecognised: tuple[tuple[str, str], ...] = ()

    @property
    def configured(self) -> bool:
        return bool(self.commands)

    @property
    def silent(self) -> bool:
        """The workflows were read whole and name no check at all."""
        return not (
            self.commands
            or self.unparseable
            or self.dropped
            or self.unreproducible
            or self.unrecognised
        )


@dataclass(frozen=True)
class GroundingResult:
    """One command's outcome in the sandbox: the exit code, the captured
    output tail the evidence block shows (empty for a clean run), and the
    note when the pass has no result to show for the command -- the wall
    budget spent before it started, the copy the command runs in could
    not be made, or the run the per-command bound killed, whose printed
    tail cannot stand as the tool's result (the skill calls a timeout a
    coverage gap, so the command renders under Not run, not Tools run)."""

    command: GroundingCommand
    exit: int | None = None
    tail: str = ""
    stderr_tail: str = ""
    note: str = ""
    # The CI job whose concluded run at the reviewed head stands in for
    # this command's execution (`"<workflow> / <job>"`): the command was
    # not run again in the runner's copy because the pull request's own
    # CI already ran it there and it passed. Empty for a run the pass
    # executed itself.
    via: str = ""

    @property
    def ran(self) -> bool:
        return self.exit is not None


@dataclass(frozen=True)
class GroundingOutcome:
    """The pass as a whole: the plan it ran from and every command's
    outcome, plus the note when the pass itself failed -- a lost exec, a
    dead runner -- so the evidence block can say the pre-pass did not run
    instead of implying a clean inventory."""

    plan: GroundingPlan
    results: tuple[GroundingResult, ...] = ()
    failure: str = ""


def _workflow_path(tool: ToolInfo) -> str | None:
    """The workflow file path a job's evidence carries -- the job's tool
    detail is `<path>@<sha>` -- or None when this item's tool names no
    path, where backing nothing is the fail-open reading: the lookup
    finds no key and the command runs in the runner."""
    if tool.name != "github-actions":
        return None
    if "@" not in tool.version:
        return None
    return tool.version.rsplit("@", 1)[0]


def ci_backing(
    items: Iterable[EvidenceItem], head_sha: str
) -> Mapping[tuple[str, str], Conclusion]:
    """The pull request's own CI job conclusions at `head_sha`, keyed by
    the workflow's file path and the display name the job's runs are
    listed under -- the pair the workflow parse records on each declared
    command (its `workflow` and its `ci_job`). The path in the key keeps
    two workflows, or two jobs, sharing a display name from backing each
    other's commands; the path comes from the job's own tool detail, and
    an item whose tool names no path backs nothing. Only jobs whose
    evidence sits at the head SHA are kept -- a job at an earlier commit
    is stale evidence, never a result for the head -- and a key backs
    only when EVERY job at the head under it concluded success: one red,
    skipped, cancelled or still-running run under a shared name backs
    nothing, rather than the first item's conclusion winning. The caller
    passes the items the review's CI gather already collected -- nothing
    is fetched again."""
    seen: dict[tuple[str, str], list[Conclusion]] = {}
    for item in items:
        if item.head_sha != head_sha:
            continue
        if item.provenance.key.kind not in (SourceKind.JOB, SourceKind.WORKFLOW_LOG):
            continue
        path = _workflow_path(item.tool)
        if path is None:
            continue
        seen.setdefault((path, item.provenance.key.name), []).append(item.conclusion)
    return {
        key: Conclusion.SUCCESS
        for key, conclusions in seen.items()
        if all(conclusion is Conclusion.SUCCESS for conclusion in conclusions)
    }


def grounding_backing(
    items: Iterable[EvidenceItem],
    head_sha: str,
    *,
    listing_complete: bool,
    block_present: bool,
) -> Mapping[tuple[str, str], Conclusion]:
    """The review's CI backing decision, its fail-closed gates in one
    place. The gather's run listing must be complete -- a listing cut by
    a cap, or a fetch that failed, can hide a newer red run of the same
    workflow at the head, so an incomplete gather backs nothing -- and
    the CI evidence block must have been built: a backed command points
    the lens at that block, so a block the input room omitted backs
    nothing. When both hold, the key rules decide (`ci_backing`)."""
    if not listing_complete or not block_present:
        return {}
    return ci_backing(items, head_sha)


def workflows_touched_in_diff(diff_text: str) -> frozenset[str]:
    """The workflow files a diff touches on EITHER side of every `diff
    --git` header: a rename that moves a workflow out of
    `.github/workflows` has its new path outside the directory, while the
    merge-base parse still declares the old file's commands -- so the old
    side gates the same way an in-place edit does. git quotes a path with
    spaces (or special characters) in the header; the quoted form gates
    the same, and a header that parses to neither form -- exotic quoting
    the gate cannot read -- fails closed: the header's own line names
    what fired."""
    touched: set[str] = set()
    for line in diff_text.split("\n"):
        if not line.startswith("diff --git "):
            continue
        quoted = _DIFF_HEADER_QUOTED.fullmatch(line)
        plain = _DIFF_HEADER.fullmatch(line)
        if quoted is not None:
            sides = (quoted.group(1), quoted.group(2))
        elif plain is not None:
            sides = (plain.group(1), plain.group(2))
        else:
            touched.add(line)
            continue
        for side in sides:
            if side.startswith(_WORKFLOW_DIR) and side.endswith(_WORKFLOW_SUFFIXES):
                touched.add(side)
    return frozenset(touched)


def listing_completeness(failures: Iterable[Missing]) -> bool:
    """Whether the CI gather's listings were read whole: a keyed failure
    on a listing -- the runs of the head, the jobs of a run, the check
    runs of a commit -- means the listing was cut or its fetch failed,
    and the jobs it would have held are UNKNOWN; a job-log or artifact
    cut hides log text, not a job, and does not count."""
    return not any(failure.key.kind is SourceKind.LISTING for failure in failures)


def ci_backed_results(
    commands: Sequence[GroundingCommand],
    backing: Mapping[tuple[str, str], Conclusion],
) -> tuple[dict[GroundingCommand, GroundingResult], tuple[GroundingCommand, ...]]:
    """The declared commands split into what the pull request's own CI
    already proved at the reviewed head and what still has to run in the
    runner: a command whose job's evidence at the head concluded success
    is backed -- its result is the CI run's (a clean run, `via` naming
    the job), and no in-sprite run is spent on it -- and every other
    command (no job found, a red, skipped, cancelled or still-running
    one, or one whose step or job swallows its failure or can skip the
    step outright -- a step-level `if:`, a `shell:` override other than
    `bash` or `sh` -- where the
    job's green conclusion is not the command's own exit or does not
    prove it ran) is returned for the pass to execute, the fallback the
    block and the trace name. A red job backs nothing because a job's conclusion
    is not a per-command exit: the pass runs the command itself, under
    its own bounded clock, so the hit's tail is the command's own."""
    backed: dict[GroundingCommand, GroundingResult] = {}
    remaining: list[GroundingCommand] = []
    for command in commands:
        conclusion = (
            backing.get((command.workflow, command.ci_job))
            if command.ci_job
            and not command.failure_swallowed
            and not command.step_skipped
            and not command.checkout_unproven
            else None
        )
        if conclusion is Conclusion.SUCCESS:
            backed[command] = GroundingResult(command, exit=0, via=command.ci_job)
        else:
            remaining.append(command)
    return backed, tuple(remaining)


TIMED_OUT_NOTE = "timed out"
"""The not-run note of a command the per-command bound killed."""

OUT_OF_TIME_NOTE = "the grounding pass's remaining wall could not fit this command"
"""How the note of a command the pass's time budget never reached starts."""


def command_key(command: GroundingCommand) -> str:
    """The opaque key a round record stores for a declared command
    (D1244): a digest of the workflow's own line, as the plan parsed it
    and before any scoping rewrite, so the key is stable across rounds
    and no workflow text -- an env value among it -- reaches the log."""
    return hashlib.sha256(command.command.encode("utf-8")).hexdigest()[:16]


def skip_slow(
    remaining: Sequence[GroundingCommand],
    slow: Mapping[str, str],
) -> tuple[dict[GroundingCommand, GroundingResult], tuple[GroundingCommand, ...]]:
    """The commands left to run split into the ones the review skips for
    timing out in its earlier rounds (D1244) -- each a not-run result
    with `slow`'s note, keyed by the command line as the workflow writes
    it, by `command_key` -- and the rest, still to run, in order."""
    skipped = {
        command: GroundingResult(command, note=slow[command_key(command)])
        for command in remaining
        if command_key(command) in slow
    }
    return skipped, tuple(command for command in remaining if command not in skipped)


_UNREPRODUCIBLE_NOTE = (
    "the chain provisions or fetches first, or its directory or environment "
    "comes from the CI run: not reproducible here"
)
OWN_ENVIRONMENT_NOTE = "needs its own environment, not reproducible here"


def skip_own_environment(
    remaining: Sequence[GroundingCommand], repo_setup: bool
) -> tuple[dict[GroundingCommand, GroundingResult], tuple[GroundingCommand, ...]]:
    """The commands left to run split into the ones that would first build an
    environment the sandbox has no network for, each a named not-run result,
    and the rest. Run, they would fail for a reason that has nothing to do
    with the change. A repo with a declared setup has had its chance to
    prepare one, so all of its commands run, and a red exit says that it may
    still be the environment (`_environment_doubt`)."""
    named = {
        command: GroundingResult(command, note=OWN_ENVIRONMENT_NOTE)
        for command in remaining
        if command.own_environment and not repo_setup
    }
    return named, tuple(command for command in remaining if command not in named)


def merge_grounding_results(
    commands: Sequence[GroundingCommand],
    backed: Mapping[GroundingCommand, GroundingResult],
    executed: Sequence[GroundingResult],
) -> tuple[GroundingResult, ...]:
    """The pass's results in the plan's own order: the CI-backed results
    stand where their commands sit, and the executed results -- which
    `scoped_results` produced over exactly the non-backed commands, in
    order -- fill the rest. The executed sequence must name every
    non-backed command exactly once; the merge zips the two orders."""
    executed_iter = iter(executed)
    return tuple(
        backed[command] if command in backed else next(executed_iter)
        for command in commands
    )


@dataclass(frozen=True)
class _Runner:
    """A command prefix that runs the command after it: the flags of its own
    it takes, alone and with a value, and whether it prepares an environment
    first."""

    flags: frozenset[str] = frozenset()
    valued: frozenset[str] = frozenset()
    own_environment: bool = True


# The prefixes a check is commonly run through, by their first two words. A
# flag that is not listed leaves the command unrecognised: the word after it
# could be the flag's value as well as the check.
_RUNNERS: Mapping[str, _Runner] = {
    "uv run": _Runner(
        frozenset(
            {
                "--frozen", "--locked", "--no-sync", "--isolated", "--active",
                "--exact", "--offline", "--no-project", "--dev", "--no-dev",
                "--only-dev", "--all-extras", "--all-groups", "-q", "--quiet",
                "-v", "--verbose",
            }
        ),
        frozenset(
            {
                "--with", "--with-editable", "--with-requirements", "--extra",
                "--group", "--only-group", "--no-group", "-p", "--python",
                "--package", "--project", "--directory", "--env-file",
            }
        ),
    ),
    "poetry run": _Runner(),
    "pipenv run": _Runner(),
    "hatch run": _Runner(),
    "bundle exec": _Runner(),
    "coverage run": _Runner(
        frozenset(
            {
                "--branch", "-a", "--append", "-p", "--parallel-mode",
                "-L", "--pylib", "--timid",
            }
        ),
        frozenset(
            {
                "--source", "--source-pkgs", "--include", "--omit", "--rcfile",
                "--data-file", "--context", "--concurrency",
            }
        ),
        own_environment=False,
    ),
}  # fmt: skip
_ASSIGNMENTS = re.compile(
    r"""(?:[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|[^\s"'])*\s+)+"""
)
_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")


def _unwrapped(segment: str) -> tuple[list[str], bool, int]:
    """The segment's words from the command itself on, past any leading
    `NAME=value` words and runner prefixes (`_RUNNERS`), whether one of
    those prefixes prepares its own environment, and where in the segment the
    command starts. No words when a prefix carries a flag this table does not
    know."""
    assigned = _ASSIGNMENTS.match(segment, len(segment) - len(segment.lstrip()))
    words = list(re.finditer(r"\S+", segment))
    if assigned:
        words = [word for word in words if word.start() >= assigned.end()]
    tokens = [word.group() for word in words]
    start = words[0].start() if words else 0
    own = False
    while (runner := _RUNNERS.get(" ".join(tokens[:2]))) is not None:
        hatch = tokens[0] == "hatch"
        own = own or runner.own_environment
        tokens = tokens[2:]
        module = False
        while tokens and tokens[0].startswith("-"):
            flag, has_value, _value = tokens[0].partition("=")
            if flag == "--":
                tokens = tokens[1:]
                break
            if flag in ("-m", "--module") and not has_value:
                tokens = tokens[1:]
                module = True
                break
            if flag in runner.valued:
                tokens = tokens[1 if has_value else 2 :]
            elif flag in runner.flags and not has_value:
                tokens = tokens[1:]
            else:
                return [], own, start
        start = words[-len(tokens)].start() if tokens else len(segment)
        if module:
            return ["python", "-m", *tokens], own, start
        if hatch and tokens:
            # `hatch run test:pytest` names the environment first.
            env, colon, tool = tokens[0].rpartition(":")
            tokens = [tool, *tokens[1:]]
            start += len(env + colon)
    return tokens, own, start


def _classify(line: str) -> tuple[str, str] | None:
    """The `(family, tool)` the command segment's first check tool names,
    or None when it names none the pass runs. An installing, fetching or
    state-changing segment is never classified; a package manager's
    `test`/`run <script>` classifies by the script's name; a `make`
    target classifies by its target's name; a `cargo test` or `go test`
    subcommand is the check its workflow runs. A runner prefix or an
    assignment before the command is looked past (`_unwrapped`)."""
    tokens, _own, _start = _unwrapped(line)
    if not tokens:
        return None
    head = tokens[0]
    if head in ("cargo", "go"):
        if len(tokens) > 1 and tokens[1] == "test":
            return "test", head
        return None
    if head in ("npm", "npx", "yarn", "pnpm"):
        return _script_family(tokens)
    if head == "make":
        target = tokens[1] if len(tokens) > 1 else ""
        for family in FAMILIES:
            if _name_declares(target, family):
                return family, "make"
        return None
    if _PYTHON.fullmatch(head):
        module = tokens[2] if len(tokens) >= 3 and tokens[1] == "-m" else ""
        matched = _FAMILY_OF.get(module) if module else None
        return (matched, module) if matched is not None else None
    if head in _STATE_CHANGING:
        return None
    matched = _FAMILY_OF.get(head)
    return (matched, head) if matched is not None else None


def _script_family(tokens: list[str]) -> tuple[str, str] | None:
    """`npm test` / `npm run lint` / `npx markdownlint-cli2`: the script's
    or tool's name classifies, since the documented entry point is what a
    human would run and the pass runs it under the repo's own config. The
    script name matches through `_name_declares`'s delimited stem, so
    `npm run attest` and `make latest` name no check the pass runs. An
    `npx` package is the tool itself, or its command-line package
    (`markdownlint-cli2`): `typedoc` is not `ty`."""
    if len(tokens) < 2:
        return None
    if tokens[0] == "npx":
        package = tokens[1][:1] + tokens[1][1:].partition("@")[0]
        family = _FAMILY_OF.get(re.sub(r"-cli2?$", "", package))
        return (family, tokens[1]) if family else None
    script = tokens[1] if tokens[1] != "run" else (tokens[2] if len(tokens) > 2 else "")
    for family in FAMILIES:
        if _name_declares(script, family):
            return family, tokens[0]
    return None


def _name_declares(name: str, family: str) -> bool:
    """Whether a script or make target's name declares the family: its
    FIRST delimited part starts with the family and the rest of that
    part is a known connector suffix -- `typecheck` (check), `tests`
    (s), `test_unit` (the `test` part itself), `test:unit` and
    `type-check` all declare, while a family name buried inside another
    word (`attest`, `latest`) or after a first part that names something
    else (`testdata`, `build:types`, `install-test-deps`) does not --
    each of those runs a generator or an installer, not a check."""
    parts = re.split(r"[:_\-./]", name)
    if not parts or not parts[0].startswith(family):
        return False
    return parts[0][len(family) :] in ("", "s", "ing", "check", "checker", "er")


# Heads whose words name a tool without running it: they print, fetch, look
# for it or handle its files.
_ONLY_NAMES = frozenset(
    {
        "pip", "pip3", "apt", "apt-get", "brew", "curl", "wget", "git",
        "cd", "echo", "printf", "export", "sleep",
        "which", "type", "test", "[", "[[",
        "mkdir", "rm", "cp", "mv", "ln", "touch", "chmod", "cat", "ls", "grep",
    }
)  # fmt: skip


def _named_unrecognised(segment: str) -> tuple[str, str] | None:
    """The `(family, tool)` an unclassified segment names as a word of its
    own, unless it only prints, looks for, fetches or installs it."""
    words = [word.strip("\"'`()").rpartition("/")[2] for word in segment.split()]
    while words and words[0] in (*_CONTROL_PREFIXES, *_CONTROL_OPENERS, "elif"):
        words = words[1:]
    if (
        not words
        or words[0] in _ONLY_NAMES
        or words[:2] in (["command", "-v"], ["command", "-V"])
        or not {"install", "add"}.isdisjoint(words)
        or _provisions(segment)
    ):
        return None
    return next(
        ((_FAMILY_OF[word], word) for word in words if word in _FAMILY_OF), None
    )


def grounding_plan(contents: Mapping[str, bytes]) -> GroundingPlan:
    """The repo's declared lint/type/test commands, parsed from its CI
    workflows over the tree the caller holds (the review's merge-base
    tree: the revision the review is anchored to). Every workflow file's
    `run:` steps are read as shell lines -- backslash and operator
    continuations joined first, then each line's `&&`/`||`/`;` segments
    classified, so a `cd package && pytest` step classifies by the check
    it chains to and runs whole -- with the step's working directory and
    `env`, its job's and workflow's included, and what earlier lines of the
    step changed of them (`_Carried`) carried into the command that runs.
    Identical commands across
    jobs run once, the first occurrence's. A file that does not parse as
    YAML -- or whose shape the parser cannot read -- is named in the plan,
    not silently skipped, and so is every distinct command past the
    command cap."""
    commands: list[GroundingCommand] = []
    dropped: list[GroundingCommand] = []
    unreproducible: list[GroundingCommand] = []
    seen: set[str] = set()
    unparseable: list[str] = []
    unrecognised: dict[tuple[str, str], None] = {}
    workflows = sorted(
        path
        for path in contents
        if path.startswith(_WORKFLOW_DIR) and path.endswith(_WORKFLOW_SUFFIXES)
    )
    for path in workflows:
        for command in _workflow_commands(
            contents[path], path, unparseable, unrecognised
        ):
            if command.command in seen:
                continue
            seen.add(command.command)
            if command.unreproducible:
                unreproducible.append(command)
                continue
            if len(commands) >= GROUNDING_MAX_COMMANDS:
                dropped.append(command)
                continue
            commands.append(command)
    return GroundingPlan(
        tuple(commands),
        tuple(unparseable),
        tuple(dropped),
        tuple(unreproducible),
        tuple(unrecognised),
    )


class _WorkflowLoader(yaml.SafeLoader):
    """`yaml.SafeLoader` as GitHub reads a workflow. It has no date type,
    and PyYAML raises on a value that only looks like one, such as
    `2024-02-30` (issue #1535). `yes` and `on` are plain words, and a number
    keeps its own text, since a step's `env` exports that text (#1534)."""

    yaml_implicit_resolvers = {  # noqa: RUF012 -- PyYAML's own class attribute
        first: [
            (tag, pattern)
            for tag, pattern in resolvers
            if tag not in ("tag:yaml.org,2002:timestamp", "tag:yaml.org,2002:bool")
        ]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def number_text(self, node: yaml.ScalarNode) -> str:
        read = self.construct_yaml_float
        if node.tag == "tag:yaml.org,2002:int":
            read = self.construct_yaml_int
        read(node)  # raises on a number that is none
        return str(node.value)


_WorkflowLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile("^(?i:true|false)$"), list("tTfF")
)
for _number in ("tag:yaml.org,2002:int", "tag:yaml.org,2002:float"):
    _WorkflowLoader.add_constructor(_number, _WorkflowLoader.number_text)


def _workflow_commands(
    data: bytes,
    path: str,
    unparseable: list[str],
    unrecognised: dict[tuple[str, str], None],
) -> list[GroundingCommand]:
    """One workflow file's declared checks, in file order: each `run:`
    step's shell lines, joined across continuations, classified by
    segment, and prefixed with the step's own `working-directory` and
    `env` so the command that runs is the one the step declares. A line
    whose chain mixes a provisioning segment with its check -- `pip
    install x && pytest` -- carries `unreproducible`: the sandbox's
    deny-all egress fails the provisioning the chain would run first, and
    the pass will not report that failure as the check's own. A command
    whose step or job swallows its failure -- a `continue-on-error`, a
    trailing `|| true` or `|| :`, an explicit `set +e` -- carries
    `failure_swallowed`: the job can end green over this command's red
    exit, so the job's conclusion is no evidence for it and the command
    reruns in the runner. A line with no check the parse knows, that still
    names a check tool, adds it to `unrecognised`."""
    try:
        parsed = yaml.load(data.decode("utf-8"), _WorkflowLoader)
    except Exception:  # noqa: BLE001 -- PyYAML raises more than YAMLError
        unparseable.append(path)
        return []
    if not isinstance(parsed, dict):
        unparseable.append(path)
        return []
    jobs = parsed.get("jobs")
    if jobs is None:
        return []
    if not isinstance(jobs, dict):
        unparseable.append(path)
        return []
    # The display name the workflow's runs are listed under in the CI
    # evidence: the workflow's own `name:` when it names one, else the
    # file path -- the same figure GitHub lists an unnamed workflow's
    # runs under. A mismatch here only costs the CI-backed result: the
    # lookup finds no job and the command runs in the runner as before.
    workflow_name = parsed.get("name")
    workflow_name = workflow_name if isinstance(workflow_name, str) else path
    # The shell a step runs under resolves step, then the job's
    # `defaults.run.shell`, then the workflow's -- the pipeline rule reads
    # the effective shell, and an override the parse cannot know marks
    # the step.
    workflow_shell = _run_default(parsed, "shell")
    commands: list[GroundingCommand] = []
    for job_id, job in jobs.items():
        if not isinstance(job, dict):
            continue
        job_name = job.get("name")
        ci_job = (
            f"{workflow_name} / {job_name if isinstance(job_name, str) else job_id}"
        )
        # The checkout rule is the job's own: the job must provably check
        # out the ref that triggered the run -- some `actions/checkout`
        # step present and none pinning its own `ref` or `repository` --
        # else the job's green conclusion may describe a tree that is not
        # the reviewed head.
        checkout_unproven = not _checkout_tests_the_trigger(job)
        job_shell = _run_default(job, "shell")
        # A job whose own `continue-on-error` swallows its steps'
        # failures ends green over a red command, so its green conclusion
        # is no command's exit. An unreadable value -- an expression the
        # runner would fill in -- reads as swallowing: fail closed.
        job_swallows = _swallows_failure(job.get("continue-on-error"))
        steps = job.get("steps")
        if not isinstance(steps, list):
            continue
        for step in steps:
            if not isinstance(step, dict) or not isinstance(step.get("run"), str):
                continue
            step_swallows = job_swallows or _swallows_failure(
                step.get("continue-on-error")
            )
            # A step-level `if:` can skip the step -- the job ends green
            # over a command that never ran at the head -- so its commands
            # are no evidence, whatever the condition reads, except
            # `always()` and `success()`, which cannot skip it. A job-level
            # `if:` needs no rule: a skipped job concludes `skipped`,
            # which backs nothing.
            step_skipped = "if" in step and not _if_cannot_skip(step["if"])
            # The shell decides whether a pipeline's exit is the check's:
            # GitHub's `shell: bash` sets pipefail, the default shell does
            # not, an explicit `set -o pipefail` in the run text does, and
            # any other override's semantics the parse cannot know -- the
            # fail-closed reading marks it.
            shell = (
                step.get("shell") or job_shell or workflow_shell
                if isinstance(step.get("shell"), str) or step.get("shell") is None
                else step.get("shell")
            )
            run_text = step["run"]
            # Pipefail is a state along the run text: it counts for a
            # pipeline only when set on an earlier line (the step's own
            # `shell: bash` sets it from the first line).
            pipefail_on = shell == "bash"
            # `sh` runs as `sh -e {0}`: errexit on, no pipefail -- the
            # default shell's semantics, so it needs no mark.
            shell_marked = shell is not None and shell not in ("bash", "sh")
            carried = _Carried(_step_prefix(parsed, job, step))
            # Shell control flow (`if`/`for`/`while`/`until`/`case`/
            # `select`) around a check can end the step green without the
            # check having run, so a command on a line inside one is
            # marked. The depth is the openers minus the closers
            # (`fi`/`done`/`esac`) leading a segment, so a one-line block
            # balances itself.
            control_depth = 0
            for line in _joined_lines(run_text):
                in_control = control_depth > 0
                control_depth = max(0, control_depth + _control_depth_delta(line))
                # The set-segments of a line govern the lines AFTER it, so
                # the state updates before the line's own commands are
                # classified -- a `set -o pipefail` above a pipeline makes
                # the pipeline backable, one below it does not. A set to
                # the right of a check on the same line is chained
                # behind a `;`, `&&` or `||` after the check, which marks
                # it; a set joined to the check by `|` is a subshell's
                # and counts for nothing.
                pipefail_on = _pipefail_after(pipefail_on, line)
                chain = _CHAIN_SPLIT.split(line)
                segments = chain[0::2]
                separators = chain[1::2]
                before, carried = carried, carried.after(line, in_control)
                classified = next(
                    (
                        (index, found)
                        for index, segment in enumerate(segments)
                        if (found := _classify(segment))
                    ),
                    None,
                )
                if classified is None:
                    for segment in segments:
                        if (named := _named_unrecognised(segment)) is not None:
                            unrecognised.setdefault(named)
                    continue
                classified_index, (family, tool) = classified
                provisions = any(
                    _provisions(segment) for segment in segments if segment.split()
                )
                # A GitHub Actions expression (`${{ ... }}`) is filled in
                # by the Actions runner before the step ever runs; the
                # sandbox has no such fill-in, so the command's shell
                # would receive the literal brace text. The pass cannot
                # reproduce it, so it names the command instead of
                # running the literal as if it were the check. The step's
                # own prefix (a `working-directory`, an `env` map) is part
                # of the command text and carries the same literal -- the
                # anchors' `tests/` step exports
                # `CI_EVENT_NAME='${{ github.event_name }}'`, which a
                # run-line-only check ran as a live command and reported
                # as a real exit 1.
                # So does an earlier line of the step that changed the
                # directory or the environment in a way the parse cannot
                # carry over (#1534).
                unreproducible = provisions or (
                    before.unknown or "${{" in before.prefix + line
                )
                # The construct rule, not a literal list: a `||` after the
                # classified segment runs whatever arm the check's failure
                # would take, a `;`-chained later segment makes the step's
                # exit that segment's, and a pipeline's exit is its last
                # command's unless pipefail is on -- each leaves the job's
                # green conclusion saying nothing about this command's own
                # exit.
                later = separators[classified_index:]
                # The continuation rule is total over the list operators:
                # bash's errexit does not exit on a non-final left-side
                # failure (`check && next` with a red check runs `next`
                # and ends green), so a check with any `&&`, `||` or `;`
                # after it in its line is not proven to fail the step. A
                # pipeline's own `|` is not on this list -- its exit is
                # the last command's, adjudicated by the pipefail state.
                chained = any(separator in ("&&", "||", ";") for separator in later)
                # Only a pipe at or after the classified segment makes
                # its exit a pipeline's: the pipe joining it to the
                # segment before it, or one in `later`. A pipe earlier in
                # a `;` chain ends before the check starts.
                piped = any(separator == "|" for separator in later) or (
                    classified_index > 0 and separators[classified_index - 1] == "|"
                )
                failure_swallowed = (
                    step_swallows
                    or in_control
                    or chained
                    or (piped and not pipefail_on)
                    or _disables_errexit(run_text)
                )
                commands.append(
                    GroundingCommand(
                        family,
                        before.prefix + line,
                        tool,
                        path,
                        unreproducible=unreproducible,
                        ci_job=ci_job,
                        failure_swallowed=failure_swallowed,
                        step_skipped=step_skipped or shell_marked,
                        checkout_unproven=checkout_unproven,
                        own_environment=any(
                            _unwrapped(segment)[1] for segment in segments
                        ),
                    )
                )
    return commands


_CONTROL_OPENERS = ("if", "for", "while", "until", "case", "select")
_CONTROL_CLOSERS = ("fi", "done", "esac")


def _segment_head(segment: str) -> str:
    """The first word of a shell segment, or an empty string."""
    words = segment.split()
    return words[0] if words else ""


_CONTROL_PREFIXES = ("then", "do", "else", "time", "!")
"""Words that may lead a segment before its real head: `then if b`,
`else if c`, `do while d`, `time if e` (round-1 review of #1092 follow-up:
an opener after one of them was missed, so a later `fi` cancelled the
outer opener and a check still inside the outer block went unmarked)."""


def _control_depth_delta(line: str) -> int:
    """The change in control-flow depth a run line makes: one per
    `;`/`&&`/`||`/`|`-separated segment leading with an opener (after any
    `then`/`do`/`else`/`time`/`!` prefix), minus one per segment leading
    with a closer."""
    delta = 0
    for segment in _CHAIN_SPLIT.split(line)[0::2]:
        words = segment.split()
        while words and words[0] in _CONTROL_PREFIXES:
            words = words[1:]
        head = words[0] if words else ""
        if head in _CONTROL_OPENERS:
            delta += 1
        elif head in _CONTROL_CLOSERS:
            delta -= 1
    return delta


def _if_cannot_skip(value: object) -> bool:
    """Whether a step's `if:` value is one that cannot skip the step:
    `always()` or `success()`, bare or wrapped in `${{ }}`. `always()`
    runs the step whatever came before; `success()` skips it only after
    an earlier failure, which leaves the job red. Anything else,
    including a non-string, can skip it."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    return text.lower() in ("always()", "success()")


_ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# A word the shell takes as it stands: nothing in it is expanded.
_PLAIN = r"""(?:[\w./:=,@%+-]|'[^']*'|"[^"$`\\]*")"""
# The lines whose change is written in front of the step's later commands:
# `cd DIR`, `cd DIR || exit N` and `export NAME=VALUE`, alone on their line.
_PLAIN_CHANGE = re.compile(
    rf"(cd\s+(?!['\"]?[/~-]){_PLAIN}+)(?:\s*\|\|\s*exit(?:\s+\d+)?)?\s*;?"
    rf"|(export(?:\s+{_ENV_NAME.pattern}={_PLAIN}*)+)\s*;?"
)
# Any other way to change the directory or the environment, wherever a
# command can start, with the variable's name where it is an assignment.
_CHANGE = re.compile(
    r"(?:^|[;&|(){]|!\s|\b(?:if|elif|while|until|then|do|else|time)\s)\s*"
    rf"(?:(?:cd|pushd|popd|export|unset)(?![^\s;&|)])|({_ENV_NAME.pattern}\+?=))"
)
_CLOSED_SUBSHELL = re.compile(r"\([^()'\"\\]*\)")


@dataclass(frozen=True)
class _Carried:
    """What a `run:` block's directory, `env` and lines so far have done to
    the shell the next line runs in: the block is one shell, and each check
    runs in a shell of its own. Only a `_PLAIN_CHANGE` at the top level is
    carried. After any other change the shell is `unknown`: a check rerun in
    the wrong place is worse than one that is named. `nested` once a line
    left something open (a quote, a heredoc, a subshell, a function's body):
    whether a later change is run, and in which shell, is then not known."""

    prefix: str = ""
    unknown: bool = False
    nested: bool = False

    def after(self, line: str, in_control: bool) -> _Carried:
        nested = (
            self.nested
            or "<<" in line
            or _tokens(line) is None
            or any(line.count(a) != line.count(b) for a, b in ("()", "{}"))
        )
        plain = _PLAIN_CHANGE.fullmatch(line)
        if plain and not nested and not in_control:
            change = plain[1] or plain[2]
            return replace(self, prefix=f"{self.prefix}{change} && ")
        changed = any(
            # An assignment changes only a variable that is exported.
            match[1] is None or match[1].replace("+", "") in self.prefix
            for match in _CHANGE.finditer(_CLOSED_SUBSHELL.sub("", line))
        )
        return replace(self, unknown=self.unknown or changed, nested=nested)


def _run_default(mapping: Mapping[str, object], name: str) -> str | None:
    """A mapping's `defaults.run.<name>` when it is a string -- the
    workflow's or a job's own default for its steps."""
    defaults = mapping.get("defaults")
    if not isinstance(defaults, Mapping):
        return None
    run = defaults.get("run")
    if not isinstance(run, Mapping):
        return None
    value = run.get(name)
    return value if isinstance(value, str) else None


def _pipefail_after(pipefail_on: bool, line: str) -> bool:
    """The pipefail state after one run line: the line's own `set -o
    pipefail` / `set +o pipefail` segments, the last one winning, else
    the state it inherited. A `set` that is an element of a pipeline
    (joined to a neighbour by `|`) runs in a subshell and counts for
    nothing."""
    parts = _CHAIN_SPLIT.split(line)
    for index in range(0, len(parts), 2):
        # A pipeline element runs in a subshell, so a `set` joined to its
        # neighbour by `|` sets nothing for the line.
        if (index > 0 and parts[index - 1] == "|") or (
            index + 1 < len(parts) and parts[index + 1] == "|"
        ):
            continue
        segment = parts[index]
        stripped = segment.strip().rstrip(";").strip() if segment else ""
        if stripped == "set -o pipefail":
            pipefail_on = True
        elif stripped == "set +o pipefail":
            pipefail_on = False
    return pipefail_on


def _checkout_tests_the_trigger(job: Mapping[str, object]) -> bool:
    """Whether the JOB provably checks out the ref that triggered the
    run: some `actions/checkout` step must exist, and none of them may
    pin its own `ref` or `repository` -- a checkout without an explicit
    ref uses the triggering ref, and anything else could test a
    different tree, whose green conclusion says nothing about the
    reviewed head."""
    steps = job.get("steps")
    if not isinstance(steps, list):
        return False
    found_checkout = False
    for step in steps:
        if not isinstance(step, dict):
            continue
        uses = step.get("uses")
        if isinstance(uses, str) and "actions/checkout" in uses:
            found_checkout = True
            with_block = step.get("with")
            if isinstance(with_block, dict) and (
                "ref" in with_block or "repository" in with_block
            ):
                return False
    return found_checkout


def _swallows_failure(value: object) -> bool:
    """Whether a `continue-on-error` value swallows the step's or job's
    failure: a true-ish literal does, an explicit false does not, and
    anything the runner would have to fill in -- an expression -- reads
    as swallowing, the fail-closed reading of a value the parse cannot
    evaluate."""
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() != "false"
    return True


def _disables_errexit(run_text: str) -> bool:
    """Whether the step's run text turns the shell's errexit off -- a
    `set +e` or `set +o errexit` segment, bare or chained -- so any
    failure inside the step still ends the step green. The step's
    commands rerun in the runner, where each command's own exit is read
    directly."""
    for line in run_text.split("\n"):
        for segment in _CHAIN_SPLIT.split(line):
            if segment and segment.strip().rstrip(";").strip() in (
                "set +e",
                "set +o errexit",
            ):
                return True
    return False


def _step_prefix(
    workflow: Mapping[str, object],
    job: Mapping[str, object],
    step: Mapping[str, object],
) -> str:
    """The step's environment as a shell prefix: its `working-directory`,
    or the job's or the workflow's default for it, becomes the `cd` the
    step's runner would have run, and the three `env` maps, the step's
    winning, become the exports its runner would have set, so the command
    text in the evidence is the command that actually ran. Values are
    shell-quoted as data. A GitHub expression in the step's own values stays
    in the text, which names the command as not reproducible; one in the
    job's or the workflow's `env` may have nothing to do with the command, so
    that name is left out."""
    parts: list[str] = []
    directory = step.get("working-directory")
    if not (isinstance(directory, str) and directory.strip()):
        directory = _run_default(job, "working-directory") or _run_default(
            workflow, "working-directory"
        )
    if directory and directory.strip():
        parts.append(f"cd {shlex.quote(directory)} && ")
    env: dict[str, str] = {}
    for level in (workflow, job, step):
        given = level.get("env")
        for key, value in given.items() if isinstance(given, Mapping) else ():
            text = _scalar_text(value)
            if text is None or not _ENV_NAME.fullmatch(str(key)):
                continue
            env.pop(key, None)
            if level is step or "${{" not in text:
                env[key] = text
    if env:
        exports = " ".join(f"{key}={shlex.quote(text)}" for key, text in env.items())
        parts.append(f"export {exports}; ")
    return "".join(parts)


def _scalar_text(value: object) -> str | None:
    """A workflow scalar as the text GitHub sets a variable to; None for a
    list or a map, which it refuses."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else None


_SEGMENT_SPLIT = re.compile(r"&&|\|\||;")
# The chain split keeps the operators: the swallow rule reads the
# operators AFTER the classified segment (`||` and `;` mask the check's
# own exit) and the pipelines (`|`, whose exit is the last command's
# without pipefail).
_CHAIN_SPLIT = re.compile(r"(\|\||&&|;|\|)")

# The heads whose segment installs, fetches or escalates: a chain mixing
# one of these with a check is a sequence the sandbox cannot reproduce
# (deny-all egress fails the install or fetch first), so the check is
# named unreproducible instead of run. Tool heads that run offline --
# `git`, a plain `python3 script.py`, a package manager's check verbs --
# are not here: a chain of those and a check runs whole.
_PROVISIONING_HEADS = frozenset(
    {"pip", "pip3", "apt", "apt-get", "brew", "curl", "wget", "docker", "sudo"}
)  # fmt: skip
_INSTALL_SUBCOMMANDS = frozenset(
    {"install", "ci", "add", "i", "update", "upgrade", "fetch", "pull", "link"}
)
# The git verbs that reach the network -- a fetch, a clone, a pull, a
# submodule update, an LFS fetch -- versus the read-only plumbing a
# check chain may legitimately run offline (`git diff --exit-code`).
_GIT_FETCH_VERBS = frozenset(
    {"clone", "fetch", "pull", "lfs", "submodule", "remote", "push"}
)


def _provisions(segment: str) -> bool:
    """Whether one shell segment of a chain installs or fetches: its head
    -- behind any assignment or runner prefix (`_unwrapped`) --
    names a provisioning tool, the segment itself classifies as no
    check, and the verb is one that reaches the network or the system --
    a package manager's install-like subcommand, a bare installer, or a
    `python -m pip`. A check-shaped segment (`python3 -m pytest`, `npm
    test`, `npm run typecheck`) is never provisioning, whatever its
    head."""
    tokens, _own, _start = _unwrapped(segment)
    if not tokens or _classify(segment) is not None:
        return False
    head = tokens[0]
    if head in _PROVISIONING_HEADS:
        return True
    if head in ("npm", "pnpm"):
        return len(tokens) == 1 or tokens[1] in _INSTALL_SUBCOMMANDS
    if head == "yarn":
        # A bare `yarn` IS the install (the no-argument default), and so
        # is `yarn install`.
        return len(tokens) == 1 or tokens[1] in _INSTALL_SUBCOMMANDS | {"install"}
    if _PYTHON.fullmatch(head):
        return tokens[1:3] == ["-m", "pip"]
    if head == "git":
        return len(tokens) > 1 and tokens[1] in _GIT_FETCH_VERBS
    if head == "go":
        return len(tokens) > 1 and tokens[1] in ("get", "install", "download")
    if head == "cargo":
        return len(tokens) > 1 and tokens[1] in ("install", "add", "fetch")
    return False


def _joined_lines(run: str) -> list[str]:
    """The run step's shell lines with continuations joined: a line
    ending in a backslash, `&&`, `||` or `|` waits for its continuation,
    so a wrapped `ruff check \\` + `--select X` classifies and runs as
    the one command its shell would have run. Comment and blank lines
    never break a pending continuation."""
    out: list[str] = []
    pending = ""
    for raw in run.split("\n"):
        stripped = raw.strip()
        if pending:
            if not stripped or stripped.startswith("#"):
                continue
            line = f"{pending} {stripped}"
        else:
            line = stripped
        pending = ""
        if not line or line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending = line[:-1].rstrip()
            continue
        if line.endswith(("&&", "||", "|")):
            pending = line
            continue
        out.append(line)
    if pending:
        out.append(pending)
    return out


# ---------------------------------------- scoping to what is under review


@dataclass(frozen=True)
class ScopedCommand:
    """One declared check as the pass will run it: the command -- rewritten
    to the changed files when its tool's own CLI takes them in the
    whole-tree form -- and the scope that gives. `scope` is None when no
    changed file is of the types the tool covers, with the `note` that
    says so: the command is named as not run instead of run over
    nothing. A TREE scope with a `note` is the bound fallback: the
    command runs over the tree as written and the note names why the
    changed files were not handed to it."""

    command: GroundingCommand
    scope: Scope | None
    note: str = ""


def scope_commands(
    commands: Sequence[GroundingCommand],
    changed: frozenset[str] | set[str],
    exists: Callable[[str], bool] = lambda path: True,
) -> tuple[ScopedCommand, ...]:
    """Each declared command scoped to what is under review where the
    tool's own CLI takes the file list (skill step 2: scope each run
    through the tool's own scope mechanism, and record which it was), in
    workflow order: a tabled whole-tree form is rewritten to the changed
    files of the types the tool covers, a tabled tool with no changed
    file of those types is named as not run, and every other command runs
    exactly as its workflow writes it. `exists` says which changed paths
    exist where the commands run -- the head checkout -- and a path it
    rejects is dropped from the rewrite, since the diff's changed paths
    include deletions (a deletion's path is its old path) and a deleted
    path handed to the tool is an I/O error, not the change's lint."""
    return tuple(_scoped(command, changed, exists) for command in commands)


def scoped_results(
    commands: Sequence[GroundingCommand],
    changed: frozenset[str] | set[str],
    run: Callable[[Sequence[GroundingCommand]], tuple[GroundingResult, ...]],
    exists: Callable[[str], bool] = lambda path: True,
) -> tuple[GroundingResult, ...]:
    """The declared commands scoped to the changed files and run through
    `run` in one batch -- the pass's wall budget and shared memo are the
    runner's business and unchanged by scoping -- every result carried
    back in workflow order, a command with nothing to check as the named
    not-run result the block and the coverage lines render. `exists` says
    which changed paths exist where the commands run; see
    `scope_commands`."""
    scoped = scope_commands(commands, changed, exists)
    runnable = [
        scoped_command.command
        for scoped_command in scoped
        if scoped_command.scope is not None
    ]
    executed = iter(run(runnable)) if runnable else iter(())
    results: list[GroundingResult] = []
    for scoped_command in scoped:
        if scoped_command.scope is None:
            results.append(
                GroundingResult(scoped_command.command, note=scoped_command.note)
            )
        elif scoped_command.note:
            executed_result = next(executed)
            # The fallback's note names why the changed files were not
            # handed over; a run the pass never executed has its own
            # reason -- the budget, a lost runner -- and that reason is
            # the one the gap carries, the fallback's reading as the
            # command having run over the tree when it ran nowhere.
            results.append(
                replace(executed_result, note=scoped_command.note)
                if executed_result.ran
                else executed_result
            )
        else:
            results.append(next(executed))
    return tuple(results)


def _scoped(
    command: GroundingCommand,
    changed: frozenset[str] | set[str],
    exists: Callable[[str], bool],
) -> ScopedCommand:
    """One command's scoping: the segment a scoping table names is
    rewritten to the changed files of the types that segment's tool
    covers -- only the files that exist where the commands run,
    relativized to the directory the segment runs from (a
    `working-directory:` step's `cd` prefix) and dropped when they sit
    outside it -- and, for a tool whose CLI checks command-line files
    over its own exclude config, carrying the flag that keeps the repo's
    exclusions the authority. The whole command runs as written when no
    segment is one; a tabled tool with no changed file of its types to
    check is named as not run, unless the line holds another check, and then
    it runs whole; and a file list too long for the exec
    request falls back to the tree run, named. A segment that does not
    tokenize (unbalanced quoting the shell would also reject) leaves the
    whole command unscoped."""
    parts = _segment_parts(command.command)
    found = _scoping_segment(parts)
    if found is None:
        return ScopedCommand(command, Scope.TREE)
    index, start, tool, cwd = found
    files = sorted(
        path[len(cwd) :]
        for path in changed
        if exists(path)
        and (not cwd or path.startswith(cwd))
        and _suffix(path) in _TOOL_TYPES.get(tool, frozenset())
    )
    others = (part for i, part in enumerate(parts) if i % 2 == 0 and i != index)
    if not files and any(_classify(part) is not None for part in others):
        # Skipping the line would skip the other check with it.
        return ScopedCommand(command, Scope.TREE)
    if not files:
        types = ", ".join(sorted(_TOOL_TYPES.get(tool, frozenset())))
        return ScopedCommand(command, None, note=f"no changed {types} file to check")
    if len(shlex.join(files)) > SCOPED_LIST_BOUND_CHARS:
        return ScopedCommand(command, Scope.TREE, note=_LIST_BOUND_NOTE)
    segment = parts[index]
    tokens = _tokens(segment[start:])
    assert tokens is not None
    if any(set("$`*?[") & set(token) for token in tokens):
        # The shell fills these in, and the rewrite would quote them (#1534).
        return ScopedCommand(command, Scope.TREE)
    # A workflow that already writes the end-of-options separator keeps one:
    # the separator is stripped from the pre-file tokens and re-placed once,
    # ahead of the file list -- a second separator behind the flag would
    # make ruff read the flag itself as a path (an E902 reported as the
    # change's lint, with the repo's exclusions unenforced).
    rewritten = [token for token in tokens[:-1] if token != "--"]
    if tool in _FORCE_EXCLUDE_TOOLS and "--force-exclude" not in tokens:
        rewritten.append("--force-exclude")
    rewritten.append("--")
    rewritten.extend(files)
    trail = segment[len(segment.rstrip()) :]
    parts[index] = f"{segment[:start]}{shlex.join(rewritten)}{trail}"
    return ScopedCommand(
        replace(command, command="".join(parts), scope=Scope.CHANGED),
        Scope.CHANGED,
    )


def _scoping_segment(parts: list[str]) -> tuple[int, int, str, str] | None:
    """The segment of a captured segment split whose tokens are a tabled
    tool's whole-tree form, with where the tool's own command starts in it
    (behind an assignment or a runner prefix, which a rewrite keeps as it is),
    the tool and the repo-relative directory prefix the segment runs under --
    its own `cd` segments', the step's `working-directory` among them -- or
    None when no segment is one. A prefix that changes the directory itself
    (`uv run --directory`) leaves the segment as written. The
    tool is the segment's own, not the command's classified token: a chain
    can carry a scoping segment the command's first check tool does not
    name."""
    cwd = ""
    for index in range(0, len(parts), 2):
        tokens = _tokens(parts[index])
        if tokens is None:
            continue
        if len(tokens) == 2 and tokens[0] == "cd":
            joined = _join_cwd(cwd, tokens[1])
            if joined is None:
                return None
            cwd = joined
            continue
        _words, _own, start = _unwrapped(parts[index])
        tool = _scoped_form(_tokens(parts[index][start:]) or [])
        if tool is not None and "--directory" not in parts[index][:start]:
            return index, start, tool, cwd
    return None


def _join_cwd(cwd: str, target: str) -> str | None:
    """A `cd` target applied to the directory accumulated so far, so `cd
    pkg && cd sub` runs the later segments from `pkg/sub` -- not from
    `sub`, the last-target reading that drops every changed file the
    walk's directories hold. None when the target cannot be resolved to a
    repo-relative prefix at all: absolute (where the checkout sits on the
    runner's disk is unknown), a parent walk (`..`), or an unexpanded
    workflow expression or shell variable (`$`) -- the directory is
    unknown, not any prefix this pass could name."""
    if _unresolvable(target):
        return None
    return _dir_prefix(cwd + target) if cwd else _dir_prefix(target)


def _unresolvable(target: str) -> bool:
    """Whether a `cd` target names a directory the pass cannot resolve to
    a repo-relative prefix: an absolute path, a home-relative path (`~`),
    a parent walk, or an unexpanded workflow expression or shell variable.
    For these the honest answer is that the directory is unknown -- the
    command runs exactly as its workflow wrote it rather than being
    rewritten against a guessed directory, and no changed file is
    reported as missing from a directory nobody named."""
    return target.startswith(("/", "~")) or ".." in target.split("/") or "$" in target


def _cwd_of(line: str) -> str:
    """The repo-relative directory prefix the command's check segment runs
    under: the `cd` targets accumulated up to it -- the first segment the
    pass classifies as a check -- and never the `cd`s that come after it,
    which change the directory for what follows the check, not for the
    check's own output paths. A `cd` the pass cannot resolve leaves the
    directory unknown, and the marking falls back to root-relative paths
    alone. The tree-run marking reads it, because a tool run from a
    `working-directory:` step prints its hit paths relative to that
    directory."""
    cwd = ""
    for segment in _segment_parts(line)[::2]:
        tokens = _tokens(segment)
        if tokens is None:
            continue
        if len(tokens) == 2 and tokens[0] == "cd":
            joined = _join_cwd(cwd, tokens[1])
            if joined is None:
                return ""
            cwd = joined
            continue
        if _classify(segment) is not None:
            return cwd
    return cwd


def _dir_prefix(directory: str) -> str:
    """A `cd` target as a repo-relative prefix the changed paths are
    matched against: `.` is the root, `./pkg` and `pkg` are `pkg/`, and an
    absolute target is returned as it stands -- it prefix-matches none of
    the repo-relative changed paths, which is the honest answer, since the
    pass cannot know where the checkout sits on the runner's disk."""
    trimmed = directory
    while trimmed.startswith("./"):
        trimmed = trimmed[2:]
    if trimmed in ("", "."):
        return ""
    return trimmed.rstrip("/") + "/"


def _tokens(segment: str) -> list[str] | None:
    try:
        return shlex.split(segment)
    except ValueError:
        return None


def _scoped_form(tokens: list[str]) -> str | None:
    """The tool whose tabled whole-tree form the tokens are -- the tool
    head, behind an optional `python -m`, one of its tabled subcommand
    forms after it, and the tree path as the trailing argument -- or
    None. Any other shape (`ruff check . --fix`, a scope the workflow
    named itself) is the scope the repo chose and runs as written."""
    offset = 0
    if len(tokens) >= 3 and _PYTHON.fullmatch(tokens[0]) and tokens[1] == "-m":
        offset = 2
    head = tokens[offset] if offset < len(tokens) else ""
    forms = _SCOPING_FORMS.get(head)
    if forms is None:
        return None
    rest = tokens[offset + 1 :]
    for form in forms:
        if (
            len(rest) > len(form)
            and tuple(rest[: len(form)]) == form
            and rest[-1] == "."
        ):
            return head
    return None


_OPERATOR = re.compile(r"""\\.|'[^']*'|"(?:\\.|[^"\\])*"|(&&|\|\||;)""", re.DOTALL)


def _segment_parts(command: str) -> list[str]:
    """The command's segments with the chain operators between them kept, so
    `cd package && ruff check .` rejoins with its `&&`. An operator inside
    quotes is text: a step's `env` values are quoted into the command."""
    parts, at = [], 0
    for match in _OPERATOR.finditer(command):
        if match[1]:
            parts += [command[at : match.start()], match[1]]
            at = match.end()
    return [*parts, command[at:]]


# An output line shaped `path:line:` -- the linters' hit lists and the
# type checkers' diagnostics.
_CHANGED_HIT = re.compile(r"^(?P<path>\S+?):\d+:")


def _mark_changed(tail: str, changed: frozenset[str] | set[str], cwd: str) -> str:
    """A tree run's output lines shaped `path:line:` whose path the diff
    touches are marked, so a lens reading the tail can tell a hit on the
    change from the tree's pre-existing noise (skill step 2: filter the
    output to what the change touches rather than pretending the run was
    scoped). A run from a `working-directory:` step prints its paths
    relative to that directory, so the `cd` the command's own text
    carries is matched against too."""
    marked = []
    for line in tail.split("\n"):
        match = _CHANGED_HIT.match(line)
        hit = match and (
            match["path"] in changed or (cwd and cwd + match["path"] in changed)
        )
        marked.append(f"[changed] {line}" if hit else line)
    return "\n".join(marked)


def _orphan_sentence(mine: set[str], degenerate: bool) -> str:
    """The block's sentence for the orphan families this lens carries: the
    nearest-lens pass-along's wording, or -- when no selected lens owns any
    family and the tail goes to every lens the review selected -- the
    degenerate case's own words for that, so each block says what actually
    happened to the tail it carries."""
    one = len(mine) == 1
    names = sorted(mine)
    listing = names[0] if one else ", ".join(names[:-1]) + " and " + names[-1]
    if degenerate:
        return (
            f"The {listing} famil{'y has' if one else 'ies have'} no "
            "owning lens in this review's selection, and no selected lens "
            f"owns any family, so {'its' if one else 'their'} output tail"
            f"{' is' if one else 's are'} passed along to every lens "
            "selected for this review -- you -- and a hit in a family no "
            "selected lens owns never becomes a finding on its own "
            "authority."
        )
    return (
        f"The {listing} famil{'y has' if one else 'ies have'} no owning "
        "lens in this review's selection, so "
        f"{'its' if one else 'their'} output tail"
        f"{' is' if one else 's are'} passed along to the lens nearest "
        "it -- you -- and a hit in a family no selected lens owns never "
        "becomes a finding on its own authority."
    )


def _block_header(outcome: GroundingOutcome) -> list[str]:
    """The evidence block's own intro: what the pass ran and where, plus
    -- when any command's result came from the pull request's own CI --
    the sentence that says a marked command was not run again here and
    where its CI evidence sits."""
    lines = [
        "The controller ran the reviewed repo's declared CI tooling before",
        "this lens started: the lint, type and test commands the repo's own",
        "GitHub workflows run (parsed from the merge-base tree's",
        ".github/workflows run steps), each unmarked one in this runner's",
        "disposable copy of the head tree under the same sandbox every",
        "execution tool uses.",
        "A hit is evidence for the lens that owns its family -- confirm,",
        "contextualize or dismiss it; a clean run clears nothing.",
        "",
    ]
    if any(result.via for result in outcome.results):
        lines.extend(
            (
                "A command marked (in CI: ...) was not run again here: the",
                "pull request's own CI ran it at the reviewed head SHA and",
                "its job passed, so that run stands in the command's place;",
                "the job's record is in the CI evidence block.",
                "",
            )
        )
    return lines


def grounding_evidence(
    outcome: GroundingOutcome,
    *,
    lens: str,
    changed: frozenset[str] | set[str],
    nonce: str,
    selected: frozenset[str] | None = None,
) -> str:
    """The pass's results as one tool-evidence block for ONE lens: the
    lens that owns a family gets that family's output tails -- the
    skill's per-lens evidence bundle, the hits routed to the lens that
    owns them (step 3) -- and every other family's results show the
    command and exit only, with one sentence saying the owners received
    the output; for a command that ran clean, the coverage summary its
    own coverage config printed, when it printed one (the test family's
    evidence is the repo's own test runner plus its coverage config).
    `selected` is the review's selected lens names: a failing
    family none of them owns is the skill table's trailing note's case,
    and its tail is passed along to the selected lens nearest it -- the
    nearest family in the pass's own family order that a selected lens
    owns -- rather than dropped, the pass-along named in the block, so a
    tail that reaches no lens is never silently absent. `selected` of
    None -- the render's selection unknown, as in a direct single-lens
    call -- assumes the table's own lenses, the routing table being the
    only ownership the pass knows. A gap is named, never silent: an
    unparseable workflow, a command the budget never reached or whose
    run the per-command bound killed (a bound-killed run renders as not
    run, its printed tail no lens sees), a failed pass, and an empty
    inventory all say so -- under the block's cap too, which cuts the
    evidence body and keeps the gap lines whole whenever they fit."""
    if selected is None:
        selected = frozenset(
            owner for owners in FAMILY_LENSES.values() for owner in owners
        )
    owned = {family for family, lenses in FAMILY_LENSES.items() if lens in lenses}

    lines = _block_header(outcome)
    handed = {
        result.command.family
        for result in outcome.results
        if result.ran and result.exit != 0 and _tail(result.tail, result.stderr_tail)
    }
    orphan = {
        family
        for family in handed
        if not (FAMILY_LENSES.get(family, frozenset()) & selected)
    }
    if handed - orphan - owned:
        lines.append(
            "The output tails of the families you do not own went to the "
            "lenses that own them."
        )
        lines.append("")
    mine = {
        family
        for family, takers in _orphan_assignments(orphan, selected).items()
        if lens in takers
    }
    if mine:
        degenerate = not any(owners & selected for owners in FAMILY_LENSES.values())
        lines.append(_orphan_sentence(mine, degenerate))
        lines.append("")
    if outcome.failure:
        lines.append(f"The pass itself failed: {outcome.failure}")
    if not outcome.failure and outcome.plan.silent:
        lines.append(
            "The repo's workflows declare no lint, type or test command; "
            "the pass had nothing to run."
        )
    for family in FAMILIES:
        ran = [r for r in outcome.results if r.command.family == family and r.ran]
        if ran:
            lines.append(f"{family}:")
            lines.extend(
                _result_line(result, changed)
                if family in owned or family in (mine or ())
                else _exit_line(result)
                for result in ran
            )
    gap_start = len(lines)
    for result in outcome.results:
        if not result.ran:
            lines.append(
                f"{result.command.family}: {result.command.command} -- "
                f"not run ({result.note})"
            )
    fallback = [r for r in outcome.results if r.ran and r.note]
    if fallback:
        lines.append(
            "Commands whose changed-file list did not fit the command bound, "
            "run over the tree instead: "
            + "; ".join(result.command.command for result in fallback)
        )
    lines.extend(_plan_gaps(outcome.plan))
    text = "\n".join(lines)
    if len(text) > GROUNDING_EVIDENCE_CHARS:
        text = _under_cap(lines, gap_start)
    return "\n\n" + fence(UntrustedBlock("tool-evidence", RepoText(text)), nonce)


def _plan_gaps(plan: GroundingPlan) -> list[str]:
    """The evidence block's lines for what the plan holds but never ran."""
    lines: list[str] = []
    if plan.dropped:
        lines.append(
            f"Commands past the pass's {GROUNDING_MAX_COMMANDS}-command cap, "
            "not run: " + "; ".join(command.command for command in plan.dropped)
        )
    if plan.unreproducible:
        lines.append(
            "Checks the sandbox cannot reproduce (their chain provisions or "
            "fetches first, under deny-all egress, or their directory or "
            "environment comes from the CI run), not run: "
            + "; ".join(command.command for command in plan.unreproducible)
        )
    if plan.unrecognised:
        lines.append(
            "Tools a workflow line names in a form the pass does not know, "
            "not run: " + ", ".join(tool for _family, tool in plan.unrecognised)
        )
    if plan.unparseable:
        shown = ", ".join(plan.unparseable)
        lines.append(f"Workflow files that did not parse, so not read: {shown}")
    return lines


def _under_cap(lines: list[str], gap_start: int) -> str:
    """The block over the cap, cut where the gap rule says the cut goes:
    the named gap lines -- not run, tree-fallback, dropped, unreproducible,
    unparseable -- survive whole whenever they fit, the cap spends its
    room on the evidence body above them, and the marker sits between the
    cut evidence and the gap tail, the same cut-inside-the-tail shape
    `_bounded_table` applies to a coverage table. A gap tail that cannot
    fit whole under the cap even with no evidence above it falls back to
    the flat end cut -- no render can keep every gap line whole there, and
    the marker still names what the cut removed."""
    budget = GROUNDING_EVIDENCE_CHARS - TRUNCATION_MARKER_CHARS
    gap = "\n".join(lines[gap_start:])
    if gap and len(gap) + 1 <= budget:
        room = budget - len(gap) - 1
        return "\n".join(lines[:gap_start])[:room] + TRUNCATION_MARKER + gap
    return "\n".join(lines)[:budget] + TRUNCATION_MARKER


def _result_line(result: GroundingResult, changed: frozenset[str] | set[str]) -> str:
    assert result.exit is not None
    line = _exit_line(result)
    if result.exit == 0:
        summary = _coverage_summary(result.tail)
        if not summary:
            return line
        return (
            line
            + ", the coverage summary it printed:\n"
            + "\n".join(f"  {row}" for row in summary.split("\n"))
        )
    tail = _tail(result.tail, result.stderr_tail)
    if not tail:
        return line + " (no output captured)"
    label = "output tail"
    if result.command.scope is Scope.TREE:
        tail = _mark_changed(tail, changed, _cwd_of(result.command.command))
        label = "output tail (hits on changed paths marked [changed])"
    return line + f", {label}:\n" + "\n".join(f"  {item}" for item in tail.split("\n"))


_COVERAGE_HEADER = re.compile(r"^Name\s+.*\bStmts\b.*\bCover\b")
_COVERAGE_TOTAL = re.compile(r"^TOTAL\b")

# The cut row a table longer than the tail bound carries between its
# header and its total: the block's own cap would otherwise swallow the
# trailing gap lines whole, and a gap is named, never silently cut.
_TABLE_CUT = "[... file rows cut ...]"


def _bounded_table(rows: list[str]) -> str:
    """The table as the block carries it: whole while it fits the same
    bound a failing run's output tail gets, else the header, the total
    row, and as many file rows as fit above the cap, with the cut named
    between header and total -- a table that reached the block unbounded
    would push everything after it past the block's cap, where the
    block's truncation cuts silently and the later families' gap lines
    vanish."""
    if sum(len(row) + 1 for row in rows) <= _TAIL_CHARS:
        return "\n".join(rows)
    header, total = rows[0], rows[-1]
    budget = _TAIL_CHARS - len(header) - len(_TABLE_CUT) - len(total) - 3
    kept: list[str] = []
    for row in reversed(rows[1:-1]):
        if budget - (len(row) + 1) < 0:
            break
        kept.append(row)
        budget -= len(row) + 1
    kept.reverse()
    return "\n".join((header, _TABLE_CUT, *kept, total))


def _coverage_summary(tail: str) -> str:
    """The coverage summary table the command's own coverage config
    printed, from the captured output tail, when it printed one: the
    table whose header row names the columns coverage.py's report carries
    (`Name`, `Stmts`, `Cover`) and whose last row is the `TOTAL` row --
    the summary shape the repo's own test runner prints for the test
    family's coverage config (`.coveragerc`, pyproject's
    `[tool.coverage]`). The table is found from the last `TOTAL` row back
    to its own header row with no arbitrary window between them; the
    scan stops at the previous `TOTAL` row, so the header pairs with the
    last table's own total and two tables in one tail never splice into
    one. A `TOTAL` row with no header of its own above it, a header with
    no `TOTAL` below, and output with neither print no summary -- the
    block carries what the command printed, nothing inferred. A table
    longer than the tail bound keeps its header and its total with the
    cut named between them (`_bounded_table`), so the block's cap keeps
    cutting evidence, never the gap lines named after it."""
    lines = tail.split("\n")
    total = next(
        (
            index
            for index in range(len(lines) - 1, -1, -1)
            if _COVERAGE_TOTAL.match(lines[index])
        ),
        None,
    )
    if total is None:
        return ""
    previous = next(
        (
            index
            for index in range(total - 1, -1, -1)
            if _COVERAGE_TOTAL.match(lines[index])
        ),
        -1,
    )
    header = next(
        (
            index
            for index in range(total - 1, previous, -1)
            if _COVERAGE_HEADER.match(lines[index])
        ),
        None,
    )
    if header is None:
        return ""
    return _bounded_table(lines[header : total + 1])


def _orphan_assignments(
    orphan: set[str], selected: frozenset[str]
) -> dict[str, frozenset[str]]:
    """Which selected lens receives each orphan family's tail, the skill
    table's trailing note made mechanical: the selected lens owning the
    family nearest the orphan's in the pass's own family order (ties to
    the earlier family), or every selected lens when none of them owns
    any family -- the tail is passed along either way, never dropped. A
    lens that owns no family is near no family and takes nothing but
    that degenerate pass-along."""
    order = {family: index for index, family in enumerate(FAMILIES)}
    lens_families: dict[str, set[str]] = {}
    for family, owners in FAMILY_LENSES.items():
        for owner in owners:
            lens_families.setdefault(owner, set()).add(family)
    assignments: dict[str, frozenset[str]] = {}
    for family in orphan:
        candidates = sorted(
            (
                min(abs(order[g] - order[family]) for g in mine),
                order[min(mine, key=lambda g: order[g])],
                lens_name,
            )
            for lens_name, mine in lens_families.items()
            if lens_name in selected and mine
        )
        if candidates:
            assignments[family] = frozenset({candidates[0][2]})
        else:
            assignments[family] = frozenset(selected)
    return assignments


def _environment_doubt(result: GroundingResult) -> str:
    """What a red exit says of a command that builds its own environment: a
    declared setup need not have prepared that one, and with no network the
    build fails with an exit like the check's own. The exit and the output
    stay in the evidence, because a real failure looks the same."""
    if not result.command.own_environment or not result.exit:
        return ""
    return (
        "; the failure may be the environment this command builds first, "
        "with no network here, and not the check"
    )


def _exit_line(result: GroundingResult) -> str:
    """The command, its exit and its scope, no output tail: the family's
    hits go to the lenses that own it (skill step 3), and what another
    lens sees of the run is the fact it ran and how it ended. A CI-backed
    result names the job whose run stands in for the command -- and says
    the job passed, not an exit code the pass never read."""
    assert result.exit is not None
    state = "clean, " if result.exit == 0 else ""
    if result.via:
        return (
            f"- {result.command.command} -- the CI job passed "
            f"(clean, {result.command.scope.value}; in CI: {result.via})"
        )
    return (
        f"- {result.command.command} -- exit {result.exit} "
        f"({state}{result.command.scope.value}{_environment_doubt(result)})"
    )


def _tail(stdout: str, stderr: str) -> str:
    if stderr and stdout:
        joined = (
            f"{stdout[-_TAIL_CHARS:]}\n-- stderr --\n{stderr[-_STDERR_TAIL_CHARS:]}"
        )
        return joined[-_TAIL_CHARS:]
    return (stderr or stdout)[-_TAIL_CHARS:]


def grounding_coverage_lines(
    outcome: GroundingOutcome,
    changed: frozenset[str] | set[str],
    *,
    quote: Callable[[str], str] = lambda text: text,
) -> tuple[str, ...]:
    """The draft's tool-coverage lines, the skill's five facts reduced to
    the four this pass can state honestly: what ran (and, per command,
    the scope it ran over -- the changed files its tool's own CLI took,
    or the tree), what the budget never reached or whose run the
    per-command bound killed (a bound-killed run is a `timed out` Not-run
    line, never a Tools-run exit), which families carry no
    configured command (or, when the pass itself failed, that none ran
    because it failed), and which changed file types no configured tool
    covers. The Pending in CI line is the CI evidence's own to state and
    is not produced here. `quote` renders the repo-derived values (the
    commands, the workflow names, the file types) as quoted data for the
    report; the family names, exit codes and scopes around them are the
    controller's own words."""
    lines: list[str] = []
    ran = [result for result in outcome.results if result.ran]
    if ran:
        shown = "; ".join(
            f"{result.command.family} {quote(result.command.command)} "
            + (
                f"the CI job passed ({result.command.scope.value}"
                f"; in CI: {quote(result.via)})"
                if result.via
                else f"exit {result.exit} ({result.command.scope.value}"
                f"{_environment_doubt(result)})"
            )
            for result in ran
        )
        lines.append(
            f"Tools run: {shown} -- in the runner's disposable copy of the "
            "head tree, under the repo's own config, except the commands "
            "marked (in CI: ...), which the pull request's own CI ran at "
            "the reviewed head SHA; a clean run clears nothing."
        )
    not_run = [result for result in outcome.results if not result.ran]
    notes = [
        *[(r.command, r.note) for r in not_run],
        *[(c, "past the pass's command cap") for c in outcome.plan.dropped],
        *[(c, _UNREPRODUCIBLE_NOTE) for c in outcome.plan.unreproducible],
    ]
    if notes:
        lines.append(
            "Not run: "
            + "; ".join(
                f"{quote(command.command)} ({quote(note)})" for command, note in notes
            )
            + "."
        )
    fallback = [result for result in outcome.results if result.ran and result.note]
    if fallback:
        lines.append(
            "Run over the tree instead (the changed-file list did not fit "
            "the command bound): "
            + "; ".join(quote(result.command.command) for result in fallback)
            + "."
        )
    if outcome.failure:
        lines.append(f"The pre-pass itself failed: {quote(outcome.failure)}")
    ran_families = {result.command.family for result in outcome.results if result.ran}
    configured_families = {command.family for command in outcome.plan.commands} | {
        command.family for command in outcome.plan.unreproducible
    }
    parts = []
    for family in FAMILIES:
        if family in ran_families:
            continue
        # A family nothing ran has no deterministic coverage here; the
        # wording says which absence it is -- a command the repo never
        # declared, or one the pass had but never ran (the Not run line
        # above carries the why).
        if outcome.failure:
            # A pass with a recorded failure stores an empty plan, so it
            # cannot tell a declared command from an absent one: say the pass failed
            # (the line above carries the error), not that nothing is
            # configured.
            parts.append(f"{family} (not run: the pass failed)")
        elif family in configured_families:
            parts.append(f"{family} (configured, none ran)")
        elif named := [t for f, t in outcome.plan.unrecognised if f == family]:
            parts.append(
                f"{family} (a line that names {', '.join(named)} was not recognised)"
            )
        else:
            parts.append(f"{family} (no configured command)")
    if outcome.plan.unparseable:
        parts.append(
            "workflow files that did not parse: "
            + ", ".join(quote(path) for path in outcome.plan.unparseable)
        )
    if parts:
        lines.append("No deterministic coverage: " + "; ".join(parts) + ".")
    # A failed pass has no plan to read tool coverage from, so it cannot
    # say which types are uncovered.
    types = () if outcome.failure else _uncovered_types(outcome, changed)
    if types:
        lines.append(
            "Changed file types with no configured tool: "
            + ", ".join(quote(suffix) for suffix in types)
            + "."
        )
    return tuple(lines)


def out_of_time_notes(
    outcome: GroundingOutcome | None, quote: Callable[[str], str]
) -> tuple[str, ...]:
    """One line for the posted review per declared command the pass's time
    budget never reached, as REVIEW.md promises. A command that did not run
    for another reason stays in the draft: that note can quote an error."""
    if outcome is None:
        return ()
    return tuple(
        f"the declared command {quote(result.command.command)} was not run: the "
        "grounding pass had too little of its time budget left "
        "(review_grounding_budget_seconds: in REVIEW.md sets it)"
        for result in outcome.results
        if not result.ran and result.note.startswith(OUT_OF_TIME_NOTE)
    )


def _uncovered_types(
    outcome: GroundingOutcome, changed: frozenset[str] | set[str]
) -> tuple[str, ...]:
    """The changed paths' suffixes no configured tool covers, when the
    diff carries paths at all: the silence a reader cannot reconstruct,
    named instead of folded into the no-coverage line."""
    if not changed:
        return ()
    # A configured command covers its tool's file types whether or not it
    # ran: the reader is telling configured from missing, and a tool the
    # repo declares is not a gap when its run was skipped or its chain
    # proved unreproducible here.
    tools = {
        command.tool
        for command in (*outcome.plan.commands, *outcome.plan.unreproducible)
    } | {tool for _family, tool in outcome.plan.unrecognised}
    covered: set[str] = set()
    for tool in tools:
        covered |= _TOOL_TYPES.get(tool, frozenset())
    suffixes = {suffix for path in changed if (suffix := _suffix(path)) is not None}
    return tuple(sorted(suffixes - covered))


def _suffix(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if "." not in name:
        return None
    return ("." + name.rsplit(".", 1)[1]).lower()
