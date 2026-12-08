# SPDX-License-Identifier: MIT
"""The verification-only mode (issue #886): the benchmark's graded
comments fed through the verify step as if lenses had reported them,
and what survives scored against the labels.

Each golden comment becomes a finding in the lens contract's own shape
-- the comment's text as the evidence quote, its file and line span as
the location -- and goes through the same gates a lens finding goes
through. First the quote check (`quotes.check_quote`, against the pull
request's head tree and diff), which is where the controller mints only
the findings whose quoted evidence holds; a comment that does not verify
is dropped with the quote check's own reason. The verified ones then go
to the merge/verify call (`synthesis.merge_turn` and `reconcile`) with
the review's model, and a drop proposal there is this harness's second
filter: the verify call's judgment that the evidence does not hold up.

Nothing is deleted silently. The report carries every scored row with
its outcome and the reason it dropped, and the four outcomes the labels
read:

- kept on a correct-labeled golden: the verify step kept a real finding;
- kept on an incorrect-labeled golden: the bad comment got through;
- dropped on a correct-labeled golden: the step lost a real finding;
- dropped on an incorrect-labeled golden: the step caught it.

The mode runs offline against a scripted model; the real merge call is
the operator's, the same way the review's own is.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.aacr import verify_skip_reason
from atlas_reviewer.bench_key import CORRECT, BenchRow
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
)
from atlas_reviewer.synthesis import (
    findings_block,
    merge_system,
    merge_turn,
    parse_merge_reply,
    reconcile,
)

LENS = "aacr-golden"
"""The verify harness's own lens attribution: the golden comment did not
come from a lens, and the report says which rows it fed."""

DROP_PREFIX = "merge proposal: drop"
"""How `synthesis.reconcile` renders a drop proposal on the result; the
scorer reads it back to name the dropped rows."""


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
) -> dict[str, Any]:
    """The rows through the quote check and the verify call, scored
    against the labels.

    Rows the quote check cannot grade -- outside the Python slice, no
    line span -- are skipped here with their reason. A left-side span is
    not a gap here: the quote check verifies a left-side comment's
    evidence against the diff's removed lines, which the head-side span
    rule cannot see. The
    merge call's reply is the model's own; a reply the controller
    refuses fails closed -- nothing is filtered further, the report
    names the refusal, and the survivors are the findings the quote
    check verified."""
    in_scope = [row for row in rows if verify_skip_reason(row) is None]
    skipped = [
        {"row_id": row.row_id, "reason": reason}
        for row, reason in ((row, verify_skip_reason(row)) for row in rows)
        if reason is not None
    ]
    findings = [(row, _golden_finding(row)) for row in in_scope]
    quote_results = [(row, check_quote(finding, sources)) for row, finding in findings]
    minted = [
        MintedFinding(
            id=row.row_id,
            lens=LENS,
            finding=finding,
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
        for (row, finding), check in zip(
            findings, (check for _, check in quote_results)
        )
    ]
    kept, drops, refusal = _verify(minted, event, model, nonce)
    outcomes = tuple(
        RowOutcome(
            row=row,
            verified=isinstance(check, Verified),
            quote_source=(
                str(check.source) if isinstance(check, Verified) else "not verified"
            ),
            kept=_kept(row, check, kept),
            drop_reason=_drop_reason(row, check, kept, drops),
        )
        for row, check in quote_results
    )
    return _score(outcomes, refusal, skipped)


def _kept(row: BenchRow, check: QuoteCheck, kept: set[str]) -> bool:
    if not isinstance(check, Verified):
        return False
    return row.row_id in kept


def _drop_reason(
    row: BenchRow, check: QuoteCheck, kept: set[str], drops: Mapping[str, str]
) -> str:
    if isinstance(check, Unverified):
        return check.reason
    if row.row_id not in kept:
        return drops.get(row.row_id, "")
    return ""


def _golden_finding(row: BenchRow) -> Finding:
    """The golden comment as the lens contract's finding: the comment's
    own text as the statement and the evidence quote, its file and span
    as the location, and the harness's neutral severity -- the verify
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
        evidence=row.note,
    )


def _verify(
    minted: Sequence[MintedFinding],
    event: PrEvent,
    model: ModelProvider,
    nonce: str,
) -> tuple[set[str], dict[str, str], str]:
    """The verify call over the verified minted findings.

    Returns the kept ids, each dropped id's own reason, and the refusal
    when the reply did not reconcile. The findings go as the merge
    turn's own data block; the reply is untrusted model output
    reconciled by the controller's own rules. A refused reply keeps
    every finding and names itself: fail closed is the review's own
    rule, and the harness inherits it."""
    verified = [finding for finding in minted if finding.verified]
    if not verified:
        return set(), {}, ""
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
        return {finding.id for finding in verified}, {}, str(exc)
    drops = {
        identifier: text.removeprefix(DROP_PREFIX).strip()
        for identifier, text in result.proposals
        if text.startswith(DROP_PREFIX)
    }
    kept_ids = {finding.id for finding in kept if finding.id not in drops}
    return kept_ids, drops, ""


def _score(
    outcomes: Sequence[RowOutcome],
    refusal: str,
    skipped: Sequence[Mapping[str, str]],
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
    return {
        "mode": "verification-only",
        "rows_scored": len(outcomes),
        "rows_skipped": [dict(row) for row in skipped],
        "verify_call_applied": not refusal,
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


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)
