# SPDX-License-Identifier: MIT
"""Keep a Sprite awake for the length of one lens with the Tasks API.

A Sprite pauses after about 30 seconds without activity, and a quiet exec
is not activity (see `sprite_hold` for the mechanism and its sources).
The controller starts the hold when the lens starts: a model turn runs on
the controller, so the Sprite would otherwise sit quiet for the whole
call. Refresh and tool execs share the runner's exec lock, so they do not
write one stream; an exec that waits to try again lets go of it. Each hold exec has its own 15-second budget and the
guest socket call times out after 10 seconds, so a stuck refresh cannot
hold that lock until the 5-minute task expires. The join waits at most 20
seconds, then the delete runs anyway.

The hold's primitives live in `sprite_hold`, below `runner`, so the
runner can hold a Sprite for its detached execs too; the lens-scoped
lifecycle is what this module adds. The names it re-exports are the
primitives' own, so every importer keeps one address for them.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, Self

from atlas_reviewer.ports import BoundaryError, context_target
from atlas_reviewer.runner import Session
from atlas_reviewer.sprite_hold import (
    EXPIRE,
    HOLD_BUDGET_S,
    JOIN_S,
    REFRESH_S,
    SOCKET_PATH,
    ExecTaskClient,
    SocketTaskClient,
    TaskClient,
    create_hold,
    exchange,
    hold_script,
    missed,
    task_name,
    unanswered,
)

# The primitives' one address stays this module for its existing
# importers (`sprite_hold` is where they live; see its docstring).
__all__ = [
    "EXPIRE",
    "HOLD_BUDGET_S",
    "JOIN_S",
    "REFRESH_S",
    "SOCKET_PATH",
    "ExecTaskClient",
    "LensHold",
    "SocketTaskClient",
    "TaskClient",
    "exchange",
    "hold_script",
    "lens_hold",
    "task_name",
    "unanswered",
]

Wait = Callable[[float], bool]

# Two refreshes in a row may be missed (each bounded by HOLD_BUDGET_S)
# before the lens's hold fails: 60s cadence x 3 beats stays well inside the
# five-minute expiry.
LENS_REFRESH_MISSES_TOLERATED = 2


@dataclass
class LensHold:
    """Create a hold, refresh it until exit, then delete it.

    `__exit__` joins the refresh thread before it deletes. A refresh
    stores a failure under the lock before it releases the lock, so the
    delete cannot pass until that error is stored; the join waits for an
    in-flight refresh to finish, and it is bounded (`join_s`). The lock,
    and the stop and held guards, are what stop a refresh from upserting
    the task after the delete (the Tasks API's PUT is an upsert). Delete
    runs when the body returns, when it raises, and when it is cancelled,
    including when the join is interrupted. A refresh that fails is
    raised after the delete, unless the body already raised: the body's
    exception is the one the caller sees, and no error from the delete
    replaces it."""

    client: TaskClient
    name: str
    refresh_s: float = REFRESH_S
    wait: Wait | None = None
    join_s: float = JOIN_S
    missed_refreshes_tolerated: int = 0
    _misses: int = field(default=0, init=False)
    _stop: threading.Event = field(default_factory=threading.Event, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _error: Exception | None = field(default=None, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _held: bool = field(default=False, init=False)

    def __enter__(self) -> Self:
        create_hold(self.client, self.name)
        self._held = True
        self._thread = threading.Thread(
            # Its events belong to the span of the lens it holds for.
            target=context_target(self._beat),
            name=f"atlas-task-{self.name}",
            daemon=True,
        )
        try:
            self._thread.start()
        except Exception:
            self._release()
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _tb: object,
    ) -> Literal[False]:
        self._stop.set()
        thread = self._thread
        join_error: KeyboardInterrupt | None = None
        try:
            if thread is not None and thread is not threading.current_thread():
                thread.join(self.join_s)
        except KeyboardInterrupt as exc:
            join_error = exc
        delete_error: Exception | None = None
        try:
            self._release()
        except Exception as exc:  # noqa: BLE001 - any delete error yields to the lens
            delete_error = exc
        if join_error is not None:
            raise join_error
        if exc_type is not None:
            return False
        if self._error is not None:
            if delete_error is not None:
                raise self._error from delete_error
            raise self._error
        if delete_error is not None:
            raise delete_error
        return False

    def refresh(self) -> None:
        """One refresh. A failure is stored before the lock is released,
        then raised to the caller."""
        with self._lock:
            if self._stop.is_set() or not self._held:
                return
            try:
                self.client.refresh(self.name)
                self._misses = 0
            except Exception as exc:
                # Every failure, not only a boundary's: an error that ended
                # the thread unstored would leave a lens with no hold (#1514).
                if missed(exc) and self._misses < self.missed_refreshes_tolerated:
                    # D1316: one refresh the guest never answered is not
                    # a lapsed hold -- the hold expires five minutes after
                    # its last refresh and the cadence is one a minute, so
                    # the next beat tries again. A run of misses past the
                    # tolerance is stored and raised as before.
                    self._misses += 1
                    return
                self._error = exc
                self._stop.set()
                raise

    def _beat(self) -> None:
        wait = self._stop.wait if self.wait is None else self.wait
        while not wait(self.refresh_s):
            try:
                self.refresh()
            except Exception:  # noqa: BLE001 - `refresh` stored it for `__exit__`
                return

    def _release(self) -> None:
        if not self._lock.acquire(timeout=self.join_s):
            raise BoundaryError(
                "sprite task hold delete timed out waiting for a refresh"
            )
        try:
            if not self._held:
                return
            self._held = False
            self.client.delete(self.name)
        finally:
            self._lock.release()


def lens_hold(
    session: Session, digest: str, socket_path: str = SOCKET_PATH
) -> LensHold:
    """The hold the controller keeps for the length of one lens."""
    return LensHold(
        ExecTaskClient(session, socket_path),
        task_name(digest),
        missed_refreshes_tolerated=LENS_REFRESH_MISSES_TOLERATED,
    )
