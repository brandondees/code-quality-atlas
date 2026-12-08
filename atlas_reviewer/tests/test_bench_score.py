# SPDX-License-Identifier: MIT
"""The dataset fetch and the span-graded scorer, tested offline.

The fetch drives a fake `DatasetReader` (no network in tests); the
scorer grades recorded findings against the checked-in fixture slice
with the parity gate's own span rule, names every skipped row's reason,
and reports information only -- there is no gate field to pass or fail.
"""

import json
from pathlib import Path

import pytest

from atlas_reviewer import aacr, bench_fetch, bench_key, bench_score
from atlas_reviewer.eval_harness import EvalFormatError
from atlas_reviewer.parity_key import CitedFinding

_ROWS = [
    {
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
    },
    {
        "project_main_language": "Python",
        "pr_url": "https://github.com/comfyanonymous/ComfyUI/pull/7952",
        "pr_source_commit": "924d771e18000f4cb223575189daa6d2c6c5a9c1",
        "pr_target_commit": "4936d01872b8719ede33f9a11dc8e898c33d39e4",
        "pr_change_line_count": 323,
        "pr_category": "New Feature Additions",
        "is_ai_comment": True,
        "note": "This is the wrong comment: nothing here is a set.",
        "path": "comfy_extras/nodes_string.py",
        "side": "right",
        "source_model": "Deepseek-V3.2",
        "from_line": 71,
        "to_line": 71,
        "category": "Code Defect",
        "context": "Repo Level",
        "label": 0,
    },
    {
        "project_main_language": "C++",
        "pr_url": "https://github.com/FreeCAD/FreeCAD/pull/19411",
        "pr_source_commit": "0c65673a6fd2421be8fbe613116077120adea068",
        "pr_target_commit": "a050e422e23ce3eaee960b75ceff236b34f369b9",
        "pr_change_line_count": 862,
        "pr_category": "Code Refactoring / Architectural Improvement",
        "is_ai_comment": True,
        "note": "Optimization suggestion outside the scored slice.",
        "path": "src/Mod/TechDraw/App/DrawProjGroup.cpp",
        "side": "right",
        "source_model": "Gemini-3-Pro",
        "from_line": 1123,
        "to_line": 1126,
        "category": "Performance",
        "context": "File Level",
        "label": 1,
    },
]


def _finding(
    path: str, line: int | None, *, verified: bool = True, end: int | None = None
) -> CitedFinding:
    return CitedFinding(
        path,
        "quote",
        "minor",
        verified,
        line,
        end if end is not None else line,
        "tracing-correctness-and-invariants",
    )


def _run(**over: object) -> bench_score.BenchRun:
    body: dict[str, object] = {
        "name": "run-1",
        "pr": 7952,
        "findings": (_finding("comfy_extras/nodes_string.py", 5),),
        "cost_usd": 0.12,
        "input_tokens": 36_000,
        "output_tokens": 580,
        "wall_seconds": 41.5,
    }
    body.update(over)
    return bench_score.BenchRun(**body)  # type: ignore[arg-type]


# --- the fetch ---


class FakeReader:
    def __init__(self, bodies: dict[str, bytes]) -> None:
        self.bodies = bodies
        self.fetched: list[str] = []

    def get(self, url: str) -> bytes:
        self.fetched.append(url)
        return self.bodies[url]


def _fake_reader() -> FakeReader:
    return FakeReader(
        {
            bench_fetch.resolve_url("v1", "data/v1/dataset.json"): json.dumps(
                _ROWS
            ).encode("utf-8"),
            bench_fetch.resolve_url("v1", "LICENSE"): b"Apache License\n",
            bench_fetch.resolve_url("v1", "README.md"): b"# Dataset card\n",
        }
    )


def test_fetch_dataset_writes_the_annotations_with_license_and_card(
    tmp_path: Path,
):
    dest = tmp_path / "scratch"
    path = bench_fetch.fetch_dataset("v1", dest, _fake_reader())
    assert path == dest / "data/v1/dataset.json"
    assert json.loads(path.read_text(encoding="utf-8")) == _ROWS
    assert (dest / "LICENSE").read_text(encoding="utf-8").startswith("Apache")
    assert (dest / "README.md").is_file()


def test_fetch_dataset_pins_the_revision_in_its_urls():
    url = bench_fetch.resolve_url("v1", "data/v1/dataset.json")
    assert bench_fetch.REVISION in url


def test_fetch_dataset_refuses_an_unknown_version(tmp_path: Path):
    with pytest.raises(EvalFormatError, match="version must be one of"):
        bench_fetch.fetch_dataset("v9", tmp_path, _fake_reader())


def test_fetch_dataset_refuses_to_overwrite_its_own_file(tmp_path: Path):
    dest = tmp_path / "scratch"
    bench_fetch.fetch_dataset("v1", dest, _fake_reader())
    with pytest.raises(EvalFormatError, match="already holds"):
        bench_fetch.fetch_dataset("v1", dest, _fake_reader())


def test_fetch_dataset_refuses_a_truncated_download(tmp_path: Path):
    reader = FakeReader(
        {
            bench_fetch.resolve_url("v1", "data/v1/dataset.json"): b'{"trunc',
            bench_fetch.resolve_url("v1", "LICENSE"): b"Apache License\n",
            bench_fetch.resolve_url("v1", "README.md"): b"# Dataset card\n",
        }
    )
    with pytest.raises(EvalFormatError, match="not JSON"):
        bench_fetch.fetch_dataset("v1", tmp_path / "scratch", reader)


# --- the scorer ---


def _rows(tmp_path: Path, version: str = "v1"):
    directory = tmp_path / "rows"
    directory.mkdir()
    (directory / f"{version}.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    return bench_key.load_rows(directory, aacr.parse_row)


def test_score_run_grades_the_verified_span_inside_the_golden(tmp_path: Path):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(_run(), rows, "v1")
    own = scored["own_score"]
    assert own["rows_scored"] == 2
    assert own["correct_rows"] == 1
    assert own["incorrect_rows"] == 1
    assert own["hits_on_correct"] == 1
    assert own["hits_on_incorrect"] == 0
    assert own["precision_on_graded"] == 1.0
    assert own["recall_on_correct"] == 1.0
    assert scored["cost_per_review"] == {
        "cost_usd": 0.12,
        "input_tokens": 36_000,
        "output_tokens": 580,
        "wall_seconds": 41.5,
    }


def test_score_run_counts_a_hit_on_an_incorrect_golden_against_precision(
    tmp_path: Path,
):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(
        _run(
            findings=(
                _finding("comfy_extras/nodes_string.py", 5),
                _finding("comfy_extras/nodes_string.py", 71),
            )
        ),
        rows,
        "v1",
    )
    own = scored["own_score"]
    assert own["hits_on_correct"] == 1
    assert own["hits_on_incorrect"] == 1
    assert own["precision_on_graded"] == 0.5
    assert own["unattributed_findings"] == 0


def test_score_run_leaves_an_unmatched_finding_unattributed(tmp_path: Path):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(
        _run(
            findings=(
                _finding("comfy_extras/nodes_string.py", 5),
                _finding("comfy_extras/nodes_string.py", 400),
            )
        ),
        rows,
        "v1",
    )
    own = scored["own_score"]
    assert own["hits_on_correct"] == 1
    assert own["unattributed_findings"] == 1
    assert own["precision_on_graded"] == 1.0


def test_score_run_never_credits_an_unverified_or_unplaced_finding(
    tmp_path: Path,
):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(
        _run(
            findings=(
                _finding("comfy_extras/nodes_string.py", 5, verified=False),
                _finding("comfy_extras/nodes_string.py", None),
            )
        ),
        rows,
        "v1",
    )
    own = scored["own_score"]
    assert own["hits_on_correct"] == 0
    assert own["recall_on_correct"] == 0.0
    assert own["precision_on_graded"] is None


def test_score_run_names_every_skipped_row_with_its_reason(tmp_path: Path):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(_run(), rows, "v1")
    skipped = {row["reason"] for row in scored["rows_skipped"]}
    assert skipped == {
        "language C++ is outside the scored slice",
    }
    assert len(scored["rows_skipped"]) == 1
    assert [row["row_id"] for row in scored["rows_skipped"]]


def test_score_run_reports_none_not_zero_when_nothing_was_graded(
    tmp_path: Path,
):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(_run(findings=()), rows, "v1")
    assert scored["own_score"]["precision_on_graded"] is None
    assert scored["own_score"]["recall_on_correct"] == 0.0


def test_report_is_informational_and_carries_no_gate(tmp_path: Path):
    rows = _rows(tmp_path)
    scored = [bench_score.score_run(_run(), rows, "v1")]
    payload = bench_score.report(
        scored, dataset_version="v1", dataset_revision=bench_fetch.REVISION
    )
    assert payload["informational"] is True
    assert "never gate" in payload["gate"]
    assert "gate_pass" not in payload
    assert payload["dataset_revision"] == bench_fetch.REVISION
    assert payload["totals"]["rows_scored"] == 2


def test_run_from_parity_carries_the_recorded_usage():
    from atlas_reviewer.parity_key import ParityRun

    parity_run = ParityRun(
        name="run.json",
        pr=7952,
        model="anthropic/claude-haiku-5.5",
        repetition=1,
        head_sha="0" * 40,
        findings=(),
        coverage_complete=True,
        lenses_run=("tracing-correctness-and-invariants",),
        lenses_not_run=(),
        lenses_failed=(),
        limit_stops=(),
        cost_usd=0.31,
        input_tokens=41_000,
        output_tokens=990,
        wall_seconds=60.0,
    )
    bench_run = bench_score.run_from_parity(parity_run)
    assert bench_run.cost_usd == 0.31
    assert bench_run.input_tokens == 41_000
    assert bench_run.output_tokens == 990
    assert bench_run.wall_seconds == 60.0
