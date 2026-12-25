# SPDX-License-Identifier: MIT
"""Which test files import a module the mutant sweep mutates (issue #1464).

A test imports a module by the name it has below its import root, which is
the repository root only in a flat layout: `src/pkg/calc.py` is `pkg.calc`
and a nested service's `services/api/app/x.py` is `app.x`. This reads each
test file's imports once, gives each module the names its possible roots
allow, and looks one up in the other. Everything is read from the
controller's own copy of the head tree; nothing is run.

A test file matched to a module it does not import would run, pass, and
report the module's guards as unpinned. So a name counts only below a
directory that the test file can have on its import path, and where two
modules in the tree share a name, only the one nearest the test file has
it, and a tie goes to neither.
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

# The files pytest looks for its settings in, in its order, with the sections
# each may keep them in. The first one in a directory that has any is the only
# one it reads; those named for pytest count even when they are empty.
_SETTINGS: Mapping[str, tuple[tuple[str, ...], ...]] = {
    "pytest.toml": (("pytest",),),
    ".pytest.toml": (("pytest",),),
    "pytest.ini": (("pytest",),),
    ".pytest.ini": (("pytest",),),
    "pyproject.toml": (("tool", "pytest", "ini_options"), ("tool", "pytest")),
    "tox.ini": (("pytest",),),
    "setup.cfg": (("tool:pytest",),),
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


def _pythonpath(contents: Mapping[str, bytes]) -> dict[str, frozenset[str]]:
    """For each directory with pytest settings, the directories they put on
    the import path. pytest takes the settings nearest above the tests it runs
    and reads no others."""
    roots: dict[str, frozenset[str]] = {}
    for base in {posixpath.dirname(path) for path in contents}:
        for name in _SETTINGS:
            path = posixpath.join(base, name)
            if path not in contents:
                continue
            text = contents[path].decode("utf-8", errors="replace")
            values = _pythonpath_values(name, text)
            if values is not None:
                named = (posixpath.normpath(posixpath.join(base, v)) for v in values)
                roots[base] = frozenset("" if root == "." else root for root in named)
                break
    return roots


def _pythonpath_values(name: str, text: str) -> list[str] | None:
    """The `pythonpath` a settings file names, or None for a file that says
    nothing about pytest."""
    named_for_pytest = "pytest" in name
    try:
        if name.endswith(".toml"):
            document: Any = tomllib.loads(text)
        else:
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            parser.read_string(text)
            document = {section: dict(parser[section]) for section in parser.sections()}
        for keys in _SETTINGS[name]:
            table = document
            for key in keys:
                table = table.get(key) if isinstance(table, dict) else None
            if table is None:
                continue
            value = table.get("pythonpath") if isinstance(table, dict) else None
            if isinstance(value, str):
                return shlex.split(value)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, str)]
            return []
    except (configparser.Error, ValueError, RecursionError):
        return []
    return [] if named_for_pytest else None


def _above(directory: str) -> list[str]:
    """A directory and each one above it, down to the repository's root."""
    found = [directory]
    while found[-1]:
        found.append(posixpath.dirname(found[-1]))
    return found


def _import_roots(
    test: str, contents: Collection[str], pythonpath: Mapping[str, frozenset[str]]
) -> frozenset[str]:
    """The directories pytest puts on a test file's import path: those its
    settings name, and for the test file and every `conftest.py` above it, the
    first directory that is no package."""
    above = _above(posixpath.dirname(test))
    roots = set(next((pythonpath[base] for base in above if base in pythonpath), ()))
    holders = [above[0]] + [
        base for base in above if posixpath.join(base, "conftest.py") in contents
    ]
    for holder in holders:
        roots.add(
            next(
                base
                for base in _above(holder)
                if not base or posixpath.join(base, "__init__.py") not in contents
            )
        )
    return frozenset(roots)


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
            # `src/platform/__init__.py` is not what `import platform` gets,
            # nor `tools/logging/config.py` what `import logging.config` does.
            if name.split(".")[0] not in sys.stdlib_module_names:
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


def _reaches(name: str, root: str, test: str, roots: Collection[str]) -> bool:
    """Whether a test can mean this module by a name relative to `root`: when
    the root is on its import path, or is the repository's own or a `src`,
    which an install puts there. A nested service's tests may also be run from
    its directory, which only a dotted name is enough evidence for: a single
    word (`import stripe`) beside a `clients/stripe.py` may as well be an
    installed package."""
    return (
        not root
        or root in roots
        or posixpath.basename(root) == "src"
        or ("." in name and test.startswith(f"{root}/"))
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
    named = frozenset().union(*pythonpath.values())
    wanted = {name for module in found for name in _names(module, contents, named)}
    claims: dict[str, list[tuple[str, str]]] = {}
    for path in contents:
        if path.endswith(".py"):
            for name, root in _names(path, contents, named).items():
                if name in wanted:
                    claims.setdefault(name, []).append((path, root))
    for test in tests:
        imports = _imports(test, contents[test])
        roots = _import_roots(test, contents, pythonpath)
        # A package comes before a module of the same name, as in Python.
        matched = {
            f"{stem}/__init__.py" if f"{stem}/__init__.py" in contents else f"{stem}.py"
            for stem in imports.stems
        }
        for name in imports.names & claims.keys():
            ranked = sorted(
                (root not in roots, -_shared(root, posixpath.dirname(test)), path)
                for path, root in claims[name]
                if _reaches(name, root, test, roots)
            )
            if ranked and (len(ranked) == 1 or ranked[0][:2] != ranked[1][:2]):
                matched.add(ranked[0][2])
        for module in matched & found.keys():
            found[module].append(test)
    return found
