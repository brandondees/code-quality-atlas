# SPDX-License-Identifier: MIT
"""The operator-facing benchmark commands, offline: `bench-fetch` writes
the scratch directory through a fake reader, `snapshot-build
--cut-before-first-remark` proves the leak cutoff on a seeded repo, and
`bench-probe` runs the review, the span score, the scripted judge and
the scripted verify end to end over the sample-pr fixture."""

import io
import json
import shutil

from atlas_reviewer import bench_fetch, cli
from atlas_reviewer.tests.test_snapshot import _FakeRouteReader, _seed_repo

_ROWS = [
    {
        "project_main_language": "Python",
        "pr_url": "https://github.com/example-org/example-app/pull/42",
        "pr_source_commit": "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa111",
        "pr_target_commit": "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
        "pr_change_line_count": 8,
        "pr_category": "Bug Fix",
        "is_ai_comment": False,
        "note": "discount = round(gross * discount_pct / 100)",
        "path": "calc.py",
        "side": "right",
        "source_model": "",
        "from_line": 3,
        "to_line": 3,
        "category": "Code Defect",
        "context": "Line Level",
        "label": 1,
    },
    {
        "project_main_language": "Python",
        "pr_url": "https://github.com/example-org/example-app/pull/42",
        "pr_source_commit": "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa111",
        "pr_target_commit": "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
        "pr_change_line_count": 8,
        "pr_category": "Bug Fix",
        "is_ai_comment": True,
        "note": "a wrong comment about rounding that quotes nothing",
        "path": "calc.py",
        "side": "right",
        "source_model": "Some-Model",
        "from_line": 2,
        "to_line": 2,
        "category": "Code Defect",
        "context": "Line Level",
        "label": 0,
    },
    {
        "project_main_language": "Python",
        "pr_url": "https://github.com/example-org/example-app/pull/42",
        "pr_source_commit": "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa111",
        "pr_target_commit": "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
        "pr_change_line_count": 8,
        "pr_category": "Bug Fix",
        "is_ai_comment": False,
        "note": "return price_cents * quantity * (100 - discount_pct) // 100",
        "path": "calc.py",
        "side": "left",
        "source_model": "",
        "from_line": 2,
        "to_line": 2,
        "category": "Code Defect",
        "context": "Line Level",
        "label": 1,
    },
]


class FakeUrlReader:
    def __init__(self, bodies: dict[str, bytes]) -> None:
        self.bodies = bodies

    def get(self, url: str) -> bytes:
        return self.bodies[url]


def test_bench_fetch_command_writes_the_scratch_directory(tmp_path, monkeypatch):
    bodies = {
        bench_fetch.resolve_url("v1", "data/v1/dataset.json"): json.dumps(_ROWS).encode(
            "utf-8"
        ),
        bench_fetch.resolve_url("v1", "LICENSE"): b"Apache License\n",
        bench_fetch.resolve_url("v1", "README.md"): b"# card\n",
    }
    monkeypatch.setattr(bench_fetch, "UrlReader", lambda: FakeUrlReader(bodies))
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["bench-fetch", "--version", "v1", "--dest", str(tmp_path / "scratch")],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    scratch = tmp_path / "scratch"
    assert (
        json.loads((scratch / "data/v1/dataset.json").read_text(encoding="utf-8"))
        == _ROWS
    )
    assert (scratch / "LICENSE").is_file()
    assert (scratch / "README.md").is_file()


def test_snapshot_build_cut_before_first_remark_cuts_the_answers(tmp_path, monkeypatch):
    """The benchmark snapshot's own leak guard: the fixture is cut before
    the first review remark, so the graded comments -- the answers --
    never reach the reviewed model. The value comes from the fetched
    listings; the filtering stays the builder's own `select_before`."""
    base, _first, head = _seed_repo(tmp_path / "seed")
    spec_repo = "o/r"
    monkeypatch.setattr(
        cli,
        "GhApiReader",
        lambda: _FakeRouteReader(
            {
                f"repos/{spec_repo}/pulls/9": {
                    "number": 9,
                    "title": "t",
                    "body": "github body",
                    "user": {"login": "u"},
                    "head": {"sha": "f" * 40, "ref": "branch"},
                    "base": {"ref": "main"},
                    "changed_files": 99,
                    "draft": False,
                },
                f"repos/{spec_repo}/pulls/9/commits": [],
                f"repos/{spec_repo}/pulls/9/reviews": [
                    {"submitted_at": "2026-03-01T10:00:00Z", "body": "a review"}
                ],
                f"repos/{spec_repo}/pulls/9/comments": [
                    {"created_at": "2026-03-01T09:00:00Z", "body": "the golden"}
                ],
                f"repos/{spec_repo}/issues/9/comments": [
                    {"created_at": "2026-02-20T08:00:00Z", "body": "conversation"}
                ],
                f"repos/{spec_repo}": {"default_branch": "main"},
                f"repos/{spec_repo}/contents/REVIEW.md?ref=main": b"setup",
                f"repos/{spec_repo}/contents/AGENTS.md?ref=main": b"guide",
                f"repos/{spec_repo}/commits/": {"check_runs": []},
                f"repos/{spec_repo}/actions/runs": {"workflow_runs": []},
                f"repos/{spec_repo}/tarball/{head}": b"head tarball bytes",
                f"repos/{spec_repo}/tarball/{base}": b"base tarball bytes",
            }
        ),
    )
    out = tmp_path / "fixture"
    out_io, out_err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "snapshot-build",
            "--repo",
            spec_repo,
            "--pr",
            "9",
            "--head-sha",
            head,
            "--base-sha",
            base,
            "--branch",
            "branch",
            "--cut-before-first-remark",
            "--out",
            str(out),
            "--repo-root",
            str(tmp_path / "seed"),
        ],
        env={},
        out=out_io,
        err=out_err,
    )
    assert code == cli.EXIT_OK, out_err.getvalue()
    manifest = json.loads((out / "snapshot.json").read_text())
    # The cutoff is the first review remark's own instant: the review
    # comment at 09:00 is the earliest of the review remarks, and the
    # 02-20 conversation comment predates it and is kept.
    assert manifest["cutoff"] == "2026-03-01T09:00:00Z"
    assert json.loads((out / "review-comments.json").read_text()) == []
    assert json.loads((out / "reviews.json").read_text()) == []
    assert len(json.loads((out / "issue-comments.json").read_text())) == 1


def test_probe_runs_the_review_the_score_the_judge_and_the_verify_offline(
    tmp_path,
):
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    judge_script = tmp_path / "judge.json"
    judge_script.write_text(
        json.dumps({"discount = round(gross * discount_pct / 100)": [1]}),
        encoding="utf-8",
    )
    verify_script = tmp_path / "verify.json"
    verify_script.write_text(json.dumps({"drop": {}}), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    # The sample-pr fixture carries no head tree; the verify step's quote
    # check reads one, so the copy carries the head calc.py the diff's
    # own plus side names.
    (fixture / "source.tar.gz").write_bytes(
        source_tarball(
            {
                "calc.py": (
                    b"def line_total(price_cents: int, quantity: int, "
                    b"discount_pct: int) -> int:\n"
                    b"    gross = price_cents * quantity\n"
                    b"    discount = round(gross * discount_pct / 100)\n"
                    b"    return gross - discount\n"
                )
            }
        )
    )

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "bench-probe",
            "--rows",
            str(rows),
            "--pr",
            "42",
            "--fixture",
            str(fixture),
            "--out",
            str(tmp_path / "draft.md"),
            "--run-file",
            str(tmp_path / "probe" / "run.json"),
            "--report",
            str(tmp_path / "probe" / "report.json"),
            "--state-dir",
            str(tmp_path / "probe" / "state"),
            "--lenses",
            "tracing-correctness-and-invariants",
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
            "--judge-script",
            str(judge_script),
            "--verify-script",
            str(verify_script),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    payload = json.loads((tmp_path / "probe" / "report.json").read_text())
    assert payload["informational"] is True
    assert "never gate" in payload["gate_policy"]
    assert payload["pr"] == 42
    (bench,) = payload["benchmarks"]
    assert bench["dataset_version"] == "v1"
    own = bench["results"][0]["own_score"]
    # The scripted blocker finding is verified and sits inside the
    # correct golden's span; nothing landed on the incorrect one.
    assert own["hits_on_correct"] == 1
    assert own["hits_on_incorrect"] == 0
    assert own["precision_on_graded"] == 1.0
    assert own["recall_on_correct"] == 1.0
    # The vendor metric ran through the scripted judge, at the vendor's
    # own procedure: the labels are not consulted there.
    vendor = bench["vendor_metric"]
    assert vendor["judge"] == "ScriptedJudge"
    assert vendor["expected_notes"] == 3
    assert vendor["matched_generated_notes"] == 1
    assert vendor["file_semantic_match_rate"] == 1.0
    assert vendor["file_semantic_recall_rate"] == 0.333
    # The verify step fed the golden comments through the quote check
    # and the scripted merge call: two correct goldens survived (the
    # right-side head quote and the left-side removed line), the
    # incorrect one did not survive the quote check.
    verification = payload["verification"]
    assert verification["verify_call_applied"] is True
    assert verification["outcomes"]["kept_correct"] == 2
    assert verification["outcomes"]["dropped_incorrect"] == 1
    assert verification["filter_precision"] == 1.0
    assert verification["survivor_recall"] == 1.0


def test_probe_refuses_a_pr_the_rows_do_not_carry(tmp_path):
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "bench-probe",
            "--rows",
            str(rows),
            "--pr",
            "7",
            "--fixture",
            str(tmp_path),
            "--out",
            str(tmp_path / "draft.md"),
            "--run-file",
            str(tmp_path / "run.json"),
            "--report",
            str(tmp_path / "report.json"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "no rows for pull request 7" in err.getvalue()


def test_probe_names_the_verify_step_it_did_not_run(tmp_path):
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "bench-probe",
            "--rows",
            str(rows),
            "--pr",
            "42",
            "--fixture",
            str(FIXTURE),
            "--out",
            str(tmp_path / "draft.md"),
            "--run-file",
            str(tmp_path / "probe" / "run.json"),
            "--report",
            str(tmp_path / "probe" / "report.json"),
            "--state-dir",
            str(tmp_path / "probe" / "state"),
            "--lenses",
            "tracing-correctness-and-invariants",
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    payload = json.loads((tmp_path / "probe" / "report.json").read_text())
    assert "no verify model" in payload["verification"]["not_run"]
    assert "vendor_metric" not in payload["benchmarks"][0]


def test_probe_refuses_a_live_judge_without_the_live_review(tmp_path):
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "bench-probe",
            "--rows",
            str(rows),
            "--pr",
            "42",
            "--fixture",
            str(tmp_path),
            "--out",
            str(tmp_path / "draft.md"),
            "--run-file",
            str(tmp_path / "run.json"),
            "--report",
            str(tmp_path / "report.json"),
            "--judge-model",
            "some/judge-model",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "--judge-model needs --allow-live-inference" in err.getvalue()
