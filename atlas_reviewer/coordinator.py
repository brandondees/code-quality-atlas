# SPDX-License-Identifier: MIT
"""The agentic coordinator: run the selected lenses under the attestation
ledger, verify their output and synthesize one draft (D31, D34, D44).

`review_lens` runs one lens. `review_lenses` runs every selected lens,
up to the configured pool, then gives each lens a continuation of its
own for the files it left unread while a call and the review clock
remain. The synthesis is mechanical: the controller mints
`L<lens>-F<n>` IDs, dedupes the findings that name the same defect --
the same target and the same claim -- into one representative that
carries every lens attribution (issue #822), ranks the verified
findings by severity and sets the verdict from them (D55). An
introduced Blocker requests changes. An introduced Major or Minor means
approve with changes. Only nits, or nothing, means approve. After the
mechanical synthesis, one bounded merge/verify model call (the plan's
step 7, `atlas_reviewer/synthesis.py`) judges the findings the exact
dedupe could not -- merging what is one defect in different words,
recording the tensions, checking the conversation and the prior rounds,
verifying each finding's line-numbered evidence -- and every downgrade
or drop it proposes is recorded as an annotation: the verdict is never
lowered by model output.

Coverage is complete only when every lens read every changed file's
diff in full, through its own attempts or its own continuations (D42:
a read by another lens does not cover a file for this one), no lens
failed for another cause, and, when this review ran a runner, every
runner completed. A lens with any clean run of its own is covered
however its other entries ended (#692): a continuation after a
failed or never-started run supersedes that failure for coverage, a
later failure does not undo an earlier clean run, and the failure
stays in the draft as a recovered note. A single-lens
result with no assigned scope keeps the
older rule: that lens itself must be clean and have read every file.
A runner whose delete was not verified does not block approval, but the
draft names it so it can be swept.
A keepalive failure is a failed runner, so a clean lens cannot approve
it away. A lens that left a changed file unread is partial, so the same
rule applies. Anything less fails closed:
the draft opens with the machine-readable status line
(`coverage_complete: false`) and a REVIEW INCOMPLETE warning, and never
approves. The runner's own note is in the draft when it did not complete.

Retries come from the ledger alone (`attestation.next_step`). A lens
already settled for this head and body is reused without a runner, and a
review that stopped mid-attempt resumes its attempt count. A BYOK refusal
is finished as a model error before it leaves the loop: the attempt keeps
the turns, tool calls and committed secrets already seen, the outcome is
not retried, and the runner fails, so the next review of this head does
not make another billed call.

D73: a reused settled result keeps its findings -- newer CI evidence or
newer comments never discard them -- and, when the evidence snapshot this
review gathered differs from the digest stored with the settled result,
the lens earns one bounded re-assessment call that sees its prior findings
plus this review's context blocks, and may add, revise or withdraw
findings, a withdrawal or revision always with its stated reason. A
withdrawal is an annotation, not a deletion (round-1 review of #731, M2):
the prior finding stays in the set the verdict is computed over, and so
does a revision that lowers a Blocker's or a Major's severity, so an
injected comment can lower a finding's visibility but never flip a Blocker
review to approve; the status line carries the withdrawn count. The
re-assessment's attempts live on the lens's `#reassess` ledger key, so the
lens's own settled state is never overwritten by a supplementary reply,
and the effective result is composed from the ledger alone on every
review. A settled result that was not attested -- a lens that never
produced a usable judgment -- re-runs through the ordinary retry policy
instead, and earns no re-assessment: there are no prior findings to keep,
and a single no-tools call is not a lens run.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tarfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed, wait
from contextlib import AbstractContextManager, nullcontext, suppress
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from types import TracebackType
from typing import Any, Self, cast

from atlas_reviewer import skip_causes
from atlas_reviewer.agentic_config import load_agentic_limits
from atlas_reviewer.approval import (
    ApprovalChannel,
    CommandProposal,
    NeverApproved,
    RunApprovals,
)
from atlas_reviewer.attestation import (
    Attempt,
    AttemptLedger,
    AttemptOutcome,
    Attestation,
    Cause,
    CheckedFinding,
    LensKey,
    LensState,
    RunAttempt,
    Settled,
    ToolUse,
    _finding_key,
    body_digest,
    next_step,
)
from atlas_reviewer.bridge import (
    SWEEP_BUDGET_S,
    SWEEP_CAP,
    Bridge,
    BridgeSecret,
    SweepSpec,
    SweepVerdict,
    run_bridge,
    session_for_diff,
    sweep_specs,
    tree_files,
)
from atlas_reviewer.bridge_args import Rev
from atlas_reviewer.bridge_staging import BRIDGE_ROOT, SourceTrees
from atlas_reviewer.budget import valid_cost
from atlas_reviewer.cache_stats import CacheSession, by_label, session_lines
from atlas_reviewer.call_facts import report_call
from atlas_reviewer.committed_secrets import NO_SECRETS, DiffSecrets, scan_diff
from atlas_reviewer.dedupe import dedupe
from atlas_reviewer.delta import (
    DELTA_DIFF_CHARS,
    DESCRIPTION_CHARS,
    NO_PATCH_LABEL,
    CarryResult,
    DeltaScope,
    LensDecision,
    _cited_path,
    apply_carry,
    capped,
    carry_system,
    carry_turn,
    decision_system,
    decision_turn,
    fallback_decisions,
    followed_to_head,
    judged_carry,
    parse_carry_reply,
    parse_decision_reply,
    parse_prior_line,
)
from atlas_reviewer.diffs import (
    FileDiff,
    PathRanks,
    by_risk,
    rank_files,
    rerank_note,
    risk_tier,
    split_files,
)
from atlas_reviewer.domain import (
    CleanupStatus,
    Conclusion,
    Omission,
    PrEvent,
    RunnerReport,
    RunnerStatus,
)
from atlas_reviewer.findings import OPTIONAL_TAG, MintedFinding
from atlas_reviewer.fleet import ReviewFleet
from atlas_reviewer.funding import noted_funding_source
from atlas_reviewer.grounding import (
    TIMED_OUT_NOTE,
    GroundingOutcome,
    GroundingPlan,
    GroundingResult,
    ci_backed_results,
    command_key,
    grounding_coverage_lines,
    grounding_plan,
    merge_grounding_results,
    scope_commands,
    skip_own_environment,
    skip_slow,
    workflows_touched_in_diff,
)
from atlas_reviewer.head_change import (
    FIELD_CALLS,
    FIELD_COMMITTED_USD,
    FIELD_HELD_USD,
    FIELD_LENS,
    FIELD_LENSES_DONE,
    FIELD_LENSES_TOTAL,
    FIELD_READING,
    FIELD_READING_CUT,
    FIELD_RESERVATION_USD,
    FIELD_SETTLED_USD,
    FIELD_SOURCE,
    LENS_SETTLED_STEP,
    PROGRESS_PHASE,
    PROGRESS_REVIEW_STEP,
    cap_reading,
)
from atlas_reviewer.history_source import HistoryBundle
from atlas_reviewer.keepalive import SOCKET_PATH, LensHold, lens_hold
from atlas_reviewer.lens_contract import (
    ContractError,
    Finding,
    LineRange,
    PullBody,
    Severity,
)
from atlas_reviewer.lens_loop import (
    GAP_STATUSES,
    AgenticLimits,
    AssistantCalls,
    AssistantText,
    Derivation,
    FinalReply,
    LensJob,
    LensModel,
    Limits,
    Message,
    ModelTurn,
    PickerSpend,
    SharedCacheWrite,
    SharedGrounding,
    SharedSweep,
    Spend,
    ToolCalls,
    ToolResults,
    TurnRequest,
    UserText,
    _refusal_cause,
    _reserve_call,
    _Reserved,
    contract_for,
    dollar_fence_note,
    finding_contract,
    grounding_pass,
    retry_reasons,
    run_attempt,
    spend_for_picker,
    sweep_lenses,
)
from atlas_reviewer.lenses import LensLibrary
from atlas_reviewer.limit_stop import LimitHit
from atlas_reviewer.merge_verdict import MergeVerdict
from atlas_reviewer.model_tier import TierScale
from atlas_reviewer.notes import (
    EVIDENCE_CHARS,
    GAP_DELTA_FILE,
    GAP_FINDING_DROPPED,
    GAP_LENS_NOT_RUN,
    GAP_LENS_UNFINISHED,
    GAP_MERGE,
    GAP_NO_FILE_COVERAGE,
    GAP_NO_LENS,
    GAP_PARTIAL_CONTEXT,
    GAP_PRIOR_FINDING,
    GAP_RUNNER,
    GAP_UNREAD_FILES,
    quote_code,
    quote_untrusted,
    recovered_note,
    setup_failed_banner_text,
)
from atlas_reviewer.openrouter import OpenRouterProvider
from atlas_reviewer.picker import FLOOR_TIER
from atlas_reviewer.ports import (
    KEY_OUT_OF_CREDIT,
    WAKEFULNESS_LEASE,
    BoundaryError,
    ByokRefusedError,
    Clock,
    KeyRefusedError,
    RunnerLedger,
    SpritesApi,
    StreamTimeoutError,
    TransportError,
    context_target,
    controller_detail,
    readable_detail,
)
from atlas_reviewer.prompt import RepoText, UntrustedBlock, fence
from atlas_reviewer.quotes import QuoteSource, drift_label
from atlas_reviewer.reassess import (
    REASSESS_SUFFIX,
    Withdrawn,
    effective_outcome,
    judge,
    parse_reassess_reply,
    prior_findings_block,
    reassess_system,
    reassess_turn,
)
from atlas_reviewer.redact import ASSIGNMENT, Redactor
from atlas_reviewer.repo_config import read_repo_config
from atlas_reviewer.review_wide import (
    InstallationLimits,
    clamp_repo_ceiling,
    derive_review_wide,
    pick_ceiling,
    pick_wall,
)
from atlas_reviewer.rounds import (
    PRIOR_ROUND_CHARS,
    RECORD_CHARS,
    SKIPPED_SLOW_LEAD,
    SOURCE,
    RoundLog,
    RoundRecord,
    UnreadableLine,
    fit_record,
    prior_blocks,
    records_for,
    slow_commands,
)
from atlas_reviewer.runner import (
    CLEANUP_BUDGET_S,
    DEFAULT_CREATE_RETRIES,
    LEASE_LOST,
    TOOLCHAIN_ROOT,
    CreateRefusedError,
    DeadlineExceededError,
    ReviewRunners,
    RunnerStop,
    Session,
    SetupSpec,
    event_runner_name,
    lens_runner_name,
    review_runners,
    review_stopped,
    stop_review_runners,
    wakefulness_of,
)
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits
from atlas_reviewer.sprite_gate import (
    SpriteQueueExhausted,
    review_gate,
)
from atlas_reviewer.sweep_order import (
    INSTRUCTIONS as SWEEP_ORDER_INSTRUCTIONS,
)
from atlas_reviewer.sweep_order import (
    MAX_PROMPT_PER_MILLION as SWEEP_ORDER_MAX_PROMPT,
)
from atlas_reviewer.sweep_order import (
    SCORE_WAIT_S,
    Decide,
    OrderConfig,
    Scored,
    order_config,
    shadow_fields,
    start_scoring,
)
from atlas_reviewer.synthesis import (
    MERGE_PRIORS_CHARS,
    MergeResult,
    dedupe_merged,
    merge_first_turn,
    merge_system,
    merged_away,
    parse_merge_reply,
    proposals_on,
    reconcile,
)
from atlas_reviewer.telemetry import ERROR, OK, Telemetry, failure_evidence
from atlas_reviewer.tool_model import OpenRouterLensModel
from atlas_reviewer.toolchain import ToolchainArchive
from atlas_reviewer.tracing import (
    ReviewTrace,
    acquire_shared,
    current_review,
    limit_label,
    opening_trace,
    release_shared,
    submit_with_review_context,
)
from atlas_reviewer.verdict import STATUS_PREFIX, ReviewEvent
from atlas_reviewer.verify_tools import HeadTree
from atlas_reviewer.verify_tools import schemas as verify_schemas

QUOTED_CHARS = 600
NONCE_BYTES = 8
# The incremental diff's cap lives beside the delta pieces (`delta.py`'s
# DELTA_DIFF_CHARS): the decision turn, the lenses' highlight block and
# the carry-forward turn all carry the range's own per-file patches cut
# to it, with the truncation marker (#702, D83).
# Continuation rounds per review. Each round re-runs the lenses that still
# have unread files; a round that does not shrink the gap ends it earlier.
# The count is a backstop, not the working limit (D1163): the review's
# dollars and wall clock are what bound the rounds, and both scale with
# the diff. At 4 the count itself stopped a 2 MB diff's review with
# lenses still moving (Q26's third live run started all four rounds).
MAX_CONTINUATIONS = 12

# The doc-claims lens answers with one finding per checked claim, so its
# output grows with the documentation a diff changes. Handed a large diff
# whole, its first call stopped at the output cap before one turn ran.
# Its first pass is therefore held to about this many bytes of diff and
# the rest goes to the continuation rounds above, which hand the lens its
# unread files in a conversation of their own. Past the byte count the
# pass still takes whole files, and at least one. `ATLAS_DOC_CLAIMS_PASS_BYTES`
# overrides it; 0 turns the split off.
DOC_CLAIMS_LENS_NAME = "checking-doc-claims-against-code"
DOC_CLAIMS_PASS_BYTES = 24_000
DOC_CLAIMS_PASS_ENV = "ATLAS_DOC_CLAIMS_PASS_BYTES"


# Every lens reads a huge diff in bounded passes (the doc-claims lens's
# shape, D1284, for all lenses): a first pass of whole files in diff order
# up to about this many bytes of diff, and each continuation round the same
# bound over what is still unread. A lens shown two or three files reads
# them, where one shown nine files finalizes after a page or two of each
# (#1093: eight of nine files unread by some lens in every live run). A diff
# under the bound is one pass, as before. Off by default (0): a live run of
# #1093 with 400,000 gave far more clean lens passes and the best recall so
# far, at about three times the cost, and still ended with files unread.
# `ATLAS_LENS_PASS_BYTES` sets it; 0 is off.
LENS_PASS_BYTES = 0
LENS_PASS_ENV = "ATLAS_LENS_PASS_BYTES"


def lens_pass_bytes(env: Mapping[str, str]) -> int:
    """The per-pass size for every lens but doc-claims: the environment's
    non-negative integer, else the default; an unreadable value is the
    default, not a failed review."""
    raw = env.get(LENS_PASS_ENV, "").strip()
    if not raw:
        return LENS_PASS_BYTES
    try:
        return max(int(raw), 0)
    except ValueError:
        return LENS_PASS_BYTES


def doc_claims_pass_bytes(env: Mapping[str, str]) -> int:
    """The first-pass size for the doc-claims lens: the environment's
    non-negative integer, else the default. An unreadable value is the
    default, not a failed review."""
    raw = env.get(DOC_CLAIMS_PASS_ENV, "").strip()
    if not raw:
        return DOC_CLAIMS_PASS_BYTES
    try:
        return max(int(raw), 0)
    except ValueError:
        return DOC_CLAIMS_PASS_BYTES


MERGE_TOOL_TURNS = 6
MERGE_TOOL_TURNS_ENV = "ATLAS_MERGE_TOOL_TURNS"
MERGE_TOOL_TURNS_MAX = 16
MERGE_FALLBACK_SECONDS = 90.0
"""The wall the tool loop leaves for the tool-less fallback call: a tool
turn starts only while this much of the review's deadline remains."""


def merge_tool_turns(env: Mapping[str, str]) -> int:
    """How many tool turns the merge/verify call may take before it must
    answer: the environment's integer (0 turns the tools off, the
    tool-less call), else the default; capped. An unreadable value is
    the default, not a failed review."""
    raw = env.get(MERGE_TOOL_TURNS_ENV, "").strip()
    if not raw:
        return MERGE_TOOL_TURNS
    try:
        return min(max(int(raw), 0), MERGE_TOOL_TURNS_MAX)
    except ValueError:
        return MERGE_TOOL_TURNS


def first_pass_scope(
    lens: str,
    diff: str,
    changed: frozenset[str],
    limit: int,
    other_limit: int = 0,
) -> frozenset[str]:
    """The paths a lens's first pass is held to: every changed path, except
    that a lens takes whole files in diff order until the diff text reaches
    its limit (the doc-claims lens's `limit`, every other lens's
    `other_limit`). The rest stay pending, so the continuation rounds hand
    them to the same lens."""
    return bounded_scope(
        diff, changed, limit if lens == DOC_CLAIMS_LENS_NAME else other_limit
    )


def bounded_scope(
    diff: str,
    paths: frozenset[str],
    limit: int,
    resume: Mapping[str, int] | None = None,
) -> frozenset[str]:
    """`paths` cut to whole files, in diff order, until their unread bytes
    reach `limit` -- at least one file. A file a lens already read part-way
    counts only for what is left of it (`resume` is where its chain
    stands). 0 is no bound."""
    if limit <= 0:
        return paths
    at = resume or {}
    taken: set[str] = set()
    size = 0
    for file in split_files(diff):
        if file.path not in paths:
            continue
        if taken and size >= limit:
            break
        taken.add(file.path)
        size += max(len(file.text.encode()) - at.get(file.path, 0), 1)
    return frozenset(taken) if len(taken) < len(paths) else paths


HALTED_REASON = (
    "not started: an earlier call in this review stopped it "
    "(BYOK, a refused key, or a failed lens)"
)
LATE_REASON = "not started: the review deadline had passed"
# The review wall's tail held back for the bounded post-lens calls
# (D1215): the lenses stop this far before the review deadline, so the
# merge/verify call -- and a delta review's carry-forward -- still has
# one full request timeout to run in when the lenses take the whole wall.
# The reserve is at most this share of the review wall, so a short wall
# is not handed mostly to calls that may not run.
POST_LENS_RESERVE_MAX_SHARE = 0.25
NO_BODY_REASON = "no lens body in the bundle"
SANDBOX_REFUSED_REASON = "not started: the sandbox could not be created"
"""The fixed reason a refused runner create renders (issue #926): the
refusal's own text -- exception message and Sprites API URL -- is debug
detail, kept on the trace and the telemetry; the draft and the post
render this."""
SPRITE_QUEUE_REASON = (
    "not started: no Sprite slot freed before the review's deadline "
    "reserved for the lens's own work"
)
"""The fixed reason a lens whose create waited out the org's capacity
429s and ran out of queue time renders: the wait's own record -- the
codes, the attempts, the seconds -- is on the trace and the telemetry,
and the draft and the post render this."""
SPRITE_QUEUE_REPROVISION_REASON = (
    "not run: its re-provision found no Sprite slot before the review's "
    "deadline reserved for the lens's own work"
)
"""The fixed reason a lens whose first runner already ran and failed,
whose re-provision's create then waited out the org's capacity 429s and
ran out of queue time, renders: "not started" would be false for a lens
whose first runner ran, so this reason says the re-provision, and the
note naming that runner is what the draft keeps beside it."""
NO_ATTEMPT_REASON = "no attempt was recorded"
"""The fixed reason a lens whose runner left no attempt renders (issue
#926): the runner's own note -- its error text -- stays on the Runner
line, the trace and the telemetry; the draft and the post render this."""

# ----------------------------------------------------------------- results


@dataclass(frozen=True)
class LensResult:
    """One selected lens, as the ledger leaves it. `outcome` is None only
    when no attempt was recorded (NOT RUN, with `reason`). `retry_pending`
    means the last attempt was retryable but the review ended before its
    retry ran; a retryable outcome is never clean. The next review of
    this head and body runs that retry."""

    lens: str
    index: int
    body_sha256: str | None
    outcome: AttemptOutcome | None
    attempts: int = 0
    escalated: bool = False
    retry_pending: bool = False
    reason: str = ""
    scope: frozenset[str] | None = None
    """Changed paths this lens was asked to read. None keeps the older
    rule: any unread path on any lens blocks approval."""
    withdrawn: tuple[Withdrawn, ...] = ()
    """Prior findings a recorded re-assessment (D73) removed, each with
    its stated reason and, for a revision, the finding that replaces it.
    Empty on a lens that ran, and on a reuse with no re-assessment."""
    reassess_note: str = ""
    """Controller text about the re-assessments (D73) recorded for this
    reused result, for the lens line; empty when there were none."""
    cause: str = ""
    """A NOT RUN lens's fixed cause label (`skip_causes`), when the site
    that settled it knew more than its reason constant says -- a runner
    failure's class. Empty elsewhere: `not_run_cause` reads the label off
    the fixed reason instead."""
    reprovision_note: str = ""
    """Controller text naming this lens's one re-provision (S3): the
    first runner failed before the lens's first model call and the lens
    ran once more on a fresh Sprite, with the first failure as the why, or
    (after `NOT_REPROVISIONED`) why it did not. Empty when no re-provision
    came up."""

    @property
    def state(self) -> LensState:
        return LensState.NOT_RUN if self.outcome is None else self.outcome.state


class Verdict(StrEnum):
    BLOCK = "block"
    APPROVE_WITH_CHANGES = "approve with changes"
    APPROVE = "approve"


_EVENT = {
    Verdict.BLOCK: ReviewEvent.REQUEST_CHANGES,
    Verdict.APPROVE_WITH_CHANGES: ReviewEvent.COMMENT,
    Verdict.APPROVE: ReviewEvent.APPROVE,
}


@dataclass(frozen=True)
class AgenticReview:
    lenses: tuple[LensResult, ...]
    findings: tuple[MintedFinding, ...]
    verdict: Verdict
    secrets: tuple[BridgeSecret, ...] = ()
    runner: RunnerReport | None = None
    committed_usd: str = "0"
    model_calls: int = 0
    flagged: tuple[str, ...] = field(default=(), repr=False)
    changed: frozenset[str] | None = None
    """The PR's changed paths. When set, every lens is held to all of
    them, whatever scope it was assigned."""
    runners: tuple[RunnerReport, ...] = ()
    """Every lens runner's report, so an unverified delete is named."""
    selection_note: str = ""
    settings_notes: tuple[str, ...] = ()
    """What the review did with the repo's settings (#1415): the lines it
    could not use, the tier and mode it ran on and any cap, the risk level,
    the merge verdict's reasons and the declared commands it had no time
    for. Controller text only, unlike `selection_note`, which quotes the
    lens picker's reply too, so the post can show it."""
    not_picked: tuple[tuple[str, str], ...] = ()
    """Picked names that did not run, with why."""
    planned_lenses: tuple[str, ...] = ()
    """The lens plan's loaded names, in plan order: the set this review
    was planned to run, whatever each lens then settled at. The eval
    driver's run file reads its `lenses_planned` from here; the picker's
    own refusals, which stop the review before any plan, leave it
    empty."""
    context_omissions: tuple[Omission, ...] = ()
    other_pull_requests: int = 0
    trace_id: str = ""
    round_log_note: str = ""
    round_log_cause: str = ""
    """The error class and strerror of a failed round-log write, with no
    filename (`_log_write_cause`), set beside `round_log_note`. The
    status line reads this, so the path-bearing Detail text in the note
    never has to be split back out of it."""
    ceiling_note: str = ""
    """Controller text about the review's dollar ceiling (D68), non-empty
    only when the reviewed repo's merge-base REVIEW.md carried a
    `review_ceiling_usd:` line that could not be used (round-1 review of
    #717, m-5), so a meant ceiling that silently fell back to the default
    is visible in the draft."""
    rerank_note: str = ""
    """Controller text recording the reviewed repo's path re-ranking
    (config slice S5, D81 Q6), non-empty only when the merge-base
    REVIEW.md carried a ranking line the parse accepted: it names what
    the settings deprioritized and says the ordering never dropped a
    file. Empty when nothing ranked, so an unconfigured review's draft
    reads exactly as it did."""
    fence_note: str = ""
    """Controller text pricing the dollar fence (issue #959): the first
    lens call's worst case and the settled spend at which the fence tells
    a lens to finalize. Empty when no lens call was reserved, so a dry
    run's draft reads as it did."""
    settle_overruns: tuple[str, ...] = ()
    """Per-settle notes for calls whose reported cost came in above the
    worst case reserved for them (D82's tripwire, round-1 review of
    #757), carried into the draft's cost line: the observable signal
    that a provider billed past the priced worst case."""
    merge: MergeResult | None = None
    suggest_fixes: bool = False
    """Whether the repo switched one-click fixes on (D1328). The draft
    renders a finding's `suggestion` only then, so no reply path -- a
    lens reply, a re-assessment, a reused result -- can publish one the
    repo did not ask for."""
    """The per-review merge/verify call's outcome (the plan's step 7,
    issues #822 and #823), when the review ran one: a review with no
    minted findings runs none, and None keeps those drafts exactly as
    they were. `applied` False fails the review closed -- REVIEW
    INCOMPLETE -- with the cause named in `note`; `applied` True carries
    the merge clusters, the downgrade and drop proposals (annotations
    the draft appends to their findings' lines, never verdict input) and
    the counts the draft's section reads."""
    endpoint_class: str = ""
    """Which endpoint class served the review's calls (config slice S10):
    `operator` for the operator's key, `tenant` for the installation's
    own endpoint, empty when no live model ran (a dry run, an offline
    provider). The draft's cost line names it, and the posted Cost
    section carries the same line."""
    carried_unverified: tuple[tuple[str, Finding, str], ...] = ()
    """Prior findings the delta review carries without a re-anchored,
    verified quote (#702): each with its carry-forward label, the
    finding exactly as the earlier record stored it, and the lens the
    record attributes it to (empty when no record field or id mapping
    can pin it -- the line still travels every surface either way).
    They are not reported as findings (a quote that does not verify at
    this head is not reported), but they are named in the draft and
    carried in the round record, so the next review re-offers them --
    never silently dropped (D73) -- and their severities still count
    for the verdict, because a failed re-anchor is not evidence the
    defect is fixed."""
    carried_raw: tuple[str, ...] = ()
    """Prior finding lines that do not parse (#702, round-1 M3): the
    record's own text, quoted verbatim in the draft's carried section and
    re-recorded, so the chain never loses them. Empty outside a delta
    review."""
    carried_omitted: int = 0
    """Verified findings the earlier record could not store (its
    8,192-character cap), carried forward as a count (#702, round-2
    Major B): the delta review cannot recover their text, but the
    omission is written into this review's own round record, so the next
    hop re-states the gap instead of the chain losing it after one hop.
    Zero outside a delta review."""
    carried_dropped: tuple[str, ...] = ()
    """The carry-forward reply's own findings dropped for an unknown
    severity (D54). The prior finding each restated still stands as
    recorded, but the reply may have meant to raise it, so the review's
    coverage stays incomplete."""
    resolved: tuple[tuple[str, str, Finding], ...] = ()
    """Prior findings the delta's new commits fixed (#702), each with its
    carry-forward label and the stated reason the carry-forward call
    gave. A resolution is accepted only for a finding whose file the
    delta touched."""
    delta_note: str = ""
    """Controller text about the delta review's own shape (#702): the
    fallback to the full diff when the delta range could not be fetched,
    or the note that nothing was carried because no earlier findings are
    recorded at the delta base."""
    delta_from: str = ""
    """The head this delta review builds on (#702), empty on a full
    review. The draft cites it; the service post cites it too."""
    delta_paths: frozenset[str] = frozenset()
    """The paths the delta touched that the pull request still changes
    (D83, round-1 review of #760): the coverage accounting's own input.
    A reused settled result read the pull request at the delta base and
    nothing more, so a file the delta added or modified cannot be
    claimed covered on reuse alone -- every path in this set must be
    read by a lens that ran this round, or it is unreviewed and the
    review cannot approve. Empty on a full review, and on a delta whose
    touched paths are unknown or leave the pull request's diff."""
    lens_decisions: tuple[LensDecision, ...] = ()
    """The delta review's per-lens decisions (D83): for every planned
    lens, whether this follow-up re-ran it on the whole pull request or
    reused the earlier review's settled result, each with the reason the
    coordinator gave. The decision is the coordinator's judgment over
    the incoming changes, never a fixed path-intersection rule; it is
    recorded here, in the telemetry and in the round record, and
    summarized in the post. Empty on a full review."""
    billed_usd: str = "0"
    """Known bills: the cost line's settled figure and the daily ledger's
    amount (D93). A served call with no usable cost is included at its
    reservation. $0 when every finished call was a refusal or a hold."""
    held_usd: str = "0"
    """Reservations kept because the request was written and never
    answered (D93). Counted in `committed_usd` for the in-review
    ceiling. Not a bill."""
    funding_source: str = ""
    """The operator funding source this review was pinned to (D94), or
    empty when the service has no source list. A short name the
    controller chose. Never a key."""
    review_error: str = ""
    """The fixed cause a refused key halted the review with (D92):
    `model key out of credit` or `model key refused`, the spend's own
    halt cause. Non-empty means this draft is an error or a partial
    record, not an ordinary review: with no verified finding, no clean
    run and no partial lens before the halt, the draft is the error
    report, with no Findings section to mistake for a clean bill; when a
    lens ran -- clean with its findings, or partial over the files it
    read -- the review is partial and the headline names what did not
    run. Empty on every review that ran on a served key."""
    grounding: GroundingOutcome | None = None
    """The grounding pre-pass's outcome (the protocol's step 4.3), from
    which the draft's tool-coverage section renders: what ran, what the
    wall budget never reached, which families carry no configured
    command, and which changed file types no configured tool covers -- the
    skill's coverage facts, stated for the report's coverage section.
    None when the pre-pass never ran (no lens ran, or every lens was
    reused); the draft omits the section then."""
    merge_verdict: MergeVerdict | None = None
    """The rule-based merge verdict (D1326), set by the review command
    only when the repo opted in. The status line carries it and the
    service publishes it as a commit status; None changes nothing."""

    @property
    def reused_lenses(self) -> frozenset[str]:
        """The planned lenses this delta review reused instead of run
        (D83). They appear in no lens entry, and their reuse covers the
        files their settled results read -- except the files the delta
        touched (`delta_paths`), which only a lens that ran this round
        can have read."""
        return frozenset(
            decision.lens for decision in self.lens_decisions if decision.reuse
        )

    @property
    def unreviewed_paths(self) -> tuple[str, ...]:
        return _unread_paths(self)

    @property
    def coverage_complete(self) -> bool:
        """Clean lenses that read every changed file, and a completed runner
        when this review started one.

        A settled lens reused from the ledger has no runner. A runner that
        failed after a clean lens (a keepalive refresh or delete, for
        example) is not complete coverage, so the review cannot approve.
        Unread paths block approval even when a lens's state was recorded
        clean, so a missing cause cannot approve a partial read. An outcome
        with no changed-file count predates the per-file gate and shows no
        coverage, so it blocks approval too. Context that was left out of
        the first turn, or a prior-round record for this pull request
        and this head that did not fit, is the same kind of gap: the
        review cannot approve on a partial picture of this head. So is a
        finding dropped for an unknown severity, which could have been a
        Blocker. A superseded round, and a line that names another pull request
        or no pull request, are not that gap. A lens is held to its own
        entries only (#692): one clean run of that lens covers it, however
        its other entries -- an earlier NOT RUN, a later NOT RUN -- ended;
        the failures stay in the draft, marked recovered. A lens held
        partial only by a lens-scoped timeout -- a timed-out lens command
        or the lens's own wall clock (#940, Brandon's Dec 1 decision) --
        is covered when another lens ran clean, the unread-file gate
        having already held every changed file read; with no clean lens
        anywhere it blocks, its partial verdict being the only coverage
        the review has."""
        return not self.coverage_gap

    @property
    def coverage_gap(self) -> str:
        """Why `coverage_complete` is false, one of `notes.COVERAGE_GAPS`,
        or "" when it is true (D1355). The first that holds, in the order
        the rule checks them."""
        if gap := _lens_gap(self):
            return gap
        if self.merge is not None and not self.merge.applied:
            # The merge/verify call could not run or did not reconcile
            # (the plan's step 7): the synthesis the review claims is
            # then not the synthesis it ran, so the review fails closed
            # with the refusal named, exactly as a lens gap does.
            return GAP_MERGE
        if self.runner is not None and self.runner.status is not RunnerStatus.COMPLETED:
            return GAP_RUNNER
        return ""

    @property
    def proposed_event(self) -> ReviewEvent:
        return _EVENT[self.verdict]

    @property
    def event(self) -> ReviewEvent:
        proposed = self.proposed_event
        if proposed is ReviewEvent.APPROVE and not self.coverage_complete:
            return ReviewEvent.COMMENT
        return proposed

    @property
    def verified(self) -> tuple[MintedFinding, ...]:
        return tuple(f for f in self.findings if f.verified)

    @property
    def unverified(self) -> tuple[MintedFinding, ...]:
        return tuple(f for f in self.findings if not f.verified)


def mint(
    lenses: Sequence[LensResult], advisory: frozenset[str] = frozenset()
) -> tuple[MintedFinding, ...]:
    """IDs in each attested lens's findings order, verified or not -- the
    last attempt's reply order, with the earlier attempts' carried
    verified findings appended (#691). An attempt that is not attested
    contributes nothing, whatever it carries. A finding from a lens in
    `advisory` is minted optional (`MintedFinding.advisory`)."""
    minted = []
    for result in lenses:
        if (
            result.outcome is None
            or result.outcome.attestation is not Attestation.ATTESTED
        ):
            continue
        for n, checked in enumerate(result.outcome.findings, start=1):
            minted.append(
                MintedFinding(
                    f"L{result.index}-F{n}",
                    result.lens,
                    checked.finding,
                    checked.verified,
                    "" if checked.source is None else checked.source.value,
                    checked.problem,
                    checked.drift,
                    advisory=result.lens in advisory,
                )
            )
    return tuple(minted)


def rank(findings: Sequence[MintedFinding]) -> tuple[MintedFinding, ...]:
    """Severity first (a Blocker floats to the top), then verdict-setting
    before not, then the minted order."""
    order = {f.id: i for i, f in enumerate(findings)}
    return tuple(
        sorted(
            findings,
            key=lambda f: (
                f.finding.severity.rank,
                not f.sets_verdict,
                order[f.id],
            ),
        )
    )


def decide(
    findings: Sequence[MintedFinding],
    *,
    carried_setting: Sequence[Severity] = (),
) -> Verdict:
    """From the verified verdict-setting findings: only an introduced
    defect that is not optional (`MintedFinding.advisory`) sets the verdict. A Blocker requests changes. A Major or a
    Minor means approve with changes (D55).

    `carried_setting` is the delta review's extra (#702): the severities
    of the carried-but-unre-anchored prior findings, which count as
    verdict-setting without being verified at this head -- they were
    verified findings of the earlier review of this pull request's code,
    and a failed re-anchor is not evidence the defect is fixed, so a
    standing prior Blocker can never become an approval."""
    setting = [f.finding.severity for f in findings if f.verified and f.sets_verdict]
    setting.extend(carried_setting)
    if any(s.rank <= Severity.BLOCKER.rank for s in setting):
        return Verdict.BLOCK
    if any(s is Severity.MAJOR or s is Severity.MINOR for s in setting):
        return Verdict.APPROVE_WITH_CHANGES
    return Verdict.APPROVE


def _marked(finding: MintedFinding, lenses: frozenset[str]) -> MintedFinding:
    """One finding with its `advisory` flag set from its attributions: true
    only when every lens it is attributed to is optional. A finding a
    required lens also reported keeps counting, and its primary `lens`
    becomes the first required one, because the round record keeps only
    the primary lens: a later delta round must still read it as required
    when it carries the finding forward."""
    attributed = finding.lenses or (finding.lens,)
    required = [name for name in attributed if name not in lenses]
    if not required:
        return replace(finding, advisory=True)
    if finding.lens in lenses:
        return replace(finding, lens=required[0], advisory=False)
    return replace(finding, advisory=False)


def with_advisory(review: AgenticReview, lenses: frozenset[str]) -> AgenticReview:
    """The review with the optional lenses' findings marked advisory, then
    ranked again and the verdict recomputed without them. `mint` already
    marks a lens's own findings, so the dedupe and the merge prefer a
    required lens's restatement as a cluster's representative; this pass
    covers what the carry-forward and the re-assessment added after them.
    A carried prior finding that did not re-anchor counts toward the
    verdict unless its recorded lens is optional. Applied once, after
    every composition step and before the round record is written."""
    if not lenses:
        return review
    labels = {identifier: lens for identifier, _f, lens in review.carried_unverified}
    findings = rank(tuple(_marked(f, lenses) for f in review.findings))
    return replace(
        review,
        findings=findings,
        verdict=decide(
            findings,
            carried_setting=tuple(
                finding.severity
                for identifier, finding, _lens in review.carried_unverified
                if finding.sets_verdict and labels.get(identifier) not in lenses
            ),
        ),
    )


def merged_secrets(
    diff: DiffSecrets, found: Sequence[BridgeSecret]
) -> tuple[BridgeSecret, ...]:
    """The review's possible committed secrets (D33, issue #1417): the
    controller's scan of the whole diff first, the lines this pull request
    adds ahead of the ones it only shows, then what the lenses' tools hit
    elsewhere. A diff line is listed once, under its vendor pattern rather
    than the generic `assignment` one, and a tool's hit on a line the scan
    already lists adds nothing. A removed line is numbered on the old side
    and any other on the new one, so two with one number are two places,
    and a removed one does not cover a tool's read of HEAD."""
    labels: dict[tuple[str, int | None, str], list[str]] = {}
    for hit in diff.findings:
        labels.setdefault((hit.path, hit.line, hit.side), []).append(hit.label)
    in_diff: list[BridgeSecret] = []
    covered: set[tuple[str | None, int | None, str, bool]] = set()
    for (path, line, side), names in labels.items():
        vendor = [name for name in names if name != ASSIGNMENT]
        label = ", ".join(dict.fromkeys(vendor or names))
        removed = side == "removed"
        old = removed or side == "context"
        in_diff.append(
            BridgeSecret(label, path, line, old, in_diff=True, removed=removed)
        )
        covered |= {
            (path, line, name, preexisting)
            for name in (*names, ASSIGNMENT)
            for preexisting in ((True,) if removed else (True, False))
        }
    in_diff.sort(key=lambda secret: secret.preexisting)
    elsewhere = (
        s for s in found if (s.path, s.line, s.label, s.preexisting) not in covered
    )
    return (*in_diff, *dict.fromkeys(elsewhere))


def synthesize(
    lenses: Sequence[LensResult],
    secrets_found: Sequence[BridgeSecret] = (),
    runner: RunnerReport | None = None,
    spend: Spend | None = None,
    flagged: Sequence[str] = (),
    context_omissions: Sequence[Omission] = (),
    other_pull_requests: int = 0,
    ceiling_note: str = "",
    rerank_note: str = "",
    grounding: GroundingOutcome | None = None,
    endpoint_class: str = "",
    funding_source: str = "",
    advisory: frozenset[str] = frozenset(),
    diff_secrets: DiffSecrets = NO_SECRETS,
) -> AgenticReview:
    """The review's mechanical synthesis. `diff_secrets` is the
    controller's scan of the whole diff: its hits are listed and its
    values scrubbed whatever the lenses read, so neither depends on a
    tool call or on a lens having run (issue #1417)."""
    findings = rank(dedupe(mint(lenses, advisory)))
    return AgenticReview(
        tuple(lenses),
        findings,
        decide(findings),
        merged_secrets(diff_secrets, secrets_found),
        runner,
        "0" if spend is None else str(spend.committed_usd),
        0 if spend is None else spend.calls,
        tuple(dict.fromkeys((*diff_secrets.values, *flagged))),
        context_omissions=tuple(context_omissions),
        other_pull_requests=other_pull_requests,
        ceiling_note=ceiling_note,
        rerank_note=rerank_note,
        grounding=grounding,
        settle_overruns=tuple(spend.overruns) if spend is not None else (),
        fence_note="" if spend is None else dollar_fence_note(spend),
        endpoint_class=endpoint_class,
        billed_usd="0" if spend is None else str(spend.billed_usd()),
        held_usd="0" if spend is None else str(spend.held_usd),
        funding_source=funding_source,
        review_error="" if spend is None else spend.halted_cause,
    )


_ENDPOINT_SERVED = {
    "operator": "the operator's model endpoint",
    "tenant": "the installation's own model endpoint",
}


def endpoint_class(model: LensModel) -> str:
    """Which endpoint class the review's model calls run on (config
    slice S10): `tenant` for the installation's own endpoint,
    `operator` for the operator's key, empty when no live provider is
    behind the model (a dry run's scripted model). Read from the
    provider's own name, so a new provider class cannot silently pass
    as either."""
    provider = getattr(model, "provider", None)
    name = getattr(provider, "name", "")
    if not isinstance(name, str):
        return ""
    if name.startswith("tenant-endpoint:"):
        return "tenant"
    if name.startswith("openrouter:"):
        return "operator"
    return ""


def _credit_refusal(model: LensModel, per_lens_usd: Decimal) -> str:
    """The up-front key-credit refusal (D92), or the empty string when
    none applies. The planned review's minimum credit is the smaller of
    the largest reservation one call holds -- the per-call input cap
    priced at the endpoint's rates, the adapter's figure -- and the
    per-lens dollar budget the plan itself prices one lens's work at: a
    key that cannot fund that cannot start the review, whatever the
    refits might shrink later. A model that carries no key-credit seam --
    a dry run's scripted model, the tenant endpoint whose bounds are its
    own caps and the operator's price table -- accepts, as does a key
    that reports no credit limit to compare against."""
    remaining = getattr(model, "remaining_credit_usd", None)
    largest = getattr(model, "largest_call_reservation", None)
    if not callable(remaining) or not callable(largest):
        return ""
    left, one_call = remaining(), largest()
    if left is None or one_call is None or left >= min(one_call, per_lens_usd):
        return ""
    return KEY_OUT_OF_CREDIT


def _rerank_note(
    files: Sequence[FileDiff], path_ranks: PathRanks | None, redactor: Redactor
) -> str:
    """The draft note recording the reviewed repo's path re-ranking (S5):
    empty when the config ranks nothing. The paths in it are quoted as
    data by `diffs.rerank_note` against this redactor; the draft scrubs
    the whole note again with its own, fuller scrubber, the way the
    selection note is scrubbed."""
    if path_ranks is None:
        return ""
    return rerank_note(files, path_ranks, scrub=lambda text: redactor(text).text)


# --------------------------------------------------------------- the review


@dataclass
class _CountedModel:
    """The lens's traced model with an attempted-turn counter beside it:
    the re-provision retries only a runner that failed before the lens's
    first model call, and the counter is how that is known. A turn is
    counted when it is attempted, not when it answers -- a model call
    that raised (a BYOK refusal, a transport error) is still a call the
    re-provision must not sit behind. The dollar side needs no counter --
    the turn itself reserves its spend before it is sent, though a
    reservation can also be made by a call the counter never sees, so
    the reservation ledger, not this counter, is what spend accounting
    reads."""

    model: LensModel
    turns: list[Any] = field(default_factory=list)
    name: str = ""

    def __post_init__(self) -> None:
        # The wrapper carries the wrapped model's name.
        self.name = self.model.name

    def __getattr__(self, name: str) -> Any:
        # The loop asks the model beyond the members below (the request
        # timeout, the prefix room, the per-call limits); a counting
        # wrapper delegates whatever it does not carry itself. Dunder
        # lookups stop here --
        # a copy or a pickle asking this wrapper for the model's own
        # protocol must not receive it.
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.model, name)

    def worst_case_usd(self, request: TurnRequest) -> Decimal:
        return self.model.worst_case_usd(request)

    def output_tokens_within(self, request: TurnRequest, budget_usd: Decimal) -> int:
        return self.model.output_tokens_within(request, budget_usd)

    def turn(self, request: TurnRequest) -> ModelTurn:
        self.turns.append(request)
        return self.model.turn(request)


def _re_provision_note(
    report: RunnerReport | None,
    turns_made: int,
    deadline: float,
    clock: Clock,
    scrub: Callable[[str], str],
) -> str | None:
    """Why the lens's runner gets its one re-provision, or None when it
    does not: the first runner failed before the lens's first model call
    -- provisioning, staging, or any pre-model runner failure -- and the
    review deadline still has room for a fresh Sprite. A failure after
    any model call is never retried, and neither is a wall the first
    runner already spent. The note is the first failure's own text,
    scrubbed, as the draft's lens line and the telemetry event carry it."""
    if turns_made:
        return None
    if report is not None and report.status is not RunnerStatus.FAILED:
        return None
    if clock.monotonic() >= deadline:
        return None
    return "the create was refused" if report is None else scrub(report.note)


# The fallback breaker's failure signature: a runner report's note with
# the runner's own name replaced (every lens's runner name differs, and
# the name is not what the signature is about) and the timing label the
# runner's span wrapper prefixes its boundary errors with removed (the
# label names the attempt's own seconds). What remains is the failure's
# step and its own text, which is what repeating looks like.
_LABELLED_AT_RE = re.compile(
    r"^[^:]*?failed after \d+(?:\.\d+)?s \(\d+(?:\.\d+)?s into the run\): "
)
_RUNNER_TOKEN_RE = re.compile(r"cqa-rev-[a-z0-9-]+")
_FALLBACK_SIGNATURE_CHARS = 200


def _fallback_signature(note: str) -> str:
    """The comparable shape of one pre-model runner failure: the timing
    label and the runner's name out, the rest flattened and capped, so
    two attempts' notes of the same failure sign the same."""
    flat = _LABELLED_AT_RE.sub("", note)
    flat = _RUNNER_TOKEN_RE.sub("<runner>", flat)
    return " ".join(flat.split())[:_FALLBACK_SIGNATURE_CHARS]


@dataclass
class _Session:
    """What the runner session leaves behind for synthesis."""

    bridges: list[Bridge] = field(default_factory=list)
    secrets: list[BridgeSecret] = field(default_factory=list)

    def flagged(self) -> tuple[str, ...]:
        return tuple(v for b in self.bridges for v in b.flagged())


def limits_for_lens(env: Mapping[str, str], **flags: str | None) -> AgenticLimits:
    """The limits one lens run uses. A flag wins over its `ATLAS_*` variable.

    This is the reader `review_lens` is given. The one-shot `review`
    command does not call it, so those settings cannot refuse that path.
    """
    return load_agentic_limits(env, **flags)


def model_for_lens(
    provider: OpenRouterProvider, limits: AgenticLimits
) -> OpenRouterLensModel:
    """The live adapter bound to the same resolved limits as the loop.
    The cross-limit relations are not the adapter's to check: the review's
    derivation re-checks them against the totals it derives (D68)."""
    return OpenRouterLensModel(provider, per_call=limits.resolve(cross_limits=False))


def review_lens(
    event: PrEvent,
    lens: str,
    diff: str,
    trees: SourceTrees,
    *,
    library: LensLibrary,
    model: LensModel,
    limits: AgenticLimits,
    ledger: AttemptLedger,
    sprites: SpritesApi,
    runner_ledger: RunnerLedger,
    redactor: Redactor,
    clock: Clock,
    context: Sequence[UntrustedBlock] = (),
    context_omissions: Sequence[Omission] = (),
    round_log: RoundLog | None = None,
    prior_chars: int = PRIOR_ROUND_CHARS,
    telemetry: Telemetry | None = None,
    nonce: Callable[[], str] = lambda: secrets.token_hex(NONCE_BYTES),
    bridge_root: str = BRIDGE_ROOT,
    contract: str | None = None,
    task_socket: str = SOCKET_PATH,
    trace: ReviewTrace | None = None,
    evidence_digest: str | None = None,
    run_proposals: tuple[CommandProposal, ...] = (),
    approval_channel: ApprovalChannel | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    history: HistoryBundle | None = None,
    pr_body: str = "",
    tool_log: Callable[[str], None] | None = None,
    ci_backing: Mapping[tuple[str, str], Conclusion] | None = None,
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> AgenticReview:
    """Review `event` with one lens. The limits are resolved before any
    model, runner or ledger work. Brandon's provisional defaults are
    accepted. A limit cleared to unset is refused outright
    (`LimitsUnsetError`). A model that names its own `per_call` bounds
    must name these; a different set is refused before any of that work.
    A model that names none is not checked. The runner holds a Sprite
    task for the length of the lens and deletes it on the way out.

    Spans are recorded when `trace` is passed, or when
    `ATLAS_OTEL_ENDPOINT` is set in the environment. With neither, no
    exporter is built. JSONL telemetry is unchanged. `evidence_digest` is
    D73's evidence-snapshot digest: when given, a reused settled lens is
    checked for newer evidence and re-assessed when it has some.
    `run_proposals` and `approval_channel` are the S7 allow-list
    proposals (config slice S7, D88) and the approval channel they become
    requests on; the decided channel is pre-approval (D88's update:
    installation admins pre-approve on the S10 settings page, part B --
    no live approval during a review); until part B lands the live
    review passes the operator's `PreApproved` set (D1278)."""
    funding = noted_funding_source()
    resolved = limits.resolve()
    declared = getattr(model, "per_call", None)
    if declared is not None and declared != resolved:
        raise ValueError("the model's per-call limits differ from this review's limits")

    diff_secrets = scan_diff(diff)

    def one(active: ReviewTrace) -> AgenticReview:
        blocks, omissions, other_pull_requests, _slow = _review_context(
            event, context, context_omissions, round_log, prior_chars, redactor
        )
        ran = _traced_lens(
            active,
            event,
            lens,
            diff,
            trees,
            library=library,
            model=model,
            limits=limits,
            ledger=ledger,
            sprites=sprites,
            runner_ledger=runner_ledger,
            redactor=redactor,
            clock=clock,
            context=blocks,
            telemetry=telemetry,
            fence_nonce=nonce(),
            bridge_root=bridge_root,
            contract=contract,
            task_socket=task_socket,
            index=1,
            evidence_digest=evidence_digest,
            run_proposals=run_proposals,
            approval_channel=approval_channel,
            setup=setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            history=history,
            pr_body=pr_body,
            tool_log=tool_log,
            ci_backing=ci_backing,
            unpack=unpack,
            diff_secrets=diff_secrets,
        )
        single = synthesize(
            [ran.result],
            ran.secrets,
            # The same recovery rule the pooled review applies: a
            # re-provisioned lens's earlier failed runner does not hold
            # the single-lens review's coverage back when its standing
            # runner completed (D1036), while an unverified delete of
            # either still blocks and is the report the Runner line
            # shows.
            _combined_runner(_marked_run_reports((ran,))),
            ran.spend,
            ran.flagged,
            context_omissions=omissions,
            other_pull_requests=other_pull_requests,
            endpoint_class=endpoint_class(model),
            funding_source=funding,
            diff_secrets=diff_secrets,
        )
        # The evidence digest is stored with the record (D73) whether the
        # review ran one lens or the whole plan: a later delta review's
        # trigger reads it.
        return _record_round(
            round_log, event, single, redactor, evidence_digest, trees.base_sha
        )

    return _traced_review(event, trace, redactor, one)


def _limits_note(derivation: Derivation) -> str:
    """The draft's controller text about the review's limits: the
    ceiling's note (D68) and the repo wall's (D1165), which names a wall
    the operator's bounds moved."""
    return " ".join(
        note for note in (derivation.ceiling_note, derivation.wall_note) if note
    )


def post_lens_reserve_s(model: LensModel, review_wall_s: float, delta: bool) -> float:
    """The seconds the lens phase leaves at the end of the review wall
    for the bounded post-lens calls (D1215): one full request timeout
    for the merge/verify call, and one more for a delta review's
    carry-forward, capped at `POST_LENS_RESERVE_MAX_SHARE` of the wall.

    The lenses' own stops already keep one request timeout before the
    deadline they are given (`lens_loop._finalize_reserve`), but the
    continuation rounds ran until that deadline, so the review deadline
    had passed by the time the merge call -- the step that dedupes one
    defect several lenses reported -- was due, and `_reserved_turn`
    refused it: #1093's two wall-capped runs (Dec 9) posted 60 and 61
    findings for 16 distinct locations, with no merge applied.
    A model that names no timeout (a test double) gets no reserve, as
    the lens loop's own clock checks do not gate it either."""
    timeout_s = getattr(model, "timeout_s", None)
    if not timeout_s or timeout_s <= 0:
        return 0.0
    calls = 2 if delta else 1
    return min(timeout_s * calls, review_wall_s * POST_LENS_RESERVE_MAX_SHARE)


def _reserve_note(reserve_s: float, review_wall_s: float) -> str:
    """The draft's controller text naming the post-lens reserve (D1215),
    so a lens's `review_wall_s` stop that fires before the configured
    wall reads as the reserve, not as a clock that ran short. Empty when
    nothing was reserved."""
    if reserve_s <= 0:
        return ""
    return (
        f"The lenses stopped {reserve_s:.0f}s before the {review_wall_s:.0f}s "
        "review wall; that time is held for the merge call (D1215)."
    )


def review_lenses(
    event: PrEvent,
    lenses: Sequence[str],
    diff: str,
    trees: SourceTrees,
    *,
    library: LensLibrary,
    model: LensModel,
    limits: AgenticLimits,
    ledger: AttemptLedger,
    sprites: SpritesApi,
    runner_ledger: RunnerLedger,
    redactor: Redactor,
    clock: Clock,
    context: Sequence[UntrustedBlock] = (),
    context_omissions: Sequence[Omission] = (),
    round_log: RoundLog | None = None,
    prior_chars: int = PRIOR_ROUND_CHARS,
    telemetry: Telemetry | None = None,
    nonce: Callable[[], str] = lambda: secrets.token_hex(NONCE_BYTES),
    bridge_root: str = BRIDGE_ROOT,
    contract: str | None = None,
    task_socket: str = SOCKET_PATH,
    model_for: Callable[[], LensModel] | None = None,
    picker_spend: PickerSpend = (0, Decimal(0)),
    trace: ReviewTrace | None = None,
    evidence_digest: str | None = None,
    delta: DeltaScope | None = None,
    path_ranks: PathRanks | None = None,
    operator_ceiling_max: Decimal | None = None,
    operator_wall_max: float | Callable[[], float] | None = None,
    installation: InstallationLimits | None = None,
    tier_scale: TierScale | None = None,
    run_proposals: tuple[CommandProposal, ...] = (),
    approval_channel: ApprovalChannel | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    history: HistoryBundle | None = None,
    history_source: Callable[[PrEvent], HistoryBundle | None] | None = None,
    pr_body: str = "",
    tool_log: Callable[[str], None] | None = None,
    ci_backing: Mapping[tuple[str, str], Conclusion] | None = None,
    unpack: UnpackLimits = DEFAULT_UNPACK,
    fleet: ReviewFleet | None = None,
    not_picked: tuple[tuple[str, str], ...] = (),
) -> AgenticReview:
    """Run every named lens, up to `pool_size` at once, then one combined
    verdict. Each lens gets its own runner name. A changed file a lens
    left unread is handed back to that same lens as a continuation, for up
    to `MAX_CONTINUATIONS` rounds, while a call and the review clock remain.
    Partial coverage still cannot approve. `picker_spend` is the calls and
    dollars the lens picker already committed; they count toward this
    review's `max_calls` and `reservation_usd`.

    `not_picked` is the picked lenses that did not run, with why: the
    review carries it before its round record is written, so the stored
    event is the one the review posts (#678).

    `path_ranks` is the reviewed repo's path-ranking config (config slice
    S5, D81 Q6), read from the merge-base tree by `repo_config` before
    this entry point is called: it re-orders the changed-file listing
    every lens's first turn presents -- ordering only, never exclusion,
    every changed file still listed and still held to every lens -- and
    the re-ranking is recorded in the draft's note. Q25 (whether anything
    may be excluded from review at all) is untouched.

    Config slice S7 (D88): `run_proposals` are the reviewed repo's
    proposed additions to the #734 execution-tool allow-list, read from
    the default-branch `REVIEW.md` before this entry point is called;
    `approval_channel` is the approval channel they become requests on.
    Issue #819 (D95): `setup` is the reviewed repo's setup spec -- it
    runs with egress still allowed, before the deny-all flip and before
    anything of the review is uploaded or unpacked, on every lens's own
    runner.
    The decided channel is pre-approval (D88's update): installation
    admins pre-approve a repo's extra commands on the S10 settings page
    (part B), the run reads that pre-approved set once at start, and
    there is no live approval during a review -- until part B lands the
    live review passes the operator's `PreApproved` set (D1278). A proposal is never
    auto-granted: a blocked `run_tests` command routes to the channel,
    every outcome other than an explicit approval denies, and an
    approved addition lives in run-scoped state that dies with the lens
    run's own runner.

    One review span covers every lens, and each lens run, pooled or a
    continuation, is a lens span under it. Spans are recorded as
    `review_lens` describes. One fence nonce covers the review (D65):
    every lens's shared diff prefix fences the diff with it, so the
    prefixes are byte-identical and the lenses share one cached block.

    D68: the review-wide limits are derived from the planned lens count
    (`len(lenses)`) and the picker's committed spend, under the absolute
    per-review dollar ceiling -- the reviewed repo's merge-base `REVIEW.md`
    value when it sets one, else the configured ceiling, else the default.
    The derivation happens before any lens runs, so a configuration it
    refuses stops the review before any lens runs; the CLI validates the
    same refusals before its picker spends (round-1 review of #717, m-3).
    Config slice S9: `operator_ceiling_max` clamps a repo-raised ceiling
    to the operator's max per review, and the clamp is named through
    D68's ceiling note.

    D1163: the diff's size scales the derived review-wide limits past
    `review_wide.SIZE_BASE_BYTES`. `operator_ceiling_max` also caps the
    size-scaled default ceiling, and `operator_wall_max` caps the
    size-scaled wall. Given as a callable it is read again after the
    history acquisition, the last slow step before the review clock
    starts.

    D1169: `installation` carries the installation's settings-page
    defaults for the ceiling and the wall. Each applies only when the
    reviewed repo's `REVIEW.md` does not set that value, and is clamped
    and noted the way the repo's own value is.

    D73: `evidence_digest` is the digest of the evidence snapshot this
    review gathered (the CI block's and the conversation's gathered data,
    `reassess.snapshot_digest`). It is stored with every attempt this
    review finishes, and a reused settled lens whose stored digest differs
    from it -- or that carries none -- earns one bounded re-assessment call
    against this review's shared spend and wall clock.

    D79 and D83: `delta` marks this as a delta review -- the follow-up
    to a review that finished while a push was held back. The subject is
    still the whole pull request at this head: the lenses run on the
    full pull request diff, with the incremental diff
    (`delta_from..head`) highlighted in the first turn as the new
    material, and a re-run lens may report findings anywhere in the pull
    request, unchanged content included. Before any lens runs, the
    coordinator judges each planned lens -- one bounded, tool-less call
    over the incremental diff, the fresh evidence blocks and the lens
    names with their concern summaries -- whether to re-run it or reuse
    the earlier review's settled result; a reused lens does not run, its
    earlier findings stand, and its files count as covered -- except the
    files the delta touched, which only a lens that ran this round can
    have read, so an uncovered one is unreviewed and the review cannot
    approve (round-1 review of #760, Major A). A reused lens whose
    evidence snapshot moved since the earlier review -- or that carries
    no digest -- earns its one bounded D73 re-assessment after the
    carry-forward composes (round-1 review of #760, Major B). After the
    lenses settle, the earlier review's findings (the
    round log's records at the scope's `delta_from`) are carried forward
    through one bounded carry-forward call: re-stated findings
    re-anchored and quote-checked against this head, the new commits'
    fixes marked resolved on evidence the delta removed their cited
    code, everything else carried as it was recorded, never silently
    dropped.

    After the mechanical synthesis, one bounded merge/verify call (the
    plan's step 7, `synthesis.py`) judges the findings the exact dedupe
    could not: merging what is one defect in different words, recording
    lens tensions, checking the conversation and the prior rounds, and
    verifying each finding's line-numbered evidence. Every downgrade or
    drop it proposes is an annotation -- the verdict is computed over
    the findings as the controller verified them -- and a call the
    limits refuse, or a reply the contract refuses twice (it gets one
    repair turn), fails the review
    closed with the findings standing unmerged."""
    funding = noted_funding_source()
    # The ceiling read holds the run's configured limits: a big
    # merge-base tarball the run accepted is not re-refused at a default
    # here, which would silently stand the default ceiling up for
    # exactly the big repositories the raise exists for.
    config = read_repo_config(trees.base, unpack)
    read = config.ceiling
    ceiling_set, ceiling_source = pick_ceiling(read.value, installation)
    effective, clamp_note = clamp_repo_ceiling(
        ceiling_set, operator_ceiling_max, ceiling_source
    )
    wall_set, wall_source = pick_wall(config.wall.value, installation)

    def derive() -> tuple[Limits, Derivation]:
        return derive_review_wide(
            limits,
            len(lenses),
            picker_spend[0],
            picker_spend[1],
            repo_ceiling=effective,
            repo_ceiling_note=" ".join(
                note for note in (read.note, clamp_note, config.wall.note) if note
            ),
            # D1165: the repo's own wall, from the same merge-base read;
            # D1169: else the installation's default.
            repo_wall_s=wall_set,
            repo_wall_source=wall_source,
            # D1163: a diff past the base size scales the derived limits,
            # up to the operator's max per review and longest wall. A
            # callable cap is read at each derivation: it is what is left
            # of a cap counted from the command's start.
            diff_bytes=len(diff.encode("utf-8")),
            ceiling_max=operator_ceiling_max,
            wall_max_s=(
                operator_wall_max()
                if callable(operator_wall_max)
                else operator_wall_max
            ),
            # D1177: the model tier's price and wall factors.
            tier_scale=tier_scale,
        )

    derived, derivation = derive()
    # Scanned once per review, over the whole diff (D33): the lenses scrub
    # with the values, and the synthesis reports the hits.
    diff_secrets = scan_diff(diff)
    refusal = _credit_refusal(model, derivation.per_lens_usd)
    if refusal:
        # The key's remaining credit cannot fund the review's smallest
        # call (D92): the review stops before any lens fans out, and the
        # draft and the posted comment name the fixed cause instead of
        # running a review that fails call after call into an
        # incomplete-looking stop.
        spend = spend_for_picker(derived, picker_spend, derivation=derivation)
        spend.halt(refusal)
        stopped = tuple(
            LensResult(
                name, index, None, None, reason=f"not started: {refusal}"
            )
            for index, name in enumerate(lenses, start=1)
        )  # fmt: skip
        error = synthesize(
            stopped,
            spend=spend,
            ceiling_note=_limits_note(derivation),
            endpoint_class=endpoint_class(model),
            funding_source=funding,
            diff_secrets=diff_secrets,
        )

        def refused(active: ReviewTrace) -> AgenticReview:
            if delta is not None:
                # A delta review that stops at the credit preflight still
                # carries the earlier review's findings (D92's fix round
                # 4): the carry-forward composes them through its fallback
                # -- the carry call itself is refused on the halted spend,
                # so no model call is made -- and a prior Blocker is never
                # dropped because the lenses never ran. The lenses stay
                # NOT RUN and the credit refusal stays the review error.
                fence_nonce = nonce()
                records, log_note = _records_at(round_log, event, delta.delta_from)
                changed = frozenset(f.path for f in split_files(diff))
                return _with_carryforward(
                    error,
                    event,
                    delta,
                    records,
                    log_note,
                    diff,
                    trees,
                    changed,
                    model,
                    spend,
                    derived,
                    clock,
                    clock.monotonic() + derived.review_wall_s,
                    fence_nonce,
                    contract or finding_contract(),
                    active,
                    redactor,
                    unpack=unpack,
                )
            return error

        return _traced_review(event, trace, redactor, refused)
    # The pull request's real history is built once, before the fan-out:
    # one controller-side acquisition per review, and every lens's
    # runner gets the same bundle. A source that acquires nothing -- a
    # failed fetch, a bundle over the runner's cap, or none configured --
    # is the named no-history gap on the history tools, exactly as
    # before the wiring existed. A bundle passed in directly (the eval
    # path) is left alone: the source, when there is one, replaces it
    # only by acquiring (round 1 of #860: the assignment used to clobber
    # the parameter with None whenever no source was configured, which
    # silently dropped the fixture's bundle on the eval path).
    if history_source is not None:
        history = history_source(event)
        if callable(operator_wall_max):
            # The acquisition can take minutes and the review clock has
            # not started: derive again so the time it took comes off
            # what is left of the wall's cap (D1163, review round 3).
            derived, derivation = derive()

    background = _BackgroundPasses()

    def run(active: ReviewTrace) -> AgenticReview:
        runners: ReviewRunners | None = None
        try:
            with review_runners() as runners:
                return run_lenses(active)
        finally:
            # A stop already waited for these runners too: no second
            # budget for them below.
            if runners is not None and runners.until is not None:
                background.stop(runners.until)

    def run_lenses(active: ReviewTrace) -> AgenticReview:
        review = _review_lenses(
            active,
            event,
            lenses,
            diff,
            trees,
            diff_secrets=diff_secrets,
            library=library,
            model=model,
            limits=limits,
            ledger=ledger,
            sprites=sprites,
            runner_ledger=runner_ledger,
            redactor=redactor,
            clock=clock,
            context=context,
            context_omissions=context_omissions,
            round_log=round_log,
            prior_chars=prior_chars,
            telemetry=telemetry,
            nonce=nonce,
            bridge_root=bridge_root,
            contract=contract,
            task_socket=task_socket,
            model_for=model_for,
            resolved=derived,
            derivation=derivation,
            picker_spend=picker_spend,
            evidence_digest=evidence_digest,
            delta=delta,
            path_ranks=path_ranks,
            run_proposals=run_proposals,
            approval_channel=approval_channel,
            setup=setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            history=history,
            pr_body=pr_body,
            # The eval run's diagnostic sink reaches the lenses only
            # through this pass-through; dropping it here made every
            # --tool-log file empty while the lenses made their calls
            # (the validation run's blocker 3).
            tool_log=tool_log,
            ci_backing=ci_backing,
            background=background,
            fleet=fleet,
            unpack=unpack,
            not_picked=not_picked,
            # Issue #1012: the repo's merge-base grounding budget, None
            # for the bridge's default.
            grounding_budget_s=config.grounding_budget.value,
        )
        if fleet is None:
            return review
        # The base's own destroy report joins the draft's runners before
        # the review is finalised, so an unverified delete is named like
        # a lens runner's (issue #1159).
        report = fleet.dispose()
        if report is None or report.cleanup is not CleanupStatus.DESTROY_UNVERIFIED:
            return review
        if telemetry is not None:
            telemetry.record(
                "fleet", "base delete unverified", {"base": report.runner_name}
            )
        span = current_review()
        if span is not None:
            span.set("atlas.fleet.base_delete_unverified", report.runner_name or "")
        return replace(review, runners=(*review.runners, report))

    try:
        return _traced_review(event, trace, redactor, run)
    finally:
        # Before the base goes: the grounding pass may run on a fork of it.
        background.reports()
        if fleet is not None:
            fleet.dispose()


class _BackgroundPass:
    """One evidence pass on a runner of its own, on a daemon thread. Nothing
    else would end it with the review: the service runs a review in a
    process of its own, and at its exit the thread and the runner's watchdog
    die with it while the Sprite stays up. So the review stops the pass and
    waits for its runner's delete."""

    def __init__(self, phase: str, telemetry: Telemetry | None) -> None:
        self._phase, self._telemetry = phase, telemetry
        self._stop = RunnerStop()
        self._thread: threading.Thread | None = None
        self._report: RunnerReport | None = None

    def record(self, step: str, fields: Mapping[str, str], status: str = OK) -> None:
        if self._telemetry is not None:
            self._telemetry.record(self._phase, step, dict(fields), status=status)

    def start(
        self, launch: Callable[[], RunnerReport], release: Callable[[], None]
    ) -> None:
        def run() -> None:
            try:
                with self._stop.covering():
                    self._report = launch()
                if self._report.status is RunnerStatus.COMPLETED:
                    return
                ended = {"status": self._report.status.value}
                if self._stop.stopped:
                    self.record("background stopped", ended)
                else:
                    self.record("background failed", ended, ERROR)
            except BaseException as exc:  # noqa: BLE001 - nothing re-raises it
                self.record("background failed", {"error": str(exc)}, ERROR)
            finally:
                release()

        thread = threading.Thread(
            target=context_target(run),
            daemon=True,
            name=f"atlas-{self._phase.replace(' ', '-')}",
        )
        try:
            thread.start()
        except BaseException as exc:  # noqa: BLE001 - the thread never started
            release()
            self.record("background failed", {"error": str(exc)}, ERROR)
            return
        self._thread = thread

    def stop(self) -> None:
        """End the pass's runner, without waiting for it."""
        if self._thread is None or not self._thread.is_alive():
            return
        stopper = threading.Thread(
            target=context_target(self._stop.stop),
            daemon=True,
            name="atlas-stop-background",
        )
        try:
            stopper.start()
        except RuntimeError:  # thread exhaustion: here, then
            self._stop.stop()

    def report(self, until: float) -> RunnerReport | None:
        """The runner's report once its thread has ended, waited for until
        `until` on `time.monotonic`. One that has not ended by then, or that
        raised, has a report only when its Sprite may still exist."""
        if self._thread is not None:
            self._thread.join(max(until - time.monotonic(), 0.0))
        if self._report is not None:
            return self._report
        name = self._stop.left_behind
        if not name:
            return None
        return RunnerReport(
            RunnerStatus.FAILED,
            CleanupStatus.DESTROY_UNVERIFIED,
            name,
            f"the {self._phase} runner did not end with the review",
        )


class _BackgroundPasses:
    """The review's background passes. No lens reads their evidence once the
    lens phase is over, so the review stops them there and collects their
    reports at its end; both wait on one `CLEANUP_BUDGET_S`."""

    def __init__(self) -> None:
        self._passes: list[_BackgroundPass] = []
        self._until: float | None = None

    def add(self, started: _BackgroundPass | None) -> None:
        if started is not None:
            self._passes.append(started)

    def stop(self, until: float | None = None) -> float:
        if self._until is None:
            self._until = (
                time.monotonic() + CLEANUP_BUDGET_S if until is None else until
            )
            for each in self._passes:
                each.stop()
        return self._until

    def reports(self) -> tuple[RunnerReport, ...]:
        until = self.stop()
        ended = [each.report(until) for each in self._passes]
        return tuple(report for report in ended if report is not None)


def _start_background_pass(
    phase: str,
    launch: Callable[[], RunnerReport],
    release: Callable[[], None],
    *,
    telemetry: Telemetry | None,
    spend: Spend,
) -> _BackgroundPass | None:
    """Run `launch`, which runs one evidence pass on its own runner, in the
    background under the review's own span context. `release` ends the
    lenses' wait for the evidence, and runs however the pass ends: a refused
    create, a report returned before the body ran (the tool-limits refusal,
    the upload cap, a deadline already spent), an exception, a thread that
    did not start. Each of those is recorded as an error.

    A halt that landed between the review's own check and this launch -- a
    concurrent lens's refusal can land that fast -- starts nothing: a
    stopped review provisions no Sprite for its optional passes."""
    pass_ = _BackgroundPass(phase, telemetry)
    if spend.halted:
        release()
        pass_.record("background skipped", {"why": "halted"})
        return None
    pass_.start(launch, release)
    return pass_


def _start_background_sweep(
    event: PrEvent,
    diff: str,
    trees: SourceTrees,
    names: Sequence[str],
    shared_sweep: SharedSweep,
    *,
    sprites: SpritesApi,
    runner_ledger: RunnerLedger,
    redactor: Redactor,
    clock: Clock,
    telemetry: Telemetry | None,
    deadline: float,
    gate: threading.Semaphore | None,
    create_retries: int,
    bridge_root: str,
    setup: SetupSpec | None,
    python_candidates: Sequence[str] | None,
    toolchain: ToolchainArchive | None,
    toolchain_root: str,
    spend: Spend,
    changed: frozenset[str],
    unpack: UnpackLimits = DEFAULT_UNPACK,
    order: tuple[OrderConfig, Decide] | None = None,
) -> _BackgroundPass | None:
    """The review's mutant sweep, off the lenses' critical path (speed
    item 1, 2026-12-07): a dedicated runner created through the same
    create gate as the lenses', and the sweep started in a background
    thread the moment that Sprite is ready -- concurrent with the
    grounding pass and the first wave's model work, where the old path
    ran the sweep on the first sweep lens's own runner, after the
    grounding pass, before that lens's first model call. The sweep lenses
    read the background's verdicts through the shared memo (bounded by
    the review's remaining wall); no lens ever runs a second sweep behind
    the claim.

    Nothing starts when no selected lens reads sweep evidence or the diff
    carries no changed condition to sweep: the memo stays unclaimed and
    the lenses keep the owner path -- which, with no specs, dispatches
    nothing. The runner is destroyed by `run_bridge`'s own lifecycle, or
    when the lens phase ends before the sweep does (`_BackgroundPass`).

    The specs are computed here, from the controller's own copy of the
    head tree, and reserved on the memo before any lens starts -- the
    lenses compute the same specs from the same bytes, so the memo's key
    matches. A refused create leaves the memo finished with no verdicts:
    the sweep lenses get no evidence, the way a failed shared sweep
    already degrades, and so does a review the decision calls off
    (`spend.halted`: the halt happened before the sweep had a reader)."""
    # A review the decision calls off -- `spend.halted` -- starts no
    # sweep either: the halt happened before the sweep had a reader.
    if spend.halted:
        return None
    selected = sweep_lenses(os.environ) & set(names)
    note = current_review()
    if not selected:
        return None
    try:
        files = tree_files(trees, Rev.HEAD)
    except (tarfile.TarError, OSError, EOFError):
        return None
    specs = sweep_specs(diff, files, SWEEP_CAP)
    if not specs:
        return None
    if not shared_sweep.claim_background():
        return None
    if note is not None:
        note.set("atlas.sweep.background", "; ".join(spec.path for spec in specs))
    if telemetry is not None:
        telemetry.record("mutant sweep", "background start", {"specs": len(specs)})
    deadline_s = max(deadline - clock.monotonic(), 0.0)
    scoring = _start_shadow_scoring(order, specs, files, diff, note, telemetry)

    def body(bridge: Bridge) -> str:
        try:
            verdicts = bridge.sweep(
                specs,
                clock=clock,
                budget_s=min(SWEEP_BUDGET_S, max(deadline - clock.monotonic(), 0.0)),
            )
        except (BoundaryError, StreamTimeoutError):
            verdicts = None
        # D1245's shadow: recorded from scores computed alongside the
        # sweep, before the verdicts release the lenses, so the review span
        # is still open; bounded by SCORE_WAIT_S and never applied.
        try:
            _record_sweep_order(order, scoring, specs, verdicts, note, telemetry)
        finally:
            shared_sweep.complete(specs, verdicts)
        if telemetry is not None:
            telemetry.record(
                "mutant sweep",
                "background done",
                _sweep_telemetry(verdicts),
            )
        return "the mutant sweep finished"

    def launch() -> RunnerReport:
        return run_bridge(
            sprites,
            runner_ledger,
            trees,
            body,
            redactor=redactor,
            changed=changed,
            name=lens_runner_name(event, "mutant-sweep"),
            unique_names=True,
            deadline_s=deadline_s,
            clock=clock,
            telemetry=telemetry,
            root=f"{bridge_root}-sweep",
            create_gate=gate,
            create_retries=create_retries,
            setup=setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            unpack=unpack,
        )

    return _start_background_pass(
        "mutant sweep",
        launch,
        shared_sweep.finish_background,
        telemetry=telemetry,
        spend=spend,
    )


def _shadow_failed(exc: BaseException, note: Any, telemetry: Telemetry | None) -> None:
    """Mark a failed sweep-order shadow on the span too, so a week of shadow
    data shows the reviews it is missing (scores not ready in time, or a
    failure) rather than silently leaving them out."""
    if note is not None:
        note.set("atlas.sweep_order.error", repr(exc))
    if telemetry is not None:
        telemetry.record(
            "sweep order", "shadow failed", {"error": repr(exc)}, status=ERROR
        )


def _start_shadow_scoring(
    order: tuple[OrderConfig, Decide] | None,
    specs: Sequence[SweepSpec],
    files: Mapping[str, bytes],
    diff: str,
    note: Any,
    telemetry: Telemetry | None,
) -> Future[tuple[tuple[Scored, ...], float]] | None:
    """Start D1245's shadow scoring. A thread that cannot start costs the
    shadow, never the sweep: it is marked failed and the sweep runs on."""
    try:
        return start_scoring(order, specs, files, diff)
    except RuntimeError as exc:
        _shadow_failed(exc, note, telemetry)
        return None


def _record_sweep_order(
    order: tuple[OrderConfig, Decide] | None,
    scoring: Future[tuple[tuple[Scored, ...], float]] | None,
    specs: Sequence[SweepSpec],
    verdicts: Sequence[SweepVerdict] | None,
    note: Any,
    telemetry: Telemetry | None,
) -> None:
    """Record the sweep-order shadow's fields on the review span and in the
    telemetry. Nothing is recorded when the shadow is off or the sweep left
    no verdicts. Scores not ready within `SCORE_WAIT_S`, or any failure, are
    recorded as a failed shadow: it is measurement only."""
    if order is None or scoring is None or verdicts is None:
        return
    try:
        scores, elapsed_s = scoring.result(timeout=SCORE_WAIT_S)
        fields = shadow_fields(specs, verdicts, scores, order[0], elapsed_s)
    except Exception as exc:  # noqa: BLE001 - measurement only, never fatal
        _shadow_failed(exc, note, telemetry)
        return
    if note is not None:
        for key, value in fields.items():
            note.set(key, value)
    if telemetry is not None:
        telemetry.record("sweep order", "shadow", dict(fields))


def sweep_order_for(
    model: LensModel, telemetry: Telemetry | None = None
) -> tuple[OrderConfig, Decide] | None:
    """The sweep-order shadow's settings and its decision call (D1245),
    or None when the shadow is off, misconfigured, or the review does not
    run on the operator's own OpenRouter credits: an installation's own
    endpoint or a BYOK-funded key never pays for the shadow."""
    try:
        config = order_config(os.environ)
    except ValueError as exc:
        # A typo in the settings must not read as a deliberate "off": it is
        # named on the span and in the telemetry, and the shadow stays off.
        note = current_review()
        if note is not None:
            note.set("atlas.sweep_order.error", f"misconfigured: {exc}")
        if telemetry is not None:
            telemetry.record(
                "sweep order", "misconfigured", {"error": str(exc)}, status=ERROR
            )
        return None
    provider = getattr(model, "provider", None)
    if (
        config is None
        or endpoint_class(model) != "operator"
        or not isinstance(provider, OpenRouterProvider)
        or provider.byok_source
    ):
        return None

    def decide(state: str) -> tuple[float, Decimal]:
        answer = provider.decide_noul(
            model_id=config.model,
            provider=config.provider,
            state=state,
            instructions=SWEEP_ORDER_INSTRUCTIONS,
            max_prompt_per_million=SWEEP_ORDER_MAX_PROMPT,
        )
        return answer.probability, answer.cost

    return config, decide


GROUNDING_RUNNER_ENDED = (
    "not run: the review's grounding runner ended before this command ran"
)


def _grounding_preflight(
    diff: str,
    trees: SourceTrees,
    changed: frozenset[str],
    ci_backing: Mapping[tuple[str, str], Conclusion] | None,
    slow: Mapping[str, str] | None = None,
    repo_setup: bool = False,
) -> GroundingOutcome | None:
    """Whether the review's grounding pass has work for a runner (D1242):
    a declared command the head's CI runs do not back and that the pass's
    own scoping would actually run over the changed files. None when it
    has none -- every lens renders its block from the plan at once, on
    the owner path, with the not-run reasons the scoping names. Otherwise
    the outcome the review keeps if the background runner ends without
    one: the CI-backed results as they stand and each command the runner
    would have run named as not run. The plan is parsed from the
    controller's own copy of the merge-base tree -- the same bytes the
    bridge parses -- and a diff that touches a workflow backs nothing, as
    the pass itself rules."""
    try:
        plan = grounding_plan(tree_files(trees, Rev.BASE))
        head = tree_files(trees, Rev.HEAD)
    except (tarfile.TarError, OSError, EOFError):
        return None
    backing = {} if workflows_touched_in_diff(diff) else (ci_backing or {})
    backed, remaining = ci_backed_results(plan.commands, backing)
    # The commands the pass skips for being slow (D1244) need no runner.
    skipped, remaining = skip_slow(remaining, slow or {})
    own_environment, remaining = skip_own_environment(remaining, repo_setup)
    scoped = scope_commands(remaining, changed, exists=lambda path: path in head)
    if not any(command.scope is not None for command in scoped):
        return None
    not_run = tuple(
        GroundingResult(command, note=GROUNDING_RUNNER_ENDED) for command in remaining
    )
    return GroundingOutcome(
        plan,
        merge_grounding_results(
            plan.commands, {**backed, **skipped, **own_environment}, not_run
        ),
    )


def _guarded_grounding_preflight(
    diff: str,
    trees: SourceTrees,
    changed: frozenset[str],
    ci_backing: Mapping[tuple[str, str], Conclusion] | None,
    slow: Mapping[str, str] | None,
    repo_setup: bool,
    telemetry: Telemetry | None,
) -> GroundingOutcome | None:
    """`_grounding_preflight`, with None and a telemetry event when it
    raises: this check runs before the lenses and must not end their review.
    Their own pass then meets the same fault and reports it as its outcome."""
    try:
        return _grounding_preflight(diff, trees, changed, ci_backing, slow, repo_setup)
    except Exception as exc:  # noqa: BLE001 -- see the docstring
        if telemetry is not None:
            # A log that can't be written must not end the review either.
            with suppress(OSError):
                telemetry.record(
                    "grounding",
                    "background skipped",
                    {"why": type(exc).__name__},
                    status=ERROR,
                )
        return None


def _start_background_grounding(
    event: PrEvent,
    diff: str,
    trees: SourceTrees,
    shared_grounding: SharedGrounding,
    *,
    sprites: SpritesApi,
    runner_ledger: RunnerLedger,
    redactor: Redactor,
    clock: Clock,
    telemetry: Telemetry | None,
    deadline: float,
    gate: threading.Semaphore | None,
    create_retries: int,
    bridge_root: str,
    setup: SetupSpec | None,
    python_candidates: Sequence[str] | None,
    toolchain: ToolchainArchive | None,
    toolchain_root: str,
    spend: Spend,
    changed: frozenset[str],
    ci_backing: Mapping[tuple[str, str], Conclusion] | None,
    fleet: ReviewFleet | None,
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> _BackgroundPass | None:
    """The review's grounding pass, off the lenses' critical path (D1242):
    a dedicated runner -- forked from the review's prepared base when the
    review runs one, so the repo's setup is not paid twice, else its own
    Sprite through the same create gate as the lenses' -- runs the pass
    in a background thread, and every lens starts at once and reads the
    outcome through the shared memo when it lands. The old path ran the
    pass on the first lens's own runner while every other lens waited
    for it before its first model call: minutes of idle lenses on a repo
    whose test suite is slow.

    Nothing starts when the pass has no command to run on a runner, or
    the review was called off: the memo stays unclaimed and the lenses
    keep the owner path. A runner that never produced an outcome -- a
    refused create, a failed staging, a lost thread -- finishes the memo
    with a named failure, so no lens waits on a pass nobody will run. One
    still running when the lens phase ends is ended with it
    (`_BackgroundPass`)."""
    if spend.halted:
        return None
    fallback = _guarded_grounding_preflight(
        diff,
        trees,
        changed,
        ci_backing,
        shared_grounding.slow,
        shared_grounding.repo_setup,
        telemetry,
    )
    if fallback is None or not shared_grounding.claim_background():
        return None
    if telemetry is not None:
        telemetry.record("grounding", "background start", {})

    def body(bridge: Bridge) -> str:
        outcome = grounding_pass(
            bridge,
            diff,
            changed,
            clock,
            shared_grounding.budget_s,
            ci_backing,
            shared_grounding.slow,
            shared_grounding.repo_setup,
        )
        shared_grounding.complete(outcome)
        if telemetry is not None:
            telemetry.record(
                "grounding",
                "background done",
                {"results": len(outcome.results), "failed": bool(outcome.failure)},
            )
        return "the grounding pass finished"

    def launch() -> RunnerReport:
        prepared = fleet.base() if fleet is not None else None
        common: dict[str, Any] = {
            "redactor": redactor,
            "changed": changed,
            "name": lens_runner_name(event, "grounding"),
            "unique_names": True,
            "deadline_s": max(deadline - clock.monotonic(), 0.0),
            "clock": clock,
            "telemetry": telemetry,
            "root": f"{bridge_root}-grounding",
            "create_gate": gate,
            "create_retries": create_retries,
            "unpack": unpack,
        }
        if prepared is not None:
            return run_bridge(
                sprites, runner_ledger, trees, body,
                fork_from=(prepared.name, prepared.checkpoint_id),
                prepared_staged=prepared.staged,
                **common,
            )  # fmt: skip
        return run_bridge(
            sprites, runner_ledger, trees, body,
            setup=setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            **common,
        )  # fmt: skip

    return _start_background_pass(
        "grounding",
        launch,
        # Idempotent after `complete`: a runner that ended before the body
        # ran is what the fallback names.
        lambda: shared_grounding.finish_background(fallback),
        telemetry=telemetry,
        spend=spend,
    )


def _review_lenses(
    trace: ReviewTrace,
    event: PrEvent,
    lenses: Sequence[str],
    diff: str,
    trees: SourceTrees,
    *,
    diff_secrets: DiffSecrets,
    library: LensLibrary,
    model: LensModel,
    limits: AgenticLimits,
    ledger: AttemptLedger,
    sprites: SpritesApi,
    runner_ledger: RunnerLedger,
    redactor: Redactor,
    clock: Clock,
    context: Sequence[UntrustedBlock],
    context_omissions: Sequence[Omission],
    round_log: RoundLog | None,
    prior_chars: int,
    telemetry: Telemetry | None,
    nonce: Callable[[], str],
    bridge_root: str,
    contract: str | None,
    task_socket: str,
    model_for: Callable[[], LensModel] | None,
    resolved: Limits,
    derivation: Derivation,
    picker_spend: PickerSpend,
    evidence_digest: str | None,
    delta: DeltaScope | None = None,
    path_ranks: PathRanks | None = None,
    run_proposals: tuple[CommandProposal, ...] = (),
    approval_channel: ApprovalChannel | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    history: HistoryBundle | None = None,
    pr_body: str = "",
    tool_log: Callable[[str], None] | None = None,
    ci_backing: Mapping[tuple[str, str], Conclusion] | None = None,
    unpack: UnpackLimits = DEFAULT_UNPACK,
    background: _BackgroundPasses,
    fleet: ReviewFleet | None = None,
    grounding_budget_s: float | None = None,
    not_picked: tuple[tuple[str, str], ...] = (),
) -> AgenticReview:
    funding = noted_funding_source()
    files = split_files(diff)
    changed = frozenset(f.path for f in files)
    blocks, omissions, other_pull_requests, slow = _review_context(
        event, context, context_omissions, round_log, prior_chars, redactor
    )
    # One fence nonce per review (D65): the shared diff prefix fences the
    # diff with it, so every lens's prefix is byte-identical and the
    # lenses share one cached block.
    fence_nonce = nonce()
    # `resolved` is D68's derived review-wide limits: the Spend and the
    # review deadline run on them, and a limit stop names their derivation.
    # The picker's calls are finished, so the in-flight backpressure does
    # not wait on them. A reservation held because the request was
    # written and never answered stays out of the billed figure (D93).
    # A served call the picker could not price is a bill.
    spend = spend_for_picker(resolved, picker_spend, derivation=derivation)
    started = clock.monotonic()
    deadline = started + resolved.review_wall_s
    # D1215: the lens phase ends `reserve_s` before the review deadline,
    # so a review whose lenses run out the wall still has the time its
    # merge call (and a delta review's carry-forward) needs. Everything
    # lens-side -- the prelude, the fan-out, the org gate, the fleet, the
    # continuations -- runs on `lens_deadline`; the post-lens calls run
    # on `deadline`.
    reserve_s = post_lens_reserve_s(model, resolved.review_wall_s, delta is not None)
    lens_deadline = deadline - reserve_s
    runs: list[_LensRun] = []
    planned = tuple(lenses)
    decisions, prior_records, prior_note, decision_failure = _delta_prelude(
        event,
        planned,
        delta,
        changed,
        round_log,
        model,
        spend,
        resolved,
        clock,
        lens_deadline,
        fence_nonce,
        trace,
        redactor,
        telemetry,
        library,
        blocks,
    )
    if decisions:
        names = tuple(decision.lens for decision in decisions if not decision.reuse)
    else:
        names = planned

    gate = threading.BoundedSemaphore(resolved.create_concurrency)
    # The org's Sprite gate, when the api is a live Sprites client: the
    # lens workers queue for its slots in fair order, and every create
    # this review sends waits the org's capacity 429s out under the
    # review's own deadline instead of failing lenses over a busy org.
    # A client that names no org -- a fake, the local runner -- is gated
    # by nothing, and keeps the behavior it tests.
    org_gate = review_gate(
        sprites,
        clock=clock,
        deadline=lens_deadline,
        reserve_s=resolved.lens_wall_s,
        telemetry=telemetry,
    )
    if org_gate is not None:
        sprites = org_gate
    if fleet is not None and names:
        # The base's prepare starts after the delta prelude names the
        # lenses that will actually run: a review whose every lens is
        # reused creates, stages and checkpoints nothing. It runs in the
        # fleet's own thread while the pool spins up and the lenses make
        # their first model calls, and the lenses wait on it only as long
        # as it is still running (fleet.base()). The fleet takes the
        # gated api, so the base's create waits the org's capacity 429s
        # out under the review's deadline exactly as every lens's does.
        fleet.api = sprites
        # The base is a running Sprite for the whole fan-out, so it takes
        # an org slot like a lens does (#1158).
        fleet.slot_gate = org_gate
        fleet.start(
            trees=trees,
            root=f"{bridge_root}-base",
            unpack=unpack,
            setup=setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            history_bundle=history.bundle if history is not None else None,
            history_base=history.base_sha if history is not None else "",
            deadline_s=max(lens_deadline - clock.monotonic(), 0.0),
        )  # fmt: skip
    runner_setup = setup
    # The controller's pre-passes run once per review, not once per lens:
    # the first lens to reach each runs it on its own runner and the
    # others read its outcome (lens_loop.SharedSweep / SharedGrounding).
    # Created here because the memos' scope is the review, across the
    # pool's lenses and their continuations.
    shared_sweep = SharedSweep()
    shared_grounding = SharedGrounding(
        lenses=frozenset(names),
        budget_s=grounding_budget_s,
        slow=slow,
        repo_setup=setup is not None and bool(setup.commands),
    )
    # The prompt-cache write barrier (speed item 4): the review's one
    # barrier, so the lenses' identical first calls converge on one write.
    shared_cache_write = SharedCacheWrite()
    sweep_pass = _start_background_sweep(
        event,
        diff,
        trees,
        names,
        shared_sweep,
        sprites=sprites,
        runner_ledger=runner_ledger,
        redactor=redactor,
        clock=clock,
        telemetry=telemetry,
        deadline=lens_deadline,
        gate=gate,
        create_retries=resolved.create_retries,
        bridge_root=bridge_root,
        setup=runner_setup,
        python_candidates=python_candidates,
        toolchain=toolchain,
        toolchain_root=toolchain_root,
        spend=spend,
        changed=changed,
        unpack=unpack,
        order=sweep_order_for(model, telemetry),
    )
    background.add(sweep_pass)
    if names:
        # A delta review that reuses every lens has no reader for the
        # pass: no runner is provisioned for it.
        grounding_pass_ = _start_background_grounding(
            event,
            diff,
            trees,
            shared_grounding,
            sprites=sprites,
            runner_ledger=runner_ledger,
            redactor=redactor,
            clock=clock,
            telemetry=telemetry,
            deadline=lens_deadline,
            gate=gate,
            create_retries=resolved.create_retries,
            bridge_root=bridge_root,
            setup=runner_setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            spend=spend,
            changed=changed,
            ci_backing=ci_backing,
            fleet=fleet,
            unpack=unpack,
        )
        background.add(grounding_pass_)
    first_provisions = _FirstProvisions()

    def run(
        lens: str,
        assigned: frozenset[str],
        index: int,
        resume: tuple[tuple[str, int], ...] = (),
    ) -> _LensRun:
        if spend.halted:
            return _not_run(trace, lens, index, assigned, HALTED_REASON, spend)
        if clock.monotonic() >= lens_deadline:
            return _not_run(trace, lens, index, assigned, LATE_REASON, spend)
        slot = org_gate.acquire_slot(lens) if org_gate is not None else None
        if org_gate is not None and slot is None:
            return _queued_out_lens_run(trace, lens, index, assigned, spend, telemetry)
        try:
            return _granted_lens_run(
                trace,
                lens,
                index,
                assigned,
                spend,
                telemetry,
                lambda: _run_lens(lens, assigned, index, resume),
            )
        finally:
            if slot is not None:
                slot.release()

    def _run_lens(
        lens: str,
        assigned: frozenset[str],
        index: int,
        resume: tuple[tuple[str, int], ...],
    ) -> _LensRun:
        return _traced_lens(
            trace,
            event,
            lens,
            diff,
            trees,
            library=library,
            model=model if model_for is None else model_for(),
            limits=limits,
            ledger=ledger,
            sprites=sprites,
            runner_ledger=runner_ledger,
            redactor=redactor,
            clock=clock,
            context=blocks,
            telemetry=telemetry,
            fence_nonce=fence_nonce,
            bridge_root=f"{bridge_root}-{index}",
            contract=contract,
            task_socket=task_socket,
            index=index,
            assigned=assigned,
            spend=spend,
            review_started=started,
            review_deadline=lens_deadline,
            runner_name=lens_runner_name(event, f"{lens}:{index}"),
            continuation=index > len(names),
            create_gate=gate,
            create_retries=resolved.create_retries,
            evidence_digest=evidence_digest,
            ranks=path_ranks,
            run_proposals=run_proposals,
            approval_channel=approval_channel,
            setup=runner_setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            history=history,
            pr_body=pr_body,
            tool_log=tool_log,
            shared_sweep=shared_sweep,
            shared_grounding=shared_grounding,
            shared_cache_write=shared_cache_write,
            ci_backing=ci_backing,
            resume=resume,
            unpack=unpack,
            fleet=fleet,
            first_provisions=first_provisions,
            diff_secrets=diff_secrets,
        )

    pass_bytes = doc_claims_pass_bytes(os.environ)
    other_pass_bytes = lens_pass_bytes(os.environ)
    with _LensPool(resolved.pool_size, spend) as pool:
        futures = [
            submit_with_review_context(
                pool,
                run,
                lens,
                first_pass_scope(lens, diff, changed, pass_bytes, other_pass_bytes),
                index,
            )
            for index, lens in enumerate(names, start=1)
        ]
        # Emitted as lenses COMPLETE, not in submission order (round-2
        # review of #747, R2-F7): with a pool past one, blocking on the
        # first-submitted future left no record until the slowest lens
        # settled, and a push in that window read as no progress -- the
        # cancel direction. `runs` itself stays in submission order, so
        # the draft's ordering, mint ids and clean-run supersession are
        # exactly what they were.
        completed: dict[int, _LensRun] = {}
        for ran in _each_settled(futures):
            completed[ran.result.index] = ran
            runs = [completed[index] for index in sorted(completed)]
            _record_progress(
                telemetry, names, runs, spend, changed, funding_source=funding
            )
    runs = _continuation_rounds(
        runs, run, changed, library, spend, resolved, clock, lens_deadline,
        telemetry, names, funding,
        fleet=fleet, diff=diff, pass_limits=(other_pass_bytes, other_pass_bytes),
    )  # fmt: skip
    _record_progress(
        telemetry,
        names,
        runs,
        spend,
        changed,
        step=PROGRESS_REVIEW_STEP,
        funding_source=funding,
    )
    secrets = [secret for ran in runs for secret in ran.secrets]
    flagged = tuple(value for ran in runs for value in ran.flagged)
    # Every lens runner's report is kept, the re-provisioned lens's
    # earlier ones included, so an unverified delete of any of them is
    # named in the draft. Each report carries whether a re-provision
    # recovered it under the lens's standing completed runner: a
    # recovered failure does not hold the review's coverage back (D1036),
    # while an unverified delete still blocks and stays visible.
    reports = tuple(
        report
        for ran in runs
        for report in (
            *ran.earlier_reports,
            *(() if ran.report is None else (ran.report,)),
        )
    )
    marked = _marked_run_reports(runs)
    grounding = shared_grounding.stored()
    # No lens is left to read the passes' evidence. Their runners go while
    # the merge call runs, so waiting for them below rarely costs anything.
    background.stop()
    review = synthesize(
        [ran.result for ran in runs],
        secrets,
        _combined_runner(marked),
        spend,
        flagged,
        context_omissions=omissions,
        other_pull_requests=other_pull_requests,
        ceiling_note=" ".join(
            note
            for note in (
                _limits_note(derivation),
                _reserve_note(reserve_s, resolved.review_wall_s),
            )
            if note
        ),
        rerank_note=_rerank_note(files, path_ranks, redactor),
        grounding=grounding,
        endpoint_class=endpoint_class(model),
        funding_source=funding,
        advisory=limits.advisory_lenses,
        diff_secrets=diff_secrets,
    )
    review = _with_merge(
        review,
        event,
        blocks,
        round_log,
        model,
        spend,
        resolved,
        clock,
        deadline,
        fence_nonce,
        trace,
        redactor,
        head=_merge_head(review, trees, diff, unpack),
        head_tree=trees.head,
        tool_turns=merge_tool_turns(os.environ),
        unpack=unpack,
    )
    if decisions:
        review = replace(review, lens_decisions=decisions)
    if delta is not None:
        review = _with_carryforward(
            review,
            event,
            delta,
            prior_records,
            prior_note,
            diff,
            trees,
            changed,
            model,
            spend,
            resolved,
            clock,
            deadline,
            fence_nonce,
            contract or finding_contract(),
            trace,
            redactor,
            pr_body,
            unpack=unpack,
            optional=limits.advisory_lenses,
        )
        # The reused lenses' D73 re-assessment (round-1 review of #760,
        # Major B) composes after the carry-forward: its priors are the
        # carry-forward's own re-anchored dispositions, so the two
        # judgments of the same prior finding cannot disagree about what
        # stands.
        review, decisions = _with_reused_reassessment(
            review,
            event,
            decisions,
            library,
            ledger,
            evidence_digest,
            _prior_digest(prior_records),
            blocks,
            trees,
            diff,
            changed,
            model,
            spend,
            resolved,
            clock,
            deadline,
            fence_nonce,
            contract or finding_contract(),
            trace,
            redactor,
            pr_body,
            unpack=unpack,
        )
    _record_decisions(telemetry, decisions, decision_failure)
    # The optional lenses' findings stop setting the verdict here, after
    # the merge, the carry-forward and the re-assessment, and before the
    # round record stores the verdict the review posts.
    review = with_advisory(review, limits.advisory_lenses)
    return _record_round(
        round_log,
        event,
        replace(
            review,
            changed=changed,
            runners=(*reports, *background.reports()),
            # Read again after the reports: a grounding pass the stop above
            # ended names the commands it did not run only then.
            grounding=review.grounding or shared_grounding.stored(),
            delta_from=delta.delta_from if delta is not None else "",
            delta_paths=frozenset(delta.resolution_paths)
            if delta is not None
            else frozenset(),
            lens_decisions=decisions,
            # The picked lenses that did not run (#678) are set before the
            # record is written: `not_picked` makes `coverage_complete`
            # false, so the stored event is the demoted COMMENT the
            # review posts, not the pre-demotion APPROVE.
            not_picked=not_picked,
            # The refused-key cause is read from the spend one last time,
            # after every composition step (D92's fix round): a carry or a
            # re-assessment call can be the call the key refused, and both
            # run after `synthesize` captured the halt -- the finalized
            # review carries the cause, or a refused-key review would post
            # as an ordinary one.
            review_error=spend.halted_cause or review.review_error,
        ),
        redactor,
        # The digest is stored with the record (D73, round-2 review of
        # #760): a later delta review's trigger reads it, and a record
        # that stores none reads as evidence that cannot be shown to be
        # current, which re-earns the bounded call every round.
        evidence_digest,
        trees.base_sha,
    )


def _prior_digest(records: Sequence[RoundRecord]) -> str:
    """The evidence snapshot's digest (D73) the last review recorded at
    the delta base settled under, or "" when none stored one -- which
    reads as "cannot be shown to be current", D73's own trigger for the
    bounded re-assessment."""
    for record in reversed(records):
        if record.evidence_digest:
            return record.evidence_digest
    return ""


def _continuation_rounds(
    runs: list[_LensRun],
    run: Callable[..., _LensRun],
    changed: frozenset[str],
    library: LensLibrary,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    telemetry: Telemetry | None,
    names: Sequence[str],
    funding_source: str = "",
    fleet: ReviewFleet | None = None,
    diff: str = "",
    pass_limits: tuple[int, int] = (0, 0),
) -> list[_LensRun]:
    """The continuation rounds (D44): each round hands every lens with
    unread files its own continuation, for up to `MAX_CONTINUATIONS`
    rounds while a call and the review clock remain; a round that does
    not shrink the gap ends it earlier, unless it left a lens out for want
    of room: that lens has not had its turn, and a call settles far below
    the worst case the room was judged by. A continuation is handed where the
    lens's earlier entries stopped in each file (D1130), so it reads on
    from there; a round that finishes no file but moves a file's chain
    forward has shrunk the gap.

    A round runs when any lens moved, so a lens whose own last
    continuation moved nothing would be handed the same files at the
    same offsets again. That hand-off is the ledger entry it has already
    settled: it would be reused without a model call and listed as a new
    entry that repeats the last one's counts. Such a lens is left out of
    the round; its files stay unread on the entry that did run.

    A lens whose runner failed on the review's shared fallback failure
    is left out too, once the fleet's breaker has tripped: its runner
    never read anything, and handing it a fresh Sprite repeats the step
    the whole review's fallback path just proved broken."""
    handed: dict[str, tuple[frozenset[str], tuple[tuple[str, int], ...]]] = {}
    for _ in range(MAX_CONTINUATIONS):
        if spend.halted:
            break
        results = tuple(ran.result for ran in runs)
        pending = {
            lens: paths
            for lens, paths in _pending_by_lens(results, changed).items()
            if library.body(lens) is not None
        }
        if (
            not pending
            or spend.counted_calls >= resolved.max_calls
            or clock.monotonic() >= deadline
        ):
            break
        resume = _resume_by_lens(results)
        before = _pending_pairs(pending, resume)
        batch: list[tuple[str, frozenset[str], tuple[tuple[str, int], ...]]] = []
        for lens, paths in pending.items():
            at = tuple(
                (path, offset)
                for path, offset in sorted(resume.get(lens, {}).items())
                if path in paths
            )
            if diff:
                limit = pass_limits[0 if lens == DOC_CLAIMS_LENS_NAME else 1]
                scope = bounded_scope(diff, paths, limit, dict(at))
                at = tuple((path, offset) for path, offset in at if path in scope)
            else:
                scope = paths
            if handed.get(lens) == (scope, at):
                continue
            if _continuation_blocked(runs, lens, fleet, telemetry):
                continue
            batch.append((lens, scope, at))
        ready = len(batch)
        batch = _within_reservation(batch, spend, telemetry, names)
        if not batch:
            break
        # Recorded only for the continuations that start: a lens the
        # reservation deferred has not been handed anything yet, so a
        # later round with room may still hand it the same files.
        for lens, paths, at in batch:
            handed[lens] = (paths, at)
        runs = _run_round(
            runs, batch, run, resolved.pool_size, telemetry, names, spend, changed,
            funding_source,
        )  # fmt: skip
        ended = tuple(ran.result for ran in runs)
        after = {
            lens: paths
            for lens, paths in _pending_by_lens(ended, changed).items()
            if library.body(lens) is not None
        }
        moved = before - _pending_pairs(after, _resume_by_lens(ended))
        if not moved and len(batch) == ready:
            break
    return runs


def _within_reservation(
    batch: list[tuple[str, frozenset[str], tuple[tuple[str, int], ...]]],
    spend: Spend,
    telemetry: Telemetry | None,
    names: Sequence[str] = (),
) -> list[tuple[str, frozenset[str], tuple[tuple[str, int], ...]]]:
    """The round's continuations the reservation's room and the review's
    call cap can still start, the highest-ranked first: a trimmed round keeps the lenses in the
    first wave's order (`names`, the review's ranking), not the hand-off
    order, which is alphabetical (`_pending_by_lens`) and would cut the
    same alphabetical tail D1215 found the wall cutting. Each continuation's
    first call carries the shared diff prefix, so the review's first lens
    call's worst case (`Spend.first_worst`, issue #959) is what one needs
    reserved before it can say anything; a round starts no more than the
    room left covers. Nothing is in flight between rounds, so the room is
    the reservation less what has settled. The worst case is a floor, not
    a bound: a hand-off adds input, and a round's continuations run side
    by side on the same room, so a first call can still be refused
    mid-round -- this keeps the rounds the room cannot start at all. A
    continuation needs one call at least, so the round starts no more than
    the calls left either, priced or not.

    Before this, #1093's 2026-12-12 run started 16 continuations late in
    its $25 reservation: 5 of them got a fresh Sprite and the setup
    phase, then had their first call refused, and ended with 0 turns
    recorded as "body delivered; no final reply". A continuation
    left out here keeps its files unread on the entry that did run, which
    the draft already reports, and the skip is its own event."""
    worst = spend.first_worst
    room = spend.left()
    calls = max(0, spend.limits.max_calls - spend.counted_calls)
    affordable = max(0, int(room // worst)) if worst and worst > 0 else len(batch)
    fits = min(affordable, calls)
    if fits >= len(batch):
        return batch
    rank = {lens: at for at, lens in enumerate(names)}
    batch = sorted(batch, key=lambda item: rank.get(item[0], len(rank)))
    if telemetry is not None:
        telemetry.record(
            "continuation",
            "skipped: the review's calls are spent"
            if calls < affordable
            else "skipped: the reservation's room is spent",
            {
                "lenses": ",".join(lens for lens, _, _ in batch[fits:]),
                "limit": "max_calls" if calls < affordable else "reservation_usd",
                "left_calls": calls,
                "left_usd": str(room),
                "first_call_worst_usd": str(worst),
            },
        )
    return batch[:fits]


def _run_round(
    runs: list[_LensRun],
    batch: Sequence[tuple[str, frozenset[str], tuple[tuple[str, int], ...]]],
    run: Callable[..., _LensRun],
    pool_size: int,
    telemetry: Telemetry | None,
    names: Sequence[str],
    spend: Spend,
    changed: frozenset[str],
    funding_source: str,
) -> list[_LensRun]:
    """One continuation round's runs, appended to `runs` in hand-off
    order (D1215): the round's lenses run up to `pool_size` at once, as
    the first wave does, instead of one after another.

    Run one after another, a round of ten continuations took the sum of
    their times, and the lenses handed off last -- the alphabetical tail
    -- were the ones the wall cut: on #1093's two wall-capped runs the
    continuations not started were PR hygiene and correctness in one,
    and those plus module design, naming and security in the other, and
    both runs found 1 of the 5 Minors and Nits in the key. Run together, the
    round takes its slowest continuation's time, and the wall, when it
    comes, stops every lens's continuation at the same point rather than
    the last few lenses' whole continuations. The indices are the ones
    the one-at-a-time loop assigned, so the draft's ordering and mint ids
    do not move; progress is recorded as each continuation settles, as
    the first wave's is.

    One trade is accepted: the fleet's fallback breaker
    (`_continuation_blocked`) is read once for the whole round, before
    any of its continuations starts. One after another, a continuation
    that failed on the shared fallback and tripped the breaker could
    keep a later lens in the same round from a fresh Sprite; side by
    side, those lenses have already started. The pool and the org gate
    bound that round's cost, and the next round reads the tripped
    breaker."""
    if not batch:
        return runs
    first = len(runs) + 1
    with _LensPool(max(1, min(pool_size, len(batch))), spend) as pool:
        futures = [
            submit_with_review_context(pool, run, lens, paths, first + offset, at)
            for offset, (lens, paths, at) in enumerate(batch)
        ]
        completed: dict[int, _LensRun] = {}
        for ran in _each_settled(futures):
            completed[ran.result.index] = ran
            _record_progress(
                telemetry,
                names,
                [*runs, *(completed[index] for index in sorted(completed))],
                spend,
                changed,
                funding_source=funding_source,
            )
    return [*runs, *(completed[index] for index in sorted(completed))]


class _LensPool(ThreadPoolExecutor):
    """The pool a review's lenses run on, which ends them when its block is
    left before their results were collected: a stop signal interrupts only
    the main thread, and a plain pool's exit then waits for every lens,
    the queued ones included, to run to its end.

    No lens reserves another model call and no queued one starts; every
    runner of the review is destroyed, so a lens blocked in a sandbox
    command ends; and what is left -- a model call in flight, which cannot
    be recalled -- is waited for until `CLEANUP_BUDGET_S` is spent. That
    bounds the review, not the process: Python joins the worker thread at
    exit, so the process stays until the call returns or it is killed."""

    def __init__(self, workers: int, spend: Spend) -> None:
        super().__init__(max_workers=workers)
        self._spend = spend
        self._submitted: list[Future[Any]] = []

    def submit(
        self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any
    ) -> Future[Any]:
        future = super().submit(fn, *args, **kwargs)
        self._submitted.append(future)
        return future

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        if exc_type is None:
            return super().__exit__(exc_type, exc_val, exc_tb)
        until = time.monotonic() + CLEANUP_BUDGET_S
        self._spend.halt()
        self.shutdown(wait=False, cancel_futures=True)
        stop_review_runners(until)
        # `wait` never sees a future cancelled in the queue as done.
        running = [future for future in self._submitted if not future.cancelled()]
        wait(running, timeout=max(until - time.monotonic(), 0.0))
        return None


def _continuation_blocked(
    runs: Sequence[_LensRun],
    lens: str,
    fleet: ReviewFleet | None,
    telemetry: Telemetry | None,
) -> bool:
    """Whether the fleet's fallback breaker stops this lens's
    continuation: the prepared base never prepared, the breaker tripped
    on a shared failure, and this lens's own standing report is a
    fallback runner that failed like the recorded ones -- a fresh runner
    would repeat the review's broken step, not read its files. The skip
    is its own event, so the events file shows the round was bounded on
    purpose."""
    if fleet is None or not fleet.tripped():
        return False
    ran = _latest_run(runs, lens)
    report = ran.report if ran is not None else None
    if report is None or report.status is not RunnerStatus.FAILED:
        return False
    if not fleet.fallback_failed_like(_fallback_signature(report.note)):
        return False
    if telemetry is not None:
        telemetry.record("fleet", "continuation skipped", {"lens": lens})
    return True


def _latest_run(runs: Sequence[_LensRun], lens: str) -> _LensRun | None:
    """The lens's most recent run, or None when it has none: the
    standing report the continuation gate reads."""
    found: _LensRun | None = None
    for ran in runs:
        if ran.result.lens == lens:
            found = ran
    return found


def _traced_review(
    event: PrEvent,
    trace: ReviewTrace | None,
    redactor: Redactor,
    body: Callable[[ReviewTrace], AgenticReview],
) -> AgenticReview:
    """Run `body` under one review span, or under the caller's open one.
    A caller that opened the span sets `atlas.review_event` itself, after
    any change it makes to the event."""
    if trace is None:
        acquire_shared()
    try:
        active = opening_trace(trace, lambda text: redactor(text).text)
        outer = current_review()
        if outer is not None:
            return _with_trace(outer, body(active))
        with active.review(event.repo, event.pr_number, event.head_sha) as span:
            review = body(active)
            span.set("atlas.review_event", review.event.value)
            return _with_trace(span, review)
    finally:
        if trace is None:
            release_shared()


def _with_trace(span: Any, review: AgenticReview) -> AgenticReview:
    trace_id = span.trace_id() if span is not None else ""
    if not trace_id:
        return review
    return replace(review, trace_id=trace_id)


def _traced_lens(
    trace: ReviewTrace, event: PrEvent, lens: str, *args: Any, **kwargs: Any
) -> _LensRun:
    with trace.lens(lens) as lens_span:
        ran = _review_one(event, lens, *args, trace=trace, **kwargs)
        lens_span.set("atlas.lens.state", ran.result.state.value)
        runner_note = ran.report.note if ran.report is not None else ""
        if ran.result.state is LensState.NOT_RUN and runner_note:
            # The runner's own note is the diagnostic the fixed NOT RUN
            # reason no longer carries (issue #926): the trace keeps it,
            # the draft's Runner line keeps it, the post renders neither.
            lens_span.set("atlas.lens.runner_note", runner_note)
        if ran.result.outcome is not None:
            label = limit_label(
                [cause.value for cause in ran.result.outcome.causes],
                controller_detail(ran.result.outcome.detail),
            )
            if label:
                lens_span.set("atlas.limit_stop", label)
            if ran.result.state is LensState.FAILED:
                lens_span.set("atlas.lens.failure", _failure_reason(ran.result))
        return ran


def _failure_reason(result: LensResult) -> str:
    """The failed lens's own why, as the ledger line renders it: the
    attestation's causes and the outcome's detail. `retry_reasons` stays
    controller text only, so this formatter adds the detail a model or
    transport error records beside its cause label -- the text the ledger
    line renders as its detail part, so the span and the event match the
    line instead of carrying labels alone. An UNPARSED reply's detail is
    already among the reasons, and is not added twice. Trace-span text
    only (issue #926) -- the posted comment names the failed lens and the
    run's trace id, and carries none of this; the span's scrub applies."""
    outcome = result.outcome
    assert outcome is not None
    reasons = [*retry_reasons(outcome)]
    if outcome.detail and Cause.UNPARSED not in outcome.causes:
        reasons.append(outcome.detail)
    return "; ".join(reasons)


def _not_run(
    trace: ReviewTrace,
    lens: str,
    index: int,
    assigned: frozenset[str],
    reason: str,
    spend: Spend,
    reprovision_note: str = "",
    telemetry: Telemetry | None = None,
    recorded: str = "",
) -> _LensRun:
    """A lens that was never started still gets a span, so a trace shows
    why a picked lens has no model calls. `recorded` is the failure's own
    text -- an exception message with its endpoint URL -- when `reason` is
    its fixed controller mapping: the trace and the telemetry keep it
    (issue #926's rule), and the draft and the post render only the fixed
    reason."""
    with trace.lens(lens) as lens_span:
        result = LensResult(
            lens, index, None, None, reason=reason, scope=assigned,
            reprovision_note=reprovision_note,
        )  # fmt: skip
        lens_span.set("atlas.lens.state", result.state.value)
        lens_span.set("atlas.lens.reason", reason)
        if recorded:
            lens_span.set("atlas.lens.refusal", recorded)
        if recorded and telemetry is not None:
            telemetry.record("lens", "not run", {"lens": lens, "why": recorded})
        return _LensRun(result, [], None, spend, ())


# What a re-provision note starts with when no fresh Sprite was made.
NOT_REPROVISIONED = "skipped: "


class _ReprovisionedRefusal(CreateRefusedError):
    """A create refused on the re-provision's own provisioning: the
    original refusal propagates to the caller's NOT RUN handling, and the
    note it carries is what keeps the re-provision named in the draft
    whatever the retry's outcome. It also carries what the first runner
    left: its report, whose Sprite may still be up (#1507), and the
    session's secrets and flagged values."""

    def __init__(
        self,
        message: str,
        reprovision_note: str = "",
        earlier_reports: tuple[RunnerReport, ...] = (),
    ) -> None:
        super().__init__(message)
        self.reprovision_note = reprovision_note
        self.earlier_reports = earlier_reports
        self.secrets: list[BridgeSecret] = []
        self.flagged: tuple[str, ...] = ()


class SpriteReprovisionQueueExhausted(_ReprovisionedRefusal, SpriteQueueExhausted):
    """The slot queue ran out on the re-provision's own create: the
    lens's first runner already ran and failed, so the lens did not go
    unstarted, and the note naming that runner is what the draft keeps
    beside the queue's own reason."""


def _queue_reason(exc: CreateRefusedError) -> str:
    """The queue exhaustion's fixed reason: a queue that ran out before
    the lens's first create says not started; one that ran out on the
    re-provision's own create says the re-provision, because that lens's
    first runner already ran."""
    if isinstance(exc, SpriteReprovisionQueueExhausted):
        return SPRITE_QUEUE_REPROVISION_REASON
    return SPRITE_QUEUE_REASON


def _queued_out_lens_run(
    trace: ReviewTrace,
    lens: str,
    index: int,
    assigned: frozenset[str],
    spend: Spend,
    telemetry: Telemetry | None,
) -> _LensRun:
    """The queue ran past the reserve: no slot, no attempt. Running on
    would put this lens's Sprite outside the cap the queue exists to
    keep, inside the wall the reserve protects -- the exhaustion is
    already in the telemetry, and the queue's own reason is what the
    draft renders."""
    return _not_run(
        trace, lens, index, assigned, SPRITE_QUEUE_REASON, spend,
        telemetry=telemetry,
    )  # fmt: skip


def _granted_lens_run(
    trace: ReviewTrace,
    lens: str,
    index: int,
    assigned: frozenset[str],
    spend: Spend,
    telemetry: Telemetry | None,
    run: Callable[[], _LensRun],
) -> _LensRun:
    """One granted lens's attempt. A halt that landed while the lens
    queued for its org slot is observed here, at the grant -- the review
    that stopped provisions no Sprite -- and a create refusal is that
    lens's NOT RUN, mapped by `_refused_lens_run`; any other failure
    halts the spend and propagates."""
    if spend.halted:
        return _not_run(trace, lens, index, assigned, HALTED_REASON, spend)
    try:
        return run()
    except CreateRefusedError as exc:
        return _refused_lens_run(trace, lens, index, assigned, exc, spend, telemetry)
    except BaseException:
        spend.halt()
        raise


def _refused_lens_run(
    trace: ReviewTrace,
    lens: str,
    index: int,
    assigned: frozenset[str],
    exc: CreateRefusedError,
    spend: Spend,
    telemetry: Telemetry | None,
) -> _LensRun:
    """A create refused on one lens's runner is that lens's problem
    (#690): the review keeps every other lens's result, and this one is
    NOT RUN with why, so the draft cannot approve. A refusal of the
    re-provision's own create carries the re-provision note, so the
    draft still names it. A queue that ran past the reserve is its own
    reason: the org never gave this lens a slot in time, and the reason
    says that, not the sandbox -- and a queue that ran out on the
    re-provision's own create says the lens's first runner, because that
    lens did start. The refusal's own text is debug detail (issue #926):
    the fixed reason is what the draft and the post render, and the
    trace and the telemetry keep the refusal itself."""
    queued_out = isinstance(exc, SpriteQueueExhausted)
    spent = exc if isinstance(exc, _ReprovisionedRefusal) else None
    ran = _not_run(
        trace, lens, index, assigned,
        _queue_reason(exc) if queued_out else SANDBOX_REFUSED_REASON, spend,
        reprovision_note=spent.reprovision_note if spent else "",
        telemetry=telemetry,
        recorded=str(exc),
    )  # fmt: skip
    if spent is None:
        return ran
    return replace(
        ran,
        secrets=spent.secrets,
        flagged=spent.flagged,
        earlier_reports=spent.earlier_reports,
    )


@dataclass
class _LensRun:
    result: LensResult
    secrets: list[BridgeSecret]
    report: RunnerReport | None
    spend: Spend
    flagged: tuple[str, ...]
    earlier_reports: tuple[RunnerReport, ...] = ()
    """This lens's earlier runners' reports, when the lens was
    re-provisioned: every runner's report is kept, so an unverified
    delete of any of them is named in the draft."""


def _each_settled(futures: Sequence[Future[_LensRun]]) -> Iterator[_LensRun]:
    """Each lens future's run, as the futures complete, and then the
    first unexpected exception (#668).

    Every future is collected before an exception is raised: raising at
    the first one left the lenses that settled after it with no progress
    record, and dropped any later exception unseen. The exception
    raised is still the first one ``as_completed`` yields (completion
    order for the futures still running when collection starts), once
    every future has completed, with the type names of the later ones
    as a note on it. A BaseException that is not an Exception is not
    held back: it is raised when its future completes, and it carries
    the type names of any exceptions held before it as a note."""
    raised: list[Exception] = []
    for future in as_completed(futures):
        exc = future.exception()
        if exc is None:
            yield future.result()
        elif isinstance(exc, Exception):
            raised.append(exc)
        else:
            if raised:
                kinds = ", ".join(type(held).__name__ for held in raised)
                exc.add_note(f"{len(raised)} lens future(s) raised before it: {kinds}")
            raise exc
    if raised:
        first, later = raised[0], raised[1:]
        if later:
            kinds = ", ".join(type(exc).__name__ for exc in later)
            first.add_note(f"{len(later)} more lens future(s) raised: {kinds}")
        raise first


def _record_progress(
    telemetry: Telemetry | None,
    names: Sequence[str],
    runs: Sequence[_LensRun],
    spend: Spend,
    changed: frozenset[str],
    *,
    step: str = LENS_SETTLED_STEP,
    funding_source: str = "",
) -> None:
    """One progress record into the run's events file (#702, D79), after
    a lens settles and once when the lens loop ends.

    The service's keep-or-cancel decision reads these back from the run
    directory while the review is still running: the fraction of planned
    lenses with a settled attempt, the spend so far against the derived
    reservation, and the paths the review is still reading. A record
    made while lenses are in flight counts every planned lens as still
    reading what its settled passes left unread -- a first pass can cover
    part of a large diff (D1284, D1302), so a clean one is not the end of
    the lens (#1477) -- and the whole changed set when no pass has
    settled. The closing
    record reads the gate's own unread list instead: the lens loop has
    ended, so what is still unread is exactly what no lens read. The
    record is cumulative -- the newest one is the state -- and the
    fields are the decision's own inputs, so a mutant that drops any of
    them is visible to the decision's tests. The reading list is capped
    (`head_change.READING_CHARS`), and a record whose list was cut says
    so, because a path missing from it proves nothing then."""
    if telemetry is None:
        return
    results = [ran.result for ran in runs]
    done = {result.lens for result in results if result.outcome is not None}
    if step == LENS_SETTLED_STEP:
        pending = _pending_by_lens(results, changed)
        # A lens whose passes name no scope is covered by a clean one only.
        settled_whole = _clean_runs(results).keys() | {
            result.lens for result in results if result.scope is not None
        }
        reading: set[str] = set()
        for name in names:
            reading |= pending.get(name, frozenset())
            if name not in settled_whole:
                reading |= changed
        done -= pending.keys()
    else:
        reading = set(_still_unread(results, changed))
    text, cut = cap_reading(sorted(reading))
    # One sample. `hold` writes settled and then held; reading them
    # separately can book the hold as a bill in a crash backfill
    # (round-1 review of #799).
    committed, settled, held = spend.snapshot()
    fields: dict[str, str | int] = {
        FIELD_LENS: runs[-1].result.lens if runs else "",
        FIELD_LENSES_DONE: len(done),
        FIELD_LENSES_TOTAL: len(names),
        FIELD_CALLS: spend.calls,
        FIELD_COMMITTED_USD: str(committed),
        FIELD_SETTLED_USD: str(settled),
        FIELD_HELD_USD: str(held),
        FIELD_RESERVATION_USD: str(spend.limits.reservation_usd),
        FIELD_READING: text,
    }
    if cut:
        fields[FIELD_READING_CUT] = 1
    if funding_source:
        fields[FIELD_SOURCE] = funding_source
    telemetry.record(PROGRESS_PHASE, step, fields)


def _marked_run_reports(
    runs: Sequence[_LensRun],
) -> tuple[tuple[RunnerReport, bool], ...]:
    """Every lens runner's report, paired with whether a re-provision
    recovered it: an earlier runner's failure is recovered when the same
    lens's standing runner completed (D1036) -- the re-provision is the
    retry the failure earned -- or, where that was refused, a later run of
    the lens did. The standing runner's own report is never marked
    recovered."""
    return tuple(
        (
            report,
            report is not ran.report
            and any(
                _standing_completed(later)
                for later in runs[index:]
                if later.result.lens == ran.result.lens
            ),
        )
        for index, ran in enumerate(runs)
        for report in (
            *ran.earlier_reports,
            *(() if ran.report is None else (ran.report,)),
        )
    )


def _standing_completed(ran: _LensRun) -> bool:
    return ran.report is not None and ran.report.status is RunnerStatus.COMPLETED


def _combined_runner(
    marked: Sequence[tuple[RunnerReport, bool]],
) -> RunnerReport | None:
    """The report the draft's Runner line shows: a runner that did not
    complete -- unless a re-provision recovered it under its lens's
    standing completed runner (D1036), in which case the failure does
    not hold the review's coverage back -- else one whose delete was not
    verified, which blocks and stays visible whatever the recovery, else
    the last."""
    if not marked:
        return None
    for report, recovered in marked:
        if report.status is not RunnerStatus.COMPLETED and not recovered:
            return report
    for report, _ in marked:
        if report.cleanup is CleanupStatus.DESTROY_UNVERIFIED:
            return report
    return marked[-1][0]


def _review_one(
    event: PrEvent,
    lens: str,
    diff: str,
    trees: SourceTrees,
    *,
    library: LensLibrary,
    model: LensModel,
    limits: AgenticLimits,
    ledger: AttemptLedger,
    sprites: SpritesApi,
    runner_ledger: RunnerLedger,
    redactor: Redactor,
    clock: Clock,
    context: Sequence[UntrustedBlock],
    telemetry: Telemetry | None,
    fence_nonce: str,
    bridge_root: str,
    contract: str | None,
    task_socket: str,
    index: int,
    assigned: frozenset[str] | None = None,
    spend: Spend | None = None,
    review_started: float | None = None,
    review_deadline: float | None = None,
    runner_name: str | None = None,
    continuation: bool = False,
    create_gate: threading.Semaphore | None = None,
    create_retries: int = DEFAULT_CREATE_RETRIES,
    evidence_digest: str | None = None,
    ranks: PathRanks | None = None,
    run_proposals: tuple[CommandProposal, ...] = (),
    approval_channel: ApprovalChannel | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    history: HistoryBundle | None = None,
    pr_body: str = "",
    tool_log: Callable[[str], None] | None = None,
    shared_sweep: SharedSweep | None = None,
    shared_grounding: SharedGrounding | None = None,
    shared_cache_write: SharedCacheWrite | None = None,
    fleet: ReviewFleet | None = None,
    first_provisions: _FirstProvisions | None = None,
    ci_backing: Mapping[tuple[str, str], Conclusion] | None = None,
    resume: tuple[tuple[str, int], ...] = (),
    unpack: UnpackLimits = DEFAULT_UNPACK,
    diff_secrets: DiffSecrets,
    trace: ReviewTrace,
) -> _LensRun:
    # The per-call bounds only; the cross-limit relations were checked by
    # the entry point against the totals its review runs on (review_lens
    # on the configured values, the derivation on the derived ones, D68).
    resolved = limits.resolve(cross_limits=False)
    declared = getattr(model, "per_call", None)
    if declared is not None and declared != resolved:
        raise ValueError("the model's per-call limits differ from this review's limits")
    contract = finding_contract() if contract is None else contract
    contract = contract_for(contract, resolved)
    changed = frozenset(f.path for f in split_files(diff))
    scope = changed if assigned is None else assigned
    body = library.body(lens)
    spend = spend or Spend(resolved)
    if body is None:
        missing = LensResult(
            lens, index, None, None, reason=NO_BODY_REASON, scope=scope
        )
        return _LensRun(missing, [], None, spend, ())
    started = clock.monotonic() if review_started is None else review_started
    deadline = (
        started + resolved.review_wall_s if review_deadline is None else review_deadline
    )
    # The run-scoped operator-approval gate (config slice S7, D88), built
    # per lens run: the proposals the repo's default-branch config named,
    # the channel they become requests on (the decided channel is
    # pre-approval -- installation admins pre-approve on the S10 settings
    # page, part B; no live approval during a review -- the live review
    # passes the operator's PreApproved set until it lands, D1278), and the run's own wall and
    # dollar bounds as the
    # wait's limits. The gate and its approved set live and die with this
    # lens run's runner -- an approval is never carried to another lens's
    # runner, another run, or any state on the volume.
    approvals = (
        RunApprovals(
            {p.name: p for p in run_proposals},
            approval_channel if approval_channel is not None else NeverApproved(),
            clock,
            lambda: deadline - clock.monotonic(),
            lambda: spend.committed_usd < resolved.reservation_usd,
        )
        if run_proposals
        else None
    )
    if approvals is not None and telemetry is not None:
        # The run's allow-list is configured: the proposals count is the
        # operator-facing fact (D88) -- a run that proposed nothing and a
        # run whose proposals never reached the coordinator look the same
        # in the draft, and this record is what tells them apart.
        telemetry.record(
            "run approvals", "configured", {"proposals": len(run_proposals)}
        )
    ledger_lens = lens
    if continuation:
        # A continuation is its own ledger entry. The lens's own attempt
        # stays settled when it left files unread (D42); this entry is the
        # coordinator assigning those files, not a retry of that attempt.
        ledger_lens = f"{lens}#{_scope_digest(scope, resume)}"
    else:
        # The run's scope is part of the entry's identity (round-5
        # review of #748): the ledger is deployment-wide, and a delta
        # run's settled lens at this head shares the key a later full
        # run at the same head would compute -- the reused result's
        # unread list is the delta's, and the full review would claim
        # files no lens ever read. The `@` marker cannot collide with
        # the continuation's `#`-hex suffix or `#reassess`; the same
        # scope at the same head still reuses its settled attempt, so a
        # crash-and-resume of one review bills nothing twice.
        ledger_lens = f"{lens}@{_scope_digest(scope)}"
    key = LensKey(
        event.repo, event.pr_number, event.head_sha, ledger_lens, body_digest(body)
    )
    if isinstance(next_step(ledger.attempts(key), resolved.retries), Settled):
        settled = _result(key, ledger.attempts(key), resolved, index)
        run = _LensRun(
            replace(settled, lens=lens, scope=scope),
            [],
            None,
            spend,
            (),
        )
        if evidence_digest is None:
            # No snapshot was gathered: D73's check is not wired here, and
            # reuse is exactly what it was before it existed.
            return run
        return _reused_with_reassessment(
            run,
            settled,
            key,
            event,
            lens,
            diff,
            trees,
            body,
            contract,
            fence_nonce,
            context,
            evidence_digest,
            model,
            spend,
            resolved,
            clock,
            ledger,
            redactor,
            diff_secrets,
            scope,
            trace,
            deadline,
            pr_body,
            unpack=unpack,
        )
    session = _Session()
    scrubber = Redactor(
        redactor.known_secrets,
        (*redactor.sources, session.flagged),
        (*redactor.flagged, *diff_secrets.values),
    )

    def scrub(text: str) -> str:
        return scrubber(text).text

    lens_trace = trace.with_scrub(scrub)
    turns: list[TurnRequest] = []
    traced_model = _CountedModel(lens_trace.wrap_model(model), turns)
    # The first turn's two halves, so each rides where the shared-prefix
    # path puts it: the review-stable context half behind the cache
    # breakpoint, the per-lens listing half in the message (speed item 4).
    # The join is `first_turn`'s own, so the paged path's text is what it
    # always was.
    shared_context = context_turn(event, context, fence_nonce)
    files_listing = files_turn(diff, scope, ranks, fence_nonce, resume)
    job = LensJob(
        lens,
        body,
        key.body_sha256,
        contract,
        first_turn_from(shared_context, files_listing),
        scope,
        trees.sources(diff, scope, unpack),
        fence_nonce,
        trees.head,
        diff,
        shared_context=shared_context,
        files_listing=files_listing,
        pr_body=pr_body,
        tool_log=tool_log,
        repo_setup=setup is not None and bool(setup.commands),
        resume=resume,
        unpack=unpack,
    )
    name = runner_name or event_runner_name(event)
    # D1084: the attempt's bridge budget follows the diff this lens is
    # scoped to, so reading every page once never spends the room the
    # lens traces with.
    scoped = [f for f in split_files(diff) if f.path in scope]
    session_limits = session_for_diff(
        sum(len(f.text.encode()) for f in scoped), len(scoped)
    )

    def in_session(bridge: Bridge) -> str:
        session.bridges.append(bridge)
        digest = name.rsplit("-", 1)[-1]
        hold = _lens_hold(
            hold_now[0] or LEASE_LOST.get(),
            sprites,
            bridge.session,
            digest,
            task_socket,
            lens,
            telemetry,
        )
        with hold:
            return _attempts(
                lens_trace.wrap_bridge(bridge), job, traced_model,
                spend, clock, ledger, key, resolved,
                deadline, started, session, scrub, evidence_digest,
                shared_sweep, shared_grounding, shared_cache_write, ci_backing,
            )  # fmt: skip

    def run_bridge_call(**overrides: Any) -> RunnerReport:
        return run_bridge(
            sprites, runner_ledger, trees, in_session,
            redactor=scrubber, changed=scope, name=name,
            deadline_s=max(deadline - clock.monotonic(), 0.0), clock=clock,
            telemetry=telemetry,
            root=bridge_root,
            create_gate=create_gate,
            create_retries=create_retries,
            approvals=approvals,
            session_limits=session_limits,
            unpack=unpack,
            **overrides,
        )  # fmt: skip

    hold_now = [True]

    def provision() -> RunnerReport:
        """One provisioning of this lens's runner and staging of the
        trees: a fresh, nonce-owned Sprite each time it is called. The
        lens's first provisioning this review takes the review's fork
        from the prepared base when the review runs one; every later one
        -- the re-provision behind a failed runner, a continuation --
        provisions this lens's own Sprite the way the review has always
        done, which is the bounded fallback. The hold follows the
        provisioning: a forked runner runs hold-less under its keep-awake
        lease, and a lens's own runner takes the exec-based task hold as
        today."""
        if fleet is None or first_provisions is None or first_provisions.taken(lens):
            hold_now[0] = True
            return run_bridge_call(
                setup=setup,
                python_candidates=python_candidates,
                toolchain=toolchain,
                toolchain_root=toolchain_root,
                history_bundle=history.bundle if history is not None else None,
                history_base=history.base_sha if history is not None else "",
                unique_names=True,
            )
        prepared = fleet.base()
        if prepared is None:
            # The base never prepared: arm the review's fallback breaker
            # with the base failure's own signature, so the fallback
            # runners failing the same step are counted against it.
            fleet.base_lost(_fallback_signature(fleet.failure_note()))
            _record_fleet_fallback(
                telemetry, scrub, lens, "the prepared base is unavailable"
            )
            hold_now[0] = True
            return run_bridge_call(
                setup=setup,
                python_candidates=python_candidates,
                toolchain=toolchain,
                toolchain_root=toolchain_root,
                history_bundle=history.bundle if history is not None else None,
                history_base=history.base_sha if history is not None else "",
                unique_names=True,
            )
        hold_now[0] = False
        if telemetry is not None:
            # The fork-versus-fallback decision's other half, per lens:
            # which lens forked, from which base.
            telemetry.record(
                "fleet",
                "forked from the base",
                {"lens": lens, "base": prepared.name},
            )
        return run_bridge_call(
            fork_from=(prepared.name, prepared.checkpoint_id),
            prepared_staged=prepared.staged,
            history_bundle=history.bundle if history is not None else None,
            history_base=history.base_sha if history is not None else "",
        )

    try:
        report, reprovision_note, earlier_reports = _provisioned_report(
            provision,
            turns=turns,
            deadline=deadline,
            clock=clock,
            scrub=scrub,
            telemetry=telemetry,
            lens=lens,
            spend=spend,
            fleet=fleet,
        )
    except _ReprovisionedRefusal as exc:
        exc.secrets, exc.flagged = list(session.secrets), tuple(session.flagged())
        raise
    result = replace(
        _result(key, ledger.attempts(key), resolved, index),
        lens=lens,
        scope=scope,
        reprovision_note=reprovision_note,
    )
    result = _with_runner_cause(result, report)
    _record_lens_failure(telemetry, scrub, lens, result)
    _record_not_run(telemetry, scrub, lens, result, report.note)
    secrets = list(session.secrets)
    flagged = tuple(session.flagged())
    return _LensRun(
        result, secrets, report, spend, flagged, earlier_reports=earlier_reports
    )


@dataclass
class _FirstProvisions:
    """The lenses that have provisioned once this review. The fork-based
    flow's stickiness is per lens across the whole review, not per
    `review_lens` call: a continuation round is a fresh call, and without
    the review-scoped holder it would fork from the base again -- up to a
    fork per continuation against the beta's per-minute fork budget,
    where the record says a continuation provisions the lens's own
    Sprite. Workers share it; `taken` marks and answers under the lock."""

    _lenses: set[str] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def taken(self, lens: str) -> bool:
        """Mark the lens's first provisioning taken, and answer whether it
        already was."""
        with self._lock:
            was = lens in self._lenses
            self._lenses.add(lens)
            return was


def _record_fleet_fallback(
    telemetry: Telemetry | None,
    scrub: Callable[[str], str],
    lens: str,
    why: str,
) -> None:
    """One event per lens the fork-based flow sent down the per-lens
    provisioning path instead (the prepared base unavailable): the reason
    is controller text, the event is what makes a fleet-less review
    diagnosable from the events file alone."""
    if telemetry is None:
        return
    telemetry.record("fleet", "provisioning this lens's own runner",
                     {"lens": lens, "why": scrub(why)})  # fmt: skip


class _HeldLens:
    """The controller-held task hold for one lens's own runner, with the
    wakefulness decision it makes recorded: taken, and failed with the
    hold's own evidence. A failed create raises out of `__enter__`, a
    failed refresh out of `__exit__` -- both recorded here, the body's
    own exceptions passed through untouched, never renamed into hold
    failures. The hold's text goes to the events and the trace; a post
    never carries it."""

    def __init__(self, hold: LensHold, telemetry: Telemetry | None, lens: str) -> None:
        self._hold = hold
        self._telemetry = telemetry
        self._lens = lens

    def __enter__(self) -> Self:
        try:
            self._hold.__enter__()
        except BoundaryError as exc:
            self._failed(exc)
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> bool:
        if exc_type is not None:
            return self._hold.__exit__(exc_type, exc, tb)
        try:
            return self._hold.__exit__(exc_type, exc, tb)
        except BoundaryError as hold_exc:
            self._failed(hold_exc)
            raise

    def _failed(self, exc: BoundaryError) -> None:
        if self._telemetry is None:
            return
        self._telemetry.record(
            "keepalive",
            "lens task hold failed",
            {"lens": self._lens, **failure_evidence(exc)},
            status=ERROR,
            error=str(exc),
        )


def _lens_hold(
    wanted: bool,
    sprites: SpritesApi,
    session: Session,
    digest: str,
    task_socket: str,
    lens: str,
    telemetry: Telemetry | None,
) -> AbstractContextManager[Any]:
    """The wakefulness hold one lens's own runner runs under, decided
    once here: a tasks-wakefulness backend takes the controller-held
    guest task hold (`_HeldLens`, its own decision recorded); a
    lease-wakefulness backend never does -- the control-plane lease its
    provisioning took, and the execs' long polls when that lease was
    lost, are the wakefulness -- and the decision is recorded, so the
    events file tells a skipped hold from a forgotten one."""
    if not wanted:
        return nullcontext()
    if wakefulness_of(sprites) == WAKEFULNESS_LEASE:
        if telemetry is not None:
            telemetry.record(
                "keepalive",
                "lens wakefulness decided",
                {"lens": lens, "path": "control-plane lease; no guest task hold"},
            )
        return nullcontext()
    return _HeldLens(lens_hold(session, digest, task_socket), telemetry, lens)


def _record_lens_failure(
    telemetry: Telemetry | None,
    scrub: Callable[[str], str],
    lens: str,
    result: LensResult,
) -> None:
    """One telemetry event per failed lens (issue #926): the lens and the
    causes-and-detail text the draft's own ledger line renders, so a
    review whose lenses all failed is diagnosable from the events file
    alone, without reading the draft. A never-attempted lens is a NOT RUN,
    not a failure, and records nothing here."""
    if telemetry is None or result.state is not LensState.FAILED:
        return
    why = scrub(_failure_reason(result))
    telemetry.record("lens", "failed", {"lens": lens, "why": why})


def _record_not_run(
    telemetry: Telemetry | None,
    scrub: Callable[[str], str],
    lens: str,
    result: LensResult,
    runner_note: str,
) -> None:
    """One telemetry event per never-attempted lens whose runner left a
    note (issue #926): the runner's own text -- the diagnostic the fixed
    NOT RUN reason no longer carries -- stays on the trace, the telemetry
    and the draft's Runner line, never in the posted comment. A lens with
    no runner note records nothing here."""
    if telemetry is None or result.state is not LensState.NOT_RUN:
        return
    if not runner_note:
        return
    telemetry.record("lens", "not run", {"lens": lens, "why": scrub(runner_note)})


def _provisioned_report(
    provision: Callable[[], RunnerReport],
    *,
    turns: Sequence[TurnRequest],
    deadline: float,
    clock: Clock,
    scrub: Callable[[str], str],
    telemetry: Telemetry | None,
    lens: str,
    spend: Spend | None,
    fleet: ReviewFleet | None = None,
) -> tuple[RunnerReport, str, tuple[RunnerReport, ...]]:
    """One provisioning of the lens's runner, with the one re-provision
    behind it: a runner that failed -- or whose create was refused --
    before the lens's first model call is provisioned once more on a
    fresh Sprite, bounded by what the review's wall has left -- and not
    spent at all when the review has halted in the meantime, because a
    stopped review provisions no Sprite. Returns the
    standing report, the re-provision note (empty when there was none),
    and the earlier runners' reports, the standing one never among them --
    every runner's report is kept, so an unverified delete of the first
    reaches the draft, also when the re-provision's create was refused
    (`_ReprovisionedRefusal`). A refusal the
    wall cannot answer propagates: the caller's NOT RUN handling is what
    a refused lens has always earned, never an assert.

    When the review's prepared base never prepared and a fallback runner
    has already failed this failure's signature, the re-provision is
    skipped: the failure is the review's shared environment repeating,
    and a fresh Sprite would only repeat it -- the fleet's breaker is
    what keeps a base-plus-fallback outage at one round of Sprites."""
    note = ""
    earlier: tuple[RunnerReport, ...] = ()
    try:
        first = provision()
    except CreateRefusedError as exc:
        # A queue that ran past the reserve is not a refused create: the
        # org had no slot to give and the wall no longer funds an
        # attempt, so a re-provision can only repeat the wait against a
        # smaller reserve -- the lens's NOT RUN handling owns it.
        if isinstance(exc, SpriteQueueExhausted):
            raise
        # A refused create can land after the wall -- the create loop's
        # give-up carries no trailing deadline check -- and with no time
        # left there is nothing to re-provision across.
        if (
            clock.monotonic() >= deadline
            or len(turns)
            or (spend is not None and spend.halted)
        ):
            # A halt that landed before the re-provision is the same
            # answer as a spent wall: the refusal propagates, and the
            # stopped review creates no fresh Sprite.
            raise
        if telemetry is not None:
            telemetry.record(
                "runner",
                "re-provisioned",
                {"lens": lens, "why": "the create was refused"},
            )
        note = (
            "the first create was refused before the lens's first model "
            "call, and the lens spent its one re-provision on a fresh "
            "Sprite (the create was refused)"
        )
        try:
            return provision(), note, earlier
        except CreateRefusedError as later:
            if isinstance(later, SpriteQueueExhausted):
                # The queue ran out on the re-provision's own create: the
                # note naming the refused first create is what the draft
                # keeps beside the queue's reason.
                raise SpriteReprovisionQueueExhausted(str(later), note) from later
            raise _ReprovisionedRefusal(str(later), note) from later
    first_failure = _re_provision_note(first, len(turns), deadline, clock, scrub)
    if first_failure is None:
        return first, note, earlier
    if spend is not None and spend.halted:
        # The review stopped while this lens's first runner ran: the
        # re-provision would create a Sprite the halted review will
        # never use, so the failed first report stands and the note
        # names the halt instead of a fresh Sprite.
        halted = f"{NOT_REPROVISIONED}the review halted before its re-provision"
        return first, halted, earlier
    if fleet is not None:
        earlier_failure = fleet.fallback_failure(
            lens, _fallback_signature(first_failure)
        )
        if earlier_failure:
            # The breaker's own answer: this failure was already recorded
            # -- by the failed base, or by another lens's fallback runner
            # -- so the re-provision is skipped and named. The note is
            # fixed controller text: the failure's own text stays on the
            # trace and the telemetry, never in the draft.
            if telemetry is not None:
                telemetry.record(
                    "fleet",
                    "re-provision skipped",
                    {"lens": lens, "like": earlier_failure},
                )
            skipped = (
                f"{NOT_REPROVISIONED}the first runner failed before the lens's "
                f"first model call, as {earlier_failure}'s runner already had "
                "this review, so the review stopped repeating it"
            )
            return first, skipped, earlier
    if telemetry is not None:
        telemetry.record(
            "runner", "re-provisioned", {"lens": lens, "why": first_failure}
        )
    note = (
        "the first runner failed before the lens's first model call, and "
        "the lens spent its one re-provision on a fresh Sprite "
        f"({first_failure})"
    )
    try:
        return provision(), note, (first,)
    except CreateRefusedError as exc:
        if isinstance(exc, SpriteQueueExhausted):
            # The queue ran out on the re-provision's own create: the
            # lens's first runner already ran and failed, so "not
            # started" would be false -- the re-provision's own reason
            # says that, and the note naming the first runner is kept.
            raise SpriteReprovisionQueueExhausted(str(exc), note, (first,)) from exc
        raise _ReprovisionedRefusal(str(exc), note, (first,)) from exc


def _reassess_key(key: LensKey) -> LensKey:
    """The re-assessment ledger key (D73): the lens key with `#reassess`
    appended to the lens name. The lens's own key keeps its settled state
    whatever a re-assessment reply does, and a continuation's scope suffix
    -- twelve hex characters -- cannot collide with one that is not hex."""
    return LensKey(
        key.repo,
        key.pr_number,
        key.head_sha,
        f"{key.lens}{REASSESS_SUFFIX}",
        key.body_sha256,
    )


def _reused(
    run: _LensRun,
    effective: AttemptOutcome,
    withdrawn: Sequence[Withdrawn],
    note: str,
) -> _LensRun:
    """The reused result with its D73 composition applied: the settled
    outcome's other fields stand -- the attestation, causes, turns and
    coverage are the lens's own full run's -- and the findings, the
    withdrawals and the note are the re-assessments'."""
    return _LensRun(
        replace(
            run.result,
            outcome=effective,
            withdrawn=tuple(withdrawn),
            reassess_note=note,
        ),
        run.secrets,
        run.report,
        run.spend,
        run.flagged,
    )


def _reused_with_reassessment(
    run: _LensRun,
    settled: LensResult,
    key: LensKey,
    event: PrEvent,
    lens: str,
    diff: str,
    trees: SourceTrees,
    body: str,
    contract: str,
    fence_nonce: str,
    context: Sequence[UntrustedBlock],
    evidence_digest: str,
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    ledger: AttemptLedger,
    redactor: Redactor,
    diff_secrets: DiffSecrets,
    scope: frozenset[str],
    trace: ReviewTrace,
    deadline: float,
    pr_body: str = "",
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> _LensRun:
    """The reuse path with D73's re-assessment wired: compose the reused
    result's effective findings from the settled outcome and every
    re-assessment already recorded for it, then, when the snapshot digest
    differs from the one stored with the result -- or none was stored --
    earn the one bounded re-assessment call, record it, and compose again.

    A settled outcome that was not attested earns no re-assessment: it has
    no prior findings to keep, and a single no-tools call is not a lens
    run -- the ordinary retry policy governs what happens to it instead.
    So does a review whose spend is halted or whose wall clock has passed:
    the reuse stands as it was, and the note says why no call was made.
    The call itself is wrapped by the lens trace like every other model
    call, so it records its completion span (round-1 review of #731, M1)."""
    # A settled result always carries its outcome; the assert is the
    # type checker's, not a new branch.
    assert settled.outcome is not None
    if settled.outcome.attestation is not Attestation.ATTESTED:
        return run
    reassess_key = _reassess_key(key)
    recorded = ledger.attempts(reassess_key)
    effective, withdrawn, note = effective_outcome(settled.outcome, recorded)
    stored = (
        ledger.evidence_digest(reassess_key)
        if recorded
        else ledger.evidence_digest(key)
    )
    if stored == evidence_digest:
        if not recorded:
            # No newer evidence, and nothing recorded: reuse is exactly
            # what it was before D73, with no extra call.
            return run
        return _reused(run, effective, withdrawn, note)
    if spend.halted or clock.monotonic() >= deadline:
        why = (
            "the review's spend was halted"
            if spend.halted
            else "the review's wall clock had passed"
        )
        return _reused(
            run, effective, withdrawn, f"the re-assessment was not run: {why}"
        )
    scrubber = Redactor(
        redactor.known_secrets,
        redactor.sources,
        (*redactor.flagged, *diff_secrets.values),
    )
    lens_trace = trace.with_scrub(lambda text: scrubber(text).text)
    # The attempt is on the ledger before its first model call, the way
    # the lens path's is (round-2 review of #731, the open Minor): a
    # billed call with nothing recorded, or an exception that fails the
    # whole review over a supplementary call, is what that ordering
    # prevents.
    number = len(recorded) + 1
    ledger.start(reassess_key, number)
    try:
        outcome = _reassess_call(
            event,
            lens,
            body,
            contract,
            fence_nonce,
            context,
            [c for c in effective.findings if c.verified],
            trees,
            diff,
            scope,
            lens_trace.wrap_model(model),
            spend,
            resolved,
            clock,
            deadline,
            pr_body=pr_body,
            unpack=unpack,
        )
    except Exception as exc:  # noqa: BLE001 - a supplementary call's failure must not fail the review
        # The last guard: whatever the call or its judging raised beyond
        # the recorded causes, the review goes on -- the attempt is
        # finished as the model error it is, the prior findings stand, and
        # the note says so. No digest is stored, so the next review
        # re-earns the bounded call.
        outcome = AttemptOutcome(
            Attestation.UNACKNOWLEDGED,
            frozenset({Cause.MODEL_ERROR}),
            detail=str(exc),
        )
    ledger.finish(
        reassess_key,
        number,
        outcome,
        scrub=lambda text: scrubber(text).text,
        evidence_digest=(
            evidence_digest if outcome.attestation is Attestation.ATTESTED else None
        ),
    )
    effective, withdrawn, note = effective_outcome(
        settled.outcome, ledger.attempts(reassess_key)
    )
    return _reused(run, effective, withdrawn, note)


def _reassess_call(
    event: PrEvent,
    lens: str,
    body: str,
    contract: str,
    fence_nonce: str,
    context: Sequence[UntrustedBlock],
    prior: Sequence[CheckedFinding],
    trees: SourceTrees,
    diff: str,
    scope: frozenset[str],
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    pr_body: str = "",
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> AttemptOutcome:
    """One bounded re-assessment call (D73): the prior findings and the
    review's context blocks in, one final reply out, quote-checked like an
    ordinary reply's -- against the head lines of every path the reply's
    and the prior findings' locations cite, not only the changed files,
    so a revision of a verified prior that cites an unchanged file can
    verify the same quote (round-2 review of #731, the open Major). No
    tools are offered -- the head SHA is unchanged, so the code the
    findings cite is the code that is there -- and there is no repair
    turn: a reply outside the contract is the failed attempt it is,
    recorded with no digest stored, so the next review of this head
    re-runs the bounded call. The call is reserved at its worst case
    against the review's shared spend (D68's derived limits and dollar
    ceiling) and settled like any turn; a BYOK refusal halts the review's
    spend the way one in the loop does. The settled call is reported to
    the eval run's usage sink under `reassess`, like the other
    controller calls, so the run's log carries it beside the lenses'."""
    sources = trees.sources(diff, scope, unpack)
    request = TurnRequest(
        reassess_system(lens, body, contract, fence_nonce),
        (
            UserText(
                reassess_turn(event, prior_findings_block(prior), context, fence_nonce)
            ),
        ),
        (),
        None,
    )
    reserved = _reserve_call(model, request, spend, clock, deadline, fit=False)
    if not isinstance(reserved, _Reserved):
        found = reserved[2] if len(reserved) > 2 else None
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED,
            frozenset({reserved[0]}),
            detail=reserved[1],
            limit_hit=found,
        )
    worst = reserved.worst
    started = clock.monotonic()
    try:
        reply = model.turn(request)
    except KeyRefusedError as exc:
        # A refused key is a review error, not a spend (D92): the review's
        # spend halts with the fixed cause the draft and the post carry,
        # and the refusal is never retried. The settle and the halt land
        # under one lock (`fail_and_halt`).
        spend.fail_and_halt(worst, None, exc.review_error)
        report_call("reassess", 0, clock.monotonic() - started, Decimal(0))
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED, frozenset({Cause.MODEL_ERROR}), detail=str(exc)
        )
    except ByokRefusedError as exc:
        spend.settle(worst, None)
        report_call("reassess", 0, clock.monotonic() - started, worst)
        spend.halt()
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED, frozenset({Cause.MODEL_ERROR}), detail=str(exc)
        )
    except TransportError as exc:
        # Written and never answered: a hold, not a bill (D58, D93).
        spend.hold(worst)
        report_call("reassess", 0, clock.monotonic() - started, Decimal(0), worst)
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED,
            frozenset({Cause.TRANSPORT_ERROR}),
            detail=str(exc),
        )
    except BoundaryError as exc:
        # The same three-way settle the decision and carry calls run
        # (D92's fix round 4): a priced 200 the turn rejected settles at
        # the parsed cost, a served response with no usable usage keeps
        # the reservation (D43), and a response that never arrived is a
        # failed call, released at $0. Transport failures keep their
        # reservation on the branch above (D58 item 5).
        reported = exc.reported_cost
        if reported is not None and valid_cost(reported):
            spend.settle(worst, reported)
            report_call("reassess", 0, clock.monotonic() - started, reported)
        elif reported is not None:
            spend.settle(worst, None)
            report_call("reassess", 0, clock.monotonic() - started, worst)
        else:
            spend.settle_failure(worst, None)
            report_call("reassess", 0, clock.monotonic() - started, Decimal(0))
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED,
            frozenset({_refusal_cause(exc)}),
            detail=str(exc),
        )
    spend.settle(worst, reply.cost_usd)
    report_call(
        "reassess",
        0,
        clock.monotonic() - started,
        reply.cost_usd if valid_cost(reply.cost_usd) else worst,
    )
    if not isinstance(reply, FinalReply):
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED,
            frozenset({Cause.UNPARSED}),
            detail="the re-assessment reply was a tool call, and the turn has none",
        )
    try:
        parsed = parse_reassess_reply(reply.text)
    except ContractError as exc:
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED, frozenset({Cause.UNPARSED}), detail=str(exc)
        )
    if parsed.lens != lens or parsed.body_sha256 != body_digest(body):
        return AttemptOutcome(
            Attestation.MISACKNOWLEDGED,
            detail="the re-assessment reply named another lens or body",
        )
    try:
        judged = judge(
            parsed,
            prior,
            sources,
            trees.head,
            resolved.quote_tolerance,
            pr_body=pr_body,
            unpack=unpack,
        )
    except ContractError as exc:
        return AttemptOutcome(
            Attestation.UNACKNOWLEDGED, frozenset({Cause.UNPARSED}), detail=str(exc)
        )
    return AttemptOutcome(
        Attestation.ATTESTED,
        judged.causes,
        findings=judged.checked,
        turns=1,
        changed_files=None,
        dropped=parsed.dropped,
        withdrawn=judged.withdrawn,
        revises=judged.revises,
    )


def _delta_prelude(
    event: PrEvent,
    planned: Sequence[str],
    delta: DeltaScope | None,
    changed: frozenset[str],
    round_log: RoundLog | None,
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    trace: ReviewTrace,
    redactor: Redactor,
    telemetry: Telemetry | None,
    library: LensLibrary,
    blocks: Sequence[UntrustedBlock],
) -> tuple[tuple[LensDecision, ...], tuple[RoundRecord, ...], str, str]:
    """A delta review's prelude (D83): the earlier review's records at
    the delta base -- read once, shared by the decision call and the
    carry-forward -- and the coordinator's per-lens decisions, with the
    decision call's failure text when it fell back. On a full review the
    decisions are empty and the records unused."""
    if delta is None:
        return (), (), "", ""
    records, note = _records_at(round_log, event, delta.delta_from)
    decisions, failure = _decide_lenses(
        event,
        planned,
        _reuse_eligible(records),
        delta,
        changed,
        records,
        model,
        spend,
        resolved,
        clock,
        deadline,
        fence_nonce,
        trace,
        redactor,
        library,
        blocks,
    )
    return decisions, records, note, failure


def _prior_attribution(record: RoundRecord, index: int, line: str) -> str:
    """The lens a round record's finding line belongs to, as far as the
    record can pin it: the record's own per-line attribution
    (`attributions`, written from this release on and parallel to the
    finding lines), else the `L<n>` id's entry index resolved against
    the record's lens list -- a review's initial runs are its planned
    lenses in plan order, so the first N ids name their lenses exactly --
    else the record's whole lens list when it names exactly one, else ""
    (unattributed: the line still travels every surface; it just cannot
    be pinned on one lens, and the per-lens re-assessment is not offered
    it)."""
    if index < len(record.attributions) and record.attributions[index]:
        return record.attributions[index]
    identifier = line.split(" ", 1)[0]
    match = re.fullmatch(r"L(\d+)-F\d+", identifier)
    names = [name.strip() for name in record.lens.split(",") if name.strip()]
    if match is not None:
        entry = int(match.group(1))
        if 1 <= entry <= len(names):
            return names[entry - 1]
        return ""
    if len(names) == 1:
        return names[0]
    return ""


def _reuse_eligible(records: Sequence[RoundRecord]) -> frozenset[str]:
    """The lenses a delta review may reuse (D83): the ones the earlier
    review at the delta base recorded with a settled clean run. A record
    that carries the `clean_lenses` field answers exactly (D76's rule:
    some entry of the lens ran clean; a lens the earlier review ran to a
    failure has no settled result to reuse, round-1 review of #760,
    Minor C); a record from before the field falls back to its lens
    list, which names every lens the review ran or reused -- what those
    settled as is the old record's to answer for, and this docstring no
    longer claims they ran clean."""
    names: set[str] = set()
    carrying = []
    for record in records:
        names.update(name.strip() for name in record.lens.split(",") if name.strip())
        if record.clean_lenses is not None:
            carrying.append(record)
    if not carrying:
        return frozenset(names)
    # A lens settled clean in any review recorded at the delta base has
    # a settled result that review stood behind; reuse builds on it. A
    # later round at the same head that merely failed to run the lens
    # leaves that standing; one where the lens dropped a finding does not
    # (issue #680). The records are in the order they were written.
    eligible: set[str] = set()
    for record in records:
        eligible.update(record.clean_lenses or ())
        eligible.difference_update(record.dropped_lenses)
    return frozenset(eligible)


def _decide_lenses(
    event: PrEvent,
    planned: Sequence[str],
    eligible: frozenset[str],
    delta: DeltaScope,
    changed: frozenset[str],
    records: Sequence[RoundRecord],
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    trace: ReviewTrace,
    redactor: Redactor,
    library: LensLibrary,
    blocks: Sequence[UntrustedBlock],
) -> tuple[tuple[LensDecision, ...], str]:
    """The coordinator's per-lens decision for a delta review (D83).

    The returned tuple holds exactly one decision per planned lens, in
    plan order, plus the decision call's failure text when it fell back
    (the caller records the decisions once the re-assessments have
    composed, so the telemetry event carries the whole disposition). A
    lens the earlier review did not settle clean has no settled result
    at the delta base and re-runs structurally; the rest are the
    judgment call's to decide -- from the incremental diff and the fresh
    evidence, whether the incoming changes could affect the lens's
    concern. The call is skipped, and every lens re-runs (the safe
    direction), when the delta could not be established: with no
    incremental diff there is nothing to judge from, and the follow-up
    is an ordinary full review. It is also skipped when the offer is
    empty (round-1 review of #760, Minor E): nothing is reusable, every
    lens re-runs structurally, and a billed call could not change the
    outcome. An empty established delta -- a merge-only push, or a diff
    proved identical -- touches no file of the pull request (`changed`) and
    is judged without a call: no incoming change can affect any concern, so
    every eligible lens's settled result stands and the carry-forward does
    the carrying.

    A push that touched a file of the pull request needs at least one lens to
    run, because a reused result cannot have read the file as it is now
    (`_delta_uncovered`), and the review would end incomplete (issue #1475).
    With no readable patch there is nothing to judge from, so every eligible
    lens re-runs. When the judgment reuses every lens, the controller re-runs
    the first eligible one in plan order and its reason says so.

    A failed or refused judgment call falls back to re-running every
    eligible lens, with the failure named; a reuse is never silently
    invented, and never silently kept on a broken reply."""
    eligible_in_order = tuple(lens for lens in planned if lens in eligible)
    touched = frozenset(delta.resolution_paths)
    offered = tuple(
        (lens, library.concern(lens), _cites_delta(records, lens, touched))
        for lens in eligible_in_order
    )
    failure = ""
    pushed = touched & changed
    if delta.note:
        decided = fallback_decisions(
            eligible_in_order,
            "the delta could not be established; the review runs on the "
            "whole pull request and no lens is reused",
        )
    elif not eligible_in_order:
        # Nothing is reusable: no billed judgment call, every planned
        # lens re-runs structurally below.
        decided = ()
    elif pushed and not delta.range_diff:
        decided = fallback_decisions(
            eligible_in_order,
            "the push changed files of the pull request, but GitHub gave no "
            "patch to judge from",
        )
    elif not delta.range_diff:
        decided = tuple(
            LensDecision(
                lens,
                True,
                "the incremental diff is empty: the push changed no file of "
                "the pull request, so no incoming change could affect any "
                "lens's concern",
            )
            for (lens, _concern, _flagged) in offered
        )
    else:
        scrubber = Redactor(redactor.known_secrets, redactor.sources)
        lens_trace = trace.with_scrub(lambda text: scrubber(text).text)
        try:
            decided = _decision_call(
                event,
                offered,
                delta,
                pushed,
                lens_trace.wrap_model(model),
                spend,
                resolved,
                clock,
                deadline,
                fence_nonce,
                blocks,
            )
        except Exception as exc:  # noqa: BLE001 -- a failed decision re-runs every lens
            failure = f"{type(exc).__name__}: {scrubber(str(exc)).text}"
            decided = fallback_decisions(
                eligible_in_order,
                f"the coordinator's decision call failed ({failure}); every "
                "lens re-runs on the whole pull request",
            )
        if pushed and all(decision.reuse for decision in decided):
            decided = _one_re_run(decided, planned)
    by_lens = {decision.lens: decision for decision in decided}
    for lens in planned:
        by_lens.setdefault(
            lens,
            LensDecision(
                lens,
                False,
                _NO_PRIOR_RESULT_WHY,
                flagged=_cites_delta(records, lens, touched),
            ),
        )
    # The flag is the offer's, not the reply's: every decision for a lens
    # the turn flagged carries the flag, whatever the reply decided.
    flags = {name: flagged for name, _concern, flagged in offered}
    every = tuple(
        replace(by_lens[lens], flagged=flags[lens]) if lens in flags else by_lens[lens]
        for lens in planned
    )
    return every, failure


def _one_re_run(
    decided: tuple[LensDecision, ...], planned: Sequence[str]
) -> tuple[LensDecision, ...]:
    """The judgment's all-reuse answer with its first lens re-run, unless a
    planned lens it was not offered runs anyway."""
    if len(decided) < len(planned):
        return decided
    first = decided[0]
    chosen = replace(
        first,
        reuse=False,
        reason="the controller chose to re-run it: the decision reused every "
        "lens, and a file the push changed has to be read this round",
    )
    return (chosen, *decided[1:])


def _cites_delta(
    records: Sequence[RoundRecord], lens: str, touched: frozenset[str]
) -> bool:
    """Whether a lens's earlier findings cite files the incremental diff
    touches -- the highest-stakes reuse, flagged to the coordinator's
    decision turn and recorded with the decision (D83, round-1 review of
    #760). The signal is data for the judgment, never a rule: a flagged
    lens may still be reused, when the coordinator judges the delta's
    change to those files outside the findings' concern."""
    if not touched:
        return False
    for record in records:
        for position, line in enumerate(record.findings):
            if _prior_attribution(record, position, line) != lens:
                continue
            found = parse_prior_line(line)
            if found is None:
                continue
            path = _cited_path(found[1].location)
            if path is not None and path in touched:
                return True
    return False


_NO_PRIOR_RESULT_WHY = (
    "the earlier review did not run it, so there is no settled result "
    "at the delta base to reuse"
)


def _record_decisions(
    telemetry: Telemetry | None,
    decisions: Sequence[LensDecision],
    failure: str = "",
) -> None:
    """One telemetry event per lens decision (D83), so the reuse policy's
    judgments are readable next to the review cost events when it is
    tuned. Each event carries the whole disposition: the decision and
    its reason, whether the lens's earlier findings cite the delta's
    files, and -- recorded after the re-assessments composed (D73) --
    whether the reused lens was re-assessed and with what note. A
    decision call that failed records its error event first; every
    decision still lands."""
    if telemetry is None:
        return
    if failure:
        telemetry.record(
            DECISION_PHASE,
            "lens decision",
            {"decision": "rerun"},
            status=ERROR,
            error=failure,
        )
    for decision in decisions:
        fields: dict[str, str | int | float | bool | None] = {
            "lens": decision.lens,
            "decision": "reuse" if decision.reuse else "rerun",
            "reason": decision.reason,
            "cites_delta": decision.flagged,
        }
        if decision.reuse:
            fields["reassessed"] = decision.reassessed
            if decision.reassess_note:
                fields["reassess_note"] = decision.reassess_note
        telemetry.record(DECISION_PHASE, "lens decision", fields)


DECISION_PHASE = "delta review"


class DecisionCallRefused(Exception):
    """A decision call the review's own limits refused before it was
    sent. The caller falls back to re-running every lens, and the
    refusal's text is named in the draft."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)


def _decision_call(
    event: PrEvent,
    offered: Sequence[tuple[str, str | None, bool]],
    delta: DeltaScope,
    pushed: frozenset[str],
    traced_model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    blocks: Sequence[UntrustedBlock],
) -> tuple[LensDecision, ...]:
    """One bounded coordinator-decision call (D83): the incremental diff,
    the fresh evidence around the pull request (the conversation and CI
    blocks the lenses get -- the same data a reused lens's D73
    re-assessment would see) and the reuse-eligible lens names with
    their concern summaries in, one final reply out, validated against
    the offered names. No tools are offered; the call is reserved at its
    worst case against the review's shared spend (D68) and settled like
    any turn; a BYOK refusal halts the review's spend the way one in the
    lens loop does."""
    block = (
        UntrustedBlock("delta-diff", RepoText(capped(delta.shown(), DELTA_DIFF_CHARS)))
        if delta.range_diff
        else None
    )
    # The turn's own delta block is the guaranteed copy; a context block
    # the CLI built for the lenses would duplicate it.
    extra = tuple(block_ for block_ in blocks if block_.label != "delta-diff")
    if unshown := sorted(delta.patchless & pushed):
        names = "\n".join(unshown)
        extra = (
            UntrustedBlock(NO_PATCH_LABEL, RepoText(capped(names, DELTA_DIFF_CHARS))),
            *extra,
        )
    request = TurnRequest(
        decision_system(fence_nonce),
        (UserText(decision_turn(event, offered, block, extra, fence_nonce)),),
        (),
        None,
    )  # fmt: skip
    if clock.monotonic() >= deadline:
        # The wall check before the reservation (the carry-forward's own
        # rule, round-5 review of #748): a decision call that starts
        # after the lens loop's deadline must not reserve -- let alone
        # send -- a billable request; the fallback re-runs every lens.
        raise DecisionCallRefused(
            "the review's deadline passed before the lens decisions could be made"
        )
    reserved = _reserve_call(traced_model, request, spend, clock, deadline, fit=False)
    if not isinstance(reserved, _Reserved):
        raise DecisionCallRefused(reserved[1])
    worst = reserved.worst
    if clock.monotonic() >= deadline:
        # The reservation is released (D92): the call was never sent, so
        # nothing was held in flight and nothing was billed.
        spend.settle_failure(worst, None)
        report_call("decision", 0, 0.0, Decimal(0))
        raise DecisionCallRefused(
            "the review's deadline passed while the decision call "
            "reserved; the call was not sent"
        )
    started = clock.monotonic()
    try:
        reply = traced_model.turn(request)
    except KeyRefusedError as exc:
        # A refused key is a review error, not a spend (D92): the review's
        # spend halts with the fixed cause, and the decision fallback then
        # re-runs lenses on a halted spend -- every one NOT RUN -- so the
        # review renders and posts as the error the cause names.
        spend.fail_and_halt(worst, None, exc.review_error)
        report_call("decision", 0, clock.monotonic() - started, Decimal(0))
        raise
    except ByokRefusedError:
        spend.settle(worst, None)
        report_call("decision", 0, clock.monotonic() - started, worst)
        spend.halt()
        raise
    except TransportError:
        # A written request may still have been billed (D58 item 5,
        # restored by D92's fix round): the reservation is kept, and it
        # is a hold, not a bill (D93).
        spend.hold(worst)
        report_call("decision", 0, clock.monotonic() - started, Decimal(0), worst)
        raise
    except BoundaryError as exc:
        # The settle reads what the exception carries (D92's fix round):
        # a priced 200 the turn rejected settles at the parsed cost, a
        # served response with no usable usage keeps the reservation
        # (D43), and anything that never served a response releases at $0.
        reported = exc.reported_cost
        if reported is not None and valid_cost(reported):
            spend.settle(worst, reported)
            report_call("decision", 0, clock.monotonic() - started, reported)
        elif reported is not None:
            spend.settle(worst, None)
            report_call("decision", 0, clock.monotonic() - started, worst)
        else:
            spend.settle_failure(worst, None)
            report_call("decision", 0, clock.monotonic() - started, Decimal(0))
        raise
    spend.settle(worst, reply.cost_usd)
    report_call(
        "decision",
        0,
        clock.monotonic() - started,
        reply.cost_usd if valid_cost(reply.cost_usd) else worst,
    )
    if not isinstance(reply, FinalReply):
        raise ContractError("the decision reply was a tool call, and the turn has none")
    return parse_decision_reply(
        reply.text, [name for name, _concern, _flagged in offered]
    )


def _with_carryforward(
    review: AgenticReview,
    event: PrEvent,
    delta: DeltaScope,
    records: Sequence[RoundRecord],
    log_note: str,
    diff: str,
    trees: SourceTrees,
    changed: frozenset[str],
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    contract: str,
    trace: ReviewTrace,
    redactor: Redactor,
    pr_body: str = "",
    unpack: UnpackLimits = DEFAULT_UNPACK,
    optional: frozenset[str] = frozenset(),
) -> AgenticReview:
    """The delta review's carry-forward step (#702, D79): the earlier
    review's findings -- the round log's records at `delta_from`, read
    once before the lenses ran and shared with the decision call -- are
    carried forward through one bounded, tool-less call, then composed
    into the review's findings, verdict and draft.

    Every prior finding ends somewhere visible: re-anchored and verified
    in the findings set, resolved with its stated reason and its
    evidence, or carried as the record stored it -- in the draft's
    carried section and back into this review's round record, so the
    next review re-offers it. Nothing is silently dropped (D73): a line
    that does not parse travels as raw text, and a record whose finding
    lines did not fit the record cap is named as the omission it is. The
    resolution gate is `resolution_paths`, empty whenever the delta
    could not actually be established -- a resolution is then refused
    however the assessor proposed it. The turn carries the incremental
    diff when the delta is established -- the new material, never the
    whole pull request's diff re-sent (D68) -- and the full diff only on
    the fallback, where there is no established delta to highlight. A
    carry-forward call that fails -- a contract refusal, a transport
    error, a spent-out review -- falls back to carrying every prior
    finding as recorded, with the failure named; the composition itself
    never raises."""
    review = replace(review, delta_note=delta.note or delta.identical_note)
    delta_from = delta.delta_from
    prior, raw_lines = _prior_findings(records, optional)
    # Two reviews of one commit can each have left out the same findings,
    # so the largest count is what is known to be missing (issue #1425).
    omitted = max((record.findings_omitted for record in records), default=0)
    if not prior and not raw_lines and not omitted:
        # An unreadable log is not "no findings recorded" -- nothing is
        # known -- so only the read failure is named (round-1 m1).
        note = log_note or (
            f"no findings are recorded for the review at {delta_from[:12]}; "
            "nothing carried forward"
        )
        return replace(review, delta_note=_merge_note(review.delta_note, note))
    scrubber = Redactor(redactor.known_secrets, redactor.sources)
    lens_trace = trace.with_scrub(lambda text: scrubber(text).text)
    describes = any(isinstance(f.location, PullBody) for _id, f, _lens in prior)
    try:
        result = _carry_call(
            event,
            [(identifier, finding) for identifier, finding, _lens in prior],
            # The assessor's readable content: the incremental diff when
            # the delta is established, the whole pull request's diff
            # only on the fallback (D83). A file only the merged base
            # changed is in it when a prior finding cites that file, so a
            # fix that came in with the merge can still be named.
            delta.shown(
                {_cited_path(finding.location) for _id, finding, _lens in prior}
            )
            if not delta.note
            else diff,
            trees,
            changed,
            delta.resolution_paths,
            delta.gate_reason,
            delta.removed,
            spend,
            resolved,
            clock,
            deadline,
            fence_nonce,
            contract,
            lens_trace.wrap_model(model),
            unpack=unpack,
            pr_body=pr_body,
            description=(
                UntrustedBlock(
                    "pull-request-description", scrubber(pr_body, DESCRIPTION_CHARS)
                )
                if describes and pr_body.strip()
                else None
            ),
        )
    except Exception as exc:  # noqa: BLE001 -- a failed carry-forward keeps every prior finding
        result = CarryResult(
            (),
            tuple((identifier, finding) for identifier, finding, _lens in prior),
            (),
            (
                (
                    f"the carry-forward call failed ({type(exc).__name__}: "
                    f"{scrubber(str(exc)).text}); "
                    "every prior finding is carried as the earlier review "
                    "recorded it"
                ),
            ),
        )
    return _compose_carry(
        review,
        prior,
        followed_to_head(result, delta),
        delta_from,
        spend,
        raw_lines,
        omitted,
        log_note,
    )


def _prior_findings(
    records: Sequence[RoundRecord], optional: frozenset[str]
) -> tuple[list[tuple[str, Finding, str]], list[str]]:
    """The records' finding lines as the carry-forward's labeled priors,
    `(label, finding, lens)`, and the lines that do not parse.

    A comment can ask for another review of a reviewed commit (D1160), so
    two records can hold one finding. The same location, severity and text
    is one prior under one label (issue #1425): with two, fixing the defect
    would clear only the copy the reply named. A finding only one record
    holds is kept, whichever record that is.

    A finding about the description carries its stored quote as its evidence
    (issue #1426), unless the records hold different ones: words that are
    gone say nothing about the others."""
    lenses: dict[tuple[str, Severity, str], list[str]] = {}
    findings: dict[tuple[str, Severity, str], Finding] = {}
    quotes: dict[tuple[str, Severity, str], set[str]] = {}
    raw: dict[str, None] = {}
    for record in records:
        for position, line in enumerate(record.findings):
            found = parse_prior_line(line)
            if found is None:
                # Never dropped (D73): the raw line travels to the draft's
                # carried section and back into this review's record.
                raw.setdefault(line)
                continue
            finding = found[1]
            key = (str(finding.location), finding.severity, finding.finding)
            findings.setdefault(key, finding)
            if isinstance(finding.location, PullBody) and position < len(record.quotes):
                quotes.setdefault(key, set()).add(record.quotes[position])
            lenses.setdefault(key, []).append(
                _prior_attribution(record, position, line)
            )
    for key, held in quotes.items():
        known = held - {""}
        if len(known) == 1:
            findings[key] = replace(findings[key], evidence=known.pop())
    # The carry-forward labels the priors by position (P1, P2, ...), the
    # labels `prior_findings_block` renders and the reply's
    # `revises`/`withdrawn` entries resolve against; the record's own
    # stored id stays in the record, and the lens the line is attributed
    # to travels with it -- the per-lens re-assessment's (D73) input. When
    # no rule can pin the line, the attribution stays empty: a legacy
    # record's whole comma-joined lens list is never stored as if it were
    # one lens (round-2 review of #760, Nit 2).
    prior = [
        (f"P{number}", findings[key], _one_attribution(names, optional))
        for number, (key, names) in enumerate(lenses.items(), 1)
    ]
    return prior, list(raw)


def _one_attribution(names: Sequence[str], optional: frozenset[str]) -> str:
    """The one lens a prior finding is carried under: the first known one,
    except that an optional lens never displaces a required or an unknown
    one, which counts toward the verdict (`with_advisory`), and a floor-tier
    lens goes first, as in the record (`_recorded_lens`)."""
    known = [name for name in names if name]
    required = [name for name in known if name not in optional]
    if required:
        return next((name for name in required if name in FLOOR_TIER), required[0])
    return known[0] if len(known) == len(names) else ""


def _records_at(
    round_log: RoundLog | None,
    event: PrEvent,
    delta_from: str,
) -> tuple[tuple[RoundRecord, ...], str]:
    """The round log's records for this pull request at the delta base,
    and a controller note when the log itself could not be read --
    "nothing carried" over an unreadable log is a false statement, so
    the read failure is named instead. The records' finding lines are
    the caller's to walk: the same walk collects the parsed findings and
    the raw lines that do not parse, so neither is counted twice."""
    if round_log is None:
        return (), ""
    loaded = round_log.read()
    if loaded.file_unreadable:
        detail = (
            "the round log file could not be read, so no earlier findings "
            "could be carried"
        )
        if loaded.quarantined_to:
            detail += f"; it was moved aside to {loaded.quarantined_to}"
        return (), detail
    mine, _others = records_for(loaded.records, event.repo, event.pr_number)
    return tuple(record for record in mine if record.head_sha == delta_from), ""


class BoundedCallRefused(Exception):
    """A controller-level call the review's own limits refused before it
    was sent -- the wall clock, the call cap or the dollar reservation.
    The caller composes its own fail-closed fallback and names the
    refusal; the reservation, when one had committed, is already
    released."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)


def _reserved_turn(
    model: LensModel,
    request: TurnRequest,
    spend: Spend,
    clock: Clock,
    deadline: float,
    *,
    fit: bool,
    what: str,
    usage_lens: str,
) -> FinalReply:
    """`_reserved_model_turn` for a call that carries no tools: a tool
    call in the reply is a contract error."""
    reply = _reserved_model_turn(
        model,
        request,
        spend,
        clock,
        deadline,
        fit=fit,
        what=what,
        usage_lens=usage_lens,
    )
    if not isinstance(reply, FinalReply):
        raise ContractError(
            f"the {what}'s reply was a tool call, and the turn has none"
        )
    return reply


def _reserved_model_turn(
    model: LensModel,
    request: TurnRequest,
    spend: Spend,
    clock: Clock,
    deadline: float,
    *,
    fit: bool,
    what: str,
    usage_lens: str,
) -> ModelTurn:
    """One bounded controller-level call -- the carry-forward's, the
    merge call's -- sent and settled exactly as a lens turn is: the wall
    check before the reservation (round-5 review of #748), the
    worst-case reservation against the review's shared spend (D68), the
    settle paths D92's fix round settled, and the FinalReply contract
    check. Raises `BoundedCallRefused` when the review's own limits
    refused the call before it was sent; every other failure re-raises
    after its settle, so the caller's fallback can name what happened
    while the spend stays honest. Each settled call is reported to the
    eval run's usage sink under `usage_lens`, when one is installed, so
    the run's log carries the controller's calls beside the lenses'."""
    if clock.monotonic() >= deadline:
        raise BoundedCallRefused(
            f"the review's deadline passed before {what} could run"
        )
    reserved = _reserve_call(model, request, spend, clock, deadline, fit=fit)
    if not isinstance(reserved, _Reserved):
        raise BoundedCallRefused(reserved[1])
    worst = reserved.worst
    if clock.monotonic() >= deadline:
        # The reservation fits immediately and never consults the clock,
        # so the wall check is ours (round-5 review of #748): the lens
        # loop ended at the deadline, and a billable call sent after it
        # spends past the wall the review respects. The reservation is
        # released (D92): the call was never sent, so nothing was held
        # in flight and nothing was billed.
        spend.settle_failure(worst, None)
        report_call(usage_lens, 0, 0.0, Decimal(0))
        raise BoundedCallRefused(
            f"the review's deadline passed while {what} reserved; the call was not sent"
        )
    started = clock.monotonic()
    try:
        reply = model.turn(request)
    except KeyRefusedError as exc:
        # A refused key is a review error, not a spend (D92): the review's
        # spend halts with the fixed cause; the caller's fallback composes
        # its own default, and the finalized review carries the cause as
        # its review error.
        spend.fail_and_halt(worst, None, exc.review_error)
        report_call(usage_lens, 0, clock.monotonic() - started, Decimal(0))
        raise
    except ByokRefusedError:
        spend.settle(worst, None)
        report_call(usage_lens, 0, clock.monotonic() - started, worst)
        spend.halt()
        raise
    except TransportError:
        # A written request may still have been billed (D58 item 5,
        # restored by D92's fix round): the reservation is kept, and it
        # is a hold, not a bill (D93).
        spend.hold(worst)
        report_call(usage_lens, 0, clock.monotonic() - started, Decimal(0), worst)
        raise
    except BoundaryError as exc:
        # The settle reads what the exception carries (D92's fix round):
        # a priced 200 the turn rejected settles at the parsed cost, a
        # served response with no usable usage keeps the reservation
        # (D43), and anything that never served a response releases at $0.
        reported = exc.reported_cost
        if reported is not None and valid_cost(reported):
            spend.settle(worst, reported)
            report_call(usage_lens, 0, clock.monotonic() - started, reported)
        elif reported is not None:
            spend.settle(worst, None)
            report_call(usage_lens, 0, clock.monotonic() - started, worst)
        else:
            spend.settle_failure(worst, None)
            report_call(usage_lens, 0, clock.monotonic() - started, Decimal(0))
        raise
    spend.settle(worst, reply.cost_usd)
    report_call(
        usage_lens,
        0,
        clock.monotonic() - started,
        reply.cost_usd if valid_cost(reply.cost_usd) else worst,
    )
    return reply


def _carry_call(
    event: PrEvent,
    prior: Sequence[tuple[str, Finding]],
    payload: str,
    trees: SourceTrees,
    changed: frozenset[str],
    resolution_paths: frozenset[str],
    gate_reason: str,
    range_removed: Mapping[str, tuple[tuple[int, str], ...]],
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    contract: str,
    traced_model: LensModel,
    unpack: UnpackLimits = DEFAULT_UNPACK,
    pr_body: str = "",
    description: UntrustedBlock | None = None,
) -> CarryResult:
    """One bounded carry-forward call (#702): the prior findings and the
    incremental diff in, one final reply out, quote-checked through the
    re-assessment judge against the head files. No tools are offered; the
    call is reserved at its worst case against the review's shared spend
    (D68) and settled like any turn; a BYOK refusal halts the review's
    spend the way one in the loop does. The resolution gate is the
    caller's: `resolution_paths` when the delta is established, empty
    when it is not. `payload` is the incremental diff when the delta is
    established -- the RANGE's own per-file patches (`delta_from..head`,
    which the pull request's net diff cannot show: a delta commit
    deleting PR-added code is invisible where the line exists at neither
    end), never the whole pull request's diff re-sent (D68, D83) -- and
    the full diff only on the fallback, where no delta was established.
    The removed-line evidence the reply's proposals quote is checked
    against that range's pool, span-bounded to the finding's citation
    (round-2 review of #748, Major A, a2). `pr_body` is the pull request's
    description, what a finding about it is checked against, and
    `description` the same text as the assessor is shown it (issue
    #1426)."""
    # The assessor's readable content and the judge's quote sources are
    # the payload: a re-statement quoting the payload's added lines
    # verifies against the head tree (they are head content), and its
    # removed runs are the range's deletions.
    sources = trees.sources(payload, changed, unpack)
    checked_prior = [
        CheckedFinding(finding, QuoteSource.HEAD) for _id, finding in prior
    ]
    delta_block = (
        UntrustedBlock("delta-diff", RepoText(capped(payload, DELTA_DIFF_CHARS)))
        if payload
        else None
    )
    request = TurnRequest(
        carry_system(contract, fence_nonce),
        (
            UserText(
                carry_turn(
                    event, prior_findings_block(checked_prior), delta_block, fence_nonce, description
                )
            ),
        ),
        (),
        None,
    )  # fmt: skip
    try:
        reply = _reserved_turn(
            traced_model,
            request,
            spend,
            clock,
            deadline,
            fit=False,
            what="the carry-forward",
            usage_lens="carry",
        )
    except BoundedCallRefused as exc:
        raise CarryCallRefused(str(exc)) from None
    parsed = parse_carry_reply(reply.text)
    checked, revises = judged_carry(
        parsed, prior, sources, trees.head, resolved.quote_tolerance, pr_body, unpack
    )
    result = apply_carry(
        prior,
        checked,
        revises,
        parsed.withdrawn,
        resolution_paths,
        range_removed,
        gate_reason,
        resolved.quote_tolerance,
        pr_body,
    )
    if parsed.dropped:
        # The parser's dropped entries are named where the draft reads
        # them (round-5 review of #748): a restatement the parser
        # refused -- an unknown severity, say -- leaves the prior
        # finding standing (it falls to the unanchored carries), and the
        # drop's reason travels with the rest of the carry-forward's
        # notes instead of vanishing with the reply (D54's
        # dropped-finding rule).
        result = replace(
            result,
            notes=(*result.notes, *parsed.dropped),
            dropped=parsed.dropped,
        )
    return result


class CarryCallRefused(Exception):
    """A carry-forward call the review's own limits refused before it was
    sent. The caller falls back to carrying every prior finding as
    recorded, and the refusal's text is named in the draft."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)


def _compose_carry(
    review: AgenticReview,
    prior: Sequence[tuple[str, Finding, str]],
    result: CarryResult,
    delta_from: str,
    spend: Spend,
    raw_lines: Sequence[str],
    omitted: int,
    log_note: str,
) -> AgenticReview:
    """The delta review with the carry-forward composed in: the carried
    findings join the minted ones (deduplicated -- a carried copy kept
    over a new duplicate, and one carried copy over a second record's
    restatement of the same finding), the verdict is recomputed over the
    combined set WITH the carried-but-unre-anchored priors counted as
    verdict-setting -- a prior Blocker that fails to re-anchor can never
    become an approval -- and the carry's buckets, raw lines and notes
    land on the review for the draft and the round record."""
    lens_labels = {identifier: lens for identifier, _finding, lens in prior}
    # The candidates in composition order -- the carried restatements
    # first, then this review's own findings -- so the dedupe's
    # first-incumbent-wins tie keeps a carried copy over a new duplicate
    # (round-5 review of #748), and one cluster pass dedupes carried
    # copies, this review's findings and the duplicates between them
    # exactly as `synthesize` dedupes across lenses (issue #822).
    candidates = [
        MintedFinding(
            identifier,
            lens_labels.get(identifier, ""),
            checked.finding,
            True,
            "" if checked.source is None else checked.source.value,
            "",
            checked.drift,
            True,
        )
        for identifier, checked in result.carried
    ]
    candidates.extend(review.findings)
    # What the merge call recorded against a finding that a carried copy
    # now stands for follows it (issue #1424).
    deduped, merge = dedupe_merged(candidates, review.merge)
    combined = rank(deduped)
    notes = list(result.notes)
    if raw_lines:
        notes.append(
            f"{len(raw_lines)} finding line(s) at {delta_from[:12]} could not "
            "be parsed and are carried as the record's raw text"
        )
    if omitted:
        notes.append(
            f"{omitted} verified finding(s) from the review at "
            f"{delta_from[:12]} were not stored in that round's record (its "
            f"{RECORD_CHARS}-character cap), so they cannot be carried; the "
            "record names the omission"
        )
    if log_note:
        notes.append(log_note)
    note = "; ".join(notes)
    return replace(
        review,
        findings=combined,
        merge=merge,
        verdict=decide(
            combined,
            carried_setting=tuple(
                finding.severity
                for _identifier, finding in result.unanchored
                if finding.sets_verdict
            ),
        ),
        carried_unverified=tuple(
            (identifier, finding, lens_labels.get(identifier, ""))
            for identifier, finding in result.unanchored
        ),
        carried_raw=tuple(raw_lines),
        carried_omitted=omitted,
        carried_dropped=result.dropped,
        resolved=result.resolved,
        delta_note=_merge_note(review.delta_note, note),
        model_calls=spend.calls,
        committed_usd=str(spend.committed_usd),
        billed_usd=str(spend.billed_usd()),
        held_usd=str(spend.held_usd),
        # The carry call settles after `synthesize` captured the overruns,
        # so the tripwire line is refreshed here with it (round-3 review
        # of #757) -- an overrun on a post-synthesis settle is counted in
        # committed spend and must reach the draft's cost line too.
        settle_overruns=tuple(spend.overruns),
    )


def _merge_head(
    review: AgenticReview, trees: SourceTrees, diff: str, unpack: UnpackLimits
) -> Mapping[str, Sequence[str]] | None:
    """The head files the merge call's findings cite at a line range, read
    from the head tree the quote gate already read, so the call judges a
    claim against the code and not only its quoted line. None when no
    finding cites a line, or the tree cannot be read: the call then runs
    on the findings alone, as it did before, and nothing fails."""
    paths = {
        f.finding.location.path
        for f in review.findings
        if isinstance(f.finding.location, LineRange)
    }
    if not paths or not trees.head:
        return None
    try:
        sources = trees.sources(diff, paths, unpack)
    except Exception:  # noqa: BLE001 -- excerpts are an extra, never a reason to fail
        return None
    return None if sources.unreadable else sources.head


def _reconciled_or_repaired(
    text: str,
    findings: Sequence[MintedFinding],
    first_turn: UserText,
    system: str,
    model: LensModel,
    spend: Spend,
    clock: Clock,
    deadline: float,
    scrubber: Redactor,
) -> tuple[tuple[MintedFinding, ...], MergeResult] | str:
    """The merge reply reconciled, or a string saying why it could not be.
    A reply the contract refuses earns one repair turn, as a lens's does:
    the model's own reply goes back with what was refused, so prose or
    half a JSON object does not fail the whole review closed."""
    try:
        return reconcile(parse_merge_reply(text), findings)
    except ContractError as first_exc:
        refused = scrubber(str(first_exc)).text
        unreconciled = f"the merge reply did not reconcile ({refused})"
        try:
            repaired = _reserved_turn(
                model,
                TurnRequest(
                    system,
                    (
                        first_turn,
                        AssistantText(text),
                        UserText(
                            f"Your reply was refused: {refused}. Send the "
                            "corrected reply now, as one JSON object with "
                            "the keys clusters and dispositions and "
                            "nothing else."
                        ),
                    ),
                    (),
                    None,
                ),
                spend,
                clock,
                deadline,
                fit=False,
                what="the merge repair call",
                usage_lens="merge",
            )
            return reconcile(parse_merge_reply(repaired.text), findings)
        except (KeyRefusedError, ByokRefusedError, BoundedCallRefused) as exc:
            return (
                f"{unreconciled}; the repair was refused "
                f"({scrubber(str(exc)).text}); the findings stand unmerged"
            )
        except ContractError as exc:
            return f"{unreconciled}; the repair also failed ({scrubber(str(exc)).text}); the findings stand unmerged"
        except Exception as exc:  # noqa: BLE001 -- a failed repair leaves the findings standing
            return f"{unreconciled}; its repair failed ({type(exc).__name__}: {scrubber(str(exc)).text}); the findings stand unmerged"


def _with_merge(
    review: AgenticReview,
    event: PrEvent,
    blocks: Sequence[UntrustedBlock],
    round_log: RoundLog | None,
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    trace: ReviewTrace,
    redactor: Redactor,
    head: Mapping[str, Sequence[str]] | None = None,
    head_tree: bytes | None = None,
    tool_turns: int = 0,
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> AgenticReview:
    """The per-review merge/verify call (the plan's step 7, issues #822
    and #823), composed after the lenses settle and before the delta
    review's carry-forward: one bounded call (with the read-only
    head-tree tools of `verify_tools` when `tool_turns` allows, and the
    tool-less call as the fallback) over the deduped findings, the review's own context blocks and the prior
    rounds' recorded findings, whose dispositions the controller
    reconciles against the findings it holds (`synthesis.reconcile`).

    A review with no minted findings runs no merge call: there is
    nothing to merge, verify or reconcile, and its draft is exactly what
    the mechanical synthesis wrote. A call the review's limits refuse,
    one that fails, or a reply the contract refuses even after one
    repair turn leaves the
    findings unmerged and fails the review closed -- `coverage_complete`
    False, REVIEW INCOMPLETE, the cause named -- never a silent pass."""
    findings = review.findings
    if not findings:
        return review
    scrubber = Redactor(
        redactor.known_secrets, redactor.sources, (*redactor.flagged, *review.flagged)
    )
    lens_trace = trace.with_scrub(lambda text: scrubber(text).text)
    first_turn = UserText(
        merge_first_turn(
            event,
            findings,
            head,
            _priors_block(round_log, event),
            blocks,
            fence_nonce,
        )
    )
    reply: FinalReply | None = None
    tools_fault = ""
    tree = HeadTree(head_tree, unpack) if head_tree and tool_turns > 0 else None
    fallback = TurnRequest(merge_system(fence_nonce), (first_turn,), (), None)

    def described(exc: Exception) -> str:
        return f"{type(exc).__name__}: {scrubber(str(exc)).text}"

    def not_applied(detail: str) -> AgenticReview:
        if tools_fault:
            first = " (its tools had failed first: "
            # The draft cuts the whole note to one quoted span. Each fault
            # gets half the room, and what the other one leaves.
            room = QUOTED_CHARS - len(_NOT_APPLIED) - len(first) - 1
            detail = _clipped(detail, max(room // 2, room - len(tools_fault)))
            detail += f"{first}{_clipped(tools_fault, room - len(detail))})"
        return _merge_not_applied(review, spend, detail)

    try:
        if tree is not None and tree.available:
            reply = _merge_tool_loop(
                first_turn,
                fallback,
                tree,
                tool_turns,
                lens_trace.wrap_model(model),
                spend,
                clock,
                deadline,
                fence_nonce,
            )
    except (KeyRefusedError, ByokRefusedError) as exc:
        # The lenses ran before the refusal, so their findings stand and
        # the review is partial, not absent (D92, issue #1453). The spend
        # has halted: the tool-less call would only be refused again.
        return not_applied(described(exc))
    except Exception as exc:  # noqa: BLE001 -- the tool-less call is the fallback
        tools_fault = described(exc)
    if reply is None:
        # The tool-less call: the merge as it was before the tools, and
        # the fallback when the tool loop could not produce a reply.
        try:
            reply = _reserved_turn(
                lens_trace.wrap_model(model),
                fallback,
                spend,
                clock,
                deadline,
                fit=False,
                what="the merge call",
                usage_lens="merge",
            )
        except BoundedCallRefused as exc:
            return not_applied(str(exc))
        except Exception as exc:  # noqa: BLE001 -- a failed merge leaves the findings standing
            return not_applied(described(exc))
    outcome = _reconciled_or_repaired(
        reply.text,
        findings,
        first_turn,
        fallback.system,
        lens_trace.wrap_model(model),
        spend,
        clock,
        deadline,
        scrubber,
    )
    if isinstance(outcome, str):
        return not_applied(outcome)
    kept, result = outcome
    note = _merge_section_note(result)
    if tools_fault:
        # The draft renders an applied note as prose, and the fault can hold
        # the provider's words (its `finish_reason`, say). Unquoted, a line
        # of it could pass for a heading the post reads findings under.
        note += " -- without its tools, which failed: " + quote_untrusted(
            tools_fault, QUOTED_CHARS, scrub=str
        )
    return replace(
        review,
        findings=rank(kept),
        merge=replace(result, note=note),
        model_calls=spend.calls,
        committed_usd=str(spend.committed_usd),
        billed_usd=str(spend.billed_usd()),
        held_usd=str(spend.held_usd),
        settle_overruns=tuple(spend.overruns),
    )


def _merge_tool_loop(
    first_turn: UserText,
    fallback: TurnRequest,
    tree: HeadTree,
    tool_turns: int,
    model: LensModel,
    spend: Spend,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
) -> FinalReply | None:
    """The merge/verify call with the read-only head-tree tools: up to
    `tool_turns` tool turns, each executed by the controller against the
    head tarball (`verify_tools.HeadTree`) and fed back fenced, then a
    final turn with a closing nudge. Every turn is reserved and settled
    like the tool-less call (`_reserved_model_turn`).

    Returns the final reply, or None when the loop could not produce one
    -- a tool call past the budget, or no room for another turn. A call or
    a tool that fails raises. `_with_merge` answers both with the
    tool-less call, so the tools can only add checks, never fail a review
    that would have merged without them. The loop starts or continues a
    turn only while the review's budgets still hold that turn AND the
    fallback call: a call and its worst-case dollars beyond the turn's own, and
    `MERGE_FALLBACK_SECONDS` of wall (`_merge_room`), so the fallback is
    never starved by the loop it falls back from. A key refusal raises
    too, and `_with_merge` ends the merge there: the review's spend has
    halted, and the fallback would only be refused again."""
    messages: list[Message] = [first_turn]
    schemas = verify_schemas()
    for used in range(tool_turns + 1):
        if used == tool_turns:
            messages.append(
                UserText(
                    "The tool budget is spent. Reply now with the one JSON "
                    "object, from what you have read; do not call a tool."
                )
            )
        request = TurnRequest(
            merge_system(fence_nonce, tools=True), tuple(messages), schemas, None
        )
        if not _merge_room(model, request, fallback, spend, clock, deadline):
            return None
        reply = _reserved_model_turn(
            model,
            request,
            spend,
            clock,
            deadline,
            fit=False,
            what="the merge call",
            usage_lens="merge",
        )
        if isinstance(reply, FinalReply):
            return reply
        if used == tool_turns or not isinstance(reply, ToolCalls) or not reply.calls:
            return None
        messages.append(AssistantCalls(reply.calls, reply.reasoning_details))
        results = tuple(
            fence(
                UntrustedBlock("tool-result", RepoText(tree.execute(call))),
                fence_nonce,
            )
            for call in reply.calls
        )
        messages.append(ToolResults(results))
    return None


def _merge_room(
    model: LensModel,
    request: TurnRequest,
    fallback: TurnRequest,
    spend: Spend,
    clock: Clock,
    deadline: float,
) -> bool:
    """Whether the review's budgets hold `request` and, after it, the
    tool-less `fallback`: two more counted calls, both worst cases in
    the dollars left, and `MERGE_FALLBACK_SECONDS` of wall. False when
    any is short or the estimate cannot be made; the caller then makes
    the fallback call alone, which fits by this same test."""
    if clock.monotonic() + MERGE_FALLBACK_SECONDS >= deadline:
        return False
    if spend.counted_calls + 2 > spend.limits.max_calls:
        return False
    try:
        needed = model.worst_case_usd(request) + model.worst_case_usd(fallback)
    except Exception:  # noqa: BLE001 -- no estimate, no tool turn
        return False
    return spend.left() >= needed


_NOT_APPLIED = "the merge call was not applied: "


def _merge_not_applied(
    review: AgenticReview, spend: Spend, detail: str
) -> AgenticReview:
    """The review with the merge call not applied: the findings stand
    unmerged, the spend the call's attempt settled (a hold for a written
    request, $0 for a refused one) is read back like any post-synthesis
    settle, and the review fails closed with the cause named."""
    return replace(
        review,
        merge=MergeResult(False, note=f"{_NOT_APPLIED}{detail}"),
        model_calls=spend.calls,
        committed_usd=str(spend.committed_usd),
        billed_usd=str(spend.billed_usd()),
        held_usd=str(spend.held_usd),
        settle_overruns=tuple(spend.overruns),
    )


def _merge_section_note(result: MergeResult) -> str:
    """The applied merge's one-line note, for the draft's section: what
    the call did, or that it kept everything, plus what the reply
    proposed that the controller dropped -- a second mention of a
    finding, or a cluster with a member in another file (issue #1011,
    D1210)."""
    if not result.clusters and not result.proposals and not result.ignored:
        return "the merge call kept every finding as the controller holds it"
    parts = []
    if result.clusters:
        parts.append(f"{result.clusters} cluster{_plural(result.clusters)} merged")
    if result.downgrades:
        parts.append(
            f"{result.downgrades} downgrade{_plural(result.downgrades)} proposed"
        )
    if result.drops:
        parts.append(f"{result.drops} drop{_plural(result.drops)} proposed")
    text = (
        "the merge call: " + ", ".join(parts)
        if parts
        else "the merge call kept every finding as the controller holds it"
    )
    if result.ignored:
        text += " -- ignored: " + "; ".join(result.ignored)
    return text


def _plural(n: int) -> str:
    return "" if n == 1 else "s"


def _priors_block(round_log: RoundLog | None, event: PrEvent) -> UntrustedBlock | None:
    """The pull request's prior rounds' recorded findings, as one fenced
    block the merge call checks disputes and repeat findings against.
    When they do not all fit, the newest rounds are kept whole and the
    block says how many older ones it left out (issue #1509): the last
    round is the one the author has just answered. An unreadable log or a pull request with no records carries no
    block: the call then judges against the conversation alone, and no
    prior round is claimed that the log cannot show."""
    if round_log is None:
        return None
    loaded = round_log.read()
    if loaded.file_unreadable:
        return None
    mine, _others = records_for(loaded.records, event.repo, event.pr_number)
    if not mine:
        return None
    rounds = [
        "\n".join(
            (
                f"round at {record.head_sha[:12]}: {record.event}",
                *(f"  {line}" for line in record.findings),
            )
        )
        for record in mine
    ]
    text = "\n".join(rounds)
    if len(text) > MERGE_PRIORS_CHARS:
        # As few rounds left out as fit beside the note that counts them. A
        # newest round that does not fit alone is cut.
        note = ""
        for left_out in range(1, len(rounds)):
            note = _rounds_left_out(left_out)
            text = "\n".join(rounds[left_out:])
            if len(note) + len(text) <= MERGE_PRIORS_CHARS:
                break
        text = note + capped(text, MERGE_PRIORS_CHARS - len(note))
    return UntrustedBlock("prior-rounds", RepoText(text))


def _rounds_left_out(count: int) -> str:
    return f"({count} older round{_plural(count)} left out of this block for room)\n"


def _grounding_slow(
    grounding: GroundingOutcome | None,
) -> tuple[tuple[str, ...] | None, tuple[str, ...], tuple[str, ...]]:
    """The round record's slow-command fields (D1244), by `command_key` of
    each declared command as the plan parsed it (a scoped run's result
    carries the rewritten line; the plan's own command is the stable
    identity): the commands the per-command bound killed or the review
    skipped for being slow, the skipped subset, and the commands that
    ran to an exit or that CI backed. None when no pass outcome was kept,
    the pass itself failed, the background runner ended before the pass
    ran (the kept outcome is the preflight's fallback), or its results do
    not line up with its plan: such a round says nothing about any
    command's pace."""
    if grounding is None or grounding.failure:
        return None, (), ()
    if len(grounding.plan.commands) != len(grounding.results) or any(
        result.note == GROUNDING_RUNNER_ENDED for result in grounding.results
    ):
        # A runner that ended before the pass ran leaves the preflight's
        # fallback: its skipped and CI-backed results are display, not a
        # pass, so the round neither advances a skip count nor ends a
        # streak (round-1 review of #1244).
        return None, (), ()
    pairs = zip(grounding.plan.commands, grounding.results, strict=True)
    slow: list[str] = []
    skipped: list[str] = []
    ran: list[str] = []
    for command, result in pairs:
        key = command_key(command)
        if result.note == TIMED_OUT_NOTE:
            slow.append(key)
        elif result.note.startswith(SKIPPED_SLOW_LEAD):
            slow.append(key)
            skipped.append(key)
        elif result.ran or result.via:
            ran.append(key)
    return (
        tuple(dict.fromkeys(slow)),
        tuple(dict.fromkeys(skipped)),
        tuple(dict.fromkeys(ran)),
    )


def _reassess_reused_lens(
    event: PrEvent,
    decision: LensDecision,
    findings: list[MintedFinding],
    library: LensLibrary,
    ledger: AttemptLedger,
    evidence_digest: str | None,
    prior_digest: str,
    blocks: Sequence[UntrustedBlock],
    trees: SourceTrees,
    diff: str,
    changed: frozenset[str],
    traced_model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    contract: str,
    scrub: Callable[[str], str],
    order: int,
    pr_body: str = "",
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> tuple[LensDecision, list[tuple[int, MintedFinding]], list[MintedFinding]]:
    """One reused lens's D73 re-assessment (round-1 review of #760,
    Major B): the trigger check against the digests, the bounded call on
    the delta review's own `#reassess-delta` ledger key, and the
    composition -- the reply's revisions swapped into the review's
    findings in place (returned as `(index, minted)` swaps), its
    additions returned to append, its annotations carried on the
    decision. The composition's input is the `findings` list the caller
    is building, not the review object (round-2 review of #760, Nit 1).
    A reused lens with no attributed, verified standing
    finding, no body in the bundle, or a review that gathered no
    snapshot is left exactly as the carry-forward left it."""
    carried = [f for f in findings if f.carried and f.lens == decision.lens]
    body = library.body(decision.lens)
    if not carried or body is None or evidence_digest is None:
        return decision, [], []
    key = LensKey(
        event.repo,
        event.pr_number,
        event.head_sha,
        f"{decision.lens}{REASSESS_SUFFIX}-delta",
        body_digest(body),
    )
    settled = AttemptOutcome(
        Attestation.ATTESTED,
        frozenset(),
        findings=tuple(CheckedFinding(f.finding, QuoteSource.HEAD) for f in carried),
        turns=0,
    )
    recorded = ledger.attempts(key)
    stored = ledger.evidence_digest(key) if recorded else (prior_digest or None)
    effective, withdrawn, note = effective_outcome(settled, recorded)
    reassessed = bool(recorded)
    if stored is not None and stored == evidence_digest:
        pass
    elif spend.halted or clock.monotonic() >= deadline:
        why = (
            "the review's spend was halted"
            if spend.halted
            else "the review's wall clock had passed"
        )
        note = f"the re-assessment was not run: {why}"
    else:
        number = len(recorded) + 1
        ledger.start(key, number)
        try:
            outcome = _reassess_call(
                event,
                decision.lens,
                body,
                contract,
                fence_nonce,
                blocks,
                [CheckedFinding(f.finding, QuoteSource.HEAD) for f in carried],
                trees,
                diff,
                changed,
                traced_model,
                spend,
                resolved,
                clock,
                deadline,
                pr_body=pr_body,
                unpack=unpack,
            )
        except Exception as exc:  # noqa: BLE001 -- a supplementary call's failure must not fail the review
            outcome = AttemptOutcome(
                Attestation.UNACKNOWLEDGED,
                frozenset({Cause.MODEL_ERROR}),
                detail=str(exc),
            )
        ledger.finish(
            key,
            number,
            outcome,
            scrub=scrub,
            evidence_digest=(
                evidence_digest if outcome.attestation is Attestation.ATTESTED else None
            ),
        )
        effective, withdrawn, note = effective_outcome(settled, ledger.attempts(key))
        reassessed = True
    # `settled` is built from carried findings and drops nothing itself, so
    # every entry here is the re-assessment's own.
    dropped = effective.dropped
    if dropped:
        note = f"{note}; " + "; ".join(dropped) if note else "; ".join(dropped)
    settled_keys = {_finding_key(checked.finding) for checked in settled.findings}
    replacement_keys = {
        _finding_key(w.replacement.finding)
        for w in withdrawn
        if w.replaced and w.replacement is not None
    }
    swaps: list[tuple[int, MintedFinding]] = []
    for w in withdrawn:
        if not (w.replaced and w.replacement is not None):
            continue
        prior_key = _finding_key(w.finding)
        for index, minted in enumerate(findings):
            if minted.carried and _finding_key(minted.finding) == prior_key:
                swaps.append(
                    (
                        index,
                        replace(
                            minted,
                            finding=w.replacement.finding,
                            source=(
                                ""
                                if w.replacement.source is None
                                else w.replacement.source.value
                            ),
                            drift=w.replacement.drift,
                        ),
                    )
                )
                break
    added = 0
    additions: list[MintedFinding] = []
    for checked in effective.findings:
        finding_key = _finding_key(checked.finding)
        if finding_key in settled_keys or finding_key in replacement_keys:
            continue
        added += 1
        additions.append(
            MintedFinding(
                f"R{order}-F{added}",
                decision.lens,
                checked.finding,
                checked.verified,
                "" if checked.source is None else checked.source.value,
                checked.problem,
                checked.drift,
            )
        )
    return (
        replace(
            decision,
            reassessed=reassessed,
            reassess_note=note,
            withdrawn=withdrawn,
            gained_findings=bool(additions),
            dropped=dropped,
        ),
        swaps,
        additions,
    )


def _with_reused_reassessment(
    review: AgenticReview,
    event: PrEvent,
    decisions: tuple[LensDecision, ...],
    library: LensLibrary,
    ledger: AttemptLedger,
    evidence_digest: str | None,
    prior_digest: str,
    blocks: Sequence[UntrustedBlock],
    trees: SourceTrees,
    diff: str,
    changed: frozenset[str],
    model: LensModel,
    spend: Spend,
    resolved: Limits,
    clock: Clock,
    deadline: float,
    fence_nonce: str,
    contract: str,
    trace: ReviewTrace,
    redactor: Redactor,
    pr_body: str = "",
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> tuple[AgenticReview, tuple[LensDecision, ...]]:
    """The reused lenses' D73 re-assessment (round-1 review of #760,
    Major B). Brandon's D73 is binding on the delta-reuse path exactly as
    on the ledger-reuse path: a reused result keeps its findings, and
    when newer CI evidence or comments exist the lens re-assesses and
    adds, revises or follows up. A reused lens has no ledger entry at
    this head -- the ledger is keyed by head SHA and the earlier head's
    run directory is gone -- so its settled result is the round record's,
    and the mechanism is made reachable rather than reinvented: the same
    bounded, tool-less `_reassess_call` runs, its attempts recorded on
    the delta review's own `#reassess-delta` ledger key at this head
    (distinct from the ledger-reuse path's key, whose composition inputs
    are a settled outcome rather than record lines), composed by the same
    `effective_outcome`.

    The trigger is D73's own digest rule: the record stores the digest
    the earlier review settled under (`RoundRecord.evidence_digest`), and
    this review's snapshot digest is compared against it -- a moved or
    absent digest is newer evidence or evidence that cannot be shown to
    be current, and every reused lens whose findings stand earns its one
    bounded call. A reused lens with no attributed, verified standing
    finding earns none (nothing to re-assess -- the same rule that
    spares an unattested settled result a call), and so does a review
    that gathered no snapshot: D73's check is not wired there, and the
    carry-forward's disposition of every prior finding against the
    incremental diff is the re-assessment that ran.

    The priors are the lens's carried findings -- the carry-forward's
    re-anchored, quote-verified versions of what the record stored; only
    verified priors take part (D73's rule), and the carried-but-
    unanchored ones stand untouched beside them. The reply's additions
    join the review's findings (quote-verified at this head by the
    re-assessment judge, minted `R<n>-F<m>` under the reused lens's
    name), its revisions replace the carried findings they name -- never
    lowering a Blocker's or a Major's severity: annotation-only, the D73
    rule -- its withdrawals are annotations that remove nothing, and a
    reply the contract refused keeps every prior finding and is named.
    The composition lands on the decision (`reassessed`, the note, the
    withdrawals), so it travels the same four surfaces every decision
    travels, and the verdict is recomputed over the composed set."""
    reused = [decision for decision in decisions if decision.reuse]
    if not reused:
        return review, decisions
    scrubber = Redactor(redactor.known_secrets, redactor.sources)

    def scrub(text: str) -> str:
        return scrubber(text).text

    lens_trace = trace.with_scrub(scrub)
    findings = list(review.findings)
    new_decisions: list[LensDecision] = []
    swaps: list[tuple[int, MintedFinding]] = []
    additions: list[MintedFinding] = []
    reassessed_count = 0
    for decision in decisions:
        if not decision.reuse:
            new_decisions.append(decision)
            continue
        reassessed_count += 1
        outcome = _reassess_reused_lens(
            event,
            decision,
            findings,
            library,
            ledger,
            evidence_digest,
            prior_digest,
            blocks,
            trees,
            diff,
            changed,
            lens_trace.wrap_model(model),
            spend,
            resolved,
            clock,
            deadline,
            fence_nonce,
            contract,
            scrub,
            reassessed_count,
            pr_body,
            unpack=unpack,
        )
        new_decision, lens_swaps, lens_additions = outcome
        swaps.extend(lens_swaps)
        additions.extend(lens_additions)
        new_decisions.append(new_decision)
    for index, minted in swaps:
        findings[index] = minted
    findings.extend(additions)
    ranked = rank(tuple(findings))
    return (
        replace(
            review,
            findings=ranked,
            verdict=decide(
                ranked,
                carried_setting=tuple(
                    finding.severity
                    for _identifier, finding, _lens in review.carried_unverified
                    if finding.sets_verdict
                ),
            ),
            model_calls=spend.calls,
            committed_usd=str(spend.committed_usd),
            billed_usd=str(spend.billed_usd()),
            held_usd=str(spend.held_usd),
            # The re-assessment call settles after `synthesize` captured
            # the overruns, so the tripwire line is refreshed here with it
            # (round-3 review of #757), the way the totals are.
            settle_overruns=tuple(spend.overruns),
        ),
        tuple(new_decisions),
    )


def _merge_note(seeded: str, note: str) -> str:
    """Two controller notes about the delta review in one line, seeded
    first (the CLI's fallback note), the carry-forward's after."""
    if not seeded:
        return note
    return f"{seeded}; {note}" if note else seeded


def _scope_digest(scope: frozenset[str], resume: Sequence[tuple[str, int]] = ()) -> str:
    """The scope's short digest, the suffix that makes a lens ledger
    entry scope-specific (round-5 review of #748). A continuation that
    reads on from recorded offsets (D1130) is a different entry from
    one over the same files from their start, so the offsets join the
    digest; with none, the digest is what it was."""
    text = "\n".join(sorted(scope))
    if resume:
        text += "\n\0" + "\n".join(
            f"{offset}:{path}" for path, offset in sorted(resume)
        )
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _attempts(
    bridge: Bridge,
    job: LensJob,
    model: LensModel,
    spend: Spend,
    clock: Clock,
    ledger: AttemptLedger,
    key: LensKey,
    limits: Limits,
    review_deadline: float,
    review_started: float,
    session: _Session,
    scrub: Callable[[str], str],
    evidence_digest: str | None = None,
    shared_sweep: SharedSweep | None = None,
    shared_grounding: SharedGrounding | None = None,
    shared_cache_write: SharedCacheWrite | None = None,
    ci_backing: Mapping[tuple[str, str], Conclusion] | None = None,
) -> str:
    step = next_step(ledger.attempts(key), limits.retries)
    while isinstance(step, RunAttempt):
        ledger.start(key, step.number)
        # The bridge session budget is per attempt (#693): each attempt,
        # a retry included, begins with the full call and output budget,
        # and its refusals name the attempt that spent them.
        bridge.begin_attempt(job.lens, step.number)
        secrets_seen: list[BridgeSecret] = []
        try:
            outcome = run_attempt(
                job, bridge, model, spend, clock,
                review_deadline=review_deadline,
                review_started=review_started,
                retry_of=step.retry_of,
                attempt=step.number,
                secrets=secrets_seen,
                shared_sweep=shared_sweep,
                shared_grounding=shared_grounding,
                shared_cache_write=shared_cache_write,
                ci_backing=ci_backing,
            )  # fmt: skip
        except ByokRefusedError as exc:
            # The refusal still leaves the loop, so the runner fails and
            # its note is quoted. Finish the attempt first: an unfinished
            # one reads as abandoned, and that is retryable, so the next
            # review of this head would bill another call. The secrets,
            # turns, tool calls and executed runs already seen are part
            # of that record.
            session.secrets.extend(secrets_seen)
            ledger.finish(
                key, step.number,
                AttemptOutcome(
                    Attestation.UNACKNOWLEDGED,
                    frozenset({Cause.MODEL_ERROR}),
                    tools=cast("tuple[ToolUse, ...]", tuple(exc.tools)),
                    turns=exc.turns,
                    test_runs=exc.test_runs,
                    mutants_survived=exc.mutants_survived,
                    detail=str(exc),
                ),
                scrub=scrub,
                evidence_digest=evidence_digest,
            )  # fmt: skip
            raise
        else:
            session.secrets.extend(secrets_seen)
            if review_stopped() and outcome.attestation is not Attestation.ATTESTED:
                # The stop cut this attempt short; it says nothing about
                # the lens. Left unfinished it reads as abandoned, which
                # the next review of this head may retry. Recorded, it and
                # its instant retry would settle the lens as failed.
                raise DeadlineExceededError("the review was stopped")
            ledger.finish(
                key, step.number, outcome, scrub=scrub, evidence_digest=evidence_digest
            )
        step = next_step(ledger.attempts(key), limits.retries)
    return f"lens {job.lens}: {len(ledger.attempts(key))} attempt(s)"


_REASON_CAUSES = {
    HALTED_REASON: skip_causes.HALTED,
    LATE_REASON: skip_causes.DEADLINE,
    NO_BODY_REASON: skip_causes.NO_LENS_BODY,
    SANDBOX_REFUSED_REASON: skip_causes.SANDBOX_REFUSED,
    SPRITE_QUEUE_REASON: skip_causes.SPRITE_CAPACITY,
    SPRITE_QUEUE_REPROVISION_REASON: skip_causes.SPRITE_CAPACITY,
    NO_ATTEMPT_REASON: skip_causes.NO_ATTEMPT,
}


def not_run_cause(result: LensResult) -> str:
    """The fixed cause label of a NOT RUN lens: the one its settling site
    recorded, else the one its fixed reason maps to; a credit refusal's
    reason is built from its own fixed text, and anything else is
    `other`. Empty for a lens with an outcome."""
    if result.outcome is not None:
        return ""
    if result.cause:
        return result.cause
    mapped = _REASON_CAUSES.get(result.reason)
    if mapped:
        return mapped
    if result.reason.startswith("not started: "):
        return skip_causes.CREDIT_REFUSED
    return skip_causes.OTHER


def _with_runner_cause(result: LensResult, report: RunnerReport) -> LensResult:
    """A never-attempted lens whose runner failed or ran out of time gets
    that failure's fixed reason and label in place of the bare "no
    attempt was recorded" -- both chosen from the failure's class, never
    its text, so issue #926's rule holds: the runner's own note stays on
    the Runner line, the trace and the telemetry."""
    if result.outcome is not None or result.reason != NO_ATTEMPT_REASON:
        return result
    if report.status is RunnerStatus.COMPLETED or not report.failure:
        return result
    return replace(
        result,
        reason=skip_causes.runner_reason(report.failure, report.failure_step),
        cause=report.failure,
    )


def _result(
    key: LensKey,
    attempts: tuple[Attempt, ...],
    limits: Limits,
    index: int = 1,
) -> LensResult:
    if not attempts:
        # The runner's own note -- its error text -- is debug detail (issue
        # #926): it stays on the Runner line, the trace and the telemetry,
        # and the reason renders fixed.
        return LensResult(
            key.lens, index, key.body_sha256, None, reason=NO_ATTEMPT_REASON
        )
    step = next_step(attempts, limits.retries)
    if isinstance(step, Settled):
        return LensResult(
            key.lens,
            index,
            key.body_sha256,
            step.outcome,
            step.attempts,
            step.escalated,
        )
    return LensResult(
        key.lens, index, key.body_sha256, attempts[-1].outcome, len(attempts),
        retry_pending=True,
    )  # fmt: skip


def _review_context(
    event: PrEvent,
    context: Sequence[UntrustedBlock],
    context_omissions: Sequence[Omission],
    round_log: RoundLog | None,
    prior_chars: int,
    redactor: Redactor,
) -> tuple[tuple[UntrustedBlock, ...], tuple[Omission, ...], int, dict[str, str]]:
    """Caller context, then prior rounds for this pull request.

    The third value is how many records belonged to another pull
    request. The fourth is the grounding commands this review skips for
    timing out in this pull request's earlier rounds (D1244), each with
    its not-run note: read from the same one read of the log, and empty
    with no log or an unreadable one, so the pass then runs every
    command. The changed-file list is not built here. `first_turn`
    always appends every file in the current diff after these blocks."""
    blocks = list(context)
    omissions = list(context_omissions)
    dropped_other = 0
    slow: dict[str, str] = {}
    if round_log is not None:
        loaded = round_log.read()
        # Other pull requests in the same file are counted and are not
        # omissions. The repository key is case-insensitive. A line that
        # names no pull request is not charged here, and the
        # head-scoping that decides which unreadable lines charge this
        # review is `prior_blocks`'s.
        mine, dropped_other = records_for(loaded.records, event.repo, event.pr_number)
        if loaded.file_unreadable:
            unreadable: tuple[UnreadableLine, ...] = ()
            detail = "the round log file could not be read"
            if loaded.quarantined_to:
                detail += (
                    f"; it was moved aside to {loaded.quarantined_to} "
                    "and this review starts fresh"
                )
            omissions.append(
                Omission(
                    SOURCE,
                    "round log file",
                    detail,
                )
            )
        else:
            key = event.repo.casefold()
            unreadable = tuple(
                line
                for line in loaded.unreadable
                if line.repo == key and line.pr_number == event.pr_number
            )
        prior, prior_omissions = prior_blocks(
            mine,
            event.head_sha,
            prior_chars,
            unreadable=unreadable,
            scrub=lambda text: redactor(text).text,
        )
        blocks = [*prior, *blocks]
        omissions.extend(prior_omissions)
        slow = slow_commands(mine)
    return tuple(blocks), tuple(omissions), dropped_other, slow


def _record_round(
    round_log: RoundLog | None,
    event: PrEvent,
    review: AgenticReview,
    redactor: Redactor,
    evidence_digest: str | None = None,
    base_sha: str = "",
) -> AgenticReview:
    """Append the one record for this finished review (D52), from the
    synthesized verdict over every lens and continuation. `evidence_digest`
    is the snapshot the review's reuse judgments settled under (D73),
    stored so a later delta review can tell newer evidence from
    unchanged evidence."""
    if round_log is None:
        return review
    scrubber = Redactor(
        redactor.known_secrets, redactor.sources, (*redactor.flagged, *review.flagged)
    )
    names = tuple(
        dict.fromkeys(
            (
                *(result.lens for result in review.lenses),
                # A reused lens (D83) ran no entry, but it belongs on the
                # record's lens list all the same: the list is what a
                # later round reads to know which lenses the earlier
                # reviews of this pull request actually ran or reused,
                # while `clean_lenses` is what gates the offer.
                *(
                    decision.lens
                    for decision in review.lens_decisions
                    if decision.reuse
                ),
            )
        )
    )
    try:
        round_log.append(
            _round_record(
                event,
                ", ".join(names),
                review,
                lambda text: scrubber(text).text,
                evidence_digest,
                base_sha,
            )
        )
    except OSError as exc:
        cause = _log_write_cause(exc)
        note = f"the round log was not written: {cause}. Detail: {exc}"
        return replace(review, round_log_note=note, round_log_cause=cause)
    return review


def _round_record(
    event: PrEvent,
    lens: str,
    review: AgenticReview,
    scrub: Callable[[str], str],
    evidence_digest: str | None = None,
    base_sha: str = "",
) -> RoundRecord:
    lines = tuple(
        scrub(
            f"{item.id} {item.finding.severity.value} "
            f'"{item.finding.location}" {item.finding.finding}'
        )
        for item in review.verified
    )
    # A delta review's carried-but-unre-anchored findings (#702) ride in
    # the record too, in their original wording, and so do the lines that
    # do not parse -- the raw text verbatim -- so the next review
    # re-offers them: a finding the carry-forward could not re-anchor is
    # never silently dropped from the chain (D73).
    lines += tuple(
        scrub(
            f"{identifier} {finding.severity.value} "
            f'"{finding.location}" {finding.finding}'
        )
        for identifier, finding, _lens in review.carried_unverified
    )
    lines += tuple(scrub(line) for line in review.carried_raw)
    # Each finding line's lens, parallel to the lines: the per-lens
    # re-assessment (D73) and the delta-citation flag read them; a
    # carried line's lens is the one the record's attribution pinned it
    # to, an unparsable line's is unknown.
    attributions = (
        tuple(_recorded_lens(item) for item in review.verified)
        + tuple(
            lens_name for _identifier, _finding, lens_name in review.carried_unverified
        )
        + ("",) * len(review.carried_raw)
    )
    quotes = (
        *(_description_quote(item.finding, scrub) for item in review.verified),
        *(_description_quote(f, scrub) for _id, f, _lens in review.carried_unverified),
        *("" for _line in review.carried_raw),
    )
    # The lenses of this round that settled clean, in the lens list's own
    # order, so a later delta review offers a reuse only for a settled
    # result. Two rules put a name here: D76's clean-run rule (some entry
    # of the lens ran clean) for the lenses that ran, and -- round-2
    # review of #760 -- the reuse chain's carried-result rule for the
    # lenses that were reused: a reused lens whose composed outcome is
    # still clean (this round's re-assessment added and dropped nothing) has a
    # settled result this round stood behind, and stays reuse-eligible; a
    # reused lens that GAINED findings is not recorded, because its
    # settled result changed this round and the next one re-runs it.
    clean = {result.lens for result in review.lenses if result.state is LensState.CLEAN}
    # A lens with files still unread across all its entries is not
    # reuse-eligible, whatever state its last entry settled in: a first
    # pass held to part of the diff (`first_pass_scope`) can settle clean
    # while its continuation never ran, and a later empty delta would
    # otherwise reuse it and drop the unread obligation.
    if review.changed is not None:
        clean -= set(_pending_by_lens(review.lenses, review.changed))
    # Nor is a lens with a finding dropped for an unknown severity, in any
    # of its entries (D54, issue #680). The drop held this round at COMMENT,
    # but the record's finding lines do not carry it: a later empty delta
    # that reused the lens would approve over it.
    dropped = {
        result.lens
        for result in review.lenses
        if result.outcome is not None and result.outcome.dropped
    } | {decision.lens for decision in review.lens_decisions if decision.dropped}
    clean |= {
        decision.lens
        for decision in review.lens_decisions
        if decision.reuse and not decision.gained_findings
    }
    clean -= dropped
    stop = _first_limit_stop(review)
    slow, skipped, ran = _grounding_slow(review.grounding)
    record = fit_record(
        RoundRecord(
            event.repo,
            event.pr_number,
            event.head_sha,
            lens,
            review.event.value,
            lines,
            bool(review.context_omissions),
            limit_stop="" if stop is None else scrub(stop.message()),
            decisions=_stored_decisions(review.lens_decisions, scrub),
            attributions=attributions,
            clean_lenses=tuple(name for name in lens.split(", ") if name in clean),
            dropped_lenses=tuple(name for name in lens.split(", ") if name in dropped),
            evidence_digest=evidence_digest or "",
            grounding_slow=slow,
            grounding_skipped=skipped,
            grounding_ran=ran,
            base_sha=base_sha,
            quotes=quotes if any(quotes) else (),
        )
    )
    if review.carried_omitted:
        # The earlier record's unstorable findings ride into this record's
        # own omission count (round-2 review of #748, Major B): the text
        # is unrecoverable, but the gap stays in the durable chain, so the
        # next hop re-states it instead of the omission dying with the
        # draft. `fit_record`'s own drops, if any, are on top.
        record = replace(
            record, findings_omitted=record.findings_omitted + review.carried_omitted
        )
    return record


def _recorded_lens(item: MintedFinding) -> str:
    """The one lens the round record keeps for a finding: its own, or a
    floor-tier lens that reported it too (issue #1412). The post's severity
    floor never holds a floor-tier lens's finding, and a follow-up knows only
    the recorded name."""
    names = (item.lens, *item.lenses)
    return next((name for name in names if name in FLOOR_TIER), item.lens)


def _description_quote(finding: Finding, scrub: Callable[[str], str]) -> str:
    """What a finding about the description quoted from it, for the round
    record (issue #1426). A quote the scrub would change is not stored: its
    scrubbed form is in no description, and would read as fixed."""
    if not isinstance(finding.location, PullBody):
        return ""
    return finding.evidence if scrub(finding.evidence) == finding.evidence else ""


DECISIONS_CHARS = 4_096
"""The round record's lens-decision cap (D83): the decisions are
metadata -- the draft, the post and the telemetry each carry them whole
-- and the record keeps as many as fit under this bound, naming how many
were left out, so a many-lens plan cannot crowd the record's findings
out of the cap."""


def _stored_decisions(
    decisions: Sequence[LensDecision], scrub: Callable[[str], str]
) -> tuple[str, ...]:
    """The decisions as the round record stores them (D83): one scrubbed
    line per lens -- the decision and its reason, the delta-citation flag
    when it fired on a reuse, and the reused lens's D73 re-assessment as
    its own line (round-1 review of #760) -- kept under `DECISIONS_CHARS`;
    a plan too large for the bound stores the lines that fit and names
    how many were left out, the record's never-silently-cut rule applied
    to its own field."""
    lines: list[str] = []
    used = 0
    omitted = 0
    for decision in decisions:
        base = (
            f"{decision.lens} {'reuse' if decision.reuse else 'rerun'}: "
            f"{decision.reason}"
        )
        if decision.reuse and decision.flagged:
            base += " (its earlier findings cite files the incremental diff touches)"
        candidates = [base]
        if decision.reassess_note:
            candidates.append(
                f"{decision.lens} "
                f"{'re-assessed' if decision.reassessed else 're-assessment not run'}"
                f": {_clipped(decision.reassess_note)}"
            )
        for candidate in candidates:
            line = scrub(candidate)
            if lines and used + len(line) > DECISIONS_CHARS:
                omitted += 1
                continue
            lines.append(line)
            used += len(line)
    if omitted:
        lines.append(f"{omitted} more lens decision line(s) not stored")
    return tuple(lines)


def _clipped(text: str, cap: int = 600) -> str:
    """A record line's note, clipped to the quoting default the draft
    reads it at; the clip is the cap the reason cap already sets, so no
    note outgrows the line the draft shows."""
    if len(text) <= cap:
        return text
    return text[: cap - 3] + "..."


def first_turn_from(shared_context: str, files_listing: str) -> str:
    """The first turn joined from its two halves. The one join both the
    composer below and the job builder use, so the halves cannot drift
    from the whole they compose (review round 1 of #1068)."""
    return f"{shared_context}\n\n{files_listing}"


def first_turn(
    event: PrEvent,
    diff: str,
    context: Sequence[UntrustedBlock],
    nonce: str,
    only: frozenset[str] | None = None,
    ranks: PathRanks | None = None,
) -> str:
    """The operator's subject, then fenced: any caller context, the diff
    stat and the changed files in review order. No diff text here: on the
    paged path the lens reads the diff through the tools, and on the
    shared-prefix path the diff travels in the prefix's fenced block.
    `only` narrows the list to a
    continuation's files. `ranks` is the reviewed repo's path-ranking
    config (S5, D81 Q6) read from the merge-base tree: when it carries a
    setting, the listing follows `rank_files` -- ordering only, never
    exclusion, every file still listed -- and the header says so instead
    of claiming the risk order. Composed from the two halves below, so
    the shared-prefix path can carry the review-stable half behind the
    cache breakpoint and the per-lens half in the message (speed item 4)."""
    return first_turn_from(
        context_turn(event, context, nonce), files_turn(diff, only, ranks, nonce)
    )


def context_turn(
    event: PrEvent,
    context: Sequence[UntrustedBlock],
    nonce: str,
) -> str:
    """The first turn's review-stable half: the operator's subject line,
    then the fenced caller-context blocks. No per-lens text is in it, so
    it is byte-identical across the review's lenses and the shared-prefix
    path carries it behind the cache breakpoint (speed item 4)."""
    subject = f"{event.repo}#{event.pr_number} at {event.head_sha}"
    return "\n\n".join(
        (
            f"Review target (from the operator): {subject}",
            *(fence(b, nonce) for b in context),
        )
    )


def files_turn(
    diff: str,
    only: frozenset[str] | None,
    ranks: PathRanks | None,
    nonce: str,
    resume: Sequence[tuple[str, int]] = (),
) -> str:
    """The first turn's per-lens half: the changed-files listing, fenced.
    `only` narrows the list to a continuation's files, so a continuation's
    half differs from the initial attempt's -- it stays outside the shared
    prefix, in the first message after the lens skill. `resume` is where
    the lens's earlier entries stopped in a file's diff (D1130): such a
    file's line says its pages before that byte offset are read and names
    the offset to go on from."""
    at = {path: offset for path, offset in resume if offset > 0}
    files = list(by_risk(split_files(diff)))
    order = "highest risk first"
    if ranks is not None and ranks.applies:
        files = list(rank_files(files, ranks))
        order = (
            "the reviewed repo's REVIEW.md path ranking, risk order within each group"
        )
    if only is not None:
        files = [f for f in files if f.path in only]
    listing = "\n".join(
        f"[{f.tier.label}] {f.path} (+{added} -{removed})"
        + _resume_note(at.get(f.path, 0))
        for f in files
        for added, removed in (_counts(f.text),)
    )
    listed = fence(
        UntrustedBlock(
            "changed-files",
            RepoText(f"{len(files)} changed file(s), {order}:\n{listing}"),
        ),
        nonce,
    )
    if not any(f.path in at for f in files):
        return listed
    return f"{_RESUME_LEAD}\n{listed}"


def _resume_note(offset: int) -> str:
    """A listed file's resume note: controller text and a controller
    number, empty for a file to read from its start."""
    if offset <= 0:
        return ""
    return f" -- read on from offset {offset}"


# Controller text ahead of a continuation's listing (D1130), outside the
# fence: the offsets in the listing are the controller's own numbers.
_RESUME_LEAD = (
    "An earlier run of this lens read some of these files' diffs part-way "
    'and reported on what it read. A line that ends "read on from offset '
    'N" names such a file: call diff_file for it with offset N and follow '
    "every later page from there. Its pages before N are already reviewed."
)


def _counts(text: str) -> tuple[int, int]:
    added = removed = 0
    in_hunk = False
    for line in text.split("\n"):
        in_hunk = in_hunk or line.startswith("@@")
        if in_hunk and line.startswith("+"):
            added += 1
        elif in_hunk and line.startswith("-"):
            removed += 1
    return added, removed


# ---------------------------------------------------------------- the draft


def status_line(review: AgenticReview) -> str:
    """The first line of the draft, for pipelines to gate on: only
    controller values, so PR text cannot end it early."""
    counts = {s.name.lower(): 0 for s in LensState}
    for r in review.lenses:
        counts[r.state.name.lower()] += 1
    fields: dict[str, Any] = {
        "mode": "agentic",
        "review_event": review.event.value,
        "proposed_event": review.proposed_event.value,
        "coverage_complete": review.coverage_complete,
        "coverage_gap": review.coverage_gap,
        "lenses": counts,
        "verified_findings": len(review.verified),
        "unverified_findings": len(review.unverified),
        "changed_files": _changed_file_count(review),
        "unreviewed_files": len(_unread_paths(review)),
        "test_runs": _test_runs(review),
        "mutants_survived": _mutants_survived(review),
        "context_omissions": len(review.context_omissions),
        "other_pull_requests": review.other_pull_requests,
        "withdrawn": _withdrawn_count(review),
        "round_log_note": _status_log_note(review.round_log_cause),
        "limit_stop": _limit_stop(review),
        "lens_summary": lens_summary(review),
        "setup_failed_lenses": len(setup_failed_lenses(review)),
    }
    if review.review_error:
        # The refused-key cause (D92), fixed controller text: the service
        # reads it and renders the post as the error it is, never as an
        # incomplete review.
        fields["review_error"] = review.review_error
    if review.delta_from:
        # The delta review's own counts (#702): a pipeline gating on the
        # status line can tell a delta review from a full one and see
        # what the carry-forward decided -- including the carries that
        # did not re-anchor, so an all-clear on `carried` alone cannot
        # hide them.
        fields["carried"] = len(_carried(review))
        fields["carried_unverified"] = len(review.carried_unverified) + len(
            review.carried_raw
        )
        fields["resolved"] = len(review.resolved)
        fields["reused"] = len(review.reused_lenses)
        if review.delta_note:
            fields["delta_note"] = review.delta_note
    if review.merge is not None:
        # The merge/verify call's standing (the plan's step 7): a
        # pipeline gating on the status line can tell a review whose
        # synthesis ran from one where it did not, the way it reads the
        # lens states.
        fields["merge"] = "applied" if review.merge.applied else "not_applied"
    if review.settings_notes:
        fields["settings_notes"] = list(review.settings_notes)
    if review.trace_id:
        fields["trace_id"] = review.trace_id
    if review.merge_verdict is not None:
        fields["merge_verdict"] = review.merge_verdict.status_field()
    return f"{STATUS_PREFIX}{json.dumps(fields, sort_keys=True)} -->"


def _carried(review: AgenticReview) -> tuple[MintedFinding, ...]:
    return tuple(f for f in review.findings if f.carried)


def _log_write_cause(exc: OSError) -> str:
    """The error class and its strerror, with no filename.

    `str(exc)` includes the path. The status line must not."""
    name = type(exc).__name__
    detail = exc.strerror or ""
    if not detail:
        parts = [str(arg) for arg in exc.args if not isinstance(arg, int)]
        detail = "; ".join(parts)
    return f"{name}: {detail}" if detail else name


def _status_log_note(cause: str) -> str:
    """The status-line form of a log-write failure: the cause, not the path.

    Empty when the round log was written."""
    return f"the round log was not written: {cause}" if cause else ""


def _first_limit_stop_with_lens(
    review: AgenticReview,
) -> tuple[str, LimitHit] | None:
    """The first limit that stopped a lens, with the name of the lens
    whose result carried it, or None when none did."""
    for result in review.lenses:
        found = None if result.outcome is None else result.outcome.limit_hit
        if found is not None:
            return result.lens, found
    return None


def _first_limit_stop(review: AgenticReview) -> LimitHit | None:
    """The first limit that stopped a lens, or None when none did."""
    first = _first_limit_stop_with_lens(review)
    return None if first is None else first[1]


def lens_summary(review: AgenticReview) -> list[dict[str, str | int]]:
    """One record per lens entry for the status line (D1105): what the
    ledger holds about that run's last attempt, as counts and controller
    labels only. A lens with a continuation or a recovery run has an
    entry, and so a record, for each run, told apart by `index`; a lens
    a delta review reused has no entry and no record. No model text, reason or detail is carried, so nothing a pull
    request wrote can reach a count a pipeline or the service log reads."""
    return [_lens_record(r) for r in review.lenses]


# The `ToolUse.status` names that hold a lens partial or note a timeout (the
# lens loop's `GAP_STATUSES`), so a `tool_gap` cause in the lens summary
# comes with the tool and status behind it.
_GAP_STATUS_NAMES = frozenset(s.name for s in GAP_STATUSES)


def _lens_record(r: LensResult) -> dict[str, str | int]:
    record: dict[str, str | int] = {
        "lens": r.lens,
        "index": r.index,
        "state": r.state.name.lower(),
        "attempts": r.attempts,
    }
    o = r.outcome
    if o is None:
        record["cause"] = not_run_cause(r)
        return record
    record.update(
        {
            "attestation": o.attestation.value,
            "turns": o.turns,
            "tool_calls": len(o.tools),
            "findings": len(o.findings),
            "dropped": len(o.dropped),
            "unread_files": len(o.unread),
            "causes": ",".join(sorted(c.name.lower() for c in o.causes)),
            "tool_gaps": ",".join(
                f"{t.tool}:{t.status.lower()}"
                for t in o.tools
                if t.status in _GAP_STATUS_NAMES
            ),
            "nudges": ",".join(o.nudges),
            "limit": o.limit_hit.limit if o.limit_hit is not None else "",
            "diff_prefix": o.diff_prefix,
            "page_masks": o.page_masks,
            "setup_failed": int(o.setup_failed),
        }
    )
    return record


def setup_failed_lenses(review: AgenticReview) -> tuple[str, ...]:
    """The lenses with a run whose runner's declared setup failed and
    went on without it (D1203), sorted and named once each: their test
    tools, mutation, sweep and grounding were withheld, so what they found
    came from reading the code alone."""
    return tuple(
        sorted(
            {
                r.lens
                for r in review.lenses
                if r.outcome is not None and r.outcome.setup_failed
            }
        )
    )


def _setup_failed_banner(review: AgenticReview) -> list[str]:
    """The review-level warning (D1203's follow-up slice): a review some
    of whose lenses ran without the repo's declared environment must never
    read as one with tool evidence. Controller text only -- lens names are
    the manifest's, and the setup failure's own note stays in the trace
    and the tools' refusals, where it is quoted."""
    failed = setup_failed_lenses(review)
    if not failed:
        return []
    ran = len({r.lens for r in review.lenses if r.outcome is not None})
    return [
        "",
        setup_failed_banner_text(len(failed), ran, ", ".join(failed)),
    ]


def _limit_stop(review: AgenticReview) -> dict[str, str] | None:
    first = _first_limit_stop_with_lens(review)
    if first is None:
        return None
    lens, stop = first
    return {"lens": lens, **stop.as_dict()}


def _grounding_section(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The grounding pre-pass's coverage section (the protocol's step
    4.3): the repo-derived values in its lines are quoted as data by the
    builder against this draft's own scrubber, so the section reads as
    the controller's coverage statement carrying quoted repo text."""
    return [
        "",
        "## Tool coverage (grounding pre-pass)",
        "",
        *grounding_coverage_lines(
            review.grounding or GroundingOutcome(GroundingPlan((), ())),
            review.changed if review.changed is not None else frozenset(),
            quote=lambda text: quote_untrusted(text, QUOTED_CHARS, scrub=scrub),
        ),
    ]


def render_draft(
    review: AgenticReview,
    redactor: Redactor,
    cache: Sequence[CacheSession] = (),
) -> str:
    """The draft as the operator reads it. Every model-written value (and
    every PR path) is redacted, with the review's flagged values scrubbed,
    and quoted as data. `cache` is the prompt-cache sessions the model
    adapters reported (issue #695); empty when none did."""
    scrubber = Redactor(
        redactor.known_secrets, redactor.sources, (*redactor.flagged, *review.flagged)
    )

    def scrub(text: str) -> str:
        return scrubber(text).text

    lines = [status_line(review), "", _headline(review, scrub)]
    lines += _setup_failed_banner(review)
    if review.review_error and not _ran_before_the_stop(review):
        # An error report, not a review (D92): the draft carries the
        # ledger and the cost, never a Findings section an empty one
        # could read as a clean bill.
        lines += [
            "",
            (
                "The review stopped before it could review; the cause above is "
                "fixed controller text. Every lens below shows why it did not "
                "run."
            ),
        ]
    else:
        lines += _delta_lines(review, scrub)
        lines += _selection_and_rank_lines(review, scrub)
        lines += _reassess_sections(review, scrub)
        lines += _delta_sections(review, scrub)
        lines += ["", "## Findings (verified quotes only)", ""]
        lines += [
            _finding_line(f, scrub, review.merge, review.suggest_fixes)
            for f in review.verified
        ] or ["No verified findings."]
        if review.unverified:
            lines += ["", "## Not verified (not reported as findings)", ""]
            lines += [
                f"- {f.id} {quote_untrusted(str(f.finding.location), QUOTED_CHARS, scrub=scrub)}: "
                f"{quote_untrusted(f.problem, QUOTED_CHARS, scrub=scrub)}"
                f"{_also_cited(f, scrub)}"
                f"{_merge_annotation(f, review.merge, scrub)}"
                for f in review.unverified
            ]
        lines += _merge_section(review, scrub)
    lines += _omission_and_secret_lines(review, scrub)
    lines += ["", "## Lens coverage (attestation ledger)", ""]
    clean = _clean_runs(review.lenses)
    lines += [
        _lens_line(
            r,
            scrub,
            recovered_by=(
                clean[r.lens].index
                if r.state is not LensState.CLEAN and r.lens in clean
                else None
            ),
        )
        for r in review.lenses
    ]
    lines += [
        "",
        (
            f"Model calls: {review.model_calls}; settled: ${review.billed_usd}; "
            f"held at reservation: ${review.held_usd}."
        ),
    ]
    if review.funding_source:
        # The source the review was pinned to (D94). Same line, so the
        # posted Cost section carries it and the cost parser still matches.
        lines[-1] += f" Funding source: {review.funding_source}."
    served = _ENDPOINT_SERVED.get(review.endpoint_class)
    if served:
        # Which endpoint class served the review (config slice S10),
        # recorded on the cost line so the draft and the posted Cost
        # section both carry it. Controller text: no PR data in it.
        lines[-1] += f" Served by {served}."
    if review.settle_overruns:
        # D82's tripwire (round-1 review of #757): a settle that reported
        # above its own worst case. The line stays one `Model calls:` line
        # so the posted Cost section carries it, and the amounts are
        # controller-computed figures, not PR text.
        lines[-1] += (
            f" {len(review.settle_overruns)} settle(s) reported a cost above "
            "their reservation (D82's tripwire): " + "; ".join(review.settle_overruns)
        )
    if review.fence_note:
        # Controller text pricing the dollar fence (issue #959): figures
        # only, so a run's reader can tell a fence stop from a model miss.
        lines.append(review.fence_note)
    if review.ceiling_note:
        # Controller text about the ceiling (D68): no PR data in it, so it
        # needs no quoting.
        lines.append(review.ceiling_note)
    if review.grounding is not None:
        lines += _grounding_section(review, scrub)
    if cache:
        lines += ["", "## Prompt cache", ""]
        lines += _cache_lines(cache, scrub)
        # The lines that follow (the round log and the runner note) are
        # prose, not list items; without the blank line CommonMark folds
        # them into the last cache bullet (review round 1, M1).
        lines.append("")
    if review.round_log_note:
        lines.append(
            "Round log, quoted: "
            + quote_untrusted(review.round_log_note, QUOTED_CHARS, scrub=scrub)
        )
    if review.runner is not None:
        lines.append(
            f"Runner: {review.runner.status.value}; cleanup {review.runner.cleanup.value}."
        )
        if review.runner.status is not RunnerStatus.COMPLETED and review.runner.note:
            lines.append(
                "Runner reported, quoted: "
                + quote_untrusted(review.runner.note, QUOTED_CHARS, scrub=scrub)
            )
    unverified = [
        r.runner_name
        for r in review.runners
        if r.cleanup is CleanupStatus.DESTROY_UNVERIFIED and r.runner_name
    ]
    if unverified:
        lines.append(
            "Runner delete NOT verified for "
            + ", ".join(f"`{name}`" for name in unverified)
            + "; recover each with `sweep --runner NAME --force-live`."
        )
    return "\n".join(lines) + "\n"


def _cache_lines(
    cache: Sequence[CacheSession], scrub: Callable[[str], str]
) -> list[str]:
    """One line per session, then the run total (issue #695). The sessions
    are ordered by lens name, so the pool's scheduling order cannot
    shuffle the summary (round-2 review, Nit 1). The label is the lens a
    session's system prompt named; it is quoted as data, because it is
    still text a reader could mistake for prose. An unlabeled session
    keeps its ordinal."""
    return [
        "- " + line
        for line in session_lines(
            by_label(cache),
            label_of=lambda session, number: (
                (
                    f"session {number} "
                    + quote_untrusted(session.label, QUOTED_CHARS, scrub=scrub)
                )
                if session.label
                else f"session {number}"
            ),
        )
    ]


def _selection_and_rank_lines(
    review: AgenticReview, scrub: Callable[[str], str]
) -> list[str]:
    """The Lens selection section, then S5's recorded re-ranking note: a
    note carrying quoted PR paths is scrubbed like the selection note,
    never trusted."""
    lines: list[str] = []
    if review.selection_note or review.not_picked:
        lines += ["", "## Lens selection"]
        if review.selection_note:
            lines += ["", scrub(review.selection_note)]
        if review.not_picked:
            lines.append("")
            lines += [
                f"- NOT RUN: {quote_untrusted(name, QUOTED_CHARS, scrub=scrub)} ({why})"
                for name, why in review.not_picked
            ]
    if review.rerank_note:
        lines += ["", scrub(review.rerank_note)]
    return lines


def _ran_before_the_stop(review: AgenticReview) -> bool:
    """Whether any lens ran before the refused-key halt (D92's fix round
    3): a clean run stands with its findings, and a partial run read real
    files before the stop -- either makes the review partial rather than
    the error report that says it never ran. The service post reads the
    same set from the draft's ledger (`_AGENTIC_RUN_STATES` is clean and
    partial), so the two layers decide alike."""
    return bool(
        review.verified
        or _clean_runs(review.lenses)
        or any(r.state is LensState.PARTIAL for r in review.lenses)
    )


def _headline(review: AgenticReview, scrub: Callable[[str], str]) -> str:
    if review.review_error:
        # A refused key's draft leads with the cause (D92). Lenses that ran
        # before the halt stand: the review is partial, the verified
        # findings are kept, and the banner names what did not run -- it
        # never claims the review never ran.
        clean = _clean_runs(review.lenses)
        short = [
            r
            for r in review.lenses
            if r.state is not LensState.CLEAN and r.lens not in clean
        ]
        if _ran_before_the_stop(review):
            named = (
                "; ".join(f"{r.lens}: {r.state.value}" for r in short)
                if short
                else "the stop came after the lenses ran"
            )
            return (
                "> **REVIEW PARTIAL -- not a clean review.** "
                f"The review stopped early: {review.review_error}. The "
                "verified findings below are the lenses' own and stand; "
                f"what did not run to its end: {named}. This is not a "
                "clean bill."
            )
        return (
            f"> **REVIEW ERROR -- not a review.** The review stopped before "
            f"it could review: {review.review_error}. Nothing below is a "
            "review finding, and no coverage is claimed."
        )
    if review.coverage_complete:
        count = _changed_file_count(review)
        files = (
            f" Every changed file's diff ({count}) was read in full." if count else ""
        )
        ran = "Every selected lens ran whole, attested, with every quote verified."
        if review.reused_lenses:
            # A delta review's reused lenses (D83) ran no entry: their
            # settled results stand in, so the headline must not claim
            # every lens ran.
            ran = (
                "Every planned lens ran whole, attested, or was reused from "
                f"the earlier review's settled result "
                f"({len(review.reused_lenses)} reused)."
            )
        clean = _clean_runs(review.lenses)
        timeouts = sorted(
            {
                r.lens
                for r in review.lenses
                if r.state is LensState.PARTIAL
                and r.outcome is not None
                and r.outcome.timeout_partial
                and r.lens not in clean
            }
        )
        if timeouts:
            # The timeout policy's lens-scoped half (issue #940): the
            # headline cannot claim every lens ran whole when one ended
            # partial on a timed-out command or its own wall clock -- the
            # lens lines name what timed out, and the coverage stands on
            # the clean lenses' reads. The sentence replaces the
            # ran-whole claim instead of appending to it, so the two
            # cannot contradict each other; and a lens a later clean run
            # recovered (#692) is not named -- its clean run is the
            # coverage, as it is for any superseded failure.
            named = " and ".join(timeouts)
            ran = (
                f"{named} ended partial on a timeout (named in the lens "
                "lines); the clean lenses' reads cover the change."
            )
            if review.reused_lenses:
                ran += (
                    " Every other planned lens ran attested or was reused "
                    "from the earlier review's settled result "
                    f"({len(review.reused_lenses)} reused)."
                )
        return (
            f"**Review event: {review.event.value}.** Verdict: {review.verdict.value}. "
            + ran
            + files
        )
    # A lens one of whose own runs came back clean is covered (#692): its
    # earlier NOT RUN or failed entries are recovered, not gaps, so they
    # are not named as reasons the review cannot approve.
    clean = _clean_runs(review.lenses)
    short = [
        r
        for r in review.lenses
        if r.state is not LensState.CLEAN and r.lens not in clean
    ]
    if short:
        named = "; ".join(f"{r.lens}: {r.state.value}" for r in short)
    elif (
        review.runner is not None and review.runner.status is not RunnerStatus.COMPLETED
    ):
        named = f"runner {review.runner.status.value}"
    else:
        named = _lens_gap(review) or "no lens selected"
    proposed = (
        f" (the findings alone would be {review.proposed_event.value})"
        if review.proposed_event is not review.event
        else ""
    )
    if review.merge is not None and not review.merge.applied:
        # The merge/verify call could not run or did not reconcile: the
        # headline names the cause ahead of the lens states, because a
        # review whose synthesis never happened is not a review whose
        # lenses were short -- the note in the Synthesis merge section
        # says which and why.
        merge_head = (
            "> **REVIEW INCOMPLETE -- not approvable.** "
            f"Review event: {review.event.value}{proposed}. The synthesis "
            "merge was not applied, so this review cannot approve."
        )
        if short:
            merge_head += f" Lens coverage is also not complete ({named})."
        return merge_head + _unread_clause(review, scrub)
    return (
        "> **REVIEW INCOMPLETE -- not approvable.** "
        f"Review event: {review.event.value}{proposed}. Lens coverage is not "
        f"complete ({named}), so this review cannot approve."
        + _unread_clause(review, scrub)
    )


def _scoped(lenses: Sequence[LensResult]) -> bool:
    return any(result.scope is not None for result in lenses)


def _pending_by_lens(
    lenses: Sequence[LensResult], changed: frozenset[str] | None = None
) -> dict[str, frozenset[str]]:
    """For each lens, the paths none of its attempts read in full: its
    assigned scope, and every changed path when `changed` is given, so a
    lens assigned too narrow a scope is not covered by it. A file read by
    a different lens does not cover it (D42: the gate is per lens). A lens
    with no body has no attempt, so it stays pending."""
    assigned: dict[str, set[str]] = {}
    covered: dict[str, set[str]] = {}
    for result in lenses:
        if result.scope is None:
            continue
        assigned.setdefault(result.lens, set()).update(result.scope, changed or ())
        if result.outcome is None or result.outcome.changed_files is None:
            continue
        covered.setdefault(result.lens, set()).update(
            set(result.scope) - set(result.outcome.unread)
        )
    pending: dict[str, frozenset[str]] = {}
    for lens in sorted(assigned):
        gap = assigned[lens] - covered.get(lens, set())
        if gap:
            pending[lens] = frozenset(gap)
    return pending


def _pending_pairs(
    pending: dict[str, frozenset[str]],
    resume: Mapping[str, Mapping[str, int]] | None = None,
) -> set[tuple[str, str, int]]:
    """Each lens's unread files with where its chain in each stands, so a
    round is seen to move when a file is finished or read further."""
    at = resume or {}
    return {
        (lens, path, at.get(lens, {}).get(path, 0))
        for lens, paths in pending.items()
        for path in paths
    }


def _resume_by_lens(lenses: Sequence[LensResult]) -> dict[str, dict[str, int]]:
    """For each lens, where its entries' diff chains stopped in the files
    they left unread (D1130): the furthest offset any of its entries
    recorded for the path. A continuation's chain starts where the entry
    before it stopped, so the furthest offset is the end of one unbroken
    run of pages from the file's start. Only an entry whose final reply
    was accepted counts: an attempt cut by a limit, or one whose reply was
    not accepted, reported nothing on the pages it read, so the lens's
    next entry reads them again."""
    resume: dict[str, dict[str, int]] = {}
    for result in lenses:
        outcome = result.outcome
        if outcome is None or outcome.attestation is not Attestation.ATTESTED:
            continue
        at = resume.setdefault(result.lens, {})
        for path, offset in outcome.resume:
            at[path] = max(offset, at.get(path, 0))
    return resume


def _still_unread(
    lenses: Sequence[LensResult], changed: frozenset[str] | None = None
) -> tuple[str, ...]:
    paths: set[str] = set()
    for gap in _pending_by_lens(lenses, changed).values():
        paths.update(gap)
    return tuple(sorted(paths, key=lambda path: (risk_tier(path).rank, path)))


def _clean_runs(lenses: Sequence[LensResult]) -> dict[str, LensResult]:
    """Each lens's clean run, the last one in run order when there are
    several (#692). A lens with one is covered however its other entries
    ended: a later clean run supersedes an earlier NOT RUN, and a later
    NOT RUN does not undo an earlier clean run's coverage. Supersession is
    per lens -- one lens's clean run never covers another lens's failure."""
    runs: dict[str, LensResult] = {}
    for result in lenses:
        if result.state is LensState.CLEAN:
            runs[result.lens] = result
    return runs


def _entries_by_lens(lenses: Sequence[LensResult]) -> dict[str, list[LensResult]]:
    grouped: dict[str, list[LensResult]] = {}
    for result in lenses:
        grouped.setdefault(result.lens, []).append(result)
    return grouped


def _uncovered_lens(lenses: Sequence[LensResult]) -> bool:
    """Whether any lens lacks coverage of its own (#692, D76): a lens
    blocks coverage unless at least one of its entries is clean, however
    its other entries ended -- with one carve-out (issue #940, Brandon's
    Dec 1 decision): a lens held partial only by a lens-scoped timeout (a
    timed-out lens command, or the lens's own wall clock) does not block
    when at least one other lens ran clean. The timeout invalidates only
    what it impacted -- that lens's own verdict -- so the review stands on
    the sibling's clean read, the unread-file gate having already held
    every changed file read. With no clean lens anywhere there is no
    sibling to stand on, so every non-clean lens blocks exactly as
    before. The carve-out reaches a lens with no clean entry only when
    every entry it has is a timeout-partial: one real-gap entry keeps
    its lens uncovered whatever timeout-partial entries sit beside it --
    a FAILED entry, a NOT RUN entry, or any cause beside the timeouts --
    because the timeout invalidates only its own attempt's impact, never
    the lens's other gap; and a clean run of the same lens supersedes
    everything, as the clean rule (#692) already does. Supersession is
    by presence, not position -- a later clean run supersedes an earlier
    NOT RUN, and a later NOT RUN does not undo an earlier clean run --
    and per lens, so one lens's clean run never covers another lens's
    failure. The one "is this lens covered" predicate: the headline and
    the draft's recovered notes read `_clean_runs`, the same rule from
    the clean side."""
    entries = _entries_by_lens(lenses)
    if not any(
        entry.state is LensState.CLEAN for group in entries.values() for entry in group
    ):
        # No lens ran clean anywhere (#940): a timeout-partial lens is
        # then the only coverage the review has, so it blocks.
        return bool(entries)
    return any(
        all(entry.state is not LensState.CLEAN for entry in group)
        and any(
            entry.outcome is None or not entry.outcome.timeout_partial
            for entry in group
        )
        for group in entries.values()
    )


def _lens_gap(review: AgenticReview) -> str:
    """Why the lenses do not give complete coverage, or "" when they do.
    The one coverage rule: `coverage_complete`, the headline and the
    unread list all read it. A clean outcome can still lack coverage:
    unread paths, or no changed-file count from before the per-file gate.
    A lens blocks unless at least one of its entries is clean (#692), in
    both the scoped and the no-scope paths -- an unread-only partial is
    not a clean run, so it never excuses a sibling that failed for a real
    cause; the files it left unread gate separately through
    `_unread_paths`. The one carve-out is #940's: a lens held partial
    only by a lens-scoped timeout does not block beside a clean sibling.
    A reused lens (D83) is no entry here at all: its
    reuse is its coverage for the files its settled result read at the
    delta base -- but a file the delta touched only a lens that ran this
    round can have read, so `_delta_uncovered`'s paths gate first, and
    the per-lens and unread-file gates run over the lenses that ran."""
    if review.context_omissions:
        return GAP_PARTIAL_CONTEXT
    if review.not_picked:
        return GAP_LENS_NOT_RUN
    if _dropped_notes(review):
        return GAP_FINDING_DROPPED
    if review.carried_raw or review.carried_omitted:
        # A prior finding the delta could not assess -- a line that
        # parses only as raw text (a legacy unquoted whole-file location
        # among them), or a finding the earlier record's cap never
        # stored -- is not evidence the defect is gone, and its severity
        # is unknown, so it cannot set the verdict the way an unanchored
        # carry does (round-5 review of #748, M-2): the review's
        # coverage stays incomplete instead, and no plain approval rides
        # on it. A complete record with no standing findings still
        # approves.
        return GAP_PRIOR_FINDING
    if not review.lenses and not review.reused_lenses:
        return GAP_NO_LENS
    if _delta_uncovered(review):
        return GAP_DELTA_FILE
    if _unread_paths(review):
        return GAP_UNREAD_FILES
    if _scoped(review.lenses):
        if _uncovered_lens(review.lenses):
            return GAP_LENS_UNFINISHED
        return ""
    if any(
        r.outcome is not None and r.outcome.changed_files is None for r in review.lenses
    ):
        return GAP_NO_FILE_COVERAGE
    if _uncovered_lens(review.lenses):
        return GAP_LENS_UNFINISHED
    return ""


def _delta_uncovered(review: AgenticReview) -> frozenset[str]:
    """The delta-touched paths no lens that ran this round read (D83,
    round-1 review of #760, Major A): a reused settled result read the
    pull request at the delta base -- the delta-admission gate's whole
    guarantee -- and nothing more, so a file the delta added or modified
    cannot be claimed covered on reuse alone. The paths are threaded
    onto the review (`delta_paths`, the resolution gate's touched paths
    intersected with the pull request's own changes at `_review_lenses`),
    and a path is covered when at least one lens entry read it -- a lens
    whose entries all left it unread, or that never ran, covers nothing.
    This is an accounting rule, not a lens scope: it never narrows what
    a lens may read or report, it only refuses to claim coverage."""
    if not review.delta_paths:
        return frozenset()
    pending = _pending_by_lens(review.lenses, review.changed)
    names = {result.lens for result in review.lenses}
    if not names:
        unread_by_every_ran_lens = set(review.changed or ())
    else:
        # A lens absent from `pending` read everything its entries were
        # assigned; an absent lens contributes an empty gap, so its read
        # covers a path for the round.
        gaps = [set(pending.get(name, frozenset())) for name in names]
        unread_by_every_ran_lens = set.intersection(*gaps)
    changed = review.changed if review.changed is not None else None
    touched = (
        review.delta_paths & changed if changed is not None else review.delta_paths
    )
    return frozenset(touched & unread_by_every_ran_lens)


def _unread_paths(review: AgenticReview) -> tuple[str, ...]:
    if _scoped(review.lenses):
        seen = list(_still_unread(review.lenses, review.changed))
    else:
        seen = []
        for result in review.lenses:
            if result.outcome is None:
                continue
            for path in result.outcome.unread:
                if path not in seen:
                    seen.append(path)
    extra = _delta_uncovered(review)
    if extra:
        # The delta-touched paths no ran lens read are unreviewed files
        # too (D83, round-1 Major A): they join the list, so the draft
        # and the status line count them.
        seen.extend(path for path in extra if path not in seen)
    return tuple(sorted(seen, key=lambda path: (risk_tier(path).rank, path)))


def _changed_file_count(review: AgenticReview) -> int | None:
    counts = [
        result.outcome.changed_files
        for result in review.lenses
        if result.outcome is not None and result.outcome.changed_files is not None
    ]
    if not counts:
        return None
    return max(counts)


def _executed(review: AgenticReview, pick: Callable[[Any], int]) -> int:
    """The summed execution count D80's status line carries, over every
    lens's best outcome. The field's meaning is recorded executions at
    this head, not executions this review paid for: a lens reused from
    the ledger (D73) contributes its settled outcome's counts, which are
    real executions at this same head, so the line stays the one place a
    pipeline reads the head's execution evidence from. A lens with no
    outcome contributes zero, the way it contributes no file count."""
    return sum(
        pick(result.outcome) for result in review.lenses if result.outcome is not None
    )


def _test_runs(review: AgenticReview) -> int:
    return _executed(review, lambda outcome: outcome.test_runs)


def _sweep_telemetry(verdicts: Sequence[Any] | None) -> dict[str, Any]:
    """The finished sweep's span fields: how many verdicts, how each came
    out, and which mutants survived or were inconclusive with the reason,
    so a review that missed an unpinned guard can be traced to the sweep
    that did or did not reach it."""
    if verdicts is None:
        return {"verdicts": "none"}
    counts: dict[str, int] = {}
    for verdict in verdicts:
        counts[verdict.outcome] = counts.get(verdict.outcome, 0) + 1
    notable = [
        f"{v.spec.path}:{v.spec.line} {v.spec.operator}"
        + ("" if v.spec.operand is None else f" keep {v.spec.operand}")
        + f" {v.outcome}"
        + (f" ({v.note[:60]})" if v.note else "")
        for v in verdicts
        if v.outcome != "killed"
    ]
    return {
        "verdicts": len(verdicts),
        "outcomes": ", ".join(f"{k}:{n}" for k, n in sorted(counts.items())),
        "not_killed": "; ".join(notable)[:1500],
    }


def _mutants_survived(review: AgenticReview) -> int:
    return _executed(review, lambda outcome: outcome.mutants_survived)


def _unread_clause(review: AgenticReview, scrub: Callable[[str], str]) -> str:
    unread = _unread_paths(review)
    if not unread:
        return ""
    shown = unread[:20]
    listed = ", ".join(
        quote_untrusted(path, QUOTED_CHARS, scrub=scrub) for path in shown
    )
    more = "" if len(unread) <= 20 else f", and {len(unread) - 20} more"
    noun = "file" if len(unread) == 1 else "files"
    return (
        f" {len(unread)} changed {noun} not read in full, highest risk first: "
        f"{listed}{more}."
    )


def _delta_lines(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The delta review's citation line and its controller note (#702):
    which review this one builds on, and anything that fell back. Empty
    on a full review."""
    if not review.delta_from:
        return []
    lines = ["", f"Delta review: builds on the review of `{review.delta_from[:12]}`."]
    if review.delta_note:
        # Quoted like every other model-adjacent field (round-3 review
        # of #748, a8): today's notes are controller text, but a future
        # note composer must not become the one field that bypasses the
        # discipline.
        lines.append(quote_untrusted(review.delta_note, QUOTED_CHARS, scrub=scrub))
    return lines


def _decision_line(decision: LensDecision, scrub: Callable[[str], str]) -> str:
    """One decisions-section bullet: the decision and its reason, the
    delta-citation flag when it fired on a reuse, and the reused lens's
    D73 re-assessment outcome (round-1 review of #760) -- recorded on the
    same surfaces the decision travels."""
    line = (
        f"- {quote_untrusted(decision.lens, QUOTED_CHARS, scrub=scrub)}: "
        f"{'reused' if decision.reuse else 're-ran'} -- "
        f"{quote_untrusted(decision.reason, QUOTED_CHARS, scrub=scrub)}"
    )
    if decision.reuse and decision.flagged:
        line += " (its earlier findings cite files the incremental diff touches)"
    if decision.reassess_note:
        line += (
            f"; {'re-assessed' if decision.reassessed else 're-assessment not run'}: "
            f"{quote_untrusted(decision.reassess_note, QUOTED_CHARS, scrub=scrub)}"
        )
    return line


def _delta_sections(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The sections a delta review can add, in order: the per-lens
    decisions (D83), then the prior findings the new commits fixed --
    each with its stated reason -- then the prior findings carried
    without a verified re-anchored quote. Each is empty when nothing
    backs it, and the carried findings that DID re-anchor are in the
    findings section above, tagged `carried`."""
    lines: list[str] = []
    if review.lens_decisions:
        lines += [
            "",
            "## Lens decisions (delta review)",
            "",
            *(_decision_line(decision, scrub) for decision in review.lens_decisions),
        ]
    if review.resolved:
        lines += [
            "",
            "## Resolved by the new commits",
            "",
            *(
                f"- **{identifier}** "
                f"{quote_untrusted(str(finding.location), QUOTED_CHARS, scrub=scrub)}: "
                f"{quote_untrusted(finding.finding, QUOTED_CHARS, scrub=scrub)}. "
                f"Reason, quoted: {quote_untrusted(reason, QUOTED_CHARS, scrub=scrub)}"
                for identifier, reason, finding in review.resolved
            ),
        ]
    if review.carried_unverified or review.carried_raw:
        lines += [
            "",
            "## Carried, not re-verified",
            "",
            *(
                f"- **{identifier}** "
                f"{quote_untrusted(str(finding.location), QUOTED_CHARS, scrub=scrub)}: "
                f"{quote_untrusted(finding.finding, QUOTED_CHARS, scrub=scrub)}"
                for identifier, finding, _lens in review.carried_unverified
            ),
            *(
                f"- {quote_untrusted(line, QUOTED_CHARS, scrub=scrub)}"
                for line in review.carried_raw
            ),
        ]
    return lines


def _finding_line(
    f: MintedFinding,
    scrub: Callable[[str], str],
    merge: MergeResult | None = None,
    suggest_fixes: bool = False,
) -> str:
    x = f.finding
    tags = [
        x.severity.value,
        x.valence.value,
        f"route: {x.route.value}",
        x.attribution.value,
    ]
    # An optional lens's finding says so after the controller's own tags,
    # so the severity stays the bracket's first (or, carried, second) tag
    # that the post's parsers read.
    optional = f", {OPTIONAL_TAG}" if f.advisory else ""
    if f.carried:
        # A carried finding's route and attribution are the carry-forward's
        # reconstruction, not this review's judgment; the tag says where
        # the finding came from instead (issue #702).
        return (
            f"- **{f.id}** [carried, {x.severity.value}{optional}] "
            f"{quote_untrusted(str(x.location), QUOTED_CHARS, scrub=scrub)} "
            f"({quote_untrusted(_attribution(f), QUOTED_CHARS, scrub=scrub)}): "
            f"{quote_untrusted(x.finding, QUOTED_CHARS, scrub=scrub)}"
            f"{_also_cited(f, scrub)}"
            f"{_merge_annotation(f, merge, scrub)}"
        )
    if f.source == QuoteSource.REMOVED.value:
        tags.append(f.source)
    elif f.source == QuoteSource.HEAD_NEAR.value:
        tags.append(drift_label(f.drift))
    if f.advisory:
        tags.append(OPTIONAL_TAG)
    text = (
        f"- **{f.id}** [{', '.join(tags)}] "
        f"{quote_untrusted(str(x.location), QUOTED_CHARS, scrub=scrub)} "
        f"({_attribution(f)}): {quote_untrusted(x.finding, QUOTED_CHARS, scrub=scrub)}. "
        f"Fix: {quote_untrusted(x.fix, QUOTED_CHARS, scrub=scrub)}"
    )
    suggestion = quote_code(x.suggestion, QUOTED_CHARS * 4, scrub=scrub)
    if suggest_fixes and x.suggestion and suggestion != "``":
        text += f". Suggestion: {suggestion}"
    if x.evidence:
        text += (
            f". Evidence: {quote_untrusted(x.evidence, EVIDENCE_CHARS, scrub=scrub)}"
        )
    if x.siblings:
        text += f". Siblings: {quote_untrusted(x.siblings, QUOTED_CHARS, scrub=scrub)}"
    return text + _also_cited(f, scrub) + _merge_annotation(f, merge, scrub)


def _also_cited(f: MintedFinding, scrub: Callable[[str], str]) -> str:
    """The merged-away members' kept citations (D1210), appended to the
    representative's line as two spans: the members' own locations,
    which the poster's stale-thread report reads as still covered, and
    each member's id with its own statement, so one defect two lenses
    anchored at different lines reads as one finding with every line
    either cited. Empty when the merge kept no citation beside the
    finding's own."""
    if not f.also_cited:
        return ""
    where = ", ".join(str(c.location) for c in f.also_cited)
    said = "; ".join(f"{c.id}: {c.finding}" for c in f.also_cited)
    cap = QUOTED_CHARS * len(f.also_cited)
    return (
        f". Also cited at: {quote_untrusted(where, cap, scrub=scrub)}"
        f". Also reported: {quote_untrusted(said, cap, scrub=scrub)}"
    )


def _merge_section(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The draft's Synthesis merge section, when the review ran a
    merge/verify call; empty otherwise, so a review with no findings (no
    call) reads exactly as it did before the step existed."""
    if review.merge is None:
        return []
    return _merge_lines(review, scrub)


def _omission_and_secret_lines(
    review: AgenticReview, scrub: Callable[[str], str]
) -> list[str]:
    """The controller's own findings sections: the context the review
    could not gather whole, and the possible committed secrets in the diff
    and in what the tools read (`merged_secrets`)."""
    lines: list[str] = []
    if review.context_omissions:
        lines += ["", "## Context omissions", ""]
        lines += [
            f"- {quote_untrusted(item.source, scrub=scrub)} "
            f"({quote_untrusted(item.limit, scrub=scrub)}): "
            f"{quote_untrusted(item.detail, scrub=scrub)}"
            for item in review.context_omissions
        ]
    if review.secrets:
        lines += ["", "## Possible committed secrets (controller findings)", ""]
        lines += [_secret_line(s, scrub) for s in review.secrets]
    return lines


def _merge_annotation(
    f: MintedFinding, merge: MergeResult | None, scrub: Callable[[str], str]
) -> str:
    """What the merge call recorded against one finding, appended to its
    draft line and quoted as data: the ids merged away under it -- the
    merged findings' defect stands represented here -- and every
    downgrade or drop proposal with its stated reason. A proposal never
    removes a finding or lowers the verdict (D73's rule); it is the
    reviewer's stated judgment, readable beside the finding it judges.
    Empty when the review ran no merge call, or its reply did not
    reconcile -- an unmerged set carries no annotations to mistrust."""
    if merge is None or not merge.applied:
        return ""
    parts = []
    away = merged_away(f, merge)
    if away:
        parts.append(f"merged: {', '.join(away)}")
    parts.extend(proposals_on(f, merge))
    if not parts:
        return ""
    return f" Merge: {quote_untrusted('; '.join(parts), QUOTED_CHARS, scrub=scrub)}"


def _merge_lines(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The draft's Synthesis merge section: the applied call's note, or
    the refusal or mismatch that left the findings unmerged, quoted as
    data -- a reply the controller could not reconcile is model output,
    and its text never travels as prose."""
    merge = review.merge
    assert merge is not None
    if not merge.applied:
        return [
            "",
            "## Synthesis merge",
            "",
            (
                "NOT applied: "
                + quote_untrusted(merge.note, QUOTED_CHARS, scrub=scrub)
                + " The findings stand unmerged, and the review is incomplete."
            ),
        ]
    # The applied note is controller text -- the counts the reply's
    # reconciled proposals produced -- so it reads as prose, like the
    # ceiling note does. `_with_merge` quotes the one part that is not, the
    # fault that cost the call its tools.
    return ["", "## Synthesis merge", "", merge.note]


def _attribution(f: MintedFinding) -> str:
    """The finding's lens attribution as the draft shows it: its own
    lens, or every lens a dedupe cluster carries (issue #822), so a
    defect two lenses reported reads as reported by two."""
    return ", ".join(f.lenses) if f.lenses else f.lens


def _secret_line(s: BridgeSecret, scrub: Callable[[str], str]) -> str:
    where = (
        quote_untrusted(f"{s.path}:{s.line}" if s.line else s.path, scrub=scrub)
        if s.path
        else "an unlocated result"
    )
    # `service_run` reads the kind off this line: the post carries what the
    # diff scan located, and leaves out what only a tool met, which may sit
    # on a line the PR never shows. So the first three kinds are for an
    # `in_diff` hit alone, and the last two for a tool's.
    if s.in_diff:
        kind = "pre-existing, in the diff" if s.preexisting else "introduced"
        if s.removed:
            kind = "removed, in the diff"
    else:
        kind = (
            "pre-existing"
            if s.preexisting
            else "in a changed file, not found by the diff scan"
        )
    return f"- possible committed secret ({s.label}) in {where}, {kind}; rotate if real"


def _lens_line(
    r: LensResult, scrub: Callable[[str], str], recovered_by: int | None = None
) -> str:
    """One coverage-section ledger line. `recovered_by` is the index of the
    same lens's clean run when this entry's failure does not block coverage
    (#692): the note is controller text appended last, outside the quoted
    reason, so a quoted reason cannot carry it (the service report reads
    the marker off the line's end)."""
    head = f"- L{r.index} {r.lens}: **{r.state.value}**"
    if r.outcome is None:
        line = f"{head}; {quote_untrusted(r.reason, QUOTED_CHARS, scrub=scrub)}"
    else:
        line = f"{head}; " + "; ".join(_lens_line_parts(r, scrub))
    if r.reprovision_note:
        note = r.reprovision_note.removeprefix(NOT_REPROVISIONED)
        skipped = note != r.reprovision_note
        line += "; re-provision skipped: " if skipped else "; re-provisioned: "
        line += quote_untrusted(note, QUOTED_CHARS, scrub=scrub)
    if recovered_by is not None:
        line += f"; {recovered_note(recovered_by)}"
    return line


def _lens_line_parts(r: LensResult, scrub: Callable[[str], str]) -> list[str]:
    o = r.outcome
    assert o is not None
    parts = [
        f"body sha256 {r.body_sha256}",
        f"attestation: {o.attestation.value}",
        f"{r.attempts} attempt(s)",
        f"{o.turns} turn(s)",
        f"{len(o.tools)} tool call(s)",
    ]
    reasons = retry_reasons(o)
    if reasons:
        parts.append("; ".join(reasons))
    if r.escalated:
        parts.append("escalated: the retry also failed")
    if r.retry_pending:
        parts.append("its retry did not run before the review ended")
    if r.reassess_note:
        parts.append(f"re-assessment: {r.reassess_note}")
    if o.noted_tools:
        # The timeout policy (Brandon's Nov 26 decision): a model-chosen
        # exec that ran past its own clock is the cost of exploring --
        # named here, never a partial-lens cause. The attestation's own
        # tuple is the one source of truth (round 1 of #867): the draft
        # renders exactly what the ledger carries, never a recount of
        # the tool log.
        names = " and ".join(sorted(set(o.noted_tools)))
        parts.append(
            f"{names} exploration call(s) timed out (noted; the tool stayed available)"
        )
    if o.timed_out_tools:
        # The timeout policy's lens-scoped half (issue #940, Brandon's
        # Dec 1 decision): the lens command that ran past its own clock
        # is named here, and the lens's own state stays partial -- its
        # verdict does not stand. The attestation's tuple is the one
        # source of truth, as with `noted_tools`.
        names = " and ".join(sorted(set(o.timed_out_tools)))
        parts.append(f"{names} timed out (the lens stayed partial)")
    repairs = o.nudges.count("quote-repair")
    if repairs:
        parts.append(f"{repairs} quote-repair turn(s)")
    if "zero-call" in o.nudges:
        # The zero-call nudge fires at most once per attempt, so no
        # count is carried: the label names the turn the ledger records.
        parts.append("a zero-call nudge turn")
    if "second-look" in o.nudges:
        parts.append("a second-look turn")
    corrections = sum(1 for c in o.findings if c.source is QuoteSource.HEAD_NEAR)
    if corrections:
        parts.append(f"{corrections} citation(s) corrected")
    if o.dropped:
        parts.append(f"{len(o.dropped)} finding(s) dropped")
    if o.diff_prefix:
        parts.append(o.diff_prefix)
    if o.page_masks:
        parts.append(o.page_masks)
    if o.detail:
        parts.append(
            f"detail {quote_untrusted(readable_detail(o.detail), QUOTED_CHARS, scrub=scrub)}"
        )
    return parts


def _reassess_sections(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The two sections a re-assessment (D73) can add to the draft, in
    order: the findings dropped for an unknown severity -- the lens's own
    run's and a re-assessment's alike -- and the prior findings a
    re-assessment withdrew or revised. Each section is empty when nothing
    backs it."""
    return [*_dropped_lines(review, scrub), *_withdrawn_lines(review, scrub)]


def _dropped_lines(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The draft's dropped-findings section, or an empty list when no
    finding was dropped for an unknown severity."""
    dropped = _dropped_notes(review)
    if not dropped:
        return []
    return [
        "",
        "## Dropped findings (left out of this review)",
        "",
        *("- " + quote_untrusted(note, QUOTED_CHARS, scrub=scrub) for note in dropped),
    ]


def _dropped_notes(review: AgenticReview) -> tuple[str, ...]:
    """The findings dropped for an unknown severity: the lens runs' own,
    then those of the reused lenses' re-assessments, which are no entry in
    `review.lenses` and ride on their decisions, then the carry-forward
    reply's (issue #680)."""
    return (
        *(
            note
            for result in review.lenses
            if result.outcome is not None
            for note in result.outcome.dropped
        ),
        *(note for decision in review.lens_decisions for note in decision.dropped),
        *review.carried_dropped,
    )


def _withdrawn_count(review: AgenticReview) -> int:
    """The status line's withdrawn count (round-1 review of #731, M2c):
    the prior findings a re-assessment annotated -- proposed withdrawals
    and revisions alike -- since a pipeline gating on the status line must
    see that prior findings were re-judged, not only that new ones were
    added. A withdrawal removes nothing (M2), so the count is an
    annotation count, never a deletion count. A reused lens's D73
    re-assessment (round-1 review of #760) annotates the same way, on the
    decision, so its annotations count here too."""
    return sum(len(result.withdrawn) for result in review.lenses) + sum(
        len(decision.withdrawn) for decision in review.lens_decisions
    )


def _withdrawn_lines(review: AgenticReview, scrub: Callable[[str], str]) -> list[str]:
    """The draft's withdrawn-findings section (D73), or an empty list when
    no re-assessment withdrew or revised anything: what the finding was,
    the stated reason the newer evidence showed it wrong, and, for a
    revision, the finding that replaced it. A reused lens's annotations
    (round-1 review of #760) ride on its decision and join the section."""
    pairs: list[tuple[LensResult | LensDecision, Withdrawn]] = [
        (result, w) for result in review.lenses for w in result.withdrawn
    ]
    pairs += [
        (decision, w) for decision in review.lens_decisions for w in decision.withdrawn
    ]
    if not pairs:
        return []
    return [
        "",
        "## Withdrawn findings (re-assessed with newer evidence)",
        "",
        *(_withdrawn_line(source, w, scrub, review) for source, w in pairs),
    ]


def _withdrawn_line(
    source: LensResult | LensDecision,
    w: Withdrawn,
    scrub: Callable[[str], str],
    review: AgenticReview,
) -> str:
    """One annotated prior finding (D73): what it was, the stated reason
    the newer evidence changed its judgment, and, for a revision, what the
    revision proposes -- so a reader can tell a finding was re-judged and
    not lost. A withdrawal removes nothing (round-1 review of #731, M2),
    so the verb is a proposal; a revision that took the prior's place says
    what stands now, and one that only lowers a Blocker's or a Major's
    severity says the higher severity still counts. Every value here is
    model-written or PR-written text, so it is quoted as data."""
    if w.replacement is None:
        return (
            f"- {source.lens} proposes withdrawing "
            f"{quote_untrusted(str(w.finding.location), QUOTED_CHARS, scrub=scrub)}: "
            f"{quote_untrusted(w.finding.finding, QUOTED_CHARS, scrub=scrub)} "
            f"[{w.finding.severity.value}]. Reason, quoted: "
            f"{quote_untrusted(w.reason, QUOTED_CHARS, scrub=scrub)}"
        )
    if w.replaced:
        text = (
            f"- {source.lens} revises "
            f"{quote_untrusted(str(w.finding.location), QUOTED_CHARS, scrub=scrub)}: "
            f"{quote_untrusted(w.finding.finding, QUOTED_CHARS, scrub=scrub)} "
            f"[{w.finding.severity.value}]. Reason, quoted: "
            f"{quote_untrusted(w.reason, QUOTED_CHARS, scrub=scrub)}"
        )
        if w.replacement.verified:
            return (
                text
                + f". Revised finding: {_finding_id(source, w.replacement, review)}"
            )
        return text + ". The revised finding did not verify; see Not verified"
    lowered = w.replacement.finding.severity.rank > w.finding.severity.rank
    head = (
        f"- {source.lens} proposes revising "
        f"{quote_untrusted(str(w.finding.location), QUOTED_CHARS, scrub=scrub)}: "
        f"{quote_untrusted(w.finding.finding, QUOTED_CHARS, scrub=scrub)} "
        f"[{w.finding.severity.value}] down to "
        f"{w.replacement.finding.severity.value}. Reason, quoted: "
        f"{quote_untrusted(w.reason, QUOTED_CHARS, scrub=scrub)}"
        if lowered
        else (
            f"- {source.lens} proposes revising "
            f"{quote_untrusted(str(w.finding.location), QUOTED_CHARS, scrub=scrub)}: "
            f"{quote_untrusted(w.finding.finding, QUOTED_CHARS, scrub=scrub)} "
            f"[{w.finding.severity.value}]. Reason, quoted: "
            f"{quote_untrusted(w.reason, QUOTED_CHARS, scrub=scrub)}"
        )
    )
    if lowered and w.replacement.verified:
        return (
            head
            + ". The higher severity still counts; the revised finding, quoted: "
            + quote_untrusted(w.replacement.finding.finding, QUOTED_CHARS, scrub=scrub)
        )
    if lowered:
        return (
            head
            + ". The higher severity still counts; the revised finding did not verify."
        )
    return (
        head
        + ". The revised finding did not verify ("
        + quote_untrusted(w.replacement.problem, QUOTED_CHARS, scrub=scrub)
        + "), so the prior finding stands."
    )


def _finding_id(
    source: LensResult | LensDecision,
    checked: CheckedFinding,
    review: AgenticReview,
) -> str:
    """The minted id of one of the source's effective findings, found by
    identity: `effective_outcome` puts the replacement's own object in the
    composed outcome, so the same object the withdrawal carries is in the
    list the ids were minted over. A reused lens's decision (round-1
    review of #760) composes its replacements into the review's findings
    directly, keeping the carried label's id, so the id is found there."""
    if isinstance(source, LensResult):
        findings = () if source.outcome is None else source.outcome.findings
        for n, held in enumerate(findings, 1):
            if held is checked:
                return f"L{source.index}-F{n}"
        return "a finding this draft does not list"
    for minted in review.findings:
        if minted.finding is checked.finding:
            return minted.id
    return "a finding this draft does not list"
