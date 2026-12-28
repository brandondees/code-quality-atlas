# SPDX-License-Identifier: MIT
"""The diff link map (`touch_map`): parsing, symbols, ranking, the block."""

from __future__ import annotations

import pytest

from atlas_reviewer import touch_map
from atlas_reviewer.prompt import RepoText
from atlas_reviewer.source_archive import DEFAULT_UNPACK
from atlas_reviewer.tests.helpers import source_tarball
from atlas_reviewer.touch_map import (
    TOUCH_MAP_LABEL,
    TOUCH_MAP_SOURCE,
    TouchMap,
    added_lines,
    build,
    changed_symbols,
    enabled,
    removed_symbols,
    render,
    touch_map_block,
)


def _tarball(files: dict[str, str | bytes]) -> bytes:
    return source_tarball(
        {p: b.encode() if isinstance(b, str) else b for p, b in files.items()},
        "owner-repo-abc1234",
    )


def _diff(path: str, hunks: str) -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n{hunks}"


PRICING = (
    "RATE = 3\n"
    "\n"
    "\n"
    "def line_total(price, quantity):\n"
    "    gross = price * quantity\n"
    "    return gross - gross * RATE // 100\n"
)
PRICING_DIFF = _diff(
    "pricing.py",
    "@@ -1,5 +1,6 @@\n"
    "-RATE = 2\n"
    "+RATE = 3\n"
    " \n"
    " \n"
    " def line_total(price, quantity):\n"
    "-    return price * quantity\n"
    "+    gross = price * quantity\n"
    "+    return gross - gross * RATE // 100\n",
)


# ------------------------------------------------------------ added lines


def test_added_lines_count_head_side_numbers_across_hunks():
    diff = _diff(
        "a.py",
        "@@ -1,3 +1,3 @@\n one\n-two\n+TWO\n three\n"
        "@@ -10,2 +10,3 @@\n ten\n+new\n eleven\n",
    )
    assert added_lines(diff) == {"a.py": frozenset({2, 11})}


def test_a_no_newline_marker_does_not_shift_the_count():
    diff = _diff("a.py", "@@ -1 +1,2 @@\n-x\n\\ No newline at end of file\n+x\n+y\n")
    assert added_lines(diff) == {"a.py": frozenset({1, 2})}


def test_a_deleted_file_has_no_added_lines_and_is_left_out():
    diff = (
        "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n"
        "--- a/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
    )
    assert added_lines(diff) == {}


def test_text_before_any_file_header_is_ignored():
    assert added_lines("+not a diff\n") == {}


# ----------------------------------------------------------- the symbols


def test_a_python_body_edit_names_the_enclosing_function_and_class():
    text = (
        "class Cart:\n"
        "    def total_cents(self):\n"
        "        return 1\n"
        "\n"
        "def untouched_helper():\n"
        "    return 2\n"
    )
    assert changed_symbols("cart.py", text, frozenset({3})) == ("Cart", "total_cents")


def test_a_python_module_assignment_on_an_added_line_is_a_symbol():
    assert changed_symbols("pricing.py", PRICING, frozenset({1})) == ("RATE",)


def test_short_common_and_dunder_names_are_dropped():
    text = "def run():\n    pass\n\ndef __init__():\n    pass\n\ndef ab():\n    pass\n"
    assert changed_symbols("x.py", text, frozenset({1, 2, 4, 5, 7, 8})) == ()


def test_unparseable_python_falls_back_to_definition_lines():
    text = "def broken_thing(:\n    pass\n"
    assert changed_symbols("x.py", text, frozenset({1})) == ("broken_thing",)


def test_other_languages_name_what_their_added_lines_define():
    text = (
        "export async function loadCart(id) {\n"
        "  return fetchCart(id)\n"
        "}\n"
        "func (r *Repo) SaveOrder() error {\n"
        "pub fn parse_line(input: &str) {}\n"
        "const MAX_ITEMS = 20\n"
    )
    names = changed_symbols("x.txt", text, frozenset({1, 2, 4, 5, 6}))
    assert names == ("loadCart", "SaveOrder", "parse_line", "MAX_ITEMS")


def test_definitions_behind_modifiers_and_without_a_keyword_are_read():
    """#1532: Java, Kotlin and C# names, and `const enum`, were missed."""
    for path, line, name in (
        ("A.java", "public class Widget {", "Widget"),
        ("A.java", "    public int computeTotal() {", "computeTotal"),
        (
            "A.java",
            "  protected static Map<String, List<Row>> rowsOf(Id i) {",
            "rowsOf",
        ),
        ("A.java", "  public <T extends Row> T firstOf(List<T> all) {", "firstOf"),
        ("A.java", "public final record Widget(int x) {}", "Widget"),
        ("A.java", "    int computeTotal() {", "computeTotal"),
        ("A.java", "    <T> List<T> rowsOf(Id i);", "rowsOf"),
        ("A.cs", "    public object LoadItem(int id)", "LoadItem"),
        ("A.cs", "    public override async Task<int> LoadAsync(int id)", "LoadAsync"),
        ("A.cs", "    internal string[] Names<T>(int id)", "Names"),
        ("a.kt", "fun computeTotal() {", "computeTotal"),
        ("a.kt", "    override suspend fun loadAll(): Int {", "loadAll"),
        ("a.kt", "data class Widget(x: Int)", "Widget"),
        ("a.kt", "private fun <T> List<T>.secondOf(): T {", "secondOf"),
        ("a.kt", "fun interface Handler {", "Handler"),
        ("a.kt", "enum class Colour {", "Colour"),
        ("a.kt", "object Registry {", "Registry"),
        ("a.kt", "fun <T : Comparable<T>> largestOf(): T {", "largestOf"),
        ("a.kt", "fun MutableList<Pair<Int, Int>>.flattenAll() {", "flattenAll"),
        ("a.kt", "fun <K, V : Map<K, List<K>>> V.keysOf() {", "keysOf"),
        ("A.cs", "public record struct Point(int X);", "Point"),
        ("A.cs", "public sealed record class Person(string N);", "Person"),
        ("A.cs", "public readonly struct Vec2D {", "Vec2D"),
        ("A.cs", "public readonly ref struct Window {", "Window"),
        ("A.java", "  public <T extends Comparable<T>> T maxOf(T a) {", "maxOf"),
        ("a.ts", "export abstract class Widget {", "Widget"),
        ("a.ts", "export const enum Colour {", "Colour"),
        ("a.ts", "export const loadCart = async () => {", "loadCart"),
        ("a.go", "func (r *Repo) FindAll() error {", "FindAll"),
        ("a.rs", "pub(crate) const fn parse_line(input: &str) {", "parse_line"),
    ):
        assert changed_symbols(path, line, frozenset({1})) == (name,), line
        assert removed_symbols(path, (line,)) == (name,), line
    for path, line in (
        ("A.java", "        return computeTotal(a, b);"),
        ("A.java", "    private int total = computeTotal(a);"),
        ("A.java", "    public Widget(int x) {"),
        ("A.java", "    private static Widget(int x) {"),
        ("A.java", "        new Widget(a);"),
        ("A.java", "        else computeTotal(a);"),
        ("A.java", "        throw makeError(a);"),
        ("A.cs", "        await LoadItem(a);"),
        ("A.cs", "        select LoadItem(a);"),
        ("a.ts", "    public int computeTotal() {"),
        ("a.kt", "    companion object {"),
        ("m.py", "    object holding the rows"),
        ("a.go", "fun facts about the parser"),
    ):
        assert changed_symbols(path, line, frozenset({1})) == (), line


def test_lines_past_the_end_of_the_file_are_ignored():
    assert changed_symbols("x.js", "const VALUE_ONE = 1\n", frozenset({5})) == ()


# ----------------------------------------------------------------- the map


def test_a_changed_symbol_links_another_changed_file_and_names_neighbors():
    files = {
        "pricing.py": PRICING,
        "cart.py": "from pricing import line_total\nline_total(1, 2)\n",
        "invoice.py": "from pricing import line_total, RATE\n",
        "notes.md": "line_total rounds down\n",
    }
    diff = PRICING_DIFF + _diff("cart.py", "@@ -1 +1,2 @@\n x\n+line_total(1, 2)\n")
    touch = build(diff, files)
    assert touch.links == (("pricing.py", "cart.py", ("line_total",)),)
    assert touch.neighbors == (
        ("invoice.py", ("RATE", "line_total")),
        ("notes.md", ("line_total",)),
    )


def test_neighbors_rank_by_symbol_count_then_code_before_tests_before_docs():
    files = {
        "pricing.py": PRICING,
        "docs/a.md": "line_total\n",
        "tests/test_b.py": "line_total\n",
        "c.py": "line_total\n",
        "d.py": "line_total RATE\n",
    }
    touch = build(PRICING_DIFF, files)
    assert [path for path, _ in touch.neighbors] == [
        "d.py",
        "c.py",
        "tests/test_b.py",
        "docs/a.md",
    ]


def test_data_files_and_fixtures_are_neither_owners_nor_users():
    files = {
        "pricing.py": PRICING,
        "fixtures/cart.py": "line_total\n",
        "recorded.json": '{"line_total": 1}\n',
        "app/vendor/lib.py": "line_total\n",
    }
    assert build(PRICING_DIFF, files).neighbors == ()


def test_symbols_a_test_file_or_a_private_python_name_changes_are_not_searched():
    files = {
        "tests/test_cart.py": "def make_cart():\n    return 1\n",
        "lib.py": "def _private_helper():\n    return 1\n",
        "conftest_user.py": "make_cart() _private_helper()\n",
    }
    diff = _diff(
        "tests/test_cart.py",
        "@@ -1,2 +1,2 @@\n def make_cart():\n-    x\n+    return 1\n",
    ) + _diff(
        "lib.py", "@@ -1,2 +1,2 @@\n def _private_helper():\n-    x\n+    return 1\n"
    )
    assert build(diff, files) == TouchMap((), ())


def test_a_name_used_in_too_many_files_is_dropped(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_USERS", 2)
    files = {"pricing.py": PRICING, **{f"m{i}.py": "line_total\n" for i in range(3)}}
    assert build(PRICING_DIFF, files).neighbors == ()


def test_neighbors_are_capped_and_symbols_past_the_cap_are_counted(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_NEIGHBORS", 1)
    monkeypatch.setattr(touch_map, "MAX_SYMBOLS", 1)
    files = {"pricing.py": PRICING, "a.py": "RATE\n", "b.py": "RATE\n"}
    touch = build(PRICING_DIFF, files)
    assert touch.neighbors == (("a.py", ("RATE",)),)
    assert touch.cut == 1


def test_a_changed_file_missing_from_the_head_tree_is_skipped():
    assert build(PRICING_DIFF, {}) == TouchMap((), ())


# ------------------------------------------------ removed and renamed names


def test_a_rename_lists_the_files_still_using_the_old_name():
    files = {
        "a.py": "def new_name():\n    return 1\n",
        "b.py": "from a import old_name\nold_name()\n",
    }
    diff = _diff(
        "a.py", "@@ -1,2 +1,2 @@\n-def old_name():\n+def new_name():\n     return 1\n"
    )
    touch = build(diff, files)
    assert touch.stale == (("a.py", "b.py", ("old_name",)),)
    assert "- b.py still names `old_name`, removed from a.py" in render(touch)


def test_a_deletion_only_diff_lists_the_remaining_callers():
    files = {"a.py": "KEEP = 1\n", "b.js": "import { dropHelper } from './a'\n"}
    diff = _diff(
        "a.py",
        "@@ -1,4 +1,1 @@\n KEEP = 1\n-def dropHelper():\n-    return 2\n-LIMIT_MAX = 3\n",
    )
    touch = build(diff, files)
    assert touch.stale == (("a.py", "b.js", ("dropHelper",)),)
    assert touch.links == ()


def test_a_name_still_defined_in_a_changed_file_is_not_stale():
    """Editing a definition line, or moving it to another changed file,
    leaves the name defined: its users are not stale."""
    files = {
        "a.py": "def kept_name(x):\n    return x\n",
        "c.py": "def moved_name():\n    return 1\n",
        "b.py": "kept_name(1)\nmoved_name()\n",
    }
    diff = _diff(
        "a.py",
        "@@ -1,4 +1,2 @@\n-def kept_name():\n+def kept_name(x):\n-def moved_name():\n-    return 1\n     return x\n",
    ) + _diff("c.py", "@@ -0,0 +1,2 @@\n+def moved_name():\n+    return 1\n")
    assert build(diff, files).stale == ()


def test_a_deleted_file_s_definitions_are_searched():
    files = {"b.py": "from gone import gone_func\n"}
    diff = (
        "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\n"
        "--- a/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-def gone_func():\n-    pass\n"
    )
    touch = build(diff, files)
    assert [user for _, user, _ in touch.stale] == ["b.py"]


def test_removed_private_test_and_too_common_names_are_not_searched(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_USERS", 1)
    files = {
        "lib.py": "",
        "tests/test_x.py": "",
        "u1.py": "_hidden widely_used helper_fixture",
        "u2.py": "widely_used",
    }
    diff = _diff(
        "lib.py", "@@ -1,2 +0,0 @@\n-def _hidden():\n-def widely_used():\n"
    ) + _diff("tests/test_x.py", "@@ -1 +0,0 @@\n-def helper_fixture():\n")
    assert build(diff, files).stale == ()


def test_removed_symbols_read_definitions_and_module_assignments():
    lines = ("def old_func(a):", "    local_value = 2", "OLD_LIMIT: int = 5", "x == y")
    assert removed_symbols("a.py", lines) == ("old_func", "OLD_LIMIT")
    assert removed_symbols("a.js", ("export const oldThing = 1",)) == ("oldThing",)


def test_an_indented_const_is_a_local_not_a_symbol():
    text = "function outer() {\n  const localThing = 1\n}\n"
    assert changed_symbols("a.js", text, frozenset({2})) == ()


def test_a_changed_decorator_changes_the_function_it_wraps():
    text = "@retry(attempts=3)\ndef fetch_order():\n    return 1\n"
    assert changed_symbols("a.py", text, frozenset({1})) == ("fetch_order",)


def test_a_file_changed_only_by_removals_is_a_changed_file_caller():
    files = {"pricing.py": PRICING, "cart.py": "line_total(1, 2)\n"}
    diff = PRICING_DIFF + _diff("cart.py", "@@ -1,2 +1 @@\n line_total(1, 2)\n-old()\n")
    touch = build(diff, files)
    assert touch.links == (("pricing.py", "cart.py", ("line_total",)),)
    assert touch.neighbors == ()


def test_removed_symbols_past_the_cap_are_counted_as_cut(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_SYMBOLS", 1)
    files = {"lib.py": "", "user.py": "first_gone second_gone"}
    diff = _diff("lib.py", "@@ -1,2 +0,0 @@\n-def first_gone():\n-def second_gone():\n")
    touch = build(diff, files)
    assert touch.stale == (("lib.py", "user.py", ("first_gone",)),)
    assert touch.cut == 1


# ------------------------------------------------------------ the render


def test_render_lists_links_then_neighbors_and_caps_names_per_line():
    names = tuple(f"name_{i}" for i in range(8))
    text = render(TouchMap((("a.py", "b.py", names),), (("c.py", ("name_0",)),), cut=3))
    assert (
        "- b.py uses `name_0`, `name_1`, `name_2`, `name_3`, `name_4`, `name_5` and 2 more from a.py"
        in text
    )
    assert "- c.py: `name_0`" in text
    assert text.index("b.py uses") < text.index("- c.py")
    assert "(3 more changed symbols were not searched.)" in text


def test_render_with_only_neighbors_has_no_links_heading():
    text = render(TouchMap((), (("c.py", ("name_0",)),)))
    assert "Changed files that use" not in text
    assert "Unchanged files that use changed symbols" in text


# ------------------------------------------------------------- the block


def _files() -> dict[str, str]:
    return {"pricing.py": PRICING, "cart.py": "line_total(1, 2)\n"}


def test_the_block_is_repo_text_under_its_label():
    block, omissions = touch_map_block(PRICING_DIFF, _tarball(_files()), None)
    assert omissions == ()
    assert block is not None
    assert block.label == TOUCH_MAP_LABEL
    assert isinstance(block.content, RepoText)
    assert "- cart.py: `line_total`" in block.content.text


def test_an_empty_map_builds_no_block_and_names_nothing():
    block, omissions = touch_map_block(
        PRICING_DIFF, _tarball({"pricing.py": PRICING}), None
    )
    assert (block, omissions) == (None, ())


def test_binary_and_oversized_files_are_not_searched(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_SCANNED_FILE_BYTES", 64)
    tree = {
        "pricing.py": PRICING[:60],
        "blob.bin": b"line_total\0",
        "big.py": "line_total\n" + "x" * 100,
    }
    diff = _diff("pricing.py", "@@ -1 +1 @@\n-RATE = 2\n+RATE = 3\n")
    head = touch_map.head_texts(_tarball(tree))
    assert (head.problem, head.cut) == (None, False)
    assert set(head.files) == {"pricing.py"}
    assert touch_map_block(diff, _tarball(tree), None) == (None, ())


def test_the_scan_stops_at_the_file_count_cap_and_names_the_cut(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_SCANNED_FILES", 1)
    head = touch_map.head_texts(_tarball(_files()))
    assert (len(head.files), head.cut) == (1, True)
    _block, omissions = touch_map_block(PRICING_DIFF, _tarball(_files()), None)
    assert [o.limit for o in omissions] == ["1-file scan bound"]


def test_a_scan_that_fits_the_bound_names_no_cut(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_SCANNED_FILES", 2)
    assert touch_map.head_texts(_tarball(_files())).cut is False
    assert touch_map_block(PRICING_DIFF, _tarball(_files()), None)[1] == ()


def test_data_files_do_not_spend_the_file_count_bound(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_SCANNED_FILES", 2)
    tree = {"a.json": "{}", "fixtures/x.py": "", **_files()}
    head = touch_map.head_texts(_tarball(tree))
    assert (set(head.files), head.cut) == ({"pricing.py", "cart.py"}, False)


_SIGNATURE_DIFF = _diff(
    "src/big.py",
    "@@ -1,2 +1,2 @@\n-def compute_total(a):\n+def compute_total(a, b):\n"
    "     return a\n",
)


def test_a_changed_file_that_was_not_read_has_no_removed_names():
    """#1532: a function whose signature changed in a file over the size cap
    was listed first in the block as removed, and nothing said that the file
    was not read."""
    big = "def compute_total(a, b):\n    return a\n" + "# pad\n" * 95_000
    assert len(big) > touch_map.MAX_SCANNED_FILE_BYTES
    use = "from big import compute_total\n"
    for source in (big, b"def compute_total(a, b):\n\0"):
        tree = {"src/big.py": source, "src/use.py": use}
        block, omissions = touch_map_block(_SIGNATURE_DIFF, _tarball(tree), None)
        assert block is None
        assert len(omissions) == 1
        assert "not read" in omissions[0].detail and "src/big.py" in omissions[0].detail


def test_no_name_is_called_removed_while_a_changed_file_was_not_read():
    """The name may have moved into the file that was not read."""
    diff = _diff("A.java", "@@ -1 +0,0 @@\n-  public int computeTotal() {\n") + _diff(
        "B.java", "@@ -0,0 +1 @@\n+  public int computeTotal() {\n"
    )
    moved = "  public int computeTotal() {\n" + "// pad\n" * 80_000
    tree = {"A.java": "class A {}\n", "B.java": moved, "C.java": "b.computeTotal();\n"}
    block, omissions = touch_map_block(diff, _tarball(tree), None)
    assert block is None
    assert "B.java" in omissions[0].detail and "removed" in omissions[0].detail
    # With every changed file read, a name that is gone is still reported.
    tree["B.java"] = "class B {}\n"
    block, omissions = touch_map_block(diff, _tarball(tree), None)
    assert omissions == ()
    assert "C.java still names `computeTotal`" in block.content.text


@pytest.mark.parametrize(
    "path", ["schema.sql", "api.proto", "build.ps1", "bin/deploy", "a.newlang"]
)
def test_an_unread_file_of_a_kind_no_list_knows_is_named(path):
    _, omissions = touch_map_block(
        _diff(path, "@@ -0,0 +1 @@\n+x\n"), _tarball({path: "word\n" * 110_000}), None
    )
    assert path in omissions[0].detail


@pytest.mark.parametrize("path", ["logo.png", "font.WOFF2", "CHANGELOG.md", "a.bin"])
def test_a_changed_file_with_no_code_is_no_gap_in_the_map(path):
    """Any context omission keeps a review from approving, so an added image
    or a long changelog blocked every one."""
    diff = _diff(path, "@@ -0,0 +1 @@\n+x\n")
    for source in (b"\x89PNG\0", "word\n" * 110_000):
        head = touch_map.head_texts(_tarball({path: source}), {path})
        assert head.unread == (path,)
        assert touch_map_block(diff, _tarball({path: source}), None) == (None, ())


def test_a_deleted_file_s_names_are_still_removed_ones():
    block, omissions = touch_map_block(
        _SIGNATURE_DIFF.replace("+def compute_total(a, b):\n", ""),
        _tarball({"src/use.py": "from big import compute_total\n"}),
        None,
    )
    assert omissions == ()
    assert "still names `compute_total`, removed from src/big.py" in block.content.text


def test_the_file_count_bound_does_not_skip_a_changed_file(monkeypatch):
    monkeypatch.setattr(touch_map, "MAX_SCANNED_FILES", 1)
    tree = {"a.py": "x = 1\n", "b.py": "y = 1\n", "src/big.py": "compute_total\n"}
    head = touch_map.head_texts(_tarball(tree), {"src/big.py"})
    assert set(head.files) == {"a.py", "src/big.py"} and head.cut
    assert head.unread == ()


def test_a_refused_tree_is_a_named_omission():
    block, omissions = touch_map_block(PRICING_DIFF, b"not a tarball", None)
    assert block is None
    assert [o.source for o in omissions] == [TOUCH_MAP_SOURCE]
    assert "refused" in omissions[0].detail


def test_an_unreadable_tree_is_a_named_omission(monkeypatch):
    monkeypatch.setattr(touch_map, "refused_archive", lambda data, limits: None)
    block, omissions = touch_map_block(
        PRICING_DIFF, b"not a tarball", None, DEFAULT_UNPACK
    )
    assert block is None
    assert "unreadable" in omissions[0].detail


def test_a_room_too_small_leaves_the_block_out_by_name():
    block, omissions = touch_map_block(PRICING_DIFF, _tarball(_files()), 200)
    assert block is None
    assert omissions[0].limit == "model input room"


def test_a_map_past_its_cap_drops_whole_lines_and_names_the_cut(monkeypatch):
    monkeypatch.setattr(touch_map, "TOUCH_MAP_CHARS", 700)
    tree = {
        "pricing.py": PRICING,
        **{f"user_{i:02}.py": "line_total\n" for i in range(10)},
    }
    block, omissions = touch_map_block(PRICING_DIFF, _tarball(tree), None)
    assert block is not None
    assert len(block.content.text.encode()) <= 700
    assert block.content.text.endswith("`line_total`")
    assert omissions[0].limit == "700-character cap"
    assert "dropped the last" in omissions[0].detail


def test_the_flag_is_on_only_when_set_to_one():
    assert enabled({"ATLAS_TOUCH_MAP": "1"})
    assert not enabled({"ATLAS_TOUCH_MAP": "true"})
    assert not enabled({})
