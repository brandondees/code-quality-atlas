# SPDX-License-Identifier: MIT
"""Owner-side validation of a repo's review environment (D1208).

The first slice of `docs/plans/2026-12-10-repo-environments.md` §4 after
D1203 settled "validation runs in the owner's CI and in the service, CI
first". A repo's environment is the default-branch `REVIEW.md` setup spec
(`review_setup_commands:` / `review_setup_files:`) plus its **verify
commands** (`review_verify_commands:`): the commands that must exit 0 in
the built environment for it to count as working. This module builds the
environment the way a review runner does and runs the verify commands,
so an owner learns that the spec is broken from their own CI, before a
review does.

**Fidelity to the runner, and where it stops.** Each setup command runs
from a neutral directory that holds only the declared setup files,
copied in under their own names -- the runner's setup phase runs from an
equivalent directory, before any PR content is uploaded, so a spec that
quietly leans on the checkout (`pip install -e .`, a requirements file it
never declared) fails here as it would there. Placeholders bind the way
the runner binds them: `{python}` to the interpreter given (by default
the one running this module), `{uv}` to the uv given (by default the one
on PATH). Verify commands run from the repo root, since what they prove
(tests collect, the linter starts) needs the tree; a declared
checkout-relative setup output (`review_setup_outputs:`, D1266) is
moved into the checkout for them, as a runner places it into each
execution copy, and moved back after. What this cannot
prove: the runner's image, its interpreter candidates, and its deny-all
network after setup. Validation in the service, against the real
sandbox, is the plan's next validation slice.

The commands run under the caller's own environment, from whatever
checkout `--repo-root` names. That is where this differs from the
service's read on purpose: the service reads `REVIEW.md` and the declared
files from the default branch only, while the validator reads the
checkout it is given, so a pull request that changes the spec can be
validated before it merges. It runs in the owner's own CI, with the
owner's own trust in that checkout; it is not a review runner. And where
the service fails open on an unusable line, the validator stops with a
usage error, because an ignored line is the answer the owner is after.

Stdlib only, so an owner's CI job can run it from a pinned checkout of
this repo with no install: `python -m atlas_reviewer.env_validate`.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal, Protocol, TextIO

from atlas_reviewer.env_paths import relative_outputs
from atlas_reviewer.interpreter import PYTHON_PLACEHOLDER, UV_PLACEHOLDER
from atlas_reviewer.repo_config import (
    REVIEW_MD,
    SetupRead,
    VerifyRead,
    parse_setup_commands,
    parse_verify_commands,
)
from atlas_reviewer.toolchain import spec_identity

# One command's bound, the runner's own setup bound (`runner.SETUP_BOUND_S`,
# asserted equal by the tests) -- a command slower than this here would
# time out in the review too.
COMMAND_BOUND_S = 900
# A declared file's size bound, the setup spec's own read bound
# (`runner.SETUP_FILE_MAX_BYTES`, asserted equal by the tests).
FILE_MAX_BYTES = 8 * 1024 * 1024
# How much of a command's combined output the record keeps.
TAIL_CHARS = 2000

EXIT_VALIDATED, EXIT_FAILING, EXIT_USAGE = 0, 1, 2

State = Literal["validated", "failing", "unvalidated"]
Phase = Literal["setup", "verify"]


@dataclass(frozen=True)
class CommandResult:
    """One declared command's outcome. `argv` is the declared tokens,
    placeholders unsubstituted, so the record reads like the spec.
    `exit_code` is None when the command never reached an exit (it could
    not start, outlived its bound, or needed a `{uv}` that is absent);
    `note` then says which."""

    phase: Phase
    argv: tuple[str, ...]
    exit_code: int | None
    seconds: float
    tail: str
    note: str = ""

    @property
    def passed(self) -> bool:
        return self.exit_code == 0


@dataclass(frozen=True)
class ValidationRecord:
    """The validation's result, against the setup spec's identity (the
    same sha256 the toolchain archive is named by, `toolchain.spec_identity`).
    `state` is `validated` when every declared command exited 0,
    `failing` when one did not, and `unvalidated` when the spec declares
    nothing to validate. A setup failure stops the run: the verify
    commands are not run over a half-built environment, and `note` says
    so."""

    state: State
    identity: str
    verify: tuple[tuple[str, ...], ...]
    results: tuple[CommandResult, ...]
    note: str = ""

    def to_json(self) -> dict[str, object]:
        return {
            "format": "atlas-env-validation/1",
            "state": self.state,
            "spec_sha256": self.identity,
            # The setup spec's identity alone does not move when only the
            # verify list changes; this one does.
            "verify_sha256": hashlib.sha256(
                json.dumps([list(a) for a in self.verify]).encode()
            ).hexdigest(),
            "verify_commands": [list(argv) for argv in self.verify],
            "note": self.note,
            "results": [
                {
                    "phase": r.phase,
                    "argv": list(r.argv),
                    "exit_code": r.exit_code,
                    "seconds": round(r.seconds, 3),
                    "note": r.note,
                    "tail": r.tail,
                }
                for r in self.results
            ],
        }


class Commands(Protocol):
    """Runs one substituted argv from `cwd`: returns its exit code (None
    when it never reached one), its output tail, and a note. The live
    implementation is `SubprocessCommands`; tests run a recording fake."""

    def run(self, argv: Sequence[str], *, cwd: Path) -> tuple[int | None, str, str]: ...


@dataclass(frozen=True)
class SubprocessCommands:
    """Each argv as a real subprocess, no shell, stdin closed, bounded.
    Its stdout and stderr, merged, are drained by a reader thread that
    keeps only the last `TAIL_KEEP_BYTES`, so a command that prints without
    end costs neither memory nor disk past that, and what a timed-out
    command printed before its bound is still reported. The bound kills
    the command's whole process group, as the bake's runner does."""

    bound_s: int = COMMAND_BOUND_S

    def run(self, argv: Sequence[str], *, cwd: Path) -> tuple[int | None, str, str]:
        try:
            proc = subprocess.Popen(
                list(argv),
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                bufsize=0,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        except OSError as exc:
            return None, "", f"could not run: {exc}"
        assert proc.stdout is not None  # stdout=PIPE above
        tail = _TailBuffer()
        reader = threading.Thread(
            target=tail.drain, args=(proc.stdout.fileno(),), daemon=True
        )
        reader.start()
        try:
            proc.wait(timeout=self.bound_s)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            _finish(reader, tail, proc.stdout)
            return None, tail.text(), f"did not finish within its {self.bound_s}s bound"
        _finish(reader, tail, proc.stdout)
        return proc.returncode, tail.text(), ""


# How many trailing bytes of a command's output are kept: four a
# character covers any UTF-8 the reported tail could hold.
TAIL_KEEP_BYTES = TAIL_CHARS * 4
_READ_CHUNK = 64 * 1024
# A descendant that called setsid survives the group kill and can hold
# the pipe open; the reader gets this long before the pipe is closed
# under it, so the wait stays bounded.
_REAP_BOUND_S = 5


# How often the reader checks whether it has been told to stop.
_POLL_S = 0.1


class _TailBuffer:
    """The last `TAIL_KEEP_BYTES` of a pipe, kept as it is read. The
    reader never blocks in a read: it waits on `select` with a short
    timeout and stops when `stop` is set, so a detached descendant that
    survives the group kill and holds the pipe open cannot hold the
    reader, or the close after it, past the reap bound."""

    def __init__(self) -> None:
        self._data = bytearray()
        self.stop = threading.Event()

    def add(self, chunk: bytes) -> None:
        self._data += chunk
        if len(self._data) > TAIL_KEEP_BYTES:
            del self._data[: len(self._data) - TAIL_KEEP_BYTES]

    def drain(self, fd: int) -> None:
        try:
            while not self.stop.is_set():
                ready, _, _ = select.select([fd], [], [], _POLL_S)
                if not ready:
                    continue
                chunk = os.read(fd, _READ_CHUNK)
                if not chunk:
                    return
                self.add(chunk)
        except (OSError, ValueError):
            return  # the descriptor was closed under the reader

    def text(self) -> str:
        return bytes(self._data).decode("utf-8", "replace")[-TAIL_CHARS:].strip()


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    """SIGKILL the command's whole process group (the child leads it,
    `start_new_session`) and reap the child, bounded."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=_REAP_BOUND_S)


def _finish(reader: threading.Thread, tail: _TailBuffer, stream: IO[bytes]) -> None:
    """Let the reader reach end of stream, bounded; then stop it, which it
    notices within one poll, and close the pipe."""
    reader.join(timeout=_REAP_BOUND_S)
    tail.stop.set()
    reader.join(timeout=_REAP_BOUND_S)
    stream.close()


def substitute(argv: Sequence[str], python: str, uv: str | None) -> list[str] | None:
    """The argv with its placeholders bound, or None when it names `{uv}`
    and no uv was given. The grammar allows `{uv}` only as the program
    token and `{python}` anywhere, so a plain token swap is the whole
    substitution."""
    out: list[str] = []
    for token in argv:
        if token == PYTHON_PLACEHOLDER:
            out.append(python)
        elif token == UV_PLACEHOLDER:
            if uv is None:
                return None
            out.append(uv)
        else:
            out.append(token)
    return out


def _run_one(
    phase: Phase,
    argv: tuple[str, ...],
    *,
    cwd: Path,
    python: str,
    uv: str | None,
    commands: Commands,
) -> CommandResult:
    bound = substitute(argv, python, uv)
    if bound is None:
        missing = "names {uv}, and no uv was found or given"  # noqa: RUF027
        return CommandResult(phase, argv, None, 0.0, "", missing)
    started = time.monotonic()
    code, tail, note = commands.run(bound, cwd=cwd)
    return CommandResult(phase, argv, code, time.monotonic() - started, tail, note)


def validate(
    setup: SetupRead,
    verify: VerifyRead,
    files: Mapping[str, bytes],
    *,
    repo_root: Path,
    neutral_dir: Path,
    python: str,
    uv: str | None,
    commands: Commands,
) -> ValidationRecord:
    """Build the environment and verify it: copy the declared files into
    `neutral_dir`, run each setup command from there in order, stopping
    at the first failure, then run every verify command from `repo_root`
    (all of them, so one run shows every broken tool). `files` are the
    declared setup files' bytes, keyed by their declared names."""
    identity = spec_identity(setup.commands, files)
    if not setup.commands and not verify.commands:
        return ValidationRecord(
            "unvalidated",
            identity,
            (),
            (),
            f"{REVIEW_MD} declares no review_setup_commands: and no "
            "review_verify_commands: line; there is nothing to validate",
        )
    for name, data in files.items():
        target = neutral_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    results: list[CommandResult] = []
    for argv in setup.commands:
        result = _run_one(
            "setup", argv, cwd=neutral_dir, python=python, uv=uv, commands=commands
        )
        results.append(result)
        if not result.passed:
            return ValidationRecord(
                "failing",
                identity,
                verify.commands,
                tuple(results),
                "a setup command failed, so the environment did not build; "
                "the remaining setup and every verify command were not run",
            )
    moved, problem = _place_outputs(setup.outputs, neutral_dir, repo_root)
    if problem:
        return ValidationRecord(
            "failing", identity, verify.commands, tuple(results), problem
        )
    try:
        for argv in verify.commands:
            results.append(
                _run_one(
                    "verify", argv, cwd=repo_root, python=python, uv=uv,
                    commands=commands,
                )
            )  # fmt: skip
    finally:
        _return_outputs(moved)
    failed = sum(1 for r in results if not r.passed)
    if failed:
        return ValidationRecord(
            "failing",
            identity,
            verify.commands,
            tuple(results),
            f"{failed} verify command{'s' if failed != 1 else ''} failed",
        )
    return ValidationRecord("validated", identity, verify.commands, tuple(results))


def _place_outputs(
    outputs: Sequence[str], neutral_dir: Path, repo_root: Path
) -> tuple[list[tuple[Path, Path, list[Path]]], str]:
    """Moves each declared checkout-relative setup output (D1266) from
    the neutral directory into the checkout for the verify commands, the
    way a runner places them into each execution copy -- moved, not
    linked, so a relative symlink inside one (npm's workspace links)
    resolves against the checkout -- and returns the moves to undo
    afterwards. An output the setup did not produce, or a checkout that
    already has the path (or a symlink on the way to it), is the failure
    a runner would refuse by: the problem names it, and nothing stays
    moved."""
    moved: list[tuple[Path, Path, list[Path]]] = []
    for out in relative_outputs(outputs):
        source = neutral_dir / out
        target = repo_root / out
        ancestors = [repo_root / p for p in Path(out).parents if str(p) != "."]
        problem = ""
        if not source.exists():
            problem = f"the declared setup output {out} was not produced"
        elif target.exists() or target.is_symlink():
            problem = (
                f"the checkout already has {out}, which the setup declares "
                "as an output; the runner's copy of a PR tree with that path "
                "refuses the test tools"
            )
        elif any(a.is_symlink() for a in ancestors):
            problem = f"the checkout has a symlink on the way to the output {out}"
        if problem:
            _return_outputs(moved)
            return [], problem
        created = [p for p in reversed(target.parents) if not p.exists()]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, target)
        moved.append((target, source, created))
    return moved, ""


def _return_outputs(moved: Sequence[tuple[Path, Path, list[Path]]]) -> None:
    """Moves each placed output back where the setup built it, and
    removes the parent directories its placement created, deepest
    first, when they are empty again."""
    for target, source, created in reversed(moved):
        shutil.move(target, source)
        for parent in reversed(created):
            with contextlib.suppress(OSError):
                parent.rmdir()


class UsageError(Exception):
    """A spec or argument this validator cannot act on."""


def read_spec(review_md: Path) -> tuple[SetupRead, VerifyRead]:
    """Both reads of one `REVIEW.md`. A note on either -- a line present
    but unusable -- is a usage error here, not a silent fail-open: the
    owner is asking whether the spec works, and an ignored line is the
    answer."""
    try:
        text = review_md.read_text(encoding="utf-8")
    except OSError as exc:
        raise UsageError(f"{review_md} could not be read: {exc}") from None
    except UnicodeDecodeError:
        raise UsageError(f"{review_md} is not valid UTF-8") from None
    setup = parse_setup_commands(text)
    verify = parse_verify_commands(text)
    notes = (*setup.notes, *verify.notes)
    if notes:
        raise UsageError(" ".join(notes))
    return setup, verify


def read_files(names: Sequence[str], repo_root: Path) -> dict[str, bytes]:
    """The declared setup files from the checkout, each under the same
    read bound the review's own fetch carries."""
    files: dict[str, bytes] = {}
    for name in names:
        try:
            data = (repo_root / name).read_bytes()
        except OSError as exc:
            raise UsageError(
                f"declared setup file {name} could not be read: {exc}"
            ) from None
        if len(data) > FILE_MAX_BYTES:
            raise UsageError(
                f"declared setup file {name} is over the {FILE_MAX_BYTES}-byte "
                "read bound a review's own fetch carries"
            )
        files[name] = data
    return files


def report(record: ValidationRecord, out: TextIO) -> None:
    """The human-readable result: one line per command, the failing
    commands' output tails, then the state."""
    for r in record.results:
        shown = " ".join(r.argv)
        if r.passed:
            out.write(f"{r.phase:<6} ok    {r.seconds:6.1f}s  {shown}\n")
            continue
        why = r.note or f"exit {r.exit_code}"
        out.write(f"{r.phase:<6} FAIL  {r.seconds:6.1f}s  {shown}  ({why})\n")
        out.writelines(f"    | {line}\n" for line in r.tail.splitlines()[-20:])
    out.write(f"environment: {record.state} (spec {record.identity[:12]})\n")
    if record.note:
        out.write(f"  {record.note}\n")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m atlas_reviewer.env_validate",
        description="Build a repo's review environment from its REVIEW.md "
        "setup spec and run its verify commands, as a review runner would.",
    )
    p.add_argument("--repo-root", default=".", help="the checkout (default: .)")
    p.add_argument(
        "--review-md", help=f"the spec file (default: <repo-root>/{REVIEW_MD})"
    )
    p.add_argument(
        "--python",
        default=sys.executable,
        help="the interpreter {python} binds to (default: this one)",
    )
    p.add_argument("--uv", help="the uv {uv} binds to (default: uv on PATH, if any)")
    p.add_argument("--record", help="write the validation record as JSON here")
    p.add_argument(
        "--require",
        action="store_true",
        help="fail when the spec declares nothing to validate, so a missing "
        "or mistyped key cannot pass as green",
    )
    p.add_argument(
        "--bound-seconds",
        type=int,
        default=COMMAND_BOUND_S,
        help=f"one command's bound (default: {COMMAND_BOUND_S}, the runner's)",
    )
    return p


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    args = _parser().parse_args(argv)
    repo_root = Path(args.repo_root).resolve()
    review_md = Path(args.review_md) if args.review_md else repo_root / REVIEW_MD
    uv = args.uv or shutil.which("uv")
    try:
        setup, verify = read_spec(review_md)
        files = read_files(setup.files, repo_root)
    except UsageError as exc:
        out.write(f"error: {exc}\n")
        return EXIT_USAGE
    with tempfile.TemporaryDirectory(prefix="atlas-neutral-") as neutral:
        record = validate(
            setup,
            verify,
            files,
            repo_root=repo_root,
            neutral_dir=Path(neutral),
            python=args.python,
            uv=uv,
            commands=SubprocessCommands(bound_s=args.bound_seconds),
        )
    report(record, out)
    if args.record:
        try:
            Path(args.record).write_text(
                json.dumps(record.to_json(), indent=2) + "\n", encoding="utf-8"
            )
        except OSError as exc:
            out.write(f"error: --record could not be written: {exc}\n")
            return EXIT_USAGE
    if record.state == "unvalidated" and os.environ.get("GITHUB_ACTIONS") == "true":
        # A quiet pass in CI is easy to miss; the annotation is not.
        out.write(f"::warning title=review environment unvalidated::{record.note}\n")
    if record.state == "failing" or (record.state == "unvalidated" and args.require):
        return EXIT_FAILING
    return EXIT_VALIDATED


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
