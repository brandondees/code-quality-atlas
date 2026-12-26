# SPDX-License-Identifier: MIT
# tooling/generate_lens_list.py
"""Writes the lens names the lens-coverage hooks check against (#1549).

The hooks run in a consumer's repository, where the installed plugin's own
skill folders are not under the project, so the names ship beside the scripts."""

from __future__ import annotations

from pathlib import Path

from tooling.manifest import Manifest


def generate_lens_list(manifest: Manifest, plugin_root: str | Path) -> Path | None:
    """Write `<plugin_root>/hooks/lens-coverage/lenses.txt`, one name a line.
    None when that tree ships no lens-coverage hooks (a scratch output root)."""
    hook_dir = Path(plugin_root, "hooks", "lens-coverage")
    if not hook_dir.is_dir():
        return None
    out = hook_dir / "lenses.txt"
    names = sorted(skill.name for skill in manifest.skills)
    out.write_text("".join(f"{name}\n" for name in names), encoding="utf-8")
    return out
