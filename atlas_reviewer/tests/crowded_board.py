# SPDX-License-Identifier: MIT
"""A review queue shared with other pull requests, and every `Board` call
that acts for one of them (issue #1470).

`service_queue` keeps every repository's reviews in one list. `check`
makes the same call for one pull request twice, on a queue it has to
itself and on one it shares with the same number in another repository and
with another number in its own, and wants the same answer both times and
the other pull requests untouched. A dropped repository or pull request
filter breaks one or the other."""

import inspect
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.service_queue import Board, Job, JobState, QueueStore

MINE = PrEvent("o/a", 7, "1" * 40)
NEXT = replace(MINE, head_sha="2" * 40)
# The same number in another repository, and another number in this one.
OTHERS = (("o/b", 7), ("o/a", 9))


def at(minute: int) -> datetime:
    return datetime(2026, 12, 1, 12, minute, tzinfo=UTC)


def _neighbour(repo: str, number: int) -> list[Job]:
    """One job in every state. Two of them are at the heads the calls name,
    as a fork's pull request can be."""
    return [
        Job(
            PrEvent(repo, number, sha * 40, delta_from=delta * 40),
            state,
            requested_reviewer="their-decoy",
        )
        for sha, delta, state in (
            ("3", "d", JobState.QUEUED),
            ("1", "", JobState.RUNNING),
            ("4", "", JobState.POSTING),
            ("5", "e", JobState.POST_PENDING),
            ("2", "", JobState.DONE),
            ("6", "", JobState.FAILED),
        )
    ]


@dataclass(frozen=True)
class Start:
    """What the queue holds for `MINE`'s pull request before the call."""

    state: JobState | None = None
    pending: bool = False


STARTS = {
    "unknown": Start(),
    **{state.value: Start(state) for state in JobState},
    "running, next kept": Start(JobState.RUNNING, pending=True),
    "done, next stranded": Start(JobState.DONE, pending=True),
}


def _board(store: QueueStore, start: Start, *, crowded: bool) -> Board:
    board = Board(store)
    if crowded:
        for repo, number in OTHERS:
            board._jobs.extend(_neighbour(repo, number))
            board._heads[(repo, number)] = ("7" * 40, at(5))
            board._pending[(repo, number)] = ("7" * 40, at(5))
            board._reruns[(repo, number)] = 50
            board._remember((repo, number, "8" * 40))
    if start.state is not None:
        board._jobs.append(
            Job(MINE, start.state, superseded=start.state is JobState.SUPERSEDED)
        )
        board._heads[("o/a", 7)] = (MINE.head_sha, at(1))
    if start.pending:
        board._heads[("o/a", 7)] = (NEXT.head_sha, at(2))
        board._pending[("o/a", 7)] = (NEXT.head_sha, at(2))
    board._save()
    return board


Call = Callable[[Board, Any], object]

# Every public `Board` method that takes an event or a job, by name, with
# the calls to make. `lists_every_method` fails when one is missing.
CALLS: dict[str, dict[str, Call]] = {
    "enqueue": {
        "push": lambda b, j: _settled(b.enqueue, NEXT, at=at(3)),
        "older push": lambda b, j: b.enqueue(NEXT, at=at(0)),
        "same head": lambda b, j: b.enqueue(MINE, at=at(1)),
        "back to it": lambda b, j: _settled(b.enqueue, MINE, at=at(4)),
        "comment": lambda b, j: b.enqueue(MINE, at=at(2), request_id=9),
        "request": lambda b, j: b.enqueue(NEXT, at=at(3), requested_reviewer="me"),
    },
    "keep_head": {
        "push": lambda b, j: _settled(b.keep_head, NEXT, at=at(3)),
        "older push": lambda b, j: b.keep_head(NEXT, at=at(0)),
        "same head": lambda b, j: b.keep_head(MINE, at=at(1)),
        "back to it": lambda b, j: _settled(b.keep_head, MINE, at=at(4)),
    },
    "take_pending": {
        "done": lambda b, j: b.take_pending(MINE, succeeded=True),
        "failed": lambda b, j: b.take_pending(MINE, succeeded=False),
    },
    "attach_requested_reviewer": {
        "": lambda b, j: b.attach_requested_reviewer(MINE, "my-decoy"),
    },
    "head_change_candidate": {
        "push": lambda b, j: b.head_change_candidate(NEXT, at=at(3)),
        "older push": lambda b, j: b.head_change_candidate(NEXT, at=at(0)),
        "back to it": lambda b, j: b.head_change_candidate(MINE, at=at(4)),
        "comment": lambda b, j: b.head_change_candidate(MINE, at=at(4), request_id=9),
    },
    # No event of its own, but it queues heads pull request by pull request.
    "recover_pending": {"": lambda b, j: b.recover_pending()},
}
JOB_CALLS: dict[str, dict[str, Call]] = {
    "begin_cleanup": {"": lambda b, j: b.begin_cleanup(j)},
    "settle": {
        "done": lambda b, j: b.settle(j, JobState.DONE),
        "uncovered": lambda b, j: b.settle(j, JobState.DONE, covered=False),
        "failed": lambda b, j: b.settle(j, JobState.FAILED),
    },
    "still_current": {"": lambda b, j: b.still_current(j)},
    "marks": {"": lambda b, j: b.marks(j)},
    "begin_post": {"": lambda b, j: b.begin_post(j)},
    "finish": {"": lambda b, j: b.finish(j, JobState.DONE)},
    "release_claim": {"": lambda b, j: b.release_claim(j)},
    "pause_post": {"": lambda b, j: b.pause_post(j)},
}


def _settled(method: Callable[..., object], event: PrEvent, **kwargs: Any) -> object:
    superseded: list[Job] = []
    return method(event, superseded=superseded, **kwargs), superseded


def cases() -> Iterator[tuple[str, Call, Start]]:
    for method, calls in (CALLS | JOB_CALLS).items():
        for label, call in calls.items():
            for name, start in STARTS.items():
                if method in JOB_CALLS and start.state is None:
                    continue
                yield f"{method} {label}: {name}".replace(" :", ":"), call, start


def event_methods() -> set[str]:
    """The public `Board` methods that act for one event or job."""
    return {
        name
        for name, method in inspect.getmembers(Board, inspect.isfunction)
        if not name.startswith("_")
        and any(
            parameter.annotation in ("PrEvent", "Job", PrEvent, Job)
            for parameter in inspect.signature(method).parameters.values()
        )
    }


def _plain(value: object) -> object:
    if isinstance(value, Job):
        return value.as_dict()
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _split(board: Board) -> tuple[object, object]:
    """The saved and in-memory queue: `MINE`'s part, and the others'."""
    doc = board._store.read()
    assert isinstance(doc, dict)
    mine: dict[str, object] = {}
    others: dict[str, object] = {}
    for section, items in doc.items():
        own = [
            item
            for item in items
            if (
                item.startswith("o/a#7#")
                if isinstance(item, str)
                else (item["repo"], item["pr"]) == ("o/a", 7)
            )
        ]
        mine[section] = own
        others[section] = [item for item in items if item not in own]
    for part, wanted in ((mine, True), (others, False)):
        part["memory"] = [
            (job.as_dict(), job.cancel.is_set(), job.cleanup_decided)
            for job in board._jobs
            if (job.key()[:2] == ("o/a", 7)) is wanted
        ]
    return mine, others


def check(new_store: Callable[[], QueueStore], call: Call, start: Start) -> None:
    seen = []
    for crowded in (False, True):
        board = _board(new_store(), start, crowded=crowded)
        before = _split(board)[1]
        own = [job for job in board._jobs if job.key() == MINE_KEY]
        answer = _plain(call(board, own[0] if own else None))
        mine, others = _split(board)
        assert others == before
        seen.append((answer, mine))
    alone, shared = seen
    assert shared == alone


MINE_KEY = (MINE.repo, MINE.pr_number, MINE.head_sha)
