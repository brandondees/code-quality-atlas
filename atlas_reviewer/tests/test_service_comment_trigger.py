# SPDX-License-Identifier: MIT
"""The comment trigger (D105): an admitted `/atlas review` comment queues
the usual review of the pull request's current head; every other
``issue_comment`` delivery is ignored with a fixed reason."""

import dataclasses
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer.budget import DailySpend, no_installation_cap
from atlas_reviewer.clock import SystemClock
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.service import (
    HEAD_READ_REASON,
    NO_ADMISSION_DEPS,
    CommentHead,
    ServiceConfig,
    _comment_head_reader,
    config_from_env,
    handle_delivery,
)
from atlas_reviewer.service_admit import (
    REVIEW_COMMAND,
    admit_comment,
    is_review_command,
)
from atlas_reviewer.service_queue import Board, Enqueue, JobState, QueueError
from atlas_reviewer.telemetry import Telemetry

from .helpers import FakeClock

SECRET = "webhook-secret-value"
SHA_A = "a" * 40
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
    association="OWNER",
    state="open",
    draft=False,
    include_draft=True,
    include_pull_request=True,
    include_comment=True,
    include_user=True,
    owner_login=OWNER,
    created_at="2026-12-02T20:00:00Z",
    comment_id=None,
):
    comment = {
        "body": body,
        "created_at": created_at,
        "author_association": association,
        "user": {"login": login} if include_user else None,
    }
    if comment_id is not None:
        comment["id"] = comment_id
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
        "repository": {
            "full_name": repo,
            "default_branch": "main",
            "owner": {"login": owner_login, "type": "User"},
        },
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
        deps=dataclasses.replace(
            NO_ADMISSION_DEPS,
            comment_head_reader=head_reader,
            telemetry=telemetry,
            spend=spend,
        ),
    )


def _reader(
    seen: list[tuple[str, int]] | None = None,
    *,
    head_sha: str = SHA_B,
    state: object = "open",
    draft: object = False,
):
    def read(repo: str, number: int) -> CommentHead:
        if seen is not None:
            seen.append((repo, number))
        return CommentHead(head_sha=head_sha, state=state, draft=draft)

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
        # The trigger identity is the requester policy's (#1052): with
        # the default policy the repository's owner passes and anyone
        # else is denied, whatever GitHub's author_association says.
        ({"login": "someone-else", "association": "MEMBER"}, "commenter"),
        ({"login": "someone-else", "association": "NONE"}, "commenter"),
        ({"include_user": False}, "commenter"),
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


FOOTER = "---\n_Generated by [Claude Code](https://claude.ai/code)_"


def test_the_command_with_the_claude_code_footer_is_admitted(tmp_path):
    # Issue #1241: a Claude Code session posts under the owner's login,
    # and its footer is appended to every comment it posts.
    config = _config(tmp_path)
    for i, body in enumerate(
        (
            f"/atlas review\n\n{FOOTER}",
            f"/atlas review\n{FOOTER}\n",
            "\r\n".join(("/atlas review", "", *FOOTER.split("\n"), "")),
        )
    ):
        board = Board(tmp_path / f"queue-{i}.json")
        result = _deliver(
            config, board, _comment_body(body=body), head_reader=_reader()
        )
        assert result.body == b"queued\n", body
        assert board.states() == ((SHA_B, JobState.QUEUED),)


def test_the_footer_does_not_widen_the_requester_policy(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(body=f"/atlas review\n\n{FOOTER}", login="someone-else"),
        head_reader=_reader(),
    )
    assert result.detail == "ignored:commenter"
    assert board.states() == ()


@pytest.mark.parametrize(
    "body",
    [
        # Extra text, before or after the footer.
        f"/atlas review\nplease\n\n{FOOTER}",
        f"/atlas review\n\n{FOOTER}\nthanks",
        f"/atlas review now\n\n{FOOTER}",
        # A different or partial footer.
        "/atlas review\n\n---\n_Generated by [Other Tool](https://example.com)_",
        "/atlas review\n\n_Generated by [Claude Code](https://claude.ai/code)_",
        "/atlas review\n\n---",
        f"/atlas review\n\n{FOOTER}\n\n{FOOTER}",
        # The command not on the first line.
        f"Re-running the review:\n/atlas review\n\n{FOOTER}",
        f"> /atlas review\n\n{FOOTER}",
        # The footer alone.
        FOOTER,
    ],
)
def test_near_misses_of_the_footer_stay_ignored(tmp_path, body):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(config, board, _comment_body(body=body), head_reader=_reader())
    assert result.detail == "ignored:command"
    assert board.states() == ()


@pytest.mark.parametrize("body", [None, 7, "", "   ", "\n\n"])
def test_a_body_that_is_not_text_or_is_empty_is_not_the_command(body):
    assert is_review_command(body) is False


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


def test_the_read_rejects_a_pull_request_that_closed_after_the_comment(tmp_path):
    """The read's answer, not the payload's, is the authority (round-1
    review of #954, M1): the comment lands on an open pull request, the
    read finds it closed, and no paid review is queued. Mutant: the
    read's state ignored, which queues here."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    result = _deliver(
        config,
        board,
        _comment_body(state="open"),
        head_reader=_reader(state="closed"),
    )
    assert result.detail == "ignored:state"
    assert board.states() == ()
    # A state the read does not carry fails closed too.
    absent = _deliver(config, board, _comment_body(), head_reader=_reader(state=None))
    assert absent.detail == "ignored:state"
    assert board.states() == ()


def test_the_read_rejects_a_pull_request_that_turned_draft_after_the_comment(
    tmp_path,
):
    """Same authority rule for the draft flag (round-1 review of #954,
    M1): the payload said not-draft, the read says draft, the comment is
    ignored. Mutant: the read's draft ignored, which queues here."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    drafted = _deliver(config, board, _comment_body(), head_reader=_reader(draft=True))
    assert drafted.detail == "ignored:draft"
    assert board.states() == ()
    # A draft flag the read does not carry fails closed: the payload's
    # own missing flag is fail-open by shape, so the read is where the
    # guarantee lives.
    absent = _deliver(config, board, _comment_body(), head_reader=_reader(draft=None))
    assert absent.detail == "ignored:draft"
    assert board.states() == ()


def test_the_reader_passes_an_absent_state_or_draft_through(tmp_path, monkeypatch):
    """The reader layer's raw passthrough is what keeps the fail-open
    closed (round-2 review of #954, M2): a `get_pull` reply that omits
    `state` or `draft` must reach the handler absent, not defaulted — a
    reader that filled the defaults in would turn every absent flag
    into an admit shape and queue a paid review. The faked client pins
    the reader itself; the handler pin behind it shows the refusal the
    absent fields produce."""
    import atlas_reviewer.service as service_module

    class _Client:
        """A `get_pull` reply that names the head and omits both
        `state` and `draft`."""

        def get_pull(self, repo: str, number: int) -> dict:
            return {"head": {"sha": SHA_B}}

    class _OpenClient(_Client):
        def get_pull(self, repo: str, number: int) -> dict:
            return {"head": {"sha": SHA_B}, "state": "open"}

    client = _Client()
    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (client, "")
    )
    config = _config(tmp_path)
    reader, reason = _comment_head_reader(config, {})
    assert reader is not None and reason == ""
    head = reader(REPO, 7)
    assert head.head_sha == SHA_B
    # Absent stays absent: the fields are None, not the open/not-draft
    # defaults a fail-open regression would fill in.
    assert head.state is None
    assert head.draft is None
    board = Board(tmp_path / "queue.json")
    result = _deliver(config, board, _comment_body(), head_reader=reader)
    assert result.detail == "ignored:state"
    assert board.states() == ()
    # A reply that carries the state but omits the draft flag is
    # refused on the draft, not defaulted into not-draft.
    open_client = _OpenClient()
    monkeypatch.setattr(
        service_module, "_read_client", lambda config, env: (open_client, "")
    )
    reader, reason = _comment_head_reader(config, {})
    assert reader is not None and reason == ""
    head = reader(REPO, 7)
    assert head.state == "open"
    assert head.draft is None
    board = Board(tmp_path / "queue.json")
    result = _deliver(config, board, _comment_body(), head_reader=reader)
    assert result.detail == "ignored:draft"
    assert board.states() == ()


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
        _comment_body(login=OWNER, association="OWNER"),
        head_reader=_reader(),
    )
    assert owner.detail == "ignored:commenter"


def test_a_head_read_that_fails_or_names_nothing_is_ignored_and_recorded(tmp_path):
    config = _config(tmp_path)
    telemetry = Telemetry(SystemClock())
    board = Board(tmp_path / "queue.json")

    def broken(repo: str, number: int) -> CommentHead:
        raise RuntimeError("github down")

    failed = _deliver(
        config, board, _comment_body(), head_reader=broken, telemetry=telemetry
    )
    assert failed.detail == f"ignored:{HEAD_READ_REASON}"
    empty = _deliver(
        config,
        board,
        _comment_body(),
        head_reader=_reader(head_sha=""),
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

    def slow(repo: str, number: int) -> CommentHead:
        release.wait(30)
        return CommentHead(SHA_B, "open", False)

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
    clock = FakeClock(start=100.0)
    telemetry = Telemetry(clock)
    spend = DailySpend(tmp_path, Decimal(10), cap_for=no_installation_cap)
    spend.record(REPO, Decimal(100), 4)
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    seen: list[tuple[str, int]] = []
    clock.advance(5.0)
    result = _deliver(
        config,
        board,
        _comment_body(),
        head_reader=_reader(seen),
        telemetry=telemetry,
        spend=spend,
    )
    clock.advance(1.0)
    assert result.detail.startswith("ignored:")
    assert seen == []
    assert board.states() == ()
    # The refusal's record is timed like every other one (round-1
    # review of #954, nit): its start is the handler's own entry time
    # (elapsed 5 on this clock), not the record time the absent default
    # would take (elapsed 6).
    refusals = [e for e in telemetry.events if e.step == "review skipped"]
    assert refusals and refusals[0].start_s == 5.0


def test_a_second_comment_on_the_same_head_is_a_duplicate(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    first = _deliver(config, board, _comment_body(), head_reader=reader)
    assert first.body == b"queued\n"
    second = _deliver(config, board, _comment_body(), head_reader=reader)
    assert second.body == b"duplicate\n"


def _reviewed(board: Board, state: JobState = JobState.DONE) -> None:
    job = board.claim()
    assert job is not None
    board.settle(job, state)


def _jobs(board: Board) -> list[tuple[str, JobState, int]]:
    return [(job.event.head_sha, job.state, job.event.rerun) for job in board._jobs]


def test_a_comment_on_a_reviewed_head_queues_it_again(tmp_path):
    """#1112: the comment is an explicit request, so the head whose
    review already finished is reviewed again, as a whole review named
    by the comment that asked."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    first = _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    assert first.body == b"queued\n"
    _reviewed(board)
    second = _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    assert second.body == b"queued\n"
    assert _jobs(board) == [(SHA_B, JobState.QUEUED, 11)]
    job = board.claim()
    assert job is not None
    assert job.event.delta_from == ""


def test_a_reviewed_head_remembered_only_as_seen_is_queued_again(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json", max_remembered=1)
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)
    other = _deliver(
        config,
        board,
        _comment_body(number=8, comment_id=12),
        head_reader=_reader(head_sha=SHA_A),
    )
    assert other.body == b"queued\n"
    _reviewed(board)
    assert [sha for sha, _state, _rerun in _jobs(board)] == [SHA_A]
    again = _deliver(config, board, _comment_body(comment_id=13), head_reader=reader)
    assert again.body == b"queued\n"
    assert (SHA_B, JobState.QUEUED, 13) in _jobs(board)


def test_a_comment_after_a_failed_re_review_queues_the_head_again(tmp_path):
    """A re-review leaves the done review's key in the seen set; when
    that re-review fails, the next comment must retry the head, not be
    dropped as a duplicate (PR #1093, 2026-12-12)."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)
    _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    _reviewed(board, JobState.FAILED)
    assert _jobs(board) == [(SHA_B, JobState.FAILED, 11)]
    again = _deliver(config, board, _comment_body(comment_id=12), head_reader=reader)
    assert again.body == b"queued\n"
    assert _jobs(board) == [(SHA_B, JobState.QUEUED, 12)]
    replay = _deliver(config, board, _comment_body(comment_id=12), head_reader=reader)
    assert replay.body == b"duplicate\n"
    reloaded = Board(tmp_path / "queue.json")
    assert _jobs(reloaded) == [(SHA_B, JobState.QUEUED, 12)]


def test_a_non_comment_delivery_after_a_failed_re_review_stays_a_duplicate(tmp_path):
    """Round-1 review of #1231: only a comment carries a rerun identity,
    so a webhook or poller delivery of the head must not queue it as an
    ordinary review under the identity of the review that posted."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)
    _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    _reviewed(board, JobState.FAILED)
    assert board.enqueue(PrEvent(REPO, 7, SHA_B)) is Enqueue.DUPLICATE
    assert _jobs(board) == [(SHA_B, JobState.FAILED, 11)]


def test_a_redelivered_comment_does_not_review_the_head_again(tmp_path):
    """The comment that queued the review, and the comment that queued
    the re-review, are each acted on once."""
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)
    replay = _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    assert replay.body == b"duplicate\n"
    _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    _reviewed(board)
    replay = _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    assert replay.body == b"duplicate\n"
    assert _jobs(board) == [(SHA_B, JobState.DONE, 11)]


def test_a_comment_with_no_id_does_not_review_a_reviewed_head_again(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(), head_reader=reader)
    _reviewed(board)
    second = _deliver(config, board, _comment_body(), head_reader=reader)
    assert second.body == b"duplicate\n"


def test_a_comment_while_the_re_review_runs_is_a_duplicate(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)
    _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    assert board.claim() is not None
    third = _deliver(config, board, _comment_body(comment_id=12), head_reader=reader)
    assert third.body == b"duplicate\n"
    assert _jobs(board) == [(SHA_B, JobState.RUNNING, 11)]


def test_a_comment_reviews_the_head_a_force_push_went_back_to(tmp_path):
    """Push A, push B, force-push back to A, and the comment that is the
    documented way to ask for a review: the head GitHub names is A, which
    was superseded and never reviewed (#1469)."""
    board = Board(tmp_path / "queue.json")
    at = datetime(2026, 12, 2, 19, 0, tzinfo=UTC)
    board.enqueue(PrEvent(REPO, 7, SHA_A), at=at)
    board.enqueue(PrEvent(REPO, 7, SHA_B), at=at + timedelta(minutes=5))
    result = _deliver(
        _config(tmp_path),
        board,
        _comment_body(comment_id=99),
        head_reader=_reader(head_sha=SHA_A),
    )
    assert result.body == b"queued\n"
    job = board.claim()
    assert job is not None and job.event.head_sha == SHA_A


def test_the_re_review_survives_a_restart(tmp_path):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)
    _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    reloaded = Board(tmp_path / "queue.json")
    assert _jobs(reloaded) == [(SHA_B, JobState.QUEUED, 11)]
    replay = _deliver(
        config, reloaded, _comment_body(comment_id=11), head_reader=reader
    )
    assert replay.body == b"duplicate\n"


def test_a_failed_save_leaves_the_reviewed_head_as_it_was(tmp_path, monkeypatch):
    config = _config(tmp_path)
    board = Board(tmp_path / "queue.json")
    reader = _reader()
    _deliver(config, board, _comment_body(comment_id=10), head_reader=reader)
    _reviewed(board)

    def refuse(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(board._store, "write", refuse)
    try:
        board.enqueue(PrEvent(REPO, 7, SHA_B), request_id=11)
    except OSError:
        pass
    else:
        raise AssertionError("the failed save did not surface")
    monkeypatch.undo()
    assert _jobs(board) == [(SHA_B, JobState.DONE, 0)]
    again = _deliver(config, board, _comment_body(comment_id=11), head_reader=reader)
    assert again.body == b"queued\n"


@pytest.mark.file_queue
def test_a_queue_file_with_an_unreadable_rerun_does_not_load(tmp_path):
    path = tmp_path / "queue.json"
    path.write_text(json.dumps({"jobs": [], "reruns": [{"repo": REPO, "pr": 7}]}))
    try:
        Board(path)
    except QueueError as exc:
        assert "rerun" in str(exc)
    else:
        raise AssertionError("the queue loaded an unreadable rerun")


def test_admit_comment_names_the_request_time():
    payload = json.loads(_comment_body())
    trigger = admit_comment(payload, frozenset({REPO}))
    assert trigger.repo == REPO
    assert trigger.pr_number == 7
    assert trigger.requester == OWNER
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
    result = handle_delivery(
        "POST", "/webhook", headers, body, config, board, deps=NO_ADMISSION_DEPS
    )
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
