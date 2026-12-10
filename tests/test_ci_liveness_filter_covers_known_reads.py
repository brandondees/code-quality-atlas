# SPDX-License-Identifier: MIT
# tests/test_ci_liveness_filter_covers_known_reads.py
"""The `liveness` path filter in .github/workflows/ci.yml decides whether
a pull request runs the parity-key liveness check. A path dropped from it
is a silent skip: a pull request touching only that path runs no liveness
check under a green gate. Before this test, deleting the
`atlas_reviewer/__init__.py` line passed the whole suite (issue #872).

This is a maintained inventory in the shape of
`tests/test_ci_python_filter_covers_known_reads.py`, not a guard derived
from the import graph: every path the filter's own comment in ci.yml
names as able to change the check's result must still be listed. It is
deliberately not derived from imports. `atlas_reviewer/parity_key.py`
imports `atlas_reviewer.eval_harness`, which the filter does not list,
and the filter's comment leaves the rest of `atlas_reviewer/**` out on
purpose; a derived guard would fail on that choice instead of pinning
it. Widening or narrowing the filter means editing `_KNOWN_READS` in the
same change."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"

_KNOWN_READS = (
    "atlas_reviewer/fixtures/parity-key/**",  # the key records
    "atlas_reviewer/liveness/**",  # the liveness tests and shard selector
    "atlas_reviewer/parity_key.py",  # the loader that parses the records
    "atlas_reviewer/__init__.py",  # the package init in the loader's import chain
    "conftest.py",  # anchors pytest's rootdir for every suite invocation
    "pyproject.toml",  # a pytest ini table here would change collection
    "requirements.in",  # the dependency set the anchor suites run under
    "requirements.txt",
    ".github/workflows/ci.yml",  # decides how the check is invoked
)


def _filters() -> dict:
    """The `changes` job's dorny/paths-filter filter map, parsed out of
    the step's embedded YAML string."""
    ci = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    steps = ci["jobs"]["changes"]["steps"]
    step = next(s for s in steps if "dorny/paths-filter" in str(s.get("uses", "")))
    return yaml.safe_load(step["with"]["filters"])


def test_the_liveness_filter_lists_every_known_read():
    """Each inventoried path is an entry of the `liveness` filter,
    compared as the literal filter string. Deleting any one of the nine
    lines from ci.yml fails here and names the missing path."""
    listed = _filters()["liveness"]
    missing = [path for path in _KNOWN_READS if path not in listed]
    assert not missing, (
        f"ci.yml's `liveness` path filter no longer lists {missing}: a "
        "pull request touching only such a path would skip the parity-key "
        "liveness check under a green gate. Restore the entry, or remove "
        "it from _KNOWN_READS in the same change if the narrowing is "
        "intended."
    )
