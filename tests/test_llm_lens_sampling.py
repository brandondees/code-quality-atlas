# SPDX-License-Identifier: MIT
# tests/test_llm_lens_sampling.py
"""The LLM lens may ask for a `temperature` only where the model takes one (#1502).

The lens told authors to set `temperature=0` on every classification call. Newer
Claude models and API versions answer a request that does so with a 400 error,
so the lens reported a defect in correct code and its fix broke the call. These
tests hold the examples, the evals and the checklist to the model condition.
"""

import json
import re
from pathlib import Path

LENS = Path(__file__).resolve().parent.parent / "skills" / "reviewing-llm-integration"

# Per Anthropic's API docs, for the models this lens's snippets name: does the
# model accept a non-default `temperature` (on an API version that still has the
# parameter)? A snippet that names another Claude model needs a row here.
_ACCEPTS_TEMPERATURE = {
    "claude-sonnet-4-6": True,
    "claude-haiku-4-5-20251001": True,
    "claude-sonnet-5": False,
}


def _scenarios() -> list[dict]:
    text = (LENS / "evals" / "eval.json").read_text(encoding="utf-8")
    return json.loads(text)["scenarios"]


def _models(text: str) -> set[str]:
    return set(re.findall(r'"(claude-[a-z0-9-]+)"', text))


def _sends_temperature(text: str) -> bool:
    return bool(re.search(r"\btemperature=", text))


def _is_clean(scenario: dict) -> bool:
    return scenario["expected_behavior"][0] == "Reports no findings"


def test_no_model_answer_accepts_a_temperature_the_model_rejects():
    clean = [s["query"] for s in _scenarios() if _is_clean(s)]
    examples = (LENS / "examples.md").read_text(encoding="utf-8")
    clean += re.findall(r"(?s)^## Good.*?```\w+\n(.*?)```", examples, re.MULTILINE)
    sending = [text for text in clean if _sends_temperature(text)]
    assert sending
    for text in sending:
        assert all(_ACCEPTS_TEMPERATURE[m] for m in _models(text)), text


def test_the_evals_cover_a_model_that_rejects_temperature():
    """Leaving it out is clean; sending it is the finding."""
    outcomes = {
        _sends_temperature(s["query"]): _is_clean(s)
        for s in _scenarios()
        if any(not _ACCEPTS_TEMPERATURE[m] for m in _models(s["query"]))
    }
    assert outcomes == {False: True, True: False}


def test_every_text_that_asks_for_a_temperature_states_the_condition():
    asks = [
        f"{s['query']}\n{s['expected_behavior']}"
        for s in _scenarios()
        if re.search(r"(?i)zero temperature|Recommends passing temp", str(s))
    ]
    asks.append((LENS / "examples.md").read_text(encoding="utf-8"))
    heuristics = (LENS / "reference" / "heuristics.md").read_text(encoding="utf-8")
    asks += [line for line in heuristics.splitlines() if "`temperature`" in line]
    assert len(asks) > 3
    for text in asks:
        assert re.search(r"\baccepts?\b", text), text
