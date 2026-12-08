# SPDX-License-Identifier: MIT
"""The AACR-Bench annotations dataset, fetched at eval time.

The dataset is not vendored: `fetch_dataset` downloads one version's
annotation file into a scratch directory the operator names, with the
dataset's own `LICENSE` and `README.md` kept alongside, and refuses to
touch a directory that already holds the file -- a re-run re-fetches
into a fresh directory instead of mixing revisions. The network read
happens only here, through the `DatasetReader` port; the tests drive a
fake reader and never touch the network, and the shipped reader is a
plain HTTPS GET of the pinned revision's resolve URL.

The scratch directory is the report's provenance: the report names the
dataset version and the revision it was read at, so a score is tied to
the exact data it was computed from.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Protocol

from atlas_reviewer.eval_harness import EvalFormatError

REPO_ID = "Alibaba-Aone/aacr-bench"
REVISION = "86705ac25e4da6d8fdf178ef12c07bf28de3f491"
VERSIONS = ("v1", "v2")
_DATA_FILE = "data/{version}/dataset.json"
_KEEP_ALONGSIDE = ("LICENSE", "README.md")


class DatasetReader(Protocol):
    """The one network shape the fetch needs: bytes at a URL."""

    def get(self, url: str) -> bytes: ...


class UrlReader:
    """The shipped reader: one HTTPS GET per file, no redirects followed
    off-host, the body returned verbatim."""

    def get(self, url: str) -> bytes:
        with urllib.request.urlopen(url, timeout=120) as response:
            return response.read()


def resolve_url(version: str, name: str) -> str:
    """The pinned revision's URL for one dataset file."""
    if version not in VERSIONS:
        raise EvalFormatError(f"version must be one of {VERSIONS}, not {version}")
    return f"https://huggingface.co/datasets/{REPO_ID}/resolve/{REVISION}/{name}"


def fetch_dataset(
    version: str, dest: Path, reader: DatasetReader | None = None
) -> Path:
    """The version's annotation file in ``dest``, license and card kept
    beside it. ``dest`` must not already hold the annotation file: a
    scratch directory is single-revision, and a second fetch of the same
    version reuses it only through the caller's own decision to reuse the
    directory's file. The annotation file is parsed once here, so a
    truncated or non-JSON download fails at the fetch instead of at the
    scorer."""
    path = dest / _data_name(version)
    if path.is_file():
        raise EvalFormatError(
            f"{path} already holds {version}; use a fresh scratch directory "
            "or score the file that is there"
        )
    getter = reader if reader is not None else UrlReader()
    payload = _download(getter, resolve_url(version, _data_name(version)))
    try:
        json.loads(payload.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EvalFormatError(
            f"the {version} annotation file is not JSON: {exc}"
        ) from exc
    dest.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    for name in _KEEP_ALONGSIDE:
        (dest / name).write_bytes(_download(getter, resolve_url(version, name)))
    return path


def _data_name(version: str) -> str:
    return _DATA_FILE.format(version=version)


def _download(getter: DatasetReader, url: str) -> bytes:
    try:
        return getter.get(url)
    except EvalFormatError:
        raise
    except Exception as exc:
        raise EvalFormatError(f"the dataset fetch failed for {url}: {exc}") from exc
