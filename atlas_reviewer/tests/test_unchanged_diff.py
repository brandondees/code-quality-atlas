# SPDX-License-Identifier: MIT
"""D1327: a head whose pull request diff equals the last reviewed head's
runs as an empty delta; any doubt is a full review."""

from __future__ import annotations

from types import SimpleNamespace

from atlas_reviewer import cli
from atlas_reviewer.delta import prior_reviewed_head, unchanged_diff_scope
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.rounds import RoundLog, RoundRecord
from atlas_reviewer.service_post import _delta_head

REPO = "example-org/example-app"
OLD = "a" * 40
NEW = "b" * 40
MB1 = "1" * 40
MB2 = "2" * 40
EVENT = PrEvent(REPO, 7, NEW)
PATCH = "@@ -1,2 +1,2 @@\n ctx\n-old\n+new"


def _file(name="calc.py", patch=PATCH, sha="c" * 40, **extra):
    entry = {"filename": name, "status": "modified", "changes": 2, "sha": sha}
    if patch is not None:
        entry["patch"] = patch
    return {**entry, **extra}


class _GitHub:
    def __init__(self, compares):
        self.compares = compares
        self.calls = []

    def get_compare(self, repo, base, head):
        self.calls.append((base, head))
        result = self.compares[(base, head)]
        if isinstance(result, Exception):
            raise result
        return result


def _cmp(files, base=MB1):
    return {"merge_base_commit": {"sha": base}, "files": files}


def _scope(old, new, moved=None, recorded=MB1):
    compares = {("main", OLD): old, ("main", NEW): new}
    if moved is not None:
        compares[(MB1, MB2)] = moved
    return unchanged_diff_scope(_GitHub(compares), EVENT, "main", OLD, recorded)


def test_a_pure_rebase_is_an_empty_delta():
    moved = _cmp([_file("unrelated.py")], MB1)
    scope = _scope(_cmp([_file()]), _cmp([_file()], MB2), moved)
    assert scope is not None
    assert scope.delta_from == OLD
    assert scope.range_diff == "" and scope.note == ""
    assert scope.resolution_paths == frozenset()
    assert "identical" in scope.identical_note


def test_same_merge_base_needs_no_base_comparison():
    assert _scope(_cmp([_file()]), _cmp([_file()])) is not None


def test_a_changed_added_line_is_a_full_review():
    changed = _file(patch=PATCH.replace("+new", "+newer"))
    assert _scope(_cmp([_file()]), _cmp([changed])) is None


def test_changed_context_is_a_full_review():
    changed = _file(patch=PATCH.replace(" ctx", " ctx2"))
    assert _scope(_cmp([_file()]), _cmp([changed])) is None


def test_a_moved_line_between_identical_sites_is_a_full_review():
    # Same lines, different hunk header: the added line moved.
    moved_line = _file(patch=PATCH.replace("@@ -1,2", "@@ -9,2"))
    assert _scope(_cmp([_file()]), _cmp([moved_line])) is None


def test_a_base_change_to_a_touched_file_is_a_full_review():
    base_change = _cmp([_file("calc.py")], MB1)
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), base_change) is None


def test_a_rename_of_a_touched_file_on_the_base_is_a_full_review():
    moved = _cmp([_file("renamed.py", previous_filename="calc.py")], MB1)
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), moved) is None


def test_a_patchless_entry_is_proved_only_by_its_blob_sha():
    binary = _file("a.whl", patch=None, changes=0)
    same = _file("a.whl", patch=None, changes=0)
    assert _scope(_cmp([binary]), _cmp([same])) is not None
    amended = _file("a.whl", patch=None, changes=0, sha="d" * 40)
    assert _scope(_cmp([binary]), _cmp([amended])) is None
    unpinned = {"filename": "a.whl", "status": "added", "changes": 0}
    assert _scope(_cmp([unpinned]), _cmp([unpinned])) is None


def test_a_cut_or_malformed_list_is_not_proof():
    many = [_file(f"f{i}.py") for i in range(300)]
    assert _scope(_cmp(many), _cmp(many)) is None
    assert _scope({"merge_base_commit": {"sha": MB1}}, _cmp([_file()])) is None


def test_a_missing_merge_base_is_not_proof():
    assert _scope({"files": [_file()]}, {"files": [_file()]}) is None


def test_a_retarget_or_an_unrecorded_base_is_a_full_review():
    # The earlier review was measured from another base than the one the
    # earlier head has against the current base ref now.
    assert _scope(_cmp([_file()]), _cmp([_file()]), recorded=MB2) is None
    assert _scope(_cmp([_file()]), _cmp([_file()]), recorded="") is None


def test_a_diverged_or_cut_base_comparison_is_a_full_review():
    diverged = {"merge_base_commit": {"sha": "9" * 40}, "files": []}
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), diverged) is None
    cut = _cmp([_file(f"f{i}.py") for i in range(300)], MB1)
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), cut) is None


def test_a_fetch_failure_is_a_full_review():
    assert _scope(BoundaryError("404"), _cmp([_file()])) is None


def test_the_same_or_no_prior_head_is_a_full_review():
    github = _GitHub({})
    assert unchanged_diff_scope(github, EVENT, "main", "", MB1) is None
    assert unchanged_diff_scope(github, EVENT, "main", NEW, MB1) is None
    assert github.calls == []


def _record(head, pr=7, partial=False, **extra):
    extra.setdefault("base_sha", MB1)
    return RoundRecord(REPO, pr, head, "owners", "COMMENT", (), partial, **extra)


def test_the_prior_head_is_the_latest_complete_review_of_another_head():
    assert prior_reviewed_head([_record(OLD)], EVENT) == (OLD, MB1)
    assert prior_reviewed_head([], EVENT) == ("", "")
    assert prior_reviewed_head([_record(NEW)], EVENT) == ("", "")
    assert prior_reviewed_head([_record(OLD), _record(NEW)], EVENT) == ("", "")
    assert prior_reviewed_head([_record(OLD, pr=8)], EVENT) == ("", "")


def test_a_named_head_must_have_a_record_of_its_own():
    records = [_record(OLD), _record("c" * 40)]
    assert prior_reviewed_head(records, EVENT, OLD) == (OLD, MB1)
    assert prior_reviewed_head(records, EVENT, "d" * 40) == ("", "")


def test_an_incomplete_or_baseless_prior_review_is_never_stood_in_for():
    none = ("", "")
    assert prior_reviewed_head([_record(OLD, limit_stop="budget")], EVENT) == none
    assert prior_reviewed_head([_record(OLD, findings_omitted=2)], EVENT) == none
    assert prior_reviewed_head([_record(OLD, partial=True)], EVENT) == none
    assert prior_reviewed_head([_record(OLD, base_sha="")], EVENT) == none


def test_the_base_survives_the_round_log(tmp_path):
    log = RoundLog(tmp_path / "rounds.jsonl")
    log.append(_record(OLD))
    assert log.read().records[0].base_sha == MB1


# --- the wiring: `_delta_input` and the posted comment


def _wired(tmp_path, compares=None, records=None):
    records = (_record(OLD),) if records is None else records
    log = RoundLog(tmp_path / "rounds.jsonl")
    for record in records:
        log.append(record)
    github = _GitHub(
        compares or {("main", OLD): _cmp([_file()]), ("main", NEW): _cmp([_file()])}
    )
    return github, log


def test_delta_input_runs_the_skip_check_on_a_full_review(tmp_path):
    github, log = _wired(tmp_path)
    diff, scope = cli._delta_input(EVENT, github, "the diff", log, "main")
    assert diff == "the diff"
    assert scope is not None and scope.identical_note and scope.delta_from == OLD


def test_delta_input_without_proof_is_the_ordinary_full_review(tmp_path):
    github, log = _wired(tmp_path, records=())
    assert cli._delta_input(EVENT, github, "d", log, "main") == ("d", None)
    github, log = _wired(tmp_path)
    assert cli._delta_input(EVENT, github, "d", None, "main") == ("d", None)
    assert cli._delta_input(EVENT, github, "d", log, "") == ("d", None)


def test_delta_input_leaves_an_unreadable_log_for_the_review_to_report(tmp_path):
    path = tmp_path / "rounds.jsonl"
    path.write_bytes(b"\xff\xfe not utf-8")
    github = _GitHub({})
    result = cli._delta_input(EVENT, github, "d", RoundLog(path), "main")
    assert result == ("d", None)
    assert path.exists(), "the skip check must not quarantine the log"
    assert github.calls == []


def test_delta_input_tries_the_check_on_a_diverged_follow_up(tmp_path):
    github, log = _wired(tmp_path)
    follow_up = PrEvent(REPO, 7, NEW, delta_from=OLD)
    github.compares[(OLD, NEW)] = {"merge_base_commit": {"sha": MB2}, "files": []}
    _diff, scope = cli._delta_input(follow_up, github, "d", log, "main")
    assert scope is not None and scope.identical_note


def test_delta_input_keeps_an_established_delta(tmp_path):
    github, log = _wired(tmp_path)
    follow_up = PrEvent(REPO, 7, NEW, delta_from=OLD)
    github.compares[(OLD, NEW)] = _cmp([_file("x.py")], OLD)
    _diff, scope = cli._delta_input(follow_up, github, "d", log, "main")
    assert scope is not None and scope.note == "" and not scope.identical_note
    assert scope.resolution_paths == frozenset({"x.py"})


def test_the_comment_names_the_unchanged_diff_without_a_delta_from():
    report = SimpleNamespace(delta_note="the diff is identical to abc")
    assert _delta_head(report, "", str) == ("the diff is identical to abc",)
    assert _delta_head(SimpleNamespace(delta_note=""), "", str) == ()
    follows = _delta_head(report, OLD, str)
    assert follows[0].startswith(f"Follows the review of `{OLD[:12]}`")
