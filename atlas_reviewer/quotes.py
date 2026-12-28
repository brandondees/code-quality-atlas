# SPDX-License-Identifier: MIT
"""Quote checks (D31, D34 (2); `synthesis.md`'s quote-the-line gate). Pure
apart from reading the head tarball in memory.

A `file:line` finding is verified only when its evidence is the cited
lines of the head file, or among the PR diff's removed lines of that file
(code the PR deletes is not in the head). The head files are the changed
ones plus, through `with_head_files`, any file the lens read at head. The cited span is the quote's
own line count: one line of evidence needs `start == end`, and several
lines need a range of that many lines — a wider cited range matches only
where the drifted window below puts the quote, never anywhere inside it.
A range
that runs past the end of the file is not trimmed to the file and
searched, since that would let a quote match anywhere in it. A whole-file
finding is verified when the path is in the head tree or the diff. A
design reference has no line to quote. Anything else is unverified and
never reported as a verified finding.

Matching collapses internal whitespace and strips the ends of a line,
so indentation, line endings and a doubled space do not decide it. A
one-line quote may be a fragment of that one cited line, but a fragment
shorter than `MIN_FRAGMENT_CHARS` non-space characters must be the whole
line, so a quote such as `}` cannot pass by luck. A quote of several
lines must be those cited lines, after that whitespace collapse. A quote
of whole lines whose text is at least `MIN_FRAGMENT_CHARS` non-space
characters may also match `len(quote)` consecutive head lines starting
within `tolerance` lines of the citation's first line (D64 amends D40's
span rule and D47's drift search: the quote's own line count sets the
searched span, and the window is `QUOTE_TOLERANCE` lines by default).
That match is tagged as drifted, and
the verified finding's location becomes the matched head lines, so the
location names the lines that hold the quote. A shorter quote, including
`}`, does not get that search. A quote that matches nowhere in that
window is then searched for in the whole head file, whole line or
fragment (at least `MIN_FRAGMENT_CHARS` non-space characters): its only
occurrence becomes the location, and among several the nearest one does
when the rest are at least twice as far and it is within
`RELOCATE_NEAREST_LINES`. Equally near occurrences stay unverified, and
the reason names the lines so the repair turn can pick one. A tolerance of
0 turns this off with the window. Removed lines match within one run of consecutive `-` lines of
one hunk, at any line of the file's diff, with the same whitespace
collapse, and the span rule does not apply to them: D31 checks the head
at the cited range, and the removed side has no head line. A removed
match is checked before a drifted head match, so a quote of a removed
line is tagged as removed even when the same text sits near the citation.
"""

from __future__ import annotations

import io
import tarfile
import threading
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum

from atlas_reviewer.diffs import split_files
from atlas_reviewer.lens_contract import (
    DesignRef,
    Finding,
    LineRange,
    PullBody,
    WholeFile,
)
from atlas_reviewer.runner import refused_archive
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits

MIN_FRAGMENT_CHARS = 8
# A whole-line quote may sit this many lines off the citation: the
# tolerance window (D64). The quote's own line count sets the searched
# span inside it.
QUOTE_TOLERANCE = 3
# Beyond the tolerance window a quote that sits more than once in the file
# is moved to its nearest occurrence only within this many lines, and only
# when that occurrence is strictly nearer than every other one.
RELOCATE_NEAREST_LINES = 40
# ... and only when every other occurrence is at least this many times as far.
RELOCATE_MARGIN = 2
MAX_NAMED_OCCURRENCES = 6
MAX_CHECKED_FILE_BYTES = 8 * 1024 * 1024
_HUNK_START = "@@ "


class QuoteSource(StrEnum):
    HEAD = "head"
    HEAD_NEAR = "head near the citation"
    REMOVED = "removed lines"
    NOT_NEEDED = "no line to quote"
    # The pull request's own description (issue #713's harness-parity
    # slice): the one source a PullBody finding's quote verifies against,
    # the text the controller held when the lens ran.
    PR_BODY = "pull-request body"


@dataclass(frozen=True)
class Verified:
    finding: Finding
    source: QuoteSource
    # For a window match (HEAD_NEAR): how many lines sit between the
    # citation's first line and the matched lines' first one (D64). The
    # posted tag is built from this, not from the configured window, so
    # it stays true for every setting. 0 elsewhere.
    drift: int = 0


@dataclass(frozen=True)
class Unverified:
    finding: Finding
    reason: str


QuoteCheck = Verified | Unverified


@dataclass(frozen=True)
class SourceText:
    """What the checks read: the head tree's lines for the cited paths
    (a path that is not a regular file at head is absent), each diffed
    path's runs of removed lines, and every path the diff names. When
    `unreadable` is set the head tree could not be read and every check
    that needs it fails."""

    head: Mapping[str, tuple[str, ...]]
    removed: Mapping[str, tuple[tuple[str, ...], ...]] = field(default_factory=dict)
    diffed: frozenset[str] = frozenset()
    unreadable: str = ""


def read_sources(
    head_tarball: bytes,
    diff: str,
    paths: Iterable[str],
    limits: UnpackLimits = DEFAULT_UNPACK,
) -> SourceText:
    """The head files at `paths` (repository-relative; the tarball's one
    top-level directory is dropped) and the diff's removed lines. The
    tarball is checked with the same fail-closed archive check as an
    upload — at the run's configured caps (`limits`) — before any member
    is read."""
    removed, diffed = _removed_runs(diff)
    refused = refused_archive(head_tarball, limits)
    if refused is not None:
        return SourceText({}, removed, diffed, f"the head tree is refused: {refused}")
    try:
        head = _head_lines(head_tarball, frozenset(paths))
    except (tarfile.TarError, OSError, EOFError) as exc:
        return SourceText({}, removed, diffed, f"the head tree is unreadable: {exc}")
    return SourceText(head, removed, diffed)


class SourceReader:
    """`read_sources` for the many calls of one review: each head file's
    lines are read once and shared, and so are a diff's removed lines, where
    every lens read the archive again and kept its own copy (issue #1371)."""

    def __init__(self, head_tarball: bytes, limits: UnpackLimits) -> None:
        self._tarball, self._limits = head_tarball, limits
        self._lock = threading.Lock()
        self._asked: set[str] = set()
        self._head: dict[str, tuple[str, ...]] = {}
        self._unreadable = ""
        self._diffs: dict[str, SourceText] = {}

    def read(self, diff: str, paths: Iterable[str]) -> SourceText:
        wanted = frozenset(paths)
        with self._lock:
            of_diff = self._diffs.get(diff)
            if of_diff is None:
                of_diff = SourceText({}, *_removed_runs(diff))
                self._diffs[diff] = of_diff
            # The diff's files together: another lens will ask for the rest.
            new = (wanted | of_diff.diffed) - self._asked
            if new and not self._unreadable:
                found = read_sources(self._tarball, "", new, self._limits)
                self._head.update(found.head)
                self._unreadable = found.unreadable
                self._asked |= new
            head = {path: self._head[path] for path in wanted & self._head.keys()}
            return replace(of_diff, head=head, unreadable=self._unreadable)


def with_head_files(
    sources: SourceText,
    head_tarball: bytes,
    paths: Iterable[str],
    limits: UnpackLimits = DEFAULT_UNPACK,
) -> SourceText:
    """`sources` plus the head lines of `paths` it does not already hold:
    files the lens read at head that the pull request does not change.
    With no head tree, or one that cannot be read, `sources` is unchanged."""
    extra = frozenset(paths) - set(sources.head)
    if not extra or not head_tarball or sources.unreadable:
        return sources
    if refused_archive(head_tarball, limits) is not None:
        return sources
    try:
        found = _head_lines(head_tarball, extra)
    except (tarfile.TarError, OSError, EOFError):
        return sources
    return SourceText({**sources.head, **found}, sources.removed, sources.diffed)


def _head_lines(data: bytes, wanted: frozenset[str]) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            path = member.name.partition("/")[2]
            if path not in wanted or not member.isfile():
                continue
            if member.size > MAX_CHECKED_FILE_BYTES:
                continue
            raw = archive.extractfile(member)
            if raw is not None:
                found[path] = _lines(raw.read().decode("utf-8", errors="replace"))
    return found


def _lines(text: str) -> tuple[str, ...]:
    lines = text.split("\n")
    return tuple(lines[:-1] if lines and lines[-1] == "" else lines)


def _removed_runs(
    diff: str,
) -> tuple[dict[str, tuple[tuple[str, ...], ...]], frozenset[str]]:
    """Each file's runs of consecutive removed lines, keyed by both sides
    of a rename; and every path the diff names."""
    runs: dict[str, tuple[tuple[str, ...], ...]] = {}
    diffed: set[str] = set()
    for section in split_files(diff):
        sides = sides_of(section.path, section.text)
        diffed.update(sides)
        found = _runs(section.text)
        for side in sides:
            runs[side] = (*runs.get(side, ()), *found)
    return runs, frozenset(diffed)


def sides_of(path: str, text: str) -> tuple[str, ...]:
    """The paths one diff section is keyed under: the section's own path,
    plus the rename's old side when the header names one, so a removed
    run is findable under both names. Exported because a reader that
    numbers a section's old side needs the same keying, and a second
    copy of the header rule would drift from this one."""
    header = text.split("\n" + _HUNK_START, 1)[0].split("\n")
    old = next(
        (
            line.removeprefix(prefix)
            for line in header
            for prefix in ("rename from ", "--- a/")
            if line.startswith(prefix)
        ),
        None,
    )
    return (path,) if old is None or old == path else (path, old)


def _runs(text: str) -> tuple[tuple[str, ...], ...]:
    runs: list[tuple[str, ...]] = []
    run: list[str] = []
    in_hunk = False
    for line in text.split("\n"):
        in_hunk = in_hunk or line.startswith(_HUNK_START)
        if in_hunk and line.startswith("-"):
            run.append(line[1:])
            continue
        if run:
            runs.append(tuple(run))
            run = []
    if run:
        runs.append(tuple(run))
    return tuple(runs)


def check_quote(
    finding: Finding,
    sources: SourceText,
    tolerance: int = QUOTE_TOLERANCE,
    body: str = "",
) -> QuoteCheck:
    location = finding.location
    match location:
        case PullBody():
            quote = _quote_lines(finding.evidence)
            if not quote:
                return Unverified(finding, "the evidence quotes nothing")
            if not body:
                return Unverified(
                    finding,
                    "the pull-request description was not available to verify against",
                )
            if _found(quote, body.split("\n")):
                return Verified(finding, QuoteSource.PR_BODY)
            return Unverified(
                finding, "the quote is not in the pull-request description"
            )
        case DesignRef():
            return Verified(finding, QuoteSource.NOT_NEEDED)
        case WholeFile(path=path):
            if path in sources.head or path in sources.diffed:
                return Verified(finding, QuoteSource.NOT_NEEDED)
            if sources.unreadable:
                return Unverified(finding, sources.unreadable)
            return Unverified(finding, "the path is not in the head tree or the diff")
        case LineRange():
            return _check_range(finding, location, sources, tolerance)


def still_described(quote: str, body: str) -> bool:
    """Whether the description still holds a quote an earlier review verified
    in it: the question a proposed fix is judged on (issue #1426). It is
    looser than the quote check, because here a miss clears a finding: a
    reflow, another case, emphasis marks or an invisible character do not make
    the words gone. A quote with no words left is taken as still there."""
    words = _plain(quote)
    return not words or words in _plain(body)


def _plain(text: str) -> str:
    shown = "".join(
        char
        for char in unicodedata.normalize("NFKC", text)
        if char not in "*_~`" and unicodedata.category(char) != "Cf"
    )
    return _squash(shown).casefold()


def _check_range(
    finding: Finding, where: LineRange, sources: SourceText, tolerance: int
) -> QuoteCheck:
    quote = _quote_lines(finding.evidence)
    if not quote:
        return Unverified(finding, "the evidence quotes nothing")
    head = sources.head.get(where.path)
    window = None if head is None else _cited_lines(head, where)
    # The span is the quote's own line count. A wider window would let a
    # one-line quote verify against any line inside it.
    span_matches = where.end - where.start + 1 == len(quote)
    if window is not None and span_matches and _found(quote, window):
        return Verified(finding, QuoteSource.HEAD)
    if any(_found(quote, run) for run in sources.removed.get(where.path, ())):
        return Verified(finding, QuoteSource.REMOVED)
    near = None if head is None else _drifted(quote, head, where, tolerance)
    if near is not None:
        drift = abs(near.start - where.start)
        return Verified(replace(finding, location=near), QuoteSource.HEAD_NEAR, drift)
    where_else: tuple[int, ...] = ()
    if head is not None and tolerance > 0:
        # Tolerance 0 turns every correction off, this tier included.
        where_else = _occurrences(quote, head)
        found = _relocated(quote, where, where_else)
        if found is not None:
            drift = abs(found.start - where.start)
            return Verified(
                replace(finding, location=found), QuoteSource.HEAD_NEAR, drift
            )
    if head is None and sources.unreadable:
        return Unverified(finding, sources.unreadable)
    if head is not None and window is None:
        return Unverified(
            finding,
            f"the range runs past the end of the head file ({len(head)} lines), "
            "and the quote is not among the diff's removed lines",
        )
    reason = (
        "the quote is not at that range of the head file, or among the "
        "diff's removed lines of that file"
    )
    if where_else:
        # The quote is in the file, just not where the citation says and
        # not alone: name the candidates so the repair turn can choose
        # the one the finding is about without reading the file again.
        reason += (
            "; the quote does appear at head lines "
            + ", ".join(str(n) for n in where_else[:MAX_NAMED_OCCURRENCES])
            + (", ..." if len(where_else) > MAX_NAMED_OCCURRENCES else "")
        )
    return Unverified(finding, reason)


def _cited_lines(head: tuple[str, ...], where: LineRange) -> tuple[str, ...] | None:
    """The cited lines, when the range fits in the file. A range that runs
    past the end is not a window: the slice of it would be the rest of the
    file, and a one-line quote would then match anywhere in the file."""
    if where.start > len(head) or where.end > len(head):
        return None
    return head[where.start - 1 : where.end]


def _quote_lines(evidence: str) -> tuple[str, ...]:
    lines = [line.strip() for line in evidence.splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return tuple(lines)


def _found(quote: tuple[str, ...], window: Iterable[str]) -> bool:
    lines = tuple(_squash(line) for line in window)
    quote = tuple(_squash(part) for part in quote)
    if len(quote) == 1:
        return any(_fragment_of(quote[0], line) for line in lines)
    return any(
        lines[i : i + len(quote)] == quote for i in range(len(lines) - len(quote) + 1)
    )


def _fragment_of(quote: str, line: str) -> bool:
    if quote == line:
        return True
    long_enough = len(quote.replace(" ", "")) >= MIN_FRAGMENT_CHARS
    return long_enough and quote in line


def _squash(line: str) -> str:
    return " ".join(line.split())


def _searchable(quote: tuple[str, ...]) -> tuple[str, ...] | None:
    """The quote's lines ready to search a whole file for, or None when it
    has fewer than `MIN_FRAGMENT_CHARS` non-space characters."""
    wanted = tuple(_squash(line) for line in quote)
    if len("".join(wanted).replace(" ", "")) < MIN_FRAGMENT_CHARS:
        return None
    return wanted


def _drifted(
    quote: tuple[str, ...],
    head: tuple[str, ...],
    where: LineRange,
    tolerance: int,
) -> LineRange | None:
    """The head lines a whole-line quote matches when a window of the
    quote's own line count starts within `tolerance` lines of the
    citation's first line (D64), or None. A fragment does not qualify: it
    would match a nearby line that merely contains the words. Delta 0 is
    the span-mismatch case: the quote's lines start at the citation but
    the cited span was not the quote's length. The nearest match wins:
    deltas are tried 0, +1, -1, +2, -2, and so on to the tolerance."""
    wanted = _searchable(quote)
    if wanted is None:
        return None
    length = len(quote)
    for delta in _window_deltas(tolerance):
        start = where.start + delta
        if start < 1:
            continue
        window = head[start - 1 : start - 1 + length]
        if len(window) == length and tuple(_squash(line) for line in window) == wanted:
            return LineRange(where.path, start, start + length - 1)
    return None


def _occurrences(quote: tuple[str, ...], head: tuple[str, ...]) -> tuple[int, ...]:
    """The first line numbers (1-based) at which the quote sits in the
    head file, over the whole file. Only a quote with at least
    `MIN_FRAGMENT_CHARS` non-space characters is searched for, the same
    floor the window search uses, so a quote such as `}` names nothing. A
    one-line quote may be a fragment of a line, as the cited-range match
    allows; a several-line quote must be whole consecutive lines."""
    wanted = _searchable(quote)
    if wanted is None:
        return ()
    lines = tuple(_squash(line) for line in head)
    if len(wanted) == 1:
        return tuple(
            n for n, line in enumerate(lines, 1) if _fragment_of(wanted[0], line)
        )
    return tuple(
        n
        for n in range(1, len(lines) - len(wanted) + 2)
        if lines[n - 1 : n - 1 + len(wanted)] == wanted
    )


def _relocated(
    quote: tuple[str, ...], where: LineRange, found: tuple[int, ...]
) -> LineRange | None:
    """The head lines to move a citation to when the quote is verbatim in
    the file but outside the tolerance window: the quote's only
    occurrence, or, among several, one that is nearest the citation by a
    at least `RELOCATE_MARGIN` times nearer than the runner-up, and within
    `RELOCATE_NEAREST_LINES`. Occurrences without that margin stay
    unresolved: the finding is about one of them, and choosing by chance
    would anchor a real finding on the wrong code. The only occurrence has
    no rival and no distance cap, because the quote is verbatim at one
    place only; a line-number error is not bounded by the file's layout."""
    if not found:
        return None
    ranked = sorted(found, key=lambda n: (abs(n - where.start), n))
    first = ranked[0]
    if len(ranked) > 1:
        runner_up = abs(ranked[1] - where.start)
        if abs(first - where.start) * RELOCATE_MARGIN > runner_up:
            return None
        if abs(first - where.start) > RELOCATE_NEAREST_LINES:
            return None
    return LineRange(where.path, first, first + len(quote) - 1)


def _window_deltas(tolerance: int) -> Iterable[int]:
    yield 0
    for distance in range(1, tolerance + 1):
        yield distance
        yield -distance


def drift_label(drift: int) -> str:
    """The posted tag for a window match (D64): how far the matched lines
    sit from the citation, in the match's own words. A span correction at
    the citation's first line names itself; anything else says how many
    lines away the match was."""
    if drift == 0:
        return "head at the citation's first line, span set by the quote"
    plural = "" if drift == 1 else "s"
    return f"head within {drift} line{plural} of the citation"


def check_all(
    findings: Iterable[Finding],
    sources: SourceText,
    tolerance: int = QUOTE_TOLERANCE,
    body: str = "",
) -> tuple[QuoteCheck, ...]:
    return tuple(check_quote(f, sources, tolerance, body) for f in findings)
