# SPDX-License-Identifier: MIT
"""Shared fixtures for the reviewer service suite, plus the suite's shard
split.

The `reviewer-tests` CI job runs this suite as a matrix of parallel shards
(`--shard=I/N`, one matrix entry per shard). The split is a stable hash of
each node id: deterministic, complete (every collected test lands in
exactly one shard, whatever a shard's invocation is), and needing no
durations file to stay current -- `tests/test_ci_reviewer_shard_guard.py`
proves the partition over the suite's real collected ids."""

from __future__ import annotations

import hashlib

import pytest

from atlas_reviewer.call_facts import reset_events


def shard_of(node_id: str, shards: int) -> int:
    """The 0-based shard `node_id` belongs to when the suite splits over
    `shards` shards.

    Stable by construction: the digest is of the node id's bytes alone, so
    the assignment does not depend on collection order, platform, or Python
    version -- the same id lands in the same shard in every process that
    asks, which is what makes the CI matrix's shards a true partition
    rather than coincidental parallel runs."""
    digest = hashlib.sha256(node_id.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % shards


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("atlas-reviewer")
    group.addoption(
        "--shard",
        default=None,
        metavar="I/N",
        help=(
            "run only shard I (0-based) of N of this suite's collected "
            "tests, e.g. --shard=2/6; every test belongs to exactly one "
            "shard, so the shards together cover the suite exactly once"
        ),
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    spec = config.getoption("shard")
    if spec is None:
        return
    index_text, separator, total_text = str(spec).rpartition("/")
    if not separator or not index_text.isdigit() or not total_text.isdigit():
        raise pytest.UsageError(f"--shard expects I/N with 0 <= I < N (got {spec!r})")
    index, shards = int(index_text), int(total_text)
    if shards < 1 or index >= shards:
        raise pytest.UsageError(f"--shard expects 0 <= I < N (got {spec!r})")
    kept: list[pytest.Item] = []
    dropped: list[pytest.Item] = []
    for item in items:
        if shard_of(item.nodeid, shards) == index:
            kept.append(item)
        else:
            dropped.append(item)
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    items[:] = kept


@pytest.fixture(autouse=True)
def _clean_call_markers():
    """The request-side markers are per-context state a follow-up turn is
    meant to consume; a test whose turn never runs would otherwise stain
    the next test's spans (review Minor 5). Every test starts clean."""
    reset_events()
    yield
    reset_events()


@pytest.fixture(autouse=True)
def _runner_retry_sleeps_do_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every runner retry loop sleeps through `atlas_reviewer.runner._sleep`.
    A test that leaves it real waits out the jittered schedule (45 s of
    waits on the verdict-loss poll) against its own wall-clock deadline and
    flakes when CI is loaded (issue #1038); this default makes the wait a
    no-op. A test that records the waits, or advances a fake clock, patches
    `_sleep` itself: the later patch wins."""
    monkeypatch.setattr("atlas_reviewer.runner._sleep", lambda seconds: None)
