# SPDX-License-Identifier: MIT
"""The AACR-Bench annotations dataset, fetched at eval time.

The dataset is not vendored: `fetch_dataset` downloads one version's
annotation file into a scratch directory the operator names, with the
dataset's own `LICENSE` and `README.md` kept alongside, and refuses to
touch a directory that already holds the file -- a re-run re-fetches
into a fresh directory instead of mixing revisions. The three files are
all downloaded before any is written, so a fetch that fails partway
leaves nothing behind for the overwrite refusal to lock. The network
read happens only here, through the `DatasetReader` port; the tests
drive a fake reader and never touch the network, and the shipped reader
is a plain HTTPS GET of the pinned revision's resolve URL.

The shipped reader follows the redirects the resolve endpoints serve
(the annotation file answers from the dataset CDN), and refuses to
follow a redirect anywhere off the dataset's own hosts, so a redirected
fetch cannot be walked to a different origin.

The scratch directory is the report's provenance: the report names the
dataset version and the revision it was read at, so a score is tied to
the exact data it was computed from.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

from atlas_reviewer.eval_harness import EvalFormatError
from atlas_reviewer.http import safe_url

REPO_ID = "Alibaba-Aone/aacr-bench"
REVISION = "86705ac25e4da6d8fdf178ef12c07bf28de3f491"
VERSIONS = ("v1", "v2")
_DATA_FILE = "data/{version}/dataset.json"
_KEEP_ALONGSIDE = ("LICENSE", "README.md")
_REVISION_FILE = "REVISION"
_ALLOWED_HOST_SUFFIXES = ("huggingface.co", "hf.co")


class DatasetReader(Protocol):
    """The one network shape the fetch needs: bytes at a URL."""

    def get(self, url: str) -> bytes: ...


class UrlReader:
    """The shipped reader: one HTTPS GET per file, the body returned
    verbatim. Redirects are followed only within the dataset's own
    hosts (the resolve endpoints answer from the CDN); a redirect to
    any other host is refused, not followed."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(_PinnedRedirects)

    def get(self, url: str) -> bytes:
        if not _allowed(url):
            raise EvalFormatError(
                "the dataset fetch was pointed off the dataset's own "
                f"hosts: {safe_url(url)}"
            )
        with self._opener.open(url, timeout=120) as response:
            return response.read()


def _allowed(url: str) -> bool:
    """Whether the URL may be read: https on the dataset's own hosts.
    The suffix match is on a whole label boundary, so a lookalike host
    that merely ends in the dataset's name is not read."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(
        host == suffix or host.endswith(f".{suffix}")
        for suffix in _ALLOWED_HOST_SUFFIXES
    )


class _PinnedRedirects(urllib.request.HTTPRedirectHandler):
    """The redirect handler that keeps a redirected fetch on the
    dataset's own hosts: a location off them raises instead of
    following."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: object,
        headers: object,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not _allowed(newurl):
            raise EvalFormatError(
                "the dataset fetch was redirected off the dataset's own "
                f"hosts: {safe_url(newurl)}"
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)  # type: ignore[arg-type]


def resolve_url(version: str, name: str) -> str:
    """The pinned revision's URL for one dataset file."""
    if version not in VERSIONS:
        raise EvalFormatError(f"version must be one of {VERSIONS}, not {version}")
    return f"https://huggingface.co/datasets/{REPO_ID}/resolve/{REVISION}/{name}"


def fetch_dataset(
    version: str, dest: Path, reader: DatasetReader | None = None
) -> Path:
    """The version's annotation file in ``dest``, license and card kept
    beside it. The remote layout is the dataset repository's
    (``data/<version>/dataset.json``); the local copy lands as
    ``dest/<version>.json`` -- the name the row loader reads, whose
    version comes from the file's stem -- so a fetched scratch directory
    is a rows directory the scorer takes as is. ``dest`` must not
    already hold this version's annotation file: the invariant is per
    version, not per directory -- ``v1.json`` and ``v2.json`` can
    coexist in one scratch directory, and a second fetch of a version
    that is already there reuses it only through the caller's own
    decision to reuse the directory's file. The directory has one revision
    marker, so a version fetched at another revision than today's pin, or
    with no marker, refuses the fetch: it would be reported at the pin too.
    All three files are
    downloaded, and the annotation file parsed, before any is written,
    so a fetch that fails partway leaves the directory untouched rather
    than half-complete."""
    path = dest / f"{version}.json"
    if path.is_file():
        raise EvalFormatError(
            f"{path} already holds {version}; use a fresh scratch directory "
            "or score the file that is there"
        )
    _check_destination(dest)
    getter = reader if reader is not None else UrlReader()
    payload = _download(getter, resolve_url(version, _data_name(version)))
    try:
        json.loads(payload.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EvalFormatError(
            f"the {version} annotation file is not JSON: {exc}"
        ) from exc
    alongside = {
        name: _download(getter, resolve_url(version, name)) for name in _KEEP_ALONGSIDE
    }
    # The companions and the revision marker are written first, and the
    # annotation last: the annotation file is the one the overwrite
    # refusal keys on -- the published artifact -- so a failed companion
    # write leaves nothing published for the refusal to lock, and the
    # directory can simply be re-fetched. A failed write is a named
    # error, and leaves nothing published: the annotation goes out
    # last, after the companions and the marker.
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for name, body in alongside.items():
            (dest / name).write_bytes(body)
        (dest / _REVISION_FILE).write_text(f"{REVISION}\n", encoding="utf-8")
        path.write_bytes(payload)
    except OSError as exc:
        raise EvalFormatError(
            f"the {version} annotation file could not be written to {dest}: {exc}"
        ) from exc
    return path


def _check_destination(dest: Path) -> None:
    """Refuse, before the download, a destination that cannot be a
    directory, or one whose rows the new marker would relabel."""
    existing = dest
    while not os.path.lexists(existing):
        existing = existing.parent
    if not existing.is_dir():
        raise EvalFormatError(f"{dest} cannot be a directory: {existing} is not one")
    held = [f"{name}.json" for name in VERSIONS if (dest / f"{name}.json").is_file()]
    if not held:
        return
    try:
        marked = (dest / _REVISION_FILE).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        marked = ""
    if marked != REVISION:
        raise EvalFormatError(
            f"{dest} holds {', '.join(held)} at revision {marked or 'unknown'}, and "
            f"this fetch is pinned to {REVISION}: use a fresh scratch directory"
        )


def supplied_revision(rows_dir: Path) -> str:
    """The revision the supplied rows were read at, for the report's
    ``dataset_revision``. A fetched scratch directory carries its
    fetch's pinned revision (the marker ``fetch_dataset`` writes beside
    the files). A rows directory with no marker file is the checked-in
    fixture slice, whose README carries the pin -- reported as that,
    never as a fetched revision the directory cannot name. A marker
    file that is empty or holds only whitespace raises
    ``EvalFormatError`` naming the file: it says the directory was
    fetched and names no revision, so neither answer is known to be
    true of the rows."""
    marker = rows_dir / _REVISION_FILE
    if marker.is_file():
        revision = marker.read_text(encoding="utf-8").strip()
        if not revision:
            raise EvalFormatError(
                f"{marker} is empty: a fetched rows directory names its "
                "revision there; re-fetch into a fresh scratch directory, "
                "or remove the file if these rows are the checked-in "
                "fixture slice"
            )
        return revision
    return "the checked-in fixture slice (atlas_reviewer/fixtures/aacr/README.md carries the pin)"


def _data_name(version: str) -> str:
    return _DATA_FILE.format(version=version)


def _download(getter: DatasetReader, url: str) -> bytes:
    try:
        return getter.get(url)
    except EvalFormatError:
        raise
    except Exception as exc:
        raise EvalFormatError(
            f"the dataset fetch failed for {safe_url(url)}: {exc}"
        ) from exc
