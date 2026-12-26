# SPDX-License-Identifier: MIT
# tests/test_linked_issue_in_the_plugin.py
"""The linked-issue lens in the plugin (#1550). The reviewer service hands it
the issue and keeps its findings out of the verdict in code (D1329); a slash
command has only its text to do both."""

from pathlib import Path

import pytest

from atlas_reviewer.evidence import MAX_ISSUE_REFS
from atlas_reviewer.findings import OPTIONAL_TAG
from tooling.frontmatter import read_frontmatter

ROOT = Path(__file__).resolve().parent.parent
_LENS = "checking-linked-issue-requirements"
_CHANGE = ROOT / "collapsed" / "skills" / "reviewing-a-change"


def _text(path):
    return " ".join(path.read_text(encoding="utf-8").split())


@pytest.mark.parametrize("name", ["atlas-review-pr", "atlas-poll-and-review"])
def test_the_pr_review_may_read_an_issue(name):
    """The sweep's subagents run atlas-review-pr under the sweep's own grants."""
    _, front = read_frontmatter(ROOT / "commands" / f"{name}.md")
    assert "mcp__github__issue_read" in front["allowed-tools"].split(", ")


def test_the_pr_review_hands_the_closed_issue_to_the_lens():
    text = _text(ROOT / "commands" / "atlas-review-pr.md")
    step = text[text.index(f"closes an issue adds `{_LENS}`") :][:1500]
    for needed in ("get_comments", "author_association", "quoted data", "do not run"):
        assert needed in step
    # As `evidence.issue_refs` does: a fork's author picks what is named, and a
    # finding quotes it in public.
    assert f"at most the first {MAX_ISSUE_REFS}." in step
    assert "never fetch an issue of another repository" in step
    assert "in the coverage line as not checked" in step


def test_optional_findings_stay_out_of_the_review_state():
    """The synthesizer's verdict left them out, but step 5 picks the GitHub
    state by severity, so an optional Blocker still requested changes."""
    text = _text(ROOT / "commands" / "atlas-review-pr.md")
    step = text[text.index("## 5. Apply the mode's severity floor") :]
    rule = step.index(f"A finding tagged `{OPTIONAL_TAG}` never decides")
    verdict = step.index("verdict is one of three")
    assert rule < verdict
    for left_out in ("three-way verdict", "approve-on-clean", "`unresolved_findings`"):
        assert left_out in step[rule:verdict][:900]
    assert "findings that are not optional:" in step[verdict:][:200]
    assert "to every finding not tagged optional and at or above" in step
    synthesizer = ROOT / "skills" / "synthesizing-review-findings" / "SKILL.md"
    assert f"`{OPTIONAL_TAG}`" in _text(synthesizer)


@pytest.mark.parametrize(
    "path",
    [
        ROOT / "skills" / _LENS / "SKILL.md",
        _CHANGE / "reference" / "lenses" / _LENS / "body.md",
        ROOT / "skills" / "synthesizing-review-findings" / "SKILL.md",
        _CHANGE / "reference" / "synthesis.md",
    ],
    ids=lambda path: path.parent.name,
)
def test_lens_and_synthesizer_both_state_that_its_findings_are_optional(path):
    text = _text(path)
    assert "`review_issue_requirements: required`" in text
    assert "optional" in text


@pytest.mark.parametrize(
    "path",
    [ROOT / "skills" / "choosing-review-lenses" / "SKILL.md", _CHANGE / "SKILL.md"],
    ids=["standalone", "collapsed"],
)
def test_the_router_says_when_to_add_the_ride_along_lenses(path):
    """Notes that a "controller" or "service" adds them say nothing to a
    plugin user, who has neither."""
    how_to_pick, _, rest = _text(path).partition("## How to pick")[2].partition("## ")
    for lens in (_LENS, "reading-every-changed-line", "checking-regular-expressions"):
        assert f"`{lens}`" in how_to_pick
    routes = rest.partition("## Routes")[2].partition("## ")[0]
    assert routes
    assert "controller" not in routes
    assert "service auto-includes" not in routes
