# SPDX-License-Identifier: MIT
# tests/test_review_template_sync.py
"""REVIEW.md at the repo root is this repo's own dogfood copy of
templates/REVIEW.md (the template the suite ships for consumers). The two
are held equal except for the machine-setting lines (#778, round-1
review M1; issue #819, D95 and its setup-spec update; D105's
review_skip_events line): the template ships each line commented out
inside a fenced code block — inert for its parser and the unsupported scan
(both anchor the key at the line start, and a `#`-prefixed line matches
neither; the fence is safe only because the line inside it carries that
comment), and kept out of markdownlint's single-H1 rule's sight by the
fence — while the root copy carries the live values this repo decided on
(D91's `review_ceiling_usd: 25`, D95's `review_setup_commands:`
and its `review_setup_files:` companion, and D105's `review_skip_events:`).
Everything else is still compared byte-for-byte, so the dogfood-drift
protection that motivated this test (issue #134, Improvements) survives the
relaxation."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The one line the two copies may differ on: the live ceiling line in the
# root copy, or the commented-out example in the template (packaged inside
# a fenced code block, which is what keeps markdownlint's single-H1 rule
# from reading the comment as a heading). Anchored at the line's first
# non-space token so nothing else can be normalized away.
_CEILING_LINE = re.compile(r"^[ \t]*#?[ \t]*review_ceiling_usd:.*$", re.MULTILINE)
# The template's fenced packaging of that line: an opening fence, the one
# commented example line, and the closing fence — normalized as a unit, so
# the fence markers (which exist only to package the line) do not read as
# drift.
_CEILING_EXAMPLE_BLOCK = re.compile(
    r"^```[^\n]*\n#[^\n]*review_ceiling_usd:[^\n]*\n```$", re.MULTILINE
)
# The second allowed difference (issue #819, D95): the setup-commands line,
# live in the root copy, commented out inside its own fenced example in the
# template — the same shape as the ceiling line's, normalized the same way.
_SETUP_LINE = re.compile(r"^[ \t]*#?[ \t]*review_setup_commands:.*$", re.MULTILINE)
# The template's fenced packaging of those lines: an opening fence, the
# commented example lines (the commands line, and — D95's setup-spec
# update — the files line beside it), and the closing fence — normalized
# as a unit, so the fence markers (which exist only to package the
# lines) do not read as drift.
_SETUP_EXAMPLE_BLOCK = re.compile(
    r"^```[^\n]*\n(?:#[^\n]*review_(?:setup_(?:commands|files|outputs)|verify_commands):[^\n]*\n)+```(?:\n)?",
    re.MULTILINE,
)
# The third allowed difference (D95's setup-spec update): the
# setup-files line, live in the root copy beside the commands line,
# packaged inside the same fenced example in the template — the two
# lines normalize as one unit on both sides, so the root's adjacent
# live pair and the template's fenced pair read the same.
_FILES_LINE = re.compile(r"^[ \t]*#?[ \t]*review_setup_files:.*$", re.MULTILINE)
_SETUP_LINES_RUN = re.compile(
    r"(?:^[ \t]*#?[ \t]*review_(?:setup_(?:commands|files|outputs)|verify_commands):.*$\n?)+",
    re.MULTILINE,
)
# The fourth allowed difference (D105): the service's admission skip
# line, live in the root copy, commented out inside its own fenced
# example in the template — the same shape as the other three.
# D1208's verify line rides in the same run and the same fenced block as
# the two setup lines: live in the root copy, commented out in the template.
# D1266's outputs line joins the same run; only the template carries it
# (as an example), since this repo's own setup declares no outputs.
_VERIFY_LINE = re.compile(r"^[ \t]*#?[ \t]*review_verify_commands:.*$", re.MULTILINE)
_SKIP_EVENTS_LINE = re.compile(r"^[ \t]*#?[ \t]*review_skip_events:.*$", re.MULTILINE)
_SKIP_EVENTS_EXAMPLE_BLOCK = re.compile(
    r"^```[^\n]*\n#[^\n]*review_skip_events:[^\n]*\n```$", re.MULTILINE
)
# The fifth allowed difference: the strong-paths line, live in the root
# copy (this repo's own sensitive paths), commented out inside its own
# fenced example in the template — the same shape as the skip line.
_STRONG_PATHS_LINE = re.compile(r"^[ \t]*#?[ \t]*review_strong_paths:.*$", re.MULTILINE)
_STRONG_PATHS_EXAMPLE_BLOCK = re.compile(
    r"^```[^\n]*\n#[^\n]*review_strong_paths:[^\n]*\n```$", re.MULTILINE
)
# The sixth allowed difference: the repository-guidelines list between its
# markers. The root copy names this repo's own rule files; the template
# ships a "none listed yet" line that `/atlas-init` replaces per repo. The
# section's heading, prose and markers are still compared.
_GUIDELINES_LIST = re.compile(
    r"(<!-- BEGIN repository guidelines -->\n).*?(<!-- END repository guidelines -->)",
    re.DOTALL,
)
# The seventh allowed difference: the opt-in lines this repo turns on for its
# own reviews (merge verdict, one-click suggestions) and its own audit
# exclusions (mirror folders). They are live in the
# root copy and absent from the template, whose copies stay off by default.
_OWN_OPT_IN_LINES = re.compile(
    r"^(?:review_(?:merge_verdict|suggestions): on|audit_paths_exclude:[^\n#]*)"
    r"[ \t]+# this repo's own setting[^\n]*\n",
    re.MULTILINE,
)
_NORMALIZED = "<configured line>"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _normalized(text: str) -> str:
    text = _GUIDELINES_LIST.sub(rf"\g<1>{_NORMALIZED}\n\g<2>", text)
    text = _OWN_OPT_IN_LINES.sub("", text)
    text = _CEILING_LINE.sub(_NORMALIZED, _CEILING_EXAMPLE_BLOCK.sub(_NORMALIZED, text))
    text = _SETUP_EXAMPLE_BLOCK.sub(_NORMALIZED, text)
    text = _SKIP_EVENTS_EXAMPLE_BLOCK.sub(_NORMALIZED, text)
    text = _SKIP_EVENTS_LINE.sub(_NORMALIZED, text)
    text = _STRONG_PATHS_EXAMPLE_BLOCK.sub(_NORMALIZED, text)
    text = _STRONG_PATHS_LINE.sub(_NORMALIZED, text)
    return _SETUP_LINES_RUN.sub(_NORMALIZED, text)


def test_review_md_matches_template():
    assert _normalized(_read("REVIEW.md")) == _normalized(
        _read("templates/REVIEW.md")
    ), (
        "REVIEW.md has drifted from templates/REVIEW.md outside the six "
        "allowed differences (the per-review ceiling line, the "
        "setup-commands line, the setup-files line and the "
        "review-skip-events line and the strong-paths line: live in the root "
        "copy, commented out in the template — round-1 review of #778, "
        "M1; issue #819, D95 and its setup-spec update; D105's skip "
        "line; and the repository-guidelines list between its markers). "
        "Re-sync the two."
    )


def test_each_copy_carries_exactly_one_ceiling_line():
    """The normalization must never hide the line itself: a dropped or
    duplicated ceiling line in either copy fails here, so the live root
    setting and the template's inert example both stay pinned."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_CEILING_LINE.findall(_read(rel))) == 1, rel


def test_each_copy_carries_exactly_one_setup_line():
    """The same pin for the setup-commands line (issue #819, D95): a
    dropped or duplicated line in either copy fails, so the live root
    setting and the template's inert example both stay pinned."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_SETUP_LINE.findall(_read(rel))) == 1, rel


def test_each_copy_carries_exactly_one_setup_files_line():
    """The same pin for the setup-files line (D95's setup-spec update):
    the declared files' companion to the commands line stays pinned in
    both copies."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_FILES_LINE.findall(_read(rel))) == 1, rel


def test_each_copy_carries_exactly_one_verify_line():
    """The same pin for the verify-commands line (D1208), which the
    setup run's normalization covers with the two setup lines."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_VERIFY_LINE.findall(_read(rel))) == 1, rel


def test_each_copy_carries_exactly_one_skip_events_line():
    """The same pin for the service's admission skip line (D105): a
    dropped or duplicated line in either copy fails here, so the live
    root setting — this repo's own automatic-reviews-off decision — and
    the template's inert example both stay pinned."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_SKIP_EVENTS_LINE.findall(_read(rel))) == 1, rel


def test_each_copy_carries_exactly_one_strong_paths_line():
    """The same pin for the strong-paths line: a dropped or duplicated
    line in either copy fails here, so this repo's live sensitive paths
    and the template's inert example both stay pinned."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_STRONG_PATHS_LINE.findall(_read(rel))) == 1, rel


def test_each_copy_carries_one_guidelines_list():
    """The list's markers must exist exactly once in each copy, or the
    normalization above would hide a dropped section; and the template's
    list must stay the placeholder, never this repo's own files."""
    for rel in ("REVIEW.md", "templates/REVIEW.md"):
        assert len(_GUIDELINES_LIST.findall(_read(rel))) == 1, rel
    assert "none listed yet" in _read("templates/REVIEW.md")
    assert "docs/research/README.md" not in _GUIDELINES_LIST.search(
        _read("templates/REVIEW.md")
    ).group(0)


def test_the_template_ships_no_live_audit_exclude_line():
    """The root copy's `audit_paths_exclude:` is this repo's own setting and
    normalized out of the comparison, so the template must not carry one."""
    assert not re.search(
        r"^audit_paths_exclude:", _read("templates/REVIEW.md"), re.MULTILINE
    )
