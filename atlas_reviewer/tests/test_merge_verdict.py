# SPDX-License-Identifier: MIT
"""The rule-based merge verdict (D1326): the checks, the model's veto, the
status payload, the repo-config lines and the gather step's failure modes."""

from __future__ import annotations

import pytest

from atlas_reviewer import merge_verdict as mv
from atlas_reviewer.ports import Listing
from atlas_reviewer.repo_config import read_repo_config
from atlas_reviewer.risk_policy import RiskAssessment

from .helpers import source_tarball


def _risk(level: str = "normal") -> RiskAssessment:
    return RiskAssessment(20, level, "behavior", ("a behavior change",), 1, 10)


def _run(name="ci", status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


def _good() -> list[mv.Check]:
    return [
        mv.ci_check([_run()], truncated=False),
        mv.up_to_date_check(0),
        mv.human_check("User", ["User"]),
        mv.sensitive_check(["a.py"], _risk()),
        mv.size_check(10, 100),
    ]


def test_everything_passing_and_an_approving_review_is_clean():
    v = mv.decide(_good(), event="APPROVE", coverage_complete=True)
    assert v.state == mv.CLEAN
    assert v.status_field() == {"state": "clean", "failed": [], "vetoed": False}


@pytest.mark.parametrize(
    "bad",
    [
        mv.ci_check([_run(conclusion="failure")], truncated=False),
        mv.ci_check([_run(status="in_progress", conclusion=None)], truncated=False),
        mv.ci_check([], truncated=False),
        mv.ci_check(None, truncated=False),
        mv.ci_check([_run()], truncated=True),
        mv.up_to_date_check(3),
        mv.up_to_date_check(None),
        mv.human_check("Bot", ["User"]),
        mv.human_check("User", ["User", "Bot"]),
        mv.human_check("User", [None]),
        mv.human_check("User", None),
        mv.sensitive_check([".github/workflows/ci.yml"], _risk()),
        mv.sensitive_check(["a.py"], _risk("elevated")),
        mv.sensitive_check(["a.py"], None),
        mv.size_check(101, 100),
        mv.size_check(None, 100),
    ],
)
def test_a_failed_or_unreadable_check_is_never_clean(bad):
    # An approving model cannot clear a failed or unevaluated check.
    v = mv.decide(
        [*_good()[:0], bad, *_good()[1:]], event="APPROVE", coverage_complete=True
    )
    assert v.state == mv.NEEDS_REVIEW
    assert bad in v.blockers


def test_the_review_can_only_veto():
    for kwargs in (
        {"event": "COMMENT", "coverage_complete": True},
        {"event": "APPROVE", "coverage_complete": False},
        {"event": "APPROVE", "coverage_complete": True, "review_error": "key refused"},
    ):
        v = mv.decide(_good(), **kwargs)
        assert v.state == mv.NEEDS_REVIEW
        assert v.vetoed_by
    v = mv.decide(_good(), event="REQUEST_CHANGES", coverage_complete=True)
    assert v.state == mv.CHANGES_REQUESTED


def test_our_own_check_runs_do_not_count_as_ci():
    own = _run(name="atlas-reviewer review", conclusion="neutral")
    assert mv.ci_check([own], truncated=False).passed is None
    assert mv.ci_check([own, _run()], truncated=False).ok


def test_a_skipped_or_neutral_run_passes():
    assert mv.ci_check(
        [_run(conclusion="skipped"), _run(conclusion="neutral")], truncated=False
    ).ok


def test_status_payload_maps_states_and_rejects_foreign_values():
    ok = mv.status_payload({"state": "clean", "failed": [], "vetoed": False})
    assert ok == {
        "state": "success",
        "context": "atlas/verdict",
        "description": "clean: every rule-based check passed and the review raised nothing",
    }
    waiting = mv.status_payload(
        {"state": "needs_review", "failed": [mv.CI, mv.SIZE], "vetoed": True}
    )
    assert waiting is not None and waiting["state"] == "pending"
    assert len(waiting["description"]) <= 140
    failed = mv.status_payload(
        {"state": "changes_requested", "failed": [], "vetoed": True}
    )
    assert failed is not None and failed["state"] == "failure"
    for junk in (
        None,
        "clean",
        {"state": "approved", "failed": []},
        {"state": "clean", "failed": ["<script>"]},
        {"state": "clean", "failed": "ci"},
    ):
        assert mv.status_payload(junk) is None


class _Github:
    def __init__(self, **over):
        self.over = over

    def _get(self, key, default):
        value = self.over.get(key, default)
        if isinstance(value, Exception):
            raise value
        return value

    def list_check_runs(self, repo, sha):
        return self._get("runs", Listing((_run(),), False, 1))

    def get_compare(self, repo, base, head):
        return self._get("compare", {"behind_by": 0})

    def list_pull_commits(self, repo, number):
        return self._get("commits", Listing(({"author": {"type": "User"}},), False, 1))


def _gather(github, pull=None, **kw):
    pull = pull or {"base": {"ref": "main"}, "user": {"type": "User"}}
    args = {"paths": ["a.py"], "lines": 5, "risk": _risk()}
    args.update(kw)
    return mv.gather(github, "o/r", 1, "a" * 40, pull, **args)


def test_gather_passes_on_a_healthy_change():
    assert all(c.ok for c in _gather(_Github()))


def test_gather_turns_every_failed_read_into_an_unknown():
    boom = RuntimeError("secret-token-in-message")
    github = _Github(runs=boom, compare=boom, commits=boom)
    logged = []
    checks = _gather(github, log=logged.append)
    unknown = {c.name for c in checks if c.passed is None}
    assert unknown == {mv.CI, mv.UP_TO_DATE, mv.HUMAN}
    assert logged and all("secret-token" not in m for m in logged)


def test_gather_reads_a_behind_head_and_a_bot_commit():
    github = _Github(
        compare={"behind_by": 2},
        commits=Listing(({"author": {"type": "Bot"}},), False, 1),
    )
    by_name = {c.name: c for c in _gather(github)}
    assert by_name[mv.UP_TO_DATE].passed is False
    assert by_name[mv.HUMAN].passed is False


def _config(text: str):
    return read_repo_config(source_tarball({"REVIEW.md": text.encode()}, top="x")).risk


def test_repo_config_reads_the_opt_in_and_the_cap():
    read = _config("review_merge_verdict: on\nreview_merge_verdict_max_lines: 250\n")
    assert read.merge_verdict is True and read.merge_max_lines == 250
    assert read.note == ""
    assert _config("").merge_verdict is None


@pytest.mark.parametrize(
    "text",
    [
        "review_merge_verdict: maybe\n",
        "review_merge_verdict: on\nreview_merge_verdict: off\n",
        "review_merge_verdict_max_lines: 0\n",
        "review_merge_verdict_max_lines: 10001\n",
        "review_merge_verdict_max_lines: 12abc\n",
        "review_merge_verdict_max_lines: 5\nreview_merge_verdict_max_lines: 6\n",
    ],
)
def test_an_unusable_verdict_line_is_ignored_with_a_note(text):
    read = _config(text)
    assert read.merge_verdict is None and read.merge_max_lines is None
    assert read.note


def test_a_verdict_note_never_names_a_path():
    verdict = mv.decide(
        [mv.sensitive_check([".github/workflows/x.yml"], _risk())],
        event="APPROVE",
        coverage_complete=True,
    )
    assert ".github" not in verdict.note
    assert verdict.status_description.startswith("needs review")


# -- the poster publishes it, best effort --

import dataclasses

from atlas_reviewer.service import before_send
from atlas_reviewer.service_post import PostLedger, ReviewPoster

from .test_service_post_refused import (
    EVENT,
    REPORT,
    SHA,
    GitHub,
    Tokens,
)


@pytest.fixture
def _hook():
    token = before_send.set(lambda: True)
    yield
    before_send.reset(token)


def _poster(tmp_path, github, status_tokens):
    return ReviewPoster(
        github,
        Tokens(),
        PostLedger(tmp_path / "posted.json"),
        lambda text: text,
        bot_login="code-quality-atlas[bot]",
        status_tokens=status_tokens,
    )


CLEAN_REPORT = dataclasses.replace(
    REPORT,
    findings=(),
    merge_verdict={"state": "clean", "failed": [], "vetoed": False},
)


def test_a_posted_review_publishes_the_verdict_status(tmp_path, _hook):
    github = GitHub()
    _poster(tmp_path, github, Tokens()).post(EVENT, CLEAN_REPORT)
    [status] = github.writes(f"/statuses/{SHA}")
    assert status["context"] == "atlas/verdict"
    assert status["state"] == "success"


def test_no_opt_in_means_no_status(tmp_path, _hook):
    github = GitHub()
    _poster(tmp_path, github, Tokens()).post(
        EVENT, dataclasses.replace(REPORT, findings=())
    )
    assert github.writes("/statuses/") == []


def test_a_refused_status_write_does_not_fail_the_post(tmp_path, _hook):
    github = GitHub(status=403)
    assert _poster(tmp_path, github, Tokens()).post(EVENT, CLEAN_REPORT) is False
    assert len(github.writes("/statuses/")) == 1


def test_a_missing_status_token_publishes_nothing(tmp_path, _hook):
    github = GitHub()
    assert _poster(tmp_path, github, None).post(EVENT, CLEAN_REPORT) is False
    assert github.writes("/statuses/") == []


def test_an_errored_review_publishes_no_verdict(tmp_path, _hook):
    github = GitHub()
    report = dataclasses.replace(CLEAN_REPORT, review_error="model key refused")
    _poster(tmp_path, github, Tokens()).post(EVENT, report)
    assert github.writes("/statuses/") == []


def test_the_status_line_carries_the_verdict_and_the_service_reads_it():
    from atlas_reviewer.service_run import _merge_verdict

    verdict = mv.decide(_good(), event="APPROVE", coverage_complete=True)
    assert (
        _merge_verdict({"merge_verdict": verdict.status_field()})
        == verdict.status_field()
    )
    assert _merge_verdict({}) is None
