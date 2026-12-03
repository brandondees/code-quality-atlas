# SPDX-License-Identifier: MIT
"""Issue #819's per-repo toolchain archive: the model, the boundary parse,
and the decision that picks the baked archive or today's setup phase.

The archive is baked on a trusted host from the reviewed repo's
default-branch setup spec; these tests build real archives on disk (the
same packer the bake command uses) and parse them back, all offline --
no Sprite, no network, no secret."""

import io
import json
import tarfile
from pathlib import Path

import pytest

from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.source_archive import UnpackLimits
from atlas_reviewer.toolchain import (
    BAKED,
    FALLBACK,
    MANIFEST_MAX_BYTES,
    MANIFEST_MEMBER,
    NONE,
    TOOLCHAIN_DIR,
    TOOLCHAIN_FORMAT,
    ArchiveManifest,
    ToolchainDecision,
    archive_file_name,
    archive_manifest,
    decide_toolchain,
    pack_archive,
    spec_identity,
)

SPEC_COMMANDS = (
    ("{python}", "-m", "pip", "install", "--no-user", "-r", "requirements.txt"),
)
SPEC_FILES = {"requirements.txt": b"pytest==8.0.0\n"}
IDENTITY = spec_identity(SPEC_COMMANDS, SPEC_FILES)


def _tree(tmp_path: Path, files: dict[str, bytes], symlink: str | None = None) -> Path:
    """The payload tree a bake would pack: one directory holding the
    toolchain's files, optionally one symlink among them."""
    root = tmp_path / TOOLCHAIN_DIR
    root.mkdir()
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if symlink is not None:
        (root / symlink).symlink_to("/usr/bin/python3")
    return root


def _archive(
    tmp_path: Path, identity: str = IDENTITY, symlink: str | None = None
) -> bytes:
    tree = _tree(tmp_path, {"bin/pytest": b"#!/bin/sh\n"}, symlink=symlink)
    return pack_archive(tree, identity, base_interpreter="/usr/bin/python3")


# ------------------------------------------------------------ the identity


def test_the_identity_is_stable_for_the_same_spec():
    assert spec_identity(SPEC_COMMANDS, SPEC_FILES) == IDENTITY


def test_a_changed_command_changes_the_identity():
    changed = (("{python}", "-m", "pip", "install", "--no-user", "pytest"),)
    assert spec_identity(changed, SPEC_FILES) != IDENTITY


def test_a_changed_file_byte_changes_the_identity():
    changed = {"requirements.txt": b"pytest==8.0.1\n"}
    assert spec_identity(SPEC_COMMANDS, changed) != IDENTITY


def test_a_changed_file_name_changes_the_identity():
    changed = {"requirements-dev.txt": SPEC_FILES["requirements.txt"]}
    assert spec_identity(SPEC_COMMANDS, changed) != IDENTITY


def test_the_file_order_is_canonical():
    one = spec_identity(SPEC_COMMANDS, {"a.txt": b"1\n", "b.txt": b"2\n"})
    two = spec_identity(SPEC_COMMANDS, {"b.txt": b"2\n", "a.txt": b"1\n"})
    assert one == two


def test_the_identity_differs_when_the_commands_order_differs():
    reordered = (SPEC_COMMANDS[0], ("make", "deps"))
    other = (("make", "deps"), SPEC_COMMANDS[0])
    assert spec_identity(reordered, SPEC_FILES) != spec_identity(other, SPEC_FILES)


# ------------------------------------------------------- the packed archive


def test_a_packed_archive_reads_back_its_identity(tmp_path):
    data = _archive(tmp_path, symlink="bin/python3")
    assert archive_manifest(data).identity == IDENTITY


def test_the_packed_archive_is_one_top_level_directory(tmp_path):
    with tarfile.open(fileobj=io.BytesIO(_archive(tmp_path))) as tf:
        names = tf.getnames()
    assert names
    assert all(
        name == TOOLCHAIN_DIR or name.startswith(TOOLCHAIN_DIR + "/") for name in names
    )


def test_the_packed_archive_carries_the_payload_and_the_manifest(tmp_path):
    data = _archive(tmp_path, symlink="bin/python3")
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        manifest = json.load(tf.extractfile(f"{TOOLCHAIN_DIR}/manifest.json"))
        payload = tf.extractfile(f"{TOOLCHAIN_DIR}/bin/pytest").read()
        link = tf.getmember(f"{TOOLCHAIN_DIR}/bin/python3")
    assert manifest == {
        "format": 1,
        "spec_sha256": IDENTITY,
        "base_interpreter": "/usr/bin/python3",
        "venv_path": manifest["venv_path"],
    }
    assert manifest["venv_path"].startswith("/")
    assert payload == b"#!/bin/sh\n"
    assert link.issym() and link.linkname == "/usr/bin/python3"


def test_the_archive_file_name_carries_the_identity():
    name = archive_file_name(IDENTITY)
    assert name.startswith("atlas-toolchain-")
    assert IDENTITY[:12] in name
    assert name.endswith(".tar.gz")


def test_a_path_over_the_ustar_bound_still_packs_and_parses(tmp_path):
    """A venv tree can carry paths longer than the ustar header's
    255-character ceiling; the packer must not fail on one, and the parse
    must read the same name back."""
    long_name = "/".join(
        ["site-packages", *(f"directory-{n:02d}" for n in range(40)), "module.py"]
    )
    tree = _tree(tmp_path, {long_name: b"x\n"})
    data = pack_archive(tree, IDENTITY, base_interpreter="/usr/bin/python3")
    assert archive_manifest(data).identity == IDENTITY
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        assert f"{TOOLCHAIN_DIR}/{long_name}" in tf.getnames()


# -------------------------------------------------------- the boundary parse


def test_an_unreadable_archive_is_refused():
    with pytest.raises(BoundaryError, match="not a readable toolchain archive"):
        archive_manifest(b"not a tarball at all")


def test_a_truncated_archive_is_refused(tmp_path):
    data = _archive(tmp_path)
    with pytest.raises(BoundaryError, match="not a readable toolchain archive"):
        archive_manifest(data[: len(data) // 2])


def test_an_archive_over_the_byte_cap_is_refused(tmp_path):
    tree = _tree(tmp_path, {"big.bin": b"\0" * 1024})
    data = pack_archive(tree, IDENTITY, base_interpreter="/usr/bin/python3")
    with pytest.raises(BoundaryError, match="over the"):
        archive_manifest(data, max_bytes=16)


def test_an_archive_unpacking_past_its_limits_is_refused(tmp_path):
    tree = _tree(tmp_path, {"big.bin": b"\0" * 1024})
    data = pack_archive(tree, IDENTITY, base_interpreter="/usr/bin/python3")
    with pytest.raises(BoundaryError, match="over"):
        archive_manifest(data, limits=UnpackLimits(max_bytes=16))


def test_an_archive_without_the_manifest_is_refused(tmp_path):
    tree = _tree(tmp_path, {"bin/pytest": b"#!/bin/sh\n"})
    data = pack_archive(
        tree, IDENTITY, manifest=False, base_interpreter="/usr/bin/python3"
    )
    with pytest.raises(BoundaryError, match="manifest"):
        archive_manifest(data)


def test_a_manifest_of_an_unknown_format_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    (tree / "manifest.json").write_text(
        json.dumps({"format": 99, "spec_sha256": IDENTITY})
    )
    with pytest.raises(BoundaryError, match="format"):
        archive_manifest(
            pack_archive(
                tree, IDENTITY, manifest=False, base_interpreter="/usr/bin/python3"
            )
        )


def test_a_manifest_whose_identity_is_not_hex_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    (tree / "manifest.json").write_text(
        json.dumps({"format": 1, "spec_sha256": "nothex"})
    )
    with pytest.raises(BoundaryError, match="identity"):
        archive_manifest(
            pack_archive(
                tree, IDENTITY, manifest=False, base_interpreter="/usr/bin/python3"
            )
        )


def test_an_archive_whose_members_escape_the_top_directory_is_refused(tmp_path):
    tree = _tree(tmp_path, {"bin/pytest": b"#!/bin/sh\n"})
    data = pack_archive(
        tree, IDENTITY, manifest=False, base_interpreter="/usr/bin/python3"
    )
    # Rebuild the same tar with one member outside the top directory: the
    # extract's `--strip-components=1` would land such a member wherever
    # the controller's extract root points, so the parse refuses it.
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo("escaped.txt")
        payload = b"outside"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
        with tarfile.open(fileobj=io.BytesIO(data)) as original:
            for member in original.getmembers():
                if member.name == f"{TOOLCHAIN_DIR}/manifest.json":
                    continue
                tf.addfile(member, original.extractfile(member))
    with pytest.raises(BoundaryError, match="top-level"):
        archive_manifest(buf.getvalue())


# ----------------------------------------------------------- the decision


def test_no_configured_archive_and_a_spec_is_todays_setup_path():
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, None)
    assert decision.outcome == FALLBACK
    assert decision.archive is None
    assert decision.note == ""


def test_no_configured_archive_and_no_spec_is_the_ordinary_runner():
    assert decide_toolchain((), {}, None) == ToolchainDecision(NONE, None, "")


def test_a_matching_archive_is_taken(tmp_path):
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, _archive(tmp_path))
    assert decision.outcome == BAKED
    assert decision.archive is not None
    assert decision.archive.identity == IDENTITY
    assert decision.archive.data
    assert decision.note == ""


def test_the_baked_archive_carries_its_file_name(tmp_path):
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, _archive(tmp_path))
    assert decision.archive is not None
    assert decision.archive.name == archive_file_name(IDENTITY)


def test_the_baked_archive_carries_the_interpreter_contract(tmp_path):
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, _archive(tmp_path))
    assert decision.archive is not None
    assert decision.archive.base_interpreter == "/usr/bin/python3"
    assert decision.archive.venv_path.startswith("/")


def test_a_stale_archive_falls_back_and_names_both_identities(tmp_path):
    stale = spec_identity(SPEC_COMMANDS, {"requirements.txt": b"pytest==7.0.0\n"})
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, _archive(tmp_path, stale))
    assert decision.outcome == FALLBACK
    assert decision.archive is None
    assert stale in decision.note
    assert IDENTITY in decision.note
    assert "setup phase" in decision.note


def test_a_corrupt_archive_falls_back_with_a_named_note():
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, b"garbage")
    assert decision.outcome == FALLBACK
    assert decision.archive is None
    assert decision.note


def test_a_configured_archive_without_a_spec_is_nothing_to_provision():
    """The routine's round-1 Minor: an archive configured against a repo
    that declares no setup spec has nothing to fall back to -- there is no
    setup phase to run -- so the outcome is `none`, the ordinary runner,
    with the note that still says why the archive was ignored."""
    decision = decide_toolchain((), {}, b"whatever")
    assert decision.outcome == NONE
    assert decision.archive is None
    assert "no setup spec" in decision.note


def test_the_fallback_note_names_no_archive_content():
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, b"secret-ish archive bytes")
    assert "secret-ish archive bytes" not in decision.note


def test_the_boundary_shape_round_trips():
    manifest = ArchiveManifest(IDENTITY, "/usr/bin/python3", "/bake/atlas-toolchain")
    assert manifest.identity == IDENTITY


# ------------------------------------------- symlinks, modes, identity edges


def test_a_directory_symlink_is_packed_as_a_symlink(tmp_path):
    """A venv's `lib64 -> lib` must survive the pack as a symlink: the
    directory check follows links, so the symlink test comes first."""
    tree = _tree(tmp_path, {"lib/real.py": b"x\n"})
    (tree / "lib64").symlink_to("lib")
    data = pack_archive(tree, IDENTITY, base_interpreter="/usr/bin/python3")
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        member = tf.getmember(f"{TOOLCHAIN_DIR}/lib64")
    assert member.issym()
    assert member.linkname == "lib"


def test_a_relative_link_target_escaping_the_top_directory_is_refused_at_pack(
    tmp_path,
):
    tree = _tree(tmp_path, {"lib/real.py": b"x\n"})
    (tree / "escape").symlink_to("../../etc")
    with pytest.raises(BoundaryError, match="escapes"):
        pack_archive(tree, IDENTITY, base_interpreter="/usr/bin/python3")


def test_the_boundary_refuses_an_escaping_relative_link_target(tmp_path):
    """The boundary holds the same rule the pack does, on its own read of
    the tar: a relative link target that resolves outside the top-level
    directory would unpack pointing outside the extract root."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
        _dir = tarfile.TarInfo(TOOLCHAIN_DIR)
        _dir.type = tarfile.DIRTYPE
        tf.addfile(_dir)
        info = tarfile.TarInfo(MANIFEST_MEMBER)
        info.size = len(
            manifest_bytes := json.dumps(
                {"format": TOOLCHAIN_FORMAT, "spec_sha256": IDENTITY}
            ).encode("utf-8")
        )
        tf.addfile(info, io.BytesIO(manifest_bytes))
        escape = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/escape")
        escape.type = tarfile.SYMTYPE
        escape.linkname = "../outside"
        tf.addfile(escape)
    with pytest.raises(BoundaryError, match="escapes"):
        archive_manifest(buf.getvalue())


def test_an_absolute_link_target_is_carried(tmp_path):
    """The venv's own shape: `bin/python3 -> <base interpreter>` is an
    absolute link, and it is the bake's recorded contract, not an
    escape -- a relative target is what could unpack outside the root."""
    data = _archive(tmp_path, symlink="bin/python3")
    assert archive_manifest(data).identity == IDENTITY


def test_an_executable_file_keeps_its_mode(tmp_path):
    tree = _tree(tmp_path, {"bin/pytest": b"#!/bin/sh\n"})
    (tree / "bin" / "pytest").chmod(0o755)
    with tarfile.open(
        fileobj=io.BytesIO(
            pack_archive(tree, IDENTITY, base_interpreter="/usr/bin/python3")
        )
    ) as tf:
        assert tf.getmember(f"{TOOLCHAIN_DIR}/bin/pytest").mode & 0o111


def test_the_identity_distinguishes_a_joined_token_from_a_split_one():
    one = spec_identity((("a b",),), {})
    two = spec_identity((("a", "b"),), {})
    assert one != two


def test_a_manifest_of_the_right_length_but_not_hex_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    (tree / "manifest.json").write_text(
        json.dumps({"format": 1, "spec_sha256": "g" * 64})
    )
    with pytest.raises(BoundaryError, match="identity"):
        archive_manifest(
            pack_archive(
                tree, IDENTITY, manifest=False, base_interpreter="/usr/bin/python3"
            )
        )


def test_an_over_bound_manifest_is_refused(tmp_path):
    tree = _tree(
        tmp_path,
        {
            "manifest.json": b'{"format":1,"x":"'
            + b"y" * (MANIFEST_MAX_BYTES + 1)
            + b'"}'
        },
    )
    with pytest.raises(BoundaryError, match="read bound"):
        archive_manifest(
            pack_archive(
                tree, IDENTITY, manifest=False, base_interpreter="/usr/bin/python3"
            )
        )


def test_a_manifest_member_that_is_a_dangling_link_is_a_refusal(tmp_path):
    """The tarfile phase's own failures convert at the boundary: a
    manifest member that is a link to a member the archive does not carry
    makes the reader raise past the walk's agreement -- and that must be
    a refusal decide_toolchain can fall back on, never a crash. The
    archive is properly shaped -- every parent directory an entry before
    what it holds -- so the strict walk passes it and the refusal comes
    from the tarfile phase the conversion owns, not from `measure`."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
        _dir = tarfile.TarInfo(TOOLCHAIN_DIR)
        _dir.type = tarfile.DIRTYPE
        tf.addfile(_dir)
        _bin = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/bin")
        _bin.type = tarfile.DIRTYPE
        tf.addfile(_bin)
        info = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/bin/pytest")
        info.size = len(b"#!/bin/sh\n")
        tf.addfile(info, io.BytesIO(b"#!/bin/sh\n"))
        link = tarfile.TarInfo(MANIFEST_MEMBER)
        link.type = tarfile.SYMTYPE
        link.linkname = "nowhere"
        tf.addfile(link)
    with pytest.raises(BoundaryError, match="not a readable toolchain archive"):
        archive_manifest(buf.getvalue())


# ------------------------------------------------- the bake-contract fields


def test_an_archive_without_the_bake_contract_fields_is_refused(tmp_path):
    """The manifest records what the payload's interpreter depends on:
    the base interpreter the venv was built from, and the bake path the
    venv tree lived at. Neither is optional -- an archive that cannot say
    what its python stands on is refused, not guessed about."""
    tree = _tree(tmp_path, {})
    data = pack_archive(tree, IDENTITY, base_interpreter=None)
    with pytest.raises(BoundaryError, match="base_interpreter"):
        archive_manifest(data)


def test_a_non_absolute_base_interpreter_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    data = pack_archive(tree, IDENTITY, base_interpreter="relative/python3")
    with pytest.raises(BoundaryError, match="base_interpreter"):
        archive_manifest(data)


def test_a_non_absolute_venv_path_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    data = pack_archive(
        tree, IDENTITY, base_interpreter="/usr/bin/python3", venv_path="atlas-toolchain"
    )
    with pytest.raises(BoundaryError, match="venv_path"):
        archive_manifest(data)


def test_the_bake_contract_fields_read_back(tmp_path):
    tree = _tree(tmp_path, {})
    data = pack_archive(
        tree,
        IDENTITY,
        base_interpreter="/usr/bin/python3.12",
        venv_path="/bake/atlas-toolchain",
    )
    manifest = archive_manifest(data)
    assert manifest.base_interpreter == "/usr/bin/python3.12"
    assert manifest.venv_path == "/bake/atlas-toolchain"


def test_a_hardlink_target_escaping_the_top_directory_is_refused(tmp_path):
    """The escape rule covers hardlinks too: GNU tar strips a leading
    slash from a hardlink's target and treats it as relative, so an
    absolute-looking target is checked the way that stripped form is
    read -- and a target carrying `..` would point outside the extract
    root, which the boundary refuses."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
        _dir = tarfile.TarInfo(TOOLCHAIN_DIR)
        _dir.type = tarfile.DIRTYPE
        tf.addfile(_dir)
        info = tarfile.TarInfo(MANIFEST_MEMBER)
        info.size = len(
            manifest_bytes := json.dumps(
                {
                    "format": 1,
                    "spec_sha256": IDENTITY,
                    "base_interpreter": "/usr/bin/python3",
                    "venv_path": "/bake/atlas-toolchain",
                }
            ).encode("utf-8")
        )
        tf.addfile(info, io.BytesIO(manifest_bytes))
        link = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/hardlink")
        link.type = tarfile.LNKTYPE
        link.linkname = "../../outside/file"
        tf.addfile(link)
    with pytest.raises(BoundaryError, match="escapes"):
        archive_manifest(buf.getvalue())


def test_a_hardlink_target_is_read_in_the_member_name_namespace(tmp_path):
    """A tar hardlink's target lives in the member-name namespace --
    relative to the archive root, the same names member.name uses -- not
    relative to the link's own directory the way a symlink target is.
    The forms that tell the two models apart: a root-relative escape
    reads as inside the top directory under the joined model, and a
    target outside the top directory reads as within it."""
    for target in (
        "atlas-toolchain/../../x",
        "etc/passwd",
        "/etc/passwd",
    ):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
            _dir = tarfile.TarInfo(TOOLCHAIN_DIR)
            _dir.type = tarfile.DIRTYPE
            tf.addfile(_dir)
            info = tarfile.TarInfo(MANIFEST_MEMBER)
            info.size = len(
                manifest_bytes := json.dumps(
                    {
                        "format": 1,
                        "spec_sha256": IDENTITY,
                        "base_interpreter": "/usr/bin/python3",
                        "venv_path": "/bake/atlas-toolchain",
                    }
                ).encode("utf-8")
            )
            tf.addfile(info, io.BytesIO(manifest_bytes))
            link = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/hardlink")
            link.type = tarfile.LNKTYPE
            link.linkname = target
            tf.addfile(link)
        with pytest.raises(BoundaryError, match="escapes"):
            archive_manifest(buf.getvalue()), target


def test_a_hardlink_to_a_member_of_the_top_directory_is_carried(tmp_path):
    """The allowance the refusal exists around: a hardlink whose target
    names a member of the top directory is the form a venv tree can
    legitimately carry."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.PAX_FORMAT) as tf:
        _dir = tarfile.TarInfo(TOOLCHAIN_DIR)
        _dir.type = tarfile.DIRTYPE
        tf.addfile(_dir)
        _bin = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/bin")
        _bin.type = tarfile.DIRTYPE
        tf.addfile(_bin)
        info = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/bin/pytest")
        info.size = len(b"#!/bin/sh\n")
        tf.addfile(info, io.BytesIO(b"#!/bin/sh\n"))
        manifest = tarfile.TarInfo(MANIFEST_MEMBER)
        manifest.size = len(
            manifest_bytes := json.dumps(
                {
                    "format": 1,
                    "spec_sha256": IDENTITY,
                    "base_interpreter": "/usr/bin/python3",
                    "venv_path": "/bake/atlas-toolchain",
                }
            ).encode("utf-8")
        )
        tf.addfile(manifest, io.BytesIO(manifest_bytes))
        link = tarfile.TarInfo(f"{TOOLCHAIN_DIR}/bin/pytest2")
        link.type = tarfile.LNKTYPE
        link.linkname = f"{TOOLCHAIN_DIR}/bin/pytest"
        tf.addfile(link)
    assert archive_manifest(buf.getvalue()).identity == IDENTITY
