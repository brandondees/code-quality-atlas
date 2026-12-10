# SPDX-License-Identifier: MIT
"""The repo-config read holds the run's configured source-archive limits
(`source_limits`), the same object the upload, the runner, the quote
checker and the staging read: a merge-base tarball the run accepted is
not re-refused at a private default, which would silently vanish the
reviewed repo's REVIEW.md settings for exactly the big repositories the
raised caps exist for. The pin is the plumbing: a lowered limits object
must refuse a merge-base tarball the default caps admit -- the same
plumbing, run in the raised direction, is what admits a
ragflow-scale merge base past the old default."""

from __future__ import annotations

from atlas_reviewer.repo_config import (
    read_repo_config,
    review_md_ceiling,
    review_md_lens_preferences,
    review_md_path_ranks,
)
from atlas_reviewer.source_archive import UnpackLimits

from .helpers import source_tarball

REVIEW_MD = (
    "review_ceiling_usd: 25\n"
    "review_lens_include: reviewing-concurrency-and-async\n"
    "review_path_include: src/**\n"
)

LOWERED = UnpackLimits(max_archive_bytes=10)


def test_a_tarball_the_configured_cap_refuses_reads_as_no_config():
    config = read_repo_config(
        source_tarball({"REVIEW.md": REVIEW_MD.encode()}), unpack=LOWERED
    )
    assert config.ceiling.value is None
    assert config.lenses.preferences is None
    assert config.ranks.ranks is None


def test_the_configured_wrappers_thread_the_limits():
    tarball = source_tarball({"REVIEW.md": REVIEW_MD.encode()})
    assert review_md_ceiling(tarball, unpack=LOWERED).value is None
    assert review_md_lens_preferences(tarball, unpack=LOWERED).preferences is None
    assert review_md_path_ranks(tarball, unpack=LOWERED).ranks is None


def test_the_default_limits_still_read_the_config():
    tarball = source_tarball({"REVIEW.md": REVIEW_MD.encode()})
    config = read_repo_config(tarball)
    assert config.ceiling.value == 25
    assert config.lenses.preferences is not None
    assert config.ranks.ranks is not None
