# SPDX-License-Identifier: MIT
"""A repo-audit shard written as an ordinary review fixture."""

from __future__ import annotations

import json
import os
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer import audit_fixture as af
from atlas_reviewer import cli
from atlas_reviewer.audit_fixture import (
    added_file_diff,
    build_shard_fixture,
    write_history,
)
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.repo_audit import repo_excludes


def test_added_file_diff_counts_lines_and_marks_a_missing_final_newline():
    assert "@@ -0,0 +1,2 @@\n+a\n+b\n" in added_file_diff("x.py", "a\nb\n")
    tail = added_file_diff("x.py", "a\nb")
    assert "@@ -0,0 +1,2 @@" in tail and tail.endswith("\\ No newline at end of file\n")
    assert "@@" not in added_file_diff("empty.py", "")


def _checkout(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x = 1\ny = 2\n")
    (tmp_path / "pkg" / "blob.bin").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "other.py").write_text("z = 3\n")
    (tmp_path / "REVIEW.md").write_text("# policy\n")
    return ["pkg/a.py", "pkg/blob.bin", "other.py", "REVIEW.md"]


def test_the_fixture_is_a_synthetic_pull_request_the_reader_serves(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    tracked = _checkout(root)
    out, unreadable = build_shard_fixture(
        root, tracked, "pkg", ["pkg/a.py", "pkg/blob.bin"], tmp_path / "fx", repo="o/r"
    )
    assert unreadable == ("pkg/blob.bin",)
    event = json.loads((out / "event.json").read_text())
    github = FixtureGitHub(out)
    pull = github.get_pull("o/r", event["pr_number"])
    assert pull["changed_files"] == 1 and pull["head"]["sha"] == event["head_sha"]
    diff = github.get_pull_diff("o/r", 1)
    assert "+++ b/pkg/a.py" in diff and "blob.bin" not in diff
    base7 = pull["base"]["sha"][:7]
    assert (out / "source" / "pkg" / "a.py").is_file()
    assert (out / f"source-{base7}" / "other.py").is_file()
    assert not (out / f"source-{base7}" / "pkg").exists()
    assert (out / "REVIEW.md").is_file()


def test_a_whole_repo_shard_gets_a_placeholder_base_and_a_rerun_is_refused(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("x\n")
    out, _ = build_shard_fixture(root, ["a.py"], "all", ["a.py"], tmp_path / "fx")
    base = next(p for p in out.iterdir() if p.name.startswith("source-"))
    assert [p.name for p in base.iterdir()] == [".atlas-audit-base"]
    with pytest.raises(FileExistsError):
        build_shard_fixture(root, ["a.py"], "all", ["a.py"], out)


def test_repo_excludes_reads_the_review_md_line_and_names_bad_patterns():
    patterns, notes = repo_excludes(
        "audit_paths_exclude: ^collapsed/, \\.claude/skills/  # mirrors\naudit_paths_exclude: (\n"
    )
    assert patterns == ("^collapsed/", "\\.claude/skills/")
    assert len(notes) == 1 and "invalid regex" in notes[0]
    assert repo_excludes("# nothing here\n") == ((), ())


def _run(*argv, env=None):
    import io

    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), env=env or {}, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def _git(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "login.py").write_text("x = 1\n" * 50)
    (tmp_path / "mirror").mkdir()
    (tmp_path / "mirror" / "copy.py").write_text("y = 1\n" * 50)
    (tmp_path / "REVIEW.md").write_text("audit_paths_exclude: ^mirror/\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


def test_audit_plan_honours_the_repo_exclude_key(tmp_path):
    code, out, _ = _run("audit-plan", "--root", str(_git(tmp_path)), "--all-skipped")
    assert code == cli.EXIT_OK
    assert "review pkg" in out and "review mirror" not in out
    # What a pattern leaves out is named (#1531).
    assert "exclude mirror/" in out


def test_audit_fixture_writes_the_top_shard_and_prints_the_estimate(tmp_path):
    root = _git(tmp_path / "repo")
    fx = tmp_path / "fx"
    code, out, _ = _run("audit-fixture", "--root", str(root), "--out", str(fx))
    assert (
        code == cli.EXIT_OK and "shard: pkg" in out and "estimate for this shard" in out
    )
    assert (fx / "pull.diff").read_text().count("+++ b/") == 1
    again, _, err = _run("audit-fixture", "--root", str(root), "--out", str(fx))
    assert again == cli.EXIT_USAGE and "not empty" in err
    missing, _, err = _run(
        "audit-fixture",
        "--root",
        str(root),
        "--out",
        str(tmp_path / "f2"),
        "--shard",
        "nope",
    )
    assert missing == cli.EXIT_USAGE and "not a planned shard" in err


def test_symlinks_and_outside_paths_are_not_followed(tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("SECRET-OUTSIDE-CHECKOUT\n")
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "ok.py").write_text("x = 1\n")
    (repo / "pkg" / "link.py").symlink_to(outside)
    out, unread = build_shard_fixture(
        repo,
        ["pkg/ok.py", "pkg/link.py"],
        "pkg",
        ["pkg/ok.py", "pkg/link.py"],
        tmp_path / "fx",
    )
    assert unread == ("pkg/link.py",)
    assert "SECRET-OUTSIDE-CHECKOUT" not in (out / "pull.diff").read_text()
    assert not (out / "source" / "pkg" / "link.py").exists()


def test_exclude_patterns_survive_hash_and_braces():
    pats, notes = repo_excludes("audit_paths_exclude: ^src/C#/, ^gen{1,3}/ # note\n")
    assert pats == ("^src/C#/", "^gen{1,3}/") and notes == ()


def test_excluded_paths_stay_in_the_trees_but_out_of_the_diff(tmp_path):
    repo = _git(tmp_path / "r")
    code, out, _ = _run(
        "audit-fixture", "--root", str(repo), "--out", str(tmp_path / "fx")
    )
    assert code == 0
    # Mirrors are not audited, but tests read them: 48 tests of this repo
    # fail in a tree without them.
    assert (tmp_path / "fx" / "source" / "mirror" / "copy.py").is_file()
    assert "mirror/" not in (tmp_path / "fx" / "pull.diff").read_text()
    assert "ceiling:" in out and "--provider" in out
    base = next(d for d in (tmp_path / "fx").iterdir() if d.name.startswith("source-"))
    line = [
        x
        for x in (base / "REVIEW.md").read_text().splitlines()
        if x.startswith("review_ceiling_usd:")
    ]
    assert line == ["review_ceiling_usd: 6.00"]


def test_ceiling_never_exceeds_the_operator_ceiling(tmp_path):
    repo = _git(tmp_path / "r")
    code, out, _ = _run(
        "audit-fixture",
        "--root",
        str(repo),
        "--out",
        str(tmp_path / "fx"),
        env={"ATLAS_REVIEW_CEILING_USD": "2"},
    )
    assert code == 0 and "$2.00" in out
    base = next(d for d in (tmp_path / "fx").iterdir() if d.name.startswith("source-"))
    assert "review_ceiling_usd: 2.00\n" in (base / "REVIEW.md").read_text()


def test_a_sub_cent_ceiling_is_refused(tmp_path):
    from decimal import Decimal

    from atlas_reviewer.audit_fixture import with_ceiling

    assert with_ceiling("", Decimal("0.019")) == "review_ceiling_usd: 0.01\n"
    with pytest.raises(ValueError):
        with_ceiling("", Decimal("0.005"))


def test_root_guideline_files_that_link_outside_are_not_copied(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("SECRET-OUTSIDE-CHECKOUT\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    (repo / "AGENTS.md").symlink_to(outside)
    (repo / "REVIEW.md").symlink_to(outside)
    out, _ = build_shard_fixture(repo, ["a.py"], "s", ["a.py"], tmp_path / "fx")
    assert not (out / "agents-md.txt").exists()
    assert not (out / "REVIEW.md").exists()


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("audit_paths_exclude:   # mirrors\n", ()),
        ("audit_paths_exclude:  # e.g. collapsed/, .claude/\n", ()),
        ("audit_paths_exclude: ^a[{]/, ^b/\n", ("^a[{]/", "^b/")),
        ("audit_paths_exclude: ^a\\{/, ^b/\n", ("^a\\{/", "^b/")),
        ("audit_paths_exclude: ^a[],]/, ^b/\n", ("^a[],]/", "^b/")),
        ("audit_paths_exclude: ^a[^],]/, ^b/\n", ("^a[^],]/", "^b/")),
    ],
)
def test_exclude_line_comment_and_class_edges(line, expected):
    assert repo_excludes(line) == (expected, ())


def test_ceiling_is_written_into_the_base_review_md(tmp_path):
    from decimal import Decimal

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    (repo / "REVIEW.md").write_text("keep: me\nreview_ceiling_usd: 25\n")
    out, _ = build_shard_fixture(
        repo,
        ["a.py", "REVIEW.md"],
        "s",
        ["a.py"],
        tmp_path / "fx",
        ceiling_usd=Decimal("2.5"),
    )
    base = next(d for d in out.iterdir() if d.name.startswith("source-"))
    assert (base / "REVIEW.md").read_text() == "keep: me\nreview_ceiling_usd: 2.50\n"
    # a shard that holds REVIEW.md leaves the base with the ceiling line only
    out2, _ = build_shard_fixture(
        repo,
        ["a.py", "REVIEW.md"],
        "s",
        ["REVIEW.md"],
        tmp_path / "fx2",
        ceiling_usd=Decimal("2.5"),
    )
    base2 = next(d for d in out2.iterdir() if d.name.startswith("source-"))
    assert (base2 / "REVIEW.md").read_text() == "review_ceiling_usd: 2.50\n"


def test_default_operator_ceiling_caps_a_large_audit_budget(tmp_path):
    repo = _git(tmp_path / "r")
    code, _, _ = _run(
        "audit-fixture",
        "--root",
        str(repo),
        "--out",
        str(tmp_path / "fx"),
        env={"ATLAS_AUDIT_RUN_CEILING_USD": "20", "ATLAS_AUDIT_DAILY_CAP_USD": "100"},
    )
    assert code == 0
    base = next(d for d in (tmp_path / "fx").iterdir() if d.name.startswith("source-"))
    assert "review_ceiling_usd: 10.00\n" in (base / "REVIEW.md").read_text()


def test_the_flag_sets_the_ceiling_and_a_sub_cent_one_writes_nothing(tmp_path):
    repo = _git(tmp_path / "r")
    code, out, _ = _run(
        "audit-fixture",
        "--root",
        str(repo),
        "--out",
        str(tmp_path / "fx"),
        "--review-ceiling-usd",
        "1.5",
    )
    assert code == 0 and "$1.50" in out
    code, _, err = _run(
        "audit-fixture",
        "--root",
        str(repo),
        "--out",
        str(tmp_path / "fx2"),
        "--review-ceiling-usd",
        "0.005",
    )
    assert code == 2 and "one cent" in err
    assert not (tmp_path / "fx2").exists()


def test_with_ceiling_edges():
    from decimal import Decimal

    from atlas_reviewer.audit_fixture import round_ceiling, with_ceiling

    assert round_ceiling(Decimal("1.999")) == Decimal("1.99")
    one = with_ceiling("note\u2028review_ceiling_usd: 25\n", Decimal(6))
    assert one.count("review_ceiling_usd:") == 1
    big = "x" * 65_520 + "\n"
    with pytest.raises(ValueError, match="size bound"):
        with_ceiling(big, Decimal(6))


def test_an_empty_flag_is_refused_and_the_printed_ceiling_is_the_stored_one(tmp_path):
    repo = _git(tmp_path / "r")
    code, _, err = _run(
        "audit-fixture",
        "--root",
        str(repo),
        "--out",
        str(tmp_path / "a"),
        "--review-ceiling-usd",
        "",
    )
    assert code == 2 and "number" in err
    code, out, _ = _run(
        "audit-fixture",
        "--root",
        str(repo),
        "--out",
        str(tmp_path / "b"),
        "--review-ceiling-usd",
        "1.999",
    )
    assert code == 0 and "$1.99" in out and "$2.00" not in out


def test_a_non_utf8_base_review_md_keeps_its_bytes(tmp_path):
    from decimal import Decimal

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    (repo / "REVIEW.md").write_bytes(b"review_dependency_advisories: off\n\xff\n")
    out, _ = build_shard_fixture(
        repo,
        ["a.py", "REVIEW.md"],
        "s",
        ["a.py"],
        tmp_path / "fx",
        ceiling_usd=Decimal(3),
    )
    base = next(d for d in out.iterdir() if d.name.startswith("source-"))
    data = (base / "REVIEW.md").read_bytes()
    assert data.startswith(b"review_dependency_advisories: off\n\xff\n")
    assert data.endswith(b"review_ceiling_usd: 3.00\n")


def test_an_over_bound_review_md_is_refused_before_anything_is_written(tmp_path):
    from decimal import Decimal

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    (repo / "REVIEW.md").write_text("review_ceiling_usd: 25\n" + "x" * 65_520 + "\n")
    with pytest.raises(ValueError, match="size bound"):
        build_shard_fixture(
            repo,
            ["a.py", "REVIEW.md"],
            "s",
            ["a.py"],
            tmp_path / "fx",
            ceiling_usd=Decimal(6),
        )
    assert not (tmp_path / "fx").exists() or not any((tmp_path / "fx").iterdir())


def test_crlf_in_the_base_review_md_is_kept(tmp_path):
    from decimal import Decimal

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n")
    (repo / "REVIEW.md").write_bytes(b"keep: me\r\nreview_ceiling_usd: 25\r\n")
    out, _ = build_shard_fixture(
        repo,
        ["a.py", "REVIEW.md"],
        "s",
        ["a.py"],
        tmp_path / "fx",
        ceiling_usd=Decimal(6),
    )
    base = next(d for d in out.iterdir() if d.name.startswith("source-"))
    assert (
        base / "REVIEW.md"
    ).read_bytes() == b"keep: me\r\nreview_ceiling_usd: 6.00\n"


def test_executable_bits_survive_in_both_trees(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    tracked = _checkout(root)
    script = root / "run.sh"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)
    (root / "REVIEW.md").chmod(0o444)
    out, _ = build_shard_fixture(
        root, [*tracked, "run.sh"], "pkg", ["pkg/a.py"], tmp_path / "fx", repo="o/r"
    )
    trees = [d for d in out.iterdir() if d.name.startswith("source")]
    assert len(trees) == 2
    assert all(os.access(d / "run.sh", os.X_OK) for d in trees)
    assert all(os.access(d / "REVIEW.md", os.W_OK) for d in trees if d.name != "source")


@pytest.fixture(autouse=True)
def _no_git_location_overrides(monkeypatch):
    for var in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_COMMON_DIR",
    ):
        monkeypatch.delenv(var, raising=False)


def _repo_with_commits(path, n):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    for i in range(n):
        (path / "a.py").write_text(f"x = {i}\n")
        subprocess.run(["git", "-C", str(path), "add", "a.py"], check=True)
        subprocess.run(
            ["git", "-C", str(path), "commit", "-qm", f"c{i}"], check=True, env=env
        )
    return path


def _rev(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def test_history_is_real_ancestry_plus_one_audit_commit(tmp_path):
    repo = _repo_with_commits(tmp_path / "r", 3)
    out = tmp_path / "fx"
    out.mkdir()
    result = write_history(repo, out, "pkg")
    assert not isinstance(result, str)
    head, base, kept = result
    assert kept is None
    real_head = _rev(repo, "rev-parse", "HEAD")
    assert base == real_head and head != real_head
    assert (out / "history-base.txt").read_text().strip() == base
    # The bundle is self-contained and carries the ref the staging fetches.
    side = tmp_path / "side"
    subprocess.run(["git", "init", "--bare", "-q", str(side)], check=True)
    assert f"{head} refs/heads/atlas-history" in _rev(
        side, "bundle", "list-heads", str(out / "history.bundle")
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(side),
            "fetch",
            "-q",
            str(out / "history.bundle"),
            "refs/heads/atlas-history:refs/atlas-history/head",
        ],
        check=True,
    )
    # git_log over the tools' base..head range is the one audit commit.
    log = _rev(side, "log", "--format=%s", f"{base}..{head}")
    assert log == "Audit pkg"
    assert _rev(side, "rev-list", "--count", base) == "3"
    assert _rev(side, "rev-parse", f"{head}^{{tree}}") == _rev(
        repo, "rev-parse", "HEAD^{tree}"
    )


def test_the_fixture_uses_the_real_history_commits(tmp_path):
    repo = _repo_with_commits(tmp_path / "r", 2)
    note: list[str] = []
    out, _ = build_shard_fixture(
        repo, ["a.py"], "s", ["a.py"], tmp_path / "fx", history_note=note
    )
    pull = json.loads((out / "pull.json").read_text())
    real_head = _rev(repo, "rev-parse", "HEAD")
    assert pull["base"]["sha"] == real_head
    assert (
        json.loads((out / "event.json").read_text())["head_sha"] == pull["head"]["sha"]
    )
    assert (out / f"source-{real_head[:7]}").is_dir()
    assert note and note[0].startswith("history: included")


def test_no_usable_history_leaves_the_synthetic_commits_and_says_why(
    tmp_path, monkeypatch
):
    one = _repo_with_commits(tmp_path / "one", 1)
    plain = tmp_path / "plain"
    plain.mkdir()
    shallow_src = _repo_with_commits(tmp_path / "src", 3)
    shallow = tmp_path / "shallow"
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", f"file://{shallow_src}", str(shallow)],
        check=True,
    )
    dirty = _repo_with_commits(tmp_path / "dirty", 2)
    (dirty / "a.py").write_text("changed\n")
    cases = {
        one: "single commit",
        plain: "not a complete",
        shallow: "not a complete",
        dirty: "uncommitted",
    }
    for root, reason in cases.items():
        out = tmp_path / f"fx-{root.name}"
        out.mkdir()
        result = write_history(root, out, "s")
        assert isinstance(result, str) and reason in result
        assert list(out.iterdir()) == []
    capped = _repo_with_commits(tmp_path / "capped", 2)
    monkeypatch.setattr("atlas_reviewer.audit_fixture.HISTORY_BUNDLE_MAX_BYTES", 1)
    out = tmp_path / "fx-capped"
    out.mkdir()
    result = write_history(capped, out, "s")
    assert isinstance(result, str) and "cap" in result  # two commits: nothing to trim
    assert list(out.iterdir()) == []
    note: list[str] = []
    build_shard_fixture(
        capped, ["a.py"], "s", ["a.py"], tmp_path / "fx2", history_note=note
    )
    assert note[0].startswith("history: none (") and "gap" in note[0]


def test_a_git_location_override_cannot_redirect_the_history(tmp_path, monkeypatch):
    repo = _repo_with_commits(tmp_path / "r", 2)
    other = _repo_with_commits(tmp_path / "other", 3)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    out = tmp_path / "fx"
    out.mkdir()
    result = write_history(repo, out, "s")
    assert not isinstance(result, str)
    monkeypatch.delenv("GIT_DIR")
    assert result[1] == _rev(repo, "rev-parse", "HEAD")


def test_a_failed_bundle_leaves_no_file(tmp_path, monkeypatch):
    repo = _repo_with_commits(tmp_path / "r", 2)
    out = tmp_path / "fx"
    out.mkdir()
    real_git = af._git

    def boom(root, *args):
        if args[:2] == ("bundle", "create"):
            Path(args[2]).write_bytes(b"partial")
            return None
        return real_git(root, *args)

    monkeypatch.setattr(af, "_git", boom)
    assert write_history(repo, out, "s") == "git failed"
    assert list(out.iterdir()) == []


def test_a_relative_output_path_still_gets_history(tmp_path, monkeypatch):
    repo = _repo_with_commits(tmp_path / "r", 2)
    work = tmp_path / "work"
    (work / "fx").mkdir(parents=True)
    monkeypatch.chdir(work)
    assert not isinstance(write_history(repo, Path("fx"), "s"), str)
    assert (work / "fx" / "history.bundle").is_file()


def test_head_tree_keeps_the_real_review_md_and_the_body_names_the_ceiling_line(
    tmp_path,
):
    root = tmp_path / "repo"
    root.mkdir()
    tracked = _checkout(root)
    (root / "REVIEW.md").write_text("review_ceiling_usd: 25\n")
    out, _ = build_shard_fixture(
        root,
        tracked,
        "pkg",
        ["pkg/a.py"],
        tmp_path / "fx",
        repo="o/r",
        ceiling_usd=Decimal("0.60"),
    )
    base = next(d for d in out.iterdir() if d.name.startswith("source-"))
    assert (out / "source" / "REVIEW.md").read_text() == "review_ceiling_usd: 25\n"
    assert "review_ceiling_usd: 0.60" in (base / "REVIEW.md").read_text()
    body = json.loads((out / "pull.json").read_text())["body"]
    assert "audit plumbing" in body
    # No ceiling written: no note, no rewrite.
    out2, _ = build_shard_fixture(root, tracked, "pkg", ["pkg/a.py"], tmp_path / "fx2")
    assert "audit plumbing" not in json.loads((out2 / "pull.json").read_text())["body"]


def test_setup_files_named_by_review_md_reach_the_fixture_root(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    tracked = _checkout(root)
    (root / "requirements.txt").write_text("pytest==8\n" + "# pin\n" * 20_000)
    (root / "REVIEW.md").write_text(
        "review_setup_commands: {python} -m pip install -r requirements.txt\n"
        "review_setup_files: requirements.txt\n"
    )
    note: list[str] = []
    out, _ = build_shard_fixture(
        root,
        [*tracked, "requirements.txt"],
        "pkg",
        ["pkg/a.py"],
        tmp_path / "fx",
        history_note=note,
    )
    assert (
        out / "requirements.txt"
    ).stat().st_size > 70_000  # over the 64 KiB read cap
    assert note[1].startswith("setup: included (requirements.txt)")
    # A declared file the checkout does not track is reported, not hidden.
    out2, _ = build_shard_fixture(
        root, tracked, "pkg", ["pkg/a.py"], tmp_path / "fx2", history_note=note
    )
    assert not (out2 / "requirements.txt").exists()
    assert "not copied" in note[-1] and "requirements.txt" in note[-1]


def test_setup_status_line_reports_a_dropped_or_oversized_spec(tmp_path):
    from atlas_reviewer.audit_fixture import write_setup_files
    from atlas_reviewer.repo_config import MAX_CHECKED_BYTES

    root = tmp_path / "repo"
    root.mkdir()
    cmd = "review_setup_commands: {python} -m pip install -r requirements.txt\n"
    (root / "REVIEW.md").write_text(cmd + cmd)
    out = tmp_path / "fx"
    out.mkdir()
    line = write_setup_files(root, out, ["REVIEW.md"])
    assert "will drop" in line
    (root / "REVIEW.md").write_text(cmd + "# pad\n" * (MAX_CHECKED_BYTES // 6 + 1))
    assert "over the reader's size bound" in write_setup_files(root, out, ["REVIEW.md"])


def test_a_history_over_the_cap_is_trimmed_to_the_last_commits_and_says_so(
    tmp_path, monkeypatch
):
    repo = _repo_with_commits(tmp_path / "r", 30)
    full = tmp_path / "full"
    full.mkdir()
    assert write_history(repo, full, "s").kept is None
    size = (full / "history.bundle").stat().st_size
    # Only a trimmed bundle fits under a cap just below the full one.
    monkeypatch.setattr(
        "atlas_reviewer.audit_fixture.HISTORY_BUNDLE_MAX_BYTES", size - 300
    )
    monkeypatch.setattr("atlas_reviewer.audit_fixture._TRIM_STEPS", (20, 5))
    out = tmp_path / "fx"
    out.mkdir()
    result = write_history(repo, out, "s")
    assert not isinstance(result, str) and result.kept == 20
    side = tmp_path / "side"
    subprocess.run(["git", "init", "--bare", "-q", str(side)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(side),
            "fetch",
            "-q",
            str(out / "history.bundle"),
            "refs/heads/atlas-history:refs/heads/h",
        ],
        check=True,
    )
    log = _rev(side, "log", "--format=%s", "h").splitlines()
    # audit commit, 20 real commits (newest first), one synthetic root.
    assert log[0] == "Audit s" and log[1:21] == [f"c{i}" for i in range(29, 9, -1)]
    assert log[-1].startswith("History before") and len(log) == 22
    assert _rev(side, "rev-parse", "h~1") == result.base
    assert (out / "history-base.txt").read_text().strip() == result.base
    # The kept commits' trees are the real ones.
    assert _rev(side, "show", "h~1:a.py") == "x = 29"
    assert _rev(side, "show", "h~21:a.py") == "x = 9"
    note: list[str] = []
    fx, _ = build_shard_fixture(
        repo, ["a.py"], "s", ["a.py"], tmp_path / "fx2", history_note=note
    )
    assert note[0].startswith("history: trimmed to the last 20 commits")
    assert "last 20 commits" in json.loads((fx / "pull.json").read_text())["body"]


def _commit_as(repo, who, date, message, filename, text, encoding=None):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": who,
        "GIT_AUTHOR_EMAIL": f"{who}@x",
        "GIT_COMMITTER_NAME": who,
        "GIT_COMMITTER_EMAIL": f"{who}@x",
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
    }
    (repo / filename).write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", filename], check=True)
    cmd = ["git", "-C", str(repo)]
    if encoding:
        cmd += ["-c", f"i18n.commitEncoding={encoding}"]
    subprocess.run(
        [*cmd, "commit", "-q", "-F", "-"], input=message, check=True, env=env
    )


def test_a_trimmed_history_keeps_real_authors_dates_messages_and_merges(
    tmp_path, monkeypatch
):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    d = "2020-01-0{}T10:00:00+0000"
    for i in range(60):
        _commit_as(
            repo,
            "old",
            d.format(1),
            f"filler {i}\n".encode(),
            "f.txt",
            f"{i}\n" * 50 + os.urandom(40).hex() + "\n",
        )
    _commit_as(repo, "old", d.format(1), b"old one\n", "a.txt", "1\n")
    _commit_as(repo, "ann", d.format(2), b"two\n\nbody line\n", "a.txt", "2\n")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "side"], check=True)
    _commit_as(repo, "sid", d.format(3), b"side work\n", "side.txt", "s\n")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "main"], check=True)
    _commit_as(repo, "bob", d.format(4), b"main work\n", "a.txt", "4\n")
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "mer",
        "GIT_AUTHOR_EMAIL": "m@x",
        "GIT_COMMITTER_NAME": "mer",
        "GIT_COMMITTER_EMAIL": "m@x",
        "GIT_AUTHOR_DATE": d.format(5),
        "GIT_COMMITTER_DATE": d.format(5),
    }
    subprocess.run(
        ["git", "-C", str(repo), "merge", "-q", "--no-ff", "side", "-m", "merge side"],
        check=True,
        env=env,
    )
    _commit_as(
        repo,
        "lat",
        d.format(6),
        "caf\xe9\n".encode("latin-1"),
        "a.txt",
        "6\n",
        encoding="ISO-8859-1",
    )
    full = tmp_path / "full"
    full.mkdir()
    size = write_history(repo, full, "s") and (full / "history.bundle").stat().st_size
    monkeypatch.setattr(
        "atlas_reviewer.audit_fixture.HISTORY_BUNDLE_MAX_BYTES", size * 9 // 10
    )
    monkeypatch.setattr("atlas_reviewer.audit_fixture._TRIM_STEPS", (4,))
    out = tmp_path / "fx"
    out.mkdir()
    result = write_history(repo, out, "s")
    assert not isinstance(result, str) and result.kept == 4
    side = tmp_path / "side-bare"
    subprocess.run(["git", "init", "--bare", "-q", str(side)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(side),
            "fetch",
            "-q",
            str(out / "history.bundle"),
            "refs/heads/atlas-history:refs/heads/h",
        ],
        check=True,
    )
    fmt = "--format=%an|%ae|%ad|%cd|%P"
    # Kept commits: bob, sid, merge, lat (4 newest). Authors, dates, parents shape.
    rows = _rev(side, "log", "--date=iso-strict", fmt, "h~1", "-n", "4").splitlines()
    names = [r.split("|")[0] for r in rows]
    assert sorted(names) == ["bob", "lat", "mer", "sid"]
    merge_row = next(r for r in rows if r.startswith("mer|"))
    assert len(merge_row.split("|")[4].split()) == 2  # still a two-parent merge
    assert "2020-01-05T10:00:00" in merge_row  # git prints UTC as +00:00 or Z
    # The side commit blames to its own author, not the merger.
    assert (
        _rev(side, "blame", "-e", "--porcelain", "h~1", "--", "side.txt").count(
            "author sid"
        )
        == 1
    )
    # Roots are dated like the commit they stand for, not now.
    roots = _rev(
        side, "log", "--date=iso-strict", "--format=%ad|%s", "--max-parents=0", "h"
    ).splitlines()
    assert roots and all(r.startswith("2020-") and "History before" in r for r in roots)
    # A Latin-1 message survives with its encoding header.
    raw = subprocess.run(
        [
            "git",
            "-C",
            str(side),
            "cat-file",
            "commit",
            _rev(side, "log", "--format=%H", "--author=lat", "h~1", "-n", "1"),
        ],
        capture_output=True,
        check=True,
    ).stdout
    assert b"encoding ISO-8859-1" in raw and "caf\xe9".encode("latin-1") in raw
    # A repo with no more commits than the smallest step reports why nothing was trimmed.
    short = _repo_with_commits(tmp_path / "short", 3)
    monkeypatch.setattr("atlas_reviewer.audit_fixture.HISTORY_BUNDLE_MAX_BYTES", 1)
    out2 = tmp_path / "fx3"
    out2.mkdir()
    reason = write_history(short, out2, "s")
    assert isinstance(reason, str) and "too few commits to trim" in reason


def test_a_trimmed_history_keeps_the_newest_commits_after_a_long_lived_branch(
    tmp_path, monkeypatch
):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    _commit_as(repo, "a", "2020-01-01T00:00:00+0000", b"base\n", "base.txt", "b\n")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "side"], check=True)
    for i in range(12):
        _commit_as(
            repo,
            "s",
            f"2020-01-{i + 2:02d}T00:00:00+0000",
            f"side {i}\n".encode(),
            "side.txt",
            f"{i}\n",
        )
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "main"], check=True)
    for i in range(12):
        _commit_as(
            repo,
            "m",
            f"2020-04-{i + 1:02d}T00:00:00+0000",
            f"main {i}\n".encode(),
            "main.txt",
            f"{i}\n" + os.urandom(60).hex() * 5,
        )
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "x",
        "GIT_AUTHOR_EMAIL": "x@x",
        "GIT_COMMITTER_NAME": "x",
        "GIT_COMMITTER_EMAIL": "x@x",
        "GIT_AUTHOR_DATE": "2020-05-01T00:00:00+0000",
        "GIT_COMMITTER_DATE": "2020-05-01T00:00:00+0000",
    }
    subprocess.run(
        ["git", "-C", str(repo), "merge", "-q", "--no-ff", "side", "-m", "merge"],
        check=True,
        env=env,
    )
    full = tmp_path / "full"
    full.mkdir()
    write_history(repo, full, "s")
    size = (full / "history.bundle").stat().st_size
    monkeypatch.setattr(
        "atlas_reviewer.audit_fixture.HISTORY_BUNDLE_MAX_BYTES", size - 300
    )
    monkeypatch.setattr("atlas_reviewer.audit_fixture._TRIM_STEPS", (10,))
    out = tmp_path / "fx"
    out.mkdir()
    result = write_history(repo, out, "s")
    assert not isinstance(result, str) and result.kept == 10
    side = tmp_path / "side-bare"
    subprocess.run(["git", "init", "--bare", "-q", str(side)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(side),
            "fetch",
            "-q",
            str(out / "history.bundle"),
            "refs/heads/atlas-history:refs/heads/h",
        ],
        check=True,
    )
    # The merge and the newest mainline commits are kept, not January's side branch.
    blame = _rev(side, "blame", "--porcelain", "h~1", "--", "main.txt")
    assert "History before" not in blame
    subjects = _rev(side, "log", "--format=%s", "h~1", "-n", "10").splitlines()
    assert subjects[0] == "merge" and "main 11" in subjects and "main 3" in subjects


def test_one_unrewritable_commit_does_not_stop_the_smaller_steps(tmp_path, monkeypatch):
    repo = _repo_with_commits(tmp_path / "r", 12)
    out = tmp_path / "fx"
    out.mkdir()
    full = tmp_path / "full"
    full.mkdir()
    write_history(repo, full, "s")
    size = (full / "history.bundle").stat().st_size
    monkeypatch.setattr(
        "atlas_reviewer.audit_fixture.HISTORY_BUNDLE_MAX_BYTES", size - 100
    )
    monkeypatch.setattr("atlas_reviewer.audit_fixture._TRIM_STEPS", (11, 5))
    real_parts = af._commit_parts
    calls = {"n": 0}

    def flaky(side, sha):
        calls["n"] += 1
        if calls["n"] == 2:  # fails only during the first (largest) step
            raise af._TrimFailed
        return real_parts(side, sha)

    monkeypatch.setattr(af, "_commit_parts", flaky)
    result = write_history(repo, out, "s")
    assert not isinstance(result, str) and result.kept == 5
