# SPDX-License-Identifier: MIT
"""The fork-based review's base Sprite: one prepared runner the review
forks every lens from, on the Sprites 2 beta's checkpoint forks.

The base is prepared once, as soon as the review starts: created, given
the toolchain or setup phase with egress, flipped deny-all and read back,
staged with the review's trees, checkpointed, and leased awake. Every
planned lens then forks its own runner from that checkpoint -- born
provisioned, staged and deny-all, with no create call and no staging
upload of its own -- and the base is deleted when the review ends. What
a lens reviews and how a finding is judged do not move: the fork's disk
is the staged state every lens's own runner would have been given, and
the fork's inherited deny-all policy is read back before anything of the
review runs.

The fallback is the review's own per-lens provisioning path, and it is
bounded the way it has always been: a lens whose fork failed -- or whose
review's base never prepared -- provisions its own Sprite through the
same `run_bridge` path, with the one re-provision behind it unchanged.
A base whose caller never disposes it is still bounded: the review wall's
watchdog destroys it, and its ledger entry names it for the sweep.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass, field

from atlas_reviewer.bridge_staging import (
    PYTEST_CANDIDATES,
    SourceTrees,
    Staged,
    UnpackLimits,
    stage,
)
from atlas_reviewer.ports import Clock, RunnerLedger, SpritesApi
from atlas_reviewer.runner import (
    TOOLCHAIN_ROOT,
    PreparedSprite,
    RunnerStatus,
    Session,
    SetupSpec,
    Telemetry,
    _control_retries,
    prepare_sprite,
    toolchain_python,
)
from atlas_reviewer.telemetry import ERROR
from atlas_reviewer.toolchain import ToolchainArchive

# The one checkpoint id a review's base carries: the forks name it
# explicitly, so a stale checkpoint an earlier review left on a same-named
# base can never be forked by mistake -- and a checkpoint that read back
# absent is the prepare's failure, not a fork's.
CHECKPOINT_ID = "review"
# The checkpoint call's own window: measured around a second on the beta,
# bounded here and by the review's deadline beyond it.
CHECKPOINT_BUDGET_S = 60.0


@dataclass(frozen=True)
class PreparedBase:
    """The prepared base's fork source: the Sprite's name, the checkpoint
    to fork from, and the staged state every fork inherits."""

    name: str
    checkpoint_id: str
    staged: Staged


@dataclass
class ReviewFleet:
    """The review's base Sprite and its prepare. Started once per review,
    in its own thread, so the prepare runs while the controller finishes
    the work that precedes the lens fan-out; every lens then waits on
    `base()`, which answers the prepared fork source or None -- None
    sends every lens down the per-lens provisioning path, the bounded
    fallback. The review that started the fleet disposes the base when
    the review ends."""

    api: SpritesApi
    ledger: RunnerLedger
    clock: Clock
    base_name: str
    telemetry: Telemetry | None = None

    _prepared: PreparedSprite | None = field(default=None, init=False)
    _staged: Staged | None = field(default=None, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _done: threading.Event = field(default_factory=threading.Event, init=False)

    def start(
        self,
        *,
        trees: SourceTrees,
        root: str,
        unpack: UnpackLimits,
        setup: SetupSpec | None = None,
        python_candidates: Sequence[str] | None = None,
        toolchain: ToolchainArchive | None = None,
        toolchain_root: str = TOOLCHAIN_ROOT,
        history_bundle: bytes | None = None,
        history_base: str = "",
        deadline_s: float,
        pytest_candidates: tuple[str, ...] = PYTEST_CANDIDATES,
    ) -> None:
        """Start the base's prepare in its own thread. Idempotent: a
        second start is the first one, still running."""
        if self._thread is not None:
            return

        def run() -> None:
            try:
                self._prepared = self._prepare(
                    trees=trees, root=root, unpack=unpack, setup=setup,
                    python_candidates=python_candidates, toolchain=toolchain,
                    toolchain_root=toolchain_root,
                    history_bundle=history_bundle, history_base=history_base,
                    deadline_s=deadline_s, pytest_candidates=pytest_candidates,
                    telemetry=self.telemetry,
                )  # fmt: skip
                if (
                    self._prepared.status is not RunnerStatus.COMPLETED
                    and self.telemetry is not None
                ):
                    self.telemetry.record(
                        "fleet", "prepare did not complete",
                        {
                            "base": self.base_name,
                            "status": self._prepared.status.value,
                            "note": self._prepared.note,
                        },
                        status=ERROR,
                    )  # fmt: skip
            except Exception as exc:  # noqa: BLE001 - any failed prepare is the fallback's trigger
                if self.telemetry is not None:
                    self.telemetry.record(
                        "fleet", "prepare failed",
                        {"base": self.base_name},
                        status=ERROR, error=str(exc),
                    )  # fmt: skip
            finally:
                self._done.set()

        self._thread = threading.Thread(
            target=run, name="atlas-fleet-prepare", daemon=True
        )
        try:
            self._thread.start()
        except BaseException as exc:  # noqa: BLE001 - the worker never started
            # The launch itself failed (thread exhaustion, an interpreter
            # shutting down): no worker will run, so nothing will ever set
            # `_done` -- and `base()` and `dispose()` wait on exactly that.
            # The fleet settles unavailable here, the review's lenses take
            # the per-lens path, and the launch's failure is named in the
            # telemetry like every other prepare failure.
            self._thread = None
            self._done.set()
            if self.telemetry is not None:
                self.telemetry.record(
                    "fleet", "prepare launch failed",
                    {"base": self.base_name},
                    status=ERROR, error=str(exc),
                )  # fmt: skip

    def base(self) -> PreparedBase | None:
        """The prepared fork source, waiting for the prepare to end; None
        when the prepare failed. Every lens's first provisioning waits
        here, so a prepare still running when the fan-out begins costs
        the lenses its own duration, once, together."""
        if self._thread is not None:
            self._done.wait()
        if (
            self._prepared is None
            or self._staged is None
            or self._prepared.status is not RunnerStatus.COMPLETED
        ):
            return None
        return PreparedBase(self._prepared.name, CHECKPOINT_ID, self._staged)

    def dispose(self) -> None:
        """End the base: the prepare joined, the Sprite destroyed and
        verified. A review that ends while the prepare is still running
        waits for it here, so what the prepare made is what the dispose
        ends -- nothing is left to the review wall's watchdog that the
        caller's own teardown could have caught. A prepare that failed
        destroyed its own runner already, so this is the completed base's
        teardown."""
        if self._thread is not None:
            self._done.wait()
        if self._prepared is not None:
            self._prepared.dispose()
            self._prepared = None

    def _prepare(
        self,
        *,
        trees: SourceTrees,
        root: str,
        unpack: UnpackLimits,
        setup: SetupSpec | None,
        python_candidates: Sequence[str] | None,
        toolchain: ToolchainArchive | None,
        toolchain_root: str,
        history_bundle: bytes | None,
        history_base: str,
        deadline_s: float,
        pytest_candidates: tuple[str, ...],
        telemetry: Telemetry | None = None,
    ) -> PreparedSprite:
        def body(run) -> str:
            staged = stage(
                Session(run),
                trees,
                root,
                unpack,
                _probe_candidates(
                    python_candidates, toolchain,
                    toolchain_root, pytest_candidates,
                ),
                pytest_preferred=(
                    toolchain_python(toolchain_root)
                    if toolchain is not None
                    else None
                ),
                history_bundle=history_bundle,
                history_base=history_base,
            )  # fmt: skip
            self._staged = staged
            self.api.checkpoint(run.name, CHECKPOINT_ID, CHECKPOINT_BUDGET_S)
            # The base's lease rides the verdict schedule like every
            # control-plane call: a 5xx or a lost answer is retried, and
            # a base whose lease still cannot be had is the prepare's
            # failure -- the fallback owns the recovery.
            _control_retries(
                run,
                "keep-awake",
                "lease the base",
                lambda: self.api.keep_awake(run.name, _lease_ms(deadline_s)),
            )
            return f"staged and checkpointed ({CHECKPOINT_ID})"

        return prepare_sprite(
            self.api,
            self.ledger,
            body,
            name=self.base_name,
            deadline_s=deadline_s,
            clock=self.clock,
            setup=setup,
            python_candidates=python_candidates,
            toolchain=toolchain,
            toolchain_root=toolchain_root,
            unique_names=True,
            telemetry=telemetry,
        )


def _probe_candidates(
    python_candidates: Sequence[str] | None,
    toolchain: ToolchainArchive | None,
    toolchain_root: str,
    pytest_candidates: tuple[str, ...],
) -> tuple[str, ...]:
    """The staging probe's candidates, composed the way every lens
    runner's own staging composes them, so the base's answers are the
    answers the forks inherit."""
    candidates = pytest_candidates if python_candidates is None else python_candidates
    if toolchain is not None:
        return (*candidates, toolchain_python(toolchain_root))
    return tuple(candidates)


def _lease_ms(deadline_s: float) -> int:
    """The base's own lease: the review's remaining wall, capped at the
    documented hour. The forks get their own leases; the base's covers
    the fan-out window between its checkpoint and the last fork."""
    return int(min(max(deadline_s, 1.0), 3600.0) * 1000)
