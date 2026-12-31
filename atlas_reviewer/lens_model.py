"""The `LensModel` port: the protocol a model client implements, the
messages of a request and its reply, the shared prefix a request can carry,
and the tool schemas. Moved out of `lens_loop` (#1394) so that a model
client does not import the whole loop."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from typing import Any, Protocol

from atlas_reviewer.bridge import DEFAULT_SESSION, SessionLimits
from atlas_reviewer.bridge_args import (
    MUTANT_OPERATORS,
    TOOLS,
    Rev,
    arg_names,
    required_args,
)


@dataclass(frozen=True)
class ToolSchema:
    name: str
    description: str
    parameters: Mapping[str, Any]


@dataclass(frozen=True)
class ToolRequest:
    """A tool call as the model sent it: untrusted, validated by the bridge."""

    tool: Any
    args: Any


@dataclass(frozen=True)
class UserText:
    text: str


def opens_with(messages: tuple[object, ...], prefix: str) -> bool:
    """Whether a conversation's first message is user text starting with
    `prefix`. The scripted models recognise the controller's one-message
    turns this way: no PR-written text can be that first line."""
    return bool(
        messages
        and isinstance(messages[0], UserText)
        and messages[0].text.startswith(prefix)
    )


# The model's own reasoning for one tool-call turn, as the response
# carried it (OpenRouter's `message.reasoning_details`). The entries are
# opaque -- they may be encrypted or signed -- and the value is kept in
# memory only: it rides back unmodified on the turn's replayed assistant
# message in the next request and reaches no file, draft, trace or log.
ReasoningDetails = list[dict[str, Any]]


@dataclass(frozen=True)
class AssistantCalls:
    calls: tuple[ToolRequest, ...]
    # This turn's reasoning, replayed unmodified and in order on the
    # assistant message the next request sends (see `ReasoningDetails`);
    # None replays today's message.
    reasoning_details: ReasoningDetails | None = None


@dataclass(frozen=True)
class AssistantText:
    """A final reply the contract rejected, sent back as the model's own
    turn so the repair turn can correct it."""

    text: str


@dataclass(frozen=True)
class ToolResults:
    """One fenced result per call of the turn before, in order."""

    results: tuple[str, ...]


Message = UserText | AssistantCalls | AssistantText | ToolResults


@dataclass(frozen=True)
class SharedPrefix:
    """The byte-identical block every lens request of one review starts
    with (issue #696): the shared system text, the whole diff of the files
    the lens was given, fenced with the review's one nonce, and the first
    turn's review-stable context -- the subject line and the fenced
    caller-context blocks -- which is byte-identical across the review's
    lenses too and rides behind the same cache breakpoint (speed item 4).
    The adapter sends the system text, then the diff and the context as
    the first parts of the first user message with the breakpoint on the
    last of them, then the lens skill and the per-lens first turn, so the
    first session writes the block and the rest read it at the cache-read
    price. Empty `context` -- a job built before the split -- keeps the
    breakpoint on the diff part alone. Empty `diff` is a paged review's
    context-only prefix (D1239): the context alone is shared, and the
    prefix attests no diff coverage."""

    system: str
    diff: str
    context: str = ""

    @property
    def bytes(self) -> int:
        """The diff block's UTF-8 size (none for a context-only prefix,
        which carries no diff), the number the prefix decision
        compares against the model's token room. One token encodes at
        least one byte, so bytes are an upper bound on the block's tokens:
        a block that fits by bytes fits by tokens. The shared context is
        not measured here: its fit was decided by D67's arithmetic when
        the context blocks were built, against the same room, and the
        per-call token check stays the backstop for the whole payload."""
        return len(self.system.encode("utf-8")) + len(self.diff.encode("utf-8"))

    @property
    def digest(self) -> str:
        """The shared block's sha256 hex digest: the identity the review's
        cache-write barrier keys its waits on (speed item 4). Two
        byte-identical prefixes hash equal, so one write serves both; an
        attempt whose block differs cannot read the writer's cache, and
        the barrier does not make it wait for one. The tools sit outside
        these three texts, and are constant within a review, so the three
        texts are the block's whole identity within one."""
        return hashlib.sha256(
            (self.system + self.diff + self.context).encode("utf-8")
        ).hexdigest()


@dataclass(frozen=True)
class TurnRequest:
    system: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSchema, ...]
    # The shared, byte-identical block the request starts with and the
    # adapter marks with an explicit cache breakpoint (issue #696). None
    # keeps the paged layout: the lens-specific system first, the diff
    # read through `diff_file`.
    prefix: SharedPrefix | None = None
    # A tighter output cap for this call only; None keeps the resolved one.
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class ToolCalls:
    calls: tuple[ToolRequest, ...]
    cost_usd: Decimal
    # The reasoning the response carried for this turn (see
    # `ReasoningDetails`). None when the response named none -- a scripted
    # model, or a route that returned none -- and the replayed turn is
    # exactly today's message.
    reasoning_details: ReasoningDetails | None = None


@dataclass(frozen=True)
class FinalReply:
    text: str
    cost_usd: Decimal


ModelTurn = ToolCalls | FinalReply


class LensModel(Protocol):
    """One model turn with tools. `worst_case_usd` is what the turn could
    cost at most, reserved before it is sent; `turn` raises `BoundaryError`
    when the call fails. `output_tokens_within` is the largest output cap
    whose worst case for the request fits a dollar amount. `timeout_s` is
    how long one request may take, which the clock checks hold back; None
    turns those checks off, so only a model that sends nothing says it
    (issue #1397: a live client left it out and every check read None)."""

    @property
    def name(self) -> str: ...

    @property
    def timeout_s(self) -> float | None: ...

    def worst_case_usd(self, request: TurnRequest) -> Decimal: ...

    def output_tokens_within(
        self, request: TurnRequest, budget_usd: Decimal
    ) -> int: ...

    def turn(self, request: TurnRequest) -> ModelTurn: ...


_ARG_SCHEMA: Mapping[str, Mapping[str, Any]] = MappingProxyType(
    {
        "path": {"type": "string", "description": "repository-relative path"},
        "offset": {"type": "integer", "minimum": 0, "description": "byte offset of the page"},
        "rev": {"type": "string", "enum": [r.value for r in Rev], "description": "staged revision; MUTANT exists once a mutate call has applied one"},
        "prefix": {"type": "string", "description": "a directory, or one file's exact path, empty for all; a whole path, not the start of a name: src lists src/..., but package does not match package.json"},
        "start": {"type": "integer", "minimum": 1},
        "end": {"type": "integer", "minimum": 1},
        "pattern": {"type": "string"},
        "regex": {"type": "boolean", "description": "pattern is a POSIX extended regex (git grep -E's dialect), not a fixed string; an invalid regex is a gap"},
        "line": {"type": "integer", "minimum": 1, "description": "the line the statement to mutate starts at"},
        "operator": {"type": "string", "enum": list(MUTANT_OPERATORS), "description": "the one mutation to apply"},
        "operand": {"type": "integer", "minimum": 1, "description": "drop-operand only: the 1-based operand of the and/or at the named line to keep, the rest dropped"},
        "tests": {"type": "string", "description": "test selector for both runs: a file, a directory or file.py::node_id, empty for the whole suite"},
        "command": {"type": "string", "description": "name one proposed test command (the reviewed repo's default-branch REVIEW.md proposes them); it runs only if the run's allow-list carries it pre-approved (the reviewer's operator pre-approves each command per repo), takes no selector, and an unapproved one is a named gap"},
        "content": {"type": "string", "description": "run_probe only: the probe test file's full source, written into the disposable copy at its root and run there under a controller-chosen name; never written back"},
        "end_line": {"type": "integer", "minimum": 1, "description": "the span's last line, at or after line"},
        "selector": {"type": "string", "description": "run_probe only: a ::node-id suffix selecting part of the probe file (::test_x); empty runs the whole probe file"},
    }
)  # fmt: skip
_DESCRIPTIONS: Mapping[str, str] = MappingProxyType(
    {
        "diff_stat": "files the pull request changes, with line counts",
        "diff_file": "one changed file's diff, a page at a time",
        "list_files": "files at a revision under a prefix",
        "read_file": "lines of a file at a revision, at most 400 a call; the result says which lines it holds when that is not the whole file, and the next start",
        "grep": "search a revision for a pattern",
        "run_tests": "run the head tree's pytest suite, or the named test selector, on a disposable copy; the result is evidence at the head SHA",
        "mutate": "apply one mutant (an operator at one line of one file) to a disposable copy of the head tree and report whether the selected tests still pass after it: survived means the guard the mutant stands for is unpinned",
        "run_probe": "write one throwaway test file into a disposable copy of the head tree and run it under the same sandbox as run_tests; the copy is thrown away, so nothing you write survives or reaches the repository",
        "git_log": "the pull request's commit range as git log --oneline: every commit the pull request adds over its base, with the full id git_show takes",
        "git_show": "one commit's patch from the pull request's range or base's history (optionally one path's patch within it), read-only",
        "git_blame": "who last touched each line of a path's cited span, as of the pull request's head, with the full commit id git_show takes: read-only pre-existing/introduced context",
        "bash": "run one shell command of your own in the disposable copy -- a ruff check, a mypy run, a git log over the staged history -- under the same sandbox as run_tests; the copy is thrown away, so nothing you write survives",
    }
)

# Per-tool overrides where one argument name serves tools with different
# shapes: `rev` is the staged revisions' enum for the read tools and a
# full commit SHA for `git_show`; `line` is the statement a mutant names
# and the first line a blame span starts at.
_ARG_OVERRIDES: Mapping[tuple[str, str], Mapping[str, Any]] = MappingProxyType(
    {
        ("git_show", "rev"): {
            "type": "string",
            "description": "git_show only: a full 40-hex commit SHA inside the pull request's range or base's history",
        },
        ("git_blame", "line"): {
            "type": "integer",
            "minimum": 1,
            "description": "git_blame only: the first line of the span to blame",
        },
    }
)


def _run_caps(limits: SessionLimits) -> dict[str, str]:
    """What the execution tools' descriptions say of their own caps (D80,
    issue #1456), read from the limits the bridge enforces."""
    runs = (
        f"; an attempt has {limits.max_test_runs} of these, run_tests and "
        "run_probe counted together"
    )
    return {
        "run_tests": runs,
        "run_probe": runs,
        "mutate": f"; an attempt has {limits.max_mutants} of these",
    }


def tool_schemas(limits: SessionLimits = DEFAULT_SESSION) -> tuple[ToolSchema, ...]:
    """The bridge's tools as the model sees them, built from its own table.
    `limits` is the session's, for the caps the descriptions state."""
    caps = _run_caps(limits)
    return tuple(
        ToolSchema(
            tool,
            _DESCRIPTIONS[tool] + caps.get(tool, ""),
            {
                "type": "object",
                "properties": {
                    a: dict(_ARG_OVERRIDES.get((tool, a), _ARG_SCHEMA[a]))
                    for a in arg_names(tool)
                },
                "required": list(required_args(tool)),
                "additionalProperties": False,
            },
        )
        for tool in TOOLS
    )
