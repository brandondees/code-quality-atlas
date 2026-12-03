# SPDX-License-Identifier: MIT
"""The `ci-evidence` block's citations section (issue #972, parity slice
4): the PR body and the commit subjects can cite a commit SHA or a CI run
id the gathered evidence does not hold -- the #661 fixture's stale
`61273b4f` / run 43429340358 line -- and nothing told a lens. This file
pins the pure half, `ci_citations.py`: what counts as cited, what the
evidence's verdict on an unbacked citation is, and the section's wording.
The wiring into `ci_block` and the offline test on the committed #661
fixture ride on the stack's next PR.

Ported from the Claude Code procedure, which reads live GitHub and so sees
a stale citation on demand:
`commands/atlas-review-pr.md` (the routine reads the PR's description,
commit messages and CI state as review data),
`skills/grounding-review-in-tool-output/SKILL.md` ("A reported run is a
claim, not evidence": a cited run counts as evidence only when CI shows it
on this exact head commit), and
`skills/reviewing-pr-and-process-hygiene/SKILL.md` (the "Claims vs.
evidence" check and the Top checks). The service has only the lineage
snapshot, so the check is the controller's.

Offline only: pure functions over literal text, and no model call, network
call or credential is involved."""

from __future__ import annotations

from atlas_reviewer.ci_citations import (
    HEADING,
    section_text,
    unbacked_citations,
)
from atlas_reviewer.evidence import PrCommit

STALE_SHA = "61273b4f"
STALE_RUN = "43429340358"
HELD_RUN = 43498153209

# A second lineage commit that is not the reviewed head, and the base the
# PR targets, for the skip cases.
OTHER_SHA = "b4e2f9a1c6d304857b6e2f9a1c6d304857b6e2f9"
BASE_SHA = "9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a291807"
HEAD_SHA = "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4"


def _commits(*pairs: tuple[str, str]) -> tuple[PrCommit, ...]:
    return tuple(PrCommit(sha, subject) for sha, subject in pairs)


def _section(
    body: str,
    commits: tuple[PrCommit, ...] = (),
    head: str = HEAD_SHA,
    base: str = "",
    held: tuple[int, ...] = (),
    complete: bool = True,
) -> str:
    return section_text(
        unbacked_citations(body, commits, head, base, held, evidence_complete=complete)
    )


def test_a_body_with_no_citations_says_none():
    """Nothing cited, nothing listed: the section still stands and says
    "None." (the mutant that drops the empty case's wording hides the
    section's meaning from a lens reading the block)."""
    text = _section("Fixes #7\n\nRounds each line discount before summing.\n")
    assert text.startswith(HEADING)
    assert text.endswith("None.")


def test_citing_the_head_by_full_sha_or_by_a_prefix_lists_nothing():
    """The head itself is what the block is evidence for: a body citing it
    whole or by a 7-character prefix names nothing (the mutant that drops
    the head from the known SHAs lists the head and fails here)."""
    for cited in (HEAD_SHA, HEAD_SHA[:7]):
        text = _section(f"`gate` passed on `{cited}`.")
        assert text.endswith("None."), cited


def test_citing_the_base_or_a_lineage_commit_as_a_commit_lists_nothing():
    """A lineage commit cited as a commit is this PR's own history, and the
    base is where it targets: neither is a stale citation (the mutant that
    drops the lineage-skip lists every cited lineage commit and fails
    here)."""
    body = (
        f"This pull request targets `main` at `{BASE_SHA[:8]}`. The rebase "
        f"(commit `{OTHER_SHA[:8]}`) keeps the round log on both paths."
    )
    text = _section(
        body,
        commits=_commits((OTHER_SHA, "Keep the round log on both paths")),
        base=BASE_SHA,
    )
    assert text.endswith("None.")


def test_a_run_id_the_evidence_holds_lists_nothing():
    """A run the evidence holds is backed: citing it names nothing -- by
    the word, after a colon, or by URL -- and the same digits are never
    also read as a SHA citation (the mutant that drops the held-run skip
    lists every cited run and fails here)."""
    text = _section(
        f"`gate` on `{HEAD_SHA[:8]}` (run {HELD_RUN}). Another run: "
        f"{HELD_RUN} again, and o/r/actions/runs/{HELD_RUN}.",
        held=(HELD_RUN,),
    )
    assert text.endswith("None.")


def test_a_citation_the_evidence_does_not_hold_is_named():
    """The #661 shape: a body citing a SHA outside the PR's lineage and a
    run id the evidence does not hold; each line names the id, where it is
    cited, and what the evidence knows (the mutant that swaps the
    not-in-lineage wording for the held case's silence fails here)."""
    text = _section(
        f"`gate` on `{STALE_SHA}` (run {STALE_RUN}).",
        commits=_commits((HEAD_SHA, "Pass the round log through the trace wrapper")),
        held=(HELD_RUN,),
    )
    assert (
        f"`{STALE_SHA}`, cited in the PR body: not a commit of this PR's "
        "lineage." in text
    )
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )


def test_a_lineage_commit_cited_as_where_a_run_ran_is_named():
    """A lineage commit cited as the commit a run ran on is a claim about
    CI state at a commit that is not the reviewed head -- stale even though
    the commit is this PR's own (the mutant that treats every lineage
    citation as a plain commit mention fails here)."""
    text = _section(
        f"`gate` on `{OTHER_SHA[:8]}` (run 1234567).",
        commits=_commits(
            (OTHER_SHA, "Keep the round log on both paths"),
            (HEAD_SHA, "Pass the round log through the trace wrapper"),
        ),
        held=(HELD_RUN,),
    )
    assert (
        f"`{OTHER_SHA[:8]}`, cited in the PR body: a lineage commit that is "
        "not the reviewed head." in text
    )


def test_a_plain_citation_of_the_same_lineage_commit_stays_unlisted():
    """The same SHA cited as a commit -- not as where a run ran -- is the
    ordinary history mention the skip case keeps quiet (the mutant that
    drops the run-claim distinction lists both and fails here)."""
    text = _section(
        f"The rebase (commit `{OTHER_SHA[:8]}`) keeps the log on both paths.",
        commits=_commits((OTHER_SHA, "Keep the round log on both paths")),
    )
    assert text.endswith("None.")


def test_a_citation_in_a_commit_subject_is_named_as_one():
    """Commit subjects are PR-written too; a stale citation there is named
    with its own where (the mutant that reads only the body fails here)."""
    text = _section(
        "`gate` is green.",
        commits=_commits((OTHER_SHA, f"Gate on `{STALE_SHA}` (run {STALE_RUN})")),
        held=(HELD_RUN,),
    )
    assert (
        f"`{STALE_SHA}`, cited in a commit subject: not a commit of this "
        "PR's lineage." in text
    )
    assert (
        f"`{STALE_RUN}`, cited in a commit subject: no run with that id in "
        "the evidence." in text
    )


def test_a_citation_in_both_places_names_both():
    """One citation cited in the body and in a subject is one line naming
    both places (the mutant that dedupes by dropping one where fails
    here)."""
    text = _section(
        f"pre-rebase head `{STALE_SHA}`",
        commits=_commits((OTHER_SHA, f"Gate on `{STALE_SHA}`")),
    )
    assert (
        f"`{STALE_SHA}`, cited in the PR body and a commit subject: not a "
        "commit of this PR's lineage." in text
    )


def test_an_actions_runs_url_cites_a_run_id():
    """A `/actions/runs/<id>` URL is a run citation the same as the word
    (the mutant that drops the URL pattern fails here)."""
    text = _section(f"Recorded at https://github.com/o/r/actions/runs/{STALE_RUN}.")
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )


def test_a_run_id_after_a_colon_is_still_cited():
    """ "run: 43429340358" is digits after the word "run" the same as the
    bare form (the mutant that only reads the space form fails here)."""
    text = _section(f"`gate` is green (run: {STALE_RUN}).")
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )


def test_a_backticked_run_id_is_cited_as_a_run():
    """ "run `43429340358`" -- the id inside a code span, the shape the
    module's own claim example shows -- is a run citation, never a SHA
    (the mutant that only reads the bare form reports the id as a
    non-lineage commit and fails here)."""
    text = _section(f"run `{STALE_RUN}` failed.")
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )
    assert "not a commit of this PR's lineage" not in text


def test_a_backticked_run_id_in_a_run_claim_keeps_both_verdicts():
    """The "`<tool>` on `<sha>` (run `<id>`)" shape with the id backticked:
    the SHA keeps its verdict and the id is judged as a run, not read as a
    second SHA citation (the mutant that drops the backticked form from the
    run-id patterns fails here)."""
    text = _section(
        f"`gate` on `{STALE_SHA}` (run `{STALE_RUN}`).",
        commits=_commits((HEAD_SHA, "Pass the round log through the trace wrapper")),
        held=(HELD_RUN,),
    )
    assert (
        f"`{STALE_SHA}`, cited in the PR body: not a commit of this PR's "
        "lineage." in text
    )
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )


def test_a_held_backticked_run_id_lists_nothing():
    """A backticked run id the evidence holds is backed like a bare one
    (the mutant that drops the backticked form lists it and fails
    here)."""
    text = _section(f"`gate` passed (run `{HELD_RUN}`).", held=(HELD_RUN,))
    assert text.endswith("None.")


def test_a_decimal_number_that_is_not_a_run_citation_is_not_a_sha():
    """An ordinary decimal number -- a date, a byte count -- is never a
    commit SHA: the block's lines must be trustworthy, and a 7-plus-digit
    number is a run id's shape, not a SHA's (the mutant that reads
    all-digit tokens as SHAs lists both and fails here)."""
    text = _section("Updated on 20261203; the cap is 1048576 bytes.")
    assert text.endswith("None.")


def test_a_job_id_in_a_runs_url_is_not_a_sha():
    """The job id in an Actions run URL is a job, not a run and not a
    commit: only the run id is cited (the mutant that reads all-digit
    tokens as SHAs lists the job id and fails here)."""
    text = _section(f"o/r/actions/runs/{STALE_RUN}/job/123456789")
    assert f"`{STALE_RUN}`, cited in the PR body" in text
    assert "123456789" not in text


def test_an_uppercase_sha_citation_is_matched():
    """SHAs are matched case-insensitively, as the identifiers are
    case-insensitive: an uppercase citation of the head lists nothing, and
    an uppercase citation of nothing known is listed as written (the
    mutant that matches lowercase only silently misses both)."""
    assert _section(f"`gate` passed on `{HEAD_SHA[:8].upper()}`.").endswith("None.")
    text = _section(f"`gate` on `{STALE_SHA.upper()}` failed.")
    assert f"`{STALE_SHA.upper()}`, cited in the PR body" in text


def test_a_gather_failure_says_the_evidence_is_incomplete():
    """Incomplete evidence is not absence: when the gather had a fetch
    failure or an omission, an unbacked citation reads as unsettled, not
    as absent (the mutant that claims absence anyway fails here)."""
    body = f"`gate` on `{STALE_SHA}` (run {STALE_RUN})."
    complete = _section(body, held=(HELD_RUN,))
    incomplete = _section(body, held=(HELD_RUN,), complete=False)
    assert "no run with that id in the evidence" in complete
    assert "no run with that id in the evidence" not in incomplete
    assert "the evidence is incomplete" in incomplete
    assert f"`{STALE_SHA}`, cited in the PR body" in incomplete


def test_incomplete_evidence_keeps_the_known_lineage_commit():
    """A lineage commit cited as where a run ran is known from the snapshot
    itself, so the incomplete gather does not unsettle it (the mutant that
    blanks every line under an incomplete gather fails here)."""
    text = _section(
        f"`gate` on `{OTHER_SHA[:8]}` (run 1234567).",
        commits=_commits((OTHER_SHA, "Keep the round log")),
        complete=False,
    )
    assert "a lineage commit that is not the reviewed head" in text
