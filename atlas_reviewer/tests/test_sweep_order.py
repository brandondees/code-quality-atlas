# SPDX-License-Identifier: MIT
"""The sweep-order shadow (D1245): the decision call's route and answer
checks, the scoring, and what the review span records."""

from __future__ import annotations

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from atlas_reviewer import coordinator
from atlas_reviewer.bridge import SweepSpec, SweepVerdict
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.openrouter import (
    OpenRouterProvider,
    decisions_url,
    parse_noul_decision,
)
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.sweep_order import (
    KEEP_ENV,
    MODEL_ENV,
    PROVIDER_ENV,
    STATE_CHARS,
    OrderConfig,
    Scored,
    model_order,
    order_config,
    score_specs,
    shadow_fields,
    spec_state,
    start_scoring,
)


def answer(p=0.7, provider="TypeSafe", is_byok=False, cost=0.0001, kind="noul"):
    return {
        "provider": provider,
        "answers": {"q": {"type": kind, "noul": p}},
        "usage": {"input_tokens": 100, "cost": cost, "is_byok": is_byok},
    }


class Transport:
    def __init__(self, status=200, body=None):
        self.status = status
        self.body = answer() if body is None else body
        self.sent: list[tuple[str, str, dict]] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.sent.append((method, url, json.loads(body)))
        return HttpResponse(self.status, {}, json.dumps(self.body).encode())


def decide(transport):
    provider = OpenRouterProvider(transport, "sk-or-v1-test")
    return provider.decide_noul(
        model_id="typesafe/jev-1.14",
        provider="typesafe",
        state="the state",
        instructions="Worth it?",
        max_prompt_per_million=Decimal("0.10"),
    )


def test_the_decision_call_keeps_the_zero_retention_pins():
    transport = Transport()
    result = decide(transport)
    method, url, body = transport.sent[0]
    assert (method, url) == ("POST", "https://openrouter.ai/api/alpha/decisions")
    assert body["model"] == "typesafe/jev-1.14"
    assert body["questions"] == {"q": {"type": "noul", "instructions": "Worth it?"}}
    assert body["provider"] == {
        "only": ["typesafe"],
        "allow_fallbacks": False,
        "data_collection": "deny",
        "zdr": True,
        "max_price": {"prompt": pytest.approx(0.10)},
    }
    assert result.probability == 0.7
    assert result.cost == Decimal("0.0001")


def test_a_non_200_decision_is_not_an_answer():
    with pytest.raises(BoundaryError, match="HTTP 404"):
        decide(Transport(status=404, body={"error": {"code": 404}}))


@pytest.mark.parametrize(
    ("body", "match"),
    [
        (answer(provider="OpenAI"), "came from"),
        (answer(is_byok=True), "is_byok is true"),
        ({**answer(), "usage": {"cost": 0.1}}, "no is_byok"),
        (answer(cost=None), "no cost"),
        (answer(cost=float("inf")), "no cost"),
        (answer(cost=float("nan")), "no cost"),
        (answer(kind="refusal"), "did not answer"),
        (answer(p=1.5), "outside"),
        (answer(p=True), "not a probability"),
    ],
)
def test_an_off_route_or_malformed_decision_is_refused(body, match):
    with pytest.raises(BoundaryError, match=match):
        parse_noul_decision(body, "typesafe")


def test_a_billed_but_unusable_answer_reports_its_cost():
    with pytest.raises(BoundaryError) as refused:
        parse_noul_decision(answer(kind="refusal", cost=0.002), "typesafe")
    assert refused.value.reported_cost == Decimal("0.002")
    # Issue #1393: refused before its cost was read, it counted as free.
    for body in (
        answer(provider="OpenAI", cost=0.002),
        {**answer(), "usage": {"cost": 0.002}},
    ):
        with pytest.raises(BoundaryError) as refused:
            parse_noul_decision(body, "typesafe")
        assert refused.value.reported_cost == Decimal("0.002")


def test_the_decisions_url_sits_beside_v1():
    assert decisions_url("https://openrouter.ai/api/v1/") == (
        "https://openrouter.ai/api/alpha/decisions"
    )
    with pytest.raises(BoundaryError):
        decisions_url("https://example.test/api")


def test_the_shadow_is_off_unless_a_model_is_named():
    assert order_config({}) is None
    assert order_config({MODEL_ENV: "typesafe/jev-1.14"}) == OrderConfig(
        "typesafe/jev-1.14", "typesafe", 12
    )
    assert order_config(
        {MODEL_ENV: "x/y", PROVIDER_ENV: "x/zdr", KEEP_ENV: "8"}
    ) == OrderConfig("x/y", "x/zdr", 8)


@pytest.mark.parametrize(
    "env",
    [
        {MODEL_ENV: "jev"},
        {MODEL_ENV: "a/b", KEEP_ENV: "0"},
        {MODEL_ENV: "a/b", KEEP_ENV: "x"},
    ],
)
def test_a_malformed_setting_is_refused(env):
    with pytest.raises(ValueError):
        order_config(env)


SOURCE = b"def f(a, b):\n    if a and b:\n        return 1\n    return 0\n"
DIFF = "diff --git a/m.py b/m.py\n+    if a and b:\n"
SPECS = (
    SweepSpec("m.py", 2, "negate-condition"),
    SweepSpec("m.py", 2, "drop-operand", 1),
    SweepSpec("m.py", 2, "drop-operand", 2),
)


def test_the_state_names_the_mutation_and_the_file_diff():
    text = spec_state(SPECS[1], {"m.py": SOURCE}, DIFF)
    assert "File: m.py line 2" in text
    assert "Original: a and b" in text and "Mutated: a" in text
    assert "2:     if a and b:" in text
    assert DIFF.strip() in text
    long = spec_state(SPECS[0], {"m.py": SOURCE}, DIFF + "+x\n" * STATE_CHARS)
    assert len(long) == STATE_CHARS


def test_scoring_leaves_failed_calls_unscored_and_stops_at_the_ceiling():
    calls = []

    def flaky(state):
        calls.append(state)
        if len(calls) == 2:
            raise BoundaryError("no answer")
        return 0.5, Decimal("0.01")

    scores = score_specs(SPECS, {"m.py": SOURCE}, DIFF, flaky, workers=1)
    assert [s.probability for s in scores] == [0.5, None, 0.5]
    capped = score_specs(
        SPECS,
        {"m.py": SOURCE},
        DIFF,
        lambda _: (0.5, Decimal(1)),
        ceiling=Decimal(1),
        workers=1,
    )
    assert [s.probability for s in capped] == [0.5, None, None]
    parallel = score_specs(
        SPECS, {"m.py": SOURCE}, DIFF, lambda _: (0.5, Decimal(1)), ceiling=Decimal(1)
    )
    assert sum(s.probability is not None for s in parallel) <= len(SPECS)


def test_a_billed_failure_counts_toward_the_ceiling():
    def billed_refusal(_state):
        error = BoundaryError("no answer")
        error.reported_cost = Decimal(1)
        raise error

    scores = score_specs(
        SPECS, {"m.py": SOURCE}, DIFF, billed_refusal, ceiling=Decimal(1), workers=1
    )
    assert [(s.probability, s.cost) for s in scores] == [
        (None, Decimal(1)),
        (None, Decimal(0)),
        (None, Decimal(0)),
    ]


def test_the_model_order_breaks_ties_by_the_heuristic_and_puts_unscored_last():
    scores = [
        Scored(0.2, Decimal(0)),
        Scored(None, Decimal(0)),
        Scored(0.9, Decimal(0)),
        Scored(0.2, Decimal(0)),
    ]
    assert model_order(scores) == (2, 0, 3, 1)


def test_the_fields_compare_survivors_kept_by_each_order():
    specs = tuple(SweepSpec("m.py", n, "negate-condition") for n in range(1, 5))
    verdicts = (
        SweepVerdict(specs[0], "killed"),
        SweepVerdict(specs[2], "survived"),
        SweepVerdict(specs[3], "survived"),
    )
    scores = (
        Scored(0.1, Decimal("0.001")),
        Scored(0.2, Decimal("0.001")),
        Scored(0.9, Decimal("0.001")),
        Scored(None, Decimal(0)),
    )
    fields = shadow_fields(specs, verdicts, scores, OrderConfig("t/j", "t", 2), 1.5)
    assert fields["atlas.sweep_order.survived"] == 2
    assert fields["atlas.sweep_order.survived_in_model_top"] == 1
    assert fields["atlas.sweep_order.survived_in_heuristic_top"] == 0
    assert fields["atlas.sweep_order.scored"] == 3
    assert fields["atlas.sweep_order.order"] == "2,1,0,3"
    assert fields["atlas.sweep_order.cost_usd"] == "0.003"


def test_scoring_starts_only_when_the_shadow_is_on():
    assert start_scoring(None, SPECS, {}, DIFF) is None
    order = (OrderConfig("t/j", "t", 2), lambda _: (0.4, Decimal(0)))
    assert start_scoring(order, (), {}, DIFF) is None
    future = start_scoring(order, SPECS, {"m.py": SOURCE}, DIFF)
    assert future is not None
    scores, elapsed = future.result(timeout=10)
    assert [s.probability for s in scores] == [0.4, 0.4, 0.4]
    assert elapsed >= 0


class Note:
    def __init__(self):
        self.fields = {}

    def set(self, key, value):
        self.fields[key] = value


class Telemetry:
    def __init__(self):
        self.records = []

    def record(self, phase, step, fields=None, **kwargs):
        self.records.append((phase, step, fields, kwargs.get("status")))


def test_the_recorder_sets_the_span_fields_and_swallows_failures(monkeypatch):
    monkeypatch.setattr(coordinator, "SCORE_WAIT_S", 0.01)
    from concurrent.futures import Future

    order = (OrderConfig("t/j", "t", 1), lambda _: (0.4, Decimal(0)))
    done: Future = Future()
    done.set_result(((Scored(0.9, Decimal(0)),), 0.2))
    note, telemetry = Note(), Telemetry()
    coordinator._record_sweep_order(
        order, done, SPECS[:1], (SweepVerdict(SPECS[0], "survived"),), note, telemetry
    )
    assert note.fields["atlas.sweep_order.survived_in_model_top"] == 1
    assert telemetry.records[0][:2] == ("sweep order", "shadow")

    failed: Future = Future()
    failed.set_exception(RuntimeError("boom"))
    note, telemetry = Note(), Telemetry()
    coordinator._record_sweep_order(order, failed, SPECS[:1], (), note, telemetry)
    assert note.fields == {"atlas.sweep_order.error": "RuntimeError('boom')"}
    assert telemetry.records[0][1] == "shadow failed"

    late: Future = Future()
    note = Note()
    coordinator._record_sweep_order(order, late, SPECS[:1], (), note, None)
    assert "TimeoutError" in note.fields["atlas.sweep_order.error"]

    note = Note()
    coordinator._record_sweep_order(order, done, SPECS[:1], None, note, None)
    coordinator._record_sweep_order(None, done, SPECS[:1], (), note, None)
    assert note.fields == {}


def operator_model(byok=False):
    provider = OpenRouterProvider(Transport(), "sk-or-v1-test")
    provider.byok_source = byok
    return SimpleNamespace(provider=provider)


def test_the_shadow_runs_only_on_the_operators_own_credits(monkeypatch):
    monkeypatch.delenv(MODEL_ENV, raising=False)
    assert coordinator.sweep_order_for(operator_model()) is None
    monkeypatch.setenv(MODEL_ENV, "typesafe/jev-1.14")
    order = coordinator.sweep_order_for(operator_model())
    assert order is not None
    assert order[1]("state") == (0.7, Decimal("0.0001"))
    assert coordinator.sweep_order_for(operator_model(byok=True)) is None
    tenant = SimpleNamespace(provider=SimpleNamespace(name="tenant-endpoint:x"))
    assert coordinator.sweep_order_for(tenant) is None
    monkeypatch.setenv(KEEP_ENV, "0")
    telemetry = Telemetry()
    assert coordinator.sweep_order_for(operator_model(), telemetry) is None
    assert telemetry.records[0][:2] == ("sweep order", "misconfigured")
    assert "ATLAS_SWEEP_ORDER_KEEP" in telemetry.records[0][2]["error"]
