# SPDX-License-Identifier: MIT
"""Controller-side dedupe of findings across lenses (issue #822).

The lenses run isolated -- one lens never sees another's findings -- so
the same defect routinely reaches the synthesis several times, once per
lens that saw it. `mint` numbers every lens's findings independently, so
before the mechanical rank the controller clusters the minted findings
that describe one defect and keeps a single representative, carrying
every lens attribution and every citation on it (D31's synthesis, as
`synthesizing-review-findings` dedupes on location plus root cause).

A cluster is findings that name the same target and the same claim:

- the same **target**: both locations cite the same path, and their
  line ranges overlap or sit within `SPAN_PROXIMITY_LINES` lines of
  each other -- two lenses rarely anchor the same defect on the same
  line, but they anchor it in the same few lines. A whole-file
  location overlaps any range in that file, and a `boundary:`/
  `component:` reference or the pull request body overlaps only its
  own string;
- the same **claim**: the finding statements match after case-folding,
  whitespace collapsing and trailing-punctuation stripping, and the two
  findings agree on valence and attribution. The key is deliberately
  exact, not a similarity score: a threshold that merges paraphrases
  also merges distinct findings that word alike, and the controller has
  no basis to prefer one reading. An introduced defect and a
  pre-existing one never merge, because the verdict treats them
  differently (D55); restatements the key cannot catch are the
  per-review merge call's judgment (the plan's step 7), not this
  pass's. A verified finding and an unverified one never merge either:
  the quote gate's own verdict is evidence the controller holds, and a
  duplicate's failed quote must not displace a finding that verified
  (#691) -- the unverified copy stays named, at its own id.

The representative is the cluster's strongest finding -- a
verdict-setting one over one that is not, then the more severe, ties
keeping the first minted -- and every lens in the cluster stays
attributed on it, so a defect two lenses reported is still reported by
two lenses. A member whose citation the representative's location does
not carry stays on it as a `CoCitation`, whichever lens reported it, and
so do the citations a member already held: the merge call's rule for its
own clusters (D1210), through the same helpers (issue #1424). The
representative's own id is unchanged, so the round record's per-line
attribution and the delta citation rules keep resolving exactly as they
did.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace

from atlas_reviewer.findings import CoCitation, MintedFinding
from atlas_reviewer.lens_contract import Finding, LineRange, Location, WholeFile
from atlas_reviewer.quotes import QuoteSource

SPAN_PROXIMITY_LINES = 10
"""How far apart two line ranges may sit and still name one defect: the
same defect reported from a function's body and from its header, or
from two reads of a block, lands within a few lines; a real second
finding on the same path rarely does. A wider window starts merging
distinct findings that share wording; a narrower one starts splitting
one defect across two entries."""

_TRAILING = re.compile(r"[\s.!,;:`\"']+$")


def claim_key(text: str) -> str:
    """The finding statement's comparison key: case-folded, whitespace
    collapsed, trailing punctuation and quote marks stripped. An empty
    statement never matches, so a degenerate finding cannot collect
    others."""
    return _TRAILING.sub("", " ".join(text.split())).casefold()


def _overlap(one: Location, other: Location) -> bool:
    """Whether two locations could name the same spot: the same path
    with overlapping (or proximity-window) ranges, one whole file and
    anything in it, or -- for a design reference and the pull request
    body, which cite no path -- the identical location string."""
    if isinstance(one, LineRange) and isinstance(other, LineRange):
        return one.path == other.path and _near(one, other)
    if isinstance(one, WholeFile) and isinstance(other, WholeFile):
        return one.path == other.path
    if isinstance(one, WholeFile) and isinstance(other, LineRange):
        return one.path == other.path
    if isinstance(one, LineRange) and isinstance(other, WholeFile):
        return one.path == other.path
    return str(one) == str(other)


def _near(one: LineRange, other: LineRange) -> bool:
    return (
        one.start <= other.end + SPAN_PROXIMITY_LINES
        and other.start <= one.end + SPAN_PROXIMITY_LINES
    )


def same_target(one: MintedFinding, other: MintedFinding) -> bool:
    """Whether two findings name the same defect closely enough that the
    controller may keep one: the same claim -- statement, valence and
    attribution, and the same verification standing -- about the same
    spot."""
    return (
        bool(claim_key(one.finding.finding))
        and _claim(one.finding) == _claim(other.finding)
        and one.verified == other.verified
        and _overlap(one.finding.location, other.finding.location)
    )


def _claim(finding: Finding) -> tuple[str, str, str]:
    return (
        finding.valence.value,
        finding.attribution.value,
        claim_key(finding.finding),
    )


def dedupe(findings: Sequence[MintedFinding]) -> tuple[MintedFinding, ...]:
    """The findings with duplicates collapsed into their clusters'
    representatives, in mint order (`dedupe_with_folds`)."""
    return dedupe_with_folds(findings)[0]


def dedupe_with_folds(
    findings: Sequence[MintedFinding],
) -> tuple[tuple[MintedFinding, ...], Mapping[str, str]]:
    """The deduped findings, and the id each merged-away finding now
    stands under, so a note kept by id can follow it.

    A finding joins the first cluster whose first member it names the
    same defect as; clusters never chain through a later member, so A
    matching B and B matching C does not merge C into A's cluster unless
    C also matches A. The representative is the cluster's strongest
    finding, which need not be that first member. Its `lenses` list
    carries every distinct lens attribution in the cluster, first seen
    first, and its `also_cited` every citation its location does not
    carry."""
    clusters: list[list[MintedFinding]] = []
    for finding in findings:
        for cluster in clusters:
            if same_target(cluster[0], finding):
                cluster.append(finding)
                break
        else:
            clusters.append([finding])
    kept = tuple(_representative(cluster) for cluster in clusters)
    return kept, {
        member.id: representative.id
        for representative, cluster in zip(kept, clusters, strict=True)
        for member in cluster
        if member.id != representative.id
    }


def _representative(cluster: Sequence[MintedFinding]) -> MintedFinding:
    kept = cluster[0]
    for candidate in cluster[1:]:
        kept = stronger(kept, candidate)
    if len(cluster) == 1:
        return kept
    lenses = tuple(dict.fromkeys(n for m in cluster for n in m.lenses or (m.lens,)))
    return replace(
        kept,
        lenses=lenses if len(lenses) > 1 else kept.lenses,
        also_cited=co_citations(
            kept,
            cluster,
            [m for m in cluster if not carries(kept, m)],
        ),
    )


def carries(kept: MintedFinding, merged: MintedFinding) -> bool:
    """Whether the representative's citation still carries a merged-away
    member's own: the same path contained in it, a whole file over
    anything in that file, or the identical location for the kinds that
    cite no span. A quote of removed lines is numbered in the old file, so
    its lines carry no head citation, nor head lines its own. A member it
    does not carry is kept beside it as a `CoCitation` when it cites the
    same file (D1210); this is containment, not `_overlap`'s proximity
    question."""
    representative, member = kept.finding.location, merged.finding.location
    if isinstance(member, LineRange) and isinstance(representative, LineRange):
        old = QuoteSource.REMOVED
        if (kept.source == old) != (merged.source == old):
            return False
    if representative == member:
        return True
    if isinstance(representative, WholeFile):
        return isinstance(member, LineRange | WholeFile) and (
            representative.path == member.path
        )
    if isinstance(representative, LineRange) and isinstance(member, LineRange):
        return (
            representative.path == member.path
            and representative.start <= member.start
            and member.end <= representative.end
        )
    return False


def co_citations(
    representative: MintedFinding,
    members: Sequence[MintedFinding],
    shown: Sequence[MintedFinding],
) -> tuple[CoCitation, ...]:
    """The merged finding's kept citations (D1210): the representative's
    own, then every member's in order -- the citations an earlier cluster
    folded under a member travel with it -- and each member in `shown`,
    with its own statement: the ones the representative's location does
    not carry and, for the merge call, a same-line member whose statement
    says something new (D1293). One entry per id."""
    kept: dict[str, CoCitation] = {c.id: c for c in representative.also_cited}
    away = {member.id for member in shown}
    for member in members:
        if member.id == representative.id:
            continue
        for citation in member.also_cited:
            kept.setdefault(citation.id, citation)
        if member.id in away:
            kept.setdefault(
                member.id,
                CoCitation(
                    member.id,
                    member.finding.location,
                    member.finding.finding,
                    member.source,
                ),
            )
    return tuple(kept.values())


def stronger(kept: MintedFinding, candidate: MintedFinding) -> MintedFinding:
    """The stronger of two findings, on the synthesis's rule (round-5
    review of #748): verdict-setting over not, then the more severe,
    ties keeping the incumbent. The dedupe's representatives and the
    merge call's cluster representatives resolve through this, so the
    two passes cannot pick different findings for the same defect."""
    if candidate.sets_verdict != kept.sets_verdict:
        return candidate if candidate.sets_verdict else kept
    if candidate.finding.severity.rank < kept.finding.severity.rank:
        return candidate
    return kept
