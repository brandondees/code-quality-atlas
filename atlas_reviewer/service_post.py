# SPDX-License-Identifier: MIT
"""Post one finished review as a GitHub pull-request review.

The request body is built in ``comment_payload``, which has no event
argument and always sends COMMENT. ``comment_only`` refuses APPROVE and
REQUEST_CHANGES for any caller that tries to name one. A failed review
never reaches this module; a review that stopped on a refused key (D92)
does, and posts the error that cause names, not a review.

The same review can also carry inline comments (issue #889, D99): the
poster locates each finding's verified quote in the pull request's diff
-- pinned to the reviewed commit, so the placements and the payload's
``commit_id`` describe the same tree -- (``inline.py``), and the
create-review payload gains a ``comments``
array -- one comment per finding that found its lines, on the side and
span the quote sits at. A finding the quote cannot place stays in the
body, named there; a review GitHub rejects over an inline comment is
retried once as the body-only review, so no finding is lost to a refused
anchor. The event, the idempotency key and the marker are unchanged.

The idempotency key is ``repo#pr#sha``. It is stored after GitHub accepts
the review, and it is also the HTML marker at the end of the body. A retry
lists reviews first and does not post again when that marker is already
there, including when the process died after GitHub accepted the review
and before the local record was written.

The repo's own post configuration (config slice S3, D84) arrives as an
optional ``PostConfigRead`` from the caller -- the ``REVIEW.md`` lines the
service reads from the repository's **default branch**, never from a
surface the PR controls. It lowers only: a severity floor that holds
below-floor preference-tier findings out of the Findings section (a
floor-tier lens's finding is never held), and a verbosity dial whose one
lower position is the brief body. Nothing in it can raise the post past
the body this module already sends.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

from atlas_reviewer import skip_causes
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_auth import (
    DIFF_READ_PERMISSIONS,
    POST_PERMISSIONS,
    POST_WRITABLE,
    STATUS_CHECK_PERMISSIONS,
    STATUS_CHECK_WRITABLE,
    AppInstallationTokens,
    PermissionRefusedError,
    normalize_pem_key,
)
from atlas_reviewer.http import HttpResponse, Transport
from atlas_reviewer.inline import (
    DiffFile,
    InlinePosition,
    NotPlaceable,
    Placement,
    parse_hunks,
    place,
    place_at,
)
from atlas_reviewer.ledger import make_private_dirs
from atlas_reviewer.lens_contract import (
    ContractError,
    LineRange,
    Location,
    WholeFile,
    parse_location,
)
from atlas_reviewer.merge_verdict import status_payload
from atlas_reviewer.notes import (
    MAX_QUOTED_CHARS,
    quote_untrusted,
    setup_failed_banner_text,
)
from atlas_reviewer.pagination import DEFAULT_MAX_PAGES, next_link
from atlas_reviewer.ports import BoundaryError, Clock, Json, TokenSource
from atlas_reviewer.post_markdown import render_quoted
from atlas_reviewer.redact import Redactor
from atlas_reviewer.repo_config import (
    DEFAULT_POST_CONFIG,
    POST_VERBOSITY_BRIEF,
    PostConfigRead,
)
from atlas_reviewer.retry import RetryingTransport
from atlas_reviewer.service import (
    FALLBACK_FULL_CHANNEL,
    PostAuthError,
    PostHookMissing,
    PostNotCurrent,
    PostPermissionRefused,
    PostRejected,
    RateLimited,
    before_send,
)
from atlas_reviewer.service_admit import valid_app_slug
from atlas_reviewer.service_run import (
    SETTINGS_NOTE_CHARS,
    ParsedFinding,
    ReviewReport,
    RunSecrets,
    apply_severity_floor,
    parsed_finding,
    run_dir,
    without_suggestion,
)
from atlas_reviewer.suggestions import checked_replacement, suggestion_block
from atlas_reviewer.threads import (
    INLINE_FINDING_CHARS,
    THREADS_QUERY,
    Coverage,
    ExistingComment,
    ReviewThread,
    covering,
    finding_marker,
    parse_comments,
    stale_threads,
    threads_page,
)

API_URL = "https://api.github.com"
MAX_COMMENT_CHARS = 65_000
_MARKER = "<!-- atlas-service-post: "
_BANNER = (
    "> **Advisory only.** This is one GitHub review posted with event COMMENT. "
    "It is not an approval and it is not a request for changes. "
    "It is not a substitute for the full Claude Code protocol review: "
    "full repository access, the full pull request diff, and per-lens "
    "subagent fan-out."
)
# What an incomplete review's post carries above the findings (issue #750):
# the status line and the Limit stops section record the stop, but the
# Findings section's plain "None." read as a clean bill on a review that
# had stopped at its dollar ceiling after a few lenses. A review whose
# coverage is not complete -- or that the draft's status line cannot show
# complete, the same fail-closed reading `verdict.decide` gives
# undeterminable coverage -- never posts without this banner.
_INCOMPLETE = (
    "> **REVIEW INCOMPLETE -- not a clean review.** This review's coverage "
    "is not complete, so the lenses that ran do not stand for the whole "
    "pull request. An empty Findings section below means nothing was "
    "verified before the review stopped, not that the change is clean. "
    "See Lenses not run and Limit stops for what did not finish."
)
# What a refused key's review posts instead of a review (D92): the cause
# in fixed controller text, no findings section, no coverage claim. It
# must never read as a review of any kind. Worded as the routine pause it
# is (D1254): a spent key or funding source is the reviewer's own state,
# not a fault in the pull request, and it clears on its own.
_ERROR_HEAD = (
    "> **Review skipped -- not a review.** The reviewer's model access is "
    "unavailable right now (the cause is below), so no review ran. Nothing "
    "here is a finding about this pull request, and no coverage is "
    "claimed. A later push or review request tries again."
)
_FILES = (
    "The controller's coverage note is the record of files a model call "
    "covered. A path named after it is a file the draft says was not "
    "reviewed in full."
)
_EVENTS = frozenset({"APPROVE", "COMMENT", "REQUEST_CHANGES"})
# One list-plus-create attempt. Ten pages at the 30-second socket timeout
# would hold the worker for minutes; this deadline cuts that short.
_ATTEMPT_DEADLINE_S = 45.0
# The share of one attempt the optional reads own: the base-tip read, the
# comparison, the dedupe's list and the threads page run inside it and
# degrade when it is gone -- the body-only review is what those reads
# exist to decorate, and it is never the thing their slow read costs.
# The rest of the attempt deadline stays the review create's, including
# the body-only retry.
_OPTIONAL_READS_BUDGET_S = 15.0
# The fallback channels a review takes when the App may not post it
# (D1262). The check run is its own, named apart from the status
# layer's `atlas-reviewer` run, because that module posts fixed text only
# and this one carries the review. GitHub's OpenAPI description caps a
# check run's output `summary` and `text` at 65535 "characters", a unit
# its own tracker says may be bytes (github/rest-api-description#5399),
# so the text is cut to that many UTF-8 bytes. The commit status
# description is fixed text kept under 140 characters, the cap older REST
# docs stated; the current docs say only "a short description".
FALLBACK_CHECK_NAME = "atlas-reviewer review"
FALLBACK_STATUS_CONTEXT = "atlas-reviewer/review"
FALLBACK_CHANNEL_CHECK = FALLBACK_FULL_CHANNEL
_CHECK_TEXT_CUT = (
    "\n\n_The review was cut here to fit GitHub's check-run text limit; "
    "the rest is not shown._"
)
FALLBACK_CHANNEL_STATUS = "commit status"
_CHECK_TEXT_MAX = 65535
_STATUS_DESCRIPTION_MAX = 140
STATUS_WRITE_PERMISSIONS: Mapping[str, str] = {"statuses": "write"}
STATUS_WRITE_WRITABLE = frozenset({"statuses"})
_FALLBACK_SUMMARY = (
    "The GitHub App is not allowed to post pull request reviews here (it "
    "needs Pull requests: write), so this review is published as a check "
    "run instead. It is advisory, like the review it stands in for."
)
# A mint GitHub answers with one of these, not rate-limited, means the
# installation will not serve the posting token at all: 403 (refused or
# suspended), 404 (no such installation for this App), 422 (a permission
# or repository the installation was not granted).
_MINT_REFUSALS = frozenset({403, 404, 422})
# A rate-limit header longer than this is capped so one response cannot
# stall the machine for hours.
_MAX_RETRY_AFTER_S = 900.0
# GitHub's secondary rate limit guidance is at least a minute when the
# response does not name a shorter wait.
_SECONDARY_FLOOR_S = 60.0


class RefusedReviewEvent(Exception):
    """A review event other than COMMENT. Nothing is sent."""

    def __init__(self, event: str) -> None:
        super().__init__(f"refusing review event {event}")
        self.event = event


def comment_only(event: str) -> str:
    if event != "COMMENT":
        raise RefusedReviewEvent(event)
    return "COMMENT"


def comment_payload(
    commit_id: str, body: str, comments: Sequence[Mapping[str, object]] = ()
) -> dict[str, object]:
    """The only review-create body this service sends. `comments` are the
    inline review comments one review carries beside its body (issue
    #889); without them the payload is exactly the body-only one it
    always was."""
    payload: dict[str, object] = {
        "commit_id": commit_id,
        "body": body,
        "event": comment_only("COMMENT"),
    }
    if comments:
        payload["comments"] = list(comments)
    return payload


MAX_POSTED_SECRETS = 20
"""The most possible committed secrets one post lists. The section is never
cut to fit the post limit, so its own length is what bounds it."""

MAX_INLINE_COMMENTS = 100
"""The most inline comments one review carries. GitHub's create-a-review
reference publishes no cap on the `comments` array; this bound is ours,
keeping one review's payload bounded -- a finding past it stays in the
body, named there."""

_DIFF_ACCEPT = "application/vnd.github.diff"
_JSON_ACCEPT = "application/vnd.github+json"
_INLINE_BATCH_FULL = "the review's inline batch is full"
_STALE_HEADING = "## Stale threads (report only, as far as the page walk reached)"
_STALE_SEEN = "## Stale threads"
"""The append-once guard's marker: the heading's stable prefix, so a
draft an older release already carried its section under is not
appended to a second time by a newer one."""
_ALREADY_RAISED = "already raised by an earlier comment on"


def placement_note(placement: Placement) -> str:
    """The Findings bullet's suffix, so no finding moves silently: an
    inline one names where it sits, a kept one names why."""
    if isinstance(placement, InlinePosition):
        return f" (posted inline on `{placement}`)"
    return f" (kept in this list: {placement.reason})"


def inline_payload(position: InlinePosition, body: str) -> dict[str, object]:
    """One review comment's object, in the create-a-review shape: the
    diff side and the line -- `line` alone for a one-line comment,
    `start_line` and `start_side` with it for a range, both ends inside
    one hunk (the placement guarantees that)."""
    comment: dict[str, object] = {
        "path": position.path,
        "side": position.side.value,
        "body": body,
    }
    if position.start == position.end:
        comment["line"] = position.start
    else:
        comment["start_line"] = position.start
        comment["start_side"] = position.side.value
        comment["line"] = position.end
    return comment


def inline_body(
    parsed: ParsedFinding,
    scrub: Callable[[str], str],
    position: InlinePosition | None = None,
    files: Sequence[DiffFile] = (),
) -> str:
    """An inline comment's text: the minted id and severity, the finding
    and its fix -- the same inert spans the summary bullet carries, so
    the line's comment says exactly what the list's bullet says, minus
    the evidence, which is the code the comment sits on. A merged
    finding's kept citations (D1210) are named after the fix, so the one
    thread for the defect points at every line a lens cited for it,
    rather than opening a thread on each (issue #822). The last line is
    the hidden key `threads.covering` knows the comment's finding by, so a
    later review of the pull request does not post it again."""
    severity = f" ({parsed.severity.value})" if parsed.severity is not None else ""
    text = f"**{parsed.id}**{severity}: "
    text += quote_untrusted(parsed.finding, INLINE_FINDING_CHARS, scrub=scrub)
    if parsed.fix:
        text += (
            f" Fix: {quote_untrusted(parsed.fix, INLINE_FINDING_CHARS, scrub=scrub)}"
        )
    if parsed.also_cited_at:
        text += " Also cited at: " + quote_untrusted(
            parsed.also_cited_at, INLINE_FINDING_CHARS, scrub=scrub
        )
    return (
        render_quoted(text)
        + _suggestion_tail(parsed, position, files)
        + f"\n\n{finding_marker(parsed.finding, scrub)}"
    )


def _suggestion_tail(
    parsed: ParsedFinding, position: InlinePosition | None, files: Sequence[DiffFile]
) -> str:
    """The one-click suggestion block after an inline comment's text
    (D1328), or "" when the finding has none or it fails a check against
    the head's lines. A failed or unreadable check never touches the
    comment: the prose fix above already says the same thing."""
    if not parsed.suggestion or parsed.relocated or position is None:
        return ""
    try:
        cited = parse_location(parsed.location_text)
    except ContractError:
        return ""
    replacement = checked_replacement(parsed.suggestion, cited, position, files)
    if replacement is None:
        return ""
    return "\n\n" + suggestion_block(replacement)


def draft_placement(line: str, files: Sequence[DiffFile]) -> Placement:
    """One finding line's placement against the parsed diff: the line
    parsed at the boundary into its location and quote, the location
    typed, then the quote located. A line that does not parse -- not a
    finding line this coordinator renders -- is a named refusal, never a
    crash and never an untyped guess. A finding line that quotes no
    code -- a carried finding's (#702), whose location the carry-forward
    verified against this head -- anchors at that verified location
    through `place_at`."""
    parsed = parsed_finding(line)
    if parsed is None:
        return NotPlaceable(
            "the finding's draft line does not carry a placeable location and quote"
        )
    try:
        location: Location = parse_location(parsed.location_text)
    except ContractError:
        return NotPlaceable(
            "the finding's draft line does not carry a placeable location and quote"
        )
    if parsed.evidence:
        return place(location, parsed.evidence, files, removed_side=parsed.removed_side)
    return place_at(location, files)


def _stale_section_present(text: str) -> bool:
    """Whether the draft already carries the report's section: a heading
    LINE the poster itself writes -- one whose stripped text opens with
    the section's stem. The guard is structural, not a substring: a
    finding's body can quote the heading's words, and a quoted heading
    is not a heading."""
    return any(line.strip().startswith(_STALE_SEEN) for line in text.splitlines())


def _annotated_findings(
    report: ReviewReport, placements: Sequence[Placement] | None
) -> tuple[tuple[str, ...], int]:
    """The findings as the body carries them, each with its placement
    annotation, and the count that went inline -- the payload's count:
    every `InlinePosition` left after the batch fold is a comment the
    payload carries. None leaves the findings untouched: no placement
    was attempted, and the body is the pre-inline one."""
    shown = tuple(without_suggestion(line) for line in report.findings)
    if placements is None:
        return shown, 0
    if len(placements) != len(report.findings):  # pragma: no cover
        raise BoundaryError("the placements do not pair with the report's findings")
    return (
        tuple(
            line + placement_note(placement)
            for line, placement in zip(shown, placements, strict=True)
        ),
        sum(isinstance(placement, InlinePosition) for placement in placements),
    )


def _log_verdict(message: str) -> None:
    """One line on stderr, which the service's logs carry: the verdict
    status is best effort, and a lost one must be findable."""
    print(f"atlas-reviewer: merge verdict {message}", file=sys.stderr, flush=True)


def _cause(exc: Exception) -> str:
    """The exception's class and the HTTP status its message carries, if it
    carries one: never the message itself, which may name a URL."""
    code = re.search(r"HTTP (\d{3})", str(exc))
    return type(exc).__name__ + (f" http={code.group(1)}" if code else "")


def _log_degraded(step: str, exc: Exception, event: PrEvent, detail: str = "") -> None:
    """One line on stderr for a post that goes on without one of its inline
    features (#1385): a grant that was narrowed or an endpoint that changed
    is otherwise off for good with nothing to show it."""
    where = f"repo={event.repo} pr={event.pr_number} sha={event.head_sha[:12]}"
    print(
        f"atlas-reviewer: inline comments degraded: {step} {_cause(exc)}{detail} {where}",
        file=sys.stderr,
        flush=True,
    )


def _suppress(
    line: str,
    placement: Placement,
    prior: Sequence[ExistingComment],
    bot_login: str,
    scrub: Callable[[str], str],
) -> Placement:
    """The placement the service's own earlier comment already covers,
    read as kept: the finding stays in the body, marked as already
    raised -- a repeat is never posted, and nothing the bot did not
    write can suppress one (D99). The repeat is the finding's own claim
    on the same lines: a different finding -- a regression -- on the
    span the earlier comment holds is a new defect, and it posts. A
    line whose claim the parse cannot read never suppresses: re-posting
    is the safe direction."""
    if not isinstance(placement, InlinePosition):
        return placement
    parsed = parsed_finding(line)
    claim = parsed.finding if parsed is not None else ""
    cover = covering(placement, prior, bot_login, claim, scrub)
    if cover is None:
        return placement
    span = str(cover.end) if cover.start == cover.end else f"{cover.start}-{cover.end}"
    return NotPlaceable(f"{_ALREADY_RAISED} `{cover.path}:{span}`")


def _coverage(report: ReviewReport) -> tuple[Coverage, ...]:
    """Every current finding's own location, as the stale-thread
    report's quiet rule reads it. A finding covers its subject whether
    or not it went inline -- an unplaceable finding's lines still speak
    for the thread's subject, which is exactly when the report must not
    call the thread stale -- and a whole-file finding covers its file. A
    line the parse cannot type covers nothing: the report stays quiet on
    what it can name, never on a guess. A merged finding's kept
    citations (D1210) cover their lines too: the defect a thread on one
    of them raised still stands, represented by the merged finding."""
    covered: list[Coverage] = []
    for line in report.findings:
        parsed = parsed_finding(line)
        if parsed is None:
            continue
        texts = [parsed.location_text]
        if parsed.also_cited_at:
            texts += parsed.also_cited_at.split(", ")
        for text in texts:
            try:
                location: Location = parse_location(text)
            except ContractError:
                continue
            if isinstance(location, LineRange):
                covered.append(Coverage(location.path, location.start, location.end))
            elif isinstance(location, WholeFile):
                covered.append(Coverage(location.path, None, None))
    return tuple(covered)


def _inline_batch(
    lines: tuple[str, ...],
    placements: Sequence[Placement] | None,
    kept: tuple[str, ...],
    scrub: Callable[[str], str],
    files: Sequence[DiffFile] = (),
) -> tuple[tuple[dict[str, object], ...], tuple[Placement, ...] | None]:
    """The inline comments one review carries, and the placements its
    body annotates with, from one placement per finding line.

    Only a finding the post carries can go inline: a finding the repo's
    severity floor holds in the draft is not in this post in any form,
    and its placement reads as held. The first `MAX_INLINE_COMMENTS`
    placed findings are the batch; a placement past it reads as kept,
    named, so the body never claims an inline home the payload does not
    carry. With no placements (None: none attempted), the batch is empty
    and the body is annotated with nothing -- the review is exactly the
    body-only one this service has always sent."""
    if placements is None:
        return (), None
    comments: list[dict[str, object]] = []
    annotated: list[Placement] = []
    next_kept = 0
    for line, placement in zip(lines, placements, strict=True):
        in_post = next_kept < len(kept) and kept[next_kept] == line
        if in_post:
            next_kept += 1
        if not in_post:
            # A held finding is not in this post; the annotation is
            # unread by construction, and a held finding must not count
            # as one that went inline.
            annotated.append(
                NotPlaceable("held in the draft by the repo's severity floor")
            )
            continue
        if not isinstance(placement, InlinePosition):
            annotated.append(placement)
            continue
        if len(comments) >= MAX_INLINE_COMMENTS:
            annotated.append(NotPlaceable(_INLINE_BATCH_FULL))
            continue
        parsed = parsed_finding(line)
        body = (
            inline_body(parsed, scrub, placement, files)
            if parsed is not None
            else render_quoted(quote_untrusted(line, INLINE_FINDING_CHARS, scrub=scrub))
        )
        comments.append(inline_payload(placement, body))
        annotated.append(placement)
    return tuple(comments), tuple(annotated)


def post_key(event: PrEvent) -> str:
    """The post's idempotency key. A review the requester asked for again
    on an already-reviewed head (#1112) has its own key, named by the
    comment that asked, so the head's first post does not answer for it."""
    key = f"{event.repo}#{event.pr_number}#{event.head_sha}"
    return f"{key}#rerun-{event.rerun}" if event.rerun else key


def marker_for(key: str) -> str:
    return f"{_MARKER}{key} -->"


def error_marker_for(key: str) -> str:
    """The error post's own idempotency marker (D92's fix round): the
    plain marker would make the poster treat a refused key's post as the
    head's review, and a head whose review was refused could never be
    reviewed again after the key was served. The error marker matches
    only error and partial posts -- an error retry dedupes against
    itself, and a real review of the same head posts normally."""
    return f"{_MARKER}{key} error -->"


def _delta_head(
    report: ReviewReport, delta_from: str, scrub: Callable[[str], str]
) -> tuple[str, ...]:
    """The head lines naming the review a delta review builds on (#702).

    A delta review cites the review it builds on: the head whose review
    carried these findings forward. The carry forward's own note, when the
    draft carries one, replaces the carried-forward claim -- an unreadable
    round record is not a review with no prior findings, and the note is
    what tells the two apart (round-5 review of #748). D1327: a head whose
    diff equals the last reviewed head's runs as an empty delta without the
    service queue knowing, so with no `delta_from` the note is the only
    record of which review it follows."""
    if delta_from:
        if report.delta_note:
            return (
                f"Follows the review of `{delta_from[:12]}`; {scrub(report.delta_note)}",
            )
        return (
            f"Follows the review of `{delta_from[:12]}`; the findings it reported are carried forward below.",
        )
    if report.delta_note:
        return (scrub(report.delta_note),)
    return ()


def render_comment(
    report: ReviewReport,
    key: str,
    scrub: Callable[[str], str],
    delta_from: str = "",
    post: PostConfigRead | None = None,
    placements: Sequence[Placement] | None = None,
) -> str:
    """The posted body: the banner, the recommended line, the findings and
    the record sections, cut to fit. Possible committed secrets in the
    diff come before the findings, and neither a setting nor the cut
    removes them (issue #1417). The error post below is the one body
    without them.

    `placements` is one placement per finding in `report.findings`'s
    order -- the inline comment each anchors to, or why it cannot (issue
    #889). None means no placement was attempted, and the body is
    exactly the pre-inline one: an error post, a report with no
    findings, or a diff the poster could not read. A sequence annotates
    every kept finding with where it went -- posted inline on its lines,
    or kept in this list with the reason -- so nothing moves silently,
    and names the count that went inline.

    `post` is the repo's own post configuration (config slice S3, D84) --
    the `REVIEW.md` lines the service reads from the repository's
    **default branch** and parses through `repo_config.parse_post_config`;
    None is the default, every finding posted in the full body. The
    severity floor holds the below-floor findings of preference-tier
    lenses out of the Findings section -- named by the count the section
    carries, never silently -- and never holds a floor-tier lens's
    finding (`apply_severity_floor`). The verbosity dial may only lower
    the post: the brief body drops the lens bookkeeping and the cost
    lines and keeps the Findings section, the coverage note, the limit
    stops, the delta's carried record and the review settings -- and on
    an incomplete review it keeps "Lenses not run" too, because the
    banner and the Findings note point the reader there by name.

    A report whose `review_error` is set (D92) renders the error post
    instead: the fixed cause, the banner that says this is not a review,
    and the idempotency marker -- no findings section, no coverage claim,
    and none of the repo's post configuration applies, because there is
    no finding for a floor to hold and no bookkeeping for a dial to
    lower. When lenses ran clean before the refusal the review is
    partial, not absent: the banner names the cause and what did not run,
    the findings that ran stand, and the post still dedupes only against
    its own error marker, so the head is reviewable again once the key is
    served."""
    recommended = report.recommended_event
    if recommended not in _EVENTS:
        recommended = "unreported"
    incomplete = report.coverage_complete is not True
    if report.review_error:
        # A partial post keeps "Lenses not run" whatever the coverage flag
        # says (D92's fix round): the banner points the reader at it, the
        # way an incomplete review's post does, and the Findings none-note
        # keeps its not-a-clean-bill wording.
        incomplete = True
    if report.review_error and (report.findings or report.lenses_run):
        not_run = (
            f"; {len(report.lenses_not_run)} lens(es) did not run to their "
            "end (listed under Lenses not run)"
            if report.lenses_not_run
            else "; the stop came after the lenses ran"
        )
        head: tuple[str, ...] = (
            _BANNER,
            f"The draft recommended `{recommended}`. That event was not sent. This review is COMMENT.",
            (
                f"> **REVIEW PARTIAL -- not a clean review.** The review stopped "
                f"early: {scrub(report.review_error)}{not_run}. What ran before "
                "the stop stands below."
            ),
            *_shared_cause_head(report, scrub),
            *_setup_failed_head(report, scrub),
            *_trace_line(report, scrub),
        )
    elif report.review_error:
        return "\n\n".join(
            (
                _ERROR_HEAD,
                f"Cause: {scrub(report.review_error)}.",
                *_trace_line(report, scrub),
                error_marker_for(key),
            )
        )
    else:
        head = (
            _BANNER,
            f"The draft recommended `{recommended}`. That event was not sent. This review is COMMENT.",
        )
        if incomplete:
            head += (_INCOMPLETE,)
        head += _shared_cause_head(report, scrub)
        head += _setup_failed_head(report, scrub)
        head += _trace_line(report, scrub)
    config = post or DEFAULT_POST_CONFIG
    # The placements annotate the findings before the floor partitions
    # them: the annotation is controller text at the line's end, and the
    # floor's own parse reads the line's head, so an annotated line
    # classifies exactly as the bare one did.
    source, posted_inline = _annotated_findings(report, placements)
    kept, held = apply_severity_floor(source, config.floor)
    settings: list[str] = [*config.notes]
    if config.floor is not None:
        settings.append(
            f"The repo's `review_severity_floor: {config.floor.value}` line is "
            f"in effect: findings below {config.floor.value} from "
            "preference-tier lenses are held in the draft, not this post; "
            "findings from floor-tier lenses are posted at any severity."
        )
    if config.verbosity == POST_VERBOSITY_BRIEF:
        settings.append(
            "The repo's `review_post_verbosity: brief` line is in effect: "
            "this post is the brief form -- the findings, the coverage note, "
            "the limit stops, the carry record and the review settings -- "
            "without the lens bookkeeping and the cost lines."
        )
    files = (
        report.files_note,
        *(f"not reviewed in full: {path}" for path in report.files_not_read),
    )
    head += _delta_head(report, delta_from, scrub)
    head += tuple(settings)
    brief = config.verbosity == POST_VERBOSITY_BRIEF
    tail = (
        *(() if brief else (_section("Lenses run", report.lenses_run, scrub),)),
        # The brief dial drops "Lenses not run" as bookkeeping -- except
        # on an incomplete review, where #757's banner and its Findings
        # note point the reader at that section by name, so it joins the
        # protected set for that post (the fix brief's call, recorded in
        # D84's Correction): the pointer must resolve, not dangle.
        *(
            ()
            if brief and not incomplete
            else (_section("Lenses not run", report.lenses_not_run, scrub),)
        ),
        # A delta review's per-lens decisions (D83); a full review's post
        # carries no empty decisions section.
        *(
            ()
            if brief or not report.lens_decisions
            else (_section("Lens decisions", report.lens_decisions, scrub),)
        ),
        _FILES + "\n\n" + _section("Files read", files, scrub),
        # A delta review's resolved and carried sections (#702); a full
        # review's post carries no empty delta sections.
        *(
            (_carried_section("Resolved by the new commits", report.resolved, scrub),)
            if report.resolved
            else ()
        ),
        *(
            (
                _carried_section(
                    "Carried, not re-verified", report.carried_unverified, scrub
                ),
            )
            if report.carried_unverified
            else ()
        ),
        _section("Limit stops", report.limit_stops, scrub),
        *(() if brief else (_section("Cost", report.cost_lines, scrub),)),
    )
    # How the repo's settings were read (#1415). Last in the body and the
    # first thing a post over the limit gives up, ahead of any finding.
    notes = (
        (_section("Review settings", report.notes, scrub, SETTINGS_NOTE_CHARS),)
        if report.notes
        else ()
    )
    # The error and partial posts dedupe under the error marker (D92's fix
    # round), so a later real review of the same head is not blocked by
    # this post's marker.
    mark = error_marker_for(key) if report.review_error else marker_for(key)
    ending = f"\n\n[comment cut to fit the post limit]\n\n{mark}"

    def assemble(items: tuple[str, ...], dropped: int) -> str:
        return "\n\n".join(
            (
                *head,
                # Ahead of the findings, so the hard cut below, which takes
                # the body's end, cannot reach it.
                *_secrets_section(report, scrub),
                _findings_section(
                    items, scrub, dropped, held, incomplete, posted_inline
                ),
                *tail,
                *notes,
            )
        )

    def fits(b: str) -> bool:
        return len(b) + 2 + len(mark) <= MAX_COMMENT_CHARS

    findings = list(kept)
    body = assemble(tuple(findings), 0)
    if notes and not fits(body):
        notes = ("## Review settings\n\nLeft out to fit the post limit.",)
        body = assemble(tuple(findings), 0)
    if fits(body):
        return f"{body}\n\n{mark}"
    # The cut must not land inside a finding's inner code span, where an
    # unclosed backtick run would swallow the rest of the comment: drop
    # whole findings from the end -- the draft lists them most severe
    # first -- until what remains fits. The section names whatever was
    # dropped; a body that still overflows with no finding left to drop
    # ends in the plain hard cut, as it did before findings were posted.
    dropped = 0
    while findings:
        findings.pop()
        dropped += 1
        body = assemble(tuple(findings), dropped)
        if fits(body):
            return f"{body}\n\n{mark}"
    keep = MAX_COMMENT_CHARS - len(ending)
    # The fallback cut lands on a line boundary, not mid-line: every
    # rendered item is one line carrying whole code spans, so slicing a
    # line could leave an unclosed backtick run (#739 round 3), and the
    # line the plain cut would have split is dropped whole instead.
    cut = body.rfind("\n", 0, max(keep, 0)) + 1
    return body[: cut or max(keep, 0)] + ending


def _setup_failed_head(
    report: ReviewReport, scrub: Callable[[str], str]
) -> tuple[str, ...]:
    """The no-tool-evidence banner (D1203's follow-up slice), from the
    status line's per-lens records: a lens with a run whose declared
    setup failed is named once, against the lenses with a recorded
    outcome -- the draft's own count. Empty when no run's setup failed, and on a draft from before
    the record carried the flag."""
    failed = sorted(
        {str(r["lens"]) for r in report.lens_summaries if r.get("setup_failed") == 1}
    )
    if not failed:
        return ()
    # The draft's denominator is the lenses with a recorded outcome; a
    # record carries `attestation` exactly when its outcome was recorded
    # (`coordinator._lens_record`), so the two count the same lenses.
    ran = len({r["lens"] for r in report.lens_summaries if "attestation" in r})
    named = scrub(", ".join(failed))
    return (setup_failed_banner_text(len(failed), ran, named),)


def shared_skip_cause(report: ReviewReport) -> tuple[str, int, int]:
    """The cause most of the lenses that did not run share, from the
    status line's per-lens records: the fixed label, how many lenses
    carry it and how many did not run in all. A lens is counted once,
    by its last record. Empty label when no lens did not run, when no
    cause is shared by two lenses or more, or when it is not most of
    them -- a mix of causes is left to the Lenses not run list."""
    causes = {
        str(r["lens"]): str(r["cause"])
        for r in report.lens_summaries
        if r.get("cause") and "attestation" not in r
    }
    cause, count, total = skip_causes.dominant(causes.values())
    if not cause or count < 2 or count * 2 <= total:
        return "", count, total
    return cause, count, total


def _shared_cause_head(
    report: ReviewReport, scrub: Callable[[str], str]
) -> tuple[str, ...]:
    """One line naming the shared cause when most lenses that did not run
    stopped for the same reason (the #1093 outage: every lens refused by
    the runner's egress check, rendered fourteen times as "no attempt was
    recorded"). Controller text and a fixed label only."""
    cause, count, total = shared_skip_cause(report)
    if not cause:
        return ()
    share = f"All {total}" if count == total else f"{count} of {total}"
    line = (
        f"> **{share} lenses that did not run stopped for one cause: "
        f"`{scrub(cause)}`.** The reason is listed under Lenses not run."
    )
    return (line,)


def _trace_line(report: ReviewReport, scrub: Callable[[str], str]) -> tuple[str, ...]:
    """The run's trace id, when the review ran traced (issue #926): the
    one handle the post may carry to look the run up by. A controller hex
    id, never an error message, exception text, URL or provider detail --
    the failure's own text stays in the draft, the telemetry and the trace."""
    if not report.trace_id:
        return ()
    return (f"Trace id: `{scrub(report.trace_id)}`.",)


def _section(
    title: str,
    items: tuple[str, ...],
    scrub: Callable[[str], str],
    limit: int = MAX_QUOTED_CHARS,
) -> str:
    if not items:
        listed = "None."
    else:
        listed = "\n".join(
            f"- {render_quoted(quote_untrusted(item, limit, scrub=scrub))}"
            for item in items
        )
    return f"## {title}\n\n{listed}"


def _carried_section(
    title: str, items: tuple[str, ...], scrub: Callable[[str], str]
) -> str:
    """The delta post's resolved and carried sections, rendered unlike
    the ordinary ones: each bullet is one line the controller assembled
    and already quoted when the draft was written, so it is posted
    scrubbed and uncapped -- the same rule the Findings section runs on
    -- instead of re-quoted and cut at the quoting default, which cut a
    resolution's reason off a bullet that was well under the post limit
    (round-5 review of #748). The invariant is the Findings section's:
    these bullets reach `ReviewReport` only through `summarize_draft`,
    from a draft the coordinator rendered."""
    if not items:
        listed = "None."
    else:
        listed = "\n".join(f"- {render_quoted(scrub(item))}" for item in items)
    return f"## {title}\n\n{listed}"


def _secrets_section(
    report: ReviewReport, scrub: Callable[[str], str]
) -> tuple[str, ...]:
    """The possible committed secrets in the diff (D33, issue #1417), or
    nothing when the scan found none. They are the controller's findings,
    not a lens's, so the severity floor, the brief form and the length cut
    leave them alone; the list is capped instead, and the count left out
    is named. Each bullet is the draft's own line, posted as the Findings
    section posts one."""
    if not report.secrets:
        return ()
    shown = report.secrets[:MAX_POSTED_SECRETS]
    lines = [f"- {render_quoted(scrub(item))}" for item in shown]
    more = len(report.secrets) - len(shown)
    if more:
        lines.append(f"[{more} more in the draft]")
    return (
        "## Possible committed secrets\n\n"
        "Found by a pattern scan of the diff, not by the model. Values are "
        "never shown. A committed secret stays in the repository's history: "
        "if one is real, rotate it, then remove it.\n\n" + "\n".join(lines),
    )


def held_note(held: int) -> str:
    """The Findings section's hold note, when the hold is the note: what
    the repo's severity floor kept out of this post, named the way the
    cut note names its count, so an emptied list cannot read as clean."""
    return (
        f"[no finding at or above the repo's severity floor; {held} "
        "below-floor finding(s) from preference-tier lenses held in "
        "the draft]"
    )


def held_clause(held: int) -> str:
    """The hold folded into a stronger note's sentence (the incomplete
    review's, or the cut's): the count stays named, the stronger claim
    stays the note's own."""
    return (
        f" The repo's severity floor also held {held} below-floor "
        "finding(s) from preference-tier lenses in the draft."
    )


def _findings_section(
    items: tuple[str, ...],
    scrub: Callable[[str], str],
    dropped: int = 0,
    held: int = 0,
    incomplete: bool = False,
    posted_inline: int = 0,
) -> str:
    """The Findings section, rendered unlike every other section.

    A finding bullet is one line the controller assembled (`_finding_line`):
    every model-authored field in it is already one inert code span -- the
    controller's own `quote_untrusted` escaped its backticks, markup and
    control characters when the draft was written -- and the scaffolding
    around those spans (the minted id, the severity tags, the lens name, the
    Fix:/Evidence: labels) is controller text. Wrapping the whole line in a
    second code span would add nothing and hide the inner ones -- their
    backticks would surface as \\u0060 and their quotes as \\\" -- and its
    200-character default would cut a real finding's Fix and Evidence off
    (the controller mints finding text at 600 and evidence at 1,200
    characters). So the line is posted as the controller rendered it,
    scrubbed and uncapped, with each inner span turned from its JSON
    literal into inert Markdown by `render_quoted` (issue #1053). The invariant this rests on -- findings reach
    `ReviewReport` only through `summarize_draft`, from a draft the
    coordinator rendered -- is pinned by the round-trip tests through the
    real `render_draft`.

    `dropped` is the count of whole findings the 65,000-character cut
    removed from the end of the list (the draft lists findings most severe
    first): the cut never lands inside a finding's inner code span, so an
    overflowing post drops findings whole and the section names them
    instead of leaving an unclosed span or a false none.

    `incomplete` is the review's coverage, read fail-closed by
    `render_comment`: an empty section on an incomplete review cannot read
    as a clean bill (issue #750). Incompleteness is never hidden (the fix
    brief's call on the #757 composition): on an incomplete review the
    incomplete note wins the empty section, and the cut and held counts
    fold into whichever note wins, so no combination of the three leaves
    the section reading as a plain `None.`.

    `held` is the count of below-floor findings the repo's severity floor
    (config slice S3, D84) keeps out of this post -- preference-tier
    lenses' findings below the floor, carried in the draft. The section
    names the hold the way it names the cut, so a floor that emptied the
    list cannot read as a clean review.

    The placement annotations (issue #889) ride on the kept lines
    themselves -- a finding posted inline names its lines, a kept one
    names why -- and `posted_inline` counts the inline comments the
    payload carries; a finding the cut drops takes its own annotation
    with it, and its inline comment still posts."""
    if items:
        listed = "\n".join(f"- {render_quoted(scrub(item))}" for item in items)
        if dropped:
            listed += (
                f"\n[{dropped} of {dropped + len(items)} findings"
                " cut to fit the post limit]"
            )
        if held:
            listed += (
                f"\n[{held} below-floor finding(s) from preference-tier lenses"
                " held in the draft by the repo's severity floor]"
            )
        if posted_inline:
            listed += (
                f"\n[{posted_inline} finding(s) also posted as inline review "
                "comments on the lines they quote]"
            )
    elif incomplete:
        # Incompleteness wins the empty section (the fix brief's call on
        # the #757 composition): the stronger claim is never hidden, and
        # the cut and held counts fold into its note so neither is lost.
        listed = (
            "None -- the review is incomplete, so this is not a clean bill; "
            "see Lenses not run and Limit stops."
        )
        if dropped:
            listed += f" All {dropped} findings were cut to fit the post limit."
        if held:
            listed += held_clause(held)
    elif dropped:
        listed = f"[all {dropped} findings cut to fit the post limit]"
        if held:
            listed += held_clause(held)
    elif held:
        listed = held_note(held)
    else:
        listed = "None."
    return f"## Findings\n\n{listed}"


class PostLedger:
    """Review ids already accepted by GitHub, keyed by ``post_key``."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._ids: dict[str, int] = {}
        if path.exists():
            self._ids = _load(path)

    def seen(self, key: str) -> int | None:
        with self._lock:
            return self._ids.get(key)

    def record(self, key: str, review_id: int) -> None:
        with self._lock:
            self._ids[key] = review_id
            make_private_dirs(self._path.parent)
            tmp = self._path.with_name(self._path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._ids, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._path)


def _load(path: Path) -> dict[str, int]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BoundaryError(f"cannot read the post ledger {path}") from exc
    if not isinstance(raw, dict):
        raise BoundaryError(f"post ledger {path} is not an object")
    ids: dict[str, int] = {}
    for key, value in raw.items():
        if (
            not isinstance(key, str)
            or isinstance(value, bool)
            or not isinstance(value, int)
        ):
            raise BoundaryError(f"post ledger {path} holds an unusable record")
        ids[key] = value
    return ids


class ReviewPoster:
    def __init__(
        self,
        transport: Transport,
        tokens: TokenSource,
        ledger: PostLedger,
        scrub: Callable[[str], str],
        *,
        api_url: str = API_URL,
        timeout_s: float = 30.0,
        max_pages: int = DEFAULT_MAX_PAGES,
        now: Callable[[], float] | None = None,
        secrets: Callable[[], tuple[str, ...]] | None = None,
        bot_login: str = "",
        diff_tokens: TokenSource | None = None,
        state_dir: Path | None = None,
        check_tokens: TokenSource | None = None,
        status_tokens: TokenSource | None = None,
    ) -> None:
        self._transport = transport
        self._tokens = tokens
        self._ledger = ledger
        self._scrub = scrub
        self._api_url = api_url.rstrip("/")
        self._timeout_s = timeout_s
        self._max_pages = max_pages
        self._now = now or time.monotonic
        self._secrets = secrets or (lambda: ())
        self._bot_login = bot_login
        # The state directory the run directories live under: where the
        # stale-thread report is appended to the run's draft (issue
        # #889). None -- the tests' direct constructions -- appends
        # nowhere.
        self._state_dir = state_dir
        # The diff reads' own token: the comparison endpoint's
        # fine-grained permission is Contents read, which the posting
        # token does not ask for and must not -- the diff token is a
        # separate mint from the same installation, read-only, serving
        # only these reads. None shares the posting token (the tests'
        # direct constructions).
        self._diff_tokens = diff_tokens or tokens
        # The fallback channels' own mints (D1262): `checks: write` and
        # `statuses: write`, each asked for only when the App refused the
        # posting token, and each its own token so the posting token's
        # scope stays pull_requests only. None skips that channel.
        self._check_tokens = check_tokens
        self._status_tokens = status_tokens
        self._verdict_transport = _repeating(transport)
        # One poster is shared by every worker. The attempt deadline is
        # per thread so one worker finishing cannot clear another's.
        self._attempt = threading.local()

    def credential_secrets(self) -> tuple[str, ...]:
        """The App key and every token this poster has minted, for the
        service log scrubber."""
        return self._secrets()

    def post(
        self,
        event: PrEvent,
        report: ReviewReport,
        post_config: Callable[[], PostConfigRead] | None = None,
        stale_report: Callable[[Sequence[str]], None] | None = None,
    ) -> bool:
        """True when this commit was already posted and nothing new was created.

        `post_config` is the repo's own post configuration (config slice
        S3, D84) as a lazy source the caller resolved from the
        `REVIEW.md` on the repo's default branch; it is read after this
        method's own dedupe checks, so an already-posted head spends no
        read. None is the default post."""
        key = post_key(event)
        # An error or partial post does not occupy the head's own key
        # (D92's fix round): the same head must be reviewable again once
        # the key is served, so a refused-key post dedupes under its own
        # ledger key and its own marker, and a later real review of the
        # head posts normally.
        errored = bool(report.review_error)
        ledger_key = f"{key} error" if errored else key
        marker = error_marker_for(key) if errored else marker_for(key)
        if self._ledger.seen(ledger_key) is not None:
            self._publish_verdict(event, report)
            return True
        self._attempt.deadline = self._now() + _ATTEMPT_DEADLINE_S
        self._attempt.optional_reads = self._now() + _OPTIONAL_READS_BUDGET_S
        try:
            existing = self._find(event, marker)
            if existing is not None:
                self._ledger.record(ledger_key, existing)
                self._publish_verdict(event, report)
                return True
            # After the list, under the queue lock, and before the create.
            # A review GitHub has already accepted cannot be recalled.
            # A missing hook must not post.
            check = before_send.get()
            if check is None:
                raise PostHookMissing("the pre-create check is not set")
            if not check():
                raise PostNotCurrent(
                    "the head moved or the post was stopped before the review was sent"
                )
            config = post_config() if post_config is not None else None
            read = self._placements(event, report)
            placements, diff_files = (None, ()) if read is None else read
            stale: tuple[str, ...] = ()
            if not report.review_error:
                # The stale-thread report is the review's own hygiene,
                # not the inline comments' decoration: a clean review is
                # when yesterday's threads go stale, so it runs for
                # every review that is a review, with the current
                # findings' own locations -- however many went inline --
                # as its coverage. The dedupe reads the pull request's
                # existing review comments and rides the placements;
                # both reads are ones this post can go on without --
                # each failure leaves the post the shape it would have
                # had, never blocks it (issue #889, D99): the dedupe
                # degrades to maybe-missed repeats, the report to
                # silence.
                covered = _coverage(report)
                if placements is not None:
                    try:
                        prior = self._prior_comments(event)
                    except Exception as exc:  # noqa: BLE001 -- a comments read must never fail the post
                        _log_degraded("prior-comments", exc, event)
                        prior = ()
                    placements = tuple(
                        _suppress(line, placement, prior, self._bot_login, self._scrub)
                        for line, placement in zip(
                            report.findings, placements, strict=True
                        )
                    )
                stale = self._stale_lines(event, covered)
            kept, _held = apply_severity_floor(
                report.findings, config.floor if config is not None else None
            )
            comments, body_placements = _inline_batch(
                report.findings, placements, kept, self._scrub, diff_files
            )
            body = render_comment(
                report,
                key,
                self._scrub,
                delta_from=event.delta_from,
                post=config,
                placements=body_placements,
            )
            payload = comment_payload(event.head_sha, body, comments)
            try:
                review_id = self._create(event, payload)
            except PostRejected as exc:
                if not comments:
                    raise
                _log_degraded("inline-refused", exc, event, f" dropped={len(comments)}")
                # A review GitHub rejects over an inline comment -- a
                # placement it will not take -- must not lose the
                # findings: one retry as the body-only review, every
                # finding in the body, and no loop (issue #889).
                body = render_comment(
                    report,
                    key,
                    self._scrub,
                    delta_from=event.delta_from,
                    post=config,
                    placements=None,
                )
                review_id = self._create(event, comment_payload(event.head_sha, body))
            self._ledger.record(ledger_key, review_id)
            self._publish_verdict(event, report)
            if stale:
                self._report_stale(event, stale, stale_report)
        finally:
            self._attempt.deadline = None
            self._attempt.optional_reads = None
        return False

    def _publish_verdict(self, event: PrEvent, report: ReviewReport) -> None:
        """The opt-in rule-based merge verdict (D1326) as the `atlas/verdict`
        commit status. Best effort: the review is already posted, so a
        missing `statuses: write` grant, a refused mint or a GitHub error
        costs the status and nothing else. An errored review never
        publishes one.

        The write is repeated when it was lost or refused in passing, and
        the post ledger records the one GitHub took. A post that finds its
        review already there publishes the status if that record is missing:
        the service can have died between the two (#1529)."""
        where = f"repo={event.repo} pr={event.pr_number} sha={event.head_sha[:12]}"
        if report.review_error or self._status_tokens is None:
            return
        payload = status_payload(report.merge_verdict)
        if payload is None:
            # One line per review that publishes nothing: a repo that has
            # not opted in, a verdict the review never computed, or one this
            # module does not recognise.
            reason = (
                "no verdict in report"
                if report.merge_verdict is None
                else "unusable verdict"
            )
            _log_verdict(f"no status posted: {reason} {where}")
            return
        ledger_key = f"{post_key(event)} verdict"
        if self._ledger.seen(ledger_key) is not None:
            return
        try:
            response = self._fallback_write(
                self._status_tokens,
                f"{self._repo_url(event)}/statuses/{quote(event.head_sha, safe='')}",
                payload,
                transport=self._verdict_transport,
            )
        except Exception as exc:  # noqa: BLE001 -- best effort, but never silent
            # The review is posted; the status is the only thing lost, and a
            # missing `statuses: write` grant is visible.
            _log_verdict(f"status not posted {_cause(exc)} {where}")
            return
        try:
            self._ledger.record(ledger_key, _created_id(response, "commit status"))
        except Exception as exc:  # noqa: BLE001 -- GitHub has the status; a repeat is the same one
            _log_verdict(f"status not recorded {type(exc).__name__} {where}")

    def _placements(
        self, event: PrEvent, report: ReviewReport
    ) -> tuple[tuple[Placement, ...], tuple[DiffFile, ...]] | None:
        """One placement per finding in the report's order, or None when
        none was attempted: a report with no findings, an error post
        (which is not a review), or a diff this poster could not read --
        the body-only post is then exactly the one this service has
        always sent, and the missing inline comments are the feature not
        happening, not the review failing. The reads run inside the
        attempt's optional-reads budget, so a slow read costs the inline
        comments, never the create."""
        if not report.findings or report.review_error:
            return None
        try:
            diff = self._pull_diff(event)
        except Exception as exc:  # noqa: BLE001 -- a diff read must never fail the post
            _log_degraded("diff-read", exc, event)
            return None
        files = parse_hunks(diff)
        return tuple(draft_placement(line, files) for line in report.findings), files

    def _prior_comments(self, event: PrEvent) -> tuple[ExistingComment, ...]:
        """The pull request's existing review comments, one page walk like
        the review list's. A read that fails raises, and the caller
        degrades to no dedupe -- a maybe-missed repeat is not worth
        failing a post over; a list cut off at the page cap yields what
        was read. The body carries every finding either way."""
        url: str | None = self._comments_url(event)
        items: list[Json] = []
        pages = 0
        while url is not None and pages < self._max_pages:
            response = self._request("GET", url, None, optional=True)
            _raise_for_status(response, "GitHub review-comment list")
            try:
                data = json.loads(response.body)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise BoundaryError(
                    "GitHub review-comment list returned non-JSON"
                ) from exc
            if not isinstance(data, list):
                raise BoundaryError("GitHub review-comment list returned a non-array")
            items.extend(data)
            pages += 1
            url = next_link(response.header("Link"))
            if url is not None and not url.startswith(f"{self._api_url}/"):
                raise BoundaryError("refusing a review-comment-list link off the API")
        return parse_comments(items)

    def _comments_url(self, event: PrEvent) -> str:
        owner, name = event.repo.split("/", 1)
        return (
            f"{self._api_url}/repos/{quote(owner, safe='')}/"
            f"{quote(name, safe='')}/pulls/{event.pr_number}/comments"
            "?per_page=100"
        )

    def _stale_lines(
        self, event: PrEvent, covered: Sequence[Coverage]
    ) -> tuple[str, ...]:
        """The stale-thread report's lines, or an empty report when the
        threads read says nothing: a read that fails is a report that did
        not happen, never a failed post, and a list cut off at the page
        cap reports what was read (the report only ever asks a person to
        look; it resolves nothing). The coverage is the current
        findings' own locations, not the inline comments' -- a finding
        the summary keeps still covers its subject."""
        threads: list[ReviewThread] = []
        after: str | None = None
        try:
            for _ in range(self._max_pages):
                page, cursor = threads_page(self._graphql(event, after))
                threads.extend(page)
                if cursor is None:
                    break
                after = cursor
        except Exception as exc:  # noqa: BLE001 -- a threads read must never fail the post
            _log_degraded("review-threads", exc, event)
            return ()
        return stale_threads(tuple(threads), self._bot_login, covered)

    def _graphql(self, event: PrEvent, after: str | None) -> Json:
        owner, name = event.repo.split("/", 1)
        variables = {
            "owner": owner,
            "name": name,
            "number": event.pr_number,
            "after": after,
        }
        body = json.dumps({"query": THREADS_QUERY, "variables": variables}).encode()
        response = self._request(
            "POST", f"{self._api_url}/graphql", body, optional=True
        )
        _raise_for_status(response, "GitHub review threads")
        try:
            data = json.loads(response.body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BoundaryError("GitHub GraphQL returned non-JSON") from exc
        return data

    def _report_stale(
        self,
        event: PrEvent,
        lines: tuple[str, ...],
        sink: Callable[[Sequence[str]], None] | None,
    ) -> None:
        """The report's two destinations: the service log, through the
        sink this post was handed, and the run's draft -- appended under
        its own heading, once, so a retry that re-reads the draft cannot
        double it. The report resolves nothing (D99's report-only first
        step)."""
        if sink is not None:
            # A sink that raises costs the log line, not the post: the
            # review is already on GitHub and recorded, and a raise here
            # would defer it for a retry whose ledger entry returns
            # early -- the report would then never land anywhere. The
            # draft append below is independent and runs either way.
            with suppress(Exception):
                sink(lines)
        if self._state_dir is None:
            return
        draft = run_dir(self._state_dir, event) / "draft.md"
        if not draft.is_file():
            return
        try:
            text = draft.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return
        if _stale_section_present(text):
            return
        section = (
            "\n\n"
            + _STALE_HEADING
            + "\n\n"
            + "\n".join(f"- {line}" for line in lines)
            + "\n"
        )
        try:
            with draft.open("a", encoding="utf-8") as handle:
                handle.write(section)
        except OSError:
            return

    def _pull_diff(self, event: PrEvent) -> str:
        """The pull request's diff, pinned to the reviewed commit: the
        comparison of the pull request's own base tip against this
        event's head SHA, served as the diff media type renders it.

        The pull request's own diff endpoint serves whatever head GitHub
        holds at read time, while the payload pins ``commit_id`` to the
        event's head -- a push landing between the pre-create check and
        this read would have the placements describe a tree the payload
        does not name. The comparison endpoint takes commit SHAs in its
        basehead and its ``application/vnd.github.diff`` media type
        returns the diff, and the comparison is measured from the merge
        base its own response carries (`merge_base_commit`) -- the base
        side is therefore the same one the review's own diff read stood
        on, for as long as the base branch has not moved between the
        review and this post, the condition the current-diff read always
        ran under
        (https://docs.github.com/en/rest/commits/commits, "Compare two
        commits")."""
        base = self._pull_base(event)
        owner, name = event.repo.split("/", 1)
        url = (
            f"{self._api_url}/repos/{quote(owner, safe='')}/"
            f"{quote(name, safe='')}/compare/{quote(base, safe='')}"
            f"...{quote(event.head_sha, safe='')}"
        )
        response = self._request(
            "GET",
            url,
            None,
            accept=_DIFF_ACCEPT,
            optional=True,
            tokens=self._diff_tokens,
        )
        _raise_for_status(response, "GitHub pull-request diff")
        return response.body.decode("utf-8", errors="replace")

    def _pull_head(self, event: PrEvent) -> str:
        """The pull request's current head SHA, one JSON read: the
        currency check the pending-request removal runs before its
        DELETE, so an old head's ledger entry cannot authorize removing
        a newer request's pin. A reply without a usable head raises --
        the removal's caller records the gap and the pin stays."""
        owner, name = event.repo.split("/", 1)
        url = (
            f"{self._api_url}/repos/{quote(owner, safe='')}/"
            f"{quote(name, safe='')}/pulls/{event.pr_number}"
        )
        response = self._request("GET", url, None)
        _raise_for_status(response, "GitHub pull request")
        try:
            data = json.loads(response.body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BoundaryError("GitHub pull request returned non-JSON") from exc
        head = data.get("head") if isinstance(data, dict) else None
        sha = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(sha, str) or not sha:
            raise BoundaryError("GitHub pull request names no head sha")
        return sha

    def _pull_base(self, event: PrEvent) -> str:
        """The pull request's base tip, the comparison's base end: one
        JSON read of the pull request, whose `base.sha` is a commit SHA
        -- URL-safe where a branch name's slashes are not."""
        owner, name = event.repo.split("/", 1)
        url = (
            f"{self._api_url}/repos/{quote(owner, safe='')}/"
            f"{quote(name, safe='')}/pulls/{event.pr_number}"
        )
        response = self._request(
            "GET", url, None, optional=True, tokens=self._diff_tokens
        )
        _raise_for_status(response, "GitHub pull request")
        try:
            data = json.loads(response.body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BoundaryError("GitHub pull request returned non-JSON") from exc
        base = data.get("base") if isinstance(data, dict) else None
        sha = base.get("sha") if isinstance(base, dict) else None
        if not isinstance(sha, str) or not sha:
            raise BoundaryError("GitHub pull request names no base sha")
        return sha

    def _create(self, event: PrEvent, payload: Mapping[str, object]) -> int:
        if payload.get("event") != "COMMENT":
            raise RefusedReviewEvent(str(payload.get("event")))
        response = self._request("POST", self._url(event), json.dumps(payload).encode())
        _raise_for_status(response, "GitHub review post")
        try:
            data = json.loads(response.body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise BoundaryError("GitHub review post returned non-JSON") from exc
        review_id = data.get("id") if isinstance(data, dict) else None
        if isinstance(review_id, bool) or not isinstance(review_id, int):
            raise BoundaryError("GitHub review post returned no review id")
        return review_id

    def _find(self, event: PrEvent, marker: str) -> int | None:
        url: str | None = self._url(event)
        pages = 0
        while url is not None and pages < self._max_pages:
            response = self._request("GET", url, None)
            _raise_for_status(response, "GitHub review list")
            try:
                data = json.loads(response.body)
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                raise BoundaryError("GitHub review list returned non-JSON") from exc
            if not isinstance(data, list):
                raise BoundaryError("GitHub review list returned a non-array")
            for item in data:
                found = _marked(item, marker, event.head_sha, self._bot_login)
                if found is not None:
                    return found
            pages += 1
            url = next_link(response.header("Link"))
            if url is not None and not url.startswith(f"{self._api_url}/"):
                raise BoundaryError("refusing a review-list link off the API")
        if url is not None:
            raise BoundaryError(
                "review list was cut off before the idempotency check finished"
            )
        return None

    def _url(self, event: PrEvent) -> str:
        owner, name = event.repo.split("/", 1)
        owner_q, name_q = quote(owner, safe=""), quote(name, safe="")
        return (
            f"{self._api_url}/repos/{owner_q}/{name_q}/pulls/"
            f"{event.pr_number}/reviews?per_page=100"
        )

    def publish_fallback(
        self, event: PrEvent, report: ReviewReport
    ) -> tuple[tuple[str, ...], str]:
        """Publish a review the App may not post (D1262): first as a
        completed, neutral check run carrying the same scrubbed body the
        review would have had, and, when that is refused too, as a commit
        status naming the outcome in one fixed sentence. Returns the
        channels that took it (one at most, or none) and what each refused
        channel answered. It never raises and never retries: each refusal
        is the installation's grant, and the worker logs the gap.

        A channel already recorded in the post ledger for this head is not
        written again, so a re-post of the same head after a restart does
        not stack a second check run."""
        key = post_key(event)
        base = f"{key} error" if report.review_error else key
        errors: list[str] = []
        channels = (
            (FALLBACK_CHANNEL_CHECK, self._check_tokens, self._fallback_check),
            (FALLBACK_CHANNEL_STATUS, self._status_tokens, self._fallback_status),
        )
        for channel, tokens, write in channels:
            if tokens is None:
                continue
            ledger_key = f"{base} fallback {channel}"
            if self._ledger.seen(ledger_key) is not None:
                return (channel,), "; ".join(errors)
            try:
                record_id = write(event, report, key, tokens)
            except _ChannelRefused as exc:
                # The App does not grant this channel: the next one may.
                errors.append(f"{channel}: refused: {exc}")
                continue
            except Exception as exc:  # noqa: BLE001 -- a transient failure must not fall through
                # A 5xx, a timeout or a malformed answer is not a refusal.
                # Falling through would let the count-only commit status
                # stand in for a check run that could carry the findings,
                # so the walk stops here and the worker logs them.
                errors.append(f"{channel}: {type(exc).__name__}: {exc}")
                return (), "; ".join(errors)
            try:
                self._ledger.record(ledger_key, record_id)
            except Exception as exc:  # noqa: BLE001 -- the channel already took the review
                errors.append(f"{channel} ledger: {type(exc).__name__}: {exc}")
            return (channel,), "; ".join(errors)
        return (), "; ".join(errors)

    def _fallback_check(
        self, event: PrEvent, report: ReviewReport, key: str, tokens: TokenSource
    ) -> int:
        body = render_comment(
            report, key, self._scrub, delta_from=event.delta_from, placements=None
        )
        encoded = body.encode("utf-8")
        if len(encoded) > _CHECK_TEXT_MAX:
            budget = _CHECK_TEXT_MAX - len(_CHECK_TEXT_CUT.encode("utf-8"))
            head = encoded[:budget].decode("utf-8", errors="ignore")
            cut = head.rfind("\n")
            body = (head[:cut] if cut > 0 else head) + _CHECK_TEXT_CUT
        payload = {
            "name": FALLBACK_CHECK_NAME,
            "head_sha": event.head_sha,
            "status": "completed",
            "conclusion": "neutral",
            "output": {
                "title": "Atlas review",
                "summary": _FALLBACK_SUMMARY,
                "text": body,
            },
        }
        response = self._fallback_write(
            tokens, f"{self._repo_url(event)}/check-runs", payload
        )
        return _created_id(response, "check run")

    def _fallback_status(
        self, event: PrEvent, report: ReviewReport, key: str, tokens: TokenSource
    ) -> int:
        if report.review_error:
            head = "Atlas review skipped (model access unavailable)"
        else:
            count = len(report.findings)
            head = f"Atlas review finished with {count} finding(s)"
        description = (
            f"{head}; the App may not post reviews here (needs Pull requests: write)"
        )[:_STATUS_DESCRIPTION_MAX]
        payload = {
            "state": "success",
            "context": FALLBACK_STATUS_CONTEXT,
            "description": description,
        }
        response = self._fallback_write(
            tokens,
            f"{self._repo_url(event)}/statuses/{quote(event.head_sha, safe='')}",
            payload,
        )
        return _created_id(response, "commit status")

    def _fallback_write(
        self,
        tokens: TokenSource,
        url: str,
        payload: Mapping[str, object],
        *,
        transport: Transport | None = None,
    ) -> HttpResponse:
        """One fallback write, with a token the caller's channel minted.
        Any refusal raises with the status code only: a response body is
        never echoed into the log."""
        try:
            token = tokens.token()
        except PermissionRefusedError as exc:
            raise _ChannelRefused(str(exc)) from None
        except BoundaryError as exc:
            minted = getattr(exc, "response", None)
            if (
                isinstance(minted, HttpResponse)
                and minted.status in _MINT_REFUSALS
                and not _rate_limited(minted)
            ):
                raise _ChannelRefused(f"token mint HTTP {minted.status}") from None
            raise
        response = (transport or self._transport).request(
            "POST",
            url,
            {
                "Authorization": f"Bearer {token}",
                "Accept": _JSON_ACCEPT,
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "code-quality-atlas-reviewer",
                "Content-Type": "application/json",
            },
            json.dumps(payload).encode(),
            self._timeout_s,
        )
        if response.status in _MINT_REFUSALS and not _rate_limited(response):
            raise _ChannelRefused(f"HTTP {response.status}")
        if not 200 <= response.status < 300:
            raise BoundaryError(f"HTTP {response.status}")
        return response

    def _repo_url(self, event: PrEvent) -> str:
        owner, name = event.repo.split("/", 1)
        return f"{self._api_url}/repos/{quote(owner, safe='')}/{quote(name, safe='')}"

    def remove_requested_reviewer(self, event: PrEvent, identity: str) -> bool:
        """Remove the pending review request a native trigger left
        (issue #1052): ``DELETE /repos/{repo}/pulls/{number}/requested_
        reviewers`` with the posting token -- the token's pull_requests:
        write is the only write it holds, and the only one the removal
        needs. ``identity`` is the login requested, or
        ``team:<org>/<slug>`` for a configured team, whose slug goes in
        the body's ``team_reviewers``.

        Two gates stand before the DELETE, and either answering False
        means the pin stays. The first is the ledger: the removal fires
        only for a head whose review this poster has recorded as posted,
        so a caller that reaches for a head whose review never landed
        leaves the request where it is. The second is currency: the
        requested-reviewers list is the pull request's, not a commit's,
        so the head the ledger names must still be the pull request's
        current head -- a delayed re-request of an old head carries an
        authorization its own review earned, not one over the newer
        request a later head is waiting on. A 404 or 422 from the DELETE
        is the request already gone -- the ordinary race with the
        requester's own undo, or a GitHub that never pinned it -- and
        reads as done, True. Any other refusal or error raises, and the
        worker records it on the telemetry only: nothing here undoes the
        review the post just landed."""
        if self._ledger.seen(post_key(event)) is None:
            return False
        if self._pull_head(event) != event.head_sha:
            # The ledger records that this head was once posted; removal
            # also needs it to still be the pull request's current head.
            # A delayed or redelivered request for an old head must not
            # remove the pin a newer request left pending: the
            # requested-reviewers list is the pull request's, not a
            # commit's, and the old head's authorization ends at its own
            # review.
            return False
        owner, name = event.repo.split("/", 1)
        url = (
            f"{self._api_url}/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
            f"/pulls/{event.pr_number}/requested_reviewers"
        )
        slug = identity.removeprefix("team:").partition("/")[2]
        body = (
            {"team_reviewers": [slug]}
            if identity.startswith("team:")
            else {"reviewers": [identity]}
        )
        response = self._request("DELETE", url, json.dumps(body).encode())
        if response.status in {404, 422}:
            return True
        _raise_for_status(response, "GitHub review-request removal")
        return True

    def _remaining(self) -> float | None:
        deadline = getattr(self._attempt, "deadline", None)
        if deadline is None:
            return None
        return deadline - self._now()

    def _optional_remaining(self) -> float | None:
        """The optional reads' own share of the attempt: the budget they
        must finish inside, so the review create -- and the body-only
        retry a 422 earns -- always has the rest of the attempt deadline
        to itself. None outside an attempt."""
        deadline = getattr(self._attempt, "optional_reads", None)
        if deadline is None:
            return None
        return deadline - self._now()

    def _request(
        self,
        method: str,
        url: str,
        body: bytes | None,
        accept: str = _JSON_ACCEPT,
        *,
        tokens: TokenSource | None = None,
        optional: bool = False,
    ) -> HttpResponse:
        source = tokens or self._tokens
        remaining = self._remaining()
        if remaining is not None and remaining <= 0:
            raise BoundaryError("post attempt deadline")
        cap = remaining
        if optional and cap is not None:
            budget = self._optional_remaining()
            if budget is not None and budget <= 0:
                raise BoundaryError("the optional reads' budget is spent")
            if budget is not None:
                cap = min(cap, budget)
        timeout = self._timeout_s if cap is None else min(self._timeout_s, cap)
        limit = getattr(source, "limit_timeout", None)
        if limit is not None and cap is not None:
            limit(cap)
        token = _mint(source)
        remaining = self._remaining()
        if remaining is not None and remaining <= 0:
            raise BoundaryError("post attempt deadline")
        if optional:
            budget = self._optional_remaining()
            if budget is not None and budget <= 0:
                raise BoundaryError("the optional reads' budget is spent")
            if budget is not None:
                remaining = remaining if remaining is None else min(remaining, budget)
        if remaining is not None:
            timeout = min(self._timeout_s, remaining)
        return self._transport.request(
            method,
            url,
            {
                "Authorization": f"Bearer {token}",
                "Accept": accept,
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "code-quality-atlas-reviewer",
                "Content-Type": "application/json",
            },
            body,
            timeout,
        )


def _repeating(transport: Transport) -> Transport:
    """``transport`` for a request that is safe to send twice: a commit
    status, where the newest one stands, and a token mint. The retries are
    bounded for each request, so the service's life needs no total."""
    return RetryingTransport(transport, methods=frozenset({"POST"}), total_s=math.inf)


def _mint(source: TokenSource) -> str:
    """The token, with a refused mint mapped to the worker's outcomes: a
    token minted without the write, or a mint the installation refuses
    (`_MINT_REFUSALS`, not rate-limited), is `PostPermissionRefused` --
    the App may not post here, and the worker publishes the review
    elsewhere (D1262); a bad credential is `PostAuthError`; a rate
    limit waits."""
    try:
        return source.token()
    except PermissionRefusedError as exc:
        raise PostPermissionRefused(f"GitHub App token mint: {exc}") from None
    except BoundaryError as exc:
        response = getattr(exc, "response", None)
        if isinstance(response, HttpResponse):
            if response.status in _MINT_REFUSALS and not _rate_limited(response):
                raise PostPermissionRefused(
                    f"GitHub App token mint HTTP {response.status}"
                ) from None
            _raise_for_status(response, "GitHub App token mint")
        if "HTTP 401" in str(exc):
            raise PostAuthError(str(exc)) from None
        raise


def _raise_for_status(response: HttpResponse, what: str) -> None:
    if 200 <= response.status < 300:
        return
    if response.status == 422:
        raise PostRejected(f"{what} HTTP 422")
    wait = _retry_wait(response)
    # GitHub answers a secondary rate limit with 403 or 429. The phrase in
    # the body of another status does not make it one: a 401 is a bad
    # credential and must not be retried as a rate limit (issue #675).
    if response.status in {403, 429} and _secondary_limit(response):
        wait = min(max(wait or 0.0, _SECONDARY_FLOOR_S), _MAX_RETRY_AFTER_S)
        raise RateLimited(f"{what} HTTP {response.status}", wait)
    if response.status == 429 or (response.status == 403 and wait is not None):
        raise RateLimited(f"{what} HTTP {response.status}", wait or 0.0)
    if response.status == 403:
        # Not a rate limit (both shapes are handled above): GitHub refusing
        # this token the endpoint, "Resource not accessible by integration".
        raise PostPermissionRefused(f"{what} HTTP 403")
    if response.status == 401:
        raise PostAuthError(f"{what} HTTP 401")
    raise BoundaryError(f"{what} HTTP {response.status}")


def _retry_wait(response: HttpResponse) -> float | None:
    """Seconds until GitHub asked us to try again, or None when the
    response is not a rate limit. A wait longer than the cap is cut."""
    header = response.header("Retry-After")
    if header is not None:
        try:
            return min(max(0.0, float(header)), _MAX_RETRY_AFTER_S)
        except ValueError:
            try:
                moment = parsedate_to_datetime(header)
            except (TypeError, ValueError, OverflowError):
                moment = None
            if moment is not None:
                return min(
                    max(0.0, moment.timestamp() - time.time()), _MAX_RETRY_AFTER_S
                )
    remaining = response.header("x-ratelimit-remaining")
    reset = response.header("x-ratelimit-reset")
    # GitHub sends the reset header on ordinary responses. It is a rate
    # limit only when the remaining budget is zero.
    if remaining == "0" and reset is not None:
        try:
            return min(max(0.0, float(reset) - time.time()), _MAX_RETRY_AFTER_S)
        except ValueError:
            return None
    if response.status == 429:
        return 0.0
    return None


def _rate_limited(response: HttpResponse) -> bool:
    """True when GitHub is asking the caller to wait rather than refusing:
    a wait header with no budget left, a 429, or a secondary limit."""
    return _retry_wait(response) is not None or (
        response.status in {403, 429} and _secondary_limit(response)
    )


def _secondary_limit(response: HttpResponse) -> bool:
    try:
        text = response.body.decode("utf-8", errors="replace").lower()
    except (UnicodeError, AttributeError):
        return False
    return "secondary rate limit" in text


class _ChannelRefused(Exception):
    """A fallback channel the App does not grant: a refused mint, a token
    without the write, or a non-rate-limited 403/404/422 on the write.
    Only this falls through to the next channel."""


def _created_id(response: HttpResponse, what: str) -> int:
    try:
        data = json.loads(response.body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise BoundaryError(f"GitHub {what} create returned non-JSON") from exc
    value = data.get("id") if isinstance(data, dict) else None
    if not isinstance(value, int) or isinstance(value, bool):
        raise BoundaryError(f"GitHub {what} create returned no id")
    return value


def _marked(item: object, marker: str, sha: str, bot_login: str) -> int | None:
    """A review already posted for this commit by this App. A review a
    person wrote, one from another App, or one attached to another commit,
    does not count, so planting the marker cannot suppress this post."""
    if not bot_login or not isinstance(item, dict) or item.get("commit_id") != sha:
        return None
    user = item.get("user")
    if not isinstance(user, dict) or user.get("type") != "Bot":
        return None
    if user.get("login") != bot_login:
        return None
    body, review_id = item.get("body"), item.get("id")
    if not isinstance(body, str) or marker not in body:
        return None
    if isinstance(review_id, bool) or not isinstance(review_id, int):
        return None
    return review_id


def repository_names(allowlist: frozenset[str]) -> tuple[str, ...]:
    """GitHub scopes an installation token by repository name on the
    installation's account. Two owners would make a shared name grant
    both, so this refuses that list. An entry without an owner is a
    configuration error, not a crash."""
    owners: set[str] = set()
    names: list[str] = []
    for repo in allowlist:
        if "/" not in repo:
            raise ValueError(f"repository allowlist entry {repo!r} must be owner/name")
        owner, name = repo.split("/", 1)
        if not owner or not name:
            raise ValueError(f"repository allowlist entry {repo!r} must be owner/name")
        owners.add(owner)
        names.append(name)
    if len(owners) > 1:
        raise ValueError("the posting token covers one GitHub account")
    return tuple(sorted(set(names)))


def publisher_from_env(
    env: Mapping[str, str],
    allowlist: frozenset[str],
    state_dir: Path,
    *,
    transport: Transport,
    clock: Clock,
    run_secrets: RunSecrets | None = None,
) -> ReviewPoster:
    """The poster for one installation. The private key and the minted
    token stay in this process and are not given to the review child. The
    scrubber removes both from the comment, and -- when the caller hands
    it the runs' holder (config slice S10) -- the tenant key a run
    resolved from the installation store: the comment's report fields
    come from the child-scrubbed draft, but the poster's redaction is
    the layer that does not have to trust that (r1 review of #776,
    Major 1)."""
    app_id = _env(env, "ATLAS_GITHUB_APP_ID")
    private_key = normalize_pem_key(_env(env, "ATLAS_GITHUB_APP_PRIVATE_KEY"))
    installation = _env(env, "ATLAS_GITHUB_INSTALLATION_ID")
    if (
        not installation.isascii()
        or not installation.isdigit()
        or int(installation) < 1
    ):
        raise ValueError("ATLAS_GITHUB_INSTALLATION_ID must be a positive integer")
    slug = _env(env, "ATLAS_GITHUB_APP_SLUG")
    if not valid_app_slug(slug):
        raise ValueError("ATLAS_GITHUB_APP_SLUG must be an App slug")
    secret = env.get("ATLAS_GITHUB_WEBHOOK_SECRET", "")
    known = [secret, private_key]
    for name in (
        "ATLAS_SPRITES_TOKEN",
        "ATLAS_SPRITES2_TOKEN",
        "ATLAS_OPENROUTER_API_KEY",
    ):
        value = env.get(name, "")
        if value:
            known.append(value)
    tokens = AppInstallationTokens(
        transport,
        clock,
        app_id=app_id,
        private_key=private_key,
        installation_id=int(installation),
        permissions=POST_PERMISSIONS,
        writable=POST_WRITABLE,
        repositories=repository_names(allowlist),
    )
    sources: tuple[Callable[[], Sequence[str]], ...] = (tokens.secrets,)
    if run_secrets is not None:
        sources = (*sources, run_secrets)
    # The diff reads' own mint: the comparison endpoint's Contents read,
    # scoped to the same installation's repositories, read-only. The
    # posting token stays pull_requests only.
    diff_tokens = AppInstallationTokens(
        transport,
        clock,
        app_id=app_id,
        private_key=private_key,
        installation_id=int(installation),
        permissions=DIFF_READ_PERMISSIONS,
        repositories=repository_names(allowlist),
    )
    sources = (*sources, diff_tokens.secrets)
    # The fallback channels' mints (D1262), used only when the App
    # refuses the posting token. An App that grants neither write refuses
    # these too, and the worker then keeps the review in the service log.
    check_tokens = AppInstallationTokens(
        transport,
        clock,
        app_id=app_id,
        private_key=private_key,
        installation_id=int(installation),
        permissions=STATUS_CHECK_PERMISSIONS,
        writable=STATUS_CHECK_WRITABLE,
        repositories=repository_names(allowlist),
    )
    status_tokens = AppInstallationTokens(
        _repeating(transport),
        clock,
        app_id=app_id,
        private_key=private_key,
        installation_id=int(installation),
        permissions=STATUS_WRITE_PERMISSIONS,
        writable=STATUS_WRITE_WRITABLE,
        repositories=repository_names(allowlist),
    )
    sources = (*sources, check_tokens.secrets, status_tokens.secrets)
    redactor = Redactor(known_secrets=tuple(known), sources=sources)
    return ReviewPoster(
        transport,
        tokens,
        PostLedger(state_dir / "posted.json"),
        lambda text: redactor(text).text,
        secrets=lambda: (
            *tokens.secrets(),
            *check_tokens.secrets(),
            *status_tokens.secrets(),
        ),
        bot_login=f"{slug}[bot]",
        diff_tokens=diff_tokens,
        state_dir=state_dir,
        check_tokens=check_tokens,
        status_tokens=status_tokens,
    )


def _env(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ValueError(f"posting a review needs the {name} environment variable")
    return value
