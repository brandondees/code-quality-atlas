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
argument positionally or by keyword, so a new reader cannot reintroduce
the fallthrough. Tests are exempt: a test's default-limits call is a
pin on the default, not a run's boundary."""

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


def _production_modules() -> list[Path]:
    return sorted(PACKAGE.glob("*.py"))


def test_every_source_archive_check_passes_the_limits():
    failures: list[str] = []
    for path in _production_modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else None
            if name not in CHECKS:
                continue
            index, keywords = CHECKS[name]
            passed = len(node.args) > index or any(
                kw.arg in keywords for kw in node.keywords
            )
            if not passed:
                failures.append(f"{path.relative_to(ROOT)}:{node.lineno}: {name}()")
    assert not failures, (
        "these source-archive checks fall back to the module default "
        "instead of the run's configured limits object -- a deployment's "
        "raised cap is re-narrowed at exactly there:\n" + "\n".join(failures)
    )
