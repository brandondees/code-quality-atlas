# SPDX-License-Identifier: MIT
"""Binary members a reviewer cannot read as source are stripped from a
tarball before it counts against the runner's upload cap (#1234)."""

import gzip
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest

from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.source_archive import UnpackLimits, measure
from atlas_reviewer.tarball_filter import strip_unreviewable_binaries

from .helpers import source_tarball


def git_archive_tarball(
    root: Path, files: dict[bytes, bytes], links: dict[bytes, bytes] | None = None
) -> bytes:
    """What `git archive` writes for a commit of these files and symlinks,
    the way GitHub serves a tarball: a pax global header with the commit's
    SHA, and names as the bytes they are."""

    def git(*args: str) -> bytes:
        return subprocess.run(
            ["git", "-C", str(root), *args], check=True, capture_output=True,
            env={
                "PATH": os.environ["PATH"], "HOME": str(root),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
            },
        ).stdout  # fmt: skip

    git("init", "-q")
    top = os.fsencode(root)
    for name, content in files.items():
        path = os.path.join(top, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(content)
    for name, target in (links or {}).items():
        os.symlink(target, os.path.join(top, name))
    git("add", "-A")
    git("commit", "-qm", "files")
    return git("archive", "--format=tar.gz", "--prefix=src/", "HEAD")


def _names(data: bytes) -> list[str]:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        return tf.getnames()


def _sizes(data: bytes) -> dict[str, int]:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        return {m.name: m.size for m in tf.getmembers() if m.isfile()}


def test_a_binary_image_member_is_dropped():
    tarball = source_tarball(
        {"app.py": b"print(1)\n", "logo.png": b"\x89PNG\x00" * 1000}
    )
    out = strip_unreviewable_binaries(tarball)
    names = _names(out)
    assert "src/app.py" in names
    assert "src/logo.png" not in names


def test_every_excluded_extension_is_dropped_case_insensitively():
    files = {
        "a.PNG": b"x",
        "b.Jpg": b"x",
        "c.gif": b"x",
        "d.webp": b"x",
        "e.mp4": b"x",
        "f.woff2": b"x",
        "g.zip": b"x",
        "h.exe": b"x",
    }
    tarball = source_tarball(files)
    out = strip_unreviewable_binaries(tarball)
    names = _names(out)
    assert names == ["src"]


def _members(data: bytes) -> dict[str, tuple[object, ...]]:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        return {
            m.name: (
                m.type, m.mode, m.uid, m.gid, m.uname, m.gname, m.mtime, m.linkname,
                file.read() if (file := m.isfile() and tf.extractfile(m)) else None,
            )
            for m in tf.getmembers()
        }  # fmt: skip


_LONG = b"/".join([b"a-long-directory-name"] * 6)


def test_what_git_archive_writes_is_still_readable_once_stripped(tmp_path):
    """GitHub's tarballs carry a pax global header with the commit's SHA. The
    repacked archive must be one our own check accepts, or a repository with
    one image gets no tool runs (#1466)."""
    tarball = git_archive_tarball(
        tmp_path,
        {
            b"a.py": b"print(1)\n",
            b"run.sh": b"#!/bin/sh\n",
            _LONG + b"/deep.py": b"x = 1\n",
            _LONG + "/caf\u00e9.py".encode(): b"y = 2\n",
            "\u00fcber.py".encode(): b"z = 3\n",
            b"latin-\xe9.py": b"w = 4\n",
            _LONG + b"/latin-\xe9.py": b"v = 5\n",
            b"i.png": b"\x89PNG\x00",
        },
        {b"link.py": _LONG + b"/deep.py", b"short.py": b"a.py"},
    )
    whole = measure(tarball)
    out = strip_unreviewable_binaries(tarball)
    assert measure(out).members == whole.members - 1
    kept = _members(tarball)
    del kept["src/i.png"]
    assert _members(out) == kept


def test_a_repack_the_check_refuses_gives_the_original_back():
    """The caller's checks then name what is wrong with the real archive."""
    tarball = source_tarball({"a.py": b"x\n", "b.py": b"y\n", "i.png": b"\x89PNG"})
    limits = UnpackLimits(max_members=1)
    with pytest.raises(BoundaryError):
        measure(tarball, limits)
    assert strip_unreviewable_binaries(tarball, limits) == tarball


def test_a_source_only_tarball_is_returned_unchanged():
    tarball = source_tarball({"app.py": b"print(1)\n", "README.md": b"# hi\n"})
    out = strip_unreviewable_binaries(tarball)
    assert out == tarball


def test_text_like_formats_are_kept():
    """A lockfile or an SVG (XML text, not a binary image format) is kept
    -- only unambiguously unreadable binary formats are stripped."""
    tarball = source_tarball({"icon.svg": b"<svg></svg>", "poetry.lock": b"x = 1\n"})
    out = strip_unreviewable_binaries(tarball)
    assert _names(out) == _names(tarball)


def test_directories_and_their_members_survive_stripping():
    tarball = source_tarball(
        {"assets/logo.png": b"\x89PNG", "assets/readme.txt": b"hi"}
    )
    out = strip_unreviewable_binaries(tarball)
    names = _names(out)
    assert "src/assets" in names
    assert "src/assets/readme.txt" in names
    assert "src/assets/logo.png" not in names


def test_file_content_is_preserved_for_kept_members():
    body = b"print('hello world')\n"
    tarball = source_tarball(
        {"app.py": b"print(1)\n", "big.png": b"\0" * 10_000, "run.py": body}
    )
    out = strip_unreviewable_binaries(tarball)
    with tarfile.open(fileobj=io.BytesIO(out), mode="r:gz") as tf:
        extracted = tf.extractfile("src/run.py")
        assert extracted is not None
        assert extracted.read() == body


def test_stripping_shrinks_a_screenshot_heavy_tarball():
    """The motivating case: many large PNGs dwarfing the real source."""
    files = {"app.py": b"print(1)\n"}
    files.update(
        {f"docs/screenshots/shot{i}.png": b"\x89PNG" * 50_000 for i in range(10)}
    )
    tarball = source_tarball(files)
    out = strip_unreviewable_binaries(tarball)
    assert len(out) < len(tarball) / 2
    assert _sizes(out) == {"src/app.py": len(b"print(1)\n")}


def test_an_unreadable_archive_is_returned_unchanged():
    garbage = b"not a gzip tar at all"
    assert strip_unreviewable_binaries(garbage) == garbage


def test_a_truncated_gzip_member_is_returned_unchanged():
    truncated = gzip.compress(b"short")[:4]
    assert strip_unreviewable_binaries(truncated) == truncated


def test_repacking_is_deterministic_across_a_clock_tick(monkeypatch):
    """The gzip header's mtime is pinned, so the same input repacks to the
    same bytes even when the wall clock moves between calls (a CI failure
    on #1261: two repacks a second apart differed in header byte 4)."""
    import time

    tarball = source_tarball({"app.py": b"print(1)\n", "logo.png": b"\x89PNG" * 100})
    first = strip_unreviewable_binaries(tarball)
    monkeypatch.setattr(time, "time", lambda: 2_000_000_000.0)
    assert strip_unreviewable_binaries(tarball) == first
    assert gzip.decompress(first)  # still a valid gzip stream
