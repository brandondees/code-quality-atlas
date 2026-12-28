# SPDX-License-Identifier: MIT
"""The small interfaces every adapter implements. No I/O here.

Each port has one fake/offline implementation (used by tests and
`--dry-run`) and at most one live one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from contextvars import copy_context
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol

from atlas_reviewer.prompt import LoadedLens, Prompt, UntrustedBlock
from atlas_reviewer.redact import RedactedText, redact

if TYPE_CHECKING:
    from atlas_reviewer.http import HttpResponse

Json = Mapping[str, Any]


def context_target(
    fn: Callable[..., Any], *args: Any, **kwargs: Any
) -> Callable[[], Any]:
    """A thread target that runs ``fn`` under the context this thread held
    when the target was built.

    A thread inherits no span context, so an event recorded on one -- the
    runner's watchdog timer, a probe's concurrent runners -- would land in
    an orphan one-span trace instead of under the span that was open when
    the thread was created. The same capture
    ``tracing.submit_with_review_context`` does for pool workers; this
    lives in ``ports`` because the runner builds threads and must not
    import the trace module (``tracing`` imports ``bridge``, which imports
    ``runner``).
    """
    ctx = copy_context()
    return partial(ctx.run, partial(fn, *args, **kwargs))


class BoundaryError(RuntimeError):
    """An external API (GitHub, Sprites, a model provider) failed or
    returned something this service cannot use."""

    reported_cost: Decimal | None = None
    """The cost the served response's usage priced, attached by an adapter
    that raises after pricing a 200 (D92's fix round): the settle at the
    raise site can then book the real bill instead of guessing. None when
    no response was priced -- a transport failure, a status refusal, a
    body that never parsed far enough to price."""

    endpoint: str = ""
    """The failed request's method and URL, named by the adapter that
    raised, with any query string and credential left out. Empty when the
    failure has no request of its own to name."""

    http_status: int | None = None
    """The HTTP status the failure's response carried, when one arrived;
    None for a transport failure the server never answered."""

    cut_answer: HttpResponse | None = None
    """The status and headers of a non-2xx answer whose body did not
    arrive whole, with an empty body, attached by `UrllibTransport` and the
    tenant endpoint's transport. The
    server's verdict is known even though its words are not, so a caller
    that decides on the status reads it here (`http.known_answer`)."""

    retry_after_s: float | None = None
    """The wait a refused model call's Retry-After named, already capped
    (`completions.named_wait`), for the lens loop's own retry."""

    request_id: str = ""
    """The request id the failed response's headers named, when it sent
    one -- the handle a provider's own logs are searched by."""

    body_excerpt: str = ""
    """A short excerpt of the error response's body, attached by the
    adapter that holds one (issue #926): the provider's own words about
    the failure, for the trace span and the internal failure details.
    Raw text -- every surface that renders it scrubs it first, and the
    posted comment renders no lens failure text at all. Empty when the
    failure has no response body to excerpt."""

    retryable: bool | None = None
    """The `retryable` field the error body itself carried (the Sprites
    MessageError schema: whether retrying the same request may succeed),
    when the body was a readable one carrying a boolean. True agrees with
    a retryable status; False overrides one -- the server's own word that
    the same request will not succeed, which every retry loop treats as
    final. None -- no body, an unreadable body, no such field -- leaves
    the caller's status-based read in charge."""


ERROR_BODY_CHARS = 200
"""The bound on an error response's body excerpt: enough to name the
failure, never a transcript."""

_EXCERPT_SCAN_BYTES = 8 * 1024
"""The body prefix `body_excerpt` decodes and scrubs, in bytes (issue
#1048): the longest shape the scrubber's patterns know end-to-end is a
PEM private-key block, which runs to a few KiB even for a 4096-bit RSA
key; 8 KiB is generous headroom over that. The transport's own read cap
(`DEFAULT_MAX_BYTES`, `http.py`) is 50 MiB, so without this bound a large
error body pays for a full UTF-8 decode and several regex passes --
including the unbounded-lookahead `_LOOSE_VALUE`/`_ASSIGNMENT` patterns --
just to show `ERROR_BODY_CHARS` of it. Bounding the scan, not just the
final cut, keeps that cost proportional to the excerpt actually shown."""

_TOKEN_TAIL = re.compile(r"[A-Za-z0-9._~+/=-]+$")
"""A token-like run at a cut's end: the union of the credential character
classes the shape scrubber's patterns know -- the bearer token's
`._~+/=`, the JWT's dot segments, the model key's `_-`, the Sprites
token's slash-separated segments -- so a cut can never leave a fragment
of any shape the scrubber knows."""

_NON_SPACE_TAIL = re.compile(r"\S+$")
"""A non-whitespace run at the scan window's own boundary (issue #1048,
round-2 review of #1193): broader than `_TOKEN_TAIL`, because an
assignment-shaped value (`redact._ASSIGNMENT`/`_LOOSE_VALUE`) allows
punctuation `_TOKEN_TAIL` doesn't cover (e.g. `!`) -- a `password=abc!`
window cut has a non-token `!` as its last byte, which `_TOKEN_TAIL`
alone would read as "the window already ends on a boundary" and wrongly
skip the backout, leaving `password=abc` (too short for `_ASSIGNMENT`'s
own 8-character minimum to catch) in the excerpt. `_TOKEN_TAIL` is still
safe for the *final* cut below: by the time that cut runs, `redact()`
has already scrubbed the complete text, so a known shape is never split
there. The window cut runs *before* `redact()` ever sees the text, so it
can't rely on the scrubber having already redacted a value straddling
the boundary -- it has to drop the whole ambiguous tail itself."""

_QUOTE_OPENER = re.compile(r"[=:]\s*([\"'])")
"""A quote that opens an assignment's value (`key="`, `key: '`,
`{"key": "`): the only quotes the window cut treats as opening a value
that could hold spaces (issue #1048, quoted-secret follow-up), so a
prose apostrophe (`it's`) never reads as one."""

_KEY_TAIL = re.compile(r"""(?:(["'])[\w.\-\[\]]*\1|[\w.\-\[\]]*)\s*[=:]$""")
"""The `key=` / `key:` (or `"key":`) run ending a bounded tail, backed out
together with the open value so the excerpt never ends on a bare key.
A quoted key needs both its quotes, so the closing quote of the
previous value (`"abc"password="`) is not reused as a key quote
(round-2 review of #1197). Searched only over
`_KEY_WINDOW` characters, because an unanchored search from every offset
of a long word-class run is quadratic on a body the remote server
controls (round-1 review of #1197)."""

_KEY_WINDOW = 128
"""How far back from a value's opener the key is looked for. A key name
longer than this is not a real key, so the bound loses nothing."""


class ContentFilterError(BoundaryError):
    """The provider ended a model turn with `finish_reason=content_filter`:
    its own filter stopped the output, so the request was served (and may
    be priced) but nothing usable came back. Resending the identical
    request has failed the same way (D1302's live runs), so the lens loop
    retries the whole attempt instead, with the retry preamble changing
    the request, and names the lens a coverage gap if that also fails."""


def _drop_open_quoted_value(text: str) -> str:
    """`text` with its trailing still-open quoted assignment value (and
    the key before it) removed, or `text` unchanged when no value is open.

    Issue #1048, quoted-secret follow-up: the scan window can end inside a
    quoted multi-word value (`password="correct horse`). The scrubber
    redacts the complete `password="correct horse battery"` but has no
    shape for the cut-off prefix, and `_NON_SPACE_TAIL` only backs out the
    last word -- so `password="correct` would survive into the excerpt.
    Walk the text the way a reader would: an opener-style quote opens a
    value, the same quote character (not backslash-escaped) closes it,
    and a value still open at the end is dropped from its key onward
    (the key's own quotes included)."""
    quote = ""
    opened_at = -1
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        else:
            match = _QUOTE_OPENER.match(text, i)
            if match is not None:
                quote = match.group(1)
                opened_at = i
                i = match.end()
                continue
        i += 1
    if not quote:
        return text
    start = max(0, opened_at - _KEY_WINDOW)
    key = _KEY_TAIL.search(text, start, opened_at + 1)
    if key is None or (start > 0 and key.start() == start):
        # No key, or the match begins at the window's own edge: the run
        # before the opener is longer than the window, so it may be a
        # credential, not a key (round-2 review of #1197: a 140-character
        # token before `: "open value` was cut to its last 128 characters,
        # leaving a prefix too short for the scrubber). Keep that run
        # whole for the scrubber and drop only the `=`/`:` and the value.
        return text[:opened_at].rstrip()
    return text[: key.start()].rstrip()


def is_directory_listing(raw: bytes) -> bool:
    """Whether a raw contents-API read answered a directory: the API sends
    a JSON array of entries then, the raw accept ignored. A file that merely
    opens with a ``[`` (a Markdown badge link) fails the parse."""
    if raw.lstrip()[:1] != b"[":
        return False
    try:
        return isinstance(json.loads(raw), list)
    except ValueError:
        return False


BODY_DETAIL_MARKER = " (body: "
"""The separator a failure detail writes before the error's body excerpt
(`lens_loop._failure_detail`). The controller part of a detail -- the
message, status and safe URL -- never contains it, so any check that
must not read provider text cuts here. The excerpt inside is
length-prefixed (`[n]`), so the cut is exact even in a detail that joins
several failures' texts around one consolidated excerpt."""


def body_excerpt(body: bytes | None) -> str:
    """The error response's first characters, whitespace-flattened and
    bounded, for the trace span and the internal failure details (issue
    #926). Empty when the failure carried no body. Only the first
    `_EXCERPT_SCAN_BYTES` of the body are decoded and scrubbed (issue
    #1048): that window holds any shape the scrubber's patterns know in
    full, so the redaction guarantee below is unchanged, but the work
    stays bounded instead of scaling with a body the transport let
    through at up to 50 MiB. When the window itself is the cut (the body
    is longer than the window) *and* a non-whitespace run actually
    straddles it, that whole trailing run is backed out of the decoded
    text *before* it reaches the scrubber, the same shape of fragment
    the final cut below guards against -- otherwise a credential or an
    assignment-shaped value split by the window, not the final cut,
    could be too short for the scrubber's own patterns to recognise
    (`_NON_SPACE_TAIL`'s own docstring has the `password=abc!defgh`
    repro that motivated using it here instead of `_TOKEN_TAIL`), and a
    body whose flattened, window-cut text is already under
    `ERROR_BODY_CHARS` would reach `return text` without ever exercising
    that cut's own backout.
    The flattened body is scrubbed of its known credential shapes before
    the cut (issue #1047): a secret the shape scrubber knows is redacted
    whole, so no cut can split it, and the rest stays raw for the
    surfaces to scrub again. The bound then backs out of any token-like
    run it would split -- unless the cut already ends on a boundary,
    where nothing is split and the final word stands -- or, when the
    whole cut is one run, the excerpt is dropped rather than shipped
    split."""
    if not body:
        return ""
    window_cut = len(body) > _EXCERPT_SCAN_BYTES
    text = " ".join(
        body[:_EXCERPT_SCAN_BYTES].decode("utf-8", errors="replace").split()
    )
    if window_cut:
        # A word or value only straddles the window if the last byte the
        # window keeps AND the first byte it drops are both non-space;
        # decoded one at a time so an incomplete multi-byte sequence at
        # either edge reads as a replacement character, which also
        # counts as non-space (the conservative direction: back out when
        # uncertain). When the window's own last byte is already
        # whitespace, whatever preceded it ended inside the window on
        # its own, and the final word stands -- the same "ends on a
        # boundary" case the final cut below makes (round-2 review nit
        # on #1191).
        edge = body[_EXCERPT_SCAN_BYTES - 1 : _EXCERPT_SCAN_BYTES].decode(
            "utf-8", errors="replace"
        )
        dropped_byte = body[_EXCERPT_SCAN_BYTES : _EXCERPT_SCAN_BYTES + 1].decode(
            "utf-8", errors="replace"
        )
        if not edge.isspace() and not dropped_byte.isspace():
            text = _NON_SPACE_TAIL.sub("", text).rstrip()
        text = _drop_open_quoted_value(text)
    text = redact(text).text
    if len(text) <= ERROR_BODY_CHARS:
        return text
    cut = text[:ERROR_BODY_CHARS]
    following = text[ERROR_BODY_CHARS : ERROR_BODY_CHARS + 1]
    if following and _TOKEN_TAIL.match(following) is None:
        # The next character already ends the run: the cut sits on a
        # boundary and backs out of nothing.
        return cut
    run = _TOKEN_TAIL.search(cut)
    if run is None:
        return cut
    if run.start() == 0:
        return ""
    return cut[: run.start()].rstrip()


def with_body_excerpt(error: BoundaryError, excerpt: str) -> BoundaryError:
    """Attach the response body's excerpt to the error it caused."""
    error.body_excerpt = excerpt
    return error


_ENVELOPE_LENGTH = re.compile(r"\[(\d+)\]")


def split_body_detail(detail: str) -> tuple[str, str | None]:
    """A failure detail's controller part and its body excerpt, by the
    envelope `lens_loop._failure_detail` writes: the message first, then
    the excerpt length-prefixed. One parser serves every reader -- the
    limit label's controller-text check here, and the failed-calls join's
    excerpt consolidation in `lens_loop`. A detail without the envelope
    is all controller text; an envelope that does not parse -- or whose
    declared length does not land on its closing paren -- fails closed to
    the controller head, dropping the marker's tail."""
    cut = detail.find(BODY_DETAIL_MARKER)
    if cut < 0:
        return detail, None
    head = detail[:cut]
    rest = detail[cut + len(BODY_DETAIL_MARKER) :]
    length = _ENVELOPE_LENGTH.match(rest)
    if length is None:
        return head, None
    start = length.end()
    declared = int(length.group(1))
    excerpt = rest[start : start + declared]
    after = rest[start + declared :]
    if not after.startswith(")"):
        # A declared length that does not land on the envelope's closing
        # paren is not our envelope: fail closed to the controller head,
        # the same trade the no-length branch makes -- in the
        # `_failed_calls` join a malformed failure's tail then drops from
        # the joined ledger line. Cutting at the marker is what keeps
        # provider text out of the limit label's checks.
        return head, None
    return head + after[1:], excerpt


def controller_detail(detail: str) -> str:
    """The detail's controller part: a failure detail carries the error's
    message first and the body excerpt after `BODY_DETAIL_MARKER`, and any
    check that must not read provider text -- a limit-stop label, say --
    reads only what comes before it. The excerpt is length-prefixed, so
    the cut is exact whatever the excerpt contains; an envelope that does
    not parse fails closed to the text before the marker."""
    controller, _ = split_body_detail(detail)
    return controller


def readable_detail(detail: str) -> str:
    """The detail as the ledger renders it: the envelope's length prefix
    is the parser's bookkeeping, not text a reader needs, so the rendered
    detail reads `message (body: excerpt)` with no prefix."""
    return _ENVELOPE_IN_DETAIL.sub(r"\1", detail)


_ENVELOPE_IN_DETAIL = re.compile(r"( \(body: )\[\d+\]")


class KeyRefusedError(BoundaryError):
    """The model endpoint refused the key: credit exhausted (HTTP 402) or
    the authentication refusal (401). A 403 is deliberately not this: a
    provider can return it for a request whose input was flagged, which is
    a per-request refusal, not a key problem (D92's fix round 3). A review
    error, not a spend (D92): the review stops at once, the refusal is
    never retried, and no later
    model call is made. `review_error` is the fixed cause text the draft
    and the posted error name -- no key material and no response body in
    it."""

    def __init__(self, message: str, *, review_error: str) -> None:
        super().__init__(message)
        self.review_error = review_error


# The fixed cause texts a refused key's review error carries (D92):
# controller-made, so the draft and the posted error name the cause
# without echoing anything the endpoint sent. 401 is the authentication
# refusal; a 403 stays a per-call boundary error (D92's fix round 3).
KEY_OUT_OF_CREDIT = "model key out of credit"
KEY_AUTH_REFUSED = "model key refused"


class ByokRefusedError(BoundaryError):
    """The key does not count BYOK spend, and this model response is not
    an explicit non-BYOK call. A caller that turns some other
    `BoundaryError` into a skipped part or a fallback pick re-raises this
    one: the review stops, and no later model call is made.

    `turns` and `tools` start empty. The lens loop fills them with the
    turns and tool calls completed before the refusal, so the ledger
    attempt records that work."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.turns = 0
        self.tools: tuple[Any, ...] = ()
        # D80's execution counts the loop fills alongside the turns and
        # tools, so the ledger line a Byok refusal finishes records what
        # the attempt executed before the refusal.
        self.test_runs = 0
        self.mutants_survived = 0


class NotFoundError(BoundaryError):
    """The external resource does not exist (HTTP 404)."""


class KnownAbsentError(NotFoundError):
    """A resource the offline fixture names as expired and unrestorable
    (its `known-absent-logs.json`). Only `FixtureGitHub` raises it; the
    live client never does, so a live 404 stays a `NotFoundError`."""


class RefusedError(BoundaryError):
    """The server answered with a 4xx other than 404: it refused the
    request and did not act on it."""


class RateLimitedError(RefusedError):
    """The server answered HTTP 429: it refused for rate, not for the
    request itself, so the same request may succeed later. `retry_after`
    is the seconds the response asked for -- the Retry-After header, or
    the body's own `retry_after_seconds` when the header is absent or
    unreadable and the body names one -- and `error_code` is the body's
    own `error` code when it carried one (the Sprites 429 bodies name
    `concurrent_sprite_limit_exceeded` and
    `sprite_creation_rate_limited`), so a caller can tell a full org
    from a throttled creation rate instead of guessing from the
    status alone."""

    def __init__(
        self,
        message: str,
        retry_after: float | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after = retry_after
        self.error_code = error_code


class ResponseTooLargeError(BoundaryError):
    """A download exceeded the byte cap the caller set for it."""


class HeadMovedError(BoundaryError):
    """The pull request's head is no longer the commit to review: a newer
    push won the race with the fetch. Nothing is wrong with either."""


class SourceRefusedError(BoundaryError):
    """The pull request's source tree is outside the archive limits, so no
    review of it can start."""


class SourceTooLargeError(SourceRefusedError, ResponseTooLargeError):
    """One tree's archive is over the upload cap itself, not one of the
    limits on what it unpacks to."""


# The review child's own exits for the three above: the service reads why a
# review never ran from the exit, not from what the child printed (#1382).
EXIT_HEAD_MOVED, EXIT_SOURCE_REFUSED, EXIT_SOURCE_TOO_LARGE = 8, 9, 10


class TransportError(BoundaryError):
    """A model call failed on the transport, before any response arrived:
    DNS, connect, write, or a read that never completed. Distinct from a
    model error, which is a response the provider or model produced."""


class TransportTimeoutError(TransportError):
    """A socket operation of the request timed out: the read side of the
    exchange, not the model's answer."""


class StreamTimeoutError(BoundaryError):
    """A streamed response stopped arriving. `received` is every body byte
    that did arrive, `first_byte` says the wait that ran out was the one
    for the first of them, and `response_status`, when the status line had
    already arrived, is the status the server was answering with -- the
    server's own word on what it did with the request, readable before the
    body ever completed."""

    def __init__(
        self,
        message: str,
        received: bytes = b"",
        *,
        first_byte: bool = False,
        response_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.received = received
        self.first_byte = first_byte
        self.response_status = response_status

    @property
    def refused(self) -> bool:
        """The status line already refused the request: a 4xx other than
        a 429, whose Retry-After rides in headers the stall did deliver.
        Retrying only replays the refusal."""
        status = self.response_status
        return status is not None and 400 <= status < 500 and status != 429


class Clock(Protocol):
    def now(self) -> datetime: ...

    def monotonic(self) -> float: ...


class TokenSource(Protocol):
    """Hands out a GitHub token. The live source mints short-lived App
    installation tokens; a fixed token exists only in `fakes`, for tests."""

    def token(self) -> str: ...


class SecretTokenSource(TokenSource, Protocol):
    """A token source that can also report everything it holds -- the
    signing key and every token it has minted -- for a log scrubber. A
    plain `TokenSource` hands out tokens and nothing more; a source whose
    owner registers its mints with the redactor needs this shape. The
    live source is `AppInstallationTokens`."""

    def secrets(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class Listing:
    """Every entry of one paginated GitHub list, up to the page cap.
    `truncated` means a further page existed and was not read."""

    items: tuple[Json, ...]
    truncated: bool
    pages_read: int


class GitHubReader(Protocol):
    """Read-only GitHub access. There is deliberately no write method."""

    def get_pull(self, repo: str, number: int) -> Json: ...

    def get_pull_diff(self, repo: str, number: int) -> str: ...

    def list_check_runs(self, repo: str, sha: str) -> Listing: ...

    def list_pull_commits(self, repo: str, number: int) -> Listing: ...

    def list_workflow_runs(self, repo: str, branch: str) -> Listing: ...

    def list_workflow_runs_at(self, repo: str, sha: str) -> Listing: ...

    def list_run_jobs(self, repo: str, run_id: int) -> Listing: ...

    def list_run_artifacts(self, repo: str, run_id: int) -> Listing: ...

    def get_job_logs(self, repo: str, job_id: int, max_bytes: int) -> bytes: ...

    def download_artifact(
        self, repo: str, artifact_id: int, max_bytes: int
    ) -> bytes: ...

    def get_tarball(self, repo: str, sha: str, max_bytes: int) -> bytes: ...

    def get_issue(self, repo: str, number: int) -> Json: ...

    def list_issue_comments(self, repo: str, number: int) -> Listing: ...

    def list_review_comments(self, repo: str, number: int) -> Listing: ...

    def list_reviews(self, repo: str, number: int) -> Listing: ...

    def get_compare(self, repo: str, base: str, head: str) -> Json: ...

    def get_repository(self, repo: str) -> Json: ...

    def get_file(self, repo: str, ref: str, path: str, max_bytes: int) -> bytes: ...


# The adapter families behind the one `SpritesApi` port. The default is
# the Sprites 1 organization the service has always run on; `sprites2`
# selects the beta organization's adapter, so switching back is
# configuration, not a code deploy.
BACKEND_SPRITES1 = "sprites1"
BACKEND_SPRITES2 = "sprites2"

# How a backend keeps a runner awake across the controller's quiet
# stretches (a model turn runs on the controller, and a Sprite pauses
# after about 30 seconds without activity): `tasks` holds it with the
# in-Sprite Tasks API (the Sprites 1 image's `/.sprite/api.sock`),
# `lease` takes the control-plane `keep_awake` lease before the first
# long-running command and never asks the guest Tasks API -- the beta
# image carries the socket file but its Tasks POST fails (the 2026-12-09
# live review). An api that names no wakefulness reads as `tasks`, so the
# fakes and every existing consumer keep the behavior they were built
# with.
WAKEFULNESS_TASKS = "tasks"
WAKEFULNESS_LEASE = "lease"
WAKEFULNESSES = frozenset({WAKEFULNESS_TASKS, WAKEFULNESS_LEASE})


class SpritesApi(Protocol):
    """The outside (control-plane) Sprites API. Only the controller holds
    it; nothing running inside a Sprite ever sees its credential."""

    def create(self, name: str) -> None: ...

    def set_network_policy(self, name: str, rules: Sequence[Json]) -> None: ...

    def get_network_policy(self, name: str) -> Json: ...

    def set_memory_limit(self, name: str, limit_mb: int) -> None: ...

    def checkpoint(self, name: str, checkpoint_id: str, timeout_s: float) -> str:
        """The Sprites 2 beta's checkpoint of a prepared runner's disk
        (the fork flow's source). A backend without the operation raises:
        the fork-based flow is a backend's own capability, and a
        deployment selects it by configuration."""
        ...

    def fork(
        self, name: str, checkpoint_id: str, new_name: str, timeout_s: float
    ) -> str:
        """Fork `new_name` from `name`'s checkpoint; returns the new
        Sprite's name. A backend without the operation raises."""
        ...

    def keep_awake(self, name: str, duration_ms: int) -> None:
        """The lease that holds a runner awake across the model turns
        between its execs, at most the documented hour. A backend without
        the operation raises."""
        ...

    def exec(
        self,
        name: str,
        argv: Sequence[str],
        stdin: bytes,
        timeout_s: float,
        first_byte_s: float | None = None,
    ) -> bytes:
        """Raises `StreamTimeoutError` when no output byte arrives within
        `first_byte_s` or the whole response takes longer than `timeout_s`."""
        ...

    def write_file(
        self, name: str, path: str, data: bytes, timeout_s: float | None = None
    ) -> int | None:
        """Writes `data` over the guest file at `path` in one request.
        Returns the size the response reported, or None when it named none;
        the caller verifies the written bytes against the digest it holds.
        `timeout_s`, when given, clamps the request's own window to the
        caller's remaining deadline. Raises `NotFoundError` where the
        write endpoint is absent (an API without it answers 404), so a
        caller can fall back to the exec path."""
        ...

    def delete(self, name: str) -> None: ...

    def exists(self, name: str) -> bool: ...

    def names(self, prefix: str) -> tuple[str, ...]:
        """Every Sprite of the organization whose name starts with
        `prefix`. Raises when the list cannot be read to its end, so an
        empty answer means there is none."""
        ...


class RunnerLedger(Protocol):
    """Durable record of runners that may still exist, written *before*
    create so a crashed controller's runners can be swept later."""

    def record(self, name: str) -> None: ...

    def clear(self, name: str) -> None: ...

    def pending(self) -> tuple[str, ...]: ...

    def backends(self) -> dict[str, str | None]:
        """Each pending name's sandbox-backend annotation, None for a
        record written before annotations existed (the default backend's
        era). The sweep reads it so a 404 from one organization never
        clears another organization's record."""


class ModelProvider(Protocol):
    name: str

    def complete(self, prompt: Prompt) -> str: ...

    def usage_lines(self) -> tuple[str, ...]:
        """One line per model call made (or refused), with cost."""
        ...


@dataclass(frozen=True)
class ReviewRequest:
    repo: str
    pr_number: int
    head_sha: str
    blocks: tuple[UntrustedBlock, ...]
    lenses: tuple[LoadedLens, ...] = ()
    lens_coverage: str = ""


@dataclass(frozen=True)
class PickRequest:
    """One lens-picker call: `instructions` is trusted controller text, and
    `blocks` carry the PR's paths and text as untrusted data."""

    repo: str
    pr_number: int
    head_sha: str
    instructions: str
    blocks: tuple[UntrustedBlock, ...]


@dataclass(frozen=True)
class Narrative:
    harness: str
    provider: str
    text: RedactedText


class ReviewHarness(Protocol):
    """Drives the skill bundle against one review request."""

    name: str

    def review(self, request: ReviewRequest) -> Narrative: ...

    def pick(self, request: PickRequest) -> str:
        """The lens picker's raw reply: untrusted model output."""
        ...

    def prompt_tokens(self, request: ReviewRequest) -> int:
        """The input-token bound `review` would send for this request."""
        ...

    def usage_lines(self) -> tuple[str, ...]: ...
