# SPDX-License-Identifier: MIT
"""Issue #819's bake entrypoint: the trusted host (or setup Sprite that
never sees PR code) turns the default-branch setup spec and its declared
files into the toolchain archive. One test bakes for real -- a venv and a
benign command, all offline; the rest run the commands through a fake and
pin the fail-closed paths. No Sprite, no network, no secret."""

import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest

from atlas_reviewer.cli import UsageError
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.repo_config import parse_setup_commands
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
    assert manifest == {"format": 1, "spec_sha256": IDENTITY}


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
    assert runner.runs.index((creators[0], runner.runs[0][1])) == 0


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
