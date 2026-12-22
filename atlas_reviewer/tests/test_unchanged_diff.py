# SPDX-License-Identifier: MIT
"""D1327: a head whose pull request diff equals the last reviewed head's
runs as an empty delta; any doubt is a full review."""

from __future__ import annotations

from atlas_reviewer.delta import prior_reviewed_head, unchanged_diff_scope
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.rounds import RoundRecord

REPO = "example-org/example-app"
OLD = "a" * 40
NEW = "b" * 40
MB1 = "1" * 40
MB2 = "2" * 40
EVENT = PrEvent(REPO, 7, NEW)


def _file(name="calc.py", patch="@@ -1,2 +1,2 @@\n ctx\n-old\n+new", **extra):
    return {
        "filename": name,
        "status": "modified",
        "patch": patch,
        "changes": 2,
        **extra,
    }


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


def _scope(old, new, moved=None):
    compares = {("main", OLD): old, ("main", NEW): new}
    if moved is not None:
        compares[(MB1, MB2)] = moved
    return unchanged_diff_scope(_GitHub(compares), EVENT, "main", OLD)


def test_a_pure_rebase_is_an_empty_delta():
    shifted = _file(patch="@@ -40,2 +44,2 @@ def other():\n ctx\n-old\n+new")
    scope = _scope(
        _cmp([_file()]), _cmp([shifted], MB2), _cmp([_file("unrelated.py")], MB1)
    )
    assert scope is not None
    assert scope.delta_from == OLD
    assert scope.range_diff == "" and scope.note == ""
    assert scope.resolution_paths == frozenset()
    assert "identical" in scope.identical_note


def test_same_merge_base_needs_no_base_comparison():
    assert _scope(_cmp([_file()]), _cmp([_file()])) is not None


def test_a_changed_added_line_is_a_full_review():
    assert (
        _scope(
            _cmp([_file()]), _cmp([_file(patch="@@ -1,2 +1,2 @@\n ctx\n-old\n+newer")])
        )
        is None
    )


def test_changed_context_is_a_full_review():
    assert (
        _scope(
            _cmp([_file()]), _cmp([_file(patch="@@ -1,2 +1,2 @@\n ctx2\n-old\n+new")])
        )
        is None
    )


def test_a_base_change_to_a_touched_file_is_a_full_review():
    assert (
        _scope(_cmp([_file()]), _cmp([_file()], MB2), _cmp([_file("calc.py")], MB1))
        is None
    )


def test_a_rename_of_a_touched_file_on_the_base_is_a_full_review():
    moved = _cmp([_file("renamed.py", previous_filename="calc.py")], MB1)
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), moved) is None


def test_a_cut_or_missing_patch_is_not_proof():
    bare = {"filename": "img.png", "status": "added", "changes": 0 + 5}
    assert _scope(_cmp([bare]), _cmp([bare])) is None
    assert _scope(_cmp([_file()] * 300), _cmp([_file()] * 300)) is None
    assert _scope({"merge_base_commit": {"sha": MB1}}, _cmp([_file()])) is None


def test_a_missing_merge_base_is_not_proof():
    assert _scope({"files": [_file()]}, {"files": [_file()]}) is None


def test_a_diverged_or_cut_base_comparison_is_a_full_review():
    diverged = {"merge_base_commit": {"sha": "9" * 40}, "files": []}
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), diverged) is None
    cut = _cmp([_file(f"f{i}.py") for i in range(300)], MB1)
    assert _scope(_cmp([_file()]), _cmp([_file()], MB2), cut) is None


def test_a_fetch_failure_is_a_full_review():
    assert _scope(BoundaryError("404"), _cmp([_file()])) is None


def test_the_same_or_no_prior_head_is_a_full_review():
    github = _GitHub({})
    assert unchanged_diff_scope(github, EVENT, "main", "") is None
    assert unchanged_diff_scope(github, EVENT, "main", NEW) is None
    assert github.calls == []


def _record(head, **extra):
    return RoundRecord(REPO, 7, head, "owners", "COMMENT", (), False, **extra)


def test_the_prior_head_is_the_latest_complete_review_of_another_head():
    assert prior_reviewed_head([_record(OLD)], EVENT) == OLD
    assert prior_reviewed_head([], EVENT) == ""
    assert prior_reviewed_head([_record(NEW)], EVENT) == ""
    assert prior_reviewed_head([_record(OLD), _record(NEW)], EVENT) == ""
    other = RoundRecord(REPO, 8, OLD, "owners", "COMMENT", (), False)
    assert prior_reviewed_head([other], EVENT) == ""


def test_an_incomplete_prior_review_is_never_stood_in_for():
    assert prior_reviewed_head([_record(OLD, limit_stop="budget")], EVENT) == ""
    assert prior_reviewed_head([_record(OLD, findings_omitted=2)], EVENT) == ""
    partial = RoundRecord(REPO, 7, OLD, "owners", "COMMENT", (), True)
    assert prior_reviewed_head([partial], EVENT) == ""
