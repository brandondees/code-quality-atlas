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
findings go to `synthesis.merge_turn` and `reconcile` with the review's
model.

Three ways a finding leaves the kept set, each with its own reason and
none deleted silently: the quote check refused its span (the
controller's own gate -- the controller mints only findings whose
quoted evidence holds); the verify call proposed the drop; or the
verify call merged it away into a surviving representative. The report
carries every scored row with its outcome and the reason, and the four
outcomes the labels read:

- kept on a correct-labeled golden: the verify step kept a real finding;
- kept on an incorrect-labeled golden: the bad comment got through;
- dropped on a correct-labeled golden: the step lost a real finding;
- dropped on an incorrect-labeled golden: the step caught it.

The mode runs offline against a scripted model; the real merge call is
the operator's, the same way the review's own is. The verify call makes
no spend accounting in this mode -- the calls go through the bare
provider port, not the review's budget -- which is a known gap, not a
decision.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.aacr import verify_skip_reason
from atlas_reviewer.bench_key import CORRECT, RIGHT, BenchRow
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
    Verified,
    check_quote,
)
from atlas_reviewer.synthesis import (
    DROP_PROPOSAL_PREFIX,
    findings_block,
    merge_system,
    merge_turn,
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


class ScriptedVerifyModel:
    """The offline verify call: drops exactly the ids its script names,
    whatever the merge turn asks -- the same shape the review's own
    scripted models keep. The probe's offline mode and the tests both
    drive it; no network, no key."""

    name = "scripted-verify"

    def __init__(self, drops: Mapping[str, str]) -> None:
        self.drops = dict(drops)
        self.prompts: list[Prompt] = []

    def complete(self, prompt: Prompt) -> str:
        self.prompts.append(prompt)
        dispositions = [
            {"id": row_id, "action": "drop", "reason": reason}
            for row_id, reason in self.drops.items()
        ]
        return json.dumps({"dispositions": dispositions})

    def usage_lines(self) -> tuple[str, ...]:
        return (
            f"scripted verify: {len(self.prompts)} prompt(s) seen, no model calls, $0.00",
        )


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
    drop_reason: str = ""

    @property
    def label(self) -> str:
        return self.row.label

    @property
    def outcome(self) -> str:
        if self.kept:
            return "kept_correct" if self.label == CORRECT else "kept_incorrect"
        return "dropped_correct" if self.label == CORRECT else "dropped_incorrect"


def verify_rows(
    rows: Sequence[BenchRow],
    event: PrEvent,
    sources: SourceText,
    model: ModelProvider,
    nonce: str,
    diff: str = "",
) -> dict[str, Any]:
    """The rows through the quote check and the verify call, scored
    against the labels.

    Rows the quote check cannot grade -- outside the Python slice, no
    line span -- are skipped here with their reason. A left-side span is
    not a gap here: with the diff's old-side line numbers, the golden's
    span grounds on the removed lines the same way a right-side span
    grounds on the head's. A golden whose span grounds on nothing -- a
    path the head tree does not carry, a span that runs past the file,
    removed lines the diff does not hold -- is unverified with that
    named, and never reaches the verify call. The merge call's reply is
    the model's own; a reply the controller refuses fails closed --
    nothing is filtered further, the report names the refusal, and the
    survivors are the findings the quote check verified."""
    old_lines = old_lines_from_diff(diff)
    in_scope = [row for row in rows if verify_skip_reason(row) is None]
    skipped = [
        {"row_id": row.row_id, "reason": reason}
        for row, reason in ((row, verify_skip_reason(row)) for row in rows)
        if reason is not None
    ]
    outcomes: list[RowOutcome] = []
    minted: list[MintedFinding] = []
    for row in in_scope:
        evidence = _grounded(row, sources, old_lines)
        finding = _golden_finding(row, evidence or "")
        check: QuoteCheck | None = (
            None if evidence is None else check_quote(finding, sources)
        )
        verified = isinstance(check, Verified)
        if check is not None:
            minted.append(
                MintedFinding(
                    id=row.row_id,
                    lens=LENS,
                    finding=finding,
                    verified=isinstance(check, Verified),
                    source=(
                        str(check.source)
                        if isinstance(check, Verified)
                        else "not verified"
                    ),
                    problem=(
                        ""
                        if isinstance(check, Verified)
                        else "the quote check did not verify it"
                    ),
                    drift=check.drift if isinstance(check, Verified) else 0,
                )
            )
        outcomes.append(
            RowOutcome(
                row=row,
                verified=verified,
                quote_source=(
                    str(check.source)
                    if isinstance(check, Verified)
                    else ("not grounded" if check is None else "not verified")
                ),
                kept=False,
            )
        )
    kept, drop_reasons, refusal, called, not_run = _verify(minted, event, model, nonce)
    final = tuple(
        RowOutcome(
            row=outcome.row,
            verified=outcome.verified,
            quote_source=outcome.quote_source,
            kept=_kept(outcome, kept),
            drop_reason=_drop_reason(outcome, kept, drop_reasons),
        )
        for outcome in outcomes
    )
    return _score(final, refusal, skipped, called, not_run)


def _grounded(
    row: BenchRow,
    sources: SourceText,
    old_lines: Mapping[str, Mapping[int, str]],
) -> str | None:
    """The golden span's own lines, read from the tree the verify step
    checks: the head's lines on the right side, the diff's removed lines
    by their old-file numbers on the left. None when the span grounds on
    nothing -- the path is absent, or the span runs past what the tree
    carries -- which is the quote check's own honest refusal, named in
    the row's outcome rather than smothered under a prose quote."""
    start, end = row.line_start, row.line_end
    if start is None or end is None or start < 1 or end < start:
        return None
    if row.side == RIGHT:
        lines = sources.head.get(row.path)
        if lines is None or end > len(lines):
            return None
        return "\n".join(lines[start - 1 : end])
    file_lines = old_lines.get(row.path)
    if file_lines is None or any(
        line not in file_lines for line in range(start, end + 1)
    ):
        return None
    return "\n".join(file_lines[line] for line in range(start, end + 1))


def old_lines_from_diff(diff: str) -> dict[str, dict[int, str]]:
    """Each path's removed lines by their old-file line number, from the
    diff's hunk headers: the left side's grounding. A renamed file is
    keyed under both sides of the rename, the way the quote check keys
    its removed runs."""
    old: dict[str, dict[int, str]] = {}
    for section in split_files(diff):
        sides = _sides(section.path, section.text)
        numbered = _numbered_removed(section.text)
        for side in sides:
            merged = old.setdefault(side, {})
            merged.update(numbered)
    return old


def _sides(path: str, text: str) -> tuple[str, ...]:
    header = text.split("\n@@ ", 1)[0].split("\n")
    old = next(
        (
            line.removeprefix(prefix)
            for line in header
            for prefix in ("rename from ", "--- a/")
            if line.startswith(prefix)
        ),
        None,
    )
    return (path,) if old is None or old == path else (path, old)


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


def _kept(outcome: RowOutcome, kept: set[str]) -> bool:
    if not outcome.verified:
        return False
    return outcome.row.row_id in kept


def _drop_reason(
    outcome: RowOutcome, kept: set[str], drop_reasons: Mapping[str, str]
) -> str:
    if not outcome.verified:
        return _ungrounded_reason(outcome.row)
    if outcome.row.row_id not in kept:
        return drop_reasons.get(outcome.row.row_id, "")
    return ""


def _ungrounded_reason(row: BenchRow) -> str:
    if row.side == RIGHT:
        return "the golden's span is not in the head tree, or runs past it"
    return "the golden's span is not among the diff's removed lines"


def _golden_finding(row: BenchRow, evidence: str) -> Finding:
    """The golden comment as the lens contract's finding: the comment's
    own prose as the statement -- what the verify call judges -- and the
    span's grounded lines as the evidence quote -- what the quote check
    verifies -- under the harness's neutral severity, since the verify
    step judges the evidence, not the grade."""
    start = row.line_start if row.line_start is not None else 1
    end = row.line_end if row.line_end is not None else start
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
    model: ModelProvider,
    nonce: str,
) -> tuple[set[str], dict[str, str], str, bool, str]:
    """The verify call over the verified minted findings.

    Returns the kept ids, each filtered id's own reason (a drop
    proposal's, or the merge a cluster folded it into), the refusal when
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
            "",
            False,
            not_run,
        )
    block = findings_block(verified)
    prompt = Prompt(
        system=merge_system(nonce),
        user=merge_turn(event, block, None, (), nonce),
        labels=(block.label,),
    )
    reply = model.complete(prompt)
    try:
        parsed = parse_merge_reply(reply)
        kept, result = reconcile(parsed, verified)
    except ContractError as exc:
        return {finding.id for finding in verified}, {}, str(exc), True, ""
    drops = {
        identifier: text.removeprefix(DROP_PREFIX).strip()
        for identifier, text in result.proposals
        if text.startswith(DROP_PREFIX)
    }
    merged = {
        member: f"merged into finding {representative}"
        for representative, members in result.merged
        for member in members
    }
    kept_ids = {finding.id for finding in kept if finding.id not in drops}
    return kept_ids, {**merged, **drops}, "", True, ""


def _score(
    outcomes: Sequence[RowOutcome],
    refusal: str,
    skipped: Sequence[Mapping[str, str]],
    called: bool,
    not_run: str,
) -> dict[str, Any]:
    counts = {
        name: 0
        for name in (
            "kept_correct",
            "kept_incorrect",
            "dropped_correct",
            "dropped_incorrect",
        )
    }
    for outcome in outcomes:
        counts[outcome.outcome] += 1
    kept = counts["kept_correct"] + counts["kept_incorrect"]
    correct = counts["kept_correct"] + counts["dropped_correct"]
    report = {
        "mode": "verification-only",
        "rows_scored": len(outcomes),
        "rows_skipped": [dict(row) for row in skipped],
        # The call's state is its own fact: applied when it ran and its
        # reply reconciled, never true because it never ran.
        "verify_call_applied": called and not refusal,
        "refusal": refusal,
        "outcomes": counts,
        # Of the comments the step kept, the share that are real
        # findings; and of the real findings, the share that survived.
        "filter_precision": _ratio(counts["kept_correct"], kept),
        "survivor_recall": _ratio(counts["kept_correct"], correct),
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
