# SPDX-License-Identifier: MIT
"""Review runs handed to workers through Postgres (D1230).

The coordinator's `RemoteRunner` and the worker loop run here against an
in-memory store with `PgDispatch`'s contract, and, when
`ATLAS_TEST_DATABASE_URL` is set (the `reviewer-queue-postgres` CI job),
against a real server too."""

from __future__ import annotations

import itertools
import json
import os
import threading
import time
from pathlib import Path

import pytest

from atlas_reviewer import service_dispatch as sd
from atlas_reviewer import service_status
from atlas_reviewer.attestation import (
    AttemptLedger,
    AttemptOutcome,
    Attestation,
    LensKey,
    Settled,
    next_step,
)
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.ledger import RUNNER_LEDGER
from atlas_reviewer.service_run import ReviewReport, ReviewRun, round_log_path, run_dir

DSN = os.environ.get("ATLAS_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not DSN, reason="ATLAS_TEST_DATABASE_URL is not set")

EVENT = PrEvent("octo/repo", 7, "a" * 40, delta_from="b" * 40, rerun=3)


def _event(n: int) -> PrEvent:
    """Another head of the pull request: runs of one head wait on each other."""
    return PrEvent("octo/repo", 7, f"{n:040x}")


_tokens = iter(range(10**9))


def _token() -> str:
    return f"t{next(_tokens)}"


def _report(**overrides) -> ReviewReport:
    fields = {
        "lenses_run": ("lens-a",),
        "lenses_not_run": (),
        "files_note": "all files",
        "files_not_read": (),
        "limit_stops": (),
        "cost_lines": ("$0.10",),
        "recommended_event": "COMMENT",
        "findings": ("- [Major] thing",),
        "coverage_complete": True,
        "lens_summaries": ({"lens": "lens-a", "turns": 3},),
    }
    fields.update(overrides)
    return ReviewReport(**fields)


# -- an in-memory store with PgDispatch's contract --------------------------------


class FakeDispatch:
    def __init__(self) -> None:
        self.rows: dict[int, dict] = {}
        self.chunks: list[tuple[int, int, sd.Chunk]] = []
        self.next_id = 1
        self.next_seq = 1
        self.now = 0.0
        self.fail: list[str] = []
        self.calls: list[tuple[str, tuple[tuple[str, int], ...]]] = []
        self.lock = threading.Lock()

    def _maybe_fail(self, what: str) -> None:
        if what in self.fail:
            self.fail.remove(what)
            raise sd.DispatchError(f"could not {what}")

    def submit(self, event, round_log, token, lens_ledger=b""):
        with self.lock:
            self._maybe_fail("submit")
            run_id = self.next_id
            self.next_id += 1
            self.rows[run_id] = {
                "token": token,
                "event": json.loads(json.dumps(sd.event_to_json(event))),
                "round_log": bytes(round_log),
                "lens_ledger": bytes(lens_ledger),
                "state": sd.QUEUED,
                "lease_id": "",
                "lease_until": None,
                "cancel": False,
                "result": None,
            }
            return run_id

    def poll(self, run_id, after):
        with self.lock:
            self._maybe_fail("poll")
            row = self.rows.get(run_id)
            if row is None:
                raise sd.DispatchError(f"review run {run_id} is gone")
            lapsed = row["lease_until"] is not None and row["lease_until"] < self.now
            chunks = tuple(
                (seq, chunk)
                for rid, seq, chunk in self.chunks
                if rid == run_id and seq > after
            )[: sd.POLL_CHUNKS]
            return sd.RunState(row["state"], lapsed, row["result"], chunks)

    def busy(self):
        with self.lock:
            self._maybe_fail("busy")
            return any(
                row["state"] == sd.CLAIMED and row["lease_until"] >= self.now
                for row in self.rows.values()
            )

    def cancel(self, run_id):
        with self.lock:
            row = self.rows[run_id]
            row["cancel"] = True
            if row["state"] == sd.QUEUED:
                row["state"] = sd.ABANDONED

    def cancel_token(self, token):
        self._maybe_fail("cancel_token")
        mine = [run_id for run_id, row in self.rows.items() if row["token"] == token]
        for run_id in mine:
            self.cancel(run_id)
        return all(self.rows[run_id]["state"] == sd.ABANDONED for run_id in mine)

    def abandon(self, run_id):
        with self.lock:
            row = self.rows[run_id]
            lapsed = row["lease_until"] is not None and row["lease_until"] < self.now
            if row["state"] == sd.QUEUED or (row["state"] == sd.CLAIMED and lapsed):
                row["state"] = sd.ABANDONED
                row["cancel"] = True
                return True
            return False

    def abandon_open(self):
        with self.lock:
            count = 0
            for row in self.rows.values():
                if row["state"] in (sd.QUEUED, sd.CLAIMED):
                    count += 1
                    row["cancel"] = True
                    lapsed = (
                        row["lease_until"] is not None and row["lease_until"] < self.now
                    )
                    if row["state"] == sd.QUEUED or lapsed:
                        row["state"] = sd.ABANDONED
            return count

    def forget(self, run_id):
        with self.lock:
            self.rows.pop(run_id, None)
            self.chunks = [c for c in self.chunks if c[0] != run_id]

    def claim(self, worker, lease_s=sd.LEASE_S):
        with self.lock:
            self._maybe_fail("claim")
            held = {
                (r["event"]["repo"], r["event"]["pr_number"], r["event"]["head_sha"])
                for r in self.rows.values()
                if r["state"] == sd.CLAIMED and r["lease_until"] >= self.now
            }
            for run_id, row in sorted(self.rows.items()):
                head = (
                    row["event"]["repo"],
                    row["event"]["pr_number"],
                    row["event"]["head_sha"],
                )
                if row["state"] == sd.QUEUED and not row["cancel"] and head not in held:
                    row["state"] = sd.CLAIMED
                    row["lease_id"] = f"lease-{run_id}"
                    row["lease_until"] = self.now + lease_s
                    return sd.Claim(
                        run_id,
                        row["lease_id"],
                        sd.event_from_json(row["event"]),
                        row["round_log"],
                        row["token"],
                        row["lens_ledger"],
                    )
            return None

    def _held(self, claim, *, live):
        row = self.rows.get(claim.run_id)
        ok = (
            row is not None
            and row["lease_id"] == claim.lease_id
            and row["state"] == sd.CLAIMED
            and (not live or row["lease_until"] >= self.now)
        )
        if not ok:
            raise sd.LeaseLost(f"review run {claim.run_id} is no longer held")
        return row

    def _store(self, run_id, chunks):
        for chunk in chunks:
            self.chunks.append((run_id, self.next_seq, chunk))
            self.next_seq += 1

    def renew(self, claim, chunks, lease_s=sd.LEASE_S, *, finishing=False):
        with self.lock:
            self._maybe_fail("renew")
            row = self._held(claim, live=not finishing)
            row["lease_until"] = self.now + lease_s
            self._store(claim.run_id, chunks)
            self.calls.append(("renew", tuple((c.name, c.offset) for c in chunks)))
            return row["cancel"]

    def finish(self, claim, result, chunks):
        with self.lock:
            self._maybe_fail("finish")
            row = self._held(claim, live=False)
            row["state"] = sd.DONE
            row["result"] = json.loads(json.dumps(result))
            self._store(claim.run_id, chunks)
            self.calls.append(("finish", tuple((c.name, c.offset) for c in chunks)))

    def close(self):
        pass


# One schema per xdist worker: the CI job runs this module in parallel
# against one database, and a run one test queued must not be claimed or
# cleared by another.
SCHEMA = f"dispatch_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"


def _isolated(dsn):
    from atlas_reviewer.service_pg import connect

    conn = connect(dsn)
    cur = conn.cursor()
    cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
    cur.execute(f"SET search_path TO {SCHEMA}")
    conn.commit()
    return conn


def _pg() -> sd.PgDispatch:
    return sd.PgDispatch(DSN, connector=_isolated)


class PgTestDispatch(sd.PgDispatch):
    """A real store, in this worker's schema, whose tables start empty."""

    def __init__(self) -> None:
        super().__init__(DSN, connector=_isolated)
        with self._session("reset") as cur:
            cur.execute("DELETE FROM atlas_runs")


@pytest.fixture(params=["fake", pytest.param("postgres", marks=needs_db)])
def store(request):
    if request.param == "fake":
        yield FakeDispatch()
        return
    pg = PgTestDispatch()
    yield pg
    pg.close()


# -- codecs -----------------------------------------------------------------------------


def test_event_round_trips():
    assert sd.event_from_json(json.loads(json.dumps(sd.event_to_json(EVENT)))) == EVENT


@pytest.mark.parametrize(
    "raw", [[], {"repo": "bad", "pr_number": 1, "head_sha": "a" * 40}]
)
def test_event_refuses_bad_input(raw):
    with pytest.raises(sd.DispatchError):
        sd.event_from_json(raw)


def test_run_round_trips_through_json():
    run = ReviewRun(
        True,
        _report(),
        sprites_failures=({"endpoint": "PUT /x", "status": 502},),
        stderr_tail="tail",
        events_trail=({"phase": "lens"},),
    )
    back = sd.run_from_json(json.loads(json.dumps(sd.run_to_json(run))))
    assert back == run


def _unstorable() -> ReviewRun:
    """A finished review that carries what `jsonb` refuses."""
    return ReviewRun(
        True,
        _report(lens_summaries=({"lens": "a\ud800b", "seconds": float("nan")},)),
        sprites_failures=({"error": "HTTP 502: bad\x00gateway", "n": float("inf")},),
        stderr_tail="tail \ud83d\ude00",
        events_trail=({"ke\x00y": -float("inf"), "s": 1.5},),
    )


def test_a_result_holds_nothing_jsonb_refuses():
    raw = sd.run_to_json(_unstorable())
    text = json.dumps(raw, allow_nan=False)
    assert "\\u0000" not in text
    assert "\\ud800" not in text
    # A whole pair is one character, and is kept.
    assert raw["stderr_tail"] == "tail \U0001f600"
    run = sd.run_from_json(json.loads(text))
    assert run.sprites_failures == ({"error": "HTTP 502: bad\ufffdgateway", "n": None},)
    assert run.events_trail == ({"ke\ufffdy": None, "s": 1.5},)
    assert run.report is not None
    assert run.report.lens_summaries == ({"lens": "a\ufffdb", "seconds": None},)


@needs_db
def test_only_a_finished_run_renews_a_lapsed_lease_on_the_server(tmp_path):
    store = PgTestDispatch()
    store.submit(EVENT, b"", _token())
    claim = store.claim("w1", lease_s=-1)
    with pytest.raises(sd.LeaseLost):
        store.renew(claim, [])
    assert store.renew(claim, [], finishing=True) is False
    store.renew(claim, [], lease_s=-1)
    assert store.abandon(claim.run_id)
    with pytest.raises(sd.LeaseLost):
        store.renew(claim, [], finishing=True)
    store.close()


@needs_db
def test_the_server_takes_a_result_with_raw_text_in_it(tmp_path):
    store = PgTestDispatch()
    claim = _claimed(store, tmp_path)
    store.finish(claim, sd.run_to_json(_unstorable()), [])
    state = store.poll(claim.run_id, 0)
    assert state.state == sd.DONE
    assert sd.run_from_json(state.result).ok
    store.close()


@needs_db
def test_the_server_refusing_data_is_told_from_an_outage(tmp_path):
    store = PgTestDispatch()
    claim = _claimed(store, tmp_path)
    with pytest.raises(sd.DataRefused, match="22P05"):
        store.finish(claim, {"error": "a\x00b"}, [])
    store.close()


def test_failed_run_round_trips():
    run = ReviewRun(False, error="review deadline")
    assert sd.run_from_json(json.loads(json.dumps(sd.run_to_json(run)))) == run


@pytest.mark.parametrize(
    "raw",
    [
        None,
        {"ok": "yes"},
        {"ok": True, "report": []},
        {"ok": True, "report": {"bogus": 1}},
        {"ok": True, "report": {"lenses_run": []}},
    ],
)
def test_a_result_that_does_not_decode_is_a_failed_review(raw):
    run = sd.run_from_json(raw)
    assert not run.ok
    assert "result" in run.error


def test_dispatch_from_env():
    assert sd.dispatch_from_env({}) == "local"
    assert sd.dispatch_from_env({sd.DISPATCH_ENV: " Postgres "}) == "postgres"
    with pytest.raises(ValueError, match=sd.DISPATCH_ENV):
        sd.dispatch_from_env({sd.DISPATCH_ENV: "redis"})


# -- the files --------------------------------------------------------------------------


def test_file_tail_sends_appends_then_restarts_on_a_rewrite(tmp_path):
    path = tmp_path / "events.jsonl"
    tail = sd.FileTail(path, "events.jsonl")
    assert tail.take() is None
    assert not tail.pending
    path.write_bytes(b"one\n")
    assert tail.pending
    assert tail.take() == sd.Chunk("events.jsonl", 0, b"one\n")
    assert tail.take() is None
    with path.open("ab") as handle:
        handle.write(b"two\n")
    assert tail.take() == sd.Chunk("events.jsonl", 4, b"two\n")
    path.write_bytes(b"x")  # cut short
    assert tail.take() == sd.Chunk("events.jsonl", 0, b"x")
    path.rename(tmp_path / "events.jsonl.1")  # rotation: a new file
    path.write_bytes(b"xy")
    assert tail.take() == sd.Chunk("events.jsonl", 0, b"xy")


def test_file_tail_limits_a_chunk_and_rewinds(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"abcdef")
    tail = sd.FileTail(path, "f")
    assert tail.take(limit=4) == sd.Chunk("f", 0, b"abcd")
    assert tail.take(limit=4) == sd.Chunk("f", 4, b"ef")
    tail.rewind()
    assert tail.take(limit=4) == sd.Chunk("f", 4, b"ef")


def test_file_tail_starts_after_what_the_coordinator_sent(tmp_path):
    path = tmp_path / "round"
    path.write_bytes(b"old\n")
    tail = sd.FileTail(path, sd.ROUND_LOG, sent=4)
    assert tail.take() is None
    with path.open("ab") as handle:
        handle.write(b"new\n")
    assert tail.take() == sd.Chunk(sd.ROUND_LOG, 4, b"new\n")
    gone = sd.FileTail(tmp_path / "missing", "x", sent=9)
    assert gone.take() is None


def test_take_chunks_skips_quiet_files(tmp_path):
    (tmp_path / "a").write_bytes(b"1")
    tails = [sd.FileTail(tmp_path / "a", "a"), sd.FileTail(tmp_path / "b", "b")]
    assert sd.take_chunks(tails) == [sd.Chunk("a", 0, b"1")]


def test_mirror_appends_after_an_earlier_attempt_and_replaces_the_draft(tmp_path):
    directory = run_dir(tmp_path, EVENT)
    directory.mkdir(parents=True)
    (directory / "events.jsonl").write_bytes(b"earlier\n")
    (directory / "draft.md").write_bytes(b"an old draft that is longer")
    mirror = sd.RunMirror(tmp_path, EVENT)
    mirror.apply(sd.Chunk("events.jsonl", 0, b"run\n"))
    mirror.apply(sd.Chunk("events.jsonl", 4, b"more\n"))
    mirror.apply(sd.Chunk("draft.md", 0, b"new"))
    mirror.apply(sd.Chunk(f"state/{RUNNER_LEDGER}", 0, b"runner\n"))
    mirror.apply(sd.Chunk(sd.ROUND_LOG, 0, b"round\n"))
    assert (directory / "events.jsonl").read_bytes() == b"earlier\nrun\nmore\n"
    assert (directory / "draft.md").read_bytes() == b"new"
    assert (directory / "state" / RUNNER_LEDGER).read_bytes() == b"runner\n"
    assert round_log_path(tmp_path, EVENT).read_bytes() == b"round\n"
    # A restarted file goes back to the base, not to empty.
    mirror.apply(sd.Chunk("events.jsonl", 0, b"again\n"))
    assert (directory / "events.jsonl").read_bytes() == b"earlier\nagain\n"


@pytest.mark.parametrize(
    "chunk",
    [sd.Chunk("../escape", 0, b""), sd.Chunk("draft.md", -1, b"")],
)
def test_mirror_refuses_a_file_it_does_not_keep(tmp_path, chunk):
    with pytest.raises(sd.DispatchError):
        sd.RunMirror(tmp_path, EVENT).apply(chunk)


def test_mirror_refuses_a_chunk_past_the_end_of_its_copy(tmp_path):
    mirror = sd.RunMirror(tmp_path, EVENT)
    mirror.apply(sd.Chunk("draft.md", 0, b"ab"))
    mirror.apply(sd.Chunk("draft.md", 2, b"c"))
    with pytest.raises(sd.DispatchError, match="past the end"):
        mirror.apply(sd.Chunk("draft.md", 10**9, b"x"))
    assert (run_dir(tmp_path, EVENT) / "draft.md").read_bytes() == b"abc"


# -- the coordinator and the worker, end to end -----------------------------------------


def _writing_runner(draft: bytes = b"# draft\n", *, report=None, block=None):
    """A runner that writes the files a review child writes."""

    def run(event, cancel):
        directory = run_dir(sd_state["worker"], event)
        (directory / "events.jsonl").write_bytes(b'{"phase": "start"}\n')
        (directory / "state").mkdir(exist_ok=True)
        (directory / "state" / RUNNER_LEDGER).write_bytes(b"cqa-rev-1\n")
        with round_log_path(sd_state["worker"], event).open("ab") as handle:
            handle.write(b'{"round": 2}\n')
        if block is not None:
            block(cancel)
            if cancel.is_set():
                return ReviewRun(False, error="superseded")
        (directory / "draft.md").write_bytes(draft)
        return ReviewRun(True, report or _report())

    return run


sd_state: dict[str, Path] = {}


def _worker_thread(store, runner, root, **kwargs):
    stop = threading.Event()
    kwargs.setdefault("idle_exit_s", 30.0)
    thread = threading.Thread(
        target=sd.serve_worker,
        args=(store, runner, root),
        kwargs={
            "worker": "w1",
            "stop": stop,
            "poll_s": 0.01,
            "renew_s": 0.02,
            "log": lambda line: None,
            **kwargs,
        },
        daemon=True,
    )
    thread.start()
    return thread, stop


def test_a_remote_run_mirrors_the_files_and_returns_the_result(tmp_path, store):
    coordinator, worker = tmp_path / "c", tmp_path / "w"
    sd_state["worker"] = worker
    round_log_path(coordinator, EVENT).parent.mkdir(parents=True)
    round_log_path(coordinator, EVENT).write_bytes(b'{"round": 1}\n')
    thread, stop = _worker_thread(store, _writing_runner(), worker)
    runner = sd.RemoteRunner(store, coordinator, deadline_s=60, poll_s=0.01)
    run = runner(EVENT, threading.Event())
    stop.set()
    thread.join(5)
    assert run == ReviewRun(True, _report())
    directory = run_dir(coordinator, EVENT)
    assert (directory / "draft.md").read_bytes() == b"# draft\n"
    assert (directory / "events.jsonl").read_bytes() == b'{"phase": "start"}\n'
    assert (directory / "state" / RUNNER_LEDGER).read_bytes() == b"cqa-rev-1\n"
    assert round_log_path(coordinator, EVENT).read_bytes() == (
        b'{"round": 1}\n{"round": 2}\n'
    )
    # The worker keeps nothing; the coordinator dropped the finished row.
    assert not run_dir(worker, EVENT).exists()
    assert not round_log_path(worker, EVENT).exists()


def _lens_key(lens: str) -> LensKey:
    return LensKey(EVENT.repo, EVENT.pr_number, EVENT.head_sha, lens, "0" * 64)


class _Lenses:
    """A worker's child that keeps the lens ledger a review keeps: each lens
    it has not settled runs, and ``finishing`` says when one finishes."""

    def __init__(self, root: Path, finishing=lambda lens: True) -> None:
        self.root, self.finishing = root, finishing
        self.ran: list[str] = []

    def __call__(self, event, cancel):
        path = run_dir(self.root, event) / sd.LENS_LEDGER
        ledger = AttemptLedger(path, SystemClock())
        for lens in ("a", "b"):
            key = _lens_key(lens)
            step = next_step(ledger.attempts(key))
            if isinstance(step, Settled):
                continue
            self.ran.append(lens)
            ledger.start(key, step.number)
            if not self.finishing(lens):
                cancel.wait(20)
                return ReviewRun(False, error="superseded")
            done = AttemptOutcome(Attestation.ATTESTED, turns=1)
            ledger.finish(key, step.number, done, scrub=str)
        return ReviewRun(True, _report())


def _restarted_mid_review(tmp_path, store) -> Path:
    """The coordinator's state after its process stopped while lens ``b`` of
    the head ran on a worker, and its next process cancelled that run."""
    coordinator = tmp_path / "c"
    child = _Lenses(tmp_path / "w1", finishing=lambda lens: lens != "b")
    thread, stop = _worker_thread(store, child, tmp_path / "w1")

    def sleeper(seconds):
        ledger = AttemptLedger(
            run_dir(coordinator, EVENT) / sd.LENS_LEDGER, SystemClock()
        )
        if ledger.attempts(_lens_key("b")):
            raise KeyboardInterrupt
        time.sleep(0.005)

    runner = sd.RemoteRunner(store, coordinator, deadline_s=60, sleeper=sleeper)
    with pytest.raises(KeyboardInterrupt):
        runner(EVENT, threading.Event())
    assert child.ran == ["a", "b"]
    assert store.abandon_open() == 1
    stop.set()
    thread.join(5)
    return coordinator


def _run_again(tmp_path, store, coordinator: Path) -> _Lenses:
    child = _Lenses(tmp_path / "w2")
    thread, stop = _worker_thread(store, child, tmp_path / "w2")
    runner = sd.RemoteRunner(store, coordinator, deadline_s=60, poll_s=0.01)
    assert runner(EVENT, threading.Event()).ok
    stop.set()
    thread.join(5)
    return child


def test_a_restart_does_not_pay_again_for_the_lenses_that_finished(tmp_path, store):
    """#1526: a local run kept its finished lenses through a restart, and a
    worker's run threw them away."""
    coordinator = _restarted_mid_review(tmp_path, store)
    assert _run_again(tmp_path, store, coordinator).ran == ["b"]
    # The coordinator's copy holds both runs, once each.
    path = run_dir(coordinator, EVENT) / sd.LENS_LEDGER
    lines = [json.loads(line) for line in path.read_bytes().splitlines()]
    assert [(r["key"]["lens"], r["attempt"], r["event"]) for r in lines] == [
        ("a", 1, "started"), ("a", 1, "finished"), ("b", 1, "started"),
        ("b", 2, "started"), ("b", 2, "finished"),
    ]  # fmt: skip


def test_a_lens_record_cut_short_does_not_stop_the_next_run(tmp_path):
    store = FakeDispatch()
    coordinator = _restarted_mid_review(tmp_path, store)
    path = run_dir(coordinator, EVENT) / sd.LENS_LEDGER
    path.write_bytes(path.read_bytes()[:-20])  # b's start
    assert _run_again(tmp_path, store, coordinator).ran == ["b"]
    # And one cut inside a's result runs a again.
    path.write_bytes(path.read_bytes()[:600])
    again = _run_again(tmp_path, FakeDispatch(), coordinator)
    assert again.ran == ["a", "b"]


@pytest.mark.parametrize("fault", ["too large", "unreadable"])
def test_a_lens_ledger_that_cannot_be_sent_costs_only_its_lenses(
    tmp_path, monkeypatch, fault
):
    store = FakeDispatch()
    coordinator = _restarted_mid_review(tmp_path, store)
    if fault == "too large":
        monkeypatch.setattr(sd, "LENS_LEDGER_BYTES", 10)
    else:
        path = run_dir(coordinator, EVENT) / sd.LENS_LEDGER
        path.unlink()
        path.symlink_to(path)  # as root, a mode would not refuse the read
        monkeypatch.setattr(sd.RunMirror, "apply", lambda self, chunk: None)
    assert _run_again(tmp_path, store, coordinator).ran == ["a", "b"]


def test_the_lens_ledger_goes_back_from_where_the_claim_left_it(tmp_path):
    store = FakeDispatch()
    store.submit(EVENT, b"", _token(), b"{}\n")
    claim = store.claim("w1")
    sd.run_claimed(
        store, _Lenses(tmp_path), tmp_path, claim, stop=threading.Event(),
        log=lambda line: None,
    )  # fmt: skip
    sent = [c.offset for _, _, c in store.chunks if c.name == sd.LENS_LEDGER]
    assert sent[0] == 3


def test_an_older_coordinator_is_not_sent_the_lens_ledger(tmp_path):
    """The workers are released first. A coordinator of the release before
    leaves the column empty, and refuses a file it does not know."""
    store = FakeDispatch()
    store.submit(EVENT, b"", _token())
    store.rows[1]["lens_ledger"] = None
    claim = store.claim("w1")
    sd.run_claimed(
        store, _Lenses(tmp_path), tmp_path, claim, stop=threading.Event(),
        log=lambda line: None,
    )  # fmt: skip
    assert store.rows[1]["state"] == sd.DONE
    assert sd.LENS_LEDGER not in {chunk.name for _, _, chunk in store.chunks}


def test_a_cancel_stops_the_worker_run(tmp_path, store):
    sd_state["worker"] = tmp_path / "w"
    started = threading.Event()

    def block(cancel):
        started.set()
        cancel.wait(10)

    thread, stop = _worker_thread(store, _writing_runner(block=block), tmp_path / "w")
    cancel = threading.Event()
    runner = sd.RemoteRunner(store, tmp_path / "c", deadline_s=60, poll_s=0.01)
    threading.Thread(
        target=lambda: (started.wait(10), cancel.set()), daemon=True
    ).start()
    run = runner(EVENT, cancel)
    stop.set()
    thread.join(5)
    assert run.error == "superseded"
    assert started.is_set()


def test_a_cancel_before_any_worker_abandons_the_run(tmp_path, store):
    cancel = threading.Event()
    cancel.set()
    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, poll_s=0.01)
    assert runner(EVENT, cancel) == ReviewRun(
        False, error="superseded", reason=service_status.SUPERSEDED
    )
    assert store.claim("w1") is None


def test_a_run_no_worker_claims_is_given_up(tmp_path):
    store = FakeDispatch()
    clock = iter(range(0, 10_000, 100)).__next__
    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=60,
        claim_wait_s=300,
        poll_s=0,
        clock=clock,
        sleeper=lambda s: None,
    )
    assert runner(EVENT, threading.Event()) == ReviewRun(
        False, error=sd.NO_WORKER, reason=service_status.NO_WORKER
    )
    assert store.rows[1]["state"] == sd.ABANDONED


class _BusyPool:
    """One worker on another pull request's run until ``free_at``, and a run
    that waits behind it, on a fake clock."""

    def __init__(self, root: Path, *, free_at: float, takes_s: float = 0, **kwargs):
        self.store = store = FakeDispatch()
        self.free_at, self.takes_s = free_at, takes_s
        self.cancel = threading.Event()
        store.submit(_event(1), b"", _token())
        self.first = store.claim("w1")
        self.runner = sd.RemoteRunner(
            store,
            root,
            deadline_s=3600,
            clock=lambda: store.now,
            sleeper=self._sleep,
            **kwargs,
        )
        # The coordinator's boot, which would cancel the run in hand.
        self.runner._recovered = True

    def _sleep(self, seconds: float) -> None:
        store = self.store
        store.now += seconds
        assert seconds > 0 and store.now < 20_000, "the run waits for ever"
        if store.now < self.free_at:
            store.renew(self.first, [])
            return
        if store.rows[1]["state"] == sd.CLAIMED:
            store.finish(self.first, {}, [])
            self.second = store.claim("w1", lease_s=10**9)
        elif self.takes_s and store.now >= self.free_at + self.takes_s:
            store.finish(self.second, sd.run_to_json(ReviewRun(True, _report())), [])

    def run(self) -> ReviewRun:
        return self.runner(EVENT, self.cancel)


@pytest.mark.parametrize("busy_s", [1200, 5000])
def test_a_run_behind_a_busy_worker_waits_and_keeps_its_own_time(tmp_path, busy_s):
    """#1522: the overflow of a burst failed after ten minutes with "no
    worker". The wait does not come off the review's own hour either."""
    assert _BusyPool(tmp_path, free_at=busy_s, takes_s=3500).run().ok


def test_the_wait_for_a_worker_counts_from_when_none_is_left(tmp_path):
    pool = _BusyPool(tmp_path, free_at=1000)
    claim = pool.store.claim
    pool.store.claim = lambda *a, **k: None  # the worker exits after its run
    run = pool.run()
    assert run.reason == service_status.NO_WORKER
    assert 1000 + sd.CLAIM_WAIT_S <= pool.store.now + 2 * sd.POLL_S
    assert pool.store.now <= 1000 + sd.CLAIM_WAIT_S + 2 * sd.POLL_S
    assert claim("w1") is None


def test_the_wait_behind_busy_workers_has_an_end(tmp_path):
    pool = _BusyPool(tmp_path, free_at=10**9, queue_wait_s=2000, claim_wait_s=100)
    assert pool.run().reason == service_status.NO_WORKER
    assert 2000 <= pool.store.now <= 2100


def test_a_cancel_ends_the_wait_behind_a_busy_worker_at_once(tmp_path):
    pool = _BusyPool(tmp_path, free_at=10**9)
    sleep = pool.runner._sleep

    def sleeper(seconds):
        sleep(seconds)
        if pool.store.now >= 900:
            pool.cancel.set()

    pool.runner._sleep = sleeper
    assert pool.run().reason == service_status.SUPERSEDED
    assert pool.store.now <= 900 + sd.POLL_S


def test_a_failed_look_for_a_busy_worker_does_not_lose_the_run(tmp_path):
    pool = _BusyPool(tmp_path, free_at=1200, takes_s=60)
    pool.store.fail = ["busy", "busy"]
    assert pool.run().ok


def test_a_worker_is_busy_only_under_a_live_lease(store):
    assert not store.busy()
    store.submit(EVENT, b"", _token())
    assert not store.busy()
    claim = store.claim("w1")
    assert store.busy()
    store.finish(claim, {}, [])
    assert not store.busy()
    store.submit(_event(2), b"", _token())
    store.claim("w1", lease_s=-1)
    assert not store.busy()


def test_a_lapsed_lease_fails_the_review(tmp_path):
    store = FakeDispatch()

    def sleeper(seconds):
        if store.rows[1]["state"] == sd.QUEUED:
            store.claim("w1", lease_s=10)
        store.now += 30

    runner = sd.RemoteRunner(store, tmp_path, deadline_s=600, poll_s=1, sleeper=sleeper)
    assert runner(EVENT, threading.Event()) == ReviewRun(
        False, error=sd.WORKER_LOST, reason=service_status.WORKER_LOST
    )


def test_a_run_whose_worker_is_lost_says_what_it_was_doing(tmp_path):
    """#1378: the worker's own account goes with the worker, and what it had
    sent is in the run directory, which is dropped."""
    store = FakeDispatch()
    directory = run_dir(tmp_path, EVENT)
    directory.mkdir(parents=True)
    (directory / "stderr.txt").write_bytes(b"an earlier run\n")

    def sleeper(seconds):
        if store.rows[1]["state"] == sd.QUEUED:
            claim = store.claim("w1", lease_s=10)
            sent = [
                sd.Chunk("events.jsonl", 0, b'{"step": "lens settled"}\n'),
                sd.Chunk("stderr.txt", 0, b"out of memory\n"),
            ]
            store.renew(claim, sent, 10)
        store.now += 30

    runner = sd.RemoteRunner(store, tmp_path, deadline_s=600, poll_s=1, sleeper=sleeper)
    run = runner(EVENT, threading.Event())
    assert run.reason == service_status.WORKER_LOST
    assert run.events_trail == ({"step": "lens settled"},)
    assert run.stderr_tail == "out of memory\n"


def test_the_workers_own_account_is_not_replaced(tmp_path):
    store = FakeDispatch()

    def sleeper(seconds):
        claim = store.claim("w1")
        told = ReviewRun(False, error="x", stderr_tail="the worker's")
        chunk = sd.Chunk("stderr.txt", 0, b"the copy's")
        store.finish(claim, sd.run_to_json(told), [chunk])

    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, poll_s=1, sleeper=sleeper)
    assert runner(EVENT, threading.Event()).stderr_tail == "the worker's"


def test_the_deadline_cancels_a_claimed_run(tmp_path):
    store = FakeDispatch()
    ticks = iter(range(0, 100_000, 50))

    def sleeper(seconds):
        if store.rows[1]["state"] == sd.QUEUED:
            store.claim("w1", lease_s=10**9)

    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=100,
        claim_wait_s=100,
        poll_s=1,
        clock=lambda: next(ticks),
        sleeper=sleeper,
    )
    assert runner(EVENT, threading.Event()) == ReviewRun(
        False, error="review deadline", reason=service_status.DEADLINE
    )
    assert store.rows[1]["cancel"]


def test_a_store_outage_is_retried_then_named(tmp_path):
    store = FakeDispatch()
    store.fail = ["submit"]
    runner = sd.RemoteRunner(
        store, tmp_path, deadline_s=60, poll_s=0, outage_s=0, sleeper=lambda s: None
    )
    run = runner(EVENT, threading.Event())
    assert run.error.startswith("could not dispatch the review")
    store.fail = ["poll"] * 5
    run = runner(EVENT, threading.Event())
    assert run.error.startswith("the review run was lost")


def test_a_lost_run_still_tells_its_worker_to_stop(tmp_path):
    store = FakeDispatch()
    lines: list[str] = []
    store.fail = ["poll"] * 5
    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=60,
        poll_s=0,
        outage_s=0,
        sleeper=lambda s: None,
        log=lines.append,
    )
    assert runner(EVENT, threading.Event()).error.startswith("the review run was lost")
    assert store.rows[1]["cancel"]
    assert lines == []


def test_a_cancel_that_does_not_land_is_logged(tmp_path):
    store = FakeDispatch()
    lines: list[str] = []

    def cancel(run_id):
        raise sd.DispatchError("could not cancel a review run")

    store.cancel = cancel
    store.fail = ["poll"] * 5
    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=60,
        poll_s=0,
        outage_s=0,
        sleeper=lambda s: None,
        log=lines.append,
    )
    runner(EVENT, threading.Event())
    assert "the cancel of review run 1 did not land" in lines[0]
    store = FakeDispatch()
    store.cancel = cancel
    ticks = iter(range(0, 100_000, 50))

    def sleeper(seconds):
        if store.rows[1]["state"] == sd.QUEUED:
            store.claim("w1", lease_s=10**9)

    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=100,
        claim_wait_s=100,
        poll_s=1,
        clock=lambda: next(ticks),
        sleeper=sleeper,
        log=lines.append,
    )
    assert runner(EVENT, threading.Event()).error == "review deadline"
    assert "review run 1 did not land" in lines[1]


def test_a_brief_outage_does_not_lose_the_run(tmp_path):
    store = FakeDispatch()
    store.fail = ["poll", "poll"]
    sd_state["worker"] = tmp_path / "w"

    def sleeper(seconds):
        claim = store.claim("w1")
        if claim is not None:
            sd.run_claimed(
                store,
                _writing_runner(),
                tmp_path / "w",
                claim,
                stop=threading.Event(),
                renew_s=0.01,
                log=lambda line: None,
            )

    runner = sd.RemoteRunner(
        store, tmp_path / "c", deadline_s=60, poll_s=1, sleeper=sleeper
    )
    assert runner(EVENT, threading.Event()).ok


class _Outage:
    """A coordinator waiting on run 1 with a fake clock, its store down
    from 10 seconds in for ``seconds``. The worker renews its lease every
    `RENEW_S` it can reach the store, and is done at ``done``."""

    def __init__(self, root: Path, seconds: float, done: float = 10**9) -> None:
        self.store = FakeDispatch()
        self.end, self.done = 10 + seconds, done
        self.cancel = threading.Event()
        self.claim: sd.Claim | None = None
        self.renewed = 0.0
        self.runner = sd.RemoteRunner(
            self.store,
            root,
            deadline_s=3600,
            clock=lambda: self.store.now,
            sleeper=self._sleep,
            log=lambda line: None,
        )
        poll = self.store.poll

        def down(run_id, after):
            if self._down():
                raise sd.DispatchError("down")
            return poll(run_id, after)

        self.store.poll = down

    def _down(self) -> bool:
        return 10 <= self.store.now < self.end

    def _sleep(self, seconds: float) -> None:
        store = self.store
        for _ in range(max(1, round(seconds))):
            store.now += 1
            if self._down():
                continue
            if self.claim is None:
                self.claim = store.claim("w1")
            row = store.rows[1]
            if row["state"] != sd.CLAIMED or row["lease_until"] < store.now:
                continue
            if store.now >= self.done:
                store.finish(self.claim, sd.run_to_json(ReviewRun(True, _report())), [])
            elif store.now - self.renewed >= sd.RENEW_S:
                self.renewed = store.now
                store.renew(self.claim, [])

    def run(self) -> ReviewRun:
        return self.runner(EVENT, self.cancel)


def test_an_outage_the_workers_lease_outlasts_does_not_lose_the_run(tmp_path):
    """#1523: the coordinator gave up after 30 seconds, while the worker,
    whose lease lasts 90, ran the review to its end for nobody."""
    assert _Outage(tmp_path, 60, done=80).run().ok


def test_a_failed_renewal_is_tried_again_before_the_lease_lapses(tmp_path, monkeypatch):
    """The store is down for 70 seconds, from 14 seconds after the last
    renewal. Waiting a whole `RENEW_S` after each failure let the lease
    lapse with the store back."""
    monkeypatch.setattr(sd, "LEDGER_CHECK_S", 0.001)
    sd_state["worker"] = tmp_path
    store, finished = FakeDispatch(), threading.Event()
    store.submit(EVENT, b"", _token())
    claim = store.claim("w1")
    assert claim is not None
    renewals: list[float] = []
    renew = store.renew

    def flaky(claim, chunks, lease_s=sd.LEASE_S, **kwargs):
        if 29 <= store.now < 99:
            raise sd.DispatchError("down")
        stop = renew(claim, chunks, lease_s, **kwargs)
        renewals.append(store.now)
        if store.now >= 99:
            finished.set()
        return stop

    store.renew = flaky

    def clock() -> float:
        store.now += 0.5
        return store.now

    sd.run_claimed(
        store,
        _writing_runner(block=lambda cancel: finished.wait(20)),
        tmp_path,
        claim,
        stop=threading.Event(),
        clock=clock,
        log=lambda line: None,
    )
    assert store.rows[1]["state"] == sd.DONE
    assert max(b - a for a, b in itertools.pairwise(renewals)) < sd.LEASE_S


def test_an_outage_longer_than_the_lease_ends_the_review(tmp_path):
    outage = _Outage(tmp_path, 10**6)
    assert outage.run().error == "the review run was lost: down"
    assert sd.LEASE_S <= outage.store.now - 10 <= sd.LEASE_S + 30


def test_an_outage_after_a_cancel_is_not_waited_out(tmp_path):
    outage = _Outage(tmp_path, 10**6)
    outage.cancel.set()
    outage.run()
    assert outage.store.now - 10 < sd.LEASE_S


def test_an_abandoned_run_without_a_cancel_reads_as_a_lost_worker(tmp_path):
    store = FakeDispatch()

    def sleeper(seconds):
        store.abandon_open()

    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, poll_s=1, sleeper=sleeper)
    assert runner(EVENT, threading.Event()) == ReviewRun(
        False, error=sd.WORKER_LOST, reason=service_status.WORKER_LOST
    )


def test_recover_abandons_what_an_earlier_process_left(tmp_path, store):
    store.submit(_event(1), b"", _token())
    store.submit(_event(2), b"", _token())
    third = store.submit(_event(3), b"", _token())
    live = store.claim("w1")
    dead = store.claim("w2", lease_s=-1)
    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60)
    assert runner.recover() == 3
    # A live worker is told to stop; a dead one's run is given up.
    assert store.renew(live, []) is True
    assert store.poll(live.run_id, 0).state == sd.CLAIMED
    assert store.poll(dead.run_id, 0).state == sd.ABANDONED
    assert store.poll(third, 0).state == sd.ABANDONED


def test_the_worker_exits_when_idle(store, tmp_path):
    ticks = iter(range(1000))
    assert (
        sd.serve_worker(
            store,
            _writing_runner(),
            tmp_path,
            worker="w1",
            idle_exit_s=3,
            clock=lambda: next(ticks),
            sleeper=lambda s: None,
            log=lambda line: None,
        )
        == 0
    )


def test_a_claim_error_is_logged_and_retried(tmp_path):
    store = FakeDispatch()
    store.fail = ["claim"]
    lines: list[str] = []
    ticks = iter(range(1000))
    sd.serve_worker(
        store,
        _writing_runner(),
        tmp_path,
        worker="w1",
        idle_exit_s=2,
        clock=lambda: next(ticks),
        sleeper=lambda s: None,
        log=lines.append,
    )
    assert any("could not claim" in line for line in lines)


def _claimed(store, root):
    store.submit(EVENT, b"r\n", _token())
    return store.claim("w1")


def test_a_lost_lease_stops_the_child_and_drops_the_result(tmp_path):
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    stopped = threading.Event()

    def block(cancel):
        store.rows[claim.run_id]["state"] = sd.ABANDONED
        cancel.wait(10)
        stopped.set()

    lines: list[str] = []
    sd.run_claimed(
        store,
        _writing_runner(block=block),
        tmp_path,
        claim,
        stop=threading.Event(),
        renew_s=0.01,
        log=lines.append,
    )
    assert stopped.is_set()
    assert store.rows[claim.run_id]["result"] is None
    assert any("no longer held" in line for line in lines)


def test_a_stopped_worker_reports_it_was_stopped(tmp_path):
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    stop = threading.Event()

    def block(cancel):
        stop.set()
        cancel.wait(10)

    sd.run_claimed(
        store,
        _writing_runner(block=block),
        tmp_path,
        claim,
        stop=stop,
        renew_s=0.01,
        log=lambda line: None,
    )
    assert store.rows[claim.run_id]["result"]["error"] == sd.WORKER_STOPPED


def test_a_failed_renewal_resends_the_same_bytes(tmp_path):
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)

    def block(cancel):
        store.fail = ["renew"]
        time.sleep(0.1)

    sd.run_claimed(
        store,
        _writing_runner(block=block),
        tmp_path,
        claim,
        stop=threading.Event(),
        renew_s=0.01,
        log=lambda line: None,
    )
    round_log_path(tmp_path / "c", EVENT).parent.mkdir(parents=True)
    round_log_path(tmp_path / "c", EVENT).write_bytes(b"r\n")
    mirror = sd.RunMirror(tmp_path / "c", EVENT)
    for _, _, chunk in store.chunks:
        mirror.apply(chunk)
    assert (run_dir(tmp_path / "c", EVENT) / "events.jsonl").read_bytes() == (
        b'{"phase": "start"}\n'
    )
    assert store.rows[claim.run_id]["state"] == sd.DONE


def test_finish_streams_a_large_file_in_slices(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "CHUNK_BYTES", 4)
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    store.fail = ["finish"]
    sd.run_claimed(
        store,
        _writing_runner(draft=b"0123456789"),
        tmp_path,
        claim,
        stop=threading.Event(),
        renew_s=5,
        sleeper=lambda s: None,
        log=lambda line: None,
    )
    round_log_path(tmp_path / "c", EVENT).parent.mkdir(parents=True)
    round_log_path(tmp_path / "c", EVENT).write_bytes(b"r\n")
    mirror = sd.RunMirror(tmp_path / "c", EVENT)
    for _, _, chunk in store.chunks:
        mirror.apply(chunk)
    assert (run_dir(tmp_path / "c", EVENT) / "draft.md").read_bytes() == b"0123456789"
    assert store.rows[claim.run_id]["state"] == sd.DONE
    drafts = [
        (op, offset)
        for op, sent in store.calls
        for name, offset in sent
        if name == "draft.md"
    ]
    # Slices before the last go out as renewals; the result comes last.
    assert [offset for _, offset in drafts] == [0, 4, 8]
    assert drafts[:2] == [("renew", 0), ("renew", 4)]
    assert store.calls[-1][0] == "finish"


def test_a_finish_after_the_run_was_given_up_is_dropped(tmp_path):
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    lines: list[str] = []

    def runner(event, cancel):
        store.rows[claim.run_id]["state"] = sd.ABANDONED
        return ReviewRun(False, error="x")

    sd.run_claimed(
        store, runner, tmp_path, claim, stop=threading.Event(), log=lines.append
    )
    assert any("dropped" in line for line in lines)


def test_a_finished_review_is_handed_in_after_its_lease_lapsed(tmp_path, monkeypatch):
    """What is left of its files goes ahead of the result as a renewal,
    which the lapsed lease refused, though the result itself was not."""
    monkeypatch.setattr(sd, "CHUNK_BYTES", 4)
    store = FakeDispatch()
    claim = _claimed(store, tmp_path)
    draft = tmp_path / "draft.md"
    draft.write_bytes(b"0123456789")
    slept: list[float] = []

    def sleeper(seconds):
        slept.append(seconds)
        store.now += seconds

    store.fail = ["renew"] * (sd.FINISH_ATTEMPTS - 1)
    store.now = 1.0
    sd._finish(
        store,
        claim,
        ReviewRun(True, _report()),
        [sd.FileTail(draft, "draft.md")],
        sleeper=sleeper,
        log=lambda line: None,
    )
    assert sd.LEASE_S <= sum(slept) < sd.LEASE_S + sd.RENEW_RETRY_S
    assert max(slept) == sd.RENEW_RETRY_S
    assert store.rows[claim.run_id]["lease_until"] is not None
    assert store.rows[claim.run_id]["state"] == sd.DONE
    assert b"".join(c.data for _, _, c in store.chunks) == b"0123456789"


def test_a_result_refused_on_the_last_try_still_ends_the_run(tmp_path, monkeypatch):
    """The refusal's own failed result gets a try of its own."""
    store = FakeDispatch()
    claim = _claimed(store, tmp_path)
    store.fail = ["finish"] * (sd.FINISH_ATTEMPTS - 1)
    finish, refusals = store.finish, [sd.DataRefused("22P05")]

    def refusing(claim, result, chunks):
        if not store.fail and refusals:
            raise refusals.pop()
        finish(claim, result, chunks)

    monkeypatch.setattr(store, "finish", refusing)
    sd._finish(
        store,
        claim,
        ReviewRun(True, _report()),
        [],
        sleeper=lambda s: None,
        log=lambda line: None,
    )
    assert store.rows[claim.run_id]["state"] == sd.DONE
    assert "22P05" in store.rows[claim.run_id]["result"]["error"]


def test_a_finish_that_never_lands_is_named(tmp_path):
    store = FakeDispatch()
    claim = _claimed(store, tmp_path)
    store.fail = ["finish"] * sd.FINISH_ATTEMPTS
    lines: list[str] = []
    sd.run_claimed(
        store,
        lambda event, cancel: ReviewRun(False, error="x"),
        tmp_path,
        claim,
        stop=threading.Event(),
        sleeper=lambda s: None,
        log=lines.append,
    )
    assert any("could not finish" in line for line in lines)


def test_a_runner_bug_is_a_failed_review(tmp_path):
    store = FakeDispatch()
    claim = _claimed(store, tmp_path)

    def runner(event, cancel):
        raise RuntimeError("boom")

    sd.run_claimed(store, runner, tmp_path, claim, stop=threading.Event())
    assert store.rows[claim.run_id]["result"]["error"] == "RuntimeError: boom"


# -- the store's own failures -----------------------------------------------------------


def test_the_store_needs_a_connection_string():
    with pytest.raises(sd.DispatchError, match="DATABASE_URL"):
        sd.PgDispatch("")


def test_a_connection_failure_is_a_dispatch_error_without_the_dsn():
    def connector(dsn):
        raise OSError(f"cannot reach {dsn}")

    store = sd.PgDispatch("postgresql://u:hunter2@db/x", connector=connector)
    with pytest.raises(sd.DispatchError) as caught:
        store.claim("w1")
    assert "hunter2" not in str(caught.value)
    assert str(caught.value) == "could not claim a review run: OSError"


def test_a_failed_migration_closes_the_connection():
    closed = []

    class Conn:
        def cursor(self):
            raise OSError("no cursor")

        def close(self):
            closed.append(True)

    store = sd.PgDispatch("postgresql://u@db/x", connector=lambda dsn: Conn())
    with pytest.raises(sd.DispatchError):
        store.claim("w1")
    assert closed == [True]


def test_worker_name_prefers_the_machine_id():
    assert sd.worker_name({"FLY_MACHINE_ID": "m1"}) == "m1"
    assert sd.worker_name({}).endswith(f"-{os.getpid()}")


def test_worker_main_refuses_without_a_database(capsys):
    assert sd.main([], {sd.COORDINATOR_URL_ENV: "http://coord:8081"}) == 2
    assert "DATABASE_URL" in capsys.readouterr().err


def test_worker_main_refuses_without_a_coordinator(capsys):
    assert sd.main([], {"DATABASE_URL": "postgresql://u@db/x"}) == 2
    assert sd.COORDINATOR_URL_ENV in capsys.readouterr().err


def test_worker_main_runs_until_idle(monkeypatch, tmp_path):
    seen = {}

    def serve(store, runner, state, *, worker, stop):
        seen.update(state=state, worker=worker)
        return 0

    monkeypatch.setattr(sd, "serve_worker", serve)
    monkeypatch.setattr(sd.signal, "signal", lambda *a: None)
    env = {
        "DATABASE_URL": "postgresql://u@db/x",
        sd.COORDINATOR_URL_ENV: "http://coord:8081",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "FLY_MACHINE_ID": "m9",
    }
    assert sd.main([], env) == 0
    assert seen == {"state": tmp_path, "worker": "m9"}


# -- the real store ---------------------------------------------------------------------


@needs_db
def test_two_workers_never_claim_the_same_run():
    store = PgTestDispatch()
    other = _pg()
    try:
        store.submit(_event(1), b"", _token())
        store.submit(_event(2), b"", _token())
        first, second = store.claim("w1"), other.claim("w2")
        assert {first.run_id, second.run_id} == {first.run_id, first.run_id + 1}
        assert store.claim("w1") is None
    finally:
        other.close()
        store.close()


@needs_db
def test_a_lapsed_lease_cannot_renew_and_can_be_abandoned():
    store = PgTestDispatch()
    try:
        run_id = store.submit(EVENT, b"log", _token())
        claim = store.claim("w1", lease_s=-1)
        assert claim.round_log == b"log"
        assert store.poll(run_id, 0).lapsed
        with pytest.raises(sd.LeaseLost):
            store.renew(claim, [])
        assert store.abandon(run_id)
        assert not store.abandon(run_id)
        with pytest.raises(sd.LeaseLost):
            store.finish(claim, {}, [])
        store.forget(run_id)
        with pytest.raises(sd.DispatchError, match="gone"):
            store.poll(run_id, 0)
    finally:
        store.close()


# -- the service's switch ---------------------------------------------------------------


def test_the_service_switch_needs_a_database_url():
    from atlas_reviewer.service import ServiceError, _dispatch

    assert _dispatch({}) == "local"
    assert (
        _dispatch({sd.DISPATCH_ENV: "postgres", "DATABASE_URL": "postgresql://u@db/x"})
        == "postgres"
    )
    with pytest.raises(ServiceError, match="DATABASE_URL"):
        _dispatch({sd.DISPATCH_ENV: "postgres"})
    with pytest.raises(ServiceError, match=sd.DISPATCH_ENV):
        _dispatch({sd.DISPATCH_ENV: "sqs"})


class _Store:
    def __init__(self, configured: bool, broken_reason: str = "") -> None:
        self.configured = configured
        self.broken_reason = broken_reason


class _Config:
    concurrency = 2

    def __init__(self, tmp_path: Path) -> None:
        self.state_dir = tmp_path


class _Secrets:
    def __init__(self) -> None:
        self.values: list[str] = []

    def register(self, *values: str) -> None:
        self.values.extend(values)


def _remote(service, tmp_path, env, log=print, store=None):
    return service._remote_runner(
        _Config(tmp_path),
        env,
        store or _Store(False),
        lambda: None,
        _Secrets(),
        60.0,
        log,
    )


def _no_token(env, event, retry=True):
    return "", ""


def test_remote_runner_serves_run_inputs_on_its_own_port(tmp_path, monkeypatch):
    from atlas_reviewer import service, service_jobinputs
    from atlas_reviewer.review_wide import InstallationLimits
    from atlas_reviewer.service_pool import MachinesApi

    started = []
    monkeypatch.setattr(sd.RemoteRunner, "recover", lambda self: 0)
    monkeypatch.setattr(
        service_jobinputs,
        "start_inputs_server",
        lambda registry, port: started.append((registry, port)),
    )
    env = {"DATABASE_URL": "postgresql://u@db/x", "ATLAS_REVIEW_CEILING_USD": "3"}
    lines: list[str] = []
    # An installation store and funding sources no longer refuse (D1232).
    runner = _remote(service, tmp_path, env, lines.append, _Store(True))
    assert isinstance(runner, sd.RemoteRunner)
    assert started and started[0][1] == 8081
    assert runner._registry is started[0][0]
    # The listener answers only while the run's lease is live (D1232).
    assert runner._registry._held == runner._store.held
    # A run carries the settings that are set on the service (#1473).
    monkeypatch.setattr("atlas_reviewer.service_run._read_token", _no_token)
    monkeypatch.setattr(
        service, "_installation_limits_source", lambda *_a: InstallationLimits
    )
    assert _remote(service, tmp_path, env)._resolver(EVENT, None).settings == {
        "ATLAS_REVIEW_CEILING_USD": "3"
    }
    assert "run inputs served on port 8081" in lines[0]
    assert "worker pool scaler is off" in lines[1]
    assert runner._wake is None
    pooled = {**env, "ATLAS_WORKER_APP": "w", "ATLAS_WORKER_FLY_TOKEN": "t"}
    monkeypatch.setattr(MachinesApi, "machines", lambda self: [("m0", "stopped")])
    sized = threading.Event()
    lines.clear()

    def log(line: str) -> None:
        lines.append(line)
        if "ATLAS_REVIEW_CONCURRENCY is 2" in line and "has 1 Machine" in line:
            sized.set()

    runner = _remote(service, tmp_path, pooled, log)
    assert sized.wait(5), lines
    assert runner._wake is not None and runner._wake.__self__.__class__.__name__ == (
        "PoolScaler"
    )
    with pytest.raises(service.ServiceError, match="ATLAS_WORKER_FLY_TOKEN"):
        _remote(service, tmp_path, {**env, "ATLAS_WORKER_APP": "w"})
    with pytest.raises(service.ServiceError, match="8080"):
        _remote(service, tmp_path, {**env, "ATLAS_JOB_INPUTS_PORT": "8080"})

    def refuse(registry, port):
        raise OSError("in use")

    monkeypatch.setattr(service_jobinputs, "start_inputs_server", refuse)
    with pytest.raises(service.ServiceError, match="run-inputs listener"):
        _remote(service, tmp_path, env)


@pytest.mark.parametrize(
    ("recover", "logged"),
    [
        (lambda self: 2, "abandoned 2 review run(s)"),
        (lambda self: 0, None),
        (
            lambda self: (_ for _ in ()).throw(sd.DispatchError("down")),
            "could not abandon",
        ),
    ],
)
def test_remote_runner_abandons_earlier_runs_at_boot(
    tmp_path, monkeypatch, recover, logged
):
    from atlas_reviewer import service, service_jobinputs

    monkeypatch.setattr(sd.RemoteRunner, "recover", recover)
    monkeypatch.setattr(service_jobinputs, "start_inputs_server", lambda r, p: None)
    lines: list[str] = []
    runner = _remote(
        service, tmp_path, {"DATABASE_URL": "postgresql://u@db/x"}, lines.append
    )
    assert isinstance(runner, sd.RemoteRunner)
    # After the inputs port and the scaler-off line.
    rest = lines[2:]
    assert (rest[0] if rest else None) is None if logged is None else logged in rest[0]


def test_the_default_runner_follows_the_switch(tmp_path, monkeypatch):
    from atlas_reviewer import service

    made = []
    monkeypatch.setattr(
        service, "_remote_runner", lambda *a: made.append("remote") or "remote"
    )

    class Config(_Config):
        dispatch = "postgres"
        deadline_s = 60.0
        mode = "agentic"

    assert (
        service._default_runner(
            Config(tmp_path), {}, _Store(False), lambda: None, None, print
        )
        == "remote"
    )
    Config.dispatch = "local"
    Config.provider = "fake"
    Config.allow_live_inference = False
    runner = service._default_runner(
        Config(tmp_path), {}, _Store(False), lambda: None, None, print
    )
    assert callable(runner)
    assert made == ["remote"]


def _refusing(state: str, times: int) -> tuple[sd.PgDispatch, list[str]]:
    """A store whose server refuses the first ``times`` results with
    ``state``, and the results it was sent."""
    sent: list[str] = []

    class _Cursor(_ScriptedCursor):
        def execute(self, query, params=()):
            super().execute(query, params)
            if "SET state = %s, result" in " ".join(query.split()):
                sent.append(params[1])
                if len(sent) <= times:
                    raise _ServerError({"S": "ERROR", "C": state, "M": "secret text"})
                self._one = (1,)

    conn = _ScriptedConn([])
    conn.cursor = lambda: _Cursor(conn)
    return sd.PgDispatch("postgresql://u@db/x", connector=lambda dsn: conn), sent


class _ServerError(Exception):
    """pg8000's shape: the error's fields as the one argument."""


@pytest.mark.parametrize("times", [1, 2])
def test_a_result_refused_as_data_is_not_sent_again(times):
    """#1520: it was retried like an outage until the lease lapsed, and the
    review ended as `the review worker stopped answering`."""
    store, sent = _refusing("22P05", times)
    lines: list[str] = []
    slept: list[float] = []
    sd._finish(
        store,
        sd.Claim(1, "lease", EVENT, b""),
        ReviewRun(True, _report()),
        [],
        sleeper=slept.append,
        log=lines.append,
    )
    assert slept == []
    assert len(sent) == 2
    failed = sd.run_from_json(json.loads(sent[1]))
    assert not failed.ok
    assert "SQLSTATE 22P05" in failed.error
    assert not any("secret text" in text for text in [*lines, failed.error])
    assert any("could not finish run 1" in line for line in lines) is (times == 2)


def test_a_server_error_that_is_not_the_data_is_retried():
    store, sent = _refusing("57P01", 1)
    slept: list[float] = []
    sd._finish(
        store,
        sd.Claim(1, "lease", EVENT, b""),
        ReviewRun(True, _report()),
        [],
        sleeper=slept.append,
        log=lambda line: None,
    )
    assert slept == [2.0]
    assert len(sent) == 2 and json.loads(sent[1])["ok"] is True


# -- the SQL, against a scripted connection ---------------------------------------------


class _ScriptedCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = 0

    def execute(self, query, params=()):
        sql = " ".join(query.split())
        self.conn.queries.append((sql, params))
        if sql.startswith(("SELECT pg_advisory", "CREATE", "INSERT INTO atlas_schema")):
            return
        if sql.startswith("SELECT coalesce"):
            self._one = (99,)
            return
        reply = self.conn.replies.pop(0) if self.conn.replies else None
        self.rowcount = 1 if reply else 0
        self._one = reply[0] if isinstance(reply, list) and reply else reply
        self._all = reply if isinstance(reply, list) else []

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._all


class _ScriptedConn:
    def __init__(self, replies):
        self.replies = list(replies)
        self.queries: list = []

    def cursor(self):
        return _ScriptedCursor(self)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def _scripted(*replies):
    conn = _ScriptedConn(replies)
    return sd.PgDispatch("postgresql://u@db/x", connector=lambda dsn: conn), conn


EVENT_JSON = sd.event_to_json(EVENT)


def test_sql_submit_purges_old_rows_and_returns_the_id():
    store, conn = _scripted(None, (41,))
    assert store.submit(EVENT, b"log", "tok") == 41
    assert "DELETE FROM atlas_runs" in conn.queries[-2][0]
    assert conn.queries[-1][1][0] == "tok"
    assert conn.queries[-1][1][2] == b"log"


def test_sql_poll_reads_state_and_chunks():
    store, _ = _scripted(
        ("claimed", True, None), [(5, "draft.md", 0, memoryview(b"d"))]
    )
    state = store.poll(1, 4)
    assert state == sd.RunState(
        "claimed", True, None, ((5, sd.Chunk("draft.md", 0, b"d")),)
    )
    store, _ = _scripted(None)
    with pytest.raises(sd.DispatchError, match="gone"):
        store.poll(1, 0)


def test_sql_claim_renew_finish():
    store, conn = _scripted(
        None,
        (7, "lease", EVENT_JSON, b"r", "tok", b"lens"),
        (True,),
        None,  # the chunk's insert
        None,  # a lapsed renewal
        None,  # a finish the coordinator gave up
        (7,),
    )
    assert store.claim("w1") is None
    claim = store.claim("w1")
    assert claim == sd.Claim(7, "lease", EVENT, b"r", "tok", b"lens")
    assert store.renew(claim, [sd.Chunk("draft.md", 0, b"x")]) is True
    assert conn.queries[-1][1] == (7, "draft.md", 0, b"x")
    with pytest.raises(sd.LeaseLost):
        store.renew(claim, [])
    with pytest.raises(sd.LeaseLost):
        store.finish(claim, {}, [])
    store.finish(claim, {"ok": False}, [])
    assert json.loads(conn.queries[-1][1][1]) == {"ok": False}


def test_sql_cancel_abandon_forget():
    store, conn = _scripted(
        None, [], [(sd.ABANDONED,)], [(sd.CLAIMED,)], (1,), None, [(1,), (2,)], None
    )
    store.cancel(3)
    # No such run, one no worker had claimed, and one a worker holds.
    assert store.cancel_token("tok") is True
    assert conn.queries[-1][1][-1] == "tok"
    assert store.cancel_token("tok") is True
    assert store.cancel_token("tok") is False
    assert store.abandon(3) is True
    assert store.abandon(3) is False
    assert store.abandon_open() == 1
    store.forget(3)
    assert conn.queries[-1][0].startswith("DELETE FROM atlas_runs WHERE id")
    store.close()
    store.close()


def test_a_failing_read_of_a_file_is_skipped(tmp_path, monkeypatch):
    path = tmp_path / "f"
    path.write_bytes(b"x")
    tail = sd.FileTail(path, "f")
    real_open = open

    def broken(*args, **kwargs):
        if args and str(args[0]) == str(path):
            raise OSError("gone")
        return real_open(*args, **kwargs)

    monkeypatch.setattr("builtins.open", broken)
    assert tail.take() is None


def test_an_unreadable_round_log_fails_the_review(tmp_path):
    round_log_path(tmp_path, EVENT).mkdir(parents=True)
    run = sd.RemoteRunner(FakeDispatch(), tmp_path, deadline_s=60)(
        EVENT, threading.Event()
    )
    assert run.error == "could not read the round log: IsADirectoryError"


def test_a_full_page_of_chunks_is_read_on_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(sd, "POLL_CHUNKS", 1)
    store = FakeDispatch()
    sleeps = []

    def sleeper(seconds):
        sleeps.append(seconds)
        claim = store.claim("w1")
        store.finish(
            claim,
            sd.run_to_json(ReviewRun(True, _report())),
            [sd.Chunk("draft.md", 0, b"a"), sd.Chunk("draft.md", 1, b"b")],
        )

    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, poll_s=1, sleeper=sleeper)
    assert runner(EVENT, threading.Event()).ok
    assert (run_dir(tmp_path, EVENT) / "draft.md").read_bytes() == b"ab"
    assert sleeps == [1]


def test_a_race_on_abandon_keeps_waiting(tmp_path):
    store = FakeDispatch()
    calls = []
    real = store.abandon

    def abandon(run_id):
        calls.append(run_id)
        if len(calls) == 1:
            claim = store.claim("w1")
            store.finish(claim, sd.run_to_json(ReviewRun(False, error="x")), [])
            return False
        return real(run_id)

    store.abandon = abandon
    runner = sd.RemoteRunner(
        store, tmp_path, deadline_s=60, claim_wait_s=0, poll_s=0, sleeper=lambda s: None
    )
    assert runner(EVENT, threading.Event()) == ReviewRun(False, error="x")


def test_a_lapse_raced_by_the_finish_keeps_the_result(tmp_path):
    store = FakeDispatch()

    def sleeper(seconds):
        store.claim("w1", lease_s=0)
        store.now += 1

    real = store.abandon

    def abandon(run_id):
        claim = sd.Claim(1, "lease-1", EVENT, b"")
        store.finish(claim, sd.run_to_json(ReviewRun(False, error="late")), [])
        return real(run_id)

    store.abandon = abandon
    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, poll_s=1, sleeper=sleeper)
    assert runner(EVENT, threading.Event()) == ReviewRun(False, error="late")


def test_the_signal_handler_stops_the_worker(monkeypatch, tmp_path):
    handlers = {}
    monkeypatch.setattr(
        sd.signal, "signal", lambda sig, fn: handlers.setdefault(sig, fn)
    )

    def serve(store, runner, state, *, worker, stop):
        handlers[sd.signal.SIGTERM](sd.signal.SIGTERM, None)
        return 0 if stop.is_set() else 1

    monkeypatch.setattr(sd, "serve_worker", serve)
    env = {
        "DATABASE_URL": "postgresql://u@db/x",
        sd.COORDINATOR_URL_ENV: "http://coord:8081",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
    }
    assert sd.main([], env) == 0


def test_the_image_entrypoint_runs_the_worker():
    text = (Path(__file__).parents[1] / "docker-entrypoint.sh").read_text(
        encoding="utf-8"
    )
    assert 'if [ "${1:-}" = "worker" ]; then' in text
    assert "exec python -m atlas_reviewer.service_dispatch" in text


@needs_db
def test_the_purge_drops_a_claimed_run_nothing_renewed_for_a_day():
    store = PgTestDispatch()
    try:
        stale = store.submit(_event(1), b"", _token())
        store.claim("w1")
        live = store.submit(_event(2), b"", _token())
        store.claim("w2")
        with store._session("age a row") as cur:
            cur.execute(
                "UPDATE atlas_runs SET updated_at = now() - interval '2 days'"
                " WHERE id = %s",
                (stale,),
            )
        store.submit(_event(3), b"", _token())
        with pytest.raises(sd.DispatchError, match="gone"):
            store.poll(stale, 0)
        assert store.poll(live, 0).state == sd.CLAIMED
    finally:
        store.close()


# -- round 2 (CodeRabbit on #1230) ------------------------------------------------------


def test_a_second_run_of_a_held_head_waits_for_the_first(store):
    store.submit(EVENT, b"", _token())
    second = store.submit(EVENT, b"", _token())
    other = store.submit(_event(9), b"", _token())
    first = store.claim("w1")
    # The restart case: the first run is cancelled but still held.
    store.cancel(first.run_id)
    assert store.claim("w2").run_id == other
    assert store.claim("w2") is None
    store.finish(first, {"ok": False}, [])
    assert store.claim("w2").run_id == second


def test_recovery_runs_once_when_two_threads_ask_for_it(tmp_path):
    """Round-3 review of #1230: a thread queued on the recovery lock
    must not abandon the run the first thread submitted after it."""
    store = FakeDispatch()
    entered = threading.Event()
    release = threading.Event()
    calls: list[int] = []
    real = store.abandon_open

    def abandon_open():
        calls.append(1)
        entered.set()
        release.wait(5)
        return real()

    store.abandon_open = abandon_open
    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60)
    first = threading.Thread(target=runner.recover)
    first.start()
    assert entered.wait(5)
    second = threading.Thread(target=runner.recover)
    second.start()
    time.sleep(0.05)
    release.set()
    first.join(5)
    second.join(5)
    assert calls == [1]
    assert runner.recover() == 0
    assert calls == [1]


def test_the_last_poll_falls_at_the_deadline(tmp_path):
    store = FakeDispatch()
    now = [0.0]
    sleeps: list[float] = []
    polls: list[float] = []
    real = store.poll

    def poll(run_id, after):
        polls.append(now[0])
        return real(run_id, after)

    def sleeper(seconds):
        sleeps.append(seconds)
        now[0] += seconds
        store.claim("w1")  # claimed and never finished

    store.poll = poll
    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=9,
        claim_wait_s=1,  # 10 s in all; claimed at the first sleep
        poll_s=8,
        clock=lambda: now[0],
        sleeper=sleeper,
    )
    runner.recover()
    run = runner(EVENT, threading.Event())
    assert run.error == "review deadline"
    assert sleeps == [8, 2]
    assert polls == [0.0, 8.0, 10.0]


def test_submits_wait_for_the_boot_recovery_to_succeed(tmp_path):
    store = FakeDispatch()
    store.submit(EVENT, b"", "left-by-the-last-process")
    calls = []
    real = store.abandon_open

    def abandon_open():
        calls.append(1)
        if len(calls) == 1:
            raise sd.DispatchError("could not abandon open review runs")
        return real()

    store.abandon_open = abandon_open
    runner = sd.RemoteRunner(
        store, tmp_path, deadline_s=60, poll_s=0, sleeper=lambda s: None
    )
    run = runner(EVENT, threading.Event())
    assert run.error.startswith("could not dispatch the review")
    assert store.rows[1]["state"] == sd.QUEUED  # nothing was submitted
    assert len(store.rows) == 1

    def sleeper(seconds):
        claim = store.claim("w1")
        if claim is not None:
            store.finish(claim, sd.run_to_json(ReviewRun(False, error="x")), [])

    runner._sleep = sleeper
    assert runner(EVENT, threading.Event()).error == "x"
    assert store.rows[1]["state"] == sd.ABANDONED
    assert len(calls) == 2


@pytest.mark.parametrize("claimed", [False, True])
def test_a_submit_whose_reply_was_lost_is_cancelled_by_its_token(tmp_path, claimed):
    store = FakeDispatch()
    real = store.submit

    def submit(event, round_log, token, lens_ledger):
        real(event, round_log, token)
        if claimed:
            assert store.claim("w0") is not None
        raise sd.DispatchError("could not submit a review run")

    store.submit = submit
    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60)
    run = runner(EVENT, threading.Event())
    assert run.error.startswith("could not dispatch")
    assert store.rows[1]["cancel"]
    assert store.claim("w1") is None
    # "No review ran" is said only when none can have.
    assert run.reason == (
        service_status.INTERNAL_ERROR if claimed else service_status.NO_WORKER
    )


def test_a_lost_token_cancel_is_logged(tmp_path):
    store = FakeDispatch()
    store.fail = ["submit", "cancel_token"]
    lines: list[str] = []
    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, log=lines.append)
    run = runner(EVENT, threading.Event())
    assert "the cancel of a review run did not land" in lines[0]
    assert run.reason == service_status.INTERNAL_ERROR


def test_a_mirror_that_cannot_write_stops_the_worker(tmp_path, monkeypatch):
    store = FakeDispatch()

    def apply(self, chunk):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(sd.RunMirror, "apply", apply)

    def sleeper(seconds):
        claim = store.claim("w1")
        if claim is not None:
            store.renew(claim, [sd.Chunk("draft.md", 0, b"x")])

    runner = sd.RemoteRunner(store, tmp_path, deadline_s=60, poll_s=1, sleeper=sleeper)
    run = runner(EVENT, threading.Event())
    assert run.error == "could not write the review's files: OSError"
    assert store.rows[1]["cancel"]


def test_a_failed_drop_still_returns_the_review(tmp_path):
    store = FakeDispatch()
    lines: list[str] = []

    def forget(run_id):
        raise sd.DispatchError("could not drop a review run")

    store.forget = forget

    def sleeper(seconds):
        claim = store.claim("w1")
        if claim is not None:
            store.finish(claim, sd.run_to_json(ReviewRun(True, _report())), [])

    runner = sd.RemoteRunner(
        store, tmp_path, deadline_s=60, poll_s=1, sleeper=sleeper, log=lines.append
    )
    assert runner(EVENT, threading.Event()) == ReviewRun(True, _report())
    assert "review run 1 not dropped" in lines[0]


def test_retries_stop_at_the_deadline_and_never_sleep_after_the_last(tmp_path):
    store = FakeDispatch()
    store.fail = ["poll"] * 5
    now = [0.0]
    sleeps: list[float] = []

    def sleeper(seconds):
        sleeps.append(seconds)
        now[0] += seconds

    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=10,
        claim_wait_s=0,
        poll_s=8,
        clock=lambda: now[0],
        sleeper=sleeper,
    )
    runner(EVENT, threading.Event())
    assert sleeps == [8, 2]
    # The wait that reached the deadline ends the retries: no third poll.
    assert store.fail == ["poll"] * 3
    store.fail = ["poll"] * 5
    sleeps.clear()
    now[0] = 0.0
    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=10**6,
        poll_s=1,
        outage_s=0,
        clock=lambda: now[0],
        sleeper=sleeper,
    )
    runner(EVENT, threading.Event())
    assert sleeps == [1, 2, 4, 8]


def test_failed_claims_are_not_idle_and_end_the_worker_with_a_failure(tmp_path):
    store = FakeDispatch()
    store.fail = ["claim"] * 100
    ticks = iter(range(0, 10_000, 10))
    lines: list[str] = []
    code = sd.serve_worker(
        store,
        _writing_runner(),
        tmp_path,
        worker="w1",
        idle_exit_s=5,
        fail_exit_s=100,
        clock=lambda: next(ticks),
        sleeper=lambda s: None,
        log=lines.append,
    )
    assert code == 1
    assert lines[-1].endswith("unreachable, exiting")


def test_idle_counts_again_from_the_first_answered_claim(tmp_path):
    store = FakeDispatch()
    store.fail = ["claim"] * 3
    ticks = iter(range(0, 10_000, 10))
    lines: list[str] = []
    code = sd.serve_worker(
        store,
        _writing_runner(),
        tmp_path,
        worker="w1",
        idle_exit_s=25,
        fail_exit_s=1000,
        clock=lambda: next(ticks),
        sleeper=lambda s: None,
        log=lines.append,
    )
    assert code == 0
    assert lines[-1] == "atlas-reviewer worker: idle, exiting"
    assert sum("could not claim" in line for line in lines) == 3


def test_a_run_that_cannot_be_set_up_fails_and_the_worker_goes_on(tmp_path):
    store = FakeDispatch()
    # A file where the round-log directory must go.
    (tmp_path / "rounds").write_bytes(b"")
    claim = _claimed(store, tmp_path)
    ran: list[bool] = []
    sd.run_claimed(
        store,
        lambda event, cancel: ran.append(True) or ReviewRun(True, _report()),
        tmp_path,
        claim,
        stop=threading.Event(),
        log=lambda line: None,
    )
    assert not ran
    assert store.rows[claim.run_id]["result"]["error"].startswith(
        "the worker could not set up the run"
    )


def test_a_new_sprite_record_is_sent_before_the_renewal_is_due(tmp_path):
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    seen = threading.Event()

    def block(cancel):
        for _ in range(200):
            if any(
                name == f"state/{RUNNER_LEDGER}"
                for op, sent in store.calls
                if op == "renew"
                for name, _ in sent
            ):
                seen.set()
                return
            time.sleep(0.01)

    sd.run_claimed(
        store,
        _writing_runner(block=block),
        tmp_path,
        claim,
        stop=threading.Event(),
        renew_s=3600,
        log=lambda line: None,
    )
    assert seen.is_set()


def test_a_failed_renewal_holds_back_the_next_early_send(tmp_path, monkeypatch):
    """Round-3 review of #1230: during a store outage a pending Sprite
    record must not retry the renewal (and reconnect) every second."""
    monkeypatch.setattr(sd, "LEDGER_CHECK_S", 0.01)
    monkeypatch.setattr(sd, "RENEW_RETRY_S", 3600.0)
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    attempts: list[int] = []

    def renew(claim, chunks, lease_s):
        attempts.append(1)
        raise sd.DispatchError("could not renew")

    monkeypatch.setattr(store, "renew", renew)
    sd.run_claimed(
        store,
        _writing_runner(block=lambda cancel: time.sleep(0.3)),
        tmp_path,
        claim,
        stop=threading.Event(),
        renew_s=3600,
        log=lambda line: None,
    )
    assert len(attempts) == 1


def test_a_file_that_cannot_be_read_does_not_hold_the_result(tmp_path, monkeypatch):
    store = FakeDispatch()
    claim = _claimed(store, tmp_path)
    lines: list[str] = []

    def runner(event, cancel):
        (run_dir(tmp_path, event) / "draft.md").write_bytes(b"x")
        monkeypatch.setattr(sd.FileTail, "take", lambda self, limit=None: None)
        return ReviewRun(True, _report())

    sd.run_claimed(
        store, runner, tmp_path, claim, stop=threading.Event(), log=lines.append
    )
    assert store.rows[claim.run_id]["state"] == sd.DONE
    assert "finishes without the rest of draft.md" in lines[-1]


# -- the run inputs (D1232) ------------------------------------------------------------


def test_the_runner_wakes_the_pool_while_its_run_waits(tmp_path):
    store = FakeDispatch()
    wakes: list[int] = []
    polls = [0]

    def sleeper(seconds):
        polls[0] += 1
        if polls[0] == 3:
            claim = store.claim("w1")
            store.finish(claim, sd.run_to_json(ReviewRun(True)), [])

    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=60,
        poll_s=0,
        sleeper=sleeper,
        wake=lambda: wakes.append(polls[0]),
    )
    runner.recover()
    assert runner(EVENT, threading.Event()).ok
    # Once at submit, then on each poll that found the run still queued.
    assert wakes == [0, 0, 1, 2]


def test_a_run_whose_inputs_fail_is_never_submitted(tmp_path):
    from atlas_reviewer.service_jobinputs import JobRegistry

    store = FakeDispatch()
    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=60,
        resolver=lambda event, funding: "the tenant path refused: down",
        registry=JobRegistry(),
    )
    runner.recover()
    assert runner(EVENT, threading.Event()) == ReviewRun(
        False,
        error="the tenant path refused: down",
        reason=service_status.TENANT_REFUSED,
    )
    assert store.rows == {}
    with pytest.raises(ValueError, match="go together"):
        sd.RemoteRunner(store, tmp_path, deadline_s=60, registry=JobRegistry())


def test_a_claimed_run_can_read_its_inputs_until_the_wait_ends(tmp_path):
    from atlas_reviewer.funding import active_choice
    from atlas_reviewer.service_jobinputs import JobInputs, JobRegistry

    store = FakeDispatch()
    registry = JobRegistry()
    seen = {}

    def resolver(event, funding):
        seen["funding"] = funding
        return JobInputs("ghs_tok")

    def sleeper(seconds):
        claim = store.claim("w1")
        if claim is not None:
            seen["answer"] = registry.answer(claim.token)
            store.finish(claim, sd.run_to_json(ReviewRun(False, error="x")), [])

    runner = sd.RemoteRunner(
        store,
        tmp_path,
        deadline_s=60,
        poll_s=0,
        sleeper=sleeper,
        resolver=resolver,
        registry=registry,
        token_source=lambda event: f"ghs_fresh_{event.pr_number}",
    )
    runner.recover()
    pinned = active_choice.set("the claim-time choice")  # type: ignore[arg-type]
    try:
        assert runner(EVENT, threading.Event()).error == "x"
    finally:
        active_choice.reset(pinned)
    # The read token is minted again at the worker's ask, for this event.
    assert seen == {
        "funding": "the claim-time choice",
        "answer": JobInputs(f"ghs_fresh_{EVENT.pr_number}", token_is_new=True),
    }
    assert registry._runs == {}


def test_the_worker_runs_on_the_inputs_the_coordinator_sent(tmp_path, monkeypatch):
    from atlas_reviewer.funding import active_choice
    from atlas_reviewer.service_jobinputs import JobInputs, JobInputsError

    made = {}

    def make_runner(config, env, **kwargs):
        made.update(kwargs)

        def run(event, cancel):
            token, _ = kwargs["read_token"](env, event)
            return ReviewRun(
                False,
                error=f"{token}|{kwargs['tenant_source']()}|{active_choice.get()}",
            )

        return run

    monkeypatch.setattr(sd, "make_runner", make_runner)
    asked = []

    def fetch(url, token):
        asked.append((url, token))
        if len(asked) == 1:
            raise JobInputsError("could not reach the coordinator: down")
        return JobInputs("ghs_tok", None, "pinned")  # type: ignore[arg-type]

    sleeps = []
    runner = sd.worker_runner(
        None, {}, "http://coord:8081", deadline_s=60, fetch=fetch, sleeper=sleeps.append
    )
    sd.current_token.set("t" * 32)
    assert runner(EVENT, threading.Event()).error == "ghs_tok|None|pinned"
    assert asked == [("http://coord:8081", "t" * 32)] * 2
    assert sleeps == [2.0]
    assert active_choice.get() is None
    assert made["limits_source"]() == JobInputs().installation


def test_a_worker_without_its_run_inputs_fails_the_review(monkeypatch):
    from atlas_reviewer.service_jobinputs import JobInputsError

    def fetch(url, token):
        raise JobInputsError("the coordinator refused the run's inputs (HTTP 404)")

    sleeps = []
    runner = sd.worker_runner(
        None, {}, "http://c", deadline_s=60, fetch=fetch, sleeper=sleeps.append
    )
    sd.current_token.set("t" * 32)
    run = runner(EVENT, threading.Event())
    assert run.error == (
        "the worker has no run inputs: the coordinator refused the run's inputs"
        " (HTTP 404)"
    )
    assert sleeps == [2.0, 4.0]
    sd.current_token.set("")
    assert runner(EVENT, threading.Event()).error == (
        "the worker has no run inputs: the run has no token"
    )


def test_a_cancelled_run_stops_asking_and_never_starts_the_child(monkeypatch):
    from atlas_reviewer.service_jobinputs import JobInputs, JobInputsError

    started = []
    monkeypatch.setattr(
        sd, "make_runner", lambda config, env, **kw: started.append(1) or None
    )
    cancel = threading.Event()
    asked = []

    def fetch(url, token):
        asked.append(token)
        cancel.set()  # the lease is lost while the first ask is out
        raise JobInputsError("could not reach the coordinator: down")

    # No sleeper: the wait between attempts is the cancel event's own.
    runner = sd.worker_runner(None, {}, "http://c", deadline_s=60, fetch=fetch)
    sd.current_token.set("t" * 32)
    assert runner(EVENT, cancel).error == "cancelled before the review started"
    assert asked == ["t" * 32] and not started

    def fetched(url, token):
        asked.append(token)
        cancel.set()
        return JobInputs("ghs_tok")

    asked.clear()
    cancel.clear()
    runner = sd.worker_runner(None, {}, "http://c", deadline_s=60, fetch=fetched)
    assert runner(EVENT, cancel).error == "cancelled before the review started"
    assert len(asked) == 1 and not started
    # Already cancelled: no ask at all.
    asked.clear()
    assert runner(EVENT, cancel).error == "cancelled before the review started"
    assert asked == []


def test_an_operator_run_carries_the_coordinators_default_key(monkeypatch):
    from atlas_reviewer.service_jobinputs import JobInputs

    envs = []

    def make_runner(config, env, **kwargs):
        envs.append(dict(env))
        return lambda event, cancel: ReviewRun(False, error="x")

    monkeypatch.setattr(sd, "make_runner", make_runner)
    sd.current_token.set("t" * 32)
    worker_env = {"ATLAS_SPRITES2_TOKEN": "s2"}
    for sent, key in (
        (JobInputs("ghs", operator_key="op-key"), "op-key"),
        (JobInputs("ghs"), None),
    ):
        runner = sd.worker_runner(
            None,
            worker_env,
            "http://c",
            deadline_s=60,
            fetch=lambda u, t, sent=sent: sent,
        )
        runner(EVENT, threading.Event())
        assert envs[-1].get("ATLAS_OPENROUTER_API_KEY") == key
        assert envs[-1]["ATLAS_SPRITES2_TOKEN"] == "s2"
    assert "ATLAS_OPENROUTER_API_KEY" not in worker_env


def _worker_child_env(service_env, worker_env, monkeypatch, tmp_path):
    """The environment a worker's review child starts with: the service's
    resolver, the JSON the listener sends, the worker's own runner, and a
    process that is only recorded. Also returns what was sent."""
    from atlas_reviewer import service_jobinputs as ji
    from atlas_reviewer import service_run as sr
    from atlas_reviewer.service_run import RunConfig

    resolve = ji.make_resolver(
        service_env,
        read_token=lambda env, event: ("ghs_run", ""),
        settings=sr.sent_settings(service_env),
    )
    sent = json.dumps(ji.inputs_to_json(resolve(EVENT, None)))
    started = {}

    def run_process(argv, env, *_args, **_kw):
        started.update(env)
        return 1

    monkeypatch.setattr(sr, "run_process", run_process)
    runner = sd.worker_runner(
        RunConfig("openrouter", False, tmp_path, "agentic"),
        worker_env,
        "http://c",
        deadline_s=60,
        fetch=lambda _url, _token: ji.inputs_from_json(json.loads(sent)),
    )
    sd.current_token.set("t" * 32)
    runner(EVENT, threading.Event())
    return started, sent


def test_every_setting_on_the_service_reaches_a_workers_child(monkeypatch, tmp_path):
    """Issue #1473: only the credentials and limits were sent, so a worker's
    review ran on the default ceiling, model and lookups whatever the
    service was set to."""
    from atlas_reviewer.service_run import _CHILD_ALLOWED, CHILD_SETTINGS

    service = {name: f"service-{name}" for name in _CHILD_ALLOWED}
    worker = {name: f"worker-{name}" for name in _CHILD_ALLOWED}
    for own in ({}, worker):
        child, _sent = _worker_child_env(service, own, monkeypatch, tmp_path)
        assert {name: child.get(name) for name in CHILD_SETTINGS} == {
            name: service[name] for name in CHILD_SETTINGS
        }
    # The worker keeps what describes its Machine, and its own credentials.
    for name in ("PATH", "HOME", "FLY_APP_NAME", "ATLAS_SPRITES_TOKEN"):
        assert child[name] == worker[name]
    # Off is a value too, and a name set only on the worker still counts.
    child, _sent = _worker_child_env(
        {"ATLAS_SWEEP_LENSES": "", "ATLAS_DEPENDENCY_ADVISORIES": "0"},
        {"ATLAS_SWEEP_LENSES": "x", "ATLAS_MAX_TURNS": "9"},
        monkeypatch,
        tmp_path,
    )
    assert child["ATLAS_SWEEP_LENSES"] == ""
    assert child["ATLAS_DEPENDENCY_ADVISORIES"] == "0"
    assert child["ATLAS_MAX_TURNS"] == "9"


def test_the_settings_sent_to_a_worker_hold_no_credential(monkeypatch, tmp_path):
    from atlas_reviewer.service_run import (
        _CHILD_ALLOWED,
        CHILD_WITHHELD,
        sent_settings,
    )

    service = {name: f"service-{name}" for name in (*_CHILD_ALLOWED, *CHILD_WITHHELD)}
    service["ATLAS_OTEL_ENDPOINT"] = "https://collector.example/v1?api_key=k-secret"
    _child, sent = _worker_child_env(service, {}, monkeypatch, tmp_path)
    for name in (
        "ATLAS_SPRITES_TOKEN",
        "ATLAS_SPRITES2_TOKEN",
        "ATLAS_OTEL_HEADERS",
        "ATLAS_TENANT_MODEL_KEY",
        "ATLAS_GITHUB_INSTALLATION_TOKEN",
        "ATLAS_GITHUB_APP_PRIVATE_KEY",
        "ATLAS_INSTALLATION_STORE_KEY",
        "ATLAS_WORKER_FLY_TOKEN",
    ):
        assert service[name] not in sent
    assert "k-secret" not in sent
    assert "ATLAS_OPENROUTER_API_KEY" not in sent_settings(service)
    # A path is the Machine's own: the worker may hold the file, or not.
    assert "ATLAS_TOOLCHAIN_ARCHIVE" not in sent_settings(service)


@pytest.mark.parametrize("url", ["https://h/v1?k=s", "https://u:s@h/v1", "https://s@h"])
def test_a_trace_endpoint_that_can_hold_a_key_is_not_sent(url):
    from atlas_reviewer.service_run import sent_settings

    assert sent_settings({"ATLAS_OTEL_ENDPOINT": url}) == {}
    plain = {"ATLAS_OTEL_ENDPOINT": "https://h/v1"}
    assert sent_settings(plain) == plain


def test_a_worker_takes_only_settings_from_the_service(monkeypatch):
    """The answer names no path, loader or credential of the worker's."""
    from atlas_reviewer.service_jobinputs import JobInputs

    envs = []

    def make_runner(config, env, **kwargs):
        envs.append(dict(env))
        return lambda event, cancel: ReviewRun(False, error="x")

    monkeypatch.setattr(sd, "make_runner", make_runner)
    sd.current_token.set("t" * 32)
    odd = {"PYTHONPATH": "/x", "ATLAS_SPRITES_TOKEN": "x", "ATLAS_NEWER": "x"}
    inputs = JobInputs("ghs", settings={**odd, "ATLAS_MODEL": "v/m"})
    runner = sd.worker_runner(
        None, {}, "http://c", deadline_s=60, fetch=lambda _u, _t: inputs
    )
    runner(EVENT, threading.Event())
    assert envs == [{"ATLAS_MODEL": "v/m"}]


def test_a_shorter_deadline_on_the_service_still_caps_a_workers_wall():
    """A local child gets this cap from the service's deadline (D1163)."""
    from atlas_reviewer.service_run import WALL_CAP_HEADROOM_S, sent_settings

    sent = sent_settings({"ATLAS_SERVICE_DEADLINE_S": "1200"})
    assert sent == {"ATLAS_REVIEW_WALL_MAX_S": f"{1200 - WALL_CAP_HEADROOM_S:.0f}"}


def test_the_runner_closes_its_inputs_listener():
    closed = []

    class Listener:
        def shutdown(self):
            closed.append("shutdown")

        def server_close(self):
            closed.append("close")

    runner = sd.RemoteRunner(FakeDispatch(), Path("."), deadline_s=60)
    runner.close()  # nothing attached
    runner.attach_listener(Listener())
    runner.close()
    runner.close()  # once only
    assert closed == ["shutdown", "close"]


def test_serve_closes_the_inputs_listener_on_exit(tmp_path, monkeypatch):
    from atlas_reviewer import service
    from atlas_reviewer.service import ServiceConfig, serve

    closed = []
    built = sd.RemoteRunner(FakeDispatch(), tmp_path, deadline_s=60)
    monkeypatch.setattr(built, "close", lambda: closed.append(1))
    monkeypatch.setattr(service, "_default_runner", lambda *a, **k: built)
    monkeypatch.setattr(
        service.ReviewServer, "serve_forever", lambda self, poll_interval=0.5: None
    )
    config = ServiceConfig(
        secret="s" * 16,
        allowlist=frozenset({"o/r"}),
        state_dir=tmp_path,
        host="127.0.0.1",
        port=0,
    )
    assert serve(config, {}, log=lambda line: None) == 0
    assert closed == [1]


def test_the_claimed_runs_token_reaches_the_runner(tmp_path):
    store = FakeDispatch()
    sd_state["worker"] = tmp_path
    claim = _claimed(store, tmp_path)
    seen = []

    def runner(event, cancel):
        seen.append(sd.current_token.get())
        return ReviewRun(False, error="x")

    sd.run_claimed(store, runner, tmp_path, claim, stop=threading.Event())
    assert seen == [claim.token] and claim.token
    assert claim.token not in repr(claim)


@needs_db
def test_a_claim_carries_the_runs_submit_token():
    store = PgTestDispatch()
    try:
        token = _token()
        store.submit(EVENT, b"", token)
        claim = store.claim("w1")
        assert claim is not None and claim.token == token
    finally:
        store.close()


@needs_db
def test_demand_counts_the_runs_that_need_a_worker():
    EVENT2 = PrEvent("octo/repo", 7, "e" * 40)
    EVENT3 = PrEvent("octo/repo", 7, "f" * 40)
    store = PgTestDispatch()
    try:
        assert store.demand() == 0
        store.submit(EVENT, b"", _token())
        store.submit(EVENT2, b"", _token())
        cancelled = store.submit(EVENT3, b"", _token())
        store.cancel(cancelled)  # abandoned at once: needs no worker
        assert store.demand() == 2
        claim = store.claim("w1")
        assert claim is not None and store.demand() == 2  # claimed, still needs one
        store.finish(claim, sd.run_to_json(ReviewRun(True)), [])
        assert store.demand() == 1
    finally:
        store.close()


@needs_db
def test_a_token_is_held_only_while_its_lease_is_live():
    # Three heads, so no run waits behind another's live lease.
    EVENT2 = PrEvent("octo/repo", 7, "c" * 40)
    EVENT3 = PrEvent("octo/repo", 7, "d" * 40)
    store = PgTestDispatch()
    try:
        token = _token()
        run_id = store.submit(EVENT, b"", token)
        assert not store.held(token)  # queued, not claimed
        claim = store.claim("w1")
        assert claim is not None and store.held(token)
        assert not store.held(_token())
        store.cancel(run_id)
        assert not store.held(token)
        token2 = _token()
        store.submit(EVENT2, b"", token2)
        claim2 = store.claim("w1", lease_s=0.01)
        assert claim2 is not None
        time.sleep(0.05)
        assert not store.held(token2)  # lapsed
        token3 = _token()
        store.submit(EVENT3, b"", token3)
        claim3 = store.claim("w1")
        assert claim3 is not None
        store.finish(claim3, sd.run_to_json(ReviewRun(True)), [])
        assert not store.held(token3)  # done
    finally:
        store.close()
