# SPDX-License-Identifier: MIT
"""Which test files import a module the mutant sweep mutates (issue #1464).

A test imports a module by the name it has below its import root, which is
the repository root only in a flat layout: `src/pkg/calc.py` is `pkg.calc`
and a nested service's `services/api/app/x.py` is `app.x`. This reads each
test file's imports once, gives each module the names its possible roots
allow, and looks one up in the other. Everything is read from the
controller's own copy of the head tree; nothing is run.

A test file matched to a module it does not import would run, pass, and
report the module's guards as unpinned. So where two modules in the tree
share a name, only the one nearest the test file has it, and a tie goes to
neither.
"""

from __future__ import annotations

import ast
import configparser
import posixpath
import shlex
import sys
import tomllib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# The files pytest reads its settings from, with the section each keeps
# them in.
_INI = {
    "pytest.ini": "pytest",
    ".pytest.ini": "pytest",
    "tox.ini": "pytest",
    "setup.cfg": "tool:pytest",
}
_TOML: Mapping[str, tuple[tuple[str, ...], ...]] = {
    "pyproject.toml": (("tool", "pytest", "ini_options"), ("tool", "pytest")),
    "pytest.toml": (("pytest",),),
    ".pytest.toml": (("pytest",),),
}


@dataclass(frozen=True)
class _Imports:
    """What one test file imports: the dotted names of its absolute
    imports, and the repository paths, without their suffix, that its
    relative ones resolve to."""

    names: frozenset[str] = frozenset()
    stems: frozenset[str] = frozenset()


def _imports(path: str, source: bytes) -> _Imports:
    try:
        tree = ast.parse(source.decode("utf-8", errors="replace"))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return _Imports()
    package = path.split("/")[:-1]
    names: set[str] = set()
    stems: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            # `from a.b import c` names the module `a.b`, or `a.b.c`.
            below = node.module.split(".") if node.module else []
            if node.level:
                above = len(package) - (node.level - 1)
                if above < 0:
                    continue
                below = package[:above] + below
            found = {".".join(below)} | {
                ".".join([*below, alias.name]) for alias in node.names
            }
            if node.level:
                stems.update(name.replace(".", "/") for name in found)
            else:
                names.update(found)
    return _Imports(frozenset(names), frozenset(stems))


def _pythonpath(contents: Mapping[str, bytes]) -> frozenset[str]:
    """The directories the tree's pytest settings put on the import path,
    each read from the directory its settings file is in."""
    roots: set[str] = set()
    for path, data in contents.items():
        base, _, name = path.rpartition("/")
        if name not in _INI and name not in _TOML:
            continue
        for value in _pythonpath_values(name, data.decode("utf-8", errors="replace")):
            root = posixpath.normpath(posixpath.join(base, value))
            roots.add("" if root == "." else root)
    return frozenset(roots)


def _pythonpath_values(name: str, text: str) -> list[str]:
    try:
        if name in _INI:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.read_string(text)
            return shlex.split(parser.get(_INI[name], "pythonpath", fallback=""))
        document = tomllib.loads(text)
        for keys in _TOML[name]:
            table: Any = document
            for key in keys:
                table = table.get(key, {}) if isinstance(table, dict) else {}
            value = table.get("pythonpath") if isinstance(table, dict) else None
            if isinstance(value, str):
                return shlex.split(value)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, str)]
    except (configparser.Error, ValueError, RecursionError):
        pass
    return []


def _stem(module: str) -> str:
    """A module's path without its suffix; a package's own code is the
    package."""
    return module.removesuffix(".py").removesuffix("/__init__")


def _names(
    module: str, contents: Collection[str], pythonpath: Collection[str]
) -> dict[str, str]:
    """The dotted names a module can be imported by, each with the root
    directory it is relative to: the repository's own root, every leading
    directory that is no package, a `src`, and a pytest `pythonpath`."""
    parts = _stem(module).split("/")
    directories = module.split("/")[:-1]
    found = {".".join(parts): ""}
    leading = True
    for depth in range(1, min(len(directories), len(parts) - 1) + 1):
        root = "/".join(directories[:depth])
        leading = leading and f"{root}/__init__.py" not in contents
        if leading or directories[depth - 1] == "src" or root in pythonpath:
            name = ".".join(parts[depth:])
            # `src/platform/__init__.py` is not what `import platform` gets.
            if name not in sys.stdlib_module_names:
                found[name] = root
    return found


def _shared(root: str, directory: str) -> int:
    """How many leading directories two paths have in common."""
    count = 0
    for one, other in zip(root.split("/"), directory.split("/"), strict=False):
        if not one or one != other:
            break
        count += 1
    return count


def _reaches(name: str, root: str, test: str, pythonpath: Collection[str]) -> bool:
    """Whether a test can mean this module by a name relative to `root`. A
    dotted name says enough by itself. A single word (`import stripe`) may
    as well be an installed package beside a `clients/stripe.py`, so its
    root has to be one that is on the import path."""
    return (
        "." in name
        or not root
        or posixpath.basename(root) == "src"
        or root in pythonpath
        or test.startswith(f"{root}/")
    )


def importers(
    modules: Iterable[str], tests: Sequence[str], contents: Mapping[str, bytes]
) -> dict[str, list[str]]:
    """The test files, in the order given, that import each module. Each
    test file is parsed once, however many modules there are."""
    found: dict[str, list[str]] = {module: [] for module in modules}
    if not found:
        return found
    pythonpath = _pythonpath(contents)
    wanted = {name for module in found for name in _names(module, contents, pythonpath)}
    claims: dict[str, list[tuple[str, str]]] = {}
    for path in contents:
        if path.endswith(".py"):
            for name, root in _names(path, contents, pythonpath).items():
                if name in wanted:
                    claims.setdefault(name, []).append((path, root))
    stems = {_stem(module): module for module in found}
    for test in tests:
        imports = _imports(test, contents[test])
        matched = {stems[stem] for stem in imports.stems & stems.keys()}
        for name in imports.names & claims.keys():
            ranked = sorted(
                (
                    -_shared(root, posixpath.dirname(test)),
                    root not in pythonpath,
                    len(root.split("/")) if root else 0,
                    path,
                )
                for path, root in claims[name]
                if _reaches(name, root, test, pythonpath)
            )
            if ranked and (len(ranked) == 1 or ranked[0][:3] != ranked[1][:3]):
                matched.add(ranked[0][3])
        for module in matched & found.keys():
            found[module].append(test)
    return found
