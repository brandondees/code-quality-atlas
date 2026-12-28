# SPDX-License-Identifier: MIT
"""The keep-or-cancel decision for a push that lands mid-review (#702).

Each behavior is a test that fails when the behavior is reverted; the
mutant each test kills is named in its body. The decision is a pure
function over the range's classification, the running review's progress
and the configured threshold, so every rule is pinned without a GitHub
or model call; `classify_delivery`'s reads are pinned against a fake
reader, the way the poster's are against a recorder transport."""

import json
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.head_change import (
    CANCEL_FRACTION_ENV,
    POLICY_ENV,
    READING_CHARS,
    Progress,
    PushClass,
    PushKind,
    cancel_fraction,
    cap_reading,
    classify_delivery,
    classify_push,
    decide,
    head_change_policy,
    read_progress,
)
from atlas_reviewer.ports import BoundaryError, NotFoundError

OLD = "a" * 40
NEW = "b" * 40
BASE = "c" * 40
OWN = frozenset({OLD, NEW})
"""The pull request's own commits, as `base...new` lists them."""


def _merge(parent: str, second: str) -> dict[str, object]:
    return {"sha": NEW, "parents": [{"sha": parent}, {"sha": second}]}


def _commit(sha: str) -> dict[str, object]:
    return {"sha": sha, "parents": [{"sha": OLD}]}


# ------------------------------------------------------- the classification


def test_a_range_of_base_merges_is_merge_only():
    push = classify_push([_merge(OLD, BASE)], ["src/x.py"], own=OWN)
    # Mutant: the second parent's origin not read, which reads every merge as
    # code and cancels reviews a merge of main should have kept.
    assert push.kind is PushKind.MERGE_ONLY


def test_a_feature_branch_merge_is_not_a_base_merge():
    other = "d" * 40
    push = classify_push([_merge(OLD, other)], ["src/x.py"], own={*OWN, other})
    # Mutant: every merge treated as a base merge, which would keep a
    # review through a push that merges new code in.
    assert push.kind is PushKind.CODE


def test_the_base_commits_a_merge_brought_in_are_not_judged():
    """GitHub lists what `git log old..new` lists, so a base merge arrives
    with the base's own commits: plain ones, and merges of other pull
    requests. Mutant: every listed commit judged, which reads every real
    base merge as code and cancels the review."""
    side = "d" * 40
    brought = [
        {"sha": side, "parents": [{"sha": "e" * 40}]},
        {"sha": BASE, "parents": [{"sha": "e" * 40}, {"sha": side}]},
    ]
    listed = [*brought, _merge(OLD, BASE)]
    push = classify_push(listed, ["src/x.py"], own=OWN)
    assert push.kind is PushKind.MERGE_ONLY
    own_work = {"sha": "f" * 40, "parents": [{"sha": OLD}]}
    push = classify_push([*listed, own_work], ["src/x.py"], own={*OWN, "f" * 40})
    assert push.kind is PushKind.CODE


@pytest.mark.parametrize(
    "merge",
    [
        {"sha": NEW, "parents": [{"sha": OLD}, {"sha": BASE}, {"sha": "d" * 40}]},
        {"sha": NEW, "parents": [{"sha": OLD}, {}]},
        {"sha": NEW, "parents": [{"sha": OLD}, None]},
        {"sha": NEW},
        {"parents": [{"sha": OLD}, {"sha": BASE}]},
    ],
)
def test_a_merge_the_reply_does_not_spell_out_reads_as_code(merge):
    assert classify_push([merge], ["src/x.py"], own=OWN).kind is PushKind.CODE


def test_a_regular_commit_is_never_a_base_merge():
    push = classify_push([_commit(NEW)], ["src/x.py"], own=OWN)
    assert push.kind is PushKind.CODE


def test_docs_and_tests_only_paths_are_their_own_kind():
    push = classify_push(
        [_commit(NEW)], ["docs/guide.md", "tests/test_x.py", "README.md"], own=OWN
    )
    assert push.kind is PushKind.DOCS_TESTS


def test_one_code_path_makes_the_push_code():
    push = classify_push([_commit(NEW)], ["docs/guide.md", "src/x.py"], own=OWN)
    assert push.kind is PushKind.CODE


def test_a_merge_whose_base_side_cannot_be_identified_reads_as_code():
    push = classify_push([_merge(OLD, BASE)], ["src/x.py"], own=None)
    # Mutant: an unknown list of own commits claimed benign, keeping reviews
    # through pushes no evidence called benign.
    assert push.kind is PushKind.CODE


def test_a_cut_commit_list_reads_as_code():
    # The commits the list shows are all base merges; the cut means the
    # list is not the whole range, so the benign kind is unprovable.
    # Mutant: the truncated guard dropped -- this input is all base
    # merges, which the dropped guard would read as MERGE_ONLY.
    push = classify_push([_merge(OLD, BASE)], ["src/x.py"], own=OWN, truncated=True)
    assert push.kind is PushKind.CODE


def test_an_empty_range_changes_nothing_the_review_reads():
    push = classify_push([], [], own=OWN)
    assert push.kind is PushKind.MERGE_ONLY


def test_the_push_carries_its_changed_paths():
    push = classify_push([_commit(NEW)], ["src/x.py", "docs/a.md"], own=OWN)
    assert push.paths == ("src/x.py", "docs/a.md")


# ------------------------------------------------------------- the decision


def _progress(
    done: int = 0,
    total: int = 4,
    calls: int = 0,
    settled: str = "0",
    reservation: str = "10",
    reading: tuple[str, ...] = (),
) -> Progress:
    return Progress(
        done,
        total,
        calls,
        settled_usd=Decimal(settled),
        reservation_usd=Decimal(reservation),
        reading=frozenset(reading),
    )


def _code(path: str = "src/x.py") -> PushClass:
    return PushClass(PushKind.CODE, (path,))


def test_a_merge_of_the_base_branch_keeps_a_running_review():
    push = classify_push([_merge(OLD, BASE)], ["src/x.py"], own=OWN)
    verdict = decide(push, _progress(done=0), 0.5)
    assert verdict.cancel is False


def test_a_docs_and_tests_push_keeps_a_running_review():
    push = classify_push([_commit(NEW)], ["docs/a.md"], own=OWN)
    assert decide(push, None, 0.5).cancel is False


def test_a_code_push_that_touches_no_file_still_being_read_is_kept():
    push = PushClass(PushKind.CODE, ("src/other.py",))
    progress = _progress(done=1, reading=("src/x.py",))
    verdict = decide(push, progress, 0.5)
    # Mutant: the overlap check dropped, which cancels reviews whose
    # remaining files the push never touches.
    assert verdict.cancel is False
    assert "still reading" in verdict.reason


def test_an_early_code_push_cancels_the_running_review():
    verdict = decide(
        _code(), _progress(done=1, total=4, settled="1", reservation="10"), 0.5
    )
    # Mutant: the cancel branch dropped, which would keep every review
    # and never save the spend the issue exists to save.
    assert verdict.cancel is True
    assert "early" in verdict.reason


def test_a_review_past_the_threshold_is_kept_for_a_delta_review():
    verdict = decide(
        _code(),
        _progress(done=3, total=4, settled="8", reservation="10"),
        0.5,
    )
    assert verdict.cancel is False
    assert "delta" in verdict.reason


def test_missing_progress_reads_as_early():
    verdict = decide(_code(), None, 0.5)
    # Mutant: missing progress read as fully spent, which would keep a
    # review that has settled nothing.
    assert verdict.cancel is True


def test_a_review_early_on_both_measures_cancels():
    """The narrow cancel: a code push reaches a review that is under the
    threshold on BOTH the lenses settled and the budget spent. Mutant:
    the AND reverted to the issue's literal OR, which would cancel a
    review whose every lens has settled because its spend sits under the
    derived worst-case reservation (round-1 review of #747, F1)."""
    verdict = decide(
        _code(),
        _progress(done=1, total=4, settled="1", reservation="10"),
        0.5,
    )
    assert verdict.cancel is True
    assert "both measures" in verdict.reason


def test_a_review_with_every_lens_settled_is_kept_however_cheap():
    """The F1 case: all four lenses settled, a third of the derived
    reservation spent -- the spend measure measures budget headroom, not
    work done, so it cannot alone make a finished review early. Mutant:
    the OR reading, which cancels here."""
    verdict = decide(
        _code(),
        _progress(done=4, total=4, settled="3", reservation="10"),
        0.5,
    )
    assert verdict.cancel is False
    assert "delta" in verdict.reason


def test_a_review_past_the_threshold_on_either_measure_is_kept():
    """A review whose lenses are mostly settled is kept even with almost
    nothing spent, and one whose budget is mostly spent is kept even with
    few lenses settled: early requires both measures under."""
    assert (
        decide(
            _code(), _progress(done=3, total=4, settled="1", reservation="10"), 0.5
        ).cancel
        is False
    )
    assert (
        decide(
            _code(), _progress(done=1, total=4, settled="8", reservation="10"), 0.5
        ).cancel
        is False
    )


def test_the_threshold_is_configurable():
    progress = _progress(done=3, total=4, settled="3", reservation="10")
    # Mutant: the threshold hardcoded to one side, which would make the
    # setting a no-op in one direction.
    assert decide(_code(), progress, 0.8).cancel is True
    assert decide(_code(), progress, 0.7).cancel is False


def test_a_fraction_exactly_at_the_threshold_is_not_early():
    """ "Roughly under half" is an under: a fraction equal to the
    threshold is past it, on either measure. Mutant: the comparison
    loosened to ``<=``, which would cancel at the boundary a tuning
    value could land on exactly (round-1 review of #747, F5)."""
    assert (
        decide(
            _code(), _progress(done=2, total=4, settled="5", reservation="10"), 0.5
        ).cancel
        is False
    )


def test_an_unclassifiable_push_keeps_the_review():
    verdict = decide(None, _progress(done=0, total=4), 0.5)
    assert verdict.cancel is False
    assert "classified" in verdict.reason


def test_a_posting_review_is_never_cancelled():
    verdict = decide(_code(), None, 0.5, posting=True)
    assert verdict.cancel is False
    assert verdict.lens_fraction == 1.0


def test_a_lens_fraction_exactly_at_the_threshold_is_not_early():
    """The boundary semantics are one threshold for both measures: a
    lens fraction exactly AT it is past, even with the spend strictly
    under. Mutant: the lens side loosened to ``<=`` alone (round-2
    review of #747, R2-F15)."""
    progress = _progress(done=2, total=4, settled="3", reservation="10")
    assert decide(_code(), progress, 0.5).cancel is False


def test_the_decision_carries_the_fractions_it_was_made_from():
    verdict = decide(
        _code(), _progress(done=1, total=4, settled="2", reservation="10"), 0.5
    )
    assert verdict.lens_fraction == 0.25
    assert verdict.spend_fraction == 0.2


# ------------------------------------------------------------ the progress


def _event(**fields: object) -> str:
    return json.dumps(
        {"seq": 2, "phase": "progress", "step": "lens settled", "status": "ok"} | fields
    )


RUN_START = json.dumps({"seq": 1, "phase": "review", "step": "review started"})
"""A run's own first event: `seq` starts at 1 in every run."""


def _write(path: Path, *lines: str) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_progress_is_read_from_the_events_file(tmp_path):
    path = _write(
        tmp_path / "events.jsonl",
        json.dumps({"phase": "service", "step": "other", "fields": {}}),
        _event(
            lens="tracing",
            lenses_done=1,
            lenses_total=4,
            calls=2,
            committed_usd="0.40",
            settled_usd="0.30",
            reservation_usd="10",
            reading="src/x.py src/y.py",
        ),
        _event(
            lens="security",
            lenses_done=2,
            lenses_total=4,
            calls=5,
            committed_usd="1.00",
            settled_usd="0.80",
            reservation_usd="10",
            reading="src/x.py",
        ),
    )
    progress = read_progress(path)
    assert progress is not None
    # The count is the record's own field, the one source of truth (the
    # lens names are not recounted here) -- round-1 review of #747, F20.
    assert progress.lenses_done == 2
    assert progress.lenses_total == 4
    assert progress.calls == 5
    assert progress.settled_usd == Decimal("0.80")
    assert progress.reservation_usd == Decimal(10)
    assert progress.reading == frozenset({"src/x.py"})


def test_the_rotated_file_is_read_before_the_current_one(tmp_path):
    older = _write(
        tmp_path / "events.jsonl.1",
        _event(lens="tracing", lenses_done=1, lenses_total=4),
    )
    newer = _write(
        tmp_path / "events.jsonl",
        _event(lens="security", lenses_done=2, lenses_total=4, calls=9),
    )
    progress = read_progress(older, newer)
    assert progress is not None
    # Mutant: the current file read first, which would let a rotation
    # hide a lens settled before it.
    assert progress.lenses_done == 2
    assert progress.calls == 9


def test_a_garbled_or_missing_events_file_reads_as_no_progress(tmp_path):
    assert read_progress(tmp_path / "absent.jsonl") is None
    garbled = tmp_path / "events.jsonl"
    garbled.write_bytes(b"\xff\xfe not json\n")
    assert read_progress(garbled) is None


def test_progress_fields_that_cannot_be_read_contribute_nothing(tmp_path):
    path = _write(
        tmp_path / "events.jsonl",
        _event(lenses_total=-5, calls=True, settled_usd="not-a-number"),
        _event(lens="tracing", lenses_total=4),
    )
    progress = read_progress(path)
    assert progress is not None
    assert progress.calls == 0
    assert progress.settled_usd == Decimal(0)
    assert progress.lenses_total == 4


def test_a_reading_list_over_its_cap_is_truncated_not_failed():
    """The cap is real: a reading list too long to carry is cut at the
    cap, between two paths, never dropped wholesale. Mutant: the cap
    removed -- the JSON text runs past `READING_CHARS` (round-1 review of
    #747, F12; the old test's input parsed to one path and pinned
    nothing)."""
    reading = [f"src/file{n}.py" for n in range(500)]
    text, cut = cap_reading(reading)
    assert cut
    assert len(text) <= READING_CHARS
    assert len(text) > READING_CHARS - 20
    kept = json.loads(text)
    assert kept == sorted(reading)[: len(kept)]
    # At the cap exactly nothing is cut, and one more character is.
    fits = ["a" * (READING_CHARS - 4)]
    assert cap_reading(fits) == (json.dumps(fits), False)
    assert cap_reading(["a" + fits[0]]) == ("[]", True)


def test_a_reading_set_with_spaces_round_trips(tmp_path):
    """The reading set is a JSON array (round-2 review of #747, R2-F12):
    a changed path containing a space survives the round trip, where the
    space-join split it into fragments and the overlap check matched
    nothing. Mutant: the encoding reverted to the space join, which
    mangles the path."""
    reading = ["my file.py", "src/x.py"]
    text, cut = cap_reading(reading)
    assert (text, cut) == ('["my file.py", "src/x.py"]', False)
    path = _write(
        tmp_path / "events.jsonl", _event(lens="l", lenses_total=1, reading=text)
    )
    progress = read_progress(path)
    assert progress is not None
    assert progress.reading == frozenset({"my file.py", "src/x.py"})


def test_a_reading_value_an_older_release_cut_in_its_text_fails_safe(tmp_path):
    """Such a value is not valid JSON: the reader falls back to the legacy
    space split, whose fragments match no pushed path -- the keep
    direction -- instead of failing the read (round-2 R2-F12's truncation
    half), and calls it cut."""
    reading = [f"src/file{n}.py" for n in range(500)]
    text = json.dumps(reading)[:READING_CHARS]
    path = _write(
        tmp_path / "events.jsonl", _event(lens="l", lenses_total=1, reading=text)
    )
    progress = read_progress(path)
    assert progress is not None
    assert progress.reading  # fragments survive as tokens; nothing crashes
    verdict = decide(_code("src/file1.py"), progress, 0.5)
    assert verdict.cancel is False
    assert "not known" in verdict.reason


def test_a_cut_reading_list_still_matches_the_paths_it_kept(tmp_path):
    """#1478: a review of 150 files was never cancelled once it had a
    progress record, and the reason said that the push touched none."""
    reading = [f"src/package/module_{n:03}/file.py" for n in range(150)]
    text, cut = cap_reading(reading)
    assert cut
    path = _write(
        tmp_path / "events.jsonl",
        _event(lenses_total=10, reading=text, reading_truncated=1),
    )
    progress = read_progress(path)
    assert progress is not None and progress.reading_truncated
    assert decide(_code(reading[0]), progress, 0.5).cancel is True
    unlisted = decide(_code(reading[-1]), progress, 0.5)
    assert unlisted.cancel is False
    assert "not known" in unlisted.reason
    # A later record with the whole list is the state.
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_event(reading='["src/x.py"]') + "\n")
    progress = read_progress(path)
    assert progress is not None and not progress.reading_truncated
    assert "touched no file" in decide(_code(reading[-1]), progress, 0.5).reason


def test_a_reading_list_cut_to_nothing_keeps_the_review(tmp_path):
    """One path can be longer than the whole cap once it is JSON."""
    text, cut = cap_reading(["/".join(["\u00e9" * 100] * 7 + ["x.py"])])
    assert (text, cut) == ("[]", True)
    record = _event(lenses_total=10, reading=text, reading_truncated=1)
    progress = read_progress(_write(tmp_path / "events.jsonl", record))
    verdict = decide(_code(), progress, 0.5)
    assert verdict.cancel is False
    assert "not known" in verdict.reason
    # Nothing left to read, and no record at all, are not a cut list.
    done = read_progress(_write(tmp_path / "events.jsonl", _event(reading="[]")))
    assert decide(_code(), done, 0.5).cancel is True
    assert decide(_code(), None, 0.5).cancel is True


def test_a_dead_attempts_progress_is_not_the_running_ones(tmp_path):
    """#1478: the events file is append-only across a head's attempts."""
    path = _write(
        tmp_path / "events.jsonl",
        RUN_START,
        _event(lenses_done=9, lenses_total=10, settled_usd="8", reservation_usd="10"),
        RUN_START,
    )
    assert read_progress(path) is None
    assert decide(_code(), read_progress(path), 0.5).cancel is True
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_event(lenses_done=1, lenses_total=10) + "\n")
    progress = read_progress(path)
    assert progress is not None
    assert (progress.lenses_done, progress.settled_usd) == (1, Decimal(0))
    # The start of a long run is in the rotated file.
    path.rename(tmp_path / "events.jsonl.1")
    newer = _write(path, _event(lenses_done=6))
    progress = read_progress(tmp_path / "events.jsonl.1", newer)
    assert progress is not None
    assert (progress.lenses_done, progress.lenses_total) == (6, 10)


def test_a_progress_source_survives_a_later_record_that_omits_it(tmp_path):
    """A source name stays until a later record replaces it. A record
    that omits the field keeps it. A value that is not a source name
    does not replace it. A blank field clears it. Kills dropping the
    field on merge, and accepting arbitrary text as a source name."""
    path = _write(
        tmp_path / "events.jsonl",
        _event(source="subs-a", lenses_done=1),
        _event(lenses_done=2),
        _event(source="Not A Name", lenses_done=3),
    )
    progress = read_progress(path)
    assert progress is not None
    assert progress.source == "subs-a"
    cleared = read_progress(_write(tmp_path / "cleared.jsonl", _event(source="")))
    assert cleared is not None
    assert cleared.source == ""


def test_an_oversized_events_file_is_read_from_its_tail(tmp_path):
    """The reader's byte cap seeks to the tail rather than failing or
    reading unbounded: a progress record past the cap is still found
    (round-1 review of #747, F12's second half)."""
    path = tmp_path / "events.jsonl"
    filler = json.dumps({"phase": "service", "step": "x"}) + "\n"
    path.write_text(filler * 40_000, encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_event(lens="tracing", lenses_done=1, lenses_total=4) + "\n")
    progress = read_progress(path)
    assert progress is not None
    assert progress.lenses_done == 1


# ------------------------------------------------------ the delivery reads


class _FakeGitHub:
    def __init__(self, *replies: object) -> None:
        self._replies = list(replies)
        self.calls: list[tuple[str, str, str]] = []

    def get_pull(self, repo: str, number: int) -> object:
        self.calls.append(("get_pull", repo, str(number)))
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def get_compare(self, repo: str, base: str, head: str) -> object:
        self.calls.append(("get_compare", repo, f"{base}...{head}"))
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _pull() -> dict[str, object]:
    return {"base": {"ref": "main"}}


def _compare(
    commits: list[dict[str, object]], files: list[str], merge_base: str
) -> dict[str, object]:
    return {
        "commits": commits,
        "total_commits": len(commits),
        "merge_base_commit": {"sha": merge_base},
        "files": [{"filename": path} for path in files],
    }


def test_the_range_is_classified_from_three_reads():
    github = _FakeGitHub(
        _pull(),
        _compare(
            [{"sha": BASE, "parents": [{"sha": "e" * 40}]}, _merge(OLD, BASE)],
            ["src/x.py"],
            OLD,
        ),
        _compare([_commit(OLD), _merge(OLD, BASE)], [], BASE),
    )
    push = classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))
    assert push.kind is PushKind.MERGE_ONLY
    assert github.calls == [
        ("get_pull", "o/r", "7"),
        ("get_compare", "o/r", f"{OLD}...{NEW}"),
        ("get_compare", "o/r", f"main...{NEW}"),
    ]


@pytest.mark.parametrize(
    "own",
    [
        {"merge_base_commit": {"sha": BASE}},
        {"commits": [_commit(OLD)], "total_commits": 2},
        {"commits": [_commit(OLD)]},
        {"commits": [_commit(OLD), {}], "total_commits": 2},
        {"commits": [_commit(OLD), None], "total_commits": 2},
        [],
    ],
)
def test_an_incomplete_list_of_own_commits_reads_as_code(own):
    """An own commit the list left out would read as one of the base's."""
    github = _FakeGitHub(_pull(), _compare([_merge(OLD, BASE)], ["src/x.py"], OLD), own)
    push = classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))
    assert push.kind is PushKind.CODE


class _GitHistory:
    """A real repository whose comparisons are built from git the way
    GitHub documents them: the commits of `git log base..head`, oldest
    first, the files of `git diff base...head` and the merge base."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._git("init", "-q", "-b", "main")
        self.commit("start.py")
        self._git("checkout", "-q", "-b", "work")
        self.reviewed = self.commit("work.py")

    def _git(self, *args: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        done = subprocess.run(
            ["git", *identity, *args],
            cwd=self._root,
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    def commit(self, name: str, branch: str | None = None) -> str:
        if branch is not None:
            self._git("checkout", "-q", branch)
        (self._root / name).write_text("x\n", encoding="utf-8")
        self._git("add", name)
        self._git("commit", "-q", "-m", name)
        sha = self._git("rev-parse", "HEAD")
        if branch is not None:
            self._git("checkout", "-q", "work")
        return sha

    def merge(self, branch: str) -> None:
        self._git("merge", "-q", "--no-ff", "--no-edit", branch)

    def side_branch(self, name: str) -> None:
        self._git("branch", "side", self.reviewed)
        self.commit(name, "side")

    def get_pull(self, repo: str, number: int) -> object:
        return _pull()

    def get_compare(self, repo: str, base: str, head: str) -> object:
        lines = self._git("rev-list", "--reverse", "--parents", f"{base}..{head}")
        commits = [
            {"sha": sha, "parents": [{"sha": parent} for parent in parents]}
            for sha, *parents in (line.split() for line in lines.splitlines())
        ]
        files = self._git("diff", "--name-only", f"{base}...{head}").splitlines()
        return _compare(commits, files, self._git("merge-base", base, head))

    def classify(self) -> PushKind:
        head = self._git("rev-parse", "HEAD")
        old, new = PrEvent("o/r", 7, self.reviewed), PrEvent("o/r", 7, head)
        return classify_delivery(self, old, new).kind


def test_a_real_merge_of_main_is_a_base_merge_and_nothing_else_is(tmp_path):
    history = _GitHistory(tmp_path)
    history.commit("base.py", "main")
    history.merge("main")
    assert history.classify() is PushKind.MERGE_ONLY
    history.commit("later.py", "main")
    history.merge("main")
    assert history.classify() is PushKind.MERGE_ONLY
    history.commit("more.py")
    assert history.classify() is PushKind.CODE


def test_a_real_merge_of_a_feature_branch_is_code(tmp_path):
    history = _GitHistory(tmp_path)
    history.commit("base.py", "main")
    history.merge("main")
    history.side_branch("feature.py")
    history.merge("side")
    assert history.classify() is PushKind.CODE


def test_a_diverged_history_reads_as_code_without_the_base_read():
    github = _FakeGitHub(
        _pull(),
        _compare([_commit(NEW)], ["src/x.py"], BASE),
    )
    push = classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))
    assert push.kind is PushKind.CODE
    assert len(github.calls) == 2


@pytest.mark.parametrize(
    ("old", "new", "kind"),
    [
        ("src/auth.py", "tests/auth.py", PushKind.CODE),
        ("docs/a.md", "docs/b.md", PushKind.DOCS_TESTS),
    ],
)
def test_a_rename_touches_both_its_names(old, new, kind):
    """#1478: source moved into the tests read as "tests only", and a file
    a lens was reading under its old name as untouched."""
    compare = _compare([_commit(NEW)], [], OLD)
    compare["files"] = [{"filename": new, "previous_filename": old}]
    github = _FakeGitHub(_pull(), compare, _compare([_commit(NEW)], [], BASE))
    push = classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))
    assert push.kind is kind
    assert set(push.paths) == {old, new}


def test_a_comparison_without_a_merge_base_reads_as_diverged():
    """A comparison that offers no readable merge base is not evidence
    that the two heads share history: it reads as diverged, the same
    fail-closed rule every other unusable shape follows (round-2 review
    of #747, R2-F5). Mutant: the missing sha read as not-diverged,
    which would classify a garbled reply's commits as the range's."""
    github = _FakeGitHub(
        _pull(),
        {"commits": [], "files": []},
        {"merge_base_commit": {"sha": BASE}},
    )
    push = classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))
    assert push.kind is PushKind.CODE
    assert len(github.calls) == 2


def test_a_pull_without_a_base_ref_is_a_boundary_error():
    github = _FakeGitHub({})
    with pytest.raises(BoundaryError):
        classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))


def test_a_comparison_without_a_files_array_is_refused_not_vacuous():
    """A comparison reply with no `files` array is not one this reader
    can trust: an absent array read as empty would claim docs-or-tests
    vacuously -- a benign kind with no path evidence (round-1 review of
    #747, F17). Mutant: the missing array read as `()`, which would
    classify a code push as docs-only here."""
    github = _FakeGitHub(_pull(), {"merge_base_commit": {"sha": OLD}, "commits": []})
    with pytest.raises(BoundaryError):
        classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))


def test_a_file_list_at_the_comparison_cap_reads_as_code():
    """A list at GitHub's files cap may be cut, and a cut list cannot
    prove the range is docs-or-tests-only: the classification reads it
    as code (round-1 review of #747, F17)."""
    capped = [{"filename": f"docs/f{n}.md"} for n in range(300)]
    github = _FakeGitHub(
        _pull(),
        {
            "merge_base_commit": {"sha": OLD},
            "commits": [],
            "files": capped,
        },
        {"merge_base_commit": {"sha": OLD}},
    )
    push = classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))
    assert push.kind is PushKind.CODE


def test_a_failed_read_propagates_to_the_caller():
    github = _FakeGitHub(NotFoundError("gone"))
    with pytest.raises(NotFoundError):
        classify_delivery(github, PrEvent("o/r", 7, OLD), PrEvent("o/r", 7, NEW))


# --------------------------------------------------------- the environment


def test_the_policy_defaults_to_keep_and_refuses_an_unknown_value():
    assert head_change_policy({}) == "keep"
    assert head_change_policy({POLICY_ENV: "cancel"}) == "cancel"
    with pytest.raises(ValueError):
        head_change_policy({POLICY_ENV: "maybe"})


def test_the_cancel_fraction_defaults_to_half_and_is_bounded():
    assert cancel_fraction({}) == 0.5
    assert cancel_fraction({CANCEL_FRACTION_ENV: "0.25"}) == 0.25
    with pytest.raises(ValueError):
        cancel_fraction({CANCEL_FRACTION_ENV: "1.5"})
    with pytest.raises(ValueError):
        cancel_fraction({CANCEL_FRACTION_ENV: "half"})


@pytest.mark.parametrize(
    ("kind", "reason"),
    [
        (PushKind.MERGE_ONLY, "the push was a merge of the base branch"),
        (PushKind.DOCS_TESTS, "the push was docs or tests only"),
    ],
)
def test_a_benign_kind_keeps_the_review_and_says_which(kind, reason):
    verdict = decide(PushClass(kind, ("x",)), _progress(done=1, total=4), 0.5)
    assert (verdict.cancel, verdict.reason) == (False, reason)
    assert verdict.lens_fraction == 0.25
