# SPDX-License-Identifier: MIT
"""The verification-only mode and the vendor's published metric, both
offline: a scripted model answers the verify call, a scripted judge
answers the coverage calls, and no test touches the network or a key."""

import json

from atlas_reviewer import bench_judge, bench_verify
from atlas_reviewer.aacr import parse_row
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.quotes import read_sources
from atlas_reviewer.synthesis import MERGE_TARGET_PREFIX
from atlas_reviewer.tests.helpers import source_tarball

_HEAD = "4936d01872b8719ede33f9a11dc8e898c33d39e4"
_EVENT = PrEvent("comfyanonymous/ComfyUI", 7952, _HEAD)
_NONCE = "nonce"


def _row(**over: object):
    body: dict[str, object] = {
        "project_main_language": "Python",
        "pr_url": "https://github.com/comfyanonymous/ComfyUI/pull/7952",
        "pr_source_commit": "924d771e18000f4cb223575189daa6d2c6c5a9c1",
        "pr_target_commit": _HEAD,
        "pr_change_line_count": 323,
        "pr_category": "New Feature Additions",
        "is_ai_comment": False,
        "note": "unused_func checks a flag that is never set.",
        "path": "app.py",
        "side": "right",
        "source_model": "",
        "from_line": 3,
        "to_line": 3,
        "category": "Maintainability and Readability",
        "context": "Repo Level",
        "label": 1,
    }
    body.update(over)
    return parse_row(body, "v1.json", 0)


class ScriptedMerge:
    """The scripted verify call: drops the ids its script names, keyed
    on the merge turn's own first line so a prompt that is not the
    merge call matches nothing."""

    def __init__(self, drops: tuple[str, ...] = (), reply: str | None = None) -> None:
        self.drops = drops
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, prompt: object) -> str:
        self.prompts.append(prompt.user)  # type: ignore[attr-defined]
        if self.reply is not None:
            return self.reply
        dispositions = [
            {"id": row_id, "action": "drop", "reason": "the evidence does not hold"}
            for row_id in self.drops
        ]
        return json.dumps({"dispositions": dispositions})


def _sources() -> object:
    tarball = source_tarball(
        {"app.py": b"import os\n\n\ndef unused_func(flag):\n    return flag\n"}
    )
    return read_sources(tarball, "", ("app.py",))


def test_a_correct_golden_that_quotes_the_code_is_kept():
    report = bench_verify.verify_rows(
        [_row(note="    return flag", from_line=5, to_line=5)],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
    )
    assert report["outcomes"]["kept_correct"] == 1
    assert report["filter_precision"] == 1.0
    assert report["survivor_recall"] == 1.0
    assert report["verify_call_applied"] is True
    (row,) = report["rows"]
    assert row["verified"] is True
    assert row["quote_source"] == "head"


def test_an_incorrect_golden_the_verify_call_drops_is_caught():
    row = _row(note="    return flag", from_line=5, to_line=5, label=0)
    report = bench_verify.verify_rows(
        [row], _EVENT, _sources(), ScriptedMerge(drops=(row.row_id,)), _NONCE
    )
    assert report["outcomes"]["dropped_incorrect"] == 1
    # Nothing was kept, so there is no precision to read rather than a
    # zero to trust.
    assert report["filter_precision"] is None


def test_a_golden_that_quotes_nothing_is_dropped_by_the_quote_check():
    report = bench_verify.verify_rows(
        [_row(note="this comment quotes nothing at all")],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
    )
    assert report["outcomes"]["dropped_correct"] == 1
    (row,) = report["rows"]
    assert row["verified"] is False
    assert row["quote_source"] == "not verified"
    assert row["drop_reason"] != ""


def test_a_refused_verify_reply_keeps_every_verified_finding():
    report = bench_verify.verify_rows(
        [_row(note="    return flag")],
        _EVENT,
        _sources(),
        ScriptedMerge(reply="not a merge reply at all"),
        _NONCE,
    )
    assert report["verify_call_applied"] is False
    assert report["refusal"] != ""
    assert report["outcomes"]["kept_correct"] == 1


def test_skipped_rows_are_named_with_their_reasons():
    report = bench_verify.verify_rows(
        [
            _row(project_main_language="C++", path="draw.cpp"),
            _row(from_line=None, to_line=None),
        ],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
    )
    assert report["rows_scored"] == 0
    reasons = {row["reason"] for row in report["rows_skipped"]}
    assert len(reasons) == 2
    assert any("outside the scored slice" in reason for reason in reasons)
    assert any("no line span" in reason for reason in reasons)


def test_the_merge_turn_carries_the_findings_and_not_the_labels():
    model = ScriptedMerge()
    bench_verify.verify_rows(
        [_row(note="    return flag", from_line=5, to_line=5, label=0)],
        _EVENT,
        _sources(),
        model,
        _NONCE,
    )
    (prompt,) = model.prompts
    assert prompt.startswith(MERGE_TARGET_PREFIX)
    # The golden's own text rides as the finding; its grade never does.
    assert "correct" not in prompt
    assert "incorrect" not in prompt


def test_verify_never_calls_the_model_when_nothing_verified():
    model = ScriptedMerge()
    report = bench_verify.verify_rows(
        [_row(note="quotes nothing")], _EVENT, _sources(), model, _NONCE
    )
    assert model.prompts == []
    assert report["outcomes"]["dropped_correct"] == 1


def test_a_span_that_runs_past_the_file_is_not_verified():
    report = bench_verify.verify_rows(
        [_row(note="    return flag", from_line=900, to_line=901)],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
    )
    assert report["outcomes"]["dropped_correct"] == 1


def test_the_removed_side_verifies_against_the_diff():
    diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,4 +1,3 @@\n import os\n"
        "-def gone_func():\n-    return 1\n"
    )
    tarball = source_tarball({"app.py": b"import os\n"})
    report = bench_verify.verify_rows(
        [
            _row(
                note="def gone_func():",
                side="left",
                from_line=2,
                to_line=2,
            )
        ],
        _EVENT,
        read_sources(tarball, diff, ("app.py",)),
        ScriptedMerge(),
        _NONCE,
    )
    assert report["outcomes"]["kept_correct"] == 1
    (row,) = report["rows"]
    assert row["quote_source"] == "removed lines"
    assert report["rows_scored"] == 1


def test_the_adapter_s_row_ids_are_stable_inputs_to_the_verify_harness():
    # The verify mode rides the adapter's own validation: a row that
    # parsed scores, and the report keeps every row's id stable.
    row = _row()
    assert row.row_id.startswith("aacr-bench-v1-p7952-")


def test_contract_error_in_the_reply_fails_closed():
    model = ScriptedMerge(
        reply=json.dumps(
            {"dispositions": [{"id": "unknown-id", "action": "drop", "reason": "x"}]}
        )
    )
    report = bench_verify.verify_rows(
        [_row(note="    return flag")], _EVENT, _sources(), model, _NONCE
    )
    assert report["verify_call_applied"] is False
    assert report["outcomes"]["kept_correct"] == 1


# --- the vendor's published metric ---


def test_the_vendor_prompt_carries_the_numbered_references():
    prompt = bench_judge.vendor_prompt(
        "app.py", "a comment", "3", ["ref one", "ref two"], ["3", "4"]
    )
    assert "all from the same file: app.py" in prompt
    assert "1. [L3] ref one" in prompt
    assert "2. [L4] ref two" in prompt
    assert "return a JSON array of matched numbers on the LAST line" in prompt


def test_parse_matched_reads_the_last_array_and_drops_out_of_range():
    reply = "1. Match\n[1, 2]\nsome prose\n[2, 9]"
    assert bench_judge.parse_matched(reply, 2) == (2,)
    assert bench_judge.parse_matched("no array here", 2) == ()
    assert bench_judge.parse_matched("[not numbers]", 2) == ()


def test_the_metric_groups_by_path_and_counts_one_to_many_coverage():
    rows = [
        _row(note="unused function", path="app.py", from_line=3, to_line=3),
        _row(note="unused helper too", path="app.py", from_line=8, to_line=8),
        _row(note="a sql worry", path="db.py", from_line=2, to_line=2),
    ]
    judge = bench_judge.ScriptedJudge(
        {
            "one comment covering both": (1, 2),
        }
    )
    from atlas_reviewer.parity_key import CitedFinding

    generated = [
        CitedFinding(
            "app.py",
            "one comment covering both",
            "minor",
            True,
            3,
            3,
            "tracing-correctness-and-invariants",
        )
    ]
    metric = bench_judge.vendor_metric(rows, generated, judge)
    assert metric["expected_notes"] == 3
    assert metric["generated_notes"] == 1
    assert metric["matched_file_semantic_notes"] == 2
    assert metric["matched_generated_notes"] == 1
    assert metric["file_semantic_recall_rate"] == 0.667
    assert metric["file_semantic_match_rate"] == 1.0


def test_the_greedy_dedup_excludes_a_duplicate_hit_from_precision():
    rows = [_row(note="unused function", from_line=3, to_line=3)]
    from atlas_reviewer.parity_key import CitedFinding

    def finding(note: str) -> CitedFinding:
        return CitedFinding(
            "app.py", note, "minor", True, 3, 3, "tracing-correctness-and-invariants"
        )

    judge = bench_judge.ScriptedJudge(
        {
            "first": (1,),
            "second": (1,),
        }
    )
    metric = bench_judge.vendor_metric(
        rows, [finding("first"), finding("second")], judge
    )
    assert metric["matched_generated_notes"] == 1
    assert metric["file_semantic_match_rate"] == 0.5
    (_, second) = metric["generated_comments"]
    assert second["hit_new_gt"] is False


def test_the_metric_normalizes_paths_and_skips_empty_notes():
    rows = [_row(note="unused", path="src\\app.py")]
    from atlas_reviewer.parity_key import CitedFinding

    generated = [
        CitedFinding("src/app.py", "unused", "minor", True, 3, 3, "lens"),
        CitedFinding("app.py", "   ", "minor", True, 1, 1, "lens"),
    ]
    judge = bench_judge.ScriptedJudge({"unused": (1,)})
    metric = bench_judge.vendor_metric(rows, generated, judge)
    assert metric["expected_notes"] == 1
    assert metric["generated_notes"] == 1
    assert metric["file_semantic_match_rate"] == 1.0
    assert len(judge.calls) == 1


def test_a_generated_comment_on_a_file_with_no_references_judges_nothing():
    rows = [_row(note="unused", path="app.py")]
    from atlas_reviewer.parity_key import CitedFinding

    generated = [
        CitedFinding("other.py", "a finding", "minor", True, 1, 1, "lens"),
    ]
    metric = bench_judge.vendor_metric(rows, generated, bench_judge.ScriptedJudge({}))
    assert metric["generated_notes"] == 1
    assert metric["matched_generated_notes"] == 0
    assert metric["file_semantic_match_rate"] == 0.0
    assert metric["balanced_score"] == 0.0
    (comment,) = metric["generated_comments"]
    assert comment["matched_gt_indices"] == []


def test_the_report_carries_the_vendor_section_beside_the_own_score(
    tmp_path,
):
    from atlas_reviewer import bench_score

    scored = [
        bench_score.score_run(
            bench_score.BenchRun("run-1", 7952, ()),
            [],
            "v1",
        )
    ]
    payload = bench_score.report(
        scored,
        dataset_version="v1",
        dataset_revision="rev",
        vendor={"file_semantic_recall_rate": 0.5},
    )
    assert payload["vendor_metric"]["file_semantic_recall_rate"] == 0.5
    bare = bench_score.report(scored, dataset_version="v1", dataset_revision="rev")
    assert "vendor_metric" not in bare
