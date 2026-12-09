# SPDX-License-Identifier: MIT
"""The AACR-Bench adapter (issue #886): one row of Alibaba Aone's
benchmark into a `bench_key.BenchRow`.

AACR-Bench grades real review comments on real pull requests: expert
annotators labeled each comment correct or incorrect, with the file, the
line span and the diff side it anchors. Version ``v1`` mixes correct and
incorrect comments -- the set that tests whether the verify step keeps
the real findings and drops the bad ones -- and version ``v2`` keeps
only correct comments, the set that tests recall.

The adapter parses and refuses; it does not score. The record goes to
`bench_key`, which grades with the parity gate's own span rule. The
dataset is fetched at eval time into a scratch directory with its
license kept alongside -- the fetcher and its command arrive later in
this stack -- and the checked-in fixture slice under ``fixtures/aacr/``
is a small hand-picked attribution-carrying subset only. The snapshots
dataset's own terms differ from the annotations dataset's, so no
snapshot content is checked in here.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from atlas_reviewer.bench_key import (
    CORRECT,
    INCORRECT,
    LEFT,
    RIGHT,
    BenchRow,
)
from atlas_reviewer.eval_harness import EvalFormatError

DATASET = "aacr-bench"
ANNOTATIONS_URL = "https://huggingface.co/datasets/Alibaba-Aone/aacr-bench"
SNAPSHOTS_URL = "https://huggingface.co/datasets/Alibaba-Aone/aacr-bench-repos"
# Brandon, 2026-12-07: the benchmark scores the Python slice first.
SLICE_LANGUAGES = frozenset({"Python"})
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "aacr"

_PULL_URL = re.compile(
    r"^https://github\.com/(?P<owner>[^/]+)/(?P<name>[^/]+)/pull/(?P<pr>\d+)$"
)
_VERSION = re.compile(r"^v\d+$")
_SIDES = frozenset({LEFT, RIGHT})


def parse_row(raw: Mapping[str, Any], name: str, index: int) -> BenchRow:
    """One dataset row as a record, or `EvalFormatError` naming the file
    and the index. Unknown extra fields are kept out silently: the
    dataset may grow fields, and the record needs only the ones it
    names. The version comes from the file's stem (``v1.json``)."""
    where = f"{name} rows[{index}]"
    version = _version_of(name)
    url = _text(raw.get("pr_url"), where, "pr_url")
    matched = _PULL_URL.fullmatch(url)
    if matched is None:
        raise EvalFormatError(f"{where} pr_url is not a GitHub pull request URL")
    note = _text(raw.get("note"), where, "note")
    path = _text(raw.get("path"), where, "path")
    side = raw.get("side")
    if not isinstance(side, str) or side not in _SIDES:
        raise EvalFormatError(f"{where} side must be left or right")
    label = _label(raw.get("label"), where)
    start, end = _span(raw.get("from_line"), raw.get("to_line"), where)
    language = _text(raw.get("project_main_language"), where, "project_main_language")
    return BenchRow(
        dataset=DATASET,
        version=version,
        row_id=_row_id(version, matched.group("pr"), path, side, start, end, note),
        pr=int(matched.group("pr")),
        repo=f"{matched.group('owner')}/{matched.group('name')}",
        path=path,
        side=str(side),
        line_start=start,
        line_end=end,
        note=note,
        label=label,
        language=language,
        category=_optional(raw.get("category"), where, "category"),
        base_commit=_optional(raw.get("pr_source_commit"), where, "pr_source_commit"),
        head_commit=_optional(raw.get("pr_target_commit"), where, "pr_target_commit"),
        source_model=_optional(raw.get("source_model"), where, "source_model"),
    )


def skip_reason(row: BenchRow) -> str | None:
    """Why the span scorer leaves this row out, or None when it scores.

    The Python slice first (Brandon, 2026-12-07); a left-side span names
    lines the pull request removes, which the head-side rule cannot see;
    a row without a line span has nothing to sit inside."""
    if row.side == LEFT and row.language in SLICE_LANGUAGES:
        return "the golden span sits on the diff's left side"
    return verify_skip_reason(row)


def verify_skip_reason(row: BenchRow) -> str | None:
    """Why the verification-only mode leaves this row out, or None.

    The quote check grades a comment's evidence wherever the diff puts
    it -- head lines on the right side, removed lines on the left -- so
    a left-side span is scorable here and is not the gap it is for the
    head-side span rule. The slice and the missing line span are the
    same gaps both modes name."""
    if row.language not in SLICE_LANGUAGES:
        return f"language {row.language} is outside the scored slice"
    if row.line_start is None:
        return "the golden carries no line span"
    return None


def _version_of(name: str) -> str:
    stem = name.removesuffix(".json")
    if _VERSION.fullmatch(stem) is None:
        raise EvalFormatError(f"{name} does not name a dataset version (v1, v2)")
    return stem


def _label(value: object, where: str) -> str:
    # A bool equals 1 and 0 (True == 1, False == 0): it is refused, not
    # graded, so a JSON true/false label cannot pose as a grade.
    if isinstance(value, bool):
        raise EvalFormatError(f"{where} label must be 1 (correct) or 0 (incorrect)")
    if value == 1:
        return CORRECT
    if value == 0:
        return INCORRECT
    raise EvalFormatError(f"{where} label must be 1 (correct) or 0 (incorrect)")


def _span(start: object, end: object, where: str) -> tuple[int | None, int | None]:
    if start is None and end is None:
        return None, None
    # The vendor's evaluation guide: "One supplied line endpoint fills
    # the other; reversed endpoints are reordered." The live v1 data
    # carries both shapes -- the FreeCAD rows carry to_line < from_line
    # -- so the span is completed and normalized instead of refusing the
    # row. A row with neither endpoint stays spanless: the vendor's
    # sentence names neither shape, and the scorer skips it.
    # Each supplied endpoint is checked under its own field name before
    # the fill, so a malformed to_line is not reported as from_line.
    first = None if start is None else _line(start, where, "from_line")
    last = None if end is None else _line(end, where, "to_line")
    if first is None:
        first = last
    elif last is None:
        last = first
    if first is None or last is None:
        return None, None
    return min(first, last), max(first, last)


def _line(value: object, where: str, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise EvalFormatError(f"{where} {field} must be a positive integer")
    return value


def _text(value: object, where: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvalFormatError(f"{where} {field} must be a non-empty string")
    return value


def _optional(value: object, where: str, field: str) -> str:
    """An optional field the dataset always serves as a string, empty
    where there is nothing to say (``source_model`` for a human
    comment): anything that is not a string is refused, not blanked."""
    if not isinstance(value, str):
        raise EvalFormatError(f"{where} {field} must be a string")
    return value


def _row_id(
    version: str,
    pr: str,
    path: str,
    side: str,
    start: int | None,
    end: int | None,
    note: str,
) -> str:
    digest = hashlib.sha256(
        "\x1f".join((pr, path, side, str(start), str(end), note)).encode("utf-8")
    ).hexdigest()[:12]
    return f"{DATASET}-{version}-p{pr}-{digest}"
