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
  set the report reads recall: the share of correct goldens that at
  least one verified finding sat inside.
- **The benchmark's own published metric** is computed by the
  benchmark's own judge prompt and model at a pinned dataset and judge
  version -- the judge port itself arrives with the verification-only
  slice -- and the vendor's metric is never recomputed
  with a different judge.

External benchmark results are informational and never gate a merge:
the report carries no gate field at all, and says so where a reader
would look for one. Rows the scorer leaves out are named with the
reason -- the Python slice's scope, a left-side span, no line span, a
golden annotated at a commit the run did not review -- so the report
says which rows were scored and why the others were not, and each run's
head commit is recorded beside the dataset's revision.

The cost readout per review -- dollars, tokens, wall time -- comes from
the run file's own recorded usage, the same fields the parity gate's
report reads.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.aacr import skip_reason
from atlas_reviewer.bench_key import CORRECT, BenchRow, hits
from atlas_reviewer.parity_key import CitedFinding, ParityRun

GATE_POLICY = "none -- external benchmark results never gate a merge"


@dataclass(frozen=True)
class BenchRun:
    """One recorded review of one benchmark pull request.

    ``findings`` are the review's verified findings in the parity run
    file's candidate shape; ``head_sha`` is the commit the run reviewed;
    ``cost_usd``, ``input_tokens``, ``output_tokens`` and
    ``wall_seconds`` are the run's own recorded usage, None when the run
    recorded none.
    """

    name: str
    pr: int
    findings: tuple[CitedFinding, ...]
    head_sha: str = ""
    cost_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    wall_seconds: float | None = None


def score_run(run: BenchRun, rows: Sequence[BenchRow], version: str) -> dict[str, Any]:
    """One run against one dataset version's rows for its pull request.

    The rows are one version's records for the run's pull request,
    already parsed; the run's findings are graded against them with the
    span rule. A golden annotated at a commit the run did not review is
    skipped with that reason -- a span graded against the wrong tree is
    not a measurement. The result names the scored rows, the skipped
    ones with their reasons, the unattributed findings, the run's own
    commit, and the run's cost readout."""
    in_scope, skipped = _split_rows(run, rows)
    correct = [row for row in in_scope if row.label == CORRECT]
    incorrect = [row for row in in_scope if row.label != CORRECT]
    correct_hits, correct_covered = _grade(correct, run.findings)
    incorrect_hits, _incorrect_covered = _grade(incorrect, run.findings)
    graded = len(correct_hits) + len(incorrect_hits)
    return {
        "run": run.name,
        "pr": run.pr,
        "head_sha": run.head_sha,
        "dataset_version": version,
        "own_score": {
            "rule": "verified span inside the golden span (parity_key.span_contains)",
            "rows_scored": len(in_scope),
            "correct_rows": len(correct),
            "incorrect_rows": len(incorrect),
            "correct_rows_covered": correct_covered,
            "hits_on_correct": len(correct_hits),
            "hits_on_incorrect": len(incorrect_hits),
            "unattributed_findings": _unattributed(
                run.findings, correct_hits, incorrect_hits
            ),
            # Of the findings the golden set can grade, the share on a
            # correct golden. None when nothing was graded: an empty
            # set's precision is not a zero. Recall is row-based: a
            # golden is covered when at least one finding sits inside
            # it, however many findings did.
            "precision_on_graded": _ratio(len(correct_hits), graded),
            "recall_on_correct": _ratio(correct_covered, len(correct)),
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
    vendor: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The eval report over the scored runs. Informational by
    construction: there is no gate field to read, and ``gate_policy``
    says     so where a reader would look for one. ``runs_skipped`` names
    the recorded runs the version has no rows for, with the reason.
    ``vendor`` is the published metric's section, present whenever the
    caller has one: when the benchmark's own judge ran it carries the
    metric -- the second of the two numbers the report keeps side by
    side, never blended into the span-graded one -- and when no judge is
    configured it carries a `not_run` reason instead, so an uncomputed
    number is named, never read as a zero."""
    own = [row["own_score"] for row in scored]
    head_shas = sorted({row["head_sha"] for row in scored if row["head_sha"]})
    payload = {
        "informational": True,
        "gate_policy": GATE_POLICY,
        "dataset_version": dataset_version,
        "dataset_revision": dataset_revision,
        "run_head_shas": head_shas,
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
    if vendor is not None:
        payload["vendor_metric"] = dict(vendor)
    return payload


def run_from_parity(run: ParityRun) -> BenchRun:
    """The parity loader's run record as a bench run: the findings, the
    reviewed commit and the recorded usage carry over unchanged."""
    return BenchRun(
        name=run.name,
        pr=run.pr,
        findings=run.findings,
        head_sha=run.head_sha,
        cost_usd=run.cost_usd,
        input_tokens=run.input_tokens,
        output_tokens=run.output_tokens,
        wall_seconds=run.wall_seconds,
    )


def _split_rows(
    run: BenchRun, rows: Sequence[BenchRow]
) -> tuple[tuple[BenchRow, ...], list[tuple[BenchRow, str]]]:
    in_scope: list[BenchRow] = []
    skipped: list[tuple[BenchRow, str]] = []
    for row in rows:
        reason = skip_reason(row)
        if reason is None and row.head_commit and row.head_commit != run.head_sha:
            reason = (
                f"the golden was annotated at {row.head_commit}, the run "
                f"reviewed {run.head_sha}"
            )
        if reason is None:
            in_scope.append(row)
        else:
            skipped.append((row, reason))
    return tuple(in_scope), skipped


def _grade(
    rows: Sequence[BenchRow], findings: Sequence[CitedFinding]
) -> tuple[tuple[int, ...], int]:
    """One label's grade: every verified finding whose span sits inside
    any of the label's golden spans is a hit on that label -- several
    findings inside one golden are several hits, not one -- and a
    golden with at least one hit is covered, which is what recall
    counts. Each call grades one label's rows on its own, so a finding
    that sits inside overlapping goldens of different labels counts for
    both: the two labels' hit counts are kept separate, never summed
    into one attribution. Returns the hit findings' indexes, once each,
    and the covered goldens' count."""
    hit: list[int] = []
    covered = 0
    for row in rows:
        row_hits = [
            index
            for index, finding in enumerate(findings)
            if finding.verified
            and hits(row, finding.path, finding.line, finding.end_line)
        ]
        if row_hits:
            covered += 1
            hit.extend(row_hits)
    return tuple(dict.fromkeys(hit)), covered


def _unattributed(
    findings: Sequence[CitedFinding],
    correct_hits: Sequence[int],
    incorrect_hits: Sequence[int],
) -> int:
    claimed = set(correct_hits) | set(incorrect_hits)
    return len(findings) - len(claimed)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 4)
