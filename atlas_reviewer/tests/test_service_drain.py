# SPDX-License-Identifier: MIT
"""A deploy waits for the review in flight instead of throwing it away
(#1142): the stop drain, the ``/status`` route, and the release
command's wait for idle."""

import json
import threading
import urllib.error
from datetime import UTC, datetime

import pytest

from atlas_reviewer import service as service_module
from atlas_reviewer import service_wait_idle
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.service import (
    NO_ADMISSION_DEPS,
    SHUTDOWN_DRAIN_S,
    Worker,
    _drain_on_stop,
    _serve_until_stopped,
    handle_delivery,
    serve,
    status_body,
)
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.service_run import ReviewReport, ReviewRun
from atlas_reviewer.service_wait_idle import wait_for_idle
from atlas_reviewer.telemetry import Telemetry
from atlas_reviewer.tests.helpers import FakeClock
from atlas_reviewer.tests.test_service_receive import _config

REPO = "brandondees/code-quality-atlas"
SHA_A = "a" * 40
SHA_B = "b" * 40
REPORT = ReviewReport(
    ("tracing",),
    (),
    "note",
    (),
    (),
    (),
    "COMMENT",
    coverage_complete=True,
)
MOMENT = datetime(2026, 12, 10, 18, tzinfo=UTC)


def _worker(board, runner, root):
    return Worker(board, runner, Telemetry(SystemClock()), None, state_root=root)


def _blocking_runner(started, release, cancelled=None):
    def runner(event, cancel):
        started.set()
        while not release.is_set():
            if cancel.wait(0.01):
                if cancelled is not None:
                    cancelled.append(event.head_sha)
                return ReviewRun(False, error="stopped")
        return ReviewRun(True, REPORT)

    return runner


def test_a_drain_lets_the_running_review_finish(tmp_path):
    board = Board(tmp_path / "queue.json")
    started, release = threading.Event(), threading.Event()
    cancelled: list[str] = []
    worker = _worker(board, _blocking_runner(started, release, cancelled), tmp_path)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=MOMENT)
    worker.start()
    try:
        assert started.wait(2)
        assert worker.in_flight() == 1
        threading.Timer(0.2, release.set).start()
        assert worker.drain(5) is True
    finally:
        worker.stop(timeout=2)
    assert cancelled == []
    assert board.states() == ((SHA_A, JobState.DONE),)


def test_the_stop_wait_is_one_budget_for_every_worker_thread(tmp_path, monkeypatch):
    """Issue #1528: a full wait per thread would outlast Fly's kill timeout."""
    clock = FakeClock()
    monkeypatch.setattr(service_module, "_monotonic", clock.monotonic)
    waits: list[float] = []

    class Stuck:
        def join(self, timeout: float) -> None:
            waits.append(timeout)
            clock.advance(60.0)

    worker = _worker(Board(tmp_path / "queue.json"), lambda e, c: None, tmp_path)
    worker._threads = [Stuck(), Stuck(), Stuck()]
    worker.stop(timeout=100.0)
    assert waits == [100.0, 40.0, 0]


def test_a_spent_drain_budget_leaves_the_review_to_stop(tmp_path):
    board = Board(tmp_path / "queue.json")
    started, release = threading.Event(), threading.Event()
    cancelled: list[str] = []
    worker = _worker(board, _blocking_runner(started, release, cancelled), tmp_path)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=MOMENT)
    worker.start()
    try:
        assert started.wait(2)
        assert worker.drain(0.1) is False
        assert worker.in_flight() == 1
    finally:
        worker.stop(timeout=2)
    # The stop after the drain cancels it, and the volume keeps it queued
    # for the next boot, as before #1142.
    assert cancelled == [SHA_A]
    assert board.states() == ((SHA_A, JobState.QUEUED),)


def test_a_draining_worker_claims_nothing_new(tmp_path):
    board = Board(tmp_path / "queue.json")
    ran: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, tmp_path)
    worker.start()
    try:
        assert worker.drain(1) is True
        board.enqueue(PrEvent(REPO, 8, SHA_B), at=MOMENT)
        # Long enough for several worker passes at the 0.2 s poll.
        threading.Event().wait(0.6)
        assert worker.run_one() is False
    finally:
        worker.stop(timeout=2)
    assert ran == []
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_a_claim_that_races_the_drain_is_put_back(tmp_path):
    board = Board(tmp_path / "queue.json")
    ran: list[str] = []

    def runner(event, cancel):
        ran.append(event.head_sha)
        return ReviewRun(True, REPORT)

    worker = _worker(board, runner, tmp_path)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=MOMENT)
    claim = board.claim

    def claim_then_drain():
        job = claim()
        worker._draining.set()
        return job

    board.claim = claim_then_drain  # type: ignore[method-assign]
    assert worker.run_one() is False
    assert ran == []
    assert board.states() == ((SHA_A, JobState.QUEUED),)


def _status(board, worker=None):
    return json.loads(status_body(board, worker))


def test_status_reports_counts_and_idle(tmp_path):
    board = Board(tmp_path / "queue.json")
    assert _status(board) == {
        "idle": True,
        "draining": False,
        "running": 0,
        "posting": 0,
        "queued": 0,
        "post_pending": 0,
    }
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=MOMENT)
    board.enqueue(PrEvent(REPO, 8, SHA_B), at=MOMENT)
    assert _status(board)["queued"] == 2
    # A queued job is safe on the volume; only a running one is busy.
    assert _status(board)["idle"] is True
    board.claim()
    body = _status(board)
    assert body["idle"] is False
    assert (body["running"], body["queued"]) == (1, 1)


def test_status_names_no_repository_or_head(tmp_path):
    board = Board(tmp_path / "queue.json")
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=MOMENT)
    board.claim()
    text = status_body(board, None).decode("utf-8")
    assert REPO not in text
    assert SHA_A[:7] not in text
    assert '"7"' not in text


def test_status_shows_the_drain(tmp_path):
    board = Board(tmp_path / "queue.json")
    worker = _worker(board, lambda event, cancel: ReviewRun(True, REPORT), tmp_path)
    assert _status(board, worker)["draining"] is False
    worker.drain(0)
    assert _status(board, worker)["draining"] is True


def test_the_status_route_needs_no_signature(tmp_path):
    board = Board(tmp_path / "queue.json")
    result = handle_delivery(
        "GET", "/status", {}, b"", _config(tmp_path), board, deps=NO_ADMISSION_DEPS
    )
    assert result.status == 200
    assert json.loads(result.body)["idle"] is True
    post = handle_delivery(
        "POST", "/status", {}, b"", _config(tmp_path), board, deps=NO_ADMISSION_DEPS
    )
    assert post.status == 404


class _FakeServer:
    def __init__(self):
        self.serving = threading.Event()
        self.stopped = threading.Event()
        self.shutdowns = 0

    def serve_forever(self):
        self.serving.set()
        self.stopped.wait(5)

    def shutdown(self):
        self.shutdowns += 1
        self.stopped.set()


class _FakeWorker:
    def __init__(self, finished, in_flight):
        self.finished = finished
        self.count = in_flight
        self.budgets: list[float] = []
        self.serving_during_drain = False
        self.server: _FakeServer | None = None

    def in_flight(self):
        return self.count

    def drain(self, budget_s):
        self.budgets.append(budget_s)
        assert self.server is not None
        self.serving_during_drain = self.server.serving.wait(2)
        return self.finished


@pytest.mark.parametrize("finished", [True, False])
def test_a_stop_drains_while_the_server_keeps_taking_deliveries(finished):
    server = _FakeServer()
    worker = _FakeWorker(finished, 1)
    worker.server = server
    lines: list[str] = []
    _drain_on_stop(server, worker, lines.append)  # type: ignore[arg-type]
    assert worker.budgets == [SHUTDOWN_DRAIN_S]
    assert worker.serving_during_drain is True
    assert server.shutdowns == 1
    assert "draining 1 job(s) in flight for up to 180s" in lines[0]
    if finished:
        assert "drained" in lines[-1]
    else:
        assert "cancelling 1 job(s) still in flight" in lines[-1]


def test_the_first_stop_signal_drains_before_the_worker_stops(tmp_path):
    """The stop signal lands in ``serve_forever`` as KeyboardInterrupt
    (`stops.install_interrupts`). The running review finishes during the
    drain, and the worker is stopped and the socket closed only after."""
    board = Board(tmp_path / "queue.json")
    started, release = threading.Event(), threading.Event()
    cancelled: list[str] = []
    worker = _worker(board, _blocking_runner(started, release, cancelled), tmp_path)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=MOMENT)
    worker.start()
    assert started.wait(2)
    order: list[str] = []

    class _Server:
        calls = 0

        def serve_forever(self):
            self.calls += 1
            if self.calls == 1:
                raise KeyboardInterrupt
            order.append("serving during the drain")
            release.set()

        def shutdown(self):
            order.append("shutdown")

        def server_close(self):
            order.append("closed")

    lines: list[str] = []
    _serve_until_stopped(_Server(), worker, lines.append)  # type: ignore[arg-type]
    assert order == ["serving during the drain", "shutdown", "closed"]
    assert cancelled == []
    assert board.states() == ((SHA_A, JobState.DONE),)
    assert not worker.healthy()
    assert "drained" in lines[-1]


@pytest.fixture
def _workers(monkeypatch):
    """The workers `serve` makes, stopped here if it left them running, so
    a failure does not hang the suite."""
    made: list[Worker] = []

    class Recorded(Worker):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(service_module, "Worker", Recorded)
    yield made
    for worker in made:
        worker.stop(timeout=5)


def _lasting_threads() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if not t.daemon}


def _boot(root, log=lambda line: None):
    return serve(
        _config(root),
        {},
        runner=lambda event, cancel: ReviewRun(False, error="x"),
        log=log,
    )


def test_a_boot_step_that_fails_leaves_no_thread_behind(tmp_path, _workers):
    """#1519: the worker threads are not daemons, so a boot that failed
    after they started kept the process, and its paid reviews, running with
    no server."""
    before = _lasting_threads()
    (tmp_path / "inbox").write_text("not a directory")
    with pytest.raises(NotADirectoryError):
        _boot(tmp_path)
    assert _lasting_threads() == before
    assert len(_workers) == 1


def test_a_stop_signal_during_the_boot_drains_and_exits(
    tmp_path, _workers, monkeypatch
):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    before = _lasting_threads()
    monkeypatch.setattr(service_module, "start_redelivery", interrupted)
    lines: list[str] = []
    try:
        assert _boot(tmp_path, lines.append) == 0
    except KeyboardInterrupt:  # it would end the whole test run
        pytest.fail("the stop signal was not handled")
    assert _lasting_threads() == before
    assert len(_workers) == 1
    assert any("stop received; draining 0 job(s)" in line for line in lines)


def _fetches(*answers):
    replies = list(answers)
    seen: list[str] = []

    def fetch(url):
        seen.append(url)
        answer = replies.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return fetch, seen


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


URL = "https://atlas-reviewer-service.fly.dev/status"


def _wait(fetch, clock, timeout=60.0, interval=15.0):
    lines: list[str] = []
    outcome = wait_for_idle(
        URL,
        timeout,
        interval,
        fetch=fetch,
        clock=clock,
        sleep=clock.sleep,
        log=lines.append,
    )
    return outcome, lines


def test_wait_idle_returns_at_once_when_idle():
    fetch, seen = _fetches({"idle": True})
    clock = _Clock()
    outcome, lines = _wait(fetch, clock)
    assert outcome == "idle"
    assert lines == ["atlas-reviewer: wait-idle: idle; deploying now"]
    assert seen == [URL]
    assert clock.now == 0


def test_wait_idle_waits_out_a_running_review():
    busy = {"idle": False, "running": 1, "posting": 0, "queued": 0}
    fetch, _seen = _fetches(busy, busy, {"idle": True})
    clock = _Clock()
    outcome, lines = _wait(fetch, clock)
    assert outcome == "idle"
    assert clock.now == 30
    # The busy line is logged once, not on every poll.
    assert sum("busy (running 1, posting 0, queued 0)" in line for line in lines) == 1


def test_wait_idle_gives_up_at_the_timeout_and_lets_the_deploy_go():
    busy = {"idle": False, "running": 1}
    fetch, _seen = _fetches(*([busy] * 10))
    clock = _Clock()
    outcome, lines = _wait(fetch, clock, timeout=40, interval=15)
    assert outcome == "timed out"
    assert clock.now == 40
    assert "still busy after 40s" in lines[-1]


def test_wait_idle_goes_on_when_the_old_release_has_no_status():
    fetch, _seen = _fetches(service_wait_idle._NoStatus())
    outcome, lines = _wait(fetch, _Clock())
    assert outcome == "no status"
    assert lines == [f"atlas-reviewer: wait-idle: no status at {URL}; deploying now"]


def test_wait_idle_goes_on_after_three_failed_reads_in_a_row():
    fetch, seen = _fetches(OSError(), OSError(), OSError())
    outcome, lines = _wait(fetch, _Clock())
    assert outcome == "no status"
    assert len(seen) == 3
    assert "after 3 tries (OSError)" in lines[-1]


def test_one_good_read_resets_the_failure_count():
    busy = {"idle": False, "running": 1}
    fetch, seen = _fetches(OSError(), OSError(), busy, OSError(), {"idle": True})
    outcome, _lines = _wait(fetch, _Clock(), timeout=600)
    assert outcome == "idle"
    assert len(seen) == 5


def test_fetch_status_turns_a_404_into_no_status(monkeypatch):
    def urlopen(request, timeout):
        raise urllib.error.HTTPError(URL, 404, "not found", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(service_wait_idle.urllib.request, "urlopen", urlopen)
    with pytest.raises(service_wait_idle._NoStatus):
        service_wait_idle.fetch_status(URL)


def test_fetch_status_reads_a_json_object(monkeypatch):
    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, limit):
            return b'{"idle": true}'

    monkeypatch.setattr(
        service_wait_idle.urllib.request,
        "urlopen",
        lambda request, timeout: _Response(),
    )
    assert service_wait_idle.fetch_status(URL) == {"idle": True}


def test_fetch_status_refuses_a_body_that_is_not_an_object(monkeypatch):
    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, limit):
            return b"[1]"

    monkeypatch.setattr(
        service_wait_idle.urllib.request,
        "urlopen",
        lambda request, timeout: _Response(),
    )
    with pytest.raises(TypeError, match="not a JSON object"):
        service_wait_idle.fetch_status(URL)


def test_wait_idle_main_exits_0_and_refuses_bad_arguments(monkeypatch):
    calls: list[tuple[str, float, float]] = []
    monkeypatch.setattr(
        service_wait_idle,
        "wait_for_idle",
        lambda url, timeout, interval: calls.append((url, timeout, interval)) or "idle",
    )
    assert service_wait_idle.main(["--url", URL, "--timeout", "1800"]) == 0
    assert calls == [(URL, 1800.0, 15.0)]
    with pytest.raises(SystemExit) as plain:
        service_wait_idle.main(["--url", "http://example.test/status"])
    assert plain.value.code == 2
    with pytest.raises(SystemExit) as zero:
        service_wait_idle.main(["--url", URL, "--timeout", "0"])
    assert zero.value.code == 2


def test_the_redelivery_passes_stop_with_the_service(tmp_path, _workers, monkeypatch):
    """#1524: the passes repeat, so the service has to end them."""
    given: list[threading.Event] = []

    def interrupted(*args, stop):
        given.append(stop)
        assert not stop.is_set()
        raise KeyboardInterrupt

    monkeypatch.setattr(service_module, "start_redelivery", interrupted)
    assert _boot(tmp_path) == 0
    assert given[0].is_set()
