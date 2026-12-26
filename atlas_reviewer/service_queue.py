# SPDX-License-Identifier: MIT
"""The review queue: one job per repository, PR and head SHA.

A second delivery of the same commit is a no-op. A head supersedes an
in-flight review only when its ``updated_at`` is later than the head this
PR already accepted. An older redelivery does not cancel the newer review.
A known SHA the pull request goes back to -- a force-push that drops a bad
commit -- is its head again (#1469). The file is the dedupe set:
it is rewritten with ``os.replace`` and an fsync, mode 0600, so a crash
does not drop a commit that was already accepted. A job left ``running``
when the process stopped is loaded back as ``queued`` so that one review
is tried again, unless a newer head waits for it: that one is queued in
its place. A job left ``posting`` is loaded as ``post_pending``.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from atlas_reviewer.domain import InvalidEventError, PrEvent
from atlas_reviewer.ledger import make_private_dirs


class Enqueue(StrEnum):
    QUEUED = "queued"
    DUPLICATE = "duplicate"
    STALE = "stale"
    FULL = "full"
    KEPT = "kept"


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUPERSEDED = "superseded"
    DONE = "done"
    FAILED = "failed"
    POST_PENDING = "post_pending"
    POSTING = "posting"


_ACTIVE = frozenset(
    {JobState.QUEUED, JobState.RUNNING, JobState.POST_PENDING, JobState.POSTING}
)
_RELOAD = {
    JobState.RUNNING: JobState.QUEUED,
    JobState.POSTING: JobState.POST_PENDING,
}


@dataclass
class _TakePlan:
    """A pending head's in-memory installation, awaiting the caller's
    save: the queued follow-up and the rollback record (the pending
    entry as it was)."""

    event: PrEvent
    backup: tuple[str, datetime | None]


class QueueError(ValueError):
    """The queue file cannot be used. Starting would forget a dedupe key."""


@dataclass
class Job:
    event: PrEvent
    state: JobState
    superseded: bool = False
    attempts: int = 0
    retry_at: float = 0.0
    # How many times a review of this head was found RUNNING when the
    # queue file loaded -- the process died mid-review (D1359). A
    # graceful stop releases its claim back to QUEUED first, so it never
    # counts. Persisted, so the count survives the restarts it counts.
    interruptions: int = 0
    cancel: threading.Event = field(default_factory=threading.Event)
    # The pending review-request identity a native trigger named for
    # this head (issue #1052): the decoy login, or ``team:<org>/<slug>``
    # for a configured team. Empty on admission -- the event-driven and
    # comment-triggered reviews name none -- but the duplicate path can
    # attach one to an active job later, so an empty field is no promise
    # that the head was never requested.
    requested_reviewer: str = ""
    # The send's final-read mark (#1052): set, in memory only, by the
    # board when the worker takes its final read of the identity, so an
    # attach landing after that read is refused into the remover instead
    # of promising a cleanup nothing will do. Not persisted: a restart
    # forgets it, and the already-posted retry re-decides, which is what
    # heals a crash between the read and the removal.
    cleanup_decided: bool = False

    def key(self) -> tuple[str, int, str]:
        return (self.event.repo, self.event.pr_number, self.event.head_sha)

    def as_dict(self) -> dict[str, object]:
        return {
            "repo": self.event.repo,
            "pr": self.event.pr_number,
            "sha": self.event.head_sha,
            "state": self.state.value,
            "superseded": self.superseded,
            "attempts": self.attempts,
            "retry_at": self.retry_at,
            "interruptions": self.interruptions,
            "delta_from": self.event.delta_from,
            "requested_reviewer": self.requested_reviewer,
            "rerun": self.event.rerun,
        }


# ``MAX_REMEMBERED`` is a hard cap on jobs that are still in progress
# (``queued``, ``running``, ``post_pending``, ``posting``). When that many
# belong to pull requests that are not already in the queue, ``enqueue``
# returns ``FULL`` and the HTTP handler answers 503, so the file cannot
# grow by accepting more active work. A newer head of a pull request that
# already has an active job takes that slot. Replacing a job that is still
# ``running`` or ``posting`` can leave the count at the cap plus those
# superseded jobs, and that extra is at most the worker concurrency.
# Terminal jobs are trimmed to make room. A ``FAILED`` job is
# not remembered as a duplicate: GitHub does not redeliver a delivery we
# already acknowledged, so the only way to review that commit again is to
# accept the same SHA when it is delivered again.
#
# ``MAX_SEEN`` is a soft cap. It drops the oldest key that is not a PR's
# current head, and it keeps every current head, so the set can grow by
# one key per pull request past 20,000. Dropping a current head would let
# a replay of that commit start a second review. A key is about 80 bytes.
# At 30,000 keys one enqueue holds the queue lock for about 338 ms while
# it rewrites the file, which is why the cap exists and why the rewrite
# stays on this path instead of keeping an unbounded history. A dropped
# historical key can be reviewed again when its ``updated_at`` is later
# than that PR's current head. A review that was already posted still will
# not be posted twice, because the GitHub marker is checked before a create.
# Neither cap is a review budget. ``_heads`` keeps one record per pull
# request that has been queued. It is not trimmed with ``MAX_SEEN``, so it
# grows by one entry per pull request rather than with every delivery.
MAX_REMEMBERED = 2_000
MAX_SEEN = 20_000
# After a failed queue save the worker waits this long before claiming or
# saving again. Without it a full disk turns the rollback into a tight loop.
SAVE_BACKOFF_S = 1.0


class Board:
    def __init__(
        self,
        path: Path | QueueStore,
        *,
        max_remembered: int = MAX_REMEMBERED,
        max_seen: int = MAX_SEEN,
    ) -> None:
        self._store = FileStore(path) if isinstance(path, Path) else path
        self._cv = threading.Condition()
        self._jobs: list[Job] = []
        self._seen_order: list[tuple[str, int, str]] = []
        self._seen: set[tuple[str, int, str]] = set()
        self._heads: dict[tuple[str, int], tuple[str, datetime | None]] = {}
        # A head the keep side of the keep-or-cancel decision (#702) held
        # back while an earlier review kept running: `(repo, pr) ->
        # (sha, updated_at)`. It is queued for review when that review
        # settles, so it never holds an active slot while it waits.
        self._pending: dict[tuple[str, int], tuple[str, datetime | None]] = {}
        # The newest `/atlas review` comment honoured per pull request
        # (#1112): `(repo, pr) -> comment id`. Comment ids only grow, so
        # a redelivery of a comment this queue already acted on cannot
        # start a second review of a reviewed head.
        self._reruns: dict[tuple[str, int], int] = {}
        self._max_remembered = max_remembered
        self._max_seen = max_seen
        self._saves_ok = True
        self._save_retry_at = 0.0
        raw = self._store.read()
        if raw is not None:
            loaded = _load(raw, self._store.where)
            self._jobs, seen, self._heads, self._pending, self._reruns = loaded
            for key in seen:
                self._remember(key)
            for job in list(self._jobs):
                if job.state is JobState.QUEUED:
                    self._give_way(job)

    def enqueue(
        self,
        event: PrEvent,
        *,
        at: datetime | None = None,
        superseded: list[Job] | None = None,
        delta_from: str = "",
        requested_reviewer: str = "",
        request_id: int = 0,
    ) -> Enqueue:
        """``at`` is the pull request's ``updated_at`` on this delivery.
        A different head cancels the current review only when ``at`` is
        later than the head already accepted for that PR.

        ``delta_from`` names the head the new job reviews the delta
        against (#702): the previously reviewed head, when the caller
        queues a follow-up review for a head that was held back. A
        queued job of the same pull request that this enqueue supersedes
        passes its own ``delta_from`` on when the caller names none, so a
        push that lands while a follow-up review is queued does not
        detach the follow-up from the head it builds on.

        ``request_id`` is the id of the `/atlas review` comment behind
        this call, 0 for every other delivery (#1112). A comment is an
        explicit request, so one on the pull request's current head
        whose review already finished queues that head again as a
        re-review -- the job's event carries the id as ``rerun``. A head
        with a review still queued, running or posting stays a
        duplicate, and so does a comment no newer than the last one this
        pull request's queue acted on.

        A head this queue already knows and the pull request has gone back
        to is its current head again: see ``_go_back``."""
        with self._cv:
            key = (event.repo, event.pr_number, event.head_sha)
            head_key = (event.repo, event.pr_number)
            if request_id and request_id <= self._reruns.get(head_key, 0):
                return Enqueue.DUPLICATE
            if self._returned(event, at, request_id):
                return self._go_back(
                    event,
                    at,
                    request_id,
                    superseded,
                    (JobState.RUNNING, JobState.POSTING),
                    lambda: self.enqueue(
                        event,
                        at=at,
                        superseded=superseded,
                        delta_from=delta_from,
                        requested_reviewer=requested_reviewer,
                        request_id=request_id,
                    ),
                )
            if request_id and self._reviewed(key):
                return self._enqueue_again(event, at, request_id, superseded)
            if (
                # A comment on a failed head outranks the seen set: a
                # re-review that failed left its head in both (#1112 puts
                # the done review's key there), and the comment must be
                # able to retry it. Any other delivery of such a head
                # stays a duplicate: it carries no rerun identity, so it
                # would take the review that already posted.
                (key in self._seen and not (request_id and self._failed(key)))
                # The head a kept review is holding back is already
                # accepted as this pull request's follow-up; a
                # redelivery of it adds nothing.
                or self._pending.get(head_key, ("",))[0] == event.head_sha
            ):
                return Enqueue.DUPLICATE
            failed_job: Job | None = None
            for job in self._jobs:
                if job.key() != key:
                    continue
                if job.state is JobState.SUPERSEDED or job.superseded:
                    return Enqueue.STALE
                if job.state is JobState.FAILED:
                    failed_job = job
                    break
                return Enqueue.DUPLICATE
            if (
                failed_job is None
                and not self._retry_of_failed_head(event, at)
                and not self._newer_than_current(event, at)
            ):
                return Enqueue.STALE
            active = sum(1 for job in self._jobs if job.state in _ACTIVE)
            replaces = any(
                job.event.repo == event.repo
                and job.event.pr_number == event.pr_number
                and job.state in _ACTIVE
                for job in self._jobs
            )
            # A newer head of a PR already in the queue takes that slot.
            # Refusing it would leave the old review running. A job that
            # is still ``running`` or ``posting`` stays active until it
            # notices the cancel, so the count can reach
            # ``max_remembered`` plus those superseded jobs. That extra
            # is at most the worker concurrency.
            if active >= self._max_remembered and not replaces:
                return Enqueue.FULL
            if failed_job is not None and failed_job.event.rerun and request_id:
                # Retrying a failed re-review: the new comment names it,
                # so its post and check run do not take the identity of
                # the review that already posted on this head.
                event = replace(event, rerun=request_id)
            inherited = delta_from or self._queued_delta_from(event)
            asked = self._reruns.get(head_key)
            if request_id:
                self._reruns[head_key] = request_id
            try:
                settled = self._install(
                    event, at, failed_job, inherited, requested_reviewer
                )
            except Exception:
                self._restore_rerun(head_key, asked)
                raise
            if superseded is not None:
                superseded.extend(settled)
            self._cv.notify()
            return Enqueue.QUEUED

    def _returned(
        self, event: PrEvent, at: datetime | None, request_id: int = 0
    ) -> bool:
        """Whether this delivery says the pull request went back to a head
        this queue already knows (#1469): it is not the current head, and
        the delivery is strictly newer than the one that brought the
        current head. A comment names the head GitHub had when the service
        read it, so it needs only not to be older. An older or equal
        delivery of a known head is a replay."""
        key = (event.repo, event.pr_number, event.head_sha)
        current = self._heads.get((event.repo, event.pr_number))
        if current is None or current[0] == event.head_sha:
            return False
        if key not in self._seen and all(job.key() != key for job in self._jobs):
            return False
        current_at = current[1]
        if at is None or current_at is None:
            return request_id != 0
        return at > current_at or (request_id != 0 and at == current_at)

    def _go_back(
        self,
        event: PrEvent,
        at: datetime | None,
        request_id: int,
        superseded: list[Job] | None,
        cancels: tuple[JobState, ...],
        review: Callable[[], Enqueue],
    ) -> Enqueue:
        """Make a known head the pull request's current head again (#1469).

        A head whose review finished, or is still running, is not run
        again: the answer is a duplicate, and a comment can then ask for a
        re-review of it as of any current head. A head whose review never
        finished is queued by ``review``, the ordinary path. When its
        cancelled run has not ended yet, it waits as the pending follow-up
        instead, because both runs would use one run directory, and
        ``recover_pending`` queues it once that run has settled.

        ``cancels`` are the states in which a review of another head is
        cancelled; a waiting one is superseded either way.

        A failed save, or a full queue, puts the accepted head back. The
        returned head's own superseded record stays dropped: it refused
        nothing that the accepted head's time does not."""
        key = (event.repo, event.pr_number, event.head_sha)
        head_key = (event.repo, event.pr_number)
        head, pending = self._heads[head_key], self._pending.pop(head_key, None)
        self._heads[head_key] = (event.head_sha, at if at is not None else head[1])
        self._drop_superseded(key)
        active = [j for j in self._jobs if j.key() == key and j.state in _ACTIVE]
        finished = self._finished(key)
        again = request_id and (self._reviewed(key) or self._failed(key))
        # What a raise leaves behind: the head was not accepted.
        result = Enqueue.FULL
        try:
            if again or not (finished or active):
                result = review()
            else:
                ending = not finished and any(job.superseded for job in active)
                if ending:
                    self._pending[head_key] = self._heads[head_key]
                self._supersede_others(key, cancels, superseded)
                result = Enqueue.KEPT if ending else Enqueue.DUPLICATE
        finally:
            if result is Enqueue.FULL:
                self._heads[head_key] = head
                self._pending.pop(head_key, None)
                if pending is not None:
                    self._pending[head_key] = pending
        return result

    def _supersede_others(
        self,
        key: tuple[str, int, str],
        cancels: tuple[JobState, ...],
        superseded: list[Job] | None,
    ) -> None:
        """Supersede the pull request's queued reviews of other heads than
        ``key``, cancel its reviews of them in a state of ``cancels``, and
        save. A failed save puts the jobs back."""
        touched: list[tuple[Job, JobState, bool, bool]] = []
        settled: list[Job] = []
        for job in self._jobs:
            waiting = job.state in {JobState.QUEUED, JobState.POST_PENDING}
            if (
                job.key()[:2] != key[:2]
                or job.key() == key
                or not (waiting or job.state in cancels)
            ):
                continue
            touched.append((job, job.state, job.superseded, job.cancel.is_set()))
            job.superseded = True
            job.cancel.set()
            if waiting:
                settled.append(job)
                job.state = JobState.SUPERSEDED
        try:
            self._save()
        except Exception:
            for job, state, was_superseded, cancelled in touched:
                job.state = state
                job.superseded = was_superseded
                if not cancelled:
                    job.cancel.clear()
            raise
        if superseded is not None:
            superseded.extend(settled)
        self._cv.notify_all()

    def _finished(self, key: tuple[str, int, str]) -> bool:
        return key in self._seen or any(
            job.key() == key and job.state is JobState.DONE for job in self._jobs
        )

    def _drop_superseded(self, key: tuple[str, int, str]) -> None:
        """Forget a head's settled superseded job, so the head can be
        queued as one that was never reviewed."""
        self._jobs = [
            job
            for job in self._jobs
            if job.key() != key or job.state is not JobState.SUPERSEDED
        ]

    def _failed(self, key: tuple[str, int, str]) -> bool:
        return any(
            job.key() == key and job.state is JobState.FAILED for job in self._jobs
        )

    def _reviewed(self, key: tuple[str, int, str]) -> bool:
        """Whether this head is the pull request's current head and its
        review finished -- remembered as seen, or held by a done job --
        with no job of it still active, failed or superseded. Only such
        a head can be reviewed again on request (#1112): a failed head
        already retries through the ordinary path, a superseded one is
        stale, and an older head is not the pull request's review."""
        current = self._heads.get((key[0], key[1]))
        if current is None or current[0] != key[2]:
            return False
        mine = [job for job in self._jobs if job.key() == key]
        if any(job.state is not JobState.DONE or job.superseded for job in mine):
            return False
        return bool(mine) or key in self._seen

    def _enqueue_again(
        self,
        event: PrEvent,
        at: datetime | None,
        request_id: int,
        superseded: list[Job] | None,
    ) -> Enqueue:
        """Queue a reviewed head again (#1112). The done job, when the
        queue still holds it, leaves for the key's place in the seen
        set, so the head has one job; the new job's event carries the
        comment's id as ``rerun``, which gives its post, its status
        entry and its check run their own identity. It reviews the whole
        pull request, not a delta: ``delta_from`` stays empty. A failed
        save puts the done job and the last honoured comment back."""
        active = sum(1 for job in self._jobs if job.state in _ACTIVE)
        if active >= self._max_remembered:
            return Enqueue.FULL
        key = (event.repo, event.pr_number, event.head_sha)
        head_key = (event.repo, event.pr_number)
        done = [(i, job) for i, job in enumerate(self._jobs) if job.key() == key]
        for _index, job in done:
            self._jobs.remove(job)
        self._remember(key)
        asked = self._reruns.get(head_key)
        self._reruns[head_key] = request_id
        try:
            settled = self._install(
                replace(event, delta_from="", rerun=request_id), at, None
            )
        except Exception:
            for index, job in done:
                self._jobs.insert(index, job)
            self._restore_rerun(head_key, asked)
            raise
        if superseded is not None:
            superseded.extend(settled)
        self._cv.notify()
        return Enqueue.QUEUED

    def _restore_rerun(self, head_key: tuple[str, int], asked: int | None) -> None:
        if asked is None:
            self._reruns.pop(head_key, None)
        else:
            self._reruns[head_key] = asked

    def _queued_delta_from(self, event: PrEvent) -> str:
        """The ``delta_from`` of the first active queued or pending job of
        this pull request, or "" when there is none."""
        for job in self._jobs:
            if (
                job.event.repo == event.repo
                and job.event.pr_number == event.pr_number
                and job.state in {JobState.QUEUED, JobState.POST_PENDING}
                and job.event.delta_from
            ):
                return job.event.delta_from
        return ""

    def _known_head(self, event: PrEvent, at: datetime | None) -> Enqueue | None:
        """The refusal for a head this queue already knows -- seen and
        remembered, held by an existing job (a superseded or superseding
        one is stale, the rest duplicates), or older than the accepted
        head -- or None when the delivery is a new, current head."""
        key = (event.repo, event.pr_number, event.head_sha)
        if key in self._seen:
            return Enqueue.DUPLICATE
        for job in self._jobs:
            if job.key() == key:
                return (
                    Enqueue.STALE
                    if job.state is JobState.SUPERSEDED or job.superseded
                    else Enqueue.DUPLICATE
                )
        if not self._newer_than_current(event, at) and not self._retry_of_failed_head(
            event, at
        ):
            return Enqueue.STALE
        return None

    def keep_head(
        self,
        event: PrEvent,
        *,
        at: datetime | None = None,
        superseded: list[Job] | None = None,
        requested_reviewer: str = "",
        request_id: int = 0,
    ) -> Enqueue:
        """Hold a pushed head back while an earlier review of this pull
        request keeps running (#702, D79).

        The head is recorded as the pull request's pending follow-up: it
        is queued for review -- as a delta review of the commits between
        the finished review's head and this one, when that review
        settles successfully -- when the running review settles. The
        running review itself is not touched, so it posts its comment at
        the head it reviewed. A queued or post-pending job of the same
        pull request is still superseded here, exactly as ``enqueue``
        would: a review that has not started is cancelled rather than
        kept.

        A redelivery of the pending head is a duplicate, and an older
        delivery is stale, against the pending head as against an
        installed one. When no running or posting review remains by the
        time this runs -- the decision raced a review that settled first,
        or a stop/restart intervened -- the head is installed here, under
        the same lock and save, as an ordinary review without a delta
        base: answering ``queued`` without installing anything would
        acknowledge a delivery GitHub will not redeliver, and the pushed
        head would never be reviewed (round-1 review of #747, F2)."""
        with self._cv:
            if self._returned(event, at, request_id):
                return self._go_back(
                    event,
                    at,
                    0,
                    superseded,
                    (),
                    lambda: self.keep_head(
                        event,
                        at=at,
                        superseded=superseded,
                        requested_reviewer=requested_reviewer,
                    ),
                )
            refused = self._known_head(event, at)
            if refused is not None:
                return refused
            running = any(
                job.event.repo == event.repo
                and job.event.pr_number == event.pr_number
                and job.state in {JobState.RUNNING, JobState.POSTING}
                and not job.superseded
                for job in self._jobs
            )
            active = sum(1 for job in self._jobs if job.state in _ACTIVE)
            if not running:
                # The race branch installs a job, which takes an active
                # slot, so it is subject to the same cap as ``enqueue``.
                # Recording a pending head is not: it holds no slot, so a
                # full queue still records it rather than dropping the
                # delivery to a 503 GitHub will not redeliver.
                replaces = any(
                    job.event.repo == event.repo
                    and job.event.pr_number == event.pr_number
                    and job.state in _ACTIVE
                    for job in self._jobs
                )
                if active >= self._max_remembered and not replaces:
                    return Enqueue.FULL
                installed = self._install(event, at, None, "", requested_reviewer)
                if superseded is not None:
                    superseded.extend(installed)
                self._cv.notify()
                return Enqueue.QUEUED
            previous_head = self._heads.get((event.repo, event.pr_number))
            previous_pending = self._pending.get((event.repo, event.pr_number))
            touched: list[tuple[Job, JobState, bool, bool]] = []
            kept_back: list[Job] = []
            for job in self._jobs:
                if (
                    job.event.repo != event.repo
                    or job.event.pr_number != event.pr_number
                ):
                    continue
                if job.state not in {JobState.QUEUED, JobState.POST_PENDING}:
                    continue
                touched.append((job, job.state, job.superseded, job.cancel.is_set()))
                job.superseded = True
                job.cancel.set()
                kept_back.append(job)
                job.state = JobState.SUPERSEDED
            self._pending[(event.repo, event.pr_number)] = (event.head_sha, at)
            self._heads[(event.repo, event.pr_number)] = (event.head_sha, at)
            try:
                self._save()
            except Exception:
                if previous_pending is None:
                    self._pending.pop((event.repo, event.pr_number), None)
                else:
                    self._pending[(event.repo, event.pr_number)] = previous_pending
                if previous_head is None:
                    self._heads.pop((event.repo, event.pr_number), None)
                else:
                    self._heads[(event.repo, event.pr_number)] = previous_head
                for job, state, was_superseded, cancelled in touched:
                    job.state = state
                    job.superseded = was_superseded
                    if cancelled:
                        job.cancel.set()
                    else:
                        job.cancel.clear()
                raise
            if superseded is not None:
                superseded.extend(kept_back)
            self._cv.notify()
            return Enqueue.KEPT

    def take_pending(self, finished: PrEvent, *, succeeded: bool) -> PrEvent | None:
        """The single pending-head step a settling review composes with
        its terminal state.

        A kept head waits for its review's settle: a settled success
        that covered the pull request queues the pending
        head as a delta review building on the head that just finished;
        a failure queues it as an ordinary review, because the failed
        review posted nothing for the delta to build on. The pending
        head is installed only while it is still the pull request's
        current head -- a later push that was itself held back replaced
        it in ``_pending`` and ``_heads``, and the newest one wins -- and
        only while the queue has room for it: the finished job's slot
        was freed by its own terminal state, but another thread's
        ``enqueue``
        can take it in between, and appending past the cap unconditionally
        would breach it (round-1 review of #747, F13). When the queue is
        full the pending head is left recorded for the idle recovery
        (`recover_pending`) to retry. None of this supersedes anything:
        the finished job is terminal, so the pending head takes its slot
        without a supersede. Production never calls this directly: a
        review that settles takes this step and its terminal state
        together, under one lock and one save (`settle`, round-2 review
        of #747, R2-F4) -- this is the single-step form the tests drive
        and `settle` composes."""
        with self._cv:
            head_key = (finished.repo, finished.pr_number)
            plan = self._take_plan(head_key, finished, succeeded)
            if plan is None:
                return None
            try:
                self._save()
            except Exception:
                self._jobs.pop()
                self._pending[head_key] = plan.backup
                raise
            self._cv.notify()
            return plan.event

    def _take_plan(
        self,
        head_key: tuple[str, int],
        finished: PrEvent,
        succeeded: bool,
        *,
        replaced: Job | None = None,
    ) -> _TakePlan | None:
        """The pending head to install, installed in memory, with the
        rollback record -- the lock is held; the caller saves. None when
        there is nothing to install, in which case a stale pending entry
        was dropped here. A job it is installed in place of (`replaced`)
        gives it its slot, so no cap applies, and the review request that
        its post would have taken off."""
        pending = self._pending.get(head_key)
        if pending is None:
            return None
        sha = pending[0]
        current = self._heads.get(head_key)
        if current is None or current[0] != sha:
            # A newer head replaced this one while the review ran.
            self._pending.pop(head_key, None)
            return None
        key = (head_key[0], head_key[1], sha)
        if any(job.key() == key and job.state in _ACTIVE for job in self._jobs):
            # The head's own cancelled run has not ended (`_go_back`); the
            # idle recovery queues it once it has.
            return None
        self._drop_superseded(key)
        if key in self._seen or any(job.key() == key for job in self._jobs):
            self._pending.pop(head_key, None)
            return None
        if replaced is None and self._max_remembered <= sum(
            1 for job in self._jobs if job.state in _ACTIVE
        ):
            # The slot this job freed is already taken. The pending
            # head stays recorded; the idle recovery retries it.
            return None
        event = PrEvent(
            head_key[0],
            head_key[1],
            sha,
            delta_from=finished.head_sha if succeeded else "",
        )
        self._pending.pop(head_key, None)
        asked = replaced.requested_reviewer if replaced is not None else ""
        self._jobs.append(Job(event, JobState.QUEUED, requested_reviewer=asked))
        return _TakePlan(event, pending)

    def _give_way(self, job: Job) -> _TakePlan | None:
        """A review that has to start over gives way to the head a push
        left waiting (#1468): it was held back only so that the running
        review could finish, and running the old commit from the start
        pays for a review nobody needs. The old job is superseded and the
        waiting head queued as a full review, in memory -- the lock is
        held and the caller saves. None when no current head waits, and
        the job is as it was."""
        state = job.state
        job.state = JobState.SUPERSEDED
        plan = self._take_plan(job.key()[:2], job.event, False, replaced=job)
        if plan is None:
            job.state = state
        else:
            job.superseded = True
            job.cancel.set()
        return plan

    def attach_requested_reviewer(
        self, event: PrEvent, requested_reviewer: str
    ) -> tuple[str, str]:
        """Attach the pending review-request identity to the still-active
        job of this head (#1052), under one lock and one save, and say
        what happened: ``(attached, "")`` when an active job took it;
        ``(conflict, held)`` when the job already carries a different
        identity -- the job's post removes the one it carries, so an
        overwrite would trade a surviving pin for another silently, and
        the refused identity is the caller's to name on the telemetry
        beside the one that was kept; ``(none, "")`` when no active job
        carries the key -- the head is settled, failed or pending -- or
        when the job is inside its send. There the attach coordinates
        with the send's own final read (`begin_cleanup`): before that
        read, the attach lands and the in-flight send removes the pin;
        after it, the decision is closed and the attach is refused into
        the remover. After a served review the remover's ledger gate
        -- the head was just posted -- removes the pin the refused
        request left, so the pin does not outlive the review that
        served it. After a refused send (#1087) the ledger does not
        carry the head, and the remover records the pin as kept. A
        re-request of the
        identity the job already carries attaches cleanly: it is the
        same request delivered twice."""
        with self._cv:
            for job in self._jobs:
                if (
                    job.key() == (event.repo, event.pr_number, event.head_sha)
                    and job.state in _ACTIVE
                    and not job.superseded
                ):
                    if job.cleanup_decided:
                        return "none", ""
                    if (
                        job.requested_reviewer
                        and job.requested_reviewer.lower() != requested_reviewer.lower()
                    ):
                        return "conflict", job.requested_reviewer
                    previous = job.requested_reviewer
                    job.requested_reviewer = requested_reviewer
                    try:
                        self._save()
                    except Exception:
                        job.requested_reviewer = previous
                        raise
                    self._cv.notify()
                    return "attached", ""
            return "none", ""

    def begin_cleanup(self, job: Job) -> str:
        """The send's final read of the pending-review identity (#1052),
        taken under the queue lock together with the decision that the
        read is final: an attach landing before this call is honored by
        the send, an attach landing after it is refused into the
        remover. A served review's send removes the identity it read,
        and the remover's ledger gate -- the head was just posted --
        removes the pin a refused request left. A refused send (#1087)
        takes the same read and removes nothing: it records the pin as
        kept, and so does the remover, whose ledger does not carry the
        head. The mark is
        in-memory only: a restart forgets it, and the already-posted
        retry re-decides, which is what heals a crash between the read
        and the removal."""
        with self._cv:
            job.cleanup_decided = True
            return job.requested_reviewer

    def settle(
        self, job: Job, state: JobState, *, covered: bool = True
    ) -> tuple[JobState, PrEvent | None]:
        """The terminal state stored and the pull request's pending head
        taken, under one lock and one save (round-2 review of #747,
        R2-F4).

        `covered` is the finished review's own coverage flag (the
        worker passes its report's): a review that finished but did not
        read every changed file cannot stand in for the files it never
        read, so its follow-up is queued as an ordinary full review of
        the pull request, not as a delta on top of it -- the delta's
        narrowing would leave exactly those files to no review at all
        (round-5 review of #748). The default is the caller's assertion;
        the worker always passes the report's flag.

        As separate lock acquisitions -- ``finish``, then
        ``take_pending`` -- two windows opened: an idle recovery pass
        between them saw no active job and installed the pending head as
        a plain review before the delta base was set, costing the
        follow-up its delta; and a process death between the two saves
        stranded a head whose redelivery is refused. Here the supersede
        coercion, the pending checks, the follow-up install and the
        queue-file save are one step, and the rollback puts both sides
        back when the save fails. The follow-up event, when one was
        queued, comes back for the caller's telemetry."""
        with self._cv:
            if job.superseded and state is not JobState.SUPERSEDED:
                state = JobState.SUPERSEDED
            previous = job.state
            job.state = state
            head_key = (job.event.repo, job.event.pr_number)
            plan = (
                self._take_plan(head_key, job.event, state is JobState.DONE and covered)
                if state in {JobState.DONE, JobState.FAILED}
                else None
            )
            try:
                self._save()
            except Exception:
                job.state = previous
                if plan is not None:
                    self._jobs.pop()
                    self._pending[head_key] = plan.backup
                raise
            self._cv.notify_all()
            return state, plan.event if plan is not None else None

    def recover_pending(self) -> tuple[PrEvent, ...]:
        """Queue every pending head whose pull request has no active job
        (round-1 review of #747, F7).

        A kept head can be stranded: the process can die between the
        review's ``finish`` persisting and ``take_pending`` running, the
        materializing save can fail (the pending entry is put back and
        the error surfaces as a generic worker error), and ``take_pending``
        can leave it recorded on a full queue. A redelivery of a stranded
        head is answered DUPLICATE by the pending check, so without this
        recovery the head is never reviewed. Each stranded head is
        installed as an ordinary review without a delta base -- what the
        stranded head should have built on is not knowable here, and a
        full review of the head is the safe shape -- and returned so the
        caller can log what was recovered. Called when the service boots
        and whenever a worker loop finds no queued work."""
        with self._cv:
            recovered: list[PrEvent] = []
            for head_key, (sha, at) in list(self._pending.items()):
                if any(
                    job.event.repo == head_key[0]
                    and job.event.pr_number == head_key[1]
                    and job.state in _ACTIVE
                    for job in self._jobs
                ):
                    continue
                current = self._heads.get(head_key)
                if current is None or current[0] != sha:
                    # A newer head took over while this one was held back
                    # (a cancel-decision push installed it): the pending
                    # record is stale, and installing it would review --
                    # and post for -- a head the pull request has moved
                    # past. Dropped, the way `take_pending` drops one
                    # (round-2 review of #747, R2-F4). Mutant: the check
                    # dropped, which posts a stale head's review.
                    self._pending.pop(head_key, None)
                    continue
                key = (head_key[0], head_key[1], sha)
                self._drop_superseded(key)
                if key in self._seen or any(job.key() == key for job in self._jobs):
                    self._pending.pop(head_key, None)
                    continue
                if sum(1 for job in self._jobs if job.state in _ACTIVE) >= (
                    self._max_remembered
                ):
                    break
                event = PrEvent(head_key[0], head_key[1], sha)
                self._pending.pop(head_key, None)
                self._jobs.append(Job(event, JobState.QUEUED))
                try:
                    self._save()
                except Exception:
                    self._jobs.pop()
                    self._pending[head_key] = (sha, at)
                    raise
                recovered.append(event)
            if recovered:
                self._cv.notify()
            return tuple(recovered)

    def _install(
        self,
        event: PrEvent,
        at: datetime | None,
        failed_job: Job | None,
        delta_from: str = "",
        requested_reviewer: str = "",
    ) -> tuple[Job, ...]:
        """Swap in ``event`` and save. A failed save puts the memory back.
        ``requested_reviewer`` is the pending review-request identity the
        triggering delivery named (#1052), recorded on the job so the
        post that serves this head can remove it."""
        head_key = (event.repo, event.pr_number)
        previous_head = self._heads.get(head_key)
        # A head held back earlier is not the pull request's any more.
        previous_pending = self._pending.pop(head_key, None)
        if failed_job is not None:
            self._jobs.remove(failed_job)
        touched: list[tuple[Job, JobState, bool, bool]] = []
        # A queued or pending job is stored SUPERSEDED here and never
        # returns to the worker, so the caller has to remove its run
        # directory. A running or posting job is only flagged; the
        # worker settles that one.
        settled: list[Job] = []
        for job in self._jobs:
            if job.event.repo != event.repo or job.event.pr_number != event.pr_number:
                continue
            if job.state not in _ACTIVE:
                continue
            touched.append((job, job.state, job.superseded, job.cancel.is_set()))
            job.superseded = True
            job.cancel.set()
            if job.state in {JobState.QUEUED, JobState.POST_PENDING}:
                settled.append(job)
                job.state = JobState.SUPERSEDED
        installed = replace(event, delta_from=delta_from or event.delta_from)
        self._jobs.append(
            Job(installed, JobState.QUEUED, requested_reviewer=requested_reviewer)
        )
        self._heads[head_key] = (event.head_sha, at)
        try:
            self._save()
        except Exception:
            self._jobs.pop()
            if failed_job is not None:
                self._jobs.append(failed_job)
            for job, state, superseded, cancelled in touched:
                job.state = state
                job.superseded = superseded
                if cancelled:
                    job.cancel.set()
                else:
                    job.cancel.clear()
            if previous_head is None:
                self._heads.pop(head_key, None)
            else:
                self._heads[head_key] = previous_head
            if previous_pending is not None:
                self._pending[head_key] = previous_pending
            raise
        return tuple(settled)

    def _retry_of_failed_head(self, event: PrEvent, at: datetime | None) -> bool:
        """The current head's only record was a failure that has already
        been trimmed. A redelivery of that same SHA is a new attempt.
        ``at`` is unused: the delivery may carry the same timestamp."""
        del at
        current = self._heads.get((event.repo, event.pr_number))
        if current is None or current[0] != event.head_sha:
            return False
        key = (event.repo, event.pr_number, event.head_sha)
        return key not in self._seen and all(job.key() != key for job in self._jobs)

    def _newer_than_current(self, event: PrEvent, at: datetime | None) -> bool:
        current = self._heads.get((event.repo, event.pr_number))
        if current is None:
            return True
        _sha, current_at = current
        if at is None:
            return False
        if current_at is None:
            return True
        if at > current_at:
            return True
        # Two pushes in one second share a timestamp. The different SHA
        # is the newer delivery; dropping it would leave the old head.
        return at == current_at and event.head_sha != _sha

    def claim(self) -> Job | None:
        with self._cv:
            return self._claim(JobState.QUEUED, JobState.RUNNING)

    def claim_post(
        self, now: float, *, stop: threading.Event | None = None
    ) -> Job | None:
        with self._cv:
            if stop is not None and stop.is_set():
                return None
            if time.monotonic() < self._save_retry_at:
                return None
            for job in self._jobs:
                if (
                    job.state is JobState.POST_PENDING
                    and not job.superseded
                    and job.retry_at <= now
                ):
                    job.state = JobState.POSTING
                    try:
                        self._save()
                    except Exception:
                        job.state = JobState.POST_PENDING
                        raise
                    return job
            return None

    def cancel_active(self) -> None:
        with self._cv:
            for job in self._jobs:
                if job.state in {JobState.RUNNING, JobState.POSTING}:
                    job.cancel.set()

    def wait_for_work(
        self,
        timeout: float,
        stop: threading.Event,
        now: float,
        *,
        posts: bool = True,
    ) -> None:
        with self._cv:
            delay = self._delay(now, posts=posts)
            if stop.is_set() or delay == 0:
                return
            # A failed save names its own wait. Capping it at the poll
            # interval retries the claim every 0.2 s, which is the loop
            # the backoff exists to stop.
            remaining = self._save_retry_at - time.monotonic()
            if remaining > 0:
                self._cv.wait(remaining)
                return
            self._cv.wait(timeout if delay is None else min(timeout, delay))

    def still_current(self, job: Job) -> bool:
        with self._cv:
            return (
                job.state in {JobState.RUNNING, JobState.POSTING} and not job.superseded
            )

    def marks(self, job: Job) -> tuple[bool, bool]:
        """Whether the job is superseded, and whether it is cancelled, read
        together under the lock. A new head marks the running job before it
        saves and takes both marks back when that save fails; read without
        the lock, such a mark would end a review nothing replaces."""
        with self._cv:
            return job.superseded, job.cancel.is_set()

    def head_change_candidate(
        self, event: PrEvent, *, at: datetime | None = None, request_id: int = 0
    ) -> Job | None:
        """The review a keep-or-cancel decision would be made about
        (#702): the pull request's running or posting job, when this
        delivery is a newer head for it. None when nothing is running,
        when the delivery is a duplicate or stale against the accepted
        heads, or when the job was already superseded -- a delivery in
        any of those shapes takes the ordinary enqueue path, which is
        the cancel policy's whole path. A known head the pull request went
        back to is a newer head here too (#1469), except where a failed
        review or a comment's re-review of it is to start now."""
        with self._cv:
            key = (event.repo, event.pr_number, event.head_sha)
            if key in self._seen or any(job.key() == key for job in self._jobs):
                if (
                    not self._returned(event, at, request_id)
                    or self._failed(key)
                    or (request_id and self._finished(key))
                ):
                    return None
            elif not self._newer_than_current(event, at):
                return None
            for job in self._jobs:
                if (
                    job.event.repo == event.repo
                    and job.event.pr_number == event.pr_number
                    and job.key() != key
                    and job.state in {JobState.RUNNING, JobState.POSTING}
                    and not job.superseded
                ):
                    return job
            return None

    def pending_heads(self) -> tuple[tuple[str, int, str], ...]:
        """Every head currently held back, as ``(repo, pr, sha)`` triples.

        The diagnostic view of ``_pending``, read by the service's boot
        log, so an operator can see a kept head that is waiting; the
        queue's own paths use the internal record."""
        with self._cv:
            return tuple(
                (repo, pr, sha) for (repo, pr), (sha, _at) in self._pending.items()
            )

    def ended(self) -> tuple[Job, ...]:
        """The jobs whose review is over, whichever way."""
        with self._cv:
            return tuple(job for job in self._jobs if job.state not in _ACTIVE)

    def begin_post(self, job: Job) -> bool:
        """True only when this job may be sent. A running job becomes
        POSTING under the lock, so a supersede that lands before this
        returns is not sent. A post GitHub has already accepted cannot
        be recalled."""
        with self._cv:
            if job.superseded or job.cancel.is_set():
                return False
            if job.state not in {JobState.RUNNING, JobState.POSTING}:
                return False
            if job.state is JobState.RUNNING:
                job.state = JobState.POSTING
                try:
                    self._save()
                except Exception:
                    job.state = JobState.RUNNING
                    raise
            return True

    def finish(self, job: Job, state: JobState) -> JobState:
        """The single terminal-state step a settling review composes with
        its follow-up install (`settle`): production never calls this
        directly, the tests drive it on its own. The state actually
        stored; a job that was superseded is stored
        as superseded even when the caller asked for a success."""
        with self._cv:
            if job.superseded and state is not JobState.SUPERSEDED:
                state = JobState.SUPERSEDED
            previous = job.state
            job.state = state
            try:
                self._save()
            except Exception:
                job.state = previous
                raise
            self._cv.notify_all()
            return state

    def release_claim(self, job: Job) -> JobState | None:
        """``stop()`` landed after this job was claimed and before it ran.
        Put it back to ``queued`` so a later pass can claim it. Returns
        the state stored, or None when this job was not running. A
        superseded job is stored as superseded, and the caller removes
        its run directory. So is one that would start over while a newer
        head waits: that head is queued in its place (`_give_way`)."""
        with self._cv:
            if job.state is not JobState.RUNNING:
                return None
            # A newer head already replaced this one. Putting it back to
            # queued would leave a job claim() never takes, and it would
            # hold an active slot until the process is wiped.
            was_set = job.cancel.is_set()
            plan = None if job.superseded else self._give_way(job)
            target = JobState.SUPERSEDED if job.superseded else JobState.QUEUED
            job.state = target
            if target is JobState.QUEUED:
                job.cancel.clear()
            try:
                self._save()
            except Exception:
                job.state = JobState.RUNNING
                if plan is not None:
                    self._jobs.pop()
                    self._pending[job.key()[:2]] = plan.backup
                    job.superseded = False
                if was_set:
                    job.cancel.set()
                else:
                    job.cancel.clear()
                raise
            return target

    def pause_post(self, job: Job) -> JobState | None:
        """Stop landed after the post was claimed and before it was sent.
        Returns the state stored, or None when this job was not posting.
        A pending job keeps its draft. A superseded job is stored as
        superseded, and the caller removes its run directory. Leaving it
        pending would hold an active slot that ``claim_post`` never takes."""
        with self._cv:
            if job.state is not JobState.POSTING:
                return None
            target = JobState.SUPERSEDED if job.superseded else JobState.POST_PENDING
            previous = job.state
            job.state = target
            was_set = job.cancel.is_set()
            if target is JobState.POST_PENDING:
                job.cancel.clear()
            try:
                self._save()
            except Exception:
                job.state = previous
                if was_set:
                    job.cancel.set()
                elif target is JobState.POST_PENDING:
                    job.cancel.clear()
                raise
            return target

    def wake(self) -> None:
        with self._cv:
            self._cv.notify_all()

    def states(self) -> tuple[tuple[str, JobState], ...]:
        with self._cv:
            return tuple((job.event.head_sha, job.state) for job in self._jobs)

    def _claim(self, source: JobState, dest: JobState) -> Job | None:
        if time.monotonic() < self._save_retry_at:
            return None
        for job in self._jobs:
            if job.state is source and not job.superseded:
                job.state = dest
                try:
                    self._save()
                except Exception as exc:
                    job.state = source
                    exc.event = job.event  # type: ignore[attr-defined]
                    raise
                return job
        return None

    def saves_ok(self) -> bool:
        """False after a queue save failed, until a later save works.
        ``/health`` uses this so a full disk is not reported as healthy."""
        return self._saves_ok

    def retry_save(self) -> None:
        """Save again once the backoff after a failed save is over. The
        change that failed was rolled back, so its own caller retries it;
        this only finds out that the store works again. Without it a queue
        with nothing to claim never saves, and ``/health`` stays at 503
        after the store has recovered (issue #1472). A save that fails
        again raises nothing: ``/health`` says it already, and one log line
        a second would go to a volume that may be the full one."""
        with self._cv:
            if not self._saves_ok and time.monotonic() >= self._save_retry_at:
                with contextlib.suppress(OSError, QueueError):
                    self._save()

    def _delay(self, now: float, *, posts: bool = True) -> float | None:
        save_wait = self._save_retry_at - time.monotonic()
        if save_wait > 0:
            return save_wait
        return self._work_delay(now, posts=posts)

    def _work_delay(self, now: float, *, posts: bool = True) -> float | None:
        if any(
            job.state is JobState.QUEUED and not job.superseded for job in self._jobs
        ):
            return 0.0
        if not posts:
            return None
        waiting = [
            job.retry_at - now
            for job in self._jobs
            if job.state is JobState.POST_PENDING and not job.superseded
        ]
        if not waiting:
            return None
        return max(0.0, min(waiting))

    def _save(self) -> None:
        untrimmed = list(self._jobs), list(self._seen_order), set(self._seen)
        self._trim()
        try:
            self._store.write(
                {
                    "jobs": [job.as_dict() for job in self._jobs],
                    "seen": [_key_text(key) for key in self._seen_order],
                    "heads": [
                        _head_record(key, sha, at)
                        for key, (sha, at) in self._heads.items()
                    ],
                    "pending": [
                        _head_record(key, sha, at)
                        for key, (sha, at) in self._pending.items()
                    ],
                    "reruns": [
                        {"repo": repo, "pr": pr, "comment": comment}
                        for (repo, pr), comment in self._reruns.items()
                    ],
                }
            )
        except Exception:
            # The callers roll their own change back. The trim is this
            # method's: a job it dropped may be the one whose settle failed.
            self._jobs, self._seen_order, self._seen = untrimmed
            self._saves_ok = False
            self._save_retry_at = time.monotonic() + SAVE_BACKOFF_S
            raise
        self._saves_ok = True
        self._save_retry_at = 0.0

    def _trim(self) -> None:
        terminal = [
            job
            for job in self._jobs
            if job.state in {JobState.DONE, JobState.FAILED, JobState.SUPERSEDED}
        ]
        overflow = len(self._jobs) - self._max_remembered
        for job in terminal[: max(0, overflow)]:
            # A failure is not a duplicate. Remembering it would block the
            # only retry GitHub can still deliver. A superseded head was
            # never reviewed, and the accepted head's time refuses a replay.
            if job.state is JobState.DONE:
                self._remember(job.key())
            self._jobs.remove(job)
        while len(self._seen_order) > self._max_seen:
            dropped = self._drop_oldest_seen()
            if not dropped:
                break

    def _drop_oldest_seen(self) -> bool:
        """Drop the oldest key that is not a PR's current head. A current
        head stays, so a replay of the commit already accepted for that
        PR remains a duplicate. Returns false when every remembered key
        is a current head."""
        for index, key in enumerate(self._seen_order):
            current = self._heads.get((key[0], key[1]))
            if current is not None and current[0] == key[2]:
                continue
            self._seen.discard(self._seen_order.pop(index))
            return True
        return False

    def _remember(self, key: tuple[str, int, str]) -> None:
        if key in self._seen:
            return
        self._seen.add(key)
        self._seen_order.append(key)


class QueueStore(Protocol):
    """Where the queue document lives. ``read`` returns the parsed
    document, or None when no queue was ever saved; ``write`` replaces it
    whole. ``where`` names the store in error messages and never holds a
    secret. The Board calls both under its own lock."""

    where: str

    def read(self) -> object | None: ...

    def write(self, doc: dict[str, object]) -> None: ...


class FileStore:
    """The queue as one JSON file, rewritten with ``os.replace`` and an
    fsync, mode 0600 (the only store before D1225)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.where = str(path)

    def read(self) -> object | None:
        if not self.path.exists():
            return None
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise QueueError(f"cannot read the review queue {self.path}") from exc
        if doc is None:
            # A file holding `null` is not a missing queue: refuse it, as
            # the loader did before the store split.
            raise QueueError(f"review queue {self.path} has no jobs list")
        return doc

    def write(self, doc: dict[str, object]) -> None:
        path = self.path
        make_private_dirs(path.parent)
        tmp = path.with_name(path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(doc, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def _load(
    raw: object,
    path: str,
) -> tuple[
    list[Job],
    list[tuple[str, int, str]],
    dict[tuple[str, int], tuple[str, datetime | None]],
    dict[tuple[str, int], tuple[str, datetime | None]],
    dict[tuple[str, int], int],
]:
    jobs = raw.get("jobs") if isinstance(raw, dict) else None
    if not isinstance(jobs, list):
        raise QueueError(f"review queue {path} has no jobs list")
    loaded: list[Job] = []
    parsed = [_job(item, path) for item in jobs]
    # With several reviews running at once a death cannot be pinned on one
    # of them, so only a lone running job counts (D1359).
    lone_running = sum(job.state is JobState.RUNNING for job in parsed) == 1
    for job in parsed:
        if lone_running and job.state is JobState.RUNNING:
            job.interruptions += 1
        job.state = _RELOAD.get(job.state, job.state)
        if job.superseded and job.state in {JobState.QUEUED, JobState.POST_PENDING}:
            job.state = JobState.SUPERSEDED
        if job.superseded:
            job.cancel.set()
        loaded.append(job)
    seen = _seen(raw.get("seen") if isinstance(raw, dict) else None, path)
    heads = _heads(raw.get("heads") if isinstance(raw, dict) else None, loaded, path)
    pending_raw = raw.get("pending") if isinstance(raw, dict) else None
    pending = {} if pending_raw is None else _heads(pending_raw, loaded, path)
    reruns = _reruns(raw.get("reruns") if isinstance(raw, dict) else None, path)
    return loaded, seen, heads, pending, reruns


def _reruns(raw: object, path: str) -> dict[tuple[str, int], int]:
    """The last honoured `/atlas review` comment per pull request (#1112).
    A queue file written before this record existed has none."""
    if raw is None:
        return {}
    if not isinstance(raw, list):
        raise QueueError(f"review queue {path} holds a reruns list that is not a list")
    reruns: dict[tuple[str, int], int] = {}
    for item in raw:
        repo = item.get("repo") if isinstance(item, dict) else None
        pr = item.get("pr") if isinstance(item, dict) else None
        comment = item.get("comment") if isinstance(item, dict) else None
        if (
            not isinstance(repo, str)
            or isinstance(pr, bool)
            or not isinstance(pr, int)
            or isinstance(comment, bool)
            or not isinstance(comment, int)
            or comment < 1
        ):
            raise QueueError(f"review queue {path} holds a rerun that cannot be read")
        reruns[(repo, pr)] = comment
    return reruns


def _job(item: object, path: str) -> Job:
    if not isinstance(item, dict):
        raise QueueError(f"review queue {path} holds a non-object job")
    repo, pr, sha, state_raw = (
        item.get("repo"),
        item.get("pr"),
        item.get("sha"),
        item.get("state"),
    )
    if (
        not isinstance(repo, str)
        or isinstance(pr, bool)
        or not isinstance(pr, int)
        or not isinstance(sha, str)
        or not isinstance(state_raw, str)
    ):
        raise QueueError(f"review queue {path} holds a job that cannot be loaded")
    try:
        state = JobState(state_raw)
        event = PrEvent(
            repo,
            pr,
            sha,
            delta_from=item.get("delta_from", "") or "",
            rerun=item.get("rerun", 0),
        )
    except (InvalidEventError, ValueError) as exc:
        raise QueueError(
            f"review queue {path} holds a job that cannot be loaded"
        ) from exc
    superseded = item.get("superseded")
    if not isinstance(superseded, bool):
        raise QueueError(f"review queue {path} holds a job with no superseded flag")
    attempts = item.get("attempts", 0)
    retry_at = item.get("retry_at", 0)
    requested_reviewer = item.get("requested_reviewer", "")
    interruptions = item.get("interruptions", 0)
    if isinstance(interruptions, bool) or not isinstance(interruptions, int):
        raise QueueError(f"review queue {path} holds a job with a bad retry record")
    if (
        isinstance(attempts, bool)
        or not isinstance(attempts, int)
        or isinstance(retry_at, bool)
        or not isinstance(retry_at, (int, float))
    ):
        raise QueueError(f"review queue {path} holds a job with a bad retry record")
    if not isinstance(requested_reviewer, str):
        raise QueueError(
            f"review queue {path} holds a job with a bad requested-reviewer record"
        )
    return Job(
        event,
        state,
        superseded,
        attempts,
        float(retry_at),
        interruptions=interruptions,
        requested_reviewer=requested_reviewer,
    )


def _seen(raw: object, path: str) -> list[tuple[str, int, str]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise QueueError(f"review queue {path} holds a seen list that is not a list")
    keys: list[tuple[str, int, str]] = []
    for item in raw:
        key = _parse_key(item)
        if key is None:
            raise QueueError(
                f"review queue {path} holds a seen key that cannot be read"
            )
        keys.append(key)
    return keys


def _key_text(key: tuple[str, int, str]) -> str:
    return f"{key[0]}#{key[1]}#{key[2]}"


def _parse_key(item: object) -> tuple[str, int, str] | None:
    if not isinstance(item, str):
        return None
    repo, sep, rest = item.partition("#")
    pr, sep2, sha = rest.partition("#")
    if not sep or not sep2 or not (pr.isascii() and pr.isdigit()):
        return None
    try:
        event = PrEvent(repo, int(pr), sha)
    except InvalidEventError:
        return None
    return event.repo, event.pr_number, event.head_sha


def _head_record(
    key: tuple[str, int], sha: str, at: datetime | None
) -> dict[str, object]:
    return {
        "repo": key[0],
        "pr": key[1],
        "sha": sha,
        "at": None if at is None else at.isoformat(),
    }


def _heads(
    raw: object, jobs: list[Job], path: str
) -> dict[tuple[str, int], tuple[str, datetime | None]]:
    if raw is None:
        return _inferred_heads(jobs)
    if not isinstance(raw, list):
        raise QueueError(f"review queue {path} holds a heads list that is not a list")
    heads: dict[tuple[str, int], tuple[str, datetime | None]] = {}
    for item in raw:
        parsed = _head(item, path)
        heads[(parsed[0], parsed[1])] = (parsed[2], parsed[3])
    return heads


def _head(item: object, path: str) -> tuple[str, int, str, datetime | None]:
    if not isinstance(item, dict):
        raise QueueError(f"review queue {path} holds a head that is not an object")
    try:
        event = PrEvent(
            repo=item.get("repo", ""),
            pr_number=item.get("pr", 0),
            head_sha=item.get("sha", ""),
        )
    except InvalidEventError as exc:
        raise QueueError(
            f"review queue {path} holds a head that cannot be read"
        ) from exc
    raw_at = item.get("at")
    if raw_at is None:
        return event.repo, event.pr_number, event.head_sha, None
    if not isinstance(raw_at, str):
        raise QueueError(f"review queue {path} holds a head time that is not text")
    try:
        parsed = datetime.fromisoformat(raw_at)
    except ValueError as exc:
        raise QueueError(
            f"review queue {path} holds a head time that is not a time"
        ) from exc
    if parsed.tzinfo is None:
        raise QueueError(f"review queue {path} holds a head time with no timezone")
    return event.repo, event.pr_number, event.head_sha, parsed


def _inferred_heads(
    jobs: list[Job],
) -> dict[tuple[str, int], tuple[str, datetime | None]]:
    heads: dict[tuple[str, int], tuple[str, datetime | None]] = {}
    for job in jobs:
        if job.state is JobState.SUPERSEDED or job.superseded:
            continue
        heads[(job.event.repo, job.event.pr_number)] = (job.event.head_sha, None)
    return heads
