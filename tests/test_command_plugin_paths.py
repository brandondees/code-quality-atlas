# SPDX-License-Identifier: MIT
# tests/test_command_plugin_paths.py
"""A slash command runs in the user's repository, where the plugin's own
`templates/`, `docs/` and `commands/` files are not (#1554). A command that
needs one must give the path under `${CLAUDE_PLUGIN_ROOT}` or the fetch from
the source repository in the same paragraph."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_BARE_PATH = re.compile(r"`((?:templates|docs|commands)/[\w./-]+\.md)`")
_REACHABLE = ("${CLAUDE_PLUGIN_ROOT}/", "mcp__github__get_file_contents")

# Named for the reader ("see ..."), not opened by the command.
_CITATIONS = {
    ("atlas-code-review.md", "templates/REVIEW.md"),
    ("atlas-init.md", "docs/install.md"),
    ("atlas-init.md", "docs/runbooks/pr-review-automation.md"),
    ("atlas-rebase-stale.md", "docs/runbooks/pr-review-automation.md"),
    ("atlas-review-pr.md", "docs/runbooks/pr-review-automation.md"),
    ("atlas-review-pr.md", "templates/REVIEW.md"),
}


def _bare_paths(text):
    for paragraph in re.split(r"\n\s*\n", text):
        if not any(form in paragraph for form in _REACHABLE):
            yield from _BARE_PATH.findall(paragraph)


def test_no_command_opens_a_plugin_file_by_its_bare_path():
    found = {
        (command.name, path)
        for command in (ROOT / "commands").glob("*.md")
        for path in _bare_paths(command.read_text(encoding="utf-8"))
    }
    assert found <= _CITATIONS, (
        f"give the ${{CLAUDE_PLUGIN_ROOT}} path or the fetch: {found - _CITATIONS}"
    )
    assert _CITATIONS <= found, f"no longer cited: {_CITATIONS - found}"


def test_plugin_root_paths_exist():
    for command in (ROOT / "commands").glob("*.md"):
        text = command.read_text(encoding="utf-8")
        for path in re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+\.md)", text):
            assert (ROOT / path).is_file(), f"{command.name}: {path}"


def test_the_sweep_hands_its_subagent_a_resolved_review_command():
    text = (ROOT / "commands" / "atlas-poll-and-review.md").read_text(encoding="utf-8")
    prompt = text[text.index("**Review subagent**") :].split("\n\n", 1)[0]
    assert "the absolute path that opened, or the fetched text" in prompt
