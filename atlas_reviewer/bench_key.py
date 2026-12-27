# SPDX-License-Identifier: MIT
"""Key records for external review benchmarks, beside the parity key.

The parity key grades atlas's own protocol findings against reviews of
this repo. An external benchmark -- AACR-Bench today (issue #886), a
second dataset later -- grades against someone else's ground truth. The
two stay apart: a benchmark's rows are loaded into the record shape
here, and nothing in `parity_key.py` reads or mixes them.

A row is one graded review comment: the file it anchors, the line span
it covers, the diff side it sits on, the comment's text and its label.
The shape is deliberately dataset-agnostic so a second benchmark plugs
in by filling the same records; only the parser is dataset-specific.

Grading reuses the parity gate's own span rule (`parity_key.span_contains`):
a candidate counts against a row only when the candidate is verified,
line-numbered, and its span sits inside the row's span. Nothing greps
marker words.

The snapshot-side helper here keeps a benchmark fixture from leaking its
own answers: a snapshot built for a benchmark pull request is cut off
before the first review remark, so the golden comments never reach the
reviewed model.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from atlas_reviewer.eval_harness import EvalFormatError
from atlas_reviewer.parity_key import Span, span_contains
from atlas_reviewer.snapshot import utc_z

CORRECT = "correct"
INCORRECT = "incorrect"
RIGHT = "right"
LEFT = "left"


class RowParser(Protocol):
    """The dataset-specific half: one raw row, parsed or refused."""

    def __call__(
        self, raw: Mapping[str, object], name: str, index: int
    ) -> BenchRow: ...


@dataclass(frozen=True)
class BenchRow:
    """One graded benchmark comment, the shape every adapter fills.

    ``side`` is the diff side the comment anchors on: ``right`` names the
    head's lines, ``left`` the lines the pull request removes. ``label``
    is the benchmark's own grade of the comment, ``correct`` or
    ``incorrect``. ``head_commit`` is the revision the row was annotated
    at -- the dataset's ``pr_target_commit``, and the head a snapshot
    build of this row's pull request is taken at; ``base_commit`` is the
    dataset's ``pr_source_commit``, the pull request's source side.
    ``language`` is the row's project language.
    """

    dataset: str
    version: str
    row_id: str
    pr: int
    repo: str
    path: str
    side: str
    line_start: int | None
    line_end: int | None
    note: str
    label: str
    language: str
    category: str
    base_commit: str
    head_commit: str
    source_model: str


def load_rows(path: Path, parse: RowParser) -> tuple[BenchRow, ...]:
    """Every ``*.json`` file in ``path``, in file name order, through the
    parser. Each file holds one array of the dataset's own rows, every
    element an object; the parser refuses a row that does not conform. A
    file that is not an array, is not JSON, cannot be read, or carries a
    non-object element is refused, as is a directory with no JSON
    files."""
    if not path.is_dir():
        raise EvalFormatError(f"benchmark rows are not a directory: {path}")
    try:
        with os.scandir(path) as scan:
            files = sorted(
                path / entry.name
                for entry in scan
                if entry.name.endswith(".json") and entry.is_file()
            )
    except OSError as exc:
        raise EvalFormatError(f"benchmark rows cannot be read: {exc}") from exc
    if not files:
        raise EvalFormatError(f"benchmark rows have no JSON files: {path}")
    rows: list[BenchRow] = []
    for file in files:
        for index, item in enumerate(_read_array(file)):
            if not isinstance(item, dict):
                raise EvalFormatError(f"{file.name} rows[{index}] is not an object")
            rows.append(parse(item, file.name, index))
    return tuple(rows)


def _read_array(path: Path) -> list[object]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise EvalFormatError(f"{path.name} is not JSON: {exc}") from exc
    except (UnicodeDecodeError, OSError) as exc:
        raise EvalFormatError(f"{path.name} cannot be read: {exc}") from exc
    if not isinstance(payload, list):
        raise EvalFormatError(f"{path.name} is not an array of rows")
    return payload


def other_head_reason(row: BenchRow, head_sha: str) -> str | None:
    """Why a review of `head_sha` cannot be graded against this row, or
    None: the row was annotated at another commit, so its lines name
    another tree. Pull request numbers collide across the repositories a
    benchmark covers, and the commit tells those rows apart too (#1439)."""
    if not row.head_commit or row.head_commit == head_sha:
        return None
    return f"the golden was annotated at {row.head_commit}, the run reviewed {head_sha}"


def hits(row: BenchRow, path: str, line: int | None, end_line: int | None) -> bool:
    """The span rule, applied to one row: a placed candidate counts when
    its line-numbered span sits inside the row's span. Whether the
    candidate is verified is the caller's check (the scorer's), not this
    one's. A left-side row or a row without a span is not scorable and
    never takes a hit."""
    if row.side != RIGHT or row.line_start is None:
        return False
    return span_contains(
        Span(row.path, row.line_start, row.line_end), path, line, end_line
    )


_REMARK_FIELDS = ("submitted_at", "created_at")


def before_first_remark(
    reviews: Sequence[Mapping[str, object]],
    review_comments: Sequence[Mapping[str, object]],
) -> str | None:
    """The cutoff that keeps a benchmark snapshot free of its own answers:
    the earliest instant any review remark -- a review or a review
    comment -- was posted, in the snapshot builder's timestamp shape.
    The conversation comments do not set the cutoff: one posted before
    the first review comment cannot quote it, and the golden comments
    are the review remarks. Passing the instant as the build's
    ``cutoff`` makes the builder's own ``select_before`` drop every
    review, review comment and later conversation remark, so the golden
    comments never reach the reviewed model. None when the review
    listings carry no instant at all, which the caller reports rather
    than defaulting to an anchor-date cutoff: the default cutoff is the
    anchor push, which is after the comments a benchmark grades. A
    timestamp that does not parse is refused, never passed through: a
    value that survived unnormalized would read as an instant it is not
    and could leave every golden comment in the fixture."""
    earliest: str | None = None
    for listing in (reviews, review_comments):
        for remark in listing:
            for field in _REMARK_FIELDS:
                value = remark.get(field)
                if not isinstance(value, str) or not value:
                    continue
                if not _parseable(value):
                    raise EvalFormatError(
                        f"a review remark's {field} is not an ISO-8601 instant: {value}"
                    )
                instant = utc_z(value)
                if earliest is None or instant < earliest:
                    earliest = instant
    return earliest


def _parseable(instant: str) -> bool:
    try:
        datetime.fromisoformat(instant)
    except ValueError:
        return False
    return True


def ratio(numerator: int, denominator: int) -> float | None:
    """A benchmark report's rate, ``None`` when there is nothing to rate."""
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)
