# SPDX-License-Identifier: MIT
"""Webhook receiver: verify, admit, queue, and run one review at a time.

``python -m atlas_reviewer.service`` listens for GitHub App deliveries and
answers before it runs a review, so the request does not wait on the
controller. ``main`` posts a finished review as one COMMENT through
``publisher_from_env``. A caller that passes no publisher records the
draft and writes nothing to GitHub.

The webhook secret and the App private key stay in this process. The
review child is started without either.

One ``issue_comment`` delivery is more than acknowledged: a ``created``
comment on an open, non-draft pull request in an allowlisted repository,
posted by the repository's owner (or the one login
``ATLAS_REVIEW_COMMAND_LOGIN`` names), whose trimmed body is exactly
``/atlas review`` (or that command followed only by the Claude Code
footer, issue #1241), queues the usual review of the pull request's current
head -- the one review the service runs on request (D105).
"""

from __future__ import annotations

import contextlib
import contextvars
import io
import ipaddress
import json
import math
import os
import random
import re
import shutil
import socket
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from atlas_reviewer import service_status
from atlas_reviewer.budget import (
    DEFAULT_REPO_DAILY_BUDGET_USD,
    LEDGER_UNREADABLE,
    DailySpend,
    SourceNameError,
    repo_daily_budget_usd,
    skip_reason,
)
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import InvalidEventError, PrEvent
from atlas_reviewer.funding import (
    ENV_SELF_TEST_KEYS,
    KIND_OPENROUTER,
    PILOT_KEY_ENV,
    FundingChoice,
    FundingSelector,
    active_choice,
    configured_model,
    funding_key_values,
    key_probe,
    load_funding_sources,
    self_test_key_document,
    sources_cover,
)
from atlas_reviewer.head_change import (
    DECISION_CANCEL,
    DECISION_KEEP,
    DEFAULT_CANCEL_FRACTION,
    POLICIES,
    POLICY_CANCEL,
    POLICY_KEEP,
    Decision,
    Progress,
    PushClass,
    cancel_fraction,
    classify_delivery,
    decide,
    head_change_policy,
    last_run_progress,
    mark_run_start,
    read_progress,
    set_aside_unbooked,
    unbooked_attempts,
)
from atlas_reviewer.http import usable_key
from atlas_reviewer.installation_store import (
    CONSENT_REQUIRED,
    DEFAULT_RETENTION_DAYS,
    ENV_RETENTION_DAYS,
    ENV_STORE_KEY,
    ConsentNotAcknowledgedError,
    InstallationStore,
    InstallationStoreError,
    TenantCredentials,
    retention_days,
)
from atlas_reviewer.ledger import (
    RUNNER_LEDGER,
    carry_runner_ledger,
    make_private_dirs,
)
from atlas_reviewer.model_tier import (
    tier_models,
    tier_wall_factors,
    tiers_fit_sources,
)
from atlas_reviewer.notes import GAP_REVIEW_ERROR, GAP_UNRECORDED
from atlas_reviewer.openrouter import MODEL_ID
from atlas_reviewer.ports import (
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    NotFoundError,
    TransportTimeoutError,
)
from atlas_reviewer.redact import Redactor
from atlas_reviewer.repo_config import (
    DEFAULT_POST_CONFIG,
    PostConfigRead,
    parse_post_config,
)
from atlas_reviewer.retry import may_pass
from atlas_reviewer.review_mode import operator_mode_cap
from atlas_reviewer.review_wide import (
    InstallationLimits,
    operator_repo_ceiling_max,
    operator_review_wall_max,
)
from atlas_reviewer.runner import event_runner_name
from atlas_reviewer.self_test import ENV_INTERVAL_S as ENV_SELF_TEST_INTERVAL_S
from atlas_reviewer.self_test import SelfTest
from atlas_reviewer.self_test import first_delay_from as self_test_first_delay_from
from atlas_reviewer.self_test import interval_from as self_test_interval_from
from atlas_reviewer.service_admit import (
    COMMENT_EVENT,
    DELIVERY_HEADER,
    EVENT_HEADER,
    MAX_ADMISSION_BYTES,
    NO_NARROWING,
    REQUEST_ACTIONS,
    REVIEW_COMMAND,
    REVIEW_MD,
    SIGNATURE_HEADER,
    AdmissionReader,
    Admitted,
    Ignored,
    RepoAdmission,
    RequesterFacts,
    admit,
    admit_comment,
    default_branch,
    narrow,
    narrow_base,
    parse_delivery,
    parse_repo_admission,
    ranked_role,
    requester_allowed,
    requester_policy,
    signature_matches,
    signature_well_formed,
    valid_app_slug,
    valid_login,
)
from atlas_reviewer.service_dispatch import (
    DISPATCH_ENV,
    DispatchError,
    PgDispatch,
    RemoteRunner,
    dispatch_from_env,
)
from atlas_reviewer.service_inbox import (
    Entry,
    Inbox,
    InboxError,
    IntakeLoop,
    Outcome,
)
from atlas_reviewer.service_pg import (
    BACKEND_ENV,
    DATABASE_URL_ENV,
    PgStore,
    backend_from_env,
)
from atlas_reviewer.service_queue import (
    SAVE_BACKOFF_S,
    Board,
    Enqueue,
    Job,
    JobState,
    QueueError,
)
from atlas_reviewer.service_redeliver import Redeliverer, app_jwt
from atlas_reviewer.service_redeliver import start_after as start_redelivery
from atlas_reviewer.service_run import (
    APP_KEY_ENV,
    CLEANUP_WAIT_S,
    DEFAULT_SERVICE_MODE,
    LENS_SUMMARY_KEYS,
    MAX_SERVICE_DEADLINE_S,
    MIN_SERVICE_DEADLINE_S,
    MODE_AGENTIC,
    MODE_ONESHOT,
    WEBHOOK_SECRET_ENV,
    DraftParseError,
    ReviewReport,
    ReviewRun,
    RunConfig,
    RunSecrets,
    child_env,
    known_review_error,
    make_runner,
    review_cost,
    run_dir,
    service_deadline,
    service_mode,
    summarize_draft,
)
from atlas_reviewer.stops import install_interrupts
from atlas_reviewer.telemetry import ERROR, OK, Event, EventSink, JsonlSink, Telemetry
from atlas_reviewer.tier_check import check_tier_routes
from atlas_reviewer.tracing import header_values
from atlas_reviewer.uninstall_check import UninstallCheck
from atlas_reviewer.verdict import STATUS_PREFIX

if TYPE_CHECKING:
    from atlas_reviewer.github_api import GitHubClient
    from atlas_reviewer.http import Transport

DEFAULT_REPO = "brandondees/code-quality-atlas"
# A pool past this is a bad environment value, not a review budget. Each
# review still has the controller's own call and cost caps.
MAX_CONCURRENCY = 32
MAX_BODY_BYTES = 5_000_000
MAX_POST_ATTEMPTS = 5
# A failed post is tried again on this schedule, then given up. The fifth
# attempt does not wait: it is the last try, so there is no fifth delay.
# Each wait is stretched by up to 20% so several machines do not retry
# together. The waits stop a dead GitHub endpoint from turning into a
# tight loop. They are not a cost cap: the review itself has already finished.
_POST_BACKOFF_S = (5.0, 15.0, 30.0, 60.0)
# One current file plus one rotated file. The cap is the operator log,
# not the review queue. It sits on a 1 GB-class volume next to the run
# directories and the round logs, so it can afford to keep days of
# service events -- a Sprites incident's evidence has to outlive Fly's
# own log retention, which keeps about a minute.
_SERVICE_LOG_BYTES = 64 * 1024 * 1024
_BACKOFF_JITTER = 0.2

LENS_SUMMARY_STEP = "lens summary"


class PostNotCurrent(Exception):
    """The head moved, or a stop landed, before the review was sent."""


class PostHookMissing(Exception):
    """The pre-create check was not installed. Nothing is sent."""


class PostAuthError(Exception):
    """GitHub refused the credential. Do not retry."""


class PostPermissionRefused(PostAuthError):
    """The App may not create a review on this pull request: the posting
    token's mint was refused or came back without ``pull_requests:
    write``, or GitHub answered the review endpoints with a
    non-rate-limited 403. Retrying cannot change that. A subclass of
    `PostAuthError`, so every existing handler keeps working; the worker
    reads the subtype to publish the review where the App still may
    (`PostFallback`) instead of losing it."""


class PostRejected(Exception):
    """GitHub rejected the review. The request will not succeed on retry."""


class RateLimited(Exception):
    """GitHub asked the caller to wait. ``retry_after`` is seconds."""

    def __init__(self, message: str, retry_after: float) -> None:
        super().__init__(message)
        self.retry_after = retry_after


# The poster reads this in the worker thread, immediately before the
# create, and sends nothing when it returns false.
before_send: contextvars.ContextVar[Callable[[], bool] | None] = contextvars.ContextVar(
    "atlas_review_before_send", default=None
)
_POLL_S = 0.2
# How long a stop waits for the running review before it cancels it
# (#1142). Fly sends the kill signal, waits ``kill_timeout`` (300 s, its
# maximum) and then ends the Machine. The drain, the cancelled child's
# Sprite cleanup (``CLEANUP_WAIT_S``, 90 s) and 30 s for the parent to
# exit have to fit inside that, so the drain gets what is left: 180 s.
SHUTDOWN_DRAIN_S = 180.0
# The job states that hold paid work in flight. A stop that lands while
# one of them is set throws that work away, so the drain waits on them
# and ``/status`` reports the service busy. A queued or post-pending job
# is on the volume and is picked up again after a restart.
_IN_FLIGHT = frozenset({JobState.RUNNING, JobState.POSTING})
_REQUEST_TIMEOUT_S = 20.0
# How long a request's line and headers may take to arrive, and then its
# body. GitHub sends a delivery at once and gives up on it after 10
# seconds, so the two together stay under that. Both are separate from
# the socket's idle timeout, which starts again with every byte.
_HEADER_BUDGET_S = 3.0
_BODY_BUDGET_S = 5.0
# Open connections, one thread each. More than the body reads below, so a
# GET is still answered while every body read is taken.
_MAX_HTTP_HANDLERS = 128
# Bodies being read or checked at once, and how many of those one client
# may have. Each is held in memory, so at `MAX_BODY_BYTES` the total is
# 320 MB.
_MAX_BODY_READS = 64
_MAX_CLIENT_BODY_READS = 8
# Fly's proxy sets this to the client's address, replacing any value the
# client sent. The service listens on IPv4 only, which nothing but that
# proxy reaches.
CLIENT_IP_HEADER = "Fly-Client-IP"

Publisher = Callable[[PrEvent, ReviewReport], bool]
# Where a review goes when the App may not post it (`PostPermissionRefused`):
# the channels that took it (empty when none did) and what each refused
# channel answered. It never raises, and it never posts a pull-request
# review -- that is the permission it is standing in for.
PostFallback = Callable[[PrEvent, ReviewReport], tuple[tuple[str, ...], str]]
# The one fallback channel that carries the review's findings. Any other
# outcome -- the count-only commit status, or no channel -- leaves the
# service log as the findings' record.
FALLBACK_FULL_CHANNEL = "check run"
Runner = Callable[[PrEvent, threading.Event], ReviewRun]


class PostPublisher(Protocol):
    """A publisher ``serve`` may hand the optional post-config source to:
    the poster's own ``post``, whose third parameter is optional and read
    after the poster's own dedupe checks, and whose fourth carries the
    stale-thread report's log sink (issue #889). The protocol names the
    contract the wrapper relies on, so passing a strict two-argument
    publisher together with a ``post_config_fetcher`` is a type error at
    the ``serve`` call site, not a ``TypeError`` on every post (r1 review
    of #770, Nit 2). A publisher used without a fetcher is never called
    with the third argument, so the plain ``Publisher`` shape keeps
    working."""

    def __call__(
        self,
        event: PrEvent,
        report: ReviewReport,
        post_config: PostConfigSource | None = ...,
        stale_report: Callable[[Sequence[str]], None] | None = ...,
    ) -> bool: ...


# The default-branch ``REVIEW.md`` fetch behind the repo's own post
# settings (config slice S3, D84): one repo name in, the file's bytes or
# None when there is no file there. The same shape the admission read's
# reader has, minus the default-branch argument -- at post time no
# payload carries it, so the fetcher recovers the branch itself.
PostConfigFetcher = Callable[[str], bytes | None]
# The per-post source the wrapped publisher hands the poster: called
# lazily, after the poster's own dedupe checks, so an already-posted
# head spends no read. It never raises; a gap reads as the default.
PostConfigSource = Callable[[], PostConfigRead]


class ServiceError(Exception):
    """Startup configuration that must stop the process before it listens."""


@dataclass(frozen=True)
class ServiceConfig:
    secret: str
    allowlist: frozenset[str]
    concurrency: int = 1
    host: str = "127.0.0.1"
    port: int = 8080
    state_dir: Path = Path(".atlas-reviewer-state")
    provider: str = "offline"
    allow_live_inference: bool = False
    max_body_bytes: int = MAX_BODY_BYTES
    mode: str = DEFAULT_SERVICE_MODE
    # None: resolve from the mode in `serve` (`service_deadline`), whose
    # agentic default is the deadline bound's ceiling -- there the parent
    # deadline is a backstop; the child's derived wall is the real limit.
    deadline_s: float | None = None
    # The keep-or-cancel policy for a push that lands mid-review (#702,
    # D79): `keep` holds the new head back while the running review
    # finishes and queues it as its follow-up; `cancel` restores the
    # blanket supersede. `cancel_fraction` is the "early" threshold the
    # cancel branch compares the lens and spend fractions against.
    head_change_policy: str = POLICY_KEEP
    cancel_fraction: float = DEFAULT_CANCEL_FRACTION
    # The per-tenant daily spend bound (config slice S9, D81): the
    # operator's per-repo daily budget, the decided $100 default. The
    # per-installation daily cap rides the same check through
    # `DailySpend.cap_for` -- from S10's store, via
    # `InstallationStore.installation_cap` -- and the operator max per
    # review (`ATLAS_REPO_CEILING_MAX_USD`) is the child's clamp and is
    # validated here but read there from the environment.
    repo_daily_budget_usd: Decimal = DEFAULT_REPO_DAILY_BUDGET_USD
    # The retention sweep's window (config slice S10): how long an
    # installation's stored state may sit unrefreshed before the boot
    # sweep asks GitHub whether the App is still installed, and deletes
    # it when it is not: this catches a missed uninstall webhook.
    installation_retention_days: int = DEFAULT_RETENTION_DAYS
    # The comment trigger's identity (D105): the one login whose
    # `/atlas review` comment queues a review, compared without case.
    # Empty -- the default -- leaves the trigger with the repository's
    # owner as GitHub computes it, the comment's `author_association`
    # being `OWNER`; the setting exists for a deployment whose review
    # commands come from an account that is not the owner.
    review_command_login: str = ""
    # The App's slug (issue #1052): the service's own bot login,
    # `{slug}[bot]`, is the one identity the self-loop guard blocks
    # before any policy check, on every requester-driven trigger. Empty
    # -- a deployment that names no slug -- derives no bot login, and
    # the guard blocks nothing; the deployment is then one that never
    # said who it is.
    app_slug: str = ""
    # The native trigger's reviewer identities (issue #1052): the decoy
    # logins that stand in for the App, which GitHub itself cannot be
    # asked to review. A deployment identity, so it is not repo config;
    # empty -- the default -- leaves the native trigger off, and the
    # comment trigger is the only way to ask.
    request_logins: frozenset[str] = frozenset()
    # The periodic self-test (D1216): its period and the delay
    # before the first run after boot, in seconds. 0 -- this dataclass's
    # default, so a config built in code runs none -- turns it off;
    # `config_from_env` defaults it on, every 6 hours.
    self_test_interval_s: float = 0.0
    self_test_first_delay_s: float = 0.0

    # The intake inbox (service_inbox): on by default. Off
    # (ATLAS_SERVICE_INBOX=off) admits inside the webhook handler, as
    # before the inbox.
    inbox: bool = True
    # Where the review queue lives (D1225): "file" (the JSON file on the
    # volume, the default) or "postgres" (ATLAS_QUEUE_BACKEND=postgres,
    # with DATABASE_URL).
    queue_backend: str = "file"
    # Where reviews run (D1230): "local" (a child of this process, the
    # default) or "postgres" (ATLAS_REVIEW_DISPATCH=postgres: a worker
    # Machine claims the run through DATABASE_URL, `service_dispatch`).
    dispatch: str = "local"

    def __post_init__(self) -> None:
        if len(self.secret) < 16:
            raise ServiceError("the webhook secret must be at least 16 characters")
        if self.app_slug and not valid_app_slug(self.app_slug):
            raise ServiceError("ATLAS_GITHUB_APP_SLUG must be an App slug")
        if not self.allowlist:
            raise ServiceError("the repository allowlist is empty")
        if (
            isinstance(self.concurrency, bool)
            or not isinstance(self.concurrency, int)
            or not 1 <= self.concurrency <= MAX_CONCURRENCY
        ):
            raise ServiceError(
                f"concurrency must be an integer from 1 to {MAX_CONCURRENCY}"
            )
        if self.provider not in {"offline", "openrouter"}:
            raise ServiceError("provider must be offline or openrouter")
        if self.provider == "openrouter" and not self.allow_live_inference:
            raise ServiceError(
                "openrouter reviews need live inference enabled on the service"
            )
        if self.mode not in {MODE_AGENTIC, MODE_ONESHOT}:
            raise ServiceError(
                f"service mode must be {MODE_AGENTIC} or {MODE_ONESHOT}, "
                f"not {self.mode!r}"
            )
        if self.deadline_s is not None and (
            isinstance(self.deadline_s, bool)
            or not isinstance(self.deadline_s, (int, float))
            or not math.isfinite(self.deadline_s)
            or not MIN_SERVICE_DEADLINE_S <= self.deadline_s <= MAX_SERVICE_DEADLINE_S
        ):
            raise ServiceError(
                f"the review deadline must be between "
                f"{MIN_SERVICE_DEADLINE_S:.0f} and "
                f"{MAX_SERVICE_DEADLINE_S:.0f} seconds"
            )
        if self.head_change_policy not in POLICIES:
            raise ServiceError(
                f"the head-change policy must be {POLICY_KEEP} or "
                f"{POLICY_CANCEL}, not {self.head_change_policy!r}"
            )
        if (
            isinstance(self.cancel_fraction, bool)
            or not isinstance(self.cancel_fraction, (int, float))
            or not math.isfinite(self.cancel_fraction)
            or not 0.0 <= self.cancel_fraction <= 1.0
        ):
            raise ServiceError("the cancel fraction must be between 0.0 and 1.0")
        if (
            isinstance(self.repo_daily_budget_usd, bool)
            or not isinstance(self.repo_daily_budget_usd, Decimal)
            or not self.repo_daily_budget_usd.is_finite()
            or self.repo_daily_budget_usd <= 0
        ):
            raise ServiceError("the repo daily budget must be a positive dollar amount")
        if (
            isinstance(self.installation_retention_days, bool)
            or not isinstance(self.installation_retention_days, int)
            or self.installation_retention_days < 1
        ):
            raise ServiceError(
                "the installation retention window must be a positive whole "
                "number of days"
            )


@dataclass(frozen=True)
class HttpResult:
    status: int
    body: bytes
    detail: str = ""
    # The sanitized event/action/delivery/changes/pr fields of a
    # signature-verified delivery, appended to the result log line (#941).
    # Empty for the replies sent before the signature is checked.
    context: str = ""


# The read behind the comment trigger (D105): one repository and issue
# number in, the pull request's current head, state and draft flag out.
# The ``issue_comment`` payload carries no head, so the handler reads
# the current one before queueing; the reader raises on a reply it
# cannot name a head from, and the caller treats that as the gap. The
# state and the draft flag ride the same reply and are the
# authoritative answer -- the payload named them first, but the comment
# and the read are two moments -- and the caller holds the enqueue
# against them.
CommentHeadReader = Callable[[str, int], "CommentHead"]

# The collaborator-permission lookup behind the requester policy's
# ``permission:`` entries (#1052): a repository and a login in, the
# user's effective role name out -- or an exception, which the caller
# treats as the gap and as "doesn't match", never as a widened allow.
PermissionReader = Callable[[str, str], str]


@dataclass(frozen=True)
class CommentHead:
    """The comment trigger's read result. ``state`` and ``draft`` stay
    the values the reply carried, typed loose so a reply that omits
    them is visible to the fail-closed checks rather than defaulted
    into an admit."""

    head_sha: str
    state: object
    draft: object


# The fixed reason a comment trigger's head resolution failed under.
HEAD_READ_REASON = "head"
# A request refused only because a read behind the decision failed in a
# way that may pass (#1383): who the requester is on the repository, and
# the repository's own policy. Both stay refusals once the retries end.
PERMISSION_READ_REASON = "permission-read"
ADMISSION_READ_REASON = "admission-read"
_READ_REASONS = frozenset(
    f"ignored:{reason}"
    for reason in (HEAD_READ_REASON, PERMISSION_READ_REASON, ADMISSION_READ_REASON)
)
STATUS_ROUTE = "/status"


def status_body(
    board: Board,
    worker: Worker | None,
    self_test: SelfTest | None = None,
    inbox: Inbox | None = None,
) -> bytes:
    """The ``/status`` reply (#1142): whether a deploy would throw work
    away right now. Counts only, by job state, with no repository, pull
    request or head in it, since the route needs no signature. ``idle``
    is true when nothing is running or posting; ``draining`` is true
    once a stop has begun waiting for the work in flight. ``self_test``
    is the periodic self-test's last result (D1216): fixed labels
    and a UTC time, ``off`` when the schedule is off; absent when the
    service runs none. A self-test in flight makes the service not idle,
    so a deploy waits for its Sprite to be destroyed. ``inbox`` and
    ``inbox_bad`` count the deliveries waiting for admission and the ones
    set aside because they do not decode; null when the directory cannot
    be read, absent with the inbox off."""
    counts = {state.value: 0 for state in JobState}
    for _sha, state in board.states():
        counts[state.value] += 1
    in_flight = sum(counts[state.value] for state in _IN_FLIGHT)
    testing = self_test is not None and self_test.running
    body: dict[str, object] = {
        "idle": in_flight == 0 and not testing,
        "draining": worker is not None and worker.draining,
        "running": counts[JobState.RUNNING.value],
        "posting": counts[JobState.POSTING.value],
        "queued": counts[JobState.QUEUED.value],
        "post_pending": counts[JobState.POST_PENDING.value],
    }
    if self_test is not None:
        body["self_test"] = self_test.status()
    if inbox is not None:
        try:
            body["inbox"], body["inbox_bad"] = inbox.counts()
        except OSError:
            body["inbox"] = body["inbox_bad"] = None
    return (json.dumps(body, sort_keys=True) + "\n").encode("utf-8")


def _in_flight(board: Board) -> bool:
    """True while a review is running or posting: a self-test does not
    start then, so it does not add a Sprite to a review's in flight."""
    return any(state in _IN_FLIGHT for _sha, state in board.states())


def accept_delivery(
    path: str,
    headers: Mapping[str, str],
    body: bytes,
    config: ServiceConfig,
    inbox: Inbox,
) -> HttpResult | None:
    """The inbox's half of a webhook POST (service_inbox): check what
    needs no GitHub read -- the route, the size and the signature --
    then keep the delivery and answer 202. None for a request that is
    not a webhook POST, which ``handle_delivery`` answers as before.

    The answer is the same 202 for every verified delivery; whether it
    queues a review is decided later, by the intake thread, and logged
    there. A full inbox answers 503 and an inbox that cannot be written
    500, so GitHub records the delivery as failed rather than accepted."""
    if path.split("?", 1)[0] != "/webhook":
        return None
    if len(body) > config.max_body_bytes:
        return HttpResult(413, b"body too large\n", "body too large")
    if not signature_matches(body, _header(headers, SIGNATURE_HEADER), config.secret):
        return HttpResult(401, b"bad signature\n", "bad signature")
    context = _log_context(headers, body)
    try:
        kept = inbox.put(headers, body)
    except InboxError as exc:
        return HttpResult(
            500, b"inbox unavailable\n", f"inbox unavailable: {exc}", context
        )
    if not kept:
        return HttpResult(503, b"inbox full\n", "inbox full", context)
    return HttpResult(202, b"accepted\n", "inbox:accepted", context)


def retryable(result: HttpResult) -> bool:
    """True when an admission outcome may change on a later attempt: a
    full queue or a store it could not use (5xx), a pull request head
    that could not be read, or a requester refused because a read behind
    that decision failed. Every other outcome is final."""
    return result.status >= 500 or result.detail in _READ_REASONS


def admit_entry(
    entry: Entry,
    config: ServiceConfig,
    board: Board,
    **deps: Any,
) -> Outcome:
    """Admit one inbox entry with ``handle_delivery``, under the intake
    read budget. The stored signature is checked again, as on any
    delivery."""
    token = _read_budget_override.set(INTAKE_READ_BUDGET_S)
    try:
        result = handle_delivery(
            "POST", "/webhook", entry.headers, entry.body, config, board, **deps
        )
    finally:
        _read_budget_override.reset(token)
    detail = f" {result.detail}" if result.detail else ""
    context = f" {result.context}" if result.context else ""
    return Outcome(
        retryable(result),
        f"atlas-reviewer: intake {result.status} attempt {entry.attempts + 1}"
        f"{detail}{context}",
    )


def handle_delivery(
    method: str,
    path: str,
    headers: Mapping[str, str],
    body: bytes,
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None = None,
    classifier: PushClassifier | None = None,
    telemetry: Telemetry | None = None,
    admission_reader: AdmissionReader | None = None,
    comment_head_reader: CommentHeadReader | None = None,
    permission_reader: PermissionReader | None = None,
    spend: DailySpend | None = None,
    installations: InstallationStore | None = None,
    self_test: SelfTest | None = None,
    inbox: Inbox | None = None,
) -> HttpResult:
    """One HTTP request. A bad signature is refused. Everything else that
    is not a queued review is acknowledged so GitHub does not keep the
    delivery open, and nothing is enqueued -- except the two
    requester-driven triggers, an admitted `/atlas review` comment and a
    native request or assignment naming a configured reviewer identity
    (#1052), which queue like a ``pull_request`` delivery does."""
    route = path.split("?", 1)[0]
    if method == "GET" and route == "/health":
        return HttpResult(200, b"ok\n")
    if method == "GET" and route == STATUS_ROUTE:
        return HttpResult(200, status_body(board, worker, self_test, inbox))
    if method != "POST" or route != "/webhook":
        return HttpResult(404, b"not found\n")
    if len(body) > config.max_body_bytes:
        return HttpResult(413, b"body too large\n", "body too large")
    if not signature_matches(body, _header(headers, SIGNATURE_HEADER), config.secret):
        return HttpResult(401, b"bad signature\n", "bad signature")
    context = _log_context(headers, body)
    return replace(
        _verified_delivery(
            _header(headers, EVENT_HEADER),
            body,
            config,
            board,
            worker=worker,
            classifier=classifier,
            telemetry=telemetry,
            admission_reader=admission_reader,
            comment_head_reader=comment_head_reader,
            permission_reader=permission_reader,
            spend=spend,
            installations=installations,
        ),
        context=context,
    )


_LOG_EVENT = re.compile(r"[a-z_.]{1,40}")
_LOG_ACTION = re.compile(r"[a-z_]{1,40}")
_LOG_DELIVERY = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)
_LOG_CHANGE_KEYS = ("base", "body", "title")


def _log_context(headers: Mapping[str, str], body: bytes) -> str:
    """The log fields of a signature-verified delivery. Every value is
    matched against a fixed shape and replaced by a placeholder when it
    does not fit, so a sender cannot put free text in the log line; the
    body is read defensively because it is only parsed here, not yet
    validated."""
    event = _header(headers, EVENT_HEADER) or ""
    delivery = _header(headers, DELIVERY_HEADER) or ""
    payload = parse_delivery(body)
    action = payload.get("action") if payload is not None else None
    changes = payload.get("changes") if payload is not None else None
    fields = [
        f"event={event if _LOG_EVENT.fullmatch(event) else 'other'}",
        "action="
        + (
            "none"
            if action is None
            else action
            if isinstance(action, str) and _LOG_ACTION.fullmatch(action)
            else "other"
        ),
        f"delivery={delivery if _LOG_DELIVERY.fullmatch(delivery) else 'none'}",
    ]
    if isinstance(changes, dict):
        kept = ",".join(key for key in _LOG_CHANGE_KEYS if key in changes)
        fields.append(f"changes={kept or 'none'}")
    number = _log_pr_number(payload)
    if number is not None:
        fields.append(f"pr={number}")
    return " ".join(fields)


def _log_pr_number(payload: Mapping[str, Any] | None) -> int | None:
    """The pull request (or commented issue) number, only when it is an
    integer; a bool is not one."""
    if payload is None:
        return None
    for key in ("pull_request", "issue"):
        holder = payload.get(key)
        number = holder.get("number") if isinstance(holder, dict) else None
        if isinstance(number, int) and not isinstance(number, bool):
            return number
    return None


def _verified_delivery(
    event_name: str | None,
    body: bytes,
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    admission_reader: AdmissionReader | None,
    comment_head_reader: CommentHeadReader | None,
    permission_reader: PermissionReader | None,
    spend: DailySpend | None,
    installations: InstallationStore | None,
) -> HttpResult:
    """The dispatch of a delivery whose signature already matched."""
    if event_name == "ping":
        return HttpResult(200, b"pong\n", "ping")
    if event_name == INSTALLATION_EVENT:
        # The uninstall webhook (config slice S10, D81 §7 decision 8):
        # the installation's stored state -- credentials, cap and
        # consent -- is deleted here. The delivery was already
        # signature-verified above.
        return _installation_delivery(body, installations, telemetry)
    if event_name == COMMENT_EVENT:
        return _comment_delivery(
            body,
            config,
            board,
            worker=worker,
            classifier=classifier,
            telemetry=telemetry,
            head_reader=comment_head_reader,
            admission_reader=admission_reader,
            permission_reader=permission_reader,
            spend=spend,
        )
    if event_name != "pull_request":
        return HttpResult(202, b"ignored\n", "ignored:event")
    return _pull_request_delivery(
        body,
        config,
        board,
        worker=worker,
        classifier=classifier,
        telemetry=telemetry,
        head_reader=comment_head_reader,
        admission_reader=admission_reader,
        permission_reader=permission_reader,
        spend=spend,
    )


def _pull_request_delivery(
    body: bytes,
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    head_reader: CommentHeadReader | None,
    admission_reader: AdmissionReader | None,
    permission_reader: PermissionReader | None,
    spend: DailySpend | None,
) -> HttpResult:
    """The ``pull_request`` delivery's dispatch: parse, then route -- the
    native trigger's two actions to their own path, everything else
    through the event-driven admission."""
    payload = parse_delivery(body)
    if payload is None:
        return HttpResult(202, b"ignored\n", "ignored:body")
    if _is_native_request(payload):
        return _native_request(
            payload,
            config,
            board,
            worker=worker,
            classifier=classifier,
            telemetry=telemetry,
            head_reader=head_reader,
            admission_reader=admission_reader,
            permission_reader=permission_reader,
            spend=spend,
        )
    # The ordinary path has no requester to guard: the self-loop guard
    # belongs to the requester-driven triggers, which route above.
    decision = admit(payload, config.allowlist, blocked_logins=frozenset())
    if isinstance(decision, Admitted):
        # The per-tenant daily bounds (config slice S9, D81) refuse before
        # any GitHub read: a repo over its day's budget -- or over its
        # installation's daily cap, when one is set -- costs no admission
        # read and no review, and the refusal is recorded, never silent.
        # The check runs again at preflight, inside the worker, because a
        # delivery can sit queued while the day's total is spent.
        if spend is not None:
            refusal, gap = spend.refusal(
                decision.event.repo, _delivery_installation(payload)
            )
            if refusal:
                _record(
                    telemetry,
                    "review skipped",
                    {**_fields(decision.event), "reason": skip_reason(refusal)},
                    error=f"{refusal} ({gap})" if gap else refusal,
                )
                return HttpResult(202, b"ignored\n", f"ignored:{skip_reason(refusal)}")
        # The handler's GitHub reads -- the admission read and, when a
        # review is running, the head-change classification -- share one
        # overall budget, so the two together cannot hold the handler
        # past GitHub's response window (round-1 review of #756, Minor
        # 2: two full budgets stacked to ~16 s).
        read_started = _monotonic()
        if admission_reader is not None:
            # The repo's own narrowing is read after the operator's
            # envelope has passed, so a fetch happens only for a
            # delivery that would otherwise be queued, and a repo can
            # only ever narrow what the operator already admits.
            admission = _repo_admission(
                admission_reader,
                decision.event.repo,
                default_branch(payload),
                _fields(decision.event),
                telemetry,
            )
            skipped = narrow(payload, admission)
            if isinstance(skipped, Ignored):
                _record(
                    telemetry,
                    "review skipped",
                    {**_fields(decision.event), "reason": skipped.reason},
                )
                return HttpResult(202, b"ignored\n", f"ignored:{skipped.reason}")
        return _admit_to_queue(
            decision,
            config,
            board,
            worker=worker,
            classifier=classifier,
            telemetry=telemetry,
            read_started=read_started,
        )
    return HttpResult(202, b"ignored\n", f"ignored:{decision.reason}")


def _comment_delivery(
    body: bytes,
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    head_reader: CommentHeadReader | None,
    admission_reader: AdmissionReader | None,
    permission_reader: PermissionReader | None,
    spend: DailySpend | None,
) -> HttpResult:
    """The comment trigger's dispatch: parse, then decide. An
    unparseable body is acknowledged and ignored, like any other."""
    payload = parse_delivery(body)
    if payload is None:
        return HttpResult(202, b"ignored\n", "ignored:body")
    return _comment_command(
        payload,
        config,
        board,
        worker=worker,
        classifier=classifier,
        telemetry=telemetry,
        head_reader=head_reader,
        admission_reader=admission_reader,
        permission_reader=permission_reader,
        spend=spend,
    )


def _comment_command(
    payload: Mapping[str, Any],
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    head_reader: CommentHeadReader | None,
    admission_reader: AdmissionReader | None,
    permission_reader: PermissionReader | None,
    spend: DailySpend | None,
) -> HttpResult:
    """The comment trigger (D105): one admitted `/atlas review` comment
    queues the usual review of the pull request's current head.

    The operator's envelope -- the allowlist, the exact command, an open
    non-draft PR -- is all admission's, checked before anything is read.
    Who may ask is the repo's own requester policy (#1052), read from
    the ``REVIEW.md`` on the repository's **default branch** and decided
    through one gate with the native trigger's: the comment's
    ``user.login`` against the policy, with the collaborator-permission
    lookup the policy's ``permission:`` entries need. The repo's own
    narrowing is deliberately not applied here -- it narrows
    *event-driven* admission by the delivery's pull-request fields,
    which an ``issue_comment`` payload does not carry, and a review the
    requester explicitly asked for is the request itself, not an event
    to skip. The spend bounds apply as on any delivery, before any
    read: a repo over its day's budget costs no read and no review.

    The head is resolved with one bounded read -- the payload does not
    carry it -- and the read's own authoritative answer is what the
    enqueue is held against: the comment and the read are two moments,
    and a pull request that closed or turned draft in between, or whose
    payload carried no draft flag at all, must not queue a paid review.
    A read that fails, times out, or names no head ignores the comment
    with the fixed reason and the gap on the telemetry. The policy's
    reads and the head read share the handler's one read budget. The
    queue's own dedupe then decides as a ``pull_request`` delivery's
    would -- a head with a review in progress is a duplicate, a newer
    head decides keep-or-cancel under the configured policy -- with one
    difference (#1112): a comment on the current head whose review
    already finished queues that head again as a re-review, because the
    comment is a request and not a redelivered event. The comment's id
    names the re-review, and a redelivery of a comment the queue already
    acted on stays a duplicate."""
    started = telemetry.elapsed() if telemetry is not None else 0.0
    trigger = admit_comment(payload, config.allowlist, _bot_logins(config))
    if isinstance(trigger, Ignored):
        return HttpResult(202, b"ignored\n", f"ignored:{trigger.reason}")
    fields: dict[str, str | int] = {"repo": trigger.repo, "pr": trigger.pr_number}
    if spend is not None:
        refusal, gap = spend.refusal(trigger.repo, _delivery_installation(payload))
        if refusal:
            _record(
                telemetry,
                "review skipped",
                {**fields, "reason": skip_reason(refusal)},
                start_s=started,
                error=f"{refusal} ({gap})" if gap else refusal,
            )
            return HttpResult(202, b"ignored\n", f"ignored:{skip_reason(refusal)}")
    read_started = _monotonic()
    admission = _repo_admission(
        admission_reader,
        trigger.repo,
        default_branch(payload),
        fields,
        telemetry,
    )
    denied = _requester_gate(
        config,
        payload,
        trigger.repo,
        trigger.requester,
        fields,
        admission,
        permission_reader=permission_reader,
        telemetry=telemetry,
        read_started=read_started,
    )
    if denied is not None:
        return HttpResult(202, b"ignored\n", f"ignored:{denied.reason}")
    if head_reader is None:
        gap = (
            "no head reader is configured; the App credentials are absent"
            " or malformed, so the pull request's current head cannot be"
            " resolved"
        )
        head: CommentHead | None = None
        timed_out = False
    else:
        head, gap, timed_out = _call_bounded(
            head_reader,
            trigger.repo,
            trigger.pr_number,
            budget_s=_budget_left(read_started),
            what="head read",
        )
    if not isinstance(head, CommentHead) or not head.head_sha:
        _record(
            telemetry,
            "review skipped",
            {**fields, "reason": HEAD_READ_REASON},
            start_s=started,
            error=gap,
            timed_out=timed_out,
        )
        return HttpResult(202, b"ignored\n", f"ignored:{HEAD_READ_REASON}")
    # The read's answer, not the payload's, is the authority (round-1
    # review of #954, M1): both checks fail closed, so a state or a
    # draft flag the read does not carry is a refusal, not an admit.
    if head.state != "open":
        return HttpResult(202, b"ignored\n", "ignored:state")
    if head.draft is not False:
        return HttpResult(202, b"ignored\n", "ignored:draft")
    try:
        event = PrEvent(
            repo=trigger.repo, pr_number=trigger.pr_number, head_sha=head.head_sha
        )
    except InvalidEventError as exc:
        _record(
            telemetry,
            "review skipped",
            {**fields, "reason": "event"},
            start_s=started,
            error=str(exc),
        )
        return HttpResult(202, b"ignored\n", "ignored:event")
    return _admit_to_queue(
        Admitted(event, trigger.updated_at),
        config,
        board,
        worker=worker,
        classifier=classifier,
        telemetry=telemetry,
        read_started=read_started,
        request_id=trigger.comment_id,
    )


def _is_native_request(payload: Mapping[str, Any]) -> bool:
    """Whether the delivery is one of the native trigger's actions
    (#1052), which route to their own dispatch."""
    action = payload.get("action")
    return isinstance(action, str) and action in REQUEST_ACTIONS


def _native_request(
    payload: Mapping[str, Any],
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    head_reader: CommentHeadReader | None,
    admission_reader: AdmissionReader | None,
    permission_reader: PermissionReader | None,
    spend: DailySpend | None,
) -> HttpResult:
    """The native trigger's dispatch (issue #1052): a ``review_requested``
    or ``assigned`` delivery naming a configured reviewer identity queues
    the usual review, through the same requester gate the comment
    trigger passes and the same queue -- so a comment and a request on
    the same head produce one review, and a request on a settled head is
    a duplicate.

    The payload-only envelope runs first, with no read: the allowlist,
    the open non-draft same-repo shape, the self-loop guard, and the
    identity the delivery names against the configured logins. A
    delivery that names no identity the deployment listens on -- and
    carries no team a repo's config could admit -- is ignored without
    spending a read; the deployment that configured no login at all has
    its native trigger off entirely. The repo's config is then read once
    from the **default branch** -- the same read the ordinary
    ``pull_request`` path makes -- for the team identities, the
    ``review_request_actions`` narrowing, the requester policy and the
    base-branch narrowing; the event skips do not apply here, because an
    explicit request is the request itself (the same reasoning that
    keeps the comment trigger outside the narrowing). The requester --
    the ``sender``, who clicked the control -- passes the one gate, the
    pull request's current state and draft flag are re-read with the
    read's own answer held to be authoritative exactly as the comment
    path holds its head read (#954 round-1), and the head SHA that
    queues is the payload's own."""
    action = payload.get("action")
    repository = payload.get("repository")
    repo = repository.get("full_name") if isinstance(repository, dict) else None
    if not isinstance(repo, str) or repo not in config.allowlist:
        return HttpResult(202, b"ignored\n", "ignored:allowlist")
    started = telemetry.elapsed() if telemetry is not None else 0.0
    first = admit(
        payload,
        config.allowlist,
        request_logins=config.request_logins,
        blocked_logins=_bot_logins(config),
    )
    if isinstance(first, Ignored):
        team_possible = isinstance(payload.get("requested_team"), dict) and (
            first.reason == "reviewer"
        )
        if not team_possible:
            return HttpResult(202, b"ignored\n", f"ignored:{first.reason}")
    if spend is not None:
        refusal, gap = spend.refusal(repo, _delivery_installation(payload))
        if refusal:
            _record(
                telemetry,
                "review skipped",
                {"repo": repo, "reason": skip_reason(refusal)},
                start_s=started,
                error=f"{refusal} ({gap})" if gap else refusal,
            )
            return HttpResult(202, b"ignored\n", f"ignored:{skip_reason(refusal)}")
    read_started = _monotonic()
    pull = payload.get("pull_request")
    raw_number = pull.get("number") if isinstance(pull, dict) else None
    # The first pass validated the shape: the number is a positive int,
    # or the delivery was already refused above.
    number = raw_number if isinstance(raw_number, int) else 0
    read_fields: dict[str, str | int] = {"repo": repo, "pr": number}
    admission = _repo_admission(
        admission_reader, repo, default_branch(payload), read_fields, telemetry
    )
    if isinstance(first, Ignored):
        # The first pass named no identity the deployment listens on and
        # carries a team: the repo's own team identities are what can
        # still admit it, and they live in the config just read.
        second = admit(
            payload,
            config.allowlist,
            request_logins=config.request_logins,
            request_teams=admission.request_teams,
            blocked_logins=_bot_logins(config),
        )
        if isinstance(second, Ignored):
            reason = ADMISSION_READ_REASON if admission.unread else second.reason
            return HttpResult(202, b"ignored\n", f"ignored:{reason}")
        return _queue_native(
            second,
            payload,
            action,
            admission,
            config,
            board,
            repo=repo,
            started=started,
            read_started=read_started,
            worker=worker,
            classifier=classifier,
            telemetry=telemetry,
            head_reader=head_reader,
            permission_reader=permission_reader,
        )
    return _queue_native(
        first,
        payload,
        action,
        admission,
        config,
        board,
        repo=repo,
        started=started,
        read_started=read_started,
        worker=worker,
        classifier=classifier,
        telemetry=telemetry,
        head_reader=head_reader,
        permission_reader=permission_reader,
    )


def _queue_native(
    decision: Admitted,
    payload: Mapping[str, Any],
    action: object,
    admission: RepoAdmission,
    config: ServiceConfig,
    board: Board,
    *,
    repo: str,
    started: float,
    read_started: float,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    head_reader: CommentHeadReader | None,
    permission_reader: PermissionReader | None,
) -> HttpResult:
    """The admitted native request's narrowing and queueing: which
    actions the repo allows, the base-branch narrowing (no event skips
    -- an explicit request is the request itself), the requester gate,
    the authoritative state and draft re-read, and the queue, whose
    dedupe is what makes a comment and a request on one head one
    review."""
    fields = _fields(decision.event)
    if action not in (admission.request_actions or REQUEST_ACTIONS):
        return HttpResult(202, b"ignored\n", "ignored:action")
    skipped = narrow_base(payload, admission)
    if isinstance(skipped, Ignored):
        _record(
            telemetry,
            "review skipped",
            {**fields, "reason": skipped.reason},
        )
        return HttpResult(202, b"ignored\n", f"ignored:{skipped.reason}")
    denied = _requester_gate(
        config,
        payload,
        repo,
        decision.requester,
        fields,
        admission,
        permission_reader=permission_reader,
        telemetry=telemetry,
        read_started=read_started,
    )
    if denied is not None:
        return HttpResult(202, b"ignored\n", f"ignored:{denied.reason}")
    if head_reader is None:
        gap = (
            "no head reader is configured; the App credentials are absent"
            " or malformed, so the pull request's current state cannot be"
            " re-read"
        )
        head: CommentHead | None = None
        timed_out = False
    else:
        head, gap, timed_out = _call_bounded(
            head_reader,
            repo,
            decision.event.pr_number,
            budget_s=_budget_left(read_started),
            what="head read",
        )
    if not isinstance(head, CommentHead) or not head.head_sha:
        _record(
            telemetry,
            "review skipped",
            {**fields, "reason": HEAD_READ_REASON},
            start_s=started,
            error=gap,
            timed_out=timed_out,
        )
        return HttpResult(202, b"ignored\n", f"ignored:{HEAD_READ_REASON}")
    if head.state != "open":
        return HttpResult(202, b"ignored\n", "ignored:state")
    if head.draft is not False:
        return HttpResult(202, b"ignored\n", "ignored:draft")
    return _admit_to_queue(
        decision,
        config,
        board,
        worker=worker,
        classifier=classifier,
        telemetry=telemetry,
        read_started=read_started,
        requested_reviewer=decision.cleanup,
    )


def _repo_admission(
    reader: AdmissionReader | None,
    repo: str,
    branch: str,
    fields: dict[str, str | int],
    telemetry: Telemetry | None,
) -> RepoAdmission:
    """The reviewed repo's own narrowing, read from the ``REVIEW.md`` on
    the repository's **default branch** -- the branch that changes only
    through reviewed merges, never the PR head and never the PR's own
    base branch, both of which a same-repo PR's author controls
    (round-1 review of #756, Major 1). An empty ``branch`` is recovered
    by the reader's own read-only lookup. ``fields`` names the delivery
    on the telemetry record, with or without the head SHA the comment
    trigger's caller does not have yet.

    The read runs under the handler's shared read budget, in a helper
    thread, the way the head-change classification does. A read that
    fails, a file over the read bound, or an unusable line falls back
    to the default -- which narrows nothing, so the operator's envelope
    stands and nothing is widened -- and the gap is on the telemetry.
    No file at all is the ordinary unconfigured repo: the default
    stands, silently. A reader the deployment cannot build -- no App
    credentials -- stands on the default the same way."""
    if reader is None:
        return NO_NARROWING
    started = telemetry.elapsed() if telemetry is not None else 0.0
    read = _bounded_read(
        reader,
        repo,
        branch,
        budget_s=_read_budget(),
        what="admission read",
    )
    if read.result is None:
        if read.gap:
            _record(
                telemetry,
                "repo admission",
                fields,
                start_s=started,
                error=read.gap,
                timed_out=read.timed_out,
            )
        return replace(NO_NARROWING, unread=read.may_pass)
    raw = read.result
    admission = parse_repo_admission(raw.decode("utf-8", errors="replace"))
    if admission.notes:
        _record(
            telemetry,
            "repo admission",
            fields,
            start_s=started,
            error="; ".join(admission.notes),
        )
    return admission


def _bot_logins(config: ServiceConfig) -> frozenset[str]:
    """The identities the self-loop guard blocks on every
    requester-driven trigger: the service's own bot login derived from
    the App slug, and every configured decoy login -- the bot must
    never be the door it answers, and a decoy asking for a review of
    the PR it stands on is the loop again. The block stands even when a
    repo's policy names the login. Every login here is lowercased like
    every login the guard compares against: the guard compares
    ``requester.lower()``, so a mixed-case slug or setting must not
    disable it."""
    blocked = set(config.request_logins)
    if config.app_slug:
        blocked.add(f"{config.app_slug}[bot]")
    return frozenset(login.lower() for login in blocked)


def _budget_left(read_started: float | None) -> float:
    """What is left of the handler's shared read budget: the full budget
    when no read has run yet, else the budget minus what the reads so
    far spent. A caller that has none left gets zero, and its read is
    given up on immediately."""
    if read_started is None:
        return _read_budget()
    return max(_read_budget() - (_monotonic() - read_started), 0.0)


def _requester_gate(
    config: ServiceConfig,
    payload: Mapping[str, Any],
    repo: str,
    requester: str,
    fields: dict[str, str | int],
    admission: RepoAdmission,
    *,
    permission_reader: PermissionReader | None,
    telemetry: Telemetry | None,
    read_started: float,
) -> Ignored | None:
    """Who may ask (#1052): the requester against the repo's policy, the
    one gate every requester-driven trigger passes. The caller has read
    the policy's source -- the default-branch ``REVIEW.md`` the payload
    names -- and hands the parsed ``admission`` in, so the comment and
    native triggers share the read as they share the decision.

    The policy is read from the **default branch** -- the branch that
    changes only through reviewed merges, never the PR head or the PR's
    own base branch, either of which the requester could control. A read
    that failed or named no file stands on the default policy, which is
    today's behavior, and the gap is on the telemetry only. The
    collaborator-permission lookup runs only when the parsed policy
    carries a ``permission:`` entry -- one read, not one per entry --
    and only after the payload's own facts have not already admitted
    the requester; a lookup that fails, times out or is refused counts
    as "doesn't match". A denial is the fixed ``commenter`` reason, with
    the gap that caused it recorded and nothing posted to GitHub. One that
    rests on a read that failed for now has that read's own reason, which
    the intake tries again (`retryable`)."""
    started = telemetry.elapsed() if telemetry is not None else 0.0
    policy = requester_policy(admission, config.review_command_login)
    facts = _requester_facts(payload)
    if requester_allowed(policy, requester, facts):
        # The payload's own facts already admit the requester -- an
        # ``owner`` match on a user-owned repo, a named ``user:`` entry
        # -- so no lookup runs: the gate costs no read for a requester
        # the policy decides without one.
        return None
    # A policy that could not be read may name the requester.
    denied = Ignored(ADMISSION_READ_REASON if admission.unread else "commenter")
    if not policy.permissions:
        return denied
    if permission_reader is None:
        gap = (
            "no collaborator-permission reader is configured; the App"
            " credentials are absent or malformed, so the requester's"
            " repo role cannot be looked up"
        )
        _record(
            telemetry,
            "review skipped",
            {**fields, "reason": "commenter"},
            start_s=started,
            error=gap,
        )
        return Ignored("commenter")
    read = _bounded_read(
        permission_reader,
        repo,
        requester,
        budget_s=_budget_left(read_started),
        what="collaborator permission read",
    )
    if read.gap:
        if read.may_pass:
            denied = Ignored(PERMISSION_READ_REASON)
        _record(
            telemetry,
            "review skipped",
            {**fields, "reason": denied.reason},
            start_s=started,
            error=read.gap,
            timed_out=read.timed_out,
        )
        return denied
    facts = replace(facts, permission=read.result)
    if not requester_allowed(policy, requester, facts):
        return Ignored("commenter")
    return None


def _requester_facts(payload: Mapping[str, Any]) -> RequesterFacts:
    """The payload's own facts about the repository's owner, the
    ``owner`` entry's user-repo side. An owner the payload does not name,
    or names with no ``User`` type, matches nothing: the org side needs
    the Members: read lookup the App does not hold yet, and a payload
    that omits the type cannot prove a user-owned repo."""
    repository = payload.get("repository")
    owner = repository.get("owner") if isinstance(repository, Mapping) else None
    login = owner.get("login") if isinstance(owner, Mapping) else None
    owner_type = owner.get("type") if isinstance(owner, Mapping) else None
    return RequesterFacts(
        repo_owner_login=login if isinstance(login, str) else "",
        repo_owner_is_user=isinstance(owner_type, str) and owner_type == "User",
    )


PushClassifier = Callable[[PrEvent, PrEvent], PushClass]


def _delivery_installation(payload: Mapping[str, Any]) -> str:
    """The delivery's App installation id, the key the per-installation
    daily cap is looked up by (config slice S9/S10), or the empty string
    when the payload's shape does not carry one. The id is read from the
    payload when GitHub sent it and never guessed; the cap's value is
    the store's record."""
    installation = payload.get("installation")
    ident = installation.get("id") if isinstance(installation, dict) else None
    if isinstance(ident, int) and not isinstance(ident, bool) and ident > 0:
        return str(ident)
    return ""


# The `X-GitHub-Event` value of every App installation event. The header
# names only the event: GitHub's documentation writes an uninstall as
# `installation.deleted`, but the `deleted` arrives as the body's `action`.
INSTALLATION_EVENT = "installation"


def _installation_delivery(
    body: bytes,
    installations: InstallationStore | None,
    telemetry: Telemetry | None,
) -> HttpResult:
    """The `installation` event's parse and dispatch: an unparseable body
    is acknowledged and ignored, like any other, and only the `deleted`
    action deletes anything. Every other one (`created`, `suspend`,
    `unsuspend`, `new_permissions_accepted`) is an installation that is
    still there."""
    payload = parse_delivery(body)
    if payload is None:
        return HttpResult(202, b"ignored\n", "ignored:body")
    if payload.get("action") != "deleted":
        return HttpResult(202, b"ignored\n", "ignored:action")
    return _installation_deleted(payload, installations, telemetry)


def _installation_deleted(
    payload: Mapping[str, Any],
    installations: InstallationStore | None,
    telemetry: Telemetry | None,
) -> HttpResult:
    """The uninstall webhook, `installation` with the action `deleted`
    (config slice S10, D81 §7 decision 8): the installation's stored state -- credentials, daily
    cap and consent -- is deleted now, and the retention sweep
    (`ATLAS_INSTALLATION_RETENTION_DAYS`) catches a delivery this
    handler never saw.

    A delivery whose payload does not identify an installation is
    acknowledged and ignored, with the gap recorded: nothing can be
    deleted for an installation the delivery does not name. A store the
    service cannot read right now is answered **500**, not 202, with the
    store's failure named on the telemetry. GitHub does not send a failed
    delivery again by itself (D1223). With the intake inbox on, the 500 is
    the inbox entry's outcome and the intake thread retries it for about
    34 minutes (`service_inbox.RETRY_DELAYS_S`); with it off, GitHub
    records the failed delivery and the next redelivery pass asks
    for it again."""
    ident = _delivery_installation(payload)
    if not ident:
        _record(
            telemetry,
            "installation deleted",
            {"reason": "no-installation-id"},
            error=(
                "the delivery names no installation id; nothing could be "
                "deleted, and the retention sweep is what will catch the "
                "record"
            ),
        )
        return HttpResult(202, b"ignored\n", "ignored:shape")
    if installations is None or (
        not installations.configured and not installations.broken_reason
    ):
        # The unconfigured store never stored anything: the deletion is
        # already true.
        _record(telemetry, "installation deleted", {"installation": ident})
        return HttpResult(200, b"ok\n", "deleted:none-stored")
    try:
        installations.delete(ident)
    except InstallationStoreError as exc:
        _record(
            telemetry,
            "installation deleted",
            {"installation": ident},
            error=str(exc),
        )
        return HttpResult(500, b"store unavailable\n", "store unavailable")
    _record(telemetry, "installation deleted", {"installation": ident})
    return HttpResult(200, b"ok\n", "deleted")


def _admit_to_queue(
    decision: Admitted,
    config: ServiceConfig,
    board: Board,
    *,
    worker: Worker | None,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    read_started: float | None = None,
    requested_reviewer: str = "",
    request_id: int = 0,
) -> HttpResult:
    """Queue an admitted delivery, deciding keep-or-cancel first (#702).

    Under the `keep` policy a delivery that would supersede a running or
    posting review is decided instead: `classify_delivery` fetches the
    range between the two heads, the review's own progress is read back
    from its events file, and `decide` keeps or cancels. The decision is
    recorded as telemetry either way. Under the `cancel` policy the
    supersede is decided by the queue alone, exactly as before this
    policy existed. `read_started` is when the handler began its GitHub
    reads; the classification gets what is left of the one shared read
    budget after the admission read (round-1 review of #756, Minor 2).
    `requested_reviewer` is the pending review-request identity a native
    trigger named (#1052), recorded on the job for the post's cleanup;
    a head kept as a pending follow-up does not carry it -- the follow-up
    is the keep policy's own review, not the requested one.
    `request_id` is the id of the `/atlas review` comment behind the
    delivery, 0 for any other: it lets the queue review an
    already-reviewed head again on that explicit request (#1112)."""
    settled: list[Job] = []
    candidate = (
        board.head_change_candidate(
            decision.event, at=decision.updated_at, request_id=request_id
        )
        if config.head_change_policy == POLICY_KEEP
        else None
    )
    if candidate is None:
        result = board.enqueue(
            decision.event,
            at=decision.updated_at,
            superseded=settled,
            requested_reviewer=requested_reviewer,
            request_id=request_id,
        )
    else:
        budget = (
            _read_budget() - (_monotonic() - read_started)
            if read_started is not None
            else _read_budget()
        )
        verdict = _head_change_decision(
            candidate, decision.event, config, classifier, telemetry, budget
        )
        if verdict.cancel:
            result = board.enqueue(
                decision.event,
                at=decision.updated_at,
                superseded=settled,
                requested_reviewer=requested_reviewer,
                request_id=request_id,
            )
        else:
            result = board.keep_head(
                decision.event,
                at=decision.updated_at,
                superseded=settled,
                requested_reviewer=requested_reviewer,
                request_id=request_id,
            )
    if worker is not None:
        for job in settled:
            worker._stored_supersede(job, JobState.SUPERSEDED)
    if result is Enqueue.DUPLICATE and requested_reviewer and worker is not None:
        # The duplicate path drops nothing (#1052): the identity rides to
        # the active job, whose own post will clean the pin up, or -- a
        # settled head -- straight to the remover, which fires only for
        # a head whose review the poster has recorded as posted. A STALE
        # result is left alone deliberately: the head was superseded, a
        # newer head owns this pull request's review queue, and the pin
        # is the newer head's question.
        worker.attach_or_remove_request(decision.event, requested_reviewer)
    if result is Enqueue.FULL:
        return HttpResult(503, b"full\n", "full")
    return HttpResult(202, f"{result.value}\n".encode(), result.value)


def _head_change_decision(
    candidate: Job,
    new_event: PrEvent,
    config: ServiceConfig,
    classifier: PushClassifier | None,
    telemetry: Telemetry | None,
    budget_s: float | None = None,
) -> Decision:
    """The keep-or-cancel decision for one mid-review push, and its
    telemetry record. A classification failure keeps the review and
    records the gap; the progress read can only contribute nothing.
    ``budget_s`` is what is left of the handler's shared read budget;
    None means the caller did not bound it and the full budget stands."""
    budget = _read_budget() if budget_s is None else budget_s
    posting = candidate.state is JobState.POSTING
    push: PushClass | None = None
    gap = ""
    timed_out = False
    started = telemetry.elapsed() if telemetry is not None else 0.0
    if not posting and classifier is not None:
        if budget <= 0:
            # The admission read spent the handler's shared read budget;
            # the classification gets none. The keep verdict is the
            # owner's default, and the spent budget is the named gap, so
            # a deployment whose reads are slow is visible rather than
            # silently keep-everything.
            gap = "the handler's read budget was spent on the admission read"
        else:
            push, gap, timed_out = _call_bounded(
                classifier,
                candidate.event,
                new_event,
                budget_s=budget,
                what="classification",
            )
            if not isinstance(push, PushClass):
                # The guard the pre-generalization helper carried
                # (round-1 review of #756, Nit 5): a misbehaving
                # classifier's answer is unclassifiable, not a verdict.
                push = None
    elif not posting:
        # No classifier on this deployment -- the App credentials are
        # absent or unusable -- so the push could not be classified and
        # the cancel branch cannot fire. That is the owner's default
        # direction, but it is a gap, not a normal decision: the event
        # carries it with an error status, so a deployment that lost its
        # credentials is visible in the telemetry instead of silently
        # keep-everything (round-1 review of #747, F3).
        gap = (
            "no head-change classifier is configured; the push could not be classified"
        )
    progress = (
        None
        if posting
        else read_progress(*_progress_paths(config.state_dir, candidate.event))
    )
    if not posting and candidate.state is JobState.POSTING:
        # The snapshot was taken before the <=8s classification window;
        # the review crossed into posting during it. Re-read rather than
        # decide on the stale snapshot, so the recorded verdict and the
        # action the caller takes agree (round-3 review of #747, R3-F5).
        posting = True
    verdict = decide(push, progress, config.cancel_fraction, posting=posting)
    _record(
        telemetry,
        "head change",
        _decision_fields(candidate, new_event, push, verdict),
        start_s=started,
        error=gap,
        timed_out=timed_out,
    )
    return verdict


def _decision_fields(
    candidate: Job,
    new_event: PrEvent,
    push: PushClass | None,
    verdict: Decision,
) -> dict[str, str | int]:
    fields: dict[str, str | int] = {
        **_fields(new_event),
        "from": candidate.event.head_sha[:12],
    }
    if push is not None:
        fields["kind"] = push.kind.value
    fields.update(
        {
            "decision": DECISION_CANCEL if verdict.cancel else DECISION_KEEP,
            "reason": verdict.reason,
            "lens_fraction": f"{verdict.lens_fraction:.2f}",
            "spend_fraction": f"{verdict.spend_fraction:.2f}",
        }
    )
    return fields


# The findings a refused post logs when no fallback channel took them: the
# service log is then their only record, so they are kept, but capped so
# one review cannot crowd the rotating log.
_LOGGED_FINDINGS_CHARS = 16 * 1024


def _logged_findings(report: ReviewReport) -> str:
    """The report's findings as one log field, cut at a line boundary
    under `_LOGGED_FINDINGS_CHARS` with the count of what was cut. The
    telemetry's scrubber runs over it like every other field."""
    kept: list[str] = []
    used = 0
    for line in report.findings:
        if used + len(line) + 1 > _LOGGED_FINDINGS_CHARS:
            break
        kept.append(line)
        used += len(line) + 1
    cut = len(report.findings) - len(kept)
    if cut:
        kept.append(f"... {cut} more finding(s) cut from this log line")
    return "\n".join(kept)


def _record(
    telemetry: Telemetry | None,
    step: str,
    fields: dict[str, str | int],
    *,
    start_s: float | None = None,
    error: str = "",
    timed_out: bool = False,
) -> None:
    if telemetry is None:
        return
    try:
        if timed_out:
            fields = {**fields, "timed_out": "1"}
        telemetry.record(
            "service",
            step,
            fields,
            status=ERROR if error else OK,
            start_s=start_s,
            error=error,
        )
    except Exception:  # noqa: BLE001, S110 -- the log itself failed; the decision stands
        pass


def _progress_paths(state_root: Path, running: PrEvent) -> tuple[Path, ...]:
    run = run_dir(state_root, running)
    events = run / "events.jsonl"
    return (events.with_name(events.name + ".1"), events)


def _backfill_crashed_spend(
    spend: DailySpend | None,
    state_root: Path,
    event: PrEvent,
    telemetry: Telemetry | None,
    *,
    maybe_booked: bool = False,
) -> bool:
    """Backfill a head's crashed attempts onto the day's ledger: the last
    one, and before it each one whose bill the ledger did not take when the
    next was claimed (`set_aside_unbooked`). ``maybe_booked`` says the last
    attempt may have settled in the ordinary way, so a record that is
    already there, or no figure, is no news. False when a figure is there
    and the ledger did not take it.

    No run directory at all is the ordinary first run of a head -- or a
    pending head that was re-queued without ever having run -- and is
    silent."""
    if spend is None or not run_dir(state_root, event).is_dir():
        return True
    paths = _progress_paths(state_root, event)
    booked = [
        _backfill_attempt(spend, kept, event, telemetry, maybe_booked=True)
        for kept in unbooked_attempts(paths[-1])
    ]
    booked.append(
        _backfill_attempt(spend, paths, event, telemetry, maybe_booked=maybe_booked)
    )
    return all(booked)


def _backfill_attempt(
    spend: DailySpend,
    paths: tuple[Path, ...],
    event: PrEvent,
    telemetry: Telemetry | None,
    *,
    maybe_booked: bool,
) -> bool:
    """Backfill the last attempt in one pair of events files (r1 review of
    #773, M1), with `_backfill_crashed_spend`'s ``maybe_booked`` and answer.

    A review whose process died before the worker could settle it never
    reached the settle-time spend recording, so its committed spend --
    the child's own token-counts-times-price-table accounting, from the
    progress records the crash left in the run directory -- is appended
    before the retry appends over it, exactly once. The events file is
    append-only across a head's attempts, so the figure is scoped to the
    crashed attempt's own span (`head_change.last_run_progress`: the
    run-start line plus that run's progress records): a retry that
    appended its startup events and died before its first progress
    record has no figure of its own, and the previous attempt's stale
    tail is not re-counted (r2 review of #773, M-R2-1).

    A directory left behind with no figure of the crashed
    attempt's own records nothing, and the gap is named on the
    telemetry, where the unrecorded possibility stays visible -- the
    overshoot bound carries it the way it carries the race. An
    over-count, were one ever to land, fails safe: it makes the bounds
    refuse earlier, never later. A recovery that crosses the UTC
    boundary backfills into the recovery day's ledger -- the day the
    retry is admitted under -- which is the same safe direction."""
    evidence = last_run_progress(*paths)
    fields: dict[str, str | int] = dict(_fields(event))
    if evidence is None:
        if maybe_booked:
            return True
        _record(
            telemetry,
            "crashed spend",
            fields,
            error=(
                "the crashed attempt's run directory holds no progress "
                "figure of its own; its spend, if any, is unrecorded "
                "(the overshoot bound carries it)"
            ),
        )
        return True
    progress, key = evidence
    fields.update(
        {
            "calls": progress.calls,
            "committed_usd": str(progress.committed_usd),
            "billed_usd": str(progress.billed_usd),
            "settled_usd": str(progress.settled_usd),
            "held_usd": str(progress.held_usd),
            "measured": "backfilled",
        }
    )
    source_name = progress.source
    note = ""
    try:
        appended, gap = spend.record_once(
            event.repo,
            progress.billed_usd,
            progress.calls,
            key,
            source=source_name,
        )
    except SourceNameError:
        try:
            appended, gap = spend.record_once(
                event.repo, progress.billed_usd, progress.calls, key, source=""
            )
        except OSError as exc:
            _record(
                telemetry,
                "crashed spend",
                fields,
                error=f"{type(exc).__name__}: {exc}",
            )
            return False
        note = (
            f"funding source {source_name!r} is not a source name; "
            "the bill was recorded without it"
        )
    except OSError as exc:
        _record(
            telemetry,
            "crashed spend",
            fields,
            error=f"{type(exc).__name__}: {exc}",
        )
        return False
    if gap:
        fields["measured"] = "unknown"
        _record(telemetry, "crashed spend", fields, error=gap)
        return False
    if not appended:
        if maybe_booked:
            return True
        fields["measured"] = "already recorded"
    _record(telemetry, "crashed spend", fields, error=note)
    return True


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = {key.lower(): value for key, value in headers.items()}
    return lowered.get(name.lower())


def _key_refusal_report(cause: str) -> ReviewReport:
    """The posted review when a key refusal is the whole outcome (D92)."""
    return ReviewReport(
        (),
        (),
        "",
        (),
        (),
        (),
        "",
        review_error=cause,
        coverage_complete=False,
    )


def _posted_phase(report: ReviewReport) -> str:
    """The check-run phase a posted review closes with, read off the
    draft's own status line -- the review's observable output, not its
    internals (the 2026-12-09 live review): no lens in `lenses_run`
    means nothing judged the code (`no-lens`); a coverage flag that says
    False means the review posted with files unread (`incomplete`); a
    draft that does not say (`None`, a pre-#702 draft) or says True is
    the completed review it always was."""
    if not report.lenses_run:
        return service_status.NO_LENS
    if report.coverage_complete is False:
        return service_status.INCOMPLETE
    return service_status.COMPLETED


# Times the service may die mid-review on one head before it stops paying to
# run it again (the replay cap).
MAX_REVIEW_INTERRUPTIONS = 3


class _StoppedUnsaved(Exception):
    """The service is stopping and a job's change could not be saved."""


class Worker:
    """Claims queued jobs and runs them. A publisher, when set, is called
    only after a review that was not superseded and did not fail."""

    def __init__(
        self,
        board: Board,
        runner: Runner,
        telemetry: Telemetry,
        publisher: Publisher | None = None,
        concurrency: int = 1,
        state_root: Path | None = None,
        now: Callable[[], float] | None = None,
        spend: DailySpend | None = None,
        installation: str = "",
        *,
        funding: FundingSelector | None = None,
        tenant_active: Callable[[], bool] | None = None,
        status: service_status.StatusSink | None = None,
        request_cleaner: Callable[[PrEvent, str], bool] | None = None,
        post_fallback: PostFallback | None = None,
    ) -> None:
        self._board = board
        self._runner = runner
        self._telemetry = telemetry
        self._publisher = publisher
        self._concurrency = concurrency
        self._state_root = state_root or Path(".atlas-reviewer-state")
        self._now = now or time.time
        self._random = random.random
        self._stop = threading.Event()
        # Set by `drain`: no new review or post is claimed, while the one
        # already running is left to finish (#1142).
        self._draining = threading.Event()
        self._threads: list[threading.Thread] = []
        # The per-tenant daily bounds (config slice S9, D81): the
        # preflight re-check runs here, inside the worker, because a
        # delivery can sit queued while the day's total is spent; the
        # spend recording rides the settle-time cost event. The
        # installation id is the configured one -- at preflight the
        # payload is long gone; admission resolves it from the payload
        # when GitHub sent it.
        self._spend = spend
        self._installation = installation
        # The operator's funding list (D94). None is today's single key:
        # the worker does not probe and does not name a source. A tenant
        # run never consults the list.
        self._funding = funding
        self._tenant_active = tenant_active or (lambda: False)
        # The D92 cause recorded for a head that advanced off a refused
        # source. Keyed by repository, pull request, and head, and
        # cleared when that job settles. Another head does not read it.
        self._head_causes: dict[tuple[str, int, str], str] = {}
        # The status layer (issue #910): the publisher that says on the
        # pull request that a review was admitted, refused, failed,
        # superseded or completed. None -- the tests' direct
        # constructions, and a deployment without the App credentials --
        # publishes no status, exactly as it posts no review.
        self._status = status
        # The pending-request cleanup (issue #1052): the poster's own
        # removal of the reviewer request a native trigger left pending,
        # run best-effort after a successful post. None -- the tests'
        # direct constructions, and a deployment that publishes nothing
        # -- removes nothing.
        self._request_cleaner = request_cleaner
        # Where a review goes when the App may not post it: the poster's
        # check-run and commit-status channels. None -- the tests'
        # direct constructions -- keeps the review in the service log
        # only.
        self._post_fallback = post_fallback

    def _status_update(
        self,
        event: PrEvent,
        phase: str,
        reason: str = "",
        *,
        covered_by_post: bool = False,
    ) -> None:
        """One status publish attempt. The status is advisory end to end:
        a publish failure or a raise here is a telemetry event recorded
        through `_record`'s own isolation -- the log's failure is never a
        review failure, a blocked review, or a dead worker."""
        if self._status is None:
            return
        try:
            error = self._status.publish(
                event, phase, reason, covered_by_post=covered_by_post
            )
        except Exception as exc:  # noqa: BLE001 -- the status must never fail a review
            error = f"{type(exc).__name__}: {exc}"
        fields: dict[str, str | int] = {**_fields(event), "phase": phase}
        if reason:
            fields["reason"] = reason
        if error:
            _record(self._telemetry, "review status not posted", fields, error=error)
            return
        _record(self._telemetry, "review status", fields)

    def healthy(self) -> bool:
        """False once a worker thread has died. ``/health`` then fails
        so a dead worker is not hidden behind a 200."""
        return bool(self._threads) and all(
            thread.is_alive() for thread in self._threads
        )

    def start(self) -> None:
        superseded = self._clear_left_runs()
        for index in range(self._concurrency):
            thread = threading.Thread(
                target=self._loop,
                args=(superseded if index == 0 else (),),
                name=f"atlas-review-{index}",
            )
            thread.start()
            self._threads.append(thread)

    def _clear_left_runs(self) -> tuple[Job, ...]:
        """Clear the run directories of ended jobs that a dead process left
        behind (#1467), before any worker can use one again: a review that
        was superseded and had not stopped yet, or one that died between
        its settle and the removal. No worker sees such a job again, and
        its directory holds the only record of what it spent and of a
        runner it could not delete.

        A service that posts nothing keeps a finished review's directory
        on purpose (`_publish`). Returns the superseded jobs, whose pull
        requests still have to be told."""
        superseded = []
        for job in self._board.ended():
            if job.state is JobState.DONE and self._publisher is None:
                continue
            if not run_dir(self._state_root, job.event).is_dir():
                continue
            self._drop_run_dir(job)
            if job.state is JobState.SUPERSEDED:
                superseded.append(job)
        return tuple(superseded)

    def stop(self, timeout: float = CLEANUP_WAIT_S) -> None:
        """Cancel an in-flight review so its child can delete the Sprite,
        then wait for the workers. ``timeout`` is per worker thread, and
        the default is the child's Sprite cleanup wait."""
        self._stop.set()
        self._board.cancel_active()
        self._board.wake()
        for thread in self._threads:
            thread.join(timeout=timeout)

    @property
    def draining(self) -> bool:
        return self._draining.is_set()

    def in_flight(self) -> int:
        """How many jobs are running or posting now."""
        return sum(1 for _sha, state in self._board.states() if state in _IN_FLIGHT)

    def drain(
        self,
        budget_s: float = SHUTDOWN_DRAIN_S,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> bool:
        """Stop claiming work and wait for the jobs in flight (#1142).

        A review or post already running is left to finish, for up to
        ``budget_s`` seconds. Queued and post-pending jobs stay on the
        volume for the next boot. True when nothing was left in flight;
        False when the budget ran out first, and the caller's ``stop``
        then cancels what is still running. The workers stay alive, so
        ``/health`` keeps answering 200 through the drain."""
        self._draining.set()
        self._board.wake()
        deadline = clock() + budget_s
        while self.in_flight():
            remaining = deadline - clock()
            if remaining <= 0:
                return False
            self._stop.wait(min(_POLL_S, remaining))
        return True

    def run_one(self) -> bool:
        if self._stop.is_set() or self._draining.is_set():
            return False
        self._recover()
        job = self._board.claim()
        if job is None:
            return False
        # A drain that began while this claim was being made puts the job
        # back, the same as a stop: it has not started, so nothing is lost.
        if self._stop.is_set() or self._draining.is_set():
            self._release_stopped(job, _fields(job.event))
            return False
        try:
            if job.interruptions >= MAX_REVIEW_INTERRUPTIONS:
                self._give_up_crashing(job)
            else:
                self._execute(job)
        except _StoppedUnsaved as exc:
            self._left_unsaved(job, exc)
        except Exception as exc:  # noqa: BLE001 -- one job must not kill the worker
            self._fail_closed(job, exc)
        return True

    def _give_up_crashing(self, job: Job) -> None:
        """A head the service died on `MAX_REVIEW_INTERRUPTIONS` times is
        not run a fourth time: each run is paid for. It ends FAILED with the
        `crash-loop` reason on the pull request, and `/atlas review` starts
        it again (a new request is a new job)."""
        # The last crashed run's spend is booked first: the settle drops
        # the run directory that records it, and no later claim will read it.
        if self._spend is not None:
            _backfill_crashed_spend(
                self._spend, self._state_root, job.event, self._telemetry
            )
        committed = self._settle(job, JobState.FAILED)
        if committed is JobState.SUPERSEDED:
            self._note(job, committed, _fields(job.event))
            return
        self._telemetry.record(
            "service",
            "review not rerun after repeated crashes",
            {**_fields(job.event), "interruptions": job.interruptions},
            status=ERROR,
        )
        self._status_update(job.event, service_status.FAILED, service_status.CRASH_LOOP)

    def _loop(self, superseded: Sequence[Job] = ()) -> None:
        for job in superseded:
            # A log that can't be written must not end the worker.
            with contextlib.suppress(Exception):
                self._note(job, JobState.SUPERSEDED, _fields(job.event))
        while not self._stop.is_set():
            if self._draining.is_set():
                # Nothing is claimed while draining, so the wait below
                # would return at once for a queued job and spin.
                self._stop.wait(_POLL_S)
                continue
            try:
                self._board.wait_for_work(
                    _POLL_S,
                    self._stop,
                    self._now(),
                    posts=self._publisher is not None,
                )
                if self._stop.is_set():
                    return
                # The due posts first (#1471): each delivers a review that
                # is already paid for, and a review takes tens of minutes.
                while self._retry_post():
                    pass
                if self._stop.is_set():
                    return
                self.run_one()
                self._board.retry_save()
            except Exception as exc:  # noqa: BLE001 -- the thread has to outlive one failure
                event = getattr(exc, "event", None)
                try:
                    self._telemetry.record(
                        "service",
                        "worker error",
                        _fields(event) if event is not None else {},
                        status=ERROR,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                except Exception:  # noqa: BLE001, S110 -- the log itself failed
                    pass

    def _retry_post(self) -> bool:
        """Try one due post. False when none is due; one that fails again
        is due later."""
        if self._publisher is None:
            return False
        if self._stop.is_set() or self._draining.is_set():
            return False
        job = self._board.claim_post(self._now(), stop=self._stop)
        if job is None:
            return False
        try:
            self._publish_saved(job)
        except _StoppedUnsaved as exc:
            self._left_unsaved(job, exc)
        except Exception as exc:  # noqa: BLE001 -- a post retry must not kill the worker
            self._fail_closed(job, exc)
        return True

    def _recover(self) -> None:
        """Queue a pending head whose pull request has no active job
        (round-1 review of #747, F7): the crash window inside a review's
        ``settle`` -- the one lock and save that stores the review's
        terminal state and installs its follow-up together -- a failed
        settle save, and a full queue at settle time can all strand one,
        and a redelivery of that
        head is answered duplicate, so without the recovery it is never
        reviewed. Runs on every worker pass; it installs only when there
        is something to install. Before each head is re-queued, the
        crashed attempt's own committed spend is backfilled onto the
        day's ledger once (r1 review of #773, M1) -- a pending head that
        never ran has no run directory and is passed over silently; the
        pre-runner pass in `_execute` covers the head a plain crash left
        running, which the queue's own reload re-queues without ever
        reaching this loop."""
        try:
            for event in self._board.recover_pending():
                _backfill_crashed_spend(
                    self._spend, self._state_root, event, self._telemetry
                )
                self._telemetry.record("service", "follow-up queued", _fields(event))
        except Exception as exc:  # noqa: BLE001 -- recovery must not kill the worker
            self._telemetry.record(
                "service",
                "worker error",
                {},
                status=ERROR,
                error=f"pending-head recovery failed: {type(exc).__name__}: {exc}",
            )

    def _saved[T](self, job: Job, transition: Callable[[], T]) -> T:
        """The Board's ``transition`` of a claimed job, tried until its save
        works (issue #1472).

        A failed save says nothing about the review: the Board has rolled
        the change back, so the job, its run directory and the state it was
        headed for all stand (a job that a newer head replaced meanwhile
        settles as superseded, its directory gone). The worker waits here rather than going on:
        with the store down it could claim nothing else, and ``/health``
        reports the store meanwhile. A stop ends the wait after one last
        try, and the job then stays as it was, for the next boot."""
        failed = False
        while True:
            stopping = self._stop.is_set()
            try:
                result = transition()
            except (OSError, QueueError) as exc:
                if stopping:
                    raise _StoppedUnsaved(f"{type(exc).__name__}: {exc}") from exc
                if not failed:
                    _record(
                        self._telemetry,
                        "queue save failed, trying again",
                        _fields(job.event),
                        error=f"{type(exc).__name__}: {exc}",
                    )
                failed = True
                self._stop.wait(SAVE_BACKOFF_S)
                continue
            if failed:
                _record(self._telemetry, "queue save recovered", _fields(job.event))
            return result

    def _left_unsaved(self, job: Job, exc: _StoppedUnsaved) -> None:
        """The service stopped with a job's last change unsaved. The job
        and its run directory are left alone, except that a job a newer head
        replaced may have lost its directory: a restart queues a running
        job again, and posts a posting one from its draft, unless the
        review is already on the pull request."""
        _record(
            self._telemetry,
            "worker error",
            _fields(job.event),
            error=f"stopped with the queue unsaved: {exc}",
        )

    def _fail_closed(self, job: Job, exc: BaseException) -> None:
        """The job stays FAILED when the save works. A failed queue save is
        not what brought it here: `_saved` retries those. When the service
        stops before this save works, the in-memory state is left as it was
        so a restart can queue a ``running`` job again."""
        note = f"{type(exc).__name__}: {exc}"
        if job.state in {
            JobState.DONE,
            JobState.FAILED,
            JobState.SUPERSEDED,
            JobState.POST_PENDING,
        }:
            note += "; left the settled job alone"
            self._telemetry.record(
                "service",
                "worker error",
                _fields(job.event),
                status=ERROR,
                error=note,
            )
            return
        try:
            committed = self._settle(job, JobState.FAILED)
        except Exception as save_exc:  # noqa: BLE001 -- the thread still has to record why
            note += f"; queue save failed: {type(save_exc).__name__}"
        else:
            if committed is JobState.SUPERSEDED:
                self._note(job, committed, _fields(job.event))
            else:
                # A job the worker itself crashed on fails closed with the
                # internal-error class on the PR (issue #910).
                self._status_update(
                    job.event, service_status.FAILED, service_status.INTERNAL_ERROR
                )
        self._telemetry.record(
            "service",
            "worker error",
            _fields(job.event),
            status=ERROR,
            error=note,
        )

    def _head_cause(self, job: Job) -> str:
        """The D92 cause recorded for this head, or empty."""
        return self._head_causes.get(job.key(), "")

    def _forget_head_cause(self, job: Job) -> None:
        self._head_causes.pop(job.key(), None)

    def _begin_funding(
        self, job: Job
    ) -> tuple[ReviewRun | None, contextvars.Token[FundingChoice | None] | None]:
        """Select the source for this claim, or a run that replaces the child.

        No registry is today's single key: the child starts with whatever
        ``ATLAS_OPENROUTER_API_KEY`` the parent already holds. A tenant
        run does not select, and a store that cannot be read fails the
        review instead of falling through to an operator source. Every
        source refused posts the D92 error without a child. This head's
        recorded cause, when it has one, is the post, including when
        every source that matches the model is now unavailable. When at
        least one source matches the model, every source that matches
        is already unavailable, and this head has no recorded cause,
        the post is the selector's notice: ``no funding source is available: ``,
        then each source whose filter matches, as ``name: cause``,
        joined by ``; ``, in spend order. The cause is the recorded
        refusal, or ``unavailable`` when the mark stored none. A
        source the filter excludes is left out. That post is the
        selector's state. A
        probe that failed, a blank key, or a key over its ceiling does
        not mark the source unavailable, so that claim fails without a
        post: the next claim can try the source, and a post would say
        the sources are exhausted when they are not."""
        if self._funding is None:
            return None, None
        try:
            tenant = self._tenant_active()
        except InstallationStoreError as exc:
            return (
                ReviewRun(
                    False,
                    error=f"the tenant path refused: {exc}",
                    reason=service_status.TENANT_REFUSED,
                ),
                None,
            )
        if tenant:
            return None, None
        selection = self._funding.choose()
        if selection.choice is not None:
            return None, active_choice.set(selection.choice)
        # This head already advanced off a refused source. That cause
        # wins over the selector-wide notice, including when every
        # source that matches the model is now unavailable. Another
        # head's cause is not this.
        remembered = self._head_cause(job)
        if remembered:
            return ReviewRun(True, _key_refusal_report(remembered)), None
        notice = self._funding.unavailable_notice()
        if notice:
            return ReviewRun(True, _key_refusal_report(notice)), None
        # A probe that failed, a blank key, or a key over its ceiling
        # leaves the source eligible. Nothing is posted.
        return (
            ReviewRun(
                False,
                error=selection.error or "no funding source is available",
                reason=service_status.FUNDING_UNAVAILABLE,
            ),
            None,
        )

    def _advance_on_refusal(
        self, job: Job, report: ReviewReport, choice: FundingChoice | None
    ) -> bool:
        """Re-queue this head on the next source after a key refusal.

        True when this attempt was pinned to one source and another can
        still serve the model. The settled bill is recorded, that
        attempt's run directory is dropped so the next claim cannot
        read the same progress back onto the ledger, and nothing is
        posted. The D92 post is the attempt that finds no further
        source. A tenant run has no choice, so its refusal never advances
        onto an operator source. A review that failed for any other
        reason, including a 429, is not this. A crash between the cost
        record and the run-dir drop leaves the directory on disk with
        the bill already recorded. Recovery re-queues a running job, and
        the next claim's backfill can record that span again. Dropping
        the directory first would lose the bill, so the record stays
        first. The window is the same shape as a crash between the cost
        record and a normal settle."""
        if (
            choice is None
            or self._funding is None
            or report.review_error not in {KEY_OUT_OF_CREDIT, KEY_AUTH_REFUSED}
        ):
            return False
        if not self._funding.mark_refused(choice.name, report.review_error):
            return False
        # The first refusal this head advanced off. A later advance of
        # the same head does not replace it.
        self._head_causes.setdefault(job.key(), report.review_error)
        self._cost_event(job, report, source=choice.name)
        self._telemetry.record(
            "service",
            "refusal advance",
            {
                **_fields(job.event),
                "source": choice.name,
                "cause": report.review_error,
            },
        )
        self._drop_run_dir(job)
        self._stored_supersede(
            job, self._saved(job, lambda: self._board.release_claim(job))
        )
        return True

    def _budget_stops(self, job: Job, fields: dict[str, str | int]) -> bool:
        """True when the day's budget stops this claim before a review.

        The crash backfill runs first, so a crashed attempt's spend
        counts against the bounds the retry is admitted under. With no
        funding refusal behind the stop, nothing is posted. A head that
        already advanced off a refused source still posts the cause
        recorded for this head. Another head's cause is not posted."""
        if self._spend is None:
            return False
        if not _backfill_crashed_spend(
            self._spend, self._state_root, job.event, self._telemetry
        ):
            set_aside_unbooked(_progress_paths(self._state_root, job.event)[-1])
        refusal, gap = self._spend.refusal(job.event.repo, self._installation)
        if not refusal:
            return False
        self._telemetry.record(
            "service",
            "review skipped",
            {**fields, "reason": skip_reason(refusal)},
            status=ERROR,
            error=f"{refusal} ({gap})" if gap else refusal,
        )
        remembered = self._head_cause(job)
        if remembered:
            self._publish(job, _key_refusal_report(remembered))
            return True
        # The budget's own refusal is on the telemetry above; the pull
        # request learns it here (issue #910) -- after the settle, the
        # way every other path orders it, so a head the settle stores as
        # superseded is never also announced as budget-refused.
        committed = self._settle(job, JobState.FAILED)
        if committed is JobState.SUPERSEDED:
            self._note(job, committed, fields)
            return True
        reason = (
            service_status.LEDGER_UNREADABLE
            if refusal == LEDGER_UNREADABLE
            else service_status.BUDGET
        )
        self._status_update(job.event, service_status.REFUSED, reason)
        return True

    def _note_skipped_sources(self, fields: dict[str, str | int]) -> None:
        """One event naming the sources this claim will not probe."""
        if self._funding is None:
            return
        names = self._funding.unavailable_names()
        if not names:
            return
        self._telemetry.record(
            "service",
            "funding source skipped",
            {**fields, "sources": ",".join(names)},
        )

    def _relay_stderr(self, run: ReviewRun, fields: dict[str, str | int]) -> None:
        """A review that posts nothing, or finished with no lens run and
        posts as incomplete, names no cause; the child's stderr tail and its
        last events, scrubbed on the way in, do, and the run directory that
        holds them is dropped. Evidence, not a gate: a sink that
        cannot take the record must not cost the review its outcome."""
        try:
            if run.stderr_tail:
                self._telemetry.record(
                    "service",
                    "review stderr",
                    fields,
                    status=ERROR,
                    error=run.stderr_tail,
                )
            for entry in run.events_trail:
                self._telemetry.record(
                    "service",
                    REVIEW_EVENT_STEP,
                    {**fields, **{f"child_{k}": v for k, v in entry.items()}},
                )
        except Exception:  # noqa: BLE001, S110 -- the log itself failed; the decision stands
            pass

    def _execute(self, job: Job) -> None:
        fields = _fields(job.event)
        if self._budget_stops(job, fields):
            return
        # The dead attempt's bill is booked, or its records are set aside:
        # its progress is not this run's.
        mark_run_start(_progress_paths(self._state_root, job.event)[-1])
        self._telemetry.record(
            "service",
            "runner named",
            {**fields, "runner_prefix": event_runner_name(job.event)},
        )
        token: contextvars.Token[FundingChoice | None] | None = None
        choice: FundingChoice | None = None
        try:
            skipped, token = self._begin_funding(job)
            self._note_skipped_sources(fields)
            if token is not None:
                choice = active_choice.get()
            if skipped is None:
                # The acknowledgement goes out before the child runs, so a
                # refusal at the child's staging -- the exit-3 shape issue
                # #910 was found on -- lands on a PR that already shows the
                # review was admitted (issue #910). A funding refusal
                # replaces the child and is not an acknowledgement.
                self._status_update(job.event, service_status.STARTED)
                run = self._runner(job.event, job.cancel)
            else:
                run = skipped
        except Exception as exc:  # noqa: BLE001 -- a review bug must not post
            run = ReviewRun(
                False,
                error=f"{type(exc).__name__}: {exc}",
                reason=service_status.INTERNAL_ERROR,
            )
        finally:
            if token is not None:
                active_choice.reset(token)
        # The child's own Sprites failures, relayed into the service log
        # before anything else reads the outcome: a review that never
        # posted still leaves its failed Sprites calls on the service
        # JSONL and stderr, where the operator looks first. The error
        # text rides in the event's error, not its fields, and every
        # value is scrubbed again on the way in. The relay is evidence,
        # not a gate: a sink that cannot take the record must not cost
        # the finished review its settle, cost or outcome handling.
        try:
            for failure in run.sprites_failures:
                self._telemetry.record(
                    "service",
                    "sprites failure",
                    {
                        **fields,
                        **{k: v for k, v in failure.items() if k != "error"},
                    },
                    status=ERROR,
                    error=str(failure.get("error", "")),
                )
        except Exception:  # noqa: BLE001, S110 -- the log itself failed; the decision stands
            pass
        self._relay_stderr(run, fields)
        source_name = choice.name if choice is not None else ""
        superseded, cancelled = self._board.marks(job)
        if superseded:
            self._cost_event(job, None, source=source_name)
            self._note(job, self._settle(job, JobState.SUPERSEDED), fields)
            return
        if cancelled:
            # Stop is not a supersede. The same commit can be reviewed
            # again after the process starts. A newer head that landed
            # after the check above is SUPERSEDED, and that directory
            # still has to go.
            self._cost_event(job, None, source=source_name)
            self._release_stopped(job, fields)
            return
        if not run.ok or run.report is None:
            self._cost_event(job, None, source=source_name)
            committed = self._settle(job, JobState.FAILED)
            if committed is JobState.SUPERSEDED:
                self._note(job, committed, fields)
                return
            self._telemetry.record(
                "service",
                "review failed",
                fields,
                status=ERROR,
                error=run.error or "review failed",
            )
            # The pull request learns what stopped the review, as one
            # reason class from the fixed mapping -- never the child's
            # stderr text (issue #910).
            phase, reason = service_status.phase_for_error(
                run.error or "review failed", run.reason
            )
            self._status_update(job.event, phase, reason)
            return
        if self._advance_on_refusal(job, run.report, choice):
            return
        self._cost_event(job, run.report, source=source_name)
        self._lens_summary_events(job, run.report)
        if not self._board.still_current(job):
            self._note(job, self._settle(job, JobState.SUPERSEDED), fields)
            return
        self._publish(job, run.report)

    def _lens_summary_events(self, job: Job, report: ReviewReport) -> None:
        """One `lens summary` line per lens run of a finished review
        (D1105): the draft status line's records, logged before the run
        directory goes, so what each run did -- its turns, its nudges,
        the limit that stopped it, what was masked -- outlives the job
        whether or not a trace was exported. A log write that fails
        costs the line and nothing else: the finished review is still
        published."""
        for record in report.lens_summaries:
            fields: dict[str, str | int] = dict(_fields(job.event))
            fields.update(record)
            if report.trace_id:
                fields["trace_id"] = report.trace_id
            _record(self._telemetry, LENS_SUMMARY_STEP, fields)

    def _cost_event(
        self, job: Job, report: ReviewReport | None, *, source: str = ""
    ) -> None:
        """The review's cost, logged when it settles (#702's measure-first
        rule): a finished review's cost comes from its draft's cost lines;
        a cancelled or failed one's from the progress figure of its own
        last run, read before the run directory goes. A last run with no
        figure of its own records nothing, so an earlier run's records
        left in the directory are not billed again. A review whose cost
        is in neither is logged as unknown, so the gap between the
        decision records and the cost records stays visible."""
        fields: dict[str, str | int] = dict(_fields(job.event))
        cost = review_cost(report) if report is not None else None
        # The progress evidence's hash is the attempt's identity in the
        # ledger, and its figure is that span's own bill. The first
        # settlement and a later backfill of the same span both carry
        # the hash, so a drop that fails after the settlement does not
        # bill the span again. A failed attempt whose span has no figure
        # of its own records nothing: an earlier span left in the
        # directory is not this attempt's bill.
        evidence = last_run_progress(*_progress_paths(self._state_root, job.event))
        attempt_key = evidence[1] if evidence is not None else ""
        progress = None
        if cost is not None:
            billed = Decimal(cost[1])
            held = Decimal(cost[2])
            fields.update(
                {
                    "calls": cost[0],
                    "billed_usd": cost[1],
                    "held_usd": cost[2],
                    # Nothing is in flight on a finished draft, so the
                    # ceiling figure is the bill plus what is still held.
                    "committed_usd": str(billed + held),
                    "measured": "final",
                }
            )
        else:
            progress = evidence[0] if evidence is not None else None
            if progress is not None:
                fields.update(
                    {
                        "calls": progress.calls,
                        "committed_usd": str(progress.committed_usd),
                        "billed_usd": str(progress.billed_usd),
                        "settled_usd": str(progress.settled_usd),
                        "held_usd": str(progress.held_usd),
                        "measured": "partial",
                    }
                )
            else:
                fields["measured"] = "unknown"
        self._record_spend(job, cost, progress, fields, source, attempt_key)
        self._telemetry.record("service", "review cost", fields)

    def _record_spend(
        self,
        job: Job,
        cost: tuple[int, str, str] | None,
        progress: object,
        fields: dict[str, str | int],
        source: str = "",
        attempt_key: str = "",
    ) -> None:
        """Append the review's settled bill to the day's ledger (config
        slice S9, D81, D93). The figure is the review child's known bill
        -- reported token counts priced at the operator's price table,
        $0 for a non-200 answer, the reservation for a served response
        that could not be priced, never a tenant-reported dollar figure
        and never a reservation held because the request was written and
        never answered -- from the finished draft's cost line, or from
        the last progress record
        when the review did not finish; the final-over-partial precedence is
        `_cost_event`'s by construction, which reads the progress record
        only when the draft's cost line is absent, so this method never
        sees both figures for one review. A review with no figure in
        either records
        nothing: the amount is never guessed, and the gap the cost event
        carries is where the miss stays visible. A write failure is a
        named gap and leaves the total short rather than wrong, and
        `DailySpend.refusal` still counts the bill while this process
        runs. When the
        attempt has progress evidence, the bill is recorded once under
        that evidence's key. An unreadable ledger is not appended to:
        its total is unknown, the gap is logged as spend not recorded,
        and the day's budget already holds."""
        if self._spend is None:
            return
        if cost is not None:
            amount, calls = Decimal(cost[1]), cost[0]
            source_name = source
        elif isinstance(progress, Progress):
            amount, calls = progress.billed_usd, progress.calls
            source_name = source or progress.source
        else:
            return
        if attempt_key:
            try:
                _appended, gap = self._spend.record_once(
                    job.event.repo, amount, calls, attempt_key, source=source_name
                )
            except SourceNameError:
                self._telemetry.record(
                    "service",
                    "spend source dropped",
                    fields,
                    status=ERROR,
                    error=(
                        f"funding source {source_name!r} is not a source name; "
                        "the bill was recorded without it"
                    ),
                )
                try:
                    _appended, gap = self._spend.record_once(
                        job.event.repo, amount, calls, attempt_key, source=""
                    )
                except OSError as exc:
                    gap = f"{type(exc).__name__}: {exc}"
            except OSError as exc:
                gap = f"{type(exc).__name__}: {exc}"
            if gap:
                self._telemetry.record(
                    "service",
                    "spend not recorded",
                    fields,
                    status=ERROR,
                    error=gap,
                )
            return
        try:
            self._spend.record(job.event.repo, amount, calls, source=source_name)
        except SourceNameError:
            self._telemetry.record(
                "service",
                "spend source dropped",
                fields,
                status=ERROR,
                error=(
                    f"funding source {source_name!r} is not a source name; "
                    "the bill was recorded without it"
                ),
            )
            try:
                self._spend.record(job.event.repo, amount, calls, source="")
            except OSError as exc:
                self._telemetry.record(
                    "service",
                    "spend not recorded",
                    fields,
                    status=ERROR,
                    error=f"{type(exc).__name__}: {exc}",
                )
        except OSError as exc:
            self._telemetry.record(
                "service",
                "spend not recorded",
                fields,
                status=ERROR,
                error=f"{type(exc).__name__}: {exc}",
            )

    def _publish(self, job: Job, report: ReviewReport) -> None:
        fields = _fields(job.event)
        if not self._board.still_current(job):
            self._note(job, self._settle(job, JobState.SUPERSEDED), fields)
            return
        if self._publisher is None:
            # Keep the draft. This process publishes nothing, and the
            # draft is the record of the review. The child's stderr is
            # not: it can hold a secret the log scrubber would remove.
            committed, follow_up, _ = self._saved_settle(
                job, JobState.DONE, covered=report.coverage_complete is True
            )
            if committed is JobState.SUPERSEDED:
                self._telemetry.record("service", "review superseded", fields)
                return
            if follow_up is not None:
                self._telemetry.record(
                    "service", "follow-up queued", _fields(follow_up)
                )
            stderr = run_dir(self._state_root, job.event) / "stderr.txt"
            if stderr.is_file():
                try:
                    stderr.unlink()
                except OSError as exc:
                    self._telemetry.record(
                        "service",
                        "stderr not removed",
                        fields,
                        status=ERROR,
                        error=f"{type(exc).__name__}: {exc}",
                    )
            self._telemetry.record("service", "review finished", fields)
            return
        token = before_send.set(lambda: self._board.begin_post(job))
        try:
            self._send(job, report)
        finally:
            before_send.reset(token)

    def _send(self, job: Job, report: ReviewReport) -> None:
        assert self._publisher is not None
        fields = _fields(job.event)
        if not self._saved(job, lambda: self._board.begin_post(job)):
            self._stopped_or_superseded(job, fields)
            return
        # stop() can land after the claim moved the job to POSTING and
        # before this send. begin_post has already returned.
        if self._stop.is_set() or job.cancel.is_set():
            self._stopped_or_superseded(job, fields)
            return
        # A synthetic refusal has no child draft. Persist one before the
        # publisher runs, so a rate limit or a transient error retries
        # the same cause from disk. An existing child draft is left as
        # the child wrote it. A cause this service does not post is not
        # written.
        if report.review_error and known_review_error(report.review_error):
            try:
                self._save_refusal_draft(job, report.review_error)
            except OSError as exc:
                self._record_post_refusal(
                    job,
                    fields,
                    f"could not save the refusal draft: {type(exc).__name__}: {exc}",
                )
                return
        try:
            already = self._publisher(job.event, report)
        except PostNotCurrent:
            # begin_post refused. A stop keeps the draft. A moved head
            # is SUPERSEDED. Settling every refusal as SUPERSEDED deletes
            # a finished review that a restart should still post.
            self._stopped_or_superseded(job, fields)
            return
        except PostHookMissing as exc:
            self._record_post_refusal(job, fields, f"post hook missing: {exc}")
            return
        except PostPermissionRefused as exc:
            self._degrade_post(job, report, fields, str(exc))
            return
        except PostAuthError as exc:
            self._record_post_refusal(job, fields, f"post auth refused: {exc}")
            return
        except PostRejected as exc:
            self._record_post_refusal(job, fields, f"post rejected: {exc}")
            return
        except RateLimited as exc:
            self._defer_post(job, str(exc), retry_after=exc.retry_after)
            return
        except Exception as exc:  # noqa: BLE001 -- a post failure must not post again here
            self._defer_post(job, f"{type(exc).__name__}: {exc}")
            return
        # The pending request a native trigger left on the pull request
        # (#1052) is removed once the head's review is on it; the
        # removal's ordering and coordination live in
        # `_cleanup_request`, and it runs before the settle it belongs
        # to.
        self._cleanup_request(job, report, fields)
        committed = self._settle(
            job, JobState.DONE, covered=report.coverage_complete is True
        )
        if committed is JobState.SUPERSEDED:
            step = "review superseded"
        elif already:
            step = "review already posted"
        else:
            step = "review posted"
        self._telemetry.record("service", step, fields)
        # A settle that stored SUPERSEDED here means the post landed and a
        # newer head took over while it did: the review of this head did
        # finish and is on the pull request, so the status says completed
        # (or refused, for the error post's cause) -- the truthful
        # outcome. `_note`'s superseded notice is for reviews that did
        # not post; saying "did not finish" here would contradict the
        # review the conversation can see.
        if report.review_error:
            # The refused key's error post is on the pull request now, so
            # the conversation gains nothing; the check run still closes
            # neutral with the cause's class (issue #910).
            self._status_update(
                job.event,
                service_status.REFUSED,
                service_status.KEY_REFUSED,
                covered_by_post=True,
            )
        else:
            # Completion is tied to the posted review (issue #910), and
            # its honesty rides the draft's own status line (the
            # 2026-12-09 live review): a review whose every lens failed
            # to run is a `no-lens` check (failure -- the service ran
            # nothing that judged the code), an incomplete one is
            # `incomplete` (neutral -- partially judged), and only a
            # fully covered review concludes success.
            # The post module imports this one, so its helper is read
            # here, where the review is already posted.
            from atlas_reviewer.service_post import shared_skip_cause

            phase = _posted_phase(report)
            cause = (
                shared_skip_cause(report)[0]
                if phase != service_status.COMPLETED
                else ""
            )
            cause = self._incomplete_cause(job, report, phase, cause)
            self._status_update(job.event, phase, cause)

    def _incomplete_cause(
        self, job: Job, report: ReviewReport, phase: str, shared: str
    ) -> str:
        """The reason an incomplete review's status update carries (D1358),
        never empty: a shared lens skip cause when the lenses have one, else
        the status line's coverage gap, which reads as unrecorded -- and is
        logged -- when the line named none. Other phases keep `shared`."""
        if phase != service_status.INCOMPLETE:
            return shared
        cause = shared or report.coverage_gap or GAP_UNRECORDED
        if GAP_UNRECORDED in {cause, report.coverage_gap}:
            _record(
                self._telemetry,
                "incomplete review without a recorded reason",
                _fields(job.event),
            )
        return cause

    def _cleanup_request(
        self, job: Job, report: ReviewReport, fields: dict[str, str | int]
    ) -> None:
        """The pending request a native trigger left on the pull request
        (#1052) is removed once the head's review is on it: after this
        run's post, or when the retry finds the review already there. A
        refused review's error post is not the served review, so its
        request stays pending -- the pull request keeps showing the
        request was not answered. The removal runs before the settle it
        belongs to: a crash between the two leaves the job posting, and
        the already-posted retry heals it -- the reverse order would
        lose the identity to the trimmed job and leave the pin forever.
        The identity is the queue's own final read (`begin_cleanup`),
        taken under the queue lock together with the decision that the
        read is final, so an attach landing mid-send is honored here and
        an attach landing after it is refused into the remover, whose
        ledger gate matches the state this send left. A refused review
        takes the same final read (issue #1087): without it a
        re-request landing between this call and the settle would be
        recorded as attached to a send that removes nothing. The
        identity a refused send read is recorded as kept, through the
        isolated `_record` helper, and the cleaner is not called."""
        identity = self._board.begin_cleanup(job)
        if not identity:
            return
        if report.review_error:
            _record(
                self._telemetry,
                "review request kept",
                {**fields, "reviewer": identity},
            )
            return
        self._remove_request(job, fields, identity)

    def _remove_request(
        self, job: Job, fields: dict[str, str | int], identity: str
    ) -> None:
        """The best-effort removal of the pending review request the
        native trigger left (issue #1052): the poster's own DELETE, with
        the posting token. See `_request_removal` for the failure
        discipline. The identity comes from the send's final read
        (`begin_cleanup`), not a fresh read of the job: the decision it
        belongs to was taken once, under the queue lock."""
        self._request_removal(job.event, identity, fields)

    def attach_or_remove_request(self, event: PrEvent, requested_reviewer: str) -> None:
        """The webhook handler's duplicate path (issue #1052): a native
        re-request of a head the queue already holds. An active job
        takes the identity, and its own post cleans the pin up; a head
        with no active job is settled, and the removal itself decides --
        it fires only for a head whose review the poster has recorded as
        posted, so a superseded head's pin stays where it is. A failed
        head is not on this path at all: its re-request takes the retry
        install with the identity, so the pin comes off when the re-run
        posts. A job already carrying a different identity keeps it --
        its post removes that one -- and the refused identity is named
        on the telemetry beside the one that was kept. Best-effort end
        to end: a failure is the telemetry's record and nothing else."""
        if self._request_cleaner is None:
            return
        fields = {**_fields(event), "reviewer": requested_reviewer}
        outcome, held = self._board.attach_requested_reviewer(event, requested_reviewer)
        if outcome == "attached":
            self._telemetry.record("service", "review request attached", fields)
            return
        if outcome == "conflict":
            # The job keeps the identity its post will remove; this
            # request's own identity is the one dropped, and the record
            # names both, so the surviving pin is traceable.
            self._telemetry.record(
                "service",
                "review request conflict",
                {**fields, "held": held},
            )
            return
        self._request_removal(event, requested_reviewer, _fields(event))

    def _request_removal(
        self, event: PrEvent, identity: str, fields: dict[str, str | int]
    ) -> None:
        """One best-effort pending-request removal. A failure -- a
        permission loss, a network error -- is the telemetry's record
        and nothing else: the review is already on the pull request, and
        nothing about it may be undone or retried into a second post.
        The identity rides the record, so an operator can see which pin
        failed to come off. A worker built with no cleaner -- the tests'
        direct constructions, and a deployment that publishes nothing --
        removes nothing; a remover that reports the pin untouched (the
        head's review is not in the posted ledger) records that, so the
        pin's survival is a visible decision, never a silence. The
        records go through the isolated `_record` helper: a log write
        that raises must not change the posted review's terminal
        outcome."""
        if self._request_cleaner is None:
            return
        detail = {**fields, "reviewer": identity}
        try:
            removed = self._request_cleaner(event, identity)
        except Exception as exc:  # noqa: BLE001 -- the post is already committed
            _record(
                self._telemetry,
                "review request removal failed",
                detail,
                error=f"{type(exc).__name__}: {exc}",
            )
            return
        _record(
            self._telemetry,
            "review request removed" if removed else "review request kept",
            detail,
        )

    def _record_post_refusal(
        self, job: Job, fields: dict[str, str | int], error: str
    ) -> None:
        committed = self._settle(job, JobState.FAILED)
        if committed is JobState.SUPERSEDED:
            self._note(job, committed, fields)
            return
        self._telemetry.record(
            "service",
            "review post failed",
            fields,
            status=ERROR,
            error=error,
        )
        # The review finished; its comment did not land. The PR status
        # says so (issue #910) -- this is not a judgment of the code
        # either, and the findings live in the service log.
        self._status_update(
            job.event, service_status.FAILED, service_status.POST_FAILED
        )

    def _degrade_post(
        self,
        job: Job,
        report: ReviewReport,
        fields: dict[str, str | int],
        error: str,
    ) -> None:
        """The App may not post this review. It is not retried -- the
        refusal is the installation's grant, and five tries over two
        minutes would only repeat it -- and it is not lost: the fallback
        publishes it as a check run or a commit status where the App
        still may, and the service log records the gap, with the
        findings themselves unless the check run carries them. A review a
        channel took settles done, so a redelivery does not pay for the
        same head again; one no channel took settles failed. The status
        update skips the comment path, which needs the same refused
        permission, and names the refusal on the check run when the App
        grants that."""
        landed: tuple[str, ...] = ()
        detail = "no fallback channel is configured"
        if self._post_fallback is not None:
            try:
                landed, detail = self._post_fallback(job.event, report)
            except Exception as exc:  # noqa: BLE001 -- the fallback must not crash the worker
                landed, detail = (), f"{type(exc).__name__}: {exc}"
        # The pending request a native trigger left stays: removing it
        # takes the same refused permission, and the poster's ledger
        # holds no post for this head, so the remover keeps it and says
        # so.
        self._cleanup_request(job, report, fields)
        committed = self._settle(
            job,
            JobState.DONE if landed else JobState.FAILED,
            covered=bool(landed) and report.coverage_complete is True,
        )
        if committed is JobState.SUPERSEDED:
            self._note(job, committed, fields)
            return
        record: dict[str, str | int] = {
            **fields,
            "fallback": ", ".join(landed) or "none",
            "findings": len(report.findings),
        }
        if detail:
            record["fallback_errors"] = detail
        if FALLBACK_FULL_CHANNEL not in landed:
            record["findings_text"] = _logged_findings(report)
        _record(
            self._telemetry,
            "review post refused",
            record,
            error=error,
        )
        self._status_update(
            job.event,
            service_status.FAILED,
            service_status.POST_REFUSED,
            covered_by_post=True,
        )

    def _save_refusal_draft(self, job: Job, cause: str) -> None:
        """Write the synthetic refusal as the draft a retry posts. A
        draft already there is kept when it carries this same cause, and
        replaced when it carries another, so a directory a failed drop
        kept cannot make the retry post the earlier attempt. The status
        line is the agentic shape `summarize_draft` reads back, and the
        cause is one `known_review_error` already accepted."""
        path = run_dir(self._state_root, job.event) / "draft.md"
        if path.is_file() and self._draft_cause(path) == cause:
            return
        make_private_dirs(path.parent)
        status = {
            "coverage_complete": False,
            "coverage_gap": GAP_REVIEW_ERROR,
            "mode": MODE_AGENTIC,
            "review_error": cause,
        }
        path.write_text(
            f"{STATUS_PREFIX}{json.dumps(status, sort_keys=True)} -->\n",
            encoding="utf-8",
        )

    def _draft_cause(self, path: Path) -> str:
        """The cause a saved draft would post, or empty when it is not
        one this service can read."""
        try:
            report = summarize_draft(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, DraftParseError, ValueError):
            return ""
        return report.review_error

    def _publish_saved(self, job: Job) -> None:
        """A post that failed after the draft was written. The review is
        not run again. A missing draft posts nothing."""
        from atlas_reviewer.service_run import summarize_draft

        path = run_dir(self._state_root, job.event) / "draft.md"
        if not path.is_file() or self._publisher is None:
            committed = self._settle(job, JobState.FAILED)
            if committed is not JobState.SUPERSEDED:
                self._telemetry.record(
                    "service",
                    "review post failed",
                    _fields(job.event),
                    status=ERROR,
                    error="no draft to post",
                )
                self._status_update(
                    job.event, service_status.FAILED, service_status.INTERNAL_ERROR
                )
            else:
                self._note(job, committed, _fields(job.event))
            return
        try:
            report = summarize_draft(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            self._defer_post(job, f"{type(exc).__name__}: {exc}")
            return
        self._publish(job, report)

    def _defer_post(
        self, job: Job, error: str, *, retry_after: float | None = None
    ) -> None:
        """Try the post again later, up to ``MAX_POST_ATTEMPTS``. After
        that the review stays unpublished and the job is failed, so a
        dead endpoint cannot spin the worker. A rate-limit wait replaces
        the schedule when it is longer."""
        if any(self._board.marks(job)):
            self._stopped_or_superseded(job, _fields(job.event))
            return
        job.attempts += 1
        fields = _fields(job.event)
        if job.attempts >= MAX_POST_ATTEMPTS:
            committed = self._settle(job, JobState.FAILED)
            if committed is JobState.SUPERSEDED:
                self._note(job, committed, fields)
                return
            self._telemetry.record(
                "service",
                "review post failed",
                {**fields, "attempts": job.attempts},
                status=ERROR,
                error=f"post attempts exhausted: {error}",
            )
            self._status_update(
                job.event, service_status.FAILED, service_status.POST_FAILED
            )
            return
        base = _POST_BACKOFF_S[min(job.attempts - 1, len(_POST_BACKOFF_S) - 1)]
        delay = base * (1 + self._random() * _BACKOFF_JITTER)
        if retry_after is not None:
            delay = max(delay, retry_after)
        job.retry_at = self._now() + delay
        committed = self._settle(job, JobState.POST_PENDING)
        if committed is JobState.SUPERSEDED:
            self._note(job, committed, fields)
            return
        self._telemetry.record(
            "service",
            "review post failed",
            {**fields, "attempts": job.attempts, "retry_s": round(delay, 3)},
            status=ERROR,
            error=error,
        )

    def _stopped_or_superseded(self, job: Job, fields: dict[str, str | int]) -> None:
        """A real supersede ends the job. A stop puts it back so the same
        commit is reviewed or posted after the process starts again. When
        the save behind that put-back fails, the job and its run
        directory are left as they were and the failure is logged."""
        if self._board.marks(job)[0]:
            self._note(job, self._settle(job, JobState.SUPERSEDED), fields)
            return
        try:
            if job.state is JobState.POSTING:
                stored = self._board.pause_post(job)
            else:
                stored = self._board.release_claim(job)
        except Exception as exc:  # noqa: BLE001 -- a failed save must not settle the job FAILED
            self._stop_save_failed(job, exc, fields)
            return
        if stored is JobState.SUPERSEDED:
            self._stored_supersede(job, stored)
            return
        if stored in {JobState.QUEUED, JobState.POST_PENDING}:
            self._telemetry.record("service", "review stopped", fields)

    def _stop_save_failed(
        self, job: Job, exc: Exception, fields: dict[str, str | int]
    ) -> None:
        """The save that puts a stopped job back failed. The Board put the
        in-memory state back before re-raising. Letting the error reach
        `_fail_closed` would store FAILED and drop the run directory, and
        any draft with it. The job stays as it was; a restart reloads a
        posting job as post-pending and a running one as queued. A job
        superseded since the caller's check is the exception: it settles
        SUPERSEDED."""
        if self._board.marks(job)[0]:
            self._note(job, self._settle(job, JobState.SUPERSEDED), fields)
            return
        self._telemetry.record(
            "service",
            "worker error",
            fields,
            status=ERROR,
            error=f"stop save failed: {type(exc).__name__}: {exc}",
        )

    def _release_stopped(self, job: Job, fields: dict[str, str | int]) -> None:
        """A stop found this claimed job before its review ran, or after
        its runner returned with the job's cancel set: the claim is
        released, and a job the Board put back to ``queued`` is logged as
        stopped (issue #675). A job the Board stored as superseded gets
        the supersede cleanup and that line instead, and a job that was
        not running gets no line. When the save behind the release fails,
        the job and its run directory are left as they were and the
        failure is logged."""
        try:
            stored = self._board.release_claim(job)
        except Exception as exc:  # noqa: BLE001 -- a failed save must not settle the job FAILED
            self._stop_save_failed(job, exc, fields)
            return
        self._stored_supersede(job, stored)
        if stored is JobState.QUEUED:
            # A sink that cannot take the line must not cost the requeued
            # job its place: an escape here would reach the fail-closed
            # settle and store the job FAILED.
            with contextlib.suppress(Exception):
                self._telemetry.record("service", "review stopped", fields)

    def _settle(self, job: Job, state: JobState, *, covered: bool = True) -> JobState:
        """The terminal state stored and the kept head's follow-up taken
        as one queue step (`Board.settle`, round-2 review of #747,
        R2-F4): the recovery pass can no longer interleave between the
        review's settle and its follow-up's install, and one save covers
        both, so a crash cannot strand a head between them. `covered` is
        the finished review's report flag on the DONE path: a review
        that did not read every changed file queues its follow-up as an
        ordinary full review, not as a delta on top of it (round-5
        review of #748)."""
        committed, follow_up, dropped = self._saved_settle(job, state, covered=covered)
        if committed in {JobState.DONE, JobState.FAILED, JobState.SUPERSEDED}:
            self._forget_head_cause(job)
            if not dropped:
                self._drop_run_dir(job)
        if follow_up is not None:
            self._telemetry.record("service", "follow-up queued", _fields(follow_up))
        return committed

    def _saved_settle(
        self, job: Job, state: JobState, *, covered: bool
    ) -> tuple[JobState, PrEvent | None, bool]:
        """`Board.settle` through `_saved`, a superseded job's run directory
        removed first; the last value says the directory is already gone.

        Its head can be the pull request's again (#1469), and once the
        settle is stored another worker may start it in that directory. A
        newer head can also land while a failed save is waited out, so each
        try looks again."""
        dropped = False

        def settle() -> tuple[JobState, PrEvent | None]:
            nonlocal dropped
            if not dropped and self._board.marks(job)[0]:
                self._drop_run_dir(job)
                dropped = True
            return self._board.settle(job, state, covered=covered)

        committed, follow_up = self._saved(job, settle)
        if committed is JobState.SUPERSEDED and not dropped:
            self._drop_run_dir(job)
            dropped = True
        return committed, follow_up, dropped

    def _stored_supersede(self, job: Job, stored: JobState | None) -> None:
        """The Board settled a supersede the worker had not seen yet.

        ``release_claim`` and ``pause_post`` decide under the lock. When
        they store SUPERSEDED, this is the cleanup ``_settle`` would have
        run, including the log line.
        """
        if stored is not JobState.SUPERSEDED:
            return
        self._forget_head_cause(job)
        self._drop_run_dir(job)
        self._note(job, stored, _fields(job.event))

    def _drop_run_dir(self, job: Job) -> None:
        """Remove the run directory of an ended job. It is the only record
        of a bill the ledger does not hold yet -- the job may have ended
        without `_cost_event`, or that append may have failed -- so the
        spend is booked first, once, and a directory whose bill cannot be
        booked is kept for the next claim or boot to try again."""
        path = run_dir(self._state_root, job.event)
        if not path.is_dir():
            return
        if not _backfill_crashed_spend(
            self._spend,
            self._state_root,
            job.event,
            self._telemetry,
            maybe_booked=True,
        ):
            return
        try:
            left = carry_runner_ledger(
                path / "state" / RUNNER_LEDGER, self._state_root / RUNNER_LEDGER
            )
        except (OSError, ValueError) as exc:
            # The run's ledger is the only record of a runner its review
            # could not verify gone; a directory whose ledger could not be
            # carried is kept, so the name still has a sweepable record.
            _record(
                self._telemetry,
                "runner ledger not carried",
                _fields(job.event),
                error=f"{type(exc).__name__}: {exc}",
            )
            return
        if left:
            # A log that can't be written must not pass for a failed save.
            with contextlib.suppress(Exception):
                self._telemetry.record(
                    "service",
                    "runners left",
                    {**_fields(job.event), "runners": " ".join(left)},
                    status=ERROR,
                )
        try:
            shutil.rmtree(path)
        except OSError as exc:
            _record(
                self._telemetry,
                "run dir not removed",
                _fields(job.event),
                error=f"{type(exc).__name__}: {exc}",
            )

    def _note(
        self, job: Job, committed: JobState, fields: dict[str, str | int]
    ) -> None:
        step = (
            "review superseded"
            if committed is JobState.SUPERSEDED
            else "review finished"
        )
        self._telemetry.record("service", step, fields)
        # Every supersede settle the worker sees passes through here, so
        # this is the one place the status layer learns a head was
        # superseded (issue #910). A head the review never started on
        # gains no conversation entry; the publisher applies that rule.
        if committed is JobState.SUPERSEDED:
            self._status_update(job.event, service_status.SUPERSEDED)


def _fields(event: PrEvent) -> dict[str, str | int]:
    fields: dict[str, str | int] = {
        "pr": event.pr_number,
        "sha12": event.head_sha[:12],
        "repo": event.repo,
    }
    if event.delta_from:
        fields["delta_from"] = event.delta_from[:12]
    if event.rerun:
        # The comment that asked for an already-reviewed head again
        # (#1112): it tells the second review's events from the first's.
        fields["rerun"] = event.rerun
    return fields


class _Handler(BaseHTTPRequestHandler):
    server: ReviewServer
    timeout = _REQUEST_TIMEOUT_S

    def setup(self) -> None:
        super().setup()
        # The stock reader is closed, not dropped: it holds a reference
        # that would keep the socket open after the request.
        self.rfile.close()
        self._reads = _DeadlineReads(self.connection, _monotonic() + _HEADER_BUDGET_S)
        self.rfile = io.BufferedReader(self._reads)

    def handle_one_request(self) -> None:
        super().handle_one_request()
        if self._reads.expired:
            # The base class swallows the timeout, and no response goes out.
            self.server.log("atlas-reviewer: http timeout slow headers")

    def parse_request(self) -> bool:
        parsed = super().parse_request()
        # The headers are in. The body has its own deadline.
        self._reads.deadline = None
        self.connection.settimeout(self.timeout)
        return parsed

    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        worker = getattr(self.server, "worker", None)
        intake = getattr(self.server, "intake", None)
        if route == "/health" and (
            (worker is not None and not worker.healthy())
            or (intake is not None and not intake.healthy())
            or not self.server.board.saves_ok()
        ):
            self._send(503, b"unhealthy\n")
            self.server.log("atlas-reviewer: http 503 GET /health")
            return
        self._respond(b"")

    def do_POST(self) -> None:
        if self._route() != "/webhook":
            self._refuse(404, b"not found\n")
            return
        if not signature_well_formed(self.headers.get(SIGNATURE_HEADER)):
            self._refuse(401, b"bad signature\n", "bad signature")
            return
        with self.server.body_reads.hold(self._client()) as held:
            body = self._read_post() if held else None
            # Checked while the place is held, so only a verified body
            # stays in memory past it.
            verified = body is not None and signature_matches(
                body, self.headers.get(SIGNATURE_HEADER), self.server.config.secret
            )
        if not held:
            self._refuse(429, b"busy\n", "busy")
        elif body is not None and not verified:
            self._refuse(401, b"bad signature\n", "bad signature")
        elif body is not None:
            self._respond(body)

    def _refuse(self, status: int, body: bytes, detail: str = "") -> None:
        """Answer a POST that is not handed on, and log the answer."""
        self._send(status, body)
        self.server.log(
            f"atlas-reviewer: http {status} POST {self._route()} {detail}".rstrip()
        )

    def _client(self) -> str:
        """The client a request is counted under: the address Fly's proxy
        names, else the peer's. An IPv6 client is counted by its /64, the
        block one client is usually given."""
        named = self.headers.get(CLIENT_IP_HEADER, "").strip()
        try:
            address = ipaddress.ip_address(named)
        except ValueError:
            return str(self.client_address[0])
        if isinstance(address, ipaddress.IPv6Address):
            if address.ipv4_mapped is not None:
                return str(address.ipv4_mapped)
            return str(ipaddress.ip_network((int(address), 64), strict=False))
        return str(address)

    def _read_post(self) -> bytes | None:
        """The request body, or None when it was refused and answered."""
        raw = self.headers.get("Content-Length")
        if raw is None or not raw.isascii() or not raw.isdigit():
            self._send(411, b"length required\n")
            self.server.log(
                f"atlas-reviewer: http 411 POST {self._route()} length required"
            )
            return None
        # Longer than the decimal length of the body cap. Reject before int().
        if len(raw) > len(str(self.server.config.max_body_bytes)):
            self._send(413, b"body too large\n")
            self.server.log(
                f"atlas-reviewer: http 413 POST {self._route()} body too large"
            )
            return None
        length = int(raw)
        if length > self.server.config.max_body_bytes:
            self._send(413, b"body too large\n")
            self.server.log(
                f"atlas-reviewer: http 413 POST {self._route()} body too large"
            )
            return None

        # arm() narrows the socket timeout to the body budget. The
        # response write uses the handler timeout again.
        previous = self.connection.gettimeout()

        def arm(seconds: float) -> None:
            # The buffered reader otherwise waits for the whole chunk.
            # The socket timeout is the time left on the body deadline.
            self.connection.settimeout(max(seconds, 0.05))

        try:
            body = read_bounded(
                self.rfile.read1,
                length,
                _monotonic() + _BODY_BUDGET_S,
                _monotonic,
                arm=arm,
            )
        finally:
            self.connection.settimeout(previous)
        if body is None:
            self._send(408, b"timeout\n")
            self.server.log("atlas-reviewer: http 408 POST /webhook slow body")
            return None
        return body

    def log_message(self, fmt: str, *args: object) -> None:
        """The access log would record the request line only, and a body
        never belongs there. The handler's result line is the record."""
        return

    def _route(self) -> str:
        """The request path, query-stripped and length-capped for a log
        line. Only ``do_POST``/``_read_post`` and ``_respond`` call this,
        both well after ``BaseHTTPRequestHandler`` has parsed the request
        and set ``self.path`` -- never from ``__new__``-constructed test
        doubles that skip that parse."""
        return self.path.split("?", 1)[0][:200]

    def _respond(self, body: bytes) -> None:
        inbox = getattr(self.server, "inbox", None)
        if inbox is not None and self.command == "POST":
            accepted = accept_delivery(
                self.path,
                dict(self.headers.items()),
                body,
                self.server.config,
                inbox,
            )
            if accepted is not None:
                self._send(accepted.status, accepted.body)
                detail = f" {accepted.detail}" if accepted.detail else ""
                context = f" {accepted.context}" if accepted.context else ""
                self.server.log(
                    f"atlas-reviewer: http {accepted.status} POST {self._route()}"
                    f"{detail}{context}"
                )
                return
        result = handle_delivery(
            self.command,
            self.path,
            dict(self.headers.items()),
            body,
            self.server.config,
            self.server.board,
            worker=getattr(self.server, "worker", None),
            classifier=getattr(self.server, "classifier", None),
            telemetry=getattr(self.server, "telemetry", None),
            admission_reader=getattr(self.server, "admission_reader", None),
            comment_head_reader=getattr(self.server, "comment_head_reader", None),
            permission_reader=getattr(self.server, "permission_reader", None),
            spend=getattr(self.server, "spend", None),
            installations=getattr(self.server, "installations", None),
            self_test=getattr(self.server, "self_test", None),
            inbox=inbox,
        )
        self._send(result.status, result.body)
        route = self._route()
        detail = f" {result.detail}" if result.detail else ""
        context = f" {result.context}" if result.context else ""
        self.server.log(
            f"atlas-reviewer: http {result.status} {self.command} {route}"
            f"{detail}{context}"
        )

    def _send(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _DeadlineReads(io.RawIOBase):
    """Reads from a socket that raise ``TimeoutError`` once ``deadline``
    has passed, however the bytes are spaced. With no deadline, the
    socket's own timeout applies."""

    def __init__(self, sock: socket.socket, deadline: float | None) -> None:
        super().__init__()
        self._sock = sock
        self.deadline = deadline
        self.expired = False

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        if self.deadline is None:
            return self._sock.recv_into(buffer)
        left = self.deadline - _monotonic()
        try:
            if left <= 0:
                raise TimeoutError("request headers took too long")
            self._sock.settimeout(left)
            return self._sock.recv_into(buffer)
        except TimeoutError:
            self.expired = True
            raise


class _BodyReads:
    """The body reads in progress: a total, and a count per client."""

    def __init__(self, total: int, per_client: int) -> None:
        self._total = total
        self._per_client = per_client
        self._lock = threading.Lock()
        self._held: Counter[str] = Counter()

    def total(self) -> int:
        with self._lock:
            return self._held.total()

    @contextlib.contextmanager
    def hold(self, client: str) -> Iterator[bool]:
        """True while a place is held for ``client``; False, at once,
        when the server or that client has none left."""
        with self._lock:
            held = (
                self._held.total() < self._total
                and self._held[client] < self._per_client
            )
            if held:
                self._held[client] += 1
        try:
            yield held
        finally:
            if held:
                with self._lock:
                    self._held[client] -= 1
                    if not self._held[client]:
                        del self._held[client]


def read_bounded(
    read: Callable[[int], bytes],
    length: int,
    deadline: float,
    now: Callable[[], float],
    *,
    arm: Callable[[float], None] | None = None,
) -> bytes | None:
    """Read ``length`` bytes, or None when ``now`` passes ``deadline``.

    ``read`` must return whatever is already available (``BufferedReader.read1``)
    rather than blocking until ``n`` bytes arrive. ``arm`` sets the socket
    timeout to the time still left, so a trickle cannot hold the handler
    by delivering one byte inside each long timeout.
    """
    chunks: list[bytes] = []
    remaining = length
    while remaining:
        left = deadline - now()
        if left <= 0:
            return None
        if arm is not None:
            arm(left)
        try:
            block = read(min(remaining, 4096))
        except TimeoutError:
            return None
        if not block:
            break
        chunks.append(block)
        remaining -= len(block)
    if remaining:
        return None
    return b"".join(chunks)


def _monotonic() -> float:
    return time.monotonic()


class ReviewServer(ThreadingHTTPServer):
    # Connections the kernel holds until the accept loop takes them. The
    # standard library's 5 makes a burst wait out a TCP retry.
    request_queue_size = _MAX_HTTP_HANDLERS
    worker: Worker | None = None
    classifier: PushClassifier | None = None
    telemetry: Telemetry | None = None
    admission_reader: AdmissionReader | None = None
    comment_head_reader: CommentHeadReader | None = None
    permission_reader: PermissionReader | None = None
    spend: DailySpend | None = None
    installations: InstallationStore | None = None
    self_test: SelfTest | None = None
    inbox: Inbox | None = None
    intake: IntakeLoop | None = None

    def __init__(
        self,
        config: ServiceConfig,
        board: Board,
        log: Callable[[str], None],
    ) -> None:
        super().__init__((config.host, config.port), _Handler)
        self.config = config
        self.board = board
        self.log = log
        self.body_reads = _BodyReads(_MAX_BODY_READS, _MAX_CLIENT_BODY_READS)
        # Covers the thread, including a client that never finishes its
        # headers. The body reads alone start after the headers arrive.
        self.connections = threading.BoundedSemaphore(_MAX_HTTP_HANDLERS)

    def process_request(self, request, client_address):
        if not self.connections.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.1 429 Too Many Requests\r\n"
                    b"Content-Length: 5\r\n"
                    b"Connection: close\r\n"
                    b"\r\n"
                    b"busy\n"
                )
            except OSError:
                pass
            request.close()
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()


def config_from_env(env: Mapping[str, str]) -> ServiceConfig:
    secret = env.get(WEBHOOK_SECRET_ENV, "")
    repos = env.get("ATLAS_REVIEW_REPOS", DEFAULT_REPO)
    allowlist = frozenset(part.strip() for part in repos.split(",") if part.strip())
    concurrency = int(env.get("ATLAS_REVIEW_CONCURRENCY", "1"))
    provider = env.get("ATLAS_SERVICE_PROVIDER", "openrouter")
    live = env.get("ATLAS_ALLOW_LIVE_INFERENCE", "") == "1"
    # Local default is the loopback. The Fly app sets
    # ATLAS_SERVICE_HOST=0.0.0.0 because the proxy is not on loopback.
    host = env.get("ATLAS_SERVICE_HOST", "127.0.0.1")
    raw_port = env.get("ATLAS_SERVICE_PORT", "8080")
    if raw_port != "8080":
        raise ServiceError("ATLAS_SERVICE_PORT must be 8080, the port Fly checks")
    port = 8080
    state = Path(env.get("ATLAS_REVIEWER_STATE_DIR", ".atlas-reviewer-state"))
    try:
        mode = service_mode(env)
        deadline_s = service_deadline(env, mode=mode)
        policy = head_change_policy(env)
        fraction = cancel_fraction(env)
        budget = repo_daily_budget_usd(env)
        retention = retention_days(env)
        command_login = env.get("ATLAS_REVIEW_COMMAND_LOGIN", "").strip()
        app_slug = env.get("ATLAS_GITHUB_APP_SLUG", "").strip()
        request_logins = frozenset(
            part.strip().lower()
            for part in env.get("ATLAS_REVIEW_REQUEST_LOGINS", "").split(",")
            if part.strip()
        )
        invalid = sorted(login for login in request_logins if not valid_login(login))
        if invalid:
            raise ServiceError(
                "ATLAS_REVIEW_REQUEST_LOGINS must be comma-separated"
                f" GitHub logins; these are not: {', '.join(invalid)}"
            )
        # Validated here so a mistyped per-tenant bound stops the service
        # at boot, not the first review that reads it in the child.
        operator_repo_ceiling_max(env)
        operator_review_wall_max(env)
        # D1172: a mistyped tier model stops the service at boot too, and
        # so does a tier model the chosen funding source could not pay
        # for.
        tiers = tier_models(env)
        tier_wall_factors(env)
        # D1303: a mistyped maximum review mode stops the service at boot.
        operator_mode_cap(env)
        self_test_interval = self_test_interval_from(env)
        self_test_delay = self_test_first_delay_from(env)
        sources = load_funding_sources(env)
        operator_key = env.get(PILOT_KEY_ENV, "")
        if sources is None and operator_key.strip():
            try:
                usable_key(operator_key)
            except ValueError as exc:
                raise ValueError(f"{PILOT_KEY_ENV}: {exc}") from None
        if sources is not None:
            standard = configured_model(env, MODEL_ID)
            sources_cover(sources, standard)
            # An OpenCode Go source serves one model and its child keeps
            # that model (a tenant-endpoint run applies no tier), so it
            # cannot be asked to allow a tier's model.
            tiers_fit_sources(
                standard,
                tiers,
                tuple(
                    source.allows
                    for source in sources
                    if source.kind == KIND_OPENROUTER
                ),
            )
    except ValueError as exc:
        raise ServiceError(str(exc)) from exc
    return ServiceConfig(
        secret=secret,
        allowlist=allowlist,
        concurrency=concurrency,
        host=host,
        port=port,
        state_dir=state,
        provider=provider,
        allow_live_inference=live,
        mode=mode,
        deadline_s=deadline_s,
        head_change_policy=policy,
        cancel_fraction=fraction,
        repo_daily_budget_usd=budget,
        installation_retention_days=retention,
        review_command_login=command_login,
        app_slug=app_slug,
        request_logins=request_logins,
        self_test_interval_s=self_test_interval,
        self_test_first_delay_s=self_test_delay,
        inbox=inbox_from_env(env),
        queue_backend=_queue_backend(env, inbox=inbox_from_env(env)),
        dispatch=_dispatch(env),
    )


INBOX_ENV = "ATLAS_SERVICE_INBOX"


def inbox_from_env(env: Mapping[str, str]) -> bool:
    """``ATLAS_SERVICE_INBOX``: unset or ``on`` keeps the intake inbox,
    ``off`` admits inside the handler. Anything else stops the boot, so
    a typo cannot silently pick either."""
    raw = env.get(INBOX_ENV, "").strip().lower()
    if raw in {"", "on"}:
        return True
    if raw == "off":
        return False
    raise ServiceError(f"{INBOX_ENV} must be on or off")


def _queue_backend(env: Mapping[str, str], *, inbox: bool = True) -> str:
    """``ATLAS_QUEUE_BACKEND``: ``file`` (unset) or ``postgres``, which
    also needs ``DATABASE_URL`` and the intake inbox. Anything else stops
    the boot. A queue save to Postgres can wait out a reconnect (up to the
    30 s connect bound) under the queue's lock, so it must not run inside
    GitHub's 10 s delivery window, which is where admission runs with the
    inbox off."""
    try:
        backend = backend_from_env(env)
    except QueueError as exc:
        raise ServiceError(str(exc)) from exc
    if backend == "postgres" and not env.get(DATABASE_URL_ENV, "").strip():
        raise ServiceError(f"{BACKEND_ENV}=postgres needs {DATABASE_URL_ENV}")
    if backend == "postgres" and not inbox:
        raise ServiceError(f"{BACKEND_ENV}=postgres needs {INBOX_ENV} on")
    return backend


def _dispatch(env: Mapping[str, str]) -> str:
    """``ATLAS_REVIEW_DISPATCH``: ``local`` (unset) or ``postgres``, which
    also needs ``DATABASE_URL``. Anything else stops the boot."""
    try:
        dispatch = dispatch_from_env(env)
    except ValueError as exc:
        raise ServiceError(str(exc)) from exc
    if dispatch == "postgres" and not env.get(DATABASE_URL_ENV, "").strip():
        raise ServiceError(f"{DISPATCH_ENV}=postgres needs {DATABASE_URL_ENV}")
    return dispatch


def _remote_runner(
    config: ServiceConfig,
    env: Mapping[str, str],
    store: InstallationStore,
    tenant_source: Callable[[], TenantCredentials | None],
    run_secrets: RunSecrets,
    deadline_s: float,
    log: Callable[[str], None],
) -> RemoteRunner:
    """The worker-dispatched runner (D1230). Each run's token, tenant
    credentials, limits and funding choice are resolved here, in the
    queue's worker thread, and served to the worker that claims the run
    on the private inputs listener (D1232)."""
    from atlas_reviewer.service_jobinputs import (
        JobRegistry,
        inputs_port,
        make_resolver,
        start_inputs_server,
    )
    from atlas_reviewer.service_pool import pool_from_env
    from atlas_reviewer.service_run import _read_token, sent_settings

    dispatch = PgDispatch(env.get(DATABASE_URL_ENV, "").strip())
    try:
        port = inputs_port(env)
        scaler = pool_from_env(env, dispatch.demand, log=log)
    except ValueError as exc:
        raise ServiceError(str(exc)) from None
    registry = JobRegistry(held=dispatch.held)
    resolver = make_resolver(
        env,
        read_token=_read_token,
        tenant_source=tenant_source,
        limits_source=_installation_limits_source(store, env),
        register_secret=run_secrets.register,
        settings=sent_settings(env),
    )
    runner = RemoteRunner(
        dispatch,
        config.state_dir,
        deadline_s=deadline_s,
        log=log,
        resolver=resolver,
        registry=registry,
        # The installation token is minted again when the worker asks,
        # so its hour starts with the child, not at submit.
        # Not retried: the worker's request waits a few seconds, and a
        # refresh that fails keeps the token minted at submit.
        token_source=lambda event: _read_token(env, event, retry=False)[0],
        wake=None if scaler is None else scaler.nudge,
    )
    try:
        runner.attach_listener(start_inputs_server(registry, port))
    except OSError as exc:
        raise ServiceError(
            f"could not open the run-inputs listener on port {port}: {exc}"
        ) from None
    log(f"atlas-reviewer: run inputs served on port {port}")
    if scaler is None:
        # A gap named at boot: runs wait for a worker something else
        # starts, and fail at the claim wait when none does.
        log(
            "atlas-reviewer: the worker pool scaler is off"
            " (ATLAS_WORKER_APP is unset): worker Machines must be started"
            " some other way"
        )
    else:
        # On its own thread: the Machines API must not hold up the boot.
        threading.Thread(
            target=scaler.compare,
            args=(config.concurrency,),
            name="atlas-pool-size",
            daemon=True,
        ).start()
    try:
        left = runner.recover()
    except DispatchError as exc:
        log(f"atlas-reviewer: could not abandon earlier review runs: {exc}")
    else:
        if left:
            log(
                f"atlas-reviewer: abandoned {left} review run(s) an earlier process left open"
            )
    return runner


def open_board(config: ServiceConfig, env: Mapping[str, str]) -> Board:
    """The review queue on the backend the config names."""
    if config.queue_backend == "postgres":
        return Board(PgStore(env.get(DATABASE_URL_ENV, "").strip()))
    return Board(config.state_dir / "queue.json")


def _funding_selector(env: Mapping[str, str]) -> FundingSelector | None:
    """The claim-time selector, or None when the operator set no list.

    ``key_probe`` is the live ``GET /key``. A test replaces it on this
    module; nothing here calls the network until a review is claimed."""
    sources = load_funding_sources(env)
    if sources is None:
        return None
    return FundingSelector(sources, env, key_probe, configured_model(env, MODEL_ID))


def _installation_has_credentials(
    source: Callable[[], TenantCredentials | None],
) -> Callable[[], bool]:
    """Whether this claim is a tenant run. A store error propagates, and
    the worker fails the review rather than selecting an operator source."""

    def active() -> bool:
        return source() is not None

    return active


def _service_secrets(config: ServiceConfig, env: Mapping[str, str]) -> tuple[str, ...]:
    """Values the service log must never write. The comment scrubber is
    separate and also covers the App key and minted tokens."""
    values = [config.secret]
    for name in (
        "ATLAS_SPRITES_TOKEN",
        "ATLAS_SPRITES2_TOKEN",
        "ATLAS_OPENROUTER_API_KEY",
        ENV_STORE_KEY,
        DATABASE_URL_ENV,
    ):
        value = env.get(name, "")
        if value:
            values.append(value)
    for key in funding_key_values(env):
        if key not in values:
            values.append(key)
    return tuple(values)


def _retention_sweep(
    store: InstallationStore,
    config: ServiceConfig,
    log: Callable[[str], None],
    check: UninstallCheck | None = None,
) -> None:
    """The boot-time retention sweep (config slice S10, D81 §7 decision
    8): stored state unrefreshed past `ATLAS_INSTALLATION_RETENTION_DAYS`
    is deleted when `check` confirms the App is no longer installed,
    catching an `installation.deleted` webhook the service never saw.
    When it cannot be told -- GitHub does not answer, or there are no App
    credentials to ask with -- the record is kept and the count logged,
    without the installation's values. The sweep runs at boot -- the deployed service restarts
    on every deploy -- and a record it cannot read is left where it is:
    its age cannot be established, and it is already unusable. A sweep
    that fails names the failure and leaves the service running, whatever
    the failure is; skipped
    directory entries -- a crash's leftover `<id>.json.writing` temp, a
    stray file -- are named with their count, not allowed to halt the
    sweep (r1 review of #776, Minor 2)."""
    unknown = 0

    def uninstalled(ident: str) -> bool | None:
        nonlocal unknown
        answer = None if check is None else check(ident)
        if answer is None:
            unknown += 1
        return answer

    try:
        removed, skipped = store.sweep(
            SystemClock().now(),
            config.installation_retention_days,
            uninstalled=uninstalled,
        )
    except Exception as exc:  # noqa: BLE001 -- it runs alone on its thread
        # Only the store's own errors are known to hold no stored value.
        why = (
            str(exc) if isinstance(exc, InstallationStoreError) else type(exc).__name__
        )
        log(f"atlas-reviewer: the installation retention sweep failed: {why}")
        return
    if unknown:
        reason = "no usable App credentials" if check is None else check.reason
        log(
            "atlas-reviewer: the installation retention sweep kept "
            f"{unknown} record(s) past the {config.installation_retention_days}-day "
            "window: whether the App is still installed could not be checked "
            f"({reason})"
        )
    if removed or skipped:
        log(
            "atlas-reviewer: the installation retention sweep deleted "
            f"{removed} record(s) of uninstalled installations past the "
            f"{config.installation_retention_days}-day window "
            f"({ENV_RETENTION_DAYS})"
            + (f" and skipped {skipped} non-record file(s)" if skipped else "")
        )


def _start_retention_sweep(
    store: InstallationStore,
    config: ServiceConfig,
    log: Callable[[str], None],
    check: UninstallCheck | None,
) -> None:
    """Run the sweep on a daemon thread once the listener is up. It asks
    GitHub about every record past the window, one after another, and an
    answer can take seconds: before the listener, webhooks would be refused
    meanwhile. A stop may end it half way; the next boot sweeps again."""
    if store.configured:
        threading.Thread(
            target=_retention_sweep,
            args=(store, config, log, check),
            name="retention-sweep",
            daemon=True,
        ).start()


def _tenant_credentials_source(
    store: InstallationStore, env: Mapping[str, str]
) -> Callable[[], TenantCredentials | None]:
    """The tenant-path resolver the runner calls at run time (config
    slice S10): the configured installation's stored credentials, or
    None for the operator path. The routing rule (D89): an allowlisted
    repo whose installation has no stored credentials is reviewed on
    the operator's key, as today; a repo whose installation has
    credentials is reviewed on them; neither path falls back to the
    other. A record with credentials but no consent acknowledgement
    refuses the review (D81 §7 decision 3), and a store that cannot be
    read raises -- the runner fails the review with the reason named,
    never a fallback to the operator key."""
    installation = env.get("ATLAS_GITHUB_INSTALLATION_ID", "")

    def source() -> TenantCredentials | None:
        if store.broken_reason:
            raise InstallationStoreError(store.broken_reason)
        if store.fernet is None:
            # The unconfigured store holds no credentials for anyone, so
            # every review is the operator path.
            return None
        if not installation:
            raise InstallationStoreError(
                "no App installation id is configured, so the "
                "installation's stored credentials cannot be resolved"
            )
        record = store.load(installation)
        if record is None or not record.has_credentials:
            return None
        if record.consent_acknowledged_at is None:
            raise ConsentNotAcknowledgedError(CONSENT_REQUIRED)
        return record.credentials()

    return source


def _installation_limits_source(
    store: InstallationStore, env: Mapping[str, str]
) -> Callable[[], InstallationLimits]:
    """The review-limit resolver the runner calls at run time (D1169):
    the configured installation's stored ceiling and wall defaults, on
    the operator path and the tenant path alike. A store that cannot be
    read raises, and the runner fails the review with the reason named.
    The unconfigured store, a deployment with no installation id, and
    an installation with no record all have no defaults."""
    installation = env.get("ATLAS_GITHUB_INSTALLATION_ID", "")

    def source() -> InstallationLimits:
        if store.broken_reason:
            raise InstallationStoreError(store.broken_reason)
        if store.fernet is None or not installation:
            return InstallationLimits()
        record = store.load(installation)
        if record is None:
            return InstallationLimits()
        return InstallationLimits(
            record.review_ceiling_usd,
            None if record.review_wall_s is None else float(record.review_wall_s),
            record.model_tier_floor,
            record.review_mode_cap,
        )

    return source


def _state_is_writable(path: Path) -> bool:
    try:
        make_private_dirs(path)
        probe = path / ".writable"
        fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(fd)
    except OSError:
        return False
    return True


class _LoggingSink:
    """Writes each service event to the operator log and to the JSONL sink.
    The event is already scrubbed by the time it is emitted. It never
    raises: a log that cannot be written must not cost a review (issue
    #1414). The operator log goes first and then names a file write that
    failed, since the file cannot."""

    def __init__(self, inner: EventSink, log: Callable[[str], None]) -> None:
        self._inner = inner
        self._log = log

    def emit(self, event: Event) -> None:
        pr = event.fields.get("pr", "")
        sha = event.fields.get("sha12", "")
        attempts = event.fields.get("attempts", "")
        retry = event.fields.get("retry_s", "")
        reason = event.fields.get("reason", "")
        # A relayed Sprites failure's own evidence fields, when the event
        # carries them: the failed request, what it answered, and the
        # attempt of the schedule it was on -- the line an operator
        # greps an incident by.
        endpoint = event.fields.get("endpoint", "")
        http_status = event.fields.get("http_status", "")
        request_id = event.fields.get("request_id", "")
        attempt = event.fields.get("attempt", "")
        latency = event.fields.get("latency_s", "")
        line = f"atlas-reviewer: {event.step} status={event.status} pr={pr} sha={sha}"
        if endpoint != "":
            line += f" endpoint={endpoint}"
        if http_status != "":
            line += f" http_status={http_status}"
        if request_id != "":
            line += f" request_id={request_id}"
        if attempt != "":
            line += f" attempt={attempt}"
        if latency != "":
            line += f" latency_s={latency}"
        if attempts != "":
            line += f" attempts={attempts}"
        if retry != "":
            line += f" retry_s={retry}"
        if reason != "":
            # A fixed reason label, never text from the payload or the
            # config; it is what tells a rule-based skip apart from the
            # service being down.
            line += f" reason={reason}"
        if event.step == LENS_SUMMARY_STEP:
            line += _lens_summary_text(event.fields)
        if event.step == REVIEW_EVENT_STEP:
            line += _child_event_text(event.fields)
        if event.error:
            line += f" error={event.error}"
        with contextlib.suppress(OSError, ValueError):
            self._log(line)
        try:
            self._inner.emit(event)
        except Exception as exc:  # noqa: BLE001 -- see the class docstring
            with contextlib.suppress(OSError, ValueError):
                self._log(
                    f"atlas-reviewer: the {event.step} event is missing from the "
                    f"service log file: {type(exc).__name__}: {exc}"
                )


REVIEW_EVENT_STEP = "review event"
_CHILD_PREFIX = "child_"


def _child_event_text(fields: Mapping[str, object]) -> str:
    """A relayed child event's own fields (`child_*`) as ` key=value`
    pairs for the operator log line, so the platform's log shows what
    the review child did and not only that an event was relayed. The
    values are already scrubbed and bounded when they reach here."""
    return "".join(
        f" {key}={_log_value(value)}"
        for key, value in fields.items()
        if key.startswith(_CHILD_PREFIX) and value != ""
    )


def _lens_summary_text(fields: Mapping[str, object]) -> str:
    """The `lens summary` record (D1105) as ` key=value` pairs for the
    operator log line, so the platform's log holds what each lens run
    did and not only that a line was written. Only the record's own keys
    are printed, in the coordinator's order, plus the trace id; a text
    value is JSON-quoted so one that holds spaces stays one field.
    `attempts` is left to the line's own `attempts=` field. The values
    reach here already bounded and scrubbed: the service reads them from
    the status line through a typed key list with a length cut, and the
    telemetry scrubber has run over the event."""
    text = ""
    for key in (*LENS_SUMMARY_KEYS, "trace_id"):
        value = fields.get(key, "")
        if key == "attempts" or value == "":
            continue
        text += f" {key}={_log_value(value)}"
    return text


def _log_value(value: object) -> object:
    if isinstance(value, str) and (
        not value.isprintable() or " " in value or '"' in value or "=" in value
    ):
        return json.dumps(value)
    return value


def _default_runner(
    config: ServiceConfig,
    env: Mapping[str, str],
    store: InstallationStore,
    tenant_source: Callable[[], TenantCredentials | None],
    run_secrets: RunSecrets,
    log: Callable[[str], None],
) -> Runner:
    """The review runner the config names: a child of this process, or a
    worker Machine through Postgres (D1230)."""
    deadline = (
        config.deadline_s
        if config.deadline_s is not None
        else service_deadline(env, mode=config.mode)
    )
    if config.dispatch == "postgres":
        return _remote_runner(
            config, env, store, tenant_source, run_secrets, deadline, log
        )
    return make_runner(
        RunConfig(
            config.provider,
            config.allow_live_inference,
            config.state_dir,
            config.mode,
        ),
        env,
        deadline_s=deadline,
        tenant_source=tenant_source,
        tenant_secrets=run_secrets,
        limits_source=_installation_limits_source(store, env),
    )


def self_test_env(env: Mapping[str, str]) -> dict[str, str]:
    """The self-test child's environment: a review child's, plus every
    funding source's key and route, which a review child never gets."""
    return {**child_env(env), ENV_SELF_TEST_KEYS: self_test_key_document(env)}


def serve(
    config: ServiceConfig,
    env: Mapping[str, str],
    *,
    runner: Runner | None = None,
    publisher: PostPublisher | None = None,
    classifier: PushClassifier | None = None,
    classifier_reason: str = "",
    admission_reader: AdmissionReader | None = None,
    admission_reason: str = "",
    comment_head_reader: CommentHeadReader | None = None,
    comment_head_reason: str = "",
    permission_reader: PermissionReader | None = None,
    permission_reason: str = "",
    post_config_fetcher: PostConfigFetcher | None = None,
    post_config_reason: str = "",
    spend: DailySpend | None = None,
    status: service_status.StatusSink | None = None,
    request_cleaner: Callable[[PrEvent, str], bool] | None = None,
    post_fallback: PostFallback | None = None,
    log: Callable[[str], None] = lambda line: print(line, file=sys.stderr),
    secret_sources: tuple[Callable[[], Sequence[str]], ...] = (),
    run_secrets: RunSecrets | None = None,
    redeliverer: Redeliverer | None = None,
    uninstall_check: UninstallCheck | None = None,
) -> int:
    install_interrupts()
    if not _state_is_writable(config.state_dir):
        log(f"atlas-reviewer: state dir {config.state_dir} is not writable")
        return 2
    # The installation store (config slice S10, part A): the encrypted
    # per-installation records the tenant path and the daily cap read.
    # An unconfigured store -- no key, no records -- changes nothing; a
    # broken one fails closed, and the boot log names it.
    store = InstallationStore.open(config.state_dir, env)
    if store.broken_reason:
        log(f"atlas-reviewer: the installation store is broken: {store.broken_reason}")
    if spend is None:
        # The per-tenant daily bounds (config slice S9/S10): production
        # wires the decided default budget and the store-backed cap
        # provider -- the installation admin's cap, when one is set, an
        # unset cap meaning none applies (D86). A store the provider
        # cannot read raises, and the refusal then fails closed with its
        # own named text (D89). A test passes its own to pin the refusal
        # and a cap double.
        spend = DailySpend(
            config.state_dir,
            config.repo_daily_budget_usd,
            cap_for=store.installation_cap(),
            installation=env.get("ATLAS_GITHUB_INSTALLATION_ID", ""),
        )
    tenant_source = _tenant_credentials_source(store, env)
    if run_secrets is None:
        # The holder the runs register the tenant key into (config slice
        # S10): the parent's scrubber reads it on every scrub, because
        # the child's stderr tail lands in the telemetry and the
        # parent's redaction does not assume the child's own scrubbing
        # was complete (r1 review of #776, Major 1). main() passes the
        # holder the poster's redactor shares.
        run_secrets = RunSecrets()
    board = open_board(config, env)
    redactor = Redactor(
        known_secrets=_service_secrets(config, env),
        sources=(*secret_sources, run_secrets),
    )
    built: Runner | None = None
    sink = JsonlSink(config.state_dir / "service.jsonl", max_bytes=_SERVICE_LOG_BYTES)
    sink.__enter__()
    try:
        telemetry = Telemetry(
            SystemClock(),
            scrub=lambda text: redactor(text).text,
            sink=_LoggingSink(sink, log),
        )
        if runner is None:
            runner = built = _default_runner(
                config, env, store, tenant_source, run_secrets, log
            )
        posting_publisher = _post_config_publisher(
            publisher, post_config_fetcher, telemetry
        )
        selector = _funding_selector(env)
        worker = Worker(
            board,
            runner,
            telemetry,
            posting_publisher,
            config.concurrency,
            config.state_dir,
            spend=spend,
            installation=env.get("ATLAS_GITHUB_INSTALLATION_ID", ""),
            funding=selector,
            tenant_active=_installation_has_credentials(tenant_source),
            status=status,
            request_cleaner=request_cleaner,
            post_fallback=post_fallback,
        )
        server = ReviewServer(config, board, log)
        server.worker = worker
        server.classifier = classifier
        server.telemetry = telemetry
        server.admission_reader = admission_reader
        server.comment_head_reader = comment_head_reader
        server.permission_reader = permission_reader
        server.spend = spend
        server.installations = store
        self_test = SelfTest(
            config.state_dir / "self-test",
            self_test_env(env),
            telemetry,
            lambda: _in_flight(board),
            interval_s=config.self_test_interval_s,
            first_delay_s=config.self_test_first_delay_s,
        )
        server.self_test = self_test
        intake = _intake(server, config, log)
        # A pending head stranded by a crash or a failed save (round-1
        # review of #747, F7) is queued here at boot, before any worker
        # runs, and the same recovery runs on the worker's idle passes.
        try:
            for event in board.recover_pending():
                _backfill_crashed_spend(spend, config.state_dir, event, telemetry)
                telemetry.record("service", "follow-up queued", _fields(event))
        except Exception as exc:  # noqa: BLE001 -- a failed boot recovery is the worker loop's problem
            log(f"atlas-reviewer: pending-head recovery failed: {exc}")
        if config.head_change_policy == POLICY_KEEP and classifier is None:
            # The lost cancel branch is a visible condition, not a silent
            # one (round-1 review of #747, F3): the boot log names it, and
            # every unclassifiable decision records the gap on its event.
            log(
                "atlas-reviewer: head-change policy is keep with NO"
                " classifier: every mid-review push will be kept and the"
                f" gap recorded ({classifier_reason or 'no reason given'})"
            )
        if admission_reader is None and admission_reason:
            # The repo's own narrowing cannot be read without the App
            # credentials; that is a gap named at boot, and every
            # delivery then runs on the operator's envelope alone.
            log(
                "atlas-reviewer: repo admission narrowing is off: the"
                f" default-branch {REVIEW_MD} will not be read ({admission_reason})"
            )
        if comment_head_reader is None and comment_head_reason:
            # The comment trigger (D105) cannot resolve a pull request's
            # current head without the App credentials; that is a gap
            # named at boot, and every `/atlas review` comment is then
            # ignored with the reason recorded, not silently dropped.
            log(
                "atlas-reviewer: the comment trigger is off: a"
                f" `{REVIEW_COMMAND}` comment cannot resolve the pull"
                f" request's head ({comment_head_reason})"
            )
        if not config.app_slug:
            # The self-loop guard derives the service's own bot login
            # from the App slug; a deployment that names none has no bot
            # login to block, and the bot's own deliveries are then
            # judged by the repo's policy alone. That is a deployment
            # gap named at boot, not a silent one.
            log(
                "atlas-reviewer: the self-loop guard is off:"
                " ATLAS_GITHUB_APP_SLUG is unset, so the service's own"
                " bot login cannot be derived and nothing is blocked as"
                " the bot's own delivery"
            )
        if permission_reader is None and permission_reason:
            # The requester policy's `permission:` entries (#1052)
            # cannot be decided without the collaborator-permission
            # lookup; that is a gap named at boot, and a policy that
            # names one then denies every requester it would admit --
            # fail closed -- while the owner and `user:` entries still
            # work off the payload alone.
            log(
                "atlas-reviewer: the collaborator-permission lookup is"
                f" off: `permission:` entries in a repo's"
                f" review_requesters policy match no one"
                f" ({permission_reason})"
            )
        if post_config_fetcher is None and post_config_reason:
            # The repo's own post settings -- the severity floor and the
            # verbosity dial (config slice S3, D84) -- cannot be read
            # without the App credentials; that is a gap named at boot,
            # and every post then runs on the default: everything
            # posted, the full body.
            log(
                "atlas-reviewer: the repo's post settings are off: the"
                f" default-branch {REVIEW_MD} will not be read"
                f" ({post_config_reason})"
            )

        stopping = threading.Event()

        def boot() -> None:
            worker.start()
            _start_intake(intake, server, log)
            # After the listener is built, so the redeliveries GitHub sends
            # land on it (slice 2 of the scale-out plan, D1223).
            start_redelivery(redeliverer, log, stop=stopping)
            _start_retention_sweep(store, config, log, uninstall_check)
            _start_self_test(self_test, log)
            log(
                "atlas-reviewer: service listening"
                f" on {config.host}:{config.port};"
                f" concurrency {config.concurrency} (refuses above {MAX_CONCURRENCY});"
                f" repos {', '.join(sorted(config.allowlist))};"
                f" repo daily budget ${config.repo_daily_budget_usd}"
                f" head-change policy {config.head_change_policy}"
                f" (cancel fraction {config.cancel_fraction:.0%})"
                + (
                    f"; comment trigger `{REVIEW_COMMAND}` by {config.review_command_login}"
                    if config.review_command_login
                    else f"; comment trigger `{REVIEW_COMMAND}` by the repo owner"
                )
                + (
                    f"; pending follow-ups {len(board.pending_heads())}"
                    if board.pending_heads()
                    else ""
                )
            )

        try:
            _serve_until_stopped(server, worker, log, boot)
        finally:
            stopping.set()
            _stop_intake(intake)
            self_test.stop()
    finally:
        _close_runner(built)
        sink.__exit__(None, None, None)
    return 0


def _close_runner(runner: Runner | None) -> None:
    """The run-inputs listener a postgres-dispatched runner opened
    (D1232) closes with the service, on every exit after it opened."""
    if isinstance(runner, RemoteRunner):
        runner.close()


def _intake(
    server: ReviewServer, config: ServiceConfig, log: Callable[[str], None]
) -> IntakeLoop | None:
    """The intake inbox and its thread (service_inbox), admitting with
    the same collaborators the handler would have used. None when the
    operator turned the inbox off."""
    if not config.inbox:
        return None
    inbox = Inbox(config.state_dir / "inbox", log=log)
    server.inbox = inbox
    server.intake = IntakeLoop(
        inbox,
        lambda entry: admit_entry(
            entry,
            config,
            server.board,
            worker=server.worker,
            classifier=server.classifier,
            telemetry=server.telemetry,
            admission_reader=server.admission_reader,
            comment_head_reader=server.comment_head_reader,
            permission_reader=server.permission_reader,
            spend=server.spend,
            installations=server.installations,
            self_test=server.self_test,
        ),
        log,
    )
    return server.intake


def _start_intake(
    intake: IntakeLoop | None, server: ReviewServer, log: Callable[[str], None]
) -> None:
    """Start the intake thread, or name its absence at boot. Entries a
    stop left behind are admitted first, in arrival order."""
    if intake is None:
        log(
            "atlas-reviewer: intake inbox off"
            f" ({INBOX_ENV}=off): deliveries are admitted inside the"
            " webhook handler under its 8s read budget"
        )
        return
    intake.start()
    log(
        "atlas-reviewer: intake inbox on"
        f" ({len(server.inbox or ())} delivery(ies) waiting)"
    )


def _stop_intake(intake: IntakeLoop | None) -> None:
    if intake is not None:
        intake.stop()


def _start_self_test(self_test: SelfTest, log: Callable[[str], None]) -> None:
    """Start the schedule, or name its absence at boot: a service with
    no self-test has no check between reviews, and that is a named gap,
    not a silent one."""
    self_test.start()
    if not self_test.enabled:
        log(
            "atlas-reviewer: the periodic self-test is off"
            f" ({ENV_SELF_TEST_INTERVAL_S}=0): /status reports no"
            " Sprite, egress or model check between reviews"
        )


def _serve_until_stopped(
    server: ThreadingHTTPServer,
    worker: Worker,
    log: Callable[[str], None],
    boot: Callable[[], None] = lambda: None,
) -> None:
    """Serve until the first stop signal, drain, then stop the worker.

    ``boot`` starts the worker and what runs beside it. It runs in here so
    that a failure or a stop signal in it stops the worker too: its threads
    are not daemons, and left alone they kept the process, and the reviews
    it pays for, going with no server (#1519)."""
    try:
        boot()
        server.serve_forever()
    except KeyboardInterrupt:
        _drain_on_stop(server, worker, log)
    finally:
        worker.stop()
        server.server_close()


def _drain_on_stop(
    server: ThreadingHTTPServer,
    worker: Worker,
    log: Callable[[str], None],
    budget_s: float = SHUTDOWN_DRAIN_S,
) -> None:
    """The first stop signal (#1142): finish the work in flight when it
    can, instead of cancelling it at once.

    The HTTP server goes back up on a helper thread, so a delivery that
    lands during the drain is still queued on the volume for the next
    boot, while the worker claims nothing new. Later signals are ignored
    (`stops.install_interrupts`), so Fly's follow-up SIGTERM does not cut
    the drain or the cleanup after it short. The caller's ``stop`` then
    cancels whatever is still running."""
    running = worker.in_flight()
    log(
        "atlas-reviewer: stop received; draining"
        f" {running} job(s) in flight for up to {budget_s:.0f}s"
    )
    serving = threading.Thread(
        target=server.serve_forever, name="atlas-drain-http", daemon=True
    )
    serving.start()
    try:
        finished = worker.drain(budget_s)
    finally:
        server.shutdown()
        serving.join(timeout=_REQUEST_TIMEOUT_S)
    if finished:
        log("atlas-reviewer: drained; nothing was in flight at exit")
    else:
        log(
            "atlas-reviewer: drain budget spent;"
            f" cancelling {worker.in_flight()} job(s) still in flight"
        )


_CLASSIFY_TIMEOUT_S = 5.0
_READ_BUDGET_S = 8.0
"""The handler's overall read budget, inside the webhook handler thread
(round-2 review of #747, R2-F8; round-1 review of #756, Minor 2): the
parent's GitHub reads on one delivery -- the repo admission read and,
when a review is running, the head-change classification's token mint
plus three reads at their own 5-second timeouts -- share it, so however
many reads run they cannot together hold the handler past GitHub's ~10
second response window. Past the budget a read has no result -- the
owner's keep default for the classification, the operator envelope for
the admission read -- with the gap and the `timed_out` flag on the
decision's event, and the handler answers. The read still finishes in
its background thread and is then simply not used. With the intake
inbox on (D1222), deliveries are admitted on the intake thread instead,
where ``_read_budget()`` returns ``INTAKE_READ_BUDGET_S``; this budget
then bounds only the admission the handler still does itself (the inbox
switched off)."""
# The read budget when the intake thread admits an inbox entry
# (service_inbox): no GitHub delivery is held open then, so the 10-second
# window that sized ``_READ_BUDGET_S`` does not apply. Still bounded, so
# one stalled read cannot hold the intake thread.
INTAKE_READ_BUDGET_S = 30.0
_read_budget_override: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "atlas_read_budget_override", default=None
)


def _read_budget() -> float:
    """The read budget for the delivery being admitted: the intake
    thread's when it set one, else the handler's ``_READ_BUDGET_S``."""
    override = _read_budget_override.get()
    return _READ_BUDGET_S if override is None else override


@dataclass(frozen=True)
class _Read:
    result: Any = None
    gap: str = ""
    timed_out: bool = False
    # Whether the same read may work later; only ever set beside a gap.
    may_pass: bool = False


def _call_bounded(
    call: Callable[..., Any],
    *args: Any,
    budget_s: float,
    what: str = "read",
) -> tuple[Any, str, bool]:
    """`_bounded_read` for a caller that treats every failure alike, as
    ``(result, gap, timed_out)``."""
    read = _bounded_read(call, *args, budget_s=budget_s, what=what)
    return read.result, read.gap, read.timed_out


def _bounded_read(
    call: Callable[..., Any],
    *args: Any,
    budget_s: float,
    what: str = "read",
) -> _Read:
    """One parent-side GitHub read under an overall deadline (round-2
    review of #747, R2-F8): the call runs in a helper thread and the
    caller waits at most ``budget_s``; past it the read has no result,
    with the gap set and the ``timed_out`` flag on, so the handler's
    occupancy is bounded and the over-run is visible. The helper thread
    outlives the wait only until its own per-read timeouts end it.
    ``what`` names the read in the gap, so the classification's gap
    text stays what it was before the helper was generalized (round-1
    review of #756, Nit 6).

    ``result`` is None on a gap or a timeout; a None with an empty gap is
    the call's own None -- the
    shared budget cannot tell those apart, so a caller whose None is a
    legitimate answer distinguishes them by the gap. A budget of zero
    or less is the timeout outcome without a worker started: the read
    its budget refuses is never issued, deterministically -- starting
    the worker before a zero-length join would let a fast reader land
    its result inside the wait it was refused."""
    if budget_s <= 0:
        return _Read(
            gap=f"the {what} exceeded its {budget_s:.0f}-second budget",
            timed_out=True,
            may_pass=True,
        )
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            outcome["result"] = call(*args)
        except Exception as exc:  # noqa: BLE001 -- the caller keeps the review on any failure
            outcome["error"] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(budget_s)
    if worker.is_alive():
        return _Read(
            gap=f"the {what} exceeded its {budget_s:.0f}-second budget",
            timed_out=True,
            may_pass=True,
        )
    error = outcome.get("error")
    if isinstance(error, Exception):
        return _Read(
            gap=f"{type(error).__name__}: {error}",
            timed_out=isinstance(error, TransportTimeoutError),
            may_pass=may_pass(error),
        )
    return _Read(outcome.get("result"))


def _read_client(
    config: ServiceConfig, env: Mapping[str, str]
) -> tuple[GitHubClient | None, str]:
    """The read-only GitHub client each of the parent's own GitHub
    readers builds for itself -- the head-change classifier and the repo
    admission reader -- from the App credentials, scoped to the
    allowlist's repositories with read permissions only, and the reason
    there is none.

    The reason is empty when the client is built. A deployment without
    usable credentials gets None plus the reason; each reader names its
    own gap on it, so the lost read stays visible, not silent."""
    from atlas_reviewer.github_api import GitHubClient
    from atlas_reviewer.github_auth import (
        OPTIONAL_READS,
        READ_PERMISSIONS,
        AppInstallationTokens,
        normalize_pem_key,
    )
    from atlas_reviewer.http import UrllibTransport
    from atlas_reviewer.service_post import repository_names

    app_id = env.get("ATLAS_GITHUB_APP_ID", "")
    private_key = env.get(APP_KEY_ENV, "")
    installation = env.get("ATLAS_GITHUB_INSTALLATION_ID", "")
    if (
        not app_id
        or not private_key
        or not (installation.isascii() and installation.isdigit())
    ):
        return None, (
            "the App credentials (ATLAS_GITHUB_APP_ID, "
            "ATLAS_GITHUB_APP_PRIVATE_KEY, ATLAS_GITHUB_INSTALLATION_ID) are "
            "absent or malformed"
        )
    try:
        tokens = AppInstallationTokens(
            UrllibTransport(),
            SystemClock(),
            app_id=app_id,
            private_key=normalize_pem_key(private_key),
            installation_id=int(installation),
            permissions=READ_PERMISSIONS,
            repositories=repository_names(config.allowlist),
            optional=OPTIONAL_READS,
            timeout_s=_CLASSIFY_TIMEOUT_S,
        )
        client = GitHubClient(UrllibTransport(), tokens, timeout_s=_CLASSIFY_TIMEOUT_S)
    except (ValueError, BoundaryError) as exc:
        return None, f"the read-only GitHub client could not be built: {exc}"
    return client, ""


def _head_change_classifier(
    config: ServiceConfig, env: Mapping[str, str]
) -> tuple[PushClassifier | None, str]:
    """The live classifier behind the keep side of the decision, built
    from the same App credentials the poster mints from, scoped to the
    allowlist's repositories with read permissions only -- and the reason
    there is none, for the boot log and the decision events to name.

    The reason is empty when the classifier is built. A deployment
    without usable credentials gets None plus the reason: it keeps every
    mid-review push (the owner's default) rather than failing a webhook
    over a missing classification, and every such decision is recorded
    with the gap, so the lost cancel branch is visible, not silent
    (round-1 review of #747, F3). The short timeout bounds the three
    reads the classification takes; a delivery that outlives the
    webhook's own response window is marked failed in GitHub's UI and is
    NOT redelivered on its own (D53) -- the decision is nonetheless made
    and recorded before the response, so the delivery's loss costs the
    webhook acknowledgment, never the review's correctness."""
    client, reason = _read_client(config, env)
    if client is None:
        return None, reason
    return lambda running, new: classify_delivery(client, running, new), ""


def _repo_admission_reader(
    config: ServiceConfig, env: Mapping[str, str]
) -> tuple[AdmissionReader | None, str]:
    """The default-branch ``REVIEW.md`` reader behind the repo's own
    admission narrowing (config slice S4), a read-only App client built
    from the same credentials and the same read-only scope the
    head-change classifier's is, and the reason there is none.

    The config comes from the **default branch** (round-1 review of
    #756, Major 1): a same-repo PR's author controls the PR's base
    branch, and a config read from it would let the author opt their own
    PR out of review; the default branch changes only through reviewed
    merges. When the payload does not carry the default branch, one
    read-only lookup recovers it; a lookup that fails is a gap. A repo
    with no ``REVIEW.md`` on its default branch reads as None -- the
    ordinary unconfigured repo, the default stands. Any other read
    failure raises and the caller treats it as a gap: the operator's
    envelope stands, and the gap is on the telemetry. The file is read
    under the same 64 KiB bound the review's merge-base copy is, so an
    over-grown file is a gap, not a truncated parse."""
    client, reason = _read_client(config, env)
    if client is None:
        return None, reason

    def read(repo: str, default_branch: str) -> bytes | None:
        # Only the file read catches NotFoundError: no REVIEW.md on the
        # default branch is the ordinary unconfigured repo. The fallback
        # lookup's own 404 propagates -- a repository the delivery named
        # but the API cannot find is a gap the telemetry records, not a
        # silent stand-down (round-2 nit on #756).
        ref = default_branch or _default_branch_via_api(client, repo)
        try:
            return client.get_file(repo, ref, REVIEW_MD, MAX_ADMISSION_BYTES)
        except NotFoundError:
            return None

    return read, ""


def _default_branch_via_api(client: GitHubClient, repo: str) -> str:
    """The repository's default branch, recovered with one read-only
    lookup when the payload's shape did not carry it. A reply without a
    usable name is a boundary failure, and a lookup that 404s raises --
    both are the gap, not a guess and not the silent unconfigured case."""
    repository = client.get_repository(repo)
    branch = repository.get("default_branch") if isinstance(repository, dict) else None
    if not isinstance(branch, str) or not branch:
        raise BoundaryError(f"the repository {repo} has no default branch to read")
    return branch


def _comment_head_reader(
    config: ServiceConfig, env: Mapping[str, str]
) -> tuple[CommentHeadReader | None, str]:
    """The pull-request head reader behind the comment trigger (D105),
    built from the same read-only App client the other parent reads use,
    and the reason there is none.

    An ``issue_comment`` payload names the issue, never the pull
    request's head, so the trigger reads the pull request's current
    state with one call and names the head, the state and the draft
    flag it carries (round-1 review of #954, M1: the reply is the
    authoritative answer for all three, because the comment and the
    read are two moments). A reply without a usable head raises -- the
    gap the handler records and the comment is ignored for -- and a
    pull request that is not found raises too: the comment's own
    payload checks ran first, so a miss here is a drift between the
    payload and the API, not a shape to admit. A state or draft flag
    the reply omits is passed through as absent, and the handler's
    fail-closed checks refuse it."""
    client, reason = _read_client(config, env)
    if client is None:
        return None, reason

    def read(repo: str, number: int) -> CommentHead:
        pull = client.get_pull(repo, number)
        head = pull.get("head") if isinstance(pull, dict) else None
        sha = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(sha, str) or not sha:
            raise BoundaryError(
                f"the pull request {repo}#{number} has no head SHA to review"
            )
        return CommentHead(sha, pull.get("state"), pull.get("draft"))

    return read, ""


def _permission_reader(
    config: ServiceConfig, env: Mapping[str, str]
) -> tuple[PermissionReader | None, str]:
    """The collaborator-permission reader behind the requester policy's
    ``permission:`` entries (issue #1052), built from the same read-only
    App client the other parent reads use, and the reason there is none.

    The reader answers the requester's effective role on the repository
    -- the reply's ``role_name`` when it names a role the policy's floor
    table ranks, else the reply's base ``permission`` -- and raises on
    anything it cannot name a role from: a failed, refused or
    unanswerable lookup is the gap the gate records, and \"doesn't
    match\", never a widened allow. The read needs the repository's
    Metadata read permission, which every App installation holds, so
    the read-only mint the other readers use covers it."""
    client, reason = _read_client(config, env)
    if client is None:
        return None, reason

    def read(repo: str, login: str) -> str:
        reply = client.get_collaborator_permission(repo, login)
        role = ranked_role(
            reply.get("role_name") if isinstance(reply, dict) else None,
            reply.get("permission") if isinstance(reply, dict) else None,
        )
        if role is None:
            raise BoundaryError(
                f"the collaborator-permission reply for {login} on {repo}"
                " names no role the policy's floor table ranks"
            )
        return role

    return read, ""


def _post_config_fetcher(
    config: ServiceConfig, env: Mapping[str, str]
) -> tuple[PostConfigFetcher | None, str]:
    """The default-branch ``REVIEW.md`` reader behind the repo's own post
    settings (config slice S3, D84): the severity floor for posted
    findings and the post's verbosity dial, built from the same
    read-only App client the admission reader's is, and the reason there
    is none.

    The read source is the **default branch**, for the reason the
    admission read's is (round-1 review of #756, Major 1): the floor
    decides which findings reach the post and the dial decides which
    sections it carries, so a config read from a surface the PR's author
    controls -- the PR head, or the merge-base a same-repo or stacked PR
    can carry lines onto -- would let the PR quiet or suppress its own
    review; the default branch changes only through reviewed merges. At
    post time the webhook payload that named the default branch is long
    gone, so the fetch recovers the branch with one read-only lookup
    (`_default_branch_via_api`), then reads the file under the same
    64 KiB bound the admission read uses. A missing file is the ordinary
    unconfigured repo (``None``; the default stands, silently); any
    other failure raises, and the caller treats it as a gap with the
    default standing."""
    client, reason = _read_client(config, env)
    if client is None:
        return None, reason

    def read(repo: str) -> bytes | None:
        # Like the admission read: only the file read catches
        # NotFoundError -- no REVIEW.md on the default branch is the
        # ordinary unconfigured repo -- and the fallback lookup's own
        # 404 propagates as the gap, not a silent stand-down.
        ref = _default_branch_via_api(client, repo)
        try:
            return client.get_file(repo, ref, REVIEW_MD, MAX_ADMISSION_BYTES)
        except NotFoundError:
            return None

    return read, ""


def _post_config_source(
    fetcher: PostConfigFetcher, event: PrEvent, telemetry: Telemetry | None
) -> PostConfigSource:
    """One post's post-configuration source: called lazily, after the
    poster's own dedupe checks, so an already-posted head spends no
    read. The fetch runs bounded and fail-open -- a failure, a timeout
    or a file over the read bound leaves the default standing
    (`DEFAULT_POST_CONFIG`: post every finding, the full body -- the
    protective direction; a lost read can only make the post *more*
    complete, never less) -- and the gap is on the telemetry, the way
    the admission read's is. An unusable line's own fail-open note is
    recorded the same way; the post itself carries it."""

    def read() -> PostConfigRead:
        started = telemetry.elapsed() if telemetry is not None else 0.0
        raw, gap, timed_out = _call_bounded(
            fetcher, event.repo, budget_s=_READ_BUDGET_S, what="post config read"
        )
        if raw is None:
            if gap:
                _record(
                    telemetry,
                    "post config",
                    _fields(event),
                    start_s=started,
                    error=gap,
                    timed_out=timed_out,
                )
            return DEFAULT_POST_CONFIG
        config = parse_post_config(raw.decode("utf-8", errors="replace"))
        if config.notes:
            _record(
                telemetry,
                "post config",
                _fields(event),
                start_s=started,
                error="; ".join(config.notes),
            )
        return config

    return read


def _stale_sink(
    telemetry: Telemetry | None, event: PrEvent
) -> Callable[[Sequence[str]], None] | None:
    """The stale-thread report's log destination: one telemetry event per
    post that found any, the report's lines as one field. A deployment
    without telemetry reports nowhere -- the draft append is the
    poster's own and does not need this."""

    if telemetry is None:
        return None

    def report(lines: Sequence[str]) -> None:
        telemetry.record(
            "service",
            "stale review threads",
            {**_fields(event), "threads": " | ".join(lines)},
        )

    return report


def _post_config_publisher(
    publisher: PostPublisher | None,
    fetcher: PostConfigFetcher | None,
    telemetry: Telemetry | None,
) -> Publisher | None:
    """The publisher wrapped to resolve the repo's post configuration for
    each post (config slice S3, D84) and hand it to the poster as a lazy
    source, and to carry the stale-thread report's log sink (issue #889).
    A publisher or a fetcher that is None passes through unchanged: a
    deployment that posts nothing needs no config, and one without the
    App credentials posts the default -- the boot log names the lost
    read. The publisher this wraps must accept the optional post-config
    source and sink (`PostPublisher`) -- the type system pins that at the
    ``serve`` call site, because the wrapper calls it with four
    arguments."""
    if publisher is None or fetcher is None:
        return publisher

    def posted(event: PrEvent, report: ReviewReport) -> bool:
        return publisher(
            event,
            report,
            _post_config_source(fetcher, event, telemetry),
            _stale_sink(telemetry, event),
        )

    return posted


def _child_secrets(env: Mapping[str, str]) -> tuple[str, ...]:
    """Values the review child is allowed to hold. The service log has to
    scrub them, because the child's stderr is recorded here."""
    names = (
        "ATLAS_SPRITES_TOKEN",
        "ATLAS_SPRITES2_TOKEN",
        "ATLAS_OPENROUTER_API_KEY",
        "ATLAS_GITHUB_INSTALLATION_TOKEN",
        # The OpenInference export's headers value (D105's stack): the
        # collector credential the child now holds, so the parent's
        # scrubber covers it wherever the child's stderr or a run record
        # quotes it. The whole line alone is not enough -- a leak that
        # quotes one pair, or a token with its scheme split off, would
        # miss -- so `tracing.header_values` adds what the child's own
        # exporter extracts: each pair's value and the credential a
        # `Bearer`/`Basic`/`token` value carries (round-1 review of
        # #955, M1). `atlas_reviewer.tracing.HEADERS` is the same name;
        # the literal keeps this list import-free.
        "ATLAS_OTEL_HEADERS",
    )
    held = [value for name in names if len(value := env.get(name, "")) >= 8]
    for key in funding_key_values(env):
        if key not in held:
            held.append(key)
    for value in header_values(env):
        if value not in held:
            held.append(value)
    return tuple(held)


def tier_routes_served(
    config: ServiceConfig,
    env: Mapping[str, str],
    transport: Transport,
    log: Callable[[str], None] = lambda line: print(line, file=sys.stderr),
) -> bool:
    """The boot check on the model tiers' routes (D1178): False when a
    tier's model has no eligible endpoint on a route a review may take,
    with each such route logged. A route that could not be checked is
    logged and does not stop the boot. An offline service makes no model
    call and is not checked; no tier model set means no read at all."""
    if config.provider != "openrouter":
        return True
    found = check_tier_routes(
        env, transport, configured_model(env, MODEL_ID), load_funding_sources(env)
    )
    for line in found.unverified:
        log(f"atlas-reviewer: could not check a model tier's route: {line}")
    for line in found.refused:
        log(f"atlas-reviewer: a model tier's route has no endpoint: {line}")
    return not found.refused


REDELIVER_ENV = "ATLAS_SERVICE_REDELIVER"


def _redeliverer(config: ServiceConfig, env: Mapping[str, str]) -> Redeliverer | None:
    """The passes that ask GitHub to redeliver what the service missed
    (service_redeliver), signed with the App's own JWT. None without the
    App credentials, or with ``ATLAS_SERVICE_REDELIVER=off``."""
    from atlas_reviewer.http import UrllibTransport

    if env.get(REDELIVER_ENV, "").strip().lower() == "off":
        return None
    signer = _app_signer(env)
    if signer is None:
        return None
    return Redeliverer(UrllibTransport(), signer[1], config.state_dir)


def _app_signer(env: Mapping[str, str]) -> tuple[str, Callable[[], str]] | None:
    """The App's id and a source of its JWTs, or None without the App
    credentials."""
    from atlas_reviewer.github_auth import normalize_pem_key

    app_id = env.get("ATLAS_GITHUB_APP_ID", "")
    private_key = env.get(APP_KEY_ENV, "")
    if not (app_id.isascii() and app_id.isdigit()) or not private_key:
        return None
    key = normalize_pem_key(private_key)
    return app_id, lambda: app_jwt(app_id, key, time.time())


def _uninstall_check(env: Mapping[str, str]) -> UninstallCheck | None:
    """What the retention sweep asks before it deletes a tenant's record.
    None without the App credentials: the sweep then deletes nothing."""
    from atlas_reviewer.http import UrllibTransport

    signer = _app_signer(env)
    if signer is None:
        return None
    app_id, jwt = signer
    return UninstallCheck(UrllibTransport(), jwt, app_id)


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    del argv
    env = os.environ if env is None else env
    try:
        config = config_from_env(env)
        from atlas_reviewer.http import UrllibTransport
        from atlas_reviewer.service_post import (
            publisher_from_env,
            repository_names,
        )
        from atlas_reviewer.service_status import status_publisher_from_env

        # The run-resolved tenant credentials (config slice S10): one
        # holder shared by the runner (which registers) and both
        # scrubbers (which read) -- the service log's and the poster's.
        run_secrets = RunSecrets()
        repositories = repository_names(config.allowlist)
        publisher = publisher_from_env(
            env,
            config.allowlist,
            config.state_dir,
            transport=UrllibTransport(),
            clock=SystemClock(),
            run_secrets=run_secrets,
        )
        # The status layer (issue #910): the same App credentials and
        # repositories, its own mints -- the review tier's and the checks
        # tier's alike. Both reach the log scrubber through the secret
        # source below.
        status = status_publisher_from_env(
            env,
            repositories,
            transport=UrllibTransport(),
            clock=SystemClock(),
        )
        if not tier_routes_served(config, env, UrllibTransport()):
            return 2
    except (ServiceError, ValueError, BoundaryError) as exc:
        print(f"atlas-reviewer: {exc}", file=sys.stderr)
        return 2
    classifier, classifier_reason = _head_change_classifier(config, env)
    admission_reader, admission_reason = _repo_admission_reader(config, env)
    comment_head_reader, comment_head_reason = _comment_head_reader(config, env)
    permission_reader, permission_reason = _permission_reader(config, env)
    post_config_fetcher, post_config_reason = _post_config_fetcher(config, env)
    redeliverer = _redeliverer(config, env)
    try:
        return serve(
            config,
            env,
            publisher=publisher.post,
            classifier=classifier,
            classifier_reason=classifier_reason,
            admission_reader=admission_reader,
            admission_reason=admission_reason,
            comment_head_reader=comment_head_reader,
            comment_head_reason=comment_head_reason,
            permission_reader=permission_reader,
            permission_reason=permission_reason,
            post_config_fetcher=post_config_fetcher,
            post_config_reason=post_config_reason,
            secret_sources=(
                lambda: _child_secrets(env),
                publisher.credential_secrets,
                status.secrets,
            ),
            run_secrets=run_secrets,
            status=status,
            request_cleaner=publisher.remove_requested_reviewer,
            post_fallback=publisher.publish_fallback,
            redeliverer=redeliverer,
            uninstall_check=_uninstall_check(env),
        )
    except KeyboardInterrupt:
        return 0
    except (QueueError, ServiceError, OSError) as exc:
        print(f"atlas-reviewer: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # `python -m` runs this file as __main__. Importing it again under
    # its package name would be a second module, with its own
    # before_send and exception classes. Run the package module's main
    # so the worker and the poster share one set of objects.
    from atlas_reviewer.service import (  # noqa: PLW0406 -- see comment above
        main as run_service,
    )

    sys.exit(run_service())
