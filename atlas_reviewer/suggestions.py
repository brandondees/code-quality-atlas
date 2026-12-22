# SPDX-License-Identifier: MIT
"""One-click fix suggestions (D1328). Pure.

A lens may attach a `suggestion` to a finding: the replacement text for
exactly the lines the finding cites. GitHub renders a fenced
`suggestion` block in a review comment as a button that commits the
replacement to the pull request's branch, so a wrong one is worse than
none. The controller therefore posts a suggestion only when every check
here passes against the head's own lines, and otherwise leaves it out;
the finding's prose `fix` is always posted either way.

The checks, all against the diff's RIGHT side (the head's text):

- the finding anchored inline on the lines it cited, exactly: a quote
  that drifted or relocated moved the anchor, and a replacement written
  for the cited lines would land on other ones;
- those lines sit whole inside one hunk (the placement guarantees it);
- the replacement is at most `MAX_LINES` lines, and is not the lines it
  replaces;
- indentation is re-based to the file's: a replacement indented one way
  while the cited lines sit another is shifted by the difference;
- no control or format character (bidi override, zero-width mark, bare
  carriage return) other than tab and line feed, and no redacted text;
- Python: if the cited lines compile as a standalone fragment, the
  replacement must too. When the original does not compile alone (a
  piece of a larger statement), the check cannot judge and passes.
"""

from __future__ import annotations

import ast
import re
import textwrap
import unicodedata
from collections.abc import Sequence

from atlas_reviewer.inline import DiffFile, InlinePosition, window_lines
from atlas_reviewer.lens_contract import MAX_SUGGESTION_LINES, LineRange, Location

MAX_LINES = MAX_SUGGESTION_LINES
# Control (Cc) and format (Cf, which holds bidi overrides and zero-width
# marks) characters: invisible in the diff, so never in a commit button.
_HIDDEN = frozenset({"Cc", "Cf"})
# Openers of strings that may span lines (Python triple quotes, JS template
# literals): a replacement that needs re-indenting and holds one is refused.
_MULTILINE_STRING_MARKS = ('"""', "'''", "`")


def _lines(text: str) -> list[str]:
    return text.removesuffix("\n").split("\n")


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _base_indent(lines: Sequence[str]) -> str | None:
    """The shortest indentation of the non-blank lines, or None when it
    is not a prefix of every one of them (mixed tabs and spaces)."""
    indents = [_indent(line) for line in lines if line.strip()]
    if not indents:
        return None
    shortest = min(indents, key=len)
    return shortest if all(i.startswith(shortest) for i in indents) else None


def rebase_indent(replacement: Sequence[str], original: Sequence[str]) -> list[str]:
    """The replacement shifted so its base indentation is the cited
    lines'. Unchanged when either base is unreadable."""
    want = _base_indent(original)
    have = _base_indent(replacement)
    if want is None or have is None or want == have:
        return list(replacement)
    return [
        want + line[len(have) :] if line.startswith(have) else line
        for line in replacement
    ]


def _compiles(lines: Sequence[str]) -> bool:
    try:
        ast.parse(textwrap.dedent("\n".join(lines)) + "\n")
    except (SyntaxError, ValueError):
        return False
    return True


def _python_ok(original: Sequence[str], replacement: Sequence[str]) -> bool:
    return not _compiles(original) or _compiles(replacement)


def checked_replacement(
    suggestion: str,
    cited: Location,
    position: InlinePosition,
    files: Sequence[DiffFile],
) -> list[str] | None:
    """The replacement's lines after every check, or None when any fails."""
    suggestion = suggestion.replace("\r\n", "\n")
    if not suggestion.strip() or not isinstance(cited, LineRange):
        return None
    if any(c not in "\t\n" and unicodedata.category(c) in _HIDDEN for c in suggestion):
        return None
    if (cited.path, cited.start, cited.end) != (
        position.path,
        position.start,
        position.end,
    ):
        return None
    original = window_lines(files, position)
    if original is None:
        return None
    lines = _lines(suggestion)
    if (
        len(lines) > 1
        and _base_indent(lines) != _base_indent(original)
        and (
            any(mark in suggestion for mark in _MULTILINE_STRING_MARKS)
            or any(line.endswith("\\") for line in lines)
        )
    ):
        # Shifting the lines would also shift the inside of a multi-line
        # string literal, changing its value; decline rather than guess.
        return None
    replacement = rebase_indent(lines, original)
    if len(replacement) > MAX_LINES or replacement == list(original):
        return None
    if position.path.endswith(".py") and not _python_ok(original, replacement):
        return None
    return replacement


def suggestion_block(replacement: Sequence[str]) -> str:
    """The GitHub suggestion fence around checked lines. The fence is
    one backtick longer than any run inside the replacement, so the
    replacement cannot close it."""
    longest = max(
        (len(run) for line in replacement for run in re.findall(r"`+", line)),
        default=0,
    )
    fence = "`" * max(3, longest + 1)
    return f"{fence}suggestion\n" + "\n".join(replacement) + f"\n{fence}"
