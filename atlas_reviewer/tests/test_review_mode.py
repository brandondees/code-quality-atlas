# SPDX-License-Identifier: MIT
"""Review modes (D1303): the ladder, the repo's lines, the caps, the
risk escalation, and the note the posted review carries."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from atlas_reviewer.model_tier import FAST, STANDARD, STRONG, choose_tier
from atlas_reviewer.repo_config import read_repo_config
from atlas_reviewer.review_mode import (
    DEEP,
    ENV_MODE_MAX,
    QUICK,
    choose_mode,
    operator_mode_cap,
)

from .helpers import source_tarball

PATHS = ("src/app.py", "auth/login.py")


@dataclass(frozen=True)
class Risk:
    level: str


def test_the_operator_cap_defaults_to_quick_and_rejects_garbage():
    assert operator_mode_cap({}) == QUICK
    assert operator_mode_cap({ENV_MODE_MAX: " "}) == QUICK
    assert operator_mode_cap({ENV_MODE_MAX: "DEEP"}) == DEEP
    with pytest.raises(ValueError, match=ENV_MODE_MAX):
        operator_mode_cap({ENV_MODE_MAX: "turbo"})


def test_a_review_that_asked_for_nothing_is_quick_and_silent():
    choice = choose_mode(None, (), PATHS, operator_cap=DEEP)
    assert (choice.mode, choice.note, choice.tier_floor) == (QUICK, "", None)


def test_the_repos_mode_line_and_deep_paths_ask_for_deep():
    by_line = choose_mode(DEEP, (), PATHS, operator_cap=DEEP)
    assert by_line.mode == DEEP and by_line.tier_floor == STRONG
    assert "review_mode:" in by_line.note
    by_path = choose_mode(None, ("auth/*",), PATHS, operator_cap=DEEP)
    assert by_path.mode == DEEP
    assert "1 changed file(s)" in by_path.note and "auth/" not in by_path.note
    assert choose_mode(None, ("db/*",), PATHS, operator_cap=DEEP).mode == QUICK


def test_the_operator_cap_holds_the_mode_back_and_the_note_says_so():
    choice = choose_mode(DEEP, (), PATHS)
    assert choice.mode == QUICK and choice.requested == DEEP
    assert choice.tier_floor is None
    assert "deep review mode was asked for" in choice.note
    assert f"{ENV_MODE_MAX} caps reviews at quick" in choice.note


def test_the_installation_cap_beats_a_higher_operator_cap():
    choice = choose_mode(DEEP, (), PATHS, operator_cap=DEEP, org_cap=QUICK)
    assert choice.mode == QUICK
    assert "installation's review-mode cap" in choice.note
    assert choose_mode(DEEP, (), PATHS, operator_cap=QUICK, org_cap=DEEP).mode == QUICK


@pytest.mark.parametrize(
    ("level", "mode"),
    [("trivial", QUICK), ("normal", QUICK), ("elevated", DEEP), ("critical", DEEP)],
)
def test_risk_escalates_but_never_lowers(level, mode):
    assert (
        choose_mode(None, (), PATHS, operator_cap=DEEP, risk=Risk(level)).mode == mode
    )
    assert (
        choose_mode(DEEP, (), PATHS, operator_cap=DEEP, risk=Risk(level)).mode == DEEP
    )


def test_a_risk_signal_without_a_level_or_garbage_means_no_escalation():
    for risk in (None, object(), Risk("nonsense")):
        assert choose_mode(None, (), PATHS, operator_cap=DEEP, risk=risk).mode == QUICK


def test_the_risk_rating_is_named_in_the_note_when_it_deepened_the_review():
    choice = choose_mode(None, (), PATHS, operator_cap=DEEP, risk=Risk("critical"))
    assert "rated the change critical" in choice.note


def test_deep_mode_raises_the_tier_to_strong_and_never_lowers_it():
    deep = choose_tier(
        None,
        (),
        PATHS,
        {"ATLAS_MODEL_STRONG": "v/big"},
        mode_floor=STRONG,
        mode_why="the deep review mode",
    )
    assert (deep.tier, deep.model) == (STRONG, "v/big")
    assert "the deep review mode runs on the strong tier at least" in deep.note
    already = choose_tier(
        STRONG, (), PATHS, {"ATLAS_MODEL_STRONG": "v/big"}, mode_floor=FAST
    )
    assert already.tier == STRONG
    assert choose_tier(None, (), PATHS, {}, mode_floor=STANDARD).tier == STANDARD


def test_deep_mode_without_a_strong_model_runs_on_standard_and_says_so():
    choice = choose_tier(
        None, (), PATHS, {}, mode_floor=STRONG, mode_why="the deep review mode"
    )
    assert choice.model is None
    assert "operator has set no model" in choice.note


def _config(text: str):
    return read_repo_config(source_tarball({"REVIEW.md": text.encode()})).model_tier


def test_repo_config_reads_the_mode_lines():
    read = _config("review_mode: Deep\nreview_deep_paths: auth/*, billing/*\n")
    assert read.mode == DEEP and read.deep_paths == ("auth/*", "billing/*")
    assert read.note == ""


def test_repo_config_ignores_unusable_mode_lines_with_named_notes():
    read = _config(
        "review_mode: turbo\nreview_deep_paths: a/*\nreview_deep_paths: b/*\n"
    )
    assert read.mode is None and read.deep_paths == ()
    assert "review_mode:" in read.note and "review_deep_paths:" in read.note
    twice = _config("review_mode: deep\nreview_mode: quick\n")
    assert twice.mode is None and "review_mode:" in twice.note


def test_repo_config_reads_the_sibling_search_line():
    assert _config("review_sibling_search: On\n").sibling_search is True
    assert _config("review_sibling_search: off # no\n").sibling_search is False
    assert _config("# nothing\n").sibling_search is None
    bad = _config("review_sibling_search: maybe\n")
    assert bad.sibling_search is None and "review_sibling_search:" in bad.note
    twice = _config("review_sibling_search: on\nreview_sibling_search: off\n")
    assert twice.sibling_search is None and "review_sibling_search:" in twice.note


def test_repo_config_reads_the_dependency_advisories_line():
    """D1321: a repo can keep its pinned package names from the OSV
    lookup. Unset is None (the lookup stays on)."""
    assert _config("review_dependency_advisories: off\n").dependency_advisories is False
    assert _config("review_dependency_advisories: ON\n").dependency_advisories is True
    assert _config("# nothing\n").dependency_advisories is None
    bad = _config("review_dependency_advisories: never\n")
    assert bad.dependency_advisories is None
    assert "review_dependency_advisories:" in bad.note
    twice = _config(
        "review_dependency_advisories: off\nreview_dependency_advisories: off\n"
    )
    assert twice.dependency_advisories is None


def test_repo_config_reads_the_suggestions_line():
    """D1331: one-click fixes are off unless the repo asks."""
    assert _config("review_suggestions: on\n").suggestions is True
    assert _config("review_suggestions: OFF\n").suggestions is False
    assert _config("# nothing\n").suggestions is None
    bad = _config("review_suggestions: sometimes\n")
    assert bad.suggestions is None and "review_suggestions:" in bad.note
    twice = _config("review_suggestions: on\nreview_suggestions: on\n")
    assert twice.suggestions is None and "review_suggestions:" in twice.note
