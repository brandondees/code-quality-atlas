# SPDX-License-Identifier: MIT
"""Operator entry point: `python -m atlas_reviewer
{review,agentic-review,sweep,eval,eval-parity,eval-bench,bench-export-reviewbench,bench-fetch,bench-probe,probe-runner}`.

`review --dry-run` needs no credentials and no network: GitHub is a fixture
directory, the runner is the in-memory fake, the provider is offline.
Live mode reads credentials from the environment variables named below and
hands each one only to the adapter that needs it. Live model inference is
off unless `--provider openrouter --allow-live-inference` are both given.

Every live command records lifecycle telemetry (`atlas_reviewer.telemetry`)
to a JSONL file: `--events PATH`, or by default
`<state dir>/telemetry/<command>-<UTC time to the microsecond>-<random>.jsonl`,
named only once the review lock is held. A dry run writes one only when
`--events` is given. Event text, the probe report and stderr pass through
a redactor holding every credential value from the environment and every
installation token minted during the run.
"""

from __future__ import annotations

import argparse
import fcntl
import io
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TextIO

from atlas_reviewer import audit_fixture, repo_audit, skip_causes
from atlas_reviewer.aacr import parse_row as aacr_parse_row
from atlas_reviewer.agentic_config import ENV as AGENTIC_ENV
from atlas_reviewer.approval import (
    ENV_PREAPPROVED_TEST_COMMANDS,
    CommandProposal,
    PreApproved,
    preapproved_commands,
)
from atlas_reviewer.attestation import AttemptLedger
from atlas_reviewer.attribution import Attribution
from atlas_reviewer.bench_fetch import (
    VERSIONS as AACR_VERSIONS,
)
from atlas_reviewer.bench_fetch import (
    fetch_dataset as bench_fetch_dataset,
)
from atlas_reviewer.bench_fetch import (
    supplied_revision as bench_supplied_revision,
)
from atlas_reviewer.bench_judge import (
    JUDGE_OUTPUT_TOKENS,
    OpenRouterJudge,
    ScriptedJudge,
    planned_judge_prompts,
)
from atlas_reviewer.bench_judge import (
    vendor_metric as bench_vendor_metric,
)
from atlas_reviewer.bench_key import (
    BenchRow,
    before_first_remark,
    other_head_reason,
)
from atlas_reviewer.bench_key import (
    load_rows as bench_load_rows,
)
from atlas_reviewer.bench_score import GATE_POLICY
from atlas_reviewer.bench_score import report as bench_report
from atlas_reviewer.bench_score import run_from_parity as bench_run_from_parity
from atlas_reviewer.bench_score import score_run as bench_score_run
from atlas_reviewer.bench_verify import (
    planned_verify_prompt,
)
from atlas_reviewer.bench_verify import (
    verify_rows as bench_verify_rows,
)
from atlas_reviewer.bridge_staging import (
    BRIDGE_ROOT,
    SourceTrees,
    fetch_sources,
)
from atlas_reviewer.budget import (
    BUDGET_CEILING_USD,
    MAX_CALLS_CEILING,
    CallLimits,
    DailySpend,
    ReviewBudget,
    input_token_bound,
    worst_case_usd,
)
from atlas_reviewer.cache_stats import CacheSession
from atlas_reviewer.call_facts import (
    ServedCall,
    clear_usage_sink,
    note_usage_sink,
)
from atlas_reviewer.ci_block import ci_block
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.committed_secrets import scan_diff
from atlas_reviewer.controller import (
    DEFAULT_DIFF_CHARS_PER_CALL,
    MAX_MODEL_CALLS,
    Deps,
    ReviewConfig,
    run_review,
)
from atlas_reviewer.conversation import (
    SOURCE as CONVERSATION_SOURCE,
)
from atlas_reviewer.conversation import (
    ConversationBudget,
    build_conversation,
    fetch_remarks,
    guidelines_blocks,
    picker_block,
    review_context,
)
from atlas_reviewer.coordinator import (
    NONCE_BYTES,
    AgenticReview,
    LensState,
    _entries_by_lens,
    _first_limit_stop,
    endpoint_class,
    first_turn,
    limits_for_lens,
    model_for_lens,
    render_draft,
    review_lenses,
    synthesize,
)
from atlas_reviewer.credentials import secret_values
from atlas_reviewer.delta import (
    CARRY_TARGET_PREFIX,
    DeltaScope,
    delta_block,
    delta_scope,
    prior_reviewed_head,
    unchanged_diff_scope,
)
from atlas_reviewer.dependency_advisories import FENCE_OVERHEAD as ADVISORIES_FENCE
from atlas_reviewer.dependency_advisories import Lookup as AdvisoryLookup
from atlas_reviewer.dependency_advisories import Post as AdvisoryPost
from atlas_reviewer.dependency_advisories import advisories_block, pinned_versions
from atlas_reviewer.dependency_advisories import enabled as advisories_enabled
from atlas_reviewer.dependency_advisories import lookup_bounded as advisory_lookup
from atlas_reviewer.dependency_advisories import transport_post as advisory_transport
from atlas_reviewer.diffs import PathRanks, diff_file_paths, diff_paths
from atlas_reviewer.domain import (
    _REPO,
    CleanupStatus,
    InvalidEventError,
    Omission,
    PrEvent,
    RunnerReport,
    RunnerStatus,
    SourceKey,
    SourceKind,
)
from atlas_reviewer.draft import telemetry_section
from atlas_reviewer.egress import TenantEndpointTransport
from atlas_reviewer.eval_harness import EvalFormatError, load_directory
from atlas_reviewer.evidence import PullInfo, Remark, parse_pull
from atlas_reviewer.fakes import FakeSprites, MemoryLedger
from atlas_reviewer.fleet import ReviewFleet
from atlas_reviewer.funding import (
    ENV_SELF_TEST_KEYS,
    KIND_OPENCODE_GO,
    KIND_OPENROUTER,
    filter_allows,
    funding_byok,
    go_usage_probe,
    noted_funding_source,
)
from atlas_reviewer.gather import Collected, pr_commits
from atlas_reviewer.github_api import GitHubClient
from atlas_reviewer.github_auth import (
    OPTIONAL_READS,
    READ_PERMISSIONS,
    AppInstallationTokens,
    normalize_pem_key,
)
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.grounding import (
    grounding_backing,
    listing_completeness,
    out_of_time_notes,
)
from atlas_reviewer.harness import SkillBundleHarness, load_bundle
from atlas_reviewer.history_source import (
    HISTORY_PHASE,
    HistoryBundle,
    bundle_from_repository,
    fixture_history,
)
from atlas_reviewer.http import (
    DEFAULT_MAX_BYTES,
    UrllibStreamingTransport,
    UrllibTransport,
    usable_key,
)
from atlas_reviewer.installation_store import TenantCredentials
from atlas_reviewer.instrumented import InstrumentedGitHub
from atlas_reviewer.interpreter import TrustedPython
from atlas_reviewer.keepalive import SOCKET_PATH
from atlas_reviewer.ledger import (
    FileLedger,
    ReviewInProgressError,
    make_private_dirs,
    single_review_lock,
)
from atlas_reviewer.lens_contract import LineRange, Location, finding_message
from atlas_reviewer.lens_loop import (
    ROUTINE_FRAMING,
    SIBLING_FRAMING,
    AgenticLimits,
    FinalReply,
    LensModel,
    PickerSpend,
    TurnRequest,
    input_room_tokens,
    spend_for_picker,
)
from atlas_reviewer.lens_script import (
    LensScript,
    LensScriptError,
    LensScriptModel,
    load_lens_script,
)
from atlas_reviewer.lenses import (
    LensChoice,
    LensLibrary,
    LensPlan,
    LensStatus,
    plan_agentic_lenses,
)
from atlas_reviewer.linked_issues import left_out_note, linked_issues_block
from atlas_reviewer.local_runner import LocalSprites, LocalTasks
from atlas_reviewer.merge_verdict import (
    DEFAULT_MAX_LINES as DEFAULT_MERGE_MAX_LINES,
)
from atlas_reviewer.merge_verdict import SENSITIVE as SENSITIVE_CHECK
from atlas_reviewer.merge_verdict import Check, has_binary_section
from atlas_reviewer.merge_verdict import decide as decide_merge
from atlas_reviewer.merge_verdict import gather as gather_merge_checks
from atlas_reviewer.model_tier import (
    ENV_READING_PASS_MODEL,
    TIER_WALL_ENV,
    ChangedFile,
    TierChoice,
    TierScale,
    choose_tier,
    price_factor,
    tier_wall_factors,
)
from atlas_reviewer.notes import quote_untrusted
from atlas_reviewer.openrouter import (
    ENV_KEY_CEILING_USD,
    MODEL_ID,
    OpenRouterProvider,
    _is_configured_model,
    model_route,
)
from atlas_reviewer.parity_key import (
    KEY_DIR,
    ParityRun,
    load_key,
    load_run,
    load_runs,
    score_parity,
)
from atlas_reviewer.picker import (
    GENERALIST_LENS,
    ISSUE_LENS,
    Depth,
    LensPreferences,
    LensSelection,
    picker_instructions,
    select_agentic_lenses,
    shape_facts,
)
from atlas_reviewer.ports import (
    BACKEND_SPRITES1,
    BACKEND_SPRITES2,
    EXIT_HEAD_MOVED,
    EXIT_SOURCE_REFUSED,
    EXIT_SOURCE_TOO_LARGE,
    KEY_AUTH_REFUSED,
    BoundaryError,
    Clock,
    GitHubReader,
    HeadMovedError,
    KeyRefusedError,
    ModelProvider,
    NotFoundError,
    PickRequest,
    ResponseTooLargeError,
    SourceRefusedError,
    SourceTooLargeError,
    SpritesApi,
    context_target,
)
from atlas_reviewer.pricing import PricingUnknownError
from atlas_reviewer.prompt import Prompt, RepoText, UntrustedBlock
from atlas_reviewer.providers import OfflineProvider
from atlas_reviewer.quotes import read_sources
from atlas_reviewer.reassess import REASSESS_TARGET_PREFIX, snapshot_digest
from atlas_reviewer.redact import TRUNCATION_MARKER, Redactor
from atlas_reviewer.repo_config import (
    MAX_CHECKED_BYTES,
    REVIEW_MD,
    LensPreferencesRead,
    RepoConfig,
    parse_run_proposals,
    parse_setup_commands,
    read_repo_config,
)
from atlas_reviewer.retry import RetryingTransport
from atlas_reviewer.review_mode import DEEP, choose_mode, operator_mode_cap
from atlas_reviewer.review_wide import (
    DEFAULT_REVIEW_CEILING_USD,
    InstallationLimits,
    derive_review_wide,
    installation_limits,
    operator_repo_ceiling_max,
    operator_review_wall_max,
    pick_ceiling,
    pick_wall,
)
from atlas_reviewer.reviewbench import load_fixture_heads as reviewbench_heads
from atlas_reviewer.reviewbench import load_manifest as reviewbench_manifest
from atlas_reviewer.reviewbench import load_run_files as reviewbench_runs
from atlas_reviewer.reviewbench import write_exports as reviewbench_write
from atlas_reviewer.risk_policy import (
    RiskAssessment,
    assess_risk_from_diff,
    ci_bypass_decision,
    diff_line_counts,
    org_ci_bypass,
)
from atlas_reviewer.rounds import PRIOR_ROUND_CHARS, RoundLog
from atlas_reviewer.runner import (
    DEFAULT_TOOLS,
    FIRST_FRAME_BUDGET_S,
    MEMORY_LIMIT_MB,
    SETUP_FILE_MAX_BYTES,
    TOOLCHAIN_ROOT,
    TRIVIAL_TOOL,
    CreateRefusedError,
    Diagnostic,
    ProbeOutcome,
    RunnerJob,
    Session,
    SetupSpec,
    Swept,
    ToolAbsent,
    ToolRan,
    ToolResult,
    event_runner_name,
    probe_concurrently,
    probe_runner,
    refused_archive,
    run_disposable,
    run_joined,
    run_session,
    runner_name,
    runners_named,
    sweep,
)
from atlas_reviewer.snapshot import (
    GhApiReader,
    SnapshotFetchError,
    SnapshotSpec,
    checkout_git_env,
    collect_ci,
    fetch_snapshot,
    git_ancestors,
    git_bundle,
    git_cutoff,
    git_diff,
    git_diff_path_count,
    git_ensure_commit,
    resolve_commits,
    select_before,
    utc_z,
    write_snapshot,
)
from atlas_reviewer.source_archive import UnpackLimits
from atlas_reviewer.source_limits import source_limits
from atlas_reviewer.sprites2 import Sprites2Client
from atlas_reviewer.sprites_api import RUNNER_PREFIX, SpritesClient
from atlas_reviewer.stops import raise_if_stopped
from atlas_reviewer.telemetry import (
    ERROR,
    OK,
    Event,
    EventSink,
    JsonlSink,
    Telemetry,
)
from atlas_reviewer.tenant_provider import (
    ENV_TENANT_BASE_URL,
    ENV_TENANT_MODEL,
    ENV_TENANT_MODEL_KEY,
    TenantEndpointProvider,
    TenantLensModel,
    tenant_environment,
)
from atlas_reviewer.tool_model import OpenRouterLensModel
from atlas_reviewer.toolchain import (
    TOOLCHAIN_ARCHIVE_MAX_BYTES,
    SubprocessBake,
    ToolchainArchive,
    bake_toolchain,
    decide_toolchain,
)
from atlas_reviewer.touch_map import FENCE_OVERHEAD as TOUCH_MAP_FENCE
from atlas_reviewer.touch_map import enabled as touch_map_enabled
from atlas_reviewer.touch_map import touch_map_block
from atlas_reviewer.tracing import (
    BODIES,
    ENDPOINT,
    HEADERS,
    TelemetrySpanSink,
    acquire_shared,
    export_plan,
    opening_trace,
    release_shared,
    shared_trace,
    shutdown_shared,
    validate_export,
)
from atlas_reviewer.verdict import ReviewEvent, Verdict

ENV_APP_ID = "ATLAS_GITHUB_APP_ID"
ENV_APP_KEY = "ATLAS_GITHUB_APP_PRIVATE_KEY"
ENV_INSTALLATION_ID = "ATLAS_GITHUB_INSTALLATION_ID"
# A read-only installation token minted by the webhook parent. When it is
# set, the review does not read the App private key.
ENV_INSTALLATION_TOKEN = "ATLAS_GITHUB_INSTALLATION_TOKEN"
ENV_INSTALLATION_TOKEN_FILE = "ATLAS_GITHUB_INSTALLATION_TOKEN_FILE"
ENV_SPRITES_TOKEN = "ATLAS_SPRITES_TOKEN"
ENV_SPRITES2_TOKEN = "ATLAS_SPRITES2_TOKEN"
ENV_SPRITES_BACKEND = "ATLAS_SPRITES_BACKEND"
# The adapter families behind the one `SpritesApi` port. The default is
# the Sprites 1 organization the service has always run on; `sprites2`
# selects the beta organization's adapter (the fork-based review flow
# selects on the same variable), so switching back is configuration,
# not a code deploy.
ENV_OPENROUTER_KEY = "ATLAS_OPENROUTER_API_KEY"
ENV_STATE_DIR = "ATLAS_REVIEWER_STATE_DIR"
# The baked toolchain archive's path on the controller host (issue #819,
# D95's archive stand-in): unset, every review runs the declared setup
# phase exactly as before.
ENV_TOOLCHAIN_ARCHIVE = "ATLAS_TOOLCHAIN_ARCHIVE"
DEFAULT_STATE_DIR = Path(".atlas-reviewer-state")
PROVIDER_CHOICES = ("offline", "openrouter", "tenant")
# The probe's own dollar ceiling on the judge's and the verify step's
# spend: --probe-ceiling-usd over the env over the decided default. The
# planned calls' worst case is priced against it before the first one is
# sent, and it is enforced across the two steps as they run: the judge's
# own budget caps at it, and the verify step's budget caps at what the
# ceiling has left after the judge's calls settle -- a ceiling the
# judge's calls spent past the verify step's plan reports the verify step
# as not run, the judge's paid results staying in the report. The default
# is the figure the agentic review itself is bounded at: the plan's
# dollars are reservation dollars -- each planned call priced at the
# output cap the step is sized to (below), the way every reservation here
# is priced -- not a forecast of the actual bill, so the default covers
# one pull request's judge and verify reservations with room while the
# actual spend sits far below it.
ENV_PROBE_CEILING_USD = "ATLAS_PROBE_CEILING_USD"
DEFAULT_PROBE_CEILING_USD = Decimal("10.00")
# A probe call's output cap is its reservation (issue #1148). Priced at
# the model's whole default output cap, a call reserved dollars where the
# run spent cents, and a probe whose real cost fit a small ceiling was
# refused as over it. The verify step's merge call is therefore sized to
# an estimate: the observed per-reply figure is a working estimate, not a
# measurement (no token log is committed, and the issue's report of
# planned reservations of $0.62-$4.01 a PR against cents spent is the
# only evidence), times the rows it judges, times the headroom, never
# below the floor, which stays well above one short verdict so a reply
# with some reasoning is not cut off. The judge's calls are not sized by
# these: the live judge sends the vendor's 3000-token cap as its
# `max_tokens` (#1147), so its step is sized to `JUDGE_OUTPUT_TOKENS` and
# the plan and reservation price what the request carries. The probe
# prints the per-call spend it observed so the estimate can be corrected.
PROBE_JUDGE_OBSERVED_OUTPUT_TOKENS = 300
PROBE_JUDGE_HEADROOM = 2
PROBE_JUDGE_OUTPUT_FLOOR_TOKENS = 1_024
# One retry allowance per planned call: the step budget's call cap is the
# planned count times one plus this, and each completion's attempts are
# bounded at one plus this, so one call's burst of retryable failures
# cannot spend a later planned call's slots.
RETRY_ALLOWANCE_PER_CALL = 1

EXIT_OK, EXIT_USAGE, EXIT_BOUNDARY, EXIT_INCOMPLETE = 0, 2, 3, 4
EXIT_CHANGES_REQUESTED = 5
# The eval run's own: a served response's provider sat outside the
# route's pin (`eval-run --usage-log`'s guard). Not a review result --
# the run's own exit still carries that -- and distinct from the review
# codes and the boundary error, so the kit reads it as a failed run
# whose evidence cannot be trusted for the provider's row.
EXIT_OFF_ROUTE = 6
# The review finished but its draft could not be written to `--out`. It
# outranks the review's own code: the file a caller would read is not there,
# so 0, 4 or 5 would send it to an empty or an older draft (issue #1379).
EXIT_DRAFT_NOT_WRITTEN = 7
# An error no command maps: a fault of the reviewer, or of the machine under
# it. Never 1, which `eval --gate` and `eval-parity` use for a failed gate.
# 8 to 10 are in `ports`: a review that could not start.
EXIT_CRASHED = 11


class UsageError(Exception):
    pass


def _read_operator_text(path: Path, failed: str) -> str:
    """The text of a file the operator named. A file that is missing,
    unreadable or not UTF-8 is a usage error that opens with `failed`."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"{failed}: {exc}") from exc


def _read_operator_json(path: Path, failed: str) -> Any:
    """`_read_operator_text`, for a file that must hold JSON."""
    try:
        return json.loads(_read_operator_text(path, failed))
    except (ValueError, RecursionError) as exc:
        raise UsageError(f"{failed}: {exc}") from exc


def load_event(path: Path) -> PrEvent:
    data = _read_operator_json(path, f"cannot read event file {path}")
    if not isinstance(data, dict):
        raise UsageError("event file must hold a JSON object")
    try:
        return PrEvent(
            repo=data.get("repo", ""),
            pr_number=data.get("pr_number", 0),
            head_sha=data.get("head_sha", ""),
            delta_from=data.get("delta_from", "") or "",
        )
    except InvalidEventError as exc:
        raise UsageError(f"invalid event: {exc}") from exc


def parse_expected(values: Sequence[str]) -> tuple[SourceKey, ...]:
    kinds = {k.value: k for k in SourceKind if k is not SourceKind.LISTING}
    keys = []
    for value in values:
        kind, sep, name = value.partition(":")
        if not sep or kind not in kinds or not name:
            raise UsageError(
                f"--expect must be KIND:NAME with KIND in {sorted(kinds)}, got {value!r}"
            )
        keys.append(SourceKey(kinds[kind], name))
    return tuple(keys)


def _require_env(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise UsageError(f"this command needs the {name} environment variable")
    return value


def _model_key(env: Mapping[str, str]) -> str:
    try:
        return usable_key(_require_env(env, ENV_OPENROUTER_KEY))
    except ValueError as exc:
        raise UsageError(f"{ENV_OPENROUTER_KEY}: {exc}") from None


def _installation_id(env: Mapping[str, str]) -> int:
    raw = _require_env(env, ENV_INSTALLATION_ID)
    if not (raw.isascii() and raw.isdigit() and int(raw) > 0):
        raise UsageError(f"{ENV_INSTALLATION_ID} must be a positive integer")
    return int(raw)


def _state_dir(args: argparse.Namespace, env: Mapping[str, str]) -> Path:
    return Path(args.state_dir or env.get(ENV_STATE_DIR) or DEFAULT_STATE_DIR)


def _round_log_path(args: argparse.Namespace, env: Mapping[str, str]) -> Path:
    """The round log's location: `--round-log` when the caller names one
    (D74 -- the service's per-pull-request path), else the unflagged
    `<state dir>/rounds.jsonl` D67 chose, so a local run keeps the path
    it always had."""
    if getattr(args, "round_log", None):
        return Path(args.round_log)
    return _state_dir(args, env) / "rounds.jsonl"


@dataclass(frozen=True)
class _Wiring:
    deps: Deps
    mode: str


def _select_provider(
    args: argparse.Namespace,
    env: Mapping[str, str],
    openrouter: Callable[[str, CallLimits], OpenRouterProvider],
    telemetry: Telemetry,
    limits: CallLimits,
    event: PrEvent | None = None,
) -> ModelProvider:
    if args.provider == "offline":
        return OfflineProvider()
    if args.dry_run:
        raise UsageError(
            "--dry-run is offline-only; drop --provider openrouter and --provider tenant"
        )
    if not args.allow_live_inference:
        raise UsageError(
            "live inference is off: pass --allow-live-inference with "
            "--provider openrouter or --provider tenant"
        )
    if args.provider == "tenant":
        route = tenant_environment(env)
        if route is None:
            raise UsageError(
                "this command needs the "
                f"{ENV_TENANT_MODEL_KEY}, {ENV_TENANT_BASE_URL} and "
                f"{ENV_TENANT_MODEL} environment variables"
            )
        provider = args.tenant_factory(route, limits)
        telemetry.span("model preflight", "price table", provider.preflight)
        return provider
    provider = openrouter(_model_key(env), limits)
    if isinstance(provider, OpenRouterProvider):
        provider.key_ceiling = _key_ceiling(args, env)
        provider.configure(
            model_route(
                env,
                model=args.model,
                providers=args.providers,
                allow_safety_retention=args.allow_safety_retention,
                require_zdr=False if args.no_require_zdr else None,
            )
        )
        provider.byok_source = funding_byok(env)
        attribution = Attribution.from_env(env, getattr(args, "command", ""))
        if event is not None:
            attribution = attribution.for_pull_request(
                event.repo, event.pr_number, event.head_sha
            )
        provider.attribution = attribution
    telemetry.span("model preflight", "key status", provider.preflight)
    return provider


def _live_openrouter(key: str, limits: CallLimits) -> OpenRouterProvider:
    return OpenRouterProvider(
        UrllibTransport(wall_clock=True), key, limits=limits, sleep=time.sleep
    )


def _live_tenant(
    credentials: TenantCredentials, limits: CallLimits
) -> TenantEndpointProvider:
    """The live tenant client: the egress-guarded transport, the
    installation's own endpoint, key and model (config slice S10)."""
    return TenantEndpointProvider(
        TenantEndpointTransport(DEFAULT_MAX_BYTES),
        credentials,
        limits=limits,
        sleep=time.sleep,
    )


def _live_lens_model(
    provider: OpenRouterProvider | TenantEndpointProvider, limits: AgenticLimits
) -> OpenRouterLensModel | TenantLensModel:
    """The live adapter one agentic lens runs on: the operator path's
    OpenRouter adapter, or the tenant path's own (config slice S10) --
    the same loop, meter and bounds, a different endpoint, key and
    accounting."""
    if isinstance(provider, TenantEndpointProvider):
        return TenantLensModel(provider, per_call=limits.resolve(cross_limits=False))
    return model_for_lens(provider, limits)


class _Credentials:
    """Every credential value one invocation holds: the environment's, and
    each installation token minted since. `redactor` reads the minted ones
    on every call, so telemetry, the probe report and stderr written after
    a mint all lose the token."""

    def __init__(self, env: Mapping[str, str]) -> None:
        self._sources: list[Callable[[], Sequence[str]]] = []
        self.redactor = Redactor(secret_values(env), sources=(self._minted,))

    def register(self, source: Callable[[], Sequence[str]]) -> None:
        self._sources.append(source)

    def scrub(self, text: str) -> str:
        return self.redactor(text).text

    def _minted(self) -> tuple[str, ...]:
        return tuple(s for source in self._sources for s in source())


@dataclass
class _Run:
    """One invocation's state that is not a command-line option."""

    env: Mapping[str, str]
    out: TextIO
    err: TextIO
    credentials: _Credentials
    telemetry: Telemetry | None = None
    # The completed review, for the command variants that post-process it
    # (`eval-run`'s run file); None for every other command.
    review: AgenticReview | None = None
    # The completed review's prompt-cache sessions, collected from the
    # live adapters the review created (issue #695); empty for the
    # scripted and dry models, which record none, and for every other
    # command.
    cache_sessions: tuple[CacheSession, ...] = ()
    # `eval-run --usage-log`'s per-call sink, built by the command that
    # wants it and handed to the review here; None for every other
    # command, and for an eval run that asked for no log.
    usage_log: Callable[[ServedCall], None] | None = None
    # The run's own token totals, accumulated by the sink every eval run
    # registers (the cost readout's token half); None when the command
    # is not an eval run.
    call_tokens: TokenTotals | None = None
    # The off-route calls that sink's guard caught, one message each,
    # named after the run has written what it has.
    off_route: list[str] = field(default_factory=list)
    # The model a tier switch (D1172) moved the live review to, for the
    # run file; None when the configured model stood.
    tier_model: str | None = None


def _review_lock(
    args: argparse.Namespace, env: Mapping[str, str]
) -> AbstractContextManager[None]:
    state_dir = _state_dir(args, env)
    try:
        make_private_dirs(state_dir)
    except OSError as exc:
        raise UsageError(f"--state-dir {state_dir}: cannot be created ({exc})") from exc
    return single_review_lock(state_dir / "review.lock")


def _telemetry_mirror(run: _Run) -> EventSink | None:
    """Every recorded event, mirrored into the trace as a span of its own:
    the pre-model phases a lens span otherwise hides -- the create gate's
    wait, the Sprite create and its retries, the policies, the toolchain
    and setup phases, the uploads and the unpack, the staging and the
    pre-passes -- become children of the lens span, each carrying
    `atlas.phase` and, under a lens, the lens's own name. None when export
    is off; the JSONL telemetry is unchanged either way. The sink's scrub
    is the trace view's -- the layer that also redacts the collector's own
    `ATLAS_OTEL_HEADERS` values and their bearer/basic/token shapes -- not
    the bare credentials scrub."""
    if export_plan(run.env) is None:
        return None
    trace = shared_trace(run.env, run.credentials.scrub)
    tracer = trace.tracer
    return None if tracer is None else TelemetrySpanSink(tracer, trace.scrub)


def _telemetry(
    args: argparse.Namespace,
    run: _Run,
    command: str,
    claims: ExitStack,
    *,
    default_file: bool,
) -> Telemetry:
    """Call with the review lock held: a contender that loses the lock must
    not have created, let alone written, a telemetry file. An explicit
    `--events` file is claimed before it is opened, for the same reason.
    The sink's descriptor and the claim are released when `claims` closes."""
    clock = SystemClock()
    stamp = f"{clock.now():%Y%m%dT%H%M%S.%fZ}-{secrets.token_hex(4)}"
    default = _state_dir(args, run.env) / "telemetry" / f"{command}-{stamp}.jsonl"
    path = Path(args.events) if args.events else (default if default_file else None)
    mirror = _telemetry_mirror(run)
    if path is None:
        return Telemetry(clock, None, scrub=run.credentials.scrub, mirror=mirror)
    if args.events:
        claims.enter_context(_claimed(path))
    try:
        sink = claims.enter_context(JsonlSink(path))
    except OSError as exc:
        raise UsageError(f"telemetry file {path}: {exc}") from exc
    return Telemetry(clock, sink, scrub=run.credentials.scrub, mirror=mirror)


@contextmanager
def _claimed(path: Path) -> Iterator[None]:
    """Hold `<path>.lock` for this run. The review lock is per state
    directory, so two runs with different state directories could still
    interleave their events in one explicit `--events` file. Locking a
    sibling leaves a refused run with no telemetry file; the lock file
    stays, since unlinking one another run may be opening would race."""
    lock = path.with_name(f"{path.name}.lock")
    try:
        make_private_dirs(path.parent)
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
    except OSError as exc:
        raise UsageError(f"telemetry file {path}: {exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise UsageError(f"telemetry file {path} is in use by another run") from exc
        yield
    finally:
        os.close(fd)


def _telemetry_line(run: _Run, telemetry: Telemetry) -> str:
    """Scrubbed like any other stderr text: an `--events` path is free text
    that could hold a credential value."""
    sink = telemetry.sink
    path = str(sink.path) if isinstance(sink, JsonlSink) else "(not written)"
    return (
        f"telemetry: {len(telemetry.events)} event(s), {run.credentials.scrub(path)}\n"
    )


def _dry_run_wiring(
    args: argparse.Namespace,
    event_path: Path,
    provider: ModelProvider,
    telemetry: Telemetry,
    credentials: _Credentials,
) -> _Wiring:
    fixtures = Path(args.fixtures) if args.fixtures else event_path.parent
    if not fixtures.is_dir():
        raise UsageError(f"fixture directory {fixtures} does not exist")
    redactor = credentials.redactor
    clock = SystemClock()
    deps = Deps(
        github=FixtureGitHub(fixtures),
        sprites=_scripted_runner(fixtures / "runner-script.json"),
        ledger=MemoryLedger(),
        harness=SkillBundleHarness(provider, load_bundle(), redactor),
        clock=clock,
        redactor=redactor,
        runner_name=lambda: runner_name(clock),
        telemetry=telemetry,
    )
    return _Wiring(
        deps, f"dry run (fixtures: {fixtures}; fake runner; provider {provider.name})"
    )


def _scripted_runner(path: Path) -> FakeSprites:
    if not path.is_file():
        return FakeSprites.from_script({})
    try:
        script = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UsageError(f"cannot read runner script {path}: {exc}") from exc
    if not isinstance(script, dict):
        raise UsageError(f"runner script {path} must hold a JSON object")
    try:
        return FakeSprites.from_script(script)
    except (KeyError, TypeError, ValueError) as exc:
        raise UsageError(f"invalid runner script {path}: {exc!r}") from exc


def _scripted_lens_models(
    script: LensScript,
) -> tuple[LensScriptModel, Callable[[], LensModel]]:
    """The dry run's model and the per-run factory: every lens run and
    continuation gets a fresh instance, so each derives its own coverage
    state from the turns it is handed."""
    return LensScriptModel(script), lambda: LensScriptModel(script)


def _lens_script(args: argparse.Namespace, fixtures: Path) -> LensScript | None:
    """The dry run's lens script: `--lens-script` when given, else the
    fixture's own `scenarios/blocker.json` when it ships one. A fixture
    without one keeps the older no-tool dry-run model."""
    raw = getattr(args, "lens_script", None)
    path = Path(raw) if raw else fixtures / "scenarios" / "blocker.json"
    if not path.is_file():
        if raw:
            raise UsageError(f"lens script {path} does not exist")
        return None
    try:
        return load_lens_script(path)
    except LensScriptError as exc:
        raise UsageError(str(exc)) from exc


def _attestation_ledger_path(
    args: argparse.Namespace, env: Mapping[str, str], scratch: str | None
) -> Path:
    """A dry run's ledger is a per-run file inside its scratch directory,
    so re-running or editing a scenario replays from scratch instead of
    reusing an attempt settled for the same head and lens body. A live
    review's ledger persists in the state directory, so a settled attempt
    survives a crash and a retry resumes its count. A live `eval-run`
    keeps its own in the run's directory (issue #1438): each repetition is
    a sample of its own, and the ledger's key names neither the repetition
    nor the model."""
    if scratch is not None:
        return Path(scratch) / "attestation.ledger"
    own = getattr(args, "eval_run_dir", None)
    return (_state_dir(args, env) if own is None else own) / "attestation.ledger"


class _FixedToken:
    """A token the parent already minted. It cannot mint another.

    GitHub installation tokens last one hour. The parent mints this one
    as the child starts (a postgres-dispatched run's coordinator mints it
    again when the worker asks for the run's inputs, D1232). Before the
    hour ends it writes a new one to ``renewed``, which every read looks at
    first (issue #1391). When a renewal fails, the token in hand stays, and
    the reads after its hour are refused.
    If the worker's first mint fails, it gets the token minted at
    submit, whose hour has already lost the run's wait for a worker (at
    most ten minutes): a shorter token rather than no review."""

    def __init__(self, token: str, renewed: Path | None = None) -> None:
        self._token = token
        self._renewed = renewed

    def token(self) -> str:
        if self._renewed is not None:
            try:
                self._token = self._renewed.read_text("utf-8").strip() or self._token
            except (OSError, UnicodeError):
                pass  # Not renewed yet, or not readable: the one in hand stands.
        return self._token

    def secrets(self) -> tuple[str, ...]:
        return (self._token,)


def _app_tokens(
    env: Mapping[str, str],
    event: PrEvent,
    include_issues: bool,
    transport: UrllibTransport,
) -> AppInstallationTokens:
    return AppInstallationTokens(
        transport,
        SystemClock(),
        app_id=_require_env(env, ENV_APP_ID),
        private_key=normalize_pem_key(_require_env(env, ENV_APP_KEY)),
        installation_id=_installation_id(env),
        permissions=_permissions(include_issues),
        repositories=(event.repo.split("/", 1)[1],),
        optional=OPTIONAL_READS,
    )


def _review_tokens(
    env: Mapping[str, str],
    event: PrEvent,
    include_issues: bool,
    transport: UrllibTransport,
) -> _FixedToken | AppInstallationTokens:
    """The tokens every live review runs with. Inside the service the
    child holds only the parent-minted read-only installation token (the
    App id and key never cross `_CHILD_ALLOWED`), so the fixed token wins
    when it is set; standalone runs mint their own from App credentials.
    Every live call site must ask this helper, or the paths drift apart
    and the service's agentic review dies on a credential it must not
    hold. The fixed token's grant is whatever the parent minted; an
    optional read it cannot serve is refused by GitHub and degrades to a
    recorded gap, never an up-front refusal here."""
    fixed = env.get(ENV_INSTALLATION_TOKEN, "")
    if fixed:
        renewed = env.get(ENV_INSTALLATION_TOKEN_FILE, "")
        return _FixedToken(fixed, Path(renewed) if renewed else None)
    return _app_tokens(env, event, include_issues, transport)


def _live_wiring(
    args: argparse.Namespace,
    env: Mapping[str, str],
    event: PrEvent,
    provider: ModelProvider,
    telemetry: Telemetry,
    runner: str,
    credentials: _Credentials,
) -> _Wiring:
    _require_sprites_token(env)
    clock = SystemClock()
    # The transport's response ceiling is the configured archive cap: the
    # tarball read passes the same bound explicitly, and no GitHub reply
    # a review reads needs more.
    transport = UrllibTransport(
        max_bytes=_configured_source_limits(env).max_archive_bytes
    )
    tokens = _review_tokens(env, event, args.include_issues, transport)
    credentials.register(tokens.secrets)
    redactor = credentials.redactor
    sprites = args.sprites_factory(env)
    _require_runner_absent(sprites, runner)
    deps = Deps(
        github=GitHubClient(RetryingTransport(transport), tokens),
        sprites=sprites,
        ledger=FileLedger(
            _state_dir(args, env) / "runners.ledger",
            backend=_sprites_backend(env),
        ),
        harness=SkillBundleHarness(provider, load_bundle(), redactor),
        clock=clock,
        redactor=redactor,
        runner_name=lambda: runner,
        telemetry=telemetry,
    )
    return _Wiring(deps, f"live (GitHub App + Sprites; provider {provider.name})")


def _require_runner_absent(api: SpritesApi, name: str) -> None:
    """The name comes from the event, so a Sprite that already holds it was
    left by an earlier review of this commit or belongs to one still
    running. Neither is a fresh runner."""
    if api.exists(name):
        raise BoundaryError(
            f"a Sprite named {name} already exists. If no review of this commit "
            f"is running, delete it with `sweep --runner {name} --force-live`, "
            "then review again"
        )


def _permissions(include_issues: bool) -> dict[str, str]:
    base = dict(READ_PERMISSIONS)
    return {**base, "issues": "read"} if include_issues else base


def _configured_source_limits(env: Mapping[str, str]) -> UnpackLimits:
    """The environment's source limits, refused as a usage error when the
    parse cannot accept them: the one wrap every command's read takes,
    so a mistyped cap variable is a boundary refusal with the variable
    named, never a mid-run failure."""
    try:
        return source_limits(env)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc


def _review_config(
    args: argparse.Namespace, env: Mapping[str, str], mode: str
) -> ReviewConfig:
    try:
        return ReviewConfig(
            expected=parse_expected(args.expect),
            include_issues=args.include_issues,
            deadline_s=args.deadline_seconds,
            mode=mode,
            model_calls=args.max_model_calls,
            diff_chars_per_call=args.diff_chars_per_call,
            first_frame_s=args.first_frame_seconds,
            depth=Depth(args.depth),
            # The source archive's limits are the environment's, the same
            # parse every other command reads, so a deployment's cap is
            # one setting everywhere and not a per-command constant.
            unpack=source_limits(env),
        )
    except ValueError as exc:
        raise UsageError(str(exc)) from exc


def _cmd_review(args: argparse.Namespace, run: _Run) -> int:
    env, out, err = run.env, run.out, run.err
    _key_ceiling(args, env)
    # ATLAS_* limit variables are not read here, and this command does not
    # accept the agentic limit flags. D25's one-shot ceilings stay, and a
    # value such as ATLAS_MAX_CALLS=10 must not refuse this command. The
    # lens entry point is what applies the variables.
    event_path = Path(args.event)
    event = load_event(event_path)
    _review_config(args, env, "check")
    _check_out_path(args.out)
    with _review_lock(args, env), ExitStack() as claims:
        telemetry = _telemetry(
            args, run, "review", claims, default_file=not args.dry_run
        )
        run.telemetry = telemetry
        provider = _select_provider(
            args,
            env,
            args.openrouter_factory,
            telemetry,
            CallLimits(max_calls=args.max_model_calls),
            event,
        )
        if args.dry_run:
            wiring = _dry_run_wiring(
                args, event_path, provider, telemetry, run.credentials
            )
        else:
            runner = event_runner_name(event)
            err.write(
                f"atlas_reviewer: runner Sprite for this review: {runner}-<random>\n"
            )
            wiring = _live_wiring(
                args, env, event, provider, telemetry, runner, run.credentials
            )
        outcome = run_review(event, wiring.deps, _review_config(args, env, wiring.mode))
    written = _emit(outcome.draft, args.out, out, err)
    verdict = outcome.verdict
    # Stdout carries the draft unless it went to a file; the summary must
    # not be appended to a draft someone pipes on.
    (out if written else err).write(
        f"{_telemetry_line(run, telemetry)}"
        f"review event: {verdict.event.value}; coverage_complete="
        f"{str(verdict.coverage_complete).lower()}; unreviewed_files="
        f"{len(verdict.coverage.unreviewed)}\n"
    )
    if args.out is not None and not written:
        return EXIT_DRAFT_NOT_WRITTEN
    return review_exit(verdict)


# The review starts every planned lens at once (the all-at-once
# decision): the pool default is the validated ceiling, so a flagless
# review's planned lenses all provision and run together. `--pool-size`
# / `ATLAS_POOL_SIZE` caps it for a deployment that wants waves.
AGENTIC_POOL = 16
_BODY_MARKER = re.compile(r"=== lens body begins: (\S+) \(sha256 ([0-9a-f]{64})\) ===")


class _DryRunLensModel:
    """A lens turn that acknowledges the delivered body and reports no
    findings. It calls no tool, so a dry run spends nothing and leaves
    file coverage incomplete. A request with no tools is D73's
    re-assessment turn; it answers in the re-assessment reply's shape,
    confirming every prior finding by silence."""

    name = "dry-run"
    timeout_s: float | None = None

    def worst_case_usd(self, request: TurnRequest) -> Decimal:
        return Decimal("0.01")

    def output_tokens_within(self, request: TurnRequest, budget_usd: Decimal) -> int:
        return 0

    def turn(self, request: TurnRequest) -> FinalReply:
        system = getattr(request, "system", "")
        match = _BODY_MARKER.search(system)
        payload: dict[str, object] = {"findings": []}
        if match is not None:
            payload = {
                "lens": match.group(1),
                "body_sha256": match.group(2),
                "findings": [],
            }
        first = getattr(request.messages[0], "text", "") if request.messages else ""
        if first.startswith(REASSESS_TARGET_PREFIX):
            # D73's re-assessment turn: the dry run confirms every prior
            # finding by silence.
            payload["withdrawn"] = []
        if first.startswith(CARRY_TARGET_PREFIX):
            # The delta review's carry-forward turn (#702): the dry run
            # says nothing, so every prior finding is carried as the
            # record stored it -- the never-silently-dropped default.
            payload = {"findings": []}
        return FinalReply(json.dumps(payload), Decimal("0.01"))


CONTEXT_RESERVE_CHARS = 8_192
"""Characters of the model's per-call input room reserved ahead of the
caller-context blocks (D67): the paged or shared-prefix instruction text,
the reply contract, the fence framing, the tool schemas, and the nudge and
repair turns' controller text, measured at under 6 KiB on main with
headroom. The changed-file listing is not part of the reserve: it is
measured exactly. Like D38's and D52's budgets this is a working default
pending the owner; bytes are counted against the token room, the
conservative direction (a token never encodes less than one byte, D65)."""

_NONCE_PROBE = "0" * (NONCE_BYTES * 2)
"""A same-length stand-in for the per-review fence nonce, so the scaffold
measurement counts the framing the real nonce produces."""

_MARKER_CHARS = len(TRUNCATION_MARKER)
"""The characters a truncated build appends after its cap (`_truncate`),
which every byte bound below must count."""

_MIN_FIT_CHARS = 4 + _MARKER_CHARS
"""The smallest input room the omit-whole gate admits a block at: one
worst-case UTF-8 character (four bytes) plus the truncation marker. A
conservative margin, not the minimum: a one-content-character block
needs only `1 + _MARKER_CHARS` (an ASCII character), so a room of 40 to
42 characters could hold one and the gate omits it anyway -- the
conservative direction for a gate that exists to keep the block next to
the shared diff prefix and the lens body."""


def _input_room_chars(
    limits: AgenticLimits,
    model: LensModel,
    plan: LensPlan,
    event: PrEvent,
    diff: str,
    ranks: PathRanks | None = None,
) -> int | None:
    """The characters of caller context -- the prior rounds, the
    conversation block and the CI evidence block, in the first turn's
    D52 order -- that the model's resolved per-call input room can hold
    next to the shared diff prefix and the lens body (D67, D73).

    The room is the same figure the loop budgets the shared prefix against
    (`input_room_tokens`): the model's context minus its output reserve.
    From it this takes the share the prefix may take (D65), the largest
    lens body the plan loaded, the turn-1 message's own framing measured
    from the diff (the subject, the fence markers and the changed-file
    listing), and the fixed controller reserve. Every part is measured in
    characters against a token room, which is the conservative direction:
    content that passes here cannot overflow the per-call token check
    later. None: the model names no input room -- the dry run's scripted
    reviewer never does -- so the unbounded budget stands and the per-call
    token check stays the only bound, as before this wiring.
    """
    room = input_room_tokens(model)
    if room is None:
        return None
    share = limits.resolve().diff_prefix_share
    skill = max((use.chars for use in plan.uses), default=0)
    # The scaffold is measured with the same path ranking the real first
    # turn carries, so the listing's header measures what will be sent.
    scaffold = len(first_turn(event, diff, (), _NONCE_PROBE, ranks=ranks))
    return int(room - share * room) - skill - scaffold - CONTEXT_RESERVE_CHARS


def _shared_context_room(
    limits: AgenticLimits,
    models: Sequence[LensModel],
    plan: LensPlan,
    event: PrEvent,
    diff: str,
    ranks: PathRanks | None = None,
) -> int | None:
    """`_input_room_chars` for blocks that every one of `models` is sent
    (D1694): the smallest room among those that name one."""
    rooms = [
        room
        for model in models
        if (room := _input_room_chars(limits, model, plan, event, diff, ranks))
        is not None
    ]
    return min(rooms, default=None)


def _conversation_block(
    event: PrEvent,
    github: GitHubReader,
    pull_info: PullInfo | None,
    redactor: Redactor,
    budget: ConversationBudget,
    fit: int | None,
    remarks: Sequence[Remark],
) -> tuple[UntrustedBlock | None, tuple[Omission, ...]]:
    """The one-shot path's conversation block for the agentic first turn
    (D52): the same `build_conversation` assembly the `review` command
    runs, with every fetch or parse cut recorded as an omission.

    `remarks` are gathered by the caller (`fetch_remarks`), which keeps
    them for D73's evidence-snapshot digest -- a reused settled lens's
    re-assessment must see a comment posted after it settled even when
    this review's own block is omitted -- so this builder fetches only the
    commits, and the caller records the remarks gather's omissions beside
    the block's own.

    `fit` is the characters the model's input room holds for the context
    blocks, or None when the model names no room and the unbounded budget
    stands (the owner's lifted-context decision, 2026-11-26: the full
    body and the full conversation; the room is the only bound left).
    Under a fit the block is first built at the room's own size,
    not the budget's. A truncated build appends `TRUNCATION_MARKER` after
    its cap, so its bytes are at most four per content character plus the
    ASCII marker's 39: building at `fit - 39` characters makes an
    ASCII-truncated build exactly the room's size, and a multi-byte build
    that still overflows is rebuilt once at a quarter of what remains,
    `(fit - 39) // 4`, whose byte bound holds by construction
    (4 * ((fit - 39) // 4) + 39 <= fit). What omits a block whole is the
    small-fit gate: a room below one worst-case character plus the marker
    (43 characters) cannot hold any block next to the shared diff prefix
    and the lens body, so the block is never built and the omission says
    so. A pull whose fields do not parse yields no block and one
    omission, so the review stays COMMENT instead of dying before it
    started. The 43-character gate is a conservative margin, not the
    minimum: a one-content-character block needs only
    `1 + _MARKER_CHARS` (an ASCII character), so rooms of 40 to 42
    characters could hold one and the gate omits them anyway."""
    if pull_info is None:
        return None, (
            Omission(
                CONVERSATION_SOURCE,
                "pull request fields",
                "the pull request's fields did not parse, so the conversation "
                "block was not built",
            ),
        )
    if fit is not None and fit < _MIN_FIT_CHARS:
        return None, (
            Omission(
                CONVERSATION_SOURCE,
                "model input room",
                f"the model's input room cannot hold the conversation block "
                f"next to the shared diff prefix and the lens body ({fit} "
                "characters left for the context blocks), so it was left out",
            ),
        )
    collected = Collected()
    commits = pr_commits(event, github, collected)

    def build(size: int | None) -> tuple[UntrustedBlock, tuple[Omission, ...]]:
        conversation = build_conversation(
            pull_info, commits, remarks, event.head_sha, redactor,
            replace(budget, total_chars=size),
        )  # fmt: skip
        return review_context(conversation)

    if fit is None:
        block, omissions = build(budget.total_chars)
        return block, (*collected.omissions, *omissions)
    first = budget.total_chars
    if first is None or first > fit - _MARKER_CHARS:
        first = fit - _MARKER_CHARS
    block, omissions = build(first)
    size = len(block.content.text.encode("utf-8"))
    if size > fit:
        block, omissions = build((fit - _MARKER_CHARS) // 4)
    return block, (*collected.omissions, *omissions)


def _traced_pick(
    harness: SkillBundleHarness,
    request: PickRequest,
    picker_provider: ModelProvider,
    scrub: Callable[[str], str],
) -> str:
    """The picker's call inside a completion span of its own. The call is
    in the review's model-call count, and the provider makes it directly,
    not through the wrapped model the lens, merge and carry-forward calls
    get their spans from. The span's cost is what the call added to the
    picker's committed spend, when it added any."""
    before = _picker_spend(picker_provider)[1]
    with opening_trace(None, scrub).controller_completion(
        "lens picker", picker_provider.name
    ) as note:
        try:
            return harness.pick(request)
        finally:
            cost = _picker_spend(picker_provider)[1] - before
            if cost > 0:
                note.set("llm.cost.total", float(cost))
                note.set("atlas.cost_usd", format(cost, "f"))


def _picker_spend(picker_provider: ModelProvider) -> PickerSpend:
    """The picker's finished calls as (count, committed, held) (D68, D93).

    Committed is what the in-review ceiling counts. Held is the part of
    that whose cost was never reported. A non-200 answer is in neither:
    it settled at $0."""
    budget = getattr(picker_provider, "budget", None)
    if not isinstance(budget, ReviewBudget):
        return (0, Decimal(0), Decimal(0))
    return (len(budget.calls), budget.committed_usd(), budget.held_usd())


def _picker_refusal(refusal: KeyRefusedError, lenses_started: bool) -> str:
    """The cause of a refusal the lens picker's call met. The coordinator
    handles one that its own calls meet, so a refusal that got out of it
    once the lenses had started is raised again: it lost billed work, and
    must not render as a review that never ran (issue #1453)."""
    if lenses_started:
        raise refusal
    return refusal.review_error


def _key_refusal_review(
    cause: str,
    limits: AgenticLimits,
    picker_spend: PickerSpend,
    model: LensModel,
    diff: str,
) -> AgenticReview:
    """The error review a refused key renders when the review stopped
    before any lens was planned (D92): the picker's own call was the one
    refused, so no lens ran and none is listed -- the draft and the post
    name the fixed cause, and the review's spend records the picker's
    calls against the review's limits. A refusal settles at $0 (D93). The
    draft still lists the possible committed secrets in `diff`, which no
    lens or model call is needed to find (issue #1417)."""
    spend = spend_for_picker(
        limits.resolve(cross_limits=False),
        picker_spend,
    )
    spend.halt(cause)
    return synthesize(
        (),
        spend=spend,
        endpoint_class=endpoint_class(model),
        funding_source=noted_funding_source(),
        diff_secrets=scan_diff(diff),
    )


def _history_wiring(
    args: argparse.Namespace,
    env: Mapping[str, str],
    trees: SourceTrees,
    claims: ExitStack,
    note: Callable[[str], None],
) -> tuple[
    HistoryBundle | None,
    Callable[[PrEvent], HistoryBundle | None] | None,
]:
    """The live acquisition (D80's wiring): one controller-side fetch of
    the pull request's head ref per review, with the App's credentials in
    the process environment. A failed fetch, a head that moved past the
    review's provenance, or an over-cap bundle acquires nothing, and the
    history tools report the named gap -- never a failed review. The
    tools' range is based on the merge-base the trees' provenance
    carries. Every failure path notes one coarse reason through `note`
    (module constants, never error text: round 1 of #860 -- a permanently
    broken acquisition, a bad credential or an auth scheme the remote
    rejects, must be distinguishable from an ordinary no-history run).
    The one exception is a fixture whose `history-base.txt` is
    malformed: that is a `UsageError`, not a noted no-history run.

    An eval run -- `--fixture` is that command's own required option,
    whatever the model mode -- reads the fixture's own history bundle
    instead, dry and live alike: the parity key's lenses were read on
    that bundle, and an eval holds no App credentials, so a live eval-run
    sent down the fetch path would only ever record
    `acquisition_failed` (the 2026-11-30 Stage 1 parity run). A live
    review, which carries no `--fixture`, still fetches."""
    if getattr(args, "dry_run", False) or getattr(args, "fixture", None):
        fixture_dir = Path(args.fixtures) if args.fixtures else Path(args.event).parent
        try:
            return fixture_history(fixture_dir), None
        except ValueError as exc:
            # A malformed `history-base.txt` is the caller's fixture to
            # fix, not a crash.
            raise UsageError(str(exc)) from exc
    workdir = Path(
        claims.enter_context(tempfile.TemporaryDirectory(prefix="atlas-history-"))
    )
    transport = UrllibTransport()

    def source(event: PrEvent) -> HistoryBundle | None:
        # The acquisition's contract is total: every way it can fail --
        # a fetch, a credential mint, a moved head, an over-cap bundle --
        # acquires nothing, and the history tools report the named gap.
        # The broad catch is that contract, not a swallowed error: the
        # runner's staging treats absent history exactly as it did
        # before the wiring existed, and the coarse reason lands in the
        # run's events file through `note`.
        try:
            return bundle_from_repository(
                f"https://github.com/{event.repo}.git",
                f"refs/pull/{event.pr_number}/head",
                event.head_sha,
                trees.base_sha,
                workdir,
                token=_review_tokens(env, event, False, transport).token(),
                note=note,
            )
        except Exception:  # noqa: BLE001 -- the acquisition's contract (see above)
            note("acquisition_failed")
            return None

    return None, source


def _history_note(telemetry: Telemetry) -> Callable[[str], None]:
    """The sink for the coarse reasons a failed acquisition leaves behind
    (round 1 of #860): a phase of its own, never the service's progress
    records, which the keep-or-cancel reader parses as cumulative lens
    state. The reason is a module constant, never error text."""

    def note(reason: str) -> None:
        telemetry.record(HISTORY_PHASE, "acquisition", {"reason": reason}, status=ERROR)

    return note


def _refuse_mixed_modes(args: argparse.Namespace) -> None:
    """A dry run's fixtures on a live review, or live options on a dry run."""
    if not args.dry_run and args.lens_script:
        raise UsageError(
            "--lens-script is a dry-run fixture; live mode calls the real model"
        )
    if args.dry_run and (args.allow_live_inference or args.provider != "offline"):
        raise UsageError(
            "a dry run is offline: drop --dry-run for a live run, which needs "
            "--allow-live-inference and --provider openrouter or --provider "
            "tenant together, or drop those two"
        )


def _reading_pass(
    args: argparse.Namespace,
    env: Mapping[str, str],
    tier: TierChoice,
    tier_provider: OpenRouterProvider | None,
    limits: AgenticLimits,
    telemetry: Telemetry,
    event: PrEvent,
    live_models: list[OpenRouterLensModel | TenantLensModel],
    planned: Sequence[str],
) -> tuple[dict[str, Callable[[], LensModel]], TierChoice]:
    """D1694: the line-reading lens on a model of its own, when the
    operator sets one, and the tier choice with the note that says so.
    Only over the standard model: a tier or a --model choice already says
    what every lens runs on. A preflight that fails costs the override,
    never the review."""
    wanted = env.get(ENV_READING_PASS_MODEL, "").strip()
    if (
        not wanted
        or GENERALIST_LENS not in planned
        or wanted == (env.get("ATLAS_MODEL") or MODEL_ID)
        or tier_provider is None
        or tier.model is not None
        or args.model is not None
    ):
        return {}, tier
    models: dict[str, Callable[[], LensModel]] = {}
    try:
        provider = _select_provider(
            argparse.Namespace(**{**vars(args), "model": wanted}),
            env,
            args.openrouter_factory,
            telemetry,
            _picker_limits(limits),
            event,
        )
        assert isinstance(provider, OpenRouterProvider)
        # The key check above does not look at the model: read its
        # catalog entry and endpoints now, so a model no route serves
        # falls back here and not at the lens's first call.
        telemetry.span("model preflight", "price table", provider.load_terms)
    except Exception as exc:  # noqa: BLE001 -- the optional override (see above)
        telemetry.record(
            "model preflight",
            "reading pass",
            {"reason": type(exc).__name__},
            status=ERROR,
        )
        note = (
            f"the {GENERALIST_LENS} lens could not use its own model, so it "
            "ran on the review's model"
        )
    else:

        def reading_model() -> LensModel:
            adapter = _live_lens_model(provider, limits)
            live_models.append(adapter)
            return adapter

        models[GENERALIST_LENS] = reading_model
        note = f"the {GENERALIST_LENS} lens runs on {wanted}"
    notes = "; ".join(n for n in (tier.note, note) if n)
    return models, replace(tier, note=notes)


def _cmd_agentic_review(args: argparse.Namespace, run: _Run) -> int:
    """Every selected lens, concurrently up to the pool, then one draft.

    The one-shot `review` command does not call this. A dry run uses the
    fixture directory and an in-memory runner and does not read credentials.
    """
    env, out, err = run.env, run.out, run.err
    _refuse_mixed_modes(args)
    tool_log_sink = _tool_log_sink(args)
    limits = _agentic_limits(args, env)
    ceiling_max = _ceiling_max(env)
    wall_max = _wall_max(env)
    installation = _installation_limits(env)
    launched = time.monotonic()
    if not args.event:
        raise UsageError("--event is required")
    event = load_event(Path(args.event))
    _check_out_path(args.out)
    with _review_lock(args, env), ExitStack() as claims:
        telemetry = _telemetry(
            args, run, "agentic-review", claims, default_file=not args.dry_run
        )
        run.telemetry = telemetry
        lens_model: LensModel
        model_factory: Callable[[], LensModel] | None
        picker_provider: ModelProvider
        github: FixtureGitHub | GitHubClient | GitHubReader
        task_socket = SOCKET_PATH
        bridge_root = BRIDGE_ROOT
        scratch: str | None = None
        lenses_started = False
        # Every live adapter the review creates, so the draft's
        # prompt-cache section covers each lens's own (#695). Dry-run and
        # scripted models record none.
        live_models: list[OpenRouterLensModel | TenantLensModel] = []
        # The live OpenRouter provider, kept so the model tier (D1172)
        # can switch its model once the merge-base REVIEW.md is read.
        tier_provider: OpenRouterProvider | None = None
        if args.dry_run:
            fixtures = Path(args.fixtures) if args.fixtures else Path(args.event).parent
            if not fixtures.is_dir():
                raise UsageError(f"fixture directory {fixtures} does not exist")
            script = _lens_script(args, fixtures)
            github = FixtureGitHub(fixtures)
            sprites = LocalSprites()
            redactor = run.credentials.redactor
            if script is not None:
                lens_model, model_factory = _scripted_lens_models(script)
            else:
                lens_model = _DryRunLensModel()
                model_factory = None
            picker_provider = OfflineProvider()
            state = _state_dir(args, env)
            task_socket = str(
                claims.enter_context(LocalTasks(state / "tasks.sock")).path
            )
            scratch = claims.enter_context(
                tempfile.TemporaryDirectory(dir=state, prefix="dry-run-")
            )
            bridge_root = str(Path(scratch) / "bridge")
        else:
            provider = _select_provider(
                args,
                env,
                args.openrouter_factory,
                telemetry,
                _picker_limits(limits),
                event,
            )
            if not isinstance(provider, (OpenRouterProvider, TenantEndpointProvider)):
                raise UsageError(
                    "agentic-review live mode needs --provider openrouter "
                    "or --provider tenant, with --allow-live-inference"
                )
            github = _review_github(args, env, event, run.credentials)
            sprites = args.sprites_factory(env)
            redactor = run.credentials.redactor
            picker_provider = provider
            tier_provider = (
                provider if isinstance(provider, OpenRouterProvider) else None
            )

            def live_model() -> LensModel:
                adapter = _live_lens_model(provider, limits)
                live_models.append(adapter)
                return adapter

            lens_model = live_model()
            model_factory = live_model

        clock = SystemClock()
        pull = github.get_pull(event.repo, event.pr_number)
        _require_head(pull, event, "the PR head is no longer the event SHA")
        diff = github.get_pull_diff(event.repo, event.pr_number)
        _require_head(
            github.get_pull(event.repo, event.pr_number),
            event,
            "the PR head moved while the diff was fetched",
        )
        base = pull.get("base") if isinstance(pull, dict) else None
        ref = base.get("ref") if isinstance(base, dict) else None
        if not isinstance(ref, str) or not ref:
            raise UsageError("the pull request has no base ref")
        # The source archive's limits, read once here and threaded through
        # every check of the run (the source fetch, the repo-config read,
        # and the runners, the quote checker and the staging through
        # `review_lenses`' `unpack`), the same parse the other commands do.
        _source_limits = _configured_source_limits(env)
        trees = fetch_sources(
            github, event.repo, ref, event.head_sha, unpack=_source_limits
        )
        # The pull request's real history (D80's wiring): the eval's own
        # bundle comes from the fixture; a live review's from one
        # controller-side fetch of the PR head, with the tools' range
        # based on the merge-base the trees' provenance carries.
        history, history_source = _history_wiring(
            args, env, trees, claims, _history_note(telemetry)
        )
        diff, delta = _delta_input(
            event, github, diff, RoundLog(_round_log_path(args, env)), ref
        )
        # S1: the merge-base REVIEW.md is parsed once, against the closed
        # schema -- the ceiling, the lens preference, the path ranking,
        # and the unsupported keys' named notes. The read holds the run's
        # configured archive limits, so a big repository's config read is
        # not refused at a default the run's cap had raised.
        config = read_repo_config(trees.base, unpack=_source_limits)
        # D1301: how risky the change looks. It chooses no model and no lens
        # itself: the review mode reads it (D1303) and the note names it. A failure reads as no
        # assessment and the review runs as asked.
        risk = assess_risk_from_diff(
            diff,
            diff_file_paths(diff),
            pr_text=f"{pull.get('title') or ''}\n{pull.get('body') or ''}",
            sensitive_paths=config.risk.paths,
        )
        # An unusable risk line means the owner's rules were not all read,
        # so the opt-in is not acted on.
        bypass = ci_bypass_decision(
            risk,
            None if config.risk.note else config.risk.ci_bypass,
            org_ci_bypass(env),
        )
        risk_notes = (
            config.risk.note,
            config.risk.merge_note,
            "" if risk is None else risk.note,
            "" if bypass is None else bypass.note,
        )

        # D1172: the model tier, chosen once from the merge-base config
        # and the changed paths, before the picker or any lens calls the
        # model. The route's other parts are the ones the review started
        # with; only the model moves.
        tier, tier_scale = _model_tier(
            args,
            env,
            config,
            diff_file_paths(diff),
            tier_provider,
            installation.tier_floor,
            risk=risk,
            mode_cap=installation.mode_cap,
        )
        # D1308: sibling-site search, the same-shape sweep reported as
        # findings of their own. Off unless the repo asks (`review_sibling_search:
        # on`) or the review ran in the deep mode; an operator's explicit
        # framing (the gated rollback) is never overridden.
        limits, tier = _sibling_search(limits, config, tier)
        # D1328: one-click fix suggestions, only when the repo asks.
        limits = _suggestions(limits, config)
        limits = _issue_requirements(limits, config)
        # A dry run has no provider, so its tier choice moved no model.
        run.tier_model = None if tier_provider is None else tier.model
        # S7 (D88): the repo's proposed additions to the #734
        # execution-tool allow-list, read from the default-branch
        # REVIEW.md -- proposals that only ever become operator-approval
        # requests, never grants, so a failed read leaves nothing
        # proposed and names the gap.
        proposals, proposal_notes = _run_proposals(github, event)
        # D1278: the operator's pre-approved names for this repo, read
        # once at run start; a proposal not named there is denied.
        approval_channel = _approval_channel(env, event.repo)
        # Issue #819 (D95): the repo's setup spec, read from the same
        # default-branch window the S7 proposals take -- a PR cannot name
        # installs into its own review's runner while egress is allowed.
        setup, setup_notes = _setup_commands(github, event)
        # D95's archive stand-in: a matching baked toolchain replaces the
        # per-lens setup phase, and a stale, corrupt or unreadable one
        # falls back to it with the reason named. A dry run's extract
        # lands under its own scratch, the live one at the fixed root.
        toolchain, toolchain_note, toolchain_root = _toolchain_wiring(
            env, setup, scratch
        )
        # S5 (D81 Q6): the repo's ordering-only path ranking, applied to
        # the changed-file listing the lenses are read in the order of,
        # and recorded in the draft. The patterns never reach a model;
        # only the order they produce does.
        path_ranks = config.ranks.ranks
        # The derivation's refusals are planned-count independent (D68;
        # round-1 review of #717, m-3): validate them here, before the
        # picker can spend, so a misconfiguration is a clean usage error
        # and not a traceback after a billed picker call. S9's operator
        # clamp is not applied to this validation value: it only lowers
        # dollars, and every refusal the derivation raises is
        # planned-count independent, so the clamp cannot change the
        # verdict -- the coordinator applies the clamp where the review
        # actually derives its limits.
        try:
            derive_review_wide(
                limits,
                1,
                # D1169: the installation's default stands in where the
                # repo set none, as it will in the review.
                repo_ceiling=pick_ceiling(config.ceiling.value, installation)[0],
                # D1165: the repo's wall replaces the configured one, so
                # the validation reads the wall the review will run on.
                repo_wall_s=pick_wall(config.wall.value, installation)[0],
            )
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
        # D69: the reviewed repo's lens-selection preference, read from the
        # same merge-base tree the ceiling is read from, so a PR cannot
        # move its own override either.
        lens_preferences = _issue_check_off(config)
        library = LensLibrary()
        depth = Depth(args.depth)
        conversation_budget = ConversationBudget()
        try:
            pull_info: PullInfo | None = parse_pull(
                pull, redactor, conversation_budget.body_chars, event.repo
            )
        except BoundaryError:
            # The picker falls back to its old title-only view and the
            # conversation block is not built; `_conversation_block` records
            # the omission that keeps the review from approving on a
            # conversation nobody could assemble.
            pull_info = None
        # The PR body decides only whether the process-hygiene lens is
        # included (D58); the text itself reaches no lens unfenced.
        body = pull.get("body")
        pr_text = body if isinstance(body, str) else ""
        # Flagged before anything is quoted, the way the one-shot path
        # orders it: quote_untrusted and the draft's cells encode `|`, `\`
        # and backticks, and a scrub after that encoding cannot find the
        # value. The scrubber the remarks' fetch errors are quoted with is
        # the one-shot's: the redactor plus the diff's flagged secret
        # values (D33).
        scrubber = replace(redactor, flagged=scan_diff(diff).values)
        harness = SkillBundleHarness(picker_provider, load_bundle(), redactor)

        def scrub(text: str) -> str:
            return scrubber(text).text

        picker_paths = diff_paths(diff)[:500]
        # The controller's own shape facts (D69 round-1 F4) over EVERY
        # changed path -- not the picker prompt's 500-path slice
        # (picker.shape_facts' docstring carries the why). The lens names
        # those facts mandate are computed beside them and enforced by the
        # picker itself.
        # The linked-issue check runs when the body closes an issue, unless
        # the repo's `review_issue_requirements: off` turned it off.
        closes_issues = (
            pull_info is not None
            and bool(pull_info.issue_refs)
            and config.model_tier.issue_requirements != "off"
        )
        shapes, auto_includes = shape_facts(
            diff_paths(diff), scrub=scrub, diff=diff, closes_issues=closes_issues
        )
        # The dependency advisory lookup (D1321): no model call, and no
        # network call unless the diff's added lines pin a package version.
        advisories = _advisories(
            diff,
            _advisory_post(args, env, config.model_tier.dependency_advisories),
            telemetry,
            scrub=scrub,
        )

        def run_picker() -> str:
            shown = "\n".join(picker_paths) or "(no changed paths)"
            # The picker's view of the PR is the one-shot path's: title and
            # body, redacted, fenced as untrusted, never instructions (D38).
            pull_view = (
                picker_block(pull_info, redactor)
                if pull_info is not None
                else UntrustedBlock("pull-request", redactor(str(pull.get("title") or "")))
            )  # fmt: skip
            request = PickRequest(
                event.repo,
                event.pr_number,
                event.head_sha,
                picker_instructions(depth, lens_preferences.preferences, shapes),
                (
                    pull_view,
                    UntrustedBlock("changed-paths", RepoText(shown)),
                ),
            )
            return _traced_pick(harness, request, picker_provider, scrub)

        acquire_shared()
        names: tuple[str, ...] = ()
        try:
            with opening_trace(None, scrub).review(
                event.repo, event.pr_number, event.head_sha
            ) as span:
                selection, plan = _plan_lenses(
                    args, depth, run_picker, library, scrub, pr_text,
                    lens_preferences.preferences, shapes, event, auto_includes,
                )  # fmt: skip
                reading_models, tier = _reading_pass(
                    args, env, tier, tier_provider, limits, telemetry, event,
                    live_models, tuple(loaded.name for loaded in plan.loaded),
                )  # fmt: skip
                settings_notes = _settings_notes(
                    config,
                    (
                        config.model_tier.note,
                        config.grounding_budget.note,
                        tier.note,
                        *risk_notes,
                        *proposal_notes,
                        *setup_notes,
                        toolchain_note,
                    ),
                )
                selection = _with_preference_note(selection, settings_notes)
                names = tuple(loaded.name for loaded in plan.loaded)
                picker_spend = _picker_spend(picker_provider)
                ledger = AttemptLedger(
                    _attestation_ledger_path(args, env, scratch), clock
                )
                fit = _shared_context_room(
                    limits,
                    (lens_model, *(make() for make in reading_models.values())),
                    plan,
                    event,
                    diff,
                    path_ranks,
                )
                # The remarks are gathered here, before the block is
                # built, so a review whose conversation block is omitted
                # still holds them -- D73's snapshot digest covers the
                # conversation a reused lens settled before, and newer
                # comments must move it whether or not the block fit.
                remarks_collected = Collected()
                remarks = fetch_remarks(event, github, remarks_collected, scrub=scrub)
                block, context_omissions = _conversation_block(
                    event,
                    github,
                    pull_info,
                    redactor,
                    conversation_budget,
                    fit,
                    remarks,
                )
                context_omissions = (*remarks_collected.omissions, *context_omissions)
                # The issues the PR body closes (D1298) take the room the
                # conversation left, ahead of CI: they say what the change
                # was asked to do, which every scope judgment needs.
                conversation_bytes = (
                    len(block.content.text.encode("utf-8")) if block else 0
                )
                issues_block, issue_omissions = linked_issues_block(
                    event,
                    () if pull_info is None else pull_info.issue_refs,
                    github,
                    redactor,
                    None if fit is None else fit - conversation_bytes,
                    scrub=scrub,
                )
                context_omissions = (*context_omissions, *issue_omissions)
                # The CI block takes the room the conversation left (the
                # first turn's budget order is conversation, then CI, then
                # the prior rounds), so the two blocks together cannot
                # exceed the fit and the invariant holds by construction.
                conversation_bytes += (
                    len(issues_block.content.text.encode("utf-8"))
                    if issues_block
                    else 0
                )
                ci_collected = Collected()
                ci, ci_omissions = ci_block(
                    event,
                    _maybe_head_ref(pull),
                    github,
                    redactor,
                    clock,
                    None if fit is None else fit - conversation_bytes,
                    collected=ci_collected,
                    body=None if pull_info is None else pull_info.body,
                    base_sha="" if pull_info is None else pull_info.base_sha,
                )
                # Speed item 1 (2026-12-07): the grounding pre-pass reads
                # the head-SHA job conclusions this gather already holds
                # instead of rerunning a command CI's job already ran and
                # passed; only the commands CI has no result for run in
                # the runner, and the split is named on the review span.
                ci_grounding = grounding_backing(
                    ci_collected.items,
                    event.head_sha,
                    listing_complete=listing_completeness(ci_collected.failures),
                    block_present=ci is not None,
                )
                ci_bytes = len(ci.content.text.encode("utf-8")) if ci else 0
                # The delta highlight block (D83) takes the room the
                # conversation and CI blocks left, sized like the CI
                # block: truncated at its cap with the cut named, omitted
                # whole -- and named -- when the room cannot hold it. A
                # full review builds none.
                highlight, delta_omissions = (
                    delta_block(delta, None if fit is None else
                                fit - conversation_bytes - ci_bytes)
                    if delta is not None
                    else (None, ())
                )  # fmt: skip
                highlight_bytes = (
                    len(highlight.content.text.encode("utf-8")) if highlight else 0
                )
                # The dependency advisories (D1321) take the room the delta
                # highlight left: they are controller facts about this
                # change's own new dependency versions, ahead of the map
                # and the guidelines. With no room the block is left out
                # and a note names it -- never an omission, since the
                # lookup adds to a review rather than covering any of it.
                advisory, advisory_note = advisories_block(
                    advisories,
                    None if fit is None
                    else fit - conversation_bytes - ci_bytes - highlight_bytes,
                )  # fmt: skip
                advisory_bytes = (
                    len(advisory.content.text.encode("utf-8")) + ADVISORIES_FENCE
                    if advisory
                    else 0
                )
                # The guidelines blocks (config slice S6, D81 Q8; D1255) take the
                # room the conversation, CI and delta blocks left, last in
                # the first turn's budget order, so all four together
                # cannot exceed the fit; the delta highlight, this review's
                # own new material, is spent before the repo's standing
                # guideline content is.
                # The diff link map (D1280) is built only behind its
                # flag, from the head tree already in hand, and spends the
                # room the delta highlight left: it names this change's own
                # cross-file sites, so it goes before the repo's standing
                # guidelines.
                links, link_omissions = (
                    touch_map_block(
                        diff, trees.head,
                        None if fit is None
                        else fit - conversation_bytes - ci_bytes - highlight_bytes
                        - advisory_bytes,
                        _source_limits,
                    )
                    if touch_map_enabled(env)
                    else (None, ())
                )  # fmt: skip
                links_bytes = (
                    len(links.content.text.encode("utf-8")) + TOUCH_MAP_FENCE
                    if links
                    else 0
                )
                guidelines, guideline_omissions = guidelines_blocks(
                    event.repo, github, scrub,
                    None if fit is None
                    else fit - conversation_bytes - ci_bytes - highlight_bytes
                    - advisory_bytes - links_bytes,
                )  # fmt: skip
                context = (
                    *(
                        b
                        for b in (block, issues_block, ci, highlight, advisory, links)
                        if b is not None
                    ),
                    *guidelines,
                )
                context_omissions = (
                    *context_omissions,
                    *ci_omissions,
                    *delta_omissions,
                    *link_omissions,
                    *guideline_omissions,
                )
                if fit is None:
                    prior = PRIOR_ROUND_CHARS
                else:
                    used = sum(len(b.content.text.encode("utf-8")) for b in context)
                    prior = min(PRIOR_ROUND_CHARS, max(1, fit - used))
                runner_ledger = _runner_ledger(args, env)
                not_picked = tuple(
                    (use.name, use.reason)
                    for use in plan.uses
                    if use.status is LensStatus.NOT_RUN
                )
                lenses_started = True
                review = review_lenses(
                    event,
                    names,
                    diff,
                    trees,
                    library=library,
                    model=lens_model,
                    limits=limits,
                    ledger=ledger,
                    sprites=sprites,
                    runner_ledger=runner_ledger,
                    fleet=_fleet_for(
                        env,
                        sprites,
                        clock,
                        event,
                        telemetry,
                        runner_ledger,
                    ),
                    redactor=redactor,
                    clock=clock,
                    telemetry=telemetry,
                    model_for=model_factory,
                    lens_models=reading_models,
                    picker_spend=picker_spend,
                    task_socket=task_socket,
                    bridge_root=bridge_root,
                    context=context,
                    context_omissions=context_omissions,
                    round_log=RoundLog(_round_log_path(args, env)),
                    prior_chars=prior,
                    evidence_digest=snapshot_digest(
                        ci_collected, remarks, remarks_collected
                    ),
                    delta=delta,
                    path_ranks=path_ranks,
                    operator_ceiling_max=ceiling_max,
                    operator_wall_max=lambda: _wall_left(wall_max, launched),
                    installation=installation,
                    tier_scale=tier_scale,
                    run_proposals=proposals,
                    approval_channel=approval_channel,
                    setup=setup,
                    toolchain=toolchain,
                    toolchain_root=toolchain_root,
                    python_candidates=(
                        (args.staged_python,)
                        if getattr(args, "staged_python", None)
                        else None
                    ),
                    history=history,
                    history_source=history_source,
                    pr_body=pr_text,
                    tool_log=tool_log_sink,
                    ci_backing=ci_grounding,
                    unpack=_source_limits,
                    not_picked=not_picked,
                )
                # `not_picked` also went into `review_lenses` so the round
                # record stores the demoted event; the replace keeps it on
                # a review that stopped before the record (a refused key).
                review = replace(
                    review,
                    selection_note=" ".join(
                        n
                        for n in (
                            selection.note,
                            advisories.note,
                            advisory_note,
                            left_out_note(pull_info),
                        )
                        if n
                    ),
                    settings_notes=tuple(
                        scrub(note)
                        for note in (
                            *settings_notes,
                            *out_of_time_notes(
                                review.grounding,
                                lambda text: quote_untrusted(text, scrub=scrub),
                            ),
                        )
                    ),
                    not_picked=not_picked,
                    planned_lenses=names,
                    suggest_fixes=limits.suggest_fixes,
                )
                review = _with_merge_verdict(
                    review, config, github, event, pull, diff, risk, scrub
                )
                run.review = review
                span.set("atlas.review_event", review.event.value)
        except KeyRefusedError as exc:
            # The lens picker's call was refused (D92): the review stops
            # before any lens fans out, and the error review the fixed
            # cause names is what renders and posts.
            review = _key_refusal_review(
                _picker_refusal(exc, lenses_started), limits,
                _picker_spend(picker_provider), lens_model, diff,
            )  # fmt: skip
        finally:
            release_shared()
    # Every live adapter the review created, so the draft's prompt-cache
    # section and `eval-run`'s run file cover each lens's own (#695). The
    # pool creates each adapter when its lens run starts, so the
    # collection order follows the pool's scheduling, not lens-name
    # order; the draft orders the sessions by lens name (round-2 review,
    # Nit 4). Dry-run and scripted models record none.
    cache = tuple(
        session for model in live_models for session in model.cache_sessions()
    )
    run.cache_sessions = cache
    return _emit_agentic_draft(
        review, names, cache, redactor, args, run, telemetry, out, err
    )


def _emit_agentic_draft(
    review: AgenticReview,
    names: Sequence[str],
    cache: Sequence[CacheSession],
    redactor: Redactor,
    args: argparse.Namespace,
    run: _Run,
    telemetry: Telemetry,
    out: TextIO,
    err: TextIO,
) -> int:
    """The agentic draft's render and exit codes. The sessions arrive
    collected (`_cmd_agentic_review` reads each adapter once); the draft
    orders them by lens name (round-2 review, Nit 4). The exit follows
    `review_exit`'s order: 4 when coverage is incomplete, whatever the
    event; with complete coverage, 5 when the event requests changes,
    else 0 (D55's 2026-12-09 update, issue #685). Before either, a draft
    that did not reach `--out` exits 7."""
    written = _emit(render_draft(review, redactor, cache=cache), args.out, out, err)
    (out if written else err).write(
        f"{_telemetry_line(run, telemetry)}"
        f"review event: {review.event.value}; coverage_complete="
        f"{str(review.coverage_complete).lower()}; unreviewed_files="
        f"{len(review.unreviewed_paths)}; lenses={len(tuple(names))}; "
        f"not_run={len(review.not_picked)}\n"
    )
    if args.out is not None and not written:
        return EXIT_DRAFT_NOT_WRITTEN
    if not review.coverage_complete:
        return EXIT_INCOMPLETE
    if review.event is ReviewEvent.REQUEST_CHANGES:
        return EXIT_CHANGES_REQUESTED
    return EXIT_OK


def _with_merge_verdict(
    review: AgenticReview,
    config: RepoConfig,
    github: GitHubReader,
    event: PrEvent,
    pull: Mapping[str, Any],
    diff: str,
    risk: RiskAssessment | None,
    scrub: Callable[[str], str],
) -> AgenticReview:
    """The rule-based merge verdict (D1326) when the repo opted in; the
    review unchanged otherwise. It never raises: a failure leaves the
    review without a verdict, which publishes nothing."""
    if config.risk.merge_verdict is not True:
        return review
    try:
        added, removed, _ = diff_line_counts(diff)
        checks = list(
            gather_merge_checks(
                github,
                event.repo,
                event.pr_number,
                event.head_sha,
                pull,
                paths=[p for t in diff_file_paths(diff) for p in t],
                # A binary section has no line count: unmeasured is unknown.
                lines=None if has_binary_section(diff) else added + removed,
                risk=risk,
                max_lines=config.risk.merge_max_lines or DEFAULT_MERGE_MAX_LINES,
                log=lambda m: print(scrub(m), file=sys.stderr),
            )
        )
        if config.risk.note:
            # An unusable risk line means the owner's sensitive-path rules
            # were not all read, so the sensitivity check cannot pass.
            checks = [
                Check(c.name, None, "the repo's risk-policy lines were not all usable")
                if c.name == SENSITIVE_CHECK
                else c
                for c in checks
            ]
        verdict = decide_merge(
            checks,
            event=review.event.value,
            coverage_complete=review.coverage_complete,
            review_error=review.review_error,
        )
    except Exception as exc:  # noqa: BLE001 -- the verdict is optional; the review stands
        print(f"merge verdict: not computed: {type(exc).__name__}", file=sys.stderr)
        return review
    note = " ".join(n for n in (review.selection_note, verdict.note) if n)
    return replace(
        review,
        merge_verdict=verdict,
        selection_note=note,
        settings_notes=(*review.settings_notes, scrub(verdict.note)),
    )


def _delta_input(
    event: PrEvent,
    github: GitHubReader,
    diff: str,
    round_log: RoundLog | None = None,
    base_ref: str = "",
) -> tuple[str, DeltaScope | None]:
    """The diff to review and the delta review's scope from the event
    (#702, D83); the scope is None on a full review.

    The review's subject is the whole pull request at this head, so the
    diff is the pull request's diff at this head, unrestricted: the
    scope is what is NEW (`delta_from..head`'s touched paths, removed
    lines and per-file patches -- the incremental diff the payload
    highlights), and the resolution gate, empty whenever the delta could
    not actually be established, so no resolution is accepted on
    evidence the delta cannot back. A delta base equal to the head is a
    usage error: it reviews nothing."""
    delta_from = event.delta_from
    if delta_from == event.head_sha:
        raise UsageError("the event's delta_from equals its head_sha")
    pull_paths = {path for paths in diff_file_paths(diff) for path in paths}
    scope = delta_scope(github, event, base_ref, pull_paths) if delta_from else None
    if scope is not None and not scope.note:
        return diff, scope
    # D1327: a head with no established delta (a full review, or a queued
    # follow-up whose comparison read as diverged histories) may still
    # carry exactly the diff of the last reviewed head: a rebase, an amend
    # of the message. When that is proved the review is the empty-delta
    # one; any doubt, an unreadable log included, keeps what ran before.
    if round_log is None or not base_ref:
        return diff, scope
    loaded = round_log.read(quarantine=False)
    if loaded.file_unreadable:
        return diff, scope
    prior, recorded = prior_reviewed_head(loaded.records, event, delta_from)
    if not prior:
        return diff, scope
    unchanged = unchanged_diff_scope(github, event, base_ref, prior, recorded)
    return diff, unchanged or scope


# The fixed notes the default-branch proposal read can leave (S7, D88).
# Each names the condition and the default that stands -- nothing is
# proposed, the built-in pytest entry runs -- and never a rejected value
# or an error's text: the proposals are untrusted config, and a note that
# echoed a fetch error would carry unvalidated text into the draft.
_PROPOSAL_LOOKUP_NOTE = (
    "the reviewed repo's default branch could not be resolved, so its "
    "review_test_commands: line, if any, was not read; nothing is "
    "proposed and the execution tools run the built-in pytest entry only"
)
_PROPOSAL_FETCH_NOTE = (
    "the reviewed repo's default-branch REVIEW.md could not be fetched, "
    "so its review_test_commands: line, if any, was not read; nothing is "
    "proposed and the execution tools run the built-in pytest entry only"
)
_PROPOSAL_OVERBOUND_NOTE = (
    "the reviewed repo's default-branch REVIEW.md is over the "
    f"{MAX_CHECKED_BYTES}-byte read bound, so its review_test_commands: "
    "line, if any, was not read; nothing is proposed and the execution "
    "tools run the built-in pytest entry only"
)


def _approval_channel(env: Mapping[str, str], repo: str) -> PreApproved:
    """The run's S7 approval channel (D1278): the operator's pre-approved
    test-command names for `repo`, read once at run start."""
    return PreApproved(
        preapproved_commands(env.get(ENV_PREAPPROVED_TEST_COMMANDS), repo)
    )


def _run_proposals(
    github: GitHubReader, event: PrEvent
) -> tuple[tuple[CommandProposal, ...], tuple[str, ...]]:
    """The reviewed repo's proposed additions to the #734 execution-tool
    allow-list (config slice S7, D88): the `review_test_commands:` line
    of the `REVIEW.md` on the repo's **default branch** -- the D84 read
    source, never the PR head and never the merge-base, because a
    proposal a same-repo or stacked PR could carry would name commands
    into its own review's execution surface. A proposal is a request,
    never a grant, and the decided channel is **pre-approval** (D88's
    update): installation admins pre-approve a repo's extra commands on
    the S10 settings page (part B), the run reads that pre-approved set
    once at run start, and there is no live approval during a review --
    so the read fails
    open to deny in every direction that matters: no file reads as the
    ordinary unconfigured repo, silently; a default branch that cannot
    be resolved, a fetch that failed, or a file over the read bound
    leaves nothing proposed with the fixed note that says so -- a lost
    read can only narrow what the run may execute, never widen it."""
    try:
        repository = github.get_repository(event.repo)
    except BoundaryError:
        return (), (_PROPOSAL_LOOKUP_NOTE,)
    branch = repository.get("default_branch") if isinstance(repository, dict) else None
    if not isinstance(branch, str) or not branch:
        return (), (_PROPOSAL_LOOKUP_NOTE,)
    try:
        data = github.get_file(event.repo, branch, REVIEW_MD, MAX_CHECKED_BYTES)
    except NotFoundError:
        # No REVIEW.md on the default branch: the ordinary unconfigured
        # repo, silent, exactly as no proposal at all.
        return (), ()
    except ResponseTooLargeError:
        return (), (_PROPOSAL_OVERBOUND_NOTE,)
    except BoundaryError:
        return (), (_PROPOSAL_FETCH_NOTE,)
    read = parse_run_proposals(data.decode("utf-8", errors="replace"))
    return read.proposals, read.notes


# The fixed notes the default-branch setup read can leave (issue #819,
# D95). Each names the condition and the default that stands -- no setup
# phase, the runner stays deny-all from the start -- and never a rejected
# value or an error's text, for the same reason the proposal notes do not.
_SETUP_LOOKUP_NOTE = (
    "the reviewed repo's default branch could not be resolved, so its "
    "review_setup_commands: line, if any, was not read; no setup phase "
    "runs and the runner stays deny-all from the start"
)
_SETUP_FETCH_NOTE = (
    "the reviewed repo's default-branch REVIEW.md could not be fetched, "
    "so its review_setup_commands: line, if any, was not read; no setup "
    "phase runs and the runner stays deny-all from the start"
)
_SETUP_OVERBOUND_NOTE = (
    "the reviewed repo's default-branch REVIEW.md is over the "
    f"{MAX_CHECKED_BYTES}-byte read bound, so its review_setup_commands: "
    "line, if any, was not read; no setup phase runs and the runner stays "
    "deny-all from the start"
)


def _setup_commands(
    github: GitHubReader, event: PrEvent
) -> tuple[SetupSpec | None, tuple[str, ...]]:
    """The reviewed repo's setup spec (issue #819, D95): the
    `review_setup_commands:` line of the `REVIEW.md` on the repo's
    **default branch** -- the same read source, for the same reason, the
    S7 proposals take (`_run_proposals`): a same-repo or stacked PR that
    could carry its own setup commands would name installs into its own
    review's runner while egress is allowed. The read fails open to no
    setup in every direction that matters: no file reads as the ordinary
    unconfigured repo, silently; a default branch that cannot be
    resolved, a fetch that failed, or a file over the read bound leaves
    no setup phase with the fixed note that says so -- a lost read can
    only leave the runner as it was, never widen what runs with the
    network open."""
    try:
        repository = github.get_repository(event.repo)
    except BoundaryError:
        return None, (_SETUP_LOOKUP_NOTE,)
    branch = repository.get("default_branch") if isinstance(repository, dict) else None
    if not isinstance(branch, str) or not branch:
        return None, (_SETUP_LOOKUP_NOTE,)
    try:
        data = github.get_file(event.repo, branch, REVIEW_MD, MAX_CHECKED_BYTES)
    except NotFoundError:
        # No REVIEW.md on the default branch: the ordinary unconfigured
        # repo, silent, exactly as no setup spec at all.
        return None, ()
    except ResponseTooLargeError:
        return None, (_SETUP_OVERBOUND_NOTE,)
    except BoundaryError:
        return None, (_SETUP_FETCH_NOTE,)
    read = parse_setup_commands(data.decode("utf-8", errors="replace"))
    if not read.commands:
        # No commands line (or an unusable one, whose note read.notes
        # carries): a files line alone is dropped by the parser -- the
        # files exist to be read by commands.
        return None, read.notes
    files: dict[str, bytes] = {}
    for name in read.files:
        try:
            files[name] = github.get_file(
                event.repo, branch, name, SETUP_FILE_MAX_BYTES
            )
        except NotFoundError:
            return None, (
                _setup_file_note(name, "does not exist on the default branch"),
            )
        except ResponseTooLargeError:
            return None, (
                _setup_file_note(
                    name,
                    f"is over the {SETUP_FILE_MAX_BYTES}-byte read bound",
                ),
            )
        except BoundaryError:
            return None, (_setup_file_note(name, "could not be fetched"),)
    spec = SetupSpec(read.commands, files, tolerate_failure=True, outputs=read.outputs)
    return spec, read.notes


def _setup_file_note(name: str, condition: str) -> str:
    """The fixed-shape note for a declared setup file the default branch
    cannot serve: the file's own name (accepted config, not rejected
    input), the condition, and the default that stands -- no setup phase,
    the runner stays deny-all from the start."""
    return (
        f"the reviewed repo's default-branch setup spec declares the setup "
        f"file {name}, and that file {condition}; no setup phase runs and "
        "the runner stays deny-all from the start"
    )


_TOOLCHAIN_UNREADABLE_NOTE = (
    "the configured toolchain archive could not be read; it is ignored "
    "and the runner runs the declared setup phase"
)


def _toolchain_wiring(
    env: Mapping[str, str],
    spec: SetupSpec | None,
    scratch: str | None,
) -> tuple[ToolchainArchive | None, str, str]:
    """The run's toolchain provisioning from the configured archive
    (issue #819, D95's archive stand-in): the archive, the note naming any
    fallback, and the guest path the extract lands at. Unset or empty
    `ATLAS_TOOLCHAIN_ARCHIVE` is today's behavior exactly -- the declared
    setup phase, no note. A configured archive is taken only when it
    parses at the boundary and its manifest's identity matches this
    review's own default-branch setup spec's identity; anything else --
    unreadable, corrupt, stale, or a repo that declares no spec to match
    -- falls back to the setup phase with the reason named, never any
    archive content echoed. `scratch`, when the run is a dry run (its
    local runner would otherwise extract into the fixed live root it
    cannot write), moves the extract under the run's own scratch
    directory."""
    path = (env.get(ENV_TOOLCHAIN_ARCHIVE) or "").strip()
    root = TOOLCHAIN_ROOT if scratch is None else str(Path(scratch) / "toolchain")
    if not path:
        return None, "", root
    try:
        # One open, one bounded read: at most a cap-plus-one read lands in
        # memory, so a file that grows or is replaced after any size check
        # cannot make the controller load an unbounded archive -- the
        # over-cap result is refused through the same named fallback a
        # stat-time check produced.
        with open(path, "rb") as handle:
            configured = handle.read(TOOLCHAIN_ARCHIVE_MAX_BYTES + 1)
    except OSError:
        return None, _TOOLCHAIN_UNREADABLE_NOTE, root
    if len(configured) > TOOLCHAIN_ARCHIVE_MAX_BYTES:
        return (
            None,
            (
                f"the configured toolchain archive is over the "
                f"{TOOLCHAIN_ARCHIVE_MAX_BYTES}-byte cap; it is ignored and the "
                "runner runs the declared setup phase"
            ),
            root,
        )
    decision = decide_toolchain(
        spec.commands if spec is not None else (),
        spec.files if spec is not None else {},
        configured,
    )
    return decision.archive, decision.note, root


def _advisory_post(
    args: argparse.Namespace, env: Mapping[str, str], repo_setting: bool | None
) -> AdvisoryPost | None:
    """The OSV call (D1321), or None: a dry run makes no network call,
    `ATLAS_DEPENDENCY_ADVISORIES=0` turns the lookup off for every repo, and
    a repo's `review_dependency_advisories: off` turns it off for that repo,
    since the lookup sends the names and versions it pins to a third party."""
    if args.dry_run or not advisories_enabled(env) or repo_setting is False:
        return None
    return advisory_transport(UrllibStreamingTransport())


def _advisories(
    diff: str,
    post: AdvisoryPost | None,
    telemetry: Telemetry,
    *,
    scrub: Callable[[str], str],
) -> AdvisoryLookup:
    """The advisories for the versions the diff pins. Never raises for a
    lookup problem: `lookup` turns each into the note it returns."""
    pins = pinned_versions(diff) if post is not None else ()
    if not pins or post is None:
        return AdvisoryLookup((), 0)
    started = time.monotonic()
    found = advisory_lookup(pins, post, time.monotonic, scrub=scrub)
    telemetry.record(
        "dependency advisories",
        "looked up",
        {
            "pinned": len(pins),
            "checked": found.checked,
            "advisories": len(found.advisories),
            "seconds": round(time.monotonic() - started, 2),
            "complete": not found.note,
        },
    )
    return found


def _settings_notes(
    config: RepoConfig, extra_notes: Sequence[str] = ()
) -> tuple[str, ...]:
    """The config parse's notes (D69; S1; S5;
    S7): a seen-but-unusable preference line's note, a seen-but-unusable
    path-ranking line's note, the unsupported keys' named notes, and the
    default-branch proposal read's own notes, so "lines present but
    ignored" is recorded the way the ceiling's unusable line is, and can
    be told apart from no lines. The notes are controller text that
    never echoes a rejected value."""
    notes = [
        config.lenses.note,
        config.ranks.note,
        *config.unsupported_notes,
        *extra_notes,
    ]
    return tuple(note for note in notes if note)


def _with_preference_note(
    selection: LensSelection, notes: Sequence[str]
) -> LensSelection:
    """The selection with the settings' notes appended, for the draft."""
    if not notes:
        return selection
    return LensSelection(
        selection.choices,
        " ".join((selection.note, *notes)),
        selection.used_call,
        selection.skipped,
    )


def _picker_limits(limits: AgenticLimits) -> CallLimits:
    """The picker's provider budget: no more calls or dollars than the
    agentic review allows, and never past the one-shot D25 ceilings. The
    cross-limit relations are not this budget's to check: the review's
    derivation re-checks them against the totals it derives (D68)."""
    resolved = limits.resolve(cross_limits=False)
    return CallLimits(
        max_calls=min(resolved.max_calls, MAX_CALLS_CEILING),
        budget_usd=min(resolved.reservation_usd, BUDGET_CEILING_USD),
    )


def _require_head(pull: object, event: PrEvent, why: str) -> None:
    """The diff endpoint serves the PR's current head; the lenses read
    files at `event.head_sha`. Refuse before any model call when the two
    can differ."""
    head = pull.get("head") if isinstance(pull, dict) else None
    sha = head.get("sha") if isinstance(head, dict) else None
    if sha != event.head_sha:
        raise HeadMovedError(f"{why}; no model call was made")


def _maybe_head_ref(pull: object) -> str | None:
    """The pull request's head branch name from the raw pull object, or
    None when it does not parse -- the branch-name listing is skipped,
    never the review (the unparseable-pull path keeps its one omission)."""
    head = pull.get("head") if isinstance(pull, dict) else None
    ref = head.get("ref") if isinstance(head, dict) else None
    return ref if isinstance(ref, str) and ref else None


def _live_github(
    args: argparse.Namespace,
    env: Mapping[str, str],
    event: PrEvent,
    credentials: _Credentials,
) -> GitHubClient:
    # The transport's response ceiling is the configured archive cap: the
    # tarball read passes the same bound explicitly, and no GitHub reply
    # a review reads needs more.
    transport = UrllibTransport(
        max_bytes=_configured_source_limits(env).max_archive_bytes
    )
    tokens = _review_tokens(env, event, args.include_issues, transport)
    credentials.register(tokens.secrets)
    return GitHubClient(RetryingTransport(transport), tokens)


def _wall_max(env: Mapping[str, str]) -> float:
    """The operator's longest size-scaled review wall (D1163), validated
    with the other limits so an unusable setting is a clean usage error
    before anything runs."""
    try:
        return operator_review_wall_max(env)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc


def _wall_left(wall_max: float, launched: float) -> float:
    """What is left of the longest size-scaled wall (D1163). The cap is
    counted from the command's start, not from the review clock's: the
    fetches, the picker and the history acquisition run first, and the
    service's deadline, which the cap is set under, has been running
    since launch. The coordinator reads this again after the history
    acquisition. The result only bounds the size's raise, so a figure at
    or below zero leaves the count-derived wall as it is."""
    return wall_max - (time.monotonic() - launched)


def _suggestions(limits: AgenticLimits, config: RepoConfig) -> AgenticLimits:
    """D1328: the limits with one-click fixes on when the repo's
    `review_suggestions: on` asks for them; off otherwise."""
    return replace(limits, suggest_fixes=bool(config.model_tier.suggestions))


def _sibling_search(
    limits: AgenticLimits, config: RepoConfig, tier: TierChoice
) -> tuple[AgenticLimits, TierChoice]:
    """D1308: the limits with the sibling-findings framing when the repo
    asked for it or the review is deep, and the tier choice with the note
    that says so. A repo that set `review_sibling_search: off` stays off
    even in the deep mode. Only the default routine framing is upgraded."""
    wanted = config.model_tier.sibling_search
    why = "the repo's review_sibling_search: on"
    if wanted is None and tier.mode == DEEP:
        wanted, why = True, "the deep review mode"
    if not wanted or limits.lens_framing != ROUTINE_FRAMING:
        return limits, tier
    note = (
        f"sibling-site search is on ({why}): each other site of a confirmed "
        "defect shape is reported as a finding of its own"
    )
    return (
        replace(limits, lens_framing=SIBLING_FRAMING),
        replace(tier, note="; ".join(n for n in (tier.note, note) if n)),
    )


def _issue_check_off(config: RepoConfig) -> LensPreferencesRead:
    """The repo's lens preference, with the linked-issue lens excluded when
    the repo's `review_issue_requirements: off` turned the check off: the
    shape auto-include is skipped for it, and the exclude also keeps the
    picker's own pick from running it (exclude wins on every path, D69)."""
    read = config.lenses
    if config.model_tier.issue_requirements != "off":
        return read
    held = read.preferences or LensPreferences()
    if ISSUE_LENS in held.exclude:
        return read
    return replace(read, preferences=replace(held, exclude=(*held.exclude, ISSUE_LENS)))


def _issue_requirements(limits: AgenticLimits, config: RepoConfig) -> AgenticLimits:
    """The limits with the linked-issue check's findings optional -- shown
    with their severity, never setting the verdict -- unless the repo's
    `review_issue_requirements: required` lets them count. A closed issue
    may be only partly in scope, out of date, or finished by later pull
    requests, which the lens cannot always tell from the issue alone."""
    if config.model_tier.issue_requirements == "required":
        return limits
    return replace(limits, advisory_lenses=limits.advisory_lenses | {ISSUE_LENS})


def _model_tier(
    args: argparse.Namespace,
    env: Mapping[str, str],
    config: RepoConfig,
    paths: Sequence[ChangedFile],
    provider: OpenRouterProvider | None,
    floor: str | None = None,
    *,
    risk: object | None = None,
    mode_cap: str | None = None,
) -> tuple[TierChoice, TierScale]:
    """The review's model tier (D1172), applied to the live OpenRouter
    provider when the tier has a model of its own. Only the route's
    model moves; its providers and data policy are read as they were
    when the review started. An operator tier variable that is not a
    model id is a usage error, raised only when a review asks for a
    tier: the service validates both at boot. A dry run has no provider
    and records the choice alone.

    D1177: also how far the tier raises the review's limits. The dollar
    factor is the tier model's price over the standard model's, read
    from the provider's endpoint prices on both sides of the switch. The
    wall factor is the operator's. Neither applies unless the review
    switched to the tier's model."""
    try:
        # D1303: the review mode, chosen from the same merge-base config,
        # the changed paths and an optional risk assessment, clipped to the
        # operator's and the installation's caps. Its tier floor only
        # raises the tier; its note names the mode in the posted review.
        mode = choose_mode(
            config.model_tier.mode,
            config.model_tier.deep_paths,
            paths,
            operator_cap=operator_mode_cap(env),
            org_cap=mode_cap,
            risk=risk,
        )
        tier = choose_tier(
            config.model_tier.tier,
            config.model_tier.strong_paths,
            paths,
            env,
            model_flag=args.model is not None,
            tenant=args.provider == "tenant",
            floor=floor,
            fast_paths=config.model_tier.fast_paths,
            mode_floor=mode.tier_floor,
            mode_why=f"the {mode.mode} review mode",
        )
        # D1304: a tier the mode alone raised, which no tier line, path rule
        # or installation floor asked for. If its endpoints cannot be read
        # the review falls back to what it would have run on, `base`.
        base = (
            choose_tier(
                config.model_tier.tier,
                config.model_tier.strong_paths,
                paths,
                env,
                model_flag=args.model is not None,
                tenant=args.provider == "tenant",
                floor=floor,
                fast_paths=config.model_tier.fast_paths,
            )
            if mode.tier_floor is not None
            else tier
        )
        mode_raised = base.tier != tier.tier
        tier = replace(tier, mode=mode.mode)
        if mode.note:
            tier = replace(
                tier, note="; ".join(note for note in (mode.note, tier.note) if note)
            )
        if tier.model is None:
            return tier, TierScale()
        # Read only once the review switches to a tier's model, like the
        # tier models themselves (round-1 review of #1177).
        walls = tier_wall_factors(env)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    usd, price_note = Decimal(1), ""
    if provider is not None:
        standard = _price_pair(provider)
        original = provider.route

        def switch(choice: TierChoice) -> tuple[Decimal, Decimal] | None:
            provider.configure(
                model_route(
                    env,
                    model=choice.model,
                    providers=args.providers,
                    allow_safety_retention=args.allow_safety_retention,
                    require_zdr=False if args.no_require_zdr else None,
                )
            )
            return _price_pair(provider)

        raised = switch(tier)
        if raised is None and mode_raised:
            # D1304: the mode raised the tier, and its model's endpoints
            # cannot be read or served on this route. What the review would
            # have run on without the mode would have worked, so it runs on
            # that and says so (#1541: also when that is a tier's own model).
            why = (
                mode.note,
                (
                    f"the {tier.tier} tier's model endpoints could not "
                    "be read on this review's providers, so the review "
                    f"ran on the {base.tier} model"
                ),
                base.note if base.model is not None else "",
            )
            tier = replace(
                base, mode=mode.mode, note="; ".join(note for note in why if note)
            )
            if tier.model is None:
                provider.configure(original)
                return tier, TierScale()
            raised = switch(tier)
        usd, price_note = _tier_price_factor(standard, raised)
        if provider.route.providers != original.providers:
            price_note = "; ".join(
                note
                for note in (
                    price_note,
                    (
                        "the tier's model has its own default provider set, so the "
                        "review's providers changed with it"
                    ),
                )
                if note
            )
    scale = TierScale(tier.tier, usd, walls.get(tier.tier, 1.0))
    notes = [tier.note, price_note]
    if scale.usd > 1:
        notes.append(
            f"the per-lens dollar budget and the default ceiling were multiplied "
            f"by {scale.usd}, the {tier.tier} model's price over the standard "
            "model's"
        )
    if scale.wall > 1:
        notes.append(
            f"the derived review wall was multiplied by {scale.wall:g} "
            f"({TIER_WALL_ENV[tier.tier]})"
        )
    return replace(tier, note="; ".join(note for note in notes if note)), scale


def _price_pair(provider: OpenRouterProvider) -> tuple[Decimal, Decimal] | None:
    """The provider's current route's input and completion rates, or
    None when its endpoint prices cannot be read. A tier's limits are
    not worth failing a review over: the caller leaves them unscaled and
    says so, and the review's own endpoint check still refuses a route
    it cannot price."""
    try:
        terms, _ = provider.load_terms()
    except BoundaryError:
        return None
    return terms.input_rate, terms.completion_rate


def _tier_price_factor(
    standard: tuple[Decimal, Decimal] | None, tier: tuple[Decimal, Decimal] | None
) -> tuple[Decimal, str]:
    """The tier's dollar factor and a note for the draft when it could
    not be worked out."""
    unread = (
        "the model tier's price could not be compared with the standard "
        "model's, so the dollar limits were not scaled for it"
    )
    if standard is None or tier is None:
        return Decimal(1), unread
    try:
        return price_factor(standard, tier), ""
    except (ValueError, ArithmeticError):
        # ArithmeticError: a ratio too large to round (round-1 review of
        # #1177) is as unusable as an unreadable price.
        return Decimal(1), unread


def _installation_limits(env: Mapping[str, str]) -> InstallationLimits:
    """The installation's review-limit defaults (D1169), validated with
    the other limits so an unusable value is a clean usage error before
    anything runs."""
    try:
        return installation_limits(env)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc


def _ceiling_max(env: Mapping[str, str]) -> Decimal:
    """The operator max per review (config slice S9), validated with the
    other limits so an unusable operator setting is a clean usage error
    before anything runs."""
    try:
        return operator_repo_ceiling_max(env)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc


def _agentic_limits(args: argparse.Namespace, env: Mapping[str, str]) -> AgenticLimits:
    flags = {name: getattr(args, name, None) for name in AGENTIC_ENV}
    try:
        limits = limits_for_lens(env, **flags)
    except ValueError as exc:
        raise UsageError(str(exc)) from exc
    if flags.get("pool_size") is None and not env.get("ATLAS_POOL_SIZE"):
        limits = replace(limits, pool_size=AGENTIC_POOL)
        try:
            # The multi-lens path's review-wide values are derived (D68),
            # so the per-lens-against-review-wide relations are checked
            # there, against the derived totals.
            limits.resolve(cross_limits=False)
        except ValueError as exc:
            raise UsageError(str(exc)) from exc
    return limits


def _key_ceiling(args: argparse.Namespace, env: Mapping[str, str]) -> Decimal | None:
    """The opt-in key ceiling: ``--key-ceiling-usd`` over the env, and
    ``None`` -- no ceiling, the key's own limit is not checked -- when
    neither is set. The per-review budgets remain the spend control."""
    raw = getattr(args, "key_ceiling_usd", None)
    if raw == "":
        raise UsageError(
            "--key-ceiling-usd was given an empty value; set a positive number "
            "of dollars, or omit it to leave the key's own credit limit unchecked"
        )
    if raw is None:
        raw = env.get(ENV_KEY_CEILING_USD)
    if raw is None or raw == "":
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise UsageError(
            "the key ceiling must be a positive number of dollars "
            "(--key-ceiling-usd or ATLAS_KEY_CEILING_USD), "
            f"not {raw!r}"
        ) from None
    if not value.is_finite() or value <= 0:
        raise UsageError(
            "the key ceiling must be a positive number of dollars "
            f"(--key-ceiling-usd or ATLAS_KEY_CEILING_USD), not {raw!r}"
        )
    return value


def _probe_ceiling(args: argparse.Namespace, env: Mapping[str, str]) -> Decimal:
    """The probe's dollar ceiling on the judge's and the verify step's
    spend: ``--probe-ceiling-usd`` over ``ATLAS_PROBE_CEILING_USD`` over
    the decided default. Unlike the key ceiling, this one is never
    unset: it is the spend control on the probe's own model calls, so an
    unusable value is a usage error and an unset one takes the default."""
    raw = getattr(args, "probe_ceiling_usd", None)
    if raw == "":
        raise UsageError(
            "--probe-ceiling-usd was given an empty value; set a positive "
            "number of dollars, or omit it to take the default ceiling"
        )
    if raw is None:
        raw = env.get(ENV_PROBE_CEILING_USD)
    if raw is None or raw == "":
        return DEFAULT_PROBE_CEILING_USD
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise UsageError(
            "the probe ceiling must be a positive number of dollars "
            f"(--probe-ceiling-usd or {ENV_PROBE_CEILING_USD}), not {raw!r}"
        ) from None
    if not value.is_finite() or value <= 0:
        raise UsageError(
            "the probe ceiling must be a positive number of dollars "
            f"(--probe-ceiling-usd or {ENV_PROBE_CEILING_USD}), not {raw!r}"
        )
    return value


def review_exit(verdict: Verdict) -> int:
    """`review`'s exit code, enough to gate a pipeline on: 4 when file
    coverage is incomplete (D36), whatever the model proposed; with
    complete coverage, 5 when the review requests changes, else 0."""
    if not verdict.coverage_complete:
        return EXIT_INCOMPLETE
    if verdict.event is ReviewEvent.REQUEST_CHANGES:
        return EXIT_CHANGES_REQUESTED
    return EXIT_OK


def _check_out_path(
    out_path: str | None, flag: str = "--out", *, makes_parents: bool = False
) -> None:
    """Refuse an unwritable output file before the review spends anything.
    `makes_parents` is for a file whose missing parent folders the command
    creates: the nearest one that exists is then the one checked."""
    if out_path is None:
        return
    path = Path(out_path)
    parent = path.parent
    while makes_parents and not os.path.lexists(parent):
        parent = parent.parent
    if path.is_symlink() and not path.exists():
        raise UsageError(f"{flag} {out_path}: a symlink to a missing target")
    if path.is_dir() or not parent.is_dir():
        raise UsageError(f"{flag} {out_path}: not a file in an existing directory")
    target = path if path.exists() else parent
    if not os.access(target, os.W_OK):
        raise UsageError(f"{flag} {out_path}: not writable")


def _emit(draft: str, out_path: str | None, out: TextIO, err: TextIO) -> bool:
    """True if the draft went to `out_path`. A failed write still delivers
    the draft on stdout, since the review finished, and leaves nothing of
    it in the file: a draft cut short parses as a review with fewer
    findings. The caller exits with `EXIT_DRAFT_NOT_WRITTEN`."""
    if out_path is None:
        out.write(draft)
        return False
    try:
        fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(draft)
        except OSError:
            # Emptied in place, not replaced by a rename: `--out` may be a
            # symlink, a device or a mounted file.
            with suppress(OSError):
                os.truncate(out_path, 0)
            raise
    except OSError as exc:
        out.write(draft)
        err.write(
            f"atlas_reviewer: could not write --out {out_path} ({exc}); "
            "the draft went to stdout\n"
        )
        return False
    out.write(f"review draft written to {out_path}\n")
    return True


def _require_sprites_token(env: Mapping[str, str]) -> str:
    """The selected backend's own token: `sprites2` runs on the beta Fly
    organization and takes `ATLAS_SPRITES2_TOKEN`; the Sprites 1 default
    takes `ATLAS_SPRITES_TOKEN`. A v2-only deployment holds no Sprites 1
    secret, so the requirement follows the selection, not the other way
    round."""
    if _sprites_backend(env) == BACKEND_SPRITES2:
        return _require_env(env, ENV_SPRITES2_TOKEN)
    return _require_env(env, ENV_SPRITES_TOKEN)


def _sprites_backend(env: Mapping[str, str]) -> str:
    """The configured backend's value, validated: only the two adapter
    families this deployment ships are accepted, so a misspelling stops
    the command instead of silently selecting whichever backend the typo
    falls nearest."""
    # A present-but-empty value selects the default, like every other
    # optional setting here: a template line imported blank (Fly stores
    # the empty secret) is the operator declining to choose, not a
    # misspelling, and must not stop every review on the default org.
    value = env.get(ENV_SPRITES_BACKEND, BACKEND_SPRITES1) or BACKEND_SPRITES1
    if value not in (BACKEND_SPRITES1, BACKEND_SPRITES2):
        raise UsageError(
            f"{ENV_SPRITES_BACKEND} must be {BACKEND_SPRITES1} or "
            f"{BACKEND_SPRITES2}, not {value!r}"
        )
    return value


def _live_sprites(env: Mapping[str, str]) -> SpritesApi:
    """The Sprites adapter the command runs on, selected by
    configuration (`ATLAS_SPRITES_BACKEND`) so a deployment moves between
    the Sprites 1 organization and the Sprites 2 beta without a code
    deploy. Each backend requires its own organization's token."""
    if _sprites_backend(env) == BACKEND_SPRITES2:
        return Sprites2Client(
            UrllibStreamingTransport(),
            _require_sprites_token(env),
            ram_gb=MEMORY_LIMIT_MB / 1024,
        )
    return SpritesClient(UrllibStreamingTransport(), _require_sprites_token(env))


def _runner_ledger(args: argparse.Namespace, env: Mapping[str, str]) -> FileLedger:
    """The review's runner ledger, built once per command: the fleet and
    the review must share ONE instance, because the ledger's lock is per
    instance and two instances writing one file can drop an entry
    between one instance's read and its replace."""
    return FileLedger(
        _state_dir(args, env) / "runners.ledger", backend=_sprites_backend(env)
    )


def _fleet_for(
    env: Mapping[str, str],
    sprites: SpritesApi,
    clock: SystemClock,
    event: PrEvent,
    telemetry: Telemetry,
    runner_ledger: FileLedger,
) -> ReviewFleet | None:
    """The review's fork fleet, when the selected backend is the one the
    fork flow runs on: `sprites2` prepares one base Sprite per review and
    forks every lens from it; any other selection runs the per-lens
    provisioning path, unchanged."""
    if _sprites_backend(env) != BACKEND_SPRITES2:
        return None
    return ReviewFleet(
        sprites,
        runner_ledger,
        clock=clock,
        base_name=f"{event_runner_name(event)}-base",
        telemetry=telemetry,
    )


def _cmd_sweep(args: argparse.Namespace, run: _Run) -> int:
    env, out = run.env, run.out
    named = _named_runners(args)
    event = load_event(Path(args.event)) if args.event else None
    api = args.sprites_factory(env)
    # The ledger lists a live review's runner too; sweeping during a review
    # would destroy it mid-run, so sweep waits its turn like review does.
    with _review_lock(args, env):
        backend = _sprites_backend(env)
        ledger = FileLedger(_state_dir(args, env) / "runners.ledger", backend=backend)
        _require_force_live(args, ledger.pending())
        if event is not None:
            found = _event_runners(api, event)
            named += found
            out.write(
                f"{event_runner_name(event)}: {len(found)} Sprite(s) of this "
                "event in the organization\n"
            )
        for name in named:
            ledger.record(name)
        results = sweep(api, ledger, backend=backend)
    out.writelines(f"{name}: {_swept_line(r)}\n" for name, r in results.items())
    out.write(f"{len(results)} runner(s) in the ledger\n")
    verified = all(
        r.kept is None and r.cleanup is CleanupStatus.DESTROYED_VERIFIED
        for r in results.values()
    )
    return EXIT_OK if verified else EXIT_BOUNDARY


def _swept_line(result: Swept) -> str:
    if result.kept is not None:
        return f"kept in the ledger: {result.kept} -- sweep that backend"
    if result.cleanup is CleanupStatus.DESTROYED_VERIFIED and not result.deleted:
        return "already absent, nothing deleted (verified absent)"
    return result.cleanup.value


_RUNNER_NAME = re.compile(re.escape(RUNNER_PREFIX) + r"[a-z0-9-]+")


def _named_runners(args: argparse.Namespace) -> list[str]:
    """Runners to add to this machine's ledger before sweeping it: a review
    on another machine recorded them in a ledger this one cannot read."""
    names = list(args.runner)
    for name in names:
        if not _RUNNER_NAME.fullmatch(name):
            raise UsageError(
                f"--runner must be a {RUNNER_PREFIX}* name of lowercase letters, "
                f"digits and hyphens, got {name!r}"
            )
    if (names or args.event) and not args.force_live:
        raise UsageError(
            "no lock covers a runner recorded on another machine, so a review "
            "still running there would lose its runner mid-run. Check that no "
            "review of that commit is running, then add --force-live"
        )
    return names


def _event_runners(api: SpritesApi, event: PrEvent) -> list[str]:
    """The Sprites that reviews of `event` made. Each is named after the
    event plus parts the event does not give (a digest of the lens, a random
    ending), so they are read off the organization's list. The hyphen keeps
    another pull request's or commit's Sprites out."""
    base = event_runner_name(event)
    try:
        listed = runners_named(api, base)
    except BoundaryError as exc:
        raise BoundaryError(
            f"cannot list the organization's Sprites ({exc}), so this sweep "
            "cannot tell whether a runner of this event is left. Nothing was "
            "destroyed. Sweep each by its full name with `sweep --runner NAME "
            f"--force-live`; every one starts with {base}"
        ) from exc
    return [name for name in listed if name == base or name.startswith(f"{base}-")]


def _require_force_live(args: argparse.Namespace, pending: Sequence[str]) -> None:
    """A ledger entry does not show this machine's create made the Sprite:
    a create of unknown outcome keeps its name, and a review of the same
    commit on another machine may have created that name since."""
    if pending and not args.force_live:
        raise UsageError(
            f"the ledger lists {len(pending)} runner(s). A name whose create "
            "was never confirmed may now be the runner of a review of that "
            "commit on another machine, and no lock covers that. Check that "
            "no such review is running, then add --force-live"
        )


def _cmd_probe(args: argparse.Namespace, run: _Run) -> int:
    env, out = run.env, run.out
    sequence = _PROBE_SEQUENCES[args.sequence]
    report = io.StringIO()
    with _review_lock(args, env), ExitStack() as claims:
        telemetry = _telemetry(
            args, run, f"probe-{args.sequence}", claims, default_file=True
        )
        run.telemetry = telemetry
        try:
            usable = sequence(args, run, report, telemetry)
        finally:
            out.write(run.credentials.scrub(report.getvalue()))
    out.write(f"\n{telemetry_section(telemetry.events)}\n\n")
    out.write(_telemetry_line(run, telemetry))
    if not usable:
        out.write("probe: FAILED -- the runner is not usable as probed\n")
    return EXIT_OK if usable else EXIT_BOUNDARY


PROBE_CONCURRENCY = 3
# The setup-timing sequence's own default: its failure modes -- a stalled
# wait, a wait over the ceiling, a failed command -- all show on one
# runner, and each concurrent runner is a fresh Sprite spent.
PROBE_SETUP_TIMING_CONCURRENCY = 1
PROBE_CONCURRENCY_MAX = 16
# The protocol probe's payloads need the room: the 8 MiB upload alone
# runs as one chunked exec after another at the runner's chunk size,
# which the 120s default the flag carried before them could not hold.
PROBE_DEADLINE_S = 600.0


def _probe_concurrency(args: argparse.Namespace) -> int:
    """The sequence's concurrency: an explicit `--concurrency`, or the
    sequence's own default -- the protocol probe's three in flight is
    issue #913's own shape, its failures needing several runners at
    once, while setup-timing's show on one, so its default is 1. The
    upper bound is shared."""
    default = (
        PROBE_CONCURRENCY
        if args.sequence == "protocol"
        else PROBE_SETUP_TIMING_CONCURRENCY
    )
    count = default if args.concurrency is None else args.concurrency
    if not 1 <= count <= PROBE_CONCURRENCY_MAX:
        raise UsageError(
            f"--concurrency must be between 1 and {PROBE_CONCURRENCY_MAX}, got {count}"
        )
    return count


def _probe_outcome_usable(outcome: ProbeOutcome) -> bool:
    return (
        outcome.report.status is RunnerStatus.COMPLETED
        and outcome.stdin_check.startswith("ok:")
        and outcome.upload_check.startswith("ok:")
        and not outcome.egress_check.startswith("OPEN")
    )


def _write_probe_outcome(
    outcome: ProbeOutcome, out: TextIO, header: str | None
) -> None:
    if header is not None:
        out.write(f"== {header} ==\n")
    _write_report(outcome.report, out)
    out.writelines(
        f"tool {b}: {'present' if ok else 'ABSENT'}\n"
        for b, ok in outcome.available.items()
    )
    out.write(f"raw exec response sample: {outcome.framing_sample[:200]!r}\n")
    out.write(f"stdin round-trip: {outcome.stdin_check}\n")
    out.write(f"upload round-trip: {outcome.upload_check}\n")
    out.write(f"outbound connection: {outcome.egress_check}\n")


def _probe_protocol(
    args: argparse.Namespace, run: _Run, out: TextIO, telemetry: Telemetry
) -> bool:
    env = run.env
    clock: Clock = SystemClock()
    ledger = FileLedger(
        _state_dir(args, env) / "runners.ledger", backend=_sprites_backend(env)
    )
    concurrency = _probe_concurrency(args)
    names = [runner_name(clock) for _ in range(concurrency)]
    if len(set(names)) != len(names):
        raise UsageError("the concurrent probes' runner names collided; rerun")
    if concurrency == 1:
        outcome = probe_runner(
            args.sprites_factory(env),
            ledger,
            DEFAULT_TOOLS,
            name=names[0],
            deadline_s=args.deadline_seconds,
            clock=clock,
            telemetry=telemetry,
            first_frame_s=args.first_frame_seconds,
        )
        _write_probe_outcome(outcome, out, None)
        return _probe_outcome_usable(outcome)
    outcomes = probe_concurrently(
        args.sprites_factory(env),
        ledger,
        DEFAULT_TOOLS,
        names=names,
        deadline_s=args.deadline_seconds,
        clock=clock,
        telemetry=telemetry,
        first_frame_s=args.first_frame_seconds,
    )
    usable = True
    for index, (name, outcome) in enumerate(zip(names, outcomes, strict=True), start=1):
        _write_probe_outcome(outcome, out, f"probe {index} of {len(names)}: {name}")
        usable = _probe_outcome_usable(outcome) and usable
    return usable


def _probe_review_sequence(
    args: argparse.Namespace, run: _Run, out: TextIO, telemetry: Telemetry
) -> bool:
    """The review's exact exec sequence (tool check, upload, unpack, tools)
    on a real checkout, with no model call and no evidence gathering."""
    env, credentials = run.env, run.credentials
    tarball = _probe_source(args, env, telemetry, credentials)
    limits = _configured_source_limits(env)
    if len(tarball) > limits.max_archive_bytes:
        raise UsageError(
            f"tarball is {len(tarball)} bytes, over {limits.max_archive_bytes}"
        )
    clock: Clock = SystemClock()
    tools = DEFAULT_TOOLS if args.tools == "review" else (TRIVIAL_TOOL,)
    outcome = run_disposable(
        args.sprites_factory(env),
        FileLedger(
            _state_dir(args, env) / "runners.ledger",
            backend=_sprites_backend(env),
        ),
        RunnerJob(tarball, tools, diagnose=True, unpack=limits),
        name=runner_name(clock),
        deadline_s=args.deadline_seconds,
        clock=clock,
        telemetry=telemetry,
        first_frame_s=args.first_frame_seconds,
    )
    _write_report(outcome.report, out)
    out.write(f"source tarball: {len(tarball)} bytes\n")
    redactor = credentials.redactor
    out.writelines(f"{_tool_report(r, redactor)}\n" for r in outcome.results)
    out.write(f"{_python_report(outcome.python)}\n")
    out.writelines(f"{_diagnostic_report(d)}\n" for d in outcome.diagnostics)
    return outcome.report.status is RunnerStatus.COMPLETED


def _python_report(python: TrustedPython | None) -> str:
    if python is None:
        return "trusted python: none resolved"
    return f"trusted python: {python.path} ({python.version})"


def _diagnostic_report(result: Diagnostic) -> str:
    return (
        f"diagnostic {result.name}: exit {result.exit_code}: {result.detail} "
        f"[expected: {result.expectation}]"
    )


def _probe_source(
    args: argparse.Namespace,
    env: Mapping[str, str],
    telemetry: Telemetry,
    credentials: _Credentials,
) -> bytes:
    if args.tarball:
        return _read_tarball(Path(args.tarball))
    if not args.event:
        raise UsageError("--sequence review needs --tarball FILE or --event FILE")
    event = load_event(Path(args.event))
    # The read bound is the configured archive cap, here and on the
    # transport: a tarball the review would accept is not refused at the
    # transport's smaller default before the named cap check runs.
    limits = _configured_source_limits(env)
    transport = UrllibTransport(max_bytes=limits.max_archive_bytes)
    tokens = _review_tokens(env, event, False, transport)
    credentials.register(tokens.secrets)
    github = InstrumentedGitHub(
        GitHubClient(RetryingTransport(transport), tokens), telemetry
    )
    return github.get_tarball(event.repo, event.head_sha, limits.max_archive_bytes)


def _read_tarball(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise UsageError(f"cannot read tarball {path}: {exc}") from exc


SETUP_TIMING_CEILING_S = 120.0
# The body a setup-timing probe runs after the setup phase: the probe
# times the setup alone, so the body does nothing a review would
# recognize.
SETUP_TIMING_NOTE = "setup timed; the review body did not run"


@dataclass(frozen=True)
class _SetupWait:
    """One setup command's detached-wait record, read back from the
    runner's telemetry: the wait the launch-to-exit-marker poll loop
    measured, the polls it took, and the command's exit status. A wait
    the record did not carry as a number is None, never zero: an
    unmeasured wait cannot sit under the ceiling."""

    command: int
    waited_s: float | None
    polls: int
    exit_status: int | None


_SETUP_WAIT_STEP = re.compile(r"setup command (\d+) \(detached\)")


def _setup_waits(events: Sequence[Event]) -> tuple[_SetupWait, ...]:
    """The detached-wait record each completed setup command left in its
    runner's telemetry. A command still waiting when the run failed left
    none: the report's status and note carry that failure, and the
    usable check requires a record for every command the spec declared,
    so the probe cannot pass on a setup whose wait was never measured."""
    waits: list[_SetupWait] = []
    for event in events:
        match = (
            _SETUP_WAIT_STEP.fullmatch(event.step) if event.phase == "exec" else None
        )
        if match is None:
            continue
        waited = event.fields.get("waited_s")
        polls = event.fields.get("polls")
        exit_status = event.fields.get("exit_status")
        waits.append(
            _SetupWait(
                int(match[1]),
                float(waited)
                if isinstance(waited, (int, float)) and not isinstance(waited, bool)
                else None,
                polls if isinstance(polls, int) and not isinstance(polls, bool) else 0,
                exit_status
                if isinstance(exit_status, int) and not isinstance(exit_status, bool)
                else None,
            )
        )
    return tuple(sorted(waits, key=lambda wait: wait.command))


def _local_setup_spec(args: argparse.Namespace) -> SetupSpec:
    """The local checkout's setup spec: the `REVIEW.md` the probe is
    pointed at (`--setup-review-md`, default the working directory's),
    parsed the same way the service parses the default branch's, and the
    files its review_setup_files: line names read from beside it. No
    GitHub App and no tarball: the probe times what this checkout
    declares, the same text a deploy's reviews will read off the default
    branch once it lands."""
    path = Path(args.setup_review_md)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise UsageError(f"cannot read setup spec {path}: {exc}") from exc
    read = parse_setup_commands(text)
    if not read.commands:
        note = f"; {read.notes[0]}" if read.notes else ""
        raise UsageError(f"{path} declares no usable setup commands{note}")
    files: dict[str, bytes] = {}
    for name in read.files:
        try:
            files[name] = (path.parent / name).read_bytes()
        except OSError as exc:
            raise UsageError(
                f"cannot read setup file {name} ({path.parent / name}): {exc}"
            ) from exc
    return SetupSpec(read.commands, files, outputs=read.outputs)


def _probe_setup_timing(
    args: argparse.Namespace, run: _Run, out: TextIO, telemetry: Telemetry
) -> bool:
    """The repo's declared setup phase, timed on a fresh disposable
    runner (slice 3 of the post-#966 plan, the operator's one-off
    stand-in made a command): the spec comes from the local checkout's
    `REVIEW.md` -- no GitHub App and no tarball -- and the setup runs
    through the same `run_session` path a review takes, deny-all flip
    and egress proof included, under a trivial body and no model call.
    One runner by default; `--concurrency` times several at once, the
    protocol probe's bound. A runner that did not complete, a command
    that did not exit 0, or a wait over `--setup-ceiling-seconds` fails
    the probe, the same exit-3 contract the other sequences report
    under."""
    spec = _local_setup_spec(args)
    clock: Clock = SystemClock()
    ledger = FileLedger(
        _state_dir(args, run.env) / "runners.ledger",
        backend=_sprites_backend(run.env),
    )
    names = [runner_name(clock) for _ in range(_probe_concurrency(args))]
    if len(set(names)) != len(names):
        raise UsageError("the concurrent probes' runner names collided; rerun")
    header = None if len(names) == 1 else "probe {} of {}: {}"
    if len(names) == 1:
        sections = [
            _setup_timing_runner(args, run, telemetry, spec, ledger, clock, names[0])
        ]
    else:
        sections = _setup_timing_concurrently(
            args, run, telemetry, spec, ledger, clock, names
        )
    usable = True
    for index, (name, report, waits) in enumerate(sections, start=1):
        _write_setup_timing(
            out,
            report,
            waits,
            args.setup_ceiling_seconds,
            None if header is None else header.format(index, len(names), name),
        )
        ok = _setup_timing_usable(
            report, waits, len(spec.commands), args.setup_ceiling_seconds
        )
        measured = [w.waited_s for w in waits if w.waited_s is not None]
        fields: dict[str, str | int | float] = {
            "runner": name,
            "status": report.status.value,
            "commands_timed": len(waits),
            "waits_unmeasured": len(waits) - len(measured),
            "polls": sum(w.polls for w in waits),
        }
        if measured or not waits:
            # The longest measured wait. With waits recorded and none of
            # them measured the field is absent, not zero: a zero here
            # would read as a zero-second wait.
            fields["waited_s"] = max(measured, default=0.0)
        telemetry.record(
            "setup-timing", f"runner {name}", fields, status=OK if ok else ERROR
        )
        usable = ok and usable
    return usable


def _setup_timing_runner(
    args: argparse.Namespace,
    run: _Run,
    telemetry: Telemetry,
    spec: SetupSpec,
    ledger: FileLedger,
    clock: Clock,
    name: str,
) -> tuple[str, RunnerReport, tuple[_SetupWait, ...]]:
    """One fresh disposable runner through the review's own setup path:
    `run_session` with the parsed spec and a trivial body. Its own
    telemetry carries the extraction -- it writes to the probe's shared
    sink, the runners' events interleaving in the order they happened,
    as the protocol probe's shared telemetry does."""
    child = Telemetry(
        clock, telemetry.sink, scrub=telemetry.scrub, mirror=telemetry.mirror
    )
    report = run_session(
        args.sprites_factory(run.env),
        ledger,
        lambda _session: SETUP_TIMING_NOTE,
        name=name,
        deadline_s=args.deadline_seconds,
        clock=clock,
        telemetry=child,
        setup=spec,
    )
    return name, report, _setup_waits(child.events)


def _setup_timing_concurrently(
    args: argparse.Namespace,
    run: _Run,
    telemetry: Telemetry,
    spec: SetupSpec,
    ledger: FileLedger,
    clock: Clock,
    names: Sequence[str],
) -> list[tuple[str, RunnerReport, tuple[_SetupWait, ...]]]:
    """Several fresh runners at once, the protocol probe's shape: each
    runner is its own thread, every thread is joined before anything is
    written or raised, so no Sprite outlives the probe whatever a
    sibling did, and the sections print in the order the names were
    generated."""
    sections: list[tuple[str, RunnerReport, tuple[_SetupWait, ...]] | None] = [
        None
    ] * len(names)
    failures: list[BaseException] = []

    def one(index: int, name: str) -> None:
        try:
            sections[index] = _setup_timing_runner(
                args, run, telemetry, spec, ledger, clock, name
            )
        except BaseException as exc:  # noqa: BLE001 -- joined below; nothing left behind
            failures.append(exc)

    threads = [
        threading.Thread(
            target=context_target(one, index, name), name=f"atlas-probe-{name}"
        )
        for index, name in enumerate(names)
    ]
    run_joined(threads)
    if failures:
        raise failures[0]
    if any(section is None for section in sections):
        raise BoundaryError("a concurrent setup-timing thread ended without an outcome")
    return [section for section in sections if section is not None]


def _write_setup_timing(
    out: TextIO,
    report: RunnerReport,
    waits: tuple[_SetupWait, ...],
    ceiling: float,
    header: str | None,
) -> None:
    if header is not None:
        out.write(f"== {header} ==\n")
    _write_report(report, out)
    for wait in waits:
        if wait.waited_s is None:
            waited, over = "wait not measured", " -- no usable wait was recorded"
        else:
            waited = f"waited {wait.waited_s:.1f}s"
            over = (
                f" -- over the {ceiling:g}s ceiling" if wait.waited_s > ceiling else ""
            )
        out.write(
            f"setup command {wait.command}: exit {wait.exit_status}, "
            f"{waited} over {wait.polls} "
            f"poll{'s' if wait.polls != 1 else ''}{over}\n"
        )


def _setup_timing_usable(
    report: RunnerReport,
    waits: tuple[_SetupWait, ...],
    commands: int,
    ceiling: float,
) -> bool:
    return (
        report.status is RunnerStatus.COMPLETED
        and len(waits) == commands
        and all(
            wait.exit_status == 0
            and wait.waited_s is not None
            and wait.waited_s <= ceiling
            for wait in waits
        )
    )


def _write_report(r: RunnerReport, out: TextIO) -> None:
    out.write(f"runner: {r.runner_name}\nstatus: {r.status.value}\n")
    out.write(f"cleanup: {r.cleanup.value}\nnote: {r.note}\n")


def _tool_report(result: ToolResult, redactor: Redactor) -> str:
    match result:
        case ToolRan(tool=tool, version=version, exit_code=code, output=output):
            shown = redactor(output).text[-300:]
            return f"tool {tool.name} ({version}): exit {code}; output: {shown!r}"
        case ToolAbsent(tool=tool, detail=detail):
            return f"tool {tool.name}: not run -- {detail}"
    raise TypeError(f"not a tool result: {result!r}")  # pragma: no cover


SELF_TEST_PREFIX = "self-test: "
SELF_TEST_NOTE = "self-test: the runner was provisioned and the lockdown held"


def _self_test_egress(events: Sequence[Event]) -> str:
    """The behavioral egress check's verdict class, from the runner's own
    events: `held` when it reported no outbound connection, `unverified`
    when the check ran but could not tell, `not run` when no check was
    recorded. An `OPEN` verdict never reaches here -- it fails the run."""
    checks = [e for e in events if (e.phase, e.step) == ("egress", "behavioral check")]
    if not checks:
        return "not run"
    return "held" if checks[-1].status == OK else "unverified"


@dataclass(frozen=True)
class _SelfTestKey:
    """One key the model check covers, with the route a review on it uses."""

    name: str
    kind: str
    key: str = field(repr=False)
    providers: str | None = None
    require_zdr: bool | None = None
    key_ceiling: Decimal | None = None
    model_filter: str = "*"


def _self_test_keys(env: Mapping[str, str]) -> list[_SelfTestKey] | None:
    """The keys the model check covers: every funding source's, with its
    own route, when the service passed them, else the single
    ``ATLAS_OPENROUTER_API_KEY``. None when the passed document is
    unreadable."""
    document = env.get(ENV_SELF_TEST_KEYS, "")
    if not document:
        key = env.get(ENV_OPENROUTER_KEY, "").strip()
        return [_SelfTestKey("default", KIND_OPENROUTER, key)] if key else []
    try:
        return [
            _SelfTestKey(
                name=str(item["name"]),
                kind=str(item["kind"]),
                key=str(item["key"]),
                providers=",".join(item["providers"]),
                require_zdr=bool(item["require_zdr"]),
                key_ceiling=Decimal(str(item["key_ceiling_usd"])),
                model_filter=str(item["model_filter"]),
            )
            for item in json.loads(document)
        ]
    except (ValueError, TypeError, KeyError, ArithmeticError):
        return None


def _self_test_one_key(
    args: argparse.Namespace,
    env: Mapping[str, str],
    telemetry: Telemetry,
    entry: _SelfTestKey,
) -> str | None:
    """One key's outcome: `ok`, `refused` or `unreachable`, or None when
    the source's model filter excludes the configured model, so no review
    would use it."""
    try:
        if entry.kind == KIND_OPENCODE_GO:
            if not filter_allows(entry.model_filter, model_route(env).model_id):
                return None
            telemetry.span(
                "self-test",
                f"model key status ({entry.name})",
                lambda: go_usage_probe(entry.key),
            )
        else:
            route = model_route(
                env, providers=entry.providers, require_zdr=entry.require_zdr
            )
            if not filter_allows(entry.model_filter, route.model_id):
                return None
            factory = getattr(args, "openrouter_factory", None) or _self_test_openrouter
            provider = factory(entry.key, CallLimits())
            provider.configure(route)
            provider.key_ceiling = entry.key_ceiling
            provider.attribution = Attribution.from_env(env, "self-test")
            telemetry.span(
                "self-test", f"model key status ({entry.name})", provider.preflight
            )
            telemetry.span(
                "self-test", f"model route ({entry.name})", provider.load_terms
            )
    except KeyRefusedError as exc:
        # A spent Go window comes back, so only its refused key is a fault.
        spent_go = (
            entry.kind == KIND_OPENCODE_GO and exc.review_error != KEY_AUTH_REFUSED
        )
        return "ok" if spent_go else "refused"
    except PricingUnknownError:
        return "refused"
    except (BoundaryError, ValueError):
        return "unreachable"
    return "ok"


# The model checks share one budget, checked before each key, so a few
# stalled keys cannot run the child past its own deadline; a key left
# unchecked reads `unreachable`. Each request is bounded too.
SELF_TEST_MODEL_BUDGET_S = 60.0
SELF_TEST_REQUEST_TIMEOUT_S = 10.0
_self_test_clock = time.monotonic


def _self_test_openrouter(key: str, limits: CallLimits) -> OpenRouterProvider:
    return OpenRouterProvider(
        UrllibTransport(wall_clock=True),
        key,
        limits=limits,
        sleep=time.sleep,
        timeout_s=SELF_TEST_REQUEST_TIMEOUT_S,
    )


def _self_test_model(
    args: argparse.Namespace, env: Mapping[str, str], telemetry: Telemetry
) -> str:
    """The model keys' reachability with no completion: each key's own
    status and, for OpenRouter, the route's endpoint list, the same reads
    a review's preflight makes, so nothing is billed. Every funding
    source is checked on its own route (providers, ZDR setting, key
    ceiling), so a dead fallback key shows up before it is needed, and a
    source whose model filter excludes the configured model is left out.
    `skipped` when no key is checked, `refused` when any key or route is
    refused, `unreachable` when none is refused but one fails otherwise.
    Fixed labels only."""
    keys = _self_test_keys(env)
    if keys is None:
        return "unreachable"
    outcomes: set[str] = set()
    started = _self_test_clock()
    for entry in keys:
        if _self_test_clock() - started > SELF_TEST_MODEL_BUDGET_S:
            outcomes.add("unreachable")
            continue
        outcome = _self_test_one_key(args, env, telemetry, entry)
        if outcome is not None:
            outcomes.add(outcome)
    if not outcomes:
        return "skipped"
    for label in ("refused", "unreachable"):
        if label in outcomes:
            return label
    return "ok"


def _probe_self_test(
    args: argparse.Namespace, run: _Run, out: TextIO, telemetry: Telemetry
) -> bool:
    """The service's periodic self-test (D1216): one fresh disposable
    runner through the review's own provisioning -- create, the deny-all
    flip and its read-back -- then the behavioral egress proof on it, and
    the model route's no-cost preflight. One JSON line, prefixed
    `self-test: `, carries the result for the service to read: fixed
    labels and counts only, never an error's text, because `/status`
    shows it without a signature."""
    clock: Clock = SystemClock()
    ledger = FileLedger(
        _state_dir(args, run.env) / "runners.ledger",
        backend=_sprites_backend(run.env),
    )
    child = Telemetry(
        clock, telemetry.sink, scrub=telemetry.scrub, mirror=telemetry.mirror
    )

    def body(session: Session) -> str:
        session.prove_egress()
        return SELF_TEST_NOTE

    try:
        report = run_session(
            args.sprites_factory(run.env),
            ledger,
            body,
            name=runner_name(clock),
            deadline_s=args.deadline_seconds,
            clock=clock,
            telemetry=child,
            first_frame_s=args.first_frame_seconds,
            unique_names=True,
        )
        failure, step = report.failure, report.failure_step
        status = report.status.value
    except CreateRefusedError:
        failure, step, status = skip_causes.SANDBOX_REFUSED, "create", "failed"
    runner_ok = status == RunnerStatus.COMPLETED.value
    egress = _self_test_egress(child.events) if runner_ok else "not run"
    model = _self_test_model(args, run.env, telemetry)
    ok = runner_ok and egress == "held" and model in {"ok", "skipped"}
    labels = {
        "runner": status,
        "failure": failure,
        "step": step,
        "egress": egress,
        "model": model,
    }
    telemetry.record("self-test", "result", labels, status=OK if ok else ERROR)
    result = {"ok": ok, **labels}
    out.write(SELF_TEST_PREFIX + json.dumps(result, sort_keys=True) + "\n")
    return ok


_PROBE_SEQUENCES: dict[
    str,
    Callable[[argparse.Namespace, _Run, TextIO, Telemetry], bool],
] = {
    "protocol": _probe_protocol,
    "review": _probe_review_sequence,
    "setup-timing": _probe_setup_timing,
    "self-test": _probe_self_test,
}


def _add_agentic_review_args(p: argparse.ArgumentParser) -> None:
    """The arguments `agentic-review` and `eval-run` share: everything
    about running a review; the command parsers set their own handler and
    their own extras."""
    p.add_argument("--event", help="JSON file with repo, pr_number, head_sha")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="fixtures + in-memory runner; no credentials and no model spend",
    )
    p.add_argument(
        "--fixtures",
        help="fixture directory for --dry-run (default: the event file's directory)",
    )
    p.add_argument(
        "--lens-script",
        help=(
            "dry-run only: the JSON lens script the fake model replays "
            "(default: scenarios/blocker.json in the fixture directory, "
            "when the fixture ships one)"
        ),
    )
    p.add_argument("--out", help="write the draft here instead of stdout")
    p.add_argument(
        "--include-issues",
        action="store_true",
        help="opt in to fetching issues the PR closes",
    )
    p.add_argument(
        "--depth",
        choices=[d.value for d in Depth],
        default=Depth.REVIEW.value,
        help="triage runs the critical tier and does not call the picker",
    )
    p.add_argument(
        "--pool-size",
        dest="pool_size",
        default=None,
        help=(
            "lenses at once, 1 to 16 "
            f"(env {AGENTIC_ENV['pool_size']}; {AGENTIC_POOL} when unset)"
        ),
    )
    _events_arg(p)
    _agentic_limit_args(p)
    _model_args(p)
    _key_ceiling_arg(p)
    p.add_argument("--provider", choices=PROVIDER_CHOICES, default="offline")
    p.add_argument(
        "--round-log",
        help=(
            "round log path; the caller-chosen location D67 left open "
            "(default: <state-dir>/rounds.jsonl)"
        ),
    )
    p.add_argument(
        "--allow-live-inference",
        action="store_true",
        help="required with --provider openrouter; spends real money (capped)",
    )


# What `add_subparsers` returns; argparse gives the type no public name.
type _Subparsers = argparse._SubParsersAction[argparse.ArgumentParser]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atlas_reviewer",
        description="Manual Code Quality Atlas review (draft only).",
    )
    parser.add_argument(
        "--state-dir",
        help=f"controller-local state (default: ${ENV_STATE_DIR} or {DEFAULT_STATE_DIR})",
    )
    parser.set_defaults(
        sprites_factory=_live_sprites,
        openrouter_factory=_live_openrouter,
        tenant_factory=_live_tenant,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    _add_review_command(sub)
    _add_agentic_review_command(sub)
    _add_eval_run_command(sub)
    _add_sweep_command(sub)
    _add_eval_command(sub)
    _add_eval_parity_command(sub)
    _add_eval_bench_command(sub)
    _add_bench_export_reviewbench_command(sub)
    _add_bench_fetch_command(sub)
    _add_bench_probe_command(sub)
    _add_probe_runner_command(sub)
    _add_funding_spend_command(sub)
    _add_audit_plan_command(sub)
    _add_audit_fixture_command(sub)
    _add_snapshot_build_command(sub)
    _add_bake_toolchain_command(sub)
    return parser


def _add_review_command(sub: _Subparsers) -> None:
    rev = sub.add_parser("review", help="review one PR event and write a draft")
    rev.add_argument(
        "--event", required=True, help="JSON file with repo, pr_number, head_sha"
    )
    rev.add_argument(
        "--dry-run",
        action="store_true",
        help="fixtures + fake runner + offline provider; no credentials",
    )
    rev.add_argument(
        "--fixtures",
        help="fixture directory for --dry-run (default: the event file's directory)",
    )
    rev.add_argument("--out", help="write the draft here instead of stdout")
    rev.add_argument(
        "--expect",
        action="append",
        default=[],
        metavar="KIND:NAME",
        help="evidence that must exist",
    )
    rev.add_argument(
        "--include-issues",
        action="store_true",
        help="opt in to fetching issues the PR closes",
    )
    rev.add_argument(
        "--deadline-seconds",
        type=_positive_seconds,
        default=600.0,
        help="external runner deadline",
    )
    rev.add_argument(
        "--max-model-calls",
        type=int,
        default=MAX_MODEL_CALLS,
        help=(
            "model calls per review, retries included: one for the lens picker "
            "(except at triage depth, or when no picked lens could fit), the rest "
            f"for diff parts (1-{MAX_MODEL_CALLS})"
        ),
    )
    rev.add_argument(
        "--diff-chars-per-call",
        type=int,
        default=DEFAULT_DIFF_CHARS_PER_CALL,
        help=(
            "most diff characters a model call may carry; each review shrinks "
            "parts further to fit its measured prompt under the token bound"
        ),
    )
    rev.add_argument(
        "--depth",
        choices=[d.value for d in Depth],
        default=Depth.REVIEW.value,
        help="the atlas depth mode: triage runs the critical tier with no picker call",
    )
    _events_arg(rev)
    _model_args(rev)
    _key_ceiling_arg(rev)
    rev.add_argument("--provider", choices=PROVIDER_CHOICES, default="offline")
    rev.add_argument(
        "--allow-live-inference",
        action="store_true",
        help="required with --provider openrouter; spends real money (capped)",
    )
    _first_frame_arg(rev)
    rev.set_defaults(handler=_cmd_review)


def _add_agentic_review_command(sub: _Subparsers) -> None:
    ag = sub.add_parser(
        "agentic-review",
        help="review one PR with every selected lens and write one draft",
    )
    _add_agentic_review_args(ag)
    ag.set_defaults(handler=_cmd_agentic_review)


def _add_eval_run_command(sub: _Subparsers) -> None:
    evr = sub.add_parser(
        "eval-run",
        help=(
            "run the real review path over a recorded fixture: the live "
            "context builders, the product's own coordinator, one draft "
            "and an eval-parity run file -- offline against a scripted "
            "model, live with --allow-live-inference (issue #713's "
            "harness-parity slice)"
        ),
    )
    _add_agentic_review_args(evr)
    evr.add_argument(
        "--fixture",
        required=True,
        help=(
            "the fixture directory: event.json, the PR snapshot at the "
            "anchor (pull.json, pull.diff, comments, threads, check "
            "runs), and the source trees"
        ),
    )
    evr.add_argument(
        "--lenses",
        help=(
            "picker (the default selection) | owners (the parity key's "
            "lenses for this fixture's PR) | a comma-separated lens list"
        ),
    )
    evr.add_argument(
        "--repetition",
        type=int,
        default=1,
        help="the run file's repetition field (the 2-of-3 gate's rep)",
    )
    evr.add_argument(
        "--run-file",
        help="write the eval-parity run file here from the review",
    )
    evr.add_argument(
        "--tool-log",
        help="log every tool result as the model saw it, rendered and capped, to this JSONL file",
    )
    evr.add_argument(
        "--usage-log",
        help=(
            "log every settled lens model call to this JSONL file, one "
            "object per call naming the lens, the attempt, the seconds, "
            "the settled cost, the token and cache counts, and the served "
            "provider -- and with it, refuse a response the route's pin "
            "does not allow: the run exits 6 and names the call"
        ),
    )
    evr.add_argument(
        "--staged-python",
        help=(
            "the interpreter the staged runner probes for its setup phase "
            "and its pytest (D98): the eval's own interpreter by default, "
            "so the fixture's declared setup -- the pip install that "
            "stages pytest -- runs with a pip that can drive it"
        ),
    )
    evr.set_defaults(handler=_cmd_eval_run)


def _add_sweep_command(sub: _Subparsers) -> None:
    swp = sub.add_parser(
        "sweep", help="destroy runners a crashed review left in the ledger"
    )
    swp.add_argument(
        "--runner",
        action="append",
        default=[],
        metavar="NAME",
        help="also destroy this runner, recorded in another state dir's ledger",
    )
    swp.add_argument(
        "--event",
        help="also destroy every runner that reviews of this event file made",
    )
    swp.add_argument(
        "--force-live",
        action="store_true",
        help="required to delete anything: you checked no review using it runs",
    )
    swp.set_defaults(handler=_cmd_sweep)


def _add_eval_command(sub: _Subparsers) -> None:
    ev = sub.add_parser(
        "eval",
        help="score recorded reviews against reference fixtures (offline)",
    )
    ev.add_argument(
        "--fixtures",
        required=True,
        help="directory of reference rows and optional candidate pairs",
    )
    ev.add_argument(
        "--head",
        help="commit the gate must have a passing pair for",
    )
    ev.add_argument(
        "--gate",
        action="store_true",
        help="exit 1 unless every row is a passing pair, one matches --head, "
        "and one records over_context_window",
    )
    ev.set_defaults(handler=_cmd_eval)


def _add_eval_parity_command(sub: _Subparsers) -> None:
    parity = sub.add_parser(
        "eval-parity",
        help="score recorded runs against the parity key (offline)",
    )
    parity.add_argument(
        "--runs",
        required=True,
        help="directory of recorded run JSON files",
    )
    parity.add_argument(
        "--key",
        help="parity key directory (default: the checked-in key)",
    )
    parity.set_defaults(handler=_cmd_eval_parity)


def _add_eval_bench_command(sub: _Subparsers) -> None:
    bench = sub.add_parser(
        "eval-bench",
        help="score recorded runs against a benchmark's golden rows "
        "(offline, informational -- never a gate)",
    )
    bench.add_argument(
        "--runs",
        required=True,
        help="directory of recorded run JSON files, the eval-run run file's shape",
    )
    bench.add_argument(
        "--rows",
        required=True,
        help="directory of benchmark row JSON files, one file per dataset "
        "version (the checked-in fixture slice, or a fetched dataset)",
    )
    bench.add_argument(
        "--version",
        help="score one dataset version only (default: every version the rows carry)",
    )
    bench.set_defaults(handler=_cmd_eval_bench)


def _add_bench_export_reviewbench_command(sub: _Subparsers) -> None:
    export = sub.add_parser(
        "bench-export-reviewbench",
        help="write recorded runs as ReviewBench judging input "
        "(offline; the benchmark's own CLI does the judging)",
    )
    export.add_argument(
        "--runs",
        required=True,
        help="directory of recorded run JSON files, the eval-run run file's shape",
    )
    export.add_argument(
        "--manifest",
        required=True,
        help="the benchmark's corpus/manifest.json; runs are matched to "
        "its pull requests by head commit",
    )
    export.add_argument(
        "--agent",
        required=True,
        help="the reviewer's name, written as agent and producer",
    )
    export.add_argument(
        "--out",
        required=True,
        help="directory to write one judging-input JSON file per run, "
        "under one r<N>/ directory per repetition",
    )
    export.add_argument(
        "--fixtures",
        help="directory of the eval fixtures the runs reviewed (each with "
        "snapshot.json and source.tar.gz); whole-file findings are then "
        "exported with their quote's head lines, or the whole file's span. "
        "Without it they are left out",
    )
    export.set_defaults(handler=_cmd_bench_export_reviewbench)


def _add_bench_fetch_command(sub: _Subparsers) -> None:
    fetch = sub.add_parser(
        "bench-fetch",
        help="fetch one AACR-Bench version into a scratch directory, "
        "license and card kept alongside (the command's one network use)",
    )
    fetch.add_argument(
        "--version",
        required=True,
        help="the dataset version to fetch (v1 mixed, v2 positive-only)",
    )
    fetch.add_argument(
        "--dest",
        required=True,
        help="the scratch directory to fetch into; it must not already "
        "hold the version's file",
    )
    fetch.set_defaults(handler=_cmd_bench_fetch)


def _add_bench_probe_command(sub: _Subparsers) -> None:
    probe = sub.add_parser(
        "bench-probe",
        help="one benchmark pull request end to end -- the review, the "
        "span-graded score, the vendor's judge, the verify step -- one "
        "informational report",
    )
    probe.add_argument(
        "--rows", required=True, help="the fetched dataset's row directory"
    )
    probe.add_argument(
        "--pr",
        type=int,
        required=True,
        help="the benchmark pull request to probe (its rows must be in --rows)",
    )
    probe.add_argument(
        "--fixture",
        required=True,
        help="the PR's snapshot fixture, built by snapshot-build with "
        "--cut-before-first-remark so the golden comments never reach the review",
    )
    probe.add_argument("--out", required=True, help="the draft's path")
    probe.add_argument("--run-file", required=True, help="the review's run file")
    probe.add_argument("--report", required=True, help="the probe's report JSON")
    probe.add_argument(
        "--state-dir",
        # Unset, the top-level --state-dir stands: a default here would
        # replace it.
        default=argparse.SUPPRESS,
        help="pass-through to the review run (default: `state` beside the run "
        f"file, unless the top-level --state-dir or ${ENV_STATE_DIR} is set)",
    )
    probe.add_argument("--lenses", help="pass-through: the review's lens selection")
    probe.add_argument("--depth", help="pass-through: the review's depth mode")
    probe.add_argument(
        "--pool-size",
        dest="pool_size",
        help="pass-through: the review's lens pool size",
    )
    probe.add_argument(
        "--lens-script",
        help="pass-through: the scripted lens replies that drive the offline review",
    )
    probe.add_argument("--model", help="pass-through: the review's model")
    _key_ceiling_arg(probe)
    probe.add_argument(
        "--probe-ceiling-usd",
        default=None,
        help=(
            "the probe's dollar ceiling on the live judge's and the live "
            f"verify step's spend (env {ENV_PROBE_CEILING_USD}); the "
            "planned calls' worst case is priced against it before the "
            "first one is sent, the judge's own budget caps at it, and "
            "the verify step's budget caps at what it has left after the "
            "judge's calls settle"
        ),
    )
    probe.add_argument(
        "--provider",
        choices=PROVIDER_CHOICES,
        default=None,
        help=(
            "pass-through: the review's provider; a live probe defaults "
            "to openrouter (the offline rehearsal needs none)"
        ),
    )
    probe.add_argument(
        "--repetition",
        type=int,
        default=1,
        help="the run file's repetition field",
    )
    probe.add_argument(
        "--allow-live-inference",
        action="store_true",
        help="the operator's live run: the review, the judge and the verify "
        "step spend real money against the operator's own key",
    )
    probe.add_argument(
        "--judge-script",
        help="the scripted judge's script for the offline rehearsal: a JSON "
        "object mapping a generated comment's text to the reference numbers "
        "it covers",
    )
    probe.add_argument(
        "--judge-model",
        help="the live judge's model, run with the benchmark's own judge "
        "prompt; needs --allow-live-inference",
    )
    probe.add_argument(
        "--verify-script",
        help="the scripted verify replies for the offline rehearsal: a JSON "
        'object {"drop": {row_id: reason}}',
    )
    probe.add_argument(
        "--verify-model",
        help="the live verify step's model (default: ATLAS_MODEL or the "
        "review's default); needs --allow-live-inference",
    )
    probe.set_defaults(handler=_cmd_bench_probe)


def _add_probe_runner_command(sub: _Subparsers) -> None:
    probe = sub.add_parser(
        "probe-runner",
        help=(
            "live Sprites check without a model: the protocol, the review's "
            "exec sequence, or the setup phase timed"
        ),
    )
    probe.add_argument(
        "--deadline-seconds",
        type=_positive_seconds,
        default=PROBE_DEADLINE_S,
        help=(
            "per-runner wall clock; the default 600 fits the protocol "
            "probe's payloads, whose 8 MiB upload runs as one chunked "
            "exec after another -- the old 120s default predated them"
        ),
    )
    probe.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help=(
            "--sequence protocol: Sprites probed at once (issue #913: the "
            f"failures it catches need several in flight; default {PROBE_CONCURRENCY}, "
            f"at most {PROBE_CONCURRENCY_MAX}); --sequence setup-timing: "
            "one runner unless this is given"
        ),
    )
    probe.add_argument(
        "--sequence",
        choices=tuple(_PROBE_SEQUENCES),
        default="protocol",
        help="protocol: tool check, framing, 3 MiB stdin; review: tool check, "
        "upload, unpack and tools, exactly as a review runs them; "
        "setup-timing: the repo's declared setup phase, timed on a fresh "
        "runner; self-test: the service's periodic check -- a fresh runner's "
        "deny-all flip and egress proof, and the model route's no-cost "
        "preflight",
    )
    probe.add_argument("--tarball", help="--sequence review: a local .tar.gz checkout")
    probe.add_argument(
        "--event",
        help="--sequence review: fetch the head-SHA tarball via the GitHub App",
    )
    probe.add_argument(
        "--tools",
        choices=("trivial", "review"),
        default="trivial",
        help="--sequence review: a trivial file count, or the review's default tools",
    )
    probe.add_argument(
        "--setup-review-md",
        default="REVIEW.md",
        help=(
            "--sequence setup-timing: the local REVIEW.md carrying the "
            "repo's setup spec (default: REVIEW.md in the current directory)"
        ),
    )
    probe.add_argument(
        "--setup-ceiling-seconds",
        type=_positive_seconds,
        default=SETUP_TIMING_CEILING_S,
        help=(
            "--sequence setup-timing: a setup command's wait over this "
            f"fails the probe (default {SETUP_TIMING_CEILING_S:g})"
        ),
    )
    _events_arg(probe)
    _first_frame_arg(probe)
    probe.set_defaults(handler=_cmd_probe)


def _add_funding_spend_command(sub: _Subparsers) -> None:
    funding = sub.add_parser(
        "funding-spend",
        help="print one day's settled spend by funding source",
    )
    funding.add_argument("--repo", required=True, help="owner/name")
    funding.add_argument(
        "--day",
        help="UTC day YYYY-MM-DD (default: today)",
    )
    funding.set_defaults(handler=_cmd_funding_spend)


def _add_audit_plan_command(sub: _Subparsers) -> None:
    aplan = sub.add_parser(
        "audit-plan",
        help="print what a full repo audit would cover and cost (no model calls)",
    )
    aplan.add_argument("--root", default=".", help="repository checkout to plan for")
    aplan.add_argument("--tier", choices=repo_audit.TIERS, help="audit tier")
    aplan.add_argument("--spent-today", default="0", help="USD already spent today")
    aplan.add_argument("--spent-month", default="0", help="USD spent this month")
    aplan.add_argument(
        "--repo-cap",
        help="the repo's effective daily cap in USD (default: the audit setting alone)",
    )
    aplan.add_argument(
        "--hours-since-last",
        help="hours since the repo's last audit, for the minimum-interval gate",
    )
    aplan.add_argument(
        "--all-skipped",
        action="store_true",
        help="list every skipped shard, not the first 20",
    )
    aplan.set_defaults(handler=_cmd_audit_plan)


def _add_audit_fixture_command(sub: _Subparsers) -> None:
    afix = sub.add_parser(
        "audit-fixture",
        help="write one planned repo-audit shard as an eval fixture (no model calls)",
    )
    afix.add_argument("--root", default=".", help="repository checkout")
    afix.add_argument("--out", required=True, help="empty directory for the fixture")
    afix.add_argument(
        "--shard", help="shard name from audit-plan (default: the top one)"
    )
    afix.add_argument("--tier", choices=repo_audit.TIERS, help="audit tier")
    afix.add_argument("--repo", default=audit_fixture.DEFAULT_REPO, help="owner/name")
    afix.add_argument(
        "--review-ceiling-usd",
        help="the operator's per-review ceiling for the run (default: "
        "ATLAS_REVIEW_CEILING_USD, else $10); the fixture's ceiling is the "
        "lower of this and the audit run budget and is fixed when the fixture "
        "is written, so a lower value given to eval-run later does not apply",
    )
    afix.set_defaults(handler=_cmd_audit_fixture)


def _add_snapshot_build_command(sub: _Subparsers) -> None:
    snap = sub.add_parser(
        "snapshot-build",
        help="build a recorded eval fixture at a PR's anchor head "
        "(read-only GitHub reads; the build step's one network use)",
    )
    snap.add_argument("--repo", required=True, help="owner/name")
    snap.add_argument("--pr", type=int, required=True, help="the pull request number")
    snap.add_argument(
        "--head-sha",
        required=True,
        help="the anchor head: the commit the recorded review reviewed",
    )
    snap.add_argument(
        "--base-sha",
        required=True,
        help="the merge base the anchor's diff is against",
    )
    snap.add_argument(
        "--branch",
        required=True,
        help="the PR's head branch name, the CI runs listing is read under",
    )
    snap.add_argument(
        "--cutoff",
        help="keep remarks posted strictly before this ISO-8601 instant "
        "(default: the anchor commit's committer date)",
    )
    snap.add_argument(
        "--cut-before-first-remark",
        action="store_true",
        help="cut the fixture at or before the first review remark instead of "
        "the anchor push -- a benchmark pull request's graded comments are the "
        "answers, and the reviewed model must never read them; the flag is "
        "recorded in the fixture's manifest and bench-probe refuses a fixture "
        "without it. Not covered by the flag: the PR's own body and the "
        "commits' messages -- check those when the conversation could carry "
        "the answers",
    )
    snap.add_argument(
        "--body-file",
        help="replace pull.json's body with this file's text, when GitHub's "
        "current body is not the anchor-time one (e.g. #661's round-5 body)",
    )
    snap.add_argument(
        "--max-logs",
        type=int,
        default=20,
        help="how many job logs the fixture carries (failing jobs first)",
    )
    snap.add_argument("--out", required=True, help="the fixture directory to write")
    snap.add_argument(
        "--repo-root",
        default=".",
        help="the local checkout the git side reads (default: the working "
        "directory; the anchor commits are fetched into it when absent)",
    )
    snap.set_defaults(handler=_cmd_snapshot_build)


def _add_bake_toolchain_command(sub: _Subparsers) -> None:
    bake = sub.add_parser(
        "bake-toolchain",
        help="bake a repo's toolchain archive from its setup spec (offline)",
    )
    bake.add_argument(
        "--review-md",
        required=True,
        help="the REVIEW.md carrying the repo's review_setup_commands: spec",
    )
    bake.add_argument(
        "--file",
        action="append",
        metavar="NAME=PATH",
        help="one declared setup file's local copy, fetched from the same "
        "default branch the spec came from; repeat per declared file",
    )
    bake.add_argument(
        "--out",
        required=True,
        help="directory the archive is written into, named by the spec's "
        "identity so a stale archive is visible in its name",
    )
    bake.add_argument(
        "--workspace",
        required=True,
        help="scratch directory the bake scaffolds its venv and runs the "
        "spec's commands in",
    )
    bake.add_argument(
        "--python",
        default=sys.executable,
        help="the interpreter that creates the bake venv (default: the one "
        "running this command); on a trusted host it should match the "
        "Sprite image's own interpreter",
    )
    bake.add_argument(
        "--env",
        action="append",
        metavar="NAME=VALUE",
        help="one variable the bake's commands genuinely need and the "
        "minimal environment would otherwise drop (a proxy, say); "
        "repeat as needed -- nothing else of the host's environment "
        "crosses into the commands",
    )
    bake.set_defaults(handler=_cmd_bake_toolchain)


def _first_frame_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--first-frame-seconds",
        type=_positive_seconds,
        default=FIRST_FRAME_BUDGET_S,
        help="fail an exec that sends no input if no output byte arrives in this time",
    )


def _positive_seconds(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return value


def _model_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--model",
        default=None,
        help=(
            "OpenRouter model id (env ATLAS_MODEL; default "
            "anthropic/claude-haiku-5.5). A response from any other model "
            "is rejected."
        ),
    )
    parser.add_argument(
        "--providers",
        default=None,
        help=(
            "comma-separated provider slugs for provider.only (env "
            "ATLAS_PROVIDERS; default for an anthropic model is the single "
            "endpoint google-vertex/global, and "
            "amazon-bedrock,google-vertex/europe,google-vertex/global,"
            "google-vertex/us for any other model). One slug pins that "
            "provider. A slug with no pure-ZDR endpoint for the model is "
            "refused."
        ),
    )
    parser.add_argument(
        "--allow-safety-retention",
        action="store_true",
        help=(
            "allow OpenRouter Safety Retention endpoints (env "
            "ATLAS_ALLOW_SAFETY_RETENTION=true). Off by default: a request "
            "stays on pure zero-data-retention endpoints."
        ),
    )
    parser.add_argument(
        "--no-require-zdr",
        action="store_true",
        help=(
            "do not require zero-data-retention endpoints (env "
            "ATLAS_REQUIRE_ZDR=false). Off by default, so zdr stays true. "
            "data_collection deny, allow_fallbacks false, and provider.only "
            "stay. The flag wins over a true environment variable."
        ),
    )


def _key_ceiling_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--key-ceiling-usd",
        default=None,
        help=(
            "most the OpenRouter key's own credit limit may be "
            "(env ATLAS_KEY_CEILING_USD); unset, the key's own limit is "
            "not checked and the per-review budgets cap the spend. A "
            "preflight that finds a higher limit names this setting."
        ),
    )


def _agentic_limit_args(parser: argparse.ArgumentParser) -> None:
    """The agentic limit flags. `agentic-review` applies them. The one-shot
    `review` command does not accept them."""
    note = "This command applies it."
    flags = (
        (
            "--reservation-usd",
            "reservation_usd",
            "per-review dollar reservation; unset, a multi-lens review derives it from the per-lens budget and the planned lens count (D68)",
        ),
        (
            "--max-calls",
            "max_calls",
            "model calls per agentic review; unset, a multi-lens review derives it from the per-lens budget and the planned lens count (D68)",
        ),
        ("--max-turns", "max_turns", "model turns per lens"),
        ("--lens-wall-seconds", "lens_wall_s", "seconds per lens"),
        (
            "--review-wall-seconds",
            "review_wall_s",
            "seconds per review; unset, a multi-lens review raises it to the lens wall times the planned waves when that is higher (D68)",
        ),
        (
            "--create-concurrency",
            "create_concurrency",
            "Sprites created at once across the review's lens pool",
        ),
        (
            "--create-retries",
            "create_retries",
            "times a rate-limited Sprite create waits and retries before giving up",
        ),
        (
            "--max-input-tokens",
            "max_input_tokens",
            "per-call input cap; default is the model's context minus the output reserve",
        ),
        (
            "--max-output-tokens",
            "max_output_tokens",
            "per-call output cap; unset uses a quarter of the endpoint context when the completion limit is larger, otherwise that limit, and never more than 16,000. A value set here is not held to that ceiling",
        ),
        (
            "--reasoning-max-tokens",
            "reasoning_max_tokens",
            "reasoning hint sent on the request; the reservation does not depend on it; set, it replaces the reasoning effort",
        ),
        (
            "--reasoning-effort",
            "reasoning_effort",
            "reasoning effort sent on the request, low, medium or high (default medium); set only when --reasoning-max-tokens is not; the reservation does not depend on it",
        ),
        (
            "--diff-prefix-share",
            "diff_prefix_share",
            "largest share of the per-call input cap the shared diff prefix may take; 0 pages every review through diff_file as before the shared prefix (D65)",
        ),
        (
            "--page-mask-share",
            "page_mask_share",
            "share of the per-call input cap at which read diff pages are replaced by a controller note on the paged path; 0 never masks (D1085)",
        ),
        (
            "--page-mask-tokens",
            "page_mask_tokens",
            "cap, in tokens, on the input cap that --page-mask-share is measured against, so a huge diff's conversation is masked near a pricing line instead of near a million tokens; 0 uses the model's own cap",
        ),
        (
            "--per-lens-calls",
            "per_lens_calls",
            "per-lens model-call budget a multi-lens review's call cap derives from (D68)",
        ),
        (
            "--per-lens-usd",
            "per_lens_usd",
            "per-lens dollar budget a multi-lens review's reservation derives from (D68)",
        ),
        (
            "--review-ceiling-usd",
            "review_ceiling_usd",
            "the absolute per-review dollar ceiling the derived reservation clamps to (D68); the reviewed repo's REVIEW.md may override it",
        ),
        (
            "--call-retries",
            "call_retries",
            "times a failed model call is sent again, 0 to 3",
        ),
        (
            "--min-output-tokens",
            "min_output_tokens",
            "smallest output cap a call is fitted to when the reservation is short",
        ),
    )
    for flag, name, meaning in flags:
        parser.add_argument(
            flag,
            dest=name,
            default=None,
            help=(f"{meaning} (env {AGENTIC_ENV[name]}; default when unset). {note}"),
        )


def _events_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--events", help="telemetry JSONL file (default: under <state dir>/telemetry/)"
    )


def _cmd_eval(args: argparse.Namespace, run: _Run) -> int:
    """Score recorded fixtures. No model call and no network."""
    try:
        report = load_directory(Path(args.fixtures), head=args.head)
    except EvalFormatError as exc:
        raise UsageError(str(exc)) from exc
    run.out.write(json.dumps(report, indent=2) + "\n")
    if args.gate and not report["gate_pass"]:
        return 1
    return EXIT_OK


def _cmd_eval_parity(args: argparse.Namespace, run: _Run) -> int:
    """Score recorded runs against the parity key. No model call and no network."""
    try:
        findings = load_key(Path(args.key) if args.key else KEY_DIR)
        runs = load_runs(Path(args.runs))
        report = score_parity(findings, runs)
    except EvalFormatError as exc:
        raise UsageError(str(exc)) from exc
    run.out.write(json.dumps(report, indent=2) + "\n")
    return EXIT_OK if report["gate_pass"] else 1


def _run_file_model(
    args: argparse.Namespace, env: Mapping[str, str], tier_model: str | None = None
) -> str:
    """The model a run file records: "recorded-fixture" for an offline
    run, whatever model was named, since no model produced it (#1437); then
    the one asked for, else the model a
    tier switch moved the live review to, else the environment's, else
    OpenRouter's default when the run went live there (a live run once
    recorded "recorded-fixture", which mislabels it), and
    "recorded-fixture" for a tenant run."""
    if getattr(args, "dry_run", False):
        return "recorded-fixture"
    if args.model:
        return str(args.model)
    if tier_model:
        return tier_model
    if env.get("ATLAS_MODEL"):
        return env["ATLAS_MODEL"]
    if getattr(args, "provider", None) == "openrouter" and getattr(
        args, "allow_live_inference", False
    ):
        return MODEL_ID
    return "recorded-fixture"


def _cmd_bench_export_reviewbench(args: argparse.Namespace, run: _Run) -> int:
    """Write recorded runs as ReviewBench judging input.

    Offline and score-free: each run becomes one file in the
    benchmark's judging-input format, and a summary naming every
    finding left out (and why) is printed as JSON. The benchmark's own
    judging CLI scores the files."""
    try:
        pulls = reviewbench_manifest(Path(args.manifest))
        recorded = reviewbench_runs(Path(args.runs))
        heads = (
            None
            if args.fixtures is None
            else reviewbench_heads(
                Path(args.fixtures), recorded, _configured_source_limits(run.env)
            )
        )
        summary = reviewbench_write(recorded, pulls, args.agent, Path(args.out), heads)
    except EvalFormatError as exc:
        raise UsageError(str(exc)) from exc
    print(json.dumps(summary, indent=2), file=run.out)
    return 0


def _cmd_eval_bench(args: argparse.Namespace, run: _Run) -> int:
    """Score recorded runs against a benchmark's golden rows.

    Offline: the runs are recorded files and the rows are checked in or
    fetched beforehand. Informational only -- the report names no gate
    and the command exits 0 on every report, however the scores read.
    The rows' dataset versions each get their own report; a recorded run
    a version has no rows for is named as skipped, with the reason."""
    if args.version is not None and args.version not in AACR_VERSIONS:
        raise UsageError(f"--version must be one of {list(AACR_VERSIONS)}")
    try:
        rows = bench_load_rows(Path(args.rows), aacr_parse_row)
        # Not the parity gate's loader, which refuses two runs of one pull
        # request number: a benchmark's repositories share numbers.
        recorded = reviewbench_runs(Path(args.runs))
        # The revision of the rows that were actually supplied -- a
        # fetched scratch directory names its own fetch's pin; a
        # directory with no marker is the checked-in fixture slice,
        # whose README carries the pin; an empty marker is refused here
        # with the file named.
        revision = bench_supplied_revision(Path(args.rows))
    except EvalFormatError as exc:
        raise UsageError(str(exc)) from exc
    taken: dict[tuple[int, str, int], str] = {}
    for recorded_run in recorded:
        # Two pull requests can share a head commit.
        slot = (recorded_run.pr, recorded_run.head_sha, recorded_run.repetition)
        if slot in taken:
            raise UsageError(
                f"{recorded_run.name} and {taken[slot]} are both repetition "
                f"{recorded_run.repetition} of head {recorded_run.head_sha}"
            )
        taken[slot] = recorded_run.name
    versions = (args.version,) if args.version else _row_versions(rows)
    benchmarks = []
    for version in versions:
        version_rows = [row for row in rows if row.version == version]
        scored = []
        skipped_runs = []
        for recorded_run in recorded:
            pr_rows = _rows_of_run(version_rows, recorded_run)
            if not pr_rows:
                skipped_runs.append(
                    {
                        "run": recorded_run.name,
                        "pr": recorded_run.pr,
                        "reason": f"the {version} rows carry no rows for "
                        "this pull request at the commit the run reviewed",
                    }
                )
                continue
            scored.append(
                bench_score_run(bench_run_from_parity(recorded_run), pr_rows, version)
            )
        benchmarks.append(
            bench_report(
                scored,
                dataset_version=version,
                dataset_revision=revision,
                runs_skipped=skipped_runs,
            )
        )
    payload = {"benchmarks": benchmarks}
    run.out.write(json.dumps(payload, indent=2) + "\n")
    return EXIT_OK


def _rows_of_run(rows: Sequence[BenchRow], run: ParityRun) -> list[BenchRow]:
    """The run's own pull request's rows. A run file records no repository,
    and two of them can share a number, so the repository is the one with a
    row annotated at the commit the run reviewed (#1439). A row that names
    no commit is graded with its repository's others; it identifies none."""
    numbered = [row for row in rows if row.pr == run.pr]
    repos = {r.repo.casefold() for r in numbered if r.head_commit == run.head_sha}
    return [row for row in numbered if row.repo.casefold() in repos]


def _row_versions(rows: Sequence[BenchRow]) -> tuple[str, ...]:
    seen: list[str] = []
    for row in rows:
        if row.version not in seen:
            seen.append(row.version)
    return tuple(seen)


def _cmd_bench_fetch(args: argparse.Namespace, run: _Run) -> int:
    """Fetch one dataset version into a scratch directory: the annotation
    file, the license and the card kept alongside, the download parsed
    once. The command's one network use; the reviewer's tests and the
    scoring runs stay offline afterward. The scratch directory is the
    report's provenance -- the pinned revision is what was fetched."""
    try:
        path = bench_fetch_dataset(args.version, Path(args.dest))
    except EvalFormatError as exc:
        raise UsageError(str(exc)) from exc
    run.out.write(f"fetched {args.version} to {path}\n")
    return EXIT_OK


def _cmd_bench_probe(args: argparse.Namespace, run: _Run) -> int:
    """One benchmark pull request end to end, one informational report.

    The review runs over the PR's snapshot fixture (the product's own
    `eval-run`, offline scripted or live with --allow-live-inference and
    the operator's key), the span-graded score reads the review's run
    file, the vendor's published metric runs through its own judge --
    the scripted one offline, the live one from the operator's machine
    with its own key -- and the verify step feeds the golden comments
    through the quote check and the merge call. The fixture must be one
    the leak guard recorded: a fixture whose manifest does not carry
    `cut_before_first_remark` is refused, fail closed, because a fixture
    built at the anchor push holds the graded comments -- the answers.
    External benchmark results never gate a merge, so the command exits
    with the review's own code, never with a score."""
    if args.judge_script and args.judge_model:
        raise UsageError("--judge-script and --judge-model are two judges: name one")
    if args.verify_script and args.verify_model:
        raise UsageError(
            "--verify-script and --verify-model are two verify models: name one"
        )
    if args.judge_model and not args.allow_live_inference:
        raise UsageError(
            "--judge-model needs --allow-live-inference: the judge "
            "spends real money, and that is the operator's call"
        )
    if args.verify_model and not args.allow_live_inference:
        raise UsageError("--verify-model needs --allow-live-inference")
    if args.allow_live_inference and args.lens_script:
        raise UsageError(
            "--lens-script is a dry-run fixture: it cannot drive a live "
            "probe -- drop it or drop --allow-live-inference"
        )
    if args.provider is None and args.allow_live_inference:
        # A live review needs a live provider: eval-run defaults to
        # offline, which its own live branch refuses only after the
        # probe's front pass, so the probe resolves the default the
        # operator's live run means and forwards it.
        args.provider = "openrouter"
    # Both files are written after the paid calls, so a path that cannot
    # be written is refused before the first one.
    _check_out_path(args.run_file, "--run-file", makes_parents=True)
    _check_out_path(args.report, "--report", makes_parents=True)
    try:
        rows = bench_load_rows(Path(args.rows), aacr_parse_row)
        # The rows' revision is read here, at the front pass, not where
        # the report is built: an empty revision marker refuses before
        # the review, the judge or the verify step spends anything.
        revision = bench_supplied_revision(Path(args.rows))
    except EvalFormatError as exc:
        raise UsageError(f"--rows {args.rows}: {exc}") from exc
    fixture = Path(args.fixture)
    pr_rows, head_rows = _probe_rows(rows, args.pr, fixture)
    _probe_leak_guard(fixture)
    # The grounding inputs are checked before any review or judge work:
    # on a live probe the refusal must fire before anything spends, so
    # the paid review and the paid judge never run on a fixture whose
    # verify step cannot ground. The archive is opened and checked here
    # too -- a corrupt tree is refused with the file named, before the
    # review reads it.
    # The source limits are parsed at the front pass too, the way the
    # providers are: a mistyped cap variable refuses before anything
    # spends, and the grounding check and the review's eval-run
    # subprocess read the same caps.
    limits = _configured_source_limits(run.env)
    _probe_grounding_inputs(fixture, limits)
    # The probe ceiling is resolved at the front too: an unusable value
    # refuses before the preflights, the review or any planned-call
    # pricing runs.
    ceiling = _probe_ceiling(args, run.env)
    # The live providers are built and preflighted here as well: a
    # missing key or env refuses before the review spends.
    judge_provider = (
        _bench_provider(
            run,
            args.judge_model,
            args,
            getattr(args, "openrouter_factory", None),
        )
        if args.judge_model
        else None
    )
    verify_provider = (
        _bench_provider(
            run,
            args.verify_model or run.env.get("ATLAS_MODEL") or MODEL_ID,
            args,
            getattr(args, "openrouter_factory", None),
        )
        if args.allow_live_inference and args.verify_script is None
        else None
    )
    # The operator's script files are parsed here too, at the same front
    # pass: everything that can refuse refuses before any spend, so a
    # malformed script never costs the review or the judge.
    judge_script = (
        _script_mapping(args.judge_script) if args.judge_script is not None else None
    )
    verify_drops = (
        _verify_drops(args.verify_script) if args.verify_script is not None else None
    )
    # The plan is checked against the ceiling before the review spends:
    # an over-ceiling probe is refused here, so no review attempt is
    # wasted on one the judge and verify steps could not then afford.
    _check_probe_plan_before_review(
        ceiling, judge_provider, verify_provider, head_rows, fixture, limits
    )
    run_file = Path(args.run_file)
    run_file.parent.mkdir(parents=True, exist_ok=True)
    # A run file a previous probe left behind is unlinked before the
    # review, so a review that fails before writing its own cannot leave
    # the stale one standing to be scored as this run's.
    run_file.unlink(missing_ok=True)
    code = _probe_review(args, run, fixture)
    if not run_file.is_file():
        run.err.write("atlas_reviewer: the review wrote no run file; no report\n")
        return code
    try:
        recorded = load_run(run_file)
    except EvalFormatError as exc:
        raise UsageError(f"--run-file {run_file}: {exc}") from exc
    # The probe steps' own budgets are sized here, after the review but
    # before either step's first call: the judge's workload is the
    # review's output, so the plan from the real prompts is computable
    # only now; it is the second ceiling check, after the pre-review
    # estimate, and its refusal must fire before the first judge or
    # verify call spends. The verify step's cap is set later, at what the
    # ceiling has left after the judge's calls settle.
    verify_plan: tuple[CallLimits, Decimal, str | None] | None = None
    if judge_provider is not None or verify_provider is not None:
        verify_plan = _size_probe_steps(
            ceiling,
            judge_provider,
            verify_provider,
            head_rows,
            fixture,
            recorded,
            limits,
            out=run.out,
        )
    benchmarks = []
    for version in _row_versions(pr_rows):
        version_rows = [row for row in pr_rows if row.version == version]
        scored = bench_score_run(bench_run_from_parity(recorded), version_rows, version)
        vendor = _probe_vendor(
            args, recorded, version_rows, judge_script, judge_provider
        )
        benchmarks.append(
            bench_report(
                [scored],
                dataset_version=version,
                dataset_revision=revision,
                vendor=vendor,
            )
        )
    if judge_provider is not None and judge_provider.budget.calls:
        spent = judge_provider.budget.committed_usd()
        made = len(judge_provider.budget.calls)
        run.out.write(
            f"probe judge observed spend: ${spent:.4f} over {made} call(s), "
            f"${spent / made:.6f} a call\n"
        )
    # The verify step's own budget is capped at what the ceiling has left
    # after the judge's calls settled, so the two steps' committed spend
    # cannot pass the ceiling together. A ceiling the judge's calls spent
    # past the verify step's plan degrades the verify step to not_run
    # with that named -- the judge's results are already paid for, so
    # they stay in the report.
    verification = _probe_verify_section(
        args,
        run,
        pr_rows,
        fixture,
        verify_drops,
        verify_provider,
        verify_plan,
        ceiling,
        judge_provider,
        limits,
    )
    payload = {
        "informational": True,
        "gate_policy": GATE_POLICY,
        "pr": args.pr,
        "run_file": str(run_file),
        "benchmarks": benchmarks,
        "verification": verification,
    }
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    run.out.write(f"probe report written to {args.report}\n")
    return code


def _probe_rows(
    rows: Sequence[BenchRow], pr: int, fixture: Path
) -> tuple[list[BenchRow], list[BenchRow]]:
    """The probed pull request's rows, and those of them annotated at the
    fixture's head, which the judge and the verify step can grade. The
    fixture's event says which repository's pull request it is: the rows
    cover many, and their numbers collide (#1439)."""
    numbered = [row for row in rows if row.pr == pr]
    if not numbered:
        raise UsageError(f"the rows carry no rows for pull request {pr}")
    if not (fixture / "event.json").is_file():
        raise UsageError(f"the fixture carries no event.json: {fixture}")
    event = load_event(fixture / "event.json")
    if event.pr_number != pr:
        raise UsageError(
            f"--pr {pr} is not the fixture's pull request, {event.pr_number}"
        )
    own = [row for row in numbered if row.repo.casefold() == event.repo.casefold()]
    if not own:
        raise UsageError(
            f"the rows carry no rows for pull request {pr} of {event.repo}, the "
            "fixture's repository"
        )
    at_head = [r for r in own if other_head_reason(r, event.head_sha) is None]
    if not at_head:
        raise UsageError(
            f"no row for pull request {pr} of {event.repo} was annotated at the "
            f"fixture's head {event.head_sha}, so nothing could be graded"
        )
    return own, at_head


def _probe_verify_section(
    args: argparse.Namespace,
    run: _Run,
    pr_rows: Sequence[BenchRow],
    fixture: Path,
    verify_drops: Mapping[str, str] | None,
    verify_provider: OpenRouterProvider | None,
    verify_plan: tuple[CallLimits, Decimal, str | None] | None,
    ceiling: Decimal,
    judge_provider: OpenRouterProvider | None,
    limits: UnpackLimits,
) -> Mapping[str, Any]:
    """The report's verify section: the verify step run under its own
    budget, or the named reason it did not run.

    The verify step's budget is capped at what the ceiling has left after
    the judge's calls settled, so the two steps' committed spend cannot
    pass the ceiling together. A ceiling the judge's calls spent past the
    verify step's plan degrades the verify step to `not_run` with that
    named -- the judge's results are already paid for, so they stay in
    the report -- rather than refusing and losing the paid work.

    `limits` is the source caps the probe's front pass parsed: the verify
    step reads the head tree under the same object the grounding check
    used, not a second parse of the environment."""
    if verify_provider is None:
        return _probe_verification(
            args, run, pr_rows, fixture, verify_drops, None, limits
        )
    assert verify_plan is not None, "the sizing pass sized the verify step's budget"
    verify_limits, verify_planned, nonce = verify_plan
    not_run_reason = _install_verify_budget(
        ceiling, judge_provider, verify_provider, verify_limits, verify_planned
    )
    if not_run_reason is not None:
        return {
            "not_run": not_run_reason,
            "model": None,
            **_step_spend(verify_provider),
        }
    return _probe_verification(
        args, run, pr_rows, fixture, verify_drops, verify_provider, limits, nonce
    )


def _step_spend(
    provider: OpenRouterProvider | None, since: int = 0
) -> dict[str, float | int | None]:
    """A model-backed section's spend, read off the live provider's own
    budget from call `since` on: `cost_usd`, the dollars committed --
    each call at its settled actual when one was reported, at its
    reservation otherwise, a held reservation included -- and
    `input_tokens` and `output_tokens`, the counts the replies reported,
    named and summed as the run file's are (`TokenTotals`): a call that
    reported none adds nothing, and None means no call reported any.
    Every figure is None when no live provider exists, so an unmeasured
    spend is never read as a zero."""
    if provider is None:
        return {"cost_usd": None, "input_tokens": None, "output_tokens": None}
    calls = provider.budget.calls[since:]
    return {
        "cost_usd": float(sum((c.committed_usd for c in calls), Decimal(0))),
        "input_tokens": _reported_sum(c.input_tokens for c in calls),
        "output_tokens": _reported_sum(c.output_tokens for c in calls),
    }


def _reported_sum(counts: Iterable[int | None]) -> int | None:
    reported = [count for count in counts if count is not None]
    return sum(reported) if reported else None


def _probe_review(args: argparse.Namespace, run: _Run, fixture: Path) -> int:
    """The probe's review, as the product's own `eval-run` runs it: the
    same command, the same flags, so the probe's review is not a
    parallel review path."""
    # The state directory the operator named, by either flag or by the
    # variable; the probe's own default is beside the run file.
    named = args.state_dir or run.env.get(ENV_STATE_DIR)
    state_dir = (
        _state_dir(args, run.env) if named else Path(args.run_file).parent / "state"
    )
    argv = [
        # --state-dir is a top-level option: it goes before the
        # subcommand's name, as the usage line reads.
        "--state-dir",
        str(state_dir),
        "eval-run",
        "--fixture",
        str(fixture),
        "--out",
        args.out,
        "--run-file",
        args.run_file,
        "--repetition",
        str(args.repetition),
    ]
    for flag, value in (
        ("--lenses", args.lenses),
        ("--depth", args.depth),
        ("--pool-size", args.pool_size),
        ("--lens-script", args.lens_script),
        ("--model", args.model),
        ("--key-ceiling-usd", args.key_ceiling_usd),
        ("--provider", args.provider),
    ):
        if value is not None:
            argv.extend((flag, value))
    if args.allow_live_inference:
        argv.append("--allow-live-inference")
    # The probe's own provider seam threads through: a test's injected
    # factory builds the review's provider too, so the front preflight
    # and the review exercise the same provider.
    return main(
        argv,
        env=run.env,
        out=run.out,
        err=run.err,
        openrouter_factory=getattr(args, "openrouter_factory", None),
    )


def _probe_leak_guard(fixture: Path) -> None:
    """The fixture must be one the leak guard recorded. A manifest
    without the flag, or a fixture without a manifest, is refused fail
    closed: the flag's record is what says the graded comments -- the
    answers -- were cut out of the fixture the review reads."""
    manifest_path = fixture / "snapshot.json"
    if not manifest_path.is_file():
        raise UsageError(
            f"the fixture carries no snapshot manifest: {fixture}; build it "
            "with snapshot-build --cut-before-first-remark"
        )
    manifest = _read_operator_json(
        manifest_path, f"{manifest_path} is not readable JSON"
    )
    if (
        not isinstance(manifest, dict)
        or manifest.get("cut_before_first_remark") is not True
    ):
        raise UsageError(
            "the fixture was not cut before the first review remark "
            f"({fixture}): its manifest does not record "
            "cut_before_first_remark, and a fixture built at the anchor "
            "push carries the graded comments the reviewed model must "
            "never read -- rebuild it with snapshot-build "
            "--cut-before-first-remark"
        )


def _probe_vendor(
    args: argparse.Namespace,
    recorded: ParityRun,
    version_rows: Sequence[BenchRow],
    judge_script: Mapping[str, tuple[int, ...]] | None,
    judge_provider: OpenRouterProvider | None,
) -> Mapping[str, Any]:
    """The vendor metric's section. The section is always present: when
    no judge is configured it carries `not_run` naming what to pass,
    because an absent section reads as a zero, not as an uncomputed
    number. The judge model rides in the metric's own section -- the
    metric records it off the judge object -- so this wrapper only
    chooses the judge. ``judge_script`` is the script the probe's front
    pass already parsed and validated. A live judge call that fails --
    a refused status, a retry burst its own attempt bound ends, or a
    reservation its budget refuses -- is a boundary, and the section
    names it as the metric it did not run rather than escaping: the
    judge's calls are already paid for, and the report keeps the
    span-graded score it priced alongside.

    A row annotated at another commit than the run reviewed is left out of
    the reference side and named, as the span score names it: its lines are
    another tree's, or another repository's (#1439). A dataset version with
    no other row is `not_run`: a recall over no reference reads as a zero.

    Every branch carries `_step_spend`'s cost and token counts: the live
    judge's own calls during this dataset version's metric (counted from
    where the previous version's ended, as one judge provider serves
    every version), a failed run's included, and None when no live judge
    ran."""
    reasons = [(r, other_head_reason(r, recorded.head_sha)) for r in version_rows]
    head_rows = [row for row, reason in reasons if reason is None]
    skipped = {
        "rows_skipped": [
            {"row_id": row.row_id, "reason": reason}
            for row, reason in reasons
            if reason is not None
        ]
    }
    if not head_rows and (judge_script is not None or args.judge_model):
        made = 0 if judge_provider is None else len(judge_provider.budget.calls)
        return {
            "not_run": "no row of this dataset version was annotated at "
            f"{recorded.head_sha}, the commit the run reviewed",
            **skipped,
            **_step_spend(judge_provider, since=made),
        }
    if judge_script is not None:
        judge = ScriptedJudge(judge_script)
        return {
            **bench_vendor_metric(head_rows, recorded.findings, judge),
            **skipped,
            **_step_spend(None),
        }
    if args.judge_model:
        assert judge_provider is not None, (
            "the front pass preflighted the judge provider"
        )
        before = len(judge_provider.budget.calls)
        try:
            metric = bench_vendor_metric(
                head_rows,
                recorded.findings,
                OpenRouterJudge(args.judge_model, judge_provider),
            )
        except BoundaryError as exc:
            return {
                "not_run": (f"the judge's model calls failed: {exc}"),
                **_step_spend(judge_provider, since=before),
            }
        return {
            **metric,
            **skipped,
            **_step_spend(judge_provider, since=before),
        }
    return {
        "not_run": "no judge configured: pass --judge-script for the offline "
        "rehearsal, or --allow-live-inference with --judge-model for the "
        "live judge",
        **_step_spend(None),
    }


def _script_mapping(path_text: str) -> dict[str, tuple[int, ...]]:
    """The scripted judge's script file: a JSON object mapping a
    generated comment's text to the reference numbers it covers. A file
    that is not JSON, or not that object, is a usage error naming the
    file, not a raw parser error."""
    script = _read_operator_json(Path(path_text), f"{path_text} is not readable JSON")
    if not isinstance(script, dict) or any(
        not isinstance(value, list) for value in script.values()
    ):
        raise UsageError(
            f"{path_text} must be a JSON object mapping a generated "
            "comment's text to a list of reference numbers"
        )
    return {
        note: tuple(_reference_number(number, path_text) for number in matched)
        for note, matched in script.items()
    }


def _reference_number(value: object, path_text: str) -> int:
    """One reference number in the scripted judge's script: an int, in
    the shape the vendor's judge replies with. A quoted number -- `"3"`
    -- is refused, not silently dropped: a silently dropped number would
    make the scripted judge miss a match the real judge would make, and
    the report would read as the metric's own verdict."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    raise UsageError(
        f"{path_text} carries a reference number that is not an integer: {value!r}"
    )


def _probe_grounding_inputs(fixture: Path, unpack: UnpackLimits) -> None:
    """The verify step's grounding inputs, checked before any review or
    judge work: a missing one is refused with the file named, never
    silently read as empty -- an empty tree or diff would name every
    golden span ungrounded and every drop the verify call's own. The
    tree's own bytes are checked too -- a corrupt or over-cap archive is
    refused here, with the file named, before the review reads it, at
    the run's configured caps (`unpack`). The check
    runs at the probe's front so a live probe's paid review and paid
    judge never run on a fixture whose verify step cannot ground; a
    missing ``pull.diff`` would also be named by the review itself, but
    only after the review's own work."""
    head_tree = fixture / "source.tar.gz"
    pull_diff = fixture / "pull.diff"
    if not head_tree.is_file():
        raise UsageError(
            f"the fixture carries no head tree ({head_tree}): the verify "
            "step's quote check grounds the golden spans on it -- build the "
            "fixture with snapshot-build"
        )
    data = head_tree.read_bytes()
    refused = refused_archive(data, unpack)
    if refused is not None:
        if len(data) > unpack.max_archive_bytes:
            # The tree was built with snapshot-build: the cap is the
            # review's own configured `unpack.max_archive_bytes` (D1111),
            # and rebuilding cannot shrink the target repo's tree.
            hint = (
                "the target repo's tree is over the review's archive "
                "limit and snapshot-build cannot shrink it"
            )
        else:
            hint = "build the fixture with snapshot-build"
        raise UsageError(
            f"the fixture's head tree is refused ({head_tree}): {refused} -- {hint}"
        )
    if not pull_diff.is_file():
        raise UsageError(
            f"the fixture carries no pull.diff ({pull_diff}): the verify "
            "step grounds a left-side golden's span on the diff's removed "
            "lines -- build the fixture with snapshot-build"
        )


def _probe_verification(
    args: argparse.Namespace,
    run: _Run,
    pr_rows: Sequence[BenchRow],
    fixture: Path,
    verify_drops: Mapping[str, str] | None,
    verify_provider: OpenRouterProvider | None,
    limits: UnpackLimits,
    nonce: str | None = None,
) -> Mapping[str, Any]:
    """The verify step over the golden comments, or the named reason it
    did not run: offline without a --verify-script, there is no merge
    call to make, and the report says so rather than scoring one. The
    section records which verify model ran -- the scripted marker, or
    the live model's id. The grounding inputs and the live providers
    were checked and preflighted at the probe's front; here they are
    used and read, and `limits` is the source caps that front pass
    parsed. The section's cost and token counts are the live verify
    provider's own (`_step_spend`), None when no live provider exists.

    A live model call that fails -- a timeout, or a reservation the
    step's own budget refuses -- is a boundary, and the report names it
    as the verify step it did not run rather than escaping: the judge's
    results are already paid for, and the failed attempt's reservation
    stays as the budget holds it, the ceiling unchanged."""
    if verify_drops is None and not args.allow_live_inference:
        return {
            "not_run": "no verify model: pass --verify-script for the offline "
            "rehearsal, or --allow-live-inference for the live merge call",
            "model": None,
            **_step_spend(None),
        }
    head_tree = fixture / "source.tar.gz"
    pull_diff = fixture / "pull.diff"
    if verify_drops is not None:
        model: ModelProvider = ScriptedVerifyModel(verify_drops)
        model_name: str | None = ScriptedVerifyModel.name
    else:
        assert verify_provider is not None, (
            "the front pass preflighted the verify provider"
        )
        model = verify_provider
        model_name = args.verify_model or run.env.get("ATLAS_MODEL") or MODEL_ID
    event = load_event(fixture / "event.json")
    diff = pull_diff.read_text(encoding="utf-8")
    sources = read_sources(
        head_tree.read_bytes(),
        diff,
        sorted({row.path for row in pr_rows}),
        limits,
    )
    if nonce is None:
        nonce = secrets.token_hex(NONCE_BYTES)
    try:
        report = bench_verify_rows(pr_rows, event, sources, model, nonce, diff=diff)
    except BoundaryError as exc:
        return {
            "not_run": f"the verify step's model call failed: {exc}",
            "model": model_name,
            **_step_spend(verify_provider),
        }
    return {
        **report,
        "model": model_name,
        **_step_spend(verify_provider),
    }


class ScriptedVerifyModel:
    """The probe's offline verify model: drops exactly the ids its
    script names, whatever the merge turn asks. Nothing in
    `bench_verify` constructs it -- it is the `bench-probe` offline
    mode's own model, wired here; no network, no key."""

    name = "scripted-verify"

    def __init__(self, drops: Mapping[str, str]) -> None:
        self.drops = dict(drops)
        self.prompts: list[Prompt] = []

    def complete(self, prompt: Prompt) -> str:
        self.prompts.append(prompt)
        dispositions = [
            {"id": row_id, "action": "drop", "reason": reason}
            for row_id, reason in self.drops.items()
        ]
        return json.dumps({"dispositions": dispositions})

    def usage_lines(self) -> tuple[str, ...]:
        return (
            f"scripted verify: {len(self.prompts)} prompt(s) seen, no model calls, $0.00",
        )


def _verify_drops(path_text: str) -> dict[str, str]:
    """The scripted verify's drops file: a JSON object `{"drop":
    {row_id: reason}}`. A file that is not JSON, or not that shape, is a
    usage error naming the file."""
    script = _read_operator_json(Path(path_text), f"{path_text} is not readable JSON")
    drops = script.get("drop", {}) if isinstance(script, dict) else None
    if not isinstance(drops, dict) or any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in drops.items()
    ):
        raise UsageError(
            f"{path_text} must be a JSON object of the shape "
            '{"drop": {row_id: reason}}'
        )
    return drops


def _bench_provider(
    run: _Run,
    model_id: str,
    args: argparse.Namespace,
    openrouter_factory: Callable[[str, CallLimits], OpenRouterProvider] | None = None,
) -> OpenRouterProvider:
    """One live provider for the probe's own model calls (the judge's or
    the verify step's), built on the operator's machine with the
    operator's key, preflighted before any call. An injected
    ``openrouter_factory`` builds the provider instead -- the tests'
    seam, so a test can preflight a fake without a network. Never
    constructed by a test otherwise: the tests drive the scripted judge
    and the scripted verify. The key ceiling resolves once here, the
    same ``--key-ceiling-usd``/``ATLAS_KEY_CEILING_USD`` resolution the
    review's own provider takes -- a probe's side calls must not buy
    more key headroom than the review they serve. The default limits it
    carries out of the preflight are the review's own, a fail-safe that
    caps any call made before its step's own sized budget is installed;
    the sizing pass installs that budget before the step's first call."""
    key = _model_key(run.env)
    if openrouter_factory is not None:
        provider = openrouter_factory(key, CallLimits())
        # The production factory builds the provider without a model (the
        # review configures its own route right after); the probe's model
        # is the one the operator named, so the route is configured here,
        # mirroring the review's factory -> configure -> preflight order.
        # A route the environment's settings cannot build -- a malformed
        # provider allowlist, say -- is the operator's input, refused as
        # a usage error like every other front-pass refusal, not as a
        # boundary failure.
        try:
            route = model_route(
                run.env,
                model=model_id,
                allow_safety_retention=False,
                require_zdr=None,
            )
        except BoundaryError as exc:
            raise UsageError(f"the probe model's route is unusable: {exc}") from exc
        provider.configure(route)
    else:
        provider = OpenRouterProvider(
            UrllibTransport(wall_clock=True),
            key,
            limits=CallLimits(),
            model_id=model_id,
        )
    provider.key_ceiling = _key_ceiling(args, run.env)
    provider.attribution = Attribution.from_env(run.env, getattr(args, "command", ""))
    try:
        provider.preflight()
    except BoundaryError as exc:
        raise UsageError(f"the probe model's preflight failed: {exc}") from exc
    return provider


def probe_judge_output_cap_tokens() -> int:
    """The output cap one judge call is sized to: the vendor's cap, the
    `max_tokens` the live judge sends, so the reservation is priced from
    what the request carries (#1147)."""
    return JUDGE_OUTPUT_TOKENS


def probe_verify_output_cap_tokens(row_count: int) -> int:
    """The output cap the verify step's merge call is sized to: the
    observed per-call estimate times the rows it judges, with the
    headroom, never below the floor."""
    return max(
        PROBE_JUDGE_OUTPUT_FLOOR_TOKENS,
        row_count * PROBE_JUDGE_OBSERVED_OUTPUT_TOKENS * PROBE_JUDGE_HEADROOM,
    )


def _probe_step_limits(
    planned_calls: int, ceiling: Decimal, output_cap: int | None = None
) -> CallLimits:
    """One probe step's own call limits, built from the calls its inputs
    need: the planned count plus one retry allowance per planned call --
    the retry shape the provider's attempt loop gives a budget, where a
    retried attempt reserves again -- one retry allowance per planned
    call -- never below the one call the machinery requires, and never a
    fixed larger figure. Each completion's attempts are bounded at one
    planned call plus the allowance, so one call's burst of retryable
    failures cannot spend a later planned call's slots. These are not a
    review's limits: D25's per-review ceilings do not govern them. The
    probe ceiling governs their dollars: the judge's budget caps at it,
    and the verify step's budget caps at what the ceiling has left after
    the judge's calls settle. `output_cap`, when given, replaces the
    default per-call output cap -- and with it the reservation each call
    makes -- and halves into the reasoning hint so the limits stay valid;
    both probe steps pass one (`probe_judge_output_cap_tokens`,
    `probe_verify_output_cap_tokens`)."""
    sized: dict[str, int] = {}
    if output_cap is not None:
        sized = {
            "max_output_tokens": output_cap,
            "reasoning_max_tokens": max(1, output_cap // 2),
        }
    return CallLimits(
        max_calls=max(1, planned_calls * (1 + RETRY_ALLOWANCE_PER_CALL)),
        attempts_per_call=1 + RETRY_ALLOWANCE_PER_CALL,
        budget_usd=ceiling,
        per_review=False,
        **sized,
    )


def _planned_verify_prompt(
    pr_rows: Sequence[BenchRow], fixture: Path, limits: UnpackLimits
) -> tuple[str | None, str]:
    """The verify step's merge prompt priced with a fresh nonce, and that
    nonce. The plan is priced with the run's own nonce, which the verify
    call will use too: the fence hides nonce occurrences from the block
    content, so a placeholder nonce could measure a prompt shorter than
    the one the call sends whenever a golden note happens to contain it."""
    event = load_event(fixture / "event.json")
    diff = (fixture / "pull.diff").read_text(encoding="utf-8")
    sources = read_sources(
        (fixture / "source.tar.gz").read_bytes(),
        diff,
        sorted({row.path for row in pr_rows}),
        limits,
    )
    nonce = secrets.token_hex(NONCE_BYTES)
    return planned_verify_prompt(pr_rows, event, sources, diff, nonce), nonce


def _check_probe_plan_before_review(
    ceiling: Decimal,
    judge_provider: OpenRouterProvider | None,
    verify_provider: OpenRouterProvider | None,
    pr_rows: Sequence[BenchRow],
    fixture: Path,
    limits: UnpackLimits,
) -> None:
    """Refuse a probe whose planned cost already exceeds the ceiling,
    before the review spends (issue #1148). The judge's real workload is
    the review's output, so the plan here estimates it: one judge call
    per reference row, each at its output reservation with the input left
    out, plus the verify step's merge call priced as it will be sent. The
    post-review plan (`_size_probe_steps`) still prices the real prompts."""
    planned = Decimal(0)
    if judge_provider is not None:
        terms, _selected = judge_provider.load_terms()
        judge_limits = _probe_step_limits(
            1, ceiling, output_cap=probe_judge_output_cap_tokens()
        )
        planned += len(pr_rows) * worst_case_usd(0, terms, judge_limits)
    if verify_provider is not None:
        prompt, _nonce = _planned_verify_prompt(pr_rows, fixture, limits)
        if prompt is not None:
            terms, _selected = verify_provider.load_terms()
            planned += worst_case_usd(
                input_token_bound(prompt),
                terms,
                _probe_step_limits(
                    1, ceiling, output_cap=probe_verify_output_cap_tokens(len(pr_rows))
                ),
            )
    if planned > ceiling:
        raise UsageError(
            f"the probe's planned judge and verify calls are estimated to "
            f"reserve ${planned:.4f} before the review, over the ${ceiling} "
            f"probe ceiling set by --probe-ceiling-usd or {ENV_PROBE_CEILING_USD}; "
            "raise the ceiling to run this probe"
        )


def _size_probe_steps(
    ceiling: Decimal,
    judge_provider: OpenRouterProvider | None,
    verify_provider: OpenRouterProvider | None,
    pr_rows: Sequence[BenchRow],
    fixture: Path,
    recorded: ParityRun,
    limits: UnpackLimits,
    out: TextIO | None = None,
) -> tuple[CallLimits, Decimal, str | None]:
    """The probe steps' own budgets, sized before either step's first
    call: the judge's is installed here, the verify step's is returned
    for the cap it takes once the judge's calls have settled, with the
    nonce the verify call will run under.

    The judge and the verify step are not reviews: D25's per-review cap
    governs the review, and each step gets its own limits, sized to the
    calls its own inputs need -- the judge one call per generated
    comment each dataset version with rows for the PR grades, the verify
    step its one merge call when a golden survives the quote check. The
    planned calls' worst case is priced from the prompts themselves and
    the catalog the front preflight already read; a plan over the probe
    ceiling is refused here, before any paid call, naming the setting.
    The ceiling is then enforced across the two steps as they run
    (`_install_verify_budget`): the judge's budget caps at the ceiling,
    and the verify step's cap is the ceiling minus what the judge's
    calls committed, so the reservations the two steps make cannot pass
    the ceiling together.

    The judge's calls and the verify step's merge call are sized to the
    `probe_*_output_cap_tokens` caps rather than the default output cap,
    so each reserves a realistic figure (issue #1148). When `out` is given
    the plan's dollars are written to it."""
    judge_prompts: list[str] = []
    if judge_provider is not None:
        for version in _row_versions(pr_rows):
            version_rows = [row for row in pr_rows if row.version == version]
            judge_prompts.extend(planned_judge_prompts(version_rows, recorded.findings))
    nonce: str | None = None
    verify_prompts: list[str] = []
    if verify_provider is not None:
        prompt, nonce = _planned_verify_prompt(pr_rows, fixture, limits)
        if prompt is not None:
            verify_prompts.append(prompt)
    judge_limits = _probe_step_limits(
        len(judge_prompts), ceiling, output_cap=probe_judge_output_cap_tokens()
    )
    verify_limits = _probe_step_limits(
        len(verify_prompts),
        ceiling,
        output_cap=probe_verify_output_cap_tokens(len(pr_rows)),
    )
    judge_planned = Decimal(0)
    if judge_provider is not None and judge_prompts:
        terms, _selected = judge_provider.load_terms()
        judge_planned = sum(
            (
                worst_case_usd(input_token_bound(prompt), terms, judge_limits)
                for prompt in judge_prompts
            ),
            Decimal(0),
        )
    verify_planned = Decimal(0)
    if verify_provider is not None and verify_prompts:
        terms, _selected = verify_provider.load_terms()
        verify_planned = sum(
            (
                worst_case_usd(input_token_bound(prompt), terms, verify_limits)
                for prompt in verify_prompts
            ),
            Decimal(0),
        )
    if out is not None:
        out.write(
            f"probe planned reservation: judge ${judge_planned:.4f} over "
            f"{len(judge_prompts)} call(s), verify ${verify_planned:.4f}, "
            f"ceiling ${ceiling}\n"
        )
    if judge_planned + verify_planned > ceiling:
        raise UsageError(
            f"the probe's planned judge and verify calls would reserve up to "
            f"${judge_planned + verify_planned:.4f}, over the ${ceiling} probe "
            f"ceiling set by --probe-ceiling-usd or {ENV_PROBE_CEILING_USD}; "
            "raise the ceiling to run this probe"
        )
    if judge_provider is not None:
        judge_provider.install_limits(judge_limits)
    return verify_limits, verify_planned, nonce


def _install_verify_budget(
    ceiling: Decimal,
    judge_provider: OpenRouterProvider | None,
    verify_provider: OpenRouterProvider,
    verify_limits: CallLimits,
    verify_planned: Decimal,
) -> str | None:
    """The verify step's own budget, capped at what the ceiling has left
    after the judge's calls settled.

    The judge runs first, so its settled spend is final when the verify
    step's cap is set: the ceiling minus what the judge committed is the
    cap the verify step's reservations are refused past, and the
    reservations the two steps make cannot pass the probe ceiling
    together -- retries included, a reservation the plan did not price
    eating room the verify step no longer has. A settled actual above
    its reservation is the one way past it: the budget records that cost
    rather than clamping it, so committed spend can pass the ceiling by
    exactly that much.

    Returns the verify step's `not_run` reason when the ceiling cannot
    cover it -- the judge's calls, paid and settled, having eaten the
    room -- and None when the budget was installed and the verify step
    runs. The probe degrades rather than refusing: the judge's results
    are already paid for, so the report still carries its benchmarks and
    names the verify step it did not run, the way an unconfigured verify
    step is named, rather than losing the paid work to a refusal."""
    spent = (
        judge_provider.budget.committed_usd()
        if judge_provider is not None
        else Decimal(0)
    )
    remaining = ceiling - spent
    if remaining <= 0 or verify_planned > remaining:
        return (
            f"the probe ceiling cannot cover the verify step: the judge's calls "
            f"committed ${spent:.4f} of the ${ceiling} ceiling set by "
            f"--probe-ceiling-usd or {ENV_PROBE_CEILING_USD}, and the verify "
            f"step's planned calls would reserve up to ${verify_planned:.4f}; "
            "raise the ceiling to verify on this probe"
        )
    verify_provider.install_limits(replace(verify_limits, budget_usd=remaining))
    return None


def _cmd_funding_spend(args: argparse.Namespace, run: _Run) -> int:
    """Print settled spend grouped by funding source. Reads the ledger
    and writes nothing. Exit 2 when the ledger cannot be read."""
    repo = args.repo.strip()
    if _REPO.fullmatch(repo) is None:
        raise UsageError("--repo must be owner/name")
    day = None
    if args.day:
        try:
            day = date.fromisoformat(args.day)
        except ValueError:
            raise UsageError("--day must be YYYY-MM-DD") from None
    groups, gap = DailySpend(_state_dir(args, run.env)).by_source(repo, day=day)
    if groups is None:
        run.err.write(f"atlas_reviewer: {gap}\n")
        return EXIT_USAGE
    for source, amount in groups:
        run.out.write(f"{source or '(unset)'} {format(amount, 'f')}\n")
    return EXIT_OK


def _audit_inventory(
    root: Path,
) -> tuple[list[repo_audit.FileEntry], list[str], list[str]]:
    """The checkout's tracked files, sized; the ones that cannot be sized;
    and the raw tracked list. Git runs without any repository-location
    override from the caller's environment (the snapshot builder's rule)."""
    git_env = checkout_git_env()
    try:
        listed = [
            os.fsdecode(raw)
            for raw in subprocess.run(
                ["git", "-C", str(root), "ls-files", "-z"],
                check=True,
                capture_output=True,
                env=git_env,
            ).stdout.split(b"\0")
        ]
    except (OSError, subprocess.CalledProcessError):
        raise UsageError(f"audit: {root} is not a readable git checkout") from None
    tracked = [rel for rel in listed if rel]
    entries: list[repo_audit.FileEntry] = []
    unreadable: list[str] = []
    for rel in tracked:
        try:
            entries.append(repo_audit.FileEntry(rel, (root / rel).stat().st_size))
        except OSError:
            unreadable.append(rel)
    return entries, unreadable, tracked


def _with_repo_excludes(
    settings: repo_audit.AuditSettings, root: Path
) -> tuple[repo_audit.AuditSettings, tuple[str, ...]]:
    """Add the checkout's own REVIEW.md `audit_paths_exclude:` patterns. A
    local audit trusts the checkout the operator points it at; a service
    audit must pass the merge base's copy instead."""
    try:
        text = (root / "REVIEW.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return settings, ()
    patterns, notes = repo_audit.repo_excludes(text)
    if not patterns:
        return settings, notes
    return replace(settings, exclude=settings.exclude + patterns), notes


def _cmd_audit_plan(args: argparse.Namespace, run: _Run) -> int:
    """Print the repo-audit plan: tiers, shards, estimate, gate. Reads the
    checkout's tracked files and spends nothing."""

    def _amount(name: str, raw: str | None) -> Decimal | None:
        if raw is None:
            return None
        try:
            value = Decimal(raw)
        except ArithmeticError:
            raise UsageError(f"audit-plan: {name} must be a number") from None
        if not value.is_finite() or value < 0:
            raise UsageError(f"audit-plan: {name} must be a non-negative number")
        return value

    try:
        settings = repo_audit.AuditSettings.from_env(run.env)
    except ValueError as exc:
        raise UsageError(f"audit-plan: {exc}") from None
    spent_today = _amount("--spent-today", args.spent_today) or Decimal(0)
    spent_month = _amount("--spent-month", args.spent_month) or Decimal(0)
    repo_cap = _amount("--repo-cap", args.repo_cap)
    hours = _amount("--hours-since-last", args.hours_since_last)
    root = Path(args.root)
    entries, unreadable, _listed = _audit_inventory(root)
    settings, exclude_notes = _with_repo_excludes(settings, root)
    plan = repo_audit.plan_audit(
        entries,
        settings,
        tier=args.tier,
        spent_today_usd=spent_today,
        spent_month_usd=spent_month,
        hours_since_last=None if hours is None else float(hours),
        repo_cap_usd=repo_cap,
        unreadable=unreadable,
    )
    # A hypothetical plan until the caller supplies real spend and recency:
    # say which inputs it assumed, so a bare run is never read as a verified gate.
    interval = (
        "minimum interval not checked (no --hours-since-last)"
        if hours is None
        else f"{hours} h since the last audit"
    )
    cap_note = "" if repo_cap is not None else "; repo cap not given"
    run.out.write(
        f"inputs: spent today ${spent_today}, this month ${spent_month}, {interval}{cap_note}\n"
    )
    run.out.write("".join(f"note: {n}\n" for n in exclude_notes))
    run.out.write(repo_audit.render_plan(plan, full=args.all_skipped))
    # A refusal is not a usage error: it exits 4 (incomplete), nothing ran.
    return EXIT_OK if plan.start else EXIT_INCOMPLETE


def _cmd_audit_fixture(args: argparse.Namespace, run: _Run) -> int:
    """Write one shard of the audit plan as an eval fixture and print the
    cost of running it. Makes no model call and spends nothing: the run
    that does (`eval-run --allow-live-inference`) is the operator's."""
    if _REPO.fullmatch(args.repo) is None:
        raise UsageError("audit-fixture: --repo must be owner/name")
    try:
        settings = repo_audit.AuditSettings.from_env(run.env)
    except ValueError as exc:
        raise UsageError(f"audit-fixture: {exc}") from None
    root = Path(args.root)
    entries, unreadable, tracked = _audit_inventory(root)
    settings, notes = _with_repo_excludes(settings, root)
    plan = repo_audit.plan_audit(
        entries, settings, tier=args.tier, unreadable=unreadable
    )
    if not plan.start:
        run.err.write(
            "audit-fixture: the plan refuses to start: " + "; ".join(plan.notes) + "\n"
        )
        return EXIT_INCOMPLETE
    by_name = {s.name: s for s in plan.shards}
    name = args.shard or plan.shards[0].name
    shard = by_name.get(name)
    if shard is None:
        raise UsageError(
            f"audit-fixture: {name!r} is not a planned shard; audit-plan lists them"
        )
    ceiling = plan.budget_usd
    raw_ceiling = args.review_ceiling_usd
    if raw_ceiling is None:
        raw_ceiling = run.env.get("ATLAS_REVIEW_CEILING_USD") or None
    if raw_ceiling is not None:
        try:
            operator = Decimal(raw_ceiling)
        except ArithmeticError:
            raise UsageError(
                "audit-fixture: the per-review ceiling is not a number"
            ) from None
        if not operator.is_finite() or operator <= 0:
            raise UsageError(
                "audit-fixture: the per-review ceiling must be a positive number"
            )
        ceiling = min(ceiling, operator)
    else:
        ceiling = min(ceiling, DEFAULT_REVIEW_CEILING_USD)
    try:
        ceiling = audit_fixture.round_ceiling(ceiling)  # refuse before writing
    except ValueError as exc:
        raise UsageError(f"audit-fixture: {exc}") from None
    history_note: list[str] = []
    try:
        out, unread = audit_fixture.build_shard_fixture(
            root,
            tracked,
            shard.name,
            shard.paths,
            Path(args.out),
            repo=args.repo,
            ceiling_usd=ceiling,
            history_note=history_note,
        )
    except (FileExistsError, ValueError) as exc:
        raise UsageError(f"audit-fixture: {exc}") from None
    cost = repo_audit.shard_cost(
        shard, plan.lenses_per_shard, settings, plan.strong_model
    )
    run.out.write("".join(f"note: {n}\n" for n in notes))
    run.out.write(
        f"fixture: {out}\nshard: {shard.name} ({len(shard.paths)} files, ~{shard.tokens} tokens)\n"
    )
    run.out.write(
        f"estimate for this shard: ${cost:.4f} at {plan.lenses_per_shard} lenses (rate measured on one shard)\n"
    )
    if unread:
        run.out.write(
            "not reviewed (not UTF-8 text, a symlink, or outside the checkout): "
            f"{', '.join(unread)}\n"
        )
    run.out.write("".join(f"{line}\n" for line in history_note))
    run.out.write(
        f"ceiling: ${ceiling:.2f} for this shard's run (the lower of the audit run budget "
        f"${plan.budget_usd:.2f} and the operator's per-review ceiling), written into the "
        "fixture's base REVIEW.md as review_ceiling_usd and fixed there (a lower --review-ceiling-usd given to eval-run does not apply; rerun audit-fixture with it). Each shard gets this whole amount: "
        "the run budget is not enforced across shards, and the estimate above is not a cap\n"
    )
    run.out.write(f"run: python -m atlas_reviewer eval-run --fixture {out}\n")
    run.out.write(
        "live (spends): add --allow-live-inference and --provider openrouter "
        "(or tenant); the default provider is offline\n"
    )
    return EXIT_OK


def _cmd_snapshot_build(args: argparse.Namespace, run: _Run) -> int:
    """The read-only PR snapshot builder behind the parity anchors' eval
    fixtures (the parity brief's S3): the one step allowed to touch the
    network, reading GitHub through `gh api` and the local checkout's
    git; the fixture it writes is committed and offline afterward. A
    failed read or a failed git step is a boundary error naming it --
    a fixture that silently lacks its PR, listings or trees would review
    as something it is not."""
    repo_root = Path(args.repo_root)
    body = (
        _read_operator_text(
            Path(args.body_file), f"--body-file {args.body_file} could not be read"
        )
        if args.body_file
        else None
    )
    reader = GhApiReader()
    try:
        for sha in (args.head_sha, args.base_sha):
            git_ensure_commit(repo_root, sha)
        # The default cutoff needs the anchor commit locally, which the
        # ensure-commit fetch above may have brought in -- derive it
        # here, inside the boundary conversion, never before the fetch.
        cutoff = args.cutoff or git_cutoff(repo_root, args.head_sha)
        spec = SnapshotSpec(
            repo=args.repo,
            pr_number=args.pr,
            head_sha=args.head_sha,
            base_sha=args.base_sha,
            branch=args.branch,
            cutoff=cutoff,
            body=body,
        )
        data = fetch_snapshot(spec, reader)
        cut_before_first_remark = False
        if args.cut_before_first_remark:
            # A benchmark pull request's graded comments are the answers:
            # the fixture is cut at or before the first review remark, so
            # the reviewed model never reads what it is being scored
            # against. The value comes from the fetched listings through
            # `bench_key.before_first_remark`; the filtering itself stays
            # the builder's own `select_before`. An explicit `--cutoff`
            # still applies, as a floor: the build takes the earlier of
            # the two instants. The flag's guarantee is only recorded
            # when the remark scan could establish it; the pull request's
            # own body and the commits' messages are not filtered by
            # this flag, and a fixture for a conversation that could
            # carry the answers needs them checked.
            remark_cutoff = before_first_remark(data.reviews, data.review_comments)
            if remark_cutoff is None:
                raise SnapshotFetchError(
                    "no dated review remark was fetched, so the "
                    "before-first-remark guarantee cannot be established on "
                    "this fixture, and nothing was written"
                    + (
                        "; re-run without --cut-before-first-remark to build "
                        f"at the --cutoff you passed ({cutoff})"
                        if args.cutoff
                        else "; pass --cutoff explicitly"
                    )
                )
            cut_before_first_remark = True
            if args.cutoff:
                explicit = utc_z(args.cutoff)
                cutoff = min(remark_cutoff, explicit)
            else:
                cutoff = remark_cutoff
            spec = replace(spec, cutoff=cutoff)
        commits, commits_source = resolve_commits(
            repo_root, spec, data.commits_all, git_ancestors(repo_root, spec.head_sha)
        )
        issue_comments = select_before(data.issue_comments, cutoff, "created_at")
        reviews = select_before(data.reviews, cutoff, "submitted_at")
        review_comments = select_before(data.review_comments, cutoff, "created_at")
        check_runs, workflow_runs, jobs, artifacts, logs = collect_ci(
            spec, reader, commits, max_logs=args.max_logs
        )
        report = write_snapshot(
            Path(args.out),
            spec,
            pull=data.pull,
            diff=git_diff(repo_root, spec.base_sha, spec.head_sha),
            diff_paths=git_diff_path_count(repo_root, spec.base_sha, spec.head_sha),
            commits=commits,
            commits_source=commits_source,
            issue_comments=issue_comments,
            reviews=reviews,
            review_comments=review_comments,
            check_runs=check_runs,
            workflow_runs=workflow_runs,
            jobs=jobs,
            artifacts=artifacts,
            logs=logs,
            default_branch=data.default_branch,
            review_md=data.review_md,
            agents_md=data.agents_md,
            claude_md=data.claude_md,
            setup_files=data.setup_files,
            trees={
                "source.tar.gz": data.head_tree,
                f"source-{spec.base_sha[:7]}.tar.gz": data.base_tree,
            },
            bundle=_history_bundle(repo_root, spec.head_sha),
            cut_before_first_remark=cut_before_first_remark,
        )
    except (subprocess.CalledProcessError, SnapshotFetchError) as exc:
        raise BoundaryError(f"the snapshot build failed: {exc}") from exc
    run.out.write(
        f"snapshot written to {args.out}: {report.commits} commits, "
        f"{report.remarks} remarks, {report.check_runs} check runs, "
        f"{report.workflow_runs} workflow runs, {report.job_logs} job logs\n"
    )
    return EXIT_OK


def _cmd_bake_toolchain(args: argparse.Namespace, run: _Run) -> int:
    """The bake entrypoint (issue #819, D95's archive stand-in): the
    trusted host turns the reviewed repo's default-branch setup spec and
    its declared files -- fetched before this runs; this command touches
    no network -- into the toolchain archive the review runners extract.
    The archive is written into `--out` under the name the spec's identity
    hashes into, so a stale archive is visible in its name, and the
    command prints the identity a review must match to take it. An
    unusable spec, a declared file missing from `--file`, or an extra one
    is a usage error: a half-specified bake would produce an archive whose
    identity matches no review."""
    text = _read_operator_text(Path(args.review_md), "--review-md could not be read")
    read = parse_setup_commands(text)
    if read.notes:
        raise UsageError(" ".join(read.notes))
    if not read.commands:
        raise UsageError(
            f"{args.review_md} declares no review_setup_commands: line; "
            "there is nothing to bake"
        )
    files: dict[str, bytes] = {}
    for given in args.file or ():
        name, sep, path = given.partition("=")
        if not sep or not name or not path:
            raise UsageError("--file must be NAME=PATH")
        if name in files:
            raise UsageError(
                f"--file names {name} twice; a bake carries each declared file once"
            )
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            raise UsageError(f"--file {name} could not be read: {exc}") from None
        if len(data) > SETUP_FILE_MAX_BYTES:
            raise UsageError(
                f"--file {name} is over the {SETUP_FILE_MAX_BYTES}-byte "
                "bound the setup spec's own read carries"
            )
        files[name] = data
    missing = [name for name in read.files if name not in files]
    extra = [name for name in files if name not in read.files]
    if missing or extra:
        named = ", ".join((*missing, *extra))
        raise UsageError(
            f"the setup spec's declared files and --file's set differ "
            f"({named}); a bake must carry exactly the files the spec "
            "declares"
        )
    extras: dict[str, str] = {}
    for given in args.env or ():
        name, sep, value = given.partition("=")
        if not sep or not name:
            raise UsageError("--env must be NAME=VALUE")
        extras[name] = value
    archive = bake_toolchain(
        read.commands,
        files,
        Path(args.workspace),
        args.python,
        SubprocessBake(env_extra=extras),
    )
    destination = Path(args.out)
    destination.mkdir(parents=True, exist_ok=True)
    written = destination / archive.name
    # The write is atomic: the archive lands under its identity-hashed
    # name only once it is whole, so an interrupted write leaves a temp
    # file, never a truncated archive under a valid name.
    descriptor, temp_name = tempfile.mkstemp(
        dir=destination, prefix=f"{archive.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(archive.data)
        os.replace(temp_name, written)
    except OSError:
        Path(temp_name).unlink(missing_ok=True)
        raise
    run.out.write(f"baked {archive.identity} -> {written}\n")
    run.out.write(
        f"the payload's interpreter stands on {archive.base_interpreter}, "
        "as the venv was built against it here; the guest that extracts "
        "this archive must carry that interpreter at that path\n"
    )
    run.out.write(
        f"point {ENV_TOOLCHAIN_ARCHIVE} at it; a review whose "
        f"default-branch setup spec's identity is not {archive.identity} "
        "falls back to the declared setup phase\n"
    )
    return EXIT_OK


def _history_bundle(repo_root: Path, head_sha: str) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.bundle"
        git_bundle(repo_root, head_sha, path)
        return path.read_bytes()


_ERRORS: tuple[tuple[type[Exception], int], ...] = (
    (UsageError, EXIT_USAGE),
    (ReviewInProgressError, EXIT_USAGE),
    (HeadMovedError, EXIT_HEAD_MOVED),
    (SourceTooLargeError, EXIT_SOURCE_TOO_LARGE),
    (SourceRefusedError, EXIT_SOURCE_REFUSED),
    (BoundaryError, EXIT_BOUNDARY),
)


# A live eval traces here unless ATLAS_OTEL_ENDPOINT is set (empty turns
# export off). Only a real process invocation (no env passed) gets the
# default, so a test that hands main() its own env never exports.
# Credentials come from the environment's proxy, not the repo.
DEFAULT_EVAL_OTEL_ENDPOINT = "https://atlas-phoenix-bd.fly.dev"


def _crash_line(exc: Exception) -> str:
    """An unmapped error in one line, with where it was raised: the
    traceback it replaces is what a crash was found by."""
    where = traceback.extract_tb(exc.__traceback__)[-1:]
    at = "".join(f" ({Path(f.filename).name}:{f.lineno} in {f.name})" for f in where)
    said = "\n".join([str(exc), *getattr(exc, "__notes__", [])])
    text = " ".join(f"{type(exc).__name__}: {said}".split())
    return f"internal error: {text}{at}"


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    *,
    sprites_factory: Callable[[Mapping[str, str]], SpritesApi] | None = None,
    openrouter_factory: Callable[[str, CallLimits], OpenRouterProvider] | None = None,
    tenant_factory: Callable[[TenantCredentials, CallLimits], TenantEndpointProvider]
    | None = None,
) -> int:
    args = build_parser().parse_args(argv)
    if sprites_factory is not None:
        args.sprites_factory = sprites_factory
    if openrouter_factory is not None:
        args.openrouter_factory = openrouter_factory
    if tenant_factory is not None:
        args.tenant_factory = tenant_factory
    process_env = env is None
    env = os.environ if env is None else env
    restore: dict[str, str | None] = {}
    if (
        process_env
        and ENDPOINT not in env
        and HEADERS not in env
        and getattr(args, "allow_live_inference", False)
        and args.handler in (_cmd_eval_run, _cmd_bench_probe)
    ):
        # A live eval spends real money and should leave a trace. The
        # default is set in the process environment for this call (and
        # restored after) because the review's own spans read it through
        # `opening_trace`, not through `run.env`. Prompt and completion
        # bodies stay off for a defaulted run, whatever the variable said.
        # Export failures never fail the run (the exporter logs and drops
        # spans); set ATLAS_OTEL_ENDPOINT to another collector, or to an
        # empty value, to turn export off.
        restore = {name: os.environ.get(name) for name in (ENDPOINT, BODIES)}
        os.environ[ENDPOINT] = DEFAULT_EVAL_OTEL_ENDPOINT
        os.environ[BODIES] = "0"
        (err or sys.stderr).write(
            "atlas_reviewer: exporting this live eval's spans (no prompt or "
            f"completion text) to {DEFAULT_EVAL_OTEL_ENDPOINT}; set "
            "ATLAS_OTEL_ENDPOINT to another collector, or to an empty value, "
            "to change that\n"
        )

    def undo_default() -> None:
        for name, value in restore.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    try:
        plan = validate_export(env)
    except ValueError as exc:
        (err or sys.stderr).write(f"atlas_reviewer: {exc}\n")
        undo_default()
        return EXIT_USAGE
    if plan is None and getattr(args, "allow_live_inference", False):
        # A live command spends real money; without an endpoint its model
        # calls never reach Phoenix.
        (err or sys.stderr).write(
            "atlas_reviewer: warning: ATLAS_OTEL_ENDPOINT is not set, so this "
            "live run's model calls will not be traced\n"
        )
    run = _Run(env, out or sys.stdout, err or sys.stderr, _Credentials(env))
    shared_trace(env, run.credentials.scrub)
    handler: Callable[[argparse.Namespace, _Run], int] = args.handler
    try:
        code = handler(args, run)
    except tuple(e for e, _ in _ERRORS) as exc:
        # `str(exc)` leaves out an exception's notes; `probe_concurrently`
        # carries its sibling failures there, so they are written with it.
        text = "\n".join([str(exc), *getattr(exc, "__notes__", [])])
        run.err.write(f"atlas_reviewer: {run.credentials.scrub(text)}\n")
        if run.telemetry is not None:
            run.err.write(_telemetry_line(run, run.telemetry))
        code = next(mapped for kind, mapped in _ERRORS if isinstance(exc, kind))
    except Exception as exc:  # noqa: BLE001 -- one scrubbed line, never a raw traceback
        run.err.write(f"atlas_reviewer: {run.credentials.scrub(_crash_line(exc))}\n")
        if run.telemetry is not None:
            run.err.write(_telemetry_line(run, run.telemetry))
        code = EXIT_CRASHED
    finally:
        # The review raises a held stop right after its runner phase.
        # One still pending here is a command that ended in an error.
        shutdown_shared()
        undo_default()
        raise_if_stopped()
    return code


def _review_github(
    args: argparse.Namespace,
    env: Mapping[str, str],
    event: PrEvent,
    credentials: _Credentials,
) -> GitHubReader:
    """The review's GitHub reader: `eval-run` reads the fixture's own
    snapshot at the anchor (that is the eval's whole point -- the context
    builders see exactly what the anchor's PR held); a live
    `agentic-review` reads the live repository."""
    if getattr(args, "fixture", None):
        return FixtureGitHub(Path(args.fixtures))
    return _live_github(args, env, event, credentials)


def _tool_log_sink(args: argparse.Namespace) -> Callable[[str], None] | None:
    """`eval-run --tool-log`'s append-per-line sink, or None when the run
    asked for none. The file is created eagerly, so a run whose lens made
    no tool call still leaves its (empty) log beside the draft."""
    if not getattr(args, "tool_log", None):
        return None
    path = Path(args.tool_log)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return lambda line: _append_tool_log(path, line)


def _usage_log_sink(
    args: argparse.Namespace,
    run: _Run,
    providers: Sequence[OpenRouterProvider],
) -> Callable[[ServedCall], None] | None:
    """`eval-run --usage-log`'s per-call sink, or None when the run asked
    for none. One JSON object per settled model call -- the lenses' and
    the controller calls' -- appended opened-and-closed per line like the
    tool log's. The served provider text is untrusted, so it reaches the
    guard through the provider's own slug mapping and the run's scrubber
    before anything is written: a response the route's pin does not
    allow is marked on its line, named on the run's stderr after the run
    file is written, and fails the run."""
    if not getattr(args, "usage_log", None):
        return None
    path = Path(args.usage_log)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()

    def sink(call: ServedCall) -> None:
        entry: dict[str, object] = {
            "lens": call.lens,
            "attempt": call.attempt,
            "seconds": round(call.seconds, 3),
            "cost_usd": float(call.cost_usd),
            "held_usd": None if call.held_usd is None else float(call.held_usd),
            "prompt_tokens": None,
            "completion_tokens": None,
            "reasoning_tokens": None,
            "reasoning_hint": None,
            "reasoning_effort": None,
            "cache_read_tokens": None,
            "cache_write_tokens": None,
            "model": None,
            "provider": None,
            "provider_endpoint": None,
        }
        facts = call.facts
        if facts is not None:
            entry["prompt_tokens"] = facts.prompt_tokens
            entry["completion_tokens"] = facts.completion_tokens
            entry["reasoning_tokens"] = facts.reasoning_tokens
            entry["reasoning_hint"] = facts.reasoning_hint
            entry["reasoning_effort"] = facts.reasoning_effort
            entry["cache_read_tokens"] = facts.cache_read_tokens
            entry["cache_write_tokens"] = facts.cache_write_tokens
            entry["model"] = facts.model
            entry["provider"] = facts.provider
            entry["provider_endpoint"] = facts.provider_endpoint
        served = str(entry["provider"] or "")
        # A run can hold providers for more than one model (D1694), and
        # the default pin differs by model family, so a call is held to
        # the route of the model that answered it.
        model = "" if facts is None else facts.model
        routes = [
            p for p in providers if _is_configured_model(model, p.model_id)
        ] or list(providers)
        allowed = routes[-1].route_slugs() if routes else ()
        if routes and served and not any(p.served_slugs(served) for p in routes):
            # The served text names no endpoint the route selected: the
            # selected rows are the pin's own slugs and their children,
            # so a response from anywhere else -- or one this run's
            # endpoint list cannot account for -- is off the route.
            entry["off_route"] = True
        _append_tool_log(path, json.dumps(entry))
        if entry.get("off_route") is not True:
            return
        scrubbed = run.credentials.scrub(served)
        run.off_route.append(
            f"a model call off the route's pin: lens {call.lens} was "
            f"served by {scrubbed!r}; the route allows "
            f"{', '.join(allowed)}"
        )

    return sink


def _plan_lenses(
    args: argparse.Namespace,
    depth: Depth,
    run_picker: Callable[[], str] | None,
    library: LensLibrary,
    scrub: Callable[[str], str],
    pr_text: str,
    preferences: LensPreferences | None,
    shapes: tuple[str, ...],
    event: PrEvent,
    auto_includes: tuple[str, ...] = (),
) -> tuple[LensSelection, LensPlan]:
    """The review's lens plan: `eval-run --lenses`'s fixed set when the
    command named one, the picker otherwise."""
    fixed = _eval_lenses(args, event)
    if fixed is not None:
        unknown = [name for name in fixed if library.body(name) is None]
        if unknown:
            raise UsageError(f"--lenses names no known lens: {', '.join(unknown)}")
        return _fixed_lens_plan(library, fixed)
    return select_agentic_lenses(
        depth,
        None if depth is Depth.TRIAGE else run_picker,
        library,
        scrub=scrub,
        pr_text=pr_text,
        preferences=preferences,
        shapes=shapes,
        auto_includes=auto_includes,
    )


def _fixed_lens_plan(
    library: LensLibrary, fixed: Sequence[str]
) -> tuple[LensSelection, LensPlan]:
    """The eval driver's fixed lens set: the picker is not called, and
    the note says so -- the parity sample's shape (issue #713's
    harness-parity slice)."""
    choices = tuple(
        LensChoice(name, "the eval fixture's fixed lens set") for name in fixed
    )
    plan = plan_agentic_lenses(library, choices)
    selection = LensSelection(
        choices,
        (
            "Lens selection: the eval fixture's fixed set ("
            + ", ".join(fixed)
            + "); the picker was not called."
        ),
        used_call=False,
    )
    return selection, plan


def _eval_lenses(args: argparse.Namespace, event: PrEvent) -> tuple[str, ...] | None:
    """`eval-run --lenses`'s fixed set, or None for `picker`: `owners`
    reads the parity key's lenses for the fixture's pull request (the
    union of its findings' owner lenses, in first-seen order), a
    comma-separated value is that list. A lens name the library has no
    body for is refused by `_plan_lenses`."""
    if getattr(args, "lenses", None) is None:
        return None
    raw = args.lenses.strip()
    if raw == "picker":
        return None
    if raw == "owners":
        seen: list[str] = []
        for finding in load_key(KEY_DIR):
            if finding.pr != event.pr_number:
                continue
            for lens in finding.lenses:
                if lens not in seen:
                    seen.append(lens)
        if not seen:
            raise UsageError(
                "--lenses owners: the parity key has no record for pull "
                f"request {event.pr_number}, so there is no owner set to "
                "run; name the lenses, or use the picker"
            )
        return tuple(seen)
    names = tuple(name.strip() for name in raw.split(",") if name.strip())
    if not names:
        raise UsageError("--lenses names no lens")
    return names


@dataclass
class TokenTotals:
    """One eval run's accumulated token usage, summed over the settled
    calls the usage sink reports. A call whose served facts carry no
    token counts contributes nothing; a run whose calls all lack them
    keeps None -- nothing reported is not a reported zero."""

    input_tokens: int | None = None
    output_tokens: int | None = None

    def add(self, call: ServedCall) -> None:
        facts = call.facts
        if facts is None:
            return
        if facts.prompt_tokens is not None:
            self.input_tokens = (self.input_tokens or 0) + facts.prompt_tokens
        if facts.completion_tokens is not None:
            self.output_tokens = (self.output_tokens or 0) + facts.completion_tokens


def _run_file_location(location: Location) -> dict[str, object]:
    """A location as the grader matches it, by path and line: a line range
    is its path and range, and every other form -- including the body's own
    fixed path and a design reference -- its rendered string."""
    if isinstance(location, LineRange):
        return {
            "path": location.path,
            "line": location.start,
            "end_line": location.end,
        }
    return {"path": str(location)}


def _run_file_from(
    review: AgenticReview,
    event: PrEvent,
    model: str,
    repetition: int,
    wall_seconds: float,
    cache: Sequence[CacheSession],
    tokens: TokenTotals | None = None,
) -> dict[str, object]:
    """The eval-parity run file (the loader's schema) built from the
    completed review: the lenses' states in the loader's own run/not-run
    reading, and the verified findings with the locations the grader
    matches. The cost and the wall are this run's own settled usage (the
    spend the review committed, the wall the command took), and the
    token totals are the settled calls' own reported usage, the cost
    readout's token half; the
    comparison fields come from the same review and its cache sessions,
    so the validation report builds its per-run table from the file
    alone: `lenses_planned` counts the lens plan's loaded names,
    `lenses_clean` the planned lenses at least one of whose entries ran
    clean (D76's rule), and the cache fields the sessions' reported
    totals. A review with no cache sessions -- the scripted and dry
    models record none -- leaves the cache fields null: nothing
    reported is not a reported zero. `false_positive_majors` stays null:
    whether a raised Major was a false positive is the kit's judgment
    against the key, not the run's own."""
    lenses_run, lenses_not_run, lenses_failed = [], [], []
    entries = _entries_by_lens(review.lenses)
    for name, runs in entries.items():
        states = {entry.state for entry in runs}
        if states & {LensState.CLEAN, LensState.PARTIAL}:
            lenses_run.append(name)
        # A clean entry supersedes the lens's other ones (D76): the gate
        # fails every lens named below. A lens held partial by a timeout
        # alone (#940) has no entry in either state.
        if LensState.CLEAN in states:
            continue
        if LensState.NOT_RUN in states:
            lenses_not_run.append(name)
        if LensState.FAILED in states:
            lenses_failed.append(name)
    findings = []
    for minted in review.verified:
        finding: dict[str, object] = {
            "severity": minted.finding.severity.value,
            **_run_file_location(minted.finding.location),
            "quote": minted.finding.evidence,
            "verified": True,
            "lens": minted.lens,
            # The lens's own confidence (issue #907), null when unknown;
            # never read back to change the verdict or what gets
            # posted -- it's #886's benchmark scoring input.
            "confidence": minted.finding.confidence,
            # The finding's own prose: what is wrong, then the fix. An
            # external benchmark's judge matches review comments by what
            # they say, and the quote above is source lines, not a
            # comment; the span grader never reads this.
            "message": finding_message(minted.finding),
            # Where the quote verified (`quotes.QuoteSource`'s value): a
            # removed-lines quote cites the base side, so a benchmark that
            # reads spans as head lines must not take it as one.
            "source": minted.source,
        }
        if minted.finding.siblings.strip():
            # The sweep note: the grader reads the lines it names as
            # candidates of their own (`parity_key.expand_siblings`).
            finding["siblings"] = minted.finding.siblings
        if minted.also_cited:
            # The findings merged into this one, each at its own verified
            # location, as the post shows them. Without them the grader reads
            # a merged location as never reported (#1442).
            finding["also_cited"] = [
                {
                    "id": citation.id,
                    **_run_file_location(citation.location),
                    "message": citation.finding,
                    "source": citation.source or None,
                }
                for citation in minted.also_cited
            ]
        findings.append(finding)
    # The comparison fields the gate's report reads (D71's run-file
    # fields): the plan's size, the planned lenses that ran clean by
    # D76's at-least-one-clean-entry rule, and the cache sessions' own
    # reported totals -- reads, writes and previous-turn misses, the
    # misses straight from `CacheSession.misses`' definition.
    clean = 0
    if review.planned_lenses:
        clean = sum(
            1
            for name in review.planned_lenses
            if any(entry.state is LensState.CLEAN for entry in entries.get(name, ()))
        )
    if cache:
        cache_read: int | None = sum(session.cache_read_tokens for session in cache)
        cache_write: int | None = sum(session.cache_write_tokens for session in cache)
        misses: int | None = sum(session.misses for session in cache)
    else:
        cache_read = cache_write = misses = None
    return {
        "pr": event.pr_number,
        "model": model,
        "repetition": repetition,
        "head_sha": event.head_sha,
        "coverage_complete": review.coverage_complete,
        "lenses_run": lenses_run,
        "lenses_not_run": lenses_not_run,
        "lenses_failed": lenses_failed,
        # The run file's stops: the first limit that stopped a lens, in
        # the draft's own reading (`_first_limit_stop`), because the gate
        # reads the section the same way.
        "limit_stops": _run_file_limit_stops(review),
        "findings": findings,
        "false_positive_majors": None,
        "lenses_clean": clean,
        "lenses_planned": len(review.planned_lenses),
        "cost_usd": float(review.committed_usd),
        "wall_seconds": round(wall_seconds, 1),
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "previous_turn_misses": misses,
        "input_tokens": None if tokens is None else tokens.input_tokens,
        "output_tokens": None if tokens is None else tokens.output_tokens,
    }


def _register_usage_sinks(
    args: argparse.Namespace, run: _Run, providers: Sequence[OpenRouterProvider]
) -> None:
    """Every eval run registers a sink, so the run file's token totals
    accumulate whether or not a usage log was asked for; the log's own
    per-call guard runs inside the same registration when it exists."""
    run.call_tokens = TokenTotals()
    usage_log = _usage_log_sink(args, run, providers)

    def recorded(call: ServedCall) -> None:
        assert run.call_tokens is not None
        run.call_tokens.add(call)
        if usage_log is not None:
            usage_log(call)

    run.usage_log = recorded
    note_usage_sink(recorded)


def _cmd_eval_run(args: argparse.Namespace, run: _Run) -> int:
    """The parity harness's driver, in the repo: the fixture directory is
    the snapshot at the anchor (the PR, its conversation and threads, the
    CI evidence, the trees), and the product's own review path runs over
    it -- the live context builders, the coordinator, the draft -- with
    the fixed lens set the parity sample needs and the run file the
    eval-parity gate scores. Offline by default (the scripted or dry
    model, the in-memory runner); `--allow-live-inference` runs the real
    provider and the real Sprites against the same fixture, and that run
    spends real money and is the operator's to start."""
    if (
        not isinstance(args.repetition, int)
        or isinstance(args.repetition, bool)
        or args.repetition < 1
    ):
        raise UsageError("--repetition must be a positive integer")
    fixture = Path(args.fixture)
    if not fixture.is_dir():
        raise UsageError(f"fixture directory {fixture} does not exist")
    if not (fixture / "event.json").is_file():
        raise UsageError(f"the fixture carries no event.json: {fixture}")
    for flag, output in (
        ("--run-file", args.run_file),
        ("--tool-log", args.tool_log),
        ("--usage-log", args.usage_log),
    ):
        _check_out_path(output, flag, makes_parents=True)
    args.event = str(fixture / "event.json")
    args.fixtures = str(fixture)
    # Prior rounds at parity (the scope addendum): the fixture's own
    # round-log snapshot is the earlier rounds as they stood at the anchor
    # -- the same file shape, read by the same code a live review reads.
    # The log the run uses is a RUN-SCOPED file under the state dir's
    # eval-runs directory -- never the shared <state-dir>/rounds.jsonl a
    # local agentic-review accumulates its real history in, and never an
    # explicit --round-log the caller named -- so an eval run cannot
    # overwrite or feed on anything but its own copy. The file is
    # initialized here, from the snapshot when the fixture carries one and
    # empty when it does not, so a repeated eval run starts from the
    # fixture and never from the previous run's records; the run appends
    # its own record to this file, and the fixture stays byte-identical. A live
    # run's attestation ledger lives beside it, for the same reason.
    if args.round_log:
        raise UsageError(
            "--round-log is not an eval-run option: the run's round log "
            "is the fixture's snapshot, copied into a run-scoped file the "
            "command owns"
        )
    eval_state = _state_dir(args, run.env) / "eval-runs"
    eval_state.mkdir(parents=True, exist_ok=True)
    args.eval_run_dir = Path(tempfile.mkdtemp(dir=eval_state, prefix="run-"))
    state_rounds = args.eval_run_dir / "rounds.jsonl"
    rounds = fixture / "rounds.jsonl"
    if rounds.is_file():
        shutil.copyfile(rounds, state_rounds)
    else:
        state_rounds.write_bytes(b"")
    args.round_log = str(state_rounds)
    if not args.allow_live_inference:
        args.dry_run = True
    elif args.staged_python:
        # The staged interpreter is a dry-run seam (D98): the live path's
        # runners are real Sprites whose interpreters are resolved by the
        # image's own trusted-shape probe, never by a caller's flag.
        raise UsageError(
            "--staged-python is a dry-run fixture; a live run's "
            "interpreters are the image's own"
        )
    if args.dry_run and not args.staged_python:
        # The decision's default (D98): the staged runner probes the
        # eval's own interpreter -- the one running this command -- so
        # the fixture's declared setup (the pip install that stages
        # pytest) runs with a pip that can drive it.
        args.staged_python = sys.executable
    # The run file's cost and wall come from this review's own settled
    # usage: the spend the review committed and the wall the command
    # took, measured here around the review itself.
    providers: list[OpenRouterProvider] = []
    inner_factory = args.openrouter_factory
    if inner_factory is not None:
        # The review builds its own provider; the run's off-route guard
        # reads the route through the same object, so the factory is
        # wrapped where the run can see it and the provider itself is
        # never re-created.
        def tracked(key: str, limits: CallLimits) -> OpenRouterProvider:
            made = inner_factory(key, limits)
            if isinstance(made, OpenRouterProvider):
                providers.append(made)
            return made

        args.openrouter_factory = tracked
    _register_usage_sinks(args, run, providers)
    started = time.perf_counter()
    try:
        code = _cmd_agentic_review(args, run)
    finally:
        clear_usage_sink()
    wall_seconds = time.perf_counter() - started
    # The guard writes what it has first: the run file and the usage log
    # land whatever the review produced, then the off-route calls are
    # named and the run exits its own code -- the kit reads any non-zero
    # exit as a failed run.
    _write_eval_run_file(args, run, wall_seconds)
    for message in run.off_route:
        run.err.write(f"atlas_reviewer: {message}\n")
    if run.off_route:
        return EXIT_OFF_ROUTE
    return code


def _run_file_limit_stops(review: AgenticReview) -> list[str]:
    """The run file's stops: the first limit that stopped a lens, in the
    draft's own reading (`_first_limit_stop`), because the gate reads the
    section the same way."""
    stop = _first_limit_stop(review)
    return [] if stop is None else [stop.message()]


def _write_eval_run_file(
    args: argparse.Namespace, run: _Run, wall_seconds: float
) -> None:
    """`eval-run --run-file`'s output: the completed review as the
    eval-parity loader's run file. Nothing is written when no run file
    was asked for, or when the review did not complete -- the draft and
    the exit code carry that, and the command's own exit is the review's,
    never a usage error about the missing file."""
    if not args.run_file:
        return
    review = run.review
    if review is None:
        print(
            "no run file written: the review did not complete",
            file=run.err,
        )
        return
    model = _run_file_model(args, run.env, run.tier_model)
    payload = _run_file_from(
        review,
        load_event(Path(args.event)),
        model,
        args.repetition,
        wall_seconds,
        run.cache_sessions,
        run.call_tokens,
    )
    run_path = Path(args.run_file)
    run_path.parent.mkdir(parents=True, exist_ok=True)
    run_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"run file written: {args.run_file}", file=run.err)


def _append_tool_log(path: Path, line: str) -> None:
    """One tool result into the eval run's diagnostic JSONL: appended
    opened-and-closed per line, so a killed review leaves the log it
    wrote and concurrent lenses' lines interleave by write order."""
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
