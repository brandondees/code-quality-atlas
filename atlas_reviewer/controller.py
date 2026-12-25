# SPDX-License-Identifier: MIT
"""The trusted controller: one PR event in, one review draft out.

It is the only component holding credentials (inside the GitHub, Sprites
and model adapters it is handed). Untrusted data flows one way: fetched,
redacted, fenced into the prompt, rendered into the draft. Nothing here
writes to GitHub.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal

from atlas_reviewer.budget import CallLimits, prompt_token_room
from atlas_reviewer.call_facts import report_call
from atlas_reviewer.classify import classify, not_rerun_failures
from atlas_reviewer.committed_secrets import DiffSecrets, scan_diff
from atlas_reviewer.conversation import (
    Conversation,
    ConversationBudget,
    build_conversation,
    fetch_remarks,
    picker_block,
)
from atlas_reviewer.diffs import (
    UNPARSED_PATH,
    DiffPart,
    DiffSelection,
    FileDiff,
    describe_by_risk,
    diff_paths,
    fit_diff,
    risk_tier,
)
from atlas_reviewer.domain import (
    CleanupStatus,
    Evidence,
    EvidenceItem,
    Missing,
    Omission,
    PrEvent,
    RunnerReport,
    RunnerStatus,
    SourceKey,
    SourceKind,
)
from atlas_reviewer.draft import (
    DraftInput,
    NarrativeFailure,
    PartNarrative,
    render_draft,
    render_evidence,
)
from atlas_reviewer.evidence import DETAIL_CHARS, PullInfo, parse_pull, tool_evidence
from atlas_reviewer.gather import Collected, IngestConfig, gather_ci
from atlas_reviewer.groups import Link
from atlas_reviewer.instrumented import InstrumentedGitHub
from atlas_reviewer.lenses import LensLibrary, plan_lenses
from atlas_reviewer.linked_issues import left_out_note
from atlas_reviewer.notes import ControllerFacts, controller_notes, quote_untrusted
from atlas_reviewer.picker import (
    Depth,
    LensSelection,
    picker_instructions,
    select_lenses,
    shape_facts,
)
from atlas_reviewer.ports import (
    BoundaryError,
    ByokRefusedError,
    Clock,
    GitHubReader,
    KeyRefusedError,
    Narrative,
    PickRequest,
    ReviewHarness,
    ReviewRequest,
    RunnerLedger,
    SpritesApi,
)
from atlas_reviewer.prompt import RepoText, UntrustedBlock
from atlas_reviewer.redact import RedactedText, Redactor
from atlas_reviewer.runner import (
    DEFAULT_TOOLS,
    FIRST_FRAME_BUDGET_S,
    RunnerJob,
    ToolResult,
    ToolSpec,
    run_disposable,
)
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits
from atlas_reviewer.stops import raise_if_stopped
from atlas_reviewer.tarball_filter import strip_unreviewable_binaries
from atlas_reviewer.telemetry import Telemetry
from atlas_reviewer.verdict import (
    FileCoverage,
    ReviewEvent,
    Unreviewed,
    Verdict,
    combine,
    decide,
    proposed_event,
)

MAX_MODEL_CALLS = 3
PROMPT_TOKEN_ROOM = prompt_token_room(CallLimits())
# A part can never hold more than the whole prompt room: the token bound
# counts at least one token per UTF-8 byte. Each review then shrinks parts
# to what fits beside its measured prompt (`_fit`).
DEFAULT_DIFF_CHARS_PER_CALL = PROMPT_TOKEN_ROOM
MIN_DIFF_CHARS_PER_CALL = 1_000
MAX_LISTED_PATHS = 100
MAX_PICKER_PATHS = 500


@dataclass(frozen=True)
class ReviewConfig:
    expected: tuple[SourceKey, ...] = ()
    include_issues: bool = False
    deadline_s: float = 600.0
    tools: tuple[ToolSpec, ...] = DEFAULT_TOOLS
    # The source archive's limits, built from the environment by
    # `source_limits`: `max_archive_bytes` is the cap the pre-runner
    # check refuses over (D39's defense, now the configured one), and
    # the same object re-holds the unpack caps inside the runner.
    unpack: UnpackLimits = DEFAULT_UNPACK
    ingest: IngestConfig = field(default_factory=IngestConfig)
    mode: str = "live"
    model_calls: int = MAX_MODEL_CALLS
    diff_chars_per_call: int = DEFAULT_DIFF_CHARS_PER_CALL
    first_frame_s: float = FIRST_FRAME_BUDGET_S
    depth: Depth = Depth.REVIEW
    prompt_tokens: int = PROMPT_TOKEN_ROOM
    conversation: ConversationBudget = field(default_factory=ConversationBudget)

    def __post_init__(self) -> None:
        """`model_calls` covers the lens picker's call (unless the depth is
        triage or only one call is allowed) and one call per diff part, and
        retries come out of the same cap (the provider's
        `CallLimits.max_calls`), so a retry can leave a later part unreviewed."""
        if not 1 <= self.model_calls <= MAX_MODEL_CALLS:
            raise ValueError(f"model calls must be 1 to {MAX_MODEL_CALLS}")
        if self.diff_chars_per_call < MIN_DIFF_CHARS_PER_CALL:
            raise ValueError(
                f"diff characters per call must be at least {MIN_DIFF_CHARS_PER_CALL}"
            )
        for label, seconds in (
            ("deadline", self.deadline_s),
            ("first-frame", self.first_frame_s),
        ):
            if not (math.isfinite(seconds) and seconds > 0):
                raise ValueError(f"{label} seconds must be a positive finite number")


@dataclass(frozen=True)
class Deps:
    github: GitHubReader
    sprites: SpritesApi
    ledger: RunnerLedger
    harness: ReviewHarness
    clock: Clock
    redactor: Redactor
    runner_name: Callable[[], str]
    lenses: LensLibrary = field(default_factory=LensLibrary)
    telemetry: Telemetry | None = None


@dataclass(frozen=True)
class ReviewOutcome:
    draft: str
    verdict: Verdict


def review(event: PrEvent, deps: Deps, config: ReviewConfig) -> str:
    return run_review(event, deps, config).draft


def run_review(event: PrEvent, deps: Deps, config: ReviewConfig) -> ReviewOutcome:
    telemetry = deps.telemetry or Telemetry(
        deps.clock, scrub=lambda text: deps.redactor(text).text
    )
    deps = replace(
        deps, github=InstrumentedGitHub(deps.github, telemetry), telemetry=telemetry
    )
    pull = parse_pull(
        deps.github.get_pull(event.repo, event.pr_number),
        deps.redactor,
        config.conversation.body_chars,
        event.repo,
    )
    collected = Collected(notes=_head_notes(event, pull))
    gather_ci(
        event,
        pull.head_ref,
        deps.github,
        deps.clock.now,
        deps.redactor,
        config.ingest,
        collected,
    )
    runner, tool_results = _run_tools(event, deps, config, collected, telemetry)
    # A stop held across the final delete ends the review here, after
    # cleanup and before any further GitHub or model work.
    raise_if_stopped()
    evidence = classify(
        event.head_sha, collected.items, config.expected, collected.failures
    )
    diff = _fetch_diff(event, pull, deps, collected)
    # Flagged before the notes are quoted: quote_untrusted and the draft's
    # table cells encode `|`, `\` and backticks, and a scrub after that
    # encoding cannot find the value.
    flagged = () if diff is None else diff.secrets.values
    scrubber = replace(deps.redactor, flagged=flagged)
    scrub = lambda text: scrubber(text).text
    conversation = _conversation(event, pull, deps, config, collected, scrub=scrub)
    collected.notes.extend(_not_rerun_notes(evidence, scrub=scrub))
    issues = _issue_blocks(event, pull, deps, config, collected, scrub=scrub)
    picker_refusal: KeyRefusedError | None = None
    try:
        lenses = _select_lenses(event, pull, diff, deps, config, telemetry, scrub=scrub)
    except KeyRefusedError as exc:
        # The picker's call was refused (D92): the review stops with no
        # lens plan and no part narrated, and the outcome is the error the
        # fixed cause names -- the critical-tier fallback would spend a
        # lens plan, and every part after it, on a key that cannot serve
        # any of it.
        lenses = LensSelection(
            (),
            "the lens picker's model call was refused; the review stopped "
            "before any part was narrated",
            used_call=False,
            skipped="",
        )
        picker_refusal = exc
    collected.notes.extend(n for n in (lenses.note,) if n)
    base = _Base(
        event,
        UntrustedBlock("pull-request", conversation.text),
        tuple(issues),
        evidence,
        ControllerFacts(
            runner,
            tuple(t.name for t in config.tools),
            tool_results,
            tuple(collected.omissions),
            plan_lenses(deps.lenses, lenses.choices, config.depth.limit),
            tuple(collected.notes),
        ),
        tuple(collected.links),
        deps.redactor,
        () if diff is None else diff.paths,
        tuple(c.sha for c in collected.commits),
    )
    calls = config.model_calls - int(lenses.used_call)
    selection = None if diff is None else _fit(diff.text, calls, base, deps, config)
    parts: tuple[PartNarrative, ...]
    refusal: KeyRefusedError | None
    if picker_refusal is not None:
        # The picker's refusal already stopped the review: no part is
        # narrated on a key that refused the plan's own call.
        parts, refusal = (), picker_refusal
    else:
        parts, refusal = _narrate_parts(base, selection, deps, telemetry)
    secrets = None if diff is None else diff.secrets
    dropped = _dropped(base, selection)
    verdict = decide(
        _proposed(parts),
        _file_coverage(
            selection,
            parts,
            dropped,
            listed=len(base.diff_paths),
            changed=None if diff is None else diff.changed_files,
            prior=None if diff is None else diff.prior_changed_files,
        ),
    )
    # The model saw the diff unredacted. The same values are scrubbed from
    # the draft, each untrusted string before it is encoded.
    draft = render_draft(
        DraftInput(
            event=event,
            mode=config.mode,
            title=pull.title.text,
            evidence=evidence,
            links=base.links,
            controller_notes=(
                *_notes(base, selection, scrub=scrub),
                *_coverage_lines(selection, parts, dropped, verdict.coverage),
                *_secret_note(secrets),
            ),
            secrets=None if secrets is None else secrets.findings,
            lenses=base.facts.lenses.uses,
            narratives=parts,
            omissions=(
                *_omissions(base, selection, scrub=scrub),
                *_unreviewed_parts(selection, parts, scrub=scrub),
            ),
            model_usage=deps.harness.usage_lines(),
            redactions=_redaction_total(
                pull,
                collected.items,
                _shared(base, selection),
            )
            + conversation.inner_redactions,
            generated_at=deps.clock.now(),
            telemetry=telemetry.events,
            verdict=verdict,
            commits=base.commits,
            review_error="" if refusal is None else refusal.review_error,
        ),
        scrub,
    )
    return ReviewOutcome(draft, verdict)


def _proposed(parts: tuple[PartNarrative, ...]) -> ReviewEvent:
    return combine(
        [
            proposed_event(p.result.text.text)
            if p.model_reviewed and isinstance(p.result, Narrative)
            else None
            for p in parts
        ]
    )


def _file_coverage(
    sel: DiffSelection | None,
    parts: tuple[PartNarrative, ...],
    dropped: tuple[str, ...],
    *,
    listed: int,
    changed: int | None,
    prior: int | None,
) -> FileCoverage:
    """Every changed file a model call did not review in full (D36). A file
    the selection planned into a part with no recorded narrative counts as
    unreviewed too, so a gap in the bookkeeping cannot read as coverage.
    `listed` counts the diff's file headers and `changed` is GitHub's count
    on the pull read after the diff fetch. `prior` is the count from the
    read before that fetch. An empty or header-less body, or a count that
    disagrees, leaves coverage unknown, since an absent file cannot be
    named as unreviewed. A preamble before the first header is not a
    changed file, so it is left out of the unreviewed list whenever the
    diff does name files."""
    if sel is None:
        return FileCoverage(
            None,
            unknown="the diff was not fetched, or could not be tied to the event SHA",
        )
    if not listed:
        gap = "the fetched diff names no file: it is empty or not a diff"
    elif changed is None:
        gap = "GitHub reported no changed-file count to check the diff against"
    elif listed != changed:
        gap = _count_gap(listed, changed, prior)
    else:
        gap = ""
    narrated = [f for p in parts for f in p.files]
    unreviewed = [
        *(
            Unreviewed(f.path, _part_gap(p), f.tier.rank)
            for p in parts
            if not p.model_reviewed
            for f in p.files
        ),
        *(
            Unreviewed(
                f.path, "cut to fit one call, reviewed only in part", f.tier.rank
            )
            for p in parts
            if p.model_reviewed
            for f in p.files
            if f.cut
        ),
        *(
            Unreviewed(f.path, "its diff part was never sent", f.tier.rank)
            for part in sel.parts
            for f in part.files
            if not any(f is n for n in narrated)
        ),
        *(
            Unreviewed(f.path, "never sent to any model call", f.tier.rank)
            for f in sel.unseen
        ),
        *(
            Unreviewed(path, "dropped before any model call", risk_tier(path).rank)
            for path in dropped
        ),
    ]
    if not listed:
        unreviewed += [
            Unreviewed(f.path, "the diff had no file headers", f.tier.rank)
            for part in sel.parts
            for f in part.files
            if not any(f.path == u.path for u in unreviewed)
        ]
    named = _without_preamble(unreviewed, listed)
    if not gap:
        # `listed` is the parsed file headers. It already includes a header
        # the selection dropped, and it does not include a preamble before
        # the first header, which is not a changed file.
        return FileCoverage(listed, named)
    return FileCoverage(changed, named, unknown=gap)


def _count_gap(listed: int, changed: int, prior: int | None) -> str:
    """A count that changes between the two pull reads is not the same fact
    as both reads agreeing on a count the diff does not have."""
    if prior == changed:
        return f"the diff names {listed} file(s) but GitHub reports {changed} changed"
    earlier = "no count" if prior is None else str(prior)
    return (
        f"GitHub's changed-file count moved from {earlier} to {changed} between "
        f"the two pull reads while the head SHA stayed the same; the diff names "
        f"{listed} file(s)"
    )


def _without_preamble(
    unreviewed: list[Unreviewed], listed: int
) -> tuple[Unreviewed, ...]:
    if not listed:
        return tuple(unreviewed)
    return tuple(u for u in unreviewed if u.path != UNPARSED_PATH)


def _part_gap(p: PartNarrative) -> str:
    if p.simulated:
        return "offline provider, no model call"
    return "its diff part's model call returned no review"


def _head_notes(event: PrEvent, pull: PullInfo) -> list[str]:
    if pull.head_sha == event.head_sha:
        return []
    note = (
        f"The PR head is now `{pull.head_sha[:12]}`, not the event SHA. This draft covers "
        f"`{event.head_sha[:12]}` only, and only evidence for that SHA counts."
    )
    return [note]


def _tool_keys(config: ReviewConfig) -> list[SourceKey]:
    return [SourceKey(SourceKind.RUNNER_TOOL, t.name) for t in config.tools]


def _skip_runner(
    config: ReviewConfig, collected: Collected, reason: str
) -> tuple[RunnerReport, tuple[ToolResult, ...]]:
    collected.failures.extend(
        Missing(k, f"runner skipped: {reason}") for k in _tool_keys(config)
    )
    report = RunnerReport(RunnerStatus.SKIPPED, CleanupStatus.NOT_CREATED, None, reason)
    return report, ()


def _run_tools(
    event: PrEvent,
    deps: Deps,
    config: ReviewConfig,
    collected: Collected,
    telemetry: Telemetry,
) -> tuple[RunnerReport, tuple[ToolResult, ...]]:
    try:
        tarball = deps.github.get_tarball(
            event.repo, event.head_sha, config.unpack.max_archive_bytes
        )
    except BoundaryError as exc:
        return _skip_runner(
            config, collected, f"could not fetch the head-SHA tarball: {exc}"
        )
    # Images, fonts, archives and other binaries no lens or tool can read
    # as source still cost upload bytes for nothing (#1234). The fetch
    # above already bounds the raw tarball by this same cap (`_get`'s
    # `max_bytes`), so a tree already over it never reaches here; this
    # only shrinks what a tarball that was already going to be fetched
    # then has to upload.
    fetched_bytes = len(tarball)
    tarball = strip_unreviewable_binaries(tarball, config.unpack)
    if len(tarball) != fetched_bytes:
        # Recorded so a later skip/failure on this tarball's size can be
        # traced back to what was dropped, rather than reading as an
        # opaque REVIEW INCOMPLETE the way #1234 did.
        telemetry.record(
            "source archive",
            "stripped unreviewable binaries",
            {"fetched_bytes": fetched_bytes, "stripped_bytes": len(tarball)},
        )
    if len(tarball) > config.unpack.max_archive_bytes:
        return _skip_runner(
            config,
            collected,
            f"tarball is {len(tarball)} bytes, over {config.unpack.max_archive_bytes}",
        )
    result = run_disposable(
        deps.sprites,
        deps.ledger,
        RunnerJob(tarball, config.tools, unpack=config.unpack),
        name=deps.runner_name(),
        deadline_s=config.deadline_s,
        clock=deps.clock,
        telemetry=deps.telemetry,
        first_frame_s=config.first_frame_s,
        unique_names=True,
    )
    _record_tool_results(event, deps, config, collected, result.results, result.report)
    return result.report, result.results


def _record_tool_results(
    event: PrEvent,
    deps: Deps,
    config: ReviewConfig,
    collected: Collected,
    results: tuple[ToolResult, ...],
    report: RunnerReport,
) -> None:
    now = deps.clock.now()
    mapped = [
        tool_evidence(r, event.head_sha, report.runner_name or "", now, deps.redactor)
        for r in results
    ]
    collected.items.extend(m for m in mapped if isinstance(m, EvidenceItem))
    collected.failures.extend(m for m in mapped if isinstance(m, Missing))
    attempted = {r.tool.name for r in results}
    reason = f"runner {report.status.value} before this tool ran: {report.note}"
    collected.failures.extend(
        Missing(k, reason) for k in _tool_keys(config) if k.name not in attempted
    )


@dataclass(frozen=True)
class _Shared:
    """The untrusted blocks every model call gets, whichever diff part it reviews."""

    pull: UntrustedBlock
    evidence: UntrustedBlock
    issues: tuple[UntrustedBlock, ...]

    @property
    def blocks(self) -> tuple[UntrustedBlock, ...]:
        return (self.pull, self.evidence, *self.issues)


@dataclass(frozen=True)
class _Fetched:
    """The diff as GitHub served it (D33: not redacted), every file path its
    headers name, and what the secret scan found in it."""

    text: str
    paths: tuple[str, ...]
    secrets: DiffSecrets
    changed_files: int | None
    """GitHub's count on the pull read after the diff fetch."""

    prior_changed_files: int | None
    """GitHub's count on the pull read before the diff fetch. The two can
    differ while the head SHA stays the same."""


@dataclass(frozen=True)
class _Base:
    """Everything a model call's prompt is built from except the diff
    selection, which adds its own omission row to the evidence block and the
    controller notes. Prompts are rebuilt from this, so the size measured
    while fitting the diff is the size sent."""

    event: PrEvent
    pull: UntrustedBlock
    issues: tuple[UntrustedBlock, ...]
    evidence: tuple[Evidence, ...]
    facts: ControllerFacts
    links: tuple[Link, ...]
    redactor: Redactor
    diff_paths: tuple[str, ...] = ()
    commits: tuple[str, ...] = ()


def _conversation(
    event: PrEvent,
    pull: PullInfo,
    deps: Deps,
    config: ReviewConfig,
    collected: Collected,
    *,
    scrub: Callable[[str], str],
) -> Conversation:
    remarks = fetch_remarks(event, deps.github, collected, scrub=scrub)
    conversation = build_conversation(
        pull,
        collected.commits,
        remarks,
        event.head_sha,
        deps.redactor,
        config.conversation,
    )
    collected.omissions.extend(conversation.omissions)
    return conversation


MAX_NOTED_FAILURES = 10


def _not_rerun_notes(
    evidence: tuple[Evidence, ...], *, scrub: Callable[[str], str]
) -> list[str]:
    failures = not_rerun_failures(evidence)
    lines = [
        f"{e.item.provenance.key.kind.value} {quote_untrusted(e.item.provenance.key.name, scrub=scrub)} "
        f"concluded `{e.item.conclusion.value}` at commit `{e.item.head_sha[:12]}` and "
        "has no result at the reviewed head SHA, so the head may still carry that "
        "failure (UNKNOWN, not a pass)."
        for e in failures[:MAX_NOTED_FAILURES]
    ]
    more = len(failures) - MAX_NOTED_FAILURES
    return lines + (
        [f"{more} more check(s) failed at other commits with no head-SHA result."]
        if more > 0
        else []
    )


def _pull_block(pull: PullInfo, deps: Deps) -> UntrustedBlock:
    return picker_block(pull, deps.redactor)


def _omissions(
    base: _Base, sel: DiffSelection | None, *, scrub: Callable[[str], str]
) -> tuple[Omission, ...]:
    return (
        *base.facts.omissions,
        *_selection_omission(sel, scrub=scrub),
        *_dropped_omission(_dropped(base, sel)),
    )


def _dropped(base: _Base, sel: DiffSelection | None) -> tuple[str, ...]:
    """Files the diff's headers name that the selection does not account for
    (sent in full, cut, or listed as unsent). Nothing between the fetch and
    the selection removes files today; this keeps the count honest if
    something ever does, as redaction once did (4 of #601's 23 files)."""
    if sel is None:
        return ()
    seen = {f.path for f in (*sel.full, *sel.cut, *sel.unseen)}
    return tuple(p for p in base.diff_paths if p not in seen)


def _dropped_omission(dropped: tuple[str, ...]) -> tuple[Omission, ...]:
    if not dropped:
        return ()
    detail = (
        f"{len(dropped)} file(s) dropped before any model call, not reviewed: "
        f"{_listed(dropped)}"
    )
    return (Omission("pull request diff", "dropped before the model calls", detail),)


def _notes(
    base: _Base, sel: DiffSelection | None, *, scrub: Callable[[str], str]
) -> tuple[str, ...]:
    # The `scrub` this `_omissions` call forwards only shapes the `detail`
    # field of the new Omission(s) it adds here (`_selection_omission`);
    # their `source`/`limit` stay fixed templates. `base.facts.omissions`
    # (already-collected, possibly PR-controlled) pass through unchanged --
    # any redaction they need comes from the other `scrub` on this line,
    # feeding `controller_notes`. `_omission_line` (notes.py) renders only
    # `source`/`limit`, never `detail`, so this specific forwarding can
    # never leak a credential through `controller_notes`'s prose, for any
    # `sel` -- #624.
    return controller_notes(
        replace(base.facts, omissions=_omissions(base, sel, scrub=scrub)), scrub=scrub
    )


def _shared(base: _Base, sel: DiffSelection | None) -> _Shared:
    # The prompt's copy is not flag-scrubbed: the model is shown the diff
    # unredacted (D33). The draft passes the flagged scrub instead.
    text = render_evidence(
        base.evidence, _omissions(base, sel, scrub=str), base.links, base.commits
    )
    evidence = UntrustedBlock("ci-and-runner-evidence", base.redactor(text))
    return _Shared(base.pull, evidence, base.issues)


def _part_blocks(
    shared: _Shared, part: DiffPart, notes: tuple[str, ...], redactor: Redactor
) -> tuple[UntrustedBlock, ...]:
    diff = RepoText(part.text or "(no diff content in this call)")
    notes_text = redactor("\n".join(f"- {n}" for n in notes))
    return (
        shared.pull,
        UntrustedBlock("diff", diff),
        shared.evidence,
        UntrustedBlock("controller-notes", notes_text),
        *shared.issues,
    )


def _requests(
    base: _Base, sel: DiffSelection
) -> tuple[tuple[DiffPart, ReviewRequest], ...]:
    """One request per part, in risk order. An empty but fetched diff still
    gets one call."""
    shared, notes = _shared(base, sel), _notes(base, sel, scrub=str)
    parts = sel.parts or (DiffPart(()),)
    plan = base.facts.lenses

    def request(index: int, part: DiffPart) -> ReviewRequest:
        note = _part_note(index, len(parts), part, sel)
        return ReviewRequest(
            base.event.repo,
            base.event.pr_number,
            base.event.head_sha,
            _part_blocks(shared, part, (*notes, note), base.redactor),
            plan.loaded,
            plan.coverage(),
        )

    return tuple((p, request(i, p)) for i, p in enumerate(parts, 1))


def _fetch_diff(
    event: PrEvent, pull: PullInfo, deps: Deps, collected: Collected
) -> _Fetched | None:
    """The raw diff, unredacted (D33) and scanned for committed secrets, or
    None when it could not be fetched or cannot be tied to the event SHA:
    then no model call is made, because a review of an empty diff reads as
    a clean one. The diff endpoint serves the PR's
    current head, so the head is checked before and after the fetch."""
    if pull.head_sha != event.head_sha:
        _no_diff(collected, "the PR head is no longer the event SHA")
        return None
    try:
        raw = deps.github.get_pull_diff(event.repo, event.pr_number)
        after = parse_pull(
            deps.github.get_pull(event.repo, event.pr_number), deps.redactor
        )
    except BoundaryError as exc:
        redact = lambda text: deps.redactor(text).text
        collected.notes.append(
            "The PR diff could not be fetched, so no model call was made "
            f"(error, quoted: {quote_untrusted(str(exc), scrub=redact)})."
        )
        collected.omit(
            "pull request diff", "fetch failed", "not fetched; nothing was reviewed"
        )
        return None
    if after.head_sha != event.head_sha:
        _no_diff(collected, "the PR head moved while the diff was fetched")
        return None
    return _Fetched(
        raw,
        diff_paths(raw),
        scan_diff(raw),
        after.changed_files,
        pull.changed_files,
    )


def _listed(paths: tuple[str, ...]) -> str:
    more = len(paths) - MAX_LISTED_PATHS
    shown = ", ".join(paths[:MAX_LISTED_PATHS])
    return f"{shown} and {more} more" if more > 0 else shown


def _no_diff(collected: Collected, reason: str) -> None:
    collected.notes.append(
        f"The diff was not reviewed: {reason}, so it may not be the diff at "
        f"that SHA. No model call was made."
    )
    collected.omit(
        "pull request diff",
        "head SHA mismatch",
        "not tied to the event SHA; not reviewed",
    )


def _select_lenses(
    event: PrEvent,
    pull: PullInfo,
    diff: _Fetched | None,
    deps: Deps,
    config: ReviewConfig,
    telemetry: Telemetry,
    *,
    scrub: Callable[[str], str],
) -> LensSelection:
    """The picker gets a call only when one is left for at least one diff part,
    and `select_lenses` skips it when no picked lens could fit; an unspent
    call goes to diff review. A skip is recorded with its reason."""
    picked = _pick_lenses(event, pull, diff, deps, config, telemetry, scrub=scrub)
    if picked.skipped:
        telemetry.record(
            "model call", "lens picker skipped", {"reason": picked.skipped}
        )
    return picked


def _pick_lenses(
    event: PrEvent,
    pull: PullInfo,
    diff: _Fetched | None,
    deps: Deps,
    config: ReviewConfig,
    telemetry: Telemetry,
    *,
    scrub: Callable[[str], str],
) -> LensSelection:
    if diff is None:
        return LensSelection((), "", used_call=False, skipped="no diff to pick for")
    paths = diff_paths(diff.text)
    # The controller's own shape facts (D69 round-1 F4) over EVERY changed
    # path -- not the picker prompt's capped slice (picker.shape_facts'
    # docstring carries the why). The paths are quoted as data inside the
    # sentences, so the forwarded `scrub` stays the only reader of
    # PR-controlled text here.
    shapes, auto_includes = shape_facts(paths, scrub=scrub, diff=diff.text)
    if config.model_calls < 2:
        # `run_picker` is the literal `None` here, so `select_lenses`
        # (picker.py) always returns at its own `Depth.TRIAGE` or
        # `run_picker is None` guard, and that call itself never reads
        # `scrub`: no `depth`/`config` combination reaching this branch
        # can make the forwarded `scrub` observable through it -- #624.
        # `guideline_shapes` above does read `scrub`, before the branch,
        # and what it quotes reaches the review only through the note.
        return select_lenses(
            config.depth,
            None,
            deps.lenses,
            scrub=scrub,
            pr_text=pull.body.text,
            shapes=shapes,
            auto_includes=auto_includes,
        )
    request = PickRequest(
        event.repo,
        event.pr_number,
        event.head_sha,
        picker_instructions(config.depth, shapes=shapes),
        (_pull_block(pull, deps), _paths_block(paths)),
    )

    def pick() -> str:
        started = time.monotonic()
        reply = telemetry.span(
            "model call",
            "lens picker",
            lambda: deps.harness.pick(request),
            {"paths": len(paths)},
        )
        # The picker's own served facts — the token counts the run file's
        # totals read — are reported here, under the picker's own name:
        # without this the facts sit noted until the first lens call's
        # settle silently replaces them, and the picker's tokens are
        # missing from the totals (or misattributed to that lens). The
        # booked cost stays the review-level accounting's, which already
        # carries the picker's own settle through the provider's budget;
        # this line carries the served facts, not a second bill.
        report_call("picker", 0, time.monotonic() - started, Decimal(0))
        return reply

    return select_lenses(
        config.depth,
        pick,
        deps.lenses,
        scrub=scrub,
        pr_text=pull.body.text,
        shapes=shapes,
        auto_includes=auto_includes,
    )


def _paths_block(paths: tuple[str, ...]) -> UntrustedBlock:
    shown = "\n".join(paths[:MAX_PICKER_PATHS])
    more = len(paths) - MAX_PICKER_PATHS
    tail = f"\n(and {more} more changed paths)" if more > 0 else ""
    return UntrustedBlock(
        "changed-paths", RepoText(shown + tail or "(no changed paths)")
    )


def _fit(
    text: str, calls: int, base: _Base, deps: Deps, config: ReviewConfig
) -> DiffSelection:
    def overflow(sel: DiffSelection) -> int:
        biggest = max(deps.harness.prompt_tokens(r) for _, r in _requests(base, sel))
        return biggest - config.prompt_tokens

    return fit_diff(
        text, calls, config.diff_chars_per_call, overflow, MIN_DIFF_CHARS_PER_CALL
    )


def _named(sel: DiffSelection, files: tuple[FileDiff, ...]) -> tuple[FileDiff, ...]:
    """The `files` the notes count: parsed headers, not a preamble before the
    first one. A header-less diff is only the preamble, so then it counts."""
    every = (*sel.full, *sel.cut, *sel.unseen)
    if all(f.path == UNPARSED_PATH for f in every):
        return files
    return tuple(f for f in files if f.path != UNPARSED_PATH)


def _selection_omission(
    sel: DiffSelection | None, *, scrub: Callable[[str], str]
) -> tuple[Omission, ...]:
    if sel is None or not (_named(sel, sel.cut) or _named(sel, sel.unseen)):
        return ()
    limit = (
        f"too large for one review pass: {len(sel.parts)} part(s) of at most "
        f"{sel.part_chars} characters, risk-ordered"
    )
    return (Omission("pull request diff", limit, _selection_detail(sel, scrub=scrub)),)


def _selection_detail(sel: DiffSelection, *, scrub: Callable[[str], str]) -> str:
    cut = ", ".join(
        f"{f.path} (kept {f.shown_chars} of {f.full_chars} characters)"
        for f in _named(sel, sel.cut)
    )
    every = (*sel.full, *sel.cut, *sel.unseen)
    files = sel.total_files - (len(every) - len(_named(sel, every)))
    parts = [
        (
            f"kept {sel.kept_chars} of {sel.total_chars} characters in "
            f"{len(sel.parts)} part(s), highest risk first"
        ),
        f"{len(_named(sel, sel.full))} of {files} file(s) sent in full",
        f"cut to fit one call: {cut}" if cut else "",
        _unseen_detail(_named(sel, sel.unseen), scrub=scrub),
    ]
    return "; ".join(p for p in parts if p)


def _unseen_detail(unseen: tuple[FileDiff, ...], *, scrub: Callable[[str], str]) -> str:
    if not unseen:
        return ""
    listed = describe_by_risk(unseen, MAX_LISTED_PATHS, scrub=scrub)
    return f"never sent to any model call ({len(unseen)}), highest risk first: {listed}"


def _note_truncation(
    collected: Collected, source: str, text: RedactedText, cap: int
) -> None:
    if text.truncated_from is not None:
        collected.omit(
            source,
            f"{cap}-character cap",
            f"kept {cap} of {text.truncated_from} characters",
        )


def _issue_blocks(
    event: PrEvent,
    pull: PullInfo,
    deps: Deps,
    config: ReviewConfig,
    collected: Collected,
    *,
    scrub: Callable[[str], str],
) -> list[UntrustedBlock]:
    if not config.include_issues:
        collected.notes.append("Issue context: off (opt in with `--include-issues`).")
        return []
    if note := left_out_note(pull):
        collected.notes.append(note)
    blocks = [
        _issue_block(event, n, deps, collected, scrub=scrub) for n in pull.issue_refs
    ]
    return [b for b in blocks if b is not None]


def _issue_block(
    event: PrEvent,
    number: int,
    deps: Deps,
    collected: Collected,
    *,
    scrub: Callable[[str], str],
) -> UntrustedBlock | None:
    try:
        issue = deps.github.get_issue(event.repo, number)
    except BoundaryError as exc:
        collected.notes.append(
            f"Issue #{number} could not be fetched (error, quoted: "
            f"{quote_untrusted(str(exc), scrub=scrub)})."
        )
        return None
    text = f"Title: {issue.get('title', '')}\n\n{issue.get('body') or ''}"
    redacted = deps.redactor(text, DETAIL_CHARS)
    _note_truncation(collected, f"issue #{number}", redacted, DETAIL_CHARS)
    return UntrustedBlock(f"issue-{number}", redacted)


def _narrate_parts(
    base: _Base,
    selection: DiffSelection | None,
    deps: Deps,
    telemetry: Telemetry,
) -> tuple[tuple[PartNarrative, ...], KeyRefusedError | None]:
    """One model call per part, in risk order. A part whose call fails or is
    refused (call cap, cost cap, token bound) still yields a `PartNarrative`,
    so its files are reported as unreviewed rather than dropped. A
    `ByokRefusedError` does not: it ends the review, so no later part is
    called and the run is not a partial draft. A refused key ends the review
    the same way (D92), and the parts narrated before the refusal stand --
    the caller renders the partial-or-error outcome the fixed cause names,
    never an ordinary review. No diff, no call."""
    if selection is None:
        return (), None
    requests = _requests(base, selection)
    total = len(requests)
    parts: list[PartNarrative] = []
    for index, (part, request) in enumerate(requests, 1):
        try:
            parts.append(_narrate_part(index, total, part, request, deps, telemetry))
        except KeyRefusedError as exc:
            return tuple(parts), exc
    return tuple(parts), None


def _part_note(index: int, total: int, part: DiffPart, sel: DiffSelection) -> str:
    """File paths are chosen by the PR author, so each is quoted as data."""
    # Prompt text, not the draft: the model still sees the path (D33).
    files = ", ".join(
        f"{quote_untrusted(f.path, scrub=str)}{' (cut)' if f.cut else ''}"
        for f in part.files
    )
    others = (
        f" The other {total - 1} part(s) go to separate model calls; this call cannot see them."
        if total > 1
        else ""
    )
    unseen = (
        f" {len(sel.unseen)} file(s) go to no model call (listed in the omissions table)."
        if sel.unseen
        else ""
    )
    return (
        f"Diff part {index} of {total} (this model call): {len(part.files)} file(s), "
        f"{part.chars} characters; PR-controlled file paths, quoted: "
        f"{files or 'none'}.{others}{unseen}"
    )


def _narrate_part(
    index: int,
    total: int,
    part: DiffPart,
    request: ReviewRequest,
    deps: Deps,
    telemetry: Telemetry,
) -> PartNarrative:
    try:
        result = telemetry.span(
            "model call",
            f"diff part {index} of {total}",
            lambda: deps.harness.review(request),
            {"files": len(part.files), "diff_chars": part.chars},
        )
    except (ByokRefusedError, KeyRefusedError):
        # Both refusals end the review: the key refused spend (D41) or the
        # key itself was refused -- credit or authentication (D92). A later
        # diff part must not call a key in either state, and the caller
        # renders the outcome the fixed cause names.
        raise
    except BoundaryError as exc:
        return PartNarrative(
            index, total, part.files, NarrativeFailure(deps.harness.name, str(exc))
        )
    return PartNarrative(index, total, part.files, result)


def _counted_files(sel: DiffSelection, dropped: tuple[str, ...]) -> int:
    in_parts = tuple(f for p in sel.parts for f in p.files)
    return len(_named(sel, in_parts)) + len(_named(sel, sel.unseen)) + len(dropped)


def _coverage_lines(
    sel: DiffSelection | None,
    parts: tuple[PartNarrative, ...],
    dropped: tuple[str, ...] = (),
    coverage: FileCoverage | None = None,
) -> tuple[str, ...]:
    if sel is None:
        return (
            (
                "Diff coverage: NOT REVIEWED. The diff was not fetched, or could "
                "not be tied to the event SHA, and no model call was made."
            ),
        )
    reviewed = [p for p in parts if p.reviewed]
    sent = _named(sel, tuple(f for p in reviewed for f in p.files))
    full = sum(1 for f in sent if not f.cut)
    cut = sum(1 for f in sent if f.cut)
    changed_files = _counted_files(sel, dropped)
    real_cut = _named(sel, sel.cut)
    real_unseen = _named(sel, sel.unseen)
    unseen = len(real_unseen) + len(dropped)
    files_complete = not real_unseen and not real_cut and not dropped
    if reviewed and all(p.simulated for p in reviewed):
        line = (
            "Diff coverage: NOT REVIEWED. The offline provider built the prompt(s) "
            f"for {len(parts)} part(s) without calling a model, so no model "
            "reviewed the diff."
        )
    else:
        # A part holding only a preamble names no changed file, so, as in
        # `_file_coverage`, its failed call leaves coverage complete.
        complete = files_complete and all(
            p.reviewed for p in parts if _named(sel, p.files)
        )
        # Coverage that could not be determined is never called complete;
        # the reason follows the call stats instead of a label.
        unknown = coverage is not None and bool(coverage.unknown)
        label = "PARTIAL. " if not complete else ("" if unknown else "complete. ")
        line = (
            f"Diff coverage after the model calls: {label}{len(reviewed)} of "
            f"{len(parts)} call(s) returned a review, covering {full} of "
            f"{changed_files} file(s) in full and {cut} cut to fit; "
            f"{unseen} file(s) went to no call."
        )
    if coverage is not None and coverage.unknown:
        line += (
            " File coverage could not be determined "
            f"({coverage.unknown}), so it counts as incomplete."
        )
    too_large = (
        "The diff is too large for one review pass: the files cut and the files "
        "never sent are listed in the omissions table, highest risk first."
    )
    removed = (
        f"{len(dropped)} file(s) were dropped from the diff before any model "
        "call; they are listed in the omissions table and were not reviewed."
    )
    return (
        line,
        *(() if files_complete else (too_large,)),
        *((removed,) if dropped else ()),
    )


def _unreviewed_parts(
    sel: DiffSelection | None,
    parts: tuple[PartNarrative, ...],
    *,
    scrub: Callable[[str], str],
) -> tuple[Omission, ...]:
    """One row per part no model reviewed. Its files are counted as the notes
    count them (`_named`), so a part that held only a preamble lists no
    changed file."""
    rows = []
    for p in parts:
        if p.model_reviewed or sel is None:
            continue
        files = _named(sel, p.files)
        listed = describe_by_risk(files, MAX_LISTED_PATHS, scrub=scrub)
        rows.append(
            Omission(
                f"pull request diff, part {p.index} of {p.total}",
                "offline provider (no model call)"
                if p.simulated
                else "model call returned no review",
                f"{len(files)} file(s) sent but not reviewed: {listed}"
                if files
                else "no changed file: only diff text before the first file "
                "header was sent, and it was not reviewed",
            )
        )
    return tuple(rows)


def _redaction_total(pull: PullInfo, items: list[EvidenceItem], shared: _Shared) -> int:
    inner = pull.title.redaction_count + pull.body.redaction_count
    return (
        inner
        + sum(i.detail.redaction_count for i in items)
        + sum(
            b.content.redaction_count
            for b in shared.blocks
            if isinstance(b.content, RedactedText)
        )
    )


def _secret_note(secrets: DiffSecrets | None) -> tuple[str, ...]:
    if secrets is None:
        return ()
    return (
        (
            "Secret scan of the diff, which is sent to the model unredacted: "
            f"{len(secrets.findings)} possible committed secret(s), listed by file "
            "and line under Possible committed secrets. Values are never shown."
        ),
    )
