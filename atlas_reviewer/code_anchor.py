# SPDX-License-Identifier: MIT
"""Where a cited line sits in the code: the scopes that enclose it and the
names on it. Pure; reads only the text it is given.

One question, asked of any language: "for this file and line, which
function or class holds it, and which identifiers does the line use?" The
quote gate (`quotes.py`) proves a quote is at a line; this says what the
line is, so a caller can check that a finding is about the code it cites
(does the line or its scope mention the symbols the finding names) or ask
a premise ("is this name defined here", "which scope is this").

A backend answers for the file extensions it parses. Python is parsed with
the standard library's `ast`, so it needs no install. Another language is
added with `register_backend`, e.g. a tree-sitter one in a Sprite image
that carries the grammar; a file no backend parses returns an `Anchor`
with `supported=False` and nothing else, never a guess.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class Scope:
    """A function, method or class: its kind, name and 1-based line span."""

    kind: str
    name: str
    start: int
    end: int


@dataclass(frozen=True)
class Anchor:
    path: str
    line: int
    supported: bool
    # Innermost first. Empty at module level.
    enclosing: tuple[Scope, ...] = ()
    # Distinct identifiers on the line, in order of first appearance.
    identifiers: tuple[str, ...] = ()
    # False when the file did not parse (a partial edit, a template).
    parsed: bool = True

    @property
    def qualified_name(self) -> str:
        """`Class.method`-style name of the scope chain, outermost first."""
        return ".".join(s.name for s in reversed(self.enclosing))


Backend = Callable[[str, int], tuple[tuple[Scope, ...], tuple[str, ...]] | None]

_BACKENDS: dict[str, Backend] = {}


def register_backend(extensions: tuple[str, ...], backend: Backend) -> None:
    """Parse files with these extensions (lowercase, with the dot) using
    `backend(text, line)`, which returns (enclosing scopes innermost first,
    identifiers on the line) or None when the text does not parse."""
    for extension in extensions:
        _BACKENDS[extension] = backend


def anchor_at(path: str, text: str, line: int) -> Anchor:
    backend = _BACKENDS.get(PurePosixPath(path).suffix.lower())
    if backend is None:
        return Anchor(path, line, supported=False)
    lines = text.split("\n")
    if not 1 <= line <= len(lines):
        return Anchor(path, line, supported=True, parsed=False)
    found = backend(text, line)
    if found is None:
        return Anchor(path, line, supported=True, parsed=False)
    enclosing, identifiers = found
    return Anchor(path, line, True, enclosing, identifiers)


def names_in(text: str) -> tuple[str, ...]:
    """Distinct identifier-shaped words of `text`, in order."""
    return tuple(dict.fromkeys(_NAME.findall(text)))


def mentions(anchor: Anchor, symbols: tuple[str, ...]) -> tuple[str, ...]:
    """The symbols (bare or dotted names such as `Board.enqueue`) that the
    anchor's line uses or its enclosing scopes are named. A caller that
    finds none of a finding's symbols can treat the citation as suspect;
    an empty `symbols` or an unsupported file proves nothing, so it
    returns the symbols unchanged."""
    if not anchor.supported or not anchor.parsed or not symbols:
        return symbols
    known = set(anchor.identifiers) | {s.name for s in anchor.enclosing}
    known.add(anchor.qualified_name)
    return tuple(s for s in symbols if s in known or s.split(".")[-1] in known)


def _python(text: str, line: int) -> tuple[tuple[Scope, ...], tuple[str, ...]] | None:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    scopes: list[Scope] = []
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            end = node.end_lineno or node.lineno
            if node.lineno <= line <= end:
                kind = "class" if isinstance(node, ast.ClassDef) else "function"
                scopes.append(Scope(kind, node.name, node.lineno, end))
        if getattr(node, "lineno", None) == line:
            if isinstance(node, ast.Name):
                names.append(node.id)
            elif isinstance(node, ast.Attribute):
                names.append(node.attr)
            elif isinstance(node, ast.arg):
                names.append(node.arg)
            elif isinstance(
                node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
            ):
                names.append(node.name)
    scopes.sort(key=lambda s: s.end - s.start)
    return tuple(scopes), tuple(dict.fromkeys(names))


register_backend((".py", ".pyi"), _python)
