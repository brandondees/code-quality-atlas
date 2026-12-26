"""The per-job inputs a worker gets from the coordinator (D1232)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from atlas_reviewer import service_jobinputs as ji
from atlas_reviewer.domain import PrEvent
from atlas_reviewer.funding import FundingChoice
from atlas_reviewer.http import BoundaryError, HttpResponse
from atlas_reviewer.installation_store import InstallationStoreError, TenantCredentials
from atlas_reviewer.review_wide import InstallationLimits

EVENT = PrEvent("o/r", 7, "a" * 40)
TOKEN = "t" * 32
TENANT = TenantCredentials("https://llm.example/v1", "tenant-secret-key", "m1")
FUNDING = FundingChoice(
    "ops", "operator-secret-key", ("p1", "p2"), True, Decimal("12.50"), False
)
LIMITS = InstallationLimits(Decimal("3.25"), 900.0, "standard")


def test_inputs_round_trip_through_json():
    for inputs in (
        ji.JobInputs("ghs_x", TENANT, None, LIMITS),
        ji.JobInputs("", None, FUNDING, InstallationLimits()),
        ji.JobInputs("", None, None, LIMITS, "operator-env-key"),
        ji.JobInputs("", settings={"ATLAS_REVIEW_CEILING_USD": "3"}),
    ):
        assert ji.inputs_from_json(ji.inputs_to_json(inputs)) == inputs
    assert ji.inputs_from_json({}) == ji.JobInputs()
    assert "ghs_x" not in repr(ji.JobInputs("ghs_x"))
    assert "tenant-secret-key" not in repr(ji.JobInputs("", TENANT))
    assert "op-key" not in repr(ji.JobInputs(operator_key="op-key"))


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        ([], "inputs"),
        ({"token": 1}, "token"),
        ({"tenant": {"base_url": "u", "key": 5, "model": "m"}}, "key"),
        ({"tenant": "x"}, "tenant"),
        ({"funding": "x"}, "funding"),
        ({"funding": {"providers": "p"}}, "providers"),
        (
            {"funding": {"providers": [], "require_zdr": 1, "byok": False}},
            "funding flags",
        ),
        ({"installation": "x"}, "installation"),
        ({"installation": {"ceiling": 1}}, "ceiling"),
        ({"installation": {"wall_s": True}}, "wall_s"),
        # Past float's range: float() raises OverflowError, not a value.
        ({"installation": {"wall_s": 10**309}}, "wall_s"),
        ({"installation": {"wall_s": float("inf")}}, "wall_s"),
        ({"installation": {"wall_s": -1}}, "wall_s"),
        ({"operator_key": 3}, "operator_key"),
        ({"installation": {"tier_floor": 2}}, "tier_floor"),
        ({"installation": {"mode_cap": 2}}, "mode_cap"),
        ({"settings": "x"}, "settings"),
        ({"settings": {"ATLAS_MODEL": 3}}, "settings"),
    ],
)
def test_malformed_inputs_name_the_field(raw, field):
    with pytest.raises(ji.JobInputsError, match=f"field {field}"):
        ji.inputs_from_json(raw)


def test_a_malformed_number_does_not_echo_the_value():
    raw = ji.inputs_to_json(ji.JobInputs("", None, FUNDING))
    raw["funding"]["key_ceiling_usd"] = "operator-secret-key"
    with pytest.raises(ji.JobInputsError) as caught:
        ji.inputs_from_json(raw)
    assert "operator-secret-key" not in str(caught.value)


def _raise(exc):
    def source():
        raise exc

    return source


def test_the_resolver_fails_the_review_the_way_a_local_run_does():
    minted = lambda env, event: ("ghs_tok", "")
    store_down = InstallationStoreError("store down")
    resolve = ji.make_resolver({}, read_token=minted, tenant_source=_raise(store_down))
    assert resolve(EVENT, None) == "the tenant path refused: store down"
    resolve = ji.make_resolver({}, read_token=minted, limits_source=_raise(store_down))
    assert "review limits could not be read: store down" in resolve(EVENT, None)
    resolve = ji.make_resolver({}, read_token=lambda env, event: ("", "no mint"))
    assert resolve(EVENT, None) == "no mint"


def test_the_resolver_keeps_the_tenant_and_operator_paths_apart():
    registered: list[str] = []
    resolve = ji.make_resolver(
        {},
        read_token=lambda env, event: ("ghs_tok", ""),
        tenant_source=lambda: TENANT,
        limits_source=lambda: LIMITS,
        register_secret=registered.append,
    )
    # A tenant run never carries the operator's funding choice.
    assert resolve(EVENT, FUNDING) == ji.JobInputs("ghs_tok", TENANT, None, LIMITS)
    assert registered == ["tenant-secret-key"]
    env = {"ATLAS_OPENROUTER_API_KEY": "operator-env-key"}
    operator = ji.make_resolver(env, read_token=lambda env, event: ("", ""))
    # A funded run carries the choice's key and never the default one.
    assert operator(EVENT, FUNDING) == ji.JobInputs("", None, FUNDING)
    # With no named source the default key travels, as a local child
    # inherits it from the parent.
    assert operator(EVENT, None) == ji.JobInputs(
        "", None, None, InstallationLimits(), "operator-env-key"
    )
    tenant = ji.make_resolver(
        env, read_token=lambda env, event: ("", ""), tenant_source=lambda: TENANT
    )
    assert tenant(EVENT, None).operator_key == ""


def test_the_registry_answers_only_the_runs_token():
    registry = ji.JobRegistry()
    with pytest.raises(ValueError):
        registry.put("short", ji.JobInputs())
    registry.put(TOKEN, ji.JobInputs("ghs_tok"))
    assert registry.answer(TOKEN) == ji.JobInputs("ghs_tok")
    assert registry.answer("u" * 32) is None
    assert registry.answer("") is None
    registry.drop(TOKEN)
    assert registry.answer(TOKEN) is None


def test_the_registry_answers_only_while_the_run_is_held():
    held = {TOKEN: True}
    registry = ji.JobRegistry(held=lambda token: held[token])
    registry.put(TOKEN, ji.JobInputs("ghs_tok"))
    assert registry.answer(TOKEN) == ji.JobInputs("ghs_tok")
    held[TOKEN] = False  # finished, cancelled, or lapsed
    assert registry.answer(TOKEN) is None
    down = ji.JobRegistry(held=_raise(RuntimeError("db down")))
    down.put(TOKEN, ji.JobInputs("ghs_tok"))
    assert down.answer(TOKEN) is None


def test_the_registry_mints_the_read_token_again_at_the_ask():
    registry = ji.JobRegistry()
    registry.put(TOKEN, ji.JobInputs("ghs_submit", None, FUNDING), lambda: "ghs_fresh")
    assert registry.answer(TOKEN) == ji.JobInputs(
        "ghs_fresh", None, FUNDING, token_is_new=True
    )
    # A refresh that fails or mints nothing keeps the submit-time token.
    for refresh in (lambda: "", _raise(RuntimeError("no mint"))):
        registry.put(TOKEN, ji.JobInputs("ghs_submit"), refresh)
        assert registry.answer(TOKEN) == ji.JobInputs("ghs_submit")
    # A run that never had a token does not get one at the ask.
    registry.put(TOKEN, ji.JobInputs(""), lambda: "ghs_fresh")
    assert registry.answer(TOKEN) == ji.JobInputs("")


@pytest.mark.parametrize(
    ("method", "path", "auth"),
    [
        ("GET", "/inputs", f"Bearer {TOKEN}"),
        ("POST", "/other", f"Bearer {TOKEN}"),
        ("POST", "/inputs", f"Basic {TOKEN}"),
        ("POST", "/inputs", "Bearer " + "u" * 32),
        ("POST", "/inputs", ""),
    ],
)
def test_every_refusal_is_the_same_404(method, path, auth):
    registry = ji.JobRegistry()
    registry.put(TOKEN, ji.JobInputs("ghs_tok"))
    assert ji.handle_inputs(registry, method, path, auth) == (404, b"not found\n")


def test_the_listener_serves_a_worker_end_to_end():
    registry = ji.JobRegistry()
    inputs = ji.JobInputs("ghs_tok", None, FUNDING, LIMITS)
    registry.put(TOKEN, inputs)
    server = ji.start_inputs_server(registry, 0, host="127.0.0.1")
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        assert ji.fetch_inputs(url, TOKEN) == inputs
        with pytest.raises(ji.JobInputsError, match="HTTP 404"):
            ji.fetch_inputs(url, "u" * 32)
        import urllib.request

        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(f"{url}/inputs", timeout=5)  # a GET
        assert caught.value.code == 404
        assert caught.value.read() == b"not found\n"
    finally:
        server.shutdown()
        server.server_close()


class _Transport:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def stream(self, method, url, headers, body, window, max_bytes=None):
        self.calls.append((method, url, dict(headers), window))
        if self.error is not None:
            raise self.error
        return self.response


def test_fetch_failures_are_job_input_errors():
    down = _Transport(error=BoundaryError("refused"))
    with pytest.raises(ji.JobInputsError, match="could not reach the coordinator"):
        ji.fetch_inputs("http://c:8081/", TOKEN, transport=down)
    assert down.calls[0][1] == "http://c:8081/inputs"
    assert down.calls[0][2]["Authorization"] == f"Bearer {TOKEN}"
    # One deadline for the whole exchange, not one per read.
    assert down.calls[0][3] == ji.StreamWindow(total_s=ji.FETCH_TIMEOUT_S)
    garbled = _Transport(HttpResponse(200, {}, b"not json"))
    with pytest.raises(ji.JobInputsError, match="not JSON"):
        ji.fetch_inputs("http://c:8081", TOKEN, transport=garbled)


def test_the_inputs_port_is_never_the_public_one():
    assert ji.inputs_port({}) == 8081
    assert ji.inputs_port({ji.JOB_INPUTS_PORT_ENV: " 9000 "}) == 9000
    for bad in ("8080", "0", "70000", "x", "\u00b2", "\u0663", "9" * 5000):
        with pytest.raises(ValueError, match="other than 8080"):
            ji.inputs_port({ji.JOB_INPUTS_PORT_ENV: bad})


GO_FUNDING = FundingChoice(
    "go",
    "go-secret-key",
    (),
    False,
    Decimal(1),
    False,
    "https://opencode.ai/inference/go/openai/v1",
    "claude-haiku-5-5",
    "anthropic/claude-haiku-5.5",
)


def test_a_go_choice_round_trips_and_resolves_to_endpoint_credentials():
    inputs = ji.JobInputs("", None, GO_FUNDING)
    assert ji.inputs_from_json(ji.inputs_to_json(inputs)) == inputs
    # Inputs an older coordinator wrote carry none of the new fields.
    old = ji.inputs_to_json(ji.JobInputs("", TENANT, FUNDING))
    for gone in ("wire_model", "session_header"):
        old["tenant"].pop(gone)
    for gone in ("endpoint", "wire_model", "model"):
        old["funding"].pop(gone)
    assert ji.inputs_from_json(old) == ji.JobInputs("", TENANT, FUNDING)
    registered: list[str] = []
    resolve = ji.make_resolver(
        {},
        read_token=lambda env, event: ("ghs_tok", ""),
        register_secret=registered.append,
    )
    got = resolve(EVENT, GO_FUNDING)
    assert isinstance(got, ji.JobInputs) and got.funding == GO_FUNDING
    assert got.tenant == TenantCredentials(
        GO_FUNDING.endpoint,
        "go-secret-key",
        "anthropic/claude-haiku-5.5",
        "claude-haiku-5-5",
        True,
    )
    assert got.operator_key == "" and registered == ["go-secret-key"]
    # An OpenRouter choice resolves exactly as before.
    assert resolve(EVENT, FUNDING) == ji.JobInputs("ghs_tok", None, FUNDING)
