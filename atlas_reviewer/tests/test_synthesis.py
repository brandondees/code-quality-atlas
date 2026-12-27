# SPDX-License-Identifier: MIT
"""The merge/verify call's pieces (the plan's step 7): the turn's
blocks, the reply's parse, and the controller's reconciliation, where
every disposition the reply proposes is checked against the findings
the controller holds before anything is composed. Pure."""

import json
from dataclasses import replace

import pytest

from atlas_reviewer.findings import CoCitation, MintedFinding
from atlas_reviewer.lens_contract import (
    Attribution,
    ContractError,
    DesignRef,
    Finding,
    LineRange,
    PullBody,
    Route,
    Severity,
    Valence,
    WholeFile,
)
from atlas_reviewer.prompt import UntrustedBlock
from atlas_reviewer.synthesis import (
    MERGE_REASON_CHARS,
    MERGE_TARGET_PREFIX,
    MergeReply,
    MergeResult,
    findings_block,
    head_excerpts,
    merge_system,
    merge_turn,
    parse_merge_reply,
    reconcile,
    rehomed,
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
        "evidence": "return sum(round(x, 2) for x in xs)",
    }
    return Finding(**{**base, **kw})


def minted(identifier: str, lens: str, **kw) -> MintedFinding:
    verified = kw.pop("_verified", True)
    finding = kw.pop("finding", None) or a_finding(**kw)
    return MintedFinding(identifier, lens, finding, verified, "head")


def reply(clusters=(), dispositions=()) -> str:
    return json.dumps({"clusters": list(clusters), "dispositions": list(dispositions)})


def test_the_system_prompt_carries_the_instructions_and_the_fence_rule():
    system = merge_system("f00dfeed")
    assert "coordinator" in system
    assert 'id="f00dfeed"' in system


def test_the_system_text_charges_cluster_not_downgrade_for_a_duplicate():
    """The #961 r5 merge shape (parity slice 2a): the system text a
    merge request actually carries charges the synthesizing skill's
    dedupe rule -- findings at the same location with the same root
    cause are one defect, clustered, and never reported twice -- says a
    restatement of another finding is a cluster and never a downgrade,
    and bounds each id to one disposition. Asserted on `merge_system`,
    the public builder the coordinator's request is composed from, not
    on a private constant's layout. Mutant: the cluster-not-downgrade
    rule dropped from the instructions, which leaves the call free to
    use `downgrade` as its dedup tool again."""
    system = " ".join(merge_system("f00dfeed").split())
    assert "same location with the same root cause" in system
    assert "Never report a shared finding twice" in system
    assert "restates another in the same file is a cluster, never a downgrade" in system
    assert "at most one disposition" in system
    assert "a second mention" in system


def test_the_turn_opens_with_the_controller_subject_and_fences_every_block():
    from atlas_reviewer.domain import PrEvent
    from atlas_reviewer.prompt import RepoText

    event = PrEvent("example-org/example-app", 7, "a" * 40)
    turn = merge_turn(
        event,
        UntrustedBlock("findings", RepoText("L1-F1 [minor] calc.py:2")),
        UntrustedBlock("prior-rounds", RepoText("round at abc1234: COMMENT")),
        (UntrustedBlock("conversation", RepoText("the body")),),
        "f00dfeed",
    )
    assert turn.startswith(
        MERGE_TARGET_PREFIX + f"example-org/example-app#7 at {'a' * 40}"
    )
    assert 'id="f00dfeed"' in turn
    assert (
        turn.index("findings") < turn.index("prior-rounds") < turn.index("conversation")
    )


def test_the_findings_block_names_each_finding_id_severity_and_standing():
    block = findings_block(
        [
            minted("L1-F1", "tracing"),
            minted("L2-F1", "naming", _verified=False),
        ]
    )
    text = block.content.text
    assert "L1-F1 [minor defect introduced] calc.py:2 (lens tracing, verified):" in text
    assert "L2-F1" in text and "NOT verified" in text
    assert "evidence: return sum(round(x, 2) for x in xs)" in text


def test_a_reply_with_no_keys_keeps_everything():
    parsed = parse_merge_reply(reply())
    assert parsed == MergeReply((), ())


def test_a_cluster_and_a_disposition_parse():
    parsed = parse_merge_reply(
        reply(
            clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}],
            dispositions=[
                {
                    "id": "L3-F1",
                    "action": "downgrade",
                    "severity": "nit",
                    "reason": "cosmetic",
                },
                {"id": "L4-F1", "action": "drop", "reason": "the quote is not there"},
            ],
        )
    )
    assert parsed.clusters[0].ids == ("L1-F1", "L2-F1")
    assert parsed.dispositions[0].severity is Severity.NIT
    assert parsed.dispositions[1].severity is None


def test_a_reply_buried_in_prose_parses_from_the_last_fence():
    text = (
        "I judged the findings.\n```json\n"
        + reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        + "\n```"
    )
    assert parse_merge_reply(text).clusters[0].ids == ("L1-F1", "L2-F1")


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        "[]",
        '{"clusters": "no"}',
        '{"verdict": "fine"}',
        '{"clusters": [{"ids": ["L1-F1", "L2-F1"], "reason": " "}]}',
        '{"clusters": [{"ids": ["L1-F1", "L2-F1"]}]}',
        '{"clusters": [{"ids": ["L1-F1", "L2-F1"], "reason": "x" * 601}]}',
        '{"dispositions": [{"id": "L1-F1", "action": "drop"}]}',
        '{"dispositions": [{"id": "L1-F1", "action": "drop", "reason": " "}]}',
        '{"dispositions": [{"id": "L1-F1", "action": "downgrade", "severity": "nit"}]}',
        '{"dispositions": [{"id": "L1-F1", "action": "drop", "reason": 3}]}',
    ],
)
def test_a_reply_out_of_shape_is_refused(text):
    """What still refuses the reply whole (D1287): it is not one JSON
    object with the reply's keys, or an entry gives no reason."""
    with pytest.raises(ContractError):
        parse_merge_reply(text)


@pytest.mark.parametrize(
    ("clusters", "dispositions", "named"),
    [
        (
            [{"ids": ["L1-F1"], "reason": "alone"}],
            [],
            "cluster 1: a cluster merges two or more findings",
        ),
        ([{"ids": "L1-F1", "reason": "r"}], [], "cluster 1: ids must be a list"),
        (
            [{"ids": ["L1-F1", "L2-F1"], "reason": "r", "`x`": 1}],
            [],
            "cluster 1: has keys outside the contract (1)",
        ),
        (["L1-F1"], [], "cluster 1: must be an object"),
        (
            [],
            [{"id": "L1-F1", "action": "raise", "reason": "no"}],
            "disposition 1: action must be exactly",
        ),
        (
            [],
            [{"id": "L1-F1", "action": "downgrade", "reason": "no severity"}],
            "disposition 1: a downgrade names the severity",
        ),
        (
            [],
            [{"id": "L1-F1", "action": "downgrade", "severity": "huge", "reason": "r"}],
            "disposition 1: a downgrade names the severity",
        ),
        (
            [],
            [{"id": "L1-F1", "action": "drop", "reason": "r", "`x`": 1}],
            "disposition 1: has keys outside the contract (1)",
        ),
        ([], [{"action": "drop", "reason": "r"}], "disposition 1: id must name"),
        ([], [None], "disposition 1: must be an object"),
    ],
)
def test_an_entry_out_of_shape_is_ignored_and_named_and_the_rest_applies(
    clusters, dispositions, named
):
    """Issue #1376: D1287 lets one bad entry go and keeps the rest, but the
    parser ahead of it refused the whole reply. The name is controller
    text: a key the model wrote is counted, never repeated."""
    good_cluster = {"ids": ["L2-F1", "L3-F1"], "reason": "one defect"}
    good_drop = {"id": "L4-F1", "action": "drop", "reason": "the lines say otherwise"}
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[*clusters, good_cluster],
                dispositions=[*dispositions, good_drop],
            )
        ),
        [minted(f"L{n}-F1", f"lens{n}") for n in range(1, 5)],
    )
    assert result.applied
    assert (result.clusters, result.drops, result.downgrades) == (1, 1, 0)
    assert [f.id for f in kept] == ["L1-F1", "L2-F1", "L4-F1"]
    (note,) = result.ignored
    assert note.startswith(named)
    assert note.endswith("is ignored")
    assert "`" not in note


def test_a_slip_the_reader_sees_past_is_repaired():
    """Issue #1376: a reason over the cap is cut to it, a severity reads
    with a lens reply's leniency, and a severity on a drop is left out and
    named."""
    long = "x" * (MERGE_REASON_CHARS + 1)
    parsed = parse_merge_reply(
        reply(
            clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": long}],
            dispositions=[
                {"id": "L3-F1", "action": "downgrade", "severity": " Nit", "reason": long},
                {"id": "L4-F1", "action": "downgrade", "severity": "low", "reason": "r"},
                {"id": "L5-F1", "action": "drop", "severity": "nit", "reason": "r"},
            ],
        )
    )  # fmt: skip
    cut = "x" * (MERGE_REASON_CHARS - 3) + "..."
    assert parsed.clusters[0].reason == parsed.dispositions[0].reason == cut
    assert [d.severity for d in parsed.dispositions] == [
        Severity.NIT,
        Severity.NIT,
        None,
    ]
    assert parsed.ignored == (
        "disposition 3: a drop carries no severity -- the severity is ignored",
    )


def test_a_null_list_and_an_extra_key_do_not_refuse_the_reply():
    parsed = parse_merge_reply(
        '{"clusters": null, "dispositions": [{"id": "L1-F1", "action": "drop", '
        '"reason": "r"}], "summary": "done"}'
    )
    assert parsed.clusters == () and len(parsed.dispositions) == 1
    assert parsed.ignored == ("the reply has keys outside clusters and dispositions",)


@pytest.mark.parametrize("tools", [False, True])
def test_the_prompt_states_the_reason_cap(tools):
    system = " ".join(merge_system("f00dfeed", tools).split())
    assert f"at most {MERGE_REASON_CHARS} characters" in system
    # The tool procedure's own ask, the one that lists what a reason names.
    own = f"lines you read, in at most {MERGE_REASON_CHARS} characters" in system
    assert own is tools


def test_a_cluster_merges_into_the_strongest_member_with_every_lens_named():
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            minted("L1-F1", "tracing"),
            minted("L2-F1", "naming", severity=Severity.MAJOR),
        ],
    )
    assert [f.id for f in kept] == ["L2-F1"]
    assert kept[0].lenses == ("tracing", "naming")
    assert result.merged == (("L2-F1", ("L1-F1",)),)


def test_a_downgrade_is_an_annotation_and_the_finding_stays():
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                dispositions=[
                    {
                        "id": "L1-F1",
                        "action": "downgrade",
                        "severity": "nit",
                        "reason": "cosmetic",
                    }
                ]
            )
        ),
        [minted("L1-F1", "tracing", severity=Severity.MINOR)],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert kept[0].finding.severity is Severity.MINOR
    assert result.proposals == (
        ("L1-F1", "merge proposal: downgrade to nit -- cosmetic"),
    )
    assert result.downgrades == 1


def test_a_drop_is_an_annotation_and_the_finding_stays():
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                dispositions=[
                    {"id": "L1-F1", "action": "drop", "reason": "the quote is wrong"}
                ]
            )
        ),
        [minted("L1-F1", "tracing")],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.drops == 1
    assert result.proposals[0][1] == "merge proposal: drop -- the quote is wrong"


def test_an_unknown_id_is_ignored_and_named_and_the_rest_applies():
    """A reply that names an id the review does not hold (a slip, as in a
    live review that named an L14 in a twelve-lens review) must not
    leave every finding unmerged: the mention is named in `ignored` and
    the cluster's remaining members and the other entries apply.
    Mutant: the unknown id refusing the whole reply."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[{"ids": ["L1-F1", "L9-F9", "L2-F1"], "reason": "one defect"}],
                dispositions=[{"id": "L8-F8", "action": "drop", "reason": "r"}],
            )
        ),
        [minted("L1-F1", "tracing"), minted("L2-F1", "naming")],
    )
    assert result.applied and result.clusters == 1 and result.drops == 0
    assert len(kept) == 1
    assert any("L9-F9" in note for note in result.ignored)
    assert any("L8-F8" in note for note in result.ignored)


def test_a_second_mention_of_a_finding_is_dropped_and_the_rest_applies():
    """r3's shape (issue #1011): a disposition naming a finding the
    reply's cluster already named must not refuse the whole merge -- the
    second mention is dropped, the cluster still applies, and the result
    names what was ignored. Mutant: the second mention refusing the
    whole reply, which leaves the findings unmerged and the review
    incomplete."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}],
                dispositions=[{"id": "L1-F1", "action": "drop", "reason": "r"}],
            )
        ),
        [minted("L1-F1", "tracing"), minted("L2-F1", "naming")],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.applied
    assert result.merged == (("L1-F1", ("L2-F1",)),)
    assert result.proposals == () and result.drops == 0
    assert result.ignored == (
        "a disposition names L1-F1 a second time -- that disposition is ignored",
    )


def test_a_cluster_that_names_an_id_a_previous_cluster_named_loses_it():
    """The same rule across clusters: the later cluster's second mention
    of an id is dropped, the rest of that cluster still applies, and a
    cluster reduced below two members is ignored whole -- both named,
    neither refusing the reply."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[
                    {"ids": ["L1-F1", "L2-F1"], "reason": "one defect"},
                    {"ids": ["L2-F1", "L3-F1"], "reason": "also one defect"},
                ]
            )
        ),
        [
            minted("L1-F1", "tracing"),
            minted("L2-F1", "naming"),
            minted("L3-F1", "sweeping"),
        ],
    )
    assert [f.id for f in kept] == ["L1-F1", "L3-F1"]
    assert result.merged == (("L1-F1", ("L2-F1",)),)
    assert result.clusters == 1
    assert result.ignored == (
        "a cluster names L2-F1 a second time -- the second mention is ignored",
        (
            "a cluster of L3-F1 merges fewer than two findings once the "
            "second mentions are dropped -- the cluster is ignored"
        ),
    )


def test_a_cluster_that_lists_an_id_twice_uniques_the_second_mention():
    """The within-cluster shape of the same contract (issue #1011): a
    cluster listing an id a second time is uniqued, not refused."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[{"ids": ["L1-F1", "L1-F1", "L2-F1"], "reason": "one defect"}]
            )
        ),
        [minted("L1-F1", "tracing"), minted("L2-F1", "naming")],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.merged == (("L1-F1", ("L2-F1",)),)
    assert result.ignored == (
        "a cluster names L1-F1 a second time -- the second mention is ignored",
    )


def test_a_cluster_that_lists_only_one_id_twice_is_ignored_whole():
    """Uniquing the second mention leaves a cluster of one, which merges
    nothing: the cluster is ignored and named, and the finding stands
    unmerged rather than the reply being refused."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L1-F1"], "reason": "twice"}])
        ),
        [minted("L1-F1", "tracing")],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.applied
    assert result.merged == () and result.clusters == 0
    assert len(result.ignored) == 2
    assert any("L1-F1" in text for text in result.ignored)


def test_a_downgrade_that_is_not_strictly_lower_is_ignored_and_the_rest_applies():
    """One bad entry must not leave the review unmerged (D1287): the
    downgrade is named in `ignored`, the other finding's cluster still
    applies, and nothing is raised. Mutant: the entry refusing the whole
    reply, which left two live reviews incomplete."""
    for severity in ("blocker", "minor"):
        kept, result = reconcile(
            parse_merge_reply(
                reply(
                    clusters=[{"ids": ["L2-F1", "L3-F1"], "reason": "one defect"}],
                    dispositions=[
                        {
                            "id": "L1-F1",
                            "action": "downgrade",
                            "severity": severity,
                            "reason": "r",
                        }
                    ],
                )
            ),
            [
                minted("L1-F1", "tracing", severity=Severity.MINOR),
                minted("L2-F1", "naming"),
                minted("L3-F1", "restraint"),
            ],
        )
        assert result.applied and result.clusters == 1
        assert result.downgrades == 0 and result.proposals == ()
        assert any("L1-F1" in note and "not below" in note for note in result.ignored)
        assert [f.id for f in kept if f.id == "L1-F1"] == ["L1-F1"]


def test_a_cluster_mixing_verified_and_unverified_is_ignored_and_named():
    """A cluster's members must share the claim's shape, the mechanical
    dedupe's own identity rule (round-1 review of #863, Major 1): the
    reply's severity-only ranking would otherwise seat an unverified
    Blocker over the verified Major it claims to duplicate, and the
    verified finding the verdict reads is merged away on model say-so.
    Mutant: the shape check dropped, which loses the verified Major and
    can approve."""

    unverified_blocker = MintedFinding(
        "L2-F1", "naming", a_finding(severity=Severity.BLOCKER), False, "not at that range"
    )  # fmt: skip
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L2-F1", "L1-F1"], "reason": "one defect"}])
        ),
        [minted("L1-F1", "tracing"), unverified_blocker],
    )
    assert result.applied and result.clusters == 0
    assert {f.id for f in kept} == {"L1-F1", "L2-F1"}
    assert any("do not share the claim's shape" in note for note in result.ignored)


def test_a_cluster_mixing_a_defect_and_an_improvement_is_ignored_and_named():
    """A merged-away member loses its own standing entirely, so a praise
    entry must not be clustered under the defect it sits beside: the
    reply that merged them names one reading, and the controller cannot
    keep both. Mutant: the valence check dropped, which deletes the
    improvement finding from the report."""
    wish = minted("L2-F1", "naming", valence=Valence.IMPROVEMENT)
    kept, result = reconcile(
        parse_merge_reply(reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "r"}])),
        [minted("L1-F1", "tracing"), wish],
    )
    assert result.applied and result.clusters == 0
    assert {f.id for f in kept} == {"L1-F1", "L2-F1"}
    assert any("do not share the claim's shape" in note for note in result.ignored)


def test_a_cluster_mixing_introduced_and_pre_existing_is_ignored_and_named():
    """The verdict treats an introduced defect and a pre-existing one
    differently (D55); a cluster over both would keep whichever reads
    stronger and lose the other's standing. Mutant: the attribution
    check dropped, which reports a pre-existing defect as introduced --
    or drops it -- on the reply's say-so."""
    older = minted("L2-F1", "naming", attribution=Attribution.PRE_EXISTING)
    kept, result = reconcile(
        parse_merge_reply(reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "r"}])),
        [minted("L1-F1", "tracing"), older],
    )
    assert result.applied and result.clusters == 0
    assert {f.id for f in kept} == {"L1-F1", "L2-F1"}
    assert any("do not share the claim's shape" in note for note in result.ignored)


def test_a_cluster_over_same_shape_members_of_different_severity_still_merges():
    """Severity is the one axis a cluster may span: the strongest
    severity represents the defect, which is the merge's point."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            minted("L1-F1", "tracing"),
            minted("L2-F1", "naming", severity=Severity.MAJOR),
        ],
    )
    assert [f.id for f in kept] == ["L2-F1"]
    assert result.applied


def test_a_cluster_whose_representative_does_not_carry_a_same_file_member_keeps_it():
    """r4's shape (issue #1011) under D1210: a representative citing
    only toolchain.py:406 over two members cited at 402-408. D1018
    ignored the cluster whole; the merge now applies and keeps each
    member's citation and its own statement on the representative, so
    nothing either lens cited or said is lost while the defect is listed
    once. Mutant: the members merged away without their kept
    citations, which drops lines 402-408 and both statements."""
    env = minted(
        "L2-F1",
        "sweeping-for-security",
        finding=a_finding(
            location=LineRange("toolchain.py", 402, 408),
            finding="subprocess.run runs without env=, so the tool inherits the caller's environment",
        ),
    )
    kill = minted(
        "L3-F1",
        "tracing",
        finding=a_finding(
            location=LineRange("toolchain.py", 402, 408),
            finding="the timeout kills no process group, so children survive it",
            evidence="proc.terminate() at line 407 never signals the group",
        ),
    )
    short = minted(
        "L1-F1",
        "naming",
        severity=Severity.BLOCKER,
        finding=a_finding(
            location=LineRange("toolchain.py", 406, 406),
            finding="the call reads as one defect at line 406",
        ),
    )
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[{"ids": ["L1-F1", "L2-F1", "L3-F1"], "reason": "one defect"}]
            )
        ),
        [short, env, kill],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert kept[0].finding.location == LineRange("toolchain.py", 406, 406)
    assert kept[0].lenses == ("naming", "sweeping-for-security", "tracing")
    assert kept[0].also_cited == (
        CoCitation("L2-F1", env.finding.location, env.finding.finding, "head"),
        CoCitation("L3-F1", kill.finding.location, kill.finding.finding, "head"),
    )
    assert result.merged == (("L1-F1", ("L2-F1", "L3-F1")),)
    assert result.clusters == 1
    assert result.ignored == ()


def test_one_defect_anchored_at_distant_lines_of_one_file_merges():
    """#822's evidence from #794: the same dropped-OSError defect
    reported by hunting-silent-failures at app.py:402 and by
    observability at app.py:353. Neither citation contains the other,
    so D1018 could never merge the pair; under D1210 it is one finding
    that keeps both lines. Mutant: the same-file check removed (every
    uncarried cluster ignored), which lists the defect twice."""
    silent = minted(
        "L7-F1",
        "hunting-silent-failures",
        finding=a_finding(
            severity=Severity.MAJOR,
            location=LineRange("app.py", 402, 402),
            finding="the audit write's OSError is swallowed without its cause",
        ),
    )
    observe = minted(
        "L9-F1",
        "reviewing-observability-and-operability",
        finding=a_finding(
            location=LineRange("app.py", 353, 353),
            finding="operators cannot tell why the write returned 500",
        ),
    )
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L9-F1", "L7-F1"], "reason": "same root cause"}])
        ),
        [silent, observe],
    )
    assert [f.id for f in kept] == ["L7-F1"]
    assert kept[0].also_cited == (
        CoCitation(
            "L9-F1",
            LineRange("app.py", 353, 353),
            "operators cannot tell why the write returned 500",
            "head",
        ),
    )
    assert result.merged == (("L7-F1", ("L9-F1",)),)


def test_a_cluster_with_a_member_in_another_file_is_ignored():
    """The bound D1210 keeps: a member in a file the representative does
    not cite is never folded under it. The cluster is ignored whole, the
    findings stand separate, and the note names it. Mutant: the path
    comparison dropped from the same-file check, which folds a.py's
    defect under b.py's citation."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            minted(
                "L1-F1",
                "tracing",
                severity=Severity.BLOCKER,
                location=LineRange("b.py", 5, 5),
            ),
            minted("L2-F1", "naming", location=LineRange("a.py", 5, 5)),
        ],
    )
    assert [f.id for f in kept] == ["L1-F1", "L2-F1"]
    assert result.merged == () and result.clusters == 0
    assert result.ignored == (
        (
            "a cluster of L1-F1, L2-F1 is ignored -- its representative cites "
            "b.py:5, which does not carry every member's citation and is not "
            "in the same file as a.py:5, and a merge must not drop a citation"
        ),
    )


def test_the_first_listed_member_is_checked_when_another_represents_the_cluster():
    """The citation check reads every member but the representative, not
    every id after the first: a reply listing a weaker finding first
    over a stronger one in another file must not fold the first one's
    citation away. Mutant: the check over `ids[1:]` again, which skips
    L1-F1 and merges b.py's finding under a.py's."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            minted("L1-F1", "tracing", location=LineRange("b.py", 5, 5)),
            minted(
                "L2-F1",
                "naming",
                severity=Severity.BLOCKER,
                location=LineRange("a.py", 1, 10),
            ),
        ],
    )
    assert [f.id for f in kept] == ["L1-F1", "L2-F1"]
    assert result.merged == ()
    assert "is not in the same file as b.py:5" in result.ignored[0]


def test_kept_citations_travel_through_a_second_cluster():
    """A finding that already keeps a member's citation, merged again
    under a stronger representative, hands its kept citations on: every
    line any lens cited for the defect stays on the one finding that
    represents it. Mutant: only the direct members' citations kept,
    which drops L1-F1's line from the final finding."""
    kept, _result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L2-F1", "L1-F1"], "reason": "one defect"}])
        ),
        [
            minted("L1-F1", "tracing", location=LineRange("a.py", 1, 1)),
            minted(
                "L2-F1",
                "naming",
                severity=Severity.MAJOR,
                location=LineRange("a.py", 40, 40),
            ),
            minted(
                "L3-F1",
                "security",
                severity=Severity.BLOCKER,
                location=LineRange("a.py", 80, 80),
            ),
        ],
    )
    # One reply names each id once, so the chain forms across two
    # reconciles: the representative of the first is a member of the
    # second, as when a delta review merges a prior round's finding.
    assert [f.id for f in kept] == ["L2-F1", "L3-F1"]
    assert [c.id for c in kept[0].also_cited] == ["L1-F1"]
    again, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L3-F1", "L2-F1"], "reason": "one defect"}])
        ),
        kept,
    )
    assert [f.id for f in again] == ["L3-F1"]
    assert [c.id for c in again[0].also_cited] == ["L1-F1", "L2-F1"]
    assert result.merged == (("L3-F1", ("L2-F1",)),)


def test_a_cluster_whose_representative_carries_every_member_applies():
    """The guard's other side: a fold that loses no citation still
    merges, so the contract binds only the shrink. The representative's
    wider span carries the member's narrower one."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            minted(
                "L1-F1",
                "tracing",
                severity=Severity.BLOCKER,
                location=LineRange("toolchain.py", 402, 408),
            ),
            minted(
                "L2-F1",
                "naming",
                location=LineRange("toolchain.py", 406, 406),
            ),
        ],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.merged == (("L1-F1", ("L2-F1",)),)
    assert result.ignored == ()


@pytest.mark.parametrize(
    ("representative", "member", "applies", "kept_beside"),
    [
        (LineRange("a.py", 402, 408), LineRange("a.py", 406, 406), True, False),
        (LineRange("a.py", 406, 406), LineRange("a.py", 402, 408), True, True),
        (LineRange("a.py", 402, 408), LineRange("a.py", 402, 408), True, False),
        (LineRange("a.py", 400, 410), LineRange("b.py", 402, 408), False, False),
        (WholeFile("a.py"), LineRange("a.py", 406, 406), True, False),
        (WholeFile("a.py"), LineRange("b.py", 406, 406), False, False),
        (LineRange("a.py", 402, 408), WholeFile("a.py"), True, True),
        (WholeFile("a.py"), WholeFile("a.py"), True, False),
        (DesignRef("component:runner"), DesignRef("component:runner"), True, False),
        (DesignRef("component:runner"), DesignRef("component:cli"), False, False),
        (PullBody(), PullBody(), True, False),
        (PullBody(), LineRange("a.py", 406, 406), False, False),
        (LineRange("a.py", 406, 406), PullBody(), False, False),
    ],
)
def test_a_cluster_keeps_every_citation_over_the_location_kinds(
    representative, member, applies, kept_beside
):
    """The citation-preservation rule over the location kinds (D1210):
    a member the representative's location carries -- the same path
    contained, a whole file over anything in it, otherwise the identical
    location -- merges away; one it does not carry in the same file
    merges and is kept beside it; anything else ignores the cluster."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            minted(
                "L1-F1",
                "tracing",
                severity=Severity.BLOCKER,
                location=representative,
            ),
            minted("L2-F1", "naming", location=member),
        ],
    )
    if applies:
        assert [f.id for f in kept] == ["L1-F1"]
        assert result.ignored == ()
        assert [c.location for c in kept[0].also_cited] == (
            [member] if kept_beside else []
        )
    else:
        assert [f.id for f in kept] == ["L1-F1", "L2-F1"]
        assert result.merged == () and result.ignored


def test_an_id_first_named_by_an_ignored_cluster_is_free_to_be_named_again():
    """Naming records at application: a cluster the controller ignores --
    here because its representative cites another file than its
    members --
    applies nothing and so names nothing, and a disposition on an id it
    mentioned still applies (round-1 review of #1018). Mutant: the id
    recorded at mention time, which ignores the disposition although
    nothing of the ignored cluster ever applied."""
    short = minted(
        "L1-F1",
        "naming",
        severity=Severity.BLOCKER,
        finding=a_finding(
            location=LineRange("runner.py", 406, 406),
            finding="the call reads as one defect at line 406",
        ),
    )
    env = minted(
        "L2-F1",
        "sweeping-for-security",
        finding=a_finding(
            location=LineRange("toolchain.py", 402, 408),
            finding="subprocess.run runs without env=, so the tool inherits the caller's environment",
        ),
    )
    kill = minted(
        "L3-F1",
        "tracing",
        finding=a_finding(
            location=LineRange("toolchain.py", 402, 408),
            finding="the timeout kills no process group, so children survive it",
        ),
    )
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[{"ids": ["L1-F1", "L2-F1", "L3-F1"], "reason": "one defect"}],
                dispositions=[
                    {
                        "id": "L2-F1",
                        "action": "drop",
                        "reason": "the quote is wrong",
                    }
                ],
            )
        ),
        [short, env, kill],
    )
    assert [f.id for f in kept] == ["L1-F1", "L2-F1", "L3-F1"]
    assert result.drops == 1
    assert result.proposals == (
        ("L2-F1", "merge proposal: drop -- the quote is wrong"),
    )
    assert len(result.ignored) == 1
    assert "drop a citation" in result.ignored[0]
    assert "second time" not in result.ignored[0]


def test_a_cluster_whose_every_mention_was_already_named_is_ignored():
    """A cluster reduced to nothing by the second-mention drops names
    every id it lists as taken, so it merges fewer than two findings:
    the cluster is ignored, and the note does not render the dropped
    mentions as members it considered."""
    kept, result = reconcile(
        parse_merge_reply(
            reply(
                clusters=[
                    {"ids": ["L1-F1", "L2-F1"], "reason": "one defect"},
                    {"ids": ["L1-F1", "L1-F1"], "reason": "twice"},
                ]
            )
        ),
        [minted("L1-F1", "tracing"), minted("L2-F1", "naming")],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.merged == (("L1-F1", ("L2-F1",)),)
    assert result.ignored == (
        "a cluster names L1-F1 a second time -- the second mention is ignored",
        "a cluster names L1-F1 a second time -- the second mention is ignored",
        (
            "a cluster whose every mention was a second mention merges fewer "
            "than two findings -- the cluster is ignored"
        ),
    )


def test_an_empty_reply_applies_as_a_no_op():
    kept, result = reconcile(parse_merge_reply(reply()), [minted("L1-F1", "tracing")])
    assert [f.id for f in kept] == ["L1-F1"]
    assert result.applied
    assert result.clusters == 0
    assert result.proposals == ()


def test_a_cluster_over_deduped_members_carries_the_whole_attribution_chain():
    """The dedupe's own clusters already travel as `lenses:` lists; a
    merge cluster over them unions the chains, so every lens that
    reported the defect stays named."""
    kept, _result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [
            MintedFinding(
                "L1-F1",
                "tracing",
                a_finding(),
                True,
                "head",
                lenses=("tracing", "naming"),
            ),
            minted("L2-F1", "restraint", severity=Severity.MAJOR),
        ],
    )
    assert kept[0].lenses == ("tracing", "naming", "restraint")


HEAD = {"calc.py": tuple(f"line {n}" for n in range(1, 31))}


def test_head_excerpts_number_the_lines_around_a_verified_range():
    found = minted("L1-F1", "tracing", location=LineRange("calc.py", 10, 11))
    out = head_excerpts([found], HEAD, radius=2)
    assert out["L1-F1"].splitlines() == [
        "          8| line 8",
        "          9| line 9",
        "         10| line 10",
        "         11| line 11",
        "         12| line 12",
        "         13| line 13",
    ]


def test_head_excerpts_clamp_to_the_file_and_skip_what_has_no_head_lines():
    near_top = minted("L1-F1", "tracing", location=LineRange("calc.py", 1, 1))
    unverified = minted("L2-F1", "naming", _verified=False)
    elsewhere = minted("L3-F1", "naming", location=LineRange("gone.py", 3, 3))
    whole = minted("L4-F1", "naming", location=WholeFile("calc.py"))
    out = head_excerpts([near_top, unverified, elsewhere, whole], HEAD, radius=2)
    assert list(out) == ["L1-F1"]
    assert out["L1-F1"].splitlines()[0].endswith("| line 1")
    assert out["L1-F1"].splitlines()[-1].endswith("| line 3")


def test_a_finding_about_removed_lines_is_shown_no_head_lines():
    """Its line numbers are the old file's, so the head lines at those
    numbers are unrelated code the call was told to judge it by. Mutant: the
    source check dropped from either."""
    gone = replace(minted("L1-F1", "tracing"), source="removed lines")
    here = minted("L2-F1", "naming")
    excerpts = head_excerpts([gone, here], HEAD)
    assert list(excerpts) == ["L2-F1"]
    first, second = str(findings_block([gone, here], excerpts).content).split("L2-F1")
    assert "verified in the removed lines" in first
    assert "removed" not in second


@pytest.mark.parametrize(
    "sources", [("removed lines", "head"), ("head", "removed lines")]
)
def test_a_cluster_keeps_the_citation_of_the_other_side_of_the_diff(sources):
    """The same number names two lines, one in the old file and one in the
    new, so neither finding's location carries the other's. Mutant: the
    ranges compared by number alone."""
    one, two = (
        replace(minted(f"L{n}-F1", f"lens-{n}"), source=source)
        for n, source in enumerate(sources, 1)
    )
    kept, _result = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one defect"}])
        ),
        [one, two],
    )
    assert [(c.id, c.source) for c in kept[0].also_cited] == [("L2-F1", sources[1])]


def test_head_excerpts_are_capped():
    wide = {"calc.py": tuple("x" * 400 for _ in range(200))}
    found = minted("L1-F1", "tracing", location=LineRange("calc.py", 5, 150))
    assert len(head_excerpts([found], wide)["L1-F1"]) <= 1_800


def test_the_findings_block_shows_the_excerpt_under_its_finding_only():
    one = minted("L1-F1", "tracing")
    two = minted("L2-F1", "naming")
    block = findings_block([one, two], {"L1-F1": "      3| code"})
    text = str(block.content)
    assert text.count("code at head:") == 1
    assert text.index("code at head:") < text.index("L2-F1")
    assert "code at head" not in str(findings_block([one, two]).content)


def test_a_same_line_member_with_its_own_claim_keeps_its_statement():
    """A cluster's representative carries a same-line member's lines, but
    when that member says something the representative does not, its
    statement travels with the finding (D1293)."""
    inverted = minted(
        "L1-F1",
        "tracing",
        severity=Severity.BLOCKER,
        finding=a_finding(
            location=LineRange("utils.py", 417, 417),
            finding="the condition is inverted and returns early when the total is non-zero",
        ),
    )
    clarity = minted(
        "L2-F1",
        "naming",
        finding=a_finding(
            location=LineRange("utils.py", 417, 417),
            finding="the double negative reads ambiguously, so prefer != 0 for clarity",
        ),
    )
    kept, _ = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one line"}])
        ),
        [inverted, clarity],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    assert [c.id for c in kept[0].also_cited] == ["L2-F1"]


def test_a_restated_member_on_the_same_line_is_folded_in_silently():
    first = minted(
        "L1-F1",
        "tracing",
        finding=a_finding(
            location=LineRange("utils.py", 417, 417),
            finding="the total check reads inverted and returns early for a non-zero total",
        ),
    )
    again = minted(
        "L2-F1",
        "naming",
        finding=a_finding(
            location=LineRange("utils.py", 417, 417),
            finding="the total check reads inverted: it returns early for a non-zero total",
        ),
    )
    kept, _ = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "same claim"}])
        ),
        [first, again],
    )
    assert kept[0].also_cited == ()


def _same_line_pair(first: str, second: str):
    return [
        minted(
            "L1-F1",
            "tracing",
            finding=a_finding(location=LineRange("utils.py", 9, 9), finding=first),
        ),
        minted(
            "L2-F1",
            "naming",
            finding=a_finding(location=LineRange("utils.py", 9, 9), finding=second),
        ),
    ]


def test_a_short_member_inside_a_long_representative_is_a_restatement():
    held = _same_line_pair(
        "the loop index runs past the buffer end when the input is empty",
        "loop index runs past the buffer",
    )
    kept, _ = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "same"}])
        ),
        held,
    )
    assert kept[0].also_cited == ()


def test_the_word_overlap_boundary_is_seventy_percent_of_the_shorter_statement():
    # ten words each; seven shared is a restatement, six shared is distinct
    base = "alpha bravo charlie delta echo foxtrot golf hotel india juliet"
    seven = "alpha bravo charlie delta echo foxtrot golf kilo lima mike"
    six = "alpha bravo charlie delta echo foxtrot kilo lima mike nov"
    for second, shown in ((seven, 0), (six, 1)):
        kept, _ = reconcile(
            parse_merge_reply(
                reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one"}])
            ),
            _same_line_pair(base, second),
        )
        assert len(kept[0].also_cited) == shown


def test_a_statement_of_only_short_words_is_never_taken_for_a_restatement():
    kept, _ = reconcile(
        parse_merge_reply(
            reply(clusters=[{"ids": ["L1-F1", "L2-F1"], "reason": "one"}])
        ),
        _same_line_pair("x is 0", "y is 1"),
    )
    assert len(kept[0].also_cited) == 1


def test_merge_instructions_carry_the_cross_file_and_sandbox_downgrade_rules():
    """D1325: a restatement in another file is a downgrade case, the older
    sentences are scoped to the same file, and a sandbox-only test failure
    is judged against the code without the change."""
    from atlas_reviewer.synthesis import MERGE_INSTRUCTIONS

    flat = " ".join(MERGE_INSTRUCTIONS.split())
    assert "restates another in the same file is a cluster, never a downgrade" in flat
    assert "that one fix resolves, reported in different files" in flat
    assert "separate sites that each need their own fix" in flat
    assert "not merely on the head copy" in flat


def test_a_note_on_a_finding_folded_away_later_moves_to_its_survivor():
    """Issue #1424: the carry-forward's dedupe can fold a finding the merge
    call annotated. Its proposal moves and names the finding it was made
    for, and the ids merged under it are listed under the survivor."""
    before = MergeResult(
        True,
        merged=(("L1-F1", ("L2-F1",)), ("L3-F1", ("L4-F1",))),
        proposals=(("L5-F1", "merge proposal: drop -- no"), ("L3-F1", "stays")),
    )
    after = rehomed(before, {"L1-F1": "P1", "L5-F1": "P1"})
    assert after.merged == (("P1", ("L1-F1", "L2-F1")), ("L3-F1", ("L4-F1",)))
    assert after.proposals == (
        ("P1", "on L5-F1, merge proposal: drop -- no"),
        ("L3-F1", "stays"),
    )
