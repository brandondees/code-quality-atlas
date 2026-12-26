# SPDX-License-Identifier: MIT
"""CI evidence gathering: page caps, per-review caps and download limits
each become an explicit omission, and whatever they left unread is UNKNOWN."""

import io
import shutil
import zipfile
from pathlib import Path

import pytest

from atlas_reviewer.archive import ArchiveLimits
from atlas_reviewer.classify import REASON_ONLY_OTHER_SHAS, classify, tally
from atlas_reviewer.domain import Missing, Outcome, PrEvent, SourceKind, outcome
from atlas_reviewer.gather import (
    COMMIT_STATUSES_NOTE,
    Collected,
    IngestConfig,
    gather_ci,
)
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.ports import (
    BoundaryError,
    Listing,
    NotFoundError,
    ResponseTooLargeError,
)
from atlas_reviewer.redact import Redactor

from .helpers import FIXTURE, HEAD, NOW, OLD, fake_token

EVENT = PrEvent("example-org/example-app", 42, HEAD)


def gather(github, **config):
    out = Collected()
    gather_ci(
        EVENT, "feature", github, lambda: NOW, Redactor(), IngestConfig(**config), out
    )
    return out


def calls(github, name):
    return [c for c in github.calls if c[0] == name]


def missing_reasons(out):
    return {f.key.name: f.reason for f in out.failures}


def test_fixture_ingests_jobs_logs_and_artifact_text_at_the_head_sha():
    gh = FixtureGitHub(FIXTURE)
    out = gather(gh)
    ids = {i.provenance.source_id for i in out.items}
    assert {
        "job:7001",
        "job:7002",
        "job_log:7001",
        "job_log:7002",
        "artifact:9001:zip",
    } <= ids
    contents = next(
        i for i in out.items if i.provenance.source_id == "artifact:9001:zip"
    )
    assert "calc.py       12      1    92%" in contents.detail.text
    assert "curl" not in contents.detail.text
    assert [(o.source, o.limit) for o in out.omissions] == [
        ("artifact:9001", "archive entry skipped")
    ]
    assert "upload.sh: file type not on the text allowlist" in out.omissions[0].detail
    evidence = classify(HEAD, out.items, failures=out.failures)
    assert tally(evidence, out.links).unread == 1
    # The branch's earlier runs' jobs are listed too now (the whole-branch
    # gather); the sample fixture carries their empty listings.
    assert calls(gh, "list_run_jobs") == [
        ("list_run_jobs", EVENT.repo, "5001"),
        ("list_run_jobs", EVENT.repo, "4001"),
        ("list_run_jobs", EVENT.repo, "4002"),
    ]


def test_page_cap_hit_is_an_omission_and_the_remainder_is_unknown():
    class Capped(FixtureGitHub):
        def list_check_runs(self, repo, sha):
            full = super().list_check_runs(repo, sha)
            return Listing(full.items, truncated=True, pages_read=10)

    out = gather(Capped(FIXTURE))
    omission = next(o for o in out.omissions if o.source == "check runs")
    assert omission.limit == "page cap (10 pages)"
    reason = missing_reasons(out)["(check runs beyond page 10)"]
    assert reason.startswith("not read: page cap (10 pages)")
    evidence = classify(HEAD, out.items, failures=out.failures)
    beyond = next(
        e for e in evidence if isinstance(e, Missing) and "beyond" in e.key.name
    )
    assert outcome(beyond) is Outcome.UNKNOWN


def test_job_logs_are_fetched_whatever_commit_they_ran_at_and_artifacts_stay_head_only():
    """The lifted-context decision (2026-11-26): the whole branch's logs,
    failing jobs first, within the count cap -- a failure at an earlier
    commit that was never re-run is exactly the log the review needs. The
    artifact downloads stay head-only: they are not the logs the decision
    names, and an earlier commit's artifact is usually expired."""

    class Mixed(FixtureGitHub):
        def list_run_jobs(self, repo, run_id):
            jobs = list(super().list_run_jobs(repo, run_id).items)
            if jobs:
                jobs.append({**jobs[0], "id": 7999, "head_sha": OLD})
            return Listing(tuple(jobs), False, 1)

        def list_run_artifacts(self, repo, run_id):
            arts = super().list_run_artifacts(repo, run_id).items
            if not arts:
                return Listing((), False, 1)
            (art,) = arts
            stale = {**art, "id": 9002, "workflow_run": {"id": 1, "head_sha": OLD}}
            expired = {**art, "id": 9003, "expired": True}
            return Listing((art, stale, expired), False, 1)

    gh = Mixed(FIXTURE)
    out = gather(gh)
    assert {c[2] for c in calls(gh, "get_job_logs")} == {"7001", "7002", "7999"}
    assert {c[2] for c in calls(gh, "download_artifact")} == {"9001"}
    assert {c[2] for c in calls(gh, "list_run_jobs")} == {"5001", "4001", "4002"}
    # The stale job's own log is absent from the fixture, so the download
    # is a named UNKNOWN failure, never a silent skip.
    assert any("7999" in f.reason for f in out.failures)


def test_the_evidence_says_that_commit_statuses_were_not_read():
    """#1481: a red status from Jenkins or another commit-status service left
    no trace, so the CI evidence read as complete. It is a note: as an
    omission it would hold every review at COMMENT."""
    out = gather(FixtureGitHub(FIXTURE))
    assert [n for n in out.notes if "Commit statuses were not read" in n] == [
        COMMIT_STATUSES_NOTE
    ]
    assert not [o for o in out.omissions if "status" in f"{o.source} {o.detail}"]


def test_job_log_cap_reads_failing_jobs_first_and_notes_the_rest():
    gh = FixtureGitHub(FIXTURE)
    out = gather(gh, max_job_logs=1)
    assert [c[2] for c in calls(gh, "get_job_logs")] == ["7001"]
    # The one left unread passed, so it is a note and not a coverage gap.
    assert not [o for o in out.omissions if o.source == "job logs"]
    assert any("1 passing job log(s) were not read" in n for n in out.notes)


def test_a_failing_job_left_unread_by_the_cap_is_still_an_omission():
    gh = FixtureGitHub(FIXTURE)
    out = gather(gh, max_job_logs=0)
    assert calls(gh, "get_job_logs") == []
    cap = next(o for o in out.omissions if o.source == "job logs")
    # Only the failing job counts; the passing one is the note.
    assert (cap.limit, cap.detail) == ("per-review cap of 0", "1 of 1 not ingested")
    assert any("1 passing job log(s) were not read" in n for n in out.notes)


@pytest.mark.parametrize(
    ("conclusion", "is_note"),
    [
        ("success", True),
        ("neutral", True),
        ("cancelled", False),
        ("stale", False),
        ("failure", False),
    ],
)
def test_only_a_passing_job_left_unread_by_the_cap_is_a_note(conclusion, is_note):
    class Rewritten(FixtureGitHub):
        def list_run_jobs(self, repo, run_id):
            jobs = [
                {**j, "conclusion": conclusion} if j["id"] == 7002 else j
                for j in super().list_run_jobs(repo, run_id).items
            ]
            return Listing(tuple(jobs), False, 1)

    out = gather(Rewritten(FIXTURE), max_job_logs=1)
    caps = [o for o in out.omissions if o.source == "job logs"]
    noted = any("passing job log(s) were not read" in n for n in out.notes)
    if is_note:
        assert noted and not caps
    else:
        # With the cap at 1, the log left unread is not a passing job's.
        assert caps and not noted


def test_failing_jobs_first_across_the_whole_branch(tmp_path):
    """The shared log budget is spent once against the whole branch,
    failing first: an earlier-visited run's passing job must not crowd a
    later run's failing job out of the cap (the round-1 advisory on
    #858), and an earlier commit's run gets its jobs listed at all --
    which is what puts its failing job's log in reach (revert-check: the
    per-run pass, or a head-runs-only loop, fetches the passing job
    instead)."""
    other_run = {
        "id": 4002,
        "name": "ci",
        "head_sha": OLD,
        "status": "completed",
        "conclusion": "failure",
        "event": "pull_request",
        "run_attempt": 1,
        "path": ".github/workflows/ci.yml",
    }

    class TwoRuns(FixtureGitHub):
        def list_workflow_runs(self, repo, branch):
            runs = list(super().list_workflow_runs(repo, branch).items)
            return Listing((*runs, other_run), False, 1)

        def list_run_jobs(self, repo, run_id):
            self.calls.append(("list_run_jobs", repo, str(run_id)))
            if run_id == 4002:
                return Listing(
                    (
                        {
                            "id": 7998,
                            "name": "gate",
                            "head_sha": OLD,
                            "status": "completed",
                            "conclusion": "failure",
                        },
                    ),
                    False,
                    1,
                )
            if run_id == 5001:
                # The head run's only job passed: under a per-run pass it
                # is visited first and eats the cap.
                return Listing(
                    (
                        {
                            "id": 7002,
                            "name": "gate",
                            "head_sha": HEAD,
                            "status": "completed",
                            "conclusion": "success",
                        },
                    ),
                    False,
                    1,
                )
            return Listing((), False, 1)

        def get_job_logs(self, repo, job_id, max_bytes):
            self.calls.append(("get_job_logs", repo, str(job_id)))
            if job_id == 7998:
                return b"the old failure"
            return super().get_job_logs(repo, job_id, max_bytes)

        def list_run_artifacts(self, repo, run_id):
            self.calls.append(("list_run_artifacts", repo, str(run_id)))
            return Listing((), False, 1)

    gh = TwoRuns(FIXTURE)
    out = gather(gh, max_job_logs=1)
    assert [c[2] for c in calls(gh, "get_job_logs")] == ["7998"]
    assert "7002" not in {c[2] for c in calls(gh, "get_job_logs")}
    assert {c[2] for c in calls(gh, "list_run_jobs")} == {"5001", "4001", "4002"}
    ids = {i.provenance.source_id for i in out.items}
    assert "job:7998" in ids
    log = next(i for i in out.items if i.provenance.source_id == "job_log:7998")
    assert log.head_sha == OLD
    assert "the old failure" in log.detail.text


def test_multi_workflow_commits_do_not_trip_a_run_count():
    """The other-commits bound counts COMMITS, never runs: one commit
    usually carries several runs (one per workflow, push and
    pull_request duplicates, re-run attempts), so 30 runs over 3 commits
    -- past any run-count reading of the 20 -- all get their jobs listed,
    with no other-commits omission (revert-check: the run-count cap
    skips 10 of them and holds the review at COMMENT for evidence the
    commit bound was meant to admit)."""
    commits = [f"{i:02d}{'a' * 38}" for i in range(3)]
    runs = [
        {
            "id": 6000 + i,
            "name": f"workflow-{i % 3}",
            "head_sha": commits[i % 3],
            "status": "completed",
            "conclusion": "success" if i % 5 else "failure",
            "event": "pull_request",
            "run_attempt": 1,
            "path": ".github/workflows/ci.yml",
        }
        for i in range(30)
    ]

    class MultiWorkflow(FixtureGitHub):
        def list_pull_commits(self, repo, number):
            listed = list(super().list_pull_commits(repo, number).items)
            return Listing(
                (*listed, *( {"sha": c, "parents": []} for c in commits )),
                False,
                1,
            )  # fmt: skip

        def list_workflow_runs(self, repo, branch):
            return Listing(tuple(runs), False, 1)

        def list_run_jobs(self, repo, run_id):
            if run_id in {r["id"] for r in runs}:
                self.calls.append(("list_run_jobs", repo, str(run_id)))
                return Listing(
                    (
                        {
                            "id": run_id,
                            "name": "gate",
                            "head_sha": next(
                                r["head_sha"] for r in runs if r["id"] == run_id
                            ),
                            "status": "completed",
                            "conclusion": "success",
                        },
                    ),
                    False,
                    1,
                )
            return super().list_run_jobs(repo, run_id)

        def list_run_artifacts(self, repo, run_id):
            if run_id in {r["id"] for r in runs}:
                self.calls.append(("list_run_artifacts", repo, str(run_id)))
                return Listing((), False, 1)
            return super().list_run_artifacts(repo, run_id)

        def get_job_logs(self, repo, job_id, max_bytes):
            self.calls.append(("get_job_logs", repo, str(job_id)))
            return b"log"

    gh = MultiWorkflow(FIXTURE)
    out = gather(gh)
    assert {c[2] for c in calls(gh, "list_run_jobs")} == {
        "5001",
        *(str(6000 + i) for i in range(30)),
    }
    assert not any(o.source == "other commits' workflow runs" for o in out.omissions)
    # The other commits' artifact listings are skipped -- the downloads
    # stay head-only, so a non-head listing would only be discarded.
    assert {c[2] for c in calls(gh, "list_run_artifacts")} == {"5001"}


def test_other_commit_runs_past_the_commit_cap_are_named_unknown():
    """22 non-head commits: the newest 20 get their runs' jobs listed;
    the 2 oldest commits' runs are not listed, and each skipped commit is
    a named UNKNOWN (`(jobs at <sha12>)`), never a silent drop."""
    commits = [f"{i:02d}{'b' * 38}" for i in range(22)]
    runs = [
        {
            "id": 7000 + i,
            "name": "ci",
            "head_sha": commits[i],
            "status": "completed",
            "conclusion": "failure",
            "event": "pull_request",
            "run_attempt": 1,
            "path": ".github/workflows/ci.yml",
        }
        for i in range(22)
    ]

    class ManyCommits(FixtureGitHub):
        def list_pull_commits(self, repo, number):
            # One self-contained chain, oldest first by committer date, so
            # the newest-first commit ordering is unambiguous.
            return Listing(
                tuple(
                    {
                        "sha": commits[i],
                        "commit": {
                            "committer": {"date": f"2026-11-{i + 1:02d}T00:00:00Z"}
                        },
                        "parents": ([{"sha": commits[i - 1]}] if i else []),
                    }
                    for i in range(len(commits))
                ),
                False,
                1,
            )

        def list_workflow_runs(self, repo, branch):
            return Listing(tuple(runs), False, 1)

        def list_run_jobs(self, repo, run_id):
            if run_id in {r["id"] for r in runs}:
                self.calls.append(("list_run_jobs", repo, str(run_id)))
                return Listing(
                    (
                        {
                            "id": run_id,
                            "name": "gate",
                            "head_sha": next(
                                r["head_sha"] for r in runs if r["id"] == run_id
                            ),
                            "status": "completed",
                            "conclusion": "failure",
                        },
                    ),
                    False,
                    1,
                )
            return super().list_run_jobs(repo, run_id)

        def get_job_logs(self, repo, job_id, max_bytes):
            self.calls.append(("get_job_logs", repo, str(job_id)))
            return b"log"

        def list_run_artifacts(self, repo, run_id):
            if run_id in {r["id"] for r in runs}:
                self.calls.append(("list_run_artifacts", repo, str(run_id)))
                return Listing((), False, 1)
            return super().list_run_artifacts(repo, run_id)

    gh = ManyCommits(FIXTURE)
    out = gather(gh)
    listed = {c[2] for c in calls(gh, "list_run_jobs")}
    # The head run's own listing plus the newest 20 commits' runs; the two
    # oldest commits' runs are not listed.
    assert listed == {"5001", *(str(7000 + i) for i in range(2, 22))}
    omission = next(
        o for o in out.omissions if o.source == "other commits' workflow runs"
    )
    assert omission.limit == "per-review cap of 20"
    assert "2 of 22 not ingested" in omission.detail
    reasons = missing_reasons(out)
    assert f"(jobs at {commits[1][:12]})" in reasons
    assert f"(jobs at {commits[0][:12]})" in reasons


def test_job_log_cap_counts_action_required_as_failing():
    class ActionRequired(FixtureGitHub):
        def list_run_jobs(self, repo, run_id):
            jobs = super().list_run_jobs(repo, run_id).items
            if len(jobs) != 2:
                return Listing(jobs, False, 1)
            failing, passing = jobs
            blocked = {**passing, "conclusion": "action_required"}
            return Listing(({**failing, "conclusion": "success"}, blocked), False, 1)

    gh = ActionRequired(FIXTURE)
    gather(gh, max_job_logs=1)
    assert [c[2] for c in calls(gh, "get_job_logs")] == ["7002"]


class _ExtraJobs(FixtureGitHub):
    """Run 5001's listing with extra jobs appended, each shaped like the
    fixture's own; `jobs` are field overrides over a fresh job id."""

    EXTRA_ID = 7003

    def __init__(self, root: Path, *extras: dict) -> None:
        super().__init__(root)
        self._extras = extras

    def list_run_jobs(self, repo, run_id):
        jobs = super().list_run_jobs(repo, run_id).items
        if run_id != 5001:
            return Listing(jobs, False, 1)
        appended = tuple(
            {
                "id": self.EXTRA_ID + i,
                "name": f"extra-{i}",
                "head_sha": HEAD,
                **extra,
            }
            for i, extra in enumerate(self._extras)
        )
        return Listing((*jobs, *appended), False, 1)


def test_a_skipped_job_is_not_fetched_and_is_no_gap():
    """A job GitHub skipped never ran, so GitHub stores no log for it and
    the fetch could only 404 (issue #926): it is not fetched, spends no
    cap slot, and is neither an omission nor a missing log."""
    gh = _ExtraJobs(
        FIXTURE,
        {"status": "completed", "conclusion": "skipped", "name": "sweep-plan-pins"},
    )
    out = gather(gh)
    assert "7003" not in {c[2] for c in calls(gh, "get_job_logs")}
    assert not [o for o in out.omissions if "7003" in o.source or "7003" in o.detail]
    assert not [f for f in out.failures if "7003" in f.key.name or "7003" in f.reason]
    assert any("skipped job" in note for note in out.notes)
    # The skipped job itself is still evidence, with the conclusion GitHub
    # gave it -- the block shows it skipped, not missing.
    assert "job:7003" in {i.provenance.source_id for i in out.items}


def test_skipped_jobs_never_spend_the_log_cap():
    """15 jobs, 6 of them skipped, cap 10: the 9 real logs are all fetched
    and no cap omission is recorded -- a job with no log never spends a
    slot a real log could use (issue #926)."""

    class Fifteen(FixtureGitHub):
        def list_run_jobs(self, repo, run_id):
            if run_id != 5001:
                return super().list_run_jobs(repo, run_id)
            jobs = tuple(
                {
                    "id": 7000 + i,
                    "name": f"job-{i}",
                    "head_sha": HEAD,
                    "status": "completed",
                    "conclusion": "skipped" if i < 6 else "success",
                }
                for i in range(15)
            )
            return Listing(jobs, False, 1)

        def get_job_logs(self, repo, job_id, max_bytes):
            self.calls.append(("get_job_logs", repo, str(job_id)))
            return b"log"

    gh = Fifteen(FIXTURE)
    out = gather(gh)
    fetched = [c[2] for c in calls(gh, "get_job_logs")]
    assert len(fetched) == 9
    assert {int(j) for j in fetched} == set(range(7006, 7015))
    assert not [o for o in out.omissions if o.source == "job logs"]
    assert not [f for f in out.failures if "per-review cap" in f.reason]


class _SupersededRun(FixtureGitHub):
    """Run 5001 at the head with `green` passing jobs, and run 4002 at the
    PR's earlier commit with `jobs`, field overrides over a cancelled job.
    Only the logs named in `logs` exist."""

    def __init__(self, green: int, *jobs: dict, logs: tuple[int, ...] = ()) -> None:
        super().__init__(FIXTURE)
        self._green, self._jobs, self._logs = green, jobs, logs

    def list_run_jobs(self, repo, run_id):
        self.calls.append(("list_run_jobs", repo, str(run_id)))
        done = {"status": "completed"}
        if run_id == 5001:
            passed = {**done, "head_sha": HEAD, "conclusion": "success"}
            jobs = [
                {**passed, "id": 8000 + i, "name": f"green-{i}"}
                for i in range(self._green)
            ]
        elif run_id == 4002:
            cancelled = {**done, "head_sha": OLD, "conclusion": "cancelled"}
            jobs = [
                {**cancelled, "id": 7900 + i, "name": f"old-{i}", **job}
                for i, job in enumerate(self._jobs)
            ]
        else:
            jobs = []
        return Listing(tuple(jobs), False, 1)

    def get_job_logs(self, repo, job_id, max_bytes):
        self.calls.append(("get_job_logs", repo, str(job_id)))
        if job_id < 8000 and job_id not in self._logs:
            raise NotFoundError("GitHub 404 for the log")
        return b"log"


UNSTARTED = {"steps": [], "runner_id": 0}
STARTED = {"steps": [{"name": "Set up job", "number": 1}], "runner_id": 12}


def log_gaps(out):
    return [o for o in out.omissions if "log" in o.source] + [
        f for f in out.failures if f.key.kind.value == "workflow_log"
    ]


def test_passing_jobs_at_the_head_never_crowd_out_an_older_cancelled_jobs_log():
    """12 green jobs at the head and one job cancelled mid-run at the
    commit before it: the cancelled job's log takes a slot ahead of the
    passing ones, so nothing that is a gap goes unread."""
    gh = _SupersededRun(12, STARTED, logs=(7900,))
    out = gather(gh)
    fetched = [c[2] for c in calls(gh, "get_job_logs")]
    assert fetched[0] == "7900" and len(fetched) == 10
    assert log_gaps(out) == []
    assert any("3 passing job log(s) were not read" in n for n in out.notes)


def test_a_failing_job_is_read_before_a_cancelled_and_a_passing_one():
    gh = _SupersededRun(
        2, STARTED, {**STARTED, "conclusion": "failure"}, logs=(7900, 7901)
    )
    gather(gh)
    assert [c[2] for c in calls(gh, "get_job_logs")] == ["7901", "7900", "8000", "8001"]


@pytest.mark.parametrize("green", [3, 12])
def test_an_older_job_cancelled_before_it_started_is_a_note(green):
    """A job a newer push cancelled while it was queued ran nothing, so
    GitHub holds no log for it: it is not fetched and is no gap."""
    gh = _SupersededRun(green, UNSTARTED, {"steps": []})
    out = gather(gh)
    assert not {"7900", "7901"} & {c[2] for c in calls(gh, "get_job_logs")}
    assert log_gaps(out) == []
    assert any("2 job(s) at earlier commits were cancelled" in n for n in out.notes)
    assert {"job:7900", "job:7901"} <= {i.provenance.source_id for i in out.items}


@pytest.mark.parametrize(
    "job",
    [
        pytest.param(STARTED, id="it ran a step"),
        pytest.param({}, id="the listing does not say whether it ran"),
        pytest.param({"steps": [], "runner_id": 12}, id="a runner took it"),
        pytest.param({**UNSTARTED, "head_sha": HEAD}, id="at the head commit"),
        pytest.param({**UNSTARTED, "conclusion": "failure"}, id="it failed"),
        pytest.param({**UNSTARTED, "conclusion": "stale"}, id="it went stale"),
    ],
)
def test_any_other_job_whose_log_cannot_be_read_is_still_a_gap(job):
    out = gather(_SupersededRun(3, job))
    assert missing_reasons(out)["docs-lint / old-0"].startswith(
        "could not fetch: GitHub 404"
    )


def test_a_completed_jobs_missing_log_is_still_a_fetch_failure():
    """A completed job whose log answers 404 is real lost evidence -- an
    expired or never-stored log of a job that ran -- and stays the fetch
    failure the omission gate holds the review on (issue #926 keeps this
    stop; only the no-log shapes stop being failures)."""

    class Expired(FixtureGitHub):
        def get_job_logs(self, repo, job_id, max_bytes):
            self.calls.append(("get_job_logs", repo, str(job_id)))
            raise NotFoundError(
                "GitHub 404 for https://api.github.com/repos/o/r/actions/"
                f"jobs/{job_id}/logs"
            )

    out = gather(Expired(FIXTURE))
    reasons = missing_reasons(out)
    assert reasons["ci / test"].startswith("could not fetch: GitHub 404")
    assert reasons["ci / gate"].startswith("could not fetch: GitHub 404")


def test_a_job_still_running_is_not_finished_yet_not_a_fetch_failure():
    """A job whose run has not finished has no log yet; the gather fetches
    nothing for it and names it "not finished yet", never "fetch failed"
    (issue #926's "Done when")."""

    class Running(_ExtraJobs):
        def __init__(self, root: Path) -> None:
            super().__init__(
                root,
                {"status": "in_progress", "conclusion": None, "name": "reviewer-tests"},
            )

    gh = Running(FIXTURE)
    out = gather(gh)
    assert "7003" not in {c[2] for c in calls(gh, "get_job_logs")}
    (unfinished,) = [o for o in out.omissions if o.source == "log of job:7003"]
    assert unfinished.limit == "not finished yet"
    assert "has not finished" in unfinished.detail
    assert not [f for f in out.failures if "reviewer-tests" in f.key.name]


def test_run_cap_is_noted():
    class TwoRuns(FixtureGitHub):
        def list_workflow_runs(self, repo, branch):
            (run, *rest) = super().list_workflow_runs(repo, branch).items
            return Listing((run, {**run, "id": 5002}, *rest), False, 1)

    out = gather(TwoRuns(FIXTURE), max_runs=1)
    assert any(o.source == "workflow runs at the head SHA" for o in out.omissions)


def test_oversized_job_log_is_an_omission_and_unknown():
    out = gather(FixtureGitHub(FIXTURE), max_log_bytes=10)
    assert {o.source for o in out.omissions} >= {"log of job:7001", "log of job:7002"}
    assert missing_reasons(out)["ci / test"].startswith(
        "not read: 10-byte download cap"
    )
    assert not any(i.provenance.source_id.startswith("job_log:") for i in out.items)


def test_listed_size_over_the_cap_is_never_downloaded():
    gh = FixtureGitHub(FIXTURE)
    out = gather(gh, archive=ArchiveLimits(max_compressed_bytes=1000))
    assert calls(gh, "download_artifact") == []
    omission = next(o for o in out.omissions if o.source == "artifact:9001")
    assert omission.detail == "listed at 48213 bytes; not downloaded"
    assert "coverage-report (contents)" in missing_reasons(out)


def test_download_that_overruns_the_cap_is_an_omission():
    class Lying(FixtureGitHub):
        def download_artifact(self, repo, artifact_id, max_bytes):
            raise ResponseTooLargeError("too big")

    out = gather(Lying(FIXTURE))
    assert any(o.detail == "download exceeded the cap" for o in out.omissions)


def test_archive_bomb_is_rejected_and_its_contents_unknown():
    class Bomb(FixtureGitHub):
        def download_artifact(self, repo, artifact_id, max_bytes):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                for i in range(5):
                    zf.writestr(f"f{i}.txt", "x")
            return buf.getvalue()

    out = gather(Bomb(FIXTURE), archive=ArchiveLimits(max_entries=3))
    omission = next(o for o in out.omissions if o.limit == "archive rejected")
    assert omission.detail == "5 entries, over the 3-entry cap"
    assert "coverage-report (contents)" in missing_reasons(out)


def test_fetch_failures_become_missing_not_fatal():
    class Flaky(FixtureGitHub):
        def list_run_jobs(self, repo, run_id):
            raise BoundaryError("GitHub HTTP 502")

        def download_artifact(self, repo, artifact_id, max_bytes):
            raise BoundaryError("GitHub HTTP 410")

    out = gather(Flaky(FIXTURE))
    reasons = missing_reasons(out)
    assert reasons["(all jobs of ci)"] == "could not fetch: GitHub HTTP 502"
    assert reasons["coverage-report (contents)"] == "could not fetch: GitHub HTTP 410"


def _one_text_entry(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("summary.txt", text)
    return buf.getvalue()


def test_secrets_in_logs_and_artifacts_are_redacted():
    secret = "opaque-" + fake_token("", 24)

    class Leaky(FixtureGitHub):
        def download_artifact(self, repo, artifact_id, max_bytes):
            return _one_text_entry(f"token used: {secret}\n")

    out = Collected()
    gather_ci(
        EVENT, "feature", Leaky(FIXTURE), lambda: NOW,
        Redactor((secret,)), IngestConfig(), out,
    )  # fmt: skip
    log = next(i for i in out.items if i.provenance.source_id == "job_log:7001")
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in log.detail.text
    assert log.detail.redaction_count >= 1
    contents = next(
        i for i in out.items if i.provenance.source_id == "artifact:9001:zip"
    )
    assert "token used: [REDACTED" in contents.detail.text
    assert secret not in contents.detail.text


def test_an_artifact_excerpt_cut_at_its_cap_is_an_omission_and_the_rest_unknown():
    class Long(FixtureGitHub):
        def download_artifact(self, repo, artifact_id, max_bytes):
            return _one_text_entry("line\n" * 2_000)

    out = gather(Long(FIXTURE))
    contents = next(
        i for i in out.items if i.provenance.source_id == "artifact:9001:zip"
    )
    assert outcome(classify(HEAD, [contents])[0]) is Outcome.INFO
    cut = next(o for o in out.omissions if o.limit.startswith("excerpt cap"))
    assert cut.source == "artifact:9001:zip"
    assert cut.detail.startswith(f"{contents.detail.truncated_from} characters")
    evidence = classify(HEAD, out.items, failures=out.failures)
    rest = next(
        e for e in evidence
        if isinstance(e, Missing) and e.key.name.startswith("coverage-report (contents")
    )  # fmt: skip
    assert rest.key.name == "coverage-report (contents past the excerpt cap)"
    assert outcome(rest) is Outcome.UNKNOWN


def test_an_artifact_excerpt_within_its_cap_records_no_cut():
    out = gather(FixtureGitHub(FIXTURE))
    assert not [o for o in out.omissions if o.limit.startswith("excerpt cap")]


def test_a_job_log_that_cannot_be_fetched_is_unknown():
    class NoLogs(FixtureGitHub):
        def get_job_logs(self, repo, job_id, max_bytes):
            raise BoundaryError("GitHub HTTP 500")

    out = gather(NoLogs(FIXTURE))
    logs = {
        f.key.name: f.reason
        for f in out.failures
        if f.key.kind is SourceKind.WORKFLOW_LOG
    }
    assert logs == dict.fromkeys(
        ("ci / test", "ci / gate"), "could not fetch: GitHub HTTP 500"
    )
    assert not any(i.provenance.source_id.startswith("job_log:") for i in out.items)
    evidence = classify(HEAD, out.items, failures=out.failures)
    assert all(
        outcome(e) is Outcome.UNKNOWN
        for e in evidence
        if isinstance(e, Missing) and e.key.kind is SourceKind.WORKFLOW_LOG
    )


def test_gather_records_the_links_between_views_of_one_check():
    out = gather(FixtureGitHub(FIXTURE))
    links = {(link.supporter, link.supported) for link in out.links}
    assert {
        ("workflow_run:5001", "job:7002"),
        ("job:7002", "check_run:7002"),
        ("job_log:7002", "job:7002"),
        ("workflow_run:5001", "job:7001"),
        ("job_log:7001", "job:7001"),
        ("artifact:9001:zip", "artifact:9001"),
    } <= links


def test_a_job_without_a_check_run_url_is_not_linked_to_any_check_run():
    out = gather(FixtureGitHub(FIXTURE))
    job_links = {link.supported for link in out.links if link.supporter == "job:7001"}
    assert job_links == set()


def test_a_malformed_entry_is_unknown_and_the_rest_are_still_ingested():
    class Malformed(FixtureGitHub):
        def list_check_runs(self, repo, sha):
            full = super().list_check_runs(repo, sha)
            return Listing(({"id": "x"}, *full.items), False, 1)

        def list_run_jobs(self, repo, run_id):
            full = super().list_run_jobs(repo, run_id)
            return Listing((*full.items, "not an object"), False, 1)

    out = gather(Malformed(FIXTURE))
    reasons = missing_reasons(out)
    assert reasons["(check runs entry 0)"].startswith("malformed: ")
    assert reasons["(jobs of ci entry 2)"].startswith("malformed: ")
    ids = {i.provenance.source_id for i in out.items}
    assert {"job:7001", "job_log:7001", "artifact:9001:zip"} <= ids
    assert any(i.provenance.source_id.startswith("check_run:") for i in out.items)
    evidence = classify(HEAD, out.items, failures=out.failures)
    bad = next(
        e for e in evidence if isinstance(e, Missing) and "entry 0" in e.key.name
    )
    assert outcome(bad) is Outcome.UNKNOWN


def test_count_caps_are_shared_across_runs_and_what_they_skip_is_unknown():
    class TwoRuns(FixtureGitHub):
        def list_workflow_runs(self, repo, branch):
            (run, *rest) = super().list_workflow_runs(repo, branch).items
            return Listing((run, {**run, "id": 5002}, *rest), False, 1)

        def list_run_jobs(self, repo, run_id):
            return super().list_run_jobs(repo, "5001")

        def list_run_artifacts(self, repo, run_id):
            return super().list_run_artifacts(repo, "5001")

    gh = TwoRuns(FIXTURE)
    out = gather(gh, max_job_logs=3, max_artifacts=1)
    assert len(calls(gh, "get_job_logs")) == 3
    assert len(calls(gh, "download_artifact")) == 1
    skipped = [f for f in out.failures if "per-review cap" in f.reason]
    assert {f.key.kind.value for f in skipped} == {"workflow_log", "artifact"}


def test_a_run_past_the_run_cap_leaves_its_jobs_unknown():
    class TwoRuns(FixtureGitHub):
        def list_workflow_runs(self, repo, branch):
            (run, *rest) = super().list_workflow_runs(repo, branch).items
            return Listing((run, {**run, "id": 5002, "name": "other"}, *rest), False, 1)

    out = gather(TwoRuns(FIXTURE), max_runs=1)
    assert missing_reasons(out)["(jobs of other)"] == "not read: per-review cap of 1"


def test_skipped_archive_entries_are_unknown_and_an_all_skipped_one_is_not_present():
    out = gather(FixtureGitHub(FIXTURE))
    assert missing_reasons(out)["coverage-report (skipped entry 0)"].startswith(
        "not read: archive entry skipped -- upload.sh"
    )

    class OnlyScripts(FixtureGitHub):
        def download_artifact(self, repo, artifact_id, max_bytes):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("run.sh", "echo")
            return buf.getvalue()

    out = gather(OnlyScripts(FIXTURE))
    assert not any(i.provenance.source_id.endswith(":zip") for i in out.items)
    reason = missing_reasons(out)["coverage-report (contents)"]
    assert reason == "not read: every archive entry skipped"


UNRELATED = "0123456789abcdef0123456789abcdef01234567"


class _SameNameBranch(FixtureGitHub):
    """The head branch's name is shared: the branch listing also returns
    another PR's (or the base repo's push) runs at commits not in this PR."""

    def list_workflow_runs(self, repo, branch):
        listed = super().list_workflow_runs(repo, branch)
        (run, *_) = listed.items
        foreign = (
            {**run, "id": 8001, "name": "deploy", "head_sha": UNRELATED},
            {**run, "id": 8002, "name": "nightly", "head_sha": UNRELATED},
        )
        return Listing((*listed.items, *foreign), False, 1)


def test_same_name_runs_outside_the_pr_are_not_reported_as_this_prs_commits():
    out = gather(_SameNameBranch(FIXTURE))
    evidence = classify(HEAD, out.items, failures=out.failures)
    reasons = {e.key.name: e.reason for e in evidence if isinstance(e, Missing)}
    assert "deploy" not in reasons and "nightly" not in reasons
    assert UNRELATED not in {i.head_sha for i in out.items}
    assert reasons["docs-lint"] == REASON_ONLY_OTHER_SHAS
    stale = {
        (i.provenance.key.name, i.head_sha)
        for i in out.items
        if i.head_sha == OLD and i.provenance.key.kind is SourceKind.WORKFLOW_RUN
    }
    assert stale == {("ci", OLD), ("docs-lint", OLD)}
    assert any("2 workflow run(s)" in n for n in out.notes)


def test_without_the_prs_commits_only_head_sha_runs_are_used():
    class NoCommits(FixtureGitHub):
        def list_pull_commits(self, repo, number):
            raise BoundaryError("HTTP 502")

    out = gather(NoCommits(FIXTURE))
    assert {i.head_sha for i in out.items} == {HEAD}
    assert missing_reasons(out)["(all commits of this PR)"] == (
        "could not fetch: HTTP 502"
    )
    assert "job:7001" in {i.provenance.source_id for i in out.items}


def test_a_head_sha_run_the_branch_listing_did_not_reach_is_still_gathered():
    class BusyBranch(FixtureGitHub):
        def list_workflow_runs(self, repo, branch):
            listed = super().list_workflow_runs(repo, branch).items
            return Listing(tuple(r for r in listed if r["head_sha"] != HEAD), True, 10)

    out = gather(BusyBranch(FIXTURE))
    ids = {i.provenance.source_id for i in out.items}
    assert {"workflow_run:5001", "job_log:7001", "workflow_run:4001"} <= ids
    assert "(workflow runs beyond page 10)" in missing_reasons(out)


OPAQUE = "opaque-credential-" + fake_token("", 24)


class _SecretNames(FixtureGitHub):
    """Every free-text name GitHub reports carries a configured credential
    that no secret pattern would match."""

    @staticmethod
    def _named(listing, **fields):
        return Listing(
            tuple(
                {**e, **{k: f"{e.get(k, '')}-{OPAQUE}" for k in fields}}
                for e in listing.items
            ),
            listing.truncated,
            listing.pages_read,
        )

    def list_check_runs(self, repo, sha):
        listed = super().list_check_runs(repo, sha)
        named = self._named(listed, name=1)
        return Listing(
            tuple({**e, "app": {"slug": f"app-{OPAQUE}"}} for e in named.items),
            False,
            1,
        )

    def list_workflow_runs(self, repo, branch):
        return self._named(super().list_workflow_runs(repo, branch), name=1, path=1)

    def list_workflow_runs_at(self, repo, sha):
        return self._named(super().list_workflow_runs_at(repo, sha), name=1, path=1)

    def list_run_jobs(self, repo, run_id):
        return self._named(super().list_run_jobs(repo, run_id), name=1)

    def list_run_artifacts(self, repo, run_id):
        return self._named(super().list_run_artifacts(repo, run_id), name=1)

    def download_artifact(self, repo, artifact_id, max_bytes):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("summary.txt", "ok")
            zf.writestr(f"dump-{OPAQUE}.bin", "x")
        return buf.getvalue()


def _retained_text(out):
    for i in out.items:
        yield from (i.provenance.key.name, i.tool.name, i.tool.version, i.detail.text)
    for f in out.failures:
        yield from (f.key.name, f.reason)
    for o in out.omissions:
        yield from (o.source, o.limit, o.detail)
    yield from out.notes


def test_free_text_github_metadata_is_redacted_before_it_is_retained():
    out = Collected()
    gather_ci(
        EVENT, "feature", _SecretNames(FIXTURE), lambda: NOW,
        Redactor((OPAQUE,)), IngestConfig(), out,
    )  # fmt: skip
    retained = list(_retained_text(out))
    assert not [t for t in retained if OPAQUE in t]
    names = {i.provenance.key.name for i in out.items}
    assert any(n.startswith("ci-[REDACTED") for n in names)
    assert {i.provenance.source_id for i in out.items} >= {"job:7001", "job_log:7001"}
    assert any("dump-[REDACTED" in o.detail for o in out.omissions)


class _NoCommits(FixtureGitHub):
    def list_pull_commits(self, repo, number):
        raise BoundaryError("GitHub HTTP 403")


class _RunsCut(FixtureGitHub):
    def list_workflow_runs(self, repo, branch):
        return Listing(super().list_workflow_runs(repo, branch).items, True, 10)


class _ChecksCut(FixtureGitHub):
    def list_check_runs(self, repo, sha):
        return Listing(super().list_check_runs(repo, sha).items, True, 10)


class _BadCommit(FixtureGitHub):
    def list_pull_commits(self, repo, number):
        listed = super().list_pull_commits(repo, number)
        return Listing((*listed.items, {"sha": 7}), False, 1)


class _TwoHeadRuns(FixtureGitHub):
    def list_workflow_runs_at(self, repo, sha):
        (run,) = super().list_workflow_runs_at(repo, sha).items
        return Listing((run, {**run, "id": 5002, "name": "ci-again"}), False, 1)


@pytest.mark.parametrize(
    "github,config,name",
    [
        (_NoCommits, {}, "(all commits of this PR)"),
        (_RunsCut, {}, "(workflow runs beyond page 10)"),
        (_ChecksCut, {}, "(check runs beyond page 10)"),
        (_BadCommit, {}, "(commits of this PR entry 2)"),
        (_TwoHeadRuns, {"max_runs": 1}, "(jobs of ci-again)"),
    ],
)
def test_a_list_not_read_is_unknown_but_not_counted_as_a_check(github, config, name):
    """Tally.unknown counts checks without a result. A listing that failed,
    was cut off or skipped stands for no particular check, so it counts as
    unread, and it stays visible as UNKNOWN."""
    out = gather(github(FIXTURE), **config)
    evidence = classify(HEAD, out.items, failures=out.failures)
    (gap,) = [e for e in evidence if isinstance(e, Missing) and e.key.name == name]
    assert outcome(gap) is Outcome.UNKNOWN
    with_gap = tally(evidence, out.links)
    without = tally([e for e in evidence if e is not gap], out.links)
    assert (with_gap.unknown - without.unknown, with_gap.unread - without.unread) == (
        0,
        1,
    )


def test_check_runs_at_earlier_commits_are_kept_with_their_own_sha():
    gh = FixtureGitHub(FIXTURE)
    out = gather(gh)
    lint = next(i for i in out.items if i.provenance.source_id == "check_run:6001")
    assert (lint.head_sha, lint.conclusion.value) == (OLD, "failure")
    assert [c[2] for c in calls(gh, "list_check_runs")] == [HEAD, OLD]
    assert [c.sha for c in out.commits] == [OLD, HEAD]


class _ManyCommits(FixtureGitHub):
    SHAS = tuple(f"{n:x}" * 40 for n in range(1, 6))

    def list_pull_commits(self, repo, number):
        return Listing(
            tuple({"sha": s, "commit": {"message": s[:4]}} for s in (*self.SHAS, HEAD)),
            False,
            1,
        )

    def list_check_runs(self, repo, sha):
        super().list_check_runs(repo, sha)
        run = {
            "id": int(sha[:6], 16) if sha != HEAD else 1,
            "name": "lint",
            "head_sha": sha,
            "status": "completed",
            "conclusion": "failure",
            "app": {"slug": "github-actions"},
        }
        return Listing((run,), False, 1)


def test_other_commits_past_the_cap_are_omissions_and_unknown_newest_first():
    gh = _ManyCommits(FIXTURE)
    out = gather(gh, max_ci_commits=2)
    newest, second = _ManyCommits.SHAS[-1], _ManyCommits.SHAS[-2]
    assert [c[2] for c in calls(gh, "list_check_runs")] == [HEAD, newest, second]
    (omission,) = [
        o for o in out.omissions if o.source == "check runs at other commits"
    ]
    assert (omission.limit, omission.detail) == (
        "per-review cap of 2",
        "3 of 5 not ingested",
    )
    skipped = {
        f.key.name for f in out.failures if f.key.name.startswith("(check runs at")
    }
    assert skipped == {f"(check runs at {s[:12]})" for s in _ManyCommits.SHAS[:3]}


class _NewestFirst(_ManyCommits):
    """GitHub's listing order is not trusted: this one lists newest first,
    the order that would send the cap at the wrong commits."""

    def list_pull_commits(self, repo, number):
        chain = (*self.SHAS, HEAD)
        entries = tuple(
            {
                "sha": sha,
                "parents": [{"sha": chain[i - 1]}] if i else [],
                "commit": {
                    "message": sha[:4],
                    "committer": {"date": f"2026-01-0{i + 1}"},
                },
            }
            for i, sha in enumerate(chain)
        )
        return Listing(entries[::-1], False, 1)


def test_a_newest_first_listing_is_ordered_before_the_cap_picks_commits():
    gh = _NewestFirst(FIXTURE)
    out = gather(gh, max_ci_commits=2)
    assert [c.sha for c in out.commits] == [*_ManyCommits.SHAS, HEAD]
    newest, second = _ManyCommits.SHAS[-1], _ManyCommits.SHAS[-2]
    assert [c[2] for c in calls(gh, "list_check_runs")] == [HEAD, newest, second]


def test_a_check_run_listed_at_two_commits_is_kept_once():
    class Same(FixtureGitHub):
        def list_check_runs(self, repo, sha):
            return super().list_check_runs(repo, HEAD)

    out = gather(Same(FIXTURE))
    ids = [
        i.provenance.source_id
        for i in out.items
        if i.provenance.key.kind is SourceKind.CHECK_RUN
    ]
    assert len(ids) == len(set(ids))


def test_a_pr_at_githubs_commit_limit_is_noted():
    class Full(FixtureGitHub):
        def list_pull_commits(self, repo, number):
            shas = [f"{n:040x}" for n in range(249)] + [HEAD]
            return Listing(tuple({"sha": s, "commit": {}} for s in shas), False, 3)

    out = gather(Full(FIXTURE), max_ci_commits=1)
    assert any("at most 250 commits" in n for n in out.notes)


def _copy_without_log(tmp_path, job_id):
    root = tmp_path / "fx"
    shutil.copytree(FIXTURE, root)
    (root / f"job-log-{job_id}.txt").unlink()
    return root


def test_a_known_absent_log_is_an_accepted_gap_not_a_failure(tmp_path):
    """Issue #1013, the gather hop: a log the fixture names in
    `known-absent-logs.json` lands in `accepted_gaps` and in neither
    `failures` nor `omissions`. The mutant that drops the `KnownAbsentError`
    branch in `_gather_job_log` records a failure and fails here."""
    root = _copy_without_log(tmp_path, 7001)
    (root / "known-absent-logs.json").write_text("[7001]")
    out = gather(FixtureGitHub(root))
    assert [g for g in out.accepted_gaps if "job:7001" in g]
    # The gap is also a note, which the draft and the snapshot digest
    # carry on every path; the mutant that drops the note leaves the
    # one-shot path and the digest blind to it.
    assert [n for n in out.notes if "Accepted fixture gap" in n and "job:7001" in n]
    assert "ci / test" not in missing_reasons(out)
    assert not [o for o in out.omissions if "7001" in o.source]


def test_a_listed_log_that_exists_is_still_read(tmp_path):
    """A job named in the manifest whose file is present is read, not
    gapped: the manifest only excuses an absence."""
    root = tmp_path / "fx"
    shutil.copytree(FIXTURE, root)
    (root / "known-absent-logs.json").write_text("[7001]")
    out = gather(FixtureGitHub(root))
    assert "job_log:7001" in {i.provenance.source_id for i in out.items}
    assert not out.accepted_gaps


def test_an_unlisted_absent_log_is_a_fetch_failure(tmp_path):
    """The log 7001 is absent and the manifest names 7002: the 404 stays
    the fetch failure."""
    root = _copy_without_log(tmp_path, 7001)
    (root / "known-absent-logs.json").write_text("[7002]")
    out = gather(FixtureGitHub(root))
    assert not out.accepted_gaps
    assert missing_reasons(out)["ci / test"].startswith("could not fetch")


@pytest.mark.parametrize("body", ["{", '{"a": 1}', '["7001"]', "[true]"])
def test_a_malformed_known_absent_manifest_fails_closed(tmp_path, body):
    """A manifest that is not JSON, or not an array of integer job ids,
    raises a `BoundaryError` when an absent log consults it, so the log is
    a fetch failure that names the manifest, not a silent gap. `[true]`
    pins the bool-is-an-int guard: without it the manifest is accepted and
    the failure is the plain 404 that does not name it."""
    root = _copy_without_log(tmp_path, 7001)
    (root / "known-absent-logs.json").write_text(body)
    out = gather(FixtureGitHub(root))
    assert not out.accepted_gaps
    reason = missing_reasons(out)["ci / test"]
    assert reason.startswith("could not fetch")
    assert "known-absent-logs.json" in reason


def test_a_live_style_404_is_never_an_accepted_gap():
    """The live path raises plain `NotFoundError`, never
    `KnownAbsentError`: the gather keeps recording it as a failure."""

    class Live(FixtureGitHub):
        def get_job_logs(self, repo, job_id, max_bytes):
            self.calls.append(("get_job_logs", repo, str(job_id)))
            raise NotFoundError("GitHub 404")

    out = gather(Live(FIXTURE))
    assert not out.accepted_gaps
    assert missing_reasons(out)["ci / test"].startswith("could not fetch")
