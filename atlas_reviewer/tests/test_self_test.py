# SPDX-License-Identifier: MIT
"""The service's periodic self-test: the CLI sequence, its result line,
the schedule's state, and what `/status` shows."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from atlas_reviewer import cli
from atlas_reviewer.fakes import ExecRule, FakeSprites
from atlas_reviewer.ports import (
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    KeyRefusedError,
)
from atlas_reviewer.pricing import PricingUnknownError
from atlas_reviewer.self_test import (
    RESULT_PREFIX,
    SelfTest,
    first_delay_from,
    interval_from,
    parse_result,
    self_test_argv,
)
from atlas_reviewer.service import Board, ServiceConfig, config_from_env, status_body
from atlas_reviewer.telemetry import ERROR, OK, Telemetry

from .helpers import FakeClock

AT = "2026-12-10T20:00:00Z"
HELD = ExecRule(
    "atlas-egress",
    "atlas-egress:1.1.1.1:443:tried:refused:0\n"
    "atlas-egress:example.com:443:tried:unresolved:0",
    0,
)
OPEN = ExecRule(
    "atlas-egress",
    "atlas-egress:1.1.1.1:443:tried:connected:0\n"
    "atlas-egress:example.com:443:tried:unresolved:0",
    0,
)


def _cli_self_test(
    tmp_path: Path, api: FakeSprites, env=None, openrouter=None
) -> tuple[int, dict[str, object]]:
    out = io.StringIO()
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path),
            "probe-runner",
            "--sequence",
            "self-test",
            "--deadline-seconds",
            "60",
        ],
        env=env or {},
        out=out,
        err=io.StringIO(),
        sprites_factory=lambda env: api,
        openrouter_factory=openrouter,
    )
    (line,) = [
        line for line in out.getvalue().splitlines() if line.startswith(RESULT_PREFIX)
    ]
    return code, json.loads(line[len(RESULT_PREFIX) :])


def test_a_held_lockdown_passes_and_destroys_its_runner(tmp_path, monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)
    api = FakeSprites(rules=(HELD,))
    code, result = _cli_self_test(tmp_path, api)
    assert code == cli.EXIT_OK
    assert result == {
        "ok": True,
        "runner": "completed",
        "failure": "",
        "step": "",
        "egress": "held",
        "model": "skipped",
    }
    assert api.live_names() == ()


def test_an_open_lockdown_fails_with_its_label_and_no_guest_text(tmp_path, monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)
    api = FakeSprites(rules=(OPEN,))
    code, result = _cli_self_test(tmp_path, api)
    assert code == cli.EXIT_BOUNDARY
    assert result["ok"] is False
    assert result["failure"] == "egress-not-enforced"
    assert result["egress"] == "not run"
    assert "1.1.1.1" not in json.dumps(result)
    assert api.live_names() == ()


class _Provider:
    def __init__(self, refuse: BaseException | None = None) -> None:
        self.refuse = refuse
        self.completions = 0

    def configure(self, route):
        self.route = route

    def preflight(self):
        if self.refuse is not None:
            raise self.refuse

    def load_terms(self):
        return None

    def complete(self, *args, **kwargs):  # pragma: no cover - must not run
        self.completions += 1


@pytest.mark.parametrize(
    "refuse,label,ok",
    [
        (None, "ok", True),
        (
            PricingUnknownError("the OpenRouter key has no credit remaining"),
            "refused",
            False,
        ),
        (BoundaryError("HTTP 503 from /key"), "unreachable", False),
    ],
)
def test_the_model_check_bills_nothing_and_labels_its_outcome(
    tmp_path, monkeypatch, refuse, label, ok
):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)
    provider = _Provider(refuse)
    code, result = _cli_self_test(
        tmp_path,
        FakeSprites(rules=(HELD,)),
        env={"ATLAS_OPENROUTER_API_KEY": "sk-or-v1-test"},
        openrouter=lambda key, limits: provider,
    )
    assert result["model"] == label
    assert result["ok"] is ok
    assert (code == cli.EXIT_OK) is ok
    assert provider.completions == 0
    assert "503" not in json.dumps(result)


def test_a_read_back_that_is_not_deny_all_fails_at_its_step(tmp_path, monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)
    api = FakeSprites(rules=(HELD,), policy_read_back={"rules": []})
    code, result = _cli_self_test(tmp_path, api)
    assert code == cli.EXIT_BOUNDARY
    assert result["failure"] == "egress-not-enforced"
    assert result["step"] == "egress / read back"


def test_the_result_line_is_read_as_fixed_labels():
    line = RESULT_PREFIX + json.dumps(
        {"ok": True, "runner": "completed", "egress": "held", "model": "ok", "x": "y"}
    )
    result = parse_result(f"noise\n{line}\nmore noise\n", AT)
    assert result.ok and result.egress == "held" and result.model == "ok"
    assert result.as_status() == {
        "ok": True,
        "at": AT,
        "runner": "completed",
        "egress": "held",
        "model": "ok",
    }


@pytest.mark.parametrize(
    "stdout",
    ["", "self-test: not json", "self-test: [1]", 'self-test: {"ok": "yes"}'],
)
def test_an_unreadable_result_is_never_a_pass(stdout):
    result = parse_result(stdout, AT)
    assert result.ok is False
    if "ok" not in stdout:
        assert result.failure == "no-result"


class _Children:
    def __init__(self, *answers: tuple[int | None, str]) -> None:
        self.answers = list(answers)
        self.argv: list[list[str]] = []

    def __call__(self, argv, env):
        self.argv.append(argv)
        return self.answers.pop(0)


def _monitor(tmp_path: Path, children: _Children, busy: bool = False):
    telemetry = Telemetry(FakeClock())
    monitor = SelfTest(
        tmp_path / "self-test",
        {"ATLAS_SPRITES_TOKEN": "t"},
        telemetry,
        lambda: busy,
        interval_s=60,
        first_delay_s=0,
        run_child=children,
        now=lambda: AT,
    )
    return monitor, telemetry


def _line(**labels: object) -> str:
    return RESULT_PREFIX + json.dumps(labels)


def test_the_monitor_keeps_the_last_result_for_status(tmp_path):
    children = _Children(
        (0, _line(ok=True, runner="completed", egress="held", model="ok")),
        (3, _line(ok=False, runner="failed", failure="egress-not-enforced")),
    )
    monitor, telemetry = _monitor(tmp_path, children)
    assert monitor.status() == {"state": "never-run"}
    monitor.run_once()
    assert monitor.status()["state"] == "ok"
    monitor.run_once()
    assert monitor.status() == {
        "state": "failed",
        "ok": False,
        "at": AT,
        "runner": "failed",
        "failure": "egress-not-enforced",
    }
    results = [e for e in telemetry.events if e.step == "result"]
    assert [e.status for e in results] == [OK, ERROR]
    assert results[-1].fields["failure"] == "egress-not-enforced"
    assert children.argv[0] == self_test_argv(tmp_path / "self-test")


def test_a_timeout_or_a_lying_exit_code_is_a_failure(tmp_path):
    monitor, _ = _monitor(
        tmp_path,
        _Children((None, ""), (3, _line(ok=True, runner="completed"))),
    )
    assert monitor.run_once().failure == "timeout"
    assert monitor.run_once().failure == "exit-code"


def test_a_review_in_flight_defers_the_self_test(tmp_path):
    children = _Children()
    monitor, telemetry = _monitor(tmp_path, children, busy=True)
    assert monitor.run_once() is None
    assert children.argv == []
    assert monitor.status() == {"state": "never-run"}
    assert any(e.step == "skipped" for e in telemetry.events)


def test_a_launch_failure_is_recorded_not_raised(tmp_path):
    def broken(argv, env):
        raise OSError("no python")

    telemetry = Telemetry(FakeClock())
    monitor = SelfTest(
        tmp_path, {}, telemetry, lambda: False, run_child=broken, now=lambda: AT
    )
    assert monitor.run_once().failure == "launch-failed"
    assert any(e.step == "launch failed" for e in telemetry.events)


def test_the_schedule_reads_and_validates_its_settings():
    assert interval_from({}) == 6 * 3600
    assert interval_from({"ATLAS_SELF_TEST_INTERVAL_S": "0"}) == 0
    assert first_delay_from({"ATLAS_SELF_TEST_FIRST_DELAY_S": "5"}) == 5
    for bad in ("soon", "-1", "nan", "inf"):
        with pytest.raises(ValueError, match="ATLAS_SELF_TEST_INTERVAL_S"):
            interval_from({"ATLAS_SELF_TEST_INTERVAL_S": bad})


def test_an_interval_of_zero_turns_it_off(tmp_path):
    monitor, _ = _monitor(tmp_path, _Children())
    monitor.interval_s = 0
    assert monitor.status() == {"state": "off"}
    monitor.start()
    assert monitor._thread is None


def test_status_carries_the_self_test_when_the_service_runs_one(tmp_path):
    board = Board(tmp_path / "queue.json")
    assert "self_test" not in json.loads(status_body(board, None))
    monitor, _ = _monitor(tmp_path, _Children())
    body = json.loads(status_body(board, None, monitor))
    assert body["self_test"] == {"state": "never-run"}


def test_the_env_config_turns_it_on_and_a_bad_value_stops_boot():
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": "s" * 32,
        "ATLAS_REVIEW_REPOS": "o/r",
        "ATLAS_SERVICE_PROVIDER": "offline",
    }
    config = config_from_env(env)
    assert config.self_test_interval_s == 6 * 3600
    assert ServiceConfig("s" * 32, frozenset({"o/r"})).self_test_interval_s == 0
    from atlas_reviewer.service import ServiceError

    with pytest.raises(ServiceError, match="ATLAS_SELF_TEST_INTERVAL_S"):
        config_from_env({**env, "ATLAS_SELF_TEST_INTERVAL_S": "later"})


def test_a_self_test_in_flight_keeps_the_service_from_reading_idle(tmp_path):
    board = Board(tmp_path / "queue.json")
    seen: list[bool] = []
    monitor = None

    def child(argv, env):
        seen.append(json.loads(status_body(board, None, monitor))["idle"])
        return 0, _line(ok=True, runner="completed", egress="held", model="ok")

    monitor, _ = _monitor(tmp_path, _Children())
    monitor._run_child = child
    monitor.run_once()
    assert seen == [False]
    assert json.loads(status_body(board, None, monitor))["idle"] is True


def test_a_stop_terminates_the_child_in_flight(tmp_path):
    import sys
    import threading
    import time

    monitor = SelfTest(tmp_path, {}, Telemetry(FakeClock()), lambda: False)
    answer: list[tuple[int | None, str]] = []
    worker = threading.Thread(
        target=lambda: answer.append(
            monitor._launch([sys.executable, "-c", "import time; time.sleep(60)"], {})
        )
    )
    started = time.monotonic()
    worker.start()
    deadline = time.monotonic() + 10
    while monitor._proc is None and time.monotonic() < deadline:
        time.sleep(0.01)
    monitor.stop()
    worker.join(timeout=10)
    assert answer == [(None, "")]
    assert time.monotonic() - started < 30


def test_a_finished_child_returns_its_code_and_stdout(tmp_path):
    import sys

    monitor = SelfTest(tmp_path, {}, Telemetry(FakeClock()), lambda: False)
    code, out = monitor._launch(
        [sys.executable, "-c", "print('self-test: {}'); raise SystemExit(3)"], {}
    )
    assert (code, out.strip()) == (3, "self-test: {}")


def _sources_env(**keys: str) -> dict[str, str]:
    sources = [
        {
            "name": name,
            "key_env": f"ATLAS_FUNDING_{name.upper()}",
            "providers": ["anthropic"],
            "require_zdr": False,
            "model_filter": "anthropic/*",
            "key_ceiling_usd": 600,
            "byok": True,
        }
        for name in keys
    ]
    env = {"ATLAS_FUNDING_SOURCES": json.dumps(sources)}
    env.update({f"ATLAS_FUNDING_{name.upper()}": key for name, key in keys.items()})
    return env


def test_the_service_hands_the_child_every_source_key_in_order():
    from atlas_reviewer.funding import self_test_key_document

    env = _sources_env(a="sk-or-aaaaaaaa", b="sk-or-bbbbbbbb")
    assert json.loads(self_test_key_document(env)) == [
        {"kind": "openrouter", "key": "sk-or-aaaaaaaa"},
        {"kind": "openrouter", "key": "sk-or-bbbbbbbb"},
    ]
    assert self_test_key_document({}) == ""
    assert self_test_key_document({"ATLAS_FUNDING_SOURCES": "not json"}) == ""
    assert self_test_key_document(_sources_env(a="")) == ""


def test_a_dead_fallback_key_fails_the_model_check(tmp_path, monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)
    live, dead = _Provider(), _Provider(PricingUnknownError("HTTP 401"))
    by_key = {"sk-or-live": live, "sk-or-dead": dead}
    env = {
        "ATLAS_SELF_TEST_MODEL_KEYS": json.dumps(
            [
                {"kind": "openrouter", "key": "sk-or-live"},
                {"kind": "openrouter", "key": "sk-or-dead"},
            ]
        ),
        # The single key is ignored once sources are handed over.
        "ATLAS_OPENROUTER_API_KEY": "sk-or-live",
    }
    _code, result = _cli_self_test(
        tmp_path,
        FakeSprites(rules=(HELD,)),
        env=env,
        openrouter=lambda key, limits: by_key[key],
    )
    assert result["model"] == "refused"
    assert result["ok"] is False
    assert "sk-or-dead" not in json.dumps(result)


@pytest.mark.parametrize(
    "outcome,label",
    [
        (None, "ok"),
        (KeyRefusedError("x", review_error=KEY_OUT_OF_CREDIT), "ok"),
        (KeyRefusedError("x", review_error=KEY_AUTH_REFUSED), "refused"),
        (BoundaryError("HTTP 503"), "unreachable"),
    ],
)
def test_a_go_key_is_refused_only_when_its_key_is(
    tmp_path, monkeypatch, outcome, label
):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)

    def probe(key: str) -> None:
        if outcome is not None:
            raise outcome

    monkeypatch.setattr(cli, "go_usage_probe", probe)
    env = {
        "ATLAS_SELF_TEST_MODEL_KEYS": json.dumps([{"kind": "opencode-go", "key": "k"}])
    }
    _code, result = _cli_self_test(tmp_path, FakeSprites(rules=(HELD,)), env=env)
    assert result["model"] == label


def test_an_unreadable_key_document_is_unreachable_not_a_crash(tmp_path, monkeypatch):
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda _s: None)
    _code, result = _cli_self_test(
        tmp_path,
        FakeSprites(rules=(HELD,)),
        env={"ATLAS_SELF_TEST_MODEL_KEYS": "{not a list"},
    )
    assert result["model"] == "unreachable"
