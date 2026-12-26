# SPDX-License-Identifier: MIT
import time

import pytest

from atlas_reviewer.archive import ArchiveMember, ArchiveRead
from atlas_reviewer.domain import Conclusion, Missing, SourceKey, SourceKind
from atlas_reviewer.evidence import (
    LOG_TAIL_CHARS,
    artifact_contents_item,
    in_history_order,
    issue_refs,
    job_log_item,
    parse_artifacts,
    parse_check_runs,
    parse_commit_entries,
    parse_issue_comment,
    parse_jobs,
    parse_pull,
    parse_review,
    parse_review_comment,
    parse_workflow_runs,
    tool_evidence,
)
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import ToolAbsent, ToolRan, ToolSpec

from .helpers import HEAD, NOW, OLD, fake_token

R = Redactor()
RUN = {
    "id": 5,
    "name": "ci",
    "head_sha": HEAD,
    "status": "completed",
    "conclusion": "failure",
    "path": "ci.yml",
}


@pytest.mark.parametrize(
    "items",
    [
        [1],
        [{"name": "x", "head_sha": HEAD, "status": "completed", "id": True}],
        [{"name": 3, "head_sha": HEAD, "status": "completed", "id": 1}],
    ],
)
def test_malformed_github_shapes_are_boundary_errors(items):
    with pytest.raises(BoundaryError):
        parse_check_runs(items, NOW, R)


def test_check_run_records_provenance_tool_and_pending_state():
    items = [
        {
            "id": 9,
            "name": "gate",
            "head_sha": HEAD,
            "status": "queued",
            "app": "?",
            "output": None,
        }
    ]
    (item,) = parse_check_runs(items, NOW, R)
    assert item.provenance.source_id == "check_run:9"
    assert item.tool.name == "unknown-app"
    assert item.conclusion is Conclusion.PENDING
    assert item.fetched_at == NOW


def test_unrecognised_conclusion_is_unreported():
    run = {**RUN, "conclusion": "something-new"}
    (wf,) = parse_workflow_runs([run], NOW, R)
    assert wf.item.conclusion is Conclusion.UNREPORTED
    assert wf.item.tool.version == f"ci.yml@{HEAD[:12]}"


def test_expired_artifact_has_no_verdict():
    art = {
        "id": 1,
        "name": "cov",
        "expired": True,
        "size_in_bytes": True,
        "workflow_run": {"id": 5, "head_sha": HEAD},
    }
    (ref,) = parse_artifacts([art], NOW, R)
    assert ref.item.conclusion is Conclusion.UNREPORTED
    assert ref.item.provenance.key.kind is SourceKind.ARTIFACT
    assert ref.expired is True
    assert ref.size_in_bytes is None


def _job(**overrides):
    (wf,) = parse_workflow_runs([RUN], NOW, R)
    job = {
        "id": 77,
        "name": "test",
        "head_sha": HEAD,
        "status": "completed",
        "conclusion": "failure",
        **overrides,
    }
    return parse_jobs([job], wf, NOW, R)[0]


def test_job_carries_its_run_name_sha_and_provenance():
    job = _job()
    assert job.item.provenance.key == SourceKey(SourceKind.JOB, "ci / test")
    assert job.item.provenance.source_id == "job:77"
    assert job.item.conclusion is Conclusion.FAILURE
    with pytest.raises(BoundaryError):
        _job(head_sha=None)


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://api.github.com/repos/o/r/check-runs/9001", 9001),
        ("https://api.github.com/repos/o/r/check-runs/9001/annotations", None),
        ("https://api.github.com/repos/o/r/check-suites/9001", None),
        (None, None),
        (42, None),
    ],
)
def test_job_check_run_link_comes_only_from_the_documented_url(url, expected):
    assert _job(check_run_url=url).check_run_id == expected


def test_job_without_check_run_url_has_no_check_run_link():
    assert _job().check_run_id is None


def test_job_log_tail_keeps_the_end_and_is_redacted():
    text = "x" * (LOG_TAIL_CHARS * 2) + "\npassword=supersecretvalue\nFAILED test_a"
    item = job_log_item(_job(), text.encode(), NOW, R)
    assert item.detail.text.endswith("FAILED test_a")
    assert "supersecretvalue" not in item.detail.text
    assert item.provenance.source_id == "job_log:77"
    assert item.provenance.key.kind is SourceKind.WORKFLOW_LOG
    assert job_log_item(_job(), b"short", NOW, R).detail.text == "short"


def test_a_private_key_straddling_the_log_tail_cut_is_still_redacted():
    body = "\n".join(["K" * 63] * (LOG_TAIL_CHARS // 64))
    key = f"-----BEGIN PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY-----"
    text = "x" * LOG_TAIL_CHARS + "\n" + key + "\nFAILED test_a"
    item = job_log_item(_job(), text.encode(), NOW, R)
    assert "KKKK" not in item.detail.text
    assert item.detail.text.endswith("[REDACTED:private-key]\nFAILED test_a")
    assert item.detail.truncated_from is not None


def test_artifact_contents_are_redacted_excerpts_with_provenance():
    art = {"id": 4, "name": "cov", "workflow_run": {"id": 5, "head_sha": HEAD}}
    (ref,) = parse_artifacts([art], NOW, R)
    read = ArchiveRead((ArchiveMember("a.txt", "token=abcdefghijkl"),))
    item = artifact_contents_item(ref, read, NOW, R)
    assert item.provenance.key.name == "cov (contents)"
    assert item.provenance.source_id == "artifact:4:zip"
    assert item.head_sha == HEAD
    assert "abcdefghijkl" not in item.detail.text
    empty = artifact_contents_item(ref, ArchiveRead(), NOW, R)
    assert empty.detail.text == "(no readable text entries)"


def test_pull_parsing_extracts_closing_issue_refs_only():
    pull = {"title": "t", "body": None, "head": {"sha": HEAD, "ref": "b"}}
    assert parse_pull(pull, R).issue_refs == ()
    assert issue_refs("Fixes #7, closes #8 and mentions #9; resolved #7 #1") == (7, 8)


@pytest.mark.parametrize(
    ("value", "parsed"), [(3, 3), (0, 0), (-1, None), (True, None), ("3", None)]
)
def test_pull_parsing_keeps_only_a_usable_changed_file_count(value, parsed):
    pull = {"title": "t", "head": {"sha": HEAD, "ref": "b"}, "changed_files": value}
    assert parse_pull(pull, R).changed_files == parsed
    del pull["changed_files"]
    assert parse_pull(pull, R).changed_files is None


@pytest.mark.parametrize(
    ("body", "refs"),
    [
        ("Closes #12", (12,)),
        ("Closes: #12", (12,)),
        ("CLOSES: #12", (12,)),
        ("closes o/r#12", (12,)),
        ("Closes: O/R#12", (12,)),
        ("Closes https://github.com/o/r/issues/12", (12,)),
        ("Resolves #10, resolves #123, resolves o/r#4", (10, 123, 4)),
        # Another repository's issue is not read (D1298).
        ("closes o/other#12", ()),
        ("Closes https://github.com/o/other/issues/12", ()),
        ("Closes https://github.com/o/r/pull/12", ()),
        ("Closes https://example.com/o/r/issues/12", ()),
        # What GitHub shows as no reference.
        ("<!-- Closes #99 -->", ()),
        ("<!--\nCloses #99\n-->\nCloses #1", (1,)),
        ("Write `Closes #99` to link one. Closes #1", (1,)),
        ("``Closes `#99` ``", ()),
        ("```md\nCloses #99\n```\nCloses #1", (1,)),
        ("~~~\nCloses #99\n```\n~~~\nCloses #1", (1,)),
        ("```\nCloses #99", ()),
        # A stray backtick hides nothing past its own paragraph.
        ("It`s broken.\n\nCloses #1\n\nIt`s fixed.", (1,)),
        ("Closes `x` #99", ()),
        # GitHub's web form saves CRLF.
        ("```\r\ncode\r\n```\r\n\r\nCloses #1", (1,)),
        ("It`s broken.\r\n\r\nCloses #1\r\n\r\nIt`s fixed.", (1,)),
        ("<!--\r\nCloses #99\r\n-->\r\nCloses #1", (1,)),
        # An escaped backtick opens no code span; an escaped backslash does
        # not escape the backtick after it.
        ("\\`Closes #5\\`", (5,)),
        ("\\\\`Closes #99`", ()),
        ("\\\\\\`Closes #5\\`", (5,)),
        # An indented block is code, and opens neither a fence nor a comment.
        ("Text:\n\n    ```\n\nCloses #1", (1,)),
        ("Text:\n\n    <!--\n\nCloses #1", (1,)),
        ("Text:\n\n    Closes #99\n\nCloses #1", (1,)),
        # A fence ends with the list item it is in, and only on its own marks.
        ("- Example:\n  ```\n  code\n\nCloses #1", (1,)),
        ("- Example:\n\n  ```\n  Closes #99\n  ```\n- Closes #1", (1,)),
        ("```\n```~\nCloses #99\n```\nCloses #1", (1,)),
        ("```\n    ```\nCloses #99\n```\nCloses #1", (1,)),
        ("- a\n\n  ```\n      ```\n  Closes #99\n  ```\n- Closes #1", (1,)),
        ("```\nCloses #99\n   ```\nCloses #1", (1,)),
        # A code span stays in its own block.
        ("- Use `foo\n- Closes #1\n- Use bar`", (1,)),
        ("# The `x\nCloses #1\n\nand y`", (1,)),
        ("Use `a\nCloses #99\nb` here", ()),
        # Only a comment that starts a line runs on past its own paragraph.
        ("Adds a <!-- marker.\n\nCloses #1", (1,)),
        ("A <!-- note\n\nCloses #99\n--> Closes #1", (99, 1)),
        ("A <!-- note\nCloses #99\n--> Closes #1", (1,)),
        ("<!-- a --> b <!-- c\n\nCloses #99\n-->\nCloses #1", (1,)),
        ("Mind the `<!--` mark.\n\nCloses #1", (1,)),
        ("Use `<!--\nx` here.\n\nCloses #1", (1,)),
        ("Mind the \\<!-- mark.\n\nCloses #1", (1,)),
        # A comment that starts a line is no part of the text before it.
        ("It`s\n<!-- don`t\nCloses #99\n-->\nCloses #1", (1,)),
        ("<!-- a\n\n```\n- b\n-->\nCloses #1", (1,)),
        ("Closes #1 <!-- never closed\n\nCloses #99", (1, 99)),
        ("<!-- never closed\n\nCloses #99", ()),
        # No reference spans what stood between its two halves.
        ("Closes\n```\nexample\n```\n#99", ()),
        ("Closes\n\n    example\n\n#99", ()),
        ("Closes\n\n#99", ()),
        ("Closes\n#1", (1,)),
        # A paragraph after a nested list goes back to the item it lines up with.
        ("1. foo\n   - bar\n\n    Closes #1", (1,)),
        ("- a\n  - b\n    - c\n\n     Closes #1\n\n   Closes #2", (1, 2)),
        ("- a\n  - b\n\n  ```\n  Closes #99\n  ```\n  Closes #1", (1,)),
        ("- a\n  - b\n\nText:\n\n    Closes #99", ()),
        ("1. foo\n   - bar\n\n       Closes #1\n\n           Closes #99", (1,)),
        # Five blanks after an item's mark make its text code.
        ("-     Closes o/r#99\n\nCloses #1", (1,)),
        ("-    Closes #1", (1,)),
        ("1. a\n2.     Closes #99", ()),
        ("a\n-     Closes #99", ()),
        ("-     a\n\n  Closes #1\n\n      Closes #99", (1,)),
        ("-     \n  Closes #1", (1,)),
        # In a paragraph, neither of these starts an item.
        ("a\n2.     Closes #1", (1,)),
        ("a\n      -     Closes #1", (1,)),
        # A fence left of a list item's text ends the list.
        ("- item\n```\nCloses #99\n```\nCloses #1", (1,)),
    ],
)
def test_closing_references_are_read_as_github_reads_them(body, refs):
    """Issue #1537: every form but `Closes #12` was passed over, and the
    linked-issue check then did not run, with no word of it."""
    assert issue_refs(body, "o/r") == refs


@pytest.mark.parametrize(
    "piece",
    [
        "a\n",
        "<!-- ",
        "a <!-- ",
        "a <!-- -->",
        "<!--\n- ",
        "`a\n",
        "".join(" " * n + "- a\n" for n in range(0, 300, 2)) + "\n" * 9_000,
        " ".join("`" * n for n in range(1, 362)),
    ],
    ids=[
        "lines",
        "comments",
        "marks-in-text",
        "comments-in-text",
        "comment-lines",
        "code-spans",
        "nested-lists",
        "unlike-backticks",
    ],
)
def test_a_body_as_long_as_github_takes_is_read_in_linear_time(piece):
    """The author writes the body and every review reads it: 64 K of short
    lines in one block took 54 s, and takes under 0.1 s read once."""
    body = (piece * (65_536 // len(piece) + 1))[:65_536]
    started = time.process_time()
    issue_refs(body, "o/r")
    assert time.process_time() - started < 2


def test_a_pull_says_how_many_closed_issues_it_left_out():
    body = "Closes #1\nCloses #2\nCloses #3\nCloses #4\nCloses #4\nCloses o/r#5"
    pull = {"title": "t", "body": body, "head": {"sha": HEAD, "ref": "b"}}
    info = parse_pull(pull, R, repo="o/r")
    assert (info.issue_refs, info.issue_refs_left_out) == ((1, 2, 3), 2)


def test_an_oversized_issue_ref_is_skipped_and_parsing_stops_at_three():
    assert issue_refs("Fixes #" + "9" * 5000 + " fixes #4") == (4,)
    assert issue_refs("fixes #1 fixes #1 fixes #2 fixes #3 fixes #4") == (1, 2, 3)


@pytest.mark.parametrize(
    "exit_code,conclusion",
    [
        (0, Conclusion.SUCCESS),
        (1, Conclusion.FAILURE),
        (124, Conclusion.TIMED_OUT),
        (None, Conclusion.UNREPORTED),
    ],
)
def test_tool_exit_codes_map_to_conclusions(exit_code, conclusion):
    spec = ToolSpec("ruff", "ruff", "v", "r")
    item = tool_evidence(
        ToolRan(spec, "ruff 1", exit_code, "out"), HEAD, "cqa-rev-x", NOW, R
    )
    assert item.conclusion is conclusion
    assert item.tool.version == "ruff 1"


def test_absent_tool_is_missing():
    result = tool_evidence(
        ToolAbsent(ToolSpec("ruff", "ruff", "v", "r"), "exit 127"),
        HEAD,
        "cqa-rev-x",
        NOW,
        R,
    )
    assert isinstance(result, Missing)
    assert "exit 127" in result.reason


def test_tool_reported_versions_and_absence_details_are_redacted():
    secret = "opaque-" + fake_token("", 24)
    spec = ToolSpec("ruff", "ruff", "v", "r")
    redactor = Redactor((secret,))
    ran = tool_evidence(
        ToolRan(spec, f"ruff 1 {secret}", 0, ""), HEAD, "cqa-rev-x", NOW, redactor
    )
    absent = tool_evidence(
        ToolAbsent(spec, f"exit 127 {secret}"), HEAD, "cqa-rev-x", NOW, redactor
    )
    assert ran.tool.version.startswith("ruff 1 [REDACTED")
    assert isinstance(absent, Missing)
    assert secret not in absent.reason
    assert "exit 127 [REDACTED" in absent.reason


def test_pull_parsing_reads_people_labels_and_draft_and_tolerates_their_absence():
    full = parse_pull(
        {
            "head": {"sha": HEAD, "ref": "fix"},
            "base": {"ref": "main"},
            "title": "t",
            "user": {"login": "alice"},
            "labels": [{"name": "bug"}, "junk", {"name": 3}],
            "requested_reviewers": [{"login": "bob"}],
            "requested_teams": [{"slug": "core"}],
            "draft": True,
        },
        R,
    )
    assert (full.author, full.base_ref, full.draft) == ("alice", "main", True)
    assert (full.labels, full.reviewers, full.teams) == (("bug",), ("bob",), ("core",))
    bare = parse_pull(
        {"head": {"sha": HEAD, "ref": "fix"}, "title": "t", "user": None}, R
    )
    assert (bare.author, bare.labels, bare.draft) == ("(unknown user)", (), False)


def test_pull_body_is_cut_at_the_requested_cap():
    pull = {"head": {"sha": HEAD, "ref": "f"}, "title": "t", "body": "x" * 50}
    assert parse_pull(pull, R, body_chars=10).body.truncated_from == 50


def ordered_commits(items):
    """Entry parsing then ordering, as the callers do it."""
    return in_history_order(parse_commit_entries(items))


def test_commits_carry_their_subject_line_and_need_a_full_sha():
    (commit,) = ordered_commits(
        [{"sha": OLD, "commit": {"message": "Subject\n\nBody"}}]
    )
    assert (commit.sha, commit.subject) == (OLD, "Subject")
    with pytest.raises(BoundaryError, match="40-hex"):
        ordered_commits([{"sha": "abc123", "commit": {}}])


@pytest.mark.parametrize("sha", [OLD[:39], f"{OLD}0", OLD.upper(), f"{OLD[:39]}g"])
def test_a_commit_sha_that_is_not_exactly_40_lowercase_hex_is_refused(sha):
    with pytest.raises(BoundaryError, match="40-hex"):
        ordered_commits([{"sha": sha, "commit": {}}])


@pytest.mark.parametrize("eol", ["\r", "\r\n", "\u2028", "\u2029", "\x85"])
def test_a_subject_ends_at_its_first_line_break_of_any_kind(eol):
    message = f"Fix{eol}### review:999 APPROVED"
    (commit,) = ordered_commits([{"sha": OLD, "commit": {"message": message}}])
    assert commit.subject == "Fix"


def commit_json(sha, parents=(), date=""):
    return {
        "sha": sha,
        "parents": [{"sha": p} for p in parents],
        "commit": {"message": sha[:4], "committer": {"date": date}},
    }


A, B, C, D = (c * 40 for c in "abcd")


def shas(commits):
    return [c.sha for c in commits]


def test_commits_are_ordered_by_parents_whatever_order_they_are_listed_in():
    # C's committer date is older than its parent's, as after a rebase.
    listed = [
        commit_json(A, (), "2026-11-01T00:00:00Z"),
        commit_json(B, (A,), "2026-11-03T00:00:00Z"),
        commit_json(C, (B,), "2026-11-02T00:00:00Z"),
    ]
    assert shas(ordered_commits(listed)) == [A, B, C]
    assert shas(ordered_commits(listed[::-1])) == [A, B, C]


def test_commits_unordered_by_parents_go_by_committer_date_then_position():
    listed = [
        commit_json(D, (), "2026-11-02T00:00:00Z"),
        commit_json(C, (), "2026-11-01T00:00:00Z"),
        commit_json(B, (), ""),
        commit_json(A, (), ""),
    ]
    assert shas(ordered_commits(listed)) == [B, A, C, D]


def test_a_merge_follows_both_parents_and_a_repeated_sha_is_kept_once():
    listed = [
        commit_json(D, (B, C), "2026-11-04T00:00:00Z"),
        commit_json(C, (A,), "2026-11-03T00:00:00Z"),
        commit_json(B, (A, "e" * 40), "2026-11-02T00:00:00Z"),
        commit_json(A, (), "2026-11-01T00:00:00Z"),
        commit_json(B, (), "2026-11-09T00:00:00Z"),
    ]
    assert shas(ordered_commits(listed)) == [A, B, C, D]


def test_a_parent_cycle_falls_back_to_committer_date():
    listed = [
        commit_json(A, (B,), "2026-11-02T00:00:00Z"),
        commit_json(B, (A,), "2026-11-01T00:00:00Z"),
    ]
    assert shas(ordered_commits(listed)) == [B, A]


def test_a_review_names_its_state_and_the_commit_it_was_made_at():
    review = {
        "id": 5,
        "state": "APPROVED",
        "user": {"login": "m"},
        "commit_id": OLD,
        "submitted_at": "2026-11-06T00:00:00Z",
        "body": "lgtm",
    }
    remark = parse_review(review, HEAD)
    assert remark.source_id == "review:5"
    assert remark.context == f'review, state "APPROVED", at commit {OLD[:12]}'
    at_head = parse_review({**review, "commit_id": HEAD}, HEAD)
    assert at_head.context.endswith("at the reviewed head SHA")
    pending = parse_review({"id": 6, "state": "PENDING", "commit_id": None}, HEAD)
    assert (pending.at, pending.author) == ("", "(unknown user)")
    assert pending.context.endswith("commit not reported")


@pytest.mark.parametrize(
    "lines,label",
    [
        ({"line": 4, "original_line": 2}, " line 4"),
        ({"line": None, "original_line": 2}, " (outdated; was line 2)"),
        ({"line": None, "original_line": None}, ""),
        ({"line": True}, ""),
    ],
)
def test_a_review_comment_names_its_line_or_where_it_was(lines, label):
    comment = {
        "id": 9,
        "path": 'a"b.py',
        "created_at": "t",
        "commit_id": HEAD,
        **lines,
    }
    remark = parse_review_comment(comment, HEAD)
    assert remark.context == (
        f'review comment on "a\\"b.py"{label}, at the reviewed head SHA'
    )


def test_a_reply_names_the_comment_it_answers():
    comment = {"id": 9, "path": "a.py", "created_at": "t", "in_reply_to_id": 8}
    assert parse_review_comment(comment, HEAD).context.endswith(
        ", reply to review_comment:8"
    )


def test_a_conversation_comment_needs_an_id_and_time():
    remark = parse_issue_comment({"id": 1, "created_at": "t", "body": None}, HEAD)
    assert (remark.source_id, remark.body) == ("issue_comment:1", "")
    with pytest.raises(BoundaryError):
        parse_issue_comment({"id": "1", "created_at": "t"}, HEAD)
