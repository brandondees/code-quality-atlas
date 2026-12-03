# SPDX-License-Identifier: MIT
# tests/test_rebase_identity.py
"""tooling/rebase_identity.py at its own level: a docs-only branch rebased
onto a newer main proves identical; a branch whose non-docs patch changed
under the rebase -- an extra code commit, a new non-docs file, a binary
blob -- fails; an unrebased HEAD fails before anything is compared; and a
check that cannot run at all (an unknown ref) exits 2, not 0 or 1, so a
caller cannot mistake "cannot verify" for either verdict.

Every scenario runs against a throwaway git repo built in tmp_path, the
same way the rebase path itself works: a base commit with code and docs,
a topic branch carrying the branch's changes, a main that moved forward
with its own docs-only change, then a rebase and the check."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tooling.rebase_identity import IdentityError, check, main


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(repo), check=True, capture_output=True, text=True
    )
    return result.stdout


def _repo(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "agent@example.com")
    _git(path, "config", "user.name", "Rebase Identity Test")
    return path


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", message)


def _base_state(repo: Path) -> None:
    """The shared base: one code file, one docs file."""
    (repo / "code.py").write_text("value = 1\n", encoding="utf-8")
    (repo / "docs").mkdir()
    (repo / "docs" / "log.md").write_text("base\n", encoding="utf-8")
    _commit(repo, "base: code and docs")


def _topic_with_code_and_docs(repo: Path) -> str:
    """The approved head: a code change plus a docs change, on a topic
    branch. Returns the branch's SHA (the approved head)."""
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text("value = 2\n", encoding="utf-8")
    with (repo / "docs" / "log.md").open("a", encoding="utf-8") as log:
        log.write("topic's line\n")
    (repo / "docs" / "topic-only.md").write_text("topic\n", encoding="utf-8")
    _commit(repo, "topic: code change plus docs change")
    return _git(repo, "rev-parse", "HEAD").strip()


def _main_moves_docs_forward(repo: Path) -> None:
    """main's own advance: docs only -- the state a docs-only rebase faces.
    It touches docs files the topic does not, so the rebase itself is clean;
    the check under test is the patch comparison, not git's conflict
    machinery."""
    _git(repo, "checkout", "main")
    (repo / "docs" / "main-only.md").write_text("main\n", encoding="utf-8")
    _commit(repo, "main: docs-only advance")


def test_a_rebase_that_only_moved_docs_proves_identical(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail


def test_a_docs_only_branch_with_no_code_change_proves_identical(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "docs-only")
    with (repo / "docs" / "log.md").open("a", encoding="utf-8") as log:
        log.write("branch's line\n")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "docs-only")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
    assert "0 files" in report.detail


def test_an_unrebased_head_fails_before_any_comparison(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "not rebased onto" in report.detail


def test_an_extra_code_commit_after_the_rebase_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a fix round riding the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "the same files, with different changed lines" in report.detail


def test_a_new_non_docs_file_after_the_rebase_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    (repo / "notes.txt").write_text("extra\n", encoding="utf-8")
    _commit(repo, "an extra non-docs file")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "only the rebased head changed ['notes.txt']" in report.detail


def test_a_dropped_non_docs_file_after_the_rebase_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "with-extra")
    (repo / "code.py").write_text("value = 2\n", encoding="utf-8")
    (repo / "extra.txt").write_text("extra\n", encoding="utf-8")
    _commit(repo, "topic: code change plus an extra file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "with-extra")
    _git(repo, "rebase", "main")
    (repo / "extra.txt").unlink()
    _commit(repo, "drop the extra file under the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "only the approved head changed ['extra.txt']" in report.detail


def test_a_binary_non_docs_change_fails_closed(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "binary")
    (repo / "blob.bin").write_bytes(b"\x00\x01\x02")
    _commit(repo, "topic: a binary file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "binary")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "binary non-docs change(s) ['blob.bin']" in report.detail


def test_an_unknown_ref_raises_instead_of_guessing(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    with pytest.raises(IdentityError):
        check(old_head, "no-such-ref", repo)


def test_an_approved_head_from_an_unrelated_history_cannot_be_compared(
    tmp_path: Path,
) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "--orphan", "other-root")
    _git(repo, "rm", "-rf", ".")
    (repo / "elsewhere.txt").write_text("unrelated\n", encoding="utf-8")
    _commit(repo, "a commit on an unrelated root")
    unrelated = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    with pytest.raises(IdentityError, match="no merge-base"):
        check(unrelated, "main", repo)


def test_main_reports_each_verdict_with_its_own_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    args = [old_head, "main", "--repo", str(repo)]
    assert main(args) == 0
    assert "IDENTICAL" in capsys.readouterr().out
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a fix round riding the rebase")
    assert main(args) == 1
    assert "NOT IDENTICAL" in capsys.readouterr().out
    assert main([old_head, "no-such-ref", "--repo", str(repo)]) == 2
    assert "cannot verify" in capsys.readouterr().err
