# SPDX-License-Identifier: MIT
"""The boot check on the model tiers' routes (D1178): a tier model the
pinned providers do not serve stops the boot, and a list that cannot be
read does not."""

from __future__ import annotations

import json
from dataclasses import replace

from atlas_reviewer.funding import ENV_FUNDING_SOURCES, load_funding_sources
from atlas_reviewer.service import ServiceConfig, tier_routes_served
from atlas_reviewer.tier_check import TierRouteCheck, check_tier_routes

from .test_openrouter import API, OpenRouterFake, catalog, reply, zdr_payload

STRONG = "vendor/large-1"
STANDARD = "vendor/base-1"


def _catalog(model: str) -> dict[str, object]:
    document = catalog()
    document["data"]["id"] = model
    return document


def _fake(providers: tuple[str, ...], **kwargs: object) -> OpenRouterFake:
    """An OpenRouter that lists `STRONG` under `providers`."""
    return OpenRouterFake(
        model=reply(_catalog(STRONG)),
        zdr=reply(zdr_payload(STRONG, providers)),
        **kwargs,
    )


ENV = {
    "ATLAS_MODEL": STANDARD,
    "ATLAS_MODEL_STRONG": STRONG,
    "ATLAS_PROVIDERS": "amazon-bedrock",
}


def test_no_tier_model_means_no_read():
    fake = _fake(("amazon-bedrock",))
    found = check_tier_routes({"ATLAS_MODEL": STANDARD}, fake, STANDARD)
    assert found == TierRouteCheck()
    assert fake.requests == []


def test_a_tier_model_the_pin_serves_passes_without_a_key_or_a_completion():
    fake = _fake(("amazon-bedrock",))
    assert check_tier_routes(ENV, fake, STANDARD) == TierRouteCheck()
    assert fake.chat_requests() == []
    assert all(url != f"{API}/key" for _m, url, _h, _b in fake.requests)
    assert all("Authorization" not in headers for _m, _u, headers, _b in fake.requests)


def test_a_tier_model_the_pin_does_not_serve_is_refused_by_name():
    found = check_tier_routes(ENV, _fake(("google-vertex",)), STANDARD)
    assert found.unverified == ()
    (line,) = found.refused
    assert line.startswith("ATLAS_MODEL_STRONG: ")
    assert "no eligible" in line


def test_a_list_that_cannot_be_read_is_unverified_not_refused():
    down = OpenRouterFake(model=reply(_catalog(STRONG)), zdr=reply({}, status=503))
    found = check_tier_routes(ENV, down, STANDARD)
    assert found.refused == ()
    (line,) = found.unverified
    assert line.startswith("ATLAS_MODEL_STRONG: ")


def test_each_funding_source_that_serves_the_standard_model_is_checked():
    def source(name: str, providers: list[str], model_filter: str) -> dict[str, object]:
        return {
            "name": name,
            "key_env": f"ATLAS_FUNDING_{name.upper()}",
            "providers": providers,
            "require_zdr": True,
            "model_filter": model_filter,
            "key_ceiling_usd": "100",
            "byok": False,
        }

    env = {
        **ENV,
        ENV_FUNDING_SOURCES: json.dumps(
            [
                source("good", ["amazon-bedrock"], "vendor/*"),
                source("bad", ["google-vertex"], "vendor/*"),
                source("other", ["google-vertex"], "elsewhere/*"),
            ]
        ),
        "ATLAS_FUNDING_GOOD": "sk-or-v1-good",
        "ATLAS_FUNDING_BAD": "sk-or-v1-bad",
        "ATLAS_FUNDING_OTHER": "sk-or-v1-other",
    }
    found = check_tier_routes(
        env, _fake(("amazon-bedrock",)), STANDARD, load_funding_sources(env)
    )
    (line,) = found.refused
    assert line.startswith("ATLAS_MODEL_STRONG on funding source bad: ")


def test_the_service_boot_stops_on_a_refused_route_and_logs_both_kinds(tmp_path):
    config = ServiceConfig(
        secret="s" * 40,
        allowlist=frozenset({"o/r"}),
        state_dir=tmp_path,
        provider="openrouter",
        allow_live_inference=True,
    )
    lines: list[str] = []
    assert tier_routes_served(config, ENV, _fake(("amazon-bedrock",)), lines.append)
    assert lines == []
    assert not tier_routes_served(config, ENV, _fake(("google-vertex",)), lines.append)
    assert "has no endpoint: ATLAS_MODEL_STRONG" in lines[0]
    lines.clear()
    down = OpenRouterFake(model=reply(_catalog(STRONG)), zdr=reply({}, status=503))
    assert tier_routes_served(config, ENV, down, lines.append)
    assert "could not check a model tier's route: ATLAS_MODEL_STRONG" in lines[0]
    # An offline service makes no model call, so nothing is read.
    offline = replace(config, provider="offline", allow_live_inference=False)
    untouched = _fake(("google-vertex",))
    assert tier_routes_served(offline, ENV, untouched, lines.append)
    assert untouched.requests == []
