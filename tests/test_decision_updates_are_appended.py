# SPDX-License-Identifier: MIT
"""The decision log's append-only rule, where a review can actually catch a
violation: every decision entry present on the base must carry the base's
whole text -- its first line plus its continuation lines -- as a
byte-identical prefix, with any update appended after the entry's last line,
and a branch that leaves an entry alone passes unchanged. A stray edit inside
a frozen body -- a lost bold marker, a reworded sentence, a changed
sub-bullet -- fails here, not only in review.

An entry is a bullet in the house heading shape `- **D<n> — ` (the later
sections use other bullet shapes, such as `- **D7 portability.**`, which are
not decision entries and do not shadow one), plus every following line up to
the next top-level bullet or heading: indented sub-bullets, and blank-line
separated paragraphs that keep the indent. Two entries claiming one id fail
rather than letting the later line win.

Entries live in two places under the same rule: the legacy list in
`docs/open-questions.md` (`D1` onward) and, for decisions from 2026-12-04,
one file per decision under `docs/decisions/` (`d<PR>.md`, the id being the
landing PR's number, or the first proposing PR's when a closed branch is
reopened under a new one, as the Decisions preamble says). The fragment arm adds two more enforced properties: a
fragment present on the base survives as a byte-identical prefix of its
branch copy, and a fragment's id must match its own file name -- so a
renamed-away id or a stray `README.md` in the folder fails, not only an
edited body.

The base, per trigger:

- a pull request's merge ref: the merge commit's first parent (`HEAD^1`),
  the pull request's base tip (`fetch-depth: 2` keeps it); `origin/main`
  when the checkout has it names the same base tip;
- a `push` or `schedule` run of `main`: `HEAD^1`, main's previous tip, so a
  merge or squash commit is compared with what main was before it; a rebase
  merge of several commits compares only with the last commit's parent --
  the earlier commits of the series were already gated by the pull
  request's own merge-ref run, and a later push run compares from the new
  tip;
- a developer checkout: `origin/main`.

Under CI a missing base is a failure, not a skip: the guard must run where
the gate runs. A `git revert` of a merged append fails the guard by design:
record the reversal as an appended update, never by unwriting the entry.
(Reverting the change that added this guard passes, because the revert
deletes the test with it.)"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOC = "docs/open-questions.md"
DECISIONS_DIR = "docs/decisions"
_FETCH_HINT = "if the base looks stale, run `git fetch origin main` and re-run"
_ENTRY_HEADING = re.compile(r"^- \*\*D(?P<id>\d+) — ")
_FRAGMENT_NAME = re.compile(r"^" + DECISIONS_DIR + r"/d(?P<num>\d+)\.md$")


def _under_ci() -> bool:
    return bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))


def _read() -> str:
    return (ROOT / DOC).read_text(encoding="utf-8")


def _base_refs(under_ci: bool) -> list[str]:
    """The git refs to try for the base, in order. Under CI `HEAD^1` comes
    first: on a push or schedule checkout, `origin/main` names the commit
    being pushed (the checkout's own HEAD), which would compare the log
    with itself."""
    return ["HEAD^1", "origin/main"] if under_ci else ["origin/main"]


def _base_doc() -> str | None:
    """The base branch's decision log, or None when no base is readable
    and the run is not under CI."""
    if not (ROOT / ".git").exists():
        return None
    for ref in _base_refs(_under_ci()):
        text = _base_ref_file(ref, DOC)
        if text is not None:
            return text
    return None


def _base_ref_file(ref: str, path: str) -> str | None:
    """One file's text as of `ref`, or None when the read fails."""
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def _base_fragment_texts() -> dict[str, str] | None:
    """The base branch's decision fragments, by path, or None when no base
    is readable and the run is not under CI. `ls-tree` on a ref without the
    folder lists nothing and returns 0, which is a base with no fragments,
    not a missing base. A fragment the ref lists but cannot then read makes
    that ref unreadable -- the search moves to the next ref, and to None
    when none can read every fragment it lists -- so a base fragment is
    never silently dropped from the checked set."""
    if not (ROOT / ".git").exists():
        return None
    for ref in _base_refs(_under_ci()):
        listing = subprocess.run(
            ["git", "ls-tree", "-r", "-z", "--name-only", ref, DECISIONS_DIR],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=False,
        )
        if listing.returncode != 0:
            continue
        texts: dict[str, str] = {}
        readable = True
        for path in [
            line for line in listing.stdout.split("\0") if line.endswith(".md")
        ]:
            text = _base_ref_file(ref, path)
            if text is None:
                readable = False
                break
            texts[path] = text
        if readable:
            return texts
    return None


def _current_fragments() -> dict[str, str]:
    """The working tree's decision fragments, by path from the repo root."""
    folder = ROOT / DECISIONS_DIR
    if not folder.is_dir():
        return {}
    return {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(folder.rglob("*.md"))
    }


def _is_toplevel_boundary(line: str) -> bool:
    """Whether `line` ends an entry's block: a top-level bullet, a heading,
    or any other non-indented text. A blank line is not a boundary on its
    own; the block stays open while indented lines keep coming."""
    return bool(line) and not line.startswith((" ", "\t"))


def _entries(doc: str) -> tuple[dict[str, str], list[str]]:
    """Every decision entry of the log, by id, as its whole block: the
    heading line (`- **D<n> — `) plus its continuation lines, up to the
    next top-level bullet or heading. Returns the entries and the ids two
    or more blocks claim, which the caller fails on."""
    entries: dict[str, str] = {}
    duplicates: list[str] = []
    lines = doc.split("\n")
    i = 0
    while i < len(lines):
        match = _ENTRY_HEADING.match(lines[i])
        if match is None:
            i += 1
            continue
        did = f"D{match.group('id')}"
        block = [lines[i]]
        i += 1
        while i < len(lines):
            line = lines[i]
            if _is_toplevel_boundary(line):
                break
            if not line:
                # A blank line stays in the block only while the next
                # non-blank line keeps the indent (D31's paragraph); a
                # blank before a top-level bullet or heading ends it.
                following = next(
                    (candidate for candidate in lines[i + 1 :] if candidate.strip()),
                    "",
                )
                if not following or _is_toplevel_boundary(following):
                    break
            block.append(line)
            i += 1
        text = "\n".join(block)
        if did in entries:
            duplicates.append(did)
        else:
            entries[did] = text
    return entries, duplicates


def _violation(frozen: str, current: str) -> str | None:
    """Why `current` breaks the append-only rule against `frozen`, or None.
    An unchanged entry is fine: after this PR merges, most branches leave
    most entries alone."""
    if not current.startswith(frozen):
        return (
            "the frozen body was edited: the base entry must be a "
            "byte-identical prefix, with any update appended after the "
            "entry's last line"
        )
    appended = current[len(frozen) :]
    if appended and not appended.startswith(("\n", " ")):
        return (
            "the update is spliced into the frozen text, not appended as "
            "text after the entry's last line"
        )
    return None


def _failures(base_doc: str, current_doc: str) -> list[str]:
    """Every append-only violation of `current_doc` against `base_doc`."""
    base_entries, base_duplicates = _entries(base_doc)
    current_entries, current_duplicates = _entries(current_doc)
    failures = [
        f"{did}: two entries claim this id"
        for did in sorted(set(base_duplicates) | set(current_duplicates))
    ]
    for did, frozen in sorted(base_entries.items()):
        current = current_entries.get(did)
        if current is None:
            failures.append(f"{did}: the entry exists on the base and was removed")
            continue
        problem = _violation(frozen, current)
        if problem is not None:
            failures.append(f"{did}: {problem}")
    return failures


def _fragment_failures(base: dict[str, str], current: dict[str, str]) -> list[str]:
    """Every fragment-guard violation of `current` against `base`: a base
    fragment removed or edited in place, a file name that is not
    `d<number>.md`, a fragment without exactly one entry, an entry whose id
    disagrees with its file name, one id claimed by two fragments, and an
    id colliding with a legacy entry in the log itself."""
    failures: list[str] = []
    legacy, _ = _entries(_read())
    for path in sorted(base):
        text = current.get(path)
        if text is None:
            failures.append(f"{path}: the fragment exists on the base and was removed")
            continue
        problem = _violation(base[path], text)
        if problem is not None:
            failures.append(f"{path}: {problem}")
    seen: dict[str, str] = {}
    for path in sorted(current):
        match = _FRAGMENT_NAME.match(path)
        if match is None:
            failures.append(f"{path}: fragment files are named d<PR>.md")
            continue
        expected = f"D{match.group('num')}"
        entries, duplicates = _entries(current[path])
        if duplicates or len(entries) != 1:
            failures.append(f"{path}: a fragment carries exactly one decision entry")
            continue
        did = next(iter(entries))
        if did != expected:
            failures.append(
                f"{path}: the entry claims {did}; the file name names {expected}"
            )
        if did in legacy:
            failures.append(f"{path}: {did} collides with a legacy entry in {DOC}")
        if did in seen:
            failures.append(f"{path}: {did} is claimed by {seen[did]} too")
        else:
            seen[did] = path
    return failures


def test_every_decision_entry_appends_to_its_frozen_body() -> None:
    """The guard itself: every entry the base has -- first line and
    continuation lines -- the branch carries as a byte-identical prefix
    plus at most appended text; an unchanged entry passes (review round 6,
    B1)."""
    base = _base_doc()
    if base is None:
        if _under_ci():
            pytest.fail(
                "no readable base for the decision-log append-only guard; "
                "the guard must run where the gate runs"
            )
        pytest.skip("no base branch text is readable here")
    failures = _failures(base, _read())
    message = ""
    if failures:
        message = "the append-only rule is violated:\n" + "\n".join(failures)
        if not _under_ci():
            message += f"\n({_FETCH_HINT}.)"
    assert not failures, message


def test_an_unchanged_entry_passes_and_an_edited_one_fails() -> None:
    """Review round 6, B1, at the rule's own level: an unchanged entry
    passes, an appended update passes, and an edit anywhere in the frozen
    body -- truncated, reworded, or a lost bold marker -- fails."""
    entries, _duplicates = _entries(_read())
    entry = entries["D42"]
    assert _violation(entry, entry) is None
    assert _violation(entry, entry + " **Update (later):** more.") is None
    assert _violation(entry, entry[:-2]) is not None
    assert _violation(entry, "reworded. " + entry) is not None
    assert _violation(entry, entry + "Update (later): no space.") is not None


def test_the_ci_base_order_pins_the_merge_parent_first() -> None:
    """Review round 7, m4: under CI the merge commit's first parent is the
    base tried first (a push or schedule checkout's `origin/main` names
    the commit being pushed, which would compare the log with itself); a
    developer checkout uses `origin/main` alone."""
    assert _base_refs(True) == ["HEAD^1", "origin/main"]
    assert _base_refs(False) == ["origin/main"]


def test_a_removed_entry_fails_the_guard() -> None:
    """Review round 7, m4: an entry the base has and the branch dropped is
    a violation, not silence."""
    base = "- **D7 — Real entry.** Text.\n- **D8 — Another.** Text.\n"
    current = "- **D8 — Another.** Text.\n"
    problems = _failures(base, current)
    assert problems == ["D7: the entry exists on the base and was removed"]


def test_a_missing_base_fails_closed_under_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review round 7, m4; hardened round 8, m5: under CI a base that
    cannot be read fails the guard instead of skipping it (round 5, m1's
    regression is pinned). A `pytest.skip` escaping as a Skipped outcome
    would leave the suite green, so the outcome's exact type is asserted:
    it must be a failure, with the guard's message."""
    import sys

    guard = sys.modules[__name__]

    monkeypatch.setattr(guard, "_base_doc", lambda: None)
    monkeypatch.setattr(guard, "_under_ci", lambda: True)
    with pytest.raises(BaseException) as raised:
        guard.test_every_decision_entry_appends_to_its_frozen_body()
    # A skip-instead-of-fail regression raises Skipped, which pytest would
    # report as a skip and the suite would stay green; assert it is a
    # failure and that it is this rule's failure.
    assert raised.type is pytest.fail.Exception, f"the guard raised {raised.type}"
    assert "the guard must run" in str(raised.value)


def test_a_shadow_bullet_does_not_shadow_the_real_entry() -> None:
    """Review round 7, m3: a later section's `- **D7 portability.**` bullet
    is not a decision entry (no ` — ` heading), so it cannot shadow the
    real D7, and editing the real D7 fails."""
    base = "- **D7 — Real entry.** The frozen text.\n"
    current = (
        "- **D7 — Real entry.** The frozen text.\n"
        "A heading between sections.\n"
        "- **D7 portability.** A later-section bullet.\n"
        "  its own continuation line\n"
    )
    assert _failures(base, current) == []
    reworded = current.replace("The frozen text.", "The edited text.")
    problems = _failures(base, reworded)
    assert len(problems) == 1 and problems[0].startswith("D7: the frozen body")


def test_a_continuation_line_edit_fails_the_guard() -> None:
    """Review round 7, m3: an entry is its heading plus its continuation
    lines (indented sub-bullets and blank-separated paragraphs), so an
    edit inside a sub-bullet fails, and the unchanged block -- blank
    separators included -- passes."""
    base = (
        "- **D31 — An entry.** The frozen text.\n"
        "  - sub-bullet one\n"
        "  - sub-bullet two\n"
        "\n"
        "  A paragraph after the blank line.\n"
    )
    assert _failures(base, base) == []
    edited = base.replace("sub-bullet one", "sub-bullet ONE")
    problems = _failures(base, edited)
    assert len(problems) == 1 and problems[0].startswith("D31: the frozen body")
    # Review round 8, m6: the paragraph after the blank line is part of
    # the block too, so an edit inside it fails; a parser that ends the
    # block at the blank line would pass it and unguard the paragraph.
    edited_paragraph = base.replace(
        "A paragraph after the blank line.", "A paragraph EDITED."
    )
    problems = _failures(base, edited_paragraph)
    assert len(problems) == 1 and problems[0].startswith("D31: the frozen body")


def test_a_duplicate_id_fails_the_guard() -> None:
    """Review round 7, m3: two blocks claiming one id fail, rather than
    the later block silently winning."""
    base = "- **D7 — Real.** Text.\n"
    current = "- **D7 — Real.** Text.\n- **D7 — A second block.** More.\n"
    problems = _failures(base, current)
    assert problems == ["D7: two entries claim this id"]


def test_the_d58_entry_grows_only_at_the_end() -> None:
    """D58 while it is not yet on the base: its updates must still be
    append-only paragraphs in order -- the adoption update first, then
    corrections, with room for later legitimate appends (review round 5,
    n1). Once D58 is on the base, the general guard watches its frozen
    body too."""
    line = _entries(_read())[0]["D58"]
    update = line.index("**Update (2026-11-14")
    first_correction = line.index("**Correction (2026-11-14")
    assert update < first_correction, "the updates are out of order"
    assert line.count("**Update (2026-11-14") >= 1
    assert line.count("**Correction (2026-11-14") >= 2
    # Later corrections must keep the append order: the last one sits
    # after the first.
    assert line.rindex("**Correction (2026-11-14") >= first_correction


def test_every_decision_fragment_appends_and_carries_its_own_id() -> None:
    """The fragment arm's own guard, run against the base: every fragment
    the base has survives as a byte-identical prefix, and every fragment in
    the working tree -- base's or new -- names exactly its own id (the
    file-name rule, the one-entry rule, no id twice, no id colliding with
    a legacy entry). Without a readable base outside CI the id half still
    runs against an empty base and its failures still fail the test; when
    it passes, the test then reports a skip that names the prefix half as
    not run, instead of a pass. Under CI a missing base fails, same as the
    legacy guard."""
    base = _base_fragment_texts()
    base_missing = base is None
    if base is None:
        if _under_ci():
            pytest.fail(
                "no readable base for the decision-fragment guard; "
                "the guard must run where the gate runs"
            )
        base = {}
    failures = _fragment_failures(base, _current_fragments())
    message = ""
    if failures:
        message = "the decision-fragment guard is violated:\n" + "\n".join(failures)
        if not _under_ci():
            message += f"\n({_FETCH_HINT}.)"
    assert not failures, message
    if base_missing:
        pytest.skip(
            "no base branch text is readable here: the fragment prefix half "
            "did not run (the id half passed)"
        )


def test_the_fragment_guard_accepts_a_new_fragment_and_an_appended_update() -> None:
    """At the rule's own level: a fragment the base has passes unchanged,
    its appended update passes, and a brand-new fragment passes -- the two
    moves a legitimate PR makes."""
    base = {"docs/decisions/d991.md": "- **D991 — Real.** Text.\n"}
    current = {
        "docs/decisions/d991.md": (
            "- **D991 — Real.** Text.\n  **Update (later):** more.\n"
        ),
        "docs/decisions/d992.md": "- **D992 — New.** Text.\n",
    }
    assert _fragment_failures(base, current) == []


def test_an_edited_or_removed_fragment_fails_the_guard() -> None:
    """A fragment edited in place fails with the frozen-body rule, and a
    base fragment the branch dropped fails as removed."""
    base = {
        "docs/decisions/d991.md": "- **D991 — Real.** Text.\n",
        "docs/decisions/d992.md": "- **D992 — Kept.** Text.\n",
    }
    edited = {"docs/decisions/d991.md": "- **D991 — Real.** The edited text.\n"}
    problems = _fragment_failures(base, {**base, **edited})
    assert problems == [
        (
            "docs/decisions/d991.md: the frozen body was edited: the base entry "
            "must be a byte-identical prefix, with any update appended after "
            "the entry's last line"
        )
    ]
    only_first = {"docs/decisions/d991.md": base["docs/decisions/d991.md"]}
    problems = _fragment_failures(base, only_first)
    assert problems == [
        "docs/decisions/d992.md: the fragment exists on the base and was removed"
    ]


def test_a_fragment_away_from_its_own_number_fails_the_guard() -> None:
    """The id rules: an entry claiming a number its file name does not
    carry fails, a file name that is not `d<PR>.md` fails, and one id
    claimed by two fragments fails rather than letting either win."""
    misnamed = {
        "docs/decisions/d991.md": "- **D993 — Real.** Text.\n",
    }
    problems = _fragment_failures({}, misnamed)
    assert problems == [
        "docs/decisions/d991.md: the entry claims D993; the file name names D991"
    ]
    stray = {"docs/decisions/readme.md": "# The folder\n"}
    problems = _fragment_failures({}, stray)
    assert problems == ["docs/decisions/readme.md: fragment files are named d<PR>.md"]
    nested = {"docs/decisions/nested/d991.md": "- **D991 — Real.** Text.\n"}
    problems = _fragment_failures({}, nested)
    assert problems == [
        "docs/decisions/nested/d991.md: fragment files are named d<PR>.md"
    ]
    two_files = {
        "docs/decisions/d991.md": "- **D991 — Real.** Text.\n",
        "docs/decisions/d992.md": "- **D991 — Also here.** Text.\n",
    }
    problems = _fragment_failures({}, two_files)
    assert problems == [
        "docs/decisions/d992.md: the entry claims D991; the file name names D992",
        "docs/decisions/d992.md: D991 is claimed by docs/decisions/d991.md too",
    ]


def test_a_fragment_with_two_entries_fails_the_guard() -> None:
    """A fragment carries exactly one decision entry: a second entry in the
    same file fails rather than silently passing the first."""
    two_entries = {
        "docs/decisions/d991.md": (
            "- **D991 — Real.** Text.\n- **D992 — Also here.** Text.\n"
        )
    }
    problems = _fragment_failures({}, two_entries)
    assert problems == [
        "docs/decisions/d991.md: a fragment carries exactly one decision entry"
    ]


def test_a_fragment_colliding_with_a_legacy_entry_fails_the_guard() -> None:
    """A fragment whose id collides with a legacy entry in the log itself
    (D42 exists there) fails, so a fragment can never fork an id the list
    below already owns."""
    colliding = {"docs/decisions/d42.md": "- **D42 — Real.** Text.\n"}
    problems = _fragment_failures({}, colliding)
    assert problems == [
        (
            "docs/decisions/d42.md: D42 collides with a legacy entry in "
            "docs/open-questions.md"
        )
    ]


def test_an_entryless_fragment_fails_the_guard() -> None:
    """The realistic first-draft mistake, at the rule's own level: a file
    that is only the `# D<n> — title` heading with no entry bullet beneath
    it carries zero entries, which is not the one entry a fragment must
    carry."""
    heading_only = {"docs/decisions/d991.md": "# D991 — A title\n"}
    problems = _fragment_failures({}, heading_only)
    assert problems == [
        "docs/decisions/d991.md: a fragment carries exactly one decision entry"
    ]


def test_the_fragment_guard_accepts_the_real_fragment_shape() -> None:
    """A fragment shaped like the real one -- `# D<n> — title` heading,
    blank line, then the entry bullet -- parses as its one entry, so the
    heading never shadows or splits the block the guard reads; and the
    block the parser builds swallows an appended Update, base to grown,
    as part of that one entry's text."""
    fragment = "# D991 — The real shape\n\n- **D991 — Real.** Text.\n"
    grown = fragment + "\n  **Update (later):** more.\n"
    assert (
        _fragment_failures(
            {"docs/decisions/d991.md": fragment}, {"docs/decisions/d991.md": grown}
        )
        == []
    )
    entries, duplicates = _entries(grown)
    assert not duplicates and list(entries) == ["D991"]
    assert "**Update (later):**" in entries["D991"]


def test_a_missing_base_fails_the_fragment_guard_closed_under_ci(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fragment arm's own fail-closed twin of the legacy guard's
    missing-base test: under CI a base that cannot be read fails the guard
    instead of skipping it, and the failure is the guard's own failure --
    a `pytest.skip` escaping as a Skipped outcome would leave the suite
    green, so the outcome's exact type is asserted."""
    import sys

    guard = sys.modules[__name__]

    monkeypatch.setattr(guard, "_base_fragment_texts", lambda: None)
    monkeypatch.setattr(guard, "_under_ci", lambda: True)
    with pytest.raises(BaseException) as raised:
        guard.test_every_decision_fragment_appends_and_carries_its_own_id()
    assert raised.type is pytest.fail.Exception, f"the guard raised {raised.type}"
    assert "the guard must run" in str(raised.value)


def test_a_missing_base_outside_ci_skips_the_fragment_guard_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside CI a base that cannot be read ends the fragment guard as a
    skip that names the prefix half as not run, the same outcome the legacy
    guard reports there (issue #1006). A guard that fell back to an empty
    base and returned would pass here with the prefix half never run, and
    this test would fail on the missing skip. The guard runs its id half on
    the working tree's real fragments first, so this pins the skip for a
    tree whose fragments pass that half."""
    import sys

    guard = sys.modules[__name__]

    monkeypatch.setattr(guard, "_base_fragment_texts", lambda: None)
    monkeypatch.setattr(guard, "_under_ci", lambda: False)
    with pytest.raises(BaseException) as raised:
        guard.test_every_decision_fragment_appends_and_carries_its_own_id()
    assert raised.type is pytest.skip.Exception, f"the guard raised {raised.type}"
    assert "the fragment prefix half did not run" in str(raised.value)


def test_a_missing_base_outside_ci_still_fails_on_a_bad_fragment_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The skip above never hides the id half: with no readable base
    outside CI, a working-tree fragment whose entry claims another file's
    id fails the guard as an assertion, not a skip. A guard that skipped
    as soon as the base was missing would raise Skipped here."""
    import sys

    guard = sys.modules[__name__]

    monkeypatch.setattr(guard, "_base_fragment_texts", lambda: None)
    monkeypatch.setattr(guard, "_under_ci", lambda: False)
    monkeypatch.setattr(
        guard,
        "_current_fragments",
        lambda: {"docs/decisions/d991.md": "- **D992 — Misnamed.** Text.\n"},
    )
    with pytest.raises(BaseException) as raised:
        guard.test_every_decision_fragment_appends_and_carries_its_own_id()
    assert raised.type is AssertionError, f"the guard raised {raised.type}"
    assert "the entry claims D992" in str(raised.value)


def test_an_unreadable_base_fragment_is_not_silently_dropped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A base that lists a fragment it then cannot read is an unreadable
    base (None), not a base minus that fragment: the silent drop would skip
    exactly that fragment's prefix check. The fake fabricates the whole
    exchange -- the listing and the failed read are both its own outputs,
    with no real git call involved -- and the root is a temporary folder
    holding a `.git` entry, so the helper's no-`.git` early return, which
    also answers None, is not the path taken. The recorded calls show a
    listing ran and one read was attempted per listing, so the None
    comes from a failed read; which path was read, and in what order,
    is not asserted."""
    import sys
    from types import SimpleNamespace

    guard = sys.modules[__name__]
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(guard, "ROOT", tmp_path)
    calls: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> object:
        calls.append(args)
        if args[:3] == ["git", "ls-tree", "-r"]:
            return SimpleNamespace(
                returncode=0, stdout="docs/decisions/fabricated.md\0"
            )
        if args[:2] == ["git", "show"] and args[2].endswith("fabricated.md"):
            return SimpleNamespace(returncode=1, stdout="", stderr="nope")
        raise AssertionError(f"unexpected real git call under the fake: {args}")

    monkeypatch.setattr(guard.subprocess, "run", fake_run)
    assert guard._base_fragment_texts() is None
    listings = [args for args in calls if args[:3] == ["git", "ls-tree", "-r"]]
    reads = [args for args in calls if args[:2] == ["git", "show"]]
    assert listings, "no listing ran: the None came from somewhere else"
    assert len(reads) == len(listings), "a listed fragment's read was not attempted"
