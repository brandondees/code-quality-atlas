# SPDX-License-Identifier: MIT
"""Option B source staging for the bridge (D31, D34 (2), D39).

The base (merge-base) and head tarballs, plus an optional default-branch
tarball, are uploaded into a fresh runner and committed into a bare
repository there with a fixed identity and date. HEAD's parent is BASE;
DEFAULT is a separate root commit. Staging reports the synthetic commit
ids, which differ from the GitHub SHAs (kept in `SourceTrees` as
provenance); tools refer only to those ids.

Git is found at a fixed absolute path, never through PATH, before any PR
content is in the runner, and every git call gets the same hardening:
no system or user config, no hooks, fsmonitor, pager, transport or
colour, literal pathspecs, and repository attributes that override any
in-tree `.gitattributes`. Nothing from the PR is checked out, built or
executed.
"""

from __future__ import annotations

import base64
import hashlib
import posixpath
import re
import shlex
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from atlas_reviewer.bridge_args import Rev
from atlas_reviewer.guest_unpack import (
    KILL_AFTER_S,
    tar_timeout_s,
    unpack_refusal,
    unpack_script,
)
from atlas_reviewer.interpreter import (
    CANDIDATE_BOUND_S,
    MISE_PYTHON_GLOB,
    PYENV_VERSIONS,
    SYSTEM_PYTHON,
    TrustedPython,
    bounded,
    trusted_path,
)
from atlas_reviewer.ports import (
    BoundaryError,
    GitHubReader,
    Json,
    ResponseTooLargeError,
    SourceRefusedError,
    SourceTooLargeError,
)
from atlas_reviewer.quotes import SourceReader, SourceText
from atlas_reviewer.runner import (
    GUEST_TAIL_CHARS,
    UNPACK_BUDGET_S,
    VERSION_CHARS,
    Session,
    guest_text,
    refused_archive,
)
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits

# Under /tmp, which every exec user can create in: the sprite exec user is
# not root on the Sprites 2 beta, and `/` is root-owned with no `/work`.
# The resolve script checks the root is this exec's own, not a symlink.
BRIDGE_ROOT = "/tmp/atlas-bridge"
GIT_PATHS = ("/usr/bin/git", "/bin/git")
GIT_TAG = "atlas-git"
ROOT_TAG = "atlas-root-unwritable"
# Room for mkdir's complaint plus three directory listings.
ROOT_DETAIL_CHARS = 700
STAGED_TAG = "atlas-staged"
MUTANT_REF = "refs/tags/atlas-mutant"
MUTANT_TAG = "atlas-mutant"
SCRATCH_DIR = "scratch"
SCRATCH_WORK = "work"
COLLECT_TAG = "atlas-collect"
_SHA = re.compile(r"[0-9a-f]{40}")
# The pythons the pytest probe asks about, in pick order: the pyenv
# versions, then the mise installs (the guest shell expands the globs),
# then the system one. The same trusted shapes `interpreter` accepts; a
# caller may name further literal candidates (the tests point it at this
# machine's venv).
PYTEST_CANDIDATES = (f"{PYENV_VERSIONS}/*/bin/python3", MISE_PYTHON_GLOB, SYSTEM_PYTHON)
PYTEST_TAG = "atlas-pytest"
SHIM_TAG = "atlas-shim"
_PYTEST_RE = re.compile(
    re.escape(PYTEST_TAG)
    + r":(/[A-Za-z0-9._/+-]{1,200}):"
    + r"(\d+)\.(\d+)\.(\d+)\s*$",
    re.MULTILINE,
)
_SHIM_RE = re.compile(
    re.escape(SHIM_TAG) + r":(/[A-Za-z0-9._/+-]{1,200}):" + r"(\d+)\.(\d+)\.(\d+)\s*$",
    re.MULTILINE,
)

# Fixed git options: no hooks, no fsmonitor, no pager, no transport, no
# colour, unusual paths C-quoted, no line-ending or filter conversion.
GIT_OPTIONS = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=",
    "-c", "core.pager=cat",
    "-c", "protocol.allow=never",
    "-c", "color.ui=never",
    "-c", "core.quotePath=true",
    "-c", "core.autocrlf=false",
    "-c", "core.safecrlf=false",
)  # fmt: skip
# No system or user config, no replace refs, literal pathspecs (no `:(...)`
# magic or globs), no system attributes, never a prompt, no optional locks.
GIT_ENV = (
    "GIT_CONFIG_NOSYSTEM=1",
    "GIT_CONFIG_GLOBAL=/dev/null",
    "GIT_NO_REPLACE_OBJECTS=1",
    "GIT_LITERAL_PATHSPECS=1",
    "GIT_ATTR_NOSYSTEM=1",
    "GIT_TERMINAL_PROMPT=0",
    "GIT_OPTIONAL_LOCKS=0",
    "GIT_PAGER=cat",
)
# `$GIT_DIR/info/attributes` outranks every in-tree `.gitattributes`: no
# conversion, filter or keyword expansion on add, and no diff driver.
ATTRIBUTES = "* -text !eol -filter -ident !diff !working-tree-encoding"
_IDENTITY = (
    "GIT_AUTHOR_NAME=atlas-bridge",
    "GIT_AUTHOR_EMAIL=atlas-bridge@invalid",
    "GIT_AUTHOR_DATE='@0 +0000'",
    "GIT_COMMITTER_NAME=atlas-bridge",
    "GIT_COMMITTER_EMAIL=atlas-bridge@invalid",
    "GIT_COMMITTER_DATE='@0 +0000'",
)


# One tree's regular files and, apart from them, its symlinks' targets.
TreeEntries = tuple[Mapping[str, bytes], Mapping[str, bytes]]


@dataclass
class _Unpacked:
    """The trees of one review unpacked so far, and the lock that lets the
    first lens to need one unpack it while the others wait for it."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    entries: dict[Rev, TreeEntries] = field(default_factory=dict)
    readers: dict[UnpackLimits, SourceReader] = field(default_factory=dict)


@dataclass(frozen=True)
class SourceTrees:
    """GitHub tarballs (one top-level directory each) and the GitHub SHAs
    they were fetched at, kept as provenance."""

    base: bytes
    head: bytes
    base_sha: str
    head_sha: str
    default: bytes | None = None
    default_sha: str | None = None
    _unpacked: _Unpacked = field(
        default_factory=_Unpacked, init=False, repr=False, compare=False
    )

    def unpacked(
        self,
        rev: Rev,
        unpack: Callable[[bytes], tuple[dict[str, bytes], dict[str, bytes]]],
    ) -> TreeEntries:
        """The staged tree at `rev`, unpacked once for the whole review and
        read-only: every lens has its own bridge, and a copy for each took
        about 50 MB a lens on this repository (issue #1371)."""
        with self._unpacked.lock:
            found = self._unpacked.entries.get(rev)
            if found is None:
                files, links = unpack(dict(self.staged())[rev])
                found = MappingProxyType(files), MappingProxyType(links)
                self._unpacked.entries[rev] = found
            return found

    def sources(
        self, diff: str, paths: Iterable[str], limits: UnpackLimits
    ) -> SourceText:
        """`read_sources` over the head tree, read once for the whole review."""
        with self._unpacked.lock:
            reader = self._unpacked.readers.get(limits)
            if reader is None:
                reader = SourceReader(self.head, limits)
                self._unpacked.readers[limits] = reader
        return reader.read(diff, paths)

    def staged(self) -> tuple[tuple[Rev, bytes], ...]:
        trees = (
            (Rev.BASE, self.base),
            (Rev.HEAD, self.head),
            (Rev.DEFAULT, self.default),
        )
        return tuple((rev, data) for rev, data in trees if data is not None)


@dataclass(frozen=True)
class Staged:
    root: str
    git: str
    commits: Mapping[Rev, str]
    git_version: str = ""
    # The interpreter the execution tools (D80) run tests and mutants
    # with: the newest pyenv python (or the system one) whose `-I -m
    # pytest` the staging probe confirmed importable, resolved before any
    # PR content is unpacked. None when no candidate has pytest, which
    # makes `run_tests` and `mutate` unavailable, not broken.
    pytest: TrustedPython | None = None
    # The interpreter the no-root guard runs through (D80's 2026-11-26
    # update): the pytest-capable one when there is one, else the first
    # candidate that runs at all -- the guard only needs to execute, the
    # approved proposed commands only need the guard, and decoupling the
    # two keeps an approved command available on a runner whose
    # interpreter has no pytest. None when no candidate even runs, which
    # refuses the execution tools (there is nothing to execute tests
    # with, guard or not).
    shim_python: TrustedPython | None = None
    # The real history the staged repository carries (D80's git-history
    # update): the shas the history tools name and guard with -- the pull
    # request's head and its base tip -- set only when the run's staging
    # carried a history bundle; empty means the history tools report the
    # named no-history gap.
    history_head: str = ""
    history_base: str = ""
    # Why the history is absent, when it is: the over-cap bundle, a fetch
    # that failed, or a bundle whose head is not the pull request's. The
    # history tools' named gap carries it; an empty string means the
    # history is present (or the run staged no bundle and asked for none).
    history_note: str = ""
    # The GitHub head SHA the head tree was fetched at (provenance, D80):
    # a test or mutant result is tagged with it, so a lens can cite the
    # evidence at the head it belongs to (D73).
    head_sha: str = ""
    # The collection probe's verdict (the 2026-11-26 environment-parity
    # slice, D80's update): whether `pytest --co -q` collects the staged
    # copy's tests, run as the same non-root user the execution tools
    # run as. False when collection failed, with `collection_note`
    # carrying the output tail that says why -- the named gap the calls
    # whose own run collects the whole tree (`mutate`, and the built-in
    # `run_tests` entry with no selector) report instead of silent
    # INCONCLUSIVE mutants and red baselines; a `run_probe` or a
    # selector-scoped `run_tests` runs over only what it names and is
    # not gated on this. True-with-no-note also when no pytest was
    # staged at all (the tools are refused on the missing interpreter
    # before the verdict could matter).
    collection_ok: bool = True
    collection_note: str = ""
    # Whether the collection probe ran (it runs whenever a pytest-capable
    # interpreter was staged): the probe executes the staged copy's own
    # conftest.py -- PR code, in the runner, with the staged repository
    # reachable -- so the bridge built on this staging starts suspect and
    # its first runner-side read or execution copy re-stages from the
    # controller-held tarballs, whatever the probe's verdict was.
    collection_ran: bool = False
    # Why the test interpreter is withheld when the repo's declared setup
    # failed (D1203): the failure's note. Set with `pytest` cleared, so
    # the built-in `run_tests`, `mutate` and the sweep refuse by this
    # reason instead of running over whatever the failed command left half
    # installed. Empty on every other runner. The `bash` tool is not gated
    # on it: git, grep and a tool the image itself ships still work.
    environment_gap: str = ""
    # The repo's declared setup outputs (D1266), set only when its setup
    # built: each checkout-relative one is linked into every copy
    # `run_tests` and the grounding pass build, from `OUTPUTS_ROOT`.
    setup_outputs: tuple[str, ...] = ()

    @property
    def revs(self) -> frozenset[Rev]:
        return frozenset(self.commits)

    @property
    def scratch(self) -> str:
        """The scratch directory one execution tool call stages its
        disposable copy of HEAD in, removed again by the call's own
        script. The copy is built from the bare repository's objects
        (`stage_copy_steps`), so what the tests write into it -- and what
        a hostile test replaces elsewhere -- never reaches the next
        call's copy, the mutant commit, or anything else a later call
        trusts."""
        return f"{self.root}/{SCRATCH_DIR}/{SCRATCH_WORK}"


def fetch_sources(
    github: GitHubReader,
    repo: str,
    base_ref: str,
    head_sha: str,
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> SourceTrees:
    """The merge base of `base_ref` and the head, and both tarballs.
    Raises `BoundaryError` for a malformed compare reply or an oversized
    tarball; no default-branch tree is fetched here."""
    base_sha = parse_merge_base(github.get_compare(repo, base_ref, head_sha))
    try:
        base, head = (
            github.get_tarball(repo, sha, unpack.max_archive_bytes)
            for sha in (base_sha, head_sha)
        )
    except ResponseTooLargeError as exc:
        # The live download stops at the cap `check_sizes` holds.
        raise SourceTooLargeError(f"source tree refused: {exc}") from exc
    trees = SourceTrees(base, head, base_sha, head_sha)
    check_sizes(trees, unpack)
    return trees


def parse_merge_base(data: Json) -> str:
    commit = data.get("merge_base_commit")
    sha = commit.get("sha") if isinstance(commit, Mapping) else None
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise BoundaryError("GitHub compare reply has no 40-hex merge_base_commit.sha")
    return sha


def check_sizes(trees: SourceTrees, unpack: UnpackLimits = DEFAULT_UNPACK) -> None:
    """Every tree within the archive cap and the unpack caps
    (`source_archive`), or `BoundaryError` naming each that is not. The
    compressed cap is the limits object's own (`max_archive_bytes`), the
    same one the controller and the runner hold, so one configured cap
    governs every check of the run."""
    refused = [
        f"{rev} {reason}"
        for rev, data in trees.staged()
        if (reason := _refusal(data, unpack)) is not None
    ]
    if refused:
        over_cap = any(
            len(data) > unpack.max_archive_bytes for _rev, data in trees.staged()
        )
        error = SourceTooLargeError if over_cap else SourceRefusedError
        raise error(f"source tree refused: {'; '.join(refused)}")


def _refusal(data: bytes, unpack: UnpackLimits) -> str | None:
    if len(data) > unpack.max_archive_bytes:
        return (
            f"is {len(data)} bytes, over the {unpack.max_archive_bytes}-byte upload cap"
        )
    reason = refused_archive(data, unpack)
    return None if reason is None else f"is refused: {reason}"


def quote(value: str) -> str:
    return shlex.quote(value)


def ancestor_search_steps(root: str) -> str:
    """One shell fragment: search permission for others on the bridge root
    itself and on every directory above it, up to but not including `/`
    (issue #875). Resolving an absolute path needs search (`x`) on every
    ancestor directory whatever the process's working directory is, and
    the no-root guard's user is not the user that built the session tree:
    a root caller's bridge root can sit under a directory only that root
    caller can search -- in the tests, pytest's own 0700 `tmp_path` --
    and once the guard has dropped to `nobody`, pytest's own config
    discovery, which walks up from the working directory with absolute
    candidate paths, fails there with a `PermissionError` that names the
    leaf. The chmod is additive (`o+x`) and runs before any PR content is
    in the runner; a directory this exec's user cannot widen keeps the
    modes it had, and a refused chmod is not staged as a failure -- the
    exec's exit is the probe's, not the chmods'. The widening is never
    reverted: what it widens stays wider for the runner's lifetime, and
    in a local root run it can climb past the test's own tree, widening
    directories outside it (additive search bits only, never a write
    permission). The climb's guard is the shape of the path it walks,
    not just `/`: `dirname` of a relative path converges on `.`, so the
    loop stops there too instead of spinning forever."""
    quoted = quote(root)
    return (
        f"chmod o+x {quoted} 2>/dev/null; "
        f'd="$(dirname {quoted})"; until [ "$d" = / ] || [ "$d" = . ]; do '
        'chmod o+x "$d" 2>/dev/null; d="$(dirname "$d")"; done'
    )


def withhold_for_setup(staged: Staged, failure: str) -> Staged:
    """`staged` with the test interpreter withheld because the repo's
    declared setup failed (D1203): `pytest` cleared and the reason named
    as the `environment_gap` the execution tools refuse by. Applied on
    the runner whose setup failed -- a per-lens runner, or the prepared
    base, whose staging every fork adopts."""
    return replace(
        staged,
        pytest=None,
        environment_gap=(
            "the repo's declared setup did not complete, so the "
            "test environment was not built and the test tools are "
            f"unavailable on this review: {failure}"
        ),
    )


def git_resolve_script(
    root: str, pytest_candidates: Sequence[str] = PYTEST_CANDIDATES
) -> str:
    """Finds git at one of `GIT_PATHS` without consulting PATH, before any
    PR content is in the runner, creates the bridge root (widening search
    for others on it and its ancestors, `ancestor_search_steps` -- the
    guard's user must be able to resolve absolute paths from inside the
    copies), and probes each candidate interpreter twice, each bounded on
    its own so one hung
    interpreter cannot stop the rest being found: once for a pytest it can
    run isolated (D80), and once for running at all -- the no-root guard
    (`as_nobody`) runs through an interpreter, and the execution tools'
    guard needs one even where pytest is absent. The script exits
    nonzero when git is missing, and also -- printing `ROOT_TAG` with the
    exec's uid and the root's listing, which `choose_git` reports first --
    when the root cannot be created or is not writable by the exec's own
    user."""
    candidates = " ".join(GIT_PATHS)
    words = " ".join(pytest_candidates)
    query = "import sys, pytest; print('%d.%d.%d' % sys.version_info[:3])"
    plain = "import sys; print('%d.%d.%d' % sys.version_info[:3])"
    probe = bounded(f'"$p" -I -c "{query}"', CANDIDATE_BOUND_S)
    shim_probe = bounded(f'"$p" -I -c "{plain}"', CANDIDATE_BOUND_S)
    pytest_loop = (
        f"for p in {words}; do "
        f'if [ -x "$p" ]; then '
        f'v=$({probe} 2>/dev/null) && echo "{PYTEST_TAG}:$p:$v"; '
        f'v=$({shim_probe} 2>/dev/null) && echo "{SHIM_TAG}:$p:$v"; '
        "fi; done"
    )
    return (
        # The root must be creatable and writable by this exec's own user
        # (`[ -w ]` tests that uid, and the staging exec is the same user
        # on a sprite): a `mkdir` that failed here used to leave the
        # exec's exit untouched (the script ends on the git probe), the
        # upload endpoint then created the directory under another
        # owner, and staging died later on `git init` with a bare
        # "Permission denied" (live review, 2026-12-10).
        # The failure line carries what names the cause on one line:
        # `mkdir`'s own complaint and the listings of the root, `/` and
        # the root's parent (their owners and modes), newlines folded to
        # spaces.
        # Under a world-writable parent the root must also be this
        # exec's own, and no symlink: `mkdir -p` and `[ -w ]` pass for a
        # directory another uid made first, which a name under `/tmp`
        # lets anyone do (review of D1195).
        f"r=ok; if e=$(mkdir -p {quote(root)}/trees 2>&1) "
        f"&& [ ! -L {quote(root)} ] && [ ! -L {quote(root)}/trees ] "
        f"&& [ -O {quote(root)} ] && [ -O {quote(root)}/trees ] "
        f"&& [ -w {quote(root)} ] && [ -w {quote(root)}/trees ]; then "
        f"{ancestor_search_steps(root)}; else r=bad; "
        f"echo \"{ROOT_TAG}:$(id -u):mkdir=[$(printf '%s' \"$e\" | tr '\\n' ' ')] "
        f"$(ls -ld {quote(root)} / {quote(posixpath.dirname(root))} 2>&1 | tr '\\n' ' ')\"; fi; "
        f"g=''; for p in {candidates}; do "
        'if [ -z "$g" ] && [ -f "$p" ] && [ -x "$p" ]; then g=$p; fi; done; '
        f'if [ -n "$g" ]; then echo "{GIT_TAG}:$g"; "$g" --version; '
        f"else echo {GIT_TAG}:none; fi; "
        f'{pytest_loop}; test -n "$g" && [ "$r" = ok ]'
    )


def choose_pytest(
    text: str,
    candidates: Sequence[str] = PYTEST_CANDIDATES,
    preferred: str | None = None,
) -> TrustedPython | None:
    """The interpreter the guest reported with an importable pytest. The
    default order is the newest pyenv interpreter, else the system one.
    A `preferred` candidate -- the baked toolchain's own interpreter,
    whose site-packages are what the archive carries -- is selected
    whenever the guest reported it with pytest, ahead of version
    ordering: on an image that also carries a newer pytest-capable
    interpreter, version ordering would otherwise stage the image's
    interpreter and leave the toolchain's packages missing. Only paths
    of the trusted shapes, or exactly a literal candidate the controller
    itself named, are accepted from the guest's answer; unreported
    candidates count as unavailable."""
    found = [
        (path, (int(a), int(b), int(c)))
        for path, a, b, c in _PYTEST_RE.findall(text)
        if trusted_path(path) or path in candidates
    ]
    if preferred is not None:
        baked = [c for c in found if c[0] == preferred]
        if baked:
            return TrustedPython(baked[0][0], ".".join(map(str, baked[0][1])))
    pyenv = sorted((c for c in found if c[0] != SYSTEM_PYTHON), key=_newest)
    system = [c for c in found if c[0] == SYSTEM_PYTHON]
    chosen = [*pyenv, *system][:1]
    return next((TrustedPython(p, ".".join(map(str, v))) for p, v in chosen), None)


def choose_shim(
    text: str,
    candidates: Sequence[str] = PYTEST_CANDIDATES,
    pytest: TrustedPython | None = None,
) -> TrustedPython | None:
    """The interpreter the no-root guard runs through: the pytest-capable
    one when the probe found it (the guard then shares the tests' own
    environment), else the first candidate that ran at all, in probe
    order. The same trusted shapes apply; unreported candidates count as
    absent."""
    if pytest is not None:
        return pytest
    found = [
        (path, (int(a), int(b), int(c)))
        for path, a, b, c in _SHIM_RE.findall(text)
        if trusted_path(path) or path in candidates
    ]
    chosen = sorted(found, key=_newest)[:1] if found else []
    return next((TrustedPython(p, ".".join(map(str, v))) for p, v in chosen), None)


def _newest(candidate: tuple[str, tuple[int, int, int]]) -> tuple[int, ...]:
    return tuple(-n for n in candidate[1])


# The execution tools' test processes never run as root (Brandon's Nov 25
# decision, D80's 2026-11-26 update): the Sprite's exec user is root, and
# a root test process defeats the access controls some of the repo's own
# tests exercise -- the round log's locked-file test fails its baseline
# because a `chmod(0)` read does not stop root. The guard is a
# controller-built shim run by the trusted interpreter the staging probe
# resolved: a root caller drops to the standard `nobody` uid and gid
# (65534, supplementary groups cleared, `setgroups` first while still
# root) before `execvp`ing the rest of the argv (PATH searched, the way
# the shell's exec resolved a bare program name); a caller that is already
# not root execs directly, because the decision's condition -- the tests
# do not run as root -- already holds there. Every element after the shim
# stays a separate shell argument exactly as it was: the model's selector
# keeps its shlex-quoting, and no untrusted text is ever embedded in
# Python source. A drop that cannot happen despite a root caller exits
# 126 with the reason on stderr: a named failure, never a root run.
# The drop also changes what absolute paths the test processes can resolve
# (issue #875): a path is resolved through every ancestor's search
# permission, and the guard's user is not the user that built the session
# tree, so `ancestor_search_steps` widens the bridge root's ancestors for
# others in the same exec that creates the root -- pytest's own config
# discovery walks up from the working directory with absolute candidate
# paths, and an unsearchable ancestor surfaces there as a
# `PermissionError` naming the leaf, a broken-environment verdict that is
# really a permission gap.
NOBODY_UID = 65534
DROP_SHIM = (
    "import os, sys\n"
    "if os.geteuid() == 0:\n"
    "    try:\n"
    f"        os.setgroups([])\n        os.setgid({NOBODY_UID})\n"
    f"        os.setuid({NOBODY_UID})\n"
    "    except OSError as exc:\n"
    "        sys.stderr.write(f'atlas-privilege-drop failed: {exc}\\n')\n"
    "        sys.exit(126)\n"
    "os.execvp(sys.argv[1], sys.argv[1:])\n"
)


def as_nobody(python: TrustedPython, argv: str) -> str:
    """`argv` prefixed with the no-root guard shim run by the trusted
    `python`: the process `argv` names never executes as root."""
    return f"{python.quoted} -I -c {shlex.quote(DROP_SHIM)} {argv}"


def guarded_env_exports(scratch: str) -> str:
    """The environment the guarded execs run under, set inside their own
    subshell: the no-root guard's user is not the user that built the
    copy, its `.git` file or the staged repository, and git (>= 2.35.2)
    refuses that ownership mismatch outright (`detected dubious
    ownership`) -- so any PR code running in the copy that invokes git
    (the model's bash command, a repo's own test suite) would otherwise
    fail there. The copy is declared a safe directory via the
    environment: protected config, honored in the subshell where it is
    set, and unreachable from repo-local config. Scoped to the copy's
    own path, never `*`. `scratch` is the raw path; the quoting is this
    helper's own contract, so no caller can hand it a pre-quoted word
    and double-quote the value."""
    return (
        "export GIT_CONFIG_COUNT=1 "
        "GIT_CONFIG_KEY_0=safe.directory "
        f"GIT_CONFIG_VALUE_0={shlex.quote(scratch)}; "
    )


# The collection probe's own bound (D80's 2026-11-26 update): collecting
# the staged copy's tests imports every test module once; a repo of this
# size collects in tens of seconds, and the bound exists so a module that
# hangs at import cannot eat the staging budget. The exec's window is the
# bound plus the kill slack and the copy's staging.
# The history bundle's upload (D80's git-history update): the controller
# uploads it in parts -- `HISTORY_CHUNK_BYTES` each, one verified write
# per part -- and the staging step concatenates the parts, fetches the
# bundle's ref into the staged repository, and verifies the fetched head
# is the pull request's own. Above the cap the history tools report the
# named no-history gap instead of a partial history.
HISTORY_CHUNK_BYTES = 8 * 1024 * 1024
HISTORY_BUNDLE_MAX_BYTES = 6 * HISTORY_CHUNK_BYTES
HISTORY_BUNDLE_FILE = "history.bundle"
HISTORY_REF = "refs/heads/atlas-history"
HISTORY_FETCHED_REF = "refs/atlas-history/head"
# The restage's keeper (issue #1010): the staging moves each uploaded
# tarball and the fetched bundle into this directory under the staged
# root -- out of the paths a rebuild removes -- so a re-stage can
# rebuild from them instead of re-uploading the bytes the controller
# already holds. Executed code can write here too, it being the same
# user, so every reuse is gated on a digest check against the
# controller's own copy, run inside the rebuild itself; a copy that
# fails the check is reported stale and the controller re-uploads.
KEEPER_DIR = "keeper"
# The re-stage's verdict when its source copies fail that digest gate:
# the exec stops before anything is removed, so the runner's state is
# exactly what the caller left, and the controller answers with a fresh
# upload of the bytes it holds.
RESTAGE_STALE_TAG = "atlas-restage:stale"
# The keeper re-fetch's verdict when the keeper's bundle copy is absent
# or fails its digest check: the caller re-uploads the bundle it holds
# and fetches from that instead. A fetch that fails on digest-verified
# bytes is not retried -- the re-upload would send the same bytes.
HISTORY_STALE_TAG = "atlas-history:stale"


def upload_history_bundle(session: Session, bundle: bytes, root: str) -> None:
    """The history bundle, one verified write per part: each part rides a
    single `fs/write` request with its digest gate (`Session.upload`), not
    a chunked exec; the staging step still concatenates the parts. Above
    the cap the refusal is the run's named gap, never a silent partial
    history."""
    if len(bundle) > HISTORY_BUNDLE_MAX_BYTES:
        raise BoundaryError(
            "the history bundle exceeds "
            f"{HISTORY_BUNDLE_MAX_BYTES} bytes ({len(bundle)} given); the "
            "history tools will report no history for this run"
        )
    chunks = [
        bundle[i : i + HISTORY_CHUNK_BYTES]
        for i in range(0, len(bundle), HISTORY_CHUNK_BYTES)
    ]
    for index, chunk in enumerate(chunks):
        session.upload(
            chunk,
            f"{root}/{HISTORY_BUNDLE_FILE}.part{index:02d}",
            "history bundle part",
        )


def history_fetch_script(
    root: str,
    git: str,
    base: str,
    head: str,
    source: str = ".",
    digest: str | None = None,
) -> str:
    """One staging exec (D80's git-history update): concatenate the
    bundle's parts, fetch its ref into the staged repository, and verify
    the fetched head is the pull request's own. The verdict is one
    `atlas-history` tag line; a fetch that fails is a staging failure
    named like the others. The parts are removed whatever happened, and
    the concatenated bundle moves into the keeper (issue #1010) whatever
    the verdict, so a re-stage can fetch from it instead of the
    controller re-uploading the same bytes. A `source` past the root
    names a keeper reuse: the bundle is not concatenated from parts but
    fetched from the keeper's copy, after a digest check against the
    controller's own -- a copy that fails the check (or is absent) is
    the `stale` verdict, and the caller re-uploads. The `digest` is
    passed whenever the caller holds the bundle's bytes to check
    against."""
    quoted_root = shlex.quote(root)
    kept = source != "."
    bundle = (
        f"{root}/{source}/{HISTORY_BUNDLE_FILE}"
        if kept
        else f"{root}/{HISTORY_BUNDLE_FILE}"
    )
    quoted_bundle = shlex.quote(bundle)
    # The control structures join with newlines: a `; `-joined `then;` or
    # `else;` is a shell syntax error, and the exec would answer nothing.
    fetch_block = (
        (
            f"if {quote(git)} --git-dir=repo.git fetch -q {quoted_bundle} "
            f"{HISTORY_REF}:refs/atlas-history/head; then"
        ),
        (
            f"  got=$({quote(git)} --git-dir=repo.git rev-parse "
            "refs/atlas-history/head^{commit})"
        ),
        f'  if [ "$got" = {quote(head)} ]; then',
        '    echo "atlas-history:ok"',
        "  else",
        '    echo "atlas-history:wrong-head:$got"',
        "  fi",
        "else",
        '  echo "atlas-history:fetch-failed"',
        "fi",
    )
    if kept:
        # A keeper reuse without a digest to check against cannot verify
        # the copy it would fetch from: stale, unconditionally -- the
        # caller re-uploads the bytes it holds.
        if digest is None:
            return "\n".join(
                (
                    f"cd {quoted_root}",
                    f'echo "{HISTORY_STALE_TAG}"',
                )
            )
        verified = (
            f"if [ -e {quoted_bundle} ] && printf '%s  %s\\n' {quote(digest)} "
            f"{quoted_bundle} | sha256sum -c - >/dev/null 2>&1; then"
        )
        return "\n".join(
            (
                f"cd {quoted_root}",
                verified,
                *fetch_block,
                "else",
                f'  echo "{HISTORY_STALE_TAG}"',
                "fi",
            )
        )
    quoted_parts = shlex.quote(f"{root}/{HISTORY_BUNDLE_FILE}") + ".part*"
    keeper_bundle = shlex.quote(f"{root}/{KEEPER_DIR}/{HISTORY_BUNDLE_FILE}")
    return "\n".join(
        (
            f"cd {quoted_root}",
            f"cat {quoted_parts} > {quoted_bundle} 2>/dev/null",
            "rm -f " + quoted_parts,
            *fetch_block,
            (
                f"mkdir -p {quoted_root}/{KEEPER_DIR} && "
                f"mv -f {quoted_bundle} {keeper_bundle}"
            ),
        )
    )


_RESTAGE_STALE_RE = re.compile(r"^atlas-restage:stale$", re.MULTILINE)


def restage_stale(text: str) -> bool:
    """Whether the re-stage's digest gate reported its source copies not
    reusable: the runner's state is untouched, and the caller answers
    with a fresh upload of the bytes it holds. The verdict is matched
    line-anchored, like `parse_history`'s verdicts: a line that merely
    contains the tag -- guest output quoting it -- is not the verdict."""
    return bool(_RESTAGE_STALE_RE.search(text))


_HISTORY_STALE_RE = re.compile(r"^atlas-history:stale$", re.MULTILINE)


def history_fetch_stale(text: str) -> bool:
    """Whether a keeper re-fetch reported the keeper's bundle copy not
    reusable: the caller re-uploads the bundle it holds and fetches from
    that instead. Matched line-anchored, like `parse_history`'s
    verdicts."""
    return bool(_HISTORY_STALE_RE.search(text))


def parse_history(code: int | None, text: str, head: str) -> bool:
    """The history step's verdict: True when the bundle's ref fetched and
    its head is the pull request's own. A missing verdict or a failed
    fetch is a staging failure, named; a wrong head is too -- a bundle
    that does not carry what it claims must not be served as history."""
    # The verdict is everything after the tag up to the line's end: the
    # wrong-head verdict carries the SHA the bundle actually served, and
    # a `[^:\n]` body would stop at that colon and leave the branch
    # unreachable -- a wrong-head bundle would degrade as "gave no
    # verdict" instead of naming the head it carried.
    found = re.findall(r"^atlas-history:(\S+)$", text, re.MULTILINE)
    if code != 0 or not found:
        raise BoundaryError(
            "the history bundle gave no verdict "
            f"(exit {code}): {guest_text(text, GUEST_TAIL_CHARS)}"
        )
    verdict = found[-1]
    if verdict == "ok":
        return True
    if verdict.startswith("wrong-head:"):
        raise BoundaryError(
            "the history bundle's head is not the pull request's: "
            f"{verdict.removeprefix('wrong-head:')}"
        )
    raise BoundaryError(
        "the history bundle could not be fetched into the staged repository"
    )


COLLECTION_BOUND_S = 300
COLLECTION_BUDGET_S = COLLECTION_BOUND_S + KILL_AFTER_S + 60.0


def collection_script(
    root: str,
    git: str,
    scratch: str,
    head: str,
    python: TrustedPython,
) -> str:
    """One staging exec (D80's 2026-11-26 update): a fresh disposable copy
    of the HEAD tree (`stage_copy` -- its exit is framed as its own
    STAGE block, so a copy that could not be built is a staging failure,
    never a verdict), then `pytest --co -q` in it, run as the same
    non-root user the execution tools run as, bounded on its own. The
    verdict is one `atlas-collect` line -- the exit status and a tail of
    the combined output base64-encoded -- so a collection or import
    failure reaches the controller as the named `test environment is
    broken` gap instead of surfacing later as silent INCONCLUSIVE
    mutants."""
    quoted_root = shlex.quote(root)
    quoted_scratch = shlex.quote(scratch)
    collect = (
        f"( cd {quoted_scratch}; ulimit -f 16384; "
        f"{guarded_env_exports(scratch)}"
        "export PYTHONDONTWRITEBYTECODE=1; "
        f"exec timeout -k {KILL_AFTER_S} {COLLECTION_BOUND_S} "
        f"{as_nobody(python, python.quoted + ' -I -B -m pytest --co -q')} "
        ") > collect_out 2> collect_err"
    )
    return "\n".join(
        (
            f"cd {quoted_root}",
            stage_copy(root, git, scratch, head),
            "stage=$?",
            'if [ "$stage" = 0 ]; then',
            collect,
            "  s=$?",
            "  cat collect_out collect_err > collect_both 2>/dev/null",
            f'  echo "{COLLECT_TAG}:$s:$(tail -c 1024 collect_both | base64 -w0)"',
            "else",
            f'  echo "{COLLECT_TAG}:-1:"',
            "fi",
            f"rm -rf {quoted_root}/{SCRATCH_DIR} collect_out collect_err collect_both",
        )
    )


def parse_collection(code: int | None, text: str) -> tuple[bool, str]:
    """The collection probe's verdict from its `atlas-collect` line: exit
    0 (collected) and exit 5 (pytest's "no tests collected") are a
    working environment; any other exit is a broken one whose note is
    the decoded output tail. A missing line, a non-zero exec, or a
    `-1` (the copy could not be built) raises `BoundaryError` -- those
    are staging failures, not verdicts."""
    found = re.findall(
        rf"^{COLLECT_TAG}:(-?\d+):([A-Za-z0-9+/=]*)$", text, re.MULTILINE
    )
    if code != 0 or not found:
        raise BoundaryError(
            "the collection probe gave no verdict "
            f"(exit {code}): {guest_text(text, GUEST_TAIL_CHARS)}"
        )
    exit_status, tail = found[-1]
    if exit_status == "-1":
        raise BoundaryError(
            "the head copy for the collection probe could not be built: "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    if exit_status in ("0", "5"):
        # 0 collects; 5 is pytest's "no tests collected" -- a diff whose
        # copy carries no test files is not a broken environment, and the
        # execution tools still work on it (a selector or an approved
        # command can name what to run). Any other exit is collection or
        # import failure: the named broken-environment gap.
        return True, ""
    return False, guest_text(base64.b64decode(tail).decode("utf-8", "replace"), 512)


def stage_copy(root: str, git: str, scratch: str, head: str, slot: str = "") -> str:
    """`stage_copy_steps` as one shell list, whose status is that of the
    first step that failed: a full disk or a missing object stops the build
    there. Joined by newlines the status was the last step's alone, and a
    partial copy ran as if it were the change (#1516)."""
    return " && \\\n".join(stage_copy_steps(root, git, scratch, head, slot))


def stage_copy_steps(
    root: str, git: str, scratch: str, head: str, slot: str = ""
) -> tuple[str, ...]:
    """Builds one fresh disposable copy of the HEAD tree from the bare
    repository's own objects (D80 round 1): `read-tree <head-commit>`
    rebuilds a scratch index from the recorded HEAD commit and
    `checkout-index` writes that tree out, so the copy comes from git's
    hash-checked object store and never from `trees` or a previous
    scratch. Nothing PR-controlled code wrote or replaced between calls
    -- in `trees`, the scratch, or the index file -- can change what a
    later execution call stages; the only thing executed code can take
    from the session is its own remaining availability (deleting the
    repository makes later calls fail, recorded as gaps). The step
    removes any index file a previous call left behind, so `read-tree`
    always builds the index anew; the commit is named by its recorded id,
    not by the `HEAD` symref the staging repository leaves at its unborn
    default branch. The scratch root and the index file live under
    `slot`-suffixed names (`/scratch<slot>`, `index-stage<slot>`): two
    copies built at once -- a sweep chunk exec started while an earlier
    one still runs in the guest -- must not share paths, or one exec's
    staging can race the other's and a half-written copy reads as a
    verdict. The bridge's sweep passes a slot of its own for every exec
    (issue #1001). The default slot is the one shared shape every
    single-exec caller has always used."""
    g = _git_cmd(git, root)
    scratch_root = f"{root}/{SCRATCH_DIR}{slot}"
    index = f"GIT_INDEX_FILE={quote(root)}/index-stage{slot}"
    # The bare repository refuses index operations; naming the bridge root
    # as the invocation's work tree satisfies the check, and nothing is
    # written there -- `read-tree` touches only the index, and
    # `checkout-index` writes to the `--prefix` directory.
    work_tree = f"--work-tree={quote(root)}"
    return (
        f"rm -rf {quote(scratch_root)} {quote(root)}/index-stage{slot}",
        f"mkdir -p {quote(scratch_root)}",
        f"{index} {g} {work_tree} read-tree {quote(head)}",
        f"{index} {g} {work_tree} checkout-index -a -f --prefix={quote(scratch)}/",
        # The copy is the PR's own writable space: its tests and the
        # collection probe run in it as the no-root guard's user, which
        # on a root runner is not the user that built it -- and a test
        # suite that writes into its own checkout (a conftest generating
        # a file, a codegen test) fails on a read-only tree. Everything
        # outside the copy -- the staged repository, the trees, the
        # controller's indexes -- keeps the builder's ownership. The
        # mkdir is the scratch work directory's own creation: the
        # `mkdir -p` above makes the scratch root, and `checkout-index`
        # creates the work directory only when the tree has an entry --
        # an empty head tree must stage and collect nothing, not fail
        # the copy build on a chmod of a path that was never made.
        f"mkdir -p {quote(scratch)} && chmod -R a+rwX {quote(scratch)}",
        # The copy is a work tree of the staged repository: the `.git`
        # file points at the bridge root's repo.git, so a test the copy
        # runs that shells git (`git archive`, `git log`) resolves
        # against the staged history instead of failing in a
        # non-repository. The validation run found the asymmetry: the
        # bash tool's copy carried this line and the sweep's copy did
        # not, so the anchor's repository test failed inside the sweep's
        # copy and every mutant read "baseline did not pass".
        f'echo "gitdir: {quote(root)}/repo.git" > {quote(scratch)}/.git',
    )


def mutant_commit_steps(
    root: str, git: str, scratch: str, head: str
) -> tuple[str, ...]:
    """Commits the mutated copy into the bare repository and moves
    `MUTANT_REF` onto it (D80). The bridge reads MUTANT at the commit id
    its own commit step recorded -- a content-addressed *name* the
    controller holds, whose content is protected by the re-stage (the
    repository is rebuilt from the digest-checked tarballs and the
    recorded mutation re-applied deterministically) and by the
    re-created-id check, **not** by git's read path: git does not
    re-verify a loose object on read. Executed code moving or forging the
    ref changes nothing the tools serve; the ref is bookkeeping only.
    Prints `MUTANT_TAG:<commit>` only when the ref moved; carries the
    staging commit identity of its own."""
    g = _git_cmd(git, root)
    index = f"GIT_INDEX_FILE={quote(root)}/index-mutant"
    return (
        f"export {' '.join(_IDENTITY)}",
        f"rm -f {quote(root)}/index-mutant",
        f"(cd {quote(scratch)} && {index} {g} --work-tree=. add -A -f .)",
        f"t=$({index} {g} write-tree)",
        f'c=$({g} commit-tree "$t" -p {quote(head)} -m atlas-mutant)',
        f'{g} update-ref {quote(MUTANT_REF)} "$c" && echo "{MUTANT_TAG}:$c"',
    )


def choose_git(code: int | None, text: str) -> tuple[str, str]:
    """The reported git path, accepted only if it is exactly one of
    `GIT_PATHS`, and its version line (untrusted, for telemetry). The
    version is the first line after the path, cut at the first `atlas-`
    marker: the same exec carries the pytest probe's labelled output, the
    live run's telemetry showed it glued past git's own newline, and the
    version is the one field that must not quote the probe's lines."""
    if f"{ROOT_TAG}:" in text:
        _, _, detail = text.rpartition(f"{ROOT_TAG}:")
        raise BoundaryError(
            "the bridge root is not writable by the staging user "
            "(uid:mkdir output and listings of the root, / and the root's parent): "
            f"{guest_text(detail.partition(chr(10))[0], ROOT_DETAIL_CHARS)}"
        )
    _, found, after = text.rpartition(f"{GIT_TAG}:")
    path, _, version = after.partition("\n")
    version = version.split("atlas-")[0].rstrip()
    if code != 0 or not found or path not in GIT_PATHS:
        raise BoundaryError(
            f"no trusted git in the runner (exit {code}): "
            f"{guest_text(text, GUEST_TAIL_CHARS)}"
        )
    return path, guest_text(version, VERSION_CHARS)


def _git_cmd(git: str, root: str) -> str:
    return " ".join((quote(git), f"--git-dir={quote(root)}/repo.git", *GIT_OPTIONS))


def digest_checks(
    revs: Sequence[Rev],
    digests: Mapping[Rev, str] | None,
    source: str = ".",
) -> list[str]:
    """The `sha256sum -c` lines verifying each tree tarball against the
    digest of the bytes the controller holds, with the tarball's path
    relative to the staged root: `source` names the directory the
    tarballs sit in, the root itself for a fresh upload and the keeper
    for a reuse."""
    if not digests:
        return []
    return [
        (
            f"printf '%s  %s\\n' {quote(digests[rev])} "
            f"{quote(f'{source}/{rev.value.lower()}.tar.gz')} | sha256sum -c -"
        )
        for rev in revs
        if rev in digests
    ]


def stage_script(
    root: str,
    git: str,
    revs: Sequence[Rev],
    unpack: UnpackLimits = DEFAULT_UNPACK,
    digests: Mapping[Rev, str] | None = None,
    source: str = ".",
) -> str:
    """One exec: extract each uploaded tarball within `unpack`
    (`guest_unpack`), commit its tree into a fresh bare repository, print
    each commit id. Runs in a `set -e` subshell so the exit marker is still
    printed on failure, and the first refused tree stops the rest. When
    `digests` names each tree's sha256 (the re-stage path, where executed
    code from an earlier call could have rewritten the uploaded file in
    the upload-to-verify window), each tarball is verified against its
    digest before anything is extracted, and a mismatch stops the
    staging. `source` names the directory the tarballs sit in, relative
    to the root: the root itself for a fresh upload, the keeper (issue
    #1010) for a re-stage reusing the copies a previous staging or
    re-upload left there."""
    g = _git_cmd(git, root)
    checks = digest_checks(revs, digests, source)
    steps = [
        f"cd {quote(root)}",
        f"export {' '.join(GIT_ENV)} {' '.join(_IDENTITY)}",
        *checks,
        f"{g} init -q --bare {quote(root)}/repo.git",
        f"printf '%s\\n' {quote(ATTRIBUTES)} > repo.git/info/attributes",
        *(
            step
            for rev in revs
            for step in _commit_steps(root, g, rev, unpack, source, keep=source == ".")
        ),
    ]
    return f"( set -e; {'; '.join(steps)} )"


def _commit_steps(
    root: str,
    g: str,
    rev: Rev,
    unpack: UnpackLimits,
    source: str = ".",
    keep: bool = True,
) -> tuple[str, ...]:
    name = rev.value.lower()
    tree = f"{quote(root)}/trees/{name}"
    index = f"GIT_INDEX_FILE={quote(root)}/index-{name}"
    archive = f"{source}/{name}.tar.gz"
    # A fresh upload's tarball moves into the keeper once it is unpacked
    # (issue #1010): the bytes survive the rebuild that follows -- the
    # re-stage's `rm -rf` never names the keeper -- digest-verified on
    # every reuse. A tarball that already sits in the keeper stays there.
    keeper = (
        f"mkdir -p {quote(root)}/{KEEPER_DIR} && "
        f"mv -f {quote(archive)} {quote(root)}/{KEEPER_DIR}/{name}.tar.gz"
    )
    keeper_step = (keeper,) if keep else ()
    parent = ' -p "$c_base"' if rev is Rev.HEAD else ""
    # The head commit becomes the bare repository's HEAD and its tree the
    # repository's index: the copies are work trees of this repository
    # (the gitdir file `stage_copy_steps` writes), and PR code inside a
    # copy shells git expecting a checkout of the reviewed revision --
    # the anchor's own tests resolve `HEAD`, list tracked files and
    # `git archive` it. Without this the copy resolves no revision at
    # all (`unknown revision 'HEAD'`), which is what the grounding
    # pre-pass's suite failures on the green anchors traced to.
    head_anchor = (
        (
            f'{g} update-ref HEAD "$c_{name}"',
            f'{g} read-tree "$t"',
        )
        if rev is Rev.HEAD
        else ()
    )
    return (
        unpack_script(
            archive,
            f"{root}/trees/{name}",
            "--strip-components=1 --no-same-owner --no-same-permissions",
            unpack,
        ),
        *keeper_step,
        f"(cd {tree} && {index} {g} --work-tree=. add -A -f .)",
        f"t=$({index} {g} write-tree)",
        f'c_{name}=$({g} commit-tree "$t"{parent} -m {name})',
        f'echo "{STAGED_TAG}:{name}:$c_{name}"',
        *head_anchor,
    )


def parse_staged(
    code: int | None,
    text: str,
    revs: Sequence[Rev],
    unpack: UnpackLimits = DEFAULT_UNPACK,
) -> dict[Rev, str]:
    found = dict(
        re.findall(
            rf"^{STAGED_TAG}:(base|head|default):([0-9a-f]{{40}})$", text, re.MULTILINE
        )
    )
    commits = {rev: found.get(rev.value.lower(), "") for rev in revs}
    refused = unpack_refusal(text, unpack) if code != 0 else None
    if refused is not None:
        raise BoundaryError(f"bridge staging failed (exit {code}): {refused}")
    if code != 0 or not all(commits.values()):
        raise BoundaryError(
            f"bridge staging failed (exit {code}): {guest_text(text, GUEST_TAIL_CHARS)}"
        )
    return commits


def stage(
    session: Session,
    trees: SourceTrees,
    root: str = BRIDGE_ROOT,
    unpack: UnpackLimits = DEFAULT_UNPACK,
    pytest_candidates: Sequence[str] = PYTEST_CANDIDATES,
    pytest_preferred: str | None = None,
    history_bundle: bytes | None = None,
    history_base: str = "",
) -> Staged:
    """Raises `BoundaryError` when git is missing or untrusted, an upload
    falls short, the runner refuses a tree past `unpack`, or staging does
    not report every commit."""
    code, text = session.exec(
        "resolve git",
        git_resolve_script(root, pytest_candidates),
        stage="bridge staging",
    )
    git, version = choose_git(code, text)
    pytest = choose_pytest(text, pytest_candidates, pytest_preferred)
    shim = choose_shim(text, pytest_candidates, pytest)
    revs = tuple(rev for rev, _ in trees.staged())
    # The digests of the bytes the controller holds, checked inside the
    # staging exec before anything is extracted: the same fail-closed gate
    # the re-stage paths carry (issue #1022), so a guest-side rewrite
    # between upload and use fails the first staging too, not only a
    # restage.
    digests = {rev: hashlib.sha256(data).hexdigest() for rev, data in trees.staged()}
    for rev, data in trees.staged():
        # The write endpoint's path parameter is urlencoded once by the
        # client; the controller's path goes raw -- a shell-quoted one
        # would double-encode on the wire.
        session.upload(
            data,
            f"{root}/{rev.value.lower()}.tar.gz",
            f"{rev.value} tree upload",
        )
    code, text = session.exec(
        "stage repository",
        stage_script(root, git, revs, unpack, digests=digests),
        stage="bridge staging",
        # Two trees' three tar passes each, over the floor: a raised
        # unpack cap scales the budget with the bytes it admits, the way
        # the one-shot unpack's does.
        budget_s=max(UNPACK_BUDGET_S, 6 * tar_timeout_s(unpack)),
    )
    commits = parse_staged(code, text, revs, unpack)
    collection_ok, collection_note = True, ""
    if pytest is not None:
        scratch = f"{root}/{SCRATCH_DIR}/{SCRATCH_WORK}"
        code, text = session.exec(
            "collection probe",
            collection_script(root, git, scratch, commits[Rev.HEAD], pytest),
            stage="bridge staging",
            budget_s=COLLECTION_BUDGET_S,
        )
        collection_ok, collection_note = parse_collection(code, text)
    history_head, history_note = "", ""
    if history_bundle is not None:
        # The history is optional context: a bundle over the cap, a fetch
        # that failed, or a bundle that is not what it claims degrade to
        # the named no-history gap on the history tools -- the review's
        # other tools are untouched -- never a failed run.
        try:
            upload_history_bundle(session, history_bundle, root)
            code, text = session.exec(
                "history fetch",
                history_fetch_script(root, git, history_base, trees.head_sha),
                stage="bridge staging",
                budget_s=UNPACK_BUDGET_S,
            )
            if parse_history(code, text, trees.head_sha):
                history_head = trees.head_sha
        except BoundaryError as exc:
            history_note = str(exc)
    return Staged(
        root,
        git,
        MappingProxyType(commits),
        version,
        pytest,
        shim,
        history_head,
        history_base,
        history_note,
        trees.head_sha,
        collection_ok,
        collection_note,
        pytest is not None,
    )
