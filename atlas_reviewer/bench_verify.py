# SPDX-License-Identifier: MIT
"""The verification-only mode (issue #886): the benchmark's graded
comments fed through the verify step as if lenses had reported them,
and what survives scored against the labels.

Each golden comment becomes a finding in the lens contract's own shape
-- the comment's prose as the statement, the *span's own lines* as the
evidence quote, its file and line span as the location -- and goes
through the same gates a lens finding goes through. The evidence is
grounded on the golden's span, read from the head tree (right side) or
the diff's removed lines with their old-file numbers (left side), never
on the comment's prose: a review comment is not a quotation, and
feeding prose to the quote check would fail real findings mechanically.
What the quote check then tests is the part it owns -- whether the
span's lines are where the golden says they are -- and what the
merge/verify call judges is the claim: a golden whose span is not in
the tree at all is unverified with that named, and the verified
findings go to `synthesis.merge_first_turn` and `reconcile` with the
review's model. That is the review's own first turn, head excerpts
included, without a conversation or prior rounds. The review also gives
the call read-only tools first; this step has no tool loop, sends the
review's tool-less fallback prompt, and says so in the report
(`tool_loop_ran`).

Two ways a finding leaves the kept set, each with its own reason and
none deleted silently: the quote check refused its span (the
controller's own gate -- the controller mints only findings whose
quoted evidence holds); or the verify call proposed the drop. A finding
the verify call merged into another one is not lost: its comment is
counted on its own, and in the rates it takes the fate of the comment it
was merged into (issue #1440). The report carries every scored row with
its outcome and the reason, and the outcomes the labels read:

- kept on a correct-labeled golden: the verify step kept a real finding;
- kept on an incorrect-labeled golden: the bad comment got through;
- dropped on a correct-labeled golden: the step lost a real finding;
- dropped on an incorrect-labeled golden: the step caught it;
- merged, on either label: the step folded it into another golden, and
  judged nothing false.

The mode runs offline against a scripted model; the real merge call is
the operator's, the same way the review's own is. This module keeps no
spend accounting of its own: it calls the model through the bare
provider port. `bench-probe` gives its live verify provider a budget
sized to the step (D1117) and reports that budget's committed dollars
as the verification section's `cost_usd`; the scripted model has no
budget and reports none.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.aacr import verify_skip_reason
from atlas_reviewer.bench_key import CORRECT, RIGHT, BenchRow, other_head_reason
from atlas_reviewer.diffs import split_files
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.findings import MintedFinding
from atlas_reviewer.lens_contract import (
    Attribution,
    ContractError,
    Finding,
    LineRange,
    Route,
    Severity,
    Valence,
)
from atlas_reviewer.ports import ModelProvider, Prompt
from atlas_reviewer.quotes import (
    QuoteCheck,
    SourceText,
    Unverified,
    Verified,
    check_quote,
    sides_of,
)
from atlas_reviewer.synthesis import (
    DROP_PROPOSAL_PREFIX,
    merge_first_turn,
    merge_system,
    parse_merge_reply,
    reconcile,
)

LENS = "aacr-golden"
"""The verify harness's own lens attribution: the golden comment did not
come from a lens, and the report says which rows it fed."""

DROP_PREFIX = DROP_PROPOSAL_PREFIX
"""The merge result's drop-proposal marker, imported from the module
that renders it: a wording change there moves this classifier with it."""

_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@")


@dataclass(frozen=True)
class RowOutcome:
    """One golden row through the verify step, with everything the
    report and the traces need. Trace-only detail -- the drop's reason,
    the quote source -- stays here and in the traces; nothing here is
    posted to GitHub."""

    row: BenchRow
    verified: bool
    quote_source: str
    kept: bool
    # Whether the row's span grounded at all: a grounded row's refusal
    # is the quote check's own reason; an ungrounded one's is the
    # caller's.
    grounded: bool = False
    # An ungrounded left-side span some of whose lines are removed
    # lines and some are not: its own gap class in the report.
    mixed_span: bool = False
    check_reason: str = ""
    drop_reason: str = ""
    # The row id of the golden this one was merged into, or "". `kept` is
    # then that golden's fate.
    merged_into: str = ""

    @property
    def label(self) -> str:
        return self.row.label

    @property
    def outcome(self) -> str:
        if self.merged_into:
            return "merged_correct" if self.label == CORRECT else "merged_incorrect"
        if self.kept:
            return "kept_correct" if self.label == CORRECT else "kept_incorrect"
        return "dropped_correct" if self.label == CORRECT else "dropped_incorrect"


def verify_rows(
    rows: Sequence[BenchRow],
    event: PrEvent,
    sources: SourceText,
    model: ModelProvider,
    nonce: str,
    diff: str,
) -> dict[str, Any]:
    """The rows through the quote check and the verify call, scored
    against the labels.

    ``diff`` is required: the left side's grounding reads the diff's
    old-side line numbers, and a silently empty diff would read as
    every left-side golden ungrounded.

    Rows the quote check cannot grade -- outside the Python slice, no
    line span, annotated at a commit other than the event's head -- are
    skipped here with their reason, as is a row that
    repeats an earlier row of another dataset version (the pooled merge
    call would fold the twin into it and count one golden twice). A left-side span is
    not a gap here: with the diff's old-side line numbers, the golden's
    span grounds on the removed lines the same way a right-side span
    grounds on the head's. A golden whose span grounds on nothing -- a
    path the head tree does not carry, a span that runs past the file,
    removed lines the diff does not hold -- is unverified with that
    named, and never reaches the verify call. A left-side span that
    mixes removed lines with lines the diff does not remove is one of
    these: it is not grounded on its removed run, and the report names
    it as its own class (``mixed_left_spans``, and its own drop
    reason). A grounded span the quote
    check itself refuses -- a span whose lines quote to nothing, such as
    an empty line -- is unverified with the check's own reason. The
    merge call's reply is the model's own; a reply the controller
    refuses fails closed -- nothing is filtered further, the report
    names the refusal, and the survivors are the findings the quote
    check verified."""
    old_lines = old_lines_from_diff(diff)
    reasons = _skip_reasons(rows, event.head_sha)
    in_scope = [row for row, reason in reasons if reason is None]
    skipped = [
        {"row_id": row.row_id, "reason": reason}
        for row, reason in reasons
        if reason is not None
    ]
    staged = _stage(in_scope, sources, old_lines)
    outcomes = [
        RowOutcome(
            row=item.row,
            verified=isinstance(item.check, Verified),
            quote_source=(
                str(item.check.source)
                if isinstance(item.check, Verified)
                else ("not grounded" if item.check is None else "not verified")
            ),
            kept=False,
            grounded=item.check is not None,
            mixed_span=item.check is None and _mixed_left_span(item.row, old_lines),
            check_reason=(
                item.check.reason if isinstance(item.check, Unverified) else ""
            ),
        )
        for item in staged
    ]
    kept, drop_reasons, merged_into, refusal, called, not_run = _verify(
        _minted(staged), event, sources, model, nonce
    )
    final = tuple(
        RowOutcome(
            row=outcome.row,
            verified=outcome.verified,
            quote_source=outcome.quote_source,
            kept=_kept(outcome, kept, merged_into),
            grounded=outcome.grounded,
            mixed_span=outcome.mixed_span,
            check_reason=outcome.check_reason,
            drop_reason=_drop_reason(outcome, kept, drop_reasons),
            merged_into=merged_into.get(outcome.row.row_id, ""),
        )
        for outcome in outcomes
    )
    return _score(final, refusal, skipped, called, not_run)


def _skip_reasons(
    rows: Sequence[BenchRow], head_sha: str
) -> list[tuple[BenchRow, str | None]]:
    """Each row with the reason it is left out, or None. Beyond
    `verify_skip_reason` and `other_head_reason`, a row identical to an earlier row of another
    dataset version (same path, side, span, note and label) is left out:
    the pooled merge call would fold the twin into the first, and the
    rates would count one golden twice. The
    key leaves out the head and base commits because every row of one
    call is verified against one event head. A twin whose label differs
    is deliberately still scored: the merge turn does not carry labels,
    so such a pair can still fold, and which label wins is ambiguous."""
    first: dict[tuple[object, ...], BenchRow] = {}
    out: list[tuple[BenchRow, str | None]] = []
    for row in rows:
        reason = verify_skip_reason(row) or other_head_reason(row, head_sha)
        if reason is None:
            key = (
                row.pr,
                row.path,
                row.side,
                row.line_start,
                row.line_end,
                row.note,
                row.label,
            )
            twin = first.setdefault(key, row)
            if twin.version != row.version:
                reason = (
                    f"the golden repeats {twin.row_id} from dataset "
                    f"{twin.version}, which is verified instead"
                )
        out.append((row, reason))
    return out


@dataclass(frozen=True)
class _Staged:
    """One in-scope golden through the grounding and the quote check:
    the row, the check's verdict (`None` when the span grounded on
    nothing, so there was nothing to check), and the finding the check
    judged."""

    row: BenchRow
    check: QuoteCheck | None
    finding: Finding


def _stage(
    rows: Sequence[BenchRow],
    sources: SourceText,
    old_lines: Mapping[str, Mapping[int, str]],
) -> list[_Staged]:
    """The in-scope goldens through the grounding and the quote check,
    in row order -- the staging `verify_rows` reports and
    `planned_verify_prompt` sizes from, one definition of what reaches
    the verify call."""
    staged: list[_Staged] = []
    for row in rows:
        grounded = _grounded(row, sources, old_lines)
        evidence, norm_start, norm_end = (
            grounded
            if grounded is not None
            else ("", row.line_start or 1, row.line_end or 1)
        )
        finding = _golden_finding(row, evidence, norm_start, norm_end)
        check: QuoteCheck | None = (
            None if grounded is None else check_quote(finding, sources)
        )
        staged.append(_Staged(row=row, check=check, finding=finding))
    return staged


def _minted(staged: Sequence[_Staged]) -> list[MintedFinding]:
    """The staged goldens the verify step holds as findings: every staged
    row the quote check graded, verified or not -- an unverified one is
    named as such in the merge block, because a proposal against it
    judges a finding the quote gate already refused."""
    minted: list[MintedFinding] = []
    for item in staged:
        check = item.check
        if check is None:
            continue
        minted.append(
            MintedFinding(
                id=item.row.row_id,
                lens=LENS,
                finding=item.finding,
                verified=isinstance(check, Verified),
                source=(
                    str(check.source) if isinstance(check, Verified) else "not verified"
                ),
                problem=(
                    ""
                    if isinstance(check, Verified)
                    else "the quote check did not verify it"
                ),
                drift=check.drift if isinstance(check, Verified) else 0,
            )
        )
    return minted


def planned_verify_prompt(
    rows: Sequence[BenchRow],
    event: PrEvent,
    sources: SourceText,
    diff: str,
    nonce: str,
) -> str | None:
    """The merge prompt the verify step will send for these inputs,
    computed before any call: the one merge turn over the goldens that
    ground and survive the quote check -- the same staging gate and the
    same prompt builders `verify_rows` sends it with -- or `None` when
    no golden survives, which is the gate that leaves the verify call
    unmade. The bench probe sizes the verify step's own call budget from
    this before the call is made. The caller passes the nonce the run
    will execute under: the fence hides nonce occurrences from the block
    content, so a placeholder nonce could measure a prompt shorter than
    the one the call sends whenever a golden note happens to contain
    it."""
    old_lines = old_lines_from_diff(diff)
    staged = _stage(
        [r for r, reason in _skip_reasons(rows, event.head_sha) if reason is None],
        sources,
        old_lines,
    )
    verified = [finding for finding in _minted(staged) if finding.verified]
    if not verified:
        return None
    prompt = _verify_prompt(verified, event, sources, nonce)
    return prompt.system + prompt.user


def _verify_prompt(
    verified: Sequence[MintedFinding],
    event: PrEvent,
    sources: SourceText,
    nonce: str,
) -> Prompt:
    """The verify call's one prompt, for the call and for the plan that
    sizes its reservation: the review's own tool-less merge prompt."""
    return Prompt(
        system=merge_system(nonce),
        user=merge_first_turn(event, verified, sources.head, None, (), nonce),
        labels=("findings",),
    )


def _grounded(
    row: BenchRow,
    sources: SourceText,
    old_lines: Mapping[str, Mapping[int, str]],
) -> tuple[str, int, int] | None:
    """The golden span's own lines, read from the tree the verify step
    checks: the head's lines on the right side, the diff's removed lines
    by their old-file numbers on the left. The span's boundary blank
    lines and the citation bounds are normalized together -- the
    evidence is trimmed and the bounds move with it -- so a golden whose
    span starts or ends on blank lines is checked at the span its text
    actually quotes, not refused by a trim the citation never learned
    about. None when the span grounds on nothing -- the path is absent,
    the span runs past what the tree carries, a left-side span names a
    line that is not a removed line, or every line it names is blank --
    which is the quote check's own honest refusal, named in the
    row's outcome rather than smothered under a prose quote."""
    start, end = row.line_start, row.line_end
    if start is None or end is None or start < 1 or end < start:
        return None
    if row.side == RIGHT:
        lines = sources.head.get(row.path)
        if lines is None or end > len(lines):
            return None
        span = lines[start - 1 : end]
    else:
        file_lines = old_lines.get(row.path)
        if file_lines is None or any(
            line not in file_lines for line in range(start, end + 1)
        ):
            return None
        span = tuple(file_lines[line] for line in range(start, end + 1))
    lead = 0
    while lead < len(span) and not span[lead].strip():
        lead += 1
    tail = len(span)
    while tail > lead and not span[tail - 1].strip():
        tail -= 1
    if lead == tail:
        # Every line the span names is blank: the evidence quotes
        # nothing, and the refusal stands.
        return None
    evidence = "\n".join(span[lead:tail])
    return evidence, start + lead, start + tail - 1


def _mixed_left_span(row: BenchRow, old_lines: Mapping[str, Mapping[int, str]]) -> bool:
    """Whether a left-side span names at least one removed line of its
    path and at least one line that is not a removed line there."""
    start, end = row.line_start, row.line_end
    if row.side == RIGHT or start is None or end is None:
        return False
    file_lines = old_lines.get(row.path, {})
    # Counted over the diff's removed lines, not over the span: the span's
    # width is the dataset row's to choose.
    removed = sum(1 for line in file_lines if start <= line <= end)
    return 0 < removed < end - start + 1


def old_lines_from_diff(diff: str) -> dict[str, dict[int, str]]:
    """Each path's removed lines by their old-file line number, from the
    diff's hunk headers: the left side's grounding. A renamed file is
    keyed under both sides of the rename, the way the quote check keys
    its removed runs (`quotes.sides_of`)."""
    old: dict[str, dict[int, str]] = {}
    for section in split_files(diff):
        sides = sides_of(section.path, section.text)
        numbered = _numbered_removed(section.text)
        for side in sides:
            merged = old.setdefault(side, {})
            merged.update(numbered)
    return old


def _numbered_removed(text: str) -> dict[int, str]:
    """The removed lines of one file section, numbered by their hunk
    headers: a `-` line takes the old side's running number, context
    advances it, a `+` line does not."""
    numbered: dict[int, str] = {}
    old_line = 0
    in_hunk = False
    for line in text.split("\n"):
        if line.startswith("@@ "):
            matched = _HUNK.match(line)
            if matched is not None:
                old_line = int(matched.group(1))
                in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("-"):
            numbered[old_line] = line[1:]
            old_line += 1
        elif line.startswith(("+", "\\")):
            continue
        elif line.startswith(" ") or line == "":
            old_line += 1
    return numbered


def _kept(outcome: RowOutcome, kept: set[str], merged_into: Mapping[str, str]) -> bool:
    if not outcome.verified:
        return False
    row_id = outcome.row.row_id
    return merged_into.get(row_id, row_id) in kept


def _drop_reason(
    outcome: RowOutcome, kept: set[str], drop_reasons: Mapping[str, str]
) -> str:
    if not outcome.verified:
        # Two different refusals hide under not-verified: a span the
        # tree cannot ground (the caller's own text names it), and a
        # grounded span the quote check itself refused -- whose reason
        # is the check's, never the ungrounded one.
        if outcome.grounded:
            return outcome.check_reason
        return _ungrounded_reason(outcome.row, outcome.mixed_span)
    if outcome.row.row_id not in kept:
        return drop_reasons.get(outcome.row.row_id, "")
    return ""


def _ungrounded_reason(row: BenchRow, mixed_span: bool) -> str:
    if row.side == RIGHT:
        return (
            "the golden's span grounds on nothing in the head tree -- the "
            "path is absent, the span runs past the file, or every line it "
            "names is blank"
        )
    if mixed_span:
        return (
            "the golden's span is a mixed left-side span -- some of the "
            "lines it names are among the diff's removed lines and others "
            "are not, and a left-side span grounds only when every line it "
            "names is a removed line"
        )
    return (
        "the golden's span grounds on nothing among the diff's removed "
        "lines -- the path has no removed line in the diff, no line the "
        "span names is a removed line, or every line it names is blank"
    )


def _golden_finding(row: BenchRow, evidence: str, start: int, end: int) -> Finding:
    """The golden comment as the lens contract's finding: the comment's
    own prose as the statement -- what the verify call judges -- and the
    span's grounded lines as the evidence quote -- what the quote check
    verifies, at the span the grounding normalized the citation to --
    under the harness's neutral severity, since the verify step judges
    the evidence, not the grade."""
    return Finding(
        location=LineRange(row.path, start, end),
        severity=Severity.MINOR,
        valence=Valence.DEFECT,
        route=Route.ENG,
        attribution=Attribution.INTRODUCED,
        finding=row.note,
        fix="",
        evidence=evidence,
    )


def _verify(
    minted: Sequence[MintedFinding],
    event: PrEvent,
    sources: SourceText,
    model: ModelProvider,
    nonce: str,
) -> tuple[set[str], dict[str, str], dict[str, str], str, bool, str]:
    """The verify call over the verified minted findings.

    Returns the kept ids, each filtered id's own reason (a drop
    proposal's, or the merge a cluster folded it into), each merged id's
    representative, the refusal when
    the reply did not reconcile, whether the call ran at all, and the
    named reason it did not. The findings go as the merge turn's own
    data block; the reply is untrusted model output reconciled by the
    controller's own rules. A refused reply keeps every finding and
    names itself: fail closed is the review's own rule, and the harness
    inherits it."""
    verified = [finding for finding in minted if finding.verified]
    if not verified:
        not_run = (
            "no golden survived the quote check, so there was nothing for "
            "the verify call to judge"
        )
        return (
            set(),
            {},
            {},
            "",
            False,
            not_run,
        )
    reply = model.complete(_verify_prompt(verified, event, sources, nonce))
    try:
        parsed = parse_merge_reply(reply)
        kept, result = reconcile(parsed, verified)
    except ContractError as exc:
        return {finding.id for finding in verified}, {}, {}, str(exc), True, ""
    drops = {
        identifier: text.removeprefix(DROP_PREFIX).strip()
        for identifier, text in result.proposals
        if text.startswith(DROP_PREFIX)
    }
    merged_into = {
        member: representative
        for representative, members in result.merged
        for member in members
    }
    reasons = {
        member: f"merged into finding {representative}"
        for member, representative in merged_into.items()
    }
    kept_ids = {finding.id for finding in kept if finding.id not in drops}
    return kept_ids, {**reasons, **drops}, merged_into, "", True, ""


def _score(
    outcomes: Sequence[RowOutcome],
    refusal: str,
    skipped: Sequence[Mapping[str, str]],
    called: bool,
    not_run: str,
) -> dict[str, Any]:
    counts = dict.fromkeys(
        (
            "kept_correct",
            "kept_incorrect",
            "dropped_correct",
            "dropped_incorrect",
            "merged_correct",
            "merged_incorrect",
        ),
        0,
    )
    for outcome in outcomes:
        counts[outcome.outcome] += 1
    # The rates read each row's fate, so a merged row counts as what became
    # of the golden it was merged into.
    kept = [outcome for outcome in outcomes if outcome.kept]
    correct = [outcome for outcome in outcomes if outcome.label == CORRECT]
    kept_correct = sum(1 for outcome in correct if outcome.kept)
    report = {
        "mode": "verification-only",
        "rows_scored": len(outcomes),
        "rows_skipped": [dict(row) for row in skipped],
        # The call's state is its own fact: applied when it ran and its
        # reply reconciled, never true because it never ran.
        "verify_call_applied": called and not refusal,
        "refusal": refusal,
        # The review offers its merge call read-only tools over the head
        # tree first. This step never does, so its numbers describe the
        # review's tool-less fallback call.
        "tool_loop_ran": False,
        "outcomes": counts,
        # The ungrounded left-side goldens whose spans mix removed lines
        # with lines the diff does not remove, by row id: their own gap
        # class, counted among the dropped outcomes above like every
        # other ungrounded golden.
        "mixed_left_spans": [
            outcome.row.row_id for outcome in outcomes if outcome.mixed_span
        ],
        # Of the comments the step kept, the share that are real
        # findings; and of the real findings, the share that survived.
        "filter_precision": _ratio(kept_correct, len(kept)),
        "survivor_recall": _ratio(kept_correct, len(correct)),
        "rows": [
            {
                "row_id": outcome.row.row_id,
                "label": outcome.label,
                "verified": outcome.verified,
                "quote_source": outcome.quote_source,
                "outcome": outcome.outcome,
                "drop_reason": outcome.drop_reason,
            }
            for outcome in outcomes
        ],
    }
    if not_run:
        report["not_run"] = not_run
    return report


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)
