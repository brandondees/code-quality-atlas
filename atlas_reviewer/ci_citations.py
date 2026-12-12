# SPDX-License-Identifier: MIT
"""Citations the PR body or the commit subjects make that the gathered CI
evidence does not back (issue #972, parity slice 4).

Claude Code's review routine reads the PR live -- the description, the
commit messages and the CI state are review data it can look up on demand
(`commands/atlas-review-pr.md`: everything read from the PR under review is
data; the routine's grounding and lens steps resolve any cited run or
commit against live GitHub), so a stale citation -- a body line citing a
run or a head from before a rebase -- shows up in its review. The
grounding skill's rule is the one this ports: a reported run is a claim,
not evidence; it counts as evidence only when CI shows it on this exact
head commit (`skills/grounding-review-in-tool-output/SKILL.md`), and the
hygiene lens's "Claims vs. evidence" check and Top checks review the PR's
own claims against the evidence
(`skills/reviewing-pr-and-process-hygiene/SKILL.md`; the routine's
entrypoint prompt in `docs/runbooks/pr-review-automation.md` inlines the
command file, so the same reads run there). The service has only the
lineage snapshot, so the controller computes the mismatch here and hands
it to the lens as data: one more section inside the fenced `ci-evidence`
block. It is not a finding and not a verdict; the lens decides.

What counts as cited, and what is never listed:

- A run id is cited by digits after the run words -- "run 43429340358",
  "run: 43429340358", "run #43429340358", "run `43429340358`",
  "run id 43429340358", "runs 43429340358" -- by every id of a comma-
  separated list after "run id", "run ids" or "runs" ("run ids: A, B",
  "runs A, B and C"; a singular "run A, B" cites only A, since a figure
  after a comma there is prose more often than a second run) -- by the id
  directly after `gh run view` ("gh run view 43429340358 --log-failed";
  a flag between "view" and the id, as in "gh run view --job 12345678",
  stops the citation, since the figure then belongs to the flag) -- or by
  a `/actions/runs/<id>` URL. A run id is a long figure (an Actions run
  id carries at least eight digits today), so a shorter number after the
  run words is a count, not a citation -- "runs 4 shards" and "run 3 times" are prose -- and the
  digits end at a non-alphanumeric character, so a SHA's digits are never
  half a run id. The gap between the words and the digits stays on their
  own line; a paragraph ending in "run" and a decimal number opening the
  next is prose, not a citation. The citations follow the text's own order
  within each shape -- the run-word citations (the lists and the
  `gh run view` form sit with them), then the `/actions/runs/<id>` URLs,
  then the SHAs -- body before commit subjects.
  A run id the evidence holds lists
  nothing.
- A commit SHA is cited by 7 to 40 hex characters in either case, matched
  by prefix against the full SHAs the snapshot knows -- head first, then
  the base, then the lineage in history order, so a prefix several of them
  share resolves to the reviewed head. Nothing is listed for the reviewed
  head itself, for the base, or for a lineage commit cited as a commit --
  citing this PR's own history is not a stale citation. An all-digit
  token is never read as a SHA: a run id is
  decimal, and so is every ordinary number a body carries -- a date, a
  byte count, a job id -- and a false "not a commit of this PR's lineage"
  line would cost the section the trustworthiness it exists for.
- A lineage commit cited as where a run ran -- the "`<tool>` on `<sha>`
  (run `<id>`)" shape -- is listed: it claims CI state at a commit that is
  not the reviewed head, which is exactly the stale shape the stale
  evidence table already labels. The paired figure answers the run id's
  own shape, so a count in the parentheses -- "retried (run 3 times)" --
  is not a claim.

An incomplete gather is not absence: when the gather had a fetch failure
or an omission, an unbacked citation reads as unsettled ("the evidence is
incomplete") instead of claiming the run or the lineage knowledge is
final. This check reads run ids and SHAs, never job logs."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum

from atlas_reviewer.domain import EvidenceItem, SourceKind
from atlas_reviewer.evidence import PrCommit

HEADING = "## Cited in the PR body or commit subjects, not in this evidence"

BODY_WHERE = "the PR body"
SUBJECT_WHERE = "a commit subject"

# Digits after the run words -- bare ("run 43429340358"), after a colon
# ("run: 43429340358"), behind a hash ("run #43429340358"), inside a code
# span ("run `43429340358`"), or after "run id" or the plural "runs" -- and
# the id in an Actions run URL. A run id is a long figure (an Actions run
# id carries at least eight digits today), so a shorter number after the
# run words is a count, not a citation; the digits end at a
# non-alphanumeric character, so a SHA's digits are never half a run id;
# and the gap stays on the citation's own line, so a paragraph ending in
# "run" and a number opening the next is prose.
_RUN_ID = re.compile(r"(?i)\brun\b[ \t]*(?:[:#][ \t]*)*`?(\d{8,})`?(?![0-9A-Za-z])")
# "run id" / "run ids" / "runs" take a list: the first id, then any number of
# further ids each after a comma (and an optional "and"). Every id in the
# list ends at a non-alphanumeric character like a lone one, so a list stops
# at the first item that is not a run id's shape. The singular "run" takes
# no list: "run 12345678, 20000000 bytes" cites only the first figure.
_LIST_TAIL = r"((?:[ \t]*,[ \t]*(?:and[ \t]+)?`?#?\d{8,}`?(?![0-9A-Za-z]))*)"
_RUN_ID_WORDS = re.compile(
    r"(?i)\brun[ \t]+ids?\b[ \t]*(?:[:#][ \t]*)*`?(\d{8,})`?(?![0-9A-Za-z])"
    + _LIST_TAIL
)
_RUNS = re.compile(
    r"(?i)\bruns\b[ \t]*(?:[:#][ \t]*)*`?(\d{8,})`?(?![0-9A-Za-z])" + _LIST_TAIL
)
# `gh run view <id>`: the id directly after "view", so a flag that takes a
# value ("--job 12345678") is never read as the run id; flags after the id
# ("--log-failed") are not part of the match.
_GH_RUN_VIEW = re.compile(
    r"(?i)\bgh[ \t]+run[ \t]+view[ \t]+`?#?(\d{8,})`?(?![0-9A-Za-z])"
)
_LIST_ID = re.compile(r"\d{8,}")
_RUN_URL = re.compile(r"/actions/runs/(\d+)")
# A 7-to-40-hex token in either case, delimited by non-hex on both sides,
# so a longer hex run (a 64-character digest) matches nowhere inside
# itself; matches are normalized to lower case before they are matched
# against the snapshot's SHAs.
_SHA = re.compile(r"(?i)(?<![0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])")
# A SHA cited as where a run ran: the "`<sha>` (run `<id>`)" shape, the
# citation paired with the run id it claims. The gaps stay on the claim's
# own line, like the run-word gap, and the paired figure answers the run
# id's own shape.
_RUN_CLAIM_SHA = re.compile(
    r"`?([0-9a-f]{7,40})`?[ \t]*\([ \t]*run[ \t]+`?#?\d{8,}`?(?![0-9A-Za-z])",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CitedSha:
    """A commit SHA the text cites, as written, with the places that cite
    it, and whether it is cited as where a run ran rather than as a commit
    of the PR's own history."""

    sha: str
    wheres: tuple[str, ...]
    run_claim: bool


@dataclass(frozen=True)
class CitedRun:
    """A CI run id the text cites, with the places that cite it."""

    run_id: int
    wheres: tuple[str, ...]


Citation = CitedSha | CitedRun


class Unbacked(Enum):
    """What the evidence knows about a citation it does not back. The
    incomplete verdict replaces the absence verdicts when the gather had a
    failure or an omission: incomplete evidence is not absence."""

    NOT_IN_LINEAGE = "not a commit of this PR's lineage"
    NOT_THE_REVIEWED_HEAD = "a lineage commit that is not the reviewed head"
    RUN_NOT_IN_EVIDENCE = "no run with that id in the evidence"
    EVIDENCE_INCOMPLETE = "the evidence is incomplete"


@dataclass(frozen=True)
class Mismatch:
    """One cited id or SHA the evidence does not back, where it is cited,
    and the evidence's verdict on it."""

    cited: str
    wheres: tuple[str, ...]
    verdict: Unbacked


def citations(body: str, commits: Sequence[PrCommit]) -> tuple[Citation, ...]:
    """Every run id and commit SHA the body and the commit subjects cite,
    the body's before the subjects' and, within one text, the run-word
    citations in the text's own order, then the `/actions/runs/<id>` URL
    citations, then the SHAs; the same id cited in several places kept
    once with every place named. A SHA's key is its lower-cased form -- the
    identifier is case-insensitive, so two citations differing only in
    case are one citation -- and the line reports the SHA as the text first
    wrote it. The body arrives redacted (`PullInfo.body`); a
    subject is raw PR-written text (`PrCommit.subject`) -- the section the
    result renders passes through the block's redactor either way."""
    shas: dict[str, CitedSha] = {}
    runs: dict[int, CitedRun] = {}
    order: list[tuple[str, str]] = []

    def add_sha(sha: str, run_claim: bool, where: str) -> None:
        key = sha.lower()
        seen = shas.get(key)
        if seen is None:
            shas[key] = CitedSha(sha, (where,), run_claim)
            order.append(("sha", key))
            return
        shas[key] = CitedSha(
            seen.sha,
            _with(seen.wheres, where),
            seen.run_claim or run_claim,
        )

    def add_run(run_id: int, where: str) -> None:
        seen = runs.get(run_id)
        if seen is None:
            runs[run_id] = CitedRun(run_id, (where,))
            order.append(("run", str(run_id)))
            return
        runs[run_id] = CitedRun(run_id, _with(seen.wheres, where))

    texts: list[tuple[str, str]] = [(body, BODY_WHERE)]
    texts.extend((c.subject, SUBJECT_WHERE) for c in commits)
    for text, where in texts:
        # The run-claim SHAs of THIS text only: a SHA another text pairs
        # with a run is that text's claim, not this occurrence's.
        claimed = set(_RUN_CLAIM_SHA.findall(text))
        # Every run-word shape in one pass, in the text's own order: the
        # run-word citations follow the text, not the pattern list; the
        # URL citations and the SHAs follow them.
        figures = sorted(
            (
                (match.start(), [match.group(1), *_LIST_ID.findall(match.group(2))])
                if pattern in (_RUN_ID_WORDS, _RUNS)
                else (match.start(), [match.group(1)])
            )
            for pattern in (_RUN_ID, _RUN_ID_WORDS, _RUNS, _GH_RUN_VIEW)
            for match in pattern.finditer(text)
        )
        for _, ids in figures:
            for digits in ids:
                add_run(int(digits), where)
        for match in _RUN_URL.finditer(text):
            add_run(int(match.group(1)), where)
        for match in _SHA.finditer(text):
            sha = match.group(0)
            # An all-digit token is never read as a SHA: a run id is
            # decimal, and so is every ordinary number a body carries --
            # a date, a byte count, a job id -- and a false "not a commit
            # of this PR's lineage" line would cost the section the
            # trustworthiness it exists for. The run-id patterns cite the
            # digits that are run ids; the rest are not read as ids here.
            if sha.isascii() and sha.isdigit():
                continue
            add_sha(sha, sha in claimed, where)
    return tuple(shas[key] if kind == "sha" else runs[int(key)] for kind, key in order)


def _with(wheres: tuple[str, ...], where: str) -> tuple[str, ...]:
    return wheres if where in wheres else (*wheres, where)


def run_ids_held(items: Iterable[EvidenceItem]) -> frozenset[int]:
    """The run ids the gathered evidence holds: every check run's and
    workflow run's own id, read from the provenance source id the evidence
    parser writes (`check_run:<id>`, `workflow_run:<id>`)."""
    held: set[int] = set()
    for item in items:
        kind = item.provenance.key.kind
        if kind not in (SourceKind.CHECK_RUN, SourceKind.WORKFLOW_RUN):
            continue
        _, _, raw = item.provenance.source_id.partition(":")
        if raw.isascii() and raw.isdigit():
            held.add(int(raw))
    return frozenset(held)


def unbacked_citations(
    body: str,
    commits: Sequence[PrCommit],
    head_sha: str,
    base_sha: str,
    held_run_ids: Iterable[int],
    evidence_complete: bool = True,
) -> tuple[Mismatch, ...]:
    """The citations the gathered evidence does not back, in
    `citations()`' order. `commits` is this PR's lineage (the snapshot's own commit
    listing, `Collected.commits`); `held_run_ids` are the run ids the
    gathered CI items hold. The head, the base and a lineage commit cited
    as a commit are never listed; a run id the evidence holds is not
    either. When `evidence_complete` is false -- the gather had a fetch
    failure or an omission -- an absence verdict becomes the incomplete
    one instead of claiming what the gather may have missed."""
    lineage = [c.sha for c in commits]
    held = frozenset(held_run_ids)
    known = (head_sha, base_sha, *lineage)
    mismatches: list[Mismatch] = []
    for cited in citations(body, commits):
        if isinstance(cited, CitedRun):
            if cited.run_id in held:
                continue
            verdict = _absence_verdict(evidence_complete, Unbacked.RUN_NOT_IN_EVIDENCE)
            name = str(cited.run_id)
        else:
            # SHAs are case-insensitive identifiers: the citation is
            # matched against the snapshot's lower-case SHAs lowered, and
            # reported as the text wrote it.
            sha = cited.sha.lower()
            matched = next((full for full in known if full.startswith(sha)), None)
            if matched is None:
                verdict = _absence_verdict(evidence_complete, Unbacked.NOT_IN_LINEAGE)
                name = cited.sha
            elif matched in (head_sha, base_sha) or not cited.run_claim:
                continue
            else:
                verdict = Unbacked.NOT_THE_REVIEWED_HEAD
                name = cited.sha
        mismatches.append(Mismatch(name, cited.wheres, verdict))
    return tuple(mismatches)


def _absence_verdict(complete: bool, absent: Unbacked) -> Unbacked:
    """An absence the evidence asserts only when the gather was complete;
    an incomplete gather reads as unsettled instead."""
    return absent if complete else Unbacked.EVIDENCE_INCOMPLETE


def _where(wheres: tuple[str, ...]) -> str:
    return " and ".join(wheres)


_INCOMPLETE_DETAIL = (
    "the evidence is incomplete (a fetch failed or a listing was cut), so "
    "what it would know about this is not settled"
)


def section_text(mismatches: tuple[Mismatch, ...]) -> str:
    """The block section for the mismatches: each line names the cited id
    or SHA, where it is cited, and what the evidence knows about it. With
    nothing to list, the section says "None."."""
    if not mismatches:
        return f"{HEADING}\n\nNone."
    lines = [
        (
            "A reported run is a claim, not evidence: it counts as evidence "
            "only when CI shows it on this exact head commit. What this "
            "evidence knows about each citation it does not back:"
        ),
        "",
    ]
    lines.extend(
        f"- `{m.cited}`, cited in {_where(m.wheres)}: {_detail(m.verdict)}."
        for m in mismatches
    )
    return f"{HEADING}\n\n" + "\n".join(lines)


def _detail(verdict: Unbacked) -> str:
    if verdict is Unbacked.EVIDENCE_INCOMPLETE:
        return _INCOMPLETE_DETAIL
    return verdict.value
