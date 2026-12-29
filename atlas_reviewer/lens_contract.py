# SPDX-License-Identifier: MIT
"""The finding contract a lens worker's final reply must meet, parsed at
the boundary. Pure.

The fields are `synthesis.md`'s *Finding contract* (location, evidence,
severity, valence, route, attribution, siblings, finding, fix), plus the
optional `confidence` (issue #907). The reply
is untrusted model output, so `parse_reply` accepts exactly one JSON
object of the documented shape and raises `ContractError` naming the
first problem with the object itself. `lens` is capped and `body_sha256`
must be 64 lowercase hex characters, the shape a lens-body digest has, so
a reply is refused before any acknowledgement comparison. Severity is
matched after case, surrounding whitespace and a closed set of aliases (`critical` is
a Blocker, `low` is a nit). A finding that meets the contract except for a
severity string outside the four names and those aliases is dropped and
named with its raw severity; the other findings stand. Any other problem
in any finding refuses the whole reply. Nothing else is repaired or
guessed -- except `confidence`, whose own rule is narrower still: a
missing or unusable value (the wrong type, out of range, NaN) is simply
unknown. It never drops the finding, never refuses the reply, and is
never guessed or clamped into range."""

from __future__ import annotations

import contextlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from atlas_reviewer.bridge_args import path_problem

MAX_FINDINGS = 100
MAX_TEXT_CHARS = 4_000
MAX_LOCATION_CHARS = 600
MAX_EVIDENCE_LINES = 40
MAX_LINE = 10_000_000
# The longest lens name in the suite is 44 characters.
MAX_LENS_CHARS = 80
DIGEST = re.compile(r"[0-9a-f]{64}")
_ANY_FENCE = re.compile(r"```[^\n]*\n(.*?)\n```", re.DOTALL)
_RANGE = re.compile(r"(?P<path>.+):(?P<start>[1-9][0-9]*)(?:-(?P<end>[1-9][0-9]*))?")
_DESIGN = re.compile(r"(?:boundary|component):\S.*")
_REPLY_KEYS = frozenset({"lens", "body_sha256", "findings"})
_REQUIRED = (
    "location",
    "severity",
    "valence",
    "route",
    "attribution",
    "finding",
    "fix",
)
_OPTIONAL = ("evidence", "siblings", "confidence", "suggestion")
# The optional keys `_parse_finding` reads as plain text via `_text`.
# `confidence` is optional too, but it is a number, not text, and is
# parsed on its own by `confidence_from`.
_TEXT_OPTIONAL = ("evidence", "siblings")

# D1328: a finding's optional one-click fix, the replacement for exactly
# the cited lines. It is a convenience, never a reason to lose a finding,
# so an unusable value (wrong type, too long) is dropped like an unusable
# `confidence`, not refused.
MAX_SUGGESTION_LINES = 10
MAX_SUGGESTION_CHARS = 2_000
# The Finding contract's per-finding `lens` field names the lens that raised
# the finding. The reply's top-level `lens` already does that, so the parser
# accepts the key and drops it rather than refusing the whole finding: the
# contract text lists it, and a reply that follows that text must parse.
_IGNORED = frozenset({"lens"})


class ContractError(ValueError):
    """The reply does not meet the finding contract; the message says where."""


class UnknownSeverity(ContractError):
    """The one finding problem that drops the finding instead of refusing
    the reply."""


class Severity(StrEnum):
    BLOCKER = "blocker"
    MAJOR = "major"
    MINOR = "minor"
    NIT = "nit"

    @property
    def rank(self) -> int:
        """0 for a Blocker; a lower rank is more severe."""
        return list(Severity).index(self)


SEVERITIES = frozenset(severity.value for severity in Severity)
"""The severity words, for a reader that checks a string it was given."""


class Valence(StrEnum):
    DEFECT = "defect"
    IMPROVEMENT = "improvement"


class Route(StrEnum):
    ENG = "eng"
    IMPLEMENTER = "implementer"
    PRODUCT = "product"
    DESIGN = "design"
    LEGAL = "legal"
    LEADERSHIP = "leadership"


class Attribution(StrEnum):
    INTRODUCED = "introduced"
    PRE_EXISTING = "pre-existing"


@dataclass(frozen=True)
class LineRange:
    """`path:start` or `path:start-end`, 1-based and inclusive."""

    path: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 1:
            raise ValueError(
                f"a line range starts at line 1 or later, not {self.start}"
            )

    def __str__(self) -> str:
        span = str(self.start) if self.end == self.start else f"{self.start}-{self.end}"
        return f"{self.path}:{span}"


@dataclass(frozen=True)
class WholeFile:
    path: str

    def __str__(self) -> str:
        return self.path


@dataclass(frozen=True)
class DesignRef:
    """A `boundary:<from>→<to>` or `component:<name>` location."""

    ref: str

    def __str__(self) -> str:
        return self.ref


@dataclass(frozen=True)
class PullBody:
    """The pull request's own description (issue #713's harness-parity
    slice): a finding about what the description claims -- a stale CI
    line, a stack line that no longer matches. The location is one fixed
    string, the same path the parity key grades the body's findings by;
    the evidence is quoted from the description and verified against the
    text the controller held, like any file quote."""

    def __str__(self) -> str:
        return BODY_LOCATION


BODY_LOCATION = "pull_request.body"
Location = LineRange | WholeFile | DesignRef | PullBody


@dataclass(frozen=True)
class Finding:
    """One lens finding. `evidence` is the quoted source a `LineRange`
    finding rests on; the other locations have no single line to quote."""

    location: Location
    severity: Severity
    valence: Valence
    route: Route
    attribution: Attribution
    finding: str
    fix: str
    evidence: str = ""
    siblings: str = ""
    confidence: float | None = None
    """The lens's own confidence in the finding, 0 (least) to 1 (most)
    inclusive; `None` when the reply left it out or gave a value
    `confidence_from` cannot place in that range -- an unknown
    confidence, never guessed or clamped (issue #907). Nothing reads
    this to change the verdict, a severity floor, routing, or what gets
    posted; it rides along for #886's benchmark precision/recall."""

    suggestion: str = ""
    """The replacement text for exactly the lines `location` cites (D1328),
    or "" when the lens offered none or offered an unusable one. The
    controller posts it as a one-click suggestion only after checking it
    against the head file's lines (`suggestions.py`)."""

    @property
    def sets_verdict(self) -> bool:
        """Only an introduced defect sets the verdict (synthesis.md)."""
        return (
            self.valence is Valence.DEFECT
            and self.attribution is Attribution.INTRODUCED
        )


def finding_message(finding: Finding) -> str:
    """The finding as a reviewer's comment would say it: what is wrong,
    then the fix. A benchmark judge matches review comments by their
    prose, so this is what an exported finding carries as its message."""
    text = finding.finding.strip()
    fix = finding.fix.strip()
    if not fix:
        return text
    stop = "" if text.endswith((".", "!", "?")) else "."
    return f"{text}{stop} Fix: {fix}"


@dataclass(frozen=True)
class LensReply:
    lens: str
    body_sha256: str
    findings: tuple[Finding, ...]
    # One line per finding that was left out, naming the raw severity.
    dropped: tuple[str, ...] = ()


def parse_reply(text: str) -> LensReply:
    """The reply as one JSON object `{"lens", "body_sha256", "findings"}`,
    bare, or as the last fenced JSON object when prose surrounds it (the
    whole reply inside one fence is that last block)."""
    data = reply_json(text)
    if not isinstance(data, dict) or set(data) != _REPLY_KEYS:
        raise ContractError(
            "the reply must be an object with exactly the keys "
            "lens, body_sha256 and findings"
        )
    lens, digest, findings = reply_header(data)
    kept: list[Finding] = []
    dropped: list[str] = []
    for index, raw in enumerate(findings, 1):
        try:
            kept.append(_finding(index, raw))
        except UnknownSeverity as exc:
            dropped.append(dropped_note(exc, raw))
    return LensReply(lens, digest, tuple(kept), tuple(dropped))


def reply_header(data: dict[str, Any]) -> tuple[str, str, list[Any]]:
    """The `lens`, `body_sha256` and `findings` of a reply object whose keys
    the caller has checked, each validated."""
    lens, digest, findings = data["lens"], data["body_sha256"], data["findings"]
    if not isinstance(lens, str) or not isinstance(digest, str):
        raise ContractError("lens and body_sha256 must be strings")
    if len(lens) > MAX_LENS_CHARS:
        raise ContractError(f"lens is over {MAX_LENS_CHARS} characters")
    if DIGEST.fullmatch(digest) is None:
        raise ContractError("body_sha256 must be 64 lowercase hex characters")
    if not isinstance(findings, list):
        raise ContractError("findings must be a list")
    if len(findings) > MAX_FINDINGS:
        raise ContractError(f"more than {MAX_FINDINGS} findings")
    return lens, digest, findings


def reply_json(text: str) -> Any:
    """The JSON a model's reply holds: the whole reply, bare, or its last
    ```-fenced block. A model often writes prose before the JSON it meant as
    the reply; the last block is that JSON. A reply that holds neither is a
    `ContractError`. `json.loads` raises more than `JSONDecodeError` on a
    model's text: a plain `ValueError` for an integer of over 4,300 digits
    and a `RecursionError` for deep nesting (issue #1377). The fences are
    looked for only once the bare reply has failed: the search is quadratic
    on a long run of backticks."""
    stripped = text.strip()
    with contextlib.suppress(ValueError, RecursionError):
        return json.loads(stripped)
    for block in _ANY_FENCE.findall(stripped)[-1:]:
        with contextlib.suppress(ValueError, RecursionError):
            return json.loads(block)
    raise ContractError("the reply is not one JSON object")


def _finding(index: int, raw: Any) -> Finding:
    try:
        return _parse_finding(raw)
    except ContractError as exc:
        raise type(exc)(f"finding {index}: {exc}") from None


def _parse_finding(raw: Any) -> Finding:
    if not isinstance(raw, dict):
        raise ContractError("must be an object")
    unknown = set(raw) - set(_REQUIRED) - set(_OPTIONAL) - _IGNORED
    missing = [k for k in _REQUIRED if k not in raw]
    if unknown:
        raise ContractError(f"has keys outside the contract ({len(unknown)})")
    if missing:
        raise ContractError(f"is missing {', '.join(missing)}")
    text = {k: _text(k, raw.get(k, "")) for k in (*_REQUIRED, *_TEXT_OPTIONAL)}
    location = parse_location(text["location"])
    severity = _severity(text["severity"])
    valence = _member(Valence, "valence", text["valence"])
    route = _member(Route, "route", text["route"])
    attribution = _member(Attribution, "attribution", text["attribution"])
    body = _nonblank("finding", text["finding"])
    fix = _nonblank("fix", text["fix"])
    evidence = _evidence(location, text["evidence"])
    confidence = confidence_from(raw.get("confidence"))
    _check_axes(severity, valence, route, attribution)
    # Last, so a finding with an unknown severity and any other problem
    # refuses the reply rather than being dropped.
    if severity is None:
        raise UnknownSeverity("severity must be one of blocker, major, minor, nit")
    return Finding(
        location,
        severity,
        valence,
        route,
        attribution,
        body,
        fix,
        evidence,
        text["siblings"],
        confidence=confidence,
        suggestion=suggestion_from(raw.get("suggestion")),
    )


def suggestion_from(value: Any) -> str:
    """A finding's `suggestion`: a non-blank string of at most
    `MAX_SUGGESTION_LINES` lines and `MAX_SUGGESTION_CHARS` characters,
    kept exactly as written (indentation matters), or "" for anything
    else. Like `confidence_from` it never raises: a fix offer that cannot
    be used costs the offer, never the finding or the reply."""
    if not isinstance(value, str) or not value.strip():
        return ""
    if len(value) > MAX_SUGGESTION_CHARS:
        return ""
    if len(value.rstrip("\n").split("\n")) > MAX_SUGGESTION_LINES:
        return ""
    return value


def confidence_from(value: Any) -> float | None:
    """A finding's `confidence`: a number in `[0, 1]` inclusive, or
    `None` for anything else -- missing, the wrong type, out of range,
    or not finite (`NaN`/`inf`). Issue #907's contract: unlike severity,
    an unusable confidence is never a reason to drop the finding or
    refuse the reply, so this never raises; it is also never guessed or
    clamped into range. Shared with `attestation.py`'s ledger read-back,
    so a value written by this parser and one read back from a stored
    record are judged the same way.

    The range check alone -- not `math.isfinite` -- is what rejects
    `NaN`/`inf` here: `NaN` fails every ordered comparison by IEEE 754's
    own rules, and `inf`/`-inf` compare normally but fall outside
    `[0, 1]` either way, so the comparison already excludes both. Using
    `math.isfinite` first would convert an arbitrary-precision `int` to
    `float` to test it, which raises `OverflowError` on one too large to
    represent (e.g. a stored or replied `confidence` of `10**400`) --
    exactly the exception this function promises never to raise."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not 0.0 <= value <= 1.0:
        return None
    return float(value)


def _text(key: str, value: Any) -> str:
    if not isinstance(value, str):
        raise ContractError(f"{key} must be a string")
    if len(value) > MAX_TEXT_CHARS:
        raise ContractError(f"{key} is over {MAX_TEXT_CHARS} characters")
    return value


def _nonblank(key: str, value: str) -> str:
    if not value.strip():
        raise ContractError(f"{key} is empty")
    return value


# Closed. A string outside this set and the four severity names drops the
# finding.
_SEVERITY_ALIASES = {
    "critical": Severity.BLOCKER,
    "crit": Severity.BLOCKER,
    "blocking": Severity.BLOCKER,
    "high": Severity.MAJOR,
    "medium": Severity.MINOR,
    "moderate": Severity.MINOR,
    "low": Severity.NIT,
    "trivial": Severity.NIT,
}
_RAW_SEVERITY_CHARS = 80


def _severity(value: str) -> Severity | None:
    """Case, surrounding whitespace and the closed alias set, then the
    four names, or None. The raw text is not rewritten into the finding."""
    key = value.strip().lower()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in "'\"":
        key = key[1:-1].strip()
    key = key.strip(".,:;!")
    try:
        return Severity(key)
    except ValueError:
        return _SEVERITY_ALIASES.get(key)


def dropped_note(exc: UnknownSeverity, raw: dict[str, str]) -> str:
    """The contract message plus the raw severity, so a later log can
    show the value that was refused."""
    shown = " ".join(raw["severity"].split())[:_RAW_SEVERITY_CHARS]
    return f"{exc}; raw severity {shown!r}"


def _member[E: StrEnum](enum: type[E], key: str, value: str) -> E:
    try:
        return enum(value.strip().lower())
    except ValueError:
        allowed = ", ".join(m.value for m in enum)
        raise ContractError(f"{key} must be one of {allowed}") from None


def parse_location(text: str) -> Location:
    """A design reference, a line range (a location ending `:<n>` or
    `:<n>-<m>`), or a whole file. Paths follow the bridge's path rules.

    A double quote is refused: the round record writes the location
    quoted, and a quote inside the path would end the record's location
    at the wrong place on the next read -- the finding would re-anchor
    to a truncated path (round-5 review of #748)."""
    if len(text) > MAX_LOCATION_CHARS:
        raise ContractError(f"location is over {MAX_LOCATION_CHARS} characters")
    if '"' in text:
        raise ContractError("location path may not contain a double quote")
    if _DESIGN.fullmatch(text):
        return DesignRef(text)
    if text == BODY_LOCATION:
        return PullBody()
    lines = _RANGE.fullmatch(text)
    path = lines.group("path") if lines else text
    problem = path_problem(path)
    if problem is not None:
        raise ContractError(f"location path {problem}")
    if lines is None:
        return WholeFile(path)
    start = int(lines.group("start"))
    end = int(lines.group("end") or start)
    if end < start or end > MAX_LINE:
        raise ContractError("location line range must run forward, within the file")
    return LineRange(path, start, end)


def _evidence(location: Location, evidence: str) -> str:
    if isinstance(location, PullBody):
        if not evidence.strip():
            raise ContractError(
                "a pull-request-body finding must quote the description"
            )
        return evidence
    if not isinstance(location, LineRange):
        return evidence
    if not evidence.strip():
        raise ContractError("a file:line finding must quote its evidence")
    if len(evidence.splitlines()) > MAX_EVIDENCE_LINES:
        raise ContractError(f"evidence is over {MAX_EVIDENCE_LINES} lines")
    return evidence


def _check_axes(
    severity: Severity | None,
    valence: Valence,
    route: Route,
    attribution: Attribution,
) -> None:
    """The contract's own rules: an improvement is a nit for the
    implementer, and a pre-existing finding goes to the implementer. An
    unknown severity (None) is checked by the caller."""
    if valence is Valence.IMPROVEMENT and (
        severity not in (None, Severity.NIT) or route is not Route.IMPLEMENTER
    ):
        raise ContractError("an improvement must be severity nit, route implementer")
    if attribution is Attribution.PRE_EXISTING and route is not Route.IMPLEMENTER:
        raise ContractError("a pre-existing finding must be route implementer")
