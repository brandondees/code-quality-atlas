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
from atlas_reviewer.source_limits import (
    ARCHIVE_BYTES_ENV,
    MAX_MEMBERS_CEILING,
    MAX_UNPACKED_BYTES_CEILING,
    MEMBERS_ENV,
    MIN_MEMBERS,
    MIN_UNPACKED_BYTES,
    SEGMENTS_PER_MEMBER,
    UNPACKED_BYTES_ENV,
    source_limits,
)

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


def test_the_unpack_defaults_cover_the_benchmark_repositories():
    """The raised unpack defaults (the D39 caps were working defaults
    sized to this repo's own archive) admit ragflow-scale source: the
    compressed head tarball alone is about 47 MB, and the unpacked tree
    is a multiple of it."""
    from atlas_reviewer.source_archive import (
        MAX_DIRECTORIES as DEFAULT_DIRECTORIES,
    )
    from atlas_reviewer.source_archive import (
        MAX_MEMBERS as DEFAULT_MEMBERS,
    )
    from atlas_reviewer.source_archive import (
        MAX_UNPACKED_BYTES as DEFAULT_UNPACKED,
    )

    assert DEFAULT_UNPACKED >= 4 * RAGFLOW_SCALE
    assert DEFAULT_UNPACK.max_bytes == DEFAULT_UNPACKED
    assert DEFAULT_UNPACK.max_members == DEFAULT_MEMBERS == 200_000
    assert DEFAULT_UNPACK.max_directories == DEFAULT_DIRECTORIES == 100_000
    assert DEFAULT_UNPACK.max_metadata_total_bytes == 64 * 1024 * 1024
    assert DEFAULT_UNPACK.max_path_components == 4_000_000


def test_an_unset_or_empty_unpack_variable_is_that_field_s_default():
    limits = source_limits({UNPACKED_BYTES_ENV: "", MEMBERS_ENV: ""})
    assert limits == DEFAULT_UNPACK


def test_the_unpack_variables_set_their_own_fields():
    limits = source_limits(
        {
            UNPACKED_BYTES_ENV: str(2 * 1024 * 1024 * 1024),
            MEMBERS_ENV: "300000",
        }
    )
    assert limits.max_bytes == 2 * 1024 * 1024 * 1024
    assert limits.max_members == 300_000
    # The archive cap rides unchanged: no unpack variable moves it.
    assert limits.max_archive_bytes == DEFAULT_UNPACK.max_archive_bytes


def test_a_raised_member_count_scales_the_metadata_total():
    """The archive-wide metadata total is sized for the member count
    (about 384 bytes of pax metadata a member): a fixed total would
    refuse at the metadata cap around a quarter million members, long
    before a configured member cap near the ceiling could ever bind."""
    limits = source_limits({MEMBERS_ENV: str(2_000_000)})
    assert limits.max_metadata_total_bytes == 2_000_000 * 384
    unset = source_limits({})
    assert unset.max_metadata_total_bytes == DEFAULT_UNPACK.max_metadata_total_bytes


def test_a_raised_member_count_scales_the_path_segment_total():
    """The path-segment total is sized for the member count at an
    average depth of 20, the default's own rate, so a member count above
    the default raises it with the count. Fails on revert to the fixed
    total, which leaves 4,000,000 segments at 2,000,000 members (an
    average depth of 2), and on a mutant that scales at any count,
    which lowers the total for a member count below the default."""
    assert DEFAULT_UNPACK.max_path_components == (
        DEFAULT_UNPACK.max_members * SEGMENTS_PER_MEMBER
    )
    raised = source_limits({MEMBERS_ENV: str(MAX_MEMBERS_CEILING)})
    assert raised.max_path_components == 40_000_000
    one_over = source_limits({MEMBERS_ENV: str(DEFAULT_UNPACK.max_members + 1)})
    assert one_over.max_path_components == 4_000_020
    lowered = source_limits({MEMBERS_ENV: str(MIN_MEMBERS)})
    assert lowered.max_path_components == DEFAULT_UNPACK.max_path_components
    assert lowered.max_metadata_total_bytes == DEFAULT_UNPACK.max_metadata_total_bytes


def test_the_member_variable_at_its_default_is_the_default_limits():
    """Setting `ATLAS_MAX_MEMBERS` to exactly the default member count
    is the unset limits, metadata total and path-segment total
    included: only a count above the default scales them. Fails on revert, where any set value
    took `members * 384` when that was the larger -- 76,800,000 bytes
    at the default count, against the default 64 MiB."""
    limits = source_limits({MEMBERS_ENV: str(DEFAULT_UNPACK.max_members)})
    assert limits == DEFAULT_UNPACK


def test_a_bad_unpack_variable_is_refused_naming_the_variable():
    for name, raw in (
        (UNPACKED_BYTES_ENV, "big"),
        (UNPACKED_BYTES_ENV, str(MIN_UNPACKED_BYTES - 1)),
        (UNPACKED_BYTES_ENV, str(MAX_UNPACKED_BYTES_CEILING + 1)),
        (MEMBERS_ENV, "many"),
        (MEMBERS_ENV, str(MIN_MEMBERS - 1)),
        (MEMBERS_ENV, str(MAX_MEMBERS_CEILING + 1)),
    ):
        with pytest.raises(ValueError, match=name):
            source_limits({name: raw})


def test_the_member_cap_refuses_at_the_limits_object_s_value():
    """A member cap the configuration lowers refuses a real archive that
    would fit the defaults, naming the count; the same archive the
    defaults admit."""
    archive = source_tarball({f"m{n}.py": b"x = {n}\n" for n in range(12)})
    assert refused_archive(archive) is None
    refusal = refused_archive(archive, UnpackLimits(max_members=10))
    assert refusal is not None
    assert "over 10 members" in refusal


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
