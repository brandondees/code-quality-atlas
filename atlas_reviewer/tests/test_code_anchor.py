# SPDX-License-Identifier: MIT
from atlas_reviewer import code_anchor
from atlas_reviewer.code_anchor import Scope, anchor_at, mentions, names_in

SRC = """\
import os


class Board:
    def enqueue(self, job):
        for other in self.jobs:
            if other.pr != job.pr:
                continue
        return os.getcwd()


def top(x):
    return x + 1
"""


def test_a_line_in_a_method_names_the_method_then_the_class():
    a = anchor_at("a.py", SRC, 7)
    assert a.enclosing == (
        Scope("function", "enqueue", 5, 9),
        Scope("class", "Board", 4, 9),
    )
    assert a.qualified_name == "Board.enqueue"
    assert set(a.identifiers) == {"other", "pr", "job"}


def test_a_module_level_line_has_no_scope():
    a = anchor_at("a.py", SRC, 1)
    assert a.enclosing == () and a.supported and a.parsed


def test_an_unparsed_or_unknown_file_is_not_guessed():
    assert not anchor_at("a.rs", "fn main() {}", 1).supported
    broken = anchor_at("a.py", "def (:\n", 1)
    assert broken.supported and not broken.parsed and broken.enclosing == ()
    assert not anchor_at("a.py", SRC, 99).parsed


def test_mentions_returns_the_symbols_the_line_or_scope_has():
    a = anchor_at("a.py", SRC, 7)
    assert mentions(a, ("job", "Board.enqueue", "missing")) == ("job", "Board.enqueue")
    assert mentions(a, ("missing",)) == ()


def test_mentions_proves_nothing_where_it_cannot_parse():
    a = anchor_at("a.rs", "x", 1)
    assert mentions(a, ("anything",)) == ("anything",)


def test_another_language_plugs_in_through_a_backend(monkeypatch):
    monkeypatch.setattr(code_anchor, "_BACKENDS", dict(code_anchor._BACKENDS))
    code_anchor.register_backend(
        (".go",), lambda text, line: ((Scope("function", "Run", 1, 3),), ("ctx",))
    )
    a = anchor_at("x.go", "func Run(ctx) {\n}\n", 2)
    assert a.qualified_name == "Run" and a.identifiers == ("ctx",)


def test_names_in_keeps_order_and_drops_repeats():
    assert names_in("a.b(a, c)") == ("a", "b", "c")
