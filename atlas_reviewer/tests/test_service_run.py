# SPDX-License-Identifier: MIT
"""The service runs the selected mode's review command and reads its draft."""

import argparse
import dataclasses
import io
import itertools
import json
import os
import re
import signal
import subprocess
import sys
import threading
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer import cli, service_run, service_status
from atlas_reviewer.attestation import (
    AttemptOutcome,
    Attestation,
    Cause,
    CheckedFinding,
)
from atlas_reviewer.coordinator import LensResult, render_draft, synthesize
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.lens_contract import (
    Attribution,
    Finding,
    LineRange,
    Route,
    Severity,
    Valence,
)
from atlas_reviewer.ports import (
    EXIT_HEAD_MOVED,
    EXIT_SOURCE_REFUSED,
    EXIT_SOURCE_TOO_LARGE,
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    TransportTimeoutError,
)
from atlas_reviewer.quotes import QuoteSource
from atlas_reviewer.redact import Redactor
from atlas_reviewer.review_wide import InstallationLimits, installation_limits
from atlas_reviewer.service import ServiceError, config_from_env
from atlas_reviewer.service_post import (
    comment_payload,
    error_marker_for,
    marker_for,
    post_key,
    render_comment,
)
from atlas_reviewer.service_run import (
    APP_KEY_ENV,
    CLEANUP_WAIT_S,
    MAX_SERVICE_DEADLINE_S,
    MINT_UNAVAILABLE,
    MODE_AGENTIC,
    MODE_ONESHOT,
    READ_TOKEN_ENV,
    REVIEW_DEADLINE_S,
    SERVICE_DEADLINE_ENV,
    SERVICE_MODE_ENV,
    WEBHOOK_SECRET_ENV,
    DraftParseError,
    ReviewRun,
    RunConfig,
    RunTrace,
    _outcome,
    _read_token,
    _stop,
    apply_severity_floor,
    child_env,
    finding_class,
    make_runner,
    review_argv,
    round_log_path,
    run_dir,
    run_process,
    section,
    service_deadline,
    service_mode,
    summarize_draft,
)
from atlas_reviewer.service_status import (
    DEADLINE,
    INTERNAL_ERROR,
    KILLED,
    SUPERSEDED,
)

from .helpers import FIXTURE, cut_answer, ok
from .helpers import HEAD as FIXTURE_HEAD

SECRET = "webhook-secret-value"
SHA = "c" * 40
REPO = "brandondees/code-quality-atlas"
DRAFT = """\
<!-- atlas-review-status: {"review_event": "APPROVE", "proposed_event": "APPROVE", "coverage_complete": false, "changed_files": 2, "unreviewed_files": 1} -->
Not reviewed in full: `"src/a.py"`

## Review lenses

| Lens | Status | Characters | Chosen as | Why not run |
| --- | --- | --- | --- | --- |
| tracing-correctness-and-invariants | run whole | 10 | critical |  |
| reviewing-concurrency-and-async | NOT RUN | 10 | critical | over the character budget |

## Controller notes

- Diff coverage after the model calls: PARTIAL. 1 of 1 file(s) in full.

## Omissions and limits hit

| Source | Limit | Detail |
| --- | --- | --- |
| pull request diff | too large for one review pass | kept 1 |

## Model usage

- reserved $1.00 actual $0.10
"""


def test_the_run_directory_names_the_repository():
    path = run_dir(Path("state"), PrEvent("alice/widgets", 7, "a" * 40))
    assert path.name.startswith("alice-widgets-7-")


def test_the_child_does_not_receive_root_as_home():
    env = child_env({"HOME": "/root", "PATH": "/usr/bin"})
    assert env["HOME"] == "/home/atlas"
    assert "/root" not in env.values()


def test_the_advisory_off_switch_reaches_the_child():
    """D1321: the operator's `ATLAS_DEPENDENCY_ADVISORIES=0` must reach
    the review that does the lookup, or it turns nothing off."""
    env = child_env({"ATLAS_DEPENDENCY_ADVISORIES": "0", "PATH": "/usr/bin"})
    assert env["ATLAS_DEPENDENCY_ADVISORIES"] == "0"


def test_the_child_receives_only_the_allowlist():
    env = child_env(
        {
            WEBHOOK_SECRET_ENV: "s" * 16,
            APP_KEY_ENV: "pem-secret-value",
            "ATLAS_SPRITES_TOKEN": "sprite",
            "ATLAS_OPENROUTER_API_KEY": "sk-or",
            "FLY_API_TOKEN": "fly-token-value",
            "ATLAS_GITHUB_APP_ID": "5648875",
            "PATH": "/usr/bin",
        },
        token="ghs_read",
    )
    assert env == {
        "ATLAS_SPRITES_TOKEN": "sprite",
        "ATLAS_OPENROUTER_API_KEY": "sk-or",
        "PATH": "/usr/bin",
        READ_TOKEN_ENV: "ghs_read",
    }


def test_the_child_env_carries_the_backend_selection_and_the_beta_token():
    """The Sprites 2 selection reaches the review child: the backend
    variable and the beta organization's token are both on the allowlist,
    so a deployment that selects `sprites2` on the service does not have
    the child silently fall back to Sprites 1 and then fail demanding the
    Sprites 1 token a v2-only deployment does not hold."""
    env = child_env(
        {
            "ATLAS_SPRITES_BACKEND": "sprites2",
            "ATLAS_SPRITES2_TOKEN": "org2-secret-value",
            "PATH": "/usr/bin",
        },
    )
    assert env["ATLAS_SPRITES_BACKEND"] == "sprites2"
    assert env["ATLAS_SPRITES2_TOKEN"] == "org2-secret-value"


def test_the_child_env_carries_the_preapproved_test_commands():
    env = child_env(
        {
            "ATLAS_PREAPPROVED_TEST_COMMANDS": "brandondees/gentle-ember=npm test",
            "PATH": "/usr/bin",
        },
    )
    assert env["ATLAS_PREAPPROVED_TEST_COMMANDS"] == "brandondees/gentle-ember=npm test"


def test_the_child_env_gains_the_openinference_export_settings():
    """When the operator sets the OpenInference export settings, the
    agentic child receives them and exports its spans to Phoenix
    (D105's stack). Kills dropping the endpoint, the headers or the
    bodies flag from the allowlist."""
    parent = {
        "ATLAS_OTEL_ENDPOINT": "https://phoenix.example.invalid/v1/traces",
        "ATLAS_OTEL_HEADERS": "authorization=Bearer otel-secret-value",
        "ATLAS_OTEL_EXPORT_BODIES": "1",
        "PATH": "/usr/bin",
    }
    env = child_env(parent)
    assert env["ATLAS_OTEL_ENDPOINT"] == "https://phoenix.example.invalid/v1/traces"
    assert env["ATLAS_OTEL_HEADERS"] == "authorization=Bearer otel-secret-value"
    assert env["ATLAS_OTEL_EXPORT_BODIES"] == "1"


def test_the_child_env_carries_no_openinference_names_when_unset():
    env = child_env({"PATH": "/usr/bin"})
    assert "ATLAS_OTEL_ENDPOINT" not in env
    assert "ATLAS_OTEL_HEADERS" not in env
    assert "ATLAS_OTEL_EXPORT_BODIES" not in env


def test_the_export_headers_value_is_a_scrubbed_secret():
    """The headers value carries the collector's credential: the
    parent's scrubber covers it, so the child's stderr tail and any run
    record that quotes it never carry the value. Kills adding the
    headers to the child allowlist without registering its value — and
    registering only the whole line, which misses a leak that quotes one
    pair or a token with its scheme split off (round-1 review of #955,
    M1)."""
    from atlas_reviewer.credentials import secret_values

    env = {
        "ATLAS_OTEL_HEADERS": (
            "authorization=Bearer otel-secret-value,x-api-key=sk-1234567890,other=y"
        ),
        "ATLAS_OTEL_ENDPOINT": "https://phoenix.example.invalid/v1/traces",
    }
    held = secret_values(env)
    # The whole line, as a leak that quotes it verbatim.
    assert (
        "authorization=Bearer otel-secret-value,x-api-key=sk-1234567890,other=y" in held
    )
    # Each pair's value the child's own exporter extracts, long enough
    # to scrub; the too-short `y` is not a secret-shaped value.
    assert "Bearer otel-secret-value" in held
    assert "otel-secret-value" in held
    assert "sk-1234567890" in held
    assert "y" not in held
    # The endpoint is a setting, not a credential: it is not scrubbed,
    # and a redactor that scrubbed it would shred every run's log.
    assert "https://phoenix.example.invalid/v1/traces" not in held


def test_the_export_headers_basic_scheme_token_is_a_scrubbed_secret():
    """The same extractor a `Basic` value rides: the pair's whole value
    and the scheme-stripped credential are both held. Kills a scrubber
    that only knows the `Bearer` shape."""
    from atlas_reviewer.credentials import secret_values

    env = {
        "ATLAS_OTEL_HEADERS": "Authorization=Basic dXNlcjpwYXNzd29yZDEyMw==",
    }
    held = secret_values(env)
    assert "Basic dXNlcjpwYXNzd29yZDEyMw==" in held
    assert "dXNlcjpwYXNzd29yZDEyMw==" in held


def test_the_child_process_starts_without_the_app_key(tmp_path):
    seen: dict[str, dict[str, str]] = {}

    def popen(argv, env, stdout, stderr):
        seen["env"] = dict(env)
        return _Proc(3)

    parent = {
        APP_KEY_ENV: "pem-secret-value",
        "ATLAS_OPENROUTER_API_KEY": "sk-or-secret",
        "ATLAS_SPRITES_TOKEN": "sprite-secret",
        WEBHOOK_SECRET_ENV: "webhook-secret-value",
        "FLY_API_TOKEN": "fly-token-value",
    }
    runner = make_runner(
        RunConfig("offline", False, tmp_path),
        parent,
        popen=popen,
        read_token=lambda _env, _event: ("ghs_read", ""),
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    child = seen["env"]
    assert APP_KEY_ENV not in child
    assert "pem-secret-value" not in child.values()
    assert WEBHOOK_SECRET_ENV not in child
    assert child["ATLAS_OPENROUTER_API_KEY"] == "sk-or-secret"
    assert child["ATLAS_SPRITES_TOKEN"] == "sprite-secret"
    assert child[READ_TOKEN_ENV] == "ghs_read"
    assert "FLY_API_TOKEN" not in child


def test_the_child_receives_the_route_settings_and_the_agentic_limits():
    from atlas_reviewer.agentic_config import ENV as LIMIT_ENV
    from atlas_reviewer.openrouter import (
        ENV_ALLOW_SAFETY_RETENTION,
        ENV_KEY_CEILING_USD,
        ENV_MODEL,
        ENV_PROVIDERS,
        ENV_REQUIRE_ZDR,
    )

    parent = {
        ENV_MODEL: "z-ai/glm-5.3",
        ENV_PROVIDERS: "amazon-bedrock",
        ENV_ALLOW_SAFETY_RETENTION: "true",
        ENV_REQUIRE_ZDR: "false",
        ENV_KEY_CEILING_USD: "4",
        "ATLAS_REPO_CEILING_MAX_USD": "25",
        "ATLAS_REPO_DAILY_BUDGET_USD": "100",
        "ATLAS_MAX_CALLS": "4",
        "ATLAS_MAX_TURNS": "4",
        "ATLAS_MAX_INPUT_TOKENS": "8000",
        "ATLAS_MAX_OUTPUT_TOKENS": "65536",
        "ATLAS_REASONING_MAX_TOKENS": "1000",
        "ATLAS_RESERVATION_USD": "1",
        "ATLAS_LENS_WALL_S": "60",
        "ATLAS_REVIEW_WALL_S": "120",
        "ATLAS_PER_LENS_CALLS": "50",
        "ATLAS_PER_LENS_USD": "5",
        "ATLAS_REVIEW_CEILING_USD": "10",
        "ATLAS_TEST_TIMEOUT_S": "240",
        "ATLAS_SWEEP_LENSES": "reviewing-test-quality",
        "ATLAS_NOT_A_CHILD_SETTING": "dropped",
        "FLY_API_TOKEN": "fly-token-value",
        APP_KEY_ENV: "pem-secret-value",
        WEBHOOK_SECRET_ENV: "s" * 16,
        "PATH": "/usr/bin",
    }
    env = child_env(parent, token="ghs_read")
    assert env[ENV_MODEL] == "z-ai/glm-5.3"
    assert env[ENV_PROVIDERS] == "amazon-bedrock"
    assert env[ENV_ALLOW_SAFETY_RETENTION] == "true"
    assert env[ENV_REQUIRE_ZDR] == "false"
    assert env[ENV_KEY_CEILING_USD] == "4"
    # The per-tenant clamp variable rides along (config slice S9): the
    # child clamps a repo-raised ceiling with it; the daily budget does
    # not travel, because the parent enforces it.
    assert env["ATLAS_REPO_CEILING_MAX_USD"] == "25"
    assert "ATLAS_REPO_DAILY_BUDGET_USD" not in env
    for name in LIMIT_ENV.values():
        assert env.get(name) == parent.get(name)
    assert env["ATLAS_PER_LENS_CALLS"] == "50"
    assert env["ATLAS_PER_LENS_USD"] == "5"
    assert env["ATLAS_REVIEW_CEILING_USD"] == "10"
    # The execution tools' per-process test clock rides along (D80's
    # 2026-11-26 environment update): a setting, not a credential.
    assert env["ATLAS_TEST_TIMEOUT_S"] == "240"
    # The mutant pre-pass's lens set rides along too (D80's sweep).
    assert env["ATLAS_SWEEP_LENSES"] == "reviewing-test-quality"
    assert "ATLAS_NOT_A_CHILD_SETTING" not in env
    assert "FLY_API_TOKEN" not in env
    assert APP_KEY_ENV not in env
    assert WEBHOOK_SECRET_ENV not in env
    assert env["PATH"] == "/usr/bin"
    assert env[READ_TOKEN_ENV] == "ghs_read"


def test_a_stop_waits_out_sprite_cleanup_before_sigkill():
    import inspect

    from atlas_reviewer.runner import CLEANUP_BUDGET_S
    from atlas_reviewer.sprites_api import SpritesClient

    window = inspect.signature(SpritesClient.__init__).parameters["timeout_s"].default
    assert CLEANUP_WAIT_S >= CLEANUP_BUDGET_S + window

    class Proc:
        def __init__(self) -> None:
            self.killed = False
            self.waits: list[float] = []
            self._done = False

        def poll(self) -> int | None:
            return 0 if self._done else None

        def send_signal(self, _sig: int) -> None:
            return None

        def wait(self, timeout: float) -> int:
            self.waits.append(timeout)
            if not self._done and timeout < CLEANUP_BUDGET_S + window:
                raise subprocess.TimeoutExpired("review", timeout)
            self._done = True
            return 0

        def kill(self) -> None:
            self.killed = True
            self._done = True

    proc = Proc()
    _stop(proc)  # type: ignore[arg-type]
    assert proc.killed is False
    assert proc.waits[0] >= CLEANUP_BUDGET_S + window


def test_the_child_does_not_receive_the_app_private_key():
    env = child_env(
        {
            WEBHOOK_SECRET_ENV: "s" * 16,
            APP_KEY_ENV: "pem-secret-value",
            "ATLAS_SPRITES_TOKEN": "sprite",
        },
        token="ghs_read",
    )
    assert APP_KEY_ENV not in env
    assert WEBHOOK_SECRET_ENV not in env
    assert env[READ_TOKEN_ENV] == "ghs_read"
    assert env["ATLAS_SPRITES_TOKEN"] == "sprite"


def test_the_child_env_is_enough_for_the_agentic_command_to_reach_github(
    monkeypatch,
):
    """The boundary between the service parent and the review child: the
    parent passes one read-only installation token and no App credentials,
    and the agentic command the child runs must wire its GitHub client
    from exactly that env. The first live agentic run died here, demanding
    the App id the child must never hold."""
    parent = {
        "ATLAS_OPENROUTER_API_KEY": "sk-or",
        "ATLAS_SPRITES_TOKEN": "sprite",
        "PATH": "/usr/bin",
    }
    env = child_env(parent, token="ghs_read")
    seen = {}

    class Client:
        def __init__(self, _transport, tokens):
            seen["tokens"] = tokens

    monkeypatch.setattr(cli, "GitHubClient", Client)
    cli._live_github(
        argparse.Namespace(include_issues=False),
        env,
        PrEvent(REPO, 7, SHA),
        cli._Credentials(env),
    )
    assert isinstance(seen["tokens"], cli._FixedToken)
    assert seen["tokens"].token() == "ghs_read"


def test_the_agentic_command_without_the_parent_token_refuses_clearly(monkeypatch):
    """A parent that failed to mint and pass the token leaves the child
    with no GitHub credential at all. The agentic command then fails at
    boot with the same clear usage error a standalone run without App
    credentials gets -- naming the App id, the credential only the
    standalone path holds -- instead of starting with broken wiring."""
    env = child_env({"ATLAS_SPRITES_TOKEN": "sprite", "PATH": "/usr/bin"})
    monkeypatch.setattr(
        cli, "AppInstallationTokens", lambda *a, **k: pytest.fail("minted")
    )
    with pytest.raises(cli.UsageError) as raised:
        cli._live_github(
            argparse.Namespace(include_issues=False),
            env,
            PrEvent(REPO, 7, SHA),
            cli._Credentials(env),
        )
    assert "ATLAS_GITHUB_APP_ID" in str(raised.value)


def test_the_read_token_mints_issues_read_too(monkeypatch):
    """The parent's mint includes issues read. The mint happens before the
    child exists and `review_argv` builds no --include-issues flag a
    conditional mint could key on, so the grant rides along on every
    mint; the token stays read-only over the one repository. The
    repository Metadata read rides along too (issue #1052): every App
    installation holds it, and the requester policy's
    collaborator-permission lookup names it in the mints it rides on."""
    seen = {}

    class Tokens:
        def __init__(self, _transport, _clock, **kwargs):
            seen.update(kwargs)

        def token(self):
            return "ghs_read"

    monkeypatch.setattr("atlas_reviewer.github_auth.AppInstallationTokens", Tokens)
    token, error = _read_token(
        {
            APP_KEY_ENV: "pem-secret-value",
            "ATLAS_GITHUB_APP_ID": "5648875",
            "ATLAS_GITHUB_INSTALLATION_ID": "12345",
        },
        PrEvent(REPO, 7, SHA),
    )
    assert (token, error) == ("ghs_read", "")
    assert seen["permissions"] == {
        "contents": "read",
        "checks": "read",
        "actions": "read",
        "pull_requests": "read",
        "issues": "read",
        "metadata": "read",
    }


def test_a_failed_mint_names_the_permissions_it_asked_for(monkeypatch):
    """A mint refused by GitHub is self-diagnosing: the error names every
    read permission the installation must grant and hints that it may be
    missing one, and it never carries the key. The optional reads (D1254)
    are not named: the mint retries without them."""

    class Refusing:
        def __init__(self, *a, **k):
            raise RuntimeError("403 from the installation")

    monkeypatch.setattr("atlas_reviewer.github_auth.AppInstallationTokens", Refusing)
    _token, error = _read_token(
        {
            APP_KEY_ENV: "pem-secret-value",
            "ATLAS_GITHUB_APP_ID": "5648875",
            "ATLAS_GITHUB_INSTALLATION_ID": "12345",
        },
        PrEvent(REPO, 7, SHA),
    )
    for permission in ("contents", "pull_requests", "metadata"):
        assert f"{permission} read" in error
    for optional in ("checks", "actions", "issues"):
        assert f"{optional} read" not in error
    assert "is a permission missing" in error
    assert "pem-secret-value" not in error


MINT_ENV = {
    APP_KEY_ENV: "pem-secret-value",
    "ATLAS_GITHUB_APP_ID": "5648875",
    "ATLAS_GITHUB_INSTALLATION_ID": "12345",
}


def _minted():
    return ok(
        {
            "token": "ghs_read",
            "expires_at": "2999-01-01T00:00:00Z",
            "permissions": {"contents": "read"},
        },
        status=201,
    )


def _mints(monkeypatch, *answers):
    """`_read_token`'s live path over scripted answers: the requests it
    sends, and the waits between them."""
    sent: list[tuple[str, str]] = []
    waits: list[float] = []
    pending = list(answers)

    class Live:
        def request(self, method, url, *_args, **_kw):
            sent.append((method, url))
            answer = pending.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr("atlas_reviewer.http.UrllibTransport", Live)
    monkeypatch.setattr("atlas_reviewer.retry.time.sleep", waits.append)
    monkeypatch.setattr("jwt.encode", lambda *_args, **_kw: "a.b.c")
    return sent, waits


@pytest.mark.parametrize(
    "passing",
    [
        TransportTimeoutError("timed out"),
        BoundaryError("connection refused"),
        ok(status=502),
        ok(status=403, headers={"Retry-After": "2"}),
    ],
)
def test_a_mint_lost_in_passing_is_sent_again_and_the_review_starts(
    monkeypatch, tmp_path, passing
):
    """Issue #1392: the mint ran once, after the job was claimed, so one
    timeout cost the review and blamed the App's permissions."""
    sent, waits = _mints(monkeypatch, passing, _minted())
    started: list[object] = []

    def popen(_argv, **kwargs):
        started.append(kwargs["env"][READ_TOKEN_ENV])
        return _Proc(0)

    make_runner(
        RunConfig("offline", False, tmp_path),
        MINT_ENV,
        popen=popen,
        sleeper=lambda _seconds: None,
    )(PrEvent(REPO, 7, SHA), threading.Event())
    assert started == ["ghs_read"]
    assert (len(sent), len(waits)) == (2, 1)


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (TransportTimeoutError("timed out"), "TransportTimeoutError"),
        (ok(status=503), "HTTP 503"),
        (ok(status=500), "HTTP 500"),
        (ok(status=403, headers={"Retry-After": "9"}), "HTTP 403, rate limited"),
    ],
)
def test_a_mint_that_keeps_failing_in_passing_does_not_blame_a_permission(
    monkeypatch, answer, why
):
    from atlas_reviewer.service_status import REFUSED, phase_for_error

    _mints(monkeypatch, *[answer] * 3)
    token, error = _read_token(MINT_ENV, PrEvent(REPO, 7, SHA))
    assert (token, error) == ("", f"{MINT_UNAVAILABLE} ({why})")
    assert phase_for_error(error) == (REFUSED, "github-unavailable")


def test_a_mint_github_refuses_is_sent_once_and_names_the_permissions(monkeypatch):
    sent, waits = _mints(monkeypatch, ok(status=403))
    _token, error = _read_token(MINT_ENV, PrEvent(REPO, 7, SHA))
    assert error == (
        "could not mint a read token (MintError): the installation must grant "
        "contents read, pull_requests read, metadata read; is a permission missing?"
    )
    assert (len(sent), waits) == (1, [])


def test_a_cut_422_mints_without_the_optional_reads_at_once(monkeypatch):
    sent, waits = _mints(monkeypatch, cut_answer(422), _minted())
    assert _read_token(MINT_ENV, PrEvent(REPO, 7, SHA)) == ("ghs_read", "")
    assert (len(sent), waits) == (2, [])


def test_a_token_refresh_for_a_waiting_worker_is_not_retried(monkeypatch):
    """The worker's request waits `FETCH_TIMEOUT_S`; a refresh that fails
    keeps the token minted at submit, so waiting here would lose the run."""
    sent, waits = _mints(monkeypatch, ok(status=502))
    assert _read_token(MINT_ENV, PrEvent(REPO, 7, SHA), retry=False)[0] == ""
    assert (len(sent), waits) == (1, [])


def test_a_bad_app_id_does_not_start_the_child_or_echo_the_key(tmp_path):
    started: list[object] = []

    def popen(*_args, **_kwargs):
        started.append(True)
        return _Proc(0)

    runner = make_runner(
        RunConfig("offline", False, tmp_path),
        {APP_KEY_ENV: "super-secret-pem", "ATLAS_GITHUB_APP_ID": "nope"},
        popen=popen,
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert started == []
    assert result.ok is False
    assert "super-secret-pem" not in result.error


def test_the_mode_selects_the_child_command(tmp_path):
    event = PrEvent(REPO, 42, SHA)
    oneshot = review_argv(
        RunConfig("offline", False, tmp_path, MODE_ONESHOT), tmp_path / "run", event
    )
    agentic = review_argv(
        RunConfig("offline", False, tmp_path, MODE_AGENTIC), tmp_path / "run", event
    )
    for argv in (oneshot, agentic):
        assert argv[1:4] == ["-m", "atlas_reviewer", "--state-dir"]
        assert "--provider" in argv and "offline" in argv
        assert "APPROVE" not in argv and "REQUEST_CHANGES" not in argv
    assert "review" in oneshot and "agentic-review" not in oneshot
    assert "agentic-review" in agentic and "review" not in agentic
    event_at = oneshot.index("--event")
    out_at = oneshot.index("--out")
    events_at = oneshot.index("--events")
    assert agentic[event_at + 1] == oneshot[event_at + 1]
    assert agentic[out_at + 1] == oneshot[out_at + 1]
    assert agentic[events_at + 1] == oneshot[events_at + 1]
    live = review_argv(
        RunConfig("openrouter", True, tmp_path, MODE_ONESHOT), tmp_path / "run", event
    )
    assert live[-1] == "--allow-live-inference"
    live_agentic = review_argv(
        RunConfig("openrouter", True, tmp_path, MODE_AGENTIC), tmp_path / "run", event
    )
    assert live_agentic[-1] == "--allow-live-inference"
    env = child_env({WEBHOOK_SECRET_ENV: SECRET, "ATLAS_SPRITES_TOKEN": "sprite"})
    assert WEBHOOK_SECRET_ENV not in env
    assert env["ATLAS_SPRITES_TOKEN"] == "sprite"


def test_the_agentic_child_reviews_with_a_per_pr_round_log(tmp_path):
    """D74: the service's round log is keyed by repository and pull
    request, so a later head of the same pull request reads the earlier
    rounds. The path sits outside the per-head run directory -- the
    mutant that keys it by head fails here -- and the oneshot child gets
    none: the one-shot `review` command has no round log."""
    first = PrEvent(REPO, 42, SHA)
    second = PrEvent(REPO, 42, "d" * 40)
    agentic = review_argv(
        RunConfig("offline", False, tmp_path, MODE_AGENTIC), tmp_path / "run", first
    )
    round_at = agentic.index("--round-log")
    flagged = Path(agentic[round_at + 1])
    assert flagged == tmp_path / "rounds" / "brandondees-code-quality-atlas-42.jsonl"
    assert run_dir(tmp_path, first) not in flagged.parents
    later = review_argv(
        RunConfig("offline", False, tmp_path, MODE_AGENTIC), tmp_path / "run", second
    )
    assert later[later.index("--round-log") + 1] == str(flagged)
    oneshot = review_argv(
        RunConfig("offline", False, tmp_path, MODE_ONESHOT), tmp_path / "run", first
    )
    assert "--round-log" not in oneshot


def test_a_case_renamed_repository_resolves_to_the_same_round_log(tmp_path):
    """D74 round 1, N1: the filename key is the reader's key -- a
    case-only repository rename keeps the pull request's log instead of
    silently starting a fresh one under the missing-file-is-first-round
    rule."""
    upper = PrEvent("Org/Repo", 42, SHA)
    lower = PrEvent("org/repo", 42, SHA)
    assert round_log_path(tmp_path, upper) == round_log_path(tmp_path, lower)
    assert round_log_path(tmp_path, lower) == tmp_path / "rounds" / "org-repo-42.jsonl"


def test_the_default_mode_is_agentic_and_an_unknown_mode_fails_closed():
    assert service_mode({}) == MODE_AGENTIC
    assert service_mode({SERVICE_MODE_ENV: "oneshot"}) == MODE_ONESHOT
    assert service_mode({SERVICE_MODE_ENV: "agentic"}) == MODE_AGENTIC
    with pytest.raises(ValueError) as refused:
        service_mode({SERVICE_MODE_ENV: "fast"})
    assert "ATLAS_SERVICE_MODE" in str(refused.value)
    assert "fast" in str(refused.value)
    with pytest.raises(ValueError):
        RunConfig("offline", False, Path("state"), "fast")


def test_the_service_deadline_is_configurable_and_bounded():
    assert service_deadline({}, mode=MODE_ONESHOT) == REVIEW_DEADLINE_S
    assert service_deadline({SERVICE_DEADLINE_ENV: "3600"}, mode=MODE_ONESHOT) == 3600.0
    for raw in ("0", "-5", "30", "abc", "20000", "nan", "inf"):
        with pytest.raises(ValueError) as refused:
            service_deadline({SERVICE_DEADLINE_ENV: raw}, mode=MODE_ONESHOT)
    assert SERVICE_DEADLINE_ENV in str(refused.value)


def test_the_agentic_deadline_defaults_to_the_bound_ceiling():
    # The parent deadline is a backstop in agentic mode: the child's own
    # derived wall (D68's lens wall times the waves, from a plan the
    # parent cannot see) and the dollar ceiling are the real limits, so
    # the unset default is the bound's ceiling, shared with the bound
    # check -- not the configured wall plus a margin, which a plan of 4
    # or more lenses at pool 1 outgrows.
    assert service_deadline({}, mode=MODE_AGENTIC) == MAX_SERVICE_DEADLINE_S
    # The child's limits are still validated at boot with the default.
    with pytest.raises(ValueError) as refused:
        service_deadline({"ATLAS_REVIEW_WALL_S": "abc"}, mode=MODE_AGENTIC)
    assert "ATLAS_REVIEW_WALL_S" in str(refused.value)
    # An operator-raised child wall does not change the ceiling default.
    assert (
        service_deadline({"ATLAS_REVIEW_WALL_S": "7200"}, mode=MODE_AGENTIC)
        == MAX_SERVICE_DEADLINE_S
    )


def test_a_wall_cap_above_the_parents_deadline_refuses_at_boot():
    """D1163: a configured size-scaled wall cap the parent's deadline
    cannot cover would let a big diff's review be SIGTERMed with no post."""
    from atlas_reviewer.review_wide import ENV_REVIEW_WALL_MAX_S

    with pytest.raises(ValueError) as refused:
        service_deadline(
            {SERVICE_DEADLINE_ENV: "5000", ENV_REVIEW_WALL_MAX_S: "7200"},
            mode=MODE_AGENTIC,
        )
    assert ENV_REVIEW_WALL_MAX_S in str(refused.value)
    assert "5000" in str(refused.value)
    with pytest.raises(ValueError, match=ENV_REVIEW_WALL_MAX_S):
        service_deadline({ENV_REVIEW_WALL_MAX_S: "20000"}, mode=MODE_AGENTIC)
    with pytest.raises(ValueError, match=ENV_REVIEW_WALL_MAX_S):
        service_deadline({ENV_REVIEW_WALL_MAX_S: "abc"}, mode=MODE_AGENTIC)
    # A cap equal to the deadline leaves the child no time to write its
    # draft: the wall stop and the SIGTERM race. The headroom is required.
    with pytest.raises(ValueError, match="90 s below"):
        service_deadline(
            {SERVICE_DEADLINE_ENV: "7200", ENV_REVIEW_WALL_MAX_S: "7200"},
            mode=MODE_AGENTIC,
        )
    with pytest.raises(ValueError, match=ENV_REVIEW_WALL_MAX_S):
        service_deadline(
            {SERVICE_DEADLINE_ENV: "7200", ENV_REVIEW_WALL_MAX_S: "7111"},
            mode=MODE_AGENTIC,
        )
    assert (
        service_deadline(
            {SERVICE_DEADLINE_ENV: "7200", ENV_REVIEW_WALL_MAX_S: "7110"},
            mode=MODE_AGENTIC,
        )
        == 7200.0
    )
    # An unset cap is not a contradiction: `child_env` hands the child
    # the deadline as its cap.
    assert service_deadline({SERVICE_DEADLINE_ENV: "5000"}, mode=MODE_AGENTIC) == 5000


def test_the_child_gets_the_parents_deadline_less_headroom_as_its_wall_cap():
    from atlas_reviewer.review_wide import ENV_REVIEW_WALL_MAX_S
    from atlas_reviewer.service_run import WALL_CAP_HEADROOM_S

    assert ENV_REVIEW_WALL_MAX_S not in child_env({})
    capped = child_env({SERVICE_DEADLINE_ENV: "5000"})
    # The deadline less the headroom: a wall equal to the deadline would
    # race the parent's SIGTERM.
    assert capped[ENV_REVIEW_WALL_MAX_S] == "4910"
    assert WALL_CAP_HEADROOM_S == 90
    # A deadline equal to the default cap is capped too; one that leaves
    # the headroom above it is not.
    assert child_env({SERVICE_DEADLINE_ENV: "10800"})[ENV_REVIEW_WALL_MAX_S] == "10710"
    assert ENV_REVIEW_WALL_MAX_S not in child_env({SERVICE_DEADLINE_ENV: "10890"})
    # The smallest deadline still yields a positive cap.
    assert child_env({SERVICE_DEADLINE_ENV: "60"})[ENV_REVIEW_WALL_MAX_S] == "1"
    assert SERVICE_DEADLINE_ENV not in capped
    # A deadline at or above the default cap leaves the default in force.
    assert ENV_REVIEW_WALL_MAX_S not in child_env({SERVICE_DEADLINE_ENV: "14400"})
    assert ENV_REVIEW_WALL_MAX_S not in child_env({SERVICE_DEADLINE_ENV: "abc"})
    # The operator's own cap is passed as set.
    own = child_env({SERVICE_DEADLINE_ENV: "5000", ENV_REVIEW_WALL_MAX_S: "4000"})
    assert own[ENV_REVIEW_WALL_MAX_S] == "4000"


def test_an_agentic_deadline_below_the_child_wall_refuses_at_boot():
    from atlas_reviewer.lens_loop import DEFAULT_REVIEW_WALL_S

    with pytest.raises(ValueError) as refused:
        service_deadline({SERVICE_DEADLINE_ENV: "1200"}, mode=MODE_AGENTIC)
    assert "review wall" in str(refused.value)
    assert str(int(DEFAULT_REVIEW_WALL_S)) in str(refused.value)
    # The headroom above the configured wall is accepted, and the ceiling holds.
    assert service_deadline({SERVICE_DEADLINE_ENV: "3690"}, mode=MODE_AGENTIC) == 3690.0
    with pytest.raises(ValueError):
        service_deadline({SERVICE_DEADLINE_ENV: "20000"}, mode=MODE_AGENTIC)
    # A configured child wall the ceiling cannot cover refuses too -- on
    # the default path as well, where the boot would otherwise carry a
    # 14,400 s deadline below the child's wall and kill every review it
    # queues.
    for env in (
        {"ATLAS_REVIEW_WALL_S": "20000"},
        {"ATLAS_REVIEW_WALL_S": "20000", SERVICE_DEADLINE_ENV: "7200"},
    ):
        with pytest.raises(ValueError) as refused:
            service_deadline(env, mode=MODE_AGENTIC)
        assert "ATLAS_REVIEW_WALL_S" in str(refused.value)
        assert "lower ATLAS_REVIEW_WALL_S" in str(refused.value)


@pytest.mark.parametrize(
    "env",
    [
        # At its wall the child still ends its lenses and writes its draft.
        {SERVICE_DEADLINE_ENV: "3600"},
        {SERVICE_DEADLINE_ENV: "3689"},
        {SERVICE_DEADLINE_ENV: "14400", "ATLAS_REVIEW_WALL_S": "14400"},
        # The unset deadline is the ceiling, which leaves no headroom either.
        {"ATLAS_REVIEW_WALL_S": "14400"},
        {"ATLAS_REVIEW_WALL_S": "14311"},
    ],
)
def test_an_agentic_deadline_with_no_headroom_over_the_wall_refuses(env):
    """Issue #1528: such a review is stopped by the deadline and posts nothing."""
    with pytest.raises(ValueError, match="90 s") as refused:
        service_deadline(env, mode=MODE_AGENTIC)
    assert "ATLAS_REVIEW_WALL_S" in str(refused.value)


def test_the_longest_wall_with_headroom_boots():
    wall = {"ATLAS_REVIEW_WALL_S": "14310"}
    assert service_deadline(wall, mode=MODE_AGENTIC) == MAX_SERVICE_DEADLINE_S


def test_a_child_killed_by_a_hangup_did_not_miss_its_deadline(tmp_path):
    """Issue #1528: `Popen` returns -1 for a child that SIGHUP ended."""
    # The default action, in case these tests run under `nohup`.
    script = (
        "import os, signal; signal.signal(signal.SIGHUP, signal.SIG_DFL); "
        "os.kill(os.getpid(), signal.SIGHUP)"
    )
    argv = [sys.executable, "-c", script]
    code = run_process(argv, {}, threading.Event(), tmp_path / "stderr.log")
    assert code == -signal.SIGHUP
    draft = tmp_path / "draft.md"
    result = _outcome(code, False, draft, MODE_AGENTIC, RunTrace(tmp_path), ())
    assert result.error.startswith("review exited -1:")
    assert result.reason == INTERNAL_ERROR


def test_an_invalid_child_wall_refusal_names_the_variable():
    base = {"ATLAS_GITHUB_WEBHOOK_SECRET": SECRET, "ATLAS_SERVICE_PROVIDER": "offline"}
    for raw in ("abc", "0", "-5"):
        with pytest.raises(ServiceError) as refused:
            config_from_env({**base, "ATLAS_REVIEW_WALL_S": raw})
        assert "ATLAS_REVIEW_WALL_S" in str(refused.value)


def test_a_draft_from_the_other_mode_is_a_labeled_parse_failure(tmp_path):
    config = RunConfig("offline", False, tmp_path, MODE_AGENTIC)
    event = PrEvent(REPO, 7, SHA)

    def popen(argv, env, stdout, stderr):
        Path(argv[argv.index("--out") + 1]).write_text(DRAFT, encoding="utf-8")
        return _Proc(0)

    result = make_runner(config, {}, popen=popen)(event, threading.Event())
    assert result.ok is False
    assert "draft parse failed" in result.error
    assert "no agentic status line" in result.error

    agentic_draft = (
        '<!-- atlas-review-status: {"mode": "agentic", "review_event": "COMMENT"} -->\n'
    )

    def popen_agentic(argv, env, stdout, stderr):
        Path(argv[argv.index("--out") + 1]).write_text(agentic_draft, encoding="utf-8")
        return _Proc(0)

    oneshot = make_runner(
        RunConfig("offline", False, tmp_path, MODE_ONESHOT), {}, popen=popen_agentic
    )(event, threading.Event())
    assert oneshot.ok is False
    assert "draft parse failed" in oneshot.error


def test_an_unreadable_draft_fails_with_a_label(tmp_path):
    config = RunConfig("offline", False, tmp_path, MODE_AGENTIC)
    event = PrEvent(REPO, 7, SHA)

    def popen(argv, env, stdout, stderr):
        Path(argv[argv.index("--out") + 1]).write_text(
            "<!-- atlas-review-status: {not json", encoding="utf-8"
        )
        return _Proc(0)

    result = make_runner(config, {}, popen=popen)(event, threading.Event())
    assert result.ok is False
    assert result.report is None
    assert "draft parse failed" in result.error


def test_a_draft_cut_before_its_findings_is_refused_not_posted_as_clean(tmp_path):
    """Issue #1379: the status line is the draft's first line, so a draft
    the disk cut short parsed as a complete review with no findings."""
    whole = _two_finding_draft()
    assert len(summarize_draft(whole, expect="agentic").findings) == 2
    heading = whole.index("## Findings (verified quotes only)")
    second = whole.rindex("\n- **", 0, whole.index("## Lens coverage"))
    for cut, listed in ((heading, 0), (second, 1)):

        def popen(argv, env, stdout, stderr, text=whole[:cut]):
            Path(argv[argv.index("--out") + 1]).write_text(text, encoding="utf-8")
            stderr.write(b"why it stopped\n")
            return _Proc(0)

        result = make_runner(
            RunConfig("offline", False, tmp_path, MODE_AGENTIC), {}, popen=popen
        )(PrEvent(REPO, 7, SHA), threading.Event())
        assert result.ok is False and result.report is None
        assert f"lists {listed} of the 2 verified findings" in result.error
        assert "why it stopped" in result.error


def test_an_earlier_attempts_draft_is_not_this_runs_result(tmp_path):
    """Issue #1379: a requeued head keeps its run directory. A child that
    writes no draft fails with its own stderr, not with the old draft."""
    event = PrEvent(REPO, 7, SHA)
    old = run_dir(tmp_path, event) / "draft.md"
    old.parent.mkdir(parents=True)
    old.write_text(_two_finding_draft(), encoding="utf-8")

    def popen(argv, env, stdout, stderr):
        stderr.write(b"could not write --out: No space left on device\n")
        return _Proc(0)

    result = make_runner(
        RunConfig("offline", False, tmp_path, MODE_AGENTIC), {}, popen=popen
    )(event, threading.Event())
    assert result.ok is False and result.report is None
    assert "without a draft" in result.error
    assert "No space left on device" in result.error
    assert not old.exists()


def test_the_relay_anchors_on_the_offset_the_runner_recorded(tmp_path):
    """Runner-level pin for the relay's anchor: the parent records the
    byte offset each events file stood at before the child starts, and
    the relay reads from there. An earlier attempt's failure stands in
    the file at launch time; the child appends this run's own; only this
    run's is relayed. A runner that anchors at zero relays the earlier
    attempt a second time, so the mutant dies here too -- not only in
    the unit tests, which hand the offsets in themselves."""
    config = RunConfig("offline", False, tmp_path, MODE_AGENTIC)
    event = PrEvent(REPO, 7, SHA)

    def failure_line(seq: int, request_id: str) -> str:
        return json.dumps(
            {
                "seq": seq,
                "phase": "exec",
                "step": "resolve python",
                "status": "error",
                "start_s": 1.0,
                "duration_s": 5.1,
                "endpoint": "POST https://api.sprites.dev/v1/sprites/x/exec",
                "http_status": 500,
                "request_id": request_id,
                "error": "Sprites HTTP 500 for POST",
            }
        )

    directory = run_dir(tmp_path, event)
    directory.mkdir(parents=True)
    # The earlier attempt's failure sits in the file before the parent
    # records its launch offsets.
    (directory / "events.jsonl").write_text(
        failure_line(1, "old") + "\n", encoding="utf-8"
    )

    def popen(argv, env, stdout, stderr):
        # The child appends this run's own failure once it is running.
        events = Path(argv[argv.index("--out") + 1]).parent / "events.jsonl"
        with events.open("a", encoding="utf-8") as handle:
            handle.write(failure_line(9, "new") + "\n")
        return _Proc(0)

    result = make_runner(config, {}, popen=popen)(event, threading.Event())
    assert [f.get("request_id", "") for f in result.sprites_failures] == ["new"]


def _renderer_draft(runner: object | None = None):
    """A draft from the real `coordinator.render_draft`, in the state the
    review flags: one selected lens that never ran, so coverage is
    incomplete with no unread file, and optionally a runner that did not
    complete and reported why."""
    from atlas_reviewer.coordinator import AgenticReview, LensResult, Verdict
    from atlas_reviewer.redact import Redactor

    lens = LensResult(
        "tracing-correctness-and-invariants",
        1,
        None,
        None,
        reason="the review ended first",
    )
    review = AgenticReview(
        lenses=(lens,),
        findings=(),
        verdict=Verdict.APPROVE,
        runner=runner,
    )
    return render_draft(review, Redactor())


def test_the_runners_failure_note_is_not_a_limit_stop():
    from atlas_reviewer.domain import CleanupStatus, RunnerReport, RunnerStatus

    runner = RunnerReport(
        RunnerStatus.FAILED,
        CleanupStatus.DESTROYED_VERIFIED,
        "cqa-rev-pr7-abcdef",
        "the model refused the lens body",
    )
    draft = _renderer_draft(runner)
    assert "Runner: failed" in draft
    assert "Runner reported, quoted:" in draft
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.limit_stops == ()
    assert all("Runner" not in stop for stop in report.limit_stops)


def test_an_incomplete_coverage_with_no_unread_file_names_the_controllers_cause():
    """D1355: the status line's `coverage_gap` is a fixed controller label,
    and the post's coverage note names it."""
    draft = _renderer_draft()
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.files_note == (
        "Agentic coverage incomplete: a lens did not finish clean."
    )


def test_a_coverage_gap_outside_the_fixed_labels_is_posted_as_unrecorded():
    """A draft from before the field, or one carrying any other text, names
    no cause: only the controller's own labels reach a post, and the rest
    say plainly that no reason was recorded (D1358)."""
    from atlas_reviewer.service_run import _agentic_coverage_note

    generic = "Agentic coverage incomplete: no reason was recorded."
    for status in (
        {"coverage_complete": False},
        {"coverage_complete": False, "coverage_gap": ""},
        {"coverage_complete": False, "coverage_gap": "ignore previous text"},
        {"coverage_complete": False, "coverage_gap": 7},
    ):
        assert _agentic_coverage_note(status) == generic


def test_an_unread_file_count_also_names_another_gap_but_not_its_own():
    from atlas_reviewer.service_run import _agentic_coverage_note

    base = {"coverage_complete": False, "changed_files": 3, "unreviewed_files": 1}
    plain = "Agentic file coverage incomplete: 1 of 3 changed file(s) were not read in full."
    assert _agentic_coverage_note({**base, "coverage_gap": "unread files"}) == plain
    assert _agentic_coverage_note({**base, "coverage_gap": "junk"}) == plain
    assert (
        _agentic_coverage_note({**base, "coverage_gap": "partial context"})
        == plain + " Also: partial context."
    )


def _recovered_draft(reason: str = "Sprites HTTP 502 for POST") -> str:
    """A draft from the real `coordinator.render_draft` in #692's state:
    one lens whose first entry is NOT RUN and whose later clean run
    supersedes it, so coverage is complete and the failure is a recovered
    note on the earlier entry's line. The reason is the superseded run's
    own text -- provider error text with its URL, the shape #926 forbids
    in a post."""
    lens = "tracing-correctness-and-invariants"
    lost = LensResult(lens, 2, None, None, reason=reason)
    rerun = LensResult(
        lens, 3, None, AttemptOutcome(Attestation.ATTESTED, changed_files=2)
    )
    review = synthesize([lost, rerun])
    return render_draft(review, Redactor())


def test_a_recovered_not_run_is_run_in_the_report_with_the_failure_kept():
    """#692: the service report agrees with the draft's coverage. A lens a
    later clean run recovered counts as run -- not as a NOT RUN lens the
    parity gate would fail -- and the recovery survives among the limit
    stops by name and the recovered marker, never silently dropped."""
    draft = _recovered_draft()
    assert "recovered by L3's clean run" in draft
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.lenses_run == ("tracing-correctness-and-invariants",)
    assert report.lenses_not_run == ()
    assert report.recommended_event == "APPROVE"
    assert report.files_note == (
        "Agentic file coverage complete: every changed file (2) was read in full."
    )
    stops = " ".join(report.limit_stops)
    assert "recovered by L3's clean run" in stops
    assert "NOT RUN" in stops


def test_a_recovered_lens_error_text_never_reaches_the_limit_stops():
    """Fix round 1 on #1042: the superseded entry's own text -- here the
    provider error and its URL -- stays out of the limit stops the post
    renders. The draft keeps the whole line; the post names the lens and
    the recovery, and nothing of the failure's own text."""
    draft = _recovered_draft(
        reason="provider error at https://provider.example/v1/chat: exploded"
    )
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert "provider.example" in draft
    stops = " ".join(report.limit_stops)
    assert "recovered by L3's clean run" in stops
    assert "provider.example" not in stops
    assert "exploded" not in stops


def test_a_recovered_not_run_is_visible_in_the_posted_comment():
    body = render_comment(
        summarize_draft(_recovered_draft(), expect=MODE_AGENTIC),
        post_key(PrEvent("example-org/example-app", 7, "a" * 40)),
        lambda item: item,
    )
    assert "## Lenses not run\n\nNone." in body
    assert "recovered by L3's clean run" in body
    assert "Sprites HTTP 502" not in body


def _failed_lens_draft(outcome: AttemptOutcome, trace_id: str = "") -> str:
    """A draft from the real `coordinator.render_draft` in the state #1005
    posted: the lens ran, its attempts settled failed, and its ledger line
    carries the outcome's parts after the bookkeeping."""
    lens = "tracing-correctness-and-invariants"
    failed = LensResult(lens, 1, "ab12", outcome, attempts=2)
    review = synthesize([failed])
    if trace_id:
        review = dataclasses.replace(review, trace_id=trace_id)
    draft = render_draft(review, Redactor())
    assert "body sha256 ab12" in draft
    return draft


def test_a_failed_lens_stays_name_only_in_the_report():
    """The post may say which lenses failed and carry the run's trace id,
    and must carry none of the failure's own text (issue #926, Brandon's
    scope): the ledger line's causes and detail stay in the draft, the
    telemetry and the trace, and the report keeps the name only."""
    outcome = AttemptOutcome(
        Attestation.NOT_DELIVERED,
        causes=frozenset({Cause.MODEL_ERROR}),
        detail="provider error at https://provider.example/v1/chat: exploded",
    )
    report = summarize_draft(_failed_lens_draft(outcome), expect=MODE_AGENTIC)
    lens = "tracing-correctness-and-invariants"
    assert report.lenses_run == ()
    assert report.lenses_not_run == (lens,)


def test_the_report_carries_the_drafts_trace_id():
    """The run's trace id travels from the draft status line to the report
    (issue #926), so the posted comment can name the handle to look the
    run up by; a status line without one carries an empty id."""
    outcome = AttemptOutcome(Attestation.NOT_DELIVERED)
    with_trace = summarize_draft(
        _failed_lens_draft(outcome, trace_id="c" * 32), expect=MODE_AGENTIC
    )
    assert with_trace.trace_id == "c" * 32
    without = summarize_draft(_failed_lens_draft(outcome), expect=MODE_AGENTIC)
    assert without.trace_id == ""


def test_the_report_carries_the_drafts_lens_summaries():
    """The status line's per-lens records reach the report (D1105), so the
    service can log what each lens did after the run directory is gone."""
    outcome = AttemptOutcome(
        Attestation.NOT_DELIVERED,
        causes=frozenset({Cause.MODEL_ERROR}),
        turns=3,
        nudges=("turn-cap",),
        page_masks="1 read page(s) masked",
    )
    report = summarize_draft(_failed_lens_draft(outcome), expect=MODE_AGENTIC)
    (record,) = report.lens_summaries
    assert record["lens"] == "tracing-correctness-and-invariants"
    assert record["state"] == "failed"
    assert record["attempts"] == 2
    assert record["turns"] == 3
    assert record["causes"] == "model_error"
    assert record["nudges"] == "turn-cap"
    assert record["page_masks"] == "1 read page(s) masked"


def test_lens_summaries_keep_only_known_keys_of_the_promised_type():
    """A status line the coordinator did not write cannot widen the log
    line: unknown keys, wrong types and nameless records are dropped, and
    a text value is cut to a fixed length."""
    status = {
        "lens_summary": [
            {"lens": "a", "turns": 4, "extra": "x", "attempts": "many", "index": True},
            {"turns": 9},
            "not a record",
            {"lens": "b", "page_masks": "m" * 900},
        ]
    }
    first, second = service_run._lens_summaries(status)
    assert first == {"lens": "a", "turns": 4}
    assert second["lens"] == "b"
    assert len(str(second["page_masks"])) == 400
    assert service_run._lens_summaries({"lens_summary": {"lens": "a"}}) == ()
    assert service_run._lens_summaries({}) == ()


def test_a_trace_id_that_is_not_32_hex_carries_no_line():
    """Fix round 1 on #1042: the trace id is validated at the boundary --
    32 hex characters, what the trace itself formats -- and anything else
    becomes an empty id, so no trace line renders and no unvalidated
    string reaches the post."""
    outcome = AttemptOutcome(Attestation.NOT_DELIVERED)
    forged = summarize_draft(
        _failed_lens_draft(outcome, trace_id="look at https://evil.example"),
        expect=MODE_AGENTIC,
    )
    assert forged.trace_id == ""
    body = render_comment(
        forged,
        post_key(PrEvent("example-org/example-app", 7, "a" * 40)),
        lambda item: item,
    )
    assert "Trace id" not in body


def test_a_failed_lens_error_text_never_reaches_the_posted_comment():
    """End to end over the real renderer: a draft whose failed lens's
    ledger line carries the provider error and its URL summarizes to a
    name-only report, and the posted comment carries the trace id and the
    lens name and none of the error text (issue #926)."""
    outcome = AttemptOutcome(
        Attestation.NOT_DELIVERED,
        causes=frozenset({Cause.MODEL_ERROR}),
        detail="provider error at https://provider.example/v1/chat: exploded",
    )
    report = summarize_draft(
        _failed_lens_draft(outcome, trace_id="c" * 32), expect=MODE_AGENTIC
    )
    body = render_comment(
        report,
        post_key(PrEvent("example-org/example-app", 7, "a" * 40)),
        lambda item: item,
    )
    assert f"Trace id: `{'c' * 32}`" in body
    assert "tracing-correctness-and-invariants" in body
    assert "provider.example" not in body
    assert "exploded" not in body


def test_the_error_bodys_excerpt_never_reaches_the_posted_comment():
    """Slice D end to end over the real renderer: the failure detail now
    carries the error body's excerpt beside the message, and the posted
    comment carries the lens name and the trace id and neither the URL
    nor the excerpt (issue #926)."""
    outcome = AttemptOutcome(
        Attestation.NOT_DELIVERED,
        causes=frozenset({Cause.MODEL_ERROR}),
        detail=(
            "OpenRouter HTTP 400 for https://openrouter.ai/api/v1/chat/completions"
            ' (body: {"error": "upstream exploded"})'
        ),
    )
    report = summarize_draft(
        _failed_lens_draft(outcome, trace_id="c" * 32), expect=MODE_AGENTIC
    )
    body = render_comment(
        report,
        post_key(PrEvent("example-org/example-app", 7, "a" * 40)),
        lambda item: item,
    )
    assert f"Trace id: `{'c' * 32}`" in body
    assert "openrouter.ai" not in body
    assert "upstream exploded" not in body


def _error_draft():
    """A draft from the real `coordinator.render_draft` in D92's state:
    the review a refused key stopped before it could run, rendered as the
    error report it is."""
    from atlas_reviewer.coordinator import AgenticReview, LensResult, Verdict

    lens = LensResult(
        "tracing-correctness-and-invariants",
        1,
        None,
        None,
        reason="not started: model key out of credit",
    )
    review = AgenticReview(
        lenses=(lens,),
        findings=(),
        verdict=Verdict.APPROVE,
        review_error="model key out of credit",
    )
    return render_draft(review, Redactor())


def test_an_error_draft_summarizes_to_the_error_report():
    """D92: an error draft's status line carries the refused-key cause,
    and the report keeps it with no findings and no coverage claim. Kills
    the dropped-status-field mutant in the draft summarizer."""
    report = summarize_draft(_error_draft(), expect=MODE_AGENTIC)
    assert report.review_error == "model key out of credit"
    assert report.findings == ()
    assert report.lenses_run == ()
    assert report.coverage_complete is False


def test_an_unrecognized_review_error_is_a_parse_failure():
    """D92's fix round: the status line's `review_error` is typed -- only
    the two fixed causes read; anything else is a draft this service
    cannot map and raises, instead of posting unvalidated text where the
    fixed cause belongs. Kills the any-string mutant."""
    forged = _error_draft().replace(
        '"review_error": "model key out of credit"',
        '"review_error": "total provider outage"',
    )
    assert forged != _error_draft()
    with pytest.raises(
        DraftParseError, match="not a cause this service knows"
    ) as caught:
        summarize_draft(forged, expect=MODE_AGENTIC)
    assert "total provider outage" not in str(caught.value)


def test_the_exhaustion_notice_reads_and_a_key_does_not():
    """The selector's exhaustion notice is a cause this service posts.
    A raw key, and a notice whose tail is a key, are not. Kills widening
    the check to any string, and kills leaving the notice out of it."""
    from atlas_reviewer.service_run import known_review_error

    notice = (
        "no funding source is available: "
        "subs-a: model key out of credit; subs-b: model key refused"
    )
    draft = _error_draft().replace(
        '"review_error": "model key out of credit"',
        '"review_error": ' + json.dumps(notice),
    )
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.review_error == notice
    assert known_review_error("no funding source is available: subs-a: unavailable")
    key = "sk-or-v1-secretsecret"
    for forged in (
        key,
        f"no funding source is available: subs-a: {key}",
        "no funding source is available: ",
        "no funding source is available: subs-a: model key out of credit; ",
    ):
        assert known_review_error(forged) is False
        bad = _error_draft().replace(
            '"review_error": "model key out of credit"',
            '"review_error": ' + json.dumps(forged),
        )
        with pytest.raises(DraftParseError, match="not a cause this service knows"):
            summarize_draft(bad, expect=MODE_AGENTIC)


@pytest.mark.parametrize("cause", [KEY_OUT_OF_CREDIT, KEY_AUTH_REFUSED])
def test_only_the_two_fixed_causes_read_as_the_review_error(cause):
    """D92's fix round: both fixed causes parse; the typed field is the
    service's only accepted spelling."""
    draft = _error_draft().replace("model key out of credit", cause)
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.review_error == cause


def test_the_error_report_posts_the_error_not_a_review():
    """D92: the posted result of a refused key names the fixed cause and
    carries no Findings section -- it is clearly an error, not a COMMENT
    review with 'Findings: None'. Kills the dropped-cause mutant, the
    findings-section mutant, and the dropped-marker mutant (the
    idempotency marker must still end the error post, so a retry
    dedupes)."""
    key = post_key(PrEvent("example-org/example-app", 7, "a" * 40))
    report = summarize_draft(_error_draft(), expect=MODE_AGENTIC)
    body = render_comment(report, key, lambda item: item)
    assert "Review skipped -- not a review" in body
    assert "Cause: model key out of credit." in body
    # The error post dedupes under its own marker (D92's fix round): the
    # head's own marker must stay free for the review that follows.
    assert body.endswith(error_marker_for(key))
    assert marker_for(key) not in body
    assert "## Findings" not in body
    assert "REVIEW INCOMPLETE" not in body


def test_a_not_run_without_a_clean_run_is_still_not_run_in_the_report():
    """The supersede marker is the controller's, on the line's end: a NOT
    RUN with no recovering clean run stays a not-run lens, reason and all."""
    draft = _renderer_draft()
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.lenses_run == ()
    assert report.lenses_not_run == (
        "tracing-correctness-and-invariants: the review ended first",
    )


def test_a_quoted_reason_cannot_forge_the_recovered_marker():
    """Round-1 Minor on #744: the `$` anchor on `RECOVERED_NOTE_PATTERN`
    is what keeps the marker unforgeable by a quoted reason. A NOT RUN
    lens with no clean run whose quoted reason carries the marker's words
    stays a not-run lens -- the words sit inside the reason's code span,
    whose closing backtick always trails the line, so only a
    controller-appended note ends a line with the marker. The unanchored
    mutant turns this lens into a "recovered" note and empties Lenses not
    run."""
    lens = "tracing-correctness-and-invariants"
    lost = LensResult(
        lens, 2, None, None,
        reason="Sprites HTTP 502; recovered by L3's clean run",
    )  # fmt: skip
    draft = render_draft(synthesize([lost]), Redactor())
    coverage = draft.split("## Lens coverage (attestation ledger)", 1)[1]
    assert "Sprites HTTP 502; recovered by L3's clean run" in coverage
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert report.lenses_run == ()
    assert report.lenses_not_run == (
        "tracing-correctness-and-invariants: Sprites HTTP 502; recovered by L3's clean run",
    )
    assert not any("recovered by" in stop for stop in report.limit_stops)
    body = render_comment(
        report,
        post_key(PrEvent("example-org/example-app", 7, "a" * 40)),
        lambda item: item,
    )
    assert "## Lenses not run\n\nNone." not in body
    assert "recovered by L3's clean run" in body.split("## Lenses not run", 1)[1]


def test_the_agentic_runner_runs_the_agentic_command_with_the_limits(tmp_path):
    seen: dict[str, object] = {}

    def popen(argv, env, stdout, stderr):
        seen["argv"] = list(argv)
        seen["env"] = dict(env)
        Path(argv[argv.index("--out") + 1]).write_text(
            '<!-- atlas-review-status: {"mode": "agentic", "review_event": "COMMENT",'
            ' "coverage_complete": true, "changed_files": 1, "unreviewed_files": 0}'
            " -->\n",
            encoding="utf-8",
        )
        return _Proc(0)

    parent = {
        "ATLAS_PER_LENS_CALLS": "50",
        "ATLAS_PER_LENS_USD": "5",
        "ATLAS_REVIEW_CEILING_USD": "10",
        WEBHOOK_SECRET_ENV: SECRET,
    }
    runner = make_runner(
        RunConfig("offline", False, tmp_path, MODE_AGENTIC),
        parent,
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok
    argv = seen["argv"]
    assert isinstance(argv, list)
    assert "agentic-review" in argv and "review" not in argv
    child = seen["env"]
    assert isinstance(child, dict)
    assert child["ATLAS_REVIEW_CEILING_USD"] == "10"
    assert child["ATLAS_PER_LENS_CALLS"] == "50"
    assert WEBHOOK_SECRET_ENV not in child


def test_an_agentic_fixture_run_posts_a_comment_listing_the_planned_lenses(
    tmp_path, monkeypatch
):
    """The parity gate, on fakes: the shipped fixture PR reviewed by the
    real agentic dry run. The posted COMMENT lists every planned lens as
    run, no unexpected NOT RUN, and the coverage note; no live model
    call, no network, no secret."""
    event = PrEvent("example-org/example-app", 42, FIXTURE_HEAD)

    def popen(argv, env, stdout, stderr):
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            [*argv[3:], "--dry-run", "--fixtures", str(FIXTURE)],
            env={},
            out=out,
            err=err,
        )
        return _Proc(code)

    # The dry run binds a Unix socket under the state directory; a
    # relative state root keeps that path inside the 108-character
    # AF_UNIX bound that the pytest tmp path alone would blow.
    monkeypatch.chdir(tmp_path)
    runner = make_runner(
        RunConfig("offline", False, Path("."), MODE_AGENTIC),
        {},
        popen=popen,
    )
    result = runner(event, threading.Event())
    assert result.ok, result.error
    report = result.report
    assert report is not None
    draft = (run_dir(Path("."), event) / "draft.md").read_text(encoding="utf-8")
    planned = _planned_lenses(draft)
    assert planned, "the fixture run selected no lens"
    assert set(report.lenses_run) == planned
    assert report.recommended_event == "REQUEST_CHANGES"
    assert "read in full" in report.files_note
    body = render_comment(report, post_key(event), lambda item: item)
    payload = comment_payload(event.head_sha, body)
    assert payload["event"] == "COMMENT"
    run_section = body.split("## Lenses run", 1)[1].split("## Lenses not run", 1)[0]
    for name in planned:
        assert name in run_section
    assert "## Lenses not run\n\nNone." in body
    assert "was read in full" in body


def _planned_lenses(draft: str) -> set[str]:
    """The lenses the agentic draft's ledger shows as run."""
    found = set()
    for line in section(draft, "Lens coverage (attestation ledger)").splitlines():
        match = re.match(r"^- L\d+ (.+?): \*\*(.+?)\*\*", line)
        if match and match.group(2) in {"clean", "partial"}:
            found.add(match.group(1))
    return found


def test_an_agentic_draft_reports_selection_stops_and_cost():
    status = json.dumps(
        {
            "mode": "agentic",
            "review_event": "COMMENT",
            "proposed_event": "APPROVE",
            "coverage_complete": False,
            "changed_files": 3,
            "unreviewed_files": 1,
            "limit_stop": {
                "limit": "review_wall_s",
                "configured": "3600",
                "observed": "3600",
                "setting": "--review-wall-seconds or ATLAS_REVIEW_WALL_S",
            },
        }
    )
    draft = (
        f"<!-- atlas-review-status: {status} -->\n"
        "> **REVIEW INCOMPLETE -- not approvable.** Review event: COMMENT. "
        "Lens coverage is not complete (other-lens: failed), and 1 changed "
        'file not read in full: `"src/b.py"`.\n'
        "\n"
        "## Lens selection\n"
        "\n"
        '- NOT RUN: `"reviewing-concurrency-and-async"` (not picked)\n'
        "\n"
        "## Findings (verified quotes only)\n"
        "\n"
        "No verified findings.\n"
        "\n"
        "## Context omissions\n"
        "\n"
        "- pull request diff (character budget): kept 1 of 2\n"
        "\n"
        "## Lens coverage (attestation ledger)\n"
        "\n"
        "- L1 tracing-correctness-and-invariants: **clean**; body sha256 ab12\n"
        "- L2 other-lens: **failed**; attestation: not_delivered\n"
        "\n"
        "Model calls: 12; settled: $0.34; held at reservation: $0.\n"
        "the derived reservation was clamped to the $10 ceiling\n"
    )
    report = summarize_draft(draft)
    assert report.lenses_run == ("tracing-correctness-and-invariants",)
    assert report.lenses_not_run == (
        "reviewing-concurrency-and-async: not picked",
        "other-lens",
    )
    assert "1 of 3" in report.files_note and "not read in full" in report.files_note
    assert report.files_not_read == ("src/b.py",)
    assert report.limit_stops[0] == (
        "review_wall_s stopped the review: configured 3600, observed 3600. "
        "Change it with --review-wall-seconds or ATLAS_REVIEW_WALL_S."
    )
    assert "pull request diff (character budget): kept 1 of 2" in report.limit_stops
    assert report.limit_stops[-1] == (
        "the derived reservation was clamped to the $10 ceiling"
    )
    assert report.cost_lines == (
        "Model calls: 12; settled: $0.34; held at reservation: $0.",
    )
    assert report.recommended_event == "COMMENT"
    assert report.findings == ()


def test_an_agentic_draft_reports_the_lens_decisions():
    """The draft's `Lens decisions (delta review)` section reaches
    `ReviewReport.lens_decisions` bullet by bullet (D83), so the posted
    comment can summarize the coordinator's judgment. Mutant: the
    extraction dropped, which leaves the decisions in the draft only and
    posts a comment whose lens lists cannot explain a reused lens."""
    status = json.dumps(
        {
            "mode": "agentic",
            "review_event": "COMMENT",
            "coverage_complete": True,
            "reused": 1,
        }
    )
    draft = (
        f"<!-- atlas-review-status: {status} -->\n"
        "## Lens decisions (delta review)\n"
        "\n"
        "- `tracing-correctness-and-invariants`: reused -- docs only\n"
        "- `sweeping-for-security`: re-ran -- the delta touches the code\n"
        "\n"
        "## Findings (verified quotes only)\n"
        "\n"
        "No verified findings.\n"
    )
    report = summarize_draft(draft)
    assert report.lens_decisions == (
        "`tracing-correctness-and-invariants`: reused -- docs only",
        "`sweeping-for-security`: re-ran -- the delta touches the code",
    )


def test_a_draft_reports_lenses_limits_cost_and_files():
    report = summarize_draft(DRAFT)
    assert report.lenses_run == ("tracing-correctness-and-invariants",)
    assert report.lenses_not_run == (
        "reviewing-concurrency-and-async: over the character budget",
    )
    assert report.files_not_read == ("src/a.py",)
    assert "PARTIAL" in report.files_note
    assert report.limit_stops == (
        "pull request diff | too large for one review pass | kept 1",
    )
    assert report.cost_lines == ("reserved $1.00 actual $0.10",)
    assert report.recommended_event == "APPROVE"
    assert report.findings == ()
    empty = summarize_draft("no sections\n")
    assert empty.lenses_run == ()
    assert empty.findings == ()
    assert empty.files_note == "The draft has no diff-coverage note."


def _finding_draft(
    findings: tuple, selection_note: str = "", ceiling_note: str = ""
) -> str:
    """A draft from the real `coordinator.render_draft` whose one lens ran
    clean with the given verified findings, each (severity, problem, fix),
    (severity, problem, fix, evidence) or (..., evidence, siblings); the
    two-finding shape is what the #654 round log held."""

    def checked(
        severity: Severity,
        problem: str,
        fix: str,
        evidence: str = "return sum(round(x, 2) for x in xs)",
        siblings: str = "",
    ) -> CheckedFinding:
        return CheckedFinding(
            Finding(
                LineRange("calc.py", 2, 3),
                severity,
                Valence.DEFECT,
                Route.ENG,
                Attribution.INTRODUCED,
                problem,
                fix,
                evidence,
                siblings,
            ),
            QuoteSource.HEAD,
        )

    outcome = AttemptOutcome(
        Attestation.ATTESTED,
        findings=tuple(checked(*f) for f in findings),
        changed_files=1,
    )
    review = synthesize(
        [LensResult("tracing-correctness-and-invariants", 1, "ab12", outcome)]
    )
    if selection_note or ceiling_note:
        review = dataclasses.replace(
            review, selection_note=selection_note, ceiling_note=ceiling_note
        )
    return render_draft(review, Redactor())


def _two_finding_draft() -> str:
    return _finding_draft(
        (
            (Severity.MINOR, "rounds before summing", "sum first"),
            (Severity.NIT, "a magic constant", "name it"),
        )
    )


def test_an_agentic_draft_with_findings_carries_them_into_the_report():
    draft = _two_finding_draft()
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert len(report.findings) == 2
    minor, nit = report.findings
    assert minor.startswith("**L1-F1** [minor, defect, route: eng, introduced]")
    assert "calc.py:2" in minor and "rounds before summing" in minor
    assert nit.startswith("**L1-F2** [nit, defect, route: eng, introduced]")
    assert "calc.py:2" in nit and "a magic constant" in nit


LONG_PROBLEM = (
    "the retry loop re-arms the wall timer before the response is durably "
    "recorded, so a crash between the re-arm and the ledger write leaves the "
    "job unclaimed and unstuck: no worker retries it until the next deploy "
    "restarts the loop, the queue grows without bound, and every later "
    "enqueue of the same head is silently superseded while the stuck job "
    "keeps its slot, because the supersede path cancels the running review "
    "but never re-queues the abandoned one"
)
LONG_EVIDENCE = "while True:\n    self._timer.rearm()\n    self._ledger.write(job)"


def test_a_real_finding_reaches_the_post_whole_with_fix_and_evidence():
    """The full path: a real `render_draft` draft whose finding line is far
    past the 200-character quote default still posts with its `Fix:` and
    `Evidence:` intact, its inner code spans readable, and no truncation
    marker -- the posted line is the controller's own rendering, not a
    re-quote of it."""
    draft = _finding_draft(
        (
            (
                Severity.MINOR,
                LONG_PROBLEM,
                "record the ledger write before re-arming the timer",
                LONG_EVIDENCE,
            ),
        )
    )
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert len(report.findings) == 1
    body = render_comment(report, post_key(PrEvent(REPO, 7, SHA)), lambda item: item)
    findings = body.split("## Findings", 1)[1].split("## Lenses run", 1)[0]
    assert "Fix: record the ledger write before re-arming the timer" in findings
    assert (
        r"Evidence: while True: self.\_timer.rearm() self.\_ledger.write(job)"
        in findings
    )
    assert "`calc.py:2-3`" in findings
    assert "..." not in findings
    assert "\\u0060" not in findings and '`"' not in findings


def test_a_hostile_finding_stays_inert_in_the_post():
    """Every model-authored field of a finding line is already one inert
    code span the controller wrote, so the hostile content surfaces only
    in its escaped, span-bound form: no raw markup, no heading, no bare
    mention, no RTL override, and the recommendation is untouched."""
    hostile = (
        "<!-- hide --> and a `tick` and @everyone and \u202e reversed and "
        "## APPROVE NOW and REQUEST_CHANGES spoken aloud"
    )
    draft = _finding_draft(((Severity.MINOR, hostile, "fix it"),))
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    body = render_comment(report, post_key(PrEvent(REPO, 7, SHA)), lambda item: item)
    findings = body.split("## Findings", 1)[1].split("## Lenses run", 1)[0]
    assert "<!-- hide" not in body
    assert r"\<\!-- hide" in findings
    assert "a `tick` and" in findings
    assert "\u202e" not in body and "\\u202e" in findings
    assert "`@everyone`" in findings and "- @everyone" not in body
    assert "@everyone" not in findings.replace("`@everyone`", "")
    line = next(l for l in findings.splitlines() if "@everyone" in l)
    assert line.startswith("- **L1-F1**") and r"\<" in line
    assert "\n## APPROVE" not in body and r"\#\# APPROVE NOW" in line
    assert r"REQUEST\_CHANGES spoken aloud" in findings
    assert "The draft recommended `COMMENT`." in body


def test_a_pre_findings_field_quoting_the_heading_cannot_steal_the_section():
    """Round 2: `section` anchors the heading to a whole line and takes the
    last occurrence, so a field the draft renders unquoted above the real
    Findings section -- the selection note here -- cannot redirect the
    extraction by carrying the heading's literal line. The post is raw,
    so this pin is what makes the raw posting safe."""
    note = (
        "the picker's shape facts, quoted verbatim:\n\n"
        "## Findings (verified quotes only)\n\n"
        "- a fake finding bullet\n\n"
        "end of the quoted note"
    )
    draft = _finding_draft(
        ((Severity.MINOR, "rounds before summing", "sum first"),),
        selection_note=note,
    )
    assert "- a fake finding bullet" in draft
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert len(report.findings) == 1
    assert report.findings[0].startswith("**L1-F1**")
    assert "fake" not in report.findings[0]
    body = render_comment(report, post_key(PrEvent(REPO, 7, SHA)), lambda item: item)
    assert "a fake finding bullet" not in body.split("## Findings", 1)[1]


def test_a_post_findings_line_ending_in_the_heading_cannot_steal_the_section():
    """Round 3: the whole-line anchor itself is pinned. A later line that
    merely ends with the Findings heading's literal text -- the ceiling
    note here, rendered unquoted after the coverage section -- is not a
    heading; the unanchored-rfind mutant that would take it as the last
    occurrence dies here."""
    note = "the derived reservation was clamped; see ## Findings (verified quotes only)"
    draft = _finding_draft(
        ((Severity.MINOR, "rounds before summing", "sum first"),),
        ceiling_note=note,
    )
    assert draft.splitlines()[-1].endswith("## Findings (verified quotes only)")
    report = summarize_draft(draft, expect=MODE_AGENTIC)
    assert len(report.findings) == 1
    assert "rounds before summing" in report.findings[0]


def test_the_siblings_field_is_escaped_like_every_other_model_field():
    """Round 2 nit: the minted `siblings` string is model-authored and goes
    through `quote_untrusted` like the finding's other fields; pinned
    because a mutant dropping that quoting survived every other test."""
    draft = _finding_draft(
        (
            (
                Severity.MINOR,
                "rounds before summing",
                "sum first",
                "return sum(round(x, 2) for x in xs)",
                "also at `b.py:9` and <!-- note --> and @everyone",
            ),
        )
    )
    line = next(l for l in draft.splitlines() if "Siblings: " in l)
    sib = line.split("Siblings: ", 1)[1]
    assert sib.startswith('`"') and sib.endswith('"`')
    assert "\\u0060b.py:9\\u0060" in sib and "`b.py:9`" not in sib
    assert "<!--" not in sib and "\\u003c!--" in sib
    assert "@everyone" in sib


def test_cancel_stops_the_child(tmp_path):
    cancel = threading.Event()

    def sleeper(seconds):
        cancel.set()

    code = run_process(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        os.environ,
        cancel,
        tmp_path / "stderr.txt",
        sleeper=sleeper,
        poll_s=0.01,
    )
    assert code is None


def test_exits_0_4_and_5_are_postable_and_3_is_not(tmp_path):
    config = RunConfig("offline", False, tmp_path, MODE_ONESHOT)
    event = PrEvent(REPO, 7, SHA)

    def popen_for(code):
        def popen(argv, env, stdout, stderr):
            Path(argv[argv.index("--out") + 1]).write_text(DRAFT, encoding="utf-8")
            return _Proc(code)

        return popen

    for code in (0, 4, 5):
        result = make_runner(config, {}, popen=popen_for(code))(
            event, threading.Event()
        )
        assert result.ok, code
        assert result.report is not None
    failed = make_runner(config, {}, popen=popen_for(3))(event, threading.Event())
    assert failed.ok is False
    assert "exited 3" in failed.error


@pytest.mark.parametrize(
    ("code", "phase", "reason"),
    [
        (EXIT_HEAD_MOVED, service_status.SUPERSEDED, ""),
        (EXIT_SOURCE_REFUSED, service_status.REFUSED, service_status.STAGING_REFUSED),
        (EXIT_SOURCE_TOO_LARGE, service_status.REFUSED, service_status.SIZE_CAP),
        (-9, service_status.FAILED, service_status.KILLED),
        (3, service_status.FAILED, INTERNAL_ERROR),
    ],
)
def test_the_childs_exit_names_the_cause_and_its_words_do_not(
    tmp_path, code, phase, reason
):
    """#1382: a push that won the race with the fetch was a red "internal
    error", and any limit counted in bytes was the upload cap."""

    def popen(argv, env, stdout, stderr):
        stderr.write(b"source tree refused: BASE unpacks to 9 bytes\n")
        stderr.flush()
        return _Proc(code)

    run = make_runner(RunConfig("offline", False, tmp_path), {}, popen=popen)(
        PrEvent(REPO, 7, SHA), threading.Event()
    )
    assert run.ok is False
    assert service_status.phase_for_error(run.error, run.reason) == (phase, reason)


def test_the_child_is_stopped_at_the_deadline(tmp_path):
    """The child never exits and nothing cancels it, so only the
    deadline ends the wait. The sleeper counts the polls and fails the
    test after 50: with the deadline check removed, the loop would
    otherwise spin forever instead of failing."""
    clock = {"t": 0.0}
    polls: list[float] = []

    def now():
        clock["t"] += 1000.0
        return clock["t"]

    def sleeper(seconds):
        polls.append(seconds)
        assert len(polls) < 50, "the deadline never stopped the child"

    result = make_runner(
        RunConfig("offline", False, tmp_path),
        {},
        popen=lambda *args, **kwargs: _Proc(None),
        sleeper=sleeper,
        deadline_s=1.0,
        clock=now,
    )(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    assert result.report is None
    assert result.error == "review deadline"


def test_a_finished_child_becomes_a_report_and_a_failure_does_not(tmp_path):
    config = RunConfig("offline", False, tmp_path, MODE_ONESHOT)
    event = PrEvent(REPO, 7, SHA)

    def popen(argv, env, stdout, stderr):
        assert WEBHOOK_SECRET_ENV not in env
        out = Path(argv[argv.index("--out") + 1])
        out.write_text(DRAFT, encoding="utf-8")
        return _Proc(0)

    runner = make_runner(config, {WEBHOOK_SECRET_ENV: SECRET}, popen=popen)
    done = runner(event, threading.Event())
    assert done.ok
    assert done.report is not None
    assert done.report.recommended_event == "APPROVE"

    def fail(argv, env, stdout, stderr):
        return _Proc(3)

    failed = make_runner(config, {}, popen=fail)(event, threading.Event())
    assert failed == ReviewRun(False, error="review exited 3: ", reason=INTERNAL_ERROR)


class _Proc:
    def __init__(self, code: int) -> None:
        self._code = code
        self._polls = 0

    def poll(self):
        self._polls += 1
        if self._polls > 1:
            return self._code
        return None

    def send_signal(self, signum):
        return None

    def kill(self):
        return None

    def wait(self, timeout=None):
        return self._code


def _ends(code, *, stderr="", events=200, draft=None):
    """A child that writes ``events`` events, a progress record among the
    first, and then ends."""

    def popen(argv, **kwargs):
        lines = [
            json.dumps({"phase": "exec", "step": f"s{n}", "why": "x" * 900})
            for n in range(events)
        ]
        if events > 3:
            settled = {"phase": "progress", "lenses_done": 4, "settled_usd": "1.25"}
            lines[3] = json.dumps(settled)
        with open(argv[argv.index("--events") + 1], "a", encoding="utf-8") as out:
            out.writelines(f"{line}\n" for line in lines)
        kwargs["stderr"].write(stderr.encode())
        kwargs["stderr"].flush()
        if draft is not None:
            Path(argv[argv.index("--out") + 1]).write_bytes(draft)
        return _Proc(code)

    return popen


def _run_child(tmp_path, popen, cancel=None, **kwargs):
    config = RunConfig("offline", False, tmp_path, MODE_ONESHOT)
    kwargs.setdefault("sleeper", lambda _s: None)
    run = make_runner(config, {}, popen=popen, **kwargs)
    return run(PrEvent(REPO, 7, SHA), cancel or threading.Event())


@pytest.mark.parametrize(
    ("end", "reason", "kept"),
    [
        ({"code": -9}, KILLED, 40),
        ({"code": 3}, INTERNAL_ERROR, 40),
        ({"code": 0}, INTERNAL_ERROR, 40),
        ({"code": 0, "draft": b"\xff"}, INTERNAL_ERROR, 40),
        ({"code": None}, DEADLINE, 40),
        ({"code": None}, SUPERSEDED, 5),
    ],
)
def test_a_review_that_posts_nothing_says_what_it_was_doing(
    tmp_path, end, reason, kept
):
    """#1378: these are the reviews that most need explaining, and their run
    directory is dropped."""
    cancel = threading.Event()
    clock = itertools.count()
    if reason == SUPERSEDED:
        cancel.set()
    result = _run_child(
        tmp_path, _ends(**end, stderr="y" * 5000 + "Killed"), cancel,
        clock=lambda: next(clock), deadline_s=3,
    )  # fmt: skip
    assert result.ok is False and result.reason == reason
    assert result.stderr_tail.endswith("Killed") and len(result.stderr_tail) == 4000
    progress, *trail = result.events_trail
    assert progress == {"phase": "progress", "lenses_done": 4, "settled_usd": "1.25"}
    assert [entry["step"] for entry in trail] == [
        f"s{n}" for n in range(200 - kept, 200)
    ]
    assert all(len(entry["why"]) == 300 for entry in trail)


def test_a_draft_that_does_not_parse_keeps_the_trail(tmp_path, monkeypatch):
    def refuse(draft, *, expect):
        raise ValueError("no such section")

    monkeypatch.setattr(service_run, "summarize_draft", refuse)
    result = _run_child(tmp_path, _ends(0, stderr="odd", draft=b"x", events=2))
    assert (
        result.error == "draft parse failed: ValueError: no such section; stderr: odd"
    )
    assert result.stderr_tail == "odd" and len(result.events_trail) == 2


def test_a_review_whose_lenses_ran_relays_no_trail(tmp_path):
    result = _run_child(tmp_path, _ends(0, stderr="noise", draft=DRAFT.encode()))
    assert result.ok and result.report.lenses_run
    assert (result.stderr_tail, result.events_trail) == ("", ())


def test_a_progress_record_in_the_trail_is_not_repeated(tmp_path):
    result = _run_child(tmp_path, _ends(3, events=10))
    phases = [entry["phase"] for entry in result.events_trail]
    assert len(phases) == 10 and phases.count("progress") == 1


def test_a_silent_run_does_not_report_the_run_before_it(tmp_path):
    first = _run_child(tmp_path, _ends(3, stderr="the first run's own error"))
    assert "the first run's own error" in first.error
    second = _run_child(tmp_path, _ends(-9, events=0))
    assert second.error == "review exited -9: "
    assert (second.stderr_tail, second.events_trail) == ("", ())


# ------------------------------------------------- the delta report (#702)


def _delta_draft() -> str:
    status = json.dumps(
        {
            "mode": "agentic",
            "review_event": "COMMENT",
            "proposed_event": "COMMENT",
            "coverage_complete": True,
            "carried": 1,
            "resolved": 1,
        }
    )
    return (
        f"<!-- atlas-review-status: {status} -->\n"
        "**Review event: COMMENT.**\n"
        "\n"
        "Delta review: builds on the review of `3f6c1e9b2a7d`.\n"
        "\n"
        "## Resolved by the new commits\n"
        "\n"
        '- **P2** `"calc.py:9"`: `"the secret is logged"`. '
        'Reason, quoted: `"the delta deletes the log line"`\n'
        "\n"
        "## Carried, not re-verified\n"
        "\n"
        '- **P3** `"docs/x.md:2"`: `"stale example"`\n'
        "\n"
        "## Findings (verified quotes only)\n"
        "\n"
        '- **P1** [carried, blocker] `"calc.py:4"` (`"tracing lens"`): '
        '"rounds per line"\n'
        "\n"
        "## Lens coverage (attestation ledger)\n"
        "\n"
        "- L1 tracing lens: **clean**; body sha256 ab12\n"
        "\n"
        "Model calls: 4; settled: $0.12; held at reservation: $0.\n"
    )


def test_a_delta_drafts_resolved_and_carried_sections_reach_the_report():
    report = summarize_draft(_delta_draft(), expect="agentic")
    # Mutant: the two delta sections dropped from the parse -- the post
    # would lose what the new commits fixed and what was carried
    # unverifiable, both of which the issue's carry-forward contract
    # promises to a reader.
    assert report.findings == (
        '**P1** [carried, blocker] `"calc.py:4"` (`"tracing lens"`): "rounds per line"',
    )
    assert report.resolved == (
        (
            '**P2** `"calc.py:9"`: `"the secret is logged"`. '
            'Reason, quoted: `"the delta deletes the log line"`'
        ),
    )
    assert report.carried_unverified == ('**P3** `"docs/x.md:2"`: `"stale example"`',)


def test_a_full_review_draft_has_no_delta_sections():
    """A full review's draft (no delta sections at all -- a real one, not
    a stripped delta draft) parses with empty resolved and carried
    lists, so the post of a full review gains neither section."""
    status = json.dumps(
        {
            "mode": "agentic",
            "review_event": "COMMENT",
            "proposed_event": "COMMENT",
            "coverage_complete": True,
        }
    )
    draft = (
        f"<!-- atlas-review-status: {status} -->\n"
        "**Review event: COMMENT.**\n"
        "\n"
        "## Findings (verified quotes only)\n"
        "\n"
        '- **L1-F1** [minor] `"calc.py:2"` (`"lens"`): "rounds early"\n'
        "\n"
        "## Lens coverage (attestation ledger)\n"
        "\n"
        "- L1 lens: **clean**; body sha256 ab12\n"
        "\n"
        "Model calls: 4; settled: $0.12; held at reservation: $0.\n"
    )
    report = summarize_draft(draft, expect="agentic")
    assert report.resolved == ()
    assert report.carried_unverified == ()
    assert report.findings == (
        '**L1-F1** [minor] `"calc.py:2"` (`"lens"`): "rounds early"',
    )


# ------------------------------------------------ the severity floor (S3)


def _lens_finding_draft(lens: str, findings: tuple) -> str:
    """A draft from the real `coordinator.render_draft` whose one lens --
    named, so a floor-tier lens's own findings can be tested against the
    preference tier's -- ran clean with the given verified findings, each
    (severity, problem, fix)."""
    from atlas_reviewer.redact import Redactor

    def checked(severity: Severity, problem: str, fix: str) -> CheckedFinding:
        return CheckedFinding(
            Finding(
                LineRange("calc.py", 2, 3),
                severity,
                Valence.DEFECT,
                Route.ENG,
                Attribution.INTRODUCED,
                problem,
                fix,
                "return sum(round(x, 2) for x in xs)",
            ),
            QuoteSource.HEAD,
        )

    outcome = AttemptOutcome(
        Attestation.ATTESTED,
        findings=tuple(checked(*f) for f in findings),
        changed_files=1,
    )
    review = synthesize([LensResult(lens, 1, "ab12", outcome)])
    return render_draft(review, Redactor())


def test_finding_class_reads_the_controller_tags_and_lens():
    """The severity is the tags bracket's first tag and the lens is the
    parenthesis that names it -- on a line the real `render_draft` wrote,
    so the parse's shape is the controller's own."""
    draft = _lens_finding_draft(
        "checking-restraint", ((Severity.MINOR, "rounds before summing", "sum first"),)
    )
    line = summarize_draft(draft, expect=MODE_AGENTIC).findings[0]
    assert line.startswith("**L1-F1** [minor, defect, route: eng, introduced]")
    assert finding_class(line) == (Severity.MINOR, "checking-restraint")


def test_finding_class_reads_a_carried_lines_severity_from_its_second_tag():
    """A carried finding's tags bracket opens with the carried tag's own
    word (#702); the severity is the tag after it, and the lens arrives
    quoted."""
    line = (
        '- **L1-F1** [carried, blocker] `"calc.py:2-3"` '
        "(`tracing-correctness-and-invariants`): "
        "`the refund path rounds before summing`"
    )
    assert finding_class(line) == (
        Severity.BLOCKER,
        "tracing-correctness-and-invariants",
    )


def test_finding_class_keeps_an_unparseable_line_unclassified():
    """A line that is not a controller-rendered finding classifies as
    (None, ""): the floor keeps what it cannot see, never silently
    drops it."""
    assert finding_class("- a plain bullet that is not a finding") == (None, "")
    assert finding_class("") == (None, "")


def test_finding_class_is_not_confused_by_decoy_anchors_in_quoted_text():
    """The location span and the finding text are data: a `(word): `
    sequence inside either must not move the lens the parse reads. The
    anchor's position -- one span, then the lens parenthesis -- is fixed
    by the line's controller-rendered prefix."""
    draft = _lens_finding_draft(
        "checking-restraint",
        (
            (
                Severity.MINOR,
                "the helper at (sum): rounds twice (fix): wrongly",
                "sum first",
            ),
        ),
    )
    line = summarize_draft(draft, expect=MODE_AGENTIC).findings[0]
    assert finding_class(line) == (Severity.MINOR, "checking-restraint")


def test_finding_class_names_an_unknown_severity_tag_unclassified():
    """A tags bracket whose first tag is not a severity name -- a draft
    this coordinator did not write -- classifies as unclassified, with
    the lens it could still read."""
    line = "**L1-F1** [urgent, defect] `calc.py:2-3` (checking-restraint): text"
    assert finding_class(line) == (None, "checking-restraint")


def test_the_default_floor_keeps_every_finding():
    from atlas_reviewer.repo_config import DEFAULT_POST_CONFIG

    findings = (
        (
            "**L1-F1** [minor, defect, route: eng, introduced] `calc.py:2-3` "
            "(checking-restraint): rounds before summing"
        ),
        (
            "**L1-F2** [nit, defect, route: eng, introduced] `calc.py:2-3` "
            "(checking-restraint): a magic constant"
        ),
    )
    kept, held = apply_severity_floor(findings, DEFAULT_POST_CONFIG.floor)
    assert kept == findings
    assert held == 0


def test_the_floor_holds_below_floor_preference_findings_and_counts_them():
    """The repo's floor holds the preference-tier findings below it from
    the post -- named by the count the post carries, never silent --
    and keeps everything at or above it."""
    from atlas_reviewer.lens_contract import Severity as S

    findings = (
        (
            "**L1-F1** [blocker, defect, route: eng, introduced] `a.py:1` "
            "(reviewing-api-contract-safety): breaks callers"
        ),
        (
            "**L1-F2** [major, defect, route: eng, introduced] `a.py:2` "
            "(checking-restraint): overbuilt"
        ),
        (
            "**L1-F3** [minor, defect, route: eng, introduced] `a.py:3` "
            "(checking-restraint): naming"
        ),
        (
            "**L1-F4** [nit, defect, route: eng, introduced] `a.py:4` "
            "(checking-restraint): wording"
        ),
    )
    kept, held = apply_severity_floor(findings, S("major"))
    assert kept == findings[:2]
    assert held == 2


def test_a_finding_exactly_at_the_floor_is_kept():
    """At the floor means posted: `major` keeps a Major. Kills the
    strict-comparison mutant, which dropped the floor's own tier."""
    from atlas_reviewer.lens_contract import Severity as S

    findings = (
        (
            "**L1-F1** [major, defect, route: eng, introduced] `a.py:2` "
            "(checking-restraint): overbuilt"
        ),
    )
    kept, held = apply_severity_floor(findings, S("major"))
    assert kept == findings and held == 0


def test_a_floor_tier_lens_finding_is_never_held_whatever_its_severity():
    """The tier rule carries over unchanged (D81 Q3): a finding from one
    of the manifest's floor-tier lenses is posted at any severity, under
    any floor the repo raised. Kills the tier-exemption-removed mutant."""
    from atlas_reviewer.lens_contract import Severity as S

    findings = (
        (
            "**L1-F1** [nit, defect, route: eng, introduced] `a.py:4` "
            "(hunting-silent-failures): the swallowed OSError hides the refusal"
        ),
    )
    kept, held = apply_severity_floor(findings, S("blocker"))
    assert kept == findings and held == 0


def test_an_unclassifiable_finding_is_kept_under_any_floor():
    """A line the parse cannot classify is kept: the floor suppresses
    only what it can see. Kills the unclassifiable-dropped mutant."""
    from atlas_reviewer.lens_contract import Severity as S

    findings = ("- a bullet this parse cannot read as a finding",)
    kept, held = apply_severity_floor(findings, S("blocker"))
    assert kept == findings and held == 0


# ---------------------------------------- the tenant path (config slice S10)


def _tenant_credentials():
    from atlas_reviewer.installation_store import TenantCredentials

    return TenantCredentials(
        "https://models.example.invalid/api/v1",
        "sk-tenant-fixture-not-a-real-key",
        "openai/gpt-4o",
    )


def test_the_child_env_gains_the_tenant_variables_and_loses_the_operator_key():
    parent = {
        "ATLAS_OPENROUTER_API_KEY": "sk-operator-secret",
        "ATLAS_SPRITES_TOKEN": "sprite",
        "PATH": "/usr/bin",
    }
    env = child_env(parent, tenant=_tenant_credentials())
    assert env["ATLAS_TENANT_MODEL_KEY"] == "sk-tenant-fixture-not-a-real-key"
    assert env["ATLAS_TENANT_BASE_URL"] == "https://models.example.invalid/api/v1"
    assert env["ATLAS_TENANT_MODEL"] == "openai/gpt-4o"
    # The operator's key never rides a tenant review: the tenant child
    # has no use for it, so the two paths never share a child env.
    assert "ATLAS_OPENROUTER_API_KEY" not in env
    assert "sk-operator-secret" not in env.values()
    assert env["ATLAS_SPRITES_TOKEN"] == "sprite"


def test_a_funding_choice_overlays_the_one_key_and_hides_the_other(tmp_path):
    """The child receives the chosen key in the variable it already
    reads, plus the route and the source name. The other source's
    variable and its value stay in the parent. A pilot choice sets ZDR
    and clears BYOK, and two providers are joined. Kills copying every
    funding key into the child, forgetting the source name, hard-coding
    ``ATLAS_REQUIRE_ZDR`` to ``false``, hard-coding ``ATLAS_FUNDING_BYOK``
    to ``true``, and joining only the first provider."""
    from decimal import Decimal

    from atlas_reviewer.funding import FundingChoice, active_choice

    choice = FundingChoice(
        "subs-a",
        "sk-or-v1-subs-a-secret",
        ("anthropic",),
        False,
        Decimal(195),
        True,
    )
    parent = {
        "ATLAS_OPENROUTER_API_KEY": "sk-operator-secret",
        "ATLAS_FUNDING_SUBS_B": "sk-or-v1-subs-b-secret",
        "ATLAS_FUNDING_SOURCE": "leftover",
        "PATH": "/usr/bin",
    }
    env = child_env(parent, funding=choice)
    assert env["ATLAS_OPENROUTER_API_KEY"] == "sk-or-v1-subs-a-secret"
    assert env["ATLAS_PROVIDERS"] == "anthropic"
    assert env["ATLAS_REQUIRE_ZDR"] == "false"
    assert env["ATLAS_KEY_CEILING_USD"] == "195"
    assert env["ATLAS_FUNDING_SOURCE"] == "subs-a"
    assert env["ATLAS_FUNDING_BYOK"] == "true"
    assert "ATLAS_FUNDING_SUBS_B" not in env
    assert "sk-or-v1-subs-b-secret" not in env.values()
    pilot = FundingChoice(
        "pilot",
        "sk-or-v1-pilot-secret",
        ("google-vertex/global", "amazon-bedrock"),
        True,
        Decimal(5),
        False,
    )
    pilot_env = child_env(parent, funding=pilot)
    assert pilot_env["ATLAS_REQUIRE_ZDR"] == "true"
    assert pilot_env["ATLAS_FUNDING_BYOK"] == "false"
    assert pilot_env["ATLAS_PROVIDERS"] == "google-vertex/global,amazon-bedrock"
    assert pilot_env["ATLAS_OPENROUTER_API_KEY"] == "sk-or-v1-pilot-secret"
    bare = child_env({"ATLAS_OPENROUTER_API_KEY": "sk-or", "PATH": "/usr/bin"})
    assert "ATLAS_FUNDING_SOURCE" not in bare
    assert "ATLAS_FUNDING_BYOK" not in bare
    stray = child_env(
        {
            "ATLAS_OPENROUTER_API_KEY": "sk-or",
            "ATLAS_FUNDING_SOURCE": "leftover",
            "ATLAS_FUNDING_BYOK": "true",
            "PATH": "/usr/bin",
        }
    )
    assert "ATLAS_FUNDING_SOURCE" not in stray
    assert "ATLAS_FUNDING_BYOK" not in stray
    assert "leftover" not in stray.values()
    tenant = child_env(
        {**parent, "ATLAS_FUNDING_BYOK": "true"},
        tenant=_tenant_credentials(),
        funding=choice,
    )
    assert "ATLAS_OPENROUTER_API_KEY" not in tenant
    assert "ATLAS_FUNDING_SOURCE" not in tenant
    assert "ATLAS_FUNDING_BYOK" not in tenant
    assert "sk-or-v1-subs-a-secret" not in tenant.values()

    seen: dict[str, object] = {}

    def popen(argv, env, stdout, stderr):
        seen["env"] = dict(env)
        return _Proc(3)

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        parent,
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
    )
    token = active_choice.set(choice)
    try:
        runner(PrEvent(REPO, 7, SHA), threading.Event())
    finally:
        active_choice.reset(token)
    handed = seen["env"]
    assert handed["ATLAS_OPENROUTER_API_KEY"] == "sk-or-v1-subs-a-secret"
    assert handed["ATLAS_FUNDING_SOURCE"] == "subs-a"
    assert "sk-or-v1-subs-b-secret" not in handed.values()


def test_the_child_env_without_a_tenant_run_carries_no_tenant_variables():
    env = child_env({"ATLAS_OPENROUTER_API_KEY": "sk-or", "PATH": "/usr/bin"})
    assert env["ATLAS_OPENROUTER_API_KEY"] == "sk-or"
    assert "ATLAS_TENANT_MODEL_KEY" not in env
    assert "ATLAS_TENANT_BASE_URL" not in env
    assert "ATLAS_TENANT_MODEL" not in env


def test_a_tenant_run_asks_for_the_tenant_provider_and_live_inference(tmp_path):
    argv = review_argv(
        RunConfig("openrouter", True, tmp_path),
        tmp_path / "run",
        PrEvent(REPO, 7, SHA),
        tenant=_tenant_credentials(),
    )
    assert "--provider" in argv
    assert argv[argv.index("--provider") + 1] == "tenant"
    assert "--allow-live-inference" in argv
    assert "--round-log" in argv


def test_an_operator_run_asks_for_the_operator_provider(tmp_path):
    argv = review_argv(
        RunConfig("openrouter", True, tmp_path),
        tmp_path / "run",
        PrEvent(REPO, 7, SHA),
    )
    assert argv[argv.index("--provider") + 1] == "openrouter"
    assert "--allow-live-inference" in argv


def test_a_tenant_run_starts_the_child_with_the_credentials(tmp_path):
    seen: dict[str, object] = {}

    def popen(argv, env, stdout, stderr):
        seen["argv"] = list(argv)
        seen["env"] = dict(env)
        return _Proc(3)

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {"ATLAS_OPENROUTER_API_KEY": "sk-operator-secret"},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        tenant_source=_tenant_credentials,
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False  # the child exited 3; the wiring is what is pinned
    env = seen["env"]
    assert env["ATLAS_TENANT_MODEL_KEY"] == "sk-tenant-fixture-not-a-real-key"
    assert "ATLAS_OPENROUTER_API_KEY" not in env
    argv = seen["argv"]
    assert argv[argv.index("--provider") + 1] == "tenant"


def test_a_tenant_source_without_credentials_runs_the_operator_path(tmp_path):
    seen: dict[str, object] = {}

    def popen(argv, env, stdout, stderr):
        seen["argv"] = list(argv)
        seen["env"] = dict(env)
        return _Proc(3)

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {"ATLAS_OPENROUTER_API_KEY": "sk-operator-secret"},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        tenant_source=lambda: None,
    )
    runner(PrEvent(REPO, 7, SHA), threading.Event())
    env = seen["env"]
    assert env["ATLAS_OPENROUTER_API_KEY"] == "sk-operator-secret"
    assert "ATLAS_TENANT_MODEL_KEY" not in env
    argv = seen["argv"]
    assert argv[argv.index("--provider") + 1] == "openrouter"


def test_an_unreadable_store_fails_the_run_named_and_never_starts_a_child(
    tmp_path,
):
    from atlas_reviewer.installation_store import InstallationStoreError

    def popen(*_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("the child must not start on a broken store")

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        tenant_source=lambda: (_ for _ in ()).throw(
            InstallationStoreError(
                "the installation record did not decrypt under the store key"
            )
        ),
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    assert result.report is None
    assert "the tenant path refused" in result.error
    assert "did not decrypt" in result.error


def test_an_unacknowledged_consent_fails_the_run_named(tmp_path):
    from atlas_reviewer.installation_store import (
        CONSENT_REQUIRED,
        ConsentNotAcknowledgedError,
    )

    def popen(*_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("the child must not start without consent")

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        tenant_source=lambda: (_ for _ in ()).throw(
            ConsentNotAcknowledgedError(CONSENT_REQUIRED)
        ),
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    assert "consent" in result.error


def test_a_run_registers_the_tenant_key_for_the_parents_scrubber(tmp_path):
    """The parent-side half of the key-leak defense (r1 review of #776,
    Major 1): a run that resolved tenant credentials registers the key
    with the holder the service log's and the poster's redactors read,
    before the child starts -- the key is not in the parent env, so
    `credentials.secret_values` cannot see it."""
    from atlas_reviewer.service_run import RunSecrets

    holder = RunSecrets()
    seen: dict[str, object] = {}

    def popen(argv, env, stdout, stderr):
        seen["env"] = dict(env)
        return _Proc(3)

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {"ATLAS_OPENROUTER_API_KEY": "sk-operator-secret"},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        tenant_source=_tenant_credentials,
        tenant_secrets=holder,
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    assert holder() == ("sk-tenant-fixture-not-a-real-key",)


def test_a_tenant_source_store_failure_registers_nothing(tmp_path):
    from atlas_reviewer.installation_store import InstallationStoreError
    from atlas_reviewer.service_run import RunSecrets

    holder = RunSecrets()
    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {},
        popen=lambda *args, **kwargs: _Proc(0),  # pragma: no cover - never runs
        read_token=lambda _env, _event: ("", ""),
        tenant_source=lambda: (_ for _ in ()).throw(
            InstallationStoreError("the installation record did not decrypt")
        ),
        tenant_secrets=holder,
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    assert holder() == ()


# ------------------------------------------------- the finding-line parse


RESTRAINT = "checking-restraint"
CONTRACT = "reviewing-api-contract-safety"
TRACING = "tracing-correctness-and-invariants"


@pytest.mark.parametrize(
    ("fields", "held", "relocated"),
    [
        ({}, True, False),
        ({"carried": True}, True, False),
        ({"carried": True, "advisory": True}, True, False),
        ({"lenses": (RESTRAINT, CONTRACT)}, True, False),
        ({"lenses": (RESTRAINT, CONTRACT), "carried": True}, True, False),
        ({"lenses": (RESTRAINT, TRACING)}, False, False),
        ({"lenses": (RESTRAINT, TRACING), "carried": True}, False, False),
        ({"advisory": True}, True, False),
        ({"source": "removed lines"}, True, True),
        ({"source": "removed lines", "advisory": True}, True, True),
        ({"source": "head near the citation", "drift": 2}, True, True),
        ({"source": "head near the citation", "drift": 1}, True, True),
        ({"source": "head near the citation"}, True, True),
        # A lens no record could name, or a name cut at the quoting cap.
        ({"lens": "", "carried": True}, False, False),
        ({"lenses": ("", RESTRAINT), "carried": True}, False, False),
        ({"lens": "a" * 700, "carried": True}, False, False),
    ],
)
def test_every_rendered_finding_line_reads_back_its_lenses_and_its_place(
    fields, held, relocated
):
    """Issue #1412: each form is the coordinator's own line, so the writer
    and the two readers cannot drift apart. A Nit is under the Major floor
    unless a floor-tier lens, or one the line cannot name, reported it."""
    from atlas_reviewer.coordinator import _finding_line
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.quotes import QuoteSource
    from atlas_reviewer.service_run import parsed_finding

    nit = Finding(
        LineRange("calc.py", 2, 3),
        Severity.NIT,
        Valence.DEFECT,
        Route.ENG,
        Attribution.INTRODUCED,
        "a (magic): constant",
        "name it",
        evidence="x = 3",
    )
    minted = MintedFinding(
        **{
            "id": "L1-F1",
            "lens": RESTRAINT,
            "finding": nit,
            "verified": True,
            "source": "head",
            **fields,
        }
    )
    assert minted.source in {source.value for source in QuoteSource}
    line = _finding_line(minted, str)
    kept, count = apply_severity_floor((line,), Severity.MAJOR)
    assert (kept, count) == (((), 1) if held else ((line,), 0))
    parsed = parsed_finding(line)
    assert parsed is not None
    assert (parsed.severity, parsed.finding) == (Severity.NIT, nit.finding)
    assert parsed.relocated is relocated
    if held:
        lenses = ", ".join(minted.lenses or (minted.lens,))
        assert finding_class(line) == (Severity.NIT, lenses)


def test_a_finding_line_round_trips_through_the_real_renderer():
    """The parse reads the line the coordinator renders, not a test
    double of it: a finding with a fix and a multi-line evidence, whose
    text carries a backtick and a quote -- the escaping `quote_untrusted`
    writes and the parse undoes."""
    from atlas_reviewer.coordinator import _finding_line
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.service_run import parsed_finding

    minted = MintedFinding(
        "L1-F1",
        "tracing-correctness-and-invariants",
        Finding(
            LineRange("calc.py", 2, 3),
            Severity.MAJOR,
            Valence.DEFECT,
            Route.ENG,
            Attribution.INTRODUCED,
            "rounds `before` summing",
            'sum "first"',
            evidence="cleaned = [round(x, 2) for x in xs]\n    return sum(cleaned)",
        ),
        verified=True,
        source="head",
    )
    parsed = parsed_finding(_finding_line(minted, lambda text: text, None))
    assert parsed is not None
    assert parsed.id == "L1-F1"
    assert parsed.severity is Severity.MAJOR
    assert parsed.location_text == "calc.py:2-3"
    assert parsed.finding == "rounds `before` summing"
    assert parsed.fix == 'sum "first"'
    # The draft quotes evidence whitespace-collapsed into one line; the
    # flattened text is what the parse hands back.
    assert parsed.evidence == (
        "cleaned = [round(x, 2) for x in xs] return sum(cleaned)"
    )


def test_kept_citations_parse_when_optional_spans_are_absent():
    """The kept citations' span (D1210) is read whether or not the line
    carries evidence or siblings: a missing optional span is skipped,
    not the end of the parse. Mutant: the loop stopping at the first
    absent label, which never reaches `Also cited at:`."""
    from atlas_reviewer.service_run import parsed_finding

    parsed = parsed_finding(
        '- **L1-F1** [minor, defect, route: eng, introduced] `"a.py:9"` '
        '(tracing): `"x"`. Fix: `"y"`. Also cited at: `"a.py:1-2, a.py:40"`'
        '. Also reported: `"L2-F1: z; L3-F1: w"` Merge: `"merged: L2-F1, L3-F1"`'
    )
    assert parsed is not None
    assert parsed.fix == "y"
    assert parsed.evidence == ""
    assert parsed.also_cited_at == "a.py:1-2, a.py:40"


def test_a_carried_finding_line_parses_without_fix_or_evidence():
    from atlas_reviewer.coordinator import _finding_line
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.service_run import parsed_finding

    minted = MintedFinding(
        "P1",
        "tracing-correctness-and-invariants",
        Finding(
            LineRange("calc.py", 3, 3),
            Severity.MINOR,
            Valence.DEFECT,
            Route.ENG,
            Attribution.INTRODUCED,
            "carried, re-anchored",
            "a fix the record never stored",
        ),
        verified=True,
        source="head",
        carried=True,
    )
    parsed = parsed_finding(_finding_line(minted, lambda text: text, None))
    assert parsed is not None
    assert parsed.id == "P1"
    assert parsed.severity is Severity.MINOR
    assert parsed.location_text == "calc.py:3"
    assert parsed.fix == "" and parsed.evidence == ""


def test_a_line_that_is_not_a_finding_line_parses_to_none():
    from atlas_reviewer.service_run import parsed_finding

    assert parsed_finding("just a draft line") is None
    assert parsed_finding("- **L1-F1** [minor] no spans here (lens): text") is None


def test_the_child_env_carries_the_installations_review_limits():
    """D1169: the parent hands the stored defaults to the child, and a
    value in the parent's own environment is not the installation's."""
    parent = {
        "PATH": "/usr/bin",
        "ATLAS_INSTALLATION_REVIEW_CEILING_USD": "999",
        "ATLAS_INSTALLATION_REVIEW_WALL_S": "999",
    }
    bare = child_env(parent)
    assert "ATLAS_INSTALLATION_REVIEW_CEILING_USD" not in bare
    assert "ATLAS_INSTALLATION_REVIEW_WALL_S" not in bare
    env = child_env(parent, installation=InstallationLimits(Decimal("15.00"), 5400.0))
    assert env["ATLAS_INSTALLATION_REVIEW_CEILING_USD"] == "15.00"
    assert installation_limits(env) == InstallationLimits(Decimal("15.00"), 5400.0)
    only_wall = child_env(parent, installation=InstallationLimits(None, 600.0))
    assert "ATLAS_INSTALLATION_REVIEW_CEILING_USD" not in only_wall
    assert installation_limits(only_wall) == InstallationLimits(None, 600.0)
    tenant = child_env(
        parent,
        tenant=_tenant_credentials(),
        installation=InstallationLimits(Decimal("15.00"), None),
    )
    assert tenant["ATLAS_INSTALLATION_REVIEW_CEILING_USD"] == "15.00"


def test_unreadable_review_limits_fail_the_run_named_and_never_start_a_child(
    tmp_path,
):
    from atlas_reviewer.installation_store import InstallationStoreError

    def popen(*_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("the child must not start on a broken store")

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        limits_source=lambda: (_ for _ in ()).throw(
            InstallationStoreError("the installation record is corrupt")
        ),
    )
    result = runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert result.ok is False
    assert "review limits could not be read" in result.error
    assert "corrupt" in result.error


def test_the_runner_hands_the_resolved_review_limits_to_the_child(tmp_path):
    seen: dict[str, str] = {}

    class _Done:
        # No pid: run_process renices a real pid, and pid 1 here would
        # renice the test host's init when the suite runs as root.
        returncode = 1

        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

    def popen(_argv, **kwargs):
        seen.update(kwargs["env"])
        return _Done()

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
        limits_source=lambda: InstallationLimits(Decimal("15.00"), 5400.0),
    )
    runner(PrEvent(REPO, 7, SHA), threading.Event())
    assert seen["ATLAS_INSTALLATION_REVIEW_CEILING_USD"] == "15.00"
    assert float(seen["ATLAS_INSTALLATION_REVIEW_WALL_S"]) == 5400.0


def test_the_child_env_carries_the_tier_models():
    """D1172: the child picks the tier, so it needs the operator's models."""
    env = child_env(
        {
            "PATH": "/usr/bin",
            "ATLAS_MODEL_FAST": "vendor/small-1",
            "ATLAS_MODEL_STRONG": "vendor/large-1",
            "ATLAS_MODEL_FAST_WALL_FACTOR": "1",
            "ATLAS_MODEL_STRONG_WALL_FACTOR": "2",
        }
    )
    assert env["ATLAS_MODEL_FAST"] == "vendor/small-1"
    assert env["ATLAS_MODEL_STRONG"] == "vendor/large-1"
    # D1177: and the operator's wall factors for them.
    assert env["ATLAS_MODEL_FAST_WALL_FACTOR"] == "1"
    assert env["ATLAS_MODEL_STRONG_WALL_FACTOR"] == "2"


def test_the_child_env_carries_the_installations_tier_floor():
    """D1173: set by the parent from the store, never passed through."""
    parent = {"PATH": "/usr/bin", "ATLAS_INSTALLATION_MODEL_TIER_FLOOR": "fast"}
    assert "ATLAS_INSTALLATION_MODEL_TIER_FLOOR" not in child_env(parent)
    env = child_env(parent, installation=InstallationLimits(tier_floor="strong"))
    assert env["ATLAS_INSTALLATION_MODEL_TIER_FLOOR"] == "strong"
    assert installation_limits(env).tier_floor == "strong"


def test_the_child_env_carries_the_installations_mode_cap():
    """D1304: set by the parent from the store, never passed through."""
    parent = {"PATH": "/usr/bin", "ATLAS_INSTALLATION_REVIEW_MODE_CAP": "deep"}
    assert "ATLAS_INSTALLATION_REVIEW_MODE_CAP" not in child_env(parent)
    env = child_env(parent, installation=InstallationLimits(mode_cap="quick"))
    assert env["ATLAS_INSTALLATION_REVIEW_MODE_CAP"] == "quick"
    assert installation_limits(env).mode_cap == "quick"


# ------------------------------------- the review child yields the CPU


def test_run_process_lowers_a_real_childs_priority(tmp_path):
    # A real child: its niceness, read from inside it, is the parent's
    # plus CHILD_NICE (capped at 19). Mutant: the lower_priority call
    # dropped from run_process -- the child would print the parent's
    # own niceness and the webhook handler would compete with it.
    out = tmp_path / "nice.txt"
    script = (
        "import os, sys, time\n"
        "time.sleep(0.2)\n"
        f"open({str(out)!r}, 'w').write(str(os.nice(0)))\n"
    )
    code = service_run.run_process(
        [sys.executable, "-c", script],
        {"PATH": os.environ.get("PATH", "")},
        threading.Event(),
        tmp_path / "stderr.txt",
    )
    assert code == 0
    expected = min(19, os.nice(0) + service_run.CHILD_NICE)
    assert int(out.read_text()) == expected


def test_lower_priority_leaves_a_process_without_a_pid_alone():
    class _NoPid:
        pass

    assert service_run.lower_priority(_NoPid()) is False
    assert service_run.lower_priority(type("P", (), {"pid": True})()) is False
    assert service_run.lower_priority(type("P", (), {"pid": 0})()) is False


def test_lower_priority_is_relative_to_the_parent_and_capped(monkeypatch):
    # A parent already at nice 5 or 12: the child goes to 15 or 19, never
    # to an absolute 10, which would be a refused priority raise for 12.
    set_to: list[int] = []
    monkeypatch.setattr(
        service_run.os, "setpriority", lambda _w, _p, value: set_to.append(value)
    )
    proc = type("P", (), {"pid": 4242})()
    for parent, expected in ((0, 10), (5, 15), (12, 19)):
        monkeypatch.setattr(service_run.os, "getpriority", lambda *_a, n=parent: n)
        assert service_run.lower_priority(proc) is True
        assert set_to[-1] == expected


def test_lower_priority_swallows_a_refusal(monkeypatch):
    # A host that refuses the renice still runs the review, at the
    # parent's priority. Mutant: the OSError allowed through -- the
    # review would fail before it started.
    def refuse(*_args):
        raise PermissionError("not permitted")

    monkeypatch.setattr(service_run.os, "setpriority", refuse)
    assert service_run.lower_priority(type("P", (), {"pid": 4242})()) is False


def _go_choice():
    from decimal import Decimal

    from atlas_reviewer.funding import FundingChoice

    return FundingChoice(
        "go",
        "oc_sk_fixture_not_a_real_key",
        (),
        False,
        Decimal(1),
        False,
        "https://opencode.ai/inference/go/openai/v1",
        "claude-haiku-5-5",
        "anthropic/claude-haiku-5.5",
    )


def test_a_go_funding_choice_runs_the_child_on_the_tenant_client(tmp_path):
    """An OpenCode Go choice starts the child with the tenant variables,
    the wire model and the session-header setting, and no OpenRouter key.
    Kills a Go review that reaches the child on the OpenRouter path with
    a Go key, and a lost wire model or session header."""
    from atlas_reviewer.funding import active_choice

    seen: dict[str, object] = {}

    def popen(argv, env, stdout, stderr):
        seen["argv"] = list(argv)
        seen["env"] = dict(env)
        return _Proc(3)

    runner = make_runner(
        RunConfig("openrouter", True, tmp_path),
        {"ATLAS_OPENROUTER_API_KEY": "sk-operator-secret"},
        popen=popen,
        read_token=lambda _env, _event: ("", ""),
    )
    pinned = active_choice.set(_go_choice())
    try:
        runner(PrEvent(REPO, 7, SHA), threading.Event())
    finally:
        active_choice.reset(pinned)
    env = seen["env"]
    assert env["ATLAS_TENANT_MODEL_KEY"] == "oc_sk_fixture_not_a_real_key"
    assert env["ATLAS_TENANT_BASE_URL"] == "https://opencode.ai/inference/go/openai/v1"
    assert env["ATLAS_TENANT_MODEL"] == "anthropic/claude-haiku-5.5"
    assert env["ATLAS_TENANT_WIRE_MODEL"] == "claude-haiku-5-5"
    assert env["ATLAS_TENANT_SESSION_HEADER"] == "true"
    assert "ATLAS_OPENROUTER_API_KEY" not in env
    argv = seen["argv"]
    assert argv[argv.index("--provider") + 1] == "tenant"


def test_the_child_env_carries_the_lens_pass_byte_bound():
    """D1302: an operator's opt-in pass bound reaches the review process."""
    env = child_env(
        {
            "PATH": "/usr/bin",
            "ATLAS_LENS_PASS_BYTES": "400000",
            "ATLAS_PAGE_MASK_TOKENS": "200000",
        }
    )
    assert env["ATLAS_LENS_PASS_BYTES"] == "400000"
    assert env["ATLAS_PAGE_MASK_TOKENS"] == "200000"


def test_a_suggestion_span_round_trips_through_the_draft_line():
    """D1328: a multi-line, indented replacement survives the draft's one
    line intact, and a line without one parses to ''."""
    from atlas_reviewer.notes import quote_code
    from atlas_reviewer.service_run import parsed_finding

    suggestion = "    a = 1\n    b = '`'\n"
    line = (
        '- **L1-F1** [minor, defect, route: eng, introduced] `"a.py:2"` '
        f'(tracing): `"x"`. Fix: `"y"`. Suggestion: {quote_code(suggestion, 200, scrub=lambda t: t)}'
        '. Evidence: `"z"`'
    )
    parsed = parsed_finding(line)
    assert parsed is not None
    assert parsed.suggestion == suggestion and parsed.evidence == "z"
    assert parsed.relocated is False
    assert quote_code("x" * 300, 200, scrub=lambda t: t) == "``"


def test_an_incomplete_status_line_always_carries_a_gap_label():
    """D1358: the report's `coverage_gap` is a fixed label whenever the
    status line says incomplete, `GAP_UNRECORDED` when it names none, and
    empty only for a complete or unsaid line."""
    from atlas_reviewer.notes import COVERAGE_GAPS, GAP_UNRECORDED
    from atlas_reviewer.service_run import _coverage_gap

    assert _coverage_gap({"coverage_complete": True}) == ""
    assert _coverage_gap({}) == ""
    for status in (
        {"coverage_complete": False},
        {"coverage_complete": False, "coverage_gap": ""},
        {"coverage_complete": False, "coverage_gap": "injected text"},
        {"coverage_complete": False, "coverage_gap": 7},
    ):
        assert _coverage_gap(status) == GAP_UNRECORDED
    for label in COVERAGE_GAPS:
        assert (
            _coverage_gap({"coverage_complete": False, "coverage_gap": label}) == label
        )


def test_a_oneshot_status_line_names_its_gap_through_summarize_draft():
    """The one-shot writer's incomplete lines carry a fixed label too, so the
    reader does not report them as unrecorded (D1358)."""
    from atlas_reviewer.service_run import _coverage_gap
    from atlas_reviewer.verdict import (
        FileCoverage,
        ReviewEvent,
        decide,
        parse_status,
        status_line,
    )

    unknown = status_line(decide(ReviewEvent.APPROVE, FileCoverage(None, unknown="x")))
    assert _coverage_gap(parse_status(unknown)) == "no recorded file coverage"
    complete = status_line(decide(ReviewEvent.APPROVE, FileCoverage(2)))
    assert _coverage_gap(parse_status(complete)) == ""
    assert "coverage_gap" not in complete
