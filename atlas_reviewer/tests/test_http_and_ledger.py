# SPDX-License-Identifier: MIT
import http.client
import json
import socket
import stat
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from atlas_reviewer.egress import TenantEndpointTransport
from atlas_reviewer.http import (
    MAX_KEY_CHARS,
    HttpResponse,
    StreamWindow,
    UrllibStreamingTransport,
    UrllibTransport,
    answered,
    safe_url,
    usable_key,
)
from atlas_reviewer.ledger import (
    FileLedger,
    ReviewInProgressError,
    single_review_lock,
    write_private_json,
)
from atlas_reviewer.ports import (
    BoundaryError,
    StreamTimeoutError,
    TransportTimeoutError,
)

from .helpers import CUT_REPLIES, raw_server


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/stall":
            # Accepted, then silent: the client's read times out.
            time.sleep(1)
        routes = {
            "/ok": (200, {}, b"hello"),
            "/missing": (404, {}, b"nope"),
            "/redirect": (302, {"Location": "/ok"}, b""),
            "/big": (200, {}, b"x" * 100),
        }
        status, headers, body = routes[self.path]
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def _transport(**kwargs):
    return UrllibTransport(allowed_schemes=frozenset({"http"}), **kwargs)


def test_transport_returns_success_and_error_responses(server):
    t = _transport()
    assert t.request("GET", f"{server}/ok", {}, None, 5).body == b"hello"
    assert t.request("GET", f"{server}/missing", {}, None, 5).status == 404


def test_a_read_timeout_is_a_transport_timeout(server):
    """D58 item 8's trigger: a read that never completes raises the
    `TransportTimeoutError` subclass, which is what the adapter retries
    once and what makes the attempt-level error retryable."""
    with pytest.raises(TransportTimeoutError, match="timed out"):
        _transport().request("GET", f"{server}/stall", {}, None, 0.3)


@pytest.mark.parametrize("reply", CUT_REPLIES.values(), ids=CUT_REPLIES)
def test_a_cut_or_garbled_reply_is_a_boundary_error(reply):
    """Issue #1398: a reply that ends early, whatever its status and
    framing, fails as the boundary error every caller handles. It never
    escapes raw and never passes for a complete body."""
    with (
        raw_server(reply) as port,
        pytest.raises(
            BoundaryError, match=r"GET http://127.0.0.1:\d+/x failed"
        ) as failed,
    ):
        _transport().request("GET", f"http://127.0.0.1:{port}/x?q=1", {}, None, 5)
    # The server's own text never reaches the message.
    assert "not http at all" not in str(failed.value)


def test_an_error_body_that_stalls_is_a_transport_timeout():
    head = b"HTTP/1.1 503 Busy\r\nContent-Length: 100\r\n\r\nhel"
    with (
        raw_server(head, stall=True) as port,
        pytest.raises(TransportTimeoutError) as failed,
    ):
        _transport().request("GET", f"http://127.0.0.1:{port}/", {}, None, 0.3)
    assert failed.value.cut_answer is not None
    assert failed.value.cut_answer.status == 503


@pytest.mark.parametrize(
    "framing", [b"Content-Length: 100", b"Transfer-Encoding: chunked"]
)
def test_a_cut_error_body_keeps_the_status_and_headers_that_arrived(framing):
    """The server's answer to the request is known even though its words
    about it are lost; a cut 200 has no such answer."""
    head = b" X\r\nRetry-After: 9\r\n" + framing + b"\r\n\r\n64\r\nhel"
    with raw_server(b"HTTP/1.1 429" + head) as port, pytest.raises(BoundaryError) as e:
        _transport().request("GET", f"http://127.0.0.1:{port}/", {}, None, 5)
    answer = e.value.cut_answer
    assert answer is not None and e.value.http_status == 429
    assert (answer.status, answer.header("retry-after"), answer.body) == (429, "9", b"")
    with raw_server(b"HTTP/1.1 200" + head) as port, pytest.raises(BoundaryError) as e:
        _transport().request("GET", f"http://127.0.0.1:{port}/", {}, None, 5)
    assert (e.value.cut_answer, e.value.http_status) == (None, None)


@pytest.mark.parametrize(
    ("method", "status"), [("HEAD", b"200 OK"), ("GET", b"304 Not Modified")]
)
def test_a_declared_length_with_no_body_by_rule_is_not_a_cut_reply(method, status):
    head = b"HTTP/1.1 " + status + b"\r\nContent-Length: 100\r\n\r\n"
    with raw_server(head) as port:
        resp = _transport().request(method, f"http://127.0.0.1:{port}/", {}, None, 5)
    assert (resp.status, resp.body) == (int(status[:3]), b"")


def test_transport_never_follows_redirects(server):
    resp = _transport().request(
        "GET", f"{server}/redirect", {"Authorization": "Bearer x"}, None, 5
    )
    assert resp.status == 302
    assert resp.header("location") == "/ok"


def test_transport_caps_response_size(server):
    with pytest.raises(BoundaryError, match="exceeded"):
        _transport(max_bytes=10).request("GET", f"{server}/big", {}, None, 5)


def test_a_zero_byte_cap_is_a_cap_not_the_default(server, stream_server):
    with pytest.raises(BoundaryError, match="exceeded 0 bytes"):
        _transport().request("GET", f"{server}/ok", {}, None, 5, max_bytes=0)
    with pytest.raises(BoundaryError, match="exceeded 0 bytes"):
        _stream(f"{stream_server}/stream", StreamWindow(5.0), max_bytes=0)


def test_transport_refuses_plain_http_by_default_and_wraps_connection_errors():
    with pytest.raises(BoundaryError, match="scheme"):
        UrllibTransport().request("GET", "http://127.0.0.1:1/x", {}, None, 1)
    with pytest.raises(BoundaryError, match="failed"):
        _transport().request("GET", "http://127.0.0.1:1/x?secret=1", {}, None, 1)


def test_safe_url_drops_query_and_header_lookup_is_case_insensitive():
    assert safe_url("https://h/p?token=1") == "https://h/p"
    assert safe_url("https://user:pa%40ss@h:8443/p") == "https://h:8443/p"
    assert HttpResponse(200, {"Content-Type": "a"}, b"").header("content-type") == "a"


def test_file_ledger_round_trip(tmp_path):
    ledger = FileLedger(tmp_path / "state" / "runners.ledger")
    assert ledger.pending() == ()
    ledger.record("cqa-rev-a")
    ledger.record("cqa-rev-b")
    ledger.record("cqa-rev-a")
    assert ledger.pending() == ("cqa-rev-a", "cqa-rev-b")
    ledger.clear("cqa-rev-a")
    assert FileLedger(tmp_path / "state" / "runners.ledger").pending() == ("cqa-rev-b",)


@pytest.mark.skipif(
    not Path("/proc/self/fd").is_dir(),
    reason="/proc/self/fd is how this test maps an fsynced fd to a path",
)
def test_ledger_writes_and_their_directory_are_synced(tmp_path, monkeypatch):
    import os

    synced: set[Path] = set()
    real = os.fsync

    def fsync(fd):
        synced.add(Path(os.readlink(f"/proc/self/fd/{fd}")))
        real(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    state = tmp_path / "state"
    path = state / "nested" / "runners.ledger"
    ledger = FileLedger(path)
    ledger.record("a")
    assert synced == {tmp_path, state, state / "nested", path}
    synced.clear()
    ledger.clear("a")
    assert synced == {state / "nested", state / "nested" / "runners.ledger.clearing"}
    assert ledger.pending() == ()


def test_a_clear_keeps_the_surviving_records_backends(tmp_path):
    """The rewrite a clear does must not strip the annotation: a record's
    backend is what keeps another organization's sweep from taking a 404
    there as absence of a runner this one may still host, so clearing
    one name leaves the survivor's backend on its line."""
    ledger = FileLedger(tmp_path / "runners.ledger", backend="sprites2")
    ledger.record("cqa-rev-20261209-010000-aaaaaa")
    ledger.record("cqa-rev-20261209-010000-bbbbbb")
    ledger.clear("cqa-rev-20261209-010000-aaaaaa")
    assert ledger.backends() == {"cqa-rev-20261209-010000-bbbbbb": "sprites2"}


def test_a_clear_then_sweep_keeps_the_other_backends_record(tmp_path):
    """The end-to-end shape of the leak: a sprites2 review's teardown
    clears one runner, the machine crashes before it clears the rest,
    and a Sprites 1 sweep later reads the ledger -- the surviving record
    keeps its annotation, so the default backend's sweep reports it kept
    instead of taking a 404 there as verified absence."""
    from atlas_reviewer.fakes import FakeSprites
    from atlas_reviewer.runner import sweep

    ledger = FileLedger(tmp_path / "runners.ledger", backend="sprites2")
    ledger.record("cqa-rev-20261209-010000-aaaaaa")
    ledger.record("cqa-rev-20261209-010000-bbbbbb")
    ledger.clear("cqa-rev-20261209-010000-aaaaaa")

    api = FakeSprites()
    results = sweep(api, FileLedger(tmp_path / "runners.ledger"), backend="sprites1")
    assert results["cqa-rev-20261209-010000-bbbbbb"].kept == "recorded under sprites2"
    assert FileLedger(tmp_path / "runners.ledger", backend="sprites2").pending() == (
        "cqa-rev-20261209-010000-bbbbbb",
    )


def test_a_record_during_a_clear_is_not_dropped(tmp_path, monkeypatch):
    """Two lenses' runners: one clears while the other records. Without
    the lock the record lands between clear's read and its replace."""
    import threading

    from atlas_reviewer import ledger as ledger_module

    ledger = FileLedger(tmp_path / "runners.ledger")
    ledger.record("cqa-rev-a")
    real = ledger_module.write_synced
    other: list[threading.Thread] = []

    def write(path, mode, text):
        if path.name.endswith(".clearing") and not other:
            other.append(threading.Thread(target=ledger.record, args=("cqa-rev-b",)))
            other[0].start()
            other[0].join(timeout=0.2)
        real(path, mode, text)

    monkeypatch.setattr(ledger_module, "write_synced", write)
    ledger.clear("cqa-rev-a")
    other[0].join(timeout=5)
    assert not other[0].is_alive()
    assert ledger.pending() == ("cqa-rev-b",)


def test_a_ledger_named_like_its_temp_file_still_clears(tmp_path):
    ledger = FileLedger(tmp_path / "runners.tmp")
    ledger.record("a")
    ledger.record("b")
    ledger.clear("a")
    assert ledger.pending() == ("b",)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["runners.tmp"]


@pytest.mark.parametrize("mode", ["a", "w"])
def test_a_synced_write_does_not_follow_a_symlink_at_its_path(tmp_path, mode):
    """`write_synced` called directly, in both of its modes: a symlink
    at the path is refused with an OSError, and the file it points at
    keeps its bytes and its mode. Without `O_NOFOLLOW` the write lands
    in the target and the `fchmod` narrows it to 0600 (issue #673)."""
    from atlas_reviewer.ledger import write_synced

    target = tmp_path / "target"
    target.write_text("kept\n", encoding="utf-8")
    target.chmod(0o644)
    link = tmp_path / "runners.ledger"
    link.symlink_to(target)
    with pytest.raises(OSError):
        write_synced(link, mode, "written\n")
    assert target.read_text(encoding="utf-8") == "kept\n"
    assert oct(target.stat().st_mode & 0o777) == "0o644"
    assert link.is_symlink()


def test_only_one_review_at_a_time(tmp_path):
    lock = tmp_path / "review.lock"
    with (
        single_review_lock(lock),
        pytest.raises(ReviewInProgressError),
        single_review_lock(lock),
    ):
        pass
    with single_review_lock(lock):
        pass


def test_the_lock_and_the_ledger_create_each_missing_directory_private(tmp_path):
    lock = tmp_path / "l1" / "l2" / "review.lock"
    with single_review_lock(lock):
        pass
    ledger = tmp_path / "d1" / "d2" / "runners.ledger"
    FileLedger(ledger).record("a")
    for path in (lock, ledger):
        assert path.stat().st_mode & 0o777 == 0o600, path
        assert path.parent.stat().st_mode & 0o777 == 0o700, path
        assert path.parent.parent.stat().st_mode & 0o777 == 0o700, path


# A slow route sleeps _SLOW_S (or trickles about that long) and only then
# sets `slow_finished`. A cutoff test passes when the client has already
# returned with that still unset, so the assertion is not a wall-clock bound.
_SLOW_S = 3.0
_TRICKLE_BYTES = int(_SLOW_S / 0.05)


class _StreamHandler(BaseHTTPRequestHandler):
    """HTTP/1.0, close-delimited bodies, so each write reaches the client
    as it happens. `slow_finished` is set only once a slow route has run
    its full delay."""

    def _finish_slow(self) -> None:
        done = getattr(self.server, "slow_finished", None)
        if done is not None:
            done.set()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        try:
            self._route(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _route(self, body):
        if self.path.startswith("/trickle-headers"):
            self.wfile.write(b"HTTP/1.0 200 OK\r\nX-Slow: ")
            for _ in range(_TRICKLE_BYTES):
                self.wfile.write(b"a")
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b"\r\n\r\nlate body")
            self._finish_slow()
            return
        if self.path.startswith("/trickle-first-chunk"):
            self.wfile.write(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
            for _ in range(_TRICKLE_BYTES):
                self.wfile.write(b"0")
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b"5\r\n\x01late\r\n0\r\n\r\n")
            self._finish_slow()
            return
        if self.path.startswith("/trickle-chunks"):
            close = b"Connection: close\r\n" if "close" in self.path else b""
            self.wfile.write(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n" + close + b"\r\n"
                b"5\r\n\x01part\r\n"
            )
            for _ in range(_TRICKLE_BYTES):
                self.wfile.write(b"0")
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b"\r\n\r\n")
            self._finish_slow()
            return
        if self.path.startswith("/silent"):
            time.sleep(_SLOW_S)
            self._finish_slow()
            return
        status = 500 if self.path.startswith("/error") else 200
        self.send_response(status)
        self.end_headers()
        self.wfile.flush()
        steps = {
            "/stream": [b"\x01one\n", b"\x01two\n"],
            "/headers-only": [],
            "/stall": [b"\x01part"],
            "/echo": [f"{self.headers['Content-Length']}:".encode() + body],
            "/big": [b"x" * 100],
            "/error": [b"nope"],
            "/error-stall": [b"no"],
        }[self.path.split("?")[0]]
        for chunk in steps:
            self.wfile.write(chunk)
            self.wfile.flush()
            time.sleep(0.05)
        if self.path.split("?")[0] in {"/headers-only", "/stall", "/error-stall"}:
            time.sleep(_SLOW_S)
            self._finish_slow()

    def log_message(self, *args):
        pass


class _Running:
    """The URL, plus the server's own finished-event, so one test's still
    trickling handler cannot set the next test's."""

    def __init__(self, url: str, slow_finished: threading.Event) -> None:
        self.url = url
        self.slow_finished = slow_finished

    def __str__(self) -> str:
        return self.url


@pytest.fixture
def stream_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _StreamHandler)
    srv.slow_finished = threading.Event()  # type: ignore[attr-defined]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield _Running(f"http://127.0.0.1:{srv.server_address[1]}", srv.slow_finished)
    srv.shutdown()
    srv.server_close()


def _streaming(**kwargs):
    return UrllibStreamingTransport(allowed_schemes=frozenset({"http"}), **kwargs)


def _stream(url, window, body=b"", **kwargs):
    return _streaming(**kwargs).stream("POST", url, {}, body, window)


class _CloseLengthHandler(BaseHTTPRequestHandler):
    """HTTP/1.1 answering `Connection: close` with a Content-Length body:
    the shape an HTTP server answers an exec request with, since
    `exec_request` always sends `Connection: close` itself."""

    protocol_version = "HTTP/1.1"

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(200)
        self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def log_message(self, *args):
        pass


@pytest.fixture
def close_length_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _CloseLengthHandler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/exec"
    srv.shutdown()
    srv.server_close()


def test_a_close_length_body_over_the_cap_still_raises(close_length_server):
    """The read that completes a `Connection: close` body closes the
    connection in the same `read1` that returns its last byte, and the
    response being over is not permission to hand back more than the cap:
    a body past it still raises, whatever shape its end arrives in."""
    with pytest.raises(BoundaryError, match="exceeded 10 bytes"):
        _stream(close_length_server, StreamWindow(5.0), body=b"x" * 100, max_bytes=10)


def test_a_close_length_response_ends_at_its_last_byte(close_length_server):
    """The live `[Errno 9] Bad file descriptor` on the exec POST (2026-12-01
    probe): a `Connection: close` response closes the connection as its
    last body byte is read -- `read1` closes it in the same call that
    returns that byte -- and the drain must end there, not set a timeout
    on the now-closed socket on its way around again."""
    body = b"x" * 11200
    resp = _stream(close_length_server, StreamWindow(5.0), body=body)
    assert resp.status == 200
    assert resp.body == body


def test_stream_reads_a_body_written_in_pieces(stream_server):
    resp = _stream(f"{stream_server}/stream", StreamWindow(5.0, 1.0))
    assert (resp.status, resp.body) == (200, b"\x01one\n\x01two\n")


@pytest.mark.parametrize("reply", CUT_REPLIES.values(), ids=CUT_REPLIES)
def test_a_cut_or_garbled_reply_to_a_stream_is_a_boundary_error(reply):
    with (
        raw_server(reply) as port,
        pytest.raises(BoundaryError, match=r"POST http://127.0.0.1:\d+/x failed"),
    ):
        _stream(f"http://127.0.0.1:{port}/x", StreamWindow(5.0))


def test_stream_sends_the_body_with_its_length(stream_server):
    resp = _stream(f"{stream_server}/echo?x=1", StreamWindow(5.0), body=b"abc")
    assert resp.body == b"3:abc"
    assert _stream(f"{stream_server}/echo", StreamWindow(5.0)).body == b"0:"


@pytest.mark.parametrize("path", ["/silent", "/headers-only"])
def test_a_silent_response_fails_at_the_first_byte_deadline(stream_server, path):
    with pytest.raises(
        StreamTimeoutError, match="no response byte within 0.2s"
    ) as info:
        _stream(f"{stream_server}{path}", StreamWindow(5.0, 0.2))
    assert not stream_server.slow_finished.is_set()
    assert info.value.first_byte is True
    assert info.value.received == b""


def test_a_stalled_response_keeps_the_bytes_that_arrived(stream_server):
    with pytest.raises(StreamTimeoutError, match="incomplete after 5 byte") as info:
        _stream(f"{stream_server}/stall", StreamWindow(0.4, 0.2))
    assert info.value.first_byte is False
    assert info.value.received == b"\x01part"


def test_without_a_first_byte_window_only_the_total_applies(stream_server):
    with pytest.raises(
        StreamTimeoutError, match=r"response incomplete after 0 byte\(s\) within 0.3s"
    ) as info:
        _stream(f"{stream_server}/silent", StreamWindow(0.3))
    assert info.value.first_byte is False


def test_stream_caps_size_returns_errors_and_refuses_other_schemes(stream_server):
    with pytest.raises(BoundaryError, match="exceeded"):
        _stream(f"{stream_server}/big", StreamWindow(5.0), max_bytes=10)
    assert _stream(f"{stream_server}/error", StreamWindow(5.0)).status == 500
    with pytest.raises(BoundaryError, match="scheme"):
        UrllibStreamingTransport().stream(
            "POST", f"{stream_server}/stream", {}, b"", StreamWindow(1.0)
        )
    with pytest.raises(BoundaryError, match="failed"):
        _stream("http://127.0.0.1:1/x?secret=1", StreamWindow(1.0))


def test_stream_window_waits_are_measured_from_the_request_start():
    window = StreamWindow(10.0, 3.0)
    assert window.wait_s(1.0, got_any=False) == 2.0
    assert window.wait_s(1.0, got_any=True) == 9.0
    assert StreamWindow(10.0).wait_s(4.0, got_any=False) == 6.0


@pytest.mark.parametrize(
    ("window", "first_byte"),
    [(StreamWindow(5.0, 0.3), True), (StreamWindow(0.3), False)],
)
def test_trickled_headers_cannot_outlast_the_deadline(
    stream_server, window, first_byte
):
    """Pilot 3, transport finding: every header byte restarted the socket
    timeout, so headers trickled over 2 s passed a 0.3 s window."""
    with pytest.raises(StreamTimeoutError, match="within 0.3s") as info:
        _stream(f"{stream_server}/trickle-headers", window)
    assert not stream_server.slow_finished.is_set()
    assert info.value.first_byte is first_byte
    assert info.value.received == b""


def _operator_call(url, timeout_s):
    transport = UrllibTransport(allowed_schemes=frozenset({"http"}), wall_clock=True)
    return transport.request("POST", url, {}, b"{}", timeout_s)


def _tenant_call(url, timeout_s):
    """The tenant transport over plain HTTP: its guard is tested on its own."""
    from atlas_reviewer import egress

    parts = urlsplit(url)

    def connect(host, port, timeout, pinned):
        socket.getaddrinfo(host, port)  # what the guard resolves
        return http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)

    transport = egress.TenantEndpointTransport(1024, connect=connect)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(egress, "resolve_and_check", lambda _host, _port: None)
        https = f"https://{parts.netloc}{parts.path}"
        return transport.request("POST", https, {}, b"{}", timeout_s)


@pytest.mark.parametrize("call", [_operator_call, _tenant_call])
@pytest.mark.parametrize("path", ["/trickle-headers", "/trickle-chunks"])
def test_a_trickled_model_answer_ends_at_the_timeout(stream_server, call, path):
    """Issue #1396: each byte restarted the socket timeout, so a model call
    outlasted the lens and review limits that count on it."""
    with pytest.raises(TransportTimeoutError, match="within 0.4s"):
        call(f"{stream_server}{path}", 0.4)
    assert not stream_server.slow_finished.is_set()


@pytest.mark.parametrize("call", [_operator_call, _tenant_call])
def test_a_body_with_no_length_is_not_whole_when_the_timeout_cut_it(
    stream_server, call
):
    """The shut-down socket reads as the end of a close-delimited body."""
    with pytest.raises(TransportTimeoutError):
        call(f"{stream_server}/stall", 0.4)
    assert call(f"{stream_server}/stream", 5.0).body == b"\x01one\n\x01two\n"


@pytest.mark.parametrize("call", [_operator_call, _tenant_call])
def test_a_stalled_error_answer_keeps_its_status(stream_server, call):
    answer = answered(lambda: call(f"{stream_server}/error-stall", 0.4))
    assert answer.status == 500 and answer.body == b""


def test_only_model_calls_have_the_wall_clock(stream_server):
    """A long download from GitHub that keeps moving is not cut."""
    transport = UrllibTransport(allowed_schemes=frozenset({"http"}))
    late = transport.request(
        "POST", f"{stream_server}/trickle-headers", {}, b"", timeout_s=0.4
    )
    assert late.body == b"late body"


@pytest.mark.parametrize(
    "call",
    [
        _operator_call,
        _tenant_call,
        lambda url, timeout_s: _stream(url, StreamWindow(timeout_s), body=b"{}"),
    ],
)
def test_a_slow_name_lookup_ends_the_call_before_anything_is_sent(monkeypatch, call):
    """Issue #1396: the cutoff fired once, while there was no socket to shut
    down, and the request then went out with no limit left on its answer."""
    real = socket.getaddrinfo

    def slow(*args, **kwargs):
        time.sleep(0.5)
        return real(*args, **kwargs)

    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(5)
        monkeypatch.setattr(socket, "getaddrinfo", slow)
        with pytest.raises((TransportTimeoutError, StreamTimeoutError)):
            call(f"http://127.0.0.1:{server.getsockname()[1]}/", 0.2)
        sent, _address = server.accept()
        with sent:
            sent.settimeout(5)
            assert sent.recv(1024) == b""


@pytest.mark.parametrize("path", ["/trickle-chunks", "/trickle-chunks?close"])
def test_trickled_chunk_framing_cannot_outlast_the_total_deadline(stream_server, path):
    """A chunk-size line trickled one byte at a time restarted the socket
    timeout on every byte inside one `read1`, past the window. With
    `Connection: close`, getresponse() clears `conn.sock`, so the cutoff
    must hold the socket itself."""
    with pytest.raises(StreamTimeoutError, match="within 0.4s") as info:
        _stream(f"{stream_server}{path}", StreamWindow(0.4, 0.2))
    assert not stream_server.slow_finished.is_set()
    assert info.value.received == b"\x01part"


def test_a_trickled_first_chunk_line_fails_at_the_first_byte_deadline(
    stream_server,
):
    """Headers on time, then the first chunk-size line trickled: the body's
    first byte must still arrive within the first-byte window, not the
    total."""
    with pytest.raises(
        StreamTimeoutError, match="no response byte within 0.2s"
    ) as info:
        _stream(f"{stream_server}/trickle-first-chunk", StreamWindow(5.0, 0.2))
    assert not stream_server.slow_finished.is_set()
    assert info.value.first_byte is True
    assert info.value.received == b""


def test_a_per_request_limit_below_the_transport_cap_is_enforced(stream_server):
    transport = _streaming(max_bytes=1000)
    url = f"{stream_server}/big"
    assert len(transport.stream("POST", url, {}, b"", StreamWindow(5.0)).body) == 100
    with pytest.raises(BoundaryError, match="exceeded 10 bytes"):
        transport.stream("POST", url, {}, b"", StreamWindow(5.0), max_bytes=10)
    with pytest.raises(BoundaryError, match="exceeded 0 bytes"):
        transport.stream("POST", url, {}, b"", StreamWindow(5.0), max_bytes=0)


def test_a_fast_exchange_is_not_cut_and_leaves_no_timer_running(stream_server):
    """No sleep. A cancelled timer has `finished` set while its thread is
    still unwinding, so the check is the armed ones, not a thread count
    taken after a fixed pause."""
    baseline = {t for t in threading.enumerate() if isinstance(t, threading.Timer)}
    for _ in range(5):
        assert _stream(f"{stream_server}/stream", StreamWindow(5.0, 1.0)).status == 200
    armed = [
        t
        for t in threading.enumerate()
        if isinstance(t, threading.Timer)
        and t not in baseline
        and not t.finished.is_set()
    ]
    assert armed == []


def test_the_cutoff_marks_itself_fired_even_before_a_socket_exists():
    import http.client

    from atlas_reviewer.http import _Cutoff

    conn = http.client.HTTPConnection("127.0.0.1", 1)
    with _Cutoff(lambda: conn.sock, 0.0) as cutoff:
        assert cutoff.fired.wait(1.0)
    assert conn.sock is None


def test_a_key_is_used_without_the_white_space_of_its_paste():
    assert usable_key(" sk-abc\r\n") == "sk-abc"
    assert usable_key("k" * MAX_KEY_CHARS) == "k" * MAX_KEY_CHARS


@pytest.mark.parametrize(
    "raw",
    ["", "   ", "sk-a\nbc", "sk a", "\u201csk-abc\u201d", "sk\x00a", "k" * 4097],
)
def test_a_key_no_request_could_carry_is_refused_without_its_value(raw):
    with pytest.raises(ValueError, match="1 to 4096 visible ASCII") as exc:
        usable_key(raw)
    assert raw.strip() == "" or raw not in str(exc.value)


@pytest.mark.parametrize("key", ["sk-secret\nmore", "sk-secret\u201d"])
@pytest.mark.parametrize("sender", ["request", "stream", "tenant"])
def test_a_header_that_cannot_be_built_is_an_error_without_its_value(sender, key):
    """Issue #1388: `http.client` prints the whole header it refuses, and it
    was no `BoundaryError` on the first two, so one bad key ended the caller."""
    args = ("GET", "https://93.184.216.34/v1", {"Authorization": f"Bearer {key}"}, None)

    def unreached(*_args):
        raise AssertionError("a request that can't be built reached the connect")

    with pytest.raises(BoundaryError, match="header could not be built") as exc:
        if sender == "stream":
            UrllibStreamingTransport().stream(*args, StreamWindow(5.0))
        elif sender == "request":
            UrllibTransport().request(*args, 5.0)
        else:
            TenantEndpointTransport(1024, connect=unreached).request(*args, 5.0)
    assert "sk-secret" not in str(exc.value)
    assert exc.value.__context__ is None


def test_write_private_json_replaces_the_file_at_0600(tmp_path: Path):
    path = tmp_path / "state.json"
    path.write_text("old", encoding="utf-8")
    path.chmod(0o644)

    write_private_json(path, {"jobs": []})

    assert json.loads(path.read_text(encoding="utf-8")) == {"jobs": []}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert list(tmp_path.iterdir()) == [path]
