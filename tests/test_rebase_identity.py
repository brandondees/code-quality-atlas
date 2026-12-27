# SPDX-License-Identifier: MIT
# tests/test_rebase_identity.py
"""tooling/rebase_identity.py at its own level. Exit 0 must mean that the
rebased head is, outside docs/, exactly the new main plus the approved head's
change.
So each construction that once got a wrong exit 0 is pinned here: from review
round 1 mode bits, missing end-of-file newlines, moved positions and an ambient
external diff driver; from #1542 line endings, text after a form feed, a --repo
subdirectory, ignored submodules and a change re-applied at its old line; from
its review a file lost through a directory rename and a merge driver. The
misuses must fail closed: an unknown ref, an unrelated history, and an old head
that is not a pre-rebase head. The legitimate paths are pinned too: the
docs-only rebase that proves identical, a rename, a binary file, a multi-commit
approved head, main editing the same file above or below the change, and a
stacked child checked against origin/main both when its parent's patch is
unchanged and when it changed. Every scenario runs against a throwaway git repo
built in tmp_path, the same way the rebase path itself works."""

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
    """A main edit to the same file below the branch's change gives the file
    another blob on each side, while the rebase is clean and the change is the
    same: this must prove IDENTICAL."""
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
    """Main renaming the function that encloses the branch's change moves the
    change's surroundings, not the change: a clean rebase proves IDENTICAL."""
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


def test_ambient_settings_cannot_hide_a_path_from_the_proof(tmp_path: Path) -> None:
    """Rename, relative-path and submodule settings each change what git
    merges or lists; the check asks git for neither, so the verdicts stay."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    old_head = _topic_with_code_and_docs(repo)
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    for setting in (
        "diff.relative=true",
        "diff.ignoreSubmodules=all",
        "diff.renames=copies",
        "merge.renames=false",
        "merge.directoryRenames=true",
    ):
        _git(repo, "config", *setting.split("="))
    assert check(old_head, "main", repo / "docs").ok
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a fix round riding the rebase")
    assert not check(old_head, "main", repo / "docs").ok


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
    assert "['code.py'] differs in content or mode" in report.detail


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


def test_a_binary_non_docs_change_is_compared_like_any_other(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "binary")
    (repo / "blob.bin").write_bytes(b"\x00\x01\x02")
    _commit(repo, "topic: a binary file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _git(repo, "checkout", "binary")
    _git(repo, "rebase", "main")
    assert check(old_head, "main", repo).ok
    (repo / "blob.bin").write_bytes(b"\x00\x01\x03")
    _commit(repo, "change one byte under the rebase")
    assert not check(old_head, "main", repo).ok


def _rebased_topic(repo: Path, approved: bytes) -> str:
    """A topic that sets code.py to `approved`, rebased cleanly onto a main
    that moved docs only. Returns the approved head."""
    _base_state(repo)
    _git(repo, "config", "core.autocrlf", "false")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_bytes(approved)
    _commit(repo, "topic: change the code")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    return old_head


@pytest.mark.parametrize(
    ("approved", "rebased"),
    [
        (b"value = 2\n", b"value = 2\r\n"),
        (b"value = 2\n\findex = safe()\n", b"value = 2\n\findex = evil()\n"),
        (b"value = 2\n\rindex = safe()\n", b"value = 2\n\rindex = evil()\n"),
    ],
    ids=["line-endings", "after-a-form-feed", "after-a-carriage-return"],
)
def test_no_byte_of_the_code_escapes_the_proof(
    tmp_path: Path, approved: bytes, rebased: bytes
) -> None:
    """#1542, 1 and 2: decoding the diff as text hid these."""
    repo = _repo(tmp_path / "repo")
    old_head = _rebased_topic(repo, approved)
    assert check(old_head, "main", repo).ok
    (repo / "code.py").write_bytes(rebased)
    _commit(repo, "a change under the rebase")
    assert not check(old_head, "main", repo).ok


def test_a_repo_argument_naming_a_subdirectory_checks_the_whole_tree(
    tmp_path: Path,
) -> None:
    """#1542, 3: the pathspec was relative to it."""
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    (repo / "sub" / "keep.txt").write_text("x\n", encoding="utf-8")
    old_head = _rebased_topic(repo, b"value = 2\n")
    (repo / "code.py").write_text("value = 3\n", encoding="utf-8")
    _commit(repo, "a change outside sub/")
    assert not check(old_head, "main", repo / "sub").ok


def test_a_docs_directory_below_the_root_is_not_exempt(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    old_head = _rebased_topic(repo, b"value = 2\n")
    (repo / "pkg" / "docs").mkdir(parents=True)
    (repo / "pkg" / "docs" / "x.py").write_text("x\n", encoding="utf-8")
    _commit(repo, "code in a nested docs directory")
    assert not check(old_head, "main", repo).ok


def test_a_submodule_pointer_counts_even_when_configured_as_ignored(
    tmp_path: Path,
) -> None:
    """#1542, 4. The pointer is written straight into the index, so no real
    submodule is needed."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "topic")
    (repo / ".gitmodules").write_text(
        '[submodule "dep"]\n\tpath = dep\n\turl = ./dep\n\tignore = all\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".gitmodules")
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},dep")
    _git(repo, "commit", "-m", "topic: add a submodule")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _main_moves_docs_forward(repo)
    _rebase_topic_onto_main(repo)
    _git(repo, "config", "diff.ignoreSubmodules", "all")
    assert check(old_head, "main", repo).ok
    _git(repo, "update-index", "--cacheinfo", f"160000,{'2' * 40},dep")
    _git(repo, "commit", "-m", "move the pointer under the rebase")
    assert not check(old_head, "main", repo).ok


def test_main_adding_lines_above_the_change(tmp_path: Path) -> None:
    """#1542, 5, both ways: the clean rebase moves the change down with its
    surroundings and is identical; the change re-applied at its old line number
    sits in other code and is not."""
    repo = _repo(tmp_path / "repo")
    lines = [f"line{n} = {n}\n" for n in range(1, 10)]
    changed = [*lines[:4], "line5 = 'topic'\n", *lines[5:]]
    (repo / "code.py").write_text("".join(lines), encoding="utf-8")
    _commit(repo, "base")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text("".join(changed), encoding="utf-8")
    _commit(repo, "topic: change line 5")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    added = ["new1\n", "new2\n", "new3\n"]
    (repo / "code.py").write_text("".join(added + lines), encoding="utf-8")
    _commit(repo, "main: three lines on top")
    _rebase_topic_onto_main(repo)
    report = check(old_head, "main", repo)
    assert report.ok, report.detail
    wrong = added + lines
    wrong[4] = "line5 = 'topic'\n"
    (repo / "code.py").write_text("".join(wrong), encoding="utf-8")
    _commit(repo, "the change at its old line number")
    assert not check(old_head, "main", repo).ok


def _topic_adds_a_file_to_lib(repo: Path) -> str:
    """Main moves lib/ under docs/ while the approved head adds a file to it.
    Left on main; returns the approved head."""
    _base_state(repo)
    (repo / "lib").mkdir()
    (repo / "lib" / "a.py").write_text("a = 1\n", encoding="utf-8")
    _commit(repo, "base: a library")
    _git(repo, "checkout", "-b", "topic")
    (repo / "lib" / "new.py").write_text("approved = True\n", encoding="utf-8")
    _commit(repo, "topic: add a library file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    _git(repo, "mv", "lib", "docs/lib")
    _commit(repo, "main: move the library under docs/")
    return old_head


@pytest.mark.parametrize("setting", ["conflict", "true", "false"])
def test_a_directory_rename_into_docs_does_not_exempt_the_code(
    tmp_path: Path, setting: str
) -> None:
    """Git puts the approved file where main moved its folder, which is under
    docs/, where nothing is compared. Lost or moved there, it did not arrive."""
    repo = _repo(tmp_path / "repo")
    old_head = _topic_adds_a_file_to_lib(repo)
    _git(repo, "config", "merge.directoryRenames", setting)
    _git(repo, "checkout", "-b", "rebased")
    _git(repo, "commit", "--allow-empty", "-m", "the topic, its file dropped")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "only the approved head changed ['lib/new.py']" in report.detail
    (repo / "docs" / "lib" / "new.py").write_text("approved = True\n", "utf-8")
    _commit(repo, "the topic, its file under docs/")
    assert not check(old_head, "main", repo).ok


def test_a_file_one_side_moved_and_the_other_edited_is_refused(
    tmp_path: Path,
) -> None:
    """Stricter than the rebase, which is clean here and carries the edit into
    the renamed file: the check follows no rename, so it has no answer."""
    repo = _repo(tmp_path / "repo")
    lines = [f"line{n} = {n}\n" for n in range(1, 10)]
    (repo / "code.py").write_text("".join(lines), encoding="utf-8")
    _commit(repo, "base")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text("".join(["top = 0\n", *lines[1:]]), "utf-8")
    _commit(repo, "topic: edit the file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    _git(repo, "mv", "code.py", "moved.py")
    _commit(repo, "main: rename the file")
    _rebase_topic_onto_main(repo)
    assert "top = 0" in (repo / "moved.py").read_text(encoding="utf-8")
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "no clean merge): ['code.py']" in report.detail


def test_only_the_docs_directory_itself_is_exempt(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    old_head = _rebased_topic(repo, b"value = 2\n")
    (repo / "docs_gen.py").write_text("x\n", encoding="utf-8")
    _commit(repo, "a root file whose name starts with docs")
    report = check(old_head, "main", repo)
    assert "['docs_gen.py']" in report.detail


@pytest.mark.parametrize("driver", ["union", "keep-mains"])
def test_a_merge_driver_cannot_settle_a_code_conflict(
    tmp_path: Path, driver: str
) -> None:
    """A driver makes a real conflict merge "cleanly", or drops the approved
    side without a word. The rebase runs with it; the check does not."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "config", "merge.keep-mains.driver", "true")
    (repo / ".git" / "info" / "attributes").write_text(f"*.py merge={driver}\n")
    old_head = _topic_with_code_and_docs(repo)
    _git(repo, "checkout", "main")
    (repo / "code.py").write_text("value = 9\n", encoding="utf-8")
    _commit(repo, "main: change the same line")
    _rebase_topic_onto_main(repo)
    report = check(old_head, "main", repo)
    assert not report.ok
    assert "conflicts outside docs/" in report.detail


@pytest.mark.parametrize("kind", ["binary", "mode", "added-twice"])
def test_two_changes_with_no_text_merge_are_refused(tmp_path: Path, kind: str) -> None:
    """Even when HEAD keeps the approved side whole."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    name = "new.py" if kind == "added-twice" else "code.py"
    if kind == "binary":
        (repo / name).write_bytes(b"\0 base")
        _commit(repo, "base: a binary file")
    _git(repo, "checkout", "-b", "topic")
    (repo / name).write_bytes(b"\0 topic" if kind == "binary" else b"topic\n")
    _commit(repo, "topic: change the file")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    if kind == "mode":
        (repo / name).chmod(0o755)
    else:
        (repo / name).write_bytes(b"\0 main" if kind == "binary" else b"main\n")
    _commit(repo, "main: change the file")
    _git(repo, "checkout", "-b", "rebased")
    _git(repo, "checkout", old_head, "--", name)
    _commit(repo, "the topic's side")
    report = check(old_head, "main", repo)
    assert f"no clean merge): ['{name}']" in report.detail


def test_only_the_approved_heads_net_change_counts(tmp_path: Path) -> None:
    """The limit D1003 states: a change the branch made and took back is not
    part of what must arrive, though a rebase replays both commits."""
    repo = _repo(tmp_path / "repo")
    _base_state(repo)
    _git(repo, "checkout", "-b", "topic")
    for value in (2, 1):
        (repo / "code.py").write_text(f"value = {value}\n", encoding="utf-8")
        _commit(repo, f"topic: value {value}")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    (repo / "code.py").write_text("value = 2\n", encoding="utf-8")
    _commit(repo, "main: the same change")
    _git(repo, "checkout", "-b", "rebased")
    assert check(old_head, "main", repo).ok
    (repo / "code.py").write_text("value = 1\n", encoding="utf-8")
    _commit(repo, "the value a replay ends on")
    assert not check(old_head, "main", repo).ok


def test_only_a_conflict_inside_docs_may_be_resolved(tmp_path: Path) -> None:
    """A docs conflict is the case the fast path exists for. A code conflict is
    never proven, not even when HEAD keeps the approved side of it whole."""
    for conflicted, ok in (("docs/log.md", True), ("code.py", False)):
        repo = _repo(tmp_path / conflicted.replace("/", "-"))
        _base_state(repo)
        old_head = _topic_with_code_and_docs(repo)
        _git(repo, "checkout", "main")
        if ok:
            (repo / conflicted).write_text("main's line\n", encoding="utf-8")
        else:
            (repo / conflicted).unlink()
        _commit(repo, "main: touch the same file")
        _git(repo, "checkout", "-b", "rebased")
        _git(repo, "checkout", old_head, "--", ".")
        _commit(repo, "the topic, its conflict resolved by hand")
        report = check(old_head, "main", repo)
        assert report.ok is ok, report.detail
        if not ok:
            assert "no clean merge): ['code.py']" in report.detail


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
    # The other cannot-verify class the contract names: an old head that is not
    # a pre-rebase head.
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
    rest run for real."""
    import tooling.rebase_identity as module

    repo = _repo(tmp_path / "repo")
    lines = [f"line{n} = {n}\n" for n in range(1, 10)]
    (repo / "code.py").write_text("".join(lines), encoding="utf-8")
    _commit(repo, "base")
    _git(repo, "checkout", "-b", "topic")
    (repo / "code.py").write_text("".join(["top = 0\n", *lines[1:]]), "utf-8")
    _commit(repo, "topic: edit the top")
    old_head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "checkout", "main")
    (repo / "code.py").write_text("".join([*lines[:-1], "end = 0\n"]), "utf-8")
    _commit(repo, "main: edit the end")
    _rebase_topic_onto_main(repo)
    assert check(old_head, "main", repo).ok
    real_run = module._run

    def _failing(command: list[str]):
        def run(repo_arg, args, stdin=b""):
            if args[: len(command)] == command:
                return subprocess.CompletedProcess(args, 128, b"", b"boom")
            return real_run(repo_arg, args, stdin)

        return run

    for command in (
        ["merge-base", "--is-ancestor"],
        ["merge-base", old_head],
        ["ls-tree"],
        ["cat-file"],
        ["hash-object"],
    ):
        monkeypatch.setattr(module, "_run", _failing(command))
        with pytest.raises(IdentityError, match=f"{command[0]}.* failed: boom"):
            check(old_head, "main", repo)
    # The one command whose error looks like a conflict: refused all the same.
    monkeypatch.setattr(module, "_run", _failing(["merge-file"]))
    assert not check(old_head, "main", repo).ok
