# SPDX-License-Identifier: MIT
"""Run one queued commit through the service's review child command.

The service mode selects the child: ``ATLAS_SERVICE_MODE=agentic`` (the
default) runs ``python -m atlas_reviewer agentic-review``, and
``ATLAS_SERVICE_MODE=oneshot`` runs the one-shot ``review`` command
(D53, D70). The one-shot mode stays a complete, callable command; nothing
here stubs it. The child receives an allowlist of environment variables:
the model key, the Sprites token, a read-only installation token,
``ATLAS_MODEL``, ``ATLAS_PROVIDERS``, ``ATLAS_ALLOW_SAFETY_RETENTION``,
``ATLAS_REQUIRE_ZDR``, ``ATLAS_KEY_CEILING_USD``, and the agentic limit
variables (``agentic_config.ENV``, D68's derived limits and the $10
per-review ceiling included). The per-tenant bound the child clamps a
repo-raised ceiling with, ``ATLAS_REPO_CEILING_MAX_USD`` (config slice
S9), rides along too, and so does the cap on a big diff's scaled review
wall, ``ATLAS_REVIEW_WALL_MAX_S`` (D1163), which ``child_env`` sets from
an explicit parent deadline, less headroom, when the operator set none
and the default cap would not fit under it; the daily budget is the parent's own admission
bound and is not passed. The tenant-supplied model credentials (config
slice S10) ride as three variables -- the key ``ATLAS_TENANT_MODEL_KEY``
(the one credential variable the allowlist gains), and the settings
``ATLAS_TENANT_BASE_URL`` and ``ATLAS_TENANT_MODEL`` -- but only on a
tenant-path run, where the parent also drops the operator's model key,
so the operator-key path and the tenant path never share a child
environment. The agentic child also takes
``--round-log`` naming the per-pull-request round log on the volume
(D74), outside the per-head run directory, so a later head of the same
pull request reads the earlier rounds; the one-shot command takes no
round log. The one-shot command reads the route
variables and does not read the agentic limits, so passing them in that
mode costs nothing; the agentic child reads them. The webhook secret, the
App private key, and anything else the parent holds, including a Fly API
token, are not passed on. The parent's wall-clock deadline defaults to
1,200 seconds and is set with ``ATLAS_SERVICE_DEADLINE_S``, between 60
and 14,400 seconds, because a slower model needs more time than the
one-shot budget. When the queue cancels the job, or the
wall-clock deadline passes, the child is signalled SIGTERM, which the CLI
turns into the stop that deletes its Sprite. The parent waits out the
Sprite cleanup budget plus one Sprites call before SIGKILL, and the
result is not a draft to post. Exit codes 0, 4 and 5 are
the CLI's finished reviews (complete, incomplete coverage, changes
requested). Any other exit, or a finished process with no draft file, is
a failure and produces no report.
"""

from __future__ import annotations

import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from atlas_reviewer.agentic_config import ENV as AGENTIC_LIMIT_ENV
from atlas_reviewer.agentic_config import load_agentic_limits
from atlas_reviewer.approval import ENV_PREAPPROVED_TEST_COMMANDS
from atlas_reviewer.attribution import ENV_DEPLOY_ENV, FLY_APP_NAME
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.findings import OPTIONAL_TAG
from atlas_reviewer.funding import (
    ENV_FUNDING_BYOK,
    ENV_FUNDING_SOURCE,
    NOTICE_CAUSE_MARK,
    NOTICE_PREFIX,
    NOTICE_SEPARATOR,
    SOURCE_NAME,
    UNAVAILABLE_CAUSE,
    FundingChoice,
    active_choice,
)
from atlas_reviewer.head_change import PROGRESS_PHASE
from atlas_reviewer.installation_store import InstallationStoreError
from atlas_reviewer.ledger import make_private_dirs
from atlas_reviewer.lens_contract import Attribution, Route, Severity, Valence
from atlas_reviewer.limit_stop import LimitHit
from atlas_reviewer.model_tier import (
    ENV_FAST_WALL_FACTOR,
    ENV_MODEL_FAST,
    ENV_MODEL_STRONG,
    ENV_STRONG_WALL_FACTOR,
)
from atlas_reviewer.notes import (
    COVERAGE_GAPS,
    GAP_UNREAD_FILES,
    GAP_UNRECORDED,
    RECOVERED_NOTE_PATTERN,
)
from atlas_reviewer.openrouter import (
    ENV_ALLOW_SAFETY_RETENTION,
    ENV_KEY_CEILING_USD,
    ENV_MODEL,
    ENV_PROVIDERS,
    ENV_REQUIRE_ZDR,
)
from atlas_reviewer.picker import FLOOR_TIER, LENS_NAME
from atlas_reviewer.ports import (
    EXIT_HEAD_MOVED,
    EXIT_SOURCE_REFUSED,
    EXIT_SOURCE_TOO_LARGE,
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    TransportError,
)
from atlas_reviewer.quotes import QuoteSource
from atlas_reviewer.retry import RetryingTransport, rate_limited
from atlas_reviewer.review_mode import ENV_MODE_MAX
from atlas_reviewer.review_wide import (
    DEFAULT_REVIEW_WALL_MAX_S,
    ENV_INSTALLATION_CEILING_USD,
    ENV_INSTALLATION_MODE_CAP,
    ENV_INSTALLATION_TIER_FLOOR,
    ENV_INSTALLATION_WALL_S,
    ENV_REPO_CEILING_MAX_USD,
    ENV_REVIEW_WALL_MAX_S,
    InstallationLimits,
    operator_review_wall_max,
)
from atlas_reviewer.runner import CLEANUP_BUDGET_S
from atlas_reviewer.service_status import (
    DEADLINE,
    INTERNAL_ERROR,
    KILLED,
    LIMITS_UNREADABLE,
    SIZE_CAP,
    STAGING_REFUSED,
    SUPERSEDED,
    TENANT_REFUSED,
    reason_class,
)
from atlas_reviewer.tenant_provider import (
    ENV_TENANT_BASE_URL,
    ENV_TENANT_MODEL,
    ENV_TENANT_MODEL_KEY,
    ENV_TENANT_SESSION_HEADER,
    ENV_TENANT_WIRE_MODEL,
    TenantCredentials,
    go_credentials,
)
from atlas_reviewer.tracing import BODIES as OTEL_BODIES_ENV
from atlas_reviewer.tracing import ENDPOINT as OTEL_ENDPOINT_ENV
from atlas_reviewer.tracing import HEADERS as OTEL_HEADERS_ENV
from atlas_reviewer.verdict import parse_status

WEBHOOK_SECRET_ENV = "ATLAS_GITHUB_WEBHOOK_SECRET"
APP_KEY_ENV = "ATLAS_GITHUB_APP_PRIVATE_KEY"
READ_TOKEN_ENV = "ATLAS_GITHUB_INSTALLATION_TOKEN"
# The file a child reads a renewed read-only token from. Set by `child_env`.
READ_TOKEN_FILE_ENV = "ATLAS_GITHUB_INSTALLATION_TOKEN_FILE"
# GitHub's installation tokens last an hour, and a review may run longer.
TOKEN_REFRESH_S = 45 * 60.0
TOKEN_REFRESH_RETRY_S = 60.0
# The operator's model key. The child receives it on the operator path;
# a tenant-path child does not (`child_env` drops it), because the
# operator's key must never be available to a tenant review.
MODEL_KEY_ENV = "ATLAS_OPENROUTER_API_KEY"
# The child reviews with a read-only installation token. The App private
# key stays in the parent, so the child cannot mint a write token.
# The three sets below are what passes through to the child. Everything else
# the parent holds stays there. A review on a worker Machine (D1230) gets the
# service's own values of `CHILD_SETTINGS` with its inputs (#1473), so the set
# a new name joins also says whether it is sent. A name that can hold a
# credential belongs in `_CHILD_SECRETS`, which is never sent.
#
# What describes the Machine the child runs on: a worker keeps its own.
_CHILD_MACHINE = frozenset(
    {
        "PATH",
        "HOME",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TMPDIR",
        "TEMP",
        "TMP",
        "PYTHONPATH",
        "PYTHONUNBUFFERED",
        "PYTHONIOENCODING",
        "PYTHONHASHSEED",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        # The path of the toolchain archive the setup phase may use (#819).
        "ATLAS_TOOLCHAIN_ARCHIVE",
        # The app name Fly gives each Machine, which the review's OpenRouter
        # calls name when `ATLAS_DEPLOY_ENV` is unset (D1253).
        FLY_APP_NAME,
    }
)
# Credentials, and what travels with one. A worker has its own Sprites tokens
# and collector headers; the rest reach it as named fields of its run inputs.
_CHILD_SECRETS = frozenset(
    {
        MODEL_KEY_ENV,
        "ATLAS_SPRITES_TOKEN",
        "ATLAS_SPRITES2_TOKEN",
        READ_TOKEN_ENV,
        # The tenant-supplied model credentials (config slice S10): the
        # key is the one credential variable the allowlist gains, the
        # way the operator key above is held; the endpoint base URL and
        # the chosen model are settings. The three travel together only
        # on a tenant-path run, where `child_env` also drops the
        # operator's key, so the two paths never share a child env.
        ENV_TENANT_MODEL_KEY,
        ENV_TENANT_BASE_URL,
        ENV_TENANT_MODEL,
        ENV_TENANT_WIRE_MODEL,
        ENV_TENANT_SESSION_HEADER,
        # Which operator funding source this child was pinned to (D94),
        # and whether that source is BYOK. Settings, not credentials:
        # the key itself arrives in the operator key variable above.
        ENV_FUNDING_SOURCE,
        ENV_FUNDING_BYOK,
        # The headers value carries the trace collector's credential, which
        # is why it is registered with the parent's scrubber
        # (`credentials.secret_values`) and never logged.
        OTEL_HEADERS_ENV,
    }
)
# Settings, none a credential.
CHILD_SETTINGS = frozenset(
    {
        # The org-level CI-bypass setting (D1301): `never` must reach the
        # review that reads it.
        "ATLAS_ORG_CI_BYPASS",
        # The operator's off switch for the dependency advisory lookup
        # (D1321): a setting, and the only way to stop every repo's pinned
        # package names from reaching the OSV database.
        "ATLAS_DEPENDENCY_ADVISORIES",
        # Which deployment the review's OpenRouter calls name (D1253).
        ENV_DEPLOY_ENV,
        # The Sprites 2 beta selection (D1070): the backend is a setting,
        # the beta organization's token its credential -- both must reach
        # the child, or a sprites2 deployment's reviews fall back to
        # Sprites 1 and fail demanding a token it does not hold.
        "ATLAS_SPRITES_BACKEND",
        ENV_MODEL,
        # The fast and strong tiers' models (D1172): settings, like the
        # standard model above. The child picks the tier.
        ENV_MODEL_FAST,
        ENV_MODEL_STRONG,
        # D1177: the operator's wall factors for those two tiers.
        ENV_FAST_WALL_FACTOR,
        ENV_STRONG_WALL_FACTOR,
        # D1303: the operator's maximum review mode; the child picks the mode.
        ENV_MODE_MAX,
        ENV_PROVIDERS,
        ENV_ALLOW_SAFETY_RETENTION,
        ENV_REQUIRE_ZDR,
        ENV_KEY_CEILING_USD,
        # The per-tenant bound the child clamps a repo-raised ceiling with
        # (config slice S9): a setting, not a credential.
        ENV_REPO_CEILING_MAX_USD,
        # The longest size-scaled review wall (D1163): a setting too.
        ENV_REVIEW_WALL_MAX_S,
        # The execution tools' per-process test clock (D80's 2026-11-26
        # environment update): a setting, not a credential; the child's
        # run_bridge applies it to `run_tests` and `mutate`.
        "ATLAS_TEST_TIMEOUT_S",
        # The operator's pre-approved test commands (D1278): a setting.
        ENV_PREAPPROVED_TEST_COMMANDS,
        # The source tree's size limits (`source_limits`): the archive
        # cap and the unpack caps, settings a deployment raises for
        # larger repositories, not credentials.
        "ATLAS_MAX_ARCHIVE_BYTES",
        "ATLAS_MAX_UNPACKED_BYTES",
        "ATLAS_MAX_MEMBERS",
        # Which lenses the controller's mutant pre-pass runs for (D80's
        # 2026-11-26 sweep): a setting, not a credential; empty disables.
        "ATLAS_SWEEP_LENSES",
        # The opt-in byte bound on one lens pass over a huge diff (D1302):
        # a setting, not a credential; 0 or unset leaves passes unbounded.
        "ATLAS_LENS_PASS_BYTES",
        # The opt-in page-mask cap (D1302), likewise a setting.
        "ATLAS_PAGE_MASK_TOKENS",
        # Review settings the child reads that were missing here, so a
        # value set on the service never reached the review (D1323). All
        # are settings, none a credential, and each one's unset default is
        # what the child already used.
        # The doc-claims lens's first-pass byte bound (D1284).
        "ATLAS_DOC_CLAIMS_PASS_BYTES",
        # The merge step's tool-turn budget.
        "ATLAS_MERGE_TOOL_TURNS",
        # The opt-in diff link map (D1280).
        "ATLAS_TOUCH_MAP",
        # The Sprites running cap and its headroom, read by the child's
        # Sprite gate.
        "ATLAS_SPRITES_RUNNING_LIMIT",
        "ATLAS_SPRITES_HEADROOM",
        # The OpenInference export settings (D105's stack): when the
        # operator sets them, an agentic review exports its spans to the
        # Phoenix endpoint. The endpoint and the bodies flag are
        # settings; the headers value is a credential (`_CHILD_SECRETS`).
        OTEL_ENDPOINT_ENV,
        OTEL_BODIES_ENV,
    }
    # The agentic limits (D68's per-lens knobs and the per-review dollar
    # ceiling included) ride along in both modes: the agentic child reads
    # them, and the one-shot `review` command ignores variables it does
    # not read, so passing them costs it nothing. They are settings, not
    # credentials.
    | set(AGENTIC_LIMIT_ENV.values())
)
_CHILD_ALLOWED = _CHILD_MACHINE | _CHILD_SECRETS | CHILD_SETTINGS
# Every other `ATLAS_*` name the package reads, and why the review child
# does not get it (D1323). `test_child_env_settings` fails when a new name
# is in neither this map nor `_CHILD_ALLOWED`, so each new setting gets a
# decision instead of being stripped silently.
CHILD_WITHHELD: dict[str, str] = {
    # Credentials and identity the parent keeps.
    "ATLAS_GITHUB_APP_ID": "the parent mints the child's read token",
    "ATLAS_GITHUB_APP_PRIVATE_KEY": "the child must not mint a write token",
    "ATLAS_GITHUB_APP_SLUG": "the parent posts the review",
    "ATLAS_GITHUB_INSTALLATION_ID": "the parent mints the child's read token",
    "ATLAS_GITHUB_WEBHOOK_SECRET": "webhook verification is the parent's",
    "ATLAS_INSTALLATION_STORE_KEY": "the parent reads the installation store",
    "ATLAS_WORKER_FLY_TOKEN": "the parent starts worker Machines",
    # Funding: the parent picks a source and passes only its key and name.
    "ATLAS_FUNDING_": "prefix of the operator keys; the parent picks one",
    "ATLAS_FUNDING_SOURCES": "the parent picks the source",
    "ATLAS_TENANT": "prefix check in funding, not a setting",
    "ATLAS_AUDIT_": "prefix of the repo-audit planner settings; the planner runs in the parent or the audit-plan command, not a review child",
    "ATLAS_SELF_TEST_MODEL_KEYS": "the service sets it on the self-test child only",
    "ATLAS_GITHUB_INSTALLATION_TOKEN_FILE": "set by child_env",
    # Set by `child_env` from the installation store, never passed raw.
    "ATLAS_INSTALLATION_REVIEW_CEILING_USD": "set by child_env",
    "ATLAS_INSTALLATION_REVIEW_WALL_S": "set by child_env",
    "ATLAS_INSTALLATION_MODEL_TIER_FLOOR": "set by child_env",
    "ATLAS_INSTALLATION_REVIEW_MODE_CAP": "set by child_env",
    "ATLAS_INSTALLATION_RETENTION_DAYS": "the parent prunes the store",
    # The service process's own settings.
    "ATLAS_ALLOW_LIVE_INFERENCE": "the parent's gate on starting reviews",
    "ATLAS_COORDINATOR_URL": "a worker's address for the service",
    "ATLAS_JOB_INPUTS_PORT": "the service's job-inputs listener",
    "ATLAS_MACHINES_API": "the parent starts worker Machines",
    "ATLAS_WORKER_APP": "the parent starts worker Machines",
    "ATLAS_QUEUE_BACKEND": "the parent's queue",
    "ATLAS_REPO_DAILY_BUDGET_USD": "the parent admits reviews",
    "ATLAS_REVIEWER_STATE_DIR": "the child gets --state-dir instead",
    "ATLAS_REVIEW_COMMAND_LOGIN": "the parent admits reviews",
    "ATLAS_REVIEW_CONCURRENCY": "the parent schedules reviews",
    "ATLAS_REVIEW_DISPATCH": "the parent schedules reviews",
    "ATLAS_REVIEW_REPOS": "the parent admits reviews",
    "ATLAS_REVIEW_REQUEST_LOGINS": "the parent admits reviews",
    "ATLAS_SELF_TEST_FIRST_DELAY_S": "the parent's self-test",
    "ATLAS_SELF_TEST_INTERVAL_S": "the parent's self-test",
    "ATLAS_SERVICE_DEADLINE_S": "the parent's wall around the child",
    "ATLAS_SERVICE_HOST": "the parent's listener",
    "ATLAS_SERVICE_INBOX": "the parent's inbox",
    "ATLAS_SERVICE_MODE": "the parent picks the child's command",
    "ATLAS_SERVICE_PORT": "the parent's listener",
    "ATLAS_SERVICE_PROVIDER": "the parent picks the provider",
    "ATLAS_SERVICE_REDELIVER": "the parent's webhook redelivery",
    "ATLAS_HEAD_CHANGE_POLICY": "the parent cancels on a new head",
    "ATLAS_HEAD_CHANGE_CANCEL_FRACTION": "the parent cancels on a new head",
    # Not read by a service review at all.
    "ATLAS_PROBE_CEILING_USD": "the probe-runner command only",
    # Withheld on purpose: passing these would start the sweep-order
    # model's calls in service reviews, which bill credit rather than the
    # BYOK allowance. Passing them is the operator's decision.
    "ATLAS_SWEEP_ORDER_MODEL": "would start credit-billed calls",
    "ATLAS_SWEEP_ORDER_PROVIDER": "goes with ATLAS_SWEEP_ORDER_MODEL",
    "ATLAS_SWEEP_ORDER_KEEP": "goes with ATLAS_SWEEP_ORDER_MODEL",
}

# The parent stops the child after this long even if the child is still
# running. The controller has its own shorter caps; this is the wall
# around a child that never hits them. ATLAS_SERVICE_DEADLINE_S raises or
# lowers it between these bounds: an agentic review of a slower model can
# need more than the one-shot budget, and a value below a minute cannot
# even start a runner. The default follows the mode: oneshot keeps this
# figure; agentic defaults to the bound's ceiling, because there the
# parent deadline is a backstop -- the child's own derived wall and D68's
# dollar ceiling are the real limits (`service_deadline`).
REVIEW_DEADLINE_S = 1200.0
SERVICE_DEADLINE_ENV = "ATLAS_SERVICE_DEADLINE_S"
MIN_SERVICE_DEADLINE_S = 60.0
MAX_SERVICE_DEADLINE_S = 14400.0
_SERVICE_MODES = ("agentic", "oneshot")
SERVICE_MODE_ENV = "ATLAS_SERVICE_MODE"
MODE_AGENTIC = "agentic"
MODE_ONESHOT = "oneshot"
DEFAULT_SERVICE_MODE = MODE_AGENTIC
# Not an exit code: a process returns 0 to 255, or a killing signal's number
# below zero, and SIGHUP's is -1.
_DEADLINE_EXIT = -1000
# The CLI's review exits. 4 is incomplete file coverage and 5 is a finished
# review that requests changes. Both still wrote a draft.
POSTABLE_EXITS = frozenset({0, 4, 5})
# The child's exits that name their cause. No other exit does: a boundary
# error (3) can be any failed call. The kill is one this process did not
# send: its own follow a deadline or a cancel, which answer first.
_EXIT_REASONS = {
    EXIT_HEAD_MOVED: SUPERSEDED,
    EXIT_SOURCE_REFUSED: STAGING_REFUSED,
    EXIT_SOURCE_TOO_LARGE: SIZE_CAP,
    -signal.SIGKILL: KILLED,
}
# ``CLEANUP_BUDGET_S`` is how long a destroy may start new Sprites calls.
# One call can still be in flight, and ``SpritesClient`` bounds that call
# at 30 seconds. SIGKILL before both have elapsed leaves the Sprite up.
_SPRITE_CALL_S = 30.0
CLEANUP_WAIT_S = CLEANUP_BUDGET_S + _SPRITE_CALL_S
_KILL_WAIT_S = 5.0
# How long a stop waits for the worker threads: a cancelled review's thread
# waits out both of the above (`_stop`) and then writes the review's last log
# lines, before the service closes its log.
STOP_WAIT_S = CLEANUP_WAIT_S + _KILL_WAIT_S + 5.0
# The review child's scheduling niceness. The webhook handler shares the
# Machine's one shared vCPU with every running review child. Two
# concurrent reviews starved it until a comment's head read overran its
# budget and the `/atlas review` request was dropped (2026-12-10). At
# the parent's niceness plus 10 the kernel's fair scheduler weights a child at about a tenth of
# the parent, so the parent's handler threads win the CPU when both are
# runnable, and an idle parent costs a review nothing. Processes the child
# starts, the agentic lens workers included, inherit the value.
CHILD_NICE = 10
# What the parent's deadline must leave after the review's wall, configured
# or size-scaled (D1163): at the wall the child still has to end its lenses and write
# its draft before it exits, and a wall equal to the deadline races the
# SIGTERM. The figure is the cleanup wait, the one measured bound this
# module has for a child winding down; how long a draft takes after a
# wall stop was not measured.
WALL_CAP_HEADROOM_S = CLEANUP_WAIT_S
_QUOTED = re.compile(r"`(\"(?:\\.|[^\"\\])*\")`")

Popen = Callable[..., Any]
Sleeper = Callable[[float], None]


class RunSecrets:
    """The credentials the review runs resolved from the installation
    store (config slice S10), registered for the parent's scrubber.

    The child's stderr tail lands in the run's error string and, from
    there, on the `review failed` telemetry record. The child scrubs its
    own writes, but the parent's redaction exists precisely to not
    depend on that completeness -- an unhandled traceback, or a future
    child write path that forgets the scrub -- and the tenant key is not
    in the parent's environment (the store resolved it at run time), so
    `credentials.secret_values` cannot see it. A run that resolved tenant
    credentials registers the key here **before the child starts**, and
    the service log's and the poster's redactors read it on every scrub
    from then on. Registered values are never cleared: a key stays a
    value the log must never print after the run that used it, whether
    that run succeeded or failed, and scrubbing a rotated-away key is
    harmless."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: dict[str, None] = {}

    def register(self, *values: str) -> None:
        """Add the run's resolved credentials. A value under eight
        characters is ignored, the way `credentials.secret_values` filters: a short
        string is more likely a test fixture than a key, and redacting a
        short common string would scrub the log's own words."""
        with self._lock:
            for value in values:
                if len(value) >= 8:
                    self._values[value] = None

    def __call__(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._values)


@dataclass(frozen=True)
class RunConfig:
    provider: str
    allow_live_inference: bool
    state_root: Path
    mode: str = DEFAULT_SERVICE_MODE

    def __post_init__(self) -> None:
        if self.mode not in _SERVICE_MODES:
            raise ValueError(
                f"service mode must be {MODE_AGENTIC} or {MODE_ONESHOT}, "
                f"not {self.mode!r}"
            )


def service_mode(env: Mapping[str, str]) -> str:
    """The child command the service runs: ``ATLAS_SERVICE_MODE``, agentic
    when unset. An unknown value raises instead of silently picking one."""
    raw = env.get(SERVICE_MODE_ENV, "")
    if not raw:
        return DEFAULT_SERVICE_MODE
    if raw not in _SERVICE_MODES:
        raise ValueError(
            f"{SERVICE_MODE_ENV} must be {_SERVICE_MODES[0]} or "
            f"{_SERVICE_MODES[1]}, not {raw!r}"
        )
    return raw


def agentic_child_wall_s(env: Mapping[str, str]) -> float:
    """The review wall the agentic child runs on under this configuration:
    the configured ``ATLAS_REVIEW_WALL_S`` (``agentic_config`` reads it;
    D68's derivation raises the multi-lens wall above it, never below it).
    A healthy review always runs at least this long, so it is the floor
    an explicit parent deadline must clear. A limit variable the loader
    refuses is re-raised naming the environment variable, not the
    loader's internal field name."""
    try:
        return load_agentic_limits(env).resolve(cross_limits=False).review_wall_s
    except ValueError as exc:
        raise ValueError(_named_limit_error(exc)) from exc


def _named_limit_error(exc: ValueError) -> str:
    """The loader's messages lead with the limit's field name
    (``review_wall_s must be ...``); the operator set an environment
    variable, so name that."""
    message = str(exc)
    variable = AGENTIC_LIMIT_ENV.get(message.split(" ", 1)[0])
    return f"{variable}: {message}" if variable else message


def service_deadline(
    env: Mapping[str, str], *, mode: str = DEFAULT_SERVICE_MODE
) -> float:
    """The parent's wall clock around one child, in seconds.

    Oneshot keeps the D53 1,200-second default. Agentic defaults to the
    ceiling itself, because there the parent deadline is a backstop, not
    the real limit: the child's own derived wall (D68 raises the
    configured wall to the lens wall times the waves, from a plan the
    picker produces inside the child, where the parent cannot see it) and
    D68's dollar ceiling are what stop a review. A plan's derived wall
    can reach ``ATLAS_LENS_WALL_S`` x ceil(planned / pool); an operator
    who expects such plans sets ``ATLAS_SERVICE_DEADLINE_S`` to cover
    them -- an explicit value less than ``WALL_CAP_HEADROOM_S`` above the
    *configured* child wall refuses at boot, because such a parent wall
    SIGTERMs a healthy review into a silent no-post, and a configured wall
    less than that below the ceiling refuses too, because no in-bounds
    value can cover it. A value outside the
    bounds or not a number raises
    in both modes, so a mistyped setting stops the service instead of
    silently clipping or unbounding every review."""
    raw = env.get(SERVICE_DEADLINE_ENV, "")
    if mode == MODE_AGENTIC:
        # Read the child's wall even when the default does not need it:
        # an invalid limit variable the one-shot child would have ignored
        # is a boot refusal here, with the variable named, not a review
        # that dies at run time. A configured wall the ceiling leaves no
        # headroom above is the same refusal: no deadline value inside the
        # bounds can cover it, so booting would guarantee the silent
        # undercut the refusal below exists to prevent.
        wall = agentic_child_wall_s(env)
        if wall + WALL_CAP_HEADROOM_S > MAX_SERVICE_DEADLINE_S:
            raise ValueError(
                f"ATLAS_REVIEW_WALL_S is {wall:.0f} s, not at least "
                f"{WALL_CAP_HEADROOM_S:.0f} s below the "
                f"{MAX_SERVICE_DEADLINE_S:.0f} s deadline ceiling, so no "
                f"{SERVICE_DEADLINE_ENV} value can cover a review this "
                "child would run; lower ATLAS_REVIEW_WALL_S"
            )
        value = MAX_SERVICE_DEADLINE_S if not raw else _deadline_value(raw)
        if not math.isfinite(value):
            raise ValueError(_deadline_bounds_message(raw))
        if not raw:
            _wall_cap_within(env, value)
            return value
        if value < wall + WALL_CAP_HEADROOM_S:
            raise ValueError(
                f"{SERVICE_DEADLINE_ENV} must be at least "
                f"{WALL_CAP_HEADROOM_S:.0f} s above the agentic child's "
                f"configured review wall ({wall:.0f} s, ATLAS_REVIEW_WALL_S), "
                f"not {raw!r}: a shorter parent wall SIGTERMs a healthy "
                "review and posts no review"
            )
        if value > MAX_SERVICE_DEADLINE_S:
            raise ValueError(_deadline_bounds_message(raw))
        _wall_cap_within(env, value)
        return value
    if not raw:
        return REVIEW_DEADLINE_S
    value = _deadline_value(raw)
    if (
        not math.isfinite(value)
        or not MIN_SERVICE_DEADLINE_S <= value <= MAX_SERVICE_DEADLINE_S
    ):
        raise ValueError(_deadline_bounds_message(raw))
    return value


def _wall_cap_within(env: Mapping[str, str], deadline: float) -> None:
    """Refuse a configured `ATLAS_REVIEW_WALL_MAX_S` that leaves less than
    `WALL_CAP_HEADROOM_S` under the parent's deadline (D1163): a big
    diff's scaled wall would then reach the SIGTERM with no time to write
    a draft, and the review would post nothing. An unset cap is not
    checked here: its default is well under the default deadline, and
    under an explicit lower deadline `child_env` hands the child the
    deadline less the headroom as the cap."""
    if not env.get(ENV_REVIEW_WALL_MAX_S):
        return
    cap = operator_review_wall_max(env)
    if cap + WALL_CAP_HEADROOM_S > deadline:
        raise ValueError(
            f"{ENV_REVIEW_WALL_MAX_S} ({cap:.0f} s) must be at least "
            f"{WALL_CAP_HEADROOM_S:.0f} s below the parent's deadline "
            f"({deadline:.0f} s, {SERVICE_DEADLINE_ENV}): a review that "
            "scales its wall to the deadline is SIGTERMed and posts no review"
        )


def _deadline_value(raw: str) -> float:
    try:
        return float(raw)
    except ValueError:
        raise ValueError(
            f"{SERVICE_DEADLINE_ENV} must be a number of seconds, not {raw!r}"
        ) from None


def _deadline_bounds_message(raw: str) -> str:
    return (
        f"{SERVICE_DEADLINE_ENV} must be between "
        f"{MIN_SERVICE_DEADLINE_S:.0f} and {MAX_SERVICE_DEADLINE_S:.0f} "
        f"seconds, not {raw!r}"
    )


_COST_LINE = re.compile(
    r"Model calls: (\d+); settled: \$([0-9]+(?:\.[0-9]+)?); "
    r"held at reservation: \$([0-9]+(?:\.[0-9]+)?)"
)


def review_cost(report: ReviewReport) -> tuple[int, str, str] | None:
    """The (calls, settled dollars, held dollars) the draft's cost line
    records, or None when none parses -- the cost event then falls back
    to the progress records, and to "unknown" past those. The daily
    ledger records the settled figure. The held figure is a timeout or
    a request written and never answered, and it is not a bill (D93).
    A draft from before this line's shape does not match, so the cost
    event falls back to progress; one deploy ships both."""
    for line in report.cost_lines:
        found = _COST_LINE.search(line)
        if found is not None:
            return int(found.group(1)), found.group(2), found.group(3)
    return None


@dataclass(frozen=True)
class ReviewReport:
    """What a posted review lists, taken from the draft the CLI wrote.
    Posting is not guaranteed: a caller with no publisher sends nothing
    to GitHub. It keeps whatever draft the job already has on disk --
    a child run's own draft, or none at all for a synthetic refusal
    report that a funding selector built without running a child."""

    lenses_run: tuple[str, ...]
    lenses_not_run: tuple[str, ...]
    files_note: str
    files_not_read: tuple[str, ...]
    limit_stops: tuple[str, ...]
    cost_lines: tuple[str, ...]
    recommended_event: str
    findings: tuple[str, ...] = ()
    resolved: tuple[str, ...] = ()
    """A delta review's resolved findings (#702): the draft's
    resolved-section bullets, each the whole line the draft wrote, so the
    posted comment shows what the new commits fixed and why."""
    coverage_gap: str = ""
    """Why the review is incomplete (D1355, D1358): one of
    `notes.COVERAGE_GAPS`, "" when the status line says coverage is
    complete or does not say. An incomplete status line that names no known
    reason reads as `GAP_UNRECORDED`, never as empty."""
    coverage_complete: bool | None = None
    """The draft status line's coverage flag: True when the review read
    every changed file, False when it did not, None when the draft's
    status line does not say (a pre-#702 draft, say). The queue keys the
    follow-up's shape on it (round-5 review of #748): a finished review
    that did not cover the pull request cannot stand in for the files it
    never read, so its follow-up is queued as an ordinary full review,
    not as a delta on top of it."""
    delta_note: str = ""
    """The draft status line's carry-forward note (#702), as the
    coordinator recorded it. The post cites it instead of asserting that
    the earlier findings were carried forward when the note says
    otherwise -- an unreadable round record is not a review with no
    prior findings (round-5 review of #748)."""
    carried_unverified: tuple[str, ...] = ()
    """A delta review's carried findings without a re-anchored, verified
    quote (#702): the draft's carried-section bullets. They are not
    findings, but the post shows them, so a carried finding is never
    silently dropped between the draft and the comment."""
    lens_decisions: tuple[str, ...] = ()
    """A delta review's per-lens decisions (D83): the draft's
    decisions-section bullets -- which lenses the follow-up re-ran and
    which it reused, each with the coordinator's reason -- so the posted
    comment shows the judgment, not only its outcome. Empty on a full
    review."""
    review_error: str = ""
    """The fixed cause a refused key halted the review with (D92), read
    from the draft status line: `model key out of credit` or `model key
    refused`. Non-empty means the post is the error that cause names, not
    a review -- no findings section, no coverage claim. Empty on every
    review that ran on a served key."""
    trace_id: str = ""
    """The run's trace id, from the draft status line, when the review ran
    traced (issue #926): the one handle a posted comment may carry to look
    the run up by, in place of the failure text it must not carry."""
    notes: tuple[str, ...] = ()
    """What the review did with the repo's settings (#1415), from the draft
    status line's `settings_notes`: controller text, bounded in count and
    length. Empty on a draft from before the field existed."""
    merge_verdict: Mapping[str, object] | None = None
    """The draft status line's rule-based `merge_verdict` (D1326), present
    only when the repo opted in. The poster publishes it as a commit
    status after the review lands; it validates the value first."""
    lens_summaries: tuple[Mapping[str, str | int], ...] = ()
    """One record per lens run, from the draft status line's
    `lens_summary` (D1105): the state, the attempt, turn and tool-call
    counts, the nudge and cause labels, the limit that stopped it and the
    masking record. The service logs each as a `lens summary` line, so a
    finished review keeps its per-lens record after its run directory is
    removed. Empty on a draft from before the field existed."""
    secrets: tuple[str, ...] = ()
    """The possible committed secrets the controller's scan found in the
    pull request's diff (D33, issue #1417): the draft's bullets, which name
    path, line and pattern, never the value. A hit the lenses' tools met
    in code the diff does not show stays in the draft."""


@dataclass(frozen=True)
class ReviewRun:
    ok: bool
    report: ReviewReport | None = None
    error: str = ""
    reason: str = field(default="", kw_only=True)
    """Why a run that is not ok stopped, as one of `service_status`'s
    classes, set where the failure is made. The pull request is told this
    and never ``error``, which can hold the child's own output."""
    sprites_failures: tuple[dict[str, Any], ...] = ()
    """The review child's own Sprites failure events, read back from its
    events file after the run and relayed into the service log by the
    worker: every failed Sprites call with the endpoint, status, request
    id, attempt and latency that names it, whatever the review's exit
    was. Fly's own log retention keeps about a minute, so this relay --
    into the service JSONL and stderr, on the volume -- is what makes an
    incident reconstructible after the fact."""
    stderr_tail: str = ""
    """The end of what this run's child wrote to stderr, set when a child
    was started and nothing of its review is posted (#1378), and when it
    exited cleanly and wrote a draft in which no lens ran. Such a review
    posts as incomplete with nothing in the draft saying why. Either way the
    run directory is dropped, and the worker relays this tail into the
    service log so the operator reads the cause there."""
    events_trail: tuple[dict[str, Any], ...] = ()
    """The tail of the review child's own event trail for this run, set
    on the same cases as `stderr_tail`: a child that finishes clean and
    silent with no lens run says why only in its events file. Each entry
    is one event cut to its scalar fields, oldest first, the last progress
    record among them, so the log says how far a stopped review was."""


def run_dir(root: Path, event: PrEvent) -> Path:
    repo = event.repo.replace("/", "-")
    return root / "runs" / f"{repo}-{event.pr_number}-{event.head_sha}"


def round_log_path(root: Path, event: PrEvent) -> Path:
    """The per-pull-request round log (D74), keyed by repository and PR
    number -- not by head SHA -- so a later head of the same pull request
    reads the earlier rounds. The repository key is casefolded to match
    the reader's case-insensitive record key, so a case-only repository
    rename keeps the log instead of silently starting a fresh one. It
    lives outside the per-head run
    directory, on the volume, and survives the run directory's removal.
    The name flattens the repository the way `run_dir` does."""
    repo = event.repo.casefold().replace("/", "-")
    return root / "rounds" / f"{repo}-{event.pr_number}.jsonl"


def review_argv(
    config: RunConfig,
    directory: Path,
    event: PrEvent,
    *,
    tenant: TenantCredentials | None = None,
) -> list[str]:
    """The child command the mode names: ``agentic-review`` by default,
    the one-shot ``review`` in oneshot mode. Both take the same
    ``--event``, ``--out``, ``--events`` and ``--provider`` wiring. The
    agentic child also takes the per-pull-request ``--round-log`` (D74):
    the child cannot derive it, because its ``--state-dir`` is the
    per-head run directory's. A tenant-path run (config slice S10)
    passes ``--provider tenant`` and implies live inference: the
    installation's own endpoint is the live call, on its own key."""
    argv = [
        sys.executable,
        "-m",
        "atlas_reviewer",
        "--state-dir",
        str(directory / "state"),
        "review" if config.mode == MODE_ONESHOT else "agentic-review",
        "--event",
        str(directory / "event.json"),
        "--out",
        str(directory / "draft.md"),
        "--events",
        str(directory / "events.jsonl"),
        "--provider",
        "tenant" if tenant is not None else config.provider,
    ]
    if config.mode == MODE_AGENTIC:
        argv += ["--round-log", str(round_log_path(config.state_root, event))]
    if tenant is not None or (
        config.provider == "openrouter" and config.allow_live_inference
    ):
        argv.append("--allow-live-inference")
    return argv


def _deadline_wall_cap(env: Mapping[str, str]) -> str:
    """The cap the child's size-scaled wall gets from the parent's own
    deadline (D1163), or "" when none is needed. The operator set a
    parent wall that does not leave `WALL_CAP_HEADROOM_S` above the
    default cap and named no cap of their own: the cap is then the
    deadline less the headroom, so a big diff cannot scale a review up to
    the SIGTERM. The cap bounds only the size's raise, so a figure below
    the configured wall lowers nothing. A deadline that is not a number
    is the boot check's to refuse, not this function's."""
    raw = env.get(SERVICE_DEADLINE_ENV, "")
    if not raw or env.get(ENV_REVIEW_WALL_MAX_S):
        return ""
    try:
        deadline = float(raw)
    except ValueError:
        return ""
    cap = deadline - WALL_CAP_HEADROOM_S
    if not math.isfinite(cap) or cap >= DEFAULT_REVIEW_WALL_MAX_S:
        return ""
    return f"{max(cap, 1.0):.0f}"


def child_env(
    env: Mapping[str, str],
    *,
    token: str = "",
    token_file: Path | None = None,
    tenant: TenantCredentials | None = None,
    funding: FundingChoice | None = None,
    installation: InstallationLimits | None = None,
) -> dict[str, str]:
    """The review process gets only ``_CHILD_ALLOWED``. ``token`` is a
    read-only installation token, when the parent minted one, and
    ``token_file`` the path its renewals are written to. A
    tenant-path run (config slice S10) adds the installation's own
    endpoint credentials and **drops the operator's key**: the tenant
    child has no use for it, and the two paths never share a child
    environment. An operator funding choice (D94) overlays the one key
    and the route the child already reads, and names the source. A
    tenant run drops that name too: the installation's review never
    sees which operator key the parent holds.

    ``installation`` (D1169) is the installation's review-limit
    defaults, read from the installation store for this run. They are
    set here and are not in ``_CHILD_ALLOWED``: a value in the parent's
    own environment is not the installation's and does not pass."""
    cleaned = {key: value for key, value in env.items() if key in _CHILD_ALLOWED}
    capped = _deadline_wall_cap(env)
    if capped:
        cleaned[ENV_REVIEW_WALL_MAX_S] = capped
    if installation is not None:
        cleaned.update(_installation_env(installation))
    # The image starts as root, so HOME can still be /root after the
    # uid drop. The child must not inherit a home it cannot write.
    if cleaned.get("HOME") == "/root":
        cleaned["HOME"] = "/home/atlas"
    if token:
        cleaned[READ_TOKEN_ENV] = token
        if token_file is not None:
            cleaned[READ_TOKEN_FILE_ENV] = str(token_file)
    # Only an operator funding choice below names a source.
    cleaned.pop(ENV_FUNDING_SOURCE, None)
    cleaned.pop(ENV_FUNDING_BYOK, None)
    if tenant is not None:
        cleaned.pop(MODEL_KEY_ENV, None)
        cleaned.update(_tenant_env(tenant))
    elif funding is not None:
        cleaned.update(_funding_env(funding))
    return cleaned


def _installation_env(installation: InstallationLimits) -> dict[str, str]:
    """The names for the limits the installation set (D1169). An unset
    limit has no name."""
    ceiling, wall_s = installation.ceiling, installation.wall_s
    values = {
        ENV_INSTALLATION_CEILING_USD: (
            None if ceiling is None else format(ceiling, "f")
        ),
        ENV_INSTALLATION_WALL_S: None if wall_s is None else format(wall_s, "f"),
        ENV_INSTALLATION_TIER_FLOOR: installation.tier_floor,
        ENV_INSTALLATION_MODE_CAP: installation.mode_cap,
    }
    return {name: value for name, value in values.items() if value is not None}


def _tenant_env(tenant: TenantCredentials) -> dict[str, str]:
    """The installation's own endpoint, as the child reads it."""
    env = {
        ENV_TENANT_MODEL_KEY: tenant.key,
        ENV_TENANT_BASE_URL: tenant.base_url,
        ENV_TENANT_MODEL: tenant.model,
    }
    if tenant.wire_model:
        env[ENV_TENANT_WIRE_MODEL] = tenant.wire_model
    if tenant.session_header:
        env[ENV_TENANT_SESSION_HEADER] = "true"
    return env


def _funding_env(funding: FundingChoice) -> dict[str, str]:
    """The operator source the review was pinned to, as the child reads
    it (D94)."""
    return {
        MODEL_KEY_ENV: funding.key,
        ENV_PROVIDERS: ",".join(funding.providers),
        ENV_REQUIRE_ZDR: "true" if funding.require_zdr else "false",
        ENV_KEY_CEILING_USD: format(funding.key_ceiling_usd, "f"),
        ENV_FUNDING_SOURCE: funding.name,
        ENV_FUNDING_BYOK: "true" if funding.byok else "false",
    }


def sent_settings(env: Mapping[str, str]) -> dict[str, str]:
    """The service's settings a worker's child must run on (#1473): what a
    child of the service itself would get, less the Machine's own names and
    every credential. A trace endpoint with a query string or a user name is
    left out, since either can hold a key; a worker then needs its own."""
    sent = {k: v for k, v in child_env(env).items() if k in CHILD_SETTINGS}
    if {"?", "@"} & set(sent.get(OTEL_ENDPOINT_ENV, "")):
        del sent[OTEL_ENDPOINT_ENV]
    return sent


def make_runner(
    config: RunConfig,
    env: Mapping[str, str],
    *,
    popen: Popen = subprocess.Popen,
    sleeper: Sleeper = time.sleep,
    deadline_s: float = REVIEW_DEADLINE_S,
    clock: Callable[[], float] = time.monotonic,
    read_token: Callable[[Mapping[str, str], PrEvent], tuple[str, str]] | None = None,
    tenant_source: Callable[[], TenantCredentials | None] | None = None,
    tenant_secrets: RunSecrets | None = None,
    limits_source: Callable[[], InstallationLimits] | None = None,
    refresh_token: Callable[[Mapping[str, str], PrEvent], tuple[str, str]]
    | None = None,
    token_refresh_s: float = TOKEN_REFRESH_S,
) -> Callable[[PrEvent, threading.Event], ReviewRun]:
    """``tenant_source`` (config slice S10) resolves the installation's
    own endpoint credentials at run time -- fresh, so a rotation between
    queueing and running lands. It returns None for the operator path
    and raises `InstallationStoreError` for a store it cannot read or a
    consent that is not acknowledged: either way the review fails with
    the failure named and **never falls back to the operator key** --
    a store this parent cannot read might hold credentials, and the
    routing rule does not guess.

    ``limits_source`` (D1169) resolves the installation's review-limit
    defaults the same way, fresh at run time. A store it cannot read
    fails the review with the failure named: an unreadable store is not
    evidence that the installation set no limit.

    ``refresh_token`` mints the read-only token a long review goes on with
    (issue #1391); without one, ``read_token`` is asked again."""
    mint = read_token or _read_token
    remint = refresh_token or mint

    def run(event: PrEvent, cancel: threading.Event) -> ReviewRun:
        if tenant_source is not None:
            try:
                tenant = tenant_source()
            except InstallationStoreError as exc:
                return ReviewRun(
                    False,
                    error=f"the tenant path refused: {exc}",
                    reason=TENANT_REFUSED,
                )
        else:
            tenant = None
        # An OpenCode Go funding choice runs on the tenant-endpoint client
        # with the operator's own key; an installation's credentials win.
        chosen = active_choice.get()
        if tenant is None and chosen is not None:
            tenant = go_credentials(chosen)
        installation: InstallationLimits | None = None
        if limits_source is not None:
            try:
                installation = limits_source()
            except InstallationStoreError as exc:
                return ReviewRun(
                    False,
                    error=f"the installation's review limits could not be read: {exc}",
                    reason=LIMITS_UNREADABLE,
                )
        if tenant is not None and tenant_secrets is not None:
            # Registered before the child starts, so the parent's
            # scrubber knows the key from the first byte the child
            # writes -- the child's own scrubbing is a defense the
            # parent's does not assume (r1 review of #776, Major 1).
            tenant_secrets.register(tenant.key)
        directory = run_dir(config.state_root, event)
        make_private_dirs(directory)
        draft_path = directory / "draft.md"
        # A stopped attempt of this head keeps its directory. Its draft is
        # not this run's result (issue #1379).
        draft_path.unlink(missing_ok=True)
        _write_event(directory / "event.json", event)
        stderr_path = directory / "stderr.txt"
        events = directory / "events.jsonl"
        event_files = (events.with_name(events.name + ".1"), events)
        # The relay's anchor, recorded before the child starts: the byte
        # size each events file already stood at. An append-only file's
        # failures after this offset are this run's own; everything
        # before it belongs to an earlier attempt of the same head.
        offsets = launch_offsets(*event_files)
        trace = RunTrace(directory)
        argv = review_argv(config, directory, event, tenant=tenant)
        token, mint_error = mint(env, event)
        if mint_error:
            # `mint`'s own fixed texts, never the child's.
            return ReviewRun(False, error=mint_error, reason=reason_class(mint_error))
        token_file = directory / "read-token"
        with _renewed_token(
            token_file,
            (lambda: remint(env, event)) if token else None,
            refresh_s=token_refresh_s,
        ):
            code = run_process(
                argv,
                child_env(
                    env,
                    token=token,
                    token_file=token_file,
                    tenant=tenant,
                    funding=None if tenant is not None else active_choice.get(),
                    installation=installation,
                ),
                cancel,
                stderr_path,
                popen=popen,
                sleeper=sleeper,
                deadline_s=deadline_s,
                clock=clock,
            )
        failures = sprites_failures(*event_files, start_offsets=offsets)
        return _outcome(code, cancel.is_set(), draft_path, config.mode, trace, failures)

    return run


def _outcome(
    code: int | None,
    cancelled: bool,
    draft_path: Path,
    mode: str,
    trace: RunTrace,
    failures: tuple[dict[str, Any], ...],
) -> ReviewRun:
    """What the ended child's exit code and draft come to."""

    def stopped(error: str, reason: str) -> ReviewRun:
        run = ReviewRun(False, error=error, reason=reason, sprites_failures=failures)
        return trace.explain(run)

    if code == _DEADLINE_EXIT:
        return stopped("review deadline", DEADLINE)
    if code is None or cancelled:
        return stopped("superseded", SUPERSEDED)
    if code not in POSTABLE_EXITS:
        return stopped(
            f"review exited {code}: {trace.stderr_tail()}",
            _EXIT_REASONS.get(code, INTERNAL_ERROR),
        )
    if not draft_path.is_file():
        return stopped(
            f"review exited {code} without a draft: {trace.stderr_tail()}",
            INTERNAL_ERROR,
        )
    try:
        draft = draft_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return stopped(
            f"could not read the draft: {type(exc).__name__}", INTERNAL_ERROR
        )
    try:
        report = summarize_draft(draft, expect=mode)
    except Exception as exc:  # noqa: BLE001 -- a draft this service cannot read must not post
        return stopped(
            f"draft parse failed: {type(exc).__name__}: {exc}; "
            f"stderr: {trace.stderr_tail()}",
            INTERNAL_ERROR,
        )
    return trace.explain(ReviewRun(True, report, sprites_failures=failures))


@contextmanager
def _renewed_token(
    path: Path,
    remint: Callable[[], tuple[str, str]] | None,
    *,
    refresh_s: float = TOKEN_REFRESH_S,
    retry_s: float = TOKEN_REFRESH_RETRY_S,
) -> Iterator[None]:
    """While the child runs, write a new read-only token to ``path`` before
    the one it holds expires (issue #1391). The App key stays here. A renewal
    that fails is logged and tried again; the child then keeps the token it
    has, and its late reads are refused as before. The file is private,
    replaced whole, and removed when the child has ended; one an earlier
    attempt left behind holds an old token, so it goes first."""
    path.unlink(missing_ok=True)
    if remint is None:
        yield
        return
    ended = threading.Event()
    writing = threading.Lock()

    def renew() -> None:
        wait, said = refresh_s, ""
        while not ended.wait(wait):
            try:
                token, error = remint()
                error = error or ("" if token else "no token was minted")
                if not error:
                    with writing:
                        if ended.is_set():
                            return
                        _write_private(path, token)
            except Exception as exc:  # noqa: BLE001 -- the review goes on without it
                error = type(exc).__name__
            wait = min(retry_s, refresh_s) if error else refresh_s
            if error and error != said:
                print(
                    "atlas-reviewer: a running review's read token was not "
                    f"renewed, so its reads fail once it expires: {error}",
                    file=sys.stderr,
                )
            said = error

    threading.Thread(target=renew, name="read-token", daemon=True).start()
    try:
        yield
    finally:
        with writing:
            ended.set()
            for left in (path, _unfinished(path)):
                with suppress(OSError):
                    left.unlink()


def _unfinished(path: Path) -> Path:
    return path.with_name(path.name + ".new")


def _write_private(path: Path, text: str) -> None:
    fresh = _unfinished(path)
    fresh.unlink(missing_ok=True)
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(fresh, path)


def run_process(
    argv: Sequence[str],
    env: Mapping[str, str],
    cancel: threading.Event,
    stderr_path: Path,
    *,
    popen: Popen = subprocess.Popen,
    sleeper: Sleeper = time.sleep,
    poll_s: float = 0.05,
    deadline_s: float = REVIEW_DEADLINE_S,
    clock: Callable[[], float] = time.monotonic,
) -> int | None:
    """The child's exit code, None when ``cancel`` stopped it, or
    ``_DEADLINE_EXIT`` when ``deadline_s`` passed."""
    fd = os.open(stderr_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    handle = os.fdopen(fd, "ab")
    try:
        proc = popen(
            list(argv),
            env=dict(env),
            stdout=subprocess.DEVNULL,
            stderr=handle,
        )
        lower_priority(proc)
        started = clock()
        while True:
            if cancel.is_set():
                _stop(proc)
                return None
            if clock() - started >= deadline_s:
                _stop(proc)
                return _DEADLINE_EXIT
            code = proc.poll()
            if code is not None:
                return code
            sleeper(poll_s)
    finally:
        handle.close()


def summarize_draft(draft: str, *, expect: str | None = None) -> ReviewReport:
    """Lenses, coverage, limit rows, cost lines and verified findings from
    a controller draft.

    The one-shot draft does not list every path a model call saw. The
    files section is the controller's coverage note, plus any path the
    draft's opening warning quotes as not reviewed in full. An agentic
    draft -- its status line says ``"mode": "agentic"`` -- carries the
    same report from its own sections: the selection's NOT RUN bullets
    and the attestation-ledger lens lines, the status line's coverage
    counts and limit stop, the context omissions, the verified-findings
    bullets, and the model-usage line.

    ``expect`` is the service mode that ran the child. A draft whose
    status line disagrees with it -- an agentic child's draft with no
    mode field, or a one-shot draft under an agentic parent -- is a
    labeled parse failure, never a silent parse as the other mode's
    shape (the version-skew shape: only a mismatched parent/child pair
    produces it, and one deploy ships them together).
    """
    status = parse_status(draft) or {}
    if status.get("mode") == "agentic":
        if expect == MODE_ONESHOT:
            raise DraftParseError(
                "the draft is an agentic draft but the service ran oneshot"
            )
        return _agentic_report(draft, status)
    if expect == MODE_AGENTIC:
        raise DraftParseError(
            "the draft has no agentic status line; the child and the "
            "service disagree about the service mode"
        )
    return _oneshot_report(draft, status)


class DraftParseError(ValueError):
    """A draft the service cannot map to a report for the mode it ran."""


def _status_flag(status: Mapping[str, object], key: str) -> Any:
    """The status field only when it has the type the field promises:
    a draft the coordinator did not write yields None/empty, not a
    guess."""
    value = status.get(key)
    if key == "coverage_complete":
        return value if isinstance(value, bool) else None
    return value if isinstance(value, str) else ""


REVIEW_ERROR_CAUSES = frozenset({KEY_OUT_OF_CREDIT, KEY_AUTH_REFUSED})
# The notice grammar lives in funding.py. A cause is one of the two
# fixed key causes or `UNAVAILABLE_CAUSE`. Anything else, including a
# key, stays out of a post.
_NOTICE_TAILS = frozenset({KEY_OUT_OF_CREDIT, KEY_AUTH_REFUSED, UNAVAILABLE_CAUSE})


def known_review_error(value: str) -> bool:
    """True when `value` is a cause this service may post: one of the two
    fixed key causes, or the selector's exhaustion notice and nothing
    else. A raw key, a notice whose tail is a key, and any other string
    are unknown."""
    if value in REVIEW_ERROR_CAUSES:
        return True
    if not value.startswith(NOTICE_PREFIX):
        return False
    parts = value[len(NOTICE_PREFIX) :].split(NOTICE_SEPARATOR)
    if not parts or any(part == "" for part in parts):
        return False
    for part in parts:
        name, sep, cause = part.partition(NOTICE_CAUSE_MARK)
        if (
            sep != NOTICE_CAUSE_MARK
            or SOURCE_NAME.fullmatch(name) is None
            or cause not in _NOTICE_TAILS
        ):
            return False
    return True


def _review_error(status: Mapping[str, object]) -> str:
    """The draft's refused-key cause (D92), typed: the two fixed causes
    read, and so does the selector's exhaustion notice. An unrecognized
    value is not a field this coordinator wrote -- version skew, or a
    draft this service cannot map -- and raises, the way a mismatched
    mode does; posting it would put unvalidated text where the fixed
    cause belongs."""
    value = _status_flag(status, "review_error")
    if not value:
        return ""
    if not known_review_error(value):
        raise DraftParseError(
            "the draft's review_error is not a cause this service knows "
            f"({type(value).__name__}, length {len(value)})"
        )
    return value


def _oneshot_report(draft: str, status: Mapping[str, object]) -> ReviewReport:
    recommended = status.get("review_event")
    run: list[str] = []
    skipped: list[str] = []
    for cells in _table(section(draft, "Review lenses")):
        name = cells[0]
        kind = cells[1] if len(cells) > 1 else ""
        why = cells[4] if len(cells) > 4 else ""
        if kind == "run whole":
            run.append(name)
        else:
            skipped.append(f"{name}: {why}" if why else name)
    note = "The draft has no diff-coverage note."
    for line in section(draft, "Controller notes").splitlines():
        if "Diff coverage" in line:
            note = line.lstrip("- ").strip()
            break
    preamble = draft.split("\n## ", 1)[0]
    return ReviewReport(
        tuple(run),
        tuple(skipped),
        note,
        _quoted_strings(preamble),
        tuple(
            " | ".join(cells)
            for cells in _table(section(draft, "Omissions and limits hit"))
        ),
        tuple(_bullets(section(draft, "Model usage"))),
        recommended if isinstance(recommended, str) else "",
        findings=_findings(draft),
        coverage_complete=_status_flag(status, "coverage_complete"),
        coverage_gap=_coverage_gap(status),
        delta_note=_status_flag(status, "delta_note"),
        review_error=_review_error(status),
    )


# The agentic draft's ledger line: `- L1 <lens>: **<state>**; <rest>`.
_AGENTIC_COVERAGE = re.compile(r"^- L\d+ (.+?): \*\*(.+?)\*\*(?:; (.*))?$")
_AGENTIC_RUN_STATES = frozenset({"clean", "partial"})
_NOT_RUN_BULLET = "- NOT RUN: "
# Coverage-section prose that is not a limit: the runner report and the
# round-log note sit in that section whenever the draft has no prompt-cache
# section between them, and a runner that did not complete adds its own
# quoted note line (`Runner reported, quoted:`).
_AGENTIC_NON_LIMITS = (
    "Runner:",
    "Runner delete",
    "Runner reported, quoted:",
    "Round log, quoted:",
)


_LENS_SUMMARY_TYPES: Mapping[str, type] = {
    "lens": str,
    "index": int,
    "state": str,
    "attempts": int,
    "attestation": str,
    "turns": int,
    "tool_calls": int,
    "findings": int,
    "dropped": int,
    "unread_files": int,
    "causes": str,
    "tool_gaps": str,
    "nudges": str,
    "limit": str,
    "diff_prefix": str,
    "page_masks": str,
    "setup_failed": int,
    "cause": str,
}
_LENS_SUMMARY_CHARS = 400
LENS_SUMMARY_KEYS: tuple[str, ...] = tuple(_LENS_SUMMARY_TYPES)
"""The record's keys in the order the coordinator writes them: the fixed
list the service's operator log line prints a `lens summary` event by."""


def _lens_summaries(
    status: Mapping[str, object],
) -> tuple[Mapping[str, str | int], ...]:
    """The status line's per-lens records (D1105), each key kept only when
    it is one the coordinator writes and holds the type it promises, and
    each text value cut to a fixed length. A record with no lens name is
    dropped, and anything that is not a list of objects yields nothing."""
    raw = status.get("lens_summary")
    if not isinstance(raw, list):
        return ()
    records: list[Mapping[str, str | int]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        record: dict[str, str | int] = {}
        for key, kind in _LENS_SUMMARY_TYPES.items():
            value = item.get(key)
            if kind is str and isinstance(value, str):
                record[key] = value[:_LENS_SUMMARY_CHARS]
            elif kind is int and isinstance(value, int) and not isinstance(value, bool):
                record[key] = value
        if record.get("lens"):
            records.append(record)
    return tuple(records)


def _agentic_report(draft: str, status: Mapping[str, object]) -> ReviewReport:
    """The posted report from an agentic draft. A lens counts as run when
    its ledger line says it ran with its body (``clean`` or ``partial``);
    ``failed`` and ``NOT RUN`` are not run, the way the parity gate reads
    them -- except a line the coordinator marked recovered (#692), whose
    lens's later clean run supersedes the failure and whose failure text
    is carried among the limit stops instead. The coverage note is built
    from the status line's controller counts, and the limit stops are the
    status line's first stop, the context omissions, and the ceiling note
    the coverage section carries. A draft with fewer findings than its
    status line counts was cut short, and is refused: posting it would
    report the lost findings as none (issue #1379)."""
    declared = status.get("verified_findings")
    findings = _findings(draft)
    if isinstance(declared, int) and len(findings) < declared:
        raise DraftParseError(
            f"the draft lists {len(findings)} of the {declared} verified "
            "findings its status line counts, so it was cut short"
        )
    skipped: list[str] = []
    named: set[str] = set()

    def skip(name: str, why: str) -> None:
        if name in named:
            return
        named.add(name)
        skipped.append(f"{name}: {why}" if why else name)

    for name, why in _agentic_selection_skips(draft):
        skip(name, why)
    stops = [
        line[2:].strip()
        for line in section(draft, "Context omissions").splitlines()
        if line.startswith("- ")
    ]
    run_names, not_run, cost, notes = _agentic_coverage(draft)
    for name, why in not_run:
        skip(name, why)
    stops.extend(notes)
    stop = status.get("limit_stop")
    if isinstance(stop, dict) and all(
        isinstance(stop.get(field), str) and stop.get(field)
        for field in ("limit", "configured", "observed", "setting")
    ):
        stops.insert(
            0,
            LimitHit(
                str(stop["limit"]),
                str(stop["configured"]),
                str(stop["observed"]),
                str(stop["setting"]),
            ).message(),
        )
    preamble = draft.split("\n## ", 1)[0]
    recommended = status.get("review_event")
    raw_trace = status.get("trace_id")
    return ReviewReport(
        tuple(run_names),
        tuple(skipped),
        _agentic_coverage_note(status),
        _quoted_strings(preamble),
        tuple(stops),
        tuple(cost),
        recommended if isinstance(recommended, str) else "",
        findings=_findings(draft),
        secrets=_diff_secrets(draft),
        resolved=tuple(_bullets(section(draft, "Resolved by the new commits"))),
        carried_unverified=tuple(_bullets(section(draft, "Carried, not re-verified"))),
        lens_decisions=tuple(_bullets(section(draft, "Lens decisions (delta review)"))),
        coverage_complete=_status_flag(status, "coverage_complete"),
        coverage_gap=_coverage_gap(status),
        delta_note=_status_flag(status, "delta_note"),
        review_error=_review_error(status),
        trace_id=_trace_id(raw_trace),
        lens_summaries=_lens_summaries(status),
        merge_verdict=_merge_verdict(status),
        notes=_settings_notes(status),
    )


MAX_SETTINGS_NOTES = 20
SETTINGS_NOTE_CHARS = 1_000


def _settings_notes(status: Mapping[str, object]) -> tuple[str, ...]:
    raw = status.get("settings_notes")
    if not isinstance(raw, list):
        return ()
    notes = [note for note in raw if isinstance(note, str) and note]
    shown = tuple(note[:SETTINGS_NOTE_CHARS] for note in notes[:MAX_SETTINGS_NOTES])
    if len(notes) > len(shown):
        shown += (f"{len(notes) - len(shown)} more note(s) are not shown",)
    return shown


def _merge_verdict(status: Mapping[str, object]) -> Mapping[str, object] | None:
    value = status.get("merge_verdict")
    return value if isinstance(value, dict) else None


def _findings(draft: str) -> tuple[str, ...]:
    """The verified-findings section's bullets, each the whole finding line
    the draft wrote (id, severity tags, location, lens, text, fix), so
    severity and location survive into the post. The `No verified
    findings.` line is prose, not a bullet, and yields none; the one-shot
    draft has no such section and yields none too. No CRLF or
    wrapped-bullet hardening: the coordinator renders the draft with
    ``"\\n".join`` (never ``\\r``) and every finding field is
    whitespace-collapsed by `quote_untrusted` before it lands in a bullet,
    so a draft violating either is not a draft this coordinator wrote --
    and a marker miss degrades to an empty Findings section, never a
    crash."""
    return tuple(_bullets(section(draft, "Findings (verified quotes only)")))


# The kinds `coordinator._secret_line` gives a hit the diff scan located,
# and no other: a tool's hit in a changed file can sit on a line the pull
# request never shows, and the post must not point at it.
_DIFF_SECRET = re.compile(
    r" in `[^`]*`, (?:introduced|(?:pre-existing|removed), in the diff)"
    r"; rotate if real$"
)


def _diff_secrets(draft: str) -> tuple[str, ...]:
    """The committed-secrets bullets the post carries (`secrets`)."""
    bullets = _bullets(
        section(draft, "Possible committed secrets (controller findings)")
    )
    return tuple(line for line in bullets if _DIFF_SECRET.search(line))


# The controller-rendered finding line (`coordinator._finding_line`): the
# minted id, the controller-made tags bracket -- whose first tag is the
# finding's severity, after the carried tag's own word when the finding
# was carried forward (#702) -- the location as one inert code span, and
# the lens or lenses that raised the finding in the parenthesis that names
# them, plain or, on a carried line, as a code span of their own, before
# the finding text's own code span begins. The leading `- ` is
# the draft's own bullet; `summarize_draft` strips it from the report's
# findings, so the parse reads both shapes. Every field the tags bracket
# and the lens parenthesis name is controller-made (`Severity`'s own
# spellings, the lens name), not model text, so the match carries no
# untrusted text anywhere; the location span's content is skipped whole,
# and a code span never carries a raw backtick (`quote_untrusted` escapes
# them), so the span boundary is unambiguous.
_FINDING_LINE = re.compile(
    r"^(?:- )?\*\*(?P<id>[^*]+)\*\* "
    r"\[(?P<tags>[^\]]*)\] "
    r"`(?P<location>[^`]*)` "
    r"\((?P<lenses>`[^`]*`|[^)]*)\): "
)
# Every tag that says nothing about where the quote was found. The rest are
# the quote check's own (a removed line, a drift label), and one this parser
# does not know reads as such a tag too: it costs a suggestion block, never
# one on the wrong lines (D1328).
_PLACE_FREE_TAGS = frozenset(
    (
        "carried",
        OPTIONAL_TAG,
        *(severity.value for severity in Severity),
        *(valence.value for valence in Valence),
        *(f"route: {route.value}" for route in Route),
        *(attribution.value for attribution in Attribution),
    )
)


def _span_text(content: str) -> str:
    """A code span's text: `quote_untrusted` writes the JSON string literal
    of the text, so one `json.loads` reads it back; a span some other writer
    left plain is read literally, and a value that loads to something other
    than a string is not a span's text."""
    try:
        loaded = json.loads(content)
    except json.JSONDecodeError:
        return content
    return loaded if isinstance(loaded, str) else content


def _named_severity(tags: Sequence[str]) -> Severity | None:
    """The severity a tags bracket names: its first tag, or the one after
    the carried tag's own word (#702)."""
    name = tags[1] if tags[0] == "carried" and len(tags) > 1 else tags[0]
    try:
        return Severity(name)
    except ValueError:
        return None


def finding_class(line: str) -> tuple[Severity | None, str]:
    """The severity one controller-rendered finding line carries and the
    lenses it is attributed to, comma-separated as the line names them, or
    ``(None, lenses-or-"")`` when the line does not parse as one: the
    severity is the tags bracket's (`_named_severity`), and the lenses are
    the parenthesis between the location span and the finding text, whose
    names must all read as lens names (issue #1412). The severity floor
    keeps what this cannot classify -- dropping an unclassifiable
    finding would be the silent suppression the floor exists to bound --
    so the parse's miss is the safe direction, and the round-trip
    invariant (findings reach `ReviewReport` only through
    `summarize_draft`, from a draft the coordinator rendered) is what
    makes the parse's shape the ordinary one."""
    match = _FINDING_LINE.match(line)
    if match is None:
        return None, ""
    lenses = _span_text(match.group("lenses").strip("`"))
    if not all(LENS_NAME.fullmatch(name) for name in lenses.split(", ")):
        return None, ""
    return _named_severity(match.group("tags").split(", ")), lenses


@dataclass(frozen=True)
class ParsedFinding:
    """A controller-rendered finding line, parsed into the fields an
    inline comment is built from (issue #889): the minted id, the
    severity, the location span's text, and the finding, fix and
    evidence spans' text -- each already the inert text the draft
    carries, with its JSON escaping (`quote_untrusted`'s) undone.

    `evidence` is empty on a carried finding's line: the carry-forward
    writes no evidence clause, and the location it carries is the one
    its own quote check verified against the new head.

    `also_cited_at` is the kept citations' span (D1210): the locations
    of merged-away members the finding's own location does not carry,
    comma-separated; empty when the line keeps none."""

    id: str
    severity: Severity | None
    location_text: str
    finding: str
    fix: str = ""
    evidence: str = ""
    also_cited_at: str = ""
    suggestion: str = ""
    relocated: bool = False
    """True when the line's tags carry a source tag: the quote check moved
    the location (a removed line, or a drift-corrected window), so a
    replacement written for the lens's cited lines no longer names the lines
    the location does (D1328). Read from the tag itself, not from how many
    there are: an optional lens's finding carries one more (issue #1412)."""
    removed_side: bool = False
    """True when the source tag says that the quote was found in the diff's
    removed lines."""


_SPAN_LABELS: tuple[tuple[str, str | None], ...] = (
    ("finding", None),
    ("fix", ". Fix: "),
    ("suggestion", ". Suggestion: "),
    ("evidence", ". Evidence: "),
    ("siblings", ". Siblings: "),
    ("also_at", ". Also cited at: "),
    ("also_said", ". Also reported: "),
    ("merge", " Merge: "),
)


_SUGGESTION_SPAN = re.compile(r"\. Suggestion: `[^`]*`")


def without_suggestion(line: str) -> str:
    """The finding line without its `. Suggestion: ` span (D1328): the
    summary bullet never shows a replacement, because only the inline
    block, after its checks, offers one. A span holds no raw backtick,
    so the pattern cannot start inside another span's text."""
    return _SUGGESTION_SPAN.sub("", line, count=1)


def parsed_finding(line: str) -> ParsedFinding | None:
    """One finding line parsed for the poster, or None when the line is
    not a finding line this coordinator renders.

    The line's spans are read in order -- finding, fix, evidence,
    siblings, also cited at, also reported, merge -- each named by the
    controller text between the
    spans, so a `. Fix: ` written inside a finding's own text cannot be
    mistaken for the fix's label: only the text *between* spans is read
    for labels, and a span never carries a raw backtick. The span
    content is `quote_untrusted`'s JSON string literal, undone by one
    `json.loads`; a span another writer left plain is read literally."""
    match = _FINDING_LINE.match(line)
    if match is None:
        return None
    rest = line[match.end() :]
    spans: dict[str, str] = {}
    position = 0
    for label, separator in _SPAN_LABELS:
        if separator is not None:
            if not rest.startswith(separator, position):
                # An optional span the line does not carry: the next
                # label is read at the same position.
                continue
            position += len(separator)
        if position >= len(rest) or rest[position] != "`":
            break
        end = rest.find("`", position + 1)
        if end < 0:
            break
        text = _span_text(rest[position + 1 : end])
        spans[label] = text
        position = end + 1
    if "finding" not in spans:
        return None
    location_text = _span_text(match.group("location"))
    tags = match.group("tags").split(", ")
    return ParsedFinding(
        match.group("id"),
        _named_severity(tags),
        location_text,
        spans["finding"],
        spans.get("fix", ""),
        spans.get("evidence", ""),
        spans.get("also_at", ""),
        spans.get("suggestion", ""),
        not _PLACE_FREE_TAGS.issuperset(tags),
        QuoteSource.REMOVED.value in tags,
    )


def apply_severity_floor(
    findings: tuple[str, ...], floor: Severity | None
) -> tuple[tuple[str, ...], int]:
    """The findings the post keeps under the repo's severity floor (D84,
    config slice S3), as ``(kept, held)``.

    A finding at or above the floor -- a severity whose rank is at or
    below the floor's; a lower rank is more severe -- is posted. A
    finding below it from a preference-tier lens is held in the draft,
    named by the post's count, never silently: the floor suppresses the
    post's noise, not the record. A finding from one of the manifest's
    floor-tier lenses (`picker.FLOOR_TIER`, D69's 5:13 PM CT update) is
    never held whatever its severity, also when other lenses reported it
    too -- the tier rule carries over unchanged (D81 Q3) -- and neither is
    a line the parse cannot classify. The default floor (``None``, the repo
    raised nothing) keeps every finding."""
    if floor is None:
        return findings, 0
    kept: list[str] = []
    held = 0
    for line in findings:
        severity, lenses = finding_class(line)
        if (
            severity is None
            or severity.rank <= floor.rank
            or not set(FLOOR_TIER).isdisjoint(lenses.split(", "))
        ):
            kept.append(line)
        else:
            held += 1
    return tuple(kept), held


def _agentic_selection_skips(draft: str) -> list[tuple[str, str]]:
    """The selection section's NOT RUN bullets as (lens, why) pairs. The
    lens name is the bullet's first quoted string; the why is the
    parenthetical after it."""
    pairs: list[tuple[str, str]] = []
    for line in section(draft, "Lens selection").splitlines():
        if not line.startswith(_NOT_RUN_BULLET):
            continue
        rest = line[len(_NOT_RUN_BULLET) :]
        quoted = _quoted_strings(rest)
        name = quoted[0] if quoted else rest
        why = ""
        if rest.endswith(")"):
            _, sep, tail = rest.rpartition(" (")
            if sep:
                why = tail[:-1]
        pairs.append((name, why))
    return pairs


def _agentic_coverage(
    draft: str,
) -> tuple[list[str], list[tuple[str, str]], list[str], list[str]]:
    """From the coverage section: the lens names that ran, the (lens, why)
    pairs that did not, the cost lines, and the section's other prose as
    limit notes. A not-run line carries its reason only when the line is
    exactly the state and one quoted reason -- the shape a lens that was
    never attempted renders; a failed lens with an outcome has parts, not
    a reason, and stays name-only: the post names which lenses failed and
    the run's trace id, and the failure's own text stays in the draft, the
    telemetry and the trace (issue #926). A line the coordinator marked
    recovered (#692) is neither: the same lens's later clean run supersedes
    the failure for coverage, so the lens is run, and the failure stays
    visible as the line itself, carried among the limit notes rather than
    dropped."""
    run: list[str] = []
    not_run: list[tuple[str, str]] = []
    cost: list[str] = []
    notes: list[str] = []
    for line in section(draft, "Lens coverage (attestation ledger)").splitlines():
        match = _AGENTIC_COVERAGE.match(line)
        if match is not None:
            name, state, rest = match.group(1), match.group(2), match.group(3) or ""
            if state in _AGENTIC_RUN_STATES:
                run.append(name)
            elif RECOVERED_NOTE_PATTERN.search(rest):
                notes.append(_recovered_stop(name, state, rest))
            elif "body sha256" not in rest:
                quoted = _quoted_strings(rest)
                not_run.append((name, quoted[0] if quoted else ""))
            else:
                not_run.append((name, ""))
            continue
        if not line or line.startswith("- "):
            continue
        if line.startswith("Model calls:"):
            cost.append(line)
        elif not line.startswith(_AGENTIC_NON_LIMITS):
            notes.append(line)
    return run, not_run, cost, notes


def _recovered_stop(name: str, state: str, rest: str) -> str:
    """A recovered lens's limit-stop note: the lens's name, its superseded
    state, and the controller's own recovered marker (#692, D76) -- never
    the superseded entry's quoted reason or detail. Those carry provider
    error text and URLs, and the post renders the limit stops (issue
    #926's posting rule: debug detail never reaches GitHub). The full
    line stays in the draft, on the run's trace and in the telemetry; the
    note is matched at the line's end, where only a controller-appended
    note can sit, so a quoted reason carrying the same words cannot
    forge it."""
    (note,) = RECOVERED_NOTE_PATTERN.findall(rest)
    return f"{name}: {state}; {note}"


def _trace_id(raw: object) -> str:
    """The draft status line's trace id, validated at the boundary: a
    trace id is 32 hex characters -- what `ReviewTrace.trace_id` formats
    -- and anything else renders no trace line, rather than carrying an
    unvalidated string into the post."""
    return (
        raw if isinstance(raw, str) and _TRACE_ID.fullmatch(raw) else ""
    )  # fmt: skip


_TRACE_ID = re.compile(r"[0-9a-f]{32}")


def _coverage_gap(status: Mapping[str, object]) -> str:
    """The status line's fixed `coverage_gap` label for an incomplete
    review, `GAP_UNRECORDED` when it is incomplete and the line carries no
    known label, "" otherwise (D1358)."""
    if status.get("coverage_complete") is not False:
        return ""
    gap = status.get("coverage_gap")
    return gap if isinstance(gap, str) and gap in COVERAGE_GAPS else GAP_UNRECORDED


def _agentic_coverage_note(status: Mapping[str, object]) -> str:
    """The file-coverage note, from the status line's controller counts.
    An incomplete note names the status line's `coverage_gap` (D1355) when
    it is one of the controller's fixed labels, after the unread-file count
    when files are unread and the gap is something else. With no known
    label the note says so (`GAP_UNRECORDED`, D1358) rather than guess
    which of lens coverage, a missing count or an omission is the gap."""

    def count(raw: object) -> int | None:
        return raw if isinstance(raw, int) and not isinstance(raw, bool) else None

    changed = count(status.get("changed_files"))
    unreviewed = count(status.get("unreviewed_files"))
    if status.get("coverage_complete") is True:
        files = f" ({changed})" if changed is not None else ""
        return f"Agentic file coverage complete: every changed file{files} was read in full."
    gap = status.get("coverage_gap")
    known = gap if isinstance(gap, str) and gap in COVERAGE_GAPS else ""
    if unreviewed:
        total = str(changed) if changed is not None else "?"
        note = (
            f"Agentic file coverage incomplete: {unreviewed} of {total} "
            "changed file(s) were not read in full."
        )
        # The gap ranks the unread files last: when something else holds
        # too, that cause is named as well.
        if known and known != GAP_UNREAD_FILES:
            note += f" Also: {known}."
        return note
    # No unread file: the status line's `coverage_gap` (D1355) names the
    # cause when it is one of the controller's fixed labels. A draft from
    # before that field, or any other value, names no cause the counts do
    # not show, and is named as unrecorded.
    if known:
        return f"Agentic coverage incomplete: {known}."
    return f"Agentic coverage incomplete: {GAP_UNRECORDED}."


def section(text: str, heading: str) -> str:
    """The text after the last whole-line ``## heading`` and before the
    next heading line.

    The match is anchored to a whole heading line and takes the last
    occurrence (#739 round 2): a pre-section field the draft renders
    unquoted -- the selection note, a lens note -- could otherwise carry
    the heading's own literal line and steal the extraction, and the real
    section is always the latest one the controller wrote. No quoted
    field can carry a whole line -- `quote_untrusted` collapses
    whitespace -- so the only way the literal line appears twice is a
    field the draft renders as prose."""
    marker = f"\n## {heading}\n"
    start = text.rfind(marker)
    if start < 0:
        probe = f"## {heading}\n"
        if not text.startswith(probe):
            return ""
        rest = text[len(probe) :]
    else:
        rest = text[start + len(marker) :]
    nxt = rest.find("\n## ")
    return rest if nxt < 0 else rest[:nxt]


def _table(text: str) -> tuple[tuple[str, ...], ...]:
    rows: list[tuple[str, ...]] = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = tuple(cell.strip() for cell in line.strip("|").split("|"))
        if not cells or cells[0] in {"Lens", "Source"} or set(cells[0]) <= set("-: "):
            continue
        rows.append(cells)
    return tuple(rows)


def _bullets(text: str) -> tuple[str, ...]:
    return tuple(
        line[2:].strip() for line in text.splitlines() if line.startswith("- ")
    )


def _quoted_strings(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for raw in _QUOTED.findall(text):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(value, str) and value and value not in found:
            found.append(value)
    return tuple(found)


# After how many seconds no further mint retry starts, and the statuses with
# which GitHub refuses the App's credentials or grant rather than failing.
MINT_RETRY_TOTAL_S = 60.0
_MINT_REFUSALS = frozenset({401, 403, 404, 422})
# `service_status.reason_class` reads this prefix.
MINT_UNAVAILABLE = "GitHub did not answer the read token request"


def _read_token(
    env: Mapping[str, str], event: PrEvent, *, retry: bool = True
) -> tuple[str, str]:
    """A read-only installation token for the child, or ``("", "")`` when
    the parent has no App key (offline). The second value is an error
    label when a live mint fails. The key itself is never returned. A mint
    lost in passing is sent again unless ``retry`` is off: the job was
    claimed already, so nothing else tries it again (issue #1392)."""
    key = env.get(APP_KEY_ENV, "")
    if not key:
        return "", ""
    app_id = env.get("ATLAS_GITHUB_APP_ID", "")
    installation = env.get("ATLAS_GITHUB_INSTALLATION_ID", "")
    if (
        not app_id.isascii()
        or not app_id.isdigit()
        or not installation.isascii()
        or not installation.isdigit()
        or int(installation) < 1
    ):
        return "", "could not mint a read token"
    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.github_auth import (
        OPTIONAL_READS,
        READ_PERMISSIONS,
        AppInstallationTokens,
        MintError,
    )
    from atlas_reviewer.http import UrllibTransport

    # Issues read rides along on every mint: the mint happens before the
    # child exists and `review_argv` builds no --include-issues flag the
    # parent could key on, so a conditional mint would never mint it. The
    # token stays read-only over the one repository.
    permissions = {**READ_PERMISSIONS, "issues": "read"}
    # The optional reads (D1254) are retried without on a refused mint, so
    # only the rest are what the installation must grant.
    wanted = ", ".join(
        f"{name} read" for name in permissions if name not in OPTIONAL_READS
    )
    try:
        tokens = AppInstallationTokens(
            RetryingTransport(
                UrllibTransport(),
                # A second mint only makes a second short-lived token.
                methods=frozenset({"POST"} if retry else ()),
                total_s=MINT_RETRY_TOTAL_S,
            ),
            SystemClock(),
            app_id=app_id,
            private_key=key.replace("\\n", "\n") if "\n" not in key else key,
            installation_id=int(installation),
            permissions=permissions,
            repositories=(event.repo.split("/", 1)[1],),
            optional=OPTIONAL_READS,
        )
        return tokens.token(), ""
    except (OSError, ValueError, RuntimeError) as exc:
        why = type(exc).__name__
        passing = isinstance(exc, TransportError)
        if isinstance(exc, MintError):
            limited = rate_limited(exc.response)
            why = f"HTTP {exc.response.status}{', rate limited' if limited else ''}"
            passing = limited or exc.response.status not in _MINT_REFUSALS
        if passing:
            return "", f"{MINT_UNAVAILABLE} ({why})"
        return "", (
            f"could not mint a read token ({type(exc).__name__}): the "
            f"installation must grant {wanted}; is a permission missing?"
        )


def _write_event(path: Path, event: PrEvent) -> None:
    payload: dict[str, object] = {
        "repo": event.repo,
        "pr_number": event.pr_number,
        "head_sha": event.head_sha,
    }
    if event.delta_from:
        payload["delta_from"] = event.delta_from
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(payload))


# How much of the child's stderr a review that ends with no lens result
# carries into the service log: enough for a traceback or a stop reason,
# bounded so a noisy child cannot balloon the log.
_STDERR_KEPT = 4000


class RunTrace:
    """What one run leaves in its directory of what it was doing. Made
    before the run starts: `stderr.txt` and the events files are appended to
    across a head's runs, and what they hold by then is an earlier one's."""

    def __init__(self, directory: Path) -> None:
        self._stderr = directory / "stderr.txt"
        events = directory / "events.jsonl"
        self._events = (events.with_name(events.name + ".1"), events)
        (self._stderr_at,) = launch_offsets(self._stderr)
        self._events_at = launch_offsets(*self._events)

    def stderr_tail(self, limit: int = 500) -> str:
        try:
            with self._stderr.open("rb") as handle:
                handle.seek(self._stderr_at)
                text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            return ""
        return text[-limit:]

    def explain(self, run: ReviewRun) -> ReviewRun:
        """``run`` with the end of its stderr and of its events (#1378), unless
        lenses ran and its draft speaks for it. One a newer push stopped needs
        little explaining, so its trail is short."""
        if run.report is not None and run.report.lenses_run:
            return run
        superseded = run.reason == SUPERSEDED
        kept = _SUPERSEDED_TRAIL_KEPT if superseded else _EVENTS_TRAIL_KEPT
        return replace(
            run,
            stderr_tail=self.stderr_tail(_STDERR_KEPT),
            events_trail=events_trail(
                *self._events, start_offsets=self._events_at, kept=kept
            ),
        )


# How many of one run's Sprites failure events the relay carries into the
# service log at most, newest last: enough for an incident's worth of
# failed attempts, bounded so a pathology cannot balloon the service log.
_SPRITES_FAILURES_KEPT = 20


def sprites_failures(
    *paths: Path, start_offsets: Sequence[int] | None = None
) -> tuple[dict[str, Any], ...]:
    """The **launch-anchored run's** Sprites failure events from a review
    child's events files, oldest first, each trimmed to what names the
    failure: the step, the endpoint, the HTTP status, the request id, the
    retry attempt when the event carries one, the latency, and the
    scrubbed error.

    The events file is append-only across a head's runs, so the byte
    offset each file stood at when the child launched (the caller records
    them with `launch_offsets`) delimits this run's span exactly: an
    earlier attempt's failures sit before the offset and are not relayed
    a second time, and a failure-heavy run cannot push its own span out
    of any fixed read window -- the anchor is where this run began, not
    the file's tail. `start_offsets` not given, every file is read whole
    (the caller that knows the offsets always passes them). Lines are
    streamed and the kept failures are bounded while scanning -- a deque
    of at most `_SPRITES_FAILURES_KEPT` -- so a long span costs no more
    memory than the cap, not the failures it saw. A file that cannot be
    read, or a line that does not parse,
    contributes nothing: the relay is evidence, not a gate. A failure
    event is one whose `endpoint` field is filled -- the marker the
    Sprites adapter leaves on every error it raises -- with an error
    status, which covers exec, control-plane and cleanup calls alike."""
    failures: deque[dict[str, Any]] = deque(maxlen=_SPRITES_FAILURES_KEPT)
    offsets = (0,) * len(paths) if start_offsets is None else tuple(start_offsets)
    for path, offset in zip(paths, offsets, strict=True):
        try:
            with path.open(encoding="utf-8", errors="replace") as handle:
                handle.seek(min(max(offset, 0), path.stat().st_size))
                for line in handle:
                    try:
                        data = json.loads(line)
                    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                        continue
                    if not isinstance(data, dict) or data.get("status") != "error":
                        continue
                    endpoint = data.get("endpoint")
                    if not isinstance(endpoint, str) or not endpoint:
                        continue
                    failure: dict[str, Any] = {"sprites_step": data.get("step", "")}
                    failure["endpoint"] = endpoint
                    for key in ("http_status", "request_id", "attempt"):
                        if key in data:
                            failure[key] = data[key]
                    if "duration_s" in data:
                        failure["latency_s"] = data["duration_s"]
                    failure["error"] = data.get("error", "")
                    failures.append(failure)
        except OSError:
            continue
    return tuple(failures)


# How many of one run's events the relay of a review with no result
# carries, and how much of any one text value: enough to read the child's
# last steps, bounded so a noisy child cannot balloon the service log.
_EVENTS_TRAIL_KEPT = 40
_SUPERSEDED_TRAIL_KEPT = 5
_EVENTS_TEXT_KEPT = 300


def events_trail(
    *paths: Path,
    start_offsets: Sequence[int] | None = None,
    kept: int = _EVENTS_TRAIL_KEPT,
) -> tuple[dict[str, Any], ...]:
    """The last ``kept`` events of this run's span of the child's events
    files, oldest first, each cut to its scalar fields with text trimmed.
    The last progress record (lenses done, calls, dollars) stands before
    them when it is older than they are. The span is anchored at the launch offsets like
    `sprites_failures`. A file or line that cannot be read contributes
    nothing: evidence, not a gate."""
    trail: deque[dict[str, Any]] = deque(maxlen=kept)
    progress: dict[str, Any] | None = None
    offsets = (0,) * len(paths) if start_offsets is None else tuple(start_offsets)
    for path, offset in zip(paths, offsets, strict=True):
        try:
            with path.open("rb") as handle:
                handle.seek(max(offset, 0))
                raw = handle.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in raw.splitlines():
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            entry = {
                str(key): value[:_EVENTS_TEXT_KEPT] if isinstance(value, str) else value
                for key, value in data.items()
                if isinstance(value, (str, int, float, bool))
            }
            trail.append(entry)
            if entry.get("phase") == PROGRESS_PHASE:
                progress = entry
    if progress is None or any(entry is progress for entry in trail):
        return tuple(trail)
    return (progress, *trail)


def launch_offsets(*paths: Path) -> tuple[int, ...]:
    """The byte size of each events file before a child launches -- the
    anchors `sprites_failures` scopes the run's own span by. A file that
    does not exist yet anchors at zero: the run's span is then the whole
    file, which is exactly this run's."""
    sizes: list[int] = []
    for path in paths:
        try:
            sizes.append(path.stat().st_size)
        except OSError:
            sizes.append(0)
    return tuple(sizes)


_MAX_NICE = 19


def lower_priority(proc: object, nice: int = CHILD_NICE) -> bool:
    """Set the started child's niceness to the parent's plus ``nice``,
    capped at 19; True when it was set.

    Relative, not absolute: an absolute 10 would raise the priority of a
    parent already running above nice 10, which an unprivileged process
    is refused. Best-effort by design: a child that cannot be reniced
    still runs the review, at the parent's priority, as it did before
    this existed. A process with no ``pid`` (a test double) is left
    alone."""
    pid = getattr(proc, "pid", None)
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        target = min(os.getpriority(os.PRIO_PROCESS, 0) + nice, _MAX_NICE)
        os.setpriority(os.PRIO_PROCESS, pid, target)
    except OSError:
        return False
    return True


def _stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=CLEANUP_WAIT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=_KILL_WAIT_S)
