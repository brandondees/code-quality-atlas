# SPDX-License-Identifier: MIT
"""Every decision the repo cites by id (`D1262`) names a record that exists.

A runbook, README or code comment that cites `D<n>` sends a reader to the
decision log: a legacy entry in `docs/open-questions.md` (`- **D<n> — `) or,
from 2026-12-04, `docs/decisions/d<n>.md`. A change that cites its own
decision but forgets to add the fragment leaves a dangling pointer; this
test turns that into a red `tests` job, which reviews (service and routine)
read as CI evidence. It was added after a review of #1262 missed exactly
this: the cite sat in a runbook, not in the PR body (D1330).

Not scanned: the session logs and their archives, `.claude/` and `collapsed/`
(generated mirrors) and this file. `ALLOWED` names cites that look like an id
and are not one, each with its reason.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CITE = re.compile(r"(?<![\w.])D(\d{1,4})(?![\w.])")
_LEGACY_ENTRY = re.compile(r"^- \*\*D(\d+) — ", re.MULTILINE)
_SUFFIXES = (".py", ".md", ".toml", ".yaml", ".yml", ".json")
_SELF = {
    "tests/test_decision_citations_resolve.py",
    "tests/test_decision_updates_are_appended.py",
}
_SKIP = ("session-log", "eval-hardening", ".claude/", "collapsed/")
# id -> why a cite of it is not a dangling pointer.
ALLOWED = {
    72: "reserved id: D69 names D72 as held for #714, which landed elsewhere",
    417: "Mozilla bug-tracker style id in a quoted reference, not a decision",
    959: "d1284.md's 'D959's issue' means issue #959; a fragment cannot be edited",
}


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return [
        f
        for f in out.splitlines()
        if f.endswith(_SUFFIXES) and not any(s in f for s in _SKIP) and f not in _SELF
    ]


def _known_ids() -> set[int]:
    legacy = (ROOT / "docs/open-questions.md").read_text(encoding="utf-8")
    ids = {int(m) for m in _LEGACY_ENTRY.findall(legacy)}
    for path in (ROOT / "docs/decisions").glob("d*.md"):
        m = re.fullmatch(r"d(\d+)\.md", path.name)
        if m:
            ids.add(int(m.group(1)))
    return ids


def dangling(known: set[int], files: dict[str, str]) -> dict[int, list[str]]:
    """Cited ids no record backs, with the files that cite them."""
    found: dict[int, list[str]] = {}
    for name, text in files.items():
        for m in _CITE.finditer(text):
            n = int(m.group(1))
            if n not in known and n not in ALLOWED and name not in found.get(n, []):
                found.setdefault(n, []).append(name)
    return found


def test_every_cited_decision_has_a_record():
    files = {
        f: (ROOT / f).read_text(encoding="utf-8", errors="ignore") for f in _tracked()
    }
    missing = dangling(_known_ids(), files)
    assert not missing, (
        "cited decision ids with no record (add docs/decisions/d<PR>.md, or "
        "fix the cite): "
        + "; ".join(f"D{n} in {', '.join(fs)}" for n, fs in sorted(missing.items()))
    )


def test_a_cite_with_no_record_is_reported_and_an_allowed_one_is_not():
    files = {"runbook.md": "see D1262 and D72 and D5.", "a.py": "# D1262 again"}
    assert dangling({5}, files) == {1262: ["runbook.md", "a.py"]}


def test_a_cite_inside_a_longer_token_is_not_a_cite():
    assert dangling(set(), {"a.md": "ID9999X D1.5 pD12 CD7"}) == {}
