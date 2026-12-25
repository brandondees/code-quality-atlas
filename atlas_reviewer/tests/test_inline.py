# SPDX-License-Identifier: MIT
"""Quote-to-position mapping: every expected line below is derived from
the diff text itself -- the hunk headers' own arithmetic -- not from the
code under test."""

from dataclasses import replace

from atlas_reviewer.inline import (
    AMBIGUOUS,
    NO_LINE,
    NO_QUOTE,
    NOT_IN_DIFF,
    NOT_IN_HUNKS,
    DiffFile,
    InlinePosition,
    NotPlaceable,
    Side,
    parse_hunks,
    place,
    place_at,
)
from atlas_reviewer.lens_contract import DesignRef, LineRange, WholeFile
from atlas_reviewer.notes import EVIDENCE_CHARS

# One change to calc.py's rounding, one deletion of gone.py's os.system
# call, one rename of src/old_name.py with its content changed. The
# hunks' arithmetic: calc.py's hunk covers old lines 1-2 and new lines
# 1-3; gone.py's covers old lines 1-2 and no new lines.
DIFF = """\
diff --git a/calc.py b/calc.py
--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,3 @@
 def total(xs):
-    return sum(xs)
+    cleaned = [round(x, 2) for x in xs]
+    return sum(cleaned)
diff --git a/gone.py b/gone.py
deleted file mode 100644
--- a/gone.py
+++ /dev/null
@@ -1,2 +0,0 @@
-import os
-os.system(cmd)
diff --git a/src/old_name.py b/src/new_name.py
similarity index 50%
rename from src/old_name.py
rename to src/new_name.py
--- a/src/old_name.py
+++ b/src/new_name.py
@@ -1 +1 @@
-VALUE = eval(raw)
+VALUE = 1
"""

FILES = parse_hunks(DIFF)

CALC = "calc.py"
GONE = "gone.py"


def parse(diff: str) -> tuple[DiffFile, ...]:
    return parse_hunks(diff)


def test_hunk_ranges_come_from_the_headers():
    """calc.py's one hunk holds old lines 1-2 and new lines 1-3; gone.py
    is deleted, so its hunk has no new side; the rename's hunk is one
    line on each side."""
    calc = next(f for f in FILES if f.path == CALC)
    assert len(calc.hunks) == 1
    assert (calc.hunks[0].old.start, calc.hunks[0].old.end) == (1, 2)
    assert (calc.hunks[0].new.start, calc.hunks[0].new.end) == (1, 3)
    gone = next(f for f in FILES if f.path == GONE)
    assert gone.hunks[0].old.start == 1 and gone.hunks[0].old.end == 2
    assert gone.hunks[0].new.start == 0 and gone.hunks[0].new.end == -1
    assert gone.hunks[0].right == ()
    assert gone.hunks[0].left == ((1, "import os"), (2, "os.system(cmd)"))


def test_a_short_hunk_header_counts_one_line():
    """`@@ -3 +3 @@` names one line on each side -- the count is
    optional."""
    files = parse(
        "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n"
        "@@ -3 +3 @@\n-older\n+newer\n"
    )
    hunk = files[0].hunks[0]
    assert hunk.old.start == 3 and hunk.old.end == 3
    assert hunk.new.start == 3 and hunk.new.end == 3
    assert hunk.left == ((3, "older"),)
    assert hunk.right == ((3, "newer"),)


def test_a_pure_add_hunks_old_side_is_empty():
    files = parse(
        "diff --git a/a.txt b/a.txt\n--- /dev/null\n+++ b/a.txt\n"
        "@@ -0,0 +1,2 @@\n+one\n+two\n"
    )
    hunk = files[0].hunks[0]
    assert hunk.old.start == 0 and hunk.old.end == -1
    assert hunk.left == ()
    assert hunk.right == ((1, "one"), (2, "two"))


def test_a_no_newline_marker_moves_no_counter():
    files = parse(
        "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n"
        "@@ -1 +1 @@\n-old\n\\ No newline at end of file\n+new\n"
    )
    hunk = files[0].hunks[0]
    assert hunk.left == ((1, "old"),)
    assert hunk.right == ((1, "new"),)


def test_a_headerless_preamble_is_no_file():
    files = parse("just some text\nwith no diff header\n")
    assert files == ()


def test_a_binary_section_is_no_file():
    files = parse(
        "diff --git a/img.png b/img.png\nindex aaa..bbb 100644\n"
        "Binary files a/img.png and b/img.png differ\n"
    )
    assert files == ()


def test_context_and_added_lines_are_numbered_on_the_right():
    calc = next(f for f in FILES if f.path == CALC)
    assert calc.hunks[0].right == (
        (1, "def total(xs):"),
        (2, "    cleaned = [round(x, 2) for x in xs]"),
        (3, "    return sum(cleaned)"),
    )


def test_a_rename_answers_to_its_old_name():
    renamed = next(f for f in FILES if f.path == "src/new_name.py")
    assert renamed.old_path == "src/old_name.py"
    assert renamed.answers_to("src/old_name.py")
    assert renamed.answers_to("src/new_name.py")


def test_a_head_quote_at_the_cited_range_anchors_right():
    """Line 1 is context inside the hunk; the quote is the line the hunk
    shows there."""
    result = place(LineRange(CALC, 1, 1), "def total(xs):", FILES)
    assert result == InlinePosition(CALC, Side.RIGHT, 1, 1)


def test_a_head_quote_on_added_lines_anchors_right():
    result = place(LineRange(CALC, 2, 2), "cleaned = [round(x, 2) for x in xs]", FILES)
    assert result == InlinePosition(CALC, Side.RIGHT, 2, 2)


def test_a_multiline_quote_anchors_its_whole_range():
    """The two added lines are the quote's two lines, one for one; the
    expected span is the hunk's own arithmetic, lines 2-3."""
    result = place(
        LineRange(CALC, 2, 3),
        "cleaned = [round(x, 2) for x in xs]\n    return sum(cleaned)",
        FILES,
    )
    assert result == InlinePosition(CALC, Side.RIGHT, 2, 3)


def test_a_flattened_multiline_quote_still_anchors():
    """The draft quotes evidence whitespace-collapsed into one line; the
    two added lines' joined text is that quote, so the span is still
    2-3."""
    result = place(
        LineRange(CALC, 2, 3),
        "cleaned = [round(x, 2) for x in xs] return sum(cleaned)",
        FILES,
    )
    assert result == InlinePosition(CALC, Side.RIGHT, 2, 3)


def test_an_indentation_and_line_ending_difference_does_not_decide():
    result = place(LineRange(CALC, 1, 1), "  def total(xs):  \r\n", FILES)
    assert result == InlinePosition(CALC, Side.RIGHT, 1, 1)


CRLF_DIFF = (
    "diff --git a/calc.py b/calc.py\r\n"
    "--- a/calc.py\r\n"
    "+++ b/calc.py\r\n"
    "@@ -1,2 +1,3 @@\r\n"
    " def total(xs):\r\n"
    "+    cleaned = [round(x, 2) for x in xs]\r\n"
    "+    return sum(cleaned)\r\n"
    "diff --git a/gone.py b/gone.py\r\n"
    "--- a/gone.py\r\n"
    "+++ /dev/null\r\n"
    "@@ -1,2 +0,0 @@\r\n"
    "-import os\r\n"
    "-os.system(cmd)\r\n"
)


def test_a_crlf_diff_places_its_added_lines():
    """A repo whose files keep CRLF endings serves a diff whose every
    line ends with a carriage return; the endings fold to LF at the
    parse's one boundary step, so the section's path is the path the
    finding cites and the added line is the line the quote carries --
    the same placement an LF diff yields."""
    result = place(
        LineRange(CALC, 2, 2),
        "cleaned = [round(x, 2) for x in xs]",
        parse_hunks(CRLF_DIFF),
    )
    assert result == InlinePosition(CALC, Side.RIGHT, 2, 2)


def test_a_crlf_diff_places_its_removed_lines_under_the_old_path():
    """The deleted file's section names no new path (`+++ /dev/null`), so
    the placement reads the old path off the `---` header -- also
    carriage-return-terminated in a CRLF diff -- and anchors the removed
    run LEFT under the name the finding cites."""
    result = place(
        LineRange(GONE, 1, 2), "import os\nos.system(cmd)", parse_hunks(CRLF_DIFF)
    )
    assert result == InlinePosition(GONE, Side.LEFT, 1, 2)


def test_a_fragment_of_one_line_anchors_that_line():
    result = place(LineRange(CALC, 2, 2), "round(x, 2) for x", FILES)
    assert result == InlinePosition(CALC, Side.RIGHT, 2, 2)


def test_a_quote_drifted_within_the_window_anchors_the_matched_lines():
    """The citation names line 1; the quote's text sits on line 3, one
    line inside the tolerance window -- the anchor is where the quote
    is, not where the citation pointed."""
    result = place(LineRange(CALC, 1, 1), "return sum(cleaned)", FILES)
    assert result == InlinePosition(CALC, Side.RIGHT, 3, 3)


def test_a_quote_beyond_the_window_does_not_anchor():
    result = place(LineRange(CALC, 1, 1), "return sum(cleaned)", FILES, tolerance=0)
    assert result == NotPlaceable(NOT_IN_HUNKS)


def test_a_removed_quote_anchors_left_at_the_removed_lines():
    """The removed run sits at old lines 1-2 of gone.py, read off the
    hunk header."""
    result = place(LineRange(GONE, 1, 2), "import os\nos.system(cmd)", FILES)
    assert result == InlinePosition(GONE, Side.LEFT, 1, 2)


def test_a_removed_quote_beats_a_drifted_right_match():
    """The removed line's text is also present on the right, one line
    from the citation on either side -- two drifted matches -- and the
    checker's own order (removed before drift) anchors LEFT first."""
    files = parse(
        "diff --git a/moved.txt b/moved.txt\n--- a/moved.txt\n+++ b/moved.txt\n"
        "@@ -1,3 +1,4 @@\n keep\n-moved line\n keep 2\n+moved line\n"
    )
    result = place(LineRange("moved.txt", 2, 2), "moved line", files)
    assert result == InlinePosition("moved.txt", Side.LEFT, 2, 2)


def test_a_removed_quote_on_a_renamed_file_cites_the_new_path():
    """A renamed file's left side is reachable under either name; the
    posted path is the name the diff gives the file."""
    result = place(LineRange("src/old_name.py", 1, 1), "VALUE = eval(raw)", FILES)
    assert result == InlinePosition("src/new_name.py", Side.LEFT, 1, 1)


def test_a_quote_on_lines_outside_every_hunk_falls_back():
    """A finding on unchanged code beyond a hunk's context window: the
    quote is in the head file but in no hunk, so GitHub would refuse the
    comment and the finding stays in the body."""
    result = place(LineRange(CALC, 9, 9), "a line no hunk shows", FILES)
    assert result == NotPlaceable(NOT_IN_HUNKS)


def test_a_cited_range_crossing_a_hunk_boundary_falls_back():
    """Lines 3-5 run from calc.py's hunk into the region past it; no one
    hunk holds all three right-side lines, so GitHub could not span the
    comment across them."""
    result = place(
        LineRange(CALC, 3, 5),
        "    return sum(cleaned)\nline four\nline five",
        FILES,
    )
    assert result == NotPlaceable(NOT_IN_HUNKS)


def test_an_unfound_quote_falls_back():
    result = place(LineRange(CALC, 1, 1), "not in this diff anywhere", FILES)
    assert result == NotPlaceable(NOT_IN_HUNKS)


def test_a_quote_matching_two_removed_runs_is_ambiguous():
    """Two hunks of one file remove the same text; the quote cannot
    choose."""
    files = parse(
        "diff --git a/twice.txt b/twice.txt\n--- a/twice.txt\n+++ b/twice.txt\n"
        "@@ -1,2 +1,2 @@\n-keep\n-DROP ME\n+keep\n+kept\n"
        "@@ -10,2 +10,2 @@\n-also\n-DROP ME\n+also\n+kept\n"
    )
    result = place(LineRange("twice.txt", 1, 1), "DROP ME", files)
    assert result == NotPlaceable(AMBIGUOUS)


def test_two_equally_near_drift_matches_are_ambiguous():
    """The citation sits on a context line between two copies of the
    quoted text, one line away on either side -- the same distance, the
    same extent."""
    files = parse(
        "diff --git a/twin.txt b/twin.txt\n--- a/twin.txt\n+++ b/twin.txt\n"
        "@@ -1,3 +1,5 @@\n same marker\n+the quoted line\n same marker\n+the quoted line\n same marker\n"
    )
    result = place(LineRange("twin.txt", 3, 3), "the quoted line", files)
    assert result == NotPlaceable(AMBIGUOUS)


def test_a_single_line_quote_anchors_the_removed_line_it_matches():
    files = parse(
        "diff --git a/nest.txt b/nest.txt\n--- a/nest.txt\n+++ b/nest.txt\n"
        "@@ -1,2 +1,3 @@\n-a b\n-c\n+d x\n+e\n+f\n"
    )
    result = place(LineRange("nest.txt", 1, 1), "a b", files)
    assert result == InlinePosition("nest.txt", Side.LEFT, 1, 1)


def test_an_empty_evidence_quotes_nothing():
    result = place(LineRange(CALC, 1, 1), "   \n  ", FILES)
    assert result == NotPlaceable(NO_QUOTE)


def test_a_design_reference_cites_no_file_line():
    result = place(DesignRef("boundary:a→b"), "anything", FILES)
    assert result == NotPlaceable(NO_LINE)


def test_a_whole_file_finding_cites_no_span():
    result = place(WholeFile(CALC), "def total(xs):", FILES)
    assert result == NotPlaceable(NO_LINE)


def test_a_path_outside_the_diff_is_named():
    result = place(LineRange("elsewhere.py", 1, 1), "anything", FILES)
    assert result == NotPlaceable(NOT_IN_DIFF)


def test_the_tolerance_default_is_the_checkers_window():
    """The placement's window is the quote checker's own (D64), not a
    second constant that can drift from it: a quote five lines from its
    citation is outside the default window and falls back."""
    files = parse(
        "diff --git a/far.txt b/far.txt\n--- a/far.txt\n+++ b/far.txt\n"
        "@@ -1,2 +1,6 @@\n one\n+two\n+three\n+four\n+five\n+six\n"
    )
    result = place(LineRange("far.txt", 1, 1), "six", files)
    assert result == NotPlaceable(NOT_IN_HUNKS)


# ------------------------------------- the r1 review's probes (fix round 1)


def test_a_context_quote_anchors_right_not_left():
    """The r1 review's two-hunk probe: the second hunk's context carries
    the quote on both sides, and the citation names the line the LEFT
    copy sits at -- the anchor is the RIGHT placement at the matched head
    line, because the left side is the removed lines only, the checker's
    own rule. Before the fix the left side's context copy anchored the
    citation's own number and preempted the right."""
    files = parse(
        "diff --git a/two.txt b/two.txt\n--- a/two.txt\n+++ b/two.txt\n"
        "@@ -1,2 +1,3 @@\n one\n+two\n three\n"
        "@@ -10,2 +11,2 @@\n alpha\n-beta\n+BETA\n"
    )
    result = place(LineRange("two.txt", 10, 10), "alpha", files)
    assert result == InlinePosition("two.txt", Side.RIGHT, 11, 11)
    assert files[0].hunks[1].left == ((11, "beta"),)


def test_a_quote_carried_only_away_from_the_citation_is_named_accurately():
    """The quote's text sits inside a hunk, but only beyond the tolerance
    window from the cited lines: the refusal says what the search showed
    -- not at or near the cited lines inside the hunks -- instead of
    claiming the quote is nowhere in the hunks."""
    files = parse(
        "diff --git a/far.txt b/far.txt\n--- a/far.txt\n+++ b/far.txt\n"
        "@@ -1,2 +1,8 @@\n one\n+two\n+three\n+four\n+five\n+six\n+seven\n+eight\n"
    )
    result = place(LineRange("far.txt", 1, 1), "eight", files)
    assert result == NotPlaceable(NOT_IN_HUNKS)
    assert result.reason == (
        "the quote does not sit at or near the cited lines inside the "
        "pull request's diff hunks"
    )


def test_a_header_shaped_line_inside_an_unfinished_hunk_is_content():
    """A recorded diff text carried inside a reviewed file: an
    `@@ -9,9 +9,9 @@` shaped line at column 0 mid-hunk keeps its whole
    text and its place in both counters -- the hunk had not consumed its
    declared counts, so the line is content, not a header."""
    files = parse(
        "diff --git a/patchy.txt b/patchy.txt\n--- a/patchy.txt\n+++ b/patchy.txt\n"
        "@@ -1,2 +1,2 @@\n one\n@@ -9,9 +9,9 @@\n two\n"
    )
    hunk = files[0].hunks[0]
    assert hunk.right == ((1, "one"), (2, "@@ -9,9 +9,9 @@"), (3, "two"))
    # The left side is the removed lines only; the content line is head
    # text, so it rides the right side alone.
    assert hunk.left == ()
    assert (hunk.new.start, hunk.new.end) == (1, 3)
    result = place(LineRange("patchy.txt", 2, 2), "@@ -9,9 +9,9 @@", files)
    assert result == InlinePosition("patchy.txt", Side.RIGHT, 2, 2)


def test_a_header_after_a_complete_hunk_is_still_a_header():
    """The discriminator's other side: a hunk that consumed its declared
    counts is over, and the `@@` line that follows opens the next one --
    the ordinary multi-hunk shape every other test here already walks."""
    files = parse(
        "diff --git a/seq.txt b/seq.txt\n--- a/seq.txt\n+++ b/seq.txt\n"
        "@@ -1,1 +1,1 @@\n one\n@@ -5,1 +5,1 @@\n-five\n+five!\n"
    )
    assert len(files[0].hunks) == 2
    assert files[0].hunks[1].left == ((5, "five"),)
    assert files[0].hunks[1].right == ((5, "five!"),)


# ------------------------------------------------- the carried anchor


def test_a_carried_findings_verified_location_anchors_when_in_a_hunk():
    """A finding whose draft line quotes no code -- a carried finding's
    (#702) -- anchors at the location its carry-forward verified against
    this head, when that location sits inside a hunk."""
    result = place_at(LineRange(CALC, 2, 2), FILES)
    assert result == InlinePosition(CALC, Side.RIGHT, 2, 2)


def test_a_carried_findings_location_outside_the_hunks_falls_back():
    result = place_at(LineRange(CALC, 9, 9), FILES)
    assert result == NotPlaceable(NOT_IN_HUNKS)


def test_a_carried_finding_on_a_path_outside_the_diff_is_named():
    result = place_at(LineRange("elsewhere.py", 1, 1), FILES)
    assert result == NotPlaceable(NOT_IN_DIFF)


def test_a_carried_finding_without_a_span_cites_no_line():
    result = place_at(WholeFile(CALC), FILES)
    assert result == NotPlaceable(NO_LINE)


# ------------------------------------------- as the draft writes the quote


def _placed(diff: str, location: str, evidence: str, source: str = "head"):
    """The placement of a finding whose line the real draft writer wrote."""
    from atlas_reviewer.coordinator import _finding_line
    from atlas_reviewer.findings import MintedFinding
    from atlas_reviewer.lens_contract import parse_location
    from atlas_reviewer.service_post import draft_placement

    from .test_attestation import finding

    minted = MintedFinding(
        "L1-F1",
        "tracing-correctness-and-invariants",
        replace(finding(evidence), location=parse_location(location)),
        verified=True,
        source=source,
    )
    line = _finding_line(minted, str).removeprefix("- ")
    where = draft_placement(line, parse(diff))
    return where if isinstance(where, NotPlaceable) else (where.side, str(where))


def _new_file(lines: list[str], sign: str = "+") -> str:
    counts = f"+1,{len(lines)}" if sign == "+" else "+0,0"
    old = "-0,0" if sign == "+" else f"-1,{len(lines)}"
    return (
        "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n"
        f"@@ {old} {counts} @@\n" + "".join(f"{sign}{line}\n" for line in lines)
    )


SPACED = ["import b", "", "b = compute(a)", "", "return b_total(b)", "", "x = 1"]


def test_a_quote_with_a_blank_line_inside_is_placed():
    """Issue #1372: the draft collapses the quote's whitespace, so a blank
    line in the diff made the two texts differ by one space."""
    quote = "\n".join(SPACED[2:5])
    assert _placed(_new_file(SPACED), "m.py:3-5", quote) == (Side.RIGHT, "m.py:3-5")
    # Cited two lines off: the window is found once, not once more with the
    # blank line before or after it.
    assert _placed(_new_file(SPACED), "m.py:1-3", quote) == (Side.RIGHT, "m.py:3-5")
    assert _placed(_new_file(SPACED, "-"), "m.py:3-5", quote) == (
        Side.LEFT,
        "m.py:3-5",
    )


def test_a_spaced_quote_that_sits_in_two_places_is_still_ambiguous():
    twice = [*SPACED[2:5], "", *SPACED[2:5]]
    quote = "\n".join(SPACED[2:5])
    assert _placed(_new_file(twice, "-"), "m.py:1-3", quote) == NotPlaceable(AMBIGUOUS)
    near = _new_file(["", "", *twice, ""])
    # Lines 3-5 and 7-9 are equally far from a citation at line 5.
    assert _placed(near, "m.py:5-7", quote) == NotPlaceable(AMBIGUOUS)


LONG = [
    f"    total_{n} = compute_the_value_of_a_line_that_is_long({n})" for n in range(25)
]
LONG[7] = ""


def test_a_quote_the_draft_cut_is_placed_at_its_cited_range():
    quote = "\n".join(LONG)
    assert len(quote) > EVIDENCE_CHARS
    assert _placed(_new_file(LONG), "m.py:1-25", quote) == (Side.RIGHT, "m.py:1-25")
    assert _placed(_new_file(LONG, "-"), "m.py:1-25", quote) == (
        Side.LEFT,
        "m.py:1-25",
    )


def test_a_cut_quote_of_removed_lines_stays_on_the_removed_side():
    """Only the last line changed, after the part of the quote the draft
    keeps, so the old text and the new one start alike. The review verified
    the quote against the removed lines, and the line's tag says so."""
    from atlas_reviewer.quotes import QuoteSource

    new = [*LONG[:-1], "    total_24 = 0"]
    diff = (
        "diff --git a/m.py b/m.py\n--- a/m.py\n+++ b/m.py\n@@ -1,25 +1,25 @@\n"
        + "".join(f"-{line}\n" for line in LONG)
        + "".join(f"+{line}\n" for line in new)
    )
    removed = _placed(diff, "m.py:1-25", "\n".join(LONG), QuoteSource.REMOVED.value)
    assert removed == (Side.LEFT, "m.py:1-25")
    assert _placed(diff, "m.py:1-25", "\n".join(new)) == (Side.RIGHT, "m.py:1-25")


def test_a_cut_quote_is_not_placed_on_a_guess():
    quote = "\n".join(LONG)
    # The kept part does not match.
    wrong = _placed(_new_file(LONG), "m.py:1-25", quote.replace("total_3 ", "tota1_3 "))
    assert wrong == NotPlaceable(NOT_IN_HUNKS)
    # It matches, but what was cut is not there: the cited lines are fewer.
    assert _placed(_new_file(LONG), "m.py:1-20", quote) == NotPlaceable(NOT_IN_HUNKS)
    # The same removed lines twice.
    twice = _new_file([*LONG, *LONG], "-")
    assert _placed(twice, "m.py:1-25", quote) == NotPlaceable(AMBIGUOUS)
    # A whole quote that ends in dots is not a cut one.
    dots = ["raise Later  # to do...", "", "return None"]
    assert _placed(_new_file(dots), "m.py:1-1", dots[0]) == (Side.RIGHT, "m.py:1")
