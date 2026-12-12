# SPDX-License-Identifier: MIT
"""Recorded runs as ReviewBench judging input (issue #886's second
benchmark).

ReviewBench (GitHub's open code-review benchmark, MIT) judges a
reviewer's findings against a human-reviewed golden set with its own
judging CLI, run offline by whoever holds a judge key. Its input is one
JSON file per pull request: the pull request's repository URL, number,
base and head, the agent's name, and the findings -- each a file, a
line span on the head side, and a message saying what is wrong.

This module only converts. A recorded run (the eval-run run file's
shape, loaded by `parity_key.load_run`) is matched to its benchmark
pull request by head commit in the benchmark's own corpus manifest,
since the run file records the head but not the repository or base.
Only verified findings are exported, one entry per finding. A finding
the format cannot carry is not exported and is named with its reason:
no line span (the format requires one), or no message (a run file
recorded before the run file carried the finding's prose -- its quote
is source lines, and a judge reading source lines as a comment would
grade the export, not the review). Nothing is scored here, and the
benchmark's judge is never re-implemented: the scores come from the
benchmark's own CLI.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atlas_reviewer.eval_harness import EvalFormatError
from atlas_reviewer.parity_key import CitedFinding, ParityRun

_SHA = re.compile(r"[0-9a-f]{40}")
_AGENT = re.compile(r"[a-z0-9][a-z0-9._-]{1,63}")
_REPO = re.compile(r"https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")


@dataclass(frozen=True)
class CorpusPull:
    """One pull request of the benchmark's corpus manifest."""

    repo: str
    pr_number: int
    base: str
    head: str

    @property
    def key(self) -> str:
        """The file stem the export writes: owner_name_number-head8, the
        benchmark's own golden-file naming."""
        owner_name = self.repo.removeprefix("https://github.com/").replace("/", "_")
        return f"{owner_name}_{self.pr_number}-{self.head[:8]}"


@dataclass(frozen=True)
class Export:
    """One run's judging-input document and the findings left out."""

    pull: CorpusPull
    document: dict[str, Any]
    skipped: tuple[dict[str, Any], ...]


def load_manifest(path: Path) -> dict[str, CorpusPull]:
    """The corpus manifest's pull requests, keyed by head commit.

    The manifest is the benchmark's `corpus/manifest.json`: a list of
    objects carrying at least `repo`, `pr_number`, `base` and `head`.
    Anything else in an entry is ignored. A head that two entries share
    is refused, because a run could not be matched to one of them."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EvalFormatError(f"corpus manifest {path}: {exc}") from exc
    if not isinstance(raw, list):
        raise EvalFormatError(f"corpus manifest {path} must be a list")
    pulls: dict[str, CorpusPull] = {}
    for index, entry in enumerate(raw):
        pull = _pull(entry, f"corpus manifest entry {index}")
        if pull.head in pulls:
            raise EvalFormatError(
                f"corpus manifest entry {index} repeats head {pull.head}"
            )
        pulls[pull.head] = pull
    return pulls


def export_run(run: ParityRun, pulls: Mapping[str, CorpusPull], agent: str) -> Export:
    """The run as one judging-input document.

    Refused when the agent name breaks the benchmark's naming rule or
    the run's head commit is not in the manifest."""
    if _AGENT.fullmatch(agent) is None:
        raise EvalFormatError(
            "agent must be 2-64 lowercase letters, digits, dots, "
            "underscores or dashes, starting with a letter or digit"
        )
    pull = pulls.get(run.head_sha)
    if pull is None:
        raise EvalFormatError(
            f"{run.name}: head {run.head_sha} is not in the corpus manifest"
        )
    if pull.pr_number != run.pr:
        raise EvalFormatError(
            f"{run.name}: pull request {run.pr} does not match the "
            f"manifest's {pull.pr_number} for head {run.head_sha}"
        )
    findings: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for index, finding in enumerate(run.findings):
        line, message = finding.line, finding.message
        reason = _skip_reason(finding)
        if reason is not None or line is None or message is None:
            skipped.append({"finding": index, "path": finding.path, "reason": reason})
            continue
        findings.append(
            {
                "file": finding.path.removeprefix("./"),
                "start_line": line,
                "end_line": finding.end_line or line,
                "message": message,
                "producer": agent,
            }
        )
    usage: dict[str, float | int] = {}
    if run.cost_usd is not None:
        usage["cost_usd"] = run.cost_usd
    if run.wall_seconds is not None:
        usage["time_in_ms"] = round(run.wall_seconds * 1000)
    if run.input_tokens is not None:
        usage["prompt_tokens"] = run.input_tokens
    if run.output_tokens is not None:
        usage["completion_tokens"] = run.output_tokens
    if run.cache_read_tokens is not None:
        usage["cached_tokens"] = run.cache_read_tokens
    document: dict[str, Any] = {
        "pr": {
            "repo": pull.repo,
            "pr_number": pull.pr_number,
            "base": pull.base,
            "head": pull.head,
        },
        "agent": agent,
        "findings": findings,
    }
    if usage:
        document["usage"] = usage
    return Export(pull, document, tuple(skipped))


def write_exports(
    runs: Sequence[ParityRun],
    pulls: Mapping[str, CorpusPull],
    agent: str,
    out: Path,
) -> dict[str, Any]:
    """Every run exported into ``out``, one file per run, and a summary.

    Two runs of one pull request are written to separate files (the
    run's repetition is in the name); the benchmark's loader combines
    findings across files that name the same pull request, so pass one
    repetition per judging directory when the repetitions are meant to
    be scored apart. The summary names every finding left out."""
    exports = [export_run(run, pulls, agent) for run in runs]
    out.mkdir(parents=True, exist_ok=True)
    files: list[dict[str, Any]] = []
    exported = skipped = 0
    for run, export in zip(runs, exports, strict=True):
        name = f"{export.pull.key}.r{run.repetition}.json"
        (out / name).write_text(
            json.dumps(export.document, indent=2) + "\n", encoding="utf-8"
        )
        files.append(
            {
                "run": run.name,
                "file": name,
                "exported": len(export.document["findings"]),
                "skipped": list(export.skipped),
            }
        )
        exported += len(export.document["findings"])
        skipped += len(export.skipped)
    return {
        "benchmark": "reviewbench",
        "agent": agent,
        "runs": files,
        "exported": exported,
        "skipped": skipped,
    }


def _skip_reason(finding: CitedFinding) -> str | None:
    if not finding.verified:
        return "not verified"
    if finding.line is None:
        return "no line span (the format requires one)"
    if finding.message is None:
        return "no message (a run file recorded before findings carried their prose)"
    return None


def _pull(value: object, name: str) -> CorpusPull:
    if not isinstance(value, dict):
        raise EvalFormatError(f"{name} must be an object")
    repo = value.get("repo")
    if not isinstance(repo, str) or _REPO.fullmatch(repo) is None:
        raise EvalFormatError(
            f"{name} repo must be a https://github.com/owner/name URL"
        )
    number = value.get("pr_number")
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        raise EvalFormatError(f"{name} pr_number must be a positive integer")
    commits = []
    for field in ("base", "head"):
        sha = value.get(field)
        if not isinstance(sha, str) or _SHA.fullmatch(sha) is None:
            raise EvalFormatError(f"{name} {field} must be 40 lowercase hex characters")
        commits.append(sha)
    return CorpusPull(repo, number, commits[0], commits[1])
