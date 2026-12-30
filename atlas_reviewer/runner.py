# SPDX-License-Identifier: MIT
"""One disposable, credential-free runner per review.

Lifecycle, in order, every step checked against the deadline before it
starts and recorded as a telemetry event (`atlas_reviewer.telemetry`).
Execs get the remaining deadline as their window; a control-plane call is
bounded by the client's own window (`sprites_api`, 30s by default; a
create's is longer, and is not cut to the remaining deadline), and all of a
runner's cleanup by `CLEANUP_BUDGET_S` from the first destroy that has a
Sprite to end, so cleanup ends at most that plus one call window after it
starts:

0. refuse a source archive over the upload cap, or one that is
   unreadable or unpacks past its size or member cap (`source_archive`)
1. record the runner name in the ledger (before anything exists remotely)
2. create a fresh Sprite -- never reuse one: guests can restore checkpoints
   and create Tasks, so a used Sprite is contaminated
3. set deny-all egress from the outside API, then read it back; nothing
   executes unless the read-back is exactly deny-all. A runner given a
   setup spec (issue #819, D95) runs the repo's declared setup commands
   first, while egress is still allowed -- still before any PR content
   is uploaded or unpacked -- and proves the flip held with the
   behavioral egress check after the read-back. A runner given the
   baked toolchain archive instead (D95's archive stand-in) uploads and
   extracts it first -- controller scripts over default-branch-derived
   content, no egress needed -- and proves the flip held the same way;
4. cap memory; probe which tool binaries exist (tool check); write the
   head-SHA tarball with one `PUT fs/write` request and verify the bytes
   the guest holds against the digest of the bytes sent (`_upload`'s
   digest gate; an API without the write endpoint falls back to the
   chunked exec-stdin upload, `UPLOAD_CHUNK_BYTES` per exec, each
   chunk's byte count confirmed); unpack it in a second exec; run each
   available tool
5. destroy -- in `finally`, and from a watchdog timer at the deadline.
   Destroy is idempotent and is verified by a follow-up existence check;
   only the final verified destroy clears the ledger entry, never the
   watchdog's, which can run while `create` is still in flight, and not
   after a create whose outcome is unknown or once the cleanup budget is
   spent: those report DESTROY_UNVERIFIED and leave the entry for
   `sweep --force-live`. A create whose success answer the server sent
   and whose response then stalled is different: the stalled response's
   own status line names this run's Sprite, so the name is deleted and
   verified absent before the create is retried or given up (#934), and
   the outcome `cleaned` makes the final destroy a verification only: the
   stalled create had already completed server-side when the cleanup
   deleted it, so a name present at the end is not this run's and is left
   for the sweep. Every other verdict loss -- a 5xx, a
   server that never sent a byte, a dead connection -- stays unknown: the
   sweep owns it.

Upload and unpack are separate execs so a transport stall and a slow or
stuck extraction fail with different labels. Every exec error names its
stage, its purpose, its timeout, how long it ran and how far into the run
it failed.

Every exec has one shape (`exec_argv` here, `sprites_api.exec_request` for
the HTTP request): `/usr/bin/env -i` with `MINIMAL_ENV` runs `/bin/sh -c`,
which prints a start marker, runs the script with a stdin of exactly the
bytes sent and then EOF (`head -c N` with input, `/dev/null` without, so no
command waits on the exec channel's stdin), and prints the exit marker. The
minimal environment keeps the image's pyenv shims (`/.sprite/bin`) and any
`PYENV_*` setting off the PATH; Python tools run the interpreter the
controller resolved by absolute path before unpack (`interpreter.py`), so
nothing in the PR can choose an interpreter or a tool binary. Only the
probe's labelled diagnostics run in the Sprite's default environment. A
command that sends no input must produce its first output byte within
`first_frame_s`; the start marker makes that immediate for any command
that actually started. An exec that carries stdin gets the same window
grown by the whole seconds its request body needs at the floor send rate
(`STDIN_SEND_MIN_BYTES_S`): the response cannot start before the body
lands, and a part making progress at even that rate is never failed by
the window, while a hung one dies inside it (issue #1010) instead of
riding to the upload budget.

Exec-session kill is untested against the live API, so it is never relied
on: destroying the Sprite is the only cleanup primitive used.

Exec output: the HTTP exec endpoint (`POST /v1/sprites/{name}/exec`,
Sprites API OpenAPI 0.1.12, https://docs.fly.io/sprites/api/exec/execute-command)
documents its request but not its 200 response body. Live validation on
2026-11-06 saw `application/octet-stream` with SOH-prefixed stdout, which
matches the stream-id prefixes the WebSocket exec spec documents
(0x00 stdin, 0x01 stdout, 0x02 stderr, 0x03 exit code, 0x04 stdin EOF;
https://docs.fly.io/sprites/api/websockets/execute-command). Because HTTP
framing is undocumented, those prefix bytes are stripped rather than
parsed (telemetry counts them as `frames_seen`), and the exit code comes
from an in-band marker each script prints.
"""

from __future__ import annotations

import hashlib
import itertools
import os
import re
import secrets
import shlex
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from functools import partial
from types import MappingProxyType
from typing import Literal, NamedTuple

from atlas_reviewer import skip_causes
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import CleanupStatus, PrEvent, RunnerReport, RunnerStatus
from atlas_reviewer.env_paths import (
    relative_outputs,
    relocate_outputs_script,
    toolchain_path_preamble,
)
from atlas_reviewer.guest_unpack import (
    unpack_exec_s,
    unpack_refusal,
    unpack_script,
)
from atlas_reviewer.interpreter import (
    NEUTRAL_DIR,
    PYTHON_PLACEHOLDER,
    SYSTEM_PYTHON,
    UV_PATHS,
    UV_PLACEHOLDER,
    DiagnosticSpec,
    TrustedPython,
    bounded,
    candidates_glob,
    choose_python,
    diagnostics_after_unpack,
    diagnostics_before_unpack,
    reported_candidates,
    resolve_script,
    summarize,
    with_python,
)
from atlas_reviewer.ports import (
    BACKEND_SPRITES1,
    WAKEFULNESS_LEASE,
    WAKEFULNESS_TASKS,
    WAKEFULNESSES,
    BoundaryError,
    Clock,
    Json,
    NotFoundError,
    RateLimitedError,
    RefusedError,
    RunnerLedger,
    SpritesApi,
    StreamTimeoutError,
    TransportTimeoutError,
    context_target,
)
from atlas_reviewer.retry import Backoff
from atlas_reviewer.source_archive import (
    DEFAULT_UNPACK,
    UnpackLimits,
    measure,
)
from atlas_reviewer.sprite_hold import (
    HOLD_REFRESH_GRACE_S,
    REFRESH_S,
    SOCKET_PATH,
    ExecTaskClient,
    create_hold,
    exec_task_name,
    unanswered,
)
from atlas_reviewer.stops import held
from atlas_reviewer.telemetry import (
    ERROR,
    OK,
    Fields,
    Telemetry,
    failure_evidence,
    failure_step,
)
from atlas_reviewer.toolchain import (
    TOOLCHAIN_UNPACK,
    ToolchainArchive,
    refused_toolchain_archive,
)

DENY_ALL: tuple[Json, ...] = ({"action": "deny", "domain": "*"},)
MEMORY_LIMIT_MB = 1024
# A review's source archive is capped by the limits object it travels
# with (`UnpackLimits.max_archive_bytes`, `source_limits`): the cap is an
# explicit setting now, not the transport's -- the source upload rides
# one `PUT fs/write` request (issue #1033's digest gate), whose size the
# exec request's 10 MiB stdin limit never bounded, and the chunked
# exec-stdin fallback (`UPLOAD_CHUNK_BYTES` per exec) exists because a
# live exec truncated single bodies of about 67,000 to 400,000 bytes to
# about 68,200 (the 2026-11-30 Stage 1 parity run's setup upload), while
# bodies under that window and far above it arrived whole. The default
# covers the benchmark repositories' scale -- ragflow's compressed head
# tarball is about 47 MB, refused under the old 9 MiB cap -- and the
# operator raises or lowers it with `ATLAS_MAX_ARCHIVE_BYTES`.
# 64,000 sits about 3,000 bytes under the roughly 67,000-byte floor of
# that measured truncation window. The fallback's chunk count is not
# fixed by a constant: `_upload_chunked` computes it as
# ceil(size / UPLOAD_CHUNK_BYTES), at least 1, and refuses the upload when
# that many `UPLOAD_CHUNK_FLOOR_S` exchanges exceed the time it has left.
# The chunk count is the floor on execs, not their number: the digest
# read-back adds one, and a chunk can be retried up to
# `UPLOAD_CHUNK_RETRIES` times.
UPLOAD_CHUNK_BYTES = 64_000
# The floor cost one chunk exec costs the run even when every byte moves:
# one HTTP exchange's overhead. The measured points are a 3 MiB stdin
# probe at about 2 s (D27's pilot) and a 3 MiB fs/write at 0.25 s (D28's),
# so an exchange is never free; half a second per 64 KB chunk is the
# conservative floor the fallback's feasibility check refuses under. The
# check keeps an API without the write endpoint from spending its whole
# deadline on hundreds of doomed exchanges for an archive the fallback
# cannot finish in time; the write route is what carries those.
UPLOAD_CHUNK_FLOOR_S = 0.5
# Bounded re-appends a short or unreadable chunk count earns (issue #913)
# before the whole upload is declared failed: the first send plus these.
UPLOAD_CHUNK_RETRIES = 3
# Bounded whole-file rewrites the fs/write upload's failed or unverifiable
# attempts earn before the upload is declared failed: the first write plus
# these, each verified by the digest gate before the next is sent.
UPLOAD_WRITE_RETRIES = 3
# The settle a lost chunk exec's retry waits out before its one
# received-size read: long enough that an append still in flight has
# finished or shows in the read, short enough to burn no deadline.
UPLOAD_SETTLE_S = 1.0
WORKDIR = "/work"
SOURCE_ARCHIVE = "/tmp/atlas-source.tar.gz"
# The baked toolchain archive's guest paths (issue #819, D95's archive
# stand-in): the uploaded tarball, and the root the extract lands it at.
# The extract root is also the staging probe's literal interpreter
# candidate (`toolchain_python`), so the interpreter the bake installed
# the repo's dev dependencies into is the one the execution tools run on.
TOOLCHAIN_ROOT = "/opt/atlas-toolchain"
TOOLCHAIN_TAG = "atlas-toolchain"
# One extract of a venv-sized tree; the run's deadline bounds it besides.
TOOLCHAIN_BUDGET_S = 300.0


def toolchain_archive_path(runner_name: str) -> str:
    """The uploaded toolchain archive's guest path, unique per run: two
    runners sharing one fixed path would race their chunked uploads and
    extracts, and even a name-derived path collides when two runs of the
    same name go at once -- the test suite's own shared name constants
    across xdist workers, and the nested end-to-end run's inner suite
    against the outer workers. The nonce ends the class; a live runner's
    name is already unique per lens."""
    return f"/tmp/atlas-toolchain-{runner_name}-{secrets.token_hex(4)}.tar.gz"


EXIT_MARKER = "__ATLAS_EXIT__="
# Whether this run's keep-awake lease could not be had: the coordinator
# reads it so the forked runner that lost its lease keeps the
# controller-held task hold instead of running with no wakefulness
# mechanism at all (round-8 review of #1071). A lease-wakefulness
# backend never reads it as a reason to take the guest Tasks hold: its
# wakefulness fallback is the long polls, never the socket.
LEASE_LOST: ContextVar[bool] = ContextVar("atlas-lease-lost", default=False)


def wakefulness_of(api: SpritesApi) -> str:
    """The wakefulness mechanism the backend behind one api uses: the
    adapter's own marker (`SpritesApi`-shaped wrappers -- the review's
    org gate -- name the adapter they wrap). An api that names none, or
    names something this service does not know, reads as `tasks`, the
    behavior every fakes and every existing consumer was built with, so
    an unknown backend fails toward the mechanism that already works
    rather than toward a guess."""
    found = getattr(api, "wakefulness", WAKEFULNESS_TASKS)
    return found if found in WAKEFULNESSES else WAKEFULNESS_TASKS


def guest_lockdown_of(api: SpritesApi) -> bool:
    """Whether the backend behind one api needs the in-guest lockdown
    (`_guest_lockdown`) beside its network policy: the adapter's own
    marker, answered through the review's gate like `wakefulness_of`.
    Only a literal `True` turns it on; an api that names nothing -- the
    Sprites 1 client, every fake -- keeps the policy as its only egress
    control, the behavior it was built with."""
    return getattr(api, "guest_lockdown", False) is True


START_MARKER = "__ATLAS_START__"
EXIT_NOT_FOUND = 127
PROBE_TAG = "atlas-probe"
FRAMING_CHECK = "atlas-framing-check"
_EXIT_RE = re.compile(re.escape(EXIT_MARKER) + r"(\d+)")
_PROBE_RE = re.compile(re.escape(PROBE_TAG) + r":(present|absent):([A-Za-z0-9._+-]+)")
_PATH_RE = re.compile(
    re.escape(PROBE_TAG)
    + r":present:([A-Za-z0-9._+-]+):([A-Za-z0-9._/+-]{0,200}):([A-Za-z0-9._/+-]{0,200})"
)
_BINARY_RE = re.compile(r"[A-Za-z0-9._+-]+")
_NOT_ISOLATED_RE = re.compile(
    re.escape(PYTHON_PLACEHOLDER) + r"(?! -I[A-Za-z]*(?:\s|$))"
)
_INT_RE = re.compile(r"\d+")
# The hex digest line a guest `sha256sum` prints for the uploaded file:
# the upload gate reads exactly this shape, and any other output -- a
# missing binary's error, a truncated answer -- fails the gate closed.
_DIGEST_RE = re.compile(r"^([0-9a-f]{64})\s", re.MULTILINE)
_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|.)")
_UNPRINTABLE_RE = re.compile(r"[^\x21-\x7e]+")
GUEST_TAIL_CHARS = 300
EGRESS_TAG = "atlas-egress"
EGRESS_TARGETS = ("1.1.1.1:443", "example.com:443")
EGRESS_BOUND_S = 8
# The deny-all flip's settle-and-recheck (issue #913): an `OPEN` behavioral
# verdict right after the flip can be the policy still propagating to the
# guest, so it is re-checked this many times with this wait between
# rechecks, all inside the run's deadline, before it is believed.
EGRESS_SETTLE_ATTEMPTS = 4
EGRESS_SETTLE_S = 2.0
_EGRESS_RE = re.compile(
    re.escape(EGRESS_TAG)
    + r":([A-Za-z0-9.-]+:\d+):(?:untested|tried:([a-z0-9-]*):(\d+))"
    r"\s*$",
    re.MULTILINE,
)
_EGRESS_TIMED_OUT = 124
VERSION_CHARS = 120
_EXEC_SLACK_S = 15.0
PROBE_BUDGET_S = 60.0
UPLOAD_BUDGET_S = 300.0
UNPACK_BUDGET_S = 120.0
FIRST_FRAME_BUDGET_S = 30.0
# The floor send rate a stdin exec's first-frame window assumes (issue
# #1010): the exec's response cannot start before its request body
# lands, so its window grows by the whole seconds the body needs at
# this rate. A part still making progress at even the floor rate is
# never failed by the window; a hung one -- no frame, no progress --
# dies inside it instead of riding to the upload budget.
STDIN_SEND_MIN_BYTES_S = 256 * 1024
# One setup command's own bound and the exec budget that carries it
# (issue #819, D95): a `pip install` against a real index can take
# minutes, and the review's wall deadline bounds the phase as a whole
# besides. The bound is what the command runs under (`timeout -k`), the
# budget is the exec's window around it. The 2026-11-26 environment
# slice (D80's update) raises it from 300s to 900s, because the setup
# spec this repo itself sets now installs the repo's full requirements
# (`pip install -r requirements.txt`, hash-pinned, about fifty
# packages): a cold resolve-and-install can outlive the old bound, and
# the review wall still bounds the phase as a whole.
SETUP_BOUND_S = 900
SETUP_BUDGET_S = SETUP_BOUND_S + 30.0
# From the first destroy of a runner that has a Sprite to end, shared by
# the watchdog's and the final one: no control-plane call starts after it,
# so cleanup ends within this plus one call window (`SpritesClient`
# timeout_s, 30s).
CLEANUP_BUDGET_S = 60.0
# The read-after-delete lag some backends show: a delete the control
# plane confirmed can still be followed by an existence check that
# briefly reports the Sprite present (the 2026-12-09 sweep on the beta:
# every runner's delete answered, every check said present, and the org
# listed zero Sprites minutes later). A backend that names
# `delete_settle_rechecks` earns this many re-checks, on waits that
# double from the base and cap here, before NOT verified is declared;
# each wait is bounded by the cleanup budget that is left. A backend
# that names none checks once, exactly as before.
DELETE_SETTLE_BASE_S = 2.0
DELETE_SETTLE_MAX_S = 8.0
# The cap on a backend's own re-check count, so a misconfigured adapter
# cannot spend the whole cleanup budget re-asking.
DELETE_SETTLE_RECHECK_CAP = 6
DIAGNOSTIC_BOUND_S = 15
PYTHON_BINARY = "python3"
MINIMAL_ENV = ("PATH=/usr/bin:/bin", "HOME=/tmp", "LANG=C.UTF-8")
STDIN_CHECK_BYTES = 3 * 1024 * 1024
_FRAMING_BYTES = dict.fromkeys(range(0x05))
# How a refused create is retried (#636, #690): Sprites answers 429 when
# several creates arrive together, so the waits double from 2s and are
# capped at 60s -- `DEFAULT_CREATE_RETRIES` waits spend about two minutes
# before the create gives up, against the old three waits of 1, 2 and 4s
# that gave up inside seven. The runner's deadline bounds it sooner. A
# Retry-After the server names is honored up to `RETRY_AFTER_CAP_S`,
# so one huge value cannot park a lens's whole deadline in a single wait.
CREATE_BACKOFF_BASE_S = 2.0
CREATE_BACKOFF_MAX_S = 60.0
RETRY_AFTER_CAP_S = 120.0
DEFAULT_CREATE_RETRIES = 6
# How a create the server answered with success but whose response then
# stalled is retried (#934): the name is deleted and verified absent
# before every retry -- the success status is this run's own answer, so
# the name is this run's Sprite -- and the waits are short -- 0.5s, 1s,
# 2s -- because a stalled control plane costs a lens seconds of waiting,
# not the 429 schedule's minutes. The same schedule serves the chunk
# fallback's and the write path's own bounded retries.
CONTROL_RETRIES = 3
CONTROL_RETRY_BASE_S = 0.5
CONTROL_RETRY_MAX_S = 8.0
# How a verdict loss on an idempotent call -- a 5xx, a reset connection, a
# stalled response, a socket timeout -- is retried: six waits, full
# jitter, doubling from 1s and capped at 15s, so the whole schedule spends
# at most 45s waiting (1+2+4+8+15+15; on average about half that) before
# it gives up and the runner fails -- a brownout worth waiting out is
# waited out, and one worth re-provisioning is handed to the coordinator's
# fresh runner sooner than minutes would. Every wait is bounded by the
# review's remaining deadline first. A 429's Retry-After can make a wait
# much longer (up to 120s each), so the exec path lets go of the lock the
# keepalive refreshes through while it waits (#1514).
VERDICT_RETRIES = 6
VERDICT_BACKOFF_BASE_S = 1.0
VERDICT_BACKOFF_CAP_S = 15.0
# How many creates one review may have in flight at once, and how many
# lenses the `agentic-review` command runs at once (the pool ceiling the
# validation accepts): a review starts every planned lens together, so
# the gate's remaining job is to keep the create burst finite while the
# 429 backoff (D62) waits a refused create out -- a rate-limited create
# holds its gate slot through those waits, so a gate smaller than the
# pool re-queues the review's own lenses and becomes the wave-maker the
# all-at-once fan-out removed (`ATLAS_CREATE_CONCURRENCY` lowers it).
DEFAULT_CREATE_CONCURRENCY = 16
# The Sprites gateway answered a long exec's POST with a 502 at about 120
# seconds (2026-12-02: a tool run and a setup-phase exec each lost at
# about that mark, and an earlier probe saw the same shape on a tree
# re-upload), so no single exec request may be asked to outlive the
# window it sits under. An exec budgeted above `GATEWAY_SAFE_S` -- the
# setup commands and the tool runs are -- does not run in-band: it is
# launched detached (the launcher is guarded by a started-marker, so a
# re-sent launch cannot start a second copy), and short polls wait for
# its exit marker and read its output, each request well inside the
# window. An exec that carries stdin never detaches: the background copy
# could not be fed.
GATEWAY_SAFE_S = 90.0
DETACHED_POLL_S = 5.0
DETACHED_POLL_BUDGET_S = 30.0


def _poll_wait(polls: int) -> float:
    """The wait before the next poll of a still-running detached command:
    tens of milliseconds at first -- a command that finishes quickly is
    read on the very next poll, with no long tail -- then out to
    `DETACHED_POLL_S`, so a long command is not read every instant. The
    exponent is capped where the product already dwarfs the cap, so a
    poll count a stuck clock let grow cannot overflow the pow."""
    return min(0.05 * 6.0 ** min(max(polls - 1, 0), 30), DETACHED_POLL_S)


# How often a detached launch may be re-sent after a poll reported the
# command never started -- the launcher writes its started-marker before
# it spawns, so a poll that reports not-started means the launch never
# reached the Sprite; past the bound it is a failure, not a loop.
DETACHED_RELAUNCH_MAX = 3
DETACHED_DIR_FMT = "/tmp/atlas-detach-{}"
DETACHED_LAUNCH_TAG = "atlas-detach-launch"
DETACHED_POLL_TAG = "atlas-detach-poll"
DETACHED_STARTED_TAG = "atlas-detach-started"
DETACHED_WAIT_TAG = "__ATLAS_DETACHED_WAIT__"
DETACHED_NOT_STARTED_TAG = "__ATLAS_DETACHED_NOT_STARTED__"
DETACHED_RC_TAG = "__ATLAS_DETACHED_RC__="
DETACHED_PAYLOAD_BEGIN = "# atlas-payload-begin"
DETACHED_PAYLOAD_END = "# atlas-payload-end"
# A detached command's background copy is the one thing on the Sprite
# nothing else keeps scheduled: the polls that wait for it are quiet
# execs, and a Sprite pauses after about 30 seconds without activity
# (`sprite_hold`'s sources), so polls alone starve the very command they
# wait for -- the 2026-12-03 setup stall ran every lens's `pip install`
# into its whole 900 s budget while about 180 polls answered WAIT. Each
# detached exec therefore runs under its own hold task
# (`atlas-exec-<digest>`), created before the launch, refreshed from the
# poll loop (which is already running) every `REFRESH_S`, and deleted on
# the way out, on every path. When the guest carries no Tasks socket --
# asked once per run, because the socket is the image's property, not
# the moment's -- no hold can exist, and the exec's polls become long
# polls instead: the script itself waits out to
# `DETACHED_LONG_POLL_WAIT_S` for the rc file, so the exec stream is
# nearly continuous and the in-flight request is the activity. A long
# poll stays inside the gateway window; the exec's own poll budget
# bounds it besides.
DETACHED_LONG_POLL_WAIT_S = 25.0
# The wait a long poll asks the guest for is clamped to the request's
# effective window less this margin -- the connect, the send and the
# answer's own framing spend it -- so a tail poll's request ends inside
# its window and the wait ends in the labeled budget failure or a clean
# deadline error, never a socket timeout's cut.
DETACHED_LONG_POLL_MARGIN_S = 2.0
# Below this the long poll cannot wait meaningfully; a first-frame
# window that cannot hold it is a configuration the fallback refuses
# with its own message instead of polling in a spin.
DETACHED_LONG_POLL_MIN_WAIT_S = 1.0
# The token gap between two long polls: the poll itself waited inside the
# guest, so the gap is near-zero in real time (the wait-plus-gap cycle
# stays under the idle pause the hold would have covered), but it is not
# zero -- the gap is what lets the clock, and so the budget and the
# deadline, advance against a poll that never answers.
DETACHED_LONG_POLL_GAP_S = 0.25
DETACHED_LONG_POLL_TAG = "atlas-detach-longpoll"
HOLD_SOCKET_TAG = "atlas-hold-socket:"


class DeadlineExceededError(RuntimeError):
    pass


class PolicyNotEnforcedError(BoundaryError):
    pass


class CreateRefusedError(BoundaryError):
    """Sprites refused to create the runner, so this run made nothing and
    deletes nothing. Not a failed run but a run that cannot start: it
    propagates instead of becoming a FAILED report."""


@dataclass(frozen=True)
class ToolSpec:
    """A review tool run inside the runner. Commands are trusted controller
    configuration; the code they run over is not."""

    name: str
    binary: str
    version_cmd: str
    run_cmd: str
    timeout_s: int = 120

    def __post_init__(self) -> None:
        """A `python3` tool must name the interpreter as `{python} -I` in
        both commands, so it can only ever run the resolved absolute path,
        isolated from modules in the checkout."""
        if not _BINARY_RE.fullmatch(self.binary):
            raise ValueError(
                f"tool binary must be a bare command name: {self.binary!r}"
            )
        placeholders = [
            PYTHON_PLACEHOLDER in c for c in (self.version_cmd, self.run_cmd)
        ]
        if self.needs_python != all(placeholders) or any(placeholders) != all(
            placeholders
        ):
            raise ValueError(
                f"a {PYTHON_BINARY} tool must use {PYTHON_PLACEHOLDER} in both "
                "commands, and only a python3 tool may use it"
            )
        if any(_NOT_ISOLATED_RE.search(c) for c in (self.version_cmd, self.run_cmd)):
            raise ValueError(
                f"every {PYTHON_PLACEHOLDER} must be followed by -I, so a PR file "
                "cannot shadow the module a tool runs"
            )

    @property
    def needs_python(self) -> bool:
        return self.binary == PYTHON_BINARY


TRIVIAL_TOOL = ToolSpec(
    "source-file-count", "sh", "echo posix-sh", "find . -type f | wc -l", timeout_s=30
)


@dataclass(frozen=True)
class SetupSpec:
    """The reviewed repo's declared setup commands (issue #819, D95): the
    dev-dependency installs a runner runs **before** the review phase,
    with egress still allowed, so `pip install` and friends can reach
    their indexes. The commands are the repo's own default-branch
    `REVIEW.md` text (`repo_config.parse_setup_commands`), controller
    tokens -- the model never names one -- and a command may carry the
    `{python}` placeholder, which the controller substitutes with the
    interpreter it resolved by absolute path before the phase ran.
    `files` are the default-branch files the commands read (the spec's
    `review_setup_files:` line): the controller fetched each from the
    same branch the spec was read from -- never the PR head -- and the
    phase uploads them into the runner's setup directory under their own
    names before the first command runs, so a relative
    `-r requirements.txt` resolves. Empty (or absent) is the ordinary
    runner: deny-all from the start, nothing installed."""

    commands: tuple[tuple[str, ...], ...] = ()
    files: Mapping[str, bytes] = MappingProxyType({})
    # Whether a setup command that exits non-zero ends the run (the
    # default: the setup-timing and eval callers want the failure raised)
    # or is recorded and the run goes on without the execution tools
    # (`SetupCommandFailed`, D1203's amendment of D95). The review path
    # sets it, because a repo's optional enrichment must not discard the
    # lenses' read-only work.
    tolerate_failure: bool = False
    # The paths the commands build that the execution tools need (the
    # spec's `review_setup_outputs:` line, D1266): a checkout-relative
    # one is moved from the neutral directory under `OUTPUTS_ROOT` after
    # the last command and linked into every execution copy; a `~/` one
    # stays where it was built, under the shared `HOME=/tmp`.
    outputs: tuple[str, ...] = ()


class SetupCommandFailed(BoundaryError):
    """A declared setup command exited non-zero. Distinct from every other
    setup-phase failure (a lost interpreter resolution, a failed upload,
    a stream that went quiet, the deadline), which stay fatal: those say
    the machinery or the image is broken, where this says the repo's own
    declared environment did not build."""


SETUP_FILE_MAX_BYTES = 8 * 1024 * 1024

DEFAULT_TOOLS = (
    ToolSpec(
        "python-compileall",
        "python3",
        "{python} -I --version",
        "{python} -I -m compileall -q .",
    ),
)


@dataclass(frozen=True)
class RunnerJob:
    """`diagnose` adds the probe-only Python diagnostics; a review never
    sets it."""

    source_tarball: bytes
    tools: tuple[ToolSpec, ...]
    diagnose: bool = False
    unpack: UnpackLimits = DEFAULT_UNPACK


def refused_archive(data: bytes, limits: UnpackLimits = DEFAULT_UNPACK) -> str | None:
    """Why a source archive may not go to a runner, or None: over the
    archive cap (`limits.max_archive_bytes`), unreadable, or past an
    unpack cap (`source_archive.measure`)."""
    if len(data) > limits.max_archive_bytes:
        return (
            f"source archive is {len(data)} bytes, over the "
            f"{limits.max_archive_bytes}-byte upload limit"
        )
    try:
        measure(data, limits)
    except BoundaryError as exc:
        return str(exc)
    return None


@dataclass(frozen=True)
class ToolRan:
    tool: ToolSpec
    version: str
    exit_code: int | None
    output: str


@dataclass(frozen=True)
class ToolAbsent:
    tool: ToolSpec
    detail: str


ToolResult = ToolRan | ToolAbsent


@dataclass(frozen=True)
class ExecFailed:
    """A check-style exec (the availability probe, interpreter resolution)
    that did not answer. Its tools are not run, and the reason names the
    failure instead of claiming the tool or interpreter is absent."""

    what: str
    exit_code: int | None
    tail: str

    @property
    def detail(self) -> str:
        return f"the {self.what} failed (exit {self.exit_code}): {self.tail}"


@dataclass(frozen=True)
class Diagnostic:
    name: str
    expectation: str
    exit_code: int | None
    detail: str


@dataclass(frozen=True)
class RunnerOutcome:
    """Every text field (the report's note, each tool's version, output or
    detail, each diagnostic's detail) has been through the run's
    `Telemetry.scrub`, the same credential-aware redactor as its events.
    Tool output keeps its lines; it is otherwise bounded only by the exec
    response cap."""

    report: RunnerReport
    results: tuple[ToolResult, ...]
    python: TrustedPython | None = None
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class ProbeOutcome:
    """`stdin_check`, `upload_check`, `egress_check` and the report's note
    have been through `Telemetry.scrub`. `framing_sample` is the raw
    response to a fixed `echo`; it is scrubbed through a surrogate-escape
    decode, so every byte outside a redacted value keeps the framing it
    shows."""

    report: RunnerReport
    available: dict[str, bool]
    framing_sample: bytes
    stdin_check: str
    egress_check: str = "not run"
    upload_check: str = "not run"


@dataclass
class Deadline:
    """Measured on the injected clock. `expired` is set by the wall-clock
    watchdog when it fires, and ends the run whatever the clock says."""

    clock: Clock
    seconds: float
    expired: threading.Event = field(default_factory=threading.Event)
    _start: float = field(init=False)

    def __post_init__(self) -> None:
        self._start = self.clock.monotonic()

    def remaining(self) -> float:
        left = self.seconds - (self.clock.monotonic() - self._start)
        return min(left, 0.0) if self.expired.is_set() else left

    def check(self, step: str) -> float:
        left = self.remaining()
        if left <= 0:
            raise DeadlineExceededError(
                f"deadline of {self.seconds:g}s reached before {step}"
            )
        return left


CreateOutcome = Literal["not started", "unknown", "refused", "settled", "cleaned"]


@dataclass
class _Create:
    """Whether this process's `create` made the runner. `settled` shows it
    did and the Sprite answers, so `settled` and `cleaned` may delete the
    name: `cleaned` is a create whose success status the server sent and
    whose response then stalled -- the status is this run's own answer, so
    the name it names is this run's Sprite -- and this process deleted and
    verified it absent before retrying; the final destroy then verifies
    the name only, deleting nothing, because nothing of this run's can
    land after a create the server had already finished (#934). Another review of
    the same commit uses the same name, which is why a bare `unknown`
    never deletes: a 5xx, a server that never sent a byte, or a dead
    connection does not show the server ever made the Sprite, nor that the
    Sprite is this process's. `refused` is a 4xx answer (nothing was made,
    or the name is someone else's)."""

    outcome: CreateOutcome = "not started"


def _next_nonce() -> str:
    """A fresh per-attempt name suffix: ten hex digits (40 bits) over the
    caller's base, so two attempts deriving the same base draw the same
    name with probability 1 in 2**40. A create the API refuses with a
    4xx (the 409 for a name that exists) deletes nothing. The width is
    for the other case (issue #1037): an owned create whose verdict was
    lost deletes its name (`_clean_the_name`) with no ownership check,
    so a sibling that created the same name would lose its Sprite. The
    width makes that unlikely; it is not a proof of ownership."""
    return secrets.token_hex(5)


@dataclass
class _Attempt:
    """The runner name one create attempt owns. A run with `owned_names`
    starts every attempt -- the first included -- on its own nonce over
    the caller's base name, so a sibling review is unlikely to hold the
    name it is about to create (the odds are `_next_nonce`'s; it is not a
    proof of ownership), and rotates to a fresh nonce after a create whose
    verdict was lost was deleted and verified absent. Without it the name
    is exactly the caller's, deterministic and shared by construction."""

    base: str
    nonce: str = ""

    @property
    def name(self) -> str:
        return f"{self.base}-{self.nonce}" if self.nonce else self.base

    def rotate(self) -> None:
        self.nonce = _next_nonce()


@dataclass(frozen=True)
class _Run:
    api: SpritesApi
    attempt: _Attempt
    deadline: Deadline
    telemetry: Telemetry
    ledger: RunnerLedger
    destroyer: _Destroyer
    first_frame_s: float = FIRST_FRAME_BUDGET_S
    create: _Create = field(default_factory=_Create)
    exec_lock: threading.Lock = field(default_factory=threading.Lock)
    create_retries: int = DEFAULT_CREATE_RETRIES
    create_gate: threading.Semaphore | None = None
    # Whether this run owns its name: `unique_names` minted the current
    # attempt's nonce, so a sibling review is unlikely to hold the name
    # (`_next_nonce` gives the odds) and a create whose verdict was lost
    # may delete it, verify it absent, and retry under a fresh one. False
    # keeps the caller's exact name and the #934-only delete-verify.
    owned_names: bool = False
    setup: SetupSpec | None = None
    # The baked toolchain archive (issue #819, D95): present and matching,
    # the runner provisions from it and never opens egress at all; None
    # falls back to the setup spec, today's path.
    toolchain: ToolchainArchive | None = None
    # The guest path the extract lands at; a test's local runner points it
    # somewhere writable, the live default is the fixed root.
    toolchain_root: str = TOOLCHAIN_ROOT
    # The interpreters the lifecycle's own resolution probes, when the
    # caller names them (the eval run's staged interpreter, D98); None
    # probes the image's trusted shapes.
    python_candidates: Sequence[str] | None = None
    # Counter for the detached execs' own directories, so two detached
    # steps of one run cannot share a started-marker. A counting
    # iterator, because `_Run` is frozen. The nonce keeps one run's
    # directories apart from any a previous run on the same machine --
    # the local runner's host, whose `/tmp` outlives it -- left behind.
    detached_seq: Iterator[int] = field(default_factory=itertools.count)
    detached_nonce: str = field(default_factory=lambda: os.urandom(4).hex())
    # The wakefulness mechanism this run's backend uses (`ports`' two
    # values): `tasks` probes the guest's Tasks socket and holds with
    # tasks; `lease` takes the control-plane keep-awake lease at
    # provisioning and never asks the guest socket. Set once at framing
    # from the api the run carries.
    wakefulness: str = WAKEFULNESS_TASKS
    # Whether the run's last keep-awake lease attempt failed, so the
    # setup and toolchain phases know to try the lease once more.
    lease_failed: list[bool] = field(default_factory=lambda: [False])
    # The note of a setup command that failed under a spec that tolerates
    # it, empty otherwise. Set once, in the provisioning phase, and read
    # by the body (`Session.setup_failure`), so the execution tools can
    # name it instead of running over a half-built environment.
    setup_failure: list[str] = field(default_factory=list)
    # Whether this run's backend needs the in-guest lockdown after the
    # deny-all flip (`guest_lockdown_of`), set once at framing.
    guest_lockdown: bool = False
    # Whether the guest carries the Tasks socket the detached execs'
    # holds need, asked once at the first detached exec and cached: the
    # socket is a property of the image, so the answer does not change
    # under a run. Empty until the first detached exec asks -- or, on a
    # lease-wakefulness run, until this dict records that the decision
    # was made without asking ("lease").
    exec_hold_socket: dict[str, bool] = field(default_factory=dict)
    # The run's own neutral directory. A live Sprite's filesystem is its
    # own, so the shared default is private there; the local runner's
    # concurrent runners share the host's, where a shared directory races
    # the setup files' uploads (two `cat >`s on one path) -- so the run's
    # is derived from its name.
    neutral_dir: str = NEUTRAL_DIR

    @property
    def name(self) -> str:
        """The current attempt's runner name: the caller's base, plus the
        attempt's nonce when the run owns its names."""
        return self.attempt.name


@dataclass(frozen=True)
class _Exec:
    """One exec: the lifecycle stage it belongs to, what it is for (its
    telemetry step), the script, the stdin bytes, and its own budget.
    `idempotent` marks the execs whose re-run cannot corrupt anything --
    the read-only probes, the version checks, the extract that starts by
    removing its own target directory -- which is what makes a verdict
    loss on them retryable; a non-idempotent exec (a tool run, a setup
    command, an upload chunk) raises on its first
    failure and its own owner decides what a retry may re-send."""

    stage: str
    purpose: str
    script: str
    stdin: bytes = b""
    budget_s: float | None = None
    sprite_env: bool = False
    idempotent: bool = False
    quiet: bool = False


# The DNS label limit (RFC 1035) a runner's whole name -- base plus the
# per-attempt nonce -- is held to on the create path: `_provision`
# refuses a longer one. The fork phase does not check.
MAX_RUNNER_NAME_CHARS = 63


def runner_name(
    clock: Clock, token_hex: Callable[[int], str] = secrets.token_hex
) -> str:
    return f"cqa-rev-{clock.now():%Y%m%d-%H%M%S}-{token_hex(3)}"


def event_runner_name(event: PrEvent) -> str:
    """What the name of every runner of one PR commit starts with, so one
    that outlived its controller can be found in the organization's list
    from the event alone (`sweep --event`). A live review adds more to it: a
    lens's digest or `base`, and a random ending. The digest keeps two repos
    with the same PR number and commit apart."""
    key = f"{event.repo}\n{event.pr_number}\n{event.head_sha}".encode()
    digest = hashlib.sha256(key).hexdigest()[:8]
    return f"cqa-rev-pr{event.pr_number}-{event.head_sha[:12]}-{digest}"


def lens_runner_name(event: PrEvent, lens: str) -> str:
    """One Sprite name per lens of a commit. Parallel lenses would collide
    on `event_runner_name` alone, and one lens's cleanup deletes by name,
    so the suffix is 12 hex digits: a collision would delete a sibling's
    Sprite. This is the name's *base*: a live review's per-attempt nonce
    (S2, `_Attempt`) appends `-` plus ten more hex digits, so the whole
    name is 56 characters plus the pull request number's digits --
    `cqa-rev-pr` plus the number, the commit's 12, the repo digest's 8,
    the lens digest's 12 and the nonce's 10, with their four separators
    -- and fits the 63-character DNS label (`MAX_RUNNER_NAME_CHARS`)
    while the number is at most 7 digits. This function does not check
    the length: `_provision` refuses to create a longer name."""
    extra = hashlib.sha256(lens.encode()).hexdigest()[:12]
    return f"{event_runner_name(event)}-{extra}"


# A slot wait is only noted in telemetry once it took this long: a gate
# with room records nothing.
_QUEUED_NOTE_S = 0.1


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def decode_exec_output(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").translate(_FRAMING_BYTES)


def frames_seen(raw: bytes) -> str:
    """Counts of each stream-id byte (0x00-0x04) in a raw exec response,
    e.g. `0x01:1,0x03:1`. Output bytes can collide with these values, so
    this is a diagnostic, not a parse."""
    counts = Counter(b for b in raw if b in _FRAMING_BYTES)
    return ",".join(f"0x{b:02x}:{n}" for b, n in sorted(counts.items())) or "none"


def parse_exit(text: str) -> tuple[int | None, str]:
    """The status on the last `__ATLAS_EXIT__=<n>` line the wrapper prints,
    and the output before it; None when there is no marker.

    The marker is in-band and reported by the guest, so it is evidence,
    not proof: code in the runner that prints its own marker and then
    stops the wrapper before the real one (by killing its shell, say)
    supplies the last one seen. A per-run nonce would not prevent that,
    since the guest can read the wrapper's argv, nonce included, under
    /proc. No tool here executes PR code (compileall only compiles), and
    a forged status could only change what a human-read draft reports.
    An authoritative status needs the exec API's own exit frame, which
    is not documented well enough to rely on (see `frames_seen`)."""
    hits = list(_EXIT_RE.finditer(text))
    if not hits:
        return None, text
    last = hits[-1]
    return int(last.group(1)), text[: last.start()].rstrip("\n")


def probe_script(binaries: tuple[str, ...]) -> str:
    """Resolves each binary without executing it, reporting where it
    resolved to and what that path finally links to."""
    names = " ".join(dict.fromkeys(binaries))
    return (
        f'for b in {names}; do if p=$(command -v "$b" 2>/dev/null); '
        f'then echo "{PROBE_TAG}:present:$b:$p:$(readlink -f "$p" 2>/dev/null)"; '
        f'else echo "{PROBE_TAG}:absent:$b"; fi; done'
    )


def parse_probe(text: str, binaries: tuple[str, ...]) -> dict[str, bool]:
    """Unreported binaries count as absent: the guest is untrusted, and a
    missing answer must become UNKNOWN, not an assumed install."""
    seen = {name: state == "present" for state, name in _PROBE_RE.findall(text)}
    return {b: seen.get(b, False) for b in binaries}


def parse_paths(text: str) -> dict[str, str]:
    """`binary -> resolved path -> link target`, as the untrusted guest
    reported them; a diagnostic only."""
    return {b: f"{p} -> {real}" for b, p, real in _PATH_RE.findall(text)}


def exec_argv(script: str, stdin_len: int, sprite_env: bool = False) -> tuple[str, ...]:
    """`sprite_env` drops the `env -i` prefix and so runs in the Sprite's
    default environment; only probe diagnostics ask for it."""
    feed, redirect = (
        (f"head -c {stdin_len} | ", "") if stdin_len else ("", " </dev/null")
    )
    env = () if sprite_env else ("/usr/bin/env", "-i", *MINIMAL_ENV)
    return (
        *env,
        "/bin/sh",
        "-c",
        f"echo {START_MARKER}; {feed}{{ {script}\n}}{redirect}; echo {EXIT_MARKER}$?",
    )


def strip_start(text: str) -> str:
    _, found, rest = text.partition(f"{START_MARKER}\n")
    return rest if found else text


def guest_text(text: str, max_chars: int) -> str:
    """Untrusted runner output made fit for a one-line note or telemetry
    field: ANSI escape sequences dropped, every run of whitespace or other
    unprintable characters (newlines, carriage returns, control bytes,
    non-ASCII) collapsed to one space, and only the last `max_chars` kept,
    where a failure usually is."""
    flat = _UNPRINTABLE_RE.sub(" ", _ANSI_RE.sub("", text)).strip()
    return flat[-max_chars:] if max_chars > 0 else ""


def _last_int(text: str) -> int | None:
    found = _INT_RE.findall(text)
    return int(found[-1]) if found else None


Trigger = Literal["watchdog", "stop", "final", "sweep"]
# The triggers that destroy a runner from outside its own thread, while
# its create may still be in flight: its deadline, and a stopped review.
_OUTSIDE: frozenset[Trigger] = frozenset({"watchdog", "stop"})


class _Destroyer:
    """Idempotent, thread-safe destroy shared by `finally` and the watchdog.
    Every event it records carries the trigger that caused it."""

    def __init__(
        self,
        api: SpritesApi,
        ledger: RunnerLedger,
        name: str,
        telemetry: Telemetry,
        create: _Create,
        clock: Clock,
    ) -> None:
        self._api, self._ledger, self._name = api, ledger, name
        self._telemetry, self._create, self._clock = telemetry, create, clock
        self._lock = threading.Lock()
        self._status: CleanupStatus | None = None
        self.deleted = False
        # Set once the runner's own thread is past its last destroy.
        self.ended = threading.Event()
        # Set once the Sprite this run's settled create made was deleted
        # and verified absent: nothing of this run's can appear after it.
        self._verified_gone = False
        self._budget_start: float | None = None
        self._budget_of: CreateOutcome = "not started"

    @property
    def gone(self) -> bool:
        return self._status is CleanupStatus.DESTROYED_VERIFIED

    @property
    def left_behind(self) -> str:
        """The runner's name while nothing shows it gone or never made. A
        destroy from outside can find no create just before one is sent, so
        "never made" counts only once the runner's own thread has said it."""
        if self._status is CleanupStatus.NOT_CREATED and self.ended.is_set():
            return ""
        return "" if self.gone else self._name

    def rename(self, name: str) -> None:
        """The create retry's fresh name: after a rotation, every delete
        and verification names the Sprite the retry actually made."""
        with self._lock:
            self._name = name

    def _budget_left(self) -> float:
        """Seconds in which cleanup may still start a call. The budget
        starts with the first destroy that has a Sprite to end, so one that
        ran while the create was in flight spends none of it, and it starts
        again when a retried create settles after an earlier attempt's
        `cleaned` name was checked."""
        outcome = self._create.outcome
        if outcome not in ("settled", "cleaned"):
            return CLEANUP_BUDGET_S
        if self._budget_start is None or (
            outcome == "settled" and self._budget_of != "settled"
        ):
            self._budget_start = self._clock.monotonic()
            self._budget_of = outcome
        return CLEANUP_BUDGET_S - (self._clock.monotonic() - self._budget_start)

    def destroy(self, trigger: Trigger) -> CleanupStatus:
        """Only the watchdog and a stopped review (`_OUTSIDE`) can run
        while `create` is still in flight. Any other trigger destroys
        again even after one of them did, because a create in flight then
        can settle after it; for the same reason neither clears the ledger
        entry. Once a settled create's Sprite was deleted and verified
        absent, a later destroy sends nothing and only clears that entry.
        No trigger deletes unless this process's create settled or was
        cleaned: with the create refused or never started nothing was
        made here, so the result is NOT_CREATED; with its outcome unknown
        the Sprite may be another review's, so the entry stays for a
        `sweep --force-live` the operator runs and the result is
        DESTROY_UNVERIFIED. A telemetry write failure must not stop
        cleanup, so cleanup is redone untraced and
        the error re-raised, carrying the cleanup result as a note.

        Cleanup has `CLEANUP_BUDGET_S` from the first destroy that has a
        Sprite to end (`_budget_left`): a destroy waits for another one
        only that long, and starts no call once it is spent. Cut short, it
        reports DESTROY_UNVERIFIED and leaves the ledger entry for
        `sweep --force-live`."""
        if not self._lock.acquire(timeout=max(self._budget_left(), 0.0)):
            if trigger not in _OUTSIDE:
                self.ended.set()
            return self._budget_spent(self._telemetry, trigger, "waiting for a destroy")
        try:
            if self._status is None or trigger not in _OUTSIDE:
                try:
                    self._status = self._destroy(self._telemetry, trigger)
                except OSError as exc:
                    self._status = self._destroy(_quiet(), trigger)
                    exc.add_note(
                        f"runner {self._name} cleanup after the telemetry write "
                        f"failure: {self._status.value}"
                    )
                    raise
            return self._status
        finally:
            if trigger not in _OUTSIDE:
                self.ended.set()
            self._lock.release()

    def _budget_spent(
        self, telemetry: Telemetry, trigger: Trigger, during: str
    ) -> CleanupStatus:
        telemetry.record(
            "destroy", "cleanup budget spent", {"trigger": trigger},
            status=ERROR,
            error=f"cleanup budget of {CLEANUP_BUDGET_S:g}s spent {during}",
        )  # fmt: skip
        return self._outcome(telemetry, trigger, CleanupStatus.DESTROY_UNVERIFIED)

    def _destroy(self, telemetry: Telemetry, trigger: Trigger) -> CleanupStatus:
        if trigger == "watchdog":
            telemetry.record("watchdog", "fired", {"runner": self._name})
        if self._verified_gone:
            telemetry.record("destroy", "already verified absent", {"trigger": trigger})
            return self._outcome(telemetry, trigger, self._absent(trigger))
        outcome = self._create.outcome
        if outcome == "cleaned":
            # The success-stall create had already completed server-side
            # when its cleanup deleted it, so nothing of this run's can
            # land later: the final check is verification only. A name
            # present now did not come from this run -- a sibling review's
            # landing between the cleanup and this check is the sweep's
            # call to delete, not this run's (#934 fix round 2).
            if self._budget_left() <= 0:
                return self._budget_spent(
                    telemetry, trigger, "before the existence check"
                )
            return self._outcome(
                telemetry, trigger, self._verified_status(telemetry, trigger)
            )
        if outcome != "settled":
            return self._without_delete(telemetry, trigger)
        if self._budget_left() <= 0:
            return self._budget_spent(telemetry, trigger, "before a delete")
        if not self._delete(telemetry, trigger):
            if self._budget_left() <= 0:
                return self._budget_spent(telemetry, trigger, "deleting")
            return self._outcome(telemetry, trigger, CleanupStatus.DESTROY_UNVERIFIED)
        if self._budget_left() <= 0:
            return self._budget_spent(telemetry, trigger, "before the existence check")
        status = self._verified_status(telemetry, trigger)
        self._verified_gone = status is CleanupStatus.DESTROYED_VERIFIED
        return self._outcome(telemetry, trigger, status)

    def _outcome(
        self, telemetry: Telemetry, trigger: Trigger, status: CleanupStatus
    ) -> CleanupStatus:
        telemetry.record(
            "destroy", "outcome", {"trigger": trigger, "cleanup": status.value}
        )
        return status

    def _without_delete(self, telemetry: Telemetry, trigger: Trigger) -> CleanupStatus:
        create = self._create.outcome
        telemetry.record(
            "destroy", "no delete",
            {"runner": self._name, "trigger": trigger, "create": create},
        )  # fmt: skip
        if create == "unknown":
            return self._outcome(telemetry, trigger, CleanupStatus.DESTROY_UNVERIFIED)
        if trigger not in _OUTSIDE:
            self._ledger.clear(self._name)
        return self._outcome(telemetry, trigger, CleanupStatus.NOT_CREATED)

    def _verified_status(self, telemetry: Telemetry, trigger: Trigger) -> CleanupStatus:
        if not self._verified_absent(telemetry, trigger):
            return CleanupStatus.DESTROY_UNVERIFIED
        return self._absent(trigger)

    def _absent(self, trigger: Trigger) -> CleanupStatus:
        if trigger not in _OUTSIDE:
            self._ledger.clear(self._name)
        return CleanupStatus.DESTROYED_VERIFIED

    def _removal(self, telemetry: Telemetry, trigger: Trigger) -> _Removal:
        return _Removal(
            self._api, self._name, telemetry, self._budget_left, {"trigger": trigger}
        )

    def _delete(self, telemetry: Telemetry, trigger: Trigger) -> bool:
        try:
            result = self._removal(telemetry, trigger).delete(
                "destroy", "delete attempt {}".format
            )
        except BoundaryError:
            return False
        self.deleted = self.deleted or result == "deleted"
        return True

    def _verified_absent(self, telemetry: Telemetry, trigger: Trigger) -> bool:
        """The existence check that decides verified. A Sprite still present
        at the end is the verdict's answer either way: the ledger record
        stays for the sweep."""
        try:
            return self._removal(telemetry, trigger).absent(
                "verify",
                lambda n: f"existence re-check {n}" if n else "existence check",
            )
        except BoundaryError:
            return False


@dataclass(frozen=True)
class _Removal:
    """Deletes one Sprite name and proves it absent, for a runner's cleanup
    and for a create whose answer was lost. Both calls are safe to repeat,
    so a 429 or a lost answer is retried on `VERDICT_BACKOFF`, a wait the
    server named honored. The first try of each call is always sent; `left`
    is the time the retries and waits may still take, and a wait that does
    not fit in it ends them. `fields` go on every event."""

    api: SpritesApi
    name: str
    telemetry: Telemetry
    left: Callable[[], float]
    fields: Fields

    def delete(self, stage: str, step: Callable[[int], str]) -> str:
        """A 404 is the outcome a cleanup wants (another destroy got there
        first, or the create never landed), so it is not an error. `step`
        names the event of each try, counted from 1."""
        tries = itertools.count(1)
        return self._retried(
            stage,
            "delete",
            lambda: self.telemetry.span(
                stage,
                step(next(tries)),
                lambda: _delete_tolerating_absent(self.api, self.name),
                self.fields,
                lambda result: {"result": result},
            ),
        )

    def absent(self, stage: str, step: Callable[[int], str]) -> bool:
        """The existence check, with the delete settle re-checks a backend
        that names them earns: a delete the control plane confirmed can
        still be followed by a check that briefly reports the Sprite present
        (the read-after-delete lag the 2026-12-09 sweep measured on the
        beta), so that lag is waited out on a bounded schedule -- each check
        its own recorded span, named by `step`, 0 the first -- before the
        name counts as present. A backend that names no re-checks checks
        once."""
        rechecks = _delete_settle_rechecks(self.api)
        check = 0

        def listed() -> bool:
            return self.telemetry.span(
                stage,
                step(check),
                lambda: self.api.exists(self.name),
                self.fields,
                lambda found: {"present": found},
            )

        while True:
            if not self._retried(stage, "existence check", listed):
                return True
            if check >= rechecks:
                return False
            wait = min(
                DELETE_SETTLE_BASE_S * 2**check,
                DELETE_SETTLE_MAX_S,
                max(self.left(), 0.0),
            )
            if wait <= 0.0:
                return False
            check += 1
            self.telemetry.record(
                stage,
                "delete settle wait",
                {
                    **self.fields,
                    "attempt": check,
                    "wait_s": round(wait, 1),
                    "present": True,
                },
            )
            _sleep(wait)

    def _retried[T](self, stage: str, purpose: str, call: Callable[[], T]) -> T:
        return _retrying(
            self.telemetry, VERDICT_BACKOFF, call, stage=stage, purpose=purpose,
            lost=_is_verdict_loss, pause=self._pause, fields=self.fields,
        )  # fmt: skip

    def _pause(self, delay: float) -> bool:
        if delay >= self.left():
            return False
        _sleep(delay)
        return self.left() > 0


def _delete_settle_rechecks(api: SpritesApi) -> int:
    """The delete settle re-checks the backend behind one api earns: the
    adapter's own count, capped, and zero for an api that names none --
    the fakes, the Sprites 1 client and every existing consumer keep the
    single check they were built with."""
    value = getattr(api, "delete_settle_rechecks", 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return min(value, DELETE_SETTLE_RECHECK_CAP)


def runners_named(api: SpritesApi, prefix: str) -> tuple[str, ...]:
    """Every Sprite of the organization whose name starts with `prefix`. Like
    a cleanup's calls, a 429 or a lost answer is retried on
    `VERDICT_BACKOFF`, within `CLEANUP_BUDGET_S`."""
    return read_retries(
        "sweep", "Sprites list", lambda left_s: api.names(prefix), CLEANUP_BUDGET_S
    )


def read_retries[T](
    stage: str, purpose: str, call: Callable[[float], T], budget_s: float
) -> T:
    """One read outside a run's own deadline: a 429 or a lost answer is
    retried on `VERDICT_BACKOFF`. `call` is given what is left of
    `budget_s`, and a wait that would use it up ends the retries."""
    clock = SystemClock()
    until = clock.monotonic() + budget_s

    def pause(delay: float) -> bool:
        if clock.monotonic() + delay >= until:
            return False
        _sleep(delay)
        return clock.monotonic() < until

    return _retrying(
        _quiet(), VERDICT_BACKOFF, lambda: call(until - clock.monotonic()),
        stage=stage, purpose=purpose, lost=_is_verdict_loss, pause=pause,
    )  # fmt: skip


def destroy_runner(
    api: SpritesApi,
    ledger: RunnerLedger,
    name: str,
    telemetry: Telemetry | None = None,
) -> CleanupStatus:
    """For a runner no live review is creating (a sweep): whatever create
    the review that recorded it made is taken to have settled by now."""
    return _sweep_one(api, ledger, name, telemetry or _quiet()).cleanup


@dataclass(frozen=True)
class Swept:
    """`deleted` is False when the runner was already absent. `kept` is
    set when the record was left alone because it belongs to another
    sandbox backend's organization: a 404 from this backend's
    organization is not evidence about that one, so this sweep neither
    destroys nor clears it."""

    cleanup: CleanupStatus
    deleted: bool
    kept: str | None = None


def _sweep_one(
    api: SpritesApi, ledger: RunnerLedger, name: str, telemetry: Telemetry
) -> Swept:
    destroyer = _Destroyer(
        api, ledger, name, telemetry, _Create("settled"), SystemClock()
    )
    return Swept(destroyer.destroy("sweep"), destroyer.deleted)


def _quiet() -> Telemetry:
    return Telemetry(SystemClock())


class ReviewRunners:
    """The runners one review has started, so a stopped review can end them.

    Runners live on pool and background threads, and a stop signal reaches
    only the main thread. `stop` ends each runner the way its own deadline
    does: the deadline expires, so its next step is refused, and the Sprite
    is destroyed, which ends an exec in flight. A runner framed after the
    stop starts expired and creates nothing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._framed: list[tuple[Deadline, _Destroyer]] = []
        self._until = 0.0
        self.stopped = False

    @property
    def until(self) -> float | None:
        """When the wait of a stop that was made ends, else None."""
        return self._until if self.stopped else None

    def add(self, deadline: Deadline, destroyer: _Destroyer) -> None:
        with self._lock:
            self._framed.append((deadline, destroyer))
            if self.stopped:
                deadline.expired.set()

    def stop(self, until: float) -> None:
        """End every runner, side by side, and wait for that until `until`
        on `time.monotonic`. A runner whose create was in flight has
        nothing to delete yet: its own thread deletes it once the create
        settles, and that is waited for too. Safe to call again: the first
        call's `until` stands, so two never wait for two budgets."""
        with self._lock:
            if self.stopped:
                until = min(until, self._until)
            self.stopped, self._until = True, until
            framed = tuple(self._framed)
        threads: list[threading.Thread] = []
        for deadline, destroyer in framed:
            expire = context_target(_expire, deadline, destroyer, "stop")
            thread = threading.Thread(
                target=expire, name="atlas-stop-runner", daemon=True
            )
            try:
                thread.start()
            except RuntimeError:  # thread exhaustion: one after another then
                expire()
            else:
                threads.append(thread)
        for thread in threads:
            thread.join(max(until - time.monotonic(), 0.0))
        for _, destroyer in framed:
            if not destroyer.gone:
                destroyer.ended.wait(max(until - time.monotonic(), 0.0))


_review_runners: ContextVar[ReviewRunners | None] = ContextVar(
    "atlas_review_runners", default=None
)


@contextmanager
def review_runners() -> Iterator[ReviewRunners]:
    """Collect the runners started in this context and in the threads that
    inherit it, and end them when the block is left by an exception, a stop
    signal's `KeyboardInterrupt` included."""
    runners = ReviewRunners()
    token = _review_runners.set(runners)
    try:
        yield runners
    except BaseException:
        runners.stop(time.monotonic() + CLEANUP_BUDGET_S)
        raise
    finally:
        _review_runners.reset(token)


def stop_review_runners(until: float) -> None:
    """End the runners of the review this thread works for, if any."""
    runners = _review_runners.get()
    if runners is not None:
        runners.stop(until)


def review_stopped() -> bool:
    """Whether the review this thread works for was stopped."""
    runners = _review_runners.get()
    return runners is not None and runners.stopped


class RunnerStop:
    """Ends one runner from outside the thread it runs on, the way its own
    deadline does: the deadline expires, so its next step is refused, and
    the Sprite is destroyed, which ends an exec in flight. `covering` names
    the runner: the next one started in its block. One started after the
    stop is expired from the start and creates nothing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._framed: tuple[Deadline, _Destroyer] | None = None
        self.stopped = False

    @contextmanager
    def covering(self) -> Iterator[None]:
        token = _runner_stop.set(self)
        try:
            yield
        finally:
            _runner_stop.reset(token)

    def add(self, deadline: Deadline, destroyer: _Destroyer) -> None:
        with self._lock:
            self._framed = (deadline, destroyer)
            if self.stopped:
                deadline.expired.set()

    def stop(self) -> None:
        """Expire the runner, then delete it. With its create in flight
        there is nothing to delete yet: its own thread deletes it once the
        create settles."""
        with self._lock:
            self.stopped = True
            framed = self._framed
        if framed is not None:
            _expire(*framed, "stop")

    @property
    def left_behind(self) -> str:
        """The name of a runner that may still exist, or empty."""
        framed = self._framed
        return "" if framed is None else framed[1].left_behind


_runner_stop: ContextVar[RunnerStop | None] = ContextVar(
    "atlas_runner_stop", default=None
)


Body = Callable[[_Run], str]


def _frame(
    api: SpritesApi,
    ledger: RunnerLedger,
    *,
    name: str,
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry,
    first_frame_s: float,
    create_retries: int = DEFAULT_CREATE_RETRIES,
    create_gate: threading.Semaphore | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    unique_names: bool = False,
) -> tuple[_Run, _Destroyer]:
    """One run's frame, shared by the disposable lifecycle and the
    prepared base's: the deadline, the per-attempt name, the create state
    and the destroyer, the ledger entry written before anything is
    created. The watchdog is the caller's to arm, because the two
    lifecycles end differently."""
    deadline = Deadline(clock, deadline_s)
    attempt = _Attempt(name, _next_nonce() if unique_names else "")
    create = _Create()
    destroyer = _Destroyer(api, ledger, attempt.name, telemetry, create, clock)
    run = _Run(
        api, attempt, deadline, telemetry, ledger, destroyer,
        first_frame_s=first_frame_s,
        create=create, owned_names=unique_names,
        create_retries=create_retries, create_gate=create_gate,
        setup=setup, python_candidates=python_candidates,
        toolchain=toolchain, toolchain_root=toolchain_root,
        wakefulness=wakefulness_of(api),
        guest_lockdown=guest_lockdown_of(api),
        neutral_dir=f"{NEUTRAL_DIR}-{name}",
    )  # fmt: skip
    ledger.record(run.name)
    telemetry.record("ledger", "record runner name", {"runner": run.name})
    runners = _review_runners.get()
    if runners is not None:
        runners.add(deadline, destroyer)
    stop = _runner_stop.get()
    if stop is not None:
        stop.add(deadline, destroyer)
    return run, destroyer


def _expire(deadline: Deadline, destroyer: _Destroyer, trigger: Trigger) -> None:
    """End a runner from outside its own thread."""
    deadline.expired.set()
    destroyer.destroy(trigger)


def _watchdog_for(
    deadline_s: float, deadline: Deadline, destroyer: _Destroyer
) -> threading.Timer:
    """The deadline's own destroy: armed for the run's whole life, so a
    runner the caller never ends -- a prepared base the review lost track
    of included -- still dies at the wall."""
    watchdog = threading.Timer(
        max(deadline_s, 0.0), context_target(_expire, deadline, destroyer, "watchdog")
    )
    watchdog.daemon = True
    watchdog.start()
    return watchdog


def _unarmed_report(run: _Run, destroyer: _Destroyer, exc: Exception) -> RunnerReport:
    """A watchdog that could not start leaves the run without its
    deadline wall, so nothing of the review runs on it: the final
    destroy runs (it is idempotent, clears the ledger entry `_frame`
    wrote, and finds no runner yet created) and the report is a failure
    naming the launch error, the way `fleet.start` settles a thread that will not start."""
    with held():
        cleanup = destroyer.destroy("final")
    note = run.telemetry.scrub(f"the deadline watchdog could not start: {exc}")
    return RunnerReport(RunnerStatus.FAILED, cleanup, run.name, note)


def _disposable(
    api: SpritesApi,
    ledger: RunnerLedger,
    body: Body,
    *,
    name: str,
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry,
    first_frame_s: float,
    create_retries: int = DEFAULT_CREATE_RETRIES,
    create_gate: threading.Semaphore | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    unique_names: bool = False,
    fork_from: tuple[str, str] | None = None,
) -> RunnerReport:
    """Run `body` on a fresh, policy-verified Sprite; always destroy it.
    `fork_from`, when given, names the prepared base and its checkpoint:
    the runner is forked from that checkpoint instead of created and
    provisioned -- the staging and the deny-all flip are the base's own
    work -- and the fork's inherited policy is verified before anything
    of the review runs."""
    run, destroyer = _frame(
        api, ledger, name=name, deadline_s=deadline_s, clock=clock,
        telemetry=telemetry, first_frame_s=first_frame_s,
        create_retries=create_retries, create_gate=create_gate, setup=setup,
        python_candidates=python_candidates, toolchain=toolchain,
        toolchain_root=toolchain_root, unique_names=unique_names,
    )  # fmt: skip
    try:
        watchdog = _watchdog_for(deadline_s, run.deadline, destroyer)
    except RuntimeError as exc:  # thread exhaustion: no deadline wall to run under
        return _unarmed_report(run, destroyer, exc)
    try:
        guarded = _guarded(run, body, fork_from=fork_from)
    finally:
        watchdog.cancel()
        with held():
            cleanup = destroyer.destroy("final")
    return RunnerReport(
        guarded.status,
        cleanup,
        run.name,
        guarded.note,
        guarded.failure,
        guarded.step,
    )


class PreparedSprite:
    """The review's one prepared base Sprite: provisioned and staged once,
    then kept alive for the fork fan-out -- this is the one runner whose
    lifecycle does not destroy itself on the way out. `dispose` ends it
    (the watchdog cancelled, the destroy run under the hold) and answers
    the final report with the destroy's own cleanup status; the deadline's
    watchdog destroys it too, and the destroyer is idempotent, so a base
    the review lost track of still dies at the wall. A watchdog that could
    not start leaves `None` here: the base was already destroyed and the
    handle's status is FAILED."""

    def __init__(
        self,
        name: str,
        status: RunnerStatus,
        note: str,
        destroyer: _Destroyer,
        watchdog: threading.Timer | None,
    ) -> None:
        self.name = name
        self.status = status
        self.note = note
        self._destroyer = destroyer
        self._watchdog = watchdog

    @property
    def left_behind(self) -> str:
        """The Sprite's name while nothing shows it gone, "" otherwise."""
        return self._destroyer.left_behind

    def dispose(self) -> RunnerReport:
        """End the prepared base: the watchdog cancelled, the destroy run
        under the hold, the report carrying the destroy's own verdict."""
        if self._watchdog is not None:
            self._watchdog.cancel()
        with held():
            cleanup = self._destroyer.destroy("final")
        return RunnerReport(self.status, cleanup, self.name, self.note)


def prepare_sprite(
    api: SpritesApi,
    ledger: RunnerLedger,
    body: Body,
    *,
    name: str,
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry | None = None,
    first_frame_s: float = FIRST_FRAME_BUDGET_S,
    create_retries: int = DEFAULT_CREATE_RETRIES,
    create_gate: threading.Semaphore | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    unique_names: bool = True,
) -> PreparedSprite:
    """The prepared base a fork-based review forks every lens from: the
    same provision path a lens runner takes -- create through the gate,
    the setup or toolchain phase with egress, the deny-all flip and its
    read-back, the memory limit -- then `body`, which stages the review's
    trees and takes the checkpoint. Unlike the disposable lifecycle the
    Sprite is NOT destroyed on the way out: the whole point is that the
    forks come from it afterwards. A prepare that fails destroys before
    returning -- a failed base leaves nothing outstanding for the sweep
    beyond what its ledger entry already names -- and the report carries
    what happened; the deadline's watchdog bounds the kept base either
    way."""
    run, destroyer = _frame(
        api, ledger, name=name, deadline_s=deadline_s, clock=clock,
        telemetry=telemetry or Telemetry(clock), first_frame_s=first_frame_s,
        create_retries=create_retries, create_gate=create_gate, setup=setup,
        python_candidates=python_candidates, toolchain=toolchain,
        toolchain_root=toolchain_root, unique_names=unique_names,
    )  # fmt: skip
    try:
        watchdog = _watchdog_for(deadline_s, run.deadline, destroyer)
    except RuntimeError as exc:  # thread exhaustion: no deadline wall to run under
        report = _unarmed_report(run, destroyer, exc)
        return PreparedSprite(run.name, report.status, report.note, destroyer, None)
    try:
        status, note, _failure, _step = _guarded(run, body)
    except BaseException:
        watchdog.cancel()
        with held():
            destroyer.destroy("final")
        raise
    if status is not RunnerStatus.COMPLETED:
        watchdog.cancel()
        with held():
            destroyer.destroy("final")
    # From here the caller's `dispose` ends the base, not this thread.
    destroyer.ended.set()
    # The handle names the Sprite the attempt actually made: the per-
    # attempt nonce is part of the run's name, and the forks fork from
    # the Sprite that exists, not the base they were aimed at.
    return PreparedSprite(run.name, status, note, destroyer, watchdog)


class _Guarded(NamedTuple):
    status: RunnerStatus
    note: str
    failure: str = ""
    step: str = ""


def failure_class(exc: BaseException) -> str:
    """The fixed label (`skip_causes`) for a runner failure, chosen from
    the exception's type alone -- never its message, which can quote URLs
    and runner output (issue #926)."""
    if isinstance(exc, PolicyNotEnforcedError):
        return skip_causes.EGRESS_NOT_ENFORCED
    if isinstance(exc, DeadlineExceededError):
        return skip_causes.RUNNER_DEADLINE
    if isinstance(exc, StreamTimeoutError):
        return skip_causes.EXEC_TIMEOUT
    return skip_causes.RUNNER_FAILED


def _guarded(
    run: _Run, body: Body, fork_from: tuple[str, str] | None = None
) -> _Guarded:
    """Steps that are never fatal (diagnostics, the stdin check) swallow
    their own errors, so a body can return normally after the deadline
    passed; that run is not complete either. A `fork_from` runner's
    provisioning is the fork phase, not a create. A failure carries its
    fixed label and the failing span's name beside the note."""
    try:
        if fork_from is None:
            _provision(run)
        else:
            _fork_phase(run, *fork_from)
        note = body(run)
    except DeadlineExceededError as exc:
        return _deadline_reached(run, str(exc), failure_step(exc))
    except CreateRefusedError:
        raise
    except BoundaryError as exc:
        if run.deadline.remaining() <= 0:
            return _deadline_reached(run, f"deadline reached: {exc}", failure_step(exc))
        return _Guarded(
            RunnerStatus.FAILED,
            run.telemetry.scrub(str(exc)),
            failure_class(exc),
            failure_step(exc),
        )
    if run.deadline.remaining() <= 0:
        return _deadline_reached(run, f"deadline reached by the last step ({note})")
    return _Guarded(RunnerStatus.COMPLETED, run.telemetry.scrub(note))


def _deadline_reached(run: _Run, note: str, step: str = "") -> _Guarded:
    run.telemetry.record("deadline", "exceeded", status=ERROR, error=note)
    return _Guarded(
        RunnerStatus.DEADLINE_EXCEEDED,
        run.telemetry.scrub(note),
        skip_causes.RUNNER_DEADLINE,
        step,
    )


@dataclass(frozen=True)
class Session:
    """One live, policy-verified runner handed to a `run_session` body.
    Every exec goes through the one exec wrapper (`exec_argv`) under the
    run's deadline and is recorded in its telemetry; scripts are
    controller-built and their output is untrusted."""

    _run: _Run

    def exec(
        self,
        purpose: str,
        script: str,
        *,
        stage: str = "session",
        budget_s: float | None = None,
    ) -> tuple[int | None, str]:
        """The script's exit status (None with no marker) and its output,
        from `parse_exit`. Raises `BoundaryError` (a `StreamTimeoutError`
        when output stopped) and `DeadlineExceededError`."""
        return _exec(self._run, _Exec(stage, purpose, script, budget_s=budget_s))

    @property
    def setup_failure(self) -> str:
        """The note of the declared setup command that failed and was
        tolerated, or empty when the environment built (or none was
        declared)."""
        return self._run.setup_failure[0] if self._run.setup_failure else ""

    @property
    def setup_outputs(self) -> tuple[str, ...]:
        """The declared setup outputs (D1266) when the environment built,
        else nothing: a failed setup's outputs are not linked anywhere."""
        spec = self._run.setup
        if spec is None or self._run.setup_failure:
            return ()
        return spec.outputs

    def prove_egress(self) -> None:
        """The behavioral egress proof every runner with a setup or
        toolchain phase already runs after the deny-all flip, on demand:
        the self-test runs it on a bare runner so a lockdown that reads
        back deny-all but still connects out is caught between reviews.
        Raises `PolicyNotEnforcedError` on `OPEN`, as the provisioning
        does."""
        _egress_proof(self._run)

    def upload(self, data: bytes, path: str, purpose: str) -> None:
        """Writes `data` to the controller-chosen `path` and verifies the
        guest holds exactly those bytes (one `fs/write` request and its
        digest gate, the chunked exec fallback when the API has no write
        endpoint); raises unless the bytes are verified."""
        _upload(self._run, data, path, purpose)


def run_session(
    api: SpritesApi,
    ledger: RunnerLedger,
    body: Callable[[Session], str],
    *,
    name: str,
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry | None = None,
    first_frame_s: float = FIRST_FRAME_BUDGET_S,
    create_retries: int = DEFAULT_CREATE_RETRIES,
    create_gate: threading.Semaphore | None = None,
    setup: SetupSpec | None = None,
    python_candidates: Sequence[str] | None = None,
    toolchain: ToolchainArchive | None = None,
    toolchain_root: str = TOOLCHAIN_ROOT,
    unique_names: bool = False,
    fork_from: tuple[str, str] | None = None,
) -> RunnerReport:
    """`body` on a fresh disposable runner with the same lifecycle as a
    review: recorded in the ledger, provisioned deny-all and verified,
    bounded by the deadline and its watchdog, always destroyed. The body's
    return value is the report's note. `create_gate`, when given, is how
    many creates may be in flight at once across the callers sharing it;
    `create_retries` is how many times a 429'd create waits and retries.
    `unique_names` gives every create attempt its own nonce over `name`,
    so the run owns the name and a create whose verdict was lost is
    deleted, verified absent, and retried under a fresh one; the default
    keeps the caller's exact name. A `setup` spec (issue #819, D95) runs
    the repo's declared setup commands with egress still allowed, before
    the deny-all flip and before anything of the review -- the body
    included -- executes; every exec after the flip runs under verified
    deny-all. A `toolchain` archive, when given instead, replaces that
    phase: the baked toolchain is uploaded and extracted on the fresh
    runner, which never needs egress at all, and the flip follows the
    extract. `fork_from`, when given, names the prepared base and its
    checkpoint instead: the runner is forked from that checkpoint -- no
    create call of its own, no create gate -- and the fork phase verifies
    the inherited deny-all before anything of the review runs."""
    return _disposable(
        api, ledger, lambda run: body(Session(run)), name=name,
        deadline_s=deadline_s, clock=clock,
        telemetry=telemetry or Telemetry(clock), first_frame_s=first_frame_s,
        create_retries=create_retries, create_gate=create_gate,
        setup=setup, python_candidates=python_candidates,
        toolchain=toolchain, toolchain_root=toolchain_root,
        unique_names=unique_names, fork_from=fork_from,
    )  # fmt: skip


def run_disposable(
    api: SpritesApi,
    ledger: RunnerLedger,
    job: RunnerJob,
    *,
    name: str,
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry | None = None,
    first_frame_s: float = FIRST_FRAME_BUDGET_S,
    create_retries: int = DEFAULT_CREATE_RETRIES,
    create_gate: threading.Semaphore | None = None,
    unique_names: bool = False,
) -> RunnerOutcome:
    """The review's exec sequence: tool check, upload, unpack, then each
    available tool. An archive over the upload cap, or one
    that is unreadable or unpacks past `job.unpack`, is refused before
    anything is created or recorded in the ledger."""
    telemetry = telemetry or Telemetry(clock)
    size = len(job.source_tarball)
    refused = refused_archive(job.source_tarball, job.unpack)
    if refused is not None:
        note = f"{refused}; no runner was created"
        telemetry.record(
            "upload", "size check", {"bytes": size, "limit": job.unpack.max_archive_bytes},
            status=ERROR, error=note,
        )  # fmt: skip
        return RunnerOutcome(
            RunnerReport(RunnerStatus.FAILED, CleanupStatus.NOT_CREATED, name, note),
            (),
        )
    results: list[ToolResult] = []
    pythons: list[TrustedPython | None] = []
    diagnostics: list[Diagnostic] = []

    def body(run: _Run) -> str:
        found = _Found(_probe(run, job.tools), _python_for(run, job))
        pythons.append(found.trusted_python)
        diagnostics.extend(_diagnose(run, diagnostics_before_unpack(), job.diagnose))
        _upload(run, job.source_tarball)
        _unpack(run, job.unpack)
        results.extend(_tool(run, tool, found) for tool in job.tools)
        after = diagnostics_after_unpack(
            found.trusted_python, WORKDIR, DIAGNOSTIC_BOUND_S
        )
        diagnostics.extend(_diagnose(run, after, job.diagnose))
        return f"{len(results)} tool(s) attempted"

    report = _disposable(
        api, ledger, body, name=name, deadline_s=deadline_s, clock=clock,
        telemetry=telemetry, first_frame_s=first_frame_s,
        create_retries=create_retries, create_gate=create_gate,
        unique_names=unique_names,
    )  # fmt: skip
    scrub = telemetry.scrub
    return RunnerOutcome(
        report,
        tuple(_scrubbed(result, scrub) for result in results),
        next(iter(pythons), None),
        tuple(replace(d, detail=scrub(d.detail)) for d in diagnostics),
    )


def _scrubbed(result: ToolResult, scrub: Callable[[str], str]) -> ToolResult:
    match result:
        case ToolRan(version=version, output=output):
            return replace(result, version=scrub(version), output=scrub(output))
        case ToolAbsent(detail=detail):
            return replace(result, detail=scrub(detail))
    raise TypeError(f"not a tool result: {result!r}")  # pragma: no cover


def probe_runner(
    api: SpritesApi,
    ledger: RunnerLedger,
    tools: tuple[ToolSpec, ...],
    *,
    name: str,
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry | None = None,
    first_frame_s: float = FIRST_FRAME_BUDGET_S,
) -> ProbeOutcome:
    """The live-protocol check: provision, probe tools, capture one raw exec
    response for framing, round-trip stdin, round-trip the upload payloads
    a live exec was seen to truncate, try to connect out, destroy. Runs
    nothing from a PR: the upload payloads are controller-built constants."""
    found: dict[str, bool] = {}
    sample: list[bytes] = []
    stdin_check: list[str] = []
    upload_check: list[str] = []
    egress_check: list[str] = []

    def body(run: _Run) -> str:
        probed = _probe(run, tools)
        sample.append(
            _raw_exec(
                run,
                _Exec(
                    "probe",
                    "framing check",
                    f"echo {FRAMING_CHECK}",
                    idempotent=True,
                ),
            )
        )
        stdin_check.append(_stdin_roundtrip(run))
        upload_check.append(_upload_check(run))
        egress_check.append(_egress_check(run))
        if isinstance(probed, ExecFailed):
            return probed.detail
        found.update(probed)
        return f"probed {len(found)} binar{'y' if len(found) == 1 else 'ies'}"

    telemetry = telemetry or Telemetry(clock)
    report = _disposable(
        api, ledger, body, name=name, deadline_s=deadline_s, clock=clock,
        telemetry=telemetry, first_frame_s=first_frame_s,
    )  # fmt: skip
    return ProbeOutcome(
        report,
        found,
        _scrub_bytes(b"".join(sample), telemetry.scrub),
        telemetry.scrub(stdin_check[0]) if stdin_check else "not run",
        telemetry.scrub(egress_check[0]) if egress_check else "not run",
        telemetry.scrub(upload_check[0]) if upload_check else "not run",
    )


def _scrub_bytes(raw: bytes, scrub: Callable[[str], str]) -> bytes:
    text = raw.decode("utf-8", "surrogateescape")
    return scrub(text).encode("utf-8", "surrogateescape")


def run_joined(threads: Sequence[threading.Thread]) -> None:
    """Start every thread and join them all. A start that raised must not
    leave its started siblings running past this call: the caller's
    bookkeeping (review lock, telemetry sink) moves on when it returns, so
    whatever started is joined here first -- its Sprite destroyed with the
    rest -- before the error propagates."""
    started: list[threading.Thread] = []
    try:
        for thread in threads:
            thread.start()
            started.append(thread)
    finally:
        for thread in started:
            thread.join()


def probe_concurrently(
    api: SpritesApi,
    ledger: RunnerLedger,
    tools: tuple[ToolSpec, ...],
    *,
    names: Sequence[str],
    deadline_s: float,
    clock: Clock,
    telemetry: Telemetry | None = None,
    first_frame_s: float = FIRST_FRAME_BUDGET_S,
) -> tuple[ProbeOutcome, ...]:
    """Several protocol probes in flight at once (issue #913): the live
    failures the probe exists to catch -- short chunked uploads, a
    deny-all flip the behavioral check races -- only appeared with
    several Sprites running concurrently, so the probe runs this many
    runners at once. Each is its own disposable runner -- created,
    probed, destroyed in its own thread -- and every thread is joined
    before this returns, so no Sprite outlives the probe whatever any
    sibling did; a thread that ended without an outcome is the failure
    it is, raised after the joins -- the lowest-index runner's error,
    with a note naming the siblings that also failed. The telemetry is
    one shared sink: the runners' events interleave in it, in the order
    they happened."""
    outcomes: list[ProbeOutcome | None] = [None] * len(names)
    failures: list[tuple[int, BaseException]] = []

    def probe_one(index: int, name: str) -> None:
        try:
            outcomes[index] = probe_runner(
                api, ledger, tools, name=name, deadline_s=deadline_s,
                clock=clock, telemetry=telemetry, first_frame_s=first_frame_s,
            )  # fmt: skip
        except BaseException as exc:  # noqa: BLE001 -- joined below; nothing left behind
            failures.append((index, exc))

    threads = [
        threading.Thread(
            target=context_target(probe_one, index, name), name=f"atlas-probe-{name}"
        )
        for index, name in enumerate(names)
    ]
    run_joined(threads)
    if failures:
        # Thread-completion order is arbitrary, so the one error raised is
        # the lowest-index runner's, and a note names the siblings that
        # also failed and how many runners passed, rather than dropping them.
        failures.sort(key=lambda pair: pair[0])
        first = failures[0][1]
        others = ", ".join(
            f"{names[i]} ({type(e).__name__}: {e})" for i, e in failures[1:]
        )
        first.add_note(
            f"{len(failures)} of {len(names)} concurrent probe runners failed"
            f" (raised here: {names[failures[0][0]]})"
            + (f"; also failed: {others}" if others else "")
            + f"; {len(names) - len(failures)} passed"
        )
        raise first
    if any(outcome is None for outcome in outcomes):
        raise BoundaryError("a concurrent probe thread ended without an outcome")
    return tuple(outcome for outcome in outcomes if outcome is not None)


_EGRESS_CONNECT = """import socket,sys
h,p=sys.argv[1].rsplit(':',1)
try:
 socket.create_connection((h,int(p)),4).close();r='connected'
except socket.gaierror:r='unresolved'
except ConnectionRefusedError:r='refused'
except (TimeoutError,socket.timeout):r='timeout'
except OSError as e:r='oserror-%s'%e.errno
print(r)"""


def egress_script(targets: tuple[str, ...] = EGRESS_TARGETS) -> str:
    """One outbound TCP connect per `host:port` target with the system
    Python, each bounded on its own. Python names its own outcome, so an
    attempt that never started (a missing `timeout`, an interpreter that
    cannot run: exit 126/127 with no outcome) is not read as a refusal.
    Reports `<target>:tried:<outcome>:<exit status>`, or `untested`."""
    attempt = bounded(f'{SYSTEM_PYTHON} -I -c "{_EGRESS_CONNECT}" "$t"', EGRESS_BOUND_S)
    return (
        f"for t in {' '.join(targets)}; do "
        f'if [ ! -x {SYSTEM_PYTHON} ]; then echo "{EGRESS_TAG}:$t:untested"; '
        f"else r=$({attempt} 2>/dev/null); s=$?; "
        f'echo "{EGRESS_TAG}:$t:tried:$r:$s"; fi; done'
    )


@dataclass(frozen=True)
class _EgressResult:
    """One target's line from `egress_script`, read conservatively: a
    `connected` outcome is a connection whatever the exit status, and only
    an outcome Python named after trying, or the bound's own timeout status
    with no outcome, counts as no connection. `outcome` None: not tried."""

    outcome: str | None
    exit_status: int | None

    @property
    def connected(self) -> bool:
        return self.outcome == "connected"

    @property
    def no_connection(self) -> bool:
        if self.exit_status == 0:
            return self.outcome in _NO_CONNECTION or (
                self.outcome is not None and self.outcome.startswith("oserror-")
            )
        return self.outcome == "" and self.exit_status == _EGRESS_TIMED_OUT

    def words(self) -> str:
        if self.outcome is None:
            return "untested (no system Python)"
        if self.connected:
            return "CONNECTED"
        if self.no_connection:
            return _NO_CONNECTION.get(
                self.outcome or "timeout", f"no connection ({self.outcome})"
            ) + (f" (exit {self.exit_status})" if self.exit_status else "")
        return (
            f"did not report an attempt (outcome {self.outcome or 'none'!r}, "
            f"exit {self.exit_status})"
        )


_NO_CONNECTION = {
    "refused": "no connection (refused)",
    "timeout": "no connection (timed out)",
    "unresolved": "name not resolved",
}


def egress_verdict(code: int | None, text: str, targets: tuple[str, ...]) -> str:
    """`OPEN` if any target connected, `no outbound connection` only if
    every target was tried and failed to connect, else `UNVERIFIED`: a
    target that was not reported, not tried, or whose attempt never
    started. A name that did not resolve made no connection, but shows
    nothing about a firewall; the IP-literal target is the one that tests
    the policy without DNS."""
    if code != 0:
        return (
            f"UNVERIFIED: the egress check exited {code}: "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    seen = {
        t: _EgressResult(outcome, int(status)) if status else _EgressResult(None, None)
        for t, outcome, status in _EGRESS_RE.findall(text)
    }
    results = [seen.get(t) for t in targets]
    detail = "; ".join(
        f"{t} {r.words() if r else 'not reported'}"
        for t, r in zip(targets, results, strict=True)
    )
    if any(r and r.connected for r in results):
        return f"OPEN: {detail}"
    if all(r and r.no_connection for r in results):
        return f"no outbound connection: {detail}"
    return f"UNVERIFIED: {detail}"


def _egress_check(run: _Run) -> str:
    """Behavioural evidence for deny-all, next to the policy read-back:
    the read-back shows what the control plane stored, this shows whether
    the guest could connect out to an IP literal and a hostname.

    An `OPEN` verdict right after the flip is re-checked on a bounded
    settle schedule (issue #913): under several concurrent Sprites the
    check raced the policy's enforcement -- `OPEN` on the IP literal
    while the read-back said deny-all -- and the lag, not the policy, was
    what failed. Each recheck waits `EGRESS_SETTLE_S`, inside the run's
    deadline, and only a still-`OPEN` last verdict comes back as one; a
    lens never runs with egress open."""
    verdict = _egress_once(run)
    for attempt in range(EGRESS_SETTLE_ATTEMPTS):
        if not verdict.startswith("OPEN"):
            return verdict
        run.deadline.check("egress recheck")
        _sleep(min(EGRESS_SETTLE_S, max(run.deadline.remaining(), 0.0)))
        run.deadline.check("egress recheck")
        verdict = _egress_once(run)
        run.telemetry.record(
            "egress",
            "settle recheck",
            {"attempt": attempt + 1, "verdict": verdict},
            status=ERROR,
            error=f"the deny-all flip's behavioral check still read: {verdict}",
        )  # fmt: skip
    return verdict


def _egress_once(run: _Run) -> str:
    try:
        code, text = _exec(
            run,
            _Exec(
                "probe",
                "egress check",
                egress_script(),
                budget_s=PROBE_BUDGET_S,
                idempotent=True,
            ),
        )
    except BoundaryError as exc:
        return f"UNVERIFIED: the egress check failed: {exc}"
    return egress_verdict(code, text, EGRESS_TARGETS)


def _stdin_roundtrip(run: _Run) -> str:
    """Send the size of a real upload through the upload's own `head -c`
    mechanism and read back how many bytes the runner saw."""
    sent = STDIN_CHECK_BYTES
    try:
        code, text = _exec(
            run,
            _Exec(
                "probe",
                "stdin round-trip",
                "wc -c",
                bytes(sent),
                UPLOAD_BUDGET_S,
                idempotent=True,
            ),
        )
    except BoundaryError as exc:
        return f"FAILED sending {sent} bytes: {exc}"
    got = _last_int(text)
    if code != 0 or got is None:
        return f"FAILED sending {sent} bytes: exit {code}: {guest_text(text, 200)}"
    verdict = "ok" if got == sent else "MISMATCH"
    return f"{verdict}: sent {sent} bytes, runner received {got}"


# The body sizes a live exec truncated while carrying them whole (about
# 68.2 KB of anything between about 67,000 and 400,000 bytes; the
# 2026-11-30 Stage 1 parity run's setup upload): one payload inside that
# window and one well above it, so this class fails in the probe and not
# in a paid run -- and, since #929 saw a persistent short chunk 22
# (1,372,696 of 1,408,000 bytes) on the 3-8 MB tree and history-bundle
# sizes the earlier probe never sent, payloads at those sizes too. The
# chunking is `_upload`'s, at `UPLOAD_CHUNK_BYTES` per exec.
UPLOAD_CHECK_BYTES = (75_200, 200_000, 3 * 1024 * 1024, 8 * 1024 * 1024)
UPLOAD_CHECK_PATH = "/tmp/atlas-upload-check"


def _pattern_bytes(size: int) -> bytes:
    """Every byte value in rotation, so a truncation cannot hide behind a
    uniform payload."""
    return (bytes(range(256)) * (size // 256 + 1))[:size]


def _upload_check(run: _Run) -> str:
    """Upload each probe payload through `_upload`, which confirms the
    byte count the runner wrote, so a truncated body fails here instead
    of a paid run."""
    for n, size in enumerate(UPLOAD_CHECK_BYTES, start=1):
        try:
            _upload(
                run,
                _pattern_bytes(size),
                f"{UPLOAD_CHECK_PATH}-{n}",
                f"upload check {size} bytes",
            )
        except BoundaryError as exc:
            return f"FAILED uploading {size} bytes: {exc}"
    names = [str(size) for size in UPLOAD_CHECK_BYTES]
    sizes = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"ok: uploaded {sizes} bytes"


CREATE_BACKOFF = Backoff(
    retries=DEFAULT_CREATE_RETRIES,
    base_s=CREATE_BACKOFF_BASE_S,
    cap_s=CREATE_BACKOFF_MAX_S,
    retry_after_cap_s=RETRY_AFTER_CAP_S,
)
CONTROL_BACKOFF = Backoff(
    retries=CONTROL_RETRIES,
    base_s=CONTROL_RETRY_BASE_S,
    cap_s=CONTROL_RETRY_MAX_S,
    retry_after_cap_s=RETRY_AFTER_CAP_S,
)
VERDICT_BACKOFF = Backoff(
    retries=VERDICT_RETRIES,
    base_s=VERDICT_BACKOFF_BASE_S,
    cap_s=VERDICT_BACKOFF_CAP_S,
    full_jitter=True,
    retry_after_cap_s=RETRY_AFTER_CAP_S,
)


def _create_waits(retries: int) -> tuple[float, ...]:
    """The 429 create schedule's waits for a run given `retries`."""
    return replace(CREATE_BACKOFF, retries=retries).waits()


def _retry_losses[T](
    run: _Run,
    backoff: Backoff,
    call: Callable[[], T],
    *,
    stage: str,
    purpose: str,
    lost: Callable[[BoundaryError], bool],
) -> T:
    """One call with the verdict-loss retries behind it: a 429 -- a rate
    refusal, not a verdict on the request -- and every loss `lost` names
    are retried on `backoff`'s schedule, the server's Retry-After honored
    when one came; an error body whose own `retryable` is false is final
    whatever the status; a 4xx refusal or a 404 is final, the same
    definitive answers the create path never retries. Each failed attempt
    is recorded with its attempt number and the request's evidence, every
    wait is deadline-checked on both sides, and exhaustion re-raises the
    last error -- the caller's own check after this returns is what stays
    fail-closed."""

    def pause(delay: float) -> bool:
        run.deadline.check(f"{purpose} retry")
        _sleep(min(delay, max(run.deadline.remaining(), 0.0)))
        run.deadline.check(f"{purpose} retry")
        return True

    return _retrying(
        run.telemetry, backoff, call, stage=stage, purpose=purpose, lost=lost,
        pause=pause,
    )  # fmt: skip


def _retrying[T](
    telemetry: Telemetry,
    backoff: Backoff,
    call: Callable[[], T],
    *,
    stage: str,
    purpose: str,
    lost: Callable[[BoundaryError], bool],
    pause: Callable[[float], bool],
    fields: Fields | None = None,
) -> T:
    """The loop behind `_retry_losses` and a cleanup's calls, which differ
    in the time that bounds them: `pause` waits before the next try, and
    False from it ends the retries with the last error."""
    attempt = 0
    while True:
        try:
            return call()
        except RateLimitedError as exc:
            if attempt >= len(backoff.waits()) or exc.retryable is False:
                raise
            error: BoundaryError = exc
            delay = backoff.wait(attempt, exc.retry_after)
        except (RefusedError, NotFoundError):
            raise
        except BoundaryError as exc:
            if (
                attempt >= len(backoff.waits())
                or not lost(exc)
                or exc.retryable is False
            ):
                raise
            error = exc
            delay = backoff.wait(attempt)
        telemetry.record(
            stage,
            "retried",
            {
                **(fields or {}),
                "purpose": purpose,
                "attempt": attempt + 1,
                "wait_s": round(delay, 1),
                **failure_evidence(error),
            },
            status=ERROR, error=str(error),
        )  # fmt: skip
        if not pause(delay):
            raise error
        attempt += 1


def _control_retries[T](
    run: _Run, stage: str, purpose: str, call: Callable[[], T]
) -> T:
    """One control-plane call with the verdict-loss schedule: a stalled
    response, a 5xx, a dead connection -- and a 429 -- is retried on the
    verdict schedule (`VERDICT_BACKOFF`), honoring the server's
    Retry-After and the error body's own `retryable` verdict; a 4xx
    refusal or a 404 is final, the same definitive answers the create
    path never retries, and so is every other `BoundaryError` that
    delivered an answer (`_is_verdict_loss`) -- including a stall whose
    status line already refused the request. The runner's deadline bounds
    the loop. Exhaustion re-raises the last error, and the caller's own
    check after this returns is what stays fail-closed: an egress flip
    whose read-back never confirmed deny-all raises, and no lens runs."""
    return _retry_losses(
        run, VERDICT_BACKOFF, call, stage=stage, purpose=purpose, lost=_is_verdict_loss
    )


def _is_plain_boundary_error(exc: BoundaryError) -> bool:
    """Whether this failure is the plain boundary error a 5xx, a dead
    connection or an unreadable body arrives as -- not a typed answer of
    its own. The clause both retry schedules share."""
    return type(exc) is BoundaryError


def _is_exec_verdict_loss(exc: BoundaryError) -> bool:
    """Whether a failed exec's request may be re-sent: the plain boundary
    error a 5xx, a reset connection or an SSL read cut short arrives as.
    Not a stream that stopped arriving and not a socket timeout: the
    command may still be running server-side, and the first-frame
    fail-fast (D28) is a label the probes exist to produce, not a retry
    signal. A 4xx refusal and an oversized response are answers, and the
    429 rate refusal is retried on its own branch."""
    return _is_plain_boundary_error(exc)


control_retries = _control_retries


def rate_limit_retries[T](
    run: _Run, stage: str, purpose: str, call: Callable[[float], T], budget_s: float
) -> T:
    """One control-plane call that is not safe to repeat, so only a 429,
    which says that nothing was done, is sent again, on the verdict schedule.
    `budget_s` bounds the calls and the waits together: `call` is given what
    is left of it, and a wait that would use it up ends the retries."""
    clock = run.deadline.clock
    ends = clock.monotonic() + budget_s

    def pause(delay: float) -> bool:
        if delay >= ends - clock.monotonic():
            return False
        run.deadline.check(f"{purpose} retry")
        _sleep(min(delay, max(run.deadline.remaining(), 0.0)))
        run.deadline.check(f"{purpose} retry")
        return clock.monotonic() < ends  # the sleep can overrun

    return _retrying(
        run.telemetry, VERDICT_BACKOFF, lambda: call(ends - clock.monotonic()),
        stage=stage, purpose=purpose, lost=lambda exc: False, pause=pause,
    )  # fmt: skip


def _is_verdict_loss(exc: BoundaryError) -> bool:
    """Whether this failure lost the call's answer rather than delivering
    one: a streamed response that stopped arriving, a socket timeout, or
    the plain boundary error a 5xx, a dead connection or an unreadable
    body arrives as -- the shapes worth a retry. A stall whose status line
    already refused the request -- a 4xx other than a 429, whose Retry-After
    rides in the headers the stall did deliver -- delivered its verdict in
    that status, and retrying would only replay the refusal. Every other
    `BoundaryError` subclass -- an oversized response, a refused key --
    is an answer of its own too."""
    if isinstance(exc, StreamTimeoutError):
        return not exc.refused
    return isinstance(exc, TransportTimeoutError) or _is_plain_boundary_error(exc)


def _create_with_backoff(run: _Run) -> None:
    """Sprites answers HTTP 429 when several creates arrive together.
    The #636 live run refused two of ten creates before anything existed,
    and the #690 runs of 2026-11-14 crashed three reviews when about 12
    pooled lenses started at once, so a 429 is waited out and tried again
    on a longer, bounded schedule (`_create_waits`), honoring the server's
    Retry-After when it names one, with jitter so pooled lenses do not
    retry in step, and only while the runner's deadline has time left.
    When the review passes a `create_gate`, this runner waits its turn
    before the first create, so at most that many Sprites start together.
    Any other refusal is final."""
    gate = run.create_gate
    if gate is None:
        _create_attempts(run)
        return
    left = run.deadline.check("create")
    queued_at = run.deadline.clock.monotonic()
    queued_s = run.telemetry.elapsed()
    if not gate.acquire(timeout=max(left, 0.0)):
        raise DeadlineExceededError(
            f"deadline of {run.deadline.seconds:g}s reached waiting for a create slot"
        )
    try:
        waited = run.deadline.clock.monotonic() - queued_at
        if waited >= _QUEUED_NOTE_S:
            # The wait is the event's own span: `start_s` puts its start at
            # the moment the runner queued, so the mirrored span is timed
            # for the wait the field records.
            run.telemetry.record(
                "create",
                "waited for a create slot",
                {"waited_s": round(waited, 1)},
                start_s=queued_s,
            )
        # A runner ended while it queued creates nothing.
        run.deadline.check("create")
        _create_attempts(run)
    finally:
        gate.release()


def _rotate_runner_name(run: _Run) -> None:
    """Mints the next attempt's name: a fresh nonce over the same base,
    so the retry's create is a name no earlier outcome and no sibling
    review is entangled with. The new name is recorded in the ledger
    before the old entry is cleared -- the old name was just deleted and
    verified absent, and a crash between the two writes must never leave
    a live name unrecorded."""
    previous = run.name
    run.attempt.rotate()
    run.ledger.record(run.name)
    run.ledger.clear(previous)
    run.destroyer.rename(run.name)
    run.telemetry.record("ledger", "record runner name", {"runner": run.name})


def _create_gave_up(
    t: Telemetry, exc: BoundaryError, attempts: int, stage: str = "create"
) -> None:
    t.record(
        stage, "gave up",
        {"attempts": attempts + 1, **failure_evidence(exc)},
        status=ERROR, error=str(exc),
    )  # fmt: skip


def _wait_out_create(run: _Run, delay: float, stage: str = "create") -> None:
    run.deadline.check(f"{stage} retry")
    _sleep(min(delay, max(run.deadline.remaining(), 0.0)))
    run.deadline.check(f"{stage} retry")


def _clean_the_name(run: _Run) -> str | None:
    """Delete the current attempt's name and verify it absent, rotating to
    a fresh nonce when the run owns its name. Returns the FAILED
    attempt's name -- the one the delete and the failure's evidence
    belong to -- or None when the delete could not be verified, the
    caller stopping and the sweep owning the name."""
    failed = run.name
    if not _delete_unsettled_create(run):
        return None
    if run.owned_names:
        _rotate_runner_name(run)
    return failed


def _after_the_cleanup(
    run: _Run,
    t: Telemetry,
    exc: BoundaryError,
    backoff: Backoff,
    done: int,
    failed: str,
) -> bool:
    """The bounded wait between two recovered create attempts: False when
    the schedule is spent -- the give-up recorded, the caller re-raises.
    The event names the FAILED attempt's runner -- the name the failure's
    evidence belongs to -- not the fresh one the retry is about to
    mint."""
    if done >= len(backoff.waits()):
        _create_gave_up(t, exc, done)
        return False
    delay = backoff.wait(done)
    t.record(
        "create",
        "stall retry",
        {
            "attempt": done + 1,
            "wait_s": round(delay, 1),
            "runner": failed,
            **failure_evidence(exc),
        },
    )  # fmt: skip
    _wait_out_create(run, delay)
    return True


def _create_attempts(run: _Run) -> None:
    """The create itself, with the 429 waits and the verdict-loss
    recoveries. `unknown` is set only while a create call is actually in
    flight or its outcome is genuinely unclear: the call's own 429 says
    nothing was made, so the outcome goes back to `not started` for the
    wait, and a deadline that fires during it leaves cleanup nothing to
    guess about.

    A run that owns its name (the per-attempt nonce) recovers from every
    verdict loss -- a 5xx, a server that never sent a byte, a connection
    that died mid-exchange, a stalled response, and the success-stall
    whose status line is this run's own answer -- by deleting the name,
    verifying it absent, and retrying under a fresh one, bounded by the
    verdict schedule and the deadline; an error body whose own
    `retryable` is false is final whatever the status. A run that does
    not own its name
    keeps the #934 split: only the success-stall is cleaned (that status
    line is this run's own answer, so the name is this run's Sprite) and
    retried on the same name; every other ending keeps the outcome
    `unknown` and stops, because nothing in it says the server acted on
    this create and a sibling review of the same commit may hold the
    name."""
    api, t = run.api, run.telemetry
    create_backoff = replace(CREATE_BACKOFF, retries=run.create_retries)
    waits = create_backoff.waits()
    recovery_backoff = VERDICT_BACKOFF if run.owned_names else CONTROL_BACKOFF
    waits_done = 0
    recoveries_done = 0
    while True:
        try:
            run.create.outcome = "unknown"
            # The flag is start-time fields, not an `after` callback: a
            # failed or held-then-timed-out create records it too.
            t.span(
                "create",
                "create sprite",
                lambda: api.create(run.name),
                {"wait_for_capacity": True},
            )
            return
        except RateLimitedError as exc:
            # A 429 is definitive: the server did not act, so nothing
            # exists to clean up however long the wait runs -- unless the
            # body's own retryable says even this would not succeed.
            run.create.outcome = "not started"
            if waits_done >= len(waits) or exc.retryable is False:
                _create_gave_up(t, exc, waits_done)
                raise
            delay = create_backoff.wait(waits_done, exc.retry_after)
            t.record(
                "create", "rate limited",
                {
                    "attempt": waits_done + 1,
                    "wait_s": round(delay, 1),
                    "retry_after_s": (
                        None if exc.retry_after is None else round(exc.retry_after, 1)
                    ),
                    **failure_evidence(exc),
                },
            )  # fmt: skip
            _wait_out_create(run, delay)
            waits_done += 1
        except (RefusedError, NotFoundError):
            # A 4xx answer -- a refusal or a 404 -- is definitive in the
            # other direction: the server answered and did not act, so
            # there is nothing of this create to clean up and nothing to
            # wait out. The winner of a shared name is exactly the 409
            # case, and the loser must never touch its Sprite.
            raise
        except StreamTimeoutError as exc:
            # The verdict losses that carry a status line: a success
            # status names this create's own Sprite -- a name another
            # review of the commit holds is refused with a 4xx, which
            # completes instead of stalling -- and an owned run may also
            # recover a stall whose status refused or said nothing, the
            # nonce making the name its own short of a collision
            # (`_next_nonce`). A stall whose status line is a 4xx refusal
            # delivered its verdict; retrying would only replay it --
            # which is `_is_verdict_loss`'s own answer for a stalled
            # status.
            recoverable = _answered_success(exc) or (
                run.owned_names and _is_verdict_loss(exc)
            )
            failed = _clean_the_name(run) if recoverable else None
            if failed is None:
                raise
            if not _after_the_cleanup(
                run, t, exc, recovery_backoff, recoveries_done, failed
            ):
                raise
            recoveries_done += 1
        except BoundaryError as exc:
            # A 5xx, a dead connection, an unreadable answer, a socket
            # timeout. An owned run proves the name free again -- delete,
            # verify, fresh name -- and retries; anything else keeps the
            # outcome unknown and stops, the delete staying with the
            # sweep (#934 fix round 1). A body whose own `retryable` is
            # false is the server's word that no retry would succeed,
            # whatever the status. A create refusal -- every
            # `CreateRefusedError` subclass, the org gate's exhausted
            # queue among them -- is definitive in the direction D62
            # gives a 429-derived ending: the server did not act, so
            # nothing of this create exists, and the outcome returns to
            # `not started` before the raise, so the destroyer reports
            # NOT_CREATED and the ledger entry clears instead of a
            # phantom may-exist name and a `sweep --force-live` target
            # for a Sprite that never was.
            if isinstance(exc, CreateRefusedError):
                run.create.outcome = "not started"
            if (
                not run.owned_names
                or not _is_verdict_loss(exc)
                or exc.retryable is False
            ):
                raise
            failed = _clean_the_name(run)
            if failed is None:
                raise
            if not _after_the_cleanup(
                run, t, exc, recovery_backoff, recoveries_done, failed
            ):
                raise
            recoveries_done += 1


def _answered_success(exc: StreamTimeoutError) -> bool:
    """Whether the stalled response's own status line says the server
    answered this create with success. The status travels on this run's
    connection, so a 2xx there is this run's Sprite made; a name a sibling
    review holds is refused with a 4xx, which completes instead of
    stalling, and a server that sent no status at all shows nothing about
    whose create the name would belong to."""
    status = exc.response_status
    return status is not None and 200 <= status < 300


def _delete_unsettled_create(run: _Run) -> bool:
    """Delete the runner name after a create whose outcome is unknown but
    whose name this run owns: either the success answer the server sent
    (the status line is this run's own, so the Sprite was made -- the
    2026-12-01 probe leaked exactly that, `cqa-rev-*` sitting until a
    `sweep --force-live`) or the per-attempt nonce, which makes a
    sibling review holding the name unlikely but not impossible: the
    delete checks no ownership (`_next_nonce`). The delete is sent
    whatever the name's current state -- a 404 is the answer where
    nothing was made -- and the existence check after it is the verdict:
    True, and the create's outcome `cleaned`, only when the name is
    verified absent, so a retry starts from an empty name and a give-up
    leaves nothing behind. Both calls are retried while the run's deadline
    has time left (`_Removal`).
    False leaves the outcome `unknown`, and the caller stops: retrying a
    create over a name nothing verified can only end in the refusal that
    reads like another review's Sprite, and the ledger entry stays for the
    sweep."""
    t = run.telemetry
    removal = _Removal(run.api, run.name, t, run.deadline.remaining, {})
    try:
        removal.delete("create", lambda _: "failed-create cleanup")
        absent = removal.absent("create", lambda _: "cleanup verify")
    except BoundaryError as cleanup_exc:
        t.record(
            "create", "failed-create cleanup failed",
            status=ERROR, error=str(cleanup_exc),
        )  # fmt: skip
        return False
    if not absent:
        t.record(
            "create", "failed-create cleanup failed",
            status=ERROR, error="the name is still present after its delete",
        )  # fmt: skip
        return False
    run.create.outcome = "cleaned"
    return True


def _delete_tolerating_absent(api: SpritesApi, name: str) -> str:
    """The delete a cleanup wants on an absent name is the 404: it says
    nothing was there to leak."""
    try:
        api.delete(name)
    except NotFoundError:
        return "already absent"
    return "deleted"


def _provision(run: _Run) -> None:
    api, t = run.api, run.telemetry
    run.deadline.check("create")
    if len(run.name) > MAX_RUNNER_NAME_CHARS:
        # Refused before the create, never shortened: a truncated name
        # would drop the nonce or the digests that keep runners apart.
        # A rotation keeps the length, so this one check covers every
        # attempt of the run.
        raise BoundaryError(
            f"refusing to create runner {run.name}: its name is "
            f"{len(run.name)} characters, over the {MAX_RUNNER_NAME_CHARS}-"
            "character DNS label a runner name is held to"
        )
    try:
        _create_with_backoff(run)
    except (RefusedError, NotFoundError) as exc:
        run.create.outcome = "refused"
        raise CreateRefusedError(
            f"Sprites refused to create runner {run.name} ({exc}); this review "
            "created and deletes nothing. If a Sprite by that name exists, "
            "another review of this commit may be using it."
        ) from exc
    run.create.outcome = "settled"
    if run.wakefulness == WAKEFULNESS_LEASE:
        # The lease goes before the first long-running command: a quiet
        # exec is not activity, and the setup or toolchain phase this
        # provisioning may run next can hold the runner silent for
        # minutes. A lease that still cannot be had is recorded, never
        # fatal -- the execs' long polls are the activity fallback, and
        # the toolchain and setup phases ask for the lease once more
        # (`_relase_for_phase`) -- and the failure's evidence rides the
        # record.
        _lease_awake(run, "lease the runner", "lease failed; long polls stand in")
    spec = run.setup if run.setup is not None and run.setup.commands else None
    if run.toolchain is not None:
        # The baked toolchain (issue #819, D95's archive stand-in) is
        # uploaded and extracted before the flip: the upload rides the
        # exec-stdin path and the extract is a local tar, so the runner
        # never needs egress at all. The archive is default-branch-derived
        # content -- the spec's own trust level -- and nothing of the PR
        # exists yet; the flip below is what ends provisioning, and
        # nothing of the review runs before it.
        _toolchain_phase(run)
    elif spec is not None:
        # The setup phase (issue #819, D95) runs while egress is still
        # whatever the fresh image's default is, so `pip install` can
        # reach its indexes; every setup exec is still before any PR
        # content is uploaded or unpacked. The deny-all flip below is
        # what ends the phase, and nothing of the review runs before it.
        _tolerant_setup_phase(run)
    run.deadline.check("network policy")
    # Every policy call names the Sprite the create actually settled: the
    # name a rotation moved is the retry's, never the failed attempt's.
    t.span(
        "egress", "set deny-all",
        lambda: _control_retries(
            run, "egress", "set deny-all",
            lambda: api.set_network_policy(run.name, DENY_ALL),
        ),
        {"rules": len(DENY_ALL)},
    )  # fmt: skip
    t.span(
        "egress", "read back",
        lambda: _require_deny_all(
            _control_retries(
                run, "egress", "read back",
                lambda: api.get_network_policy(run.name),
            )
        ),
        after=lambda _: {"deny_all": True},
    )  # fmt: skip
    run.deadline.check("resource policy")
    t.span(
        "resources", "memory limit",
        lambda: _control_retries(
            run, "resources", "memory limit",
            lambda: api.set_memory_limit(run.name, MEMORY_LIMIT_MB),
        ),
        {"memory_mb": MEMORY_LIMIT_MB},
    )  # fmt: skip
    if run.guest_lockdown:
        _guest_lockdown(run)
    if run.guest_lockdown or run.toolchain is not None or spec is not None:
        # A lockdown backend's fresh image is open by default, so its
        # runners prove the flip whether or not a setup phase ran.
        _egress_proof(run)


def toolchain_python(root: str = TOOLCHAIN_ROOT) -> str:
    """The interpreter the baked toolchain's extract lands at the root of:
    the venv the bake created carries its own `bin/python3`, and the
    staging probe asks about this path as a literal candidate, so the
    toolchain's pytest is the one the execution tools find."""
    return f"{root}/bin/python3"


FORK_CALL_BUDGET_S = 60.0
# The keep-awake lease a forked runner takes for its own run, capped at
# the documented maximum (an hour); a longer review refreshes nothing --
# the fork's execs keep it awake, and the lease is latency insurance for
# the model turns between them, not correctness.
KEEP_AWAKE_MAX_MS = 3_600_000


def _fork_phase(run: _Run, base_name: str, checkpoint_id: str) -> None:
    """A forked runner's provisioning, in place of the create path: the
    fork is taken from the prepared base's checkpoint (its staging, its
    toolchain or setup work, its deny-all flip are the work this runner
    reuses -- that is the whole point), the inherited network policy is
    read back before anything of the review runs, the behavioral egress
    proof runs on this runner as it does on every runner, and the
    keep-awake lease holds the fork across the model turns between its
    execs. A 429'd fork waits the create schedule -- the beta caps
    checkpoint-and-fork operations per minute -- and every other fork
    failure is the fork's own answer: the run fails closed, and the
    review's bounded fallback owns the recovery."""
    api, t = run.api, run.telemetry
    LEASE_LOST.set(False)
    run.deadline.check("fork")
    try:
        _fork_with_backoff(run, base_name, checkpoint_id)
    except (RefusedError, NotFoundError) as exc:
        run.create.outcome = "refused"
        raise CreateRefusedError(
            f"Sprites refused to fork runner {run.name} from {base_name}'s "
            f"checkpoint ({exc}); the base Sprite is untouched and this "
            "runner deletes nothing of it. If a Sprite by that name exists, "
            "another review of this commit may be using it."
        ) from exc
    run.create.outcome = "settled"
    run.deadline.check("network policy")
    t.span(
        "egress", "read back the inherited policy",
        lambda: _require_deny_all(
            _control_retries(
                run, "egress", "read back",
                lambda: api.get_network_policy(run.name),
            )
        ),
        after=lambda _: {"deny_all": True, "inherited": True},
    )  # fmt: skip
    if run.guest_lockdown:
        # A fork boots fresh: the base's lockdown lived in its kernel, not
        # its checkpoint, so every fork locks itself down again.
        _guest_lockdown(run)
    _egress_proof(run)
    run.deadline.check("resource policy")
    t.span(
        "resources", "memory limit read-back",
        lambda: _control_retries(
            run, "resources", "read back",
            lambda: api.set_memory_limit(run.name, MEMORY_LIMIT_MB),
        ),
        {"memory_mb": MEMORY_LIMIT_MB},
    )  # fmt: skip
    _lease_awake(
        run,
        "lease the run",
        "lease failed; long polls stand in"
        if run.wakefulness == WAKEFULNESS_LEASE
        else "lease failed; the controller's task hold takes over",
    )


def _lease_awake(run: _Run, step: str, on_fail: str) -> None:
    """The keep-awake lease one wakefulness decision takes, on the verdict
    schedule like every control-plane call: the span is the decision's own
    record -- taken, with its length -- and a lease that still fails is
    recorded with its failure evidence, never fatal. What the failure
    means is the caller's: a tasks-wakefulness fork reads the report and
    holds the runner with the guest task hold (round-8 review of #1071);
    a lease-wakefulness runner takes no task hold at all (the
    coordinator's `_lens_hold`), so its fallback is the execs' long
    polls, and a failed lease is tried once more at the start of the
    toolchain or setup phase (`_relase_for_phase`). The lease is
    latency insurance either way, not correctness."""
    api, t = run.api, run.telemetry
    lease = _lease_ms(run)
    run.lease_failed[0] = False
    try:
        t.span(
            "keep-awake", step,
            lambda: _control_retries(
                run, "keep-awake", "lease",
                lambda: api.keep_awake(run.name, lease),
            ),
            {"duration_ms": lease},
        )  # fmt: skip
    except BoundaryError as exc:
        t.record(
            "keep-awake", on_fail,
            {"duration_ms": lease, **failure_evidence(exc)},
            status=ERROR, error=str(exc),
        )  # fmt: skip
        LEASE_LOST.set(True)
        run.lease_failed[0] = True


def _relase_for_phase(run: _Run) -> None:
    """One more try at the lease where the long quiet stretch begins: on a
    lease-wakefulness run whose provisioning lease failed, the toolchain
    extract and the setup execs have no activity signal of their own (the
    long polls cover detached execs only), so the lease is asked for
    again before they run. A run whose lease landed, or a backend that is
    not lease-wakefulness, takes no second lease. `LEASE_LOST` stays set
    for the run once the first lease has failed, even if this one lands;
    its one reader, `_lens_hold`, takes no hold on a lease backend."""
    if run.wakefulness == WAKEFULNESS_LEASE and run.lease_failed[0]:
        _lease_awake(
            run, "re-lease the runner", "lease failed again; long polls stand in"
        )


def _lease_ms(run: _Run) -> int:
    """The keep-awake lease's length: the run's remaining deadline, capped
    at the documented hour, floored at one second so a lease is always a
    lease."""
    return int(min(max(run.deadline.remaining(), 1.0), KEEP_AWAKE_MAX_MS / 1000) * 1000)


def _fork_with_backoff(run: _Run, base_name: str, checkpoint_id: str) -> None:
    """The fork call itself, on the create schedule's waits: a 429 is
    waited out with the same bounded doubling, its Retry-After honored
    over the schedule, jittered so a fan-out's forks do not retry in
    step, and only while the deadline has time left. A rate-limited body
    that says even a retry would not succeed is final, as for a create."""
    api, t = run.api, run.telemetry
    waits = replace(CREATE_BACKOFF, retries=run.create_retries).waits()
    done = 0
    while True:
        # The wall is checked before every send: a fork whose wait ate the
        # review's remaining time sends with what is left, not a fresh
        # budget the watchdog cannot interrupt.
        run.deadline.check("fork")
        try:
            # The fork's verdict travels its own stream, so until the call
            # answers the outcome is exactly a create's: unknown -- the
            # server may have made the fork before the stream died, and
            # the ledger entry and the destroy's own verification are what
            # stand between that and a leaked Sprite.
            run.create.outcome = "unknown"
            # The request's own window is the smaller of the fork budget
            # and the wall the run has left: the watchdog cannot interrupt
            # an in-flight send, and while the fork's outcome is unknown
            # the destination cannot be deleted -- a send that outlives
            # the review parks its cleanup on a call nobody awaits.
            budget_s = min(run.deadline.remaining(), FORK_CALL_BUDGET_S)

            def fork_call(budget_s=budget_s) -> None:
                api.fork(base_name, checkpoint_id, run.name, budget_s)
                # Ownership is recorded the moment the call answers: the
                # success telemetry's own write failing must not leave a
                # confirmed fork recorded as unknown, for cleanup to
                # abandon a Sprite the server did make.
                run.create.outcome = "settled"

            t.span(
                "fork", "fork sprite from the checkpoint",
                fork_call,
                {"base": base_name, "checkpoint": checkpoint_id},
            )  # fmt: skip
            return
        except RateLimitedError as exc:
            # A 429 is definitive: the server did not act, so nothing
            # exists to clean up however long the wait runs.
            run.create.outcome = "not started"
            if done >= len(waits) or exc.retryable is False:
                _create_gave_up(t, exc, done, stage="fork")
                raise
            delay = CREATE_BACKOFF.wait(done, exc.retry_after)
            t.record(
                "fork", "rate limited",
                {
                    "attempt": done + 1,
                    "wait_s": round(delay, 1),
                    "runner": run.name,
                    **failure_evidence(exc),
                },
            )  # fmt: skip
            _wait_out_create(run, delay, stage="fork")
            done += 1


def toolchain_extract_script(
    archive: str,
    root: str,
    recorded_base: str,
    limits: UnpackLimits = TOOLCHAIN_UNPACK,
) -> str:
    """The extract the runner runs before the flip (issue #819, D95's
    archive stand-in): the archive unpacked into a fresh toolchain root
    within `limits` (`guest_unpack`), then three verdict lines -- the
    extract tag
    the controller requires, the guest's own answer for the interpreter
    the payload's `bin/python3` resolves through, and the guest's
    resolution of the manifest's recorded base interpreter. The controller
    cannot resolve the guest's symlinks from the host, so the recorded
    path is resolved in the guest too: the archive is taken when both
    resolve to the same executable, which accepts a manifest that named
    its base by a path that is itself a symlink (`/usr/bin/python3` for a
    bake whose base is `/usr/bin/python3.12`) without opening the door to
    a different interpreter. The base answer is the resolved path only
    when it is an existing executable, `absent` otherwise: GNU `readlink
    -f` succeeds when only the path's last component is missing, printing
    the link's own target string, so a guest that lacks the baked base
    interpreter would otherwise answer with exactly the manifest's record
    and pass the check vacuously. The verdict lines run only after the
    unpack and its own echo succeeded, inside the same `&&` chain -- a
    refused or failed unpack keeps its nonzero exit and the refusal tag
    `unpack_refusal` reads, instead of the script's last echo making the
    whole thing exit 0 with `base:absent` and the typed reason lost. An
    extract that stops short of printing its lines is a failure, never a
    half-installed review."""
    python = shlex.quote(toolchain_python(root))
    recorded = shlex.quote(recorded_base)
    base_query = (
        "resolved=$(readlink -f "
        f"{python} 2>/dev/null); "
        "recorded_resolved=$(readlink -f "
        f"{recorded} 2>/dev/null); "
        'if [ -n "$resolved" ] && [ -x "$resolved" ]; then '
        f'echo "{TOOLCHAIN_TAG}-base:$resolved"; '
        f'echo "{TOOLCHAIN_TAG}-recorded:$recorded_resolved"; '
        f'else echo "{TOOLCHAIN_TAG}-base:absent"; fi'
    )
    return (
        f"rm -rf {shlex.quote(root)} && "
        f"{unpack_script(archive, root, '--strip-components=1', limits)}"
        f" && echo {TOOLCHAIN_TAG}:extracted"
        f" && {{ {base_query}; }}"
    )


def _toolchain_phase(run: _Run) -> None:
    """The baked toolchain archive, uploaded and extracted before the
    deny-all flip (issue #819, D95's archive stand-in). The runner
    re-holds the archive to the boundary's own standards before anything
    runs, uploads it over the chunked exec-stdin path, and requires the
    extract's verdict; any refusal fails the run closed -- a half-installed
    toolchain is not a review to continue, and a failed run destroys the
    runner before anything of the review could execute."""
    toolchain = run.toolchain
    assert toolchain is not None
    _relase_for_phase(run)
    refused = refused_toolchain_archive(toolchain.data)
    if refused is not None:
        raise BoundaryError(refused)
    run.telemetry.record(
        "toolchain",
        "baked archive",
        {"identity": toolchain.identity, "bytes": len(toolchain.data)},
    )
    run.deadline.check("toolchain upload")
    archive_path = toolchain_archive_path(run.name)
    _upload(run, toolchain.data, archive_path, "toolchain archive upload")
    run.deadline.check("toolchain extract")
    code, text = _exec(
        run,
        _Exec(
            "toolchain",
            "toolchain extract",
            toolchain_extract_script(
                archive_path, run.toolchain_root, toolchain.base_interpreter
            ),
            budget_s=TOOLCHAIN_BUDGET_S,
            idempotent=True,
        ),
    )  # fmt: skip
    base = _confirm_toolchain_extract(code, text)
    if base != toolchain.base_interpreter and base != _recorded_resolution(text):
        run.telemetry.record(
            "toolchain",
            "base interpreter mismatch",
            {
                "baked_against": toolchain.base_interpreter,
                "guest_answered": base or "absent",
            },
            status=ERROR,
            error=(
                f"the baked toolchain's base interpreter does not match this "
                f"guest: baked against {toolchain.base_interpreter}, the "
                f"guest answered {base or 'absent'!r}"
            ),
        )  # fmt: skip
        spec = run.setup
        if spec is None or not spec.commands:
            raise BoundaryError(
                "the baked toolchain's base interpreter does not match this "
                f"guest (baked against {toolchain.base_interpreter}, the "
                f"guest answered {base or 'absent'!r}), and the reviewed "
                "repo declares no setup phase to fall back to"
            )
        # The mismatch is a mismatched archive, the same legitimate state a
        # stale one is: the declared setup phase runs while egress is still
        # available, and the flip that follows gates the review as always.
        _tolerant_setup_phase(run)


def _toolchain_base_answer(text: str) -> str | None:
    """The guest's own answer for what the payload's `bin/python3`
    resolves to, or None when the extract printed no answer."""
    found = re.findall(rf"^{TOOLCHAIN_TAG}-base:(.*)$", text, re.MULTILINE)
    return found[-1] if found else None


def _recorded_resolution(text: str) -> str | None:
    """The guest's resolution of the manifest's recorded base path, or
    None when the guest could not resolve it -- a missing path, or one
    whose all-but-last components do not exist. The comparison accepts
    the archive when the payload's python and the recorded base resolve
    to the same executable; a resolution the guest cannot produce takes
    the mismatch path."""
    found = re.findall(rf"^{TOOLCHAIN_TAG}-recorded:(.*)$", text, re.MULTILINE)
    return found[-1] if found and found[-1] else None


def _confirm_toolchain_extract(code: int | None, text: str) -> str:
    """The extract's verdict, read the way the source unpack's is: the
    runner's own refusal tag names a limit, a timeout or an unreadable
    archive; any other nonzero exit is a failure; and an exit 0 that
    printed no verdict is one too -- the tag is what says the extract
    completed. Returns the guest's base-interpreter answer the caller
    holds against the manifest's record; an extract that names none is
    itself the failure -- a promised archive whose interpreter contract
    cannot be read is not one to continue on."""
    refused = unpack_refusal(text, TOOLCHAIN_UNPACK) if code != 0 else None
    if refused is not None:
        raise BoundaryError(f"toolchain extract failed (exit {code}): {refused}")
    if code != 0:
        raise BoundaryError(
            f"toolchain extract failed (exit {code}): "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    if f"{TOOLCHAIN_TAG}:extracted" not in text:
        raise BoundaryError(
            f"toolchain extract gave no verdict (exit {code}): "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    base = _toolchain_base_answer(text)
    if base is None:
        raise BoundaryError(
            f"toolchain extract named no base interpreter (exit {code}): "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    return base


def _require_deny_all(policy: Json) -> None:
    rules = policy.get("rules")
    if rules != list(DENY_ALL):
        raise PolicyNotEnforcedError(
            f"network policy read-back is not deny-all: {rules!r}"
        )


LOCKDOWN_TAG = "atlas-lockdown"
LOCKDOWN_LOCKED = "locked"
# The lockdown's fixed failure answers, keyed by the tag the script
# prints. The guest's own words never reach a message: the tag picks one
# of these, and anything else reads as the script not answering.
LOCKDOWN_FAILURES = {
    "route-remains": "a route out of the guest remained after the default routes were removed",
    "privilege-remains": "the guest user could still use sudo beyond removing default routes",
}
LOCKDOWN_NO_ANSWER = "the lockdown script did not report a result"
LOCKDOWN_BUDGET_S = 60.0
# The sudoers grant the Sprites 2 image gives its guest user (all
# commands, no password), and the narrow grant the lockdown puts in its
# place: deleting a default route, by the `ip` binary's resolved path,
# and nothing else. sudo-rs matches the command by path, so the script
# always runs that exact path.
SUDOERS_GRANT = "/etc/sudoers.d/sprite"
SUDOERS_LOCKDOWN = "/etc/sudoers.d/atlas-lockdown"
# The lockdown's own PATH, so the `ip` and `sudo` it runs are the image's.
LOCKDOWN_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
_LOCKDOWN_RE = re.compile(re.escape(LOCKDOWN_TAG) + r":([a-z-]+)")


def guest_lockdown_script() -> str:
    """The in-guest lockdown (D1217), one controller-built script, the
    same on every runner. The Sprites 2 network policy filters names only
    -- a raw IP connects under deny-all (the 2026-12-10 probes) -- so:

    1. While the image's full sudo grant is still there (a fresh runner,
       before anything of the PR exists on it), the grant is replaced by
       one that allows deleting a default route and nothing else. A fork
       inherits the narrow grant from its base's files, which is all its
       own lockdown needs.
    2. The default routes are deleted under that grant, which leaves only
       the link to the guest's own gateway.
    3. The routing tables are read back: any default or gateway (`via`)
       route left, or a table that cannot be read, fails.
    4. Any sudo beyond the narrow grant fails.

    Nothing the review runs can then put a route back. Each failure
    prints a fixed tag and exits non-zero."""
    remains = f"{{ echo {LOCKDOWN_TAG}:route-remains; exit 3; }}"
    privileged = f"{{ echo {LOCKDOWN_TAG}:privilege-remains; exit 4; }}"
    grant = (
        "$(id -un) ALL=(root) NOPASSWD: $ip -4 route del default\\n"
        "$(id -un) ALL=(root) NOPASSWD: $ip -6 route del default\\n"
    )
    lines = [
        f"export PATH={LOCKDOWN_PATH}",
        f'ip=$(command -v ip) && ip=$(readlink -f "$ip") || {remains}',
        (
            f"if [ -e {SUDOERS_GRANT} ]; then "
            f'printf "{grant}" | sudo -n tee {SUDOERS_LOCKDOWN} >/dev/null && '
            f"sudo -n chmod 0440 {SUDOERS_LOCKDOWN} && "
            f"sudo -n rm -f {SUDOERS_GRANT} || {privileged}; fi"
        ),
        (
            "for f in -4 -6; do n=0; "
            'while [ $n -lt 8 ] && sudo -n "$ip" $f route del default 2>/dev/null; '
            "do n=$((n+1)); done; done"
        ),
        # Each table is read into a variable first, so a listing that
        # fails (no `ip`, a form the image does not take) fails closed
        # instead of reading as an empty table.
        f'out4=$("$ip" -4 route show table all type unicast) || {remains}',
        f'out6=$("$ip" -6 route show table all type unicast) || {remains}',
        (
            "if printf '%s\\n' \"$out4\" \"$out6\" | grep -q -E '^default| via '; "
            f"then {remains}; fi"
        ),
        f"if sudo -n true 2>/dev/null; then {privileged}; fi",
        f"echo {LOCKDOWN_TAG}:{LOCKDOWN_LOCKED}",
    ]
    return "\n".join(lines)


SEAL_TAG = "atlas-seal"
SEAL_SEALED = "sealed"
SEAL_FAILURES = {
    "persistence-remains": "a guest service or automation outlived the seal before the checkpoint",
    "unreadable": "the guest's services or automations could not be read",
}
SEAL_NO_ANSWER = "the seal script did not report a result"
SEAL_BUDGET_S = 120.0
# The guest's own control CLI on the Sprites 2 image. Its services and
# automations are kept in the guest's files, so they are part of a
# checkpoint and start again in every fork at boot -- before the fork's
# own lockdown runs, with its routes back (the 2026-12-10 probe: a
# service planted on the base connected out five times in a fork before
# the lockdown). The only service the image itself defines is `http`,
# with no process of its own.
SPRITE_ENV = "/.sprite/bin/sprite-env"
_SEAL_RE = re.compile(re.escape(SEAL_TAG) + r":([a-z-]+)")
# The seal, run by the system Python in isolated mode. It stops every
# other process of the guest user first (a daemon the PR's collection
# left behind would otherwise put a service straight back), deletes
# every service but the image's own `http` and every automation, stops
# the user's processes again, and reads both lists back. Every answer is
# a fixed tag.
_SEAL_SOURCE = """import json, os, signal, subprocess, sys
E = {env!r}
TAG = {tag!r}


def out(word, code):
    print(f"{TAG}:{word}")
    sys.exit(code)


def call(*args):
    try:
        r = subprocess.run([E, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        out("unreadable", 6)
    return r


def listing(*args):
    r = call(*args)
    try:
        return json.loads(r.stdout) if r.returncode == 0 else out("unreadable", 6)
    except ValueError:
        out("unreadable", 6)


def services():
    s = listing("services", "list").get("services")
    return s if isinstance(s, dict) else out("unreadable", 6)


def automations():
    a = listing("automation", "list").get("data")
    return a if isinstance(a, list) else out("unreadable", 6)


def builtin(name, spec):
    return name == "http" and isinstance(spec, dict) and "process" not in spec


def ancestors():
    pid, seen = os.getpid(), set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return seen


def stop_others():
    keep, uid = ancestors(), os.getuid()
    for d in os.listdir("/proc"):
        if d.isdigit() and int(d) not in keep:
            try:
                if os.stat(f"/proc/{d}").st_uid == uid:
                    os.kill(int(d), signal.SIGKILL)
            except OSError:
                pass


stop_others()
for name, spec in services().items():
    if not builtin(name, spec):
        call("services", "delete", name)
for entry in automations():
    if isinstance(entry, dict) and isinstance(entry.get("name"), str):
        call("automation", "delete", entry["name"])
stop_others()
left = [n for n, s in services().items() if not builtin(n, s)]
if left or automations():
    out("persistence-remains", 5)
out("sealed", 0)
"""


def seal_script(env: str = SPRITE_ENV) -> str:
    """The seal (D1217) as one shell line: the system Python, isolated,
    running the controller's own source with the guest CLI's path and
    the tag filled in."""
    source = _SEAL_SOURCE.replace("{env!r}", repr(env)).replace(  # noqa: RUF027
        "{tag!r}", repr(SEAL_TAG)
    )
    return f"{SYSTEM_PYTHON} -I -c {shlex.quote(source)}"


def seal_verdict(code: int | None, text: str) -> str:
    """`sealed`, or the fixed reason the seal did not hold, read the way
    the lockdown's verdict is: the last tag, and `sealed` only under
    exit 0."""
    tags = _SEAL_RE.findall(text)
    last = tags[-1] if tags else ""
    if last == SEAL_SEALED and code == 0:
        return SEAL_SEALED
    return SEAL_FAILURES.get(last, SEAL_NO_ANSWER)


def seal_before_checkpoint(run: _Run) -> None:
    """On a lockdown backend, clear what a checkpoint would carry into
    every fork's boot, and fail the prepare closed unless the guest
    reports `sealed`. The caller runs it after staging -- the PR's test
    collection is the last thing of the PR that runs on the base -- and
    right before the checkpoint. A failed seal fails the base, and the
    lenses take the per-lens runners, which lock down before any of the
    PR exists on them and never reboot."""
    if not run.guest_lockdown:
        return
    run.deadline.check("seal before checkpoint")
    code, text = _exec(
        run,
        _Exec(
            "egress", "seal before checkpoint", seal_script(), budget_s=SEAL_BUDGET_S
        ),
    )
    verdict = seal_verdict(code, text)
    sealed = verdict == SEAL_SEALED
    run.telemetry.record(
        "egress", "seal before checkpoint", {"verdict": verdict},
        status=OK if sealed else ERROR,
        error="" if sealed else f"the base's seal did not hold: {verdict}",
    )  # fmt: skip
    if not sealed:
        raise PolicyNotEnforcedError(f"the base's seal did not hold: {verdict}")


def lockdown_verdict(code: int | None, text: str) -> str:
    """`locked`, or the fixed reason the lockdown did not hold. Only the
    last tag the script printed counts, and only with the exit status
    that tag is printed with: a `locked` under a failing exit is not a
    lockdown."""
    tags = _LOCKDOWN_RE.findall(text)
    last = tags[-1] if tags else ""
    if last == LOCKDOWN_LOCKED and code == 0:
        return LOCKDOWN_LOCKED
    return LOCKDOWN_FAILURES.get(last, LOCKDOWN_NO_ANSWER)


def _guest_lockdown(run: _Run) -> None:
    """Run the lockdown on this runner and fail the run closed unless it
    reports `locked`. It runs after the deny-all flip and before the
    behavioral egress proof, which then shows the result from the
    guest's side."""
    run.deadline.check("guest lockdown")
    code, text = _exec(
        run,
        _Exec(
            "egress",
            "guest lockdown",
            guest_lockdown_script(),
            budget_s=LOCKDOWN_BUDGET_S,
        ),
    )
    verdict = lockdown_verdict(code, text)
    locked = verdict == LOCKDOWN_LOCKED
    run.telemetry.record(
        "egress", "guest lockdown",
        {"verdict": verdict},
        status=OK if locked else ERROR,
        error="" if locked else f"the guest lockdown did not hold: {verdict}",
    )  # fmt: skip
    if not locked:
        raise PolicyNotEnforcedError(f"the guest lockdown did not hold: {verdict}")


def setup_command_script(
    command: Sequence[str], python: TrustedPython, neutral_dir: str = NEUTRAL_DIR
) -> str:
    """One setup command as the runner runs it (issue #819, D95): from the
    neutral directory -- empty of the PR, which is not uploaded yet, and
    otherwise holding only the setup spec's own declared default-branch
    files, uploaded there under their names before the first command --
    each token quoted, the `{python}` placeholder already substituted
    with the resolved interpreter's quoted absolute path, the whole argv
    under its own `timeout -k` bound. The tokens are the repo's
    default-branch `REVIEW.md` grammar's output, so quoting is
    belt-and-braces, not the containment guarantee."""
    resolved = {PYTHON_PLACEHOLDER: python.quoted, UV_PLACEHOLDER: '"$atlas_uv"'}
    argv = [resolved.get(token) or shlex.quote(token) for token in command]
    run = bounded(" ".join(argv), SETUP_BOUND_S)
    if UV_PLACEHOLDER in command:
        run = f"( {uv_preamble()}{run} )"
    return (
        f"mkdir -p {shlex.quote(neutral_dir)} && cd {shlex.quote(neutral_dir)} && "
        # The image's language toolchains first (D1266): `npm ci` has to
        # resolve `npm`, which the minimal PATH does not carry.
        f'{{ {toolchain_path_preamble()}PATH="$atlas_tc_path$PATH"; export PATH; }} && '
        + run
    )


def uv_preamble() -> str:
    """Binds `atlas_uv` to the first executable of the image's known uv
    locations (`UV_PATHS`, absolute and controller-named, never a PATH
    lookup), or ends the command's subshell with exit 127 naming every
    location tried, so a missing uv reads as such rather than as `not
    found` on one stale path."""
    tried = " ".join(shlex.quote(p) for p in UV_PATHS)
    return (
        f"atlas_uv=; for u in {tried}; do "
        'if [ -x "$u" ]; then atlas_uv="$u"; break; fi; done; '
        f'if [ -z "$atlas_uv" ]; then echo "no uv at any of: {" ".join(UV_PATHS)}" >&2; '
        "exit 127; fi; "
    )


def _tolerant_setup_phase(run: _Run) -> None:
    """The setup phase, with a failed command recorded instead of raised
    when the spec tolerates it (D1203's amendment of D95). The run goes on
    to the deny-all flip and its read-back exactly as after a success --
    nothing about the policy changes -- and the body is told
    (`Session.setup_failure`) that the environment did not build, so the
    execution tools refuse by name rather than run over whatever the
    failed command left half installed. Every other failure of the phase
    still ends the run."""
    spec = run.setup
    try:
        _setup_phase(run)
    except SetupCommandFailed as exc:
        if spec is None or not spec.tolerate_failure:
            raise
        run.setup_failure.append(str(exc))
        run.telemetry.record(
            "setup", "setup failed; the review continues without tool evidence",
            {"tolerated": True}, status=ERROR, error=str(exc),
        )  # fmt: skip


def _setup_phase(run: _Run) -> None:
    """The repo's declared setup commands, one exec each, while egress is
    still allowed (issue #819, D95). The interpreter is resolved first --
    before any PR content exists, the same pre-unpack resolution every
    tool path uses -- and a command that fails, times out, or outlives
    its budget fails the run closed: a setup the repo declared and did
    not get is not a review to continue, it is the broken state named in
    the issue. The phase ends at the deny-all flip `_provision` performs
    right after; nothing of the review runs before it."""
    spec = run.setup
    assert spec is not None and spec.commands
    _relase_for_phase(run)
    python, answered = run.telemetry.span(
        "interpreter",
        "resolve trusted python",
        lambda: _resolve_python_text(run),
        after=lambda resolved: _python_fields(resolved[0]),
    )
    if isinstance(python, ExecFailed):
        # The resolution exec itself failed -- a machinery failure this
        # run cannot distinguish from a transient one, not a property of
        # the image: a fresh runner may resolve fine. The run still fails
        # closed.
        raise BoundaryError(
            f"the setup phase's interpreter resolution failed: {python.detail}"
        )
    if python is None:
        # The resolution ran and established that no trusted interpreter
        # exists on this image -- deterministic across the fresh runners
        # every lens gets, so re-running the same resolution per lens
        # would fail identically.
        raise BoundaryError(
            "the setup phase found no trusted interpreter to run the "
            "repo's setup commands with"
        )
    for name, data in spec.files.items():
        # The spec's declared default-branch files, into the neutral
        # directory under their own names before the first command: a
        # relative `-r requirements.txt` has to resolve there. The names
        # are grammar-validated (plain repo-root-relative paths), and
        # the content is the default branch's -- the same read source
        # the spec itself came from, never the PR head. A nested name
        # gets its parent directory created in the upload's own script.
        purpose = f"setup file {name}"
        run.deadline.check(purpose)
        parents = name.rsplit("/", 1)[0] if "/" in name else None
        _upload(
            run,
            data,
            f"{run.neutral_dir}/{name}",
            purpose,
            parents=f"{run.neutral_dir}/{parents}" if parents else None,
        )
    for n, command in enumerate(spec.commands, start=1):
        purpose = f"setup command {n}"
        run.deadline.check(purpose)
        code, text = _exec(
            run,
            _Exec(
                "setup",
                purpose,
                setup_command_script(command, python, run.neutral_dir),
                budget_s=SETUP_BUDGET_S,
            ),
        )  # fmt: skip
        run.telemetry.record(
            "setup", purpose,
            {"command_index": n, "exit_status": code},
            status=ERROR if code != 0 else OK,
            error=(
                "" if code == 0
                else f"exit {code}: {guest_text(text, GUEST_TAIL_CHARS)}"
            ),
        )  # fmt: skip
        if code != 0:
            raise SetupCommandFailed(
                f"setup command {n} failed (exit {code}) with the resolved "
                f"interpreter {python.path} ({python.version}; the resolve "
                f"step answered for: {reported_candidates(answered)}): "
                f"{guest_text(text, GUEST_TAIL_CHARS)}"
            )
    if relative_outputs(spec.outputs):
        _relocate_outputs(run, spec.outputs)


def _relocate_outputs(run: _Run, outputs: tuple[str, ...]) -> None:
    """Moves the declared checkout-relative outputs under the fixed
    `OUTPUTS_ROOT` (D1266), still before the flip: the execution copies
    link them from there. An output the commands did not produce is the
    setup's own failure, tolerated or raised exactly like a failed
    command, so the tools refuse by name instead of running against a
    half-built environment."""
    purpose = "setup outputs"
    run.deadline.check(purpose)
    code, text = _exec(
        run,
        _Exec(
            "setup",
            purpose,
            relocate_outputs_script(run.neutral_dir, outputs),
            budget_s=SETUP_BUDGET_S,
        ),
    )
    detail = guest_text(text, GUEST_TAIL_CHARS)
    run.telemetry.record(
        "setup", purpose,
        {"outputs": len(relative_outputs(outputs)), "exit_status": code},
        status=ERROR if code != 0 else OK,
        error="" if code == 0 else f"exit {code}: {detail}",
    )  # fmt: skip
    if code != 0:
        raise SetupCommandFailed(
            f"the declared setup outputs could not be moved into place "
            f"(exit {code}): {detail}"
        )


def _egress_proof(run: _Run) -> None:
    """Behavioural evidence that the deny-all flip held, on the only
    runners that ever had egress allowed (issue #819, D95): the read-back
    proves what the control plane stored, this shows the guest cannot
    connect out to an IP literal and a hostname. `OPEN` fails the run
    closed -- a policy that read back deny-all but connects is the
    enforcement the whole review phase rests on. An `UNVERIFIED` verdict
    (the check itself could not run or a target went unreported) is
    recorded as an error and does not fail the run: the read-back remains
    the enforced gate, exactly as the probe's own egress check is
    evidence beside it, not the gate."""
    verdict = _egress_check(run)
    clean = verdict.startswith("no outbound connection")
    run.telemetry.record(
        "egress",
        "behavioral check",
        {"verdict": verdict},
        status=OK if clean else ERROR,
        error=(
            ""
            if clean
            else f"the deny-all flip's behavioral check did not pass: {verdict}"
        ),
    )
    if verdict.startswith("OPEN"):
        raise PolicyNotEnforcedError(f"the deny-all flip did not hold: {verdict}")


def _raw_exec(run: _Run, step: _Exec) -> bytes:
    """One exec's send, with the verdict-loss schedule behind it when the
    exec is idempotent: a 5xx, a reset connection, an SSL read cut short
    (`_is_exec_verdict_loss`) and a 429, whose Retry-After is honored,
    are retried on the verdict schedule (`VERDICT_BACKOFF` -- #980's
    shared loop, `_retry_losses`), each failed attempt and each retry
    recorded in the run's events with its attempt and the request's
    evidence. A 4xx refusal, an oversized response, a stalled response or
    a socket timeout is an answer, not a lost one, and raises at once; a
    non-idempotent exec never retries here. The deadline bounds the loop,
    checked before and after every wait, and each attempt gets its own
    window from what is left."""
    # Each attempt holds the exec lock the keepalive refreshes through; the
    # waits between them do not. Six honored Retry-After waits come to 12
    # minutes, and the hold expires five after its last refresh (#1514).
    if not step.idempotent:
        return _exec_once(run, step)
    return _retry_losses(
        run,
        VERDICT_BACKOFF,
        lambda: _exec_once(run, step),
        stage="exec",
        purpose=step.purpose,
        lost=_is_exec_verdict_loss,
    )


def _exec_once(run: _Run, step: _Exec) -> bytes:
    """One attempt of an exec, alone on this runner while it lasts: its own
    window from what the deadline has left, the first-frame window grown by a
    stdin body's floor-rate send time, and the send recorded in the run's
    events."""
    with run.exec_lock:
        return _exec_attempt(run, step)


def _exec_attempt(run: _Run, step: _Exec) -> bytes:
    left = run.deadline.check(step.purpose)
    timeout = left if step.budget_s is None else min(left, step.budget_s)
    # The first-frame window covers the exec's whole exchange up to
    # its first response byte (issue #1010): for an exec carrying
    # stdin, that exchange includes the request body's own send, so
    # the window grows by the whole seconds the body needs at the
    # floor send rate (`STDIN_SEND_MIN_BYTES_S`). A send still making
    # progress at even that rate is never failed by the window; a
    # hung part -- no frame, no progress -- dies inside it instead of
    # riding to the upload budget.
    first = min(
        run.first_frame_s + -(-len(step.stdin) // STDIN_SEND_MIN_BYTES_S),
        timeout,
    )
    fields: Fields = {
        "stage": step.stage,
        "purpose": step.purpose,
        "timeout_s": round(timeout, 1),
        "first_frame_s": None if first is None else round(first, 1),
        "bytes_sent": len(step.stdin),
        "env": "sprite default" if step.sprite_env else "minimal",
    }
    send = partial(_send, run, step, timeout, first)
    if step.quiet:
        return run.telemetry.span_quiet("exec", step.purpose, send, fields)
    return run.telemetry.span(
        "exec",
        step.purpose,
        send,
        fields,
        _exec_fields,
    )


def _send(run: _Run, step: _Exec, timeout: float, first: float | None) -> bytes:
    argv = exec_argv(step.script, len(step.stdin), step.sprite_env)
    try:
        return run.api.exec(run.name, argv, step.stdin, timeout, first)
    except StreamTimeoutError as exc:
        exc.args = (_timeout_text(step, exc),)
        raise


def _timeout_text(step: _Exec, exc: StreamTimeoutError) -> str:
    if exc.first_byte:
        what = (
            "an upload whose part sent no frame"
            if step.stdin
            else "a command that sends no input, not even the start marker"
        )
        return (
            f"{step.stage} stage, {step.purpose}: silent -- no output frame for "
            f"{what} ({exc})"
        )
    got = exc.received
    return (
        f"{step.stage} stage, {step.purpose}: output stopped before the exit "
        f"marker after {len(got)} byte(s) (frames {frames_seen(got)}), last "
        f"output {guest_text(decode_exec_output(got), 120)!r} ({exc})"
    )


def _exec_fields(raw: bytes) -> Fields:
    code, _ = parse_exit(decode_exec_output(raw))
    return {
        "bytes_received": len(raw),
        "frames_seen": frames_seen(raw),
        "exit_status": code,
    }


def _is_detached(step: _Exec) -> bool:
    """Whether this exec must not hold one HTTP request open for its
    whole run: budgeted past the gateway window and carrying no stdin
    (a background copy could not be fed). An exec with no budget of its
    own stays in-band -- its window is whatever the deadline has left,
    and nothing here knows how long it means to run."""
    return (
        step.budget_s is not None and step.budget_s > GATEWAY_SAFE_S and not step.stdin
    )


def _detached_launch_script(step: _Exec, directory: str) -> str:
    """The script that starts `step.script` in the Sprite's background
    and returns at once: its output to one file, its exit status to
    another, both under a directory this run chose. The launch is
    guarded by the started-marker it writes before it spawns, so a
    re-sent launch -- the launch exec is idempotent, and a 500 that
    answered after the server ran it is indistinguishable from one that
    answered before -- cannot start a second copy of the command. The
    background group's own streams are closed off, so nothing of it
    holds the exec channel open past the launcher's exit.

    The exit status is written by an EXIT trap inside the background
    shell, not by a command after the payload: a payload whose top level
    executes a bare `exit` would otherwise leave the background shell
    before the write and never name its status -- the polls would wait
    out the budget on a command that finished. A `SIGKILL` still skips
    the trap; that is the never-marker case, which fails closed."""
    return (
        f"# {DETACHED_LAUNCH_TAG} {directory}\n"
        f"mkdir -p {shlex.quote(directory)}\n"
        f"if [ -f {directory}/started ]; then :\n"
        "else\n"
        f"  echo started > {directory}/started\n"
        f'  {{ trap \'s=$?; printf "%s\\n" "$s" > '
        f"{directory}/rc' EXIT\n"
        f"  {{ {DETACHED_PAYLOAD_BEGIN}\n{step.script}\n"
        f"{DETACHED_PAYLOAD_END}\n"
        f"}} > {directory}/out 2>&1; }} "
        "</dev/null >/dev/null 2>&1 &\n"
        "fi\n"
    )


def _detached_poll_script(directory: str, wait_s: float | None = None) -> str:
    """One read of the detached run's state: its exit status and output
    when the marker file exists, `WAIT` while the started-marker says
    the command is in flight, `NOT_STARTED` when not even the launcher's
    marker landed -- the poll answer that authorizes one re-sent launch.

    With `wait_s` -- the no-socket fallback, where no hold can keep the
    Sprite awake between the polls -- the script first waits up to
    `wait_s` for the rc file, so the request itself is the activity and
    the exec stream is nearly continuous; the tag comment names the
    shape, so the fake and the tests can tell it from the plain poll.
    The wait is the caller's clamp (`_long_poll_wait_s`), never this
    module's fixed cap: a tail poll's window is smaller than the cap,
    and its request must end inside it. The clock ends the wait, because
    each turn costs more than its sleep in a guest the polled command
    keeps busy; the count of turns ends it when that clock is set back."""
    wait = (
        (
            "n=0\n"
            f"end=$(($(date +%s) + {max(int(wait_s), 1)}))\n"
            f'while [ "$n" -lt {round(wait_s * 10)} ]'
            f" && [ ! -f {directory}/rc ]"
            ' && [ "$(date +%s)" -lt "$end" ]; do\n'
            "  sleep 0.1\n"
            "  n=$((n+1))\n"
            "done\n"
        )
        if wait_s is not None
        else ""
    )
    return (
        f"# {DETACHED_POLL_TAG} {directory}\n"
        + (f"# {DETACHED_LONG_POLL_TAG}\n" if wait_s is not None else "")
        + wait
        + f"if [ -f {directory}/rc ]; then\n"
        f'  echo "{DETACHED_RC_TAG}$(cat {directory}/rc)"\n'
        f"  cat {directory}/out\n"
        f'elif [ -f {directory}/started ]; then echo "{DETACHED_WAIT_TAG}"\n'
        f'else echo "{DETACHED_NOT_STARTED_TAG}"\n'
        "fi\n"
    )


def _long_poll_wait_s(run: _Run, window: float) -> float:
    """The wait one long poll may spend inside the guest, clamped to the
    request's effective window: the poll budget, the exec's remaining
    budget and the deadline's remainder, whichever is smallest, less the
    request's own framing margin -- so the poll's request always ends
    inside its window, and a wait the window cannot hold is no wait at
    all (a plain read; the budget or the deadline raises next, labeled).
    The first-frame window bounds the wait besides -- the response's
    first byte may be the whole buffered answer, so a wait longer than
    the window would be cut, not answered -- and a first-frame window
    that cannot hold the minimal wait is a configuration the fallback
    refuses at once, naming the flag, instead of polling in a spin."""
    if run.first_frame_s - DETACHED_LONG_POLL_MARGIN_S < DETACHED_LONG_POLL_MIN_WAIT_S:
        raise BoundaryError(
            f"the long poll's wait cannot fit this run's first-frame "
            f"window: --first-frame-seconds {run.first_frame_s:g}s leaves "
            f"no room for the minimal {DETACHED_LONG_POLL_MIN_WAIT_S:g}s "
            f"wait beside the {DETACHED_LONG_POLL_MARGIN_S:g}s framing "
            "margin, so the no-socket fallback is refused; raise the flag "
            "or hold the Sprite with a Tasks socket"
        )
    effective = min(window, max(run.deadline.remaining(), 0.0))
    return max(
        min(DETACHED_LONG_POLL_WAIT_S, effective - DETACHED_LONG_POLL_MARGIN_S),
        0.0,
    )


def _hold_socket_script() -> str:
    """The once-per-run probe of the guest's Tasks socket: present means
    the detached execs hold their Sprite awake with tasks; absent means
    they fall back to long polls, because no hold can exist."""
    return (
        f'if [ -S {SOCKET_PATH} ]; then echo "{HOLD_SOCKET_TAG}present"; '
        f'else echo "{HOLD_SOCKET_TAG}absent"; fi\n'
    )


def _detached_result(text: str) -> tuple[int, str] | None:
    """The exit status and output of a finished detached run, read from
    the completing poll's answer; None while it is still waiting. The
    poll's own wrapper exit is not the command's -- the command wrote
    its own to the rc file, and that is the one returned.

    The poll's own rc line is the **first** `DETACHED_RC_TAG` in its
    output -- the poll echoes it before `cat` reads the output file, so
    nothing of the command's own output can precede it, and a forged
    marker in that output (the untrusted guest's text) arrives after the
    real one and is ignored. A marker with no digits -- an rc file the
    read caught half-written -- is not a result either: the poll's state
    falls through to the caller's tag checks and fails closed there."""
    hits = list(re.finditer(re.escape(DETACHED_RC_TAG) + r"(\d+)", text))
    if not hits:
        return None
    code = int(hits[0].group(1))
    _, body = parse_exit(text[hits[0].end() :])
    return code, body.strip("\n")


class _ExecHold:
    """The awake-hold one detached exec runs under.

    A detached command's background copy has no activity of its own: the
    polls that wait for it are quiet execs, and a Sprite pauses after
    about 30 seconds without activity, so an unheld detached command
    starves while its polls wait out the budget. `start` asks once per
    run whether the guest carries the Tasks socket and, when it does,
    creates the hold before the launch. `refresh_due` is called from the
    poll loop, which is already running, and refreshes at the cadence
    (`REFRESH_S`); the refresh rides the same exec lock the polls do, so
    it cannot interleave one. `release` deletes the hold on every path
    -- success, timeout, exception -- best-effort: a hold left behind
    expires with its 5-minute task, and a delete failure is recorded,
    never allowed to change the exec's own outcome. A hold failure
    (create or refresh) fails the exec closed, the way the lens hold
    fails the lens: a Sprite whose task socket refuses a hold is one
    this runner cannot keep awake.

    The no-socket case is not a failure: when the probe answers absent,
    `start` makes no client, and the exec's polls are long polls instead
    (`_detached_poll_script`'s `long_wait`) -- the request itself is the
    activity. A socket seen present whose create then fails is never
    absorbed into that fallback: the fallback is for a socket the image
    does not have, not for one that refused.

    On a lease-wakefulness run the socket is never asked at all: the
    backend's wakefulness is the control-plane keep-awake lease
    provisioning took before the first long-running command, and the
    polls are long polls -- the request itself the activity -- whether
    that lease landed or not. A guest Tasks socket this backend carries
    is never this run's dependency, so a beta whose guest Tasks POST
    fails cannot fail an exec here."""

    def __init__(self, run: _Run, name: str) -> None:
        self._run = run
        self._name = name
        self._client: ExecTaskClient | None = None
        self._released = False
        self._refreshed_at = 0.0

    @property
    def long_poll(self) -> bool:
        """Whether this exec's polls are long polls: True when no hold
        could be made because the guest carries no Tasks socket, or
        because the run's wakefulness is the control-plane lease."""
        return self._client is None

    def start(self) -> None:
        run = self._run
        if run.wakefulness == WAKEFULNESS_LEASE:
            # One decision per run, the probe's own cadence: the lease
            # provisioning took is this run's wakefulness, the guest
            # Tasks socket is never asked, and the polls are long polls
            # -- the poll request itself the activity -- whether the
            # lease landed or not.
            if "lease" not in run.exec_hold_socket:
                run.exec_hold_socket["lease"] = True
                run.telemetry.record(
                    "keepalive",
                    "wakefulness decided",
                    {"path": "control-plane lease; exec polls are long polls"},
                )
            return
        if not run.exec_hold_socket:
            _code, text = _exec(
                run,
                _Exec(
                    "keepalive",
                    "task socket probe",
                    _hold_socket_script(),
                    budget_s=PROBE_BUDGET_S,
                    idempotent=True,
                ),
            )
            run.exec_hold_socket["present"] = HOLD_SOCKET_TAG + "present" in text
        if not run.exec_hold_socket["present"]:
            return
        client = ExecTaskClient(Session(run))
        # The create is its own quiet span: a hold the guest refuses is
        # this exec's failure, and the span is where its guest exit text
        # and HTTP status land -- not only in the runner note the draft
        # would carry. A hold that lands records nothing (span_quiet):
        # the exec hold's cadence is not an event, exactly as its polls
        # are not.
        run.telemetry.span_quiet(
            "keepalive", "task hold create", lambda: create_hold(client, self._name)
        )
        self._client = client
        self._refreshed_at = run.deadline.clock.monotonic()

    def refresh_due(self) -> None:
        """One refresh when the cadence asks for one. A refresh after
        this hold's release is impossible here, not merely discouraged:
        the Tasks PUT is an upsert, so a post-release refresh would
        resurrect the hold the exec just released. A refresh that fails
        raises -- the exec fails closed, and `release` still runs
        through the caller's `finally`; its own span carries the guest
        exit text and status the failure had."""
        if self._client is None or self._released:
            return
        now = self._run.deadline.clock.monotonic()
        if now - self._refreshed_at < REFRESH_S:
            return
        client = self._client
        try:
            self._run.telemetry.span_quiet(
                "keepalive", "task hold refresh", lambda: client.refresh(self._name)
            )
        except BoundaryError:
            # D1315: one refresh the control plane never answered is not a
            # lapsed hold. The hold expires five minutes after its last
            # refresh and the cadence is one a minute, so the next poll
            # tries again; the exec fails closed only once the hold could
            # have lapsed, with the refresh's own error.
            if now - self._refreshed_at >= HOLD_REFRESH_GRACE_S:
                raise
            return
        self._refreshed_at = self._run.deadline.clock.monotonic()

    def release(self) -> None:
        """Delete the hold, best-effort and bounded: the delete exec
        carries the hold budget, and any failure is recorded, not
        raised -- the exec's own error (if there was one) is the one the
        caller sees, and a forgotten hold expires with its task. The
        released flag lands before the delete, so not even a delete
        failure leaves a refresh able to run after it."""
        if self._client is None or self._released:
            return
        self._released = True
        try:
            self._client.delete(self._name)
        except Exception as exc:  # noqa: BLE001 - a delete never fails the exec
            self._run.telemetry.record(
                "keepalive",
                "exec hold delete failed",
                failure_evidence(exc) if isinstance(exc, BoundaryError) else {},
                status=ERROR,
                error=str(exc),
            )


def _exec_detached(run: _Run, step: _Exec) -> tuple[int | None, str]:
    """A long exec, run so that no single HTTP request outlives the
    gateway window: the command is launched into the Sprite's background
    by one short exec, and short polls wait for the exit marker it
    writes, read its output back when it lands, and re-send the launch
    -- guarded, so no second copy -- when a poll proves it never
    started. The exec lock is taken per request and released between
    polls, so the keepalive can refresh while the command runs.

    The whole exec runs under its own hold (`_ExecHold`): the polls are
    quiet execs, and a Sprite pauses without activity, so the polls
    alone would starve the very command they wait for. When the guest
    carries no Tasks socket, the polls are long polls instead. The wait
    is bounded by the exec's own budget, measured from the launch, and
    by the run's deadline, checked around every poll. The failure the
    launcher's started-marker cannot settle is a command killed before
    it could write its marker: no rc ever appears, the polls run out
    the budget, and the failure is the labeled one -- the command's
    fate is the live check's to answer, and a run that loses its
    reviewer process is a run that did not review."""
    directory = DETACHED_DIR_FMT.format(
        f"{run.name}-{run.detached_nonce}-{next(run.detached_seq)}"
    )
    digest = hashlib.sha256(directory.encode()).hexdigest()[:16]
    hold = _ExecHold(run, exec_task_name(digest))
    try:
        hold.start()
        return _detached_wait(run, step, directory, hold)
    finally:
        hold.release()


def _poll_unanswered(exc: BoundaryError) -> bool:
    """Whether a poll timed out with nothing of its answer in: no byte, or
    only the start marker, which comes before the poll looks at anything.
    Any byte after that is the finished command's result, and one that does
    not fit the window would stall there every time."""
    if not unanswered(exc):
        return False
    if not isinstance(exc, StreamTimeoutError) or exc.first_byte:
        return True
    return decode_exec_output(exc.received).strip() == START_MARKER


def _detached_wait(
    run: _Run, step: _Exec, directory: str, hold: _ExecHold
) -> tuple[int | None, str]:
    """The launch and the poll loop of one detached exec, under the hold
    its caller started. The hold is deleted by the caller's `finally`,
    whatever happens here.

    A poll nothing answered in time says nothing about the command, which
    may have starved the poll itself, and reading two files again is safe,
    so it counts as still running: the command's budget and the run's
    deadline end the wait. A refusal (a 4xx) is an answer, and final, and
    so is a poll that stalled inside its answer (`_poll_unanswered`)."""
    launch = _Exec(
        step.stage,
        f"{step.purpose} (launch)",
        _detached_launch_script(step, directory),
        budget_s=DETACHED_POLL_BUDGET_S,
        idempotent=True,
    )
    _exec(run, launch)
    started = run.deadline.clock.monotonic()
    relaunches = 0
    unknown_noted = False
    polls = 0
    long_poll = hold.long_poll
    while True:
        run.deadline.check(f"{step.purpose} (wait)")
        budget_left = (
            None
            if step.budget_s is None
            else step.budget_s - (run.deadline.clock.monotonic() - started)
        )
        if budget_left is not None and budget_left <= 0:
            raise BoundaryError(
                f"{step.stage} stage, {step.purpose}: the detached command "
                f"never wrote its exit marker within its "
                f"{step.budget_s:g}s budget"
            )
        hold.refresh_due()
        window = DETACHED_POLL_BUDGET_S
        if budget_left is not None:
            window = min(window, budget_left)
        wait_s = _long_poll_wait_s(run, window) if long_poll else None
        poll = _Exec(
            step.stage,
            f"{step.purpose} (poll)",
            _detached_poll_script(directory, wait_s),
            budget_s=window,
            idempotent=True,
            quiet=True,
        )
        try:
            _code, text = _exec(run, poll)
        except (StreamTimeoutError, TransportTimeoutError) as exc:
            if not _poll_unanswered(exc):
                raise
            polls += 1
            run.telemetry.record(
                "exec", f"{step.purpose} (poll unanswered)", {"polls": polls},
                status=ERROR, error=str(exc),
            )  # fmt: skip
            _sleep(DETACHED_LONG_POLL_GAP_S)
            continue
        # The state decision is ordered against a forged marker: the rc
        # result (the poll's own first tag, before any of the command's
        # output) decides first, and only a poll that reported no rc at
        # all is compared against the wait/not-started tags -- which its
        # script prints alone, with the output file unread. A guest's
        # forged tag inside its own output therefore cannot reclassify a
        # finished run, and a poll whose answer is none of the three
        # shapes fails closed rather than looping.
        result = _detached_result(text)
        if result is None:
            state = text.strip()
            if state == DETACHED_NOT_STARTED_TAG:
                relaunches += 1
                if relaunches > DETACHED_RELAUNCH_MAX:
                    raise BoundaryError(
                        f"{step.stage} stage, {step.purpose}: the detached "
                        "launch never started; re-sends exhausted"
                    )
                _exec(run, launch)
                continue
            if state != DETACHED_WAIT_TAG and not unknown_noted:
                # A poll that answers nothing usable -- an rc file caught
                # half-written, say -- is recorded once and waited out:
                # the budget is the bound on a writer that never names
                # its status, and the record is the diagnosis.
                unknown_noted = True
                run.telemetry.record(
                    "exec",
                    f"{step.purpose} (poll unreadable)",
                    {},
                    status=ERROR,
                    error=f"the poll answered neither a wait nor a "
                    f"not-started state: {guest_text(text, GUEST_TAIL_CHARS)!r}",
                )  # fmt: skip
            polls += 1
            # Still running: wait out this poll's interval before the next
            # read. Under a hold that interval is the poll cadence -- short
            # at first, so a command that finishes quickly is read on the
            # next poll without a long tail, then out to `DETACHED_POLL_S`.
            # A long poll has just waited inside the guest for the rc file,
            # so its gap is a token one -- the cycle of wait plus gap stays
            # under the idle pause the hold would have covered -- but it is
            # not zero: the gap is what lets the clock (and so the budget
            # and the deadline) advance against a poll that never answers.
            _sleep(
                min(
                    _poll_wait(polls) if not long_poll else DETACHED_LONG_POLL_GAP_S,
                    max(run.deadline.remaining(), 0.1),
                )
            )
            continue
        exit_code, output = result
        run.telemetry.record(
            "exec",
            f"{step.purpose} (detached)",
            {
                "waited_s": round(run.deadline.clock.monotonic() - started, 1),
                "polls": polls,
                "exit_status": exit_code,
            },
        )  # fmt: skip
        return exit_code, output


def _exec(run: _Run, step: _Exec) -> tuple[int | None, str]:
    """One exec at a time on this runner (`_exec_once` takes the lock). The
    lens keepalive refreshes from its own thread, and a tool call must not
    share the stream with it. An
    exec budgeted past the gateway window (`_is_detached`) runs launched-
    and-polled instead, and takes the lock per request only."""
    if _is_detached(step):
        return _exec_detached(run, step)
    return parse_exit(strip_start(decode_exec_output(_raw_exec(run, step))))


Availability = dict[str, bool] | ExecFailed
Resolved = TrustedPython | ExecFailed | None


def _probe(run: _Run, tools: tuple[ToolSpec, ...]) -> Availability:
    binaries = tuple(t.binary for t in tools)
    if not binaries:
        return {}
    code, text = _exec(
        run,
        _Exec(
            "tool check",
            "tool check",
            probe_script(binaries),
            budget_s=PROBE_BUDGET_S,
            idempotent=True,
        ),
    )
    if code != 0:
        failed = ExecFailed(
            "availability probe", code, guest_text(text, GUEST_TAIL_CHARS)
        )
        run.telemetry.record(
            "tool check", "availability", {"exit_status": code},
            status=ERROR, error=failed.detail,
        )  # fmt: skip
        return failed
    found = parse_probe(text, binaries)
    paths = parse_paths(text)
    run.telemetry.record(
        "tool check",
        "availability",
        {
            **{f"has_{b}": ok for b, ok in found.items()},
            **{f"path_{b}": where for b, where in paths.items()},
        },
    )
    return found


@dataclass(frozen=True)
class _Found:
    available: Availability
    python: Resolved

    @property
    def trusted_python(self) -> TrustedPython | None:
        return self.python if isinstance(self.python, TrustedPython) else None


def _python_for(run: _Run, job: RunnerJob) -> Resolved:
    if not (job.diagnose or any(t.needs_python for t in job.tools)):
        return None
    return run.telemetry.span(
        "interpreter",
        "resolve trusted python",
        lambda: _resolve_python(run),
        after=_python_fields,
    )


def _resolve_python(run: _Run) -> Resolved:
    return _resolve_python_text(run)[0]


def _resolve_python_text(run: _Run) -> tuple[Resolved, str]:
    """The trusted interpreter and the resolve exec's own answer, so a caller
    that needs to say what was found (the setup phase's failure note) can."""
    code, text = _exec(
        run,
        _Exec(
            "interpreter",
            "resolve python",
            resolve_script(
                neutral_dir=run.neutral_dir,
                candidates=candidates_glob(run.python_candidates),
            ),
            budget_s=PROBE_BUDGET_S,
            idempotent=True,
        ),
    )
    if code != 0:
        return (
            ExecFailed(
                "interpreter resolution", code, guest_text(text, GUEST_TAIL_CHARS)
            ),
            text,
        )
    return choose_python(text, run.python_candidates or ()), text


def _python_fields(python: Resolved) -> Fields:
    match python:
        case TrustedPython(path=path, version=version):
            return {"python": path, "python_version": version}
        case ExecFailed(exit_code=code):
            return {"python": "resolution failed", "exit_status": code}
    return {"python": "none found"}


def _diagnose(
    run: _Run, specs: tuple[DiagnosticSpec, ...], enabled: bool
) -> list[Diagnostic]:
    return [_diagnostic(run, spec) for spec in specs] if enabled else []


def _diagnostic(run: _Run, spec: DiagnosticSpec) -> Diagnostic:
    """Never fatal: a diagnostic that fails or hangs is itself the result."""
    budget = PROBE_BUDGET_S if spec.bound_s is None else spec.bound_s + 10.0
    step = _Exec(
        "diagnostic",
        spec.name,
        spec.script,
        budget_s=budget,
        sprite_env=spec.sprite_env,
    )
    try:
        code, text = _exec(run, step)
    except BoundaryError as exc:
        return _recorded(
            run, Diagnostic(spec.name, spec.expectation, None, f"exec failed: {exc}")
        )
    return _recorded(
        run, Diagnostic(spec.name, spec.expectation, code, summarize(text))
    )


def _recorded(run: _Run, result: Diagnostic) -> Diagnostic:
    run.telemetry.record(
        "diagnostic",
        result.name,
        {
            "expectation": result.expectation,
            "exit_status": result.exit_code,
            "detail": result.detail,
        },
    )
    return result


def _upload(
    run: _Run,
    data: bytes,
    path: str = SOURCE_ARCHIVE,
    purpose: str = "source upload",
    *,
    parents: str | None = None,
) -> None:
    """Writes `data` to the controller-chosen `path` and verifies the bytes
    the guest holds against the digest of the bytes sent, so a write this
    controller cannot prove landed whole is a failure, never a silent
    pass.

    The write is one `PUT fs/write` request (`sprites_api.write_file`):
    the body is exactly the bytes sent, the response's `WriteResponse`
    names the size written, and the file is overwritten whole -- so the
    exec-stdin chunking is gone from the common path, and with it the
    silent-part case a hung chunk exec used to ride to the upload budget
    (issue #1010). The `sha256sum` read-back that follows is the gate:
    the Sprites docs' own 503 `control_plane_unavailable` note says a
    failed write may still have landed partly, so the response alone is
    never trusted -- a mismatched or unreadable digest fails the attempt,
    and the retry rewrites the whole file and verifies again, bounded by
    `UPLOAD_WRITE_RETRIES` and the run's deadline. The digest exec runs
    in the guest under the same isolation every exec does; it reads the
    controller-chosen path and prints one hex line.

    Only an API without the write endpoint -- the write call's own 404 or
    a 405, an answer about the route, not about the bytes -- falls back to
    the chunked exec-stdin path (`_upload_chunked`); a 5xx, a 429 or a
    lost connection retries the write itself, because the digest gate
    makes a re-send over a possibly-partial write safe. A 4xx refusal is
    definitive and raises. Only the write call's own route answer triggers
    the fallback: a 404 from any other call in the upload -- the digest
    read-back on a Sprite that has gone, say -- is the upload's failure,
    never a fallback trigger.

    `parents`, when given, is a directory the fallback's script creates
    first -- the setup spec's declared files may name a nested path, and
    the write endpoint creates parent directories itself (the documented
    `mkdirParents` default)."""
    size = len(data)
    try:
        run.telemetry.span(
            "upload",
            f"{size}-byte tarball",
            lambda: _write_whole(run, data, path, purpose),
            {"bytes": size},
            _upload_fields,
        )
    except _WriteUnsupported as exc:
        run.telemetry.record(
            "upload",
            "fs/write unavailable",
            {"bytes": size, "http_status": exc.http_status},
            error=str(exc),
        )  # fmt: skip
        _upload_chunked(run, data, path, purpose, parents=parents)


class _WriteUnsupported(BoundaryError):
    """The write endpoint itself is absent: the fs/write call's own 404
    (the endpoint unknown to this API) or 405 (the method not allowed on
    it) -- an answer about the API version, and the chunked fallback is
    what such an API gets. Only this error, raised from the write call
    itself, sends an upload to the fallback; a 404 from any other call in
    the upload (a digest read-back on a gone Sprite, say) is the upload's
    own failure, never a fallback trigger."""

    def __init__(self, message: str, http_status: int | None) -> None:
        super().__init__(message)
        self.http_status = http_status


def _upload_fields(reported: int | None) -> Fields:
    return {"runner_received": reported, "digest": "verified"}


def _write_whole(run: _Run, data: bytes, path: str, purpose: str) -> int | None:
    """One whole-file write plus its digest gate, retried as a unit: a
    write the transport lost, a write whose digest came back different,
    and the rewrite each earns are the same attempt budget
    (`UPLOAD_WRITE_RETRIES` rewrites after the first), each wait on the
    control schedule (`CONTROL_BACKOFF`) and deadline-checked, the
    write's own window clamped to the review's remaining deadline like
    the digest exec beside it. A digest read-back that cannot produce a
    digest -- the write "succeeded" but left no file, an unreadable
    answer, a transport loss the read's own retries could not recover --
    spends the same budget: the whole file is rewritten and read again.
    An error body whose own `retryable` is false is final whatever the
    status. A refusal or the deadline is terminal, and exhaustion raises
    fail-closed: an upload whose bytes the guest provably does not hold
    is never passed along as written. The write call's own 404 or 405 is
    the route's absence and raises `_WriteUnsupported`; a 404 from the
    digest read-back -- a Sprite gone between the write and its gate,
    say -- is the upload's failure, never a fallback trigger."""
    assert len(CONTROL_BACKOFF.waits()) >= UPLOAD_WRITE_RETRIES, (
        "the write retry indexes the control schedule by attempt; the "
        "schedule must have a wait for every rewrite the budget allows"
    )
    expected = hashlib.sha256(data).hexdigest()
    reported: int | None = None
    last_read_failure: str | None = None
    for attempt in range(UPLOAD_WRITE_RETRIES + 1):
        try:
            reported = run.api.write_file(
                run.name, path, data, timeout_s=max(run.deadline.remaining(), 0.0)
            )
        except NotFoundError as exc:
            raise _WriteUnsupported(str(exc), exc.http_status) from exc
        except RefusedError as exc:
            if isinstance(exc, RateLimitedError):
                if attempt >= len(CONTROL_BACKOFF.waits()) or exc.retryable is False:
                    raise
                _retry_the_write(
                    run,
                    purpose,
                    attempt,
                    CONTROL_BACKOFF.wait(attempt, exc.retry_after),
                    exc,
                )
                continue
            if exc.http_status == 405:
                raise _WriteUnsupported(str(exc), exc.http_status) from exc
            raise
        except BoundaryError as exc:
            if (
                attempt >= len(CONTROL_BACKOFF.waits())
                or not _is_verdict_loss(exc)
                or exc.retryable is False
            ):
                raise
            _retry_the_write(run, purpose, attempt, CONTROL_BACKOFF.wait(attempt), exc)
            continue
        try:
            digest = _guest_digest(run, path, purpose)
        except _DigestReadFailed as exc:
            # The write answered success but left nothing the controller
            # can verify -- no file, an unreadable digest, a transport
            # loss the read's own retries could not recover: the same
            # whole-file attempt budget applies, the rewrite happening
            # before the next read. A refusal or the deadline is never
            # this shape; both stay terminal.
            last_read_failure = str(exc)
            run.telemetry.record(
                "upload",
                "digest read failed",
                {"attempt": attempt + 1, "written": reported},
                status=ERROR,
                error=last_read_failure,
            )  # fmt: skip
            if attempt >= UPLOAD_WRITE_RETRIES:
                break
            run.deadline.check(f"{purpose} retry")
            _sleep(
                min(
                    CONTROL_BACKOFF.wait(attempt),
                    max(run.deadline.remaining(), 0.0),
                )
            )
            run.deadline.check(f"{purpose} retry")
            continue
        if digest == expected:
            return reported
        run.telemetry.record(
            "upload",
            "digest mismatch",
            {"attempt": attempt + 1, "written": reported},
            status=ERROR,
            error=(
                f"{purpose}: the guest's sha256sum read {digest}, not the "
                f"{expected} of the bytes sent -- the write did not land "
                f"whole; the whole file is rewritten"
            ),
        )  # fmt: skip
        if attempt >= UPLOAD_WRITE_RETRIES:
            break
        run.deadline.check(f"{purpose} retry")
        _sleep(min(CONTROL_BACKOFF.wait(attempt), max(run.deadline.remaining(), 0.0)))
        run.deadline.check(f"{purpose} retry")
    tail = (
        f"; the last digest read: {last_read_failure}"
        if last_read_failure is not None
        else ""
    )
    raise BoundaryError(
        f"{purpose}: the guest does not hold the bytes sent after "
        f"{UPLOAD_WRITE_RETRIES + 1} whole-file writes (last write "
        f"reported {reported}){tail}"
    )


def _retry_the_write(
    run: _Run, purpose: str, attempt: int, delay: float, error: BoundaryError
) -> None:
    """One failed write attempt's record and its wait, deadline-checked on
    both sides."""
    run.telemetry.record(
        "upload",
        "write retried",
        {
            "attempt": attempt + 1,
            "wait_s": round(delay, 1),
            **failure_evidence(error),
        },
        status=ERROR, error=str(error),
    )  # fmt: skip
    run.deadline.check(f"{purpose} retry")
    _sleep(min(delay, max(run.deadline.remaining(), 0.0)))
    run.deadline.check(f"{purpose} retry")


class _DigestReadFailed(BoundaryError):
    """The digest read-back could not produce a digest: the file the
    write was supposed to leave is absent (a `sha256sum` exit 1), its
    output is unreadable, or the read's transport lost the answer after
    its own retries. A retryable failure -- the upload's whole-file
    attempt budget rewrites the file and reads again. A 4xx refusal or
    the deadline is never this error; both stay terminal."""


def _guest_digest(run: _Run, path: str, purpose: str) -> str:
    """The guest's own sha256 of the file at `path`, read back with one
    bounded, idempotent exec -- the gate that makes a re-send safe and a
    partial write visible. A digest the guest cannot produce -- a missing
    file, no `sha256sum` on the image, an unreadable answer, or a
    transport loss its own retries could not recover -- raises
    `_DigestReadFailed`, the retryable shape the caller's rewrite budget
    spends. A refusal or the deadline is terminal here: an upload this
    controller can never verify, or has no wall left to verify in, fails
    closed without a rewrite."""
    try:
        code, text = _exec(
            run,
            _Exec(
                "upload",
                f"{purpose} (digest)",
                f"sha256sum {shlex.quote(path)}",
                budget_s=PROBE_BUDGET_S,
                idempotent=True,
            ),
        )
    except BoundaryError as exc:
        if not _is_verdict_loss(exc):
            raise
        raise _DigestReadFailed(
            f"{purpose}: the digest read-back lost its answer: {exc}"
        ) from exc
    found = _DIGEST_RE.search(text)
    if code != 0 or found is None:
        raise _DigestReadFailed(
            f"{purpose}: the digest read-back failed (exit {code}): "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    return found.group(1)


def _upload_chunked(
    run: _Run,
    data: bytes,
    path: str = SOURCE_ARCHIVE,
    purpose: str = "source upload",
    *,
    parents: str | None = None,
) -> None:
    """The chunked exec-stdin upload (`UPLOAD_CHUNK_BYTES` per exec), the
    fallback an API without the write endpoint gets. The body is chunked:
    the first chunk `cat >`, the rest `cat >>`, and every chunk's own
    `wc -c <` confirms the cumulative total. A live exec truncated single
    bodies between about 67,000 and 400,000 bytes to about 68,200
    (2026-11-30, the Stage 1 parity run's setup upload), so a chunk stays
    under that window and a truncated append cannot pass the count
    unnoticed.

    A chunk whose count came back short (issue #913: under several
    concurrent Sprites the exec channel dropped tail bytes with exit 0,
    about 8--10 short chunks per run) is retried with bounded attempts
    instead of failing the whole upload: the retry re-syncs the file to
    the last confirmed cumulative total -- `cat` over it rewrites it whole
    at that length, so a partially appended chunk cannot survive as a
    duplicate or a gap -- re-appends the full chunk, and re-counts. The
    last chunk's confirmed total is the final file's size, and -- as on
    the write path -- the bytes the guest holds are verified by a
    `sha256sum` read-back against the digest of the bytes sent, so a
    count-correct but content-wrong file fails closed too.

    The chunks are streamed off the archive in place -- one 64 KB slice
    per exec, never a second whole-archive list -- so the controller
    holds the archive once, whatever the configured cap raises the
    upload to. An archive whose chunk count cannot fit the run's
    remaining deadline at the floor per-exec cost is refused before any
    chunk is sent: hundreds of dead exchanges the deadline would
    eventually stop anyway is not a transfer, and the refusal names the
    size, the chunk count and the bound instead."""
    size = len(data)
    chunk_count = max(1, -(-size // UPLOAD_CHUNK_BYTES))
    floor_s = chunk_count * UPLOAD_CHUNK_FLOOR_S
    if floor_s > run.deadline.remaining():
        raise BoundaryError(
            f"{purpose}: the exec-stdin fallback would need {chunk_count} "
            f"chunk execs for this {size}-byte archive, past the floor "
            f"cost ({UPLOAD_CHUNK_FLOOR_S:g}s per exec) of the "
            f"{run.deadline.remaining():.0f}s the run has left -- the "
            "write endpoint is what carries an archive this size, and "
            "this API has none"
        )
    expected = hashlib.sha256(data).hexdigest()
    mkdir = f"mkdir -p {shlex.quote(parents)} && " if parents is not None else ""

    def carry_and_verify() -> int:
        written = 0
        for n in range(chunk_count):
            start = n * UPLOAD_CHUNK_BYTES
            chunk = data[start : start + UPLOAD_CHUNK_BYTES]
            written = _carry_chunk(
                run,
                chunk,
                path,
                purpose,
                written,
                n,
                chunk_count,
                mkdir if n == 0 else "",
            )
        digest = _guest_digest(run, path, purpose)
        if digest != expected:
            raise BoundaryError(
                f"{purpose}: the guest's sha256sum read {digest}, not the "
                f"{expected} of the bytes sent -- the chunked upload did "
                f"not land whole"
            )
        return written

    run.telemetry.span(
        "upload",
        f"{size}-byte tarball",
        carry_and_verify,
        {"bytes": size},
        lambda got: {"runner_received": got, "digest": "verified"},
    )


def _carry_chunk(
    run: _Run,
    chunk: bytes,
    path: str,
    purpose: str,
    written: int,
    n: int,
    chunks: int,
    prefix: str,
) -> int:
    """Append one chunk and confirm the cumulative total, retrying a
    short or unreadable count, and -- under the settle gate -- a lost
    exec, with bounded attempts (`UPLOAD_CHUNK_RETRIES`).

    `written` is the total the previous chunks confirmed (0 before the
    first), so the file is known to hold exactly that many bytes whenever
    this chunk's append is the only writer since. The first attempt
    appends plainly. A short or unreadable count is an answer the exec
    delivered, so the command has finished writing: the retry rewrites
    the file back down to `written` bytes from the file's own bytes
    (`_resync_to`) and re-appends the whole chunk, which makes every
    attempt start from a known state.

    A transport failure -- the exec raised with a 5xx, a reset connection
    or an SSL read cut short (`_is_exec_verdict_loss`) -- is different:
    nothing in the Sprites API documents that a 5xx means the command has
    stopped, and a gateway timeout is the gateway giving up on an origin
    that may still be executing the append. So the retry is gated on what
    the Sprite already received, read back after a settle: the file's
    size is read once after the waits, and the chunk is re-sent only when
    that size names one of the two shapes a finished writer can leave --
    exactly `written` (nothing of this chunk landed; the re-append is
    plain) or exactly `expected` (the whole chunk landed and its writer
    is done: a `cat >>` that wrote every byte has finished, so the file
    is already correct and nothing is sent again). Exactly `written` is
    also what a live writer with zero progress leaves -- the read cannot
    tell that writer from an absent one, and the two checks downstream of
    the read catch it: the re-append's own count confirms the total, and
    the unpack's gzip CRC and tar checksums confirm the bytes. Any other
    size -- a partial append, a total past the chunk's own -- is a writer
    this controller cannot reason about, and the upload fails closed with
    that named: no re-send races it, and the per-chunk count the retry
    would trust is never taken from a file in a state like that. The waits are the control
    schedule's, deadline-checked, each retry recorded with its attempt,
    a `reason`, and the request's evidence. A 4xx refusal, a stall or a
    socket timeout is not retried at all; an error body whose own
    `retryable` is false is final whatever the status."""
    assert len(CONTROL_BACKOFF.waits()) >= UPLOAD_CHUNK_RETRIES, (
        "the chunk retry indexes the control schedule by attempt; the "
        "schedule must have a wait for every retry the chunk budget allows"
    )
    # The controller's path goes into the guest's shell, so it is quoted
    # at the builder -- the write endpoint's own parameter takes the raw
    # path (the client urlencodes it), but every script here runs under
    # `/bin/sh -c`, where a space in a path is two words unquoted.
    append = f"cat {'>' if n == 0 else '>>'} {shlex.quote(path)}"
    script = f"{prefix}{append} && wc -c < {shlex.quote(path)}"
    expected = written + len(chunk)
    attempt = 0
    while True:
        error: BoundaryError | None = None
        code: int | None = None
        text = ""
        got: int | None = None
        try:
            code, text = _exec(
                run, _Exec("upload", purpose, script, chunk, UPLOAD_BUDGET_S)
            )
            got = _last_int(text)
        except BoundaryError as exc:
            if (
                attempt >= UPLOAD_CHUNK_RETRIES
                or not _is_exec_verdict_loss(exc)
                or exc.retryable is False
            ):
                raise
            error, code, text, got = exc, None, "", None
        if error is None and code == 0 and got == expected:
            return got
        if error is not None:
            # The exec's answer is lost, and the append it carried may or
            # may not have run: wait the schedule's wait, wait out the
            # settle, and read once what the Sprite received.
            delay = CONTROL_BACKOFF.wait(attempt)
            run.deadline.check(f"{purpose} retry")
            _sleep(min(delay, max(run.deadline.remaining(), 0.0)))
            run.deadline.check(f"{purpose} retry")
            _sleep(min(UPLOAD_SETTLE_S, max(run.deadline.remaining(), 0.0)))
            run.deadline.check(f"{purpose} retry")
            settled = _received_total(run, path, purpose)
            if settled == expected:
                # The whole chunk landed and its writer is done -- a
                # `cat >>` that wrote every byte has finished. The file is
                # already what this chunk should leave; nothing is sent
                # again over it.
                run.telemetry.record(
                    "upload",
                    "chunk received whole",
                    {
                        "chunk": n + 1,
                        "of": chunks,
                        "runner_wrote": settled,
                        "expected": expected,
                        **failure_evidence(error),
                    },
                    status=ERROR,
                    error=f"the exec failed, but the chunk had already landed whole: {error}",
                )  # fmt: skip
                return settled
            if settled != written:
                raise BoundaryError(
                    f"{purpose}: the failed exec's append may still be "
                    f"running -- after the settle the file holds {settled} "
                    f"bytes, neither the confirmed {written} nor the whole "
                    f"chunk's {expected} -- so it is not re-sent over: "
                    f"{error}"
                )
            # Nothing of this chunk landed: the re-append is plain, and
            # starts from the confirmed prefix by definition.
            attempt += 1
            run.telemetry.record(
                "upload",
                "chunk retried",
                {
                    "chunk": n + 1,
                    "of": chunks,
                    "attempt": attempt,
                    "reason": "transport",
                    "runner_wrote": settled,
                    "expected": expected,
                    **failure_evidence(error),
                },
                status=ERROR,
                error=f"the exec failed: {error}",
            )  # fmt: skip
            script = f"{prefix}{append} && wc -c < {shlex.quote(path)}"
            continue
        if attempt >= UPLOAD_CHUNK_RETRIES:
            break
        attempt += 1
        run.telemetry.record(
            "upload",
            "chunk retried",
            {
                "chunk": n + 1,
                "of": chunks,
                "attempt": attempt,
                "reason": "short write",
                "runner_wrote": got,
                "expected": expected,
            },
            status=ERROR,
            error=(
                f"runner wrote {got} of {expected} bytes (chunk {n + 1} of "
                f"{chunks}, exit {code})"
            ),
        )  # fmt: skip
        script = f"{prefix}{_resync_to(path, written)}{append} && wc -c < {shlex.quote(path)}"
    raise BoundaryError(
        f"{purpose}: runner wrote {got} of {expected} bytes "
        f"(chunk {n + 1} of {chunks}, exit {code}): "
        f"{guest_text(text, GUEST_TAIL_CHARS)}"
    )


def _received_total(run: _Run, path: str, purpose: str) -> int:
    """The file's current size, read back with one bounded, idempotent
    exec -- the read the settle gate trusts the file's state to. A file
    that does not exist is size zero -- the fresh-Sprite first chunk's
    POST can be lost before `cat >` ever ran -- and a read-back that
    fails some other way (a real `wc` failure, not an absent file) leaves
    the file's state unknown, and the caller fails closed on it."""
    code, text = _exec(
        run,
        _Exec(
            "upload",
            f"{purpose} (received check)",
            f"if [ -e {shlex.quote(path)} ]; then wc -c < {shlex.quote(path)}; "
            f"else echo 0; fi",
            budget_s=PROBE_BUDGET_S,
            idempotent=True,
        ),
    )
    got = _last_int(text)
    if code != 0 or got is None:
        raise BoundaryError(
            f"{purpose}: the received-size read-back failed (exit {code}): "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    return got


def _resync_to(path: str, written: int) -> str:
    """Script text that leaves `path` holding exactly `written` bytes: an
    empty target is removed outright (the next `cat >` recreates it), a
    non-empty one is rewritten from its own confirmed prefix."""
    if written == 0:
        return f"rm -f {shlex.quote(path)} && "
    scratch = f"{path}.resync"
    return (
        f"head -c {written} {shlex.quote(path)} > {shlex.quote(scratch)} "
        f"&& cat {shlex.quote(scratch)} > {shlex.quote(path)} "
        f"&& rm -f {shlex.quote(scratch)} && "
    )


def source_unpack_script(limits: UnpackLimits) -> str:
    """The source extract's script: a fresh work directory, then the
    archive unpacked within `limits`. The script never removes the
    archive itself -- the removal is the runner's separate step, after
    the extract's verdict is in hand -- so the script's re-run, the retry
    a verdict loss earns, still has the bytes to extract."""
    return (
        f"rm -rf {shlex.quote(WORKDIR)} && "
        f"{unpack_script(SOURCE_ARCHIVE, WORKDIR, '--strip-components=1', limits)}"
    )


def _unpack(run: _Run, limits: UnpackLimits) -> None:
    """The runner holds `limits` again by its own tar (`guest_unpack`).
    The extract is idempotent and retryable: it starts by removing the
    work directory, so a re-sent extract -- a verdict loss the runner
    retries -- rebuilds from a fresh tree instead of layering onto a
    partially extracted one, and it never removes its own input, so a
    re-send after a fully executed attempt still succeeds. The archive is
    removed by its own step, only once the extract's verdict is in hand:
    a failed extract keeps the bytes for the retry."""
    run.telemetry.span(
        "unpack",
        "tar -xzf",
        lambda: _confirm_unpack(
            _exec(
                run,
                _Exec(
                    "unpack",
                    "source unpack",
                    source_unpack_script(limits),
                    # The three tar passes' scaled clocks over the floor:
                    # a raised unpack cap scales the budget with the
                    # bytes it admits, at the measured rate the pass
                    # clocks assume.
                    budget_s=unpack_exec_s(limits, UNPACK_BUDGET_S),
                    idempotent=True,
                ),
            ),
            limits,
        ),
        after=lambda code: {"exit_status": code},
    )
    _exec(
        run,
        _Exec(
            "unpack",
            "source archive removal",
            f"rm -f {shlex.quote(SOURCE_ARCHIVE)}",
            budget_s=PROBE_BUDGET_S,
            idempotent=True,
        ),
    )


def _confirm_unpack(result: tuple[int | None, str], limits: UnpackLimits) -> int:
    code, text = result
    refused = unpack_refusal(text, limits) if code != 0 else None
    if refused is not None:
        raise BoundaryError(f"source unpack failed (exit {code}): {refused}")
    if code != 0:
        raise BoundaryError(
            f"source unpack failed (exit {code}): {guest_text(text, GUEST_TAIL_CHARS)}"
        )
    return code


def _tool(run: _Run, tool: ToolSpec, found: _Found) -> ToolResult:
    return run.telemetry.span(
        "tool",
        tool.name,
        lambda: _run_if_available(run, tool, found),
        after=_tool_fields,
    )


def _tool_fields(result: ToolResult) -> Fields:
    match result:
        case ToolRan(version=version, exit_code=code):
            return {"result": "ran", "version": version, "exit_status": code}
        case ToolAbsent():
            return {"result": "not run"}
    raise TypeError(f"not a tool result: {result!r}")  # pragma: no cover


def _run_if_available(run: _Run, tool: ToolSpec, found: _Found) -> ToolResult:
    missing = _missing(tool, found)
    if missing:
        return ToolAbsent(tool, missing)
    return _run_tool(run, tool, found.trusted_python)


def _missing(tool: ToolSpec, found: _Found) -> str:
    if tool.needs_python:
        match found.python:
            case TrustedPython():
                return ""
            case ExecFailed(detail=detail):
                return f"no trusted Python interpreter: {detail}"
        return "no trusted Python interpreter was resolved"
    match found.available:
        case ExecFailed(detail=detail):
            return f"not checked: {detail}"
        case available if available.get(tool.binary, False):
            return ""
    return f"`{tool.binary}` not found by the availability probe"


def _run_tool(run: _Run, tool: ToolSpec, python: TrustedPython | None) -> ToolResult:
    version_cmd, run_cmd = (
        (tool.version_cmd, tool.run_cmd)
        if python is None
        else (with_python(tool.version_cmd, python), with_python(tool.run_cmd, python))
    )
    budget = tool.timeout_s + _EXEC_SLACK_S
    stage = f"tool {tool.name}"
    v_code, v_text = _exec(
        run,
        _Exec(
            stage,
            f"{tool.name} version",
            f"cd {WORKDIR} && {version_cmd}",
            budget_s=budget,
            idempotent=True,
        ),
    )
    if v_code != 0:
        return ToolAbsent(
            tool,
            f"version probe exited {v_code}: {guest_text(v_text, GUEST_TAIL_CHARS)}",
        )
    script = f"cd {WORKDIR} && timeout --kill-after=5 {tool.timeout_s} {run_cmd}"
    code, text = _exec(run, _Exec(stage, f"{tool.name} run", script, budget_s=budget))
    return ToolRan(tool, _first_line(v_text), code, text)


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return (guest_text(lines[0], VERSION_CHARS) if lines else "") or "unknown"


def sweep(
    api: SpritesApi,
    ledger: RunnerLedger,
    telemetry: Telemetry | None = None,
    backend: str | None = None,
) -> dict[str, Swept]:
    """Destroy every runner a previous (possibly crashed) review left
    behind -- this backend's runners only.

    Precondition: no review is running against this ledger. It records
    names only, not an owner or a deadline, so a sweep cannot tell a
    crashed review's runner from a live one and would destroy a live
    one. The caller holds `ledger.single_review_lock` for the sweep, as
    for a review; that lock, not this function, keeps the two apart.

    The backend argument is the organization this sweep's API talks to.
    A record annotated with another backend is left exactly as it is --
    a 404 from this organization proves nothing about a runner another
    organization may still host, and clearing it on that 404 is how a
    backend switch leaks billed runners with a clean teardown report.
    An unannotated record predates the second organization, so only the
    default backend's sweep may take its 404 as absence; `backend=None`
    behaves as that default."""
    t = telemetry or _quiet()
    effective = backend or BACKEND_SPRITES1
    results: dict[str, Swept] = {}
    for name, recorded in ledger.backends().items():
        if recorded is not None and recorded != effective:
            results[name] = Swept(
                CleanupStatus.NOT_CREATED, False, f"recorded under {recorded}"
            )
        elif recorded is None and effective != BACKEND_SPRITES1:
            results[name] = Swept(
                CleanupStatus.NOT_CREATED, False, "recorded before backends"
            )
        else:
            results[name] = _sweep_one(api, ledger, name, t)
    return results
