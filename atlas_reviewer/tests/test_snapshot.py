# SPDX-License-Identifier: MIT
"""The PR snapshot builder, and the committed parity anchors' fixtures.

The pure assembly is tested against canned payloads; the committed
anchors are tested against the parity keys they serve; and each anchor
runs the real `eval-run` driver end to end, offline, with the scripted
reviewer -- the stage-0 check the parity brief's slice S3 asks for: the
live context builders, the coordinator, the draft and the run file all
over the recorded snapshot, spending nothing. The honest run executes
the anchor tree's own declared CI commands too (its full test suite and
type check among them) and runs where that cost is accepted -- pushes to
main, in CI; pull-request runs exercise the same driver with those
declared commands scaled to no-ops."""

import io
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from atlas_reviewer import cli, snapshot
from atlas_reviewer.conversation import guidelines_block
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.github_fixture import FixtureGitHub
from atlas_reviewer.history_source import fixture_history
from atlas_reviewer.snapshot import (
    _REPO_LOCATION_VARS,
    GhApiReader,
    SnapshotFetchError,
    SnapshotSpec,
    SnapshotTimeoutError,
    _declared_setup_files,
    _default_branch_file,
    _logs,
    _reconstructed_body,
    fetch_snapshot,
    git_bundle,
    git_cutoff,
    resolve_commits,
    select_before,
    write_snapshot,
)
from atlas_reviewer.tests.helpers import FIXTURE

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
PR640 = REPO_ROOT / "atlas_reviewer" / "fixtures" / "pr640"
PR661 = REPO_ROOT / "atlas_reviewer" / "fixtures" / "pr661"
SAMPLE_SCENARIOS = FIXTURE / "scenarios"

HEAD_640 = "0fe45e5ea79f3abd8e07488a01b623186df96692"
BASE_640 = "771925a538d6744b6017175e8fe5f170abf27a6d"
HEAD_661 = "28854775e5965eb554b368cc3a543969a635b681"


def _require_fixture_binaries(*fixture_dirs: Path) -> None:
    """Skip when a committed anchor's large binaries are absent from this
    tree.

    `.gitattributes` export-ignores the fixtures' two `history.bundle`s
    and four source tarballs from GitHub's source archives and `git
    archive` (D100), so the tree the reviewer service stages for a review
    of this repo -- the tree its `run_tests` tool runs this suite
    against -- does not carry them. A checkout (CI, a dev clone) has
    every file and runs these tests. Skipping with the reason named keeps
    an archive-staged review from reporting phantom fixture failures,
    while a missing binary in a real checkout is still caught by
    `tests/test_repo_tarball_archive_under_cap.py`'s presence pin and the
    suite run there."""
    for fixture_dir in fixture_dirs:
        for name in ("source.tar.gz", "history.bundle"):
            if not (fixture_dir / name).is_file():
                pytest.skip(
                    f"{fixture_dir / name} is absent from this tree: "
                    ".gitattributes export-ignores the fixture binaries "
                    "from source archives (D100), so an archive-staged "
                    "tree does not carry them -- run from a checkout to "
                    "exercise this test"
                )


def _git_env(**overrides: str) -> dict[str, str]:
    """The environment a test's git subprocess runs under: the caller's,
    minus the repository-location overrides (so an exported `GIT_DIR` or
    `GIT_INDEX_FILE` in the invoking session cannot redirect a temporary
    repository's operations at the caller's own repository or index),
    plus the caller's explicit overrides (`GIT_COMMITTER_DATE` and
    friends stay expressible)."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in _REPO_LOCATION_VARS
    }  # fmt: skip
    env.update(overrides)
    return env


BASE_661 = "f82b4bf18b252daf76759f21d2b09ed4f09d39c9"


# --- the pure assembly ---


def test_select_before_keeps_strictly_older_and_keeps_a_pending_remark():
    entries = [
        {"id": 1, "created_at": "2026-11-13T19:32:00Z"},
        {"id": 2, "created_at": "2026-11-13T19:33:07Z"},
        {"id": 3, "created_at": "2026-11-13T19:33:08Z"},
        {"id": 4},
        {"id": 5, "created_at": None},
    ]
    kept = select_before(entries, "2026-11-13T19:33:07Z", "created_at")
    assert [e["id"] for e in kept] == [1, 4, 5]
    # A pending review has no submitted_at yet: it reads as older than
    # any instant and is kept, whatever the cutoff.
    assert select_before(entries, "2026-11-13T19:33:07Z", "submitted_at") == entries


def _seed_repo(path: Path):
    path.mkdir(parents=True, exist_ok=True)

    def git(*args, **kwargs):
        return subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True,
            text=True,
            check=True,
            env=_git_env(**kwargs),
        ).stdout

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (path / "a.txt").write_text("one\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD").strip()
    (path / "b.txt").write_text("two\n")
    git("add", "-A")
    git("commit", "-qm", "first\n\nthe body")
    first = git("rev-parse", "HEAD").strip()
    (path / "c.txt").write_text("three\n")
    git("add", "-A")
    git("commit", "-qm", "second")
    head = git("rev-parse", "HEAD").strip()
    return base, first, head


def test_the_default_cutoff_converts_a_non_utc_committer_to_utc(tmp_path):
    """The cutoff is the anchor commit's committer date converted to UTC
    in GitHub's `...Z` shape: a `+02:00` committer offset must not
    compare lexicographically against the remarks' `Z` timestamps, or
    remarks posted between the true push instant and the local-clock
    reading leak into the fixture (revert-check: the pass-through
    normalization keeps them)."""
    base, _first, _head = _seed_repo(tmp_path)
    env = _git_env(GIT_COMMITTER_DATE="2026-11-13T21:33:07+02:00")
    subprocess.run(
        ["git", "-C", str(tmp_path), "commit", "--allow-empty", "-qm", "tz"],
        env=env,
        capture_output=True,
        check=True,
    )
    later = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        env=_git_env(),
    ).stdout.strip()
    assert git_cutoff(tmp_path, later) == "2026-11-13T19:33:07Z"
    # The seeded repo's own commits still normalize cleanly.
    assert git_cutoff(tmp_path, base).endswith("Z")


def test_git_bundle_leaves_the_operators_refs_alone(tmp_path):
    """The `atlas-history` ref is the bundle command's own addressing
    need, not a change to the checkout: a ref the operator's repository
    already carries by that name is saved and restored to its own value,
    and one that did not exist is deleted again -- in both cases the
    builder leaves the operator's refs exactly as it found them, whatever
    the bundle's outcome (revert-check: the unconditional delete removes
    the operator's ref instead of restoring it)."""
    _base, _first, head = _seed_repo(tmp_path)
    dest = tmp_path / "history.bundle"
    git_bundle(tmp_path, head, dest)
    refs = subprocess.run(
        ["git", "-C", str(tmp_path), "show-ref", "refs/heads/atlas-history"],
        capture_output=True,
        text=True,
        check=False,
        env=_git_env(),
    )
    assert refs.returncode != 0
    bundle_heads = subprocess.run(
        ["git", "bundle", "list-heads", str(dest)],
        capture_output=True,
        text=True,
        check=True,
        env=_git_env(),
    ).stdout
    assert f"{head} refs/heads/atlas-history" in bundle_heads

    # A pre-existing ref of the same name survives the build unchanged.
    other = tmp_path / "other"
    _base2, _first2, theirs_tip_before = _seed_repo(other)
    (other / "mine.txt").write_text("the operator's own\n")
    subprocess.run(
        ["git", "-C", str(other), "add", "-A"], capture_output=True, check=True
    )
    subprocess.run(
        ["git", "-C", str(other), "commit", "-qm", "the operator's own tip"],
        capture_output=True,
        check=True,
        env=_git_env(),
    )  # fmt: skip
    theirs_tip = subprocess.run(
        ["git", "-C", str(other), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
        env=_git_env(),
    ).stdout.strip()
    subprocess.run(
        ["git", "-C", str(other), "update-ref", "refs/heads/atlas-history", theirs_tip],
        capture_output=True,
        check=True,
        env=_git_env(),
    )  # fmt: skip
    git_bundle(other, theirs_tip_before, tmp_path / "other-bundle")
    restored = subprocess.run(
        ["git", "-C", str(other), "rev-parse", "refs/heads/atlas-history"],
        capture_output=True,
        text=True,
        check=True,
        env=_git_env(),
    ).stdout.strip()
    assert restored == theirs_tip


def test_the_log_order_is_failing_first_wherever_the_failure_ran():
    """The build's log order is failing jobs first -- whatever run or
    commit they belong to, newest run first -- then the anchor run's
    remaining jobs, then the rest: a failing job on the anchor head
    ranks with the failures, not behind them (revert-check: the
    anchor-head check ahead of the failure check demotes it)."""

    class Recording:
        def __init__(self):
            self.fetched = []

        def raw(self, path, *, accept=None):
            self.fetched.append(path)
            return b"log"

        def get(self, path):
            raise AssertionError(f"unexpected get {path}")

        def items(self, path, key=None):
            raise AssertionError(f"unexpected items {path}")

    head = "h" * 40
    spec = SnapshotSpec("o/r", 1, head, "b" * 40, "br", "c")
    jobs = {
        5: [{"id": 1, "head_sha": "x" * 40, "conclusion": "failure"}],
        9: [
            {"id": 2, "head_sha": head, "conclusion": "failure"},
            {"id": 3, "head_sha": head, "conclusion": "success"},
        ],
    }
    reader = Recording()
    logs = _logs(spec, reader, jobs, head, 2, 1_000)
    assert set(logs) == {1, 2}
    assert [p.split("/")[-2] for p in reader.fetched] == ["2", "1"]


def test_resolve_commits_prefers_the_listing_and_rebuilds_what_it_lost(tmp_path):
    """The anchor lineage is `base..head` in history order; the current
    listing's entry is used where it covers a commit, and a commit the
    branch rebased away -- absent from the listing -- is rebuilt from
    the commit object in the listing's shape."""
    base, first, head = _seed_repo(tmp_path)
    spec = SnapshotSpec("o/r", 1, head, base, "b", "2026-01-01T00:00:00Z")
    listing = [
        {
            "sha": first,
            "commit": {"message": "first\n\nthe body", "committer": {"date": "x"}},
            "parents": [{"sha": base}],
        }
    ]
    ancestors = frozenset(
        subprocess.run(
            ["git", "-C", str(tmp_path), "rev-list", head],
            capture_output=True,
            text=True,
            check=True,
            env=_git_env(),
        ).stdout.split()
    )
    commits, source = resolve_commits(tmp_path, spec, listing, ancestors)
    assert [c["sha"] for c in commits] == [first, head]
    assert source == "github-listing+git-reconstructed"
    assert commits[0] == listing[0]
    rebuilt = commits[1]
    assert rebuilt["sha"] == head
    assert rebuilt["commit"]["message"] == "second"
    assert rebuilt["commit"]["committer"]["date"]
    assert rebuilt["parents"] == [{"sha": first}]
    # A lineage the listing still covers whole needs no rebuild.
    commits2, source2 = resolve_commits(
        tmp_path,
        spec,
        listing * 0
        + [
            {
                "sha": first,
                "commit": {"message": "first\n\nthe body", "committer": {"date": "x"}},
                "parents": [{"sha": base}],
            },
            {
                "sha": head,
                "commit": {"message": "second", "committer": {"date": "y"}},
                "parents": [{"sha": first}],
            },
        ],
        ancestors,
    )
    assert [c["sha"] for c in commits2] == [first, head]
    assert source2 == "github-listing"


def _write(tmp_path: Path, spec: SnapshotSpec, **overrides) -> object:
    pull = {
        "number": spec.pr_number,
        "title": "t",
        "body": "github body",
        "user": {"login": "u"},
        "head": {"sha": "f" * 40, "ref": "later-branch"},
        "base": {"ref": "main"},
        "changed_files": 99,
        "labels": [],
        "requested_reviewers": [],
        "requested_teams": [],
        "draft": False,
    }
    kwargs = {
        "pull": pull,
        "diff": "diff --git a/x b/x",
        "commits": [{"sha": spec.head_sha, "commit": {"message": "m"}, "parents": []}],
        "issue_comments": [],
        "reviews": [],
        "review_comments": [],
        "check_runs": [{"id": 1, "head_sha": spec.head_sha, "name": "gate"}],
        "workflow_runs": [{"id": 5, "head_sha": spec.head_sha, "name": "ci"}],
        "jobs": {5: [{"id": 7, "head_sha": spec.head_sha, "name": "gate"}]},
        "artifacts": {5: []},
        "logs": {7: b"log"},
        "default_branch": "main",
        "review_md": b"setup spec",
        "agents_md": b"guidelines",
        "setup_files": {"requirements.txt": b"declared deps"},
        "diff_paths": 1,
        "commits_source": "github-listing",
        "trees": {
            "source.tar.gz": b"head tarball",
            f"source-{spec.base_sha[:7]}.tar.gz": b"base tarball",
        },
        "bundle": b"bundle",
    }
    kwargs.update(overrides)
    return write_snapshot(tmp_path, spec, **kwargs)


def test_write_snapshot_writes_the_documented_fixture_shape(tmp_path):
    """The files the loader reads, each in the loader's own shape: the
    event, the anchor-headed pull, the diff, the filtered listings, the
    CI records, the setup files, the trees, the bundle, and the
    manifest. The spec's body override leads with a provenance comment,
    so the written `pull.json` also pins that `write_snapshot` strips
    it: writing `spec.body` as given would put the comment, and the
    finding id it names, in the file."""
    spec = SnapshotSpec(
        "o/r", 7, "a" * 40, "b" * 40, "branch", "2026-01-01T00:00:00Z",
        body="<!-- provenance: names 661-m1 -->\nanchor body",
    )  # fmt: skip
    report = _write(tmp_path / "fx", spec)
    names = report.files
    for name in (
        "event.json", "pull.json", "pull.diff", "pull-commits.json",
        "issue-comments.json", "reviews.json", "review-comments.json",
        "check-runs.json", "workflow-runs.json", "jobs-5.json",
        "artifacts-5.json", "job-log-7.txt", "repository.json",
        "compare.json", "REVIEW.md", "agents-md.txt", "requirements.txt",
        "source.tar.gz", "source-bbbbbbb.tar.gz",
        "history.bundle", "history-base.txt", "snapshot.json",
    ):  # fmt: skip
        assert name in names, names
    pull = json.loads((tmp_path / "fx" / "pull.json").read_text())
    assert pull["head"]["sha"] == spec.head_sha
    assert pull["head"]["ref"] == "branch"
    assert pull["body"] == "anchor body"
    assert "661-m1" not in (tmp_path / "fx" / "pull.json").read_text()
    assert pull["changed_files"] == 1
    assert json.loads((tmp_path / "fx" / "event.json").read_text()) == {
        "repo": "o/r",
        "pr_number": 7,
        "head_sha": spec.head_sha,
    }
    assert json.loads((tmp_path / "fx" / "compare.json").read_text()) == {
        "merge_base_commit": {"sha": spec.base_sha}
    }
    assert (
        json.loads((tmp_path / "fx" / "check-runs.json").read_text())["total_count"]
        == 1
    )
    assert (tmp_path / "fx" / "job-log-7.txt").read_bytes() == b"log"
    assert (tmp_path / "fx" / "history.bundle").read_bytes() == b"bundle"
    # The loader's contract: the merge base rides beside the bundle.
    assert (tmp_path / "fx" / "history-base.txt").read_text().strip() == spec.base_sha
    assert (tmp_path / "fx" / "requirements.txt").read_bytes() == b"declared deps"
    assert (tmp_path / "fx" / "source.tar.gz").read_bytes() == b"head tarball"
    assert (tmp_path / "fx" / "source-bbbbbbb.tar.gz").read_bytes() == b"base tarball"
    manifest = json.loads((tmp_path / "fx" / "snapshot.json").read_text())
    assert manifest["counts"]["commits"] == 1
    assert manifest["commits_source"] == "github-listing"


def test_the_gh_reader_paginates_and_names_a_failed_read():
    class FakeGh:
        def __init__(self, pages):
            self.pages = pages
            self.calls = []

        def _run(self, argv):
            self.calls.append(argv)
            page = self.pages[len(self.calls) - 1]
            return subprocess.CompletedProcess(argv, 0, json.dumps(page).encode(), b"")

    fake = FakeGh([[{"id": i} for i in range(100)], [{"id": 100}]])

    class Reader(GhApiReader):
        def __init__(self, fake):
            self.fake = fake

        def _run(self, argv):
            return self.fake._run(argv)

    out = Reader(fake).items("repos/o/r/pulls/1/commits")
    assert [e["id"] for e in out] == [*range(100), 100]
    assert all("per_page=100" in argv[2] for argv in fake.calls)

    class Broken(GhApiReader):
        def _run(self, argv):
            return subprocess.CompletedProcess(argv, 1, b"", b"boom")

    with pytest.raises(SnapshotFetchError, match="boom"):
        Broken().get("repos/o/r")


# --- the committed parity anchors' fixtures ---


@pytest.mark.parametrize(
    "fixture_dir,pr,head,base",
    [
        pytest.param(PR640, 640, HEAD_640, BASE_640, id="pr640"),
        pytest.param(PR661, 661, HEAD_661, BASE_661, id="pr661"),
    ],
)
def test_the_committed_anchor_fixture_carries_the_documented_snapshot(
    fixture_dir: Path, pr: int, head: str, base: str
):
    """The fixture is the loader's own shape and the anchor the parity
    key grades: the event names the anchor head, the pull matches it,
    the trees and the diff exist, the history bundle's ref is the
    anchor, and the setup files came from today's default branch."""
    _require_fixture_binaries(fixture_dir)
    manifest = json.loads((fixture_dir / "snapshot.json").read_text())
    assert manifest["head_sha"] == head
    assert manifest["base_sha"] == base
    assert manifest["counts"]["commits"] > 0
    assert manifest["counts"]["check_runs"] > 0
    assert manifest["counts"]["workflow_runs"] > 0
    event = json.loads((fixture_dir / "event.json").read_text())
    assert event["pr_number"] == pr
    assert event["head_sha"] == head
    pull = json.loads((fixture_dir / "pull.json").read_text())
    assert pull["head"]["sha"] == head
    assert (fixture_dir / "pull.diff").read_text().startswith("diff --git ")
    head_tarball = fixture_dir / "source.tar.gz"
    base_tarball = fixture_dir / f"source-{base[:7]}.tar.gz"
    assert head_tarball.is_file() and head_tarball.stat().st_size > 1_000_000
    assert base_tarball.is_file() and base_tarball.stat().st_size > 1_000_000
    assert (fixture_dir / "REVIEW.md").is_file()
    assert (fixture_dir / "agents-md.txt").is_file()
    # A reconstructed body carries no provenance comment naming the
    # graded finding.
    if pr == 661:
        assert "661-m1" not in pull["body"]
        assert "43429340358" in pull["body"]
    bundle_heads = subprocess.run(
        ["git", "bundle", "list-heads", str(fixture_dir / "history.bundle")],
        capture_output=True,
        text=True,
        check=True,
        env=_git_env(),
    ).stdout
    assert f"{head} refs/heads/atlas-history" in bundle_heads


def test_the_640_fixture_serves_the_anchor_through_the_loader():
    """The fixture reads as GitHub would answer at the anchor: the check
    runs listed at the anchor SHA are the snapshot's, the remarks carry
    the prior rounds, the merge-base compare resolves to the base the
    diff is against, and the trees are the tarball bytes GitHub served,
    served verbatim at their SHAs."""
    _require_fixture_binaries(PR640)
    repo = "brandondees/code-quality-atlas"
    gh = FixtureGitHub(PR640)
    listing = gh.list_check_runs(repo, HEAD_640)
    assert any(
        run.get("name") == "gate" and run.get("conclusion") == "success"
        for run in listing.items
    )
    reviews = gh.list_reviews(repo, 640)
    assert reviews.items
    compare = gh.get_compare(repo, "main", HEAD_640)
    assert compare["merge_base_commit"]["sha"] == BASE_640
    assert (
        gh.get_tarball(repo, HEAD_640, 2**30) == (PR640 / "source.tar.gz").read_bytes()
    )
    assert (
        gh.get_tarball(repo, BASE_640, 2**30)
        == (PR640 / f"source-{BASE_640[:7]}.tar.gz").read_bytes()
    )


# --- the builder command, offline through a fake reader ---


class _FakeRouteReader(GhApiReader):
    """A `SnapshotReader` that answers every read from a route table, so
    the `snapshot-build` command's own wiring runs offline: the git side
    (ancestors, diff, trees, bundle) is real, the GitHub side is this."""

    def __init__(self, routes: dict[str, object]):
        self.routes = routes

    def _path(self, path: str) -> object:
        for prefix in sorted(self.routes, key=len, reverse=True):
            if path == prefix or path.startswith(prefix):
                return self.routes[prefix]
        raise SnapshotFetchError(f"no route for {path}")

    def get(self, path: str) -> object:
        return self._path(path)

    def items(self, path: str, key: str | None = None) -> list[object]:
        payload = self._path(path)
        if key is not None:
            payload = payload[key]
        return payload

    def raw(self, path: str, *, accept: str | None = None) -> bytes:
        return self._path(path)


def test_the_snapshot_build_command_writes_the_fixture_offline(tmp_path, monkeypatch):
    """The real `snapshot-build` handler over a seeded local repo and a
    routed fake reader: the fixture lands complete, the pull is
    anchor-headed, the diff and trees come from the local git, the
    bundle's ref is the anchor head, and the report names the counts --
    a silent hole in any of those reads would review as something the
    PR is not."""
    base, first, head = _seed_repo(tmp_path / "seed")
    spec_repo = "o/r"
    monkeypatch.setattr(
        cli,
        "GhApiReader",
        lambda: _FakeRouteReader(
            {
                f"repos/{spec_repo}/pulls/9": {
                    "number": 9,
                    "title": "t",
                    "body": "github body",
                    "user": {"login": "u"},
                    "head": {"sha": "f" * 40, "ref": "branch"},
                    "base": {"ref": "main"},
                    "changed_files": 99,
                    "draft": False,
                },
                f"repos/{spec_repo}/pulls/9/commits": [],
                f"repos/{spec_repo}/pulls/9/reviews": [],
                f"repos/{spec_repo}/pulls/9/comments": [],
                f"repos/{spec_repo}/issues/9/comments": [],
                f"repos/{spec_repo}": {"default_branch": "main"},
                f"repos/{spec_repo}/contents/REVIEW.md?ref=main": b"setup",
                f"repos/{spec_repo}/contents/AGENTS.md?ref=main": b"guide",
                f"repos/{spec_repo}/contents/CLAUDE.md?ref=main": b"claude guide",
                f"repos/{spec_repo}/commits/": {"check_runs": []},
                f"repos/{spec_repo}/actions/runs": {"workflow_runs": []},
                f"repos/{spec_repo}/tarball/{head}": b"head tarball bytes",
                f"repos/{spec_repo}/tarball/{base}": b"base tarball bytes",
            }
        ),
    )
    out = tmp_path / "fixture"
    out_err = io.StringIO()
    out_io = io.StringIO()
    code = cli.main(
        [
            "snapshot-build",
            "--repo",
            spec_repo,
            "--pr",
            "9",
            "--head-sha",
            head,
            "--base-sha",
            base,
            "--branch",
            "branch",
            "--cutoff",
            "2026-01-01T00:00:00Z",
            "--out",
            str(out),
            "--repo-root",
            str(tmp_path / "seed"),
        ],
        env={},
        out=out_io,
        err=out_err,
    )
    assert code == cli.EXIT_OK, out_err.getvalue()
    assert "snapshot written to" in out_io.getvalue()
    assert json.loads((out / "event.json").read_text())["head_sha"] == head
    assert json.loads((out / "pull.json").read_text())["head"]["sha"] == head
    assert "b.txt" in (out / "pull.diff").read_text()
    commits = json.loads((out / "pull-commits.json").read_text())
    assert [c["sha"] for c in commits] == [first, head]
    bundle_heads = subprocess.run(
        ["git", "bundle", "list-heads", str(out / "history.bundle")],
        capture_output=True,
        text=True,
        check=True,
        env=_git_env(),
    ).stdout
    assert f"{head} refs/heads/atlas-history" in bundle_heads
    assert (out / "source.tar.gz").read_bytes() == b"head tarball bytes"
    assert (out / f"source-{base[:7]}.tar.gz").read_bytes() == b"base tarball bytes"


def _snapshot_build_argv(
    spec_repo: str, head: str, base: str, out: Path, seed: Path
) -> list[str]:
    """The `snapshot-build` argv the guidance tests share: one command,
    one repo, one anchor."""
    return [
        "snapshot-build",
        "--repo",
        spec_repo,
        "--pr",
        "9",
        "--head-sha",
        head,
        "--base-sha",
        base,
        "--branch",
        "branch",
        "--cutoff",
        "2026-01-01T00:00:00Z",
        "--out",
        str(out),
        "--repo-root",
        str(seed),
    ]


class _MissingGuidanceReader(_FakeRouteReader):
    """The shipped reader's 404 shape: a guidance file's read fails with
    the HTTP status the shipped reader attaches, so the fixture's build
    sees the file being absent, not a broken read."""

    def raw(self, path: str, *, accept: str | None = None) -> bytes:
        # GitHub answers a missing file with its own 404 before the fake
        # router's prefix matching could serve anything else.
        if any(name in path for name in ("REVIEW.md", "AGENTS.md", "CLAUDE.md")):
            raise SnapshotFetchError(f"gh api {path}: Not Found (HTTP 404)", 404)
        return super().raw(path, accept=accept)


def _guidance_routes(spec_repo: str, base: str, head: str) -> dict[str, object]:
    return {
        f"repos/{spec_repo}/pulls/9": {
            "number": 9,
            "title": "t",
            "body": "github body",
            "user": {"login": "u"},
            "head": {"sha": "f" * 40, "ref": "branch"},
            "base": {"ref": "main"},
            "changed_files": 99,
            "draft": False,
        },
        f"repos/{spec_repo}/pulls/9/commits": [],
        f"repos/{spec_repo}/pulls/9/reviews": [],
        f"repos/{spec_repo}/pulls/9/comments": [],
        f"repos/{spec_repo}/issues/9/comments": [],
        f"repos/{spec_repo}": {"default_branch": "main"},
        f"repos/{spec_repo}/commits/": {"check_runs": []},
        f"repos/{spec_repo}/actions/runs": {"workflow_runs": []},
        f"repos/{spec_repo}/tarball/{head}": b"head tarball bytes",
        f"repos/{spec_repo}/tarball/{base}": b"base tarball bytes",
    }


def test_snapshot_build_tolerates_a_repo_without_the_guidance_files(
    tmp_path, monkeypatch
):
    """A repo with no REVIEW.md or AGENTS.md is a legitimate state for a
    snapshot (a third-party benchmark repo): a 404 for each file reads
    as absent, the fixture builds without them, and the manifest records
    which were absent -- while the replayed review reads its absence
    through the fixture's own 404 and takes the ordinary unconfigured
    repo: default settings, no review_setup_files. Fails on the reverted
    builder, which aborted the whole build on the 404s."""
    base, _first, head = _seed_repo(tmp_path / "seed")
    spec_repo = "o/r"
    monkeypatch.setattr(
        cli,
        "GhApiReader",
        lambda: _MissingGuidanceReader(_guidance_routes(spec_repo, base, head)),
    )
    out = tmp_path / "fixture"
    # A rebuild into a directory holding an earlier build's guidance
    # files removes them, so replay never serves a copy the manifest
    # calls absent (CodeRabbit on #1255).
    out.mkdir()
    for stale in ("REVIEW.md", "agents-md.txt", "CLAUDE.md"):
        (out / stale).write_bytes(b"stale guidance")
    out_io, out_err = io.StringIO(), io.StringIO()
    code = cli.main(
        _snapshot_build_argv(spec_repo, head, base, out, tmp_path / "seed"),
        env={},
        out=out_io,
        err=out_err,
    )
    assert code == cli.EXIT_OK, out_err.getvalue()
    assert not (out / "REVIEW.md").exists()
    assert not (out / "agents-md.txt").exists()
    assert not (out / "CLAUDE.md").exists()
    manifest = json.loads((out / "snapshot.json").read_text())
    assert manifest["absent"] == ["REVIEW.md", "AGENTS.md", "CLAUDE.md"]
    # The replayed review reads its absence through the fixture's own
    # 404 and takes the ordinary unconfigured repo: default settings, no
    # review_setup_files, no proposals, no guidelines block.
    replay = FixtureGitHub(out)
    proposals, notes = cli._run_proposals(replay, PrEvent(spec_repo, 9, head))
    assert (proposals, notes) == ((), ())
    spec, spec_notes = cli._setup_commands(replay, PrEvent(spec_repo, 9, head))
    assert spec is None and spec_notes == ()
    block, block_notes = guidelines_block(
        spec_repo, replay, scrub=lambda s: s, room=None
    )
    assert block is None and block_notes == ()


def test_snapshot_build_still_aborts_when_the_guidance_read_fails_otherwise(
    tmp_path, monkeypatch
):
    """Only a 404 reads as absent. A non-404 failure (auth, 5xx) still
    aborts the build with its named error, and so does a guidance read
    that fails without any status at all -- the guard that keeps the
    absent handling from swallowing a broken read."""
    base, _first, head = _seed_repo(tmp_path / "seed")
    spec_repo = "o/r"
    routes = _guidance_routes(spec_repo, base, head)
    routes[f"repos/{spec_repo}/contents/REVIEW.md?ref=main"] = b"setup"

    class _Denied(_FakeRouteReader):
        def raw(self, path: str, *, accept: str | None = None) -> bytes:
            if "AGENTS.md" in path:
                raise SnapshotFetchError(f"gh api {path}: Forbidden (HTTP 403)", 403)
            return super().raw(path, accept=accept)

    monkeypatch.setattr(cli, "GhApiReader", lambda: _Denied(routes))
    out = tmp_path / "fixture"
    out_io, out_err = io.StringIO(), io.StringIO()
    code = cli.main(
        _snapshot_build_argv(spec_repo, head, base, out, tmp_path / "seed"),
        env={},
        out=out_io,
        err=out_err,
    )
    assert code == cli.EXIT_BOUNDARY, out_err.getvalue()
    assert "the snapshot build failed" in out_err.getvalue()
    assert not (out / "REVIEW.md").exists()

    # A guidance read that fails with no status at all -- a fake or a
    # transport that cannot name an HTTP status -- stays the abort it
    # is, never read as the file being absent.
    class _Unnamed(_FakeRouteReader):
        def raw(self, path: str, *, accept: str | None = None) -> bytes:
            if "AGENTS.md" in path:
                raise SnapshotFetchError(f"gh api {path}: not served")
            return super().raw(path, accept=accept)

    monkeypatch.setattr(cli, "GhApiReader", lambda: _Unnamed(routes))
    out2 = tmp_path / "fixture-2"
    out_io, out_err = io.StringIO(), io.StringIO()
    code = cli.main(
        _snapshot_build_argv(spec_repo, head, base, out2, tmp_path / "seed"),
        env={},
        out=out_io,
        err=out_err,
    )
    assert code == cli.EXIT_BOUNDARY, out_err.getvalue()
    assert not (out2 / "REVIEW.md").exists()


def test_snapshot_build_refuses_cleanly_when_the_head_commit_cannot_be_fetched(
    tmp_path, monkeypatch
):
    """A head commit absent from the checkout whose `git fetch origin
    <sha>` fails (the seed repo has no origin, so git exits non-zero as
    it does for a fork commit the origin no longer serves) is a boundary
    refusal naming the commit, not an uncaught CalledProcessError. Fails
    if the fetch step is moved back outside the snapshot build's error
    conversion, or if `git_ensure_commit` lets the CalledProcessError
    escape (the traceback this test would then see instead of an exit
    code)."""
    base, _first, _head = _seed_repo(tmp_path / "seed")
    missing = "0" * 40
    monkeypatch.setattr(cli, "GhApiReader", lambda: _FakeRouteReader({}))
    out = tmp_path / "fixture"
    out_io, out_err = io.StringIO(), io.StringIO()
    code = cli.main(
        _snapshot_build_argv("o/r", missing, base, out, tmp_path / "seed"),
        env={},
        out=out_io,
        err=out_err,
    )
    assert code == cli.EXIT_BOUNDARY, out_err.getvalue()
    assert "the snapshot build failed" in out_err.getvalue()
    assert f"commit {missing} is not in the checkout" in out_err.getvalue()
    assert not out.exists()


def test_the_reader_parses_the_trailing_status_not_the_first_mention():
    """gh's stderr carries the code in its trailing ``(HTTP <code>)``; a
    failure whose text merely mentions another status earlier -- a docs
    link, a related issue -- keeps the trailing one. Fails on the
    first-match reading, which would take the mentioned 404 and read the
    file as absent."""
    import subprocess

    from atlas_reviewer.snapshot import _raise_fetch_error

    reader = GhApiReader()
    reader._run = lambda argv: subprocess.CompletedProcess(
        argv, 1, b"", b"gh api p: the status page mentions HTTP 404 (HTTP 502)"
    )
    with pytest.raises(SnapshotFetchError) as raised:
        reader.raw("repos/o/r/contents/REVIEW.md?ref=main")
    assert raised.value.status == 502

    with pytest.raises(SnapshotFetchError) as raised:
        _raise_fetch_error("p", b"gh api p: mentions HTTP 404 (HTTP 502)")
    assert raised.value.status == 502

    with pytest.raises(SnapshotFetchError) as raised:
        _raise_fetch_error("p", b"gh api p: Forbidden (HTTP 403)")
    assert raised.value.status == 403

    with pytest.raises(SnapshotFetchError) as raised:
        _raise_fetch_error("p", b"gh api p: no status named here")
    assert raised.value.status is None


def test_the_gh_reader_bounds_its_subprocess_and_names_a_timeout(monkeypatch):
    """The shipped reader's `gh api` call carries `GH_API_TIMEOUT_S`, and
    a call that runs past it is the named `SnapshotTimeoutError` with no
    status -- so no caller reads the hang as a 404. Fails on revert:
    without the `timeout=` the recorded bound is missing, and without
    the conversion the raw `TimeoutExpired` escapes."""
    seen: list[dict[str, object]] = []

    def hung(argv, **kwargs):
        seen.append(kwargs)
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout", 0))

    monkeypatch.setattr(snapshot.subprocess, "run", hung)
    with pytest.raises(SnapshotTimeoutError, match="gh api repos/o/r") as raised:
        GhApiReader().get("repos/o/r")
    assert raised.value.status is None
    assert [kwargs.get("timeout") for kwargs in seen] == [snapshot.GH_API_TIMEOUT_S]


class _TimingOut(_FakeRouteReader):
    """A reader whose reads of the paths containing `needle` hang."""

    def __init__(self, routes: dict[str, object], needle: str):
        super().__init__(routes)
        self.needle = needle

    def raw(self, path: str, *, accept: str | None = None) -> bytes:
        if self.needle in path:
            raise SnapshotTimeoutError(f"gh api {path}: no answer")
        return super().raw(path, accept=accept)


def test_a_timed_out_job_log_read_fails_the_build_instead_of_thinning_it():
    """A job log that fails to read is tolerated (an expired log is
    simply absent), but one that timed out is not: the hang says nothing
    about the log, so it is raised. Fails on revert, where the log loop
    swallowed the timeout like any other failed read and returned the
    fixture without that log."""
    head = "h" * 40
    spec = SnapshotSpec("o/r", 1, head, "b" * 40, "br", "c")
    jobs = {5: [{"id": 1, "head_sha": head, "conclusion": "failure"}]}
    with pytest.raises(SnapshotTimeoutError):
        _logs(spec, _TimingOut({}, "/logs"), jobs, head, 2, 1_000)
    # The tolerated case next to it: a plain failed read is an absent log.
    assert _logs(spec, _FakeRouteReader({}), jobs, head, 2, 1_000) == {}


def test_a_timed_out_setup_file_read_fails_the_build_instead_of_thinning_it():
    """A declared setup file the default branch cannot serve is left out
    of the fixture, but a read of one that timed out is raised. Fails on
    revert, where the setup-file loop swallowed the timeout and the
    fixture was built without the file."""
    head, base = "h" * 40, "b" * 40
    spec = SnapshotSpec("o/r", 9, head, base, "br", "c")
    routes = _guidance_routes("o/r", base, head)
    routes["repos/o/r/contents/REVIEW.md?ref=main"] = (
        b"review_setup_files: requirements-dev.txt\n"
    )
    routes["repos/o/r/contents/AGENTS.md?ref=main"] = b"guidance"
    routes["repos/o/r/contents/CLAUDE.md?ref=main"] = b"claude guidance"
    with pytest.raises(SnapshotTimeoutError):
        fetch_snapshot(spec, _TimingOut(routes, "requirements-dev.txt"))

    # The tolerated case next to it: the default branch has no such
    # file, and the fixture simply lacks it.
    class _Unserved(_FakeRouteReader):
        def raw(self, path: str, *, accept: str | None = None) -> bytes:
            if "requirements-dev.txt" in path:
                raise SnapshotFetchError(f"gh api {path}: Not Found (HTTP 404)", 404)
            return super().raw(path, accept=accept)

    assert fetch_snapshot(spec, _Unserved(routes)).setup_files == {}


def test_a_byte_order_mark_does_not_hide_the_declared_setup_files():
    """#1447: the builder reads the line the way the review's setup read
    does, or the replayed setup lacks files the live one had."""
    marked = "\ufeffreview_setup_files: requirements-dev.txt\n".encode()
    assert _declared_setup_files(marked) == ("requirements-dev.txt",)


def test_a_directory_named_like_a_guidance_file_is_refused():
    """The contents API answers a directory with a JSON array, the raw
    accept ignored: a `REVIEW.md` or `AGENTS.md` body that parses as a
    JSON list is refused with the name and the branch, and a markdown
    file that merely opens with a `[` (a badge link) is returned as is.
    Fails on revert, where the listing's bytes were returned as the
    file's and written into the fixture."""
    listing = json.dumps([{"name": "notes.md", "type": "file"}]).encode()
    badge = b"[![build](https://example.invalid/b.svg)](https://example.invalid)\n"
    path = "repos/o/r/contents/AGENTS.md?ref=main"
    reader = _FakeRouteReader({path: listing})
    with pytest.raises(
        SnapshotFetchError, match="AGENTS.md on main is a directory, not a file"
    ):
        _default_branch_file(reader, "o/r", "main", "AGENTS.md")
    reader = _FakeRouteReader({path: badge})
    assert _default_branch_file(reader, "o/r", "main", "AGENTS.md") == badge


# --- the stage-0 runs: the real driver over the committed anchors ---
# One lens for the scaled stage-0 runs: the ladder of runner stagings the
# pre-pass and each lens's own runner build is the runs' fixed inner cost,
# and the single-lens run stages it once -- the honest run below keeps the
# parity key's full owner set.
SCALED_LENS = "tracing-correctness-and-invariants"


def _eval_run(
    tmp_path: Path,
    fixture_dir: Path,
    run_file: Path,
    *,
    state: str = "state",
    monkeypatch: pytest.MonkeyPatch | None = None,
    events: Path | None = None,
    lenses: str = "owners",
) -> tuple[int, str]:
    """The stage-0 driver over one committed anchor, with the runner's
    mutant sweep disabled (`ATLAS_SWEEP_LENSES` is read from the process
    environment, and the anchors' sweep -- now that pytest is staged --
    runs the anchor's real test suites for minutes) and the eval's own
    interpreter staged for the fixture's declared setup."""
    if monkeypatch is not None:
        monkeypatch.setenv("ATLAS_SWEEP_LENSES", "")
    argv = [
        "--state-dir",
        str(tmp_path / state),
        "eval-run",
        "--fixture",
        str(fixture_dir),
        "--lenses",
        lenses,
        "--lens-script",
        str(SAMPLE_SCENARIOS / "approve.json"),
        "--staged-python",
        sys.executable,
        # Serial lenses: the sweep's and grounding's shared memos then
        # make each pass run once per review, and the offline e2e stays
        # deterministic (the pool's concurrency is a live-path shape).
        "--pool-size",
        "1",
        "--out",
        str(tmp_path / "draft.md"),
        "--run-file",
        str(run_file),
    ]
    if events is not None:
        argv += ["--events", str(events)]
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(argv, env={}, out=out, err=err)
    return code, err.getvalue()


@pytest.mark.xdist_group(name="eval_run_stages_live_interpreter")
def test_the_anchor_fixture_runs_offline_through_eval_run(tmp_path, monkeypatch):
    """The honest offline stage-0 (the parity brief's slice E criterion):
    the real `eval-run` over the committed anchor, the scripted reviewer
    standing in for the model, the in-memory runner standing in for the
    Sprite -- the review completes, coverage is complete, and the run
    file the eval-parity gate scores is written, with every step the run
    really takes: the fixture's declared setup, the staged copy's
    `pytest --co` collection probe against the anchor's own tree, the
    history fetch, and the grounding pre-pass executing the anchor tree's
    own declared CI commands, its full test suite and type check among
    them. That inner cost is paid where merges land -- CI runs this test
    on pushes to main and deselects it from pull-request runs, which
    exercise the same wiring scaled down instead (the test below) -- so
    this test must keep carrying the real commands, never the scaled
    plan."""
    _require_fixture_binaries(PR640)
    run_file = tmp_path / "pr640-run.json"
    events = tmp_path / "pr640-events.jsonl"
    code, err = _eval_run(
        tmp_path, PR640, run_file, monkeypatch=monkeypatch, events=events
    )
    assert code == cli.EXIT_OK, err
    _assert_the_stage0_ran_clean(events, run_file, HEAD_640)


def _scale_the_declared_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    """Scale the grounding pre-pass's declared commands down to one no-op
    stand-in for the scaled stage-0 runs: the plan is still parsed from
    the anchor's own committed CI workflows, and the one command still
    runs through the pre-pass's real machinery -- its own disposable copy
    (a restage, each command running PR code), the no-root guard, the
    framed exec, the parsed result -- but its text is a no-op, so the
    anchor tree's own full test suite, type check and the rest of what
    its workflows declare never execute here. The honest end-to-end run
    over the same anchor keeps the real commands and runs where that cost
    is accepted (test_the_anchor_fixture_runs_offline_through_eval_run);
    the pre-pass's own machinery has its own suites (test_grounding,
    test_bridge_runs); what the scaled runs exist for is the wiring around
    it."""
    from atlas_reviewer import bridge as bridge_module
    from atlas_reviewer.grounding import grounding_plan as parse_declared_commands

    def scaled(contents: Mapping[str, bytes]):
        plan = parse_declared_commands(contents)
        if not plan.commands:
            return plan
        return replace(plan, commands=(replace(plan.commands[0], command=":"),))

    monkeypatch.setattr(bridge_module, "grounding_plan", scaled)


@pytest.mark.parametrize("fixture_dir", [PR640, PR661])
@pytest.mark.xdist_group(name="eval_run_stages_live_interpreter")
def test_the_anchor_fixtures_run_offline_through_a_scaled_eval_run(
    tmp_path, fixture_dir, monkeypatch
):
    """The stage-0 over both committed anchors with the grounding
    pre-pass's declared commands scaled to one no-op stand-in and one
    lens standing in for the parity key's owner set: the same
    user-visible contract the honest run pins -- the review completes,
    the fixture's declared setup ran for real, the staged runner carries
    the eval's own interpreter, and the run file the eval-parity gate
    scores reports complete coverage from every planned lens -- exercised
    on every pull request without re-running the anchor tree's own suite,
    type check and the rest of its declared tooling inside each run, and
    without the owner set's ladder of runner stagings per lens."""
    _require_fixture_binaries(fixture_dir)
    _scale_the_declared_commands(monkeypatch)
    run_file = tmp_path / f"{fixture_dir.name}-run.json"
    events = tmp_path / f"{fixture_dir.name}-events.jsonl"
    code, err = _eval_run(
        tmp_path,
        fixture_dir,
        run_file,
        monkeypatch=monkeypatch,
        events=events,
        lenses=SCALED_LENS,
    )
    assert code == cli.EXIT_OK, err
    _assert_the_stage0_ran_clean(
        events, run_file, HEAD_640 if fixture_dir.name == "pr640" else HEAD_661
    )


def _assert_the_stage0_ran_clean(events: Path, run_file: Path, head_sha: str) -> None:
    """The stage-0 contract, read where eval-run's users read it: the
    fixture's declared setup ran and exited clean, the staged runner
    carries the eval's own interpreter, and the run file reports complete
    coverage from every planned lens, nothing found, at the anchor's
    head."""
    # The required pin (the validation run's blocker 1): the fixture's
    # declared setup ran for real -- the pip install that stages pytest
    # -- and the staged runner carries that interpreter. A fixture whose
    # setup would leave no pytest fails here: no setup command runs, or
    # the staged event names no interpreter.
    recorded = [json.loads(line) for line in events.read_text().splitlines()]
    setup_runs = [
        d
        for d in recorded
        if d.get("phase") == "setup" and d.get("step") == "setup command 1"
    ]
    assert setup_runs, "the fixture's declared setup never ran"
    # Report the failing setup's own error text: pytest cuts a long
    # repr short, so the whole event list hid why setup failed in CI.
    assert all(d["exit_status"] == 0 for d in setup_runs), "\n".join(
        str(d.get("error")) for d in setup_runs if d["exit_status"] != 0
    )
    staged = [
        d
        for d in recorded
        if d.get("phase") == "bridge staging" and d.get("step") == "staged"
    ]
    assert staged, "no runner staged"
    assert all(
        d["pytest"] == sys.executable
        for d in staged
        if isinstance(d.get("pytest"), str)
    ), [d.get("pytest") for d in staged]
    payload = json.loads(run_file.read_text())
    assert payload["coverage_complete"] is True
    assert payload["lenses_not_run"] == [] and payload["lenses_failed"] == []
    assert payload["findings"] == []
    assert payload["head_sha"] == head_sha


def test_select_before_normalizes_a_non_utc_explicit_cutoff():
    """An explicit cutoff written with a non-UTC offset names the instant
    it says, not the string it is: a remark posted after that instant --
    in UTC, the shape GitHub's timestamps compare in -- is excluded even
    though its zero-padded `...Z` text sorts before the offset-form
    cutoff string (revert-check: the string comparison keeps it, and the
    fixture would carry future conversation)."""
    entries = [
        {"id": 1, "created_at": "2026-11-13T19:32:00Z"},
        {"id": 2, "created_at": "2026-11-13T20:00:00Z"},
        {"id": 3, "created_at": "2026-11-13T21:34:00Z"},
    ]
    kept = select_before(entries, "2026-11-13T21:33:07+02:00", "created_at")
    assert [e["id"] for e in kept] == [1]


def test_a_reconstructed_body_rides_without_its_provenance_comment():
    """A `--body-file` override is a body reconstructed offline, and its
    leading HTML comment is the reconstruction's provenance note for the
    fixture's human reader -- it names the graded finding, so it must
    never ride into the body the replayed reviewer reads. The body text
    after the comment, its stale-CI citations included, is kept whole;
    a body that does not open with an HTML comment is kept whole."""
    body = (
        "<!--\nReconstructed ... names 661-m1 ... -->\n## Summary\n\n"
        "`gate` on `61273b4f` (run 43429340358)\n"
    )
    cleaned = _reconstructed_body(body)
    assert cleaned.startswith("## Summary")
    assert "661-m1" not in cleaned
    assert "43429340358" in cleaned
    assert _reconstructed_body("## plain body\n") == "## plain body\n"
    assert _reconstructed_body("<!-- never closed") == "<!-- never closed"


def test_the_committed_fixtures_load_through_the_merged_history_loader():
    """The loader this tree carries (#860's `fixture_history`) needs BOTH
    `history.bundle` and `history-base.txt`; the committed anchors carry
    both, and the base it reads back is the merge base the fixture's
    manifest records -- the same figure the parity-key tests name. This
    is the test the review asked for and the old shape could not pass:
    without the base file the loader answers None, the eval stages no
    history, and the run still reads green."""
    _require_fixture_binaries(PR640, PR661)
    for fixture_dir, base in ((PR640, BASE_640), (PR661, BASE_661)):
        loaded = fixture_history(fixture_dir)
        assert loaded is not None, fixture_dir
        assert loaded.base_sha == base
        assert loaded.bundle == (fixture_dir / "history.bundle").read_bytes()
        assert len(loaded.bundle) > 1_000_000


@pytest.mark.parametrize("missing", ["history.bundle", "history-base.txt"])
def test_a_fixture_missing_either_history_file_is_the_no_history_gap(tmp_path, missing):
    """The loader's gate, pinned against the builder's output: either
    file missing is the named no-history gap, not a partial load."""
    (tmp_path / "history.bundle").write_bytes(b"bundle bytes")
    (tmp_path / "history-base.txt").write_text("a" * 40 + "\n")
    (tmp_path / missing).unlink()
    assert fixture_history(tmp_path) is None


@pytest.mark.xdist_group(name="eval_run_stages_live_interpreter")
def test_the_eval_path_stages_the_fixtures_history(tmp_path, monkeypatch):
    """The real `eval-run` over a committed anchor hands the fixture's
    own history to the bridge's staging: the bundle uploader receives the
    exact committed bytes and the fetch is built with the manifest's
    merge base, so the history tools read the anchor's real commits
    (revert-check: the same run over a fixture whose `history-base.txt`
    is missing records no upload at all -- the named no-history gap).
    Both halves run with the grounding pre-pass's declared commands
    scaled to one no-op stand-in and one lens standing in for the owner
    set -- this test exists for the history wiring, not the anchor's own
    suite, so neither half is a full eval-run's inner cost, and the
    revert half's second driver pass rides the same scaling."""
    from atlas_reviewer import bridge, bridge_staging, fleet

    _require_fixture_binaries(PR640)
    _scale_the_declared_commands(monkeypatch)

    recorded: dict[str, object] = {}
    real_upload = bridge_staging.upload_history_bundle
    real_script = bridge_staging.history_fetch_script

    def upload(session, bundle, root):
        recorded["bundle"] = bytes(bundle)
        return real_upload(session, bundle, root)

    def fetch_script(root, git, head):
        recorded["head"] = head
        return real_script(root, git, head)

    real_stage = bridge.stage

    def stage(*args, **kwargs):
        staged = real_stage(*args, **kwargs)
        if staged.history_head:
            recorded["base"] = staged.history_base
        return staged

    monkeypatch.setattr(bridge, "stage", stage)
    monkeypatch.setattr(fleet, "stage", stage)

    monkeypatch.setattr(bridge_staging, "upload_history_bundle", upload)
    monkeypatch.setattr(bridge_staging, "history_fetch_script", fetch_script)
    code, err = _eval_run(
        tmp_path,
        PR640,
        tmp_path / "run.json",
        monkeypatch=monkeypatch,
        lenses=SCALED_LENS,
    )
    assert code == cli.EXIT_OK, err
    assert recorded["bundle"] == (PR640 / "history.bundle").read_bytes()
    assert recorded["base"] == BASE_640
    assert recorded["head"] == HEAD_640

    # The revert half: a fixture without the base file stages nothing.
    stripped = tmp_path / "no-base"
    shutil.copytree(
        PR640,
        stripped,
        ignore=shutil.ignore_patterns("history-base.txt"),
    )
    recorded.clear()
    code, err = _eval_run(
        tmp_path,
        stripped,
        tmp_path / "run2.json",
        state="state-2",
        monkeypatch=monkeypatch,
        lenses=SCALED_LENS,
    )
    assert code == cli.EXIT_OK, err
    assert recorded == {}
