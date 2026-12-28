# SPDX-License-Identifier: MIT
"""Live Sprites control-plane adapter (outside API only).

Every request shape here is taken from the published Sprites API OpenAPI
document (https://docs.fly.io/sprites/api/openapi.json; the document's
own `info.version` reads 2026-01-09 as of the 2026-12-07 re-check, when
`CreateSpriteRequest`'s `wait_for_capacity` was read off it), and the
shapes match the 2026-11-06 live validation:

- `POST /v1/sprites` `{"name", "wait_for_capacity": true}`
  (CreateSpriteRequest; `wait_for_capacity` is the document's "Wait for
  capacity instead of failing when none is available (default: false)" --
  the server holds the request while it waits, so the create rides its own
  longer window, `CREATE_WINDOW_S`, instead of the general control
  window), `GET` and `DELETE /v1/sprites/{name}`
- `GET /v1/sprites`, the organization's Sprites a page at a time, for a
  sweep by event (`names`), which refuses an answer it cannot read whole
- `POST|GET /v1/sprites/{name}/policy/network` `{"rules": [...]}`
- `POST /v1/sprites/{name}/policy/resources` `{"memory": {"limit_mb"}}`
- `PUT /v1/sprites/{name}/fs/write?path=...` (Write File, the OpenAPI
  document's `write_file` operation): the raw bytes as an
  `application/octet-stream` body, the guest path as the required `path`
  query parameter, and no other parameter -- `mkdirParents` stays at its
  documented default (true), and `mode`, `workingDir` and `asRoot` are
  never sent, so a write cannot change a mode or escape the guest user.
  The 200 response is the documented `WriteResponse` object (`path`,
  `size`, `mode`); the `size` it reports is evidence the caller may
  check, and the caller's digest read-back -- not this number -- is what
  verifies the write.
- `POST /v1/sprites/{name}/exec` (https://docs.fly.io/sprites/api/exec/execute-command):
  argv as repeated `cmd` query parameters, always with `stdin=true` and a
  raw `application/octet-stream` body (empty when there is no input), at
  most 10 MiB (413 above that), so larger stdin is refused before
  sending. The document defines no `tty` parameter (the endpoint is
  "non-TTY only") and says nothing about what a command's stdin is when
  `stdin` is false, so that mode is never used. The `env`, `dir` and
  `path` parameters are never used either, so nothing can be injected
  into a Sprite's environment and `sh` resolves the same way for every
  exec. The 200 response body is not specified by the OpenAPI document;
  see `runner.decode_exec_output`. Exec responses are streamed
  (`http.StreamingTransport`), so a silent command fails at its
  first-byte deadline and a stall keeps the bytes that did arrive.

Control-plane calls go through the same streaming path as exec, with one
wall-clock window each -- `timeout_s` for every call but the create,
whose held request rides the longer `CREATE_WINDOW_S` -- because a plain
socket timeout restarts on every byte: a trickled DELETE or existence
check could otherwise hold cleanup (and the lock the watchdog and the
final destroy share) open indefinitely. Each call is bounded on its own,
not by the review's remaining deadline; `runner.CLEANUP_BUDGET_S` bounds
a runner's cleanup as a whole, so it ends within that budget plus one
such window, counted from the create's answer when the create outlives the
review's deadline.

The token is sent only to the control plane; no method here can pass an
environment, a connector, or caller-controlled bytes anywhere but the
paths this module's own methods name: `exec` carries only the stdin bytes
its caller built the script around, and `write_file` writes only those
bytes to the guest path its caller names -- a file write is the same
trust boundary the exec-stdin upload has always had, and neither method
can carry a credential or a token into a Sprite.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode

from atlas_reviewer.http import (
    HttpResponse,
    StreamingTransport,
    StreamWindow,
    safe_url,
)
from atlas_reviewer.ports import (
    WAKEFULNESS_TASKS,
    BoundaryError,
    Json,
    NotFoundError,
    RateLimitedError,
    RefusedError,
)

API_URL = "https://api.sprites.dev"
RUNNER_PREFIX = "cqa-rev-"
EXEC_STDIN_MAX_BYTES = 10 * 1024 * 1024
# The create's own window, longer than the general control calls': the
# request carries `wait_for_capacity`, and the server holds it while it
# waits for capacity instead of answering at once -- a 30s window would
# kill a held request and turn every queue into verdict-loss retry churn.
# The horizon is what the create's own 429 schedule already waited out
# (six waits, 2s base capped at 60s, about two minutes), so the worst case
# one request can be held is no longer than what reviews already waited;
# the runner's deadline and its own retry schedules bound what comes
# before and after it.
CREATE_WINDOW_S = 120.0
# The request-id headers a failed response may name its trace by (Fly's
# own and the generic reverse-proxy shapes), first match wins. The value
# goes on the error and into the failure telemetry, so an incident can be
# found in the provider's logs without guessing which response it was.
REQUEST_ID_HEADERS = ("fly-request-id", "x-request-id", "request-id")
# A hostile or misbehaving proxy can send an oversized header; the id is
# capped at this length before it lands in an error's text, an event, or
# a stderr line. Generous against any real request id, bounded against a
# hostile one.
REQUEST_ID_MAX_CHARS = 128


# The most pages of the Sprites list one read follows, so a server that
# repeats a page cannot hold a sweep open, and the most names the API gives
# in one page (its default is 50).
LIST_MAX_PAGES = 100
LIST_PAGE_NAMES = 500


@dataclass(frozen=True)
class ExecRequest:
    url: str
    headers: Mapping[str, str]
    body: bytes


def exec_request(
    api_url: str, sprite_path: str, argv: Sequence[str], stdin: bytes
) -> ExecRequest:
    """The one way an exec request is built, whatever it runs: argv as
    repeated `cmd`, always `stdin=true`, and an octet-stream body that is
    exactly the stdin bytes (possibly none), so the request always ends
    after a known `Content-Length` and the server is never left with an
    open or undocumented stdin. The command side of the same rule is
    `runner.exec_argv`."""
    if not argv:
        raise BoundaryError("exec needs at least one cmd")
    if len(stdin) > EXEC_STDIN_MAX_BYTES:
        raise BoundaryError(
            f"exec stdin is {len(stdin)} bytes, over the documented "
            f"{EXEC_STDIN_MAX_BYTES}-byte limit"
        )
    query = urlencode([*(("cmd", a) for a in argv), ("stdin", "true")])
    return ExecRequest(
        f"{api_url}{sprite_path}/exec?{query}",
        {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(stdin)),
            "Connection": "close",
        },
        stdin,
    )


def parse_retry_after(value: str | None) -> float | None:
    """The seconds a Retry-After header asks the client to wait, or None
    when it is absent or unreadable. RFC 9110 allows a delay in seconds or
    an HTTP-date; an HTTP-date is read against the clock this process sees,
    and a date in the past is no wait at all. Nothing here raises: a value
    it cannot read -- including non-ASCII digit look-alikes, which
    `isdigit` accepts but `float` refuses -- is None, so a caller falls
    back to its own schedule rather than trusting what it cannot read."""
    if value is None:
        return None
    text = value.strip()
    if text.isascii() and text.isdigit():
        return max(float(text), 0.0)
    try:
        when = parsedate_to_datetime(text)
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        return max((when - datetime.now(UTC)).total_seconds(), 0.0)
    except (ValueError, TypeError, OverflowError):
        return None


def _request_id(resp: HttpResponse) -> str:
    """The first request-id header the response carries, or the empty
    string when it names none, capped at `REQUEST_ID_MAX_CHARS` -- a
    hostile proxy's oversized header does not reach an error's text, an
    event, or a stderr line whole."""
    for name in REQUEST_ID_HEADERS:
        found = resp.header(name)
        if found:
            return found[:REQUEST_ID_MAX_CHARS]
    return ""


def _describe(method: str, url: str, resp: HttpResponse) -> str:
    """The error text every failed response raises with, its request id
    named when the response sent one."""
    message = f"Sprites HTTP {resp.status} for {method} {safe_url(url)}"
    request_id = _request_id(resp)
    return f"{message}; request id {request_id}" if request_id else message


def mark_failure(
    exc: BoundaryError, method: str, url: str, resp: HttpResponse | None
) -> BoundaryError:
    """Attaches the failure's evidence to the error it raises: the
    endpoint, the HTTP status when a response arrived, the request id
    that response named, and the body's own `retryable` verdict when it
    carried one. The telemetry reads these off the raised error,
    so every Sprites failure is logged with what it can be traced by.
    Shared with the Sprites 2 adapter, which raises through the same
    mapping so both backends' failures carry the same evidence."""
    exc.endpoint = f"{method} {safe_url(url)}"
    if resp is not None:
        exc.http_status = resp.status
        exc.request_id = _request_id(resp)
        exc.retryable = _body_retryable(resp)
    return exc


def _body_retryable(resp: HttpResponse) -> bool | None:
    """The `retryable` field the error body carries (the Sprites
    MessageError schema: "whether retrying the same request may succeed"),
    when the body is a readable JSON object carrying a boolean. Any other
    shape -- no body, a truncated one, a plain-text error, a body nested
    too deep for the parser -- is None, and the caller's status-based
    read stays in charge."""
    data = _tolerant_object(resp)
    if data is not None and isinstance(data.get("retryable"), bool):
        return data["retryable"]
    return None


def _tolerant_object(resp: HttpResponse) -> Json | None:
    """The body as a JSON object, or None for any other body: none, a
    truncated one, plain text, JSON that is not an object, or one the
    parser refuses (nested too deep, a number too long)."""
    try:
        data = json.loads(resp.body)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _rate_limit_body(resp: HttpResponse) -> tuple[str | None, float | None]:
    """The 429 body's own `error` code and `retry_after_seconds`, as the
    Sprites create-a-sprite document defines the two 429 shapes:
    `concurrent_sprite_limit_exceeded` (with `current_count` and
    `limit`) is the org's running Sprites being full, and
    `sprite_creation_rate_limited` (with `limit`, `window_seconds` and
    `retry_after_seconds`) is the creation rate. An unreadable body --
    none, a truncated one, a plain-text error, JSON that is not an
    object, or a hostile body nested too deep for the parser -- is
    `(None, None)`, and the caller's status-based read stays in charge;
    a `code` that is not one of the two documented codes is still
    carried, so a caller can see what the server actually said. A
    `retry_after_seconds` must be a finite, non-negative number to be a
    wait: `Infinity` and `NaN` -- which `json.loads` accepts and no wait
    can honor -- are unreadable, None, and the schedule stands in. A
    finite value, however large, is passed through as the server named
    it; what bounds the wait it becomes is the caller's own cap, not
    this read."""
    data = _tolerant_object(resp)
    if data is None:
        return None, None
    code = data.get("error")
    seconds = data.get("retry_after_seconds")
    readable_code = code if isinstance(code, str) and code else None
    readable_seconds = (
        seconds
        if isinstance(seconds, (int, float))
        and not isinstance(seconds, bool)
        and math.isfinite(seconds)
        and seconds >= 0
        else None
    )
    return readable_code, readable_seconds


def checked_response(method: str, url: str, resp: HttpResponse) -> HttpResponse:
    """The status mapping every Sprites response of either backend goes
    through: 404 is a `NotFoundError`, 429 a `RateLimitedError` carrying
    its Retry-After, any other 4xx a `RefusedError`, and anything else
    non-2xx a `BoundaryError`, each marked with its evidence. Shared with
    the Sprites 2 adapter (`sprites2.Sprites2Client`)."""
    if resp.status == 404:
        raise mark_failure(
            NotFoundError(_describe(method, url, resp)), method, url, resp
        )
    if resp.status == 429:
        code, body_wait = _rate_limit_body(resp)
        retry_after = parse_retry_after(resp.header("Retry-After"))
        if retry_after is None:
            retry_after = body_wait
        raise mark_failure(
            RateLimitedError(
                _describe(method, url, resp),
                retry_after=retry_after,
                error_code=code,
            ),
            method,
            url,
            resp,
        )
    if 400 <= resp.status < 500:
        raise mark_failure(
            RefusedError(_describe(method, url, resp)), method, url, resp
        )
    if not 200 <= resp.status < 300:
        raise mark_failure(
            BoundaryError(_describe(method, url, resp)), method, url, resp
        )
    return resp


def _read_back(resp: HttpResponse, what: str) -> Json:
    """The JSON object a read-back answers with; anything else is refused."""
    try:
        data = json.loads(resp.body)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
        raise BoundaryError(f"Sprites {what} read-back is not JSON") from exc
    if not isinstance(data, dict):
        raise BoundaryError(f"Sprites {what} read-back is not an object")
    return data


def _write_response_size(resp: HttpResponse) -> int | None:
    """The `size` the write endpoint's 200 body reports (the documented
    `WriteResponse`), or None when the body is not one: a JSON object
    carrying a non-negative integer `size` -- a boolean is not a size,
    and neither is a negative one. Any other shape -- an empty body, a
    proxy page, a truncated response -- is unreadable, not a size, and
    the caller's digest gate is what verifies the write."""
    data = _tolerant_object(resp)
    size = data.get("size") if data is not None else None
    return size if type(size) is int and size >= 0 else None


def _names_page(resp: HttpResponse) -> tuple[list[str], str | None]:
    """One page of the Sprites list: its names and the next page's token,
    None on the last page. Anything it cannot read whole is refused."""
    try:
        data = json.loads(resp.body)
    except (
        json.JSONDecodeError,
        UnicodeDecodeError,
        ValueError,
        RecursionError,
    ) as exc:
        raise BoundaryError("the Sprites list is not JSON") from exc
    listed = data.get("sprites") if isinstance(data, dict) else None
    more = data.get("has_more") if isinstance(data, dict) else None
    if not isinstance(listed, list) or not isinstance(more, bool):
        raise BoundaryError("the Sprites list names no sprites and has_more")
    names: list[str] = []
    for entry in listed:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name:
            raise BoundaryError("the Sprites list holds an entry with no name")
        names.append(name)
    if not more:
        return names, None
    following = data.get("next_continuation_token")
    if not isinstance(following, str) or not following:
        raise BoundaryError("the Sprites list has more pages and names no next one")
    return names, following


class SpritesClient:
    # The Sprites 1 image carries the Tasks socket the guest holds run
    # against; wakefulness here is the in-Sprite Tasks API (D1007).
    wakefulness = WAKEFULNESS_TASKS

    def __init__(
        self,
        transport: StreamingTransport,
        token: str,
        api_url: str = API_URL,
        timeout_s: float = 30.0,
    ) -> None:
        self._transport = transport
        self._token = token
        self._api_url = api_url.rstrip("/")
        self._timeout_s = timeout_s

    def _call(
        self,
        method: str,
        path: str,
        payload: Json | None = None,
        timeout_s: float | None = None,
    ) -> HttpResponse:
        headers = self._headers()
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode()
        url = f"{self._api_url}{path}"
        window = self._timeout_s if timeout_s is None else timeout_s
        try:
            resp = self._transport.stream(
                method, url, headers, body, StreamWindow(window)
            )
        except BoundaryError as exc:
            # A transport failure -- a reset connection, an SSL read cut
            # short, a stall -- raised before any response arrived: it
            # still names its endpoint, so the failure telemetry carries
            # what the request was even when the server never answered.
            mark_failure(exc, method, url, None)
            raise
        return checked_response(method, url, resp)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "User-Agent": "code-quality-atlas-reviewer",
        }

    @staticmethod
    def _path(name: str) -> str:
        if not name.startswith(RUNNER_PREFIX):
            raise BoundaryError(
                f"refusing to manage a Sprite not named {RUNNER_PREFIX}*: {name!r}"
            )
        return f"/v1/sprites/{quote(name, safe='')}"

    def create(self, name: str) -> None:
        """Creates the Sprite, waiting for capacity server-side instead of
        failing at once when none is free: the request names
        `wait_for_capacity`, so a queue at the provider is held by the
        server, not replayed as 429s. The request rides
        `CREATE_WINDOW_S`, never shorter than the general control window,
        and a held request that outlives it raises the same
        `StreamTimeoutError` any stalled call does -- the caller's own
        verdict-loss schedule and deadline treat it exactly as before."""
        self._path(name)
        self._call(
            "POST",
            "/v1/sprites",
            {"name": name, "wait_for_capacity": True},
            timeout_s=max(self._timeout_s, CREATE_WINDOW_S),
        )

    def set_network_policy(self, name: str, rules: Sequence[Json]) -> None:
        self._call(
            "POST",
            f"{self._path(name)}/policy/network",
            {"rules": [dict(r) for r in rules]},
        )

    def get_network_policy(self, name: str) -> Json:
        resp = self._call("GET", f"{self._path(name)}/policy/network")
        return _read_back(resp, "network policy")

    def set_memory_limit(self, name: str, limit_mb: int) -> None:
        self._call(
            "POST",
            f"{self._path(name)}/policy/resources",
            {"memory": {"limit_mb": limit_mb}},
        )

    def exec(
        self,
        name: str,
        argv: Sequence[str],
        stdin: bytes,
        timeout_s: float,
        first_byte_s: float | None = None,
    ) -> bytes:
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

    def _exec_body(self, resp: HttpResponse, url: str) -> bytes:
        """The exec's raw output from its 2xx response: the body itself."""
        return resp.body

    def write_file(
        self, name: str, path: str, data: bytes, timeout_s: float | None = None
    ) -> int | None:
        """Writes `data` over the guest file at `path` in one request (the
        OpenAPI document's `write_file`): an octet-stream PUT whose body is
        exactly the bytes to write and whose only parameter is the required
        `path`. Returns the size the 200's `WriteResponse` reported, or
        None when that body is not a readable one -- a 200 whose body the
        adapter cannot read says nothing about what landed, so the caller's
        own digest gate, not this return value, is what verifies the write.
        `timeout_s`, when given, clamps the request's own window (the
        caller's remaining deadline, the digest exec beside the write being
        clamped the same way). A transport failure or a non-2xx raises, the
        evidence attached like every other call's."""
        sprite_path = self._path(name)
        url = f"{self._api_url}{sprite_path}/fs/write?{urlencode({'path': path})}"
        headers = {
            **self._headers(),
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(data)),
        }
        window = (
            self._timeout_s
            if timeout_s is None
            else min(self._timeout_s, max(timeout_s, 0.0))
        )
        try:
            resp = self._transport.stream(
                "PUT", url, headers, data, StreamWindow(window)
            )
        except BoundaryError as exc:
            mark_failure(exc, "PUT", url, None)
            raise
        return _write_response_size(checked_response("PUT", url, resp))

    def delete(self, name: str) -> None:
        self._call("DELETE", self._path(name))

    def checkpoint(self, name: str, checkpoint_id: str, timeout_s: float) -> str:
        """The Sprites 1 API has no checkpoint operation: the fork-based
        flow is the Sprites 2 beta's capability, selected by
        configuration, and this adapter's answer is the typed refusal a
        4xx carries -- which the fork phase maps to the same
        `CreateRefusedError` a refused create raises, so the review's
        bounded fallback speaks one dialect."""
        raise RefusedError(
            "the Sprites 1 API has no checkpoint operation; the fork-based "
            "review flow needs a backend that has one"
        )

    def fork(
        self, name: str, checkpoint_id: str, new_name: str, timeout_s: float
    ) -> str:
        """See `checkpoint`: the Sprites 1 API has no fork."""
        raise RefusedError(
            "the Sprites 1 API has no fork operation; the fork-based "
            "review flow needs a backend that has one"
        )

    def keep_awake(self, name: str, duration_ms: int) -> None:
        """See `checkpoint`: the Sprites 1 API's hold is the in-Sprite
        task the keepalive module manages, not a control-plane lease."""
        raise RefusedError(
            "the Sprites 1 API has no keep-awake lease; its holds are the "
            "in-Sprite tasks the keepalive module manages"
        )

    def exists(self, name: str) -> bool:
        try:
            self._call("GET", self._path(name))
        except NotFoundError:
            return False
        return True

    def names(self, prefix: str) -> tuple[str, ...]:
        """The organization's Sprites whose name starts with `prefix`, read
        off `GET /v1/sprites`: `sprites` lists a page of them, each with its
        `name`; `has_more` says whether another page follows, and
        `next_continuation_token` names it. An answer in any other shape
        raises, as does a list that does not end: a page read as the whole
        list would report a Sprite that is still running as absent. The
        server filters by `prefix` too, so the list stays short; the filter
        here is the check on it."""
        found: list[str] = []
        query = {"prefix": prefix, "max_results": str(LIST_PAGE_NAMES)}
        for _ in range(LIST_MAX_PAGES):
            listed, following = _names_page(
                self._call("GET", f"/v1/sprites?{urlencode(query)}")
            )
            found += (name for name in listed if name.startswith(prefix))
            if following is None:
                return tuple(dict.fromkeys(found))
            query["continuation_token"] = following
        raise BoundaryError(
            f"the Sprites list did not end within {LIST_MAX_PAGES} pages"
        )

    @property
    def org_key(self) -> str:
        """This client's org identity, as a digest of the API URL and the
        token -- never the token itself: two clients pointed at the same
        org share the identity, and the identity is what a process-wide
        limiter is keyed by. The digest is not a secret and not a
        credential; it only says "same org" or "different org"."""
        seed = f"{self._api_url}\x00{self._token}".encode()
        return f"sprites-{hashlib.sha256(seed).hexdigest()[:16]}"

    def org_limits(self) -> Json:
        """The org's Sprite fleet limits, read off `GET /v1/sprites` --
        the list response's body carries the org's `running_limit` and
        `warm_limit` beside the sprites it lists. The body is returned
        as the JSON object it is; a body that is not one raises the
        same `BoundaryError` every unreadable read-back here raises, so
        a caller that cannot trust the read falls back to its own
        setting instead of capping on a guess."""
        return _read_back(self._call("GET", "/v1/sprites"), "org limits")
