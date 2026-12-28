# SPDX-License-Identifier: MIT
"""Agentic per-call limits: model-aware defaults, configuration, and a
stop that names the limit instead of a generic model error."""

import json
from dataclasses import replace
from decimal import Decimal

import pytest

from atlas_reviewer.agentic_config import (
    _PARSERS,
    ENV,
    _apply,
    load_agentic_limits,
)
from atlas_reviewer.attestation import AttemptLedger, Cause, LensState
from atlas_reviewer.bridge import SessionLimits
from atlas_reviewer.budget import CallLimits
from atlas_reviewer.coordinator import status_line, synthesize
from atlas_reviewer.lens_loop import (
    _LIMIT_CAUSES,
    LENS_FRAMINGS,
    AgenticLimits,
    Spend,
    _cause_for,
    default_output_tokens,
    default_reasoning_tokens,
    resolve_per_call,
    run_attempt,
)
from atlas_reviewer.limit_stop import SETTINGS, LimitHit, LimitRefused, hit
from atlas_reviewer.openrouter import MODEL_ID
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.pricing import PricingUnknownError, parse_model_terms
from atlas_reviewer.verdict import parse_status

from .agentic import LIMITS
from .helpers import FakeClock
from .test_attestation import KEY
from .test_coordinator import lens_result, scoped
from .test_lens_loop import job
from .test_openrouter import catalog, completion, reply, zdr_payload
from .test_tool_model import model, request, sent


class _NoSweepBridge:
    """The bridge surface `run_attempt` touches before the first turn:
    these tests exercise the model-call mechanics with a stub whose sweep
    plan is empty, so the controller's mutant pre-pass adds no evidence
    block, and whose grounding inventory is empty, so the pre-pass runs
    nothing."""

    session_limits = SessionLimits()
    setup_failed = False

    def sweep_plan(self, diff):
        return ()

    def grounding_plan(self):
        from atlas_reviewer.grounding import GroundingPlan

        return GroundingPlan((), ())


def test_the_default_reasoning_hint_rounds_half_an_odd_cap_down():
    """Half of an odd output cap rounds down. A mutant that rounds up
    returns 32,001 and 4."""
    assert default_reasoning_tokens(64_001, "anthropic/x") == 32_000
    assert default_reasoning_tokens(7, "anthropic/x") == 3


def test_unset_limits_keep_the_defaults_and_derive_per_call_bounds():
    limits = load_agentic_limits({})
    resolved = limits.resolve()
    assert (resolved.max_calls, resolved.reservation_usd) == (50, Decimal(5))
    assert resolved.max_input_tokens is None
    terms = parse_model_terms(catalog(), MODEL_ID)
    call = resolve_per_call(resolved, terms)
    # The catalog fixture's completion limit is 64_000; the default is
    # held to the 16_000 ceiling (#959).
    assert call.max_output_tokens == 16_000
    # An Anthropic Claude id keeps the half-output hint (D58 caps the
    # default only outside `anthropic/`).
    assert (
        call.reasoning_max_tokens == default_reasoning_tokens(16_000, MODEL_ID) == 8_000
    )
    assert call.max_output_tokens - call.reasoning_max_tokens == 8_000
    assert call.max_input_tokens == 1_000_000 - 16_000


def test_a_flag_wins_over_the_environment_and_can_only_tighten():
    limits = load_agentic_limits(
        {
            "ATLAS_MAX_CALLS": "10",
            "ATLAS_MAX_TURNS": "4",
            "ATLAS_MAX_INPUT_TOKENS": "5000",
        },
        max_calls="4",
    )
    assert (limits.max_calls, limits.max_input_tokens) == (4, 5000)
    terms = parse_model_terms(catalog(), MODEL_ID)
    assert resolve_per_call(limits.resolve(), terms).max_input_tokens == 5000
    with pytest.raises(LimitRefused, match="max_input_tokens"):
        resolve_per_call(replace(limits.resolve(), max_input_tokens=2_000_000), terms)
    with pytest.raises(LimitRefused, match="max_input_tokens"):
        resolve_per_call(replace(limits.resolve(), max_input_tokens=990_000), terms)


def test_an_empty_flag_is_refused_and_an_empty_variable_stays_unset():
    with pytest.raises(ValueError, match="max_calls"):
        load_agentic_limits({"ATLAS_MAX_CALLS": "10"}, max_calls="")
    limits = load_agentic_limits({"ATLAS_MAX_CALLS": ""})
    assert limits.max_calls == AgenticLimits().max_calls


def test_the_reasoning_effort_defaults_to_medium_and_flows_to_the_request():
    limits = load_agentic_limits({})
    assert limits.resolve().reasoning_effort == "medium"
    lens, fake = model(reply(completion("ok")))
    lens.per_call = limits.resolve()
    lens.turn(request())
    assert sent(fake)["reasoning"] == {"effort": "medium"}


@pytest.mark.parametrize("level", ["low", "high"])
def test_a_configured_reasoning_effort_is_what_the_request_names(level):
    lens, fake = model(reply(completion("ok")))
    lens.per_call = load_agentic_limits({}, reasoning_effort=level).resolve()
    lens.turn(request())
    assert sent(fake)["reasoning"] == {"effort": level}


def test_an_unknown_reasoning_effort_is_refused_with_the_setting_names():
    with pytest.raises(ValueError, match="reasoning_effort") as raised:
        load_agentic_limits({"ATLAS_REASONING_EFFORT": "maximum"})
    message = str(raised.value)
    assert "--reasoning-effort" in message
    assert "ATLAS_REASONING_EFFORT" in message
    # The same refusal comes from the flag, and a resolve of a directly
    # built limits object refuses the level too.
    with pytest.raises(ValueError, match="reasoning_effort"):
        load_agentic_limits({}, reasoning_effort="maximum")
    with pytest.raises(ValueError, match="reasoning_effort must be one of"):
        AgenticLimits(reasoning_effort="maximum").resolve()


def test_an_unparseable_limit_is_refused():
    with pytest.raises(ValueError, match="max_turns"):
        load_agentic_limits({"ATLAS_MAX_TURNS": "nope"})
    # The per-lens-against-review-wide relations are not the loader's
    # check any more (D68: the derivation re-checks them against the
    # totals the review runs on); a full resolve still refuses them.
    limits = load_agentic_limits({}, max_turns="80", max_calls="10")
    with pytest.raises(ValueError, match="max_turns"):
        limits.resolve()


def test_the_output_default_is_the_models_and_an_override_cannot_exceed_it():
    terms = parse_model_terms(catalog(), MODEL_ID)
    over = replace(AgenticLimits().resolve(), max_output_tokens=128_000)
    with pytest.raises(LimitRefused, match="max_output_tokens") as raised:
        resolve_per_call(over, terms)
    assert raised.value.hit.observed == "64000"
    assert raised.value.hit.setting == "--max-output-tokens or ATLAS_MAX_OUTPUT_TOKENS"


def test_the_adapter_sends_the_effort_by_default_and_the_hint_when_overridden():
    """The default request names the configured reasoning effort and no
    token hint; an explicit `reasoning_max_tokens` keeps the token-hint
    form and wins, the two being alternatives on OpenRouter's `reasoning`
    parameter. The hint is inside the request body, so a longer number
    costs a few input tokens -- it must not be priced as extra reasoning
    tokens."""
    lens, fake = model(reply(completion("ok")))
    lens.turn(request())
    body = sent(fake)
    assert body["max_tokens"] == 16_000
    assert body["reasoning"] == {"effort": "medium"}

    priced = reply(catalog(internal_reasoning="0.00002"))
    low, low_fake = model(reply(completion("ok")), catalog_reply=priced)
    high, high_fake = model(reply(completion("ok")), catalog_reply=priced)
    low.per_call = replace(
        AgenticLimits().resolve(), max_output_tokens=4_000, reasoning_max_tokens=100
    )
    high.per_call = replace(
        AgenticLimits().resolve(), max_output_tokens=4_000, reasoning_max_tokens=3_000
    )
    delta = abs(low.worst_case_usd(request()) - high.worst_case_usd(request()))
    assert delta < Decimal("0.01")
    low.turn(request())
    high.turn(request())
    assert sent(low_fake)["reasoning"] == {"max_tokens": 100}
    assert sent(high_fake)["reasoning"] == {"max_tokens": 3_000}


def test_a_prompt_over_the_input_cap_names_the_limit_and_is_not_sent():
    lens, fake = model(reply(completion("ok")))
    lens.per_call = replace(AgenticLimits().resolve(), max_input_tokens=8)
    with pytest.raises(LimitRefused, match="max_input_tokens") as raised:
        lens.worst_case_usd(request())
    assert raised.value.hit.setting == "--max-input-tokens or ATLAS_MAX_INPUT_TOKENS"
    observed = raised.value.hit.observed
    # The observed bound leads with the number and names the basis it came
    # from (D58's diagnosability), here the byte bound of a first turn.
    assert int(observed.partition(" ")[0]) > int(raised.value.hit.configured)
    assert "bound from bytes" in observed
    assert fake.chat_requests() == []


def test_a_missing_context_length_refuses_before_a_call():
    data = catalog()
    del data["data"]["context_length"]
    lens, fake = model(reply(completion("ok")), catalog_reply=reply(data))
    with pytest.raises((PricingUnknownError, BoundaryError)):
        lens.worst_case_usd(request())
    assert fake.chat_requests() == []


def test_the_loop_records_an_input_cap_as_its_own_cause():
    class Capped:
        name = "capped"

        def worst_case_usd(self, _request):
            raise LimitRefused(hit("max_input_tokens", 8, 400))

        def turn(self, _request):
            raise AssertionError("the refused call must not be sent")

    outcome = run_attempt(
        job(),
        _NoSweepBridge(),
        Capped(),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    assert Cause.INPUT_CAP in outcome.causes
    assert Cause.MODEL_ERROR not in outcome.causes
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.observed == "400"
    parsed = parse_status(status_line(synthesize([lens_result(outcome)])))
    assert parsed is not None
    assert parsed["limit_stop"] == {
        "lens": lens_result(outcome).lens,
        **outcome.limit_hit.as_dict(),
    }


def test_the_status_line_names_the_lens_that_hit_the_limit():
    """Issue #668: the status line's `limit_stop` carries the name of the
    lens whose result held the limit, not only the limit's own fields. The
    second lens hit the limit and the first did not, so a mutant that
    names the first lens in the review, or drops the `lens` key, fails."""
    stop = hit("max_turns", "8", "9")
    quiet = scoped("quiet-lens", ["a.py"])
    stopped = scoped("stopped-lens", ["a.py"])
    stopped = replace(stopped, outcome=replace(stopped.outcome, limit_hit=stop))
    parsed = parse_status(status_line(synthesize([quiet, stopped])))
    assert parsed is not None
    assert parsed["limit_stop"] == {"lens": "stopped-lens", **stop.as_dict()}


def test_a_limit_hit_round_trips_through_the_ledger(tmp_path):
    class Capped:
        name = "capped"

        def worst_case_usd(self, _request):
            raise LimitRefused(hit("context_length", 1000, 5000))

        def turn(self, _request):
            raise AssertionError("not sent")

    outcome = run_attempt(
        job(),
        _NoSweepBridge(),
        Capped(),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    path = tmp_path / "ledger.jsonl"
    book = AttemptLedger(path, FakeClock())
    book.finish(KEY, 1, outcome, scrub=str)
    (attempt,) = AttemptLedger(path, FakeClock()).attempts(KEY)
    assert attempt.outcome.limit_hit == outcome.limit_hit
    assert Cause.CONTEXT in attempt.outcome.causes


def test_the_one_shot_input_cap_stays_200k():
    assert CallLimits().max_input_tokens == 200_000
    assert CallLimits().max_calls == 3
    assert CallLimits().budget_usd == Decimal("3.00")


def test_every_agentic_limit_can_be_set_and_a_bad_one_is_refused():
    limits = load_agentic_limits(
        {
            "ATLAS_RESERVATION_USD": "2.50",
            "ATLAS_LENS_WALL_S": "100",
            "ATLAS_REVIEW_WALL_S": "200",
            "ATLAS_MAX_OUTPUT_TOKENS": "4000",
            "ATLAS_REASONING_MAX_TOKENS": "1500",
            "ATLAS_MAX_CALLS": "",
        },
        max_calls="8",
        max_turns="6",
        max_input_tokens="1000",
    )
    assert limits.reservation_usd == Decimal("2.50")
    assert (limits.lens_wall_s, limits.review_wall_s) == (100.0, 200.0)
    assert (limits.max_output_tokens, limits.reasoning_max_tokens) == (4000, 1500)
    assert (limits.max_calls, limits.max_turns, limits.max_input_tokens) == (8, 6, 1000)
    with pytest.raises(ValueError, match="reservation_usd"):
        load_agentic_limits({"ATLAS_RESERVATION_USD": "nope"})
    with pytest.raises(ValueError, match="max_calls"):
        load_agentic_limits({"ATLAS_MAX_CALLS": "0"})
    with pytest.raises(ValueError, match="lens_wall_s"):
        load_agentic_limits({"ATLAS_LENS_WALL_S": "0"})
    with pytest.raises(ValueError, match="review_wall_s"):
        load_agentic_limits({"ATLAS_REVIEW_WALL_S": "later"})
    with pytest.raises(ValueError, match="unknown agentic limit"):
        load_agentic_limits({}, nope="1")


def test_the_no_progress_thresholds_are_configurable_and_bad_ones_are_refused():
    """D58: the detector's two thresholds are limits like the others."""
    limits = load_agentic_limits(
        {"ATLAS_NO_PROGRESS_TURNS": "3", "ATLAS_DUPLICATE_CALLS": "2"}
    )
    resolved = limits.resolve()
    assert (resolved.no_progress_turns, resolved.duplicate_calls) == (3, 2)
    defaults = load_agentic_limits({}).resolve()
    assert (defaults.no_progress_turns, defaults.duplicate_calls) == (6, 3)
    with pytest.raises(ValueError, match="no_progress_turns"):
        load_agentic_limits({"ATLAS_NO_PROGRESS_TURNS": "0"})
    with pytest.raises(ValueError, match="duplicate_calls"):
        load_agentic_limits({"ATLAS_DUPLICATE_CALLS": "later"})
    with pytest.raises(ValueError, match="no_progress_turns"):
        AgenticLimits(no_progress_turns=True).resolve()


def test_the_create_limits_are_configurable_and_bad_ones_are_refused():
    """D62: how long a 429'd create waits and how many may run at once are
    limits like the others, with their ranges pinned edge to edge."""
    limits = load_agentic_limits(
        {"ATLAS_CREATE_RETRIES": "2", "ATLAS_CREATE_CONCURRENCY": "8"}
    )
    resolved = limits.resolve()
    assert (resolved.create_retries, resolved.create_concurrency) == (2, 8)
    defaults = load_agentic_limits({}).resolve()
    assert (defaults.create_retries, defaults.create_concurrency) == (6, 16)
    assert (
        load_agentic_limits({"ATLAS_CREATE_RETRIES": "0"}).resolve().create_retries == 0
    )
    assert (
        load_agentic_limits({"ATLAS_CREATE_RETRIES": "24"}).resolve().create_retries
        == 24
    )
    assert (
        load_agentic_limits({"ATLAS_CREATE_CONCURRENCY": "1"}).resolve()
    ).create_concurrency == 1
    assert (
        load_agentic_limits({"ATLAS_CREATE_CONCURRENCY": "64"}).resolve()
    ).create_concurrency == 64
    with pytest.raises(ValueError, match="create_retries"):
        load_agentic_limits({"ATLAS_CREATE_RETRIES": "25"})
    with pytest.raises(ValueError, match="create_retries"):
        load_agentic_limits({"ATLAS_CREATE_RETRIES": "-1"})
    with pytest.raises(ValueError, match="create_concurrency"):
        load_agentic_limits({"ATLAS_CREATE_CONCURRENCY": "65"})
    with pytest.raises(ValueError, match="create_concurrency"):
        load_agentic_limits({"ATLAS_CREATE_CONCURRENCY": "0"})
    with pytest.raises(ValueError, match="create_retries"):
        AgenticLimits(create_retries=True).resolve()
    with pytest.raises(ValueError, match="create_concurrency"):
        AgenticLimits(create_concurrency=True).resolve()
    # The env layer's own ranges, not just `_check_limits`' backstop,
    # which would otherwise hide an off-by-one in either.
    with pytest.raises(ValueError, match="from 0 to 24"):
        _apply(AgenticLimits(), "create_retries", "25")
    assert _apply(AgenticLimits(), "create_retries", "0").create_retries == 0
    with pytest.raises(ValueError, match="from 1 to 64"):
        _apply(AgenticLimits(), "create_concurrency", "65")
    assert _apply(AgenticLimits(), "create_concurrency", "64").create_concurrency == 64


def test_the_plain_positive_int_limits_refusal_texts_are_pinned():
    """D62 folded `_positive_int` into the ranged parser to share one
    message shape, which changed what the nine plain positive-integer
    limits say when they refuse. Both new texts are operator-facing; pin
    them (kills the mutant that reverts either wording)."""
    with pytest.raises(ValueError, match=r"max_calls must be an integer, not '12a'$"):
        load_agentic_limits({}, max_calls="12a")
    with pytest.raises(
        ValueError, match=r"max_calls must be an integer of at least 1, not '0'$"
    ):
        load_agentic_limits({}, max_calls="0")
    with pytest.raises(ValueError, match=r"max_turns must be an integer, not 'later'$"):
        load_agentic_limits({"ATLAS_MAX_TURNS": "later"})


def test_the_quote_repair_bound_and_window_are_configurable_and_bounded():
    """D64: the repair bound (0 to 3 turns per attempt) and the checker's
    window (0 to 8 lines) are limits like the others; 0 disables each.
    Both layers refuse an over-bound value: the env parser and
    `resolve` (round-1 review of #703, Nit 2)."""
    limits = load_agentic_limits(
        {"ATLAS_QUOTE_REPAIRS": "0", "ATLAS_QUOTE_TOLERANCE": "5"}
    )
    resolved = limits.resolve()
    assert (resolved.quote_repairs, resolved.quote_tolerance) == (0, 5)
    defaults = load_agentic_limits({}).resolve()
    assert (defaults.quote_repairs, defaults.quote_tolerance) == (1, 3)
    # Both layers refuse an over-bound value, and each layer is pinned by
    # its own message: the parser names the raw value, `resolve` does not
    # (round-1 review of #703, Nit 2).
    with pytest.raises(
        ValueError, match="quote_repairs must be an integer from 0 to 3, not"
    ):
        load_agentic_limits({"ATLAS_QUOTE_REPAIRS": "4"})
    with pytest.raises(
        ValueError, match="quote_repairs must be an integer from 0 to 3$"
    ):
        AgenticLimits(quote_repairs=4).resolve()
    with pytest.raises(ValueError, match="quote_tolerance"):
        load_agentic_limits({"ATLAS_QUOTE_TOLERANCE": "-1"})
    # The parser layer is pinned by its own message: it names the raw
    # value, which `resolve`'s rejection does not (round-2 review, Nit 1).
    with pytest.raises(
        ValueError, match="quote_tolerance must be an integer from 0 to 8, not"
    ):
        load_agentic_limits({"ATLAS_QUOTE_TOLERANCE": "9"})
    with pytest.raises(ValueError, match="quote_tolerance must be an integer"):
        AgenticLimits(quote_tolerance=9).resolve()
    with pytest.raises(ValueError, match="quote_repairs"):
        AgenticLimits(quote_repairs=True).resolve()
    with pytest.raises(ValueError, match="quote_tolerance must be an integer"):
        AgenticLimits(quote_tolerance=3.0).resolve()
    with pytest.raises(ValueError, match="quote_repairs must be an integer"):
        AgenticLimits(quote_repairs=1.0).resolve()


def test_the_reasoning_hint_is_capped_outside_anthropic():
    """D58: the trials measured open-weight models spending up to 96% of
    each turn on reasoning at the half-output hint, at 31-46 s a turn,
    until the lens clock ran out. The default hint is capped at 8,192 for
    every model outside `anthropic/`; an override still wins."""
    deepseek = replace(
        parse_model_terms(catalog(), MODEL_ID),
        model_id="deepseek/deepseek-v4.1-flash",
    )
    resolved = AgenticLimits().resolve()
    call = resolve_per_call(resolved, deepseek)
    assert call.max_output_tokens == 16_000
    assert call.reasoning_max_tokens == 8_000
    # The 8,192 cap only binds above a 16,384 output, so exercise it with
    # an explicit output override (which the ceiling does not clamp).
    large = replace(resolved, max_output_tokens=64_000)
    assert resolve_per_call(large, deepseek).reasoning_max_tokens == 8_192
    # A small output cap leaves the hint at half of it.
    small = replace(resolved, max_output_tokens=10_000)
    assert resolve_per_call(small, deepseek).reasoning_max_tokens == 5_000
    sonnet = parse_model_terms(catalog(), MODEL_ID)
    assert resolve_per_call(resolved, sonnet).reasoning_max_tokens == 8_000
    assert resolve_per_call(large, sonnet).reasoning_max_tokens == 32_000
    overridden = replace(resolved, reasoning_max_tokens=2000)
    assert resolve_per_call(overridden, deepseek).reasoning_max_tokens == 2000


def test_call_retries_default_to_one_and_can_be_turned_off():
    assert load_agentic_limits({}).call_retries == 1
    assert load_agentic_limits({"ATLAS_CALL_RETRIES": "3"}).call_retries == 3
    assert (
        load_agentic_limits({"ATLAS_CALL_RETRIES": "3"}, call_retries="0").call_retries
        == 0
    )
    # The env layer range-checks at parse, like its sibling bounded counts
    # (round-1 review of #654, N-1), and `resolve` keeps the same bound as
    # a backstop.
    with pytest.raises(
        ValueError, match=r"call_retries must be an integer from 0 to 3, not 'once'$"
    ):
        load_agentic_limits({"ATLAS_CALL_RETRIES": "once"})
    with pytest.raises(
        ValueError, match=r"call_retries must be an integer from 0 to 3, not '4'$"
    ):
        load_agentic_limits({"ATLAS_CALL_RETRIES": "4"})
    with pytest.raises(
        ValueError, match=r"call_retries must be an integer from 0 to 3, not '-1'$"
    ):
        load_agentic_limits({"ATLAS_CALL_RETRIES": "-1"})


def test_a_per_call_override_must_be_a_positive_int_the_model_can_hold():
    with pytest.raises(ValueError, match="max_input_tokens"):
        AgenticLimits(max_input_tokens=True).resolve()
    with pytest.raises(ValueError, match="reasoning_max_tokens"):
        AgenticLimits(max_output_tokens=100, reasoning_max_tokens=100).resolve()
    terms = parse_model_terms(catalog(), MODEL_ID)
    base = AgenticLimits().resolve()
    with pytest.raises(LimitRefused, match="max_output_tokens"):
        resolve_per_call(replace(base, max_output_tokens=1), terms)
    with pytest.raises(LimitRefused, match="reasoning_max_tokens"):
        resolve_per_call(
            replace(base, max_output_tokens=100, reasoning_max_tokens=0), terms
        )
    with pytest.raises(LimitRefused, match="max_input_tokens"):
        resolve_per_call(replace(base, max_input_tokens=990_000), terms)
    tight = replace(terms, context_length=64_000, max_completion_tokens=64_000)
    # The completion limit fills the context. The default leaves a quarter
    # of it for output so the call still has input room.
    fitted = resolve_per_call(base, tight)
    assert fitted.max_output_tokens == 16_000
    assert fitted.max_input_tokens == 48_000
    with pytest.raises(LimitRefused, match="context_length") as raised:
        resolve_per_call(replace(base, max_output_tokens=64_000), tight)
    assert raised.value.hit.setting == "the pinned endpoints' context_length"
    with pytest.raises(ValueError, match="unknown limit"):
        hit("not-a-limit", 1, 2)


def test_a_limit_refused_on_the_turn_is_not_a_model_error():
    class Capped:
        name = "capped"

        def worst_case_usd(self, _request):
            return Decimal("0.01")

        def turn(self, _request):
            raise LimitRefused(hit("max_completion_tokens", 64_000, 128_000))

    outcome = run_attempt(
        job(),
        _NoSweepBridge(),
        Capped(),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    assert outcome.causes == {Cause.CONTEXT, Cause.FILES_UNREAD}
    assert outcome.state is LensState.PARTIAL
    assert outcome.retryable is False
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.setting == "the pinned endpoints' max_completion_tokens"


def test_a_damaged_drift_value_abandons_the_ledger_line(tmp_path):
    """Round-2 review of #703, Nit 1: the ledger validates a finding's
    `drift` as a non-negative integer; a damaged value abandons the line,
    and the attempt reads as abandoned, which fails closed."""
    from atlas_reviewer.attestation import AttemptOutcome, Attestation, CheckedFinding
    from atlas_reviewer.quotes import QuoteSource
    from atlas_reviewer.tests.test_attestation import finding as attested_finding

    outcome = AttemptOutcome(
        Attestation.ATTESTED,
        findings=(
            CheckedFinding(
                attested_finding("return sum(round(x, 2) for x in xs)"),
                QuoteSource.HEAD_NEAR,
                drift=2,
            ),
        ),
    )
    path = tmp_path / "ledger.jsonl"
    book = AttemptLedger(path, FakeClock())
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome, scrub=str)
    lines = path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["findings"][0]["drift"] = "two"
    lines[-1] = json.dumps(finished)
    path.write_text("\n".join(lines) + "\n")
    again = AttemptLedger(path, FakeClock())
    (attempt,) = again.attempts(KEY)
    assert attempt.outcome.attestation is Attestation.UNRECORDED
    assert again.damaged == 1


def test_a_damaged_limit_object_abandons_the_ledger_line(tmp_path):
    class Capped:
        name = "capped"

        def worst_case_usd(self, _request):
            raise LimitRefused(hit("max_calls", 3, 4))

        def turn(self, _request):
            raise AssertionError("not sent")

    outcome = run_attempt(
        job(),
        _NoSweepBridge(),
        Capped(),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    path = tmp_path / "ledger.jsonl"
    book = AttemptLedger(path, FakeClock())
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome, scrub=str)
    lines = path.read_text().splitlines()
    finished = json.loads(lines[-1])
    finished["outcome"]["limit"] = "max_calls"
    lines[-1] = json.dumps(finished)
    path.write_text("\n".join(lines) + "\n")
    again = AttemptLedger(path, FakeClock())
    (attempt,) = again.attempts(KEY)
    assert attempt.outcome.limit_hit is None
    assert again.damaged == 1


def test_every_limit_has_one_cause_and_an_unknown_name_is_refused():
    assert set(_LIMIT_CAUSES) == set(SETTINGS)
    with pytest.raises(ValueError, match="no cause"):
        _cause_for(LimitHit("not-a-limit", "1", "2", "nowhere"))


def test_a_length_stop_is_the_output_cap_and_not_a_model_error():
    lens, _fake = model(reply(completion("cut off", finish="length")))
    outcome = run_attempt(
        job(),
        _NoSweepBridge(),
        lens,
        Spend(replace(LIMITS, reservation_usd=Decimal(5)).resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    assert Cause.OUTPUT_CAP in outcome.causes
    assert Cause.MODEL_ERROR not in outcome.causes
    # The real adapter's stop is what the retry keys on.
    assert outcome.length_stopped and outcome.retryable
    assert outcome.limit_hit is not None
    assert outcome.limit_hit.limit == "max_output_tokens"
    assert outcome.limit_hit.configured == "16000"
    assert outcome.limit_hit.observed == "finish_reason=length"


def test_an_output_override_and_a_reasoning_hint_have_their_own_causes():
    class Refuses:
        name = "refuses"

        def __init__(self, found):
            self.found = found

        def worst_case_usd(self, _request):
            raise LimitRefused(self.found)

        def turn(self, _request):
            raise AssertionError("not sent")

    output = run_attempt(
        job(),
        _NoSweepBridge(),
        Refuses(hit("max_output_tokens", 128_000, 64_000)),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    reasoning = run_attempt(
        job(),
        _NoSweepBridge(),
        Refuses(hit("reasoning_max_tokens", 0, "1..63")),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    assert Cause.OUTPUT_CAP in output.causes
    assert Cause.CONTEXT not in output.causes
    assert Cause.REASONING_CAP in reasoning.causes
    assert Cause.CONTEXT not in reasoning.causes


def test_a_context_limited_endpoint_caps_max_tokens_not_the_catalog():
    """DeepInfra's context was smaller than the catalog, and the request
    asked for the catalog's completion limit."""
    rows = zdr_payload(context_length=16_384, max_completion_tokens=8_192)
    lens, fake = model(reply(completion("ok")), zdr=reply(rows))
    lens.turn(request())
    body = sent(fake)
    # 16_384 // 4 == 4_096. The catalog fixture's completion limit is 64_000.
    assert body["max_tokens"] == 4_096
    assert body["provider"]["max_price"] == {"prompt": 6.0, "completion": 22.5}
    assert body["provider"]["zdr"] is True


def test_the_default_output_cap_leaves_input_room_when_completion_fills_the_context():
    """Kimi and Qwen left 26_215 input tokens (262_144 - 235_929) when the
    cap was the full completion limit. GLM's ~944k cap priced one call
    over the $5 reservation."""
    rows = zdr_payload(context_length=262_144, max_completion_tokens=235_929)
    lens, fake = model(
        reply(completion("ok")), reply(completion("ok")), zdr=reply(rows)
    )
    lens.turn(request())
    assert sent(fake)["max_tokens"] == 16_000
    # The quarter (65_536) is above the 16_000 ceiling, so the ceiling wins.
    assert default_output_tokens(262_144, 235_929) == 16_000
    # Sonnet 5.5's completion limit is 128_000 on a 1_000_000 context,
    # which is under a quarter, but the ceiling still holds the default.
    assert default_output_tokens(1_000_000, 128_000) == 16_000

    lens.per_call = replace(AgenticLimits().resolve(), max_output_tokens=100_000)
    lens.turn(request())
    assert json.loads(fake.chat_requests()[-1][3])["max_tokens"] == 100_000


def test_the_default_output_ceiling_clamps_only_the_default():
    """The 16_000 ceiling holds the unset default and nothing else. A
    mutant that drops the `min` returns the quarter or completion limit
    (65_536, 128_000); a mutant that clamps an explicit value too fails
    the override rows."""
    assert default_output_tokens(1_000_000, 128_000) == 16_000
    assert default_output_tokens(262_144, 235_929) == 16_000
    # Below the ceiling the existing rules still decide: a small context
    # keeps its quarter, a small completion limit stays itself.
    assert default_output_tokens(16_384, 8_192) == 4_096
    assert default_output_tokens(1_000_000, 2_000) == 2_000
    terms = parse_model_terms(catalog(), MODEL_ID)
    base = AgenticLimits().resolve()
    assert resolve_per_call(base, terms).max_output_tokens == 16_000
    # An explicit value above the ceiling, up to the completion limit, is
    # kept as given.
    explicit = replace(base, max_output_tokens=64_000)
    assert resolve_per_call(explicit, terms).max_output_tokens == 64_000
    env = load_agentic_limits({"ATLAS_MAX_OUTPUT_TOKENS": "50000"}).resolve()
    assert resolve_per_call(env, terms).max_output_tokens == 50_000


def test_a_run_records_whether_zdr_was_required_and_whether_caching_was_enabled():
    from atlas_reviewer.openrouter import model_route
    from atlas_reviewer.tracing import memory_trace

    lens, _fake = model(reply(completion("ok")))
    trace, exporter = memory_trace(lambda text: text)
    try:
        with trace.lens("tracing-correctness-and-invariants"):
            trace.wrap_model(lens).turn(request())
    finally:
        trace.shutdown()
    span = next(s for s in exporter.get_finished_spans() if s.name == "completion")
    assert span.attributes["atlas.zdr_required"] is True
    assert span.attributes["atlas.cache_control"] is True
    assert "zdr required: true" in lens.provider.usage_lines()[0]
    assert "cache_control: true" in lens.provider.usage_lines()[0]

    cached = {
        "data": {
            "id": MODEL_ID,
            "endpoints": [
                {
                    "tag": "amazon-bedrock",
                    "provider_name": "Amazon Bedrock",
                    "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                    "context_length": 1_000_000,
                    "max_completion_tokens": 64_000,
                    "supported_parameters": ["max_tokens"],
                }
            ],
        }
    }
    off, off_fake = model(
        reply(completion("ok")),
        zdr=reply({"data": []}),
        route=model_route({}, providers="amazon-bedrock", require_zdr=False),
    )
    off_fake.endpoints = reply(cached)
    off.turn(request())
    body = json.loads(off_fake.chat_requests()[-1][3])
    assert "zdr" not in body["provider"]
    assert body["cache_control"] == {"type": "ephemeral"}
    assert body["provider"]["data_collection"] == "deny"
    assert "zdr required: false" in off.provider.usage_lines()[0]
    assert "cache_control: true" in off.provider.usage_lines()[0]
    assert span.attributes["atlas.endpoint_tags"]
    assert span.attributes["atlas.context_length"] == "1000000"
    assert span.attributes["atlas.max_completion_tokens"] == "64000"
    assert span.attributes["atlas.max_price_prompt"] == "6.0"
    assert "endpoints:" in lens.provider.usage_lines()[0]


def test_the_smaller_pinned_context_and_completion_limit_bound_the_call():
    from atlas_reviewer.openrouter import model_route

    from .test_openrouter import with_terms

    wide = with_terms(
        {
            "model_id": MODEL_ID,
            "tag": "deepinfra/fp8",
            "safety_retention": False,
            "supported_parameters": ["max_tokens"],
            "context_length": 32_768,
            "max_completion_tokens": 16_384,
        }
    )
    tight = with_terms(
        {
            "model_id": MODEL_ID,
            "tag": "deepinfra/fp4",
            "safety_retention": False,
            "supported_parameters": ["max_tokens"],
            "context_length": 16_384,
            "max_completion_tokens": 8_192,
        }
    )
    lens, fake = model(reply(completion("ok")), zdr=reply({"data": [wide, tight]}))
    lens.provider.configure(model_route({}, providers="deepinfra/fp8,deepinfra/fp4"))
    lens.turn(request())
    assert sent(fake)["max_tokens"] == 4_096
    terms, _selected = lens.provider.load_terms()
    call = resolve_per_call(AgenticLimits().resolve(), terms)
    assert call.max_output_tokens == 4_096
    assert call.max_input_tokens == 16_384 - 4_096
    assert terms.context_limit_tags == "deepinfra/fp4"
    assert terms.completion_limit_tags == "deepinfra/fp4"
    with pytest.raises(LimitRefused, match="set by deepinfra/fp4") as raised:
        resolve_per_call(
            replace(AgenticLimits().resolve(), max_output_tokens=10_000), terms
        )
    assert raised.value.hit.setting.endswith("(set by deepinfra/fp4)")


def test_max_prompt_tokens_caps_the_input_when_a_row_sets_it():
    from atlas_reviewer.openrouter import model_route

    from .test_openrouter import zdr_payload

    rows = zdr_payload(
        providers=("amazon-bedrock",),
        context_length=100_000,
        max_completion_tokens=1_000,
    )
    rows["data"][0]["max_prompt_tokens"] = 500
    lens, _fake = model(reply(completion("ok")), zdr=reply(rows))
    lens.provider.configure(model_route({}, providers="amazon-bedrock"))
    terms, _selected = lens.provider.load_terms()
    # The completion limit is 1_000, under a quarter of 100_000, so the
    # output cap stays 1_000. Context would leave 99_000 input tokens.
    call = resolve_per_call(AgenticLimits().resolve(), terms)
    assert call.max_output_tokens == 1_000
    assert call.max_input_tokens == 500
    assert terms.prompt_limit_tags == "amazon-bedrock"
    with pytest.raises(LimitRefused, match="max_prompt_tokens") as raised:
        lens.worst_case_usd(request())
    assert "amazon-bedrock" in raised.value.hit.setting
    assert "ATLAS_MAX_INPUT_TOKENS" not in raised.value.hit.setting
    # Review round 10, Minor 1: the meter's basis travels on the renamed
    # input-cap refusal too.
    assert "(bound from " in raised.value.hit.observed
    lens.per_call = replace(AgenticLimits().resolve(), max_input_tokens=8)
    with pytest.raises(LimitRefused, match="max_input_tokens") as flagged:
        lens.worst_case_usd(request())
    assert flagged.value.hit.limit == "max_input_tokens"
    assert "ATLAS_MAX_INPUT_TOKENS" in flagged.value.hit.setting


def test_the_diff_prefix_share_is_configurable_and_zero_turns_it_off():
    """D65: the share of the model's input room the shared diff prefix
    may take is a limit like the others. 0 turns the shared prefix off,
    so every review pages through diff_file as before it existed; above
    1 cannot leave room for the lens's work and is refused."""
    from atlas_reviewer.lens_loop import DEFAULT_DIFF_PREFIX_SHARE

    limits = load_agentic_limits({"ATLAS_DIFF_PREFIX_SHARE": "0.25"}).resolve()
    assert limits.diff_prefix_share == 0.25
    off = load_agentic_limits({"ATLAS_DIFF_PREFIX_SHARE": "0"}).resolve()
    assert off.diff_prefix_share == 0
    default = load_agentic_limits({}).resolve()
    assert default.diff_prefix_share == DEFAULT_DIFF_PREFIX_SHARE == 0.5
    # A flag wins over the variable.
    flagged = load_agentic_limits(
        {"ATLAS_DIFF_PREFIX_SHARE": "0.9"}, diff_prefix_share="0"
    ).resolve()
    assert flagged.diff_prefix_share == 0
    with pytest.raises(ValueError, match="diff_prefix_share"):
        load_agentic_limits({"ATLAS_DIFF_PREFIX_SHARE": "1.5"})
    with pytest.raises(ValueError, match="diff_prefix_share"):
        load_agentic_limits({"ATLAS_DIFF_PREFIX_SHARE": "later"})
    with pytest.raises(ValueError, match="diff_prefix_share"):
        AgenticLimits(diff_prefix_share=True).resolve()
    with pytest.raises(ValueError, match="diff_prefix_share"):
        AgenticLimits(diff_prefix_share=-0.5).resolve()


def test_the_page_mask_share_is_configurable_and_zero_turns_it_off():
    """D1085: the share of the model's input room at which read diff
    pages are masked is a limit like the others. 0 never masks; nothing
    above 1 is a share."""
    from atlas_reviewer.lens_loop import DEFAULT_PAGE_MASK_SHARE

    limits = load_agentic_limits({"ATLAS_PAGE_MASK_SHARE": "0.25"}).resolve()
    assert limits.page_mask_share == 0.25
    off = load_agentic_limits({"ATLAS_PAGE_MASK_SHARE": "0"}).resolve()
    assert off.page_mask_share == 0
    default = load_agentic_limits({}).resolve()
    assert default.page_mask_share == DEFAULT_PAGE_MASK_SHARE == 0.5
    flagged = load_agentic_limits(
        {"ATLAS_PAGE_MASK_SHARE": "0.9"}, page_mask_share="0"
    ).resolve()
    assert flagged.page_mask_share == 0
    with pytest.raises(ValueError, match="page_mask_share"):
        load_agentic_limits({"ATLAS_PAGE_MASK_SHARE": "1.5"})
    with pytest.raises(ValueError, match="page_mask_share"):
        load_agentic_limits({"ATLAS_PAGE_MASK_SHARE": "later"})
    with pytest.raises(ValueError, match="page_mask_share"):
        AgenticLimits(page_mask_share=True).resolve()
    with pytest.raises(ValueError, match="page_mask_share"):
        AgenticLimits(page_mask_share=-0.5).resolve()


def test_a_ledger_line_from_before_the_page_mask_record_reads_as_none(tmp_path):
    """The record is ledger state like the prefix note, and a line
    written before the field existed reads back as no mask; a value that
    is not text is refused like any malformed field."""
    from atlas_reviewer.attestation import (
        AttemptOutcome,
        Attestation,
        _outcome_from,
        _outcome_json,
    )

    outcome = AttemptOutcome(Attestation.ATTESTED, page_masks="2 read diff page(s)")
    data = _outcome_json(outcome, str)
    assert _outcome_from(data).page_masks == "2 read diff page(s)"
    old = {k: v for k, v in data.items() if k != "page_masks"}
    assert _outcome_from(old).page_masks == ""
    with pytest.raises(TypeError, match="page_masks"):
        _outcome_from({**data, "page_masks": 2})


def test_the_setup_failed_flag_round_trips_through_the_ledger():
    """D1203: the flag is ledger state, so a restarted controller's draft
    still banners the lens; a line from before the flag reads as not
    failed, and a value that is not a boolean is refused."""
    from atlas_reviewer.attestation import (
        AttemptOutcome,
        Attestation,
        _outcome_from,
        _outcome_json,
    )

    data = _outcome_json(AttemptOutcome(Attestation.ATTESTED, setup_failed=True), str)
    assert _outcome_from(data).setup_failed is True
    old = {k: v for k, v in data.items() if k != "setup_failed"}
    assert _outcome_from(old).setup_failed is False
    with pytest.raises(TypeError, match="setup_failed"):
        _outcome_from({**data, "setup_failed": 1})


def test_the_diff_prefix_note_round_trips_through_the_ledger(tmp_path):
    """D65: the prefix decision's note is ledger state like the other
    outcome fields, so a restarted controller's draft still shows why the
    diff was inlined or paged."""
    from .test_lens_loop import RoomModel, prefixed_job
    from .test_tool_model import final

    outcome = run_attempt(
        prefixed_job(),
        _NoSweepBridge(),
        RoomModel([final()]),
        Spend(LIMITS.resolve()),
        FakeClock(),
        review_deadline=600,
        review_started=0,
    )
    assert outcome.diff_prefix.startswith("the shared diff prefix is inlined")
    path = tmp_path / "ledger.jsonl"
    book = AttemptLedger(path, FakeClock())
    book.start(KEY, 1)
    book.finish(KEY, 1, outcome, scrub=str)
    (attempt,) = AttemptLedger(path, FakeClock()).attempts(KEY)
    assert attempt.outcome.diff_prefix == outcome.diff_prefix


def test_the_lens_framing_defaults_to_the_routine_and_takes_gated():
    """D1255: the routine framing is the default; `gated` restores the
    earlier gate-first prompt; anything else is refused by name."""
    assert load_agentic_limits({}).resolve().lens_framing == "routine"
    gated = load_agentic_limits({"ATLAS_LENS_FRAMING": "gated"}).resolve()
    assert gated.lens_framing == "gated"
    with pytest.raises(ValueError) as refused:
        load_agentic_limits({"ATLAS_LENS_FRAMING": "loose"})
    assert "ATLAS_LENS_FRAMING" in str(refused.value)


def test_the_sibling_findings_framing_is_a_choice_and_changes_only_the_sweep_rule():
    """The sweep's hits become findings of their own under
    `routine-sibling-findings`; every other sentence is the routine's."""
    from atlas_reviewer.lens_loop import instructions_for

    own = load_agentic_limits({"ATLAS_LENS_FRAMING": "routine-sibling-findings"})
    assert own.resolve().lens_framing == "routine-sibling-findings"
    for prefix in (False, True):
        routine = instructions_for("routine", prefix=prefix)
        sibling = instructions_for("routine-sibling-findings", prefix=prefix)
        assert "Report every other hit as a finding of its own" in sibling
        assert "List every other hit under the" in routine
        assert "List every other hit under the" not in sibling
        assert (
            sibling.replace(
                "Report every other hit as a finding of its own", "X"
            ).count("Sweep a confirmed defect's shape")
            == 1
        )


def test_the_page_mask_token_cap_is_configurable_and_zero_leaves_the_room_alone():
    """The cap the page mask's room is held to: a count of tokens, 0 for
    the model's own cap, and not a negative or a word."""
    from atlas_reviewer.lens_loop import DEFAULT_PAGE_MASK_TOKENS

    default = load_agentic_limits({}).resolve()
    assert default.page_mask_tokens == DEFAULT_PAGE_MASK_TOKENS == 0
    env = load_agentic_limits({"ATLAS_PAGE_MASK_TOKENS": "120000"}).resolve()
    assert env.page_mask_tokens == 120_000
    off = load_agentic_limits({"ATLAS_PAGE_MASK_TOKENS": "0"}).resolve()
    assert off.page_mask_tokens == 0
    flagged = load_agentic_limits(
        {"ATLAS_PAGE_MASK_TOKENS": "120000"}, page_mask_tokens="0"
    ).resolve()
    assert flagged.page_mask_tokens == 0
    with pytest.raises(ValueError, match="page_mask_tokens"):
        load_agentic_limits({"ATLAS_PAGE_MASK_TOKENS": "-5"})
    with pytest.raises(ValueError, match="page_mask_tokens"):
        load_agentic_limits({"ATLAS_PAGE_MASK_TOKENS": "later"})
    with pytest.raises(ValueError, match="page_mask_tokens"):
        AgenticLimits(page_mask_tokens=-5).resolve()
    with pytest.raises(ValueError, match="page_mask_tokens"):
        AgenticLimits(page_mask_tokens=True).resolve()


def test_every_limit_has_a_parser():
    assert set(_PARSERS) == set(ENV)


# Each limit's raw setting and the value its field must hold. The parser
# table is typed `Any`, so a limit wired to another type's parser is caught
# here and not by mypy.
_PARSED: dict[str, tuple[str, object]] = {
    "reservation_usd": ("2", Decimal(2)),
    "max_calls": ("2", 2),
    "max_turns": ("2", 2),
    "lens_wall_s": ("2", 2.0),
    "review_wall_s": ("2", 2.0),
    "no_progress_turns": ("2", 2),
    "duplicate_calls": ("2", 2),
    "quote_repairs": ("2", 2),
    "quote_tolerance": ("2", 2),
    "second_looks": ("1", 1),
    "max_input_tokens": ("2", 2),
    "max_output_tokens": ("2", 2),
    "reasoning_max_tokens": ("2", 2),
    "reasoning_effort": ("low", "low"),
    "pool_size": ("2", 2),
    "diff_prefix_share": ("1", 1.0),
    "page_mask_share": ("1", 1.0),
    "page_mask_tokens": ("2", 2),
    "create_retries": ("2", 2),
    "create_concurrency": ("2", 2),
    "per_lens_calls": ("2", 2),
    "per_lens_usd": ("2", Decimal(2)),
    "review_ceiling_usd": ("2", Decimal(2)),
    "call_retries": ("2", 2),
    "min_output_tokens": ("2", 2),
    "lens_framing": (LENS_FRAMINGS[-1], LENS_FRAMINGS[-1]),
}


@pytest.mark.parametrize("name", ENV)
def test_every_limit_is_parsed_as_its_field_s_type(name):
    raw, expected = _PARSED[name]
    value = getattr(_apply(AgenticLimits(), name, raw), name)
    assert (type(value), value) == (type(expected), expected)
