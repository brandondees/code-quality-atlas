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

import ast
import base64
import binascii
import inspect
import json
import re
import shlex
import socket
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from urllib.parse import quote

from atlas_reviewer.ports import BoundaryError

if TYPE_CHECKING:
    from atlas_reviewer.runner import Session

SOCKET_PATH = "/.sprite/api.sock"
HOST = "sprite"
EXPIRE = "5m"
REFRESH_S = 60.0
# Short enough that a stuck refresh, even while it holds the exec lock,
# ends well inside the 5-minute expiry (the refresh itself is every 60s).
HOLD_BUDGET_S = 15.0
JOIN_S = 20.0
_LENS_NAME = re.compile(r"atlas-lens-[a-z0-9-]{1,48}\Z")
_EXEC_NAME = re.compile(r"atlas-exec-[a-z0-9-]{1,48}\Z")
# Either hold's name shape: the target builder takes both.
_NAME = re.compile(r"atlas-(?:lens|exec)-[a-z0-9-]{1,48}\Z")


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
    if len(parts) < 2 or not parts[1].isdigit():
        raise RuntimeError(f"sprite task socket {method} returned no status")
    status = int(parts[1])
    allowed = {200, 201, 204, 404} if method == "DELETE" else {200, 201, 204}
    if status not in allowed:
        raise RuntimeError(f"sprite task socket {method} returned HTTP {status}")


def _checked(socket_path: str, method: str, target: str, body: str) -> None:
    try:
        exchange(socket_path, method, target, body)
    except (RuntimeError, OSError) as exc:
        raise BoundaryError(str(exc)) from exc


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
        "# atlas-task-hold\n"
        "/usr/bin/python3 -c "
        + shlex.quote("import base64,sys; exec(base64.b64decode(sys.argv[1]))")
        + " "
        + shlex.quote(encoded)
        + "\n"
    )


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
            tail = " ".join(text.split())[:200]
            detail = f": {tail}" if tail else ""
            raise BoundaryError(
                f"sprite task hold {method} failed (exit {code}){detail}"
            )


def hold_call(script: str) -> tuple[str, str] | None:
    """The `(method, name)` one `hold_script` exec carries, decoded from
    the script's own embedded program; None when the script is not a
    hold exec. The guest runs this script without this package, so the
    name it acts on is only readable by decoding it back -- what the
    fake and the tests do to assert on hold traffic they cannot see a
    socket behind."""
    for line in script.splitlines():
        if "-c " not in line or "base64" not in line:
            continue
        try:
            tokens = shlex.split(line)
        except ValueError:
            return None
        marker = tokens.index("-c") if "-c" in tokens else -1
        if marker < 0 or marker + 2 >= len(tokens):
            continue
        try:
            program = base64.b64decode(tokens[marker + 2]).decode()
        except (binascii.Error, UnicodeDecodeError):
            return None
        call = re.search(r"^exchange\((.*)\)\s*\Z", program, re.DOTALL | re.MULTILINE)
        if call is None:
            return None
        try:
            _socket_path, method, target, body = ast.literal_eval(f"({call.group(1)})")
        except (SyntaxError, ValueError):
            return None
        if method == "POST":
            # The create's name rides the body (`{"name": ...}`), not the
            # target, which is the collection's own `/v1/tasks`.
            try:
                name = str(json.loads(body)["name"])
            except (json.JSONDecodeError, KeyError, TypeError):
                return None
        else:
            name = target.rsplit("/", 1)[-1]
        return method, name
    return None
