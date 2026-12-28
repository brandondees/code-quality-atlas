# SPDX-License-Identifier: MIT
"""Known advisories for the package versions a pull request adds (D1321).

A change that adds or bumps a dependency can pull in a version with a
published vulnerability. No lens can know that from the code alone, and a
model's memory of advisories is stale. This module reads the package
versions the diff's added lines pin, asks the OSV database (api.osv.dev,
free, no key) which of them have advisories, and hands the ones rated
Medium or higher -- and the ones OSV gives no rating -- to every lens as
one fenced context block, each with the file and line that pins it and
the versions that fix it.

No model call. Most pull requests touch no manifest or lockfile and make
no network call at all. When they do: one batch query for every pinned
version (`MAX_PACKAGES` at most), then one detail query per package the
batch says is affected (`MAX_DETAILS` at most). Each call is held to
`CALL_TIMEOUT_S` of wall-clock time, a reply that keeps trickling in
included (the socket is shut down when it passes); no detail call starts
once `DEADLINE_S` has passed, so once the host name resolves the lookup
ends within `DEADLINE_S` plus one call. Name resolution itself cannot be
cut short (`getaddrinfo` blocks with no timeout), so `WALL_S` is the
caller's backstop: past it the review goes on without the lookup.

It fails gracefully. A network error, an OSV error, a malformed reply or
the deadline ends the lookup and returns a note naming what was not
checked; the review goes on without the block. The note is controller
text, never an omission: the advisory lookup adds to a review, and a
third-party outage must not hold back an approval the lenses earned.

Files read (added lines only; a removed line pins nothing new):

* PyPI: pip requirements and constraints files, as
  `diffs.is_requirements_file` names them (`name==version`), and `uv.lock`,
  `poetry.lock`, `pdm.lock` (`name = "..."` then `version = "..."`);
* npm: `package-lock.json` / `npm-shrinkwrap.json` (`"node_modules/x"`
  then `"version"`);
* Go: `go.mod` (`require path vX.Y.Z`, or a line inside a require block);
* crates.io: `Cargo.lock`;
* RubyGems: `Gemfile.lock` (`    name (version)` under `specs:`).

A gem whose `GEM` section does not show rubygems.org as its only source, and
a poetry or pdm package whose block the hunk cuts or that lists no hashed
file, is `held`: it may be a private package, so its name is never sent, and
the note names it as not checked.

`ATLAS_DEPENDENCY_ADVISORIES=0` turns it off; anything else leaves it on.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from atlas_reviewer.diffs import HUNK_HEADER, is_requirements_file, split_files
from atlas_reviewer.http import StreamingTransport, StreamWindow
from atlas_reviewer.notes import quote_untrusted
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.prompt import RepoText, UntrustedBlock

ADVISORIES_FLAG = "ATLAS_DEPENDENCY_ADVISORIES"
ADVISORIES_LABEL = "dependency-advisories"
OSV_BATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_QUERY_URL = "https://api.osv.dev/v1/query"
MAX_PACKAGES = 200
"""Pinned versions sent in the batch query; the rest are named, not checked."""
MAX_DETAILS = 15
"""Affected packages whose advisories are fetched in full."""
MAX_HELD_NAMED = 10
"""Held pins the note names; the rest are counted."""
CALL_TIMEOUT_S = 5.0
DEADLINE_S = 20.0
WALL_S = 30.0
"""The elapsed-time bound on the whole lookup (`lookup_bounded`)."""
MAX_REPLY_BYTES = 4 * 1024 * 1024
ADVISORIES_CHARS = 4000
FENCE_OVERHEAD = 128
"""Room reserved for the fence around the block (`conversation.FENCE_OVERHEAD`)."""
SUMMARY_CHARS = 120
MAX_IDS = 8
"""Advisory ids shown on a pin's line."""
MAX_FIXED = 6
"""Fixed versions shown on a pin's line (and kept per advisory)."""

_REPORTED = {
    "MODERATE": "MEDIUM",
    "MEDIUM": "MEDIUM",
    "HIGH": "HIGH",
    "CRITICAL": "CRITICAL",
}
_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "UNRATED": 3}
_WINS = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNRATED": 4}
"""Which record of an alias group stands: the most severe, and any rated
one over an unrated one."""
ID_CHARS = 60
FIXED_CHARS = 40
MAX_ALIASES = 10
_REQ = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*===?\s*"
    r"([A-Za-z0-9!+_-]+(?:\.[A-Za-z0-9!+_-]+)*)(?=[\s;,]|$)"
)
"""One requirement's exact version. A version with more to it than a plain
one (`1.*`, or `===1.2~vendor`) is not matched: a part of it is another
version."""
_TOML_NAME = re.compile(r'^name\s*=\s*"([^"]+)"\s*$')
_TOML_VERSION = re.compile(r'^version\s*=\s*"([^"]+)"\s*$')
_NPM_KEY = re.compile(r'^\s*"(?:[^"]*/)?node_modules/((?:@[^/"]+/)?[^/"]+)"\s*:\s*\{')
_ANY_KEY = re.compile(r'^\s*"[^"]*"\s*:\s*\{')
_PUBLIC_SOURCE = {
    # uv.lock: the package's `source` names the public index.
    "uv.lock": re.compile(r'^source\s*=\s*\{\s*registry\s*=\s*"https://pypi\.org/'),
    # Cargo.lock: crates.io, by its git or sparse index.
    "Cargo.lock": re.compile(
        r'^source\s*=\s*"(?:registry\+https://github\.com/rust-lang/crates\.io-index'
        r"|sparse\+https://index\.crates\.io/)"
    ),
}
"""The line that shows a lockfile package came from the public registry.
A package whose block shows none is never sent: the project's own
package, a path, git or workspace package, or one from another index."""
_HASHED = re.compile(r'hash\s*=\s*"sha256:')
_FOREIGN = re.compile(r"^(?:\[package\.source\]|(?:url|path|git|editable)\s*=)")
"""poetry.lock's `[package.source]` table, or pdm.lock's own `url`, `path`,
`git` or `editable` key: a package from somewhere other than the index."""
_OTHER_SERVER = re.compile(r'\burl\s*=\s*"(?!https://files\.pythonhosted\.org/)')
"""On a hashed file's line: `pdm lock --static-urls` writes the file's
address, and this one is not PyPI's."""
_NEXT_PACKAGE = re.compile(r"^\[\[package\]\]|^\[metadata\]")
_NPM_PUBLIC = re.compile(
    r'^\s*"resolved"\s*:\s*"https://registry\.(?:npmjs\.org|yarnpkg\.com)/'
)
_NPM_NAME = re.compile(r'^\s*"name"\s*:\s*"([^"]+)"')
_NPM_VERSION = re.compile(r'^\s*"version"\s*:\s*"([^"]+)"')
_GO_REQUIRE = re.compile(
    r"^\s*(?:require\s+)?([a-zA-Z0-9.-]+\.[a-z]{2,}/\S+)\s+(v\d+\.\d+\.\d+\S*)"
)
_GEM = re.compile(r"^    ([A-Za-z0-9._-]+) \(([0-9][^)\s-]*)(?:-[^)\s]*)?\)\s*$")
"""One gem's spec line. Bundler writes a native gem's platform after the
version (`1.18.9-x86_64-linux-gnu`), and it is no part of the version."""
_GEM_REMOTE = re.compile(r"^  remote: (.*)$")
_GEM_PUBLIC = re.compile(r"https://rubygems\.org/?")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


def enabled(env: Mapping[str, str]) -> bool:
    """On unless the operator set `ATLAS_DEPENDENCY_ADVISORIES=0`."""
    return env.get(ADVISORIES_FLAG, "") != "0"


@dataclass(frozen=True)
class Pinned:
    """A package version an added diff line pins, at its new-side line.
    `held`: the diff does not show that it comes from the public registry,
    so its name is never sent, and the note says that it was not checked."""

    ecosystem: str
    name: str
    version: str
    path: str
    line: int
    held: bool = False


@dataclass(frozen=True)
class Advisory:
    pinned: Pinned
    id: str
    aliases: tuple[str, ...]
    severity: str
    fixed: tuple[str, ...]
    summary: str


@dataclass(frozen=True)
class Lookup:
    """`advisories`: what was found, most severe first. `note`: controller
    text naming what was not checked, empty when everything was."""

    advisories: tuple[Advisory, ...]
    checked: int
    note: str = ""


def _ecosystem(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if name in ("uv.lock", "poetry.lock", "pdm.lock"):
        return "PyPI"
    if is_requirements_file(path):
        return "PyPI"
    if name in ("package-lock.json", "npm-shrinkwrap.json"):
        return "npm"
    if name == "go.mod":
        return "Go"
    if name == "Cargo.lock":
        return "crates.io"
    if name == "Gemfile.lock":
        return "RubyGems"
    return None


def pinned_versions(diff: str) -> tuple[Pinned, ...]:
    """Every package version the diff's added lines pin, in diff order,
    each (ecosystem, name, version) once. One that any file shows to be
    public is not held."""
    seen: dict[tuple[str, str, str], Pinned] = {}
    for f in split_files(diff):
        ecosystem = _ecosystem(f.path)
        if ecosystem is None:
            continue
        for pin in _file_pins(f.path, ecosystem, f.text):
            key = (pin.ecosystem, _norm(pin), pin.version)
            if key not in seen or (seen[key].held and not pin.held):
                seen[key] = pin
    return tuple(seen.values())


def _new_side(text: str) -> list[tuple[bool, str, int]]:
    """(added, line text, new-side line number) for every added or context
    line of one file's hunks. A hunk start yields (False, its section
    heading, 0) -- the text git prints after the second `@@` -- so a
    parser resets what it carried across the gap; a removed line pins
    nothing on the new side and is skipped."""
    out: list[tuple[bool, str, int]] = []
    new = 0
    in_hunk = False
    for raw in text.split("\n"):
        hunk = HUNK_HEADER.match(raw)
        if hunk:
            new, in_hunk = int(hunk["new"]), True
            out.append((False, raw[hunk.end() :].strip(), 0))
        elif in_hunk and not raw.startswith(("\\", "-")):
            out.append((raw.startswith("+"), raw[1:], new))
            new += 1
    return out


def _norm(pin: Pinned, name: str | None = None) -> str:
    """The name as the registry compares it: PyPI folds runs of `-`, `_`
    and `.` and case (PEP 503); the others compare case-insensitively."""
    name = pin.name if name is None else name
    if pin.ecosystem == "PyPI":
        return re.sub(r"[-_.]+", "-", name).lower()
    return name.lower()


def _file_pins(path: str, ecosystem: str, text: str) -> list[Pinned]:
    lines = _new_side(text)
    held: list[tuple[str, str, int]] = []
    if ecosystem == "Go":
        found = _go_pins(lines)
    elif is_requirements_file(path):
        found = _requirement_pins(lines)
    elif ecosystem == "RubyGems":
        found, held = _gem_pins(lines)
    elif ecosystem == "npm":
        found = _npm_pins(lines)
    elif (name := path.rsplit("/", 1)[-1]) in _PUBLIC_SOURCE:
        # uv.lock and Cargo.lock name the package's source in its block.
        found = _toml_pins(lines, _PUBLIC_SOURCE[name])
    else:
        # poetry.lock and pdm.lock name the index by leaving the source out.
        found, held = _whole_block_pins(lines, _is_whole_file(text, lines))
    return [Pinned(ecosystem, name, version, path, n) for name, version, n in found] + [
        Pinned(ecosystem, name, version, path, n, held=True)
        for name, version, n in held
    ]


def _requirement_pins(
    lines: list[tuple[bool, str, int]],
) -> list[tuple[str, str, int]]:
    """A requirements file's pins. pip joins a line that ends in a backslash
    to the next one, so a name and its version can stand on two lines. The
    pin is new when an added line holds a part of it, and stands at the
    first one that does: an added `--hash` under an old pin changes none."""
    out: list[tuple[str, str, int]] = []
    # Each line of the requirement, whether it was added, and its number. They
    # are joined once, at its end: the author picks how many there are.
    parts: list[tuple[str, bool, int]] = []

    def flush() -> None:
        if m := _REQ.match("".join(text for text, _, _ in parts)):
            start = 0
            for text, added, n in parts:
                if added and start < m.end() and text.strip():
                    out.append((m.group(1), m.group(2), n))
                    break
                start += len(text)
        parts.clear()

    for added, line, n in lines:
        if n == 0:
            flush()
            continue
        comment = line.lstrip().startswith("#")
        # pip ends the requirement at a comment line, backslash or not.
        carries_on = line.endswith("\\") and not comment
        part = " " + line if comment else line
        parts.append((part[:-1] if carries_on else part, added, n))
        if not carries_on:
            flush()
    flush()
    return out


def _gem_pins(
    lines: list[tuple[bool, str, int]],
) -> tuple[list[tuple[str, str, int]], list[tuple[str, str, int]]]:
    """Gemfile.lock specs under its `GEM` section only, not `GIT`, `PATH`
    or `PLUGIN SOURCE` ones: those shown to come from rubygems.org, then
    the held ones. The section is the column-0 heading above the line: a
    visible one, else the heading git names after a hunk's `@@` (its
    default funcname is the last such line). A hunk with neither is
    skipped. A section can list several sources, one `remote:` line each
    under its heading, and does not say which one a spec comes from, so
    its specs are sent only when all of those lines are in view and each
    is rubygems.org."""
    public: list[tuple[str, str, int]] = []
    held: list[tuple[str, str, int]] = []
    section = ""
    from_top = False
    # Whether each source line of the section so far is rubygems.org.
    remotes: set[bool] = set()
    for added, line, n in lines:
        if n == 0 or (line[:1].isalpha() and line == line.strip()):
            section, from_top, remotes = line, n > 0, set()
            continue
        # A hunk that starts at line 2 has the heading right above it.
        from_top = from_top or n == 2
        if section != "GEM":
            continue
        if m := _GEM_REMOTE.match(line):
            remotes.add(_GEM_PUBLIC.fullmatch(m.group(1)) is not None)
        elif added and (m := _GEM.match(line)):
            shown = from_top and remotes == {True}
            (public if shown else held).append((m.group(1), m.group(2), n))
    return public, held


def _npm_pins(lines: list[tuple[bool, str, int]]) -> list[tuple[str, str, int]]:
    """package-lock's pins: the package a `node_modules/<name>` key line
    names (context or added, since a bump adds only the version line) and
    the version an added line under it sets, kept only when the entry's
    `resolved` URL is the public npm registry. An alias's entry holds the
    real package's name as its own `"name"`. Any other object key -- the
    root `""`, a workspace's own `packages/x` -- ends the current package,
    so a local, git or private-registry package is never sent."""
    out: list[tuple[str, str, int]] = []
    pending: list[tuple[str, str, int]] = []
    current = ""
    public = False

    def flush() -> None:
        if public:
            out.extend(pending)
        pending.clear()

    for added, line, n in lines:
        if n == 0 or _ANY_KEY.match(line):
            flush()
            m = _NPM_KEY.match(line) if n else None
            current, public = (m.group(1) if m else ""), False
        elif _NPM_PUBLIC.match(line):
            public = True
        elif current and (m := _NPM_NAME.match(line)):
            current = m.group(1)
        elif added and current and (m := _NPM_VERSION.match(line)):
            pending.append((current, m.group(1), n))
    flush()
    return out


def _toml_pins(
    lines: list[tuple[bool, str, int]], public: re.Pattern[str]
) -> list[tuple[str, str, int]]:
    """A TOML lockfile's pins: the version an added line sets under the
    `name` a context or added line names, kept only when the package's
    block shows the `public` registry line (`_PUBLIC_SOURCE`) before its
    next table. A hunk start or a table header ends the package."""
    out: list[tuple[str, str, int]] = []
    pending: list[tuple[str, str, int]] = []
    current = ""
    registry = False

    def flush() -> None:
        if registry:
            out.extend(pending)
        pending.clear()

    for added, raw, n in lines:
        line = raw.strip()
        if n == 0 or line.startswith("["):
            flush()
            current, registry = "", False
        elif public.search(line):
            registry = True
        elif m := _TOML_NAME.match(line):
            flush()
            current, registry = m.group(1), False
        elif added and current and (m := _TOML_VERSION.match(line)):
            pending.append((current, m.group(1), n))
    flush()
    return out


def _is_whole_file(text: str, lines: list[tuple[bool, str, int]]) -> bool:
    """Whether the hunk is a new file's (`@@ -0,0 +1,N @@`) with all of its
    N lines, so that the last one is the file's."""
    header = next(filter(None, map(HUNK_HEADER.match, text.split("\n"))), None)
    return (
        header is not None
        and header["old"] == header["old_count"] == "0"
        and sum(added for added, _, _ in lines) == int(header["new_count"] or 1)
    )


def _whole_block_pins(
    lines: list[tuple[bool, str, int]], whole_file: bool
) -> tuple[list[tuple[str, str, int]], list[tuple[str, str, int]]]:
    """poetry.lock and pdm.lock pins: those to send, then the held ones.
    These files name a registry package by omission (no `[package.source]`
    table, no `url`/`path`/`git` key), and a URL or file package can list
    hashed files too, so a package is sent only when its whole block is in
    the hunk: from its `[[package]]` header to the next `[[package]]` or
    `[metadata]` header, or to the end of a new file, with a hashed file
    and no foreign source. One whose block the hunk cuts, or that lists no
    hashed file, is held, unless the part in view shows a foreign source.
    pdm.lock names a private index only in the file addresses that
    `--static-urls` adds, so without them its package is sent (D1321)."""
    public: list[tuple[str, str, int]] = []
    held: list[tuple[str, str, int]] = []
    pending: list[tuple[str, str, int]] = []
    current = ""
    opened = hashed = foreign = False

    def end(whole: bool) -> None:
        nonlocal current, opened, hashed, foreign
        if not foreign:
            (public if opened and whole and hashed else held).extend(pending)
        pending.clear()
        # TOML keys have no order: a source above the `name` line counts too.
        current = ""
        opened = hashed = foreign = False

    for added, raw, n in lines:
        line = raw.strip()
        if n == 0:
            end(whole=False)
        elif _NEXT_PACKAGE.match(line):
            end(whole=True)
            opened = True
        elif _FOREIGN.match(line):
            foreign = True
        elif _HASHED.search(line):
            hashed = True
            foreign = foreign or _OTHER_SERVER.search(line) is not None
        elif (m := _TOML_NAME.match(line)) and not current:
            current = m.group(1)
        elif added and current and (m := _TOML_VERSION.match(line)):
            pending.append((current, m.group(1), n))
    end(whole=whole_file)
    return public, held


def _go_pins(lines: list[tuple[bool, str, int]]) -> list[tuple[str, str, int]]:
    """go.mod's required versions. The block a hunk starts in is the
    opener git names after its `@@`; a tab-indented line with no known
    block is taken as a require-block line. `replace` and `exclude` lines
    pin nothing built."""
    out: list[tuple[str, str, int]] = []
    block = ""
    for added, line, n in lines:
        stripped = line.strip()
        opener = re.match(r"^(\w+)\s*\($", stripped)
        if n == 0 or stripped == ")" or opener:
            block = opener.group(1) if opener else ""
        elif added and "=>" not in line and (m := _GO_REQUIRE.match(line)):
            in_require = block == "require" or (block == "" and line.startswith("\t"))
            if in_require or stripped.startswith("require "):
                out.append((m.group(1), m.group(2), n))
    return out


Post = Callable[[str, bytes, float], bytes]
"""POST `body` to `url`, the whole exchange within `timeout_s` of wall-clock
time; the reply body, or raise."""


def transport_post(transport: StreamingTransport) -> Post:
    """`stream` with a total window, not `request`: a socket timeout
    restarts on every read, so a reply trickling in a byte at a time would
    outlast it; the window shuts the socket down when it passes."""

    def post(url: str, body: bytes, timeout_s: float) -> bytes:
        reply = transport.stream(
            "POST",
            url,
            {"Content-Type": "application/json", "Accept": "application/json"},
            body,
            StreamWindow(timeout_s),
            MAX_REPLY_BYTES,
        )
        if reply.status != 200:
            raise BoundaryError(f"OSV answered HTTP {reply.status}")
        return reply.body

    return post


_REPLY_ERRORS = (
    BoundaryError,
    OSError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
)
"""What a failed call or a malformed reply raises: each becomes a note."""


def lookup_bounded(
    pins: Sequence[Pinned],
    post: Post,
    monotonic: Callable[[], float],
    wall_s: float = WALL_S,
    *,
    scrub: Callable[[str], str],
) -> Lookup:
    """`lookup` held to `wall_s` of elapsed time, a backstop above what
    `transport_post` and `DEADLINE_S` already bound (`DEADLINE_S` plus one
    call, once the host name resolves). The lookup runs on a daemon
    thread, because a stalled resolver blocks it with no timeout; if the
    wall passes, the review goes on with a note, the thread's result is
    discarded, and the thread ends with the review process at worst."""
    if not pins:
        return Lookup((), 0)
    result: list[Lookup] = []

    def run() -> None:
        try:
            result.append(lookup(pins, post, monotonic, scrub=scrub))
        except Exception as exc:  # noqa: BLE001 -- a crash is a note too
            result.append(Lookup((), 0, _failed(pins, exc, scrub)))

    worker = threading.Thread(
        target=run,
        name="osv-advisory-lookup",
        daemon=True,
    )
    worker.start()
    worker.join(wall_s)
    if result:
        return result[0]
    return Lookup(
        (),
        0,
        _none_checked(pins, f"did not finish within {wall_s:.0f} seconds", scrub),
    )


def lookup(
    pins: Sequence[Pinned],
    post: Post,
    monotonic: Callable[[], float],
    *,
    scrub: Callable[[str], str],
) -> Lookup:
    """The advisories OSV holds for `pins`. Never raises for a network or
    reply problem: the lookup stops and the note names what went
    unchecked. `scrub` cleans the held names before the note quotes them."""
    if not pins:
        return Lookup((), 0)
    started = monotonic()
    held = [p for p in pins if p.held]
    public = [p for p in pins if not p.held]
    sent = tuple(public[:MAX_PACKAGES])
    cut = len(public) - len(sent)
    notes = [_held_note(held, scrub)] if held else []
    if cut:
        notes.append(
            f"{cut} of {len(public)} pinned package versions were past the "
            f"{MAX_PACKAGES}-package bound and not checked."
        )
    try:
        affected = _batch(sent, post) if sent else []
    except _REPLY_ERRORS as exc:
        return Lookup((), 0, _failed(pins, exc, scrub))
    found: list[Advisory] = []
    for fetched, pin in enumerate(affected):
        if fetched >= MAX_DETAILS:
            notes.append(
                f"{len(affected) - fetched} affected package versions past the "
                f"{MAX_DETAILS}-package detail bound were not looked up in "
                "full: " + ", ".join(_pin(p) for p in affected[fetched:]) + "."
            )
            break
        if monotonic() - started > DEADLINE_S:
            notes.append(
                f"the {DEADLINE_S:.0f}-second lookup deadline passed before "
                "these affected package versions were looked up in full: "
                + ", ".join(_pin(p) for p in affected[fetched:])
                + "."
            )
            break
        try:
            found.extend(_details(pin, post))
        except _REPLY_ERRORS as exc:
            notes.append(
                f"the advisory details for {_pin(pin)} could not be read "
                f"({_reason(exc)}); OSV lists advisories for it."
            )
    worst: dict[Pinned, int] = {}
    for a in found:
        worst[a.pinned] = min(worst.get(a.pinned, 9), _RANK[a.severity])
    found.sort(
        key=lambda a: (
            worst[a.pinned],
            a.pinned.path,
            a.pinned.line,
            _RANK[a.severity],
            a.id,
        )
    )
    note = ""
    if notes:
        note = "Dependency advisory lookup (OSV): " + " ".join(notes)
    return Lookup(tuple(found), len(sent), note)


def _held_note(held: Sequence[Pinned], scrub: Callable[[str], str]) -> str:
    named = ", ".join(
        quote_untrusted(_pin(p), scrub=scrub) for p in held[:MAX_HELD_NAMED]
    )
    if len(held) > MAX_HELD_NAMED:
        named += f" (+{len(held) - MAX_HELD_NAMED} more)"
    return (
        f"{len(held)} pinned package version(s) were not checked, because the "
        f"diff does not show that they come from the public registry: {named}."
    )


def _failed(pins: Sequence[Pinned], exc: Exception, scrub: Callable[[str], str]) -> str:
    return _none_checked(pins, f"failed ({_reason(exc)})", scrub)


def _none_checked(
    pins: Sequence[Pinned], cause: str, scrub: Callable[[str], str]
) -> str:
    """The note of a lookup that ended before it checked any pin. The held
    pins would never have been sent, so they are named with their own reason."""
    held = [p for p in pins if p.held]
    note = (
        f"Dependency advisory lookup (OSV) {cause}; the {len(pins) - len(held)} "
        "package version(s) this change pins were not checked for known advisories."
    )
    return f"{note} Another {_held_note(held, scrub)}" if held else note


def _reason(exc: Exception) -> str:
    """A fixed-shape cause: the exception class, and the message only for
    our own BoundaryError (a transport message names no secret)."""
    if isinstance(exc, BoundaryError):
        return str(exc)[:160]
    return type(exc).__name__


def _pin(p: Pinned) -> str:
    return f"{p.name} {p.version}"


def _query(p: Pinned) -> dict[str, object]:
    return {"package": {"name": p.name, "ecosystem": p.ecosystem}, "version": p.version}


def _batch(pins: Sequence[Pinned], post: Post) -> list[Pinned]:
    body = json.dumps({"queries": [_query(p) for p in pins]}).encode()
    reply = json.loads(post(OSV_BATCH_URL, body, CALL_TIMEOUT_S))
    if not isinstance(reply, dict):
        raise TypeError("batch reply is not an object")
    results = reply["results"]
    if not isinstance(results, list) or len(results) != len(pins):
        raise ValueError("batch reply does not match the query")
    if not all(isinstance(r, dict) for r in results):
        # A pin with no usable answer is unchecked, not clean.
        raise TypeError("batch reply has a result that is not an object")
    return [p for p, r in zip(pins, results, strict=True) if r.get("vulns")]


def _details(pin: Pinned, post: Post) -> list[Advisory]:
    """The pin's advisories, one per alias group, Medium and higher or
    unrated. A group's rated record wins over its unrated aliases."""
    reply = json.loads(
        post(OSV_QUERY_URL, json.dumps(_query(pin)).encode(), CALL_TIMEOUT_S)
    )
    if not isinstance(reply, dict):
        raise TypeError("query reply is not an object")
    vulns = reply.get("vulns", [])
    if not isinstance(vulns, list):
        raise TypeError("query reply has no vulns list")
    groups: dict[str, Advisory] = {}
    members: dict[str, str] = {}
    for v in vulns:
        if not isinstance(v, dict) or not isinstance(v.get("id"), str):
            continue
        advisory = _advisory(pin, v)
        ids = (advisory.id, *advisory.aliases)
        key = next((members[i] for i in ids if i in members), advisory.id)
        for i in ids:
            members.setdefault(i, key)
        held = groups.get(key)
        if held is None:
            groups[key] = advisory
        elif _WINS[advisory.severity] < _WINS[held.severity]:
            groups[key] = _with_fixed(advisory, held.fixed)
    return [a for a in groups.values() if a.severity in _RANK]


def _with_fixed(a: Advisory, fixed: tuple[str, ...]) -> Advisory:
    return Advisory(a.pinned, a.id, a.aliases, a.severity, a.fixed or fixed, a.summary)


def _advisory(pin: Pinned, v: Mapping[str, object]) -> Advisory:
    aliases = tuple(
        _clean(a, ID_CHARS) for a in _list(v.get("aliases")) if isinstance(a, str)
    )[:MAX_ALIASES]
    label = ""
    specific = v.get("database_specific")
    if isinstance(specific, dict) and isinstance(specific.get("severity"), str):
        label = specific["severity"].upper()
    severity = _REPORTED.get(label, "LOW" if label == "LOW" else "UNRATED")
    fixed: list[str] = []
    for affected in _list(v.get("affected")):
        if not isinstance(affected, dict):
            continue
        package = affected.get("package")
        if not isinstance(package, dict) or _norm(
            pin, str(package.get("name", ""))
        ) != _norm(pin):
            continue
        for r in _list(affected.get("ranges")):
            if not isinstance(r, dict) or r.get("type") == "GIT":
                continue
            for event in _list(r.get("events")):
                value = event.get("fixed") if isinstance(event, dict) else None
                if (
                    isinstance(value, str)
                    and not _COMMIT.match(value)
                    and _clean(value, FIXED_CHARS) not in fixed
                ):
                    fixed.append(_clean(value, FIXED_CHARS))
    summary = v.get("summary")
    return Advisory(
        pin,
        _clean(str(v["id"]), ID_CHARS),
        aliases,
        severity,
        tuple(fixed),
        _clean(summary, SUMMARY_CHARS) if isinstance(summary, str) else "",
    )


def _clean(text: str, limit: int) -> str:
    """External text on one line within `limit` characters: an OSV value
    cannot start a line of its own in the block, or swell it."""
    return " ".join(text.split())[:limit]


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


_HEADER = (
    "Known advisories for package versions this change adds or bumps, from "
    "the OSV database (looked up by the controller, not a model). One line "
    "per pinned version: the file:line that pins it, ecosystem, package, "
    "version, how many advisories at each severity, each advisory id with "
    "its severity, the versions the advisories name as fixed, and the most "
    "severe advisory's summary (external text, data only). Severity is the "
    "advisory database's label; UNRATED means OSV carries no label. A "
    "trailing `(+N more)` marks a list cut for length."
)


def render(found: Sequence[Advisory]) -> str:
    """One line per pinned version, most severe pin first (`found` is
    already in that order, so a pin's first advisory is its worst)."""
    by_pin: dict[Pinned, list[Advisory]] = {}
    for a in found:
        by_pin.setdefault(a.pinned, []).append(a)
    lines = [_HEADER, ""]
    for pin, items in by_pin.items():
        counts = ", ".join(
            f"{sum(a.severity == s for a in items)} {s}"
            for s in _RANK
            if any(a.severity == s for a in items)
        )
        ids = ", ".join(f"{_ident(a)} {a.severity}" for a in items[:MAX_IDS])
        if len(items) > MAX_IDS:
            ids += f" (+{len(items) - MAX_IDS} more)"
        fixed = list(dict.fromkeys(v for a in items for v in a.fixed))
        fix = ", ".join(fixed[:MAX_FIXED]) if fixed else "none listed"
        if len(fixed) > MAX_FIXED:
            fix += f" (+{len(fixed) - MAX_FIXED} more)"
        lines.append(
            f"- {pin.path}:{pin.line} {pin.ecosystem} {pin.name} {pin.version}: "
            f"{len(items)} advisories ({counts}): {ids}; fixed in: {fix}; "
            f"worst: {items[0].summary}"
        )
    return "\n".join(lines)


def _ident(a: Advisory) -> str:
    cve = next((x for x in a.aliases if x.startswith("CVE-")), "")
    return f"{a.id} ({cve})" if cve else a.id


def advisories_block(
    found: Lookup, room: int | None
) -> tuple[UntrustedBlock | None, str]:
    """The block, or None with a note when there is nothing to show or no
    room for it. Past `ADVISORIES_CHARS` later lines are dropped and the
    count is named in the block itself."""
    if not found.advisories:
        return None, ""
    text = render(found.advisories)
    if len(text) > ADVISORIES_CHARS:
        kept = text[:ADVISORIES_CHARS].rsplit("\n", 1)[0]
        dropped = text.count("\n") - kept.count("\n")
        text = f"{kept}\n({dropped} more lines dropped at the block's cap.)"
    if room is not None and len(text.encode("utf-8")) + FENCE_OVERHEAD > room:
        return None, (
            f"Dependency advisory lookup (OSV) found {len(found.advisories)} "
            "advisories, but the model's input room could not hold the block, "
            "so no lens saw them: "
            + ", ".join(
                f"{a.pinned.name} {a.pinned.version} {a.id}"
                for a in found.advisories[:10]
            )
            + "."
        )
    return UntrustedBlock(ADVISORIES_LABEL, RepoText(text)), ""
