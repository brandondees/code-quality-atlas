# SPDX-License-Identifier: MIT
"""The requester gate in the webhook handler (issue #1052, slice 2): the
comment trigger decides who may ask through the per-repo policy read
from the **default branch**, with the collaborator-permission lookup the
policy names, the self-loop guard ahead of every policy check, and the
shared read budget the policy reads and the head read live inside.

Every lookup is faked: the tests carry no GitHub call. The default
policy -- no ``review_requesters`` line, no command login -- admits the
user-owned repository's owner and no one else, which is the D105
behavior unchanged."""

import dataclasses
import hashlib
import hmac
import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer.budget import DailySpend, no_installation_cap
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.service import (
    HEAD_READ_REASON,
    NO_ADMISSION_DEPS,
    CommentHead,
    ServiceConfig,
    ServiceError,
    config_from_env,
    handle_delivery,
)
from atlas_reviewer.service_admit import REVIEW_COMMAND
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.telemetry import Telemetry

SECRET = "webhook-secret-value"
SHA_B = "b" * 40
REPO = "brandondees/code-quality-atlas"
OWNER = "brandondees"
BOT = "code-quality-atlas[bot]"
APP_SLUG = "code-quality-atlas"
POLICY_MD = "review_requesters: owner, permission:write, user:alice, team:o/r\n"
BAD_POLICY_MD = "review_requesters: owner, anyone\n"
PROSE_MD = "# Review guide\n\nNo policy lines here.\n"


def _comment_body(
    *,
    repo=REPO,
    number=7,
    body=REVIEW_COMMAND,
    login=OWNER,
    association="OWNER",
    state="open",
    draft=False,
    owner_login=OWNER,
    owner_type="User",
) -> bytes:
    payload = {
        "action": "created",
        "repository": {
            "full_name": repo,
            "default_branch": "main",
            "owner": {"login": owner_login, "type": owner_type},
        },
        "issue": {
            "number": number,
            "state": state,
            "draft": draft,
            "pull_request": {"html_url": f"https://github.com/{repo}/pull/{number}"},
        },
        "comment": {
            "body": body,
            "created_at": "2026-12-02T20:00:00Z",
            "author_association": association,
            "user": {"login": login},
        },
        "installation": {"id": 42},
    }
    return json.dumps(payload).encode()


def _headers(body: bytes) -> dict[str, str]:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {
        "X-GitHub-Event": "issue_comment",
        "X-Hub-Signature-256": f"sha256={digest}",
    }


def _config(tmp_path: Path, **overrides) -> ServiceConfig:
    defaults = {
        "secret": SECRET,
        "allowlist": frozenset({REPO}),
        "state_dir": tmp_path,
        "host": "127.0.0.1",
        "port": 0,
    }
    defaults.update(overrides)
    return ServiceConfig(**defaults)


def _reader(review_md: str | None = None, *, seen: list[tuple[str, str]] | None = None):
    def read(repo: str, branch: str) -> bytes | None:
        if seen is not None:
            seen.append((repo, branch))
        return None if review_md is None else review_md.encode()

    return read


def _permissions(
    answer: str | None = "write",
    *,
    seen: list[tuple[str, str]] | None = None,
    raise_error: Exception | None = None,
):
    def read(repo: str, login: str) -> str:
        if seen is not None:
            seen.append((repo, login))
        if raise_error is not None:
            raise raise_error
        if answer is None:
            raise RuntimeError("no role known")
        return answer

    return read


def _head_reader(head_sha: str = SHA_B, state="open", draft=False):
    def read(repo: str, number: int) -> CommentHead:
        return CommentHead(head_sha, state, draft)

    return read


def _deliver(
    config,
    board,
    body,
    *,
    head_reader=None,
    admission_reader=None,
    permission_reader=None,
    classifier=None,
    telemetry=None,
    spend=None,
):
    return handle_delivery(
        "POST",
        "/webhook",
        _headers(body),
        body,
        config,
        board,
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS,
            comment_head_reader=head_reader,
            admission_reader=admission_reader,
            permission_reader=permission_reader,
            classifier=classifier,
            telemetry=telemetry,
            spend=spend,
        ),
    )


def test_the_default_policy_admits_the_user_repo_owner_without_a_permission_read(
    tmp_path,
):
    """No policy line, no command login: the owner's comment queues on
    the payload's own facts. The permission reader is never touched --
    the default policy needs no lookup, so an unconfigured deployment
    behaves exactly as D105 left it. The policy's source is still read
    once -- the gate cannot know the line is absent without reading the
    file -- and the read gets the payload's default branch. Mutant: the
    gate demanding a permission read before deciding, which costs one
    read per owner comment."""
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    admission_seen: list[tuple[str, str]] = []
    permission_seen: list[tuple[str, str]] = []
    result = _deliver(
        config,
        board,
        _comment_body(),
        head_reader=_head_reader(),
        admission_reader=_reader(PROSE_MD, seen=admission_seen),
        permission_reader=_permissions(seen=permission_seen),
    )
    assert result.body == b"queued\n"
    assert board.states() == ((SHA_B, JobState.QUEUED),)
    assert admission_seen == [(REPO, "main")]
    assert permission_seen == []


def test_the_default_policy_denies_anyone_else(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login="someone-else", association="MEMBER"),
        head_reader=_head_reader(),
        admission_reader=_reader(PROSE_MD),
    )
    assert result.detail == "ignored:commenter"
    assert board.states() == ()


def test_a_maintainer_passes_a_permission_entry(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    permission_seen: list[tuple[str, str]] = []
    result = _deliver(
        config,
        board,
        _comment_body(login="maintainer-1", association="MEMBER"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("maintain", seen=permission_seen),
    )
    assert result.body == b"queued\n"
    assert permission_seen == [(REPO, "maintainer-1")]


def test_a_permission_read_below_the_floor_denies(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login="triager-1"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions("triage"),
    )
    assert result.detail == "ignored:commenter"
    assert board.states() == ()


def test_a_failed_permission_read_denies_and_records_the_gap(tmp_path):
    """A permission read that fails counts as \"doesn't match\": the
    comment is denied, the gap is on the telemetry, and nothing goes to
    GitHub. Mutant: the failed read read as \"matches\", which queues a
    paid review on a broken lookup."""
    config = _config(tmp_path, app_slug=APP_SLUG)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login="maintainer-1"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(raise_error=RuntimeError("github down")),
        telemetry=telemetry,
    )
    assert result.detail == "ignored:commenter"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert [e.fields["reason"] for e in skips] == ["commenter"]
    assert "github down" in skips[0].error


def test_a_missing_permission_reader_denies_a_permission_policy(tmp_path):
    """The policy names ``permission:`` and no reader is configured --
    the App credentials are absent -- so the lookup cannot happen and
    the requester does not pass: fail closed, with the gap named."""
    config = _config(tmp_path, app_slug=APP_SLUG)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login="maintainer-1"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        telemetry=telemetry,
    )
    assert result.detail == "ignored:commenter"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert skips and "no collaborator-permission reader" in skips[0].error


def test_a_malformed_policy_line_falls_back_to_the_default(tmp_path):
    """Fail closed: the unusable line is ignored whole and the default
    -- the owner -- stands, so a typo can never leave a widened policy.
    The unusable line's note is on the telemetry; nothing goes to
    GitHub."""
    config = _config(tmp_path, app_slug=APP_SLUG)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")
    maintainer = _deliver(
        config,
        board,
        _comment_body(login="maintainer-1"),
        head_reader=_head_reader(),
        admission_reader=_reader(BAD_POLICY_MD),
        permission_reader=_permissions("admin"),
        telemetry=telemetry,
    )
    assert maintainer.detail == "ignored:commenter"
    owner = _deliver(
        config,
        board,
        _comment_body(),
        head_reader=_head_reader(),
        admission_reader=_reader(BAD_POLICY_MD),
        permission_reader=_permissions("admin"),
    )
    assert owner.body == b"queued\n"
    admissions = [e for e in telemetry.events if e.step == "repo admission"]
    assert admissions and "review_requesters" in admissions[0].error
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_the_policy_is_read_from_the_payloads_default_branch(tmp_path):
    """The policy source is the default branch the payload names -- never
    a PR head, which the requester could control. Mutant: the gate
    reading the PR's head ref, which would let a PR's own REVIEW.md
    widen its admission."""
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    admission_seen: list[tuple[str, str]] = []
    _deliver(
        config,
        board,
        _comment_body(login="maintainer-1"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD, seen=admission_seen),
        permission_reader=_permissions("maintain"),
    )
    assert admission_seen == [(REPO, "main")]


def test_the_guard_drops_the_apps_own_bot_before_any_policy(tmp_path):
    """A delivery whose requester is the App's own bot login is dropped
    before any policy check -- before the reads and before the decision,
    so no repo configuration is even consulted for it. The entry
    grammar could not name the bot anyway -- a GitHub login carries no
    bracket -- so the bot's only way in would be a decoy login, which
    the guard blocks too. Mutant: the guard after the policy, which
    spends the reads on a delivery whose answer was already fixed."""
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login=BOT),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:self"
    assert board.states() == ()


def test_the_guard_lowercases_the_apps_bot_login(tmp_path):
    """The bot login is derived from the slug and compared without
    case, like every login comparison: a mixed-case
    ``ATLAS_GITHUB_APP_SLUG`` must not disable the guard. Mutant: the
    derivation keeping the operator's casing, which lets the bot's own
    delivery through to the policy."""
    config = _config(tmp_path, app_slug="Code-Quality-Atlas")
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login="CODE-QUALITY-ATLAS[bot]"),
        head_reader=_head_reader(),
        admission_reader=_reader(PROSE_MD),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:self"
    assert board.states() == ()


def test_the_guard_runs_before_any_read(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    admission_seen: list[tuple[str, str]] = []
    result = _deliver(
        config,
        board,
        _comment_body(login=BOT),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD, seen=admission_seen),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:self"
    assert admission_seen == []


def test_an_unset_app_slug_leaves_the_guard_with_no_bot_login(tmp_path):
    """A deployment that names no App slug cannot derive the bot login,
    so the guard blocks nothing -- the explicit gap of a deployment that
    never told the service who it is, not a silent block of everyone.
    The policy here names no permission entry, so the bot's only path in
    would have been the ``user:`` entry naming it, which does not
    exist."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(login=BOT),
        head_reader=_head_reader(),
        admission_reader=_reader("review_requesters: user:alice\n"),
        permission_reader=_permissions(),
    )
    assert result.detail == "ignored:commenter"
    assert board.states() == ()


def test_a_denial_costs_no_head_read(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    head_seen: list[tuple[str, int]] = []

    def head(repo: str, number: int) -> CommentHead:
        head_seen.append((repo, number))
        return CommentHead(SHA_B, "open", False)

    _deliver(
        config,
        board,
        _comment_body(login="someone-else"),
        head_reader=head,
        admission_reader=_reader(PROSE_MD),
    )
    assert head_seen == []
    assert board.states() == ()


def test_a_permission_read_past_the_budget_is_given_up_on_and_denies(
    tmp_path, monkeypatch
):
    """The requester policy's lookup runs inside the handler's shared
    read budget: a permission read that outlives it is given up on, the
    comment is denied with the gap and the ``timed_out`` flag, and the
    head read is never attempted -- the handler's occupancy stays
    bounded however many reads the gate makes. Mutant: the lookup
    unbounded, which hangs the handler past GitHub's response window;
    or the timeout read as \"doesn't match\" without its record, which
    denies silently."""
    import threading

    import atlas_reviewer.service as service_module

    shipped_budget = service_module._READ_BUDGET_S
    release = threading.Event()

    def slow_permission(repo: str, login: str) -> str:
        release.wait(30)
        return "maintain"

    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    try:
        config = _config(tmp_path, app_slug=APP_SLUG)
        telemetry = Telemetry(SystemClock())
        board = Board(tmp_path / "queue.json")
        head_seen: list[tuple[str, int]] = []

        def head(repo: str, number: int) -> CommentHead:
            head_seen.append((repo, number))
            return CommentHead(SHA_B, "open", False)

        result = _deliver(
            config,
            board,
            _comment_body(login="maintainer-1"),
            head_reader=head,
            admission_reader=_reader(POLICY_MD),
            permission_reader=slow_permission,
            telemetry=telemetry,
        )
        assert result.detail == "ignored:permission-read"
        assert board.states() == ()
        assert head_seen == []
        skips = [e for e in telemetry.events if e.step == "review skipped"]
        assert [e.fields["reason"] for e in skips] == ["permission-read"]
        assert skips[0].fields.get("timed_out") == "1"
        assert "collaborator permission read" in skips[0].error
    finally:
        release.set()
    assert shipped_budget >= 1.0


def test_a_spend_refusal_costs_no_policy_read(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    spend = DailySpend(tmp_path, Decimal(10), cap_for=no_installation_cap)
    spend.record(REPO, Decimal(100), 4)
    board = Board(tmp_path / "queue.json")
    admission_seen: list[tuple[str, str]] = []
    result = _deliver(
        config,
        board,
        _comment_body(),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD, seen=admission_seen),
        permission_reader=_permissions(),
        spend=spend,
    )
    assert result.detail.startswith("ignored:")
    assert admission_seen == []
    assert board.states() == ()


def test_a_command_login_default_needs_no_lookups(tmp_path):
    """The operator's command login is the default policy: the named
    login's comment queues with no read, and the owner's own comment no
    longer triggers."""
    config = _config(tmp_path, app_slug=APP_SLUG, review_command_login="ReleaseBot")
    board = Board(tmp_path / "queue.json")
    bot = _deliver(
        config,
        board,
        _comment_body(login="releasebot", association="NONE"),
        head_reader=_head_reader(),
        admission_reader=_reader(PROSE_MD),
        permission_reader=_permissions(),
    )
    assert bot.body == b"queued\n"
    owner = _deliver(
        config,
        board,
        _comment_body(login=OWNER, association="OWNER"),
        head_reader=_head_reader(),
        admission_reader=_reader(PROSE_MD),
        permission_reader=_permissions(),
    )
    assert owner.detail == "ignored:commenter"
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_a_repo_user_entry_admits_a_named_login_without_a_permission_read(tmp_path):
    config = _config(tmp_path, app_slug=APP_SLUG)
    board = Board(tmp_path / "queue.json")
    permission_seen: list[tuple[str, str]] = []
    result = _deliver(
        config,
        board,
        _comment_body(login="alice", association="NONE"),
        head_reader=_head_reader(),
        admission_reader=_reader(POLICY_MD),
        permission_reader=_permissions(seen=permission_seen),
    )
    assert result.body == b"queued\n"
    assert permission_seen == []


def test_the_permission_reader_builder_needs_app_credentials(tmp_path):
    import atlas_reviewer.service as service_module

    config = _config(tmp_path)
    reader, reason = service_module._permission_reader(config, {})
    assert reader is None
    assert "ATLAS_GITHUB_APP_ID" in reason


def test_config_from_env_reads_and_validates_the_app_slug():
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_GITHUB_APP_SLUG": " code-quality-atlas ",
    }
    assert config_from_env(env).app_slug == "code-quality-atlas"
    with pytest.raises(ServiceError):
        config_from_env(
            {
                "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
                "ATLAS_SERVICE_PROVIDER": "offline",
                "ATLAS_GITHUB_APP_SLUG": "bad slug!",
            }
        )


def test_the_classification_gets_what_the_policy_reads_left(tmp_path, monkeypatch):
    """The comment path's keep-or-cancel classification runs on what is
    left of the handler's shared read budget after the policy's reads --
    the same budget arithmetic the pull-request path uses, keyed on the
    monotonic read start, not on the telemetry's elapsed clock. Mutant:
    the telemetry's elapsed time passed where a monotonic timestamp
    belongs, which makes the remaining budget hugely negative, so the
    classification is refused as pre-spent on every comment delivery
    instead of being given its real share (#1064)."""
    import threading

    import atlas_reviewer.service as service_module
    from atlas_reviewer.domain import PrEvent

    shipped_budget = service_module._READ_BUDGET_S
    release = threading.Event()

    def slow_admission(repo: str, branch: str) -> bytes | None:
        time.sleep(0.1)
        return PROSE_MD.encode()

    def blocked_classifier(running, new):
        release.wait(30)

    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    try:
        config = _config(tmp_path, app_slug=APP_SLUG)
        telemetry = Telemetry(SystemClock())
        board = Board(tmp_path / "queue.json")
        board.enqueue(PrEvent(REPO, 7, "a" * 40))
        job = board.claim()
        assert job is not None
        result = _deliver(
            config,
            board,
            _comment_body(),
            head_reader=_head_reader(),
            admission_reader=slow_admission,
            permission_reader=_permissions(),
            classifier=blocked_classifier,
            telemetry=telemetry,
        )
        assert result.body == b"kept\n"
        decisions = [e for e in telemetry.events if e.step == "head change"]
        assert len(decisions) == 1
        assert decisions[0].fields.get("timed_out") == "1"
        assert "classification" in decisions[0].error
    finally:
        release.set()
    assert shipped_budget >= 1.0


def test_an_exhausted_budget_starts_no_read(tmp_path, monkeypatch):
    """A read the shared budget cannot pay for does not start: the
    policy read that spends the budget leaves the head read nothing, and
    an exhausted budget yields the timeout outcome without ever calling
    the reader -- deterministically, not by winning a race between the
    worker's start and a zero join. Mutant: the zero-budget worker
    started anyway, which fires the read its budget refused (#1059
    round 2)."""
    import threading

    import atlas_reviewer.service as service_module

    shipped_budget = service_module._READ_BUDGET_S
    release = threading.Event()

    def over_budget_admission(repo: str, branch: str) -> bytes | None:
        release.wait(30)
        return PROSE_MD.encode()

    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    try:
        config = _config(tmp_path, app_slug=APP_SLUG)
        telemetry = Telemetry(SystemClock())
        board = Board(tmp_path / "queue.json")
        head_seen: list[tuple[str, int]] = []

        def head(repo: str, number: int) -> CommentHead:
            head_seen.append((repo, number))
            return CommentHead(SHA_B, "open", False)

        result = _deliver(
            config,
            board,
            _comment_body(),
            head_reader=head,
            admission_reader=over_budget_admission,
            permission_reader=_permissions(),
            telemetry=telemetry,
        )
        assert result.detail == f"ignored:{HEAD_READ_REASON}"
        assert board.states() == ()
        assert head_seen == []
        skips = [e for e in telemetry.events if e.step == "review skipped"]
        assert [e.fields["reason"] for e in skips] == [HEAD_READ_REASON]
        assert skips[0].fields.get("timed_out") == "1"
    finally:
        release.set()
    assert shipped_budget >= 1.0


def test_a_zero_budget_starts_no_worker():
    """The bounded call's own contract: a budget of zero (or less) is
    the timeout outcome with no worker started at all -- the read its
    budget refuses is never issued. Mutant: the worker started before
    the join, whose result a fast reader can still land inside the
    zero-length wait."""
    import atlas_reviewer.service as service_module

    calls: list[int] = []

    def reader() -> str:
        calls.append(1)
        return "answer"

    result, gap, timed_out = service_module._call_bounded(reader, budget_s=0.0)
    assert result is None
    assert timed_out is True
    assert gap
    assert calls == []
