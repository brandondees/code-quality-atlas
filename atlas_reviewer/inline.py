# SPDX-License-Identifier: MIT
"""The inline review-comment position a finding anchors to (issue #889).
Pure.

The service's review stays one COMMENT review whose body lists every
finding; the same review can also carry inline comments, each sitting on
the lines the finding is about. Where those lines come from is this
module's one rule (open-code-review's idea, our own words and code):
**lines come from quotes, not from the model.** The model quotes the
code it is talking about; the review verified that quote against the
head tree before the finding was posted; this module re-locates that
same quote in the pull request's own diff and derives the line range
from where the quote actually sits. A line number the model supplied is
only ever the search anchor, never the anchor posted.

GitHub accepts an inline review comment only on a line that is part of
the pull request's diff: the REST create-review reference says a comment
on a specific line needs that line's position in the diff, and a line
outside it is refused with `pull_request_review_thread.line must be part
of the diff` (observed on a refused create; the validation's wording is
GitHub's error, not a documented promise). So a placement is built only
from the diff's hunks, parsed once here into typed ranges: a hunk's
RIGHT side holds the context and added lines -- the head's own text
there -- and its LEFT side the removed lines. A quote that sits outside
every hunk, as a finding on unchanged code beyond a hunk's context
window does, has no legal anchor, and the finding stays in the summary
body -- as does a quote the hunks carry only away from the cited lines,
beyond the tolerance window: the refusal's reason names what the search
actually showed, that the quote does not sit at or near the cited lines
inside the hunks.

The matching is the quote checker's own (`quotes.py`), reused rather
than re-derived: the same whitespace collapse, the same one-line
fragment rule (`MIN_FRAGMENT_CHARS`), the same decision order -- the
quote at the cited range on the RIGHT side first, then the diff's
removed lines (LEFT), then a RIGHT-side window within `QUOTE_TOLERANCE`
lines of the citation (D64). One difference is the draft's own doing:
the controller quotes evidence whitespace-collapsed into one line
(`quote_untrusted`), so a multi-line quote reaches this module
flattened. The joined-window match below is what still places it --
consecutive diff lines whose joined text is the quote's -- while a quote
that arrives with its own line breaks keeps the checker's
line-for-line semantics, and a one-line quote prefers the single diff
line that holds it. The flattening drops blank lines and cuts a long quote
(`EVIDENCE_CHARS`), so the joined match skips blank diff lines, and a cut
quote is placed only at the range the review verified it at, when the text
there starts with the part that was kept (issue #1372).

The result is typed both ways: an `InlinePosition` (path, side, start,
end) when the quote found one place to sit, and a `NotPlaceable` with
its reason when it did not. A not-placeable finding is never dropped:
it stays in the summary body, and the body names the reason, so nothing
moves silently.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from atlas_reviewer.diffs import split_files
from atlas_reviewer.lens_contract import LineRange, Location
from atlas_reviewer.notes import EVIDENCE_CHARS, kept_part
from atlas_reviewer.quotes import (
    QUOTE_TOLERANCE,
    # The checker's own matchers, imported rather than re-derived: two
    # whitespace rules that can drift apart are one rule too many.
    _fragment_of,
    _quote_lines,
    _squash,
)

_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class Side(StrEnum):
    """Which side of the diff a comment sits on, GitHub's own names."""

    LEFT = "LEFT"
    RIGHT = "RIGHT"


@dataclass(frozen=True)
class HunkSpan:
    """One hunk's inclusive line range on one side, 1-based -- the lines
    the hunk's body actually carries there. A side the hunk carries no
    lines of (a pure-add hunk's old side) runs `start` to `start - 1`:
    empty, never one line."""

    start: int
    end: int


@dataclass(frozen=True)
class Hunk:
    """One hunk, with both sides' line numbers and the text each side
    carries there: `left` the removed lines, `right` the context and
    added lines. A `\\ No newline at end of file` marker is about the
    neighboring line, not content on either side, so it moves no counter
    and carries no line."""

    old: HunkSpan
    new: HunkSpan
    left: tuple[tuple[int, str], ...] = ()
    right: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True)
class DiffFile:
    """One file's hunks as the diff names them. `path` is the section's
    new-side path -- the name the posted comment carries, both sides.
    `old_path` is set when the diff renames or copies the file, and a
    removed line is then reachable under either name, the same aliasing
    the quote checker reads removed runs with; a RIGHT-side line is the
    new path's alone."""

    path: str
    old_path: str | None = None
    hunks: tuple[Hunk, ...] = ()

    def answers_to(self, path: str) -> bool:
        return path in (self.path, self.old_path)


def parse_hunks(diff: str) -> tuple[DiffFile, ...]:
    """Every file section of a unified diff, as typed hunks. The parse is
    the one boundary step: the diff's text is untyped until this runs,
    and a placement reads only what it types -- the hunk headers' line
    numbers and each side's line text. A section without hunks (a binary
    file, the pseudo-section a headerless preamble becomes) is not a
    file a comment can anchor to and is left out."""
    files: list[DiffFile] = []
    for section in split_files(diff):
        parsed = _file(section.path, section.text)
        if parsed is not None:
            files.append(parsed)
    return tuple(files)


def _file(path: str, text: str) -> DiffFile | None:
    if not text.lstrip().startswith("diff --git "):
        return None
    hunks = _hunks(text)
    if not hunks:
        return None
    return DiffFile(path, _old_path(text), hunks)


def _old_path(text: str) -> str | None:
    """The section's old-side path: a rename or copy's source line, else
    the `--- a/` header -- the two names a removed line can be cited
    under. `/dev/null` (a file the pull request adds) names no old path.
    A `rename from`/`copy from` line is never quoted; the `---` header
    name carries git's trailing tab, which is stripped."""
    header = text.split("\n@@", 1)[0].split("\n")
    for line in header:
        for prefix in ("rename from ", "copy from "):
            if line.startswith(prefix):
                return line[len(prefix) :].removesuffix("\t")
    for line in header:
        if line.startswith("--- a/"):
            name = line[len("--- a/") :].removesuffix("\t")
            return None if name == "/dev/null" else name
    return None


def _hunks(text: str) -> tuple[Hunk, ...]:
    """The section's hunks, each side's own numbered lines: `left` holds
    the removed lines only, `right` the context and added lines -- the
    head's own text there.

    A hunk header's counts are optional (`@@ -3 +3 @@` is one line) and a
    count of 0 means that side carries no line here; the counters follow
    the lines actually present, so a diff cut mid-hunk still yields the
    lines it has. The header lines before the first hunk are skipped;
    inside a hunk every line starts with `-`, `+`, ` ` or backslash, and
    a context line -- whatever its text, including an empty one --
    consumes one line on both sides. The section's own final newline is
    the split's empty tail, not a context line.

    An `@@`-shaped line inside an unfinished hunk is content, not a
    header: a real hunk header only follows a hunk that consumed its
    declared counts (or opens the section's first hunk), so a recorded
    diff text carried inside a reviewed file -- a `@@ -9,9 +9,9 @@`
    shaped line at column 0 mid-hunk -- keeps its text and its place in
    both counters instead of restarting them as a fictional header. The
    reverse trade is the truncated diff's: a real header after a cut
    hunk reads as content there. GitHub serves complete diffs, and a
    cut one fails closed downstream either way; the ambiguity a prefix
    stripped cannot be resolved, only bounded."""
    hunks: list[Hunk] = []
    old_no = new_no = 0
    old_count = new_count = 0
    consumed_old = consumed_new = 0
    left: list[tuple[int, str]] = []
    right: list[tuple[int, str]] = []
    in_hunk = False

    def flush() -> None:
        if in_hunk:
            hunks.append(
                Hunk(
                    HunkSpan(old_no - consumed_old, old_no - 1),
                    HunkSpan(new_no - consumed_new, new_no - 1),
                    tuple(left),
                    tuple(right),
                )
            )

    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for line in lines:
        header = _HUNK_HEADER.match(line)
        if header is not None and (
            not in_hunk or (consumed_old >= old_count and consumed_new >= new_count)
        ):
            flush()
            in_hunk = True
            old_no = int(header.group(1))
            old_count = int(header.group(2) or 1)
            new_no = int(header.group(3))
            new_count = int(header.group(4) or 1)
            left, right = [], []
            consumed_old = consumed_new = 0
            continue
        if not in_hunk or line.startswith("\\"):
            continue
        if line.startswith("-"):
            left.append((old_no, line[1:]))
            old_no += 1
            consumed_old += 1
        elif line.startswith("+"):
            right.append((new_no, line[1:]))
            new_no += 1
            consumed_new += 1
        else:
            # A context line carries exactly one prefix character in a
            # diff git or GitHub serves; a column-0 line that is neither
            # a header nor marked keeps its whole text, so a recorded
            # diff text carried inside a reviewed file is not corrupted
            # by a strip it never earned.
            right.append((new_no, line.removeprefix(" ")))
            old_no += 1
            new_no += 1
            consumed_old += 1
            consumed_new += 1
    flush()
    return tuple(hunks)


@dataclass(frozen=True)
class InlinePosition:
    """Where one inline review comment sits: the file's path as the diff
    names it, the diff side, and the 1-based inclusive line range -- a
    range that lies inside one hunk of that side, the only lines GitHub
    accepts a comment on."""

    path: str
    side: Side
    start: int
    end: int

    def __str__(self) -> str:
        span = str(self.start) if self.end == self.start else f"{self.start}-{self.end}"
        return f"{self.path}:{span}"


@dataclass(frozen=True)
class NotPlaceable:
    """Why a finding gets no inline comment. The finding is not lost: it
    stays in the summary body, and the body names this reason."""

    reason: str


NO_LINE = "the finding cites no file line"
NO_QUOTE = "the finding quotes no code"
NOT_IN_DIFF = "the file is not in the pull request's diff"
NOT_IN_HUNKS = (
    "the quote does not sit at or near the cited lines inside the "
    "pull request's diff hunks"
)
AMBIGUOUS = "the quote matches the pull request's diff hunks in more than one place"

Placement = InlinePosition | NotPlaceable


def place(
    location: Location,
    evidence: str,
    files: Sequence[DiffFile],
    tolerance: int = QUOTE_TOLERANCE,
    *,
    removed_side: bool = False,
) -> Placement:
    """The inline position a verified finding anchors to, or why it
    cannot.

    `location` and `evidence` are the draft's own: the location span the
    review verified the quote at -- the drift-corrected one when D64's
    window moved it -- and the quoted code. The quote is located in the
    diff's hunks and never taken from the citation alone; the citation
    bounds the search and breaks the ties. The decision order is the
    quote checker's: the quote at the cited range on the RIGHT side
    first, then the diff's removed lines (LEFT), then a RIGHT-side
    window within `tolerance` lines of the citation -- so a quote of a
    removed line anchors LEFT even when the same text also sits near the
    citation on the right, the checker's own rule. `removed_side` says that
    the checker verified the quote against the removed lines: the cited range
    on the right is then passed over, because the part of a cut quote that is
    left can match a replacement that differs only further on.

    The two refusal reasons that can follow a real match are the tie's:
    on the removed side, a quote found at more than one line number
    (nested windows at one start are one place, and the shortest wins);
    on the drifted RIGHT side, two windows equally near the citation
    with the same extent. Either way the placement refuses rather than
    choosing for the model."""
    quote = _quote_lines(evidence)
    if not quote:
        return NotPlaceable(NO_QUOTE)
    if not isinstance(location, LineRange):
        return NotPlaceable(NO_LINE)
    file = next((f for f in files if f.answers_to(location.path)), None)
    if file is None:
        return NotPlaceable(NOT_IN_DIFF)
    window = None if removed_side else _cited_window(file, location)
    if (kept := kept_part(evidence, EVIDENCE_CHARS)) is not None:
        if window is not None and _starts_with(window, kept):
            return InlinePosition(file.path, Side.RIGHT, location.start, location.end)
        removed = _cut_removed(file, kept, location.end - location.start + 1)
        if removed:
            return _from_removed(removed, file.path)
        return NotPlaceable(NOT_IN_HUNKS)
    if window is not None and _carries(quote, _flat(quote), window):
        return InlinePosition(file.path, Side.RIGHT, location.start, location.end)
    removed = _windows(file, Side.LEFT, quote)
    if removed:
        return _from_removed(removed, file.path)
    near = _windows(file, Side.RIGHT, quote, near=location, tolerance=tolerance)
    if near:
        return _from_drift(near, location, file.path)
    return NotPlaceable(NOT_IN_HUNKS)


def place_at(location: Location, files: Sequence[DiffFile]) -> Placement:
    """The inline position for a finding whose draft line quotes no
    code: a carried finding's (#702) -- the carry-forward's
    re-statement, whose location its own quote check already verified
    against this head. The verified location is the anchor, bounded by
    the hunks as every placement is; no search runs, because there is no
    quote here to re-locate. A location outside every hunk still falls
    back, named."""
    if not isinstance(location, LineRange):
        return NotPlaceable(NO_LINE)
    file = next((f for f in files if f.answers_to(location.path)), None)
    if file is None:
        return NotPlaceable(NOT_IN_DIFF)
    if _cited_window(file, location) is None:
        return NotPlaceable(NOT_IN_HUNKS)
    return InlinePosition(file.path, Side.RIGHT, location.start, location.end)


def window_lines(
    files: Sequence[DiffFile], position: InlinePosition
) -> tuple[str, ...] | None:
    """The head's own text at a RIGHT-side placement's lines, in order,
    or None when the position is not a RIGHT-side range one hunk
    carries whole. Pure; a suggestion replaces exactly these lines."""
    if position.side is not Side.RIGHT:
        return None
    file = next((f for f in files if f.path == position.path), None)
    if file is None:
        return None
    window = _cited_window(file, LineRange(position.path, position.start, position.end))
    return None if window is None else tuple(text for _, text in window)


def _flat(lines: Iterable[str]) -> str:
    """The lines as `quote_untrusted` writes them: whitespace collapsed, so
    a blank line leaves nothing behind."""
    return " ".join(filter(None, map(_squash, lines)))


def _starts_with(window: Sequence[tuple[int, str]], kept: str) -> bool:
    text = _flat(text for _, text in window)
    return len(text) > len(kept) and text.startswith(kept)


def _cut_removed(file: DiffFile, kept: str, length: int) -> list[_Candidate]:
    """The windows of `length` removed lines, as many as the citation names,
    whose text starts with the kept part of a cut quote. As in
    `_joined_windows`, none starts on a blank line."""
    found: list[_Candidate] = []
    for hunk in file.hunks:
        for i in range(len(hunk.left) - length + 1):
            window = hunk.left[i : i + length]
            if window[0][1].strip() and _starts_with(window, kept):
                _keep(found, hunk.left, i, length, None, 0)
    return found


def _cited_window(
    file: DiffFile, where: LineRange
) -> tuple[tuple[int, str], ...] | None:
    """The RIGHT-side lines the cited range names, when the whole range
    sits inside one hunk -- contiguous lines of one hunk are what a
    comment can span; a range crossing a hunk boundary is not one.
    Membership is the hunk's own line list, not the header's declared
    span: a body that carries more lines than its header counts (a
    hand-built or cut diff) still owns every line it shows."""
    for hunk in file.hunks:
        lines = tuple(
            line for line in hunk.right if where.start <= line[0] <= where.end
        )
        if len(lines) == where.end - where.start + 1:
            return lines
    return None


@dataclass(frozen=True)
class _Candidate:
    """One window's line range on one side."""

    start: int
    end: int


def _windows(
    file: DiffFile,
    side: Side,
    quote: tuple[str, ...],
    near: LineRange | None = None,
    tolerance: int = 0,
) -> list[_Candidate]:
    """Every window of one side's hunk lines that carries the quote.

    A window never crosses a hunk boundary, because the lines beyond it
    are not all part of the diff. A `near` citation bounds a window's
    first line to `tolerance` lines from the citation's first line
    (D64's window); None searches the side's whole extent, the removed
    side's rule in the checker, which has no drift bound. The order the
    candidates come back in is the scan's; `place` ranks them."""
    squashed = tuple(_squash(line) for line in quote)
    flat = " ".join(squashed)
    found: list[_Candidate] = []
    for hunk in file.hunks:
        lines = hunk.left if side is Side.LEFT else hunk.right
        texts = tuple(_squash(text) for _, text in lines)
        if not texts:
            continue
        if len(quote) > 1:
            for i in range(len(texts) - len(quote) + 1):
                if tuple(texts[i : i + len(quote)]) == squashed:
                    _keep(found, lines, i, len(quote), near, tolerance)
            continue
        for i, text in enumerate(texts):
            if _fragment_of(flat, text):
                _keep(found, lines, i, 1, near, tolerance)
        _joined_windows(found, lines, texts, flat, near, tolerance)
    return found


def _joined_windows(
    found: list[_Candidate],
    lines: tuple[tuple[int, str], ...],
    texts: tuple[str, ...],
    flat: str,
    near: LineRange | None,
    tolerance: int,
) -> None:
    """The consecutive-line windows whose joined text is a flattened
    quote's. Blank lines join as nothing, as the flattening dropped them,
    and no window starts or ends on one, or one match would be found twice.
    The shortest join of k non-blank lines is 2k-1 characters (one character
    per line, one space between), so no window with more non-blank lines
    than half the quote's length can match, and the scan stops at the first
    window whose join is already too long."""
    for i, first in enumerate(texts):
        if not first:
            continue
        total = len(first)
        j = i + 1
        while j < len(texts) and total < len(flat):
            if texts[j]:
                total += 1 + len(texts[j])
                if total == len(flat) and _flat(texts[i : j + 1]) == flat:
                    _keep(found, lines, i, j + 1 - i, near, tolerance)
            j += 1


def _keep(
    found: list[_Candidate],
    lines: tuple[tuple[int, str], ...],
    offset: int,
    length: int,
    near: LineRange | None,
    tolerance: int,
) -> None:
    candidate = _Candidate(lines[offset][0], lines[offset + length - 1][0])
    if near is not None and abs(candidate.start - near.start) > tolerance:
        return
    found.append(candidate)


def _carries(
    quote: tuple[str, ...], flat: str, window: tuple[tuple[int, str], ...]
) -> bool:
    """Whether a window of diff lines carries the quote, under the
    checker's own matching: a quote of several lines must be those
    lines, whitespace-collapsed, one for one; a quote of one line may be
    a fragment of one diff line under the checker's fragment rule, or --
    reaching this module flattened -- the consecutive lines whose joined
    text is the quote's."""
    if len(quote) > 1:
        return len(window) == len(quote) and tuple(
            _squash(text) for _, text in window
        ) == tuple(_squash(line) for line in quote)
    if len(window) == 1 and _fragment_of(_squash(quote[0]), _squash(window[0][1])):
        return True
    return _flat(text for _, text in window) == flat


def _from_removed(candidates: list[_Candidate], path: str) -> Placement:
    """The removed-side anchor: one distinct place (nested windows at one
    start are one place, the shortest wins), or the ambiguity refusal
    when the quote matches more than one line number -- the citation
    cannot choose for the quote, on the side the citation's own numbers
    do not reach."""
    shortest = min(candidates, key=lambda c: c.end - c.start)
    if any(c.start != shortest.start for c in candidates):
        return NotPlaceable(AMBIGUOUS)
    return InlinePosition(path, Side.LEFT, shortest.start, shortest.end)


def _from_drift(candidates: list[_Candidate], where: LineRange, path: str) -> Placement:
    """The drifted RIGHT-side anchor: the window nearest the citation,
    ties refused -- two windows equally near with the same extent leave
    the choice to the quote, which does not make it."""
    ranked = sorted(
        candidates, key=lambda c: (abs(c.start - where.start), c.end - c.start)
    )
    if len(ranked) > 1 and _key(ranked[0], where) == _key(ranked[1], where):
        return NotPlaceable(AMBIGUOUS)
    return InlinePosition(path, Side.RIGHT, ranked[0].start, ranked[0].end)


def _key(candidate: _Candidate, where: LineRange) -> tuple[int, int]:
    return (abs(candidate.start - where.start), candidate.end - candidate.start)
