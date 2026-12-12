# SPDX-License-Identifier: MIT
# tests/test_source_limits_are_threaded.py
"""Every production source-archive check passes the run's limits object.

The configured caps govern a run only when the checks that enforce them
read the same object the run was configured with: a `refused_archive`,
`measure` or `check_sizes` call that omits the limits argument silently
falls back to the module default, and a deployment's raised cap is then
re-narrowed at exactly that reader -- the shape the round's reviews
found three times (the repo-config read, the quote checker, the
merge-base fetch). This guard walks the production modules' syntax trees
and fails on any call to one of the three that does not pass the limits
argument positionally or by keyword -- however the call is spelled: a
bare name, an alias the import bound (`from ... import measure as m`),
or an attribute of an imported module that defines the check
(`runner.refused_archive(...)`). A receiver that is no imported module
is not a check call -- a method that happens to share a name is not the
boundary -- so `reader.measure(data)` passes. Not detected: a check
bound through a call result (`r = importlib.import_module(...)`), a
call made directly on a call result (`get_runner().refused_archive(data)`,
where the receiver is no `Name`/`Attribute` chain so `_dotted` gives
None), a rebind through a function parameter, an attribute, or a container, and
a rebind of a rebind that the one tree-walk pass reaches out of order.
Tests are exempt: a test's
default-limits call is a pin on the default, not a run's boundary."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "atlas_reviewer"

# (function name, the positional index of the limits argument, the
# keyword names that may carry it).
CHECKS = {
    "refused_archive": (1, {"limits"}),
    "measure": (1, {"limits"}),
    "check_sizes": (1, {"unpack"}),
}


def _defining_modules() -> dict[str, set[str]]:
    """The production module names that define each check: the map an
    attribute call's receiver is resolved against, so
    `runner.refused_archive(...)` is the boundary and
    `reader.measure(...)` is not."""
    defining: dict[str, set[str]] = {}
    for path in PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for check in CHECKS:
            if check in names:
                defining.setdefault(path.stem, set()).add(check)
    return defining


_DEFINERS = _defining_modules()


def _dotted(node: ast.expr) -> str | None:
    """The dotted name a chain of `Name`/`Attribute` nodes spells
    (`a.b.c`), or None when the chain bottoms out in anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return None if head is None else f"{head}.{node.attr}"
    return None


def _call_name(node: ast.Call, aliases: dict[str, str]) -> str | None:
    """The check the call names, resolved through the module's import
    aliases: a bare `Name` call resolves through `from ... import x as y`
    (the alias maps to the original name), and an attribute call resolves
    through its receiver's module alias -- `runner.measure(data)` counts
    when `runner` is an import of a module that defines `measure`, a
    dotted receiver counts when its root is an import
    (`atlas_reviewer.runner.measure(data)` resolves on its last segment),
    and a receiver that is no import at all is a method, not the
    boundary."""
    func = node.func
    if isinstance(func, ast.Name):
        return aliases.get(func.id, func.id)
    if isinstance(func, ast.Attribute):
        chain = _dotted(func.value)
        if chain is None:
            return None
        root = chain.partition(".")[0]
        if "." in chain and root not in aliases:
            return None
        target = aliases.get(chain, chain)
        module = target.rpartition(".")[2]
        if module in _DEFINERS and func.attr in _DEFINERS[module]:
            return func.attr
        return None
    return None


def _aliases(tree: ast.Module) -> dict[str, str]:
    """The module's import bindings: `import x as y` binds `y` to `x`,
    `from p import x as y` binds `y` to `x`, and a plain `import x.y`
    binds `x` to `x` (the attribute form is resolved on its receiver). A
    module-level or local `r = runner` / `r = pkg.runner` whose right
    side starts at an import binds `r` to what that name resolves to;
    one pass in tree-walk order, so a chain of rebinds is followed only
    when each link is reached before the next; an out-of-order chain is
    missed, as is a rebind through an annotated assignment."""
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound[alias.asname or alias.name.split(".")[0]] = (
                    alias.asname or alias.name
                )
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                bound[alias.asname or alias.name] = alias.name
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            chain = _dotted(node.value)
            if chain is not None and chain.partition(".")[0] in bound:
                bound[node.targets[0].id] = bound.get(chain, chain)
    return bound


def _unthreaded_calls(source: str) -> list[str]:
    """The `line: call()` strings for every check call in `source` that
    omits the limits argument."""
    tree = ast.parse(source)
    aliases = _aliases(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node, aliases)
        if name not in CHECKS:
            continue
        index, keywords = CHECKS[name]
        passed = len(node.args) > index or any(
            kw.arg in keywords for kw in node.keywords
        )
        if not passed:
            found.append(f"{node.lineno}: {name}()")
    return found


def _production_modules() -> list[Path]:
    return sorted(PACKAGE.glob("*.py"))


def test_every_source_archive_check_passes_the_limits():
    failures: list[str] = []
    for path in _production_modules():
        for finding in _unthreaded_calls(path.read_text(encoding="utf-8")):
            failures.append(f"{path.relative_to(ROOT)}:{finding}")
    assert not failures, (
        "these source-archive checks fall back to the module default "
        "instead of the run's configured limits object -- a deployment's "
        "raised cap is re-narrowed at exactly there:\n" + "\n".join(failures)
    )


def test_an_attribute_style_call_is_caught():
    source = (
        "import atlas_reviewer.runner as runner\n"
        "def f(data):\n"
        "    return runner.refused_archive(data)\n"
    )
    assert _unthreaded_calls(source) == ["3: refused_archive()"]


def test_an_aliased_import_is_caught():
    source = (
        "from atlas_reviewer.source_archive import measure as m\n"
        "def f(data):\n"
        "    return m(data)\n"
    )
    assert _unthreaded_calls(source) == ["3: measure()"]


def test_a_threaded_call_is_not_caught():
    source = (
        "from atlas_reviewer.runner import refused_archive\n"
        "from atlas_reviewer.source_archive import measure\n"
        "from atlas_reviewer.bridge_staging import check_sizes\n"
        "def f(data, limits, trees):\n"
        "    a = refused_archive(data, limits)\n"
        "    b = measure(data, limits=limits)\n"
        "    c = check_sizes(trees, limits)\n"
        "    return a, b, c\n"
    )
    assert _unthreaded_calls(source) == []


def test_a_method_sharing_a_check_name_is_not_the_boundary():
    source = (
        "class Reader:\n"
        "    def measure(self, data):\n"
        "        return len(data)\n"
        "def f(reader, data):\n"
        "    return reader.measure(data)\n"
    )
    assert _unthreaded_calls(source) == []


def test_a_fully_dotted_receiver_is_caught():
    """A mutant that drops a non-`Name` receiver (the old `return None`)
    misses `import a.b` followed by `a.b.check(...)`."""
    source = (
        "import atlas_reviewer.runner\n"
        "def f(data):\n"
        "    return atlas_reviewer.runner.refused_archive(data)\n"
    )
    assert _unthreaded_calls(source) == ["3: refused_archive()"]


def test_a_dotted_receiver_off_a_non_import_is_not_the_boundary():
    source = "def f(self, data):\n    return self.runner.refused_archive(data)\n"
    assert _unthreaded_calls(source) == []


def test_a_local_module_rebinding_is_caught():
    """A mutant that ignores `ast.Assign` in `_aliases` misses
    `r = runner; r.refused_archive(data)`."""
    source = (
        "import atlas_reviewer.runner as runner\n"
        "r = runner\n"
        "def f(data):\n"
        "    return r.refused_archive(data)\n"
    )
    assert _unthreaded_calls(source) == ["4: refused_archive()"]
