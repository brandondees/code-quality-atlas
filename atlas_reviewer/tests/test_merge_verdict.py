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


@pytest.mark.parametrize(
    "path",
    [
        "web/package-lock.json",
        "apps/x/yarn.lock",
        "atlas_reviewer/requirements.txt",
        "svc/go.sum",
        "crates/a/Cargo.lock",
        "deploy/docker-compose.yml",
        "deploy/fly.toml",
        "pkg/package.json",
        "pyproject.toml",
        "tools/Makefile",
        "crates/a/Cargo.toml",
        "svc/Gemfile",
        "svc/pom.xml",
        "REVIEW.md",
        "sub/CLAUDE.md",
        "infra/main.tf",
        ".gitlab-ci.yml",
        "svc/db/migrate/001.rb",
    ],
)
def test_sensitive_files_count_at_any_depth(path):
    assert mv.sensitive_check([path], _risk()).passed is False


def test_an_ordinary_nested_file_is_not_sensitive():
    assert mv.sensitive_check(["src/pkg/mod.py", "docs/a.md"], _risk()).ok


def test_binary_sections_are_found():
    assert mv.has_binary_section(
        "diff --git a/x b/x\nBinary files a/x and b/x differ\n"
    )
    assert not mv.has_binary_section("diff --git a/x b/x\n+text\n")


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
    for name in ("atlas-reviewer", "atlas-reviewer review"):
        own = _run(name=name, conclusion="neutral")
        assert mv.ci_check([own], truncated=False).passed is None
        assert mv.ci_check([own, _run()], truncated=False).ok


def test_a_repos_own_job_with_a_similar_name_still_counts():
    lookalike = _run(name="Code Quality Atlas lint", conclusion="failure")
    assert mv.ci_check([lookalike, _run()], truncated=False).passed is False


def test_a_skipped_or_neutral_run_passes():
    assert mv.ci_check(
        [_run(conclusion="skipped"), _run(conclusion="neutral")], truncated=False
    ).ok


def test_status_payload_maps_states_and_rejects_foreign_values():
    ok = mv.status_payload({"state": "clean", "failed": [], "vetoed": False})
    assert ok == {
        "state": "success",
        "context": "atlas/verdict",
        "description": "clean: every rule-based check passed and the review raised "
        "nothing that sets a verdict",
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
    pull = pull or {"base": {"ref": "main"}, "user": {"type": "User"}, "commits": 1}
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


def test_gather_does_not_trust_a_commit_list_shorter_than_the_pr_count():
    pull = {"base": {"ref": "main"}, "user": {"type": "User"}, "commits": 300}
    by_name = {c.name: c for c in _gather(_Github(), pull=pull)}
    assert by_name[mv.HUMAN].passed is None


def test_gather_accepts_a_commit_list_matching_the_pr_count():
    pull = {"base": {"ref": "main"}, "user": {"type": "User"}, "commits": 1}
    assert {c.name: c for c in _gather(_Github(), pull=pull)}[mv.HUMAN].ok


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
    # Its own note: the risk policy's note stays empty, so a typo here
    # cannot turn off the CI-bypass opt-in or the sensitivity check.
    assert read.merge_note
    assert read.note == ""


def test_a_verdict_note_never_names_a_path():
    verdict = mv.decide(
        [mv.sensitive_check([".github/workflows/x.yml"], _risk())],
        event="APPROVE",
        coverage_complete=True,
    )
    assert ".github" not in verdict.note
    assert verdict.note.startswith("merge verdict: needs review")


# -- the poster publishes it, best effort --

import dataclasses
import json

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ports import TransportTimeoutError
from atlas_reviewer.service import before_send
from atlas_reviewer.service_post import (
    PostLedger,
    ReviewPoster,
    post_key,
    publisher_from_env,
)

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


class _Answers(GitHub):
    """GitHub whose status writes answer with these codes in turn, then 201.
    ``None`` is a request that got no answer."""

    def __init__(self, *codes: int | None) -> None:
        super().__init__()
        self.codes = list(codes)

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        answer = super().request(method, url, headers, body, timeout_s, max_bytes)
        if "/statuses/" not in url or not self.codes:
            return answer
        code = self.codes.pop(0)
        if code is None:
            raise TransportTimeoutError("timed out")
        return HttpResponse(code, {}, b"{}")


@pytest.fixture
def _slept(monkeypatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr("atlas_reviewer.retry.time.sleep", slept.append)
    return slept


def _states(github: GitHub) -> list[object]:
    return [status["state"] for status in github.writes("/statuses/")]


CHANGES_REPORT = dataclasses.replace(
    REPORT, merge_verdict={"state": "changes_requested", "failed": [], "vetoed": True}
)


@pytest.mark.parametrize("answer", [502, 429, None])
def test_a_status_write_that_fails_in_passing_is_sent_again(
    tmp_path, _hook, _slept, answer
):
    """#1529: one bad answer lost the status for good, which blocks a merge
    that requires it."""
    github = _Answers(answer)
    poster = _poster(tmp_path, github, Tokens())
    assert poster.post(EVENT, CLEAN_REPORT) is False
    assert _states(github) == ["success", "success"]
    assert len(github.writes("/reviews")) == 1
    assert len(_slept) == 1
    # GitHub took it, so finding the review again sends nothing.
    assert poster.post(EVENT, CLEAN_REPORT) is True
    assert len(_states(github)) == 2


def test_a_rerun_that_disagrees_replaces_the_old_status(tmp_path, _hook, _slept):
    github = _Answers(201, 502)
    poster = _poster(tmp_path, github, Tokens())
    poster.post(EVENT, CLEAN_REPORT)
    poster.post(dataclasses.replace(EVENT, rerun=9), CHANGES_REPORT)
    assert _states(github) == ["success", "failure", "failure"]


@pytest.mark.parametrize("recorded", [True, False])
def test_a_review_posted_without_its_status_gets_it_on_the_next_post(
    tmp_path, _hook, recorded
):
    """The service died between the two writes: before the status, or
    before even the review was in the ledger."""
    github = GitHub()
    key = post_key(EVENT)
    if recorded:
        PostLedger(tmp_path / "posted.json").record(key, 9)
    poster = _poster(tmp_path, github, Tokens())
    if not recorded:
        poster._find = lambda event, marker: 9
    assert poster.post(EVENT, CLEAN_REPORT) is True
    assert _states(github) == ["success"]
    assert github.writes("/reviews") == []
    assert poster.post(EVENT, CLEAN_REPORT) is True
    assert len(_states(github)) == 1


def test_a_status_the_ledger_cannot_record_does_not_fail_the_post(
    tmp_path, _hook, capsys
):
    github = GitHub()
    poster = _poster(tmp_path, github, Tokens())
    record = poster._ledger.record

    def full(key, value):
        if key.endswith("verdict"):
            raise OSError("No space left on device")
        record(key, value)

    poster._ledger.record = full
    assert poster.post(EVENT, CLEAN_REPORT) is False
    assert _states(github) == ["success"]
    assert "status not recorded OSError" in capsys.readouterr().err


def test_a_status_token_mint_that_fails_in_passing_is_repeated(tmp_path, _hook, _slept):
    """The status is the first write that needs this token, so a mint that
    fails for a moment lost it just as well."""
    mints = [502, 201]

    class Gateway(GitHub):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if not url.endswith("/access_tokens"):
                return super().request(method, url, headers, body, timeout_s, max_bytes)
            token = {
                "token": "ghs_x",
                "expires_at": "2099-01-01T00:00:00Z",
                "permissions": {"statuses": "write"},
            }
            return HttpResponse(mints.pop(0), {}, json.dumps(token).encode())

    github = Gateway()
    poster = publisher_from_env(
        {
            "ATLAS_GITHUB_APP_ID": "1",
            "ATLAS_GITHUB_APP_PRIVATE_KEY": "pem",
            "ATLAS_GITHUB_INSTALLATION_ID": "1",
            "ATLAS_GITHUB_APP_SLUG": "code-quality-atlas",
        },
        frozenset({EVENT.repo}),
        tmp_path,
        transport=github,
        clock=SystemClock(),
    )
    poster._status_tokens._encode = lambda claims, key: "jwt"
    poster._publish_verdict(EVENT, CLEAN_REPORT)
    assert _states(github) == ["success"]
    assert mints == []


def test_a_refused_status_write_does_not_fail_the_post(tmp_path, _hook):
    github = GitHub(status=403)
    assert _poster(tmp_path, github, Tokens()).post(EVENT, CLEAN_REPORT) is False
    assert len(github.writes("/statuses/")) == 1


def test_a_refused_status_write_is_logged_with_its_code_only(tmp_path, _hook, capsys):
    github = GitHub(status=403)
    _poster(tmp_path, github, Tokens()).post(EVENT, CLEAN_REPORT)
    err = capsys.readouterr().err
    assert "merge verdict status not posted" in err
    assert "http=403" in err
    assert f"sha={SHA[:12]}" in err
    assert f"repo={EVENT.repo}" in err
    assert "Bearer" not in err and "api.github.com" not in err


def test_a_report_without_a_verdict_logs_why_no_status_was_posted(
    tmp_path, _hook, capsys
):
    github = GitHub()
    _poster(tmp_path, github, Tokens()).post(
        EVENT, dataclasses.replace(REPORT, findings=())
    )
    assert "no status posted: no verdict in report" in capsys.readouterr().err
    assert github.writes("/statuses/") == []


def test_an_unrecognised_verdict_logs_and_posts_nothing(tmp_path, _hook, capsys):
    github = GitHub()
    report = dataclasses.replace(CLEAN_REPORT, merge_verdict={"state": "odd"})
    _poster(tmp_path, github, Tokens()).post(EVENT, report)
    assert "no status posted: unusable verdict" in capsys.readouterr().err
    assert github.writes("/statuses/") == []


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


# -- the review command's wiring (`cli._with_merge_verdict`) --

from atlas_reviewer.cli import _with_merge_verdict
from atlas_reviewer.coordinator import synthesize

_ARGS = {"event": EVENT}


def _wired(
    config_text, *, diff="diff --git a/a.py b/a.py\n@@ -1 +1 @@\n-a\n+b\n", github=None
):
    config = read_repo_config(
        source_tarball({"REVIEW.md": config_text.encode()}, top="x")
    )
    review = synthesize([])
    return _with_merge_verdict(
        review,
        config,
        github or _Github(),
        EVENT,
        {"base": {"ref": "main"}, "user": {"type": "User"}, "commits": 1},
        diff,
        _risk(),
        lambda text: text,
    ), review


def test_the_wiring_does_nothing_without_the_opt_in():
    out, review = _wired("")
    assert out is review and out.merge_verdict is None


def test_the_wiring_attaches_a_verdict_and_a_note_when_opted_in():
    out, _ = _wired("review_merge_verdict: on\n")
    assert out.merge_verdict is not None
    assert "merge verdict" in out.selection_note


def test_the_wiring_counts_a_binary_change_as_unmeasured():
    diff = "diff --git a/l.so b/l.so\nBinary files a/l.so and b/l.so differ\n"
    out, _ = _wired("review_merge_verdict: on\n", diff=diff)
    assert mv.SIZE in out.merge_verdict.status_field()["failed"]


def test_an_unusable_risk_line_makes_the_sensitivity_check_unknown():
    out, _ = _wired(
        "review_merge_verdict: on\nreview_risk_paths: ,,,\nreview_risk_paths: x\n"
    )
    assert mv.SENSITIVE in out.merge_verdict.status_field()["failed"]


def test_one_bad_risk_entry_still_makes_the_sensitivity_check_unknown():
    """#1448: the good entries of the line apply, and the owner's rules were
    still not all read."""
    for entry in ("app/{id}/**", "/src/payments/**"):
        out, _ = _wired(
            f"review_merge_verdict: on\nreview_risk_paths: infra/**, {entry}\n"
        )
        assert mv.SENSITIVE in out.merge_verdict.status_field()["failed"], entry


def test_a_merge_line_typo_leaves_the_sensitivity_check_alone():
    out, _ = _wired("review_merge_verdict: on\nreview_merge_verdict_max_lines: 0\n")
    assert mv.SENSITIVE not in out.merge_verdict.status_field()["failed"]


def test_the_wiring_never_raises():
    class Broken:
        def __getattr__(self, name):
            raise RuntimeError("boom")

    out, _ = _wired("review_merge_verdict: on\n", github=Broken())
    # Every read failed, so every GitHub-backed check is unknown, not an error.
    assert out.merge_verdict is not None
    assert out.merge_verdict.state == mv.NEEDS_REVIEW
