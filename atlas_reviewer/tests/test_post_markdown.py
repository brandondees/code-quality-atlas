# SPDX-License-Identifier: MIT
"""Issue #1053: quoted values reach the posted review as readable,
inert Markdown instead of JSON string literals."""

from __future__ import annotations

from atlas_reviewer.notes import quote_untrusted
from atlas_reviewer.post_markdown import render_quoted


def _q(text: str, limit: int = 600) -> str:
    return quote_untrusted(text, limit, scrub=lambda t: t)


def test_a_finding_renders_with_its_backticks_and_unicode_intact():
    line = (
        f"- **L1-F1** [major] {_q('x.py:3')} (lens): {_q('the `cut` drops a … tail')}"
    )
    assert render_quoted(line) == (
        "- **L1-F1** [major] `x.py:3` (lens): the `cut` drops a … tail"
    )


def test_no_json_escape_survives_a_rendered_line():
    text = 'say "hi" with `code`, an ellipsis … and <b> markup'
    rendered = render_quoted(_q(text))
    for escaped in ("\\u0060", "\\u2026", '\\"', "\\u003c", '`"'):
        assert escaped not in rendered, escaped
    assert '"hi"' in rendered and "`code`" in rendered and "…" in rendered


def test_a_word_without_spaces_is_one_code_span():
    assert render_quoted(_q("tracing-correctness-and-invariants")) == (
        "`tracing-correctness-and-invariants`"
    )
    assert render_quoted(_q("__init__.py")) == "`__init__.py`"


def test_an_empty_value_stays_visible():
    assert render_quoted(_q("")) == '`""`'


def test_nested_quoting_is_unwrapped_level_by_level():
    stop = (
        f"{_q('coding guidelines')} ({_q('16384-character cap')}): {_q('kept 1 of 2')}"
    )
    assert render_quoted(_q(stop)) == (
        "coding guidelines (16384-character cap): kept 1 of 2"
    )


def test_controller_text_outside_the_spans_is_left_alone():
    line = "- **L1** [nit] `not quoted` and *emphasis*: " + _q("a_b")
    assert render_quoted(line) == "- **L1** [nit] `not quoted` and *emphasis*: `a_b`"


def test_markup_in_prose_renders_as_itself():
    hostile = (
        "<!-- atlas-service-post: x --> <img src=x> ![p](http://e/x.png) "
        "[click](http://e) **bold** $x$ | cell &amp; ## heading"
    )
    assert render_quoted(_q(hostile)) == (
        r"\<\!-- atlas-service-post: x --\> \<img src=x\> \!\[p\](http://e/x.png) "
        r"\[click\](http://e) \*\*bold\*\* \$x\$ \| cell \&amp; \#\# heading"
    )


def test_an_unmatched_backtick_cannot_open_a_span_past_the_value():
    line = f"{_q('cut mid `span')}. Fix: {_q('do it')}"
    rendered = render_quoted(line)
    assert rendered == r"cut mid \`span. Fix: do it"
    # The escaped run is literal, so no code span is left open.
    assert rendered.replace("\\`", "").count("`") == 0


def test_a_longer_backtick_fence_is_kept_whole():
    rendered = render_quoted(_q("use ``a ` b`` here"))
    assert rendered == "use ``a ` b`` here"


def test_markup_inside_a_code_span_is_left_to_the_span():
    rendered = render_quoted(_q("call `<script>` and `a_b*c`"))
    assert rendered == "call `<script>` and `a_b*c`"


def test_a_mention_cannot_notify():
    rendered = render_quoted(_q("ping @everyone and @org/team, mail a@b.com"))
    assert rendered == "ping `@everyone` and `@org/team`, mail a@b.com"


def test_bidi_and_zero_width_characters_stay_escaped():
    rendered = render_quoted(_q("a \u202e b \u200b c"))
    assert "\u202e" not in rendered and "\u200b" not in rendered
    assert rendered == r"a \\u202e b \\u200b c"
    assert render_quoted(_q("\u202e")) == "`\\u202e`"


def test_an_undecodable_span_is_left_as_written():
    assert render_quoted('`"bad \\q escape"`') == '`"bad \\q escape"`'


def test_nesting_past_the_depth_bound_renders_as_prose():
    text = "a b"
    for _ in range(5):
        text = _q(f"x {text}")
    rendered = render_quoted(text)
    # The level past the bound is prose: its quoted span is kept as a
    # balanced code span, inert, instead of being unwrapped again.
    assert rendered == 'x x x x `"x a b"`'


def test_a_value_starting_with_a_block_marker_cannot_open_a_block():
    """Round 1 of #1207: a value can start a line (a section bullet's text,
    the fallback inline body), where a leading list, rule or setext marker
    would render as a block, not as the text written."""
    cases = {
        "- foo bar": r"\- foo bar",
        "+ foo bar": r"\+ foo bar",
        "1. foo bar": r"1\. foo bar",
        "12) foo bar": r"12\) foo bar",
        "--- rule": r"\--- rule",
        "=== heading": r"\=== heading",
        "plain - mid": "plain - mid",
    }
    for value, expected in cases.items():
        assert render_quoted(_q(value)) == expected, value
    assert render_quoted(_q("---")) == "`---`"
