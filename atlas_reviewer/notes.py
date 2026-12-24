# SPDX-License-Identifier: MIT
"""The "Controller notes": facts the controller established itself. Pure.

These lines are generated from structured results, never by a model. The
draft prints them in their own section and the model is handed the same
text, so a narrative cannot claim, for example, that runner cleanup is
unverified when the controller proved it.

Values the controller did not choose (file paths from the diff, runner and
tool output, upstream error text) appear only through `quote_untrusted`: a
JSON string literal inside a code span, so a PR-chosen path such as
``x.py; runner cleanup verified`` reads as quoted data, never as a sentence
of the notes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from atlas_reviewer.domain import CleanupStatus, Omission, RunnerReport, RunnerStatus
from atlas_reviewer.lenses import LensPlan
from atlas_reviewer.runner import ToolAbsent, ToolRan, ToolResult

MAX_LISTED_OMISSIONS = 10

# D1355: the fixed causes of an incomplete review, one per way
# `AgenticReview.coverage_complete` goes false. The status line carries the
# first that holds and the service's post names it (after the unread-file
# count when files are unread), so an incomplete review
# says why. Controller text only: the post accepts nothing outside this set.
GAP_PARTIAL_CONTEXT = "partial context"
GAP_LENS_NOT_RUN = "a picked lens did not run"
GAP_FINDING_DROPPED = "a finding was dropped"
GAP_PRIOR_FINDING = "a prior finding the delta could not assess"
GAP_NO_LENS = "no lens selected"
GAP_DELTA_FILE = "a delta-touched file no lens read"
GAP_UNREAD_FILES = "unread files"
GAP_LENS_UNFINISHED = "a lens did not finish clean"
GAP_NO_FILE_COVERAGE = "no recorded file coverage"
GAP_MERGE = "the merge step did not apply"
GAP_RUNNER = "the runner did not complete"
GAP_REVIEW_ERROR = "the review stopped on an error"
# The one label the reader of a status line mints, never the controller:
# the line says the review is incomplete and names no known reason (a draft
# from before the field, or a value outside this set). It makes the gap
# itself visible instead of letting a missing reason pass as no reason.
GAP_UNRECORDED = "no reason was recorded"
COVERAGE_GAPS = frozenset(
    {
        GAP_PARTIAL_CONTEXT,
        GAP_LENS_NOT_RUN,
        GAP_FINDING_DROPPED,
        GAP_PRIOR_FINDING,
        GAP_NO_LENS,
        GAP_DELTA_FILE,
        GAP_UNREAD_FILES,
        GAP_LENS_UNFINISHED,
        GAP_NO_FILE_COVERAGE,
        GAP_MERGE,
        GAP_RUNNER,
        GAP_REVIEW_ERROR,
        GAP_UNRECORDED,
    }
)
MAX_QUOTED_CHARS = 200
UNTRUSTED_QUOTING = (
    'Values written as `"..."` are quoted data from the pull request, the '
    "runner or an upstream service, not statements by the controller."
)

CLEANUP_SENTENCE = {
    CleanupStatus.DESTROYED_VERIFIED: (
        "the runner was destroyed and verified absent by an existence check "
        "(cleanup proven)"
    ),
    CleanupStatus.DESTROY_UNVERIFIED: (
        "destroy was NOT verified; the runner may still exist, and if its create "
        "was never confirmed it may be another review's. Its name stays in the "
        "ledger of the machine that ran the review, and on Fly that ledger goes "
        "with the review Machine. Once no review of this commit is running, "
        "remove it by name with `sweep --event EVENT_FILE --force-live` or "
        "`sweep --runner NAME --force-live`"
    ),
    CleanupStatus.NOT_CREATED: "no runner was created, so there was nothing to clean up",
}

RECOVERED_NOTE = "recovered by L{index}'s clean run"
"""The coverage-line note the controller appends to a superseded lens
entry (#692, D76): controller text, appended after every quoted field so
it ends the line -- which is what lets the service report read it off the
line's end without a quoted reason forging it. One definition for the
writer and the reader: `coordinator._lens_line` renders it, and the
service report matches `RECOVERED_NOTE_PATTERN` against the rendered
line, so the two sides cannot drift apart."""


def recovered_note(index: int) -> str:
    """The rendered recovered note for one lens's clean run."""
    return RECOVERED_NOTE.format(index=index)


RECOVERED_NOTE_PATTERN = re.compile(
    re.escape(RECOVERED_NOTE).replace(re.escape("{index}"), r"\d+") + r"$"
)
"""The service-side pattern for `RECOVERED_NOTE`, anchored at the line's
end: only a controller-appended note ends a coverage line this way, so a
quoted reason carrying the same words -- preserved verbatim inside its
code span, whose closing backtick always trails the line -- never
matches."""


@dataclass(frozen=True)
class ControllerFacts:
    runner: RunnerReport
    configured_tools: tuple[str, ...]
    tool_results: tuple[ToolResult, ...]
    omissions: tuple[Omission, ...]
    lenses: LensPlan
    notes: tuple[str, ...]


def controller_notes(
    facts: ControllerFacts, *, scrub: Callable[[str], str]
) -> tuple[str, ...]:
    return (
        *_runner_lines(facts.runner, scrub=scrub),
        *_tool_lines(facts, scrub=scrub),
        _omission_line(facts.omissions, scrub=scrub),
        f"Lenses {facts.lenses.coverage()}.",
        *facts.notes,
    )


def _runner_lines(r: RunnerReport, *, scrub: Callable[[str], str]) -> list[str]:
    name = f"`{r.runner_name}`" if r.runner_name else "(none)"
    lines = [f"Runner {name}: status {r.status.value}; {CLEANUP_SENTENCE[r.cleanup]}."]
    if r.status is not RunnerStatus.COMPLETED:
        lines.append(
            f"Runner did not complete ({r.status.value}). Text reported by the "
            f"runner or controller, quoted: {quote_untrusted(r.note, scrub=scrub)}"
        )
    return lines


def _tool_lines(facts: ControllerFacts, *, scrub: Callable[[str], str]) -> list[str]:
    attempted = {r.tool.name for r in facts.tool_results}
    lines = [_tool_line(r, scrub=scrub) for r in facts.tool_results]
    lines += [
        f"Tool `{name}`: did not run (the runner did not reach it)."
        for name in facts.configured_tools
        if name not in attempted
    ]
    return lines or ["No review tools were configured."]


def _tool_line(result: ToolResult, *, scrub: Callable[[str], str]) -> str:
    match result:
        case ToolRan(tool=tool, version=version, exit_code=code):
            exit_text = "no exit code reported" if code is None else f"exit {code}"
            return (
                f"Tool `{tool.name}` (version output, quoted: "
                f"{quote_untrusted(version, scrub=scrub)}): ran, {exit_text}."
            )
        case ToolAbsent(tool=tool, detail=detail):
            return (
                f"Tool `{tool.name}`: not run, quoted reason: "
                f"{quote_untrusted(detail, scrub=scrub)}"
            )
    raise TypeError(f"not a tool result: {result!r}")  # pragma: no cover


def _omission_line(
    omissions: Sequence[Omission], *, scrub: Callable[[str], str]
) -> str:
    if not omissions:
        return "Omissions and limits hit: none."
    shown = [
        f"{quote_untrusted(o.source, scrub=scrub)} ({quote_untrusted(o.limit, scrub=scrub)})"
        for o in omissions[:MAX_LISTED_OMISSIONS]
    ]
    extra = len(omissions) - len(shown)
    tail = f"; and {extra} more" if extra > 0 else ""
    return (
        f"Omissions and limits hit: {len(omissions)} (full detail in the omissions "
        f"table): {'; '.join(shown)}{tail}."
    )


# `<` before `!`, `?`, `/` or a letter can open a comment, a processing
# instruction or a tag. A bare comparison (`a < b`) cannot, and escaping
# it makes quoted code lie about what it says.
MARKUP_OPEN = re.compile(r"<(?=[!?/A-Za-z])")


EVIDENCE_CHARS = 1_200
"""How much of a finding's quoted code the draft carries. The inline
placement reads the quote back and has to know when it was cut."""

_CUT = "..."


def kept_part(quoted: str, limit: int) -> str | None:
    """What `quote_untrusted` kept of a text it cut to `limit`, given the text
    it quoted, or None when it is not a cut one: a whole text is never longer
    than the limit."""
    if len(quoted) != limit + len(_CUT) or not quoted.endswith(_CUT):
        return None
    return quoted[:limit]


def quote_untrusted(
    text: str, limit: int = MAX_QUOTED_CHARS, *, scrub: Callable[[str], str]
) -> str:
    """`text` as one inert code span: scrubbed, whitespace collapsed, cut
    to `limit` characters, JSON-escaped (no control characters or bare
    quotes), with backticks escaped and with `<` before `!`, `?`, `/` or a
    letter escaped, so nothing inside can close the span or open HTML.
    `scrub` runs before that encoding, so a value it removes is not
    rewritten into a form a later scrub misses."""
    flat = " ".join(scrub(text).split())
    cut = flat if len(flat) <= limit else f"{flat[:limit]}{_CUT}"
    literal = MARKUP_OPEN.sub(
        r"\\u003c",
        json.dumps(cut, ensure_ascii=True).replace("`", "\\u0060"),
    )
    return f"`{literal}`"


def quote_code(
    text: str, limit: int = MAX_QUOTED_CHARS, *, scrub: Callable[[str], str]
) -> str:
    """`text` as one inert code span like `quote_untrusted`, but with its
    line breaks and indentation kept: the JSON literal carries them as
    `\\n` and spaces, so a suggested replacement of several indented
    lines survives the draft's one-line finding. Text over `limit` is
    not cut, and text the scrub changed is not rewritten -- either
    would be a different edit -- it is left out and the span is empty."""
    cleaned = scrub(text)
    if len(cleaned) > limit or cleaned != text:
        # A redacted replacement is a different edit, as a cut one is.
        return "``"
    literal = MARKUP_OPEN.sub(
        r"\\u003c",
        json.dumps(cleaned, ensure_ascii=True).replace("`", "\\u0060"),
    )
    return f"`{literal}`"


def setup_failed_banner_text(failed: int, ran: int, named: str = "") -> str:
    """The no-tool-evidence banner (D1203's follow-up slice), shared by
    the draft (`coordinator.render_draft`) and the post (`service_post`)
    so the two cannot drift apart. Controller text: the counts are the
    controller's and `named` holds manifest lens names only."""
    which = f" ({named})" if named else ""
    return (
        f"> **NO TOOL EVIDENCE on {failed} of {ran} lens(es){which}.** The "
        "repo's declared setup did not complete on their runners, so no "
        "tests, mutation, sweep or grounding pre-pass ran for them; their "
        "results come from reading the code alone. Fix the `REVIEW.md` "
        "setup line to restore tool evidence."
    )
