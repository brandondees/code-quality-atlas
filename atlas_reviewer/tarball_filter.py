# SPDX-License-Identifier: MIT
"""Strip unreviewable binary members from a source tarball before it
counts against the runner's upload cap (#1234).

`controller._run_tools` fetches a PR's whole-tree tarball straight from
GitHub's `/repos/{repo}/tarball/{sha}` endpoint -- every file at that SHA,
not just the changed ones. A repo that commits large binaries (#1234's
case: 47 PNG screenshots, ~20 MB) inflates that tarball by bytes no lens
or tool can read as source, and the review runner failed outright on it
(an opaque `runner-failed` with no findings) well under the configured
archive-size cap, before any model call ran. The fetch itself already
refuses a raw tarball over that cap (`github_api.get_tarball`'s own read
bound), so stripping can't rescue one of those -- it only shrinks what a
tarball that was already going to be fetched then has to upload, which
is exactly the reported case: the bytes were dead weight either way.
"""

from __future__ import annotations

import gzip
import io
import tarfile

from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.source_archive import DEFAULT_UNPACK, UnpackLimits, measure

# Extensions a reviewer cannot read as source text: image, video, audio,
# font, archive and compiled-binary formats. Kept to formats that are
# unambiguously non-source -- a lockfile, a database, or a text format
# like `.svg` stays in the tarball, since a tool or lens might still have
# a reason to read it.
_EXCLUDED_SUFFIXES = frozenset(
    (
        ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico",
        ".tiff", ".tif", ".heic", ".heif", ".avif",
        ".mp4", ".mov", ".avi", ".webm", ".mkv", ".flv",
        ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac",
        ".pdf",
        ".woff", ".woff2", ".ttf", ".otf", ".eot",
        ".zip", ".gz", ".tgz", ".tar", ".7z", ".rar", ".bz2", ".xz",
        ".exe", ".dll", ".so", ".dylib", ".class", ".jar", ".o", ".a",
        ".wasm", ".pyc",
    )
)  # fmt: skip


def strip_unreviewable_binaries(
    data: bytes, limits: UnpackLimits = DEFAULT_UNPACK
) -> bytes:
    """Repacks `data` (a gzip tar, as `github_api.get_tarball` returns)
    with every regular-file member whose name ends in an excluded suffix
    dropped. Directories, symlinks and every other member are kept
    as-is, in their original order, so the result still unpacks to the
    same tree minus the stripped files.

    Returns `data` unchanged if nothing was excluded, if it is not
    readable as a tar, or if `source_archive.measure` refuses the repacked
    bytes within `limits` -- the caller's own refusal checks read the
    original bytes next and report why."""
    try:
        with tarfile.open(
            fileobj=io.BytesIO(data), mode="r:gz", encoding="utf-8"
        ) as src:
            members = src.getmembers()
            kept = [m for m in members if not _is_excluded(m)]
            if len(kept) == len(members):
                return data
            out = io.BytesIO()
            # mtime=0: the gzip header otherwise stamps the current second,
            # so the same input repacked twice gave different bytes.
            # GNU format: a name goes out as the bytes it came in as, and a
            # long one as a GNU long name. The pax default would write
            # `git archive`'s global `comment` on every member, and mark a
            # name that is not UTF-8 with `hdrcharset`; `measure` refuses
            # both keys (#1466).
            with (
                gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz,
                tarfile.open(
                    fileobj=gz, mode="w", format=tarfile.GNU_FORMAT, encoding="utf-8"
                ) as dst,
            ):
                for member in kept:
                    extracted = src.extractfile(member) if member.isfile() else None
                    dst.addfile(member, extracted)
        stripped = out.getvalue()
        measure(stripped, limits)
    except (tarfile.TarError, OSError, EOFError, BoundaryError):
        return data
    return stripped


def _is_excluded(member: tarfile.TarInfo) -> bool:
    if not member.isfile():
        return False
    name = member.name.lower()
    return any(name.endswith(suffix) for suffix in _EXCLUDED_SUFFIXES)
