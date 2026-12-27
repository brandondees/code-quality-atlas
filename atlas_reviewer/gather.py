# SPDX-License-Identifier: MIT
"""Gather CI evidence for one PR, labelled by commit SHA: check runs,
workflow runs, jobs, job logs and artifact contents. Controller-side; every
byte is untrusted.

Check runs are listed at the head SHA and at the PR's other commits, newest
first, up to `max_ci_commits` of them (D38), so a failure at an earlier
commit that was never re-run stays visible. Each item keeps the SHA GitHub
gave it; `classify` makes anything not at the head SHA stale, and stale
evidence is never a result for the head.

Workflow runs come from two listings: those at the head SHA, and those
under the head branch's name, of which only runs at one of this PR's own
commits are kept. A branch name is shared (a fork's `main`, a reused name,
the base repository's own pushes), so a run at any other commit is not
this PR's evidence; how many were set aside is noted. Runs at earlier
commits of the PR stay, labelled by their SHA, and only head-SHA evidence
can count as a current result (`classify`).

Jobs are listed for the head SHA's runs (within the run cap) and for
every run at up to `max_ci_commits` of the PR's other commits, newest
first -- the same commit list and cap the other commits' check-run
listing uses; a commit usually carries several runs, so the bound counts
commits, never runs.

Downloads (job logs, artifact ZIPs) happen for every job of every
ingested run that has a log to give -- the whole branch, failing jobs
first, within per-review count caps, each under a byte cap -- and for
artifacts at the head SHA. A job GitHub skipped never ran, so it holds
no log and is never fetched (it spends no cap slot and is no gap), and so
does a job cancelled at an earlier commit before it started; a job
still running has no log yet and is named "not finished" rather than
failed. Anything a cap or a page limit leaves unread is recorded twice:
as an `Omission` (listed in the draft) and, where it could have held
evidence, as `Missing` (UNKNOWN, never a pass). The one exception is a
passing (success or neutral) job's log left unread by the job-log cap: it
is one note, not an omission (D1322). That is a trade-off, not a proof
that the log is empty of signal: a job concludes `success` even when a
`continue-on-error` step failed or a command ended in `|| true`, and
those logs are the last ones the cap spends.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from atlas_reviewer.archive import ArchiveLimits, read_zip
from atlas_reviewer.domain import (
    Conclusion,
    EvidenceItem,
    Missing,
    Omission,
    PrEvent,
    SourceKey,
    SourceKind,
)
from atlas_reviewer.evidence import (
    ARTIFACT_EXCERPT_CHARS,
    DETAIL_CHARS,
    ArtifactRef,
    Job,
    PrCommit,
    WorkflowRun,
    artifact_contents_item,
    contents_key,
    in_history_order,
    job_log_item,
    parse_artifacts,
    parse_check_runs,
    parse_commit_entries,
    parse_jobs,
    parse_workflow_runs,
)
from atlas_reviewer.groups import Link
from atlas_reviewer.ports import (
    BoundaryError,
    GitHubReader,
    Json,
    KnownAbsentError,
    Listing,
    ResponseTooLargeError,
)
from atlas_reviewer.redact import Redactor

# "Lists a maximum of 250 commits for a pull request" (GitHub REST docs,
# "List commits on a pull request").
GITHUB_PR_COMMIT_LIMIT = 250
_FAILING = frozenset(
    {Conclusion.FAILURE, Conclusion.TIMED_OUT, Conclusion.ACTION_REQUIRED}
)
# A skipped job never ran its steps, so GitHub stores no log for it; a job
# that has not finished has no log yet. Fetching either could only 404, and
# neither 404 is lost evidence (issue #926): the skipped job is no gap at
# all, and the running one is "not finished", not a fetch failure.
_NO_LOG = frozenset({Conclusion.SKIPPED, Conclusion.PENDING})
# A job that passed: its unread log is a note, not an omission. Its log is
# also the last one the cap is spent on.
_BENIGN = frozenset({Conclusion.SUCCESS, Conclusion.NEUTRAL})


@dataclass(frozen=True)
class IngestConfig:
    max_runs: int = 5
    max_ci_commits: int = 20
    max_job_logs: int = 10
    max_log_bytes: int = 5 * 1024 * 1024
    max_artifacts: int = 5
    archive: ArchiveLimits = field(default_factory=ArchiveLimits)


@dataclass
class Collected:
    items: list[EvidenceItem] = field(default_factory=list)
    failures: list[Missing] = field(default_factory=list)
    omissions: list[Omission] = field(default_factory=list)
    # Logs the offline fixture names as expired for good: named in the CI
    # evidence block, never a failure or omission, so they do not hold
    # coverage (issue #1013). Only a fixture read fills it.
    accepted_gaps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    commits: list[PrCommit] = field(default_factory=list)

    def omit(
        self, source: str, limit: str, detail: str, key: SourceKey | None = None
    ) -> None:
        self.omissions.append(Omission(source, limit, detail))
        if key is not None:
            self.failures.append(Missing(key, f"not read: {limit} -- {detail}"))


@dataclass
class _Left:
    """Per-review download counts still unspent, shared by every run."""

    job_logs: int
    artifacts: int


@dataclass(frozen=True)
class _Ctx:
    event: PrEvent
    github: GitHubReader
    now: Callable[[], datetime]
    redactor: Redactor
    config: IngestConfig
    out: Collected
    left: _Left


COMMIT_STATUSES_NOTE = (
    "Commit statuses were not read. CI that reports through GitHub's "
    "commit-status API instead of check runs is not in this evidence, whatever "
    "its result."
)
"""A note, not an omission (#1481): the reviewer never reads that API, so an
omission would hold every review at COMMENT."""


def gather_ci(
    event: PrEvent,
    head_ref: str | None,
    github: GitHubReader,
    now: Callable[[], datetime],
    redactor: Redactor,
    config: IngestConfig,
    out: Collected,
    artifacts: bool = True,
) -> None:
    """`head_ref` is the pull request's head branch name, the listing the
    branch's own workflow runs are read under; None skips that listing
    (the caller could not resolve the branch name -- the head SHA's runs
    still arrive). `artifacts` gates the artifact listing and downloads.
    The agentic CI block passes False -- the lifted-context decision names
    the logs, not the ZIPs, and a skipped archive entry there would be an
    omission that holds the whole review at COMMENT for evidence no lens
    asked for; the one-shot path keeps the default."""
    out.notes.append(COMMIT_STATUSES_NOTE)
    left = _Left(config.max_job_logs, config.max_artifacts)
    ctx = _Ctx(event, github, now, redactor, config, out, left)
    repo, sha = event.repo, event.head_sha
    checks = _listing(ctx, "check runs", lambda: github.list_check_runs(repo, sha))
    out.items.extend(
        _parse_each(
            ctx,
            SourceKind.CHECK_RUN,
            "check runs",
            checks,
            lambda e: parse_check_runs(e, now(), redactor),
        )
    )
    runs = _pr_runs(ctx, head_ref)
    out.items.extend(r.item for r in runs)
    _other_commit_checks(ctx)
    at_head = [r for r in runs if r.item.head_sha == sha]
    others_by_commit: dict[str, list[WorkflowRun]] = {}
    for run in runs:
        if run.item.head_sha != sha:
            others_by_commit.setdefault(run.item.head_sha, []).append(run)
    run_jobs: list[tuple[int, list[Job]]] = []
    for run in _capped(
        ctx,
        "workflow runs at the head SHA",
        at_head,
        config.max_runs,
        config.max_runs,
        lambda r: SourceKey(
            SourceKind.LISTING, f"(jobs of {r.item.provenance.key.name})"
        ),
    ):
        run_jobs.append((run.run_id, _gather_run(ctx, run, artifacts)))
    # The branch's earlier commits' runs get their jobs listed too: a
    # failure at an earlier commit that was never re-run has a log the
    # shared budget can spend on. The bound is D38's own -- the newest
    # `max_ci_commits` other COMMITS, the same list `_other_commit_checks`
    # caps -- applied to commits, never to runs, because one commit
    # usually carries several runs (one per workflow, push and
    # pull_request duplicates, re-run attempts). Their artifact listings
    # are skipped: the artifact downloads stay head-only, so a non-head
    # listing would only ever be discarded.
    for commit in _capped(
        ctx,
        "other commits' workflow runs",
        [c.sha for c in reversed(ctx.out.commits) if c.sha != sha],
        ctx.config.max_ci_commits,
        ctx.config.max_ci_commits,
        _commit_jobs_key,
    ):
        for run in others_by_commit.get(commit, ()):
            run_jobs.append((run.run_id, _gather_run(ctx, run, False)))
    # One shared log budget, spent once against the whole branch ordered
    # failing-first: a per-run pass would let an earlier-visited run's
    # passing jobs crowd a later run's failing job out of the cap.
    _gather_job_logs(ctx, _branch_log_order(run_jobs))


def _commit_jobs_key(sha: str) -> SourceKey:
    return SourceKey(SourceKind.LISTING, f"(jobs at {sha[:12]})")


def _runs(
    ctx: _Ctx, what: str, fetch: Callable[[], Listing]
) -> tuple[WorkflowRun, ...]:
    return _parse_each(
        ctx,
        SourceKind.WORKFLOW_RUN,
        what,
        _listing(ctx, what, fetch),
        lambda e: parse_workflow_runs(e, ctx.now(), ctx.redactor),
    )


def _pr_runs(ctx: _Ctx, head_ref: str | None) -> list[WorkflowRun]:
    repo, sha = ctx.event.repo, ctx.event.head_sha
    at_head = _runs(
        ctx,
        "head-SHA workflow runs",
        lambda: ctx.github.list_workflow_runs_at(repo, sha),
    )
    commits = {sha, *(c.sha for c in _pr_commits(ctx))}
    on_branch = (
        _runs(ctx, "workflow runs", lambda: ctx.github.list_workflow_runs(repo, head_ref))
        if head_ref is not None
        else ()
    )  # fmt: skip
    outside = [r for r in on_branch if r.item.head_sha not in commits]
    if outside:
        ctx.out.notes.append(
            f"{len(outside)} workflow run(s) listed under this PR's head branch "
            "name were at commits that are not in this PR and were not used."
        )
    runs: dict[int, WorkflowRun] = {}
    for run in (*at_head, *on_branch):
        if run.item.head_sha in commits:
            runs.setdefault(run.run_id, run)
    return list(runs.values())


def _utc_now() -> datetime:
    """A commits-only read never timestamps evidence, but `_Ctx` carries the
    clock its evidence-parsing siblings share."""
    return datetime.now(UTC)


def pr_commits(
    event: PrEvent, github: GitHubReader, out: Collected
) -> tuple[PrCommit, ...]:
    """This PR's commits, oldest first in history order, for a caller that
    builds the conversation block outside the CI gather (D52's agentic
    first turn). The fetch, parse and cap bookkeeping is `_pr_commits`';
    the config and download budgets it carries are not touched by a
    commits-only listing."""
    ctx = _Ctx(event, github, _utc_now, Redactor(), IngestConfig(), out, _Left(0, 0))
    return _pr_commits(ctx)


def _pr_commits(ctx: _Ctx) -> tuple[PrCommit, ...]:
    """This PR's commits. A failed or cut-off listing leaves out the runs
    at commits it did not return, which only drops evidence from other
    commits; the failure itself is recorded."""
    what = "commits of this PR"
    commits = in_history_order(
        _parse_each(
            ctx,
            SourceKind.LISTING,
            what,
            _listing(
                ctx,
                what,
                lambda: ctx.github.list_pull_commits(
                    ctx.event.repo, ctx.event.pr_number
                ),
            ),
            parse_commit_entries,
        )
    )
    ctx.out.commits.extend(commits)
    if len(commits) >= GITHUB_PR_COMMIT_LIMIT:
        ctx.out.notes.append(
            f"GitHub lists at most {GITHUB_PR_COMMIT_LIMIT} commits of a pull "
            "request, and this one listed that many: other commits, and their CI "
            "evidence, may be missing."
        )
    return commits


def _other_commit_checks(ctx: _Ctx) -> None:
    """Check runs at the PR's other commits, newest first in history order
    (`_pr_commits` orders them by parents and committer date, not by how
    GitHub lists them). Commits past the cap are omissions, and their check
    runs are UNKNOWN, not read."""
    others = [c.sha for c in reversed(ctx.out.commits) if c.sha != ctx.event.head_sha]
    cap = ctx.config.max_ci_commits
    seen = {i.provenance.source_id for i in ctx.out.items}
    for sha in _capped(
        ctx, "check runs at other commits", others, cap, cap, _commit_key
    ):
        found = _commit_check_runs(ctx, sha)
        ctx.out.items.extend(i for i in found if i.provenance.source_id not in seen)
        seen.update(i.provenance.source_id for i in found)


def _commit_key(sha: str) -> SourceKey:
    return SourceKey(SourceKind.LISTING, f"(check runs at {sha[:12]})")


def _commit_check_runs(ctx: _Ctx, sha: str) -> tuple[EvidenceItem, ...]:
    what = f"check runs at {sha[:12]}"
    return _parse_each(
        ctx,
        SourceKind.CHECK_RUN,
        what,
        _listing(ctx, what, lambda: ctx.github.list_check_runs(ctx.event.repo, sha)),
        lambda e: parse_check_runs(e, ctx.now(), ctx.redactor),
    )


def _attempt[T](out: Collected, key: SourceKey, fetch: Callable[[], T]) -> T | None:
    try:
        return fetch()
    except BoundaryError as exc:
        out.failures.append(Missing(key, f"could not fetch: {exc}"))
        return None


def _listing(ctx: _Ctx, what: str, fetch: Callable[[], Listing]) -> tuple[Json, ...]:
    listing = _attempt(ctx.out, SourceKey(SourceKind.LISTING, f"(all {what})"), fetch)
    if listing is None:
        return ()
    if listing.truncated:
        ctx.out.omit(
            what,
            f"page cap ({listing.pages_read} pages)",
            "further pages exist and were not read",
            SourceKey(SourceKind.LISTING, f"({what} beyond page {listing.pages_read})"),
        )
    return listing.items


def _parse_each[T](
    ctx: _Ctx,
    kind: SourceKind,
    what: str,
    entries: Sequence[Json],
    parse: Callable[[Sequence[Json]], tuple[T, ...]],
) -> tuple[T, ...]:
    """Parse entry by entry, so one malformed entry is UNKNOWN on its own
    rather than aborting the review and discarding the valid ones."""
    parsed: list[T] = []
    for i, entry in enumerate(entries):
        try:
            parsed.extend(parse([entry]))
        except BoundaryError as exc:
            key = SourceKey(kind, f"({what} entry {i})")
            ctx.out.failures.append(Missing(key, f"malformed: {exc}"))
    return tuple(parsed)


def _capped[T](
    ctx: _Ctx,
    what: str,
    found: Sequence[T],
    left: int,
    cap: int,
    key: Callable[[T], SourceKey],
) -> Sequence[T]:
    """The first `left` of `found`; each one past it is UNKNOWN."""
    skipped = found[max(left, 0) :]
    if skipped:
        limit = f"per-review cap of {cap}"
        ctx.out.omit(what, limit, f"{len(skipped)} of {len(found)} not ingested")
        ctx.out.failures.extend(Missing(key(s), f"not read: {limit}") for s in skipped)
    return found[: max(left, 0)]


def _gather_jobs(ctx: _Ctx, run: WorkflowRun) -> tuple[Job, ...]:
    repo, name = ctx.event.repo, run.item.provenance.key.name
    jobs = _parse_each(
        ctx,
        SourceKind.JOB,
        f"jobs of {name}",
        _listing(
            ctx,
            f"jobs of {name}",
            lambda: ctx.github.list_run_jobs(repo, run.run_id),
        ),
        lambda e: parse_jobs(e, run, ctx.now(), ctx.redactor),
    )
    ctx.out.items.extend(j.item for j in jobs)
    ctx.out.links.extend(_job_links(run, jobs))
    return jobs


def _gather_run(ctx: _Ctx, run: WorkflowRun, with_artifacts: bool = True) -> list[Job]:
    repo, name = ctx.event.repo, run.item.provenance.key.name
    jobs = _gather_jobs(ctx, run)
    if not with_artifacts:
        return list(jobs)
    artifacts = _parse_each(
        ctx,
        SourceKind.ARTIFACT,
        f"artifacts of {name}",
        _listing(
            ctx,
            f"artifacts of {name}",
            lambda: ctx.github.list_run_artifacts(repo, run.run_id),
        ),
        lambda e: parse_artifacts(e, ctx.now(), ctx.redactor),
    )
    ctx.out.items.extend(a.item for a in artifacts)
    _gather_artifacts(ctx, artifacts)
    return list(jobs)


def _branch_log_order(run_jobs: list[tuple[int, list[Job]]]) -> list[Job]:
    """The branch's jobs in the order the shared log budget is spent
    against: every run's jobs, newest run first, so `_gather_job_logs`'s
    stable failing-first sort ranks a later run's failing job ahead of an
    earlier run's passing one -- the cap is spent once across the whole
    branch, never per run."""
    ordered: list[Job] = []
    for _run_id, jobs in sorted(run_jobs, key=lambda pair: -pair[0]):
        ordered.extend(jobs)
    return ordered


def _job_links(run: WorkflowRun, jobs: tuple[Job, ...]) -> list[Link]:
    run_id = run.item.provenance.source_id
    links = []
    for job in jobs:
        job_id = job.item.provenance.source_id
        links.append(Link(run_id, job_id))
        if job.check_run_id is not None:
            links.append(Link(job_id, f"check_run:{job.check_run_id}"))
    return links


def _gather_job_logs(ctx: _Ctx, jobs: list[Job]) -> None:
    ordered = sorted(jobs, key=_log_rank)
    pending = [j for j in ordered if j.item.conclusion is Conclusion.PENDING]
    skipped = [j for j in ordered if j.item.conclusion is Conclusion.SKIPPED]
    for job in pending:
        ctx.out.omit(
            f"log of job:{job.job_id}",
            "not finished yet",
            "the job has not finished running, so GitHub holds no log for it yet",
        )
    if skipped:
        ctx.out.notes.append(
            f"{len(skipped)} skipped job(s) ran no steps: GitHub stores no log "
            "for a skipped job, so none was fetched and none is missing."
        )
    unstarted = [j for j in ordered if _cancelled_unstarted(ctx, j)]
    if unstarted:
        ctx.out.notes.append(
            f"{len(unstarted)} job(s) at earlier commits were cancelled before "
            "they started: GitHub stores no log for such a job, so none was "
            "fetched and none is missing."
        )
    fetchable = [
        j
        for j in ordered
        if j.item.conclusion not in _NO_LOG and not _cancelled_unstarted(ctx, j)
    ]
    # The cap is spent on failing jobs first and passing jobs last, so a
    # passing job never takes the slot of one that did not pass. A passing
    # job's conclusion is already in the evidence,
    # so those not ingested are a note, not an omission: a branch with
    # many green jobs would otherwise make every review incomplete
    # (D1322). This is a trade-off: a job can conclude `success` with a
    # `continue-on-error` step or an `|| true` command that failed, and
    # that log goes unread. A failing, cancelled or unknown job left
    # unread stays an omission.
    room = max(ctx.left.job_logs, 0)
    benign = [j for j in fetchable[room:] if j.item.conclusion in _BENIGN]
    benign_ids = {id(j) for j in benign}
    counted = [j for j in fetchable if id(j) not in benign_ids]
    taken = _capped(ctx, "job logs", counted, room, ctx.config.max_job_logs, _log_key)
    if benign:
        ctx.out.notes.append(
            f"{len(benign)} passing job log(s) were not read (per-review cap of "
            f"{ctx.config.max_job_logs}): each job's conclusion is in the "
            "evidence above, and failing jobs are read first."
        )
    ctx.left.job_logs -= len(taken)
    for job in taken:
        _gather_job_log(ctx, job)


def _log_rank(job: Job) -> int:
    """The order the log cap is spent in: failing jobs, then every job that
    neither failed nor passed (its unread log is a gap), then passing ones."""
    if job.item.conclusion in _FAILING:
        return 0
    return 2 if job.item.conclusion in _BENIGN else 1


def _cancelled_unstarted(ctx: _Ctx, job: Job) -> bool:
    """A job cancelled while it was still queued, at a commit that is no
    longer the head: a newer push superseded it, and it wrote no log. At
    the head commit the same job is a gap, because there it means a check
    never ran on the code under review."""
    return (
        job.never_started
        and job.item.conclusion is Conclusion.CANCELLED
        and job.item.head_sha != ctx.event.head_sha
    )


def _log_key(job: Job) -> SourceKey:
    return SourceKey(SourceKind.WORKFLOW_LOG, job.item.provenance.key.name)


def _gather_job_log(ctx: _Ctx, job: Job) -> None:
    key = _log_key(job)
    limit = ctx.config.max_log_bytes
    try:
        raw = ctx.github.get_job_logs(ctx.event.repo, job.job_id, limit)
    except ResponseTooLargeError:
        ctx.out.omit(
            f"log of job:{job.job_id}",
            f"{limit}-byte download cap",
            "log too large",
            key,
        )
        return
    except KnownAbsentError:
        gap = (
            f"log of job:{job.job_id}: expired from GitHub, not restorable "
            "(named by the fixture's known-absent-logs.json)"
        )
        ctx.out.accepted_gaps.append(gap)
        # Also a note: notes reach the draft on every path and are part of
        # the snapshot digest, so the one-shot path and the evidence digest
        # see the gap too (round-1 review of #1013).
        ctx.out.notes.append(f"Accepted fixture gap: {gap}")
        return
    except BoundaryError as exc:
        ctx.out.failures.append(Missing(key, f"could not fetch: {exc}"))
        return
    log = job_log_item(job, raw, ctx.now(), ctx.redactor)
    ctx.out.items.append(log)
    ctx.out.links.append(Link(log.provenance.source_id, job.item.provenance.source_id))


def _gather_artifacts(ctx: _Ctx, artifacts: tuple[ArtifactRef, ...]) -> None:
    # Artifacts stay head-only: they are not the logs the lifted-context
    # decision names, an earlier commit's artifact is usually expired, and
    # the ZIP downloads are the gather's most expensive reads.
    live = [
        a for a in artifacts if a.item.head_sha == ctx.event.head_sha and not a.expired
    ]
    taken = _capped(
        ctx,
        "artifact downloads",
        live,
        ctx.left.artifacts,
        ctx.config.max_artifacts,
        contents_key,
    )
    ctx.left.artifacts -= len(taken)
    for ref in taken:
        _gather_artifact(ctx, ref)


def _gather_artifact(ctx: _Ctx, ref: ArtifactRef) -> None:
    source, key = f"artifact:{ref.artifact_id}", contents_key(ref)
    limit = ctx.config.archive.max_compressed_bytes
    cap = f"{limit}-byte compressed cap"
    if ref.size_in_bytes is not None and ref.size_in_bytes > limit:
        ctx.out.omit(
            source, cap, f"listed at {ref.size_in_bytes} bytes; not downloaded", key
        )
        return
    try:
        raw = ctx.github.download_artifact(ctx.event.repo, ref.artifact_id, limit)
    except ResponseTooLargeError:
        ctx.out.omit(source, cap, "download exceeded the cap", key)
        return
    except BoundaryError as exc:
        ctx.out.failures.append(Missing(key, f"could not fetch: {exc}"))
        return
    read = read_zip(raw, ctx.config.archive)
    if read.rejected is not None:
        ctx.out.omit(source, "archive rejected", read.rejected, key)
        return
    name = ref.item.provenance.key.name
    for i, skipped in enumerate(read.skipped):
        entry = SourceKey(SourceKind.ARTIFACT, f"{name} (skipped entry {i})")
        reason = ctx.redactor(skipped, DETAIL_CHARS).text
        ctx.out.omit(source, "archive entry skipped", reason, entry)
    if not read.members and read.skipped:
        ctx.out.failures.append(Missing(key, "not read: every archive entry skipped"))
        return
    contents = artifact_contents_item(ref, read, ctx.now(), ctx.redactor)
    ctx.out.items.append(contents)
    ctx.out.links.append(Link(contents.provenance.source_id, source))
    if (full := contents.detail.truncated_from) is not None:
        ctx.out.omit(
            contents.provenance.source_id,
            f"excerpt cap of {ARTIFACT_EXCERPT_CHARS} characters",
            f"{full} characters, {full - ARTIFACT_EXCERPT_CHARS} not read",
            SourceKey(SourceKind.ARTIFACT, f"{name} (contents past the excerpt cap)"),
        )
