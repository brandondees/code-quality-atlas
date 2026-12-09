# SPDX-License-Identifier: MIT
"""The benchmark key records: the AACR adapter's parsing and skip rules,
the span-graded hit rule shared with the parity gate, and the
before-first-remark cutoff that keeps a benchmark snapshot free of its
own answers."""

import json
from pathlib import Path

import pytest

from atlas_reviewer import aacr, bench_key
from atlas_reviewer.aacr import FIXTURE_DIR
from atlas_reviewer.eval_harness import EvalFormatError

_ROW = {
    "project_main_language": "Python",
    "pr_url": "https://github.com/comfyanonymous/ComfyUI/pull/7952",
    "pr_source_commit": "924d771e18000f4cb223575189daa6d2c6c5a9c1",
    "pr_target_commit": "4936d01872b8719ede33f9a11dc8e898c33d39e4",
    "pr_change_line_count": 323,
    "pr_category": "New Feature Additions",
    "is_ai_comment": False,
    "note": "The newly added `normalize_path` function is unused.",
    "path": "comfy_extras/nodes_string.py",
    "side": "right",
    "source_model": "",
    "from_line": 5,
    "to_line": 5,
    "category": "Maintainability and Readability",
    "context": "Repo Level",
    "label": 1,
}


def _row(**over: object) -> dict[str, object]:
    body = dict(_ROW)
    body.update(over)
    return body


def test_parse_row_fills_the_record_from_the_dataset_fields():
    row = aacr.parse_row(_row(), "v1.json", 0)
    assert row.dataset == "aacr-bench"
    assert row.version == "v1"
    assert row.pr == 7952
    assert row.repo == "comfyanonymous/ComfyUI"
    assert row.path == "comfy_extras/nodes_string.py"
    assert (row.line_start, row.line_end) == (5, 5)
    assert row.side == bench_key.RIGHT
    assert row.label == bench_key.CORRECT
    assert row.language == "Python"
    assert row.head_commit == "4936d01872b8719ede33f9a11dc8e898c33d39e4"


def test_row_id_is_stable_across_loads_and_distinct_per_row():
    first = aacr.parse_row(_row(), "v1.json", 0)
    again = aacr.parse_row(_row(), "v1.json", 0)
    other = aacr.parse_row(_row(note="a different comment"), "v1.json", 1)
    assert first.row_id == again.row_id
    assert first.row_id != other.row_id
    assert first.row_id.startswith("aacr-bench-v1-p7952-")


def test_parse_row_refuses_a_label_that_is_not_one_or_zero():
    with pytest.raises(EvalFormatError, match="label must be 1"):
        aacr.parse_row(_row(label=2), "v1.json", 0)


def test_parse_row_refuses_a_boolean_label():
    """True equals 1 and False equals 0, so a JSON boolean would grade
    itself correct or incorrect; it is refused instead."""
    with pytest.raises(EvalFormatError, match="label must be 1"):
        aacr.parse_row(_row(label=True), "v1.json", 0)
    with pytest.raises(EvalFormatError, match="label must be 1"):
        aacr.parse_row(_row(label=False), "v1.json", 0)


def test_parse_row_refuses_a_side_that_is_not_left_or_right():
    with pytest.raises(EvalFormatError, match="side must be left or right"):
        aacr.parse_row(_row(side="middle"), "v1.json", 0)


def test_parse_row_refuses_an_unhashable_side_without_a_raw_type_error():
    with pytest.raises(EvalFormatError, match="side must be left or right"):
        aacr.parse_row(_row(side=["left"]), "v1.json", 0)
    with pytest.raises(EvalFormatError, match="side must be left or right"):
        aacr.parse_row(_row(side={"side": "left"}), "v1.json", 0)


def test_parse_row_refuses_an_optional_field_that_is_not_a_string():
    """The dataset serves every optional field as a string, empty where
    there is nothing to say; anything else is refused, not blanked."""
    with pytest.raises(EvalFormatError, match="source_model must be a string"):
        aacr.parse_row(_row(source_model=None), "v1.json", 0)
    with pytest.raises(EvalFormatError, match="category must be a string"):
        aacr.parse_row(_row(category=["Code Defect"]), "v1.json", 0)


def test_parse_row_refuses_a_pull_url_that_is_not_one():
    with pytest.raises(EvalFormatError, match="pull request URL"):
        aacr.parse_row(_row(pr_url="https://github.com/o/n/issues/5"), "v1.json", 0)


def test_parse_row_reorders_a_reversed_line_span():
    """The vendor's evaluation guide reorders reversed endpoints rather
    than refusing them (aacr-bench evaluation/README.md: the annotation
    carries the pair unordered) -- and the live v1 data has them, so the
    span normalizes to (min, max)."""
    row = aacr.parse_row(_row(from_line=9, to_line=4), "v1.json", 0)
    assert (row.line_start, row.line_end) == (4, 9)


def test_parse_row_fills_the_span_from_a_supplied_from_line():
    """The vendor's evaluation guide: "One supplied line endpoint fills
    the other" -- a row carrying only from_line grades the one-line
    span at it, instead of being refused for the missing to_line."""
    row = aacr.parse_row(_row(from_line=9, to_line=None), "v1.json", 0)
    assert (row.line_start, row.line_end) == (9, 9)


def test_parse_row_fills_the_span_from_a_supplied_to_line():
    """The fill runs the other way too: a row carrying only to_line
    grades the one-line span at it."""
    row = aacr.parse_row(_row(from_line=None, to_line=4), "v1.json", 0)
    assert (row.line_start, row.line_end) == (4, 4)


@pytest.mark.parametrize(
    ("from_line", "to_line", "field"),
    [(None, 0, "to_line"), (0, None, "from_line")],
)
def test_parse_row_names_the_endpoint_that_was_malformed(from_line, to_line, field):
    """A lone malformed endpoint is refused under its own field name.
    Fails on revert for the to_line case, where the missing from_line
    was filled from to_line before the check and the refusal named
    from_line."""
    with pytest.raises(EvalFormatError, match=f"{field} must be a positive integer"):
        aacr.parse_row(_row(from_line=from_line, to_line=to_line), "v1.json", 0)


def test_parse_row_refuses_a_file_that_does_not_name_a_version(tmp_path: Path):
    with pytest.raises(EvalFormatError, match="does not name a dataset version"):
        aacr.parse_row(_row(), "dataset.json", 0)


def test_load_rows_reads_every_json_file_through_the_adapter(tmp_path: Path):
    (tmp_path / "v1.json").write_text(json.dumps([_row()]), encoding="utf-8")
    (tmp_path / "v2.json").write_text(json.dumps([_row(label=0)]), encoding="utf-8")
    (tmp_path / "notes.txt").write_text("not a dataset file", encoding="utf-8")
    rows = bench_key.load_rows(tmp_path, aacr.parse_row)
    assert [(row.version, row.label) for row in rows] == [
        ("v1", bench_key.CORRECT),
        ("v2", bench_key.INCORRECT),
    ]


def test_load_rows_refuses_an_empty_directory(tmp_path: Path):
    with pytest.raises(EvalFormatError, match="no JSON files"):
        bench_key.load_rows(tmp_path, aacr.parse_row)


def test_load_rows_refuses_a_file_that_is_not_json(tmp_path: Path):
    (tmp_path / "v1.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(EvalFormatError, match="is not JSON"):
        bench_key.load_rows(tmp_path, aacr.parse_row)


def test_load_rows_refuses_a_file_that_is_not_an_array(tmp_path: Path):
    (tmp_path / "v1.json").write_text(json.dumps(_ROW), encoding="utf-8")
    with pytest.raises(EvalFormatError, match="not an array of rows"):
        bench_key.load_rows(tmp_path, aacr.parse_row)


def test_load_rows_refuses_a_non_object_element(tmp_path: Path):
    (tmp_path / "v1.json").write_text(
        json.dumps([_row(), "a bare string"]), encoding="utf-8"
    )
    with pytest.raises(EvalFormatError, match=r"v1\.json rows\[1\] is not an object"):
        bench_key.load_rows(tmp_path, aacr.parse_row)
    (tmp_path / "v1.json").write_text(json.dumps([42]), encoding="utf-8")
    with pytest.raises(EvalFormatError, match=r"rows\[0\] is not an object"):
        bench_key.load_rows(tmp_path, aacr.parse_row)


def test_skip_reason_names_the_python_slice_and_the_span_gaps():
    python = aacr.parse_row(_row(), "v1.json", 0)
    other = aacr.parse_row(_row(project_main_language="C++"), "v1.json", 0)
    left = aacr.parse_row(_row(side="left"), "v1.json", 0)
    unplaced = aacr.parse_row(_row(from_line=None, to_line=None), "v1.json", 0)
    assert aacr.skip_reason(python) is None
    assert "outside the scored slice" in (aacr.skip_reason(other) or "")
    assert "left side" in (aacr.skip_reason(left) or "")
    assert "no line span" in (aacr.skip_reason(unplaced) or "")


def test_hits_counts_only_a_verified_span_inside_the_golden_span():
    row = aacr.parse_row(_row(), "v1.json", 0)
    assert bench_key.hits(row, "comfy_extras/nodes_string.py", 5, 5)
    assert not bench_key.hits(row, "comfy_extras/nodes_string.py", 5, 7)
    assert not bench_key.hits(row, "comfy_extras/nodes_string.py", 4, 5)
    assert not bench_key.hits(row, "comfy/ldm/blocks.py", 5, 5)
    assert not bench_key.hits(row, "comfy_extras/nodes_string.py", None, 5)
    left = aacr.parse_row(_row(side="left"), "v1.json", 0)
    assert not bench_key.hits(left, "comfy_extras/nodes_string.py", 5, 5)


def test_fixture_slice_parses_whole_and_carries_both_labels():
    rows = bench_key.load_rows(FIXTURE_DIR, aacr.parse_row)
    labels = {row.label for row in rows}
    assert labels == {bench_key.CORRECT, bench_key.INCORRECT}
    versions = {row.version for row in rows}
    assert versions == {"v1", "v2"}


def test_before_first_remark_is_the_earliest_review_instant():
    reviews = [{"submitted_at": "2026-11-01T12:00:00Z"}]
    review_comments = [{"created_at": "2026-11-01T11:30:00+00:00"}]
    cutoff = bench_key.before_first_remark(reviews, review_comments)
    assert cutoff == "2026-11-01T11:30:00Z"


def test_before_first_remark_normalizes_offsets_before_comparing():
    cutoff = bench_key.before_first_remark(
        [{"submitted_at": "2026-11-01T12:00:00+02:00"}],
        [{"created_at": "2026-11-01T11:00:00Z"}],
    )
    assert cutoff == "2026-11-01T10:00:00Z"


def test_before_first_remark_returns_none_when_nothing_is_dated():
    assert bench_key.before_first_remark([{}], [{}]) is None
    assert bench_key.before_first_remark([], []) is None
    # The conversation listing is not consulted at all: the golden
    # comments are the review remarks, so a dated conversation comment
    # never reaches this helper, and a dated review comment does.
    assert (
        bench_key.before_first_remark([], [{"created_at": "2026-01-01T00:00:00Z"}])
        == "2026-01-01T00:00:00Z"
    )


def test_before_first_remark_refuses_a_timestamp_it_cannot_parse():
    """An unparseable timestamp must not survive into the comparison: a
    value that read as earlier than everything would become the cutoff
    and drop nothing, leaving every golden comment in the fixture."""
    with pytest.raises(EvalFormatError, match="not an ISO-8601 instant"):
        bench_key.before_first_remark([{"submitted_at": "-1"}], [])
    with pytest.raises(EvalFormatError, match="not an ISO-8601 instant"):
        bench_key.before_first_remark([], [{"created_at": "yesterday"}])
