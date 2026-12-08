# SPDX-License-Identifier: MIT
"""The benchmark scorer: a recorded review's findings against a
benchmark's golden comments, reported as information only.

Two numbers sit side by side (Brandon, 2026-12-07):

- **Our own score** is span-graded. A review finding counts against a
  golden comment only when it is verified, line-numbered, and its span
  sits inside the golden comment's span -- `parity_key.span_contains`,
  the same rule the parity gate grades with, never marker-word grepping.
  On a mixed set (correct and incorrect comments) the report reads
  precision from the attribution: of the findings the golden set can
  grade, the share that landed on a correct-labeled golden. A finding
  the golden set cannot grade stays unattributed -- the annotations
  grade their own comments, not every finding a review may raise -- and
  is counted separately, never as a false positive. On a positive-only
  set the report reads recall: the share of correct goldens at least one
  finding sat inside.
- **The benchmark's own published metric** is computed by the
  benchmark's own judge prompt and model, behind a port (`bench_judge`),
  at a pinned dataset and judge version. The vendor's metric is never
  recomputed with a different judge.

External benchmark results are informational and never gate a merge:
the report carries no gate verdict at all, and says so where a reader
would look for one. Rows the scorer leaves out are named with the
reason -- the Python slice's scope, a left-side span, no line span --
so the report says which rows were scored and why the others were not.

The cost readout per review -- dollars, tokens, wall time -- comes from
the run file's own recorded usage, the same fields the parity gate's
report reads.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.aacr import skip_reason
from atlas_reviewer.bench_key import CORRECT, BenchRow
from atlas_reviewer.parity_key import CitedFinding, ParityRun, Span, span_contains


@dataclass(frozen=True)
class BenchRun:
    """One recorded review of one benchmark pull request.

    ``findings`` are the review's verified findings in the parity run
    file's candidate shape; ``cost_usd``, ``input_tokens``,
    ``output_tokens`` and ``wall_seconds`` are the run's own recorded
    usage, None when the run recorded none.
    """

    name: str
    pr: int
    findings: tuple[CitedFinding, ...]
    cost_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    wall_seconds: float | None = None


def score_run(run: BenchRun, rows: Sequence[BenchRow], version: str) -> dict[str, Any]:
    """One run against one dataset version's rows for its pull request.

    The rows are one version's records for the run's pull request,
    already parsed; the run's findings are graded against them with the
    span rule. The result names the scored rows, the skipped ones with
    their reasons, the unattributed findings, and the run's cost
    readout."""
    in_scope, skipped = _split_rows(rows)
    correct = [row for row in in_scope if row.label == CORRECT]
    incorrect = [row for row in in_scope if row.label != CORRECT]
    attributed_correct = _attributions(correct, run.findings)
    attributed_incorrect = _attributions(incorrect, run.findings)
    graded = len(attributed_correct) + len(attributed_incorrect)
    return {
        "run": run.name,
        "pr": run.pr,
        "dataset_version": version,
        "own_score": {
            "rule": "verified span inside the golden span (parity_key.span_contains)",
            "rows_scored": len(in_scope),
            "correct_rows": len(correct),
            "incorrect_rows": len(incorrect),
            "hits_on_correct": len(attributed_correct),
            "hits_on_incorrect": len(attributed_incorrect),
            "unattributed_findings": _unattributed(
                run.findings, attributed_correct, attributed_incorrect
            ),
            # Of the findings the golden set can grade, the share on a
            # correct golden. None when nothing was graded: an empty
            # set's precision is not a zero.
            "precision_on_graded": _ratio(len(attributed_correct), graded),
            "recall_on_correct": _ratio(len(attributed_correct), len(correct)),
        },
        "rows_scored": [row.row_id for row in in_scope],
        "rows_skipped": [
            {"row_id": row.row_id, "reason": reason} for row, reason in skipped
        ],
        "cost_per_review": {
            "cost_usd": run.cost_usd,
            "input_tokens": run.input_tokens,
            "output_tokens": run.output_tokens,
            "wall_seconds": run.wall_seconds,
        },
    }


def report(
    scored: Sequence[Mapping[str, Any]],
    *,
    dataset_version: str,
    dataset_revision: str,
    runs_skipped: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """The eval report over the scored runs. Informational by
    construction: there is no gate field to read, and the report says
    so where a reader would look for one. ``runs_skipped`` names the
    recorded runs the version has no rows for, with the reason."""
    own = [row["own_score"] for row in scored]
    return {
        "informational": True,
        "gate": "none -- external benchmark results never gate a merge",
        "dataset_version": dataset_version,
        "dataset_revision": dataset_revision,
        "runs": len(scored),
        "runs_skipped": [dict(row) for row in runs_skipped],
        "totals": {
            "rows_scored": sum(int(row["rows_scored"]) for row in own),
            "hits_on_correct": sum(int(row["hits_on_correct"]) for row in own),
            "hits_on_incorrect": sum(int(row["hits_on_incorrect"]) for row in own),
            "unattributed_findings": sum(
                int(row["unattributed_findings"]) for row in own
            ),
            "rows_skipped": sum(len(row["rows_skipped"]) for row in scored),
        },
        "mean_precision_on_graded": _mean(
            [
                row["precision_on_graded"]
                for row in own
                if row["precision_on_graded"] is not None
            ]
        ),
        "mean_recall_on_correct": _mean(
            [
                row["recall_on_correct"]
                for row in own
                if row["recall_on_correct"] is not None
            ]
        ),
        "results": list(scored),
    }


def run_from_parity(run: ParityRun) -> BenchRun:
    """The parity loader's run record as a bench run: the findings and
    the recorded usage carry over unchanged."""
    return BenchRun(
        name=run.name,
        pr=run.pr,
        findings=run.findings,
        cost_usd=run.cost_usd,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        wall_seconds=run.wall_seconds,
    )


def _split_rows(
    rows: Sequence[BenchRow],
) -> tuple[tuple[BenchRow, ...], list[tuple[BenchRow, str]]]:
    in_scope: list[BenchRow] = []
    skipped: list[tuple[BenchRow, str]] = []
    for row in rows:
        reason = skip_reason(row)
        if reason is None:
            in_scope.append(row)
        else:
            skipped.append((row, reason))
    return tuple(in_scope), skipped


def _attributions(
    rows: Sequence[BenchRow], findings: Sequence[CitedFinding]
) -> tuple[int, ...]:
    """The findings' indexes attributed to one label's rows, in row
    order, each finding usable at most once across the whole call. A
    finding may attribute to both labels when two goldens of different
    labels share a span; the hit counts then both carry it, and the
    report keeps the two counts separate rather than pretending one
    finding was one grade."""
    taken: set[int] = set()
    attributed: list[int] = []
    for row in rows:
        if row.line_start is None:
            continue
        for index, finding in enumerate(findings):
            if index in taken or not finding.verified:
                continue
            if span_contains(
                Span(row.path, row.line_start, row.line_end),
                finding.path,
                finding.line,
                finding.end_line,
            ):
                taken.add(index)
                attributed.append(index)
                break
    return tuple(attributed)


def _unattributed(
    findings: Sequence[CitedFinding],
    attributed_correct: Sequence[int],
    attributed_incorrect: Sequence[int],
) -> int:
    claimed = set(attributed_correct) | set(attributed_incorrect)
    return len(findings) - len(claimed)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)
