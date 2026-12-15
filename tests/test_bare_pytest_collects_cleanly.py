"""A bare `pytest` over the whole tree must collect without errors.

The reviewer's staged `mutate` tool probes collection over the whole tree
before it runs a mutant, and reports the tool unavailable when the probe
errors. The checked-in fixture trees hold recorded repositories' own tests,
which do not import here, so `norecursedirs` must keep them out.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_a_bare_pytest_collects_the_tree_with_no_errors():
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stdout[-800:]
    assert "fixtures/sample-pr-delta" not in done.stdout
