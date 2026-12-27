# SPDX-License-Identifier: MIT
"""The synthesis's finding type, shared by the coordinator and the
dedupe pass (issue #822). Pure.

`MintedFinding` is one attested lens finding as the controller holds it
through synthesis: minted with its `L<lens>-F<n>` id, quote-checked,
and -- when the dedupe pass collapsed cross-lens duplicates -- the
representative of a cluster that names every lens attribution on it.
"""

from __future__ import annotations

from dataclasses import dataclass

from atlas_reviewer.lens_contract import Finding, Location

OPTIONAL_TAG = "optional: not counted toward the verdict"
"""The tag an optional lens's finding carries in the draft: reported, but
not counted toward the verdict (`coordinator.with_advisory`). The post's
parser reads it back (`service_run.parsed_finding`)."""


@dataclass(frozen=True)
class CoCitation:
    """A merged-away member's own citation and statement, kept on its
    cluster's representative when the representative's location does
    not carry the member's (D1210): one defect two lenses anchored at
    different lines of one file still reads as one finding, and every
    line a lens cited -- each one quote-checked under its own id -- and
    every statement it made stays in the post."""

    id: str
    location: Location
    finding: str
    source: str = ""
    """Where the member's own quote verified, as `MintedFinding.source`: a
    removed-lines quote's line numbers belong to the old file."""


@dataclass(frozen=True)
class MintedFinding:
    id: str
    lens: str
    finding: Finding
    verified: bool
    source: str
    problem: str = ""
    # A verified window match's line distance from the citation (D64); 0
    # otherwise. The draft builds the source tag from it.
    drift: int = 0
    carried: bool = False
    """True for a prior finding the delta review carried forward (#702):
    `id` is the carry-forward label (`P1`, ...), `lens` is the earlier
    record's lens attribution, and the finding was quote-verified against
    this head like any other."""
    lenses: tuple[str, ...] = ()
    """Every lens the finding is attributed to, first attributed first,
    `lens` among them: a cross-lens duplicate cluster's representative
    carries the whole cluster's attributions (issue #822), so a defect
    two lenses reported still reads as reported by two. Empty when the
    finding stands alone under its own `lens`."""
    also_cited: tuple[CoCitation, ...] = ()
    """The merged-away members whose citations this finding's location
    does not carry (D1210), each with its own statement, in cluster
    order. Empty unless the dedupe or the merge call folded a same-file
    member cited at other lines, or the merge call one whose statement
    says something new (D1293)."""
    advisory: bool = False
    """True when every lens the finding is attributed to is optional for
    this review (`AgenticLimits.advisory_lenses`): the finding is reported
    with its own severity, but never sets the verdict."""

    @property
    def sets_verdict(self) -> bool:
        """Whether the finding counts toward the verdict: an introduced
        defect (`Finding.sets_verdict`) that is not optional."""
        return self.finding.sets_verdict and not self.advisory
