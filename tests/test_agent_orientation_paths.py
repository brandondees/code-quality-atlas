# SPDX-License-Identifier: MIT
# tests/test_agent_orientation_paths.py
"""The orientation block every session loads must send it to files it can use.

The block once told every agent to read `docs/open-questions.md` in full. That
was right when it was written; the file then grew past 1 MB, more than a
200,000-token context holds (#1506). So a file the block says to read in full has a
size limit, and the files its task table names must exist. AGENTS.md is enough
to read: tests/test_routing_snippet_sync.py keeps CLAUDE.md's copy equal."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_READ_IN_FULL_BYTES = 60_000

_BLOCK = re.compile(
    r"<!-- BEGIN shared orientation -->(.*)<!-- END shared orientation -->", re.DOTALL
)
_PATH = re.compile(r"`([\w./-]+\.(?:md|py|yml|yaml|toml))`")
_LINK = re.compile(r"\]\(([^)#]+)\)")


def _block() -> str:
    match = _BLOCK.search((ROOT / "AGENTS.md").read_text(encoding="utf-8"))
    assert match, "AGENTS.md lost its shared-orientation markers"
    return match.group(1)


def _read_in_full(block: str) -> set[str]:
    """The files named in a sentence that says to read them in full."""
    return {
        path
        for sentence in re.split(r"(?<=[.!?])\s+", block)
        if re.search(r"\bin\s+full\b", sentence)
        for path in _PATH.findall(sentence)
    }


def _task_rows(block: str) -> list[str]:
    table = block.split("**Open first, by task:**")[1].split("\n\n")[1]
    return table.strip().splitlines()[2:]


def test_the_wording_that_went_stale_is_recognised() -> None:
    old = (
        "Not every doc above is meant to be\nread the same way. "
        "`docs/open-questions.md`, `docs/map-gaps.md`, and\n`docs/map/CLAUDE.md` "
        "are reference-shaped and short enough to walk in\nfull — that's the point."
    )
    assert _read_in_full(old) == {
        "docs/open-questions.md",
        "docs/map-gaps.md",
        "docs/map/CLAUDE.md",
    }


def test_files_to_read_in_full_are_small_enough_to() -> None:
    files = _read_in_full(_block())
    assert files, "the block no longer says what to read in full; update this test"
    too_large = {
        path: size
        for path in sorted(files)
        if (size := (ROOT / path).stat().st_size) > MAX_READ_IN_FULL_BYTES
    }
    assert not too_large, (
        f"the orientation block tells every session to read {too_large} in full "
        f"(limit {MAX_READ_IN_FULL_BYTES} bytes): say which part to read instead"
    )


def test_the_task_table_names_real_files_and_sections() -> None:
    rows = _task_rows(_block())
    linked = set()
    for row in rows:
        paths = _LINK.findall(row)
        linked.update(paths)
        missing = [path for path in paths if not (ROOT / path).is_file()]
        assert not missing, f"{missing} do not exist: {row}"
        headings = [
            line
            for path in paths
            if path.endswith(".md")
            for line in (ROOT / path).read_text(encoding="utf-8").splitlines()
            if line.startswith("#")
        ]
        for section in re.findall(r'"([^"]+)"', row):
            assert any(section in heading for heading in headings), (
                f"no heading {section!r} in {paths}: {row}"
            )
    for package in ("atlas_reviewer/", "atlas_settings/"):
        assert any(path.startswith(package) for path in linked), (
            f"no task row leads to {package}"
        )


def test_the_decision_search_finds_every_record() -> None:
    """The block's title search is what stands in for an index, so each record
    must open its entry the way the search expects."""
    block = _block()
    command = re.search(r"grep -rnoiE '([^']+)WORD([^']+)'", block)
    assert command, "the block lost its decision title search"
    pattern = re.compile("".join(command.groups()), re.IGNORECASE | re.MULTILINE)
    entry = re.compile(r"^- \*\*D[0-9]+.*", re.MULTILINE)
    unfound = []
    for path in sorted((ROOT / "docs" / "decisions").glob("d*.md")):
        text = path.read_text(encoding="utf-8")
        # Every entry, since a record can hold a second one: "D1244 (2) —".
        missed = [e for e in entry.findall(text) if not pattern.search(e)]
        if missed or not pattern.search(text):
            unfound.append((path.name, [e[:60] for e in missed]))
    assert not unfound
