"""The lens loop's limits and model port stay below the loop (#1394).

Each module here is imported in a fresh interpreter, so the check covers
every import the module causes, not only the ones written in it.
"""

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "agentic_config",
        "call_facts",
        "lens_limits",
        "lens_model",
        "openrouter",
        "tenant_provider",
        "tool_model",
        "tracing",
        "verify_tools",
    ],
)
def test_importing_a_low_level_module_does_not_load_the_lens_loop(module):
    code = (
        f"import sys, atlas_reviewer.{module}\n"
        "print('atlas_reviewer.lens_loop' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "False"
