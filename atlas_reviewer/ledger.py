# SPDX-License-Identifier: MIT
"""File-backed runner ledger and single-review lock (controller-local state).

POSIX only: the lock is `fcntl.flock`, and directory fsync is not portable.
Files are created 0600 and directories 0700: runner names and the lock
are the operator's state, not anyone else's on the machine.
"""

from __future__ import annotations

import fcntl
import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class ReviewInProgressError(RuntimeError):
    pass


# The ledger's file name inside a state directory -- the one a plain
# `sweep` reads.
RUNNER_LEDGER = "runners.ledger"


def carry_runner_ledger(source: Path, target: Path) -> tuple[str, ...]:
    """Append every record still in `source` to `target`, synced, and
    return the names carried. A record is copied as written, its backend
    annotation with it, so the sweep that reads `target` tells the
    organizations apart exactly as one reading `source` would.

    For a ledger about to be deleted with its directory -- the webhook
    service removes each review's run directory, its state directory and
    ledger included, when the job ends. A record still there names a
    runner the review could not verify gone; dropped with the directory,
    the Sprite is left with no record any sweep reads. A record `target`
    already holds verbatim is not appended again. A missing `source`
    carries nothing; an OSError, or a ValueError from a file that is not
    UTF-8, propagates, and the caller keeps the directory."""
    if not source.exists():
        return ()
    lines = list(
        dict.fromkeys(
            line.strip()
            for line in source.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    )
    if target.exists():
        held = set(target.read_text(encoding="utf-8").splitlines())
        lines = [line for line in lines if line not in held]
    if not lines:
        return ()
    make_dirs_synced(target.parent)
    write_synced(target, "a", "".join(line + "\n" for line in lines))
    sync_dir(target.parent)
    return tuple(dict.fromkeys(line.split(" ", 1)[0] for line in lines))


class FileLedger:
    """One runner name per line, optionally annotated with the sandbox
    backend whose organization the name lives in (`name sprites2`), so a
    sweep against one backend never takes a 404 from that organization
    as absence of a runner another organization still hosts. `record` is
    fsynced, file and directory, before the caller creates anything
    remotely, so a crash leaves a sweepable trail; `clear` syncs its
    replacement the same way, so a crash mid-clear cannot leave an empty
    ledger. `clear` rewrites the file from what it read, so `record` and
    `clear` share one lock: lenses run in parallel threads, and an append
    landing between that read and the replace would drop a live runner
    from the record."""

    def __init__(self, path: Path, backend: str | None = None) -> None:
        self._path = path
        self.backend = backend
        self._lock = threading.Lock()

    def record(self, name: str) -> None:
        line = name if self.backend is None else f"{name} {self.backend}"
        with self._lock:
            make_dirs_synced(self._path.parent)
            write_synced(self._path, "a", line + "\n")
            sync_dir(self._path.parent)

    def backends(self) -> dict[str, str | None]:
        """Each pending name's backend annotation: None for a record
        written before annotations existed -- every such record predates
        the second organization, so only the default backend's sweep may
        take its 404 as absence."""
        return dict(self._entries())

    def clear(self, name: str) -> None:
        with self._lock:
            # The rewrite goes through the entries, not `pending()`: the
            # annotation is the record's backend, and a clear that
            # stripped it would leave the surviving records unannotated
            # -- the next crash's sweep would then take a 404 from the
            # default organization as absence of a runner the beta
            # organization may still host.
            seen: set[str] = set()
            remaining = []
            for n, b in self._entries():
                if n == name or n in seen:
                    continue
                seen.add(n)
                remaining.append(f"{n} {b}" if b else n)
            tmp = self._path.with_name(self._path.name + ".clearing")
            write_synced(tmp, "w", "".join(n + "\n" for n in remaining))
            tmp.replace(self._path)
            sync_dir(self._path.parent)

    def pending(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(name for name, _ in self._entries()))

    def _entries(self) -> Iterator[tuple[str, str | None]]:
        if not self._path.exists():
            return
        for line in self._path.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split(" ", 1)
            if parts[0]:
                yield parts[0], (parts[1] if len(parts) == 2 else None)


def write_synced(path: Path, mode: str, text: str) -> None:
    """Write `text` and fsync it. The file is mode 0600 on every write,
    including when it already existed with a wider mode. A symlink at
    `path` itself is not followed: the open fails with an OSError and
    the link's target is neither written nor re-moded (issue #673). A
    symlink in a parent directory is still followed."""
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_NOFOLLOW
        | (os.O_APPEND if mode == "a" else os.O_TRUNC)
    )
    fd = os.open(path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, mode, encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())


def make_private_dirs(path: Path) -> tuple[Path, ...]:
    """Create `path` and each missing ancestor at 0700, outermost first,
    and return the ones created. `Path.mkdir(mode=..., parents=True)`
    applies the mode to the leaf only."""
    missing = []
    while not path.exists():
        missing.append(path)
        path = path.parent
    for created in reversed(missing):
        created.mkdir(mode=0o700, exist_ok=True)
    return tuple(reversed(missing))


def make_dirs_synced(path: Path) -> None:
    """A new directory's entry lives in its parent, so each one created here
    is synced there too, or a crash could lose the ledger's directory."""
    for created in make_private_dirs(path):
        sync_dir(created.parent)


def sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_private_json(path: Path, doc: object) -> None:
    """Replace `path` with `doc` as JSON, mode 0600, so a crash leaves the
    old file or the new one: a synced temporary file is renamed over it and
    the directory is synced. The directory must already exist."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(doc, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    sync_dir(path.parent)


@contextmanager
def single_review_lock(path: Path) -> Iterator[None]:
    """One review at a time per state directory (operator-funded runs)."""
    make_private_dirs(path.parent)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ReviewInProgressError(f"another review holds {path}") from exc
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
