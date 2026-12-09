# SPDX-License-Identifier: MIT
"""CI-checked liveness for the parity key's anchors (D71's re-anchor update).

Every key record that carries `liveness` specs is checked against its own
`reviewed_commit` -- the anchor the protocol review actually scored -- so a
span that drifts from the anchor tree, or a defect a later commit fixed,
fails here instead of grading a finding a reviewer cannot honestly raise.
A `mutant` splice must survive the anchor's own full test suite: the
anchor's environmental failures (a ruff-version pin, the session-log
currency date) belong to the baseline, and only a failing test the mutant
introduces kills it. A `quote` text must be present in the file at the
anchor; an `absent` text must not be. A body record's fixture is checked
in beside the key and read from this checkout, because a pull-request body
is review metadata, not anchor content.

The round-5 anchor is not on any branch, so a commit the local object
store lacks is fetched from `origin` by SHA. Each anchor suite run costs
minutes, which is why these checks run in their own CI step
(`pytest atlas_reviewer/liveness`) rather than inside the coverage steps.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from atlas_reviewer.liveness.sharding import (
    SHARD_ENV_VAR,
    all_pairs,
    label,
    select_from_env,
)
from atlas_reviewer.parity_key import BODY, KeyFinding

_REPO = Path(__file__).resolve().parents[2]
_FAILURE = re.compile(r"^(?:FAILED|ERROR) (.+)$", re.MULTILINE)
_SUITE_TIMEOUT_S = 1200
_BASELINES: dict[str, frozenset[str]] = {}
_WORKTREES: dict[str, Path] = {}


def _git(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=_REPO if cwd is None else cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def _ensure_commit(commit: str) -> None:
    """The anchor commit's objects are in the local object store: CI's
    checkout is shallow (`fetch-depth: 2`), so a commit the store lacks
    is fetched from origin by SHA before anything reads against it. The
    mutant specs did this inside `_worktree`; the quote and absent specs
    read the commit directly through `_anchored_text`, and a quote that
    ran before the first mutant spec had fetched its anchor died on the
    shallow checkout's missing object (round-4 CI on #846, the two
    661-m2 quote specs) -- so every reader goes through here."""
    missing = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
        cwd=_REPO,
        capture_output=True,
        check=False,
    )
    if missing.returncode != 0:
        _git("fetch", "origin", commit)


def _isolate_pytest_config(worktree: Path) -> None:
    """Stop pytest's inifile discovery at the worktree's own root.

    The worktrees live under this repo's `.git/`, so the worktree tree is
    nested inside the live checkout -- and pytest, finding no ini of its
    own in a worktree of an older commit, keeps searching upward and adopts
    the *live* repo's `pyproject.toml` as its configfile (and its rootdir)
    the moment that file gains a `[tool.pytest.ini_options]` section. Every
    config setting the live repo carries then applies to the anchor suite's
    run of the anchor tree -- the sharding PR's repo-wide
    `error::pytest.PytestUnhandledThreadExceptionWarning` filter reached the
    anchor commits' own racy leak that way and turned a warning-only noise
    into mutant-run-only failures, staling the mutant spans (round-2 review
    on the sharding PR) -- and any future repo-level pytest option would
    leak the same way. An empty `pytest.ini` in the worktree root ends the
    upward search: rootdir and configfile become the worktree itself, which
    is exactly the no-config-at-all behavior the anchor runs had before the
    live repo carried any pytest section, and an anchor commit that tracks
    its own `pytest.ini` keeps governing its own run. The file is
    untracked, so the mutant spec's `git checkout` of its target file and
    the teardown's forced worktree removal are untouched by it. Named
    assumption: `pytest.ini` outranks a same-directory `tox.ini` or
    `setup.cfg`, so the sentinel also shadows those — no commit in this
    repo's history carries any pytest ini (verified at authoring time), and
    an anchor that grows one through `pytest.ini` keeps its own config
    through the exists() guard above."""
    ini = worktree / "pytest.ini"
    if not ini.exists():
        ini.write_text("", encoding="utf-8")


def _worktree(commit: str) -> Path:
    if commit in _WORKTREES:
        return _WORKTREES[commit]
    _ensure_commit(commit)
    target = _REPO / ".git" / "liveness-worktrees" / commit[:12]
    target.parent.mkdir(parents=True, exist_ok=True)
    _git("worktree", "add", "--quiet", str(target), commit, "--detach")
    _isolate_pytest_config(target)
    _WORKTREES[commit] = target
    return target


_SUMMARY_RAN = re.compile(r"\b\d+ (?:passed|failed)\b.*\bin \d")


def _suite(worktree: Path) -> frozenset[str]:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=worktree,
        capture_output=True,
        text=True,
        check=False,
        timeout=_SUITE_TIMEOUT_S,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    output = done.stdout + done.stderr
    if not _SUMMARY_RAN.search(output):
        # A suite that never reached a summary -- a crash, a collection
        # error, an empty run -- reports no failures and would make the
        # mutant comparison vacuous: the mutant would "introduce" nothing
        # because nothing ran. The baseline-failure subtraction handles a
        # suite whose environment fails some tests; it must not also
        # forgive a suite that did not run at all.
        raise AssertionError(
            f"the anchor suite in {worktree} produced no pytest summary "
            f"(exit {done.returncode}); a run that never reported "
            "passed/failed counts makes the mutant check vacuous: "
            f"{output[-400:]}"
        )
    return frozenset(_FAILURE.findall(output))


def _baseline(commit: str) -> frozenset[str]:
    if commit not in _BASELINES:
        _BASELINES[commit] = _suite(_worktree(commit))
    return _BASELINES[commit]


def _anchored_text(commit: str, path: str) -> str:
    _ensure_commit(commit)
    return _git("show", f"{commit}:{path}")


def _live_file(finding: KeyFinding, spec_file: str) -> Path:
    if finding.spans[0].path == BODY:
        return _REPO / spec_file
    return _worktree(finding.reviewed_commit) / spec_file


# The CI matrix fans the anchor suites out over shards (the single gate
# job's dominant cost): LIVENESS_SHARD=i/n selects one shard, unset runs
# everything, and a malformed or out-of-range value raises here so the job
# fails loudly instead of silently running nothing. Selection behavior is
# specified by test_liveness_sharding.py; this module only wires the
# environment through it at collection time.
_ALL_PAIRS = all_pairs()
_SHARD_SPEC = os.environ.get(SHARD_ENV_VAR)
_SELECTED = select_from_env(_ALL_PAIRS)
if _SHARD_SPEC is not None:
    assert _SELECTED is not None
    if not _SELECTED:
        pytest.skip(
            f"no liveness spec is assigned to shard {_SHARD_SPEC}",
            allow_module_level=True,
        )


@pytest.mark.parametrize(
    "pair", _ALL_PAIRS if _SELECTED is None else _SELECTED, ids=label
)
def test_the_key_finding_is_still_live_at_its_anchor(
    pair: tuple[KeyFinding, int],
) -> None:
    finding, index = pair
    spec = finding.liveness[index]
    if spec.kind == "mutant":
        worktree = _worktree(finding.reviewed_commit)
        target = worktree / spec.file
        current = target.read_text(encoding="utf-8")
        assert current.count(spec.old) == 1, (
            f"{finding.id}: the mutant's old text is not unique at "
            f"{finding.reviewed_commit} in {spec.file}"
        )
        try:
            target.write_text(current.replace(spec.old, spec.new), encoding="utf-8")
            failures = _suite(worktree)
        finally:
            _git("checkout", "--", spec.file, cwd=worktree)
        introduced = failures - _baseline(finding.reviewed_commit)
        assert not introduced, (
            f"{finding.id}: the liveness mutant was killed at "
            f"{finding.reviewed_commit}; these tests fail only under the "
            f"mutant, so the defect is pinned and the span is stale: "
            f"{sorted(introduced)}"
        )
        return
    content = (
        _anchored_text(finding.reviewed_commit, spec.file)
        if finding.spans[0].path != BODY
        else _live_file(finding, spec.file).read_text(encoding="utf-8")
    )
    if spec.kind == "quote":
        assert spec.text in content, (
            f"{finding.id}: the defect text is not in {spec.file} at "
            f"{finding.reviewed_commit}; the span no longer names the defect"
        )
        return
    assert spec.text not in content, (
        f"{finding.id}: {spec.text!r} is already in {spec.file} at "
        f"{finding.reviewed_commit}; the defect the absent check guards is fixed"
    )


def teardown_module() -> None:
    for target in _WORKTREES.values():
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(target)],
            cwd=_REPO,
            capture_output=True,
            check=False,
        )
    subprocess.run(
        ["git", "worktree", "prune"], cwd=_REPO, capture_output=True, check=False
    )
    _WORKTREES.clear()
    _BASELINES.clear()
