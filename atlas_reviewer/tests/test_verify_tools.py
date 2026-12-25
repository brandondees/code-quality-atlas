# SPDX-License-Identifier: MIT
"""The merge call's head-tree tools: bounded, read-only, never raising."""

from __future__ import annotations

import io
import tarfile

import pytest

from atlas_reviewer import verify_tools as vt
from atlas_reviewer.lens_loop import ToolRequest


def tarball(files: dict[str, bytes], links: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        dirs = {"repo-abc"}
        for name in (*files, *(links or {})):
            parts = name.split("/")[:-1]
            dirs.update(
                "repo-abc/" + "/".join(parts[: i + 1]) for i in range(len(parts))
            )
        for d in sorted(dirs):
            info = tarfile.TarInfo(d)
            info.type = tarfile.DIRTYPE
            archive.addfile(info)
        for name, data in files.items():
            info = tarfile.TarInfo(f"repo-abc/{name}")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for name, target in (links or {}).items():
            info = tarfile.TarInfo(f"repo-abc/{name}")
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    return buf.getvalue()


def run(tree: vt.HeadTree, tool: str, **args) -> str:
    return tree.execute(ToolRequest(tool, args))


def tree(**kw) -> vt.HeadTree:
    files = {
        "src/a.py": b"def f(x):\n    if x is None:\n        return 0\n    return x\n",
        "src/b.py": b"from a import f\nf(None)\n",
        "README.md": b"Hello\n",
        "blob.bin": b"\0\0\0 return",
    }
    return vt.HeadTree(tarball(files, kw.get("links")))


def test_read_file_returns_numbered_lines_in_range():
    out = run(tree(), "read_file", path="src/a.py", start=2, end=3)
    assert "src/a.py lines 2-3 of 4" in out
    assert "    2|     if x is None:" in out
    assert "    4|" not in out


def test_read_file_names_a_missing_file_and_a_short_one():
    assert "is not a file at the head" in run(tree(), "read_file", path="nope.py")
    assert "has 4 lines" in run(tree(), "read_file", path="src/a.py", start=9)
    assert run(tree(), "read_file") == "read_file needs a path"


def test_a_path_is_a_lookup_key_never_a_filesystem_path():
    out = run(tree(), "read_file", path="../../etc/passwd")
    assert "is not a file at the head" in out


def test_grep_is_a_literal_search_with_prefix_and_case_folding():
    out = run(tree(), "grep", pattern="return")
    assert "src/a.py:3:" in out and "src/a.py:4:" in out
    assert "blob.bin" not in out
    assert "src/b.py" not in run(tree(), "grep", pattern="f(", prefix="src/a.py")
    assert "README.md:1" in run(tree(), "grep", pattern="hello", ignore_case=True)
    assert "no match" in run(tree(), "grep", pattern="a.*b")


def test_grep_caps_its_matches_and_its_pattern():
    many = tarball({"big.txt": b"hit\n" * 100})
    out = run(vt.HeadTree(many), "grep", pattern="hit")
    assert out.count("big.txt:") == vt.GREP_MATCHES and "more matches" in out
    assert "over" in run(tree(), "grep", pattern="x" * 500)
    assert run(tree(), "grep") == "grep needs a pattern"


def test_list_files_lists_under_a_prefix():
    assert run(tree(), "list_files", prefix="src") == "src/a.py\nsrc/b.py"
    missing = "no file or directory 'zzz' at the head"
    assert run(tree(), "list_files", prefix="zzz") == missing


@pytest.mark.parametrize("root", [None, "", ".", "./", "/", "//"])
def test_the_root_has_more_than_one_spelling(root):
    """Issue #1536: `.` matched no path, and the answer read as a search of
    the whole tree that found nothing."""
    where = {} if root is None else {"prefix": root}
    assert run(tree(), "grep", pattern="def f", **where) == "src/a.py:1: def f(x):"
    assert run(tree(), "list_files", **where).startswith("README.md\nblob.bin\n")


@pytest.mark.parametrize("path", ["src", "./src", "/src", "src/", "/src//", "./src/."])
def test_a_directory_has_more_than_one_spelling(path):
    assert run(tree(), "grep", pattern="def f", prefix=path).startswith("src/a.py:1:")
    assert run(tree(), "list_files", prefix=path) == "src/a.py\nsrc/b.py"
    assert "lines 1-1 of 4" in run(
        tree(), "read_file", path=f"{path}/a.py", start=1, end=1
    )


def test_an_absent_place_is_not_an_absent_match():
    # The directory is there and the text is not: a real "no match".
    assert run(tree(), "grep", pattern="guard", prefix="src") == "no match for 'guard'"
    # A mistyped directory was never searched. `sr` is not `src`.
    for wrong in ("sr", "source", "src/a.py/x"):
        answer = run(tree(), "grep", pattern="def f", prefix=wrong)
        assert answer == f"no file or directory '{wrong}' at the head"
    for tool, args in (
        ("grep", {"pattern": "def f", "prefix": "src/../src"}),
        ("list_files", {"prefix": ".."}),
        ("read_file", {"path": "../src/a.py"}),
    ):
        assert "has a '..' segment" in run(tree(), tool, **args)
    # A file left out for its size exists, and the note says it was not read.
    big = vt.HeadTree(tarball({"d/huge": b"x" * (vt.MAX_FILE_BYTES + 1), "ok": b"y"}))
    answer = run(big, "grep", pattern="x", prefix="d")
    assert answer.startswith("no match for 'x'\n[note: 1 file(s) too large to read")


def test_a_backwards_range_is_named():
    answer = run(tree(), "read_file", path="src/a.py", start=2, end=1)
    assert answer == "the range is empty: end 1 is before start 2"


def test_links_and_oversized_files_are_not_read_and_the_gap_is_named():
    big = tarball(
        {"huge.txt": b"x" * (vt.MAX_FILE_BYTES + 1), "ok.txt": b"y\n"},
        links={"link": "/etc/passwd"},
    )
    t = vt.HeadTree(big)
    assert "too large to read" in run(t, "read_file", path="huge.txt")
    assert "is not a file at the head" in run(t, "read_file", path="link")
    assert "not searchable" in run(t, "grep", pattern="y")


def test_an_unknown_tool_or_unreadable_archive_is_a_plain_gap():
    assert "unknown tool" in run(tree(), "bash", command="ls")
    bad = vt.HeadTree(b"not a tarball")
    assert not bad.available
    assert "unavailable" in run(bad, "grep", pattern="x") or "unreadable" in run(
        bad, "grep", pattern="x"
    )


def test_results_are_capped():
    wide = tarball({"w.txt": (b"z" * 190 + b"\n") * 300})
    out = run(vt.HeadTree(wide), "read_file", path="w.txt")
    assert len(out) <= vt.RESULT_CHARS


def test_schemas_name_the_three_tools():
    assert [s.name for s in vt.schemas()] == list(vt.TOOL_NAMES)
