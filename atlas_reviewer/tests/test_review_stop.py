# SPDX-License-Identifier: MIT
"""A stop signal during an agentic review (issue #1418). The signal
interrupts only the main thread, while the lenses run on pool threads: a
plain pool's exit waited for every lens, the queued ones included, to run
to its end, so a stopped review went on calling the model until SIGKILL,
which skips the cleanup of every sandbox still up. Real signals, the real
bridge over `LocalSprites`, a scripted model."""

import os
import signal
import threading
import time

import pytest

from atlas_reviewer import runner, stops
from atlas_reviewer.attestation import RunAttempt, next_step
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import CleanupStatus
from atlas_reviewer.fakes import FakeSprites, MemoryLedger, ScriptedLensModel
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.runner import review_runners, run_session

from .agentic import LENS, READ_ALL, final, tools
from .helpers import LocalSprites
from .test_coordinator import KEY, OTHER, _lenses, ledger

# Long enough for the main thread to take the signal, short for a suite.
_IN_FLIGHT_S = 0.3


@pytest.fixture(autouse=True)
def _signals():
    previous = {sig: signal.getsignal(sig) for sig in stops._STOPS}
    stops.install_interrupts()
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        stops._state.depth = 0
        stops._state.pending = False


class _Model(ScriptedLensModel):
    """Sends the stop signal during its `stop_at`-th turn, and counts the
    turns that finished."""

    finished = 0
    stop_at = 1

    def turn(self, request):
        if len(self.requests) + 1 == self.stop_at:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(_IN_FLIGHT_S)
        reply = super().turn(request)
        self.finished += 1
        return reply


def _created(sprites):
    return [call for call in sprites.calls if call[0] == "create"]


def _stopped_lenses(*args, **kwargs):
    """Run a review the stop interrupts. `_lenses` asserts that each lens
    let go of its hold task, which one whose Sprite the stop deleted
    cannot (the task went with the Sprite), so the interrupt is the error
    behind that one."""
    with pytest.raises(BaseException) as caught:
        _lenses(*args, **kwargs)
    error = caught.value
    while not isinstance(error, KeyboardInterrupt):
        assert isinstance(error, AssertionError) and error.__context__ is not None
        error = error.__context__


def test_a_stop_ends_the_running_lens_and_starts_no_queued_one(tmp_path):
    model = _Model([READ_ALL, READ_ALL, final(), READ_ALL, READ_ALL, final()])
    sprites = LocalSprites()
    started = time.monotonic()
    _stopped_lenses(tmp_path, [LENS, OTHER], model, pool=1, sprites=sprites)
    assert time.monotonic() - started < runner.CLEANUP_BUDGET_S / 2
    # The call in flight finished; no other was made, by either lens.
    assert model.finished == len(model.requests) == 1
    assert len(_created(sprites)) == 1
    assert sprites.live_names() == ()


def test_a_stop_in_a_continuation_round_ends_it_too(tmp_path):
    """The first pass leaves config/keys.py unread, so its continuation is
    the round's own pool: the fourth turn is the continuation's first."""
    model = _Model(
        [
            tools(("diff_file", {"path": "calc.py"})),
            final(),
            final(),
            tools(("diff_file", {"path": "config/keys.py"})),
            final(),
        ]
    )
    model.stop_at = 4
    sprites = LocalSprites()
    _stopped_lenses(tmp_path, [LENS], model, sprites=sprites)
    assert model.finished == len(model.requests) == 4
    assert len(_created(sprites)) == 2
    assert sprites.live_names() == ()


def test_a_stop_ends_a_lens_blocked_in_a_sandbox_command(tmp_path):
    """The command returns only once its Sprite is destroyed, as a live
    exec does. The attempt the stop cut short is left open: recorded as
    failed, with its instant retry, it would settle the lens as failed for
    the next review of this head."""

    class Blocks(LocalSprites):
        def __init__(self):
            super().__init__()
            self.armed = False
            self.deleted = threading.Event()

        def exec(self, *args, **kwargs):
            if self.armed:
                os.kill(os.getpid(), signal.SIGTERM)
                assert self.deleted.wait(30), "the Sprite outlived the stop"
                raise BoundaryError("Sprites closed the exec: sprite deleted")
            return super().exec(*args, **kwargs)

        def delete(self, name):
            super().delete(name)
            self.deleted.set()

    sprites = Blocks()

    def arm(request):
        sprites.armed = True
        return READ_ALL

    started = time.monotonic()
    model = ScriptedLensModel([arm, READ_ALL, final(), READ_ALL, final()])
    _stopped_lenses(tmp_path, [LENS], model, sprites=sprites)
    assert time.monotonic() - started < runner.CLEANUP_BUDGET_S / 2
    assert len(model.requests) == 1
    assert sprites.live_names() == ()
    attempts = ledger(tmp_path).attempts(KEY)
    assert len(attempts) == 1
    assert next_step(attempts) == RunAttempt(2)


def test_a_model_call_in_flight_is_waited_for_only_within_the_budget(
    tmp_path, monkeypatch
):
    """The sandbox goes at once; the call cannot be recalled, and the
    review does not wait for it past the cleanup budget."""
    from atlas_reviewer import coordinator

    monkeypatch.setattr(coordinator, "CLEANUP_BUDGET_S", 0.5)
    release = threading.Event()
    sprites = LocalSprites()

    def slow(request):
        os.kill(os.getpid(), signal.SIGTERM)
        release.wait(30)
        return READ_ALL

    started = time.monotonic()
    before = set(threading.enumerate())
    try:
        _stopped_lenses(tmp_path, [LENS], ScriptedLensModel([slow]), sprites=sprites)
        assert time.monotonic() - started < 15
        assert sprites.live_names() == ()
    finally:
        release.set()
        for thread in set(threading.enumerate()) - before:
            thread.join(10)


def _run(sprites, name, body=lambda session: "ran"):
    return run_session(
        sprites, MemoryLedger(), body, name=name, deadline_s=600.0, clock=SystemClock()
    )


def test_a_runner_started_after_the_stop_creates_nothing():
    sprites = FakeSprites()
    with review_runners() as runners:
        runners.stop(time.monotonic() + 5)
        report = _run(sprites, "late")
    assert report.cleanup is CleanupStatus.NOT_CREATED
    assert _created(sprites) == []


def test_a_create_in_flight_at_the_stop_is_deleted_once_it_lands():
    """Nothing can be deleted before the create settles, so the stop waits
    for the runner's own thread to do it."""
    from atlas_reviewer.ports import context_target

    creating, land = threading.Event(), threading.Event()

    class Slow(FakeSprites):
        def create(self, name):
            creating.set()
            land.wait(10)
            super().create(name)

    sprites = Slow()
    with pytest.raises(KeyboardInterrupt), review_runners():
        thread = threading.Thread(target=context_target(_run, sprites, "slow"))
        thread.start()
        assert creating.wait(10)
        threading.Timer(_IN_FLIGHT_S, land.set).start()
        raise KeyboardInterrupt
    assert len(_created(sprites)) == 1
    assert sprites.live_names() == ()
    thread.join(10)


def test_a_second_stop_does_not_wait_for_a_second_budget():
    """The pool stops the runners, and the review's own block does so again
    on the way out: the service sends SIGKILL after one budget, not two."""
    from atlas_reviewer.ports import context_target

    creating, land = threading.Event(), threading.Event()

    class Stuck(FakeSprites):
        def create(self, name):
            creating.set()
            land.wait(30)
            super().create(name)

    started = time.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt), review_runners() as runners:
            thread = threading.Thread(target=context_target(_run, Stuck(), "stuck"))
            thread.start()
            assert creating.wait(10)
            runners.stop(time.monotonic() + _IN_FLIGHT_S)
            raise KeyboardInterrupt
        assert time.monotonic() - started < 10
    finally:
        land.set()
        thread.join(10)


def test_another_reviews_runner_is_left_alone():
    sprites = FakeSprites()
    with review_runners() as other:

        def body(session):
            other_stopped.append(other.stopped)
            return "ran"

        other_stopped: list[bool] = []
        with pytest.raises(KeyboardInterrupt), review_runners():
            raise KeyboardInterrupt
        assert _run(sprites, "mine", body).cleanup is CleanupStatus.DESTROYED_VERIFIED
    assert other_stopped == [False]
