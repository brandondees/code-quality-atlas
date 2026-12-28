# SPDX-License-Identifier: MIT
"""The verification-only mode and the vendor's published metric, both
offline: a scripted model answers the verify call, a scripted judge
answers the coverage calls, and no test touches the network or a key."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest

from atlas_reviewer import bench_judge, bench_verify
from atlas_reviewer.aacr import parse_row
from atlas_reviewer.coordinator import _with_merge, synthesize
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.lens_loop import FinalReply, Spend, TurnRequest
from atlas_reviewer.quotes import read_sources
from atlas_reviewer.redact import Redactor
from atlas_reviewer.synthesis import MERGE_TARGET_PREFIX
from atlas_reviewer.tests.agentic import LIMITS
from atlas_reviewer.tests.helpers import FakeClock, source_tarball
from atlas_reviewer.tracing import trace_from_env

_HEAD = "4936d01872b8719ede33f9a11dc8e898c33d39e4"
_EVENT = PrEvent("comfyanonymous/ComfyUI", 7952, _HEAD)
_NONCE = "nonce"


def _row(version: str = "v1", **over: object):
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
        "from_line": 4,
        "to_line": 4,
        "category": "Maintainability and Readability",
        "context": "Repo Level",
        "label": 1,
    }
    body.update(over)
    return parse_row(body, f"{version}.json", 0)


class ScriptedMerge:
    """The scripted verify call: drops the ids its script names, or
    replays a fixed reply, whatever the merge turn asks — the script is
    the operator's answer, not a keyed match on the prompt."""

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
        diff="",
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
        [row],
        _EVENT,
        _sources(),
        ScriptedMerge(drops=(row.row_id,)),
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["dropped_incorrect"] == 1
    # Nothing was kept, so there is no precision to read rather than a
    # zero to trust.
    assert report["filter_precision"] is None


def test_a_prose_golden_is_grounded_on_its_span_not_its_prose():
    """The verify input is the golden span's own lines, read from the
    tree -- a review comment is not a quotation, so a prose note is not
    fed to the quote check as one. The prose rides as the finding
    statement the verify call judges; the quote check judges the
    span."""
    report = bench_verify.verify_rows(
        [_row(note="this comment quotes nothing at all")],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["kept_correct"] == 1
    (row,) = report["rows"]
    assert row["verified"] is True
    assert row["quote_source"] == "head"


def test_a_golden_whose_span_is_absent_is_unverified_with_the_reason():
    report = bench_verify.verify_rows(
        [_row(note="this comment quotes nothing at all", from_line=900, to_line=900)],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["dropped_correct"] == 1
    (row,) = report["rows"]
    assert row["verified"] is False
    assert row["quote_source"] == "not grounded"
    assert "grounds on nothing in the head tree" in row["drop_reason"]


def test_a_span_that_names_only_blank_lines_is_refused():
    """The fixture's line 3 is an empty line: a span that names only
    blank lines quotes nothing even after the boundary normalization --
    the evidence is refused entirely, and the row is unverified with the
    grounding's own reason, never reaching the verify call."""
    report = bench_verify.verify_rows(
        [_row(note="this comment quotes nothing at all", from_line=3, to_line=3)],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["dropped_correct"] == 1
    (row,) = report["rows"]
    assert row["verified"] is False
    assert row["quote_source"] == "not grounded"
    assert "grounds on nothing in the head tree" in row["drop_reason"]


def test_a_span_starting_on_blank_lines_is_normalized_with_its_bounds():
    """A correct golden whose span starts on blank lines is kept: the
    boundary blanks and the citation bounds are normalized together, so
    the quote check runs at the span the text actually quotes -- not
    drifted past a trim the citation never learned about."""
    # The file's lines 2-3 are blank; the function sits at 4-5. The
    # golden's span (2,5) starts on two blank lines.
    report = bench_verify.verify_rows(
        [
            _row(
                note="    return flag",
                from_line=2,
                to_line=5,
            )
        ],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["kept_correct"] == 1
    (row,) = report["rows"]
    assert row["verified"] is True
    assert row["quote_source"] == "head"


def test_a_refused_verify_reply_keeps_every_verified_finding():
    report = bench_verify.verify_rows(
        [_row(note="    return flag")],
        _EVENT,
        _sources(),
        ScriptedMerge(reply="not a merge reply at all"),
        _NONCE,
        diff="",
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
        diff="",
    )
    assert report["rows_scored"] == 0
    reasons = {row["reason"] for row in report["rows_skipped"]}
    assert len(reasons) == 2
    assert any("outside the scored slice" in reason for reason in reasons)
    assert any("no line span" in reason for reason in reasons)


def test_a_v2_twin_of_a_v1_golden_is_skipped_not_scored_as_dropped():
    """Pooled, the merge call folds the v2 twin into the v1 row and the
    twin scores `dropped_correct` for a golden the step never lost. A
    mutant that scores every row (no cross-version skip) reports two
    scored rows and one dropped_correct."""
    v1 = _row(note="    return flag", from_line=5, to_line=5)
    v2 = _row("v2", note="    return flag", from_line=5, to_line=5)
    assert v1.row_id != v2.row_id
    model = ScriptedMerge(drops=(v2.row_id,))
    report = bench_verify.verify_rows(
        [v1, v2], _EVENT, _sources(), model, _NONCE, diff=""
    )
    assert report["rows_scored"] == 1
    assert report["outcomes"]["dropped_correct"] == 0
    assert [row["row_id"] for row in report["rows_skipped"]] == [v2.row_id]
    assert v1.row_id in report["rows_skipped"][0]["reason"]
    prompt = bench_verify.planned_verify_prompt(
        [v1, v2], _EVENT, _sources(), "", _NONCE
    )
    assert prompt is not None and v2.row_id not in prompt


def test_a_v2_golden_that_differs_from_its_v1_row_is_still_scored():
    """Only an identical twin is skipped: a v2 row with another label is
    its own golden."""
    v1 = _row(note="    return flag", from_line=5, to_line=5)
    v2 = _row("v2", note="    return flag", from_line=5, to_line=5, label=0)
    report = bench_verify.verify_rows(
        [v1, v2], _EVENT, _sources(), ScriptedMerge(), _NONCE, diff=""
    )
    assert report["rows_scored"] == 2


def test_a_golden_annotated_at_another_commit_is_skipped_by_name():
    """Its lines are another tree's -- another push's, or another
    repository's with the same pull request number (#1439) -- so it scored
    as a golden the step dropped, and lowered the recall."""
    here = _row(note="    return flag", from_line=5, to_line=5)
    elsewhere = _row(note="another tree", from_line=50, pr_target_commit="f" * 40)
    report = bench_verify.verify_rows(
        [here, elsewhere], _EVENT, _sources(), ScriptedMerge(), _NONCE, diff=""
    )
    assert report["rows_scored"] == 1
    assert report["survivor_recall"] == 1.0
    (skipped,) = report["rows_skipped"]
    assert skipped["row_id"] == elsewhere.row_id
    assert skipped["reason"] == (
        f"the golden was annotated at {'f' * 40}, the run reviewed {_HEAD}"
    )


def test_the_merge_turn_carries_the_findings_and_not_the_labels():
    model = ScriptedMerge()
    bench_verify.verify_rows(
        [_row(note="    return flag", from_line=5, to_line=5, label=0)],
        _EVENT,
        _sources(),
        model,
        _NONCE,
        diff="",
    )
    (prompt,) = model.prompts
    assert prompt.startswith(MERGE_TARGET_PREFIX)
    # The golden's own text rides as the finding; its grade never does.
    assert "correct" not in prompt
    assert "incorrect" not in prompt


def test_verify_never_calls_the_model_when_nothing_verified():
    model = ScriptedMerge()
    report = bench_verify.verify_rows(
        [_row(note="quotes nothing", from_line=900, to_line=900)],
        _EVENT,
        _sources(),
        model,
        _NONCE,
        diff="",
    )
    assert model.prompts == []
    assert report["outcomes"]["dropped_correct"] == 1
    # The call's state is its own fact: it did not run, and the report
    # says why rather than reading the absence as a pass.
    assert report["verify_call_applied"] is False
    assert "no golden survived the quote check" in report["not_run"]


def test_a_span_that_runs_past_the_file_is_not_verified():
    report = bench_verify.verify_rows(
        [_row(note="    return flag", from_line=900, to_line=901)],
        _EVENT,
        _sources(),
        ScriptedMerge(),
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["dropped_correct"] == 1


def test_removed_lines_are_numbered_by_the_old_side_of_each_hunk():
    section = "@@ -10,2 +4 @@\n keep\n-gone\n"
    assert bench_verify._numbered_removed(section) == {11: "gone"}


def test_the_removed_side_verifies_against_the_diff():
    diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,4 +1,3 @@\n import os\n"
        "-def gone_func():\n-    return 1\n"
    )
    tarball = source_tarball({"app.py": b"import os\n"})
    report = bench_verify.verify_rows(
        [
            _row(
                note="the function redefines the route",
                side="left",
                from_line=2,
                to_line=2,
            )
        ],
        _EVENT,
        read_sources(tarball, diff, ("app.py",)),
        ScriptedMerge(),
        _NONCE,
        diff=diff,
    )
    assert report["outcomes"]["kept_correct"] == 1
    (row,) = report["rows"]
    assert row["quote_source"] == "removed lines"
    assert report["rows_scored"] == 1


def test_a_left_side_span_bounded_by_removed_blank_lines_is_normalized():
    """The left side trims the same way the head side does: a correct
    golden whose span starts and ends on removed blank lines is kept, and
    the verify call is handed the span its text actually quotes. The
    removed-lines quote check matches text, not line numbers, so the
    outcome alone cannot see the trim; the citation the verify call
    reads can (the mutant that trims only the head side's span cites
    `app.py:2-5` and fails here)."""
    # Old lines 2 and 5 are removed blank lines; the removed function
    # sits at 3-4. The golden's span (2,5) starts and ends on a blank.
    diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,5 +1,1 @@\n import os\n"
        "-\n-def gone_func():\n-    return 1\n-\n"
    )
    tarball = source_tarball({"app.py": b"import os\n"})
    merge = ScriptedMerge()
    report = bench_verify.verify_rows(
        [
            _row(
                note="the function redefines the route",
                side="left",
                from_line=2,
                to_line=5,
            )
        ],
        _EVENT,
        read_sources(tarball, diff, ("app.py",)),
        merge,
        _NONCE,
        diff=diff,
    )
    assert report["outcomes"]["kept_correct"] == 1
    (row,) = report["rows"]
    assert row["verified"] is True
    assert row["quote_source"] == "removed lines"
    (prompt,) = merge.prompts
    assert " app.py:3-4 " in prompt
    assert "    evidence: def gone_func():\n    return 1\n" in prompt


def test_a_left_side_span_absent_from_the_diff_is_not_grounded():
    tarball = source_tarball({"app.py": b"import os\n"})
    report = bench_verify.verify_rows(
        [
            _row(
                note="the function redefines the route",
                side="left",
                from_line=90,
                to_line=90,
            )
        ],
        _EVENT,
        read_sources(tarball, "", ("app.py",)),
        ScriptedMerge(),
        _NONCE,
        diff="--- a/app.py\n+++ b/app.py\n@@ -1,4 +1,3 @@\n import os\n",
    )
    assert report["outcomes"]["dropped_correct"] == 1
    (row,) = report["rows"]
    assert row["quote_source"] == "not grounded"
    assert "grounds on nothing among the diff's removed lines" in row["drop_reason"]


def test_a_mixed_left_side_span_is_named_as_its_own_gap_class():
    """A left-side golden whose span takes in a context line and two
    removed lines is not grounded on its removed run -- it never reaches
    the verify call and is dropped -- and the report names it as a mixed
    span: its row id under `mixed_left_spans` and its own drop reason. A
    left-side span with no removed line at all keeps the general
    ungrounded reason and stays out of the list, and so does a span
    made only of removed lines, which grounds. Mutants: `mixed_span`
    never set (the list is empty and the reason is the general one);
    the class widened to every ungrounded left-side span (row 90 joins
    the list); a mixed span grounded on its removed run (the row reads
    verified and the merge prompt cites it)."""
    # Old line 1 is context; old lines 2-3 are removed.
    diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,3 +1,1 @@\n import os\n"
        "-def gone_func():\n-    return 1\n"
    )
    tarball = source_tarball({"app.py": b"import os\n"})
    merge = ScriptedMerge()
    rows = [
        _row(note="mixed", side="left", from_line=1, to_line=3),
        _row(note="absent", side="left", from_line=90, to_line=90),
        _row(note="removed", side="left", from_line=2, to_line=3),
    ]
    report = bench_verify.verify_rows(
        rows,
        _EVENT,
        read_sources(tarball, diff, ("app.py",)),
        merge,
        _NONCE,
        diff=diff,
    )
    mixed, absent, removed = report["rows"]
    assert report["mixed_left_spans"] == [mixed["row_id"]]
    assert mixed["verified"] is False
    assert mixed["quote_source"] == "not grounded"
    assert mixed["outcome"] == "dropped_correct"
    assert "mixed left-side span" in mixed["drop_reason"]
    assert "mixed left-side span" not in absent["drop_reason"]
    assert "grounds on nothing among the diff's removed lines" in absent["drop_reason"]
    assert removed["verified"] is True
    (prompt,) = merge.prompts
    assert " app.py:2-3 " in prompt
    assert " app.py:1-3 " not in prompt


def test_a_cluster_reply_merges_goldens_with_the_merge_named():
    """A cluster's merged-away golden is not a lost finding (#1440): it
    is counted on its own with the merge named, and the recall reads it as
    the survivor it was merged into. Mutant: a merged row scored by its
    own id, which reads `dropped_correct` and a recall of 0.5."""
    first = _row(note="the same defect once", from_line=4, to_line=5)
    second = _row(note="the same defect twice", from_line=5, to_line=5)
    model = ScriptedMerge(
        reply=json.dumps(
            {
                "clusters": [
                    {"ids": [first.row_id, second.row_id], "reason": "one defect"}
                ]
            }
        )
    )
    report = bench_verify.verify_rows(
        [first, second],
        _EVENT,
        _sources(),
        model,
        _NONCE,
        diff="",
    )
    assert report["outcomes"]["kept_correct"] == 1
    assert report["outcomes"]["merged_correct"] == 1
    assert report["outcomes"]["dropped_correct"] == 0
    assert report["survivor_recall"] == 1.0
    assert report["filter_precision"] == 1.0
    (merged_row,) = [r for r in report["rows"] if r["outcome"] == "merged_correct"]
    assert merged_row["drop_reason"].startswith("merged into finding ")
    kept = [row for row in report["rows"] if row["outcome"] == "kept_correct"]
    (survivor,) = kept
    assert merged_row["drop_reason"] == f"merged into finding {survivor['row_id']}"


def test_two_incorrect_goldens_merged_are_not_a_caught_comment():
    """Merging two bad comments judged neither of them false, so nothing
    reads as caught, and both count against the precision."""
    rows = [
        _row(note="wrong once", from_line=5, to_line=5, label=0),
        _row(note="wrong twice", from_line=5, to_line=5, label=0),
    ]
    reply = {"clusters": [{"ids": [r.row_id for r in rows], "reason": "one"}]}
    report = bench_verify.verify_rows(
        rows,
        _EVENT,
        _sources(),
        ScriptedMerge(reply=json.dumps(reply)),
        _NONCE,
        diff="",
    )
    assert report["outcomes"] == {
        "kept_correct": 0,
        "kept_incorrect": 1,
        "dropped_correct": 0,
        "dropped_incorrect": 0,
        "merged_correct": 0,
        "merged_incorrect": 1,
    }
    assert report["filter_precision"] == 0.0


def test_the_benchmarks_first_turn_is_the_reviews_own():
    """The verify step measures the review's merge call, so both send the
    same first turn for the same findings, with no context and no prior
    rounds: head excerpts included (#1440). The plan that sizes the call's
    reservation reads the same prompt. Mutant: the excerpts dropped from
    the benchmark's turn."""
    rows = [_row(note="returns the flag unchecked", from_line=5, to_line=5)]
    sources = _sources()
    model = ScriptedMerge()
    report = bench_verify.verify_rows(rows, _EVENT, sources, model, _NONCE, diff="")

    findings = bench_verify._minted(bench_verify._stage(rows, sources, {}))
    seen: list[TurnRequest] = []

    class Recording:
        name = "recording"

        def worst_case_usd(self, request):
            return Decimal("0.01")

        def turn(self, request):
            seen.append(request)
            return FinalReply("{}", cost_usd=Decimal(0))

    clock = FakeClock()
    limits = LIMITS.resolve(cross_limits=False)
    _with_merge(
        replace(synthesize([]), findings=tuple(findings)),
        _EVENT,
        (),
        None,
        Recording(),
        Spend(limits),
        limits,
        clock,
        clock.monotonic() + 600.0,
        _NONCE,
        trace_from_env({}, scrub=str),
        Redactor(),
        head=sources.head,
    )
    (request,) = seen
    (first,) = request.messages
    assert model.prompts == [first.text]
    assert "code at head:" in first.text
    assert "        5|     return flag" in first.text
    planned = bench_verify.planned_verify_prompt(rows, _EVENT, sources, "", _NONCE)
    assert planned == request.system + first.text
    # The review runs a tool loop before this call; the benchmark does not.
    assert report["tool_loop_ran"] is False


def test_contract_error_in_the_reply_fails_closed():
    model = ScriptedMerge(
        reply=json.dumps({"dispositions": [{"id": "unknown-id", "action": "drop"}]})
    )
    report = bench_verify.verify_rows(
        [_row(note="    return flag")],
        _EVENT,
        _sources(),
        model,
        _NONCE,
        diff="",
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


def test_the_metric_normalizes_paths_and_counts_invalid_notes_in_the_denominator():
    rows = [_row(note="unused", path="src\\app.py")]
    from atlas_reviewer.parity_key import CitedFinding

    generated = [
        CitedFinding("src/app.py", "unused", "minor", True, 3, 3, "lens"),
        CitedFinding("app.py", "   ", "minor", True, 1, 1, "lens"),
    ]
    judge = bench_judge.ScriptedJudge({"unused": (1,)})
    metric = bench_judge.vendor_metric(rows, generated, judge)
    assert metric["expected_notes"] == 1
    # The vendor's own denominator: every raw non-empty generated note
    # counts, before the cleaning and whatever its path -- the comment
    # that matches nothing stays in the denominator the report reads
    # precision against, while the judge itself never sees it.
    assert metric["generated_notes"] == 2
    assert metric["file_semantic_match_rate"] == 0.5
    assert len(judge.calls) == 1


def test_the_rates_are_zero_not_none_when_the_denominator_is_empty():
    metric = bench_judge.vendor_metric([], [], bench_judge.ScriptedJudge({}))
    assert metric["expected_notes"] == 0
    assert metric["generated_notes"] == 0
    assert metric["file_semantic_match_rate"] == 0.0
    assert metric["file_semantic_recall_rate"] == 0.0
    assert metric["balanced_score"] == 0.0


def test_the_lines_field_renders_the_vendor_s_way():
    assert bench_judge._lines_field(5, 5) == "5-5"
    assert bench_judge._lines_field(5, 9) == "5-9"
    assert bench_judge._lines_field(None, None) == "?"


def test_the_vendor_section_names_the_judge_model_and_its_call_settings():
    rows = [_row(note="unused", from_line=3, to_line=3)]
    from atlas_reviewer.parity_key import CitedFinding

    generated = [CitedFinding("app.py", "unused", "minor", True, 3, 3, "lens")]
    metric = bench_judge.vendor_metric(
        rows, generated, bench_judge.ScriptedJudge({"unused": (1,)})
    )
    assert metric["judge_model"] is None
    # The vendor's settings are the call's targets; the scripted judge
    # makes no request, so the applied sampling is unknown and unpinned.
    assert metric["judge_sampling"] == {
        "vendor_targets": {
            "temperature": 0,
            "top_p": 0.95,
            "max_output_tokens": 3000,
            "thinking": "disabled",
        },
        "applied": "unknown -- this judge makes no request of its own",
        "pinned": False,
    }


class _AppliedJudge(bench_judge.ScriptedJudge):
    """A scripted judge that reports the sampling it sent, the way the
    live judge does: the report reads `applied_sampling`."""

    def __init__(self, applied: dict[str, float]) -> None:
        super().__init__({})
        object.__setattr__(self, "_applied", applied)

    def applied_sampling(self) -> dict[str, float]:
        return dict(self._applied)  # type: ignore[attr-defined]


def test_the_report_lists_the_sampling_the_judge_sent_and_what_it_did_not():
    """The report's `applied` is exactly what the judge reports sent,
    `not_applied` names the vendor targets missing from it, and `pinned`
    is False while any target is missing. A mutant that reports
    `pinned` True from the targets, or omits `not_applied`, fails."""
    sent = {"temperature": 0, "top_p": 0.95}
    metric = bench_judge.vendor_metric([_row()], [], _AppliedJudge(sent))
    sampling = metric["judge_sampling"]
    assert sampling["applied"] == sent
    assert sampling["not_applied"] == ["max_output_tokens", "thinking"]
    assert sampling["pinned"] is False

    every = dict(bench_judge.VENDOR_JUDGE_SAMPLING)
    full = bench_judge.vendor_metric([_row()], [], _AppliedJudge(every))
    assert full["judge_sampling"]["pinned"] is True
    assert full["judge_sampling"]["not_applied"] == []


def test_the_live_judge_sends_its_sampling_on_the_request_and_reports_it_once_served():
    """`OpenRouterJudge.match` passes all four vendor settings to the
    provider (sampling, the 3000-token cap, thinking off) and reports them
    applied, with the report reading `pinned`, only after a call was
    served. Calls the judge with a recording provider: a mutant that drops
    the `sampling`, `max_output_tokens` or `reasoning_off` argument fails
    the `seen` assertion, one that reports before any call fails the first
    assertion, and one that reports only the two sampling parameters
    leaves `pinned` False."""
    seen: list[tuple[dict[str, float] | None, int | None, bool]] = []

    class Recorder:
        def complete(
            self, prompt, *, sampling=None, max_output_tokens=None, reasoning_off=False
        ):
            seen.append((sampling, max_output_tokens, reasoning_off))
            return "[1]"

    judge = bench_judge.OpenRouterJudge("m", Recorder())  # type: ignore[arg-type]
    assert judge.applied_sampling() == {}
    assert (
        bench_judge.vendor_metric([_row()], [], judge)["judge_sampling"]["pinned"]
        is False
    )
    assert judge.match("app.py", "n", "1-1", ["r"], ["1-1"]) == (1,)
    assert seen == [({"temperature": 0, "top_p": 0.95}, 3000, True)]
    assert judge.applied_sampling() == bench_judge.VENDOR_JUDGE_SAMPLING
    after = bench_judge.vendor_metric([_row()], [], judge)["judge_sampling"]
    assert after["pinned"] is True
    assert after["not_applied"] == []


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


def test_the_judge_reads_the_findings_prose_not_its_quoted_source():
    """A benchmark judge compares review comments. A run file that
    records a finding's prose sends that prose; the quoted evidence is
    source lines, and sent as the comment it matched nothing it should."""
    from atlas_reviewer.parity_key import CitedFinding

    rows = [_row(note="unused function", from_line=3, to_line=3)]
    generated = [
        CitedFinding(
            "app.py",
            "def unused_func(flag):",
            "minor",
            True,
            3,
            3,
            "lens",
            message="unused_func is never called. Fix: delete it.",
        )
    ]
    judge = bench_judge.ScriptedJudge(
        {"unused_func is never called. Fix: delete it.": (1,)}
    )
    metric = bench_judge.vendor_metric(rows, generated, judge)
    assert metric["matched_generated_notes"] == 1
    assert judge.calls == [("app.py", "unused_func is never called. Fix: delete it.")]


def test_a_run_file_from_before_the_message_field_still_sends_its_quote():
    from atlas_reviewer.parity_key import CitedFinding

    rows = [_row(note="unused function", from_line=3, to_line=3)]
    generated = [CitedFinding("app.py", "the quote", "minor", True, 3, 3, "lens")]
    judge = bench_judge.ScriptedJudge({"the quote": (1,)})
    metric = bench_judge.vendor_metric(rows, generated, judge)
    assert metric["generated_notes"] == 1
    assert metric["matched_generated_notes"] == 1


@pytest.mark.parametrize(
    ("reply", "usable"),
    [
        ("1. No match\n[]", True),
        ("[1]", True),
        ("[1, 9]", True),
        ("[9]", False),
        ("I cannot help", False),
        ("matches: 1 and 3", False),
        ("", False),
    ],
)
def test_a_judge_that_never_answered_is_counted(reply, usable):
    """A refusal read as "no match", so a broken judge looked like a review
    that found nothing (#1441). The vendor's number is unchanged."""

    from atlas_reviewer.parity_key import CitedFinding

    class Refusing:
        def complete(self, prompt, **_settings):
            return reply

    judge = bench_judge.OpenRouterJudge("m", Refusing())  # type: ignore[arg-type]
    finding = CitedFinding("app.py", "q", "minor", True, 3, 3, "lens")
    metric = bench_judge.vendor_metric([_row()], [finding], judge)
    assert metric["unusable_replies"] == (0 if usable else 1)
    assert metric["unusable_reply_paths"] == ([] if usable else ["app.py"])
    assert metric["matched_generated_notes"] == len(bench_judge.parse_matched(reply, 1))
