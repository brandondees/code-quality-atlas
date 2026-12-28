# SPDX-License-Identifier: MIT
# tests/test_license_expression_rule.py
"""SPDX `OR` lets the recipient choose a license; only `AND` applies both. The
license lenses had it backwards and reported dual-licensed packages (#1543)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_TEXTS = [ROOT / "docs/research/cluster-6-evolution.md", ROOT / "skills/manifest.yaml"]
_TEXTS += sorted((ROOT / "skills").rglob("*.md"))
_TEXTS += sorted((ROOT / "skills").rglob("eval.json"))


@pytest.mark.parametrize("path", _TEXTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_text_calls_a_dual_license_one_that_slips_past_a_list(path):
    text = " ".join(path.read_text(encoding="utf-8").split())
    assert not re.search(
        r"GPL-3\.0-only OR MIT`? (clearing|slipping past|against a deny-list)", text
    )
