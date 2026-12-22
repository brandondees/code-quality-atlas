"""A directory-backed fixture serves the same tarball bytes on every read."""

from __future__ import annotations

import gzip

from atlas_reviewer import github_fixture


def test_two_tarball_reads_return_identical_bytes(tmp_path, monkeypatch):
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "a.py").write_text("x = 1\n")
    reader = github_fixture.FixtureGitHub(tmp_path)
    # Each read sees a clock five seconds later, as two reads straddling a
    # second boundary would.
    ticks = [1_000_000.0]

    def later() -> float:
        ticks[0] += 5
        return ticks[0]

    monkeypatch.setattr(gzip.time, "time", later)
    first = reader.get_tarball("o/r", "a" * 40, 2**20)
    second = reader.get_tarball("o/r", "a" * 40, 2**20)
    assert first == second
