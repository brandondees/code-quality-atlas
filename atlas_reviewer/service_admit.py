# SPDX-License-Identifier: MIT
"""Decide whether one GitHub webhook delivery becomes a review job. Pure.

The body is untrusted. A ``pull_request`` delivery is admitted only when
the HMAC matches, the event is a non-draft ``pull_request`` of
``opened``, ``synchronize`` or ``ready_for_review``, or a retarget -- an
``edited`` delivery whose ``changes`` carries ``base`` -- and the
repository is on the allowlist. An ``issue_comment`` delivery is
admitted only on the one comment trigger below. Anything else is
ignored. The dedupe key is the repository, the PR number and the head
SHA; this module only names that commit.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from atlas_reviewer.domain import InvalidEventError, PrEvent

ACCEPTED_ACTIONS = frozenset({"opened", "synchronize", "ready_for_review"})
# The one ``edited`` delivery admission takes: a base change, the
# retarget of an open PR onto another base branch (#758). A title or
# body edit carries no ``changes.base`` and is ignored, so the widening
# stays one event shape, not the whole ``edited`` family.
RETARGET_ACTION = "edited"
# The native trigger's actions (issue #1052): GitHub's own Request-a-
# reviewer and Assignee controls. A GitHub App cannot be requested as a
# reviewer or assigned to a pull request, so the identities these
# actions name are the operator's decoy logins (``ATLAS_REVIEW_REQUEST_
# LOGINS``) and the repo's configured teams -- and an action naming an
# identity the deployment does not listen on is ignored, not admitted.
REVIEW_REQUESTED_ACTION = "review_requested"
ASSIGNED_ACTION = "assigned"
REQUEST_ACTIONS = frozenset({REVIEW_REQUESTED_ACTION, ASSIGNED_ACTION})
# The events a repo's own ``review_skip_events`` may name: the three
# accepted actions and the retarget's ``edited``, which suppresses the
# retarget-triggered review only. Skipping every one of the four is the
# documented "never reviewed" floor. The native actions are not
# skippable: an explicit request is the request itself, the same
# reasoning that keeps the comment trigger outside the narrowing.

SKIPPABLE_EVENTS = ACCEPTED_ACTIONS | {RETARGET_ACTION}

# The repo-narrowed admission surface (config slice S4 of the
# user-configuration plan): a repo may narrow when the service reviews
# it -- base-branch include/exclude, and which of the skippable events
# to skip -- via lines in the ``REVIEW.md`` on its **default
# branch**, read from the default branch the payload names (one
# read-only lookup recovers it when the payload omits it), never the PR
# head or the PR's own base branch: in a same-repo or stacked PR the
# author controls both of those, and the default branch changes only
# through reviewed merges, so a PR cannot move its own admission. The
# include/exclude match still runs against the delivery's base branch --
# which the author chose -- but the patterns it matches come from the
# default branch. Every key here but one narrows the operator's
# admission envelope (non-draft, the skippable events, the allowlisted
# repos): its checks can only remove a review, and a value that is
# unusable falls back to the default -- no narrowing of that kind --
# with a named note. The one exception is ``review_requesters``
# (issue #1052), which widens the envelope -- it decides who may *ask*
# for a review -- so it fails closed the opposite way: an unusable line
# falls back to the default requester policy whole, never to a partial
# or widened list. "Only removes" is not "safe": an event skip is a
# coverage-reducing opt-out the repo owner chooses, and what it removes
# can land unreviewed (see `RepoAdmission`). The parse and the narrowing
# are local and minimal here so the shared config parser (slice S1) can
# absorb them later.
SIGNATURE_HEADER = "X-Hub-Signature-256"
EVENT_HEADER = "X-GitHub-Event"
DELIVERY_HEADER = "X-GitHub-Delivery"
# A fenced code block's edge, the simple CommonMark subset the
# review-side parse's unsupported scan walks (`repo_config._FENCE_MARKER`,
# the same shape): up to three leading spaces, then at least three
# backticks or tildes. A closing fence is the same character at at
# least the open fence's length and carries no info string; a
# 4-space-indented marker is an indented code block, not a fence. The
# admission parse skips fenced lines so a documented example of a key
# is never live config -- for ``review_requesters`` that is not a
# cosmetic difference: a fenced example would otherwise widen who may
# ask for a paid review.
_FENCE_MARKER = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_SHA256_PREFIX = "sha256="
_DIGEST_CHARS = 64


@dataclass(frozen=True)
class Admitted:
    event: PrEvent
    updated_at: datetime | None = None
    # The native trigger's fields (issue #1052): ``requester`` is the
    # delivery's ``sender.login`` -- who clicked Request or Assign --
    # the identity the requester policy decides on; empty on the
    # event-driven actions, which have no requester. ``cleanup`` is the
    # requested reviewer identity a successful post removes the pending
    # request for -- the decoy login, or ``team:<org>/<slug>`` for a
    # configured team -- empty for an assignment, whose removal needs an
    # ``issues: write`` mint the posting token does not make, and empty
    # on the event-driven actions, which carry no pending request.
    requester: str = ""
    cleanup: str = ""


@dataclass(frozen=True)
class Ignored:
    """A delivery that will not be reviewed. ``reason`` is a fixed label,
    never text from the payload."""

    reason: str


def signature_well_formed(header: str | None) -> bool:
    """True when ``header`` has the shape GitHub signs with: ``sha256=``
    and an ASCII digest of the right length. It needs no body, and it
    says nothing about whether the digest is the right one."""
    if header is None or not header.startswith(_SHA256_PREFIX):
        return False
    presented = header[len(_SHA256_PREFIX) :]
    return len(presented) == _DIGEST_CHARS and presented.isascii()


def signature_matches(body: bytes, header: str | None, secret: str) -> bool:
    """True when ``header`` is the lowercase hex HMAC-SHA256 of ``body``.

    GitHub sends ``sha256=<hex>`` in ``X-Hub-Signature-256``. A missing
    header, a non-sha256 scheme, or a wrong digest is False. The compare
    is constant-time for a digest of the right length in ASCII; a digest
    of any other length, or one with a non-ASCII character (which
    ``hmac.compare_digest`` raises on), is rejected before that compare.
    """
    if not secret or header is None or not signature_well_formed(header):
        return False
    presented = header[len(_SHA256_PREFIX) :]
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(presented, digest)


def parse_delivery(body: bytes) -> Any | None:
    """The JSON value, or None when the body is not a JSON object."""
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def admit(
    payload: Mapping[str, Any],
    allowlist: frozenset[str],
    *,
    request_logins: frozenset[str] = frozenset(),
    request_teams: tuple[tuple[str, str], ...] = (),
    blocked_logins: frozenset[str],
) -> Admitted | Ignored:
    """Admit one already-authenticated ``pull_request`` payload.

    A retarget -- an ``edited`` delivery whose ``changes`` carries
    ``base`` -- is admitted alongside the three accepted actions, so a
    PR moved onto another base branch re-runs admission against that
    base instead of waiting for its next push (#758). Every other edit
    stays outside the envelope, and the retarget runs the same checks
    as any delivery: open, non-draft, same-repo, allowlisted.

    The native trigger's two actions (issue #1052) are admitted on the
    same envelope when the identity they name is one the deployment
    listens on: a ``review_requested`` whose ``requested_reviewer.login``
    is one of ``request_logins`` -- lowercased by the env parse, GitHub
    logins being case-insensitive -- or whose ``requested_team.slug``
    matches one of ``request_teams`` under the repository's own org
    (payload-only, no membership lookup), or an ``assigned`` whose
    ``assignee.login`` is one of ``request_logins``. A payload may name
    both a reviewer and a team; either configured identity admits.
    Anything else is ``ignored:reviewer``. The delivery's ``sender`` --
    who clicked the control -- is carried out as the ``requester`` for
    the handler's requester policy, behind the self-loop guard
    ``blocked_logins`` -- the App's own bot login and the configured
    decoys, which the caller derives; the guard is not opt-in -- and
    the requested identity rides out as ``cleanup`` for the
    pending-request removal after a successful post (an assignment
    carries none)."""
    action = payload.get("action")
    native = action in REQUEST_ACTIONS
    if action == RETARGET_ACTION:
        if not base_changed(payload):
            return Ignored("action")
    elif action not in ACCEPTED_ACTIONS and not native:
        return Ignored("action")
    pull = payload.get("pull_request")
    repository = payload.get("repository")
    if not isinstance(pull, dict) or not isinstance(repository, dict):
        return Ignored("shape")
    if (action == RETARGET_ACTION or native) and pull.get("state") != "open":
        # GitHub sends a base change only for an open PR's retarget, so
        # this is defense-in-depth, not a documented shape: an anomalous
        # closed-PR delivery costs no review and posts no comment. The
        # native actions' state is re-read authoritatively by the
        # handler afterwards; the payload's own state is the cheap
        # first gate, and a payload that names a closed PR queues
        # nothing.
        return Ignored("state")
    if pull.get("draft") is not False:
        return Ignored("draft")
    repo = repository.get("full_name")
    base = pull.get("base")
    base_repo = base.get("repo") if isinstance(base, dict) else None
    base_name = base_repo.get("full_name") if isinstance(base_repo, dict) else None
    if not isinstance(repo, str) or repo != base_name:
        return Ignored("repository")
    if repo not in allowlist:
        return Ignored("allowlist")
    head = pull.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    number = pull.get("number")
    if (
        isinstance(number, bool)
        or not isinstance(number, int)
        or not isinstance(sha, str)
    ):
        return Ignored("event")
    try:
        event = PrEvent(repo=repo, pr_number=number, head_sha=sha)
    except InvalidEventError:
        return Ignored("event")
    if not native:
        return Admitted(event, _updated_at(pull.get("updated_at")))
    requester = _login_of(payload.get("sender"))
    if requester is None:
        return Ignored("shape")
    if requester.lower() in blocked_logins:
        return Ignored(SELF_REASON)
    owner = repository.get("owner")
    owner_login = owner.get("login") if isinstance(owner, dict) else ""
    cleanup = _requested_identity(
        payload,
        action,
        request_logins,
        request_teams,
        owner_login if isinstance(owner_login, str) else "",
    )
    if cleanup is None:
        return Ignored("reviewer")
    return Admitted(event, _updated_at(pull.get("updated_at")), requester, cleanup)


def _requested_identity(
    payload: Mapping[str, Any],
    action: object,
    request_logins: frozenset[str],
    request_teams: tuple[tuple[str, str], ...],
    repo_owner: str,
) -> str | None:
    """The identity the delivery names, as the pending-request cleanup
    will want it, or None when the delivery names no identity the
    deployment listens on. A login is the login itself, compared
    without case against the lowercased configured logins. A team is
    ``team:<org>/<slug>`` for the configured entry whose slug and org
    both match the payload's team -- the repository's own owner is the
    only org a team request can come from, so a same-slug team under
    another org matches nothing, and a payload that names no owner
    cannot prove the org and matches nothing either. A payload may name
    both a reviewer and a team, so an unconfigured reviewer does not
    end the check before the team's look. An assignment never carries a
    cleanup: removing one needs an ``issues: write`` mint the posting
    token does not make, and an assignment is not a pending state."""
    if action == REVIEW_REQUESTED_ACTION:
        reviewer = _login_of(payload.get("requested_reviewer"))
        if reviewer is not None and reviewer.lower() in request_logins:
            return reviewer
        team = payload.get("requested_team")
        slug = team.get("slug") if isinstance(team, dict) else None
        if not isinstance(slug, str) or not slug:
            return None
        org = repo_owner.lower()
        if not org:
            return None
        lowered = slug.lower()
        match = next(
            (
                entry
                for entry in request_teams
                if entry[1] == lowered and entry[0] == org
            ),
            None,
        )
        return None if match is None else f"team:{match[0]}/{match[1]}"
    assignee = _login_of(payload.get("assignee"))
    if assignee is not None and assignee.lower() in request_logins:
        return ""
    return None


def _updated_at(raw: object) -> datetime | None:
    """The pull request's ``updated_at``. A missing or naive value is
    unknown, and an unknown time does not cancel a head already accepted."""
    if not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


# The comment trigger (D105, identity moved to the requester policy by
# issue #1052): a review the service runs on request, not on an event.
# One comment shape is admitted -- a ``created`` comment on an open,
# non-draft pull request in an allowlisted repository, from a requester
# the handler's policy admits, whose trimmed body is exactly
# ``/atlas review`` (or that command followed only by the Claude Code
# footer, issue #1241) -- and the pull request's current head SHA is
# what gets reviewed. Admission here is structural only: the requester's
# identity is carried out for the policy check, which needs reads this
# pure module cannot make. Every other ``issue_comment`` delivery is
# ignored. Labels stay out of the trigger on purpose -- the PR author
# controls them, the same author-controlled input the narrowing above
# refuses to key on.
COMMENT_EVENT = "issue_comment"
COMMENT_ACTION = "created"
REVIEW_COMMAND = "/atlas review"
# The one trailer the command may carry (issue #1241): Claude Code
# appends this footer to every GitHub comment it posts, and its
# sessions post under the owner's login, so a session's `/atlas review`
# arrives as the command, a `---` rule and this line. The footer is
# matched line for line, never as a prefix or a pattern: any other text
# after the command still leaves the comment ignored, so a comment that
# quotes or discusses the command cannot start a paid review.
CLAUDE_CODE_FOOTER = ("---", "_Generated by [Claude Code](https://claude.ai/code)_")
# The fixed reason a delivery whose requester is the service's own bot
# -- the App's ``{slug}[bot]`` login or a configured decoy -- is
# dropped: the loop the service must not walk through itself, kept even
# when the repo's policy names that login.
SELF_REASON = "self"


@dataclass(frozen=True)
class CommentTrigger:
    """A comment that passed admission, without the head SHA: an
    ``issue_comment`` payload carries the issue, never the pull request's
    head, so the caller resolves the current head with one read and
    builds the ``PrEvent`` from it. ``requester`` is the comment's
    ``user.login``, the identity the requester policy decides on.
    ``updated_at`` is the comment's own ``created_at``, the time the
    request was made. ``comment_id`` is the comment's own id, 0 when the
    payload carries none: it names the request when the head it asks
    about was already reviewed (#1112)."""

    repo: str
    pr_number: int
    requester: str = ""
    updated_at: datetime | None = None
    comment_id: int = 0


def admit_comment(
    payload: Mapping[str, Any],
    allowlist: frozenset[str],
    blocked_logins: frozenset[str] = frozenset(),
) -> CommentTrigger | Ignored:
    """Admit one already-authenticated ``issue_comment`` payload on the
    comment trigger, or the ``Ignored`` with its fixed reason.

    The trigger identity is not decided here: the requester's login is
    carried out on the trigger and the handler's requester policy -- the
    per-repo ``review_requesters`` line (#1052), defaulting to the
    repository's owner or the operator's command login -- admits or
    denies it. What stays structural is the self-loop guard: a comment
    whose ``user.login`` is one of ``blocked_logins`` -- the App's own
    bot login, a configured decoy -- is dropped before any policy check,
    even when the policy names that login; the bot must never be the
    door it answers.

    The checks run in a fixed order and the first hit wins: action,
    shape, PR-ness, state, draft, allowlist, requester, guard, command,
    number. The issue's ``state`` must be ``open`` exactly; a missing
    state is not open. A ``draft`` flag the payload does not carry is
    not a draft here -- the caller's head read names the current head,
    not the draft state, and an ``issue_comment`` payload for a pull
    request carries the flag."""
    if payload.get("action") != COMMENT_ACTION:
        return Ignored("action")
    issue = payload.get("issue")
    comment = payload.get("comment")
    repository = payload.get("repository")
    if (
        not isinstance(issue, dict)
        or not isinstance(comment, dict)
        or not isinstance(repository, dict)
    ):
        return Ignored("shape")
    if not isinstance(issue.get("pull_request"), dict):
        return Ignored("not-a-pr")
    if issue.get("state") != "open":
        return Ignored("state")
    if issue.get("draft") is True:
        return Ignored("draft")
    repo = repository.get("full_name")
    if not isinstance(repo, str) or repo not in allowlist:
        return Ignored("allowlist")
    requester = _login_of(comment.get("user"))
    if requester is None:
        return Ignored("commenter")
    if requester.lower() in blocked_logins:
        return Ignored(SELF_REASON)
    if not is_review_command(comment.get("body")):
        return Ignored("command")
    number = issue.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        return Ignored("event")
    comment_id = comment.get("id")
    if isinstance(comment_id, bool) or not isinstance(comment_id, int):
        comment_id = 0
    return CommentTrigger(
        repo,
        number,
        requester,
        _updated_at(comment.get("created_at")),
        max(comment_id, 0),
    )


def is_review_command(body: object) -> bool:
    """Whether a comment body asks for a review: trimmed, it is exactly
    ``/atlas review``, or that command on its own first line followed
    only by the Claude Code footer (issue #1241) -- blank lines between
    allowed, each line compared trimmed. Anything else is not the
    command."""
    if not isinstance(body, str):
        return False
    lines = [line.strip() for line in body.strip().splitlines()]
    if not lines or lines[0] != REVIEW_COMMAND:
        return False
    rest = tuple(line for line in lines[1:] if line)
    return rest in ((), CLAUDE_CODE_FOOTER)


def _login_of(user: object) -> str | None:
    """The login a ``user`` (or ``sender``) object carries, stripped, or
    None when the shape does not name one: no login is no requester, and
    the policy denies an unidentified requester."""
    login = user.get("login") if isinstance(user, Mapping) else None
    if not isinstance(login, str):
        return None
    stripped = login.strip()
    return stripped or None


def valid_app_slug(slug: str) -> bool:
    """Whether the name is a GitHub App slug the grammar carries: ASCII
    letters, digits and hyphens. The builders that consume the slug --
    the service's own config, the poster and the status publisher --
    share this one check, so they cannot drift into accepting different
    names, and the bot login the self-loop guard derives from it is
    always a name the same rule produced."""
    return slug.isascii() and slug.replace("-", "").isalnum()


REVIEW_MD = "REVIEW.md"
# The read bound the file is fetched under, the same 64 KiB
# ``review_wide.py`` reads its merge-base copy under. Named locally so
# this slice stands alone; slice S1 absorbs both.
MAX_ADMISSION_BYTES = 64 * 1024

# The default-branch ``REVIEW.md`` lines a repo narrows admission with. Each
# value is a comma-separated list, one line per key, running to a ``#``
# comment or the end of the line -- the same value grammar the file's
# review-side settings use.
#
# Deliberately absent: any rule keyed on the pull request's labels or
# its head branch. The PR author controls both, so a skip rule matching
# them would let an author opt their own PR out of review -- the shape
# D81's answer on PR-level overrides rules out. Those filters are
# deferred with that question; only inputs the author cannot control
# narrow here.
_ADMISSION_KEYS = (
    "review_base_include",
    "review_base_exclude",
    "review_skip_events",
    "review_requesters",
    "review_request_actions",
    "review_request_teams",
)
_KEY_LINES = {
    key: re.compile(rf"^{key}:(?:[ \t]*([^#]*?))?[ \t]*(?:#.*)?$")
    for key in _ADMISSION_KEYS
}

# This schema's own bounds, not GitHub's: a branch or login entry is at
# most 64 characters, and a line carries at most 32 entries. Team
# entries carry GitHub's own limits instead (see
# ``_MAX_TEAM_ENTRY_CHARS``). One key can be named unusable at most
# once, so the notes never grow with the file, and need no cap of
# their own.
_MAX_ENTRY_CHARS = 64
_MAX_ENTRIES = 32
# A team entry carries GitHub's own limits, not this schema's: an org
# login of at most 39 characters and a team slug of at most 255, both
# bounded by the entry's own grammar (`_LOGIN_PATTERN` and the slug
# bound in `_TEAM_SLUG_PATTERN`). The outer cap below is the defense
# in depth over the pair; the 64-character entry cap alone would reject
# valid team specs -- and, the line falling together, make a whole
# usable line unusable over one valid entry.
_MAX_TEAM_ENTRY_CHARS = 39 + 1 + 255
# A base-branch entry is a branch name, optionally with one trailing
# ``*`` that matches any branch with the prefix before it. Anything else
# a glob could do stays out of the grammar.
_BRANCH_PATTERN = re.compile(r"[A-Za-z0-9._/-]+\*?")

# The fixed skip reasons. Never text from the payload or the config.
SKIP_EVENT_REASON = "repo-skip-event"
BASE_BRANCH_REASON = "repo-base-branch"

# The default-branch ``REVIEW.md`` reader behind the narrowing: given
# the reviewed repo and the default branch to read (empty when the
# payload did not name one, in which case the reader recovers it with
# one read-only lookup), the file's bytes, or None when there is no
# file there. Any other failure raises; the caller treats a raise as a
# gap and stands on the operator's envelope.
AdmissionReader = Callable[[str, str], bytes | None]


@dataclass(frozen=True)
class RepoAdmission:
    """A repo's own narrowing of when it is reviewed, parsed from the
    ``REVIEW.md`` on its default branch.

    ``base_include`` is the base branches review is for, ``base_exclude``
    the ones it is not -- exclude wins; ``skip_events`` the skippable
    events -- the three accepted actions and the retarget's ``edited``
    -- the repo does not want a review on. ``skip_events`` is a
    coverage-reducing opt-out, not a safety feature: the coverage the
    skipped event alone would have provided is lost and can land
    unreviewed. Skipping ``synchronize`` means the reviews that do run
    see the state at ``opened`` -- or, for a PR opened as a draft, at
    ``ready_for_review`` -- and every push after that, up to and
    including what merges, lands unreviewed; skipping
    ``ready_for_review`` defers a draft-opened PR's first review to its
    first push after becoming ready, which covers the whole diff, so
    only a PR that becomes ready and merges with no further push is
    never reviewed; skipping ``opened`` defers a non-draft PR's first
    review to its first push (that review covers the whole diff, not
    just the delta), and a draft-opened PR's first review lands at the
    ready transition; skipping ``edited`` means a retarget never
    re-enters admission -- a PR moved onto an included base is not
    reviewed for the retarget and waits for its next push, which arrives
    as ``synchronize``, so a PR that retargets and merges with no
    further push is never reviewed on its new base; skipping all four
    means the repository is never
    reviewed. The draft state and the
    head branch are never narrowable here: the PR author controls both,
    and a rule on either would let an author opt their own PR out of
    review. ``requesters`` is the ``review_requesters`` entries -- the
    requester policy's raw entries, which widen rather than narrow and
    so are never read by ``narrow``; the handler turns them into a
    policy and falls back to the default when the line is unusable.
    ``notes`` names the unusable lines, non-empty only when some
    line was seen and ignored, so "line present but unusable" can be
    told apart from "no line". ``unread`` says the file could not be read
    this time and may be on a later try: the defaults stand, and a request
    they refuse is not yet refused for good (#1383)."""

    base_include: tuple[str, ...] = ()
    base_exclude: tuple[str, ...] = ()
    skip_events: frozenset[str] = frozenset()
    requesters: tuple[str, ...] = ()
    request_actions: frozenset[str] = frozenset()
    request_teams: tuple[tuple[str, str], ...] = ()
    notes: tuple[str, ...] = ()
    unread: bool = False


NO_NARROWING = RepoAdmission()


def parse_repo_admission(text: str | None) -> RepoAdmission:
    """The admission lines of one ``REVIEW.md`` text.

    No lines, or no text at all, read as ``NO_NARROWING``, exactly as no
    file. A line that is present but not usable -- no value, an entry
    outside its key's grammar, more entries than the cap, or a key that
    appears twice -- falls back to that key's default, which narrows
    nothing, and is named in ``notes``. Every key's default but
    ``review_requesters`` can only narrow less than what was written, so
    fail-open there cannot widen the operator's envelope;
    ``review_requesters`` widens, so its unusable line falls back to the
    default requester policy whole -- the fail-closed direction a
    widening has. A leading byte-order mark is not prose: it is
    stripped before the first line is read, so a BOM'd first key line
    still parses or is still named, not silently swallowed. A fenced
    code block is a repo documenting a key, not configuring one: lines
    inside a fence are skipped, the way the review-side parse skips
    them, so a fenced ``review_requesters:`` example cannot widen who
    may ask for a paid review. A key that is set only inside a closed
    fence is named in ``notes`` (issue #1436): its owner may have meant
    it. A fence still open at the end of the
    text has skipped every line after its opener; ``notes`` names that
    (issue #1082), whether or not a skipped line carried a key."""
    if text is None:
        return NO_NARROWING
    values: dict[str, tuple[str, ...]] = {}
    unusable: set[str] = set()
    notes: list[str] = []
    fenced: list[str] = []
    seen: set[str] = set()
    fence: str | None = None
    for line in text.removeprefix("\ufeff").splitlines():
        marker = _FENCE_MARKER.match(line)
        if fence is not None:
            if (
                marker is not None
                and marker.group(1)[0] == fence[0]
                and len(marker.group(1)) >= len(fence)
                and not line[marker.end() :].strip()
            ):
                fence = None
            elif (inside := _matching_key(line)) is not None:
                fenced.append(inside[0])
            continue
        if marker is not None:
            fence = marker.group(1)
            continue
        found = _matching_key(line)
        if found is None:
            continue
        key, raw = found
        seen.add(key)
        if key in values or key in unusable:
            if key not in unusable:
                unusable.add(key)
                del values[key]
                notes.append(_unusable_note(key))
            continue
        entries = _entries(key, raw)
        if entries is None:
            unusable.add(key)
            notes.append(_unusable_note(key))
            continue
        values[key] = entries
    if fence is not None:
        # This note already says why no line in the fence applied.
        notes.append(_UNCLOSED_FENCE_NOTE)
    else:
        notes.extend(
            _fenced_note(key) for key in dict.fromkeys(fenced) if key not in seen
        )
    return RepoAdmission(
        base_include=values.get("review_base_include", ()),
        base_exclude=values.get("review_base_exclude", ()),
        skip_events=frozenset(values.get("review_skip_events", ())),
        requesters=values.get("review_requesters", ()),
        request_actions=frozenset(values.get("review_request_actions", ())),
        request_teams=_team_entries(values.get("review_request_teams", ())),
        notes=tuple(notes),
    )


def _team_entries(
    entries: tuple[str, ...],
) -> tuple[tuple[str, str], ...]:
    """The configured team entries as ``(org, slug)`` pairs, lowercased
    for the case-insensitive comparisons. The parse has already
    validated the ``<org>/<slug>`` grammar."""
    return tuple(
        (spec.partition("/")[0].lower(), spec.partition("/")[2].lower())
        for spec in entries
    )


def _matching_key(line: str) -> tuple[str, str | None] | None:
    """The admission key the line sets and its raw value, or None for a
    line that sets none. Other lines -- prose, the file's review-side
    settings, an unknown key -- are not admission's to name; the shared
    config parser names those."""
    for key, line_re in _KEY_LINES.items():
        match = line_re.match(line)
        if match is not None:
            return key, match.group(1)
    return None


_UNCLOSED_FENCE_NOTE = (
    f"the reviewed repo's default-branch {REVIEW_MD} opens a code fence that "
    "never closes; every line after it is read as fenced, and no admission "
    "line there applies"
)


def _fenced_note(key: str) -> str:
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries a {key}: line "
        "only inside a code fence, so it is not applied; move the line out of "
        "the fence to turn it on"
    )


def _unusable_note(key: str) -> str:
    if key == "review_requesters":
        # The requester policy's default is not "no requester policy":
        # the line's fallback is the default requester policy -- the
        # repository's owner, or the operator's command login -- so the
        # note names that, neutrally, rather than the generated
        # "no requesters" the other keys' template would produce.
        return (
            f"the reviewed repo's default-branch {REVIEW_MD} carries a {key}: line "
            "that is present but not usable; it is ignored and the default "
            "requester policy stands"
        )
    return (
        f"the reviewed repo's default-branch {REVIEW_MD} carries a {key}: line "
        "that is present but not usable; it is ignored and the default "
        f"(no {key.removeprefix('review_').replace('_', ' ')}) stands"
    )


def _entries(key: str, raw: str | None) -> tuple[str, ...] | None:
    """The comma-separated entries of one line's value, or None when the
    line is present but not usable: no value, more entries than the cap,
    or an entry outside its key's grammar."""
    if raw is None or not raw.strip():
        return None
    entries = tuple(entry.strip() for entry in raw.split(","))
    if key in ("review_skip_events", "review_request_actions", "review_requesters"):
        # Words from a fixed set, read without regard to case (#1447). A
        # requester entry's login, org or slug is compared that way too. ASCII
        # only: `lower()` turns the Kelvin sign into a plain `k`, which would
        # let in a login that the line does not name.
        if not raw.isascii():
            return None
        entries = tuple(entry.lower() for entry in entries)
    if not all(entries) or len(entries) > _MAX_ENTRIES:
        return None
    if not all(_entry_ok(key, entry) for entry in entries):
        return None
    return entries


def _entry_ok(key: str, entry: str) -> bool:
    if not entry or not entry.isprintable():
        return False
    limit = (
        _MAX_TEAM_ENTRY_CHARS
        if entry.startswith(REQUESTER_TEAM_PREFIX)
        else _MAX_ENTRY_CHARS
    )
    if len(entry) > limit:
        return False
    if key == "review_skip_events":
        return entry in SKIPPABLE_EVENTS
    if key == "review_requesters":
        return _requester_entry_ok(entry)
    if key == "review_request_actions":
        return entry in REQUEST_ACTIONS
    if key == "review_request_teams":
        return _TEAM_PATTERN.fullmatch(entry) is not None
    return _BRANCH_PATTERN.fullmatch(entry) is not None


def narrow(payload: Mapping[str, Any], admission: RepoAdmission) -> Ignored | None:
    """One delivery ``admit`` already accepted, narrowed by the repo's
    own admission. Returns the ``Ignored`` with its fixed reason, or
    None when the delivery stays admitted.

    The checks run in a fixed order -- skip event, base branch -- and
    the first hit wins. Every check can only remove a review. The
    patterns come from the default branch, which changes only through
    reviewed merges; what they match is the delivery's base branch,
    which the author chose but cannot rewrite -- the config source, not
    the match target, is what keeps the author from opting out. On a
    retarget (#758) that base branch is the one the PR now targets, so
    the delivery is narrowed against the branch it moved to, and a skip
    acts on the delivery only: a review already running for the head
    keeps the envelope it was admitted under. A base
    ref the shape does not carry matches nothing. Removing a review is
    the point and the risk: a skipped event's coverage is gone with it,
    and the skipped changes can land unreviewed."""
    action = payload.get("action")
    if isinstance(action, str) and action in admission.skip_events:
        return Ignored(SKIP_EVENT_REASON)
    return narrow_base(payload, admission)


def narrow_base(payload: Mapping[str, Any], admission: RepoAdmission) -> Ignored | None:
    """The base-branch narrowing only, without the event skips: the
    narrowing an explicit request (#1052) is still held against -- the
    repo may say which branches it reviews -- while the event skips do
    not apply to it, because an explicit request is the request itself,
    the same reasoning that keeps the comment trigger outside the
    narrowing. Returns the ``Ignored`` with its fixed reason, or None
    when the delivery stays admitted."""
    ref = base_ref(payload)
    if admission.base_include and not _matches(ref, admission.base_include):
        return Ignored(BASE_BRANCH_REASON)
    if _matches(ref, admission.base_exclude):
        return Ignored(BASE_BRANCH_REASON)
    return None


def base_ref(payload: Mapping[str, Any]) -> str:
    """The pull request's base branch name from the payload, the empty
    string when the shape does not carry one. The match target for the
    include/exclude patterns, never the config's source ref."""
    pull = payload.get("pull_request")
    base = pull.get("base") if isinstance(pull, dict) else None
    ref = base.get("ref") if isinstance(base, dict) else None
    return ref if isinstance(ref, str) else ""


def base_changed(payload: Mapping[str, Any]) -> bool:
    """True when the payload is an ``edited`` delivery that carries a
    non-empty ``changes.base`` object -- the PR was retargeted onto
    another base branch. GitHub's own payload always carries ``ref.from``
    under it, so a ``changes.base`` that is not a non-empty object is
    not a documented retarget shape and fails closed. On such a payload
    ``pull_request.base`` already names the new base,
    so the narrowing that follows matches the branch the PR now
    targets; ``changes.base.from`` is the branch it left and is never
    read."""
    changes = payload.get("changes")
    base = changes.get("base") if isinstance(changes, dict) else None
    return isinstance(base, dict) and bool(base)


def default_branch(payload: Mapping[str, Any]) -> str:
    """The repository's default branch name from the payload, the empty
    string when the shape does not carry one -- the caller recovers an
    empty one with a read-only lookup, because the config is read from
    this branch, never from one the PR author controls."""
    repository = payload.get("repository")
    branch = repository.get("default_branch") if isinstance(repository, dict) else None
    return branch if isinstance(branch, str) and branch else ""


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    return any(_pattern_matches(pattern, name) for pattern in patterns)


def _pattern_matches(pattern: str, name: str) -> bool:
    if pattern.endswith("*"):
        return name.startswith(pattern[:-1])
    return name == pattern


# The requester policy (issue #1052): who may ask the service for a
# review. One more admission key in the default-branch ``REVIEW.md``,
# ``review_requesters``, whose entries are the grammar below. It is a
# *widening* of the operator's envelope -- today only the repository's
# owner can trigger a review -- so it is bounded twice: only someone who
# can merge to the default branch can widen it, and the operator's spend
# bounds still apply before any read. Because it widens, it fails closed
# the opposite way the narrowing keys above do: an unusable line falls
# back to the *default policy*, never to a partial list -- keeping
# ``owner`` while dropping an unknown entry would be exactly the
# widening a typo must not produce.
#
# The default keeps today's behavior: the repository's owner. When the
# operator set ``ATLAS_REVIEW_COMMAND_LOGIN``, the default is that one
# login instead, as the comment trigger already works. A repo's key,
# when present and usable, replaces the default. The env var stays the
# operator default for now; a later cleanup can retire it once repos
# carry the key.
#
# Deliberately absent: a ``read``, ``triage`` or "anyone" level. Every
# request costs money, so ``permission:write`` is the floor, and the
# operator's allowlist and the per-tenant spend bounds still gate before
# any read.
REQUESTER_OWNER_ENTRY = "owner"
REQUESTER_PERMISSION_PREFIX = "permission:"
REQUESTER_USER_PREFIX = "user:"
REQUESTER_TEAM_PREFIX = "team:"
REQUESTER_PERMISSION_LEVELS = ("write", "maintain", "admin")
# A GitHub login: alphanumerics and single inner hyphens, at most 39
# characters. A team spec is ``<org>/<slug>``, the org a login-shaped
# name and the slug letters, digits, hyphens and underscores -- the
# slug bounded to GitHub's 255, so a valid spec never trips the entry
# cap and an over-long one is unusable on its grammar.
_LOGIN_PATTERN = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}")
_ORG_PATTERN = r"[A-Za-z0-9](?:-?[A-Za-z0-9]){0,38}"
_TEAM_SLUG_PATTERN = r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,253}[A-Za-z0-9])?"
_TEAM_PATTERN = re.compile(rf"{_ORG_PATTERN}/{_TEAM_SLUG_PATTERN}")
# The effective repo roles, lowest first. A permission entry is a floor:
# the requester's effective role must be at least the entry's level.
_ROLE_RANK = {
    "none": 0,
    "read": 1,
    "triage": 2,
    "write": 3,
    "maintain": 4,
    "admin": 5,
}


@dataclass(frozen=True)
class RequesterPolicy:
    """One repo's requester policy, parsed from its default-branch
    ``REVIEW.md``. ``users`` holds the ``user:`` logins lowercased;
    ``permissions`` the ``permission:`` floors as written; ``teams`` the
    ``team:`` specs as ``(org, slug)`` pairs, lowercased. The owner and
    org comparisons are case-insensitive because GitHub logins are."""

    owner: bool = False
    users: frozenset[str] = frozenset()
    permissions: tuple[str, ...] = ()
    teams: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class RequesterFacts:
    """What the payload and the API lookups establish about one
    requester. Everything unknown -- a lookup that failed, timed out or
    was refused, a permission never read -- reads as its no-match value,
    so the pure decision cannot widen on missing evidence.

    ``repo_owner_is_user`` is False for an org-owned repo and for a
    payload that does not name the owner's type, so the ``owner`` entry
    can only match on a user-owned repo from the payload alone. The
    org-owner and team-membership lookups need the Organization
    **Members: read** permission the App does not hold yet, so
    ``org_owner`` and ``teams`` stay at their empty defaults until that
    permission exists (issue #1052, slice 5) -- which is today's
    behavior on an org repo, not a widening."""

    repo_owner_login: str = ""
    repo_owner_is_user: bool = False
    permission: str | None = None
    teams: tuple[tuple[str, str], ...] = ()
    org_owner: bool = False


def _requester_entry_ok(entry: str) -> bool:
    if entry == REQUESTER_OWNER_ENTRY:
        return True
    for prefix, pattern in (
        (REQUESTER_PERMISSION_PREFIX, None),
        (REQUESTER_USER_PREFIX, _LOGIN_PATTERN),
        (REQUESTER_TEAM_PREFIX, _TEAM_PATTERN),
    ):
        if entry.startswith(prefix):
            rest = entry.removeprefix(prefix)
            if pattern is None:
                return rest.lower() in REQUESTER_PERMISSION_LEVELS
            return pattern.fullmatch(rest) is not None
    return False


def parse_requester_policy(entries: tuple[str, ...]) -> RequesterPolicy | None:
    """The policy one line's entries name, or None when any entry is
    outside the grammar. The whole line falls together: one unknown
    entry makes every entry of it unusable, so a malformed line can
    never leave a widened fragment behind."""
    owner = False
    users: set[str] = set()
    permissions: list[str] = []
    teams: list[tuple[str, str]] = []
    for entry in entries:
        if not _requester_entry_ok(entry):
            return None
        if entry == REQUESTER_OWNER_ENTRY:
            owner = True
        elif entry.startswith(REQUESTER_PERMISSION_PREFIX):
            permissions.append(entry.removeprefix(REQUESTER_PERMISSION_PREFIX).lower())
        elif entry.startswith(REQUESTER_USER_PREFIX):
            users.add(entry.removeprefix(REQUESTER_USER_PREFIX).lower())
        else:
            org, _, slug = entry.removeprefix(REQUESTER_TEAM_PREFIX).partition("/")
            teams.append((org.lower(), slug.lower()))
    return RequesterPolicy(
        owner=owner,
        users=frozenset(users),
        permissions=tuple(permissions),
        teams=tuple(teams),
    )


def default_requester_policy(command_login: str) -> RequesterPolicy:
    """The policy when the repo's key is absent or unusable: the
    repository's owner, or the operator's one command login when the
    deployment named one -- today's comment trigger, unchanged. The
    login is stripped and lowercased like every comparison against it,
    so a padded or mixed-case setting behaves as its own login."""
    if command_login:
        return RequesterPolicy(users=frozenset({command_login.strip().lower()}))
    return RequesterPolicy(owner=True)


def requester_policy(admission: RepoAdmission, command_login: str) -> RequesterPolicy:
    """The repo's policy as the handler sees it: the default-branch
    ``review_requesters`` line when it is present and usable, the
    default otherwise. An unusable line and an absent line land in the
    same place on purpose -- the default -- so a typo cannot leave a
    widened fragment standing."""
    if admission.requesters:
        parsed = parse_requester_policy(admission.requesters)
        if parsed is not None:
            return parsed
    return default_requester_policy(command_login)


def requester_allowed(
    policy: RequesterPolicy, login: str, facts: RequesterFacts
) -> bool:
    """The pure allow-or-deny decision: does ``login`` pass ``policy``?

    Any one matching entry allows. The comparisons are case-insensitive;
    a permission entry is a floor over the requester's effective role,
    and a permission that was never read -- or one the role table does
    not name -- matches nothing. A ``team:`` entry matches only the team
    memberships ``facts`` carries, which no lookup fills yet, so it
    matches no one until slice 5."""
    name = login.lower()
    if not name:
        return False
    if name in policy.users:
        return True
    if policy.owner and _owner_match(name, facts):
        return True
    if _permission_match(policy.permissions, facts.permission):
        return True
    return any(team in facts.teams for team in policy.teams)


def _owner_match(name: str, facts: RequesterFacts) -> bool:
    """The ``owner`` entry: the account that owns a user-owned repo, or
    an org owner. The org side needs the Members: read lookup, so on an
    org repo ``facts.org_owner`` is the only word; absent it, no one
    matches -- today's behavior."""
    if facts.repo_owner_is_user and facts.repo_owner_login.lower() == name:
        return True
    return facts.org_owner


def _permission_match(floors: tuple[str, ...], permission: str | None) -> bool:
    rank = role_rank(permission)
    if not floors or rank is None:
        return False
    return any(rank >= _ROLE_RANK[level] for level in floors)


def role_rank(permission: str | None) -> int | None:
    """A role's rank in the floor table, or None when the name is not a
    role the table ranks: an unknown name is no evidence, and the
    decision denies on it."""
    if not isinstance(permission, str):
        return None
    return _ROLE_RANK.get(permission.strip().lower())


def ranked_role(*candidates: object) -> str | None:
    """The first candidate the floor table ranks -- the collaborator
    reply's ``role_name`` preferred over its base ``permission`` -- or
    None when none is a role the table ranks: an unknown name is no
    evidence, and the caller treats it as the gap."""
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        if role_rank(candidate) is not None:
            return candidate
    return None


def valid_login(login: str) -> bool:
    """Whether the name is a login-shaped GitHub account name, the
    grammar the configured reviewer identities must carry: a boot-time
    setting that names something else stops the service, it does not
    silently listen on an identity no payload can carry."""
    return _LOGIN_PATTERN.fullmatch(login) is not None
