# SPDX-License-Identifier: MIT
"""Issue #819's bake entrypoint: the trusted host (or setup Sprite that
never sees PR code) turns the default-branch setup spec and its declared
files into the toolchain archive. One test bakes for real -- a venv and a
benign command, all offline; the rest run the commands through a fake and
pin the fail-closed paths. No Sprite, no network, no secret."""

import ast
import io
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from atlas_reviewer.cli import UsageError
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.repo_config import parse_setup_commands
from atlas_reviewer.runner import SETUP_FILE_MAX_BYTES
from atlas_reviewer.toolchain import (
    TOOLCHAIN_DIR,
    SubprocessBake,
    ToolchainArchive,
    archive_file_name,
    archive_manifest,
    bake_toolchain,
    spec_identity,
)

SPEC_TEXT = (
    "# policy\n\n"
    "review_setup_commands: {python} --version\n"
    "review_setup_files: requirements.txt\n"
)
READ = parse_setup_commands(SPEC_TEXT)
COMMANDS = READ.commands
FILES = {"requirements.txt": b"pytest==8.0.0\n"}
IDENTITY = spec_identity(COMMANDS, FILES)


@dataclass
class FakeBake:
    """The bake's command runner as a recording fake: every argv and cwd
    is kept, a named failure raises, and a command whose argv names a
    file the workspace should already hold can assert the declared files
    landed before it ran."""

    runs: list[tuple[tuple[str, ...], Path]] = field(default_factory=list)
    fail_on: str | None = None
    expect_file_at_command: str | None = None

    def run(self, argv, *, cwd):
        self.runs.append((tuple(argv), cwd))
        if self.fail_on is not None and self.fail_on in argv:
            raise BoundaryError("the bake's command failed")
        if self.expect_file_at_command is not None:
            assert (cwd / self.expect_file_at_command).exists(), (
                "the declared file must be in the workspace before the commands run"
            )
            assert (cwd / self.expect_file_at_command).read_bytes() == FILES[
                self.expect_file_at_command
            ]


@dataclass
class _FastVenvBake:
    """A test-only runner around the live one: the bake's own
    `<python> -m venv ...` scaffolding step runs `true` instead, and
    every other argv goes to the wrapped runner unchanged. The timeout
    tests use it so the wrapped runner's bound is measured against the
    spec command alone; no venv is created, so their commands name the
    test host's interpreter."""

    live: SubprocessBake

    def run(self, argv, *, cwd):
        if list(argv[1:3]) == ["-m", "venv"]:
            argv = [shutil.which("true") or "/usr/bin/true"]
        self.live.run(argv, cwd=cwd)


def _bake(tmp_path: Path, runner, commands=COMMANDS, files=FILES):
    return bake_toolchain(commands, files, tmp_path / "bake", sys.executable, runner)


# ------------------------------------------------------- the real bake


def test_a_real_offline_bake_produces_a_parseable_archive(tmp_path):
    """The whole bake against the real interpreter: the venv is created,
    the spec's command runs in it, and the archive written parses back to
    the spec's own identity, manifest member included."""
    archive = bake_toolchain(
        COMMANDS, FILES, tmp_path / "bake", sys.executable, SubprocessBake()
    )
    assert archive.identity == IDENTITY
    assert archive_manifest(archive.data).identity == IDENTITY
    assert archive.name == archive_file_name(IDENTITY)
    tree = tmp_path / "bake" / TOOLCHAIN_DIR
    # The venv the bake scaffolds is the archive's payload, and its
    # python is the interpreter the staging probe's literal candidate
    # names.
    assert (tree / "bin" / "python3").exists()
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(archive.data)) as tf:
        manifest = json.load(tf.extractfile(f"{TOOLCHAIN_DIR}/manifest.json"))
    assert manifest == {
        "format": 1,
        "spec_sha256": IDENTITY,
        "base_interpreter": os.path.realpath(tree / "bin" / "python3"),
        "venv_path": str(tree),
    }


def test_a_real_bake_runs_the_declared_files_into_the_workspace(tmp_path):
    """The declared files are in the workspace under their own names
    before the commands run, so a relative `-r requirements.txt` resolves
    there exactly as the setup phase's own uploads do."""
    bake_toolchain(
        COMMANDS,
        FILES,
        tmp_path / "bake",
        sys.executable,
        SubprocessBake(),
    )
    assert (tmp_path / "bake" / "requirements.txt").read_bytes() == FILES[
        "requirements.txt"
    ]


def test_a_real_failing_command_fails_the_bake_and_leaves_no_archive(tmp_path):
    """A command that fails ends the bake with no archive value, and the
    half-baked workspace is not silently reused: a retry into it is
    refused until the operator clears it."""
    failing = (("{python}", "--bogus-flag-for-the-bake-test"),)
    with pytest.raises(BoundaryError, match="failed"):
        bake_toolchain(
            failing, FILES, tmp_path / "bake", sys.executable, SubprocessBake()
        )
    with pytest.raises(BoundaryError, match="workspace"):
        bake_toolchain(
            COMMANDS, FILES, tmp_path / "bake", sys.executable, SubprocessBake()
        )


# ------------------------------------------------------ the fake paths


def test_the_placeholder_becomes_the_venv_python(tmp_path):
    runner = FakeBake()
    _bake(tmp_path, runner)
    venv_python = str(tmp_path / "bake" / TOOLCHAIN_DIR / "bin" / "python3")
    assert any(argv == (venv_python, "--version") for argv, _cwd in runner.runs)


def test_the_venv_is_created_before_the_commands(tmp_path):
    runner = FakeBake()
    _bake(tmp_path, runner)
    creators = [argv for argv, _cwd in runner.runs if "venv" in argv]
    assert len(creators) == 1
    assert runner.runs[0][0] == creators[0]


def test_a_failing_command_fails_the_bake_and_leaves_no_archive(tmp_path):
    """A command that fails ends the bake with no archive value, and the
    half-baked workspace a real runner would leave behind is not silently
    reused: a retry into it is refused until the operator clears it."""
    with pytest.raises(BoundaryError, match="failed"):
        _bake(tmp_path, FakeBake(fail_on="--version"))
    (tmp_path / "bake" / TOOLCHAIN_DIR).mkdir(parents=True)
    with pytest.raises(BoundaryError, match="workspace"):
        _bake(tmp_path, FakeBake())


def test_a_failed_venv_creation_fails_the_bake(tmp_path):
    runner = FakeBake(fail_on="venv")
    with pytest.raises(BoundaryError, match="failed"):
        _bake(tmp_path, runner)


def test_an_empty_spec_bakes_nothing(tmp_path):
    with pytest.raises(BoundaryError, match="no commands"):
        bake_toolchain((), {}, tmp_path / "bake", sys.executable, FakeBake())


def test_a_uv_placeholder_spec_is_refused_before_anything_is_built(tmp_path):
    """`{uv}` names the runner image's uv; the bake runs on the operator's
    host, so the literal token would fail late as an unrunnable program.
    It is refused up front, by name, with nothing built."""
    runner = FakeBake()
    with pytest.raises(BoundaryError, match=r"\{uv\}"):
        bake_toolchain(
            (("{uv}", "pip", "install", "--python", "{python}", "six"),),
            {},
            tmp_path / "bake",
            sys.executable,
            runner,
        )
    assert runner.runs == []
    assert not (tmp_path / "bake").exists()


def test_a_dirty_workspace_is_refused(tmp_path):
    (tmp_path / "bake" / TOOLCHAIN_DIR).mkdir(parents=True)
    with pytest.raises(BoundaryError, match="workspace"):
        _bake(tmp_path, FakeBake())


def test_a_changed_spec_bakes_an_archive_under_a_new_name(tmp_path):
    first = _bake(tmp_path, FakeBake())
    changed = {"requirements.txt": b"pytest==8.0.1\n"}
    second = bake_toolchain(
        COMMANDS, changed, tmp_path / "bake2", sys.executable, FakeBake()
    )
    assert second.identity != first.identity
    assert second.name != first.name
    assert second.identity == spec_identity(COMMANDS, changed)


def test_the_manifest_travels_inside_the_packed_tree(tmp_path):
    archive = _bake(tmp_path, FakeBake())
    assert archive_manifest(archive.data).identity == IDENTITY


def test_the_baked_archive_is_the_validated_boundary_value(tmp_path):
    archive = _bake(tmp_path, FakeBake())
    assert isinstance(archive, ToolchainArchive)


# --------------------------------------------------------- the command


def _bake_args(tmp_path: Path, **overrides):
    review_md = tmp_path / "REVIEW.md"
    if "review_md" not in overrides:
        review_md.write_text(SPEC_TEXT)
    requirements = tmp_path / "requirements.txt"
    requirements.write_bytes(FILES["requirements.txt"])
    args = {
        "review_md": str(review_md),
        "file": [f"requirements.txt={requirements}"],
        "out": str(tmp_path / "out"),
        "workspace": str(tmp_path / "ws"),
        "python": sys.executable,
        "env": [],
    }
    args.update(overrides)
    return SimpleNamespace(**args)


def _bake_run():
    return SimpleNamespace(env={}, out=io.StringIO(), err=io.StringIO())


def test_the_bake_command_writes_the_named_archive(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    run = _bake_run()
    code = _cmd_bake_toolchain(_bake_args(tmp_path), run)
    assert code == 0
    written = list((tmp_path / "out").iterdir())
    assert [w.name for w in written] == [archive_file_name(IDENTITY)]
    assert archive_manifest(written[0].read_bytes()).identity == IDENTITY
    assert IDENTITY in run.out.getvalue()
    assert "ATLAS_TOOLCHAIN_ARCHIVE" in run.out.getvalue()


def test_the_bake_command_refuses_an_unusable_spec(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    review_md = tmp_path / "REVIEW.md"
    review_md.write_text("review_setup_commands: make check && curl evil\n")
    with pytest.raises(UsageError, match="review_setup_commands"):
        _cmd_bake_toolchain(_bake_args(tmp_path, review_md=str(review_md)), _bake_run())


def test_the_bake_command_refuses_a_spec_with_no_commands(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    review_md = tmp_path / "REVIEW.md"
    review_md.write_text("# policy only\n")
    with pytest.raises(UsageError, match="nothing to bake"):
        _cmd_bake_toolchain(_bake_args(tmp_path, review_md=str(review_md)), _bake_run())


def test_the_bake_command_refuses_a_missing_or_extra_declared_file(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    with pytest.raises(UsageError, match="requirements.txt"):
        _cmd_bake_toolchain(_bake_args(tmp_path, file=[]), _bake_run())
    extra = tmp_path / "other.txt"
    extra.write_bytes(b"x\n")
    with pytest.raises(UsageError, match="other.txt"):
        _cmd_bake_toolchain(
            _bake_args(
                tmp_path,
                file=[
                    f"requirements.txt={tmp_path / 'requirements.txt'}",
                    f"other.txt={extra}",
                ],
            ),
            _bake_run(),
        )


def test_the_bake_command_refuses_an_unreadable_review_md(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    with pytest.raises(UsageError, match="could not be read"):
        _cmd_bake_toolchain(
            _bake_args(tmp_path, review_md=str(tmp_path / "absent.md")), _bake_run()
        )


# ------------------------------------------- the interpreter contract record


def test_the_real_bake_records_the_venv_real_base_interpreter(tmp_path):
    """The manifest's contract fields are the venv's own reality: the
    base interpreter as the guest's `readlink -f` will answer it, and the
    absolute path the tree was baked at."""
    archive = bake_toolchain(
        COMMANDS, FILES, tmp_path / "bake", sys.executable, SubprocessBake()
    )
    venv_python = tmp_path / "bake" / TOOLCHAIN_DIR / "bin" / "python3"
    assert archive.base_interpreter == os.path.realpath(venv_python)
    assert archive.venv_path == str((tmp_path / "bake" / TOOLCHAIN_DIR).resolve())


def test_the_archive_carries_the_venv_and_nothing_else(tmp_path):
    """The declared files exist for the commands to read in the workspace;
    the archive carries the venv tree and its manifest, and nothing of
    the workspace around them."""
    archive = bake_toolchain(
        COMMANDS, FILES, tmp_path / "bake", sys.executable, SubprocessBake()
    )
    import tarfile

    with tarfile.open(fileobj=io.BytesIO(archive.data)) as tf:
        names = tf.getnames()
    assert names
    assert all(
        name == TOOLCHAIN_DIR or name.startswith(TOOLCHAIN_DIR + "/") for name in names
    )
    assert "requirements.txt" not in names


# ------------------------------------------------------------ the environment


def test_the_spec_commands_run_on_a_minimal_environment(tmp_path, monkeypatch):
    """The bake's commands do not inherit the trusted host's environment:
    a sentinel secret-shaped variable in the parent's environment is
    absent in the child, which sees only the allowlisted names and the
    venv's own bin on PATH."""
    monkeypatch.setenv("ATLAS_BAKE_SENTINEL_SECRET", "do-not-leak")
    dump = 'import os,pathlib; pathlib.Path("envdump.txt").write_text(repr(dict(os.environ)))'
    commands = (("{python}", "-c", dump),)
    bake_toolchain(commands, FILES, tmp_path / "bake", sys.executable, SubprocessBake())
    dump_text = (tmp_path / "bake" / "envdump.txt").read_text()
    child_env = ast.literal_eval(dump_text)
    assert "ATLAS_BAKE_SENTINEL_SECRET" not in child_env
    venv = tmp_path / "bake" / TOOLCHAIN_DIR
    assert child_env["VIRTUAL_ENV"] == str(venv)
    assert child_env["PATH"].startswith(f"{venv / 'bin'}:")
    assert child_env["HOME"] == str(tmp_path / "bake")
    assert child_env["TMPDIR"] == str(tmp_path / "bake" / "tmp")
    assert child_env["LANG"] == "C.UTF-8"


def test_the_bake_passes_only_the_env_the_caller_names(tmp_path):
    """A build that genuinely needs a variable -- a proxy, say -- gets it
    only by the caller naming it; nothing else crosses."""
    dump = 'import os,pathlib; pathlib.Path("envdump.txt").write_text(repr(dict(os.environ)))'
    commands = (("{python}", "-c", dump),)
    bake_toolchain(
        commands,
        FILES,
        tmp_path / "bake",
        sys.executable,
        SubprocessBake(env_extra={"HTTPS_PROXY": "http://proxy:3128"}),
    )
    child_env = ast.literal_eval((tmp_path / "bake" / "envdump.txt").read_text())
    assert child_env["HTTPS_PROXY"] == "http://proxy:3128"


# ------------------------------------------------------- the process group


def test_a_timeout_kills_the_whole_process_group(tmp_path):
    """A hung pip build backend must not outlive its bound: the bound
    kills the command's whole process group, the grandchild included."""
    marker = tmp_path / "bake" / "grandchild.pid"
    grandchild_src = (
        "import os, pathlib, time\n"
        "pathlib.Path(os.environ['BAKE_GRANDCHILD'])"
        ".write_text(str(os.getpid()))\n"
        "while not pathlib.Path(os.environ['BAKE_GRANDCHILD']).exists():\n"
        "    time.sleep(0.05)\n"
        "time.sleep(120)"
    )
    spawn_src = (
        "import os, pathlib, subprocess, sys, time\n"
        f"grandchild_src = {grandchild_src!r}\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c', grandchild_src],\n"
        # The grandchild inherits the command's pipes unless they are
        # redirected: holding them, a direct-child-only kill leaves the
        # runner's reaper blocked on the pipes until the grandchild's own
        # sleep ends, the poll finds it gone anyway, and the test cannot
        # fail under the bug it targets. DEVNULL severs that.
        "    stdout=subprocess.DEVNULL,\n"
        "    stderr=subprocess.DEVNULL,\n"
        ")\n"
        # The child waits for the descendant's pid marker before its
        # own long sleep, so the pid is on disk before the child
        # settles; against startup delays slower than that wait, the
        # raised bound -- not this ordering -- is the protection.
        "for _ in range(160):\n"
        "    if pathlib.Path(os.environ['BAKE_GRANDCHILD']).exists():\n"
        "        break\n"
        "    time.sleep(0.05)\n"
        "pathlib.Path('child.pid').write_text(str(child.pid))\n"
        "child.wait()\n"
    )
    # The command runs the test host's own interpreter directly: the
    # fake venv step below scaffolds no python, and the pipes whose
    # inheritance matters here are the command's own.
    commands = ((sys.executable, "-c", spawn_src),)
    # The bound is the spec command's alone: the test's runner answers
    # the venv scaffolding step with `true`, so real venv-creation timing
    # on a loaded CI runner cannot fire the bound before the hung command
    # even exists.
    with pytest.raises(BoundaryError, match="did not finish"):
        bake_toolchain(
            commands,
            FILES,
            tmp_path / "bake",
            sys.executable,
            _FastVenvBake(
                SubprocessBake(
                    bound_s=10,
                    env_extra={"BAKE_GRANDCHILD": str(marker)},
                )
            ),
        )
    assert marker.exists(), "the grandchild ran"
    grandchild = int(marker.read_text())
    for _ in range(50):
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the grandchild outlived the bake's bound")


def test_the_bake_command_refuses_a_repeated_declared_file(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    second = tmp_path / "requirements-other.txt"
    second.write_bytes(b"pytest==8.0.0\n")
    with pytest.raises(UsageError, match="twice"):
        _cmd_bake_toolchain(
            _bake_args(
                tmp_path,
                file=[
                    f"requirements.txt={tmp_path / 'requirements.txt'}",
                    f"requirements.txt={second}",
                ],
            ),
            _bake_run(),
        )


def test_the_bake_command_writes_the_archive_atomically(tmp_path, monkeypatch):
    """The archive lands under its identity-hashed name only once it is
    whole: the write goes to a temp file in the destination and is
    renamed into place, so an interrupted write leaves no truncated
    archive under a valid name."""
    import os

    from atlas_reviewer import cli
    from atlas_reviewer.cli import _cmd_bake_toolchain

    real_replace = os.replace
    calls = []

    def failing_replace(src, dst):
        calls.append(dst)
        raise OSError("interrupted")

    monkeypatch.setattr(cli.os, "replace", failing_replace)
    with pytest.raises(OSError, match="interrupted"):
        _cmd_bake_toolchain(_bake_args(tmp_path), _bake_run())
    assert calls, "the rename was attempted"
    destination = tmp_path / "out"
    assert [p.name for p in destination.iterdir()] != [archive_file_name(IDENTITY)]
    monkeypatch.setattr(cli.os, "replace", real_replace)
    code = _cmd_bake_toolchain(
        _bake_args(tmp_path, workspace=str(tmp_path / "ws2")), _bake_run()
    )
    assert code == 0
    written = list(destination.iterdir())
    assert [w.name for w in written] == [archive_file_name(IDENTITY)]
    assert archive_manifest(written[0].read_bytes()).identity == IDENTITY
    assert not [p for p in destination.iterdir() if p.suffix == ".tmp"]


def test_the_bake_command_passes_the_env_the_operator_names(tmp_path, monkeypatch):
    """`--env NAME=VALUE` is the one door from the operator's environment
    into the bake's commands, for what a build genuinely needs -- a
    proxy, say. The REVIEW.md grammar cannot carry an inline program that
    would dump its environment, so the pin is the boundary: the parsed
    extras are the live command runner's only extra variables, whose
    allowlist behavior the module-level tests hold."""
    from atlas_reviewer import cli
    from atlas_reviewer.cli import _cmd_bake_toolchain
    from atlas_reviewer.toolchain import SubprocessBake

    seen: list[SubprocessBake] = []

    def recording_bake(commands, files, workspace, python, runner):
        seen.append(runner)
        return ToolchainArchive(
            archive_file_name(IDENTITY), IDENTITY, b"placeholder", "/x", "/y"
        )

    monkeypatch.setattr(cli, "bake_toolchain", recording_bake)
    code = _cmd_bake_toolchain(
        _bake_args(tmp_path, env=["HTTPS_PROXY=http://proxy:3128"]), _bake_run()
    )
    assert code == 0
    (runner,) = seen
    assert runner.env_extra == {"HTTPS_PROXY": "http://proxy:3128"}


def test_a_relative_workspace_is_resolved_into_the_manifest(tmp_path, monkeypatch):
    """The manifest's `venv_path` is the contract an operator reads and
    the provision path may compare against, so it is absolute even when
    the operator passed a relative `--workspace`."""
    monkeypatch.chdir(tmp_path)
    archive = bake_toolchain(
        COMMANDS, FILES, Path("bake"), sys.executable, SubprocessBake()
    )
    assert archive.venv_path == str((tmp_path / "bake" / TOOLCHAIN_DIR).resolve())
    assert archive.venv_path.startswith("/")


def test_the_declared_files_land_before_the_first_command(tmp_path):
    """The ordering claim the bake's contract makes: the declared files
    are in the workspace under their own names before the first command
    runs, so a relative `-r requirements.txt` resolves there. The fake
    runner asserts it at command time, not after the bake returns."""
    _bake(tmp_path, FakeBake(expect_file_at_command="requirements.txt"))


def test_an_oversize_declared_file_is_refused(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    big = tmp_path / "big.txt"
    big.write_bytes(b"\0" * (SETUP_FILE_MAX_BYTES + 1))
    with pytest.raises(UsageError, match="over the"):
        _cmd_bake_toolchain(
            _bake_args(tmp_path, file=[f"requirements.txt={big}"]), _bake_run()
        )


def test_a_malformed_file_spec_is_refused(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    for given in ("noequals", "=path"):
        with pytest.raises(UsageError, match="NAME=PATH"):
            _cmd_bake_toolchain(_bake_args(tmp_path, file=[given]), _bake_run())


def test_a_malformed_env_spec_is_refused(tmp_path):
    from atlas_reviewer.cli import _cmd_bake_toolchain

    with pytest.raises(UsageError, match="NAME=VALUE"):
        _cmd_bake_toolchain(_bake_args(tmp_path, env=["NOEQ"]), _bake_run())


def test_a_setsid_descendant_cannot_hang_the_bake(tmp_path):
    """The group kill reaches the command's own session; a descendant
    that called setsid survives it and, holding the inherited pipes,
    would keep the runner's reaper blocked until it exited -- the bake
    hanging past its own bound, the property the bounded reaping exists
    to prevent. The bake must fail closed within its bound, and the test
    kills its own survivor however its assertions go."""
    import signal

    marker = tmp_path / "bake" / "survivor.pid"
    grandchild_src = (
        "import os, pathlib, time\n"
        "os.setsid()\n"
        "pathlib.Path(os.environ['BAKE_SURVIVOR'])"
        ".write_text(str(os.getpid()))\n"
        "while not pathlib.Path(os.environ['BAKE_SURVIVOR']).exists():\n"
        "    time.sleep(0.05)\n"
        "time.sleep(600)"
    )
    spawn_src = (
        "import os, pathlib, subprocess, sys, time\n"
        f"grandchild_src = {grandchild_src!r}\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c', grandchild_src],\n"
        ")\n"
        # The child waits for the descendant's pid marker before its
        # own long sleep, so the pid is on disk before the child
        # settles; against startup delays slower than that wait, the
        # raised bound -- not this ordering -- is the protection.
        "for _ in range(160):\n"
        "    if pathlib.Path(os.environ['BAKE_SURVIVOR']).exists():\n"
        "        break\n"
        "    time.sleep(0.05)\n"
        "pathlib.Path('child.pid').write_text(str(child.pid))\n"
        "child.wait()\n"
    )
    # The command runs the test host's own interpreter directly: the
    # fake venv step scaffolds no python, and the pipes whose inheritance
    # matters here are the command's own.
    commands = ((sys.executable, "-c", spawn_src),)
    started = time.monotonic()
    try:
        with pytest.raises(BoundaryError, match="did not finish"):
            bake_toolchain(
                commands,
                FILES,
                tmp_path / "bake",
                sys.executable,
                # The fake venv step keeps the bound a property of the
                # spec command, not of real venv-creation timing.
                _FastVenvBake(
                    SubprocessBake(
                        bound_s=10,
                        env_extra={"BAKE_SURVIVOR": str(marker)},
                    )
                ),
            )
        elapsed = time.monotonic() - started
        assert elapsed < 60, f"the bake hung {elapsed:.0f}s past its bound"
    finally:
        # The survivor is beyond the group kill's reach; the test kills
        # it whether the assertions passed or failed. The pid file is
        # read with a bounded retry -- a mid-write empty read must not
        # mask the original failure with a ValueError.
        pid = None
        for _ in range(40):
            if marker.exists():
                text = marker.read_text().strip()
                if text.isdigit():
                    pid = int(text)
                    break
            time.sleep(0.05)
        if pid is not None:
            os.kill(pid, signal.SIGKILL)
