# SPDX-License-Identifier: MIT
# tests/test_source_limit_docs_match_code.py
"""The reviewer README's stated source-tree caps agree with the code's.

The caps are settings with defaults (`source_limits`, D1111), and the
README states them as plain numbers -- the one place an operator reads
what a review accepts before raising the variables. A default that
moves without the README moving (or the reverse) is exactly the
doc-drift the standing authoring rules refuse, so this guard parses the
two statements out of the README and holds each against the constant it
names. It fails when the code's defaults change without the docs, when
the docs change without the code, and when the env-var names the README
promises stop being the ones the parser reads.
"""

from __future__ import annotations

import re
from pathlib import Path

from atlas_reviewer.runner import MAX_TARBALL_BYTES
from atlas_reviewer.source_archive import MAX_MEMBERS, MAX_UNPACKED_BYTES
from atlas_reviewer.source_limits import (
    ARCHIVE_BYTES_ENV,
    MEMBERS_ENV,
    UNPACKED_BYTES_ENV,
)

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "atlas_reviewer" / "README.md"
MIB = 1024 * 1024


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def _mib(n: int) -> int:
    assert n % MIB == 0, f"{n} is not a whole number of MiB"
    return n // MIB


def _stated_size(n: int) -> str:
    """The size as the README states it: MiB below a gibibyte, GiB at or
    above it."""
    mibs = _mib(n)
    return f"{mibs // 1024} GiB" if mibs >= 1024 else f"{mibs} MiB"


def test_the_caps_statement_names_the_current_defaults():
    text = _readme()
    sentence = (
        f"{_stated_size(MAX_TARBALL_BYTES)} compressed by default, and "
        f"{_stated_size(MAX_UNPACKED_BYTES)} or \\d+[\\d,]* members unpacked"
    )
    assert re.search(sentence, text) is not None, (
        "the README's source-caps statement does not carry the code's "
        f"defaults ({MAX_TARBALL_BYTES} compressed, {MAX_UNPACKED_BYTES} "
        "unpacked); update the statement beside the constants "
        "(atlas_reviewer/source_archive.py, source_limits.py)"
    )


def test_the_unpack_statement_names_the_current_member_cap():
    text = _readme()
    match = re.search(r"(\d[\d,]*) members unpacked", text)
    assert match is not None, "the README states no unpacked member cap"
    assert int(match.group(1).replace(",", "")) == MAX_MEMBERS


def test_the_metadata_and_component_statements_track_their_totals():
    text = _readme()
    total = re.search(
        r"metadata\s+entries of at most 1 MiB and (\d[\d,]*) MiB in all", text
    )
    assert total is not None, "the README states no archive-wide metadata total"
    components = re.search(r"64 deep and (\d[\d,]*) segments in all", text)
    assert components is not None, "the README states no path-component total"
    # The totals are the member count's own scalings, stated in the same
    # terms the constants' comments size them: metadata at about 300 bytes
    # of pax path per member, components at an average depth of 20.
    assert int(total.group(1).replace(",", "")) * MIB >= MAX_MEMBERS * 300
    assert int(components.group(1).replace(",", "")) >= MAX_MEMBERS * 20


def test_the_env_var_names_the_docs_promise_are_the_parser_s():
    text = _readme()
    for variable in (ARCHIVE_BYTES_ENV, UNPACKED_BYTES_ENV, MEMBERS_ENV):
        assert variable in text, (
            f"the README names no {variable}: the caps are settings, and "
            "the statement that names them is the operator's pointer to "
            "the parser that reads them (atlas_reviewer/source_limits.py)"
        )
