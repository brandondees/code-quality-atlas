# SPDX-License-Identifier: MIT
"""The ReviewBench export: recorded runs as the benchmark's judging
input. Offline: the manifest and the runs are written here."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from atlas_reviewer import cli
from atlas_reviewer.eval_harness import EvalFormatError
from atlas_reviewer.parity_key import load_run, load_runs
from atlas_reviewer.reviewbench import export_run, load_manifest

HEAD = "a" * 40
BASE = "b" * 40
REPO = "https://github.com/example-org/example-app"


def _manifest(tmp_path: Path, entries: list[dict[str, object]] | None = None) -> Path:
    path = tmp_path / "manifest.json"
    if entries is None:
        entries = [
            {
                "repo": REPO,
                "pr_number": 7,
                "base": BASE,
                "head": HEAD,
                "title": "ignored",
                "language": "Python",
            }
        ]
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def _finding(**over: object) -> dict[str, object]:
    finding: dict[str, object] = {
        "severity": "minor",
        "path": "src/app.py",
        "quote": "return flag",
        "verified": True,
        "line": 4,
        "end_line": 6,
        "lens": "tracing-correctness-and-invariants",
        "confidence": None,
        "message": "The flag is returned unchecked. Fix: check it.",
        "source": "head",
    }
    finding.update(over)
    return finding


def _run(directory: Path, findings: list[dict[str, object]], **over: object) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    body: dict[str, object] = {
        "pr": 7,
        "model": "recorded-fixture",
        "repetition": 1,
        "head_sha": HEAD,
        "coverage_complete": True,
        "lenses_run": [],
        "lenses_not_run": [],
        "lenses_failed": [],
        "limit_stops": [],
        "findings": findings,
        "cost_usd": 0.12,
        "wall_seconds": 61.5,
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_tokens": 800,
    }
    body.update(over)
    path = directory / f"run-{body['repetition']}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_a_run_files_message_is_loaded_and_an_old_run_file_has_none(tmp_path):
    with_message = load_run(_run(tmp_path / "a", [_finding()]))
    assert with_message.findings[0].message == (
        "The flag is returned unchecked. Fix: check it."
    )
    old = _finding()
    del old["message"]
    assert load_run(_run(tmp_path / "b", [old])).findings[0].message is None


def test_a_blank_message_is_refused(tmp_path):
    with pytest.raises(EvalFormatError, match="message"):
        load_run(_run(tmp_path, [_finding(message="  ")]))


def test_a_run_exports_in_the_judging_input_format(tmp_path):
    pulls = load_manifest(_manifest(tmp_path))
    run = load_run(_run(tmp_path / "runs", [_finding()]))
    export = export_run(run, pulls, "code-quality-atlas")
    assert export.document == {
        "pr": {"repo": REPO, "pr_number": 7, "base": BASE, "head": HEAD},
        "agent": "code-quality-atlas",
        "findings": [
            {
                "file": "src/app.py",
                "start_line": 4,
                "end_line": 6,
                "message": "The flag is returned unchecked. Fix: check it.",
                "producer": "code-quality-atlas",
            }
        ],
        "usage": {
            "cost_usd": 0.12,
            "time_in_ms": 61500,
            "prompt_tokens": 1000,
            "completion_tokens": 200,
            "cached_tokens": 800,
        },
    }
    assert export.skipped == ()
    assert export.pull.key == "example-org_example-app_7-aaaaaaaa"


def test_a_single_line_finding_ends_where_it_starts(tmp_path):
    pulls = load_manifest(_manifest(tmp_path))
    run = load_run(_run(tmp_path / "runs", [_finding(line=9, end_line=None)]))
    (finding,) = export_run(run, pulls, "atlas").document["findings"]
    assert (finding["start_line"], finding["end_line"]) == (9, 9)


def test_findings_the_format_cannot_carry_are_named_not_exported(tmp_path):
    pulls = load_manifest(_manifest(tmp_path))
    old = _finding()
    del old["message"]
    findings = [
        _finding(line=None, end_line=None),
        old,
        _finding(verified=False),
        _finding(source="removed lines"),
        _finding(source=None),
        _finding(),
    ]
    run = load_run(_run(tmp_path / "runs", findings))
    export = export_run(run, pulls, "atlas")
    # A run file from before `source` existed exports as before.
    assert len(export.document["findings"]) == 2
    assert [(item["finding"], item["reason"]) for item in export.skipped] == [
        (0, "no line span (the format requires one)"),
        (1, "no message (a run file recorded before findings carried their prose)"),
        (2, "not verified"),
        (3, "quoted removed lines (the span is on the base side, not head)"),
    ]


def test_an_empty_review_exports_an_empty_findings_list(tmp_path):
    pulls = load_manifest(_manifest(tmp_path))
    run = load_run(
        _run(
            tmp_path / "runs",
            [],
            cost_usd=None,
            wall_seconds=None,
            input_tokens=None,
            output_tokens=None,
            cache_read_tokens=None,
        )
    )
    document = export_run(run, pulls, "atlas").document
    assert document["findings"] == []
    assert "usage" not in document


def test_a_run_not_in_the_manifest_or_on_another_pull_is_refused(tmp_path):
    pulls = load_manifest(_manifest(tmp_path))
    stray = load_run(_run(tmp_path / "a", [], head_sha="c" * 40))
    with pytest.raises(EvalFormatError, match="not in the corpus manifest"):
        export_run(stray, pulls, "atlas")
    wrong = load_run(_run(tmp_path / "b", [], pr=8))
    with pytest.raises(EvalFormatError, match="does not match"):
        export_run(wrong, pulls, "atlas")


@pytest.mark.parametrize("agent", ["A", "Atlas", "-atlas", "a" * 65, "at las"])
def test_an_agent_name_outside_the_benchmarks_rule_is_refused(tmp_path, agent):
    pulls = load_manifest(_manifest(tmp_path))
    run = load_run(_run(tmp_path / "runs", []))
    with pytest.raises(EvalFormatError, match="agent"):
        export_run(run, pulls, agent)


@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ({"repo": REPO}, "must be a list"),
        ([1], "must be an object"),
        (
            [{"repo": "example-org/app", "pr_number": 7, "base": BASE, "head": HEAD}],
            "repo",
        ),
        ([{"repo": REPO, "pr_number": True, "base": BASE, "head": HEAD}], "pr_number"),
        ([{"repo": REPO, "pr_number": 7, "base": "abc", "head": HEAD}], "base"),
        (
            [
                {"repo": REPO, "pr_number": 7, "base": BASE, "head": HEAD},
                {"repo": REPO, "pr_number": 8, "base": BASE, "head": HEAD},
            ],
            "repeats head",
        ),
    ],
)
def test_a_malformed_manifest_is_refused(tmp_path, entries, message):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    with pytest.raises(EvalFormatError, match=message):
        load_manifest(path)


def test_an_unreadable_manifest_is_refused(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(EvalFormatError, match="corpus manifest"):
        load_manifest(path)


def test_the_command_writes_one_file_per_run_and_names_the_skips(tmp_path):
    manifest = _manifest(tmp_path)
    runs = tmp_path / "runs"
    _run(runs, [_finding(), _finding(line=None, end_line=None)])
    _run(runs, [_finding()], repetition=2)
    out = tmp_path / "out"
    stdout, stderr = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "bench-export-reviewbench",
            "--runs",
            str(runs),
            "--manifest",
            str(manifest),
            "--agent",
            "code-quality-atlas",
            "--out",
            str(out),
        ],
        out=stdout,
        err=stderr,
    )
    assert code == 0, stderr.getvalue()
    # One directory per repetition: the benchmark's loader merges every
    # file in a directory that names the same pull request.
    assert sorted(str(p.relative_to(out)) for p in out.rglob("*.json")) == [
        "r1/example-org_example-app_7-aaaaaaaa.json",
        "r2/example-org_example-app_7-aaaaaaaa.json",
    ]
    summary = json.loads(stdout.getvalue())
    assert summary["exported"] == 2
    assert summary["skipped"] == 1


def test_two_repos_pull_requests_with_one_number_export_apart(tmp_path):
    """A benchmark spans many repositories, so pull request numbers
    collide; runs are told apart by head, where `load_runs` would refuse
    the pair as a repeated repetition."""
    other = "c" * 40
    manifest = _manifest(
        tmp_path,
        [
            {"repo": REPO, "pr_number": 7, "base": BASE, "head": HEAD},
            {
                "repo": "https://github.com/other-org/other-app",
                "pr_number": 7,
                "base": BASE,
                "head": other,
            },
        ],
    )
    runs = tmp_path / "runs"
    _run(runs, [_finding()])
    (runs / "run-1.json").rename(runs / "a.json")
    _run(runs, [_finding()], head_sha=other)
    (runs / "run-1.json").rename(runs / "b.json")
    with pytest.raises(EvalFormatError, match="repeats repetition"):
        load_runs(runs)
    out = tmp_path / "out"
    stderr = io.StringIO()
    code = cli.main(
        [
            "bench-export-reviewbench",
            "--runs",
            str(runs),
            "--manifest",
            str(manifest),
            "--agent",
            "atlas",
            "--out",
            str(out),
        ],
        out=io.StringIO(),
        err=stderr,
    )
    assert code == 0, stderr.getvalue()
    assert sorted(p.name for p in (out / "r1").iterdir()) == [
        "example-org_example-app_7-aaaaaaaa.json",
        "other-org_other-app_7-cccccccc.json",
    ]


def test_two_runs_of_one_head_and_repetition_are_refused(tmp_path):
    from atlas_reviewer.reviewbench import load_run_files, write_exports

    pulls = load_manifest(_manifest(tmp_path))
    runs = tmp_path / "runs"
    _run(runs, [])
    (runs / "run-1.json").rename(runs / "a.json")
    _run(runs, [])
    with pytest.raises(EvalFormatError, match="both repetition 1"):
        write_exports(load_run_files(runs), pulls, "atlas", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_runs_path_that_is_missing_or_empty_is_refused(tmp_path):
    from atlas_reviewer.reviewbench import load_run_files

    with pytest.raises(EvalFormatError, match="not a directory"):
        load_run_files(tmp_path / "missing")
    (tmp_path / "empty").mkdir()
    with pytest.raises(EvalFormatError, match="no JSON files"):
        load_run_files(tmp_path / "empty")


def test_the_command_refuses_a_bad_manifest_as_a_usage_error(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("[]x", encoding="utf-8")
    runs = tmp_path / "runs"
    _run(runs, [])
    stderr = io.StringIO()
    code = cli.main(
        [
            "bench-export-reviewbench",
            "--runs",
            str(runs),
            "--manifest",
            str(manifest),
            "--agent",
            "atlas",
            "--out",
            str(tmp_path / "out"),
        ],
        out=io.StringIO(),
        err=stderr,
    )
    assert code == cli.EXIT_USAGE
    assert "corpus manifest" in stderr.getvalue()


def test_a_repetition_directory_already_holding_a_file_is_refused(tmp_path):
    """The judge reads every file in a directory, so a file left from an
    earlier export would be judged beside the fresh ones."""
    from atlas_reviewer.reviewbench import load_run_files, write_exports

    pulls = load_manifest(_manifest(tmp_path))
    runs = tmp_path / "runs"
    _run(runs, [_finding()])
    out = tmp_path / "out"
    (out / "r1").mkdir(parents=True)
    (out / "r1" / "stale.json").write_text("{}", encoding="utf-8")
    with pytest.raises(EvalFormatError, match="not empty"):
        write_exports(load_run_files(runs), pulls, "atlas", out)
    assert [p.name for p in (out / "r1").iterdir()] == ["stale.json"]
    # An empty repetition directory is fine.
    (out / "r1" / "stale.json").unlink()
    write_exports(load_run_files(runs), pulls, "atlas", out)
    assert len(list((out / "r1").iterdir())) == 1
