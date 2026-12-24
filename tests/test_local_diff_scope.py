# SPDX-License-Identifier: MIT
# tests/test_local_diff_scope.py
"""A local review reads the whole local change (#1491).

`/atlas-code-review` stopped at the first diff that wasn't empty, so a branch
with an unpushed commit was reviewed without its working-tree edits, and a new
file was in none of the diffs it tried. These tests run the git commands the
command and the collapsed entrypoint actually print, on a repository that holds
one change of each kind, so the text and the behavior can't part ways.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_DOCS = {
    "command": ROOT / "commands" / "atlas-code-review.md",
    "collapsed": ROOT / "collapsed" / "skills" / "reviewing-a-change" / "SKILL.md",
}
_each_doc = pytest.mark.parametrize("doc", _DOCS)


def _blocks(doc: str) -> list[str]:
    """The `sh` blocks the page prints: "my changes", then "what I pushed"."""
    text = _DOCS[doc].read_text(encoding="utf-8")
    found = re.findall(r"(?ms)^ *```sh\n(.*?)^ *```$", text)
    blocks = ["\n".join(ln.strip() for ln in b.splitlines()) for b in found]
    assert len(blocks) == 2, f"{doc}: expected two sh blocks, found {len(blocks)}"
    return blocks


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(f"{name}\n", encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-m", name)


def _run(repo: Path, script: str) -> str:
    script = script.replace("<default-branch>", "origin/main")
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """`origin/main` with one file; nothing changed locally yet."""
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    work.mkdir()
    _git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    _git(work, "init", "-b", "main")
    _git(work, "remote", "add", "origin", str(origin))
    (work / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    _git(work, "add", ".gitignore")
    _commit(work, "tracked.txt")
    _git(work, "push", "-u", "origin", "main")
    return work


def _change_everything(repo: Path) -> None:
    _git(repo, "switch", "-c", "topic")
    _commit(repo, "pushed.txt")
    _git(repo, "push", "-u", "origin", "topic")
    _commit(repo, "unpushed.txt")
    (repo / "staged.txt").write_text("staged.txt\n", encoding="utf-8")
    _git(repo, "add", "staged.txt")
    (repo / "tracked.txt").write_text("edited\n", encoding="utf-8")
    (repo / "new.py").write_text("eval(x)\n", encoding="utf-8")
    (repo / "ignored.txt").write_text("ignored\n", encoding="utf-8")


@_each_doc
def test_my_changes_finds_every_kind_of_local_change(repo, doc):
    _change_everything(repo)
    mine, _ = _blocks(doc)
    out = _run(repo, mine)
    for part in ("+pushed.txt", "+unpushed.txt", "+staged.txt", "+edited", "new.py"):
        assert part in out.splitlines(), part
    assert "ignored" not in out


@_each_doc
def test_my_changes_finds_an_unpushed_commit_on_the_default_branch(repo, doc):
    _commit(repo, "direct.txt")
    assert "+direct.txt" in _run(repo, _blocks(doc)[0])


@_each_doc
def test_a_tree_with_only_a_new_file_is_not_nothing_to_review(repo, doc):
    mine, _ = _blocks(doc)
    assert _run(repo, mine) == ""
    (repo / "new.py").write_text("eval(x)\n", encoding="utf-8")
    assert _run(repo, mine) == "new.py\n"


@_each_doc
def test_an_edit_that_undoes_a_commit_or_the_index_hides_neither(repo, doc):
    """The one diff shows a file as it stands now, so it is empty here; the
    commands the text adds for a file `git status` lists show the rest."""
    _git(repo, "switch", "-c", "topic")
    (repo / "tracked.txt").write_text("committed\n", encoding="utf-8")
    _git(repo, "commit", "-am", "change")
    (repo / "tracked.txt").write_text("staged\n", encoding="utf-8")
    _git(repo, "add", "tracked.txt")
    (repo / "tracked.txt").write_text("tracked.txt\n", encoding="utf-8")
    assert _run(repo, _blocks(doc)[0]) == ""
    text = " ".join(_DOCS[doc].read_text(encoding="utf-8").split())
    assert "and `git status --short` lists nothing" in text
    assert _run(repo, "git status --short") == "MM tracked.txt\n"
    extra = [c for c in re.findall(r"`(git diff [^`]*)`", text) if "<file>" in c]
    assert len(extra) == 2
    shown = _added(repo, "\n".join(c.replace("<file>", "tracked.txt") for c in extra))
    assert shown == ["+committed", "+staged"]


@_each_doc
def test_what_i_pushed_is_the_pushed_commits_alone(repo, doc):
    _change_everything(repo)
    _, pushed = _blocks(doc)
    assert _added(repo, pushed) == ["+pushed.txt"]


def _added(repo: Path, script: str) -> list[str]:
    lines = _run(repo, script).splitlines()
    return [ln for ln in lines if ln.startswith("+") and not ln.startswith("+++")]


@_each_doc
@pytest.mark.parametrize("track", ["--track", "--no-track"])
def test_what_i_pushed_does_not_depend_on_the_upstream(repo, doc, track):
    """A plain push leaves the upstream at `origin/main`, or at nothing."""
    _git(repo, "switch", "-c", "fix/topic", track, "origin/main")
    _commit(repo, "pushed.txt")
    _git(repo, "push", "origin", "HEAD")
    _commit(repo, "unpushed.txt")
    assert _added(repo, _blocks(doc)[1]) == ["+pushed.txt"]


@_each_doc
def test_what_i_pushed_prefers_the_upstream_among_several_remotes(repo, doc):
    backup = repo.parent / "backup.git"
    _git(repo.parent, "init", "--bare", str(backup))
    _git(repo, "remote", "add", "backup", str(backup))
    _git(repo, "switch", "-c", "topic")
    _commit(repo, "old.txt")
    _git(repo, "push", "backup", "topic")
    _commit(repo, "newer.txt")
    _git(repo, "push", "-u", "origin", "topic")
    assert _added(repo, _blocks(doc)[1]) == ["+newer.txt", "+old.txt"]
    # With no upstream to decide it, the command stops instead of picking one.
    _git(repo, "branch", "--unset-upstream")
    with pytest.raises(subprocess.CalledProcessError):
        _run(repo, _blocks(doc)[1])


@_each_doc
def test_what_i_pushed_is_not_the_branch_this_one_is_stacked_on(repo, doc):
    _git(repo, "switch", "-c", "a/followup")
    _commit(repo, "parent.txt")
    _git(repo, "push", "-u", "origin", "a/followup")
    _git(repo, "switch", "-c", "followup", "--track", "origin/a/followup")
    _commit(repo, "unpushed.txt")
    with pytest.raises(subprocess.CalledProcessError) as stopped:
        _run(repo, _blocks(doc)[1])
    assert "no remote branch has this name" in stopped.value.stderr


@_each_doc
@pytest.mark.parametrize("detach", [False, True])
def test_what_i_pushed_fails_rather_than_show_unpushed_work(repo, doc, detach):
    _git(repo, "switch", "-c", "topic", "--no-track", "origin/main")
    _commit(repo, "unpushed.txt")
    if detach:
        _git(repo, "switch", "--detach")
    with pytest.raises(subprocess.CalledProcessError):
        _run(repo, _blocks(doc)[1])


def test_both_forms_print_the_same_commands():
    assert _blocks("command") == _blocks("collapsed")


@_each_doc
def test_the_text_covers_untracked_files_and_the_coverage_line(doc):
    text = " ".join(_DOCS[doc].read_text(encoding="utf-8").split()).lower()
    assert "an untracked file is an added file" in text
    assert "the untracked list are both empty" in text.replace("**", "")
    assert re.search(r"coverage line .{0,120}\bincluded\b", text)
