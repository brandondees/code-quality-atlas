# SPDX-License-Identifier: MIT
"""Shadow ordering of the mutant sweep by a decision model (D1245).

The sweep runs the heuristic's capped specs (`bridge.sweep_specs`, cap
`SWEEP_CAP`) in the heuristic's order. A Dec 12 eval showed that a fast
decision model (TypeSafe Jev, through OpenRouter's decisions endpoint)
ranks the parity key's surviving mutants far higher than the heuristic does,
so the sweep could run half the specs and keep them. This module measures
that on real reviews before anything is cut: while the background sweep runs
every spec as before, each spec is scored on a thread of its own ("worth
running early?"); when the sweep's verdicts are in, just before they are
handed to the lenses (while the review span is still open), the review
span records how many surviving mutants
the model's top `keep` would have kept against the heuristic's own top
`keep`. Nothing it computes reaches a lens, the sweep, or the draft.

Off unless `ATLAS_SWEEP_ORDER_MODEL` names a model. `ATLAS_SWEEP_ORDER_PROVIDER`
is the single provider slug pinned for it (default: the model's author,
`typesafe` for `typesafe/...`), `ATLAS_SWEEP_ORDER_KEEP` the cut it is
measured at (default 12). Calls go through the operator's OpenRouter key
only, with zero data retention required, and stop once the shadow's own
spend ceiling is reached.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal

from atlas_reviewer.bridge import SweepSpec, SweepVerdict, _splice
from atlas_reviewer.budget import valid_cost
from atlas_reviewer.ports import BoundaryError

MODEL_ENV = "ATLAS_SWEEP_ORDER_MODEL"
PROVIDER_ENV = "ATLAS_SWEEP_ORDER_PROVIDER"
KEEP_ENV = "ATLAS_SWEEP_ORDER_KEEP"
DEFAULT_KEEP = 12

# Each call's state is capped, so with the prompt price cap the worst case
# per review is bounded: 24 specs x ~16K tokens x $0.10/M = $0.04, under
# the shadow's own ceiling. Jev's list price is $0.042/M (Dec 12).
STATE_CHARS = 16_000
MAX_PROMPT_PER_MILLION = Decimal("0.10")
SHADOW_CEILING_USD = Decimal("0.05")
WORKERS = 8
# How long the recorder waits for scores the sweep outran. It waits before
# the sweep releases its verdicts (so the review span is still open), so
# this bounds the delay the shadow can add to the sweep lenses. Scoring 24
# specs took about 1 s in the Dec 12 eval; sweeps take minutes.
SCORE_WAIT_S = 5.0

INSTRUCTIONS = (
    "A mutation tester will apply the mutation below and run the tests. Is "
    "this mutant worth running early: does it break behavior this pull "
    "request introduces or relies on, in a way that a missing or weak test "
    "would let slip through unnoticed?"
)

_FILE_DIFF = re.compile(r"(?ms)^diff --git a/(\S+) .*?(?=^diff --git |\Z)")


@dataclass(frozen=True)
class OrderConfig:
    model: str
    provider: str
    keep: int


def order_config(env: Mapping[str, str]) -> OrderConfig | None:
    """The shadow's settings, or None when it is off. A malformed value
    raises `ValueError`, which the caller reports and treats as off."""
    model = env.get(MODEL_ENV, "").strip()
    if not model:
        return None
    if "/" not in model:
        raise ValueError(f"{MODEL_ENV} must be an author/slug model id")
    provider = env.get(PROVIDER_ENV, "").strip() or model.split("/", 1)[0]
    raw_keep = env.get(KEEP_ENV, "").strip() or str(DEFAULT_KEEP)
    if not (raw_keep.isascii() and raw_keep.isdigit()) or int(raw_keep) < 1:
        raise ValueError(f"{KEEP_ENV} must be a positive whole number")
    return OrderConfig(model, provider, int(raw_keep))


def spec_state(spec: SweepSpec, contents: Mapping[str, bytes], diff: str) -> str:
    """What the decision model reads for one spec: the mutated line before
    and after, the source around it, and that file's part of the diff,
    capped at `STATE_CHARS`."""
    raw = contents.get(spec.path, b"")
    lines = raw.decode("utf-8", "replace").splitlines()
    low = max(0, spec.line - 4)
    around = "\n".join(
        f"{n + 1}: {lines[n]}" for n in range(low, min(len(lines), spec.line + 3))
    )
    spliced = _splice(raw, spec.line, spec.operator, spec.operand)
    before, after = (spliced[1].strip(), spliced[2].strip()) if spliced else ("", "")
    file_diff = next(
        (m.group(0) for m in _FILE_DIFF.finditer(diff) if m.group(1) == spec.path),
        "(this file is not in the diff; the changed code calls it)",
    )
    text = (
        f"File: {spec.path} line {spec.line}\nOperator: {spec.operator}\n"
        f"Original: {before}\nMutated: {after}\nSource around the line:\n"
        f"{around}\n\nThe pull request's diff for this file:\n{file_diff}"
    )
    return text[:STATE_CHARS]


@dataclass(frozen=True)
class Scored:
    """One spec's score, or None when the model did not answer it."""

    probability: float | None
    cost: Decimal


Decide = Callable[[str], tuple[float, Decimal]]


def score_specs(
    specs: Sequence[SweepSpec],
    contents: Mapping[str, bytes],
    diff: str,
    decide: Decide,
    *,
    ceiling: Decimal = SHADOW_CEILING_USD,
    workers: int = WORKERS,
) -> tuple[Scored, ...]:
    """Score every spec, up to `workers` at a time. A failed call leaves
    that spec unscored. Each call checks the spend so far before it is
    sent, and once that reaches `ceiling` the remaining specs are left
    unscored: the total can pass the ceiling only by the calls already in
    flight (at most `workers - 1`, each a fraction of a cent)."""
    spent = [Decimal(0)]
    lock = threading.Lock()

    def one(index: int) -> Scored:
        with lock:
            if spent[0] >= ceiling:
                return Scored(None, Decimal(0))
        try:
            probability, cost = decide(spec_state(specs[index], contents, diff))
        except BoundaryError as exc:
            # An unusable answer can still have been billed: its reported
            # cost counts toward the ceiling and the recorded spend.
            billed = exc.reported_cost
            if not valid_cost(billed):
                return Scored(None, Decimal(0))
            with lock:
                spent[0] += billed
            return Scored(None, billed)
        with lock:
            spent[0] += cost
        return Scored(probability, cost)

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(specs)))) as pool:
        return tuple(pool.map(one, range(len(specs))))


def model_order(scores: Sequence[Scored]) -> tuple[int, ...]:
    """Spec indexes by descending score, ties and unscored specs in the
    heuristic's own order (unscored last)."""
    return tuple(
        sorted(
            range(len(scores)),
            key=lambda i: (
                scores[i].probability is None,
                -(scores[i].probability or 0.0),
                i,
            ),
        )
    )


def shadow_fields(
    specs: Sequence[SweepSpec],
    verdicts: Sequence[SweepVerdict],
    scores: Sequence[Scored],
    config: OrderConfig,
    elapsed_s: float,
) -> dict[str, str | int | float]:
    """The review-span attributes the shadow records: how many specs were
    swept and scored, how many survived, and how many of those survivors
    the model's top `keep` and the heuristic's top `keep` each hold."""
    order = model_order(scores)
    survived = {
        i
        for i, spec in enumerate(specs)
        for verdict in verdicts
        if verdict.spec == spec and verdict.outcome == "survived"
    }
    model_top = set(order[: config.keep])
    heuristic_top = set(range(min(config.keep, len(specs))))
    return {
        "atlas.sweep_order.model": config.model,
        "atlas.sweep_order.keep": config.keep,
        "atlas.sweep_order.specs": len(specs),
        "atlas.sweep_order.scored": sum(s.probability is not None for s in scores),
        "atlas.sweep_order.survived": len(survived),
        "atlas.sweep_order.survived_in_model_top": len(survived & model_top),
        "atlas.sweep_order.survived_in_heuristic_top": len(survived & heuristic_top),
        "atlas.sweep_order.order": ",".join(str(i) for i in order),
        "atlas.sweep_order.cost_usd": str(sum((s.cost for s in scores), Decimal(0))),
        "atlas.sweep_order.latency_s": round(elapsed_s, 3),
    }


def start_scoring(
    order: tuple[OrderConfig, Decide] | None,
    specs: Sequence[SweepSpec],
    contents: Mapping[str, bytes],
    diff: str,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> Future[tuple[tuple[Scored, ...], float]] | None:
    """Start scoring `specs` on a thread of its own, alongside the sweep,
    so the scores are ready by the time the verdicts are. Returns the
    scores and the seconds they took, or None when the shadow is off."""
    if order is None or not specs:
        return None
    decide = order[1]

    def timed() -> tuple[tuple[Scored, ...], float]:
        started = clock()
        scores = score_specs(specs, contents, diff, decide)
        return scores, clock() - started

    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sweep-order")
    try:
        return pool.submit(timed)
    finally:
        pool.shutdown(wait=False)
