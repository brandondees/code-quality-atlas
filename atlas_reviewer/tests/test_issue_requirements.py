# SPDX-License-Identifier: MIT
"""The linked-issue requirements check (category #50): the picker adds
its lens when the pull request body closes an issue, the repo's
`review_issue_requirements:` line says whether its findings count, and
an optional lens's findings are reported without setting the verdict."""

from __future__ import annotations

from dataclasses import replace

import pytest

from atlas_reviewer import cli
from atlas_reviewer.coordinator import (
    OPTIONAL_TAG,
    AgenticReview,
    Verdict,
    _finding_line,
    with_advisory,
)
from atlas_reviewer.dedupe import dedupe
from atlas_reviewer.findings import MintedFinding
from atlas_reviewer.lens_contract import (
    Attribution,
    Finding,
    LineRange,
    Route,
    Severity,
    Valence,
)
from atlas_reviewer.lens_loop import AgenticLimits
from atlas_reviewer.picker import (
    GENERALIST_LENS,
    ISSUE_LENS,
    LensPreferences,
    guideline_shapes,
    shape_auto_includes,
    shape_facts,
)
from atlas_reviewer.repo_config import (
    CeilingRead,
    LensPreferencesRead,
    ModelTierRead,
    RepoConfig,
    read_repo_config,
)
from atlas_reviewer.service_run import finding_class

from .helpers import source_tarball

OTHER = "tracing-correctness-and-invariants"


def _finding(severity: Severity = Severity.MAJOR) -> Finding:
    return Finding(
        LineRange("calc.py", 2, 2),
        severity,
        Valence.DEFECT,
        Route.ENG,
        Attribution.INTRODUCED,
        "the export ignores the date-range filter the issue asks for",
        "accept a start and end date and filter the rows",
    )


def _minted(lens: str, n: int = 1, **kw) -> MintedFinding:
    return MintedFinding(
        f"L{n}-F1", lens, kw.pop("finding", _finding()), True, "head", **kw
    )


# ------------------------------------------------------------------ picker


def test_the_lens_rides_along_only_when_the_body_closes_an_issue():
    assert shape_auto_includes(("calc.py",), closes_issues=True) == (
        GENERALIST_LENS,
        ISSUE_LENS,
    )
    assert ISSUE_LENS not in shape_auto_includes(("calc.py",))
    # A docs-only change that closes an issue still gets the check.
    assert ISSUE_LENS in shape_auto_includes(("README.md",), closes_issues=True)


def test_the_shape_fact_names_the_lens_for_the_picker():
    facts = guideline_shapes(("calc.py",), scrub=str, closes_issues=True)
    assert any(ISSUE_LENS in fact for fact in facts)
    assert not any(
        ISSUE_LENS in fact for fact in guideline_shapes(("calc.py",), scrub=str)
    )
    shapes, names = shape_facts(("calc.py",), scrub=str, closes_issues=True)
    assert ISSUE_LENS in names and any(ISSUE_LENS in s for s in shapes)


# ------------------------------------------------------------- repo config


def _read(text: str) -> ModelTierRead:
    return read_repo_config(source_tarball({"REVIEW.md": text.encode()})).model_tier


@pytest.mark.parametrize(
    ("line", "value"),
    [
        ("review_issue_requirements: optional\n", "optional"),
        ("review_issue_requirements: Required # count them\n", "required"),
        ("review_issue_requirements: off\n", "off"),
        ("# nothing set\n", None),
    ],
)
def test_repo_config_reads_the_issue_requirements_line(line, value):
    read = _read(line)
    assert read.issue_requirements == value
    assert "review_issue_requirements:" not in read.note


@pytest.mark.parametrize(
    "text",
    [
        "review_issue_requirements: sometimes\n",
        "review_issue_requirements: required\nreview_issue_requirements: off\n",
    ],
)
def test_an_unusable_issue_requirements_line_is_named_and_ignored(text):
    read = _read(text)
    assert read.issue_requirements is None
    assert "review_issue_requirements:" in read.note
    assert "stay optional" in read.note


def test_the_issue_requirements_key_draws_no_unsupported_key_note():
    config = read_repo_config(
        source_tarball({"REVIEW.md": b"review_issue_requirements: required\n"})
    )
    assert not any(
        "review_issue_requirements" in note for note in config.unsupported_notes
    )


# --------------------------------------------------------------- the limits


def _config(value: str | None) -> RepoConfig:
    return RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(issue_requirements=value),
    )


@pytest.mark.parametrize("value", [None, "optional", "off"])
def test_the_lens_is_optional_unless_the_repo_requires_it(value):
    limits = cli._issue_requirements(AgenticLimits(), _config(value))
    assert limits.advisory_lenses == frozenset({ISSUE_LENS})


def test_required_leaves_the_lens_counting():
    limits = cli._issue_requirements(AgenticLimits(), _config("required"))
    assert limits.advisory_lenses == frozenset()


# ------------------------------------------------------------- the verdict


def test_an_optional_lens_finding_is_reported_but_does_not_set_the_verdict():
    review = AgenticReview((), (_minted(ISSUE_LENS),), Verdict.APPROVE_WITH_CHANGES)
    marked = with_advisory(review, frozenset({ISSUE_LENS}))
    assert marked.verdict is Verdict.APPROVE
    (finding,) = marked.findings
    assert finding.advisory and not finding.sets_verdict
    assert finding.finding.severity is Severity.MAJOR


def test_a_finding_another_lens_also_reported_still_counts():
    shared = replace(_minted(ISSUE_LENS), lenses=(ISSUE_LENS, OTHER))
    review = AgenticReview((), (shared,), Verdict.APPROVE_WITH_CHANGES)
    marked = with_advisory(review, frozenset({ISSUE_LENS}))
    assert marked.verdict is Verdict.APPROVE_WITH_CHANGES
    assert not marked.findings[0].advisory


def test_other_lenses_findings_keep_the_verdict():
    review = AgenticReview(
        (),
        (_minted(ISSUE_LENS), _minted(OTHER, 2, finding=_finding(Severity.BLOCKER))),
        Verdict.BLOCK,
    )
    marked = with_advisory(review, frozenset({ISSUE_LENS}))
    assert marked.verdict is Verdict.BLOCK
    assert {f.lens: f.advisory for f in marked.findings} == {
        ISSUE_LENS: True,
        OTHER: False,
    }


def test_no_optional_lens_leaves_the_review_alone():
    review = AgenticReview((), (_minted(ISSUE_LENS),), Verdict.APPROVE_WITH_CHANGES)
    assert with_advisory(review, frozenset()) is review


def test_a_carried_unanchored_optional_finding_does_not_set_the_verdict():
    review = AgenticReview(
        (),
        (),
        Verdict.BLOCK,
        carried_unverified=(("P1", _finding(Severity.BLOCKER), ISSUE_LENS),),
    )
    assert with_advisory(review, frozenset({ISSUE_LENS})).verdict is Verdict.APPROVE
    other = replace(
        review, carried_unverified=(("P1", _finding(Severity.BLOCKER), OTHER),)
    )
    assert with_advisory(other, frozenset({ISSUE_LENS})).verdict is Verdict.BLOCK


def test_the_draft_line_says_the_finding_is_optional_and_still_parses():
    line = _finding_line(replace(_minted(ISSUE_LENS), advisory=True), str)
    assert OPTIONAL_TAG in line
    assert finding_class(line) == (Severity.MAJOR, ISSUE_LENS)
    carried = replace(_minted(ISSUE_LENS), advisory=True, carried=True)
    # The carried form keeps its severity second, after the carried tag.
    assert f"[carried, major, {OPTIONAL_TAG}]" in _finding_line(carried, str)
    assert OPTIONAL_TAG not in _finding_line(_minted(ISSUE_LENS), str)


# ------------------------------------------------- off, and co-reported findings


def test_off_excludes_the_lens_from_the_picks_too():
    """`off` must also keep a picker pick from running the lens, so it is
    added to the repo's excludes, beside any it already has."""
    held = replace(
        _config("off"),
        lenses=LensPreferencesRead(
            LensPreferences(exclude=("checking-restraint",)), ""
        ),
    )
    read = cli._issue_check_off(held)
    assert read.preferences is not None
    assert read.preferences.exclude == ("checking-restraint", ISSUE_LENS)
    bare = cli._issue_check_off(_config("off"))
    assert bare.preferences is not None and bare.preferences.exclude == (ISSUE_LENS,)
    assert cli._issue_check_off(_config(None)).preferences is None


def test_a_cluster_with_a_required_lens_keeps_counting_on_the_next_round():
    """An optional Blocker and a required Major on one defect: the dedupe
    keeps the required lens's finding as the representative, the review
    counts it, and the round record's single lens (the representative's)
    is the required one, so the carried copy still counts next round."""
    optional = _minted(ISSUE_LENS, 1, finding=_finding(Severity.BLOCKER), advisory=True)
    required = _minted(OTHER, 2, finding=_finding(Severity.MAJOR))
    (merged,) = dedupe([optional, required])
    assert merged.lens == OTHER and not merged.advisory
    review = AgenticReview((), (merged,), Verdict.APPROVE_WITH_CHANGES)
    round_one = with_advisory(review, frozenset({ISSUE_LENS}))
    assert round_one.verdict is Verdict.APPROVE_WITH_CHANGES
    (kept,) = round_one.findings
    # The carry-forward rebuilds the finding from the record: one lens, no
    # attribution list.
    carried = MintedFinding("P1", kept.lens, kept.finding, True, "head", carried=True)
    round_two = with_advisory(
        AgenticReview((), (carried,), Verdict.APPROVE), frozenset({ISSUE_LENS})
    )
    assert round_two.verdict is Verdict.APPROVE_WITH_CHANGES


def test_an_optional_representative_of_a_mixed_cluster_hands_its_lens_over():
    """When a merge leaves the optional lens as the primary attribution of
    a finding a required lens also reported, the primary becomes the
    required lens, so the record cannot later read it as optional."""
    mixed = replace(_minted(ISSUE_LENS), lenses=(ISSUE_LENS, OTHER))
    (marked,) = with_advisory(
        AgenticReview((), (mixed,), Verdict.APPROVE), frozenset({ISSUE_LENS})
    ).findings
    assert marked.lens == OTHER and not marked.advisory
    assert marked.lenses == (ISSUE_LENS, OTHER)


def test_optional_findings_rank_after_counting_ones_of_the_same_severity():
    review = AgenticReview(
        (),
        (_minted(ISSUE_LENS, 1), _minted(OTHER, 2)),
        Verdict.APPROVE_WITH_CHANGES,
    )
    ranked = with_advisory(review, frozenset({ISSUE_LENS})).findings
    assert [f.lens for f in ranked] == [OTHER, ISSUE_LENS]
