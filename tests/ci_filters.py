# SPDX-License-Identifier: MIT
# tests/ci_filters.py
"""Read ci.yml's path filters, shared by the `test_ci_*.py` guards."""

import fnmatch
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_filter_globs() -> dict:
    """The `changes` job's dorny/paths-filter filter map."""
    ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ci = yaml.safe_load(ci_text)
    # The filters live in the shared `changes` job since the gate split:
    # every downstream job gates itself on that job's outputs.
    filter_step = next(
        s
        for s in ci["jobs"]["changes"]["steps"]
        if s.get("uses", "").startswith("dorny/paths-filter@")
    )
    # dorny/paths-filter's `filters:` input is itself a YAML document
    # embedded as a string -- parse it a second time to get the real list.
    return yaml.safe_load(filter_step["with"]["filters"])


def matches_any_glob(rel_path: str, globs: list) -> bool:
    for pattern in globs:
        if pattern.endswith("/**"):
            prefix = pattern[:-3]
            if rel_path == prefix or rel_path.startswith(prefix + "/"):
                return True
            continue
        # dorny/paths-filter (picomatch-backed) matches segment-by-segment:
        # a pattern with no "**" must have the same number of "/"-separated
        # segments as the path, and each segment matches independently -- a
        # bare "*" never crosses a "/". Plain fnmatch.fnmatch on the whole
        # string would get this wrong: Python's fnmatch has no notion of "/"
        # as a separator, so "*.py" would (incorrectly) report a match
        # against "src/foo.py" too, when the real filter -- and this repo's
        # actual `*.py` entry, which is deliberately root-level-only per its
        # neighboring skills/**/tooling/**/tests/**/etc. globs -- would not.
        # (CodeRabbit finding, PR #340 round 4.)
        pattern_segs = pattern.split("/")
        path_segs = rel_path.split("/")
        if len(pattern_segs) != len(path_segs):
            continue
        if all(fnmatch.fnmatch(p, seg) for p, seg in zip(path_segs, pattern_segs)):
            return True
    return False
