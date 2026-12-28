# SPDX-License-Identifier: MIT
"""Minimal HTTP transport (stdlib only) shared by the live adapters.

Redirects are never followed automatically: urllib would replay the
`Authorization` header to whatever host a redirect names, and GitHub's log
and tarball endpoints redirect to third-party blob storage. Callers that
expect a redirect follow it themselves, without credentials.
"""

from __future__ import annotations

import contextlib
import http.client
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, Self
from urllib.parse import SplitResult, urlsplit

from atlas_reviewer.ports import (
    BoundaryError,
    ResponseTooLargeError,
    StreamTimeoutError,
    TransportTimeoutError,
)

DEFAULT_MAX_BYTES = 50 * 1024 * 1024
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

MAX_KEY_CHARS = 4096
# What an `Authorization` header can carry and no key contains: a pasted
# line break, a space inside or a smart quote is a bad paste.
_KEY = re.compile(rf"[!-~]{{1,{MAX_KEY_CHARS}}}")
KEY_UNUSABLE = (
    f"an API key must be 1 to {MAX_KEY_CHARS} visible ASCII characters, "
    "with no space or line break inside"
)


def usable_key(raw: str) -> str:
    """The key as every caller uses it, without the white space around a
    paste. A `ValueError` in fixed text, never the value, for one no request
    could carry (issue #1388)."""
    key = raw.strip()
    if _KEY.fullmatch(key) is None:
        raise ValueError(KEY_UNUSABLE)
    return key


UNSENDABLE = re.compile(r"[\r\n\u0100-\U0010ffff]")
"""A character that `http.client` refuses in a header value."""


def check_headers(method: str, url: str, headers: Mapping[str, str]) -> None:
    """Refuse a header `http.client` would refuse, before anything is sent
    and in fixed text: its own error prints the whole value, which can be a
    key (issue #1388)."""
    for value in headers.values():
        if UNSENDABLE.search(value):
            raise BoundaryError(
                f"{method} {safe_url(url)} failed: a request header could not be built"
            )


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def header(self, name: str) -> str | None:
        lowered = {k.lower(): v for k, v in self.headers.items()}
        return lowered.get(name.lower())


class Transport(Protocol):
    """`request`'s `timeout_s` bounds each socket operation. It bounds the
    whole exchange only on the transports model calls use
    (`UrllibTransport(wall_clock=True)` and `TenantEndpointTransport`): on
    any other, a server that keeps sending a few bytes at a time can hold a
    request open past it. `StreamingTransport.stream` always has a
    wall-clock deadline."""

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_s: float,
        max_bytes: int | None = None,
    ) -> HttpResponse: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def safe_url(url: str) -> str:
    """URL without userinfo or query string, for error messages."""
    parts = urlsplit(url)
    host = parts.netloc.rpartition("@")[2]
    return f"{parts.scheme}://{host}{parts.path}"


class UrllibTransport:
    """`wall_clock` makes `timeout_s` the limit of the whole exchange, not
    only of each socket operation. Model calls need it: a provider may send
    keep-alive bytes while the answer is made, and the lens and review
    limits assume that one request ends within its timeout (issue #1396)."""

    def __init__(
        self,
        max_bytes: int = DEFAULT_MAX_BYTES,
        allowed_schemes: frozenset[str] = frozenset({"https"}),
        *,
        wall_clock: bool = False,
    ) -> None:
        self._max_bytes = max_bytes
        self._schemes = allowed_schemes
        self._wall_clock = wall_clock
        self._opener = urllib.request.build_opener(
            _NoRedirect, *((_ClockedHTTP, _ClockedHTTPS) if wall_clock else ())
        )

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_s: float,
        max_bytes: int | None = None,
    ) -> HttpResponse:
        if urlsplit(url).scheme not in self._schemes:
            raise BoundaryError(f"refusing non-allowed URL scheme: {safe_url(url)}")
        check_headers(method, url, headers)
        clock = WallClock(timeout_s if self._wall_clock else None)
        req = _ClockedRequest(url, data=body, method=method, headers=dict(headers))
        req.clock = clock
        cap = self._max_bytes if max_bytes is None else min(max_bytes, self._max_bytes)
        with clock:
            return self._exchange(method, url, req, timeout_s, cap, clock)

    def _exchange(
        self,
        method: str,
        url: str,
        req: _ClockedRequest,
        timeout_s: float,
        cap: int,
        clock: WallClock,
    ) -> HttpResponse:
        try:
            try:
                with self._opener.open(req, timeout=timeout_s) as resp:
                    data = read_body(resp, cap, url)
                    clock.check()
                    return HttpResponse(resp.status, dict(resp.headers), data)
            except urllib.error.HTTPError as exc:
                # A 4xx, 5xx or (never followed) 3xx answer: the error is
                # the readable response. A stall or a cut in its body is
                # mapped the same as anywhere else, but keeps the status and
                # headers that did arrive.
                headers_in = dict(exc.headers or {})
                with exc:
                    try:
                        data = read_body(exc, cap, url)
                        clock.check()
                        return HttpResponse(exc.code, headers_in, data)
                    except (OSError, http.client.HTTPException) as cut:
                        error = transport_error(method, url, clock.cause(cut))
                        error.cut_answer = HttpResponse(exc.code, headers_in, b"")
                        error.http_status = exc.code
                        raise error from cut
        except (OSError, http.client.HTTPException) as exc:
            raise transport_error(method, url, clock.cause(exc)) from exc


def transport_error(method: str, url: str, exc: Exception) -> BoundaryError:
    """The request's failure as a boundary error, a `TransportTimeoutError`
    when the underlying error is a timeout. A `URLError` carries the socket
    error as its `reason`; a timeout during the body read arrives here as
    the `OSError` itself. An SSL read timeout surfaces as an `SSLError`
    whose text says "timed out", so the text is checked too. An
    `HTTPException` (a reply cut short, or one that is not HTTP) is not an
    `OSError` and is never a timeout (issue #1398)."""
    reason = getattr(exc, "reason", exc)
    timed_out = isinstance(reason, TimeoutError) or (
        isinstance(reason, OSError) and "timed out" in str(reason).lower()
    )
    message = f"{method} {safe_url(url)} failed: {failure_text(exc)}"
    if timed_out:
        return TransportTimeoutError(message)
    return BoundaryError(message)


def known_answer(exc: BoundaryError) -> HttpResponse:
    """The answer a cut error body belonged to, with an empty body, for a
    caller that decides on the status. Raises `exc` again when there is
    none: nothing arrived, or a 2xx was cut."""
    if exc.cut_answer is None:
        raise exc
    return exc.cut_answer


def answered(send: Callable[[], HttpResponse]) -> HttpResponse:
    """What `send` returns, or the known answer of an error body cut short.
    A model call uses it so a refused key, a retryable 503 or a missing
    model is read by its status whether or not its body arrived whole. A
    request without an answer, a cut 2xx among them, still raises."""
    try:
        return send()
    except BoundaryError as exc:
        return known_answer(exc)


def failure_text(exc: Exception) -> str:
    """The failure for an error message, which holds no server text: a
    `BadStatusLine` prints the line it could not read, so an `HTTPException`
    is named by its type alone, except `IncompleteRead`, which prints only
    byte counts."""
    if isinstance(exc, http.client.HTTPException) and not isinstance(
        exc, http.client.IncompleteRead | OSError
    ):
        return type(exc).__name__
    return str(exc)


@dataclass(frozen=True)
class StreamWindow:
    """Wall-clock limits for one streamed response, both measured from when
    the request starts: `total_s` for the whole exchange, `first_byte_s`
    (if set) for the first response body byte. Connect, send and the
    response headers share one cutoff at the first-byte deadline (or the
    total, without one); each body read then gets what is left."""

    total_s: float
    first_byte_s: float | None = None

    def wait_s(self, elapsed: float, got_any: bool) -> float:
        total = self.total_s - elapsed
        if got_any or self.first_byte_s is None:
            return total
        return min(total, self.first_byte_s - elapsed)


class StreamingTransport(Transport, Protocol):
    def stream(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        window: StreamWindow,
        max_bytes: int | None = None,
    ) -> HttpResponse: ...


class UrllibStreamingTransport(UrllibTransport):
    """Adds `stream`, which reads the body as it arrives so a stall keeps
    the bytes that did arrive and a silent response fails at its
    first-byte deadline instead of the per-read socket timeout. It uses
    `http.client` directly (no proxy support) because urllib exposes no
    way to change the socket timeout between reads. A `None` body sends no
    body and no `Content-Length` (a GET or DELETE)."""

    def stream(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        window: StreamWindow,
        max_bytes: int | None = None,
    ) -> HttpResponse:
        parts = urlsplit(url)
        if parts.scheme not in self._schemes:
            raise BoundaryError(f"refusing non-allowed URL scheme: {safe_url(url)}")
        check_headers(method, url, headers)
        cap = self._max_bytes if max_bytes is None else min(max_bytes, self._max_bytes)
        stream = _Stream(method, url, window, time.monotonic())
        before_body = window.wait_s(0.0, got_any=False)
        conn = _connection(parts, before_body)
        cutoff = _Cutoff(lambda: conn.sock, before_body)
        resp: http.client.HTTPResponse | None = None
        try:
            with cutoff:
                conn.connect()
                sock = conn.sock
                if cutoff.fired.is_set():
                    # The time went to the name lookup or the connect, when
                    # there was no socket to shut down.
                    raise stream.stalled(b"")
                conn.request(method, _target(parts), body=body, headers=dict(headers))
                resp = conn.getresponse()
            if cutoff.fired.is_set():
                raise stream.stalled(b"", resp.status)
            # getresponse() drops conn.sock when the response will close the
            # connection, so the body cutoffs hold the socket captured above.
            with (
                _Cutoff(lambda: sock, stream.wait_s(got_any=False)) as first,
                _Cutoff(lambda: sock, stream.wait_s(got_any=True)) as total,
            ):
                data = _drain(resp, sock, stream, cap, first, total)
            return HttpResponse(resp.status, dict(resp.getheaders()), data)
        except StreamTimeoutError:
            raise
        except TimeoutError as exc:
            raise stream.stalled(
                b"", resp.status if resp is not None else None
            ) from exc
        except (OSError, http.client.HTTPException) as exc:
            if cutoff.fired.is_set():
                raise stream.stalled(
                    b"", resp.status if resp is not None else None
                ) from exc
            raise BoundaryError(
                f"{method} {safe_url(url)} failed: {failure_text(exc)}"
            ) from exc
        finally:
            conn.close()


class _Cutoff:
    """Shuts a socket down once `after_s` has passed. A socket timeout
    restarts on every blocking call, so on its own it lets a server that
    trickles header or chunk-framing bytes hold the exchange open
    indefinitely; this gives a phase one deadline. `sock_of` is read when
    the timer fires, because before connect there is no socket yet."""

    def __init__(
        self, sock_of: Callable[[], socket.socket | None], after_s: float
    ) -> None:
        self._sock_of = sock_of
        self.fired = threading.Event()
        self._timer = threading.Timer(max(after_s, 0.0), self._cut)
        self._timer.daemon = True

    def __enter__(self) -> Self:
        self._timer.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.cancel()

    def cancel(self) -> None:
        self._timer.cancel()

    def _cut(self) -> None:
        self.fired.set()
        sock = self._sock_of()
        if sock is not None:
            with contextlib.suppress(OSError):  # already closed by the caller
                sock.shutdown(socket.SHUT_RDWR)


class WallClock(_Cutoff):
    """One deadline for a whole exchange, `after_s` from when it is entered;
    None sets none. `watch` ties it to the connection before that connects:
    there is no socket to shut down during the name lookup and the connect,
    so a deadline that passes then ends the exchange right after them, with
    nothing sent."""

    def __init__(self, after_s: float | None) -> None:
        self._conn: http.client.HTTPConnection | None = None
        self._sock: socket.socket | None = None
        self._after_s = after_s
        super().__init__(self._current, after_s or 0.0)

    def __enter__(self) -> Self:
        return self if self._after_s is None else super().__enter__()

    def _current(self) -> socket.socket | None:
        # `getresponse()` drops `conn.sock` when the response will close the
        # connection, so the socket is kept from when it connected.
        return self._sock or (None if self._conn is None else self._conn.sock)

    def watch(self, conn: http.client.HTTPConnection) -> None:
        connect = conn.connect

        def clocked() -> None:
            connect()
            self._sock = conn.sock
            self.check()

        self._conn = conn
        conn.connect = clocked  # type: ignore[method-assign]

    def check(self) -> None:
        """Raise when the deadline has passed. A body without a declared
        length reads as whole when the socket is shut down under it."""
        if self.fired.is_set():
            raise self._timeout()

    def cause(self, exc: Exception) -> Exception:
        """What ended the exchange: the timeout, when `exc` is only what the
        shut-down socket raised."""
        return self._timeout() if self.fired.is_set() else exc

    def _timeout(self) -> TimeoutError:
        return TimeoutError(f"no whole answer within {self._after_s:g}s")


class _ClockedRequest(urllib.request.Request):
    clock: WallClock


class _Clocked(urllib.request.AbstractHTTPHandler):
    """Ties the request's deadline to the connection urllib makes for it."""

    def do_open(self, http_class, req, **http_conn_args):
        def connection(*args, **kwargs):
            conn = http_class(*args, **kwargs)
            req.clock.watch(conn)
            return conn

        return super().do_open(connection, req, **http_conn_args)


class _ClockedHTTP(_Clocked, urllib.request.HTTPHandler):
    pass


class _ClockedHTTPS(_Clocked, urllib.request.HTTPSHandler):
    pass


def _connection(parts: SplitResult, timeout_s: float) -> http.client.HTTPConnection:
    cls = (
        http.client.HTTPSConnection
        if parts.scheme == "https"
        else http.client.HTTPConnection
    )
    return cls(parts.hostname or "", parts.port, timeout=max(timeout_s, 0.001))


def _target(parts: SplitResult) -> str:
    return f"{parts.path or '/'}{'?' + parts.query if parts.query else ''}"


@dataclass(frozen=True)
class _Stream:
    method: str
    url: str
    window: StreamWindow
    started: float

    def wait_s(self, got_any: bool) -> float:
        return self.window.wait_s(time.monotonic() - self.started, got_any)

    def stalled(self, received: bytes, status: int | None = None) -> StreamTimeoutError:
        first = self.window.first_byte_s is not None and not received
        limit = self.window.first_byte_s if first else self.window.total_s
        what = (
            "no response byte"
            if first
            else f"response incomplete after {len(received)} byte(s)"
        )
        return StreamTimeoutError(
            f"{self.method} {safe_url(self.url)}: {what} within {limit:g}s",
            received,
            first_byte=first,
            response_status=status,
        )


def _drain(
    resp: http.client.HTTPResponse,
    sock: socket.socket,
    stream: _Stream,
    cap: int,
    first: _Cutoff,
    total: _Cutoff,
) -> bytes:
    """One `read1` can block on many socket reads (a chunk-size line, a
    trailer), each restarting the socket timeout, so only shutting the
    socket bounds it: `first` at the first-byte deadline until a body byte
    arrives, `total` at the total deadline throughout."""
    received = bytearray()

    def cut() -> bool:
        return first.fired.is_set() or total.fired.is_set()

    while True:
        wait = stream.wait_s(got_any=bool(received))
        if wait <= 0:
            raise stream.stalled(bytes(received), resp.status)
        sock.settimeout(wait)
        try:
            chunk = resp.read1(64 * 1024)
        except TimeoutError as exc:
            raise stream.stalled(bytes(received), resp.status) from exc
        except (OSError, http.client.HTTPException) as exc:
            if cut():
                raise stream.stalled(bytes(received), resp.status) from exc
            raise
        if chunk:
            first.cancel()
        if cut():
            raise stream.stalled(bytes(received + chunk), resp.status)
        if not chunk:
            _require_whole(resp, bytes(received))
            return bytes(received)
        received += chunk
        # The cap applies after every accumulation, including the read
        # that completes a `Connection: close` body.
        if len(received) > cap:
            raise ResponseTooLargeError(
                f"response from {safe_url(stream.url)} exceeded {cap} bytes"
            )
        # `read1` closes the response in the same call that returns its
        # last byte (`HTTPResponse.read1` closes it once `Content-Length`
        # is spent), so the response is over here even though the chunk
        # was not empty; looping again would call `settimeout` on the
        # socket the response has already closed, and raise
        # `[Errno 9] Bad file descriptor`.
        if resp.isclosed():
            return bytes(received)


def read_body(
    resp: http.client.HTTPResponse | urllib.error.HTTPError, cap: int, url: str
) -> bytes:
    """The whole body, at most `cap` bytes of it, or an error: a body the
    server cut short is never returned as a complete one."""
    data: bytes = resp.read(cap + 1)
    if len(data) > cap:
        raise ResponseTooLargeError(
            f"response from {safe_url(url)} exceeded {cap} bytes"
        )
    _require_whole(resp, data)
    return data


def _require_whole(
    resp: http.client.HTTPResponse | urllib.error.HTTPError, data: bytes
) -> None:
    """Refuse a body that ended before its `Content-Length` did: a bounded
    `read` returns the short bytes without an error (a cut chunked body
    raises `IncompleteRead` by itself). `length` is what is still to come;
    `http.client` leaves it None when no length was declared and 0 for an
    answer that has no body (a HEAD, a 204 or a 304)."""
    missing = resp.length
    if missing:
        raise http.client.IncompleteRead(data, missing)
