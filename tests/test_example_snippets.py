# SPDX-License-Identifier: MIT
# tests/test_example_snippets.py
"""Run the worked examples whose verdict depends on what the code does (#1500).

`examples.md` files are the model answers a lens copies, and nothing executed
them: a "Good" refund route had a role check that never ran, a "Good" circuit
breaker never saw a failure, and an `EmailAddress` "nobody can hold an invalid
copy of" had an open constructor. A convention test cannot catch that, so these
tests take the snippets out of the shipped files and run them against small
stand-ins for the framework around them.

Only behavior the expected answer relies on is pinned here. The eval scenarios
that repeat a snippet are held to the same rule, since they grade a model on it.
"""

import asyncio
import dataclasses
import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "skills"
_FENCE_RE = re.compile(r"```(\w+)\n(.*?)```", re.DOTALL)


def _example_sections(skill: str) -> list[tuple[str, str]]:
    """`(heading, body)` for every example in the skill's `examples.md`."""
    text = (SKILLS / skill / "examples.md").read_text(encoding="utf-8")
    parts = re.split(r"(?m)^## ", text)[1:]
    return [(p.split("\n", 1)[0], p) for p in parts]


def _scenarios(skill: str) -> list[dict]:
    path = SKILLS / skill / "evals" / "eval.json"
    return json.loads(path.read_text(encoding="utf-8"))["scenarios"]


def _snippet(section: str) -> str:
    match = _FENCE_RE.search(section)
    assert match, "the section has no fenced snippet"
    return match[2]


def _expects_no_findings(scenario: dict) -> bool:
    return "no findings" in scenario["expected_behavior"][0].lower()


def _example(skill: str, marker: str, *, good: bool) -> str:
    """The one snippet under a Good (or Bad) heading that contains `marker`."""
    label = "Good" if good else "Bad"
    found = [
        _snippet(body)
        for heading, body in _example_sections(skill)
        if heading.startswith(label) and marker in _snippet_or_empty(body)
    ]
    assert len(found) == 1, (
        f"{skill}: expected one {label} snippet with {marker!r}, found {len(found)}"
    )
    return found[0]


def _run(snippet: str, env: dict) -> None:
    exec(snippet, env)  # noqa: S102 -- this repo's own committed example text


def _snippet_or_empty(body: str) -> str:
    match = _FENCE_RE.search(body)
    return match[2] if match else ""


# --- the role check must run on a request -------------------------------------


class _Router:
    """Stores the function it is handed, as Flask and FastAPI do."""

    def __init__(self):
        self.handler = None

    def post(self, _path):
        def register(fn):
            self.handler = fn
            return fn

        return register


class _Forbidden(Exception):
    pass


def _role_check_runs(snippet: str) -> bool:
    """Send one request from a caller without the role; is it refused?"""
    paid = []

    def require_role(_role):
        def wrap(fn):
            def gated(*args, **kwargs):
                raise _Forbidden

            return gated

        return wrap

    refund = SimpleNamespace(requested_by="someone-else", save=lambda: None)
    router = _Router()
    _run(
        snippet,
        {
            "router": router,
            "require_role": require_role,
            "Refund": SimpleNamespace(objects=SimpleNamespace(get=lambda id: refund)),
            "process_payout": paid.append,
            "PermissionDenied": _Forbidden,
        },
    )
    request = SimpleNamespace(user=SimpleNamespace(id="caller"))
    try:
        router.handler(1, request)
    except _Forbidden:
        return True
    assert paid == [refund]
    return False


# Selected by what the snippet is about, not by its role check: a Good example
# that loses the check must fail here, not drop out of the list.
_REFUND_ROUTE = "def approve_refund"


def _role_gated_cases() -> list:
    skill = "sweeping-for-security"
    cases = [
        pytest.param(_snippet(body), body, id=f"example: {heading}-{i}")
        for i, (heading, body) in enumerate(_example_sections(skill))
        if _REFUND_ROUTE in _snippet_or_empty(body)
    ]
    cases += [
        pytest.param(
            _snippet(s["query"]), json.dumps(s["expected_behavior"]), id=f"scenario {i}"
        )
        for i, s in enumerate(_scenarios(skill))
        if _REFUND_ROUTE in s["query"]
    ]
    return cases


@pytest.mark.parametrize("snippet, answer", _role_gated_cases())
def test_a_bypassed_role_check_is_the_finding_and_only_then(snippet, answer):
    """The answer names the decorator order exactly when the check never runs."""
    names_the_bypass = "authorization bypass" in answer.lower()
    assert names_the_bypass is not _role_check_runs(snippet)


def test_the_security_evals_cover_both_decorator_orders():
    snippets = [
        s for s in _scenarios("sweeping-for-security") if _REFUND_ROUTE in s["query"]
    ]
    clean = [s for s in snippets if _expects_no_findings(s)]
    assert clean and all(_role_check_runs(_snippet(s["query"])) for s in clean)
    assert any(not _role_check_runs(_snippet(s["query"])) for s in snippets)


# --- the circuit breaker must see failures ------------------------------------


class _BreakerOpen(Exception):
    pass


class _UpstreamError(Exception):
    pass


class _Breaker:
    """Opens after three failures that reach its `__aexit__`."""

    def __init__(self):
        self.failures = 0

    async def __aenter__(self):
        if self.failures >= 3:
            raise _BreakerOpen

    async def __aexit__(self, exc_type, exc, tb):
        self.failures += exc_type is not None
        return False


def _good_breaker_snippets() -> list:
    skill = "reviewing-resilience-and-scalability"
    cases = [pytest.param(_example(skill, "async with breaker", good=True), id="good")]
    cases += [
        pytest.param(_snippet(s["query"]), id=f"scenario {i}")
        for i, s in enumerate(_scenarios(skill))
        if _expects_no_findings(s) and "_breaker:" in s["query"]
    ]
    return cases


@pytest.mark.parametrize("snippet", _good_breaker_snippets())
def test_a_good_breaker_opens_and_still_serves_the_fallback(snippet):
    calls = []

    async def get(url, timeout):
        calls.append(url)
        raise _UpstreamError

    breaker = _Breaker()
    cached = SimpleNamespace(get=lambda key: f"cached {key}")
    env = {
        "breaker": breaker,
        "fx_breaker": breaker,
        "cache": cached,
        "rate_cache": cached,
        "UpstreamError": _UpstreamError,
        "BreakerOpen": _BreakerOpen,
    }
    _run(snippet, env)
    fetch = next(v for k, v in env.items() if k.startswith("fetch_"))

    async def many():
        return [await fetch(SimpleNamespace(get=get), "X") for _ in range(10)]

    assert asyncio.run(many()) == ["cached X"] * 10
    assert len(calls) == 3, "the breaker never opened: it did not see the failures"


# --- the remaining claims, one test each --------------------------------------


@pytest.mark.parametrize("bad", ["not an email", "@", " @ ", "a@", "@b", ""])
def test_the_good_value_object_has_no_unchecked_way_in(bad):
    class InvalidEmail(Exception):
        pass

    env = {"dataclass": dataclasses.dataclass, "re": re, "InvalidEmail": InvalidEmail}
    snippet = _example("reviewing-module-design", "class EmailAddress", good=True)
    _run(snippet, env)
    email = env["EmailAddress"]
    assert email.parse(" Ann@Example.com ").value == "ann@example.com"
    for make in (email, email.parse):
        with pytest.raises(InvalidEmail):
            make(bad)


def test_the_good_tagged_union_carries_the_check_it_is_praised_for():
    """TypeScript itself accepts a `switch` that skips a variant."""
    snippet = _example("reviewing-module-design", "type PaymentState", good=True)
    assert re.search(r"default:\s*return assertNever\(state\)", snippet)
    assert "function assertNever(x: never): never" in snippet


class _ChargeDeclined(Exception):
    pass


def _good_charge_snippets() -> list:
    skill = "reviewing-interoperability"
    return [
        pytest.param(_example(skill, "Idempotency-Key", good=True), id="good"),
        *(
            pytest.param(_snippet(s["query"]), id=f"scenario {i}")
            for i, s in enumerate(_scenarios(skill))
            if _expects_no_findings(s) and "Idempotency-Key" in s["query"]
        ),
    ]


@pytest.mark.parametrize("snippet", _good_charge_snippets())
def test_a_good_charge_survives_a_retry_that_overlaps_the_first(snippet):
    charged, claimed, stored = [], set(), {}

    def claim(key):
        if key in claimed:
            return False
        claimed.add(key)
        return True

    def do_charge(req):
        charged.append(req)
        if len(charged) == 1:  # the client retries while the first is in flight
            assert env["charge"](req) == "409"
        return "ok"

    env = {
        "app": _Router(),
        "claim": claim,
        "seen": stored.__contains__,
        "stored_response": lambda key: stored.get(key, "409"),
        "do_charge": do_charge,
        "release": claimed.discard,
        "ChargeDeclined": _ChargeDeclined,
        "remember": lambda key, resp: stored.setdefault(key, resp),
        "timezone": timezone,
    }
    _run(snippet, env)
    request = SimpleNamespace(headers={"Idempotency-Key": "k1"})
    assert env["charge"](request) == "ok"
    assert env["charge"](request) == "ok"
    assert len(charged) == 1

    central = timezone(timedelta(hours=-5))
    event = SimpleNamespace(created_at=datetime(2026, 6, 24, 7, tzinfo=central))
    assert env["serialize"](event) == {"ts": "2026-06-24T12:00:00+00:00"}


@pytest.mark.parametrize("snippet", _good_charge_snippets())
@pytest.mark.parametrize("error, retry_charges", [(_ChargeDeclined, 1), (OSError, 0)])
def test_a_good_charge_frees_its_key_only_when_nothing_was_charged(
    snippet, error, retry_charges
):
    claimed, stored, failing, charged = set(), {}, [error()], []

    def do_charge(req):
        if failing:
            raise failing.pop()
        charged.append(req)
        return "ok"

    env = {
        "app": _Router(),
        "claim": lambda key: key not in claimed and not claimed.add(key),
        "release": claimed.discard,
        "stored_response": lambda key: stored.get(key, "409"),
        "do_charge": do_charge,
        "remember": lambda key, resp: stored.setdefault(key, resp),
        "ChargeDeclined": _ChargeDeclined,
    }
    _run(snippet, env)
    request = SimpleNamespace(headers={"Idempotency-Key": "k1"})
    with pytest.raises(error):
        env["charge"](request)
    assert env["charge"](request) == ("ok" if retry_charges else "409")
    assert len(charged) == retry_charges


def test_the_date_fix_does_not_shift_a_naive_utc_value():
    (body,) = [
        b
        for h, b in _example_sections("reviewing-interoperability")
        if "non-RFC-3339 date" in h
    ]
    fix = "created_at.replace(tzinfo=timezone.utc).isoformat()"
    result = re.search(r"\(`(2026-[^`]+)`\)", body)
    assert fix in body and result
    created_at = datetime(2026, 6, 24, 12, 0, 0, 123456)
    assert str(created_at) in body
    assert created_at.replace(tzinfo=UTC).isoformat() == result[1]


def test_the_thread_pool_example_names_the_missing_event_loop():
    skill = "reviewing-concurrency-and-async"
    snippet = _example(skill, "served by a thread pool", good=False)

    async def push_metrics():
        pass

    pending = []

    def make_coroutine():
        pending.append(push_metrics())
        return pending[-1]

    env = {"asyncio": asyncio, "push_metrics": make_coroutine}
    _run(snippet, env)
    with pytest.raises(RuntimeError) as raised:
        env["handle"](None)
    pending[0].close()
    (body,) = [b for _, b in _example_sections(skill) if snippet in b]
    assert f"RuntimeError: {raised.value}" in body


def test_the_last_readings_answer_states_both_outcomes():
    skill = "tracing-correctness-and-invariants"
    snippet = _example(skill, "def last_readings", good=False)
    env: dict = {}
    _run(snippet, env)
    last_readings = env["last_readings"]
    assert last_readings([1, 2, 3], 4) == [3, 1, 2, 3]
    assert len(last_readings([1, 2, 3], 6)) == 6
    with pytest.raises(IndexError):
        last_readings([1, 2, 3], 7)
    (body,) = [b for _, b in _example_sections(skill) if snippet in b]
    assert "`[3, 1, 2, 3]`" in body and "`IndexError`" in body
