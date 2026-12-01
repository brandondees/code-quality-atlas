# SPDX-License-Identifier: MIT
"""Publish one review's status on its pull request as early as possible.

The service's posting layer publishes only a finished review: a refused or
failed run -- the child's source tree refused for size, the parent's
wall-clock deadline, an exhausted budget -- reaches only the telemetry, and
on the pull request was indistinguishable from a webhook that never arrived
(issue #910: every live review refused on 2026-11-30 posted nothing). This
module is the status layer the issue asks for: an acknowledgement when a
review is admitted and about to run, a refusal or failure notice that names
the reason class, and completion tied to the posted review.

The mechanism here is **one status review** per head -- the surface the
posting token's documented ``pull_requests: write`` already serves, the
same COMMENT-event shape the refused-key error post (D92) established. Its
body is fixed controller text ending in the status marker
``<!-- atlas-service-status: repo#pr#sha -->``; a retry or a redelivery
finds it by that marker (the bot login, the Bot type and the head SHA all
have to match, the way the review dedupe reads its own posts) and updates
it in place through the update-a-review endpoint instead of posting again.
An update GitHub refuses falls back to one further review carrying the
``final`` marker, so a refusal is visible even where the update is not
taken, and never piles past that. Completion updates the head's status
review in place to the finished sentence -- an update adds no
conversation entry, so the conversation still shows one status review,
and the COMMENT review posted beneath it is the completion's content.

A superseded head updates its status review only when it already has one:
a head whose review never started gains no conversation entry for a
supersede. The refusal and failure notices post either way; their
visibility is what the issue asks for. When the review outcome is already
on the pull request -- the real review, or the refused key's error post,
was just accepted -- the caller passes ``covered_by_post`` and the comment
path stays silent, so a refusal never appears twice in the conversation.

Every body is fixed controller text plus the head SHA's first twelve hex
characters. No pull-request content, no model output, and no child log
text is ever echoed: a failure's cause reaches this layer only as one
reason class from `reason_class`, matched against the child's stderr tail
by fixed patterns, and the posted text for each class is written here,
never derived. A status failure is an error string the worker logs and
nothing more -- it never fails, blocks or retries the review itself.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Protocol
from urllib.parse import quote

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_auth import (
    POST_PERMISSIONS,
    POST_WRITABLE,
    AppInstallationTokens,
    normalize_pem_key,
)
from atlas_reviewer.http import HttpResponse, Transport
from atlas_reviewer.ports import BoundaryError, Clock, TokenSource

API_URL = "https://api.github.com"
_JSON = "application/vnd.github+json"
# One status call's socket timeout. The worker calls this on its own
# thread, before the review child starts and after it settles; a hung
# write must not hold a review past a few seconds.
STATUS_TIMEOUT_S = 10.0
# The status review list is walked at most this many pages before the
# search is called cut off: posting a second status review because the
# first sat past an unbounded page walk is the failure the cap prevents.
_MAX_STATUS_PAGES = 10

STARTED = "started"
COMPLETED = "completed"
REFUSED = "refused"
FAILED = "failed"
SUPERSEDED = "superseded"
_PHASES = frozenset({STARTED, COMPLETED, REFUSED, FAILED, SUPERSEDED})

# The reason classes. Each maps to one fixed sentence below; nothing a
# child or a webhook wrote ever reaches the posted text.
SIZE_CAP = "size-cap"
STAGING_REFUSED = "staging-refused"
DEADLINE = "deadline"
BUDGET = "budget"
KEY_REFUSED = "key-refused"
TENANT_REFUSED = "tenant-refused"
CREDENTIALS_REFUSED = "credentials-refused"
FUNDING_UNAVAILABLE = "funding-unavailable"
POST_FAILED = "post-failed"
INTERNAL_ERROR = "internal-error"

# The refusal classes decide the phase a caller that knows only the error
# string gets: a refusal means the review never ran (nothing here judges
# the code); a failure (deadline, post-failed, internal error) means it
# ran and stopped. The partition is `is_refusal`'s and
# `phase_for_error`'s.
_REFUSAL_CLASSES = frozenset(
    {
        SIZE_CAP,
        STAGING_REFUSED,
        BUDGET,
        KEY_REFUSED,
        TENANT_REFUSED,
        CREDENTIALS_REFUSED,
        FUNDING_UNAVAILABLE,
    }
)

# The child's stderr tail the run error carries is untrusted, and only a
# fixed pattern over it may pick a class: the boundary exit whose tail
# names the source-tree refusal, and the over-cap archive within it. The
# matched text itself is never posted.
_SOURCE_TREE_REFUSED = "source tree refused"
_OVER_CAP = "bytes"

_MARKER_PREFIX = "<!-- atlas-service-status: "
_MARKER_SUFFIX = " -->"
_FINAL_MARK = " final"


def status_key(event: PrEvent) -> str:
    """The status idempotency key, the poster's own ``repo#pr#sha`` shape."""
    return f"{event.repo}#{event.pr_number}#{event.head_sha}"


def status_marker_for(key: str) -> str:
    """The HTML marker the head's status review carries in its body."""
    return f"{_MARKER_PREFIX}{key}{_MARKER_SUFFIX}"


def status_final_marker_for(key: str) -> str:
    """The marker of the fallback review a refused in-place update posts."""
    return f"{_MARKER_PREFIX}{key}{_FINAL_MARK}{_MARKER_SUFFIX}"


def reason_class(error: str) -> str:
    """The reason class one run error names, from fixed patterns only.

    The error strings this reads are the ones `service_run.make_runner`
    and the worker produce: the exact ``superseded`` and ``review
    deadline`` labels, the child's exit line whose tail is the child's
    stderr, and the two named refusals. Anything else -- an unexpected
    exception's ``Type: text`` line included -- is the internal-error
    class; a class this mapping cannot name is never invented, and no
    part of the error string itself is ever returned or posted.
    """
    if error == "superseded":
        return SUPERSEDED
    if error == "review deadline":
        return DEADLINE
    if _SOURCE_TREE_REFUSED in error:
        return SIZE_CAP if _OVER_CAP in error else STAGING_REFUSED
    if error.startswith("the tenant path refused"):
        return TENANT_REFUSED
    if error.startswith("could not mint a read token"):
        return CREDENTIALS_REFUSED
    if error.startswith("no funding source is available"):
        return FUNDING_UNAVAILABLE
    return INTERNAL_ERROR


def is_refusal(reason: str) -> bool:
    """True when the reason class means the review never ran."""
    return reason in _REFUSAL_CLASSES


def phase_for_error(error: str) -> tuple[str, str]:
    """The (phase, reason class) one run error publishes as. ``superseded``
    is its own phase; a refusal class is the refused phase (the code was
    not judged); everything else is the failed phase."""
    reason = reason_class(error)
    if reason == SUPERSEDED:
        return SUPERSEDED, ""
    return (REFUSED if is_refusal(reason) else FAILED), reason


_STATUS_HEADER = (
    "> **Atlas review status.** This is the reviewer service's own status "
    "for this pull request, not a review. It says whether the review ran; "
    "the findings, when the review produced any, are the separate COMMENT "
    "review this service posts."
)
_STARTED_SENTENCE = (
    "A review of this pull request's head `{sha12}` has been admitted and "
    "is running. When it finishes, its findings are posted as one advisory "
    "COMMENT review."
)
_SUPERSEDED_SENTENCE = (
    "The review of this pull request's head `{sha12}` did not finish: a "
    "newer push on this pull request took over. The newer head's review "
    "covers it."
)
_COMPLETED_SENTENCE = (
    "The review of head `{sha12}` finished and its advisory COMMENT review "
    "is posted on this pull request."
)

# One fixed sentence per refusal and failure class. Each says what the
# service did, why, and that nothing here is a judgment of the pull
# request -- a refusal is the service's, not the code's.
_REASON_SENTENCES = {
    SIZE_CAP: (
        "The review of head `{sha12}` was refused before it ran: the pull "
        "request's source archive is larger than the service's upload cap, "
        "so no review ran. Nothing here is a judgment of this pull request."
    ),
    STAGING_REFUSED: (
        "The review of head `{sha12}` was refused before it ran: the pull "
        "request's source tree could not be staged within the service's "
        "archive limits, so no review ran. Nothing here is a judgment of "
        "this pull request."
    ),
    BUDGET: (
        "The review of head `{sha12}` was refused before it ran: the "
        "repository's review budget for the day is spent, so no review "
        "ran. Nothing here is a judgment of this pull request."
    ),
    KEY_REFUSED: (
        "The review of head `{sha12}` was refused: the review's model "
        "endpoint refused to serve it, so no review ran. The error notice "
        "on this pull request, when one is present, names the cause."
    ),
    TENANT_REFUSED: (
        "The review of head `{sha12}` was refused: the installation's own "
        "model credentials could not be resolved, so no review ran. "
        "Nothing here is a judgment of this pull request."
    ),
    CREDENTIALS_REFUSED: (
        "The review of head `{sha12}` was refused: a read-only token for "
        "the pull request could not be minted, so no review ran. Nothing "
        "here is a judgment of this pull request."
    ),
    FUNDING_UNAVAILABLE: (
        "The review of head `{sha12}` was refused: no funding source "
        "could serve the review's model call, so no review ran. Nothing "
        "here is a judgment of this pull request."
    ),
    DEADLINE: (
        "The review of head `{sha12}` ran past its wall-clock deadline and "
        "was stopped. It posted no findings; nothing here is a judgment of "
        "this pull request."
    ),
    POST_FAILED: (
        "The review of head `{sha12}` finished, but its advisory comment "
        "could not be posted. Nothing here is a judgment of this pull "
        "request."
    ),
    INTERNAL_ERROR: (
        "The review of head `{sha12}` stopped on an internal error. It "
        "posted no findings; nothing here is a judgment of this pull "
        "request."
    ),
}


def check_summary(event: PrEvent, phase: str, reason: str = "") -> str:
    """The status review's phase sentence: fixed controller text and the
    head SHA's first twelve characters."""
    sha12 = event.head_sha[:12]
    if phase == STARTED:
        return _STARTED_SENTENCE.format(sha12=sha12)
    if phase == SUPERSEDED:
        return _SUPERSEDED_SENTENCE.format(sha12=sha12)
    if phase == COMPLETED:
        return _COMPLETED_SENTENCE.format(sha12=sha12)
    return _REASON_SENTENCES[reason].format(sha12=sha12)


def status_body(event: PrEvent, phase: str, reason: str = "") -> str:
    """The status review's body: the header, the phase's sentence, and the
    marker a retry finds it by. Fixed text only."""
    return "\n\n".join(
        (
            _STATUS_HEADER,
            check_summary(event, phase, reason),
            status_marker_for(status_key(event)),
        )
    )


class StatusSink(Protocol):
    """What the worker calls per status update. `publish` returns the
    error text when the update did not land and an empty string when it
    did (or when there was nothing to do); it never raises."""

    def publish(
        self,
        event: PrEvent,
        phase: str,
        reason: str = "",
        *,
        covered_by_post: bool = False,
    ) -> str: ...


class StatusPublisher:
    """The status layer's GitHub writer: one status review per head, and
    never a raise. `publish` reports what did not land as its return
    value."""

    def __init__(
        self,
        transport: Transport,
        tokens: TokenSource,
        *,
        api_url: str = API_URL,
        timeout_s: float = STATUS_TIMEOUT_S,
        bot_login: str = "",
        scrub: Callable[[str], str] | None = None,
    ) -> None:
        self._transport = transport
        self._tokens = tokens
        self._api_url = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._bot_login = bot_login
        self._scrub = scrub or (lambda text: text)

    def publish(
        self,
        event: PrEvent,
        phase: str,
        reason: str = "",
        *,
        covered_by_post: bool = False,
    ) -> str:
        """One status update, or an empty string when it landed (or when
        there was nothing to do). A refusal or failure the caller says is
        already visible on the pull request (`covered_by_post` -- the real
        review, or the refused key's error post, was just accepted) adds
        no conversation entry; a completion updates the head's existing
        status review in place, creating none when the head has none."""
        if phase not in _PHASES:
            raise ValueError(f"unknown review status phase {phase!r}")
        if phase in {REFUSED, FAILED} and not reason:
            raise ValueError(f"the {phase} phase needs a reason class")
        if covered_by_post:
            return ""
        return self._publish_review(event, phase, reason)

    # -- the comment tier --

    def _publish_review(self, event: PrEvent, phase: str, reason: str) -> str:
        """The one status review per head: created at the acknowledgement,
        updated in place at a terminal state -- the completion included,
        so the entry does not keep claiming a review is running after the
        review it announced has posted. A head with no status review gains
        none from a completion or a supersede: a review that never started
        leaves no conversation entry behind."""
        owner, name = event.repo.split("/", 1)
        base = _repo_base(self._api_url, owner, name)
        url = f"{base}/pulls/{event.pr_number}/reviews?per_page=100"
        marker = status_marker_for(status_key(event))
        final_marker = status_final_marker_for(status_key(event))
        try:
            existing = self._find_review(url, event, (marker, final_marker))
        except _StatusHttpError as exc:
            return f"the status review list failed with HTTP {exc.status}"
        except BoundaryError as exc:
            return f"the status review list failed ({exc})"
        if existing is None:
            if phase in {SUPERSEDED, COMPLETED}:
                return ""
            return self._create_review(url, event, status_body(event, phase, reason))
        body = status_body(event, phase, reason)
        error = self._update_review(base, event, existing, body)
        if error == "" or phase in {STARTED, COMPLETED}:
            # A completion never piles a second review when its in-place
            # update is refused: the posted review beneath the entry is
            # the completion's content either way.
            return error
        # The in-place update was refused. A refusal or a failure must
        # still be visible, so the fallback is one further review carrying
        # the final marker -- never a pile: the final marker is what the
        # next update finds, and a head already carrying it means the
        # notice is already posted.
        try:
            if self._find_review(url, event, (final_marker,)) is not None:
                return ""
        except _StatusHttpError as exc:
            return f"{error}; the fallback's list failed with HTTP {exc.status}"
        except BoundaryError as exc:
            return f"{error}; the fallback's list failed ({exc})"
        fallback_error = self._create_review(
            url, event, body.replace(marker, final_marker)
        )
        return f"{error}; {fallback_error}" if fallback_error else ""

    def _create_review(self, url: str, event: PrEvent, body: str) -> str:
        """One create-a-review call, as an error string. The event is the
        COMMENT the poster always sends; the status never sends another."""
        try:
            self._request(
                "POST", url, self._tokens.token(), _review_payload(event, body)
            )
        except _StatusHttpError as exc:
            return f"the status review was refused with HTTP {exc.status}"
        except BoundaryError as exc:
            return f"the status review failed ({exc})"
        return ""

    def _update_review(
        self, base: str, event: PrEvent, review_id: int, body: str
    ) -> str:
        """One in-place body update, as an error string. The endpoint is
        the update-a-review one; an event that is not COMMENT is never
        sent, the poster's own rule."""
        try:
            self._request(
                "PUT",
                f"{base}/pulls/{event.pr_number}/reviews/{review_id}",
                self._tokens.token(),
                {"body": body},
            )
        except _StatusHttpError as exc:
            return f"the status review update was refused with HTTP {exc.status}"
        except BoundaryError as exc:
            return f"the status review update failed ({exc})"
        return ""

    def _find_review(
        self, url: str, event: PrEvent, markers: tuple[str, ...]
    ) -> int | None:
        """The review this App posted for this head carrying one of the
        markers, or None. The bot login, the Bot type and the head SHA all
        have to match -- planting the marker on another review suppresses
        nothing (the review dedupe's rule). A list cut off at the page cap
        is an error, never a second post."""
        page_url: str | None = url
        pages = 0
        while page_url is not None and pages < _MAX_STATUS_PAGES:
            response = self._request("GET", page_url, self._tokens.token(), None)
            try:
                items = json.loads(response.body)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise BoundaryError("the status review list returned non-JSON") from exc
            if not isinstance(items, list):
                raise BoundaryError("the status review list returned a non-array")
            for item in items:
                found = _bot_review(item, markers, event.head_sha, self._bot_login)
                if found is not None:
                    return found
            pages += 1
            page_url = _next_page(self._api_url, page_url, response)
        if page_url is not None:
            raise BoundaryError(
                "the status review list was cut off before the search finished"
            )
        return None

    def _request(
        self, method: str, url: str, token: str, payload: object
    ) -> HttpResponse:
        """One GitHub call; a non-2xx response raises, with its status as
        data and its body never echoed."""
        body = None if payload is None else json.dumps(payload).encode()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": _JSON,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "code-quality-atlas-reviewer",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        response = self._transport.request(method, url, headers, body, self._timeout_s)
        if not 200 <= response.status < 300:
            raise _StatusHttpError(response.status)
        return response


class _StatusHttpError(Exception):
    """One GitHub response whose status the caller reads. The status code
    is carried as data; the response's body is never echoed into an error
    string."""

    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status


def _review_payload(event: PrEvent, body: str) -> dict[str, object]:
    """The create-a-review payload the status layer sends: the same
    COMMENT event the poster always sends, no inline comments, the body
    carrying the status marker."""
    return {"commit_id": event.head_sha, "body": body, "event": "COMMENT"}


def _bot_review(
    item: object, markers: tuple[str, ...], sha: str, bot_login: str
) -> int | None:
    """The review id when `item` is this App's review of this head carrying
    one of the markers, or None. The same rule the review dedupe reads its
    own posts by; it is written here rather than imported because
    `service_post` imports `service`, and `service` imports this module."""
    if not bot_login or not isinstance(item, dict) or item.get("commit_id") != sha:
        return None
    user = item.get("user")
    if not isinstance(user, dict) or user.get("type") != "Bot":
        return None
    if user.get("login") != bot_login:
        return None
    body, review_id = item.get("body"), item.get("id")
    if not isinstance(body, str) or not any(marker in body for marker in markers):
        return None
    if isinstance(review_id, bool) or not isinstance(review_id, int):
        return None
    return review_id


def _next_page(api_url: str, url: str, response: HttpResponse) -> str | None:
    """The ``Link: rel="next"`` URL when it stays on this API host's path
    space, else None. A link pointing anywhere else is a boundary error,
    the list walkers' rule: the token must never follow one off the API."""
    from atlas_reviewer.pagination import next_link

    link = next_link(response.header("Link"))
    if link is not None and not link.startswith(f"{api_url.rstrip('/')}/"):
        raise BoundaryError("refusing a status-review-list link off the API")
    return link


def _repo_base(api_url: str, owner: str, name: str) -> str:
    return f"{api_url}/repos/{quote(owner, safe='')}/{quote(name, safe='')}"


def status_publisher_from_env(
    env: Mapping[str, str],
    repositories: tuple[str, ...],
    *,
    transport: Transport,
    clock: Clock,
) -> StatusPublisher:
    """The status publisher for one installation, from the same App
    credentials the poster resolves. The review-tier token source is its
    own mint of the posting permission, scoped to the allowlist's
    repositories -- the poster's cached token is not shared, and a second
    mint an hour costs nothing."""
    app_id = _required(env, "ATLAS_GITHUB_APP_ID")
    private_key = normalize_pem_key(_required(env, "ATLAS_GITHUB_APP_PRIVATE_KEY"))
    installation = _required(env, "ATLAS_GITHUB_INSTALLATION_ID")
    if (
        not installation.isascii()
        or not installation.isdigit()
        or int(installation) < 1
    ):
        raise ValueError("ATLAS_GITHUB_INSTALLATION_ID must be a positive integer")
    slug = _required(env, "ATLAS_GITHUB_APP_SLUG")
    if not slug.isascii() or not slug.replace("-", "").isalnum():
        raise ValueError("ATLAS_GITHUB_APP_SLUG must be an App slug")
    tokens = AppInstallationTokens(
        transport,
        clock,
        app_id=app_id,
        private_key=private_key,
        installation_id=int(installation),
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        repositories=repositories,
    )
    return StatusPublisher(
        transport,
        tokens,
        bot_login=f"{slug}[bot]",
    )


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ValueError(f"posting a review needs the {name} environment variable")
    return value
