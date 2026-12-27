# SPDX-License-Identifier: MIT
"""The operator-facing benchmark commands, offline: `bench-fetch` writes
the scratch directory through a fake reader, `snapshot-build
--cut-before-first-remark` proves the leak cutoff on a seeded repo, and
`bench-probe` runs the review, the span score, the scripted judge and
the scripted verify end to end over the sample-pr fixture."""

import argparse
import io
import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer import aacr, bench_fetch, cli
from atlas_reviewer.budget import CallRecord
from atlas_reviewer.tests.test_snapshot import _FakeRouteReader, _seed_repo


def _tokens_of(section):
    return section["input_tokens"], section["output_tokens"]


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
    # The remote layout is the dataset repository's; the local copy is
    # the row loader's name, so the scratch directory is a rows
    # directory eval-bench takes as is.
    assert json.loads((scratch / "v1.json").read_text(encoding="utf-8")) == _ROWS
    assert (scratch / "LICENSE").is_file()
    assert (scratch / "README.md").is_file()


def _cut_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reviews: list[dict[str, object]],
    review_comments: list[dict[str, object]],
    extra_args: list[str],
) -> tuple[int, Path, str]:
    """`snapshot-build --cut-before-first-remark` over a seeded local
    repo and a routed fake reader, with the review listings the test
    names. Returns the exit code, the fixture directory and stderr."""
    seed = tmp_path / f"seed-{len(list(tmp_path.glob('seed-*')))}"
    base, _first, head = _seed_repo(seed)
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
                f"repos/{spec_repo}/pulls/9/reviews": reviews,
                f"repos/{spec_repo}/pulls/9/comments": review_comments,
                f"repos/{spec_repo}/issues/9/comments": [
                    {"created_at": "2026-02-20T08:00:00Z", "body": "conversation"}
                ],
                f"repos/{spec_repo}": {"default_branch": "main"},
                f"repos/{spec_repo}/contents/REVIEW.md?ref=main": b"setup",
                f"repos/{spec_repo}/contents/AGENTS.md?ref=main": b"guide",
                f"repos/{spec_repo}/contents/CLAUDE.md?ref=main": b"claude guide",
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
            *extra_args,
            "--out",
            str(out),
            "--repo-root",
            str(seed),
        ],
        env={},
        out=out_io,
        err=out_err,
    )
    return code, out, out_err.getvalue()


def test_snapshot_build_cut_before_first_remark_cuts_the_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The benchmark snapshot's own leak guard: the fixture is cut before
    the first review remark, so the graded comments -- the answers --
    never reach the reviewed model. The value comes from the fetched
    listings; the filtering stays the builder's own `select_before`, and
    the manifest records the cut so a probe can refuse a fixture built
    without it."""
    code, out, err = _cut_fixture(
        tmp_path,
        monkeypatch,
        [{"submitted_at": "2026-03-01T10:00:00Z", "body": "a review"}],
        [{"created_at": "2026-03-01T09:00:00Z", "body": "the golden"}],
        [],
    )
    assert code == cli.EXIT_OK, err
    manifest = json.loads((out / "snapshot.json").read_text())
    # The cutoff is the first review remark's own instant: the review
    # comment at 09:00 is the earliest of the review remarks, and the
    # 02-20 conversation comment predates it and is kept.
    assert manifest["cutoff"] == "2026-03-01T09:00:00Z"
    assert manifest["cut_before_first_remark"] is True
    assert json.loads((out / "review-comments.json").read_text()) == []
    assert json.loads((out / "reviews.json").read_text()) == []
    assert len(json.loads((out / "issue-comments.json").read_text())) == 1


def test_snapshot_build_takes_the_earlier_of_the_two_cutoffs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """An explicit `--cutoff` still applies as a floor: the build takes
    the earlier of the remark-derived instant and the one the operator
    named, so a later --cutoff cannot loosen the leak guard."""
    code, out, err = _cut_fixture(
        tmp_path,
        monkeypatch,
        [{"submitted_at": "2026-03-01T10:00:00Z", "body": "a review"}],
        [{"created_at": "2026-03-01T09:00:00Z", "body": "the golden"}],
        ["--cutoff", "2026-03-05T00:00:00Z"],
    )
    assert code == cli.EXIT_OK, err
    manifest = json.loads((out / "snapshot.json").read_text())
    # The remark-derived instant wins: the later --cutoff does not
    # loosen the guard, and the older conversation remark is kept.
    assert manifest["cutoff"] == "2026-03-01T09:00:00Z"
    assert manifest["cut_before_first_remark"] is True
    assert len(json.loads((out / "issue-comments.json").read_text())) == 1


def test_snapshot_build_refuses_when_no_remark_is_dated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """No dated review remark means the flag's guarantee cannot be
    established: the build refuses, and the message acknowledges an
    explicit --cutoff that was already passed."""
    code, _out, err = _cut_fixture(tmp_path, monkeypatch, [{"body": "undated"}], [], [])
    assert code == cli.EXIT_BOUNDARY, err
    assert "no dated review remark" in err
    assert "nothing was written" in err
    assert "--cutoff explicitly" in err

    code, _out, err = _cut_fixture(
        tmp_path,
        monkeypatch,
        [],
        [],
        ["--cutoff", "2026-02-01T00:00:00Z"],
    )
    assert code == cli.EXIT_BOUNDARY, err
    assert "no dated review remark" in err
    assert "nothing was written" in err
    # The cutoff the operator passed is not lost: the message names the
    # re-run that uses it.
    assert "re-run without --cut-before-first-remark" in err
    assert "--cutoff you passed" in err


def _leak_cut(fixture: Path) -> None:
    """The fixture the probe accepts: one whose manifest records the leak
    cut (`snapshot-build --cut-before-first-remark` writes this)."""
    (fixture / "snapshot.json").write_text(
        json.dumps({"cut_before_first_remark": True}), encoding="utf-8"
    )


def test_probe_runs_the_review_the_score_the_judge_and_the_verify_offline(
    tmp_path,
):
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    judge_script = tmp_path / "judge.json"
    judge_script.write_text(
        json.dumps({_FINDING_MESSAGE: [1]}),
        encoding="utf-8",
    )
    verify_script = tmp_path / "verify.json"
    # The verify call is what judges the claim now: the incorrect
    # golden's span grounds on the tree like any other, so the script
    # drops it by its own row id -- the filter's catch, in the report.
    incorrect = aacr.parse_row(_ROWS[1], "v1.json", 0)
    verify_script.write_text(
        json.dumps(
            {"drop": {incorrect.row_id: "the claim does not hold at this span"}}
        ),
        encoding="utf-8",
    )
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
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
    # The report names the supplied rows' revision: these rows are the
    # checked-in fixture slice, not a fetch, and the report says so.
    assert bench["dataset_revision"].startswith("the checked-in fixture slice")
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
    # The section names the model that ran: the offline rehearsal's
    # scripted judge records no model id.
    assert vendor["judge_model"] is None
    # No live judge ran, so the section's spend is unmeasured, not zero.
    # Fails on revert, where the section carries no cost_usd.
    assert vendor["cost_usd"] is None
    assert vendor["expected_notes"] == 3
    assert vendor["matched_generated_notes"] == 1
    assert vendor["file_semantic_match_rate"] == 1.0
    assert vendor["file_semantic_recall_rate"] == 0.333
    # The vendor metric applies no scope: its reference side is all
    # three rows the caller passes, including the left-side one the
    # span scorer skips -- the labels and the skips are our own score's
    # accounting, not the vendor's.
    assert vendor["expected_notes"] == 3
    # The verify step fed the golden comments through the quote check
    # and the scripted merge call: two correct goldens survived (the
    # right-side head quote and the left-side removed line), and the
    # incorrect one is what the verify script's drop removed.
    verification = payload["verification"]
    assert verification["verify_call_applied"] is True
    assert verification["model"] == "scripted-verify"
    # The scripted verify model has no budget: its spend is reported as
    # unmeasured, not as a zero.
    assert verification["cost_usd"] is None
    assert _tokens_of(verification) == (None, None)
    assert _tokens_of(vendor) == (None, None)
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
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    # The grounding inputs are checked at the probe's front, for every
    # probe -- the verify step not running does not excuse a fixture
    # the grounding could not read. The head tree is the same one the
    # end-to-end rehearsal carries, so the scripted review's own
    # outcome is unchanged.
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
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    payload = json.loads((tmp_path / "probe" / "report.json").read_text())
    assert "no verify model" in payload["verification"]["not_run"]
    assert payload["verification"]["model"] is None
    # No verify model ran, so no spend was measured: None, not a zero.
    assert payload["verification"]["cost_usd"] is None
    # Both model-backed sections are always present: an uncomputed
    # number is named, never read as a zero.
    vendor = payload["benchmarks"][0]["vendor_metric"]
    assert "no judge configured" in vendor["not_run"]
    # No judge ran, so its spend is unmeasured: None, not a zero. Fails
    # on revert, where the not_run section carries no cost_usd.
    assert vendor["cost_usd"] is None
    assert _tokens_of(vendor) == (None, None)
    assert _tokens_of(payload["verification"]) == (None, None)


def test_probe_refuses_a_fixture_the_leak_guard_did_not_record(tmp_path):
    """A fixture built without `--cut-before-first-remark` carries the
    graded comments -- the answers -- so the probe refuses it fail
    closed, on a manifest that denies the cut, on a fixture with no
    manifest at all, and on a corrupted manifest."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE

    cases = (
        ({"cut_before_first_remark": False}, "was not cut before"),
        ({}, "was not cut before"),
        (None, "carries no snapshot manifest"),
        ("{corrupted json", "is not readable JSON"),
        # Not valid UTF-8 at all: the same named refusal, not a raw
        # decoder error.
        (b"\xff\xfe{\xff", "is not readable JSON"),
    )
    for index, (manifest, match) in enumerate(cases):
        fixture = tmp_path / f"fixture-{index}"
        shutil.copytree(FIXTURE, fixture)
        if manifest is None:
            (fixture / "snapshot.json").unlink(missing_ok=True)
        elif isinstance(manifest, bytes):
            (fixture / "snapshot.json").write_bytes(manifest)
        else:
            text = manifest if isinstance(manifest, str) else json.dumps(manifest)
            (fixture / "snapshot.json").write_text(text, encoding="utf-8")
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
            ],
            env={},
            out=out,
            err=err,
        )
        assert code == cli.EXIT_USAGE, err.getvalue()
        assert match in err.getvalue()
        # The refusal happens before the review: no run file was written.
        assert not (tmp_path / "probe" / "run.json").exists()


def test_probe_unlinks_a_stale_run_file_before_the_review(tmp_path):
    """A run file a previous probe left behind must not survive into a
    review that fails before writing its own: the probe unlinks it
    first, so a failed review leaves nothing to score and no report is
    written from what the previous probe left. The review here fails
    before any review work -- the fixture's pull request names no base
    ref, which the probe's own front pass does not read -- so
    a pre-fix probe would have scored the stale file (this test fails
    with the unlink removed)."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    # The review's own failure, before any review work: eval-run exits its
    # usage code with no review, no draft and no run file of its own.
    pull = json.loads((fixture / "pull.json").read_text(encoding="utf-8"))
    del pull["base"]
    (fixture / "pull.json").write_text(json.dumps(pull), encoding="utf-8")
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
    run_file = tmp_path / "probe" / "run.json"
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text(
        json.dumps(
            {
                "pr": 999,
                "model": "stale",
                "repetition": 1,
                "head_sha": "0" * 40,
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
    report_file = tmp_path / "probe" / "report.json"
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
            str(run_file),
            "--report",
            str(report_file),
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
    # The review's own failure is what the probe exits with: no run
    # file was written, the stale one did not survive to be scored, and
    # no report claims a score for a review that never happened.
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "has no base ref" in err.getvalue()
    assert not run_file.exists()
    assert not report_file.exists()


def test_probe_refuses_two_judges_or_two_verify_models(tmp_path):
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    judge_script = tmp_path / "judge.json"
    judge_script.write_text("{}", encoding="utf-8")
    verify_script = tmp_path / "verify.json"
    verify_script.write_text("{}", encoding="utf-8")
    argv = [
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
        "--allow-live-inference",
    ]
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*argv, "--judge-script", str(judge_script), "--judge-model", "some/model"],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "are two judges" in err.getvalue()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            *argv,
            "--verify-script",
            str(verify_script),
            "--verify-model",
            "some/model",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "are two verify models" in err.getvalue()


def test_probe_wraps_a_malformed_script_in_a_usage_error(tmp_path):
    """A script file that is not the shape it names is a usage error
    naming the file, not a raw parser error reaching the operator."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    # The grounding inputs are checked at the probe's front, before the
    # script files are parsed -- the fixture carries them.
    from atlas_reviewer.tests.helpers import source_tarball

    (fixture / "source.tar.gz").write_bytes(source_tarball())
    bad_judge = tmp_path / "bad-judge.json"
    bad_judge.write_text("{not json", encoding="utf-8")
    # Not valid UTF-8 at all: the same named refusal, not a raw decoder
    # error.
    unreadable_judge = tmp_path / "unreadable-judge.json"
    unreadable_judge.write_bytes(b"\xff\xfe{\xff")
    bad_verify = tmp_path / "bad-verify.json"
    bad_verify.write_text(json.dumps({"drop": ["not-a-mapping"]}), encoding="utf-8")
    common = [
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
    ]
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*common, "--judge-script", str(bad_judge)], env={}, out=out, err=err
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "is not readable JSON" in err.getvalue() and str(bad_judge) in err.getvalue()
    # The script is parsed at the probe's front pass: the refusal fires
    # before the review, so nothing was spent and nothing was written.
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*common, "--judge-script", str(unreadable_judge)], env={}, out=out, err=err
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "is not readable JSON" in err.getvalue()
    assert str(unreadable_judge) in err.getvalue()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*common, "--verify-script", str(bad_verify)], env={}, out=out, err=err
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "must be a JSON object of the shape" in err.getvalue()
    # The verify script is parsed at the front pass too: nothing ran.
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()
    # A quoted reference number is refused, not silently dropped: a
    # silently dropped number would make the scripted judge miss a
    # match the real judge would make.
    quoted = tmp_path / "quoted.json"
    quoted.write_text(
        json.dumps({"discount = round(gross * discount_pct / 100)": ["1"]}),
        encoding="utf-8",
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main([*common, "--judge-script", str(quoted)], env={}, out=out, err=err)
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "reference number that is not an integer" in err.getvalue()
    assert str(quoted) in err.getvalue()
    # The front pass parsed it before the review: nothing ran.
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()


def test_probe_refuses_a_fixture_missing_the_verify_step_s_inputs(tmp_path):
    """The verify step grounds the golden spans on the fixture's head
    tree and diff: a fixture missing either is refused with the file
    named at the probe's front -- before the review and the judge run,
    so a live probe spends nothing -- never silently read as an empty
    tree or diff, which would name every golden span ungrounded."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    verify_script = tmp_path / "verify.json"
    verify_script.write_text(json.dumps({"drop": {}}), encoding="utf-8")
    common = [
        "bench-probe",
        "--rows",
        str(rows),
        "--pr",
        "42",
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
        "--verify-script",
        str(verify_script),
    ]
    for missing in ("source.tar.gz", "pull.diff"):
        fixture = tmp_path / f"fixture-{missing}"
        shutil.copytree(FIXTURE, fixture)
        _leak_cut(fixture)
        # Each fixture carries a valid copy of the other input, so the
        # case exercises exactly the one refusal it names.
        if missing == "pull.diff":
            (fixture / "source.tar.gz").write_bytes(
                source_tarball({"calc.py": b"ok\n"})
            )
        (fixture / missing).unlink(missing_ok=True)
        out, err = io.StringIO(), io.StringIO()
        code = cli.main([*common, "--fixture", str(fixture)], env={}, out=out, err=err)
        # The probe's own refusal, before the review: the scripted
        # review never ran, so no run file and no report exist.
        assert code == cli.EXIT_USAGE, err.getvalue()
        assert (
            f"no {'head tree' if 'tar' in missing else 'pull.diff'}" in err.getvalue()
        )
        assert not (tmp_path / "probe" / "run.json").exists()
        assert not (tmp_path / "probe" / "report.json").exists()

    # The double fault's precedence: a missing tree is refused before
    # the verify script's own malformed JSON is ever read.
    fixture = tmp_path / "fixture-double"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    (fixture / "source.tar.gz").unlink(missing_ok=True)
    bad_verify = tmp_path / "bad-verify.json"
    bad_verify.write_text("{not json", encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            *common,
            "--fixture",
            str(fixture),
            "--verify-script",
            str(bad_verify),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "no head tree" in err.getvalue()
    assert "is not readable JSON" not in err.getvalue()


def test_the_front_providers_are_configured_for_the_named_models():
    """`_bench_provider` configures the provider's route for the model
    the operator named -- judge and live verify both -- before the
    preflight. The production factory builds without a model, so without
    the configure the probe would preflight and call the default model
    while the report recorded the requested names."""
    import io

    from atlas_reviewer.openrouter import MODEL_ID

    def fake_factory(key, limits):
        from atlas_reviewer.openrouter import OpenRouterProvider

        provider = OpenRouterProvider(_NoRouteTransport(), key, limits=limits)
        provider.preflight = lambda: None
        return provider

    run = cli._Run(
        {"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        io.StringIO(),
        io.StringIO(),
        cli._Credentials({}),
    )
    args = argparse.Namespace(key_ceiling_usd=None)
    for requested in ("fixture/judge-model", "fixture/verify-model"):
        provider = cli._bench_provider(run, requested, args, fake_factory)
        assert provider.model_id == requested
        assert provider.model_id != MODEL_ID


def test_probe_refuses_a_corrupt_head_tree_at_the_front(tmp_path):
    """A corrupt head tree is refused at the probe's front with the file
    named, before the review reads it: the verify step's grounding
    cannot open it, so spending the review on it would only end at the
    same refusal. Fails on revert, where the archive check ran inside
    the verify step: the review hits its own boundary refusal (the
    fixture loader refuses the corrupt archive before any review work)
    and exits 3 with a different message."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    (fixture / "source.tar.gz").write_bytes(b"this is not a tarball at all")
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
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "head tree is refused" in err.getvalue()
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()


def test_probe_names_a_malformed_rows_file_and_refuses_before_anything_runs(
    tmp_path,
):
    """A rows file that does not parse is a usage error naming the
    directory, refused at the probe's front pass -- before the leak
    guard, the grounding checks or any review work. Fails on revert,
    where the load's EvalFormatError escaped unmapped as a raw
    traceback with exit 1."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text("{not the dataset's shape", encoding="utf-8")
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
            str(tmp_path / "probe" / "run.json"),
            "--report",
            str(tmp_path / "probe" / "report.json"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "--rows" in err.getvalue() and str(rows) in err.getvalue()
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()


def test_probe_refuses_an_empty_revision_marker_at_the_front(tmp_path):
    """A rows directory whose `REVISION` file is empty is a usage error
    naming `--rows` and the file, refused where the rows are loaded --
    ahead of the fixture checks, so ahead of the review, the judge and
    the verify step. The fixture here carries no `event.json`: on
    revert, where the marker was read only while the report was built,
    the probe refuses the fixture instead and never names the marker."""
    rows = tmp_path / "rows"
    shutil.copytree(aacr.FIXTURE_DIR, rows)
    (rows / "REVISION").write_text("", encoding="utf-8")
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
            str(tmp_path / "probe" / "run.json"),
            "--report",
            str(tmp_path / "probe" / "report.json"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "--rows" in err.getvalue()
    assert str(rows / "REVISION") in err.getvalue()
    assert "event.json" not in err.getvalue()
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()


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


class _NoRouteTransport:
    """A transport whose every request fails at the boundary: the fake
    factory's provider preflights and serves through it, so a test can
    watch the front preflight refuse without any network."""

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        from atlas_reviewer.ports import BoundaryError

        raise BoundaryError(f"no route in this test: {method} {url}")


def test_probe_preflights_its_live_providers_at_the_front(tmp_path):
    """A live probe's providers are built and preflighted at the front
    pass: a provider whose preflight fails refuses with exit 2 -- the
    review never runs (no run file, no report), so nothing spends. The
    provider comes through the same openrouter_factory seam the review
    itself uses, so the front preflight and the review exercise one
    provider. Fails on revert, where the providers were built after the
    review: the review runs first (the scripted lens replies through the
    fake provider) and the run file is written."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    from atlas_reviewer.tests.helpers import source_tarball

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
    run_file = tmp_path / "probe" / "run.json"
    report_file = tmp_path / "probe" / "report.json"

    prefights: list[str] = []
    prefight_models: list[str] = []

    def factory(key, limits):
        # The production factory builds without a model: the review
        # configures its own route right after. The fake must not
        # pre-bind one either, or the test could not catch a probe that
        # never configures the route the operator named.
        from atlas_reviewer.openrouter import OpenRouterProvider

        provider = OpenRouterProvider(_NoRouteTransport(), key, limits=limits)
        original = provider.preflight

        def preflight():
            prefights.append("preflight")
            prefight_models.append(provider.model_id)
            return original()

        provider.preflight = preflight
        return provider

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
            str(run_file),
            "--report",
            str(report_file),
            "--state-dir",
            str(tmp_path / "probe" / "state"),
            "--allow-live-inference",
            "--judge-model",
            "fixture/judge-model",
        ],
        # The key is present but the provider has no route: the front
        # preflight is what refuses.
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    # The front preflight refused: the provider was built and preflighted
    # exactly once, before the review, and the review never ran.
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "preflight failed" in err.getvalue()
    assert len(prefights) == 1
    # The front provider was configured for the model the operator
    # named: the preflight ran after the route's configure, so the model
    # it saw is the requested one, not the provider default.
    assert prefight_models == ["fixture/judge-model"]
    assert not run_file.exists()
    assert not report_file.exists()


def test_probe_names_a_run_file_load_run_refuses(tmp_path, monkeypatch):
    """A run file the loader refuses is a usage error naming the file,
    not a raw traceback -- even though the load happens after the
    review, where a failed load used to be mistaken for a review
    failure. The review is stubbed at its probe seam to write the run
    file a broken review version might leave: parseable JSON that the
    run-file schema refuses. Fails on revert, where the load's
    EvalFormatError escaped unmapped as a raw traceback with exit 1."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    (fixture / "source.tar.gz").write_bytes(
        source_tarball(
            {
                "calc.py": (
                    b"def line_total(price_cents: int, quantity: int, "
                    b"discount_pct: int) -> int:\n"
                    b"    return price_cents * quantity\n"
                )
            }
        )
    )
    run_file = tmp_path / "probe" / "run.json"

    def review(args, run, fixture):
        run_file.write_text(json.dumps({"pr": 42}), encoding="utf-8")
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)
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
            str(run_file),
            "--report",
            str(tmp_path / "probe" / "report.json"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "--run-file" in err.getvalue()
    assert str(run_file) in err.getvalue()
    assert "needs a findings list" in err.getvalue()
    assert not (tmp_path / "probe" / "report.json").exists()


def test_the_probe_judge_preflight_takes_the_key_ceiling():
    """The probe's own providers resolve the key ceiling the same way the
    review's provider does -- --key-ceiling-usd over the env, and no
    ceiling at all when neither is set (D1106): a key at the ceiling
    preflights, a key over a set ceiling does not, and an over-$5 key
    with no ceiling set does. Fails on revert, where the providers
    ignored the setting and kept the $5.00 default: the first call,
    whose $20 key sits at the env's $20 ceiling, is refused at
    preflight."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import OpenRouterFake, key_status, reply

    def factory_with_limit(limit):
        def factory(key, limits):
            return OpenRouterProvider(
                OpenRouterFake(key=reply(key_status(limit=limit, remaining=limit))),
                key,
                limits=limits,
            )

        return factory

    ceiling_env = {
        "ATLAS_OPENROUTER_API_KEY": "sk-test",
        "ATLAS_KEY_CEILING_USD": "20",
    }
    plain_env = {"ATLAS_OPENROUTER_API_KEY": "sk-test"}
    no_ceiling = argparse.Namespace(key_ceiling_usd=None)
    by_env = cli._bench_provider(
        cli._Run(dict(ceiling_env), io.StringIO(), io.StringIO(), cli._Credentials({})),
        "fixture/judge-model",
        no_ceiling,
        factory_with_limit(20),
    )
    assert by_env.key_ceiling == Decimal(20)
    by_flag = cli._bench_provider(
        cli._Run(dict(plain_env), io.StringIO(), io.StringIO(), cli._Credentials({})),
        "fixture/judge-model",
        argparse.Namespace(key_ceiling_usd="20"),
        factory_with_limit(20),
    )
    assert by_flag.key_ceiling == Decimal(20)
    # Both set, the flag wins: an env-first resolver would take the
    # env's $20 and refuse the $30 key at preflight.
    flag_over_env = cli._bench_provider(
        cli._Run(dict(ceiling_env), io.StringIO(), io.StringIO(), cli._Credentials({})),
        "fixture/judge-model",
        argparse.Namespace(key_ceiling_usd="30"),
        factory_with_limit(30),
    )
    assert flag_over_env.key_ceiling == Decimal(30)
    # Unset, there is no ceiling: the key's own limit is not checked.
    unset = cli._bench_provider(
        cli._Run(dict(plain_env), io.StringIO(), io.StringIO(), cli._Credentials({})),
        "fixture/judge-model",
        no_ceiling,
        factory_with_limit(20),
    )
    assert unset.key_ceiling is None
    # Set, a key over the ceiling is refused as before.
    with pytest.raises(cli.UsageError, match="preflight failed"):
        cli._bench_provider(
            cli._Run(
                dict(ceiling_env), io.StringIO(), io.StringIO(), cli._Credentials({})
            ),
            "fixture/judge-model",
            no_ceiling,
            factory_with_limit(25),
        )


def test_probe_says_snapshot_build_cannot_shrink_an_over_cap_tree(tmp_path):
    """A head tree over the review's archive cap is refused with what
    actually went wrong: the target repo's tree is over the review's
    limit and snapshot-build cannot shrink it -- the fixture *was* built
    with snapshot-build, so the old 'build the fixture with
    snapshot-build' hint sent the operator in a circle. Fails on
    revert, where the refused branch's hint named the rebuild."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    # The size cap is checked before the archive is parsed, so the bytes
    # only have to be over it -- one byte over the review's own archive
    # cap, which the configured limits lower to the parse floor here: the
    # hint's threshold is the configured cap (`_probe_grounding_inputs`'s
    # limits), not a fixed constant, so the test proves the hint follows
    # the configuration. As test_runner_lifecycle drives refused_archive
    # itself.
    (fixture / "source.tar.gz").write_bytes(b"\0" * (1024 * 1024 + 1))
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
        ],
        env={"ATLAS_MAX_ARCHIVE_BYTES": str(1024 * 1024)},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "head tree is refused" in err.getvalue()
    assert "over the review's archive limit" in err.getvalue()
    assert "snapshot-build cannot shrink it" in err.getvalue()
    assert not (tmp_path / "probe" / "report.json").exists()


# The scripted review's one finding as the judge reads it: the run
# file's `message`, the finding's prose then its fix -- never its quote.
_FINDING_MESSAGE = (
    "each line's discount is rounded on its own before the line totals are "
    "summed, so a multi-item cart can settle up to a cent per line away from "
    "the same cart discounted once on its aggregate. Fix: accumulate the "
    "gross and the unrounded discounts across the cart and round once at the end"
)


def _live_probe_harness(tmp_path):
    """The offline end-to-end probe's fixture, shared by the live-command
    tests: rows, a scripted judge and verify, and a fixture that passes
    the front guards."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    judge_script = tmp_path / "judge.json"
    judge_script.write_text(
        json.dumps({_FINDING_MESSAGE: [1]}),
        encoding="utf-8",
    )
    verify_script = tmp_path / "verify.json"
    incorrect = aacr.parse_row(_ROWS[1], "v1.json", 0)
    verify_script.write_text(
        json.dumps(
            {"drop": {incorrect.row_id: "the claim does not hold at this span"}}
        ),
        encoding="utf-8",
    )
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
    (fixture / "source.tar.gz").write_bytes(
        source_tarball(
            {
                "calc.py": (
                    b"def line_total(price_cents: int, quantity: int, "
                    b"discount_pct: int) -> int:\n"
                    b"    return price_cents * quantity\n"
                )
            }
        )
    )
    return rows, judge_script, verify_script, fixture


# The judge endpoints list the sampling parameters the live judge pins
# (#1147); an endpoint without them refuses the judge's call.
JUDGE_PARAMETERS = [
    "reasoning",
    "include_reasoning",
    "max_tokens",
    "tools",
    "temperature",
    "top_p",
]

_RUN_FILE_BODY = {
    "pr": 42,
    "model": "probe-review-model",
    "repetition": 1,
    "head_sha": "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
    "coverage_complete": True,
    "lenses_run": ["tracing-correctness-and-invariants"],
    "lenses_not_run": [],
    "lenses_failed": [],
    "limit_stops": [],
    "findings": [],
    "false_positive_majors": None,
    "lenses_clean": 1,
    "lenses_planned": 1,
    "cost_usd": 0.0,
    "wall_seconds": 0.1,
    "cache_read_tokens": None,
    "cache_write_tokens": None,
    "previous_turn_misses": None,
    "input_tokens": None,
    "output_tokens": None,
}


def test_probe_live_review_carries_the_provider_the_live_branch_needs(
    tmp_path, monkeypatch
):
    """A live probe's review carries the provider eval-run's live branch
    refuses to run without ('agentic-review live mode needs --provider
    openrouter or --provider tenant' -- what the live probe hit), the
    key ceiling forwarded with it, and the model. The probe resolves the
    default itself: a live probe with no --provider is an openrouter
    probe. The review is stubbed at the coordinator seam -- the seam
    whose refusal this round's live run hit -- so the test reads the
    command the probe actually built and no money moves. Fails on
    revert, where the probe forwarded no provider and the recorded args
    carry eval-run's offline default."""
    rows, judge_script, verify_script, fixture = _live_probe_harness(tmp_path)
    seen: list[dict[str, object]] = []

    def review(args, run):
        seen.append(
            {
                "provider": args.provider,
                "key_ceiling_usd": args.key_ceiling_usd,
                "allow_live_inference": args.allow_live_inference,
                "model": args.model,
                "dry_run": args.dry_run,
            }
        )
        run_file = Path(args.run_file)
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(json.dumps(_RUN_FILE_BODY), encoding="utf-8")
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_cmd_agentic_review", review)

    def probe(*extra):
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
                "--judge-script",
                str(judge_script),
                "--verify-script",
                str(verify_script),
                *extra,
            ],
            env={},
            out=out,
            err=err,
        )
        return code, err.getvalue()

    code, err = probe(
        "--allow-live-inference",
        "--key-ceiling-usd",
        "450",
        "--model",
        "probe-review-model",
    )
    assert code == cli.EXIT_OK, err
    assert seen == [
        {
            "provider": "openrouter",
            "key_ceiling_usd": "450",
            "allow_live_inference": True,
            "model": "probe-review-model",
            "dry_run": False,
        }
    ]
    assert (tmp_path / "probe" / "report.json").is_file()

    # An explicit provider is passed through as the operator named it.
    seen.clear()
    code, err = probe("--allow-live-inference", "--provider", "tenant")
    assert code == cli.EXIT_OK, err
    assert seen[0]["provider"] == "tenant"

    # The offline rehearsal stays offline: the probe forwards no
    # provider, and eval-run takes its own offline dry-run default.
    seen.clear()
    code, err = probe()
    assert code == cli.EXIT_OK, err
    assert seen == [
        {
            "provider": "offline",
            "key_ceiling_usd": None,
            "allow_live_inference": False,
            "model": None,
            "dry_run": True,
        }
    ]


def _stubbed_probe(
    tmp_path, monkeypatch, before=(), extra=(), env=None, rows_in=None, v2=None
):
    """An offline probe whose review is stubbed: its exit code, its stderr
    and the state directory each review ran in. `rows_in` replaces the
    harness's rows, and `v2` adds a second dataset version's."""
    rows, judge_script, _verify, fixture = _live_probe_harness(tmp_path)
    if rows_in is not None:
        (rows / "v1.json").write_text(json.dumps(rows_in), encoding="utf-8")
    if v2 is not None:
        (rows / "v2.json").write_text(json.dumps(v2), encoding="utf-8")
    states: list[str] = []

    def review(args, run):
        states.append(args.state_dir)
        Path(args.run_file).write_text(json.dumps(_RUN_FILE_BODY), encoding="utf-8")
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_cmd_agentic_review", review)
    err = io.StringIO()
    code = cli.main(
        [*before, "bench-probe", "--rows", str(rows), "--pr", "42",
         "--fixture", str(fixture), "--out", str(tmp_path / "draft.md"),
         "--run-file", str(tmp_path / "probe" / "run.json"),
         "--report", str(tmp_path / "reports" / "new" / "report.json"),
         "--judge-script", str(judge_script), *extra],
        env=env or {}, out=io.StringIO(), err=err,
    )  # fmt: skip
    return code, err.getvalue(), states


# The probe harness's head tree has two lines.
_OWN = {**_ROWS[0], "from_line": 2, "to_line": 2}
_FOREIGN = {
    **_OWN,
    "pr_url": "https://github.com/other-org/other-app/pull/42",
    "pr_target_commit": "f" * 40,
}
_OTHER_HEAD = {**_OWN, "note": "an earlier push", "pr_target_commit": "e" * 40}


def test_probe_grades_only_the_fixtures_own_pull_request(tmp_path, monkeypatch):
    """Rows were picked by number alone (#1439), so another repository's
    pull request 42 lowered this one's recall. Its rows are left out, and a
    row of this pull request at another commit is skipped by name in every
    section. Mutants: the repository check dropped; the head check dropped
    from the vendor metric or from the verify step."""
    verify = tmp_path / "keep.json"
    verify.write_text('{"drop": {}}', encoding="utf-8")
    code, err, _states = _stubbed_probe(
        tmp_path,
        monkeypatch,
        extra=("--verify-script", str(verify)),
        rows_in=[_OWN, _FOREIGN, _OTHER_HEAD],
    )
    assert code == cli.EXIT_OK, err
    report = json.loads((tmp_path / "reports" / "new" / "report.json").read_text())
    earlier = aacr.parse_row(_OTHER_HEAD, "v1.json", 2).row_id
    (benchmark,) = report["benchmarks"]
    vendor, verification = benchmark["vendor_metric"], report["verification"]
    assert vendor["expected_notes"] == 1
    assert verification["rows_scored"] == 1
    assert verification["survivor_recall"] == 1.0
    (result,) = benchmark["results"]
    for section in (vendor, verification, result):
        (skipped,) = section["rows_skipped"]
        assert skipped["row_id"] == earlier
        assert f"annotated at {'e' * 40}" in skipped["reason"]


def test_probe_refuses_a_fixture_of_another_pull_request(tmp_path):
    """Its review would be graded against the pull request `--pr` names."""
    rows, _judge, _verify, fixture = _live_probe_harness(tmp_path)
    event = fixture / "event.json"
    body = json.loads(event.read_text(encoding="utf-8"))
    body["pr_number"] = 43
    event.write_text(json.dumps(body), encoding="utf-8")
    parsed = cli.bench_load_rows(rows, aacr.parse_row)
    with pytest.raises(cli.UsageError, match="--pr 42 is not .* 43"):
        cli._probe_rows(parsed, 42, fixture)


def test_probe_names_the_version_it_had_no_row_to_judge_for(tmp_path, monkeypatch):
    """One version annotated only an earlier push, so its judge had nothing
    to match, and the report read a recall of zero. Mutant: the empty
    sample sent on to the metric."""
    code, err, _states = _stubbed_probe(
        tmp_path, monkeypatch, rows_in=[_OTHER_HEAD], v2=[_OWN]
    )
    assert code == cli.EXIT_OK, err
    report = json.loads((tmp_path / "reports" / "new" / "report.json").read_text())
    vendors = {b["dataset_version"]: b["vendor_metric"] for b in report["benchmarks"]}
    assert "no row of this dataset version" in vendors["v1"]["not_run"]
    assert "file_semantic_recall_rate" not in vendors["v1"]
    assert len(vendors["v1"]["rows_skipped"]) == 1
    assert vendors["v1"]["cost_usd"] is None
    assert "not_run" not in vendors["v2"]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (_FOREIGN, "no rows for pull request 42 of example-org/example-app"),
        (_OTHER_HEAD, "was annotated at the fixture's head"),
    ],
)
def test_probe_refuses_rows_it_could_not_grade_before_the_review(
    row, message, tmp_path, monkeypatch
):
    code, err, states = _stubbed_probe(tmp_path, monkeypatch, rows_in=[row])
    assert (code, states) == (cli.EXIT_USAGE, [])
    assert message in err


@pytest.mark.parametrize("named_by", ["global", "own", "variable", "nothing"])
def test_probe_uses_the_state_directory_it_is_given(named_by, tmp_path, monkeypatch):
    """The subcommand's own unset `--state-dir` replaced the top-level one,
    and the variable was never read (#1437), so a crashed probe's runners
    were in a ledger that `sweep --state-dir` never opened. The report's
    missing parent folders are created, as the run file's are."""
    mine = str(tmp_path / "mine")
    code, err, states = _stubbed_probe(
        tmp_path,
        monkeypatch,
        before=("--state-dir", mine) if named_by == "global" else (),
        extra=("--state-dir", mine) if named_by == "own" else (),
        env={"ATLAS_REVIEWER_STATE_DIR": mine} if named_by == "variable" else {},
    )
    assert code == cli.EXIT_OK, err
    default = str(tmp_path / "probe" / "state")
    assert states == [default if named_by == "nothing" else mine]
    assert (tmp_path / "reports" / "new" / "report.json").is_file()


@pytest.mark.parametrize("flag", ["--run-file", "--report"])
def test_probe_refuses_an_unwritable_output_before_the_review(
    flag, tmp_path, monkeypatch
):
    code, err, states = _stubbed_probe(
        tmp_path, monkeypatch, extra=(flag, str(tmp_path))
    )
    assert (code, states) == (cli.EXIT_USAGE, [])
    assert f"{flag} {tmp_path}: not a file in an existing directory" in err


def test_probe_passes_an_empty_lens_list_on_to_be_refused(tmp_path, monkeypatch):
    """An empty list was dropped on the way to the review, which then ran
    the picker; `eval-run` refuses it."""
    seen = []
    rows, judge_script, _verify, fixture = _live_probe_harness(tmp_path)
    monkeypatch.setattr(
        cli, "_cmd_eval_run", lambda args, run: seen.append(args.lenses) or 2
    )
    code = cli.main(
        ["bench-probe", "--rows", str(rows), "--pr", "42", "--fixture", str(fixture),
         "--out", str(tmp_path / "draft.md"),
         "--run-file", str(tmp_path / "run.json"),
         "--report", str(tmp_path / "report.json"),
         "--judge-script", str(judge_script), "--lenses", ""],
        env={}, out=io.StringIO(), err=io.StringIO(),
    )  # fmt: skip
    assert (code, seen) == (2, [""])


def test_probe_refuses_a_lens_script_on_a_live_probe(tmp_path):
    """--lens-script is a dry-run fixture: eval-run refuses the pair
    ('--lens-script is a dry-run fixture; live mode calls the real
    model') once --allow-live-inference turns the dry-run off, so the
    probe refuses the combination at its own front pass instead of
    answering after it. Fails on revert, where the combination reached
    eval-run and its refusal answered in its own words."""
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "bench-probe",
            "--rows",
            str(tmp_path / "rows"),
            "--pr",
            "42",
            "--fixture",
            str(tmp_path / "fixture"),
            "--out",
            str(tmp_path / "draft.md"),
            "--run-file",
            str(tmp_path / "probe" / "run.json"),
            "--report",
            str(tmp_path / "probe" / "report.json"),
            "--allow-live-inference",
            "--lens-script",
            "script.json",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "cannot drive a live probe" in err.getvalue()
    assert not (tmp_path / "probe" / "run.json").exists()
    assert not (tmp_path / "probe" / "report.json").exists()


def _live_probe_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """The rows and the passing fixture a live-provider probe test needs:
    the same rows directory and head tree the offline end-to-end rehearsal
    uses, so both right-side goldens ground and the verify step's merge
    call has something to judge."""
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps(_ROWS), encoding="utf-8")
    from atlas_reviewer.tests.helpers import FIXTURE, source_tarball

    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    _leak_cut(fixture)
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
    return rows, fixture


def _live_probe_argv(rows: Path, fixture: Path, tmp_path: Path) -> list[str]:
    return [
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
        "--allow-live-inference",
        "--judge-model",
        "fixture/judge-model",
    ]


def test_a_probe_judge_needing_more_calls_than_a_review_completes(
    tmp_path, monkeypatch
):
    """The probe's judge and verify step are not reviews: each carries its
    own budget, sized to the calls its inputs need -- the judge one call
    per generated comment each dataset version with rows for the PR
    grades -- so a probe whose judge makes more calls than a review's
    per-review cap allows completes and writes its report. Fails on
    revert, where the providers kept the review's default limits: the
    judge's next call past that cap is refused, the probe exits at the
    boundary, and no report is written."""
    from atlas_reviewer.openrouter import MODEL_ID, OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        completion,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}),
            encoding="utf-8",
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)

    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    # One ZDR list serving both providers' routes: the judge's named
    # model and the verify step's default.
    zdr = {
        "data": zdr_payload(model=judge_id, parameters=JUDGE_PARAMETERS)["data"]
        + zdr_payload()["data"],
    }
    fake = OpenRouterFake(
        # The chat list is shared and popped in order: the judge's
        # replies first, then the verify step's, then spares.
        *[reply(completion(model=judge_id)) for _ in range(5)],
        reply(
            completion(
                usage={"prompt_tokens": 700, "completion_tokens": 90, "cost": 0.0123}
            )
        ),
        reply(completion()),
        reply(completion(model=judge_id)),
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )
    built: list[OpenRouterProvider] = []

    def factory(key, limits):
        provider = OpenRouterProvider(fake, key, limits=limits)
        built.append(provider)
        return provider

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        _live_probe_argv(rows, fixture, tmp_path),
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    report = json.loads((tmp_path / "probe" / "report.json").read_text())
    assert report["pr"] == 42
    judge = next(provider for provider in built if provider.model_id == judge_id)
    verify = next(provider for provider in built if provider.model_id == MODEL_ID)
    # The judge made one call per generated comment -- past the cap a
    # review allows -- and the verify step made its one merge call.
    assert len(judge.budget.calls) == 5
    assert len(verify.budget.calls) == 1
    assert len(fake.chat_requests()) == 6
    # Each step's own budget, sized from its planned calls with one
    # retry allowance per planned call: not the review's limits. The
    # verify step's dollar cap is what the ceiling has left after the
    # judge's calls settled, so the two steps' committed spend cannot
    # pass the ceiling together.
    assert judge.budget.limits.max_calls == 10
    assert verify.budget.limits.max_calls == 2
    assert judge.budget.limits.per_review is False
    assert judge.budget.limits.budget_usd == cli.DEFAULT_PROBE_CEILING_USD
    assert (
        verify.budget.limits.budget_usd
        == cli.DEFAULT_PROBE_CEILING_USD - judge.budget.committed_usd()
    )
    assert (
        judge.budget.committed_usd() + verify.budget.committed_usd()
        <= cli.DEFAULT_PROBE_CEILING_USD
    )
    # The verify section carries the verify step's own spend: the cost
    # the merge call's reply reported, as the step's budget settled it.
    # Fails on revert, where the section carries no cost_usd at all.
    assert verify.budget.committed_usd() == Decimal("0.0123")
    assert report["verification"]["cost_usd"] == 0.0123
    # The vendor section carries the judge's own spend: what its budget
    # committed over the five calls. Fails on revert, where the section
    # carries no cost_usd.
    assert judge.budget.committed_usd() > 0
    assert report["benchmarks"][0]["vendor_metric"]["cost_usd"] == float(
        judge.budget.committed_usd()
    )
    # Each section carries its own step's reported tokens: five judge
    # replies of 10 in and 5 out, and the one merge call's 700 and 90.
    assert _tokens_of(report["benchmarks"][0]["vendor_metric"]) == (50, 25)
    assert _tokens_of(report["verification"]) == (700, 90)


def test_a_step_spend_counts_only_its_own_calls_and_only_reported_tokens():
    """Issue #1145. One judge provider serves every dataset version, so a
    section reads the calls from its own first one on; a call whose
    response reported no count leaves the total a sum of the others."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import OpenRouterFake

    provider = OpenRouterProvider(OpenRouterFake(), "sk-test")
    provider.budget.calls[:] = [
        CallRecord(Decimal("1.00"), Decimal("0.50"), input_tokens=9, output_tokens=9),
        CallRecord(Decimal("1.00"), Decimal("0.02"), input_tokens=100, output_tokens=7),
        CallRecord(Decimal("0.25"), held=True),
        CallRecord(Decimal("1.00"), Decimal("0.01"), input_tokens=0, output_tokens=0),
    ]
    assert cli._step_spend(provider, since=1) == {
        "cost_usd": 0.28,
        "input_tokens": 100,
        "output_tokens": 7,
    }
    # A reported zero is a count; an unanswered call is not one.
    assert _tokens_of(cli._step_spend(provider, since=3)) == (0, 0)
    assert _tokens_of(cli._step_spend(provider, since=4)) == (None, None)


def test_a_probe_plan_over_the_probe_ceiling_refuses_before_any_call(
    tmp_path, monkeypatch
):
    """The probe's dollar ceiling on the judge's and the verify step's
    spend: the planned calls' worst case is priced before the first one
    is sent, and a plan over ``--probe-ceiling-usd`` refuses with exit 2
    naming the setting, no model call made. The judge's workload is the
    review's output, so the plan is computable only after the review --
    the refusal fires there, before the judge's or the verify step's
    first paid call. A ceiling the pre-review estimate (issue #1148) also
    exceeds is refused earlier; the review stub here is never reached, which
    `test_an_over_ceiling_probe_is_refused_before_the_review_runs` pins.
    Fails on revert, where nothing priced the plan against a probe-level
    ceiling: the probe runs on and spends."""
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}),
            encoding="utf-8",
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)

    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    zdr = {
        "data": zdr_payload(model=judge_id, parameters=JUDGE_PARAMETERS)["data"]
        + zdr_payload()["data"],
    }
    fake = OpenRouterFake(
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )

    def factory(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    from atlas_reviewer.openrouter import OpenRouterProvider

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*_live_probe_argv(rows, fixture, tmp_path), "--probe-ceiling-usd", "0.000001"],
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "planned judge and verify calls" in err.getvalue()
    assert "--probe-ceiling-usd" in err.getvalue()
    assert "over the" in err.getvalue()
    # The refusal fired before any judge or verify call: no chat request
    # left the probe, and no report claims a score.
    assert fake.chat_requests() == []
    assert not (tmp_path / "probe" / "report.json").exists()

    # The env sets the same ceiling when the flag is unset: the same
    # refusal, naming the setting.
    fake = OpenRouterFake(
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )

    def factory_env(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        _live_probe_argv(rows, fixture, tmp_path),
        env={
            "ATLAS_OPENROUTER_API_KEY": "sk-test",
            "ATLAS_PROBE_CEILING_USD": "0.000001",
        },
        out=out,
        err=err,
        openrouter_factory=factory_env,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "planned judge and verify calls" in err.getvalue()
    assert "ATLAS_PROBE_CEILING_USD" in err.getvalue()
    assert fake.chat_requests() == []


def _ceiling_probe_world(tmp_path):
    """Rows, fixture, a fake OpenRouter and its factory for a probe whose
    judge and verify providers are live."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        completion,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    # The judge pins temperature and top_p (#1147), so its endpoints list them.
    judge_params = zdr_payload(
        model=judge_id,
        parameters=[
            "reasoning",
            "include_reasoning",
            "max_tokens",
            "tools",
            "temperature",
            "top_p",
        ],
    )["data"]
    zdr = {"data": judge_params + zdr_payload()["data"]}
    fake = OpenRouterFake(
        *[reply(completion(model=judge_id)) for _ in range(5)],
        reply(completion()),
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )

    def factory(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    return rows, fixture, fake, factory


def test_an_over_ceiling_probe_is_refused_before_the_review_runs(tmp_path, monkeypatch):
    """Issue #1148: a probe whose planned cost already exceeds the ceiling
    is refused before the review, so no review attempt is spent on it. The
    review function is never invoked and no model call is made. Fails on
    revert of the pre-review check, where the review runs first and the
    refusal only fires after it."""
    rows, fixture, fake, factory = _ceiling_probe_world(tmp_path)
    reviews: list[int] = []

    def review(args, run, fixture_path):
        reviews.append(1)
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*_live_probe_argv(rows, fixture, tmp_path), "--probe-ceiling-usd", "0.000001"],
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert "before the review" in err.getvalue()
    assert "--probe-ceiling-usd" in err.getvalue()
    assert reviews == []
    assert fake.chat_requests() == []


def test_a_cheap_probe_fits_a_small_ceiling_and_prints_its_figures(
    tmp_path, monkeypatch
):
    """Issue #1148: the judge's and verify step's reservations are sized
    to the estimated reply or the vendor cap, not the model's whole output
    cap, so a probe
    whose real cost is cents fits a $0.50 ceiling that the worst-case plan
    refused. The probe prints the planned reservation and the per-call
    spend it observed. Fails on revert of the sizing, where the five judge
    calls reserve the default cap and the plan is refused over $0.50."""
    rows, fixture, _fake, factory = _ceiling_probe_world(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}), encoding="utf-8"
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [*_live_probe_argv(rows, fixture, tmp_path), "--probe-ceiling-usd", "0.50"],
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    assert "probe planned reservation: judge $" in out.getvalue()
    assert "over 5 call(s)" in out.getvalue()
    assert "probe judge observed spend: $" in out.getvalue()
    assert "5 call(s)" in out.getvalue().split("observed spend")[1]


def test_the_probe_output_caps_follow_the_estimate_floor_and_headroom():
    """The judge's cap is the vendor's 3000, the `max_tokens` its request
    sends, so its reservation is priced from what is sent (#1147); the
    verify call's is the observed estimate times the headroom and the row
    count, never below the floor. The step limits carry the cap and keep a
    valid reasoning hint. Fails if the judge's cap drifts from the vendor's
    figure, or the floor, the headroom or the row scaling is dropped."""
    floor = cli.PROBE_JUDGE_OUTPUT_FLOOR_TOKENS
    per_row = cli.PROBE_JUDGE_OBSERVED_OUTPUT_TOKENS * cli.PROBE_JUDGE_HEADROOM
    assert cli.probe_judge_output_cap_tokens() == 3000
    assert cli.probe_verify_output_cap_tokens(0) == floor
    big = floor // per_row + 5
    assert cli.probe_verify_output_cap_tokens(big) == big * per_row
    assert cli.probe_verify_output_cap_tokens(big) > floor
    # The owner's 2x headroom over the observed per-call estimate, spelled
    # out so a constant changed on both sides of the formula still fails.
    assert cli.PROBE_JUDGE_HEADROOM == 2
    assert cli.probe_verify_output_cap_tokens(10) == (
        10 * cli.PROBE_JUDGE_OBSERVED_OUTPUT_TOKENS * 2
    )
    limits = cli._probe_step_limits(2, Decimal(1), output_cap=floor)
    assert limits.max_output_tokens == floor
    assert limits.reasoning_max_tokens < floor
    assert (
        cli._probe_step_limits(2, Decimal(1)).max_output_tokens
        == cli.CallLimits().max_output_tokens
    )


def test_the_probe_ceiling_resolves_from_the_flag_over_the_env():
    """``--probe-ceiling-usd`` over ``ATLAS_PROBE_CEILING_USD`` over the
    decided default; unlike the key ceiling there is no unset state --
    the ceiling is the probe's spend control -- and an unusable value is
    a usage error naming the setting."""
    unset = argparse.Namespace(probe_ceiling_usd=None)
    assert cli._probe_ceiling(unset, {}) == cli.DEFAULT_PROBE_CEILING_USD
    assert cli._probe_ceiling(unset, {"ATLAS_PROBE_CEILING_USD": "2.50"}) == Decimal(
        "2.50"
    )
    assert cli._probe_ceiling(
        argparse.Namespace(probe_ceiling_usd="3"),
        {"ATLAS_PROBE_CEILING_USD": "2.50"},
    ) == Decimal(3)
    with pytest.raises(cli.UsageError, match="ATLAS_PROBE_CEILING_USD"):
        cli._probe_ceiling(unset, {"ATLAS_PROBE_CEILING_USD": "0"})
    with pytest.raises(cli.UsageError, match="--probe-ceiling-usd"):
        cli._probe_ceiling(argparse.Namespace(probe_ceiling_usd="not-a-number"), {})
    with pytest.raises(cli.UsageError, match="--probe-ceiling-usd"):
        cli._probe_ceiling(argparse.Namespace(probe_ceiling_usd=""), {})


def test_probe_step_limits_size_the_calls_their_inputs_need():
    """One probe step's own limits: the planned count plus one retry
    allowance per planned call, never below the one call the machinery
    requires, at the ceiling given -- never a fixed larger figure, and
    never a review's limits."""
    limits = cli._probe_step_limits(5, Decimal(10))
    assert limits.max_calls == 10
    assert limits.budget_usd == Decimal(10)
    assert limits.per_review is False
    # One retry allowance per planned call, bounded per completion: one
    # call's retries cannot spend a later planned call's slots.
    assert limits.attempts_per_call == 2
    assert cli._probe_step_limits(0, Decimal(10)).max_calls == 1
    assert cli._probe_step_limits(1, Decimal(10)).max_calls == 2
    # The token fields are untouched: the step's calls are checked and
    # priced exactly as the review's are.
    assert limits.max_input_tokens == 200_000
    assert limits.max_output_tokens == 24_000


def test_the_planned_judge_prompts_are_the_ones_the_metric_sends():
    """The sizing plan and the vendor metric share one entry definition:
    the prompts `planned_judge_prompts` prices are the prompts the
    metric's judge actually receives, in generation order -- a generated
    comment with no reference comments in its file, or one whose cleaned
    note or path is empty, is planned and judged alike as no call. Fails
    on revert with the import: the planner does not exist there."""
    from atlas_reviewer.bench_judge import (
        planned_judge_prompts,
        vendor_metric,
        vendor_prompt,
    )
    from atlas_reviewer.parity_key import CitedFinding

    parsed = [aacr.parse_row(row, "v1.json", index) for index, row in enumerate(_ROWS)]
    findings = [
        CitedFinding(
            "calc.py",
            f"generated comment {number} about the rounding",
            "major",
            True,
            line=3,
            end_line=3,
        )
        for number in range(3)
    ] + [
        # No reference comments in this file: no call, planned or sent.
        CitedFinding("other.py", "a comment whose file has no goldens", "minor", True),
        # An empty cleaned note: no call either.
        CitedFinding("calc.py", "   ", "minor", True),
    ]
    sent: list[str] = []

    class RecordingJudge:
        model = "recording-judge"

        def match(
            self,
            path,
            generated_note,
            generated_lines,
            reference_notes,
            reference_lines,
        ):
            sent.append(
                vendor_prompt(
                    path,
                    generated_note,
                    generated_lines,
                    reference_notes,
                    reference_lines,
                )
            )
            return ()

    vendor_metric(parsed, findings, RecordingJudge())
    assert sent == planned_judge_prompts(parsed, findings)
    assert len(sent) == 3


def test_a_judges_spend_past_its_plan_degrades_the_verify_step(tmp_path, monkeypatch):
    """The probe ceiling is one ceiling on the judge's and the verify
    step's spend together, not one per step: the verify step's budget is
    capped at what the ceiling has left after the judge's calls settled,
    so a judge whose settled spend grew past what the plan priced --
    here, a served reply whose reported cost settles above its
    reservation, the tripwire the budget itself records -- leaves the
    verify step only the remainder. A ceiling the judge's calls spent
    past the verify step's plan degrades the verify step to not_run with
    that named: the judge's results are already paid for, so the report
    still carries its benchmarks and the probe exits with the review's
    own code, rather than ending the way the live run did -- a paid
    judge, a boundary exit, no report. Fails on revert, where each
    step's budget carried the whole ceiling and the verify step reserved
    past the combined bound; it also fails on the raise this test
    replaces, where the probe exits at the boundary with no report."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        completion,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}),
            encoding="utf-8",
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)

    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    zdr = {
        "data": zdr_payload(model=judge_id, parameters=JUDGE_PARAMETERS)["data"]
        + zdr_payload()["data"],
    }
    # The judge's last reply settles a reported cost just under the
    # ceiling, far above its reservation: the budget's own tripwire
    # moves the committed spend there, and the verify step's cap is what
    # is left -- too little for its planned call.
    overrun = reply(
        completion(
            model=judge_id,
            usage={"prompt_tokens": 10, "completion_tokens": 5, "cost": 9.9},
        )
    )
    fake = OpenRouterFake(
        *[reply(completion(model=judge_id)) for _ in range(4)],
        overrun,
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )

    def factory(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        _live_probe_argv(rows, fixture, tmp_path),
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    # The review's own exit code: the judge's paid work is not lost to
    # the verify step's ceiling.
    assert code == cli.EXIT_OK, err.getvalue()
    report = json.loads((tmp_path / "probe" / "report.json").read_text())
    verification = report["verification"]
    assert "probe ceiling cannot cover the verify step" in verification["not_run"]
    assert "--probe-ceiling-usd" in verification["not_run"]
    assert verification["model"] is None
    # The live verify provider exists and its budget committed nothing:
    # a measured zero, not the unmeasured None of a scripted step.
    assert verification["cost_usd"] == 0.0
    # The judge's benchmarks are in the report: the vendor section names
    # the live judge that ran them.
    (bench,) = report["benchmarks"]
    assert bench["vendor_metric"]["judge_model"] == judge_id
    # The verify step made no call: only the judge's chat requests left
    # the probe.
    assert len(fake.chat_requests()) == 5


def test_a_verify_call_that_fails_is_named_in_the_report(tmp_path, monkeypatch):
    """A live verify call that fails once it runs -- here an attempt that
    times out, whose reservation the budget holds, and whose retry the
    step's own budget then refuses -- is named in the report as the
    verify step that did not run: the report is still written with the
    judge's paid benchmarks in it, and the probe exits with the review's
    own code. The held reservation stays held and the ceiling is not
    raised. Fails on revert, where the failure escaped the verify step:
    the probe exits at the boundary and the judge's results are lost
    with no report."""
    from atlas_reviewer.openrouter import MODEL_ID, OpenRouterProvider
    from atlas_reviewer.ports import BoundaryError
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        completion,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}),
            encoding="utf-8",
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)

    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    zdr = {
        "data": zdr_payload(model=judge_id, parameters=JUDGE_PARAMETERS)["data"]
        + zdr_payload()["data"],
    }
    # The judge's settled spend sits just under the ceiling, so the
    # verify step's cap is what is left: enough for one attempt, not for
    # the retry a timed-out attempt's held reservation would need (a
    # sized verify call reserves about $0.07, so about $0.10 is left).
    overrun = reply(
        completion(
            model=judge_id,
            usage={"prompt_tokens": 10, "completion_tokens": 5, "cost": 9.85},
        )
    )
    fake = OpenRouterFake(
        *[reply(completion(model=judge_id)) for _ in range(4)],
        overrun,
        BoundaryError("timed out"),
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )
    built: list[OpenRouterProvider] = []

    def factory(key, limits):
        provider = OpenRouterProvider(fake, key, limits=limits)
        built.append(provider)
        return provider

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        _live_probe_argv(rows, fixture, tmp_path),
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    report = json.loads((tmp_path / "probe" / "report.json").read_text())
    verification = report["verification"]
    assert "the verify step's model call failed" in verification["not_run"]
    assert verification["model"] == MODEL_ID
    # The judge's paid benchmarks are in the report.
    (bench,) = report["benchmarks"]
    assert bench["vendor_metric"]["judge_model"] == judge_id
    # The verify call's reservation is held, not released, and the
    # ceiling is unchanged.
    verify = next(provider for provider in built if provider.model_id == MODEL_ID)
    assert verify.budget.calls[0].held is True
    # The failed step's spend is still reported: the held reservation,
    # which the budget counts as committed. Fails on revert, where the
    # not_run section carries no cost_usd.
    assert verify.budget.committed_usd() > 0
    assert verification["cost_usd"] == float(verify.budget.committed_usd())
    # No reply arrived, so no count was reported: None, not a zero.
    assert _tokens_of(verification) == (None, None)
    judge = next(provider for provider in built if provider.model_id == judge_id)
    assert (
        judge.budget.committed_usd() + verify.budget.committed_usd()
        <= cli.DEFAULT_PROBE_CEILING_USD
    )
    assert len(fake.chat_requests()) == 6


def test_the_verify_plan_is_priced_with_the_run_s_own_nonce(tmp_path, monkeypatch):
    """The fence hides nonce occurrences from the block content, so a
    placeholder nonce could measure a verify prompt shorter than the one
    the call sends whenever a golden note happens to contain it. The
    plan is therefore priced with the run's own nonce, which the verify
    call then executes under -- the planned prompt is the prompt. Fails
    on revert, where the plan was priced with the fixed probe nonce and
    the executed call drew its own."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        completion,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}),
            encoding="utf-8",
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)

    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    zdr = {
        "data": zdr_payload(model=judge_id, parameters=JUDGE_PARAMETERS)["data"]
        + zdr_payload()["data"],
    }
    fake = OpenRouterFake(
        *[reply(completion(model=judge_id)) for _ in range(5)],
        reply(completion()),
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )

    def factory(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    planned_with: list[str] = []
    original = cli.planned_verify_prompt

    def spy(rows, event, sources, diff, nonce):
        planned_with.append(nonce)
        return original(rows, event, sources, diff, nonce)

    monkeypatch.setattr(cli, "planned_verify_prompt", spy)

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        _live_probe_argv(rows, fixture, tmp_path),
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    # The executed verify request carries its nonce in the fence rule.
    (_method, _url, _headers, body) = fake.chat_requests()[-1]
    executed_nonce = re.search(
        r'id="([0-9a-f]{16})"', json.loads(body)["messages"][0]["content"]
    ).group(1)
    # The pre-review check prices the merge prompt under a throwaway
    # nonce; the post-review sizing pass is the one the call runs under.
    assert len(planned_with) == 2
    assert planned_with[-1] == executed_nonce


def test_a_judge_call_that_fails_is_named_in_the_report(tmp_path, monkeypatch):
    """A live judge call that fails -- here a non-retryable refused
    status on the metric's first match -- is named in the report as the
    metric that did not run: the report is still written with the
    span-graded score it priced alongside, and the probe exits with the
    review's own code. Fails on revert, where the failure escaped the
    vendor section: the probe exits at the boundary and no report is
    written."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import (
        OpenRouterFake,
        catalog,
        completion,
        key_status,
        reply,
        zdr_payload,
    )

    rows, fixture = _live_probe_fixture(tmp_path)
    run_file = tmp_path / "probe" / "run.json"
    findings = [
        {
            "path": "calc.py",
            "quote": f"generated comment {number} about the rounding",
            "severity": "major",
            "verified": True,
            "line": 3,
            "end_line": 3,
        }
        for number in range(5)
    ]

    def review(args, run, fixture_path):
        run_file.parent.mkdir(parents=True, exist_ok=True)
        run_file.write_text(
            json.dumps({**_RUN_FILE_BODY, "findings": findings}),
            encoding="utf-8",
        )
        return cli.EXIT_OK

    monkeypatch.setattr(cli, "_probe_review", review)

    judge_id = "fixture/judge-model"
    judge_catalog = catalog()
    judge_catalog["data"]["id"] = judge_id
    zdr = {
        "data": zdr_payload(model=judge_id, parameters=JUDGE_PARAMETERS)["data"]
        + zdr_payload()["data"],
    }
    fake = OpenRouterFake(
        reply({}, status=400),
        reply(completion()),
        key=reply(key_status(limit=20, remaining=20)),
        catalogs={judge_id: reply(judge_catalog)},
        zdr=reply(zdr),
    )

    built: list[OpenRouterProvider] = []

    def factory(key, limits):
        provider = OpenRouterProvider(fake, key, limits=limits)
        built.append(provider)
        return provider

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        _live_probe_argv(rows, fixture, tmp_path),
        env={"ATLAS_OPENROUTER_API_KEY": "sk-test"},
        out=out,
        err=err,
        openrouter_factory=factory,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    report = json.loads((tmp_path / "probe" / "report.json").read_text())
    vendor = report["benchmarks"][0]["vendor_metric"]
    assert "the judge's model calls failed" in vendor["not_run"]
    # The failed judge's spend is still reported: whatever its budget
    # holds for the refused call. Fails on revert, where the not_run
    # section carries no cost_usd.
    judge = next(provider for provider in built if provider.model_id == judge_id)
    assert vendor["cost_usd"] == float(judge.budget.committed_usd())
    # The span-graded score the run file priced is still in the report:
    # all five verified findings sit inside the correct golden's span.
    assert report["benchmarks"][0]["results"][0]["own_score"]["hits_on_correct"] == 5
    # The verify step still ran its merge call.
    assert len(fake.chat_requests()) == 2


def test_the_verify_step_reads_sources_under_the_front_parsed_limits(
    tmp_path, monkeypatch
):
    """`_probe_verification` unpacks the head tree under the source
    limits it is handed, not a second parse of the environment. This
    pins that last hop only: the call is made directly, so the probe's
    own hand-down of its front-parsed limits is not covered here. The
    env here parses to the default caps while the passed limits are a
    distinct object, so the two are told apart by identity. Fails on
    revert, where the step called `source_limits(run.env)` itself:
    `read_sources` receives the env's default caps, not the passed
    object."""
    import dataclasses

    from atlas_reviewer.source_archive import DEFAULT_UNPACK

    _rows, fixture = _live_probe_fixture(tmp_path)
    pr_rows = [aacr.parse_row(row, "v1.json", index) for index, row in enumerate(_ROWS)]
    passed = dataclasses.replace(
        DEFAULT_UNPACK, max_archive_bytes=DEFAULT_UNPACK.max_archive_bytes - 1
    )
    seen = []
    original = cli.read_sources

    def recording(archive, diff, paths, limits):
        seen.append(limits)
        return original(archive, diff, paths, limits)

    monkeypatch.setattr(cli, "read_sources", recording)
    run = cli._Run({}, io.StringIO(), io.StringIO(), cli._Credentials({}))
    section = cli._probe_verification(
        argparse.Namespace(allow_live_inference=False),
        run,
        pr_rows,
        fixture,
        {},
        None,
        passed,
    )
    assert section["verify_call_applied"] is True
    assert len(seen) == 1
    assert seen[0] is passed


def test_a_malformed_route_setting_refuses_the_probe_provider_as_usage():
    """A route the environment's settings cannot build -- here a provider
    allowlist with an empty slug -- refuses the probe's provider as a
    usage error naming the route, before the provider's preflight sends
    anything: the operator's input is at fault, as with every other
    front-pass refusal. Fails on revert, where `model_route`'s refusal
    escaped `_bench_provider` unwrapped: it is a boundary error, not
    `UsageError`, and the probe exits 3 instead of 2."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tests.test_openrouter import OpenRouterFake

    fake = OpenRouterFake()

    def factory(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    run = cli._Run(
        {"ATLAS_OPENROUTER_API_KEY": "sk-test", "ATLAS_PROVIDERS": "a,,b"},
        io.StringIO(),
        io.StringIO(),
        cli._Credentials({}),
    )
    with pytest.raises(cli.UsageError, match="route is unusable.*empty slug"):
        cli._bench_provider(
            run,
            "fixture/judge-model",
            argparse.Namespace(key_ceiling_usd=None),
            factory,
        )
    assert fake.requests == []
