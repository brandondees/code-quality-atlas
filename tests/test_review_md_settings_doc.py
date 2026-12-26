# SPDX-License-Identifier: MIT
"""`docs/review-md-settings.md` lists every setting line a `REVIEW.md` can
carry (#1435). Two settings were documented only in a decision record, and an
owner had to read four files for the rest, so the table is held to the
parser's own key sets: a key with no row, a row for no key, and a wrong
"read from" branch each fail here."""

import re
from pathlib import Path

from atlas_reviewer.repo_config import _DEFAULT_BRANCH_KEYS, _MERGE_BASE_KEYS

ROOT = Path(__file__).resolve().parent.parent
DOC = "docs/review-md-settings.md"
_ROW = re.compile(r"^\| `(review_[a-z_]+)` \|(.*)\|$", re.MULTILINE)


def _rows() -> list[tuple[str, list[str]]]:
    text = (ROOT / DOC).read_text(encoding="utf-8")
    return [
        (key, [cell.strip() for cell in rest.split("|")])
        for key, rest in _ROW.findall(text)
    ]


def test_every_key_has_one_row_that_names_its_branch():
    rows = _rows()
    assert len(rows) == len(dict(rows))
    assert {key: cells[2] for key, cells in rows} == {
        **dict.fromkeys(_MERGE_BASE_KEYS, "merge base"),
        **dict.fromkeys(_DEFAULT_BRANCH_KEYS, "default branch"),
    }


def test_every_row_is_filled_in():
    for key, cells in _rows():
        assert len(cells) == 5 and all(cells), key


def test_the_template_points_to_the_table_by_its_full_url():
    """A copy of the template lives in another repo, where a relative link
    leads nowhere."""
    url = f"https://github.com/brandondees/code-quality-atlas/blob/main/{DOC}"
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert url in (ROOT / rel).read_text(encoding="utf-8"), rel
