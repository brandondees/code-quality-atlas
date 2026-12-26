"""Every `ATLAS_*` name the reviewer reads either reaches the service's
review child or is withheld with a reason (D1323).

`child_env` passes only `_CHILD_ALLOWED`. A new setting that the review
reads but that is missing there is stripped without a word, so setting it
on the service does nothing. This test makes each new name a decision."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from atlas_reviewer import service_run

PACKAGE = Path(service_run.__file__).parent
NAME = re.compile(r"ATLAS_[A-Z0-9_]+")


def _names_in_package() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        rel = path.relative_to(PACKAGE)
        if rel.parts[0] in {"tests", "fixtures"}:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and NAME.fullmatch(node.value)
            ):
                found.setdefault(node.value, set()).add(str(rel))
    return found


def test_every_setting_reaches_the_child_or_is_withheld_with_a_reason() -> None:
    names = _names_in_package()
    undecided = {
        name: sorted(files)
        for name, files in names.items()
        if name not in service_run._CHILD_ALLOWED
        and name not in service_run.CHILD_WITHHELD
    }
    assert not undecided, (
        "These ATLAS_* names are read but neither passed to the review child "
        "(service_run._CHILD_ALLOWED) nor withheld with a reason "
        f"(service_run.CHILD_WITHHELD): {undecided}"
    )


def test_a_name_is_not_both_passed_and_withheld() -> None:
    both = set(service_run._CHILD_ALLOWED) & set(service_run.CHILD_WITHHELD)
    assert not both


def test_a_passed_name_is_the_machines_a_secret_or_a_setting() -> None:
    """A worker is sent the settings alone (#1473), so each passed name says
    which of the three it is, and one named like a credential is a secret."""
    groups = (
        service_run._CHILD_MACHINE,
        service_run._CHILD_SECRETS,
        service_run.CHILD_SETTINGS,
    )
    assert frozenset().union(*groups) == service_run._CHILD_ALLOWED
    assert sum(map(len, groups)) == len(service_run._CHILD_ALLOWED)
    secret = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|HEADERS?|CREDENTIALS?)$")
    assert not [name for name in service_run.CHILD_SETTINGS if secret.search(name)]


def test_every_withheld_name_is_still_read_somewhere() -> None:
    stale = set(service_run.CHILD_WITHHELD) - set(_names_in_package())
    assert not stale, f"withheld but no longer read; drop them: {sorted(stale)}"


def test_every_withheld_name_has_a_reason() -> None:
    assert all(reason.strip() for reason in service_run.CHILD_WITHHELD.values())


def test_the_settings_this_change_adds_reach_the_child() -> None:
    env = {
        "ATLAS_DOC_CLAIMS_PASS_BYTES": "1",
        "ATLAS_MERGE_TOOL_TURNS": "1",
        "ATLAS_TOUCH_MAP": "1",
        "ATLAS_TOOLCHAIN_ARCHIVE": "/x",
        "ATLAS_SPRITES_RUNNING_LIMIT": "1",
        "ATLAS_SPRITES_HEADROOM": "1",
        "ATLAS_SWEEP_ORDER_MODEL": "m",
    }
    out = service_run.child_env(env)
    assert {k: out.get(k) for k in env if k != "ATLAS_SWEEP_ORDER_MODEL"} == {
        k: v for k, v in env.items() if k != "ATLAS_SWEEP_ORDER_MODEL"
    }
    assert "ATLAS_SWEEP_ORDER_MODEL" not in out
