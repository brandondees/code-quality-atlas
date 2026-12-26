# SPDX-License-Identifier: MIT
"""The parity key: eleven graded protocol findings — the seven protocol
Minors, and the four secret-echo Majors pull request 801 seeds (issue
#814).

A key file is one pull request's verified protocol findings. Adding a
protocol-reviewed pull request is another JSON file in the same
directory; the loader reads every file. A record is a path and a line
span, or the pull request body and the lines a citation has to quote.
``grade_findings`` compares one verified candidate list with those spans.
``score_parity`` counts found, partial, and lost across recorded runs.
``load_runs`` reads a directory of those runs, and
``python -m atlas_reviewer eval-parity`` scores them offline.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from atlas_reviewer.eval_harness import EvalFormatError
from atlas_reviewer.quotes import QuoteSource

KEY_DIR = Path(__file__).resolve().parent / "fixtures" / "parity-key"
BODY = "pull_request.body"
_NEEDS = frozenset({"ci", "read", "run_tests", "mutate"})
_SEVERITIES = frozenset({"blocker", "major", "minor", "nit"})
_FILE_KEYS = frozenset({"pr", "reviewed_commit", "source", "findings"})
_FINDING_KEYS = frozenset(
    {
        "id",
        "severity",
        "summary",
        "source",
        "lenses",
        "needs",
        "spans",
        "encloses",
        "citations",
        "liveness",
    }
)
_SPAN_KEYS = frozenset({"path", "line", "end_line"})
_LIVENESS_KEYS = frozenset({"kind", "file", "old", "new", "text"})
_LIVENESS_KINDS = frozenset({"mutant", "quote", "absent"})
_COMMIT = re.compile(r"[0-9a-f]{40}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class Span:
    """One path and, for a file, the inclusive line span."""

    path: str
    line_start: int | None = None
    line_end: int | None = None


@dataclass(frozen=True)
class Liveness:
    """One checked-in check that the finding is still live at the anchor
    (issue #713's key, D71's re-anchor update): a ``mutant`` splice that
    must survive the anchor's own test suite, a ``quote`` text that must
    be present in the file at the anchor, or an ``absent`` text that must
    not be in the file at the anchor. ``file`` is repo-root-relative,
    except for a body record's fixture, which lives beside the key."""

    kind: str
    file: str
    old: str = ""
    new: str = ""
    text: str = ""


@dataclass(frozen=True)
class KeyFinding:
    """One protocol finding the parity gate has to see again."""

    id: str
    pr: int
    reviewed_commit: str
    source: str
    severity: str
    summary: str
    spans: tuple[Span, ...]
    encloses: tuple[Span, ...]
    citations: tuple[str, ...]
    lenses: tuple[str, ...]
    needs: tuple[str, ...]
    liveness: tuple[Liveness, ...] = ()


# The candidate may extend this many lines past the defect and still be a
# find. Zero means the citation has to sit inside the defect span. A
# neighboring line, or a citation of the whole function, is partial.
SPAN_SLACK = 0
FOUND = "found"
PARTIAL = "partial"
LOST = "lost"
RUNS_REQUIRED = 3
FOUND_IN_AT_LEAST = 2
PARTIAL_COUNTS_AS_FOUND = False
_RANK = {"nit": 0, "minor": 1, "major": 2, "blocker": 3}


@dataclass(frozen=True)
class CitedFinding:
    """One verified finding, already deduped by the coordinator.

    ``verified`` is required. The grader does not read the file. ``quote``
    has to contain a body citation. A file finding is cited by its line.
    """

    path: str
    quote: str
    severity: str
    verified: bool
    line: int | None = None
    end_line: int | None = None
    lens: str | None = None
    confidence: float | None = None
    """The lens's own confidence in the finding, 0 to 1 inclusive, or
    `None` when the run file omitted it or recorded it before the field
    existed (issue #907). The grader never reads it; it rides along for
    #886's precision/recall-by-threshold scoring."""
    message: str | None = None
    """What the finding says is wrong and what to do about it -- the
    lens's own `finding` and `fix` prose -- or `None` when the run file
    was recorded before the field existed. The span grader never reads
    it; an external benchmark's judge does, because a benchmark judge
    compares review comments, and the quoted evidence is source lines,
    not a comment."""
    source: str | None = None
    """Where the finding's quote verified -- `quotes.QuoteSource`'s
    value, such as "head" or "removed lines" -- or `None` when the run
    file was recorded before the field existed. A removed-lines quote
    cites the base side, so its span does not name head lines."""
    siblings: str | None = None
    """The lens's sweep note for the finding -- the other places the same
    defect shape turned up -- or `None` when the run file omitted it. The
    grader reads it through `expand_siblings`: a line the note names in
    the finding's file is a candidate of its own."""
    also_cited: tuple[CitedFinding, ...] = ()
    """The locations of the findings the merge step folded into this one,
    each quote-checked under its own id (the draft's "Also cited", D1210).
    Empty for a run file recorded before the field existed."""

    @property
    def places(self) -> tuple[CitedFinding, ...]:
        """Everywhere the finding was verified: itself, then each location
        it also cites. One posted finding, however many places it has."""
        return (self, *self.also_cited)

    @property
    def head_span(self) -> tuple[int | None, int | None]:
        """The finding's lines in the reviewed tree, which is what every
        reference span names. A quote of removed lines has none: its numbers
        are the old file's (#1441)."""
        if self.source == QuoteSource.REMOVED.value:
            return None, None
        return self.line, self.end_line


# The clause a note opens with when the sweep found nothing: a line inside it
# ("none beyond line 267") names no sibling, and one after it does (#1441),
# unless its own clause says where the sweep looked or what is safe.
_SIBLING_NONE = re.compile(r"\W*(?:none|no (?:other|further)|nothing)\b", re.IGNORECASE)
_SIBLING_CLAUSE = re.compile(r"[:;.](?=\s)")
_LOOKED = r"\b(?:checked|searched|swept|scanned|reviewed|read|looked)\b"
# "searched: app.py:40, app.py:52" is one clause.
_SIBLING_LOOKED_LABEL = re.compile(rf"({_LOOKED}):(?=\s)", re.IGNORECASE)
_SIBLING_LOOKED = re.compile(
    rf"^\W*(?:(?:i|we|also|only)\s+)?{_LOOKED}"
    # "checked lines 40 and 52, both share the bug" names two siblings, and
    # "checked lines 40 and 52 for the same bug" or ", no bugs" none.
    r"(?!(?:(?!\b(?:for|no|none|nothing|neither)\b).)*\b(?:same|shares?|bugs?|broken|unguarded|missing|lacks?"
    r"|fails?|(?:not|never)\s+(?:yet\s+)?guarded|(?:is|are)n['\u2019]t\s+guarded)\b)"
    # "lines 10 and 20 are guarded", and never "are never guarded".
    r"|^(?!.*(?:\b(?:not|never|none|neither|nor|no)\b|n['\u2019]t\b))"
    r".*(?:\b(?:all|both|each|is|are)(?:\s+\w+)?\s+|^\W*)"
    r"guarded(?:\s+(?:by|at|in|with)\b.*)?\W*$",
    re.IGNORECASE | re.DOTALL,
)
_SIBLING_PATH_LINE = re.compile(r"([\w./-]+\.\w+):(\d+)(?:[-\u2013](\d+))?")
_SIBLING_RANGE = re.compile(r"(\d+)(?:\s*[-\u2013]\s*(\d+))?")
_SIBLING_LINES = re.compile(
    r"(?:\blines?\s+|(?<![\w./-]):)"
    rf"({_SIBLING_RANGE.pattern}(?:\s*(?:,\s*and\b|,|and\b)\s*:?{_SIBLING_RANGE.pattern})*)"
)


def _five(span: Sequence[str | None]) -> range:
    """A range's first five lines, or the one line of a bare number."""
    start = int(span[0] or 0)
    return range(start, min(int(span[1] or start), start + 4) + 1)


def expand_siblings(candidates: Sequence[CitedFinding]) -> list[CitedFinding]:
    """The candidates plus one candidate per sibling line a note names.

    A sibling inherits the finding's severity, verification, and lens, and
    carries ``source`` "sibling". ``path:line`` names a line in that path;
    a bare ``line N``, ``lines N, M`` or ``:N`` names one in the finding's
    own file; a range, such as ``lines A-B`` or ``path:A-B``, names up to
    five lines, also inside a list. In a note that opens "none", that clause
    adds nothing, nor does a later one that says where the sweep looked
    ("checked lines 10, 20") or what is guarded. A line inside the finding's
    own cited range is not repeated. This reads free text, so a note that
    names a line it did not mean to cite adds an extra, which the gate
    never fails on. A sibling inherits ``verified`` from its finding but
    nothing in code verifies the line: that the sweep quoted it is the
    prompt's rule (the quote-the-line gate), so sibling credit is
    prompt-gated and unverified. It can find a key finding only through a
    line inside the key's span, and ``source`` "sibling" marks it.
    """
    expanded = list(candidates)
    for item in candidates:
        if not item.siblings:
            continue
        note = item.siblings
        if _SIBLING_NONE.match(note):
            note = _SIBLING_LOOKED_LABEL.sub(r"\1", note)
            clauses = _SIBLING_CLAUSE.split(note)[1:]
            note = "; ".join(c for c in clauses if not _SIBLING_LOOKED.search(c))
        seen: set[tuple[str, int]] = set()
        hits: list[tuple[str, int]] = []

        for match in _SIBLING_PATH_LINE.finditer(note):
            hits.extend((match.group(1), n) for n in _five(match.group(2, 3)))
        for match in _SIBLING_LINES.finditer(_SIBLING_PATH_LINE.sub(" ", note)):
            for spans in _SIBLING_RANGE.finditer(match.group(1)):
                hits.extend((item.path, n) for n in _five(spans.groups()))
        own_start, own_end = item.head_span
        for path, line in hits:
            if (
                path == item.path
                and own_start is not None
                and own_start <= line <= (own_end or own_start)
            ):
                continue
            if line < 1 or (path, line) in seen:
                continue
            seen.add((path, line))
            expanded.append(
                CitedFinding(
                    path,
                    "",
                    item.severity,
                    item.verified,
                    line,
                    line,
                    item.lens,
                    item.confidence,
                    item.message,
                    "sibling",
                )
            )
    return expanded


@dataclass(frozen=True)
class FindingGrades:
    """Grades aligned with the findings, plus unused candidates.

    ``grades`` is found, partial, or lost. ``extra_majors`` counts unused
    candidates whose severity is major. A blocker is an extra and is not a
    major.
    """

    grades: tuple[str, ...]
    extras: int
    extra_majors: int
    duplicates: int = 0
    """Unused candidates that would have found or partly found a key
    finding another candidate already took: one defect posted more than
    once (issue #822). Counted among ``extras`` too; recorded, never a
    failure, like every extra."""


def load_key(path: Path) -> tuple[KeyFinding, ...]:
    """Every ``*.json`` file in ``path``, in file name order.

    A duplicate id, a key the schema does not name, a code span with no
    line, or a body record with no citation is refused. An empty directory
    is refused, and so is a directory that cannot be listed.
    """
    if not path.is_dir():
        raise EvalFormatError(f"parity key is not a directory: {path}")
    files = _json_files(path, "parity key")
    if not files:
        raise EvalFormatError(f"parity key has no JSON files: {path}")
    findings: list[KeyFinding] = []
    seen: set[str] = set()
    for file in files:
        for finding in _load_file(file):
            if finding.id in seen:
                raise EvalFormatError(f"{file.name} repeats finding id {finding.id}")
            seen.add(finding.id)
            findings.append(finding)
    return tuple(findings)


def _load_file(path: Path) -> tuple[KeyFinding, ...]:
    body = _object(_read_json(path), path.name)
    _unknown(body, _FILE_KEYS, path.name)
    pr = _positive(body.get("pr"), f"{path.name} pr")
    commit = _commit(body.get("reviewed_commit"), f"{path.name} reviewed_commit")
    _text(body.get("source"), f"{path.name} source")
    raw = body.get("findings")
    if not isinstance(raw, list) or not raw:
        raise EvalFormatError(f"{path.name} needs a non-empty findings list")
    return tuple(
        _finding(item, f"{path.name} findings[{index}]", pr, commit)
        for index, item in enumerate(raw)
    )


def _liveness(value: object, name: str) -> tuple[Liveness, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not value:
        raise EvalFormatError(f"{name} liveness must be a non-empty list")
    specs: list[Liveness] = []
    for index, item in enumerate(value):
        label = f"{name} liveness[{index}]"
        body = _object(item, label)
        _unknown(body, _LIVENESS_KEYS, label)
        kind = body.get("kind")
        if not isinstance(kind, str) or kind not in _LIVENESS_KINDS:
            raise EvalFormatError(f"{label} kind must be mutant, quote or absent")
        file = _text(body.get("file"), f"{label} file")
        old = body.get("old", "")
        new = body.get("new", "")
        text = body.get("text", "")
        if (
            not isinstance(old, str)
            or not isinstance(new, str)
            or not isinstance(text, str)
        ):
            raise EvalFormatError(f"{label} old, new and text must be strings")
        if kind == "mutant":
            if not old or old == new:
                raise EvalFormatError(f"{label} mutant needs distinct old and new")
            if text:
                raise EvalFormatError(f"{label} mutant takes no text")
        else:
            if not text:
                raise EvalFormatError(f"{label} {kind} needs text")
            if old or new:
                raise EvalFormatError(f"{label} {kind} takes no old or new")
        specs.append(Liveness(kind=kind, file=file, old=old, new=new, text=text))
    return tuple(specs)


def _finding(value: object, name: str, pr: int, commit: str) -> KeyFinding:
    body = _object(value, name)
    _unknown(body, _FINDING_KEYS, name)
    severity = body.get("severity")
    if not isinstance(severity, str) or severity not in _SEVERITIES:
        raise EvalFormatError(f"{name} severity must be blocker, major, minor or nit")
    spans = _spans(body.get("spans"), f"{name} spans", allow_body=True)
    encloses = _spans(body.get("encloses"), f"{name} encloses", allow_body=False)
    citations = _strings(body.get("citations"), f"{name} citations")
    liveness = _liveness(body.get("liveness"), name)
    _spans_cover(name, spans, encloses, citations)
    return KeyFinding(
        id=_ident(body.get("id"), name),
        pr=pr,
        reviewed_commit=commit,
        source=_text(body.get("source"), f"{name} source"),
        severity=severity,
        summary=_text(body.get("summary"), f"{name} summary"),
        spans=spans,
        encloses=encloses,
        citations=citations,
        lenses=_lens_names(body.get("lenses"), name),
        needs=_needs(body.get("needs"), name),
        liveness=liveness,
    )


def _spans(value: object, name: str, *, allow_body: bool) -> tuple[Span, ...]:
    if not isinstance(value, list):
        raise EvalFormatError(f"{name} must be a list")
    return tuple(
        _span(item, f"{name}[{index}]", allow_body) for index, item in enumerate(value)
    )


def _span(value: object, name: str, allow_body: bool) -> Span:
    body = _object(value, name)
    _unknown(body, _SPAN_KEYS, name)
    path = _text(body.get("path"), f"{name} path")
    line = _optional_line(body.get("line"), f"{name} line")
    end = _optional_line(body.get("end_line"), f"{name} end_line")
    if path == BODY:
        if not allow_body:
            raise EvalFormatError(f"{name} encloses a file, not the pull request body")
        if line is not None or end is not None:
            raise EvalFormatError(f"{name} body span has no line")
        return Span(path)
    if line is None or end is None or end < line:
        raise EvalFormatError(f"{name} end_line must be at or after line")
    return Span(path, line, end)


def _spans_cover(
    name: str,
    spans: tuple[Span, ...],
    encloses: tuple[Span, ...],
    citations: tuple[str, ...],
) -> None:
    if not spans:
        raise EvalFormatError(f"{name} needs a span")
    body = [span for span in spans if span.path == BODY]
    code = [span for span in spans if span.path != BODY]
    if body and code:
        raise EvalFormatError(f"{name} is a body record or a file record")
    if body:
        if len(body) != 1 or citations == ():
            raise EvalFormatError(f"{name} body record needs one span and a citation")
        if encloses:
            raise EvalFormatError(f"{name} body record has no enclosing span")
        return
    if citations:
        raise EvalFormatError(f"{name} file record has no citation")
    for span in code:
        if not any(_covers(outer, span) for outer in encloses):
            raise EvalFormatError(f"{name} span is outside its enclosing function")
    for outer in encloses:
        if not any(_covers(outer, span) for span in code):
            raise EvalFormatError(f"{name} enclosing span covers no defect")


def _covers(outer: Span, inner: Span) -> bool:
    # A file span always has both lines. A body span never reaches here.
    return outer.path == inner.path and (
        cast(int, outer.line_start) <= cast(int, inner.line_start)
        and cast(int, outer.line_end) >= cast(int, inner.line_end)
    )


def _lens_names(value: object, name: str) -> tuple[str, ...]:
    lenses = _strings(value, f"{name} lenses")
    if not lenses:
        raise EvalFormatError(f"{name} needs a lens")
    return lenses


def _needs(value: object, name: str) -> tuple[str, ...]:
    needs = _strings(value, f"{name} needs")
    if not needs or any(item not in _NEEDS for item in needs):
        raise EvalFormatError(f"{name} needs must list ci, read, run_tests or mutate")
    return needs


def _object(value: object, name: str) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise EvalFormatError(f"{name} is not an object")
    return value


def _unknown(body: Mapping[str, object], allowed: frozenset[str], name: str) -> None:
    extra = set(body) - allowed
    if extra:
        raise EvalFormatError(f"{name} has an unknown key: {min(extra)}")


def _text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvalFormatError(f"{name} must be a non-empty string")
    return value


def _ident(value: object, name: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise EvalFormatError(
            f"{name} id must be letters, digits, dots, dashes or underscores"
        )
    return value


def _commit(value: object, name: str) -> str:
    if not isinstance(value, str) or _COMMIT.fullmatch(value) is None:
        raise EvalFormatError(f"{name} must be 40 lowercase hex")
    return value


def _positive(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise EvalFormatError(f"{name} must be a positive integer")
    return value


def _optional_line(value: object, name: str) -> int | None:
    if value is None:
        return None
    return _positive(value, name)


def _strings(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise EvalFormatError(f"{name} must be a list of non-empty strings")
    return tuple(value)


def _read_json(path: Path) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError) as exc:
        raise EvalFormatError(f"{path.name} cannot be read: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise EvalFormatError(f"{path.name} is not JSON: {exc}") from exc


def grade_findings(
    findings: Sequence[KeyFinding], candidates: Sequence[CitedFinding]
) -> FindingGrades:
    """Found, then partial. Each candidate is used at most once.

    Both pairings are maximum matchings, so two spans that share a line
    are both found when each can take a different candidate. A find is a
    verified citation that sits inside the defect span. A citation of the
    whole function overlaps and is partial. ``extra_majors`` counts unused
    majors only, in any capitalization. ``duplicates`` counts unused
    candidates that cite a key finding another candidate already took. A
    location a merged finding also cites is a candidate too, and never an
    extra or a duplicate: the finding that carries it is the one posted. That
    finding is used, and so neither one itself, when such a location is.
    """
    posted = expand_siblings(candidates)
    # The findings themselves come first in `posted`, in their own order.
    merged = [(i, place) for i, f in enumerate(candidates) for place in f.also_cited]
    candidates = [*posted, *(place for _owner, place in merged)]
    used: set[int] = set()
    grades = [LOST for _finding in findings]
    _assign(findings, candidates, grades, used, FOUND, _is_found)
    _assign(findings, candidates, grades, used, PARTIAL, _is_partial)
    used |= {
        owner for at, (owner, _place) in enumerate(merged, len(posted)) if at in used
    }
    unused = [item for index, item in enumerate(posted) if index not in used]
    majors = sum(_rank(item) == _RANK["major"] for item in unused)
    taken = [finding for finding, grade in zip(findings, grades) if grade != LOST]
    duplicates = sum(
        any(
            _is_found(f, place) or _is_partial(f, place)
            for f in taken
            for place in item.places
        )
        for item in unused
    )
    return FindingGrades(tuple(grades), len(unused), majors, duplicates)


def _assign(
    findings: Sequence[KeyFinding],
    candidates: Sequence[CitedFinding],
    grades: list[str],
    used: set[int],
    grade: str,
    holds: Callable[[KeyFinding, CitedFinding], bool],
) -> None:
    edges = [
        [
            index
            for index, candidate in enumerate(candidates)
            if index not in used and holds(finding, candidate)
        ]
        if grades[ref] == LOST
        else []
        for ref, finding in enumerate(findings)
    ]
    for cand_index, ref_index in enumerate(_assignment(edges, len(candidates))):
        if ref_index == -1:
            continue
        grades[ref_index] = grade
        used.add(cand_index)


def _rank(candidate: CitedFinding) -> int:
    return _RANK.get(candidate.severity.casefold(), -1)


def _is_found(finding: KeyFinding, candidate: CitedFinding) -> bool:
    if not candidate.verified or _rank(candidate) < _RANK["minor"]:
        return False
    if _is_body(finding):
        return _cites(finding, candidate)
    return _contained_any(finding.spans, candidate)


def _is_partial(finding: KeyFinding, candidate: CitedFinding) -> bool:
    if not candidate.verified or _rank(candidate) < 0:
        return False
    if _is_body(finding):
        return _rank(candidate) == _RANK["nit"] and _cites(finding, candidate)
    if _overlaps_any(finding.spans, candidate):
        return True
    return _overlaps_any(finding.encloses, candidate)


def _is_body(finding: KeyFinding) -> bool:
    return finding.spans[0].path == BODY


def _cites(finding: KeyFinding, candidate: CitedFinding) -> bool:
    return candidate.path == BODY and any(
        text in candidate.quote for text in finding.citations
    )


def _contained_any(spans: Sequence[Span], candidate: CitedFinding) -> bool:
    return any(_contains(span, candidate) for span in spans)


def span_contains(
    span: Span, path: str, line: int | None, end_line: int | None
) -> bool:
    """The grader's containment rule, public for the benchmark scorer
    (`bench_key.hits`) so both graders share one definition of "the
    candidate's span sits inside the reference span": the same path, a
    line number, and both ends within the reference span's slack window.
    An unplaced candidate is never contained."""
    if path != span.path or line is None or span.line_start is None:
        return False
    end = line if end_line is None else end_line
    return line >= span.line_start - SPAN_SLACK and end <= (
        cast(int, span.line_end) + SPAN_SLACK
    )


def _contains(span: Span, candidate: CitedFinding) -> bool:
    if not _overlaps(span, candidate):
        return False
    return span_contains(span, candidate.path, *candidate.head_span)


def _overlaps_any(spans: Sequence[Span], candidate: CitedFinding) -> bool:
    return any(_overlaps(span, candidate) for span in spans)


def _overlaps(span: Span, candidate: CitedFinding) -> bool:
    line, end = candidate.head_span
    if span.path != candidate.path or span.line_start is None or line is None:
        return False
    cand_end = line if end is None else end
    if cand_end < line:
        return False
    return span.line_start - SPAN_SLACK <= cand_end and (
        line <= cast(int, span.line_end) + SPAN_SLACK
    )


def _assignment(edges: Sequence[Sequence[int]], n_candidates: int) -> list[int]:
    """``assigned[candidate]`` is the reference index, or -1."""
    assigned = [-1] * n_candidates

    def visit(ref_index: int, seen: list[bool]) -> bool:
        for cand_index in edges[ref_index]:
            if seen[cand_index]:
                continue
            seen[cand_index] = True
            prior = assigned[cand_index]
            if prior == -1 or visit(prior, seen):
                assigned[cand_index] = ref_index
                return True
        return False

    for ref_index in range(len(edges)):
        visit(ref_index, [False] * n_candidates)
    return assigned


@dataclass(frozen=True)
class ParityRun:
    """One recorded review. Comparison fields stay None when the run omitted them."""

    name: str
    pr: int
    model: str
    repetition: int
    head_sha: str
    findings: tuple[CitedFinding, ...]
    coverage_complete: bool
    lenses_run: tuple[str, ...]
    lenses_not_run: tuple[str, ...]
    lenses_failed: tuple[str, ...]
    limit_stops: tuple[str, ...]
    false_positive_majors: int | None = None
    lenses_clean: int | None = None
    lenses_planned: int | None = None
    cost_usd: float | None = None
    wall_seconds: float | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    previous_turn_misses: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


def score_parity(
    findings: Sequence[KeyFinding],
    runs: Sequence[ParityRun],
    *,
    runs_required: int = RUNS_REQUIRED,
    found_in_at_least: int = FOUND_IN_AT_LEAST,
    partial_counts_as_found: bool = PARTIAL_COUNTS_AS_FOUND,
) -> dict[str, Any]:
    """The gate. Empty ``failures`` is a pass.

    A finding passes when the sample has ``runs_required`` runs and the
    finding was found in ``found_in_at_least`` of them. Partial counts only
    when ``partial_counts_as_found`` is true. A value that is not a bool is
    refused, as are the other two overrides. An automatic failure is recorded
    on its run and fails the gate on its own; it does not drop that run from
    the sample. A run whose ``head_sha`` is not that pull request's
    ``reviewed_commit`` is one of those failures. A repeated run name, a
    repeated pull request, model, and repetition, or two models in one pull
    request's sample is refused.
    """
    _check_rule(runs_required, found_in_at_least, partial_counts_as_found)
    _check_sample(runs)
    grouped = _group(findings)
    failures: list[str] = []
    run_rows: list[dict[str, Any]] = []
    per_pr: dict[int, list[tuple[str, ...]]] = {pr: [] for pr in grouped}
    for run in runs:
        pr_findings = grouped.get(run.pr, ())
        if run.pr not in grouped:
            failures.append(
                f"{run.name} is for pull request {run.pr}, which is not in the key"
            )
        graded = grade_findings(pr_findings, run.findings)
        if run.pr in per_pr:
            per_pr[run.pr].append(graded.grades)
        reasons = automatic_failures(run, pr_findings)
        failures.extend(f"{run.name}: {reason}" for reason in reasons)
        run_rows.append(_run_row(run, pr_findings, graded, reasons))
    finding_rows: list[dict[str, Any]] = []
    for pr, pr_findings in grouped.items():
        rows = per_pr[pr]
        if len(rows) < runs_required:
            failures.append(
                f"pull request {pr} has {len(rows)} {_runs_word(len(rows))} recorded; "
                f"the sample is {runs_required}"
            )
        for index, finding in enumerate(pr_findings):
            row, missed = _tally(
                finding,
                [grades[index] for grades in rows],
                runs_required,
                found_in_at_least,
                partial_counts_as_found,
            )
            finding_rows.append(row)
            if missed:
                failures.append(missed)
    return {
        "gate_pass": not failures,
        "defaults": {
            "runs_required": runs_required,
            "found_in_at_least": found_in_at_least,
            "partial_counts_as_found": partial_counts_as_found,
        },
        "failures": failures,
        "findings": finding_rows,
        "runs": run_rows,
    }


def automatic_failures(
    run: ParityRun, findings: Sequence[KeyFinding]
) -> tuple[str, ...]:
    """Why this run fails even if it found every key finding. Independent of k-of-3."""
    reasons: list[str] = []
    if run.coverage_complete is not True:
        reasons.append("coverage_complete is not true")
    for name in run.lenses_not_run:
        reasons.append(f"lens {name} was NOT RUN")
    for name in run.lenses_failed:
        reasons.append(f"lens {name} failed")
    for stop in run.limit_stops:
        reasons.append(f"limit stop: {stop}")
    ran = set(run.lenses_run)
    already = set(run.lenses_not_run) | set(run.lenses_failed)
    for finding in findings:
        for name in finding.lenses:
            if name not in ran and name not in already:
                reasons.append(f"lens {name} named by the key was not run")
    for commit in dict.fromkeys(finding.reviewed_commit for finding in findings):
        if run.head_sha != commit:
            reasons.append(
                f"head_sha {run.head_sha} is not the reviewed commit {commit}"
            )
    return tuple(dict.fromkeys(reasons))


def _check_sample(runs: Sequence[ParityRun]) -> None:
    """One name, one (pull request, model, repetition), and one model per pull request."""
    seen_names: set[str] = set()
    seen_slots: set[tuple[int, str, int]] = set()
    models: dict[int, str] = {}
    for run in runs:
        if run.name in seen_names:
            raise EvalFormatError(f"run name {run.name} is recorded more than once")
        seen_names.add(run.name)
        slot = (run.pr, run.model, run.repetition)
        if slot in seen_slots:
            raise EvalFormatError(
                f"pull request {run.pr} records {run.model} "
                f"repetition {run.repetition} more than once"
            )
        seen_slots.add(slot)
        prior = models.get(run.pr)
        if prior is not None and prior != run.model:
            raise EvalFormatError(
                f"pull request {run.pr} mixes models {prior} and {run.model}"
            )
        models[run.pr] = run.model


def _check_rule(
    runs_required: int, found_in_at_least: int, partial_counts_as_found: bool
) -> None:
    if (
        isinstance(runs_required, bool)
        or isinstance(found_in_at_least, bool)
        or not isinstance(runs_required, int)
        or not isinstance(found_in_at_least, int)
        or runs_required < 1
        or found_in_at_least < 1
        or found_in_at_least > runs_required
        or not isinstance(partial_counts_as_found, bool)
    ):
        raise EvalFormatError(
            "runs_required and found_in_at_least must be positive integers, "
            "and found_in_at_least cannot exceed runs_required; "
            "partial_counts_as_found must be true or false"
        )


def _group(findings: Sequence[KeyFinding]) -> dict[int, tuple[KeyFinding, ...]]:
    buckets: dict[int, list[KeyFinding]] = {}
    for finding in findings:
        buckets.setdefault(finding.pr, []).append(finding)
    return {pr: tuple(items) for pr, items in buckets.items()}


def _tally(
    finding: KeyFinding,
    counts: list[str],
    runs_required: int,
    found_in_at_least: int,
    partial_counts_as_found: bool,
) -> tuple[dict[str, Any], str]:
    found = counts.count(FOUND)
    partial = counts.count(PARTIAL)
    lost = counts.count(LOST)
    credit = found + (partial if partial_counts_as_found else 0)
    passed = len(counts) >= runs_required and credit >= found_in_at_least
    missed = ""
    if credit < found_in_at_least:
        label = "credited" if partial_counts_as_found else "found"
        missed = f"{finding.id} {label} in {credit} of {len(counts)} (need {found_in_at_least})"
    return (
        {
            "id": finding.id,
            "pr": finding.pr,
            "found": found,
            "partial": partial,
            "lost": lost,
            "of": len(counts),
            "passed": passed,
        },
        missed,
    )


def _run_row(
    run: ParityRun,
    pr_findings: Sequence[KeyFinding],
    graded: FindingGrades,
    reasons: tuple[str, ...],
) -> dict[str, Any]:
    return {
        "name": run.name,
        "pr": run.pr,
        "model": run.model,
        "repetition": run.repetition,
        "head_sha": run.head_sha,
        "automatic_fail": list(reasons),
        "grades": {
            finding.id: grade
            for finding, grade in zip(pr_findings, graded.grades, strict=True)
        },
        "extras": graded.extras,
        "extra_majors": graded.extra_majors,
        "duplicates": graded.duplicates,
        "false_positive_majors": run.false_positive_majors,
        "lenses_clean": run.lenses_clean,
        "lenses_planned": run.lenses_planned,
        "cost_usd": run.cost_usd,
        "wall_seconds": run.wall_seconds,
        "cache_read_tokens": run.cache_read_tokens,
        "cache_write_tokens": run.cache_write_tokens,
        "previous_turn_misses": run.previous_turn_misses,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
    }


def _runs_word(count: int) -> str:
    return "run" if count == 1 else "runs"


_RUN_KEYS = frozenset(
    {
        "pr",
        "model",
        "repetition",
        "head_sha",
        "coverage_complete",
        "lenses_run",
        "lenses_not_run",
        "lenses_failed",
        "limit_stops",
        "findings",
        "false_positive_majors",
        "lenses_clean",
        "lenses_planned",
        "cost_usd",
        "wall_seconds",
        "cache_read_tokens",
        "cache_write_tokens",
        "previous_turn_misses",
        "input_tokens",
        "output_tokens",
    }
)
_CANDIDATE_KEYS = frozenset(
    {
        "severity",
        "path",
        "quote",
        "verified",
        "line",
        "end_line",
        "lens",
        "confidence",
        "message",
        "source",
        "siblings",
        "also_cited",
    }
)
_ALSO_CITED_KEYS = frozenset({"id", "path", "line", "end_line", "message", "source"})


def load_runs(path: Path) -> tuple[ParityRun, ...]:
    """Every ``*.json`` file in ``path``, in file name order.

    Two runs of one pull request may not share a repetition. ``verified``
    is required and is not defaulted. ``head_sha`` is 40 lowercase hex.
    Comparison fields may be null, and so may ``lens``. A key this schema
    does not name is refused. A severity of blocker, major, minor, or nit
    is casefolded. Any other string is kept and graded lost. A directory
    that cannot be listed is refused.
    """
    if not path.is_dir():
        raise EvalFormatError(f"parity runs are not a directory: {path}")
    files = _json_files(path, "parity runs")
    if not files:
        raise EvalFormatError(f"parity runs have no JSON files: {path}")
    runs = tuple(_parse_run(file) for file in files)
    seen: set[tuple[int, int]] = set()
    for run in runs:
        key = (run.pr, run.repetition)
        if key in seen:
            raise EvalFormatError(
                f"{run.name} repeats repetition {run.repetition} for pull request {run.pr}"
            )
        seen.add(key)
    return runs


def load_run(path: Path) -> ParityRun:
    """One run file, the same parse ``load_runs`` applies to a directory
    entry. Public for the benchmark probe, which scores exactly the run
    file its own review wrote rather than a directory of runs."""
    if not path.is_file():
        raise EvalFormatError(f"run file is not a file: {path}")
    return _parse_run(path)


def _parse_run(path: Path) -> ParityRun:
    body = _object(_read_json(path), path.name)
    _unknown(body, _RUN_KEYS, path.name)
    raw = body.get("findings")
    if not isinstance(raw, list):
        raise EvalFormatError(f"{path.name} needs a findings list")
    return ParityRun(
        name=path.name,
        pr=_positive(body.get("pr"), f"{path.name} pr"),
        model=_text(body.get("model"), f"{path.name} model"),
        repetition=_positive(body.get("repetition"), f"{path.name} repetition"),
        head_sha=_commit(body.get("head_sha"), f"{path.name} head_sha"),
        findings=tuple(
            _candidate(item, f"{path.name} findings[{index}]")
            for index, item in enumerate(raw)
        ),
        coverage_complete=_bool(
            body.get("coverage_complete"), f"{path.name} coverage_complete"
        ),
        lenses_run=_strings(body.get("lenses_run"), f"{path.name} lenses_run"),
        lenses_not_run=_strings(
            body.get("lenses_not_run"), f"{path.name} lenses_not_run"
        ),
        lenses_failed=_strings(body.get("lenses_failed"), f"{path.name} lenses_failed"),
        limit_stops=_strings(body.get("limit_stops"), f"{path.name} limit_stops"),
        false_positive_majors=_optional_count(body, "false_positive_majors", path.name),
        lenses_clean=_optional_count(body, "lenses_clean", path.name),
        lenses_planned=_optional_count(body, "lenses_planned", path.name),
        cost_usd=_optional_number(body, "cost_usd", path.name),
        wall_seconds=_optional_number(body, "wall_seconds", path.name),
        cache_read_tokens=_optional_count(body, "cache_read_tokens", path.name),
        cache_write_tokens=_optional_count(body, "cache_write_tokens", path.name),
        previous_turn_misses=_optional_count(body, "previous_turn_misses", path.name),
        input_tokens=_optional_count(body, "input_tokens", path.name),
        output_tokens=_optional_count(body, "output_tokens", path.name),
    )


def _candidate(value: object, name: str) -> CitedFinding:
    body = _object(value, name)
    _unknown(body, _CANDIDATE_KEYS, name)
    severity = body.get("severity")
    if not isinstance(severity, str):
        raise EvalFormatError(f"{name} severity must be blocker, major, minor or nit")
    folded = severity.casefold()
    if folded in _SEVERITIES:
        severity = folded
    verified = body.get("verified")
    if not isinstance(verified, bool):
        raise EvalFormatError(f"{name} verified must be true or false")
    quote = body.get("quote")
    if not isinstance(quote, str):
        raise EvalFormatError(f"{name} quote must be a string")
    line, end = _line_range(body, name)
    lens_value = body.get("lens")
    lens = None if lens_value is None else _text(lens_value, f"{name} lens")
    confidence = _optional_confidence(body, "confidence", name)
    message_value = body.get("message")
    message = None if message_value is None else _text(message_value, f"{name} message")
    source_value = body.get("source")
    source = None if source_value is None else _text(source_value, f"{name} source")
    siblings_value = body.get("siblings")
    siblings = (
        None if siblings_value is None else _text(siblings_value, f"{name} siblings")
    )
    finding = CitedFinding(
        _text(body.get("path"), f"{name} path"),
        quote,
        severity,
        verified,
        line,
        end,
        lens,
        confidence,
        message,
        source,
        siblings,
    )
    return replace(finding, also_cited=_also_cited(body, finding, name))


def _line_range(body: Mapping[str, object], name: str) -> tuple[int | None, int | None]:
    line = _optional_line(body.get("line"), f"{name} line")
    end = _optional_line(body.get("end_line"), f"{name} end_line")
    if end is not None and (line is None or end < line):
        raise EvalFormatError(f"{name} end_line must be at or after line")
    return line, end


def _also_cited(
    body: Mapping[str, object], finding: CitedFinding, name: str
) -> tuple[CitedFinding, ...]:
    """The finding's `also_cited` entries: optional, so a run file from
    before the field loads. An entry has no severity, lens or verified flag
    of its own: a merge joins findings of one standing (D1287)."""
    raw = body.get("also_cited", [])
    if not isinstance(raw, list):
        raise EvalFormatError(f"{name} also_cited must be a list")
    places = []
    for index, value in enumerate(raw):
        where = f"{name} also_cited[{index}]"
        entry = _object(value, where)
        _unknown(entry, _ALSO_CITED_KEYS, where)
        _text(entry.get("id"), f"{where} id")
        line, end = _line_range(entry, where)
        source = entry.get("source")
        places.append(
            CitedFinding(
                _text(entry.get("path"), f"{where} path"),
                "",
                finding.severity,
                finding.verified,
                line,
                end,
                finding.lens,
                finding.confidence,
                _text(entry.get("message"), f"{where} message"),
                None if source is None else _text(source, f"{where} source"),
            )
        )
    return tuple(places)


def _json_files(path: Path, kind: str) -> list[Path]:
    """The ``*.json`` files in ``path``, in name order.

    A directory that cannot be listed raises ``EvalFormatError``. An empty
    list is the caller's own "no JSON files" error, so a permission failure
    is not reported as an empty directory.
    """
    try:
        with os.scandir(path) as scan:
            files = sorted(
                path / entry.name
                for entry in scan
                if entry.name.endswith(".json") and entry.is_file()
            )
    except OSError as exc:
        raise EvalFormatError(f"{kind} cannot be read: {exc}") from exc
    return files


def _optional_count(body: Mapping[str, object], key: str, name: str) -> int | None:
    if key not in body or body[key] is None:
        return None
    return _count(body[key], f"{name} {key}")


def _optional_number(body: Mapping[str, object], key: str, name: str) -> float | None:
    if key not in body or body[key] is None:
        return None
    return _number(body[key], f"{name} {key}")


def _optional_confidence(
    body: Mapping[str, object], key: str, name: str
) -> float | None:
    """A run file's own `confidence`: absent or explicit `null` is
    unknown (issue #907), same as every other optional field here, but
    anything else out of `[0, 1]` is refused outright rather than
    degraded to unknown -- a run file is this suite's own export, not
    untrusted model output, so a bad value here is a bug worth failing
    loudly on, unlike the lens contract's own leniency rule for it.

    The range comparison alone rejects `NaN`/`inf` (`NaN` fails every
    ordered comparison; `inf`/`-inf` compare normally but fall outside
    `[0, 1]` either way) and any out-of-range `int`, however
    large -- deliberately not `math.isfinite`, which would first convert
    an arbitrary-precision `int` to `float` and raise `OverflowError` on
    one too large to represent (e.g. `10**400`), short-circuiting past
    this function's own `EvalFormatError`."""
    if key not in body or body[key] is None:
        return None
    value = body[key]
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not 0.0 <= value <= 1.0
    ):
        raise EvalFormatError(f"{name} {key} must be a number in [0, 1]")
    return float(value)


def _count(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise EvalFormatError(f"{name} must be an integer that is at least 0")
    return value


def _number(value: object, name: str) -> float:
    """Unlike `_optional_confidence`'s `[0, 1]` range (bounded above, so a
    plain comparison rejects an oversized `int` without ever calling
    `math.isfinite` on it -- see that function's own comment), this field
    has no upper bound: an `int` this large is legitimately `>= 0` and
    never NaN/inf, so the same `OverflowError` the confidence fix avoided
    (#1218) can still come from the `float()` conversion itself. Guard
    that conversion explicitly instead of trying to rule it out by range."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise EvalFormatError(f"{name} must be a finite number that is at least 0")
    if isinstance(value, float):
        if not math.isfinite(value) or value < 0:
            raise EvalFormatError(f"{name} must be a finite number that is at least 0")
        return value
    if value < 0:
        raise EvalFormatError(f"{name} must be a finite number that is at least 0")
    try:
        return float(value)
    except OverflowError as exc:
        raise EvalFormatError(
            f"{name} must be a finite number that is at least 0"
        ) from exc


def _bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise EvalFormatError(f"{name} must be true or false")
    return value
