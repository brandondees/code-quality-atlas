# SPDX-License-Identifier: MIT
# tests/test_reviewer_deploy.py
"""D1261: tooling/reviewer_deploy.py, the automatic reviewer deploy.

The fly and git calls go through one fake runner that holds a small model
of both apps (each Machine's state and image) and of the history, so each
test states a situation and checks what the script did to it."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
import yaml

from tooling import reviewer_deploy as rd

ROOT = Path(__file__).resolve().parent.parent

OLD = "a" * 40
NEW = "b" * 40
NEWER = "c" * 40
REVERT = "e" * 40  # takes NEWER back, so it builds the same image as NEW
SVC = rd.SERVICE_APP
WRK = rd.WORKERS_APP


def image(app: str, sha: str) -> str:
    return f"registry.fly.io/{app}:main-{sha[:8]}"


class World:
    """Both apps and the history, as the fake fly and git see them."""

    def __init__(self, live: str = OLD) -> None:
        self.machines: dict[str, list[dict]] = {
            SVC: [
                {"id": "s1", "state": "started", "image": image(SVC, live), "ok": True}
            ],
            WRK: [
                {
                    "id": f"w{i}",
                    "state": "stopped",
                    "image": image(WRK, live),
                    "ok": True,
                }
                for i in range(2)
            ],
        }
        self.in_progress = {SVC: False, WRK: False}
        # child -> parent; OLD <- NEW <- NEWER <- REVERT
        self.parents = {NEW: OLD, NEWER: NEW, REVERT: NEWER}
        self.head = NEW
        self.changed: list[str] = ["atlas_reviewer/service.py"]
        # (base, head) -> paths, where one pair differs from `changed`
        self.changed_between: dict[tuple[str, str], list[str]] = {(NEW, REVERT): []}
        self.calls: list[list[str]] = []
        self.tokens: list[str | None] = []
        self.fail_deploy: set[tuple[str, str]] = set()  # (app, label or image)
        self.fail_deploy_after_change: set[tuple[str, str]] = set()
        self.after_deploy_state: dict[str, str] = {}  # app -> machine state
        self.start_fixes = True
        self.start_error = ""
        self.configs_at = {OLD, NEW, NEWER, REVERT}
        self.config_save_fails = False
        self.deploy_configs: list[tuple[str, str, str]] = []  # app, ref, config text

    # -- runner -------------------------------------------------------------
    def __call__(self, argv: Sequence[str], env: dict[str, str] | None = None) -> str:
        argv = list(argv)
        self.calls.append(argv)
        self.tokens.append((env or {}).get("FLY_API_TOKEN"))
        if argv[0] == "git":
            return self._git(argv[1:])
        return self._fly(argv[1:])

    def _git(self, args: list[str]) -> str:
        if args[0] == "rev-parse":
            ref = args[-1].removesuffix("^{commit}")
            if ref == "HEAD":
                return self.head + "\n"
            for sha in (OLD, NEW, NEWER, REVERT):
                if sha.startswith(ref):
                    return sha + "\n"
            raise rd.DeployError("unknown")
        if args[0] == "merge-base":
            older, newer = args[-2], args[-1]
            node: str | None = newer
            while node:
                if node == older:
                    return ""
                node = self.parents.get(node)
            raise rd.DeployError("not ancestor")
        if args[0] == "diff":
            assert "-z" in args
            base, head = args[-2:]
            changed = self.changed_between.get((base, head), self.changed)
            if base == head:
                return ""
            return "".join(path + "\0" for path in changed)
        if args[0] == "show":
            sha, _, path = args[1].partition(":")
            if sha in self.configs_at:
                return f"# {path} at {sha[:8]}\n"
            raise rd.DeployError("no such object")
        raise AssertionError(args)

    def _fly(self, args: list[str]) -> str:
        app = (
            args[args.index("-a") + 1]
            if "-a" in args
            else args[args.index("--app") + 1]
        )
        if args[:2] == ["machine", "list"]:
            return json.dumps(
                [
                    {
                        "id": m["id"],
                        "state": m["state"],
                        "config": {"image": m["image"]},
                        "checks": [{"status": "passing" if m["ok"] else "critical"}],
                    }
                    for m in self.machines[app]
                ]
            )
        if args[0] == "releases":
            # As flyctl 0.5.33 prints it: InProgress always false, Status live.
            newest = "running" if self.in_progress[app] else "complete"
            return json.dumps(
                [
                    {"InProgress": False, "Status": newest},
                    {"InProgress": False, "Status": "running"},
                ]
            )
        if args[0] == "deploy":
            return self._deploy(app, args)
        if args[:2] == ["config", "save"]:
            if self.config_save_fails:
                raise rd.DeployError("config save exited 1")
            Path(args[args.index("-c") + 1]).write_text(f"# live {app} config\n")
            return ""
        if args[:2] == ["machine", "start"]:
            if self.start_error:
                raise rd.DeployError(self.start_error)
            if self.start_fixes:
                for m in self.machines[app]:
                    if m["id"] == args[2]:
                        m["state"] = "started"
            return ""
        raise AssertionError(args)

    def _deploy(self, app: str, args: list[str]) -> str:
        if "--image" in args:
            new_image = args[args.index("--image") + 1]
            key = new_image
        else:
            label = args[args.index("--image-label") + 1]
            new_image = f"registry.fly.io/{app}:{label}"
            key = label
        config = args[args.index("-c") + 1]
        text = Path(config).read_text() if Path(config).is_absolute() else config
        self.deploy_configs.append((app, key, text))
        if (app, key) in self.fail_deploy_after_change:
            for m in self.machines[app]:
                m["image"] = new_image
            raise rd.DeployError("deploy exited 1 after replacing")
        if (app, key) in self.fail_deploy:
            raise rd.DeployError("deploy exited 1")
        for m in self.machines[app]:
            m["image"] = new_image
            if app in self.after_deploy_state and "--image-label" in args:
                m["state"] = self.after_deploy_state[app]
        return ""

    def deploys(self) -> list[tuple[str, str]]:
        out = []
        for c in self.calls:
            if c[1:2] == ["deploy"]:
                app = c[c.index("--app") + 1]
                ref = (
                    c[c.index("--image") + 1]
                    if "--image" in c
                    else c[c.index("--image-label") + 1]
                )
                out.append((app, ref))
        return out


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s


def make(world: World, **waits: float) -> tuple[rd.Fly, rd.Git, rd.Waits, rd.Report]:
    clock = Clock()
    fly = rd.Fly(world, "flyctl", {SVC: "tok-svc", WRK: "tok-wrk"}, clock.sleep)
    w = rd.Waits(clock=clock, sleep=clock.sleep, **waits)
    return fly, rd.Git(world), w, rd.Report()


PATTERNS = rd.image_inputs((ROOT / "Dockerfile").read_text(encoding="utf-8"))
IDLE = lambda url: {"idle": True}
HEALTHY = lambda url: True


def go(
    world: World,
    target: str = NEW,
    *,
    status=IDLE,
    health=HEALTHY,
    force=False,
    failed_before=(),
    **waits,
):
    fly, git, w, report = make(world, **waits)
    code = rd.deploy_target(
        target,
        fly,
        git,
        PATTERNS,
        w,
        report,
        force=force,
        failed_before=failed_before,
        status=status,
        health=health,
    )
    return code, report


# --- image inputs -----------------------------------------------------------------


def test_image_inputs_read_every_copy_source() -> None:
    assert "atlas_reviewer/*.py" in PATTERNS
    assert "collapsed/skills" in PATTERNS
    assert "requirements.txt" in PATTERNS
    assert {"Dockerfile", "fly.service.toml", "fly.workers.toml"} <= set(PATTERNS)
    # A COPY's flags and destination are not sources.
    assert rd.image_inputs("COPY --chown=1:1 a b /dst\n") == [
        *rd._EXTRA_IMAGE_INPUTS,
        "a",
        "b",
    ]


@pytest.mark.parametrize(
    ("path", "hit"),
    [
        ("atlas_reviewer/service.py", True),
        ("atlas_reviewer/tests/test_service.py", False),
        ("atlas_reviewer/deploy-service.md", False),
        ("atlas_reviewer/docker-entrypoint.sh", True),
        ("atlas_reviewer/fixtures/eval-references/x/y.json", True),
        ("collapsed/skills/reviewing-a-change/SKILL.md", True),
        ("skills/choosing-review-lenses/SKILL.md", True),
        ("skills/checking-restraint/SKILL.md", False),
        ("docs/decisions/d1.md", False),
        ("fly.workers.toml", True),
        (".dockerignore", True),
        ("requirements.txt", True),
    ],
)
def test_touches_image(path: str, hit: bool) -> None:
    assert bool(rd.touches_image([path], PATTERNS)) is hit


def test_labels() -> None:
    assert rd.label_for(NEW) == "main-bbbbbbbb"
    assert rd.sha8_of(image(SVC, NEW)) == "bbbbbbbb"
    assert rd.sha8_of("registry.fly.io/x:deployment-01ABC") is None
    assert rd.sha8_of(None) is None


# --- deciding ---------------------------------------------------------------------


def test_deploys_workers_then_service_and_verifies() -> None:
    world = World()
    code, report = go(world)
    assert code == 0
    assert report.outcome == "deployed main-bbbbbbbb"
    assert world.deploys() == [(WRK, "main-bbbbbbbb"), (SVC, "main-bbbbbbbb")]
    # Each app's calls carry only that app's token.
    for argv, token in zip(world.calls, world.tokens):
        if argv[0] == "flyctl":
            app = (
                argv[argv.index("-a") + 1]
                if "-a" in argv
                else argv[argv.index("--app") + 1]
            )
            assert token == {SVC: "tok-svc", WRK: "tok-wrk"}[app]
    deploy = next(c for c in world.calls if c[1:2] == ["deploy"])
    assert {"--ha=false", "--depot=false", "--yes"} <= set(deploy)


def test_skips_when_already_live() -> None:
    world = World(live=NEW)
    code, report = go(world)
    assert (code, report.outcome) == (0, "skipped: already live")
    assert world.deploys() == []


def test_already_live_but_unhealthy_is_a_failure_not_a_skip() -> None:
    world = World(live=NEW)
    world.machines[SVC][0]["state"] = "stopped"
    world.start_fixes = False
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: the live release is unhealthy")
    assert world.deploys() == []


def test_already_live_and_stopped_is_started_and_counts_as_live() -> None:
    world = World(live=NEW)
    world.machines[SVC][0]["state"] = "stopped"
    code, report = go(world)
    assert (code, report.outcome) == (0, "skipped: already live")


def test_force_keeps_the_live_and_newer_guards() -> None:
    world = World(live=NEWER)
    code, report = go(world, NEW, force=True)
    assert (code, report.outcome) == (0, "skipped: a newer commit is live")
    world = World(live=NEW)
    code, report = go(world, NEW, force=True)
    assert (code, report.outcome) == (0, "skipped: already live")
    assert world.deploys() == []


@pytest.mark.parametrize("force", [False, True])
def test_mixed_worker_images_block_even_when_forced(force: bool) -> None:
    world = World()
    world.machines[WRK][1]["image"] = image(WRK, NEWER)
    code, report = go(world, force=force)
    assert (code, report.outcome) == (1, "blocked: no single image to roll back to")
    assert world.deploys() == []


@pytest.mark.parametrize("app", [WRK, SVC])
def test_an_app_with_no_machines_blocks(app: str) -> None:
    world = World()
    world.machines[app] = []
    code, report = go(world)
    assert (code, report.outcome) == (1, "blocked: no single image to roll back to")
    assert world.deploys() == []


def test_mixed_images_beside_a_newer_live_commit_block_too() -> None:
    world = World(live=NEWER)
    world.machines[WRK][1]["image"] = image(WRK, OLD)
    code, report = go(world, NEW)
    assert (code, report.outcome) == (1, "blocked: no single image to roll back to")


# Both ways a run ends with nothing to deploy over a commit that is not
# the target: main is ahead by docs only, or the target is behind.
NOTHING_TO_DEPLOY = pytest.mark.parametrize(
    ("live", "outcome"),
    [
        (OLD, "skipped: no image changes"),
        (NEWER, "skipped: a newer commit is live"),
    ],
)


def docs_only(live: str) -> World:
    world = World(live=live)
    world.changed = ["docs/open-questions.md"]
    return world


@NOTHING_TO_DEPLOY
def test_a_skip_over_an_unhealthy_live_release_fails(live: str, outcome: str) -> None:
    world = docs_only(live)
    code, report = go(world, health=lambda url: False)
    assert (code, report.outcome) == (1, "failed: the live release is unhealthy")
    world = docs_only(live)
    world.machines[WRK][0]["state"] = "failed"
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: the live release is unhealthy")
    assert world.deploys() == []


@NOTHING_TO_DEPLOY
def test_a_skip_starts_a_stopped_service(live: str, outcome: str) -> None:
    world = docs_only(live)
    world.machines[SVC][0]["state"] = "stopped"
    code, report = go(world)
    assert (code, report.outcome) == (0, outcome)
    assert world.machines[SVC][0]["state"] == "started"
    assert world.deploys() == []


@NOTHING_TO_DEPLOY
def test_a_service_that_will_not_start_is_unhealthy_not_unreadable(
    live: str, outcome: str
) -> None:
    world = docs_only(live)
    world.machines[SVC][0]["state"] = "stopped"
    world.start_error = "insufficient capacity"
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: the live release is unhealthy")
    assert any("insufficient capacity" in line for line in report.lines)


@NOTHING_TO_DEPLOY
def test_a_bad_worker_does_not_cost_a_stopped_service_its_start(
    live: str, outcome: str
) -> None:
    world = docs_only(live)
    world.machines[WRK][0]["state"] = "failed"
    world.machines[SVC][0]["state"] = "stopped"
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: the live release is unhealthy")
    assert world.machines[SVC][0]["state"] == "started"


def test_a_skip_that_cannot_read_the_state_does_not_call_it_unhealthy() -> None:
    world = docs_only(OLD)
    seen = {"n": 0}

    def after_the_first_look(args: list[str]) -> bool:
        seen["n"] += lists(SVC)(args)
        return lists(SVC)(args) and seen["n"] > 2

    fail_reads(world, after_the_first_look, times=None)
    fly, git, w, report = make(world)
    with pytest.raises(rd.UnreadableError):
        rd.deploy_target(
            NEW, fly, git, PATTERNS, w, report, status=IDLE, health=HEALTHY
        )


def test_a_newer_service_beside_workers_on_another_image_is_checked_as_it_runs() -> (
    None
):
    world = World(live=NEWER)
    for m in world.machines[WRK]:
        m["image"] = f"registry.fly.io/{WRK}@sha256:{'0' * 64}"
    code, report = go(world, NEW)
    assert (code, report.outcome) == (0, "skipped: a newer commit is live")


def test_never_rolls_back_to_an_older_commit() -> None:
    world = World(live=NEWER)
    code, report = go(world, NEW)
    assert (code, report.outcome) == (0, "skipped: a newer commit is live")
    assert world.deploys() == []


def test_a_rollback_by_hand_does_not_hold() -> None:
    """What "Rolling back a bad release" in atlas_reviewer/deploy-service.md
    tells an operator to expect. A change here changes that section."""
    # The good release put back by hand is replaced by main's head again,
    main_head_again = [(WRK, "main-bbbbbbbb"), (SVC, "main-bbbbbbbb")]
    world = World(live=OLD)
    assert go(world, NEW)[0] == 0
    assert world.deploys() == main_head_again
    # and so is one without a `main-<sha8>` label;
    world = World(live=NEW)
    for m in world.machines[SVC]:
        m["image"] = f"registry.fly.io/{SVC}:deployment-01XYZ"
    assert go(world, NEW)[0] == 0
    assert world.deploys() == main_head_again
    # the workflow will not deploy the older commit, even with force.
    for force in (False, True):
        world = World(live=NEW)
        code, report = go(world, OLD, force=force)
        assert (code, report.outcome) == (0, "skipped: a newer commit is live")
        assert world.deploys() == []


def test_the_runbook_covers_a_rollback_by_hand() -> None:
    runbook = (ROOT / "atlas_reviewer/deploy-service.md").read_text(encoding="utf-8")
    section = runbook.partition("\n### Rolling back a bad release\n")[2]
    section = section.partition("\n### ")[0]
    off = section.index("gh workflow disable deploy-reviewer.yml")
    service = section.index(f"--app {SVC}")
    workers = section.index(f"--app {WRK}")
    on_again = section.index("gh workflow enable deploy-reviewer.yml")
    # In the script's own rollback order, inside the switched-off window.
    assert off < service < workers < on_again
    # Between them: no run left that could still deploy, a pending one
    # included, and the earlier releases from Fly, not from the last runs.
    cancelled = section.index("gh run cancel")
    unfinished = section.index("""select(.status != "completed")""")
    releases = section.index(f"flyp releases -a {SVC} --image")
    assert off < cancelled < unfinished < releases
    # The restored service may have started a review on a worker by then.
    assert f"flyp machine list -a {WRK}" in section[service:workers]
    # The service's own wait for idle would hold an emergency for 30 minutes.
    assert "release_command" in (ROOT / rd.SERVICE_CONFIG).read_text("utf-8")
    assert "--skip-release-command" in section[workers:on_again]
    link = "#rolling-back-a-bad-release"
    assert runbook.count(f"({link})") >= 2
    workers_doc = (ROOT / "atlas_reviewer/deploy-workers.md").read_text("utf-8")
    assert f"(deploy-service.md{link})" in workers_doc


def test_skips_when_no_image_input_changed() -> None:
    world = World()
    world.changed = ["docs/open-questions.md", "atlas_reviewer/tests/test_x.py"]
    code, report = go(world)
    assert (code, report.outcome) == (0, "skipped: no image changes")
    code, report = go(world, force=True)
    assert report.outcome == "deployed main-bbbbbbbb"


def test_unknown_live_commit_deploys() -> None:
    world = World()
    for m in world.machines[SVC]:
        m["image"] = "registry.fly.io/atlas-reviewer-service:deployment-01XYZ"
    world.changed = []
    _code, report = go(world)
    assert report.outcome == "deployed main-bbbbbbbb"


def test_workers_behind_the_service_deploys_even_without_changes() -> None:
    world = World(live=NEW)
    for m in world.machines[WRK]:
        m["image"] = image(WRK, OLD)
    world.changed = []
    _code, report = go(world)
    assert report.outcome == "deployed main-bbbbbbbb"


# --- locking and draining ---------------------------------------------------------


def test_waits_out_a_release_in_progress_then_defers() -> None:
    world = World()
    world.in_progress[SVC] = True
    code, report = go(world, lock_s=60, poll_s=15)
    assert (code, report.outcome) == (0, "deferred: another release is in progress")
    assert world.deploys() == []


def test_waits_for_reviews_then_deploys() -> None:
    world = World()
    answers = iter([{"idle": False, "running": 1}] * 3 + [{"idle": True}])
    _code, report = go(world, status=lambda url: next(answers))
    assert report.outcome == "deployed main-bbbbbbbb"
    assert any("busy (running 1" in line for line in report.lines)


def test_a_running_worker_is_busy_even_when_status_says_idle() -> None:
    world = World()
    world.machines[WRK][0]["state"] = "started"
    code, report = go(world, idle_s=60, poll_s=15)
    assert (code, report.outcome) == (0, "deferred: reviews kept running")
    assert world.deploys() == []


def test_unreadable_status_does_not_block() -> None:
    def broken(url: str) -> dict:
        raise OSError("down")

    world = World()
    _code, report = go(world, status=broken)
    assert report.outcome == "deployed main-bbbbbbbb"


def test_unreadable_status_still_waits_for_a_running_worker() -> None:
    def broken(url: str) -> dict:
        raise OSError("down")

    world = World()
    world.machines[WRK][0]["state"] = "started"
    code, report = go(world, status=broken, idle_s=60, poll_s=15)
    assert (code, report.outcome) == (0, "deferred: reviews kept running")
    assert world.deploys() == []
    assert any("status unreadable, workers started 1" in line for line in report.lines)


def test_a_worker_started_after_the_idle_check_defers() -> None:
    world = World()
    real = world._fly

    def claim_after_idle(args: list[str]) -> str:
        # Saving the deployed configs happens after the idle check; the
        # pool starts a worker in that gap.
        if args[:2] == ["config", "save"]:
            world.machines[WRK][0]["state"] = "started"
        return real(args)

    world._fly = claim_after_idle  # type: ignore[method-assign]
    code, report = go(world)
    assert (code, report.outcome) == (0, "deferred: reviews kept running")
    assert any("started after the idle check" in line for line in report.lines)
    assert world.deploys() == []


def test_worker_rollback_waits_for_a_review_on_a_new_worker() -> None:
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    checks = {"n": 0}
    real = world._fly

    def worker_busy_for_a_while(args: list[str]) -> str:
        if (
            args[:2] == ["machine", "list"]
            and WRK in args
            and any(ref.startswith("registry") for _, ref in world.deploys())
        ):
            checks["n"] += 1
            world.machines[WRK][0]["state"] = (
                "started" if checks["n"] < 3 else "stopped"
            )
        return real(args)

    world._fly = worker_busy_for_a_while  # type: ignore[method-assign]
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: rolled back")
    assert any("waiting for 1 running worker" in line for line in report.lines)
    assert world.deploys()[-1] == (WRK, image(WRK, OLD))


def test_worker_rollback_goes_ahead_after_the_wait() -> None:
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    real = world._fly

    def worker_stuck(args: list[str]) -> str:
        if (
            args[:2] == ["machine", "list"]
            and WRK in args
            and any(ref.startswith("registry") for _, ref in world.deploys())
        ):
            world.machines[WRK][0]["state"] = "started"
        return real(args)

    world._fly = worker_stuck  # type: ignore[method-assign]
    code, report = go(world, idle_s=30, poll_s=15)
    assert code == 1
    assert any("replacing it anyway" in line for line in report.lines)
    assert world.deploys()[-1] == (WRK, image(WRK, OLD))


# --- verifying and rolling back ---------------------------------------------------


def test_stopped_service_machine_is_started_once() -> None:
    world = World()
    world.after_deploy_state[SVC] = "stopped"
    _code, report = go(world)
    assert report.outcome == "deployed main-bbbbbbbb"
    assert ["flyctl", "machine", "start", "s1", "-a", SVC] in world.calls


def test_service_that_stays_stopped_is_rolled_back() -> None:
    world = World()
    world.after_deploy_state[SVC] = "stopped"
    world.start_fixes = False
    code, report = go(world)
    assert code == 1
    assert world.deploys()[-2:] == [(SVC, image(SVC, OLD)), (WRK, image(WRK, OLD))]
    # The rollback's own verify finds the old Machine still stopped.
    assert report.outcome == "failed: rollback incomplete"


def test_unhealthy_service_rolls_both_apps_back() -> None:
    world = World()

    def old_image_only(url: str) -> bool:
        return world.machines[SVC][0]["image"] == image(SVC, OLD)

    code, report = go(world, health=old_image_only)
    assert (code, report.outcome) == (1, "failed: rolled back")
    assert world.deploys() == [
        (WRK, "main-bbbbbbbb"),
        (SVC, "main-bbbbbbbb"),
        (SVC, image(SVC, OLD)),
        (WRK, image(WRK, OLD)),
    ]
    assert {m["image"] for m in world.machines[SVC]} == {image(SVC, OLD)}


def test_failed_worker_deploy_never_touches_the_service() -> None:
    world = World()
    world.fail_deploy.add((WRK, "main-bbbbbbbb"))
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: rolled back")
    assert all(app == WRK for app, _ in world.deploys())


def test_worker_left_on_old_image_fails_verification() -> None:
    world = World()

    real = world._fly

    def partial(args: list[str]) -> str:
        out = real(args)
        if args[0] == "deploy" and WRK in args and "--image-label" in args:
            world.machines[WRK][1]["image"] = image(WRK, OLD)
        return out

    world._fly = partial  # type: ignore[method-assign]
    code, report = go(world)
    assert code == 1
    assert any("worker w1 is stopped on" in line for line in report.lines)


def test_service_deploy_failing_before_any_change_rolls_back_the_workers() -> None:
    world = World()
    world.fail_deploy.add((SVC, "main-bbbbbbbb"))
    code, report = go(world)
    # The service is still on OLD, so only the workers move back.
    assert (code, report.outcome) == (1, "failed: rolled back")
    assert world.deploys()[-1] == (WRK, image(WRK, OLD))


def test_failed_rollback_deploy_is_reported() -> None:
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    world.fail_deploy.add((SVC, image(SVC, OLD)))
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: rollback incomplete")
    assert (SVC, image(SVC, OLD)) in world.deploys()
    assert any("rollback failed" in line for line in report.lines)


def _rollback_configs(world: World) -> dict[str, str]:
    return {
        app: text
        for app, ref, text in world.deploy_configs
        if ref.startswith("registry")
    }


def test_rollback_restores_the_deployed_fly_config() -> None:
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    go(world)
    assert _rollback_configs(world) == {
        WRK: f"# live {WRK} config\n",
        SVC: f"# live {SVC} config\n",
    }


def test_rollback_config_falls_back_to_the_live_commits_file() -> None:
    world = World()
    world.config_save_fails = True
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    _code, report = go(world)
    assert report.outcome == "failed: rolled back"
    assert _rollback_configs(world) == {
        WRK: f"# fly.workers.toml at {OLD[:8]}\n",
        SVC: f"# fly.service.toml at {OLD[:8]}\n",
    }


def test_no_rollback_config_blocks_even_when_forced() -> None:
    for force in (False, True):
        world = World()
        world.config_save_fails = True
        world.configs_at = set()
        code, report = go(world, force=force)
        assert (code, report.outcome) == (1, "blocked: no fly config to roll back to")
        assert world.deploys() == []


def test_service_rollback_still_runs_when_the_worker_read_fails() -> None:
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    fly, _git, w, report = make(world)
    before = {app: fly.state(app) for app in (SVC, WRK)}
    for m in world.machines[SVC]:
        m["image"] = image(SVC, NEW)
    real = fly.state

    def flaky(app: str) -> rd.AppState:
        if app == WRK:
            raise rd.DeployError("api down")
        return real(app)

    fly.state = flaky  # type: ignore[method-assign]
    configs = {WRK: rd.WORKERS_CONFIG, SVC: rd.SERVICE_CONFIG}
    assert rd.rollback(fly, before, configs, w, report, HEALTHY) is False
    assert world.deploys() == [(SVC, image(SVC, OLD))]


def test_rollback_reports_an_app_with_no_single_earlier_image() -> None:
    world = World()
    fly, _git, w, report = make(world)
    before = {app: fly.state(app) for app in (SVC, WRK)}
    before[WRK] = rd.AppState(WRK, (), False)
    configs = {WRK: rd.WORKERS_CONFIG, SVC: rd.SERVICE_CONFIG}
    assert rd.rollback(fly, before, configs, w, report, HEALTHY) is False
    assert any("no single earlier image" in line for line in report.lines)


def test_rollback_that_cannot_read_state() -> None:
    world = World()
    world.fail_deploy.add((SVC, "main-bbbbbbbb"))
    fly, _git, w, report = make(world)

    def boom(app: str) -> rd.AppState:
        raise rd.DeployError("api down")

    before = {app: fly.state(app) for app in (SVC, WRK)}
    fly.state = boom  # type: ignore[method-assign]
    configs = {WRK: rd.WORKERS_CONFIG, SVC: rd.SERVICE_CONFIG}
    assert rd.rollback(fly, before, configs, w, report, HEALTHY) is False


# --- a release that failed before (#1340) -------------------------------------------


class Runs:
    """Successive workflow runs: `main` against one world, with the failed
    release's record kept between them as the workflow's cache keeps it."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, world: World
    ) -> None:
        self.world = world
        self.record = tmp_path / "failed"
        self.output = tmp_path / "output"
        self.summary = tmp_path / "summary.md"
        monkeypatch.setenv("FLY_DEPLOY_TOKEN_SERVICE", "a")
        monkeypatch.setenv("FLY_DEPLOY_TOKEN_WORKERS", "b")
        monkeypatch.setenv("REVIEWER_DEPLOY_FAILED_FILE", str(self.record))
        monkeypatch.setenv("GITHUB_OUTPUT", str(self.output))
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(self.summary))

    def run(self, *flags: str) -> tuple[int, str, list[tuple[str, str]]]:
        """The exit code, the outcome, and the deploys of one run."""
        earlier = len(self.world.deploys())
        self.summary.write_text("")
        self.output.write_text("")
        code = rd.main(
            ["--sha", self.world.head, *flags],
            runner=self.world,
            status=IDLE,
            health=HEALTHY,
        )
        outcome = self.summary.read_text().splitlines()[0].partition("`: ")[2]
        return code, outcome, self.world.deploys()[earlier:]


HELD = "blocked: this release failed before"


@pytest.fixture
def failing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Runs:
    """NEW's service deploy fails after it has replaced the Machine."""
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    return Runs(monkeypatch, tmp_path, world)


def test_a_failed_release_is_deployed_once_until_forced(failing: Runs) -> None:
    code, outcome, deploys = failing.run()
    assert (code, outcome, len(deploys)) == (1, "failed: rolled back", 4)
    assert failing.record.read_text().strip() == NEW
    assert failing.output.read_text() == "failed_release_changed=true\n"
    for _ in range(2):
        assert failing.run() == (1, HELD, [])
        # Nothing new to keep, so the workflow saves nothing.
        assert failing.output.read_text() == ""

    failing.world.fail_deploy_after_change.clear()
    code, outcome, deploys = failing.run("--force")
    assert (code, outcome, len(deploys)) == (0, "deployed main-bbbbbbbb", 2)
    assert failing.run() == (0, "skipped: already live", [])


def test_a_failed_release_that_deploys_later_is_forgotten(failing: Runs) -> None:
    failing.run()
    failing.world.fail_deploy_after_change.clear()
    assert failing.run("--force")[:2] == (0, "deployed main-bbbbbbbb")
    # The workflow saves the cleared record over the one it restored.
    assert failing.record.read_text().strip() == ""
    assert failing.output.read_text() == "failed_release_changed=true\n"
    # The next change is bad. Its revert ships.
    failing.world.head = NEWER
    assert failing.run()[:2] == (0, "deployed main-cccccccc")
    assert failing.output.read_text() == ""
    failing.world.head = REVERT
    assert failing.run()[:2] == (0, "deployed main-eeeeeeee")


def test_a_failed_release_found_live_and_healthy_is_forgotten(failing: Runs) -> None:
    """The deploy and its rollback failed, yet the release came up."""
    for app in (SVC, WRK):
        failing.world.fail_deploy.add((app, image(app, OLD)))
    assert failing.run()[:2] == (1, "failed: rollback incomplete")
    assert failing.record.read_text().strip() == NEW
    assert failing.run() == (0, "skipped: already live", [])
    assert failing.record.read_text().strip() == ""
    assert failing.output.read_text() == "failed_release_changed=true\n"


def test_a_failed_release_stays_recorded_when_another_one_passes(
    failing: Runs,
) -> None:
    failing.run()
    failing.world.head = NEWER
    assert failing.run()[:2] == (0, "deployed main-cccccccc")
    assert failing.run()[:2] == (0, "skipped: already live")
    assert failing.record.read_text().strip() == NEW
    # Taking the fix back would ship the release that failed.
    failing.world.head = REVERT
    assert failing.run() == (1, HELD, [])


def test_a_second_failed_release_does_not_lift_the_hold_on_the_first(
    failing: Runs,
) -> None:
    failing.run()
    failing.world.fail_deploy_after_change.add((SVC, "main-cccccccc"))
    failing.world.head = NEWER
    assert failing.run()[:2] == (1, "failed: rolled back")
    for head in (NEW, NEWER, REVERT):
        failing.world.head = head
        assert failing.run() == (1, HELD, [])
    # One that runs well after all leaves the other one recorded.
    failing.world.fail_deploy_after_change.clear()
    failing.world.head = NEWER
    assert failing.run("--force")[:2] == (0, "deployed main-cccccccc")
    assert failing.record.read_text() == NEW + "\n"


def test_a_docs_commit_on_a_failed_release_is_held_too(failing: Runs) -> None:
    failing.run()
    failing.world.head = NEWER
    failing.world.changed_between[NEW, NEWER] = ["docs/open-questions.md"]
    assert failing.run() == (1, HELD, [])
    # A commit that changes the image again is a new release.
    failing.world.changed_between.clear()
    code, outcome, _deploys = failing.run()
    assert (code, outcome) == (0, "deployed main-cccccccc")


def test_a_failed_release_left_half_way_is_held(failing: Runs) -> None:
    failing.world.fail_deploy.add((SVC, image(SVC, OLD)))
    assert failing.run()[:2] == (1, "failed: rollback incomplete")
    assert failing.world.machines[SVC][0]["image"] == image(SVC, NEW)
    assert failing.run() == (1, HELD, [])


def test_a_release_rolled_back_because_fly_was_unreadable_is_tried_again(
    failing: Runs, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rd, "READ_RETRY_DELAYS_S", ())
    failing.world.fail_deploy_after_change.clear()
    fail_reads(
        failing.world,
        lambda args: (
            lists(SVC)(args) and (SVC, "main-bbbbbbbb") in failing.world.deploys()
        ),
    )
    assert failing.run()[:2] == (1, "failed: rolled back")
    assert not failing.record.exists()
    assert failing.run()[:2] == (0, "deployed main-bbbbbbbb")


@pytest.mark.parametrize("record", ["", "not a commit", "d" * 40])
def test_a_record_that_names_no_known_commit_holds_nothing(
    failing: Runs, record: str
) -> None:
    failing.record.write_text(record)
    failing.world.fail_deploy_after_change.clear()
    assert failing.run()[:2] == (0, "deployed main-bbbbbbbb")


def test_a_held_run_still_checks_what_is_live() -> None:
    world = World()
    code, report = go(world, failed_before=[NEW], health=lambda url: False)
    assert (code, report.outcome) == (1, "failed: the live release is unhealthy")
    assert any("not deploying it again" in line for line in report.lines)
    assert world.deploys() == []


# --- reads that fail --------------------------------------------------------------


def fail_reads(
    world: World,
    when: Callable[[list[str]], bool],
    times: int | None = 1,
    message: str = "`flyctl machine list ...` exited 1:\nError: 502 bad gateway",
) -> list[list[str]]:
    """Make the next `times` fly calls that `when` picks fail (every one
    for None); the calls that failed, as they happen."""
    real = world._fly
    failed: list[list[str]] = []

    def flaky(args: list[str]) -> str:
        if (times is None or len(failed) < times) and when(args):
            failed.append(args)
            raise rd.DeployError(message)
        return real(args)

    world._fly = flaky  # type: ignore[method-assign]
    return failed


def lists(app: str) -> Callable[[list[str]], bool]:
    return lambda args: args[:2] == ["machine", "list"] and app in args


@pytest.mark.parametrize("command", ["machine", "releases"])
@pytest.mark.parametrize("app", [WRK, SVC])
def test_one_failed_read_while_verifying_does_not_roll_back(
    app: str, command: str
) -> None:
    world = World()
    failed = fail_reads(
        world,
        lambda args: (
            args[0] == command
            and app in args
            and (app, "main-bbbbbbbb") in world.deploys()
        ),
    )
    code, report = go(world)
    assert len(failed) == 1
    assert (code, report.outcome) == (0, "deployed main-bbbbbbbb")
    assert world.deploys() == [(WRK, "main-bbbbbbbb"), (SVC, "main-bbbbbbbb")]


@pytest.mark.parametrize("app", [SVC, WRK])
def test_one_failed_read_does_not_stop_a_rollback(app: str) -> None:
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    failed = fail_reads(
        world,
        lambda args: lists(app)(args) and (SVC, "main-bbbbbbbb") in world.deploys(),
    )
    code, report = go(world)
    assert len(failed) == 1
    assert (code, report.outcome) == (1, "failed: rolled back")
    for each in (SVC, WRK):
        assert {m["image"] for m in world.machines[each]} == {image(each, OLD)}


@pytest.mark.parametrize("app", [SVC, WRK])
def test_a_rollback_goes_ahead_when_the_state_stays_unreadable(app: str) -> None:
    """Reads of one app fail from the failed deploy until the rollback has
    deployed: leaving the bad release up beside the other app's old one is
    the worse state."""
    world = World()
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    failed = fail_reads(
        world,
        lambda args: (
            lists(app)(args)
            and (SVC, "main-bbbbbbbb") in world.deploys()
            and (app, image(app, OLD)) not in world.deploys()
        ),
        times=None,
    )
    code, report = go(world)
    assert failed
    assert (code, report.outcome) == (1, "failed: rolled back")
    assert any(f"{app}: its state cannot be read" in line for line in report.lines)
    for each in (SVC, WRK):
        assert {m["image"] for m in world.machines[each]} == {image(each, OLD)}


def test_one_failed_read_in_each_wait_keeps_waiting() -> None:
    world = World()
    world.in_progress[SVC] = True
    real = world._fly
    failed = 0

    def every_other_read_fails(args: list[str]) -> str:
        nonlocal failed
        if args[0] == "releases" and len(world.calls) > 12:
            world.in_progress[SVC] = False
        if args[0] in ("machine", "releases") and len(world.calls) % 2:
            failed += 1
            raise rd.DeployError("Error: i/o timeout")
        return real(args)

    world._fly = every_other_read_fails  # type: ignore[method-assign]
    answers = iter([{"idle": False, "running": 1}] * 3 + [{"idle": True}])
    code, report = go(world, status=lambda url: next(answers))
    assert failed > 5
    assert (code, report.outcome) == (0, "deployed main-bbbbbbbb")
    assert any("waiting for the release" in line for line in report.lines)
    assert any("busy (running 1" in line for line in report.lines)


def test_a_failed_config_read_is_tried_again() -> None:
    world = World()
    fail_reads(world, lambda args: args[:2] == ["config", "save"])
    world.fail_deploy_after_change.add((SVC, "main-bbbbbbbb"))
    go(world)
    # Fly's own copy, not the file at the live image's commit.
    assert _rollback_configs(world)[WRK] == f"# live {WRK} config\n"


def test_reads_that_keep_failing_after_a_deploy_fail_the_run() -> None:
    world = World()
    fail_reads(
        world,
        lambda args: lists(SVC)(args) and (SVC, "main-bbbbbbbb") in world.deploys(),
        times=None,
    )
    code, report = go(world)
    assert (code, report.outcome) == (1, "failed: rollback incomplete")
    assert any("502 bad gateway" in line for line in report.lines)
    # Both old images are back all the same.
    for each in (SVC, WRK):
        assert {m["image"] for m in world.machines[each]} == {image(each, OLD)}


def test_a_read_gives_up_after_its_last_try() -> None:
    world = World()
    failed = fail_reads(world, lists(SVC), times=None)
    fly, _git, w, _report = make(world)
    with pytest.raises(rd.UnreadableError, match="502 bad gateway"):
        fly.state(SVC)
    assert len(failed) == len(rd.READ_RETRY_DELAYS_S) + 1
    assert w.clock() == sum(rd.READ_RETRY_DELAYS_S)


@pytest.mark.parametrize(
    "message",
    [
        "Error: You must be authenticated to view this",
        "Error: no access token available. Please login with 'flyctl auth login'",
        "Error: failed to list machines: unauthorized",
        "Error: Not authorized to access this app",
        "Error: token validation error: expired",
    ],
)
def test_a_refused_token_fails_at_once(message: str) -> None:
    world = World()
    failed = fail_reads(world, lists(SVC), times=None, message=message)
    fly, _git, w, _report = make(world)
    with pytest.raises(rd.DeployError, match="Error: ") as caught:
        fly.state(SVC)
    assert not isinstance(caught.value, rd.UnreadableError)
    assert len(failed) == 1
    assert w.clock() == 0


def test_deploy_and_start_are_never_tried_twice() -> None:
    world = World()
    fly, _git, _w, _report = make(world)
    failed = fail_reads(
        world, lambda args: args[0] == "deploy" or args[1] == "start", times=None
    )
    with pytest.raises(rd.DeployError):
        fly.deploy(SVC, rd.SERVICE_CONFIG, label="main-bbbbbbbb")
    with pytest.raises(rd.DeployError):
        fly.start(SVC, "s1")
    assert [args[0] for args in failed] == ["deploy", "machine"]


def test_service_machine_on_another_image_fails_fast() -> None:
    world = World()
    fly, _git, w, report = make(world)
    assert rd.verify_service(fly, "main-bbbbbbbb", w, report, HEALTHY) is False


def test_worker_app_with_no_machines_fails() -> None:
    world = World()
    world.machines[WRK] = []
    fly, _git, _w, report = make(world)
    assert rd.verify_workers(fly, "main-aaaaaaaa", report) is False


# --- main -------------------------------------------------------------------------


def test_main_without_tokens_skips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("FLY_DEPLOY_TOKEN_SERVICE", raising=False)
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_WORKERS", "x")
    world = World()
    assert rd.main(["--sha", NEW], runner=world) == 0
    assert world.calls == []
    assert "skipped: no deploy token" in summary.read_text()


def test_main_refuses_a_short_sha() -> None:
    with pytest.raises(SystemExit) as exc:
        rd.main(["--sha", "abc123"])
    assert exc.value.code == 2


def test_main_refuses_a_checkout_at_another_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_SERVICE", "a")
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_WORKERS", "b")
    assert rd.main(["--sha", NEWER], runner=World()) == 2


def test_main_deploys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_SERVICE", "a")
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_WORKERS", "b")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    world = World()
    code = rd.main(["--sha", NEW], runner=world, status=IDLE, health=HEALTHY)
    assert code == 0
    assert world.deploys() == [(WRK, "main-bbbbbbbb"), (SVC, "main-bbbbbbbb")]


def test_main_reports_an_unreadable_live_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_SERVICE", "a")
    monkeypatch.setenv("FLY_DEPLOY_TOKEN_WORKERS", "b")

    monkeypatch.setattr(rd, "READ_RETRY_DELAYS_S", (0.0,))

    def runner(argv: Sequence[str], env: dict[str, str] | None = None) -> str:
        if argv[0] == "git":
            return NEW + "\n"
        return "not json"

    assert rd.main(["--sha", NEW], runner=runner) == 1


def test_run_returns_stdout_and_raises_with_the_tail() -> None:
    assert rd.run(["python3", "-c", "print('hi')"]).strip() == "hi"
    with pytest.raises(rd.DeployError, match="exited 3"):
        rd.run(["python3", "-c", "import sys; print('boom'); sys.exit(3)"], {"X": "1"})


def test_git_against_this_repository() -> None:
    git = rd.Git(rd.run)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    ).stdout.strip()
    assert git.resolve("HEAD") == head
    assert git.resolve("no-such-ref-anywhere") is None
    assert git.is_ancestor(head, head)
    assert git.changed(head, head) == []


def test_changed_paths_survive_crlf_and_non_ascii_names(tmp_path: Path) -> None:
    """Real git, real runner: `-z` output read as bytes keeps a `\r\n` or
    a non-ASCII name exactly as committed."""

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

    git("init", "-q")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "T")
    (tmp_path / "base").write_text("x")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    names = ["dir/name\r\nwith-crlf.txt", "dir/café.json"]
    (tmp_path / "dir").mkdir()
    for name in names:
        (tmp_path / name).write_text("y")
    git("add", ".")
    git("commit", "-qm", "paths")
    head = git("rev-parse", "HEAD")

    def runner(argv: Sequence[str], env: dict[str, str] | None = None) -> str:
        return rd.run(["git", "-C", str(tmp_path), *argv[1:]], env)

    assert sorted(rd.Git(runner).changed(base, head)) == sorted(names)
    assert rd.touches_image(names, ["dir"]) == names


def test_fly_binary_prefers_flyctl(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tool = tmp_path / "fly"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert rd._fly_binary() == "fly"
    monkeypatch.setenv("PATH", "")
    assert rd._fly_binary() == "flyctl"


def test_fly_binary_ignores_empty_path_entries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    installed, here = tmp_path / "bin", tmp_path / "checkout"
    for tool in (installed / "fly", here / "flyctl"):
        tool.parent.mkdir()
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", f"{os.pathsep}{installed}")
    assert rd._fly_binary() == "fly"


def test_http_helpers_fail_closed() -> None:
    assert rd.health_ok("http://127.0.0.1:9/health") is False
    with pytest.raises(OSError):
        rd.fetch_status("http://127.0.0.1:9/status")


# --- the workflow -----------------------------------------------------------------


def _workflow() -> dict:
    return yaml.safe_load((ROOT / ".github/workflows/deploy-reviewer.yml").read_text())


def test_workflow_never_overlaps_and_never_cancels_a_deploy() -> None:
    wf = _workflow()
    assert wf["concurrency"] == {
        "group": "reviewer-deploy",
        "cancel-in-progress": False,
    }


def test_workflow_only_deploys_this_repos_successful_main_pushes() -> None:
    wf = _workflow()
    on = wf[True]  # PyYAML reads the bare `on:` key as boolean True
    assert on["workflow_run"]["workflows"] == ["ci"]
    assert on["workflow_run"]["branches"] == ["main"]
    cond = wf["jobs"]["deploy"]["if"]
    for clause in (
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "vars.REVIEWER_AUTODEPLOY != 'off'",
        "github.ref == 'refs/heads/main'",
    ):
        assert clause in cond


def test_workflow_requires_a_successful_push_ci_run_not_any_gate() -> None:
    steps = _workflow()["jobs"]["deploy"]["steps"]
    choose = next(s for s in steps if s.get("name") == "Choose the commit")["run"]
    assert (
        "actions/workflows/ci.yml/runs?head_sha=$sha&event=push&status=success"
        in choose
    )
    assert "check_name=gate" not in choose


def test_workflow_refuses_targets_without_the_deployer() -> None:
    steps = _workflow()["jobs"]["deploy"]["steps"]
    deploy = next(s for s in steps if s.get("name") == "Deploy")["run"]
    assert deploy.index("tooling/reviewer_deploy.py ]") < deploy.index("python -m")


def test_workflow_tokens_reach_only_the_deploy_step() -> None:
    steps = _workflow()["jobs"]["deploy"]["steps"]
    holders = [s.get("name") for s in steps if "secrets." in json.dumps(s)]
    assert holders == ["Deploy"]


def test_workflow_keeps_the_failed_release_between_runs() -> None:
    wf = _workflow()
    steps = wf["jobs"]["deploy"]["steps"]
    [restore] = [s for s in steps if "cache/restore@" in s.get("uses", "")]
    [save] = [s for s in steps if "cache/save@" in s.get("uses", "")]
    deploy = next(s for s in steps if s.get("name") == "Deploy")
    assert steps.index(restore) < steps.index(deploy) < steps.index(save)
    path = deploy["env"]["REVIEWER_DEPLOY_FAILED_FILE"]
    assert restore["with"]["path"] == save["with"]["path"] == path
    # Every save has its own key (a cache entry is never overwritten); the
    # prefix finds the newest.
    assert "github.run_id" in save["with"]["key"]
    assert "github.run_attempt" in save["with"]["key"]
    assert save["with"]["key"].startswith(restore["with"]["restore-keys"])
    # A cache outage must not stop a deploy. The save runs after a failed
    # deploy, which records a release, and after a good one, which clears it.
    assert restore["continue-on-error"] is True
    changed = f"steps.{deploy['id']}.outputs.failed_release_changed == 'true'"
    assert save["if"] == f"${{{{ !cancelled() && {changed} }}}}"
    # None of this needs more than the run could do before.
    assert wf["permissions"] == {"contents": "read", "actions": "read"}
    assert "permissions" not in wf["jobs"]["deploy"]


# The only triggers whose runs may save a cache for main unless the workflow
# asks for more ("Cache access for low-trust workflow triggers" in GitHub's
# dependency caching reference). The save is refused with a warning alone.
SAVES_CACHES_BY_DEFAULT = {
    "push",
    "schedule",
    "workflow_dispatch",
    "repository_dispatch",
    "delete",
    "registry_package",
    "page_build",
}


def test_workflow_can_save_the_failed_release_on_every_trigger() -> None:
    wf = _workflow()
    # The deploy after a merge is a workflow_run, the case #1657 is about.
    assert set(wf[True]) - SAVES_CACHES_BY_DEFAULT == {"workflow_run"}
    assert wf["jobs"]["deploy"].get("cache-mode") == "write"


def test_workflow_deploys_only_commits_on_main() -> None:
    steps = _workflow()["jobs"]["deploy"]["steps"]
    choose = next(s for s in steps if s.get("name") == "Choose the commit")["run"]
    assert "compare/main...$sha" in choose
    check = choose.index("compare/main...")
    # The main check comes before the commit is ever chosen.
    assert check < choose.index('echo "sha=$sha"')


def test_git_runs_ignore_an_inherited_git_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An exported GIT_DIR (a hook, another repository's session) would
    # outrank cwd=ROOT; run() strips it for git commands (D1651).
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere.git"))
    assert rd.Git(rd.run).resolve("HEAD") is not None
