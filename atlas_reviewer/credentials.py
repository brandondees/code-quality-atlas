# SPDX-License-Identifier: MIT
"""The one list of environment variables that hold a credential, for the
scrubbers (#1389).

The command line, the service log and the poster each kept a list of their
own, and a new credential was forgotten in one of them more than once. Each
of them now asks `secret_values` for every credential its environment holds.
The parent's environment and a review child's differ in what they hold
(`service_run.child_env`), so no list per process is needed: a name that is
not set yields nothing. A test fails when the package reads a name that looks
like a credential's and is not in `CREDENTIAL_NAMES`.

This is the last layer. It matters when an error text quotes a value; the
shapes of common tokens are `redact`'s own.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from atlas_reviewer.funding import funding_key_values
from atlas_reviewer.github_auth import normalize_pem_key
from atlas_reviewer.tracing import header_values

APP_KEY = "ATLAS_GITHUB_APP_PRIVATE_KEY"
SELF_TEST_KEYS = "ATLAS_SELF_TEST_MODEL_KEYS"

CREDENTIAL_NAMES = (
    APP_KEY,
    SELF_TEST_KEYS,
    "ATLAS_GITHUB_WEBHOOK_SECRET",
    "ATLAS_GITHUB_INSTALLATION_TOKEN",
    "ATLAS_SPRITES_TOKEN",
    "ATLAS_SPRITES2_TOKEN",
    "ATLAS_OPENROUTER_API_KEY",
    "ATLAS_TENANT_MODEL_KEY",
    "ATLAS_INSTALLATION_STORE_KEY",
    "ATLAS_WORKER_FLY_TOKEN",
    "ATLAS_OTEL_HEADERS",
    "DATABASE_URL",
)
MIN_SECRET_CHARS = 8
"""A shorter value is not scrubbed: it would blank out ordinary text."""


def secret_values(env: Mapping[str, str]) -> tuple[str, ...]:
    """Every credential value `env` holds, whole and in the forms that the
    code takes out of it: a private key with its line breaks restored, a
    trace header's own token, each operator funding source's key and each key
    of the self-test's list."""
    values: list[str] = []
    for name in CREDENTIAL_NAMES:
        raw = env.get(name, "")
        values += (raw, raw.strip())
    values.append(normalize_pem_key(env.get(APP_KEY, "")))
    values += header_values(env)
    values += funding_key_values(env)
    values += _self_test_keys(env.get(SELF_TEST_KEYS, ""))
    return tuple(dict.fromkeys(v for v in values if len(v) >= MIN_SECRET_CHARS))


def _self_test_keys(document: str) -> list[str]:
    try:
        items = json.loads(document) if document else []
    except ValueError:
        return []
    return [
        item["key"]
        for item in (items if isinstance(items, list) else ())
        if isinstance(item, dict) and isinstance(item.get("key"), str)
    ]
