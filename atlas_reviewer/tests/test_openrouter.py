# SPDX-License-Identifier: MIT
"""OpenRouter adapter and the per-review budget: every limit is enforced in
code before a request is sent. No test here touches the network."""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from atlas_reviewer import openrouter
from atlas_reviewer.budget import (
    BudgetRefusedError,
    CallLimits,
    ReviewBudget,
    input_token_bound,
    prompt_token_room,
    worst_case_usd,
)
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.openrouter import (
    ANTHROPIC_PINNED_PROVIDERS,
    ENV_ALLOW_SAFETY_RETENTION,
    ENV_MODEL,
    ENV_PROVIDERS,
    ENV_REQUIRE_ZDR,
    MODEL_ID,
    PINNED_PROVIDERS,
    OpenRouterProvider,
    model_route,
    served_provider_slugs,
)
from atlas_reviewer.ports import (
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    ByokRefusedError,
    KeyRefusedError,
    TransportError,
    TransportTimeoutError,
)
from atlas_reviewer.pricing import (
    PricingUnknownError,
    parse_key_status,
    parse_model_terms,
)
from atlas_reviewer.prompt import Prompt

from .helpers import UNREADABLE_JSON, cut_answer

KEY = "sk-or-v1-" + "f" * 64
API = "https://openrouter.ai/api/v1"
SMALL = Prompt("system", "review this")


def catalog(**pricing_changes):
    pricing = {
        "prompt": "0.000003",
        "completion": "0.000015",
        "request": "0",
        "input_cache_write": "0.00000375",
        "overrides": [{"prompt": "0.000006", "completion": "0.0000225"}],
        **pricing_changes,
    }
    return {
        "data": {
            "id": MODEL_ID,
            "context_length": 1_000_000,
            "pricing": {k: v for k, v in pricing.items() if v is not None},
            "top_provider": {"max_completion_tokens": 64_000},
        }
    }


_OMIT = object()


def key_status(limit=5, remaining=5, usage=0, include_byok_in_limit=True, **extra):
    data = {"limit": limit, "limit_remaining": remaining, "usage": usage, **extra}
    if include_byok_in_limit is not _OMIT:
        data["include_byok_in_limit"] = include_byok_in_limit
    return {"data": data}


def endpoint_price(**changes):
    """The fixture's selected-endpoint rates. They match the catalog's
    highest tier so older assertions keep their numbers, and a test that
    needs a different rate passes the change here, not on the catalog."""
    price = {
        "prompt": "0.000006",
        "completion": "0.0000225",
        "request": "0",
        "input_cache_write": "0.00000375",
    }
    price.update(changes)
    return {key: value for key, value in price.items() if value is not None}


def display_name(tag):
    """A human-readable provider name that is not the slug.

    Live rows carry both. `provider_name` is ``Amazon Bedrock`` where
    `tag` is ``amazon-bedrock``.
    """
    known = {
        "amazon-bedrock": "Amazon Bedrock",
        "google-vertex/europe": "Google",
        "google-vertex/global": "Google",
        "google-vertex/us": "Google",
        "fireworks": "Fireworks",
        "deepinfra/fp8": "DeepInfra",
        "deepinfra/fp4": "DeepInfra",
    }
    if tag in known:
        return known[tag]
    titled = tag.replace("-", " ").replace("/", " ").title()
    if titled == tag:
        return f"{tag} provider"
    return titled


def with_terms(row, **changes):
    """A hand-built endpoint row the selector can price."""
    filled = {
        "pricing": endpoint_price(),
        "context_length": 1_000_000,
        "max_completion_tokens": 64_000,
    }
    filled.update(row)
    filled.update(changes)
    if "max_prompt_tokens" not in filled:
        filled["max_prompt_tokens"] = None
    tag = filled.get("tag")
    if isinstance(tag, str) and "provider_name" not in filled:
        filled["provider_name"] = display_name(tag)
    return filled


def zdr_payload(
    model=MODEL_ID,
    providers=PINNED_PROVIDERS,
    *,
    safety=False,
    parameters=None,
    pricing=None,
    context_length=1_000_000,
    max_completion_tokens=64_000,
):
    params = (
        ["reasoning", "include_reasoning", "max_tokens", "tools"]
        if parameters is None
        else list(parameters)
    )
    price = endpoint_price(**(pricing or {}))
    rows = [
        {
            "model_id": model,
            "tag": tag,
            "provider_name": display_name(tag),
            "safety_retention": safety,
            "supported_parameters": params,
            "pricing": price,
            "context_length": context_length,
            "max_completion_tokens": max_completion_tokens,
            # Present and null on the live ZDR list (2026-11-14): 1,071 of
            # 1,108 rows, including every default Anthropic pin.
            "max_prompt_tokens": None,
        }
        for tag in providers
    ]
    # A different model and a non-string tag are present and must be ignored.
    rows.append(
        {
            "model_id": "other/model",
            "tag": "other",
            "safety_retention": False,
            "supported_parameters": ["reasoning"],
        }
    )
    rows.append(
        {
            "model_id": model,
            "tag": None,
            "safety_retention": False,
            "supported_parameters": ["reasoning"],
        }
    )
    return {"data": rows}


def completion(text="review text", model=MODEL_ID, usage=None, finish="stop"):
    return {
        "model": model,
        "choices": [{"message": {"content": text}, "finish_reason": finish}],
        "usage": usage if usage is not None else {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0123},
    }  # fmt: skip


def reply(payload, status=200, headers=None):
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return HttpResponse(status, headers or {}, raw)


class OpenRouterFake:
    """Serves the key and catalog endpoints; chat replies come from a script."""

    def __init__(
        self, *chat, key=None, model=None, zdr=None, catalogs=None, endpoints=None
    ):
        self.chat = list(chat)
        self.key = key if key is not None else reply(key_status())
        self.model = model if model is not None else reply(catalog())
        self.catalogs = catalogs or {}
        self.zdr = zdr if zdr is not None else reply(zdr_payload())
        self.endpoints = endpoints
        self.requests = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.requests.append((method, url, dict(headers), body))
        if url == f"{API}/key":
            return self.key
        if url == f"{API}/endpoints/zdr":
            return self.zdr
        models = f"{API}/models/"
        if url.startswith(models) and url.endswith("/endpoints"):
            if self.endpoints is None:
                model_id = url[len(models) : -len("/endpoints")]
                return reply({"data": {"id": model_id, "endpoints": []}})
            return self.endpoints
        if url.startswith(f"{API}/model/") and not url.startswith(models):
            model_id = url[len(f"{API}/model/") :]
            if model_id in self.catalogs:
                return self.catalogs[model_id]
            return self.model
        step = self.chat.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    def chat_requests(self):
        return [r for r in self.requests if r[1].endswith("/chat/completions")]


def provider(fake, **limits):
    p = OpenRouterProvider(fake, KEY, limits=CallLimits(**limits) if limits else None)
    p.preflight()
    return p


# --- request shape ---------------------------------------------------------


def test_request_is_pinned_to_one_model_with_no_fallbacks_or_plugins():
    fake = OpenRouterFake(reply(completion()))
    assert provider(fake).complete(SMALL) == "review text"
    ((method, url, headers, body),) = fake.chat_requests()
    sent = json.loads(body)
    assert (method, url) == ("POST", f"{API}/chat/completions")
    assert headers["Authorization"] == f"Bearer {KEY}"
    assert sent["model"] == MODEL_ID
    assert "models" not in sent and "plugins" not in sent and "tools" not in sent
    assert ":online" not in sent["model"]
    assert sent["max_tokens"] == 24_000
    assert sent["reasoning"] == {"max_tokens": 12_000, "exclude": True}
    assert sent["stream"] is False
    # One endpoint, so consecutive turns share its prompt cache (#695).
    assert sent["provider"] == {
        "only": ["google-vertex/global"],
        "allow_fallbacks": False,
        "require_parameters": True,
        "data_collection": "deny",
        "zdr": True,
        "max_price": {"prompt": 6.0, "completion": 22.5},
    }


@pytest.mark.parametrize(
    "slugs",
    [
        (),
        ("",),
        ("Google-Vertex/us",),
        ("../amazon-bedrock",),
        ("amazon bedrock",),
    ],
)
def test_an_empty_or_malformed_provider_slug_is_refused_before_any_request(slugs):
    fake = OpenRouterFake(reply(completion()))
    with pytest.raises(
        BudgetRefusedError, match="allowlist is empty|not a provider slug"
    ):
        OpenRouterProvider(fake, KEY, providers=slugs)
    assert fake.requests == []


@pytest.mark.parametrize(
    "slugs",
    [
        ("google-vertex",),
        ("google-vertex/us-east5",),
        ("amazon-bedrock/eu-west-1",),
        ("openai",),
        ("not-a-provider",),
    ],
)
def test_a_slug_with_no_pure_zdr_endpoint_is_not_sent(slugs):
    fake = OpenRouterFake(reply(completion()))
    adapter = OpenRouterProvider(fake, KEY, providers=slugs)
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="no eligible zero-data-retention"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []
    assert any(url.endswith("/endpoints/zdr") for _m, url, _h, _b in fake.requests)


def test_catalog_is_fetched_without_the_key():
    fake = OpenRouterFake(reply(completion()))
    provider(fake).complete(SMALL)
    catalog_get = next(r for r in fake.requests if "/model/" in r[1])
    zdr_get = next(r for r in fake.requests if r[1].endswith("/endpoints/zdr"))
    assert "Authorization" not in catalog_get[2]
    assert "Authorization" not in zdr_get[2]


def test_one_provider_is_a_valid_pin_and_the_output_cap_stays_configured():
    fake = OpenRouterFake(reply(completion()))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    assert adapter.complete(SMALL) == "review text"
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["provider"]["only"] == ["amazon-bedrock"]
    assert sent["provider"]["zdr"] is True
    assert sent["provider"]["data_collection"] == "deny"
    assert sent["provider"]["allow_fallbacks"] is False
    assert sent["provider"]["require_parameters"] is True
    # The catalog fixture's completion limit is 64_000. The request uses
    # the configured cap, not that catalog number.
    assert sent["max_tokens"] == 24_000
    assert sent["reasoning"] == {"max_tokens": 12_000, "exclude": True}
    assert sent["cache_control"] == {"type": "ephemeral"}


def test_an_anthropic_route_sends_cache_control_even_when_no_endpoint_lists_it():
    """OpenRouter never lists cache_control. ZDR Bedrock still honors it."""
    listed = zdr_payload(
        providers=("amazon-bedrock",), parameters=["reasoning", "max_tokens"]
    )
    assert all(
        "cache_control" not in row["supported_parameters"]
        for row in listed["data"]
        if row.get("tag")
    )
    fake = OpenRouterFake(reply(completion()), zdr=reply(listed))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    adapter.complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["model"] == MODEL_ID
    assert sent["provider"]["zdr"] is True
    assert sent["provider"]["require_parameters"] is True
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert "cache_control: true" in adapter.usage_lines()[0]

    other = "z-ai/glm-5.3"
    catalog_row = catalog()
    catalog_row["data"]["id"] = other
    quiet = zdr_payload(other, ("fireworks",), parameters=["reasoning", "max_tokens"])
    bare = OpenRouterFake(
        reply(completion(model=other)),
        model=reply(catalog_row),
        zdr=reply(quiet),
    )
    glm = OpenRouterProvider(bare, KEY, model_id=other, providers=("fireworks",))
    glm.preflight()
    glm.complete(SMALL)
    body = json.loads(bare.chat_requests()[0][3])
    assert "cache_control" not in body
    assert "cache_control: false" in glm.usage_lines()[0]


def test_reasoning_follows_the_endpoint_parameters():
    both = zdr_payload(parameters=["reasoning", "max_tokens"])
    fake = OpenRouterFake(reply(completion()), zdr=reply(both))
    adapter = provider(fake)
    adapter.complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["reasoning"]["max_tokens"] == 12_000
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["provider"]["require_parameters"] is True

    no_reasoning = zdr_payload(parameters=["max_tokens", "tools"])
    bare = OpenRouterFake(reply(completion()), zdr=reply(no_reasoning))
    provider(bare).complete(SMALL)
    omitted = json.loads(bare.chat_requests()[0][3])
    assert "reasoning" not in omitted
    assert omitted["cache_control"] == {"type": "ephemeral"}
    assert omitted["max_tokens"] == 24_000

    mixed = {
        "data": [
            with_terms(
                {
                    "model_id": MODEL_ID,
                    "tag": "amazon-bedrock",
                    "safety_retention": False,
                    "supported_parameters": ["reasoning"],
                }
            ),
            with_terms(
                {
                    "model_id": MODEL_ID,
                    "tag": "google-vertex/global",
                    "safety_retention": False,
                    "supported_parameters": ["max_tokens"],
                }
            ),
        ]
    }
    half = OpenRouterFake(reply(completion()), zdr=reply(mixed))
    pinned = OpenRouterProvider(
        half, KEY, providers=("amazon-bedrock", "google-vertex/global")
    )
    pinned.preflight()
    pinned.complete(SMALL)
    body = json.loads(half.chat_requests()[0][3])
    assert "reasoning" not in body
    assert body["cache_control"] == {"type": "ephemeral"}


def test_safety_retention_is_off_unless_the_route_opts_in():
    retained = zdr_payload(providers=("google-vertex/global",), safety=True)
    fake = OpenRouterFake(reply(completion()), zdr=reply(retained))
    adapter = OpenRouterProvider(fake, KEY, providers=("google-vertex/global",))
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="Safety Retention"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []

    allowed = OpenRouterProvider(
        fake, KEY, providers=("google-vertex/global",), allow_safety_retention=True
    )
    allowed.preflight()
    assert allowed.complete(SMALL) == "review text"
    assert json.loads(fake.chat_requests()[0][3])["provider"]["zdr"] is True


def test_a_mixed_safety_row_blocks_the_slug_until_the_opt_in():
    mixed = {
        "data": [
            {
                "model_id": MODEL_ID,
                "tag": "google-vertex/global",
                "safety_retention": False,
                "supported_parameters": ["reasoning"],
            },
            {
                "model_id": MODEL_ID,
                "tag": "google-vertex/global",
                "safety_retention": True,
                "supported_parameters": ["reasoning"],
            },
        ]
    }
    fake = OpenRouterFake(reply(completion()), zdr=reply(mixed))
    adapter = OpenRouterProvider(fake, KEY, providers=("google-vertex/global",))
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="Safety Retention"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_a_response_is_accepted_only_from_the_configured_model():
    alt = "deepseek/deepseek-v4.1-flash"
    listed = catalog()
    listed["data"]["id"] = alt
    fake = OpenRouterFake(
        reply(completion(model=MODEL_ID)),
        catalogs={alt: reply(listed)},
        zdr=reply(zdr_payload(alt, ("deepinfra/fp8",), parameters=["max_tokens"])),
    )
    adapter = OpenRouterProvider(fake, KEY, model_id=alt, providers=("deepinfra/fp8",))
    adapter.preflight()
    with pytest.raises(BoundaryError, match=re.escape(MODEL_ID)):
        adapter.complete(SMALL)
    assert json.loads(fake.chat_requests()[0][3])["model"] == alt

    dated = OpenRouterFake(
        reply(completion(model=f"{alt}-20261017")),
        catalogs={alt: reply(listed)},
        zdr=reply(zdr_payload(alt, ("deepinfra/fp8",), parameters=["max_tokens"])),
    )
    ok = OpenRouterProvider(dated, KEY, model_id=alt, providers=("deepinfra/fp8",))
    ok.preflight()
    assert ok.complete(SMALL) == "review text"

    other = OpenRouterFake(
        reply(completion(model=f"{alt}-turbo")),
        catalogs={alt: reply(listed)},
        zdr=reply(zdr_payload(alt, ("deepinfra/fp8",), parameters=["max_tokens"])),
    )
    rejected = OpenRouterProvider(
        other, KEY, model_id=alt, providers=("deepinfra/fp8",)
    )
    rejected.preflight()
    with pytest.raises(BoundaryError, match="turbo"):
        rejected.complete(SMALL)


def test_the_route_reads_the_flag_before_the_environment():
    route = model_route({})
    assert route.model_id == MODEL_ID
    # The default model is Anthropic-family, so its default pin is the
    # single cache-sharing endpoint (#695), not the four-slug list.
    assert route.providers == ("google-vertex/global",)
    assert route.allow_safety_retention is False
    assert route.require_zdr is True

    chosen = model_route(
        {
            ENV_MODEL: "deepseek/deepseek-v4.1-flash",
            ENV_PROVIDERS: "fireworks, fireworks",
            ENV_ALLOW_SAFETY_RETENTION: "true",
        },
        model="google/gemini-3.5-flash",
        providers="deepinfra/fp8",
        allow_safety_retention=False,
    )
    # The flag names the model and the provider. The env can still turn
    # Safety Retention on, because the flag's store_true cannot say "off".
    assert chosen.model_id == "google/gemini-3.5-flash"
    assert chosen.providers == ("deepinfra/fp8",)
    assert chosen.allow_safety_retention is True
    assert chosen.require_zdr is True
    assert model_route({ENV_REQUIRE_ZDR: "false"}).require_zdr is False
    assert (
        model_route({ENV_REQUIRE_ZDR: "true"}, require_zdr=False).require_zdr is False
    )

    with pytest.raises(BudgetRefusedError, match="not an OpenRouter model id"):
        model_route({}, model="anthropic/claude-sonnet-5.5:online")
    with pytest.raises(BudgetRefusedError, match="empty"):
        model_route({}, model="")
    with pytest.raises(BudgetRefusedError, match="must be true or false"):
        model_route({ENV_ALLOW_SAFETY_RETENTION: "yes"})
    # An empty variable is unset, so the default model stands.
    assert model_route({ENV_MODEL: "  "}).model_id == MODEL_ID
    assert (
        model_route({ENV_ALLOW_SAFETY_RETENTION: "FALSE"}).allow_safety_retention
        is False
    )
    with pytest.raises(BudgetRefusedError, match="empty slug"):
        model_route({}, providers="amazon-bedrock,,google-vertex/us")
    with pytest.raises(BudgetRefusedError, match="allowlist is empty"):
        model_route({}, providers="  ")
    with pytest.raises(BudgetRefusedError, match="must be a boolean"):
        model_route({}, allow_safety_retention="true")  # type: ignore[arg-type]


def test_an_empty_zdr_list_refuses_before_a_completion():
    """A ZDR list with no rows has no row for the pinned slug, so the
    adapter refuses with the ZDR reason and sends no completion. A mutant
    that lets an empty list past the missing-row check is refused later
    as unpriced, which is not this reason."""
    fake = OpenRouterFake(reply(completion()), zdr=reply({"data": []}))
    adapter = provider(fake)
    with pytest.raises(
        BudgetRefusedError, match="no eligible zero-data-retention endpoint"
    ):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_an_unreadable_zdr_list_refuses_before_a_completion():
    fake = OpenRouterFake(reply(completion()), zdr=reply({"data": "nope"}))
    adapter = provider(fake)
    with pytest.raises(PricingUnknownError, match="no data array"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []

    broken = OpenRouterFake(
        reply(completion()),
        zdr=reply({"data": [{"model_id": MODEL_ID, "tag": "amazon-bedrock"}]}),
    )
    # The other three default slugs have no row, so the refusal names them.
    # The bedrock row has no boolean and is refused on its own if it is the
    # only slug. Pin that one slug so the missing flag is the reason.
    only = OpenRouterProvider(broken, KEY, providers=("amazon-bedrock",))
    only.preflight()
    with pytest.raises(BudgetRefusedError, match="not a boolean"):
        only.complete(SMALL)
    assert broken.chat_requests() == []

    foreign = OpenRouterFake(reply(completion()), zdr=reply({"data": ["row"]}))
    refused = provider(foreign)
    with pytest.raises(PricingUnknownError, match="non-object"):
        refused.complete(SMALL)
    assert foreign.chat_requests() == []

    messy = zdr_payload(providers=("amazon-bedrock",), parameters=["reasoning"])
    messy["data"][0]["supported_parameters"] = {"reasoning": True}
    quiet = OpenRouterFake(reply(completion()), zdr=reply(messy))
    pinned = OpenRouterProvider(quiet, KEY, providers=("amazon-bedrock",))
    pinned.preflight()
    pinned.complete(SMALL)
    assert "reasoning" not in json.loads(quiet.chat_requests()[0][3])


def test_a_non_200_zdr_list_and_a_timeout_send_no_completion():
    """Issue #689: a 5xx is a server error (`BoundaryError`, `MODEL_ERROR`),
    not a refusal -- `PricingUnknownError` (a `BoundaryError` subclass,
    `MODEL_REFUSED`) is reserved for a readable-but-unusable response, so
    the raised type must not be (a subclass of) `PricingUnknownError`."""
    refused = OpenRouterFake(reply(completion()), zdr=reply({}, status=503))
    adapter = provider(refused)
    with pytest.raises(BoundaryError, match="HTTP 503") as excinfo:
        adapter.complete(SMALL)
    assert not isinstance(excinfo.value, PricingUnknownError)
    assert refused.chat_requests() == []
    assert any(url.endswith("/endpoints/zdr") for _m, url, _h, _b in refused.requests)

    class Timeout(OpenRouterFake):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if str(url).endswith("/endpoints/zdr"):
                self.requests.append((method, url, dict(headers), body))
                raise BoundaryError("timed out")
            return super().request(method, url, headers, body, timeout_s, max_bytes)

    timed = Timeout(reply(completion()))
    waiting = provider(timed)
    with pytest.raises(BoundaryError, match="timed out"):
        waiting.complete(SMALL)
    assert timed.chat_requests() == []


def test_a_5xx_model_catalog_get_is_a_server_error_not_a_refusal():
    """Issue #689: the model-catalog GET has the same 5xx-mislabeling gap
    as the ZDR list, exercised above. A non-5xx non-200 on either GET is
    a genuine refusal and keeps `PricingUnknownError`, unchanged by #689."""
    fake = OpenRouterFake(reply(completion()), model=reply({}, status=502))
    with pytest.raises(BoundaryError, match="HTTP 502") as excinfo:
        provider(fake).complete(SMALL)
    assert not isinstance(excinfo.value, PricingUnknownError)
    assert fake.chat_requests() == []

    refused = OpenRouterFake(reply(completion()), model=reply({}, status=404))
    with pytest.raises(PricingUnknownError, match="HTTP 404"):
        provider(refused).complete(SMALL)
    assert refused.chat_requests() == []


@pytest.mark.parametrize("failure", [TransportTimeoutError, TransportError])
def test_a_zdr_list_transport_failure_is_recorded_as_a_refusal(failure):
    """Issue #664: a ZDR-list transport timeout fails closed -- no
    completion is sent -- but it was not recorded in `budget.refusals`, so
    the budget report did not say why no call was made."""

    class Timeout(OpenRouterFake):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if str(url).endswith("/endpoints/zdr"):
                self.requests.append((method, url, dict(headers), body))
                raise failure(
                    "GET https://openrouter.ai/api/v1/endpoints/zdr failed: timed out"
                )
            return super().request(method, url, headers, body, timeout_s, max_bytes)

    timed = Timeout(reply(completion()))
    waiting = provider(timed)
    with pytest.raises(BoundaryError, match="timed out"):
        waiting.complete(SMALL)
    assert timed.chat_requests() == []
    assert waiting.budget.calls == []
    assert waiting.budget.refusals == [
        "GET https://openrouter.ai/api/v1/endpoints/zdr failed: timed out"
    ]


def test_a_catalog_transport_timeout_is_recorded_as_a_refusal():
    """Issue #664: the `/model` catalog GET has the same gap as the ZDR
    list -- it fails closed without a recorded refusal."""

    class CatalogTimeout(OpenRouterFake):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if "/model/" in str(url):
                self.requests.append((method, url, dict(headers), body))
                raise TransportTimeoutError(
                    "GET https://openrouter.ai/api/v1/model/"
                    f"{MODEL_ID} failed: timed out"
                )
            return super().request(method, url, headers, body, timeout_s, max_bytes)

    timed = CatalogTimeout(reply(completion()))
    waiting = provider(timed)
    with pytest.raises(TransportTimeoutError, match="timed out"):
        waiting.complete(SMALL)
    assert timed.chat_requests() == []
    assert waiting.budget.calls == []
    assert waiting.budget.refusals == [
        f"GET https://openrouter.ai/api/v1/model/{MODEL_ID} failed: timed out"
    ]


def test_max_tokens_is_sent_when_the_endpoint_does_not_advertise_it():
    fake = OpenRouterFake(
        reply(completion()), zdr=reply(zdr_payload(parameters=["tools"]))
    )
    provider(fake).complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["max_tokens"] == 24_000
    assert "max_tokens" not in sent.get("provider", {})


def test_a_safety_retention_child_refuses_the_parent_slug():
    payload = zdr_payload(providers=("amazon-bedrock",))
    payload["data"].append(
        {
            "model_id": MODEL_ID,
            "tag": "amazon-bedrock/eu-west-1",
            "safety_retention": True,
            "supported_parameters": ["reasoning", "max_tokens"],
        }
    )
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="child tag"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_a_bare_slug_with_only_child_rows_names_those_tags_and_sends_nothing():
    payload = zdr_payload(providers=("deepinfra/fp8",), parameters=["tools"])
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("deepinfra",))
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="deepinfra/fp8"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_a_tag_sharing_only_the_prefix_does_not_refuse_the_parent():
    payload = zdr_payload(providers=("amazon-bedrock",))
    payload["data"].append(
        {
            "model_id": MODEL_ID,
            "tag": "amazon-bedrock-extra",
            "safety_retention": True,
            "supported_parameters": ["reasoning", "max_tokens"],
        }
    )
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    assert adapter.complete(SMALL) == "review text"
    assert json.loads(fake.chat_requests()[0][3])["provider"]["only"] == [
        "amazon-bedrock"
    ]


def test_a_pure_child_does_not_rewrite_the_requested_slug():
    payload = zdr_payload(providers=("amazon-bedrock",))
    payload["data"].append(
        with_terms(
            {
                "model_id": MODEL_ID,
                "tag": "amazon-bedrock/us-east-1",
                "safety_retention": False,
                "supported_parameters": ["reasoning", "max_tokens", "tools"],
            }
        )
    )
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    assert adapter.complete(SMALL) == "review text"
    assert json.loads(fake.chat_requests()[0][3])["provider"]["only"] == [
        "amazon-bedrock"
    ]


def test_the_catalog_is_documented_as_fetched_once_per_review():
    doc = openrouter.__doc__ or ""
    assert "fetched once per provider for the review" in doc
    assert "re-fetched" not in doc
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    assert "fetched once per provider for the review and reused" in readme
    assert "fetched once per turn" not in readme
    # D41's own text says once per turn; the note amending it sits in the
    # entry itself, so dropping the note leaves the log stating the old
    # cadence unamended.
    decisions = (Path(__file__).parents[2] / "docs" / "open-questions.md").read_text(
        encoding="utf-8"
    )
    assert "D51 amends this: once per provider for the review, and reused" in decisions


def test_the_zdr_list_is_read_once_for_the_provider():
    fake = OpenRouterFake(reply(completion()), reply(completion()))
    adapter = provider(fake)
    adapter.complete(SMALL)
    adapter.complete(SMALL)
    zdr_reads = [
        url for _m, url, _h, _b in fake.requests if url.endswith("/endpoints/zdr")
    ]
    assert zdr_reads == [f"{API}/endpoints/zdr"]


def test_a_zero_catalog_rate_and_a_non_finite_price_send_no_completion():
    zero = catalog(prompt="0", completion="0", overrides=[])
    fake = OpenRouterFake(reply(completion()), model=reply(zero))
    adapter = provider(fake)
    with pytest.raises(PricingUnknownError, match="pricing.prompt is zero"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []

    huge = zdr_payload(providers=("amazon-bedrock",), pricing={"prompt": "1e1000"})
    overflow = OpenRouterFake(reply(completion()), zdr=reply(huge))
    priced = OpenRouterProvider(overflow, KEY, providers=("amazon-bedrock",))
    priced.preflight()
    with pytest.raises(PricingUnknownError, match="not a finite"):
        priced.complete(SMALL)
    assert overflow.chat_requests() == []


def test_the_environment_selects_the_model_and_provider_without_a_flag():
    route = model_route(
        {
            ENV_MODEL: "deepseek/deepseek-v4.1-flash",
            ENV_PROVIDERS: "fireworks",
        }
    )
    assert route.model_id == "deepseek/deepseek-v4.1-flash"
    assert route.providers == ("fireworks",)
    assert route.allow_safety_retention is False


# --- 3-call cap, retries included ------------------------------------------


def test_retries_count_against_the_three_call_cap():
    fake = OpenRouterFake(*[reply({}, status=503) for _ in range(5)])
    p = provider(fake)
    with pytest.raises(BoundaryError, match="HTTP 503"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 3
    report = p.usage_lines()
    assert report[-1].endswith("3 of 3 calls used")


def test_cap_spans_every_completion_in_the_review():
    fake = OpenRouterFake(
        reply({}, status=429), reply(completion()), reply(completion())
    )
    p = provider(fake)
    assert p.complete(SMALL) == "review text"
    assert p.complete(SMALL) == "review text"
    with pytest.raises(BudgetRefusedError, match="call cap reached: 3 model calls"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 3


def test_a_numeric_retry_after_is_honoured_and_capped():
    sleeps = []
    fake = OpenRouterFake(
        reply({}, status=503, headers={"Retry-After": "1"}),
        reply({}, status=429, headers={"Retry-After": "120"}),
        reply(completion()),
    )
    p = OpenRouterProvider(fake, KEY, sleep=sleeps.append)
    p.preflight()
    assert p.complete(SMALL) == "review text"
    assert sleeps == [1.0, 8.0]
    assert len(fake.chat_requests()) == 3


def test_a_non_numeric_retry_after_falls_back_to_backoff():
    sleeps = []
    fake = OpenRouterFake(
        reply({}, status=503, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}),
        reply({}, status=429, headers={"Retry-After": "-5"}),
        reply(completion()),
    )
    p = OpenRouterProvider(fake, KEY, sleep=sleeps.append)
    p.preflight()
    assert p.complete(SMALL) == "review text"
    assert sleeps == [2.0, 4.0]


def test_transport_errors_are_retried_within_the_cap():
    sleeps = []
    fake = OpenRouterFake(BoundaryError("timed out"), reply(completion()))
    p = OpenRouterProvider(fake, KEY, sleep=sleeps.append)
    p.preflight()
    assert p.complete(SMALL) == "review text"
    assert sleeps == [2.0]
    assert "transport error: timed out" in p.usage_lines()[1]


def test_non_retryable_errors_stop_at_once():
    fake = OpenRouterFake(reply({}, status=400), reply(completion()))
    with pytest.raises(BoundaryError, match="HTTP 400"):
        provider(fake).complete(SMALL)
    assert len(fake.chat_requests()) == 1


def _credit_low_body(
    *, typed: bool = True, phrase: str = "credit balance is too low"
) -> dict:
    error: dict[str, str] = {"message": f"Your {phrase} to access the API. sk-secret"}
    if typed:
        error["type"] = "invalid_request_error"
    return {"error": error}


def test_a_byok_credit_balance_400_is_out_of_credit_and_the_body_stays_off_the_error():
    """On a BYOK source, Anthropic's credit-low 400 is the D92 out-of-credit
    refusal, after one chat request. The error names the status, not the
    body and not the key. Kills treating that 400 as a per-call error, and
    copying the body onto the exception."""
    fake = OpenRouterFake(reply(_credit_low_body(), status=400))
    chosen = provider(fake)
    chosen.byok_source = True
    with pytest.raises(KeyRefusedError, match="HTTP 400") as refused:
        chosen.complete(SMALL)
    assert refused.value.review_error == "model key out of credit"
    assert len(fake.chat_requests()) == 1
    assert "sk-secret" not in str(refused.value)
    assert "credit balance" not in str(refused.value)


def test_the_same_400_is_a_boundary_error_unless_it_is_a_byok_credit_refusal():
    """The pilot key keeps today's 400. A BYOK 400 that is not both the
    error type and the credit phrase stays a per-call error. A 402 on a
    BYOK source is still out of credit. A 429 is not a key refusal.
    Kills classifying every 400 as out of credit."""
    pilot = OpenRouterFake(reply(_credit_low_body(), status=400))
    with pytest.raises(BoundaryError, match="HTTP 400") as plain:
        provider(pilot).complete(SMALL)
    assert not isinstance(plain.value, KeyRefusedError)
    for body in (
        _credit_low_body(typed=False),
        _credit_low_body(phrase="max_tokens is too large"),
        {"error": {}},
    ):
        fake = OpenRouterFake(reply(body, status=400))
        chosen = provider(fake)
        chosen.byok_source = True
        with pytest.raises(BoundaryError, match="HTTP 400") as other:
            chosen.complete(SMALL)
        assert not isinstance(other.value, KeyRefusedError)
        assert len(fake.chat_requests()) == 1
    exhausted = OpenRouterFake(reply({}, status=402))
    byok = provider(exhausted)
    byok.byok_source = True
    with pytest.raises(KeyRefusedError) as dry:
        byok.complete(SMALL)
    assert dry.value.review_error == "model key out of credit"
    from atlas_reviewer.openrouter import key_refusal_or_boundary

    # A 429 stays a per-call error even when the body carries the credit
    # phrase, so a rate limit cannot advance the review to the next source.
    limited = key_refusal_or_boundary(
        429,
        "OpenRouter HTTP 429 for https://openrouter.ai/api/v1/chat/completions",
        body=b'{"type":"invalid_request_error","message":"credit balance is too low"}',
        byok=True,
    )
    assert not isinstance(limited, KeyRefusedError)
    blank = key_refusal_or_boundary(
        400,
        "OpenRouter HTTP 400 for https://openrouter.ai/api/v1/chat/completions",
        body=b"",
        byok=True,
    )
    assert not isinstance(blank, KeyRefusedError)


@pytest.mark.parametrize(
    ("status", "cause"),
    [
        (401, "model key refused"),
        (402, "model key out of credit"),
    ],
)
def test_a_refused_key_is_a_review_error_and_never_retried(status, cause):
    """D92, as its fix round 3 settles the mapping: a 401/402 refused the
    key itself, so the one-shot client raises `KeyRefusedError` -- a
    review error whose `review_error` is the fixed cause text -- after one
    send, with no retry and no echo of the response body. Kills the
    generic-boundary mutant (a 402 that stayed a plain `BoundaryError`
    would classify as a retryable model error in the loop) and the retry
    mutant (a second send on a refused key)."""
    body = json.dumps(
        {"error": {"message": f"Insufficient credits, key sk-or-v1-{status}"}}
    ).encode()
    fake = OpenRouterFake(reply(body, status=status), reply(completion()))
    with pytest.raises(KeyRefusedError) as caught:
        provider(fake).complete(SMALL)
    assert caught.value.review_error == cause
    assert "Insufficient" not in str(caught.value)
    assert "sk-or-v1" not in str(caught.value)
    assert len(fake.chat_requests()) == 1


def test_an_error_answer_with_a_cut_body_is_read_by_its_status():
    """PR #1578's review: a cut 401 or 402 was read as a lost connection,
    so the key's refusal was missed and the reservation held."""
    for status, cause in ((401, KEY_AUTH_REFUSED), (402, KEY_OUT_OF_CREDIT)):
        p = provider(OpenRouterFake(cut_answer(status)))
        with pytest.raises(KeyRefusedError) as caught:
            p.complete(SMALL)
        assert caught.value.review_error == cause
        assert p.budget.held_usd() == p.budget.committed_usd() == Decimal(0)
    # A retryable status is retried after the wait it names.
    waits = []
    busy = OpenRouterFake(cut_answer(503, {"Retry-After": "7"}), reply(completion()))
    p = OpenRouterProvider(busy, KEY, sleep=waits.append)
    p.preflight()
    assert p.complete(SMALL) == "review text"
    assert waits == [7]
    # A cut 200 may have been billed: it stays a hold.
    p = provider(OpenRouterFake(BoundaryError("cut")), max_calls=1)
    with pytest.raises(BoundaryError):
        p.complete(SMALL)
    assert p.budget.held_usd() > 0


def test_a_cut_key_or_catalog_refusal_is_still_a_refusal():
    class Cut(OpenRouterFake):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            raise cut_answer(401)

    with pytest.raises(PricingUnknownError, match="HTTP 401"):
        OpenRouterProvider(Cut(), KEY).preflight()


def test_a_non_200s_body_rides_as_a_short_excerpt_never_in_the_message():
    """Issue #926, slice D: the error response's own words about the
    failure are kept -- flattened and bounded -- on the raised error's
    `body_excerpt`, for the trace span and the internal failure details.
    The message stays controller text: status and safe URL, never body,
    never key material. The excerpt is raw here; every surface that
    renders it scrubs it, and the posted comment renders no lens failure
    text at all."""
    fake = OpenRouterFake(
        reply(b'{"error": {"message": "upstream\n  exploded"}}', status=400)
    )
    with pytest.raises(BoundaryError) as caught:
        provider(fake, max_calls=1).complete(SMALL)
    assert caught.value.body_excerpt == '{"error": {"message": "upstream exploded"}}'
    assert "upstream" not in str(caught.value)


def test_a_key_refusals_body_rides_as_the_excerpt_too():
    from atlas_reviewer.openrouter import key_refusal_or_boundary

    refused = key_refusal_or_boundary(
        402,
        "OpenRouter HTTP 402 for https://openrouter.ai/api/v1/chat/completions",
        body=b'{"message": "insufficient credits"}',
    )
    assert isinstance(refused, KeyRefusedError)
    assert refused.body_excerpt == '{"message": "insufficient credits"}'
    assert "insufficient" not in str(refused)


def test_the_cut_backs_out_of_a_credential_the_scrubber_knows():
    """Fix round 1 on #1051: the flattened body is scrubbed of its known
    credential shapes before the cut, so no cut can split one. The cut
    lands inside a later run of a bearer token -- the round-1 review's
    own repro, whose `+` separators the old backoff's class stopped at --
    inside a JWT's third segment, Brandon's Claude routine's repro
    exactly, and inside a Sprites token's segments -- and no fragment of
    any of them survives."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import ERROR_BODY_CHARS
    from atlas_reviewer.redact import redact

    bearer_prefix = "lorem " * 30
    bearer_error = key_refusal_or_boundary(
        500,
        "OpenRouter HTTP 500 for https://x",
        body=(bearer_prefix + "Bearer AbCd+EfGh+IjKlMnOpQrSt").encode(),
    )  # fmt: skip
    assert len(bearer_error.body_excerpt) <= ERROR_BODY_CHARS
    assert "AbCd+EfGh" not in bearer_error.body_excerpt
    assert "Bearer" not in bearer_error.body_excerpt
    jwt = "eyJ" + "a" * 30 + "." + "b" * 30 + "." + "c" * 40
    jwt_error = key_refusal_or_boundary(
        500, "OpenRouter HTTP 500 for https://x", body=("lorem " * 22 + jwt).encode()
    )
    assert len(jwt_error.body_excerpt) <= ERROR_BODY_CHARS
    # The cut lands inside the JWT's third segment, and the shape scrubber
    # knows the whole token: the probe pins that redact() redacts it
    # unsplit, so no `eyJ<header>.<payload>.` fragment can survive.
    assert redact(jwt).text != jwt
    assert "eyJ" not in jwt_error.body_excerpt
    assert "eyJ" not in redact(jwt_error.body_excerpt).text
    # The Sprites token's slash-separated segments are inside the union
    # class too: a cut inside a later segment backs out of the whole
    # token, and the shape scrubber redacts it before the cut anyway.
    sprites_error = key_refusal_or_boundary(
        500,
        "OpenRouter HTTP 500 for https://x",
        body=(f"{'lorem ' * 31}my-org/12345/tokenid/secret9999").encode(),
    )  # fmt: skip
    assert "tokenid" not in sprites_error.body_excerpt
    assert "secret9999" not in sprites_error.body_excerpt


def test_the_cut_lands_inside_a_model_key_and_no_fragment_survives():
    """Fix round 1 on #1051: the body is sized so the 200-character cut
    lands inside the `sk-or-v1-` run itself -- the placement the old
    test's 210-character prose prefix never reached, which let it pass on
    unfixed code -- and no prefix fragment survives the scrub-then-cut."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import ERROR_BODY_CHARS

    prefix = "lorem " * 31
    error = key_refusal_or_boundary(
        500,
        "OpenRouter HTTP 500 for https://x",
        body=(prefix + "sk-or-v1-" + "a" * 64).encode(),
    )  # fmt: skip
    assert len(error.body_excerpt) <= ERROR_BODY_CHARS
    assert "sk-or-v1" not in error.body_excerpt


def test_a_cut_on_a_token_boundary_keeps_the_final_word():
    """The cut ends exactly on a token boundary -- the next character is
    whitespace -- so nothing is split and the final word is kept, not
    backed out."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import ERROR_BODY_CHARS

    error = key_refusal_or_boundary(
        500, "OpenRouter HTTP 500 for https://x", body=("ab " * 80).encode()
    )
    assert len(error.body_excerpt) == ERROR_BODY_CHARS
    assert error.body_excerpt.endswith("ab")


def test_the_excerpt_is_bounded_and_backs_out_of_a_split_token():
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import ERROR_BODY_CHARS

    words = "lorem ipsum dolor sit amet " * 20
    long = key_refusal_or_boundary(
        500, "OpenRouter HTTP 500 for https://x", body=words.encode()
    )
    assert len(long.body_excerpt) <= ERROR_BODY_CHARS
    # The cut backs out of any token-like run it would split: a
    # credential the later scrub's patterns match whole is invisible cut
    # in two, so a cut landing inside one drops the run's tail. The body
    # is sized so the cut lands inside the `sk-or-v1-` run itself -- the
    # placement an earlier draft's 210-character prose prefix never
    # reached, which let this case pass on unfixed code.
    keyed = key_refusal_or_boundary(
        500,
        "OpenRouter HTTP 500 for https://x",
        body=(f"{'lorem ' * 31}sk-or-v1-{'a' * 64}").encode(),
    )
    # The credential sits inside the window: the excerpt is non-empty,
    # within the cap, and ends before the run's start -- no prefix
    # fragment survives.
    assert keyed.body_excerpt
    assert len(keyed.body_excerpt) <= ERROR_BODY_CHARS
    assert "sk-or-v1" not in keyed.body_excerpt
    # ...and a body whose whole cut is one run is dropped rather than
    # shipped split.
    blob = key_refusal_or_boundary(
        500, "OpenRouter HTTP 500 for https://x", body=b"a" * 1000
    )
    assert blob.body_excerpt == ""
    no_body = key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x")
    assert no_body.body_excerpt == ""
    blank = key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x", body=b"")
    assert blank.body_excerpt == ""


def test_the_scan_is_bounded_before_it_reaches_the_scrubber(monkeypatch):
    """Issue #1048: `body_excerpt` bounds the work *before* `redact()`
    ever runs, not just at the final `ERROR_BODY_CHARS` cut -- the
    scrubber never sees more than `_EXCERPT_SCAN_BYTES` worth of decoded
    text, however large the transport let the body through (up to the
    50 MiB default). Spies on `redact` directly (round-1 review of
    #1191: the prior version of this test passed with the fix reverted,
    since the final cut alone already bounds the *output*; this pins
    the *input* to the scrubber instead, which the final cut cannot)."""
    from atlas_reviewer import ports
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES

    seen_lengths: list[int] = []
    real_redact = ports.redact

    def spy(text, *args, **kwargs):
        seen_lengths.append(len(text))
        return real_redact(text, *args, **kwargs)

    monkeypatch.setattr(ports, "redact", spy)
    body = b"g " * (_EXCERPT_SCAN_BYTES * 10)
    key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x", body=body)
    assert seen_lengths
    assert all(n <= _EXCERPT_SCAN_BYTES for n in seen_lengths)


def test_a_credential_straddling_the_scan_window_still_cannot_leak():
    """Round-1 review of #1191 (Major, correctness/security): a credential
    the scrubber knows, positioned to start just before the scan window's
    own boundary and run past it, used to slip through. The padding is
    whitespace, not a token character, so it flattens away entirely and
    the window-cut credential fragment is the whole visible text -- short
    enough to hit `body_excerpt`'s early `len(text) <= ERROR_BODY_CHARS`
    return, which sits *before* the final cut's own backout and so never
    exercised it. The window-boundary backout added in this round covers
    exactly this path: the fragment is dropped before `redact()` ever
    sees it, the same no-fragment-survives guarantee
    `test_the_cut_backs_out_of_a_credential_the_scrubber_knows` pins for
    the final 200-character cut."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES

    padding = b" " * (_EXCERPT_SCAN_BYTES - 14)
    body = padding + b"sk-or-v1-" + b"a" * 2000
    error = key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x", body=body)
    assert "sk-or-v1" not in error.body_excerpt
    assert "aaaa" not in error.body_excerpt


def test_a_window_ending_on_a_clean_boundary_keeps_its_final_word():
    """Round-2 review nit on #1191: the window-boundary backout used to
    fire whenever the body was longer than the window, even when the
    window's own last byte already ended a complete word (a space, not a
    token character) -- dropping a final word that was never actually
    cut. The window's last kept byte is a space right after `TAIL`, so
    nothing straddles the boundary, mirroring the final cut's own 'ends
    on a boundary' case below."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES

    padding = b" " * (_EXCERPT_SCAN_BYTES - 5)
    body = padding + b"TAIL" + b" " + b"garbage " * 1000
    assert len(padding + b"TAIL" + b" ") == _EXCERPT_SCAN_BYTES
    error = key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x", body=body)
    assert error.body_excerpt == "TAIL"


def test_a_run_ending_exactly_at_the_window_also_keeps_its_final_word():
    """Round-1 review nit on #1193: the sibling of the case above, with
    the two checked bytes swapped -- the window's own last kept byte
    ends a complete word on its own (non-space, `TAIL`'s `L`), and the
    first byte the window *drops* is the one that's whitespace. Pins
    that the guard needs both edges to be non-space, not either one:
    an `or` in place of the `and` passes the sibling test above but
    fails this one -- checked directly against the live code before
    settling on `and`, not just asserted in prose."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES

    padding = b" " * (_EXCERPT_SCAN_BYTES - 4)
    body = padding + b"TAIL" + b" " + b"garbage " * 1000
    assert len(padding + b"TAIL") == _EXCERPT_SCAN_BYTES
    error = key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x", body=body)
    assert error.body_excerpt == "TAIL"


def test_an_assignment_value_straddling_the_window_still_cannot_leak():
    """CodeRabbit finding on #1193 (Major, security): `_TOKEN_TAIL`'s
    charset doesn't cover every character an assignment-shaped value
    allows (`redact._ASSIGNMENT`/`_LOOSE_VALUE` permit `!` and other
    punctuation `_TOKEN_TAIL` excludes). The window cut used to land on
    `password=abc!defgh` right after the `c`, see a non-`_TOKEN_TAIL`
    `!` as the first dropped byte, wrongly call that a clean boundary,
    and ship `password=abc` -- too short for `_ASSIGNMENT`'s own
    8-character minimum to catch, and raw. The fix drops the whole
    straddling non-whitespace run, not just a `_TOKEN_TAIL`-shaped one."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES

    padding = b" " * (_EXCERPT_SCAN_BYTES - len(b"password=abc"))
    body = padding + b"password=abc!defgh"
    assert len(padding + b"password=abc") == _EXCERPT_SCAN_BYTES
    error = key_refusal_or_boundary(500, "OpenRouter HTTP 500 for https://x", body=body)
    assert "password=abc" not in error.body_excerpt
    assert "abc" not in error.body_excerpt


@pytest.mark.parametrize(
    "value",
    [
        'password="correct horse battery staple xyzzy"',
        "secret: 'correct horse battery staple xyzzy'",
        '{"api_key": "correct horse battery staple xyzzy"}',
    ],
)
def test_a_quoted_multi_word_value_split_by_the_scan_window_cannot_leak(value):
    """Issue #1048, quoted-secret follow-up: the scan window can end
    inside a quoted value with spaces. The scrubber redacts the whole
    `password="correct horse ..."` but has no shape for its cut-off
    prefix, and backing out only the last word left `password="correct`
    in the excerpt. A leading run of whitespace (flattened away) puts the
    value inside the first 200 characters, and the window is slid across
    every offset of the value. Kills the mutant that drops the
    open-quoted-value backout (only `_NON_SPACE_TAIL` runs)."""
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES, body_excerpt

    for offset in range(len(value) + 1):
        body = (
            (" " * (_EXCERPT_SCAN_BYTES - offset)).encode() + value.encode() + b" tail"
        )
        excerpt = body_excerpt(body)
        for word in ("correct", "horse", "battery", "staple", "xyzzy"):
            assert word not in excerpt, (offset, excerpt)


def test_the_open_value_backout_drops_a_quoted_key_and_stays_linear():
    """Round-1 review of #1197: the key before an open value goes with
    it, quotes included (`{"api_key": "correct horse` leaves `{`), and the
    key search is bounded so a hostile long word-class run before an
    opener cannot make it quadratic (`'a' * 8000 + '!="correct'` takes
    ~0.6 s unbounded). Kills the mutants that leave the key's quotes
    behind and that search the whole text."""
    import time

    from atlas_reviewer.ports import _drop_open_quoted_value

    assert _drop_open_quoted_value('x {"api_key": "correct horse') == "x {"
    assert _drop_open_quoted_value("secret: 'correct horse") == ""
    assert _drop_open_quoted_value('password="correct horse') == ""
    hostile = "a" * 8000 + '!="correct horse'
    started = time.perf_counter()
    _drop_open_quoted_value(hostile)
    assert time.perf_counter() - started < 0.1


def test_the_key_recovery_never_reuses_a_closing_quote_or_cuts_a_credential():
    """Round-2 review of #1197. (1) The closing quote of a previous value
    (`token="abc"password="open`) is not a key quote: the earlier value
    keeps its closing quote. (2) A run longer than the key window before
    an opener may be a credential, not a key: `Bearer` plus 140 token
    characters before `: "open value` was cut to its last 128 characters,
    leaving a prefix shorter than the scrubber's minimum, so the run stays
    whole for the scrubber and only the opener and value go. Kills the
    mutants that let a key quote follow a word character and that drop the
    window-edge match."""
    from atlas_reviewer.ports import (
        _EXCERPT_SCAN_BYTES,
        _drop_open_quoted_value,
        body_excerpt,
    )

    assert (
        _drop_open_quoted_value('token="abcdefghijklmnop"password="cont')
        == 'token="abcdefghijklmnop"'
    )
    prefix = b"Bearer " + b"a" * 140 + b': "open value '
    body = b" " * (_EXCERPT_SCAN_BYTES - len(prefix)) + prefix + b'continued"'
    excerpt = body_excerpt(body)
    assert "aaaa" not in excerpt


def test_a_closed_quoted_value_and_prose_apostrophes_survive_the_window_cut():
    """The open-quote backout drops only a value still open at the
    window's end: a closed value stays (redacted by the scrubber as
    usual) and a prose apostrophe never opens one, so ordinary text
    before the window edge is kept. Kills a mutant that drops everything
    from the first quote of any kind."""
    from atlas_reviewer.ports import _EXCERPT_SCAN_BYTES, body_excerpt

    head = b'it\'s fine, status="ok" '
    body = head + b" " * (_EXCERPT_SCAN_BYTES - len(head) - 5) + b"tail1 tail2"
    assert body_excerpt(body).startswith('it\'s fine, status="ok"')


def test_a_retryable_status_keeps_the_excerpt_through_its_reraise():
    """Fix round 1 on #1044: a retryable status (408, 429, the 5xx) used
    to discard the body outright -- `_attempts` re-raises the last error
    the retries earned, and that error now carries the excerpt the
    response's body earned. The message stays controller text."""
    fake = OpenRouterFake(
        reply(b'{"error": {"message": "overloaded\n  upstream"}}', status=503)
    )
    with pytest.raises(BoundaryError) as caught:
        provider(fake, max_calls=1).complete(SMALL)
    assert caught.value.body_excerpt == '{"error": {"message": "overloaded upstream"}}'
    assert "overloaded" not in str(caught.value)


def test_a_403_is_a_plain_per_call_error_and_never_a_key_refusal():
    """D92's fix round 3: OpenRouter also returns 403 for a request whose
    input was flagged, which is a per-request refusal of content, not a
    key problem -- so a 403 stays the plain boundary error it was, the
    review does not halt, and the next call still goes out. Kills the
    key-refusal mutant (a 403 classified as `KeyRefusedError` would stop
    the review and post `model key refused` over a flagged input)."""
    fake = OpenRouterFake(reply({}, status=403), reply(completion()))
    p = provider(fake)
    with pytest.raises(BoundaryError, match="HTTP 403") as caught:
        p.complete(SMALL)
    assert not isinstance(caught.value, KeyRefusedError)
    assert getattr(caught.value, "review_error", None) is None
    # The review was not halted: the next call goes out and is served.
    assert p.complete(SMALL) == "review text"
    assert len(fake.chat_requests()) == 2


# --- $3 reservation ----------------------------------------------------------


def test_a_timeout_whose_hold_would_push_the_retry_past_three_dollars_is_not_retried():
    """A written request that never answered keeps its reservation (D58).
    On a prompt whose one-call worst case is already over $1.50, that
    hold makes the retry pass $3, so the retry is refused before it is
    sent. A non-200 answer does not do this: it settles at $0 (issue
    #797). Kills the mutant that releases a timeout at $0, which would
    send the retry."""
    big = Prompt("s", "x" * 170_000)
    terms = parse_model_terms(catalog(), MODEL_ID)
    worst = worst_case_usd(
        input_token_bound(big.system + big.user), terms, CallLimits()
    )
    assert Decimal("1.5") < worst < Decimal(3)
    fake = OpenRouterFake(BoundaryError("timed out"), reply(completion()))
    p = provider(fake)
    with pytest.raises(BoundaryError, match="timed out"):
        p.complete(big)
    assert len(fake.chat_requests()) == 1
    assert any(
        line.startswith("refused: cost cap") and "over $3.00" in line
        for line in p.usage_lines()
    )


def test_the_output_reservation_prices_a_token_at_one_rate_not_two():
    """Issue #750: the reservation priced the whole output cap at the
    completion rate PLUS the reasoning rate -- the same token billed
    twice, which about doubled the output term that dominates a
    large-context call's worst case. A reasoning token is one of the
    turn's output tokens, billed once (OpenAI's reasoning guide and
    Anthropic's extended-thinking page, both fetched 2026-11-18), so the
    per-token worst case is the higher of the two rates: a reasoning rate
    under the completion rate adds nothing, and one above it raises the
    output term to that rate, not to the sum. The hint is still not a
    bound: the cap, not `reasoning_max_tokens`, is priced."""
    terms = parse_model_terms(catalog(internal_reasoning="0.00002"), MODEL_ID)
    plain = parse_model_terms(catalog(), MODEL_ID)
    limits = CallLimits()
    assert terms.completion_rate == Decimal("0.0000225")
    assert terms.reasoning_rate == Decimal("0.00002")
    # The fixture's reasoning rate is under its completion rate, so the
    # higher rate is the completion rate and a separate reasoning price
    # adds nothing to the reservation.
    assert worst_case_usd(1000, terms, limits) == worst_case_usd(1000, plain, limits)
    above = parse_model_terms(catalog(internal_reasoning="0.00003"), MODEL_ID)
    extra = limits.max_output_tokens * (above.reasoning_rate - plain.completion_rate)
    assert extra == Decimal("0.18")
    assert (
        worst_case_usd(1000, above, limits)
        == worst_case_usd(1000, plain, limits) + extra
    )
    hinted = CallLimits(reasoning_max_tokens=100)
    assert worst_case_usd(1000, above, hinted) == worst_case_usd(1000, above, limits)


def test_reported_reasoning_past_the_hint_stays_inside_the_reservation():
    """A reply can report more reasoning tokens than the hint. The fallback
    price of that reply, the path `_actual_cost` uses when `usage.cost` is
    missing, must not exceed the reservation that was held for the call.
    The reported reasoning count is the subset of the completion count it
    sits in (issue #750), so a completion count that is all reasoning
    prices at the reasoning rate alone -- the old sum priced the same
    tokens twice."""
    terms = parse_model_terms(catalog(internal_reasoning="0.00002"), MODEL_ID)
    assert terms.reasoning_rate == Decimal("0.00002")
    limits = CallLimits()
    # The whole output cap, not the hint plus a little. Pricing only the
    # hint would leave this reply over the reservation.
    reasoning = limits.max_output_tokens
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": reasoning,
        "completion_tokens_details": {"reasoning_tokens": reasoning},
        "is_byok": False,
    }
    fake = OpenRouterFake(
        reply(completion(usage=usage)),
        model=reply(catalog(internal_reasoning="0.00002")),
    )
    p = provider(fake, max_calls=1)
    p.preflight()
    p.complete(SMALL)
    record = p.budget.calls[0]
    assert record.actual_usd is not None
    # The endpoint rows carry no reasoning rate, so the reported reasoning
    # tokens price at the completion rate a missing rate stands for: the
    # whole 24,000-token completion count at $22.5/M, plus the 10-token
    # prompt at $6/M. The old sum priced the same tokens at two rates.
    assert record.actual_usd == Decimal(24000) * Decimal("0.0000225") + Decimal(
        10
    ) * Decimal("0.000006")
    assert record.actual_usd <= record.reserved_usd
    assert f"reasoning={reasoning}" in record.usage


def test_priced_reasoning_without_a_token_count_settles_at_the_higher_rate():
    """Issue #750: a response that reported no reasoning-token count on a
    model with a reasoning rate stayed unpriced, and the settle kept the
    call's full reservation as spent -- on a large pull request those
    keeps held the review at its dollar ceiling after a few calls, while
    the real spend stayed far under it. The missing count now prices the
    whole completion count at the higher of the two rates: an upper bound
    that cannot exceed the reservation's own per-token worst case, so the
    settle frees what the reservation held and the review keeps its
    budget."""
    usage = {"prompt_tokens": 1000, "completion_tokens": 100}
    fake = OpenRouterFake(
        reply(completion(usage=usage)),
        zdr=reply(zdr_payload(pricing={"internal_reasoning": "0.00005"})),
    )
    p = provider(fake)
    p.complete(SMALL)
    # 1000 x 0.000006 prompt + 100 x 0.00005 at the higher rate; the old
    # sum would have priced the same 100 tokens at 0.0000225 as well.
    assert p.budget.committed_usd() == Decimal("0.0110")
    assert (
        "reasoning count unreported; output priced at the higher rate"
        in p.usage_lines()[1]
    )
    assert "actual unknown" not in p.usage_lines()[1]


def test_a_reasoning_count_outside_the_completion_count_keeps_the_reservation():
    """A reasoning count larger than the completion count it sits in is
    not a usable split -- the same fail-closed read `_prompt_cost` gives
    counts that sum past `prompt_tokens` -- and the settle keeps the full
    reservation rather than pricing a count it cannot split."""
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "completion_tokens_details": {"reasoning_tokens": 101},
    }
    fake = OpenRouterFake(
        reply(completion(usage=usage)),
        zdr=reply(zdr_payload(pricing={"internal_reasoning": "0.00005"})),
    )
    p = provider(fake)
    p.complete(SMALL)
    assert "actual unknown (counted at the reservation)" in p.usage_lines()[1]
    assert p.budget.held_usd() == Decimal(0)
    assert p.budget.billed_usd() == p.budget.committed_usd()


def test_reservation_uses_the_highest_price_tier_and_cache_writes():
    terms = parse_model_terms(catalog(input_cache_write="0.00001"), MODEL_ID)
    assert terms.input_rate == Decimal("0.00001")
    assert terms.prompt_rate == Decimal("0.000006")
    assert terms.completion_rate == Decimal("0.0000225")
    worst = worst_case_usd(1000, terms, CallLimits())
    assert worst == Decimal("0.01") + Decimal("0.54")


def test_a_call_with_no_reported_actual_stays_at_its_reservation():
    """A served call with no actual and a timeout both keep the
    reservation on the in-review cap (D43, D58 item 5). Only the timeout
    is a hold: the served call is a bill at its reservation (D93).
    Kills a release that drops the unknown-cost case, and a settle that
    marks every actual-less call held."""
    budget = ReviewBudget(CallLimits())
    served = budget.reserve(Decimal("1.40"))
    budget.settle(served, "ok")
    assert budget.held_usd() == Decimal(0)
    assert budget.billed_usd() == Decimal("1.40")
    budget.hold(budget.reserve(Decimal("1.40")), "transport error: timed out")
    with pytest.raises(BudgetRefusedError, match="over \\$3.00"):
        budget.reserve(Decimal("0.21"))
    budget.reserve(Decimal("0.20"))
    assert budget.committed_usd() == Decimal("3.00")
    assert budget.held_usd() == Decimal("1.40")
    assert budget.billed_usd() == Decimal("1.40")


def test_a_released_non_200_does_not_count_toward_the_cap():
    """Issue #797: `release` settles the call at $0, so refused answers
    do not fill the review's dollar cap. Two refusals at $1.40 plus a
    third reservation of $1.40 pass $3 if the refusals were still held,
    and fit when they settled at $0. Kills `release` implemented as
    `settle` without an actual."""
    budget = ReviewBudget(CallLimits())
    for _ in range(2):
        record = budget.reserve(Decimal("1.40"))
        ReviewBudget.release(record, "HTTP 402")
    budget.reserve(Decimal("1.40"))
    assert budget.committed_usd() == Decimal("1.40")
    assert budget.held_usd() == Decimal(0)


def test_a_one_shot_settle_above_its_reservation_is_flagged():
    """Round-1 review of #757, Minor 1: the one-shot budget's settle keeps
    its accounting and flags a cost above the call's own reservation on
    the record's usage line -- the same tripwire the agentic `Spend`
    records, so a provider billing past the priced worst case is visible
    on either path. A settle at the reservation is not an overrun."""
    budget = ReviewBudget(CallLimits())
    record = budget.reserve(Decimal("0.50"))
    ReviewBudget.settle(record, "ok", Decimal("0.75"), "tokens in=1 out=1")
    assert record.actual_usd == Decimal("0.75")
    assert (
        "settled $0.7500 above its $0.5000 reservation; D82's tripwire" in record.usage
    )
    assert "tokens in=1 out=1" in record.usage
    at_bound = ReviewBudget(CallLimits())
    at = at_bound.reserve(Decimal("0.50"))
    ReviewBudget.settle(at, "ok", Decimal("0.50"), "tokens in=1 out=1")
    assert "above its" not in at.usage
    unpriced = ReviewBudget(CallLimits())
    no_cost = unpriced.reserve(Decimal("0.50"))
    ReviewBudget.settle(no_cost, "ok", None, "tokens in=1 out=1")
    assert "above its" not in no_cost.usage


def test_settled_actuals_replace_reservations():
    budget = ReviewBudget(CallLimits())
    record = budget.reserve(Decimal("2.90"))
    budget.settle(record, "ok", Decimal("0.10"))
    budget.reserve(Decimal("2.90"))
    assert budget.committed_usd() == Decimal("3.00")


def test_an_oversized_response_is_a_bill_not_a_hold():
    """`ResponseTooLargeError` is raised after the body arrived
    (`http._read`). On the one-shot path that is a served call, so the
    reservation is the bill and not a hold (D43). Kills catching it in
    the transport `hold` branch (round-2 review of #799)."""
    from atlas_reviewer.ports import ResponseTooLargeError

    fake = OpenRouterFake(
        *[ResponseTooLargeError("response exceeded 50 bytes") for _ in range(5)]
    )
    p = provider(fake)
    with pytest.raises(ResponseTooLargeError):
        p.complete(SMALL)
    assert p.budget.calls
    assert p.budget.held_usd() == Decimal(0)
    assert p.budget.billed_usd() == p.budget.committed_usd()
    assert p.budget.billed_usd() > 0
    assert all(record.held is False for record in p.budget.calls)


def test_a_timeout_keeps_its_reservation_and_the_key_credit_caps_the_retry():
    """A request that was written and never answered keeps its reservation
    (D58 item 5). The key's remaining credit still counts that hold, so
    the retry is refused before it is sent. Kills the mutant that
    releases a timeout at $0, which would send the retry."""
    fake = OpenRouterFake(
        BoundaryError("timed out"),
        reply(completion()),
        key=reply(key_status(remaining=0.60)),
    )
    p = provider(fake)
    with pytest.raises(BoundaryError, match="timed out"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 1
    assert any("over $0.60" in line for line in p.usage_lines())
    assert p.budget.held_usd() == p.budget.calls[0].reserved_usd
    assert p.budget.committed_usd() == p.budget.held_usd()


@pytest.mark.parametrize("status", [402, 429])
def test_a_refused_answer_settles_at_zero(status):
    """Issue #797: a non-200 answer is not spend. An all-402 stub stops
    after one send (a key refusal is not retried); an all-429 stub uses
    the call cap. Both leave committed and held at $0, so the picker
    spend the review seeds is (n, 0, 0). Kills `settle` without an actual
    on the terminal branch (402) and on the retryable branch (429), each
    of which booked the refusal at its reservation."""
    from atlas_reviewer.cli import _picker_spend

    fake = OpenRouterFake(*[reply({}, status=status) for _ in range(5)])
    p = provider(fake)
    with pytest.raises(BoundaryError):
        p.complete(SMALL)
    n = 1 if status == 402 else 3
    assert len(p.budget.calls) == n
    assert p.budget.committed_usd() == Decimal(0)
    assert p.budget.held_usd() == Decimal(0)
    assert _picker_spend(p) == (n, Decimal(0), Decimal(0))


def test_worst_case_over_the_key_remaining_credit_is_never_sent():
    fake = OpenRouterFake(reply(completion()), key=reply(key_status(remaining=0.10)))
    with pytest.raises(BudgetRefusedError, match="over \\$0.10"):
        provider(fake).complete(SMALL)
    assert fake.chat_requests() == []


# --- token bounds --------------------------------------------------------------


@pytest.mark.parametrize(
    "prompt,zdr_kwargs,match",
    [
        (Prompt("s", "x" * 200_001), {}, "input cap"),
        (SMALL, {"max_completion_tokens": 8000}, "completion limit"),
        (SMALL, {"context_length": 20_000}, "context"),
    ],
)
def test_token_bounds_are_checked_before_sending(prompt, zdr_kwargs, match):
    fake = OpenRouterFake(reply(completion()), zdr=reply(zdr_payload(**zdr_kwargs)))
    with pytest.raises(BudgetRefusedError, match=match):
        provider(fake).complete(prompt)
    assert fake.chat_requests() == []


def test_prompt_token_room_is_what_still_fits_in_the_context():
    """The room a later step sizes a diff part against. The input cap wins
    when it is the tighter of the two bounds."""
    assert prompt_token_room(CallLimits()) == 176_000
    assert prompt_token_room(CallLimits(), context_tokens=100_000) == 76_000
    tight = CallLimits(
        max_input_tokens=50_000, max_output_tokens=30_000, reasoning_max_tokens=1_000
    )
    assert prompt_token_room(tight) == 50_000


def test_limits_reject_nonsense():
    for bad in (
        {"max_calls": 0},
        {"max_calls": 4},
        {"budget_usd": Decimal(0)},
        {"budget_usd": Decimal("3.01")},
        {"max_output_tokens": 100},
    ):
        with pytest.raises(ValueError):
            CallLimits(**bad)


# --- fail closed on unknown pricing -----------------------------------------


@pytest.mark.parametrize(
    "model,match",
    [
        (reply({}, status=404), "HTTP 404"),
        (reply(b"<html>"), "non-JSON"),
        (reply(b'{"a": "\xff"}'), "non-JSON"),
        *((reply(raw.encode()), "non-JSON") for raw in UNREADABLE_JSON.values()),
        (reply([]), "non-object"),
        (reply({"data": "x"}), "no data object"),
        (reply(catalog(prompt="-1")), "unknown"),
        (reply(catalog(prompt=None)), "pricing.prompt is missing"),
        (reply(catalog(completion="free")), "not a number"),
        (reply(catalog(completion=True)), "not a number"),
        (reply(catalog(completion="NaN")), "non-finite"),
        (reply(catalog(overrides={"prompt": "1"})), "overrides"),
        (reply(catalog(overrides=[{"completion": "-1"}])), "unknown"),
        (
            reply({"data": {**catalog()["data"], "id": "anthropic/other"}}),
            "not 'anthropic",
        ),
        (reply({"data": {**catalog()["data"], "pricing": None}}), "no pricing object"),
        (
            reply({"data": {**catalog()["data"], "context_length": None}}),
            "context_length",
        ),
        (
            reply({"data": {**catalog()["data"], "top_provider": None}}),
            "max_completion_tokens",
        ),
    ],
)
def test_unknown_or_unparseable_pricing_refuses_before_any_call(model, match):
    fake = OpenRouterFake(reply(completion()), model=model)
    with pytest.raises(PricingUnknownError, match=match):
        provider(fake).complete(SMALL)
    assert fake.chat_requests() == []


# --- key-limit preflight -------------------------------------------------------


@pytest.mark.parametrize(
    "key,match",
    [
        (reply(key_status(remaining=0)), "no credit remaining"),
        (reply(key_status(remaining=None)), "limit_remaining"),
        (reply({}, status=401), "HTTP 401"),
        (reply(b"nope"), "non-JSON"),
        (reply({"data": None}), "no data object"),
    ],
)
def test_preflight_refuses_a_key_with_no_credit_or_an_unreadable_status(key, match):
    """The refusals no key ceiling governs: a key with no credit left,
    an unreadable remaining figure, and an unreadable status."""
    fake = OpenRouterFake(key=key)
    with pytest.raises(PricingUnknownError, match=match):
        OpenRouterProvider(fake, KEY).preflight()
    assert [r[1] for r in fake.requests] == [f"{API}/key"]
    assert fake.requests[0][2]["Authorization"] == f"Bearer {KEY}"


def test_preflight_without_a_ceiling_takes_a_high_or_unlimited_key():
    """D1106: with no ceiling configured, the key's own credit limit is
    not checked -- high or unlimited passes, and the per-review budgets
    (calls and dollars) remain the spend control. Fails on revert,
    where the $5.00 default refused every one of these keys."""
    for limit in (5.01, 100):
        status = OpenRouterProvider(
            OpenRouterFake(key=reply(key_status(limit=limit, remaining=limit))),
            KEY,
        ).preflight()
        assert status.limit == Decimal(str(limit))
        assert status.limit_remaining == Decimal(str(limit))
    unlimited = OpenRouterProvider(
        OpenRouterFake(key=reply(key_status(limit=None, remaining=None))),
        KEY,
    ).preflight()
    assert unlimited.limit is None
    assert unlimited.limit_remaining is None


def test_preflight_with_a_ceiling_refuses_a_key_over_it_or_unlimited():
    """The opt-in ceiling keeps the refusals it had: a key over the
    ceiling, and an unlimited key, which has no answer to a ceiling at
    all."""
    for key in (
        reply(key_status(limit=5.01)),
        reply(key_status(limit=100, remaining=100)),
        reply(key_status(limit=None, remaining=None)),
    ):
        fake = OpenRouterFake(key=key)
        with pytest.raises(PricingUnknownError, match="key ceiling"):
            OpenRouterProvider(fake, KEY, key_ceiling=Decimal("5.00")).preflight()
        assert [r[1] for r in fake.requests] == [f"{API}/key"]


def test_a_raised_ceiling_accepts_that_key_and_names_the_setting_past_it():
    accepted = OpenRouterProvider(
        OpenRouterFake(key=reply(key_status(limit=25))),
        KEY,
        key_ceiling=Decimal(25),
    ).preflight()
    assert accepted.limit == Decimal(25)
    with pytest.raises(PricingUnknownError, match=r"\$25.01 is over the \$25") as exc:
        OpenRouterProvider(
            OpenRouterFake(key=reply(key_status(limit=25.01))),
            KEY,
            key_ceiling=Decimal(25),
        ).preflight()
    text = str(exc.value)
    assert "--key-ceiling-usd" in text
    assert "ATLAS_KEY_CEILING_USD" in text


def test_preflight_accepts_a_five_dollar_key():
    status = OpenRouterProvider(OpenRouterFake(), KEY).preflight()
    assert status == parse_key_status(key_status())
    assert status.counts_byok is True


@pytest.mark.parametrize("flag", [False, None, _OMIT], ids=["false", "null", "absent"])
def test_preflight_accepts_a_key_that_does_not_count_byok_spend(flag):
    """A website key leaves `include_byok_in_limit` false or absent. The
    other refusals (no limit, over $5, no credit left) still apply."""
    fake = OpenRouterFake(key=reply(key_status(include_byok_in_limit=flag)))
    status = OpenRouterProvider(fake, KEY).preflight()
    assert status.counts_byok is False
    assert status.limit == Decimal(5)
    assert [r[1] for r in fake.requests] == [f"{API}/key"]


def test_key_status_is_read_only_by_the_preflight_so_a_lagging_counter_cannot_mismatch():
    fake = OpenRouterFake(reply(completion()))
    p = provider(fake)
    p.complete(SMALL)
    key_reads = [r for r in fake.requests if r[1] == f"{API}/key"]
    assert len(key_reads) == 1
    assert fake.requests.index(key_reads[0]) == 0


def test_recorded_spend_comes_from_the_response_even_when_the_key_counter_reads_zero():
    zero_usage_key = reply(key_status(usage=0))
    fake = OpenRouterFake(
        reply(
            completion(usage={"prompt_tokens": 5, "completion_tokens": 5, "cost": 0.17})
        ),
        key=zero_usage_key,
    )
    p = provider(fake)
    p.complete(SMALL)
    assert any("$0.1700" in line for line in p.usage_lines())


def test_no_inference_without_a_passed_preflight():
    fake = OpenRouterFake(reply(completion()))
    with pytest.raises(BudgetRefusedError, match="preflight has not passed"):
        OpenRouterProvider(fake, KEY).complete(SMALL)
    assert fake.requests == []


# --- responses -----------------------------------------------------------------


def test_byok_upstream_cost_counts_toward_the_review_ceiling():
    """usage.cost on a BYOK call is OpenRouter's fee. The upstream charge
    is what the $3 ceiling has to see."""
    usage = {
        "prompt_tokens": 150_000,
        "completion_tokens": 100,
        "cost": "0.05",
        "is_byok": True,
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    fake = OpenRouterFake(
        *[reply(completion(usage=usage)) for _ in range(3)],
        key=reply(key_status(include_byok_in_limit=True)),
    )
    p = provider(fake)
    assert p.complete(SMALL) == "review text"
    assert p.complete(SMALL) == "review text"
    with pytest.raises(BudgetRefusedError, match="over \\$3.00"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 2
    assert p.budget.committed_usd() == Decimal("2.62")


def test_a_byok_call_without_an_upstream_cost_keeps_its_reservation():
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": True,
    }
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert "actual unknown (counted at the reservation)" in p.usage_lines()[1]
    assert "BYOK upstream cost not reported" in p.usage_lines()[1]
    assert p.budget.held_usd() == Decimal(0)
    assert p.budget.billed_usd() == p.budget.committed_usd()


def test_an_unreadable_upstream_cost_keeps_the_reservation():
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "cost_details": {"upstream_inference_cost": "nope"},
    }
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert "actual unknown (counted at the reservation)" in p.usage_lines()[1]
    assert p.budget.held_usd() == Decimal(0)
    assert p.budget.billed_usd() == p.budget.committed_usd()


def test_an_accepted_call_with_no_upstream_field_settles_usage_cost():
    """A missing upstream field keeps the reservation only when is_byok
    is true. An accepted call that omits the field settles usage.cost."""
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "cost": "0.05"}
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd == Decimal("0.05")


def _no_byok_provider(usage, *, flag=False):
    fake = OpenRouterFake(
        reply(completion(usage=usage)),
        reply(completion()),
        key=reply(key_status(include_byok_in_limit=flag)),
    )
    return provider(fake), fake


def test_a_byok_response_keeps_its_upstream_cost_when_no_byok_mode_refuses_it():
    """The review stops. The call is still settled: a reported upstream
    charge counts, so the cap does not forget the spend."""
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": True,
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    p, fake = _no_byok_provider(usage)
    with pytest.raises(ByokRefusedError, match="usage.is_byok is true"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 1
    assert fake.chat  # the next reply was not consumed
    assert p.budget.committed_usd() == Decimal("1.31")


@pytest.mark.parametrize("flag", [None, "false", 0, []])
def test_a_non_boolean_is_byok_is_refused_and_keeps_the_reservation(flag):
    """Only boolean false is non-BYOK. Null, a string, a number, or a list
    is not that value, so the review stops and the reservation stands."""
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": flag,
    }
    p, fake = _no_byok_provider(usage)
    with pytest.raises(ByokRefusedError, match="is not false"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 1
    assert fake.chat  # the next reply was not consumed
    assert p.budget.calls[0].actual_usd is None
    assert "counted at the reservation" in p.usage_lines()[1]


def test_a_missing_is_byok_field_is_refused_and_keeps_the_reservation():
    """Fail closed. The usage cookbook's Chat Completions example omits
    `is_byok`, so absence is not proof the call was non-BYOK. With no
    upstream charge to read, the full reservation stays counted."""
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "cost": "0.05"}
    p, fake = _no_byok_provider(usage)
    with pytest.raises(ByokRefusedError, match="no is_byok field"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 1
    assert p.budget.calls[0].actual_usd is None
    assert "counted at the reservation" in p.usage_lines()[1]


def test_an_explicit_non_byok_response_is_accepted_when_the_flag_is_off():
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": False,
    }
    p, fake = _no_byok_provider(usage)
    assert p.complete(SMALL) == "review text"
    assert len(fake.chat_requests()) == 1
    assert p.budget.committed_usd() == Decimal("0.05")


def _non_byok_usage(upstream):
    return {
        "prompt_tokens": 36_614,
        "completion_tokens": 576,
        "cost": "0.0790",
        "is_byok": False,
        "cost_details": {"upstream_inference_cost": upstream},
    }


@pytest.mark.parametrize("upstream", ["0.0790", "0.0120"])
def test_a_non_byok_call_settles_usage_cost_when_upstream_is_not_larger(upstream):
    """PR #585 settled twice the key charge by adding this field. An
    upstream amount equal to usage.cost (the live case) or below it is not
    added, and the budget line names the raw value."""
    p = provider(OpenRouterFake(reply(completion(usage=_non_byok_usage(upstream)))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd == Decimal("0.0790")
    assert (
        f"(upstream {upstream!r} reported, not added: is_byok false)"
        in p.usage_lines()[1]
    )


@pytest.mark.parametrize("upstream", ["0.0791", "0.1580", "1.26"])
def test_a_non_byok_call_settles_the_larger_upstream_cost(upstream):
    """If the upstream amount exceeds usage.cost the response is ambiguous,
    so the call is settled at the larger figure and never below it."""
    p = provider(OpenRouterFake(reply(completion(usage=_non_byok_usage(upstream)))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd == Decimal(upstream)
    assert (
        f"(upstream {upstream!r} exceeds usage.cost {Decimal('0.0790')}:"
        " settled at upstream)" in p.usage_lines()[1]
    )


def test_a_non_byok_call_with_a_null_upstream_settles_usage_cost():
    p = provider(OpenRouterFake(reply(completion(usage=_non_byok_usage(None)))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd == Decimal("0.0790")
    assert "(upstream None reported, not added" in p.usage_lines()[1]


@pytest.mark.parametrize("upstream", ["not-a-number", "-1", -1, {}, [], True])
def test_a_non_byok_call_with_an_unreadable_upstream_keeps_the_reservation(upstream):
    """A present, non-null upstream value that cannot be read is ambiguous,
    so the full reservation stays counted, as it does for any other flag."""
    p = provider(OpenRouterFake(reply(completion(usage=_non_byok_usage(upstream)))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd is None
    assert "counted at the reservation" in p.usage_lines()[1]
    assert f"(upstream {upstream!r} unreadable)" in p.usage_lines()[1]


def test_a_long_unreadable_upstream_value_is_cut_in_the_settlement_line():
    raw = "x" * 1000
    p = provider(OpenRouterFake(reply(completion(usage=_non_byok_usage(raw)))))
    p.complete(SMALL)
    line = p.usage_lines()[1]
    shown = repr(raw)[:200]
    assert p.budget.calls[0].actual_usd is None
    assert f"(upstream {shown} unreadable)" in line


_MISSING = object()


@pytest.mark.parametrize(
    "flag",
    [True, "false", 0, _MISSING],
    ids=["True", "false", "0", "missing"],
)
def test_a_null_upstream_keeps_the_reservation_unless_explicitly_non_byok(flag):
    """Null is an absent upstream only when is_byok is boolean false.
    True, a non-boolean flag, or a missing field keeps the reservation."""
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "cost_details": {"upstream_inference_cost": None},
    }
    if flag is not _MISSING:
        usage["is_byok"] = flag
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd is None


@pytest.mark.parametrize("flag", ["false", 0, None])
def test_a_non_boolean_is_byok_still_adds_a_reported_upstream_cost(flag):
    """Anything other than boolean false still adds upstream, so an
    unlabelled call cannot under-count."""
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": flag,
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert p.budget.calls[0].actual_usd == Decimal("1.31")


def test_a_non_byok_call_priced_from_tokens_does_not_add_upstream():
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "is_byok": False,
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    # 1000 x 0.000006 + 100 x 0.0000225, and not that sum plus 1.26.
    assert p.budget.calls[0].actual_usd == Decimal("0.00825")


def test_a_refused_unlabelled_call_still_adds_its_upstream_cost():
    """The refusal path settles before it stops the review. A non-boolean
    flag is not proof the cost already includes the provider charge."""
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "is_byok": "false",
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    p, _fake = _no_byok_provider(usage)
    with pytest.raises(ByokRefusedError, match="is not false"):
        p.complete(SMALL)
    assert p.budget.calls[0].actual_usd == Decimal("1.31")


def test_an_upstream_cost_is_added_when_the_call_is_not_marked_byok():
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "cost": "0.05",
        "cost_details": {"upstream_inference_cost": "1.26"},
    }
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert p.budget.committed_usd() == Decimal("1.31")


def test_actual_cost_and_usage_are_recorded():
    usage = {"prompt_tokens": 120, "completion_tokens": 40, "cost": "0.0123",
             "completion_tokens_details": {"reasoning_tokens": 7}}  # fmt: skip
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    line = p.usage_lines()[1]
    assert "actual $0.0123" in line
    assert "tokens in=120 out=40 reasoning=7" in line


def test_fallback_cost_includes_a_separate_reasoning_charge():
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "completion_tokens_details": {"reasoning_tokens": 40},
    }
    fake = OpenRouterFake(
        reply(completion(usage=usage)),
        zdr=reply(zdr_payload(pricing={"internal_reasoning": "0.00005"})),
    )
    p = provider(fake)
    p.complete(SMALL)
    # 1000 x 0.000006 + (100 - 40) x 0.0000225 + 40 x 0.00005 -- the
    # reported reasoning count is the subset of the completion count it
    # sits in (issue #750), so the same 40 tokens are not priced at both
    # rates the way the old sum priced them.
    assert p.budget.committed_usd() == Decimal("0.00935")
    assert "cost computed at the highest endpoint rates" in p.usage_lines()[1]


def test_refusals_before_a_call_are_reported_and_not_counted_as_calls():
    bare = OpenRouterProvider(OpenRouterFake(reply(completion())), KEY)
    with pytest.raises(BudgetRefusedError, match="preflight has not passed"):
        bare.complete(SMALL)
    assert bare.usage_lines()[-1].endswith("0 of 3 calls used")
    assert any(
        "refused: " in line and "preflight" in line for line in bare.usage_lines()
    )

    unpriced = provider(
        OpenRouterFake(reply(completion()), model=reply(catalog(prompt=None)))
    )
    with pytest.raises(PricingUnknownError, match="pricing.prompt is missing"):
        unpriced.complete(SMALL)
    assert unpriced.usage_lines()[-1].endswith("0 of 3 calls used")
    assert any(
        "refused: pricing.prompt is missing" in line for line in unpriced.usage_lines()
    )

    bounded = provider(
        OpenRouterFake(
            reply(completion()),
            zdr=reply(zdr_payload(context_length=20_000)),
        )
    )
    with pytest.raises(BudgetRefusedError, match="context"):
        bounded.complete(SMALL)
    assert bounded.usage_lines()[-1].endswith("0 of 3 calls used")
    assert any(
        line.startswith("refused:") and "context" in line
        for line in bounded.usage_lines()
    )


def test_cost_is_computed_from_catalog_rates_when_not_reported():
    usage = {"prompt_tokens": 1000, "completion_tokens": 100}
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert "actual $0.0082" in p.usage_lines()[1]
    assert "cost computed at the highest endpoint rates" in p.usage_lines()[1]


@pytest.mark.parametrize(
    "usage", [{}, {"prompt_tokens": -1_000_000, "completion_tokens": 5}]
)
def test_missing_usage_keeps_the_reservation_as_spent(usage):
    """A 200 whose body has no usable usage was served. The reservation
    is the bill, not a hold, so the figure the daily ledger records is
    the reservation (round-1 review of #799). Kills settling that call
    with hold set."""
    p = provider(OpenRouterFake(reply(completion(usage=usage))))
    p.complete(SMALL)
    assert "actual unknown (counted at the reservation)" in p.usage_lines()[1]
    assert p.budget.held_usd() == Decimal(0)
    assert p.budget.billed_usd() == p.budget.committed_usd()
    assert p.budget.billed_usd() > 0


@pytest.mark.parametrize(
    "response,match",
    [
        (completion(model="openai/gpt-5"), "served 'openai/gpt-5'"),
        (completion(model=None), "served None"),
        (completion(model=f"{MODEL_ID}-turbo"), "-turbo'"),
        (completion(model=f"{MODEL_ID}-20261001x"), "20261001x'"),
        (completion(text="  "), "no review text"),
        ({"model": MODEL_ID, "choices": []}, "no review text"),
    ],
)
def test_substituted_models_and_empty_reviews_are_rejected_without_retry(
    response, match
):
    fake = OpenRouterFake(reply(response), reply(completion()))
    with pytest.raises(BoundaryError, match=match):
        provider(fake).complete(SMALL)
    assert len(fake.chat_requests()) == 1


@pytest.mark.parametrize("finish", ["error", "content_filter", None, "tool_calls"])
def test_only_a_stop_finish_is_accepted(finish):
    fake = OpenRouterFake(reply(completion(finish=finish)), reply(completion()))
    p = provider(fake)
    with pytest.raises(BoundaryError, match="did not finish"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 1
    shown = "None" if finish is None else finish
    assert f"incomplete review (finish_reason={shown})" in p.usage_lines()[1]
    assert "actual $0.0123" in p.usage_lines()[1]


def test_a_review_cut_at_the_output_limit_is_settled_and_rejected():
    fake = OpenRouterFake(reply(completion(finish="length")), reply(completion()))
    p = provider(fake)
    with pytest.raises(BoundaryError, match="output-token limit"):
        p.complete(SMALL)
    assert len(fake.chat_requests()) == 1
    line = p.usage_lines()[1]
    assert "incomplete review (finish_reason=length)" in line
    assert "actual $0.0123" in line


def test_dated_variant_of_the_pinned_model_is_accepted():
    fake = OpenRouterFake(reply(completion(model=f"{MODEL_ID}-20261001")))
    assert provider(fake).complete(SMALL) == "review text"


@pytest.mark.parametrize(
    "body",
    [b"<html>", b'{"a": "\xff"}', *(raw.encode() for raw in UNREADABLE_JSON.values())],
    ids=["html", "not utf-8", *UNREADABLE_JSON],
)
def test_unparseable_completion_is_settled_and_raised(body):
    p = provider(OpenRouterFake(reply(body)))
    with pytest.raises(BoundaryError, match="non-JSON"):
        p.complete(SMALL)
    assert "unparseable response" in p.usage_lines()[1]
    # Served and unpriced: the reservation stays as the bill (D43).
    (record,) = p.budget.calls
    assert (record.actual_usd, record.held) == (None, False)


def test_max_price_is_the_pinned_endpoints_highest_price_not_the_catalog_headline():
    """GLM-5.3's catalog headline was $0.084/$3.60 per million and Fireworks
    was $1.40/$4.40. OpenRouter's max_price filter dropped the pin."""
    headline = catalog(prompt="0.000000084", completion="0.0000036", overrides=[])
    rows = zdr_payload(
        providers=("fireworks",),
        pricing={"prompt": "0.0000014", "completion": "0.0000044"},
    )
    fake = OpenRouterFake(
        reply(completion()),
        model=reply(headline),
        zdr=reply(rows),
    )
    adapter = OpenRouterProvider(fake, KEY, providers=("fireworks",))
    adapter.preflight()
    adapter.complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["provider"]["only"] == ["fireworks"]
    assert sent["provider"]["allow_fallbacks"] is False
    assert sent["provider"]["data_collection"] == "deny"
    assert sent["provider"]["zdr"] is True
    assert sent["provider"]["max_price"] == {"prompt": 1.4, "completion": 4.4}
    assert "zdr required: true" in adapter.usage_lines()[0]
    assert "cache_control: true" in adapter.usage_lines()[0]


def test_two_pinned_rows_price_the_dearest_and_not_the_catalog_headline():
    cheap = with_terms(
        {
            "model_id": MODEL_ID,
            "tag": "deepinfra/fp8",
            "safety_retention": False,
            "supported_parameters": ["max_tokens"],
            "pricing": endpoint_price(prompt="0.0000002", completion="0.0000008"),
        }
    )
    dear = with_terms(
        {
            "model_id": MODEL_ID,
            "tag": "deepinfra/fp4",
            "safety_retention": False,
            "supported_parameters": ["max_tokens"],
            "pricing": endpoint_price(prompt="0.0000014", completion="0.0000044"),
        }
    )
    fake = OpenRouterFake(
        reply(completion()),
        model=reply(
            catalog(prompt="0.000000084", completion="0.0000036", overrides=[])
        ),
        zdr=reply({"data": [cheap, dear]}),
    )
    adapter = OpenRouterProvider(
        fake, KEY, providers=("deepinfra/fp8", "deepinfra/fp4")
    )
    adapter.preflight()
    adapter.complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["provider"]["max_price"] == {"prompt": 1.4, "completion": 4.4}
    assert sent["provider"]["only"] == ["deepinfra/fp8", "deepinfra/fp4"]


def test_a_context_smaller_than_the_catalog_refuses_the_one_shot_cap():
    fake = OpenRouterFake(
        reply(completion()),
        zdr=reply(zdr_payload(context_length=16_384, max_completion_tokens=8_192)),
    )
    adapter = provider(fake)
    with pytest.raises(BudgetRefusedError, match="completion limit"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_an_endpoint_row_without_a_price_is_refused_before_a_call():
    payload = zdr_payload(providers=("amazon-bedrock",))
    del payload["data"][0]["pricing"]
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    with pytest.raises(PricingUnknownError, match="no pricing object"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_zdr_stays_on_by_default_and_can_be_turned_off():
    on = OpenRouterFake(reply(completion()))
    required = provider(on)
    required.complete(SMALL)
    pinned = json.loads(on.chat_requests()[0][3])
    assert pinned["provider"]["zdr"] is True
    assert pinned["provider"]["data_collection"] == "deny"
    assert pinned["provider"]["allow_fallbacks"] is False
    # Caching is the Anthropic breakpoint, not the ZDR switch. The default
    # rows do not list cache_control, and the request still sends it.
    assert pinned["cache_control"] == {"type": "ephemeral"}
    assert [url for _m, url, _h, _b in on.requests if url.endswith("/endpoints/zdr")]

    off_rows = {
        "data": {
            "id": MODEL_ID,
            "endpoints": [
                {
                    "tag": "amazon-bedrock",
                    "provider_name": "Amazon Bedrock",
                    "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                    "context_length": 1_000_000,
                    "max_completion_tokens": 64_000,
                    "supported_parameters": ["reasoning", "max_tokens"],
                }
            ],
        }
    }
    off = OpenRouterFake(reply(completion()), endpoints=reply(off_rows))
    relaxed = OpenRouterProvider(off, KEY)
    relaxed.configure(model_route({}, providers="amazon-bedrock", require_zdr=False))
    relaxed.preflight()
    relaxed.complete(SMALL)
    sent = json.loads(off.chat_requests()[0][3])
    assert "zdr" not in sent["provider"]
    assert sent["provider"]["data_collection"] == "deny"
    assert sent["provider"]["allow_fallbacks"] is False
    assert sent["provider"]["only"] == ["amazon-bedrock"]
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["provider"]["max_price"] == {"prompt": 3.0, "completion": 15.0}
    urls = [url for _m, url, _h, _b in off.requests]
    assert f"{API}/models/{MODEL_ID}/endpoints" in urls
    assert f"{API}/endpoints/zdr" in urls
    assert "zdr required: false" in relaxed.usage_lines()[0]
    assert "cache_control: true" in relaxed.usage_lines()[0]


def test_a_display_name_next_to_a_different_tag_is_still_selected():
    """Live rows carry both. `provider_name` is not another spelling of `tag`."""
    payload = zdr_payload(providers=("amazon-bedrock",))
    row = payload["data"][0]
    assert row["tag"] == "amazon-bedrock"
    assert row["provider_name"] == "Amazon Bedrock"
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    adapter.complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["provider"]["only"] == ["amazon-bedrock"]


def test_served_provider_slugs_reads_a_row_tag_and_its_display_name():
    """The served response's provider text reaches the slug through the
    selected rows' own two spellings, and nothing else matches: the
    match is equality, so a lookalike host, a case variant, or a
    whitespace-padded text is off the route, however close it reads."""
    rows = [with_terms({"tag": "amazon-bedrock"}), with_terms({"tag": "deepinfra/fp8"})]
    assert served_provider_slugs(rows, "amazon-bedrock") == ("amazon-bedrock",)
    assert served_provider_slugs(rows, "Amazon Bedrock") == ("amazon-bedrock",)
    assert served_provider_slugs(rows, "DeepInfra") == ("deepinfra/fp8",)
    # The lookalike, the case variant, and the padded text name no row:
    # a prefix or case-insensitive match would admit a host the route
    # never selected.
    assert served_provider_slugs(rows, "amazon-bedrock-evil") == ()
    assert served_provider_slugs(rows, "amazon-bedrock/eu-west-1") == ()
    assert served_provider_slugs(rows, "AMAZON-BEDROCK") == ()
    assert served_provider_slugs(rows, " amazon-bedrock") == ()
    assert served_provider_slugs(rows, "amazon bedrock") == ()
    assert served_provider_slugs(rows, "") == ()
    assert served_provider_slugs(rows, None) == ()


def test_a_display_name_several_rows_share_names_all_of_them():
    """A regional family's display name is one text for several slugs:
    the tuple carries each, and the reader of it decides what an
    ambiguous match is worth."""
    rows = [with_terms({"tag": "deepinfra/fp8"}), with_terms({"tag": "deepinfra/fp4"})]
    assert served_provider_slugs(rows, "DeepInfra") == (
        "deepinfra/fp8",
        "deepinfra/fp4",
    )


def test_the_provider_maps_a_served_provider_through_its_loaded_rows():
    """The guard reads the mapping off the provider that served the call:
    the route's own slugs, and the served text through the selected rows
    the endpoint list loaded. Before any list is read there are no rows
    and nothing maps, and a text no selected row names maps to nothing
    either -- the route pinned one endpoint, so its rows are that
    endpoint's alone."""
    fake = OpenRouterFake(reply(completion()), zdr=reply(zdr_payload()))
    adapter = OpenRouterProvider(fake, KEY)
    assert adapter.served_slugs("Amazon Bedrock") == ()
    adapter.preflight()
    adapter.load_terms()
    assert adapter.route_slugs() == ANTHROPIC_PINNED_PROVIDERS
    assert adapter.served_slugs("Amazon Bedrock") == ()
    assert adapter.served_slugs("Google") == ("google-vertex/global",)
    assert adapter.served_slugs("DeepInfra") == ()


def test_a_row_with_no_tag_is_not_selected_by_its_display_name():
    payload = zdr_payload(providers=("amazon-bedrock",))
    del payload["data"][0]["tag"]
    payload["data"][0]["provider_name"] = "amazon-bedrock"
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="no ZDR row"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_an_endpoint_override_raises_max_price_the_reservation_and_the_fallback():
    rows = zdr_payload(
        providers=("amazon-bedrock",),
        pricing={
            "prompt": "0.000001",
            "completion": "0.000002",
            "input_cache_write": None,
            "overrides": [
                {
                    "prompt": "0.000005",
                    "completion": "0.000010",
                    "min_prompt_tokens": 100_000,
                }
            ],
        },
    )
    usage = {"prompt_tokens": 1000, "completion_tokens": 100, "is_byok": False}
    fake = OpenRouterFake(reply(completion(usage=usage)), zdr=reply(rows))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    terms, _selected = adapter.load_terms()
    assert (terms.prompt_rate, terms.completion_rate) == (
        Decimal("0.000005"),
        Decimal("0.000010"),
    )
    assert worst_case_usd(1000, terms, CallLimits()) == Decimal("0.245")
    adapter.complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["provider"]["max_price"] == {"prompt": 5.0, "completion": 10.0}
    assert adapter.budget.calls[0].actual_usd == Decimal("0.006")
    assert "max_price prompt 5.0 completion 10.0" in adapter.usage_lines()[0]
    assert "amazon-bedrock" in adapter.usage_lines()[0]


def test_zdr_off_still_refuses_a_safety_retention_tag_unless_opted_in():
    model = "google/gemini-3.8-flash"
    listed = catalog()
    listed["data"]["id"] = model
    endpoints = {
        "data": {
            "id": model,
            "endpoints": [
                {
                    "tag": "google-vertex/global",
                    "provider_name": "Google",
                    "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                    "context_length": 1_000_000,
                    "max_completion_tokens": 64_000,
                    "supported_parameters": ["max_tokens"],
                }
            ],
        }
    }
    marked = zdr_payload(
        model, ("google-vertex/global",), safety=True, parameters=["max_tokens"]
    )

    def opened(zdr_reply):
        return OpenRouterFake(
            reply(completion(model=model)),
            model=reply(listed),
            zdr=zdr_reply,
            endpoints=reply(endpoints),
        )

    blocked = opened(reply(marked))
    adapter = OpenRouterProvider(blocked, KEY)
    adapter.configure(
        model_route(
            {},
            model=model,
            providers="google-vertex/global",
            require_zdr=False,
        )
    )
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="Safety Retention"):
        adapter.complete(SMALL)
    assert blocked.chat_requests() == []

    allowed_fake = opened(reply(marked))
    allowed = OpenRouterProvider(allowed_fake, KEY)
    allowed.configure(
        model_route(
            {},
            model=model,
            providers="google-vertex/global",
            require_zdr=False,
            allow_safety_retention=True,
        )
    )
    allowed.preflight()
    assert allowed.complete(SMALL) == "review text"
    sent = json.loads(allowed_fake.chat_requests()[0][3])
    assert "zdr" not in sent["provider"]
    assert sent["provider"]["data_collection"] == "deny"
    assert sent["provider"]["only"] == ["google-vertex/global"]

    unread = opened(reply({}, status=500))
    refused = OpenRouterProvider(unread, KEY)
    refused.configure(
        model_route(
            {},
            model=model,
            providers="google-vertex/global",
            require_zdr=False,
        )
    )
    refused.preflight()
    # Issue #689: a 5xx is a server error, not a refusal.
    with pytest.raises(BoundaryError, match="HTTP 500") as excinfo:
        refused.complete(SMALL)
    assert not isinstance(excinfo.value, PricingUnknownError)
    assert unread.chat_requests() == []


def test_the_one_shot_path_refuses_a_prompt_over_the_row_prompt_ceiling():
    rows = zdr_payload(providers=("amazon-bedrock",))
    rows["data"][0]["max_prompt_tokens"] = 1
    fake = OpenRouterFake(reply(completion()), zdr=reply(rows))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="max_prompt_tokens") as raised:
        adapter.complete(SMALL)
    assert "amazon-bedrock" in str(raised.value)
    assert fake.chat_requests() == []


def test_a_malformed_override_names_the_endpoint_row():
    rows = zdr_payload(providers=("amazon-bedrock",), pricing={"overrides": "nope"})
    fake = OpenRouterFake(reply(completion()), zdr=reply(rows))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    with pytest.raises(PricingUnknownError, match=r"endpoint row 0 \(amazon-bedrock\)"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def _sonnet_live_row(tag, provider_name, *, regional=False):
    """One public Sonnet 5.5 endpoint row, read 2026-11-14.

    `max_prompt_tokens` is present and null. Pricing has no `overrides`
    key. `google-vertex/us` and `google-vertex/europe` are the regional
    rates from that read (2.2e-6 / 1.1e-5). Bedrock and
    `google-vertex/global` are 2e-6 / 1e-5. The test does not call
    OpenRouter.
    """
    pricing = (
        {
            "prompt": "0.0000022",
            "completion": "0.000011",
            "input_cache_read": "0.00000011",
            "input_cache_write": "0.00000275",
            "input_cache_write_1h": "0.0000044",
        }
        if regional
        else {
            "prompt": "0.000002",
            "completion": "0.00001",
            "input_cache_read": "0.0000001",
            "input_cache_write": "0.0000025",
            "input_cache_write_1h": "0.000004",
        }
    )
    return {
        "model_id": MODEL_ID,
        "tag": tag,
        "provider_name": provider_name,
        "safety_retention": False,
        "context_length": 1_000_000,
        "max_completion_tokens": 128_000,
        "max_prompt_tokens": None,
        "supported_parameters": [
            "reasoning",
            "include_reasoning",
            "max_tokens",
            "tools",
        ],
        "pricing": pricing,
    }


def test_a_null_max_prompt_tokens_is_no_ceiling_on_either_path():
    from atlas_reviewer.lens_loop import AgenticLimits, resolve_per_call
    from atlas_reviewer.tool_model import OpenRouterLensModel

    from .test_tool_model import request

    rows = [
        _sonnet_live_row(tag, name, regional=regional)
        for tag, name, regional in (
            ("amazon-bedrock", "Amazon Bedrock", False),
            ("google-vertex/europe", "Google", True),
            ("google-vertex/global", "Google", False),
            ("google-vertex/us", "Google", True),
        )
    ]
    assert all(row["max_prompt_tokens"] is None for row in rows)
    fake = OpenRouterFake(
        reply(completion()), reply(completion()), zdr=reply({"data": rows})
    )
    adapter = provider(fake)
    assert adapter.complete(SMALL) == "review text"
    terms, _selected = adapter.load_terms()
    assert terms.max_prompt_tokens is None
    assert (terms.context_length, terms.max_completion_tokens) == (1_000_000, 128_000)
    sent = json.loads(fake.chat_requests()[0][3])
    # The default pin is the single google-vertex/global row, so its own
    # rates are the max price (#695).
    assert sent["provider"]["max_price"] == {"prompt": 2.0, "completion": 10.0}
    call = resolve_per_call(AgenticLimits().resolve(), terms)
    # The 128_000 completion limit is held to the 16_000 default ceiling.
    assert call.max_output_tokens == 16_000
    assert call.max_input_tokens == 1_000_000 - 16_000
    lens = OpenRouterLensModel(adapter)
    lens.per_call = AgenticLimits().resolve()
    lens.turn(request())
    assert len(fake.chat_requests()) == 2

    # The same null rows, selected from the full endpoint list.
    off = OpenRouterFake(
        reply(completion()),
        zdr=reply({"data": rows}),
        endpoints=reply({"data": {"id": MODEL_ID, "endpoints": rows}}),
    )
    relaxed = OpenRouterProvider(off, KEY)
    relaxed.configure(model_route({}, require_zdr=False))
    relaxed.preflight()
    assert relaxed.complete(SMALL) == "review text"
    off_terms, _off_selected = relaxed.load_terms()
    assert off_terms.max_prompt_tokens is None
    assert "zdr" not in json.loads(off.chat_requests()[0][3])["provider"]


def test_a_null_prompt_ceiling_does_not_erase_a_tighter_row():
    """One null ceiling next to 500 and 800. The ceiling is 500.

    Live shape: phi-4's deepinfra/bf16 at 4,096 beside a flex row at
    null, and gpt-6.1-terra's azure ceiling beside null regional rows.
    """

    def row(tag, cap):
        return with_terms(
            {
                "model_id": MODEL_ID,
                "tag": tag,
                "safety_retention": False,
                "supported_parameters": ["max_tokens"],
                "max_prompt_tokens": cap,
            }
        )

    payload = {
        "data": [
            row("deepinfra/bf16/flex", None),
            row("deepinfra/bf16", 500),
            row("deepinfra", 800),
        ]
    }
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(
        fake,
        KEY,
        providers=("deepinfra/bf16/flex", "deepinfra/bf16", "deepinfra"),
    )
    adapter.preflight()
    adapter.complete(SMALL)
    terms, _selected = adapter.load_terms()
    assert terms.max_prompt_tokens == 500
    assert terms.prompt_limit_tags == "deepinfra/bf16"


def test_the_prompt_ceiling_label_names_the_tightest_row_even_when_listed_last():
    """One null ceiling, then 800, then the tighter 500. The label is still 500's.

    Sibling of test_a_null_prompt_ceiling_does_not_erase_a_tighter_row above,
    with the two ceiling-bearing rows swapped. That test's row order (null,
    500, 800) leaves the smallest ceiling as also the first ceiling-bearing
    row, so a label built from "the first row with any ceiling" instead of
    "the row(s) at the ceiling value" would pass it by coincidence. This
    order separates the two.
    """

    def row(tag, cap):
        return with_terms(
            {
                "model_id": MODEL_ID,
                "tag": tag,
                "safety_retention": False,
                "supported_parameters": ["max_tokens"],
                "max_prompt_tokens": cap,
            }
        )

    payload = {
        "data": [
            row("deepinfra/bf16/flex", None),
            row("deepinfra", 800),
            row("deepinfra/bf16", 500),
        ]
    }
    fake = OpenRouterFake(reply(completion()), zdr=reply(payload))
    adapter = OpenRouterProvider(
        fake,
        KEY,
        providers=("deepinfra/bf16/flex", "deepinfra", "deepinfra/bf16"),
    )
    adapter.preflight()
    adapter.complete(SMALL)
    terms, _selected = adapter.load_terms()
    assert terms.max_prompt_tokens == 500
    assert terms.prompt_limit_tags == "deepinfra/bf16"


@pytest.mark.parametrize("bad", [0, "x"])
def test_a_bad_max_prompt_tokens_is_still_refused(bad):
    rows = zdr_payload(providers=("amazon-bedrock",))
    rows["data"][0]["max_prompt_tokens"] = bad
    fake = OpenRouterFake(reply(completion()), zdr=reply(rows))
    adapter = OpenRouterProvider(fake, KEY, providers=("amazon-bedrock",))
    adapter.preflight()
    with pytest.raises(PricingUnknownError, match="max_prompt_tokens"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_d57_says_zdr_off_reads_both_lists():
    text = (
        Path(__file__).resolve().parents[2] / "docs" / "open-questions.md"
    ).read_text(encoding="utf-8")
    assert (
        "reads both `GET /api/v1/models/{id}/endpoints` and `GET /api/v1/endpoints/zdr`"
    ) in text


# --- the Anthropic single-endpoint default (issue #695) ---------------------


def test_the_anthropic_default_pin_is_one_endpoint_and_the_others_keep_four():
    assert model_route({}).providers == ("google-vertex/global",)
    assert model_route({ENV_MODEL: "anthropic/claude-haiku-4.5"}).providers == (
        "google-vertex/global",
    )
    other = model_route({ENV_MODEL: "deepseek/deepseek-v4.1-flash"})
    assert other.providers == PINNED_PROVIDERS


def test_an_explicit_provider_list_wins_over_the_anthropic_default():
    route = model_route({ENV_PROVIDERS: "amazon-bedrock/us-east-1"})
    assert route.providers == ("amazon-bedrock/us-east-1",)
    flagged = model_route({}, providers="amazon-bedrock")
    assert flagged.providers == ("amazon-bedrock",)


def test_the_provider_default_pin_follows_the_model():
    fake = OpenRouterFake(reply(completion()))
    assert OpenRouterProvider(fake, KEY)._providers == ("google-vertex/global",)
    other_catalog = catalog()
    other_catalog["data"]["id"] = "z-ai/glm-5.3"
    glm = OpenRouterProvider(
        OpenRouterFake(
            reply(completion(model="z-ai/glm-5.3")), model=reply(other_catalog)
        ),
        KEY,
        model_id="z-ai/glm-5.3",
    )
    assert glm._providers == PINNED_PROVIDERS


def test_a_pinned_endpoint_the_list_lacks_is_refused_not_spread():
    """A pin that names no eligible row fails the call before any request,
    instead of silently falling back to a wider pin."""
    fake = OpenRouterFake(
        reply(completion()), zdr=reply(zdr_payload(providers=("amazon-bedrock",)))
    )
    adapter = OpenRouterProvider(fake, KEY)
    adapter.preflight()
    with pytest.raises(BudgetRefusedError, match="google-vertex/global has no ZDR row"):
        adapter.complete(SMALL)
    assert fake.chat_requests() == []


def test_the_single_endpoint_pin_serves_the_completion_and_names_its_tag():
    fake = OpenRouterFake(reply(completion()))
    adapter = OpenRouterProvider(fake, KEY)
    adapter.preflight()
    assert adapter.complete(SMALL) == "review text"
    facts = adapter.diagnosis()
    assert facts is not None and facts["atlas.endpoint_tags"] == "google-vertex/global"


def test_the_pin_boundary_is_the_anthropic_prefix_not_a_substring():
    """A model id that merely contains `anthropic` keeps the four-slug
    default; only an `anthropic/`-prefixed id gets the single endpoint."""
    for lookalike in ("anthropicx/claude-5", "not-anthropic/m", "xanthropic/m"):
        assert model_route({ENV_MODEL: lookalike}).providers == PINNED_PROVIDERS
    assert model_route({ENV_MODEL: "anthropic/claude-haiku-4.5"}).providers == (
        "google-vertex/global",
    )
    lookalike_provider = OpenRouterProvider(
        OpenRouterFake(reply(completion())), KEY, model_id="anthropicx/claude-5"
    )
    assert lookalike_provider._providers == PINNED_PROVIDERS


def test_a_step_sized_provider_runs_past_the_review_cap_and_a_review_s_does_not():
    """The same provider port under two budgets: the probe's step sizing
    -- the one non-review construction, `per_review=False` -- completes
    past the per-review cap, while a provider built the way the review
    builds its own -- the default `CallLimits()` -- still refuses the
    fourth completion with D25's message, retries included. Fails on
    revert, where the step-sized limits cannot be constructed at all;
    it also fails on any "fix" that widened the ceilings for reviews
    instead of adding the named flag, where the review-shaped provider
    stops refusing."""
    from atlas_reviewer.budget import CallLimits

    step = CallLimits(max_calls=6, budget_usd=Decimal("10.00"), per_review=False)
    step_fake = OpenRouterFake(*[reply(completion()) for _ in range(6)])
    stepped = OpenRouterProvider(step_fake, KEY, limits=step)
    stepped.preflight()
    for _ in range(6):
        stepped.complete(SMALL)
    assert len(step_fake.chat_requests()) == 6

    review_fake = OpenRouterFake(*[reply(completion()) for _ in range(4)])
    review = OpenRouterProvider(review_fake, KEY, limits=CallLimits())
    review.preflight()
    for _ in range(3):
        review.complete(SMALL)
    with pytest.raises(
        BudgetRefusedError,
        match="call cap reached: 3 model calls per review, retries included",
    ):
        review.complete(SMALL)
    assert len(review_fake.chat_requests()) == 3


def test_a_step_budgets_retry_allowance_is_not_one_call_s_to_drain():
    """On a step budget, one completion's attempts are bounded at one
    planned call plus its retry allowance: a burst of retryable failures
    on an early call cannot spend a later planned call's slots, which a
    pooled bound would drain until a later call refused at the cap -- the
    probe dying mid-step. A review's limits keep the pooled bound:
    retries draw from the whole call cap as they always have, byte for
    byte. Fails on revert, where the step's loop bound was the whole
    pool: the early call keeps retrying past its allowance and recovers
    on a later reply instead of failing at its own bound."""
    from atlas_reviewer.budget import CallLimits

    step = CallLimits(
        max_calls=6, budget_usd=Decimal("10.00"), per_review=False,
        attempts_per_call=2,
    )  # fmt: skip
    fake = OpenRouterFake(
        reply({}, status=429),
        reply({}, status=503),
        reply(completion()),
        reply(completion()),
    )
    stepped = OpenRouterProvider(fake, KEY, limits=step)
    stepped.preflight()
    # The early call's repeated retryable errors end at its own bound:
    # one planned call plus its one retry allowance.
    with pytest.raises(BoundaryError, match="HTTP 503"):
        stepped.complete(SMALL)
    assert len(fake.chat_requests()) == 2
    # Every later planned call still gets its attempt: the pool was not
    # drained by the early call's retries.
    stepped.complete(SMALL)
    stepped.complete(SMALL)
    assert len(fake.chat_requests()) == 4


def test_the_review_budgets_attempt_bound_is_unchanged():
    """A review's limits carry no per-call attempt bound: one completion
    still retries within the whole call cap, the pooled shape D25's
    review path has always had."""
    from atlas_reviewer.budget import CallLimits

    assert CallLimits().attempts_per_call is None
    fake = OpenRouterFake(
        reply({}, status=429),
        reply({}, status=503),
        reply(completion()),
    )
    review = OpenRouterProvider(fake, KEY, limits=CallLimits())
    review.preflight()
    assert review.complete(SMALL) == "review text"
    assert len(fake.chat_requests()) == 3


def test_install_limits_refuses_to_recap_a_budget_that_already_ran():
    """`install_limits` replaces a budget only before the provider's
    first completion: a budget that has already recorded a call, or one
    that has recorded a refusal, is not replaced -- re-capping a step
    mid-run is refused fail closed. Fails on revert, where the method
    does not exist."""
    from atlas_reviewer.budget import CallLimits

    step = CallLimits(max_calls=6, budget_usd=Decimal("10.00"), per_review=False)
    ran = OpenRouterProvider(OpenRouterFake(reply(completion())), KEY, limits=step)
    ran.preflight()
    ran.complete(SMALL)
    assert ran.budget.calls
    with pytest.raises(BoundaryError, match="it is not replaced"):
        ran.install_limits(step)

    refused = OpenRouterProvider(
        OpenRouterFake(reply({}, status=429)), KEY, limits=CallLimits(max_calls=1)
    )
    refused.preflight()
    with pytest.raises(BoundaryError, match="HTTP 429"):
        refused.complete(SMALL)
    with pytest.raises(BudgetRefusedError, match="call cap reached"):
        refused.complete(SMALL)
    assert refused.budget.refusals
    with pytest.raises(BoundaryError, match="it is not replaced"):
        refused.install_limits(step)


def test_pinned_sampling_reaches_the_request_body():
    """A completion called with `sampling` carries each named parameter
    on the chat request. A mutant that drops `payload.update(sampling)`
    sends neither."""
    params = zdr_payload(parameters=["reasoning", "max_tokens", "temperature", "top_p"])
    fake = OpenRouterFake(reply(completion()), zdr=reply(params))
    provider(fake).complete(SMALL, sampling={"temperature": 0, "top_p": 0.95})
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["temperature"] == 0
    assert sent["top_p"] == 0.95


def test_a_completion_without_sampling_sends_no_sampling_parameters():
    fake = OpenRouterFake(reply(completion()))
    provider(fake).complete(SMALL)
    sent = json.loads(fake.chat_requests()[0][3])
    assert "temperature" not in sent and "top_p" not in sent


def test_pinned_sampling_the_route_cannot_take_refuses_before_any_request():
    """An endpoint that does not list `top_p` refuses the call, records
    the refusal and sends no chat request. A mutant that drops the
    supported check sends the request without the parameter or lets the
    router decide."""
    params = zdr_payload(parameters=["reasoning", "max_tokens", "temperature"])
    fake = OpenRouterFake(reply(completion()), zdr=reply(params))
    adapter = provider(fake)
    with pytest.raises(BoundaryError, match="top_p"):
        adapter.complete(SMALL, sampling={"temperature": 0, "top_p": 0.95})
    assert fake.chat_requests() == []
    assert any("top_p" in refusal for refusal in adapter.budget.refusals)


def test_a_per_call_output_cap_is_the_max_tokens_sent_and_the_reservation_priced():
    """`max_output_tokens` replaces the budget's cap for that call: the
    request carries it as `max_tokens`, the reasoning hint stays below it,
    and the reservation is the default call's reservation less the
    output-rate difference. A mutant that sends the cap but prices the
    budget's own fails the reservation assertion; one that drops the
    override leaves `max_tokens` at 24,000."""
    default_fake = OpenRouterFake(reply(completion()))
    default = provider(default_fake)
    default.complete(SMALL)
    capped_fake = OpenRouterFake(reply(completion()))
    capped = provider(capped_fake)
    capped.complete(SMALL, max_output_tokens=3000)
    sent = json.loads(capped_fake.chat_requests()[0][3])
    assert sent["max_tokens"] == 3000
    assert sent["reasoning"]["max_tokens"] < 3000
    terms, _ = capped.load_terms()
    rate = max(terms.completion_rate, terms.reasoning_rate)
    assert (
        default.budget.calls[0].reserved_usd - capped.budget.calls[0].reserved_usd
        == (24_000 - 3000) * rate
    )
    assert capped.budget.limits.max_output_tokens == 24_000


def test_a_per_call_output_cap_above_the_route_limit_refuses_before_any_request():
    """A cap over the route's completion limit refuses and records the
    refusal without a chat request. A mutant that checks the budget's own
    cap instead of the call's sends it."""
    fake = OpenRouterFake(
        reply(completion()), zdr=reply(zdr_payload(max_completion_tokens=8_192))
    )
    adapter = provider(fake, max_output_tokens=6_000, reasoning_max_tokens=3_000)
    with pytest.raises(BudgetRefusedError, match="completion limit"):
        adapter.complete(SMALL, max_output_tokens=9_000)
    assert fake.chat_requests() == []
    assert adapter.budget.refusals


def test_reasoning_off_sends_reasoning_disabled_in_place_of_the_hint():
    """`reasoning_off` puts `reasoning: {"enabled": false}` on the request
    and no token hint or `exclude`. A mutant that ignores the flag sends
    the usual hint object."""
    fake = OpenRouterFake(reply(completion()))
    provider(fake).complete(SMALL, reasoning_off=True)
    sent = json.loads(fake.chat_requests()[0][3])
    assert sent["reasoning"] == {"enabled": False}


def test_reasoning_off_on_a_route_that_does_not_list_reasoning_refuses():
    """A route whose rows omit `reasoning` cannot be told to stop thinking,
    so the call refuses before any request and records it. A mutant that
    skips the check sends a request with no reasoning control at all."""
    params = zdr_payload(parameters=["max_tokens"])
    fake = OpenRouterFake(reply(completion()), zdr=reply(params))
    adapter = provider(fake)
    with pytest.raises(BoundaryError, match="thinking cannot be turned off"):
        adapter.complete(SMALL, reasoning_off=True)
    assert fake.chat_requests() == []
    assert any("reasoning" in refusal for refusal in adapter.budget.refusals)


def test_a_per_call_output_cap_below_two_refuses():
    """The reasoning hint needs room under the cap, so a cap under 2
    refuses rather than building invalid limits."""
    fake = OpenRouterFake(reply(completion()))
    with pytest.raises(BudgetRefusedError, match="below 2"):
        provider(fake).complete(SMALL, max_output_tokens=1)
    assert fake.chat_requests() == []


def _limit_body(status: int, source: str) -> bytes:
    return json.dumps(
        {
            "error": {
                "code": status,
                "message": "Key limit exceeded. $450.00 of $450.00 used.",
                "metadata": {"limit_source": source},
            }
        }
    ).encode()


@pytest.mark.parametrize(
    "source",
    [
        "openrouter_key_limit",
        "openrouter_workspace_budget",
        "openrouter_guardrail_budget",
    ],
)
def test_a_403_naming_a_spent_limit_is_the_out_of_credit_refusal(source):
    """D1254: OpenRouter answers a spent key limit or budget with 403 and
    `error.metadata.limit_source`. Every later call is refused the same
    way, so it stops the review and advances the funding source like a
    dry key, instead of failing each lens call in turn. Kills the
    stays-a-boundary mutant."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary

    error = key_refusal_or_boundary(
        403, "OpenRouter HTTP 403 for https://x", body=_limit_body(403, source)
    )
    assert isinstance(error, KeyRefusedError)
    assert error.review_error == "model key out of credit"
    assert "450" not in str(error)


def test_a_flagged_403_and_an_in_flight_402_stay_per_call_errors():
    """D92's fix round 3 still holds for a 403 that names no spent limit
    (flagged input), and a 402 from the in-flight budget is other
    requests' holds, not a dry key: neither halts the review or marks the
    source. A 402 from the credits source is still the refusal. Kills the
    every-403 mutant and the every-402 mutant."""
    from atlas_reviewer.openrouter import key_refusal_or_boundary, limit_source

    flagged = key_refusal_or_boundary(
        403,
        "OpenRouter HTTP 403 for https://x",
        body=b'{"error": {"code": 403, "metadata": {"reasons": ["flagged"]}}}',
    )
    assert not isinstance(flagged, KeyRefusedError)
    in_flight = key_refusal_or_boundary(
        402,
        "OpenRouter HTTP 402 for https://x",
        body=_limit_body(402, "openrouter_in_flight_budget"),
    )
    assert isinstance(in_flight, BoundaryError)
    assert not isinstance(in_flight, KeyRefusedError)
    dry = key_refusal_or_boundary(
        402,
        "OpenRouter HTTP 402 for https://x",
        body=_limit_body(402, "openrouter_credits"),
    )
    assert isinstance(dry, KeyRefusedError)
    assert limit_source(b"not json") == ""
    assert limit_source(b"[1]") == ""
    # Issue #1377: under the size cap, and still too deep to load.
    assert limit_source(b"[" * 60_000) == ""
    assert limit_source(b'{"error": {"metadata": {"limit_source": 3}}}') == ""
    assert limit_source(b" " * (64 * 1024 + 1)) == ""


class _Reads(OpenRouterFake):
    """Answers the reads of one path from `steps`, repeating the last."""

    def __init__(self, path, *steps):
        super().__init__(reply(completion()))
        self.path, self.steps, self.reads = path, list(steps), 0

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        if not str(url).endswith(self.path):
            return super().request(method, url, headers, body, timeout_s, max_bytes)
        self.reads += 1
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step


READ_FAILURES = [
    # status, reads made, whether it reads as a refusal
    (404, 1, True),
    (408, 3, False),
    (429, 3, False),
    (503, 3, False),
]


@pytest.mark.parametrize("path", ["/key", f"/model/{MODEL_ID}", "/endpoints/zdr"])
@pytest.mark.parametrize(("status", "reads", "refusal"), READ_FAILURES)
def test_a_price_or_key_read_is_repeated_only_for_a_passing_error(
    path, status, reads, refusal
):
    """Issue #1393: a 408 or a 429 read as a pricing refusal, and one blip
    ended the review before its first model call."""
    fake = _Reads(path, reply({}, status=status))
    with pytest.raises(BoundaryError, match=f"HTTP {status}") as caught:
        provider(fake).load_terms()
    assert isinstance(caught.value, PricingUnknownError) is refusal
    assert fake.reads == reads


def test_a_read_waits_as_told_and_takes_the_answer_that_follows():
    waits: list[float] = []
    busy = HttpResponse(429, {"Retry-After": "5"}, b"")
    fake = _Reads("/key", BoundaryError("reset"), busy, reply(key_status()))
    OpenRouterProvider(fake, KEY, sleep=waits.append).preflight()
    assert waits == [2.0, 5.0]


def test_a_read_that_timed_out_is_not_repeated():
    fake = _Reads("/key", TransportTimeoutError("timed out"))
    with pytest.raises(TransportTimeoutError):
        provider(fake)
    assert fake.reads == 1


def test_a_key_status_with_no_limit_field_is_not_an_unlimited_key():
    """Issue #1393: only an explicit null means unlimited."""
    with pytest.raises(PricingUnknownError, match="no limit field"):
        parse_key_status({"data": {"usage": 0}}, allow_unlimited=True)
    status = parse_key_status(
        {"data": {"limit": None, "usage": 0}}, allow_unlimited=True
    )
    assert status.limit is None


def test_an_answer_too_long_to_check_for_a_spent_limit_says_so():
    from atlas_reviewer.openrouter import key_refusal_or_boundary

    body = _limit_body(403, "openrouter_key_limit") + b" " * (64 * 1024)
    error = key_refusal_or_boundary(403, "OpenRouter HTTP 403 for https://x", body=body)
    assert not isinstance(error, KeyRefusedError)
    assert "too long to check for a spent key limit" in str(error)
