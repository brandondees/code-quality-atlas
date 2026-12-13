# SPDX-License-Identifier: MIT
"""Token and finish facts for the model call that just returned, and the
harness-injected turn that call answers; the settled-call record the
eval run's usage sink reports, and the sink itself.

`tool_model._turn` records the facts. The span wrapper reads them. A
scripted model records nothing, and the span then omits the token
attributes. The facts live in a context variable so the loop's `LensModel`
return type stays `ModelTurn`. The nudge label, the timeout-retry count
and the failed-call retry count are the same mechanism on the request
side: `lens_loop` names the injected turn, or counts which retry the next
call is, before building or resending the request, and the span wrapper
consumes them, so a trace shows which completion answered a nudge,
followed a timeout retry, or is a failed call's resend (D49) without
exporting bodies. Both are per-context state:
`reset_events` clears them, which `run_attempt` does at every attempt start
so a follow-up that never ran cannot stain the next attempt's span.

The usage sink is the eval run's (`eval-run --usage-log`): installed per
context for one review, it collects every settled model call -- the lens
loop's and the controller calls' -- as `ServedCall` records, with the
facts the span wrapper hands back. No sink is the production default.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from atlas_reviewer.lens_loop import ReasoningEffort

_FACTS: ContextVar[CallFacts | None] = ContextVar("atlas_call_facts", default=None)
_NUDGE: ContextVar[str] = ContextVar("atlas_nudge", default="")
_PAGE_MASK: ContextVar[str] = ContextVar("atlas_page_mask", default="")
_RETRIES: ContextVar[int] = ContextVar("atlas_timeout_retries", default=0)
_CALL_RETRIES: ContextVar[int] = ContextVar("atlas_call_retries", default=0)
_CACHE_WAIT: ContextVar[float] = ContextVar("atlas_cache_warm_wait", default=0.0)
# The span wrapper is the only consumer of the facts on the production
# path. An eval run that logs each settled model call installs a usage
# sink here for its review's lifetime: the wrapper then hands the
# consumed facts back for the settle sites' own `report_call` to take,
# and every settle site -- the lens loop's and the controller calls' --
# reports through the same sink.
_SINK: ContextVar[Callable[[ServedCall], None] | None] = ContextVar(
    "atlas_usage_sink", default=None
)


@dataclass(frozen=True)
class CallFacts:
    model: str = ""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    finish_reason: str | None = None
    limit_stop: str | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    provider: str = ""
    provider_endpoint: str = ""
    reasoning_hint: int | None = None
    reasoning_effort: ReasoningEffort | None = None


@dataclass(frozen=True)
class ServedCall:
    """One settled model call, as the settle that booked it reports it.

    `cost_usd` is the amount the call's settle committed to the review's
    own accounting -- the reported cost when the response priced, the
    reservation when it was served but priced nothing, $0 when the
    provider refused or nothing was served -- so every call's lines sum
    to the run's committed spend. `held_usd` is the reservation a
    written-but-unanswered request keeps (D58 item 5, D93): booked as a
    hold, not a committed cost. `facts` are the served response's own
    token and provider facts (`CallFacts`), None when the call never
    reached the adapter's usage read. `lens` names the lens that made
    the call, or the controller call's own label (`merge`, `carry`,
    `decision`) for one outside the lens loop; `attempt` is the lens
    attempt's number, 0 on a controller call."""

    lens: str
    attempt: int
    seconds: float
    cost_usd: Decimal
    held_usd: Decimal | None
    facts: CallFacts | None


def note_call(facts: CallFacts) -> None:
    _FACTS.set(facts)


def take_call() -> CallFacts | None:
    facts = _FACTS.get()
    _FACTS.set(None)
    return facts


def note_usage_sink(sink: Callable[[ServedCall], None]) -> None:
    """Install the eval run's per-call usage sink for this context. The
    span wrapper then hands each served call's facts back after it has
    recorded the span, and every settle site -- the lens loop's and the
    controller calls' -- reports the call it settled to the sink, so a
    run's log carries every model call the run's own accounting booked.
    Production installs none: the facts die with the span, and a later
    call cannot inherit an earlier one's."""
    _SINK.set(sink)


def clear_usage_sink() -> None:
    """Remove the usage sink. The command that installed it calls this
    when its review returns, so a sink set for one invocation cannot
    outlive it."""
    _SINK.set(None)


def usage_sink() -> Callable[[ServedCall], None] | None:
    """The installed usage sink, or None on the production path."""
    return _SINK.get()


def report_call(
    lens: str,
    attempt: int,
    seconds: float,
    cost_usd: Decimal,
    held_usd: Decimal | None = None,
) -> None:
    """Report one settled model call to the installed usage sink, with
    the served response's facts (`take_call`). Nothing is reported, and
    the facts are left alone, when no sink is installed."""
    sink = _SINK.get()
    if sink is None:
        return
    sink(ServedCall(lens, attempt, seconds, cost_usd, held_usd, take_call()))


def note_nudge(label: str) -> None:
    """Name the harness-injected turn the next model call answers: one of
    `unread-files`, `no-progress`, `duplicate-calls`, `quote-repair`,
    `session-limit`, and the limits' reserve (issue #906): `turn-cap`,
    `lens-clock`, `review-clock`, `reservation`; `zero-call`, the one
    turn a final reply from a call-less attempt earns (D1028); and
    `second-look`, the turn an accepted answer earns when the operator
    turns it on (D1252)."""
    _NUDGE.set(label)


def take_nudge() -> str:
    label = _NUDGE.get()
    _NUDGE.set("")
    return label


def note_page_mask(note: str) -> None:
    """Record that the next model call's request had read diff pages
    replaced by a controller note (D1085): how many and how many bytes,
    controller text."""
    _PAGE_MASK.set(note)


def take_page_mask() -> str:
    note = _PAGE_MASK.get()
    _PAGE_MASK.set("")
    return note


def note_timeout_retry() -> None:
    """Count one timeout retry the next model call follows (review M2)."""
    _RETRIES.set(_RETRIES.get() + 1)


def take_timeout_retries() -> int:
    retries = _RETRIES.get()
    _RETRIES.set(0)
    return retries


def note_call_retry(attempt: int) -> None:
    """Name the failed-call retry the next model call is (D49): `attempt`
    is which resend this is, 1 for the first. The span carries it, the
    lens outcome does not (D49 keeps the outcome silent about a retry
    that succeeded)."""
    _CALL_RETRIES.set(attempt)


def take_call_retries() -> int:
    retries = _CALL_RETRIES.get()
    _CALL_RETRIES.set(0)
    return retries


def note_cache_wait(seconds: float) -> None:
    """Time the just-ended wait for the review's first prompt-cache write
    (speed item 4): the first model call that follows carries the seconds
    on its span, the measurement the decision record reads. Zero waits
    are never noted -- the writer waits for nothing."""
    _CACHE_WAIT.set(seconds)


def take_cache_wait() -> float:
    seconds = _CACHE_WAIT.get()
    _CACHE_WAIT.set(0.0)
    return seconds


def reset_events() -> None:
    """Clear the per-context markers. `run_attempt` calls this at every
    attempt start: a follow-up turn that was queued but never ran must not
    stain the next attempt's spans (review Minor 5), and a call whose
    facts were never consumed by a span must not finish the next one's."""
    _NUDGE.set("")
    _PAGE_MASK.set("")
    _RETRIES.set(0)
    _CALL_RETRIES.set(0)
    _CACHE_WAIT.set(0.0)
    _FACTS.set(None)
