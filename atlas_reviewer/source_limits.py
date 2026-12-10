# SPDX-License-Identifier: MIT
"""The source-tree size limits, configured through the environment.

The way a review's source tree reaches its Sprite is one `PUT fs/write`
request whose bytes the guest verifies against the digest of the bytes
sent (`runner._upload`'s digest gate, issue #1033), with the chunked
exec-stdin upload behind it for an API without the write endpoint. The
transport itself no longer bounds the archive's size -- the old binding
was the exec request's own 10 MiB stdin limit, left over from when one
exec carried the whole archive -- so the size limit is an explicit cap
here, refused with its name before a runner exists, and the defaults
cover the benchmark repositories' scale: the AACR-Bench set includes
ragflow (a compressed head tarball of about 47 MB), vllm, ComfyUI and
langflow, all refused under the old cap.

`source_limits` builds the `UnpackLimits` a review runs on from the
operator's environment: an unset or empty variable keeps the default,
and a value that is not an integer, or outside its bounds, raises with
the variable named, so a mistyped setting is a refusal at the boundary,
never a silently narrowed or unbounded cap. These are settings, not
credentials, so the service child is allowed to receive them
(`service_run`'s allowlist).

The bounds exist because the controller holds the archive's bytes in
memory and the guest holds the unpacked tree on its disk: a cap above
the bounds is not a configuration, it is the run's own failure mode, so
the parse refuses it rather than passing it along.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from atlas_reviewer.source_archive import (
    DEFAULT_UNPACK,
    MAX_ARCHIVE_BYTES_CEILING,
    MIN_ARCHIVE_BYTES,
    UnpackLimits,
)

ARCHIVE_BYTES_ENV = "ATLAS_MAX_ARCHIVE_BYTES"
UNPACKED_BYTES_ENV = "ATLAS_MAX_UNPACKED_BYTES"
MEMBERS_ENV = "ATLAS_MAX_MEMBERS"

# The unpack caps' own bounds: the guest holds the unpacked tree on its
# disk and the walk holds only counters, so the ceiling is the disk the
# runner image can hold, not the controller's memory.
MIN_UNPACKED_BYTES = 1024 * 1024
MAX_UNPACKED_BYTES_CEILING = 4 * 1024 * 1024 * 1024
MIN_MEMBERS = 1_000
MAX_MEMBERS_CEILING = 2_000_000
# The average path depth the default segment total allows at the default
# member count (4,000,000 segments over 200,000 members). A member count
# raised above the default scales the segment total at this rate.
SEGMENTS_PER_MEMBER = 20
# The archive-wide metadata total a member count raised above the default
# scales at. A separate figure from the default total's own rate (about
# 335 bytes a member, 64 MiB / 200,000; see `MAX_METADATA_TOTAL_BYTES`):
# it has no recorded basis beyond sitting just above that rate.
METADATA_BYTES_PER_MEMBER = 384


def source_limits(env: Mapping[str, str]) -> UnpackLimits:
    """`DEFAULT_UNPACK` with the environment's caps applied: the one
    limits object every source-archive check of the run reads, so the
    controller's pre-runner refusal, the runner's own check, the quote
    checker and the bridge staging refuse at the same caps.

    `ATLAS_MAX_ARCHIVE_BYTES` is the compressed source archive's cap in
    bytes, between `MIN_ARCHIVE_BYTES` and `MAX_ARCHIVE_BYTES_CEILING`;
    `ATLAS_MAX_UNPACKED_BYTES` is the unpacked tree's, between
    `MIN_UNPACKED_BYTES` and `MAX_UNPACKED_BYTES_CEILING`; and
    `ATLAS_MAX_MEMBERS` is the member count's, between `MIN_MEMBERS` and
    `MAX_MEMBERS_CEILING`. A member count above the default also raises
    the archive-wide metadata total and the path-segment total with the
    count; a count at or below the default leaves both at their
    defaults. An unset or empty variable keeps that field's
    default; anything else that does not parse as an integer inside the
    bounds raises `ValueError` naming the variable."""
    limits = DEFAULT_UNPACK
    raw = env.get(ARCHIVE_BYTES_ENV, "")
    if raw != "":
        limits = replace(
            limits,
            max_archive_bytes=_bounded_int(
                ARCHIVE_BYTES_ENV, raw, MIN_ARCHIVE_BYTES, MAX_ARCHIVE_BYTES_CEILING
            ),
        )
    raw = env.get(UNPACKED_BYTES_ENV, "")
    if raw != "":
        limits = replace(
            limits,
            max_bytes=_bounded_int(
                UNPACKED_BYTES_ENV, raw, MIN_UNPACKED_BYTES, MAX_UNPACKED_BYTES_CEILING
            ),
        )
    raw = env.get(MEMBERS_ENV, "")
    if raw != "":
        members = _bounded_int(MEMBERS_ENV, raw, MIN_MEMBERS, MAX_MEMBERS_CEILING)
        # The archive-wide metadata total and the path-segment total are
        # both sized for the member count, so a raised member count
        # scales each with the count: a fixed metadata total would
        # refuse long before the member cap a deployment configured
        # could ever bind, and a fixed segment total allows an average
        # depth of only 2 at the member ceiling. The metadata
        # total scales at `METADATA_BYTES_PER_MEMBER` (the default total
        # is about 335 bytes a member, see `MAX_METADATA_TOTAL_BYTES`),
        # and the segment total at the default's own average depth,
        # `SEGMENTS_PER_MEMBER`. Only a count above the default scales
        # them: a count at or below the default keeps both defaults, so
        # setting the variable to its default changes nothing and a
        # lowered count never lowers either total.
        total = DEFAULT_UNPACK.max_metadata_total_bytes
        components = DEFAULT_UNPACK.max_path_components
        if members > DEFAULT_UNPACK.max_members:
            total = members * METADATA_BYTES_PER_MEMBER
            components = members * SEGMENTS_PER_MEMBER
        limits = replace(
            limits,
            max_members=members,
            max_metadata_total_bytes=total,
            max_path_components=components,
        )
    return limits


def _bounded_int(name: str, raw: str, low: int, high: int) -> int:
    """Only plain ASCII digits parse: `int()` would also accept
    underscores ("1_000"), surrounding whitespace and Unicode digit
    look-alikes -- spellings an operator cannot trust to mean what they
    read as, so the parse refuses them with the variable named."""
    if not (raw.isascii() and raw.isdigit()):
        raise ValueError(f"{name} must be an integer, not {raw!r}")
    value = int(raw)
    if not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}, not {raw!r}")
    return value
