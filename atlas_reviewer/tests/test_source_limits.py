# SPDX-License-Identifier: MIT
"""The source-tree size limits (`source_limits`): the environment's
archive cap applied to the one limits object every source-archive check
of a run reads, the raise that lets a benchmark-scale repository in and
the named refusals that keep a mistyped setting from silently narrowing
or unbounding it."""

from __future__ import annotations

import pytest

from atlas_reviewer.runner import refused_archive
from atlas_reviewer.source_archive import (
    DEFAULT_ARCHIVE_BYTES,
    DEFAULT_UNPACK,
    MAX_ARCHIVE_BYTES_CEILING,
    MIN_ARCHIVE_BYTES,
    UnpackLimits,
)
from atlas_reviewer.source_limits import ARCHIVE_BYTES_ENV, source_limits

from .helpers import source_tarball

# The cap the defaults must clear for the benchmark repositories to
# review at all: ragflow's compressed head tarball is about 47 MB, and
# the old 9 MiB cap refused every review of it before any model call.
RAGFLOW_SCALE = 47 * 1024 * 1024


def test_the_default_cap_covers_the_benchmark_repositories():
    """The default is not the transport's leftover: it sits above the
    biggest benchmark repository's compressed head tarball with margin,
    so an eval or a production review of ragflow-scale source is not
    refused before a runner exists."""
    assert DEFAULT_ARCHIVE_BYTES >= RAGFLOW_SCALE * 2
    assert DEFAULT_UNPACK.max_archive_bytes == DEFAULT_ARCHIVE_BYTES


def test_an_unset_or_empty_variable_is_the_default():
    assert source_limits({}) is DEFAULT_UNPACK
    assert source_limits({ARCHIVE_BYTES_ENV: ""}) is DEFAULT_UNPACK


def test_a_set_variable_raises_the_cap_the_checks_read():
    limits = source_limits({ARCHIVE_BYTES_ENV: str(512 * 1024 * 1024)})
    assert limits.max_archive_bytes == 512 * 1024 * 1024
    # The unpack caps ride unchanged: the archive cap is the one field
    # this variable sets.
    assert limits.max_bytes == DEFAULT_UNPACK.max_bytes
    assert limits.max_members == DEFAULT_UNPACK.max_members


def test_a_non_integer_value_is_refused_naming_the_variable():
    with pytest.raises(ValueError, match=ARCHIVE_BYTES_ENV):
        source_limits({ARCHIVE_BYTES_ENV: "big"})


@pytest.mark.parametrize("raw", ["1_000", " 128 ", "128\n", "１２８", "+128", "0x80"])
def test_only_plain_ascii_digits_parse(raw):
    """`int()` would take underscores, whitespace and Unicode digit
    look-alikes; the parse accepts only plain ASCII digits, so a value
    that does not read as its number is refused naming the variable
    instead of being silently reinterpreted."""
    with pytest.raises(ValueError, match=ARCHIVE_BYTES_ENV):
        source_limits({ARCHIVE_BYTES_ENV: raw})


def test_a_value_outside_the_bounds_is_refused_naming_the_variable():
    for raw in (str(MIN_ARCHIVE_BYTES - 1), str(MAX_ARCHIVE_BYTES_CEILING + 1)):
        with pytest.raises(ValueError, match=ARCHIVE_BYTES_ENV):
            source_limits({ARCHIVE_BYTES_ENV: raw})


def test_the_bounds_themselves_are_accepted():
    for raw in (str(MIN_ARCHIVE_BYTES), str(MAX_ARCHIVE_BYTES_CEILING)):
        limits = source_limits({ARCHIVE_BYTES_ENV: raw})
        assert limits.max_archive_bytes == int(raw)


def test_the_archive_check_refuses_at_the_limits_object_s_cap():
    """The refusal names the configured cap: a lowered limits object
    refuses a real archive at its own cap, and the same archive the
    default's cap admits (it is a readable one) is over the lowered
    cap only."""
    archive = source_tarball({"app.py": b"print('ok')\n"})
    assert len(archive) > 10
    assert refused_archive(archive) is None
    lowered = UnpackLimits(max_archive_bytes=10)
    refusal = refused_archive(archive, lowered)
    assert refusal is not None
    assert "source archive is " in refusal
    assert "over the 10-byte upload limit" in refusal
