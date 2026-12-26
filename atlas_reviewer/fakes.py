# SPDX-License-Identifier: MIT
"""In-memory stand-ins for the Sprites API, the runner ledger, a GitHub
token source, and an agentic lens model.

Used by the test suite and by `--dry-run`; none ever touches a real API.
`FakeSprites` records every control-plane call in order so a caller can
assert on lifecycle (policy before exec, destroy always), and answers the
runner's tool-availability probe from its `installed` set and its
interpreter resolution from `pythons`.
"""

from __future__ import annotations

import ast
import base64
import binascii
import hashlib
import json
import re
import shlex
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from atlas_reviewer.bridge_staging import COLLECT_TAG
from atlas_reviewer.delta import DECISION_TARGET_PREFIX
from atlas_reviewer.interpreter import PYENV_VERSIONS, PYTHON_TAG
from atlas_reviewer.lens_loop import FinalReply, ModelTurn, TurnRequest, UserText
from atlas_reviewer.ports import BoundaryError, Json, NotFoundError, RefusedError
from atlas_reviewer.runner import (
    DENY_ALL,
    DETACHED_LONG_POLL_TAG,
    DETACHED_NOT_STARTED_TAG,
    DETACHED_RC_TAG,
    DETACHED_WAIT_TAG,
    EXIT_MARKER,
    EXIT_NOT_FOUND,
    HOLD_SOCKET_TAG,
    PROBE_TAG,
    START_MARKER,
)
from atlas_reviewer.sprite_hold import HOLD_SCRIPT_TAG
from atlas_reviewer.synthesis import MERGE_TARGET_PREFIX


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


_HANG_LIMIT_S = 10.0
_FEED_RE = re.compile(r"head -c (\d+) \| \{ ")
# An upload exec's script inside its wrapper (`_upload`'s shape): one
# `cat >` or `cat >>` and the trailing `wc -c <` confirmation, last before
# the wrapper's closing brace. Only this exact shape is modeled as a file
# write; a `wc -c` embedded anywhere else in a script keeps falling
# through to `_answer`. The path captures are delimiter-bounded, not
# `\S+`: the builder quotes the path (`shlex.quote`), so a path with a
# space arrives as one escaped-space token and `\S+` would cut it.
# The shell token the builders put a path in: `shlex.quote` leaves a
# safe path bare and single-quotes one with spaces, so the fake's
# captures match exactly that shape and nothing greedier.
_TOKEN_SRC = r"(?:'[^']*'|\S+)"
_TOKEN = "(" + _TOKEN_SRC + ")"

_UPLOAD_RE = re.compile(
    "cat (>{1,2}) " + _TOKEN + r"(?: && wc -c < " + _TOKEN + r")?\n\}"
)
# A retry's re-sync upload (`_carry_chunk`'s retry shape, issue #913): the
# file is rewritten back to a confirmed byte count from itself, then the
# chunk re-appended, then the total re-counted. Modeled before `_UPLOAD_RE`,
# whose `cat >> ... wc -c` tail it also contains.
_RESYNC_RE = re.compile(
    r"head -c (\d+) " + _TOKEN + " > " + _TOKEN + " && cat \\3 > \\2 && rm -f \\3"
    r" && cat (>{1,2}) \2 && wc -c < \2\n\}"
)
# The same retry when nothing was confirmed yet: the target is removed
# and recreated whole by the `cat >`.
_RESYNC_EMPTY_RE = re.compile(
    "rm -f " + _TOKEN + r" && cat (>{1,2}) \1 && wc -c < \1\n\}"
)
# A read-back exec, answered from the same file model. The pattern is
# searched, so it matches any script that has `wc -c < path` last before
# the wrapper's closing brace, whatever comes before it; `_file_answer`
# tries it only after the re-sync, upload, guarded-read and digest shapes.
_WC_READ_RE = re.compile("wc -c < " + _TOKEN + r"\n\}")
# The settle gate's guarded read-back (`_received_total`): the
# script maps an absent file to zero itself.
_RECEIVED_RE = re.compile(
    r"if \[ -e " + _TOKEN + r" \]; then wc -c < \1; else echo 0; fi\n\}"
)
# A bare `rm -f <path>` exec (the unpack's post-verdict archive removal):
# the file leaves the fake's model the way it leaves the guest; the
# builder quotes the path, so the capture is the quoted token shape.
_RM_RE = re.compile("\\{ rm -f " + _TOKEN + r"\n\}")
# The upload gate's digest read-back: a bare `sha256sum <path>` answered
# from the same file model. The path is the sha256sum argument's only
# argument, quoted like the others; the token-shaped capture is what
# lets a quoted path survive it.
_SHA256_RE = re.compile("sha256sum " + _TOKEN + r"(?:\n\}|$)")


def _guest_path(token: str) -> str:
    """The file-model key a script token names: the builder quotes paths
    with `shlex.quote`, so the fake unquotes the capture before it looks
    the file up -- the write endpoint was handed the raw path."""
    parts = shlex.split(token)
    return parts[0] if parts else token


# A detached run's launcher (`_detached_launch_script`): the tag comment
# names the run's directory; the payload between the markers is the
# script the background copy will run, answered by the same `_answer`
# the in-band execs get. The poll's tag names the same directory. These
# are public because the local runner parses the same scripts the fake
# answers.
DETACH_LAUNCH_RE = re.compile(rf"# {re.escape('atlas-detach-launch')} (\S+)")
DETACH_POLL_RE = re.compile(rf"# {re.escape('atlas-detach-poll')} (\S+)")
PAYLOAD_RE = re.compile(r"# atlas-payload-begin\n(.*)\n# atlas-payload-end", re.DOTALL)
PYENV_PYTHON = f"{PYENV_VERSIONS}/3.13.7/bin/python3"


def _upload_answer(
    sprite: _Sprite, upload: re.Match[str], stdin: bytes
) -> tuple[str, int]:
    """The runner-side model of an upload exec: the fed body lands on the
    file whole -- `cat >` truncates, `cat >>` appends -- and the trailing
    `wc -c <` reports the file's size, so a chunked upload's per-chunk
    confirmation reads the running total."""
    path = _guest_path(upload.group(2))
    if upload.group(1) == ">>":
        sprite.files[path] = sprite.files.get(path, b"") + stdin
    else:
        sprite.files[path] = stdin
    if upload.group(3) is not None:
        return str(len(sprite.files[path])), 0
    return "", 0


def _resync_answer(
    sprite: _Sprite, count: int, path: str, redirect: str, stdin: bytes
) -> tuple[str, int]:
    """The runner-side model of a retry's re-sync upload: the file is
    rewritten back to its first `count` bytes (the last confirmed total),
    then the re-sent chunk lands on it -- `cat >` truncates, `cat >>`
    appends -- and the trailing `wc -c <` reports the size."""
    kept = sprite.files.get(path, b"")[:count]
    sprite.files[path] = stdin if redirect == ">" else kept + stdin
    return str(len(sprite.files[path])), 0


def _resync_empty_answer(sprite: _Sprite, path: str, stdin: bytes) -> tuple[str, int]:
    """The retry when nothing was confirmed yet: `rm -f` then `cat >`
    recreates the file whole from the re-sent chunk."""
    sprite.files[path] = stdin
    return str(len(stdin)), 0


@dataclass(frozen=True)
class ExecRule:
    """Answer any exec whose script contains `match`."""

    match: str
    stdout: str
    exit_code: int

    def handler(self, _script: str, _stdin: bytes) -> tuple[str, int]:
        return self.stdout, self.exit_code


@dataclass
class _Sprite:
    network_rules: list[Json] = field(default_factory=list)
    memory_mb: int | None = None
    destroyed: threading.Event = field(default_factory=threading.Event)
    files: dict[str, bytes] = field(default_factory=dict)
    # The fork flow's base operation's snapshots: checkpoint id to the
    # disk contents the Sprite held when the checkpoint was taken, so a
    # fork copies the checkpoint-time files, not whatever the source
    # holds when the fork runs.
    checkpoints: dict[str, dict[str, bytes]] = field(default_factory=dict)
    # A detached run per directory: the payload script it will run and
    # the polls that must pass before it answers done.
    detached: dict[str, tuple[str, int]] = field(default_factory=dict)
    # Live hold tasks per name, each counting down the execs it survives
    # without a refresh (the freeze model's expiry stand-in).
    holds: dict[str, int] = field(default_factory=dict)


@dataclass
class FakeSprites:
    """`installed=None` reports every probed binary present; `pythons` are
    the `(path, version)` pairs the interpreter resolution reports, verbatim
    (so a test can report a path the runner must refuse)."""

    rules: Sequence[ExecRule] = ()
    installed: frozenset[str] | None = None
    pythons: tuple[tuple[str, str], ...] = ((PYENV_PYTHON, "3.13.7"),)
    fail_on: Mapping[str, BoundaryError] = field(default_factory=dict)
    policy_read_back: Json | None = None
    hang_on: str | None = None
    # Exit status of an `atlas-task-hold` exec. Tests set this to inject a
    # keepalive failure; the default is a hold that succeeds.
    hold_exit: int = 0
    # Exit status for the hold's DELETE alone: the create and the refresh
    # stay successful while the release is refused, so a test can pin the
    # best-effort delete's contract -- the outcome unchanged, the failed
    # release recorded.
    hold_delete_exit: int = 0
    # Whether the fake's guests answer the runner's once-per-run Tasks
    # socket probe with the socket present. False models an image whose
    # guests carry no socket, the runner's long-poll fallback's trigger.
    hold_socket_present: bool = True
    # The freeze model (the 2026-12-04 setup stall): a detached command's
    # background copy advances only while the Sprite is awake -- a long
    # poll in flight or a live hold task -- because a Sprite pauses
    # without activity and a quiet exec is not one. The default fake runs
    # background work eagerly whatever else happens; this mode is the
    # regression net the hold fix needs, and the old unheld detached
    # shape fails against it.
    freeze_when_idle: bool = False
    # How many execs a hold lives without a refresh in freeze mode -- the
    # fake's stand-in for the task's 5-minute expiry against the
    # 60-second refresh cadence.
    hold_ttl_execs: int = 40
    delete_takes_effect: bool = True
    # How many polls of a detached run pass before it answers done; the
    # default answers on the first poll.
    detached_polls: int = 0
    calls: list[tuple[str, ...]] = field(default_factory=list)
    stdin_seen: list[bytes] = field(default_factory=list)
    timeouts_seen: list[float] = field(default_factory=list)
    first_bytes_seen: list[float | None] = field(default_factory=list)
    argv_seen: list[tuple[str, ...]] = field(default_factory=list)
    policies_sent: list[tuple[str, list[Json]]] = field(default_factory=list)
    # Per exec, whether the sprite's network policy was exactly deny-all
    # when the exec ran (issue #819, D95): the order proof's raw
    # material -- setup execs answer False, every exec after the flip
    # answers True. The named twin pairs each entry with the runner it
    # belongs to, appended atomically with it, so interleaved runners'
    # execs can be checked per runner.
    policy_deny_at_exec: list[bool] = field(default_factory=list)
    policy_deny_named: list[tuple[str, bool]] = field(default_factory=list)
    _sprites: dict[str, _Sprite] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_script(cls, script: Mapping[str, Any]) -> FakeSprites:
        """`{"installed": [...], "exec": [{"match", "stdout", "exit_code"}]}`"""
        installed = script.get("installed")
        return cls(
            rules=tuple(
                ExecRule(e["match"], e["stdout"], int(e["exit_code"]))
                for e in script.get("exec", ())
            ),
            installed=None if installed is None else frozenset(installed),
        )

    def live_names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._sprites)

    def _record(self, *call: str) -> None:
        with self._lock:
            self.calls.append(call)
        failure = self.fail_on.get(call[0])
        if failure is not None:
            raise failure

    def _get(self, name: str) -> _Sprite:
        with self._lock:
            sprite = self._sprites.get(name)
        if sprite is None:
            raise NotFoundError(f"sprite {name} not found")
        return sprite

    def create(self, name: str) -> None:
        self._record("create", name)
        with self._lock:
            if name in self._sprites:
                raise RefusedError(f"Sprites HTTP 409: sprite {name} already exists")
            self._sprites[name] = _Sprite()

    def set_network_policy(self, name: str, rules: Sequence[Json]) -> None:
        self._record("set_network_policy", name)
        sent: list[Json] = [dict(r) for r in rules]
        self.policies_sent.append((name, sent))
        self._get(name).network_rules = sent

    def get_network_policy(self, name: str) -> Json:
        self._record("get_network_policy", name)
        sprite = self._get(name)
        if self.policy_read_back is not None:
            return self.policy_read_back
        return {"rules": list(sprite.network_rules)}

    def set_memory_limit(self, name: str, limit_mb: int) -> None:
        self._record("set_memory_limit", name)
        self._get(name).memory_mb = limit_mb

    def exec(
        self,
        name: str,
        argv: Sequence[str],
        stdin: bytes,
        timeout_s: float,
        first_byte_s: float | None = None,
    ) -> bytes:
        script = argv[-1]
        self._record("exec", name, script)
        sprite = self._get(name)
        denied = sprite.network_rules == list(DENY_ALL)
        self.policy_deny_at_exec.append(denied)
        self.policy_deny_named.append((name, denied))
        self.stdin_seen.append(stdin)
        self.timeouts_seen.append(timeout_s)
        self.first_bytes_seen.append(first_byte_s)
        self.argv_seen.append(tuple(argv))
        if self.hang_on is not None and self.hang_on in script:
            # Ignores timeout_s on purpose: models a stuck exec that only
            # destroying the Sprite can end.
            if not sprite.destroyed.wait(_HANG_LIMIT_S):
                raise BoundaryError("fake hang limit reached; nothing destroyed it")
            raise BoundaryError("exec connection closed")
        if self.freeze_when_idle:
            self._expire_holds(sprite)
        hold = (
            hold_call(script)
            if self.freeze_when_idle and HOLD_SCRIPT_TAG in script
            else None
        )
        detached = None if hold is not None else self._detached_answer(sprite, script)
        if hold is not None:
            stdout, code = self._hold_answer(sprite, hold)
        elif detached is not None:
            stdout, code = detached
        elif (filed := self._file_answer(sprite, script, stdin)) is not None:
            stdout, code = filed
        else:
            stdout, code = self._answer(script, _fed(script, stdin))
        start = f"{START_MARKER}\n" if START_MARKER in script else ""
        return b"\x01" + f"{start}{stdout}\n{EXIT_MARKER}{code}\n".encode()

    def _file_answer(
        self, sprite: _Sprite, script: str, stdin: bytes
    ) -> tuple[str, int] | None:
        """The file-model answers the exec chain runs before its rules:
        the upload shapes, the read-backs, the digest read-back and the
        removal, all against the same `sprite.files` model -- or None
        when the script names none of them."""
        if (resync := _RESYNC_RE.search(script)) is not None:
            return _resync_answer(
                sprite,
                int(resync.group(1)),
                _guest_path(resync.group(2)),
                resync.group(4),
                stdin,
            )
        if (resync_empty := _RESYNC_EMPTY_RE.search(script)) is not None:
            return _resync_empty_answer(
                sprite, _guest_path(resync_empty.group(1)), stdin
            )
        if (upload := _UPLOAD_RE.search(script)) is not None:
            return _upload_answer(sprite, upload, stdin)
        if (received_check := _RECEIVED_RE.search(script)) is not None:
            # The settle gate's guarded read-back: the script maps an
            # absent file to zero itself, so the fake models the script.
            target = _guest_path(received_check.group(1))
            if target in sprite.files:
                return str(len(sprite.files[target])), 0
            return "0", 0
        if (digest := _SHA256_RE.search(script)) is not None:
            # The upload gate's digest read-back: the digest of the bytes
            # the fake's guest holds at the named path, or the exit 1 an
            # absent file's sha256sum gives.
            target = _guest_path(digest.group(1))
            held = sprite.files.get(target)
            if held is None:
                return "", 1
            return f"{hashlib.sha256(held).hexdigest()}  {target}", 0
        if (read_back := _WC_READ_RE.search(script)) is not None:
            # A bare `wc -c <` of an absent path exits 1 with nothing on
            # stdout, the way the shell does.
            target = _guest_path(read_back.group(1))
            if target in sprite.files:
                return str(len(sprite.files[target])), 0
            return "", 1
        if (removed := _RM_RE.search(script)) is not None:
            sprite.files.pop(_guest_path(removed.group(1)), None)
            return "", 0
        return None

    def write_file(
        self, name: str, path: str, data: bytes, timeout_s: float | None = None
    ) -> int | None:
        """The fs/write path: the body lands on the named file whole (the
        documented full-file overwrite), and the size the fake reports is
        the body's own. A test that needs a short or failed write models
        one by subclassing, the way `exec` failures are modeled."""
        self._record("write_file", name, path)
        sprite = self._get(name)
        with self._lock:
            sprite.files[path] = data
        return len(data)

    def _detached_answer(self, sprite: _Sprite, script: str) -> tuple[str, int] | None:
        """The detached run's answers: the guarded launch -- it registers
        the run its started-marker guards -- and the poll, which under
        the freeze model advances the run only while the Sprite is awake,
        a live hold or the long poll's own in-flight wait. None when the
        script is neither a launch nor a poll."""
        launch = DETACH_LAUNCH_RE.search(script)
        if launch is not None:
            # The launcher is guarded by its started-marker, modeled by
            # the directory's presence: a re-sent launch never resets a
            # run that is in flight or done.
            directory = launch.group(1)
            if directory not in sprite.detached:
                payload = PAYLOAD_RE.search(script)
                sprite.detached[directory] = (
                    payload.group(1) if payload is not None else "",
                    self.detached_polls,
                )
            return "", 0
        poll = DETACH_POLL_RE.search(script)
        if poll is None:
            return None
        state = sprite.detached.get(poll.group(1))
        if state is None:
            return DETACHED_NOT_STARTED_TAG, 0
        if (
            self.freeze_when_idle
            and DETACHED_LONG_POLL_TAG not in script
            and not sprite.holds
        ):
            # Frozen: the background copy gets no cycles -- the poll is
            # quiet, no hold keeps the Sprite awake, and a long poll
            # (whose own request is the activity) is not what ran. The
            # poll answers WAIT forever, which is the stall.
            return DETACHED_WAIT_TAG, 0
        if state[1] > 0:
            sprite.detached[poll.group(1)] = (state[0], state[1] - 1)
            return DETACHED_WAIT_TAG, 0
        payload_out, payload_code = self._answer(state[0], b"")
        return f"{DETACHED_RC_TAG}{payload_code}\n{payload_out}", 0

    def _expire_holds(self, sprite: _Sprite) -> None:
        """One wake window per exec: every live hold spends one tick of
        its life on this exec, and a hold whose ticks are gone has
        expired -- the freeze model's stand-in for the task's 5-minute
        expiry against the 60-second refresh cadence. The count is the
        Sprite's execs in total -- every exec on it, whoever's hold
        benefitted -- not per-task time: the fake has no clock, so a
        tick is one exec call, and a hold's ticks measure how much
        traffic the Sprite has served since its last refresh, which is
        the same stand-in the tests set per model."""
        expired = [name for name, left in sprite.holds.items() if left <= 1]
        for name in expired:
            del sprite.holds[name]
        for name in sprite.holds:
            sprite.holds[name] -= 1

    def _hold_answer(self, sprite: _Sprite, call: tuple[str, str]) -> tuple[str, int]:
        """The Tasks API behind a hold exec's guest script: a create
        refuses a name that already exists, a refresh (the PUT) is an
        upsert that resets the expiry, and a delete removes. A hold the
        fake is told to fail (`hold_exit`) changes nothing -- the
        runner's own fail-closed answer to it."""
        method, name = call
        if self.hold_exit != 0:
            return "", self.hold_exit
        if method == "POST":
            if name in sprite.holds:
                # A duplicate create is the API's 409: the guest script
                # exits nonzero, which is the failure the runner fails
                # closed on.
                return "", 1
            sprite.holds[name] = self.hold_ttl_execs
        elif method == "PUT":
            sprite.holds[name] = self.hold_ttl_execs
        else:
            sprite.holds.pop(name, None)
        return "", 0

    def _answer(self, script: str, stdin: bytes) -> tuple[str, int]:
        if PROBE_TAG in script:
            return self._probe(script), 0
        if HOLD_SOCKET_TAG in script:
            return (
                f"{HOLD_SOCKET_TAG}present"
                if self.hold_socket_present
                else f"{HOLD_SOCKET_TAG}absent"
            ), 0
        if PYTHON_TAG in script:
            return "\n".join(f"{PYTHON_TAG}:{p}:{v}" for p, v in self.pythons), 0
        if "wc -c" in script and _FEED_RE.search(script):
            return str(len(stdin)), 0
        if HOLD_SCRIPT_TAG in script:
            hold = hold_call(script)
            if hold is not None and hold[0] == "DELETE" and self.hold_delete_exit != 0:
                return "", self.hold_delete_exit
            return "", self.hold_exit
        for rule in self.rules:
            if rule.match in script:
                return rule.handler(script, stdin)
        if COLLECT_TAG + ":" in script:
            # The collection probe the staging runs (D80's 2026-11-26
            # update): a fake whose scripted rules did not name a verdict
            # models a working environment -- the tests collect -- which
            # is what the scripted replies around it were written against.
            return "atlas-collect:0:", 0
        return "sh: command not found", EXIT_NOT_FOUND

    def _probe(self, script: str) -> str:
        names = script.split("for b in ", 1)[1].split(";", 1)[0].split()
        return "\n".join(
            f"{PROBE_TAG}:present:{n}:/usr/bin/{n}:/usr/bin/{n}"
            if self._has(n)
            else f"{PROBE_TAG}:absent:{n}"
            for n in names
        )

    def _has(self, binary: str) -> bool:
        return self.installed is None or binary in self.installed

    def delete(self, name: str) -> None:
        self._record("delete", name)
        sprite = self._get(name)
        sprite.destroyed.set()
        if self.delete_takes_effect:
            with self._lock:
                self._sprites.pop(name, None)

    def names(self, prefix: str) -> tuple[str, ...]:
        self._record("names", prefix)
        return tuple(name for name in self.live_names() if name.startswith(prefix))

    def exists(self, name: str) -> bool:
        self._record("exists", name)
        with self._lock:
            return name in self._sprites

    def checkpoint(self, name: str, checkpoint_id: str, timeout_s: float) -> str:
        """The fork flow's base operation, on the fake: the checkpoint is
        recorded per Sprite and its id read back the way the adapter's
        read-back asks. A Sprite that does not exist answers 404 like the
        live API."""
        self._record("checkpoint", name, checkpoint_id)
        sprite = self._get(name)
        with self._lock:
            sprite.checkpoints[checkpoint_id] = dict(sprite.files)
        return checkpoint_id

    def fork(
        self, name: str, checkpoint_id: str, new_name: str, timeout_s: float
    ) -> str:
        """The fork: a new Sprite whose state is the source's at the
        checkpoint -- network rules copied, memory limit copied, disk
        content the same paths the source holds. A missing source or
        checkpoint is a 404 like the live API; an existing target name is
        a 409."""
        self._record("fork", name, checkpoint_id, new_name)
        source = self._get(name)
        if checkpoint_id not in source.checkpoints:
            raise NotFoundError(f"sprite {name} has no checkpoint {checkpoint_id}")
        with self._lock:
            if new_name in self._sprites:
                raise RefusedError(
                    f"Sprites HTTP 409: sprite {new_name} already exists"
                )
            forked = _Sprite(
                network_rules=list(source.network_rules),
                memory_mb=source.memory_mb,
                files=dict(source.checkpoints[checkpoint_id]),
            )
            self._sprites[new_name] = forked
        return new_name

    def keep_awake(self, name: str, duration_ms: int) -> None:
        self._record("keep_awake", name, str(duration_ms))
        self._get(name)


@dataclass
class MemoryLedger:
    names: set[str] = field(default_factory=set)

    def record(self, name: str) -> None:
        self.names.add(name)

    def clear(self, name: str) -> None:
        self.names.discard(name)

    def pending(self) -> tuple[str, ...]:
        return tuple(sorted(self.names))

    def backends(self) -> dict[str, str | None]:
        return dict.fromkeys(self.names)


@dataclass(frozen=True)
class StaticToken:
    """A pre-minted GitHub token. Tests only: live mode always mints App
    installation tokens (`github_auth.AppInstallationTokens`)."""

    value: str

    def token(self) -> str:
        return self.value


@dataclass
class ScriptedLensModel:
    """A `LensModel` that plays a script: each turn takes the next entry,
    a `ModelTurn` or a function of the request, or raises it when it is a
    `BoundaryError`. Every request is kept. Past the script's end each
    turn fails.

    The delta review's controller-level turns are not script entries: a
    coordinator-decision turn (D83) is answered from `decisions` -- an
    empty tuple replies with no decisions, which the controller's
    validation refuses, falling back to re-running every lens -- so a
    script's entries stay aligned with the lens loop's own turns, the
    way the carry-forward turn is answered by its own entry."""

    script: list[Any]
    worst_usd: Decimal = Decimal("0.10")
    name: str = "scripted"
    requests: list[TurnRequest] = field(default_factory=list)
    decisions: tuple[Mapping[str, str], ...] = ()
    merge: Mapping[str, Any] | None = None
    """The merge/verify call's reply (the plan's step 7), when the test
    wants one: None answers the merge turn with an empty reply -- every
    finding stands -- so a script's entries stay aligned with the lens
    loop's own turns, the way the decision turn is answered."""
    timeout_s: float | None = None

    def worst_case_usd(self, request: TurnRequest) -> Decimal:
        return self.worst_usd

    def output_tokens_within(self, request: TurnRequest, budget_usd: Decimal) -> int:
        """A fixed worst case: no smaller cap ever fits better."""
        return 0

    def turn(self, request: TurnRequest) -> ModelTurn:
        self.requests.append(request)
        if _is_decision_turn(request.messages):
            return FinalReply(
                json.dumps({"decisions": [dict(entry) for entry in self.decisions]}),
                self.worst_usd,
            )
        if _is_merge_turn(request.messages):
            reply = dict(self.merge) if self.merge is not None else {}
            return FinalReply(json.dumps(reply), self.worst_usd)
        if not self.script:
            raise BoundaryError("the scripted model has no turn left")
        step = self.script.pop(0)
        if isinstance(step, BoundaryError):
            raise step
        return step(request) if callable(step) else step


def _is_merge_turn(messages: tuple[object, ...]) -> bool:
    """Whether the turn to answer is the merge/verify call's turn (the
    plan's step 7): its first message opens with the controller's own
    merge subject, which no PR-written text can be the first line of."""
    return bool(
        messages
        and isinstance(messages[0], UserText)
        and messages[0].text.startswith(MERGE_TARGET_PREFIX)
    )


def _is_decision_turn(messages: tuple[object, ...]) -> bool:
    """Whether the turn to answer is the delta review's coordinator
    decision turn (D83): its first message opens with the controller's
    own decision subject, which no PR-written text can be the first line
    of."""
    return bool(
        messages
        and isinstance(messages[0], UserText)
        and messages[0].text.startswith(DECISION_TARGET_PREFIX)
    )


def _fed(script: str, stdin: bytes) -> bytes:
    """What the script itself reads: the `head -c N` feed's bytes, or
    nothing when its stdin is /dev/null."""
    feed = _FEED_RE.search(script)
    return stdin[: int(feed.group(1))] if feed else b""
