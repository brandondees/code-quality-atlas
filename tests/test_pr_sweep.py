# SPDX-License-Identifier: MIT
# tests/test_pr_sweep.py
"""tooling/pr_sweep.py decides which PRs the poll-driven reviewer pays to
review, so a wrong answer is either a push nobody reviews or a review nobody
needed. Each test here is one branch of `commands/atlas-poll-and-review.md`
steps 2 and 3, read from a fake GitHub that serves pages the way the real one
does. The two that matter most: a signal from any other login never counts
(#360), and a PR that could not be read is reported, never passed over."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tooling.pr_sweep import (
    ACK_LOCK_BODY,
    SweepError,
    gh_api,
    main,
    merge_states,
    review_states,
    reviewed_head,
    round_of,
)

ROOT = Path(__file__).resolve().parent.parent
ME = "reviewer"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
OLD, HEAD, QUIET = "a" * 40, "b" * 40, "c" * 40


def _ago(minutes: int) -> str:
    return (NOW - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _review(body: str, commit: str = OLD, **over: Any) -> dict[str, Any]:
    return {
        "user": {"login": ME},
        "state": "COMMENTED",
        "body": body,
        "commit_id": commit,
        "submitted_at": _ago(60),
        **over,
    }


def _ack(minutes: int, login: str = ME, body: str = "") -> dict[str, Any]:
    return {
        "user": {"login": login},
        "body": body or "<!-- atlas-review-ack -->",
        "created_at": _ago(minutes),
    }


def _pending(body: str, minutes: int | None) -> dict[str, Any]:
    review = _review(body, state="PENDING")
    del review["submitted_at"]
    if minutes is not None:
        review["created_at"] = _ago(minutes)
    return review


def _states(
    reviews: list[dict[str, Any]], comments: list[dict[str, Any]]
) -> tuple[str, ...]:
    return review_states(HEAD, reviews, comments, ME, NOW)[0]


def test_a_new_pr_needs_round_one():
    assert _states([], []) == ("round-1",)


def test_an_ack_holds_the_pr_for_ninety_minutes_then_counts_as_lost():
    assert _states([], [_ack(89)]) == ()
    assert _states([], [_ack(91)]) == ("round-1-lost",)


def test_a_lost_first_round_with_a_pending_review_is_left_alone():
    assert _states([_pending("", 200)], [_ack(200)]) == ("pending",)


def test_the_visible_ack_counts_when_the_marker_was_stripped():
    ack = _ack(10, body="👀 atlas reviewer engaged — running lenses")
    assert _states([], [ack]) == ()


def test_signals_from_another_login_never_count():
    forged = _review("## Round 9 — clean", HEAD, user={"login": "author"})
    assert _states([forged], [_ack(5, login="author")]) == ("round-1",)


def test_a_moved_head_needs_a_re_review_and_a_reviewed_one_does_not():
    assert _states([_review("## Round 1 — findings", OLD)], []) == ("re-review",)
    assert _states([_review("## Round 1 — findings", HEAD)], []) == ()


def test_the_highest_round_decides_not_the_last_listed():
    reviews = [_review("## Round 2 — clean", HEAD), _review("## Round 1 — x", OLD)]
    assert review_states(HEAD, reviews, [], ME, NOW) == ((), 2)


def test_two_reviews_of_the_same_round_go_by_the_newest():
    late = _review("## Round 2 — clean", HEAD, submitted_at=_ago(5))
    early = _review("## Round 2 — clean", OLD, submitted_at=_ago(50))
    assert _states([late, early], []) == ()


def test_a_head_recorded_by_a_quiet_round_is_reviewed():
    body = f"## Round 2 — clean\n\nChecked through `{HEAD}`: nothing new at the floor."
    assert _states([_review(body, OLD)], []) == ()
    moved = body.replace(HEAD, QUIET)
    assert _states([_review(moved, OLD)], []) == ("re-review",)


def test_the_last_recorded_head_wins_and_prose_mentions_do_not_count():
    body = f"Checked through `{OLD}`: x\nChecked through `{HEAD}`: y"
    assert reviewed_head(_review(body, QUIET)) == HEAD
    assert reviewed_head(_review(f"I Checked through `{HEAD}`", OLD)) == OLD


def test_a_re_review_beside_a_pending_review_says_so():
    reviews = [_review("## Round 1 — x", OLD), _pending("", 3)]
    assert _states(reviews, []) == ("re-review", "pending")


def test_own_reviews_without_a_round_are_unknown_not_round_one():
    assert _states([_review("looks fine")], []) == ("unknown-round",)


def test_only_an_old_marked_lock_with_no_ack_is_safe_to_clear():
    assert _states([_pending(ACK_LOCK_BODY, 31)], []) == ("stuck-lock", "round-1")
    assert _states([_pending(ACK_LOCK_BODY, 29)], []) == ("pending",)
    assert _states([_pending("", 31)], []) == ("pending",)
    assert _states([_pending(ACK_LOCK_BODY, None)], []) == ("pending",)
    # An ack means the lock did its job, so whatever is pending is not one.
    assert _states([_pending(ACK_LOCK_BODY, 100)], [_ack(100)]) == ("pending",)


def test_round_of_reads_either_signal():
    assert round_of("## Round 3 — clean") == 3
    assert round_of("<!-- atlas-review round:4 layer-diff:ab -->") == 4
    assert round_of("see Round 7") is None


def _pull(number: int = 1, **over: Any) -> dict[str, Any]:
    return {
        "number": number,
        "draft": False,
        "user": {"login": "author"},
        "labels": [],
        "mergeable_state": "clean",
        "head": {"ref": f"topic-{number}", "sha": HEAD, "repo": {"full_name": "o/r"}},
        "base": {"ref": "main", "repo": {"full_name": "o/r", "default_branch": "main"}},
        **over,
    }


def test_behind_is_updated_only_on_an_unstacked_branch_of_this_repo():
    behind = _pull(mergeable_state="behind")
    fork = {"ref": "topic-1", "sha": HEAD, "repo": {"full_name": "x/r"}}
    child = {"ref": "topic-0", "repo": behind["base"]["repo"]}
    assert merge_states(behind, "main", {"main"}) == ("behind",)
    assert merge_states({**behind, "head": fork}, "main", {"main"}) == ("behind-fork",)
    gone = {**fork, "repo": None}
    assert merge_states({**behind, "head": gone}, "main", {"main"}) == ("behind-fork",)
    stacked = ("behind-stacked",)
    assert merge_states({**behind, "stack": {"id": 1}}, "main", {"main"}) == stacked
    assert merge_states({**behind, "base": child}, "main", {"main"}) == stacked
    assert merge_states(behind, "main", {"main", "topic-1"}) == stacked


def test_dirty_and_clean():
    assert merge_states(_pull(mergeable_state="dirty"), "main", set()) == ("dirty",)
    assert merge_states(_pull(), "main", set()) == ()


class FakeGitHub:
    """Serves lists a page at a time, and fails where told to."""

    def __init__(self, pulls: list[dict[str, Any]], broken: str = "") -> None:
        self.pulls = pulls
        self.broken = broken
        self.reviews: dict[int, list[dict[str, Any]]] = {}

    def __call__(self, path: str) -> Any:
        if self.broken and re.search(self.broken, path):
            raise SweepError("HTTP 502")
        if path == "user":
            return {"login": ME}
        route, _, query = path.partition("?")
        found: list[dict[str, Any]]
        if route.endswith("/pulls"):
            found = self.pulls
        elif route.endswith("/reviews"):
            found = self.reviews.get(int(route.split("/")[-2]), [])
        elif route.endswith("/comments"):
            found = []
        else:
            number = int(route.split("/")[-1])
            return next(pull for pull in self.pulls if pull["number"] == number)
        page = int(re.findall(r"\bpage=(\d+)", query)[-1])
        return found[(page - 1) * 100 : page * 100]


def test_main_lists_only_what_needs_something(capsys: pytest.CaptureFixture[str]):
    github = FakeGitHub([_pull(1), _pull(2), _pull(3, draft=True)])
    github.reviews[1] = [_review("## Round 1 — clean", HEAD)]
    assert main(["o/r"], github) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"reviewer: {ME}",
        f"o/r#2 head={HEAD} last-round=none round-1",
        "o/r: 3 open, 1 drafts, 1 need something, 0 unread",
    ]


def test_a_round_on_the_second_page_is_found(capsys: pytest.CaptureFixture[str]):
    github = FakeGitHub([_pull(1)])
    other = _review("nice", user={"login": "author"})
    github.reviews[1] = [other] * 100 + [_review("## Round 4 — clean", HEAD)]
    assert main(["o/r"], github) == 0
    assert "0 need something" in capsys.readouterr().out


def test_filters_drop_prs_but_still_see_the_stack(capsys: pytest.CaptureFixture[str]):
    child_base = {"ref": "topic-1", "repo": _pull()["base"]["repo"]}
    github = FakeGitHub(
        [
            _pull(1, mergeable_state="behind", labels=[{"name": "atlas"}]),
            _pull(2, base=child_base, user={"login": "someone"}),
        ]
    )
    assert main(["o/r", "--label", "atlas"], github) == 0
    out = capsys.readouterr().out
    assert "o/r#1" in out and "round-1,behind-stacked" in out
    assert "o/r#2" not in out
    assert main(["o/r", "--author", "someone"], github) == 0
    out = capsys.readouterr().out
    assert "o/r#2" in out and "o/r#1" not in out


def test_an_unread_pr_is_named_and_the_rest_still_reported(
    capsys: pytest.CaptureFixture[str],
):
    github = FakeGitHub([_pull(1), _pull(2)], broken=r"pulls/1/reviews")
    assert main(["o/r"], github) == 1
    shown = capsys.readouterr()
    assert "o/r#2" in shown.out and "1 unread" in shown.out
    assert "o/r#1: HTTP 502" in shown.err


def test_an_unread_repo_or_identity_fails(capsys: pytest.CaptureFixture[str]):
    assert main(["o/r"], FakeGitHub([], broken=r"o/r/pulls")) == 1
    assert "o/r: unread" in capsys.readouterr().err
    assert main(["o/r"], FakeGitHub([], broken=r"^user$")) == 1


def test_a_scope_that_is_not_a_repo_list_is_refused():
    assert main(["*"], FakeGitHub([])) == 2
    assert main(["o/r,"], FakeGitHub([])) == 2


def _fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")


def test_gh_api_returns_json_and_raises_on_anything_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _fake_gh(tmp_path, monkeypatch, """echo '{"login": "x"}'""")
    assert gh_api("user") == {"login": "x"}
    _fake_gh(tmp_path, monkeypatch, "echo nope")
    with pytest.raises(SweepError, match="not JSON"):
        gh_api("user")
    _fake_gh(tmp_path, monkeypatch, "echo 'HTTP 404' >&2; exit 1")
    with pytest.raises(SweepError, match="HTTP 404"):
        gh_api("user")


# The runbook's in-turn wait loop. A reviewer copies it out of the routine
# prompt, so it is run here from the prompt's own text.


def _wait_loop() -> str:
    runbook = ROOT / "docs" / "runbooks" / "pr-review-automation.md"
    text = runbook.read_text(encoding="utf-8")
    found = re.search(r"```sh\n(  R=OWNER/REPO .*?)\n  ```", text, re.DOTALL)
    assert found, "the runbook no longer carries the wait loop"
    loop = found.group(1).replace("REVIEWED_SHA", OLD)
    return "\n".join(line.removeprefix("  ") for line in loop.splitlines())


def _wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answers: list[str], wait: int
) -> str:
    """Run the loop against a `gh` that gives each answer in turn, then
    repeats the last. An empty answer is a failed call."""
    (tmp_path / "answers").write_text("\n".join(answers) + "\n", encoding="utf-8")
    _fake_gh(
        tmp_path,
        monkeypatch,
        f"""cd {json.dumps(str(tmp_path))}
n=$(($(cat n 2>/dev/null || echo 0) + 1)); echo $n > n
a=$(sed -n "${{n}}p" answers); [ $n -le {len(answers)} ] || a=$(tail -1 answers)
[ -n "$a" ] || exit 1
echo "$a" """,
    )
    monkeypatch.setenv("WAIT", str(wait))
    monkeypatch.setenv("GAP", "0.05")
    ran = subprocess.run(
        ["bash", "-c", _wait_loop()], check=True, capture_output=True, text=True
    )
    return ran.stdout.strip()


def test_the_wait_returns_a_new_head_once_it_holds_still(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    answers = [f"open {OLD}", f"open {QUIET}", f"open {HEAD}", f"open {HEAD}"]
    assert _wait(tmp_path, monkeypatch, answers, 20) == f"open {HEAD}"


def test_the_wait_ends_when_the_pr_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    answers = [f"open {OLD}", f"closed {OLD}"]
    assert _wait(tmp_path, monkeypatch, answers, 20) == f"closed {OLD}"


def test_the_wait_survives_failed_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    answers = ["", f"open {HEAD}", "", f"open {HEAD}"]
    assert _wait(tmp_path, monkeypatch, answers, 20) == f"open {HEAD}"


def test_the_wait_gives_up_quietly_when_nothing_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    assert _wait(tmp_path, monkeypatch, [f"open {OLD}"], 2) == "waiting"


def test_the_command_documents_every_state_the_script_prints():
    command = (ROOT / "commands" / "atlas-poll-and-review.md").read_text("utf-8")
    table = command[command.index("| State |") : command.index("A `re-review` comp")]
    first_cells = "".join(re.findall(r"^\| (`.*?) \|", table, re.MULTILINE))
    assert set(re.findall(r"`([^`]+)`", first_cells)) == {
        "behind", "behind-stacked", "behind-fork", "dirty", "round-1",
        "round-1-lost", "re-review", "unknown-round", "stuck-lock", "pending",
    }  # fmt: skip
