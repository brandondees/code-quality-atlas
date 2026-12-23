# SPDX-License-Identifier: MIT
"""Offline runners for `--dry-run`: the runner lifecycle, executed here.

`LocalSprites` is a `SpritesApi` whose `exec` runs the runner's one exec
wrapper on this machine instead of inside a Sprite: create, the deny-all
set and its read-back, the memory limit, the ledger and the destroy are
the fake's own records, and every script — git staging, the bridge's tool
calls, the task hold — is run as a real subprocess with `env -i`. Nothing
leaves the machine: there is no network client here, and the policy that
the live path sets and reads back is recorded and verified the same way.
The tests run the same class (`test_bridge`, `test_lens_loop`), so the
dry run exercises exactly the code they do.

`LocalTasks` answers the Tasks API the keepalive's hold exec calls: the
same create/refresh/delete on a unix socket in this process, so a lens
hold runs for real without a Sprite. A dry run binds it under its state
directory and closes it when the review ends.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import threading
from pathlib import Path
from typing import Self

# Matches `setup_command_script`'s literal wrapper (runner.py): `mkdir -p
# <neutral_dir> && cd <neutral_dir> && ...`. The neutral dir is suffixed
# per-runner (`f"{NEUTRAL_DIR}-{name}"`, runner.py:1318) so two runners
# never collide on it directly -- this regex matches the shared
# "atlas-neutral" stem regardless of that suffix, which is what lets
# `_run_detached_launch` recognize a setup-phase payload without the
# `SpritesApi.exec` signature having to carry the run's stage
# explicitly. Checked against the *extracted* payload text
# (`PAYLOAD_RE`'s match), not `exec`'s own `argv[-1]`: that outer text
# is `exec_argv`'s framing (`echo <marker>; { <payload>\n}; ...`), which
# never starts with `mkdir -p` at all (round-2 CodeRabbit finding on
# #1354's first attempt, which checked that outer, unframed text and so
# never matched anything).
_SETUP_SCRIPT_RE = re.compile(
    r"^mkdir -p \S*atlas-neutral\S* && cd \S*atlas-neutral\S* && "
)

from atlas_reviewer.fakes import DETACH_LAUNCH_RE, PAYLOAD_RE, FakeSprites
from atlas_reviewer.ports import BoundaryError, StreamTimeoutError
from atlas_reviewer.runner import (
    DENY_ALL,
    EGRESS_TAG,
    EXIT_MARKER,
    MINIMAL_ENV,
    START_MARKER,
)

REAP_TIMEOUT_S = 5.0
# A detached payload the local runner executes synchronously: the launch
# exec models the API's fire-and-forget, and the payload runs to its own
# completion under this bound, so the polls that follow read a finished
# run instead of sleeping out real intervals on this machine.
LOCAL_DETACHED_BUDGET_S = 900.0

# Serializes setup-phase subprocesses across every `LocalSprites` this
# process spawns (issue #1357): a live review's runners are separate
# Sprite machines, each with its own filesystem, so two runners'
# declared-setup commands (a `pip install` that reinstalls a package
# the fixture pins at a different version than this process's own
# interpreter already has) never collide there. `LocalSprites` stands
# every one of those runners up as a subprocess on THIS one machine
# instead, sharing this process's single real interpreter and its
# site-packages -- so two runners' setup commands running at once (the
# grounding pre-pass and the main lens pool each stage their own) can
# race each other's `pip install`, corrupting the losing side's
# `dist-info` (an `INSTALLER*.tmp` ENOENT). Held in `_run_detached_launch`
# only, not `exec`'s in-band branch: setup commands' budget
# (SETUP_BUDGET_S=930s) always exceeds the gateway window
# (GATEWAY_SAFE_S=90s, runner.py), so `_is_detached` always routes them
# there -- the in-band branch never sees a setup script at all. Scoped
# to setup payloads specifically (via `_SETUP_SCRIPT_RE`), not every
# detached exec: several tests exercise real concurrent lens/pool
# execution through this same class, and serializing those too would
# change their timing, not just their speed. Module-level, not
# per-instance: the grounding pre-pass and the main pool each construct
# their own `LocalSprites`, so an instance attribute would not
# coordinate between them.
_LOCAL_EXEC_LOCK = threading.Lock()


class LocalSprites(FakeSprites):
    """Runs the exec wrapper's argv here and answers with its stdout as
    one stdout frame, the shape the live exec stream has. The exec's
    budget is honored as the subprocess's own timeout, in its own process
    group so no grandchild outlives it; a command that outlives the budget
    raises `StreamTimeoutError`, the same failure a live runner reports,
    not a crash.

    A detached launcher (the runner's long-exec path) is answered the way
    the live API's would be -- at once, with nothing -- but its payload is
    run to completion here, synchronously, its output and exit status in
    the files the polls read. Nothing is left running in the background:
    the local runner has no exec channel to hold open, and a test or dry
    run must not wait out the poll intervals a live Sprite's asynchrony
    needs."""

    def write_file(
        self, name: str, path: str, data: bytes, timeout_s: float | None = None
    ) -> int | None:
        """The fs/write path's local twin: the bytes land on the real file
        the later scripts read (the write endpoint creates parents), beside
        the fake's own record. A write this machine cannot do -- a path
        whose parent is a file, a full disk -- is a `BoundaryError` like
        every other failed call, not a raw OSError."""
        reported = super().write_file(name, path, data)
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError as exc:
            raise BoundaryError(f"local fs/write of {path} failed: {exc}") from exc
        return reported

    def exec(self, name, argv, stdin, timeout_s, first_byte_s=None):
        script = argv[-1]
        if EGRESS_TAG in script:
            # The egress check runs real outbound connects on a live
            # runner; this machine's real network would answer for
            # itself, and no local enforcement exists, so the local
            # runner reports the outcome the deny-all policy produces --
            # every connect attempts and times out -- instead of
            # executing the script.
            self._record("exec", name, script)
            self._note_policy(name)
            return b"\x01" + self._egress_answer(script)
        self._record("exec", name, script)
        self._note_policy(name)
        self.argv_seen.append(tuple(argv))
        self.timeouts_seen.append(timeout_s)
        launch = DETACH_LAUNCH_RE.search(script)
        if launch is not None:
            return self._run_detached_launch(launch.group(1), script)
        try:
            proc = subprocess.Popen(
                list(argv),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            raise BoundaryError(f"local exec could not start: {exc}") from exc
        try:
            stdout, _stderr = proc.communicate(stdin, timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            _kill_process_group(proc)
            received = exc.stdout or b""
            raise StreamTimeoutError(
                f"local exec did not finish within its {timeout_s}s budget",
                received=received,
                first_byte=False,
            ) from exc
        return b"\x01" + stdout

    def _run_detached_launch(self, directory: str, script: str) -> bytes:
        """The launch answered as the live API's is: at once, with
        nothing. The payload it carries is run here to its own
        completion -- output to the directory's `out`, exit status to
        `rc` -- so the polls that follow read a finished run. The
        started-marker is the guard the real script carries: a re-sent
        launch finds the marker and runs nothing, so a second copy of
        the payload cannot start here either."""
        if (Path(directory) / "started").exists():
            return b"\x01" + f"{START_MARKER}\n{EXIT_MARKER}0\n".encode()
        payload = PAYLOAD_RE.search(script)
        command = payload.group(1) if payload is not None else ":"
        # Setup commands always land here, never in `exec`'s in-band
        # branch above: `_is_detached` (runner.py) is unconditionally
        # true for them (SETUP_BUDGET_S=930s > GATEWAY_SAFE_S=90s, fixed
        # constants, not a per-call choice). So this -- not the removed
        # check in `exec` -- is where `_SETUP_SCRIPT_RE` and
        # `_LOCAL_EXEC_LOCK` actually need to apply (round-2 CodeRabbit
        # finding on #1354: the first attempt matched `argv[-1]`, the
        # outer `exec_argv`-framed shell command, which never looks like
        # a setup script at all; this extracted `command` is the raw
        # `setup_command_script()` text itself).
        lock = (
            _LOCAL_EXEC_LOCK
            if _SETUP_SCRIPT_RE.match(command)
            else contextlib.nullcontext()
        )
        try:
            os.makedirs(directory, exist_ok=True)
            with open(f"{directory}/started", "w") as marker:
                marker.write("started\n")
            with open(f"{directory}/out", "wb") as handle, lock:
                result = subprocess.run(
                    ["/bin/sh", "-c", command],
                    check=False,
                    stdin=subprocess.DEVNULL,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    env=dict(item.split("=", 1) for item in MINIMAL_ENV),
                    timeout=LOCAL_DETACHED_BUDGET_S,
                )
        except subprocess.TimeoutExpired as exc:
            raise StreamTimeoutError(
                f"local detached payload did not finish within its "
                f"{LOCAL_DETACHED_BUDGET_S:g}s bound",
                received=exc.stdout or b"",
                first_byte=False,
            ) from exc
        with open(f"{directory}/rc", "w") as status:
            status.write(f"{result.returncode}\n")
        return b"\x01" + f"{START_MARKER}\n{EXIT_MARKER}0\n".encode()

    def _note_policy(self, name: str) -> None:
        """Records whether this exec ran under deny-all (issue #819, D95):
        the order proof's raw material, shared with the fake's own exec."""
        denied = self._get(name).network_rules == list(DENY_ALL)
        self.policy_deny_at_exec.append(denied)
        self.policy_deny_named.append((name, denied))

    def _egress_answer(self, script: str) -> bytes:
        """The egress verdict lines the deny-all policy produces: one
        timed-out connect per target, in script order."""
        found = re.search(r"for t in (.+?); do", script)
        targets = found.group(1).split() if found else ()
        lines = [f"{EGRESS_TAG}:{t}:tried:timeout:0" for t in targets]
        body = "\n".join(lines)
        return f"{body}\n{EXIT_MARKER}0\n".encode()


def _kill_process_group(proc: subprocess.Popen) -> None:
    """Kill the exec's whole process group and reap it. `communicate` left
    the direct child alive; `start_new_session` made it its group's
    leader, so a grandchild `sh` left behind cannot outlive the budget.
    The reap is bounded: something that left the group but kept the
    inherited pipes could otherwise hold this wait past the budget, and
    the caller's own timeout error is the one that matters."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        proc.communicate(timeout=REAP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


class LocalTasks:
    """The Tasks API, on a unix socket, just enough to answer the hold.

    `POST /v1/tasks` creates (`409` when the name exists, which the hold
    refuses), `PUT /v1/tasks/<name>` upserts, `DELETE` deletes (`404`
    counts as already gone). Anything else is `400`. `close` stops the
    server thread and unlinks the socket."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.tasks: dict[str, str] = {}
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        if path.exists():
            path.unlink()
        self._sock.bind(str(path))
        self._sock.listen(16)
        self._sock.settimeout(0.2)
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._serve, name="atlas-tasks", daemon=True
        )

    def __enter__(self) -> Self:
        self.start()
        return self

    def start(self) -> None:
        self._thread.start()

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._stop.set()
        self._sock.close()
        self._thread.join(timeout=5)
        self.path.unlink(missing_ok=True)

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _addr = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            try:
                self._handle(conn)
            finally:
                conn.close()

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(5)
        head, body = _read_request(conn)
        try:
            status = self._apply(head, body)
        except (ValueError, KeyError, UnicodeDecodeError):
            status = 400
        reason = "OK" if status < 300 else "ERR"
        conn.sendall(
            f"HTTP/1.1 {status} {reason}\r\nContent-Length: 0\r\n"
            "Connection: close\r\n\r\n".encode()
        )

    def _apply(self, head: bytes, body: bytes) -> int:
        line = head.split(b"\r\n", 1)[0].decode()
        method, target, _version = line.split(" ", 2)
        with self._lock:
            if method == "POST":
                name = str(json.loads(body)["name"])
                if name in self.tasks:
                    return 409
                self.tasks[name] = body.decode()
                return 201
            name = target.rsplit("/", 1)[-1]
            if method == "PUT":
                self.tasks[name] = body.decode()
                return 200
            if method == "DELETE":
                self.tasks.pop(name, None)
                return 204
        return 400


def _read_request(conn: socket.socket) -> tuple[bytes, bytes]:
    """The head and the exact `Content-Length` body of one request. The
    guest sends the body and closes; a short read is whatever arrived."""
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            return data, b""
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    length = 0
    for field in head.split(b"\r\n"):
        if field.lower().startswith(b"content-length:"):
            length = int(field.split(b":", 1)[1].strip() or 0)
    while len(rest) < length:
        chunk = conn.recv(4096)
        if not chunk:
            break
        rest += chunk
    return head, rest[:length]
