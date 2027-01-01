# SPDX-License-Identifier: MIT
# tooling/reviewer_deploy.py
"""Deploy the reviewer's two Fly apps, one commit at a time (D1261).

`.github/workflows/deploy-reviewer.yml` runs this after CI passes on a
push to main, on an hourly catch-up, and by hand. The workflow's
concurrency group means two runs never overlap; this script adds the
rest of what a safe deploy needs:

1. **Decide.** The target is a commit, released under the image label
   `main-<sha8>`. Nothing is deployed when both apps already run it, when
   a newer commit is already live (a late run must never roll main back),
   or when nothing the image is built from changed since the live commit
   (the `COPY` sources in the Dockerfile, the Dockerfile, `.dockerignore`
   and the two fly configs; of these skips `--force` waives only the
   last). A release that failed before is not deployed again either: the
   run ends as `blocked` until a commit changes the image or somebody uses
   `--force`. What is live is still checked healthy each time, and a
   failure there fails the run. An app running mixed images or none has
   nothing single to roll back to, so the run ends as `blocked`, forced or
   not.
2. **Lock.** A release still in progress on either app (a deploy started
   by hand, outside the workflow) is waited out.
3. **Drain.** The deploy starts only once the service's `/status` says
   `idle` and no worker Machine is running. A service that stays busy
   past the wait is not interrupted: the run ends as `deferred`, and the
   next catch-up tries again. Nothing fences new claims, so the workers
   are checked once more right before they are replaced; a review that
   starts during the worker deploy itself can still be cut short. A service whose status cannot be read has
   no review to lose, so the deploy goes on (as `wait-idle` does).
4. **Workers, then service.** Workers first, so a review that starts in
   the gap runs on a new worker and the service's own `release_command`
   (`wait-idle`) waits for it, rather than a worker deploy killing it.
5. **Verify.** Every worker Machine carries the new image and none
   failed. The service Machine is `started` on the new image with its
   checks passing, and `/health` answers 200 several times in a row. A
   service Machine left stopped (seen 2026-12-12, after two deploys
   overlapped) is started once before the check counts as failed.
6. **Roll back.** A failed deploy or check puts both apps back on the
   images they ran before, with the fly configs they were deployed
   with (Fly's own copy, else the file at the live image's commit; with
   neither the run ends as `blocked` before changing anything, forced or
   not),
   verifies both, and
   fails the run.

A failed fly read (the Machines, the releases, the saved config) is tried
again a few times before it counts, so one lost answer is not taken for a
bad release. A refused token is not retried. Commands that change
something (`deploy`, `machine start`) are never repeated this way.

Exit 0: deployed, skipped, or deferred, which clears by itself (the
summary says which). Exit 1: a person must look: the deploy failed (rolled
back or not; the log says), the live release is unhealthy, or the run is
blocked until somebody repairs the live state by hand. Exit 2: bad
arguments or an unreadable repository.

Each failed release is remembered in the file that
`REVIEWER_DEPLOY_FAILED_FILE` names, which the workflow keeps from run to
run; without the variable nothing is remembered. A run that sees such a
release live and healthy on both apps, because it deployed it or found it
there, takes it out of the file again.

The fly tokens come from the environment: `FLY_DEPLOY_TOKEN_SERVICE` and
`FLY_DEPLOY_TOKEN_WORKERS`, each scoped to its own app
(`fly tokens create deploy -a <app>`). With either missing the run is
`skipped`, so main is never red because a secret is not set yet.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tooling.git_env import git_env

ROOT = Path(__file__).resolve().parent.parent

SERVICE_APP = "atlas-reviewer-service"
WORKERS_APP = "atlas-reviewer-workers"
SERVICE_CONFIG = "fly.service.toml"
WORKERS_CONFIG = "fly.workers.toml"
# The file that holds the commits of the releases that failed, one a line.
FAILED_FILE_ENV = "REVIEWER_DEPLOY_FAILED_FILE"
SERVICE_URL = "https://atlas-reviewer-service.fly.dev"
TOKEN_ENV = {
    SERVICE_APP: "FLY_DEPLOY_TOKEN_SERVICE",
    WORKERS_APP: "FLY_DEPLOY_TOKEN_WORKERS",
}

# Outside the Dockerfile's COPY lines, these change what a release runs.
_EXTRA_IMAGE_INPUTS = ("Dockerfile", ".dockerignore", SERVICE_CONFIG, WORKERS_CONFIG)
_ACTIVE_RELEASE_STATUSES = frozenset({"pending", "running", "in_progress", "started"})
_LABEL_RE = re.compile(r":main-([0-9a-f]{8})$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

DEFAULT_IDLE_WAIT_S = 2400.0
DEFAULT_LOCK_WAIT_S = 1800.0
POLL_S = 15.0
HEALTH_PASSES = 3
HEALTH_ATTEMPTS = 12
HEALTH_GAP_S = 10.0
_STATUS_READ_ATTEMPTS = 3
_HTTP_TIMEOUT_S = 10.0
# The waits between tries of one fly read: four tries in all.
READ_RETRY_DELAYS_S = (2.0, 5.0, 10.0)
# What fly says when it refuses the token. Trying again cannot help, and
# the message is what tells a person to renew it.
_AUTH_ERROR_RE = re.compile(
    r"unauthori[sz]ed|not authori[sz]ed|unauthenticated|not authenticated"
    r"|must be authenticated|no access token|(?:invalid|expired)[^\n]{0,20} token"
    r"|token[^\n]{0,40}(?:invalid|expired)",
    re.IGNORECASE,
)


class DeployError(Exception):
    """A fly or git call failed, or the live state could not be read."""


class UnreadableError(DeployError):
    """A fly read kept failing. It says nothing about the release itself."""


@dataclass(frozen=True)
class AppState:
    """What one app runs now: each Machine's id, state and image."""

    app: str
    machines: tuple[tuple[str, str, str, bool], ...]  # id, state, image, checks ok
    release_in_progress: bool

    def images(self) -> set[str]:
        return {image for _, _, image, _ in self.machines}

    def image(self) -> str | None:
        """The image every Machine runs, or None when they differ or
        there are none."""
        images = self.images()
        return images.pop() if len(images) == 1 else None


@dataclass
class Report:
    outcome: str = ""
    lines: list[str] = field(default_factory=list)
    release_failed: bool = False
    # The commit this run saw live and healthy on both apps, if it knows it.
    healthy: str | None = None

    def log(self, line: str) -> None:
        self.lines.append(line)
        print(f"reviewer-deploy: {line}", file=sys.stderr, flush=True)


Runner = Callable[[Sequence[str], dict[str, str] | None], str]


def run(argv: Sequence[str], env: dict[str, str] | None = None) -> str:
    """Run a command; its stdout. A non-zero exit is a DeployError that
    carries the command's last lines of output (never its environment)."""
    # A git command names this checkout (`cwd=ROOT`), so it runs without the
    # caller's repository-location variables (D1651): an inherited GIT_DIR
    # would point it at another repository.
    if argv and argv[0] == "git":
        merged: dict[str, str] | None = {**git_env(), **(env or {})}
    else:
        merged = {**os.environ, **env} if env else None
    # Bytes, decoded without newline translation: text mode would turn a
    # `\r\n` inside a path from `git diff -z` into `\n`.
    proc = subprocess.run(
        list(argv), capture_output=True, env=merged, cwd=ROOT, check=False
    )
    stdout = proc.stdout.decode("utf-8", "surrogateescape")
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", "replace")
        tail = "\n".join((stdout + stderr).strip().splitlines()[-15:])
        raise DeployError(
            f"`{' '.join(argv[:3])} ...` exited {proc.returncode}:\n{tail}"
        )
    return stdout


# --- what the image is built from -------------------------------------------------


def image_inputs(dockerfile: str) -> list[str]:
    """The path patterns a release depends on: every COPY source in the
    Dockerfile, plus the Dockerfile and both fly configs."""
    patterns: list[str] = list(_EXTRA_IMAGE_INPUTS)
    for raw in dockerfile.splitlines():
        words = raw.split()
        if not words or words[0].upper() != "COPY":
            continue
        sources = [w for w in words[1:-1] if not w.startswith("--")]
        patterns.extend(s.rstrip("/") for s in sources)
    return patterns


def touches_image(paths: Sequence[str], patterns: Sequence[str]) -> list[str]:
    """The changed paths a release is built from. A pattern matches
    itself, anything under it as a directory, or a glob (`*` within one
    path segment, as COPY's own matching)."""
    return [path for path in paths if any(_matches(path, p) for p in patterns)]


def _matches(path: str, pattern: str) -> bool:
    if path == pattern or path.startswith(pattern + "/"):
        return True
    return any(c in pattern for c in "*?[") and _glob_match(path, pattern)


def _glob_match(path: str, pattern: str) -> bool:
    if path.count("/") != pattern.count("/"):
        return False
    return all(
        fnmatch.fnmatchcase(p, q) for p, q in zip(path.split("/"), pattern.split("/"))
    )


def label_for(sha: str) -> str:
    return f"main-{sha[:8]}"


def runs_label(image: str, label: str) -> bool:
    """Whether the image reference is tagged `label`."""
    return image.endswith(":" + label)


def sha8_of(image: str | None) -> str | None:
    """The commit prefix in a `...:main-<sha8>` image, or None."""
    if not image:
        return None
    match = _LABEL_RE.search(image)
    return match.group(1) if match else None


def tag_of(image: str | None) -> str:
    """The tag (or digest) that ends an image reference; "" without one."""
    return (image or "").rpartition(":")[2]


# --- reading the live state -------------------------------------------------------


class Fly:
    def __init__(
        self,
        runner: Runner,
        binary: str,
        tokens: dict[str, str],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._run = runner
        self._bin = binary
        self._tokens = tokens
        self._sleep = sleep

    def _call(self, app: str, *args: str) -> str:
        return self._run([self._bin, *args], {"FLY_API_TOKEN": self._tokens[app]})

    def _read(self, app: str, *args: str, as_json: bool = True) -> Any:
        """A call that changes nothing, tried again after a failure:
        UnreadableError once every try failed, but a refused token is a
        plain DeployError at once."""
        delays = iter(READ_RETRY_DELAYS_S)
        while True:
            cause: Exception
            try:
                out = self._call(app, *args)
                return json.loads(out) if as_json else out
            except json.JSONDecodeError as exc:
                cause = exc
                problem = "fly answered something that is not JSON"
            except DeployError as exc:
                if _AUTH_ERROR_RE.search(str(exc)):
                    raise
                cause = exc
                problem = str(exc)
            delay = next(delays, None)
            if delay is None:
                raise UnreadableError(f"{app}: {problem}") from cause
            self._sleep(delay)

    def state(self, app: str) -> AppState:
        machines = self._read(app, "machine", "list", "-a", app, "--json")
        releases = self._read(app, "releases", "-a", app, "--json")
        rows = []
        for machine in machines or []:
            checks = machine.get("checks") or []
            ok = all(c.get("status") == "passing" for c in checks)
            image = (machine.get("config") or {}).get("image", "")
            rows.append((machine["id"], machine.get("state", ""), image, ok))
        # Only the newest release: an old one left in progress must not hold
        # every later deploy. flyctl 0.5.33 leaves `InProgress` false (its
        # query does not fetch it), so `Status` is what says a release runs.
        newest = releases[0] if releases else {}
        in_progress = bool(newest.get("InProgress")) or (
            str(newest.get("Status", "")).lower() in _ACTIVE_RELEASE_STATUSES
        )
        return AppState(app, tuple(sorted(rows)), in_progress)

    def deploy(
        self,
        app: str,
        config: str,
        *,
        label: str | None = None,
        image: str | None = None,
    ) -> None:
        args = [
            "deploy",
            "-c",
            config,
            "--app",
            app,
            "--ha=false",
            "--depot=false",
            "--yes",
        ]
        args += ["--wait-timeout", "10m"]
        if image:
            args += ["--image", image]
        elif label:
            args += ["--image-label", label]
        self._call(app, *args)

    def save_config(self, app: str, path: Path) -> bool:
        """Write the app's deployed configuration to `path`; False if fly
        could not. `config save` needs the file to exist already."""
        path.touch()
        try:
            self._read(
                app, "config", "save", "-a", app, "-c", str(path), "-y", as_json=False
            )
        except DeployError:
            return False
        return path.stat().st_size > 0

    def start(self, app: str, machine_id: str) -> None:
        self._call(app, "machine", "start", machine_id, "-a", app)


class Git:
    def __init__(self, runner: Runner) -> None:
        self._run = runner

    def resolve(self, prefix: str) -> str | None:
        try:
            out = self._run(
                ["git", "rev-parse", "--verify", "--quiet", f"{prefix}^{{commit}}"],
                None,
            )
        except DeployError:
            return None
        sha = out.strip()
        return sha if _SHA_RE.match(sha) else None

    def is_ancestor(self, older: str, newer: str) -> bool:
        try:
            self._run(["git", "merge-base", "--is-ancestor", older, newer], None)
        except DeployError:
            return False
        return True

    def changed(self, base: str, head: str) -> list[str]:
        # -z: paths come out literally, with no C-style quoting of
        # non-ASCII names, which would defeat the prefix match.
        out = self._run(
            ["git", "diff", "--name-only", "--no-renames", "-z", base, head], None
        )
        return [path for path in out.split("\0") if path]

    def show(self, sha: str, path: str) -> str | None:
        """`path` as it was at `sha`, or None."""
        try:
            return self._run(["git", "show", f"{sha}:{path}"], None)
        except DeployError:
            return None


# --- the steps --------------------------------------------------------------------


DEPLOY = "deploy"
SKIP = "skip"
LIVE = "live"
HELD = "held"


def decide(
    target: str,
    states: dict[str, AppState],
    git: Git,
    patterns: Sequence[str],
    report: Report,
    *,
    force: bool = False,
) -> str:
    """DEPLOY, or one of two reasons not to: SKIP (logged why) and LIVE
    (both apps already carry the target). The caller still checks that
    what runs is healthy before it accepts either. `force` waives
    only the no-image-change skip, never the already-live or newer-live
    guards."""
    label = label_for(target)
    live = {app: s.image() for app, s in states.items()}
    if all(image and runs_label(image, label) for image in live.values()):
        report.log(f"both apps already run {label}")
        return LIVE
    service_sha8 = sha8_of(live[SERVICE_APP])
    service_sha = git.resolve(service_sha8) if service_sha8 else None
    if service_sha is None:
        report.log(
            f"the service's live commit is unknown ({live[SERVICE_APP]}); deploying"
        )
        return DEPLOY
    if service_sha != target and git.is_ancestor(target, service_sha):
        report.outcome = "skipped: a newer commit is live"
        report.log(f"{service_sha[:8]} is live and already contains {target[:8]}")
        return SKIP
    workers_sha8 = sha8_of(live[WORKERS_APP])
    if workers_sha8 != service_sha8:
        report.log(
            f"the workers run {live[WORKERS_APP]}, not the service's commit; deploying"
        )
        return DEPLOY
    hits = touches_image(git.changed(service_sha, target), patterns)
    if not hits and not force:
        report.outcome = "skipped: no image changes"
        report.log(f"nothing the image is built from changed since {service_sha[:8]}")
        return SKIP
    if hits:
        report.log(
            f"{len(hits)} image input(s) changed since {service_sha[:8]}, e.g. {hits[0]}"
        )
    else:
        report.log("no image input changed; deploying anyway (force)")
    return DEPLOY


def same_release(failed: str, target: str, git: Git, patterns: Sequence[str]) -> bool:
    """Whether `target` builds the release that failed at `failed`: nothing
    the image is built from differs between them. A commit this repository
    does not know matches nothing."""
    known = git.resolve(failed)
    return known is not None and not touches_image(git.changed(known, target), patterns)


def live_commit(states: dict[str, AppState], git: Git) -> str | None:
    """The one commit both apps run, or None."""
    shas = {sha8_of(state.image()) for state in states.values()}
    sha8 = shas.pop() if len(shas) == 1 else None
    return git.resolve(sha8) if sha8 else None


def fetch_status(url: str) -> dict[str, object]:
    with urllib.request.urlopen(url, timeout=_HTTP_TIMEOUT_S) as response:
        body = json.loads(response.read(4096).decode("utf-8"))
    if not isinstance(body, dict):
        raise TypeError("the status body is not a JSON object")
    return body


def health_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=_HTTP_TIMEOUT_S) as response:
            return bool(response.status == 200)
    except (urllib.error.URLError, OSError, ValueError):
        return False


@dataclass
class Waits:
    idle_s: float = DEFAULT_IDLE_WAIT_S
    lock_s: float = DEFAULT_LOCK_WAIT_S
    poll_s: float = POLL_S
    health_gap_s: float = HEALTH_GAP_S
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def wait_unlocked(fly: Fly, waits: Waits, report: Report) -> bool:
    """Wait out a release in progress on either app; False on timeout."""
    deadline = waits.clock() + waits.lock_s
    while True:
        busy = [
            app
            for app in (SERVICE_APP, WORKERS_APP)
            if fly.state(app).release_in_progress
        ]
        if not busy:
            return True
        if waits.clock() >= deadline:
            report.log(f"a release is still in progress on {', '.join(busy)}")
            return False
        report.log(f"waiting for the release in progress on {', '.join(busy)}")
        waits.sleep(waits.poll_s)


def wait_idle(
    fly: Fly, waits: Waits, report: Report, status: Callable[[str], dict[str, object]]
) -> bool:
    """Wait until no review runs anywhere; False if the wait ran out."""
    deadline = waits.clock() + waits.idle_s
    failures = 0
    last = ""
    while True:
        body: dict[str, object] | None
        try:
            body = status(f"{SERVICE_URL}/status")
        except Exception as exc:  # noqa: BLE001 -- every read failure counts the same
            failures += 1
            body = None
            error = type(exc).__name__
        else:
            failures = 0
        # A worker Machine that is started holds a review whatever the
        # service says, or whether it answers at all.
        running = started_workers(fly)
        if body is None and failures >= _STATUS_READ_ATTEMPTS and not running:
            report.log(
                f"the service's status is unreadable ({error}) and no worker runs; deploying"
            )
            return True
        if body is not None and body.get("idle") is True and not running:
            report.log("the service is idle and no worker is running")
            return True
        if body is not None:
            summary = (
                f"running {body.get('running', '?')}, posting {body.get('posting', '?')},"
                f" workers started {len(running)}"
            )
        else:
            summary = f"status unreadable, workers started {len(running)}"
        if summary != last:
            report.log(f"busy ({summary}); waiting")
            last = summary
        if waits.clock() >= deadline:
            return False
        waits.sleep(waits.poll_s)


def started_workers(fly: Fly) -> list[str]:
    return [m for m, st, _, _ in fly.state(WORKERS_APP).machines if st == "started"]


def wait_workers_idle(fly: Fly, waits: Waits, report: Report) -> bool:
    """Wait until no worker Machine is started; False if the wait ran out."""
    deadline = waits.clock() + waits.idle_s
    while started := started_workers(fly):
        if waits.clock() >= deadline:
            return False
        report.log(f"waiting for {len(started)} running worker(s)")
        waits.sleep(waits.poll_s)
    return True


def verify_workers(fly: Fly, label: str, report: Report) -> bool:
    """Every worker Machine carries `label` and none failed. A worker is
    stopped between reviews and has no checks (it serves nothing), so
    `stopped` is its healthy state; the service starts one per run."""
    state = fly.state(WORKERS_APP)
    bad = [
        (m, st, image)
        for m, st, image, _ in state.machines
        if not runs_label(image, label) or st in ("failed", "destroyed", "replacing")
    ]
    if not state.machines:
        report.log("the worker app has no Machines")
        return False
    for m, st, image in bad:
        report.log(f"worker {m} is {st} on {image}")
    return not bad


def verify_service(
    fly: Fly, label: str, waits: Waits, report: Report, health: Callable[[str], bool]
) -> bool:
    started_once = False
    for _ in range(HEALTH_ATTEMPTS):
        state = fly.state(SERVICE_APP)
        on_label = [m for m in state.machines if runs_label(m[2], label)]
        if not state.machines or len(on_label) != len(state.machines):
            report.log(f"service Machines are not all on {label}: {state.machines}")
            return False
        stopped = [
            m for m, st, _, _ in state.machines if st in ("stopped", "suspended")
        ]
        if stopped and not started_once:
            for machine_id in stopped:
                report.log(f"service Machine {machine_id} is stopped; starting it")
                try:
                    fly.start(SERVICE_APP, machine_id)
                except DeployError as exc:
                    # The state was read; it is the service that is down.
                    report.log(f"service Machine {machine_id} did not start: {exc}")
            started_once = True
            waits.sleep(waits.health_gap_s)
            continue
        ready = all(st == "started" and ok for _, st, _, ok in state.machines)
        if ready and all(health(f"{SERVICE_URL}/health") for _ in range(HEALTH_PASSES)):
            report.log(f"the service is started on {label} and healthy")
            return True
        waits.sleep(waits.health_gap_s)
    report.log("the service did not become healthy")
    return False


def rollback(
    fly: Fly,
    before: dict[str, AppState],
    configs: dict[str, str],
    waits: Waits,
    report: Report,
    health: Callable[[str], bool],
) -> bool:
    """Put each app back on its earlier image, with the fly config that
    image was released with (`configs`), and verify both; True if both
    verify. A failure on one app never stops the other's attempt, and an
    app whose state cannot be read gets its earlier image anyway: a
    needless redeploy is better than leaving the failed release up.

    The service goes first, since it is what takes webhooks. Before the
    workers are replaced, a review that started on a new worker meanwhile
    gets up to the idle wait to finish; after that the workers are
    replaced anyway, since new workers beside an old service is the worse
    state."""
    ok = True
    for app in (SERVICE_APP, WORKERS_APP):
        image = before[app].image()
        if not image:
            report.log(f"{app}: no single earlier image to roll back to")
            ok = False
            continue
        try:
            try:
                if app == WORKERS_APP and not wait_workers_idle(fly, waits, report):
                    report.log(
                        "a worker is still running a review; replacing it anyway"
                    )
                if fly.state(app).image() == image:
                    continue
            except UnreadableError as exc:
                report.log(f"{app}: its state cannot be read ({exc}); going ahead")
            report.log(f"{app}: rolling back to {image}")
            fly.deploy(app, configs[app], image=image)
        except DeployError as exc:
            report.log(f"{app}: the rollback failed: {exc}")
            ok = False
    for app, check in (
        (WORKERS_APP, lambda label: verify_workers(fly, label, report)),
        (SERVICE_APP, lambda label: verify_service(fly, label, waits, report, health)),
    ):
        label = tag_of(before[app].image())
        if not label:
            continue
        try:
            ok = check(label) and ok
        except DeployError as exc:
            report.log(f"{app}: the rollback could not be verified: {exc}")
            ok = False
    return ok


def earlier_configs(
    fly: Fly, before: dict[str, AppState], git: Git, workdir: Path, report: Report
) -> dict[str, str] | None:
    """Each app's fly config as deployed now, written under `workdir`, so a
    rollback restores the old checks and settings with the old image:
    Fly's own copy (`fly config save`) first, else the file at the commit
    the live image came from. None when an app has neither, since a
    rollback with the target's config could reapply what broke it."""
    configs = {}
    for app, config in ((WORKERS_APP, WORKERS_CONFIG), (SERVICE_APP, SERVICE_CONFIG)):
        path = workdir / f"{app}.toml"
        if fly.save_config(app, path):
            configs[app] = str(path)
            continue
        sha8 = sha8_of(before[app].image())
        sha = git.resolve(sha8) if sha8 else None
        text = git.show(sha, config) if sha else None
        if text is None:
            report.log(f"{app}: its deployed fly config could not be read")
            return None
        report.log(f"{app}: using {config} from {sha8} for a rollback")
        path.write_text(text, encoding="utf-8")
        configs[app] = str(path)
    return configs


def live_release_healthy(
    fly: Fly,
    before: dict[str, AppState],
    waits: Waits,
    report: Report,
    health: Callable[[str], bool],
) -> bool:
    """Both apps verify, each held to the image it runs now, whatever commit
    it is."""
    live = {app: tag_of(st.image()) for app, st in before.items()}
    # The service is checked even when a worker is bad, so a stopped
    # service still gets its one start. A failed read of the workers
    # raises and ends the run before that.
    workers_ok = verify_workers(fly, live[WORKERS_APP], report)
    service_ok = verify_service(fly, live[SERVICE_APP], waits, report, health)
    return workers_ok and service_ok


def release(
    fly: Fly,
    label: str,
    before: dict[str, AppState],
    configs: dict[str, str],
    waits: Waits,
    report: Report,
    health: Callable[[str], bool],
) -> int:
    """Deploy and verify the workers, then the service; roll both back if
    either step fails. Sets the outcome and returns the exit code.

    Any failure but an unreadable state counts against the release itself:
    `release_failed` then keeps later runs from deploying it again."""
    try:
        report.log(f"deploying {label} to {WORKERS_APP}")
        fly.deploy(WORKERS_APP, WORKERS_CONFIG, label=label)
        if not verify_workers(fly, label, report):
            raise DeployError("the workers did not verify")
        report.log(f"deploying {label} to {SERVICE_APP}")
        fly.deploy(SERVICE_APP, SERVICE_CONFIG, label=label)
        if not verify_service(fly, label, waits, report, health):
            raise DeployError("the service did not verify")
    except DeployError as exc:
        report.log(f"deploy failed: {exc}")
        report.release_failed = not isinstance(exc, UnreadableError)
        restored = rollback(fly, before, configs, waits, report, health)
        report.outcome = (
            "failed: rolled back" if restored else "failed: rollback incomplete"
        )
        return 1
    report.outcome = f"deployed {label}"
    return 0


def _leave_live_release(
    choice: str,
    fly: Fly,
    git: Git,
    before: dict[str, AppState],
    waits: Waits,
    report: Report,
    health: Callable[[str], bool],
) -> int:
    """Finish a run that deploys nothing (SKIP, LIVE or HELD): 1 if the live
    release is unhealthy or the choice is HELD, else 0."""
    # Nothing to deploy, but this run is also the only look at the apps from
    # outside. A run that failed and could not roll back leaves a bad release
    # live, and a docs-only commit on top of it (SKIP) must not make the next
    # run green any more than the same commit (LIVE).
    if not live_release_healthy(fly, before, waits, report, health):
        report.outcome = "failed: the live release is unhealthy"
        return 1
    report.healthy = live_commit(before, git)
    if choice == HELD:
        report.outcome = "blocked: this release failed before"
        return 1
    if choice == LIVE:
        report.outcome = "skipped: already live"
    return 0


def deploy_target(
    target: str,
    fly: Fly,
    git: Git,
    patterns: Sequence[str],
    waits: Waits,
    report: Report,
    *,
    force: bool = False,
    failed_before: Sequence[str] = (),
    status: Callable[[str], dict[str, object]] = fetch_status,
    health: Callable[[str], bool] = health_ok,
) -> int:
    label = label_for(target)
    if not wait_unlocked(fly, waits, report):
        report.outcome = "deferred: another release is in progress"
        return 0
    before = {app: fly.state(app) for app in (SERVICE_APP, WORKERS_APP)}
    choice = decide(target, before, git, patterns, report, force=force)
    if choice == DEPLOY and not force:
        failed = next(
            (sha for sha in failed_before if same_release(sha, target, git, patterns)),
            None,
        )
        if failed is not None:
            choice = HELD
            report.log(
                f"{label} builds the release that failed at {failed[:8]}; not"
                " deploying it again. Change the image on main, or run the"
                " workflow with force to try it once more."
            )
    unrestorable = [app for app, st in before.items() if st.image() is None]
    if unrestorable:
        report.outcome = "blocked: no single image to roll back to"
        report.log(
            f"{', '.join(unrestorable)} runs mixed or no images; a failed deploy"
            " could not be undone. Put it on one image by hand first."
        )
        return 1
    if choice in (SKIP, LIVE, HELD):
        return _leave_live_release(choice, fly, git, before, waits, report, health)
    if not wait_idle(fly, waits, report, status):
        report.outcome = "deferred: reviews kept running"
        report.log("reviews are still running; the next catch-up run tries again")
        return 0
    with tempfile.TemporaryDirectory(prefix="reviewer-deploy-") as workdir:
        configs = earlier_configs(fly, before, git, Path(workdir), report)
        if configs is None:
            report.outcome = "blocked: no fly config to roll back to"
            return 1
        # No claim fence exists, so look once more right before the
        # replacement: a worker the pool started since the idle check holds
        # a review. The window that remains is the deploy itself.
        if started_workers(fly):
            report.outcome = "deferred: reviews kept running"
            report.log("a worker started after the idle check; trying again later")
            return 0
        code = release(fly, label, before, configs, waits, report, health)
        if code == 0:
            report.healthy = target
        return code


def _fly_binary() -> str:
    # `which` reads an empty PATH entry as the current directory; without
    # them, a stray `./flyctl` cannot outrank an installed `fly`.
    path = os.pathsep.join(filter(None, os.environ.get("PATH", "").split(os.pathsep)))
    found = (name for name in ("flyctl", "fly") if shutil.which(name, path=path))
    return next(found, "flyctl")


def read_failed_releases() -> list[str]:
    """The commits earlier runs left in the failed-release file."""
    path = os.environ.get(FAILED_FILE_ENV)
    if not path:
        return []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return []
    return [sha for sha in lines if _SHA_RE.match(sha)]


def write_failed_releases(shas: Sequence[str]) -> None:
    """Leave `shas` for later runs, and tell the workflow to keep the file."""
    path = os.environ.get(FAILED_FILE_ENV)
    if path:
        Path(path).write_text("\n".join(shas) + "\n", encoding="utf-8")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write("failed_release_changed=true\n")


def write_summary(report: Report, target: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"### Reviewer deploy of `{target[:8]}`: {report.outcome}\n\n")
        handle.writelines(f"- {line}\n" for line in report.lines)


def main(
    argv: Sequence[str] | None = None,
    runner: Runner = run,
    *,
    status: Callable[[str], dict[str, object]] = fetch_status,
    health: Callable[[str], bool] = health_ok,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m tooling.reviewer_deploy")
    parser.add_argument("--sha", required=True, help="the full commit SHA to deploy")
    parser.add_argument(
        "--force",
        action="store_true",
        help="deploy even if nothing changed, or if this release failed before",
    )
    parser.add_argument("--idle-wait", type=float, default=DEFAULT_IDLE_WAIT_S)
    args = parser.parse_args(argv)
    if not _SHA_RE.match(args.sha):
        parser.error("--sha must be a full 40-character commit SHA")
    report = Report()
    tokens = {app: os.environ.get(env, "") for app, env in TOKEN_ENV.items()}
    missing = [TOKEN_ENV[app] for app, token in tokens.items() if not token]
    if missing:
        report.outcome = "skipped: no deploy token"
        report.log(f"{', '.join(missing)} not set; nothing deployed")
        write_summary(report, args.sha)
        return 0
    try:
        patterns = image_inputs((ROOT / "Dockerfile").read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"reviewer-deploy: cannot read the Dockerfile: {exc}", file=sys.stderr)
        return 2
    git = Git(runner)
    if git.resolve("HEAD") != args.sha:
        print(
            "reviewer-deploy: the checkout is not at --sha; refusing to build",
            file=sys.stderr,
        )
        return 2
    waits = Waits(idle_s=args.idle_wait)
    fly = Fly(runner, _fly_binary(), tokens, waits.sleep)
    failed_before = read_failed_releases()
    recovered: list[str] = []
    try:
        code = deploy_target(
            args.sha,
            fly,
            git,
            patterns,
            waits,
            report,
            force=args.force,
            failed_before=failed_before,
            status=status,
            health=health,
        )
        if report.healthy:
            for failed in failed_before:
                if same_release(failed, report.healthy, git, patterns):
                    report.log(f"the release that failed at {failed[:8]} runs well now")
                    recovered.append(failed)
    except DeployError as exc:
        report.outcome = "failed: could not read the live state"
        report.log(str(exc))
        code = 1
    if report.release_failed:
        others = [sha for sha in failed_before if sha != args.sha]
        write_failed_releases([*others, args.sha])
    elif recovered:
        # Kept, it would hold a later commit that goes back to this release.
        write_failed_releases([sha for sha in failed_before if sha not in recovered])
    report.log(f"outcome: {report.outcome}")
    write_summary(report, args.sha)
    return code


if __name__ == "__main__":
    sys.exit(main())
