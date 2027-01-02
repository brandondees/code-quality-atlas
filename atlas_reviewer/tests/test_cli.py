# SPDX-License-Identifier: MIT
import argparse
import errno
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from atlas_reviewer import aacr, bench_key, cli
from atlas_reviewer.bridge_staging import SourceTrees
from atlas_reviewer.budget import CallLimits
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.fakes import ExecRule, FakeSprites
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.interpreter import PYENV_VERSIONS, PYTHON_TAG
from atlas_reviewer.parity_key import KEY_DIR, load_key, load_runs
from atlas_reviewer.ports import (
    EXIT_HEAD_MOVED,
    EXIT_SOURCE_REFUSED,
    EXIT_SOURCE_TOO_LARGE,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    KeyRefusedError,
    NotFoundError,
    RateLimitedError,
    RefusedError,
    StreamTimeoutError,
)
from atlas_reviewer.rounds import RoundLog, RoundRecord
from atlas_reviewer.runner import (
    EGRESS_SETTLE_ATTEMPTS,
    EGRESS_TAG,
    event_runner_name,
    lens_runner_name,
)
from atlas_reviewer.service_run import _EXIT_REASONS, POSTABLE_EXITS
from atlas_reviewer.source_archive import UnpackLimits
from atlas_reviewer.sprites2 import Sprites2Client
from atlas_reviewer.sprites_api import SpritesClient
from atlas_reviewer.tracing import ReviewTrace

from .helpers import FIXTURE, HEAD, SOURCE_TARBALL, FakeClock, fake_token
from .test_setup_phase import DENY_EGRESS

EVENT = str(FIXTURE / "event.json")


def run_cli(*argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), env=env or {}, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_the_scaled_walls_cap_is_counted_from_the_commands_start(monkeypatch):
    """D1163, review round 2: the service's deadline runs from launch, and
    the review clock starts after the fetches and the picker. The cap the
    derivation gets is what is left of it then."""
    monkeypatch.setattr(cli.time, "monotonic", lambda: 1120.0)
    assert cli._wall_left(4910.0, 1000.0) == 4790.0
    # Nothing left: the derivation's max() keeps the count-derived wall.
    assert cli._wall_left(100.0, 1000.0) == -20.0


def test_funding_spend_prints_each_source_and_refuses_an_unreadable_ledger(
    tmp_path, monkeypatch
):
    """The report is the ledger, grouped in first-seen order. A missing
    file is zero and exits 0. An unreadable file exits 2. No model call
    and no write. Kills printing a source that was not recorded, and
    treating a broken ledger as an empty day."""
    from datetime import date

    from atlas_reviewer.budget import DailySpend, spend_file

    spend = DailySpend(tmp_path, today=lambda: date(2026, 11, 20))
    spend.record("acme/app", Decimal("0.40"), 1)
    spend.record("acme/app", Decimal("1.25"), 2, source="subs-a")
    code, out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "funding-spend",
        "--repo",
        "acme/app",
        "--day",
        "2026-11-20",
    )
    assert code == 0
    assert err == ""
    assert out == "(unset) 0.40\nsubs-a 1.25\n"
    monkeypatch.setattr("atlas_reviewer.budget._utc_today", lambda: date(2026, 11, 20))
    today = DailySpend(tmp_path)
    today.record("acme/today", Decimal("1.25"), 1, source="subs-a")
    default_code, default_out, default_err = run_cli(
        "--state-dir", str(tmp_path), "funding-spend", "--repo", "acme/today"
    )
    assert default_code == 0
    assert default_err == ""
    assert default_out == "subs-a 1.25\n"
    missing, missing_out, missing_err = run_cli(
        "--state-dir",
        str(tmp_path),
        "funding-spend",
        "--repo",
        "acme/none",
        "--day",
        "2026-01-01",
    )
    assert missing == 0
    assert missing_out == ""
    assert missing_err == ""
    path = spend_file(tmp_path, "acme/app", date(2026, 11, 20))
    path.write_text(path.read_text(encoding="utf-8") + "nope\n", encoding="utf-8")
    bad, _bad_out, bad_err = run_cli(
        "--state-dir",
        str(tmp_path),
        "funding-spend",
        "--repo",
        "acme/app",
        "--day",
        "2026-11-20",
    )
    assert bad == 2
    assert "unreadable" in bad_err
    path.write_bytes(b"\xff\xfe")
    decoded, _decoded_out, decoded_err = run_cli(
        "--state-dir",
        str(tmp_path),
        "funding-spend",
        "--repo",
        "acme/app",
        "--day",
        "2026-11-20",
    )
    assert decoded == 2
    assert "could not be read" in decoded_err
    usage, _, usage_err = run_cli(
        "--state-dir", str(tmp_path), "funding-spend", "--repo", "noslash"
    )
    assert usage == 2
    assert "owner/name" in usage_err
    traversal, _, traversal_err = run_cli(
        "--state-dir", str(tmp_path), "funding-spend", "--repo", "../x"
    )
    assert traversal == 2
    assert "owner/name" in traversal_err
    day, _, day_err = run_cli(
        "--state-dir",
        str(tmp_path),
        "funding-spend",
        "--repo",
        "acme/app",
        "--day",
        "2026-13-40",
    )
    assert day == 2
    assert "YYYY-MM-DD" in day_err


@pytest.mark.parametrize(
    "flag",
    [
        "--reservation-usd",
        "--max-calls",
        "--max-turns",
        "--lens-wall-seconds",
        "--review-wall-seconds",
        "--max-input-tokens",
        "--max-output-tokens",
        "--reasoning-max-tokens",
    ],
)
def test_review_rejects_an_agentic_limit_flag(flag, capsys):
    """The one-shot `review` parser takes none of the eight agentic limit
    flags. A mutant that adds one of them to `review` parses it, and that
    flag's case fails."""
    with pytest.raises(SystemExit) as raised:
        cli.main(["review", "--event", EVENT, "--dry-run", flag, "1"], env={})
    assert raised.value.code == 2
    assert f"unrecognized arguments: {flag} 1" in capsys.readouterr().err


def test_agentic_settings_do_not_change_a_one_shot_review(tmp_path):
    code, out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "review",
        "--event",
        EVENT,
        "--dry-run",
        env={"ATLAS_MAX_CALLS": "10", "ATLAS_MAX_TURNS": "nope"},
    )
    assert code == cli.EXIT_INCOMPLETE
    assert "reservation_usd" not in err
    assert "max_turns" not in err
    assert out.startswith("<!-- atlas-review-status: {")
    bare, bare_out, bare_err = run_cli(
        "--state-dir",
        str(tmp_path),
        "review",
        "--event",
        EVENT,
        "--dry-run",
        env={"ATLAS_MAX_CALLS": "10"},
    )
    assert bare == cli.EXIT_INCOMPLETE
    assert "max_calls" not in bare_err
    assert bare_out.startswith("<!-- atlas-review-status: {")


def test_a_mistyped_archive_cap_refuses_the_review_at_the_boundary(tmp_path):
    """`ATLAS_MAX_ARCHIVE_BYTES` is a setting the one-shot review reads
    like every other command: a value that does not parse is refused
    with the variable named, before anything of the review runs."""
    code, out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "review",
        "--event",
        EVENT,
        "--dry-run",
        env={"ATLAS_MAX_ARCHIVE_BYTES": "big"},
    )
    assert code == cli.EXIT_USAGE
    assert "ATLAS_MAX_ARCHIVE_BYTES" in err
    assert out == ""


def test_a_dry_run_does_not_read_the_model_route(tmp_path):
    code, out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "review",
        "--event",
        EVENT,
        "--dry-run",
        env={"ATLAS_MODEL": "not a model", "ATLAS_PROVIDERS": ""},
    )
    assert code == cli.EXIT_INCOMPLETE
    assert "not an OpenRouter model id" not in err
    assert out.startswith("<!-- atlas-review-status: {")


def test_the_live_provider_uses_the_model_flag_and_one_provider(tmp_path):
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.telemetry import Telemetry

    from .test_openrouter import API, KEY, MODEL_ID, OpenRouterFake, catalog, reply

    alt = "deepseek/deepseek-v4.1-flash"
    listed = catalog()
    listed["data"]["id"] = alt
    fake = OpenRouterFake(catalogs={alt: reply(listed)})
    held = {}

    def factory(key, limits):
        provider = OpenRouterProvider(fake, key, limits=limits)
        held["provider"] = provider
        return provider

    args = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "openrouter",
            "--allow-live-inference",
            "--model",
            alt,
            "--providers",
            "deepinfra/fp8",
        ]
    )
    env = {cli.ENV_OPENROUTER_KEY: KEY, "ATLAS_MODEL": MODEL_ID}
    cli._select_provider(
        args, env, factory, Telemetry(FakeClock()), CallLimits(max_calls=3)
    )
    assert held["provider"].model_id == alt
    assert held["provider"]._providers == ("deepinfra/fp8",)
    assert held["provider"].byok_source is False
    assert [url for _method, url, _headers, _body in fake.requests] == [f"{API}/key"]
    cli._select_provider(
        args,
        {**env, "ATLAS_FUNDING_BYOK": "true"},
        factory,
        Telemetry(FakeClock()),
        CallLimits(max_calls=3),
    )
    assert held["provider"].byok_source is True
    # The deployment, the command and the event's pull request (D1253).
    cli._select_provider(
        args,
        {**env, "FLY_APP_NAME": "atlas-reviewer-service"},
        factory,
        Telemetry(FakeClock()),
        CallLimits(max_calls=3),
        cli.load_event(Path(EVENT)),
    )
    attribution = held["provider"].attribution
    assert (attribution.deploy, attribution.command) == (
        "atlas-reviewer-service",
        "review",
    )
    assert attribution.repo and attribution.pr > 0

    refused = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "openrouter",
            "--allow-live-inference",
            "--model",
            "anthropic/claude-sonnet-5.5:online",
        ]
    )
    with pytest.raises(BoundaryError, match="not an OpenRouter model id"):
        cli._select_provider(
            refused, env, factory, Telemetry(FakeClock()), CallLimits(max_calls=3)
        )


def test_allow_safety_retention_is_wired_from_the_flag(tmp_path):
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.telemetry import Telemetry

    from .test_openrouter import KEY, OpenRouterFake

    held = {}

    def factory(key, limits):
        provider = OpenRouterProvider(OpenRouterFake(), key, limits=limits)
        held["provider"] = provider
        return provider

    args = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "openrouter",
            "--allow-live-inference",
            "--allow-safety-retention",
        ]
    )
    cli._select_provider(
        args,
        {cli.ENV_OPENROUTER_KEY: KEY},
        factory,
        Telemetry(FakeClock()),
        CallLimits(max_calls=3),
    )
    assert held["provider"]._route.allow_safety_retention is True
    assert held["provider"]._route.require_zdr is True


def test_no_require_zdr_is_wired_from_the_flag(tmp_path):
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.telemetry import Telemetry

    from .test_openrouter import KEY, OpenRouterFake

    held = {}

    def factory(key, limits):
        provider = OpenRouterProvider(OpenRouterFake(), key, limits=limits)
        held["provider"] = provider
        return provider

    args = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "openrouter",
            "--allow-live-inference",
            "--no-require-zdr",
        ]
    )
    cli._select_provider(
        args,
        {cli.ENV_OPENROUTER_KEY: KEY, "ATLAS_REQUIRE_ZDR": "true"},
        factory,
        Telemetry(FakeClock()),
        CallLimits(max_calls=3),
    )
    assert held["provider"]._route.require_zdr is False


@pytest.mark.parametrize(
    ("flag", "env", "ceiling"),
    [
        (["--key-ceiling-usd", "12.5"], {}, Decimal("12.5")),
        ([], {cli.ENV_KEY_CEILING_USD: "20"}, Decimal(20)),
    ],
    ids=["flag", "env"],
)
def test_the_key_ceiling_is_wired_to_the_provider(tmp_path, flag, env, ceiling):
    """`_select_provider`, called directly: the ceiling `_key_ceiling`
    reads from the flag or the environment is set on the OpenRouter
    provider it returns (issue #678). Without that assignment the provider
    keeps `key_ceiling = None`, which is no ceiling at all."""
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.telemetry import Telemetry

    from .test_openrouter import KEY, OpenRouterFake

    held = {}

    def factory(key, limits):
        provider = OpenRouterProvider(OpenRouterFake(), key, limits=limits)
        held["provider"] = provider
        return provider

    args = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "openrouter",
            "--allow-live-inference",
            *flag,
        ]
    )
    cli._select_provider(
        args,
        {cli.ENV_OPENROUTER_KEY: KEY, **env},
        factory,
        Telemetry(FakeClock()),
        CallLimits(max_calls=3),
    )
    assert held["provider"].key_ceiling == ceiling


def test_agentic_review_accepts_no_require_zdr(tmp_path):
    args = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "agentic-review",
            "--event",
            EVENT,
            "--dry-run",
            "--no-require-zdr",
        ]
    )
    assert args.no_require_zdr is True


def test_dry_run_needs_no_credentials_and_prints_a_draft(tmp_path):
    code, out, _ = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run"
    )
    assert code == cli.EXIT_INCOMPLETE
    assert out.startswith("<!-- atlas-review-status: {")
    assert "\n# Code Quality Atlas review -- DRAFT\n" in out
    assert "Mode | dry run" in out


@pytest.mark.parametrize(
    ("depth", "expected"),
    [
        ("triage", "triage depth makes no picker call"),
        ("review", "the lens picker was not called"),
    ],
)
def test_depth_reaches_lens_selection(tmp_path, depth, expected):
    code, out, _ = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--depth", depth,
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE
    assert expected in out


def test_dry_run_can_write_the_draft_to_a_file(tmp_path):
    target = tmp_path / "draft.md"
    code, out, _ = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run", "--out", str(target),
        "--expect", "check_run:security-scan", "--include-issues",
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE
    assert "written to" in out
    assert "review event: COMMENT; coverage_complete=false; unreviewed_files=2" in out
    text = target.read_text()
    assert "security-scan" in text
    assert "Issue context: off" not in text
    assert "issue-7" in text


def test_an_out_path_in_a_missing_directory_is_refused_before_the_review(tmp_path):
    target = tmp_path / "no-such-dir" / "draft.md"
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run", "--out", str(target),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "not a file in an existing directory" in err
    assert out == ""


def test_an_unwritable_out_path_is_refused_before_the_review(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.os, "access", lambda path, mode: False)
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--out", str(tmp_path / "draft.md"),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "not writable" in err


def test_a_failed_draft_write_still_prints_the_draft(tmp_path, monkeypatch):
    target = tmp_path / "draft.md"
    real = cli.os.open

    def failing(path, *args, **kwargs):
        if Path(path) == target:
            raise OSError("disk full")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(cli.os, "open", failing)
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run", "--out", str(target),
    )  # fmt: skip
    assert code == cli.EXIT_DRAFT_NOT_WRITTEN
    assert "\n# Code Quality Atlas review -- DRAFT\n" in out
    assert "review event:" not in out
    assert "disk full" in err
    assert "the draft went to stdout" in err
    assert "review event: COMMENT; coverage_complete=false; unreviewed_files=2" in err


@pytest.mark.parametrize("command", ["review", "agentic-review"])
def test_a_draft_cut_short_leaves_nothing_at_out(tmp_path, monkeypatch, command):
    """Issue #1379: the disk fills part-way through the draft. The service
    reads the file by the exit code, so neither may say there is a review."""
    target = tmp_path / "draft.md"
    target.write_text("an earlier draft\n", encoding="utf-8")
    real = cli.os.fdopen

    def filling(fd, *args, **kwargs):
        handle = real(fd, *args, **kwargs)
        if target.stat().st_ino == os.fstat(fd).st_ino:
            write = handle.write

            def short(text):
                write(text[:200])
                handle.flush()
                raise OSError(errno.ENOSPC, "No space left on device")

            handle.write = short
        return handle

    monkeypatch.setattr(cli.os, "fdopen", filling)
    code, out, err = run_cli(
        "--state-dir", str(tmp_path / "state"), command, "--event", EVENT,
        "--dry-run", "--out", str(target),
    )  # fmt: skip
    assert "No space left on device" in err
    assert "<!-- atlas-review-status: {" in out
    assert target.read_text(encoding="utf-8") == ""
    assert code == cli.EXIT_DRAFT_NOT_WRITTEN
    assert code not in POSTABLE_EXITS


def test_without_out_the_summary_goes_to_stderr_and_stdout_is_only_the_draft(tmp_path):
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run"
    )
    assert code == cli.EXIT_INCOMPLETE
    assert out.startswith("<!-- atlas-review-status: {")
    assert "review event:" not in out and "telemetry:" not in out
    assert "telemetry: " in err and "(not written)" in err
    assert "review event: COMMENT; coverage_complete=false" in err


@pytest.mark.parametrize(
    "script,message",
    [
        ("{not json", "cannot read runner script"),
        ("[1, 2]", "must hold a JSON object"),
        ('{"exec": [{"match": "x"}]}', "invalid runner script"),
    ],
)
def test_a_bad_runner_script_is_a_usage_error(tmp_path, script, message):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURE, fixtures)
    (fixtures / "runner-script.json").write_text(script)
    code, out, err = run_cli(
        "--state-dir", str(tmp_path / "state"), "review", "--event", EVENT,
        "--dry-run", "--fixtures", str(fixtures),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert message in err
    assert "Traceback" not in err
    assert out == ""


def test_a_missing_fixture_directory_is_a_usage_error(tmp_path):
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--fixtures", str(tmp_path / "nowhere"),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "fixture directory" in err


@pytest.mark.parametrize(
    "command", [("review", "--event", EVENT, "--dry-run"), ("sweep",)]
)
def test_a_state_dir_under_a_file_is_a_usage_error(tmp_path, command):
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    code, _, err = run_cli(
        "--state-dir", str(blocker / "state"), *command,
        env={cli.ENV_SPRITES_TOKEN: "org/1/sprites-secret"},
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "--state-dir" in err and "cannot be created" in err


def test_an_events_file_under_a_file_is_a_usage_error(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--events", str(blocker / "e.jsonl"),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "telemetry file" in err


def test_a_dangling_out_symlink_is_refused_before_the_review(tmp_path):
    link = tmp_path / "draft.md"
    link.symlink_to(tmp_path / "missing" / "target.md")
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--out", str(link),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "symlink to a missing target" in err
    assert out == ""


def test_drafts_telemetry_ledger_and_lock_are_private(tmp_path, monkeypatch):
    live_github(monkeypatch)
    state = tmp_path / "s1" / "s2" / "state"
    draft = tmp_path / "draft.md"
    code = cli.main(
        ["--state-dir", str(state), "review", "--event", EVENT, "--out", str(draft)],
        env=APP_ENV, out=io.StringIO(), err=io.StringIO(), sprites_factory=scripted_sprites,
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE
    events = tmp_path / "e1" / "e2" / "events.jsonl"
    code, _, _ = run_cli(
        "--state-dir", str(state), "review", "--event", EVENT, "--dry-run",
        "--events", str(events),
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE
    (default_events,) = (state / "telemetry").glob("review-*.jsonl")
    files = (draft, default_events, events, events.with_name("events.jsonl.lock"))
    for path in (*files, state / "runners.ledger", state / "review.lock"):
        assert path.stat().st_mode & 0o777 == 0o600, path
    created = (state.parent.parent, state.parent, state, state / "telemetry")
    for path in (*created, events.parent.parent, events.parent):
        assert path.stat().st_mode & 0o777 == 0o700, path


def test_module_entry_point_runs_offline(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "atlas_reviewer",
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": ""},
        cwd=FIXTURE.parent.parent.parent,
    )
    assert result.returncode == cli.EXIT_INCOMPLETE, result.stderr
    assert "DRAFT" in result.stdout


@pytest.mark.parametrize(
    "payload,message",
    [
        ("not json", "cannot read event file"),
        ("[1]", "JSON object"),
        (
            json.dumps({"repo": "o/r", "pr_number": 1, "head_sha": "short"}),
            "invalid event",
        ),
        (
            json.dumps({"repo": None, "pr_number": 1, "head_sha": [1]}),
            "invalid event",
        ),
        (
            json.dumps(
                {"repo": "o/r", "pr_number": 1, "head_sha": HEAD, "delta_from": "abc"}
            ),
            "invalid event",
        ),
    ],
)
def test_bad_event_files_are_usage_errors(tmp_path, payload, message):
    path = tmp_path / "event.json"
    path.write_text(payload)
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", str(path), "--dry-run"
    )
    assert code == cli.EXIT_USAGE
    assert message in err


def test_an_event_file_with_a_delta_base_round_trips_through_load_event(tmp_path):
    """The wire path (round-3 R3-F3): `load_event` reads the run child's
    `delta_from` back from the event file it was written to."""
    path = tmp_path / "event.json"
    path.write_text(
        json.dumps(
            {"repo": "o/r", "pr_number": 7, "head_sha": HEAD, "delta_from": HEAD}
        ),
        encoding="utf-8",
    )
    assert cli.load_event(path).delta_from == HEAD


def test_bad_expect_values_are_usage_errors(tmp_path):
    code, _, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "review",
        "--event",
        EVENT,
        "--dry-run",
        "--expect",
        "nope",
    )
    assert code == cli.EXIT_USAGE
    assert "KIND:NAME" in err


APP_ENV = {
    cli.ENV_APP_ID: "5648875",
    cli.ENV_APP_KEY: "-----BEGIN PRIVATE KEY-----\\nnot-a-real-key\\n-----END PRIVATE KEY-----",
    cli.ENV_INSTALLATION_ID: "12345",
    cli.ENV_SPRITES_TOKEN: "org/1/sprites-secret",
}


def scripted_sprites(env):
    return FakeSprites.from_script(
        json.loads((FIXTURE / "runner-script.json").read_text())
    )


@pytest.mark.parametrize(
    "dropped",
    [cli.ENV_APP_ID, cli.ENV_APP_KEY, cli.ENV_INSTALLATION_ID, cli.ENV_SPRITES_TOKEN],
)
def test_live_mode_names_the_missing_credential(tmp_path, dropped):
    env = {k: v for k, v in APP_ENV.items() if k != dropped}
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, env=env
    )
    assert code == cli.EXIT_USAGE
    assert dropped in err


@pytest.mark.parametrize("raw", ["12a", "0", "000", "\u00b2", "-5"])
def test_installation_id_must_be_numeric(tmp_path, raw):
    env = {**APP_ENV, cli.ENV_INSTALLATION_ID: raw}
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, env=env
    )
    assert code == cli.EXIT_USAGE
    assert "must be a positive integer" in err


def test_sweep_needs_the_sprites_token(tmp_path):
    code, _, err = run_cli("--state-dir", str(tmp_path), "sweep")
    assert code == cli.EXIT_USAGE
    assert cli.ENV_SPRITES_TOKEN in err


def _history_args(tmp_path, *, dry_run=False, fixture=None):
    return SimpleNamespace(
        dry_run=dry_run,
        fixtures=str(tmp_path),
        fixture=fixture,
        event=str(tmp_path / "event.json"),
        include_issues=False,
    )


def test_dry_run_wiring_loads_the_fixture_history(tmp_path):
    """The eval path's history is the fixture's own: `history.bundle` and
    `history-base.txt` from the fixture directory become the review's
    bundle, and no live source exists (round 1 of #860's coverage
    advisory)."""
    from atlas_reviewer.history_source import HistoryBundle

    (tmp_path / "history.bundle").write_bytes(b"bundle bytes")
    (tmp_path / "history-base.txt").write_text("a" * 40 + "\n")
    bundle, source = cli._history_wiring(
        _history_args(tmp_path, dry_run=True), {}, SourceTrees(b"", b"", "b" * 40, "c" * 40),
        ExitStack(), lambda reason: None,
    )  # fmt: skip
    assert source is None
    assert bundle == HistoryBundle(bundle=b"bundle bytes", base_sha="a" * 40)


def test_live_eval_run_wiring_uses_the_fixture_history_without_the_network(
    tmp_path, monkeypatch
):
    """A non-dry `eval-run --fixture` reads the fixture's own history
    bundle, exactly as its dry run does: the parity key's lenses were read
    on that bundle, and an eval holds no App credentials, so the fetch
    path would only ever record `acquisition_failed` (the 2026-11-30
    Stage 1 parity run). The fetch callable is pinned to explode and no
    credential is in the environment, so reaching either is a failure."""
    from atlas_reviewer.history_source import HistoryBundle

    (tmp_path / "history.bundle").write_bytes(b"bundle bytes")
    (tmp_path / "history-base.txt").write_text("a" * 40 + "\n")

    def fetch(*_a, **_kw):
        raise AssertionError("a fixture-carrying run must not fetch history")

    monkeypatch.setattr(cli, "bundle_from_repository", fetch)
    args = _history_args(tmp_path, fixture=str(tmp_path))
    bundle, source = cli._history_wiring(
        args, {}, SourceTrees(b"", b"", "b" * 40, "c" * 40),
        ExitStack(), lambda reason: None,
    )  # fmt: skip
    assert source is None
    assert bundle == HistoryBundle(bundle=b"bundle bytes", base_sha="a" * 40)


@pytest.mark.parametrize(
    "raw", [b"\xff\xfe", b"not-a-sha\n"], ids=["not-utf8", "not-hex"]
)
def test_the_history_wiring_turns_a_malformed_fixture_base_into_a_usage_error(
    tmp_path, raw
):
    """`_history_wiring` raises `UsageError` naming `history-base.txt`
    when the fixture's base file is malformed, on the dry-run path this
    test drives (issue #909). Without the wiring's `except ValueError`
    the loader's `ValueError` leaves the wiring as it is, which is not
    one of the errors `main` maps to an exit code."""
    (tmp_path / "history.bundle").write_bytes(b"bundle bytes")
    (tmp_path / "history-base.txt").write_bytes(raw)
    with pytest.raises(cli.UsageError, match="history-base.txt"):
        cli._history_wiring(
            _history_args(tmp_path, dry_run=True), {}, SourceTrees(b"", b"", "b" * 40, "c" * 40),
            ExitStack(), lambda reason: None,
        )  # fmt: skip


def test_live_wiring_fetches_the_pr_head_and_notes_every_failure(tmp_path, monkeypatch):
    """The live source fetches the pull request's own head ref from the
    repo's HTTPS URL, with the trees' merge-base as the range's base --
    and every failure notes one coarse reason into the run's events
    surface, so a permanently broken acquisition is visible instead of
    reading as an ordinary no-history run (round 1 of #860)."""
    event = cli.load_event(Path(EVENT))

    seen = {}

    def capture(url, head_ref, head_sha, merge_base_sha, workdir, **kw):
        seen.update(
            url=url,
            head_ref=head_ref,
            head_sha=head_sha,
            merge_base_sha=merge_base_sha,
            **kw,
        )

    monkeypatch.setattr(cli, "bundle_from_repository", capture)
    reasons = []
    _bundle, source = cli._history_wiring(
        _history_args(tmp_path),
        {cli.ENV_INSTALLATION_TOKEN: "installation-token"},
        SourceTrees(b"", b"", "b" * 40, event.head_sha),
        ExitStack(), reasons.append,
    )  # fmt: skip
    assert _bundle is None and source is not None
    assert source(event) is None
    assert seen["url"] == f"https://github.com/{event.repo}.git"
    assert seen["head_ref"] == f"refs/pull/{event.pr_number}/head"
    assert seen["head_sha"] == event.head_sha
    assert seen["merge_base_sha"] == "b" * 40
    assert seen["token"] == "installation-token"
    assert reasons == [], "a successful acquisition must not note anything"

    def raises(*_a, **_kw):
        raise RuntimeError("the acquisition exploded")

    monkeypatch.setattr(cli, "bundle_from_repository", raises)
    assert source(event) is None
    assert reasons[-1] == "acquisition_failed"


def test_live_wiring_mint_failure_also_notes(tmp_path, monkeypatch):
    """A credential mint that fails is the acquisition's failure too: the
    broad contract catch notes it, and nothing raises out of the
    review's path (round 1 of #860, silent failure)."""
    event = cli.load_event(Path(EVENT))
    reasons = []
    _bundle, source = cli._history_wiring(
        _history_args(tmp_path), {},  # no credentials at all
        SourceTrees(b"", b"", "b" * 40, event.head_sha),
        ExitStack(), reasons.append,
    )  # fmt: skip
    assert source(event) is None
    assert reasons == ["acquisition_failed"]


def test_live_wiring_mints_scoped_read_only_tokens_and_scrubs_credentials(
    tmp_path, monkeypatch
):
    seen = {}

    class Tokens:
        def __init__(self, transport, clock, **kwargs):
            seen.update(kwargs)

        def secrets(self):
            return (fake_token("ghs_"),)

    def github(transport, tokens):
        seen["tokens"] = tokens
        return FixtureGitHub(FIXTURE)

    monkeypatch.setattr(cli, "AppInstallationTokens", Tokens)
    monkeypatch.setattr(cli, "GitHubClient", github)
    env = {**APP_ENV, cli.ENV_STATE_DIR: str(tmp_path)}
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["review", "--event", EVENT, "--include-issues"],
        env=env, out=out, err=err, sprites_factory=scripted_sprites,
    )  # fmt: skip
    # No model ran (offline provider), so file coverage is incomplete.
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    assert seen["app_id"] == "5648875"
    assert seen["installation_id"] == 12345
    assert seen["private_key"].count("\n") == 2
    assert seen["repositories"] == ("example-app",)
    assert set(seen["permissions"].values()) == {"read"}
    assert seen["permissions"]["issues"] == "read"
    assert isinstance(seen["tokens"], Tokens)
    draft = out.getvalue()
    assert "Mode | live" in draft
    assert "not-a-real-key" not in draft
    assert (tmp_path / "runners.ledger").read_text() == ""


def test_issues_permission_is_only_requested_when_opted_in(tmp_path, monkeypatch):
    seen = {}

    def tokens(transport, clock, **kwargs):
        seen.update(kwargs)
        return type("T", (), {"secrets": lambda self: ()})()

    monkeypatch.setattr(cli, "AppInstallationTokens", tokens)
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT],
        env=APP_ENV, out=io.StringIO(), err=io.StringIO(), sprites_factory=scripted_sprites,
    )  # fmt: skip
    assert "issues" not in seen["permissions"]


class StubOpenRouter:
    name = "openrouter:anthropic/claude-sonnet-5.5"

    def __init__(self, key, refuse=False, reply="narrative from the stub"):
        self.key, self.refuse, self.preflighted = key, refuse, False
        self.reply = reply

    def preflight(self):
        if self.refuse:
            raise BoundaryError("key limit is unset (unlimited); refusing")
        self.preflighted = True

    def complete(self, prompt):
        assert self.preflighted
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def usage_lines(self):
        return ("call 1: ok; $0.0100",)


@pytest.mark.parametrize(
    "extra,message",
    [
        ((), "live inference is off"),
        (("--allow-live-inference", "--dry-run"), "--dry-run is offline-only"),
    ],
)
def test_openrouter_needs_the_explicit_flag_and_never_runs_in_dry_run(
    tmp_path, extra, message
):
    made = []
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT, "--provider", "openrouter", *extra],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=io.StringIO(), err=(err := io.StringIO()),
        openrouter_factory=lambda key, limits: made.append(key) or StubOpenRouter(key),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert message in err.getvalue()
    assert made == []


def test_openrouter_needs_its_key(tmp_path):
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT,
        "--provider", "openrouter", "--allow-live-inference", env=APP_ENV,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert cli.ENV_OPENROUTER_KEY in err


@pytest.mark.parametrize("raw", ["sk-or-v1-x\n", "sk-or\n-v1-x"])
def test_a_pasted_key_is_used_stripped_or_refused(tmp_path, raw):
    """Issue #1388: a review child reads the key the service holds."""
    made = []

    def factory(key, limits):
        made.append(key)
        raise cli.UsageError("far enough")

    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT, "--provider", "openrouter", "--allow-live-inference"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: raw},
        out=io.StringIO(), err=(err := io.StringIO()), openrouter_factory=factory,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "-v1-x" not in err.getvalue()
    if made:
        assert made == ["sk-or-v1-x"]
    else:
        assert "sk-or\n-v1-x" == raw and "visible ASCII" in err.getvalue()


def test_openrouter_preflight_refusal_stops_before_any_review(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "AppInstallationTokens", lambda *a, **k: pytest.fail("wired")
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=out, err=err,
        openrouter_factory=lambda key, limits: StubOpenRouter(key, refuse=True),
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "unlimited" in err.getvalue()
    assert out.getvalue() == ""


def test_openrouter_review_reports_model_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    made = []
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=out, err=io.StringIO(),
        sprites_factory=scripted_sprites,
        openrouter_factory=lambda key, limits: made.append(StubOpenRouter(key)) or made[-1],
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert made[0].key == "sk-or-v1-x"
    draft = out.getvalue()
    assert "- call 1: ok; $0.0100" in draft
    assert "sk-or-v1-x" not in draft


def test_probe_runner_reports_tool_availability_and_destroys(tmp_path):
    api = scripted_sprites({})
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    text = out.getvalue()
    assert "status: completed" in text
    assert "cleanup: destroyed (verified absent)" in text
    assert "tool python3: present" in text
    assert "raw exec response sample:" in text
    assert f"stdin round-trip: ok: sent {3 * 1024 * 1024} bytes" in text
    assert (
        "upload round-trip: ok: uploaded 75200, 200000, 3145728 and 8388608 bytes"
        in text
    )
    assert "outbound connection: UNVERIFIED" in text
    assert api.live_names() == ()


def test_probe_runner_runs_concurrent_probes_and_destroys_every_sprite(tmp_path):
    api = scripted_sprites({})
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "3"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    text = out.getvalue()
    assert text.count("== probe ") == 3
    assert text.count("status: completed") == 3
    assert text.count("cleanup: destroyed (verified absent)") == 3
    assert (
        text.count(
            "upload round-trip: ok: uploaded 75200, 200000, 3145728 and 8388608 bytes"
        )
        == 3
    )
    assert api.live_names() == ()


def test_the_probe_deadline_default_fits_its_payloads():
    """The parser's own default is what a bare `probe-runner` runs under:
    the 8 MiB upload goes out as one chunked exec after another at the
    runner's chunk size, and the 120s default the flag carried before the
    payloads grew could not hold the probe's own round-trips."""
    args = cli.build_parser().parse_args(["probe-runner"])
    assert args.deadline_seconds == 600.0


def test_probe_runner_refuses_a_concurrency_outside_its_bounds(tmp_path):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "0"],
        env={}, out=out, err=err, sprites_factory=lambda env: FakeSprites(),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "must be between 1 and 16" in err.getvalue()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "17"],
        env={}, out=out, err=err, sprites_factory=lambda env: FakeSprites(),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "must be between 1 and 16" in err.getvalue()


def test_probe_runner_exits_nonzero_when_the_runner_can_connect_out(
    tmp_path, monkeypatch
):
    waits: list[float] = []
    monkeypatch.setattr("atlas_reviewer.runner._sleep", waits.append)

    class OpenEgress(FakeSprites):
        def _answer(self, script, stdin):
            if EGRESS_TAG in script:
                return f"{EGRESS_TAG}:1.1.1.1:443:tried:connected:0", 0
            return super()._answer(script, stdin)

    api = OpenEgress()
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "1"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "outbound connection: OPEN: 1.1.1.1:443 CONNECTED" in out.getvalue()
    assert "probe: FAILED" in out.getvalue()
    assert api.live_names() == ()
    # The open verdict was settled over with the bounded rechecks first
    # (issue #913), and still open is what failed the probe.
    assert len(waits) == EGRESS_SETTLE_ATTEMPTS


def test_probe_runner_exits_nonzero_when_the_stdin_check_mismatches(tmp_path):
    class ShortStdin(FakeSprites):
        def _answer(self, script, stdin):
            return ("12", 0) if "wc -c" in script else super()._answer(script, stdin)

    api = ShortStdin()
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "stdin round-trip: MISMATCH" in out.getvalue()
    assert "probe: FAILED" in out.getvalue()


def test_probe_runner_fails_when_one_runner_among_several_is_unusable(
    tmp_path, monkeypatch
):
    """One unusable runner among three fails the whole probe, and every
    runner's section is still printed (issue #928). The unusable runner
    is the first of the three by position, so a verdict that kept only
    the last runner's result -- `usable = _probe_outcome_usable(outcome)`
    without the `and usable` -- would exit 0 here."""
    names = iter(["cqa-rev-probe-a", "cqa-rev-probe-b", "cqa-rev-probe-c"])
    monkeypatch.setattr(cli, "runner_name", lambda clock: next(names))

    class FirstRunnerShortStdin(FakeSprites):
        current = threading.local()

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            self.current.name = name
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

        def _answer(self, script, stdin):
            if "wc -c" in script and self.current.name == "cqa-rev-probe-a":
                return "12", 0
            return super()._answer(script, stdin)

    api = FirstRunnerShortStdin()
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "3"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    text = out.getvalue()
    assert code == cli.EXIT_BOUNDARY, text
    assert text.count("== probe ") == 3
    assert text.count("stdin round-trip: MISMATCH") == 1
    assert text.count("stdin round-trip: ok:") == 2
    first, second = text.index("== probe 1 of 3"), text.index("== probe 2 of 3")
    assert first < text.index("stdin round-trip: MISMATCH") < second
    assert "probe: FAILED" in text
    assert api.live_names() == ()


def test_probe_runner_names_every_failed_sibling_on_stderr(tmp_path):
    """Issue #928: a concurrent probe where creates are refused raises one
    runner's error with a note naming the siblings. The CLI writes
    `str(exc)`, which leaves notes out, so a handler that dropped the
    notes would print only the one refusal and fail the count lines here."""
    lock = threading.Lock()
    created = []

    class OnlyFirstCreateLands(FakeSprites):
        def create(self, name):
            with lock:
                created.append(name)
                landed = len(created) == 1
            if not landed:
                raise RefusedError("Sprites HTTP 409: refused")
            super().create(name)

    api = OnlyFirstCreateLands()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "3"],
        env={}, out=out, err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code != cli.EXIT_OK
    text = err.getvalue()
    assert "2 of 3 concurrent probe runners failed" in text
    assert "1 passed" in text
    assert api.live_names() == ()


def test_probe_runner_exits_nonzero_when_the_upload_round_trip_fails(
    tmp_path, monkeypatch
):
    """A probe whose only failure is the upload round-trip exits
    `EXIT_BOUNDARY` (issue #909): the write answers success but the fake
    guest holds 60,000 bytes of each payload, so the upload check reports
    FAILED while the runner completes, the stdin check passes and egress
    stays closed. Without the `upload_check` line in
    `_probe_outcome_usable` this probe would exit 0."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)

    class TruncatingWrite(FakeSprites):
        def write_file(self, name, path, data, timeout_s=None):
            return super().write_file(name, path, data[:60_000])

    api = TruncatingWrite()
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--concurrency", "1"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    text = out.getvalue()
    assert code == cli.EXIT_BOUNDARY, text
    assert "upload round-trip: FAILED uploading 75200 bytes" in text
    assert "status: completed" in text
    assert "stdin round-trip: ok:" in text
    assert "outbound connection: OPEN" not in text
    assert "probe: FAILED" in text
    assert api.live_names() == ()


def test_probe_runner_exits_nonzero_when_the_runner_fails(tmp_path):
    tarball = tmp_path / "checkout.tar.gz"
    tarball.write_bytes(b"x")
    api = FakeSprites(fail_on={"create": BoundaryError("HTTP 500")})
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball)],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "status: failed" in out.getvalue()


# --- the setup-timing sequence -----------------------------------------------

_SETUP_SYNC_WAIT_S = 30.0

SETUP_SPEC_TEXT = (
    "# policy\n"
    "\n"
    "review_setup_commands: {python} -m pip install --no-user -r requirements.txt\n"
    "review_setup_files: requirements.txt\n"
)


def setup_spec_dir(tmp_path):
    (tmp_path / "REVIEW.md").write_text(SETUP_SPEC_TEXT)
    (tmp_path / "requirements.txt").write_text("pytest\n")
    return tmp_path / "REVIEW.md"


def test_probe_runner_setup_timing_times_the_declared_setup(tmp_path):
    """The setup-timing probe's default path -- one fresh runner -- runs
    the repo's declared setup through the same `run_session` path a
    review takes -- the spec parsed from the local checkout's REVIEW.md,
    the declared setup file uploaded into the setup directory, the
    command run detached under its hold -- and reports each command's
    wait, polls and exit beside the usual runner report, then destroys
    the runner."""
    review_md = setup_spec_dir(tmp_path)
    api = FakeSprites(rules=(ExecRule("pip install", "", 0),))
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md)],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK, out.getvalue()
    text = out.getvalue()
    assert "status: completed" in text
    assert "cleanup: destroyed (verified absent)" in text
    m = re.search(
        r"^setup command 1: exit 0, waited (\d+\.\d)s over \d+ polls$",
        text,
        re.MULTILINE,
    )
    assert m is not None, text
    assert float(m.group(1)) <= 120.0
    # The default is one runner: no section headers, one created Sprite.
    assert "== probe " not in text
    assert sum(1 for call in api.calls if call[0] == "create") == 1
    assert api.live_names() == ()


def test_the_probe_concurrency_default_depends_on_the_sequence():
    """The protocol probe keeps issue #913's three-in-flight default --
    its failures need several runners at once -- while setup-timing
    defaults to one: its failure modes all show on one runner, and each
    concurrent runner is a fresh Sprite spent. The upper bound is
    shared."""
    resolved = cli._probe_concurrency
    assert (
        resolved(cli.build_parser().parse_args(["probe-runner"]))
        == cli.PROBE_CONCURRENCY
    )
    assert (
        resolved(
            cli.build_parser().parse_args(
                ["probe-runner", "--sequence", "setup-timing"]
            )
        )
        == cli.PROBE_SETUP_TIMING_CONCURRENCY
    )
    assert (
        resolved(
            cli.build_parser().parse_args(
                ["probe-runner", "--sequence", "setup-timing", "--concurrency", "5"]
            )
        )
        == 5
    )


def test_probe_runner_setup_timing_runs_the_review_setup_path(tmp_path):
    """The probe's point is the real path: the runner the setup-timing
    sequence drives provisions deny-all, runs the setup phase with
    egress still allowed, then flips to deny-all and proves the flip --
    the same provision order a review's setup phase takes, because the
    probe calls `run_session` with a `SetupSpec` rather than execing the
    commands itself. A probe that shortcut the setup into a bare exec
    would miss a missing hold and a flip that raced."""
    review_md = setup_spec_dir(tmp_path)
    api = FakeSprites(rules=(ExecRule("pip install", "", 0), *DENY_EGRESS))
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--concurrency", "1"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK, out.getvalue()
    # The setup execs ran while egress was still allowed, and every exec
    # after the phase ran under the verified deny-all flip.
    denied = api.policy_deny_at_exec
    flip = denied.index(True)
    assert flip >= 1
    assert denied[:flip] == [False] * flip
    assert denied[flip:] == [True] * (len(denied) - flip)


def test_probe_runner_setup_timing_exits_3_when_a_frozen_setup_stalls(
    tmp_path, monkeypatch
):
    """The stall the probe exists to catch, pinned at the CLI: a Sprite
    whose background work advances only while something holds it awake,
    driven by a runner whose hold is never refreshed, waits out the
    detached budget and fails the run -- and the probe exits 3, destroys
    the runner, and says so in its report. The freeze model is #1008's;
    the setup the probe times is the setup the fix covers."""
    review_md = setup_spec_dir(tmp_path)
    clock = FakeClock()
    monkeypatch.setattr(cli, "SystemClock", lambda: clock)
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(10))
    monkeypatch.setattr("atlas_reviewer.runner.REFRESH_S", 10.0**9)
    api = FakeSprites(
        rules=DENY_EGRESS, freeze_when_idle=True, hold_ttl_execs=10, detached_polls=15
    )
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--deadline-seconds", "2000"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    text = out.getvalue()
    assert "status: failed" in text
    assert "never wrote its exit marker" in text
    assert "probe: FAILED" in text
    assert api.live_names() == ()


def test_probe_runner_setup_timing_exits_3_over_the_ceiling(tmp_path, monkeypatch):
    """A setup that completes but waits past the documented ceiling fails
    the probe too: the bound is the deploy gate's whole point, and a
    slow-but-finished install must not read as a pass."""
    review_md = setup_spec_dir(tmp_path)
    clock = FakeClock()
    monkeypatch.setattr(cli, "SystemClock", lambda: clock)
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda s: clock.advance(200))
    api = FakeSprites(
        rules=(ExecRule("pip install", "", 0), *DENY_EGRESS),
        detached_polls=1,
    )
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--deadline-seconds", "2000"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    text = out.getvalue()
    assert "status: completed" in text
    assert (
        re.search(
            r"^setup command 1: exit 0, waited 200\.0s over 1 poll"
            r" -- over the 120s ceiling$",
            text,
            re.MULTILINE,
        )
        is not None
    ), text
    assert "probe: FAILED" in text
    assert api.live_names() == ()


@pytest.mark.parametrize("recorded", [None, "12.0", True], ids=repr)
def test_probe_runner_setup_timing_exits_3_on_an_unmeasured_wait(
    tmp_path, monkeypatch, recorded
):
    """A setup-wait record whose `waited_s` is missing, not a number, or
    a bool is a failed measurement, like its neighbors `polls` and
    `exit_status`: the probe exits 3 instead of reading the wait as zero
    seconds, which would sit under any ceiling (the mutant that coerces
    such a wait to 0.0 passes the probe and fails here). The probe's own
    telemetry record says the same: the wait is counted unmeasured and
    carries no `waited_s`, never a zero."""
    from atlas_reviewer.telemetry import Telemetry

    review_md = setup_spec_dir(tmp_path)
    real = Telemetry.record

    def record(self, phase, step, fields=None, **kwargs):
        if fields is not None and "waited_s" in fields and "(detached)" in step:
            fields = {k: v for k, v in fields.items() if k != "waited_s"}
            if recorded is not None:
                fields["waited_s"] = recorded
        return real(self, phase, step, fields, **kwargs)

    monkeypatch.setattr(Telemetry, "record", record)
    api = FakeSprites(rules=(ExecRule("pip install", "", 0),))
    events = tmp_path / "e.jsonl"
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--events", str(events)],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    text = out.getvalue()
    assert "status: completed" in text
    assert "setup command 1: exit 0, wait not measured over " in text
    assert "probe: FAILED" in text
    assert api.live_names() == ()
    (timing,) = [
        record
        for record in map(json.loads, events.read_text().splitlines())
        if record["phase"] == "setup-timing"
    ]
    assert timing["waits_unmeasured"] == 1
    assert "waited_s" not in timing


def test_probe_runner_setup_timing_scrubs_the_setup_output(tmp_path):
    """A setup command that fails quoting a credential hands that text to
    the run's note, and the note reaches the report: it is scrubbed the
    same way every other probe report is, and the events file carries
    the same redaction."""
    review_md = setup_spec_dir(tmp_path)
    token = APP_ENV[cli.ENV_SPRITES_TOKEN]
    api = FakeSprites(rules=(ExecRule("pip install", f"installed {token}", 1),))
    events = tmp_path / "e.jsonl"
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--events", str(events)],
        env=APP_ENV, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "setup command 1 failed" in out.getvalue()
    for leaked in (out.getvalue(), events.read_text()):
        assert token not in leaked
        assert "[REDACTED:" in leaked


def test_probe_runner_setup_timing_runs_concurrent_runners(tmp_path):
    review_md = setup_spec_dir(tmp_path)
    api = FakeSprites(rules=(ExecRule("pip install", "", 0),))
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--concurrency", "2"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK, out.getvalue()
    text = out.getvalue()
    assert text.count("== probe ") == 2
    assert text.count("status: completed") == 2
    assert text.count("cleanup: destroyed (verified absent)") == 2
    assert len(re.findall(r"^setup command 1: exit 0", text, re.MULTILINE)) == 2
    assert api.live_names() == ()


def test_a_failed_concurrent_setup_timing_still_destroys_the_survivors(tmp_path):
    """The concurrent wrapper's nothing-leaks pin, mirroring the protocol
    probe's: a create one sibling was refused raises out of the CLI after
    every thread has joined, the Sprites the siblings created are still
    destroyed, and no per-runner section is written -- the failure leaves
    the report to the error line and the exit code."""
    review_md = setup_spec_dir(tmp_path)

    class SecondCreateRefused(FakeSprites):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.created: list[str] = []

        def create(self, name):
            self.created.append(name)
            if len(self.created) == 2:
                raise RefusedError("Sprites HTTP 409: sprite already exists")
            super().create(name)

    api = SecondCreateRefused(rules=(ExecRule("pip install", "", 0),))
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md),
         "--concurrency", "3"],
        env={}, out=out, err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "runner:" not in out.getvalue()
    assert api.live_names() == ()


def test_a_concurrent_setup_timing_returns_only_after_every_runner_joins(tmp_path):
    """The join-before-write pin, mirroring the protocol probe's crash
    pin: while one sibling is still blocked mid-run, the wrapper has
    neither returned nor raised -- a wrapper that joined only the first
    thread, or raised a sibling failure before joining the rest, is back
    with runners still live. Once the blocked siblings finish, the
    command names the crashed sibling's error and every Sprite is
    gone."""
    review_md = setup_spec_dir(tmp_path)

    class FirstCrashesRestStall(FakeSprites):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.created: list[str] = []
            self.release = threading.Event()
            self.crashed = threading.Event()

        def create(self, name):
            self.created.append(name)
            super().create(name)

        def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
            if name == self.created[0]:
                self.crashed.set()
                raise RuntimeError("crashed mid-setup")
            if name in self.created[1:]:
                self.release.wait(_SETUP_SYNC_WAIT_S)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = FirstCrashesRestStall(rules=(ExecRule("pip install", "", 0),))
    out, err = io.StringIO(), io.StringIO()
    result: list[object] = []

    def call():
        try:
            result.append(
                cli.main(
                    [
                        "--state-dir",
                        str(tmp_path),
                        "probe-runner",
                        "--sequence",
                        "setup-timing",
                        "--setup-review-md",
                        str(review_md),
                        "--concurrency",
                        "3",
                    ],
                    env={},
                    out=out,
                    err=err,
                    sprites_factory=lambda env: api,
                )
            )
        except BaseException as exc:  # noqa: BLE001 -- the pin asserts on it
            result.append(exc)

    worker = threading.Thread(target=call)
    worker.start()
    try:
        assert api.crashed.wait(_SETUP_SYNC_WAIT_S)
        # A sibling is still blocked mid-run. Whatever the wrapper does
        # with the crash it just recorded, it must not come back while
        # that runner is live: a short window is all the early-return
        # mutants need, and the correct wrapper cannot return here at
        # all -- it is still joining.
        gave_up = time.monotonic() + 0.2
        while time.monotonic() < gave_up and not result:
            time.sleep(0.01)
        assert not result, (
            f"the wrapper returned or raised while a sibling was still "
            f"running: {result}"
        )
    finally:
        api.release.set()
    worker.join(_SETUP_SYNC_WAIT_S)
    assert len(result) == 1
    outcome = result[0]
    assert outcome == cli.EXIT_CRASHED
    assert "RuntimeError: crashed mid-setup" in err.getvalue()
    assert "runner:" not in out.getvalue()
    assert api.live_names() == ()


def test_a_setup_timing_start_failure_joins_the_started_sibling(tmp_path, monkeypatch):
    """A `Thread.start()` that raises -- the machine out of threads, say
    -- used to leave the already-started sibling running past the
    wrapper's return: the review lock released and the telemetry sink
    closed under it. The wrapper joins whatever started before the start
    error propagates, so the started sibling is joined and destroyed
    verified, and the error still surfaces."""
    review_md = setup_spec_dir(tmp_path)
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
                self.release.wait(_SETUP_SYNC_WAIT_S)
            return super().exec(name, argv, stdin, timeout_s, first_byte_s)

    api = StartedSiblingStalls(rules=(ExecRule("pip install", "", 0),))
    out, err = io.StringIO(), io.StringIO()
    result: list[object] = []

    def call():
        try:
            result.append(
                cli.main(
                    [
                        "--state-dir",
                        str(tmp_path),
                        "probe-runner",
                        "--sequence",
                        "setup-timing",
                        "--setup-review-md",
                        str(review_md),
                        "--concurrency",
                        "3",
                    ],
                    env={},
                    out=out,
                    err=err,
                    sprites_factory=lambda env: api,
                )
            )
        except BaseException as exc:  # noqa: BLE001 -- the pin asserts on it
            result.append(exc)

    worker = threading.Thread(target=call)
    worker.start()
    try:
        assert api.midrun.wait(_SETUP_SYNC_WAIT_S)
        # The started sibling is still blocked mid-run. The wrapper must
        # not come back -- not with a result, not with the start error --
        # while that runner is live; it is joining it.
        gave_up = time.monotonic() + 0.2
        while time.monotonic() < gave_up and not result:
            time.sleep(0.01)
        assert not result, (
            f"the wrapper returned or raised while the started sibling was "
            f"still running: {result}"
        )
    finally:
        api.release.set()
    worker.join(_SETUP_SYNC_WAIT_S)
    assert len(result) == 1
    outcome = result[0]
    assert outcome == cli.EXIT_CRASHED
    assert "RuntimeError: can't start new thread" in err.getvalue()
    assert api.live_names() == ()


@pytest.mark.parametrize(
    "review_md_text, message",
    [
        ("# policy only\n", "declares no usable setup commands"),
        (
            "review_setup_commands: make deps\nreview_setup_files: absent.txt\n",
            "cannot read setup file absent.txt",
        ),
    ],
)
def test_probe_runner_setup_timing_needs_a_usable_spec(
    tmp_path, review_md_text, message
):
    review_md = tmp_path / "REVIEW.md"
    review_md.write_text(review_md_text)
    api = FakeSprites()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
         "setup-timing", "--setup-review-md", str(review_md)],
        env={}, out=out, err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert message in err.getvalue()
    assert api.live_names() == ()


def test_the_setup_timing_ceiling_must_be_positive_and_finite(tmp_path, capsys):
    with pytest.raises(SystemExit) as info:
        cli.main(
            ["--state-dir", str(tmp_path), "probe-runner", "--sequence",
             "setup-timing", "--setup-ceiling-seconds", "0"],
            env={}, out=io.StringIO(), err=io.StringIO(),
        )  # fmt: skip
    assert info.value.code == 2
    assert "positive number of seconds" in capsys.readouterr().err


def test_the_setup_timing_sequence_is_a_probe_sequence_choice():
    args = cli.build_parser().parse_args(["probe-runner", "--sequence", "setup-timing"])
    assert args.sequence == "setup-timing"
    assert args.setup_ceiling_seconds == cli.SETUP_TIMING_CEILING_S
    assert args.setup_review_md == "REVIEW.md"


def test_sweep_destroys_ledgered_runners(tmp_path):
    api = FakeSprites()
    api.create("cqa-rev-leftover")
    (tmp_path / "runners.ledger").write_text("cqa-rev-leftover\n")
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--force-live"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert "cqa-rev-leftover: destroyed (verified absent)" in out.getvalue()
    assert api.live_names() == ()


EVENT_RUNNER = event_runner_name(cli.load_event(Path(EVENT)))


def _offline_live_review(tmp_path, monkeypatch, api):
    monkeypatch.setattr(
        cli,
        "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT],
        env=APP_ENV, out=out, err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    return code, out.getvalue(), err.getvalue()


_STOP_DURING_REVIEW = """\
import json, os, signal
from pathlib import Path
from atlas_reviewer import cli
from atlas_reviewer.fakes import FakeSprites
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.source_archive import UnpackLimits
from atlas_reviewer.stops import install_interrupts

fixture = Path(os.environ["STOP_FIXTURE"])

class StopMidDelete(FakeSprites):
    def delete(self, name):
        os.kill(os.getpid(), signal.SIGTERM)
        super().delete(name)

api = StopMidDelete.from_script(
    json.loads((fixture / "runner-script.json").read_text())
)
cli.AppInstallationTokens = lambda *a, **k: type("T", (), {"secrets": lambda self: ()})()
cli.GitHubClient = lambda transport, tokens: FixtureGitHub(fixture)
install_interrupts()
raise SystemExit(cli.main(
    ["--state-dir", os.environ["STOP_STATE"], "review", "--event",
     str(fixture / "event.json"), "--out", os.environ["STOP_DRAFT"],
     "--events", os.environ["STOP_EVENTS"], "--depth", "triage"],
    env={
        "ATLAS_GITHUB_APP_ID": "5648875",
        "ATLAS_GITHUB_APP_PRIVATE_KEY": "not-a-real-key",
        "ATLAS_GITHUB_INSTALLATION_ID": "12345",
        "ATLAS_SPRITES_TOKEN": "org/1/sprites-secret",
    },
    sprites_factory=lambda env: api,
))
"""


def test_a_stop_during_the_final_delete_ends_the_review_before_later_work(
    tmp_path,
):
    """The delete finishes, then the stop ends the review. Conversation
    fetches, model calls, or a draft written after that signal are the
    over-deferral this catches."""
    draft = tmp_path / "draft.md"
    events_path = tmp_path / "events.jsonl"
    proc = subprocess.run(
        [sys.executable, "-c", _STOP_DURING_REVIEW],
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            "STOP_FIXTURE": str(FIXTURE),
            "STOP_STATE": str(tmp_path / "state"),
            "STOP_DRAFT": str(draft),
            "STOP_EVENTS": str(events_path),
        },
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    # An uncaught KeyboardInterrupt kills the process with SIGINT. A shell
    # reports that as 130; subprocess reports the signal as a negative code.
    assert proc.returncode == -signal.SIGINT, proc.stderr
    events = [json.loads(line) for line in events_path.read_text().splitlines()]
    assert any(e["phase"] == "destroy" and e["step"] == "outcome" for e in events)
    assert not any(e["phase"] == "conversation fetch" for e in events), events
    assert not any(e["phase"] == "model call" for e in events), events
    assert not draft.exists()


_STOP_THEN_ERROR = """\
import os, signal
from atlas_reviewer import cli
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.stops import held, install_interrupts

def boom(args, run):
    with held():
        os.kill(os.getpid(), signal.SIGTERM)
    if os.environ["STOP_ERROR"] == "boundary":
        raise BoundaryError("sprites down")
    raise OSError("disk")

cli._cmd_sweep = boom
install_interrupts()
raise SystemExit(cli.main(
    ["--state-dir", os.environ["STOP_STATE"], "sweep"],
    env={"ATLAS_SPRITES_TOKEN": "org/1/sprites-secret"},
    sprites_factory=lambda env: None,
))
"""


@pytest.mark.parametrize("kind", ["boundary", "oserror"])
def test_a_pending_stop_is_not_dropped_when_the_command_fails(tmp_path, kind):
    """A stop held before a mapped or unmapped error still ends the
    process. Returning the mapped code, or letting OSError propagate,
    would drop it."""
    proc = subprocess.run(
        [sys.executable, "-c", _STOP_THEN_ERROR],
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            "STOP_STATE": str(tmp_path / "state"),
            "STOP_ERROR": kind,
        },
        capture_output=True, text=True, timeout=30, check=False,
    )  # fmt: skip
    assert proc.returncode == -signal.SIGINT, proc.stderr
    if kind == "boundary":
        assert "atlas_reviewer: sprites down" in proc.stderr


def test_a_live_review_prints_its_event_runner_name_before_creating_it(
    tmp_path, monkeypatch
):
    """The printed name is the event's deterministic base, marked as only
    the start of the name; the Sprite the
    runner actually creates carries the per-attempt nonce that makes the
    name this review's own, and the pre-create existence check is the
    base's."""
    nonce = "aaaa"
    sprite_name = f"{EVENT_RUNNER}-{nonce}"
    monkeypatch.setattr("atlas_reviewer.runner._next_nonce", lambda: nonce)
    api = scripted_sprites({})
    code, _, err = _offline_live_review(tmp_path, monkeypatch, api)
    assert code == cli.EXIT_INCOMPLETE, err
    assert err.startswith(
        f"atlas_reviewer: runner Sprite for this review: {EVENT_RUNNER}-<random>\n"
    )
    assert api.calls.index(("exists", EVENT_RUNNER)) < api.calls.index(
        ("create", sprite_name)
    )
    assert api.live_names() == ()


def test_a_live_review_refuses_a_sprite_that_already_holds_its_name(
    tmp_path, monkeypatch
):
    api = scripted_sprites({})
    api.create(EVENT_RUNNER)
    code, out, err = _offline_live_review(tmp_path, monkeypatch, api)
    assert code == cli.EXIT_BOUNDARY
    assert f"a Sprite named {EVENT_RUNNER} already exists" in err
    assert f"sweep --runner {EVENT_RUNNER} --force-live" in err
    assert out == ""
    assert [c[0] for c in api.calls] == ["create", "exists"]
    assert api.live_names() == (EVENT_RUNNER,)


def test_a_live_review_that_loses_the_create_race_stops_and_deletes_nothing(
    tmp_path, monkeypatch
):
    """The one way another review can hold the name this one is about to
    create is the nonce collision -- both minted the same attempt nonce
    for the same commit. Create is the claim, so this review exits 3
    without touching the other review's Sprite."""
    nonce = "aaaa"
    sprite_name = f"{EVENT_RUNNER}-{nonce}"
    monkeypatch.setattr("atlas_reviewer.runner._next_nonce", lambda: nonce)
    api = scripted_sprites({})
    checked = api.exists

    def the_other_review_creates_it_next(name):
        found = checked(name)
        api.create(sprite_name)
        return found

    monkeypatch.setattr(api, "exists", the_other_review_creates_it_next)
    code, out, err = _offline_live_review(tmp_path, monkeypatch, api)
    assert code == cli.EXIT_BOUNDARY, err
    assert f"refused to create runner {sprite_name}" in err
    assert "delete" not in [c[0] for c in api.calls]
    assert api.live_names() == (sprite_name,)
    assert (tmp_path / "runners.ledger").read_text() == ""
    assert out == ""


def test_a_plain_sweep_cannot_delete_a_runner_another_review_created_after_a_lost_create(
    tmp_path, monkeypatch
):
    """This review's create times out and its cleanup cannot verify the
    delete, so its name stays in the ledger. A review of the same commit
    on another machine then mints the same nonce and creates that name. A
    plain sweep here must not delete the other review's Sprite."""
    nonce = "aaaa"
    sprite_name = f"{EVENT_RUNNER}-{nonce}"
    monkeypatch.setattr("atlas_reviewer.runner._next_nonce", lambda: nonce)
    api = scripted_sprites({})
    api.fail_on["delete"] = BoundaryError("Sprites HTTP 503 for DELETE")

    def create_times_out(name):
        api.calls.append(("create", name))
        raise StreamTimeoutError("create: no response within 30s")

    monkeypatch.setattr(api, "create", create_times_out)
    code, out, err = _offline_live_review(tmp_path, monkeypatch, api)
    assert code == cli.EXIT_INCOMPLETE, err
    assert "destroy was NOT verified" in out
    assert (tmp_path / "runners.ledger").read_text() == f"{sprite_name} sprites1\n"

    FakeSprites.create(api, sprite_name)
    err = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep"],
        env={}, out=io.StringIO(), err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "add --force-live" in err.getvalue()
    assert api.live_names() == (sprite_name,)


def test_a_plain_sweep_of_an_empty_ledger_needs_no_force_live(tmp_path):
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: FakeSprites(),
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert out.getvalue() == "0 runner(s) in the ledger\n"


def test_sweep_destroys_a_runner_named_on_the_command_line(tmp_path):
    api = FakeSprites()
    api.create("cqa-rev-left-on-another-machine")
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--runner", "cqa-rev-left-on-another-machine",
         "--force-live"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert "cqa-rev-left-on-another-machine: destroyed (verified absent)" in (
        out.getvalue()
    )
    assert api.live_names() == ()
    assert (tmp_path / "runners.ledger").read_text() == ""


def _sweep_event(tmp_path, api):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--event", EVENT, "--force-live"],
        env={}, out=out, err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    return code, out.getvalue(), err.getvalue()


def test_sweep_by_event_destroys_every_runner_a_live_review_of_it_made(tmp_path):
    """A live review's names go on past what the event gives (#1460). Those
    of another commit, another repository or another pull request stay."""
    event = cli.load_event(Path(EVENT))
    left = (
        f"{lens_runner_name(event, 'a-lens')}-0123456789",
        f"{EVENT_RUNNER}-base-0123456789",
        f"{EVENT_RUNNER}-0123456789",
    )
    others = (
        event_runner_name(replace(event, head_sha="f" * 40)) + "-0123456789",
        event_runner_name(replace(event, repo="other/repo")) + "-0123456789",
        event_runner_name(replace(event, pr_number=event.pr_number + 1)),
        f"{EVENT_RUNNER}0-0123456789",
    )
    api = FakeSprites()
    for name in (*left, *others):
        api.create(name)
    code, out, _ = _sweep_event(tmp_path, api)
    assert code == cli.EXIT_OK
    assert f"{EVENT_RUNNER}: 3 Sprite(s) of this event in the organization" in out
    for name in left:
        assert f"{name}: destroyed (verified absent)" in out
    assert sorted(api.live_names()) == sorted(others)


def test_sweep_by_event_says_when_the_organization_has_no_runner_of_it(tmp_path):
    code, out, _ = _sweep_event(tmp_path, FakeSprites())
    assert code == cli.EXIT_OK
    assert f"{EVENT_RUNNER}: 0 Sprite(s) of this event in the organization" in out
    assert "verified absent" not in out


@pytest.mark.parametrize(
    "failure",
    [RateLimitedError("Sprites HTTP 429"), BoundaryError("Sprites HTTP 503")],
    ids=["429", "503"],
)
def test_sweep_by_event_reads_the_list_again_after_a_brief_refusal(tmp_path, failure):
    class Busy(FakeSprites):
        refusals = 2

        def names(self, prefix):
            listed = super().names(prefix)
            if self.refusals:
                self.refusals -= 1
                raise failure
            return listed

    api = Busy()
    api.create(f"{EVENT_RUNNER}-0123456789")
    code, out, _ = _sweep_event(tmp_path, api)
    assert code == cli.EXIT_OK
    assert f"{EVENT_RUNNER}: 1 Sprite(s) of this event in the organization" in out
    assert [call[0] for call in api.calls].count("names") == 3
    assert api.live_names() == ()


def test_sweep_by_event_that_cannot_read_the_list_never_reports_absence(tmp_path):
    api = FakeSprites(fail_on={"names": BoundaryError("the Sprites list is not JSON")})
    api.create(f"{EVENT_RUNNER}-0123456789")
    code, out, err = _sweep_event(tmp_path, api)
    assert code == cli.EXIT_BOUNDARY
    assert "absent" not in out
    assert "cannot list the organization's Sprites" in err
    assert "sweep --runner NAME --force-live" in err
    assert api.live_names() == (f"{EVENT_RUNNER}-0123456789",)
    assert "delete" not in [call[0] for call in api.calls]


def test_sweep_derives_the_runner_name_from_an_event_file(tmp_path):
    api = FakeSprites()
    api.create(EVENT_RUNNER)
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--event", EVENT, "--force-live"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert f"{EVENT_RUNNER}: destroyed (verified absent)" in out.getvalue()
    assert api.live_names() == ()


@pytest.mark.parametrize(
    "named",
    [["--runner", "cqa-rev-maybe-live"], ["--event", EVENT]],
    ids=["runner", "event"],
)
def test_sweep_by_name_needs_force_live_because_no_lock_covers_it(tmp_path, named):
    api = FakeSprites()
    api.create("cqa-rev-maybe-live")
    api.create(EVENT_RUNNER)
    err = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", *named],
        env={}, out=io.StringIO(), err=err, sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "add --force-live" in err.getvalue()
    assert [c[0] for c in api.calls] == ["create", "create"]
    assert not (tmp_path / "runners.ledger").exists()


def test_sweep_says_when_a_named_runner_was_already_absent(tmp_path):
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--runner", "cqa-rev-mistyped", "--force-live"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: FakeSprites(),
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert "cqa-rev-mistyped: already absent, nothing deleted" in out.getvalue()


def test_sweep_exits_nonzero_when_it_cannot_verify_cleanup(tmp_path):
    api = FakeSprites(fail_on={"delete": BoundaryError("Sprites HTTP 500")})
    api.create("cqa-rev-stuck")
    (tmp_path / "runners.ledger").write_text("cqa-rev-stuck\n")
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--force-live"],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "cqa-rev-stuck: destroy NOT verified" in out.getvalue()
    assert (tmp_path / "runners.ledger").read_text() == "cqa-rev-stuck\n"


@pytest.mark.parametrize(
    "name", ["not-ours", "cqa-rev-UPPER", "cqa-rev-a\nb", "cqa-rev-"]
)
def test_sweep_refuses_a_runner_name_it_would_not_manage(tmp_path, name):
    api = FakeSprites()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--runner", name],
        env={}, out=io.StringIO(), err=(err := io.StringIO()),
        sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "--runner must be a cqa-rev-* name" in err.getvalue()
    assert not (tmp_path / "runners.ledger").exists()
    assert api.calls == []


def test_sweep_refuses_to_run_while_a_review_holds_the_lock(tmp_path):
    from atlas_reviewer.ledger import single_review_lock

    api = FakeSprites()
    api.create("cqa-rev-live-review")
    (tmp_path / "runners.ledger").write_text("cqa-rev-live-review\n")
    out, err = io.StringIO(), io.StringIO()
    with single_review_lock(tmp_path / "review.lock"):
        code = cli.main(
            ["--state-dir", str(tmp_path), "sweep", "--force-live"],
            env={}, out=out, err=err, sprites_factory=lambda env: api,
        )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert api.live_names() == ("cqa-rev-live-review",)
    assert "delete" not in [c[0] for c in api.calls]
    assert "another review holds" in err.getvalue()
    code = cli.main(
        ["--state-dir", str(tmp_path), "sweep", "--force-live"],
        env={}, out=io.StringIO(), err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert api.live_names() == ()


def test_boundary_errors_exit_nonzero(tmp_path, monkeypatch):
    class NoPull(FixtureGitHub):
        def get_pull(self, repo, number):
            raise NotFoundError("GitHub 404")

    monkeypatch.setattr(cli, "FixtureGitHub", NoPull)
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run"
    )
    assert code == cli.EXIT_BOUNDARY
    assert "GitHub 404" in err
    assert HEAD not in err


def test_a_required_read_refused_for_permission_fails_loudly(tmp_path, monkeypatch):
    """A 403 on a read the review cannot proceed without -- the PR, its
    diff or the head contents -- is the clear boundary failure, not a
    recorded gap; only optional context reads degrade."""

    class Refused(FixtureGitHub):
        def get_pull(self, repo, number):
            raise BoundaryError("GitHub HTTP 403 for /pulls/42")

    monkeypatch.setattr(cli, "FixtureGitHub", Refused)
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run"
    )
    assert code == cli.EXIT_BOUNDARY
    assert "GitHub HTTP 403" in err


# --- telemetry, call config and the review-sequence probe -------------------


def live_github(monkeypatch):
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )


def jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_live_review_writes_secret_free_jsonl_telemetry_by_default(
    tmp_path, monkeypatch
):
    live_github(monkeypatch)
    draft_path = tmp_path / "draft.md"
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT, "--out", str(draft_path)],
        env=APP_ENV, out=out, err=io.StringIO(), sprites_factory=scripted_sprites,
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE
    (events_file,) = (tmp_path / "telemetry").glob("review-*.jsonl")
    raw = events_file.read_text()
    for secret in (APP_ENV[cli.ENV_SPRITES_TOKEN], "not-a-real-key"):
        assert secret not in raw
    phases = [e["phase"] for e in jsonl(events_file)]
    for phase in ("evidence fetch", "create", "egress", "exec", "upload", "unpack",
                  "tool", "destroy", "verify", "model call"):  # fmt: skip
        assert phase in phases, phase
    assert f"telemetry: {len(phases)} event(s), {events_file}" in out.getvalue()
    assert "## Lifecycle telemetry" in draft_path.read_text()


def minting_github(monkeypatch, minted, github=FixtureGitHub):
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: (minted,)})(),
    )  # fmt: skip
    monkeypatch.setattr(cli, "GitHubClient", lambda transport, t: github(FIXTURE))


def test_review_telemetry_files_never_collide_and_a_lock_loser_writes_none(
    tmp_path, monkeypatch
):
    from atlas_reviewer.ledger import single_review_lock

    live_github(monkeypatch)
    monkeypatch.setattr(cli, "SystemClock", FakeClock)
    argv = ["--state-dir", str(tmp_path), "review", "--event", EVENT]
    kw = {"env": APP_ENV, "out": io.StringIO(), "sprites_factory": scripted_sprites}
    with single_review_lock(tmp_path / "review.lock"):
        err = io.StringIO()
        assert cli.main(argv, err=err, **kw) == cli.EXIT_USAGE
    assert "another review holds" in err.getvalue()
    assert not (tmp_path / "telemetry").exists()
    errs = [io.StringIO(), io.StringIO()]
    for e in errs:
        cli.main(argv, err=e, **kw)
    files = set((tmp_path / "telemetry").glob("review-*.jsonl"))
    assert len(files) == 2
    printed = {
        Path(line.rsplit(", ", 1)[1])
        for e in errs
        for line in e.getvalue().splitlines()
        if line.startswith("telemetry: ")
    }
    assert printed == files


# Minted values here are deliberately not token-shaped: only the credential
# registry, not a pattern, can catch them.
MINTED = "minted-installation-value-0123456789"


def test_minted_installation_tokens_are_scrubbed_from_stderr_and_telemetry(
    tmp_path, monkeypatch
):
    minted = MINTED

    class LeakyPull(FixtureGitHub):
        def get_pull(self, repo, number):
            raise NotFoundError(
                f"GitHub 404 for {minted} and {APP_ENV[cli.ENV_SPRITES_TOKEN]}"
            )

    minting_github(monkeypatch, minted, LeakyPull)
    events = tmp_path / "e.jsonl"
    err = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT, "--events", str(events)],
        env=APP_ENV, out=io.StringIO(), err=err, sprites_factory=scripted_sprites,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    assert "GitHub 404 for" in err.getvalue()
    for leaked in (err.getvalue(), events.read_text()):
        assert minted not in leaked
        assert APP_ENV[cli.ENV_SPRITES_TOKEN] not in leaked


def test_the_probe_report_scrubs_minted_tokens_and_environment_credentials(
    tmp_path, monkeypatch
):
    minted = MINTED
    leak = f"Python 3.13.7 {APP_ENV[cli.ENV_SPRITES_TOKEN]}"
    # A pyenv version directory may be named anything of this shape, and the
    # trusted-python line prints it unscrubbed until the report scrub.
    resolved = f"{PYTHON_TAG}:{PYENV_VERSIONS}/{minted}/bin/python3:3.13.7"

    class Leaky(FakeSprites):
        def _answer(self, script, stdin):
            if "timeout -k 2 15 python3" in script:
                return leak, 0
            if f'echo "{PYTHON_TAG}:' in script:
                return resolved, 0
            return super()._answer(script, stdin)

    minting_github(monkeypatch, minted)
    api = Leaky.from_script(json.loads((FIXTURE / "runner-script.json").read_text()))
    events = tmp_path / "e.jsonl"
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--event", EVENT, "--events", str(events)],
        env=APP_ENV, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    text = out.getvalue()
    assert "diagnostic bare python3 in the checkout: exit 0: Python 3.13.7 " in text
    assert "trusted python: /" in text and "(3.13.7)" in text
    for leaked in (text, events.read_text()):
        assert minted not in leaked
        assert APP_ENV[cli.ENV_SPRITES_TOKEN] not in leaked


def test_a_boundary_error_still_names_the_telemetry_file(tmp_path, monkeypatch):
    class NoPull(FixtureGitHub):
        def get_pull(self, repo, number):
            raise NotFoundError("GitHub 404")

    minting_github(monkeypatch, MINTED, NoPull)
    err = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT],
        env=APP_ENV, out=io.StringIO(), err=err, sprites_factory=scripted_sprites,
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY
    (events_file,) = (tmp_path / "telemetry").glob("review-*.jsonl")
    count = len(jsonl(events_file))
    assert count > 0
    assert f"telemetry: {count} event(s), {events_file}\n" in err.getvalue()


@pytest.mark.parametrize("fails", [False, True])
def test_the_printed_telemetry_path_is_scrubbed(tmp_path, fails):
    secret = "sprites-secret-value-0123456789"
    target = tmp_path / f"run-{secret}" / "events.jsonl"
    broken = ["--fixtures", str(tmp_path / "missing")] if fails else []
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--events", str(target), *broken,
        env={cli.ENV_SPRITES_TOKEN: secret},
    )  # fmt: skip
    assert code == (cli.EXIT_USAGE if fails else cli.EXIT_INCOMPLETE)
    assert "telemetry: " in err
    assert secret not in err


def test_an_error_before_telemetry_starts_names_no_telemetry_file(tmp_path):
    _, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--max-model-calls", "9",
    )  # fmt: skip
    assert "telemetry:" not in err


def test_an_events_file_another_run_holds_is_refused_and_reusable_after(tmp_path):
    target = tmp_path / "shared.jsonl"
    argv = ("review", "--event", EVENT, "--dry-run", "--events", str(target))
    with cli._claimed(target):
        code, out, err = run_cli("--state-dir", str(tmp_path / "a"), *argv)
    assert code == cli.EXIT_USAGE
    assert "is in use by another run" in err
    assert not target.exists()
    assert out == ""
    for state in ("b", "c"):
        code, _, _ = run_cli("--state-dir", str(tmp_path / state), *argv)
        assert code == cli.EXIT_INCOMPLETE
    assert jsonl(target)


def test_a_dry_run_writes_telemetry_only_when_asked(tmp_path):
    run_cli("--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run")
    assert not (tmp_path / "telemetry").exists()
    target = tmp_path / "events.jsonl"
    code, _, _ = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--events", str(target),
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE
    assert any(e["phase"] == "model call" for e in jsonl(target))


@pytest.mark.parametrize(
    "flags,message",
    [
        (("--max-model-calls", "4"), "model calls must be 1 to 3"),
        (("--max-model-calls", "0"), "model calls must be 1 to 3"),
        (("--diff-chars-per-call", "10"), "at least 1000"),
    ],
)
def test_the_call_cap_and_per_call_budget_flags_are_validated(tmp_path, flags, message):
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run", *flags
    )
    assert code == cli.EXIT_USAGE
    assert message in err


def test_the_provider_gets_the_configured_call_cap_and_preflight_is_timed(
    tmp_path, monkeypatch
):
    live_github(monkeypatch)
    limits_seen = []

    def factory(key, limits):
        limits_seen.append(limits)
        return StubOpenRouter(key)

    events = tmp_path / "e.jsonl"
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT, "--provider", "openrouter",
         "--allow-live-inference", "--max-model-calls", "2", "--events", str(events)],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=io.StringIO(),
        err=io.StringIO(), sprites_factory=scripted_sprites, openrouter_factory=factory,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert limits_seen[0].max_calls == 2
    first = jsonl(events)[0]
    assert (first["phase"], first["step"], first["status"]) == (
        "model preflight", "key status", "ok",
    )  # fmt: skip


def test_a_preflight_refusal_is_labelled(tmp_path):
    err = io.StringIO()
    cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=io.StringIO(), err=err,
        openrouter_factory=lambda key, limits: StubOpenRouter(key, refuse=True),
    )  # fmt: skip
    assert "model preflight / key status failed after" in err.getvalue()


def test_probe_runner_review_sequence_runs_the_real_exec_order_on_a_tarball(tmp_path):
    tarball = tmp_path / "checkout.tar.gz"
    tarball.write_bytes(FixtureGitHub(FIXTURE).get_tarball("o/r", HEAD, 2**30))
    api = FakeSprites.from_script(
        {"exec": [{"match": "tar -xzf", "stdout": "", "exit_code": 0},
                  {"match": "echo posix-sh", "stdout": "posix-sh", "exit_code": 0},
                  {"match": "find .", "stdout": "3", "exit_code": 0}]}
    )  # fmt: skip
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball)],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    text = out.getvalue()
    assert "status: completed" in text
    assert "cleanup: destroyed (verified absent)" in text
    assert f"source tarball: {tarball.stat().st_size} bytes" in text
    assert "tool source-file-count (posix-sh): exit 0; output: '3'" in text
    assert (
        "trusted python: /.sprite/languages/python/pyenv/versions/3.13.7/bin/python3 "
        "(3.13.7)" in text
    )
    assert "diagnostic bare python3 in the checkout: exit " in text
    assert "[expected: expected-may-hang: exit 124 after 15s" in text
    assert "## Lifecycle telemetry" in text
    scripts = [c[2] for c in api.calls if c[0] == "exec"]
    steps = [
        "for b in", "atlas-python:", "readlink -f", "ls -1", "sha256sum",
        "atlas-hold-socket", "atlas-task-hold", "tar -xzf",
        "atlas-detach-poll", "atlas-task-hold", "rm -f",
        "echo posix-sh", "find .", "-I --version", "PYENV_VERSION=3.13.7",
        "timeout -k 2 15 python3 --version",
    ]  # fmt: skip
    assert [step in s for step, s in zip(steps, scripts, strict=True)] == [True] * 16
    writes = [c for c in api.calls if c[0] == "write_file"]
    assert len(writes) == 1 and ".tar.gz" in writes[0][2]
    sprite_env = [a[0] == "/bin/sh" for a in api.argv_seen]
    assert sprite_env == [False] * 14 + [True] * 2
    (events_file,) = (tmp_path / "telemetry").glob("probe-review-*.jsonl")
    steps = [(e["phase"], e["step"]) for e in jsonl(events_file)]
    assert ("upload", f"{tarball.stat().st_size}-byte tarball") in steps
    assert ("unpack", "tar -xzf") in steps
    assert "model call" not in {p for p, _ in steps}
    assert api.live_names() == ()


def test_probe_runner_redacts_its_report(tmp_path):
    tarball = tmp_path / "checkout.tar.gz"
    tarball.write_bytes(FixtureGitHub(FIXTURE).get_tarball("o/r", HEAD, 2**30))
    credential = "sprites-token-value-0123456789"
    leak = f"3 {credential} AKIAIOSFODNN7EXAMPLE"
    api = FakeSprites.from_script(
        {"exec": [{"match": "tar -xzf", "stdout": "", "exit_code": 0},
                  {"match": "echo posix-sh", "stdout": "posix-sh", "exit_code": 0},
                  {"match": "find .", "stdout": leak, "exit_code": 0}]}
    )  # fmt: skip
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball)],
        env={cli.ENV_SPRITES_TOKEN: credential}, out=out, err=io.StringIO(),
        sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    text = out.getvalue()
    assert "tool source-file-count (posix-sh): exit 0" in text
    assert credential not in text
    assert "AKIAIOSFODNN7EXAMPLE" not in text


def test_probe_runner_review_sequence_can_fetch_the_tarball_and_run_review_tools(
    tmp_path, monkeypatch
):
    live_github(monkeypatch)
    api = scripted_sprites({})
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--event", EVENT, "--tools", "review", "--events", str(tmp_path / "e.jsonl")],
        env=APP_ENV, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert "tool python-compileall (Python 3.13.5): exit 0" in out.getvalue()
    assert jsonl(tmp_path / "e.jsonl")[0]["phase"] == "source fetch"


@pytest.mark.parametrize(
    "extra,message",
    [
        ((), "needs --tarball FILE or --event FILE"),
        (("--tarball", "/nonexistent/x.tgz"), "cannot read tarball"),
    ],
)
def test_probe_runner_review_sequence_needs_a_readable_source(tmp_path, extra, message):
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "probe-runner", "--sequence", "review", *extra
    )
    assert code == cli.EXIT_USAGE
    assert message in err


def test_probe_runner_review_sequence_refuses_an_oversized_tarball(
    tmp_path, monkeypatch
):
    tarball = tmp_path / "big.tgz"
    tarball.write_bytes(b"\0" * (1024 * 1024 + 1))
    api = FakeSprites()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball)],
        env={"ATLAS_MAX_ARCHIVE_BYTES": str(1024 * 1024)}, out=io.StringIO(),
        err=(err := io.StringIO()),
        sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert f"over {1024 * 1024}" in err.getvalue()
    assert api.calls == []


def test_probe_runner_review_sequence_refuses_an_unreadable_cap(tmp_path):
    """A mistyped cap is a refusal at the boundary with the variable
    named, not a silently narrowed or unbounded one."""
    tarball = tmp_path / "big.tgz"
    tarball.write_bytes(b"0123456789")
    api = FakeSprites()
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball)],
        env={"ATLAS_MAX_ARCHIVE_BYTES": "huge"}, out=io.StringIO(),
        err=(err := io.StringIO()),
        sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "ATLAS_MAX_ARCHIVE_BYTES" in err.getvalue()
    assert "must be an integer" in err.getvalue()
    assert api.calls == []


def test_probe_runner_review_sequence_reports_a_missing_tool(tmp_path):
    tarball = tmp_path / "checkout.tar.gz"
    tarball.write_bytes(SOURCE_TARBALL)
    api = FakeSprites.from_script(
        {"installed": [], "exec": [{"match": "tar -xzf", "stdout": "", "exit_code": 0}]}
    )
    out = io.StringIO()
    cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball)],
        env={}, out=out, err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert "tool source-file-count: not run -- `sh` not found" in out.getvalue()


def test_the_first_frame_window_flag_reaches_every_exec(tmp_path):
    tarball = tmp_path / "checkout.tar.gz"
    tarball.write_bytes(FixtureGitHub(FIXTURE).get_tarball("o/r", HEAD, 2**30))
    api = FakeSprites.from_script(
        {"exec": [{"match": "tar -xzf", "stdout": "", "exit_code": 0},
                  {"match": "echo posix-sh", "stdout": "posix-sh", "exit_code": 0},
                  {"match": "find .", "stdout": "3", "exit_code": 0}]}
    )  # fmt: skip
    code = cli.main(
        ["--state-dir", str(tmp_path), "probe-runner", "--sequence", "review",
         "--tarball", str(tarball), "--first-frame-seconds", "7"],
        env={}, out=io.StringIO(), err=io.StringIO(), sprites_factory=lambda env: api,
    )  # fmt: skip
    assert code == cli.EXIT_OK
    # No exec in the review sequence carries stdin any more -- the
    # tarball rides one fs/write request -- so every exec's window is
    # the flag itself; the hold machinery's execs (the socket probe and
    # each detached exec's create and delete) are given the smaller of
    # the flag and their own 15-second budget, and 7 is the smaller.
    assert api.first_bytes_seen == [7.0] * 16


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
@pytest.mark.parametrize(
    "command,flag",
    [
        (("review", "--event", EVENT, "--dry-run"), "--first-frame-seconds"),
        (("review", "--event", EVENT, "--dry-run"), "--deadline-seconds"),
        (("probe-runner",), "--first-frame-seconds"),
        (("probe-runner",), "--deadline-seconds"),
    ],
)
def test_runner_timings_must_be_positive_and_finite(
    tmp_path, value, command, flag, capsys
):
    with pytest.raises(SystemExit) as info:
        cli.main(
            ["--state-dir", str(tmp_path), *command, flag, value],
            env={}, out=io.StringIO(), err=io.StringIO(),
        )  # fmt: skip
    assert info.value.code == 2
    assert "positive number of seconds" in capsys.readouterr().err


def test_review_config_refuses_a_non_positive_first_frame_window():
    from atlas_reviewer.controller import ReviewConfig

    with pytest.raises(ValueError, match="first-frame"):
        ReviewConfig(first_frame_s=0)


def test_a_github_list_cannot_be_named_as_expected_evidence(tmp_path):
    code, _, err = run_cli(
        "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run",
        "--expect", "listing:(all check runs)",
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "--expect must be KIND:NAME" in err
    assert "'listing'" not in err.split("KIND in", 1)[1]


def openrouter_review(tmp_path, monkeypatch, reply, *extra):
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", *extra],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=out, err=io.StringIO(),
        sprites_factory=scripted_sprites,
        openrouter_factory=lambda key, limits: StubOpenRouter(key, reply=reply),
    )  # fmt: skip
    return code, out.getvalue()


def test_a_complete_approving_review_exits_ok_and_reports_its_event(
    tmp_path, monkeypatch
):
    draft_path = tmp_path / "draft.md"
    code, out = openrouter_review(
        tmp_path, monkeypatch, "Fine.\n\nReview event: APPROVE",
        "--out", str(draft_path),
    )  # fmt: skip
    assert code == cli.EXIT_OK
    assert "review event: APPROVE; coverage_complete=true; unreviewed_files=0" in out
    first = draft_path.read_text().split("\n", 1)[0]
    assert '"review_event": "APPROVE"' in first
    assert '"coverage_complete": true' in first


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ("APPROVE", cli.EXIT_OK),
        ("COMMENT", cli.EXIT_OK),
        ("REQUEST_CHANGES", cli.EXIT_CHANGES_REQUESTED),
    ],
)
def test_a_complete_review_exits_by_its_event(tmp_path, monkeypatch, event, expected):
    code, out = openrouter_review(
        tmp_path, monkeypatch, f"Notes.\n\nReview event: {event}",
        "--out", str(tmp_path / "draft.md"),
    )  # fmt: skip
    assert code == expected
    assert f"review event: {event}; coverage_complete=true" in out


def test_requested_changes_with_incomplete_coverage_exit_incomplete():
    from atlas_reviewer.verdict import FileCoverage, ReviewEvent, decide

    incomplete = FileCoverage(
        2, unknown="the diff names 1 file(s) but GitHub reports 2"
    )
    verdict = decide(ReviewEvent.REQUEST_CHANGES, incomplete)
    assert cli.review_exit(verdict) == cli.EXIT_INCOMPLETE
    assert cli.review_exit(decide(ReviewEvent.REQUEST_CHANGES, FileCoverage(1))) == (
        cli.EXIT_CHANGES_REQUESTED
    )


def test_a_held_review_lock_exits_with_the_usage_code(tmp_path):
    from atlas_reviewer.ledger import single_review_lock

    with single_review_lock(tmp_path / "review.lock"):
        code, out, err = run_cli(
            "--state-dir", str(tmp_path), "review", "--event", EVENT, "--dry-run"
        )
    assert code == cli.EXIT_USAGE == 2
    assert "another review holds" in err
    assert out == ""


def test_the_exit_codes_are_the_documented_numbers():
    assert (
        cli.EXIT_OK, cli.EXIT_USAGE, cli.EXIT_BOUNDARY, cli.EXIT_INCOMPLETE,
        cli.EXIT_CHANGES_REQUESTED,
    ) == (0, 2, 3, 4, 5)  # fmt: skip


def _stopped_no_byok_review(tmp_path, monkeypatch, usage, *, first=None):
    """A two-part diff. The first response is the one under test; a second
    reply is queued and must not be sent. `first` replaces the completion
    built from `usage`."""
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake, completion, key_status, reply

    body = "+line\n" * 400
    wide = (
        "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1,400 @@\n"
        + body
        + "diff --git a/b.py b/b.py\n--- a/b.py\n+++ b/b.py\n@@ -1 +1,400 @@\n"
        + body
    )

    class WideDiff(FixtureGitHub):
        def get_pull_diff(self, repo, number):
            self.calls.append(("get_pull_diff", repo, str(number)))
            return wide

    held = {}

    def factory(key, limits):
        opening = (
            first
            if first is not None
            else reply(completion("Reviewed.\n\nReview event: APPROVE", usage=usage))
        )
        # The queued reply is an explicit non-BYOK completion, so a refusal
        # that is swallowed becomes a second model call and a written draft.
        continued = {
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "cost": "0.01",
            "is_byok": False,
        }
        fake = OpenRouterFake(
            opening,
            reply(completion("Reviewed.\n\nReview event: APPROVE", usage=continued)),
            key=reply(key_status(include_byok_in_limit=False)),
        )
        held["provider"] = OpenRouterProvider(fake, key, limits=limits)
        held["fake"] = fake
        return held["provider"]

    monkeypatch.setattr(
        cli,
        "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )
    monkeypatch.setattr(cli, "GitHubClient", lambda transport, t: WideDiff(FIXTURE))
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "openrouter",
            "--allow-live-inference",
            "--depth",
            "triage",
            "--max-model-calls",
            "2",
            "--diff-chars-per-call",
            "1000",
        ],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=out,
        err=err,
        sprites_factory=scripted_sprites,
        openrouter_factory=factory,
    )
    return code, out.getvalue(), err.getvalue(), held


def test_a_byok_response_in_no_byok_mode_stops_the_review(tmp_path, monkeypatch):
    """The first response is BYOK, so the review exits 3 and the second
    model call is never sent. A swallowed error would send it and exit 4.
    The reported upstream charge is still counted."""
    from decimal import Decimal

    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": True,
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    code, out, err, held = _stopped_no_byok_review(tmp_path, monkeypatch, usage)
    assert code == cli.EXIT_BOUNDARY == 3
    assert out == ""
    assert "does not count BYOK spend" in err
    assert "usage.is_byok is true" in err
    assert len(held["fake"].chat_requests()) == 1
    assert held["provider"].budget.committed_usd() == Decimal("1.31")


def test_an_unparseable_response_in_no_byok_mode_stops_the_review(
    tmp_path, monkeypatch
):
    """An HTTP 200 that cannot be parsed does not say the call was non-BYOK.
    The review exits 3 after that one request. A plain boundary error would
    continue to the next part."""
    from .test_openrouter import reply

    code, out, err, held = _stopped_no_byok_review(
        tmp_path, monkeypatch, None, first=reply(b"<html>")
    )
    assert code == cli.EXIT_BOUNDARY == 3
    assert out == ""
    assert "could not be parsed, so is_byok could not be checked" in err
    assert len(held["fake"].chat_requests()) == 1
    assert held["provider"].budget.calls[0].actual_usd is None


def test_a_missing_is_byok_field_stops_the_review(tmp_path, monkeypatch):
    """Fail closed: a response that does not say whether it was BYOK is not
    a review. The upstream charge is unknown, so the reservation stands."""
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "cost": "0.05"}
    code, out, err, held = _stopped_no_byok_review(tmp_path, monkeypatch, usage)
    assert code == cli.EXIT_BOUNDARY == 3
    assert out == ""
    assert "no is_byok field" in err
    assert len(held["fake"].chat_requests()) == 1
    assert held["provider"].budget.calls[0].actual_usd is None


def test_a_read_token_replaces_the_app_private_key(tmp_path):
    from argparse import Namespace

    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.providers import OfflineProvider
    from atlas_reviewer.telemetry import Telemetry

    event = PrEvent("brandondees/code-quality-atlas", 7, "a" * 40)
    env = {
        cli.ENV_INSTALLATION_TOKEN: "ghs_readonly_token_value",
        cli.ENV_SPRITES_TOKEN: "sprite-token-value",
    }
    wiring = cli._live_wiring(
        Namespace(
            include_issues=False,
            state_dir=tmp_path,
            sprites_factory=lambda _env: FakeSprites(),
        ),
        env,
        event,
        OfflineProvider(),
        Telemetry(SystemClock()),
        "cqa-rev-pr7-aaaaaaaaaaaa-deadbeef",
        cli._Credentials(env),
    )
    assert wiring.deps.github is not None
    scrubbed = wiring.deps.redactor("ghs_readonly_token_value").text
    assert "ghs_readonly_token_value" not in scrubbed


def test_the_agentic_command_builds_its_github_client_from_the_read_token(
    tmp_path, monkeypatch
):
    """The service child holds no App credentials, only the parent-minted
    read-only installation token; the agentic command must build its
    GitHub client from that token the way the one-shot path already does,
    instead of demanding App credentials the child must never hold. The
    first live agentic run died exactly there."""
    token = "ghs_readonly_token_value"
    seen = {}

    def github(transport, tokens):
        seen["tokens"], seen["transport"] = tokens, transport
        raise BoundaryError("stop before the first GitHub read")

    monkeypatch.setattr(cli, "GitHubClient", github)

    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth",
         "triage", "--pool-size", "1", "--max-calls", "8", "--max-turns",
         "2", "--reservation-usd", "5.00"],
        env={cli.ENV_INSTALLATION_TOKEN: token, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=out, err=err,
        sprites_factory=lambda _env: FakeSprites(),
        openrouter_factory=lambda key, limits: OpenRouterProvider(
            OpenRouterFake(), key, limits=limits
        ),
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY, err.getvalue()
    assert "stop before the first GitHub read" in err.getvalue()
    assert cli.ENV_APP_ID not in err.getvalue()
    # A review's reads are retried (issue #1392).
    assert isinstance(seen["transport"], cli.RetryingTransport)
    assert isinstance(seen["tokens"], cli._FixedToken)
    assert seen["tokens"].token() == token


def test_the_agentic_command_without_any_github_credential_names_the_missing_one(
    tmp_path,
):
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth",
         "triage", "--pool-size", "1", "--max-calls", "8", "--max-turns",
         "2", "--reservation-usd", "5.00"],
        env={cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=out, err=err,
        sprites_factory=lambda _env: FakeSprites(),
        openrouter_factory=lambda key, limits: OpenRouterProvider(
            OpenRouterFake(), key, limits=limits
        ),
    )  # fmt: skip
    assert code == cli.EXIT_USAGE, err.getvalue()
    assert cli.ENV_APP_ID in err.getvalue()


@pytest.mark.parametrize("path", ["agentic", "one-shot"])
def test_include_issues_under_a_fixed_token_wires_and_does_not_refuse(
    path, monkeypatch, tmp_path
):
    """The fixed token's grant is whatever the parent minted -- under the
    service that now includes issues read -- and an optional read it
    cannot serve is refused by GitHub and degrades to a recorded gap,
    never an up-front refusal here. Pinned on both live wirings."""
    token = "ghs_readonly_token_value"
    seen = {}

    class Client:
        def __init__(self, _transport, tokens):
            seen["tokens"] = tokens

    monkeypatch.setattr(cli, "GitHubClient", Client)
    monkeypatch.setattr(
        cli, "AppInstallationTokens", lambda *a, **k: pytest.fail("minted")
    )

    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.providers import OfflineProvider
    from atlas_reviewer.telemetry import Telemetry

    if path == "agentic":
        env = {cli.ENV_INSTALLATION_TOKEN: token}
        cli._live_github(
            argparse.Namespace(include_issues=True),
            env,
            cli.load_event(Path(EVENT)),
            cli._Credentials(env),
        )
    else:
        env = {
            cli.ENV_INSTALLATION_TOKEN: token,
            cli.ENV_SPRITES_TOKEN: "sprite-token-value",
        }
        cli._live_wiring(
            argparse.Namespace(
                include_issues=True,
                state_dir=tmp_path,
                sprites_factory=lambda _env: FakeSprites(),
            ),
            env,
            cli.load_event(Path(EVENT)),
            OfflineProvider(),
            Telemetry(SystemClock()),
            "cqa-rev-pr7-aaaaaaaaaaaa-deadbeef",
            cli._Credentials(env),
        )
    assert isinstance(seen["tokens"], cli._FixedToken)
    assert seen["tokens"].token() == token


def test_the_fixed_token_wins_even_when_app_credentials_are_also_set(
    tmp_path, monkeypatch
):
    """Precedence, not absence: the fixed token wins even when App
    credentials are present too, so the mutant that mints whenever the
    App id is set cannot survive."""
    token = "ghs_readonly_token_value"
    seen = {}

    def github(_transport, tokens):
        seen["tokens"] = tokens
        raise BoundaryError("stop before the first GitHub read")

    monkeypatch.setattr(cli, "GitHubClient", github)
    monkeypatch.setattr(
        cli, "AppInstallationTokens", lambda *a, **k: pytest.fail("minted")
    )

    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth",
         "triage", "--pool-size", "1", "--max-calls", "8", "--max-turns",
         "2", "--reservation-usd", "5.00"],
        env={
            cli.ENV_INSTALLATION_TOKEN: token,
            cli.ENV_APP_ID: "5648875",
            cli.ENV_APP_KEY: "not-a-real-key",
            cli.ENV_INSTALLATION_ID: "12345",
            cli.ENV_OPENROUTER_KEY: "sk-or-v1-x",
        },
        out=out, err=err,
        sprites_factory=lambda _env: FakeSprites(),
        openrouter_factory=lambda key, limits: OpenRouterProvider(
            OpenRouterFake(), key, limits=limits
        ),
    )  # fmt: skip
    assert code == cli.EXIT_BOUNDARY, err.getvalue()
    assert "stop before the first GitHub read" in err.getvalue()
    assert "minted" not in err.getvalue()
    assert isinstance(seen["tokens"], cli._FixedToken)
    assert seen["tokens"].token() == token


def test_the_sequence_probe_fetches_the_tarball_with_the_read_token(monkeypatch):
    """--sequence review's tarball fetch takes the parent-minted token
    like the other live paths, not App credentials."""
    token = "ghs_readonly_token_value"
    seen = {}

    class Client:
        def __init__(self, _transport, tokens):
            seen["tokens"] = tokens

        def get_tarball(self, _repo, _sha, _max_bytes):
            return b"tar-bytes"

    monkeypatch.setattr(cli, "GitHubClient", Client)

    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.telemetry import Telemetry

    env = {cli.ENV_INSTALLATION_TOKEN: token}
    credentials = cli._Credentials(env)
    tarball = cli._probe_source(
        argparse.Namespace(tarball="", event=EVENT),
        env,
        Telemetry(SystemClock()),
        credentials,
    )
    assert tarball == b"tar-bytes"
    assert isinstance(seen["tokens"], cli._FixedToken)
    assert seen["tokens"].token() == token
    assert token not in credentials.scrub(f"sent {token} onward")


@pytest.mark.parametrize("path", ["agentic", "sequence"])
def test_the_live_github_paths_without_the_token_or_app_credentials_refuse(
    path, monkeypatch
):
    """With neither the fixed token nor App credentials set, the existing
    clear usage error still fires, and no minting is attempted."""
    monkeypatch.setattr(
        cli, "AppInstallationTokens", lambda *a, **k: pytest.fail("minted")
    )

    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.telemetry import Telemetry

    credentials = cli._Credentials({})

    def call():
        if path == "agentic":
            cli._live_github(
                argparse.Namespace(include_issues=False),
                {},
                cli.load_event(Path(EVENT)),
                credentials,
            )
        else:
            cli._probe_source(
                argparse.Namespace(tarball="", event=EVENT),
                {},
                Telemetry(SystemClock()),
                credentials,
            )

    with pytest.raises(cli.UsageError) as raised:
        call()
    assert cli.ENV_APP_ID in str(raised.value)


def test_a_review_whose_model_call_failed_exits_incomplete_and_never_approves(
    tmp_path, monkeypatch
):
    code, out = openrouter_review(
        tmp_path, monkeypatch, BoundaryError("HTTP 503 after retries")
    )
    assert code == cli.EXIT_INCOMPLETE
    first = out.split("\n", 1)[0]
    assert '"review_event": "COMMENT"' in first
    assert '"coverage_complete": false' in first
    assert "> **REVIEW INCOMPLETE -- not approvable.**" in out


def test_agentic_review_help_says_the_command_applies_its_limits(capsys):
    with pytest.raises(SystemExit) as raised:
        cli.main(["agentic-review", "--help"], env={})
    assert raised.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "This command applies it." in text
    assert "ATLAS_POOL_SIZE" in text
    assert "ATLAS_KEY_CEILING_USD" in text


def test_agentic_review_refuses_a_pool_outside_one_to_sixteen(tmp_path):
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "agentic-review",
        "--dry-run",
        "--event",
        EVENT,
        "--pool-size",
        "0",
    )
    assert code == cli.EXIT_USAGE
    assert "pool_size" in err


def test_agentic_review_dry_run_writes_one_draft_without_credentials(tmp_path):
    """The shipped fixture's lens script replays a canned reviewer: the
    lenses run for real through the offline runner, and the draft is one
    complete review. The whole environment is empty — no credentials."""
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path),
            "agentic-review",
            "--dry-run",
            "--event",
            EVENT,
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--out",
            str(tmp_path / "draft.md"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    assert err.getvalue() == ""
    status = json.loads(
        (tmp_path / "draft.md")
        .read_text(encoding="utf-8")
        .splitlines()[0]
        .removeprefix("<!-- atlas-review-status: ")
        .removesuffix("-->")
    )
    assert status["coverage_complete"] is True
    assert status["verified_findings"] == 1
    assert status["lenses"] == {
        "clean": 4,
        "failed": 0,
        "not_run": 0,
        "partial": 0,
    }


def _agentic_dry_run(tmp_path):
    return run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", EVENT, "--depth", "review", "--pool-size", "1",
        "--lens-script", str(FIXTURE / "scenarios" / "approve.json"),
    )  # fmt: skip


def test_agentic_review_puts_the_picker_fallback_note_in_the_draft(tmp_path):
    """The offline picker's reply is not a lens list, so selection falls
    back to the critical tier. The draft says so."""
    code, out, err = _agentic_dry_run(tmp_path)
    assert code == cli.EXIT_OK, err
    assert "## Lens selection" in out
    assert "the lens picker gave no usable lens list" in out


def test_a_derivation_refusal_is_a_usage_error_before_the_picker(tmp_path):
    """Round-1 review of #717, m-3: the derivation's refusals are
    planned-count independent and are validated before the picker runs,
    so a misconfiguration is a clean usage exit, not a traceback after a
    billed picker call."""
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", EVENT, "--depth", "review",
        env={"ATLAS_MAX_TURNS": "80"},
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "per_lens_calls" in err
    assert out == ""


def test_agentic_review_lists_a_picked_name_with_no_body_as_not_run(
    tmp_path, monkeypatch
):
    class Picks:
        name = "picks"

        def complete(self, prompt):
            return '{"lenses": ["made-up-lens", "reviewing-test-quality"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_dry_run(tmp_path)
    assert code == cli.EXIT_INCOMPLETE, err
    selection = out.split("## Lens selection", 1)[1].split("## Findings", 1)[0]
    assert '- NOT RUN: `"made-up-lens"` (no body.md in the bundle)' in selection
    assert "## Lenses NOT RUN" not in out
    assert "ranked 2 lens name(s), 1 with a body" in out
    assert "review event: COMMENT; coverage_complete=false" in err
    assert "not_run=1" in err


TEN_REAL_LENSES = (
    "checking-restraint",
    "reviewing-test-quality",
    "reviewing-naming-and-readability",
    "hunting-silent-failures",
    "reviewing-module-design",
    "reviewing-api-contract-safety",
    "checking-idioms-and-consistency",
    "reviewing-observability-and-operability",
    "reviewing-performance-and-efficiency",
    "reviewing-interoperability",
)


def _status(draft: str) -> dict:
    return json.loads(
        draft.splitlines()[0]
        .removeprefix("<!-- atlas-review-status: ")
        .removesuffix("-->")
    )


def test_a_dry_run_shows_the_full_plan_for_more_than_eight_picks(tmp_path, monkeypatch):
    """#711's headline criterion, end to end: a picker that names more
    than 8 lenses is not cut. The dry run's plan runs every named lens
    beside the critical tier -- nothing is dropped by count -- and the
    draft and the status line show the full plan."""
    seen = []

    class Picks:
        name = "picks"

        def complete(self, prompt):
            seen.append(prompt)
            return json.dumps({"lenses": list(TEN_REAL_LENSES)})

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_dry_run(tmp_path)
    assert code == cli.EXIT_OK, err
    assert "ranked 10 lens name(s), 10 with a body" in out
    assert "- NOT RUN:" not in out
    # The fixture's body closes an issue, so the linked-issue check rides
    # along beside the critical tier and the ten picks.
    assert _status(out)["lenses"]["clean"] == 5 + len(TEN_REAL_LENSES) + 1
    assert "checking-linked-issue-requirements" in out
    # The picker was asked to follow the guideline uncapped (D69): the
    # instructions it received name no fixed cap and carry the
    # auto-includes.
    assert "There is no fixed cap on how many lenses you name." in seen[0].system
    assert "its auto-includes include" in seen[0].system


def test_a_dry_run_honors_the_reviewed_repos_lens_preference(tmp_path, monkeypatch):
    """D69 end to end: the merge-base REVIEW.md's lens lines override the
    guideline -- an excluded ranked pick is dropped and recorded, an
    included lens the picker never named runs anyway -- and the draft
    records the override."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_lens_include: reviewing-test-quality\n"
        "review_lens_exclude: checking-restraint  # loud on every PR\n",
        encoding="utf-8",
    )
    seen = []

    class Picks:
        name = "picks"

        def complete(self, prompt):
            seen.append(prompt)
            return '{"lenses": ["checking-restraint"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert (
        "The reviewed repo's merge-base REVIEW.md overrides the guideline "
        "(include: reviewing-test-quality; exclude: checking-restraint): "
        "dropped from the picks: checking-restraint; "
        "added: reviewing-test-quality." in out
    )
    assert (
        _status(out)["lenses"]["clean"] == 7  # with the linked-issue check
    )  # + the auto-included first-read lens (D1314)
    # The picker was told the override, so it does not fight it.
    assert (
        "The reviewed repo's merge-base REVIEW.md overrides the guideline: "
        "run reviewing-test-quality; do not run checking-restraint." in seen[0].system
    )


def test_a_dry_run_records_an_unusable_lens_preference_line(tmp_path, monkeypatch):
    """A REVIEW.md lens line that is present but unusable fails open to
    the guideline and the draft says so, the way the ceiling's unusable
    line is recorded (D68)."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_lens_exclude: Not A Lens Name\n",
        encoding="utf-8",
    )

    class Picks:
        name = "picks"

        def complete(self, prompt):
            return '{"lenses": ["checking-restraint"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert (
        "carries a review_lens_include: or review_lens_exclude: line that is "
        "not a comma-separated list of lens names; it is ignored and the "
        "picker's guideline stands" in out
    )
    # The guideline stood: the ranked pick ran.
    assert _status(out)["lenses"]["clean"] == 7  # with the linked-issue check


def test_a_dry_run_names_an_unsupported_config_key_without_its_value(
    tmp_path, monkeypatch
):
    """S1: a `REVIEW.md` key the schema does not carry is a named
    fail-open note in the draft -- the key named, the condition and the
    default that stands, never the raw rejected value."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_round_cap: <untrusted-data>REJECTEDVALUE123</untrusted-data>\n",
        encoding="utf-8",
    )

    class Picks:
        name = "picks"

        def complete(self, prompt):
            return '{"lenses": ["checking-restraint"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert "review_round_cap:" in out
    assert "does not support" in out
    assert "REJECTEDVALUE123" not in out
    assert "untrusted-data" not in out
    # The review ran clean: the unsupported key failed open.
    assert _status(out)["lenses"]["clean"] == 7  # with the linked-issue check


def test_a_dry_run_clamps_a_repo_ceiling_to_the_operator_max(tmp_path):
    """S9 end to end: a merge-base `review_ceiling_usd:` above the
    operator's max per review runs the review under the max, and the
    draft names the clamp the way D68's ceiling note names the ceiling.
    The clamp rides the operator variable the child allowlist carries."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_ceiling_usd: 50\n",
        encoding="utf-8",
    )
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={"ATLAS_REPO_CEILING_MAX_USD": "25"},
    )
    assert code == cli.EXIT_OK, err
    assert "clamped" in out
    assert "$25.00" in out
    assert "ATLAS_REPO_CEILING_MAX_USD" in out
    # The repo's raised value is named too -- a schema-validated number.
    assert "$50.00" in out


def test_a_dry_run_clamps_a_repo_wall_to_the_operators_longest_wall(tmp_path):
    """D1165 end to end: a merge-base `review_wall_seconds:` above the
    operator's longest wall runs under the longest wall, and the draft
    names the clamp beside the ceiling's note."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_wall_seconds: 999999\n",
        encoding="utf-8",
    )
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert "review wall of 999999 s was clamped" in out
    assert "ATLAS_REVIEW_WALL_MAX_S" in out


def test_a_dry_run_applies_the_installations_defaults_where_the_repo_set_none(
    tmp_path,
):
    """D1169 end to end: the installation's wall and ceiling defaults
    reach the review through its environment, are clamped like a repo's
    own values, and the draft names the installation as their source."""
    fixtures = _fixture_copy(tmp_path)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={
            "ATLAS_INSTALLATION_REVIEW_WALL_S": "999999",
            "ATLAS_INSTALLATION_REVIEW_CEILING_USD": "40",
        },
    )
    assert code == cli.EXIT_OK, err
    assert (
        "the installation's settings-page default review wall of 999999 s "
        "was clamped" in out
    )
    assert "the installation's settings-page default ceiling $40.00 was clamped" in out


def test_a_repos_own_wall_wins_over_the_installations_default(tmp_path):
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_wall_seconds: 888888\n",
        encoding="utf-8",
    )
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={"ATLAS_INSTALLATION_REVIEW_WALL_S": "999999"},
    )
    assert code == cli.EXIT_OK, err
    assert "REVIEW.md review wall of 888888 s was clamped" in out
    assert "settings-page default" not in out


def test_an_agentic_review_refuses_an_unusable_installation_default(tmp_path):
    fixtures = _fixture_copy(tmp_path)
    code, _out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={"ATLAS_INSTALLATION_REVIEW_WALL_S": "soon"},
    )
    assert code == cli.EXIT_USAGE, err
    assert "ATLAS_INSTALLATION_REVIEW_WALL_S" in err


def test_a_dry_run_names_the_model_tier_a_sensitive_path_asked_for(tmp_path):
    """D1172 end to end: a merge-base `review_strong_paths:` pattern that
    a changed path matches asks for the strong tier, and the draft says
    which model served it, or that the operator set none."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_strong_paths: *\n", encoding="utf-8"
    )
    script = ("--lens-script", str(FIXTURE / "scenarios" / "approve.json"))
    code, out, err = _agentic_on(
        tmp_path, fixtures, *script, env={"ATLAS_MODEL_STRONG": "vendor/large-1"}
    )
    assert code == cli.EXIT_OK, err
    assert "the review ran on the strong model tier, vendor/large-1" in out
    assert "review_strong_paths:" in out
    code, out, err = _agentic_on(tmp_path, fixtures, *script)
    assert code == cli.EXIT_OK, err
    assert "the operator has set no model for it (ATLAS_MODEL_STRONG)" in out


def test_a_dry_run_without_tier_lines_names_no_tier(tmp_path):
    fixtures = _fixture_copy(tmp_path)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={"ATLAS_MODEL_STRONG": "vendor/large-1"},
    )
    assert code == cli.EXIT_OK, err
    assert "model tier" not in out


def test_an_unusable_tier_model_is_a_usage_error_when_a_tier_is_asked_for(tmp_path):
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_model_tier: strong\n", encoding="utf-8"
    )
    code, _out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={"ATLAS_MODEL_STRONG": "large"},
    )
    assert code == cli.EXIT_USAGE, err
    assert "ATLAS_MODEL_STRONG" in err


def test_the_tier_switches_the_live_providers_model_and_nothing_else():
    """The tier moves the route's model; the providers and the data
    policy are read as the review's own flags and environment set them."""
    import argparse

    from atlas_reviewer.repo_config import (
        CeilingRead,
        LensPreferencesRead,
        ModelTierRead,
        RepoConfig,
    )

    routes = []

    class _Provider:
        """The standard model costs $1/$2 a token unit, the tier's $3/$4."""

        def __init__(self, unreadable=False):
            self.unreadable = unreadable

        def configure(self, route):
            routes.append(route)

        @property
        def route(self):
            import types

            return routes[-1] if routes else types.SimpleNamespace(providers=("p",))

        def load_terms(self):
            import types

            if self.unreadable:
                raise cli.BoundaryError("no endpoint list")
            switched = bool(routes)
            return (
                types.SimpleNamespace(
                    input_rate=Decimal(3 if switched else 1),
                    completion_rate=Decimal(4 if switched else 2),
                ),
                None,
            )

    args = argparse.Namespace(
        model=None,
        provider="openrouter",
        providers="amazon-bedrock",
        allow_safety_retention=False,
        no_require_zdr=False,
    )
    config = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(tier="strong"),
    )
    env = {"ATLAS_MODEL_STRONG": "vendor/large-1", "ATLAS_MODEL": "vendor/base-1"}
    tier, scale = cli._model_tier(args, env, config, ("a.py",), _Provider())
    assert tier.model == "vendor/large-1"
    assert [route.model_id for route in routes] == ["vendor/large-1"]
    assert routes[0].providers == ("amazon-bedrock",)
    assert routes[0].require_zdr is True
    # D1177: the dollar factor is the higher of the two price ratios,
    # 3/1 over 4/2, and with no operator wall factor the wall stands.
    assert (scale.tier, scale.usd, scale.wall) == ("strong", Decimal("3.00"), 1.0)
    assert "multiplied by 3.00, the strong model's price" in tier.note
    assert "review wall" not in tier.note
    # No tier asked for: the provider is left as the review configured it.
    plain = RepoConfig(CeilingRead(None, ""), LensPreferencesRead(None, ""))
    _, unscaled = cli._model_tier(args, env, plain, ("a.py",), _Provider())
    assert len(routes) == 1
    assert (unscaled.usd, unscaled.wall) == (Decimal(1), 1.0)
    # Prices that cannot be read leave the dollars unscaled and say so;
    # the operator's wall factor still applies.
    walled = {**env, "ATLAS_MODEL_STRONG_WALL_FACTOR": "1.5"}
    tier, scale = cli._model_tier(args, walled, config, ("a.py",), _Provider(True))
    assert (scale.usd, scale.wall) == (Decimal(1), 1.5)
    assert "could not be compared" in tier.note
    assert "multiplied by 1.5 (ATLAS_MODEL_STRONG_WALL_FACTOR)" in tier.note


def _mode_args():
    import argparse

    return argparse.Namespace(
        model=None,
        provider="openrouter",
        providers=None,
        allow_safety_retention=False,
        no_require_zdr=False,
    )


def test_a_deep_review_mode_switches_to_the_strong_model_and_names_the_mode():
    """D1303 end to end through `_model_tier`: the operator's cap read from
    the environment lets the repo's `review_mode: deep` reach the strong
    model, and the mode's note leads the tier note."""
    from atlas_reviewer.repo_config import (
        CeilingRead,
        LensPreferencesRead,
        ModelTierRead,
        RepoConfig,
    )

    config = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(mode="deep"),
    )
    env = {
        "ATLAS_MODEL_STRONG": "vendor/large-1",
        "ATLAS_MODEL": "vendor/base-1",
        "ATLAS_REVIEW_MODE_MAX": "deep",
    }
    tier, _ = cli._model_tier(_mode_args(), env, config, ("a.py",), None)
    assert tier.tier == "strong" and tier.model == "vendor/large-1"
    assert tier.note.startswith("the review ran in deep mode (")
    # A risk assessment alone deepens a repo that asked for nothing.
    plain = RepoConfig(CeilingRead(None, ""), LensPreferencesRead(None, ""))

    class _Risk:
        level = "critical"

    tier, _ = cli._model_tier(_mode_args(), env, plain, ("a.py",), None, risk=_Risk())
    assert tier.model == "vendor/large-1"
    assert "rated the change critical" in tier.note


def test_a_mode_raised_strong_tier_falls_back_to_standard_when_unserved():
    """D1304: the mode alone raised the tier and its endpoints cannot be
    read, so the review runs on the standard route and says so. A repo that
    asked for strong itself keeps the stricter behavior."""
    import types

    from atlas_reviewer.repo_config import (
        CeilingRead,
        LensPreferencesRead,
        ModelTierRead,
        RepoConfig,
    )

    routes = []
    original = types.SimpleNamespace(providers=("std",))

    class _Provider:
        @property
        def route(self):
            return routes[-1] if routes else original

        def configure(self, route):
            routes.append(route)

        def load_terms(self):
            if routes and routes[-1] is not original:
                raise cli.BoundaryError("no eligible endpoint")
            return types.SimpleNamespace(
                input_rate=Decimal(1), completion_rate=Decimal(2)
            ), None

    env = {
        "ATLAS_MODEL_STRONG": "vendor/large-1",
        "ATLAS_REVIEW_MODE_MAX": "deep",
    }
    deep = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(mode="deep"),
    )
    tier, scale = cli._model_tier(_mode_args(), env, deep, ("a.py",), _Provider())
    assert tier.tier == "standard" and tier.model is None
    assert "ran on the standard model" in tier.note
    assert routes[-1] is original and scale.usd == Decimal(1)
    # D1308: the fallback still ran in the deep mode, so the sibling search
    # that mode turns on is not lost with the strong model.
    assert tier.mode == "deep"
    limits, _ = cli._sibling_search(*_sibling_inputs(sibling=None, mode="")[:2], tier)
    assert limits.lens_framing == "routine-sibling-findings"
    # A repo that asked for strong itself is not silently downgraded.
    routes.clear()
    asked = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(tier="strong", mode="deep"),
    )
    tier, _ = cli._model_tier(_mode_args(), env, asked, ("a.py",), _Provider())
    assert tier.tier == "strong" and tier.model == "vendor/large-1"


def test_the_default_operator_cap_holds_a_deep_mode_back_and_says_so():
    from atlas_reviewer.repo_config import (
        CeilingRead,
        LensPreferencesRead,
        ModelTierRead,
        RepoConfig,
    )

    config = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(mode="deep"),
    )
    env = {"ATLAS_MODEL_STRONG": "vendor/large-1"}
    tier, _ = cli._model_tier(_mode_args(), env, config, ("a.py",), None)
    assert tier.tier == "standard" and tier.model is None
    assert "ATLAS_REVIEW_MODE_MAX caps reviews at quick" in tier.note
    # An installation cap below a generous operator cap holds it too.
    tier, _ = cli._model_tier(
        _mode_args(),
        {**env, "ATLAS_REVIEW_MODE_MAX": "deep"},
        config,
        ("a.py",),
        None,
        mode_cap="quick",
    )
    assert tier.model is None and "installation's review-mode cap" in tier.note
    # A mistyped operator value is a usage error, not a traceback.
    with pytest.raises(cli.UsageError, match="ATLAS_REVIEW_MODE_MAX"):
        cli._model_tier(
            _mode_args(), {"ATLAS_REVIEW_MODE_MAX": "turbo"}, config, ("a.py",), None
        )


def test_a_dry_run_applies_the_installations_tier_floor(tmp_path):
    """D1173 end to end: the floor reaches the review through its
    environment and raises a repo that set no tier of its own."""
    fixtures = _fixture_copy(tmp_path)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={
            "ATLAS_INSTALLATION_MODEL_TIER_FLOOR": "strong",
            "ATLAS_MODEL_STRONG": "vendor/large-1",
        },
    )
    assert code == cli.EXIT_OK, err
    assert "the review ran on the strong model tier, vendor/large-1" in out
    assert "installation's settings-page tier floor is strong" in out


def test_an_agentic_review_refuses_an_unusable_operator_max(tmp_path):
    """The operator's own setting is validated where the limits are: an
    unusable `ATLAS_REPO_CEILING_MAX_USD` is a clean usage error before
    anything runs, not a mid-review failure."""
    fixtures = _fixture_copy(tmp_path)
    code, _out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
        env={"ATLAS_REPO_CEILING_MAX_USD": "abc"},
    )
    assert code == cli.EXIT_USAGE, err
    assert "ATLAS_REPO_CEILING_MAX_USD" in err


def test_a_dry_run_states_the_shape_facts_the_picker_is_given(tmp_path, monkeypatch):
    """Round-1 F4, end to end: the controller computes the guideline's
    auto-include shapes from the changed paths it already holds, states
    them in the picker's instructions, and records them in the draft's
    selection note -- the request stays auditable even when the model
    leaves a shape out."""
    fixtures = _fixture_copy(tmp_path, changed_files=3)
    diff = (fixtures / "pull.diff").read_text(encoding="utf-8")
    diff += (
        "diff --git a/docs/open-questions.md b/docs/open-questions.md\n"
        "new file mode 100644\n"
        "index 0000000..3b18e512dba79e2c8b3b0b8e6c9f1a2d3e4f5a6b\n"
        "--- /dev/null\n"
        "+++ b/docs/open-questions.md\n"
        "@@ -0,0 +1 @@\n"
        "+Decision: the sample fixture now touches the decisions log.\n"
    )
    (fixtures / "pull.diff").write_text(diff, encoding="utf-8")
    seen = []

    class Picks:
        name = "picks"

        def complete(self, prompt):
            seen.append(prompt)
            return '{"lenses": ["reviewing-decision-lifecycle"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert "a decision record or the decisions log is touched" in seen[0].system
    assert "reviewing-decision-lifecycle" in seen[0].system
    assert "The controller's shape facts from the changed paths:" in out


def test_the_shape_facts_read_every_changed_path_at_the_cli_call_site(
    tmp_path, monkeypatch
):
    """The r2 Minor's pin at the CLI call site: the shape facts are
    computed from EVERY changed path, not the picker prompt's 500-path
    slice -- a decision record past the cap (here the 501st) must still
    reach the picker's instructions, because that is the record the
    enforcement exists to catch. Restoring the call site's slice fails
    this test (verified)."""
    fixtures = _fixture_copy(tmp_path, changed_files=3)
    diff = (fixtures / "pull.diff").read_text(encoding="utf-8")
    diff += "".join(
        f"diff --git a/src/module_{i}.py b/src/module_{i}.py\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        f"+++ b/src/module_{i}.py\n"
        "@@ -0,0 +1 @@\n"
        f"+value = {i}\n"
        for i in range(500)
    )
    diff += (
        "diff --git a/docs/open-questions.md b/docs/open-questions.md\n"
        "new file mode 100644\n"
        "index 0000000..3b18e512dba79e2c8b3b0b8e6c9f1a2d3e4f5a6b\n"
        "--- /dev/null\n"
        "+++ b/docs/open-questions.md\n"
        "@@ -0,0 +1 @@\n"
        "+Decision: the decisions log gains an entry past the picker's cap.\n"
    )
    (fixtures / "pull.diff").write_text(diff, encoding="utf-8")
    seen = []

    class Picks:
        name = "picks"

        def complete(self, prompt):
            seen.append(prompt)
            return '{"lenses": ["reviewing-decision-lifecycle"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert "a decision record or the decisions log is touched" in seen[0].system
    assert "docs/open-questions.md" in seen[0].system


@pytest.mark.parametrize("raw", ["Infinity", "inf", "NaN", "sNaN", "0", "-3", "abc"])
def test_a_key_ceiling_must_be_a_finite_positive_dollar_amount(raw):
    from atlas_reviewer.cli import UsageError, _key_ceiling

    args = argparse.Namespace(key_ceiling_usd=raw)
    with pytest.raises(UsageError, match="positive number of dollars"):
        _key_ceiling(args, {})
    assert _key_ceiling(argparse.Namespace(key_ceiling_usd="12.5"), {}) == Decimal(
        "12.5"
    )


def test_an_unset_key_ceiling_is_no_ceiling():
    """D1106: the ceiling is opt-in. Unset -- no flag, no env -- there is
    none, and the key's own credit limit is not checked. Fails on
    revert, where unset meant the $5.00 default."""
    from atlas_reviewer.cli import _key_ceiling

    assert _key_ceiling(argparse.Namespace(key_ceiling_usd=None), {}) is None


def _fixture_copy(tmp_path, **pull_changes):
    fixtures = tmp_path / "fixtures"
    shutil.copytree(FIXTURE, fixtures)
    pull = json.loads((fixtures / "pull.json").read_text())
    pull.update(pull_changes)
    (fixtures / "pull.json").write_text(json.dumps(pull))
    return fixtures


def _agentic_on(tmp_path, fixtures, *extra, env=None):
    return run_cli(
        "--state-dir", str(tmp_path / "state"), "agentic-review", "--dry-run",
        "--event", EVENT, "--fixtures", str(fixtures), "--pool-size", "1", *extra,
        env=env,
    )  # fmt: skip


def test_agentic_review_refuses_a_pr_whose_head_is_not_the_event_sha(tmp_path):
    fixtures = _fixture_copy(tmp_path, head={"sha": "0" * 40, "ref": "moved"})
    code, out, err = _agentic_on(tmp_path, fixtures, "--depth", "triage")
    assert code == EXIT_HEAD_MOVED
    assert "the PR head is no longer the event SHA" in err
    assert out == ""


def test_agentic_review_refuses_a_head_that_moved_while_the_diff_was_fetched(
    tmp_path, monkeypatch
):
    reads = []
    real = FixtureGitHub.get_pull

    def moving(self, repo, number):
        pull = dict(real(self, repo, number))
        reads.append(pull)
        if len(reads) > 1:
            pull["head"] = {"sha": "0" * 40, "ref": "moved"}
        return pull

    monkeypatch.setattr(FixtureGitHub, "get_pull", moving)
    code, out, err = _agentic_dry_run(tmp_path)
    assert code == EXIT_HEAD_MOVED
    assert "the PR head moved while the diff was fetched" in err
    assert out == ""


@pytest.mark.parametrize(
    ("limits", "exit_code"),
    [
        ({"max_archive_bytes": 10}, EXIT_SOURCE_TOO_LARGE),
        ({"max_bytes": 10}, EXIT_SOURCE_REFUSED),
        ({"max_members": 1}, EXIT_SOURCE_REFUSED),
    ],
)
def test_a_refused_source_tree_says_which_limit_by_its_exit(
    tmp_path, monkeypatch, limits, exit_code
):
    """#1382: the service read "bytes" in the message as the upload cap."""
    monkeypatch.setattr(cli, "source_limits", lambda env: UnpackLimits(**limits))
    code, out, err = _agentic_on(tmp_path, FIXTURE, "--depth", "triage")
    assert code == exit_code
    assert "source tree refused" in err
    assert out == ""


def test_agentic_review_redacts_the_pr_title_before_the_picker(tmp_path, monkeypatch):
    token = fake_token("ghp_")
    fixtures = _fixture_copy(tmp_path, title=f"Rotate {token}")
    seen = []

    class Picks:
        name = "picks"

        def complete(self, prompt):
            seen.append(prompt.user)
            return '{"lenses": ["reviewing-test-quality"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    _agentic_on(tmp_path, fixtures, "--depth", "review")
    assert len(seen) == 1
    assert "Rotate" in seen[0]
    assert token not in seen[0]


def test_a_live_review_keeps_its_ledger_in_the_state_directory(tmp_path, monkeypatch):
    """Pinned against the dry run's per-run ledger: a live review's
    attestation ledger is still `<state dir>/attestation.ledger`."""
    from atlas_reviewer.attestation import AttemptLedger
    from atlas_reviewer.openrouter import OpenRouterProvider

    paths = []

    class SpyLedger(AttemptLedger):
        def __init__(self, path, clock):
            paths.append(path)
            super().__init__(path, clock)

    class Live(OpenRouterProvider):
        def preflight(self):
            return None

        def complete(self, prompt):
            return '{"lenses": ["reviewing-test-quality"]}'

    monkeypatch.setattr(cli, "AttemptLedger", SpyLedger)
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth", "review",
         "--pool-size", "1", "--max-calls", "2", "--max-turns", "2",
         "--reservation-usd", "0.50"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=out, err=err,
        sprites_factory=scripted_sprites,
        openrouter_factory=lambda key, limits: Live(object(), key, limits=limits),
    )  # fmt: skip
    assert paths, err.getvalue()
    assert paths == [tmp_path / "attestation.ledger"]


def test_a_live_agentic_review_gets_past_provider_selection(tmp_path, monkeypatch):
    """A live run builds its provider from the agentic limits, not the
    one-shot `--max-model-calls` it does not have, and the picker's call
    counts in the review's model calls."""
    from atlas_reviewer.budget import ReviewBudget
    from atlas_reviewer.openrouter import OpenRouterProvider

    made = []

    class Live(OpenRouterProvider):
        def preflight(self):
            return None

        def complete(self, prompt):
            record = self.budget.reserve(Decimal("0.05"))
            ReviewBudget.settle(record, "ok", Decimal("0.02"))
            return '{"lenses": ["reviewing-test-quality"]}'

    def factory(key, limits):
        made.append(limits)
        return Live(object(), key, limits=limits)

    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth", "review",
         "--pool-size", "1", "--max-calls", "2", "--max-turns", "2",
         "--reservation-usd", "0.50"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"}, out=out, err=err,
        sprites_factory=lambda env: cli._scripted_runner(FIXTURE / "runner-script.json"),
        openrouter_factory=factory,
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    assert made == [CallLimits(max_calls=2, budget_usd=Decimal("0.50"))]
    assert "Model calls: 1; settled: $0.02; held at reservation: $0." in out.getvalue()
    assert "sk-or-v1-x" not in out.getvalue()


def test_agentic_review_takes_the_model_and_provider_flags(tmp_path, monkeypatch):
    from atlas_reviewer.openrouter import OpenRouterProvider

    alt = "deepseek/deepseek-v4.1-flash"
    made = []

    class Live(OpenRouterProvider):
        def preflight(self):
            return None

        def complete(self, prompt):
            return '{"lenses": ["reviewing-test-quality"]}'

    def factory(key, limits):
        made.append(Live(object(), key, limits=limits))
        return made[-1]

    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth", "review",
         "--pool-size", "1", "--max-calls", "2", "--max-turns", "2",
         "--reservation-usd", "0.50", "--model", alt, "--providers", "deepinfra/fp8"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x", "ATLAS_MODEL": "x/y"},
        out=out, err=err,
        sprites_factory=lambda env: cli._scripted_runner(FIXTURE / "runner-script.json"),
        openrouter_factory=factory,
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    assert [(p.model_id, p._providers) for p in made] == [(alt, ("deepinfra/fp8",))]


def test_a_live_agentic_review_renders_the_prompt_cache_section(tmp_path, monkeypatch):
    """The live path's wiring (issue #695, review round 1 M3): each lens
    run's `OpenRouterLensModel` is collected and its prompt-cache sessions
    reach the rendered draft. The OpenRouter transport, GitHub and Sprites
    are fakes; the bridge, the ledger and the draft are the real code."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider
    from atlas_reviewer.tool_model import OpenRouterLensModel

    from .test_openrouter import MODEL_ID, OpenRouterFake, reply

    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )

    def usage(prompt):
        return {
            "prompt_tokens": prompt,
            "completion_tokens": 5,
            "cost": 0.01,
            "is_byok": False,
            "prompt_tokens_details": {
                "cached_tokens": 0,
                "cache_write_tokens": prompt,
            },
        }

    def tool_turn(prompt):
        return reply(
            {
                "model": MODEL_ID,
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "diff_file",
                                        "arguments": json.dumps(
                                            {"path": "calc.py", "offset": 0}
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": usage(prompt),
            }
        )

    # Four critical-tier lenses, two turns each at `--max-turns 2`, and
    # `--max-calls 8` stops the continuation rounds at the same count.
    fake = OpenRouterFake(*[tool_turn(2000 + n) for n in range(16)])
    made: list[OpenRouterLensModel] = []

    def factory(key, limits):
        return OpenRouterProvider(fake, key, limits=limits)

    def sprites(env):
        return LocalSprites()

    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))

        original = cli.model_for_lens

        def model_for(provider, limits):
            adapter = original(provider, limits)
            made.append(adapter)
            return adapter

        monkeypatch.setattr(cli, "model_for_lens", model_for)
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            ["--state-dir", str(state), "agentic-review", "--event", EVENT,
             "--provider", "openrouter", "--allow-live-inference", "--depth",
             "triage", "--pool-size", "1", "--max-calls", "8", "--max-turns",
             "2", "--reservation-usd", "5.00"],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out, err=err, sprites_factory=sprites,
            openrouter_factory=factory,
        )  # fmt: skip
    # Two turns per lens stop every attempt at the turn cap, so the
    # review cannot approve and exits incomplete.
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    draft = out.getvalue()
    assert "## Prompt cache" in draft, err.getvalue()
    # One session per critical-tier lens run, labeled by the lens the
    # system prompt's body marker names, and every turn counted: two
    # turns per session, the second short of the first's prompt, so one
    # miss each.
    assert '"tracing-correctness-and-invariants"' in draft
    assert '"sweeping-for-security"' in draft
    assert (
        "total: 8 turn(s), 4 cache miss(es), 16028 cache-write token(s) "
        "against 8016 token(s) of final context, first-turn cache reads "
        "summing to 0 token(s)."
    ) in draft
    # The adapters the run created are the ones the section came from.
    assert len(made) >= 4
    assert all(isinstance(adapter, OpenRouterLensModel) for adapter in made)


def test_a_refused_key_on_the_agentic_picker_is_the_error_not_a_fallback(
    tmp_path, monkeypatch
):
    """D92's fix round: the agentic picker's refusal is not the
    critical-tier fallback -- the review stops before any lens is planned,
    the error draft is what renders and posts, and no lens call is made on
    the refused key. Kills the fallback mutant (the refusal landing in the
    BoundaryError handler) and the CLI-swallow mutant (the refusal leaving
    the command as a boundary exit with no draft)."""
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake, key_status, reply

    refusal = reply(
        json.dumps({"error": {"message": "Insufficient credits"}}).encode(),
        status=402,
    )
    fake = OpenRouterFake(
        refusal,
        key=reply(key_status(limit=5, remaining=5)),
    )
    monkeypatch.setattr(
        cli,
        "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth",
         "review", "--pool-size", "1"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=out, err=err, sprites_factory=lambda _env: FakeSprites(),
        openrouter_factory=lambda key, limits: OpenRouterProvider(fake, key, limits=limits),
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    draft = out.getvalue()
    assert "REVIEW ERROR -- not a review" in draft
    assert "model key out of credit" in draft
    assert "## Findings" not in draft
    # The picker's call was the only one: no lens ran on the refused key.
    assert len(fake.chat_requests()) == 1
    # Issue #1417: the draft lists the diff's secrets though no lens ran.
    assert 'possible committed secret (aws-key-id) in `"settings.ini:2"`' in draft
    assert "AKIAIOSFODNN7EXAMPLE" not in draft


def test_a_key_short_of_its_planned_minimum_refuses_before_any_lens_fans_out(
    tmp_path, monkeypatch
):
    """D92: the preflight refuses only a key with no credit left, so a key
    with a little remaining passed it and then lost every lens call to
    HTTP 402. The agentic path now refuses before fan-out when the key's
    remaining credit is below the planned review's minimum, and the child
    exits incomplete with the error draft -- no model call made, no lens
    runner started. Kills the dropped-check mutant (the review fanning
    out anyway) and the wrong-comparison mutant."""
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake, key_status, reply

    fake = OpenRouterFake(key=reply(key_status(limit=5, remaining=0.50)))
    monkeypatch.setattr(
        cli,
        "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
         "--provider", "openrouter", "--allow-live-inference", "--depth",
         "triage"],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=out, err=err, sprites_factory=lambda _env: FakeSprites(),
        openrouter_factory=lambda key, limits: OpenRouterProvider(fake, key, limits=limits),
    )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    draft = out.getvalue()
    assert "REVIEW ERROR -- not a review" in draft
    assert "model key out of credit" in draft
    assert "## Findings" not in draft
    # No model call was made: the refusal came before any lens fanned out.
    assert fake.chat_requests() == []


def test_a_key_refused_mid_review_halts_and_posts_the_error(tmp_path, monkeypatch):
    """D92: a 402 during the lenses stops the review at once -- the
    refused call is sent once, settles at $0 through `fail_and_halt` (the
    settle and the halt under one lock), the spend halts with the fixed
    cause, the second lens never starts, and the child exits incomplete
    with the error draft instead of a review whose empty Findings read
    clean. Kills the retry mutant (a second send) and the dropped-halt
    mutant."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake, key_status, reply

    refusal = reply(
        json.dumps({"error": {"message": "Insufficient credits"}}).encode(),
        status=402,
    )
    fake = OpenRouterFake(
        refusal,
        refusal,
        refusal,
        refusal,
        key=reply(key_status(limit=5, remaining=5)),
    )
    monkeypatch.setattr(
        cli,
        "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            ["--state-dir", str(state), "agentic-review", "--event", EVENT,
             "--provider", "openrouter", "--allow-live-inference", "--depth",
             "triage", "--pool-size", "1", "--max-turns", "2"],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out, err=err, sprites_factory=lambda _env: LocalSprites(),
            openrouter_factory=lambda key, limits: OpenRouterProvider(
                fake, key, limits=limits
            ),
        )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    draft = out.getvalue()
    assert "REVIEW ERROR -- not a review" in draft
    assert "model key out of credit" in draft
    assert "## Findings" not in draft
    # The refusal was sent once, not retried (D49 does not apply to a key
    # refusal), and the second lens made no call on the halted spend.
    assert len(fake.chat_requests()) == 1


def test_a_refusal_that_escapes_the_lenses_is_never_a_review_that_did_not_run(
    tmp_path, monkeypatch
):
    """Issue #1453: the CLI took any key refusal for the picker's and drew
    an empty error review with the picker's spend alone. One raised after
    the lenses started ends as the boundary failure it is, with no draft,
    and the service bills the review from its progress record."""

    def refused(*_args, **_kw):
        raise KeyRefusedError("the key is spent", review_error=KEY_OUT_OF_CREDIT)

    monkeypatch.setattr(cli, "review_lenses", refused)
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run", "--event", EVENT
    )
    assert code == cli.EXIT_BOUNDARY
    assert "REVIEW ERROR" not in out
    assert "the key is spent" in err


def test_agentic_review_reads_the_source_limits_from_the_environment(tmp_path):
    """The agentic review reads the source caps the way every other
    command does: a mistyped variable is a usage error naming it, before
    any of the review's work."""
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "agentic-review",
        "--dry-run",
        "--event",
        EVENT,
        env={"ATLAS_MAX_ARCHIVE_BYTES": "huge"},
    )
    assert code == cli.EXIT_USAGE
    assert "ATLAS_MAX_ARCHIVE_BYTES" in err
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "agentic-review",
        "--dry-run",
        "--event",
        EVENT,
        env={"ATLAS_MAX_MEMBERS": "many"},
    )
    assert code == cli.EXIT_USAGE
    assert "ATLAS_MAX_MEMBERS" in err


def test_agentic_review_validates_the_diff_prefix_share_flag(tmp_path):
    """D65: the share is a limit flag like the others -- a value outside
    0 to 1 is a usage error, and 0 is accepted (it pages every review)."""
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "agentic-review",
        "--dry-run",
        "--event",
        EVENT,
        "--diff-prefix-share",
        "1.5",
    )
    assert code == cli.EXIT_USAGE
    assert "diff_prefix_share" in err
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path),
        "agentic-review",
        "--dry-run",
        "--event",
        EVENT,
        "--diff-prefix-share",
        "0",
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err


def test_agentic_review_validates_the_page_mask_share_flag(tmp_path):
    """D1085: the share is a limit flag like the others -- a value outside
    0 to 1 is a usage error, and 0 is accepted (it never masks)."""
    code, _out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", EVENT, "--page-mask-share", "1.5",
    )  # fmt: skip
    assert code == cli.EXIT_USAGE
    assert "page_mask_share" in err
    code, _out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", EVENT, "--page-mask-share", "0",
    )  # fmt: skip
    assert code == cli.EXIT_CHANGES_REQUESTED, err


def test_the_backend_config_selects_the_adapters():
    """`ATLAS_SPRITES_BACKEND` selects the adapter family behind the one
    port: unset or `sprites1` builds the Sprites 1 client from
    `ATLAS_SPRITES_TOKEN`; `sprites2` builds the Sprites 2 client from
    `ATLAS_SPRITES2_TOKEN` -- the separate beta organization's own token,
    never the Sprites 1 one -- so a deployment switches back and forth by
    configuration alone, with no code deploy."""
    one = cli._live_sprites({"ATLAS_SPRITES_TOKEN": "org/1/sprites-secret"})
    assert isinstance(one, SpritesClient)
    assert not isinstance(one, Sprites2Client)
    two = cli._live_sprites(
        {
            "ATLAS_SPRITES_BACKEND": "sprites2",
            "ATLAS_SPRITES2_TOKEN": "org2/secret",
        }
    )
    assert isinstance(two, Sprites2Client)


def test_a_sprites2_backend_without_its_own_token_is_refused():
    """The selected backend's own token is the one required: a `sprites2`
    selection without `ATLAS_SPRITES2_TOKEN` stops the command with the
    variable named, so a misconfigured deployment fails fast instead of
    silently reviewing on the other Fly organization."""
    with pytest.raises(cli.UsageError) as exc:
        cli._live_sprites(
            {"ATLAS_SPRITES_BACKEND": "sprites2", "ATLAS_SPRITES_TOKEN": "t"}
        )
    assert "ATLAS_SPRITES2_TOKEN" in str(exc.value)


def test_a_blank_backend_value_selects_the_default():
    """A present-but-empty `ATLAS_SPRITES_BACKEND` selects the default,
    like every other optional setting: a deploy template imported with
    the line left blank (Fly stores the empty secret) is the operator
    declining to choose, not a misspelling, so the default
    organization's reviews run instead of every call stopping."""
    one = cli._live_sprites(
        {"ATLAS_SPRITES_BACKEND": "", "ATLAS_SPRITES_TOKEN": "org/1/sprites-secret"}
    )
    assert isinstance(one, SpritesClient)
    assert not isinstance(one, Sprites2Client)


def test_an_unknown_backend_value_is_refused():
    """A backend value the selector does not name is a configuration
    error, not a fallback: an operator who misspells the value must see
    that, not whichever backend the typo falls nearest."""
    with pytest.raises(cli.UsageError) as exc:
        cli._live_sprites(
            {"ATLAS_SPRITES_BACKEND": "sprites3", "ATLAS_SPRITES_TOKEN": "t"}
        )
    assert "ATLAS_SPRITES_BACKEND" in str(exc.value)


def test_the_selected_backend_requires_its_own_token():
    """The token requirement one call serves both the wiring and the
    factory: `sprites2` needs `ATLAS_SPRITES2_TOKEN`, the default needs
    `ATLAS_SPRITES_TOKEN`, so a v2-only deployment holds no Sprites 1
    secret and the wiring cannot demand one."""
    with pytest.raises(cli.UsageError) as exc:
        cli._require_sprites_token({"ATLAS_SPRITES_BACKEND": "sprites2"})
    assert "ATLAS_SPRITES2_TOKEN" in str(exc.value)
    with pytest.raises(cli.UsageError) as exc:
        cli._require_sprites_token({})
    assert "ATLAS_SPRITES_TOKEN" in str(exc.value)


def test_the_agentic_command_default_pool_covers_the_plan():
    """The review starts every planned lens at once (the all-at-once
    decision): the command replaces an unset pool with the pool ceiling,
    16, so a flagless review's planned lenses all provision and run
    together instead of waiting for a wave slot -- each lens still
    provisions its own Sprite, so nothing about what a lens reviews or
    how a finding is judged moves. `--pool-size` / `ATLAS_POOL_SIZE` stay
    the operator's cap for a deployment that wants waves. Round 2, N1
    (review round 1 of #704): the replace itself is the pin -- deleting
    it would leave an unset pool at the dataclass default of 1, and the
    resolved limits below would say so. D65's first-wave cost sentence
    was priced at the old default; the decision record names the
    revisit."""
    assert cli.AGENTIC_POOL == 16
    limits = cli._agentic_limits(argparse.Namespace(), {})
    assert limits.pool_size == 16


# --------------------------------------------------- the delta review (#702)

DELTA_FIXTURE = FIXTURE.parent / "sample-pr-delta"
DELTA_EVENT = str(DELTA_FIXTURE / "event.json")
DELTA_OLD = "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4"
DELTA_TEXT = (
    "each line's discount is rounded on its own before the line totals are "
    "summed, so a multi-item cart can settle up to a cent per line away "
    "from the same cart discounted once on its aggregate"
)


def _delta_round_log(tmp_path) -> str:
    """The earlier review's round record at the delta base, as the
    service's per-PR log holds it (D74): the finding line the controller
    wrote at that head."""
    from atlas_reviewer.rounds import RoundLog, RoundRecord

    path = tmp_path / "rounds.jsonl"
    RoundLog(path).append(
        RoundRecord(
            "example-org/example-app",
            42,
            DELTA_OLD,
            "tracing-correctness-and-invariants",
            "COMMENT",
            (f"L1-F1 blocker calc.py:4 {DELTA_TEXT}",),
            False,
        )
    )
    return str(path)


def test_a_delta_dry_run_carries_the_earlier_finding_forward(tmp_path):
    """The delta review end to end through the real CLI's dry run (#702):
    the review's subject is the whole pull request at the new head --
    every changed file, settings.ini included, whether or not the range
    touched it (D83) -- the scripted lens reports the same finding the
    earlier review recorded, the carry-forward re-anchors it, and the
    dedupe keeps the carried copy alone -- the finding is posted once,
    under its carried label, citing the review it builds on."""
    log = _delta_round_log(tmp_path)
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", DELTA_EVENT, "--depth", "review", "--pool-size", "1",
        "--lens-script", str(DELTA_FIXTURE / "scenarios" / "blocker.json"),
        "--round-log", log,
    )  # fmt: skip
    assert code == cli.EXIT_CHANGES_REQUESTED, err
    assert f"Delta review: builds on the review of `{DELTA_OLD[:12]}`" in out
    assert "- **P1** [carried, blocker]" in out
    assert DELTA_TEXT in out
    # The lens's own identical finding is the dedupe's dropped copy: the
    # finding appears once, carried (issue #702: never posted twice).
    assert out.count("L1-F1") == 0
    assert "- **L1-" not in out
    from atlas_reviewer.verdict import parse_status

    status = parse_status(out.splitlines()[0])
    assert status["carried"] == 1
    assert status["resolved"] == 0
    # The whole pull request is the subject: three changed files,
    # settings.ini among them, though the range never touched it (D83).
    assert status["changed_files"] == 3
    # The record at the new head carries the line under its carried
    # label, so the next delta builds on it.
    record = _last_round_record(log)
    assert record.head_sha == "4e5f6a7b8c9d0e1f2a3b4c5d6e7f8091a2b3c4d5"
    assert record.findings == (f'P1 blocker "calc.py:4" {DELTA_TEXT}',)


def _last_round_record(path: str):
    from atlas_reviewer.rounds import RoundLog

    return RoundLog(Path(path)).read().records[-1]


def test_a_delta_dry_run_without_an_earlier_review_names_the_gap(tmp_path):
    """A delta whose base has no recorded review carries nothing and says
    so in the draft, instead of an unexplained empty carry."""
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", DELTA_EVENT, "--depth", "review", "--pool-size", "1",
        "--lens-script", str(DELTA_FIXTURE / "scenarios" / "approve.json"),
    )  # fmt: skip
    assert code == cli.EXIT_OK, err
    assert "no findings are recorded for the review at 3f6c1e9b2a7d" in out
    assert "Delta review: builds on the review of `3f6c1e9b2a7d`" in out


def test_a_delta_dry_run_can_reuse_a_lens_and_still_cover_the_whole_pr(tmp_path):
    """The coordinator's reuse decision, end to end through the real CLI's
    dry run (D83): the scripted decision reuses the earlier review's
    lens, the lens makes no turn and starts no runner, the whole pull
    request is still the subject -- three changed files covered by the
    reused settled result -- and the carried finding stands. Mutant: the
    reused lens counted as not covered, which would hold this review at
    incomplete; or the review narrowed to the delta's files, which would
    report fewer changed files than the pull request has."""
    log = _delta_round_log(tmp_path)
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
        "--event", DELTA_EVENT, "--depth", "review", "--pool-size", "1",
        "--lens-script", str(DELTA_FIXTURE / "scenarios" / "reuse.json"),
        "--round-log", log,
    )  # fmt: skip
    assert code == cli.EXIT_CHANGES_REQUESTED, err
    assert "## Lens decisions (delta review)" in out
    assert "reused --" in out
    assert "the rounding arithmetic the lens watches is untouched" in out
    from atlas_reviewer.verdict import parse_status

    status = parse_status(out.splitlines()[0])
    assert status["reused"] == 1
    assert status["coverage_complete"] is True
    assert status["changed_files"] == 3
    assert status["carried"] == 1
    # The reused lens made no run: no ledger line carries it, while the
    # three lenses the earlier review never ran do appear, re-run.
    assert "tracing-correctness-and-invariants: **" not in out
    assert "sweeping-for-security: **clean**" in out


def test_a_dry_run_records_the_repos_path_rerank_in_the_draft(tmp_path, monkeypatch):
    """S5 end to end (D81 Q6): the merge-base REVIEW.md path ranking
    re-orders the changed-file listing the lens reads in the order of, and
    the draft records the re-ranking -- naming what was deprioritized and
    that no file was dropped. The review itself runs clean: ordering only."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_path_exclude: calc.py\n",
        encoding="utf-8",
    )

    class Picks:
        name = "picks"

        def complete(self, prompt):
            return '{"lenses": ["checking-restraint"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert "review_path_exclude: ranked" in out
    assert "no file was dropped from review" in out
    assert '"calc.py"' in out
    assert _status(out)["lenses"]["clean"] == 7  # with the linked-issue check


def test_a_dry_run_records_an_unusable_path_ranking_line(tmp_path, monkeypatch):
    """A ranking line that is present but unusable fails open to the risk
    order and the draft says so, the way an unusable lens line is
    recorded (D69) -- the key named, the value never echoed."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_path_exclude: {not a pattern}\n",
        encoding="utf-8",
    )

    class Picks:
        name = "picks"

        def complete(self, prompt):
            return '{"lenses": ["checking-restraint"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    code, out, err = _agentic_on(
        tmp_path,
        fixtures,
        "--lens-script",
        str(FIXTURE / "scenarios" / "approve.json"),
    )
    assert code == cli.EXIT_OK, err
    assert "review_path_exclude:" in out
    assert "the risk order stands" in out
    assert "{not a pattern}" not in out
    assert _status(out)["lenses"]["clean"] == 7  # with the linked-issue check


def test_the_context_fit_is_measured_against_the_ranked_first_turn():
    """S5: the scaffold inside the fit is measured with the same path
    ranking the real first turn carries, so the ranked listing's own
    header -- not the unranked one -- is what the room is sized against.
    Kills the scaffold-measured-unranked mutant."""

    from atlas_reviewer.cli import _NONCE_PROBE, _input_room_chars
    from atlas_reviewer.coordinator import first_turn
    from atlas_reviewer.diffs import PathRanks
    from atlas_reviewer.domain import PrEvent

    from .agentic import LIMITS

    diff = (
        "diff --git a/calc.py b/calc.py\n--- a/calc.py\n+++ b/calc.py\n"
        "@@ -1 +1 @@\n+x\n"
        "diff --git a/config/keys.py b/config/keys.py\n"
        "--- a/config/keys.py\n+++ b/config/keys.py\n@@ -1 +1 @@\n+x\n"
    )
    event = PrEvent("example-org/example-app", 7, "a" * 40)

    class Room:
        def prefix_room_tokens(self):
            return 200_000

    ranked = PathRanks(exclude=("calc.py",))
    plain = _input_room_chars(LIMITS, Room(), SimpleNamespace(uses=()), event, diff)
    fit = _input_room_chars(
        LIMITS, Room(), SimpleNamespace(uses=()), event, diff, ranked
    )
    assert plain is not None and fit is not None
    assert fit < plain
    assert plain - fit == len(
        first_turn(event, diff, (), _NONCE_PROBE, ranks=ranked)
    ) - len(first_turn(event, diff, (), _NONCE_PROBE))


# --------------------------------- the tenant provider choice (S10, part A)

_TENANT_ENV = {
    "ATLAS_TENANT_MODEL_KEY": "sk-tenant-fixture-not-a-real-key",
    "ATLAS_TENANT_BASE_URL": "https://models.example.invalid/api/v1",
    "ATLAS_TENANT_MODEL": "openai/gpt-4o",
}


def _tenant_args(tmp_path):
    from atlas_reviewer.telemetry import Telemetry

    return cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "tenant",
            "--allow-live-inference",
        ]
    ), Telemetry(FakeClock())


def test_select_provider_builds_the_tenant_client_from_the_environment(
    tmp_path, monkeypatch
):
    from atlas_reviewer.tenant_provider import TenantEndpointProvider

    from .test_tenant_provider import _catalog_doc

    # The live factory is what this test builds, so the fake price table
    # replaces only the read of the public catalog behind it.
    asked = []

    def catalog(path, _sleep):
        asked.append(path)
        return _catalog_doc()

    monkeypatch.setattr("atlas_reviewer.tenant_provider._catalog_document", catalog)
    args, telemetry = _tenant_args(tmp_path)
    provider = cli._select_provider(
        args, _TENANT_ENV, args.openrouter_factory, telemetry, CallLimits(max_calls=3)
    )
    assert isinstance(provider, TenantEndpointProvider)
    assert provider.name == "tenant-endpoint:openai/gpt-4o"
    assert provider.model_id == "openai/gpt-4o"
    assert asked == ["/model/openai/gpt-4o"]


def test_select_provider_refuses_a_partial_tenant_environment(tmp_path):
    args, telemetry = _tenant_args(tmp_path)
    partial = {"ATLAS_TENANT_MODEL_KEY": "sk-tenant-fixture-not-a-real-key"}
    with pytest.raises(BoundaryError, match="incomplete"):
        cli._select_provider(
            args, partial, args.openrouter_factory, telemetry, CallLimits(max_calls=3)
        )


def test_select_provider_refuses_a_missing_tenant_environment(tmp_path):
    args, telemetry = _tenant_args(tmp_path)
    with pytest.raises(cli.UsageError, match="ATLAS_TENANT_MODEL_KEY"):
        cli._select_provider(
            args, {}, args.openrouter_factory, telemetry, CallLimits(max_calls=3)
        )


def test_select_provider_refuses_tenant_without_live_inference(tmp_path):
    from atlas_reviewer.telemetry import Telemetry

    args = cli.build_parser().parse_args(
        [
            "--state-dir",
            str(tmp_path),
            "review",
            "--event",
            EVENT,
            "--provider",
            "tenant",
        ]
    )
    with pytest.raises(cli.UsageError, match="allow-live-inference"):
        cli._select_provider(
            args,
            _TENANT_ENV,
            args.openrouter_factory,
            Telemetry(FakeClock()),
            CallLimits(max_calls=3),
        )


def test_the_tenant_key_is_a_scrubbed_secret():
    held = cli._Credentials({"ATLAS_TENANT_MODEL_KEY": "tenant-key-value"})
    assert "tenant-key-value" not in held.scrub("refused tenant-key-value")


def test_the_sprites2_token_is_a_scrubbed_secret():
    """The beta organization's token is a credential the command's own
    output scrub covers, the way the Sprites 1 token is."""
    held = cli._Credentials({"ATLAS_SPRITES2_TOKEN": "org2/secret-value"})
    assert "org2/secret-value" not in held.scrub("refused org2/secret-value")


def test_eval_run_writes_a_draft_and_a_loadable_run_file(tmp_path):
    """`eval-run` runs the product's own review path over the fixture
    snapshot, writes the draft and an eval-parity run file (issue #713's
    harness-parity slice). Offline: the scripted model, the in-memory
    runner, no credentials."""
    run_file = tmp_path / "runs" / "sample-1.json"
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(FIXTURE),
            "--lenses",
            "tracing-correctness-and-invariants",
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
            "--out",
            str(tmp_path / "draft.md"),
            "--run-file",
            str(run_file),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    assert run_file.is_file()
    runs = load_runs(run_file.parent)
    assert len(runs) == 1
    (record,) = runs
    assert record.head_sha != ""
    # The mapping is what this test pins: the scripted blocker finding
    # lands in the run file with the fields the grader matches.
    assert record.lenses_run == ("tracing-correctness-and-invariants",)
    assert record.lenses_not_run == () and record.lenses_failed == ()
    # The comparison fields the gate's report reads: this run planned one
    # lens and it ran clean; the scripted model reports no cache counts,
    # so the cache fields stay null rather than claim a zero.
    assert record.lenses_planned == 1
    assert record.lenses_clean == 1
    assert record.cache_read_tokens is None
    assert record.cache_write_tokens is None
    assert record.previous_turn_misses is None
    (mapped,) = record.findings
    assert mapped.severity == "blocker"
    assert mapped.path == "calc.py"
    assert mapped.line == 4
    assert mapped.verified is True
    assert mapped.lens == "tracing-correctness-and-invariants"
    assert "discount" in mapped.quote
    # This run's own settled usage: the spend the review committed and
    # the wall the command took (the validation run's blocker-4 fix) --
    # recorded, not the null placeholders the loader's schema allows.
    assert record.cost_usd is not None and record.cost_usd > 0
    assert record.wall_seconds is not None and record.wall_seconds > 0
    # The cost readout's token half: the scripted model reports no token
    # facts, so the totals stay null rather than claim a zero.
    assert record.input_tokens is None
    assert record.output_tokens is None


def test_token_totals_sum_the_served_calls_reported_facts():
    """The run file's token totals come from the settled calls' own
    reported usage: summed over the calls, each call contributing only
    the side it reported, and a call with no facts contributing
    nothing."""
    from decimal import Decimal

    from atlas_reviewer.call_facts import CallFacts, ServedCall

    def call(
        prompt: int | None, completion: int | None, *, facts: bool = True
    ) -> ServedCall:
        return ServedCall(
            lens="tracing-correctness-and-invariants",
            attempt=1,
            seconds=1.0,
            cost_usd=Decimal("0.01"),
            held_usd=None,
            facts=CallFacts(prompt_tokens=prompt, completion_tokens=completion)
            if facts
            else None,
        )

    totals = cli.TokenTotals()
    totals.add(call(10_000, 400))
    totals.add(call(2_000, 90))
    assert totals.input_tokens == 12_000
    assert totals.output_tokens == 490
    # A call whose facts never arrived contributes nothing; a call that
    # reported only one side moves only that side.
    totals.add(call(None, None, facts=False))
    totals.add(call(None, 10))
    assert totals.input_tokens == 12_000
    assert totals.output_tokens == 500
    # All-quiet calls keep the totals None, not a claimed zero.
    quiet = cli.TokenTotals()
    quiet.add(call(None, None, facts=False))
    assert quiet.input_tokens is None and quiet.output_tokens is None


def test_eval_bench_scores_a_recorded_run_against_the_fixture_rows(tmp_path):
    """`eval-bench` reads the eval-run run files and the benchmark rows
    and writes the informational report: no gate field, every skipped
    row's reason, the run's own cost readout. Offline throughout."""
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "sample-1.json").write_text(
        json.dumps(
            {
                "pr": 7952,
                "model": "anthropic/claude-haiku-5.5",
                "repetition": 1,
                "head_sha": "4936d01872b8719ede33f9a11dc8e898c33d39e4",
                "coverage_complete": True,
                "lenses_run": ["tracing-correctness-and-invariants"],
                "lenses_not_run": [],
                "lenses_failed": [],
                "limit_stops": [],
                "findings": [
                    {
                        "severity": "minor",
                        "path": "comfy_extras/nodes_string.py",
                        "quote": "def normalize_path(path):",
                        "verified": True,
                        "line": 5,
                        "end_line": 5,
                        "lens": "tracing-correctness-and-invariants",
                    }
                ],
                "cost_usd": 0.31,
                "wall_seconds": 60.0,
                "input_tokens": 41_000,
                "output_tokens": 990,
            }
        ),
        encoding="utf-8",
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "eval-bench",
            "--runs",
            str(runs),
            "--rows",
            str(aacr.FIXTURE_DIR),
            "--version",
            "v1",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    payload = json.loads(out.getvalue())
    # One shape whatever --version says: the report is always the
    # benchmarks list, one entry per version.
    assert list(payload) == ["benchmarks"]
    (report,) = payload["benchmarks"]
    assert report["informational"] is True
    assert "never gate" in report["gate_policy"]
    assert report["dataset_version"] == "v1"
    assert report["run_head_shas"] == ["4936d01872b8719ede33f9a11dc8e898c33d39e4"]
    (result,) = report["results"]
    assert result["own_score"]["hits_on_correct"] == 1
    assert result["own_score"]["recall_on_correct"] is not None
    assert result["cost_per_review"]["cost_usd"] == 0.31
    assert result["cost_per_review"]["input_tokens"] == 41_000
    reasons = {row["reason"] for row in result["rows_skipped"]}
    # The run's pull request carries two right-side Python rows, so
    # nothing about them is skipped.
    assert reasons == set()


def test_eval_bench_names_a_run_the_rows_do_not_cover(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "sample-1.json").write_text(
        json.dumps(
            {
                "pr": 12,
                "model": "anthropic/claude-haiku-5.5",
                "repetition": 1,
                "head_sha": "0" * 40,
                "coverage_complete": True,
                "lenses_run": [],
                "lenses_not_run": [],
                "lenses_failed": [],
                "limit_stops": [],
                "findings": [],
            }
        ),
        encoding="utf-8",
    )
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "eval-bench",
            "--runs",
            str(runs),
            "--rows",
            str(aacr.FIXTURE_DIR),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_OK, err.getvalue()
    payload = json.loads(out.getvalue())
    # Both checked-in versions report, and both name the run as skipped
    # for having no rows at this pull request.
    versions = {report["dataset_version"] for report in payload["benchmarks"]}
    assert versions == {"v1", "v2"}
    for report in payload["benchmarks"]:
        assert report["runs"] == 0
        (skipped,) = report["runs_skipped"]
        assert skipped["pr"] == 12
        assert "no rows" in skipped["reason"]


def _bench_runs(tmp_path, *runs, foreign_head="f" * 40):
    """`eval-bench` over run files of (pull request, head, path, line) and a
    dataset of two repositories that both have a pull request 7952."""
    ours = json.loads((aacr.FIXTURE_DIR / "v1.json").read_text("utf-8"))
    (first, *_rest) = [r for r in ours if r["pr_url"].endswith("ComfyUI/pull/7952")]
    foreign = {
        **first,
        "pr_url": "https://github.com/other-org/other-app/pull/7952",
        "pr_target_commit": foreign_head,
        "path": "other.py",
    }
    rows = tmp_path / "rows"
    rows.mkdir()
    (rows / "v1.json").write_text(json.dumps([first, foreign]), encoding="utf-8")
    directory = tmp_path / "runs"
    directory.mkdir()
    for index, (pr, head, path) in enumerate(runs):
        body = {
            "pr": pr, "model": "m", "repetition": 1, "head_sha": head,
            "coverage_complete": True, "lenses_run": [], "lenses_not_run": [],
            "lenses_failed": [], "limit_stops": [],
            "findings": [{"severity": "minor", "path": path, "quote": "q",
                          "verified": True, "line": first["from_line"],
                          "end_line": first["from_line"], "lens": None}],
        }  # fmt: skip
        (directory / f"run-{index}.json").write_text(json.dumps(body), "utf-8")
    code, out, err = run_cli(
        "eval-bench", "--runs", str(directory), "--rows", str(rows)
    )
    return first, code, out, err


def test_eval_bench_tells_two_repositories_with_one_number_apart(tmp_path):
    """Two run files of one number were refused, and each run was given both
    repositories' rows (#1439). The commit a run reviewed says which it is."""
    ours = "4936d01872b8719ede33f9a11dc8e898c33d39e4"
    first, code, out, err = _bench_runs(
        tmp_path,
        (7952, ours, "comfy_extras/nodes_string.py"),
        (7952, "f" * 40, "other.py"),
        (7952, "0" * 40, "other.py"),
    )
    assert code == cli.EXIT_OK, err
    (report,) = json.loads(out)["benchmarks"]
    assert first["path"] == "comfy_extras/nodes_string.py"
    assert [r["own_score"]["recall_on_correct"] for r in report["results"]] == [1, 1]
    assert [r["rows_skipped"] for r in report["results"]] == [[], []]
    (skipped,) = report["runs_skipped"]
    assert skipped["run"] == "run-2.json"
    assert "at the commit the run reviewed" in skipped["reason"]


def test_eval_bench_never_takes_a_row_without_a_commit_as_the_runs_repository(
    tmp_path,
):
    """The adapter accepts an empty commit. Such a row matched every head, so
    another repository's lowered this run's recall."""
    ours = "4936d01872b8719ede33f9a11dc8e898c33d39e4"
    _first, code, out, err = _bench_runs(
        tmp_path, (7952, ours, "comfy_extras/nodes_string.py"), foreign_head=""
    )
    assert code == cli.EXIT_OK, err
    (report,) = json.loads(out)["benchmarks"]
    assert [r["own_score"]["recall_on_correct"] for r in report["results"]] == [1]
    rows = bench_key.load_rows(tmp_path / "rows", aacr.parse_row)
    ours_run = SimpleNamespace(pr=7952, head_sha=ours)
    kept = cli._rows_of_run([*rows, replace(rows[0], head_commit="")], ours_run)
    assert [row.head_commit for row in kept] == [ours, ""]


def test_eval_bench_still_refuses_one_repetition_twice(tmp_path):
    run = (7952, "f" * 40, "other.py")
    _first, code, _out, err = _bench_runs(tmp_path, run, run)
    assert code == cli.EXIT_USAGE
    assert "run-1.json and run-0.json are both repetition 1 of head" in err


def test_eval_bench_takes_two_pull_requests_that_share_a_head(tmp_path):
    """One branch can be proposed to two bases."""
    head = "4936d01872b8719ede33f9a11dc8e898c33d39e4"
    _first, code, out, err = _bench_runs(
        tmp_path, (7952, head, "other.py"), (7953, head, "other.py")
    )
    assert code == cli.EXIT_OK, err
    (report,) = json.loads(out)["benchmarks"]
    assert len(report["results"]) == 1
    assert [skipped["pr"] for skipped in report["runs_skipped"]] == [7953]


def test_eval_bench_reads_one_repository_in_two_spellings_as_one(tmp_path):
    head = "4936d01872b8719ede33f9a11dc8e898c33d39e4"
    _bench_runs(tmp_path, (7952, head, "other.py"))
    (row, _foreign) = bench_key.load_rows(tmp_path / "rows", aacr.parse_row)
    respelt = replace(row, repo=row.repo.upper(), head_commit="")
    run = SimpleNamespace(pr=7952, head_sha=head)
    assert cli._rows_of_run([row, respelt], run) == [row, respelt]


def test_eval_bench_refuses_an_unknown_version(tmp_path):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "eval-bench",
            "--runs",
            str(tmp_path),
            "--rows",
            str(tmp_path),
            "--version",
            "v9",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "--version must be one of" in err.getvalue()


def test_eval_run_logs_the_tool_results_it_served(tmp_path):
    tool_log = tmp_path / "tool_results.jsonl"
    run_cli(
        "--state-dir",
        str(tmp_path / "state"),
        "eval-run",
        "--fixture",
        str(FIXTURE),
        "--lenses",
        "tracing-correctness-and-invariants",
        "--depth",
        "triage",
        "--pool-size",
        "1",
        "--lens-script",
        str(FIXTURE / "scenarios" / "blocker.json"),
        "--out",
        str(tmp_path / "draft.md"),
        "--tool-log",
        str(tool_log),
    )
    assert tool_log.is_file()
    # The shipped scenario's scripted lens makes no tool calls, so the
    # log is empty here; the per-line shape is pinned where the tools run
    # (test_lens_loop's tool-log test). What this pins is the sink: the
    # file exists beside the draft, empty or not.
    for line in tool_log.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        assert set(entry) == {"lens", "tool", "status", "text"}


def test_eval_run_live_fills_the_run_files_cache_fields(tmp_path, monkeypatch):
    """The run file's cache comparison fields are the run's own cache
    sessions' totals, and its cost is the settled spend: the fake
    transport's known usage, read through the real `OpenRouterLensModel`,
    lands in the run file the loader accepts (the validation run's
    still-broken item 1). Offline: the transport, GitHub and Sprites are
    fakes; no model key is real and no network call is made."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import MODEL_ID, OpenRouterFake, reply

    def usage(prompt, cached, written):
        return {
            "prompt_tokens": prompt,
            "completion_tokens": 5,
            "cost": 0.01,
            "is_byok": False,
            "prompt_tokens_details": {
                "cached_tokens": cached,
                "cache_write_tokens": written,
            },
        }

    def tool_turn(prompt, cached, written):
        return reply(
            {
                "model": MODEL_ID,
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "diff_file",
                                        "arguments": json.dumps(
                                            {"path": "calc.py", "offset": 0}
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": usage(prompt, cached, written),
            }
        )

    # Two turns for the one lens: the second turn reports the first
    # turn's whole prompt as cached, so the session is a cache hit
    # throughout, and its read is the first turn's prompt size.
    fake = OpenRouterFake(tool_turn(2_000, 0, 2_000), tool_turn(4_001, 2_000, 0))
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    run_file = tmp_path / "runs" / "sample-1.json"
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            [
                "--state-dir",
                str(state),
                "eval-run",
                "--fixture",
                str(FIXTURE),
                "--lenses",
                "tracing-correctness-and-invariants",
                "--depth",
                "triage",
                "--pool-size",
                "1",
                "--max-calls",
                "8",
                "--max-turns",
                "2",
                "--reservation-usd",
                "5.00",
                "--provider",
                "openrouter",
                "--allow-live-inference",
                "--out",
                str(tmp_path / "draft.md"),
                "--run-file",
                str(run_file),
            ],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out,
            err=err,
            sprites_factory=lambda _env: LocalSprites(),
            openrouter_factory=lambda key, limits: OpenRouterProvider(
                fake, key, limits=limits
            ),
        )  # fmt: skip
    # The turn cap cuts the attempt, so the review is incomplete and its
    # one planned lens did not run clean.
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    runs = load_runs(run_file.parent)
    (record,) = runs
    assert record.lenses_planned == 1
    assert record.lenses_clean == 0
    # The fake's known usage: both turns' reads sum to the second turn's
    # reported cache read, the writes to the first turn's reported write,
    # and the settled cost to the two responses' reported cost.
    assert record.cache_read_tokens == 2_000
    assert record.cache_write_tokens == 2_000
    assert record.previous_turn_misses == 0
    assert record.cost_usd == 0.02


def _live_twice(tmp_path, monkeypatch, *command):
    """The lens turns each of two live runs of `command` makes in one
    state directory, over the sample fixture. Everything is a fake: the
    lens model is scripted and the Sprites are local."""
    from atlas_reviewer.lens_script import LensScriptModel, load_lens_script
    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake

    script = load_lens_script(FIXTURE / "scenarios" / "blocker.json")
    turns = []

    class Counting(LensScriptModel):
        def turn(self, request):
            turns.append(request)
            return super().turn(request)

        def cache_sessions(self):
            return ()

    monkeypatch.setattr(cli, "_live_lens_model", lambda _p, _l: Counting(script))
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(cli, "GitHubClient", lambda _t, _s: FixtureGitHub(FIXTURE))
    monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
    state = tmp_path / "state"
    state.mkdir()
    counts = []
    with LocalTasks(state / "tasks.sock") as tasks:
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        for number in (1, 2):
            turns.clear()
            err = io.StringIO()
            code = cli.main(
                ["--state-dir", str(state), *command,
                 "--provider", "openrouter", "--allow-live-inference",
                 "--model", f"vendor/model-{number}",
                 "--depth", "triage", "--pool-size", "1",
                 "--out", str(tmp_path / f"draft-{number}.md")],
                env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
                out=io.StringIO(),
                err=err,
                sprites_factory=lambda _env: LocalSprites(),
                openrouter_factory=lambda key, limits: OpenRouterProvider(
                    OpenRouterFake(), key, limits=limits
                ),
            )  # fmt: skip
            assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
            counts.append(len(turns))
    return state, counts


def test_a_repeated_live_eval_run_starts_from_nothing(tmp_path, monkeypatch):
    """Issue #1438: the live eval shared the state directory's attempt
    ledger, so a second repetition, even with another --model, found every
    lens settled and scored the first run's findings again. Mutant: the
    run's own ledger path dropped, which leaves the second run without its
    lens turns."""
    state, (first, second) = _live_twice(
        tmp_path, monkeypatch, "eval-run", "--fixture", str(FIXTURE),
        "--lenses", "tracing-correctness-and-invariants",
    )  # fmt: skip
    assert first == second
    assert not (state / "attestation.ledger").exists()


def test_a_repeated_live_agentic_review_still_reuses_its_ledger(tmp_path, monkeypatch):
    """The other side of #1438: a review retried after a crash resumes
    from `<state dir>/attestation.ledger`, so its lenses don't run again."""
    state, (first, second) = _live_twice(
        tmp_path, monkeypatch, "agentic-review", "--event", EVENT
    )
    assert second < first
    assert (state / "attestation.ledger").is_file()


def test_the_run_files_clean_count_is_per_lens_not_per_entry():
    """D76's rule in the run file's `lenses_clean`: a planned lens counts
    once when any of its entries ran clean. A lens retried after a NOT
    RUN attempt, and a lens whose continuation ran clean a second time,
    each count one -- counting entries instead of lenses pushes the
    count past the plan's own size."""
    from atlas_reviewer.attestation import AttemptOutcome, Attestation
    from atlas_reviewer.coordinator import AgenticReview, LensResult, Verdict

    clean = AttemptOutcome(Attestation.ATTESTED)
    lenses = (
        # One lens, two entries: the first attempt never ran, the retry
        # ran clean -- the lens is clean, once.
        LensResult("lens-a", 1, None, None),
        LensResult("lens-a", 2, None, clean),
        # Another lens whose continuation ran clean a second time: still
        # one clean lens, whatever the entry count says.
        LensResult("lens-b", 1, None, clean),
        LensResult("lens-b", 2, None, clean),
    )
    planned = AgenticReview(
        lenses, (), Verdict.APPROVE, planned_lenses=("lens-a", "lens-b")
    )
    event = PrEvent("example-org/example-app", 7, "a" * 40)
    payload = cli._run_file_from(planned, event, "recorded-fixture", 1, 0.0, ())
    assert payload["lenses_planned"] == 2
    assert payload["lenses_clean"] == 2
    # The gate fails every lens named not run, so the recovered lens is not
    # one (#1442), and each lens that ran is named once.
    assert payload["lenses_run"] == ["lens-a", "lens-b"]
    assert payload["lenses_not_run"] == []
    assert payload["lenses_failed"] == []


def test_the_run_file_still_names_a_lens_that_never_recovered():
    """The other side of #1442: without a clean entry of its own a lens
    keeps every gap it had, whatever a sibling lens did."""
    from atlas_reviewer.attestation import AttemptOutcome, Attestation
    from atlas_reviewer.coordinator import AgenticReview, LensResult, Verdict

    clean = AttemptOutcome(Attestation.ATTESTED)
    failed = AttemptOutcome(Attestation.NOT_DELIVERED)
    review = AgenticReview(
        (
            LensResult("lens-a", 1, None, clean),
            LensResult("lens-b", 1, None, None),
            LensResult("lens-b", 2, None, None),
            LensResult("lens-c", 1, None, None),
            LensResult("lens-c", 2, None, failed),
        ),
        (),
        Verdict.APPROVE,
    )
    event = PrEvent("example-org/example-app", 7, "a" * 40)
    payload = cli._run_file_from(review, event, "recorded-fixture", 1, 0.0, ())
    assert payload["lenses_run"] == ["lens-a"]
    assert payload["lenses_not_run"] == ["lens-b", "lens-c"]
    assert payload["lenses_failed"] == ["lens-c"]


def test_a_merged_findings_other_location_is_still_found(tmp_path):
    """Issue #1442: the merge step folds two findings in one file into one,
    and the run file wrote only the survivor's location, so the better the
    merge, the more key findings read as lost. The run file is written from
    a real merge and read by the loader. Mutant: `also_cited` left out."""
    from atlas_reviewer.coordinator import AgenticReview, Verdict
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.lens_contract import (
        Attribution,
        Finding,
        LineRange,
        Route,
        Severity,
        Valence,
    )
    from atlas_reviewer.parity_key import (
        KeyFinding,
        Span,
        grade_findings,
        load_run,
    )
    from atlas_reviewer.synthesis import parse_merge_reply, reconcile

    def minted(finding_id: str, line: int, says: str) -> MintedFinding:
        return MintedFinding(
            id=finding_id,
            lens="hunting-silent-failures",
            finding=Finding(
                LineRange("app.py", line, line),
                Severity.MINOR,
                Valence.DEFECT,
                Route.ENG,
                Attribution.INTRODUCED,
                says,
                "",
                evidence="the line",
            ),
            verified=True,
            source="head",
        )

    kept, _result = reconcile(
        parse_merge_reply(
            json.dumps(
                {"clusters": [{"ids": ["L1-F1", "L2-F1"], "reason": "one cause"}]}
            )
        ),
        [minted("L1-F1", 353, "the 500 has no cause"), minted("L2-F1", 402, "dropped")],
    )
    assert [f.id for f in kept] == ["L1-F1"]
    review = AgenticReview((), kept, Verdict.APPROVE)
    event = PrEvent("example-org/example-app", 7, "a" * 40)
    payload = cli._run_file_from(review, event, "recorded-fixture", 1, 0.0, ())
    path = tmp_path / "run.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    (finding,) = load_run(path).findings
    (cited,) = finding.also_cited
    assert (cited.path, cited.line, cited.message) == ("app.py", 402, "dropped")
    assert (cited.source, cited.verified) == ("head", True)

    def key(name: str, start: int, end: int) -> KeyFinding:
        span = Span("app.py", start, end)
        return KeyFinding(name, 7, "a" * 40, "s", "minor", "d", (span,), (), (), (), ())

    graded = grade_findings([key("k1", 400, 404)], [finding])
    assert graded.grades == ("found",)
    both = grade_findings([key("k1", 350, 354), key("k2", 400, 404)], [finding])
    assert both.grades == ("found", "found")
    # One posted finding: its second place is no extra and no duplicate.
    twice = grade_findings([key("k1", 350, 410)], [finding])
    assert (twice.extras, twice.duplicates) == (0, 0)


def test_the_run_files_findings_carry_the_lens_confidence():
    """issue #907: the benchmark export (`eval-run`'s run file) carries
    each verified finding's own confidence, known or unknown, so #886
    can score precision/recall by threshold."""
    from atlas_reviewer.coordinator import AgenticReview, Verdict
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.lens_contract import (
        Attribution,
        Finding,
        LineRange,
        Route,
        Severity,
        Valence,
    )

    def minted(finding_id: str, confidence: float | None) -> MintedFinding:
        return MintedFinding(
            id=finding_id,
            lens="reviewing-test-quality",
            finding=Finding(
                LineRange("a.py", 3, 3),
                Severity.MINOR,
                Valence.DEFECT,
                Route.ENG,
                Attribution.INTRODUCED,
                "off by one",
                "fix it",
                evidence="the line",
                confidence=confidence,
            ),
            verified=True,
            source="head",
        )

    review = AgenticReview(
        (),
        (minted("L1-F1", 0.8), minted("L1-F2", None)),
        Verdict.APPROVE,
    )
    event = PrEvent("example-org/example-app", 7, "a" * 40)
    payload = cli._run_file_from(review, event, "recorded-fixture", 1, 0.0, ())
    confidences = [f["confidence"] for f in payload["findings"]]
    assert confidences == [0.8, None]
    # The finding's own prose rides along too: a benchmark judge reads
    # it as the review comment, where the quote is source lines.
    assert [f["source"] for f in payload["findings"]] == ["head", "head"]
    assert [f["message"] for f in payload["findings"]] == [
        "off by one. Fix: fix it",
        "off by one. Fix: fix it",
    ]


def test_run_file_carries_the_sweep_note_and_the_loader_reads_it(tmp_path):
    import json

    from atlas_reviewer.coordinator import AgenticReview, Verdict
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.lens_contract import (
        Attribution,
        Finding,
        LineRange,
        Route,
        Severity,
        Valence,
    )
    from atlas_reviewer.parity_key import load_run

    def minted(finding_id: str, siblings: str) -> MintedFinding:
        return MintedFinding(
            id=finding_id,
            lens="sweeping-for-security",
            finding=Finding(
                LineRange("a.py", 3, 3),
                Severity.MAJOR,
                Valence.DEFECT,
                Route.ENG,
                Attribution.INTRODUCED,
                "echo",
                "",
                evidence="the line",
                siblings=siblings,
            ),
            verified=True,
            source="head",
        )

    review = AgenticReview(
        (), (minted("L1-F1", "Hits: line 9"), minted("L1-F2", "")), Verdict.APPROVE
    )
    event = PrEvent("example-org/example-app", 7, "a" * 40)
    payload = cli._run_file_from(review, event, "recorded-fixture", 1, 0.0, ())
    assert [f.get("siblings") for f in payload["findings"]] == ["Hits: line 9", None]
    path = tmp_path / "run.json"
    path.write_text(json.dumps(payload))
    assert [f.siblings for f in load_run(path).findings] == ["Hits: line 9", None]


def test_eval_run_usage_log_writes_one_line_per_model_call(tmp_path, monkeypatch):
    """`eval-run --usage-log` records each settled lens model call: one
    JSON line per call naming the lens that made it, and the lens's
    lines' settled costs summing to the run file's `cost_usd`. The fake
    responses name a display name that maps into the route's pin, so the
    guard passes them and names nothing. Offline: the transport, GitHub
    and Sprites are fakes; no model key is real and no network call is
    made."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import MODEL_ID, OpenRouterFake, reply

    def tool_turn(prompt, cached, written):
        return reply(
            {
                "model": MODEL_ID,
                "provider": "Google",
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "diff_file",
                                        "arguments": json.dumps(
                                            {"path": "calc.py", "offset": 0}
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt,
                    "completion_tokens": 5,
                    "cost": 0.01,
                    "is_byok": False,
                    "prompt_tokens_details": {
                        "cached_tokens": cached,
                        "cache_write_tokens": written,
                    },
                },
            }
        )

    fake = OpenRouterFake(tool_turn(2_000, 0, 2_000), tool_turn(4_001, 2_000, 0))
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    usage_log = tmp_path / "usage" / "calls.jsonl"
    run_file = tmp_path / "runs" / "sample-1.json"
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            [
                "--state-dir",
                str(state),
                "eval-run",
                "--fixture",
                str(FIXTURE),
                "--lenses",
                "tracing-correctness-and-invariants",
                "--depth",
                "triage",
                "--pool-size",
                "1",
                "--max-calls",
                "8",
                "--max-turns",
                "2",
                "--reservation-usd",
                "5.00",
                "--provider",
                "openrouter",
                "--allow-live-inference",
                "--out",
                str(tmp_path / "draft.md"),
                "--run-file",
                str(run_file),
                "--usage-log",
                str(usage_log),
            ],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out,
            err=err,
            sprites_factory=lambda _env: LocalSprites(),
            openrouter_factory=lambda key, limits: OpenRouterProvider(
                fake, key, limits=limits
            ),
        )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    assert "off the route's pin" not in err.getvalue()
    lines = [json.loads(line) for line in usage_log.read_text("utf-8").splitlines()]
    # One line per model call: the two turns the turn cap allowed, each
    # named by the lens that made it.
    assert len(lines) == 2
    assert [line["lens"] for line in lines] == [
        "tracing-correctness-and-invariants",
        "tracing-correctness-and-invariants",
    ]
    assert [line["attempt"] for line in lines] == [1, 1]
    assert all(line["seconds"] >= 0 for line in lines)
    assert [line["cost_usd"] for line in lines] == [0.01, 0.01]
    assert [line["prompt_tokens"] for line in lines] == [2_000, 4_001]
    assert [line["cache_read_tokens"] for line in lines] == [0, 2_000]
    assert [line["cache_write_tokens"] for line in lines] == [2_000, 0]
    assert [line["provider"] for line in lines] == ["Google", "Google"]
    assert all(line["held_usd"] is None for line in lines)
    assert all("off_route" not in line for line in lines)
    # The line names the reasoning the request sent (parity slice 2,
    # #970): the configured effort by default, no hint -- nothing went
    # out as one.
    assert [line["reasoning_effort"] for line in lines] == ["medium", "medium"]
    assert all(line["reasoning_hint"] is None for line in lines)
    # The log's settled costs are the run's own accounting: the run file
    # committed the two responses' reported cost, and nothing else.
    runs = load_runs(run_file.parent)
    (record,) = runs
    assert record.cost_usd == sum(line["cost_usd"] for line in lines)


def test_eval_run_usage_log_names_the_hint_when_a_hint_was_sent(tmp_path, monkeypatch):
    """`--reasoning-max-tokens` keeps the token-hint form, so the usage
    log's lines name the hint sent and no effort -- the two are
    alternatives on the request's `reasoning` object (parity slice 2,
    #970). Offline: the transport, GitHub and Sprites are fakes; no model
    key is real and no network call is made."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import MODEL_ID, OpenRouterFake, reply

    def tool_turn(prompt, cached, written):
        return reply(
            {
                "model": MODEL_ID,
                "provider": "Google",
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "diff_file",
                                        "arguments": json.dumps(
                                            {"path": "calc.py", "offset": 0}
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt,
                    "completion_tokens": 5,
                    "cost": 0.01,
                    "is_byok": False,
                    "prompt_tokens_details": {
                        "cached_tokens": cached,
                        "cache_write_tokens": written,
                    },
                },
            }
        )

    fake = OpenRouterFake(tool_turn(2_000, 0, 2_000), tool_turn(4_001, 2_000, 0))
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    usage_log = tmp_path / "usage" / "calls.jsonl"
    run_file = tmp_path / "runs" / "sample-1.json"
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            [
                "--state-dir",
                str(state),
                "eval-run",
                "--fixture",
                str(FIXTURE),
                "--lenses",
                "tracing-correctness-and-invariants",
                "--depth",
                "triage",
                "--pool-size",
                "1",
                "--max-calls",
                "8",
                "--max-turns",
                "2",
                "--reservation-usd",
                "5.00",
                "--reasoning-max-tokens",
                "1000",
                "--provider",
                "openrouter",
                "--allow-live-inference",
                "--out",
                str(tmp_path / "draft.md"),
                "--run-file",
                str(run_file),
                "--usage-log",
                str(usage_log),
            ],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out,
            err=err,
            sprites_factory=lambda _env: LocalSprites(),
            openrouter_factory=lambda key, limits: OpenRouterProvider(
                fake, key, limits=limits
            ),
        )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    lines = [json.loads(line) for line in usage_log.read_text("utf-8").splitlines()]
    assert [line["reasoning_hint"] for line in lines] == [1000, 1000]
    assert all(line["reasoning_effort"] is None for line in lines)


def test_eval_run_never_writes_the_replayed_reasoning(tmp_path, monkeypatch):
    """Parity slice 2 (#970): the model's reasoning rides only in memory.
    A sentinel placed in a response's `reasoning_details` appears in no
    file the run writes -- the telemetry events, the tool log, the usage
    log, the draft, the run file and the state directory's ledgers -- and
    in no line the command prints. The blocks travel only through the
    next request's assistant message, which goes to the model. Offline:
    the transport, GitHub and Sprites are fakes; no model key is real and
    no network call is made."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import MODEL_ID, OpenRouterFake, reply

    sentinel = "atlas-reasoning-sentinel-3f9c"
    details = [{"id": "rs_1", "format": "unknown", "text": sentinel}]

    def tool_turn(prompt):
        return reply(
            {
                "model": MODEL_ID,
                "provider": "Google",
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "reasoning_details": details,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "diff_file",
                                        "arguments": json.dumps(
                                            {"path": "calc.py", "offset": 0}
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": prompt,
                    "completion_tokens": 5,
                    "cost": 0.01,
                    "is_byok": False,
                },
            }
        )

    fake = OpenRouterFake(tool_turn(2_000), tool_turn(4_001))
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    events = tmp_path / "events.jsonl"
    tool_log = tmp_path / "tools.jsonl"
    usage_log = tmp_path / "usage" / "calls.jsonl"
    run_file = tmp_path / "runs" / "sample-1.json"
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            [
                "--state-dir",
                str(state),
                "eval-run",
                "--fixture",
                str(FIXTURE),
                "--lenses",
                "tracing-correctness-and-invariants",
                "--depth",
                "triage",
                "--pool-size",
                "1",
                "--max-calls",
                "8",
                "--max-turns",
                "2",
                "--reservation-usd",
                "5.00",
                "--provider",
                "openrouter",
                "--allow-live-inference",
                "--out",
                str(tmp_path / "draft.md"),
                "--run-file",
                str(run_file),
                "--events",
                str(events),
                "--tool-log",
                str(tool_log),
                "--usage-log",
                str(usage_log),
            ],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out,
            err=err,
            sprites_factory=lambda _env: LocalSprites(),
            openrouter_factory=lambda key, limits: OpenRouterProvider(
                fake, key, limits=limits
            ),
        )  # fmt: skip
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    # The run replayed the reasoning: the second request's assistant
    # message carried it back to the model.
    second = json.loads(fake.chat_requests()[1][3])
    replayed = [
        m
        for m in second["messages"]
        if m["role"] == "assistant" and "reasoning_details" in m
    ]
    assert replayed and replayed[0]["reasoning_details"] == details
    # And it reached nothing written or printed.
    written = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert (tmp_path / "draft.md") in written
    assert events.exists() and tool_log.exists() and usage_log.exists()
    for path in written:
        assert sentinel not in path.read_text("utf-8", errors="replace"), path
    assert sentinel not in out.getvalue()
    assert sentinel not in err.getvalue()


def test_eval_run_names_a_response_off_the_route_and_exits_its_code(
    tmp_path, monkeypatch
):
    """A served response whose provider sits outside the route's pin is
    named -- the lens, the served text and the route's allowed slugs,
    on stderr and on the call's own log line -- and the run exits the
    documented code after writing what it has: the run file the loader
    accepts, and the usage log's lines."""
    from contextlib import ExitStack

    from atlas_reviewer.local_runner import LocalSprites, LocalTasks
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import MODEL_ID, OpenRouterFake, reply, zdr_payload

    def tool_turn(provider):
        return reply(
            {
                "model": MODEL_ID,
                "provider": provider,
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "diff_file",
                                        "arguments": json.dumps(
                                            {"path": "calc.py", "offset": 0}
                                        ),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 2_000,
                    "completion_tokens": 5,
                    "cost": 0.01,
                    "is_byok": False,
                },
            }
        )

    # The route pins one endpoint; the endpoint list also carries a row
    # for a provider outside it, whose display name the responses use.
    fake = OpenRouterFake(
        tool_turn("DeepInfra"),
        tool_turn("DeepInfra"),
        zdr=reply(zdr_payload(providers=("google-vertex/global", "deepinfra/fp8"))),
    )
    state = tmp_path / "state"
    state.mkdir(parents=True, exist_ok=True)
    usage_log = tmp_path / "usage" / "calls.jsonl"
    run_file = tmp_path / "runs" / "sample-1.json"
    with ExitStack() as claims:
        tasks = claims.enter_context(LocalTasks(state / "tasks.sock"))
        monkeypatch.setattr(cli, "SOCKET_PATH", str(tasks.path))
        monkeypatch.setattr(cli, "BRIDGE_ROOT", str(tmp_path / "bridge"))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(
            [
                "--state-dir",
                str(state),
                "eval-run",
                "--fixture",
                str(FIXTURE),
                "--lenses",
                "tracing-correctness-and-invariants",
                "--depth",
                "triage",
                "--pool-size",
                "1",
                "--max-calls",
                "8",
                "--max-turns",
                "2",
                "--reservation-usd",
                "5.00",
                "--provider",
                "openrouter",
                "--providers",
                "google-vertex/global",
                "--allow-live-inference",
                "--out",
                str(tmp_path / "draft.md"),
                "--run-file",
                str(run_file),
                "--usage-log",
                str(usage_log),
            ],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
            out=out,
            err=err,
            sprites_factory=lambda _env: LocalSprites(),
            openrouter_factory=lambda key, limits: OpenRouterProvider(
                fake, key, limits=limits
            ),
        )  # fmt: skip
    assert code == cli.EXIT_OFF_ROUTE, err.getvalue()
    assert "lens tracing-correctness-and-invariants was served by 'DeepInfra'" in (
        err.getvalue()
    )
    assert "the route allows google-vertex/global" in err.getvalue()
    lines = [json.loads(line) for line in usage_log.read_text("utf-8").splitlines()]
    assert len(lines) == 2
    assert all(line["off_route"] is True for line in lines)
    assert all(line["provider"] == "DeepInfra" for line in lines)
    # The run still wrote what it produced before the guard's exit.
    runs = load_runs(run_file.parent)
    (record,) = runs
    assert record.lenses_planned == 1


def test_eval_run_usage_log_covers_the_scripted_calls_too(tmp_path):
    """A dry run's scripted calls log too: one line per call naming the
    lens, the settled cost the scripted model's own known per-turn price
    — and nothing in the token or provider fields, which the scripted
    model never reports. The lines' costs sum to the run file's
    `cost_usd`, the same accounting the live run reconciles."""
    usage_log = tmp_path / "usage" / "calls.jsonl"
    run_file = tmp_path / "runs" / "sample-1.json"
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path / "state"),
        "eval-run",
        "--fixture",
        str(FIXTURE),
        "--lenses",
        "tracing-correctness-and-invariants",
        "--depth",
        "triage",
        "--pool-size",
        "1",
        "--lens-script",
        str(FIXTURE / "scenarios" / "blocker.json"),
        "--out",
        str(tmp_path / "draft.md"),
        "--run-file",
        str(run_file),
        "--usage-log",
        str(usage_log),
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err
    lines = [json.loads(line) for line in usage_log.read_text("utf-8").splitlines()]
    assert lines, "the scripted lens made calls the log missed"
    # The lens's calls, and the controller's merge call the findings'
    # review runs after the lenses settle: every settled call the run
    # booked has a line.
    assert {line["lens"] for line in lines} == {
        "tracing-correctness-and-invariants",
        "merge",
    }
    assert all(line["cost_usd"] == 0.01 for line in lines)
    assert all(line["attempt"] == 0 for line in lines if line["lens"] == "merge")
    assert all(line["prompt_tokens"] is None for line in lines)
    assert all(line["provider"] is None for line in lines)
    assert all("off_route" not in line for line in lines)
    runs = load_runs(run_file.parent)
    (record,) = runs
    assert record.cost_usd == sum(line["cost_usd"] for line in lines)


def test_the_usage_sink_does_not_outlive_its_run(tmp_path):
    """`eval-run --usage-log`'s sink is cleared when the run returns: a
    later command in the same process -- here a second eval run that
    asked for no log -- must write nothing into the earlier run's file,
    or the two runs' calls are indistinguishable in one log."""
    first_log = tmp_path / "first" / "calls.jsonl"
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path / "state-first"),
        "eval-run",
        "--fixture",
        str(FIXTURE),
        "--lenses",
        "tracing-correctness-and-invariants",
        "--depth",
        "triage",
        "--pool-size",
        "1",
        "--lens-script",
        str(FIXTURE / "scenarios" / "blocker.json"),
        "--out",
        str(tmp_path / "first-draft.md"),
        "--usage-log",
        str(first_log),
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err
    first_run_lines = first_log.read_text(encoding="utf-8")
    assert first_run_lines, "the first run's calls missed its own log"
    # A later run in the same process, asked for no log of its own.
    code, _out, err = run_cli(
        "--state-dir",
        str(tmp_path / "state-second"),
        "eval-run",
        "--fixture",
        str(FIXTURE),
        "--lenses",
        "tracing-correctness-and-invariants",
        "--depth",
        "triage",
        "--pool-size",
        "1",
        "--lens-script",
        str(FIXTURE / "scenarios" / "blocker.json"),
        "--out",
        str(tmp_path / "second-draft.md"),
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err
    assert first_log.read_text(encoding="utf-8") == first_run_lines


def test_eval_lenses_owners_reads_the_parity_key():
    event = PrEvent("brandondees/code-quality-atlas", 640, "a" * 40)
    # The owner set is derived from the key, not hardcoded here: the same
    # first-seen union the key's own records name for this PR.
    expected: list[str] = []
    for finding in load_key(KEY_DIR):
        if finding.pr != event.pr_number:
            continue
        for lens in finding.lenses:
            if lens not in expected:
                expected.append(lens)
    assert cli._eval_lenses(SimpleNamespace(lenses="owners"), event) == tuple(expected)
    assert expected, "the key carries PR 640 records"
    assert cli._eval_lenses(SimpleNamespace(lenses=" a , b "), event) == ("a", "b")
    assert cli._eval_lenses(SimpleNamespace(lenses=None), event) is None


def test_eval_run_without_lenses_still_runs_the_picker(tmp_path):
    """Without --lenses the picker runs exactly as agentic-review's does;
    the draft carries no fixed-set note."""
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(FIXTURE),
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
            "--out",
            str(tmp_path / "draft.md"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    draft = (tmp_path / "draft.md").read_text(encoding="utf-8")
    assert "the eval fixture's fixed set" not in draft


def test_eval_run_reads_prior_rounds_from_the_fixture_snapshot(tmp_path):
    """Prior rounds at parity (the scope addendum): the fixture's
    rounds.jsonl snapshot is the earlier rounds as they stood at the
    anchor, read by the same code a live review reads. The run appends
    its own record to the state's copy, and the fixture stays
    byte-identical. A snapshot the reader cannot validate is the named
    omission in the draft, exactly as a live review names it."""
    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    snapshot = fixture / "rounds.jsonl"
    RoundLog(snapshot).append(
        RoundRecord(
            "example-org/example-app",
            42,
            "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
            "tracing-correctness-and-invariants",
            "REQUEST_CHANGES",
            ("L1-F1 minor calc.py:4 the discount rounds twice",),
            False,
        )
    )
    before = snapshot.read_bytes()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(fixture),
            "--lenses",
            "tracing-correctness-and-invariants",
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
            "--out",
            str(tmp_path / "draft.md"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    # The shared state round log does not exist: the run's log is the
    # run-scoped copy under eval-runs/, carrying the snapshot's record
    # plus the run's own.
    assert not (tmp_path / "state" / "rounds.jsonl").exists()
    (run_dir,) = (tmp_path / "state" / "eval-runs").iterdir()
    state_log = run_dir / "rounds.jsonl"
    assert len(state_log.read_text(encoding="utf-8").splitlines()) == 2
    assert snapshot.read_bytes() == before


def test_eval_run_names_an_unreadable_fixture_rounds_snapshot(tmp_path):
    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    (fixture / "rounds.jsonl").write_bytes(b"\x00\xffbinary not json")
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(fixture),
            "--lenses",
            "tracing-correctness-and-invariants",
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
            "--out",
            str(tmp_path / "draft.md"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_INCOMPLETE, err.getvalue()
    draft = (tmp_path / "draft.md").read_text(encoding="utf-8")
    assert "the round log file could not be read" in "\n".join(
        line for line in draft.splitlines() if line.startswith("- ")
    )


def test_eval_run_never_touches_the_state_dirs_real_round_log(tmp_path):
    """The round log an eval run reads and appends to is the run-scoped
    copy the command owns: a real round log the state directory already
    carries -- what local agentic-review runs accumulate -- is
    byte-identical after the run, with or without a fixture snapshot, and
    an explicit --round-log is refused rather than clobbered."""
    fixture = tmp_path / "fixture"
    shutil.copytree(FIXTURE, fixture)
    snapshot = fixture / "rounds.jsonl"
    RoundLog(snapshot).append(
        RoundRecord(
            "example-org/example-app",
            42,
            "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
            "tracing-correctness-and-invariants",
            "REQUEST_CHANGES",
            ("L1-F1 minor calc.py:4 the discount rounds twice",),
            False,
        )
    )
    real_log = tmp_path / "state" / "rounds.jsonl"
    real_log.parent.mkdir(parents=True)
    RoundLog(real_log).append(
        RoundRecord(
            "example-org/example-app",
            42,
            "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4",
            "hunting-silent-failures",
            "COMMENT",
            ("L1-F1 major calc.py:2 the guard is gone",),
            False,
        )
    )
    before = real_log.read_bytes()
    snapshot_before = snapshot.read_bytes()
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(fixture),
            "--lenses",
            "tracing-correctness-and-invariants",
            "--depth",
            "triage",
            "--pool-size",
            "1",
            "--lens-script",
            str(FIXTURE / "scenarios" / "blocker.json"),
            "--out",
            str(tmp_path / "draft.md"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_CHANGES_REQUESTED, err.getvalue()
    assert real_log.read_bytes() == before
    assert snapshot.read_bytes() == snapshot_before
    # A snapshot-less fixture starts the run from an empty log, and a
    # second run over the same state dir sees no prior round either.
    (fixture / "rounds.jsonl").unlink()
    for _round in range(2):
        code = cli.main(
            [
                "--state-dir",
                str(tmp_path / "state"),
                "eval-run",
                "--fixture",
                str(fixture),
                "--lenses",
                "tracing-correctness-and-invariants",
                "--depth",
                "triage",
                "--pool-size",
                "1",
                "--lens-script",
                str(FIXTURE / "scenarios" / "blocker.json"),
                "--out",
                str(tmp_path / "draft2.md"),
            ],
            env={},
            out=io.StringIO(),
            err=io.StringIO(),
        )
        assert code == cli.EXIT_CHANGES_REQUESTED
    assert real_log.read_bytes() == before
    # The run-scoped logs live under eval-runs/, one directory per run.
    eval_runs = tmp_path / "state" / "eval-runs"
    assert eval_runs.is_dir()
    assert len(list(eval_runs.iterdir())) == 3


def test_eval_run_refuses_an_explicit_round_log(tmp_path):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(FIXTURE),
            "--round-log",
            str(tmp_path / "rounds.jsonl"),
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "--round-log is not an eval-run option" in err.getvalue()


def test_eval_run_refuses_a_repetition_below_one(tmp_path):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(FIXTURE),
            "--repetition",
            "0",
        ],
        env={},
        out=out,
        err=err,
    )
    assert code == cli.EXIT_USAGE
    assert "--repetition must be a positive integer" in err.getvalue()


def _bad_eval_run(tmp_path, monkeypatch, *extra):
    """An `eval-run` that must be refused before the review's first model
    turn: exit 2, one line on stderr and no run file."""

    def no_model(*_args, **_kwargs):
        raise AssertionError("the review started")

    monkeypatch.setattr(cli, "review_lenses", no_model)
    monkeypatch.setattr(cli, "_traced_pick", no_model)
    err = io.StringIO()
    code = cli.main(
        ["--state-dir", str(tmp_path / "state"), "eval-run",
         "--fixture", str(FIXTURE), "--depth", "triage", *extra],
        env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x"},
        out=io.StringIO(),
        err=err,
    )  # fmt: skip
    assert code == cli.EXIT_USAGE, err.getvalue()
    return err.getvalue()


@pytest.mark.parametrize("flag", ["--run-file", "--tool-log", "--usage-log"])
def test_eval_run_checks_its_output_files_before_the_review(
    flag, tmp_path, monkeypatch
):
    """The run file was written after the paid review, so a bad path lost
    the run's cost and findings (#1437). A missing parent folder is still
    created, so only a path that cannot be a file is refused."""
    (tmp_path / "plain").write_text("a file", encoding="utf-8")
    for bad in (tmp_path, tmp_path / "plain" / "below" / "run.json"):
        err = _bad_eval_run(tmp_path, monkeypatch, flag, str(bad))
        assert f"{flag} {bad}: not a file in an existing directory" in err


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("tracing-correctness-and-invariant", "tracing-correctness-and-invariant"),
        ("tracing-correctness-and-invariants, nope", "no known lens: nope\n"),
        ("picker,sweeping-for-security", "no known lens: picker\n"),
        ("", "--lenses names no lens"),
        (" , ", "--lenses names no lens"),
    ],
)
def test_eval_run_refuses_lenses_it_does_not_know(
    value, message, tmp_path, monkeypatch
):
    """A misspelt lens was dropped, so a paid run went without it."""
    assert message in _bad_eval_run(tmp_path, monkeypatch, "--lenses", value)


def test_eval_run_lenses_picker_is_the_default_selection():
    """The help and the README name `picker` as the default, and it was
    looked up as a lens."""
    event = cli.load_event(Path(EVENT))
    for value in (None, "picker"):
        assert cli._eval_lenses(argparse.Namespace(lenses=value), event) is None


@pytest.mark.parametrize(
    "live",
    [
        ("--dry-run", "--allow-live-inference", "--provider", "openrouter"),
        ("--dry-run", "--allow-live-inference"),
        ("--provider", "openrouter"),
    ],
)
def test_an_offline_eval_run_refuses_live_options(live, tmp_path, monkeypatch):
    """The mix ran offline and recorded the live model's name."""
    err = _bad_eval_run(tmp_path, monkeypatch, *live, "--model", "vendor/x")
    assert "a dry run is offline" in err


def test_agentic_review_refuses_a_dry_run_with_live_options(tmp_path):
    code, out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--event", EVENT, "--dry-run",
        "--allow-live-inference", "--provider", "openrouter",
    )  # fmt: skip
    assert (code, out) == (cli.EXIT_USAGE, "")
    assert "a dry run is offline" in err


def test_an_offline_eval_run_never_records_a_real_models_name(tmp_path):
    run_file = tmp_path / "new" / "folder" / "run.json"
    code, _out, err = run_cli(
        "--state-dir", str(tmp_path / "state"), "eval-run", "--fixture", str(FIXTURE),
        "--lenses", "tracing-correctness-and-invariants", "--depth", "triage",
        "--pool-size", "1", "--model", "vendor/x", "--run-file", str(run_file),
        "--out", str(tmp_path / "draft.md"),
    )  # fmt: skip
    assert code == cli.EXIT_CHANGES_REQUESTED, err
    assert json.loads(run_file.read_text("utf-8"))["model"] == "recorded-fixture"


def test_an_unreadable_operator_file_is_a_usage_error(tmp_path):
    """A file that is not UTF-8 left as a traceback with exit 1."""
    bad = tmp_path / "bad"
    bad.write_bytes(b"\xff\xfe{\xff")
    head = ("--state-dir", str(tmp_path))
    for argv in (
        (*head, "agentic-review", "--dry-run", "--event", str(bad)),
        (*head, "agentic-review", "--dry-run", "--event", EVENT,
         "--lens-script", str(bad)),
        ("bake-toolchain", "--review-md", str(bad), "--workspace", str(tmp_path),
         "--out", str(tmp_path / "baked")),
        ("snapshot-build", "--repo", "o/r", "--pr", "1", "--head-sha", "a" * 40,
         "--base-sha", "b" * 40, "--branch", "x", "--out", str(tmp_path / "snap"),
         "--body-file", str(tmp_path / "missing.md")),
    ):  # fmt: skip
        code, _out, err = run_cli(*argv)
        assert code == cli.EXIT_USAGE, (argv, err)
        assert "internal error" not in err


def test_an_unexpected_error_is_one_scrubbed_line_with_its_own_exit(
    tmp_path, monkeypatch
):
    """A raw traceback skipped the credential scrub and exited 1, the code
    `eval --gate` and `eval-parity` use for a failed gate."""
    secret = "sk-or-v1-" + "0123456789abcdef" * 4

    def crash(_path):
        raise OSError(f"no space left\nwhile sending {secret}")

    monkeypatch.setattr(cli, "load_event", crash)
    code, _out, err = run_cli(
        "--state-dir", str(tmp_path), "agentic-review", "--dry-run", "--event", EVENT,
        env={cli.ENV_OPENROUTER_KEY: secret},
    )  # fmt: skip
    assert code == cli.EXIT_CRASHED
    (line,) = err.splitlines()
    assert line.startswith("atlas_reviewer: internal error: OSError: no space left")
    assert "(test_cli.py:" in line and " in crash)" in line
    assert secret not in line


def test_a_crash_exits_with_a_code_no_other_outcome_uses():
    """The service reads the cause from the code alone, so a crash that shared
    one would be shown as a review replaced by a newer head."""
    exits = {n: v for n, v in vars(cli).items() if n.startswith("EXIT_")}
    assert [n for n, v in exits.items() if v == cli.EXIT_CRASHED] == ["EXIT_CRASHED"]
    assert cli.EXIT_CRASHED not in _EXIT_REASONS
    assert cli.EXIT_CRASHED not in POSTABLE_EXITS


def test_the_tool_log_appends_parseable_jsonl_lines(tmp_path):
    """One tool result per physical line: two appended entries are two
    lines `json.loads` can each take -- the round-6 review of #848: the
    appender wrote a literal backslash-n instead of a newline, so the
    whole file was one physical line and every JSONL reader, this test's
    own loop included, died with 'Extra data' on the first tool call."""
    from atlas_reviewer.cli import _append_tool_log

    tool_log = tmp_path / "tool_results.jsonl"
    _append_tool_log(tool_log, '{"tool": "read_file", "status": "ok", "text": "a"}')
    _append_tool_log(tool_log, '{"tool": "grep", "status": "ok", "text": "b"}')
    lines = tool_log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["tool"] for line in lines] == ["read_file", "grep"]


def _mirror_run(env):
    return cli._Run(env, io.StringIO(), io.StringIO(), cli._Credentials(env))


def test_the_telemetry_mirror_is_off_without_an_export_endpoint():
    assert cli._telemetry_mirror(_mirror_run({})) is None


def test_the_telemetry_mirror_serves_the_shared_traces_tracer(monkeypatch):
    from atlas_reviewer.telemetry import Event
    from atlas_reviewer.tracing import TelemetrySpanSink, memory_trace

    trace, exporter = memory_trace(lambda text: text)
    monkeypatch.setattr(cli, "shared_trace", lambda env, scrub: trace)
    mirror = cli._telemetry_mirror(
        _mirror_run({"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal:6006"})
    )
    assert isinstance(mirror, TelemetrySpanSink)
    mirror.emit(Event(1, "create", "create sprite", "ok", 0.0, 1.0, {}, ""))
    trace.shutdown()
    assert [span.name for span in exporter.get_finished_spans()] == ["create sprite"]


def test_the_review_telemetry_carries_the_mirror_when_export_is_on(
    monkeypatch, tmp_path
):
    from atlas_reviewer.tracing import memory_trace

    trace, exporter = memory_trace(lambda text: text)
    monkeypatch.setattr(cli, "shared_trace", lambda env, scrub: trace)
    run = _mirror_run({"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal:6006"})
    telemetry = cli._telemetry(
        SimpleNamespace(events=None, state_dir=str(tmp_path)),
        run,
        "agentic-review",
        ExitStack(),
        default_file=False,
    )  # fmt: skip
    telemetry.record("create", "create sprite")
    telemetry.record("model", "diff part 1 of 1")
    trace.shutdown()
    assert [span.name for span in exporter.get_finished_spans()] == [
        "create sprite",
        "diff part 1 of 1",
    ]


def test_the_mirror_uses_the_trace_views_scrub_not_the_bare_credentials(monkeypatch):
    """The sink's scrub is the trace view's -- the layer that also redacts
    the collector's own header values and their bearer/basic/token
    shapes -- so a value only the header layer knows cannot reach a span
    attribute because the run's credential scrub looked past it."""
    from atlas_reviewer.redact import redact
    from atlas_reviewer.telemetry import Event
    from atlas_reviewer.tracing import memory_trace

    collector_secret = fake_token("sk-or-v1-")
    trace, exporter = memory_trace(lambda text: redact(text, (collector_secret,)).text)
    monkeypatch.setattr(cli, "shared_trace", lambda env, scrub: trace)
    run = cli._Run(
        {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal:6006"},
        io.StringIO(),
        io.StringIO(),
        SimpleNamespace(scrub=lambda text: text),
    )
    mirror = cli._telemetry_mirror(run)
    mirror.emit(
        Event(
            1, "create", "create sprite", "ok", 0.0, 1.0,
            {"note": f"saw {collector_secret}"}, "",
        )
    )  # fmt: skip
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert "[REDACTED:" in span.attributes["atlas.note"]


def test_the_fleet_shares_the_runners_ledger_instance():
    """The fleet records its base in the review's own runner-ledger
    instance, not a second one on the same file: the ledger's lock is per
    instance, and two instances writing one runners.ledger can drop an
    entry between one read and the next."""
    from atlas_reviewer.fleet import ReviewFleet

    class _Clock:
        def monotonic(self):
            return 0.0

    class _Ledger:
        pass

    env2 = {"ATLAS_SPRITES_BACKEND": "sprites2", "ATLAS_SPRITES2_TOKEN": "t2"}
    ledger = _Ledger()
    fleet = cli._fleet_for(
        env2,
        cli._live_sprites(env2),
        _Clock(),
        PrEvent("o/r", 1, "a" * 40),
        None,
        ledger,  # type: ignore[arg-type]
    )
    assert isinstance(fleet, ReviewFleet)
    assert fleet.ledger is ledger


def test_the_reviews_own_call_hands_the_fleet_the_runners_ledger(tmp_path, monkeypatch):
    """Through the review command's own call into `review_lenses`, the
    fleet it is handed holds the very ledger object passed as its
    `runner_ledger`. A mutant that builds the fleet from a second
    `_runner_ledger(...)` call (or passes it no ledger) leaves two
    instances on one runners.ledger file, each with its own lock."""
    from atlas_reviewer.openrouter import OpenRouterProvider

    class Live(OpenRouterProvider):
        def preflight(self):
            return None

        def complete(self, prompt):
            return '{"lenses": ["reviewing-test-quality"]}'

    # Not an `Exception`, which `main` would end as a crash of the command.
    class Reached(BaseException):
        pass

    captured = {}

    def spy(*args, **kwargs):
        captured.update(kwargs)
        raise Reached

    monkeypatch.setattr(cli, "review_lenses", spy)
    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    out, err = io.StringIO(), io.StringIO()
    with pytest.raises(Reached):
        cli.main(
            ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
             "--provider", "openrouter", "--allow-live-inference",
             "--depth", "review", "--pool-size", "1", "--max-calls", "2",
             "--max-turns", "2", "--reservation-usd", "0.50"],
            env={
                **APP_ENV,
                cli.ENV_OPENROUTER_KEY: "sk-or-v1-x",
                "ATLAS_SPRITES_BACKEND": "sprites2",
                "ATLAS_SPRITES2_TOKEN": "t2",
            },
            out=out, err=err,
            sprites_factory=scripted_sprites,
            openrouter_factory=lambda key, limits: Live(object(), key, limits=limits),
        )  # fmt: skip
    assert captured["fleet"] is not None, err.getvalue()
    assert captured["fleet"].ledger is captured["runner_ledger"]


def test_the_fleet_is_built_only_for_the_backend_that_forks():
    """The fork-based review runs on the backend that has the operation:
    a `sprites2` selection builds the fleet over that adapter, and any
    other selection builds none -- the per-lens provisioning path, byte
    for byte the review that always ran."""
    from atlas_reviewer.fleet import ReviewFleet

    class _Clock:
        def monotonic(self):
            return 0.0

    env2 = {"ATLAS_SPRITES_BACKEND": "sprites2", "ATLAS_SPRITES2_TOKEN": "t2"}
    sprites2 = cli._live_sprites(env2)
    fleet = cli._fleet_for(
        env2,
        sprites2,
        _Clock(),
        PrEvent("o/r", 1, "a" * 40),
        None,
        None,  # type: ignore[arg-type]
    )
    assert isinstance(fleet, ReviewFleet)
    assert fleet.base_name == f"{event_runner_name(PrEvent('o/r', 1, 'a' * 40))}-base"
    assert (
        cli._fleet_for(
            {},
            SpritesClient(_NoTransport(), "t1"),
            _Clock(),
            PrEvent("o/r", 1, "a" * 40),
            None,
            None,  # type: ignore[arg-type]
        )
        is None
    )


class _NoTransport:
    def stream(self, *a, **k):  # pragma: no cover - never called
        raise AssertionError("no request is made here")


def test_a_dry_run_routes_a_wholly_low_risk_change_to_the_fast_tier(tmp_path):
    """D1175 end to end: every changed path matches the merge-base
    `review_fast_paths:`, so the review asks for the fast tier."""
    fixtures = _fixture_copy(tmp_path)
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_model_tier: strong\nreview_fast_paths: *\n", encoding="utf-8"
    )
    script = ("--lens-script", str(FIXTURE / "scenarios" / "approve.json"))
    code, out, err = _agentic_on(
        tmp_path, fixtures, *script, env={"ATLAS_MODEL_FAST": "vendor/small-1"}
    )
    assert code == cli.EXIT_OK, err
    assert "the review ran on the fast model tier, vendor/small-1" in out
    assert "review_fast_paths:" in out


def test_an_unusable_tier_wall_factor_is_a_usage_error_when_a_tier_is_used(tmp_path):
    """D1177: the operator's wall factor is read where the review
    switches to a tier's model; a review on the standard model does not
    read it, and the service validates it at boot."""
    fixtures = _fixture_copy(tmp_path)
    script = ("--lens-script", str(FIXTURE / "scenarios" / "approve.json"))
    bad = {"ATLAS_MODEL_STRONG_WALL_FACTOR": "0.5"}
    code, _, err = _agentic_on(tmp_path, fixtures, *script, env=bad)
    assert code == cli.EXIT_OK, err
    (fixtures / "source-1a2b3c4" / "REVIEW.md").write_text(
        "review_model_tier: strong\n", encoding="utf-8"
    )
    code, _, err = _agentic_on(
        tmp_path, fixtures, *script, env={**bad, "ATLAS_MODEL_STRONG": "vendor/large-1"}
    )
    assert code == cli.EXIT_USAGE, err
    assert "ATLAS_MODEL_STRONG_WALL_FACTOR" in err


def test_a_price_ratio_too_large_to_round_leaves_the_dollars_unscaled():
    factor, note = cli._tier_price_factor(
        (Decimal("1e-30"), Decimal("1e-30")), (Decimal(1), Decimal(1))
    )
    assert factor == Decimal(1)
    assert "could not be compared" in note


_COLLECTOR_HEADER = "Bearer collector-token-0123456789"


def test_dry_run_wiring_scrubs_the_collector_header_value():
    """`_dry_run_wiring` hands the invocation's credentials redactor to the
    deps, so a collector header value reaches no draft or lens text. A
    mutant that builds a bare `Redactor()` there leaves the value in."""
    env = {"ATLAS_OTEL_HEADERS": f"authorization={_COLLECTOR_HEADER}"}
    wiring = cli._dry_run_wiring(
        SimpleNamespace(fixtures=str(FIXTURE)),
        Path(EVENT),
        cli.OfflineProvider(),
        cli.Telemetry(FakeClock()),
        cli._Credentials(env),
    )
    text = f"sent {_COLLECTOR_HEADER} and collector-token-0123456789"
    assert "collector-token-0123456789" not in wiring.deps.redactor(text).text


def test_agentic_dry_run_redactor_carries_the_collector_header_value(
    tmp_path, monkeypatch
):
    """The agentic dry run builds the redactor its per-lens scrubbers
    inherit from the invocation's credentials, so the header value is a
    known secret there. A mutant restoring `Redactor()` on that branch
    fails this."""
    seen = []
    real = cli.SkillBundleHarness

    def spy(provider, bundle, redactor):
        seen.append(redactor)
        return real(provider, bundle, redactor)

    monkeypatch.setattr(cli, "SkillBundleHarness", spy)
    cli.main(
        [
            "--state-dir", str(tmp_path), "agentic-review", "--dry-run",
            "--event", EVENT, "--depth", "triage", "--pool-size", "1",
            "--out", str(tmp_path / "draft.md"),
        ],
        env={"ATLAS_OTEL_HEADERS": f"authorization={_COLLECTOR_HEADER}"},
        out=io.StringIO(),
        err=io.StringIO(),
    )  # fmt: skip
    assert seen
    scrubbed = seen[0]("x collector-token-0123456789").text
    assert "collector-token-0123456789" not in scrubbed


def _sibling_inputs(*, sibling, mode):
    from atlas_reviewer.lens_loop import AgenticLimits
    from atlas_reviewer.model_tier import TierChoice
    from atlas_reviewer.repo_config import (
        CeilingRead,
        LensPreferencesRead,
        ModelTierRead,
        RepoConfig,
    )

    config = RepoConfig(
        CeilingRead(None, ""),
        LensPreferencesRead(None, ""),
        model_tier=ModelTierRead(sibling_search=sibling),
    )
    return AgenticLimits(), config, TierChoice("standard", None, "", mode=mode)


@pytest.mark.parametrize(
    ("sibling", "mode", "framing"),
    [
        (None, "quick", "routine"),
        (True, "quick", "routine-sibling-findings"),
        (None, "deep", "routine-sibling-findings"),
        (False, "deep", "routine"),
    ],
)
def test_sibling_search_is_off_unless_asked_or_deep(sibling, mode, framing):
    """D1308: the repo's line or the deep mode turns the sibling framing
    on; an explicit off wins over deep; the note names why it is on."""
    limits, config, tier = _sibling_inputs(sibling=sibling, mode=mode)
    new_limits, new_tier = cli._sibling_search(limits, config, tier)
    assert new_limits.lens_framing == framing
    assert ("sibling-site search is on" in new_tier.note) == (framing != "routine")


def test_an_operators_gated_framing_is_never_overridden_by_sibling_search():
    limits, config, tier = _sibling_inputs(sibling=True, mode="deep")
    from dataclasses import replace

    gated = replace(limits, lens_framing="gated")
    new_limits, new_tier = cli._sibling_search(gated, config, tier)
    assert new_limits.lens_framing == "gated" and new_tier.note == ""


def _eval_run_stderr(tmp_path, argv_tail, env):
    err = io.StringIO()
    cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "eval-run",
            "--fixture",
            str(FIXTURE),
            *argv_tail,
        ],
        env=env,
        out=io.StringIO(),
        err=err,
    )
    return err.getvalue()


def _seen_endpoints(monkeypatch):
    seen = []
    monkeypatch.setattr(
        cli,
        "shared_trace",
        lambda env, scrub: (
            seen.append(
                (
                    env.get("ATLAS_OTEL_ENDPOINT"),
                    os.environ.get("ATLAS_OTEL_ENDPOINT"),
                    os.environ.get("ATLAS_OTEL_EXPORT_BODIES"),
                )
            )
            or ReviewTrace.disabled(scrub)
        ),
    )
    return seen


def _main_stderr(argv):
    err = io.StringIO()
    cli.main(argv, out=io.StringIO(), err=err)
    return err.getvalue()


_LIVE_EVAL = ["eval-run", "--fixture", str(FIXTURE), "--allow-live-inference"]
_LIVE_PROBE = [
    "bench-probe",
    "--rows",
    "/nonexistent",
    "--pr",
    "1",
    "--fixture",
    str(FIXTURE),
    "--out",
    "/nonexistent/draft.md",
    "--run-file",
    "/nonexistent/run.json",
    "--report",
    "/nonexistent/report.json",
    "--allow-live-inference",
]


@pytest.mark.parametrize("argv", [_LIVE_EVAL, _LIVE_PROBE])
def test_a_live_eval_process_defaults_to_the_phoenix_endpoint(
    tmp_path, monkeypatch, argv
):
    monkeypatch.delenv("ATLAS_OTEL_ENDPOINT", raising=False)
    monkeypatch.delenv("ATLAS_OTEL_HEADERS", raising=False)
    monkeypatch.setenv("ATLAS_OTEL_EXPORT_BODIES", "1")
    seen = _seen_endpoints(monkeypatch)
    text = _main_stderr(["--state-dir", str(tmp_path), *argv])
    # The process environment, which `opening_trace` reads for the review's
    # own spans, carries the default and keeps bodies off while it runs ...
    assert seen[0] == (
        cli.DEFAULT_EVAL_OTEL_ENDPOINT,
        cli.DEFAULT_EVAL_OTEL_ENDPOINT,
        "0",
    )
    assert f"to {cli.DEFAULT_EVAL_OTEL_ENDPOINT}" in text
    assert "will not be traced" not in text
    # ... and is put back afterwards.
    assert "ATLAS_OTEL_ENDPOINT" not in os.environ
    assert os.environ["ATLAS_OTEL_EXPORT_BODIES"] == "1"


def test_a_live_eval_process_keeps_its_endpoint_and_empty_turns_export_off(
    tmp_path, monkeypatch
):
    seen = _seen_endpoints(monkeypatch)
    monkeypatch.setenv("ATLAS_OTEL_ENDPOINT", "http://127.0.0.1:4318")
    _main_stderr(["--state-dir", str(tmp_path), *_LIVE_EVAL])
    monkeypatch.setenv("ATLAS_OTEL_ENDPOINT", "")
    off = _main_stderr(["--state-dir", str(tmp_path), *_LIVE_EVAL])
    assert seen[0][0] == "http://127.0.0.1:4318"
    assert "will not be traced" in off


def test_a_live_eval_process_with_headers_set_is_not_defaulted(tmp_path, monkeypatch):
    monkeypatch.delenv("ATLAS_OTEL_ENDPOINT", raising=False)
    monkeypatch.setenv("ATLAS_OTEL_HEADERS", "authorization=Bearer other-collector")
    seen = _seen_endpoints(monkeypatch)
    _main_stderr(["--state-dir", str(tmp_path), *_LIVE_EVAL])
    assert seen[0][0] is None


def test_a_live_agentic_review_is_not_defaulted_to_phoenix(tmp_path, monkeypatch):
    monkeypatch.delenv("ATLAS_OTEL_ENDPOINT", raising=False)
    seen = _seen_endpoints(monkeypatch)
    text = _main_stderr(["agentic-review", "--allow-live-inference"])
    assert seen[0][0] is None
    assert "will not be traced" in text


def test_a_live_eval_run_given_its_own_env_is_not_defaulted(tmp_path, monkeypatch):
    seen = _seen_endpoints(monkeypatch)
    _eval_run_stderr(tmp_path, ["--allow-live-inference"], {})
    assert seen[0][0] is None


def test_offline_eval_run_does_not_warn_about_tracing(tmp_path):
    assert "will not be traced" not in _eval_run_stderr(tmp_path, [], {})


def _issue_lens_major(tmp_path, setting):
    """A dry run whose scripted linked-issue lens reports one Major, on the
    sample PR (its body says "Fixes #7"), with the merge-base REVIEW.md's
    `review_issue_requirements:` line set to `setting`, or absent."""
    fixtures = _fixture_copy(tmp_path)
    review_md = fixtures / "source-1a2b3c4" / "REVIEW.md"
    if setting is not None:
        review_md.write_text(
            f"review_issue_requirements: {setting}\n", encoding="utf-8"
        )
    finding = json.loads((FIXTURE / "scenarios" / "blocker.json").read_text())[
        "findings"
    ]["tracing-correctness-and-invariants"][0]
    script = tmp_path / "issue-major.json"
    script.write_text(
        json.dumps(
            {
                "findings": {
                    "checking-linked-issue-requirements": [
                        {**finding, "severity": "major"}
                    ]
                },
                "unread": [],
            }
        ),
        encoding="utf-8",
    )
    return _agentic_on(
        tmp_path, fixtures, "--depth", "review", "--lens-script", str(script)
    )


@pytest.mark.parametrize(
    ("setting", "verdict", "optional"),
    [
        (None, "approve", True),
        ("optional", "approve", True),
        ("required", "approve with changes", False),
    ],
)
def test_a_linked_issue_finding_sets_the_verdict_only_when_required(
    tmp_path, setting, verdict, optional
):
    """End to end: the body closes an issue, so the lens runs; its Major is
    posted either way, and counts toward the verdict only under
    `review_issue_requirements: required`."""
    code, out, err = _issue_lens_major(tmp_path, setting)
    assert code == cli.EXIT_OK, err
    assert "checking-linked-issue-requirements" in out
    assert "rounded on its own" in out
    assert f"Verdict: {verdict}." in out
    assert ("optional: not counted toward the verdict" in out) is optional


def test_a_colon_after_the_keyword_runs_the_check_and_a_fourth_issue_is_named(
    tmp_path,
):
    """Issue #1537, end to end: the lens runs for `Fixes: #7`, and the
    issues past the bound are a note, which holds no approval back."""
    one, two = tmp_path / "one", tmp_path / "two"
    fixtures = _fixture_copy(one, body="Fixes: #7")
    _code, out, err = _agentic_on(one, fixtures, "--depth", "review")
    assert "checking-linked-issue-requirements" in out, err
    assert "a review reads" not in out
    fixtures = _fixture_copy(two, body="Fixes #7, fixes #8, fixes #9, fixes #10")
    _code, out, _err = _agentic_on(two, fixtures, "--depth", "review")
    assert "closes 1 more issue(s) than the 3 a review reads" in out


def test_off_keeps_the_linked_issue_lens_from_running(tmp_path):
    """`off` removes the lens even though the body closes an issue, and the
    scripted finding it would have reported never reaches the draft."""
    code, out, err = _issue_lens_major(tmp_path, "off")
    assert code == cli.EXIT_OK, err
    assert "rounded on its own" not in out
    assert "Verdict: approve." in out


@pytest.mark.parametrize(
    "value,tier_model,preflight_ok,overridden",
    [
        ("", None, True, False),
        ("anthropic/claude-sonnet-5.6", None, True, True),
        ("anthropic/claude-sonnet-5.6", "some/tier-model", True, False),
        ("anthropic/claude-sonnet-5.6", None, False, False),
    ],
)
def test_the_reading_pass_model_is_off_by_default_and_never_fails_a_review(
    monkeypatch, value, tier_model, preflight_ok, overridden
):
    """D1694: unset or under a model tier, nothing changes; a refused
    preflight keeps the review's model and says so."""
    asked = []

    def select(args, *rest):
        asked.append(args.model)
        if not preflight_ok:
            raise BoundaryError("no endpoint")
        made = object.__new__(cli.OpenRouterProvider)
        made.load_terms = lambda: None
        return made

    monkeypatch.setattr(cli, "_select_provider", select)
    monkeypatch.setattr(cli, "_picker_limits", lambda limits: None)
    tier = cli.TierChoice("standard", tier_model, "")
    models, chosen = cli._reading_pass(
        argparse.Namespace(model=None, openrouter_factory=None),
        {cli.ENV_READING_PASS_MODEL: value},
        tier,
        object.__new__(cli.OpenRouterProvider),
        None,
        SimpleNamespace(
            record=lambda *a, **k: None, span=lambda _name, _label, call: call()
        ),
        None,
        [],
        (cli.GENERALIST_LENS,),
    )
    assert list(models) == ([cli.GENERALIST_LENS] if overridden else [])
    assert bool(asked) == bool(value and tier_model is None)
    if not value or tier_model:
        assert chosen is tier
    else:
        assert ("runs on" if overridden else "could not use") in chosen.note


def test_a_lens_not_planned_costs_no_preflight_and_gets_no_note(monkeypatch):
    """D1694: a documentation-only change plans no line-reading lens."""
    monkeypatch.setattr(cli, "_select_provider", pytest.fail)
    tier = cli.TierChoice("standard", None, "")
    models, chosen = cli._reading_pass(
        argparse.Namespace(model=None),
        {cli.ENV_READING_PASS_MODEL: "anthropic/claude-sonnet-5.6"},
        tier,
        object.__new__(cli.OpenRouterProvider),
        None,
        None,
        None,
        [],
        ("checking-doc-claims-against-code",),
    )
    assert models == {} and chosen is tier


@pytest.mark.parametrize("served", [True, False])
def test_a_live_review_hands_the_reading_lens_its_model(tmp_path, monkeypatch, served):
    """D1694, through the command: a served model reaches `review_lenses`;
    one the catalog answers 404 for passes the key check and is dropped."""
    from atlas_reviewer.openrouter import OpenRouterProvider

    from .test_openrouter import OpenRouterFake, reply

    wanted = "anthropic/claude-typo-9"

    class Live(OpenRouterProvider):
        def load_terms(self):
            if served:
                return None
            return super().load_terms()

        def complete(self, prompt):
            return '{"lenses": ["reviewing-test-quality"]}'

    class Reached(BaseException):
        pass

    seen = {}

    def review_lenses(*args, **kwargs):
        seen.update(kwargs)
        for lens, factory in kwargs["lens_models"].items():
            seen[lens] = factory()
        raise Reached

    built = []

    def lens_model(provider, limits):
        built.append(provider.model_id)
        return object()

    monkeypatch.setattr(
        cli, "AppInstallationTokens",
        lambda transport, clock, **kw: type("T", (), {"secrets": lambda self: ()})(),
    )  # fmt: skip
    monkeypatch.setattr(
        cli, "GitHubClient", lambda transport, t: FixtureGitHub(FIXTURE)
    )
    monkeypatch.setattr(cli, "review_lenses", review_lenses)
    monkeypatch.setattr(cli, "_live_lens_model", lens_model)
    fake = OpenRouterFake(model=reply({}, status=404))
    with pytest.raises(Reached):
        cli.main(
            ["--state-dir", str(tmp_path), "agentic-review", "--event", EVENT,
             "--provider", "openrouter", "--allow-live-inference", "--depth",
             "review"],
            env={**APP_ENV, cli.ENV_OPENROUTER_KEY: "sk-or-v1-x",
                 cli.ENV_READING_PASS_MODEL: wanted},
            out=io.StringIO(), err=io.StringIO(),
            sprites_factory=scripted_sprites,
            openrouter_factory=lambda key, limits: Live(fake, key, limits=limits),
        )  # fmt: skip
    assert list(seen["lens_models"]) == ([cli.GENERALIST_LENS] if served else [])
    assert (wanted in built) is served


@pytest.mark.parametrize(
    ("rooms", "fit"),
    [((900, 400), 400), ((400, 900), 400), ((None, 400), 400), ((None, None), None)],
)
def test_shared_context_fits_the_smallest_model_that_gets_it(monkeypatch, rooms, fit):
    """D1694: the reading-pass model is sent the same blocks as the rest."""
    monkeypatch.setattr(cli, "_input_room_chars", lambda _limits, model, *a: model)
    assert cli._shared_context_room(None, rooms, None, None, "") == fit


def test_the_usage_guard_holds_a_call_to_its_own_models_route(tmp_path):
    """D1694: two models can be pinned differently, and a provider made
    later (even one whose preflight failed) must not decide for both."""
    from atlas_reviewer.call_facts import CallFacts, ServedCall

    def provider(model, names):
        return SimpleNamespace(
            model_id=model,
            route_slugs=lambda: (model,),
            served_slugs=lambda served: ("x",) if served in names else (),
        )

    run = SimpleNamespace(
        off_route=[], credentials=SimpleNamespace(scrub=lambda text: text)
    )
    sink = cli._usage_log_sink(
        argparse.Namespace(usage_log=str(tmp_path / "calls.jsonl")),
        run,
        [provider("v/standard", {"Google"}), provider("v/reading", {"Bedrock"})],
    )

    def call(model, served):
        facts = CallFacts(model=model, provider=served)
        return ServedCall("merge", 0, 1.0, Decimal("0.01"), None, facts)

    sink(call("v/standard", "Google"))
    sink(call("v/reading", "Bedrock"))
    assert run.off_route == []
    sink(call("v/standard", "Bedrock"))
    sink(call("v/reading", "Google"))
    assert len(run.off_route) == 2
