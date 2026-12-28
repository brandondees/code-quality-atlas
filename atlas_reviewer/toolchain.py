# SPDX-License-Identifier: MIT
"""The reviewed repo's **per-repo toolchain archive** (issue #819, D95's
archive stand-in for the per-repo Sprite image the API cannot create yet).

A fresh review Sprite ships Python with no pytest and deny-all egress, so
nothing can be installed in it at review time. D95's setup phase installs
the repo's dev dependencies with egress still allowed, per lens, every
review. This module is the stand-in Brandon's direction describes when the
Sprites API grows no image-bearing create parameter and no
create-from-checkpoint (it has neither, OpenAPI 0.1.12): a **toolchain
archive** baked once per repo on a trusted host -- or on a setup Sprite
that never sees PR code -- from the repo's default-branch setup spec, its
declared files included, then uploaded into each fresh review runner over
the existing exec-stdin path and extracted before the deny-all flip. The
review runner never needs network at all, and today's setup phase stays
as the fallback whenever no matching archive is configured.

**The identity.** The archive is only as good as the spec it was baked
from, so the spec's identity -- a sha256 over the setup commands and the
declared files' exact bytes -- is hashed into the archive's file name and
carried in the archive's own manifest. A review whose default-branch spec
or lockfiles changed since the bake reads a different identity, and the
stale archive is not used: the run falls back to the declared setup phase
and names both identities on the record.

**The format.** One gzip tar, every member under one top-level directory
(`atlas-toolchain/`), carrying `manifest.json` plus whatever the bake
produced -- for a venv bake, the interpreter tree the staging probe's
literal candidate names. The parse (`archive_manifest`) is the boundary:
the archive's bytes are outside data until it passes, and it holds the
same fail-closed standards the source tarball's does (`source_archive.
measure` -- strict headers both readers read the same way, ustar and the
pax subset of path, linkpath and mtime, parent-directories-first paths,
no traversal), plus the manifest's own checks.

**The bake.** `bake_toolchain` is the trusted host's entrypoint: it
scaffolds a venv named `atlas-toolchain` in its workspace, writes the
declared files beside it, and runs the spec's commands there with the
`{python}` placeholder bound to the venv's own interpreter -- so the
installs land inside the payload -- then packs that tree into the
archive. The commands run through the `BakeCommands` port (the live
implementation shells out, bounded); the payload's interpreter is the
one the staging probe's literal candidate names.

**No secrets.** The archive holds installed dependencies and nothing
else: it is default-branch-derived content, the same trust level the
setup spec and its declared files already carry, and nothing of any PR
ever reaches the bake.

Nothing here contacts a Sprite, GitHub or a model: the identity is a pure
hash, the packer and the parse are local bytes, and the decision is a
pure function of the spec and the configured archive's bytes."""

from __future__ import annotations

import hashlib
import io
import json
import os
import posixpath
import signal
import subprocess
import tarfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final, Literal, Protocol

from atlas_reviewer.interpreter import PYTHON_PLACEHOLDER, UV_PLACEHOLDER
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.source_archive import UnpackLimits, measure

# The archive's single top-level directory, and the manifest inside it the
# boundary parse reads before anything else about the payload is trusted.
TOOLCHAIN_DIR = "atlas-toolchain"
MANIFEST_MEMBER = f"{TOOLCHAIN_DIR}/manifest.json"
TOOLCHAIN_FORMAT = 1
# The identity is a sha256 hex digest; the manifest must carry exactly that.
IDENTITY_CHARS = 64
# The compressed archive's own cap, sized like the history bundle's: the
# chunked exec-stdin upload carries any size, so this bounds a
# misconfiguration, not the transport.
TOOLCHAIN_ARCHIVE_MAX_BYTES = 48 * 1024 * 1024
# The unpacked payload's caps, pinned to their own values: the baked
# toolchain is the repo's full requirements in a venv, tens of thousands
# of files and over a gigabyte unpacked, and its caps must not ride the
# source tree's -- the source caps are the configured, raised ones
# (D1111), sized for benchmark-scale repositories a toolchain is not.
# A new UnpackLimits field the source side gains is named explicitly here,
# so the toolchain's bounds move only when someone decides they should.
TOOLCHAIN_UNPACK = UnpackLimits(
    max_bytes=1024 * 1024 * 1024,
    max_members=50_000,
    max_directories=50_000,
    max_metadata_bytes=1024 * 1024,
    max_metadata_total_bytes=16 * 1024 * 1024,
    max_path_bytes=4096,
    max_path_depth=64,
    max_path_components=1_000_000,
)
# How much of the manifest the parse reads: the manifest is four fields.
MANIFEST_MAX_BYTES = 64 * 1024
# One manifest path field's bound.
_MANIFEST_PATH_CHARS = 512


@dataclass(frozen=True)
class ToolchainArchive:
    """One baked toolchain archive, validated at the boundary: `data` is
    the gzip tar itself, `identity` the setup spec's identity it was baked
    from, and `name` the file name that identity hashes into -- the name
    an operator's bake drop carries, so a stale archive is visible before
    its bytes are read. `base_interpreter` is the absolute path of the
    interpreter the payload's venv was built from, and `venv_path` the
    absolute path it was baked at: the manifest's recorded contract the
    provision path holds the guest to."""

    name: str
    identity: str
    data: bytes
    base_interpreter: str
    venv_path: str


def spec_identity(commands: Sequence[Sequence[str]], files: Mapping[str, bytes]) -> str:
    """The setup spec's identity: a sha256 over the commands in their
    declared order and the declared files' names and exact bytes, files
    taken in sorted-name order so the hash is canonical. The default
    branch's spec and lockfiles *are* these bytes, so a changed spec, a
    changed lockfile, or a changed declared file all change the identity
    and stale the archive baked from the old one."""
    digest = hashlib.sha256()
    digest.update(b"atlas-toolchain-spec-v1\n")
    for command in commands:
        digest.update(b"\0".join(token.encode("utf-8") for token in command))
        digest.update(b"\n")
    digest.update(b"files\n")
    for name in sorted(files):
        data = files[name]
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(str(len(data)).encode("utf-8") + b"\0")
        digest.update(data)
    return digest.hexdigest()


def archive_file_name(identity: str) -> str:
    """The archive file name an identity hashes into: the short prefix is
    the operator-facing label, the manifest carries the full digest."""
    return f"{TOOLCHAIN_DIR}-{identity[:12]}.tar.gz"


def pack_archive(
    tree: Path,
    identity: str,
    *,
    base_interpreter: str,
    venv_path: str | None = None,
    manifest: bool = True,
) -> bytes:
    """The bake's packer: the toolchain tree at `tree` as one gzip tar
    under the single top-level directory, with the manifest member written
    first from `identity`. `base_interpreter` is the absolute path of the
    interpreter the venv was built from -- the payload's `bin/python3`
    resolves through it, so the manifest records the machine the archive
    is known to work on; `venv_path` is the absolute path the tree was
    baked at, recorded because a venv's console scripts embed it (the
    execution tools never run those scripts -- they run `<root>/bin/
    python3 -m` -- so relocatability is bounded to what the staging
    probe checks, and the manifest names both facts). Every directory is
    an entry listed before what is in it, the shape `measure` and the
    guest's tar both read the same way; pax extended headers carry the
    names a venv tree can hold that the ustar header's ceiling cannot,
    and `measure` reads exactly those keys back. The tree itself is only
    read, never written. Files keep their own modes, so the bake's
    executables stay executable in the guest. `manifest=False` exists for
    the parse's own tests -- it builds the malformed archives the
    boundary must refuse; the bake itself never omits the manifest."""
    resolved_venv = venv_path if venv_path is not None else str(tree.resolve())
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
        _add_dir(tf, TOOLCHAIN_DIR)
        if manifest:
            _add_bytes(
                tf,
                MANIFEST_MEMBER,
                json.dumps(
                    {
                        "format": TOOLCHAIN_FORMAT,
                        "spec_sha256": identity,
                        "base_interpreter": base_interpreter,
                        "venv_path": resolved_venv,
                    },
                    sort_keys=True,
                ).encode("utf-8"),
            )
        for relative in _tree_paths(tree):
            _add_entry(tf, tree / relative, f"{TOOLCHAIN_DIR}/{relative}")
    return buf.getvalue()


def _tree_paths(tree: Path) -> list[Path]:
    """Every file and symlink under `tree`, directories first (a member's
    parent must be an earlier directory entry), each relative to `tree`.
    A path that is not inside `tree` cannot appear: the walk is rooted
    there and every name is made relative to it."""
    entries: list[Path] = []
    for root, dirs, files in os.walk(tree):
        base = Path(root)
        dirs.sort()
        for name in dirs:
            entries.append((base / name).relative_to(tree))
        for name in sorted(files):
            entries.append((base / name).relative_to(tree))
    return entries


def _add_dir(tf: tarfile.TarFile, name: str) -> None:
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    info.mode = 0o755
    tf.addfile(info)


def _add_bytes(tf: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = 0o644
    tf.addfile(info, io.BytesIO(data))


def _add_entry(tf: tarfile.TarFile, path: Path, name: str) -> None:
    if path.is_symlink():
        _add_symlink(tf, name, os.readlink(path))
        return
    if path.is_dir():
        _add_dir(tf, name)
        return
    info = tarfile.TarInfo(name)
    info.size = path.stat().st_size
    info.mode = path.stat().st_mode & 0o777
    with path.open("rb") as handle:
        tf.addfile(info, handle)


def _add_symlink(tf: tarfile.TarFile, name: str, target: str) -> None:
    """A symlink as a symlink -- checked before the directory test, whose
    `is_dir()` follows links and would pack a venv's `lib64 -> lib` as an
    empty directory. A relative target is normalized against the member's
    own directory and refused when it escapes the top-level directory:
    unpacked, it would point outside the extract root. An absolute target
    is carried as the bake's recorded contract -- the venv's
    `bin/python3 -> <base interpreter>` shape, the same trust the bake
    itself carries."""
    if not target.startswith("/"):
        base = posixpath.dirname(name)
        resolved = posixpath.normpath(posixpath.join(base, target))
        if resolved != TOOLCHAIN_DIR and not resolved.startswith(TOOLCHAIN_DIR + "/"):
            raise BoundaryError(
                f"the bake tree carries a symlink at {name} whose relative "
                f"target {target} escapes the {TOOLCHAIN_DIR}/ top-level "
                "directory"
            )
    info = tarfile.TarInfo(name)
    info.type = tarfile.SYMTYPE
    info.linkname = target
    tf.addfile(info)


def link_escapes_top_directory(name: str, target: str) -> bool:
    """Whether a symlink member at `name` with the relative `target` would
    unpack pointing outside the archive's top-level directory -- the rule
    the pack holds for symlink members and the boundary holds for
    symlinks; absolute symlink targets are the venv's base-interpreter
    shape and are not escapes here."""
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
    return resolved != TOOLCHAIN_DIR and not resolved.startswith(TOOLCHAIN_DIR + "/")


def hardlink_target_escapes_top_directory(target: str) -> bool:
    """Whether a hardlink member's target names a path outside the
    top-level directory. A tar hardlink's target lives in the
    member-name namespace -- relative to the archive root, the same names
    `member.name` uses -- not relative to the link's own directory the
    way a symlink target is, so joining it onto the member's directory
    would prefix a root-relative escape back inside and pass it. GNU tar
    strips a leading slash, so an absolute-looking target is read as that
    stripped form."""
    resolved = posixpath.normpath(target.lstrip("/"))
    return resolved != TOOLCHAIN_DIR and not resolved.startswith(TOOLCHAIN_DIR + "/")


@dataclass(frozen=True)
class ArchiveManifest:
    """What the boundary parse read out of the archive: the setup-spec
    identity the bake recorded, the base interpreter the payload's venv
    was built from, and the absolute path the venv was baked at. The
    payload's meaning is the bake's and the provision path's contract;
    the manifest is what lets a review refuse a stale one and name the
    interpreter assumption the guest must satisfy."""

    identity: str
    base_interpreter: str
    venv_path: str


def refused_toolchain_archive(
    data: bytes,
    limits: UnpackLimits = TOOLCHAIN_UNPACK,
    max_bytes: int = TOOLCHAIN_ARCHIVE_MAX_BYTES,
) -> str | None:
    """Why the archive's bytes may not go to a runner, or None: over the
    cap, or not a readable gzip tar within `limits`. The controller's
    parse holds this at the boundary before provisioning ever sees the
    archive; the runner holds it again by its own upload, the same
    fail-closed doubling the source tarball's check does."""
    if len(data) > max_bytes:
        return (
            f"toolchain archive is {len(data)} bytes, over the "
            f"{max_bytes}-byte cap; not uploaded"
        )
    try:
        measure(data, limits)
    except BoundaryError as exc:
        return f"toolchain archive is not a readable toolchain archive: {exc}"
    return None


def archive_manifest(
    data: bytes,
    limits: UnpackLimits = TOOLCHAIN_UNPACK,
    max_bytes: int = TOOLCHAIN_ARCHIVE_MAX_BYTES,
) -> ArchiveManifest:
    """The archive's manifest, read at the boundary: over the byte cap,
    not a readable gzip tar in the strict form both readers agree on, not
    wholly under the one top-level directory, missing its manifest, or
    carrying a manifest of an unknown format or a non-identity digest --
    each a refusal naming the condition and never the archive's bytes.
    The strict-form walk (`measure`) runs first, so the `tarfile` read
    that follows sees exactly the headers it agreed with."""
    refusal = refused_toolchain_archive(data, limits, max_bytes)
    if refusal is not None:
        raise BoundaryError(refusal)
    return _parsed_manifest(_manifest_payload(data))


def _manifest_payload(data: bytes) -> bytes:
    """The manifest member's bytes, from an archive that already passed the
    strict walk, refused if a member or link leaves the top-level directory."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        try:
            members = tf.getmembers()
            _refuse_members_outside_top_directory(members)
            entry = next((m for m in members if m.name == MANIFEST_MEMBER), None)
            raw = tf.extractfile(entry) if entry is not None else None
            if raw is None:
                raise BoundaryError(
                    f"toolchain archive carries no {MANIFEST_MEMBER} manifest"
                )
            payload = raw.read(MANIFEST_MAX_BYTES + 1)
            if len(payload) > MANIFEST_MAX_BYTES:
                raise BoundaryError(
                    f"toolchain archive's manifest is over the "
                    f"{MANIFEST_MAX_BYTES}-byte read bound"
                )
        except BoundaryError:
            raise
        except (tarfile.TarError, KeyError, OSError, EOFError) as exc:
            # A member the tarfile read answers for differently than the
            # strict walk did -- a manifest member that is a link to a
            # member the archive does not carry, a header the reader
            # chokes on -- is a refusal at the boundary, never a crash
            # past it: decide_toolchain catches only BoundaryError, so a
            # raw KeyError here would fail a review that should fall back.
            raise BoundaryError(
                f"toolchain archive is not a readable toolchain archive: "
                f"{type(exc).__name__}"
            ) from None
    return payload


def _refuse_members_outside_top_directory(members: list[tarfile.TarInfo]) -> None:
    outside = [
        member.name
        for member in members
        if member.name not in (TOOLCHAIN_DIR, MANIFEST_MEMBER)
        and not member.name.startswith(TOOLCHAIN_DIR + "/")
    ]
    escapes = [
        (
            member.name,
            "hardlink" if member.islnk() else "symlink",
        )
        for member in members
        if (
            member.issym()
            and not member.linkname.startswith("/")
            and link_escapes_top_directory(member.name, member.linkname)
        )
        or (member.islnk() and hardlink_target_escapes_top_directory(member.linkname))
    ]
    if outside:
        raise BoundaryError(
            "toolchain archive carries members outside its "
            f"{TOOLCHAIN_DIR}/ top-level directory"
        )
    if escapes:
        name, kind = escapes[0]
        raise BoundaryError(
            f"toolchain archive carries a {kind} at {name} whose "
            f"target escapes the {TOOLCHAIN_DIR}/ top-level directory"
        )


def _parsed_manifest(payload: bytes) -> ArchiveManifest:
    try:
        manifest = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise BoundaryError(
            f"toolchain archive's {MANIFEST_MEMBER} is not a JSON object"
        ) from None
    if not isinstance(manifest, dict):
        raise BoundaryError(
            f"toolchain archive's {MANIFEST_MEMBER} is not a JSON object"
        )
    if manifest.get("format") != TOOLCHAIN_FORMAT:
        raise BoundaryError(
            f"toolchain archive's manifest is of format "
            f"{manifest.get('format')!r}, not format {TOOLCHAIN_FORMAT}"
        )
    identity = manifest.get("spec_sha256")
    if (
        not isinstance(identity, str)
        or len(identity) != IDENTITY_CHARS
        or any(c not in "0123456789abcdef" for c in identity)
    ):
        raise BoundaryError(
            f"toolchain archive's manifest carries no {IDENTITY_CHARS}-hex "
            "spec_sha256 identity"
        )
    base = _manifest_path(manifest, "base_interpreter")
    venv = _manifest_path(manifest, "venv_path")
    return ArchiveManifest(identity, base, venv)


def _manifest_path(manifest: dict[str, object], field: str) -> str:
    """One of the manifest's absolute-path fields, validated at the
    boundary: present, a string, absolute, bounded, and free of control
    characters -- the value rides telemetry lines and a guest contract an
    operator reads, and it is what the payload's interpreter is known to
    stand on."""
    value = manifest.get(field)
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or len(value) > _MANIFEST_PATH_CHARS
        or any(ord(c) < 0x20 or ord(c) == 0x7F for c in value)
    ):
        raise BoundaryError(
            f"toolchain archive's manifest carries no absolute {field} path"
        )
    return value


BAKED: Final = "baked"
FALLBACK: Final = "fallback"
NONE: Final = "none"
_ToolchainOutcome = Literal["baked", "fallback", "none"]


@dataclass(frozen=True)
class ToolchainDecision:
    """How one review's toolchain will be provisioned, as one typed value
    rather than scattered flags: `baked` carries the validated archive and
    the run provisions from it with no egress anywhere; `fallback` runs
    today's declared setup phase -- the archive was absent, stale, or
    unreadable, and `note` names which, never echoing archive content;
    `none` is the ordinary runner (no archive configured, no setup spec
    declared)."""

    outcome: _ToolchainOutcome
    archive: ToolchainArchive | None
    note: str


def decide_toolchain(
    commands: Sequence[Sequence[str]],
    files: Mapping[str, bytes],
    configured: bytes | None,
) -> ToolchainDecision:
    """Which provisioning the review takes. No archive configured is
    today's behavior exactly: the setup phase when a spec declares one,
    the ordinary runner when not. A configured archive is taken only when
    it parses and its manifest's identity is this review's own spec
    identity -- the stale or unreadable archive is a legitimate state, and
    the fallback it produces is the setup phase the review ran before this
    archive existed, with the reason named. A configured archive against a
    repo that declares no spec is nothing to provision at all: there is no
    setup phase to fall back to, so the outcome is `none` with the note
    that says why the archive was ignored."""
    if configured is None:
        if commands:
            return ToolchainDecision(FALLBACK, None, "")
        return ToolchainDecision(NONE, None, "")
    if not commands:
        return ToolchainDecision(
            NONE,
            None,
            "the configured toolchain archive has no setup spec to match "
            "(the reviewed repo's default branch declares none); it is "
            "ignored and the runner runs no setup phase",
        )
    try:
        manifest = archive_manifest(configured)
    except BoundaryError as exc:
        return ToolchainDecision(
            FALLBACK,
            None,
            f"the configured toolchain archive is unusable ({exc}); it is "
            "ignored and the runner runs the declared setup phase",
        )
    identity = spec_identity(commands, files)
    if manifest.identity != identity:
        return ToolchainDecision(
            FALLBACK,
            None,
            f"the configured toolchain archive was baked from the setup "
            f"spec whose identity is {manifest.identity}, but this "
            f"review's default-branch setup spec's identity is {identity}; "
            "it is stale and the runner runs the declared setup phase",
        )
    return ToolchainDecision(
        BAKED,
        ToolchainArchive(
            archive_file_name(identity),
            identity,
            configured,
            manifest.base_interpreter,
            manifest.venv_path,
        ),
        "",
    )


# --- the bake ---------------------------------------------------------------


# One bake command's own bound: the same shape the setup phase's per-command
# bound takes (a pip resolve-and-install of a real tree can take minutes), and
# the trusted host's own patience bounds the bake besides.
BAKE_COMMAND_BOUND_S = 900
# How much of a failed command's stderr the refusal names: the trusted host's
# own tool output, still bounded.
_BAKE_TAIL_CHARS = 300


class BakeCommands(Protocol):
    """One command of the bake, run in the bake workspace. The live
    implementation is `SubprocessBake`; tests run a recording fake."""

    def run(self, argv: Sequence[str], *, cwd: Path) -> None: ...


@dataclass(frozen=True)
class SubprocessBake:
    """The bake's live command runner: each argv as a real subprocess in
    the workspace, bounded, its failure a boundary error naming the
    command and a tail of its stderr.

    The command runs on an explicit minimal environment, never the
    trusted host's own: PATH (the venv's bin first, then the host's, so a
    build backend's tools resolve), HOME and TMPDIR inside the workspace,
    LANG, VIRTUAL_ENV -- and only the variables the caller names in
    `env_extra`, for what a build genuinely needs (a proxy, say). A
    secret that lives in the operator's environment -- the Sprite token,
    the model key, the App private key -- does not cross.

    The bound kills the command's whole process group: a hung build
    backend's descendants die with it, not just the direct child."""

    bound_s: int = BAKE_COMMAND_BOUND_S
    env_extra: Mapping[str, str] = MappingProxyType({})

    def run(self, argv: Sequence[str], *, cwd: Path) -> None:
        try:
            proc = subprocess.Popen(
                list(argv),
                cwd=cwd,
                env=self._environment(cwd),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            raise _bake_refused(argv, f"could not run: {exc}") from None
        try:
            _stdout, stderr = proc.communicate(timeout=self.bound_s)
        except subprocess.TimeoutExpired:
            _kill_process_group(proc)
            raise _bake_refused(
                argv, f"did not finish within its {self.bound_s}s bound"
            ) from None
        if proc.returncode != 0:
            tail = (stderr or b"").decode("utf-8", "replace")[-_BAKE_TAIL_CHARS:]
            raise _bake_refused(
                argv, f"failed (exit {proc.returncode}): {tail.strip()}"
            )

    def _environment(self, cwd: Path) -> dict[str, str]:
        """The allowlisted environment one bake command runs under, built
        from the workspace it runs in."""
        venv = cwd / TOOLCHAIN_DIR
        return {
            "PATH": f"{venv / 'bin'}:"
            + os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(cwd),
            "TMPDIR": str(cwd / "tmp"),
            "LANG": "C.UTF-8",
            "VIRTUAL_ENV": str(venv),
            **self.env_extra,
        }


# The reaping step after a group kill is bounded too: a descendant that
# called setsid survives the kill and holds the inherited pipes, and
# reading them to EOF would hang the bake past its own bound -- the
# property the group kill exists to guarantee.
_BAKE_REAP_BOUND_S = 5


def _kill_process_group(proc: subprocess.Popen) -> None:
    """SIGKILL the command's whole process group -- the direct child is
    its group's leader (`start_new_session`), so its in-session
    descendants fall with it -- and reap it bounded: a descendant that
    called setsid survives the kill while holding the inherited pipes,
    so the reap closes those pipes rather than reading them to EOF."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        proc.communicate(timeout=_BAKE_REAP_BOUND_S)
    except subprocess.TimeoutExpired:
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()
        proc.wait()


def _bake_refused(argv: Sequence[str], detail: str) -> BoundaryError:
    program = Path(str(argv[0])).name if argv else "command"
    return BoundaryError(f"the bake's {program} command {detail}")


def bake_toolchain(
    commands: Sequence[Sequence[str]],
    files: Mapping[str, bytes],
    workspace: Path,
    python: str,
    runner: BakeCommands,
) -> ToolchainArchive:
    """The trusted host's bake (issue #819, D95's archive stand-in): the
    setup spec's commands, run once against a venv the bake scaffolds,
    become the archive every fresh review runner extracts.

    The venv is named `atlas-toolchain` in the workspace, because the
    guest's extract root is the staging probe's literal interpreter
    candidate (`bin/python3` under the root): the spec's `{python}`
    placeholder is bound to the venv's own interpreter, so the installs
    the commands perform land inside the payload the archive carries.
    The declared files are written into the workspace under their own
    names before the first command, exactly as the setup phase's uploads
    are, so a relative `-r requirements.txt` resolves.

    Fail closed: an empty spec bakes nothing, a command that fails or
    cannot run ends the bake with no archive, and a workspace that
    already holds a toolchain tree is refused -- a half-baked tree is
    never packed and never reused."""
    if not commands:
        raise BoundaryError(
            "the setup spec declares no commands; there is nothing to bake"
        )
    if any(command[0] == UV_PLACEHOLDER for command in commands):
        # The setup grammar accepts `{uv}` (the runner image's uv), but a
        # bake runs on the operator's host, which has no such path to
        # substitute: refuse it before anything is built rather than let
        # the literal token fail as an unrunnable program.
        raise BoundaryError(
            f"the setup spec uses {UV_PLACEHOLDER}, which a bake cannot run "
            "(it names the runner image's uv); use "
            f"`{PYTHON_PLACEHOLDER} -m pip` in a spec that is baked"
        )
    workspace = Path(workspace).resolve()
    tree = workspace / TOOLCHAIN_DIR
    if tree.exists():
        raise BoundaryError(
            f"the bake workspace {workspace} already holds {TOOLCHAIN_DIR}/; "
            "clear it before baking again"
        )
    identity = spec_identity(commands, files)
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "tmp").mkdir(exist_ok=True)
    for name, data in files.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    venv_python = tree / "bin" / "python3"
    runner.run([python, "-m", "venv", TOOLCHAIN_DIR], cwd=workspace)
    for command in commands:
        argv = [
            str(venv_python) if token == PYTHON_PLACEHOLDER else token
            for token in command
        ]
        runner.run(argv, cwd=workspace)
    # The manifest's contract is the venv's own reality: the base
    # interpreter as the guest's `readlink -f` will answer it, and the
    # absolute path the tree was baked at.
    return ToolchainArchive(
        archive_file_name(identity),
        identity,
        pack_archive(tree, identity, base_interpreter=os.path.realpath(venv_python)),
        os.path.realpath(venv_python),
        str(tree),
    )
