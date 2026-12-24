# SPDX-License-Identifier: MIT
# tests/test_quiet_round_mark.py
"""A quiet re-review posts nothing, so it records the head it checked on a
`Checked through` line in its last round review. The reviewer writes that line
and the sweep, the stale-review poller and a merge gate read it, each from its
own prose. These tests hold the writer and its readers to one form of it."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WRITER = "commands/atlas-review-pr.md"
GATE = "docs/runbooks/pr-review-automation.md"
READERS = [
    "commands/atlas-poll-and-review.md",
    "commands/atlas-rebase-stale.md",
    GATE,
]
APPROVED = "nothing new at the floor; the approval covers this head."
STILL_OPEN = "nothing new at the floor; earlier findings are still open."

# What a reader needs to find the line: at a line start, with a full SHA.
_LINE = re.compile(r"^Checked through `?([0-9a-f]{40})\b", re.MULTILINE)


def _text(rel: str) -> str:
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


def _templates(rel: str) -> list[str]:
    return re.findall(r"``(Checked through `<[^>]+>`: [^`]+)``", _text(rel))


def test_writer_states_both_forms_once():
    assert [t.split(": ", 1)[1] for t in _templates(WRITER)] == [APPROVED, STILL_OPEN]


def test_a_written_line_is_found_at_the_end_of_a_review():
    sha = "0123456789abcdef0123456789abcdef01234567"
    for template in _templates(WRITER):
        line = re.sub(r"<[^>]+>", sha, template)
        body = f"## Round 2 — APPROVE (own-PR, posted as comment)\n\nText.\n\n{line}\n"
        assert _LINE.findall(body) == [sha]


def test_every_reader_knows_the_line():
    assert [r for r in READERS if "`Checked through" not in _text(r)] == []


def test_the_merge_gate_quotes_the_approving_form_exactly():
    assert [t.split(": ", 1)[1] for t in _templates(GATE)] == [APPROVED]
    assert "`earlier findings are still open` is not an approval" in _text(GATE)


def test_both_review_policies_ask_for_the_record():
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert "Record the head you checked by editing your last round review" in _text(
            rel
        )
