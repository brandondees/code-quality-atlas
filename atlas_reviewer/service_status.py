# SPDX-License-Identifier: MIT
"""Publish one review's status on its pull request as early as possible.

The service's posting layer publishes only a finished review: a refused or
failed run -- the child's source tree refused for size, the parent's
wall-clock deadline, an exhausted budget -- reached only the telemetry, and
on the pull request was indistinguishable from a webhook that never arrived
(issue #910: every live review refused on 2026-11-30 posted nothing). This
module is the status layer the issue asks for: an acknowledgement when a
review is admitted and about to run, a refusal or failure notice that names
the reason class, and completion tied to the posted review.

Two mechanisms, in preference order:

**A check run** at the head SHA -- ``in_progress`` at the acknowledgement,
then one completed run with the conclusion the outcome maps to (``success``
when the COMMENT review is posted, ``neutral`` for a refusal or a
superseded head, ``failure`` for a review worker that stopped, a
deadline, a comment that never landed, or an internal error) and a short
summary naming the reason class. The run is found by name and App at the head before it is
created, so a retry or a redelivered webhook updates the same run
instead of creating a second one. Creating or updating one needs the
App's ``checks: write`` permission, which the deployed App's
documented grant does not name (`deploy-service.md` records
``pull_requests: write`` as the only write and reads on the rest): the
token is minted for it anyway, and a capability-shaped refusal -- a mint
GitHub answers with a non-rate-limited 401, 403 or 404, a minted token
that comes back without the write, or a non-rate-limited 401, 403 or 404
on the check-run endpoints -- degrades this publisher to the comment path
for the rest of the process, while a rate-limited 403 (GitHub's
secondary limits, and exhausted primary limits, fire on exactly these
writes), a transport failure, a server-side mint error, and a mint
response this caller failed to read are that update's error, and the
next update retries the tier. Granting ``checks: write`` on the App is
what would keep the check-run path up after a restart.

**One status review** per head as the comment path -- the surface the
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
supersede, while its check run -- which never enters the conversation --
is still closed as ``neutral``. The refusal and failure notices post
either way; their visibility is what the issue asks for. When the review
outcome is already on the pull request -- the real review, or the refused
key's error post, was just accepted -- the caller passes
``covered_by_post`` and the comment path posts nothing, so a refusal never
appears twice in the conversation. A status review the head already has is
updated at every end, also then and beside a check run that landed: it said
that a review is running, and one that has ended must not go on saying so.

Every body is fixed controller text plus the head SHA's first twelve hex
characters. No pull-request content, no model output, and no child log
text is ever echoed: a failure's cause reaches this layer only as one of
the reason classes below, set where the failure was made (`ReviewRun.reason`,
#1382), and the posted text for each class is written here, never derived.
`reason_class` reads the class off an error text that came without one. A status failure is an error string the worker logs and
nothing more -- it never fails, blocks or retries the review itself.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import NamedTuple, Protocol
from urllib.parse import quote

from atlas_reviewer import skip_causes
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_auth import (
    POST_PERMISSIONS,
    POST_WRITABLE,
    STATUS_CHECK_PERMISSIONS,
    STATUS_CHECK_WRITABLE,
    AppInstallationTokens,
    MintError,
    PermissionRefusedError,
    normalize_pem_key,
)
from atlas_reviewer.http import HttpResponse, Transport
from atlas_reviewer.notes import COVERAGE_GAPS
from atlas_reviewer.ports import (
    BoundaryError,
    Clock,
    SecretTokenSource,
    TransportError,
)
from atlas_reviewer.service_admit import valid_app_slug

API_URL = "https://api.github.com"
_JSON = "application/vnd.github+json"
# One status call's socket timeout. The worker calls this on its own
# thread, before the review child starts and after it settles; a hung
# write must not hold a review past a few seconds.
STATUS_TIMEOUT_S = 10.0
# The check-run list response at one head is one page; a megabyte bounds
# a pathological reply without ever mattering for a real one.
_MAX_LIST_BYTES = 1024 * 1024

CHECK_NAME = "atlas-reviewer"
CHECK_TITLE = "Atlas review"

STARTED = "started"
COMPLETED = "completed"
# A completed check run for a review that posted but did not fully run:
# `incomplete` -- some lenses ran and the coverage flag says files were
# left unread; `no-lens` -- no lens of the review ran at all, so nothing
# in the posted review judges the code.
INCOMPLETE = "incomplete"
NO_LENS = "no-lens"
REFUSED = "refused"
FAILED = "failed"
SUPERSEDED = "superseded"
_PHASES = frozenset(
    {STARTED, COMPLETED, INCOMPLETE, NO_LENS, REFUSED, FAILED, SUPERSEDED}
)
# The completions a posted review closes: the full one and the two
# partial ones. They behave alike on the comment path -- an in-place
# update of the status review that exists, never a second one.
_COMPLETIONS = frozenset({COMPLETED, INCOMPLETE, NO_LENS})

# The reason classes. Each maps to one fixed sentence below; nothing a
# child or a webhook wrote ever reaches the posted text.
SIZE_CAP = "size-cap"
STAGING_REFUSED = "staging-refused"
DEADLINE = "deadline"
BUDGET = "budget"
# The day's spend file cannot be read, so its total is unknown (issue #1381).
LEDGER_UNREADABLE = "ledger-unreadable"
KEY_REFUSED = "key-refused"
TENANT_REFUSED = "tenant-refused"
CREDENTIALS_REFUSED = "credentials-refused"
# GitHub did not serve the token request (an outage, a rate limit), which
# says nothing about the App's grant.
GITHUB_UNAVAILABLE = "github-unavailable"
FUNDING_UNAVAILABLE = "funding-unavailable"
LIMITS_UNREADABLE = "limits-unreadable"
# With reviews handed to worker Machines (D1230): none took this one, or it
# could not be given what it needs to start; and one that did stopped.
NO_WORKER = "no-worker"
WORKER_LOST = "worker-lost"
POST_FAILED = "post-failed"
# The review finished and the App may not post it: the posting token was
# refused `pull_requests: write` (D1262). The fallback channels' outcome
# is the service log's; this sentence names only the refusal.
POST_REFUSED = "post-refused"
KILLED = "killed"
INTERNAL_ERROR = "internal-error"
# The service died mid-review on this head `MAX_REVIEW_INTERRUPTIONS` times
# (`MAX_REVIEW_INTERRUPTIONS` in service.py), so it is not run again until
# someone asks.
CRASH_LOOP = "crash-loop"

_REFUSAL_CLASSES = frozenset(
    {
        SIZE_CAP,
        STAGING_REFUSED,
        BUDGET,
        LEDGER_UNREADABLE,
        KEY_REFUSED,
        TENANT_REFUSED,
        CREDENTIALS_REFUSED,
        GITHUB_UNAVAILABLE,
        FUNDING_UNAVAILABLE,
        LIMITS_UNREADABLE,
        NO_WORKER,
    }
)
# The refusal classes decide the phase a caller that knows only the error
# string gets: a refusal means the review never ran (a neutral conclusion
# is the honest one -- the code was not judged); a failure (deadline,
# post-failed, killed, internal error) means it ran and stopped. The partition is
# `is_refusal`'s and `phase_for_error`'s.

# The child's stderr tail the run error carries is untrusted, and only a
# fixed pattern over it may pick a class: the boundary exit whose tail
# names the source-tree refusal, and the over-cap archive within it. The
# matched text itself is never posted.
_SOURCE_TREE_REFUSED = "source tree refused"
_OVER_CAP = "bytes"
# The child's exit line when a SIGKILL the parent did not send ended it.
# The parent's own kill (`service_run._stop`) only follows its deadline or
# a cancel, and those return the ``review deadline`` and ``superseded``
# labels instead, so this exit names a kill from outside the service: on
# the Fly machine that is the kernel's OOM killer (PR #1093's review on
# 2026-12-10, D1220).
_KILLED_EXIT = "review exited -9:"

_MARKER_PREFIX = "<!-- atlas-service-status: "
_MARKER_SUFFIX = " -->"
_FINAL_MARK = " final"

# The status review list is walked at most this many pages before the
# search is called cut off: posting a second status review because the
# first sat past an unbounded page walk is the failure the cap prevents.
_MAX_STATUS_PAGES = 10
# HTTP results that mean the check-run tier cannot work for this App at
# all, not that this one write failed: the permission is missing (the
# mint refused, or GitHub refused or does not know the endpoint for this
# token). Anything else -- a 5xx, a rate limit, a timeout -- is this
# update's failure, and the next update tries the check run again.
_CAPABILITY_REFUSALS = frozenset({401, 403, 404})


class _CheckRun(NamedTuple):
    """The App's check run at a head: its id, and whether GitHub lists it
    as completed."""

    id: int
    completed: bool


def status_key(event: PrEvent) -> str:
    """The status idempotency key, ``repo#pr#sha``, the poster's
    `post_key` too. A review the requester asked for again on an
    already-reviewed head (#1112) has its own key, named by the comment
    that asked, so the head's first post does not answer for it."""
    key = f"{event.repo}#{event.pr_number}#{event.head_sha}"
    return f"{key}#rerun-{event.rerun}" if event.rerun else key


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
    if error.startswith(_KILLED_EXIT):
        return KILLED
    if _SOURCE_TREE_REFUSED in error:
        return SIZE_CAP if _OVER_CAP in error else STAGING_REFUSED
    if error.startswith("the tenant path refused"):
        return TENANT_REFUSED
    if error.startswith("could not mint a read token"):
        return CREDENTIALS_REFUSED
    if error.startswith("GitHub did not answer the read token request"):
        return GITHUB_UNAVAILABLE
    if error.startswith("no funding source is available"):
        return FUNDING_UNAVAILABLE
    if error.startswith("the installation's review limits could not be read"):
        return LIMITS_UNREADABLE
    return INTERNAL_ERROR


def is_refusal(reason: str) -> bool:
    """True when the reason class means the review never ran."""
    return reason in _REFUSAL_CLASSES


def phase_for_error(error: str, reason: str = "") -> tuple[str, str]:
    """The (phase, reason class) one run error publishes as. ``superseded``
    is its own phase; a refusal class is the refused phase (the code was
    not judged); everything else is the failed phase. ``reason`` is the
    class the run itself carries; without one this release knows, as from
    an older worker, the error's text decides."""
    if reason != SUPERSEDED and reason not in _REASON_SENTENCES:
        reason = reason_class(error)
    if reason == SUPERSEDED:
        return SUPERSEDED, ""
    return (REFUSED if is_refusal(reason) else FAILED), reason


def conclusion_for(phase: str) -> str:
    """The completed check run's conclusion for one phase.

    The convention this mapping keeps: ``neutral`` means the code was not
    judged -- a refusal phase (the review never ran), a superseded head,
    or an ``incomplete`` review that posted with lenses left unrun, so
    the pull request was only partially judged; ``failure`` means the
    service's own failure -- a review worker that stopped, a deadline, a
    comment that never landed, an internal error, or a ``no-lens`` review whose every lens failed to
    run -- never a judgment of the pull request, which the summary says
    in the same breath. ``success`` is a completed review that ran and
    covered the pull request. A repository that marks this check
    required would turn the service's own failures into merge blockers;
    the check is an advisory status, and the review's verdict lives in
    the COMMENT review the status announces."""
    if phase == COMPLETED:
        return "success"
    if phase in {FAILED, NO_LENS}:
        return "failure"
    return "neutral"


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
_INCOMPLETE_SENTENCE = (
    "The review of head `{sha12}` finished incomplete: some lenses ran "
    "and their findings are posted as the advisory COMMENT review, but "
    "the pull request was not fully covered -- the review names the "
    "lenses that did not run."
)
_NO_LENS_SENTENCE = (
    "The review of head `{sha12}` ran no lens: the review posted, but "
    "nothing in it judges this pull request."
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
    LEDGER_UNREADABLE: (
        "The review of head `{sha12}` was refused before it ran: the "
        "service cannot read its record of what today's reviews cost, so "
        "it cannot tell what is left of the day's budget. "
        "Its operator has to repair the record. Nothing here is a judgment "
        "of this pull request."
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
    GITHUB_UNAVAILABLE: (
        "The review of head `{sha12}` could not start: GitHub did not "
        "answer the service's request for a read-only token (an outage or "
        "a rate limit), so no review ran. Comment `/atlas review` to start "
        "it again. Nothing here is a judgment of this pull request."
    ),
    FUNDING_UNAVAILABLE: (
        "The review of head `{sha12}` was refused: no funding source "
        "could serve the review's model call, so no review ran. Nothing "
        "here is a judgment of this pull request."
    ),
    LIMITS_UNREADABLE: (
        "The review of head `{sha12}` was refused: the installation's own "
        "review limits could not be read, so no review ran. Nothing here is "
        "a judgment of this pull request."
    ),
    NO_WORKER: (
        "The review of head `{sha12}` could not start: no review worker was "
        "available to run it, so no review ran. Comment `/atlas review` to "
        "start it again. Nothing here is a judgment of this pull request."
    ),
    WORKER_LOST: (
        "The review of head `{sha12}` did not finish: the worker that ran it "
        "stopped or stopped answering. Comment `/atlas review` to start it "
        "again. It posted no findings; nothing here is a judgment of this "
        "pull request."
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
    POST_REFUSED: (
        "The review of head `{sha12}` finished, but the GitHub App is not "
        "allowed to post reviews on this pull request (it needs Pull "
        "requests: write). Where the App may, the findings are published "
        "as a separate check run or commit status instead. Nothing here "
        "is a judgment of this pull request."
    ),
    KILLED: (
        "The review of head `{sha12}` was killed by the host before it "
        "finished, most likely because it ran out of memory. It posted no "
        "findings; nothing here is a judgment of this pull request."
    ),
    CRASH_LOOP: (
        "The review of head `{sha12}` was stopped without finishing: the "
        "service died during it repeatedly, so it was not run again. "
        "Comment `/atlas review` to start it again. It posted no findings; "
        "nothing here is a judgment of this pull request."
    ),
    INTERNAL_ERROR: (
        "The review of head `{sha12}` stopped on an internal error. It "
        "posted no findings; nothing here is a judgment of this pull "
        "request."
    ),
}


def check_summary(event: PrEvent, phase: str, reason: str = "") -> str:
    """The check run's summary, and the status review's phase sentence:
    fixed controller text and the head SHA's first twelve characters."""
    sha12 = event.head_sha[:12]
    if phase == STARTED:
        return _STARTED_SENTENCE.format(sha12=sha12)
    if phase == SUPERSEDED:
        return _SUPERSEDED_SENTENCE.format(sha12=sha12)
    if phase == COMPLETED:
        return _COMPLETED_SENTENCE.format(sha12=sha12)
    if phase == INCOMPLETE:
        return _INCOMPLETE_SENTENCE.format(sha12=sha12) + _cause_sentence(reason)
    if phase == NO_LENS:
        return _NO_LENS_SENTENCE.format(sha12=sha12) + _cause_sentence(reason)
    return _REASON_SENTENCES[reason].format(sha12=sha12)


def _cause_sentence(cause: str) -> str:
    """The shared skip cause a partial or no-lens review names, when most
    lenses that did not run stopped for one cause. Only a label from the
    fixed vocabulary is named; anything else adds nothing."""
    if cause in COVERAGE_GAPS:
        return f" Why it is incomplete: {cause}."
    if cause not in skip_causes.CAUSES:
        return ""
    return f" Most lenses that did not run stopped for one cause: `{cause}`."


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
    """The status layer's GitHub writer: a check run when the App's
    permissions allow it, one status review per head otherwise, and never
    a raise. `publish` reports what did not land as its return value."""

    def __init__(
        self,
        transport: Transport,
        tokens: SecretTokenSource,
        clock: Clock,
        *,
        api_url: str = API_URL,
        timeout_s: float = STATUS_TIMEOUT_S,
        bot_login: str = "",
        app_id: str = "",
        private_key: str = "",
        installation_id: int = 0,
        repositories: tuple[str, ...] = (),
        scrub: Callable[[str], str] | None = None,
    ) -> None:
        self._transport = transport
        self._tokens = tokens
        self._clock = clock
        self._api_url = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._bot_login = bot_login
        self._app_id = app_id
        self._private_key = private_key
        self._installation_id = installation_id
        self._repositories = repositories
        self._scrub = scrub or (lambda text: text)
        # The checks token source is minted on first use: a mint GitHub
        # refuses -- the App does not grant `checks: write` -- degrades
        # the publisher to the comment path for the rest of the process,
        # and the refusal is then reported once, not on every update.
        self._checks = True
        self._checks_tokens: AppInstallationTokens | None = None
        self._capability_error = False

    def secrets(self) -> tuple[str, ...]:
        """Everything this publisher's own token sources hold, for the
        log scrubber: the review tier's signing key and every token it
        has minted, plus the checks tier's once that source exists. Both
        tiers are this publisher's own mints -- the review tier's is not
        the poster's cached token -- so one registration here covers what
        either has minted; a checks tier that has not minted yet holds
        nothing to report, and reading this never mints."""
        checks: tuple[str, ...] = ()
        if self._checks_tokens is not None:
            checks = self._checks_tokens.secrets()
        return (*self._tokens.secrets(), *checks)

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
        review, or the refused key's error post, was just accepted)
        updates the check run but adds no conversation entry. Every end of
        a review updates the head's existing status review in place; a
        completion creates none when the head has none."""
        if phase not in _PHASES:
            raise ValueError(f"unknown review status phase {phase!r}")
        if phase in {REFUSED, FAILED} and not reason:
            raise ValueError(f"the {phase} phase needs a reason class")
        errors: list[str] = []
        check_done = False
        if self._checks:
            error = self._publish_check(event, phase, reason)
            check_done = error == ""
            if error and self._capability_error:
                # The App does not serve the check-run tier. Keep the
                # minted token source: `secrets` still has to report what
                # it minted to the log scrubber. The degradation is named
                # on this update's return, once per process.
                self._checks = False
                errors.append(f"check-run status is off ({error})")
            elif error:
                errors.append(f"check run: {error}")
        # `covered_by_post` governs the comment path whatever state the
        # check tier is in -- a tier that degraded this update or an
        # earlier one does not resurrect the conversation entry the
        # caller says is already there. A check write that failed this
        # update sends every phase to the comment path, the
        # acknowledgement included: an ack that exists nowhere is the
        # visibility the issue asks for. Where the comment path has nothing
        # to add, the end of a review still updates the entry an earlier
        # update left, or it says "is running" for good (#1525): the check
        # tier can have failed for the acknowledgement alone.
        adds = not covered_by_post and not check_done
        if adds or phase != STARTED:
            error = self._publish_review(event, phase, reason, adds=adds)
            if error:
                errors.append(f"pull-request review: {error}")
        return "; ".join(errors)

    # -- the check-run tier --

    def _checks_source(self) -> AppInstallationTokens:
        """The ``checks: write`` token source, minted on first use. A mint
        this publisher cannot get -- the App does not grant the
        permission -- raises from `token()`; `publish` degrades to the
        comment path only on the capability-shaped refusal, and retries a
        transient one on the next update."""
        if self._checks_tokens is None:
            self._checks_tokens = AppInstallationTokens(
                self._transport,
                self._clock,
                app_id=self._app_id,
                private_key=self._private_key,
                installation_id=self._installation_id,
                permissions=STATUS_CHECK_PERMISSIONS,
                writable=STATUS_CHECK_WRITABLE,
                repositories=self._repositories,
            )
        return self._checks_tokens

    def _publish_check(self, event: PrEvent, phase: str, reason: str) -> str:
        """The check run's create or update, or the error that kept it
        from landing. Only a capability-shaped refusal -- GitHub refusing
        the mint with a non-rate-limited 401/403/404, the minted token
        coming back without the write -- sets the capability flag the
        caller degrades on. A rate-limited 403 (the shape GitHub's
        secondary limits and exhausted primary limits take) is transient
        at the mint and at the write alike, as is a mint response this
        caller failed to read -- a non-JSON body or an expiry behind a
        skewed clock says nothing about the permission, and degrading on
        it would hide a recoverable tier behind one bad response. A
        transport failure is the same: this update's error, and the next
        update retries the tier."""
        try:
            token = self._checks_source().token()
        except MintError as exc:
            if _rate_limited(exc.response):
                return (
                    f"the checks token could not be minted with HTTP "
                    f"{exc.response.status} (rate limited)"
                )
            if exc.response.status in _CAPABILITY_REFUSALS:
                self._capability_error = True
                return f"the checks token could not be minted ({exc})"
            return (
                f"the checks token could not be minted with HTTP {exc.response.status}"
            )
        except TransportError as exc:
            # A network-shaped failure heals on its own; degrading here
            # would latch one blip over a long-lived process's remaining
            # reviews.
            return f"the checks token could not be minted ({type(exc).__name__})"
        except PermissionRefusedError as exc:
            # The mint succeeded and the token says the App does not
            # grant the write; retrying cannot change that.
            self._capability_error = True
            return f"the checks token could not be minted ({exc})"
        except BoundaryError as exc:
            # The mint's answer could not be read -- a non-JSON body, or
            # an expiry at or behind a skewed local clock. That is not a
            # verdict about the permission, so it is this update's error
            # and the next update retries the tier.
            return f"the checks token could not be minted ({type(exc).__name__})"
        owner, name = event.repo.split("/", 1)
        base = _repo_base(self._api_url, owner, name)
        output = {
            "title": CHECK_TITLE,
            "summary": self._scrub(check_summary(event, phase, reason)),
        }
        if phase == STARTED:
            payload: dict[str, object] = {"status": "in_progress", "output": output}
        else:
            payload = {
                "status": "completed",
                "conclusion": conclusion_for(phase),
                "output": output,
            }
        try:
            found = self._find_check(base, event.head_sha, token)
            # A review asked for again on a reviewed head (#1112) starts
            # its own check run: the head's finished run stays as the
            # first review's result, and the Checks list shows the second
            # round. Its later updates find that new run -- GitHub lists
            # the latest run of a name -- and patch it like any other.
            again = (
                found is not None
                and found.completed
                and phase == STARTED
                and bool(event.rerun)
            )
            if found is None or again:
                self._request(
                    "POST",
                    f"{base}/check-runs",
                    token,
                    {"name": CHECK_NAME, "head_sha": event.head_sha, **payload},
                )
            else:
                self._request("PATCH", f"{base}/check-runs/{found.id}", token, payload)
        except _StatusHttpError as exc:
            # A 403 is a capability refusal only when it is not the
            # rate-limited shape -- content-creating writes are exactly
            # where GitHub's secondary limits fire.
            if exc.status in _CAPABILITY_REFUSALS and not _rate_limited(exc.response):
                self._capability_error = True
                return f"the check-run write was refused with HTTP {exc.status}"
            if _rate_limited(exc.response):
                return (
                    f"the check-run write failed with HTTP {exc.status} (rate limited)"
                )
            return f"the check-run write failed with HTTP {exc.status}"
        except BoundaryError as exc:
            return f"the check-run write failed ({exc})"
        return ""

    def _find_check(self, base: str, sha: str, token: str) -> _CheckRun | None:
        """The App's own check run at this head, by its fixed name, or
        None when there is none: a retry or a redelivered webhook updates
        the run that is already there instead of creating a second. The
        list is walked to its page cap, the way the status review's list
        is: a head with more check runs than one page holds must not make
        every update create a duplicate run, and a walk cut off at the
        cap is an error, never a second create. A head reviewed again
        (#1112) holds more than one run of the name; the newest -- the
        highest id -- is the one returned, whichever the list holds."""
        page_url: str | None = (
            f"{base}/commits/{quote(sha, safe='')}/check-runs?per_page=100"
        )
        app_id = (
            int(self._app_id)
            if self._app_id.isascii() and self._app_id.isdigit()
            else None
        )
        newest: _CheckRun | None = None
        pages = 0
        while page_url is not None and pages < _MAX_STATUS_PAGES:
            # The check-run list's response is bounded by construction --
            # one page of runs without bodies -- so this is the one read
            # the response cap serves; the status review's list carries
            # whole review bodies and takes the transport's default.
            response = self._request(
                "GET", page_url, token, None, max_bytes=_MAX_LIST_BYTES
            )
            try:
                data = json.loads(response.body)
            except (ValueError, RecursionError) as exc:
                raise BoundaryError("the check-run list returned non-JSON") from exc
            runs = data.get("check_runs") if isinstance(data, dict) else None
            if not isinstance(runs, list):
                raise BoundaryError("the check-run list has no check_runs array")
            for run in runs:
                if not isinstance(run, dict) or run.get("name") != CHECK_NAME:
                    continue
                app = run.get("app")
                run_app = app.get("id") if isinstance(app, dict) else None
                if app_id is not None and run_app != app_id:
                    continue
                check_id = run.get("id")
                if isinstance(check_id, bool) or not isinstance(check_id, int):
                    raise BoundaryError("the check-run list holds an unusable id")
                if newest is None or check_id > newest.id:
                    newest = _CheckRun(check_id, run.get("status") == "completed")
            pages += 1
            page_url = _next_page(self._api_url, response)
        if page_url is not None:
            raise BoundaryError(
                "the check-run list was cut off before the search finished"
            )
        return newest

    # -- the comment tier --

    def _publish_review(
        self, event: PrEvent, phase: str, reason: str, *, adds: bool
    ) -> str:
        """The one status review per head: created at the acknowledgement,
        updated in place at a terminal state -- the completion included,
        so the entry does not keep claiming a review is running after the
        review it announced has posted. A head with no status review gains
        none from a completion or a supersede: a review that never started
        leaves no conversation entry behind. Without ``adds`` it gains none
        from any phase, and an update GitHub refuses posts no fallback."""
        adds = adds and phase not in _COMPLETIONS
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
            if not adds or phase == SUPERSEDED:
                return ""
            return self._create_review(url, event, status_body(event, phase, reason))
        body = status_body(event, phase, reason)
        error = self._update_review(base, event, existing, body)
        if error == "" or phase == STARTED or not adds:
            # A completion never piles a second review when its in-place
            # update is refused: the posted review beneath the entry is
            # the completion's content either way. Nor does an end that
            # the check run or a post already shows.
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
            return f"{error}; the fallback's list failed ({type(exc).__name__})"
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
            except (ValueError, RecursionError) as exc:
                raise BoundaryError("the status review list returned non-JSON") from exc
            if not isinstance(items, list):
                raise BoundaryError("the status review list returned a non-array")
            for item in items:
                found = app_review_id(item, markers, event.head_sha, self._bot_login)
                if found is not None:
                    return found
            pages += 1
            page_url = _next_page(self._api_url, response)
        if page_url is not None:
            raise BoundaryError(
                "the status review list was cut off before the search finished"
            )
        return None

    def _request(
        self,
        method: str,
        url: str,
        token: str,
        payload: object,
        *,
        max_bytes: int | None = None,
    ) -> HttpResponse:
        """One GitHub call; a non-2xx response raises, with its status as
        data and its body never echoed. `max_bytes` bounds only the reads
        whose response is bounded by construction; everything else takes
        the transport's default."""
        body = None if payload is None else json.dumps(payload).encode()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": _JSON,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "code-quality-atlas-reviewer",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        response = self._transport.request(
            method, url, headers, body, self._timeout_s, max_bytes
        )
        if not 200 <= response.status < 300:
            raise _StatusHttpError(response)
        return response


class _StatusHttpError(Exception):
    """One GitHub response whose status the caller reads. The response is
    carried so a 403 can be told apart from its rate-limited twin; the
    body is never echoed into an error string."""

    def __init__(self, response: HttpResponse) -> None:
        super().__init__(f"HTTP {response.status}")
        self.status = response.status
        self.response = response


def _rate_limited(response: HttpResponse) -> bool:
    """Whether one GitHub response is a rate limit rather than a refusal:
    it carries ``Retry-After``, or ``x-ratelimit-remaining: 0``, or the
    body says ``secondary rate limit``. The same three signals
    `service_post._raise_for_status` reads through its ``_retry_wait`` and
    ``_secondary_limit``; the two classifiers are written to the same
    shape rather than shared because `service_post` imports `service`,
    and `service` imports this module. They are not identical:
    `_raise_for_status` reads the body phrase only on a 403 or 429,
    and this one reads it on any status. A rate-limited 403 is GitHub
    having a moment, not the permission's absence, so it must never
    degrade the check-run tier."""
    if response.header("Retry-After") is not None:
        return True
    if response.header("x-ratelimit-remaining") == "0":
        return True
    try:
        body = response.body.decode("utf-8", errors="replace").lower()
    except (UnicodeError, AttributeError):
        return False
    return "secondary rate limit" in body


def _review_payload(event: PrEvent, body: str) -> dict[str, object]:
    """The create-a-review payload the status layer sends: the same
    COMMENT event the poster always sends, no inline comments, the body
    carrying the status marker."""
    return {"commit_id": event.head_sha, "body": body, "event": "COMMENT"}


def app_review_id(
    item: object, markers: tuple[str, ...], sha: str, bot_login: str
) -> int | None:
    """The review id when `item` is this App's review of this head carrying
    one of the markers, or None. A review a person wrote, one from another
    App, or one attached to another commit does not count, so planting a
    marker suppresses nothing. The review dedupe in `service_post` reads its
    own posts by this rule too; it lives here because `service_post` imports
    `service`, and `service` imports this module."""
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


def _next_page(api_url: str, response: HttpResponse) -> str | None:
    """The ``Link: rel="next"`` URL when it stays on this API host's path
    space, else None. A link pointing anywhere else is a boundary error,
    the list walkers' rule: the token must never follow one off the API."""
    from atlas_reviewer.pagination import next_link

    link = next_link(response.header("Link"))
    if link is not None and not link.startswith(f"{api_url.rstrip('/')}/"):
        raise BoundaryError("refusing a status list link off the API")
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
    own mint of the posting permission -- the poster's cached token is
    not shared, and a second mint an hour costs nothing; the checks
    tier's token source is minted on first use and degrades the publisher
    to the comment path when the App does not grant ``checks: write``."""
    app_id = _required(env, "ATLAS_GITHUB_APP_ID")
    if not (app_id.isascii() and app_id.isdigit()):
        # The check-run tier matches its own runs by the App's numeric id;
        # a client id (`Iv1...`) would silently drop that match and adopt
        # another App's run.
        raise ValueError("ATLAS_GITHUB_APP_ID must be the App's numeric id")
    private_key = normalize_pem_key(_required(env, "ATLAS_GITHUB_APP_PRIVATE_KEY"))
    installation = _required(env, "ATLAS_GITHUB_INSTALLATION_ID")
    if (
        not installation.isascii()
        or not installation.isdigit()
        or int(installation) < 1
    ):
        raise ValueError("ATLAS_GITHUB_INSTALLATION_ID must be a positive integer")
    slug = _required(env, "ATLAS_GITHUB_APP_SLUG")
    if not valid_app_slug(slug):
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
        clock,
        app_id=app_id,
        private_key=private_key,
        installation_id=int(installation),
        repositories=repositories,
        bot_login=f"{slug}[bot]",
    )


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ValueError(f"posting a review needs the {name} environment variable")
    return value
