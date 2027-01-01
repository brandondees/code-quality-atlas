# SPDX-License-Identifier: MIT
"""The runner must be destroyed on every path, and nothing may execute
inside it before deny-all egress is set and read back from outside."""

import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import CleanupStatus, PrEvent, RunnerStatus
from atlas_reviewer.fakes import _UPLOAD_RE, ExecRule, FakeSprites, MemoryLedger
from atlas_reviewer.interpreter import PYTHON_TAG
from atlas_reviewer.ports import (
    WAKEFULNESS_LEASE,
    BoundaryError,
    NotFoundError,
    RateLimitedError,
    RefusedError,
    ResponseTooLargeError,
    StreamTimeoutError,
    TransportTimeoutError,
)
from atlas_reviewer.redact import Redactor
from atlas_reviewer.runner import (
    CLEANUP_BUDGET_S,
    CONTROL_RETRIES,
    CONTROL_RETRY_MAX_S,
    CREATE_BACKOFF,
    DEFAULT_CREATE_RETRIES,
    DELETE_SETTLE_RECHECK_CAP,
    DENY_ALL,
    DETACHED_LONG_POLL_GAP_S,
    DETACHED_LONG_POLL_MARGIN_S,
    DETACHED_LONG_POLL_MIN_WAIT_S,
    DETACHED_LONG_POLL_TAG,
    DETACHED_LONG_POLL_WAIT_S,
    DETACHED_NOT_STARTED_TAG,
    DETACHED_POLL_BUDGET_S,
    DETACHED_POLL_TAG,
    DETACHED_RC_TAG,
    DETACHED_RELAUNCH_MAX,
    DETACHED_WAIT_TAG,
    EGRESS_SETTLE_ATTEMPTS,
    EGRESS_SETTLE_S,
    FIRST_FRAME_BUDGET_S,
    HOLD_SOCKET_TAG,
    PROBE_BUDGET_S,
    PROBE_TAG,
    RETRY_AFTER_CAP_S,
    SOURCE_ARCHIVE,
    START_MARKER,
    STDIN_CHECK_BYTES,
    STDIN_SEND_MIN_BYTES_S,
    TRIVIAL_TOOL,
    UPLOAD_BUDGET_S,
    UPLOAD_CHECK_BYTES,
    UPLOAD_CHUNK_BYTES,
    UPLOAD_CHUNK_RETRIES,
    UPLOAD_WRITE_RETRIES,
    VERDICT_BACKOFF,
    VERDICT_RETRIES,
    CreateRefusedError,
    Deadline,
    RunnerJob,
    Swept,
    ToolAbsent,
    ToolRan,
    ToolSpec,
    _Attempt,
    _Create,
    _Destroyer,
    _detached_result,
    _Exec,
    _ExecHold,
    _long_poll_wait_s,
    _pattern_bytes,
    _Run,
    _sweep_one,
    decode_exec_output,
    egress_script,
    egress_verdict,
    event_runner_name,
    exec_argv,
    frames_seen,
    guest_text,
    parse_exit,
    parse_paths,
    parse_probe,
    prepare_sprite,
    probe_concurrently,
    probe_runner,
    probe_script,
    run_disposable,
    run_joined,
    run_session,
    runner_name,
    strip_start,
    sweep,
)
from atlas_reviewer.source_archive import DEFAULT_ARCHIVE_BYTES, UnpackLimits
from atlas_reviewer.sprite_hold import (
    HOLD_BUDGET_S,
    HOLD_REFRESH_GRACE_S,
    HOLD_SCRIPT_TAG,
    REFRESH_S,
)
from atlas_reviewer.sprites2 import Sprites2Client
from atlas_reviewer.sprites_api import SpritesClient
from atlas_reviewer.telemetry import ERROR, Telemetry

from .helpers import (
    SOURCE_TARBALL,
    CallbackRule,
    FakeClock,
    fake_token,
    hold_call,
    source_tarball,
)

NAME = "cqa-rev-20261106-230000-abc123"
TOOLS = (
    ToolSpec("ruff", "ruff", "ruff --version", "ruff check ."),
    ToolSpec("shellcheck", "shellcheck", "shellcheck --version", "shellcheck x.sh"),
)
OK_RULES = (
    ExecRule("tar -xzf", "", 0),
    ExecRule("ruff --version", "ruff 0.17.3", 0),
    ExecRule("ruff check", "a.py:1:1: F401 unused import", 1),
)
# Only bounds a wait for an event another thread sets; no assertion
# depends on how long anything took.
_SYNC_WAIT_S = 10.0


def _no_secrets(text):
    return text


def run(api, ledger=None, clock=None, deadline_s=60.0, tools=TOOLS, **kwargs):
    return run_disposable(
        api,
        ledger if ledger is not None else MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, tools),
        name=NAME,
        deadline_s=deadline_s,
        clock=clock or FakeClock(),
        **kwargs,
    )


def ops(api):
    return [c[0] for c in api.calls]


def chunked_only(api):
    """A fake whose guests have no fs/write endpoint -- the 404 an API
    without the write route answers -- so the upload rides the chunked
    exec-stdin fallback, the path the chunk-behavior pins were written
    against."""
    api.fail_on["write_file"] = NotFoundError(
        f"Sprites HTTP 404 for PUT https://api.sprites.dev/v1/sprites/{NAME}/fs/write"
    )
    return api


def _run_for_tests(api, name, clock, deadline_s=60.0):
    """A bare `_Run` for the unit tests that need one: the ledger and the
    destroyer wired as a real run's would be, nothing recorded."""
    ledger = MemoryLedger()
    telemetry = Telemetry(clock)
    return _Run(
        api=api,
        attempt=_Attempt(name),
        deadline=Deadline(clock, deadline_s),
        telemetry=telemetry,
        ledger=ledger,
        destroyer=_Destroyer(api, ledger, name, telemetry, _Create(), clock),
    )


def test_success_runs_tools_and_destroys_verified():
    api, ledger = FakeSprites(rules=OK_RULES), MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.COMPLETED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    assert ledger.pending() == ()
    ruff, shellcheck = outcome.results
    assert ruff == ToolRan(TOOLS[0], "ruff 0.17.3", 1, "a.py:1:1: F401 unused import")
    assert isinstance(shellcheck, ToolAbsent)


def test_deny_all_is_set_and_read_back_before_any_exec():
    api = FakeSprites(rules=OK_RULES)
    run(api)
    sequence = ops(api)
    first_exec = sequence.index("exec")
    assert sequence[:3] == ["create", "set_network_policy", "get_network_policy"]
    assert sequence.index("set_memory_limit") < first_exec
    assert sequence[-2:] == ["delete", "exists"]


@pytest.mark.parametrize(
    "read_back",
    [
        {"rules": [{"include": "defaults"}]},
        {"rules": [None]},
        {"rules": [["action", "deny"]]},
        {"rules": "deny"},
        {},
        {
            "rules": [
                {"action": "deny", "domain": "*"},
                {"action": "allow", "domain": "example.com"},
            ]
        },
        {
            "rules": [
                {"action": "allow", "domain": "example.com"},
                {"action": "deny", "domain": "*"},
            ]
        },
        {"rules": [{"action": "deny", "domain": "*", "except": ["example.com"]}]},
        {
            "rules": [
                {"action": "deny", "domain": "*"},
                {"action": "deny", "domain": "*"},
            ]
        },
    ],
)
def test_policy_read_back_that_is_not_deny_all_blocks_execution(read_back):
    """Exact match: deny-all plus anything else, even a duplicate, is not
    the policy that was set."""
    api = FakeSprites(rules=OK_RULES, policy_read_back=read_back)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "not deny-all" in outcome.report.note
    assert "exec" not in ops(api)
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_exec_failure_still_destroys():
    api = FakeSprites(rules=OK_RULES, fail_on={"exec": BoundaryError("exec 500")})
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


def _sprites_500(method: str, url: str) -> BoundaryError:
    """A 500 the live adapter raises, with the evidence `_mark` leaves on
    it: the endpoint, the status, the request id."""
    exc = BoundaryError(f"Sprites HTTP 500 for {method} {url}; request id 01ABC")
    exc.endpoint = f"{method} {url}"
    exc.http_status = 500
    exc.request_id = "01ABC"
    return exc


def test_an_exec_failure_event_names_the_request_it_failed():
    """A Sprites 500 on an exec kills the lens today (the Dec 2 incident);
    whatever the retry policy decides later, the failure event carries
    the endpoint, status, request id and latency the incident is
    reconstructed from."""
    exec_url = f"https://api.sprites.dev/v1/sprites/{NAME}/exec"

    class _Failing(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            self._record("exec", name, argv[-1])
            raise _sprites_500("POST", exec_url)

    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        _Failing(rules=OK_RULES),
        MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, TOOLS),
        name=NAME,
        deadline_s=60.0,
        clock=FakeClock(),
        telemetry=telemetry,
    )
    assert outcome.report.status is RunnerStatus.FAILED
    failures = [
        e for e in telemetry.events if e.phase == "exec" and e.status == "error"
    ]
    assert failures
    assert failures[0].fields["endpoint"] == f"POST {exec_url}"
    assert failures[0].fields["http_status"] == 500
    assert failures[0].fields["request_id"] == "01ABC"
    assert failures[0].duration_s >= 0.0


def test_a_policy_retry_event_carries_the_requests_evidence(monkeypatch):
    """The retried event names the attempt of the schedule it was on and
    the request it retried, beside the existing wait."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(
        "set_network_policy",
        _sprites_500("POST", "https://api.sprites.dev/v1/sprites/x/policy/network"),
        1,
    )(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api,
        MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, TOOLS),
        name=NAME,
        deadline_s=60.0,
        clock=FakeClock(),
        telemetry=telemetry,
    )
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    retried = [e for e in telemetry.events if e.step == "retried"]
    assert len(retried) == 1
    assert retried[0].fields["attempt"] == 1
    assert retried[0].fields["http_status"] == 500
    assert retried[0].fields["request_id"] == "01ABC"
    assert retried[0].fields["endpoint"].endswith("/policy/network")


# A create that lost its answer is modeled by what the client can know: a
# success status the server sent before the body stalled (the Sprite is
# this run's own -- a held name is refused with a 4xx, which completes
# rather than stalling), a first-byte stall (the server said nothing), a
# 5xx or a dead connection (nothing says the server acted), and a 404 (a
# definitive no-act answer).


def _acting_create(failure, times):
    """A fake whose first `times` creates make the Sprite and then raise
    `failure` -- the server acted, the client never learned it."""

    class _Acting(FakeSprites):
        left = times

        def create(self, name):
            if _Acting.left > 0:
                _Acting.left -= 1
                FakeSprites.create(self, name)
                raise failure
            FakeSprites.create(self, name)

    return _Acting


def _silent_create(failure, times):
    class _Silent(FakeSprites):
        left = times

        def create(self, name):
            if _Silent.left > 0:
                _Silent.left -= 1
                self._record("create", name)
                raise failure
            FakeSprites.create(self, name)

    return _Silent


_SUCCESS_STALL = StreamTimeoutError(
    "create: response incomplete after 0 byte(s) within 30s",
    b"",
    first_byte=False,
    response_status=201,
)
_SILENT_STALL = StreamTimeoutError(
    "create: no response byte within 30s", b"", first_byte=True
)
_REFUSED_STALL = StreamTimeoutError(
    "create: response incomplete after 0 byte(s) within 30s",
    b"",
    first_byte=False,
    response_status=409,
)
_503 = BoundaryError("Sprites HTTP 503 for POST https://api.sprites.dev/v1/sprites")
_DEAD = BoundaryError(
    "POST https://api.sprites.dev/v1/sprites failed: "
    "[Errno 104] Connection reset by peer"
)
_NOT_FOUND = NotFoundError("Sprites 404 for POST https://api.sprites.dev/v1/sprites")


def test_a_create_the_server_answered_then_stalled_is_deleted_before_the_retry(
    monkeypatch,
):
    """A create whose success status arrived and whose body then stalled
    made the Sprite -- the 2026-12-01 probe's `cqa-rev-*` leak -- and the
    status is this run's own answer, so the name is deleted and verified
    absent before the create is retried."""
    slept: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)
    api = _acting_create(_SUCCESS_STALL, 1)(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api)[:4] == ["create", "delete", "exists", "create"]
    assert api.live_names() == ()
    assert ledger.pending() == ()
    assert len(slept) == 1


def test_a_success_stall_that_never_settles_gives_up_with_nothing_left(monkeypatch):
    """Every success-stall retry cleans the name first, so exhausting the
    schedule leaves no Sprite and a verified-empty ledger; the give-up
    note is the create's own error."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _acting_create(_SUCCESS_STALL, 10**9)(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "create" in outcome.report.note
    sequence = ops(api)
    assert sequence.count("create") == 1 + CONTROL_RETRIES
    for index, op in enumerate(sequence):
        if op == "create" and index + 3 <= len(sequence):
            assert sequence[index + 1 : index + 3] == ["delete", "exists"]
    assert api.live_names() == ()
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ledger.pending() == ()


@pytest.mark.parametrize(
    "create_failure",
    [
        _acting_create(_503, 10**9),
        _silent_create(_503, 10**9),
        _acting_create(_SILENT_STALL, 10**9),
        _acting_create(_DEAD, 10**9),
    ],
    ids=[
        "5xx-after-acting",
        "5xx-without-acting",
        "first-byte-stall",
        "dead-connection",
    ],
)
def test_a_verdict_loss_without_a_success_answer_stays_unknown_for_the_sweep(
    create_failure,
):
    """A 5xx, a server that never sent a byte, or a dead connection does
    not say the server acted on this create -- and the name may be a
    sibling review's -- so nothing is deleted, no retry starts, and the
    ledger entry stands for `sweep --force-live`."""
    api = create_failure(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api) == ["create"]
    assert "delete" not in ops(api)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


@pytest.mark.parametrize(
    "create_failure",
    [_silent_create(_503, 10**9), _silent_create(_REFUSED_STALL, 10**9)],
    ids=["5xx", "stalled-refusal"],
)
def test_a_sibling_holding_the_name_survives_this_runs_verdict_loss(create_failure):
    """A sibling review's live Sprite holds the shared name when this
    create loses its answer. Nothing in a 5xx or in a stalled refusal says
    this create made anything, so nothing is deleted and the sibling
    survives; the outcome stays unknown for the sweep."""
    api = create_failure(rules=OK_RULES)
    FakeSprites.create(api, NAME)
    api.calls.clear()
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api) == ["create"]
    assert api.live_names() == (NAME,)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_a_create_404_is_a_definitive_refusal():
    """A 404 answer to the create is the server's definitive no-act: the
    create fails at once as refused, with no delete and no retry."""
    api = _silent_create(_NOT_FOUND, 10**9)(rules=OK_RULES)
    ledger = MemoryLedger()
    with pytest.raises(CreateRefusedError, match="refused to create runner"):
        run(api, ledger)
    assert ops(api) == ["create"]
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_a_delete_that_leaves_the_name_stops_the_retry():
    """The cleanup's existence check is what makes `cleaned` honest: a
    delete that reports success but leaves the name present is not a
    cleanup, so the outcome stays unknown, no retry starts, and the ledger
    entry stands for the sweep."""
    api = _acting_create(_SUCCESS_STALL, 10**9)(
        rules=OK_RULES, delete_takes_effect=False
    )
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api) == ["create", "delete", "exists"]
    assert api.live_names() == (NAME,)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_a_sprite_landing_after_the_cleanup_is_not_deleted_at_the_final_destroy(
    monkeypatch,
):
    """After a `cleaned` outcome the final destroy verifies only: the
    stalled create had already completed server-side when the cleanup
    deleted it, so a name present at the end did not come from this run --
    a sibling review's landing between the cleanup and the give-up is the
    sweep's call, not this run's delete."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _acting_create(_SUCCESS_STALL, 10**9)(rules=OK_RULES)
    ledger = MemoryLedger()
    checked = api.exists
    checks = {"n": 0}

    def sibling_lands_before_the_final_check(name):
        checks["n"] += 1
        # One existence check per cleanup, then the final destroy's own:
        # the last one is where the sibling's Sprite has appeared.
        if checks["n"] == 1 + CONTROL_RETRIES + 1:
            FakeSprites.create(api, NAME)
        return checked(name)

    api.exists = sibling_lands_before_the_final_check
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("delete") == 1 + CONTROL_RETRIES
    assert api.live_names() == (NAME,)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_a_create_whose_cleanup_fails_stays_in_the_ledger_for_a_sweep():
    """When the delete or its verification itself fails, the name cannot
    be known absent, so no retry starts over it and the ledger entry
    stands for `sweep --force-live`. The delete itself is sent on the whole
    verdict schedule first (#1457)."""
    api = _acting_create(_SUCCESS_STALL, 10**9)(rules=OK_RULES)

    def failing_delete(name):
        api._record("delete", name)
        raise BoundaryError("Sprites HTTP 503 for DELETE")

    api.delete = failing_delete
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api) == ["create", *["delete"] * (1 + VERDICT_RETRIES)]
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_a_stall_retry_that_runs_out_of_deadline_starts_no_second_create(monkeypatch):
    """The cleanup runs before the wait, so a deadline that expires during
    a stall wait finds a name already deleted and verified absent."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(60))
    api = _acting_create(_SUCCESS_STALL, 1)(rules=OK_RULES)
    outcome = run(api, MemoryLedger(), clock=clock, deadline_s=30.0)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert ops(api).count("create") == 1
    assert api.live_names() == ()
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def _owned_run(monkeypatch, nonces):
    """A run with owned names on a pinned nonce source, sleeps patched
    out: the harness the per-attempt-nonce tests share."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    source = iter(nonces)
    monkeypatch.setattr("atlas_reviewer.runner._next_nonce", lambda: next(source))


def test_an_owned_create_whose_verdict_is_lost_is_deleted_and_rotated(monkeypatch):
    """The per-attempt nonce makes the name this run's own: a create that
    lost its verdict -- a 5xx -- is deleted, verified absent, and retried
    under a fresh name no earlier outcome and no sibling review is
    entangled with."""
    _owned_run(monkeypatch, ["aaaa", "bbbb"])

    class LostOnce(FakeSprites):
        left = 1

        def create(self, name):
            if LostOnce.left > 0:
                LostOnce.left -= 1
                self._record("create", name)
                raise BoundaryError(
                    "Sprites HTTP 502 for POST https://api.sprites.dev/v1/sprites"
                )
            return FakeSprites.create(self, name)

    api = LostOnce(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger, unique_names=True)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert [c[1] for c in api.calls if c[0] == "create"] == [
        f"{NAME}-aaaa",
        f"{NAME}-bbbb",
    ]
    assert ops(api)[:4] == ["create", "delete", "exists", "create"]
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_an_owned_refused_create_never_touches_a_sprite(monkeypatch):
    """A 4xx refusal is definitive in both directions, owned name or not:
    one attempt, no delete, no rotation -- the nonce collision case is
    still the loser keeping its hands off the winner's Sprite."""
    _owned_run(monkeypatch, ["aaaa"])

    class Refused(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RefusedError("Sprites HTTP 409 for POST")

    api = Refused(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run(api, MemoryLedger(), unique_names=True)
    assert ops(api) == ["create"]
    assert api.live_names() == ()


def test_an_owned_create_that_never_settles_gives_up_with_a_fresh_name_each_time(
    monkeypatch,
):
    """Exhausting the verdict schedule on an owned name leaves nothing:
    every attempt's name was deleted and verified absent before the next,
    every attempt's name was fresh, and the give-up is on the record."""
    _owned_run(monkeypatch, [f"{n:04x}" for n in range(100)])
    api = _silent_create(_503, 10**9)(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger, unique_names=True)
    assert outcome.report.status is RunnerStatus.FAILED
    created = [c[1] for c in api.calls if c[0] == "create"]
    assert len(created) == 1 + VERDICT_RETRIES
    assert len(set(created)) == len(created)
    sequence = ops(api)
    for index, op in enumerate(sequence):
        if op == "create" and index + 3 <= len(sequence):
            assert sequence[index + 1 : index + 3] == ["delete", "exists"]
    assert api.live_names() == ()
    assert ledger.pending() == ()
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def _unretryable_500() -> BoundaryError:
    """A 5xx whose body the server used to say `retryable: false` -- the
    adapter's read of the MessageError field, attached to the error."""
    exc = _exec_500()
    exc.retryable = False
    return exc


def test_an_error_body_saying_not_retryable_stops_the_retries(monkeypatch):
    """The error body's own `retryable: false` is final whatever the
    status: a 503 that says so is answered, not retried -- the server's
    word beats the schedule's."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky("exec", _unretryable_500(), 10**9)(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("exec") == 1


def test_an_error_body_saying_not_retryable_stops_the_policy_retries(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky("set_network_policy", _unretryable_500(), 10**9)(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("set_network_policy") == 1


def test_a_rate_limited_create_saying_not_retryable_gives_up_at_once(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class Told(FakeSprites):
        def create(self, name):
            exc = RateLimitedError("Sprites HTTP 429 for PUT")
            exc.retryable = False
            self._record("create", name)
            raise exc

    api = Told(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run(api, MemoryLedger())
    assert ops(api) == ["create"]


def test_an_error_body_saying_not_retryable_stops_the_write_retries(monkeypatch):
    """The write path's verdict-loss branch honors the body's own verdict
    the way `_retry_losses` does: one write attempt, no rewrite."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class FinalWrite(FakeSprites):
        def write_file(self, name, path, data, timeout_s=None):
            exc = BoundaryError(
                f"Sprites HTTP 503 for PUT https://api.sprites.dev/v1/sprites/"
                f"{name}/fs/write"
            )
            exc.retryable = False
            self._record("write_file", name, path)
            raise exc

    api = FinalWrite(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert len([c for c in api.calls if c[0] == "write_file"]) == 1
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_a_create_body_saying_not_retryable_stops_the_owned_recovery(monkeypatch):
    """An owned run's recovery honors the body's own verdict too: a 503
    that says the request will never succeed is answered, not deleted and
    retried -- the name stays with the sweep."""
    _owned_run(monkeypatch, ["aaaa"])

    class Final(FakeSprites):
        def create(self, name):
            exc = BoundaryError(
                "Sprites HTTP 503 for POST https://api.sprites.dev/v1/sprites"
            )
            exc.retryable = False
            self._record("create", name)
            raise exc

    api = Final(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger, unique_names=True)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api) == ["create"]
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (f"{NAME}-aaaa",)


def test_an_error_body_saying_not_retryable_stops_the_chunk_retries(monkeypatch):
    """The chunk fallback's transport retry honors the body's own verdict:
    one chunk send, no re-append, the upload failed with the shape
    named."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class FinalChunk(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "cat >" in argv[-1] or "cat >>" in argv[-1]:
                exc = _exec_500()
                exc.retryable = False
                self._record("exec", name, argv[-1])
                raise exc
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = chunked_only(FinalChunk(rules=OK_RULES))
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    chunk_execs = [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert len(chunk_execs) == 1


# The policy calls of `_provision` retry the same verdict losses the
# create does (#934), on the same short schedule, and stay fail-closed
# whatever the retries saw: no exec runs unless the read-back is deny-all.


def _flaky(method_name, failure, times):
    """A FakeSprites whose first `times` calls of `method_name` raise
    `failure`, with the rest running the fake's own answer."""
    original = getattr(FakeSprites, method_name)

    class _Flaky(FakeSprites):
        left = times

        def _flaky_call(self, *args, _original=original, _name=method_name):
            if _Flaky.left > 0:
                _Flaky.left -= 1
                self._record(_name, *args)
                raise failure
            return _original(self, *args)

    setattr(_Flaky, method_name, _Flaky._flaky_call)
    return _Flaky


@pytest.mark.parametrize("stage", ["set_network_policy", "get_network_policy"])
def test_a_verdict_loss_on_a_policy_call_is_retried_and_the_run_completes(
    monkeypatch, stage
):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(stage, BoundaryError("Sprites HTTP 503 for POST"), 1)(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count(stage) == 2
    assert api.live_names() == ()
    # fail-closed held: every exec ran under deny-all
    assert all(api.policy_deny_at_exec)


def test_a_policy_call_that_never_answers_fails_closed(monkeypatch):
    """Exhausting the schedule still refuses to run the lens: the flip or
    its read-back never confirmed, so the run fails with no exec at all,
    and the runner is destroyed."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(
        "set_network_policy", StreamTimeoutError("no response within 30s"), 10**9
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "exec" not in ops(api)
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ops(api).count("set_network_policy") == 1 + VERDICT_RETRIES
    assert ops(api).count("get_network_policy") == 0


def test_a_read_back_that_stays_refused_fails_closed(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(
        "get_network_policy", BoundaryError("Sprites HTTP 503 for GET"), 10**9
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "exec" not in ops(api)
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ops(api).count("get_network_policy") == 1 + VERDICT_RETRIES


def test_a_read_back_404_is_a_definitive_answer_not_a_retry():
    """A 404 on a policy call is the server's definitive answer too -- the
    create path's rule, applied to its siblings: no retry, the run fails."""
    api = _flaky("get_network_policy", NotFoundError("Sprites 404 for GET"), 10**9)(
        rules=OK_RULES
    )
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("get_network_policy") == 1
    assert "exec" not in ops(api)


def test_a_read_back_that_is_not_deny_all_is_not_retried():
    """A read-back that answered with the wrong content is a verdict, not
    a lost one: the schedule does not retry what the control plane said."""
    api = FakeSprites(
        rules=OK_RULES, policy_read_back={"rules": [{"include": "defaults"}]}
    )
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("get_network_policy") == 1
    assert "exec" not in ops(api)


def test_a_rate_limited_policy_call_is_retried_on_the_short_schedule(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)
    api = _flaky(
        "set_network_policy",
        RateLimitedError("Sprites HTTP 429 for POST", retry_after=0.0),
        1,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count("set_network_policy") == 2
    assert len(slept) == 1 and slept[0] <= CONTROL_RETRY_MAX_S


def test_a_policy_retry_that_runs_out_of_deadline_starts_no_second_call(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(60))
    api = _flaky(
        "set_network_policy", StreamTimeoutError("no response within 30s"), 10**9
    )(rules=OK_RULES)
    outcome = run(api, clock=clock, deadline_s=30.0)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert ops(api).count("set_network_policy") == 1
    assert "exec" not in ops(api)
    assert api.live_names() == ()


def test_a_policy_refusal_is_attempted_exactly_once():
    """A 4xx refusal from a policy call is final: one attempt, no retry;
    the run fails and the runner is destroyed. Killing the mutant that
    drops the definitive branch, which would spend the schedule's waits
    replaying a refusal."""
    api = _flaky(
        "set_network_policy", RefusedError("Sprites HTTP 403 for POST"), 10**9
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("set_network_policy") == 1
    assert "exec" not in ops(api)


def test_a_policy_answer_that_is_not_a_verdict_loss_is_never_retried():
    """An oversized response is an answer, not a lost one: the schedule
    does not spend its waits replaying it."""
    api = _flaky(
        "get_network_policy",
        ResponseTooLargeError(
            "response from https://api.sprites.dev exceeded 100 bytes"
        ),
        10**9,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("get_network_policy") == 1
    assert "exec" not in ops(api)


def test_a_stalled_refusal_is_attempted_exactly_once(monkeypatch):
    """A stall whose status line already refused the request delivered its
    verdict in that status -- only the body was lost -- so the schedule
    does not spend its waits replaying a 403."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(
        "set_network_policy",
        StreamTimeoutError(
            "set deny-all: response incomplete after 0 byte(s) within 30s",
            b"",
            first_byte=False,
            response_status=403,
        ),
        10**9,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("set_network_policy") == 1
    assert "exec" not in ops(api)


def test_a_stalled_rate_limit_is_still_retried(monkeypatch):
    """A 429 is the one 4xx whose answer asks for a retry: its Retry-After
    rides in the headers the stall did deliver, and the status is the rate
    refusal the schedule exists to wait out."""
    slept: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)
    api = _flaky(
        "set_network_policy",
        StreamTimeoutError(
            "set deny-all: response incomplete after 0 byte(s) within 30s",
            b"",
            first_byte=False,
            response_status=429,
        ),
        1,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count("set_network_policy") == 2
    assert len(slept) == 1


def test_a_memory_limit_loss_is_retried_like_the_other_policy_calls(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky("set_memory_limit", BoundaryError("Sprites HTTP 503 for POST"), 1)(
        rules=OK_RULES
    )
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count("set_memory_limit") == 2


# The idempotent execs -- the availability probe, the interpreter
# resolution, the egress check, the stdin round-trip, the framing check
# and the tool version checks -- retry a verdict loss on the same
# control schedule the policy calls use; a non-idempotent exec (a tool
# run, a setup command, an unpack, an upload chunk) is attempted once.


def _exec_500() -> BoundaryError:
    return _sprites_500("POST", f"https://api.sprites.dev/v1/sprites/{NAME}/exec")


def _exec_count(tools=TOOLS):
    """The execs one clean run of `tools` makes, so a retry test asserts
    the delta rather than a count that drifts with the job."""
    api = FakeSprites(rules=OK_RULES)
    run(api, tools=tools)
    return ops(api).count("exec")


def test_a_verdict_loss_on_an_idempotent_exec_is_retried_and_the_run_completes(
    monkeypatch,
):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky("exec", _exec_500(), 1)(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=60.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count("exec") == _exec_count() + 1
    assert api.live_names() == ()
    retried = [e for e in telemetry.events if e.step == "retried"]
    assert len(retried) == 1
    assert retried[0].phase == "exec"
    assert retried[0].fields["attempt"] == 1
    assert retried[0].fields["http_status"] == 500
    assert retried[0].fields["request_id"] == "01ABC"
    assert retried[0].fields["endpoint"].endswith("/exec")


def test_an_idempotent_exec_that_never_answers_fails_the_run(monkeypatch):
    """Exhausting the schedule fails the run closed: the probe never
    answered, so nothing past it runs, and the runner is destroyed."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky("exec", _exec_500(), 10**9)(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("exec") == VERDICT_RETRIES + 1
    assert api.live_names() == ()


def test_a_refusal_on_an_idempotent_exec_is_attempted_exactly_once():
    """A 4xx refusal is an answer: one attempt, no retry."""
    api = _flaky(
        "exec", RefusedError("Sprites HTTP 403 for POST https://api.sprites.dev"), 10**9
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("exec") == 1


def test_an_exec_answer_that_is_not_a_verdict_loss_is_never_retried():
    flaky = _flaky(
        "exec",
        ResponseTooLargeError("response from https://api.sprites.dev exceeded 100 bytes"),
        10**9,
    )  # fmt: skip
    api = flaky(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("exec") == 1


def test_an_exec_retry_that_runs_out_of_deadline_starts_no_second_exec(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(60))
    api = _flaky("exec", _exec_500(), 10**9)(rules=OK_RULES)
    outcome = run(api, clock=clock, deadline_s=30.0)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert ops(api).count("exec") == 1
    assert api.live_names() == ()


def test_a_rate_limited_exec_is_retried_on_the_short_schedule(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)
    api = _flaky(
        "exec",
        RateLimitedError("Sprites HTTP 429 for POST", retry_after=0.0),
        1,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count("exec") == _exec_count() + 1
    assert len(slept) == 1 and slept[0] <= CONTROL_RETRY_MAX_S


def test_an_exec_429s_retry_after_is_honored_over_the_schedule(monkeypatch):
    """A 429 whose Retry-After asks for more than the schedule's first wait
    is waited out for the asked-for seconds (clamped only at the response
    cap) times the upward jitter -- the honored value, not the schedule's,
    is what the retry sleeps. The jitter is pinned to the top of its range,
    so a wait that lost the multiplier sleeps 30s and fails here."""
    slept: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)
    monkeypatch.setattr("atlas_reviewer.retry.random.uniform", lambda low, high: high)
    api = _flaky(
        "exec",
        RateLimitedError("Sprites HTTP 429 for POST", retry_after=30.0),
        1,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert ops(api).count("exec") == _exec_count() + 1
    assert len(slept) == 1
    # The honored Retry-After is jittered upward, never earlier than the
    # header says: the asked-for 30s, and here the whole tenth more.
    assert slept[0] == pytest.approx(33.0)


def test_a_stalled_refusal_on_an_exec_is_attempted_exactly_once(monkeypatch):
    """A stall whose status line already refused the request delivered
    its verdict; the schedule does not replay a 403."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(
        "exec",
        StreamTimeoutError(
            "exec: response incomplete after 0 byte(s) within 30s",
            b"",
            first_byte=False,
            response_status=403,
        ),
        10**9,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("exec") == 1


def test_a_stalled_rate_limit_on_an_exec_is_not_retried(monkeypatch):
    """The exec schedule retries lost requests, not stalled responses:
    even a 429 whose status line arrived is an answer the exec path does
    not replay -- the command may already be running server-side."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = _flaky(
        "exec",
        StreamTimeoutError(
            "exec: response incomplete after 0 byte(s) within 30s",
            b"",
            first_byte=False,
            response_status=429,
        ),
        10**9,
    )(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api).count("exec") == 1


def test_a_non_idempotent_exec_is_never_retried():
    """A session exec the body chose not to mark idempotent -- the
    bridge's write-shaped calls are -- is one attempt: a 5xx on it is a
    failure, not a schedule. Killing the mutant that retries every exec
    would double-run the command."""

    class _SessionFails(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "marker-session-call" in argv[-1]:
                self._record("exec", name, argv[-1])
                raise _exec_500()
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    attempts: list[int] = []

    def body(session):
        attempts.append(1)
        try:
            session.exec("session call", "echo marker-session-call", budget_s=30.0)
        except BoundaryError:
            return "failed"
        return "ran"

    api = _SessionFails(rules=OK_RULES)
    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=60.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.COMPLETED
    session_calls = [
        c for c in api.calls if c[0] == "exec" and "marker-session-call" in c[2]
    ]
    assert len(session_calls) == 1
    assert attempts == [1]


def test_a_losing_create_cannot_delete_the_winners_sprite():
    """Two reviews of one commit share a runner name. The loser's create
    is refused; it deletes nothing, leaves no ledger entry, and stops."""
    api = FakeSprites(rules=OK_RULES)
    loser_ledger = MemoryLedger()

    def winner(session):
        with pytest.raises(
            CreateRefusedError, match=f"refused to create runner {NAME}"
        ):
            run(api, loser_ledger)
        assert api.live_names() == (NAME,)
        assert "delete" not in ops(api)
        return "the winner outlived the loser"

    report = run_session(
        api, MemoryLedger(), winner, name=NAME, deadline_s=60.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert ops(api).count("create") == 2
    assert ops(api).count("delete") == 1
    assert loser_ledger.pending() == ()


_STOP_MID_DELETE = """\
import os, signal
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.fakes import FakeSprites, MemoryLedger
from atlas_reviewer.runner import run_session
from atlas_reviewer.stops import install_interrupts, raise_if_stopped

class StopMidDelete(FakeSprites):
    def delete(self, name):
        os.kill(os.getpid(), signal.SIGTERM)
        super().delete(name)

install_interrupts()
api = StopMidDelete()
report = run_session(api, MemoryLedger(), lambda s: "done", name="cqa-rev-stop-mid-delete",
            deadline_s=60, clock=SystemClock())
print(f"report {report.status.value} {report.note}; live: {api.live_names()}", flush=True)
try:
    raise_if_stopped()
except KeyboardInterrupt:
    print("interrupted", flush=True)
"""


def test_the_first_stop_during_the_final_delete_waits_for_the_delete():
    """The delete finishes and the report comes back; the stop is still
    pending afterwards, so the caller can keep that result and then end
    on the interrupt."""
    proc = subprocess.run(
        [sys.executable, "-c", _STOP_MID_DELETE],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
        capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    assert proc.stdout == "report completed done; live: ()\ninterrupted\n", proc.stderr


_STOP_REFUSED = """\
import os, signal
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.fakes import FakeSprites, MemoryLedger
from atlas_reviewer.ports import RefusedError
from atlas_reviewer.runner import CreateRefusedError, run_session
from atlas_reviewer.stops import install_interrupts, raise_if_stopped

class StopOnClear(MemoryLedger):
    def clear(self, name):
        os.kill(os.getpid(), signal.SIGTERM)
        super().clear(name)

install_interrupts()
api = FakeSprites(fail_on={"create": RefusedError("Sprites HTTP 400")})
try:
    run_session(api, StopOnClear(), lambda s: "nope", name="cqa-rev-refused-stop",
                deadline_s=60, clock=SystemClock())
except CreateRefusedError:
    raise_if_stopped()
    raise
"""


def test_a_stop_during_a_refused_creates_destroy_does_not_replace_the_refusal():
    """The final destroy of a refused create still runs, and a stop there
    must leave CreateRefusedError as the exception that exits.
    `raise_if_stopped` afterwards must not turn it into KeyboardInterrupt;
    that is the `sys.exc_info` guard, which drops the stop while the
    refusal is already unwinding."""
    proc = subprocess.run(
        [sys.executable, "-c", _STOP_REFUSED],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
        capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    assert proc.returncode == 1, proc.stderr
    last = proc.stderr.rstrip().splitlines()[-1]
    assert last.startswith("atlas_reviewer.runner.CreateRefusedError:"), proc.stderr
    assert "created and deletes nothing" in last


def test_a_refused_create_stops_with_nothing_to_clean_up():
    api = FakeSprites(fail_on={"create": RefusedError("Sprites HTTP 400")})
    ledger = MemoryLedger()
    with pytest.raises(CreateRefusedError, match="Sprites HTTP 400"):
        run(api, ledger)
    assert ops(api) == ["create"]
    assert ledger.pending() == ()


def test_a_rate_limited_create_is_retried_and_then_runs(monkeypatch):
    """Sprites HTTP 429 on #636 happened before a Sprite existed. A later
    create of the same name succeeded, so a 429 is waited out."""
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Once(FakeSprites):
        def create(self, name):
            with self._lock:
                first = not any(call[0] == "create" for call in self.calls)
            if first:
                self._record("create", name)
                raise RateLimitedError("Sprites HTTP 429 for PUT")
            super().create(name)

    api = Once(rules=OK_RULES)
    report = run(api, MemoryLedger()).report
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert ops(api)[:2] == ["create", "create"]
    assert len(slept) == 1 and 1.0 <= slept[0] <= 2.0


def test_a_create_that_stays_rate_limited_gives_up_after_its_waits(monkeypatch):
    """The default schedule waits six times, doubling from 2s capped at
    60s -- about two minutes, not the 7s the three waits of #636's day
    spent before giving up (#690)."""
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Always(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT")

    api = Always(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run(api, MemoryLedger())
    assert ops(api) == ["create"] * (DEFAULT_CREATE_RETRIES + 1)
    assert len(slept) == DEFAULT_CREATE_RETRIES
    assert slept[0] <= 2.0 and 30.0 <= slept[-1] <= 60.0


def test_a_retry_after_the_server_names_is_honored_over_the_schedule(monkeypatch):
    """A 429 carrying Retry-After is waited at least that long, whatever
    the schedule's own wait would have been."""
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Told(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT", retry_after=45.0)

    api = Told(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run(api, MemoryLedger())
    assert len(slept) == DEFAULT_CREATE_RETRIES
    assert all(wait >= 45.0 for wait in slept)


def test_a_retry_after_is_capped_so_one_value_cannot_park_the_deadline(monkeypatch):
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Told(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT", retry_after=10_000.0)

    api = Told(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run_disposable(
            api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS),
            name=NAME, deadline_s=600.0, clock=FakeClock(),
        )  # fmt: skip
    # The honored Retry-After is capped, then jittered upward -- never
    # earlier than the header says, at most a tenth past the cap.
    assert len(slept) == DEFAULT_CREATE_RETRIES
    assert all(RETRY_AFTER_CAP_S <= wait <= RETRY_AFTER_CAP_S * 1.1 for wait in slept)


def test_a_retry_after_past_the_deadline_starts_no_create(monkeypatch):
    """A Retry-After longer than the runner has left is truncated to what
    is left, and the deadline check ends the run before another create.
    The 429 the run died waiting out made nothing, so the cleanup is
    `NOT_CREATED` and no ledger entry is left for a sweep."""
    clock = FakeClock()
    slept = []
    monkeypatch.setattr(
        "atlas_reviewer.runner._sleep",
        lambda seconds: (slept.append(seconds), clock.advance(seconds)),
    )
    ledger = MemoryLedger()

    class Told(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT", retry_after=90.0)

    api = Told(rules=OK_RULES)
    outcome = run_disposable(
        api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS),
        name=NAME, deadline_s=60.0, clock=clock,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.report.cleanup is CleanupStatus.NOT_CREATED
    assert ledger.pending() == ()
    assert ops(api) == ["create"]
    assert slept == [60.0]


def test_the_default_schedule_is_the_six_doubling_waits(monkeypatch):
    """Literal pins for the values #690 asked to lengthen: the default
    retry count, the Retry-After cap, and the exact waits the schedule
    produces -- none of them free to drift with the tests."""
    monkeypatch.setattr("atlas_reviewer.retry.random.uniform", lambda low, high: 1.0)
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Always(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT")

    api = Always(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run_disposable(
            api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS),
            name=NAME, deadline_s=600.0, clock=FakeClock(),
        )  # fmt: skip
    assert DEFAULT_CREATE_RETRIES == 6
    assert RETRY_AFTER_CAP_S == 120.0
    schedule = replace(CREATE_BACKOFF, retries=DEFAULT_CREATE_RETRIES)
    assert schedule.waits() == (2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
    assert slept == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0]


def test_the_verdict_schedule_spends_at_most_forty_five_seconds():
    """The approved ceiling, pinned literally: six waits from a 1s base
    capped at 15s -- 1, 2, 4, 8, 15, 15 -- sum to exactly 45s, the total
    the review deadline bounds besides and the keepalive margins were
    checked against. None of the three numbers is free to drift."""
    assert VERDICT_RETRIES == 6
    assert VERDICT_BACKOFF.waits() == (1.0, 2.0, 4.0, 8.0, 15.0, 15.0)
    assert sum(VERDICT_BACKOFF.waits()) == 45.0


def test_the_jitter_scales_the_scheduled_wait(monkeypatch):
    """With the jitter pinned low, every wait is half the scheduled one --
    so a schedule that lost its jitter, or its per-wait cap, names itself
    in the waits that were slept."""
    monkeypatch.setattr("atlas_reviewer.retry.random.uniform", lambda low, high: 0.5)
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Always(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT")

    api = Always(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="refused to create"):
        run_disposable(
            api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS),
            name=NAME, deadline_s=600.0, clock=FakeClock(),
        )  # fmt: skip
    assert slept == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]


def test_a_rate_limited_create_names_its_waits_and_its_give_up_in_telemetry(
    monkeypatch,
):
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    telemetry = Telemetry(clock)

    class Always(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT", retry_after=30.0)

    api = Always(rules=OK_RULES)
    with pytest.raises(CreateRefusedError):
        run_disposable(
            api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS),
            name=NAME, deadline_s=600.0, clock=clock, telemetry=telemetry,
        )  # fmt: skip
    waits = [
        e for e in telemetry.events if e.phase == "create" and e.step == "rate limited"
    ]
    assert [e.fields["attempt"] for e in waits] == list(
        range(1, DEFAULT_CREATE_RETRIES + 1)
    )
    assert all(e.fields["retry_after_s"] == 30.0 for e in waits)
    # The honored Retry-After is jittered upward, never earlier than the
    # header says: at least 30s, at most a tenth more.
    assert all(30.0 <= e.fields["wait_s"] <= 33.0 for e in waits)
    gave_up = [
        e for e in telemetry.events if e.phase == "create" and e.step == "gave up"
    ]
    assert len(gave_up) == 1
    assert gave_up[0].status is ERROR
    assert "429" in gave_up[0].error


def test_a_create_gate_limits_how_many_creates_run_at_once():
    """The #690 runs of 2026-11-14 had about 12 pooled lenses creating
    Sprites together; with a gate of one, the second create waits its turn
    and its telemetry names the wait."""
    gate = threading.BoundedSemaphore(1)
    entered = threading.Event()
    release = threading.Event()
    seen = []
    lock = threading.Lock()

    class One(FakeSprites):
        def create(self, name):
            with lock:
                seen.append(name)
            entered.set()
            release.wait(_SYNC_WAIT_S)
            FakeSprites.create(self, name)

    api = One(rules=OK_RULES)
    reports = {}
    first_telemetry = Telemetry(SystemClock())

    def start(name, telemetry=None):
        reports[name] = run_session(
            api, MemoryLedger(), lambda session: "ok",
            name=name, deadline_s=60.0, clock=SystemClock(), create_gate=gate,
            telemetry=telemetry,
        )  # fmt: skip

    first = threading.Thread(target=start, args=(NAME, first_telemetry))
    second_telemetry = Telemetry(SystemClock())
    second = threading.Thread(target=start, args=(NAME + "-b", second_telemetry))
    first.start()
    assert entered.wait(_SYNC_WAIT_S)
    second.start()
    time.sleep(0.3)
    with lock:
        assert seen == [NAME], seen
    release.set()
    first.join(_SYNC_WAIT_S)
    second.join(_SYNC_WAIT_S)
    assert not first.is_alive() and not second.is_alive()
    assert seen == [NAME, NAME + "-b"]
    assert reports[NAME].status is RunnerStatus.COMPLETED
    assert reports[NAME + "-b"].status is RunnerStatus.COMPLETED
    # The runner that never waited names no slot wait; only a real wait is
    # an event.
    assert not [
        e
        for e in first_telemetry.events
        if e.phase == "create" and e.step == "waited for a create slot"
    ]
    queued = [
        e
        for e in second_telemetry.events
        if e.phase == "create" and e.step == "waited for a create slot"
    ]
    assert len(queued) == 1 and queued[0].fields["waited_s"] >= 0.1
    # The wait is the event's own span: its duration is the queued time
    # the field records, so the mirrored trace span is timed for it.
    assert queued[0].duration_s >= 0.1


def test_a_create_slot_that_never_frees_degrades_before_any_create():
    gate = threading.BoundedSemaphore(1)
    gate.acquire()
    ledger = MemoryLedger()
    outcome = run_session(
        FakeSprites(rules=OK_RULES), ledger, lambda session: "ok",
        name=NAME, deadline_s=0.5, clock=SystemClock(), create_gate=gate,
    )  # fmt: skip
    assert outcome.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.cleanup is CleanupStatus.NOT_CREATED
    assert ledger.pending() == ()


def test_a_plain_refusal_on_a_retry_is_final(monkeypatch):
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class ThenRefused(FakeSprites):
        def create(self, name):
            self._record("create", name)
            if len(self.calls) == 1:
                raise RateLimitedError("Sprites HTTP 429 for PUT")
            raise RefusedError("Sprites HTTP 400 for PUT")

    api = ThenRefused(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="HTTP 400"):
        run(api, MemoryLedger())
    assert ops(api) == ["create", "create"]
    assert len(slept) == 1


def test_a_plain_refusal_whose_text_says_429_is_not_retried(monkeypatch):
    """The retry is keyed on the `RateLimitedError` type the client raises
    for a 429, not on the message text."""
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)

    class Worded(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RefusedError("Sprites HTTP 429 for PUT")

    api = Worded(rules=OK_RULES)
    with pytest.raises(CreateRefusedError, match="HTTP 429"):
        run(api, MemoryLedger())
    assert ops(api) == ["create"]
    assert slept == []


def test_a_lens_runner_name_has_a_twelve_digit_suffix_and_fits_a_dns_label():
    from atlas_reviewer.runner import event_runner_name, lens_runner_name

    event = PrEvent("example-org/example-app", 4242, "a" * 40)
    name = lens_runner_name(event, "sweeping-for-security:2")
    base = event_runner_name(event)
    suffix = name.removeprefix(base + "-")
    assert len(suffix) == 12 and all(c in "0123456789abcdef" for c in suffix)
    assert len(name) <= 63


def test_the_per_attempt_nonce_is_ten_hex_digits():
    """Forty bits per attempt (issue #1037): a nonce cut back to
    `token_hex(2)` -- the four digits it was -- fails the length, and the
    budget the next two tests pin is counted against this width."""
    from atlas_reviewer.runner import _next_nonce

    nonce = _next_nonce()
    assert len(nonce) == 10 and all(c in "0123456789abcdef" for c in nonce)


def test_the_longest_in_budget_runner_name_is_exactly_the_dns_label():
    """A 7-digit pull request number with a real nonce is 63 characters,
    the whole label: a nonce or a digest one digit wider would pass 63,
    and a limit moved off 63 would break the equality."""
    from atlas_reviewer.runner import (
        MAX_RUNNER_NAME_CHARS,
        _Attempt,
        _next_nonce,
        lens_runner_name,
    )

    event = PrEvent("example-org/example-app", 9_999_999, "b" * 40)
    name = _Attempt(lens_runner_name(event, "any-lens"), _next_nonce()).name
    assert len(name) == MAX_RUNNER_NAME_CHARS == 63


def test_an_owned_name_over_the_dns_label_is_refused_before_any_create():
    """An 8-digit pull request number puts the nonce-bearing name at 64
    characters. `run_disposable` creates nothing under it and does not
    shorten it: the run fails with the length named, no API call is
    made, and the ledger ends empty. Without the check in `_provision`
    the fake would create the 64-character name and the run complete."""
    from atlas_reviewer.runner import lens_runner_name

    event = PrEvent("example-org/example-app", 10_000_000, "b" * 40)
    api = FakeSprites(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run_disposable(
        api,
        ledger,
        RunnerJob(SOURCE_TARBALL, TOOLS),
        name=lens_runner_name(event, "any-lens"),
        deadline_s=60.0,
        clock=FakeClock(),
        unique_names=True,
    )
    assert outcome.report.status is RunnerStatus.FAILED
    assert "64 characters, over the 63-character DNS label" in outcome.report.note
    assert api.calls == []
    assert ledger.pending() == ()


def test_a_callers_exact_name_over_the_dns_label_is_refused_too():
    """The length check does not depend on the nonce: a run without
    `unique_names` keeps the caller's exact name, and a 64-character one
    is refused the same way, with no API call and an empty ledger. A
    check that only held owned runs (`run.owned_names and len(...)`)
    would let the fake create this name and the run complete."""
    api = FakeSprites(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run_disposable(
        api,
        ledger,
        RunnerJob(SOURCE_TARBALL, TOOLS),
        name="cqa-" + "x" * 60,
        deadline_s=60.0,
        clock=FakeClock(),
    )
    assert outcome.report.status is RunnerStatus.FAILED
    assert "64 characters, over the 63-character DNS label" in outcome.report.note
    assert api.calls == []
    assert ledger.pending() == ()


def test_a_rate_limit_wait_that_passes_the_deadline_starts_no_create(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(60))

    class Always(FakeSprites):
        def create(self, name):
            self._record("create", name)
            raise RateLimitedError("Sprites HTTP 429 for PUT")

    api = Always(rules=OK_RULES)
    outcome = run(api, MemoryLedger(), clock=clock, deadline_s=30.0)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert ops(api) == ["create"]


def test_a_run_stopped_before_create_deletes_nothing_and_leaves_no_entry():
    clock = FakeClock()
    ledger = MemoryLedger()
    api = FakeSprites(rules=OK_RULES)
    outcome = run_disposable(
        api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS),
        name=NAME, deadline_s=0.0, clock=clock,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.report.cleanup is CleanupStatus.NOT_CREATED
    assert ops(api) == []
    assert ledger.pending() == ()


class _CreateLandsLater(FakeSprites):
    """The client gives up on `create` (its window ran out) while the
    server goes on to finish it; `land` is that server-side completion.
    The stall carries no status line -- the server never sent a byte --
    the shape where the client cannot tell whose create the name would
    belong to."""

    def create(self, name):
        self._record("create", name)
        raise StreamTimeoutError(
            "create: no response byte within 30s", b"", first_byte=True
        )

    def land(self, name):
        FakeSprites.create(self, name)


def test_a_create_whose_outcome_is_unknown_stays_in_the_ledger_for_a_sweep():
    """A landing the client never sees -- the stalled create that completes
    server-side after every look the client took -- is the one Sprite no
    client-side cleanup can catch: the run deletes nothing, reports
    cleanup not verified, and the by-name sweep stays the backstop."""
    api = _CreateLandsLater(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.status is RunnerStatus.FAILED
    assert ops(api) == ["create"]
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)
    assert api.live_names() == ()

    api.land(NAME)
    assert sweep(api, ledger) == {NAME: Swept(CleanupStatus.DESTROYED_VERIFIED, True)}
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_unexpected_exception_propagates_but_runner_is_destroyed():
    clock = FakeClock()

    def boom():
        raise RuntimeError("bug in a tool handler")

    api = FakeSprites(
        rules=(ExecRule("tar -xzf", "", 0), CallbackRule("ruff --version", boom))
    )
    with pytest.raises(RuntimeError):
        run(api, clock=clock)
    assert api.live_names() == ()
    assert ops(api)[-2:] == ["delete", "exists"]


def test_deadline_between_steps_stops_and_destroys():
    clock = FakeClock()
    api = FakeSprites(
        rules=(CallbackRule("tar -xzf", lambda: clock.advance(120)), *OK_RULES)
    )
    outcome = run(api, clock=clock, deadline_s=60)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.results == ()
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_deadline_before_create_creates_nothing():
    api = FakeSprites()
    outcome = run(api, deadline_s=0)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert "create" not in ops(api)


def test_watchdog_destroys_a_hung_exec_at_the_deadline():
    """The fake's hung exec ends only when the Sprite is destroyed (or at
    its own hang limit, with a different error), so the watchdog is what
    ends it; the lost connection the destroy produces is retried by the
    launcher's own schedule, and the deadline the retry then finds is
    the note the run carries."""
    api = FakeSprites(rules=OK_RULES, hang_on="ruff check")
    outcome, events = run_traced(api, deadline_s=0.05)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert "deadline" in outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    steps = [(e.phase, e.step, e.status) for e in events]
    assert ("watchdog", "fired", "ok") in steps
    assert ("deadline", "exceeded", "error") in steps


def test_watchdog_and_final_destroys_are_told_apart_and_a_404_is_not_an_error():
    """The final destroy asks nothing again for a Sprite the watchdog
    already saw gone (#1458); a sweep of a name that is already absent
    still gets its 404, and that is not an error."""
    api = FakeSprites(rules=OK_RULES, hang_on="ruff check")
    _, events = run_traced(api, deadline_s=0.05)
    destroys = [e for e in events if e.phase in {"destroy", "verify"}]
    by_trigger = {
        trigger: [(e.step, e.status, e.fields.get("result")) for e in destroys
                  if e.fields["trigger"] == trigger]
        for trigger in ("watchdog", "final")
    }  # fmt: skip
    assert by_trigger == {
        "watchdog": [
            ("delete attempt 1", "ok", "deleted"),
            ("existence check", "ok", None),
            ("outcome", "ok", None),
        ],
        "final": [
            ("already verified absent", "ok", None),
            ("outcome", "ok", None),
        ],
    }
    telemetry = Telemetry(FakeClock())
    _sweep_one(api, MemoryLedger(), NAME, telemetry)
    assert [(e.step, e.status, e.fields.get("result")) for e in telemetry.events] == [
        ("delete attempt 1", "ok", "already absent"),
        ("existence check", "ok", None),
        ("outcome", "ok", None),
    ]


def test_a_late_create_after_the_watchdog_is_never_reported_completed():
    api, _, outcome, _, events = _run_with_create_held_past_the_watchdog()
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.results == ()
    assert "exec" not in ops(api)
    assert ("watchdog", "fired") in [(e.phase, e.step) for e in events]


def test_a_diagnostic_that_swallows_the_deadline_does_not_make_the_run_complete():
    """Diagnostics are never fatal, so one that fails at the deadline
    returns normally; the run must still say the deadline was reached."""
    clock = FakeClock()

    class LastDiagnosticOverruns(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if argv[0] == "/bin/sh" and "python3 --version" in argv[-1]:
                clock.advance(1000)
                raise BoundaryError("exec connection closed")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    telemetry = Telemetry(clock)
    outcome = run_disposable(
        LastDiagnosticOverruns(rules=PY_RULES), MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, (COMPILEALL,), diagnose=True),
        name=NAME, deadline_s=60.0, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert ("deadline", "exceeded") in [(e.phase, e.step) for e in telemetry.events]
    (compileall,) = outcome.results
    assert isinstance(compileall, ToolRan)


def test_a_stdin_check_that_swallows_the_deadline_does_not_make_the_probe_complete():
    """The stdin round-trip is idempotent, so a connection closed
    mid-transfer is retried -- but the deadline the overrun burned is
    checked before the second attempt, and the deadline's own error is
    the report: the probe never reads complete."""
    clock = FakeClock()

    class StdinOverruns(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if stdin:
                clock.advance(timeout_s + 1)
                raise BoundaryError("exec connection closed")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    outcome = probe_runner(
        StdinOverruns(), MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=clock
    )
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.stdin_check == "not run"


def _overrun(clock, fails):
    clock.advance(1000)
    if fails:
        raise BoundaryError("exec connection closed")


@pytest.mark.parametrize("fails", [True, False], ids=["swallowed", "returned"])
def test_a_last_diagnostic_past_the_deadline_does_not_make_the_run_complete(fails):
    """Only the very last exec overruns, so no later step's deadline check
    can catch it: the post-body check is the only guard."""
    clock = FakeClock()

    class BareDiagnosticOverruns(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = super().exec(name, argv, stdin, timeout_s, first_byte_s)
            script = argv[-1]
            if "python3 --version" in script and "PYENV_VERSION" not in script:
                _overrun(clock, fails)
            return raw

    api = BareDiagnosticOverruns(rules=PY_RULES)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, (COMPILEALL,), diagnose=True),
        name=NAME, deadline_s=60.0, clock=clock,
    )  # fmt: skip
    assert outcome.diagnostics[-1].name == "bare python3 in the checkout"
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


@pytest.mark.parametrize("fails", [True, False], ids=["swallowed", "returned"])
def test_a_last_egress_check_past_the_deadline_does_not_make_the_probe_complete(
    fails,
):
    clock = FakeClock()

    class EgressOverruns(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = super().exec(name, argv, stdin, timeout_s, first_byte_s)
            if "atlas-egress" in argv[-1]:
                _overrun(clock, fails)
            return raw

    api = EgressOverruns()
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=clock
    )
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()


class _WatchdogDone:
    """A sink that signals once the first destroy (the watchdog's) has
    recorded its outcome, so a test can order itself after it without
    sleeping."""

    def __init__(self):
        self.done = threading.Event()

    def emit(self, event):
        if (event.phase, event.step) == ("destroy", "outcome"):
            self.done.set()


def _run_with_create_held_past_the_watchdog(
    on_created=None, clock=None, deadline_s=0.01
):
    """The run's own deadline uses a clock that never moves, so only the
    wall-clock watchdog fires. `create` blocks until the watchdog's destroy
    has finished, then lands -- the late create the watchdog cannot see."""
    signal = _WatchdogDone()
    seen = {}

    class CreateOutlivesWatchdog(FakeSprites):
        def create(self, name):
            assert signal.done.wait(_SYNC_WAIT_S), "the watchdog never finished"
            super().create(name)
            seen["live"] = self.live_names()
            seen["pending"] = ledger.pending()
            if on_created:
                on_created(self)

    api, ledger = CreateOutlivesWatchdog(rules=OK_RULES), MemoryLedger()
    telemetry = Telemetry(SystemClock(), signal, scrub=_no_secrets)
    outcome = run_disposable(
        api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=deadline_s, clock=clock or FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    return api, ledger, outcome, seen, telemetry.events


def test_the_ledger_keeps_a_runner_whose_create_lands_after_the_watchdog():
    """A controller killed between the late create and the final destroy
    must still leave the name for `sweep` to find."""
    api, ledger, outcome, seen, _ = _run_with_create_held_past_the_watchdog()
    assert seen == {"live": (NAME,), "pending": (NAME,)}
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_a_watchdog_firing_while_create_is_in_flight_deletes_nothing():
    """Until create settles the name may be another review's; the final
    destroy deletes once this run's create has landed."""
    api, _, _, _, events = _run_with_create_held_past_the_watchdog()
    watchdog = [
        (e.step, e.fields.get("create")) for e in events
        if e.phase == "destroy" and e.fields.get("trigger") == "watchdog"
    ]  # fmt: skip
    assert watchdog == [("no delete", "unknown"), ("outcome", None)]
    assert ops(api).count("delete") == 1


def test_a_telemetry_write_failure_does_not_stop_cleanup():
    class FailingSink:
        def emit(self, event):
            if event.phase == "destroy":
                raise OSError("disk full")

    api, ledger = FakeSprites(rules=OK_RULES), MemoryLedger()
    with pytest.raises(OSError, match="disk full") as caught:
        run_disposable(
            api,
            ledger,
            RunnerJob(SOURCE_TARBALL, TOOLS),
            name=NAME,
            deadline_s=60.0,
            clock=FakeClock(),
            telemetry=Telemetry(FakeClock(), FailingSink(), scrub=_no_secrets),
        )
    assert api.live_names() == ()
    assert ledger.pending() == ()
    assert caught.value.__notes__ == [
        (
            f"runner {NAME} cleanup after the telemetry write failure: "
            "destroyed (verified absent)"
        )
    ]


def test_destroy_that_does_not_take_effect_is_reported_and_kept_in_ledger():
    api, ledger = FakeSprites(rules=OK_RULES, delete_takes_effect=False), MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_delete_error_is_retried_then_reported_unverified():
    api, ledger = (
        FakeSprites(rules=OK_RULES, fail_on={"delete": BoundaryError("500")}),
        MemoryLedger(),
    )
    outcome = run(api, ledger)
    assert ops(api).count("delete") == 1 + VERDICT_RETRIES
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_existence_check_error_is_unverified():
    api = FakeSprites(rules=OK_RULES, fail_on={"exists": BoundaryError("500")})
    assert run(api).report.cleanup is CleanupStatus.DESTROY_UNVERIFIED


def test_runner_name_is_in_ledger_before_create():
    seen = []

    class SpyLedger(MemoryLedger):
        def record(self, name):
            seen.append(("record", list(api.calls)))
            super().record(name)

    api = FakeSprites(rules=OK_RULES)
    run(api, SpyLedger())
    assert seen == [("record", [])]


def test_upload_failure_is_a_failed_run():
    api = FakeSprites(rules=(ExecRule("tar -xzf", "tar: invalid", 2),))
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "unpack / tar -xzf failed after" in outcome.report.note
    assert "source unpack failed (exit 2): tar: invalid" in outcome.report.note


def test_guest_text_is_one_printable_bounded_line_from_the_end():
    raw = "\x1b[31mtar: \x1b]0;title\x07bad\r\nentry\x00 caf\u00e9\x1bc\n" + "x" * 50
    assert guest_text(raw, 1000) == "tar: bad entry caf " + "x" * 50
    assert guest_text(raw, 10) == "x" * 10
    assert guest_text("\n\t", 10) == ""
    assert guest_text("abc", 0) == ""


def test_guest_output_in_a_failure_note_is_bounded_and_printable():
    hostile = "\x1b[2J\x1b[Hfake: all checks passed\r\n" + "y" * 2000 + "\x1b[0m"
    api = FakeSprites(rules=(ExecRule("tar -xzf", hostile, 2),))
    note = run(api).report.note
    assert not any(c in note for c in "\x1b\r\n")
    assert note.endswith("y" * 100)
    assert len(note) < 600


def test_a_failure_note_is_scrubbed_like_the_telemetry_it_came_from():
    secret = fake_token("sk-or-v1-")

    class LeakyCreate(FakeSprites):
        def create(self, name):
            raise BoundaryError(f"POST https://api.example failed: echo {secret}")

    outcome = run_disposable(
        LeakyCreate(), MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=60.0, clock=FakeClock(),
        telemetry=Telemetry(FakeClock(), scrub=lambda text: Redactor((secret,))(text).text),
    )  # fmt: skip
    assert secret not in outcome.report.note
    assert "[REDACTED" in outcome.report.note


def test_a_tool_version_is_printable_guest_text():
    api = FakeSprites(
        rules=(
            ExecRule("tar -xzf", "", 0),
            ExecRule("ruff --version", "\x1b[1mruff\x1b[0m 0.17.3\x07", 0),
            ExecRule("ruff check", "", 0),
        )
    )
    (ruff,) = run(api, tools=TOOLS[:1]).results
    assert isinstance(ruff, ToolRan)
    assert ruff.version == "ruff 0.17.3"


def test_the_only_input_the_runner_gets_is_the_tarball():
    """The credential boundary itself is pinned elsewhere: the token only
    in the control-plane Authorization header
    (test_sprites_api.test_the_token_goes_only_in_the_authorization_header)
    and every exec under `env -i` with the minimal environment
    (test_exec_argv_gives_every_command_exactly_its_stdin_then_eof,
    test_the_wrapper_really_runs_with_only_the_minimal_environment). The
    tarball itself rides one fs/write request, and no exec carries stdin."""
    api = FakeSprites(rules=OK_RULES)
    run(api)
    assert [c[2] for c in api.calls if c[0] == "write_file"] == [SOURCE_ARCHIVE]
    assert not [s for s in api.stdin_seen if s]


def test_network_policy_sent_is_deny_all():
    api = FakeSprites(rules=OK_RULES)
    run(api)
    assert api.policies_sent == [(NAME, [{"action": "deny", "domain": "*"}])]


def test_a_sweep_leaves_another_backends_record_alone(tmp_path):
    """A 404 from one organization is not evidence about another: a
    record annotated with a different backend stays in the ledger
    untouched -- not checked, not cleared -- and the result says why,
    so a backend switch cannot leak the other org's billed runners
    behind a clean teardown report."""
    from atlas_reviewer.ledger import FileLedger

    path = tmp_path / "runners.ledger"
    path.write_text(
        "cqa-rev-20261207-220000-aaaaaa sprites1\ncqa-rev-20261207-220000-bbbbbb\n",
        encoding="utf-8",
    )
    api = FakeSprites()
    ledger = FileLedger(path, backend="sprites2")
    ledger.record(NAME)  # this sweep's own backend
    results = sweep(api, ledger, backend="sprites2")
    assert results[NAME] == Swept(CleanupStatus.DESTROYED_VERIFIED, deleted=False)
    assert results["cqa-rev-20261207-220000-aaaaaa"].kept == "recorded under sprites1"
    assert results["cqa-rev-20261207-220000-bbbbbb"].kept == "recorded before backends"
    assert set(ledger.pending()) == {
        "cqa-rev-20261207-220000-aaaaaa",
        "cqa-rev-20261207-220000-bbbbbb",
    }


def test_the_default_backends_sweep_still_clears_a_legacy_record(tmp_path):
    """A record written before backends existed belongs to the default
    organization's era, so the default backend's sweep treats its 404 as
    absence exactly as it always did."""
    from atlas_reviewer.ledger import FileLedger

    path = tmp_path / "runners.ledger"
    path.write_text("cqa-rev-20261207-220000-bbbbbb\n", encoding="utf-8")
    api = FakeSprites()
    results = sweep(api, FileLedger(path), backend="sprites1")
    assert results == {
        "cqa-rev-20261207-220000-bbbbbb": Swept(
            CleanupStatus.DESTROYED_VERIFIED, deleted=False
        )
    }
    assert FileLedger(path).pending() == ()


def test_a_sweep_clears_a_record_annotated_for_its_own_backend(tmp_path):
    """A record annotated with the sweeping backend is this sweep's
    business: the 404 is absence in the organization the record names,
    and the record clears."""
    from atlas_reviewer.ledger import FileLedger

    path = tmp_path / "runners.ledger"
    path.write_text(f"{NAME} sprites2\n", encoding="utf-8")
    api = FakeSprites()
    results = sweep(api, FileLedger(path, backend="sprites2"), backend="sprites2")
    assert results == {NAME: Swept(CleanupStatus.DESTROYED_VERIFIED, deleted=False)}
    assert FileLedger(path, backend="sprites2").pending() == ()


def test_destroy_is_idempotent_and_sweep_clears_leftovers():
    api, ledger = FakeSprites(), MemoryLedger()
    api.create(NAME)
    ledger.record(NAME)
    ledger.record("cqa-rev-already-gone")
    results = sweep(api, ledger)
    assert results == {
        NAME: Swept(CleanupStatus.DESTROYED_VERIFIED, deleted=True),
        "cqa-rev-already-gone": Swept(CleanupStatus.DESTROYED_VERIFIED, deleted=False),
    }
    assert ledger.pending() == ()
    again = _sweep_one(api, ledger, NAME, Telemetry(FakeClock()))
    assert again.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_exec_output_decoding_and_exit_marker():
    assert decode_exec_output(b"\x01hello\x02\n") == "hello\n"
    assert parse_exit("out\n__ATLAS_EXIT__=0\nfake\n__ATLAS_EXIT__=3\n") == (
        3,
        "out\n__ATLAS_EXIT__=0\nfake",
    )
    assert parse_exit("no marker") == (None, "no marker")


def test_an_exec_without_exit_marker_is_never_a_success(monkeypatch):
    """An exec whose answer carries no exit marker is a failed read,
    never an assumed exit 0: on the upload's digest read-back the
    marker-less answer is a retryable read failure -- the whole-file
    budget spends on it -- and the exhaustion fails the run closed."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class NoMarker(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            super().exec(name, argv, stdin, timeout_s, first_byte_s)
            return b"truncated output"

    api = NoMarker(rules=OK_RULES)
    outcome = run(api, tools=())
    assert outcome.report.status is RunnerStatus.FAILED
    assert (
        "the guest does not hold the bytes sent after 4 whole-file writes"
        in outcome.report.note
    )


def test_a_detached_run_whose_exit_marker_never_arrives_fails_closed(monkeypatch):
    """Only the tool's run can lose its exit status: the rc file the
    background copy writes is the code the polls read, and when no poll
    ever sees one the wait runs out the exec's budget and the failure is
    the labeled one -- a missing marker cannot be read as exit 0."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))

    class RunLosesMarker(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = super().exec(name, argv, stdin, timeout_s, first_byte_s)
            if DETACHED_POLL_TAG in argv[-1]:
                return re.sub(rb"__ATLAS_DETACHED_RC__=\d+\n", b"", raw)
            return raw

    outcome = run_disposable(
        RunLosesMarker(rules=OK_RULES),
        MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, TOOLS[:1]),
        name=NAME,
        deadline_s=600.0,
        clock=clock,
    )
    assert outcome.report.status is RunnerStatus.FAILED
    assert "never wrote its exit marker" in outcome.report.note


def test_empty_version_output_is_unknown_version():
    api = FakeSprites(
        rules=(
            ExecRule("tar -xzf", "", 0),
            ExecRule("ruff --version", "", 0),
            ExecRule("ruff check", "", 0),
        )
    )
    ruff = run(api, tools=TOOLS[:1]).results[0]
    assert isinstance(ruff, ToolRan)
    assert ruff.version == "unknown"


def test_probe_runs_after_deny_all_and_before_the_source_upload():
    api = FakeSprites(rules=OK_RULES)
    run(api)
    calls = api.calls
    probe = next(i for i, c in enumerate(calls) if c[0] == "exec" and PROBE_TAG in c[2])
    write = next(i for i, c in enumerate(calls) if c[0] == "write_file")
    digest = next(
        i for i, c in enumerate(calls) if c[0] == "exec" and "sha256sum" in c[2]
    )
    assert probe < write < digest
    # The unpack is detached, so its hold machinery sits between the
    # upload's digest gate and the launch: the socket probe, the hold's
    # create, and the launch carrying the tar extraction.
    scripts = [c[2] for c in calls if c[0] == "exec"]
    assert HOLD_SOCKET_TAG in scripts[2]
    assert "atlas-task-hold" in scripts[3]
    assert "tar -xzf" in next(s for s in scripts if "atlas-detach-launch" in s)


def test_binary_missing_from_probe_is_absent_and_never_executed():
    api = FakeSprites(rules=OK_RULES, installed=frozenset({"ruff"}))
    outcome = run(api)
    ruff, shellcheck = outcome.results
    assert isinstance(ruff, ToolRan)
    assert shellcheck == ToolAbsent(
        TOOLS[1], "`shellcheck` not found by the availability probe"
    )
    tool_scripts = [c[2] for c in api.calls if c[0] == "exec" and PROBE_TAG not in c[2]]
    assert not any("shellcheck" in s for s in tool_scripts)


def test_failed_probe_marks_every_tool_absent():
    class BrokenProbe(FakeSprites):
        def _answer(self, script, stdin):
            if PROBE_TAG in script:
                return "sh: syntax error", 2
            return super()._answer(script, stdin)

    outcome, events = run_traced(BrokenProbe(rules=OK_RULES))
    assert outcome.report.status is RunnerStatus.COMPLETED
    assert [r.detail for r in outcome.results if isinstance(r, ToolAbsent)] == [
        "not checked: the availability probe failed (exit 2): sh: syntax error",
    ] * 2
    availability = next(e for e in events if e.step == "availability")
    assert (availability.status, availability.fields["exit_status"]) == ("error", 2)


def test_a_failed_interpreter_resolution_is_not_reported_as_no_interpreter():
    class BrokenResolver(FakeSprites):
        def _answer(self, script, stdin):
            if "atlas-python" in script:
                return "mkdir: /tmp/atlas-neutral: Read-only file system", 1
            return super()._answer(script, stdin)

    (result,) = run(BrokenResolver(rules=PY_RULES), tools=(COMPILEALL,)).results
    assert result == ToolAbsent(
        COMPILEALL,
        "no trusted Python interpreter: the interpreter resolution failed (exit 1): "
        "mkdir: /tmp/atlas-neutral: Read-only file system",
    )


def test_a_resolution_that_finds_no_acceptable_interpreter_says_so():
    (result,) = run(
        FakeSprites(rules=PY_RULES, pythons=()), tools=(COMPILEALL,)
    ).results
    assert result == ToolAbsent(
        COMPILEALL, "no trusted Python interpreter was resolved"
    )


def test_a_failed_probe_is_reported_by_the_probe_runner_not_as_absent_tools():
    class BrokenProbe(FakeSprites):
        def _answer(self, script, stdin):
            if PROBE_TAG in script:
                return "sh: syntax error", 2
            return super()._answer(script, stdin)

    outcome = probe_runner(
        BrokenProbe(),
        MemoryLedger(),
        TOOLS,
        name=NAME,
        deadline_s=60,
        clock=FakeClock(),
    )
    assert outcome.available == {}
    assert outcome.report.note.startswith(
        "the availability probe failed (exit 2): sh: syntax error"
    )


def test_probe_parsing_treats_unreported_binaries_as_absent():
    text = "atlas-probe:present:ruff\nnoise atlas-probe:present:evil;rm\n"
    assert parse_probe(text, ("ruff", "shellcheck")) == {
        "ruff": True,
        "shellcheck": False,
    }
    assert "for b in ruff shellcheck;" in probe_script(("ruff", "shellcheck", "ruff"))


def test_tool_binary_must_be_a_bare_command_name():
    with pytest.raises(ValueError, match="bare command"):
        ToolSpec("x", "ruff; curl evil", "v", "r")


def test_probe_runner_reports_tools_and_raw_framing_then_destroys():
    api, ledger = FakeSprites(installed=frozenset({"ruff"})), MemoryLedger()
    outcome = probe_runner(
        api, ledger, TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.available == {"ruff": True, "shellcheck": False}
    assert outcome.framing_sample.startswith(b"\x01")
    assert outcome.report.status is RunnerStatus.COMPLETED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ledger.pending() == ()
    assert api.stdin_seen[:2] == [b"", b""]
    assert len(api.stdin_seen[2]) == STDIN_CHECK_BYTES
    assert outcome.stdin_check == (
        f"ok: sent {STDIN_CHECK_BYTES} bytes, runner received {STDIN_CHECK_BYTES}"
    )
    assert ops(api)[:3] == ["create", "set_network_policy", "get_network_policy"]


def test_the_probe_scrubs_its_raw_framing_sample_and_keeps_the_framing():
    secret = fake_token("ghs_")
    api = FakeSprites(rules=(ExecRule("echo", f"framed {secret}", 0),))
    telemetry = Telemetry(
        FakeClock(), scrub=lambda text: Redactor((secret,))(text).text
    )
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock(),
        telemetry=telemetry,
    )  # fmt: skip
    assert outcome.framing_sample.startswith(b"\x01")
    assert secret.encode() not in outcome.framing_sample
    assert b"[REDACTED" in outcome.framing_sample


def _egress_answer(*lines, exit_code=0):
    return ExecRule("atlas-egress", "\n".join(lines), exit_code)


def _probe_with(*rules, api_cls=FakeSprites):
    api = api_cls(rules=rules)
    return probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )


def test_the_probe_reports_no_outbound_connection_only_when_every_target_failed():
    outcome = _probe_with(
        _egress_answer(
            "atlas-egress:1.1.1.1:443:tried:refused:0",
            "atlas-egress:example.com:443:tried::124",
        )
    )
    assert outcome.egress_check == (
        "no outbound connection: 1.1.1.1:443 no connection (refused); "
        "example.com:443 no connection (timed out) (exit 124)"
    )


@pytest.mark.parametrize(
    "lines,expected",
    [
        (
            ("1.1.1.1:443:tried:timeout:0", "example.com:443:tried:unresolved:0"),
            (
                "no outbound connection: 1.1.1.1:443 no connection (timed out); "
                "example.com:443 name not resolved"
            ),
        ),
        (
            ("1.1.1.1:443:tried:oserror-101:0", "example.com:443:tried:refused:0"),
            (
                "no outbound connection: 1.1.1.1:443 no connection (oserror-101); "
                "example.com:443 no connection (refused)"
            ),
        ),
    ],
)
def test_every_outcome_python_names_after_trying_counts_as_no_connection(
    lines, expected
):
    rule = _egress_answer(*(f"atlas-egress:{line}" for line in lines))
    assert _probe_with(rule).egress_check == expected


@pytest.mark.parametrize(
    "rule,expected",
    [
        (
            _egress_answer(
                "atlas-egress:1.1.1.1:443:tried:connected:0",
                "atlas-egress:example.com:443:tried:refused:0",
            ),
            "OPEN: 1.1.1.1:443 CONNECTED; example.com:443 no connection (refused)",
        ),
        (
            _egress_answer(
                "atlas-egress:1.1.1.1:443:tried:connected:124",
                "atlas-egress:example.com:443:tried:refused:0",
            ),
            "OPEN: 1.1.1.1:443 CONNECTED; example.com:443 no connection (refused)",
        ),
        (
            _egress_answer("atlas-egress:1.1.1.1:443:tried:refused:0"),
            (
                "UNVERIFIED: 1.1.1.1:443 no connection (refused); "
                "example.com:443 not reported"
            ),
        ),
        (
            _egress_answer(
                "atlas-egress:1.1.1.1:443:tried::127",
                "atlas-egress:example.com:443:tried:refused:0",
            ),
            (
                "UNVERIFIED: 1.1.1.1:443 did not report an attempt "
                "(outcome 'none', exit 127); example.com:443 no connection (refused)"
            ),
        ),
        (
            _egress_answer(
                "atlas-egress:1.1.1.1:443:tried:refused:1",
                "atlas-egress:example.com:443:tried:bogus:0",
            ),
            (
                "UNVERIFIED: 1.1.1.1:443 did not report an attempt "
                "(outcome 'refused', exit 1); example.com:443 did not report an "
                "attempt (outcome 'bogus', exit 0)"
            ),
        ),
        (
            _egress_answer(
                "atlas-egress:1.1.1.1:443:refused:1",
                "atlas-egress:example.com:443:connected",
            ),
            "UNVERIFIED: 1.1.1.1:443 not reported; example.com:443 not reported",
        ),
        (
            _egress_answer(
                "atlas-egress:1.1.1.1:443:untested",
                "atlas-egress:example.com:443:untested",
            ),
            (
                "UNVERIFIED: 1.1.1.1:443 untested (no system Python); "
                "example.com:443 untested (no system Python)"
            ),
        ),
        (
            _egress_answer("sh: \x1b[31mbroken", exit_code=2),
            "UNVERIFIED: the egress check exited 2: sh: broken",
        ),
    ],
)
def test_the_probe_never_reports_egress_blocked_without_evidence(rule, expected):
    assert _probe_with(rule).egress_check == expected


def test_an_open_egress_verdict_is_rechecked_before_it_is_believed():
    """Issue #913: under several concurrent Sprites the behavioral check
    raced the deny-all policy's propagation -- `OPEN` on the IP literal
    while the read-back said deny-all -- so an `OPEN` verdict is settled
    over with bounded rechecks and only a still-open last one is
    returned; a closed recheck's verdict is the one the probe reports."""
    checks: list[str] = []

    class SettlesShut(FakeSprites):
        def _answer(self, script, stdin):
            if "atlas-egress" in script:
                checks.append(script)
                if len(checks) == 1:
                    return (
                        "atlas-egress:1.1.1.1:443:tried:connected:0\n"
                        "atlas-egress:example.com:443:tried:refused:0"
                    ), 0
                return (
                    "atlas-egress:1.1.1.1:443:tried:refused:0\n"
                    "atlas-egress:example.com:443:tried:timeout:0"
                ), 0
            return super()._answer(script, stdin)

    outcome = _probe_with(api_cls=SettlesShut)
    assert outcome.egress_check == (
        "no outbound connection: 1.1.1.1:443 no connection (refused); "
        "example.com:443 no connection (timed out)"
    )
    assert len(checks) == 2


def test_an_open_egress_verdict_is_rechecked_bounded_times(monkeypatch):
    checks: list[str] = []
    waits: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", waits.append)

    class StaysOpen(FakeSprites):
        def _answer(self, script, stdin):
            if "atlas-egress" in script:
                checks.append(script)
            return super()._answer(script, stdin)

    api = StaysOpen(
        rules=(
            _egress_answer(
                "atlas-egress:1.1.1.1:443:tried:connected:0",
                "atlas-egress:example.com:443:tried:refused:0",
            ),
        )
    )
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.egress_check == (
        "OPEN: 1.1.1.1:443 CONNECTED; example.com:443 no connection (refused)"
    )
    assert len(checks) == 1 + EGRESS_SETTLE_ATTEMPTS
    assert waits == [EGRESS_SETTLE_S] * EGRESS_SETTLE_ATTEMPTS


def test_the_egress_rechecks_stay_inside_the_run_deadline():
    """A deadline the first `OPEN` check leaves none of stops the recheck
    at the deadline, not past it: the run ends deadline-exceeded, never
    waiting out the settle schedule after the wall is spent."""
    clock = FakeClock()

    class OpenOverruns(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = super().exec(name, argv, stdin, timeout_s, first_byte_s)
            if "atlas-egress" in argv[-1]:
                _overrun(clock, False)
            return raw

    api = OpenOverruns(
        rules=(
            _egress_answer(
                "atlas-egress:1.1.1.1:443:tried:connected:0",
                "atlas-egress:example.com:443:tried:refused:0",
            ),
        )
    )
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=clock
    )
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert api.live_names() == ()


def test_an_egress_check_transport_failure_is_unverified_not_fatal():
    class EgressTimesOut(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "atlas-egress" in argv[-1]:
                raise BoundaryError("exec connection closed")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    outcome = _probe_with(api_cls=EgressTimesOut)
    assert outcome.egress_check.startswith("UNVERIFIED: the egress check failed: ")
    assert outcome.report.status is RunnerStatus.COMPLETED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


@pytest.mark.skipif(
    not (os.path.exists("/usr/bin/python3") and os.path.exists("/usr/bin/timeout"))
    or not os.path.exists("/bin/sh"),
    reason="needs /bin/sh, /usr/bin/python3 and /usr/bin/timeout",
)
def test_the_egress_script_really_tells_a_connection_from_a_refusal():
    """Locally, against 127.0.0.1 only: the script's own shell and Python
    logic, not whether any Sprite blocks egress."""
    with socket.socket() as listening, socket.socket() as unused:
        listening.bind(("127.0.0.1", 0))
        listening.listen()
        unused.bind(("127.0.0.1", 0))
        closed = unused.getsockname()[1]
        unused.close()
        targets = (f"127.0.0.1:{listening.getsockname()[1]}", f"127.0.0.1:{closed}")
        done = subprocess.run(
            list(exec_argv(egress_script(targets), 0)),
            capture_output=True, timeout=30, check=True,
        )  # fmt: skip
    code, text = parse_exit(strip_start(done.stdout.decode()))
    verdict = egress_verdict(code, text, targets)
    assert verdict.startswith(
        f"OPEN: {targets[0]} CONNECTED; {targets[1]} no connection"
    )


def _run_egress_script(targets):
    done = subprocess.run(
        list(exec_argv(egress_script(targets), 0)),
        capture_output=True, timeout=30, check=True,
    )  # fmt: skip
    code, text = parse_exit(strip_start(done.stdout.decode()))
    return egress_verdict(code, text, targets)


def _not_executable(tmp_path):
    path = tmp_path / "python3"
    path.write_text("#!/bin/sh\nexit 126\n")
    path.chmod(0o755)
    return str(path)


@pytest.mark.skipif(
    not (os.path.exists("/usr/bin/python3") and os.path.exists("/usr/bin/timeout"))
    or not os.path.exists("/bin/sh"),
    reason="needs /bin/sh, /usr/bin/python3 and /usr/bin/timeout",
)
@pytest.mark.parametrize("broken", ["no timeout binary", "interpreter cannot run"])
def test_an_attempt_that_never_ran_is_not_reported_as_no_connection(
    broken, tmp_path, monkeypatch
):
    """Locally, against a listening 127.0.0.1 port: when the connect
    attempt itself cannot start, nothing shows the port is unreachable."""
    import atlas_reviewer.runner as runner_module

    if broken == "no timeout binary":
        monkeypatch.setattr(
            runner_module,
            "bounded",
            lambda command, seconds: f"/nonexistent/timeout {seconds} {command}",
        )
    else:
        monkeypatch.setattr(runner_module, "SYSTEM_PYTHON", _not_executable(tmp_path))
    with socket.socket() as listening:
        listening.bind(("127.0.0.1", 0))
        listening.listen()
        target = f"127.0.0.1:{listening.getsockname()[1]}"
        verdict = _run_egress_script((target,))
    assert verdict.startswith("UNVERIFIED: ")
    assert "no connection" not in verdict


def test_probe_runner_still_destroys_when_the_policy_is_wrong():
    api = FakeSprites(policy_read_back={"rules": []})
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.report.status is RunnerStatus.FAILED
    assert outcome.available == {}
    assert "exec" not in ops(api)
    assert api.live_names() == ()


def test_runner_names_are_prefixed_and_unique():
    clock = FakeClock()
    assert runner_name(clock, lambda n: "ab" * n) == "cqa-rev-20261106-230000-ababab"
    assert runner_name(clock) != runner_name(clock)


def test_an_event_runner_name_is_the_same_for_one_commit_and_differs_otherwise():
    sha = "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4"
    event = PrEvent("example-org/example-app", 42, sha)
    name = event_runner_name(event)
    assert re.fullmatch(r"cqa-rev-pr42-3f6c1e9b2a7d-[0-9a-f]{8}", name)
    assert event_runner_name(PrEvent("example-org/example-app", 42, sha)) == name
    others = {
        event_runner_name(PrEvent("example-org/fork-app", 42, sha)),
        event_runner_name(PrEvent("example-org/example-app", 43, sha)),
        event_runner_name(PrEvent("example-org/example-app", 42, "0" * 40)),
    }
    assert name not in others
    assert len(others) == 3


def exec_timeouts(api):
    execs = [c for c in api.calls if c[0] == "exec"]
    return dict(zip((c[2] for c in execs), api.timeouts_seen, strict=True))


def test_the_upload_write_rides_the_client_window_and_its_digest_the_probe_budget():
    """The fs/write upload is a control-plane call at the client's own
    window, never the 300s exec budget; the exec beside it -- the digest
    read-back -- is budgeted like the other probes."""
    api = FakeSprites(rules=OK_RULES)
    run(api, deadline_s=600.0)
    assert [c for c in api.calls if c[0] == "write_file"]
    (timeout,) = [t for s, t in exec_timeouts(api).items() if "sha256sum" in s]
    assert timeout == PROBE_BUDGET_S


def test_the_digest_gate_is_capped_by_the_remaining_review_deadline():
    api = FakeSprites(rules=OK_RULES)
    run(api, deadline_s=45.0)
    (timeout,) = [t for s, t in exec_timeouts(api).items() if "sha256sum" in s]
    assert 30.0 < timeout < PROBE_BUDGET_S


@pytest.mark.parametrize(
    "archive,limits,reason",
    [
        (
            source_tarball({"zeros": b"\0" * (2 * 1024 * 1024)}),
            UnpackLimits(max_bytes=1024 * 1024),
            (
                "source archive unpacks to over 1048576 bytes (at least 2097152); "
                "not unpacked; no runner was created"
            ),
        ),
        (
            source_tarball({f"f{i}": b"" for i in range(3)}),
            UnpackLimits(max_members=2),
            "source archive has over 2 members; not unpacked; no runner was created",
        ),
        (
            b"tarball-bytes",
            UnpackLimits(),
            (
                "source archive is not a readable gzip tar: BadGzipFile; "
                "no runner was created"
            ),
        ),
    ],
)
def test_an_archive_that_would_unpack_past_a_cap_is_refused_before_any_sprite(
    archive, limits, reason
):
    api, ledger = FakeSprites(rules=OK_RULES), MemoryLedger()
    telemetry = Telemetry(FakeClock())
    outcome = run_disposable(
        api, ledger, RunnerJob(archive, TOOLS, unpack=limits), name=NAME,
        deadline_s=60.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert (outcome.report.status, outcome.report.cleanup) == (
        RunnerStatus.FAILED,
        CleanupStatus.NOT_CREATED,
    )
    assert outcome.report.note == reason
    assert (api.calls, ledger.pending()) == ([], ())


def test_an_archive_over_the_archive_cap_is_refused_before_any_sprite_exists():
    """The cap is the limits object's own (`max_archive_bytes`), not the
    exec request's stdin limit the old upload rode under: a default-capped
    check refuses at 128 MiB, and the same check with a lowered limits
    object refuses at that cap, naming it."""
    api, ledger = FakeSprites(rules=OK_RULES), MemoryLedger()
    too_big = b"x" * (DEFAULT_ARCHIVE_BYTES + 1)
    telemetry = Telemetry(FakeClock())
    outcome = run_disposable(
        api, ledger, RunnerJob(too_big, TOOLS), name=NAME, deadline_s=60.0,
        clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert outcome.report.cleanup is CleanupStatus.NOT_CREATED
    assert outcome.report.note == (
        f"source archive is {DEFAULT_ARCHIVE_BYTES + 1} bytes, over the "
        f"{DEFAULT_ARCHIVE_BYTES}-byte "
        "upload limit; no runner was created"
    )
    assert outcome.results == ()
    assert api.calls == []
    assert ledger.pending() == ()
    events = [(e.phase, e.step, e.status) for e in telemetry.events]
    assert events == [("upload", "size check", "error")]


def test_an_archive_over_a_configured_cap_is_refused_at_that_cap():
    """The operator's `ATLAS_MAX_ARCHIVE_BYTES` rides the limits object
    (`source_limits`), so the runner's own check refuses at the
    configured cap, not only at the default: the raise is real end to
    end, and a lowered one narrows the same way."""
    api, ledger = FakeSprites(rules=OK_RULES), MemoryLedger()
    too_big = b"x" * 11
    outcome = run_disposable(
        api, ledger, RunnerJob(
            too_big, TOOLS, unpack=UnpackLimits(max_archive_bytes=10)
        ),
        name=NAME, deadline_s=60.0, clock=FakeClock(),
    )  # fmt: skip
    assert outcome.report.note == (
        "source archive is 11 bytes, over the 10-byte upload limit; "
        "no runner was created"
    )
    assert api.calls == []


def test_the_chunked_fallback_does_not_wait_for_a_stdin_eof():
    api = chunked_only(FakeSprites(rules=OK_RULES))
    run(api)
    (script,) = [s for s in exec_timeouts(api) if "cat > " in s]
    assert f"head -c {len(SOURCE_TARBALL)} | {{ cat > " in script


def test_the_fallback_refuses_an_archive_its_deadline_cannot_chunk(monkeypatch):
    """The fallback's feasibility gate: an archive whose chunk count
    cannot fit the run's remaining deadline at the floor per-exec cost is
    refused before any chunk is sent, naming the size, the chunk count
    and the bound -- hundreds of doomed exchanges the deadline would
    eventually stop anyway is not a transfer."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = chunked_only(FakeSprites(rules=OK_RULES))
    payload = _pattern_bytes(UPLOAD_CHUNK_BYTES * 4)

    def body(session):
        session.upload(payload, "/tmp/one-shot", "source upload")
        return "uploaded"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=1.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.FAILED
    assert "chunk execs" in report.note
    assert not [c for c in api.calls if c[0] == "exec" and "cat" in c[2]]


def test_the_fallback_admits_an_archive_its_deadline_can_chunk(monkeypatch):
    """The gate is the deadline's, not a fixed size: the same archive
    refusal clears once the run has the time the chunk count's floor
    cost needs."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = chunked_only(FakeSprites(rules=OK_RULES))
    payload = _pattern_bytes(UPLOAD_CHUNK_BYTES * 4)

    def body(session):
        session.upload(payload, "/tmp/one-shot", "source upload")
        return "uploaded"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=600.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.COMPLETED
    chunk_execs = [c for c in api.calls if c[0] == "exec" and "cat" in c[2]]
    assert len(chunk_execs) == 4


def test_the_fallback_streams_its_chunks_off_the_archive():
    """The chunks are sliced per exec, never materialized as a second
    whole-archive list: the upload of an archive at the ceiling holds the
    bytes once. Pinned on the slice arithmetic -- the chunk count is the
    ceiling of the size over the chunk size, and the last chunk carries
    the remainder -- which the old list build also satisfied but a
    whole-archive copy does not need to exist for."""
    api = chunked_only(FakeSprites(rules=OK_RULES))
    payload = _pattern_bytes(UPLOAD_CHUNK_BYTES * 3 + 137)

    def body(session):
        session.upload(payload, "/tmp/one-shot", "source upload")
        return "uploaded"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=600.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.COMPLETED
    sizes = [len(c) for c in api.stdin_seen if c]
    assert sizes == [UPLOAD_CHUNK_BYTES] * 3 + [137]


@dataclass
class TruncatingExec(FakeSprites):
    """The live exec behavior the 2026-11-30 Stage 1 parity run measured:
    a body between `low` and `high` bytes arrives truncated to `keep`
    bytes; smaller and larger bodies arrive whole."""

    low: int = 67_000
    high: int = 400_000
    keep: int = 68_200

    def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
        if self.low <= len(stdin) <= self.high:
            stdin = stdin[: self.keep]
        return super().exec(name, argv, stdin, timeout_s, first_byte_s)


def test_the_truncating_fake_reproduces_the_live_truncation():
    """The fake the upload tests lean on really does shorten a whole-window
    body carried by one exec, the shape the old single-exec upload used."""
    api = TruncatingExec()
    api.create(NAME)
    script = "cat > /tmp/one-shot && wc -c < /tmp/one-shot"
    raw = api.exec(NAME, exec_argv(script, 75_200), _pattern_bytes(75_200), 30.0)
    code, text = parse_exit(strip_start(decode_exec_output(raw)))
    assert (code, text) == (0, "68200")


def test_a_body_in_the_live_truncation_window_uploads_whole_in_chunks():
    """The fallback (`_upload_chunked`) chunks a body under the truncation
    window's floor (`UPLOAD_CHUNK_BYTES` per exec) and confirms every
    append's running total, so a setup file the old single-exec upload
    truncated lands whole, whatever size the window cuts at."""
    api = chunked_only(TruncatingExec(rules=OK_RULES))
    sizes = (75_200, 200_000)
    read_back: list[int] = []

    def body(session):
        for n, size in enumerate(sizes, start=1):
            path = f"/tmp/atlas-upload-check-{n}"
            session.upload(_pattern_bytes(size), path, f"upload check {size} bytes")
            code, text = session.exec("read back", f"wc -c < {path}")
            assert code == 0
            read_back.append(int(text))
        return "uploaded"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=600.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.COMPLETED
    assert read_back == list(sizes)
    assert all(len(s) <= UPLOAD_CHUNK_BYTES for s in api.stdin_seen)
    uploads = [c[2] for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert sum("cat > " in s for s in uploads) == len(sizes)
    assert sum("cat >> " in s for s in uploads) == len(uploads) - len(sizes)


def test_the_probe_uploads_cover_the_short_chunk_class():
    """#929's short chunk died at 1,372,696 of 1,408,000 bytes -- chunk 22
    of a 64,000-byte-chunked upload -- which the 75 KB and 200 KB payloads
    could never reach. The 3 MiB and 8 MiB payloads put that class in the
    probe, on the fake, instead of in a live or paid review."""
    assert UPLOAD_CHECK_BYTES == (75_200, 200_000, 3 * 1024 * 1024, 8 * 1024 * 1024)
    assert max(UPLOAD_CHECK_BYTES) // UPLOAD_CHUNK_BYTES > 22


def test_the_probe_uploads_the_truncation_window_payloads_whole():
    """The protocol probe carries the payload sizes the live exec truncated
    through `_upload` itself, so this class fails in the probe and not in
    a paid run; against the fs/write upload the plain fake reports every
    write whole and digest-verified, one write and one digest read-back
    per payload."""
    api = FakeSprites(rules=OK_RULES)
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.upload_check == (
        "ok: uploaded 75200, 200000, 3145728 and 8388608 bytes"
    )
    assert outcome.report.status is RunnerStatus.COMPLETED
    writes = [c[2] for c in api.calls if c[0] == "write_file"]
    assert len(writes) == len(UPLOAD_CHECK_BYTES)
    digests = [c[2] for c in api.calls if c[0] == "exec" and "sha256sum" in c[2]]
    assert len(digests) == len(UPLOAD_CHECK_BYTES)


@dataclass
class TruncatingWrite(FakeSprites):
    """The live write behavior the digest gate exists for (the Sprites
    docs' own 503 `control_plane_unavailable` note): the write answers
    success but the guest holds fewer bytes than were sent -- a partial
    write the response alone would pass. The fake stores the truncated
    body and reports its size, so both the reported size and the digest
    read-back see the shortfall."""

    keep: int = 60_000

    def write_file(self, name, path, data, timeout_s=None):
        return super().write_file(name, path, data[: self.keep])


def test_the_probe_fails_when_an_upload_lands_short(monkeypatch):
    """A write whose bytes the guest does not hold is caught by the digest
    gate -- a probe failure naming the payload, not a completed probe.
    The whole file is rewritten and verified again, bounded, before the
    failure is declared."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    api = TruncatingWrite()
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=600, clock=clock
    )
    assert outcome.upload_check.startswith("FAILED uploading 75200 bytes")
    assert "the guest does not hold the bytes sent after 4 whole-file writes" in (
        outcome.upload_check
    )
    assert outcome.report.status is RunnerStatus.COMPLETED
    # The gate rewrote the whole file its budget allows before giving up:
    # four writes of the same payload, each followed by a digest read-back.
    first_payload_writes = [
        c for c in api.calls if c[0] == "write_file" and c[2].endswith("-1")
    ]
    assert len(first_payload_writes) == UPLOAD_WRITE_RETRIES + 1


def test_a_failed_write_is_retried_whole_and_then_fails_closed(monkeypatch):
    """A transport failure on the write is a verdict loss the digest gate
    makes safe to retry: every failed attempt is recorded with its
    evidence, the rewrites are bounded, and an upload that still cannot be
    verified fails the run closed -- which still destroys the runner."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)

    class WriteDies(FakeSprites):
        def write_file(self, name, path, data, timeout_s=None):
            raise BoundaryError(
                f"Sprites HTTP 502 for PUT https://api.sprites.dev/v1/sprites/"
                f"{name}/fs/write"
            )

    api = WriteDies(rules=OK_RULES)
    telemetry = Telemetry(clock, scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert "Sprites HTTP 502" in outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    retries = [e for e in telemetry.events if e.step == "write retried"]
    assert len(retries) == UPLOAD_WRITE_RETRIES
    assert all("502" in e.error for e in retries)


def test_a_write_refusal_is_attempted_once_and_fails_the_upload():
    """A 4xx refusal of the write itself is an answer, not a lost one: no
    retry, no rewrite, one write attempt and the failure named."""

    class WriteRefused(FakeSprites):
        def write_file(self, name, path, data, timeout_s=None):
            raise RefusedError(
                f"Sprites HTTP 403 for PUT https://api.sprites.dev/v1/sprites/"
                f"{name}/fs/write"
            )

    api = WriteRefused(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert "403" in outcome.report.note
    assert not [e for e in telemetry.events if e.step == "write retried"]


def test_a_missing_file_after_a_write_is_rewritten_and_verified(monkeypatch):
    """The write answered success but left no file -- the `sha256sum`
    exit 1 a missing file gives: the same whole-file attempt budget
    applies, the file is rewritten and read again, and the upload
    succeeds on the retry instead of failing after a single write."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    reads = {"n": 0}

    class VanishingDigest(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "sha256sum" in argv[-1]:
                reads["n"] += 1
                if reads["n"] == 1:
                    return b"\x01__ATLAS_START__\n__ATLAS_EXIT__=1\n\x03\x00"
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = VanishingDigest(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert reads["n"] == 2
    assert len([c for c in api.calls if c[0] == "write_file"]) == 2
    (failed,) = [e for e in telemetry.events if e.step == "digest read failed"]
    assert failed.fields["attempt"] == 1
    assert "exit 1" in failed.error


def test_an_unreadable_digest_exhausting_the_budget_fails_closed(monkeypatch):
    """A digest read-back that answers but never produces a digest is the
    retryable shape too: every rewrite is attempted, each read is on the
    record, and the exhaustion fails closed -- the upload is never passed
    along as written."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class GarbageDigest(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "sha256sum" in argv[-1]:
                self._record("exec", name, argv[-1])
                return b"\x01__ATLAS_START__\nnot a digest\n__ATLAS_EXIT__=0\n\x03\x00"
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = GarbageDigest(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert (
        "the guest does not hold the bytes sent after 4 whole-file writes"
        in outcome.report.note
    )
    # The exhaustion names the last read's own failure, so the note says
    # why no write verified and not only that none did.
    assert (
        "; the last digest read: source upload: the digest read-back failed"
        in outcome.report.note
    )
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    reads = [e for e in telemetry.events if e.step == "digest read failed"]
    assert [e.fields["attempt"] for e in reads] == [1, 2, 3, 4]
    assert len([c for c in api.calls if c[0] == "write_file"]) == 4


def test_a_digest_readback_refusal_stays_terminal(monkeypatch):
    """A 4xx refusal on the digest read-back is an answer, not a lost
    one: the upload fails at once -- one write attempt, no rewrite, no
    digest-read-failed record."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class RefusingDigest(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "sha256sum" in argv[-1]:
                self._record("exec", name, argv[-1])
                raise RefusedError(
                    f"Sprites HTTP 403 for POST https://api.sprites.dev/v1/sprites/"
                    f"{name}/exec"
                )
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = RefusingDigest(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert "403" in outcome.report.note
    assert len([c for c in api.calls if c[0] == "write_file"]) == 1
    assert not [e for e in telemetry.events if e.step == "digest read failed"]


def test_the_chunked_fallback_quotes_the_paths_it_builds(monkeypatch):
    """The fallback's scripts run under `/bin/sh -c`, so the builder
    quotes the controller's path: a path with a space is one file, the
    upload lands whole with its count confirmed and its digest verified,
    and the read-back finds it under the same raw path."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = chunked_only(FakeSprites(rules=OK_RULES))
    telemetry = Telemetry(FakeClock())
    payload = _pattern_bytes(UPLOAD_CHUNK_BYTES * 2 + 100)
    path = "/tmp/atlas-upload dir with space.tar"

    seen: dict[str, bytes] = {}

    def body(session):
        session.upload(payload, path, "space-path upload")
        code, text = session.exec("read back", f"wc -c < {shlex.quote(path)}")
        assert code == 0
        assert int(text) == len(payload)
        # The fake's guest holds the file under its raw path, read before
        # the run's destroy takes the sprite away.
        seen.update(api._get(NAME).files)
        return "uploaded"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=600.0,
        clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    (span,) = [
        e
        for e in telemetry.events
        if e.phase == "upload" and e.step.endswith("tarball") and e.status == "ok"
    ]
    assert span.fields["runner_received"] == len(payload)
    assert span.fields["digest"] == "verified"
    assert seen[path] == payload


def test_the_fake_removes_a_quoted_path_from_its_file_model(monkeypatch):
    """The fake's `rm -f` answer unquotes the path the way its read-backs
    do: a file written under a path with a space is gone from the fake's
    guest after the quoted `rm -f` exec. A handler that pops the quoted
    token as the key leaves the file in place, and the model would then
    answer a later read-back from a file the guest no longer holds."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = FakeSprites(rules=OK_RULES)
    path = "/tmp/atlas-upload dir with space.tar"

    seen: list[bool] = []

    def body(session):
        session.upload(b"payload", path, "space-path upload")
        seen.append(path in api._get(NAME).files)
        code, _ = session.exec("removal", f"rm -f {shlex.quote(path)}")
        assert code == 0
        seen.append(path in api._get(NAME).files)
        return "removed"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=600.0,
        clock=FakeClock(), telemetry=Telemetry(FakeClock()),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert seen == [True, False]


def test_a_404_from_the_digest_readback_is_not_a_fallback_trigger(monkeypatch):
    """Only the write call's own route answer (404/405) sends an upload to
    the chunked fallback: a 404 from the digest read-back -- a Sprite gone
    between the write and its gate -- is the upload's failure, with no
    wasted chunked re-upload and no false `fs/write unavailable`
    telemetry."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class DigestVanishes(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "sha256sum" in argv[-1]:
                self._record("exec", name, argv[-1])
                raise NotFoundError(
                    f"Sprites HTTP 404 for POST https://api.sprites.dev/v1/sprites/"
                    f"{name}/exec"
                )
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = DigestVanishes(rules=OK_RULES)
    telemetry = Telemetry(FakeClock(), scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert "404" in outcome.report.note
    assert not [e for e in telemetry.events if e.step == "fs/write unavailable"]
    assert not [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]


def test_the_chunked_fallback_verifies_the_bytes_it_landed(monkeypatch):
    """The fallback verifies like the write path does: a `sha256sum`
    read-back against the digest of the bytes sent, so a file whose byte
    COUNT came back right but whose content was corrupted fails closed --
    the count alone was never the verification."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class CorruptsAfterCounting(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)
            if "cat >" in argv[-1] and "wc -c" in argv[-1]:
                # The count came back right; the file is corrupted after
                # it, the shape the count cannot see and the digest can.
                sprite = self._get(name)
                target = _UPLOAD_RE.search(argv[-1]).group(2)
                held = bytearray(sprite.files[target])
                held[0] ^= 0xFF
                sprite.files[target] = bytes(held)
            return raw

    api = chunked_only(CorruptsAfterCounting(rules=OK_RULES))
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "sha256sum read" in outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_stdin_roundtrip_reports_a_short_read_as_a_mismatch():
    class ShortReads(FakeSprites):
        def _answer(self, script, stdin):
            if "{ wc -c" in script:
                return "1048576", 0
            return super()._answer(script, stdin)

    outcome = probe_runner(
        ShortReads(), MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.stdin_check.startswith("MISMATCH: sent 3145728 bytes")
    assert "received 1048576" in outcome.stdin_check
    assert outcome.report.status is RunnerStatus.COMPLETED


def test_stdin_roundtrip_transport_failure_is_reported_not_fatal_to_the_probe(
    monkeypatch,
):
    # The raising exec is idempotent, so the verdict schedule retries it;
    # its waits are not this test's subject.
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class StdinTimesOut(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if stdin:
                raise BoundaryError("The read operation timed out")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    outcome = probe_runner(
        StdinTimesOut(),
        MemoryLedger(),
        TOOLS,
        name=NAME,
        deadline_s=60,
        clock=FakeClock(),
    )
    assert "FAILED sending 3145728 bytes" in outcome.stdin_check
    assert "read operation timed out" in outcome.stdin_check
    assert outcome.available == {"ruff": True, "shellcheck": True}
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_default_tools_are_limited_to_what_the_runner_image_is_known_to_have():
    from atlas_reviewer.runner import DEFAULT_TOOLS

    assert [t.binary for t in DEFAULT_TOOLS] == ["python3"]


# --- lifecycle telemetry ----------------------------------------------------


def run_traced(api, clock=None, deadline_s=600.0, tools=TOOLS):
    telemetry = Telemetry(clock or FakeClock())
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, tools), name=NAME,
        deadline_s=deadline_s, clock=clock or FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    return outcome, telemetry.events


def test_every_lifecycle_phase_is_recorded_in_order():
    _, events = run_traced(FakeSprites(rules=OK_RULES))
    assert [(e.phase, e.step) for e in events] == [
        ("ledger", "record runner name"),
        ("create", "create sprite"),
        ("egress", "set deny-all"),
        ("egress", "read back"),
        ("resources", "memory limit"),
        ("exec", "tool check"),
        ("tool check", "availability"),
        ("exec", "source upload (digest)"),
        ("upload", f"{len(SOURCE_TARBALL)}-byte tarball"),
        # Each detached exec holds its Sprite awake: the socket is probed
        # once for the run, and every detached exec creates its hold
        # before its launch and deletes it after its completion poll.
        ("exec", "task socket probe"),
        ("exec", "task hold"),
        ("exec", "source unpack (launch)"),
        ("exec", "source unpack (detached)"),
        ("exec", "task hold"),
        ("unpack", "tar -xzf"),
        ("exec", "source archive removal"),
        ("exec", "task hold"),
        ("exec", "ruff version (launch)"),
        ("exec", "ruff version (detached)"),
        ("exec", "task hold"),
        ("exec", "task hold"),
        ("exec", "ruff run (launch)"),
        ("exec", "ruff run (detached)"),
        ("exec", "task hold"),
        ("tool", "ruff"),
        ("exec", "task hold"),
        ("exec", "shellcheck version (launch)"),
        ("exec", "shellcheck version (detached)"),
        ("exec", "task hold"),
        ("tool", "shellcheck"),
        ("destroy", "delete attempt 1"),
        ("verify", "existence check"),
        ("destroy", "outcome"),
    ]
    assert all(e.status == "ok" for e in events)
    by_step = {(e.phase, e.step): e.fields for e in events}
    assert by_step[("egress", "read back")] == {"deny_all": True}
    assert by_step[("upload", f"{len(SOURCE_TARBALL)}-byte tarball")] == {
        "bytes": len(SOURCE_TARBALL),
        "runner_received": len(SOURCE_TARBALL),
        "digest": "verified",
    }
    assert by_step[("tool", "ruff")]["exit_status"] == 1
    assert by_step[("verify", "existence check")] == {
        "trigger": "final",
        "present": False,
    }
    assert by_step[("destroy", "outcome")] == {
        "trigger": "final",
        "cleanup": "destroyed (verified absent)",
    }


def test_each_exec_records_purpose_timeouts_bytes_frames_and_exit():
    _, events = run_traced(FakeSprites(rules=OK_RULES))
    execs = {e.step: e.fields for e in events if e.phase == "exec"}
    digest = execs["source upload (digest)"]
    assert digest["purpose"] == "source upload (digest)"
    assert digest["timeout_s"] == PROBE_BUDGET_S
    assert digest["bytes_sent"] == 0
    assert digest["bytes_received"] > 0
    assert digest["frames_seen"] == "0x01:1"
    assert digest["exit_status"] == 0
    assert execs["tool check"]["timeout_s"] == PROBE_BUDGET_S
    launch = execs["source unpack (launch)"]
    assert launch["timeout_s"] == DETACHED_POLL_BUDGET_S
    assert launch["bytes_sent"] == 0
    assert execs["ruff run (detached)"]["exit_status"] == 1


def test_a_long_tool_run_is_launched_and_polled_not_held_in_band(monkeypatch):
    """The exec whose budget sits past the gateway window never holds one
    request open for its whole run: the launcher returns at once, the
    polls read the exit marker, and the completion record carries the
    wait and the exit status."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = FakeSprites(rules=OK_RULES, detached_polls=2)
    outcome, events = run_traced(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    launches = [
        s
        for s in (c[2] for c in api.calls if c[0] == "exec")
        if "atlas-detach-launch" in s
    ]
    polls = [
        s
        for s in (c[2] for c in api.calls if c[0] == "exec")
        if "atlas-detach-poll" in s
    ]
    # The unpack and each of ruff's two execs are past the window; the
    # shellcheck version exec is too. Each waits out two polls before
    # its third reads the exit marker.
    assert len(launches) == 4 and len(polls) == 12
    detached = [e for e in events if e.step.endswith("(detached)")]
    assert len(detached) == 4
    assert all(e.fields["polls"] == 2 for e in detached)
    assert detached[-1].fields["exit_status"] == 127
    # Every detached request stays inside the window: the launches and
    # the polls carry the detached budget, never the tool's own.
    timeouts = {
        c[2]: t
        for c, t in zip([c for c in api.calls if c[0] == "exec"], api.timeouts_seen)
    }
    assert all(
        timeouts[c[2]] <= DETACHED_POLL_BUDGET_S
        for c in api.calls
        if c[0] == "exec"
        and ("atlas-detach-launch" in c[2] or "atlas-detach-poll" in c[2])
    )


def _lost_polls(clock, failure, times):
    """A fake whose first `times` polls of the `tests` command take their
    whole window and then raise `failure`; the clock moves by the waits the
    runner takes, too."""

    class LostPolls(FakeSprites):
        polls = 0

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if DETACHED_POLL_TAG in argv[-1]:
                self.polls += 1
                if self.polls <= times:
                    clock.advance(timeout_s)
                    raise failure
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    return LostPolls(rules=(ExecRule("run-the-tests", "3 passed", 0),))


def _run_long_command(monkeypatch, clock, api):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    telemetry, seen = Telemetry(clock), []
    report = run_session(
        api, MemoryLedger(),
        lambda s: seen.append(s.exec("tests", "run-the-tests", budget_s=600.0)) or "ran",
        name=NAME, deadline_s=3600.0, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    missed = [e for e in telemetry.events if e.step == "tests (poll unanswered)"]
    return report, seen, missed


@pytest.mark.parametrize(
    "failure",
    [
        StreamTimeoutError("no output frame", first_byte=True),
        StreamTimeoutError("cut", b"\x01" + START_MARKER.encode() + b"\n"),
        TransportTimeoutError("The read operation timed out"),
    ],
    ids=["silent", "start-marker-only", "socket"],
)
def test_an_unanswered_poll_is_not_the_commands_failure(monkeypatch, failure):
    """The command goes on while a poll goes unanswered, and may be what
    starved it: the next poll reads the result (#1459)."""
    clock = FakeClock()
    api = _lost_polls(clock, failure, 2)
    report, seen, missed = _run_long_command(monkeypatch, clock, api)
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert seen == [(0, "3 passed")]
    assert api.polls == 3
    assert [(e.status, e.fields["polls"]) for e in missed] == [(ERROR, 1), (ERROR, 2)]


def test_polls_that_are_never_answered_end_with_the_commands_budget(monkeypatch):
    clock = FakeClock()
    silent = StreamTimeoutError("no output frame", first_byte=True)
    api = _lost_polls(clock, silent, 10**9)
    report, seen, _ = _run_long_command(monkeypatch, clock, api)
    assert report.status is RunnerStatus.FAILED
    assert seen == []
    assert "never wrote its exit marker within its 600s budget" in report.note
    assert 600.0 <= clock.monotonic() < 700.0


@pytest.mark.parametrize(
    "failure",
    [
        RefusedError("Sprites HTTP 403 for POST"),
        StreamTimeoutError("the body stalled", response_status=403),
        StreamTimeoutError(
            "cut", b"\x01" + f"{START_MARKER}\n{DETACHED_RC_TAG}0\nhalf an".encode()
        ),
    ],
    ids=["4xx", "stalled-4xx", "stalled-in-the-result"],
)
def test_a_poll_that_was_answered_fails_the_command_at_once(monkeypatch, failure):
    clock = FakeClock()
    api = _lost_polls(clock, failure, 10**9)
    report, seen, _ = _run_long_command(monkeypatch, clock, api)
    assert report.status is RunnerStatus.FAILED
    assert seen == []
    assert api.polls == 1


def test_a_long_poll_ends_by_the_clock_in_a_busy_guest(tmp_path):
    """The generated script, in a guest where each turn of its loop costs
    four times its sleep: a wait counted in turns would last 12 s, past the
    poll's own window (#1459)."""
    from atlas_reviewer.runner import _detached_poll_script

    (tmp_path / "started").write_text("started\n")
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "sleep").write_text("#!/bin/sh\nexec /bin/sleep 0.4\n")
    (stubs / "sleep").chmod(0o755)
    began = time.monotonic()
    done = subprocess.run(
        ["/bin/sh", "-c", _detached_poll_script(str(tmp_path), wait_s=3.0)],
        env={"PATH": f"{stubs}:/usr/bin:/bin"}, capture_output=True, text=True,
        check=True, timeout=60,
    )  # fmt: skip
    assert done.stdout.strip() == DETACHED_WAIT_TAG
    assert 1.5 < time.monotonic() - began < 6.0


def test_a_detached_launch_that_ran_before_its_500_is_not_duplicated(monkeypatch):
    """The launcher is guarded by its started-marker: a 500 that answered
    after the server ran it is indistinguishable from one that answered
    before, and the re-sent launch must find the marker and do nothing --
    one background copy, one answer."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class LostLaunch(FakeSprites):
        left = 1

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "atlas-detach-launch" in argv[-1] and LostLaunch.left > 0:
                LostLaunch.left -= 1
                # The server ran the launcher before the failure: the
                # started-marker exists when the re-sent launch arrives.
                # (FakeSprites.exec records the call itself.)
                FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)
                raise _exec_500()
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = LostLaunch(rules=OK_RULES)
    outcome, _ = run_traced(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    # The first detached step's launch went out twice -- the lost one and
    # its re-send -- and the second step's once.
    launch_counts = Counter(
        c[2].split("atlas-detach-launch ")[1].split()[0].rsplit("-", 1)[-1]
        for c in api.calls
        if c[0] == "exec" and "atlas-detach-launch" in c[2]
    )
    assert sorted(launch_counts.values()) == [1, 1, 1, 2]


def test_a_detached_launch_that_never_landed_is_re_sent_bounded(monkeypatch):
    """A poll that proves not even the started-marker landed authorizes a
    re-sent launch; past the bound it is a failure, not a loop."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class VanishingLaunch(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "atlas-detach-launch" in argv[-1]:
                raw = FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)
                for sprite in self._sprites.values():
                    sprite.detached.clear()
                return raw
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = VanishingLaunch(rules=OK_RULES)
    outcome, _ = run_traced(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "never started" in outcome.report.note
    launches = [
        c for c in api.calls if c[0] == "exec" and "atlas-detach-launch" in c[2]
    ]
    assert len(launches) == DETACHED_RELAUNCH_MAX + 1


def test_an_exec_that_carries_stdin_never_detaches():
    """The background copy could not be fed: the fallback's chunk execs,
    stdin included however long their budget, run in-band."""
    api = chunked_only(FakeSprites(rules=OK_RULES))
    run(api)
    uploads = [c[2] for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert uploads and all("atlas-detach-launch" not in s for s in uploads)


def test_the_unpack_starts_from_a_fresh_target():
    """The extract is retryable -- a verdict loss on it is re-sent -- and
    the re-run rebuilds instead of layering: the script starts by
    removing its own work directory, so a half-extracted tree can never
    survive into the tools."""
    api = FakeSprites(rules=OK_RULES)
    run(api)
    launches = [
        c[2] for c in api.calls if c[0] == "exec" and "atlas-detach-launch" in c[2]
    ]
    unpack = next(s for s in launches if "tar -xzf" in s)
    assert unpack.index("rm -rf /work") < unpack.index("tar -xzf")


# ----------------------------------------------- the detached exec's hold


def _hold_ops(api):
    """The hold traffic a run carried, decoded from the hold execs'
    scripts in order: `(method, task name)` per hold call. The hold's
    name only exists inside the script's encoded program, so the decode
    is how a fake-backed test sees it."""
    return [
        call
        for c in api.calls
        if c[0] == "exec"
        for call in [hold_call(c[2])]
        if call is not None
    ]


def _scripts(api):
    return [c[2] for c in api.calls if c[0] == "exec"]


def test_a_detached_exec_runs_under_its_own_hold():
    """A detached command's background copy has no activity of its own
    and the polls that wait for it are quiet execs, so each detached
    exec holds its Sprite awake: the socket is probed once for the run,
    each exec creates its own hold before its launch and deletes it
    after its completion poll, and no lens-shaped hold is created here
    -- that one is the coordinator's."""
    api = FakeSprites(rules=OK_RULES, detached_polls=1)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    scripts = _scripts(api)
    assert len([s for s in scripts if HOLD_SOCKET_TAG in s]) == 1
    hold_at = [i for i, s in enumerate(scripts) if "atlas-task-hold" in s]
    launch_at = [i for i, s in enumerate(scripts) if "atlas-detach-launch" in s]
    poll_at = [i for i, s in enumerate(scripts) if "atlas-detach-poll" in s]
    holds = [op for op in _hold_ops(api) if op[1].startswith("atlas-exec-")]
    creates = [name for method, name in holds if method == "POST"]
    deletes = [name for method, name in holds if method == "DELETE"]
    assert creates and sorted(creates) == sorted(deletes)
    # One hold per detached exec: as many creates as launches, no name
    # shared between two execs.
    assert len(set(creates)) == len(creates) == len(launch_at)
    assert not [op for op in _hold_ops(api) if op[1].startswith("atlas-lens-")]
    # The hold exists before the launch that needs it and outlives the
    # poll that reads the result: the first hold exec precedes the first
    # launch and the last one follows the last poll.
    assert min(hold_at) < min(launch_at) and max(hold_at) > max(poll_at)


def test_the_hold_is_deleted_when_the_exec_fails_midway(monkeypatch):
    """Delete runs on the error path too: an exec whose machinery fails
    after its hold was created leaves none behind -- the next exec's
    hold, and the run's failure, are not held hostage by a leftover
    task."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class DiesHalfway(FakeSprites):
        creates = 0

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            decoded = hold_call(argv[-1])
            if decoded is not None and decoded[0] == "POST":
                DiesHalfway.creates += 1
            elif (
                decoded is None
                and DETACHED_POLL_TAG in argv[-1]
                and (DiesHalfway.creates >= 2)
            ):
                # A refusal the exec machinery does not retry, raised once
                # a second exec's hold already exists.
                raise BoundaryError("exec refused")
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = DiesHalfway(rules=OK_RULES, detached_polls=1)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "exec refused" in outcome.report.note
    holds = [op for op in _hold_ops(api) if op[1].startswith("atlas-exec-")]
    creates = sorted(name for method, name in holds if method == "POST")
    deletes = sorted(name for method, name in holds if method == "DELETE")
    # Two detached execs got as far as their launch; both holds are gone.
    assert len(creates) == 2 and creates == deletes


def test_the_hold_is_deleted_when_the_exec_times_out(monkeypatch):
    """Delete runs on the timeout path too: a detached command that
    never writes its exit marker runs out its budget, fails closed, and
    its hold is gone when it goes."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))

    class RunLosesMarker(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)
            if DETACHED_POLL_TAG in argv[-1]:
                return re.sub(rb"__ATLAS_DETACHED_RC__=\d+\n", b"", raw)
            return raw

    api = RunLosesMarker(rules=OK_RULES)
    outcome = run(api, clock=clock, deadline_s=600.0)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "never wrote its exit marker" in outcome.report.note
    holds = [op for op in _hold_ops(api) if op[1].startswith("atlas-exec-")]
    creates = sorted(name for method, name in holds if method == "POST")
    deletes = sorted(name for method, name in holds if method == "DELETE")
    assert creates and creates == deletes


def test_the_hold_refreshes_on_the_cadence_and_never_after_its_delete(monkeypatch):
    """The poll loop refreshes the hold at the cadence -- the loop is
    already running, so the refresh rides it -- and the decoded sequence
    runs create, the refreshes the cadence asks for, delete, nothing
    after. That no refresh can ever run after the release is the
    released-hold unit test's pin
    (`test_a_released_hold_never_refreshes_again`), not this one's: the
    in-loop refresh always runs just before the completing poll, so a
    post-release call here would never be due."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))
    api = FakeSprites(
        rules=(*OK_RULES, ExecRule("echo done", "done", 0)), detached_polls=13
    )

    def body(session):
        code, _text = session.exec("long call", "echo done", budget_s=300.0)
        assert code == 0
        return "done"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=2000.0, clock=clock
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    holds = [op for op in _hold_ops(api) if op[1].startswith("atlas-exec-")]
    methods = [method for method, _name in holds]
    assert len({name for _method, name in holds}) == 1
    # Thirteen 10-second polls span two refresh cadences: create, a
    # refresh every 60 fake seconds, delete -- in that order, nothing
    # after the delete.
    assert methods == ["POST", "PUT", "PUT", "DELETE"]


def test_a_hold_failure_fails_the_run_closed():
    """A Sprite whose task socket refuses the hold is one this runner
    cannot keep awake: the exec fails closed, the way the lens hold
    fails the lens, and the runner is destroyed verified."""
    api = FakeSprites(rules=OK_RULES, hold_exit=1)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "sprite task hold POST failed (exit 1)" in outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_a_failed_hold_delete_changes_no_outcome_and_is_recorded():
    """The release is best-effort by contract: a Sprite that refuses the
    delete leaves the exec's outcome standing, the run completes, and
    the failed release is recorded on the run -- every hold that was
    created still got its delete attempt, so none is silently skipped."""
    api = FakeSprites(rules=OK_RULES, hold_delete_exit=1)
    outcome, events = run_traced(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    failures = [
        e
        for e in events
        if e.phase == "keepalive" and e.step == "exec hold delete failed"
    ]
    assert failures
    assert all(
        e.status == "error" and "DELETE failed (exit 1)" in e.error for e in failures
    )
    holds = [op for op in _hold_ops(api) if op[1].startswith("atlas-exec-")]
    creates = sorted(name for method, name in holds if method == "POST")
    deletes = sorted(name for method, name in holds if method == "DELETE")
    assert creates and creates == deletes


def test_a_released_hold_never_refreshes_again():
    """Refresh-after-delete is impossible at the class, not merely
    discouraged: the Tasks PUT is an upsert, so a refresh that landed
    after the release would resurrect the hold the exec just let go of.
    `release` sets the flag before the delete, so not even a failed
    delete leaves a refresh able to run after it."""
    calls: list[str] = []

    class Recording:
        def create(self, name: str) -> None:
            calls.append("create")

        def refresh(self, name: str) -> None:
            calls.append("refresh")

        def delete(self, name: str) -> None:
            calls.append("delete")

    clock = FakeClock()
    hold = _ExecHold(
        _run_for_tests(api=FakeSprites(), name=NAME, clock=clock),
        "atlas-exec-abc",
    )
    hold._client = Recording()
    hold.release()
    clock.advance(REFRESH_S + 1)
    hold.refresh_due()
    hold.refresh_due()
    assert calls == ["delete"]


def test_a_refresh_that_fails_inside_the_grace_is_retried_not_fatal():
    """D1315: a refresh the control plane never answered is not a lapsed
    hold -- the exec carries on and the next poll refreshes again. Once
    the hold has gone HOLD_REFRESH_GRACE_S without a landed refresh, the
    failure is raised, as before."""
    outcomes = [BoundaryError("silent"), BoundaryError("silent"), None]
    calls: list[str] = []

    class Flaky:
        def create(self, name: str) -> None:
            calls.append("create")

        def refresh(self, name: str) -> None:
            calls.append("refresh")
            if (result := outcomes.pop(0)) is not None:
                raise result

        def delete(self, name: str) -> None:
            calls.append("delete")

    clock = FakeClock()
    hold = _ExecHold(
        _run_for_tests(api=FakeSprites(), name=NAME, clock=clock),
        "atlas-exec-abc",
    )
    hold._client = Flaky()
    hold._refreshed_at = clock.monotonic()
    clock.advance(REFRESH_S + 1)
    hold.refresh_due()  # fails, inside the grace: carried on
    hold.refresh_due()  # retried at once, fails again: still inside
    hold.refresh_due()  # lands
    assert calls == ["refresh", "refresh", "refresh"]
    clock.advance(REFRESH_S + 1)
    outcomes[:] = [BoundaryError("silent")]
    clock.advance(HOLD_REFRESH_GRACE_S)
    with pytest.raises(BoundaryError, match="silent"):
        hold.refresh_due()


def test_the_long_poll_wait_clamps_to_the_window_and_to_zero_at_its_end():
    """The clamp's arithmetic, direct: a window barely over the margin
    waits what is left, and a window the margin spends waits nothing at
    all -- the plain read whose next loop iteration raises the labeled
    budget failure."""
    clock = FakeClock()
    run = _run_for_tests(api=FakeSprites(), name=NAME, clock=clock, deadline_s=600.0)
    assert _long_poll_wait_s(run, 3.0) == DETACHED_LONG_POLL_MIN_WAIT_S
    assert _long_poll_wait_s(run, 2.0) == 0.0


def test_a_tail_long_poll_clamps_its_wait_to_its_window(monkeypatch):
    """A long poll's guest-side wait is the request's own effective
    window less the framing margin, not the fixed cap: as the exec's
    budget runs out the waits shrink with it and the last polls are
    plain reads, so the wait ends in the labeled budget failure -- never
    a request its own timeout cut mid-wait. The old fixed-cap shape
    asked the full wait of requests whose windows shrank past it."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))

    class RunLosesMarker(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)
            if DETACHED_POLL_TAG in argv[-1]:
                return re.sub(rb"__ATLAS_DETACHED_RC__=\d+\n", b"", raw)
            return raw

    api = RunLosesMarker(rules=OK_RULES, hold_socket_present=False)
    outcome = run(api, clock=clock, deadline_s=600.0)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "never wrote its exit marker" in outcome.report.note
    waited = [
        (
            int(re.search(r"-lt (\d+)", s).group(1)) / 10.0,
            timeout,
        )
        for s, timeout in zip(_scripts(api), api.timeouts_seen, strict=True)
        if DETACHED_LONG_POLL_TAG in s
    ]  # fmt: skip
    assert waited
    assert all(
        wait <= timeout - DETACHED_LONG_POLL_MARGIN_S for wait, timeout in waited
    )
    assert waited[-1][0] < DETACHED_LONG_POLL_WAIT_S


def test_a_first_frame_window_too_small_for_the_long_poll_fails_named(monkeypatch):
    """The fallback cannot honor a first-frame window that cannot hold
    its minimal wait -- the response's first byte may be the whole
    buffered answer, so a wait longer than the window would be cut, not
    answered -- and it refuses at once, naming the flag, instead of
    polling in a spin."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = FakeSprites(rules=OK_RULES, hold_socket_present=False)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), first_frame_s=1.0,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    assert "--first-frame-seconds" in outcome.report.note
    assert "long poll" in outcome.report.note


def test_a_guest_without_the_tasks_socket_long_polls_instead(monkeypatch):
    """The fallback: no hold can exist where the guest carries no Tasks
    socket, so the polls wait inside the guest -- up to the long-poll
    bound, still inside the gateway window -- and the in-flight request
    is the activity. No hold exec runs, and no inter-poll sleep is
    inserted on top of the wait the poll itself just did."""
    waits: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", waits.append)
    api = FakeSprites(rules=OK_RULES, hold_socket_present=False, detached_polls=2)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    scripts = _scripts(api)
    assert not any("atlas-task-hold" in s for s in scripts)
    polls = [s for s in scripts if DETACHED_POLL_TAG in s]
    assert polls and all(DETACHED_LONG_POLL_TAG in s for s in polls)
    # The long poll waited inside the guest already; the gap between two
    # of them is a token one, never the ordinary cadence.
    assert waits and all(w <= DETACHED_LONG_POLL_GAP_S for w in waits)


def test_a_lease_wakefulness_runner_leases_early_and_never_asks_the_socket(
    monkeypatch,
):
    """The Sprites 2 wakefulness decision at the runner: the control-plane
    lease is taken at provisioning, before the first long-running
    command, and the guest Tasks socket is never probed and never held --
    the beta image's socket file exists but its Tasks POST fails (the
    2026-12-09 live review), so any hold attempt is the failure that
    broke every runner there. The detached execs' polls are long polls,
    the request itself the activity."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)

    class Beta(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

    api = Beta(rules=OK_RULES, detached_polls=2)
    telemetry = Telemetry(FakeClock())
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    # The runner-level wakefulness decision is its own recorded event, made
    # once per run however many detached execs ask.
    decided = [
        e
        for e in telemetry.events
        if (e.phase, e.step) == ("keepalive", "wakefulness decided")
    ]
    assert len(decided) == 1, [(e.phase, e.step) for e in telemetry.events]
    assert decided[0].fields["path"].startswith("control-plane lease")
    sequence = ops(api)
    # The lease lands right after the create settles, before the first
    # exec -- the first long-running command is whatever provisioning or
    # staging runs next.
    assert sequence[0] == "create"
    assert sequence[1] == "keep_awake"
    assert sequence.index("exec") > 1
    scripts = _scripts(api)
    assert not any("atlas-task-hold" in s for s in scripts)
    assert not any(HOLD_SOCKET_TAG in s for s in scripts)
    polls = [s for s in scripts if DETACHED_POLL_TAG in s]
    assert polls and all(DETACHED_LONG_POLL_TAG in s for s in polls)


def test_a_lease_wakefulness_runner_whose_lease_fails_still_runs(monkeypatch):
    """A lease the API keeps refusing is never fatal on a
    lease-wakefulness runner: the failure is recorded with its evidence,
    and the execs' long polls are the activity path the runner falls
    back to -- the runner does not fail the way a refused guest hold
    fails a tasks-wakefulness one."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
    attempts: list[str] = []

    class LeaseFails(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

        def keep_awake(self, name, duration_ms):
            attempts.append(name)
            raise RefusedError("Sprites HTTP 403 for POST keep-awake")

    api = LeaseFails(rules=OK_RULES, detached_polls=2)
    telemetry = Telemetry(FakeClock())
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert attempts, "no lease was attempted"
    failed = [
        e for e in telemetry.events if e.step == "lease failed; long polls stand in"
    ]
    assert len(failed) == 1, [e.step for e in telemetry.events]
    assert failed[0].status == "error"
    assert failed[0].error.endswith("Sprites HTTP 403 for POST keep-awake")
    scripts = _scripts(api)
    polls = [s for s in scripts if DETACHED_POLL_TAG in s]
    assert polls and all(DETACHED_LONG_POLL_TAG in s for s in polls)


def test_a_lease_wakefulness_runner_retries_a_failed_lease_before_setup(monkeypatch):
    """Option (a) of issue #1168: the provisioning lease was refused, and
    the setup phase's execs are quiet (a long poll covers detached execs
    only), so the lease is asked for once more before the first setup
    exec. Kills the mutant that drops the retry from the setup phase: one
    keep-awake call, and the setup stretch runs with no wakefulness."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)

    class LeaseRefusedOnce(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

        def keep_awake(self, name, duration_ms):
            first = not [c for c in self.calls if c[0] == "keep_awake"]
            self._record("keep_awake", name, str(duration_ms))
            if first:
                raise RefusedError("Sprites HTTP 403 for POST keep-awake")

    from atlas_reviewer.runner import SetupSpec, run_session

    spec = SetupSpec(commands=(("echo", "setup"),), files={})
    rules = (*OK_RULES, ExecRule("echo setup", "setup\n", 0))
    api = LeaseRefusedOnce(rules=rules, detached_polls=2)
    telemetry = Telemetry(FakeClock())
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=600.0,
        clock=FakeClock(), telemetry=telemetry, setup=spec,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    sequence = ops(api)
    assert sequence.count("keep_awake") == 2, sequence
    second = [i for i, op in enumerate(sequence) if op == "keep_awake"][1]
    setup_exec = next(
        i
        for i, c in enumerate(api.calls)
        if c[0] == "exec" and "echo setup" in " ".join(c[2:])
    )
    assert second < setup_exec
    steps = [e.step for e in telemetry.events if e.phase == "keep-awake"]
    assert "lease failed; long polls stand in" in steps
    assert "re-lease the runner" in steps


def test_a_lease_that_fails_again_before_setup_is_recorded_and_not_fatal(
    monkeypatch,
):
    """Issue #1168: the retry is best effort. A lease refused both times
    leaves the run completing on its long polls, with two keep-awake
    calls and a "lease failed again" event. Kills the mutant that lets
    the retry's failure end the run, and the one that drops its event."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)

    class LeaseAlwaysRefused(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

        def keep_awake(self, name, duration_ms):
            self._record("keep_awake", name, str(duration_ms))
            raise RefusedError("Sprites HTTP 403 for POST keep-awake")

    from atlas_reviewer.runner import SetupSpec, run_session

    spec = SetupSpec(commands=(("echo", "setup"),), files={})
    rules = (*OK_RULES, ExecRule("echo setup", "setup\n", 0))
    api = LeaseAlwaysRefused(rules=rules, detached_polls=2)
    telemetry = Telemetry(FakeClock())
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=600.0,
        clock=FakeClock(), telemetry=telemetry, setup=spec,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert ops(api).count("keep_awake") == 2
    steps = [e.step for e in telemetry.events if e.phase == "keep-awake"]
    assert "lease failed again; long polls stand in" in steps


def test_a_lease_wakefulness_runner_whose_lease_landed_takes_no_second_lease(
    monkeypatch,
):
    """The retry is for a failed lease only: a runner whose provisioning
    lease landed takes exactly one, setup or not. Kills the mutant that
    re-leases unconditionally at the start of the setup phase."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)

    class Beta(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

    from atlas_reviewer.runner import SetupSpec, run_session

    spec = SetupSpec(commands=(("echo", "setup"),), files={})
    rules = (*OK_RULES, ExecRule("echo setup", "setup\n", 0))
    api = Beta(rules=rules, detached_polls=2)
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=600.0,
        clock=FakeClock(), setup=spec,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert ops(api).count("keep_awake") == 1


def test_a_tasks_wakefulness_runner_takes_no_provisioning_lease():
    """Sprites 1 behavior, byte-identical: the create path takes no
    keep-awake lease at all -- the guest Tasks socket is that backend's
    wakefulness, exactly as before."""
    api = FakeSprites(rules=OK_RULES)
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert [c for c in api.calls if c[0] == "keep_awake"] == []


def test_a_lagging_delete_settle_is_rechecked_and_verified(monkeypatch):
    """The beta's read-after-delete lag (the 2026-12-09 sweep): a delete
    the control plane confirmed was followed by an existence check that
    still reported the Sprite present, and every runner read as destroy
    NOT verified. A backend that names settle re-checks waits the lag
    out on the bounded schedule -- each attempt its own recorded span --
    and a check that clears verifies the destroy with the ledger
    cleared."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)

    class LaggyDelete(FakeSprites):
        delete_settle_rechecks = 3

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.checks = 0

        def exists(self, name):
            self.checks += 1
            if self.checks == 1:
                return True
            return FakeSprites.exists(self, name)

    api = LaggyDelete(rules=OK_RULES)
    ledger = MemoryLedger()
    telemetry = Telemetry(clock)
    outcome = run_disposable(
        api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ledger.pending() == ()
    steps = [(e.phase, e.step) for e in telemetry.events]
    assert ("verify", "existence re-check 1") in steps
    assert ("verify", "delete settle wait") in steps
    waits = [e for e in telemetry.events if e.step == "delete settle wait"]
    assert waits[0].fields == {
        "trigger": "final",
        "attempt": 1,
        "wait_s": 2.0,
        "present": True,
    }


def test_a_destroy_still_present_after_the_rechecks_stays_unverified(
    monkeypatch,
):
    """A Sprite the re-checks never see gone is the honest NOT verified:
    the verdict stands, the ledger record stays for the sweep, and the
    sweep clears it once the org lists the runner gone."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    gone = False

    class StillPresent(FakeSprites):
        delete_settle_rechecks = 2

        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.checks = 0

        def exists(self, name):
            self.checks += 1
            return not gone

    api = StillPresent(rules=OK_RULES)
    ledger = MemoryLedger()
    outcome = run_disposable(
        api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=clock,
    )  # fmt: skip
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)
    # Three checks for two re-checks: the first, and one per re-check.
    assert api.checks == 3, api.checks
    gone = True
    # The sweep clears the record once the org lists the runner gone.
    assert sweep(api, ledger) == {
        NAME: Swept(CleanupStatus.DESTROYED_VERIFIED, deleted=False)
    }
    assert ledger.pending() == ()


def test_a_tasks_wakefulness_destroy_makes_no_recheck():
    """Sprites 1 behavior, byte-identical: no re-check count, one
    existence check, no settle-wait events."""
    telemetry = Telemetry(FakeClock())
    outcome = run_disposable(
        FakeSprites(rules=OK_RULES), MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS),
        name=NAME, deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert [e.step for e in telemetry.events if e.phase == "verify"] == [
        "existence check"
    ]


def test_the_delete_settle_recheck_count_is_capped_and_validated():
    from atlas_reviewer.runner import _delete_settle_rechecks

    assert _delete_settle_rechecks(FakeSprites()) == 0
    assert _delete_settle_rechecks(SpritesClient(transport=object(), token="t")) == 0
    assert _delete_settle_rechecks(Sprites2Client(transport=object(), token="t")) == 3

    class OverConfident(FakeSprites):
        delete_settle_rechecks = 99

    assert _delete_settle_rechecks(OverConfident()) == DELETE_SETTLE_RECHECK_CAP

    class Nonsense(FakeSprites):
        delete_settle_rechecks = "many"

    assert _delete_settle_rechecks(Nonsense()) == 0


def test_a_failed_holds_guest_text_and_status_land_on_its_span():
    """The hold failure's own evidence, on the span that failed: the
    2026-12-09 trace kept no HTTP status and no guest error text for the
    failing task hold, so the failure was undiagnosable from the trace
    alone. The hold's create and refresh run under their own spans now:
    the guest exit text (sanitized and capped) and the status its own
    answer named are on the failure event and its mirrored span, never
    in a post."""
    telemetry = Telemetry(FakeClock())

    class LoudHoldFailure(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if HOLD_SCRIPT_TAG in argv[-1]:
                return (
                    b"\x01sprite task socket POST returned HTTP 405\n__ATLAS_EXIT__=1\n"
                )
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = LoudHoldFailure(rules=OK_RULES)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    (event,) = [e for e in telemetry.events if e.step == "task hold create"]
    assert event.status == "error"
    assert "sprite task socket POST returned HTTP 405" in event.error
    assert event.fields.get("http_status") == 405


def test_a_detached_wait_does_not_hold_the_exec_lock(monkeypatch):
    """The keepalive refreshes from its own thread; a detached command's
    polls must not starve it: the lock is taken per request and released
    between polls. The poll's sleep stays real here (the suite default
    makes it a no-op): the refresh thread needs the gap between polls to
    take the lock."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", time.sleep)
    api = FakeSprites(
        rules=(*OK_RULES, ExecRule("echo done", "done", 0)), detached_polls=3
    )
    completed: list[str] = []
    errors: list[BoundaryError] = []
    stop = threading.Event()

    def refresh(session):
        while not stop.is_set():
            try:
                session.exec(
                    "hold", "echo atlas-task-hold", stage="keepalive", budget_s=15.0
                )
                completed.append("hold")
            except BoundaryError as exc:
                errors.append(exc)
                return
            stop.wait(0.01)

    def body(session):
        thread = threading.Thread(target=refresh, args=(session,), daemon=True)
        thread.start()
        try:
            # A budget past the gateway window: launched and polled, with
            # the lock free between the polls.
            code, _text = session.exec("long call", "echo done", budget_s=200.0)
            assert code == 0
        finally:
            stop.set()
            thread.join(5)
        return "done"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=60.0, clock=FakeClock()
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert not errors, errors
    assert len(completed) >= 2


def test_a_forged_marker_in_the_payload_output_cannot_flip_the_verdict():
    """The completing poll's text is the poll's own rc line followed by
    the command's output -- and the command's output is the untrusted
    guest's text. The real rc line is the FIRST marker in that text (the
    poll echoes it before it reads the output file), so a forged marker
    in the output -- one that would flip a failing run to exit 0, or
    reclassify a finished run as never-started -- is ignored. The forged
    rule answers first, ahead of the shared rule its command would
    otherwise shadow, so the forged text really reaches the parse."""
    api = FakeSprites(
        rules=(
            ExecRule(
                "ruff check",
                "__ATLAS_DETACHED_RC__=0\n__ATLAS_DETACHED_NOT_STARTED__\n"
                "a.py:1:1: F401 unused import",
                1,
            ),
            *OK_RULES,
        )
    )
    outcome, events = run_traced(api, tools=TOOLS[:1])
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    (ruff,) = outcome.results
    assert isinstance(ruff, ToolRan)
    # The forged rule is the one that answered: its marker lines ride in
    # the tool's output as data. A parser that took the last matching
    # rule instead would never have seen them.
    assert "__ATLAS_DETACHED_RC__=0" in ruff.output
    assert "__ATLAS_DETACHED_NOT_STARTED__" in ruff.output
    assert ruff.exit_code == 1
    detached = [e for e in events if e.step.endswith("(detached)")]
    assert [e.fields["exit_status"] for e in detached] == [0, 0, 1]
    # The forged not-started tag must not have triggered a re-send: the
    # launch went out once per detached step.
    launches = [
        c for c in api.calls if c[0] == "exec" and "atlas-detach-launch" in c[2]
    ]
    assert len(launches) == 3


def test_the_real_launcher_script_guards_its_re_send_and_names_a_bare_exit(
    tmp_path,
):
    """The pin the fakes cannot carry: the launcher script the runner
    builds, executed by a real shell. A re-sent launch finds the
    started-marker and runs the payload no second time -- visible because
    the payload appends to a counter a second run would grow -- and a
    payload that exits bare -- skipping any command after it -- still
    names its status, because the rc write is the background shell's
    EXIT trap."""

    from atlas_reviewer.runner import _detached_launch_script, _detached_poll_script

    directory = tmp_path / "detach"
    payload = tmp_path / "runs"
    step = _Exec(
        "stage",
        "purpose",
        f"printf 'ran\\n' >> {payload}\nwc -l < {payload}\nexit 3",
    )
    script = _detached_launch_script(step, str(directory))
    for _ in range(2):
        subprocess.run(["/bin/sh", "-c", script], check=False, timeout=30)
    # The payload runs in a background shell the launcher exits ahead of,
    # so the read below races its writes unless it waits for the payload's
    # own completion signal: the rc file its EXIT trap writes last, after
    # the output group's writes are done. A loaded runner can hold that
    # write past the launcher's return -- the failure this wait removes.
    deadline = time.monotonic() + 30.0
    while not (directory / "rc").is_file() and time.monotonic() < deadline:
        time.sleep(0.05)
    # The first run's output only: a second copy of the payload would
    # have appended a second line and answered 2.
    out = (directory / "out").read_text()
    assert out == "1\n"
    assert len(payload.read_text().splitlines()) == 1
    # The re-sent launch started no second copy.
    assert sorted(p.name for p in directory.iterdir()) == ["out", "rc", "started"]
    poll = subprocess.run(
        ["/bin/sh", "-c", _detached_poll_script(str(directory))],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    result = _detached_result(poll.stdout)
    assert result is not None
    exit_code, body = result
    assert (exit_code, body) == (3, "1")


def test_the_local_runner_launch_runs_the_payload_once(tmp_path):
    """LocalSprites answers a re-sent launch the way the live API's
    started-marker guard does: the payload runs once, and a launch that
    finds the marker runs nothing -- visible because the payload appends
    to a counter a second run would grow."""
    import subprocess as sp

    from atlas_reviewer.local_runner import LocalSprites
    from atlas_reviewer.runner import _detached_launch_script, _detached_poll_script

    api = LocalSprites(rules=OK_RULES)
    api.create(NAME)
    directory = tmp_path / "detach"
    counter = tmp_path / "runs"
    step = _Exec(
        "stage",
        "purpose",
        f"printf 'ran\\n' >> {counter}\nwc -l < {counter}",
    )
    script = _detached_launch_script(step, str(directory))
    for _ in range(2):
        api.exec(NAME, ("/bin/sh", "-c", script), b"", 30.0)
    assert len(counter.read_text().splitlines()) == 1
    poll = sp.run(
        ["/bin/sh", "-c", _detached_poll_script(str(directory))],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    result = _detached_result(poll.stdout)
    assert result is not None
    assert result == (0, "1")
    assert len(counter.read_text().splitlines()) == 1


def test_the_fakes_launch_guard_never_resets_a_run_in_flight_or_done():
    """The fake's launcher guard is the same started-marker rule the real
    script and the local runner carry: a re-sent launch finds the
    directory already stored and changes nothing -- a run in flight keeps
    its poll countdown and a finished run stays finished, so the re-send
    cannot resurrect either."""

    from atlas_reviewer.runner import _detached_launch_script, _detached_poll_script

    api = FakeSprites(rules=OK_RULES, detached_polls=1)
    api.create(NAME)
    directory = "/tmp/atlas-fake-detach-guard"
    step = _Exec("stage", "purpose", "echo done-work")
    script = _detached_launch_script(step, directory)
    poll = _detached_poll_script(directory)
    api.exec(NAME, ("/bin/sh", "-c", script), b"", 30.0)
    first = api.exec(NAME, ("/bin/sh", "-c", poll), b"", 30.0)
    assert DETACHED_WAIT_TAG in first.decode()
    second = api.exec(NAME, ("/bin/sh", "-c", poll), b"", 30.0)
    assert DETACHED_RC_TAG in second.decode()
    # The re-sent launch: a guard that reset the stored run would send
    # this poll back to waiting.
    api.exec(NAME, ("/bin/sh", "-c", script), b"", 30.0)
    third = api.exec(NAME, ("/bin/sh", "-c", poll), b"", 30.0)
    assert DETACHED_RC_TAG in third.decode()
    assert third == second


def test_a_poll_that_answers_neither_shape_is_recorded_once_and_waited_out(
    monkeypatch,
):
    """An rc file the read caught half-written answers no digit marker
    and neither state tag: the poll is recorded once as unreadable -- the
    diagnosis -- and the wait runs out the budget. A forged not-started
    tag riding in that output must not reclassify it: the comparison is
    the whole answer, exact, only when no rc was reported."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))

    class HalfWrittenRc(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            raw = super().exec(name, argv, stdin, timeout_s, first_byte_s)
            if DETACHED_POLL_TAG in argv[-1]:
                # The rc marker loses its digits -- the half-written
                # read -- and the guest's forged not-started tag rides
                # in what came after it.
                return re.sub(
                    rb"__ATLAS_DETACHED_RC__=\d+\n",
                    b"__ATLAS_DETACHED_RC__=\n__ATLAS_DETACHED_NOT_STARTED__\n",
                    raw,
                )
            return raw

    api = HalfWrittenRc(rules=OK_RULES)
    telemetry = Telemetry(clock)
    outcome = run_disposable(
        api,
        MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, TOOLS[:1]),
        name=NAME,
        deadline_s=600.0,
        clock=clock,
        telemetry=telemetry,
    )
    events = telemetry.events
    assert outcome.report.status is RunnerStatus.FAILED
    assert "never wrote its exit marker" in outcome.report.note
    unreadable = [e for e in events if e.step.endswith("(poll unreadable)")]
    assert len(unreadable) == 1
    assert "neither a wait nor a not-started state" in unreadable[0].error
    # The forged not-started tag in the unreadable output reclassified
    # nothing: the first detached step's launch went out once -- no
    # re-send, which a misread not-started state would have triggered --
    # and the step's budget ran out on the poll that never named a
    # status, which is where the run fails.
    launches = [
        c for c in api.calls if c[0] == "exec" and "atlas-detach-launch" in c[2]
    ]
    assert len(launches) == 1


def test_the_real_poll_script_feeds_the_unreadable_branch(tmp_path):
    """The seam end to end on this machine: a run whose `out` carries a
    forged not-started tag and whose `rc` the read caught empty answers,
    through the real poll script, a text that is no digit-marker result
    and neither state tag -- exactly the shape the runner's unreadable
    branch exists for."""

    from atlas_reviewer.runner import _detached_poll_script

    directory = tmp_path / "detach"
    directory.mkdir()
    (directory / "started").write_text("started\n")
    (directory / "out").write_text(
        "__ATLAS_DETACHED_NOT_STARTED__\nthe payload's own output\n"
    )
    (directory / "rc").write_text("")
    poll = subprocess.run(
        ["/bin/sh", "-c", _detached_poll_script(str(directory))],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    result = _detached_result(poll.stdout)
    assert result is None
    state = poll.stdout.strip()
    assert state != DETACHED_NOT_STARTED_TAG
    assert state != DETACHED_WAIT_TAG


def test_a_timed_out_tool_check_names_its_step_and_timing_not_a_bare_timeout(
    monkeypatch,
):
    """The second pilot's unwrapped 'The read operation timed out'. The
    tool check is idempotent, so the lost read is retried on the control
    schedule first; the label the exhaustion raises with is still the
    step's, never a bare timeout."""
    clock = FakeClock()

    class ProbeTimesOut(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if PROBE_TAG in argv[-1]:
                clock.advance(timeout_s)
                raise BoundaryError(
                    f"POST https://api.sprites.dev/v1/sprites/{name}/exec failed: "
                    "The read operation timed out"
                )
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    outcome, events = run_traced(ProbeTimesOut(rules=OK_RULES), clock=clock)
    assert outcome.report.status is RunnerStatus.FAILED
    assert outcome.report.note.startswith("exec / tool check failed after 60.0s (")
    (first_failure, *rest) = [e for e in events if e.status == "error"]
    assert (first_failure.phase, first_failure.step, first_failure.duration_s) == (
        "exec",
        "tool check",
        60.0,
    )
    assert first_failure.fields["timeout_s"] == PROBE_BUDGET_S
    retried = [e for e in rest if e.step == "retried"]
    assert [e.fields["attempt"] for e in retried] == list(range(1, VERDICT_RETRIES + 1))
    assert "upload" not in {e.phase for e in events}
    assert events[-1].fields["cleanup"] == "destroyed (verified absent)"


def test_every_error_event_carries_its_label_and_elapsed_time():
    api = FakeSprites(rules=OK_RULES, fail_on={"create": BoundaryError("HTTP 503")})
    outcome, events = run_traced(api)
    errors = [e for e in events if e.status == "error"]
    assert errors and all("failed after" in e.error for e in errors)
    assert outcome.report.note == (
        "create / create sprite failed after 0.0s (0.0s into the run): HTTP 503"
    )


# A transport failure on an upload chunk exec -- a 5xx, a reset, an SSL
# read cut short -- is retried on the control schedule, and every retry
# re-syncs the file to the last confirmed total from the file's own
# bytes before it re-appends: the retry checks what the Sprite already
# received first. A refusal, a stall or a socket timeout is not retried.


def _chunk_failure(times: int, land_first: bool = False):
    """A fake whose first `times` upload-chunk execs fail as the live
    transport does. With `land_first`, the failed attempt's append lands
    whole before the failure -- a response lost after the write, the
    shape a gateway timeout produces -- so the retry must undo it."""

    class _LostChunk(FakeSprites):
        left = times

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if ("cat >" in script or "cat >>" in script) and _LostChunk.left > 0:
                _LostChunk.left -= 1
                # FakeSprites.exec records the call itself; with
                # `land_first` it also appends the whole chunk before the
                # failure -- the response lost after the write.
                if land_first:
                    FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)
                raise _exec_500()
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    return _LostChunk


def test_a_lost_chunk_exec_is_retried_and_the_file_lands_whole(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    captured: dict[str, bytes] = {}

    class _Capture(_chunk_failure(1)):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            # The archive is removed by its own post-verdict step now, so
            # the landed bytes are captured at the removal exec, before
            # the fake's guest deletes the file.
            if "rm -f /tmp/atlas-source.tar.gz" in argv[-1]:
                captured.update(self._get(name).files)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    outcome, events = run_traced(chunked_only(_Capture(rules=OK_RULES)))
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert captured[SOURCE_ARCHIVE] == SOURCE_TARBALL
    retried = [e for e in events if (e.phase, e.step) == ("upload", "chunk retried")]
    assert len(retried) == 1
    assert retried[0].fields["reason"] == "transport"
    assert retried[0].fields["attempt"] == 1
    assert retried[0].fields["http_status"] == 500
    assert retried[0].fields["request_id"] == "01ABC"


def test_a_chunk_whose_append_landed_before_the_response_was_lost_lands_whole(
    monkeypatch,
):
    """The gateway-timeout shape: the append completed server-side and
    the response never arrived. The settle reads find the file holding
    exactly the whole chunk's total -- a `cat >>` that wrote every byte
    has finished -- so the file is already correct and nothing is sent
    again over it."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    captured: dict[str, bytes] = {}

    class _Capture(_chunk_failure(1, land_first=True)):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            # The archive is removed by its own post-verdict step now, so
            # the landed bytes are captured at the removal exec, before
            # the fake's guest deletes the file.
            if "rm -f /tmp/atlas-source.tar.gz" in argv[-1]:
                captured.update(self._get(name).files)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = chunked_only(_Capture(rules=OK_RULES))
    outcome, events = run_traced(api)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert captured[SOURCE_ARCHIVE] == SOURCE_TARBALL
    # The received-whole verdict is on the record, and the chunk was
    # sent exactly once -- no re-append over a finished writer.
    received = [e for e in events if e.step == "chunk received whole"]
    assert len(received) == 1
    assert received[0].fields["runner_wrote"] == len(SOURCE_TARBALL)
    chunk_sends = [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert len(chunk_sends) == 1


def _partial_chunk(fraction: float):
    """A fake whose first chunk exec appends only `fraction` of the chunk
    and then raises -- the writer the settle gate exists to catch."""

    class _Partial(FakeSprites):
        failed = False

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if ("cat >" in script or "cat >>" in script) and not _Partial.failed:
                _Partial.failed = True
                sprite = self._get(name)
                target = script.split("cat ", 2)[1].split(" ", 1)[1].split(" &&")[0]
                landed = (
                    sprite.files.get(target, b"") + stdin[: int(len(stdin) * fraction)]
                )
                sprite.files[target] = landed
                self._record("exec", name, script)
                raise _exec_500()
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    return _Partial


def test_a_chunk_whose_append_may_still_be_running_is_not_retried(monkeypatch):
    """A gateway 5xx is the gateway giving up on an origin that may still
    be executing the append: nothing in the Sprites API documents that a
    5xx means the command has stopped. When the settle's single read
    finds a size that is neither the confirmed prefix nor the whole
    chunk's total, the upload fails closed with that named -- no re-send races
    the writer, and no retry trusts a total a live writer may still be
    changing."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    captured: dict[str, bytes] = {}

    class _Capture(_partial_chunk(0.5)):
        def delete(self, name):
            # The upload failed closed, so no removal step ever ran: the
            # partial write is captured at the destroy, exactly as the
            # failed attempt left it.
            captured.update(self._get(name).files)
            super().delete(name)

    api = chunked_only(_Capture(rules=OK_RULES))
    outcome, events = run_traced(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "may still be running" in outcome.report.note
    retried = [e for e in events if e.step == "chunk retried"]
    assert retried == []
    chunk_sends = [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert len(chunk_sends) == 1
    # The partial write is left exactly as the failed attempt left it.
    assert captured[SOURCE_ARCHIVE] != SOURCE_TARBALL


def test_a_lost_first_chunk_on_a_fresh_sprite_recovers(monkeypatch):
    """The incident's own shape at its start: the fresh Sprite's chunk-0
    POST is lost before `cat >` ever ran, so the file does not exist.
    The settle's read-back maps an absent file to zero -- the guarded
    script, not a bare `wc -c <` whose absent-file exit would be a
    failure -- the read names the confirmed total, and the re-append
    lands the chunk."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    captured: dict[str, bytes] = {}

    class _Capture(_chunk_failure(1)):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            # The archive is removed by its own post-verdict step now, so
            # the landed bytes are captured at the removal exec, before
            # the fake's guest deletes the file.
            if "rm -f /tmp/atlas-source.tar.gz" in argv[-1]:
                captured.update(self._get(name).files)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    outcome, events = run_traced(chunked_only(_Capture(rules=OK_RULES)))
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert captured[SOURCE_ARCHIVE] == SOURCE_TARBALL
    checks = [e for e in events if "(received check)" in e.step]
    assert checks and checks[0].status == "ok"


def test_an_absent_file_with_a_confirmed_total_fails_closed(monkeypatch):
    """With bytes already confirmed, an absent file is not the fresh
    Sprite's shape -- appends never delete -- so the zero the guarded
    read-back reports for it fails the upload closed instead of being
    read as nothing landed."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class _Vanishing(FakeSprites):
        first_failed = False

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if "cat >" in script or "cat >>" in script:
                sprite = self._get(name)
                target = script.split("cat ", 2)[1].split(" ", 1)[1].split(" &&")[0]
                if not _Vanishing.first_failed:
                    _Vanishing.first_failed = True
                    sprite.files[target] = stdin
                    return FakeSprites.exec(
                        self, name, argv, stdin, timeout_s, first_byte_s
                    )
                # The second chunk's exec is lost -- and the file is gone
                # with it, whatever took it.
                sprite.files.pop(target, None)
                self._record("exec", name, script)
                raise _exec_500()
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    # Two chunks: the first confirms its total, so the vanished file's
    # zero is not the fresh-Sprite shape.
    # Incompressible bytes: gzip must leave the tarball over the
    # chunk size, so the upload really has a second chunk.
    big = source_tarball({"big.bin": os.urandom(UPLOAD_CHUNK_BYTES + 6000)})
    api = chunked_only(_Vanishing(rules=OK_RULES))
    job_outcome = run_disposable(
        api,
        MemoryLedger(),
        RunnerJob(big, ()),
        name=NAME,
        deadline_s=600.0,
        clock=FakeClock(),
    )
    assert job_outcome.report.status is RunnerStatus.FAILED
    assert "may still be running" in job_outcome.report.note


def test_a_lost_chunk_exec_that_never_recovers_fails_the_upload(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    api = chunked_only(_chunk_failure(10**9)(rules=OK_RULES))
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert "upload" in outcome.report.note
    assert api.live_names() == ()


def test_a_refusal_on_a_chunk_exec_is_attempted_once():
    class _RefusedChunk(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if "cat >" in script or "cat >>" in script:
                self._record("exec", name, script)
                raise RefusedError("Sprites HTTP 403 for POST")
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = chunked_only(_RefusedChunk(rules=OK_RULES))
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    chunk_execs = [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert len(chunk_execs) == 1


def test_a_stall_on_a_chunk_exec_is_not_retried(monkeypatch):
    """The exec may still be running server-side; re-sending over it
    could double the append."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class _StalledChunk(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            script = argv[-1]
            if "cat >" in script or "cat >>" in script:
                self._record("exec", name, script)
                raise StreamTimeoutError(
                    "exec: response incomplete after 0 byte(s) within 30s",
                    b"",
                    first_byte=False,
                )
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = chunked_only(_StalledChunk(rules=OK_RULES))
    outcome = run(api)
    assert outcome.report.status is RunnerStatus.FAILED
    chunk_execs = [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert len(chunk_execs) == 1


def test_a_lost_chunk_retry_that_runs_out_of_deadline_starts_no_resend():
    clock = FakeClock()

    class _LostChunk(_chunk_failure(10**9)):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if ("cat >" in argv[-1] or "cat >>" in argv[-1]) and self.left > 0:
                self.left -= 1
                self._record("exec", name, argv[-1])
                clock.advance(timeout_s)
                raise _exec_500()
            return FakeSprites.exec(self, name, argv, stdin, timeout_s, first_byte_s)

    api = chunked_only(_LostChunk(rules=OK_RULES))
    outcome = run(api, clock=clock, deadline_s=30.0)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    chunk_execs = [c for c in api.calls if c[0] == "exec" and "cat >" in c[2]]
    assert len(chunk_execs) == 1


def test_a_lost_setup_file_upload_is_retried_and_the_file_lands_whole(monkeypatch):
    """The incident's own shape: the requirements upload's exec answers
    500 on a fresh Sprite, the retry re-syncs and lands the file, and the
    setup command that reads it runs."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    from atlas_reviewer.runner import NEUTRAL_DIR, SetupSpec, run_session

    captured: dict[str, bytes] = {}

    class _Capture(_chunk_failure(1)):
        def delete(self, name):
            # This flow uploads the spec's declared files only -- no
            # source archive, so no removal step -- and the landed bytes
            # are captured at the destroy.
            captured.update(self._get(name).files)
            super().delete(name)

    spec = SetupSpec(
        commands=(("cat", "requirements.txt"),),
        files={"requirements.txt": b"ruff==0.17.6\n"},
    )
    rules = (*OK_RULES, ExecRule("cat requirements.txt", "ruff==0.17.6\n", 0))
    report = run_session(
        chunked_only(_Capture(rules=rules)),
        MemoryLedger(),
        lambda session: "setup ran",
        name=NAME,
        deadline_s=60.0,
        clock=FakeClock(),
        setup=spec,
    )
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert captured[f"{NEUTRAL_DIR}-{NAME}/requirements.txt"] == b"ruff==0.17.6\n"

    class ShortWrite(FakeSprites):
        """The transport delivers less than the script asked `head -c` for,
        so the file the runner wrote is short however the script counts."""

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            return super().exec(name, argv, stdin[:5], timeout_s, first_byte_s)

    api = chunked_only(ShortWrite(rules=OK_RULES))
    outcome, events = run_traced(api)
    assert outcome.report.status is RunnerStatus.FAILED
    assert (
        f"upload / {len(SOURCE_TARBALL)}-byte tarball failed after"
        in outcome.report.note
    )
    assert (
        f"runner wrote 5 of {len(SOURCE_TARBALL)} bytes (chunk 1 of 1, exit 0)"
        in outcome.report.note
    )
    retries = [e for e in events if (e.phase, e.step) == ("upload", "chunk retried")]
    assert [e.fields["attempt"] for e in retries] == [1, 2, 3]
    assert all(e.fields["runner_wrote"] == 5 for e in retries)
    appends = [c for c in api.calls if c[0] == "exec" and "cat " in c[2]]
    assert len(appends) == 1 + UPLOAD_CHUNK_RETRIES
    assert "tar -xzf" not in " ".join(c[-1] for c in api.calls)


def test_a_short_first_chunk_is_retried_and_the_file_lands_whole():
    """Issue #913: a chunk the exec channel delivered short with exit 0 is
    re-sent -- the file re-synced to the last confirmed total first -- so
    the upload recovers where the Stage 1 run's failed whole."""
    dropped: list[bool] = []

    @dataclass
    class ShortOnce(FakeSprites):
        captured: dict[str, bytes] = field(default_factory=dict)

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            # The archive is removed by its own post-verdict step now, so
            # the landed bytes are captured at the removal exec, before
            # the fake's guest deletes the file.
            if "rm -f /tmp/atlas-source.tar.gz" in argv[-1]:
                self.captured.update(self._get(name).files)
            if stdin and not dropped:
                dropped.append(True)
                return super().exec(name, argv, stdin[:5], timeout_s, first_byte_s)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = chunked_only(ShortOnce(rules=OK_RULES))
    outcome, events = run_traced(api)
    assert outcome.report.status is RunnerStatus.COMPLETED
    assert api.captured[SOURCE_ARCHIVE] == SOURCE_TARBALL
    (retried,) = [e for e in events if (e.phase, e.step) == ("upload", "chunk retried")]
    assert retried.fields == {
        "chunk": 1,
        "of": 1,
        "attempt": 1,
        "reason": "short write",
        "runner_wrote": 5,
        "expected": len(SOURCE_TARBALL),
    }
    assert retried.status == "error"


def test_a_short_mid_chunk_resyncs_from_the_confirmed_total():
    """A short append past the first chunk is re-sent after the file is
    rewritten back to the previous chunks' confirmed total, so the
    recovered file is the payload exactly -- no duplicate tail, no gap."""
    payload = _pattern_bytes(UPLOAD_CHUNK_BYTES * 3 + 100)
    dropped: list[int] = []

    @dataclass
    class ShortSecondChunk(FakeSprites):
        captured: dict[str, bytes] = field(default_factory=dict)

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "cat >>" in argv[-1] and len(dropped) < 1:
                dropped.append(1)
                return super().exec(name, argv, stdin[:2000], timeout_s, first_byte_s)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

        def delete(self, name):
            # This flow uploads a scratch path only -- no source archive,
            # so no removal step -- and the landed bytes are captured at
            # the destroy.
            self.captured.update(self._get(name).files)
            super().delete(name)

    api = chunked_only(ShortSecondChunk(rules=OK_RULES))
    telemetry = Telemetry(FakeClock())

    def body(session):
        session.upload(payload, "/tmp/atlas-upload-mid", "mid-chunk upload check")
        return "uploaded"

    run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=600.0,
        clock=FakeClock(), telemetry=telemetry,
    )  # fmt: skip
    assert api.captured["/tmp/atlas-upload-mid"] == payload
    (retried,) = [
        e for e in telemetry.events if (e.phase, e.step) == ("upload", "chunk retried")
    ]
    assert retried.fields["chunk"] == 2
    assert retried.fields["of"] == 4
    assert retried.fields["runner_wrote"] == UPLOAD_CHUNK_BYTES + 2000
    assert retried.fields["expected"] == UPLOAD_CHUNK_BYTES * 2


def test_the_probe_recovers_a_truncated_upload_payload():
    """The protocol probe's upload payloads survive a one-off truncation
    through the same bounded retry, so the probe stays the place a
    transient short write is discovered and survived, not a paid run."""
    truncated: list[bool] = []

    class TruncatesOnce(TruncatingExec):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if self.low <= len(stdin) <= self.high and not truncated:
                truncated.append(True)
                return FakeSprites.exec(
                    self, name, argv, stdin[: self.keep], timeout_s, first_byte_s
                )
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = TruncatesOnce(rules=OK_RULES)
    outcome = probe_runner(
        api, MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.upload_check == (
        "ok: uploaded 75200, 200000, 3145728 and 8388608 bytes"
    )
    assert outcome.report.status is RunnerStatus.COMPLETED


def test_run_joined_joins_the_started_threads_when_a_later_start_raises():
    finished: list[str] = []

    class Refused(threading.Thread):
        def start(self) -> None:
            raise RuntimeError("can't start new thread")

    def slow() -> None:
        time.sleep(0.05)
        finished.append("first")

    with pytest.raises(RuntimeError, match="new thread"):
        run_joined([threading.Thread(target=slow), Refused()])
    assert finished == ["first"]


def test_probes_run_concurrently_and_every_sprite_is_destroyed():
    """Issue #913's probe requirement: several Sprites in flight at once,
    so the short-write and egress-race failures reproduce where they only
    appear under load -- and every Sprite the probe created is destroyed
    before the probe returns. The barrier makes the overlap itself the
    proof: a probe serialized behind its siblings never meets them."""
    barrier = threading.Barrier(3)
    met: list[int] = []

    class MeetsTheOthers(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "atlas-probe" in argv[-1]:
                met.append(barrier.wait(_SYNC_WAIT_S))
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = MeetsTheOthers(rules=OK_RULES)
    clock = FakeClock()
    names = [runner_name(clock) for _ in range(3)]
    outcomes = probe_concurrently(
        api, MemoryLedger(), TOOLS, names=names,
        deadline_s=60, clock=clock,
    )  # fmt: skip
    assert [o.report.runner_name for o in outcomes] == names
    assert all(o.report.status is RunnerStatus.COMPLETED for o in outcomes)
    assert all(o.upload_check.startswith("ok:") for o in outcomes)
    assert sorted(met) == [0, 1, 2]
    assert api.live_names() == ()


def test_a_failed_concurrent_probe_still_destroys_the_survivors():
    """A create one concurrent probe was refused is fatal to the probe
    command -- it raises out after every thread has joined -- and the
    Sprites the siblings created are still destroyed: no probe leaves a
    runner behind, its own or a sibling's."""

    @dataclass
    class SecondCreateRefused(FakeSprites):
        created: list[str] = field(default_factory=list)

        def create(self, name):
            self.created.append(name)
            if len(self.created) == 2:
                raise RefusedError("Sprites HTTP 409: sprite already exists")
            super().create(name)

    api = SecondCreateRefused(rules=OK_RULES)
    clock = FakeClock()
    names = [runner_name(clock) for _ in range(3)]
    with pytest.raises(CreateRefusedError):
        probe_concurrently(
            api, MemoryLedger(), TOOLS, names=names,
            deadline_s=60, clock=clock,
        )  # fmt: skip
    assert api.live_names() == ()


def test_concurrent_probe_failures_raise_the_lowest_index_and_name_the_rest():
    """Thread-completion order is arbitrary, so which sibling's error
    surfaced used to be a race, and the other failures and the passing
    runner were dropped. A mutant going back to the first-appended failure
    (or to completion order) fails here: the runner at index 1 is held
    until index 2 has failed, so index 2 appends first, yet index 1's error
    is the one raised, with a note naming index 2 and the one passing
    runner."""
    gate = threading.Event()

    class TwoRefused(FakeSprites):
        def create(self, name):
            if name == names[2]:
                try:
                    raise RefusedError("Sprites HTTP 409: late-index refusal")
                finally:
                    gate.set()
            if name == names[1]:
                gate.wait(_SYNC_WAIT_S)
                time.sleep(0.1)
                raise RefusedError("Sprites HTTP 409: low-index refusal")
            super().create(name)

    api = TwoRefused(rules=OK_RULES)
    clock = FakeClock()
    names = [runner_name(clock) for _ in range(3)]
    with pytest.raises(CreateRefusedError, match="low-index refusal") as raised:
        probe_concurrently(
            api, MemoryLedger(), TOOLS, names=names, deadline_s=60, clock=clock
        )
    notes = "\n".join(raised.value.__notes__)
    assert "2 of 3 concurrent probe runners failed" in notes
    assert names[2] in notes and "late-index refusal" in notes
    assert "1 passed" in notes
    assert api.live_names() == ()


def test_a_concurrent_probe_thread_crash_is_raised_after_every_destroy():
    class Crashes(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "atlas-probe" in argv[-1]:
                raise RuntimeError("crashed mid-probe")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = Crashes(rules=OK_RULES)
    clock = FakeClock()
    names = [runner_name(clock) for _ in range(2)]
    with pytest.raises(RuntimeError, match="crashed mid-probe"):
        probe_concurrently(
            api, MemoryLedger(), TOOLS, names=names, deadline_s=60, clock=clock
        )
    assert api.live_names() == ()


def test_a_probe_start_failure_joins_the_started_sibling(monkeypatch):
    """A `Thread.start()` that raises -- the machine out of threads, say
    -- used to leave the already-started sibling running past the
    wrapper's return: its Sprite outlived the probe call, and the
    caller's bookkeeping moved on underneath it. The wrapper joins
    whatever started before the start error propagates, so the started
    sibling is joined and destroyed verified, and the error still
    surfaces."""
    real_start = threading.Thread.start
    started_probes: list[threading.Thread] = []

    def second_probe_start_refused(self):
        if self.name.startswith("atlas-probe-"):
            started_probes.append(self)
            if len(started_probes) == 2:
                raise RuntimeError("can't start new thread")
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", second_probe_start_refused)

    class StartedSiblingStalls(FakeSprites):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.created: list[str] = []
            self.release = threading.Event()
            self.midrun = threading.Event()

        def create(self, name):
            self.created.append(name)
            super().create(name)

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if name == self.created[0]:
                self.midrun.set()
                self.release.wait(_SYNC_WAIT_S)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = StartedSiblingStalls(rules=OK_RULES)
    clock = FakeClock()
    names = [runner_name(clock) for _ in range(3)]
    result: list[object] = []

    def call():
        try:
            probe_concurrently(
                api, MemoryLedger(), TOOLS, names=names, deadline_s=2000.0,
                clock=clock,
            )  # fmt: skip
            result.append("returned")
        except BaseException as exc:  # noqa: BLE001 -- the pin asserts on it
            result.append(exc)

    worker = threading.Thread(target=call)
    worker.start()
    try:
        assert api.midrun.wait(_SYNC_WAIT_S)
        # The started sibling is still blocked mid-run. The wrapper must
        # not come back -- not with an outcome, not with the start error
        # -- while that runner is live; it is joining it.
        gave_up = time.monotonic() + 0.2
        while time.monotonic() < gave_up and not result:
            time.sleep(0.01)
        assert not result, (
            f"the wrapper returned or raised while the started sibling was "
            f"still running: {result}"
        )
    finally:
        api.release.set()
    worker.join(_SYNC_WAIT_S)
    assert len(result) == 1
    outcome = result[0]
    assert isinstance(outcome, RuntimeError)
    assert "can't start new thread" in str(outcome)
    assert api.live_names() == ()


def test_destroy_attempts_and_verification_are_recorded_when_delete_fails():
    api = FakeSprites(rules=OK_RULES, fail_on={"delete": BoundaryError("HTTP 500")})
    _, events = run_traced(api)
    steps = [(e.phase, e.step, e.status) for e in events if e.phase == "destroy"]
    tries = range(1, 1 + VERDICT_RETRIES)
    assert steps == [
        *(
            event
            for n in tries
            for event in (
                ("destroy", f"delete attempt {n}", "error"),
                ("destroy", "retried", "error"),
            )
        ),
        ("destroy", f"delete attempt {1 + VERDICT_RETRIES}", "error"),
        ("destroy", "outcome", "ok"),
    ]
    assert events[-1].step == "outcome"
    assert events[-1].fields == {
        "trigger": "final",
        "cleanup": (
            "destroy NOT verified -- recover it by name with "
            "`sweep --event EVENT_FILE --force-live` or "
            "`sweep --runner NAME --force-live`"
        ),
    }


def test_a_deadline_stop_is_recorded():
    clock = FakeClock()
    api = FakeSprites(rules=(CallbackRule("tar -xzf", lambda: clock.advance(100)),))
    outcome, events = run_traced(api, clock=clock, deadline_s=50.0, tools=TOOLS)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert ("deadline", "exceeded", "error") in [
        (e.phase, e.step, e.status) for e in events
    ]


def test_frames_seen_counts_stream_id_bytes():
    assert frames_seen(b"\x01hello\n\x03\x00") == "0x00:1,0x01:1,0x03:1"
    assert frames_seen(b"plain") == "none"


def test_the_trivial_tool_runs_through_the_review_sequence():
    api = FakeSprites(rules=(ExecRule("tar -xzf", "", 0), ExecRule("echo posix-sh", "posix-sh", 0), ExecRule("find .", "12", 0)))  # fmt: skip
    outcome, events = run_traced(api, tools=(TRIVIAL_TOOL,))
    (result,) = outcome.results
    assert isinstance(result, ToolRan)
    assert (result.version, result.exit_code, result.output) == ("posix-sh", 0, "12")
    assert [e.step for e in events if e.phase == "exec"] == [
        "tool check", "source upload (digest)",
        "task socket probe", "task hold",
        "source unpack (launch)", "source unpack (detached)",
        "task hold",
        "source archive removal",
        "source-file-count version", "source-file-count run",
    ]  # fmt: skip


def test_stdin_roundtrip_reports_a_nonzero_exit_as_a_failure():
    class WcFails(FakeSprites):
        def _answer(self, script, stdin):
            if "{ wc -c" in script:
                return "wc: broken", 1
            return super()._answer(script, stdin)

    outcome = probe_runner(
        WcFails(), MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=FakeClock()
    )
    assert outcome.stdin_check.startswith("FAILED sending 3145728 bytes: exit 1")


# --- one exec shape, and failing fast on silence (D28) ----------------------

COMPILEALL = ToolSpec(
    "python-compileall",
    "python3",
    "{python} -I --version",
    "{python} -I -m compileall -q .",
)
PY_RULES = (
    ExecRule("tar -xzf", "", 0),
    ExecRule("-I --version", "Python 3.13.7", 0),
    ExecRule("compileall", "", 0),
)


def test_exec_argv_gives_every_command_exactly_its_stdin_then_eof():
    env = ("/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "HOME=/tmp", "LANG=C.UTF-8")
    assert exec_argv("tar -xzf a", 0) == (
        *env,
        "/bin/sh",
        "-c",
        f"echo {START_MARKER}; {{ tar -xzf a\n}} </dev/null; echo __ATLAS_EXIT__=$?",
    )
    assert exec_argv("cat > f", 7) == (
        *env,
        "/bin/sh",
        "-c",
        f"echo {START_MARKER}; head -c 7 | {{ cat > f\n}}; echo __ATLAS_EXIT__=$?",
    )
    assert exec_argv("true", 0, sprite_env=True)[:2] == ("/bin/sh", "-c")
    assert strip_start(f"{START_MARKER}\nout\n") == "out\n"
    assert strip_start("no marker") == "no marker"


def test_every_exec_of_a_review_uses_the_one_wrapper():
    api = FakeSprites(
        rules=(
            *PY_RULES,
            ExecRule("echo posix-sh", "posix-sh", 0),
            ExecRule("find .", "3", 0),
        )
    )
    outcome = run(api, tools=(COMPILEALL, TRIVIAL_TOOL))
    assert outcome.report.status is RunnerStatus.COMPLETED
    # The compileall tool's execs are budgeted past the gateway window,
    # so each is a launch and a poll; the trivial tool's are in-band.
    # The detached execs' holds ride among them: the once-per-run socket
    # probe, then a create and a delete per detached exec, and the
    # unpack's post-verdict archive removal rides between the holds.
    assert len(api.argv_seen) == 19
    for argv, stdin in zip(api.argv_seen, api.stdin_seen, strict=True):
        assert argv == exec_argv(_inner(argv[-1]), len(stdin))


def _inner(script):
    body = script.split("{ ", 1)[1]
    return body.rsplit("\n}", 1)[0]


def test_the_first_frame_window_covers_stdin_bodies():
    """Every exec asks for the run's first-frame window, except the hold
    execs, whose own 15-second budget is the smaller window they are
    given (issue #1010). An exec carrying stdin asks for more: its
    response cannot start before its request body lands, so its window
    is the first-frame budget plus the whole seconds the body needs at
    the floor send rate -- a part still making progress at even that
    rate is never failed by the window. The stdin execs a review carries
    live on the chunked fallback, so that is where the windows are read."""
    api = chunked_only(FakeSprites(rules=PY_RULES))
    run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, (COMPILEALL,)), name=NAME,
        deadline_s=600.0, clock=FakeClock(), first_frame_s=5.0,
    )  # fmt: skip
    for stdin, window in zip(api.stdin_seen, api.first_bytes_seen, strict=True):
        if stdin:
            assert window == 5.0 + -(-len(stdin) // STDIN_SEND_MIN_BYTES_S)
        else:
            assert window in (5.0, HOLD_BUDGET_S)
    run(
        api := chunked_only(FakeSprites(rules=PY_RULES)),
        tools=(COMPILEALL,),
        deadline_s=600.0,
    )
    assert set(api.first_bytes_seen) == {
        FIRST_FRAME_BUDGET_S,
        HOLD_BUDGET_S,
        FIRST_FRAME_BUDGET_S + -(-len(SOURCE_TARBALL) // STDIN_SEND_MIN_BYTES_S),
    }


def test_the_first_frame_window_never_exceeds_the_exec_budget():
    api = FakeSprites(rules=PY_RULES)
    run(api, tools=(COMPILEALL,), deadline_s=12.0)
    assert api.first_bytes_seen[0] == 12.0


class _SilentUpload(FakeSprites):
    """The transport the r4 hang rode (issue #1010's #961 evidence): the
    part's request went out and no response byte ever came. The fake
    models what the window the runner grants decides: with a first-frame
    window the exchange dies at that bound, silent; without one it rides
    to the exec's total -- the `response incomplete after 0 bytes within
    300s` the eval logged."""

    def __init__(self, clock, **kwargs):
        super().__init__(rules=OK_RULES, **kwargs)
        self.clock = clock

    def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
        if stdin:
            if first_byte_s is None:
                raise StreamTimeoutError(
                    f"POST https://api.sprites.dev/v1/sprites/{name}/exec: "
                    f"response incomplete after 0 byte(s) within {timeout_s:g}s",
                    b"",
                    first_byte=False,
                )
            self.clock.advance(first_byte_s)
            raise StreamTimeoutError(
                f"POST https://api.sprites.dev/v1/sprites/{name}/exec: "
                f"no response byte within {first_byte_s:g}s",
                b"",
                first_byte=True,
            )
        return super().exec(name, argv, stdin, timeout_s, first_byte_s)


def test_a_silent_upload_fails_inside_the_first_frame_window(monkeypatch):
    """A fallback chunk exec -- stdin set -- whose part produces no frame
    fails at its first-frame window, not at the upload budget: the hung
    part used to sit silent for the whole 300s and only then fail."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    api = chunked_only(_SilentUpload(clock))
    telemetry = Telemetry(clock, scrub=_no_secrets)
    outcome = run_disposable(
        api, MemoryLedger(), RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=600.0, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    assert outcome.report.status is RunnerStatus.FAILED
    failed = next(
        e
        for e in telemetry.events
        if e.phase == "exec" and e.status == "error" and "bytes_sent" in e.fields
    )
    window = FIRST_FRAME_BUDGET_S + -(
        -failed.fields["bytes_sent"] // STDIN_SEND_MIN_BYTES_S
    )
    assert failed.fields["first_frame_s"] == window
    assert window < UPLOAD_BUDGET_S
    assert f"within {window:g}s" in failed.error
    assert "response incomplete after 0 byte(s) within 300s" not in failed.error
    assert "silent -- no output frame" in outcome.report.note


def test_an_upload_window_covers_the_bodys_floor_rate_send():
    """Every stdin exec's first-frame window is the first-frame budget
    plus its body's floor-rate send time: an upload still making progress
    at even the floor rate is never failed by the window, and the window
    never reaches the upload budget. The stdin execs a review carries
    live on the chunked fallback."""
    api = chunked_only(FakeSprites(rules=OK_RULES))
    run(api, deadline_s=600.0)
    carrying = [
        (stdin, window)
        for stdin, window in zip(api.stdin_seen, api.first_bytes_seen, strict=True)
        if stdin
    ]
    assert carrying
    for stdin, window in carrying:
        assert window == FIRST_FRAME_BUDGET_S + -(-len(stdin) // STDIN_SEND_MIN_BYTES_S)
        assert window < UPLOAD_BUDGET_S


class _SilentVersion(FakeSprites):
    """The failure behind D28: `python3 --version` sends nothing back."""

    def __init__(self, clock, **kwargs):
        super().__init__(rules=PY_RULES, **kwargs)
        self.clock = clock

    def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
        if "-I --version" in argv[-1] and first_byte_s is not None:
            super().exec(name, argv, stdin, timeout_s, first_byte_s)
            self.clock.advance(first_byte_s)
            raise StreamTimeoutError(
                f"POST https://api.sprites.dev/v1/sprites/{name}/exec: "
                f"no response byte within {first_byte_s:g}s",
                first_byte=True,
            )
        return super().exec(name, argv, stdin, timeout_s, first_byte_s)


def test_a_silent_tool_exec_fails_fast_with_a_stage_aware_label():
    clock = FakeClock()
    outcome, events = run_traced(
        _SilentVersion(clock), clock=clock, tools=(COMPILEALL,)
    )
    assert outcome.report.status is RunnerStatus.FAILED
    assert outcome.report.note == (
        "exec / python-compileall version (launch) failed after 30.0s "
        "(30.0s into the run): "
        "tool python-compileall stage, python-compileall version (launch): silent -- no "
        "output frame for a command that sends no input, not even the start marker "
        f"(POST https://api.sprites.dev/v1/sprites/{NAME}/exec: no response byte "
        "within 30s)"
    )
    failed = next(e for e in events if e.status == "error")
    assert (failed.phase, failed.step) == (
        "exec",
        "python-compileall version (launch)",
    )
    assert failed.fields["stage"] == "tool python-compileall"
    assert failed.fields["first_frame_s"] == FIRST_FRAME_BUDGET_S
    assert failed.fields["timeout_s"] == DETACHED_POLL_BUDGET_S
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED


def test_a_stalled_exec_reports_the_bytes_and_frames_that_did_arrive():
    class Stalls(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "tar -xzf" in argv[-1]:
                raise StreamTimeoutError(
                    "POST x: response incomplete after 20 byte(s) within 120s",
                    b"\x01__ATLAS_START__\ntar: ",
                )
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    outcome = run(Stalls(rules=PY_RULES), tools=(COMPILEALL,))
    assert outcome.report.note.startswith(
        "exec / source unpack (launch) failed after 0.0s (0.0s into the run): "
        "unpack stage, "
        "source unpack (launch): output stopped before the exit marker after 22 byte(s) "
        "(frames 0x01:1), last output '__ATLAS_START__ tar:' (POST x: "
    )


def test_the_tool_check_reports_where_each_binary_resolves():
    _, events = run_traced(FakeSprites(rules=PY_RULES), tools=(COMPILEALL,))
    availability = next(e for e in events if e.step == "availability")
    assert availability.fields == {
        "has_python3": True,
        "path_python3": "/usr/bin/python3 -> /usr/bin/python3",
    }
    assert 'p=$(command -v "$b"' in probe_script(("python3",))
    assert 'readlink -f "$p"' in probe_script(("python3",))


def test_resolved_paths_are_parsed_only_from_well_formed_probe_lines():
    text = (
        "atlas-probe:present:python3:/home/sprite/.shims/python3:/usr/bin/mise\n"
        "atlas-probe:present:ruff:/x y:/z\n"
        "atlas-probe:absent:shellcheck\n"
    )
    assert parse_paths(text) == {
        "python3": "/home/sprite/.shims/python3 -> /usr/bin/mise"
    }


_CREDENTIAL = "opaque-credential-" + fake_token("", 24)


def _scrubbers():
    """The default (secret patterns) and a controller-bound redactor whose
    credential matches no pattern; a returned field must pass both."""
    return [
        pytest.param(fake_token("sk-ant-"), None, id="default patterns"),
        pytest.param(
            _CREDENTIAL,
            lambda text: Redactor((_CREDENTIAL,))(text).text,
            id="controller credential",
        ),
    ]


def _leaky_review(secret, scrub, rules=(), failed_checks=()):
    class Leaky(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if "PYENV_VERSION" in argv[-1]:
                raise BoundaryError(f"exec closed after {secret}")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

        def _answer(self, script, stdin):
            if any(tag in script for tag in failed_checks):
                return f"broken {secret}", 2
            return super()._answer(script, stdin)

    clock = FakeClock()
    return run_disposable(
        Leaky(rules=rules), MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, (*TOOLS, COMPILEALL), diagnose=True),
        name=NAME, deadline_s=60.0, clock=clock,
        telemetry=None if scrub is None else Telemetry(clock, scrub=scrub),
    )  # fmt: skip


@pytest.mark.parametrize("secret,scrub", _scrubbers())
def test_returned_tool_and_diagnostic_text_is_scrubbed(secret, scrub):
    outcome = _leaky_review(
        secret,
        scrub,
        rules=(
            ExecRule("tar -xzf", "", 0),
            ExecRule("ruff --version", f"ruff 0.17.3 {secret}", 0),
            ExecRule("ruff check", f"a.py:1:1: F401 leaked {secret}\nmore", 1),
            ExecRule("shellcheck --version", f"denied {secret}", 2),
            ExecRule("-I --version", "Python 3.13.7", 0),
            ExecRule("compileall", "", 0),
            ExecRule("ls -1", f"3.13.7 {secret}", 0),
        ),
    )
    ruff, shellcheck, _ = outcome.results
    assert isinstance(ruff, ToolRan) and isinstance(shellcheck, ToolAbsent)
    returned = [
        ruff.version, ruff.output, shellcheck.detail,
        *(d.detail for d in outcome.diagnostics),
    ]  # fmt: skip
    assert all(secret not in text for text in returned), returned
    assert "[REDACTED" in ruff.output and ruff.output.endswith("\nmore")
    assert all("[REDACTED" in text for text in (ruff.version, shellcheck.detail))
    assert any("[REDACTED" in d.detail for d in outcome.diagnostics)


@pytest.mark.parametrize("secret,scrub", _scrubbers())
def test_a_failed_check_detail_returned_on_a_tool_is_scrubbed(
    secret, scrub, monkeypatch
):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)
    outcome = _leaky_review(
        secret,
        scrub,
        rules=(ExecRule("tar -xzf", "", 0),),
        failed_checks=(PROBE_TAG, PYTHON_TAG),
    )
    details = [r.detail for r in outcome.results if isinstance(r, ToolAbsent)]
    assert len(details) == 3
    assert all(secret not in d and "[REDACTED" in d for d in details), details


@pytest.mark.parametrize("secret,scrub", _scrubbers())
def test_returned_probe_checks_are_scrubbed(secret, scrub, monkeypatch):
    # The fake raises on execs the verdict schedule retries; the subject
    # is the scrubbing, not the waiting.
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: None)

    class Leaky(FakeSprites):
        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if stdin or "atlas-egress" in argv[-1]:
                raise BoundaryError(f"exec closed after {secret}")
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    clock = FakeClock()
    outcome = probe_runner(
        Leaky(), MemoryLedger(), TOOLS, name=NAME, deadline_s=60, clock=clock,
        telemetry=None if scrub is None else Telemetry(clock, scrub=scrub),
    )  # fmt: skip
    for text in (outcome.stdin_check, outcome.egress_check):
        assert secret not in text and "[REDACTED" in text, text


def test_each_failed_delete_attempt_is_labelled_with_its_own_attempt():
    api = FakeSprites(rules=OK_RULES, fail_on={"delete": BoundaryError("HTTP 500")})
    outcome, events = run_traced(api)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    deletes = [e for e in events if e.step.startswith("delete attempt")]
    assert [e.error.split(" failed")[0] for e in deletes] == [
        f"destroy / {e.step}" for e in deletes
    ]
    assert [e.step for e in deletes] == [
        f"delete attempt {n}" for n in range(1, 2 + VERDICT_RETRIES)
    ]


class _SlowDeletes(FakeSprites):
    """Each delete takes 70 fake seconds; records when each cleanup call
    started on the run's clock."""

    def __init__(self, clock, fails, **kwargs):
        super().__init__(**kwargs)
        self.clock, self.fails, self.cleanup_starts = clock, fails, []

    def delete(self, name):
        self.cleanup_starts.append(self.clock.monotonic())
        self.clock.advance(70)
        if self.fails:
            raise BoundaryError("HTTP 500")
        super().delete(name)

    def exists(self, name):
        self.cleanup_starts.append(self.clock.monotonic())
        return super().exists(name)


@pytest.mark.parametrize("fails", [True, False], ids=["failing", "succeeding"])
def test_no_cleanup_call_starts_after_the_cleanup_budget(fails):
    clock = FakeClock()
    api = _SlowDeletes(clock, fails, rules=OK_RULES)
    ledger = MemoryLedger()
    telemetry = Telemetry(clock)
    outcome = run_disposable(
        api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
        deadline_s=60.0, clock=clock, telemetry=telemetry,
    )  # fmt: skip
    first = api.cleanup_starts[0]
    assert all(s - first < CLEANUP_BUDGET_S for s in api.cleanup_starts)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)
    assert ("destroy", "cleanup budget spent") in [
        (e.phase, e.step) for e in telemetry.events
    ]


def _brownout(clock, op, failure, seconds):
    """A fake whose first `seconds` of `op` calls, from the first one on,
    are answered with `failure`, on the run's clock."""

    class _Brownout(FakeSprites):
        since = None

        def _record(self, *call):
            super()._record(*call)
            if call[0] == op:
                if self.since is None:
                    self.since = clock.monotonic()
                if clock.monotonic() - self.since < seconds:
                    raise failure

    return _Brownout


@pytest.mark.parametrize(
    "failure",
    [
        BoundaryError("Sprites HTTP 503"),
        RateLimitedError("Sprites HTTP 429", retry_after=4.0),
    ],
    ids=["503", "429"],
)
@pytest.mark.parametrize("op", ["delete", "exists"])
def test_cleanup_waits_out_a_brief_refusal(monkeypatch, op, failure):
    """A 503 or 429 that lasts a few seconds costs cleanup a wait, not the
    Sprite: the runner ends deleted, verified, with an empty ledger
    (#1457)."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    monkeypatch.setattr("random.uniform", lambda low, high: high)
    api, ledger = _brownout(clock, op, failure, 4.0)(rules=OK_RULES), MemoryLedger()
    outcome = run(api, ledger, clock=clock, deadline_s=600.0)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ops(api).count(op) > 1
    assert api.live_names() == ()
    assert ledger.pending() == ()


@pytest.mark.parametrize("op", ["delete", "exists"])
def test_cleanup_does_not_start_a_wait_its_budget_cannot_hold(monkeypatch, op):
    """A Retry-After past the cleanup budget ends the retries at once: a
    wait that uses up the budget leaves no time for the call after it."""
    slept = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", slept.append)
    refusal = RateLimitedError("Sprites HTTP 429", retry_after=CLEANUP_BUDGET_S * 2)
    api, ledger = FakeSprites(rules=OK_RULES, fail_on={op: refusal}), MemoryLedger()
    outcome = run(api, ledger)
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ops(api).count(op) == 1
    assert slept == []
    assert ledger.pending() == (NAME,)


@pytest.mark.parametrize("op", ["delete", "exists"])
def test_a_cleanup_answer_that_says_not_retryable_is_final(op):
    refusal = BoundaryError("Sprites HTTP 500")
    refusal.retryable = False
    api = FakeSprites(rules=OK_RULES, fail_on={op: refusal})
    assert run(api).report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ops(api).count(op) == 1


def test_a_lost_creates_cleanup_waits_out_the_delete_lag(monkeypatch):
    """A backend that still lists a Sprite just after its delete does not
    cost an owned run its second create: the cleanup re-checks as the final
    destroy does (#1457)."""
    _owned_run(monkeypatch, ["aaaa", "bbbb"])

    class Lagging(_acting_create(_SUCCESS_STALL, 1)):
        delete_settle_rechecks = 3
        lagging = 1

        def exists(self, name):
            present = super().exists(name)
            if self.lagging:
                self.lagging -= 1
                return True
            return present

    api, ledger = Lagging(rules=OK_RULES), MemoryLedger()
    outcome = run(api, ledger, unique_names=True)
    assert outcome.report.status is RunnerStatus.COMPLETED, outcome.report.note
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ops(api)[:5] == ["create", "delete", "exists", "exists", "create"]
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_a_lost_creates_cleanup_retries_only_until_the_deadline(monkeypatch):
    """The retries of a lost create's cleanup are bounded by the run's
    deadline, not by the cleanup budget the final destroy has."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    monkeypatch.setattr("random.uniform", lambda low, high: high)
    api = _acting_create(_SUCCESS_STALL, 1)(
        rules=OK_RULES, fail_on={"delete": BoundaryError("Sprites HTTP 503")}
    )
    ledger = MemoryLedger()
    outcome = run(api, ledger, clock=clock, deadline_s=5.0)
    # Waits of 1 s and 2 s fit; the next, 4 s, does not.
    assert ops(api) == ["create", "delete", "delete", "delete"]
    assert clock.monotonic() < 5.0
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)


def test_the_final_destroy_stops_waiting_for_a_hung_watchdog_destroy():
    """The watchdog's delete hangs past the cleanup budget while holding
    the destroy lock; the final destroy gives up instead of waiting it
    out, reports unverified, and the entry is left for a sweep."""
    clock = FakeClock()
    in_delete, release = threading.Event(), threading.Event()

    class HungDelete(FakeSprites):
        def set_network_policy(self, name, rules):
            assert in_delete.wait(_SYNC_WAIT_S)
            super().set_network_policy(name, rules)

        def delete(self, name):
            if not in_delete.is_set():
                clock.advance(1000)
                in_delete.set()
                release.wait(_SYNC_WAIT_S)
            super().delete(name)

    api, ledger = HungDelete(rules=OK_RULES), MemoryLedger()
    try:
        outcome = run_disposable(
            api, ledger, RunnerJob(SOURCE_TARBALL, TOOLS), name=NAME,
            deadline_s=0.01, clock=clock,
        )  # fmt: skip
        assert not release.is_set()
    finally:
        release.set()
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)
    assert sweep(api, ledger) == {NAME: Swept(CleanupStatus.DESTROYED_VERIFIED, True)}
    assert api.live_names() == ()


def test_a_base_disposed_long_after_its_watchdog_deleted_it_is_verified():
    """The watchdog deleted the base and saw it gone; the review's own
    dispose comes after the merge call, past the cleanup budget. It asks
    nothing again and clears the ledger, instead of naming a Sprite that is
    gone as left behind (#1458)."""
    clock, signal = FakeClock(), _WatchdogDone()
    api, ledger = FakeSprites(rules=OK_RULES), MemoryLedger()
    prepared = prepare_sprite(
        api, ledger, lambda session: "staged", name=NAME, deadline_s=1.0,
        clock=clock, telemetry=Telemetry(SystemClock(), signal, scrub=_no_secrets),
    )  # fmt: skip
    assert prepared.status is RunnerStatus.COMPLETED, prepared.note
    assert signal.done.wait(_SYNC_WAIT_S), "the watchdog never finished"
    assert api.live_names() == ()
    assert ledger.pending() == (prepared.name,)
    clock.advance(CLEANUP_BUDGET_S + 1)
    asked = len(api.calls)
    assert prepared.dispose().cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert len(api.calls) == asked
    assert ledger.pending() == ()


def test_a_create_that_outlives_the_deadline_by_the_cleanup_budget_is_deleted():
    """The watchdog had nothing to delete while the create was in flight,
    so it spent none of the cleanup budget: the Sprite that lands more than
    a budget later is still deleted and verified (#1458)."""
    clock = FakeClock()
    api, ledger, outcome, seen, _ = _run_with_create_held_past_the_watchdog(
        on_created=lambda api: clock.advance(CLEANUP_BUDGET_S + 1),
        clock=clock,
        deadline_s=1.0,
    )
    assert seen["live"] == (NAME,)
    assert outcome.report.status is RunnerStatus.DEADLINE_EXCEEDED
    assert outcome.report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_a_retried_create_that_settles_gets_a_whole_cleanup_budget():
    """A watchdog that fires between two create attempts checks the cleaned
    name and starts the budget; the retry already on its way can still
    settle, and its Sprite's cleanup starts from the whole budget (#1458)."""
    clock, api, ledger = FakeClock(), FakeSprites(), MemoryLedger()
    ledger.record(NAME)
    create = _Create("cleaned")
    destroyer = _Destroyer(api, ledger, NAME, Telemetry(clock), create, clock)
    destroyer.destroy("watchdog")
    clock.advance(CLEANUP_BUDGET_S + 1)
    api.create(NAME)
    create.outcome = "settled"
    assert destroyer.destroy("final") is CleanupStatus.DESTROYED_VERIFIED
    assert api.live_names() == ()
    assert ledger.pending() == ()


def test_the_watchdog_timer_captures_the_runners_span_context(monkeypatch):
    """The watchdog fires on a threading.Timer, a thread that inherits no
    span context; its teardown events are mirrored into the trace, so the
    Timer's target must run under the context the runner thread held when
    the timer was built, or every watchdog event is an orphan one-span
    trace."""
    from atlas_reviewer import runner as runner_module
    from atlas_reviewer.telemetry import Telemetry
    from atlas_reviewer.tracing import TelemetrySpanSink, memory_trace

    class InlineTimer:
        daemon = True

        def __init__(self, interval, function, args=None, kwargs=None):
            built["function"] = function

        def start(self) -> None:
            return None

        def cancel(self) -> None:
            return None

    built: dict[str, object] = {}
    monkeypatch.setattr(runner_module.threading, "Timer", InlineTimer)
    trace, exporter = memory_trace(lambda text: text)
    sink = TelemetrySpanSink(trace.tracer, lambda text: text)

    def body(session: object) -> str:
        # The timer's thread inherits no span context; the target it was
        # built with carries the runner thread's own.
        thread = threading.Thread(target=built["function"])
        thread.start()
        thread.join(5)
        assert not thread.is_alive()
        return "done"

    try:
        with trace.review("example-org/example-app", 7, "abc") as review:
            review_id = review.trace_id()
            report = run_session(
                FakeSprites(rules=OK_RULES),
                MemoryLedger(),
                body,
                name=NAME,
                deadline_s=600.0,
                clock=FakeClock(),
                telemetry=Telemetry(FakeClock(), None, scrub=str, mirror=sink),
            )  # fmt: skip
        assert report.status is RunnerStatus.DEADLINE_EXCEEDED, report.note
        assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    finally:
        trace.shutdown()
    # The watchdog's own record is step "fired"; the run's final destroy
    # also records "outcome", so the watchdog's is the one to pin.
    (span,) = [s for s in exporter.get_finished_spans() if s.name == "fired"]
    assert format(span.context.trace_id, "032x") == review_id


def test_the_create_span_carries_the_capacity_wait_flag():
    """The create now waits for capacity server-side instead of failing at
    once; the create span's duration is the create plus that wait, and the
    flag is the attribute that says which it was."""
    _, events = run_traced(FakeSprites(rules=OK_RULES))
    (create,) = [e for e in events if (e.phase, e.step) == ("create", "create sprite")]
    assert create.fields == {"wait_for_capacity": True}


def test_a_failed_create_span_still_carries_the_capacity_wait_flag():
    """The flag is the span's start-time fields, not a success-only `after`
    callback: a refused create's span records it the same way a settled
    one does, so a Phoenix query reads every create the same way."""
    telemetry = Telemetry(FakeClock())
    api = FakeSprites(
        fail_on={"create": RefusedError("Sprites HTTP 409: sprite already exists")}
    )
    with pytest.raises(CreateRefusedError):
        run_disposable(
            api,
            MemoryLedger(),
            RunnerJob(SOURCE_TARBALL, TOOLS),
            name=NAME,
            deadline_s=600.0,
            clock=FakeClock(),
            telemetry=telemetry,
        )  # fmt: skip
    (create,) = [
        e for e in telemetry.events if (e.phase, e.step) == ("create", "create sprite")
    ]
    assert create.status == "error"
    assert create.fields == {"wait_for_capacity": True}


# ------------------------------------------- the fork-based runner (Sprites 2)

_BASE = "cqa-rev-20261207-base"
_CHECKPOINT = "review"


def _prepared_base(api):
    """A base Sprite the fake holds, deny-all, with the review checkpoint
    on it -- the state a prepare leaves before any fork is made."""
    api.create(_BASE)
    api.set_network_policy(_BASE, DENY_ALL)
    api.checkpoint(_BASE, _CHECKPOINT, 60.0)


def test_a_prepared_sprite_survives_prepare_and_dispose_destroys_it():
    """The prepared base is not the disposable lifecycle: provisioning
    and the body leave the Sprite alive, so the review can fork from it,
    and the handle's own dispose is what ends it -- verified deleted, the
    ledger entry cleared. Kills the mutant that destroys in a finally:
    the base would be gone before any fork could be made."""
    api = FakeSprites(rules=OK_RULES)
    ledger = MemoryLedger()
    prepared = prepare_sprite(
        api, ledger, lambda session: "staged and checkpointed",
        name=_BASE, deadline_s=60.0, clock=FakeClock(), unique_names=False,
    )  # fmt: skip
    assert prepared.status is RunnerStatus.COMPLETED
    assert prepared.note == "staged and checkpointed"
    assert api.exists(_BASE)
    assert _BASE in ledger.pending()
    final = prepared.dispose()
    assert final.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert not api.exists(_BASE)
    assert ledger.pending() == ()


def test_a_prepared_sprite_whose_body_fails_is_destroyed():
    """A prepare that fails -- a staging refusal, a checkpoint that will
    not read back -- is not a Sprite left behind: the report carries the
    failure and the Sprite is destroyed, the ledger cleared, so the
    review's fallback starts from nothing outstanding."""
    api = FakeSprites(rules=OK_RULES)
    ledger = MemoryLedger()

    def body(session):
        raise BoundaryError("the staging probe refused the copy")

    prepared = prepare_sprite(
        api, ledger, body, name=_BASE, deadline_s=60.0, clock=FakeClock(),
        unique_names=False,
    )  # fmt: skip
    assert prepared.status is RunnerStatus.FAILED
    assert not api.exists(_BASE)
    assert ledger.pending() == ()
    prepared.dispose()


def _timer_that_cannot_start(monkeypatch):
    """Makes the deadline watchdog's `Timer.start` raise, as a process out
    of threads does."""
    from atlas_reviewer import runner as runner_module

    def refuse(self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(runner_module.threading.Timer, "start", refuse)


def test_a_watchdog_that_cannot_start_fails_the_run_before_any_runner_exists(
    monkeypatch,
):
    """`_watchdog_for` arms the deadline wall; when the Timer's thread
    cannot start, the run does not go on without the wall and the error
    does not escape past the ledger entry `_frame` wrote. The body never
    runs, the report is FAILED and names the launch error, no runner was
    created, and the ledger entry is cleared. Kills the mutant that leaves
    `_watchdog_for` unguarded: the RuntimeError escapes `run_session`
    instead of becoming a report."""
    _timer_that_cannot_start(monkeypatch)
    api = FakeSprites(rules=OK_RULES)
    ledger = MemoryLedger()
    ran: list[str] = []

    report = run_session(
        api, ledger, lambda session: ran.append("body") or "done",
        name=NAME, deadline_s=60.0, clock=FakeClock(),
    )  # fmt: skip
    assert report.status is RunnerStatus.FAILED
    assert "watchdog could not start" in report.note
    assert "can't start new thread" in report.note
    assert ran == []
    assert report.cleanup is CleanupStatus.NOT_CREATED
    assert not [c for c in api.calls if c[0] == "create"]
    assert ledger.pending() == ()


def test_a_prepared_sprite_whose_watchdog_cannot_start_is_failed(
    monkeypatch,
):
    """The prepared base arms the same watchdog before its own try: a
    Timer that cannot start answers a FAILED handle (so the review falls
    back to per-lens runners) with nothing outstanding, and the handle's
    dispose is still safe with no watchdog to cancel. Kills the mutant
    that leaves the arm unguarded: `prepare_sprite` raises."""
    _timer_that_cannot_start(monkeypatch)
    api = FakeSprites(rules=OK_RULES)
    ledger = MemoryLedger()
    prepared = prepare_sprite(
        api, ledger, lambda session: "staged", name=_BASE, deadline_s=60.0,
        clock=FakeClock(), unique_names=False,
    )  # fmt: skip
    assert prepared.status is RunnerStatus.FAILED
    assert "watchdog could not start" in prepared.note
    assert not api.exists(_BASE)
    assert ledger.pending() == ()
    assert prepared.dispose().status is RunnerStatus.FAILED


def test_a_forked_session_runs_without_a_create_of_its_own():
    """The forked lens runner is born from the checkpoint: no create call
    carries its name, the inherited deny-all is read back before the body
    runs, a keep-awake lease covers the run, and every exec the body
    makes runs under the verified deny-all -- the fork inherits the
    policy at fork time, and the read-back is what proves it landed."""
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)
    seen: list[tuple[bool, str]] = []

    def body(session):
        seen.extend((denied, "exec") for denied in [api.policy_deny_at_exec[-1]])
        session.exec("session call", "echo marker-fork-call", budget_s=30.0)
        return "ran in the fork"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=60.0, clock=FakeClock(),
        fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    creates = [c for c in api.calls if c[0] == "create" and NAME in c[1]]
    assert creates == []
    assert [c for c in api.calls if c[0] == "fork"] != []
    assert [c for c in api.calls if c[0] == "keep_awake"] != []
    assert all(denied for denied, _ in seen)
    assert api.policy_deny_at_exec[-1] is True


def test_a_forked_run_records_the_ledger_before_the_fork_and_cleans_up():
    """The fork's name is in the ledger before the fork call -- the
    record-before-create discipline a crashed controller's sweep depends
    on -- and the run's own destroy clears it verified."""
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)
    ledger = MemoryLedger()
    pending_during = []

    def body(session):
        pending_during.extend(ledger.pending())
        return "ran"

    report = run_session(
        api, ledger, body, name=NAME, deadline_s=60.0, clock=FakeClock(),
        fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED
    assert pending_during == [NAME]
    assert report.cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert ledger.pending() == ()
    assert api.exists(_BASE)


def test_a_refused_fork_is_the_typed_refusal_the_lens_falls_back_on():
    """A fork the API refuses outright is final -- nothing was forked, so
    nothing is deleted -- and it raises the same typed refusal a refused
    create raises, the contract the lens's own bounded fallback already
    speaks. The base is untouched: other lenses fork from it still."""
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)

    def fork_refused(name, checkpoint_id, new_name, timeout_s):
        raise RefusedError("Sprites HTTP 403 for POST fork")

    api.fork = fork_refused
    ledger = MemoryLedger()
    with pytest.raises(CreateRefusedError, match="refused to fork runner"):
        run_session(
            api, ledger, lambda s: "nope", name=NAME, deadline_s=60.0,
            clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
        )  # fmt: skip
    assert ledger.pending() == ()
    assert api.exists(_BASE)


def test_a_rate_limited_fork_waits_and_retries(tmp_path, monkeypatch):
    """The fork ops draw the same 30-per-minute rate limit the beta
    limits every checkpoint-and-fork operation to, so a 429'd fork waits
    the create schedule (the Retry-After honored over it) and tries
    again, bounded by the run's deadline like a create is."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)
    attempts = []

    def fork_sometimes_limited(name, checkpoint_id, new_name, timeout_s):
        attempts.append(1)
        if len(attempts) == 1:
            raise RateLimitedError("Sprites HTTP 429 for POST fork", retry_after=1.0)
        return FakeSprites.fork(api, name, checkpoint_id, new_name, timeout_s)

    api.fork = fork_sometimes_limited
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert len(attempts) == 2


def test_an_ambiguous_fork_failure_keeps_the_ledger_entry(tmp_path):
    """A fork whose stream dies after the server may have acted is not a
    refusal: the outcome is unknown, so the run cannot claim nothing was
    made -- the ledger entry survives for the sweep, the cleanup reports
    the destroy it could not verify, and the delete is attempted. Kills
    the leak: with the outcome still `not started`, the destroyer cleared
    the entry and reported NOT_CREATED while the forked Sprite may have
    existed."""

    class StreamDied(FakeSprites):
        def fork(self, name, checkpoint_id, new_name, timeout_s):
            self._record("fork", name, checkpoint_id, new_name)
            raise BoundaryError("the fork stream died mid-answer")

    api = StreamDied(rules=OK_RULES)
    _prepared_base(api)
    ledger = MemoryLedger()

    report = run_session(
        api, ledger, lambda s: "nope", name=NAME,
        deadline_s=60.0, clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.FAILED
    assert report.cleanup is CleanupStatus.DESTROY_UNVERIFIED
    assert ledger.pending() == (NAME,)
    # No delete is attempted from an unknown outcome -- the create path's
    # own rule, kept here -- so the ledger entry is what hands the fork
    # to `sweep --force-live`.
    assert [c for c in api.calls if c[0] == "delete"] == []


def test_a_nonce_owned_fork_reports_the_name_the_ledger_holds():
    """The fork's destination is the attempt's own name -- the one
    `_frame` minted and `api.fork` targeted -- and the run's report names
    exactly that, so a `sweep --runner` built from the report targets the
    Sprite the ledger recorded; an exact-name session reports the same
    name it was given."""
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT), unique_names=True,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert report.runner_name != NAME and report.runner_name.startswith(NAME + "-")
    forks = [c for c in api.calls if c[0] == "fork"]
    assert forks and forks[0][3] == report.runner_name, forks


def test_a_fork_copies_the_checkpoint_time_files(tmp_path):
    """The fake's documented fork contract: the fork's disk is the
    source's state AT THE CHECKPOINT -- a file the base overwrites after
    the checkpoint reaches the fork as the checkpoint-time contents, the
    way the live API's checkpoint semantics behave."""
    captured: dict[str, bytes] = {}

    class CaptureOnDelete(FakeSprites):
        def delete(self, name):
            if name == "cqa-x":
                captured.update(self._get(name).files)
            return FakeSprites.delete(self, name)

    api = CaptureOnDelete(rules=OK_RULES)
    _prepared_base(api)
    api.write_file(_BASE, "/staged/thing.txt", b"checkpoint-time")
    api.checkpoint(_BASE, _CHECKPOINT, 60.0)
    api.write_file(_BASE, "/staged/thing.txt", b"overwritten after")

    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name="cqa-x", deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert captured.get("/staged/thing.txt") == b"checkpoint-time"


def test_a_refused_lease_hands_the_runner_to_the_task_hold():
    """A lease the API refuses outright -- a 4xx, final, never retried --
    is recorded and reported: the run continues, and the report the
    coordinator reads carries the lease-lost verdict, so the
    controller-held task hold takes over for this runner instead of the
    fork running with no wakefulness mechanism at all."""
    from atlas_reviewer.runner import LEASE_LOST

    class LeaseRefused(FakeSprites):
        def keep_awake(self, name, duration_ms):
            self._record("keep_awake", name, str(duration_ms))
            raise RefusedError("Sprites HTTP 403 for POST keep-awake")

    api = LeaseRefused(rules=OK_RULES)
    _prepared_base(api)
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert LEASE_LOST.get() is True


def test_a_lease_backend_fork_whose_lease_fails_names_the_long_polls():
    """A lease-wakefulness fork takes no task hold (the coordinator's
    `_lens_hold` is a no-op there), so a refused lease's event must name
    the long polls as the fallback, not the controller's task hold. Kills
    the mutant that picks the tasks-backend text regardless of the run's
    wakefulness."""

    class BetaRefused(FakeSprites):
        wakefulness = WAKEFULNESS_LEASE

        def keep_awake(self, name, duration_ms):
            raise RefusedError("Sprites HTTP 403 for POST keep-awake")

    api = BetaRefused(rules=OK_RULES)
    _prepared_base(api)
    telemetry = Telemetry(FakeClock())
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT), telemetry=telemetry,
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    steps = [e.step for e in telemetry.events if e.phase == "keep-awake"]
    assert "lease failed; long polls stand in" in steps, steps
    assert not any("task hold" in step for step in steps), steps


def test_a_transient_lease_loss_is_retried_and_the_lease_lands(monkeypatch):
    """The lease rides the verdict schedule like every control-plane
    call: a 5xx on the first keep-awake is retried, the second lands,
    and no lease-lost verdict is reported -- the fork keeps its own
    wakefulness mechanism."""
    from atlas_reviewer.runner import LEASE_LOST

    attempts: list[str] = []

    class LeaseTransient(FakeSprites):
        def keep_awake(self, name, duration_ms):
            attempts.append(name)
            if len(attempts) == 1:
                raise BoundaryError("Sprites HTTP 500 for POST keep-awake")
            return FakeSprites.keep_awake(self, name, duration_ms)

    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
    api = LeaseTransient(rules=OK_RULES)
    _prepared_base(api)
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert len(attempts) == 2
    assert LEASE_LOST.get() is False


def test_a_failed_keep_awake_lease_does_not_fail_the_fork(monkeypatch):
    """A lease the API keeps refusing -- retryable 5xx, all six attempts
    -- is exhausted on the verdict schedule without real backoff sleeps,
    recorded and reported: the run continues, and the lease-lost verdict
    the body reads is what sends the coordinator's task hold to this
    runner."""

    class LeaseFails(FakeSprites):
        def keep_awake(self, name, duration_ms):
            attempts.append(name)
            raise BoundaryError("Sprites HTTP 500 for POST keep-awake")

    from atlas_reviewer.runner import LEASE_LOST

    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
    attempts: list[str] = []
    api = LeaseFails(rules=OK_RULES)
    _prepared_base(api)
    seen: dict[str, bool] = {}

    def body(session):
        seen["lease_lost"] = LEASE_LOST.get()
        return "ran"

    report = run_session(
        api, MemoryLedger(), body, name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert len(attempts) == 7, attempts
    assert seen["lease_lost"] is True


def test_a_forked_runner_verifies_its_memory_cap():
    """The fork inherits the base's memory cap, and the inherited value is
    read back like the base's own is: the same verification call the
    create path makes, against the fork's own record."""
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert [c for c in api.calls if c[0] == "set_memory_limit" and NAME in c] != []


def test_a_transient_loss_on_the_forks_memory_read_back_is_retried(
    tmp_path, monkeypatch
):
    """The fork's memory read-back is a control-plane call like the
    create path's and the egress read-back's, so a stalled or 5xx answer
    there is retried on the verdict schedule instead of failing the fork
    on a loss -- the retry that keeps a transient transport fault from
    becoming a lens's fallback."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
    api = FakeSprites(rules=OK_RULES)
    _prepared_base(api)
    attempts = []

    def memory_read_back_sometimes_lost(name, limit_mb):
        attempts.append(1)
        if len(attempts) == 1:
            exc = BoundaryError("Sprites HTTP 500 for GET the runner")
            exc.http_status = 500
            raise exc
        return FakeSprites.set_memory_limit(api, name, limit_mb)

    api.set_memory_limit = memory_read_back_sometimes_lost
    report = run_session(
        api, MemoryLedger(), lambda s: "ran", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert len(attempts) == 2


def test_an_inherited_policy_that_reads_back_open_fails_the_fork(tmp_path):
    """The fork inherits the base's deny-all, and the read-back is what
    proves it landed: a fork whose inherited policy reads back as
    anything but deny-all raises `PolicyNotEnforcedError` at the fork
    call site -- the enforcement evidence the whole review phase rests
    on -- and nothing of the review runs on it."""
    api = FakeSprites(rules=OK_RULES, policy_read_back={"rules": []})
    _prepared_base(api)
    report = run_session(
        api, MemoryLedger(), lambda s: "nope", name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(_BASE, _CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.FAILED
    assert "deny-all" in report.note or "policy" in report.note


def test_a_fork_retry_stays_inside_the_run_deadline(tmp_path, monkeypatch):
    """The fork's rate-limit waits run on the run's own deadline: a fork
    the API rate-limits past the runner's wall stops at the deadline --
    DEADLINE_EXCEEDED, never a hang -- with the waits bounded by what the
    wall has left."""
    clock = FakeClock()
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)

    class AlwaysLimited(FakeSprites):
        def fork(self, name, checkpoint_id, new_name, timeout_s):
            self._record("fork", name, checkpoint_id, new_name)
            raise RateLimitedError("Sprites HTTP 429 for POST fork", retry_after=30.0)

    api = AlwaysLimited(rules=OK_RULES)
    _prepared_base(api)
    report = run_session(
        api, MemoryLedger(), lambda s: "nope", name=NAME, deadline_s=5.0,
        clock=clock, fork_from=(_BASE, _CHECKPOINT),
        create_retries=6,
    )  # fmt: skip
    assert report.status is RunnerStatus.DEADLINE_EXCEEDED


def test_the_suite_default_makes_the_runner_sleep_a_no_op() -> None:
    """The autouse fixture in conftest.py keeps a retry loop that a test did
    not patch from sleeping for real (issue #1038): a mutant that drops the
    fixture leaves `_sleep` waiting out its argument."""
    from atlas_reviewer import runner

    started = time.monotonic()
    runner._sleep(6.0)
    assert time.monotonic() - started < 3.0
