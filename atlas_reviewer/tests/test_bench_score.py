# SPDX-License-Identifier: MIT
"""The dataset fetch and the span-graded scorer, tested offline.

The fetch drives a fake `DatasetReader` (no network in tests); the
scorer grades recorded findings against the checked-in fixture slice
with the parity gate's own span rule, names every skipped row's reason,
and reports information only -- there is no gate field to pass or fail.
"""

import io
import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from atlas_reviewer import aacr, bench_fetch, bench_key, bench_score, cli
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


_HEAD = "4936d01872b8719ede33f9a11dc8e898c33d39e4"


def _run(**over: object) -> bench_score.BenchRun:
    body: dict[str, object] = {
        "name": "run-1",
        "pr": 7952,
        "findings": (_finding("comfy_extras/nodes_string.py", 5),),
        "head_sha": _HEAD,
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
    # The remote layout is the dataset repository's; the local copy is
    # the row loader's: `v1.json` at the scratch directory's top, whose
    # stem names the version.
    assert path == dest / "v1.json"
    assert json.loads(path.read_text(encoding="utf-8")) == _ROWS
    assert (dest / "LICENSE").read_text(encoding="utf-8").startswith("Apache")
    assert (dest / "README.md").is_file()
    # The fetch leaves its own pin beside the files: the report reads
    # the revision of the rows that were actually supplied from it.
    assert (dest / "REVISION").read_text(
        encoding="utf-8"
    ) == f"{bench_fetch.REVISION}\n"


def test_a_fetched_scratch_directory_is_a_rows_directory_the_scorer_takes(
    tmp_path: Path,
):
    """The round-3 regression: a fetched scratch directory passes to the
    row loader and to `eval-bench --rows` as is -- the fetch saves the
    annotation under the loader's name, so the operator's two commands
    compose without a rename."""
    dest = tmp_path / "scratch"
    bench_fetch.fetch_dataset("v1", dest, _fake_reader())
    rows = bench_key.load_rows(dest, aacr.parse_row)
    assert [row.version for row in rows] == ["v1"] * len(rows)
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "sample-1.json").write_text(
        json.dumps(
            {
                "pr": 7952,
                "model": "anthropic/claude-haiku-5.5",
                "repetition": 1,
                "head_sha": "4936d01872b8719ede33f9a11dc8e898c33d39e4",
                "coverage_complete": True,
                "lenses_run": ["tracing-correctness-and-invariants"],
                "lenses_not_run": [],
                "lenses_failed": [],
                "limit_stops": [],
                "findings": [
                    {
                        "severity": "minor",
                        "path": "comfy_extras/nodes_string.py",
                        "quote": "def normalize_path(path):",
                        "verified": True,
                        "line": 5,
                        "end_line": 5,
                        "lens": "tracing-correctness-and-invariants",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    # The marker is rewritten to a pin that is not the module's own, so
    # the assertion below tells a report that read the marker from one
    # that named `bench_fetch.REVISION`.
    (dest / "REVISION").write_text("f" * 40 + "\n", encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["eval-bench", "--runs", str(runs), "--rows", str(dest), "--version", "v1"],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    payload = json.loads(out.getvalue())
    (report,) = payload["benchmarks"]
    (result,) = report["results"]
    assert result["own_score"]["hits_on_correct"] == 1
    # The report names the revision the supplied rows were read at: the
    # pin the scratch directory's marker carries.
    assert report["dataset_revision"] == "f" * 40


def test_eval_bench_names_the_checked_in_slice_when_the_rows_carry_no_pin(
    tmp_path: Path,
):
    """Rows that are not a fetch's output -- the checked-in fixture
    slice -- are reported as that, never as a fetched revision the
    directory cannot name."""
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "sample-1.json").write_text(
        json.dumps(
            {
                "pr": 7952,
                "model": "anthropic/claude-haiku-5.5",
                "repetition": 1,
                "head_sha": "4936d01872b8719ede33f9a11dc8e898c33d39e4",
                "coverage_complete": True,
                "lenses_run": [],
                "lenses_not_run": [],
                "lenses_failed": [],
                "limit_stops": [],
                "findings": [],
            }
        ),
        encoding="utf-8",
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "eval-bench",
            "--runs",
            str(runs),
            "--rows",
            str(aacr.FIXTURE_DIR),
            "--version",
            "v1",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    payload = json.loads(out.getvalue())
    (report,) = payload["benchmarks"]
    assert report["dataset_revision"].startswith("the checked-in fixture slice")


@pytest.mark.parametrize("content", ["", "\n", " \t\n"])
def test_supplied_revision_refuses_an_empty_marker(tmp_path: Path, content: str):
    """A `REVISION` file that is empty or holds only whitespace is
    refused with the file named: the directory claims a fetch and names
    no revision. Fails on revert, where `supplied_revision` fell through
    and returned the checked-in fixture slice's sentence. A directory
    with no marker at all still reads as the fixture slice."""
    marker = tmp_path / "REVISION"
    marker.write_text(content, encoding="utf-8")
    with pytest.raises(EvalFormatError, match="is empty") as refused:
        bench_fetch.supplied_revision(tmp_path)
    assert str(marker) in str(refused.value)
    marker.unlink()
    assert bench_fetch.supplied_revision(tmp_path).startswith(
        "the checked-in fixture slice"
    )


def test_eval_bench_refuses_an_empty_revision_marker_as_usage(tmp_path: Path):
    """`eval-bench` over a rows directory whose `REVISION` file is
    whitespace-only exits 2 naming the file and writes no report. Fails
    on revert, where the report was written with the fixture slice's
    sentence as its `dataset_revision`, and on a mutant that drops the
    command's `EvalFormatError` mapping for the revision read, where
    the refusal escapes as a traceback instead of exit 2."""
    rows = tmp_path / "rows"
    shutil.copytree(aacr.FIXTURE_DIR, rows)
    (rows / "REVISION").write_text("  \n", encoding="utf-8")
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "sample-1.json").write_text(
        json.dumps(
            {
                "pr": 7952,
                "model": "anthropic/claude-haiku-5.5",
                "repetition": 1,
                "head_sha": "4936d01872b8719ede33f9a11dc8e898c33d39e4",
                "coverage_complete": True,
                "lenses_run": [],
                "lenses_not_run": [],
                "lenses_failed": [],
                "limit_stops": [],
                "findings": [],
            }
        ),
        encoding="utf-8",
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["eval-bench", "--runs", str(runs), "--rows", str(rows), "--version", "v1"],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert str(rows / "REVISION") in err.getvalue()
    assert out.getvalue() == ""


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


def test_a_failed_license_download_writes_nothing(tmp_path: Path):
    """All three files download before any is written: a fetch that fails
    on the license leaves the scratch directory empty, so the overwrite
    refusal cannot lock a half-complete directory behind a dead fetch."""

    class FailingLicense(FakeReader):
        def get(self, url: str) -> bytes:
            if url.endswith("/LICENSE"):
                raise EvalFormatError("the license read failed")
            return super().get(url)

    dest = tmp_path / "scratch"
    with pytest.raises(EvalFormatError, match="license read failed"):
        bench_fetch.fetch_dataset("v1", dest, FailingLicense(_fake_reader().bodies))
    assert not dest.exists() or not any(dest.iterdir())


def test_a_failed_annotation_write_publishes_nothing(tmp_path: Path):
    """The companions and the revision marker are written before the
    annotation, and the annotation is the file the overwrite refusal
    keys on: a write that fails on the annotation itself publishes
    nothing -- no locked half-fetch -- and clearing the obstruction lets
    a re-fetch succeed. Fails on the annotation-first order, which
    publishes the annotation before the companions and then dies on it
    anyway."""
    dest = tmp_path / "scratch"
    dest.mkdir()
    # The annotation's own path is obstructed: a directory where the
    # file would land.
    (dest / "v1.json").mkdir()
    with pytest.raises(EvalFormatError, match="could not be written"):
        bench_fetch.fetch_dataset("v1", dest, _fake_reader())
    assert not (dest / "v1.json").is_file()
    # The companions went out before the annotation: the published
    # artifact is the annotation, and it is not published.
    assert (dest / "LICENSE").is_file()
    # Clear the obstruction: the re-fetch succeeds whole.
    (dest / "v1.json").rmdir()
    path = bench_fetch.fetch_dataset("v1", dest, _fake_reader())
    assert json.loads(path.read_text(encoding="utf-8")) == _ROWS


def test_the_shipped_reader_reads_only_the_dataset_s_own_hosts():
    assert bench_fetch._allowed("https://huggingface.co/datasets/x/resolve/main/a")
    assert bench_fetch._allowed("https://cdn-lfs.huggingface.co/obj/x")
    assert bench_fetch._allowed("https://cas-bridge.xethub.hf.co/x")
    assert not bench_fetch._allowed("http://huggingface.co/x")
    assert not bench_fetch._allowed("https://evil.example/x")
    # A lookalike that merely ends in the dataset's name is not the
    # dataset's host: the suffix matches on a whole label boundary.
    assert not bench_fetch._allowed("https://evil-huggingface.co/x")
    assert not bench_fetch._allowed("https://evil-hf.co/x")


def test_the_shipped_reader_refuses_a_redirect_off_the_dataset_s_hosts():
    import urllib.request

    handler = bench_fetch._PinnedRedirects()
    request = urllib.request.Request(
        "https://huggingface.co/datasets/x/resolve/main/data/v1/dataset.json"
    )
    with pytest.raises(EvalFormatError, match="off the dataset's own hosts"):
        handler.redirect_request(
            request, None, 302, "found", None, "https://evil.example/obj"
        )


def test_the_shipped_reader_refuses_an_off_host_url_before_any_request():
    """The host pin binds the initial URL too, not only redirects: a
    reader pointed at another origin raises before any connection, and
    the refusal echoes the URL without its userinfo."""
    reader = bench_fetch.UrlReader()
    with pytest.raises(EvalFormatError, match="off the dataset's own hosts") as excinfo:
        reader.get("https://user:secret-value@evil.example/x")
    assert "secret-value" not in str(excinfo.value)
    assert "https://evil.example/x" in str(excinfo.value)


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


def test_two_findings_inside_one_incorrect_golden_are_two_hits(tmp_path: Path):
    """Several verified findings inside one golden are several hits, not
    one collapsed hit with the rest mislabeled unattributed: precision
    reads per finding."""
    rows = _rows(tmp_path)
    scored = bench_score.score_run(
        _run(
            findings=(
                _finding("comfy_extras/nodes_string.py", 5),
                _finding("comfy_extras/nodes_string.py", 71),
                _finding("comfy_extras/nodes_string.py", 71),
            )
        ),
        rows,
        "v1",
    )
    own = scored["own_score"]
    assert own["hits_on_correct"] == 1
    assert own["hits_on_incorrect"] == 2
    assert own["precision_on_graded"] == 0.3333
    assert own["unattributed_findings"] == 0


def test_two_findings_inside_one_correct_golden_keep_recall_row_based(
    tmp_path: Path,
):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(
        _run(
            findings=(
                _finding("comfy_extras/nodes_string.py", 5),
                _finding("comfy_extras/nodes_string.py", 5),
                _finding("comfy_extras/nodes_string.py", 71),
            )
        ),
        rows,
        "v1",
    )
    own = scored["own_score"]
    assert own["hits_on_correct"] == 2
    assert own["correct_rows_covered"] == 1
    assert own["precision_on_graded"] == 0.6667
    # Recall counts goldens covered, not findings: the one correct
    # golden is covered once, however many findings sat inside it.
    assert own["recall_on_correct"] == 1.0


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


def test_score_run_skips_a_golden_annotated_at_a_commit_the_run_did_not_review(
    tmp_path: Path,
):
    rows = _rows(tmp_path)
    scored = bench_score.score_run(_run(head_sha="a" * 40), rows, "v1")
    skipped = {row["reason"] for row in scored["rows_skipped"]}
    assert any(
        "annotated at" in reason and "the run reviewed" in reason for reason in skipped
    )
    own = scored["own_score"]
    # Nothing scorable was left: no score, not a zero score.
    assert own["rows_scored"] == 0
    assert own["precision_on_graded"] is None
    assert own["recall_on_correct"] is None
    assert scored["head_sha"] == "a" * 40


def test_score_run_keeps_a_record_with_no_commit(tmp_path: Path):
    # A record that carries no commit cannot contradict the run's own,
    # so it scores; the report's provenance is the run's head_sha
    # itself. A dataset row reaches this shape only programmatically:
    # the adapter refuses a row whose pr_target_commit is absent or not
    # a string, and the live dataset carries the field in every row.
    row = aacr.parse_row(_ROWS[0], "v1.json", 0)
    unpinned = replace(row, head_commit="")
    scored = bench_score.score_run(_run(head_sha="a" * 40), (unpinned,), "v1")
    assert scored["own_score"]["rows_scored"] == 1


def test_report_is_informational_and_carries_no_gate(tmp_path: Path):
    rows = _rows(tmp_path)
    scored = [bench_score.score_run(_run(), rows, "v1")]
    payload = bench_score.report(
        scored, dataset_version="v1", dataset_revision=bench_fetch.REVISION
    )
    assert payload["informational"] is True
    assert "never gate" in payload["gate_policy"]
    assert "gate_pass" not in payload
    assert payload["dataset_revision"] == bench_fetch.REVISION
    assert payload["run_head_shas"] == ["4936d01872b8719ede33f9a11dc8e898c33d39e4"]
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
    assert bench_run.head_sha == "0" * 40
    assert bench_run.cost_usd == 0.31
    assert bench_run.input_tokens == 41_000
    assert bench_run.output_tokens == 990
    assert bench_run.wall_seconds == 60.0


def test_a_merged_findings_other_location_counts_once(tmp_path: Path):
    """A location the merge step folded away still covers its golden
    (#1442), and the finding stays one: a merged location is neither a
    second hit nor an unattributed finding."""
    golden = next(r for r in _rows(tmp_path) if r.label == bench_key.CORRECT)
    line = golden.line_start
    inside = CitedFinding(golden.path, "", "minor", True, line, line)
    merged = replace(inside, line=900, end_line=900, also_cited=(inside,))
    twice = replace(inside, also_cited=(inside, merged))
    for findings, hits, unattributed in (
        ((merged,), 1, 0),
        ((twice,), 1, 0),
        ((replace(merged, also_cited=(replace(inside, path="other.py"),)),), 0, 1),
    ):
        own = bench_score.score_run(_run(findings=findings), [golden], "v1")
        assert own["own_score"]["hits_on_correct"] == hits
        assert own["own_score"]["unattributed_findings"] == unattributed


def test_a_finding_about_removed_lines_covers_no_golden(tmp_path: Path):
    """Its line numbers belong to the old file (#1441)."""
    golden = next(r for r in _rows(tmp_path) if r.label == bench_key.CORRECT)
    line = golden.line_start
    removed = replace(_finding(golden.path, line), source="removed lines")
    own = bench_score.score_run(_run(findings=(removed,)), [golden], "v1")["own_score"]
    assert own["hits_on_correct"] == 0
    assert own["unattributed_findings"] == 1


class _NoDownload:
    def get(self, url: str) -> bytes:
        raise AssertionError(f"downloaded {url}")


@pytest.mark.parametrize("marker", ["0" * 40, "", None])
def test_a_fetch_never_relabels_another_revisions_rows(tmp_path: Path, marker):
    """The directory has one marker, so a second fetch reported the first
    version's rows at the new pin (#1441)."""
    (tmp_path / "v2.json").write_text("[]", encoding="utf-8")
    if marker is not None:
        (tmp_path / "REVISION").write_text(marker, encoding="utf-8")
    with pytest.raises(EvalFormatError, match="holds v2.json at revision"):
        bench_fetch.fetch_dataset("v1", tmp_path, _NoDownload())
    (tmp_path / "REVISION").write_text(bench_fetch.REVISION, encoding="utf-8")
    assert bench_fetch.fetch_dataset("v1", tmp_path, _fake_reader()).is_file()


@pytest.mark.parametrize("below", ["", "below/deeper"])
def test_a_fetch_into_a_file_is_refused_before_the_download(tmp_path: Path, below):
    plain = tmp_path / "plain"
    plain.write_text("a file", encoding="utf-8")
    with pytest.raises(EvalFormatError, match="cannot be a directory"):
        bench_fetch.fetch_dataset("v1", plain / below, _NoDownload())
