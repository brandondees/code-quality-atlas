# SPDX-License-Identifier: MIT
# tooling/pattern_checks.py
"""Deterministic checks for problem patterns the review lenses kept finding
by hand (D1247). A study of 851 past service findings on this repo (the
cost/speed track's decision-model notes, `decision-eval/phase2/RESULTS.md`,
X5) found about a fifth catchable by a fixed rule. The two largest classes
already became tests in #1184 (append-only logs edited in place, committed
conflict markers); RUF027 runs as its own ruff step in CI. This module owns
the next ones, each a small AST rule with few false positives over the
current tree:

- CQA001: a name imported and then deleted with `del` in the same body --
  an unused import kept alive to silence the linter.
- CQA002: an HTTP request handler class with no class-level `timeout`, or
  with `timeout = None`, so a client that opens a connection and stops
  sending holds a handler thread forever (slowloris).
- CQA003: a stdlib network call (`urlopen`, `HTTPConnection`,
  `HTTPSConnection`, `socket.create_connection`) with no timeout, or with
  a literal `None`, which blocks for as long as the peer likes. ruff's S113
  covers `requests`.
- CQA004: an `assert` that cannot fail -- an `or` with a truthy constant
  operand (`assert x or True`) or a bare truthy constant.
- CQA005: two adjacent `except` handlers of one `try` with the same body
  and binding, which belong in one handler catching a tuple.
- CQA006: `str.isdigit()` / `str.isnumeric()` not held together with
  `isascii()` on the same value (`and`, or its `not ... or not` form): both are true for '²' or '½',
  which `int()` rejects, so the check a boundary relies on lets a crash
  through.
- CQA007 (D1651): a `subprocess` call that runs `git` with no `env=`, so it inherits
  `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and the other
  repository-location variables. Run from a git hook, a worktree or another
  repository's session, it then reads that repository instead of the one its
  `-C` or `cwd` names. Pass an environment without them
  (`tooling.git_env.git_env()`, or `atlas_reviewer.snapshot.checkout_git_env()`).
- CQA008 (D1651): a `git` command that lists paths (`ls-files`, `ls-tree`, `status
  --porcelain` or `--short`, or any command with `--name-only` /
  `--name-status`) without `-z`. Without it git quotes a path holding a
  newline, a tab, a quote or a non-ASCII byte, so splitting the output on
  lines yields names that do not exist.

CQA002, CQA003 and CQA006 skip test modules: their handlers and calls
serve loopback fixtures, and their digit checks parse the suite's own
inputs rather than a boundary's. CQA007 skips them too, for scope only: test
git calls inherit the variables like any other (82 in 24 modules when it was
added), and holding them to the rule is a change of its own. CQA008 covers test modules too: a test that lists the
repo's own files is exactly where a quoted path goes unread. A hit is silenced on its own line with
`# noqa: CQA00N` plus a reason; ruff treats the CQA prefix as external
(`lint.external` in pyproject.toml), so RUF100 leaves those markers alone.

Run over the tracked Python files, or the paths given (a directory means
the tracked Python files under it, and a file that is not Python is skipped):

    python -m tooling.pattern_checks [path ...]

Each hit prints as `path:line: CODE message`, the shape the review's
grounding pass reads. Exit 0: no hits, with a note on stderr when no file was
left to check. Exit 1: hits. Exit 2: a path that does not exist, or a file
that cannot be read or parsed."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from tooling.git_env import git_env

ROOT = Path(__file__).resolve().parent.parent

RULES = {
    "CQA001": "import kept alive with del",
    "CQA002": "HTTP handler without a timeout",
    "CQA003": "network call without a timeout",
    "CQA004": "assert that cannot fail",
    "CQA005": "duplicate except-handler body",
    "CQA006": "isdigit/isnumeric without an isascii guard",
    "CQA007": "git subprocess inherits the repository-location variables",
    "CQA008": "git path listing without -z",
}

_SUBPROCESS_CALLS = frozenset({"run", "check_output", "check_call", "call", "Popen"})

# Git's global options that take a separate value (`-C <path>`), so the
# subcommand is the first word after them.
_GIT_VALUE_OPTIONS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
)

# Short options of the listing commands whose value can be attached in the
# same word (`-Ssize`, `-U3`, `-xpattern`): letters after one are its value.
_GIT_SHORT_VALUE_LETTERS = frozenset("SGOUlMCBnxXe")

# Subcommands whose output is a path listing even without a flag saying so.
_GIT_LISTING_COMMANDS = frozenset({"ls-files", "ls-tree"})

# The stdlib request handler bases whose connections read with no timeout
# unless the subclass sets one.
_HANDLER_BASES = frozenset(
    {
        "BaseHTTPRequestHandler",
        "SimpleHTTPRequestHandler",
        "CGIHTTPRequestHandler",
        "StreamRequestHandler",
    }
)

# Network calls and the 1-based position their `timeout` takes when passed
# positionally (None: keyword-only).
_TIMEOUT_POSITION: dict[str, int | None] = {
    "urlopen": 3,
    "HTTPConnection": 3,
    "HTTPSConnection": None,
    "create_connection": 2,
}

_UNSAFE_DIGIT_CHECKS = frozenset({"isdigit", "isnumeric"})

_NOQA = re.compile(r"#\s*noqa:\s*(?P<codes>[A-Z]+\d+(?:\s*,\s*[A-Z]+\d+)*)")


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.code} {self.message}"


def is_test_path(path: str) -> bool:
    """A test module: under a `tests` directory, or named `test_*.py` /
    `*_test.py` / `conftest.py`."""
    parts = Path(path).parts
    name = parts[-1] if parts else ""
    return (
        "tests" in parts[:-1]
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def check_source(text: str, path: str) -> list[Hit]:
    """Every hit in one module's source, minus those its own lines
    silence with `# noqa: CODE`. Raises SyntaxError on unparsable
    source."""
    tree = ast.parse(text, filename=path)
    parents = {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }
    found: list[tuple[int, str, str]] = []
    found.extend(_deleted_imports(tree))
    if not is_test_path(path):
        found.extend(_handlers_without_timeout(tree))
        found.extend(_calls_without_timeout(tree))
        found.extend(_unguarded_digit_checks(tree, parents))
        found.extend(_git_without_env(tree))
    found.extend(_git_listing_without_z(tree))
    found.extend(_vacuous_asserts(tree))
    found.extend(_duplicate_handlers(tree))
    # Not `splitlines()`: it also breaks at a form feed or U+2028, which `ast`
    # does not count as a line end, so a `noqa` would be read off its line.
    lines = text.split("\n")
    return [
        Hit(path, line, code, message)
        for line, code, message in sorted(set(found))
        if code not in _silenced(lines, line)
    ]


def _silenced(lines: Sequence[str], line: int) -> frozenset[str]:
    """The codes a `# noqa: A1, B2` comment on the (1-based) line names."""
    if not 1 <= line <= len(lines):
        return frozenset()
    match = _NOQA.search(lines[line - 1])
    if match is None:
        return frozenset()
    return frozenset(code.strip() for code in match["codes"].split(","))


def _bodies(tree: ast.AST) -> Iterator[list[ast.stmt]]:
    """Every statement list in the tree: module, function, class, and
    compound-statement bodies alike."""
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            value = getattr(node, field, None)
            if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
                yield value


def _deleted_imports(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA001: a name an import in a body binds, deleted by a later `del`
    in the same body."""
    for body in _bodies(tree):
        imported: dict[str, int] = {}
        for stmt in body:
            if isinstance(stmt, ast.Import | ast.ImportFrom):
                for alias in stmt.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    imported[bound] = stmt.lineno
            elif isinstance(stmt, ast.Delete):
                for target in stmt.targets:
                    if isinstance(target, ast.Name) and target.id in imported:
                        yield (
                            imported[target.id],
                            "CQA001",
                            (
                                f"`{target.id}` is imported, then deleted on line "
                                f"{stmt.lineno}: drop the import, or use it"
                            ),
                        )


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_none(node: ast.expr | None) -> bool:
    """A literal `None`, which as a timeout means wait forever."""
    return isinstance(node, ast.Constant) and node.value is None


def _handlers_without_timeout(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA002: a direct subclass of a stdlib request handler whose class
    body never assigns `timeout` a value other than `None`."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        if not any(_base_name(base) in _HANDLER_BASES for base in node.bases):
            continue
        if any(_assigns_timeout(stmt) for stmt in node.body):
            continue
        yield (
            node.lineno,
            "CQA002",
            (
                f"`{node.name}` sets no class-level `timeout`, so a client "
                "that stops sending holds the handler forever"
            ),
        )


def _assigns_timeout(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        targets = [stmt.target]
    else:
        return False
    return not _is_none(stmt.value) and any(
        isinstance(t, ast.Name) and t.id == "timeout" for t in targets
    )


def _calls_without_timeout(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA003: a tabled network call given neither a `timeout` keyword,
    a positional timeout, nor `**kwargs` that could carry one. A literal
    `None` counts as no timeout."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _base_name(node.func)
        if name not in _TIMEOUT_POSITION:
            continue
        if (
            name == "create_connection"
            and isinstance(node.func, ast.Attribute)
            and _base_name(node.func.value) != "socket"
        ):
            # asyncio's `loop.create_connection(factory, host, port)`
            # takes no timeout; only the socket module's call is tabled.
            continue
        if any(
            kw.arg is None or (kw.arg == "timeout" and not _is_none(kw.value))
            for kw in node.keywords
        ):
            continue
        position = _TIMEOUT_POSITION[name]
        if position is not None and (
            (len(node.args) >= position and not _is_none(node.args[position - 1]))
            or any(isinstance(arg, ast.Starred) for arg in node.args)
        ):
            continue
        yield (
            node.lineno,
            "CQA003",
            f"`{name}(...)` has no timeout, so it waits as long as the peer likes",
        )


def _truthy_constant(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value)


def _vacuous_asserts(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA004: an assert whose test is a truthy constant, or an `or`
    with one among its operands."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assert):
            continue
        test = node.test
        vacuous = _truthy_constant(test) or (
            isinstance(test, ast.BoolOp)
            and isinstance(test.op, ast.Or)
            and any(_truthy_constant(value) for value in test.values)
        )
        if vacuous:
            yield (
                node.lineno,
                "CQA004",
                "this assert can never fail: a truthy constant decides it",
            )


def _duplicate_handlers(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA005: adjacent handlers of one `try` with identical bodies and
    the same bound name. Only adjacent ones: merging across a handler in
    between could change which handler a subclass reaches."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try | ast.TryStar):
            continue
        for first, second in zip(node.handlers, node.handlers[1:], strict=False):
            if first.type is None or second.type is None:
                continue
            if first.name != second.name:
                continue
            if [ast.dump(s) for s in first.body] == [ast.dump(s) for s in second.body]:
                yield (
                    second.lineno,
                    "CQA005",
                    (
                        f"same body as the handler on line {first.lineno}: "
                        "catch both types in one tuple"
                    ),
                )


def _unguarded_digit_checks(
    tree: ast.AST, parents: dict[ast.AST, ast.AST]
) -> Iterator[tuple[int, str, str]]:
    """CQA006: `x.isdigit()` / `x.isnumeric()` whose enclosing boolean
    condition (climbing `and`/`or`/`not`) holds no `x.isascii()`."""
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _UNSAFE_DIGIT_CHECKS
            and not node.args
        ):
            continue
        receiver = node.func.value
        if isinstance(receiver, ast.Constant):
            continue
        if _guarded_by_isascii(node, ast.dump(receiver), parents):
            continue
        yield (
            node.lineno,
            "CQA006",
            (
                f"`.{node.func.attr}()` is true for '²' and other non-ASCII "
                "digits that int() rejects: check `.isascii()` on the same "
                "value in the same condition"
            ),
        )


def _guarded_by_isascii(
    check: ast.Call, receiver: str, parents: dict[ast.AST, ast.AST]
) -> bool:
    """Whether the condition holds the digit check only together with
    `isascii()` on the same value: `x.isascii() and x.isdigit()` (inside
    any `not`), or its De Morgan form `not x.isascii() or not
    x.isdigit()`. Climbing `and`/`or`/`not`, a positive check is guarded
    by a positive `isascii()` sibling of an `and`, and a negated check by
    a negated `isascii()` sibling of an `or`; any other `isascii()` call
    (`x.isdigit() or x.isascii()`) guards nothing."""
    node: ast.AST = check
    positive = True
    while True:
        parent = parents.get(node)
        if isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not):
            positive = not positive
        elif isinstance(parent, ast.BoolOp):
            want_and = isinstance(parent.op, ast.And)
            if want_and == positive and any(
                _is_isascii(sibling, receiver, negated=not positive)
                for sibling in parent.values
                if sibling is not node
            ):
                return True
        else:
            return False
        node = parent


def _is_isascii(node: ast.expr, receiver: str, *, negated: bool) -> bool:
    if negated:
        if not (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)):
            return False
        node = node.operand
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "isascii"
        and ast.dump(node.func.value) == receiver
    )


def _subprocess_names(tree: ast.AST) -> frozenset[str]:
    """The local names `from subprocess import run [as x]` binds to one of
    the subprocess functions, so a bare call is read as subprocess's only
    when the module imported it from there."""
    return frozenset(
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "subprocess"
        for alias in node.names
        if alias.name in _SUBPROCESS_CALLS
    )


def _git_argv(node: ast.Call, bare: frozenset[str]) -> list[ast.expr] | None:
    """The argv elements of a `subprocess.run(["git", ...])`-shaped call
    whose first argument is a list or tuple literal starting with "git",
    else None. A bare name counts only when it is in `bare`."""
    if isinstance(node.func, ast.Attribute):
        if node.func.attr not in _SUBPROCESS_CALLS:
            return None
        if _base_name(node.func.value) != "subprocess":
            return None
    elif not (isinstance(node.func, ast.Name) and node.func.id in bare):
        return None
    if not node.args or not isinstance(node.args[0], (ast.List, ast.Tuple)):
        return None
    elts = node.args[0].elts
    first = elts[0] if elts else None
    if isinstance(first, ast.Constant) and first.value == "git":
        return list(elts)
    return None


def _git_without_env(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA007: a git subprocess given no `env` keyword (nor `**kwargs` that
    could carry one)."""
    bare = _subprocess_names(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _git_argv(node, bare) is None:
            continue
        if any(kw.arg in ("env", None) for kw in node.keywords):
            continue
        yield (
            node.lineno,
            "CQA007",
            (
                "git runs with the caller's GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE; "
                "pass env= without the repository-location variables"
            ),
        )


def _git_options(
    words: list[str | None],
) -> tuple[str | None, set[str], set[str]]:
    """Split a git argv (after "git") into its subcommand, the long options
    after it (name only, before any `=`) and the letters of its short
    options. Global options' values are skipped; reading stops at `--`, so
    a path operand is never read as a flag; a short cluster stops at a
    letter whose value is attached (`-Ssize` gives only `S`). A word that is
    not a literal is skipped."""
    rest = iter(words)
    subcommand = None
    for word in rest:
        if word in _GIT_VALUE_OPTIONS:
            next(rest, None)
            continue
        if word is None or word.startswith("-"):
            continue
        subcommand = word
        break
    long: set[str] = set()
    letters: set[str] = set()
    for word in rest:
        if word == "--":
            break
        if word is None or not word.startswith("-") or word == "-":
            continue
        if word.startswith("--"):
            long.add(word.split("=", 1)[0])
            continue
        for letter in word[1:]:
            letters.add(letter)
            if letter in _GIT_SHORT_VALUE_LETTERS:
                break
    return subcommand, long, letters


def _git_listing_without_z(tree: ast.AST) -> Iterator[tuple[int, str, str]]:
    """CQA008: a git argv literal that lists paths and has no `-z`. An argv
    with a `*args` splice is skipped: the flag may be inside it."""
    bare = _subprocess_names(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        elts = _git_argv(node, bare)
        if elts is None or any(isinstance(e, ast.Starred) for e in elts):
            continue
        words: list[str | None] = [
            e.value
            if isinstance(e, ast.Constant) and isinstance(e.value, str)
            else None
            for e in elts[1:]
        ]
        subcommand, long, letters = _git_options(words)
        if "z" in letters or "--null" in long:
            continue
        listing = (
            subcommand in _GIT_LISTING_COMMANDS
            or bool(long & {"--name-only", "--name-status"})
            or (
                subcommand == "status"
                and ("s" in letters or bool(long & {"--porcelain", "--short"}))
            )
        )
        if listing:
            yield (
                node.lineno,
                "CQA008",
                (
                    f"`git {subcommand}` lists paths without -z, so a path git "
                    "quotes is split into a name that does not exist"
                ),
            )


def tracked_python_files(root: Path = ROOT, within: str = ".") -> list[str]:
    """Every tracked `.py` path under the directory `within`, relative to the
    repo root."""
    result = subprocess.run(
        ["git", "--literal-pathspecs", "ls-files", "-z", "--", within],
        cwd=root,
        env=git_env(),
        capture_output=True,
        check=True,
    )
    return [p for p in result.stdout.decode("utf-8").split("\0") if p.endswith(".py")]


def _python_files(args: Sequence[str], root: Path) -> list[str]:
    """The Python files the given paths name: a directory stands for the
    tracked ones under it. Raises FileNotFoundError for a path that does not
    exist, since a mistyped name would otherwise read as clean."""
    paths: list[str] = []
    for arg in args:
        target = root / arg
        if target.is_dir():
            paths.extend(tracked_python_files(root, arg))
        elif not target.exists():
            raise FileNotFoundError(f"no such file or directory: {arg}")
        elif arg.endswith(".py"):
            paths.append(arg)
    return list(dict.fromkeys(paths))


def check_paths(paths: Sequence[str], root: Path = ROOT) -> list[Hit]:
    """Every hit across the given repo-relative (or absolute) paths."""
    hits: list[Hit] = []
    for path in paths:
        text = (root / path).read_text(encoding="utf-8")
        hits.extend(check_source(text, path))
    return hits


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = ROOT
    try:
        paths = _python_files(args, root) if args else tracked_python_files(root)
        hits = check_paths(paths, root)
    except (
        OSError,
        UnicodeDecodeError,
        SyntaxError,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"pattern_checks: cannot check: {exc}", file=sys.stderr)
        return 2
    if not paths:
        print("pattern_checks: no Python file to check", file=sys.stderr)
    for hit in hits:
        print(hit)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
