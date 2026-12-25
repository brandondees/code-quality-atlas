# SPDX-License-Identifier: MIT
"""The controller-side dedupe (issue #822): findings from different
lenses that name the same defect collapse into one representative that
carries every lens attribution. Pure: no bridge, no model, no ledger."""

from dataclasses import replace

from atlas_reviewer.dedupe import (
    SPAN_PROXIMITY_LINES,
    claim_key,
    dedupe,
    dedupe_with_folds,
    same_target,
)
from atlas_reviewer.findings import CoCitation, MintedFinding
from atlas_reviewer.lens_contract import (
    Attribution,
    DesignRef,
    Finding,
    LineRange,
    PullBody,
    Route,
    Severity,
    Valence,
    WholeFile,
)


def a_finding(**kw) -> Finding:
    base = {
        "location": LineRange("calc.py", 2, 2),
        "severity": Severity.MINOR,
        "valence": Valence.DEFECT,
        "route": Route.ENG,
        "attribution": Attribution.INTRODUCED,
        "finding": "rounds each item before summing, so totals drift",
        "fix": "sum first, then round once",
    }
    return Finding(**{**base, **kw})


def minted(lens: str, index: int, n: int = 1, **kw) -> MintedFinding:
    finding = kw.pop("finding", None) or a_finding(**kw)
    return MintedFinding(f"L{index}-F{n}", lens, finding, True, "head")


def test_identical_restatements_from_two_lenses_are_one_finding():
    merged = dedupe([minted("tracing", 1), minted("naming", 2)])
    assert len(merged) == 1
    assert merged[0].lens == "tracing"
    assert merged[0].lenses == ("tracing", "naming")
    assert merged[0].id == "L1-F1"


def test_the_cluster_carries_every_distinct_lens_in_first_seen_order():
    merged = dedupe(
        [
            minted("tracing", 1),
            minted("naming", 2),
            minted("tracing", 1, n=2),
            minted("restraint", 3),
        ]
    )
    assert merged[0].lenses == ("tracing", "naming", "restraint")


def test_a_single_lens_finding_names_no_lens_list():
    (finding,) = dedupe([minted("tracing", 1)])
    assert finding.lenses == ()


def test_nearby_spans_merge_but_distant_ones_do_not():
    near = a_finding(location=LineRange("calc.py", 2, 2))
    beside = a_finding(location=LineRange("calc.py", 2 + SPAN_PROXIMITY_LINES, 2))
    far = a_finding(location=LineRange("calc.py", 500, 500))
    assert same_target(minted("a", 1, finding=near), minted("b", 2, finding=beside))
    assert not same_target(minted("a", 1, finding=near), minted("b", 2, finding=far))
    assert len(dedupe([minted("a", 1, finding=near), minted("b", 2, finding=far)])) == 2


def test_the_window_reaches_both_directions_from_either_span():
    low = a_finding(location=LineRange("calc.py", 2, 3))
    high = a_finding(location=LineRange("calc.py", 12, 12))
    assert SPAN_PROXIMITY_LINES == 10
    assert same_target(minted("a", 1, finding=low), minted("b", 2, finding=high))
    assert same_target(minted("a", 1, finding=high), minted("b", 2, finding=low))


def test_the_same_claim_at_different_paths_stays_separate():
    moved = a_finding(location=LineRange("config/keys.py", 2, 2))
    assert len(dedupe([minted("a", 1), minted("b", 2, finding=moved)])) == 2


def test_the_same_span_with_a_different_claim_stays_separate():
    other = a_finding(finding="swallows the OSError the write raises")
    assert len(dedupe([minted("a", 1), minted("b", 2, finding=other)])) == 2


def test_an_introduced_and_a_pre_existing_claim_never_merge():
    older = a_finding(attribution=Attribution.PRE_EXISTING)
    assert len(dedupe([minted("a", 1), minted("b", 2, finding=older)])) == 2


def test_a_defect_and_an_improvement_never_merge():
    wish = a_finding(valence=Valence.IMPROVEMENT)
    assert len(dedupe([minted("a", 1), minted("b", 2, finding=wish)])) == 2


def test_a_verified_and_an_unverified_copy_never_merge():
    unverified = minted("b", 2)
    unverified = MintedFinding(
        unverified.id, unverified.lens, unverified.finding, False, "the quote is not there"
    )  # fmt: skip
    assert len(dedupe([minted("a", 1), unverified])) == 2


def test_the_claim_key_folds_case_whitespace_and_trailing_punctuation():
    assert claim_key(
        "  Rounds each item   before summing, so totals drift. "
    ) == claim_key("rounds each item before summing, so totals drift")
    assert claim_key("") == ""


def test_an_empty_claim_never_merges():
    blank = a_finding(finding="")
    assert (
        len(dedupe([minted("a", 1, finding=blank), minted("b", 2, finding=blank)])) == 2
    )


def test_a_whole_file_location_overlaps_a_range_in_that_file():
    whole = a_finding(location=WholeFile("calc.py"))
    assert same_target(minted("a", 1, finding=whole), minted("b", 2))


def test_whole_file_locations_merge_only_within_one_path():
    whole = a_finding(location=WholeFile("config/keys.py"))
    assert not same_target(minted("a", 1, finding=whole), minted("b", 2))


def test_a_design_reference_merges_only_on_the_identical_string():
    ref = a_finding(location=DesignRef("boundary:runner→bridge"))
    other = a_finding(location=DesignRef("boundary:runner→bridge"))
    another = a_finding(location=DesignRef("boundary:bridge→runner"))
    assert same_target(minted("a", 1, finding=ref), minted("b", 2, finding=other))
    assert not same_target(minted("a", 1, finding=ref), minted("b", 2, finding=another))


def test_the_pull_request_body_merges_only_on_itself():
    body = a_finding(location=PullBody())
    assert same_target(minted("a", 1, finding=body), minted("b", 2, finding=body))
    assert not same_target(minted("a", 1, finding=body), minted("b", 2))


def test_the_representative_is_the_cluster_strongest_finding():
    minor = minted("a", 1, finding=a_finding(severity=Severity.MINOR))
    blocker = minted("b", 2, finding=a_finding(severity=Severity.BLOCKER))
    (merged,) = dedupe([minor, blocker])
    assert merged.finding.severity is Severity.BLOCKER
    assert merged.lens == "b"
    assert merged.lenses == ("a", "b")


def test_the_representative_order_keeps_the_first_on_a_tie():
    one = minted("a", 1, finding=a_finding(location=LineRange("calc.py", 2, 2)))
    two = minted("b", 2, finding=a_finding(location=LineRange("calc.py", 3, 3)))
    (merged,) = dedupe([one, two])
    assert merged.id == "L1-F1"


def test_clusters_do_not_chain_through_a_member():
    """A~B and B~C does not merge A into C unless A matches C too: the
    comparison is against each cluster's representative, never a member."""
    at_two = minted("a", 1, finding=a_finding(location=LineRange("calc.py", 2, 2)))
    at_twelve = minted("b", 2, finding=a_finding(location=LineRange("calc.py", 12, 12)))
    at_twenty_two = minted(
        "c", 3, finding=a_finding(location=LineRange("calc.py", 22, 22))
    )
    merged = dedupe([at_two, at_twelve, at_twenty_two])
    assert [f.lens for f in merged] == ["a", "c"]
    assert merged[0].lenses == ("a", "b")


def test_distinct_findings_keep_their_mint_order():
    findings = [
        minted("a", 1, finding=a_finding(location=LineRange("calc.py", 2, 2))),
        minted("b", 2, finding=a_finding(location=LineRange("calc.py", 500, 500))),
        minted("c", 3, finding=a_finding(location=WholeFile("config/keys.py"))),
    ]
    assert [f.id for f in dedupe(findings)] == ["L1-F1", "L2-F1", "L3-F1"]


def cited(finding: MintedFinding) -> list[tuple[str, str, str]]:
    return [(c.id, str(c.location), c.finding) for c in finding.also_cited]


def test_a_second_site_from_one_lens_stays_on_the_kept_finding():
    """Issue #1424: one lens reports the same defect at two lines inside
    the window. One finding stands, and the other line stays on it."""
    text = "SQL built by string concatenation"
    (kept,) = dedupe(
        [
            minted("security", 1, finding=a_finding(finding=text)),
            minted(
                "security",
                1,
                2,
                finding=a_finding(finding=text, location=LineRange("calc.py", 9, 9)),
            ),
        ]
    )
    assert (kept.id, str(kept.finding.location)) == ("L1-F1", "calc.py:2")
    assert cited(kept) == [("L1-F2", "calc.py:9", text)]
    assert kept.lenses == ()


def test_the_stronger_finding_keeps_the_first_reported_line():
    """The representative is the more severe finding even when it was
    minted second; the line that opened the cluster is the kept citation."""
    weak = minted("naming", 1)
    strong = minted(
        "tracing", 2, severity=Severity.MAJOR, location=LineRange("calc.py", 9, 9)
    )
    (kept,) = dedupe([weak, strong])
    assert kept.id == "L2-F1"
    assert cited(kept) == [("L1-F1", "calc.py:2", weak.finding.finding)]
    assert kept.lenses == ("naming", "tracing")


def test_a_carried_copy_keeps_a_merged_findings_citations_and_lenses():
    """Issue #1424: the follow-up review's second pass meets a finding the
    merge call already built. Its kept citations and all its lenses move to
    the carried copy that stands for it."""
    held = CoCitation("L2-F1", LineRange("calc.py", 40, 40), "the total is wrong")
    merged = replace(minted("a", 1), lenses=("a", "b"), also_cited=(held,))
    prior = replace(minted("c", 9), id="P1", carried=True)
    kept, folds = dedupe_with_folds([prior, merged])
    assert [f.id for f in kept] == ["P1"]
    assert kept[0].lenses == ("c", "a", "b")
    assert kept[0].also_cited == (held,)
    assert folds == {"L1-F1": "P1"}


def test_a_citation_two_members_hold_is_kept_once():
    held = CoCitation("L3-F1", LineRange("calc.py", 40, 40), "the total is wrong")
    one = replace(minted("a", 1), also_cited=(held,))
    two = replace(minted("b", 2), also_cited=(held,))
    (kept,) = dedupe([one, two])
    assert kept.also_cited == (held,)


def test_a_line_the_kept_range_covers_adds_no_citation():
    wide = minted("a", 1, location=LineRange("calc.py", 1, 5))
    (kept,) = dedupe([wide, minted("b", 2)])
    assert kept.also_cited == ()
    (same,) = dedupe([minted("a", 1), minted("b", 2)])
    assert same.also_cited == ()


def test_a_removed_lines_finding_keeps_the_head_citation_it_stands_for():
    """One lens quoted the removed line 2, the other the new line 2. The
    kept finding has no place in the head file, so without the other's
    citation the parity grader reads the defect as lost."""
    removed = replace(minted("a", 1), source="removed lines")
    (kept,) = dedupe([removed, minted("b", 2)])
    assert kept.source == "removed lines"
    assert [(c.id, c.source) for c in kept.also_cited] == [("L2-F1", "head")]
    drifted = replace(minted("b", 2), source="head near the citation")
    assert dedupe([minted("a", 1), drifted])[0].also_cited == ()
