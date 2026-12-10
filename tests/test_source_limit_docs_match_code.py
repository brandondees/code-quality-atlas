# SPDX-License-Identifier: MIT
# tests/test_source_limit_docs_match_code.py
"""The docs' stated source-tree caps agree with the code's, everywhere
they are stated.

The caps are settings with defaults (`source_limits`, D1111), and the
reference docs state them as plain numbers -- the places an operator
reads what a review accepts before raising the variables. A default
that moves without the docs moving (or the reverse) is exactly the
doc-drift the standing authoring rules refuse, so this guard parses
every statement out of the reviewer README (the probe/upload section's
and the bridge-staging section's), `deploy-fly.md`'s child-env list and
`docs/agentic-reviewer.md`'s phase note, and holds each against the
constant it names. It fails when the code's defaults change without the
docs, when the docs change without the code, and when the env-var names
the docs promise stop being the ones the parser reads."""

from __future__ import annotations

import re
from pathlib import Path

from atlas_reviewer.source_archive import (
    DEFAULT_ARCHIVE_BYTES,
    MAX_DIRECTORIES,
    MAX_MEMBERS,
    MAX_METADATA_TOTAL_BYTES,
    MAX_PATH_COMPONENTS,
    MAX_UNPACKED_BYTES,
)
from atlas_reviewer.source_limits import (
    ARCHIVE_BYTES_ENV,
    MEMBERS_ENV,
    UNPACKED_BYTES_ENV,
)

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "atlas_reviewer" / "README.md"
DEPLOY = ROOT / "atlas_reviewer" / "deploy-fly.md"
AGENTIC = ROOT / "docs" / "agentic-reviewer.md"
MIB = 1024 * 1024


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _mib(n: int) -> int:
    assert n % MIB == 0, f"{n} is not a whole number of MiB"
    return n // MIB


def _stated_size(n: int) -> str:
    """The size as the docs state it: MiB below a gibibyte, GiB at or
    above it."""
    mibs = _mib(n)
    return f"{mibs // 1024} GiB" if mibs >= 1024 else f"{mibs} MiB"


def _comma(n: int) -> str:
    return f"{n:,}"


def test_the_readme_caps_statement_names_the_current_defaults():
    text = _read(README)
    pattern = (
        f"{_stated_size(DEFAULT_ARCHIVE_BYTES)} compressed by default, and "
        rf"{_stated_size(MAX_UNPACKED_BYTES)} or {_comma(MAX_MEMBERS)} "
        "members unpacked"
    )
    assert re.search(pattern, text) is not None, (
        "the README's source-caps statement does not carry the code's "
        f"defaults ({DEFAULT_ARCHIVE_BYTES} compressed, {MAX_UNPACKED_BYTES} "
        f"unpacked, {MAX_MEMBERS} members); update the statement beside the "
        "constants (atlas_reviewer/source_archive.py, source_limits.py)"
    )


def test_the_readme_staging_statement_names_the_same_defaults():
    text = _read(README)
    pattern = (
        rf"at\s+most {_stated_size(DEFAULT_ARCHIVE_BYTES)} compressed "
        rf"\(the configured cap, `{ARCHIVE_BYTES_ENV}`\)\s+and "
        rf"{_stated_size(MAX_UNPACKED_BYTES)} or {_comma(MAX_MEMBERS)} "
        "members unpacked"
    )
    assert re.search(pattern, text, re.DOTALL) is not None, (
        "the README's bridge-staging statement does not carry the code's "
        "defaults; it is the staging check's own statement of them"
    )


def test_the_readme_states_the_directory_budget():
    text = _read(README)
    assert _comma(MAX_DIRECTORIES) in text, (
        "the README states no directory budget: the directory cap is the "
        "one bound the byte cap cannot stand in for, and the staging "
        "statement is where the staging check's numbers live"
    )


def test_deploy_fly_names_the_caps_and_their_defaults():
    text = _read(DEPLOY)
    for variable, default in (
        (ARCHIVE_BYTES_ENV, _stated_size(DEFAULT_ARCHIVE_BYTES)),
        (UNPACKED_BYTES_ENV, _stated_size(MAX_UNPACKED_BYTES)),
        (MEMBERS_ENV, _comma(MAX_MEMBERS)),
    ):
        assert variable in text, f"deploy-fly.md's child list names no {variable}"
        assert default in text, (
            f"deploy-fly.md names {variable} but not its default "
            f"({default}): the default is what an operator deciding to "
            "set the variable needs"
        )


def test_the_agentic_reviewer_doc_names_the_caps_and_their_defaults():
    text = _read(AGENTIC)
    for variable, default in (
        (ARCHIVE_BYTES_ENV, _stated_size(DEFAULT_ARCHIVE_BYTES)),
        (UNPACKED_BYTES_ENV, _stated_size(MAX_UNPACKED_BYTES)),
        (MEMBERS_ENV, _comma(MAX_MEMBERS)),
    ):
        assert variable in text, f"agentic-reviewer.md names no {variable}"
        assert default in text, (
            f"agentic-reviewer.md names {variable} but not its default ({default})"
        )


def test_the_metadata_and_component_statements_are_the_exact_constants():
    text = _read(README)
    total = re.search(
        r"metadata\s+entries of at most 1 MiB and (\d[\d,]*) MiB in all", text
    )
    assert total is not None, "the README states no archive-wide metadata total"
    components = re.search(r"64 deep and (\d[\d,]*) segments in all", text)
    assert components is not None, "the README states no path-component total"
    # Equality, not a floor: the statement is the constant's own value,
    # and a drift in either direction is the drift this guard refuses.
    assert int(total.group(1).replace(",", "")) * MIB == MAX_METADATA_TOTAL_BYTES
    assert int(components.group(1).replace(",", "")) == MAX_PATH_COMPONENTS


def test_the_env_var_names_the_docs_promise_are_the_parser_s():
    for path in (README, DEPLOY, AGENTIC):
        text = _read(path)
        for variable in (ARCHIVE_BYTES_ENV, UNPACKED_BYTES_ENV, MEMBERS_ENV):
            assert variable in text, (
                f"{path.name} names no {variable}: the caps are settings, "
                "and the statement that names them is the operator's "
                "pointer to the parser that reads them "
                "(atlas_reviewer/source_limits.py)"
            )
