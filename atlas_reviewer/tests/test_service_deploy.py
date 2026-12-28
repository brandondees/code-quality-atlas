# SPDX-License-Identifier: MIT
"""The webhook Fly app is a second, always-on service. The one-off fly.toml
stays without an HTTP service. These checks read the files; they do not
call Fly."""

import os
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

from atlas_reviewer.service import config_from_env
from atlas_reviewer.tests.helpers import entrypoint_with_bare_id, write_stub_id

ROOT = Path(__file__).resolve().parents[2]
SERVICE = tomllib.loads((ROOT / "fly.service.toml").read_text(encoding="utf-8"))
ONE_OFF = tomllib.loads((ROOT / "fly.toml").read_text(encoding="utf-8"))
RUNBOOK = (ROOT / "atlas_reviewer" / "deploy-service.md").read_text(encoding="utf-8")
ENTRYPOINT = ROOT / "atlas_reviewer" / "docker-entrypoint.sh"


def test_the_service_app_has_its_own_name_and_region():
    assert SERVICE["app"] == "atlas-reviewer-service"
    assert SERVICE["primary_region"] == "iad"


def test_the_http_service_stays_up_and_runs_serve():
    http = SERVICE["http_service"]
    assert http["internal_port"] == 8080
    assert http["force_https"] is True
    assert http["auto_stop_machines"] == "off"
    assert http["auto_start_machines"] is False
    assert http["processes"] == ["app"]
    assert SERVICE["processes"] == {"app": "serve"}


def test_the_service_vm_size():
    vm = SERVICE["vm"][0]
    assert vm["size"] == "shared-cpu-1x"
    # 2048 MB since 2026-12-11: a review child was OOM-killed at 830 MB
    # on 1024 MB (D1220), and the live Machine was scaled to 2048 MB with
    # `fly scale memory`. A deploy applies this file's [[vm]], so a
    # 1024mb here would undo that scale on the next release.
    assert vm["memory"] == "2048mb"


def test_the_service_env_sets_the_state_dir_and_host_and_no_port():
    assert SERVICE["env"]["ATLAS_REVIEWER_STATE_DIR"] == "/data"
    assert SERVICE["env"]["ATLAS_SERVICE_HOST"] == "0.0.0.0"
    assert "ATLAS_SERVICE_PORT" not in SERVICE["env"]


def test_the_state_volume_is_mounted_at_the_state_dir():
    mounts = SERVICE["mounts"]
    assert mounts["source"] == "atlas_reviewer_state"
    assert mounts["destination"] == "/data"
    assert mounts["initial_size"] == "1gb"
    assert mounts["processes"] == ["app"]


def test_the_health_check_is_a_get_on_health():
    check = SERVICE["http_service"]["checks"][0]
    assert check["path"] == "/health"
    assert check["method"] == "GET"


def test_the_one_off_app_publishes_nothing():
    assert "http_service" not in ONE_OFF
    assert "services" not in ONE_OFF
    assert ONE_OFF["app"] == "atlas-reviewer"


def test_the_service_kill_settings():
    assert SERVICE["kill_signal"] == "SIGINT"
    assert SERVICE["kill_timeout"] == "300s"


def _fenced(text: str) -> str:
    blocks: list[str] = []
    current: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("```"):
            if inside:
                blocks.append("\n".join(current))
                current = []
            inside = not inside
            continue
        if inside:
            current.append(line)
    return "\n".join(blocks)


def test_the_org_and_the_single_machine_flag_are_on_the_commands():
    """The org and ``--ha=false`` have to be on the fenced commands.
    Prose that names them does not count."""
    commands = _fenced(RUNBOOK)
    assert "ORG=personal" in commands.splitlines()
    assert 'flyp apps list --org "$ORG" --quiet | grep -qx "$APP" ||' in commands
    assert 'flyp apps create "$APP" --org "$ORG"' in commands
    joined = commands.replace("\\\n", " ").splitlines()
    deploys = [" ".join(line.split()) for line in joined if "flyp deploy" in line]
    # The first release, then both apps of a rollback by hand.
    assert deploys == ['flyp deploy -c fly.service.toml --app "$APP" --ha=false'] + [
        f"flyp deploy -c /tmp/fly.{app}.toml --app atlas-reviewer-{app} --ha=false"
        " --depot=false --yes --wait-timeout 10m"
        f' --image "registry.fly.io/atlas-reviewer-{app}:main-$GOOD"'
        for app in ("service", "workers")
    ]
    assert (
        'flyp ssh console --app "$APP" -C "tail -n 200 /data/service.jsonl"' in commands
    )
    assert 'flyp machine restart <id> --app "$APP"' in commands
    assert "ATLAS_GITHUB_APP_SLUG=" in commands


def test_the_runbook_names_the_child_model_settings_outside_the_secret_file():
    from atlas_reviewer.agentic_config import ENV as LIMIT_ENV

    secret = RUNBOOK.split("```text", 1)[1].split("```", 1)[0]
    flat = " ".join(RUNBOOK.split())
    kept = (
        "ATLAS_MODEL",
        "ATLAS_PROVIDERS",
        "ATLAS_ALLOW_SAFETY_RETENTION",
        "ATLAS_REQUIRE_ZDR",
        "ATLAS_KEY_CEILING_USD",
    )
    for name in kept:
        assert name in RUNBOOK
        assert name not in secret
    # The agentic limits reach the service child now (D70), so the
    # runbook names the D68 derivation knobs and the ceiling in prose;
    # they are settings, and none of them belongs in the secret file
    # block.
    for name in LIMIT_ENV.values():
        assert name not in secret
    for name in (
        "ATLAS_PER_LENS_CALLS",
        "ATLAS_PER_LENS_USD",
        "ATLAS_REVIEW_CEILING_USD",
    ):
        assert name in flat
    assert "ATLAS_SERVICE_MODE" in flat
    assert "ATLAS_SERVICE_DEADLINE_S" in flat
    assert "opts into provider retention" in flat
    assert "D25's ceilings apply: 3 calls, $3, and 200,000 input tokens" in flat
    assert "read-only installation token" in flat
    decisions = (ROOT / "docs/open-questions.md").read_text(encoding="utf-8")
    d53 = decisions[decisions.index("- **D53") :].splitlines()[0]
    for name in kept:
        assert name in d53
    for name in LIMIT_ENV.values():
        assert name not in d53
    reversibility = d53.split("**Reversibility.**", 1)[1].split("**Open:**", 1)[0]
    assert "sweep --runner NAME --force-live" in reversibility
    assert "--event" not in reversibility
    d57 = decisions[decisions.index("- **D57") :].splitlines()[0]
    update = d57.split("**Update (2026-11-14, D53):**", 1)[1]
    assert "does not receive the agentic limit variables" in update
    assert "never read `ATLAS_MAX_OUTPUT_TOKENS`" in update
    assert (
        "receives exactly `ATLAS_MODEL`, `ATLAS_PROVIDERS`, "
        "`ATLAS_ALLOW_SAFETY_RETENTION`, `ATLAS_REQUIRE_ZDR`, and "
        "`ATLAS_KEY_CEILING_USD`"
    ) in update
    assert "route and limit variables" not in update
    readme = (ROOT / "atlas_reviewer/README.md").read_text(encoding="utf-8")
    webhook = readme.split("## Webhook service", 1)[1].split("\n## ", 1)[0]
    webhook_flat = " ".join(webhook.split())
    for name in kept:
        assert name in webhook_flat
    assert "D25's ceilings apply: 3 calls, $3, and 200,000 input tokens" in webhook_flat
    # The service child reads the agentic limits now (D70), so the
    # webhook section names the mode switch, the deadline switch and the
    # D68 ceiling, and refers to the rest of the limit variables as a set.
    for name in ("ATLAS_SERVICE_MODE", "ATLAS_SERVICE_DEADLINE_S"):
        assert name in webhook_flat
    assert "ATLAS_REVIEW_CEILING_USD" in webhook_flat
    assert "the agentic limit variables" in webhook_flat
    assert "and the agentic limit variables" not in readme


def test_the_runbook_names_the_secret_the_org_and_the_webhook():
    flat = " ".join(RUNBOOK.split())
    for text in (
        "ATLAS_GITHUB_WEBHOOK_SECRET",
        "org `personal`",
        "Do not run `fly secrets deploy`",
        "flyp secrets import --stage --app",
        "flyp deploy -c fly.service.toml --app",
        "--ha=false",
        "/webhook",
        "Pull requests",
        "brandondees/code-quality-atlas",
        "COMMENT",
        "auto_stop_machines",
        "$6.70",
        "atlas_reviewer_state",
        "chowns that directory to uid 10001",
        "leave `app` in `fly.service.toml` unchanged",
        "deletes the app's volumes",
        "Do not `fly deploy` it for the webhook",
        "the three `ATLAS_GITHUB_APP_*` values and `ATLAS_GITHUB_INSTALLATION_ID`",
    ):
        assert text in flat, text


def test_serve_runs_the_service_module_and_not_the_one_off_cli(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    recorded = tmp_path / "argv"
    program = bindir / "python"
    program.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$@" > "$RECORD"\n',
        encoding="utf-8",
    )
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    subprocess.run(["sh", "-n", str(ENTRYPOINT)], check=True)
    # `id` is an absolute `/usr/bin/id` call in the real file, so a
    # caller-controlled PATH only reaches it via a copy. The copy exists
    # to keep this test's own process uid (0 in an agent sandbox or root
    # dev container, non-root in CI) from deciding whether the real
    # entrypoint's uid-10001-only root branch runs here -- this test is
    # about "serve" dispatch, not the privilege drop (see #994).
    script = tmp_path / "entrypoint.sh"
    script.write_text(entrypoint_with_bare_id(ENTRYPOINT.read_text(encoding="utf-8")))
    write_stub_id(bindir)
    env = os.environ.copy()
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
    env["RECORD"] = str(recorded)
    subprocess.run(["sh", str(script), "serve"], check=True, env=env)
    assert recorded.read_text(encoding="utf-8").splitlines() == [
        "-m",
        "atlas_reviewer.service",
    ]


def test_the_entrypoint_chowns_the_volume_before_dropping_root():
    """The root tools are absolute paths, so a caller-controlled PATH
    cannot substitute ``chown`` or ``setpriv`` while the process is root.
    ``chown -h`` does not follow a symlink at the state path."""
    text = ENTRYPOINT.read_text(encoding="utf-8")
    subprocess.run(["sh", "-n", str(ENTRYPOINT)], check=True)
    assert "/usr/bin/id -u" in text
    assert "/usr/bin/mkdir -p" in text
    assert "/usr/bin/chown -h 10001:10001" in text
    assert "chown 10001:10001" not in text.replace("chown -h 10001:10001", "")
    drop = (
        "/usr/bin/setpriv --reuid=10001 --regid=10001 --init-groups "
        "--inh-caps=-all --no-new-privs --bounding-set=-all --ambient-caps=-all"
    )
    assert drop in " ".join(text.split())


def test_serve_exits_2_when_the_state_dir_is_not_writable(tmp_path):
    from atlas_reviewer.service import serve

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": "x" * 16,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(blocked),
    }
    lines: list[str] = []
    assert serve(config_from_env(env), env, log=lines.append) == 2
    assert any("not writable" in line for line in lines)


def test_the_real_module_exits_2_when_no_atlas_env_is_set():
    """Runs the real module, not a stub interpreter. Without the
    ``__main__`` guard, ``python -m atlas_reviewer.service`` exits 0 and
    never reaches the webhook-secret check."""
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("ATLAS_")
    }
    proc = subprocess.run(
        [sys.executable, "-m", "atlas_reviewer.service"],
        env=env,
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 2
    assert b"webhook secret" in proc.stderr


def test_d53_counts_every_active_job_state():
    text = (ROOT / "docs/open-questions.md").read_text(encoding="utf-8")
    entry = text[text.index("- **D53") :].splitlines()[0]
    d48 = text[text.index("- **D48") :].splitlines()[0]
    runbook = (ROOT / "atlas_reviewer/deploy-service.md").read_text(encoding="utf-8")
    plan = (ROOT / "docs/plans/2026-11-12-webhook-service-mode.md").read_text(
        encoding="utf-8"
    )
    # D48 uses the same state list. This sentence is D53's own.
    phrase = "The queue refuses a new job when 2,000 active jobs"
    assert phrase in entry
    assert phrase not in d48
    states = "(`queued`, `running`, `post_pending`, `posting`)"
    for document in (entry, runbook, plan):
        assert states in document
        assert "already queued or running" not in document
        assert "2,000 plus those superseded jobs" in document
        assert "at most the worker concurrency" in document
    assert "**Reversibility.**" in entry
    assert "$0.15 per month" in entry
    assert "entrypoint chowns" in entry


def test_teardown_disables_the_webhook_before_it_sweeps():
    """The operational steps stay in order. Explanatory sentences can
    move without failing this check."""
    teardown = RUNBOOK.split("## Tear down", 1)[1]
    steps = (
        "Disable the GitHub App webhook",
        (
            "flyp machine stop <id> --app "
            '"$APP" --signal SIGINT --timeout 300 --wait-timeout 330s'
        ),
        "do not sweep",
        "exit 1",
        'python -m atlas_reviewer sweep --runner "$RUNNER" --force-live',
        'flyp apps destroy "$APP" --yes',
    )
    positions = [teardown.index(step) for step in steps]
    assert positions == sorted(positions)
    assert len(set(positions)) == len(positions)
    stop_at = teardown.index(steps[1])
    sweep_at = teardown.index(steps[4])
    branch = teardown[stop_at:sweep_at]
    assert branch.index("then") < branch.index("exit 1") < branch.index("\nfi\n")
    assert "sweep --event" not in teardown
    assert "cqa-rev-pr<PR>-<first 12 of the head SHA>" in teardown
    assert "Sprites console" in teardown
    assert "runner named" in teardown
    assert "/data/service.jsonl" in teardown
    assert "The command waits that long" not in teardown
    one_off = (ROOT / "atlas_reviewer/deploy-fly.md").read_text(encoding="utf-8")
    assert "The review child receives these names" not in one_off
    assert "webhook service's review child" in one_off
    assert "one-off Machine is the review process itself" in one_off


def test_the_kill_timeout_covers_sprite_cleanup():
    import inspect

    from atlas_reviewer.runner import CLEANUP_BUDGET_S
    from atlas_reviewer.service import Worker
    from atlas_reviewer.service_run import _KILL_WAIT_S, CLEANUP_WAIT_S, STOP_WAIT_S
    from atlas_reviewer.sprites_api import SpritesClient

    window = inspect.signature(SpritesClient.__init__).parameters["timeout_s"].default
    assert CLEANUP_WAIT_S >= CLEANUP_BUDGET_S + window
    assert inspect.signature(Worker.stop).parameters["timeout"].default == STOP_WAIT_S
    # The worker's thread waits the cleanup out, kills, waits again, and only
    # then writes the review's last lines (issue #1528).
    assert STOP_WAIT_S > CLEANUP_WAIT_S + _KILL_WAIT_S
    number = SERVICE["kill_timeout"]
    assert number.endswith("s")
    assert int(number[:-1]) >= CLEANUP_WAIT_S


def test_the_kill_timeout_covers_the_drain_then_the_cleanup():
    """#1142: a stop first drains, then cancels and cleans up, then the
    parent exits. All three fit inside Fly's kill_timeout, whose maximum
    is 300 seconds."""
    from atlas_reviewer.service import SHUTDOWN_DRAIN_S
    from atlas_reviewer.service_run import CLEANUP_WAIT_S, STOP_WAIT_S

    seconds = int(SERVICE["kill_timeout"].removesuffix("s"))
    assert seconds <= 300
    assert SHUTDOWN_DRAIN_S > 0
    assert SHUTDOWN_DRAIN_S + CLEANUP_WAIT_S + 30 <= seconds
    assert SHUTDOWN_DRAIN_S + STOP_WAIT_S + 20 <= seconds


def test_the_release_command_waits_for_the_service_to_go_idle():
    """#1142: the release command polls this app's own /status, through
    the entrypoint's wait-idle branch, and the deploy's command timeout
    outlasts its wait."""
    from atlas_reviewer.service import STATUS_ROUTE

    deploy = SERVICE["deploy"]
    words = deploy["release_command"].split()
    assert words[0] == "wait-idle"
    url = words[words.index("--url") + 1]
    assert url == f"https://{SERVICE['app']}.fly.dev{STATUS_ROUTE}"
    wait_s = float(words[words.index("--timeout") + 1])
    timeout = deploy["release_command_timeout"]
    assert timeout.endswith("m")
    assert int(timeout[:-1]) * 60 >= wait_s + 120
    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert 'if [ "${1:-}" = "wait-idle" ]; then' in text
    assert "exec python -m atlas_reviewer.service_wait_idle" in text


def test_the_fly_host_is_what_config_from_env_binds():
    """A hardcoded loopback would still match the TOML string and leave
    the proxy with nothing to reach."""
    assert SERVICE["env"]["ATLAS_SERVICE_HOST"] == "0.0.0.0"
    config = config_from_env(
        {
            "ATLAS_GITHUB_WEBHOOK_SECRET": "x" * 16,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_SERVICE_HOST": "0.0.0.0",
        }
    )
    assert config.host == "0.0.0.0"
    loopback = config_from_env(
        {
            "ATLAS_GITHUB_WEBHOOK_SECRET": "x" * 16,
            "ATLAS_SERVICE_PROVIDER": "offline",
        }
    )
    assert loopback.host == "127.0.0.1"


def test_a_non_8080_port_is_refused_and_the_toml_checks_8080():
    """The Fly health check and ``internal_port`` are read from the file.
    A process told to listen elsewhere exits before it binds."""
    assert SERVICE["http_service"]["internal_port"] == 8080
    assert SERVICE["http_service"]["checks"][0]["path"] == "/health"
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("ATLAS_")
    }
    env["ATLAS_GITHUB_WEBHOOK_SECRET"] = "x" * 16
    env["ATLAS_SERVICE_PROVIDER"] = "offline"
    env["ATLAS_SERVICE_PORT"] = "9090"
    proc = subprocess.run(
        [sys.executable, "-m", "atlas_reviewer.service"],
        env=env,
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 2
    assert b"8080" in proc.stderr
