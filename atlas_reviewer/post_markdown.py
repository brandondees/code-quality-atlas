# SPDX-License-Identifier: MIT
"""Quoted values rendered as inert Markdown for the posted review. Pure.

The controller writes every untrusted value -- a model-authored finding,
fix or evidence, a path, a lens name, runner text -- through
`notes.quote_untrusted`: one JSON string literal inside a code span. That
form is right for the draft and for the notes a model reads, where a
quoted value must never read as a sentence of the controller's own. On
GitHub it is unreadable: the backticks a finding uses for code surface as
``\\u0060``, an ellipsis as ``\\u2026`` and nested quotes as ``\\\\\"``
(issue #1053).

`render_quoted` rewrites each such span in a line into Markdown that
renders the value as written and still cannot act as markup:

- A value with no whitespace and no backtick (a path, a lens name, an
  id) becomes a plain code span.
- Any other value is prose: its own balanced backtick code spans are kept,
  so the code a finding names renders as code; an unmatched backtick run
  is escaped, so it cannot open a span that swallows the controller text
  after it; every other character Markdown gives a meaning to (emphasis,
  links and images, HTML, entities, math, tables, headings) is
  backslash-escaped, so it renders as itself, as is a list, rule or
  setext marker the value starts with, since a value can start a line; and an ``@name`` is put in a
  code span, so a quoted value cannot notify anyone.
- A control or invisible format character (a bidirectional override, a
  zero-width character) keeps its ``\\uXXXX`` escape, so it cannot reorder
  or hide what the post shows.
- A quoted value whose text is itself built from quoted values (a limit
  stop's source, limit and detail) is unwrapped level by level, each level
  rendered by the same rules.

Text outside the spans is the controller's own and is left as it is. The
quoting keeps whitespace collapsed to single spaces, so a rendered value
is still one line and cannot start a block.
"""

from __future__ import annotations

import json
import re
import unicodedata

# One `quote_untrusted` span: a backtick, a JSON string literal, a
# backtick. The literal cannot hold a raw backtick (the quoting escapes it
# as \u0060), so the span's end is unambiguous.
QUOTED_SPAN = re.compile(r'`("(?:[^"\\`\n]|\\.)*")`')
BACKTICK_RUN = re.compile(r"`+")
# A GitHub @-mention: a user, or an org/team, not the middle of an email.
MENTION = re.compile(r"(?<![\w.@`])@[A-Za-z0-9][A-Za-z0-9-]*(?:/[A-Za-z0-9_.-]+)?")
# Every ASCII character outside a code span that can start or close
# Markdown or GitHub-flavored markup when it appears mid-line.
MARKUP_CHARS = re.compile(r"([\\*_~\[\]<>!#|&$])")
MAX_DEPTH = 4
# A block marker at the start of a value: a value can start a line (a
# section bullet's text, an inline comment's whole body), where `- x`,
# `+ x`, `1. x`, `1) x`, `---` or `===` would open a list, a rule or a
# heading. `#` and `>` are already in MARKUP_CHARS.
LEADING_BLOCK = re.compile(r"^(?:([-+=])|(\d+)([.)]))")
# Control, format (bidirectional overrides, zero-width characters),
# separator, private-use and surrogate code points: decoded raw they could
# reorder or hide what the post displays, so they stay escaped.
HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs", "Zl", "Zp"})


def render_quoted(line: str) -> str:
    """`line` with each quoted span replaced by its value as inert
    Markdown. A span whose literal does not decode is left as it was."""
    return _rewrite(line, 0)


def _rewrite(text: str, depth: int) -> str:
    def one(match: re.Match[str]) -> str:
        try:
            value = json.loads(match.group(1))
        except ValueError:
            return match.group(0)
        if not isinstance(value, str):  # pragma: no cover - a string literal
            return match.group(0)
        return _value(value, depth + 1)

    return QUOTED_SPAN.sub(one, text)


def _value(value: str, depth: int) -> str:
    value = "".join(_visible(c) for c in value)
    if not value:
        return '`""`'
    if not any(c.isspace() or c == "`" for c in value):
        return _code(value)
    return _unblock(_rendered(value, depth))


def _unblock(text: str) -> str:
    return LEADING_BLOCK.sub(
        lambda m: f"\\{m.group(1)}" if m.group(1) else f"{m.group(2)}\\{m.group(3)}",
        text,
        count=1,
    )


def _rendered(value: str, depth: int) -> str:
    if depth >= MAX_DEPTH:
        return _prose(value)
    parts: list[str] = []
    end = 0
    for match in QUOTED_SPAN.finditer(value):
        parts.append(_prose(value[end : match.start()]))
        parts.append(_rewrite(match.group(0), depth))
        end = match.end()
    parts.append(_prose(value[end:]))
    return "".join(parts)


def _visible(char: str) -> str:
    if unicodedata.category(char) not in HIDDEN_CATEGORIES:
        return char
    code = ord(char)
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"


def _prose(text: str) -> str:
    """Untrusted text as Markdown that renders as itself, apart from its
    own balanced code spans, which render as code."""
    out: list[str] = []
    pos = 0
    while pos < len(text):
        run = BACKTICK_RUN.search(text, pos)
        if run is None:
            out.append(_plain(text[pos:]))
            break
        out.append(_plain(text[pos : run.start()]))
        close = _closing_run(text, run.end(), len(run.group(0)))
        if close is None:
            out.append("\\`" * len(run.group(0)))
            pos = run.end()
        else:
            out.append(text[run.start() : close])
            pos = close
    return "".join(out)


def _closing_run(text: str, start: int, width: int) -> int | None:
    """The end of the first backtick run after `start` exactly `width`
    long -- the CommonMark rule for what closes a code span -- or None."""
    for run in BACKTICK_RUN.finditer(text, start):
        if len(run.group(0)) == width:
            return run.end()
    return None


def _plain(text: str) -> str:
    pieces: list[str] = []
    end = 0
    for match in MENTION.finditer(text):
        pieces.append(MARKUP_CHARS.sub(r"\\\1", text[end : match.start()]))
        pieces.append(_code(match.group(0)))
        end = match.end()
    pieces.append(MARKUP_CHARS.sub(r"\\\1", text[end:]))
    return "".join(pieces)


def _code(text: str) -> str:
    """`text` (no backtick in it) as one code span."""
    return f"`{text}`"
