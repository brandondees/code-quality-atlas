# SPDX-License-Identifier: MIT
"""Every decision the repo cites by id (`D1262`) names a record that exists.

A runbook, README or code comment that cites `D<n>` sends a reader to the
decision log: a legacy entry in `docs/open-questions.md` (`- **D<n> — `) or,
from 2026-12-04, `docs/decisions/d<n>.md`. A change that cites its own
decision but forgets to add the fragment leaves a dangling pointer; this
test turns that into a red `tests` job, which reviews (service and routine)
read as CI evidence. It was added after a review of #1262 missed exactly
this: the cite sat in a runbook, not in the PR body (D1322).

Scanned: every tracked text file (any suffix; a file with a NUL byte or over
1 MiB is skipped as not prose). Not scanned: the session logs and their
archives, the eval-hardening campaign log, `.claude/` and `collapsed/` (generated
mirrors), and this file and `test_decision_updates_are_appended.py` (their
fixtures cite made-up ids). `ALLOWED` names cites that look like an id and
are not one, each with its reason. The CI job `decision-citations` runs this file on every PR and push, outside the
`python` path filter, so a docs-only PR still runs it.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_CITE = re.compile(r"(?<![\w.])D(\d+)(?!\w|\.\w)")
_LEGACY_ENTRY = re.compile(r"^- \*\*D(\d+) — ", re.MULTILINE)
_MAX_BYTES = 1 << 20
_SELF = {
    "tests/test_decision_citations_resolve.py",
    "tests/test_decision_updates_are_appended.py",
}
_SKIP_PREFIXES = (".claude/", "collapsed/")
# Log files by file name, not by any directory that shares a word with them.
_SKIP_NAME = re.compile(r"(?:^|/)(?:session-log|eval-hardening-campaign-log)[^/]*$")
# id -> why a cite of it is not a dangling pointer.
ALLOWED = {
    72: "reserved id: D69 names D72 as held for #714, which landed elsewhere",
    417: "Mozilla bug-tracker style id in a quoted reference, not a decision",
    959: "d1284.md's 'D959's issue' means issue #959; a fragment cannot be edited",
}


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return [
        f
        for f in out.split("\0")
        if f
        and not f.startswith(_SKIP_PREFIXES)
        and not _SKIP_NAME.search(f)
        and f not in _SELF
    ]


def _text(name: str) -> str:
    raw = (ROOT / name).read_bytes()
    if len(raw) > _MAX_BYTES or b"\0" in raw:
        return ""
    return raw.decode("utf-8", errors="ignore")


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
    files = {f: _text(f) for f in _tracked() if (ROOT / f).is_file()}
    missing = dangling(_known_ids(), files)
    assert not missing, (
        "cited decision ids with no record (add docs/decisions/d<PR>.md, or "
        "fix the cite): "
        + "; ".join(f"D{n} in {', '.join(fs)}" for n, fs in sorted(missing.items()))
    )


def test_a_cite_with_no_record_is_reported_and_an_allowed_one_is_not():
    files = {"runbook.md": "see D1262 and D72 and D5.", "a.py": "# D1262 again"}
    assert dangling({5}, files) == {1262: ["runbook.md", "a.py"]}


def test_a_cite_that_ends_a_sentence_is_reported():
    files = {"r.md": "Decided in D1262.", "s.md": "(see D1263), and D1264."}
    assert set(dangling(set(), files)) == {1262, 1263, 1264}


def test_a_cite_inside_a_longer_token_is_not_a_cite():
    assert dangling(set(), {"a.md": "ID9999X D1.5 pD12 CD7"}) == {}
