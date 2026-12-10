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

import json
import shutil

from atlas_reviewer.ci_block import (
    SOURCE as CI_SOURCE,
)
from atlas_reviewer.ci_block import ci_block
from atlas_reviewer.ci_citations import (
    HEADING,
    run_ids_held,
    section_text,
    unbacked_citations,
)
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent, SourceKind
from atlas_reviewer.evidence import PrCommit, parse_pull
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.redact import Redactor
from atlas_reviewer.tests import helpers
from atlas_reviewer.tests.helpers import FIXTURE

PR661 = FIXTURE.parent / "pr661"
HEAD_661 = "28854775e5965eb554b368cc3a543969a635b681"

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
        f"`gate` on `{OTHER_SHA[:8]}` (run {STALE_RUN}).",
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


def test_the_same_sha_in_two_cases_is_one_citation():
    """A SHA cited twice differing only in case is one SHA: one line, not
    two (the mutant that keys the citations by the text as written lists
    the same identifier once per case and fails here)."""
    text = _section(f"`gate` on `{STALE_SHA.upper()}` failed; see `{STALE_SHA}` too.")
    assert text.count("not a commit of this PR's lineage") == 1
    assert f"`{STALE_SHA.upper()}`, cited in the PR body" in text


def test_a_run_claim_does_not_span_lines():
    """The claim shape -- a SHA immediately followed by its run figure --
    stays on one line: a paragraph carrying the SHA and the next opening
    with a run figure is a plain citation of the commit, not a claim about
    where a run ran, while the same claim on one line is one (the mutant
    that lets the claim's gap span newlines names the lineage commit for
    the split shape and fails here)."""
    split = _section(
        f"`gate` on `{OTHER_SHA[:8]}`\n\n(run {STALE_RUN})",
        commits=_commits((OTHER_SHA, "Keep the round log")),
    )
    assert "a lineage commit that is not the reviewed head" not in split
    whole = _section(
        f"`gate` on `{OTHER_SHA[:8]}` (run {STALE_RUN})",
        commits=_commits((OTHER_SHA, "Keep the round log")),
    )
    assert "a lineage commit that is not the reviewed head" in whole


def test_a_count_in_a_run_claim_shape_is_not_a_claim():
    """A count in parentheses some words after a SHA -- "retried (run 3
    times)" -- is neither a run citation nor a claim about where a run
    ran: the count is not a run id, and it does not sit directly in the
    claim shape (the mutant that loosens the run-id figure's minimum
    cites run 3 and fails here; the claim figure's own minimum is pinned
    by the adjacent shape in the next test)."""
    text = _section(
        f"The rebase commit `{OTHER_SHA[:8]}` was retried (run 3 times).",
        commits=_commits((OTHER_SHA, "Keep the round log")),
    )
    assert text.endswith("None.")


def test_a_short_figure_directly_in_the_claim_shape_is_not_a_claim():
    """A short figure directly in the claim shape -- "`<sha>` (run 42)" --
    is not a claim either: the paired figure answers the run id's own
    shape there too, while an eight-plus-digit figure in the same shape is
    one (the mutant that loosens the claim figure's minimum names the
    lineage commit for the short figure and fails here)."""
    plain = _section(
        f"`gate` on `{OTHER_SHA[:8]}` (run 42).",
        commits=_commits((OTHER_SHA, "Keep the round log")),
    )
    assert plain.endswith("None.")
    claimed = _section(
        f"`gate` on `{OTHER_SHA[:8]}` (run {STALE_RUN}).",
        commits=_commits((OTHER_SHA, "Keep the round log")),
    )
    assert "a lineage commit that is not the reviewed head" in claimed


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
        f"`gate` on `{OTHER_SHA[:8]}` (run {STALE_RUN}).",
        commits=_commits((OTHER_SHA, "Keep the round log")),
        complete=False,
    )
    assert "a lineage commit that is not the reviewed head" in text


def test_run_ids_held_holds_only_check_and_workflow_run_ids():
    """`run_ids_held` holds the check runs' and workflow runs' own ids and
    nothing else: a job's or a log's id is not a run's, and a source id
    that carries no digits holds nothing (the mutant that drops the kind
    filter counts a job's id as a held run; the mutant that drops the
    digit guard crashes on the digitless id; the mutant that splits the
    source id at the wrong place holds the wrong figures)."""
    items = (
        helpers.item(name=str(HELD_RUN), kind=SourceKind.WORKFLOW_RUN),
        helpers.item(name="7002", kind=SourceKind.CHECK_RUN),
        helpers.item(name="9", kind=SourceKind.JOB),
        helpers.item(name="3", kind=SourceKind.WORKFLOW_LOG),
        helpers.item(name="", kind=SourceKind.CHECK_RUN),
    )
    assert run_ids_held(items) == frozenset({HELD_RUN, 7002})


def test_a_job_id_in_the_evidence_does_not_back_a_run_citation():
    """Through the check itself: a body citing a figure the evidence holds
    only as a job's id is not backed -- jobs are not runs (the mutant that
    drops the kind filter silences the citation and fails here)."""
    text = _section(
        "run 90000000 reported green.",
        held=run_ids_held((helpers.item(name="90000000", kind=SourceKind.JOB),)),
    )
    assert (
        "`90000000`, cited in the PR body: no run with that id in the evidence." in text
    )


def test_a_run_cited_as_run_id_is_a_run_citation():
    """ "run id 43429340358" is digits after the run words, not a commit
    SHA (the mutant that drops the "run id" shape reports the id as a
    non-lineage commit and fails here)."""
    text = _section(f"run id {STALE_RUN} failed.")
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )
    assert "not a commit of this PR's lineage" not in text


def test_runs_plural_cites_a_run():
    """ "runs 43429340358" is a run citation the same as the singular (the
    mutant that drops the plural shape reports the id as a commit and
    fails here)."""
    text = _section(f"runs {STALE_RUN} and {HELD_RUN} were tried.")
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the "
        "evidence." in text
    )
    assert "not a commit of this PR's lineage" not in text


def test_a_held_run_cited_as_run_id_lists_nothing():
    """A held run cited as "run id N" or "runs N" is backed like the bare
    form (the mutant that drops either shape lists it and fails here)."""
    for body in (f"run id {HELD_RUN} passed.", f"runs {HELD_RUN} passed."):
        text = _section(body, held=(HELD_RUN,))
        assert text.endswith("None."), body


def test_a_run_citation_does_not_span_lines():
    """The gap between the word "run" and the digits stays on one line:
    "run" ending a paragraph and a decimal number opening the next is
    prose, not a citation (the mutant that lets the gap span newlines
    cites the number and fails here)."""
    text = _section("The gate run\n\n43429340358 was noted earlier.")
    assert text.endswith("None.")


def test_a_verb_run_with_a_count_is_not_a_citation():
    """ "runs 4 shards", "runs 3 times", "run 4 workers", "runs 2x" -- the
    run words used as a verb with a count are prose, and the section's
    lines must all be true; a run id is a long figure, so a short number
    after the run words is never a citation (the mutant that reads any
    digit run after the run words cites the counts and fails here)."""
    for body in (
        "CI runs 4 shards.",
        "the job runs 3 times.",
        "we run 4 workers.",
        "it runs 2x faster.",
        "run 1234567 was tried.",
    ):
        text = _section(body)
        assert text.endswith("None."), body


def test_a_sha_looking_token_after_run_is_not_half_a_run_id():
    """ "run 61273b4f" cites the SHA, not the digits before its first hex
    letter: the run id's digits end at a non-alphanumeric character (the
    mutant that drops the trailing boundary reports run 61273 and fails
    here)."""
    text = _section(f"we run `{STALE_SHA}` in the traces.")
    assert f"`{STALE_SHA}`, cited in the PR body" in text
    assert "`61273`, cited in the PR body" not in text


def test_an_eight_digit_figure_after_the_run_words_is_a_citation():
    """The minimum is the shape line: eight digits or more after the run
    words is a run citation (the mutant that raises the minimum above the
    shape a real run id takes silences it and fails here)."""
    text = _section("run 12345678 was green.")
    assert (
        "`12345678`, cited in the PR body: no run with that id in the evidence." in text
    )


def test_run_digits_that_run_into_letters_are_not_a_citation():
    """The run id's digits end at a non-alphanumeric character: digits that
    run straight into letters are not a run id's ending, so the digit run
    is not cited (the mutant that drops the trailing boundary cites the
    digit run and fails here)."""
    text = _section("run 12345678abc happened.")
    assert "`12345678`, cited in the PR body: no run with that id" not in text


def test_the_citations_keep_first_seen_order_across_the_run_words():
    """The section's lines follow the text's own order across every run
    word shape: a "runs N" cited before a "run M" lists N first (the
    mutant that collects one pattern at a time lists M first and fails
    here)."""
    text = _section(f"runs {STALE_RUN} happened before run {HELD_RUN}.")
    first = text.splitlines()[-2]
    assert first.startswith(f"- `{STALE_RUN}`"), text


def test_the_cross_shape_order_is_run_words_then_urls_then_shas():
    """Within one text the shapes keep their fixed order -- the run-word
    citations, then the `/actions/runs/<id>` URLs, then the SHAs -- not
    the text's own first-seen order; the records say exactly this (the
    mutant that orders every shape by position lists the SHA first and
    fails here)."""
    text = _section(
        f"first sha `{STALE_SHA}`, then run {STALE_RUN}, then a URL at "
        "o/r/actions/runs/99999998, then sha `deadbeef` again.",
        commits=_commits((OTHER_SHA, "Keep the round log")),
    )
    lines = [line for line in text.splitlines() if line.startswith("- `")]
    order = [line.split("`")[1] for line in lines]
    assert order == [STALE_RUN, "99999998", STALE_SHA, "deadbeef"], order


def test_a_run_id_citation_tolerates_gaps_within_its_line():
    """ "run  id N" and "run\tid N" are the "run id N" shape with ordinary
    spacing (the mutant that allows exactly one space misses both and
    fails here)."""
    for body in (f"run  id {STALE_RUN} failed.", f"run\tid {STALE_RUN} failed."):
        text = _section(body)
        assert (
            f"`{STALE_RUN}`, cited in the PR body: no run with that id in "
            "the evidence." in text
        ), body


def test_a_prefix_shared_by_the_head_and_a_lineage_commit_resolves_to_the_head():
    """A cited prefix both the head and a lineage commit share resolves to
    the head first, then the base, then the lineage's history order -- a
    run claim on the shared prefix is a claim about the reviewed head, not
    about the earlier commit (the mutant that reorders the known SHAs
    names the lineage commit and fails here)."""
    twin = HEAD_SHA[:7] + "0" * 33
    text = _section(
        f"`gate` on `{HEAD_SHA[:7]}` (run {HELD_RUN}).",
        commits=_commits((twin, "Keep the round log"), (HEAD_SHA, "At the head")),
        held=(HELD_RUN,),
    )
    assert text.endswith("None.")


def test_a_sha_cited_plainly_and_as_a_run_claim_is_one_run_claim_line():
    """The same SHA cited plainly in the body and as where a run ran in a
    subject is one line naming both places, judged by the strictest of its
    citations -- the run claim merges across the places, it is not the
    first or the last occurrence's alone (the mutant that keeps only the
    first citation's verdict, or drops a place from the where list, fails
    here)."""
    text = _section(
        f"commit `{OTHER_SHA[:8]}` moved the file.",
        commits=_commits(
            (OTHER_SHA, f"Gate on `{OTHER_SHA[:8]}` (run {STALE_RUN})"),
            (HEAD_SHA, "At the head"),
        ),
    )
    assert (
        f"`{OTHER_SHA[:8]}`, cited in the PR body and a commit subject: a "
        "lineage commit that is not the reviewed head." in text
    )


def test_parse_pull_carries_the_base_sha_or_nothing():
    """The base's SHA is boundary-parsed: a full 40-hex id is kept, anything
    else arrives as empty -- the citation check's "the base" (the mutant
    that trusts the payload's field shape fails here)."""
    data = {
        "head": {"sha": HEAD_SHA, "ref": "b"},
        "title": "t",
        "body": "",
        "base": {"ref": "main", "sha": BASE_SHA},
    }
    assert parse_pull(data, Redactor()).base_sha == BASE_SHA
    assert (
        parse_pull(
            {**data, "base": {"ref": "main", "sha": "not-a-sha"}}, Redactor()
        ).base_sha
        == ""
    )
    assert parse_pull({**data, "base": {"ref": "main"}}, Redactor()).base_sha == ""


# --- the committed #661 fixture, through `ci_block` ---


def _pr661_block():
    pull = json.loads((PR661 / "pull.json").read_text())
    pull_info = parse_pull(pull, Redactor())
    event = PrEvent("brandondees/code-quality-atlas", 661, HEAD_661)
    block, _omissions = ci_block(
        event,
        pull["head"]["ref"],
        FixtureGitHub(PR661),
        Redactor(),
        SystemClock(),
        None,
        body=pull_info.body,
        base_sha=pull["base"]["sha"],
    )
    return block


def test_the_pr661_fixture_block_names_the_stale_citations():
    """The offline acceptance: at the #661 fixture head the block names the
    body's stale `61273b4f` and run 43429340358 as cited and not in the
    evidence, inside the fenced block the lenses see (the mutant that never
    appends the section fails here)."""
    block = _pr661_block()
    assert block is not None
    text = block.content.text
    assert HEADING in text
    assert (
        f"`{STALE_SHA}`, cited in the PR body: not a commit of this PR's lineage."
        in text
    )
    assert (
        f"`{STALE_RUN}`, cited in the PR body: no run with that id in the evidence."
        in text
    )


def test_the_pr661_block_leaves_the_head_and_the_base_unlisted():
    """The body also cites the head (`28854775`) and the base it targets
    (`d10fc746`): neither is a stale citation, so neither is listed (the
    mutant that lists every cited SHA fails here)."""
    block = _pr661_block()
    assert block is not None
    section = block.content.text.split(HEADING, 1)[1]
    assert "28854775" not in section
    assert "d10fc746" not in section


def test_an_incomplete_gather_says_so_instead_of_claiming_absence(tmp_path):
    """A gather with a failed listing does not let the section claim
    absence: the incomplete wording replaces the run and lineage verdicts,
    since what the failed listing would have held is unknown (the mutant
    that hardcodes the gather complete claims absence anyway and fails
    here)."""
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURE, fixtures)
    (fixtures / "check-runs.json").unlink()
    pull = json.loads((fixtures / "pull.json").read_text())
    pull["body"] = f"`gate` on `{STALE_SHA}` (run {STALE_RUN})."
    (fixtures / "pull.json").write_text(json.dumps(pull))
    pull_info = parse_pull(pull, Redactor())
    event = json.loads((fixtures / "event.json").read_text())
    block, _omissions = ci_block(
        PrEvent(event["repo"], event["pr_number"], event["head_sha"]),
        pull["head"]["ref"],
        FixtureGitHub(fixtures),
        Redactor(),
        SystemClock(),
        None,
        body=pull_info.body,
    )
    assert block is not None
    text = block.content.text
    assert "the evidence is incomplete" in text
    assert "no run with that id in the evidence" not in text
    assert "not a commit of this PR's lineage" not in text


def test_a_citations_section_that_does_not_fit_is_cut_and_named(tmp_path):
    """The section is covered by the same cap as the rest of the block: a
    body citing more than the room holds truncates the block's end -- where
    the section sits -- and the cut is named (the mutant that appends the
    section after the budget's measure overflows the room silently and
    fails here)."""
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURE, fixtures)
    pull = json.loads((fixtures / "pull.json").read_text())
    cited = " ".join(f"`{i:07x}`" for i in range(0xA00000, 0xA00000 + 400))
    pull["body"] = f"Cited commits: {cited}"
    (fixtures / "pull.json").write_text(json.dumps(pull))
    pull_info = parse_pull(pull, Redactor())
    event = json.loads((fixtures / "event.json").read_text())
    block, omissions = ci_block(
        PrEvent(event["repo"], event["pr_number"], event["head_sha"]),
        pull["head"]["ref"],
        FixtureGitHub(fixtures),
        Redactor(),
        SystemClock(),
        8_000,
        body=pull_info.body,
    )
    assert block is not None
    assert HEADING in block.content.text
    assert any(
        omission.source == CI_SOURCE
        and omission.limit == "model input room"
        and "the end was cut" in omission.detail
        for omission in omissions
    )


def _cited(text: str) -> list[str]:
    """The ids the section lists for a body, in order (the same helper
    shape the order pins read the section with)."""
    return [
        line.split("`")[1]
        for line in _section(text).splitlines()
        if line.startswith("- `")
    ]


def test_every_id_of_a_run_id_list_is_cited():
    """ "run ids: A, B" cites both ids, not only the first (the mutant that
    drops the list tail from the "run ids" shape cites only A and fails
    here)."""
    assert _cited(f"run ids: {STALE_RUN}, 12345678.") == [STALE_RUN, "12345678"]


def test_a_runs_list_cites_each_id_with_and_and_code_spans():
    """ "runs A, B, and C" and "runs `A`, `B`" are lists too (the mutant
    that drops the optional "and" or the code-span tolerance in the tail
    stops the list after the first id and fails here)."""
    assert _cited("runs 11111111, 22222222, and 33333333 failed.") == [
        "11111111",
        "22222222",
        "33333333",
    ]
    assert _cited("runs `11111111`, `22222222`.") == ["11111111", "22222222"]


def test_a_held_id_inside_a_list_lists_nothing_and_a_stale_one_is_named():
    """The held id in the list is backed and the stale second id is named
    (the mutant that cites only the first id lists nothing and fails
    here)."""
    text = _section(f"run ids: {HELD_RUN}, {STALE_RUN}", held=(HELD_RUN,))
    assert f"`{STALE_RUN}`, cited in the PR body: no run with that id" in text
    assert str(HELD_RUN) not in text


def test_a_list_stops_at_an_item_that_is_not_a_run_id():
    """A short figure after the comma ends the list and is not cited, and
    the ids after it are not either (the mutant that skips non-matching
    items cites 33333333 and fails here)."""
    assert _cited("runs 11111111, 4 shards, 33333333.") == ["11111111"]


def test_the_singular_run_takes_no_list():
    """Only "run id(s)" and "runs" take a list: "run 12345678, 20000000
    bytes" cites the first figure only (the mutant that gives the singular
    shape the list tail cites the byte count and fails here)."""
    assert _cited("run 12345678, 20000000 bytes were read.") == ["12345678"]


def test_gh_run_view_cites_the_run_id_and_ignores_trailing_flags():
    """ "gh run view N --log-failed" cites N (the mutant that drops the
    `gh run view` shape cites nothing and fails here)."""
    assert _cited(f"Reproduce with `gh run view {STALE_RUN} --log-failed`.") == [
        STALE_RUN
    ]
    assert _cited(f"gh run view {STALE_RUN}") == [STALE_RUN]


def test_a_gh_run_view_flag_value_is_not_a_run_id():
    """ "gh run view --job 12345678" names a job id, so it is not cited
    (the mutant that lets flags sit between "view" and the figure cites
    the job id and fails here); a short figure after "view" is not a run id
    either."""
    assert _cited("gh run view --job 12345678") == []
    assert _cited("gh run view 1234567") == []


def test_run_list_and_view_citations_keep_the_text_order():
    """A list's ids and a `gh run view` id sort by where they sit in the
    text (the mutant that collects one pattern after another instead of
    sorting lists the "runs" list before the earlier `gh run view` id and
    fails here)."""
    assert _cited("gh run view 22222222 then runs 11111111, 33333333") == [
        "22222222",
        "11111111",
        "33333333",
    ]
