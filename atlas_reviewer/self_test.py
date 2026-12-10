# SPDX-License-Identifier: MIT
"""The service's periodic self-test, shown on `/status` (D1216).

`/health` says the process is up, and `/status` (#1142) says whether a
deploy would throw work away. Neither says whether a review *could* run:
from Dec 9 every lens on #1093 was refused because the runner's deny-all
egress check failed, and nothing between reviews noticed. This module
runs the review path's own preconditions on a schedule -- a fresh
disposable Sprite through the review's provisioning and the deny-all
flip, the behavioral egress proof on it, and the model route's no-cost
preflight -- as a child `probe-runner --sequence self-test`, the same
way the service runs a review child, and keeps the last result for
`/status` and the service log.

The result is fixed labels only (`ok`, the runner's status, a failure's
`skip_causes` label and controller span name, the egress and model
verdict classes) and a UTC time: `/status` needs no signature, so no
error text, repository or pull request reaches it. The failure's own
text stays in the child's telemetry and the service log.

A run does not start while a review is in flight, and is retried a few
minutes later: the self-test would compete for the same Sprite slots,
and a review in flight is itself the evidence it collects. This is a
check at start, not exclusion: a review admitted while a self-test runs
proceeds, and the two share the org's slots for those few minutes.

A service stop terminates a self-test child in flight the way a review
child is stopped (SIGTERM, which the child turns into an unwind that
destroys its Sprite, then a kill after the cleanup budget), so a plain
restart does not leave its runner behind.
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from atlas_reviewer.service_run import CLEANUP_WAIT_S
from atlas_reviewer.telemetry import ERROR, OK, Telemetry

ENV_INTERVAL_S = "ATLAS_SELF_TEST_INTERVAL_S"
ENV_FIRST_DELAY_S = "ATLAS_SELF_TEST_FIRST_DELAY_S"
DEFAULT_INTERVAL_S = 6 * 3600.0
DEFAULT_FIRST_DELAY_S = 120.0
BUSY_RETRY_S = 300.0
RUNNER_DEADLINE_S = 300.0
CHILD_TIMEOUT_S = RUNNER_DEADLINE_S + 120.0
RESULT_PREFIX = "self-test: "
_LABEL_CHARS = 80
_LABELS = ("runner", "failure", "step", "egress", "model")


@dataclass(frozen=True)
class SelfTestResult:
    ok: bool
    at: str
    runner: str = ""
    failure: str = ""
    step: str = ""
    egress: str = ""
    model: str = ""

    def as_status(self) -> dict[str, str | bool]:
        body: dict[str, str | bool] = {"ok": self.ok, "at": self.at}
        for key in _LABELS:
            value = getattr(self, key)
            if value:
                body[key] = value
        return body


def parse_result(stdout: str, at: str) -> SelfTestResult:
    """The child's result line, each label kept only when it is a string
    and cut to a fixed length. A child that printed no readable line is a
    failed self-test labelled `no-result`, never a pass."""
    for line in reversed(stdout.splitlines()):
        if not line.startswith(RESULT_PREFIX):
            continue
        try:
            raw = json.loads(line[len(RESULT_PREFIX) :])
        except ValueError:
            break
        if not isinstance(raw, dict):
            break
        labels = {
            key: raw[key][:_LABEL_CHARS]
            for key in _LABELS
            if isinstance(raw.get(key), str)
        }
        return SelfTestResult(ok=raw.get("ok") is True, at=at, **labels)
    return SelfTestResult(ok=False, at=at, failure="no-result")


def self_test_argv(state_dir: Path) -> list[str]:
    """The child command: its own state directory, so its runner ledger
    and review lock never touch a review's, and the volume keeps the
    ledger for the sweep."""
    return [
        sys.executable,
        "-m",
        "atlas_reviewer",
        "--state-dir",
        str(state_dir),
        "probe-runner",
        "--sequence",
        "self-test",
        "--deadline-seconds",
        f"{RUNNER_DEADLINE_S:.0f}",
    ]


Launch = Callable[[list[str], Mapping[str, str]], tuple[int | None, str]]
_KILL_WAIT_S = 5.0


def interval_from(env: Mapping[str, str]) -> float:
    """The schedule's period in seconds: `ATLAS_SELF_TEST_INTERVAL_S`, 6
    hours by default; 0 turns the self-test off. A value that is not a
    non-negative number is refused at boot."""
    return _seconds(env, ENV_INTERVAL_S, DEFAULT_INTERVAL_S)


def first_delay_from(env: Mapping[str, str]) -> float:
    return _seconds(env, ENV_FIRST_DELAY_S, DEFAULT_FIRST_DELAY_S)


def _seconds(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number of seconds, not {raw!r}") from None
    if not value >= 0 or value == float("inf"):
        raise ValueError(f"{name} must be a non-negative number of seconds")
    return value


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SelfTest:
    """The schedule, the last result and the thread that runs it. `busy`
    says whether a review is in flight; `child_env` builds the child's
    environment the way a review child's is built."""

    def __init__(
        self,
        state_dir: Path,
        child_env: Mapping[str, str],
        telemetry: Telemetry,
        busy: Callable[[], bool],
        *,
        interval_s: float = DEFAULT_INTERVAL_S,
        first_delay_s: float = DEFAULT_FIRST_DELAY_S,
        run_child: Launch | None = None,
        now: Callable[[], str] = _now,
    ) -> None:
        self._state_dir = state_dir
        self._env = dict(child_env)
        self._telemetry = telemetry
        self._busy = busy
        self.interval_s = interval_s
        self.first_delay_s = first_delay_s
        self._run_child = run_child or self._launch
        self._now = now
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._last: SelfTestResult | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = threading.Event()

    @property
    def running(self) -> bool:
        """True while a self-test child is out: `/status` then reports
        the service not idle, so a deploy's `wait-idle` waits for it and
        no self-test Sprite is cut off mid-run."""
        return self._running.is_set()

    @property
    def enabled(self) -> bool:
        return self.interval_s > 0

    def status(self) -> dict[str, str | bool]:
        """The `/status` view: `never-run` until the first result, then
        the last result's labels and time."""
        if not self.enabled:
            return {"state": "off"}
        with self._lock:
            last = self._last
        if last is None:
            return {"state": "never-run"}
        return {"state": "ok" if last.ok else "failed", **last.as_status()}

    def run_once(self) -> SelfTestResult | None:
        """One self-test, unless a review is in flight (None then)."""
        if self._busy():
            self._telemetry.record("self-test", "skipped", {"why": "review in flight"})
            return None
        at = self._now()
        launched = True
        self._running.set()
        try:
            code, stdout = self._run_child(self_test_argv(self._state_dir), self._env)
        except OSError as exc:
            launched, code, stdout = False, None, ""
            self._telemetry.record(
                "self-test", "launch failed", status=ERROR, error=str(exc)
            )
        finally:
            self._running.clear()
        result = parse_result(stdout, at)
        if not launched:
            result = SelfTestResult(ok=False, at=at, failure="launch-failed")
        elif code is None and result.failure == "no-result":
            result = SelfTestResult(ok=False, at=at, failure="timeout")
        elif code not in (0, None) and result.ok:
            # A child that says ok but exits non-zero is not a pass.
            result = SelfTestResult(ok=False, at=at, failure="exit-code")
        with self._lock:
            self._last = result
        fields: dict[str, str | int] = {
            k: v for k, v in result.as_status().items() if isinstance(v, str)
        }
        if code is not None:
            fields["exit"] = code
        self._telemetry.record(
            "self-test",
            "result",
            fields,
            status=OK if result.ok else ERROR,
            error="" if result.ok else "the service self-test failed",
        )
        return result

    def start(self) -> None:
        if not self.enabled or self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._loop, name="atlas-self-test", daemon=True
        )
        self._thread.start()

    def _launch(
        self, argv: list[str], env: Mapping[str, str]
    ) -> tuple[int | None, str]:
        """Run the child to completion under `CHILD_TIMEOUT_S`: its exit
        code (None on a timeout or a stop) and its stdout. Stderr is
        dropped: the child's telemetry goes to its own events file and
        the service log keeps the result. The handle is kept so `stop`
        can end it."""
        proc = subprocess.Popen(
            argv,
            env=dict(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        with self._lock:
            self._proc = proc
        try:
            out, _ = proc.communicate(timeout=CHILD_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            _terminate(proc)
            return None, ""
        finally:
            with self._lock:
                self._proc = None
        if self._stop.is_set():
            return None, ""
        return proc.returncode, out.decode("utf-8", errors="replace")

    def stop(self) -> None:
        """End the schedule and any child in flight: SIGTERM, which the
        child turns into an unwind that destroys its Sprite, then a kill
        once the cleanup budget runs out."""
        self._stop.set()
        with self._lock:
            proc = self._proc
        if proc is not None:
            _terminate(proc)

    def _loop(self) -> None:
        wait = self.first_delay_s
        while not self._stop.wait(wait):
            try:
                result = self.run_once()
            except Exception as exc:  # noqa: BLE001 -- the self-test must never kill the service
                self._telemetry.record(
                    "self-test", "crashed", status=ERROR, error=repr(exc)
                )
                result = None
            wait = self.interval_s if result is not None else BUSY_RETRY_S


def _terminate(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=CLEANUP_WAIT_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=_KILL_WAIT_S)
