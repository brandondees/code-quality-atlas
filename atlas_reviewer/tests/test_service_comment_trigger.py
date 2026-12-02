# SPDX-License-Identifier: MIT
"""The comment trigger (D105): an admitted `/atlas review` comment queues
the usual review of the pull request's current head; every other
``issue_comment`` delivery is ignored with a fixed reason."""

import hashlib
import hmac
import json
from decimal import Decimal
from pathlib import Path

from atlas_reviewer.budget import DailySpend, no_installation_cap
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.service import (
    HEAD_READ_REASON,
    ServiceConfig,
    _comment_head_reader,
    config_from_env,
    handle_delivery,
)
from atlas_reviewer.service_admit import (
    OWNER_ASSOCIATION,
    REVIEW_COMMAND,
    admit_comment,
)
from atlas_reviewer.service_queue import Board, JobState
from atlas_reviewer.telemetry import Telemetry

SECRET = "webhook-secret-value"
SHA_B = "b" * 40
REPO = "brandondees/code-quality-atlas"
OTHER = "other/repo"
OWNER = "brandondees"


def _comment_body(
    *,
    action="created",
    repo=REPO,
    number=7,
    body=REVIEW_COMMAND,
    login=OWNER,
    association=OWNER_ASSOCIATION,
    state="open",
    draft=False,
    include_draft=True,
    include_pull_request=True,
    include_comment=True,
    created_at="2026-12-02T20:00:00Z",
):
    comment = {
        "body": body,
        "created_at": created_at,
        "author_association": association,
        "user": {"login": login},
    }
    issue = {
        "number": number,
        "state": state,
        "pull_request": {"html_url": f"https://github.com/{repo}/pull/{number}"}
        if include_pull_request
        else None,
    }
    if include_draft:
        issue["draft"] = draft
    payload = {
        "action": action,
        "repository": {"full_name": repo},
        "issue": issue,
        "installation": {"id": 42},
    }
    if include_comment:
        payload["comment"] = comment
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


def _deliver(
    config,
    board,
    body,
    *,
    head_reader=None,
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
        comment_head_reader=head_reader,
        telemetry=telemetry,
        spend=spend,
    )


def _reader(seen: list[tuple[str, int]] | None = None):
    def read(repo: str, number: int) -> str:
        if seen is not None:
            seen.append((repo, number))
        return SHA_B

    return read


def test_an_owner_command_queues_the_current_head(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int]] = []
    result = _deliver(config, board, _comment_body(), head_reader=_reader(seen))
    assert result.status == 202
    assert result.body == b"queued\n"
    # One read, of the pull request the comment names -- the payload
    # carries no head SHA.
    assert seen == [(REPO, 7)]
    assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_the_comment_checks_run_in_order_and_ignore_with_reasons(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    cases = [
        ({"action": "edited"}, "action"),
        ({"body": "/atlas review now"}, "command"),
        ({"body": "/atlas  review"}, "command"),
        ({"association": "MEMBER"}, "commenter"),
        ({"association": "NONE"}, "commenter"),
        ({"repo": OTHER}, "allowlist"),
        ({"state": "closed"}, "state"),
        ({"draft": True}, "draft"),
        ({"include_pull_request": False}, "not-a-pr"),
        ({"include_comment": False}, "shape"),
        ({"number": 0}, "event"),
    ]
    for overrides, expected in cases:
        result = _deliver(
            config, board, _comment_body(**overrides), head_reader=_reader()
        )
        assert result.detail == f"ignored:{expected}", overrides
    # No ignored comment queued anything.
    assert board.states() == ()


def test_a_trimmed_command_is_admitted_exactly(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    for i, body in enumerate(
        (" /atlas review  ", "/atlas review\n", "\t/atlas review")
    ):
        board = Board(tmp_path / f"queue-{i}.json")
        result = _deliver(
            config, board, _comment_body(body=body), head_reader=_reader()
        )
        assert result.body == b"queued\n", body


def test_a_missing_draft_flag_is_not_a_draft_and_a_missing_state_is_not_open(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    no_state = json.loads(_comment_body())
    del no_state["issue"]["state"]
    result = _deliver(
        config, board, json.dumps(no_state).encode(), head_reader=_reader()
    )
    assert result.detail == "ignored:state"
    result = _deliver(
        config,
        board,
        _comment_body(include_draft=False),
        head_reader=_reader(),
    )
    assert result.body == b"queued\n"


def test_an_explicit_command_login_replaces_the_owner_association(tmp_path):
    config = _config(tmp_path, review_command_login="ReleaseBot")
    board = Board(tmp_path / "queue.json")
    # The configured login triggers, without case, whatever the
    # association says.
    bot = _deliver(
        config,
        board,
        _comment_body(login="releasebot", association="NONE"),
        head_reader=_reader(),
    )
    assert bot.body == b"queued\n"
    # The owner's own comment no longer triggers: the setting names one
    # login, it does not widen the trigger.
    owner = _deliver(
        config,
        board,
        _comment_body(login=OWNER, association=OWNER_ASSOCIATION),
        head_reader=_reader(),
    )
    assert owner.detail == "ignored:commenter"


def test_a_head_read_that_fails_or_names_nothing_is_ignored_and_recorded(tmp_path):
    config = _config(tmp_path)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")

    def broken(repo: str, number: int) -> str:
        raise RuntimeError("github down")

    failed = _deliver(
        config, board, _comment_body(), head_reader=broken, telemetry=telemetry
    )
    assert failed.detail == f"ignored:{HEAD_READ_REASON}"
    empty = _deliver(
        config,
        board,
        _comment_body(),
        head_reader=lambda repo, number: "",
        telemetry=telemetry,
    )
    assert empty.detail == f"ignored:{HEAD_READ_REASON}"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert [e.fields["reason"] for e in skips] == [HEAD_READ_REASON, HEAD_READ_REASON]
    assert all(e.fields["pr"] == 7 for e in skips)
    # The failed read names its gap; the reader that named no head is
    # its own empty answer, and the fixed reason is the record.
    assert "github down" in skips[0].error


def test_no_head_reader_at_all_ignores_the_comment_with_the_gap(tmp_path):
    config = _config(tmp_path)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")
    result = _deliver(config, board, _comment_body(), telemetry=telemetry)
    assert result.detail == f"ignored:{HEAD_READ_REASON}"
    assert board.states() == ()
    skips = [e for e in telemetry.events if e.step == "review skipped"]
    assert [e.fields["reason"] for e in skips] == [HEAD_READ_REASON]
    assert "no head reader" in skips[0].error


def test_a_head_read_past_the_budget_is_ignored_with_the_gap(tmp_path, monkeypatch):
    """A slow head read is given up on inside the webhook handler -- the
    comment is ignored, the gap names the budget, and the ``timed_out``
    flag is on -- so the handler's occupancy stays bounded. Mutant: the
    budget wait removed (the handler blocks on the reader), which hangs
    this test's slow reader past the budget."""
    import threading

    import atlas_reviewer.service as service_module

    shipped_budget = service_module._READ_BUDGET_S
    config = _config(tmp_path)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")
    release = threading.Event()

    def slow(repo: str, number: int) -> str:
        release.wait(30)
        return SHA_B

    monkeypatch.setattr(service_module, "_READ_BUDGET_S", 0.2)
    try:
        result = _deliver(
            config, board, _comment_body(), head_reader=slow, telemetry=telemetry
        )
        assert result.detail == f"ignored:{HEAD_READ_REASON}"
        assert board.states() == ()
        skips = [e for e in telemetry.events if e.step == "review skipped"]
        assert [e.fields["reason"] for e in skips] == [HEAD_READ_REASON]
        assert skips[0].fields.get("timed_out") == "1"
        assert skips[0].error.startswith("the head read exceeded")
    finally:
        release.set()
    # The shipped budget is the one this test judged, not the patched
    # 0.2 s it installed.
    assert shipped_budget >= 1.0


def test_a_spend_refusal_costs_no_head_read(tmp_path):
    spend = DailySpend(tmp_path, Decimal(10), cap_for=no_installation_cap)
    spend.record(REPO, Decimal(100), 4)
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int]] = []
    result = _deliver(
        config, board, _comment_body(), head_reader=_reader(seen), spend=spend
    )
    assert result.detail.startswith("ignored:")
    assert seen == []
    assert board.states() == ()


def test_a_second_comment_on_the_same_head_is_a_duplicate(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    first = _deliver(config, board, _comment_body(), head_reader=reader)
    assert first.body == b"queued\n"
    second = _deliver(config, board, _comment_body(), head_reader=reader)
    assert second.body == b"duplicate\n"


def test_admit_comment_names_the_request_time():
    payload = json.loads(_comment_body())
    trigger = admit_comment(payload, frozenset({REPO}))
    assert trigger.repo == REPO
    assert trigger.pr_number == 7
    assert trigger.updated_at is not None


def test_a_comment_without_a_readable_time_still_admits():
    payload = json.loads(_comment_body(created_at="not-a-time"))
    trigger = admit_comment(payload, frozenset({REPO}))
    assert trigger.updated_at is None


def test_an_issue_event_is_still_plain_ignored(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    body = _comment_body()
    headers = _headers(body)
    headers["X-GitHub-Event"] = "issues"
    result = handle_delivery("POST", "/webhook", headers, body, config, board)
    assert result.detail == "ignored:event"
    assert board.states() == ()


def test_the_head_reader_builder_needs_app_credentials(tmp_path):
    config = _config(tmp_path)
    reader, reason = _comment_head_reader(config, {})
    assert reader is None
    assert "ATLAS_GITHUB_APP_ID" in reason


def test_config_from_env_reads_the_command_login():
    env = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_REVIEW_REPOS": REPO,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEW_COMMAND_LOGIN": " releasebot ",
    }
    assert config_from_env(env).review_command_login == "releasebot"
    unset = config_from_env(
        {"ATLAS_GITHUB_WEBHOOK_SECRET": SECRET, "ATLAS_SERVICE_PROVIDER": "offline"}
    )
    assert unset.review_command_login == ""
