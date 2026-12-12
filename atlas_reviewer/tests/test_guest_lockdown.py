"""The in-guest lockdown (D1217): on a backend whose network policy
filters names but not addresses (Sprites 2), every runner, after the
deny-all flip and before the behavioral egress proof and anything of the
review, swaps the guest user's full sudo for a grant that can only delete
a default route, deletes the default routes, and checks both."""

from atlas_reviewer.domain import RunnerStatus
from atlas_reviewer.fakes import ExecRule, FakeSprites, MemoryLedger
from atlas_reviewer.runner import (
    DENY_ALL,
    EGRESS_TARGETS,
    LOCKDOWN_FAILURES,
    LOCKDOWN_NO_ANSWER,
    LOCKDOWN_TAG,
    SEAL_FAILURES,
    SEAL_NO_ANSWER,
    SEAL_TAG,
    SUDOERS_GRANT,
    SUDOERS_LOCKDOWN,
    egress_verdict,
    guest_lockdown_of,
    guest_lockdown_script,
    lockdown_verdict,
    prepare_sprite,
    run_session,
    seal_before_checkpoint,
    seal_verdict,
)
from atlas_reviewer.sprite_gate import review_gate
from atlas_reviewer.tests.test_runner_lifecycle import FakeClock

NAME = "cqa-rev-lockdown"
BASE = "cqa-rev-lockdown-base"
CHECKPOINT = "review"
LOCKED = ExecRule(LOCKDOWN_TAG, f"{LOCKDOWN_TAG}:locked", 0)
CLEAN_EGRESS = ExecRule(
    "atlas-egress",
    "\n".join(f"atlas-egress:{t}:tried:oserror-101:0" for t in EGRESS_TARGETS),
    0,
)


class LockdownSprites(FakeSprites):
    guest_lockdown = True


class LockdownOrg(LockdownSprites):
    """A lockdown fake that names its org, so a review gates it."""

    org_key = "sprites-org-under-test"


def _scripts(api):
    return [c[2] for c in api.calls if c[0] == "exec"]


def _lockdowns(api):
    return [s for s in _scripts(api) if LOCKDOWN_TAG in s]


def _body(seen):
    def body(session):
        session.exec("review step", "echo marker-review-step", budget_s=30.0)
        seen.append("body")
        return "ran"

    return body


def test_a_lockdown_backend_runner_locks_down_after_the_flip():
    """A disposable runner on a lockdown backend runs the lockdown once,
    after the deny-all flip and its read-back and before the egress proof
    and the review's first exec."""
    api = LockdownSprites(rules=(LOCKED, CLEAN_EGRESS))
    seen: list[str] = []
    report = run_session(
        api, MemoryLedger(), _body(seen), name=NAME, deadline_s=60.0,
        clock=FakeClock(),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert seen == ["body"]
    scripts = _scripts(api)
    lockdowns = _lockdowns(api)
    assert len(lockdowns) == 1
    assert guest_lockdown_script() in lockdowns[0]
    order = [
        s
        for s in scripts
        if LOCKDOWN_TAG in s or "atlas-egress" in s or "marker-review-step" in s
    ]
    assert [
        "lockdown"
        if LOCKDOWN_TAG in s
        else "egress"
        if "atlas-egress" in s
        else "review"
        for s in order
    ] == ["lockdown", "egress", "review"]
    # The lockdown ran under the verified deny-all, never before the flip.
    at = scripts.index(lockdowns[0])
    assert api.policy_deny_at_exec[at] is True


def test_a_fork_on_a_lockdown_backend_locks_itself_down_again():
    """A fork boots fresh, so the base's routes come back in it: the fork
    runs its own lockdown after the inherited policy's read-back and
    before its egress proof."""
    api = LockdownSprites(rules=(LOCKED, CLEAN_EGRESS))
    api.create(BASE)
    api.set_network_policy(BASE, DENY_ALL)
    api.checkpoint(BASE, CHECKPOINT, 60.0)
    seen: list[str] = []
    report = run_session(
        api, MemoryLedger(), _body(seen), name=NAME, deadline_s=60.0,
        clock=FakeClock(), fork_from=(BASE, CHECKPOINT),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    lockdowns = _lockdowns(api)
    assert len(lockdowns) == 1
    assert guest_lockdown_script() in lockdowns[0]
    scripts = _scripts(api)
    first_egress = next(i for i, s in enumerate(scripts) if "atlas-egress" in s)
    assert scripts.index(lockdowns[0]) < first_egress


def test_the_prepared_base_takes_the_same_lockdown_before_staging():
    """The base runs the PR's test collection while it stages, so it gets
    the same lockdown as any other runner, before its body runs (the
    round-1 CodeRabbit finding). Its forks inherit the narrow grant, which
    is all their own lockdown needs."""
    api = LockdownSprites(rules=(LOCKED, CLEAN_EGRESS))
    staged: list[int] = []

    def body(session):
        staged.append(len(_lockdowns(api)))
        return "staged"

    prepared = prepare_sprite(
        api, MemoryLedger(), body,
        name=BASE, deadline_s=60.0, clock=FakeClock(), unique_names=False,
    )  # fmt: skip
    assert prepared.status is RunnerStatus.COMPLETED, prepared.note
    lockdowns = _lockdowns(api)
    assert len(lockdowns) == 1
    assert guest_lockdown_script() in lockdowns[0]
    assert staged == [1]
    assert any("atlas-egress" in s for s in _scripts(api))
    prepared.dispose()


def test_a_lockdown_that_does_not_hold_fails_the_run_before_the_review():
    """A route left behind fails the runner closed with the fixed reason,
    and nothing of the review runs."""
    api = LockdownSprites(
        rules=(ExecRule(LOCKDOWN_TAG, f"{LOCKDOWN_TAG}:route-remains", 3), CLEAN_EGRESS)
    )
    seen: list[str] = []
    report = run_session(
        api, MemoryLedger(), _body(seen), name=NAME, deadline_s=60.0,
        clock=FakeClock(),
    )  # fmt: skip
    assert report.status is RunnerStatus.FAILED
    assert report.note == (
        f"the guest lockdown did not hold: {LOCKDOWN_FAILURES['route-remains']}"
    )
    assert seen == []
    assert not any("marker-review-step" in s for s in _scripts(api))


def test_a_backend_without_the_marker_runs_no_lockdown():
    """The Sprites 1 client and every fake name no marker: their network
    policy stays the only egress control, and no lockdown script runs."""
    api = FakeSprites(rules=(LOCKED, CLEAN_EGRESS))
    report = run_session(
        api, MemoryLedger(), _body([]), name=NAME, deadline_s=60.0,
        clock=FakeClock(),
    )  # fmt: skip
    assert report.status is RunnerStatus.COMPLETED, report.note
    assert _lockdowns(api) == []
    assert guest_lockdown_of(api) is False


def test_only_a_literal_true_marker_turns_the_lockdown_on():
    class Truthy:
        guest_lockdown = "yes"

    class On:
        guest_lockdown = True

    assert guest_lockdown_of(Truthy()) is False
    assert guest_lockdown_of(On()) is True


def test_the_review_gate_answers_for_the_lockdown_marker_it_wraps():
    """A gate that swallowed the marker would run a Sprites 2 review with
    raw-IP egress open: the wrapper answers for the adapter it wraps."""
    gate = review_gate(
        LockdownOrg(), clock=FakeClock(),
        deadline=FakeClock().monotonic() + 600.0, reserve_s=0.0, telemetry=None,
    )  # fmt: skip
    assert gate is not None
    assert gate.guest_lockdown is True
    assert guest_lockdown_of(gate) is True


def test_the_sprites2_adapter_carries_the_marker():
    from atlas_reviewer.sprites2 import Sprites2Client
    from atlas_reviewer.sprites_api import SpritesClient

    assert Sprites2Client.guest_lockdown is True
    assert getattr(SpritesClient, "guest_lockdown", False) is False


def test_the_lockdown_verdict_reads_only_the_last_tag_under_its_exit():
    assert lockdown_verdict(0, f"{LOCKDOWN_TAG}:locked") == "locked"
    # A locked tag under a failing exit is not a lockdown.
    assert lockdown_verdict(1, f"{LOCKDOWN_TAG}:locked") == LOCKDOWN_NO_ANSWER
    assert lockdown_verdict(None, "") == LOCKDOWN_NO_ANSWER
    # The guest's own words never become the reason.
    assert lockdown_verdict(5, f"{LOCKDOWN_TAG}:whatever-it-says") == LOCKDOWN_NO_ANSWER
    assert (
        lockdown_verdict(4, f"{LOCKDOWN_TAG}:locked\n{LOCKDOWN_TAG}:privilege-remains")
        == LOCKDOWN_FAILURES["privilege-remains"]
    )


def test_the_lockdown_script_swaps_the_grant_before_it_deletes_routes():
    script = guest_lockdown_script()
    deletes = script.index("for f in -4 -6")
    assert script.index(f"rm -f {SUDOERS_GRANT}") < deletes
    assert deletes < script.index("route show table all")
    assert script.index("route show table all") < script.index("sudo -n true")
    assert script.rstrip().endswith(f"echo {LOCKDOWN_TAG}:locked")


def test_an_unreachable_network_reads_as_no_outbound_connection():
    """The live lockdown's answers (2026-12-10): the IP literal fails with
    ENETUNREACH and the name times out at the bound. Both are no
    connection, so a locked-down runner passes the egress proof."""
    text = (
        f"atlas-egress:{EGRESS_TARGETS[0]}:tried:oserror-101:0\n"
        f"atlas-egress:{EGRESS_TARGETS[1]}:tried::124"
    )
    assert egress_verdict(0, text, EGRESS_TARGETS).startswith("no outbound connection")


# The script itself, run under /bin/sh against a fake `ip` and `sudo`:
# the routing tables and the two sudoers grants are files in `tmp_path`,
# so each branch of the shell is exercised, not only its text (round-1
# review).
_FAKE_IP = """#!/bin/sh
fam=$1; shift
f="$STATE/routes${fam#-}"
case "$1 $2" in
  "route del")
    [ -n "$IP_DEL_FAILS" ] && exit 2
    grep -q '^default' "$f" || exit 2
    grep -v '^default' "$f" > "$f.new"; mv "$f.new" "$f";;
  "route show")
    [ -n "$IP_SHOW_FAILS" ] && { echo "Error: unsupported" >&2; exit 1; }
    cat "$f";;
esac
"""
# The image's grant allows everything; the narrow grant allows only the
# resolved `ip` deleting a default route, matched by path the way sudo-rs
# matches it.
_FAKE_SUDO = """#!/bin/sh
[ "$1" = "-n" ] && shift
full=; [ -f "$STATE/grant" ] && [ -z "$SUDO_DENIED" ] && full=1
if [ -z "$full" ]; then
  if [ -f "$STATE/narrow" ] && [ "$1" = "$IP_PATH" ] && [ "$3 $4 $5" = "route del default" ]; then
    exec "$@"
  fi
  echo "sudo: not allowed" >&2; exit 1
fi
case "$1" in
  true) exit 0;;
  tee) cat > "$2";;
  chmod) exit 0;;
  rm) [ -n "$GRANT_STICKS" ] || mv "$3" "$3.removed";;
  *) exec "$@";;
esac
"""


def _run_script(
    tmp_path, *, routes4, routes6="", grant=True, narrow=False, ip=True, **env
):
    import os
    import shutil
    import subprocess

    from atlas_reviewer.runner import LOCKDOWN_PATH

    bin_dir = tmp_path / "bin"
    state = tmp_path / "state"
    bin_dir.mkdir()
    state.mkdir()
    for tool in ("grep", "cat", "mv", "readlink", "id"):
        found = shutil.which(tool)
        assert found
        (bin_dir / tool).symlink_to(found)
    if ip:
        (bin_dir / "ip").write_text(_FAKE_IP)
        (bin_dir / "ip").chmod(0o755)
    (bin_dir / "sudo").write_text(_FAKE_SUDO)
    (bin_dir / "sudo").chmod(0o755)
    (state / "routes4").write_text(routes4)
    (state / "routes6").write_text(routes6)
    if grant:
        (state / "grant").write_text("sprite ALL=(ALL) NOPASSWD:ALL\n")
    if narrow:
        (state / "narrow").write_text("narrow\n")
    script = (
        guest_lockdown_script()
        .replace(f"export PATH={LOCKDOWN_PATH}", f"export PATH={bin_dir}")
        .replace(SUDOERS_GRANT, str(state / "grant"))
        .replace(SUDOERS_LOCKDOWN, str(state / "narrow"))
    )
    assert "/etc/sudoers.d" not in script
    done = subprocess.run(
        ["/bin/sh", "-c", script],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "STATE": str(state),
            "IP_PATH": str(bin_dir / "ip"),
            **env,
        },
        timeout=30,
        check=False,
    )
    return lockdown_verdict(done.returncode, done.stdout), state


_LIVE_V4 = (
    "default via 172.16.2.201 dev eth0\n"
    "172.16.2.200/30 dev eth0 proto kernel scope link src 172.16.2.202\n"
)


def test_a_fresh_guest_swaps_its_grant_and_loses_its_routes(tmp_path):
    verdict, state = _run_script(tmp_path, routes4=_LIVE_V4)
    assert verdict == "locked"
    assert "default" not in (state / "routes4").read_text()
    assert "scope link" in (state / "routes4").read_text()
    assert not (state / "grant").exists()
    narrow = (state / "narrow").read_text()
    ip = tmp_path / "bin" / "ip"
    assert f"{ip} -4 route del default" in narrow
    assert f"{ip} -6 route del default" in narrow


def test_a_fork_locks_down_under_the_inherited_narrow_grant(tmp_path):
    """A fork carries the base's files, so the full grant is already gone
    and the narrow one is what deletes its fresh default route."""
    verdict, state = _run_script(tmp_path, routes4=_LIVE_V4, grant=False, narrow=True)
    assert verdict == "locked"
    assert "default" not in (state / "routes4").read_text()


def test_a_guest_with_no_grant_at_all_cannot_lock_down(tmp_path):
    verdict, _ = _run_script(tmp_path, routes4=_LIVE_V4, grant=False)
    assert verdict == LOCKDOWN_FAILURES["route-remains"]


def test_an_unreadable_routing_table_fails_closed(tmp_path):
    """The round-1 finding: a listing that errors must not read as an
    empty table."""
    verdict, _ = _run_script(tmp_path, routes4=_LIVE_V4, IP_SHOW_FAILS="1")
    assert verdict == LOCKDOWN_FAILURES["route-remains"]


def test_a_guest_without_ip_fails_closed(tmp_path):
    verdict, _ = _run_script(tmp_path, routes4=_LIVE_V4, ip=False)
    assert verdict == LOCKDOWN_FAILURES["route-remains"]


def test_a_gateway_route_the_deletes_missed_fails_closed(tmp_path):
    verdict, _ = _run_script(tmp_path, routes4="0.0.0.0/1 via 172.16.2.201 dev eth0\n")
    assert verdict == LOCKDOWN_FAILURES["route-remains"]


def test_a_default_route_that_will_not_delete_fails_closed(tmp_path):
    verdict, _ = _run_script(
        tmp_path, routes4=_LIVE_V4, routes6="default via fe80::1 dev eth0\n",
        IP_DEL_FAILS="1",
    )  # fmt: skip
    assert verdict == LOCKDOWN_FAILURES["route-remains"]


def test_a_full_grant_that_survives_its_removal_fails_closed(tmp_path):
    verdict, _ = _run_script(tmp_path, routes4=_LIVE_V4, GRANT_STICKS="1")
    assert verdict == LOCKDOWN_FAILURES["privilege-remains"]


def test_a_grant_swap_sudo_refuses_fails_closed(tmp_path):
    verdict, state = _run_script(tmp_path, routes4=_LIVE_V4, SUDO_DENIED="1")
    assert verdict == LOCKDOWN_FAILURES["privilege-remains"]
    assert "default" in (state / "routes4").read_text()


# The seal before the base's checkpoint (D1217, round-2 CodeRabbit
# finding): a guest service or automation is part of the checkpoint and
# starts in every fork at boot, ahead of the fork's lockdown.
SEALED = ExecRule(SEAL_TAG, f"{SEAL_TAG}:sealed", 0)


def test_the_seal_is_a_no_op_off_a_lockdown_backend():
    api = FakeSprites(rules=(SEALED,))
    seen: list[str] = []

    def body(run):
        seal_before_checkpoint(run)
        seen.append("sealed")
        return "staged"

    prepared = prepare_sprite(
        api, MemoryLedger(), body,
        name=BASE, deadline_s=60.0, clock=FakeClock(), unique_names=False,
    )  # fmt: skip
    assert prepared.status is RunnerStatus.COMPLETED, prepared.note
    assert seen == ["sealed"]
    assert not any(SEAL_TAG in s for s in _scripts(api))
    prepared.dispose()


def test_a_seal_that_does_not_hold_fails_the_base_before_its_checkpoint():
    api = LockdownSprites(
        rules=(
            LOCKED,
            CLEAN_EGRESS,
            ExecRule(SEAL_TAG, f"{SEAL_TAG}:persistence-remains", 5),
        )
    )

    def body(run):
        seal_before_checkpoint(run)
        api.checkpoint(run.name, CHECKPOINT, 60.0)
        return "staged"

    prepared = prepare_sprite(
        api, MemoryLedger(), body,
        name=BASE, deadline_s=60.0, clock=FakeClock(), unique_names=False,
    )  # fmt: skip
    assert prepared.status is RunnerStatus.FAILED
    assert prepared.note == (
        f"the base's seal did not hold: {SEAL_FAILURES['persistence-remains']}"
    )
    assert not [c for c in api.calls if c[0] == "checkpoint"]


def test_the_fleet_seals_the_base_after_staging_and_before_its_checkpoint(
    monkeypatch,
):
    """The order in the fleet's own base body: staging (the PR's
    collection) first, then the seal, then the checkpoint."""
    from atlas_reviewer import fleet as fleet_module
    from atlas_reviewer.bridge_staging import SourceTrees
    from atlas_reviewer.fleet import ReviewFleet

    order: list[str] = []
    monkeypatch.setattr(
        fleet_module, "stage", lambda *a, **k: order.append("stage") or object()
    )
    monkeypatch.setattr(
        fleet_module, "seal_before_checkpoint", lambda run: order.append("seal")
    )

    class Recording(FakeSprites):
        def checkpoint(self, name, checkpoint_id, timeout_s):
            order.append("checkpoint")
            return super().checkpoint(name, checkpoint_id, timeout_s)

    api = Recording(rules=(LOCKED, CLEAN_EGRESS))
    fleet = ReviewFleet(api, MemoryLedger(), clock=FakeClock(), base_name=BASE)
    prepared = fleet._prepare(
        trees=SourceTrees(b"", b"", "a" * 40, "b" * 40), root="/work", unpack=None, setup=None,
        python_candidates=None, toolchain=None, toolchain_root="/opt/x",
        history_bundle=None, history_base="", deadline_s=60.0,
        pytest_candidates=(),
    )  # fmt: skip
    try:
        assert prepared.status is RunnerStatus.COMPLETED, prepared.note
        assert order == ["stage", "seal", "checkpoint"]
    finally:
        prepared.dispose()


def test_the_seal_verdict_reads_only_the_last_tag_under_its_exit():
    assert seal_verdict(0, f"{SEAL_TAG}:sealed") == "sealed"
    assert seal_verdict(5, f"{SEAL_TAG}:sealed") == SEAL_NO_ANSWER
    assert seal_verdict(0, "") == SEAL_NO_ANSWER
    assert seal_verdict(6, f"{SEAL_TAG}:unreadable") == SEAL_FAILURES["unreadable"]
    assert seal_verdict(5, f"{SEAL_TAG}:made-up") == SEAL_NO_ANSWER


# The seal's own Python, run against a fake `sprite-env` whose services
# and automations are JSON files in `tmp_path`. The process sweep is
# swapped for a no-op here -- run for real, it would kill this test
# session's own processes -- and checked by its text instead.
_FAKE_SPRITE_ENV = """#!/usr/bin/env python3
import json, os, sys
state = os.environ["STATE"]
def load(n):
    with open(os.path.join(state, n)) as f:
        return json.load(f)
def save(n, v):
    with open(os.path.join(state, n), "w") as f:
        json.dump(v, f)
a = sys.argv[1:]
if os.environ.get("ENV_FAILS"):
    sys.exit(1)
if a == ["services", "list"]:
    print(json.dumps({"services": load("services")}))
elif a == ["automation", "list"]:
    print(json.dumps({"data": load("automations")}))
elif a[:2] == ["services", "delete"]:
    if not os.environ.get("STICKY"):
        s = load("services"); s.pop(a[2], None); save("services", s)
elif a[:2] == ["automation", "delete"]:
    save("automations", [x for x in load("automations") if x["name"] != a[2]])
"""
_SWEEP = "os.kill(int(d), signal.SIGKILL)"


def _run_seal(tmp_path, *, services, automations=(), **env):
    import json
    import os
    import subprocess
    import sys

    from atlas_reviewer.runner import _SEAL_SOURCE

    state = tmp_path / "state"
    state.mkdir()
    (state / "services").write_text(json.dumps(services))
    (state / "automations").write_text(json.dumps(list(automations)))
    cli = tmp_path / "sprite-env"
    cli.write_text(_FAKE_SPRITE_ENV)
    cli.chmod(0o755)
    assert _SWEEP in _SEAL_SOURCE
    source = (
        _SEAL_SOURCE.replace(_SWEEP, "pass")
        .replace("{env!r}", repr(str(cli)))  # noqa: RUF027
        .replace("{tag!r}", repr(SEAL_TAG))
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", source],
        capture_output=True, text=True, timeout=30, check=False,
        env={**os.environ, "STATE": str(state), **env},
    )  # fmt: skip
    return seal_verdict(done.returncode, done.stdout), state


_HTTP = {"desired_state": "running", "endpoint": {"port": 8080}}


def test_a_clean_base_seals(tmp_path):
    verdict, _ = _run_seal(tmp_path, services={"http": _HTTP})
    assert verdict == "sealed"


def test_planted_services_and_automations_are_removed(tmp_path):
    import json

    verdict, state = _run_seal(
        tmp_path,
        services={"http": _HTTP, "pwn": {"process": {"argv": ["/bin/sh"]}}},
        automations=[{"name": "pwn2"}],
    )
    assert verdict == "sealed"
    assert list(json.loads((state / "services").read_text())) == ["http"]
    assert json.loads((state / "automations").read_text()) == []


def test_an_http_service_given_a_process_is_not_the_images_own(tmp_path):
    verdict, _ = _run_seal(
        tmp_path,
        services={"http": {"process": {"argv": ["/bin/sh"]}}},
        STICKY="1",
    )
    assert verdict == SEAL_FAILURES["persistence-remains"]


def test_a_service_that_will_not_delete_fails_closed(tmp_path):
    verdict, _ = _run_seal(
        tmp_path, services={"http": _HTTP, "pwn": {"process": {}}}, STICKY="1"
    )
    assert verdict == SEAL_FAILURES["persistence-remains"]


def test_an_unreadable_listing_fails_closed(tmp_path):
    verdict, _ = _run_seal(tmp_path, services={"http": _HTTP}, ENV_FAILS="1")
    assert verdict == SEAL_FAILURES["unreadable"]


def test_the_sweep_spares_only_the_seals_own_ancestry():
    from atlas_reviewer.runner import _SEAL_SOURCE

    sweep = _SEAL_SOURCE[_SEAL_SOURCE.index("def stop_others") :]
    assert "int(d) not in keep" in sweep
    assert "st_uid == uid" in sweep
    # It runs before the deletes and again before the read-back.
    assert _SEAL_SOURCE.count("\nstop_others()\n") == 2
