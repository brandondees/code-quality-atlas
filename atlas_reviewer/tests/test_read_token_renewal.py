# SPDX-License-Identifier: MIT
"""A review that outlives its first GitHub token reads on with a new one
(issue #1391), for a local child and for a worker's."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from atlas_reviewer import service_dispatch
from atlas_reviewer.cli import _review_tokens
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_api import GitHubClient
from atlas_reviewer.http import HttpResponse, UrllibTransport
from atlas_reviewer.merge_verdict import decide, gather
from atlas_reviewer.service_jobinputs import (
    JobInputs,
    JobInputsError,
    JobRegistry,
    inputs_from_json,
    inputs_to_json,
)
from atlas_reviewer.service_run import (
    APP_KEY_ENV,
    MODE_AGENTIC,
    READ_TOKEN_ENV,
    READ_TOKEN_FILE_ENV,
    RunConfig,
    make_runner,
)

HEAD = "a" * 40
EVENT = PrEvent("example-org/example-app", 7, HEAD)
RUN_TOKEN = "t" * 32
PULL = {
    "base": {"ref": "main"},
    "commits": 1,
    "user": {"type": "User"},
}


class GitHubPastTheHour:
    """GitHub once the token `first` has expired."""

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        if headers["Authorization"] == "Bearer first":
            return HttpResponse(401, {}, b'{"message": "Bad credentials"}')
        if "/check-runs" in url:
            run = {"name": "test", "status": "completed", "conclusion": "success"}
            answer = {"check_runs": [{**run, "app": {"slug": "github-actions"}}]}
        elif "/compare/" in url:
            answer = {"behind_by": 0}
        else:
            answer = [{"author": {"type": "User"}}]
        return HttpResponse(200, {}, json.dumps(answer).encode())


class LateChild:
    """A child whose lenses run past the first token's hour. It ends when the
    renewed token is there, or after `patience_s`, and then makes the merge
    verdict's three GitHub reads as the real child does."""

    def __init__(self, patience_s: float = 10.0) -> None:
        self.patience_s = patience_s
        self.log: list[str] = []
        self.env: dict[str, str] = {}
        self.checks = ()

    def __call__(self, argv, env, stdout, stderr):
        self.env = dict(env)
        self.renewed = Path(env[READ_TOKEN_FILE_ENV])
        assert not self.renewed.exists()
        self.ends = time.monotonic() + self.patience_s
        return self

    pid = 0

    def poll(self):
        if not self.renewed.exists() and time.monotonic() < self.ends:
            return None
        if self.renewed.exists():
            assert self.renewed.stat().st_mode & 0o777 == 0o600
        tokens = _review_tokens(self.env, EVENT, False, UrllibTransport())
        self.checks = gather(
            GitHubClient(GitHubPastTheHour(), tokens),
            EVENT.repo,
            EVENT.pr_number,
            HEAD,
            PULL,
            paths=["calc.py"],
            lines=2,
            risk=None,
            log=self.log.append,
        )
        return 3  # no draft: only the reads matter here


def passed(child):
    return [check.passed for check in child.checks[:3]]


def config(tmp_path):
    return RunConfig("offline", False, tmp_path, MODE_AGENTIC)


def test_a_local_review_past_the_hour_reads_with_a_new_token(tmp_path):
    minted = iter(["first", "second"])
    child = LateChild()
    make_runner(
        config(tmp_path),
        {APP_KEY_ENV: "the App's private key"},
        popen=child,
        read_token=lambda _env, _event: (next(minted, "third"), ""),
        token_refresh_s=0.05,
    )(EVENT, threading.Event())
    assert passed(child) == [True, True, True], child.log
    # The one credential it was given is the read token, and the file that
    # held the renewed one is gone.
    assert child.env[READ_TOKEN_ENV] == "first"
    assert APP_KEY_ENV not in child.env
    assert not list(tmp_path.rglob("read-token*"))


def test_a_worker_review_past_the_hour_asks_the_coordinator_again(
    tmp_path, monkeypatch
):
    answers = iter([JobInputs("first"), JobInputs("second", token_is_new=True)])
    child = LateChild()
    worker = service_dispatch.worker_runner(
        config(tmp_path),
        {},
        "http://coordinator",
        deadline_s=60,
        fetch=lambda _url, _token: next(answers, JobInputs()),
        popen=child,
        token_refresh_s=0.05,
    )
    service_dispatch.current_token.set(RUN_TOKEN)
    try:
        worker(EVENT, threading.Event())
    finally:
        service_dispatch.current_token.set("")
    assert passed(child) == [True, True, True], child.log


@pytest.mark.parametrize(
    "again",
    [
        JobInputsError("could not reach the coordinator: down"),
        # The coordinator could not mint, and answers with the older token.
        JobInputs("minted at submit"),
    ],
)
def test_a_failed_renewal_never_makes_a_check_pass(tmp_path, capsys, again):
    asked = []

    def fetch(_url, _token):
        asked.append(1)
        if len(asked) == 1:
            return JobInputs("first", token_is_new=True)
        if isinstance(again, Exception):
            raise again
        return again

    child = LateChild(patience_s=0.5)
    worker = service_dispatch.worker_runner(
        config(tmp_path),
        {},
        "http://coordinator",
        deadline_s=60,
        fetch=fetch,
        popen=child,
        token_refresh_s=0.05,
    )
    service_dispatch.current_token.set(RUN_TOKEN)
    try:
        worker(EVENT, threading.Event())
    finally:
        service_dispatch.current_token.set("")
    assert passed(child) == [None, None, None]
    verdict = decide(
        child.checks, event="APPROVE", coverage_complete=True, review_error=""
    )
    assert verdict.state == "needs_review"
    # Both logs name the cause: the child's reads and the parent's renewal.
    assert len(asked) > 2
    assert len(child.log) == 3
    assert all("the read token was refused; it has expired" in m for m in child.log)
    assert capsys.readouterr().err.count("read token was not renewed") == 1


def test_the_coordinator_says_whether_the_token_it_sends_is_new():
    registry = JobRegistry()
    registry.put(RUN_TOKEN, JobInputs("submit"), refresh=lambda: "fresh")
    sent = registry.answer(RUN_TOKEN)
    assert inputs_from_json(inputs_to_json(sent)) == JobInputs(
        "fresh", token_is_new=True
    )
    registry.put(RUN_TOKEN, JobInputs("submit"), refresh=lambda: "")
    assert registry.answer(RUN_TOKEN) == JobInputs("submit")
    # A coordinator from before the field does not say, so it is not new.
    assert not inputs_from_json({"token": "x"}).token_is_new
