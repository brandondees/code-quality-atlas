# SPDX-License-Identifier: MIT
"""One-click fix suggestions (D1328): the checks that decide whether a
lens's replacement text is posted as a GitHub suggestion block."""

import json

from atlas_reviewer.inline import InlinePosition, Side, parse_hunks, window_lines
from atlas_reviewer.lens_contract import LineRange, parse_reply, suggestion_from
from atlas_reviewer.suggestions import (
    checked_replacement,
    rebase_indent,
    suggestion_block,
)

DIFF = """\
diff --git a/calc.py b/calc.py
--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,4 @@
 def total(xs):
-    return sum(xs)
+    cleaned = [round(x, 2) for x in xs]
+    if cleaned:
+        return sum(cleaned)
diff --git a/notes.md b/notes.md
--- a/notes.md
+++ b/notes.md
@@ -1 +1,2 @@
 # Notes
+use ``` fences
"""
FILES = parse_hunks(DIFF)


def _pos(path: str, start: int, end: int, side: Side = Side.RIGHT) -> InlinePosition:
    return InlinePosition(path, side, start, end)


def _check(suggestion, start=2, end=2, path="calc.py", cited=None, side=Side.RIGHT):
    position = _pos(path, start, end, side)
    where = cited or LineRange(path, start, end)
    return checked_replacement(suggestion, where, position, FILES)


def test_window_lines_reads_the_heads_text():
    assert window_lines(FILES, _pos("calc.py", 2, 3)) == (
        "    cleaned = [round(x, 2) for x in xs]",
        "    if cleaned:",
    )
    assert window_lines(FILES, _pos("calc.py", 2, 2, Side.LEFT)) is None
    assert window_lines(FILES, _pos("nope.py", 1, 1)) is None
    assert window_lines(FILES, _pos("calc.py", 2, 9)) is None


def test_a_good_replacement_passes_unchanged():
    assert _check("    cleaned = [round(x, 4) for x in xs]") == [
        "    cleaned = [round(x, 4) for x in xs]"
    ]


def test_the_replacement_is_reindented_to_the_file():
    assert _check("cleaned = [round(x, 4) for x in xs]") == [
        "    cleaned = [round(x, 4) for x in xs]"
    ]
    assert rebase_indent(["        a", "          b"], ["  x"]) == ["  a", "    b"]
    # An unreadable base (mixed tabs and spaces, all blank) is left alone.
    assert rebase_indent(["\ta", "  b"], ["  x"]) == ["\ta", "  b"]
    assert rebase_indent([""], ["  x"]) == [""]


def test_a_no_op_an_empty_or_oversized_replacement_is_refused():
    assert _check("    cleaned = [round(x, 2) for x in xs]") is None
    assert _check("cleaned = [round(x, 2) for x in xs]") is None  # same once indented
    assert _check("  \n") is None
    assert _check("\n".join(f"    x{i} = {i}" for i in range(11))) is None
    assert _check("\n".join(f"    x{i} = {i}" for i in range(10))) is not None


def test_a_moved_anchor_or_other_side_is_refused():
    # The finding's location says 2-3 but it anchored at 2: the lens
    # wrote the replacement for two lines.
    assert _check("    cleaned = []", cited=LineRange("calc.py", 2, 3)) is None
    assert _check("    cleaned = []", cited=LineRange("other.py", 2, 2)) is None
    assert _check("    cleaned = []", side=Side.LEFT) is None
    assert checked_replacement("x", WHOLE, _pos("calc.py", 2, 2), FILES) is None


WHOLE = __import__("atlas_reviewer.lens_contract", fromlist=["WholeFile"]).WholeFile(
    "calc.py"
)


def test_python_replacement_must_still_parse_when_the_original_does():
    assert _check("    cleaned = [round(x, 2) for x in xs", 2, 2) is None  # unbalanced
    # Line 3 (`if cleaned:`) alone is not a statement, so the check
    # cannot judge it and lets the replacement through.
    assert _check("    if xs:", 3, 3) == ["    if xs:"]
    # A non-Python file is not parsed.
    assert _check("use ``` fences, then more", 2, 2, "notes.md") == [
        "use ``` fences, then more"
    ]


def test_the_fence_outgrows_backticks_inside_the_replacement():
    assert suggestion_block(["a = 1"]) == "```suggestion\na = 1\n```"
    block = suggestion_block(["x ```y``` z"])
    assert block.startswith("````suggestion\n") and block.endswith("\n````")


def test_the_contract_keeps_a_usable_suggestion_and_drops_the_rest():
    assert suggestion_from("    x = 1\n") == "    x = 1\n"
    assert suggestion_from("   ") == ""
    assert suggestion_from(3) == ""
    assert suggestion_from("x\n" * 11) == ""
    assert suggestion_from("x" * 2001) == ""
    assert suggestion_from("x\n" * 10) != ""


def test_a_reply_with_a_suggestion_parses_and_a_bad_one_costs_only_the_offer():
    def reply(suggestion):
        finding = {
            "location": "calc.py:2",
            "evidence": "cleaned = []",
            "severity": "minor",
            "valence": "defect",
            "route": "eng",
            "attribution": "introduced",
            "finding": "f",
            "fix": "g",
            "suggestion": suggestion,
        }
        return json.dumps({"lens": "l", "body_sha256": "0" * 64, "findings": [finding]})

    assert parse_reply(reply("    y = 2")).findings[0].suggestion == "    y = 2"
    assert parse_reply(reply(["not", "text"])).findings[0].suggestion == ""


def test_the_cli_sets_the_switch_from_the_repo_config():
    from types import SimpleNamespace

    from atlas_reviewer.cli import _suggestions
    from atlas_reviewer.lens_loop import AgenticLimits
    from atlas_reviewer.repo_config import ModelTierRead

    def config(value):
        return SimpleNamespace(model_tier=ModelTierRead(suggestions=value))

    limits = AgenticLimits()
    assert _suggestions(limits, config(True)).suggest_fixes is True
    assert _suggestions(limits, config(False)).suggest_fixes is False
    assert _suggestions(limits, config(None)).suggest_fixes is False


def test_hidden_characters_and_bare_returns_are_refused():
    assert _check("    cleaned = 'a\u202eb'") is None  # bidi override
    assert _check("    cleaned = 'a\u200bb'") is None  # zero-width space
    assert _check("    a = 1\r    b = 2") is None  # bare carriage return
    assert _check("    cleaned = 1\r\n") == ["    cleaned = 1"]  # CRLF is a newline
    assert _check("\tcleaned = 1") is not None  # tab is fine


def test_a_redacted_replacement_is_left_out_not_rewritten():
    from atlas_reviewer.notes import quote_code

    assert quote_code("token = x", 100, scrub=lambda t: t) != "``"
    assert quote_code("token = x", 100, scrub=lambda t: t.replace("x", "[R]")) == "``"


def test_a_reindent_never_reaches_inside_a_multiline_string():
    """Rebasing the indent would change the string's value, so the
    suggestion is declined; at the file's own indent it passes."""
    text = 'message = """hello\nworld\n"""'
    assert _check(text) is None  # the cited line is indented four spaces
    aligned = '    message = """hello\n    world\n    """'
    assert _check(aligned) == aligned.split("\n")


def test_a_multiline_suggestion_survives_the_ledger_round_trip():
    """The first review reads each lens result back from the ledger, so a
    dropped field would mean no suggestion ever reaches the draft. Older
    records without the key load with an empty one."""
    from atlas_reviewer.attestation import CheckedFinding, _checked_from, _checked_json
    from atlas_reviewer.lens_contract import (
        Attribution,
        Finding,
        Route,
        Severity,
        Valence,
    )
    from atlas_reviewer.quotes import QuoteSource

    finding = Finding(
        LineRange("a.py", 2, 3),
        Severity.MINOR,
        Valence.DEFECT,
        Route.ENG,
        Attribution.INTRODUCED,
        "f",
        "g",
        "x = 1",
        suggestion="    a = 1\n    b = 2",
    )
    data = _checked_json(CheckedFinding(finding, QuoteSource.HEAD), lambda t: t)
    assert _checked_from(data).finding.suggestion == "    a = 1\n    b = 2"
    del data["suggestion"]
    assert _checked_from(data).finding.suggestion == ""


def test_a_backslash_continued_string_is_not_reindented_either():
    """A line ending in a backslash can continue a string literal, so the
    next line's leading spaces may be string content."""
    assert _check('message = "hello\\\nworld"') is None
    aligned = '    message = "hello\\\n    world"'
    assert _check(aligned) == aligned.split("\n")


def _minted(suggestion):
    from atlas_reviewer.coordinator import MintedFinding
    from atlas_reviewer.lens_contract import (
        Attribution,
        Finding,
        Route,
        Severity,
        Valence,
    )

    return MintedFinding(
        "L1-F1",
        "lens",
        Finding(
            LineRange("a.py", 2, 2),
            Severity.MINOR,
            Valence.DEFECT,
            Route.ENG,
            Attribution.INTRODUCED,
            "f",
            "g",
            "x = 1",
            suggestion=suggestion,
        ),
        True,
        "head",
    )


def test_the_draft_renders_a_suggestion_only_when_the_switch_is_on():
    """The one gate every reply path passes: a finding from a lens reply,
    a re-assessment or a reused result alike carries no suggestion into
    the draft unless the repo asked for them."""
    from atlas_reviewer.coordinator import _finding_line

    def render(suggest):
        return _finding_line(_minted("    y = 2"), lambda t: t, None, suggest)

    assert ". Suggestion: " not in render(False)
    assert ". Suggestion: " in render(True)


def test_the_ledger_stores_a_suggestion_only_when_the_scrub_leaves_it_alone():
    from atlas_reviewer.attestation import CheckedFinding, _checked_json
    from atlas_reviewer.quotes import QuoteSource

    checked = CheckedFinding(_minted("pw = 'hunter2'").finding, QuoteSource.HEAD)
    kept = _checked_json(checked, lambda t: t)
    assert kept["suggestion"] == "pw = 'hunter2'"
    redacted = _checked_json(checked, lambda t: t.replace("hunter2", "[R]"))
    assert redacted["suggestion"] == ""
