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
    NONE,
    TOOLCHAIN_DIR,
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
    return pack_archive(tree, identity)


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
    assert manifest == {"format": 1, "spec_sha256": IDENTITY}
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
    data = pack_archive(tree, IDENTITY)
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
    data = pack_archive(tree, IDENTITY)
    with pytest.raises(BoundaryError, match="over the"):
        archive_manifest(data, max_bytes=16)


def test_an_archive_unpacking_past_its_limits_is_refused(tmp_path):
    tree = _tree(tmp_path, {"big.bin": b"\0" * 1024})
    data = pack_archive(tree, IDENTITY)
    with pytest.raises(BoundaryError, match="over"):
        archive_manifest(data, limits=UnpackLimits(max_bytes=16))


def test_an_archive_without_the_manifest_is_refused(tmp_path):
    tree = _tree(tmp_path, {"bin/pytest": b"#!/bin/sh\n"})
    data = pack_archive(tree, IDENTITY, manifest=False)
    with pytest.raises(BoundaryError, match="manifest"):
        archive_manifest(data)


def test_a_manifest_of_an_unknown_format_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    (tree / "manifest.json").write_text(
        json.dumps({"format": 99, "spec_sha256": IDENTITY})
    )
    with pytest.raises(BoundaryError, match="format"):
        archive_manifest(pack_archive(tree, IDENTITY, manifest=False))


def test_a_manifest_whose_identity_is_not_hex_is_refused(tmp_path):
    tree = _tree(tmp_path, {})
    (tree / "manifest.json").write_text(
        json.dumps({"format": 1, "spec_sha256": "nothex"})
    )
    with pytest.raises(BoundaryError, match="identity"):
        archive_manifest(pack_archive(tree, IDENTITY, manifest=False))


def test_an_archive_whose_members_escape_the_top_directory_is_refused(tmp_path):
    tree = _tree(tmp_path, {"bin/pytest": b"#!/bin/sh\n"})
    data = pack_archive(tree, IDENTITY, manifest=False)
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


def test_a_configured_archive_without_a_spec_falls_back_to_no_setup():
    decision = decide_toolchain((), {}, b"whatever")
    assert decision.outcome == FALLBACK
    assert "no setup spec" in decision.note


def test_the_fallback_note_names_no_archive_content():
    decision = decide_toolchain(SPEC_COMMANDS, SPEC_FILES, b"secret-ish archive bytes")
    assert "secret-ish archive bytes" not in decision.note


def test_the_boundary_shape_round_trips():
    manifest = ArchiveManifest(IDENTITY)
    assert manifest.identity == IDENTITY
