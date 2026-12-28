# SPDX-License-Identifier: MIT
"""The Sprites 2 beta control-plane adapter (outside API only).

Every request carries the beta header the beta docs require
(`Sprites-Api-Beta: 2026-12-01`,
https://docs.fly.io/sprites/sprites-2/overview, fetched 2026-12-07) and
goes to the same api.sprites.dev host the Sprites 1 adapter uses, under
the beta organization's own token: Sprites 2 is a separate Fly
organization, so the two adapters never share a credential, and a
deployment switches between them by configuration alone. Shapes are the
beta OpenAPI document (version 2026-12-01,
https://api.sprites.dev/openapi.json?version=beta-2026-12-01, fetched
2026-12-07):

- `POST /v1/sprites` `{"name", "config"}` answers 201 once the Sprite is
  running, which can take minutes, so the create carries its own window
  (`create_timeout_s`) rather than the control-plane default. The create
  also carries the memory cap the Sprites 1 provisioning sets after
  create: this spec has no resources-policy endpoint, and a
  `SpriteConfig` change "applies at the next cold start" -- the create's
  own first boot is the only cold start a prepared review base takes
  before it is checkpointed and forked.
- `POST /v1/sprites/{name}/exec` has two request forms. With no stdin the
  adapter sends the JSON form (`{"argv": [...]}` -- the form the beta
  getting-started guide documents and the probe measured; the OpenAPI
  document's exec body is octet-stream only), whose 200 answers an
  NDJSON event stream read to its last line -- an `error` event can
  arrive inside the 200 -- and whose final `exec` event carries the
  command's exit status and collected output. With stdin it sends the
  documented binary-stream form (repeated `cmd`, `stdin=true`, the bytes
  as the octet-stream body), the request the Sprites 1 adapter builds.
  Either response's content type decides the parse:
  `application/x-ndjson` is the event stream, anything else the raw
  multiplexed output. A result the server marked `truncated` fails
  closed -- an answer that dropped bytes is not the command's answer --
  and, when the collected output carries no in-band marker of its own
  (an unwrapped call), the exit status the final `exec` event carries is
  appended in the same marker form the guest prints on the framed path
  (`runner.EXIT_MARKER`) -- one framing contract for both adapters: the
  runner's wrapper keeps the wrapped script's status in its own marker,
  the adapter never shadows it with a second one, and the runner's one
  exit parse strips the framing exactly once. The adapter sends no `timeout_ms`: the largest accepted
  value is undocumented (a 900000 ms probe was refused with
  `timeout_ms_too_large`), and the transport window plus the runner's
  own verdict-loss schedule bound an exec the way they bound a
  Sprites 1 exec.
- `PUT /v1/sprites/{name}/fs/write?path=` is the same whole-file write
  the Sprites 1 adapter issues, the documented `mkdirParents` default
  included; the digest read-back that follows it in the runner is what
  verifies the bytes.
- `POST|GET /v1/sprites/{name}/policy/network` take the same `{"rules"}`
  shape the Sprites 1 adapter sends, and forking a Sprite inherits its
  current network policy at fork time -- the property the review's
  deny-all flip rides: the base is flipped and read back before its
  checkpoint, so every fork is born deny-all.
- `set_memory_limit` verifies the created config instead of setting one:
  there is no resources endpoint to call, and an update would apply only
  at a next cold start the prepared base never takes. A mismatch fails
  closed, the way the deny-all read-back does.
- `DELETE /v1/sprites/{name}?stream=true` answers 204, or a 200 whose
  NDJSON stream ends in a `sprite_deleted` event -- an `error` event in
  that stream is the delete not having happened, raised, never
  believed; `GET /v1/sprites/{name}` is
  the existence check.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from urllib.parse import quote

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.http import HttpResponse, StreamWindow
from atlas_reviewer.ports import (
    WAKEFULNESS_LEASE,
    BoundaryError,
    Json,
    RateLimitedError,
)
from atlas_reviewer.runner import EXIT_MARKER, read_retries
from atlas_reviewer.sprites_api import (
    REQUEST_ID_MAX_CHARS,
    SpritesClient,
    checked_response,
    exec_request,
    mark_failure,
)

API_URL = "https://api.sprites.dev"
# The code and message an in-stream error embeds, capped the way
# `_request_id` caps its own: enough to name the failure, not a
# transcript.
_ERROR_TEXT_CHARS = 200
BETA_HEADER = "Sprites-Api-Beta"
BETA_VERSION = "2026-12-01"
# The create answers once the Sprite is running, which the beta docs say
# can take minutes. The caller's deadline does not cut this window short: a
# create sent just before it ends this much later at most.
DEFAULT_CREATE_TIMEOUT_S = 600.0
# The memory cap the create's config carries, in GiB, mirroring the
# Sprites 1 provisioning's 1024 MB at the granularity Sprites 2's
# `max_ram_gb` accepts. The wiring passes it from the runner's constant.
DEFAULT_RAM_GB = 1.0
# Tolerance on the GiB read-back, so a server-side rounding of the
# fractional config value is not a false mismatch.
RAM_TOLERANCE_GB = 0.001
# The read-after-delete lag the 2026-12-09 sweep measured against the
# beta: a delete stream's `sprite_deleted` event landed and a GET of the
# same name still listed the Sprite for a short while after -- every
# runner of that morning's review was gone when the org was listed
# minutes later, so the record lagged, not the delete. This many
# re-checks of the existence check, on the runner's bounded settle
# schedule (`runner`'s `DELETE_SETTLE_*` constants), stand between a
# `sprite_deleted` and a NOT-verified destroy verdict; a Sprites 2
# destroy declared unverified while its re-checks still see the Sprite
# keeps its ledger record for the sweep.
DELETE_SETTLE_RECHECKS = 3
# The share of a checkpoint's window its one POST may use. The rest is kept
# for the read-back, which has to answer for a POST that ran out of time.
CHECKPOINT_SEND_SHARE = 0.75


class Sprites2Client(SpritesClient):
    """The Sprites 2 beta adapter behind the same `SpritesApi` port the
    Sprites 1 client implements: the runner, the bridge and the sweep
    cannot tell which backend a deployment selected. The exec request
    forms and the read-backs the Sprites 1 provisioning expects are where
    the betas differ; the fs/write shape, the network policy's, the
    delete and the existence check are the same wire shapes the parent
    class already speaks, now under the beta header."""

    # Wakefulness here is the control-plane keep-awake lease, taken
    # before the first long-running command: the beta image carries the
    # Tasks socket file but its guest Tasks POST fails (the 2026-12-09
    # live review), so the in-Sprite Tasks API is never this backend's
    # wakefulness mechanism.
    wakefulness = WAKEFULNESS_LEASE
    delete_settle_rechecks = DELETE_SETTLE_RECHECKS
    # The beta's network policy filters names, not addresses: a raw IP
    # connects under deny-all (the 2026-12-10 probes, D1217). So every
    # runner on this backend also takes the in-guest lockdown, which
    # removes the guest's routes out and its user's sudo.
    guest_lockdown = True

    def __init__(
        self,
        transport,
        token: str,
        api_url: str = API_URL,
        timeout_s: float = 30.0,
        create_timeout_s: float = DEFAULT_CREATE_TIMEOUT_S,
        ram_gb: float = DEFAULT_RAM_GB,
    ) -> None:
        super().__init__(transport, token, api_url=api_url, timeout_s=timeout_s)
        self._create_timeout_s = create_timeout_s
        self._ram_gb = ram_gb

    def _headers(self) -> dict[str, str]:
        return {**super()._headers(), BETA_HEADER: BETA_VERSION}

    def create(self, name: str) -> None:
        """`POST /v1/sprites`, returning once the Sprite is running, with
        the memory cap in the create's own config (see the module
        docstring). A 4xx other than a 429 is a final refusal, a 429
        carries its Retry-After like every control-plane refusal, and the
        long window covers the create the beta docs warn can take
        minutes; the caller's deadline still bounds the review."""
        self._path(name)
        url = f"{self._api_url}/v1/sprites"
        headers = {**self._headers(), "Content-Type": "application/json"}
        body = json.dumps(
            {"name": name, "config": {"max_ram_gb": self._ram_gb}}
        ).encode()
        try:
            resp = self._transport.stream(
                "POST", url, headers, body, StreamWindow(self._create_timeout_s)
            )
        except BoundaryError as exc:
            mark_failure(exc, "POST", url, None)
            raise
        checked_response("POST", url, resp)

    def exec(
        self,
        name: str,
        argv: Sequence[str],
        stdin: bytes,
        timeout_s: float,
        first_byte_s: float | None = None,
    ) -> bytes:
        """The one exec entry the runner's contract names: argv and stdin
        in, raw output bytes out, the exit status riding the in-band
        marker the runner parses. The request form follows the stdin: the
        JSON argv form when there is none, the binary-stream form when
        there is."""
        if stdin:
            return self._exec_binary(name, argv, stdin, timeout_s, first_byte_s)
        return self._exec_json(name, argv, timeout_s, first_byte_s)

    def _exec_binary(
        self,
        name: str,
        argv: Sequence[str],
        stdin: bytes,
        timeout_s: float,
        first_byte_s: float | None,
    ) -> bytes:
        """The documented binary-stream form: the argv as repeated `cmd`
        query parameters, `stdin=true`, the bytes as the octet-stream
        body -- the request `exec_request` builds for both backends."""
        request = exec_request(self._api_url, self._path(name), argv, stdin)
        try:
            resp = self._transport.stream(
                "POST",
                request.url,
                {**self._headers(), **request.headers},
                request.body,
                StreamWindow(timeout_s, first_byte_s),
            )
        except BoundaryError as exc:
            mark_failure(exc, "POST", request.url, None)
            raise
        return self._exec_body(checked_response("POST", request.url, resp), request.url)

    def _exec_json(
        self,
        name: str,
        argv: Sequence[str],
        timeout_s: float,
        first_byte_s: float | None,
    ) -> bytes:
        """The JSON argv form, whose 200 answers an NDJSON event stream
        (see the module docstring)."""
        url = f"{self._api_url}{self._path(name)}/exec"
        headers = {**self._headers(), "Content-Type": "application/json"}
        body = json.dumps({"argv": list(argv)}).encode()
        try:
            resp = self._transport.stream(
                "POST", url, headers, body, StreamWindow(timeout_s, first_byte_s)
            )
        except BoundaryError as exc:
            mark_failure(exc, "POST", url, None)
            raise
        return self._exec_body(checked_response("POST", url, resp), url)

    def _exec_body(self, resp: HttpResponse, url: str) -> bytes:
        """The response's content type decides the parse: an NDJSON event
        stream is assembled into the raw-output shape the runner's decode
        and exit parse already serve; anything else is the multiplexed
        output itself, exactly what a Sprites 1 exec returns."""
        content_type = (resp.header("Content-Type") or "").lower()
        if "ndjson" in content_type:
            return _assembled_output(resp.body, "POST", url, resp)
        return resp.body

    def delete(self, name: str) -> None:
        """The stream form of the delete: the 200 the API may answer with
        is an NDJSON stream whose `sprite_deleted` event is the delete's
        own answer, and whose `error` event says the delete did not
        happen -- raised, never believed. A plain 204 answers with no
        stream and is the delete done. A cleanup believed verified when
        the server refused it is the worst place this adapter could fail
        open."""
        self._path(name)
        url = f"{self._api_url}{self._path(name)}?stream=true"
        try:
            resp = self._transport.stream(
                "DELETE", url, self._headers(), None, StreamWindow(self._timeout_s)
            )
        except BoundaryError as exc:
            mark_failure(exc, "DELETE", url, None)
            raise
        resp = checked_response("DELETE", url, resp)
        if resp.status == 204:
            return
        content_type = (resp.header("Content-Type") or "").lower()
        if "ndjson" not in content_type:
            # A 200 outside the stream form carries no answer this
            # adapter can act on, so it is not a delete done -- failing
            # closed here is the same rule the stream itself follows.
            raise mark_failure(
                BoundaryError(
                    "a Sprites 2 delete answered 200 outside its stream form"
                ),
                "DELETE",
                url,
                resp,
            )
        # The stream form's own answer: a `sprite_deleted` event is the
        # delete done; an `error` event says it did not happen -- raised,
        # never believed; a stream that ends without either is not an
        # answer this adapter acts on.
        events = _stream_events(resp.body, "DELETE", url, resp)
        if not any(event.get("type") == "sprite_deleted" for event in events):
            raise mark_failure(
                BoundaryError(
                    "a Sprites 2 delete stream ended without a sprite_deleted event"
                ),
                "DELETE",
                url,
                resp,
            )

    def checkpoint(self, name: str, checkpoint_id: str, timeout_s: float) -> str:
        """`POST /v1/sprites/{name}/checkpoint` with the review's own
        checkpoint id, then the read-back: the NDJSON stream's own `info`
        lines name the created checkpoint, and a `GET` of that checkpoint
        is what confirms it exists before any fork names it -- the same
        read-back discipline the deny-all flip follows. An `error` event
        inside the 200 fails after the whole stream is read. A lost answer
        or a 5xx does not say whether the checkpoint was made, so the
        read-back decides that too, and the lost answer is raised when it
        finds none. The read-back is safe to repeat, so a 429 or a lost
        answer to it is retried; `timeout_s` bounds both requests and those
        waits together. A `RateLimitedError` from here always means that
        nothing was done: the caller may send the same request again."""
        self._path(name)
        clock = SystemClock()
        ends = clock.monotonic() + timeout_s
        url = f"{self._api_url}{self._path(name)}/checkpoint"
        headers = {**self._headers(), "Content-Type": "application/json"}
        body = json.dumps({"id": checkpoint_id}).encode()
        lost: BoundaryError | None = None
        try:
            resp = self._transport.stream(
                "POST", url, headers, body,
                StreamWindow(timeout_s * CHECKPOINT_SEND_SHARE),
            )  # fmt: skip
        except BoundaryError as exc:
            lost = mark_failure(exc, "POST", url, None)
        else:
            try:
                checked_response("POST", url, resp)
            except BoundaryError as exc:
                if type(exc) is not BoundaryError:  # a 4xx: nothing was made
                    raise
                lost = exc
            else:
                _stream_events(resp.body, "POST", url, resp)
        made = f"{self._path(name)}/checkpoints/{quote(checkpoint_id, safe='')}"
        try:
            read_retries(
                "checkpoint",
                "read the checkpoint back",
                lambda left_s: self._call(
                    "GET", made, timeout_s=min(left_s, self._timeout_s)
                ),
                ends - clock.monotonic(),
            )
        except BoundaryError as exc:
            if lost is not None:
                raise lost from exc
            if isinstance(exc, RateLimitedError):
                failed = BoundaryError(f"the checkpoint could not be read back: {exc}")
                failed.endpoint, failed.http_status = exc.endpoint, exc.http_status
                failed.request_id = exc.request_id
                raise failed from exc
            raise
        return checkpoint_id

    def fork(
        self, name: str, checkpoint_id: str, new_name: str, timeout_s: float
    ) -> str:
        """`POST /v1/sprites/{name}/fork` from the named checkpoint, the
        new Sprite's name the caller's own (the ledger recorded it before
        the call). The final `fork` event names the Sprite the fork made;
        a stream that ends any other way fails closed, and the returned
        name is the request's own -- a fork event naming anything else is
        a stream this adapter does not understand."""
        self._path(name)
        url = f"{self._api_url}{self._path(name)}/fork"
        headers = {**self._headers(), "Content-Type": "application/json"}
        body = json.dumps({"id": checkpoint_id, "new_sprite_name": new_name}).encode()
        try:
            resp = self._transport.stream(
                "POST", url, headers, body, StreamWindow(timeout_s)
            )
        except BoundaryError as exc:
            mark_failure(exc, "POST", url, None)
            raise
        events = _stream_events(
            checked_response("POST", url, resp).body, "POST", url, resp
        )
        forked = next((e for e in reversed(events) if e.get("type") == "fork"), None)
        if forked is None or forked.get("sprite_name") != new_name:
            raise mark_failure(
                BoundaryError(
                    f"the fork of {name} from checkpoint {checkpoint_id} did not "
                    f"answer with the new Sprite {new_name!r} the review asked for"
                ),
                "POST",
                url,
                resp,
            )
        return new_name

    def keep_awake(self, name: str, duration_ms: int) -> None:
        """`POST /v1/sprites/{name}/keep-awake`: the lease that holds a
        fork awake across the model turns between its execs, at most the
        documented hour. A failed lease is a control-plane failure like
        any other and raises; the fork's own execs keep it awake too, so
        a lease is latency insurance, not correctness."""
        self._path(name)
        url = f"{self._api_url}{self._path(name)}/keep-awake"
        headers = {**self._headers(), "Content-Type": "application/json"}
        body = json.dumps({"duration_ms": duration_ms}).encode()
        try:
            resp = self._transport.stream(
                "POST", url, headers, body, StreamWindow(self._timeout_s)
            )
        except BoundaryError as exc:
            mark_failure(exc, "POST", url, None)
            raise
        checked_response("POST", url, resp)

    def set_memory_limit(self, name: str, limit_mb: int) -> None:
        """The read-back verification in place of the resources call
        Sprites 2's spec does not carry (see the module docstring): the
        config the create sent is what the Sprite runs at, so the
        requested limit must be the one the create carried, read back
        from the Sprite's own record -- a mismatch is the fail-closed
        answer, the same direction the deny-all read-back fails."""
        resp = self._call("GET", self._path(name))
        url = f"{self._api_url}{self._path(name)}"
        reported = _created_ram_gb(resp)
        requested = limit_mb / 1024
        if reported is None or abs(reported - requested) > RAM_TOLERANCE_GB:
            raise mark_failure(
                BoundaryError(
                    f"Sprites 2 runner {name} reports "
                    f"{reported!r} GiB of memory against the {requested:g} GiB "
                    "the review sets; Sprites 2 takes memory at create, so a "
                    "mismatched cap is not a review to continue"
                ),
                "GET",
                url,
                resp,
            )


def _created_ram_gb(resp) -> float | None:
    """The `max_ram_gb` the Sprite's record reports, or None when the
    record carries no readable config: an unreadable answer verifies
    nothing, and the caller's fail-closed path handles it."""
    try:
        data = json.loads(resp.body)
    except (ValueError, RecursionError):
        return None
    config = data.get("config") if isinstance(data, dict) else None
    ram = config.get("max_ram_gb") if isinstance(config, dict) else None
    if isinstance(ram, bool) or not isinstance(ram, (int, float)):
        return None
    try:
        return float(ram)
    except OverflowError:  # an integer past any float
        return None


def _stream_events(
    body: bytes, method: str, url: str, resp: HttpResponse | None
) -> list[Json]:
    """The NDJSON event stream read to its last line: every line an
    object, and an `error` event anywhere in the stream raised after the
    whole stream is read, so the evidence carries everything the server
    said. The checkpoint, fork and delete streams share this parse with
    the exec stream."""
    events: list[Json] = []
    for line in body.splitlines():
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except (ValueError, RecursionError) as exc:
            raise mark_failure(
                BoundaryError("a Sprites 2 stream line is not JSON"),
                method,
                url,
                resp,
            ) from exc
        if not isinstance(parsed, dict):
            raise mark_failure(
                BoundaryError("a Sprites 2 stream line is not an object"),
                method,
                url,
                resp,
            )
        events.append(parsed)
    for event in events:
        if event.get("type") == "error":
            raise _stream_error(event, method, url, resp)
    return events


def _assembled_output(body: bytes, method: str, url: str, resp: HttpResponse) -> bytes:
    """The NDJSON event stream read to its last line, assembled into the
    raw-output bytes the runner's decode and exit parse serve. The final
    `exec` event's own stdout and stderr are the collected output; a
    stream that ends any other way, or whose server marked it truncated,
    is not the command's full answer and fails closed. An `error` event
    anywhere in the stream fails after the whole stream is read, so the
    evidence carries everything the server said."""
    events = _stream_events(body, method, url, resp)
    result = next((e for e in reversed(events) if e.get("type") == "exec"), None)
    if result is None:
        raise mark_failure(
            BoundaryError("a Sprites 2 exec stream ended without a result"),
            method,
            url,
            resp,
        )
    if result.get("truncated") is True:
        raise mark_failure(
            BoundaryError(
                "a Sprites 2 exec's answer was truncated; the bytes the runner "
                "would read are not the command's full output"
            ),
            method,
            url,
            resp,
        )
    stdout, stderr = _text(result.get("stdout")), _text(result.get("stderr"))
    # One framing contract for both adapters: when the runner's own wrapper
    # framed the command, its in-band marker, the last thing on stdout,
    # already carries the wrapped script's status -- the framed shell's own
    # exit is the last `echo`, not the script's. `parse_exit` reads the last
    # marker and drops what follows it, so stderr goes before it (#1513),
    # and the API's exit status, the framing's zero, is not appended. The
    # marker is not always on a line of its own: the script's output may end
    # without a newline.
    marked = stdout.rfind(EXIT_MARKER)
    if marked >= 0:
        said = _whole_lines(stdout[:marked]) + _whole_lines(stderr)
        return (said + stdout[marked:]).encode("utf-8", errors="replace")
    raw = (stdout + stderr).encode("utf-8", errors="replace")
    exit_status = result.get("exit_status")
    if isinstance(exit_status, int) and not isinstance(exit_status, bool):
        # The adapter's marker is for the unwrapped call, whose status
        # otherwise has no in-band carrier.
        if raw and not raw.endswith(b"\n"):
            raw += b"\n"
        raw += f"{EXIT_MARKER}{exit_status}\n".encode()
    return raw


def _stream_error(
    event: Json, method: str, url: str, resp: HttpResponse | None
) -> BoundaryError:
    """The BoundaryError an in-stream `error` event raises, its code and
    message named the way the adapter's other failures name theirs -- and
    capped, the way `_request_id` caps its own -- and marked with the same
    evidence: the endpoint, the HTTP status, and the request id -- the
    event's own when its body carries one, the response's otherwise -- so
    the failure telemetry traces it like every other Sprites failure."""
    error = event.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    detail = " ".join(str(part)[:_ERROR_TEXT_CHARS] for part in (code, message) if part)
    exc = mark_failure(
        BoundaryError(
            "a Sprites 2 operation failed inside its 200 stream: "
            + (detail or "no error code")
        ),
        method,
        url,
        resp,
    )
    event_request_id = error.get("request_id") if isinstance(error, dict) else None
    if isinstance(event_request_id, str) and event_request_id:
        exc.request_id = event_request_id[:REQUEST_ID_MAX_CHARS]
    return exc


def _whole_lines(text: str) -> str:
    return text if not text or text.endswith("\n") else text + "\n"


def _text(value: Json | None) -> str:
    """The event's stdout or stderr as text, or the empty string when the
    event carries none: the collected fields are optional in the schema."""
    return value if isinstance(value, str) else ""
