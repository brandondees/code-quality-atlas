# SPDX-License-Identifier: MIT
"""The review comments already on a pull request, read for the inline
comments' own hygiene (issue #889, D99): what the service's own bot has
already said on the lines, and what GitHub marks outdated. Pure.

Two reads feed it, each parsed at the boundary here: the REST list of
the pull request's review comments (the shapes the REST reference
documents for "List review comments on a pull request") and the GraphQL
`reviewThreads` page (the schema's `PullRequestReviewThread`: `id`,
`isOutdated`, `isResolved`, `path`, `line`, `startLine`, and the
thread's `comments` with each author's `login` and `__typename`). The
dedupe is the first read's job: a new inline comment is skipped when a
prior comment by the service's own bot login already covers an
overlapping line range on the same path and side and carries the same
claim -- the finding the earlier comment was posted for, named by the
hidden key every inline comment ends with. The finding is
not lost -- it stays in the summary body, marked as already raised --
and nothing but the bot's own comments ever suppresses: a person's
comment and another bot's never do, so a conversation cannot be
silenced by anything we did not write, and a regression on the same
lines is a new defect, not a repeat.

The stale-thread report is the second read's job, and it is
report-only: the bot's own threads GitHub marks outdated, that no human
has replied to, and that no finding of this review still covers, are
reported -- the run's draft and the service log carry the lines -- and
nothing is resolved. The report judges only what it can read whole: a
thread whose comment page has more behind it stays off the report, and
a thread whose lines GitHub no longer names stays quiet under any
current finding on its file. Resolving a conversation is, per GitHub's
own documentation, for whoever opened the pull request or has write access
to the repository (docs.github.com, "Commenting on a pull request",
Resolving conversations); over the API it is the GraphQL
`resolveReviewThread` mutation, and an App installation token holding
`pull_requests: write` with only `contents: read` is refused -- the
posting token asks for `pull_requests: write` and nothing else, so
whether this App should ever resolve threads is an open question for the
owner, and this module resolves nothing."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from atlas_reviewer.inline import InlinePosition
from atlas_reviewer.notes import quote_untrusted
from atlas_reviewer.ports import BoundaryError, Json
from atlas_reviewer.post_markdown import render_quoted

INLINE_FINDING_CHARS = 600
"""An inline comment's finding and fix caps, the controller's own mint
sizes for those fields: a field the draft already holds whole never
loses text to the inline body's quoting."""

THREADS_QUERY = """\
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          isOutdated
          isResolved
          path
          line
          startLine
          comments(first: 100) {
            pageInfo {
              hasNextPage
            }
            nodes {
              author { login __typename }
            }
          }
        }
      }
    }
  }
}
"""
"""The one read the stale-thread report rests on: the pull request's
review threads, their outdated and resolved flags, where each sits, and
who authored each comment. It is a read; the mutation that would resolve
a thread ships nowhere."""


@dataclass(frozen=True)
class ExistingComment:
    """One review comment as the REST list serves it, typed: the id, the
    author's login and whether GitHub types it a Bot, the file and diff
    side it anchors to, the inclusive line range, the comment it replies
    to when it is a reply, and the body the claim check reads."""

    id: int
    login: str
    bot: bool
    path: str
    side: str
    start: int
    end: int
    reply_to: int | None
    body: str = ""


def parse_comments(items: Iterable[Json]) -> tuple[ExistingComment, ...]:
    """The REST review-comment list, typed. An entry the service cannot
    read -- not an object, no id, no path, no `line` (a file-level
    comment has none), an unknown side, or no readable author -- is left
    out: a comment with no line range to overlap, or with no author this
    service can attribute, never suppresses a new comment."""
    parsed: list[ExistingComment] = []
    for item in items:
        comment = _comment(item)
        if comment is not None:
            parsed.append(comment)
    return tuple(parsed)


def _comment(item: Any) -> ExistingComment | None:
    if not isinstance(item, dict):
        return None
    identifier = item.get("id")
    path, side = item.get("path"), item.get("side")
    line, start_line = item.get("line"), item.get("start_line")
    user = item.get("user")
    if (
        isinstance(identifier, bool)
        or not isinstance(identifier, int)
        or not isinstance(path, str)
        or not path
        or side not in ("LEFT", "RIGHT")
        or isinstance(line, bool)
        or not isinstance(line, int)
        or not isinstance(user, dict)
    ):
        return None
    login, user_type = user.get("login"), user.get("type")
    if not isinstance(login, str) or not login:
        return None
    start = (
        line
        if not isinstance(start_line, int) or isinstance(start_line, bool)
        else start_line
    )
    reply_to = item.get("in_reply_to_id")
    body = item.get("body")
    return ExistingComment(
        identifier,
        login,
        user_type == "Bot",
        path,
        side,
        start,
        line,
        reply_to
        if isinstance(reply_to, int) and not isinstance(reply_to, bool)
        else None,
        body if isinstance(body, str) else "",
    )


_BOT_SUFFIX = "[bot]"


def _bot_handle(login: str) -> str:
    """The App identity a login names, without the `[bot]` suffix: the
    REST user object and the GraphQL `Bot` object both name the App's
    bot, and the suffix's presence differs between the two shapes -- the
    schema's own `Bot.login` docstring ("The username of the actor")
    does not settle which, so the comparison normalizes both sides
    instead of trusting one spelling. The `Bot` typing half of the
    identity gate still holds: a person whose login string matches is
    still a person."""
    return login.removesuffix(_BOT_SUFFIX)


def covering(
    position: InlinePosition,
    prior: Sequence[ExistingComment],
    bot_login: str,
    claim: str,
    scrub: Callable[[str], str],
) -> ExistingComment | None:
    """The service's own bot comment that already covers the position --
    same path, same side, an overlapping inclusive range, and the same
    claim: the earlier comment was posted for the finding text this one
    carries, whitespace collapsed. A different
    finding -- a regression -- on the same lines is a new defect, not a
    repeat, and posts. The bot's replies count: a thread the bot
    continued still covers its lines. Any other author's comment never
    does.

    A prior comment whose claim cannot be told (a comment the poster did
    not write) never
    suppresses: re-posting a repeat is the safe direction; silencing a
    new defect is not."""
    if not claim.strip():
        return None
    return next(
        (
            comment
            for comment in prior
            if _bot_handle(comment.login) == _bot_handle(bot_login)
            and comment.bot
            and comment.path == position.path
            and comment.side == position.side.value
            and comment.start <= position.end
            and position.start <= comment.end
            and _claims(comment.body, claim, scrub)
        ),
        None,
    )


_FINDING_KEY = re.compile(r"<!-- atlas-finding: ([0-9a-f]{64}) -->")
_HEAD = re.compile(r"\*\*[^*\n]+\*\*(?: \([a-z]+\))?: ")
_AFTER_FINDING = (" Fix: ", " Also cited at: ", "\n")


def finding_marker(finding: str, scrub: Callable[[str], str]) -> str:
    """The hidden last line of an inline comment: which finding it was
    posted for, as the SHA-256 of the finding's text. The minted id, the
    severity and the fix are left out, because a carried finding has a
    new id and no fix and is still the same finding. A model reply can hold
    a lone surrogate, which plain UTF-8 refuses."""
    text = " ".join(scrub(finding).split()).encode("utf-8", "backslashreplace")
    return f"<!-- atlas-finding: {hashlib.sha256(text).hexdigest()} -->"


def _claims(body: str, claim: str, scrub: Callable[[str], str]) -> bool:
    """Whether one of the poster's own inline bodies was posted for
    `claim`: its last line's key decides. A comment posted before the key
    existed is compared by its text: the finding as the poster writes it
    (rendered, or the JSON span posted before D1207) must stand right
    after the id-and-severity head, with nothing of the finding left over."""
    text = body.replace("\r\n", "\n").rstrip()
    last = text.rpartition("\n")[2]
    if _FINDING_KEY.fullmatch(last):
        return last == finding_marker(claim, scrub)
    head = _HEAD.match(text)
    if head is None:
        return False
    shown = text[head.end() :]
    quoted = quote_untrusted(claim, INLINE_FINDING_CHARS, scrub=scrub)
    for form in (render_quoted(quoted), quoted):
        rest = shown.removeprefix(form)
        if rest != shown and (not rest or rest.startswith(_AFTER_FINDING)):
            return True
    return False


@dataclass(frozen=True)
class ThreadComment:
    """One comment's authorship inside a thread: the login when GitHub
    names one, and whether the schema types that author a Bot. A None
    login is an author the thread does not name (a deleted user's
    comment), and no report may treat it as anything."""

    login: str | None
    bot: bool


@dataclass(frozen=True)
class ReviewThread:
    """One review thread as the GraphQL page serves it: the node id a
    resolver would need, where it sits (path, inclusive line range --
    `startLine` is null on a one-line thread), whether GitHub marks it
    resolved or outdated, its comments in thread order -- the root first
    and the replies after -- and whether that comment list is complete:
    a page the thread says has more behind it is one the report cannot
    judge replies from, and the report stays quiet on it."""

    id: str
    path: str
    start: int | None
    end: int | None
    resolved: bool
    outdated: bool
    comments: tuple[ThreadComment, ...]
    comments_incomplete: bool = False


def parse_threads(page: Json) -> tuple[ReviewThread, ...]:
    """One GraphQL page's `reviewThreads.nodes`, typed. A node the
    service cannot read -- no id, no path, no comments array, a flag
    that is not a boolean -- is left out: the report only ever names the
    bot's own threads, and a thread this service cannot attribute is
    never one of those. A thread whose comment page does not say it is
    complete is typed incomplete, the direction that cannot mistake a
    hidden human reply for silence."""
    nodes = page.get("nodes") if isinstance(page, dict) else None
    if not isinstance(nodes, list):
        return ()
    parsed: list[ReviewThread] = []
    for node in nodes:
        thread = _thread(node)
        if thread is not None:
            parsed.append(thread)
    return tuple(parsed)


def _thread(node: Any) -> ReviewThread | None:
    if not isinstance(node, dict):
        return None
    identifier, path = node.get("id"), node.get("path")
    outdated, resolved = node.get("isOutdated"), node.get("isResolved")
    if (
        not isinstance(identifier, str)
        or not identifier
        or not isinstance(path, str)
        or not path
        or not isinstance(outdated, bool)
        or not isinstance(resolved, bool)
    ):
        return None
    end = _line_number(node.get("line"))
    start = _line_number(node.get("startLine"))
    if start is not None and (end is None or start > end):
        start = None
    comments = node.get("comments")
    if not isinstance(comments, dict):
        return None
    entries = comments.get("nodes")
    if not isinstance(entries, list):
        return None
    page_info = comments.get("pageInfo")
    incomplete = not isinstance(page_info, dict) or page_info.get("hasNextPage") is True
    return ReviewThread(
        identifier,
        path,
        start,
        end,
        resolved,
        outdated,
        tuple(_author(entry) for entry in entries),
        incomplete,
    )


def _line_number(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _author(entry: Any) -> ThreadComment:
    author = entry.get("author") if isinstance(entry, dict) else None
    if not isinstance(author, dict):
        return ThreadComment(None, False)
    login = author.get("login")
    return ThreadComment(
        login if isinstance(login, str) and login else None,
        author.get("__typename") == "Bot",
    )


@dataclass(frozen=True)
class Coverage:
    """What one current finding still speaks for, as the report's quiet
    rule reads it: the finding's file, and its line span when the
    finding names one -- a whole-file finding covers its file (its start
    and end are None), and a finding covers its subject whether or not
    it went inline."""

    path: str
    start: int | None
    end: int | None


def stale_threads(
    threads: Sequence[ReviewThread],
    bot_login: str,
    covered: Sequence[Coverage],
) -> tuple[str, ...]:
    """The stale-thread report's lines: the bot's own threads GitHub
    marks outdated, that no human has replied to, and that no finding of
    this review still covers. One line per thread, named so a person can
    find and resolve it themselves; the report resolves nothing (D99's
    report-only first step).

    A reply the thread does not attribute to a Bot counts as a human
    reply -- "no human reply" is the report's own condition, and an
    author the thread does not name is not known to be no human. A
    thread whose comment page has more behind it is not judged from the
    page the report can see: a human reply past the first hundred
    comments is exactly the silence this report must not claim, so the
    thread stays off it."""
    lines: list[str] = []
    for thread in threads:
        if not thread.outdated or thread.resolved:
            continue
        if thread.comments_incomplete:
            continue
        root = thread.comments[0] if thread.comments else None
        if (
            root is None
            or not root.bot
            or root.login is None
            or _bot_handle(root.login) != _bot_handle(bot_login)
        ):
            continue
        if any(reply.login is None or not reply.bot for reply in thread.comments[1:]):
            continue
        if any(_overlaps(thread, coverage) for coverage in covered):
            continue
        lines.append(_line(thread))
    return tuple(lines)


def _overlaps(thread: ReviewThread, coverage: Coverage) -> bool:
    """Whether one current finding still covers the thread's subject:
    the same file, and an intersecting span when both sides name one --
    either side of the diff counts, because a finding on the other side
    still speaks to the thread's subject, and the report would rather
    stay quiet than call a covered thread stale.

    A thread whose own lines GitHub does not name -- a thread the change
    has moved off the diff -- cannot be placed, so any finding on its
    file keeps it quiet: the report does not map the thread's original
    line onto the current file, and it does not call what it cannot
    place uncovered."""
    if thread.path != coverage.path:
        return False
    if thread.end is None or coverage.start is None or coverage.end is None:
        return True
    start = thread.start if thread.start is not None else thread.end
    return coverage.start <= thread.end and start <= coverage.end


def _line(thread: ReviewThread) -> str:
    start = thread.start if thread.start is not None else thread.end
    span = (
        ""
        if thread.end is None or start is None
        else str(thread.end)
        if start == thread.end
        else f"{start}-{thread.end}"
    )
    where = f"`{thread.path}:{span}`" if span else f"`{thread.path}`"
    return (
        f"{where} -- the service's own review thread, GitHub marks it "
        "outdated, no human has replied, and no finding of this review "
        f"still covers it (thread {thread.id})"
    )


def threads_page(data: Json) -> tuple[tuple[ReviewThread, ...], str | None]:
    """One GraphQL response, parsed: the page's threads and the cursor to
    the next page, None when the response says there is none. A response
    carrying `errors`, or one whose shape the service cannot read, is a
    `BoundaryError` -- a read that says nothing is treated as a read that
    did not happen, never as an empty thread list."""
    if not isinstance(data, dict):
        raise BoundaryError("GitHub GraphQL returned non-JSON")
    if data.get("errors"):
        raise BoundaryError("GitHub GraphQL returned errors")
    payload = data.get("data")
    if not isinstance(payload, dict):
        raise BoundaryError("GitHub GraphQL response has no data object")
    repository = payload.get("repository")
    if not isinstance(repository, dict):
        raise BoundaryError("GitHub GraphQL response has no repository")
    pull = repository.get("pullRequest")
    if not isinstance(pull, dict):
        raise BoundaryError("GitHub GraphQL response has no pull request")
    page = pull.get("reviewThreads")
    if not isinstance(page, dict):
        raise BoundaryError("GitHub GraphQL response has no reviewThreads page")
    info = page.get("pageInfo")
    cursor = None
    if isinstance(info, dict) and info.get("hasNextPage") is True:
        end = info.get("endCursor")
        if not isinstance(end, str):
            raise BoundaryError("GitHub GraphQL page names no end cursor")
        cursor = end
    return parse_threads(page), cursor
