# SPDX-License-Identifier: MIT
"""`docs/review-md-settings.md` lists every setting line a `REVIEW.md` can
carry (#1435). Two settings were documented only in a decision record, and an
owner had to read four files for the rest, so the table is held to the code
that reads the lines: each row's "read from" is the reader that answers to the
key, and the fixed words, the ranges and the numeric defaults are the ones it
takes."""

import re
from pathlib import Path

from atlas_reviewer import cli
from atlas_reviewer.bridge import GROUNDING_BUDGET_S
from atlas_reviewer.lens_contract import Severity
from atlas_reviewer.lens_loop import DEFAULT_REVIEW_CEILING_USD
from atlas_reviewer.merge_verdict import DEFAULT_MAX_LINES
from atlas_reviewer.model_tier import TIERS
from atlas_reviewer.repo_config import (
    _KNOWN_KEYS,
    ISSUE_REQUIREMENTS,
    POST_VERBOSITIES,
    parse_post_config,
    parse_run_proposals,
    parse_setup_commands,
    parse_verify_commands,
    read_repo_config,
)
from atlas_reviewer.review_mode import MODES
from atlas_reviewer.risk_policy import BYPASS_VALUES
from atlas_reviewer.service_admit import (
    REQUEST_ACTIONS,
    SKIPPABLE_EVENTS,
    parse_repo_admission,
)
from atlas_reviewer.tests.helpers import source_tarball

ROOT = Path(__file__).resolve().parent.parent
DOC = "docs/review-md-settings.md"
_ROW = re.compile(r"^\| `(review_[a-z_]+)` \|(.*)\|$", re.MULTILINE)
# What the page says a line is read from, with the reads that stand behind it.
_READS = {
    "merge base": lambda text: [
        read_repo_config(source_tarball({"REVIEW.md": text.encode()}))
    ],
    "default branch": lambda text: [
        parse_run_proposals(text),
        parse_setup_commands(text),
    ],
    "default branch, by the service": lambda text: [
        parse_repo_admission(text),
        parse_post_config(text),
    ],
    "checkout, by `env_validate`": lambda text: [parse_verify_commands(text)],
}
_FIXED_WORDS = re.compile(r"`[a-z_]+`(?:, `[a-z_]+`)*")
_EVERY_WORD = {
    *TIERS,
    *MODES,
    *ISSUE_REQUIREMENTS,
    *BYPASS_VALUES,
    *POST_VERBOSITIES,
    *SKIPPABLE_EVENTS,
    *REQUEST_ACTIONS,
    *(severity.value for severity in Severity),
    "on",
    "off",
    "deprioritize",
    "normal",
}


def _rows() -> list[tuple[str, list[str]]]:
    text = (ROOT / DOC).read_text(encoding="utf-8")
    return [
        (key, [cell.strip() for cell in rest.split("|")])
        for key, rest in _ROW.findall(text)
    ]


def _refused_by(key: str, value: object) -> list[str]:
    """The reads that name `key`'s line in a note, which each does for a
    line it reads and cannot use."""
    line = f"{key}: {value}\n"
    return [name for name, read in _READS.items() if f"{key}:" in repr(read(line))]


def test_every_key_has_one_row_that_names_what_reads_it():
    rows = _rows()
    assert sorted(key for key, _ in rows) == sorted(_KNOWN_KEYS)
    # An empty value is one that no reader can use.
    assert {key: [cells[2]] for key, cells in rows} == {
        key: _refused_by(key, "") for key, _ in rows
    }


def test_the_command_run_by_hand_reads_all_but_the_service_s_lines():
    held = list(vars(cli).values())
    assert read_repo_config in held
    assert parse_run_proposals in held and parse_setup_commands in held
    assert parse_repo_admission not in held and parse_post_config not in held


def test_a_row_of_fixed_words_lists_the_ones_its_reader_takes():
    checked = 0
    for key, cells in _rows():
        if _FIXED_WORDS.fullmatch(cells[0]) is None:
            continue
        checked += 1
        taken = {word for word in _EVERY_WORD if not _refused_by(key, word)}
        assert set(re.findall(r"`(\w+)`", cells[0])) == taken, key
        assert not any(_refused_by(key, word.upper()) for word in taken), key
    assert checked >= 13


def test_a_range_and_a_numeric_default_are_the_code_s_own():
    rows = dict(_rows())
    ranges = {
        key: re.fullmatch(r"whole number, (\d+) to (\d+)", cells[0])
        for key, cells in rows.items()
    }
    ranges = {key: found for key, found in ranges.items() if found}
    assert len(ranges) == 3
    for key, found in ranges.items():
        low, high = int(found[1]), int(found[2])
        assert not _refused_by(key, low) and not _refused_by(key, high), key
        assert _refused_by(key, low - 1) and _refused_by(key, high + 1), key
    assert rows["review_grounding_budget_seconds"][1] == f"`{GROUNDING_BUDGET_S:.0f}`"
    assert rows["review_merge_verdict_max_lines"][1] == f"`{DEFAULT_MAX_LINES}`"
    assert f"(${DEFAULT_REVIEW_CEILING_USD:.0f})" in rows["review_ceiling_usd"][1]


def test_every_row_is_filled_in():
    for key, cells in _rows():
        assert len(cells) == 5 and all(cells), key


def test_the_template_points_to_the_table_by_its_full_url():
    """A copy of the template lives in another repo, where a relative link
    leads nowhere."""
    url = f"https://github.com/brandondees/code-quality-atlas/blob/main/{DOC}"
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert url in (ROOT / rel).read_text(encoding="utf-8"), rel
