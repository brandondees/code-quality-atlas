# SPDX-License-Identifier: MIT
"""The tenant-supplied model endpoint's client (config slice S10, part
A): the operator price table as the pricing source with zero-priced
models allowed, the settlement that never reads `usage.cost` or
`cost_details.upstream_inference_cost`, the reservations computed from
operator inputs, the named failures (auth, quota, endpoint down, egress,
unknown price), and the never-echoed key. Offline: fake transports and
catalogs only."""

import contextlib
import json
from decimal import Decimal

import pytest

from atlas_reviewer.attestation import body_markers
from atlas_reviewer.budget import CallLimits
from atlas_reviewer.cache_stats import CacheTurn
from atlas_reviewer.egress import EgressRefused, RequestNotSent
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.installation_store import TenantCredentials
from atlas_reviewer.lens_loop import (
    AgenticLimits,
    FinalReply,
    Spend,
    ToolCalls,
    ToolRequest,
    TurnRequest,
    UserText,
    resolve_per_call,
)
from atlas_reviewer.limit_stop import LimitRefused
from atlas_reviewer.ports import (
    KEY_AUTH_REFUSED,
    KEY_OUT_OF_CREDIT,
    BoundaryError,
    KeyRefusedError,
    TransportError,
)
from atlas_reviewer.pricing import PricingUnknownError
from atlas_reviewer.prompt import Prompt
from atlas_reviewer.tenant_provider import (
    ENV_TENANT_BASE_URL,
    ENV_TENANT_MODEL,
    ENV_TENANT_MODEL_KEY,
    TenantEndpointProvider,
    TenantLensModel,
    _refuse_status,
    tenant_environment,
    terms_from_catalog,
)
from atlas_reviewer.tool_model import _bounds

from .helpers import UNREADABLE_JSON, cut_answer

CREDENTIALS = TenantCredentials(
    "https://models.example.invalid/api/v1",
    "sk-tenant-fixture-not-a-real-key",
    "openai/gpt-4o",
)
PROMPT = Prompt("be brief.", "review this diff.", ("diff",))


def _catalog_doc(
    *,
    prompt="0.0000015",
    completion="0.0000075",
    model_id="openai/gpt-4o",
    context=200_000,
    completion_cap=64_000,
    cache_rates=None,
):
    return {
        "data": {
            "id": model_id,
            "pricing": {
                "prompt": prompt,
                "completion": completion,
                **(cache_rates or {}),
            },
            "context_length": context,
            "top_provider": {"max_completion_tokens": completion_cap},
        }
    }


def _provider(
    responses,
    *,
    credentials=CREDENTIALS,
    catalog=None,
    limits=None,
    sleep=lambda _s: None,
):
    """A provider whose transport answers `responses` in order and whose
    catalog is injected. Each transport call records what it was sent."""

    class _Transport:
        def __init__(self):
            self.calls: list[dict[str, object]] = []
            self._last: object = None

        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            self.calls.append(
                {
                    "method": method,
                    "url": url,
                    "headers": dict(headers),
                    "body": body,
                    "timeout_s": timeout_s,
                }
            )
            # An empty list repeats the last answer, the way a live
            # transport fails the same way twice in a row.
            answer = responses.pop(0) if responses else self._last
            self._last = answer
            if isinstance(answer, Exception):
                raise answer

            class _Resp:
                status = answer[0]
                body = answer[1]

                @staticmethod
                def header(name):
                    return answer[2].get(name) if len(answer) > 2 else None

            return _Resp()

    transport = _Transport()
    provider = TenantEndpointProvider(
        transport,  # type: ignore[arg-type]
        credentials,
        limits=limits or CallLimits(),
        catalog=catalog if catalog is not None else (lambda _path: _catalog_doc()),
        sleep=sleep,
    )
    return provider, transport


_UNSET = object()


def _completion_body(
    *,
    prompt_tokens=100,
    completion_tokens=20,
    reasoning_tokens=None,
    cost=None,
    upstream=None,
    model="openai/gpt-4o",
    content="Findings: none that survived verification.",
    finish="stop",
    cache=None,
):
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
    }
    if reasoning_tokens is not None:
        usage["completion_tokens_details"] = {"reasoning_tokens": reasoning_tokens}
    if cache is not None:
        usage["prompt_tokens_details"] = cache
    if cost is not None:
        usage["cost"] = cost
    if upstream is not _UNSET and upstream is not None:
        usage["cost_details"] = {"upstream_inference_cost": upstream}
    return json.dumps(
        {
            "id": "x",
            "model": model,
            "choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": usage,
        }
    ).encode()


# --------------------------------------------------------- the price table


def test_the_price_table_prices_the_model_at_the_operators_rates():
    terms = terms_from_catalog(_catalog_doc(), "openai/gpt-4o")
    assert terms.prompt_rate == Decimal("0.0000015")
    assert terms.completion_rate == Decimal("0.0000075")
    assert terms.context_length == 200_000
    assert terms.max_completion_tokens == 64_000


def test_a_zero_priced_model_is_allowed_by_the_price_table():
    """D81's 5:13 PM CT answer to Q3: the dollar bounds accumulate
    nothing for it, so the call caps and walls are its bound."""
    terms = terms_from_catalog(
        _catalog_doc(prompt="0", completion="0"), "openai/gpt-4o"
    )
    assert terms.prompt_rate == 0
    assert terms.completion_rate == 0
    assert terms.input_rate == 0


def test_a_model_with_no_price_table_entry_is_refused_with_the_reason_named():
    with pytest.raises(BoundaryError) as exc:
        terms_from_catalog({}, "openai/gpt-4o")
    assert "price table" in str(exc.value)


def test_a_price_table_entry_for_another_model_is_refused():
    with pytest.raises(BoundaryError) as exc:
        terms_from_catalog(_catalog_doc(model_id="other/model"), "openai/gpt-4o")
    assert "not 'openai/gpt-4o'" in str(exc.value)


def test_preflight_reads_the_operators_table_and_caches_it():
    reads: list[str] = []
    provider, transport = _provider(
        [], catalog=lambda path: reads.append(path) or _catalog_doc()
    )
    terms = provider.preflight()
    assert terms.prompt_rate == Decimal("0.0000015")
    provider.preflight()
    assert reads == ["/model/openai/gpt-4o"]
    assert transport.calls == []


def test_an_unreadable_price_table_refuses_with_the_reason_named():
    provider, _transport = _provider([], catalog=lambda _path: {"no": "entry"})
    with pytest.raises(BoundaryError) as exc:
        provider.preflight()
    assert "price table" in str(exc.value)


# ------------------------------------------------------- the env resolver


def test_the_child_env_resolver_answers_none_when_no_variable_is_set():
    assert tenant_environment({}) is None


def test_the_child_env_resolver_builds_the_credentials():
    route = tenant_environment(
        {
            ENV_TENANT_MODEL_KEY: "sk-x",
            ENV_TENANT_BASE_URL: "https://models.example.invalid/api/v1",
            ENV_TENANT_MODEL: "openai/gpt-4o",
        }
    )
    assert route == TenantCredentials(
        "https://models.example.invalid/api/v1", "sk-x", "openai/gpt-4o"
    )


def test_a_partial_tenant_environment_refuses_naming_the_missing_variable():
    for partial in (
        {ENV_TENANT_MODEL_KEY: "sk-x"},
        {ENV_TENANT_BASE_URL: "https://x.invalid"},
        {ENV_TENANT_MODEL: "openai/gpt-4o"},
        {ENV_TENANT_MODEL_KEY: "sk-x", ENV_TENANT_BASE_URL: "https://x.invalid"},
        {ENV_TENANT_BASE_URL: "https://x.invalid", ENV_TENANT_MODEL: "openai/gpt-4o"},
    ):
        with pytest.raises(BoundaryError) as exc:
            tenant_environment(partial)
        assert "incomplete" in str(exc.value)


# -------------------------------------------------------- the client path


def test_a_completed_call_settles_from_tokens_at_the_operators_table():
    provider, transport = _provider(
        [(200, _completion_body(prompt_tokens=1000, completion_tokens=200))]
    )
    assert provider.preflight() is not None
    text = provider.complete(PROMPT)
    assert "no model findings" not in text
    (call,) = transport.calls
    assert call["url"] == "https://models.example.invalid/api/v1/chat/completions"
    body = json.loads(call["body"])  # type: ignore[arg-type]
    assert body["model"] == "openai/gpt-4o"
    assert body["messages"][0]["content"] == "be brief."
    # The Authorization header carries the key; the URL never does.
    assert call["headers"]["Authorization"] == f"Bearer {CREDENTIALS.key}"
    assert "sk-tenant" not in call["url"]
    # 1000 input at $1.50/M + 200 output at $7.50/M = $0.003.
    record = provider.budget.calls[0]
    assert record.actual_usd == Decimal("0.0030")


def test_a_reported_usage_cost_is_never_read_on_the_tenant_path():
    """The pin the plan demands (D81 §4): the endpoint's own cost
    figures -- `usage.cost` and `cost_details.upstream_inference_cost`
    -- are not the tenant path's accounting. A hostile endpoint that
    reports $0.00 (or anything) cannot change what the tokens priced."""
    provider, _transport = _provider(
        [
            (
                200,
                _completion_body(
                    prompt_tokens=1000,
                    completion_tokens=200,
                    cost="0.00",
                    upstream="0.00",
                ),
            )
        ]
    )
    provider.preflight()
    provider.complete(PROMPT)
    record = provider.budget.calls[0]
    assert record.actual_usd == Decimal("0.0030")


def test_a_deflated_reported_count_changes_only_the_settled_total():
    """The second pin: the reservation comes from operator inputs (the
    byte bound and the operator's caps), before the endpoint answers; a
    deflated reported count can only shrink the settled figure -- the
    tenant's own ledger number -- never the reservation."""
    provider, _transport = _provider(
        [(200, _completion_body(prompt_tokens=1, completion_tokens=1))]
    )
    provider.preflight()
    provider.complete(PROMPT)
    (record,) = provider.budget.calls
    assert record.reserved_usd > Decimal("0.10")
    assert record.actual_usd == Decimal("0.000009")
    assert record.reserved_usd > record.actual_usd


def test_a_zero_priced_model_settles_at_zero():
    provider, _transport = _provider(
        [(200, _completion_body(prompt_tokens=5000, completion_tokens=900))],
        catalog=lambda _path: _catalog_doc(prompt="0", completion="0"),
    )
    provider.preflight()
    provider.complete(PROMPT)
    (record,) = provider.budget.calls
    assert record.actual_usd == 0


def _settled_with_cache(cache):
    """The one call's record after a reply of 1000 prompt and 200
    completion tokens with this cache detail, on a model whose cache
    write costs more than its prompt rate."""
    rates = {"input_cache_read": "0.00000015", "input_cache_write": "0.000003"}
    provider, _transport = _provider(
        [
            (
                200,
                _completion_body(
                    prompt_tokens=1000, completion_tokens=200, cache=cache
                ),
            )
        ],
        catalog=lambda _path: _catalog_doc(cache_rates=rates),
    )
    provider.preflight()
    provider.complete(PROMPT)
    (record,) = provider.budget.calls
    return record


# Each row adds 200 output tokens at $7.50/M = $0.0015.
@pytest.mark.parametrize(
    ("cache", "expected"),
    [
        # 800 reads at $0.15/M; the other 200 may hold a write: $3.00/M.
        ({"cached_tokens": 800}, Decimal("0.00222")),
        ({"cached_tokens": 800, "cache_write_tokens": None}, Decimal("0.00222")),
        ({"cached_tokens": 0}, Decimal("0.0045")),
        # A reported zero is an answer: nothing hides in the rest.
        ({"cached_tokens": 0, "cache_write_tokens": 0}, Decimal("0.0030")),
        # Both reported: 800 reads, 100 writes, 100 at $1.50/M.
        ({"cached_tokens": 800, "cache_write_tokens": 100}, Decimal("0.00207")),
    ],
    ids=["reads-only", "null-write", "no-reads", "no-write", "both-counts"],
)
def test_an_unreported_write_count_prices_the_rest_at_the_input_rate(cache, expected):
    """Issue #1361: the operator path's rule, which this path's copy
    lacked. Priced at the prompt rate, a cache write the endpoint did not
    report settles below what the operator's table charges for it."""
    assert _settled_with_cache(cache).actual_usd == expected


@pytest.mark.parametrize(
    "cache",
    [
        {"cached_tokens": 0, "cache_write_tokens": "1000"},
        {"cached_tokens": -1, "cache_write_tokens": 0},
        {"cached_tokens": True},
        {"cached_tokens": 800, "cache_write_tokens": 10.5},
    ],
    ids=["text-write", "negative-read", "boolean-read", "fractional-write"],
)
def test_an_unreadable_cache_count_keeps_the_reservation(cache):
    """Issue #1361: a count that is present but not a non-negative
    integer is not "unreported", so the call stays unpriced and its
    reservation is the bill."""
    record = _settled_with_cache(cache)
    assert record.actual_usd is None
    assert record.held is False
    assert record.committed_usd == record.reserved_usd


def test_an_auth_error_names_itself_and_never_the_key():
    provider, _transport = _provider([(401, b'{"error": "bad key"}')])
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert "auth error (HTTP 401" in str(exc.value)
    assert CREDENTIALS.key not in str(exc.value)
    # The endpoint's own words about the failure ride as the bounded
    # excerpt (fix round 1 on #1044), raw here, scrubbed wherever the
    # internal surfaces render it.
    assert exc.value.body_excerpt == '{"error": "bad key"}'


def test_an_error_bodys_excerpt_rides_on_a_tenant_failure():
    """Fix round 1 on #1044: a non-200 no longer throws the body away --
    the raised error carries the same bounded excerpt the OpenRouter path
    attaches, so a tenant endpoint failure is diagnosable from the
    internal record. The message stays controller text; the excerpt is
    raw here and scrubbed wherever it renders, and the posted comment
    renders no lens failure text at all."""
    provider, _transport = _provider([(500, b'{"error": "upstream\n  exploded"}')])
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert exc.value.body_excerpt == '{"error": "upstream exploded"}'
    assert "upstream" not in str(exc.value)


def test_a_tenant_retryable_failure_keeps_the_excerpt_through_its_reraise():
    provider, _transport = _provider(
        [(503, b'{"error": "overloaded"}')], limits=CallLimits(max_calls=1)
    )
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert exc.value.body_excerpt == '{"error": "overloaded"}'
    assert "overloaded" not in str(exc.value)


def test_a_refused_key_classifies_as_a_review_error():
    """D92, as its fix round 3 settles the mapping: the tenant path's
    authentication (401) and quota (402) refusals raise `KeyRefusedError`
    with the fixed cause text, so the agentic loop stops the review
    instead of retrying and booking the worst case. Kills the
    plain-boundary mutant, which would leave the refusal retryable in the
    loop."""
    provider, _transport = _provider([(402, b'{"error": "no credits"}')])
    provider.preflight()
    with pytest.raises(KeyRefusedError) as quota:
        provider.complete(PROMPT)
    assert quota.value.review_error == KEY_OUT_OF_CREDIT
    auth, _transport = _provider([(401, b'{"error": "bad key"}')])
    auth.preflight()
    with pytest.raises(KeyRefusedError) as refused:
        auth.complete(PROMPT)
    assert refused.value.review_error == KEY_AUTH_REFUSED


@pytest.mark.parametrize(
    ("status", "cause"),
    [
        (401, KEY_AUTH_REFUSED),
        (402, KEY_OUT_OF_CREDIT),
    ],
)
def test_the_adapters_refusal_path_classifies_the_key_refusals(status, cause):
    """D92's fix round 3, and the round-1 review's test gap: the adapter's
    own refusal path (`_refuse_status`, which `TenantLensModel.turn`
    calls) classifies 401 and 402 as `KeyRefusedError` with the fixed
    cause -- the `pytest.raises(BoundaryError)` the older adapter test
    used could not see a revert to the plain class. Kills the
    plain-boundary mutant on the adapter's refusal path."""
    provider, _transport = _provider([(status, b'{"error": "refused"}')])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(KeyRefusedError) as caught:
        model.turn(_request(UserText("go")))
    assert caught.value.review_error == cause
    # The refusal's body rides as the bounded excerpt on the agentic
    # path's own refusal too (fix round on #1044).
    assert caught.value.body_excerpt == '{"error": "refused"}'


@pytest.mark.parametrize(
    ("status", "cause"), [(401, KEY_AUTH_REFUSED), (402, KEY_OUT_OF_CREDIT)]
)
def test_a_refusal_with_a_cut_body_is_a_key_refusal_on_both_paths(status, cause):
    """PR #1578's review: it was read as a lost connection, so the review
    held a reservation instead of stopping at the refusal."""
    provider, _transport = _provider([cut_answer(status)] * 2)
    provider.preflight()
    with pytest.raises(KeyRefusedError) as once:
        provider.complete(PROMPT)
    assert provider.budget.held_usd() == Decimal(0)
    with pytest.raises(KeyRefusedError) as turn:
        TenantLensModel(provider, per_call=_resolved()).turn(_request(UserText("go")))
    assert once.value.review_error == turn.value.review_error == cause


def test_a_price_table_refusal_with_a_cut_body_is_an_unknown_price(monkeypatch):
    from atlas_reviewer import tenant_provider

    class Table:
        def request(self, *_args, **_kw):
            raise cut_answer(404)

    monkeypatch.setattr(tenant_provider, "UrllibTransport", Table)
    with pytest.raises(PricingUnknownError, match="HTTP 404"):
        tenant_provider._catalog_document("/model/x", lambda _s: None)


def test_the_adapters_status_refusal_keeps_the_body_excerpt():
    """The agentic path's non-200 (`_refuse_status`, which
    `TenantLensModel.turn` calls) keeps the response body's bounded
    excerpt -- the 503 the round-1 review named included -- the same
    attachment the one-shot `_response` makes. The message stays
    controller text; the excerpt is raw here and scrubbed wherever it
    renders, never posted."""
    provider, _transport = _provider([(503, b'{"error": "overloaded\n  upstream"}')])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError) as caught:
        model.turn(_request(UserText("go")))
    assert caught.value.body_excerpt == '{"error": "overloaded upstream"}'
    assert "overloaded" not in str(caught.value)


def test_a_403_is_a_plain_per_call_error_on_both_tenant_paths():
    """D92's fix round 3: a 403 from an arbitrary OpenAI-compatible
    endpoint can be a per-request refusal of the request or its content,
    not a key problem, so both tenant paths -- the one-shot client's
    `_response` and the adapter's `_refuse_status` -- keep it the plain
    boundary error it was, and the next call still goes out. Kills the
    key-refusal mutant on either path."""
    provider, _transport = _provider(
        [(403, b'{"error": "flagged"}'), (200, _completion_body())]
    )
    provider.preflight()
    with pytest.raises(BoundaryError, match="HTTP 403") as caught:
        provider.complete(PROMPT)
    assert not isinstance(caught.value, KeyRefusedError)
    # The next call is served: the review was not halted.
    assert provider.complete(PROMPT) == "Findings: none that survived verification."
    # The adapter's own refusal path (`_refuse_status`) keeps a 403 plain.
    flagged, _transport2 = _provider(
        [(403, b'{"error": "flagged"}'), (200, _completion_body())]
    )
    flagged.preflight()
    adapter = TenantLensModel(flagged, per_call=_resolved())
    with pytest.raises(BoundaryError, match="HTTP 403") as adapter_caught:
        adapter.turn(_request(UserText("go")))
    assert not isinstance(adapter_caught.value, KeyRefusedError)
    assert getattr(adapter_caught.value, "review_error", None) is None
    # The next adapter call is served: the review was not halted.
    assert adapter.turn(_request(UserText("go"))).text == (
        "Findings: none that survived verification."
    )


def test_a_quota_error_names_itself():
    provider, _transport = _provider([(402, b'{"error": "no credits"}')])
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert "quota error (HTTP 402" in str(exc.value)
    assert CREDENTIALS.key not in str(exc.value)


def test_a_priced_200_with_no_choices_carries_the_price_table_cost():
    """D92's fix round 2: the tenant path's `_choice` refusal sits between
    the price-table pricing and the `_priced` raises, so an empty
    `choices` list on a 200 the table priced left `reported_cost` unset
    and the settle released a real bill at $0. The refusal now carries the
    price-table cost. Kills the unpriced-choice mutant on the tenant
    path."""
    from decimal import Decimal

    body = json.dumps(
        {
            "id": "x",
            "model": "openai/gpt-4o",
            "choices": [],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
        }
    ).encode()
    provider, _transport = _provider(
        [(200, body)],
        catalog=lambda _path: _catalog_doc(prompt="0.000003", completion="0.000015"),
    )
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError, match="no choice") as caught:
        model.turn(_request(UserText("go")))
    assert caught.value.reported_cost == Decimal("0.006")


def test_an_endpoint_error_names_the_status():
    provider, _transport = _provider([(503, b"down")])
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert "HTTP 503" in str(exc.value)


def test_a_transport_failure_names_the_endpoint():
    provider, _transport = _provider([BoundaryError("connect refused: 127.0.0.1:9")])
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    # The failure raised is the transport's own named reason; the
    # settle line recorded it with the transport-error prefix, and the
    # key is in neither.
    assert "connect refused" in str(exc.value)
    assert CREDENTIALS.key not in str(exc.value)
    assert "transport error: connect refused" in provider.budget.calls[0].outcome
    # A request that was written and never answered keeps its reservation,
    # including the retries the call cap allows (D58). Kills the mutant
    # that releases every failure at $0.
    assert provider.budget.committed_usd() > 0
    assert provider.budget.held_usd() == provider.budget.committed_usd()
    assert all(
        record.committed_usd == record.reserved_usd for record in provider.budget.calls
    )


def test_an_oversized_response_on_complete_is_a_bill_not_a_hold():
    """The tenant `complete` path's transport catch also sees
    `ResponseTooLargeError`. The body arrived, so the reservation is
    the bill and not a hold (D43). Kills holding that error the way a
    connect failure is held (round-2 review of #799)."""
    from atlas_reviewer.ports import ResponseTooLargeError

    provider, _transport = _provider(
        [ResponseTooLargeError("response exceeded 50 bytes")] * 5,
        sleep=lambda _s: None,
    )
    provider.preflight()
    with pytest.raises(ResponseTooLargeError):
        provider.complete(PROMPT)
    assert provider.budget.calls
    assert provider.budget.held_usd() == Decimal(0)
    assert provider.budget.billed_usd() == provider.budget.committed_usd()
    assert provider.budget.billed_usd() > 0


def test_a_redirect_is_refused_by_name():
    provider, _transport = _provider([(302, b"", {"Location": "https://other/"})])
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert "redirects are refused" in str(exc.value)


def test_an_egress_refusal_fails_the_call_named():
    """The transport's refusal -- a blocked address, a rebinding double
    -- is the review's named failure; it is never retried into a
    fallback."""
    provider, _transport = _provider(
        [EgressRefused("egress refused: the endpoint's address is in 10.0.0.0/8")]
    )
    provider.preflight()
    with pytest.raises(BoundaryError) as exc:
        provider.complete(PROMPT)
    assert "egress refused" in str(exc.value)


def test_an_unsent_request_costs_nothing_and_is_not_sent_again():
    """Issue #1393: a blocked address was read as a lost connection: three
    requests, two waits, and three reservations held as possible spend."""
    waits: list[float] = []
    provider, transport = _provider(
        [EgressRefused("egress refused: the endpoint's address is in 10.0.0.0/8")],
        sleep=waits.append,
    )
    provider.preflight()
    with pytest.raises(EgressRefused):
        provider.complete(PROMPT)
    assert (len(transport.calls), waits) == (1, [])
    assert provider.budget.held_usd() == Decimal(0)
    assert provider.budget.committed_usd() == Decimal(0)


def test_a_request_not_sent_for_now_is_tried_again_and_owes_nothing():
    waits: list[float] = []
    provider, transport = _provider(
        [RequestNotSent("busy"), (200, _completion_body())], sleep=waits.append
    )
    provider.preflight()
    provider.complete(PROMPT)
    assert (len(transport.calls), len(waits)) == (2, 1)
    unsent, served = provider.budget.calls
    assert (unsent.committed_usd, unsent.held) == (Decimal(0), False)
    assert served.committed_usd > 0


def test_a_retryable_status_retries_within_the_call_cap():
    provider, transport = _provider(
        [(500, b"boom"), (200, _completion_body())], sleep=lambda _s: None
    )
    provider.preflight()
    provider.complete(PROMPT)
    assert len(transport.calls) == 2


@pytest.mark.parametrize(
    ("status", "calls"),
    [(302, 1), (400, 1), (401, 1), (402, 1), (403, 1), (429, 3), (500, 3), (503, 3)],
)
def test_a_non_200_answer_settles_at_zero(status, calls):
    """Issue #797: every non-200 answer on the tenant complete path
    settles at $0. A retryable status uses the call cap; a terminal
    status is one call. Kills `settle` without an actual on each branch
    the response walks (redirect, auth, quota, retryable, other), which
    booked the reservation."""
    provider, transport = _provider([(status, b"no")] * 5, sleep=lambda _s: None)
    provider.preflight()
    with pytest.raises(BoundaryError):
        provider.complete(PROMPT)
    assert len(transport.calls) == calls
    assert provider.budget.committed_usd() == Decimal(0)
    assert provider.budget.held_usd() == Decimal(0)
    assert all(record.actual_usd == Decimal(0) for record in provider.budget.calls)


def test_a_missing_usage_keeps_the_full_reservation():
    provider, _transport = _provider(
        [(200, _completion_body(prompt_tokens=None, completion_tokens=None))]
    )
    provider.preflight()
    provider.complete(PROMPT)
    (record,) = provider.budget.calls
    assert record.actual_usd is None
    assert record.committed_usd == record.reserved_usd
    # The response was served, so the reservation is the bill and the
    # daily ledger records it. Kills marking every actual-less settle
    # as a hold, which would record $0 for a route that never reports
    # usage (round-1 review of #799).
    assert record.held is False
    assert provider.budget.held_usd() == Decimal(0)
    assert provider.budget.billed_usd() == record.reserved_usd


# ------------------------------------------------------------ the adapter


def _request(*messages, tools=(), system="lens body", prefix=None, cap=None):
    return TurnRequest(
        system=system,
        messages=messages,  # type: ignore[arg-type]
        tools=tools,
        prefix=prefix,
        max_output_tokens=cap,
    )


def _resolved():
    terms = terms_from_catalog(_catalog_doc(), "openai/gpt-4o")
    return resolve_per_call(AgenticLimits().resolve(), terms)


def test_the_adapter_turn_returns_a_final_reply_priced_from_tokens():
    provider, transport = _provider(
        [(200, _completion_body(prompt_tokens=1000, completion_tokens=200))]
    )
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    reply = model.turn(_request(UserText("go")))
    assert isinstance(reply, FinalReply)
    assert reply.cost_usd == Decimal("0.0030")
    (call,) = transport.calls
    assert call["url"] == "https://models.example.invalid/api/v1/chat/completions"


def test_the_adapter_turn_parses_tool_calls():
    body = json.dumps(
        {
            "model": "openai/gpt-4o",
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "diff_file",
                                    "arguments": '{"path": "a.py"}',
                                },
                            }
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }
    ).encode()
    provider, _transport = _provider([(200, body)])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    turn = model.turn(_request(UserText("go")))
    assert isinstance(turn, ToolCalls)
    assert turn.calls == (ToolRequest("diff_file", {"path": "a.py"}),)
    assert turn.cost_usd == Decimal("0.0000525")


def test_the_adapter_settles_tool_work_without_reading_usage_cost():
    body = json.dumps(
        {
            "model": "openai/gpt-4o",
            "choices": [
                {
                    "message": {"content": "done"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "cost": "999.99",
                "cost_details": {"upstream_inference_cost": "999.99"},
            },
        }
    ).encode()
    provider, _transport = _provider([(200, body)])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    reply = model.turn(_request(UserText("go")))
    assert reply.cost_usd == Decimal("0.0000525")


@pytest.mark.parametrize(
    "body",
    [b"not-json", *(raw.encode() for raw in UNREADABLE_JSON.values())],
    ids=["not json", *UNREADABLE_JSON],
)
def test_a_non_json_200_on_the_adapter_is_served_and_unpriced(body):
    """D92's fix round 3: the tenant adapter's non-JSON 200 raise sat
    between the response's arrival and the priced raises, so the settle's
    unset branch released a call the provider served and may have billed.
    The raise now carries `UNPRICED` -- served but unpriced -- and the
    settle keeps the reservation (D43). Kills the unset-cost mutant on
    the non-JSON rewrap."""
    from atlas_reviewer.tool_model import UNPRICED

    provider, _transport = _provider([(200, body)])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError, match="non-JSON") as caught:
        model.turn(_request(UserText("go")))
    assert caught.value.reported_cost is UNPRICED


@pytest.mark.parametrize("raw", UNREADABLE_JSON.values(), ids=UNREADABLE_JSON)
def test_a_price_table_python_cannot_load_is_an_unknown_price(monkeypatch, raw):
    from atlas_reviewer import tenant_provider

    class Table:
        def request(self, *_args, **_kw):
            return HttpResponse(200, {}, raw.encode())

    monkeypatch.setattr(tenant_provider, "UrllibTransport", Table)
    with pytest.raises(PricingUnknownError, match="non-JSON"):
        tenant_provider._catalog_document("/model/x", lambda _s: None)


def test_a_response_too_large_on_the_tenant_adapter_is_served_and_unpriced():
    """D92's fix round 3, the tenant half of the too-large rule: the
    response arrived and may have been billed, so the converted error
    carries `UNPRICED` and the settle keeps the reservation. Kills the
    unset-cost mutant on the tenant adapter's too-large rewrap."""
    from atlas_reviewer.ports import ResponseTooLargeError
    from atlas_reviewer.tool_model import UNPRICED

    provider, _transport = _provider([ResponseTooLargeError("over 50 bytes")])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError, match="response") as caught:
        model.turn(_request(UserText("go")))
    assert caught.value.reported_cost is UNPRICED


def test_the_adapter_refuses_a_served_model_mismatch_by_name():
    provider, _transport = _provider([(200, _completion_body(model="other/model"))])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError) as exc:
        model.turn(_request(UserText("go")))
    assert "served 'other/model'" in str(exc.value)


def _length_stopped_operator():
    from .test_tool_model import model, tool_response

    return model(tool_response(finish="length"))[0], Decimal("0.0123")


def _length_stopped_tenant(body=None):
    body = body or _completion_body(
        prompt_tokens=1000, completion_tokens=2000, finish="length"
    )
    provider, _transport = _provider([(200, body)])
    provider.preflight()
    return TenantLensModel(provider, per_call=_resolved()), Decimal("0.0165")


@pytest.mark.parametrize(
    "adapter",
    [_length_stopped_operator, _length_stopped_tenant],
    ids=["operator", "go"],
)
def test_a_length_stop_carries_its_cost_on_both_adapters(adapter):
    """Issue #913's rule on both clients (#1474): an answer cut at the
    output cap was served and billed, so the refusal carries the cost."""
    model, cost = adapter()
    with pytest.raises(LimitRefused) as caught:
        model.turn(_request(UserText("go")))
    assert caught.value.hit.limit == "max_output_tokens"
    assert caught.value.hit.observed == "finish_reason=length"
    assert caught.value.reported_cost == cost


@pytest.mark.parametrize("usage", [True, False], ids=["usage", "no-usage"])
def test_a_controller_call_cut_at_length_is_booked_as_served(usage):
    """Issue #1474: the merge, carry-forward and decision calls read a
    refusal with no cost as never served and released it at $0. With usage
    the call settles at its cost; without, the reservation stands (D43)."""
    from atlas_reviewer.coordinator import _reserved_model_turn

    from .helpers import FakeClock

    body = json.loads(
        _completion_body(prompt_tokens=1000, completion_tokens=2000, finish="length")
    )
    if not usage:
        del body["usage"]
    model, cost = _length_stopped_tenant(json.dumps(body).encode())
    request = _request(UserText("go"))
    spend = Spend(AgenticLimits().resolve())
    with pytest.raises(LimitRefused):
        _reserved_model_turn(
            model, request, spend, FakeClock(), 600.0,
            fit=False, what="the merge call", usage_lens="merge",
        )  # fmt: skip
    expected = cost if usage else model.worst_case_usd(request)
    assert spend.settled_usd == spend.billed_usd() == expected
    assert spend.held_usd == Decimal(0)


def test_the_adapter_refuses_an_output_length_stop():
    provider, _transport = _provider([(200, _completion_body(finish="length"))])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    from atlas_reviewer.limit_stop import LimitRefused

    with pytest.raises(LimitRefused):
        model.turn(_request(UserText("go")))


def test_the_adapter_names_an_auth_error_and_keeps_the_key_out():
    provider, _transport = _provider([(401, b"{}")])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError) as exc:
        model.turn(_request(UserText("go")))
    assert "auth error (HTTP 401" in str(exc.value)
    assert CREDENTIALS.key not in str(exc.value)


def test_an_unsent_lens_turn_is_not_held_or_sent_again(tmp_path):
    """Issue #1393: a request the egress check refused never left, so it is
    no transport failure (which holds the reservation as possible spend)
    and the loop does not resend it."""
    from atlas_reviewer.attestation import Cause

    from .test_lens_loop import attempt

    provider, transport = _provider(
        [EgressRefused("egress refused: the endpoint's address is in 10.0.0.0/8")]
    )
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with pytest.raises(BoundaryError, match="egress refused") as exc:
        model.turn(_request(UserText("go")))
    assert not isinstance(exc.value, TransportError)
    transport.calls.clear()
    spend = Spend(AgenticLimits().resolve())
    outcome, _model, _spend = attempt(tmp_path, [], model=model, spend=spend)
    assert len(transport.calls) == 1
    assert Cause.MODEL_REFUSED in outcome.causes
    assert spend.snapshot()[1:] == (Decimal(0), Decimal(0))


def test_a_lens_turn_not_sent_for_now_is_sent_again_and_owes_nothing(tmp_path):
    from atlas_reviewer.attestation import Cause

    from .test_lens_loop import attempt

    provider, transport = _provider([RequestNotSent("busy"), RequestNotSent("busy")])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    transport.calls.clear()
    spend = Spend(AgenticLimits().resolve())
    outcome, _model, _spend = attempt(tmp_path, [], model=model, spend=spend)
    assert len(transport.calls) == 2
    # The transport's failure, so a lens that read its files gets a new attempt.
    assert Cause.TRANSPORT_ERROR in outcome.causes
    assert Cause.MODEL_ERROR not in outcome.causes
    assert spend.snapshot()[1:] == (Decimal(0), Decimal(0))


def test_the_adapter_worst_case_comes_from_operator_inputs():
    """The reservation is the byte bound of the actual request priced at
    the operator's table and caps -- computed before the endpoint
    answers, never from a tenant-reported figure."""
    provider, _transport = _provider([])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    request = _request(UserText("x" * 10_000))
    worst = model.worst_case_usd(request)
    terms = terms_from_catalog(_catalog_doc(), "openai/gpt-4o")
    bounds = _bounds(model.per_call, terms, request)
    from atlas_reviewer.tenant_provider import _tenant_payload

    whole = len(json.dumps(_tenant_payload(request, terms, bounds)))
    # The meter's byte bound for the first call: the whole serialized
    # request plus the overhead, at the operator's input rate; the
    # operator's output cap at the higher output rate.
    expected = (whole + 64) * terms.input_rate + bounds.max_output_tokens * max(
        terms.completion_rate, terms.reasoning_rate
    )
    assert worst == expected


def test_the_adapter_output_cap_on_a_zero_priced_model_is_the_resolved_cap():
    """No dollar rate to divide by: the resolved cap stands, and the
    call caps and walls are the bound (D81's Q3 answer)."""
    provider, _transport = _provider(
        [],
        catalog=lambda _path: _catalog_doc(prompt="0", completion="0"),
    )
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    request = _request(UserText("x" * 10_000))
    assert (
        model.output_tokens_within(request, Decimal("0.01"))
        == _resolved().max_output_tokens
    )


def test_the_adapter_output_cap_fits_the_budget():
    provider, _transport = _provider([])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    request = _request(UserText("x" * 10_000))
    cap = model.output_tokens_within(request, Decimal("1.00"))
    assert 0 < cap <= _resolved().max_output_tokens
    # An input alone over the budget leaves no room: below 1, the same
    # documented outcome the operator adapter's arithmetic has.
    assert model.output_tokens_within(request, Decimal("0.0001")) < 1


def test_the_adapter_name_carries_the_endpoint_class():
    provider, _transport = _provider([])
    assert provider.name == "tenant-endpoint:openai/gpt-4o"
    model = TenantLensModel(provider)
    assert model.name == "tenant-endpoint:openai/gpt-4o"


def test_the_adapter_usage_lines_name_the_tenant_endpoint():
    provider, _transport = _provider([])
    provider.preflight()
    lines = provider.usage_lines()
    assert lines[0].startswith(
        "model `openai/gpt-4o` via the installation's own endpoint (tenant-supplied)"
    )
    assert CREDENTIALS.key not in " ".join(lines)


def test_the_adapter_span_records_the_finish_reason():
    """The operator adapter records the parsed `finish_reason` on the
    call's span facts; the tenant adapter does the same, so the span
    keeps the output-limit-stop label the trace reads (r1 review of
    #776, Nit 4)."""
    from atlas_reviewer.call_facts import take_call

    provider, _transport = _provider(
        [(200, _completion_body(prompt_tokens=10, completion_tokens=5))]
    )
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    model.turn(_request(UserText("go")))
    facts = take_call()
    assert facts is not None
    assert facts.finish_reason == "stop"
    assert facts.prompt_tokens == 10
    assert facts.completion_tokens == 5
    # The tenant path sends no reasoning request and records neither
    # reasoning fact (#975, issue #991).
    assert facts.reasoning_hint is None
    assert facts.reasoning_effort is None


def test_a_step_budget_bounds_each_tenant_attempt_at_its_own_allowance():
    """The tenant provider's attempt loop honors the same per-completion
    bound the OpenRouter provider's does: on a step budget, one call's
    burst of retryable failures ends at one planned call plus its retry
    allowance, and a later planned call still gets its attempt; a
    review's limits -- the field unset -- keep the pooled bound. Fails
    on revert, where the field cannot be constructed."""
    provider, transport = _provider(
        [
            (503, b'{"error": "overloaded"}'),
            (429, b'{"error": "busy"}'),
            (200, _completion_body(prompt_tokens=1000, completion_tokens=200)),
            (200, _completion_body(prompt_tokens=1000, completion_tokens=200)),
        ],
        limits=CallLimits(
            max_calls=4,
            budget_usd=Decimal("10.00"),
            per_review=False,
            attempts_per_call=2,
        ),
    )
    provider.preflight()
    # The first call's repeated retryable failures end at its own bound:
    # one planned call plus its one retry allowance.
    with pytest.raises(BoundaryError, match="HTTP 429"):
        provider.complete(PROMPT)
    chat_calls = [c for c in transport.calls if "/chat/completions" in str(c["url"])]
    assert len(chat_calls) == 2
    # Every later planned call still gets its attempt: the pool was not
    # drained by the first call's retries.
    provider.complete(PROMPT)
    provider.complete(PROMPT)
    chat_calls = [c for c in transport.calls if "/chat/completions" in str(c["url"])]
    assert len(chat_calls) == 4


def test_the_tenant_attempt_bound_stays_pooled_for_a_review():
    """A review's limits carry no per-call attempt bound: one completion
    still retries within the whole call cap, the pooled shape the tenant
    path has always had."""
    provider, transport = _provider(
        [
            (503, b'{"error": "overloaded"}'),
            (429, b'{"error": "busy"}'),
            (200, _completion_body(prompt_tokens=1000, completion_tokens=200)),
        ],
        limits=CallLimits(max_calls=3),
    )
    provider.preflight()
    assert provider.complete(PROMPT) == ("Findings: none that survived verification.")
    chat_calls = [c for c in transport.calls if "/chat/completions" in str(c["url"])]
    assert len(chat_calls) == 3


# ------------------------------------------------ the operator's OpenCode Go


GO_CREDENTIALS = TenantCredentials(
    "https://opencode.ai/inference/go/openai/v1",
    "oc_sk_fixture_not_a_real_key",
    "anthropic/claude-haiku-5.5",
    "claude-haiku-5-5",
    True,
)


def test_a_go_call_asks_for_the_wire_model_and_carries_one_session_header():
    """The price table keys on the OpenRouter id and Go answers to its own,
    so the body names the wire model and the header names one session per
    review. Kills sending the catalog id to Go, and a missing or per-call
    session header (Go refuses a request without one)."""
    provider, transport = _provider(
        [(200, _completion_body(model="claude-haiku-5-5"))] * 2,
        credentials=GO_CREDENTIALS,
        catalog=lambda _path: _catalog_doc(model_id="anthropic/claude-haiku-5.5"),
    )
    provider.preflight()
    provider.complete(PROMPT)
    provider.complete(PROMPT)
    first, second = transport.calls
    assert json.loads(first["body"])["model"] == "claude-haiku-5-5"
    session = first["headers"]["x-opencode-session"]
    assert session and second["headers"]["x-opencode-session"] == session
    assert "operator's OpenCode Go subscription" in provider.usage_lines()[0]


def test_an_installations_endpoint_gets_no_session_header():
    provider, transport = _provider([(200, _completion_body())])
    provider.preflight()
    provider.complete(PROMPT)
    assert "x-opencode-session" not in transport.calls[0]["headers"]


def test_the_wire_model_and_session_header_ride_the_tenant_environment():
    from atlas_reviewer.tenant_provider import (
        ENV_TENANT_SESSION_HEADER,
        ENV_TENANT_WIRE_MODEL,
    )

    env = {
        ENV_TENANT_MODEL_KEY: "k",
        ENV_TENANT_BASE_URL: "https://x.invalid/v1",
        ENV_TENANT_MODEL: "a/b",
        ENV_TENANT_WIRE_MODEL: "b",
        ENV_TENANT_SESSION_HEADER: "true",
    }
    route = tenant_environment(env)
    assert route is not None
    assert (route.wire_model, route.session_header) == ("b", True)
    bare = tenant_environment(
        {
            k: v
            for k, v in env.items()
            if k in {ENV_TENANT_MODEL_KEY, ENV_TENANT_BASE_URL, ENV_TENANT_MODEL}
        }
    )
    assert bare is not None and (bare.wire_model, bare.session_header) == ("", False)


GO_LIMIT_BODY = json.dumps(
    {"type": "error", "error": {"type": "GoUsageLimitError", "message": "5-hour"}}
).encode()


def test_a_go_usage_limit_429_is_a_key_refusal_on_both_paths():
    """A spent Go window answers 429 with GoUsageLimitError. It is a key
    refusal, so the review moves to the next funding source instead of
    failing every lens. Kills treating it as a per-call error, and
    treating every 429 as a refusal."""
    provider, _ = _provider(
        [(429, GO_LIMIT_BODY)],
        credentials=GO_CREDENTIALS,
        catalog=lambda _path: _catalog_doc(model_id="anthropic/claude-haiku-5.5"),
    )
    provider.preflight()
    with pytest.raises(KeyRefusedError) as exc:
        provider.complete(PROMPT)
    assert exc.value.review_error == KEY_OUT_OF_CREDIT
    with pytest.raises(KeyRefusedError):
        _refuse_status(HttpResponse(429, {}, GO_LIMIT_BODY), "m")
    # Any other 429 stays an ordinary per-call error.
    with pytest.raises(BoundaryError) as other:
        _refuse_status(HttpResponse(429, {}, b'{"error": {"type": "x"}}'), "m")
    assert not isinstance(other.value, KeyRefusedError)
    with pytest.raises(BoundaryError):
        _refuse_status(HttpResponse(429, {}, b"not json"), "m")
    deep = b"[" * 50_000 + b"]" * 50_000
    with pytest.raises(BoundaryError) as nested:
        _refuse_status(HttpResponse(429, {}, deep), "m")
    assert not isinstance(nested.value, KeyRefusedError)


# --------------------------------------------- the request's own timeout


def test_both_live_adapters_hold_back_the_same_time_for_the_merge_call():
    """Issue #1397: the tenant adapter named no timeout, which the clock
    checks read as a test double, so an OpenCode Go review kept no time
    for its merge call (D1215)."""
    from atlas_reviewer.coordinator import post_lens_reserve_s

    from .test_tool_model import model as openrouter_adapter

    provider, _transport = _provider([])
    tenant = TenantLensModel(provider)
    operator, _fake = openrouter_adapter()
    reserves = {
        post_lens_reserve_s(model, 1800.0, delta=True) for model in (tenant, operator)
    }
    assert reserves == {450.0}


@pytest.mark.parametrize(("elapsed", "requests"), [(0, 2), (350, 1)])
def test_a_timed_out_turn_is_retried_only_when_another_timeout_fits(
    tmp_path, monkeypatch, elapsed, requests
):
    """D58's one retry on the tenant client, over its real transport. With
    350 of the review's 600 seconds gone, a second 300-second request
    could not end in time."""
    from dataclasses import replace

    from atlas_reviewer.attestation import Cause

    from .helpers import FakeClock
    from .test_egress import _FakeConn, _transport
    from .test_lens_loop import LIMITS, attempt

    conn = _FakeConn(fail=TimeoutError("timed out"))
    transport, _seen, _conn = _transport(monkeypatch, conn=conn)
    provider = TenantEndpointProvider(
        transport, CREDENTIALS, catalog=lambda _path: _catalog_doc()
    )
    clock = FakeClock()
    outcome, _model, _spend = attempt(
        tmp_path,
        [],
        model=TenantLensModel(provider),
        clock=clock,
        deadline=600 - elapsed,
        spend=Spend(
            replace(LIMITS, reservation_usd=Decimal(5), lens_wall_s=600).resolve()
        ),
    )
    assert Cause.TRANSPORT_ERROR in outcome.causes
    assert len(conn.calls) == requests


# ------------------------------------------ the price table read, #1393


@pytest.mark.parametrize(
    ("steps", "reads", "error"),
    [
        ([(404, {})], 1, PricingUnknownError),
        ([(408, {})], 3, BoundaryError),
        ([(429, {})], 3, BoundaryError),
        ([(503, {})], 3, BoundaryError),
        ([BoundaryError("reset"), (200, {})], 2, None),
    ],
)
def test_the_price_table_read_is_repeated_only_for_a_passing_error(
    monkeypatch, steps, reads, error
):
    from atlas_reviewer import tenant_provider

    asked = []

    class Table:
        def request(self, *_args, **_kw):
            asked.append(1)
            step = steps[min(len(asked), len(steps)) - 1]
            if isinstance(step, Exception):
                raise step
            return HttpResponse(step[0], step[1], json.dumps(_catalog_doc()).encode())

    monkeypatch.setattr(tenant_provider, "UrllibTransport", Table)
    provider = TenantEndpointProvider(None, CREDENTIALS, sleep=lambda _s: None)
    if error is None:
        assert provider.preflight().model_id == CREDENTIALS.model
    else:
        with pytest.raises(error) as caught:
            provider.preflight()
        assert type(caught.value) is error
    assert len(asked) == reads


def test_cache_writes_with_no_listed_price_are_not_free():
    """Issue #1393: a catalog entry without the rate gave 0, a real price,
    so 100,000 tokens written to the cache settled at $0."""
    terms = terms_from_catalog(_catalog_doc(prompt="0.000001"), CREDENTIALS.model)
    assert terms.cache_write_rate is None
    provider, _transport = _provider(
        [
            (
                200,
                _completion_body(
                    prompt_tokens=100_000,
                    completion_tokens=0,
                    cache={"cached_tokens": 0, "cache_write_tokens": 100_000},
                ),
            )
        ],
        catalog=lambda _path: _catalog_doc(prompt="0.000001"),
    )
    provider.preflight()
    provider.complete(PROMPT)
    assert provider.budget.calls[0].actual_usd == Decimal("0.1")


def _tenant_adapter(status, headers):
    provider, _transport = _provider([(status, b"{}", headers)])
    return TenantLensModel(provider)


def _operator_adapter(status, headers):
    from .test_tool_model import model

    return model(*[HttpResponse(status, headers, b"{}")] * 2)[0]


@pytest.mark.parametrize("adapter", [_tenant_adapter, _operator_adapter])
@pytest.mark.parametrize(
    ("named", "left", "wait"),
    [("5", 600, 5.0), ("1", 600, 2.0), ("90", 600, 8.0), ("5", 3, 3.0)],
)
def test_the_loop_waits_as_long_as_a_refused_call_asked(
    tmp_path, adapter, named, left, wait
):
    """Issue #1393: the longer of the loop's own two seconds and the
    Retry-After, capped at 8 and at what the review has left."""
    from dataclasses import replace

    from .test_lens_loop import LIMITS, attempt

    waits: list[float] = []
    attempt(
        tmp_path,
        [],
        model=adapter(429, {"Retry-After": named}),
        deadline=left,
        sleep=waits.append,
        spend=Spend(replace(LIMITS, reservation_usd=Decimal(5)).resolve()),
    )
    assert waits == [wait]


# ------------------------------------------ what is remembered between turns


def _marked(lens):
    """A request whose system prompt carries `lens`'s body marker."""
    marker = body_markers(lens, "0" * 64)[0]
    return TurnRequest(f"review.\n{marker}", (UserText("Review the change."),), ())


def test_the_adapters_cache_sessions_follow_the_system_prompt():
    counts = {"cached_tokens": 40, "cache_write_tokens": 60}
    provider, _transport = _provider([(200, _completion_body(cache=counts))])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    first = _marked("hunting-silent-failures")
    model.turn(first)
    model.turn(first)
    model.turn(_marked("reviewing-test-quality"))
    one, two = model.cache_sessions()
    assert (one.label, len(one.turns)) == ("hunting-silent-failures", 2)
    assert (two.label, len(two.turns)) == ("reviewing-test-quality", 1)
    assert one.turns[0] == CacheTurn(100, 40, 60)


@pytest.mark.parametrize("details", [None, "unreadable", {"cached_tokens": -1}])
def test_the_adapter_records_unreadable_cache_counts_as_unreported(details):
    provider, _transport = _provider([(200, _completion_body(cache=details))])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    with contextlib.suppress(BoundaryError):
        model.turn(_marked("reviewing-test-quality"))
    (session,) = model.cache_sessions()
    assert session.turns == (CacheTurn(100, None, None),)


def test_the_adapters_meter_resets_on_a_changed_system_prompt():
    provider, _transport = _provider([(200, _completion_body(prompt_tokens=1000))])
    provider.preflight()
    model = TenantLensModel(provider, per_call=_resolved())
    first = _marked("hunting-silent-failures")
    model.worst_case_usd(first)
    model.turn(first)
    model.worst_case_usd(first)
    assert "no reported usage yet" not in model.bound_note
    model.worst_case_usd(_marked("reviewing-test-quality"))
    assert "no reported usage yet" in model.bound_note
