# SPDX-License-Identifier: MIT
"""The owner-side environment validator (D1208): the
`review_verify_commands:` parse, the build-then-verify order, where each
command runs from, the record, and the CLI's exit codes. Offline: a
recording fake runs the commands, except two tests that run a real
`{python} -c` subprocess."""

import contextlib
import json
import sys
from pathlib import Path

import pytest

from atlas_reviewer import env_validate, runner
from atlas_reviewer.env_validate import (
    EXIT_FAILING,
    EXIT_USAGE,
    EXIT_VALIDATED,
    SubprocessCommands,
    main,
    substitute,
    validate,
)
from atlas_reviewer.repo_config import (
    DEFAULT_VERIFY,
    SetupRead,
    VerifyRead,
    parse_verify_commands,
    read_repo_config,
)
from atlas_reviewer.toolchain import spec_identity

from .helpers import source_tarball

# ------------------------------------------------------------------ parse


def test_a_verify_line_parses_in_the_setup_grammar():
    read = parse_verify_commands(
        "review_verify_commands: {python} -m pytest --collect-only -q, "
        "{uv} --version   # proves the tools\n"
    )
    assert read == VerifyRead(
        (("{python}", "-m", "pytest", "--collect-only", "-q"), ("{uv}", "--version"))
    )


@pytest.mark.parametrize("text", [None, "", "# policy\nreview_ceiling_usd: 5\n"])
def test_no_verify_line_reads_as_no_verify_commands(text):
    assert parse_verify_commands(text) == DEFAULT_VERIFY


@pytest.mark.parametrize(
    "raw",
    [
        "review_verify_commands:\n",
        "review_verify_commands: pytest; rm -rf /\n",
        "review_verify_commands: ruff ../escape\n",
        "review_verify_commands: ruff --version, ruff --version\n",
        "review_verify_commands: ruff --version\nreview_verify_commands: mypy\n",
        "review_verify_commands: ruff {uv}\n",
    ],
)
def test_an_unusable_verify_line_drops_every_command_with_a_note(raw):
    read = parse_verify_commands(raw)
    assert read.commands == ()
    assert read.notes and "review_verify_commands:" in read.notes[0]
    assert "rm -rf" not in read.notes[0] and "escape" not in read.notes[0]


def test_the_verify_key_draws_no_unsupported_note_in_the_merge_base_read():
    tarball = source_tarball(
        {"REVIEW.md": b"review_verify_commands: ruff --version\n"},
        top="example-app",
    )
    assert read_repo_config(tarball).unsupported_notes == ()


def test_the_bounds_mirror_the_runners_own():
    assert env_validate.COMMAND_BOUND_S == runner.SETUP_BOUND_S
    assert env_validate.FILE_MAX_BYTES == runner.SETUP_FILE_MAX_BYTES


# ---------------------------------------------------------------- validate


class FakeCommands:
    def __init__(self, exits=None):
        self.exits = exits or {}
        self.calls: list[tuple[tuple[str, ...], Path, set[str]]] = []

    def run(self, argv, *, cwd):
        seen = {p.name for p in cwd.iterdir()} if cwd.is_dir() else set()
        self.calls.append((tuple(argv), cwd, seen))
        return self.exits.get(argv[-1], 0), f"out of {argv[-1]}", ""


SETUP = SetupRead(
    (("{python}", "-m", "pip", "install", "-r", "req.txt"),), ("req.txt",)
)
VERIFY = VerifyRead((("{python}", "-m", "pytest", "--collect-only"), ("ruff", "check")))
FILES = {"req.txt": b"pytest\n"}


def _validate(tmp_path, fake, setup=SETUP, verify=VERIFY, files=FILES, uv="/bin/uv"):
    neutral = tmp_path / "neutral"
    neutral.mkdir()
    repo = tmp_path / "repo"
    repo.mkdir()
    record = validate(
        setup, verify, files,
        repo_root=repo, neutral_dir=neutral, python="/py", uv=uv, commands=fake,
    )  # fmt: skip
    return record, neutral, repo


def test_setup_runs_from_a_neutral_dir_holding_only_the_declared_files(tmp_path):
    fake = FakeCommands()
    record, neutral, repo = _validate(tmp_path, fake)
    assert record.state == "validated"
    (setup_argv, setup_cwd, setup_seen), *verify_calls = fake.calls
    assert setup_argv == ("/py", "-m", "pip", "install", "-r", "req.txt")
    assert setup_cwd == neutral and setup_seen == {"req.txt"}
    assert (neutral / "req.txt").read_bytes() == b"pytest\n"
    assert [cwd for _, cwd, _ in verify_calls] == [repo, repo]
    assert record.identity == spec_identity(SETUP.commands, FILES)


def test_a_failed_setup_command_stops_before_any_verify_command(tmp_path):
    fake = FakeCommands(exits={"req.txt": 1})
    record, _, _ = _validate(tmp_path, fake)
    assert record.state == "failing"
    assert len(fake.calls) == 1
    assert [r.phase for r in record.results] == ["setup"]
    assert "verify command were not run" in record.note


def test_every_verify_command_runs_even_after_one_fails(tmp_path):
    fake = FakeCommands(exits={"--collect-only": 4})
    record, _, _ = _validate(tmp_path, fake)
    assert record.state == "failing"
    assert [r.exit_code for r in record.results] == [0, 4, 0]
    assert record.note == "1 verify command failed"


def test_a_uv_command_with_no_uv_fails_by_name_without_running(tmp_path):
    fake = FakeCommands()
    setup = SetupRead((("{uv}", "pip", "install", "x"),), ())
    record, _, _ = _validate(tmp_path, fake, setup=setup, files={}, uv=None)
    assert record.state == "failing" and fake.calls == []
    assert "no uv" in record.results[0].note


def test_nothing_declared_is_unvalidated_and_runs_nothing(tmp_path):
    fake = FakeCommands()
    record, _, _ = _validate(
        tmp_path, fake, setup=SetupRead((), ()), verify=DEFAULT_VERIFY, files={}
    )
    assert record.state == "unvalidated" and fake.calls == []


def test_a_verify_only_spec_validates_without_a_setup_phase(tmp_path):
    fake = FakeCommands()
    record, _, repo = _validate(tmp_path, fake, setup=SetupRead((), ()), files={})
    assert record.state == "validated"
    assert [cwd for _, cwd, _ in fake.calls] == [repo, repo]


def test_a_declared_file_in_a_subdirectory_lands_under_its_own_path(tmp_path):
    fake = FakeCommands()
    setup = SetupRead((("make", "deps"),), ("ci/req.txt",))
    _, neutral, _ = _validate(tmp_path, fake, setup=setup, files={"ci/req.txt": b"x"})
    assert (neutral / "ci" / "req.txt").read_bytes() == b"x"


def test_substitute_binds_python_anywhere_and_uv_as_the_program():
    assert substitute(["{uv}", "pip", "--python", "{python}"], "/py", "/uv") == [
        "/uv", "pip", "--python", "/py",
    ]  # fmt: skip
    assert substitute(["{uv}", "x"], "/py", None) is None


def test_the_record_serializes_every_result(tmp_path):
    record, _, _ = _validate(tmp_path, FakeCommands(exits={"check": 1}))
    data = record.to_json()
    assert data["format"] == "atlas-env-validation/1"
    assert data["state"] == "failing"
    assert data["results"][2]["argv"] == ["ruff", "check"]
    assert data["results"][2]["exit_code"] == 1
    assert data["results"][2]["tail"] == "out of check"


# --------------------------------------------------------- live subprocess


def test_the_live_runner_reports_exit_and_output(tmp_path):
    code, tail, note = SubprocessCommands().run(
        [sys.executable, "-c", "import sys; print('hi'); sys.exit(3)"], cwd=tmp_path
    )
    assert (code, tail, note) == (3, "hi", "")


def test_the_live_runner_names_a_timeout_and_a_missing_program(tmp_path):
    code, _, note = SubprocessCommands(bound_s=1).run(
        [sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path
    )
    assert code is None and "1s bound" in note
    code, _, note = SubprocessCommands().run([str(tmp_path / "nope")], cwd=tmp_path)
    assert code is None and note.startswith("could not run")


# --------------------------------------------------------------------- CLI


def _repo(tmp_path, review_md: str, **files: bytes) -> Path:
    (tmp_path / "REVIEW.md").write_text(review_md, encoding="utf-8")
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    return tmp_path


def test_the_cli_validates_a_working_spec_and_writes_the_record(tmp_path, capsys):
    repo = _repo(
        tmp_path,
        "review_setup_commands: {python} -c pass\n"
        "review_setup_files: req.txt\n"
        "review_verify_commands: {python} --version\n",
        **{"req.txt": b""},
    )
    out_file = tmp_path / "record.json"
    code = main(["--repo-root", str(repo), "--record", str(out_file)])
    assert code == EXIT_VALIDATED
    assert "environment: validated" in capsys.readouterr().out
    assert json.loads(out_file.read_text())["state"] == "validated"


def test_the_cli_fails_a_broken_verify_command_and_shows_its_tail(tmp_path, capsys):
    repo = _repo(
        tmp_path,
        "review_verify_commands: {python} -c import_nothing_here\n",
    )
    assert main(["--repo-root", str(repo)]) == EXIT_FAILING
    out = capsys.readouterr().out
    assert "verify FAIL" in out and "NameError" in out


@pytest.mark.parametrize(
    ("review_md", "files", "expected"),
    [
        ("review_verify_commands: a;b\n", {}, "review_verify_commands:"),
        (
            "review_setup_commands: {python} -m pip install pytest==8.1\n",
            {},
            "command 1, token 5: a character outside",
        ),
        ("review_setup_commands: make\nreview_setup_files: gone.txt\n", {}, "gone.txt"),
    ],
)
def test_the_cli_refuses_an_unusable_spec_as_a_usage_error(
    tmp_path, capsys, review_md, files, expected
):
    repo = _repo(tmp_path, review_md, **files)
    assert main(["--repo-root", str(repo)]) == EXIT_USAGE
    assert expected in capsys.readouterr().out


def test_the_cli_names_a_missing_review_md(tmp_path, capsys):
    assert main(["--repo-root", str(tmp_path)]) == EXIT_USAGE
    assert "could not be read" in capsys.readouterr().out


def test_the_cli_refuses_a_declared_file_over_the_read_bound(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setattr(env_validate, "FILE_MAX_BYTES", 3)
    repo = _repo(
        tmp_path,
        "review_setup_commands: make\nreview_setup_files: big.txt\n",
        **{"big.txt": b"four"},
    )
    assert main(["--repo-root", str(repo)]) == EXIT_USAGE
    assert "read bound" in capsys.readouterr().out


def test_the_record_names_the_verify_list_apart_from_the_setup_spec(tmp_path):
    record, _, _ = _validate(tmp_path, FakeCommands())
    (tmp_path / "b").mkdir()
    other, _, _ = _validate(
        tmp_path / "b", FakeCommands(), verify=VerifyRead((("ruff", "check"),))
    )
    assert record.identity == other.identity
    assert record.to_json()["verify_sha256"] != other.to_json()["verify_sha256"]


def test_the_cli_names_a_record_it_cannot_write(tmp_path, capsys):
    repo = _repo(tmp_path, "review_verify_commands: {python} --version\n")
    code = main(["--repo-root", str(repo), "--record", str(tmp_path / "no" / "r.json")])
    assert code == EXIT_USAGE
    assert "--record could not be written" in capsys.readouterr().out


def test_the_live_runner_keeps_what_a_timed_out_command_printed(tmp_path):
    code, tail, note = SubprocessCommands(bound_s=1).run(
        [
            sys.executable,
            "-c",
            "import time; print('SENTINEL', flush=True); time.sleep(30)",
        ],
        cwd=tmp_path,
    )
    assert code is None and "1s bound" in note
    assert tail == "SENTINEL"


def test_the_live_runner_keeps_only_a_bounded_tail_of_a_noisy_command(tmp_path):
    code, tail, _ = SubprocessCommands().run(
        [sys.executable, "-c", "import sys; sys.stdout.write('x' * 5_000_000 + 'END')"],
        cwd=tmp_path,
    )
    assert code == 0
    assert len(tail) == env_validate.TAIL_CHARS and tail.endswith("END")


def test_the_cli_names_a_spec_that_is_not_utf8(tmp_path, capsys):
    (tmp_path / "REVIEW.md").write_bytes(b"review_verify_commands: \xff\n")
    assert main(["--repo-root", str(tmp_path)]) == EXIT_USAGE
    assert "not valid UTF-8" in capsys.readouterr().out


def test_require_fails_a_spec_that_declares_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    repo = _repo(tmp_path, "review_verify_command: ruff --version\n")  # mistyped key
    assert main(["--repo-root", str(repo)]) == EXIT_VALIDATED
    assert main(["--repo-root", str(repo), "--require"]) == EXIT_FAILING
    assert "::warning" not in capsys.readouterr().out


def test_an_unvalidated_spec_in_actions_draws_a_warning_annotation(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    repo = _repo(tmp_path, "# nothing declared\n")
    assert main(["--repo-root", str(repo)]) == EXIT_VALIDATED
    assert "::warning title=review environment unvalidated::" in capsys.readouterr().out


def test_the_tail_buffer_never_holds_more_than_its_bound():
    buffer = env_validate._TailBuffer()
    for _ in range(50):
        buffer.add(b"y" * 64_000)
    buffer.add(b"LAST")
    assert len(buffer._data) == env_validate.TAIL_KEEP_BYTES
    assert buffer.text().endswith("LAST")


def test_the_tail_buffer_stops_quietly_on_a_closed_descriptor():
    import os

    read_end, write_end = os.pipe()
    os.close(write_end)
    os.close(read_end)
    buffer = env_validate._TailBuffer()
    buffer.drain(read_end)
    assert buffer.text() == ""


def test_a_detached_descendant_holding_stdout_cannot_outlive_the_bound(
    tmp_path, monkeypatch
):
    """A descendant that calls setsid survives the group kill and keeps
    the pipe open; the run must still return within the bound plus the
    reap bounds, not wait on the descendant."""
    import os
    import signal
    import time

    monkeypatch.setattr(env_validate, "_REAP_BOUND_S", 1)
    pid_file = tmp_path / "escaped.pid"
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
        " start_new_session=True)\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "print('started', flush=True)\n"
        "time.sleep(60)\n"
    )
    started = time.monotonic()
    try:
        code, tail, note = SubprocessCommands(bound_s=1).run(
            [sys.executable, "-c", script], cwd=tmp_path
        )
        elapsed = time.monotonic() - started
    finally:
        if pid_file.exists():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pid_file.read_text()), signal.SIGKILL)
    assert code is None and "1s bound" in note
    assert tail == "started"
    assert elapsed < 6


# ------------------------------------------------- setup outputs (D1266)


class BuildsOutputs(FakeCommands):
    """Setup builds `node_modules` in its cwd; verify records whether the
    checkout saw it linked."""

    def run(self, argv, *, cwd):
        if argv[-1] == "ci":
            (cwd / "node_modules").mkdir()
        elif argv[-1] == "test":
            self.saw_link = (cwd / "node_modules").is_dir()
        return super().run(argv, cwd=cwd)


NPM_SETUP = SetupRead((("npm", "ci"),), ("package.json",), outputs=("node_modules",))
NPM_VERIFY = VerifyRead((("npm", "test"),))


def test_a_declared_output_is_placed_for_the_verify_commands_then_returned(tmp_path):
    fake = BuildsOutputs()
    record, neutral, repo = _validate(
        tmp_path,
        fake,
        setup=NPM_SETUP,
        verify=NPM_VERIFY,
        files={"package.json": b"{}"},
    )
    assert record.state == "validated", record.note
    assert fake.saw_link
    assert not (repo / "node_modules").exists()
    assert (neutral / "node_modules").is_dir()


def test_an_output_the_setup_did_not_build_fails_before_verify(tmp_path):
    fake = FakeCommands()
    record, _, _ = _validate(
        tmp_path,
        fake,
        setup=NPM_SETUP,
        verify=NPM_VERIFY,
        files={"package.json": b"{}"},
    )
    assert record.state == "failing"
    assert record.note == "the declared setup output node_modules was not produced"
    assert [argv for argv, _, _ in fake.calls] == [("npm", "ci")]


def test_a_checkout_that_already_has_the_output_fails_by_name(tmp_path):
    fake = BuildsOutputs()
    neutral = tmp_path / "neutral"
    neutral.mkdir()
    repo = tmp_path / "repo"
    (repo / "node_modules").mkdir(parents=True)
    record = validate(
        NPM_SETUP, NPM_VERIFY, {"package.json": b"{}"},
        repo_root=repo, neutral_dir=neutral, python="/py", uv=None, commands=fake,
    )  # fmt: skip
    assert record.state == "failing"
    assert "already has node_modules" in record.note
    assert not (repo / "node_modules").is_symlink()


def test_parents_the_placement_created_are_removed_again(tmp_path):
    class BuildsNested(FakeCommands):
        def run(self, argv, *, cwd):
            if argv[-1] == "install":
                (cwd / "vendor" / "bundle").mkdir(parents=True)
            return super().run(argv, cwd=cwd)

    setup = SetupRead((("bundle", "install"),), (), outputs=("vendor/bundle",))
    record, neutral, repo = _validate(
        tmp_path, BuildsNested(), setup=setup, verify=NPM_VERIFY, files={}
    )
    assert record.state == "validated", record.note
    assert not (repo / "vendor").exists()
    assert (neutral / "vendor" / "bundle").is_dir()
