# SPDX-License-Identifier: MIT
"""The intake inbox (plan 2026-12-11, slice 1): a verified delivery is
kept on the volume and answered at once; the intake thread admits it
later under a longer read budget, retrying a failed head read."""

import dataclasses
import errno
import json
import os
import stat
import threading
import time
from http.client import HTTPConnection
from pathlib import Path

import pytest

from atlas_reviewer import service as service_module
from atlas_reviewer.github_auth import MintError
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ports import (
    BoundaryError,
    RateLimitedError,
    TransportTimeoutError,
)
from atlas_reviewer.service import (
    INTAKE_READ_BUDGET_S,
    NO_ADMISSION_DEPS,
    CommentHead,
    ReviewServer,
    ServiceError,
    accept_delivery,
    admit_entry,
    config_from_env,
    handle_delivery,
    inbox_from_env,
)
from atlas_reviewer.service_inbox import (
    KEPT_HEADERS,
    Entry,
    Inbox,
    IntakeLoop,
    Outcome,
)
from atlas_reviewer.service_queue import Board, JobState

from .test_service_comment_trigger import SHA_A, _comment_body, _config, _headers

# ------------------------------------------------------------ the inbox


def test_put_keeps_the_admission_headers_and_the_body_privately(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    body = _comment_body()
    headers = {
        **_headers(body),
        "X-GitHub-Delivery": "1d2c3b4a-0000-1111-2222-333344445555",
        "Authorization": "token must-not-be-kept",
        "User-Agent": "GitHub-Hookshot/abc",
    }
    assert inbox.put(headers, body) is True
    (entry,) = inbox.entries()
    assert entry.body == body
    assert set(entry.headers) <= set(KEPT_HEADERS)
    assert entry.headers["X-GitHub-Event"] == "issue_comment"
    assert "Authorization" not in entry.headers
    path = tmp_path / "inbox" / entry.name
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "inbox").stat().st_mode) == 0o700
    assert "must-not-be-kept" not in path.read_text()


def test_entries_come_back_in_arrival_order(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    for number in range(5):
        inbox.put({"X-GitHub-Event": "ping"}, str(number).encode())
    assert [e.body for e in inbox.entries()] == [b"0", b"1", b"2", b"3", b"4"]


def test_a_full_inbox_refuses(tmp_path):
    inbox = Inbox(tmp_path / "inbox", max_entries=2)
    assert inbox.put({}, b"1") and inbox.put({}, b"2")
    assert inbox.put({}, b"3") is False
    assert len(inbox) == 2


def test_an_unreadable_entry_is_set_aside_not_retried(tmp_path):
    lines: list[str] = []
    inbox = Inbox(tmp_path / "inbox", log=lines.append)
    inbox.put({}, b"good")
    bad = tmp_path / "inbox" / f"{1:020d}-x.json"
    bad.write_text("{not json")
    assert [e.body for e in inbox.entries()] == [b"good"]
    assert bad.with_name(bad.name + ".bad").exists()
    assert len(inbox) == 1
    assert inbox.counts() == (1, 1)
    (line,) = lines
    assert bad.name in line and "JSONDecodeError" in line


def test_a_moment_the_volume_cannot_be_read_loses_no_delivery(tmp_path, monkeypatch):
    """#1518: one pass that ran out of file handles set every waiting
    delivery aside, and nothing reads a ``.bad`` file again."""
    lines: list[str] = []
    inbox = Inbox(tmp_path / "inbox", log=lines.append)
    for number in range(3):
        inbox.put({"X-GitHub-Delivery": str(number)}, b"%d" % number)
    admitted: list[bytes] = []

    def admit(entry: Entry) -> Outcome:
        admitted.append(entry.body)
        return Outcome(False, "ok")

    loop = IntakeLoop(inbox, admit, lines.append)

    def exhausted(self, *args, **kwargs):
        raise OSError(errno.EMFILE, "Too many open files")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", exhausted)
        loop.run_once()
    assert admitted == []
    assert inbox.counts() == (3, 0)
    (line,) = lines
    assert "could not read 3 waiting" in line and "Too many open files" in line
    loop.run_once()
    assert admitted == [b"0", b"1", b"2"]
    assert inbox.counts() == (0, 0)


def test_a_put_wakes_the_intake_thread(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    assert not inbox.arrived.is_set()
    inbox.put({}, b"x")
    assert inbox.arrived.is_set()


# ------------------------------------------------------- the intake loop


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_final_outcome_deletes_the_entry(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"x")
    lines = []
    loop = IntakeLoop(inbox, lambda e: Outcome(False, "done"), lines.append)
    assert loop.run_once() is None
    assert len(inbox) == 0
    assert lines == ["done"]


def test_a_retryable_outcome_waits_then_retries_then_gives_up(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"x")
    clock = _Clock()
    seen: list[int] = []

    def admit(entry: Entry) -> Outcome:
        seen.append(entry.attempts)
        return Outcome(True, "head read failed")

    lines: list[str] = []
    loop = IntakeLoop(inbox, admit, lines.append, clock=clock, delays=(10.0, 20.0))
    assert loop.run_once() == 10.0
    assert len(inbox) == 1
    # Not due yet: nothing is admitted.
    clock.now += 5
    assert loop.run_once() == pytest.approx(5.0)
    assert seen == [0]
    clock.now += 5
    assert loop.run_once() == 20.0
    clock.now += 20
    # Past the last delay: dropped, and the drop is logged.
    assert loop.run_once() is None
    assert seen == [0, 1, 2]
    assert len(inbox) == 0
    assert any("gave up" in line for line in lines)


def test_an_admit_that_raises_keeps_the_entry(tmp_path):
    # Mutant: an exception treated as final -- a bug in admission would
    # silently drop a request GitHub was already told was accepted.
    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"x")

    def admit(entry: Entry) -> Outcome:
        raise RuntimeError("boom")

    lines: list[str] = []
    loop = IntakeLoop(inbox, admit, lines.append, clock=_Clock(), delays=(10.0,))
    loop.run_once()
    (entry,) = inbox.entries()
    assert entry.attempts == 1
    assert any("intake error RuntimeError: boom" in line for line in lines)


def test_a_failed_reschedule_write_still_counts_the_attempt(tmp_path, monkeypatch):
    # Round 1 on #1222: a volume that refuses the reschedule write must
    # not turn one entry into an unbounded re-admission loop. Mutant:
    # the attempt not remembered in memory -- the entry is admitted on
    # every pass forever.
    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"x")

    def refuse(entry, retry_at):
        raise OSError("disk full")

    monkeypatch.setattr(inbox, "again", refuse)
    clock = _Clock()
    seen: list[int] = []

    def admit(entry: Entry) -> Outcome:
        seen.append(entry.attempts)
        return Outcome(True, "head read failed")

    loop = IntakeLoop(inbox, admit, lambda line: None, clock=clock, delays=(10.0, 20.0))
    for _pass in range(6):
        loop.run_once()
        clock.now += 30
    assert seen == [0, 1, 2]
    assert len(inbox) == 0


def test_an_entry_that_cannot_be_deleted_is_not_admitted_again(tmp_path, monkeypatch):
    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"x")
    monkeypatch.setattr(inbox, "done", lambda entry: False)
    admitted: list[str] = []
    lines: list[str] = []
    loop = IntakeLoop(
        inbox, lambda e: admitted.append(e.name) or Outcome(False, "ok"), lines.append
    )
    loop.run_once()
    loop.run_once()
    assert len(admitted) == 1
    assert any("could not delete" in line for line in lines)


def test_done_reports_a_delete_it_could_not_make(tmp_path, monkeypatch):
    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"x")
    (entry,) = inbox.entries()

    def refuse(self, *a, **k):
        raise PermissionError("read-only")

    monkeypatch.setattr(type(tmp_path), "unlink", refuse)
    assert inbox.done(entry) is False


def test_start_sweeps_temps_and_old_set_aside_entries(tmp_path):
    from atlas_reviewer.service_inbox import MAX_SET_ASIDE

    inbox = Inbox(tmp_path / "inbox")
    inbox.put({}, b"live")
    folder = tmp_path / "inbox"
    (folder / f"{5:020d}-a.json.tmp").write_text("half")
    for n in range(MAX_SET_ASIDE + 3):
        (folder / f"{n:020d}-b.json.bad").write_text("bad")
    lines: list[str] = []
    loop = IntakeLoop(inbox, lambda e: Outcome(True, "wait"), lines.append, idle_s=5.0)
    loop.start()
    loop.stop()
    names = sorted(p.name for p in folder.iterdir())
    assert not any(name.endswith(".tmp") for name in names)
    bad = [name for name in names if name.endswith(".bad")]
    assert len(bad) == MAX_SET_ASIDE
    assert bad[0] == f"{3:020d}-b.json.bad"
    assert any("swept 4 leftover" in line for line in lines)
    assert len(inbox) == 1


def test_the_thread_admits_what_arrives(tmp_path):
    inbox = Inbox(tmp_path / "inbox")
    done = threading.Event()

    def admit(entry: Entry) -> Outcome:
        done.set()
        return Outcome(False, "ok")

    loop = IntakeLoop(inbox, admit, lambda line: None, idle_s=5.0)
    loop.start()
    try:
        inbox.put({}, b"x")
        assert done.wait(3.0)
    finally:
        loop.stop()
    deadline = time.monotonic() + 2
    while len(inbox) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(inbox) == 0


# ------------------------------------------------------- accept_delivery


def test_accept_keeps_a_verified_delivery_and_answers_202(tmp_path):
    config = _config(tmp_path)
    inbox = Inbox(tmp_path / "inbox")
    body = _comment_body()
    result = accept_delivery("/webhook", _headers(body), body, config, inbox)
    assert result is not None
    assert result.status == 202
    assert len(inbox) == 1


def test_accept_refuses_a_bad_signature_and_keeps_nothing(tmp_path):
    config = _config(tmp_path)
    inbox = Inbox(tmp_path / "inbox")
    body = _comment_body()
    headers = {**_headers(body), "X-Hub-Signature-256": "sha256=" + "0" * 64}
    result = accept_delivery("/webhook", headers, body, config, inbox)
    assert result is not None and result.status == 401
    assert len(inbox) == 0


def test_accept_answers_503_when_the_inbox_is_full(tmp_path):
    config = _config(tmp_path)
    inbox = Inbox(tmp_path / "inbox", max_entries=0)
    body = _comment_body()
    result = accept_delivery("/webhook", _headers(body), body, config, inbox)
    assert result is not None and result.status == 503


def test_accept_leaves_other_routes_to_the_handler(tmp_path):
    config = _config(tmp_path)
    inbox = Inbox(tmp_path / "inbox")
    assert accept_delivery("/status", {}, b"", config, inbox) is None


# ------------------------------------------------------------ admission


def _entry(tmp_path, body) -> Entry:
    inbox = Inbox(tmp_path / "inbox")
    inbox.put(_headers(body), body)
    (entry,) = inbox.entries()
    return entry


def _slow_reader(delay_s: float):
    def read(repo: str, number: int) -> CommentHead:
        time.sleep(delay_s)
        return CommentHead(SHA_A, "open", False)

    return read


def test_the_intake_budget_admits_a_read_the_handler_budget_would_drop(
    tmp_path, monkeypatch
):
    # The 2026-12-10 incident, scaled down: a head read slower than the
    # handler's budget. In the handler it is ignored; through the inbox
    # it is admitted. Mutant: admit_entry not setting the intake budget
    # -- the inbox would drop the same comment the handler dropped.
    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.05)
    config = _config(tmp_path)
    body = _comment_body()
    board = Board(tmp_path / "direct.json")
    direct = handle_delivery(
        "POST",
        "/webhook",
        _headers(body),
        body,
        config,
        board,
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS, comment_head_reader=_slow_reader(0.3)
        ),
    )
    assert direct.detail == "ignored:head"
    assert tuple(board.states()) == ()

    board = Board(tmp_path / "queue.json")
    outcome = admit_entry(
        _entry(tmp_path, body),
        config,
        board,
        dataclasses.replace(NO_ADMISSION_DEPS, comment_head_reader=_slow_reader(0.3)),
    )
    assert outcome.retry is False
    assert (SHA_A, JobState.QUEUED) in board.states()
    # The override does not leak past the admission.
    assert service_module._read_budget() == 0.05
    assert INTAKE_READ_BUDGET_S > 8.0


def test_a_failed_head_read_is_retried_not_dropped(tmp_path):
    config = _config(tmp_path)
    body = _comment_body()
    board = Board(tmp_path / "queue.json")

    def failing(repo: str, number: int) -> CommentHead:
        raise OSError("connection reset")

    outcome = admit_entry(
        _entry(tmp_path, body),
        config,
        board,
        dataclasses.replace(NO_ADMISSION_DEPS, comment_head_reader=failing),
    )
    assert outcome.retry is True
    assert "ignored:head" in outcome.line
    assert tuple(board.states()) == ()


POLICY = b"review_requesters: permission:write\n"


def _status(code: int) -> BoundaryError:
    error = BoundaryError(f"GitHub HTTP {code}")
    error.http_status = code
    return error


def _lost() -> BoundaryError:
    error = BoundaryError("GET https://api.github.com/x failed: reset")
    error.__cause__ = ConnectionResetError("reset")
    return error


def _failing_once(answer, error):
    calls: list[int] = []

    def read(*_args):
        calls.append(1)
        if len(calls) == 1:
            raise error
        return answer

    return read


@pytest.mark.parametrize("which", ["permission", "admission"])
@pytest.mark.parametrize(
    "error",
    [
        TransportTimeoutError("timed out"),
        _lost(),
        _status(502),
        RateLimitedError("GitHub HTTP 403: rate limited", retry_after=60.0),
        MintError("GitHub App token mint: HTTP 503", HttpResponse(503, {}, b"")),
    ],
    ids=["timeout", "lost", "502", "rate limit", "mint 503"],
)
def test_a_requester_read_that_failed_for_now_is_tried_again(tmp_path, which, error):
    """#1383: the person may ask, and was refused for good as if they might
    not, because the read that would have said so had failed."""
    body = _comment_body(login="maintainer-1", association="MEMBER")
    board = Board(tmp_path / "queue.json")
    entry = _entry(tmp_path, body)
    readers = {
        "admission_reader": lambda repo, branch: POLICY,
        "permission_reader": lambda repo, login: "write",
        "comment_head_reader": _slow_reader(0),
    }
    readers[f"{which}_reader"] = _failing_once(
        POLICY if which == "admission" else "write", error
    )
    first = admit_entry(
        entry,
        _config(tmp_path),
        board,
        dataclasses.replace(NO_ADMISSION_DEPS, **readers),
    )
    assert first.retry is True
    assert f"ignored:{which}-read" in first.line
    assert board.states() == ()
    again = admit_entry(
        entry,
        _config(tmp_path),
        board,
        dataclasses.replace(NO_ADMISSION_DEPS, **readers),
    )
    assert again.retry is False
    assert board.states() == ((SHA_A, JobState.QUEUED),)


@pytest.mark.parametrize(
    ("permission", "admission"),
    [
        (lambda repo, login: "triage", lambda repo, branch: POLICY),
        (_failing_once("write", _status(403)), lambda repo, branch: POLICY),
        (_failing_once("write", _status(404)), lambda repo, branch: POLICY),
        # A permission lookup is not asked for by the default policy.
        (lambda repo, login: "write", lambda repo, branch: None),
        (lambda repo, login: "write", _failing_once(POLICY, _status(403))),
    ],
    ids=["below", "refused", "missing", "no policy", "policy refused"],
)
def test_a_requester_who_may_not_ask_is_refused_for_good(
    tmp_path, permission, admission
):
    outcome = admit_entry(
        _entry(tmp_path, _comment_body(login="someone-else", association="NONE")),
        _config(tmp_path),
        Board(tmp_path / "queue.json"),
        dataclasses.replace(
            NO_ADMISSION_DEPS,
            admission_reader=admission,
            permission_reader=permission,
            comment_head_reader=_slow_reader(0),
        ),
    )
    assert outcome.retry is False
    assert "ignored:commenter" in outcome.line


def test_the_owner_is_let_through_while_the_policy_cannot_be_read(tmp_path):
    board = Board(tmp_path / "queue.json")
    outcome = admit_entry(
        _entry(tmp_path, _comment_body()),
        _config(tmp_path),
        board,
        dataclasses.replace(
            NO_ADMISSION_DEPS,
            admission_reader=_failing_once(POLICY, TransportTimeoutError("timed out")),
            comment_head_reader=_slow_reader(0),
        ),
    )
    assert outcome.retry is False
    assert board.states() == ((SHA_A, JobState.QUEUED),)


def test_an_ignored_delivery_is_final(tmp_path):
    config = _config(tmp_path)
    body = _comment_body(body="just a comment")
    outcome = admit_entry(
        _entry(tmp_path, body),
        config,
        Board(tmp_path / "queue.json"),
        dataclasses.replace(NO_ADMISSION_DEPS, comment_head_reader=_slow_reader(0)),
    )
    assert outcome.retry is False


def test_a_replayed_entry_is_a_duplicate_not_a_second_review(tmp_path):
    # A crash between the enqueue and the entry's delete replays it at
    # boot. The queue's dedupe makes that a no-op.
    config = _config(tmp_path)
    body = _comment_body(comment_id=99)
    board = Board(tmp_path / "queue.json")
    entry = _entry(tmp_path, body)
    reader = _slow_reader(0)
    admit_entry(
        entry,
        config,
        board,
        dataclasses.replace(NO_ADMISSION_DEPS, comment_head_reader=reader),
    )
    again = admit_entry(
        entry,
        config,
        board,
        dataclasses.replace(NO_ADMISSION_DEPS, comment_head_reader=reader),
    )
    assert again.retry is False
    assert board.states().count((SHA_A, JobState.QUEUED)) == 1


# ------------------------------------------------------------ the switch


def test_the_inbox_is_on_unless_turned_off():
    assert inbox_from_env({}) is True
    assert inbox_from_env({"ATLAS_SERVICE_INBOX": "on"}) is True
    assert inbox_from_env({"ATLAS_SERVICE_INBOX": "OFF"}) is False
    with pytest.raises(ServiceError):
        inbox_from_env({"ATLAS_SERVICE_INBOX": "yes"})


def test_config_from_env_reads_the_switch():
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": "webhook-secret-value",
        "ATLAS_REVIEW_REPOS": "brandondees/code-quality-atlas",
        "ATLAS_SERVICE_PROVIDER": "offline",
    }
    assert config_from_env(env).inbox is True
    assert config_from_env({**env, "ATLAS_SERVICE_INBOX": "off"}).inbox is False
    with pytest.raises(ServiceError):
        config_from_env({**env, "ATLAS_SERVICE_INBOX": "maybe"})


# ------------------------------------------------------- over real HTTP


def test_the_server_answers_from_the_inbox(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    lines: list[str] = []
    server = ReviewServer(config, board, lines.append)
    server.inbox = Inbox(tmp_path / "inbox")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        body = _comment_body()
        conn = HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        conn.request("POST", "/webhook", body=body, headers=_headers(body))
        response = conn.getresponse()
        assert response.status == 202
        assert response.read() == b"accepted\n"
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
    assert len(server.inbox) == 1
    # Nothing was admitted in the handler: the queue is untouched until
    # the intake thread runs.
    assert tuple(board.states()) == ()
    assert any("inbox:accepted" in line for line in lines)
    stored = json.loads(
        next((tmp_path / "inbox").glob("*.json")).read_text(encoding="utf-8")
    )
    assert stored["attempts"] == 0
    assert os.path.exists(tmp_path / "inbox")


def test_boot_wires_the_intake_only_when_on(tmp_path):
    from dataclasses import replace

    board = Board(tmp_path / "queue.json")
    lines: list[str] = []
    server = ReviewServer(_config(tmp_path), board, lines.append)
    try:
        off = replace(_config(tmp_path), inbox=False)
        assert service_module._intake(server, off, lines.append) is None
        assert server.inbox is None
        service_module._start_intake(None, server, lines.append)
        assert any("intake inbox off" in line for line in lines)

        intake = service_module._intake(server, _config(tmp_path), lines.append)
        assert intake is not None and server.inbox is not None
        service_module._start_intake(intake, server, lines.append)
        assert any("intake inbox on (0 delivery(ies) waiting)" in x for x in lines)
        service_module._stop_intake(intake)
        service_module._stop_intake(None)
    finally:
        server.server_close()


def _get(server, route) -> tuple[int, bytes]:
    conn = HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        conn.request("GET", route)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def test_status_counts_the_inbox_and_health_fails_without_its_thread(tmp_path):
    server = ReviewServer(_config(tmp_path), Board(tmp_path / "queue.json"), print)
    intake = service_module._intake(server, _config(tmp_path), lambda line: None)
    assert intake is not None and server.inbox is not None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        intake.start()
        assert _get(server, "/health")[0] == 200
        intake.stop()
        assert _get(server, "/health")[0] == 503

        server.inbox.put({}, b"x")
        (tmp_path / "inbox" / "a.json.bad").write_text("bad")
        body = json.loads(_get(server, "/status")[1])
        assert (body["inbox"], body["inbox_bad"]) == (1, 1)
        server.inbox = Inbox(tmp_path / "queue.json")
        (tmp_path / "queue.json").write_text("not a directory")
        status, raw = _get(server, "/status")
        body = json.loads(raw)
        assert status == 200
        assert (body["inbox"], body["inbox_bad"]) == (None, None)
    finally:
        server.shutdown()
        server.server_close()
