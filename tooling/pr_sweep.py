# SPDX-License-Identifier: MIT
# tooling/pr_sweep.py
"""The poll-driven reviewer's listing pass (`commands/atlas-poll-and-review.md`
step 1): read every open PR in the named repos and say what each one needs.

Every answer here is a comparison of fields GitHub returns, so it needs no
model. The command used to hand it to fast-model subagents, once per repo, on
every tick, whether or not a PR had moved.

    python -m tooling.pr_sweep owner/repo[,owner/repo...] [--author LOGIN]
        [--label NAME]

It is one standard-library file, so a session without a checkout of this repo
can fetch it and run `python3 -I pr_sweep.py owner/repo`. It reads through the
`gh` CLI and writes nothing to GitHub.

Output: one line per PR that needs something, then one count line per repo.
The states are the branches of the command's steps 2 and 3:

- `round-1`: no ack and no round review from this login.
- `round-1-lost`: an ack at least 90 minutes old with no round review and no
  pending review behind it.
- `re-review`: the head moved past the last head this login reviewed. That is
  the newest round review's `commit_id`, or the head a later quiet round
  recorded in that review (`Checked through <sha>`).
- `unknown-round`: this login's reviews exist and none carries a round.
- `stuck-lock` / `pending`: an ack lock safe to clear / a pending review that
  is not provably one.
- `behind`, `behind-stacked`, `behind-fork`, `dirty`: `mergeable_state` work.

A PR that is a draft, is current, or has a first round in flight is counted
and not listed. Exit 0: every repo was read. Exit 1: at least one repo or PR
could not be read; it is named on stderr and the rest are still reported, so
an unread PR never looks like one with nothing to do. Exit 2: bad usage."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

ACK_LOCK_BODY = "(atlas-ack-lock)"
ACK_IS_STALE = timedelta(minutes=90)
LOCK_IS_STUCK = timedelta(minutes=30)
_PAGE = 100
_WORKERS = 8

_REPO = re.compile(r"[\w.-]+/[\w.-]+")
_ACK = re.compile(r"<!-- atlas-review-ack -->|👀\s+atlas\s+reviewer\s+engaged")
_HEADING = re.compile(r"^## Round (\d+)\b", re.MULTILINE)
_MARKER = re.compile(r"<!-- atlas-review round:(\d+)\b")
_CHECKED = re.compile(r"^Checked through `?([0-9a-f]{40})\b", re.MULTILINE)

Api = Callable[[str], Any]


class SweepError(Exception):
    """GitHub could not be read, so nothing can be said about this PR or repo."""


@dataclass(frozen=True)
class Row:
    number: int
    head: str
    states: tuple[str, ...]
    round: int | None


def gh_api(path: str) -> Any:
    ran = subprocess.run(
        ["gh", "api", path], check=False, capture_output=True, text=True
    )
    if ran.returncode != 0:
        raise SweepError(f"{path}: {ran.stderr.strip() or 'gh api failed'}")
    try:
        return json.loads(ran.stdout)
    except json.JSONDecodeError as error:
        raise SweepError(f"{path}: not JSON ({error})") from error


def _pages(api: Api, path: str) -> list[dict[str, Any]]:
    """Every page. The round that counts is the newest, and GitHub returns
    reviews oldest first, so a first page alone undercounts."""
    joiner = "&" if "?" in path else "?"
    found: list[dict[str, Any]] = []
    page = 1
    while True:
        batch = api(f"{path}{joiner}per_page={_PAGE}&page={page}")
        found.extend(batch)
        if len(batch) < _PAGE:
            return found
        page += 1


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp)


def _mine(item: dict[str, Any], login: str) -> bool:
    return (item.get("user") or {}).get("login") == login


def round_of(body: str) -> int | None:
    """The round a review body records: the visible heading or the marker,
    whichever is higher, or None when neither parses."""
    found = [int(n) for n in _HEADING.findall(body) + _MARKER.findall(body)]
    return max(found, default=None)


def reviewed_head(review: dict[str, Any]) -> str:
    """The last head this review covers: the one a later quiet round recorded
    in it, else the commit it was posted against."""
    recorded: list[str] = _CHECKED.findall(review.get("body") or "")
    return recorded[-1] if recorded else str(review.get("commit_id") or "")


def review_states(
    head: str,
    reviews: Sequence[dict[str, Any]],
    comments: Sequence[dict[str, Any]],
    login: str,
    now: datetime,
) -> tuple[tuple[str, ...], int | None]:
    """The command's step 3 branches. Only this login's own items count."""
    own = [review for review in reviews if _mine(review, login)]
    pending = [review for review in own if review.get("state") == "PENDING"]
    posted = [review for review in own if review.get("state") != "PENDING"]
    acks = [
        _when(comment["created_at"])
        for comment in comments
        if _mine(comment, login) and _ACK.search(comment.get("body") or "")
    ]
    rounds = [
        (number, review)
        for review in posted
        if (number := round_of(review.get("body") or "")) is not None
    ]

    if rounds:
        # On a tie (two sessions posted the same round), the newest wins.
        latest, review = max(rounds, key=lambda r: (r[0], r[1]["submitted_at"]))
        if reviewed_head(review) == head:
            return (), latest
        return (("re-review", "pending") if pending else ("re-review",)), latest
    if posted:
        return ("unknown-round",), None
    if acks:
        if now - min(acks) < ACK_IS_STALE:
            return (), None
        return (("pending",) if pending else ("round-1-lost",)), None
    if not pending:
        return ("round-1",), None
    lock = pending[0]
    # GitHub may leave created_at off a pending review. Without an age there
    # are not enough signals to clear it, so it is reported, not cleared.
    created = lock.get("created_at")
    if (
        lock.get("body") == ACK_LOCK_BODY
        and created
        and now - _when(created) > LOCK_IS_STUCK
    ):
        return ("stuck-lock", "round-1"), None
    return ("pending",), None


def merge_states(
    pull: dict[str, Any], default_branch: str, open_bases: set[str]
) -> tuple[str, ...]:
    """The command's step 2 branches."""
    state = pull.get("mergeable_state")
    if state == "dirty":
        return ("dirty",)
    if state != "behind":
        return ()
    if (
        pull.get("stack")
        or pull["base"]["ref"] != default_branch
        or pull["head"]["ref"] in open_bases
    ):
        return ("behind-stacked",)
    # A deleted fork leaves head.repo null: not a branch of this repo either.
    head_repo = (pull["head"].get("repo") or {}).get("full_name")
    if head_repo != pull["base"]["repo"]["full_name"]:
        return ("behind-fork",)
    return ("behind",)


def wanted(pull: dict[str, Any], author: str | None, label: str | None) -> bool:
    names = {item.get("name") for item in pull.get("labels") or []}
    return (author is None or _mine(pull, author)) and (label is None or label in names)


def sweep_repo(
    api: Api,
    repo: str,
    login: str,
    now: datetime,
    author: str | None = None,
    label: str | None = None,
) -> tuple[list[Row], dict[str, int], list[str]]:
    """The PRs of one repo that need something, its counts, and what could
    not be read."""
    listed = _pages(api, f"repos/{repo}/pulls?state=open")
    # A PR the filter drops can still be the base of a stack, so open_bases
    # reads the whole list.
    kept = [pull for pull in listed if wanted(pull, author, label)]
    ready = [pull for pull in kept if not pull.get("draft")]
    open_bases = {pull["base"]["ref"] for pull in listed}

    def read(pull: dict[str, Any]) -> Row | str:
        number = pull["number"]
        try:
            # Only the single-PR read carries mergeable_state.
            full = api(f"repos/{repo}/pulls/{number}")
            reviews = _pages(api, f"repos/{repo}/pulls/{number}/reviews")
            comments = _pages(api, f"repos/{repo}/issues/{number}/comments")
        except SweepError as error:
            return f"{repo}#{number}: {error}"
        head = full["head"]["sha"]
        states, latest = review_states(head, reviews, comments, login, now)
        default_branch = full["base"]["repo"]["default_branch"]
        merge = merge_states(full, default_branch, open_bases)
        return Row(number, head, states + merge, latest)

    with ThreadPoolExecutor(_WORKERS) as pool:
        read_back = list(pool.map(read, ready))
    rows = [row for row in read_back if isinstance(row, Row)]
    errors = [row for row in read_back if isinstance(row, str)]
    due = sorted((row for row in rows if row.states), key=lambda row: row.number)
    counts = {
        "open": len(kept),
        "drafts": len(kept) - len(ready),
        "need something": len(due),
        "unread": len(errors),
    }
    return due, counts, errors


def main(argv: Sequence[str] | None = None, api: Api = gh_api) -> int:
    parser = argparse.ArgumentParser(prog="pr_sweep", description=__doc__)
    parser.add_argument("repos", help="owner/repo, or a comma-separated list")
    parser.add_argument("--author", help="only PRs opened by this login")
    parser.add_argument("--label", help="only PRs carrying this label")
    args = parser.parse_args(argv)
    names = [name.strip() for name in args.repos.split(",")]
    bad = [name for name in names if not _REPO.fullmatch(name)]
    if bad:
        print(f"not an owner/repo: {', '.join(map(repr, bad))}", file=sys.stderr)
        return 2
    try:
        login = api("user")["login"]
    except SweepError as error:
        print(f"cannot tell who is reviewing: {error}", file=sys.stderr)
        return 1
    now = datetime.now(UTC)
    failed = False
    print(f"reviewer: {login}")
    for repo in dict.fromkeys(names):
        try:
            due, counts, errors = sweep_repo(
                api, repo, login, now, args.author, args.label
            )
        except SweepError as error:
            print(f"{repo}: unread: {error}", file=sys.stderr)
            failed = True
            continue
        for row in due:
            last = "none" if row.round is None else str(row.round)
            print(
                f"{repo}#{row.number} head={row.head} last-round={last} "
                f"{','.join(row.states)}"
            )
        print(f"{repo}: {', '.join(f'{n} {what}' for what, n in counts.items())}")
        for line in errors:
            print(line, file=sys.stderr)
        failed = failed or bool(errors)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
