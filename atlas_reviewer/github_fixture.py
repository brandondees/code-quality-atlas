# SPDX-License-Identifier: MIT
"""Offline `GitHubReader` backed by a fixture directory (for `--dry-run`).

Layout: `pull.json`, `pull.diff`, `pull-commits.json`,
`issue-comments.json` (the PR's own; a linked issue's are
`issue-comments-<n>.json`), `review-comments.json` and `reviews.json` (arrays,
as GitHub serves them), `check-runs.json` (the runs at every commit;
`list_check_runs` serves those at one SHA), `workflow-runs.json` (every run
listed under the head branch's name; `list_workflow_runs_at` serves those at one SHA),
`jobs-<run_id>.json`, `job-log-<job_id>.txt` (a log GitHub has expired
and cannot restore is named in `known-absent-logs.json`, an array of job
ids: its absence then raises `KnownAbsentError`, an accepted gap; an
absent log not named there is still a 404), `artifacts-<run_id>.json`,
`artifact-<id>/` (a directory zipped on read, as GitHub serves artifacts),
`issue-<n>.json`, `compare.json`, `repository.json` (the repository object;
its `default_branch` is what the default-branch reads resolve), any
default-branch file under its own path name (`get_file` serves it from the
fixture root: `agents-md.txt` is the default-branch `AGENTS.md` the
guidelines block reads, a fixture-root `REVIEW.md` is the default branch's
copy, distinct from the source trees; absent means the repo carries none),
and a `source/` tree served as the
tarball at any SHA (the head tree); a `source-<first 7 hex of the SHA>/`
directory, when the fixture ships one, is served at that SHA instead, so
a fixture can give the merge base the tree the diff is against. The
recorded-snapshot fixtures ship the trees as the tarball bytes GitHub
itself served instead — `source.tar.gz` (the head tree's, served at any
SHA a `source-<first 7 hex>.tar.gz` does not name) and
`source-<first 7 hex>.tar.gz` — and those bytes are served verbatim.
Each list file is one page (`truncated` is never set). A file that is
absent behaves like a GitHub 404; a download over its byte cap raises
`ResponseTooLargeError`, as the live client does.
"""

from __future__ import annotations

import gzip
import io
import json
import tarfile
import zipfile
from pathlib import Path

from atlas_reviewer.ports import (
    BoundaryError,
    Json,
    KnownAbsentError,
    Listing,
    NotFoundError,
    ResponseTooLargeError,
)


class FixtureGitHub:
    def __init__(self, root: Path) -> None:
        self._root = root
        self.calls: list[tuple[str, ...]] = []

    def _file(self, name: str) -> Path:
        path = self._root / name
        if not path.is_file():
            raise NotFoundError(f"fixture {name} not found")
        return path

    def _json(self, name: str) -> Json:
        try:
            data = json.loads(self._file(name).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BoundaryError(f"fixture {name} is not JSON") from exc
        if not isinstance(data, dict):
            raise BoundaryError(f"fixture {name} is not an object")
        return data

    def _list(self, name: str, key: str) -> Listing:
        entries = self._json(name).get(key)
        if not isinstance(entries, list):
            raise BoundaryError(f"fixture {name} has no {key!r} array")
        return Listing(tuple(entries), truncated=False, pages_read=1)

    @staticmethod
    def _capped(data: bytes, max_bytes: int, what: str) -> bytes:
        if len(data) > max_bytes:
            raise ResponseTooLargeError(f"fixture {what} exceeded {max_bytes} bytes")
        return data

    def get_pull(self, repo: str, number: int) -> Json:
        self.calls.append(("get_pull", repo, str(number)))
        return self._json("pull.json")

    def get_pull_diff(self, repo: str, number: int) -> str:
        self.calls.append(("get_pull_diff", repo, str(number)))
        return self._file("pull.diff").read_text(encoding="utf-8")

    def _array(self, name: str) -> Listing:
        try:
            data = json.loads(self._file(name).read_text("utf-8"))
        except json.JSONDecodeError as exc:
            raise BoundaryError(f"fixture {name} is not JSON") from exc
        if not isinstance(data, list):
            raise BoundaryError(f"fixture {name} is not an array")
        return Listing(tuple(data), truncated=False, pages_read=1)

    def _runs_at(self, name: str, key: str, sha: str) -> Listing:
        """The runs in the file's `key` array whose `head_sha` is `sha`."""
        runs = self._list(name, key).items
        at = tuple(r for r in runs if isinstance(r, dict) and r.get("head_sha") == sha)
        return Listing(at, truncated=False, pages_read=1)

    def list_check_runs(self, repo: str, sha: str) -> Listing:
        """The check runs at `sha`, as GitHub lists them for one commit."""
        self.calls.append(("list_check_runs", repo, sha))
        return self._runs_at("check-runs.json", "check_runs", sha)

    def list_pull_commits(self, repo: str, number: int) -> Listing:
        self.calls.append(("list_pull_commits", repo, str(number)))
        return self._array("pull-commits.json")

    def list_issue_comments(self, repo: str, number: int) -> Listing:
        self.calls.append(("list_issue_comments", repo, str(number)))
        # The PR's own conversation comments are `issue-comments.json`; an
        # issue it links serves `issue-comments-<n>.json`, or none.
        own = f"issue-comments-{number}.json"
        if (self._root / own).is_file():
            return self._array(own)
        if self._json("pull.json").get("number") != number:
            return Listing((), truncated=False, pages_read=1)
        return self._array("issue-comments.json")

    def list_review_comments(self, repo: str, number: int) -> Listing:
        self.calls.append(("list_review_comments", repo, str(number)))
        return self._array("review-comments.json")

    def list_reviews(self, repo: str, number: int) -> Listing:
        self.calls.append(("list_reviews", repo, str(number)))
        return self._array("reviews.json")

    def get_compare(self, repo: str, base: str, head: str) -> Json:
        self.calls.append(("get_compare", repo, f"{base}...{head}"))
        # A `compare-<first 7 of base>-<first 7 of head>.json` file, when
        # the fixture ships one, is served for that exact pair -- the
        # delta review's range comparison (#702) is a second comparison
        # the merge-base one cannot double for.
        override = self._root / f"compare-{base[:7]}-{head[:7]}.json"
        if override.is_file():
            return self._json(override.name)
        return self._json("compare.json")

    def list_workflow_runs(self, repo: str, branch: str) -> Listing:
        self.calls.append(("list_workflow_runs", repo, branch))
        return self._list("workflow-runs.json", "workflow_runs")

    def list_workflow_runs_at(self, repo: str, sha: str) -> Listing:
        self.calls.append(("list_workflow_runs_at", repo, sha))
        return self._runs_at("workflow-runs.json", "workflow_runs", sha)

    def list_run_jobs(self, repo: str, run_id: int) -> Listing:
        self.calls.append(("list_run_jobs", repo, str(run_id)))
        return self._list(f"jobs-{run_id}.json", "jobs")

    def list_run_artifacts(self, repo: str, run_id: int) -> Listing:
        self.calls.append(("list_run_artifacts", repo, str(run_id)))
        return self._list(f"artifacts-{run_id}.json", "artifacts")

    def get_job_logs(self, repo: str, job_id: int, max_bytes: int) -> bytes:
        self.calls.append(("get_job_logs", repo, str(job_id)))
        name = f"job-log-{job_id}.txt"
        if not (self._root / name).is_file() and job_id in self._known_absent_logs():
            raise KnownAbsentError(f"fixture {name} is a known-expired log")
        data = self._file(name).read_bytes()
        return self._capped(data, max_bytes, f"job log {job_id}")

    def _known_absent_logs(self) -> frozenset[int]:
        """The job ids `known-absent-logs.json` names; none when the
        fixture ships no such file. A file that is not an array of
        integers is a `BoundaryError`, so a malformed manifest hides no
        gap."""
        path = self._root / "known-absent-logs.json"
        if not path.is_file():
            return frozenset()
        try:
            ids = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BoundaryError("fixture known-absent-logs.json is not JSON") from exc
        if not isinstance(ids, list) or not all(
            type(i) is int
            for i in ids  # bool is an int subclass
        ):
            raise BoundaryError(
                "fixture known-absent-logs.json is not an array of job ids"
            )
        return frozenset(ids)

    def download_artifact(self, repo: str, artifact_id: int, max_bytes: int) -> bytes:
        self.calls.append(("download_artifact", repo, str(artifact_id)))
        folder = self._root / f"artifact-{artifact_id}"
        if not folder.is_dir():
            raise NotFoundError(f"fixture artifact-{artifact_id}/ not found")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(p for p in folder.rglob("*") if p.is_file()):
                zf.write(path, path.relative_to(folder).as_posix())
        return self._capped(buf.getvalue(), max_bytes, f"artifact {artifact_id}")

    def get_tarball(self, repo: str, sha: str, max_bytes: int) -> bytes:
        self.calls.append(("get_tarball", repo, sha))
        # A fixture that ships the recorded tarballs as files serves the
        # exact bytes the live review would fetch: `source.tar.gz` is the
        # head tree's, and a `source-<first 7 hex of the SHA>.tar.gz`
        # names one other revision's (the merge base the diff is
        # against). The directory forms below are the older shape, built
        # into a tarball on read. The bytes are held to `max_bytes` -- the
        # caller's configured archive cap -- the same read bound the live
        # client enforces, so a fixture past it is refused exactly where
        # the live review would refuse the fetch.
        override = self._root / f"source-{sha[:7]}.tar.gz"
        if override.is_file():
            return self._capped(
                override.read_bytes(), max_bytes, f"source tarball {sha[:7]}"
            )
        prebuilt = self._root / "source.tar.gz"
        if prebuilt.is_file():
            return self._capped(prebuilt.read_bytes(), max_bytes, "source tarball")
        source = self._tree(sha)
        if source is None:
            raise NotFoundError("fixture source/ not found")
        # gzip's header carries a write time; pin it to 0 so two reads of
        # the same tree return the same bytes (two reads straddling a second
        # otherwise differed, which made byte-equality tests flaky).
        buf = io.BytesIO()
        with (
            gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz,
            tarfile.open(fileobj=gz, mode="w") as tf,
        ):
            tf.add(source, arcname=f"{repo.replace('/', '-')}-{sha[:7]}")
        return self._capped(buf.getvalue(), max_bytes, "source tarball")

    def _tree(self, sha: str) -> Path | None:
        """The tree served at `sha`: a `source-<first 7 hex>/` directory
        when the fixture ships one (the tree a PR's diff is against, for
        the merge base the compare reply names), else `source/` (the head
        tree, served at every other SHA)."""
        override = self._root / f"source-{sha[:7]}"
        if override.is_dir():
            return override
        source = self._root / "source"
        return source if source.is_dir() else None

    def get_issue(self, repo: str, number: int) -> Json:
        self.calls.append(("get_issue", repo, str(number)))
        return self._json(f"issue-{number}.json")

    def get_repository(self, repo: str) -> Json:
        """The repository object, as GitHub serves it; the fixture ships
        `repository.json`, the one field the default-branch reads need
        being `default_branch` (S4/S3/S7's shape)."""
        self.calls.append(("get_repository", repo))
        return self._json("repository.json")

    def get_file(self, repo: str, ref: str, path: str, max_bytes: int) -> bytes:
        """One file's bytes at `ref`, a default-branch file read. The
        fixture serves a path by name from the fixture root -- AGENTS.md
        from `agents-md.txt` (the guidelines block's file), REVIEW.md from
        a fixture-root `REVIEW.md` (the default branch's copy, distinct
        from the source trees) -- and any other absent path is a 404, as
        GitHub would answer."""
        self.calls.append(("get_file", repo, ref, path))
        name = "agents-md.txt" if path == "AGENTS.md" else path
        return self._capped(self._file(name).read_bytes(), max_bytes, name)
