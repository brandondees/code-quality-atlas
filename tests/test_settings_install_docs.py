# SPDX-License-Identifier: MIT
# tests/test_settings_install_docs.py
"""The settings.json snippet declares the plugin; it doesn't install it (#1488).

The install page told a team that committing `extraKnownMarketplaces` and
`enabledPlugins` was the whole setup and that every session then got the latest
commit. Claude Code installs nothing from project settings and refreshes nothing
it has cached, so a team got no review suite, or stayed on its first copy. What
Claude Code does was checked by hand; these tests keep the pages from drifting
back to the old promise.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "docs" / "install.md"
PLUGIN = "code-quality-atlas@code-quality-atlas"


def _flat(path: Path) -> str:
    """The page as one line, without quote and comment prefixes or emphasis."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return " ".join(re.sub(r"^[>#\s]+|\*\*", "", ln) for ln in lines)


def test_the_snippet_comes_with_the_commands_that_install_the_plugin():
    text = INSTALL.read_text(encoding="utf-8")
    blocks = re.findall(r"(?ms)^```(\w+)\n(.*?)^```$", text)
    (at,) = [
        i
        for i, (lang, body) in enumerate(blocks)
        if lang == "json" and "enabledPlugins" in body
    ]
    settings = json.loads(blocks[at][1])
    ((marketplace, declared),) = settings["extraKnownMarketplaces"].items()
    assert settings["enabledPlugins"] == {PLUGIN: True}
    lang, commands = blocks[at + 1]
    assert lang == "bash"
    assert commands.splitlines() == [
        f"claude plugin marketplace add {declared['source']['repo']}",
        f"claude plugin install {PLUGIN} --scope project",
    ]
    assert PLUGIN.endswith(f"@{marketplace}")


@pytest.mark.parametrize(
    "page",
    ["docs/install.md", "docs/distribution.md", "tooling/keep-plugin-current.sh"],
)
def test_no_page_promises_that_settings_keep_the_plugin_fresh(page):
    text = _flat(ROOT / page)
    for promise in (
        r"install(s|ed)? fresh",
        r"always fresh",
        r"fresh (each|per) session",
        r"every (new )?session (already has|installs)",
        r"which installs the plugin",
        r"nothing was installed outside the settings file",
        r"including web sessions",
    ):
        assert not re.search(promise, text, re.IGNORECASE), promise
