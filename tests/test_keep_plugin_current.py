# SPDX-License-Identifier: MIT
# tests/test_keep_plugin_current.py
"""Regression tests for #310: tooling/keep-plugin-current.sh had no test
file, unlike every other script in tooling/ with real branching logic
(arg parsing, plugin@marketplace split-and-validate, a jq-driven walk over
every project scope, per-scope failure tracking that must not `set -e`-
abort). Covers arg parsing, the missing-claude/missing-jq failure paths,
and the per-scope update walk (including a failing scope not aborting the
rest)."""

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tooling" / "keep-plugin-current.sh"

DEFAULT_PLUGIN = "code-quality-atlas@code-quality-atlas"


def _run(args, env, timeout=10):
    return subprocess.run(
        [str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )


def _minimal_path_env(
    tmp_path, include=("bash", "jq", "awk", "cat", "cd", "sh", "mkdir", "rmdir")
):
    """A PATH containing only the named real coreutils, symlinked into a
    fresh directory -- so a command's absence (e.g. no `claude`) is genuine,
    not just shadowed by a fuller ambient PATH."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for tool in include:
        found = shutil.which(tool)
        if found:
            (fake_bin / tool).symlink_to(found)
    return str(fake_bin)


def _fake_claude(tmp_path, fake_bin_dir, log_path):
    """A stand-in `claude` CLI that records every invocation (cwd + args) to
    log_path, and fails only when run from a project directory containing a
    `.should_fail` marker file -- so tests can control which scope fails
    without needing the real `claude` binary or network access."""
    script = fake_bin_dir / "claude"
    script.write_text(
        "#!/usr/bin/env bash\n"
        f'echo "$PWD|$*" >> "{log_path}"\n'
        '[ -f ".should_fail" ] && exit 1\n'
        "exit 0\n"
    )
    script.chmod(0o755)


def _read_log(log_path):
    if not log_path.exists():
        return []
    return [line for line in log_path.read_text().splitlines() if line]


def test_help_prints_header_and_exits_0_without_claude_or_jq(tmp_path):
    # --help must work even before check_requirements ever runs, since a
    # user checking usage shouldn't need claude/jq installed first.
    env = {
        "PATH": _minimal_path_env(tmp_path, include=("bash", "awk", "cat")),
        "HOME": str(tmp_path),
    }
    result = _run(["--help"], env)
    assert result.returncode == 0
    assert "keep-plugin-current.sh" in result.stdout
    assert "--user-only" in result.stdout


def test_unknown_option_fails_with_exit_2(tmp_path):
    env = {"PATH": _minimal_path_env(tmp_path), "HOME": str(tmp_path)}
    result = _run(["--bogus"], env)
    assert result.returncode == 2
    assert "unknown option: --bogus" in result.stderr


def test_plugin_arg_missing_marketplace_fails_with_exit_2(tmp_path):
    env = {"PATH": _minimal_path_env(tmp_path), "HOME": str(tmp_path)}
    result = _run(["just-a-plugin-name"], env)
    assert result.returncode == 2
    assert "expected <plugin@marketplace>, got: just-a-plugin-name" in result.stderr


def test_missing_claude_binary_exits_1(tmp_path):
    # jq present, claude absent -- the exact "operator hasn't installed the
    # CLI yet" case check_requirements exists to catch.
    env = {"PATH": _minimal_path_env(tmp_path), "HOME": str(tmp_path)}
    result = _run([], env)
    assert result.returncode == 1
    assert "required command not found: claude" in result.stderr


def test_missing_jq_exits_1(tmp_path):
    fake_bin_dir = Path(
        _minimal_path_env(tmp_path, include=("bash", "cat", "cd", "sh"))
    )
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)
    env = {"PATH": str(fake_bin_dir), "HOME": str(tmp_path)}
    result = _run([], env)
    assert result.returncode == 1
    assert "required command not found: jq" in result.stderr
    # Must fail before ever invoking claude.
    assert _read_log(log_path) == []


def test_user_only_skips_project_scope_and_uses_default_plugin(tmp_path):
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    (claude_config_dir / "plugins").mkdir(parents=True)
    proj = tmp_path / "some-project"
    proj.mkdir()
    (claude_config_dir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    DEFAULT_PLUGIN: [
                        {"scope": "user"},
                        {"scope": "project", "projectPath": str(proj)},
                    ]
                }
            }
        )
    )

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run(["--user-only"], env)

    assert result.returncode == 0, result.stderr
    calls = _read_log(log_path)
    assert len(calls) == 2  # marketplace update + user-scope update, no project scope
    assert any(f"marketplace update {DEFAULT_PLUGIN.split('@')[1]}" in c for c in calls)
    assert any("--scope user" in c for c in calls)
    assert not any("--scope project" in c for c in calls)


def test_walks_every_project_scope_from_installed_plugins_json(tmp_path):
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    (claude_config_dir / "plugins").mkdir(parents=True)
    proj_a = tmp_path / "proj-a"
    proj_a.mkdir()
    proj_b = tmp_path / "proj-b"
    proj_b.mkdir()
    missing_proj = tmp_path / "does-not-exist"
    (claude_config_dir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    DEFAULT_PLUGIN: [
                        {"scope": "project", "projectPath": str(proj_a)},
                        {"scope": "project", "projectPath": str(proj_b)},
                        {"scope": "project", "projectPath": str(missing_proj)},
                        {"scope": "user"},  # not a project scope
                    ]
                }
            }
        )
    )

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run([], env)

    assert result.returncode == 0, result.stderr
    calls = _read_log(log_path)
    project_calls = [c for c in calls if "--scope project" in c]
    assert len(project_calls) == 2
    assert any(c.startswith(f"{proj_a}|") for c in project_calls)
    assert any(c.startswith(f"{proj_b}|") for c in project_calls)
    assert f"skipped (project path missing): {missing_proj}" in result.stderr


def test_one_failing_project_scope_does_not_abort_remaining_updates(tmp_path):
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    (claude_config_dir / "plugins").mkdir(parents=True)
    failing_proj = tmp_path / "failing-proj"
    failing_proj.mkdir()
    (failing_proj / ".should_fail").touch()
    ok_proj = tmp_path / "ok-proj"
    ok_proj.mkdir()
    (claude_config_dir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    DEFAULT_PLUGIN: [
                        {"scope": "project", "projectPath": str(failing_proj)},
                        {"scope": "project", "projectPath": str(ok_proj)},
                    ]
                }
            }
        )
    )

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run([], env)

    # set -u only; the script deliberately avoids set -e so one failing
    # scope must not stop the loop -- both scopes get attempted.
    calls = _read_log(log_path)
    project_calls = [c for c in calls if "--scope project" in c]
    assert len(project_calls) == 2
    assert any(c.startswith(f"{ok_proj}|") for c in project_calls)
    # The overall run reports failure so an operator doesn't think every
    # scope is current when one genuinely isn't.
    assert result.returncode == 1
    assert "Error: one or more updates failed" in result.stderr


def test_missing_installed_plugins_json_is_tolerated(tmp_path):
    # Nothing recorded yet (e.g. a fresh machine): there is nothing to update,
    # which is not an error (#1489).
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    claude_config_dir.mkdir()

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run([], env)

    assert result.returncode == 0, result.stderr
    assert "Nothing to update" in result.stdout
    assert _read_log(log_path) == []


def test_malformed_installed_plugins_json_fails_run_instead_of_silent_done(tmp_path):
    # #389: a malformed/unparseable installed_plugins.json used to be
    # tolerated the same way a genuinely *missing* file is -- jq's stderr was
    # silenced, its exit status unchecked, and the loop over project scopes
    # ran zero times either way, so the script still printed "Done." Zero
    # project scopes actually got checked, but nothing said so. A malformed
    # file must now fail the run.
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    (claude_config_dir / "plugins").mkdir(parents=True)
    (claude_config_dir / "plugins" / "installed_plugins.json").write_text(
        "{ this is not valid json"
    )

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run([], env)

    assert result.returncode == 1
    assert "could not read the installs" in result.stderr
    assert "Done." not in result.stdout
    # No project scope was attempted -- the file couldn't be read at all.
    calls = _read_log(log_path)
    assert not [c for c in calls if "--scope project" in c]


def test_explicit_plugin_argument_overrides_default(tmp_path):
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    (claude_config_dir / "plugins").mkdir(parents=True)
    (claude_config_dir / "plugins" / "installed_plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    "some-other-plugin@some-other-marketplace": [{"scope": "user"}],
                    DEFAULT_PLUGIN: [{"scope": "user"}],
                }
            }
        )
    )

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run(["some-other-plugin@some-other-marketplace", "--user-only"], env)

    assert result.returncode == 0, result.stderr
    calls = _read_log(log_path)
    assert any("some-other-plugin@some-other-marketplace" in c for c in calls)
    assert not any(DEFAULT_PLUGIN in c for c in calls)


# --- #389 round-1 finding: moving the SessionStart throttle stamp to
# "written only after success" (fixing the silent-failure bug) widens the
# window in which two session starts in quick succession could each launch
# a concurrent run. A single-instance mkdir-based lock closes that.


def test_second_concurrent_run_skips_while_lock_is_held(tmp_path):
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    claude_config_dir.mkdir()
    # Simulate a run already in progress by pre-creating the lock directory
    # this script itself would have created.
    (claude_config_dir / ".keep-plugin-current.lock").mkdir()

    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }
    result = _run([], env)

    # Nonzero, not 0: the SessionStart wrapper only stamps the throttle on a
    # 0 exit, specifically so a run that skipped due to lock contention never
    # resets the throttle on the in-progress run's behalf (CodeRabbit round-2
    # finding on #389).
    assert result.returncode == 1
    assert "appears to be in progress" in result.stderr
    # No update was attempted while another run holds the lock.
    assert not log_path.exists() or _read_log(log_path) == []
    # The pre-existing lock (held by "someone else" in this scenario) is left
    # alone -- this run never created it, so it must not remove it either.
    assert (claude_config_dir / ".keep-plugin-current.lock").is_dir()


def test_lock_is_released_after_a_normal_run_so_the_next_one_can_proceed(tmp_path):
    fake_bin_dir = Path(_minimal_path_env(tmp_path))
    log_path = tmp_path / "claude.log"
    _fake_claude(tmp_path, fake_bin_dir, log_path)

    claude_config_dir = tmp_path / "dot-claude"
    claude_config_dir.mkdir()
    env = {
        "PATH": str(fake_bin_dir),
        "HOME": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(claude_config_dir),
    }

    first = _run([], env)
    assert first.returncode == 0, first.stderr
    assert not (claude_config_dir / ".keep-plugin-current.lock").exists()

    # A second, later run must not be blocked by a lock the first run left
    # behind -- it released it on exit.
    second = _run([], env)
    assert second.returncode == 0, second.stderr
    assert "appears to be in progress" not in second.stderr


# --- #1489: each install is updated at the scope it has, and the closing line
# says what happened to it.


class _Installed:
    """A config folder with a real marketplace clone, one commit past `old`, and a
    `claude` that moves the installs whose project folder has a `.moves` file."""

    def __init__(self, tmp_path):
        self.bin = Path(_minimal_path_env(tmp_path))
        for tool in ("git", "mv"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.log = tmp_path / "claude.log"
        self.config = tmp_path / "dot-claude"
        clone = self.config / "plugins" / "marketplaces" / "code-quality-atlas"
        clone.mkdir(parents=True)
        git = ["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@e.x"]
        subprocess.run([*git, "init", "-q"], check=True)
        for message in ("old", "new"):
            commit = [*git, "commit", "-q", "--allow-empty", "-m", message]
            subprocess.run(commit, check=True)
        self.old, self.head = subprocess.run(
            [*git, "rev-parse", "HEAD~", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
        self.file = self.config / "plugins" / "installed_plugins.json"
        claude = self.bin / "claude"
        claude.write_text(
            "#!/usr/bin/env bash\n"
            f'echo "$PWD|$*" >> "{self.log}"\n'
            '[ "$2" = update ] && [ -f .moves ] || exit 0\n'
            f'jq --arg p "$PWD" \'(.plugins[][] | select(.projectPath == $p)'
            f' | .gitCommitSha) = "{self.head}"\' "{self.file}" > "{self.file}.new"\n'
            f'mv "{self.file}.new" "{self.file}"\n'
        )
        claude.chmod(0o755)

    def run(self, *entries, **env_extra):
        self.file.write_text(json.dumps({"plugins": {DEFAULT_PLUGIN: entries}}))
        env = {
            "PATH": str(self.bin),
            "HOME": str(self.config.parent),
            "CLAUDE_CONFIG_DIR": str(self.config),
            **env_extra,
        }
        return _run([], env)


def _project(tmp_path, name, *, moves):
    folder = tmp_path / name
    folder.mkdir()
    if moves:
        (folder / ".moves").touch()
    return str(folder)


def test_project_only_install_never_touches_the_user_scope(tmp_path):
    installed = _Installed(tmp_path)
    proj = _project(tmp_path, "proj", moves=True)
    result = installed.run(
        {"scope": "project", "projectPath": proj, "gitCommitSha": "a" * 40}
    )
    assert result.returncode == 0, result.stderr
    assert not [c for c in _read_log(installed.log) if "--scope user" in c]
    assert f"Updated: {'a' * 12} -> {installed.head[:12]}" in result.stdout
    assert "Done. Restart Claude" in result.stdout


def test_local_scope_install_is_updated_from_its_own_folder(tmp_path):
    installed = _Installed(tmp_path)
    proj = _project(tmp_path, "a project", moves=True)
    result = installed.run(
        {"scope": "local", "projectPath": proj, "gitCommitSha": "a" * 40}
    )
    assert result.returncode == 0, result.stderr
    calls = _read_log(installed.log)
    assert f"{proj}|plugin update {DEFAULT_PLUGIN} --scope local" in calls


def test_an_update_that_moves_nothing_is_not_called_done(tmp_path):
    installed = _Installed(tmp_path)
    stuck = _project(tmp_path, "stuck", moves=False)
    moved = _project(tmp_path, "moved", moves=True)
    result = installed.run(
        {"scope": "project", "projectPath": stuck, "gitCommitSha": installed.old},
        {"scope": "project", "projectPath": moved, "gitCommitSha": installed.old},
        # Set by a caller that sits in another repo; not the clone's.
        GIT_DIR=str(tmp_path / "elsewhere"),
    )
    assert result.returncode == 0, result.stderr
    assert "Done" not in result.stdout
    assert f"Still behind (project scope: {stuck})" in result.stderr
    assert moved not in result.stderr


def test_a_current_install_is_reported_as_current(tmp_path):
    installed = _Installed(tmp_path)
    result = installed.run({"scope": "user", "gitCommitSha": installed.head})
    assert result.returncode == 0, result.stderr
    assert "Already current; nothing to apply." in result.stdout
    assert "Done" not in result.stdout


def test_an_install_from_another_repo_is_not_called_behind(tmp_path):
    """A marketplace entry can name another repo; the recorded commit is then
    that repo's, and the clone's newest says nothing about it."""
    installed = _Installed(tmp_path)
    result = installed.run({"scope": "user", "gitCommitSha": "a" * 40})
    assert result.returncode == 0, result.stderr
    assert "Did not move (aaaaaaaaaaaa); cannot tell" in result.stderr
    assert "Not current" not in result.stderr
    assert result.stdout.splitlines()[-1].startswith("Updating")


def test_an_install_with_no_recorded_commit_is_not_called_done(tmp_path):
    result = _Installed(tmp_path).run({"scope": "user"})
    assert result.returncode == 0, result.stderr
    assert "no commit is recorded for it" in result.stderr
    assert "Cannot tell whether 1 install(s) above are current" in result.stderr
    assert "Done" not in result.stdout


def test_a_run_that_could_update_nothing_says_so(tmp_path):
    gone = str(tmp_path / "gone")
    result = _Installed(tmp_path).run({"scope": "project", "projectPath": gone})
    assert result.returncode == 0, result.stderr
    assert f"skipped (project path missing): {gone}" in result.stderr
    assert "Nothing updated: no install of" in result.stderr
