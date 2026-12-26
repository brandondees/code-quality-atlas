# SPDX-License-Identifier: MIT
"""The operator funding-source registry (D94). Unset is no registry."""

import json
from decimal import Decimal

import pytest

from atlas_reviewer.funding import (
    _MODEL_ID,
    _PROVIDER,
    ENV_FUNDING_BYOK,
    ENV_FUNDING_SOURCE,
    ENV_FUNDING_SOURCES,
    ENV_MODEL,
    PILOT_KEY_ENV,
    FundingChoice,
    FundingSelection,
    FundingSelector,
    FundingSource,
    configured_model,
    funding_byok,
    funding_key_values,
    key_probe,
    load_funding_sources,
    noted_funding_source,
    sources_cover,
)
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.openrouter import (
    _MODEL_ID as ROUTE_MODEL_ID,
)
from atlas_reviewer.openrouter import (
    _PROVIDER_SLUG,
    MODEL_ID,
)
from atlas_reviewer.openrouter import (
    ENV_MODEL as ROUTE_MODEL_ENV,
)
from atlas_reviewer.ports import (
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    KeyRefusedError,
)
from atlas_reviewer.pricing import KeyStatus
from atlas_reviewer.service import ServiceError, config_from_env

SECRET = "webhook-secret-value"


def _source(**overrides: object) -> dict[str, object]:
    item: dict[str, object] = {
        "name": "subs-a",
        "key_env": "ATLAS_FUNDING_SUBS_A",
        "providers": ["anthropic"],
        "require_zdr": False,
        "model_filter": "anthropic/*",
        "key_ceiling_usd": "195",
        "byok": True,
    }
    item.update(overrides)
    return item


def _env(*items: dict[str, object], **keys: str) -> dict[str, str]:
    names = {str(item["key_env"]): f"sk-or-v1-{item['name']}" for item in items}
    names.update(keys)
    return {ENV_FUNDING_SOURCES: json.dumps(list(items)), **names}


def test_an_unset_or_blank_setting_is_no_registry():
    """Unset, empty, and whitespace are today's single key. Kills a
    mutant that treats a blank value as a broken document, and one that
    invents a default source when the variable is absent."""
    assert load_funding_sources({}) is None
    assert load_funding_sources({ENV_FUNDING_SOURCES: ""}) is None
    assert load_funding_sources({ENV_FUNDING_SOURCES: "   "}) is None


def test_sources_keep_the_document_order_and_their_fields():
    """Order is the spend order. The fields round-trip as typed values,
    not as the JSON text. Kills a mutant that sorts by name, and one
    that stores the ceiling as a string the preflight cannot compare."""
    first = _source()
    second = _source(
        name="pilot",
        key_env=PILOT_KEY_ENV,
        providers=["google-vertex/global"],
        require_zdr=True,
        model_filter="*",
        key_ceiling_usd=5,
        byok=False,
    )
    loaded = load_funding_sources(_env(first, second))
    assert loaded is not None
    assert [source.name for source in loaded] == ["subs-a", "pilot"]
    subs, pilot = loaded
    assert subs == FundingSource(
        "subs-a",
        "ATLAS_FUNDING_SUBS_A",
        ("anthropic",),
        False,
        "anthropic/*",
        Decimal(195),
        True,
    )
    assert pilot.require_zdr is True
    assert pilot.byok is False
    assert pilot.key_ceiling_usd == Decimal(5)
    assert pilot.providers == ("google-vertex/global",)


def test_a_vendor_prefix_does_not_match_a_lookalike_vendor():
    """``anthropic/*`` matches Anthropic ids and not a vendor whose name
    merely starts with the same letters. Kills a startswith without the
    separating slash."""
    source = load_funding_sources(_env(_source()))
    assert source is not None
    assert source[0].allows("anthropic/claude-sonnet-5.5")
    assert source[0].allows("anthropic/claude-sonnet-5.5-20260928")
    assert source[0].allows("anthropic/claude-haiku-4.5")
    assert not source[0].allows("anthropic-lookalike/claude-sonnet-5.5")
    assert not source[0].allows("openai/gpt-4o")
    exact = load_funding_sources(
        _env(_source(model_filter="anthropic/claude-sonnet-5.5"))
    )
    assert exact is not None
    assert exact[0].allows("anthropic/claude-sonnet-5.5")
    assert not exact[0].allows("anthropic/claude-sonnet-5.5-20260928")
    assert not exact[0].allows("anthropic/claude-haiku-4.5")
    any_model = load_funding_sources(_env(_source(model_filter="*")))
    assert any_model is not None
    assert any_model[0].allows("openai/gpt-4o")


def test_a_string_boolean_is_refused():
    """JSON ``false`` is a boolean. The string ``\"false\"`` is not, and
    ``bool(\"false\")`` would be True. Kills that coercion on both flags."""
    for field in ("require_zdr", "byok"):
        with pytest.raises(ValueError, match=field):
            load_funding_sources(_env(_source(**{field: "false"})))


def test_a_tenant_name_and_a_non_funding_key_variable_are_refused():
    """The operator list cannot name an installation credential, and it
    cannot point a source at the GitHub key or at the handoff variables.
    Kills a mutant that accepts any ``ATLAS_`` name."""
    with pytest.raises(ValueError, match="tenant credential"):
        load_funding_sources(_env(_source(key_env="ATLAS_TENANT_MODEL_KEY")))
    refused = (
        _source(key_env="ATLAS_GITHUB_APP_PRIVATE_KEY"),
        _source(key_env="ATLAS_SPRITES_TOKEN"),
        _source(name="atlas-tenant-a"),
    )
    for item in refused:
        with pytest.raises(ValueError):
            load_funding_sources(_env(item))
    with pytest.raises(ValueError, match="short token"):
        load_funding_sources(_env(_source(name="Subs-A")))
    with pytest.raises(ValueError, match="short token"):
        load_funding_sources(_env(_source(name=123)))
    with pytest.raises(ValueError, match="not an ATLAS name"):
        load_funding_sources(_env(_source(key_env=5)))
    with pytest.raises(ValueError, match="filter is not a string"):
        load_funding_sources(_env(_source(model_filter=5)))


def test_a_missing_key_variable_duplicate_or_extra_field_is_refused():
    env = _env(_source())
    del env["ATLAS_FUNDING_SUBS_A"]
    with pytest.raises(ValueError, match="unset"):
        load_funding_sources(env)
    blank = _env(_source())
    blank["ATLAS_FUNDING_SUBS_A"] = "  "
    with pytest.raises(ValueError, match="unset"):
        load_funding_sources(blank)
    twice = _source()
    with pytest.raises(ValueError, match="repeats the name"):
        load_funding_sources(_env(twice, _source(key_env="ATLAS_FUNDING_SUBS_B")))
    with pytest.raises(ValueError, match="repeats the key"):
        load_funding_sources(
            _env(_source(), _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_A"))
        )
    extra = _source()
    extra["limit_reset"] = "monthly"
    with pytest.raises(ValueError, match="extra"):
        load_funding_sources(_env(extra))
    missing = _source()
    del missing["byok"]
    with pytest.raises(ValueError, match="missing"):
        load_funding_sources(_env(missing))


def test_a_malformed_document_is_refused():
    """Not JSON, not an array, an empty array, and a document past the
    size cap all fail closed. Kills treating ``[]`` as unset, and
    treating a JSON object as one source. The token-valid key cases
    kill the interpolation mutant: restoring ``!r`` on a repeated name,
    field, or provider slug, or restoring ``sorted(extra)``, puts that
    key in the refusal, and restoring a key variable or the model id
    does the same for those refusals."""
    for raw in ("{", "null", "{}", "[]", '"subs-a"', "[1]"):
        with pytest.raises(ValueError):
            load_funding_sources({ENV_FUNDING_SOURCES: raw})
    at_cap = "x" * 8192
    with pytest.raises(ValueError, match="not JSON"):
        load_funding_sources({ENV_FUNDING_SOURCES: at_cap})
    with pytest.raises(ValueError, match="longer"):
        load_funding_sources({ENV_FUNDING_SOURCES: at_cap + "x"})
    many = [
        _source(name=f"s{index}", key_env=f"ATLAS_FUNDING_K{index}")
        for index in range(9)
    ]
    with pytest.raises(ValueError, match="limit"):
        load_funding_sources(_env(*many))
    eight = load_funding_sources(_env(*many[:8]))
    assert eight is not None
    assert len(eight) == 8
    wide = "a" + "b" * 31
    accepted = load_funding_sources(_env(_source(name=wide)))
    assert accepted is not None
    assert accepted[0].name == wide
    with pytest.raises(ValueError, match="short token"):
        load_funding_sources(_env(_source(name=wide + "c")))
    duplicated = (
        '[{"name": "subs-a", "name": "subs-b", "key_env": "ATLAS_FUNDING_SUBS_A", '
        '"providers": ["anthropic"], "require_zdr": false, '
        '"model_filter": "anthropic/*", "key_ceiling_usd": "195", "byok": true}]'
    )
    with pytest.raises(ValueError, match="repeats the field"):
        load_funding_sources(
            {ENV_FUNDING_SOURCES: duplicated, "ATLAS_FUNDING_SUBS_A": "sk-or-v1-subs-a"}
        )
    pasted = '[{"key": "sk-or-v1-secretsecret"}'
    with pytest.raises(ValueError, match="not JSON") as raised:
        load_funding_sources({ENV_FUNDING_SOURCES: pasted})
    assert "sk-or-v1-secretsecret" not in str(raised.value)
    secret = "sk-or-v1-secretsecret"
    for field, value in (
        ("model_filter", secret),
        ("key_ceiling_usd", secret),
        ("name", f"{secret}!"),
        ("providers", [f"{secret}!"]),
        ("require_zdr", secret),
        ("byok", secret),
    ):
        with pytest.raises(ValueError) as echoed:
            load_funding_sources(_env(_source(**{field: value})))
        assert secret not in str(echoed.value)
    # ``secret`` matches the name and slug grammars, so it reaches the
    # duplicate-name, duplicate-slug, duplicate-field, and extra-field
    # refusals instead of failing the grammar first.
    named = _source(name=secret)
    with pytest.raises(ValueError, match="repeats the name") as echoed:
        load_funding_sources(
            _env(named, _source(name=secret, key_env="ATLAS_FUNDING_SUBS_B"))
        )
    assert secret not in str(echoed.value)
    with pytest.raises(ValueError, match="repeats the provider") as echoed:
        load_funding_sources(_env(_source(providers=[secret, secret])))
    assert secret not in str(echoed.value)
    repeated_field = (
        '[{"' + secret + '": "a", "' + secret + '": "b", "name": "subs-a"}]'
    )
    with pytest.raises(ValueError, match="repeats the field") as echoed:
        load_funding_sources({ENV_FUNDING_SOURCES: repeated_field})
    assert secret not in str(echoed.value)
    extra = _source()
    extra[secret] = "x"
    with pytest.raises(ValueError, match="extra") as echoed:
        load_funding_sources(_env(extra))
    assert secret not in str(echoed.value)
    missing = _source()
    del missing["byok"]
    with pytest.raises(ValueError, match="missing") as echoed:
        load_funding_sources(_env(missing))
    assert "byok" not in str(echoed.value)
    unset = _env(_source(name=secret))
    del unset["ATLAS_FUNDING_SUBS_A"]
    with pytest.raises(ValueError, match="unset") as echoed:
        load_funding_sources(unset)
    assert secret not in str(echoed.value)
    assert "ATLAS_FUNDING_SUBS_A" not in str(echoed.value)
    with pytest.raises(ValueError, match="repeats the key") as echoed:
        load_funding_sources(
            _env(_source(), _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_A"))
        )
    assert "ATLAS_FUNDING_SUBS_A" not in str(echoed.value)
    with pytest.raises(ValueError, match="tenant credential") as echoed:
        load_funding_sources(_env(_source(key_env="ATLAS_TENANT_MODEL_KEY")))
    assert "ATLAS_TENANT_MODEL_KEY" not in str(echoed.value)
    denied = _source(key_env="ATLAS_FUNDING_BYOK")
    with pytest.raises(ValueError, match="is not a key") as echoed:
        load_funding_sources(
            {
                ENV_FUNDING_SOURCES: json.dumps([denied]),
                "ATLAS_FUNDING_BYOK": "sk-or-v1-x",
            }
        )
    assert "ATLAS_FUNDING_BYOK" not in str(echoed.value)
    with pytest.raises(ValueError, match="pilot key") as echoed:
        load_funding_sources(_env(_source(key_env="ATLAS_OTHER_KEY")))
    assert "ATLAS_OTHER_KEY" not in str(echoed.value)
    with pytest.raises(ValueError, match="not an OpenRouter model id") as echoed:
        configured_model({ENV_MODEL: secret}, MODEL_ID)
    assert secret not in str(echoed.value)
    with pytest.raises(ValueError, match="not an OpenRouter model id") as echoed:
        sources_cover((), secret)
    assert secret not in str(echoed.value)
    slashed = "sk-or-v1-secret/secretsecret"
    with pytest.raises(ValueError, match="model filter matches") as echoed:
        sources_cover((), slashed)
    assert slashed not in str(echoed.value)


@pytest.mark.parametrize(
    "key_env",
    ("ATLAS_FUNDING_SOURCES", "ATLAS_FUNDING_SOURCE", "ATLAS_FUNDING_BYOK"),
)
def test_a_document_or_handoff_name_is_not_a_funding_key(key_env):
    """Each denylisted name is refused as a key variable. Kills dropping
    any one of them from the denylist, which would accept the document
    or a handoff flag as the source's key."""
    item = _source(key_env=key_env)
    env = {ENV_FUNDING_SOURCES: json.dumps([item])}
    if key_env != ENV_FUNDING_SOURCES:
        env[key_env] = "sk-or-v1-subs-a"
    with pytest.raises(ValueError, match="is not a key"):
        load_funding_sources(env)


def test_a_bad_provider_filter_or_ceiling_is_refused():
    with pytest.raises(ValueError, match="provider"):
        load_funding_sources(_env(_source(providers=[])))
    with pytest.raises(ValueError, match="provider"):
        load_funding_sources(_env(_source(providers=["Anthropic"])))
    with pytest.raises(ValueError, match="repeats the provider"):
        load_funding_sources(_env(_source(providers=["anthropic", "anthropic"])))
    with pytest.raises(ValueError, match="filter"):
        load_funding_sources(_env(_source(model_filter="anthropic")))
    with pytest.raises(ValueError, match="filter"):
        load_funding_sources(_env(_source(model_filter="google-vertex/global/*")))
    for ceiling in (0, -1, "195.00.1", True, 195.5, "10000.01", "1e3", "1_000"):
        with pytest.raises(ValueError, match="ceiling"):
            load_funding_sources(_env(_source(key_ceiling_usd=ceiling)))
    loaded = load_funding_sources(_env(_source(key_ceiling_usd="10000")))
    assert loaded is not None
    assert loaded[0].key_ceiling_usd == Decimal(10000)


def test_the_provider_slug_grammar_matches_the_route_layer():
    """A slug, a model id, and the model variable the registry accepts
    are the ones the route layer accepts. Kills a second grammar that
    drifts from ``openrouter``."""
    assert _PROVIDER.pattern == _PROVIDER_SLUG.pattern
    assert _MODEL_ID.pattern == ROUTE_MODEL_ID.pattern
    assert ENV_MODEL == ROUTE_MODEL_ENV


def test_no_source_matching_the_configured_model_is_a_boot_failure():
    """A list that cannot serve the model the service will ask for stops
    the process. Kills skipping the coverage check, which would boot a
    deployment that can never select a source."""
    sources = load_funding_sources(_env(_source(model_filter="openai/*")))
    assert sources is not None
    with pytest.raises(ValueError, match="model filter matches"):
        sources_cover(sources, MODEL_ID)
    with pytest.raises(ValueError, match="not an OpenRouter model id"):
        configured_model({"ATLAS_MODEL": "claude"}, MODEL_ID)
    with pytest.raises(ValueError, match="not an OpenRouter model id"):
        sources_cover(sources, "claude")
    assert configured_model({}, MODEL_ID) == MODEL_ID
    base = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
    }
    with pytest.raises(ServiceError, match="tenant credential"):
        config_from_env({**base, **_env(_source(key_env="ATLAS_TENANT_MODEL_KEY"))})
    built = config_from_env({**base, **_env(_source())})
    assert built.provider == "offline"
    with pytest.raises(ServiceError, match="model filter matches"):
        config_from_env(
            {
                **base,
                **_env(_source(model_filter="openai/*")),
                "ATLAS_MODEL": MODEL_ID,
            }
        )
    covered = config_from_env(
        {**base, **_env(_source(model_filter="anthropic/*")), "ATLAS_MODEL": MODEL_ID}
    )
    assert covered.provider == "offline"
    with pytest.raises(ServiceError, match="not an ATLAS name"):
        config_from_env({**base, **_env(_source(key_env=5))})
    with pytest.raises(ServiceError, match="filter is not a string"):
        config_from_env({**base, **_env(_source(model_filter=5))})


def test_the_child_readers_default_to_the_process_environment(monkeypatch):
    """The production call passes no mapping. Kills dropping the
    ``os.environ`` fallback, which would make a handed source read as
    unset inside the child."""
    monkeypatch.delenv(ENV_FUNDING_SOURCE, raising=False)
    monkeypatch.delenv(ENV_FUNDING_BYOK, raising=False)
    assert noted_funding_source() == ""
    assert funding_byok() is False
    monkeypatch.setenv(ENV_FUNDING_SOURCE, "subs-a")
    monkeypatch.setenv(ENV_FUNDING_BYOK, "true")
    assert noted_funding_source() == "subs-a"
    assert funding_byok() is True
    monkeypatch.setenv(ENV_FUNDING_BYOK, "TRUE")
    assert funding_byok() is False


def test_a_noted_source_name_is_the_token_and_byok_is_only_the_word_true():
    assert noted_funding_source({}) == ""
    assert noted_funding_source({ENV_FUNDING_SOURCE: "subs-a"}) == "subs-a"
    assert noted_funding_source({ENV_FUNDING_SOURCE: "Subs-A"}) == ""
    assert noted_funding_source({ENV_FUNDING_SOURCE: "subs a"}) == ""
    assert funding_byok({}) is False
    assert funding_byok({ENV_FUNDING_BYOK: "true"}) is True
    assert funding_byok({ENV_FUNDING_BYOK: "false"}) is False
    assert funding_byok({ENV_FUNDING_BYOK: "TRUE"}) is False
    assert funding_byok({ENV_FUNDING_BYOK: "1"}) is False


def _credit(limit: str = "50", remaining: str = "40") -> KeyStatus:
    return KeyStatus(
        limit=Decimal(limit),
        limit_remaining=Decimal(remaining),
        usage=Decimal(0),
        counts_byok=True,
    )


def _selector(env: dict[str, str], probe) -> FundingSelector:
    sources = load_funding_sources(env)
    assert sources is not None
    return FundingSelector(sources, env, probe, MODEL_ID)


def test_a_refusal_mark_does_not_wait_for_the_probe_in_front_of_it():
    """The key probe runs outside the selector lock. A refusal recorded
    while a probe is in flight returns at once, and that source is not
    the one the claim takes. Kills holding the lock across the HTTPS
    call."""
    import threading

    started = threading.Event()
    release = threading.Event()

    def probe(key: str) -> KeyStatus:
        started.set()
        release.wait()
        return _credit()

    env = _env(
        _source(),
        _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"),
    )
    selector = _selector(env, probe)
    chosen: list[str] = []

    def claim() -> None:
        selection = selector.choose()
        assert selection.choice is not None
        chosen.append(selection.choice.name)

    claim_thread = threading.Thread(target=claim)
    claim_thread.start()
    assert started.wait(timeout=30)
    marked = threading.Event()

    def mark() -> None:
        assert selector.mark_refused("subs-a") is True
        marked.set()

    mark_thread = threading.Thread(target=mark)
    mark_thread.start()
    # The probe is blocked in ``release.wait`` with no timeout of its
    # own. This wait only fails when the mark cannot take the lock,
    # which is the mutant that holds the lock across the probe.
    assert marked.wait(timeout=30)
    release.set()
    claim_thread.join(timeout=30)
    mark_thread.join(timeout=30)
    assert not claim_thread.is_alive()
    assert chosen == ["subs-b"]


def test_claim_time_skips_a_dry_key_and_does_not_probe_a_model_the_source_cannot_serve():
    """The first source with remaining credit is the one the review
    uses. A source whose filter misses the model is not probed, and a
    key over its ceiling is not a refusal. Kills probing every key, and
    treating an over-ceiling key as out of credit."""
    calls: list[str] = []

    def probe(key: str) -> KeyStatus:
        calls.append(key)
        if key == "sk-or-v1-subs-a":
            return _credit(remaining="0")
        if key == "sk-or-v1-high":
            return _credit(limit="500")
        return _credit()

    env = _env(
        _source(),
        _source(name="other", key_env="ATLAS_FUNDING_OTHER", model_filter="openai/*"),
        _source(name="high", key_env="ATLAS_FUNDING_HIGH", key_ceiling_usd="195"),
        _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"),
    )
    selection = _selector(env, probe).choose()
    assert selection.choice is not None
    assert selection.choice.name == "subs-b"
    assert selection.choice.key == "sk-or-v1-subs-b"
    assert calls == ["sk-or-v1-subs-a", "sk-or-v1-high", "sk-or-v1-subs-b"]


def test_every_dry_or_refused_source_is_a_credit_or_auth_refusal_with_no_child_source():
    """When nothing can pay, the selection has no choice and the notice
    names the cause. A 401 is auth refused. A later claim does not probe
    a key already known to be dry. Kills posting a choice anyway, and
    forgetting the refusal so the same dry key is probed again."""
    env = _env(_source(), _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"))
    calls: list[str] = []

    def dry(key: str) -> KeyStatus:
        calls.append(key)
        return _credit(remaining="0")

    selector = _selector(env, dry)
    selection = selector.choose()
    assert selection.choice is None
    assert selection.error == "no funding source is available for this review"
    assert selector.unavailable_notice() == (
        "no funding source is available: "
        "subs-a: model key out of credit; subs-b: model key out of credit"
    )
    assert selector.choose().choice is None
    assert calls == ["sk-or-v1-subs-a", "sk-or-v1-subs-b"]

    def refused(key: str) -> KeyStatus:
        raise KeyRefusedError("OpenRouter HTTP 401", review_error=KEY_AUTH_REFUSED)

    auth_selector = _selector(env, refused)
    auth = auth_selector.choose()
    assert auth.choice is None
    notice = auth_selector.unavailable_notice()
    assert notice == (
        "no funding source is available: "
        "subs-a: model key refused; subs-b: model key refused"
    )
    assert "sk-or" not in notice


def test_a_probe_that_fails_does_not_mark_the_source_unavailable():
    """A 500 is not a refusal. The next claim can still choose that
    source. When it is the only source, the selection is an error with
    no D92 cause. Kills treating a transient failure as out of credit."""
    env = _env(_source())
    calls = {"n": 0}

    def probe(key: str) -> KeyStatus:
        calls["n"] += 1
        if calls["n"] == 1:
            raise BoundaryError(
                "OpenRouter HTTP 500 for https://openrouter.ai/api/v1/key"
            )
        return _credit()

    selector = _selector(env, probe)
    first = selector.choose()
    assert first.choice is None
    assert "subs-a: the key probe failed" in first.error
    assert "sk-or" not in first.error
    second = selector.choose()
    assert second.choice is not None
    assert second.choice.name == "subs-a"


def test_marking_a_source_refused_makes_the_next_claim_use_the_following_one():
    env = _env(_source(), _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"))
    selector = _selector(env, lambda key: _credit())
    first = selector.choose()
    assert first.choice is not None
    assert selector.mark_refused(first.choice.name, KEY_AUTH_REFUSED) is True
    second = selector.choose()
    assert second.choice is not None
    assert second.choice.name == "subs-b"
    assert selector.mark_refused("subs-b") is False


def test_the_notice_names_each_refused_source_in_spend_order():
    """The notice names every refused source, earlier sources first.
    Kills keeping only the last source's cause, and reversing the
    spend order."""
    env = _env(_source(), _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"))
    selector = _selector(env, lambda key: _credit())
    assert selector.mark_refused("subs-a", KEY_OUT_OF_CREDIT) is True
    assert selector.mark_refused("subs-b", KEY_AUTH_REFUSED) is False
    selection = selector.choose()
    assert selection.choice is None
    assert selector.unavailable_notice() == (
        "no funding source is available: "
        "subs-a: model key out of credit; subs-b: model key refused"
    )


def test_one_walk_records_both_causes_when_a_later_source_returns_401():
    """A dry source and then a 401, in one ``choose``, both appear in
    the notice, in spend order. Kills keeping only the last refusal."""
    env = _env(_source(), _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"))

    def probe(key: str) -> KeyStatus:
        if key == "sk-or-v1-subs-a":
            return _credit(remaining="0")
        raise KeyRefusedError("OpenRouter HTTP 401", review_error=KEY_AUTH_REFUSED)

    selector = _selector(env, probe)
    selection = selector.choose()
    assert selection.choice is None
    assert selector.unavailable_notice() == (
        "no funding source is available: "
        "subs-a: model key out of credit; subs-b: model key refused"
    )


def test_a_blank_key_is_skipped_and_can_be_chosen_once_it_is_set():
    """A blank key is not probed and is not remembered as refused.
    Kills treating a missing value as out of credit."""
    env = _env(_source())
    calls: list[str] = []

    def probe(key: str) -> KeyStatus:
        calls.append(key)
        return _credit()

    selector = _selector(env, probe)
    env["ATLAS_FUNDING_SUBS_A"] = "   "
    first = selector.choose()
    assert first.choice is None
    assert "subs-a: the key is unset" in first.error
    assert calls == []
    env["ATLAS_FUNDING_SUBS_A"] = "sk-or-v1-subs-a"
    second = selector.choose()
    assert second.choice is not None
    assert second.choice.name == "subs-a"
    assert calls == ["sk-or-v1-subs-a"]


def test_an_unrecognized_probe_error_does_not_become_a_refusal():
    """A ``KeyRefusedError`` whose cause is not a D92 cause skips the
    source without remembering it. Kills posting that text as the
    review error."""
    env = _env(_source())
    calls = {"n": 0}

    def probe(key: str) -> KeyStatus:
        calls["n"] += 1
        if calls["n"] == 1:
            raise KeyRefusedError(
                "OpenRouter HTTP 403", review_error="provider flagged the input"
            )
        return _credit()

    selector = _selector(env, probe)
    first = selector.choose()
    assert first.choice is None
    assert "subs-a: the probe refused for a reason that is not a key refusal" in (
        first.error
    )
    assert "flagged" not in first.error
    second = selector.choose()
    assert second.choice is not None
    assert second.choice.name == "subs-a"


def test_a_probe_that_does_not_parse_fails_the_selection_without_crashing():
    """A 200 the key parser cannot read, including an unlimited key, is
    an error selection, not an exception out of ``choose``. Kills letting
    ``PricingUnknownError`` escape into the claim handler."""
    from atlas_reviewer.pricing import PricingUnknownError

    def probe(key: str) -> KeyStatus:
        raise PricingUnknownError("non-JSON response from the key endpoint")

    selection = _selector(_env(_source()), probe).choose()
    assert selection.choice is None
    assert "subs-a: the key probe failed" in selection.error


def test_two_skips_keep_both_sources_and_both_reasons():
    """A probe failure and an over-ceiling key are different reasons.
    Kills collapsing every skip into one unattributed string."""
    env = _env(
        _source(),
        _source(name="high", key_env="ATLAS_FUNDING_HIGH", key_ceiling_usd="195"),
    )

    def probe(key: str) -> KeyStatus:
        if key == "sk-or-v1-subs-a":
            raise BoundaryError("OpenRouter HTTP 500")
        return _credit(limit="500")

    selection = _selector(env, probe).choose()
    assert "subs-a: the key probe failed" in selection.error
    assert "high: the key limit is over the source ceiling" in selection.error
    assert "sk-or" not in selection.error


def test_a_choice_repr_does_not_contain_the_key():
    """The dataclass repr is printable. The key value is not. Kills the
    default repr, which would include the credential."""
    choice = FundingChoice(
        "subs-a",
        "sk-or-v1-subs-a-secret",
        ("anthropic",),
        False,
        Decimal(195),
        True,
    )
    assert "sk-or-v1-subs-a-secret" not in repr(choice)
    assert "sk-or-v1-subs-a-secret" not in repr(FundingSelection(choice=choice))


def test_the_key_probe_classifies_401_and_402_and_never_echoes_the_body(monkeypatch):
    """The live probe's error is the status and the URL. The response
    body and the bearer token stay out of it. A 500 is a boundary
    error, not a key refusal. A 200 that is not a JSON object is not
    remaining credit. Kills classifying every non-200 as out of credit,
    putting the body on the error, and treating a malformed 200 as a
    key that still has credit. The 401, 402, 403, and 500 classifications
    agree with the route layer's map. Kills a second copy of that map."""
    secret = "sk-or-v1-probe-secret"
    seen: dict[str, object] = {}

    class Transport:
        def __init__(self, *_args, **_kwargs) -> None:
            return None

        def request(self, method, url, headers, body, timeout_s):
            seen["method"] = method
            seen["url"] = url
            seen["authorization"] = headers["Authorization"]
            status = seen.get("status", 200)
            return HttpResponse(status, {}, seen.get("payload", b"{}"))

    monkeypatch.setattr("atlas_reviewer.funding.UrllibTransport", Transport)
    payload = json.dumps(
        {
            "data": {
                "limit": 50,
                "limit_remaining": 40,
                "usage": 10,
                "include_byok_in_limit": True,
            }
        }
    ).encode()
    seen["payload"] = payload
    status = key_probe(secret)
    assert status.limit_remaining == Decimal(40)
    assert seen["method"] == "GET"
    assert seen["url"] == "https://openrouter.ai/api/v1/key"
    assert seen["authorization"] == f"Bearer {secret}"
    seen["status"] = 401
    seen["payload"] = b'{"error":"the body names the key sk-or-v1-probe-secret"}'
    with pytest.raises(KeyRefusedError) as refused:
        key_probe(secret)
    assert refused.value.review_error == KEY_AUTH_REFUSED
    assert secret not in str(refused.value)
    assert "the body" not in str(refused.value)
    seen["status"] = 402
    with pytest.raises(KeyRefusedError) as dry:
        key_probe(secret)
    assert dry.value.review_error == KEY_OUT_OF_CREDIT
    seen["status"] = 500
    with pytest.raises(BoundaryError) as failed:
        key_probe(secret)
    assert not isinstance(failed.value, KeyRefusedError)
    from atlas_reviewer.pricing import PricingUnknownError

    seen["status"] = 200
    seen["payload"] = b"not json, and the body names sk-or-v1-probe-secret"
    with pytest.raises(PricingUnknownError) as unparsed:
        key_probe(secret)
    assert secret not in str(unparsed.value)
    assert "not json" not in str(unparsed.value)
    seen["payload"] = b"\xff\xfe"
    with pytest.raises(PricingUnknownError) as unreadable:
        key_probe(secret)
    assert secret not in str(unreadable.value)
    seen["payload"] = b"[1, 2]"
    with pytest.raises(PricingUnknownError) as array:
        key_probe(secret)
    assert secret not in str(array.value)
    seen["payload"] = b"null"
    with pytest.raises(PricingUnknownError) as null_body:
        key_probe(secret)
    assert secret not in str(null_body.value)
    from atlas_reviewer.openrouter import key_refusal_or_boundary

    where = "https://openrouter.ai/api/v1/key"
    for status_code in (401, 402, 403, 500):
        seen["status"] = status_code
        mapped = key_refusal_or_boundary(
            status_code, f"OpenRouter HTTP {status_code} for {where}"
        )
        with pytest.raises(type(mapped)) as agreed:
            key_probe(secret)
        assert type(agreed.value) is type(mapped)
        assert getattr(agreed.value, "review_error", "") == getattr(
            mapped, "review_error", ""
        )


def test_the_sprites2_token_is_a_scrubbed_child_secret():
    """The beta organization's token rides the review child like the
    Sprites 1 token does: the child may hold it, and the service log
    scrubs it wherever the child's stderr or a run record quotes it --
    a second Fly organization's credential is as loud a leak as the
    first."""
    from atlas_reviewer.service import (
        ServiceConfig,
        _child_secrets,
        _service_secrets,
    )

    env = _env(_source())
    env["ATLAS_SPRITES2_TOKEN"] = "org2/secret"
    assert "org2/secret" in _child_secrets(env)
    assert "org2/secret" in _service_secrets(
        ServiceConfig(secret=SECRET, allowlist=frozenset({"o/r"})), env
    )


def test_a_funding_key_is_scrubbed_and_boot_does_not_probe(tmp_path, monkeypatch):
    """The subscription key is a secret the service log scrubs, and
    building the service does not call the key endpoint. Kills scrubbing
    only today's pilot variable, and probing at boot."""
    from atlas_reviewer.service import (
        ReviewServer,
        ServiceConfig,
        Worker,
        _child_secrets,
        _service_secrets,
        serve,
    )

    env = _env(_source())
    env["ATLAS_FUNDING_SUBS_A"] = "sk-or-v1-subscription-secret"
    assert "sk-or-v1-subscription-secret" in _child_secrets(env)
    assert "sk-or-v1-subscription-secret" in _service_secrets(
        ServiceConfig(secret=SECRET, allowlist=frozenset({"o/r"})), env
    )
    captured: dict[str, object] = {}
    real_init = Worker.__init__

    def init(self, *args, **kwargs):
        captured["funding"] = kwargs.get("funding")
        captured["tenant_active"] = kwargs.get("tenant_active")
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(Worker, "__init__", init)
    monkeypatch.setattr(Worker, "start", lambda self: None)
    monkeypatch.setattr(Worker, "stop", lambda self, timeout=30: None)

    def fake_init(self, config, board, log):
        self.config = config
        self.board = board
        self.log = log

    monkeypatch.setattr(ReviewServer, "__init__", fake_init)
    monkeypatch.setattr(ReviewServer, "serve_forever", lambda self: None)
    monkeypatch.setattr(ReviewServer, "server_close", lambda self: None)

    def probe(key):
        raise AssertionError(f"boot probed {key}")

    monkeypatch.setattr("atlas_reviewer.service.key_probe", probe)
    boot = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        **env,
    }
    assert serve(config_from_env(boot), boot) == 0
    assert captured["funding"] is not None
    tenant_active = captured["tenant_active"]
    assert callable(tenant_active)
    assert tenant_active() is False


def test_a_tier_model_a_standard_source_cannot_serve_is_a_boot_failure(tmp_path):
    """D1172: the service picks the funding source by the standard model
    before the review picks its tier, so a tier model that source's
    filter refuses stops the process, and a mistyped one does too."""
    from atlas_reviewer.service import ServiceError, config_from_env

    env = {
        **_env(_source()),
        "ATLAS_GITHUB_WEBHOOK_SECRET": "s" * 40,
        "ATLAS_REVIEWER_STATE_DIR": str(tmp_path),
        "ATLAS_SERVICE_PROVIDER": "offline",
        "ATLAS_REPO_ALLOWLIST": "o/r",
    }
    config_from_env({**env, "ATLAS_MODEL_STRONG": "anthropic/claude-large"})
    with pytest.raises(ServiceError, match="ATLAS_MODEL_STRONG"):
        config_from_env({**env, "ATLAS_MODEL_STRONG": "openai/gpt-large"})
    with pytest.raises(ServiceError, match="ATLAS_MODEL_FAST"):
        config_from_env({**env, "ATLAS_MODEL_FAST": "small"})
    # D1177: a mistyped tier wall factor stops the process too.
    config_from_env({**env, "ATLAS_MODEL_STRONG_WALL_FACTOR": "2"})
    with pytest.raises(ServiceError, match="ATLAS_MODEL_STRONG_WALL_FACTOR"):
        config_from_env({**env, "ATLAS_MODEL_STRONG_WALL_FACTOR": "fast"})


def test_a_refusal_is_rechecked_after_the_interval_not_kept_until_restart():
    """D1254: a key limit resets on its own window and a transient refusal
    clears by itself, so a refused source is skipped only for
    `recheck_s`. Before it passes the next source serves; once it passes
    the refused source is probed and chosen again, its notice cause gone.
    A probe-time refusal ages the same way. Kills the remembered-forever
    mutant and an off-by-one at the boundary."""
    now = [100.0]
    env = _env(
        _source(),
        _source(name="subs-b", key_env="ATLAS_FUNDING_SUBS_B"),
    )
    sources = load_funding_sources(env)
    assert sources is not None
    selector = FundingSelector(
        sources,
        env,
        lambda key: _credit(),
        MODEL_ID,
        recheck_s=60,
        clock=lambda: now[0],
    )
    assert selector.mark_refused("subs-a") is True
    assert selector.mark_refused("subs-b") is False
    assert selector.unavailable_notice() != ""
    now[0] += 59
    assert selector.choose().choice is None
    now[0] += 1
    chosen = selector.choose().choice
    assert chosen is not None
    assert chosen.name == "subs-a"
    assert selector.unavailable_names() == ()

    dry: list[str] = []

    def probe(key: str) -> KeyStatus:
        if key.endswith("subs-a"):
            dry.append(key)
            return _credit(remaining="0")
        return _credit()

    aged = FundingSelector(
        sources, env, probe, MODEL_ID, recheck_s=60, clock=lambda: now[0]
    )
    assert aged.choose().choice.name == "subs-b"
    assert aged.choose().choice.name == "subs-b"
    assert len(dry) == 1
    now[0] += 60
    aged.choose()
    assert len(dry) == 2


# ------------------------------------------------------ OpenCode Go (D1287)


def _go(**overrides: object) -> dict[str, object]:
    item: dict[str, object] = {
        "name": "go",
        "kind": "opencode-go",
        "key_env": "ATLAS_FUNDING_GO",
        "model_filter": "anthropic/claude-haiku-5.5",
        "wire_model": "claude-haiku-5-5",
    }
    item.update(overrides)
    return item


def test_a_go_source_parses_with_only_its_own_fields():
    (go, orsrc) = load_funding_sources(_env(_go(), _source(name="or")))  # type: ignore[misc]
    assert (go.kind, go.wire_model, go.providers, go.byok) == (
        "opencode-go",
        "claude-haiku-5-5",
        (),
        False,
    )
    assert go.allows("anthropic/claude-haiku-5.5")
    assert not go.allows("anthropic/claude-sonnet-5.5")
    assert orsrc.kind == "openrouter"


@pytest.mark.parametrize(
    "bad",
    [
        _go(providers=["anthropic"]),
        _go(model_filter="anthropic/*"),
        _go(model_filter="*"),
        _go(wire_model="Not A Model"),
        _go(kind="bogus"),
    ],
)
def test_a_malformed_go_source_is_refused(bad):
    with pytest.raises(ValueError):
        load_funding_sources(_env(bad))


def test_a_go_source_missing_its_wire_model_is_refused():
    item = _go()
    del item["wire_model"]
    with pytest.raises(ValueError, match="missing a field"):
        load_funding_sources(_env(item))


def _go_selector(env, go_probe, probe=None):
    sources = load_funding_sources(env)
    assert sources is not None
    return FundingSelector(
        sources,
        env,
        probe or (lambda _k: pytest.fail("OpenRouter probed")),
        "anthropic/claude-haiku-5.5",
        go_probe=go_probe,
    )


def test_a_go_source_that_is_open_is_chosen_with_its_endpoint():
    selection = _go_selector(_env(_go(), _source(name="or")), lambda _k: None).choose()
    choice = selection.choice
    assert choice is not None and choice.name == "go"
    assert choice.endpoint == "https://opencode.ai/inference/go/openai/v1"
    assert (choice.wire_model, choice.model) == (
        "claude-haiku-5-5",
        "anthropic/claude-haiku-5.5",
    )


def test_a_spent_go_window_falls_through_to_the_next_source():
    def spent(_key):
        raise KeyRefusedError("limit", review_error=KEY_OUT_OF_CREDIT)

    selector = _go_selector(
        _env(_go(), _source(name="or")), spent, lambda _k: _credit()
    )
    choice = selector.choose().choice
    assert choice is not None and choice.name == "or" and choice.endpoint == ""
    assert selector.unavailable_names() == ("go",)


def test_a_failing_go_probe_skips_the_source_without_marking_it():
    def down(_key):
        raise BoundaryError("down")

    selector = _go_selector(_env(_go()), down)
    selection = selector.choose()
    assert selection.choice is None and "usage probe failed" in selection.error
    assert selector.unavailable_names() == ()


@pytest.mark.parametrize(
    ("status", "body", "outcome"),
    [
        (200, {"rolling": "ok", "weekly": "ok", "monthly": "ok"}, None),
        (200, {"rolling": "ok", "weekly": "limited", "monthly": "ok"}, "weekly"),
        (403, None, "auth"),
        (500, None, "boundary"),
    ],
)
def test_the_go_usage_probe_classifies_each_window(monkeypatch, status, body, outcome):
    from atlas_reviewer.funding import go_usage_probe

    def window(state):
        return {"status": state, "percent": 100 if state != "ok" else 3}

    payload = json.dumps(
        {"usage": {k: window(v) for k, v in (body or {}).items()}}
    ).encode()

    class Transport:
        def request(self, method, url, headers, body, timeout_s):
            assert url == "https://opencode.ai/inference/go/v1/usage"
            return HttpResponse(status, {}, payload)

    monkeypatch.setattr("atlas_reviewer.funding.UrllibTransport", Transport)
    if outcome is None:
        go_usage_probe("oc_sk_x")
    elif outcome == "boundary":
        with pytest.raises(BoundaryError):
            go_usage_probe("oc_sk_x")
    else:
        with pytest.raises(KeyRefusedError) as exc:
            go_usage_probe("oc_sk_x")
        assert exc.value.review_error == (
            KEY_AUTH_REFUSED if outcome == "auth" else KEY_OUT_OF_CREDIT
        )


def test_the_service_boots_with_a_go_source_beside_a_strong_tier():
    """A Go source serves one model and its child applies no tier, so the
    boot check that every source allow each tier's model leaves it out.
    Kills refusing to boot the production configuration (a strong tier
    set) the moment a Go source is listed."""
    env = _env(_go(), _source(name="or"))
    env.update(
        {
            "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
            "ATLAS_SERVICE_PROVIDER": "offline",
            "ATLAS_MODEL": "anthropic/claude-haiku-5.5",
            "ATLAS_MODEL_STRONG": "anthropic/claude-sonnet-5.5",
        }
    )
    config_from_env(env)


@pytest.mark.parametrize("bad", ["sk-or-v1\n-subs", "\u201csk-or-v1-subs\u201d"])
def test_a_key_that_no_request_could_carry_is_refused_by_its_position(bad):
    """Issue #1388: the start accepted it, and every review then failed."""
    good, broken = _source(name="a"), _source(name="b", key_env="ATLAS_FUNDING_B")
    with pytest.raises(ValueError, match="source 1 names a key variable") as exc:
        load_funding_sources(_env(good, broken, ATLAS_FUNDING_B=bad))
    assert bad not in str(exc.value)


def test_a_key_pasted_with_a_line_break_is_the_stripped_key_everywhere():
    from atlas_reviewer.funding import self_test_key_document

    env = _env(_source(), ATLAS_FUNDING_SUBS_A="sk-or-v1-subs-a\n")
    probed: list[str] = []

    def probe(key: str) -> KeyStatus:
        probed.append(key)
        return _credit()

    choice = _selector(env, probe).choose().choice
    assert choice is not None and choice.key == "sk-or-v1-subs-a"
    assert probed == ["sk-or-v1-subs-a"]
    assert funding_key_values(env) == ("sk-or-v1-subs-a",)
    assert json.loads(self_test_key_document(env))[0]["key"] == "sk-or-v1-subs-a"


def test_an_unusable_key_falls_through_to_the_next_source():
    env = _env(_source(name="a"), _source(name="b", key_env="ATLAS_FUNDING_B"))
    selector = _selector(env, lambda key: _credit())
    env["ATLAS_FUNDING_SUBS_A"] = "sk-or\n-v1"
    choice = selector.choose().choice
    assert choice is not None and choice.name == "b"
    env["ATLAS_FUNDING_B"] = "sk-or\n-v1"
    assert "a: the key is not usable" in selector.choose().error


def test_the_service_refuses_an_unusable_single_key_at_the_start():
    base = {
        "ATLAS_GITHUB_WEBHOOK_SECRET": SECRET,
        "ATLAS_ALLOW_LIVE_INFERENCE": "1",
    }
    with pytest.raises(ServiceError, match="ATLAS_OPENROUTER_API_KEY: an API key") as e:
        config_from_env({**base, "ATLAS_OPENROUTER_API_KEY": "sk-or\n-v1"})
    assert "sk-or" not in str(e.value)
    config_from_env({**base, "ATLAS_OPENROUTER_API_KEY": "sk-or-v1\n"})
