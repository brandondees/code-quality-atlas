# SPDX-License-Identifier: MIT
"""One list says which settings are credentials, and every scrubber reads it
(#1389). A script asked each of the four older lists for a value per
variable: the token that starts worker Machines was in none, and the poster
lacked the store key, the database address and the installation token."""

from __future__ import annotations

import json
import re

import pytest

from atlas_reviewer import cli, service_run
from atlas_reviewer.credentials import CREDENTIAL_NAMES, secret_values
from atlas_reviewer.service import ServiceConfig, _service_secrets
from atlas_reviewer.service_post import publisher_from_env
from atlas_reviewer.tests.helpers import FakeClock
from atlas_reviewer.tests.test_child_env_settings import _names_in_package

_LOOKS_SECRET = re.compile(r"(?:KEY|KEYS|TOKEN|SECRET|HEADERS)$")
_NOT_SECRET: dict[str, str] = {}
"""A name that looks like a credential's and is not one, with the reason."""


def _value(name: str) -> str:
    return f"value-of-{name.lower()}"


_ENV = {name: _value(name) for name in CREDENTIAL_NAMES} | {
    "ATLAS_GITHUB_APP_ID": "1",
    "ATLAS_GITHUB_INSTALLATION_ID": "7",
    "ATLAS_GITHUB_APP_SLUG": "atlas",
}


def test_every_name_that_looks_like_a_credential_is_listed():
    undecided = {
        name: sorted(files)
        for name, files in _names_in_package().items()
        if _LOOKS_SECRET.search(name)
        and name not in CREDENTIAL_NAMES
        and name not in _NOT_SECRET
    }
    assert not undecided, (
        "These names look like credentials and no scrubber knows them; add them "
        f"to credentials.CREDENTIAL_NAMES, or here with a reason: {undecided}"
    )


def test_no_other_module_keeps_a_scrub_list():
    """The child's allowlist says what is passed on, not what is scrubbed, but
    a credential named there must be in the list."""
    named = {n for n in service_run._CHILD_SECRETS if _LOOKS_SECRET.search(n)}
    assert named <= set(CREDENTIAL_NAMES)


@pytest.mark.parametrize("name", CREDENTIAL_NAMES)
def test_every_scrubber_removes_every_credential(name, tmp_path):
    text = f"the call failed: {_value(name)} was refused"
    held = _service_secrets(ServiceConfig("s" * 16, frozenset({"o/r"})), _ENV)
    assert _value(name) in held
    assert _value(name) not in cli._Credentials(_ENV).scrub(text)
    poster = publisher_from_env(
        _ENV, frozenset({"o/r"}), tmp_path, transport=None, clock=FakeClock()
    )
    assert _value(name) not in poster._scrub(text)


def test_the_poster_offers_its_diff_read_token_to_the_service_log(tmp_path):
    """`credential_secrets` promises every token that the poster minted, and
    left out the one it reads the diff with."""
    poster = publisher_from_env(
        _ENV, frozenset({"o/r"}), tmp_path, transport=None, clock=FakeClock()
    )
    poster._diff_tokens._minted = ["ghs_diff_read_token"]
    assert "ghs_diff_read_token" in poster.credential_secrets()


def test_the_values_code_takes_out_of_a_credential_are_scrubbed_too():
    env = {
        "ATLAS_GITHUB_APP_PRIVATE_KEY": "-----BEGIN KEY-----\\nabc\\n-----END KEY-----",
        "ATLAS_OPENROUTER_API_KEY": " sk-or-padded-key\n",
        "ATLAS_OTEL_HEADERS": "authorization=Bearer collector-token",
        "ATLAS_SELF_TEST_MODEL_KEYS": json.dumps([{"key": "sk-self-test-key"}]),
        "ATLAS_SPRITES_TOKEN": "short",
    }
    held = secret_values(env)
    assert "-----BEGIN KEY-----\nabc\n-----END KEY-----" in held
    for value in ("sk-or-padded-key", "collector-token", "sk-self-test-key"):
        assert value in held
    # A short value would blank out ordinary text.
    assert "short" not in held
    assert secret_values({"ATLAS_SELF_TEST_MODEL_KEYS": "not json"}) == ("not json",)
