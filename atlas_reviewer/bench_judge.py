# SPDX-License-Identifier: MIT
"""The benchmark's own published metric, computed with the benchmark's
own judge, behind a port (issue #886; Brandon, 2026-12-07).

AACR-Bench's published metric is file-level semantic coverage: golden
and generated comments are grouped by normalized file path; one judge
call per generated comment compares it against a numbered list of all
reference comments in the same file and names every reference comment
expressing the same concern (one generated comment may cover several);
precision's numerator is deduplicated greedily in generation order, so
a comment re-covering already-covered goldens is a duplicate hit, not a
new one. The rates are the vendor's own definitions:

- `file_semantic_match_rate` (precision): matched generated comments /
  generated comments;
- `file_semantic_recall_rate` (recall): covered goldens / goldens;
- `balanced_score`: the harmonic mean of the two.

The judge prompt here is transcribed from the vendor's evaluation code
(`evaluation/judge.py`, `match_llm_file_level`) at the pinned revision
below, and the metric never runs through any other judge: our own
span-graded score is the other number, and the two are reported side by
side, never blended.

The port keeps the judge call out of the tests: `ScriptedJudge` answers
from a script offline, and the real judge is the operator's -- an
OpenAI-compatible chat call with the operator's own key, run from the
operator's machine (`OpenRouterJudge`), never exercised here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from atlas_reviewer.bench_key import BenchRow
from atlas_reviewer.openrouter import OpenRouterProvider
from atlas_reviewer.parity_key import CitedFinding
from atlas_reviewer.ports import Prompt

VENDOR_EVAL_REVISION = "f9d7b048b15fb3c9b063333e0141c350bd885fe0"
"""The pinned revision of the vendor's evaluation code -- the aacr-bench
repository (github.com/alibaba/aacr-bench), not the open-code-review
repository issue #886 links to -- that the judge prompt and the matching
procedure are transcribed from."""

JUDGE_PROMPT_VERSION = "match_llm_file_level@" + VENDOR_EVAL_REVISION[:12]

JUDGE_OUTPUT_TOKENS = 3000

VENDOR_JUDGE_SAMPLING = {
    "temperature": 0,
    "top_p": 0.95,
    "max_output_tokens": JUDGE_OUTPUT_TOKENS,
    "thinking": "disabled",
}
"""The vendor's own judge call settings at the pinned revision
(`match_llm_file_level`'s chat call) -- the call's TARGETS. The live
judge sends all four on its request (#1147): `SENT_JUDGE_SAMPLING` as
request parameters, the output cap as the call's `max_tokens` and
`thinking` disabled as `reasoning: {"enabled": false}`. The report
records the targets, what was sent, and which were not."""

SENT_JUDGE_SAMPLING: dict[str, float] = {"temperature": 0, "top_p": 0.95}
"""The targets the live judge sends as plain request parameters. The
vendor's output cap, `JUDGE_OUTPUT_TOKENS`, is the `max_tokens` every
live judge call sends and the figure its reservation is priced from."""

_ARRAY = re.compile(r"\[[\d,\s]*\]")


class JudgePort(Protocol):
    """The one shape the metric needs: the judge's matching of one
    generated comment against the same file's numbered reference
    comments, 1-based indexes into the list it was shown."""

    def match(
        self,
        path: str,
        generated_note: str,
        generated_lines: str,
        reference_notes: Sequence[str],
        reference_lines: Sequence[str],
    ) -> tuple[int, ...]: ...


@dataclass(frozen=True)
class ScriptedJudge:
    """The offline judge: a script keyed by the generated note, the way
    the review's own scripted models are keyed on their turn's marker.
    An unmatched note matches nothing, which is the metric's honest
    reading of an unjudged comment."""

    script: Mapping[str, tuple[int, ...]]
    calls: list[tuple[str, str]] = field(default_factory=list)
    model: str | None = None

    def match(
        self,
        path: str,
        generated_note: str,
        generated_lines: str,
        reference_notes: Sequence[str],
        reference_lines: Sequence[str],
    ) -> tuple[int, ...]:
        self.calls.append((path, generated_note))
        matched = self.script.get(generated_note, ())
        return tuple(index for index in matched if 1 <= index <= len(reference_notes))


def vendor_prompt(
    path: str,
    generated_note: str,
    generated_lines: str,
    reference_notes: Sequence[str],
    reference_lines: Sequence[str],
) -> str:
    """The vendor's file-level judge prompt, verbatim in structure and
    wording from the pinned revision: the generated comment, the
    numbered reference comments of the same file, and the last-line JSON
    array of matched numbers."""
    numbered = "\n".join(
        f"{index}. [L{lines}] {note}"
        for index, (note, lines) in enumerate(
            zip(reference_notes, reference_lines, strict=True), 1
        )
    )
    return f"""
-Role-

You are an expert code reviewer comparing review comments for semantic equivalence.

-Task-

Given a Generated Comment and a numbered list of Reference Comments (all from the same file: {path}), determine which Reference Comments express the same concern or suggestion as the Generated Comment.

Focus solely on semantic equivalence of the underlying issue — ignore differences in wording, tone, formatting, or exact line numbers. If the Generated Comment addresses the same core problem as a Reference Comment, include that Reference Comment's number.

-Generated Comment-
[L{generated_lines}] {generated_note}

-Reference Comments-
{numbered}

-Output-

For each Reference Comment, briefly state whether it matches and why (one line each).
Then return a JSON array of matched numbers on the LAST line. If none match, return [].

Example:
1. Match — both flag the uninitialized variable risk
2. No match — ref discusses naming, generated discusses null check
3. Match — same concern about missing error handling

[1, 3]

Your answer:
"""


def parse_matched(reply: str, reference_count: int) -> tuple[int, ...]:
    """The matched numbers in the reply's last bracketed array, clamped
    to the reference list. No array, or none within range, matches
    nothing -- the vendor's own reading of an unusable reply
    (`usable_reply` tells the two apart)."""
    return tuple(
        index for index in _last_array(reply) or () if 1 <= index <= reference_count
    )


def usable_reply(reply: str, reference_count: int) -> bool:
    """Whether the judge answered at all: an empty array is a real "no
    match", and no array, or one that names only numbers it was not shown,
    is not (#1441)."""
    parsed = _last_array(reply)
    return parsed is not None and (
        not parsed or bool(parse_matched(reply, reference_count))
    )


def _last_array(reply: str) -> list[int] | None:
    """The reply's last bracketed array of numbers, or None."""
    arrays = _ARRAY.findall(reply)
    if not arrays:
        return None
    try:
        parsed: list[int] = json.loads(arrays[-1])
    except json.JSONDecodeError:
        return None
    return parsed


@dataclass(frozen=True)
class OpenRouterJudge:
    """The real judge, the operator's to run: an OpenAI-compatible chat
    call through the review's provider port, at the judge model the
    operator names. The adapter builds the vendor prompt and reads the
    matched numbers out of the reply; the provider owns the key, the
    route and the spend. The vendor's
    own judge call pins its sampling (temperature 0, top_p 0.95, 3000
    output tokens, thinking disabled) -- recorded in the vendor section
    as the benchmark's call shape. This transport sends all four on
    every request: temperature and top_p as parameters, the 3000-token
    cap as the call's `max_tokens` (the reservation is priced from it),
    and thinking off as `reasoning: {"enabled": false}`. It refuses a
    route that cannot take any of them rather than dropping one."""

    model: str
    provider: OpenRouterProvider
    calls: list[str] = field(default_factory=list)
    unusable: list[str] = field(default_factory=list)
    """The path of each generated comment whose reply was no answer."""

    def applied_sampling(self) -> dict[str, Any]:
        """The settings that rode a served request: all four vendor
        targets once a call has been served, empty before any. The
        provider refuses a call whose endpoints cannot take any of them,
        so a served call carried them."""
        return dict(VENDOR_JUDGE_SAMPLING) if self.calls else {}

    def match(
        self,
        path: str,
        generated_note: str,
        generated_lines: str,
        reference_notes: Sequence[str],
        reference_lines: Sequence[str],
    ) -> tuple[int, ...]:
        prompt = Prompt(
            system="",
            user=vendor_prompt(
                path,
                generated_note,
                generated_lines,
                reference_notes,
                reference_lines,
            ),
        )
        reply = self.provider.complete(
            prompt,
            sampling=SENT_JUDGE_SAMPLING,
            max_output_tokens=JUDGE_OUTPUT_TOKENS,
            reasoning_off=True,
        )
        self.calls.append(path)
        if not usable_reply(reply, len(reference_notes)):
            self.unusable.append(path)
        return parse_matched(reply, len(reference_notes))


def normalize_path(path: str) -> str:
    """The vendor's path normalization: backslashes and escaped
    backslashes become forward slashes."""
    return path.replace("\\/", "/").replace("\\", "/")


def strip_thinking_tags(note: str) -> str:
    """The vendor's comment cleaning: `<details>` blocks removed, runs
    of blank lines collapsed, ends trimmed."""
    cleaned = re.sub(r"<details>.*?</details>", "", note, flags=re.DOTALL)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _reference_groups(
    rows: Sequence[BenchRow],
) -> dict[str, list[tuple[int, str, str]]]:
    """The reference side of the vendor metric: each row's cleaned note,
    grouped by normalized path, in row order -- the list the judge is
    shown for a generated comment in that file, and the grouped
    denominator recall reads."""
    references: dict[str, list[tuple[int, str, str]]] = {}
    for index, row in enumerate(rows):
        note = strip_thinking_tags(row.note)
        if not note or not row.path:
            continue
        lines = _lines_field(row.line_start, row.line_end)
        references.setdefault(normalize_path(row.path), []).append((index, note, lines))
    return references


def raw_note(finding: CitedFinding) -> str:
    """The generated comment the judge reads: the finding's own prose
    when the run file recorded it, else -- a run file from before the
    field existed -- its quoted evidence. The vendor's judge compares
    review comments with review comments; quoted source lines are not
    one, so a quote-only note can match nothing it should."""
    return finding.message if finding.message is not None else finding.quote


def _generated_entries(
    generated: Sequence[CitedFinding],
) -> list[tuple[str, str, str, CitedFinding]]:
    """The generated side of the vendor metric: each finding's cleaned
    note with its normalized path and span, in generation order -- the
    comments the judge is asked about, one call each that has a file
    with reference comments."""
    entries: list[tuple[str, str, str, CitedFinding]] = []
    for finding in generated:
        note = strip_thinking_tags(raw_note(finding))
        if not note or not finding.path:
            continue
        lines = _lines_field(finding.line, finding.end_line)
        entries.append((normalize_path(finding.path), note, lines, finding))
    return entries


def planned_judge_prompts(
    rows: Sequence[BenchRow],
    generated: Sequence[CitedFinding],
) -> list[str]:
    """The judge prompts the vendor metric will send for these inputs,
    computed before any call: one per generated comment whose file
    carries reference comments, the same entries `vendor_metric` judges,
    built by the same prompt builder the live judge sends them with. The
    bench probe sizes the judge's own call budget from these before the
    first one is sent."""
    references = _reference_groups(rows)
    prompts: list[str] = []
    for path, note, lines, _finding in _generated_entries(generated):
        same_file = references.get(path, [])
        if not same_file:
            continue
        prompts.append(
            vendor_prompt(
                path,
                note,
                lines,
                [ref_note for _, ref_note, _ in same_file],
                [ref_lines for _, _, ref_lines in same_file],
            )
        )
    return prompts


def vendor_metric(
    rows: Sequence[BenchRow],
    generated: Sequence[CitedFinding],
    judge: JudgePort,
) -> dict[str, Any]:
    """The published metric over the rows and generated findings the
    caller passes, computed with the vendor's own procedure and
    denominators.

    The metric itself applies no scope: its reference side is every row
    the caller passes, unfiltered by the scope skips (rows whose cleaned
    note or path is empty still drop out -- the denominator paragraph
    below), and the labels are not consulted --
    the vendor's procedure grades semantic coverage. The scope skips and
    the labels are the caller's own accounting (the span-graded score's
    and the report's), and a caller that wants the vendor's number to
    cover a filtered sample passes the filtered rows. Our own
    span-graded score is where the labels act; the report carries the
    two numbers side by side. A generated finding's note is its own
    prose (the run file's `message`: what is wrong, then the fix), its
    quoted evidence only for a run file recorded before that field
    existed, and its lines the span the finding carries.

    The denominators are the vendor's own reading: `generated_notes`
    counts every raw non-empty note -- before the `<details>` cleaning,
    whatever its path -- including the comments that match nothing,
    exactly as the vendor's metrics doc defines it; the reference side
    counts the comments with non-empty cleaned text grouped by path,
    which is what the judge can match -- deliberately narrower than a
    generated side's raw count, because a reference the judge cannot
    match is excluded from the matching and from its denominator alike,
    keeping recall reachable; recorded here so the difference from a
    raw-count reading of the reference side is a decision, not an
    oversight. A rate with no denominator is
    0.0, not a None: the vendor reports zero, and a None would read as
    an absence in a JSON report."""
    references = _reference_groups(rows)
    generated_entries = _generated_entries(generated)

    covered: set[int] = set()
    matched_generated = 0
    per_comment: list[dict[str, Any]] = []
    for path, note, lines, _finding in generated_entries:
        same_file = references.get(path, [])
        matched = (
            ()
            if not same_file
            else judge.match(
                path,
                note,
                lines,
                [ref_note for _, ref_note, _ in same_file],
                [ref_lines for _, _, ref_lines in same_file],
            )
        )
        hit = {same_file[number - 1][0] for number in matched}
        new_hits = hit - covered
        per_comment.append(
            {
                "path": path,
                "matched_gt_indices": sorted(hit),
                "hit_new_gt": bool(new_hits),
            }
        )
        covered.update(hit)
        if new_hits:
            matched_generated += 1
    # The vendor's own denominator rule: every raw non-empty generated
    # note counts, before the cleaning and whatever its path -- the
    # comments that match nothing are in the precision denominator, not
    # silently dropped from it.
    generated_notes = sum(1 for finding in generated if raw_note(finding))
    unusable = list(getattr(judge, "unusable", ()))
    expected_notes = sum(len(entries) for entries in references.values())
    precision = _rate(matched_generated, generated_notes)
    recall = _rate(len(covered), expected_notes)
    return {
        "metric": "file-level semantic coverage (the benchmark's own published metric)",
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "judge": type(judge).__name__,
        "judge_model": getattr(judge, "model", None),
        "judge_sampling": _judge_sampling(judge),
        "expected_notes": expected_notes,
        "generated_notes": generated_notes,
        "matched_file_semantic_notes": len(covered),
        "matched_generated_notes": matched_generated,
        "file_semantic_match_rate": precision,
        "file_semantic_recall_rate": recall,
        "balanced_score": _balanced(precision, recall),
        # Replies that were a refusal or malformed. The rates read them as
        # "no match", as the vendor does, so a low rate beside a count here
        # is the judge's failure and not the review's.
        "unusable_replies": len(unusable),
        "unusable_reply_paths": unusable,
        "generated_comments": per_comment,
    }


def _judge_sampling(judge: object) -> dict[str, Any]:
    """The report's sampling record: the vendor's targets, what the judge
    reports it sent, and the targets it did not send. A judge that makes
    no request of its own (the scripted one) reports no applied record,
    so `applied` stays the unknown string and `pinned` False. `pinned` is
    True only when every target was sent."""
    targets = dict(VENDOR_JUDGE_SAMPLING)
    reporter = getattr(judge, "applied_sampling", None)
    if reporter is None:
        return {
            "vendor_targets": targets,
            "applied": "unknown -- this judge makes no request of its own",
            "pinned": False,
        }
    applied = dict(reporter())
    return {
        "vendor_targets": targets,
        "applied": applied,
        "not_applied": sorted(set(targets) - set(applied)),
        "pinned": applied == targets,
    }


def _lines_field(start: int | None, end: int | None) -> str:
    """The vendor's own line rendering: both bounds joined by a dash --
    `5-5`, never `5` -- or `?` when the span carries none."""
    if start is None or end is None:
        return "?"
    return f"{start}-{end}"


def _rate(numerator: int, denominator: int) -> float:
    """The vendor's rounding of a rate: 0 on an empty denominator, a
    plain zero the report can compare, never a None it must special
    case."""
    if denominator == 0:
        return 0.0
    return round(numerator / denominator, 3)


def _balanced(precision: float, recall: float) -> float:
    """The harmonic mean of the two rates, 0 when both are 0."""
    if precision + recall == 0:
        return 0.0
    return round(2 * precision * recall / (precision + recall), 3)
