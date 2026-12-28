# SPDX-License-Identifier: MIT
import ast
import contextlib
import io
import json
import socket
import tarfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from atlas_reviewer.domain import (
    Conclusion,
    EvidenceItem,
    Provenance,
    SourceKey,
    SourceKind,
    ToolInfo,
)

# Re-exported, not used here: the hold-exec decoder the tests read hold
# traffic through -- the fake's own module is its one address.
from atlas_reviewer.fakes import hold_call  # noqa: F401
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.lenses import LensLibrary

# Re-exported, not used here: the whole test suite imports LocalSprites from
# this module, and the dry run uses the same class
# (`atlas_reviewer.local_runner`).
from atlas_reviewer.local_runner import LocalSprites  # noqa: F401
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.redact import redact

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "sample-pr"
HEAD = "3f6c1e9b2a7d4c8e0f1a2b3c4d5e6f708192a3b4"
OLD = "9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a291807"
NOW = datetime(2026, 11, 6, 23, 0, tzinfo=UTC)


def ast_with_parse(parse: Callable[..., ast.AST]) -> SimpleNamespace:
    """A stand-in for the `ast` module: every attribute of the real one, with
    `parse` replaced. Patch it in as a module's own `ast` name
    (`monkeypatch.setattr(module, "ast", ast_with_parse(...))`), never
    `monkeypatch.setattr(module.ast, "parse", ...)`: `module.ast` is the
    process-wide `ast` module, and pytest's own failure reporting calls
    `ast.parse` to render a failed assert, so patching it there turns any
    failure inside the test into an INTERNALERROR that aborts the run
    (issue #876)."""
    return SimpleNamespace(**{**vars(ast), "parse": parse})


UNREADABLE_JSON = {
    "nested too deep": "[" * 200_000,
    "a 5,000-digit integer": '{"findings": ' + "1" * 5_000 + "}",
}
"""JSON text `json.loads` refuses with something other than
`JSONDecodeError`: a `RecursionError` and a plain `ValueError` (issue
#1377)."""
UNREADABLE_BODIES = [text.encode() for text in UNREADABLE_JSON.values()]

CUT_REPLIES = {
    "200, chunked, cut": b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n64\r\nhello",
    "garbled status line": b"not http at all\r\n\r\n",
    "503, chunked, cut": (
        b"HTTP/1.1 503 Busy\r\nTransfer-Encoding: chunked\r\n\r\n64\r\nhello"
    ),
    "200, length 100, 5 sent": b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhello",
    "404, length 100, 5 sent": (
        b"HTTP/1.1 404 Not Found\r\nContent-Length: 100\r\n\r\nhello"
    ),
}
"""Answers a dropped connection leaves behind (issue #1398), by name."""


@contextlib.contextmanager
def raw_server(reply: bytes, *, stall: bool = False) -> Iterator[int]:
    """A loopback server that answers every connection with exactly these
    bytes and closes it, or with `stall` keeps it open and silent. Yields
    its port."""
    done = threading.Event()
    listener = socket.create_server(("127.0.0.1", 0))

    def answer(conn: socket.socket) -> None:
        with conn, contextlib.suppress(OSError):
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(65536)
            conn.sendall(reply)
            if stall:
                done.wait(10)
            # Ends the reply without a reset the client could see first.
            conn.shutdown(socket.SHUT_WR)

    def serve() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            if done.is_set():
                conn.close()
                return
            threading.Thread(target=answer, args=(conn,), daemon=True).start()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    port: int = listener.getsockname()[1]
    try:
        yield port
    finally:
        done.set()
        with contextlib.suppress(OSError):
            # Wakes the accept; closing the listener alone does not.
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        thread.join(5)
        listener.close()


def cut_answer(status: int, headers: dict[str, str] | None = None) -> BoundaryError:
    """The error a transport raises for a non-2xx answer whose body was cut."""
    error = BoundaryError(f"POST failed: IncompleteRead ({status})")
    error.cut_answer = HttpResponse(status, headers or {}, b"")
    error.http_status = status
    return error


def source_tarball(files: dict[str, bytes] | None = None, top: str = "src") -> bytes:
    """A real gzip tar with one top-level directory, as GitHub serves: every
    directory is an entry, listed before what is in it."""
    buf = io.BytesIO()
    made: set[str] = set()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for path, data in (files or {"app.py": b"print('ok')\n"}).items():
            full = f"{top}/{path}"
            for parent in reversed(list(PurePosixPath(full).parents)[:-1]):
                if str(parent) not in made:
                    made.add(str(parent))
                    info = tarfile.TarInfo(str(parent))
                    info.type, info.mode = tarfile.DIRTYPE, 0o755
                    tf.addfile(info)
            info = tarfile.TarInfo(full)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


SOURCE_TARBALL = source_tarball()


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.t = start

    def now(self) -> datetime:
        return NOW + timedelta(seconds=self.t)

    def monotonic(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def item(
    name: str = "gate",
    sha: str = HEAD,
    kind: SourceKind = SourceKind.CHECK_RUN,
    conclusion: Conclusion = Conclusion.SUCCESS,
) -> EvidenceItem:
    return EvidenceItem(
        head_sha=sha,
        provenance=Provenance(SourceKey(kind, name), f"{kind.value}:{name}"),
        tool=ToolInfo("github-actions", "unreported"),
        fetched_at=NOW,
        conclusion=conclusion,
        detail=redact(""),
    )


@dataclass
class CallbackRule:
    """An exec rule whose answer runs arbitrary test code (e.g. advancing a clock)."""

    match: str
    callback: object
    stdout: str = ""
    exit_code: int = 0

    def handler(self, script, stdin):
        self.callback()
        return self.stdout, self.exit_code


def fake_token(prefix: str, length: int = 36) -> str:
    """Token-shaped strings are built at runtime so no literal one is committed."""
    return prefix + ("Ab1" * length)[:length]


class Recorder:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.requests.append((method, url, dict(headers), body, timeout_s, max_bytes))
        return self.responses.pop(0)

    def stream(self, method, url, headers, body, window, max_bytes=None):
        self.requests.append((method, url, dict(headers), body, window, max_bytes))
        return self.responses.pop(0)


def ok(payload=None, status=200, body=None, headers=None):
    raw = (
        body
        if body is not None
        else json.dumps(payload if payload is not None else {}).encode()
    )
    return HttpResponse(status, headers or {}, raw)


class StubLibrary(LensLibrary):
    """A lens bundle held in memory: lens name to body."""

    def __init__(self, bodies: dict[str, str]) -> None:
        self._bodies = bodies

    def names(self) -> frozenset[str]:
        return frozenset(self._bodies)

    def body(self, name: str) -> str | None:
        return self._bodies.get(name)

    def concern(self, name: str) -> str | None:
        """The test body's first line under its heading, or None -- the
        same rule the real library reads concerns by, so a scenario can
        shape what the coordinator's decision turn shows."""
        body = self._bodies.get(name)
        if body is None:
            return None
        lines = body.splitlines()
        for index, line in enumerate(lines):
            if line.startswith("# "):
                for follow in lines[index + 1 :]:
                    if follow.strip():
                        return follow.strip()
                break
        return None


def small_bundle(*extra: str, chars: int = 100) -> StubLibrary:
    """Every critical-tier lens and each of `extra`, `chars` characters each,
    so the picker always has room to add a lens."""
    from atlas_reviewer.picker import CRITICAL_TIER

    return StubLibrary({n: n[0] * chars for n in (*CRITICAL_TIER, *extra)})


def entrypoint_with_bare_id(text: str) -> str:
    """`text` with the entrypoint's absolute ``/usr/bin/id -u`` call
    rewritten to a PATH-resolved ``id -u``, for the tests that put a
    non-root-reporting stub `id` on PATH (#994). The anchor assert is
    the rewrite's own tripwire: if the script's wording drifts, the
    rewrite would silently do nothing and leave the absolute call in
    place, so a root-run test would take the `setpriv` branch again."""
    anchor = "/usr/bin/id -u"
    assert anchor in text, (
        "docker-entrypoint.sh no longer calls /usr/bin/id -u; the stub-id "
        "rewrite would silently do nothing"
    )
    return text.replace(anchor, "id -u")


def write_stub_id(bin_dir: Path) -> Path:
    """An executable `id` in `bin_dir` that prints 1000 whatever its
    arguments: the non-root-reporting stub the entrypoint tests put
    first on PATH beside `entrypoint_with_bare_id`'s rewrite (#994).
    Returns the stub's path."""
    stub = bin_dir / "id"
    stub.write_text("#!/bin/sh\necho 1000\n", encoding="utf-8")
    stub.chmod(0o755)
    return stub
