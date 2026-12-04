# SPDX-License-Identifier: MIT
# tests/test_rebase_identity.py
"""tooling/rebase_identity.py at its own level. The proof must hold across
the four constructions review round 1 built against the first version --
mode bits, missing end-of-file newlines, moved hunk positions, and an
ambient external diff driver -- plus the misuses that must fail closed:
an unknown ref, an unrelated history, a binary non-docs change, and an
old head that is not a pre-rebase head (passing the rebased head compares
it with itself and proves nothing). The legitimate paths are pinned too:
the docs-only rebase that proves identical, a rename, a multi-commit
approved head, and a stacked child checked against origin/main both when
its parent's patch is unchanged and when it changed. Every scenario runs
against a throwaway git repo built in tmp_path, the same way the rebase
path itself works."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tooling.rebase_identity import IdentityError, _diff_argv, check, main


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


def _rebase_topic_onto_main(repo: Path) -> None:
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")


def test_the_identity_check_passes_and_names_its_one_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
    assert "(1 file)" in report.detail


def test_a_main_edit_below_the_branchs_hunk_still_proves_identical(
    tmp_path: Path,
) -> None:
    """The index-line exclusion is load-bearing, not cosmetic: blob SHAs are
    measured against each side's own base, so a main edit to the same file
    below the branch's hunk changes the SHAs while the patch is unchanged
    and the rebase is clean -- this must prove IDENTICAL, and would fail if
    the base-relative index lines were compared."""
    repo = _repo(tmp_path / "repo")
    (repo / "code.py").write_text(
        "value = 1\nfiller1 = 1\nfiller2 = 1\nhelper = 1\n", encoding="utf-8"
    )
    (repo / "docs").mkdir()
    (repo / "docs" / "log.md").write_text("base\n", encoding="utf-8")
    _commit(repo, "base")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text(
        "value = 2\nfiller1 = 1\nfiller2 = 1\nhelper = 1\n", encoding="utf-8"
    )
    _commit(repo, "topic: change the top line")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    (repo / "code.py").write_text(
        "value = 1\nfiller1 = 1\nfiller2 = 1\nhelper = 2\n", encoding="utf-8"
    )
    _commit(repo, "main: edit the same file below the branch's hunk")
    _git(repo, "checkout", "topic")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail


def test_a_main_rename_above_the_branchs_hunk_still_proves_identical(
    tmp_path: Path,
) -> None:
    """The `@@` header's funcname suffix is git's derived context, not patch
    content: main renaming the function that encloses the branch's change
    makes the raw headers disagree (`def original():` vs `def renamed():`)
    while the patch is unchanged and the rebase clean -- so the suffix is
    stripped, and this proves IDENTICAL."""
    repo = _repo(tmp_path / "repo")
    (repo / "code.py").write_text(
        "def original():\n"
        "    setup1 = 1\n"
        "    setup2 = 2\n"
        "    setup3 = 3\n"
        "    value = 1\n"
        "\n"
        "helper = 2\n",
        encoding="utf-8",
    )
    (repo / "docs").mkdir()
    (repo / "docs" / "log.md").write_text("base\n", encoding="utf-8")
    _commit(repo, "base")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text(
        "def original():\n"
        "    setup1 = 1\n"
        "    setup2 = 2\n"
        "    setup3 = 3\n"
        "    value = 2\n"
        "\n"
        "helper = 2\n",
        encoding="utf-8",
    )
    _commit(repo, "topic: change the value line")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    (repo / "code.py").write_text(
        "def renamed():\n"
        "    setup1 = 1\n"
        "    setup2 = 2\n"
        "    setup3 = 3\n"
        "    value = 1\n"
        "\n"
        "helper = 2\n",
        encoding="utf-8",
    )
    _commit(repo, "main: rename the function above the branch's hunk")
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
    _commit(repo, "docs-only: a docs change")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "docs-only")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
    assert "0 files" in report.detail


def test_a_renamed_file_proves_identical(tmp_path: Path) -> None:
    """A rename in the approved patch: both sides decompose it the same way
    under --no-renames, so the identity holds without the comparison
    depending on rename detection's similarity heuristics."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "rename-topic")
    _git(repo, "mv", "code.py", "moved.py")
    _commit(repo, "topic: rename the code file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "rename-topic")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail


def test_a_multi_commit_approved_head_proves_identical(tmp_path: Path) -> None:
    """The approved head of a real fix-round branch carries more than one
    commit: its patch is measured from the branch point (the merge-base),
    not from its first parent -- a second commit's change is part of the
    approved patch, not a difference from it."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "multi-topic")
    (repo / "code.py").write_text("value = 2\n", encoding="utf-8")
    _commit(repo, "topic: first code change")
    (repo / "notes.txt").write_text("round 2\n", encoding="utf-8")
    _commit(repo, "topic: a fix round adds a file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "multi-topic")
    _git(repo, "rebase", "main")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail


def test_a_stacked_child_proves_identical_until_its_parent_moves(
    tmp_path: Path,
) -> None:
    """A stacked child checked against origin/main: its non-docs diff
    includes the parent's patch, so it proves identical while the parent's
    patch is unchanged, and stops conservatively the moment the parent's
    rebased patch differs from its approved head (AGENTS.md's per-layer
    rule, at the tool's level)."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "parent")
    (repo / "parent-code.py").write_text("parent\n", encoding="utf-8")
    _commit(repo, "parent: its own change")
    _git(repo, "checkout", "-b", "child")
    (repo / "child-code.py").write_text("child\n", encoding="utf-8")
    _commit(repo, "child: its own change")
    child_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "parent")
    _git(repo, "rebase", "main")
    _git(repo, "checkout", "child")
    _git(repo, "rebase", "parent")
    report = check(child_head, "main", repo)
    assert report.ok, report.detail
    _git(repo, "checkout", "parent")
    (repo / "parent-code.py").write_text(
        "parent, edited under the rebase\n", encoding="utf-8"
    )
    _commit(repo, "parent: a fix round riding the rebase")
    _git(repo, "checkout", "child")
    _git(repo, "rebase", "parent")
    report = check(child_head, "main", repo)
    assert not report.ok


def test_a_mode_only_change_under_the_rebase_fails(tmp_path: Path) -> None:
    """Construction (a) from review round 1: mode bits render as mode lines,
    not +./-. lines, so a rebased head that drops an exec bit the approved
    head set must fail, not pass as identical."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "mode-topic")
    (repo / "code.py").chmod(0o755)
    _commit(repo, "topic: set the exec bit")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "mode-topic")
    _git(repo, "rebase", "main")
    (repo / "code.py").chmod(0o644)
    _commit(repo, "drop the exec bit under the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok


def test_a_missing_end_of_file_newline_fails(tmp_path: Path) -> None:
    r"""Construction (b) from review round 1: `\ No newline at end of file`
    is a marker line, not a +./-. line, so a rebased head that quietly adds
    or drops a trailing newline must fail, not pass as identical."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "newline-topic")
    (repo / "code.py").write_text("value = 2", encoding="utf-8")
    _commit(repo, "topic: drop the trailing newline")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "newline-topic")
    _git(repo, "rebase", "main")
    (repo / "code.py").write_text("value = 2\n", encoding="utf-8")
    _commit(repo, "restore the trailing newline under the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok


def test_a_moved_hunk_position_fails(tmp_path: Path) -> None:
    """Construction (c) from review round 1: the same added line moved from
    the end of the file to the top compares different once `@@` hunk
    positions are part of the proof, as they must be -- a moved change is a
    moved patch, whatever its content lines alone say."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "position-topic")
    (repo / "code.py").write_text("value = 1\n# comment\n", encoding="utf-8")
    _commit(repo, "topic: append a comment")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "position-topic")
    _git(repo, "rebase", "main")
    (repo / "code.py").write_text("# comment\nvalue = 1\n", encoding="utf-8")
    _commit(repo, "move the comment to the top under the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok


def test_an_ambient_external_diff_driver_cannot_empty_the_proof(
    tmp_path: Path,
) -> None:
    """Construction (d) from review round 1: with a repo-local
    `diff.external` that swallows diffs, the check must still see and
    compare the real patches -- a genuinely changed rebased head fails, and
    the identical scenario still passes, because the comparison runs
    hermetically, not through the configured driver."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    _git(repo, "config", "diff.external", "/bin/true")
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a fix round riding the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok


def test_the_diff_commands_are_built_hermetically() -> None:
    """The flags are asserted as the literal strings a mutant would have to
    drop, not from the module's own constant (which would make the test
    self-referential): an external diff driver, textconv, and rename
    detection are all disabled in the built command, and the docs exclusion
    is the directory, not a same-named root file."""
    for kinds in (["-U0"], ["--numstat"]):
        argv = _diff_argv("a", "b", kinds)
        assert argv[:2] == ["-c", "diff.external="]
        assert argv[2] == "diff"
        assert {"--no-ext-diff", "--no-textconv", "--no-renames"} <= set(argv)
        assert argv[-1] == ":!docs/"


def test_an_ambient_textconv_filter_cannot_empty_the_proof(tmp_path: Path) -> None:
    """The textconv twin of the external-diff test, both directions: a
    `.gitattributes` mapping `*.txt` to a filter that swallows text would
    make both sides' txt diffs empty without `--no-textconv` -- so under
    the filter a clean docs-only-rebased head still proves identical
    (neither side's real diff can be emptied into a false mismatch), and
    a genuinely changed rebased head fails instead of passing as
    identical."""
    repo = _repo(tmp_path / "repo")
    (repo / "code.py").write_text("value = 1\n", encoding="utf-8")
    (repo / "notes.txt").write_text("first\n", encoding="utf-8")
    (repo / ".gitattributes").write_text("*.txt diff=swallow\n", encoding="utf-8")
    (repo / "docs").mkdir()
    (repo / "docs" / "log.md").write_text("base\n", encoding="utf-8")
    _commit(repo, "base: code, a filtered text file, docs")
    _git(repo, "config", "diff.swallow.textconv", "/bin/true")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text("value = 2\n", encoding="utf-8")
    (repo / "notes.txt").write_text("second\n", encoding="utf-8")
    _commit(repo, "topic: change code and the filtered text file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
    (repo / "notes.txt").write_text("third\n", encoding="utf-8")
    _commit(repo, "a fix round touching the filtered text file")
    report = check(old_head, "main", repo)
    assert not report.ok


def test_the_rebased_head_passed_as_the_approved_head_proves_nothing(
    tmp_path: Path,
) -> None:
    """The misuse the placeholder invites: passing the post-rebase head (or
    main itself) makes the merge-base equal the new base, comparing the
    head with itself. The check rejects the argument outright instead of
    returning a vacuous pass."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    rebased_head = _git(repo, "rev-parse", "HEAD").strip()
    for wrong_head in (rebased_head, "main"):
        with pytest.raises(IdentityError, match="not a pre-rebase head"):
            check(wrong_head, "main", repo)


def test_a_pre_branch_head_passed_as_the_approved_head_proves_nothing(
    tmp_path: Path,
) -> None:
    """The other wrong-SHA direction: an old head from before the branch (a
    proper ancestor of the new base) is its own merge-base, so its old-side
    diff is empty -- a docs-only branch would vacuously prove identical.
    Rejected as not a pre-rebase head, like the on-or-after direction."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    pre_branch = _git(repo, "rev-parse", "HEAD").strip()
    _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    with pytest.raises(IdentityError, match="not a pre-rebase head"):
        check(pre_branch, "main", repo)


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
    _rebase_topic_onto_main(repo)
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a fix round riding the rebase")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert (
        "the same files, with diffs that differ in changed lines, mode "
        "bits, hunk positions, or end-of-file newline markers" in report.detail
    )


def test_a_new_non_docs_file_after_the_rebase_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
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


def test_a_binary_non_docs_change_cannot_be_proven(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "binary")
    (repo / "blob.bin").write_bytes(b"\x00\x01\x02")
    _commit(repo, "topic: a binary file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "binary")
    _git(repo, "rebase", "main")
    with pytest.raises(IdentityError, match="binary non-docs change"):
        check(old_head, "main", repo)


def test_an_unknown_ref_raises_instead_of_guessing(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    with pytest.raises(IdentityError, match="unknown ref"):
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
    _rebase_topic_onto_main(repo)
    with pytest.raises(IdentityError, match="no merge-base"):
        check(unrelated, "main", repo)


def test_main_reports_each_verdict_with_its_own_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    args = [old_head, "main", "--repo", str(repo)]
    assert main(args) == 0
    assert "IDENTICAL" in capsys.readouterr().out
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a fix round riding the rebase")
    assert main(args) == 1
    assert "NOT IDENTICAL" in capsys.readouterr().out
    assert main([old_head, "no-such-ref", "--repo", str(repo)]) == 2
    assert "cannot verify" in capsys.readouterr().err
    # The two cannot-verify classes the contract names: a binary non-docs
    # change, and an old head that is not a pre-rebase head.
    binary_repo = _repo(tmp_path / "binary-repo")
    _base_state(binary_repo)
    _git(binary_repo, "checkout", "-b", "binary")
    (binary_repo / "blob.bin").write_bytes(b"\x00\x01\x02")
    _commit(binary_repo, "topic: a binary file")
    binary_head = _git(binary_repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(binary_repo)
    _git(binary_repo, "checkout", "binary")
    _git(binary_repo, "rebase", "main")
    assert main([binary_head, "main", "--repo", str(binary_repo)]) == 2
    assert "binary non-docs change" in capsys.readouterr().err
    assert (
        main([_git(repo, "rev-parse", "HEAD").strip(), "main", "--repo", str(repo)])
        == 2
    )
    assert "not a pre-rebase head" in capsys.readouterr().err


def test_an_unreadable_repository_cannot_be_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A --repo that is not a git checkout surfaces as exit 2 (cannot
    verify), never as exit 1 (patch moved) with a traceback."""
    nowhere = tmp_path / "nowhere"
    assert main(["abc123", "origin/main", "--repo", str(nowhere)]) == 2
    assert "cannot verify" in capsys.readouterr().err


def test_every_git_failure_the_check_can_hit_surfaces_as_cannot_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The proof's git invocations can each fail; every failure surfaces as
    IdentityError (exit 2, cannot verify), never as a crash or a verdict.
    The fake _run fails exactly one command shape per pass and lets the
    rest run for real; a blank line inside numstat output is skipped, not
    misparsed, so a polluted row set still reaches a verdict."""
    import subprocess as real_subprocess

    import tooling.rebase_identity as module

    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    real_run = module._run

    def _fake(fail_when):
        def run(repo_arg, args, **kwargs):
            if fail_when(args):
                return real_subprocess.CompletedProcess(
                    args, 128, stdout="", stderr="boom"
                )
            return real_run(repo_arg, args, **kwargs)

        return run

    cases = [
        # the is-ancestor probe
        lambda args: args[:2] == ["merge-base", "--is-ancestor"],
        # the merge-base lookup
        lambda args: args[0] == "merge-base" and args[1] != "--is-ancestor",
        # the numstat side
        lambda args: args[0] == "-c" and "--numstat" in args,
        # the raw-diff side
        lambda args: args[0] == "-c" and "-U0" in args,
    ]
    for fail_when in cases:
        monkeypatch.setattr(module, "_run", _fake(fail_when))
        with pytest.raises(IdentityError, match="failed"):
            check(old_head, "main", repo)

    def padded_numstat(repo_arg, args, **kwargs):
        if args[0] == "-c" and "--numstat" in args:
            return real_subprocess.CompletedProcess(
                args, 0, stdout="1\t1\tcode.py\n\n", stderr=""
            )
        return real_run(repo_arg, args, **kwargs)

    monkeypatch.setattr(module, "_run", padded_numstat)
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
