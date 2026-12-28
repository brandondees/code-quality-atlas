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
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from atlas_reviewer.bridge_staging import (
    PYTEST_CANDIDATES,
    SourceTrees,
    Staged,
    UnpackLimits,
    stage,
    withhold_for_setup,
)
from atlas_reviewer.domain import RunnerReport
from atlas_reviewer.ports import Clock, RunnerLedger, SpritesApi, context_target
from atlas_reviewer.runner import (
    TOOLCHAIN_ROOT,
    PreparedSprite,
    RunnerStatus,
    Session,
    SetupSpec,
    Telemetry,
    control_retries,
    prepare_sprite,
    rate_limit_retries,
    seal_before_checkpoint,
    toolchain_python,
)
from atlas_reviewer.telemetry import ERROR
from atlas_reviewer.toolchain import ToolchainArchive

if TYPE_CHECKING:
    from atlas_reviewer.sprite_gate import ReviewGate, SpriteSlot

# The one checkpoint id a review's base carries: the forks name it
# explicitly, so a stale checkpoint an earlier review left on a same-named
# base can never be forked by mistake -- and a checkpoint that read back
# absent is the prepare's failure, not a fork's.
CHECKPOINT_ID = "review"
# The checkpoint's own window, its read-back and every wait after a 429
# included: measured around a second on the beta, bounded here and by the
# review's deadline beyond it.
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
    # The org's gate, when the review's api is a live Sprites client: the
    # base then holds one running slot from before its create to dispose
    # (#1158), like a lens's Sprite does, and is skipped -- every lens on
    # the per-lens path -- when the cap is below 2 or no slot frees in
    # time, so a cap of 1 is never held by a base while every lens queues.
    slot_gate: ReviewGate | None = None

    _slot: SpriteSlot | None = field(default=None, init=False)
    _prepared: PreparedSprite | None = field(default=None, init=False)
    _staged: Staged | None = field(default=None, init=False)
    _thread: threading.Thread | None = field(default=None, init=False)
    _done: threading.Event = field(default_factory=threading.Event, init=False)
    # The fallback breaker (the 2026-12-09 live review): when the base
    # never prepared, every lens's fallback runner provisions its own
    # Sprite -- and when those runners all fail at the same step, the
    # failure is the review's shared environment, not one lens's bad
    # luck. Arming records that; the first failure of a signature is
    # today's bounded one re-provision, and a second failure of the same
    # signature trips the breaker: no further re-provision of that
    # failure, and the review's continuation rounds stop handing fresh
    # runners to lenses that never ran. Without the trip the #1093 review
    # burned a round of fallback Sprites per lens repeating one broken
    # step.
    _fallback_lock: threading.Lock = field(default_factory=threading.Lock, init=False)
    _base_lost: bool = field(default=False, init=False)
    _failure: str = field(default="", init=False)
    _fallback_failures: dict[str, str] = field(default_factory=dict, init=False)
    _tripped: bool = field(default=False, init=False)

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
        second start is the first one, still running.

        With a slot gate attached and a cap of 2 or more, the base's org
        slot is taken first, on the caller's thread, and that call
        blocks (with no gate it returns at once, and with a cap below 2
        the base is skipped at once): the slot queue is fair, so the caller waits
        until a slot is granted or the gate's remaining time (the
        review's wall less its reserve) runs out, in which case the base
        is skipped. The caller does not reach the fan-out until then,
        which is deliberate: a base queued behind lenses that are
        themselves waiting on it is the worse ordering."""
        if self._thread is not None:
            return

        # The slot is taken here, before the thread and the fan-out, so
        # lens workers cannot take every free slot first and leave the base
        # queued behind lenses that are themselves waiting on the base.
        slot_ok = self._take_slot()

        def run() -> None:
            try:
                if not slot_ok:
                    return
                self._prepared = self._prepare(
                    trees=trees, root=root, unpack=unpack, setup=setup,
                    python_candidates=python_candidates, toolchain=toolchain,
                    toolchain_root=toolchain_root,
                    history_bundle=history_bundle, history_base=history_base,
                    deadline_s=deadline_s, pytest_candidates=pytest_candidates,
                    telemetry=self.telemetry,
                )  # fmt: skip
                if self._prepared.status is not RunnerStatus.COMPLETED:
                    # The prepare's own note is the failure's text; the
                    # breaker arms with it, so a fallback runner failing
                    # the same way is recognized as the base's failure
                    # repeating.
                    self._failure = self._prepared.note
                    # A prepare that did not complete destroyed its own
                    # runner, so its slot is free now, not at dispose.
                    self._release_slot()
                    if self.telemetry is not None:
                        self.telemetry.record(
                            "fleet", "prepare did not complete",
                            {
                                "base": self.base_name,
                                "status": self._prepared.status.value,
                                "note": self._prepared.note,
                            },
                            status=ERROR,
                        )  # fmt: skip
                elif self.telemetry is not None:
                    # The decision point's success half: a trace or an
                    # events file can show the base was prepared, not only
                    # that one was not.
                    self.telemetry.record(
                        "fleet",
                        "base prepared",
                        {"base": self._prepared.name, "checkpoint": CHECKPOINT_ID},
                    )
            except Exception as exc:  # noqa: BLE001 - any failed prepare is the fallback's trigger
                self._failure = str(exc)
                # A prepare that raised made no report to dispose, so its
                # slot is free now rather than at dispose.
                self._release_slot()
                if self.telemetry is not None:
                    self.telemetry.record(
                        "fleet", "prepare failed",
                        {"base": self.base_name},
                        status=ERROR, error=str(exc),
                    )  # fmt: skip
            finally:
                self._done.set()

        self._thread = threading.Thread(
            target=context_target(run), name="atlas-fleet-prepare", daemon=True
        )
        try:
            self._thread.start()
        except Exception as exc:  # noqa: BLE001 - the worker never started
            # The launch itself failed (thread exhaustion, an interpreter
            # shutting down): no worker will run, so nothing will ever set
            # `_done` -- and `base()` and `dispose()` wait on exactly that.
            # The fleet settles unavailable here, the review's lenses take
            # the per-lens path, and the launch's failure is named in the
            # telemetry like every other prepare failure.
            self._thread = None
            self._release_slot()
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

    def dispose(self) -> RunnerReport | None:
        """End the base: the prepare joined, the Sprite destroyed and
        verified. A review that ends while the prepare is still running
        waits for it here, so what the prepare made is what the dispose
        ends -- nothing is left to the review wall's watchdog that the
        caller's own teardown could have caught. A prepare that failed
        destroyed its own runner already, so only one whose delete was not
        verified is destroyed again here. Returns the destroy's report so the
        caller can name an unverified delete, or None when there is no base
        left to end (a failed prepare whose runner is gone, or a second
        dispose)."""
        if self._thread is not None:
            self._done.wait()
        report: RunnerReport | None = None
        try:
            prepared = self._prepared
            if prepared is not None and (
                prepared.status is RunnerStatus.COMPLETED or prepared.left_behind
            ):
                report = prepared.dispose()
            self._prepared = None
        finally:
            self._release_slot()
        return report

    def _take_slot(self) -> bool:
        """Take the base's org slot before its create; False, with the
        failure noted, when the base is skipped instead: the cap is below
        2, or the queue ran past the review's remaining time."""
        gate = self.slot_gate
        if gate is None:
            return True
        reason = ""
        if gate.limit < 2:
            reason = (
                f"the org cap is {gate.limit}: base skipped, lenses provision their own"
            )
        else:
            self._slot = gate.acquire_slot("fleet-base")
            if self._slot is None:
                reason = "no org slot freed for the base: lenses provision their own"
        if not reason:
            return True
        self._failure = reason
        if self.telemetry is not None:
            self.telemetry.record(
                "fleet", "base skipped", {"base": self.base_name, "reason": reason}
            )
        return False

    def _release_slot(self) -> None:
        if self._slot is not None:
            self._slot.release()
            self._slot = None

    def failure_note(self) -> str:
        """The failed prepare's own note, or the reason the base was
        skipped (an org cap below 2, no slot freed), or "" when none is
        known: the text the fallback breaker seeds its first signature
        from, so a fallback runner failing the base's own failure repeats
        a count."""
        self._done.wait()
        return self._failure

    def base_lost(self, signature: str) -> None:
        """Arm the fallback breaker: a lens found the prepared base
        unavailable. `signature` is the base failure's own normalized
        note, seeded as the first recorded failure so the first lens
        fallback failing the same way is already the second data point."""
        with self._fallback_lock:
            self._base_lost = True
            if signature and signature not in self._fallback_failures:
                self._fallback_failures[signature] = "the prepared base"

    def fallback_failure(self, lens: str, signature: str) -> str:
        """Record one fallback runner's pre-model failure under the armed
        breaker, and answer the earlier failure of the same signature --
        the lens that recorded it, or the prepared base itself -- or ""
        when this is the first of its signature. A second failure of one
        signature is the shared environment's answer, and it trips the
        breaker: no further re-provision of that failure."""
        with self._fallback_lock:
            if not self._base_lost:
                return ""
            earlier = self._fallback_failures.get(signature)
            if earlier is not None:
                self._tripped = True
                return earlier
            self._fallback_failures[signature] = lens
            return ""

    def fallback_failed_like(self, signature: str) -> bool:
        """Whether the breaker holds a failure of this signature: the
        continuation rounds' check before they hand a fresh runner to a
        lens that never ran."""
        with self._fallback_lock:
            return self._base_lost and signature in self._fallback_failures

    def tripped(self) -> bool:
        with self._fallback_lock:
            return self._tripped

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
            outputs = Session(run).setup_outputs
            if outputs:
                # The base's setup built and declared outputs (D1266):
                # every fork adopts this staging, so the links ride it.
                staged = replace(staged, setup_outputs=outputs)
            failure = Session(run).setup_failure
            if failure:
                # The base's declared setup failed and the run went on
                # (D1203): every fork adopts this staging and runs no
                # setup phase of its own, so the withheld interpreter and
                # its named reason ride the staging into each lens.
                staged = withhold_for_setup(staged, failure)
            self._staged = staged
            # On Sprites 2 a checkpoint carries the guest's services and
            # automations into every fork's boot, ahead of its lockdown:
            # the seal clears them, after the PR's collection, or fails
            # the base closed (D1217).
            seal_before_checkpoint(run)
            rate_limit_retries(
                run,
                "checkpoint",
                "checkpoint the base",
                lambda left_s: self.api.checkpoint(run.name, CHECKPOINT_ID, left_s),
                CHECKPOINT_BUDGET_S,
            )
            # The base's lease rides the verdict schedule like every
            # control-plane call: a 5xx or a lost answer is retried, and
            # a base whose lease still cannot be had is the prepare's
            # failure -- the fallback owns the recovery.
            control_retries(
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
