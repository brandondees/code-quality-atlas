# SPDX-License-Identifier: MIT
"""The merge/verify call's read-only code tools (the Dec 15 follow-up to
`synthesis.py`): `read_file`, `grep` and `list_files` over the head tree
the quote gate already read, run by the controller itself.

The lenses reach the checkout through the bridge in a Sprite; the merge
call needs no runner for this. The head tarball is already in the
controller's memory, so the tools read it in place: nothing is extracted
to disk, no member is followed (a link, device or directory is skipped),
and no model-supplied string is ever a filesystem path or a regex -- a
path is a lookup key into the archive's own member names and `grep` is a
fixed-string search, so a pull request cannot steer a tool into the
controller's own files or into a catastrophic pattern.

Every result is bounded, and an out-of-bounds or unknown request returns
a plain-text gap the model reads and carries on from; a tool never
raises into the review.
"""

from __future__ import annotations

import io
import tarfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from atlas_reviewer.lens_model import ToolRequest, ToolSchema
from atlas_reviewer.runner import refused_archive
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits

MAX_FILE_BYTES = 2 * 1024 * 1024
"""A file past this is listed but never read: the merge call judges source,
not blobs."""

MAX_TOTAL_BYTES = 96 * 1024 * 1024
"""The most archive content held at once; files past it are not indexed
and the tool says so."""

READ_LINES = 200
"""Lines one `read_file` call returns at most."""

GREP_MATCHES = 40
"""Matches one `grep` call returns at most."""

LIST_PATHS = 120
"""Paths one `list_files` call returns at most."""

LINE_CHARS = 200
"""One returned line's cap."""

PATTERN_CHARS = 200
"""A `grep` pattern's cap."""

RESULT_CHARS = 8_000
"""One tool result's cap, so a wide file cannot crowd the next turn."""

TOOL_NAMES = ("read_file", "grep", "list_files")


def schemas() -> tuple[ToolSchema, ...]:
    """The three tools as the model sees them."""
    return (
        ToolSchema(
            "read_file",
            "numbered lines of one file at the pull request's head, at most "
            f"{READ_LINES} a call",
            {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "repository-relative path"},
                    "start": {"type": "integer", "minimum": 1, "description": "first line, default 1"},
                    "end": {"type": "integer", "minimum": 1, "description": "last line, at or after start"},
                },
                "required": ["path"],
            },
        ),
        ToolSchema(
            "grep",
            "search the head tree for a fixed string (not a regex); returns "
            f"at most {GREP_MATCHES} path:line matches",
            {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "the text to find, matched literally"},
                    "prefix": {"type": "string", "description": "a directory, or one file's exact path; empty for the whole tree"},
                    "ignore_case": {"type": "boolean"},
                },
                "required": ["pattern"],
            },
        ),
        ToolSchema(
            "list_files",
            f"files at the head under a directory, at most {LIST_PATHS}",
            {
                "type": "object",
                "properties": {
                    "prefix": {"type": "string", "description": "a directory; empty for the root"},
                },
            },
        ),
    )  # fmt: skip


@dataclass
class HeadTree:
    """The head tarball's text files, read once on first use. `note` names
    anything the index could not hold (an oversized file, the total cap, an
    unreadable archive), and every tool result repeats it so the model
    never mistakes a missing file for an absent one."""

    data: bytes
    limits: UnpackLimits = DEFAULT_UNPACK
    _files: dict[str, bytes] = field(default_factory=dict, init=False)
    _skipped: list[str] = field(default_factory=list, init=False)
    _note: str = field(default="", init=False)
    _loaded: bool = field(default=False, init=False)

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        refused = refused_archive(self.data, self.limits)
        if refused is not None:
            self._note = f"the head tree is unavailable: {refused}"
            return
        total = 0
        try:
            with tarfile.open(fileobj=io.BytesIO(self.data), mode="r:gz") as archive:
                for member in archive:
                    path = member.name.partition("/")[2]
                    if not path or not member.isfile():
                        continue
                    if member.size > MAX_FILE_BYTES:
                        self._skipped.append(path)
                        continue
                    if total + member.size > MAX_TOTAL_BYTES:
                        self._skipped.append(path)
                        continue
                    raw = archive.extractfile(member)
                    if raw is None:
                        continue
                    self._files[path] = raw.read()
                    total += member.size
        except (tarfile.TarError, OSError, EOFError) as exc:
            self._note = f"the head tree is unreadable past this point: {exc}"
        if self._skipped:
            self._note = (
                self._note + "; " if self._note else ""
            ) + f"{len(self._skipped)} file(s) too large to read are not searchable"

    @property
    def available(self) -> bool:
        self._load()
        return bool(self._files)

    def execute(self, call: ToolRequest) -> str:
        """One tool call's plain-text result. Never raises."""
        try:
            self._load()
            if not self._files:
                return self._note or "the head tree holds no readable files"
            args = call.args if isinstance(call.args, Mapping) else {}
            if call.tool == "read_file":
                text = self._read(args)
            elif call.tool == "grep":
                text = self._grep(args)
            elif call.tool == "list_files":
                text = self._list(args)
            else:
                return f"unknown tool {str(call.tool)[:40]!r}; the tools are {', '.join(TOOL_NAMES)}"
        except Exception as exc:  # noqa: BLE001 -- a tool never fails the review
            return f"the tool failed: {type(exc).__name__}"
        if self._note:
            text += f"\n[note: {self._note}]"
        return _cut(text, RESULT_CHARS)

    def _read(self, args: Mapping[str, Any]) -> str:
        path = args.get("path")
        if not isinstance(path, str) or not path:
            return "read_file needs a path"
        path = _repo_path(path)
        if ".." in path.split("/"):
            return f"{path} is not a file at the head{_DOTDOT}"
        data = self._files.get(path)
        if data is None:
            if path in self._skipped:
                return f"{path} is too large to read"
            return f"{path or '/'} is not a file at the head"
        lines = _lines(data)
        start = _int(args.get("start"), 1)
        end = _int(args.get("end"), start + READ_LINES - 1)
        end = min(end, start + READ_LINES - 1, len(lines))
        if start > len(lines):
            return f"{path} has {len(lines)} lines"
        if end < start:
            return f"the range is empty: end {end} is before start {start}"
        rows = [
            f"{n:>5}| {_cut(lines[n - 1], LINE_CHARS)}" for n in range(start, end + 1)
        ]
        return f"{path} lines {start}-{end} of {len(lines)}:\n" + "\n".join(rows)

    def _grep(self, args: Mapping[str, Any]) -> str:
        pattern = args.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            return "grep needs a pattern"
        if len(pattern) > PATTERN_CHARS:
            return f"the pattern is over {PATTERN_CHARS} characters"
        prefix, refused = self._prefix(args)
        if refused:
            return refused
        fold = args.get("ignore_case") is True
        needle = pattern.lower() if fold else pattern
        found: list[str] = []
        more = False
        for path in sorted(self._files):
            if not _under(path, prefix):
                continue
            data = self._files[path]
            if b"\0" in data[:4096]:
                continue
            for number, line in enumerate(_lines(data), 1):
                if needle in (line.lower() if fold else line):
                    if len(found) >= GREP_MATCHES:
                        more = True
                        break
                    found.append(f"{path}:{number}: {_cut(line.strip(), LINE_CHARS)}")
            if more:
                break
        if not found:
            return f"no match for {pattern!r}"
        tail = (
            f"\n[more matches past the first {GREP_MATCHES}; narrow the prefix]"
            if more
            else ""
        )
        return "\n".join(found) + tail

    def _prefix(self, args: Mapping[str, Any]) -> tuple[str, str]:
        """The call's `prefix` as the tree names it, "" for the whole tree,
        and the answer to give instead of searching: a prefix that names
        nothing must not read as a search that found nothing (issue #1536)."""
        raw = args.get("prefix")
        prefix = _repo_path(raw) if isinstance(raw, str) else ""
        if any(_under(path, prefix) for path in (*self._files, *self._skipped)):
            return prefix, ""
        why = _DOTDOT if ".." in prefix.split("/") else ""
        return prefix, f"no file or directory {prefix!r} at the head{why}"

    def _list(self, args: Mapping[str, Any]) -> str:
        prefix, refused = self._prefix(args)
        if refused:
            return refused
        paths = [p for p in sorted(self._files) if p != prefix and _under(p, prefix)]
        if not paths:
            return f"no files under {prefix or '/'}"
        shown = paths[:LIST_PATHS]
        tail = f"\n[{len(paths) - LIST_PATHS} more]" if len(paths) > LIST_PATHS else ""
        return "\n".join(shown) + tail


_DOTDOT = ": the path has a '..' segment, so name it from the repository root"


def _repo_path(raw: str) -> str:
    """`raw` as the tree names the path. A model may write the root as `.`
    or `/`, and a path as `./src` or `/src`."""
    return "/".join(part for part in raw.split("/") if part not in ("", "."))


def _under(path: str, prefix: str) -> bool:
    return not prefix or path == prefix or path.startswith(prefix + "/")


def _lines(data: bytes) -> list[str]:
    text = data.decode("utf-8", errors="replace")
    lines = text.split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def _int(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return default
    return value


def _cut(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[: cap - 3] + "..."
