# SPDX-License-Identifier: MIT
"""The Sprite task hold's primitives: one named task on the in-Sprite
management socket that holds a Sprite awake.

A Sprite pauses after about 30 seconds without activity, and a quiet exec
is not activity (Fly, Keeping a Sprite Running,
https://docs.fly.io/sprites/keeping-sprites-running, and the 2026-05-08
support note that an exec with no TTY output goes idle). The hold is a
task on the in-Sprite socket `/.sprite/api.sock` (virtual host `sprite`):
create it before the quiet stretch starts, refresh it every 60 seconds
with a 5-minute expiry, and delete it on the way out. The maximum task
lifetime is one hour, so the short expiry is what limits a forgotten
hold. There is no public fork API (Fly support, 2026-11-06); nothing
here snapshots or restores.

This module sits below `runner` and `keepalive` so both can hold a
Sprite: `keepalive` holds one for the length of a lens, and the runner
holds one for each detached exec it launches (`_exec_detached`), whose
polls are quiet execs a Sprite would otherwise pause through. `keepalive`
imports `runner`, so the primitives cannot live there.

Every hold call is one exec of `hold_script` inside the Sprite (the
guest does not have this package), each with its own 15-second budget;
the guest socket call itself times out after 10 seconds, so a stuck
hold cannot hold the runner's exec lock until the 5-minute task expires.
"""

from __future__ import annotations

import base64
import inspect
import json
import re
import shlex
import socket
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from urllib.parse import quote

from atlas_reviewer.ports import (
    BoundaryError,
    RateLimitedError,
    StreamTimeoutError,
    TransportTimeoutError,
)

if TYPE_CHECKING:
    from atlas_reviewer.runner import Session

SOCKET_PATH = "/.sprite/api.sock"
# The first line every `hold_script` exec carries: the marker the fake
# and the tests classify hold traffic by, before any decoding.
HOLD_SCRIPT_TAG = "# atlas-task-hold"
HOST = "sprite"
EXPIRE = "5m"
REFRESH_S = 60.0
# How long a detached exec's hold may go without a landed refresh before a
# failed one fails the exec (D1315): half the expiry, so the hold cannot
# have lapsed and two more attempts still fit inside it.
HOLD_REFRESH_GRACE_S = 150.0
# Short enough that a stuck refresh, even while it holds the exec lock,
# ends well inside the 5-minute expiry (the refresh itself is every 60s).
HOLD_BUDGET_S = 15.0
JOIN_S = 20.0
_LENS_NAME = re.compile(r"atlas-lens-[a-z0-9-]{1,48}\Z")
_EXEC_NAME = re.compile(r"atlas-exec-[a-z0-9-]{1,48}\Z")
# Either hold's name shape: the target builder takes both.
_NAME = re.compile(r"atlas-(?:lens|exec)-[a-z0-9-]{1,48}\Z")
# The HTTP status a guest hold error's own text names (`exchange` raises
# "sprite task socket POST returned HTTP <n>"), lifted onto the
# BoundaryError so the failure telemetry records it as `http_status`.
_GUEST_HTTP_RE = re.compile(r"HTTP (\d{3})")


class TaskClient(Protocol):
    """One named hold. `create` and `refresh` fail closed; `delete` is
    safe to call once the hold is already gone."""

    def create(self, name: str) -> None: ...

    def refresh(self, name: str) -> None: ...

    def delete(self, name: str) -> None: ...


def task_name(digest: str) -> str:
    """`atlas-lens-` plus a hex digest. One hold per review commit."""
    name = f"atlas-lens-{digest}"
    if _LENS_NAME.fullmatch(name) is None:
        raise BoundaryError("refusing a task name that is not atlas-lens-<hex>")
    return name


def exec_task_name(digest: str) -> str:
    """`atlas-exec-` plus a hex digest. One hold per detached exec."""
    name = f"atlas-exec-{digest}"
    if _EXEC_NAME.fullmatch(name) is None:
        raise BoundaryError("refusing a task name that is not atlas-exec-<hex>")
    return name


def exchange(socket_path: str, method: str, target: str, body: str) -> None:
    """One HTTP/1.1 request on the Sprite management socket.

    Create and refresh must answer 200, 201 or 204. A 404 is success only
    for delete, which means the hold is already gone; a refresh that gets
    404 has not renewed the task. The socket call times out after 10
    seconds, and only the status line is read (at most 512 bytes). A bad
    status or a socket error raises `RuntimeError` or `OSError`. This
    function is copied into the guest script, so it uses only the standard
    library and does not refer to names outside itself."""
    payload = body.encode()
    request = (
        f"{method} {target} HTTP/1.1\r\n"
        "Host: sprite\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "Connection: close\r\n"
        "\r\n"
    ).encode() + payload
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(10)
        sock.connect(socket_path)
        sock.sendall(request)
        data = bytearray()
        while b"\r\n" not in data and len(data) < 512:
            chunk = sock.recv(min(256, 512 - len(data)))
            if not chunk:
                break
            data += chunk
    finally:
        sock.close()
    line = bytes(data).split(b"\r\n", 1)[0]
    parts = line.split()
    if len(parts) < 2 or not parts[1].isdigit():  # noqa: CQA006 -- bytes.isdigit is ASCII-only
        raise RuntimeError(f"sprite task socket {method} returned no status")
    status = int(parts[1])
    allowed = {200, 201, 204, 404} if method == "DELETE" else {200, 201, 204}
    if status not in allowed:
        raise RuntimeError(f"sprite task socket {method} returned HTTP {status}")


def _checked(socket_path: str, method: str, target: str, body: str) -> None:
    try:
        exchange(socket_path, method, target, body)
    except (RuntimeError, OSError) as exc:
        raise HoldRefusedError(str(exc)) from exc


def hold_script(socket_path: str, method: str, target: str, body: str) -> str:
    """A self-contained script the controller execs inside the Sprite. The
    guest does not have this package, so the script carries `exchange`."""
    program = (
        "import socket\n"
        + inspect.getsource(exchange)
        + "\n"
        + f"exchange({socket_path!r}, {method!r}, {target!r}, {body!r})\n"
    )
    encoded = base64.b64encode(program.encode()).decode()
    return (
        HOLD_SCRIPT_TAG + "\n"
        "/usr/bin/python3 -c "
        + shlex.quote("import base64,sys; exec(base64.b64decode(sys.argv[1]))")
        + " "
        + shlex.quote(encoded)
        + "\n"
    )


class HoldRefusedError(BoundaryError):
    """The guest answered a hold call, and the answer was no."""


def missed(exc: BaseException) -> bool:
    """Whether a refresh was lost on its way rather than refused by the
    guest: nothing answered it, or the control plane failed or throttled
    the exec that carries it (#1514). A 5xx and a dead connection arrive as
    the plain `BoundaryError`; any other 4xx is an answer, and so is a body
    that says a retry will not help (`retryable: false`)."""
    if isinstance(exc, BoundaryError) and exc.retryable is False:
        return False
    return (
        unanswered(exc)
        or isinstance(exc, RateLimitedError)
        or type(exc) is BoundaryError
    )


def unanswered(exc: BaseException) -> bool:
    """Whether a hold call timed out without a verdict: a transport
    timeout, or a stalled stream whose status line did not already refuse
    the request (a 4xx other than 429 is an answer, D1316 follow-up)."""
    if isinstance(exc, StreamTimeoutError):
        return not exc.refused
    return isinstance(exc, TransportTimeoutError)


def create_hold(client: TaskClient, name: str) -> None:
    """The hold's create, with one fallback (D1316): a create whose answer
    never came back (a silent or timed-out exec) may have landed, and
    sending it again would meet a 409 for its own name, so the retry is
    the Tasks API's upsert (the PUT of a refresh), which makes the hold
    either way. A failure of both raises the create's own error."""
    try:
        client.create(name)
    except (StreamTimeoutError, TransportTimeoutError) as exc:
        if not unanswered(exc):
            raise
        # Only a create nothing answered: a refusal (an HTTP status) is
        # final and is not upserted past.
        try:
            client.refresh(name)
        except BoundaryError:
            raise exc from None


def _check_name(name: str) -> None:
    if _NAME.fullmatch(name) is None:
        raise BoundaryError(
            "refusing a task name that is not atlas-lens-<hex> or atlas-exec-<hex>"
        )


def _target(name: str, method: str) -> str:
    _check_name(name)
    if method == "POST":
        return "/v1/tasks"
    return "/v1/tasks/" + quote(name, safe="")


def _payload(name: str, method: str) -> str:
    if method == "DELETE":
        return ""
    fields = {"expire": EXPIRE}
    if method == "POST":
        fields = {"name": name, "expire": EXPIRE}
    return json.dumps(fields)


@dataclass
class SocketTaskClient:
    """Talks to a management socket directly. Tests point it at a fake
    socket; a process inside a Sprite would use `/.sprite/api.sock`."""

    socket_path: str = SOCKET_PATH

    def create(self, name: str) -> None:
        _checked(
            self.socket_path, "POST", _target(name, "POST"), _payload(name, "POST")
        )

    def refresh(self, name: str) -> None:
        _checked(self.socket_path, "PUT", _target(name, "PUT"), _payload(name, "PUT"))

    def delete(self, name: str) -> None:
        _checked(
            self.socket_path,
            "DELETE",
            _target(name, "DELETE"),
            _payload(name, "DELETE"),
        )


@dataclass
class ExecTaskClient:
    """The controller-side client: each call is one exec of `hold_script`."""

    session: Session
    socket_path: str = SOCKET_PATH

    def create(self, name: str) -> None:
        self._run("POST", name)

    def refresh(self, name: str) -> None:
        self._run("PUT", name)

    def delete(self, name: str) -> None:
        self._run("DELETE", name)

    def _run(self, method: str, name: str) -> None:
        code, text = self.session.exec(
            "task hold",
            hold_script(
                self.socket_path, method, _target(name, method), _payload(name, method)
            ),
            stage="keepalive",
            budget_s=HOLD_BUDGET_S,
        )
        if code != 0:
            # The guest's own answer, sanitized (control bytes and ANSI
            # escapes collapsed to spaces, as `runner.guest_text` treats
            # runner output) and capped: this tail is what a hold failure
            # carries to the telemetry and the trace -- never to a post.
            # The END of the output: a guest traceback's head is only the
            # launcher's own frames, and the exception line that names the
            # status comes last (D1315).
            tail = re.sub(r"[^\x20-\x7e]+", " ", text).strip()[-200:]
            detail = f": {tail}" if tail else ""
            error = HoldRefusedError(
                f"sprite task hold {method} failed (exit {code}){detail}"
            )
            status = _GUEST_HTTP_RE.search(tail)
            if status is not None:
                error.http_status = int(status.group(1))
            raise error
