# SPDX-License-Identifier: MIT
"""OpenTelemetry spans for one agentic review, in OpenInference's shape.

Export is off unless ``ATLAS_OTEL_ENDPOINT`` is set. The endpoint is the
OTLP HTTP base (``https://host:6006``) or the traces URL
(``https://host:6006/v1/traces``). Loopback may use
``http://127.0.0.1:6006``. The installed
``opentelemetry-exporter-otlp-proto-http`` 1.45.2 treats the ``endpoint``
argument as the full traces URL and does not append ``/v1/traces``, so
this module appends that path when the URL has none.
``ATLAS_OTEL_HEADERS`` is ``name=value`` pairs separated by commas, the
same shape as ``OTEL_EXPORTER_OTLP_HEADERS``, so each value is
percent-decoded (``Bearer%20abc``). It is handed to the
exporter and is not stored on the trace object. Prompt and completion
bodies are span attributes only when ``ATLAS_OTEL_EXPORT_BODIES`` is
``1``. Every string attribute goes through ``scrub`` first.

The existing JSONL telemetry is a separate sink and is not changed here.

Attribute names are the OpenInference semantic conventions
(https://arize-ai.github.io/openinference/spec/semantic_conventions.html):
``openinference.span.kind``, ``session.id``, ``metadata``, ``agent.name``,
``llm.model_name``, ``llm.token_count.*``, ``llm.token_count.prompt_details.cache_read``,
``llm.token_count.prompt_details.cache_write``, ``llm.provider``,
``llm.cost.total``, ``llm.finish_reason``, ``input.value``, ``output.value``,
``input.mime_type``, ``output.mime_type``, ``tool.name``, ``tool.parameters``. ``atlas.*`` attributes are this
service's own, including ``atlas.provider_endpoint``, ``atlas.cost_usd``,
``atlas.reservation_usd``, ``atlas.zdr_required``, and
``atlas.cache_control``. The lens span carries the lens's totals over its
calls' reported cache counts -- ``atlas.cache_read_tokens`` and
``atlas.cache_write_tokens`` -- so a query reads one lens's prompt-cache
behavior from its own span (speed item 4). ``TelemetrySpanSink`` mirrors
the runner's telemetry events into spans of their own -- ``atlas.phase``
names the lifecycle phase a step belongs to, ``atlas.lens`` the lens
whose runner recorded it, and ``atlas.<field>`` carries the event's own
fields -- so a Phoenix trace shows where the time before a lens's first
model call goes.
"""

from __future__ import annotations

import atexit
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar, Token, copy_context
from dataclasses import dataclass
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit, urlunsplit

from opentelemetry import trace as otel_trace
from opentelemetry.trace import Status, StatusCode, Tracer

if TYPE_CHECKING:
    # The SDK is imported inside `trace_from_env` and `memory_trace`, so a
    # process that never exports does not pay for it at import time.
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

from atlas_reviewer.attestation import Cause
from atlas_reviewer.bridge import Bridge, BridgeResult
from atlas_reviewer.bridge import Status as ToolStatus
from atlas_reviewer.call_facts import (
    note_call,
    take_cache_wait,
    take_call,
    take_call_retries,
    take_nudge,
    take_page_mask,
    take_timeout_retries,
    usage_sink,
)
from atlas_reviewer.http import UNSENDABLE
from atlas_reviewer.lens_model import (
    FinalReply,
    LensModel,
    ToolCalls,
    TurnRequest,
    UserText,
)
from atlas_reviewer.ports import controller_detail
from atlas_reviewer.redact import redact
from atlas_reviewer.telemetry import ERROR, Event, FieldValue

ENDPOINT = "ATLAS_OTEL_ENDPOINT"
HEADERS = "ATLAS_OTEL_HEADERS"
BODIES = "ATLAS_OTEL_EXPORT_BODIES"
_TRACES_PATH = "/v1/traces"
_KIND = "openinference.span.kind"
_ARG_CHARS = 240
_ERROR_CHARS = 200
_FLUSH_MS = 1000
# The exporter's own HTTP timeout, not the flush wait. At 1 s, every batch
# export to a busy collector failed and dropped its spans on long reviews
# (the 2026-11-13 trials lost review and lens spans this way).
_EXPORT_TIMEOUT_S = 30.0
_MIN_SECRET = 8
_AMBIENT_HEADERS = (
    "OTEL_EXPORTER_OTLP_HEADERS",
    "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
)
_LIMITS = frozenset(
    {
        Cause.TURN_CAP.value,
        Cause.CALL_CAP.value,
        Cause.BUDGET.value,
        Cause.LENS_CLOCK.value,
        Cause.REVIEW_CLOCK.value,
    }
)

Scrub = Callable[[str], str]
ClockFn = Callable[[], float]
_REVIEW: ContextVar[_Note | None] = ContextVar("atlas_review_span", default=None)
_LENS_TOTALS: ContextVar[_LensTotals | None] = ContextVar(
    "atlas_lens_cache_totals", default=None
)


@dataclass
class _LensTotals:
    """The lens span's running totals over its calls' reported cache
    counts (speed item 4): accumulated by every completion span the lens
    serves, set on the lens span when it closes. None is "never
    reported": a call that reports a zero joins a zero, and the span
    carries the zero, the way the completion spans distinguish a
    reported zero from a count the response never named."""

    reads: int | None = None
    writes: int | None = None


@dataclass(frozen=True)
class ExportPlan:
    """What would be exported. ``headers`` is not part of ``repr``."""

    endpoint: str
    headers: Mapping[str, str]
    bodies: bool

    def __repr__(self) -> str:
        return (
            f"ExportPlan(endpoint={self.endpoint!r}, "
            f"headers_set={bool(self.headers)}, bodies={self.bodies})"
        )


def export_plan(env: Mapping[str, str]) -> ExportPlan | None:
    """None when export is off. A bad endpoint or header raises ValueError
    and the message does not include the header value."""
    endpoint = env.get(ENDPOINT, "").strip()
    if not endpoint:
        return None
    return ExportPlan(
        _traces_url(endpoint),
        _headers(env.get(HEADERS, "")),
        env.get(BODIES, "") == "1",
    )


def _traces_url(endpoint: str) -> str:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("ATLAS_OTEL_ENDPOINT must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ValueError("ATLAS_OTEL_ENDPOINT must not carry a user or password")
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("ATLAS_OTEL_ENDPOINT must use https except for loopback")
    path = parsed.path.rstrip("/")
    if not path:
        path = _TRACES_PATH
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def _headers(raw: str) -> dict[str, str]:
    headers = {name: _decoded(value) for name, value in _raw_headers(raw).items()}
    if any(map(UNSENDABLE.search, headers.values())):
        # Refused here in fixed text: the HTTP client's error prints the value.
        raise ValueError("ATLAS_OTEL_HEADERS has a value that cannot be sent")
    return headers


def _decoded(value: str) -> str:
    """The value as it is sent. The whitespace a `%20` or `%0A` decodes to is
    dropped at both ends, as OTel's own parser does: `requests` refuses a value
    that starts with whitespace, and its error prints the value."""
    return unquote(value).strip()


def _raw_headers(raw: str) -> dict[str, str]:
    """Each header's value as the setting spells it, not yet decoded."""
    headers: dict[str, str] = {}
    if not raw.strip():
        return headers
    for part in raw.split(","):
        if "=" not in part:
            raise ValueError("ATLAS_OTEL_HEADERS has an entry without '='")
        name, value = part.split("=", 1)
        name = name.strip()
        if not name:
            raise ValueError("ATLAS_OTEL_HEADERS has an empty name")
        headers[name] = value.strip()
    return headers


def limit_label(cause_values: tuple[str, ...] | list[str], detail: str) -> str:
    """The configured limit that stopped the lens, or "" when none did."""
    hit = [value for value in sorted(cause_values) if value in _LIMITS]
    if hit:
        return "; ".join(hit)
    if "output-token limit" in detail:
        return "output-token limit"
    if "prompt bound" in detail:
        return "prompt bound"
    return ""


class _Note:
    def __init__(self, span: Any, owner: ReviewTrace) -> None:
        self._span = span
        self._owner = owner

    def set(self, key: str, value: str | float | bool) -> None:
        if self._span is None:
            return
        if isinstance(value, str):
            value = self._owner.scrub(value)
        self._span.set_attribute(key, value)

    def error(self, text: str) -> None:
        if self._span is None:
            return
        self._span.set_status(
            Status(StatusCode.ERROR, self._owner.scrub(text)[:_ERROR_CHARS])
        )

    def trace_id(self) -> str:
        """The span's trace id as 32 hex characters, or "" when unrecorded."""
        if self._span is None:
            return ""
        context = self._span.get_span_context()
        if context is None or not context.trace_id:
            return ""
        return format(context.trace_id, "032x")


class ReviewTrace:
    """One tracer for a review. ``enabled`` is false when nothing is exported
    and no span is recorded."""

    def __init__(
        self,
        tracer: Tracer | None,
        scrub: Scrub,
        bodies: bool,
        provider: TracerProvider | None = None,
        clock: ClockFn = time.perf_counter,
        processor: Any = None,
    ) -> None:
        self._tracer = tracer
        self.scrub = scrub
        self._bodies = bodies
        self._provider = provider
        self._clock = clock
        self._processor = processor

    @classmethod
    def disabled(cls, scrub: Scrub) -> ReviewTrace:
        return cls(None, scrub, False)

    @property
    def enabled(self) -> bool:
        return self._tracer is not None

    @property
    def tracer(self) -> Tracer | None:
        """The raw tracer, for a sink that turns finished events into spans."""
        return self._tracer

    def __repr__(self) -> str:
        return f"ReviewTrace(enabled={self.enabled}, bodies={self._bodies})"

    def shutdown(self) -> None:
        processor = self._processor
        provider = self._provider
        self._processor = None
        self._provider = None
        # BatchSpanProcessor.shutdown() takes no timeout. On SDK 1.45.2 the
        # deadline is on the private BatchProcessor it wraps.
        batch = getattr(processor, "_batch_processor", None)
        if processor is not None and batch is None:
            raise RuntimeError("span processor has no bounded flush")
        if batch is not None:
            # The shutdown's own wait for its export worker is also
            # ``_FLUSH_MS``, so it can return just inside the outer wait
            # with the worker still exporting: a live worker is read as
            # the same failure as a shutdown that outlasts the wait.
            failure = _flush_failure(lambda: batch.shutdown(timeout_millis=_FLUSH_MS))
            worker = getattr(batch, "_worker_thread", None)
            if not failure and worker is not None and worker.is_alive():
                failure = f"did not finish in {_FLUSH_MS / 1000:g} s"
            if failure:
                _warn_flush(failure)
        if provider is not None:
            provider.shutdown()

    def flush(self) -> None:
        """Export queued spans without stopping the provider.

        On SDK 1.45.2 ``force_flush`` ignores its timeout argument, so the
        wait is bounded here: the flush runs on its own thread and this
        call joins it for ``_FLUSH_MS``. An export still in flight against
        a slow collector keeps running in the background instead of
        blocking the review's exit.

        A flush that returns ``False``, raises, or is still running when
        the wait ends writes one line to stderr (issue #670). Nothing is
        written when it returns anything else, and nothing is returned
        to the caller either way. On SDK 1.45.2 the batch processor
        returns ``False`` only when it is already shut down, and logs an
        exporter's exception itself and returns ``True``, so this line
        does not report a batch the collector refused. ``shutdown``
        writes the same line when its last export raises or is still
        running when the wait ends."""
        processor = self._processor
        if processor is not None and hasattr(processor, "force_flush"):
            failure = _flush_failure(processor.force_flush)
            if failure:
                _warn_flush(failure)

    def with_scrub(self, scrub: Scrub, *, bodies: bool | None = None) -> ReviewTrace:
        """A view with this scrubber. It does not own the provider, so
        shutting the view down does not flush or stop export.

        ``bodies`` is this caller's setting. The shared provider keeps
        whichever value it was built with, and that value is not reused.
        """
        return ReviewTrace(
            self._tracer,
            scrub,
            self._bodies if bodies is None else bodies,
            None,
            self._clock,
        )

    @contextmanager
    def review(self, repo: str, pr: int, head_sha: str) -> Iterator[_Note]:
        with self._span(
            "review",
            {
                _KIND: "CHAIN",
                "session.id": f"{repo}#{pr}@{head_sha}",
                "metadata": json.dumps(
                    {"repo": repo, "pr": pr, "head_sha": head_sha},
                    separators=(",", ":"),
                ),
                "atlas.repo": repo,
                "atlas.pr": pr,
                "atlas.head_sha": head_sha,
            },
        ) as note:
            yield note

    @contextmanager
    def lens(self, name: str) -> Iterator[_Note]:
        with self._span("lens", {_KIND: "AGENT", "agent.name": name}) as note:
            totals = _LensTotals()
            token = _LENS_TOTALS.set(totals)
            try:
                yield note
            finally:
                _LENS_TOTALS.reset(token)
                if totals.reads is not None:
                    note.set("atlas.cache_read_tokens", totals.reads)
                if totals.writes is not None:
                    note.set("atlas.cache_write_tokens", totals.writes)

    @contextmanager
    def controller_completion(self, call: str, model_name: str) -> Iterator[_Note]:
        """A `completion` span for a model call that does not go through
        a wrapped `LensModel` -- the lens picker's, which the provider
        makes directly. The review's count of model calls includes that
        call, so without this span the trace held one LLM span fewer
        than the review reported. `call` names which call it is. The
        caller sets the cost; no token facts are recorded on this path."""
        start = self._clock()
        with self._span("completion", {}) as note:
            note.set(_KIND, "LLM")
            note.set("atlas.call", call)
            note.set("llm.model_name", model_name)
            try:
                yield note
            except Exception as exc:
                _caught(note, exc)
                raise
            finally:
                note.set("atlas.latency_s", self._clock() - start)

    def wrap_model(self, model: LensModel) -> LensModel:
        if self._tracer is None:
            return model
        return _TracedModel(model, self)

    def wrap_bridge(self, bridge: Bridge) -> Bridge:
        if self._tracer is None:
            return bridge
        return _TracedBridge(bridge, self)  # type: ignore[return-value]

    @contextmanager
    def _span(
        self, name: str, attributes: Mapping[str, str | float]
    ) -> Iterator[_Note]:
        if self._tracer is None:
            note = _Note(None, self)
            token = _mark_review(name, note)
            try:
                yield note
            finally:
                _unmark_review(token)
            return
        # record_exception=False: OTel's exception event would carry the
        # message and stacktrace as raw attributes that skip scrub and
        # redact. Errors reach a span through `_Note.error`, which scrubs
        # the text and caps it at _ERROR_CHARS.
        with self._tracer.start_as_current_span(
            name, record_exception=False, set_status_on_exception=False
        ) as span:
            note = _Note(span, self)
            for key, value in attributes.items():
                note.set(key, value)
            token = _mark_review(name, note)
            try:
                yield note
            except Exception as exc:
                note.error(str(exc))
                raise
            finally:
                _unmark_review(token)


def current_review() -> _Note | None:
    """The open review span, when the caller already entered ``trace.review``."""
    return _REVIEW.get()


def _mark_review(name: str, note: _Note) -> Token[_Note | None] | None:
    if name != "review":
        return None
    return _REVIEW.set(note)


def _unmark_review(token: Token[_Note | None] | None) -> None:
    if token is not None:
        _REVIEW.reset(token)


def trace_from_env(env: Mapping[str, str], scrub: Scrub) -> ReviewTrace:
    """A disabled trace when ``ATLAS_OTEL_ENDPOINT`` is unset. An ambient
    ``OTEL_EXPORTER_OTLP_ENDPOINT`` does not turn export on."""
    plan = export_plan(env)
    if plan is None:
        return ReviewTrace.disabled(_and_headers(scrub, env))
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
        OTLPSpanExporter,
    )
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    # The HTTP exporter merges these process-wide variables in its
    # constructor. cli.main builds this exporter on the main thread,
    # before the command handler runs, so the clear is not inside a lens.
    saved = {
        name: os.environ.pop(name) for name in _AMBIENT_HEADERS if name in os.environ
    }
    try:
        exporter = OTLPSpanExporter(
            endpoint=plan.endpoint,
            headers=dict(plan.headers),
            timeout=_EXPORT_TIMEOUT_S,
        )
    finally:
        os.environ.update(saved)
    provider = TracerProvider(shutdown_on_exit=False)
    processor = BatchSpanProcessor(exporter)
    provider.add_span_processor(processor)
    return ReviewTrace(
        provider.get_tracer("atlas_reviewer"),
        _and_headers(scrub, env),
        plan.bodies,
        provider,
        processor=processor,
    )


def memory_trace(
    scrub: Scrub, *, bodies: bool = False, clock: ClockFn = time.perf_counter
) -> tuple[ReviewTrace, InMemorySpanExporter]:
    """A trace that keeps finished spans in memory. Tests use this."""
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    exporter = InMemorySpanExporter()
    provider = TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace = ReviewTrace(
        provider.get_tracer("atlas_reviewer"), scrub, bodies, provider, clock
    )
    return trace, exporter


class TelemetrySpanSink:
    """A telemetry mirror that turns every recorded event into an
    OpenInference span, so a Phoenix trace shows where a review's time
    goes -- per lens: the create gate's wait, the Sprite create and its
    retries, the policies, the toolchain and setup phases, the uploads
    and the unpack, the staging, the pre-passes' command runs, the CI
    evidence the fetches recorded, the review body's execs and tools, and
    the teardown. One span per event, named the event's step, timed for
    the duration the event recorded, carrying ``atlas.phase``, the event's
    own fields as ``atlas.<field>`` attributes, and ``atlas.lens`` naming
    the lens the span is about: the lens span's own ``agent.name`` when
    the event was recorded under one, else the event's own ``lens`` field
    -- the review-level records, the delta review's ``lens decision``
    events, run under no lens span. A failed event is an errored span. A
    ``tool``-phase event is a TOOL span, every other a CHAIN, and an
    ``endpoint`` field value's userinfo is dropped before it is set.

    The events arrive already scrubbed -- ``Telemetry.record`` cleans every
    field before any sink sees it -- and this sink scrubs again, because a
    span value's redaction is the rule every surface the trace shows runs.
    The span's timestamps are wall clock at emit minus the recorded
    duration: the mirror is called as the step ends, so the span lands
    where the step happened, under whatever span was current on the
    emitting thread."""

    def __init__(self, tracer: Tracer | None, scrub: Scrub) -> None:
        self._tracer = tracer
        self._scrub = scrub

    def emit(self, event: Event) -> None:
        if self._tracer is None:
            return
        end = time.time_ns()
        # The step names a span in the trace, and a step label can quote a
        # controller-shaped value -- the setup spec's own file names -- so
        # it is scrubbed like every other string the span carries.
        span = self._tracer.start_span(
            self._scrub(event.step),
            start_time=end - max(int(event.duration_s * 1e9), 0),
        )
        try:
            span.set_attribute(_KIND, "TOOL" if event.phase == "tool" else "CHAIN")
            for key, value in event.fields.items():
                if value is None or key in _RESERVED_FIELDS:
                    continue
                span.set_attribute(f"atlas.{key}", self._field(key, value))
            # The reserved names are reserved: the phase is the event's
            # own, and the lens is the lens span's to give -- under a lens
            # span the context name wins and the field is skipped, while
            # outside one the event's own `lens` field names the span, no
            # context being able to.
            span.set_attribute("atlas.phase", self._scrub(event.phase))
            lens = _current_lens()
            if not lens:
                found = event.fields.get("lens")
                if isinstance(found, str):
                    lens = self._scrub(found)
            if lens:
                span.set_attribute("atlas.lens", lens)
            # The event's own `status` decides: a failed event is an
            # errored span whether or not it carries text (`_history_note`'s
            # acquisition record names its reason in a field), and error
            # text under the default OK status -- the upload fallback's
            # fs/write-unavailable note -- is informational, not a failure.
            # Under ERROR the text is the status's description; under any
            # other status it stays on the span as `atlas.error_note`,
            # scrubbed and cut to the same length, so the note can be read
            # in the trace without the span being errored (issue #1094).
            if event.status == ERROR:
                description = (
                    self._scrub(event.error)[:_ERROR_CHARS] if event.error else ""
                )
                span.set_status(Status(StatusCode.ERROR, description))
            elif event.error:
                span.set_attribute(
                    "atlas.error_note", self._scrub(event.error)[:_ERROR_CHARS]
                )
        finally:
            span.end(end_time=end)

    def _field(self, key: str, value: FieldValue) -> FieldValue:
        """One event field as a span attribute. An ``endpoint`` value is a
        URL the failure evidence built; its userinfo is dropped through the
        last ``@`` before it is set, the same rule the provider endpoint's
        attribute runs."""
        if not isinstance(value, str):
            return value
        text = self._scrub(value)
        return _strip_userinfo(text) if key == "endpoint" else text


def _current_lens() -> str:
    """The lens whose span was current when this event was recorded, read
    off that span's own ``agent.name``; "" when the caller recorded under
    no span, or under one that names no lens."""
    span = otel_trace.get_current_span()
    attributes = getattr(span, "attributes", None)
    if not isinstance(attributes, Mapping):
        return ""
    name = attributes.get("agent.name")
    return name if isinstance(name, str) else ""


# Event field names the sink never passes through: they would collide
# with the span's own ``atlas.phase`` and ``atlas.lens`` attributes, or
# with ``atlas.error_note``, which only a non-error event's own error text
# sets.
_RESERVED_FIELDS = frozenset({"phase", "lens", "error_note"})


class _TracedModel:
    def __init__(self, model: LensModel, owner: ReviewTrace) -> None:
        self._model = model
        self._owner = owner
        self._reservation: Decimal | None = None
        self._bound_note = ""

    @property
    def name(self) -> str:
        return self._model.name

    @property
    def timeout_s(self) -> float | None:
        """The wrapped model's per-request timeout, when it names one, for
        the loop's retry gate. Every production lens model is wrapped, so
        the gate must see the timeout through this wrapper, not around it
        (review round 3, M-a)."""
        return getattr(self._model, "timeout_s", None)

    def prefix_room_tokens(self) -> Any:
        """The wrapped model's input room for the shared diff prefix, when
        it names one (D65). Every production lens model is wrapped, so the
        loop's prefix decision must see the room through this wrapper, not
        around it; a model that does not name one pages."""
        found = getattr(self._model, "prefix_room_tokens", None)
        return found() if callable(found) else None

    def input_tokens_bound(self, request: TurnRequest) -> int | None:
        """The wrapped model's input-token bound for a request, when it
        names one (D1085). Every production lens model is wrapped, so the
        loop's page-mask trigger must see the bound through this wrapper,
        not around it; a model that does not name one is never masked."""
        found = getattr(self._model, "input_tokens_bound", None)
        return found(request) if callable(found) else None

    def worst_case_usd(self, request: TurnRequest) -> Decimal:
        amount = self._model.worst_case_usd(request)
        self._reservation = (
            amount if isinstance(amount, Decimal) and amount.is_finite() else None
        )
        self._bound_note = getattr(self._model, "bound_note", "")
        return amount

    def output_tokens_within(self, request: TurnRequest, budget_usd: Decimal) -> int:
        """The wrapped model's fit answer (D50). Every production lens
        model is wrapped, so a reservation-short call's fit must see it
        through this wrapper, not around it (round-1 review of #740):
        without the forward, the fit dies in an `AttributeError` exactly
        when D50 exists to act."""
        return self._model.output_tokens_within(request, budget_usd)

    def turn(self, request: TurnRequest) -> Any:
        tracer = self._owner._tracer
        assert tracer is not None
        start = self._owner._clock()
        reply: Any = None
        caught: Exception | None = None
        with tracer.start_as_current_span(
            "completion", record_exception=False, set_status_on_exception=False
        ) as span:
            note = _Note(span, self._owner)
            note.set(_KIND, "LLM")
            try:
                reply = self._model.turn(request)
            except Exception as exc:
                caught = exc
                raise
            finally:
                reservation = self._reservation
                bound_note = self._bound_note
                nudge = take_nudge()
                page_mask = take_page_mask()
                if page_mask:
                    # The request this completion answered had read diff
                    # pages replaced by a controller note (D1085).
                    note.set("atlas.page_mask", page_mask)
                retries = take_timeout_retries()
                call_retries = take_call_retries()
                self._reservation = None
                self._bound_note = ""
                facts = take_call()
                cache_wait = take_cache_wait()
                _model_attributes(
                    note, self._model, request, reply, facts,
                    self._owner._clock() - start, caught, self._owner._bodies,
                    reservation, bound_note, nudge, retries, call_retries,
                    cache_wait,
                )  # fmt: skip
                _join_cache_totals(facts)
                if usage_sink() is not None and facts is not None:
                    # The span has read the facts; the eval run's usage
                    # sink takes them from its settle sites (call_facts'
                    # report_call). No sink is the production default, so
                    # the facts still die with the span and a later call
                    # cannot inherit them.
                    note_call(facts)
        return reply


def _join_cache_totals(facts: Any) -> None:
    """The served response's reported cache counts join the lens span's
    totals, so a query reads one lens's cache reads and writes from its
    own span instead of summing its completion spans (speed item 4). A
    call with no facts -- a scripted model -- joins nothing, and a count
    the response never named joins nothing even when the call priced:
    None is "never reported", a reported zero is a zero."""
    lens = _LENS_TOTALS.get()
    if lens is None or facts is None:
        return
    if facts.cache_read_tokens is not None:
        lens.reads = (lens.reads or 0) + facts.cache_read_tokens
    if facts.cache_write_tokens is not None:
        lens.writes = (lens.writes or 0) + facts.cache_write_tokens


def _retry_attributes(
    note: _Note, nudge: str, timeout_retries: int, call_retries: int
) -> None:
    """The request-side markers the loop set before this call: the
    harness-injected turn the completion answers, and which retry it is.
    Split from `_model_attributes` so each stays under the complexity
    gate."""
    if nudge:
        # The harness-injected turn this completion answers: one of
        # `unread-files`, `no-progress`, `duplicate-calls`,
        # `quote-repair`, `session-limit`, and the limits' reserve
        # (issue #906): `turn-cap`, `lens-clock`, `review-clock`,
        # `reservation`; and `zero-call`, the one turn a final reply
        # from a call-less attempt earns (D1028).
        note.set("atlas.nudge", nudge)
    if timeout_retries:
        # This completion follows a timed-out request's one retry (review
        # M2): the retry is its own reserved, counted call.
        note.set("atlas.timeout_retry", timeout_retries)
    if call_retries:
        # This completion is a failed model call's resend (D49): the
        # attempt count, 1 for the first. The outcome stays silent about a
        # retry that succeeded (D49), so the span is where it shows.
        note.set("atlas.call_retry", call_retries)


def _routing_attributes(note: _Note, model: LensModel) -> None:
    """Record whether this run required ZDR and sent `cache_control`.

    Only a `(bool, bool)` from `routing` is written. Anything else is
    ignored, the same way an unreadable model field is ignored.
    """
    routing = getattr(model, "routing", None)
    if not callable(routing):
        return
    found = routing()
    if (
        not isinstance(found, tuple)
        or len(found) != 2
        or not isinstance(found[0], bool)
        or not isinstance(found[1], bool)
    ):
        return
    note.set("atlas.zdr_required", found[0])
    note.set("atlas.cache_control", found[1])
    diagnose = getattr(model, "diagnosis", None)
    if not callable(diagnose):
        return
    facts = diagnose()
    if not isinstance(facts, Mapping):
        return
    for key, value in facts.items():
        if isinstance(key, str) and key.startswith("atlas.") and isinstance(value, str):
            note.set(key, value)


def _model_attributes(
    note: _Note,
    model: LensModel,
    request: TurnRequest,
    reply: Any,
    facts: Any,
    latency_s: float,
    caught: Exception | None,
    bodies: bool,
    reservation: Decimal | None,
    bound_note: str = "",
    nudge: str = "",
    timeout_retries: int = 0,
    call_retries: int = 0,
    cache_wait_s: float = 0.0,
) -> None:
    model_name = model.name
    if facts is not None and facts.model:
        model_name = facts.model
    note.set("llm.model_name", model_name)
    note.set("atlas.latency_s", latency_s)
    _routing_attributes(note, model)
    if bound_note:
        # How the input-token bound this call was priced against was
        # computed: from the last response's reported usage plus an
        # estimate, or from bytes. A wrong estimate is visible here.
        note.set("atlas.input_bound", bound_note)
    _retry_attributes(note, nudge, timeout_retries, call_retries)
    if cache_wait_s:
        # The seconds this first call waited for the review's prompt-cache
        # write to land (speed item 4): the measurement the decision
        # record reads, on the span the waited-for call produced.
        note.set("atlas.cache_warm_wait_s", cache_wait_s)
    if facts is not None:
        _tokens(note, facts)
        if facts.finish_reason:
            note.set("llm.finish_reason", facts.finish_reason)
        if facts.limit_stop:
            note.set("atlas.limit_stop", facts.limit_stop)
        _record_provider(note, facts)
    elif isinstance(reply, FinalReply):
        note.set("llm.finish_reason", "stop")
    elif isinstance(reply, ToolCalls):
        note.set("llm.finish_reason", "tool_calls")
    cost = getattr(reply, "cost_usd", None)
    if isinstance(cost, Decimal) and cost.is_finite():
        note.set("llm.cost.total", float(cost))
        note.set("atlas.cost_usd", format(cost, "f"))
    if reservation is not None:
        note.set("atlas.reservation_usd", format(reservation, "f"))
    _caught(note, caught)
    if not bodies:
        return
    texts = [request.system]
    texts.extend(
        message.text for message in request.messages if isinstance(message, UserText)
    )
    note.set("input.value", "\n".join(texts))
    note.set("input.mime_type", "text/plain")
    if isinstance(reply, FinalReply):
        note.set("output.value", reply.text)
        note.set("output.mime_type", "text/plain")
    elif isinstance(reply, ToolCalls):
        # The label is read off the scrubbed text, the text the span
        # carries: a redaction that runs to the end of the string (an
        # unterminated key block in a tool argument) leaves no JSON.
        calls = note._owner.scrub(_calls_json(reply))
        note.set("output.value", calls)
        note.set("output.mime_type", _json_or_text(calls))


def _caught(note: _Note, caught: Exception | None) -> None:
    if caught is None:
        return
    text = str(caught)
    excerpt = getattr(caught, "body_excerpt", "")
    if isinstance(excerpt, str) and excerpt:
        # The error response's own words about the failure (issue #926),
        # scrubbed by `set` like every span value: debug detail lives on
        # the trace, never in the posted comment.
        note.set("atlas.error_body", excerpt)
        # The limit fallbacks below read controller text only: cut the
        # body excerpt off, so provider wording that names a limit can
        # never mark the span as one.
        text = controller_detail(text)
    if "output-token limit" in text:
        note.set("atlas.limit_stop", "output-token limit")
    elif "prompt bound" in text:
        note.set("atlas.limit_stop", "prompt bound")
    note.error(text)


def _flush_failure(call: Callable[[], Any], timeout_s: float = _FLUSH_MS / 1000) -> str:
    """Run a forced flush on its own thread, wait at most ``timeout_s``
    for it, and say how it failed, or "".

    The SDK's ``force_flush`` ignores its timeout on 1.45.2, so a dead
    collector would otherwise hold the review's exit for one export
    timeout per batch. The thread is a daemon: a flush that outlives the
    wait keeps running and is abandoned.

    The answer is one of three fixed phrases plus, for a raise, the
    exception's type name. The exception's message is not read: it can
    quote a collector URL or header. The raise is caught on the flush
    thread, so the interpreter's thread hook does not print its
    traceback."""
    outcome: list[str] = []

    def run() -> None:
        try:
            result = call()
        except BaseException as exc:  # noqa: BLE001 -- reported by type name; a daemon thread has no caller to re-raise to
            outcome.append(f"raised {type(exc).__name__}")
            return
        outcome.append("returned False" if result is False else "")

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout_s)
    if not outcome:
        return f"did not finish in {timeout_s:g} s"
    return outcome[0]


def _warn_flush(failure: str) -> None:
    """Write the one stderr line for a failed flush. Never raises.

    The callers run under ``shutdown_shared``, which has no telemetry sink, so
    stderr is the place. A missing, closed or broken stderr drops the
    line: a failed write must not turn a clean exit into an error."""
    try:
        sys.stderr.write(f"atlas_reviewer: trace flush {failure}\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001 -- any failed write drops the line (see above)
        return


def _openinference_provider(name: str) -> str | None:
    """A known OpenRouter slug, including a regional ``provider/region``."""
    key = name.strip().lower()
    mapped = _OPENINFERENCE_PROVIDER.get(key)
    if mapped:
        return mapped
    provider, separator, _region = key.partition("/")
    if separator:
        return _OPENINFERENCE_PROVIDER.get(provider)
    return None


def _record_provider(note: _Note, facts: Any) -> None:
    _host(note, "atlas.provider", facts.provider)
    served = _host(note, "llm.provider", facts.provider)
    mapped = _openinference_provider(served)
    if mapped:
        note.set("llm.provider", mapped)
    _host(note, "atlas.provider_endpoint", _strip_userinfo(facts.provider_endpoint))


def _tokens(note: _Note, facts: Any) -> None:
    prompt, completion = facts.prompt_tokens, facts.completion_tokens
    if prompt is not None:
        note.set("llm.token_count.prompt", prompt)
    if completion is not None:
        note.set("llm.token_count.completion", completion)
    if facts.reasoning_tokens is not None:
        note.set("llm.token_count.completion_details.reasoning", facts.reasoning_tokens)
    if getattr(facts, "reasoning_hint", None) is not None:
        note.set("atlas.reasoning_hint", facts.reasoning_hint)
    if getattr(facts, "reasoning_effort", None) is not None:
        note.set("atlas.reasoning_effort", facts.reasoning_effort)
    if facts.cache_read_tokens is not None:
        note.set("llm.token_count.prompt_details.cache_read", facts.cache_read_tokens)
    if facts.cache_write_tokens is not None:
        note.set("llm.token_count.prompt_details.cache_write", facts.cache_write_tokens)
    if prompt is not None and completion is not None:
        note.set("llm.token_count.total", prompt + completion)


_HOST_CHARS = 120
_OPENINFERENCE_PROVIDER = {
    "amazon-bedrock": "aws",
    "amazon bedrock": "aws",
    "bedrock": "aws",
    "anthropic": "anthropic",
    "google": "google",
    "google-vertex": "google",
    "google vertex": "google",
    "openai": "openai",
    "azure": "azure",
    "mistral": "mistralai",
    "cohere": "cohere",
    "groq": "groq",
}


def _strip_userinfo(value: str) -> str:
    """Drop userinfo through the last ``@`` in the authority.

    ``https://us@er:pass@host.example/`` becomes ``https://host.example/``.
    An ``@`` after the path stays. A region such as ``us-east-1`` stays.
    A value that contains ``@`` but has no ``//`` authority, such as
    ``user:pass@host``, is dropped.
    """
    match = re.match(r"((?:[a-z][a-z0-9+.-]*:)?//)([^/?#]*)(.*)$", value, re.IGNORECASE)
    if match is None:
        return "" if "@" in value else value
    if "@" not in match.group(2):
        return value
    return match.group(1) + match.group(2).rpartition("@")[2] + match.group(3)


def _host(note: _Note, key: str, value: str) -> str:
    """A serving-host string is untrusted. Scrub it, then cap it.

    Userinfo is stripped by the caller, and only for an endpoint. A
    provider name such as ``team@amazon.com`` stays intact.
    """
    if not value:
        return ""
    text = note._owner.scrub(value).replace("\n", " ")[:_HOST_CHARS]
    if text:
        note.set(key, text)
    return text


def _json_or_text(text: str) -> str:
    try:
        json.loads(text)
    except ValueError:
        return "text/plain"
    return "application/json"


def _calls_json(reply: ToolCalls) -> str:
    return json.dumps(
        [{"tool": call.tool, "args": call.args} for call in reply.calls],
        default=str,
        sort_keys=True,
    )


class _TracedBridge:
    def __init__(self, bridge: Bridge, owner: ReviewTrace) -> None:
        self._bridge = bridge
        self._owner = owner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._bridge, name)

    def call(self, tool: Any, args: Any) -> BridgeResult:
        tracer = self._owner._tracer
        assert tracer is not None
        label = tool if isinstance(tool, str) and tool else "tool"
        with tracer.start_as_current_span(
            "tool", record_exception=False, set_status_on_exception=False
        ) as span:
            note = _Note(span, self._owner)
            note.set(_KIND, "TOOL")
            note.set("tool.name", label)
            try:
                result = self._bridge.call(tool, args)
            except Exception as exc:
                note.error(str(exc))
                raise
            _tool_attributes(note, args, result)
            return result


def _tool_attributes(note: _Note, args: Any, result: BridgeResult) -> None:
    summary = (
        args if isinstance(args, str) else json.dumps(args, default=str, sort_keys=True)
    )
    scrubbed = note._owner.scrub(summary)
    if len(scrubbed) > _ARG_CHARS:
        scrubbed = json.dumps(
            {"truncated": True, "bytes": len(scrubbed)}, separators=(",", ":")
        )
    note.set("tool.parameters", scrubbed)
    note.set("atlas.tool.result_bytes", result.shown_bytes)
    note.set("atlas.tool.status", result.status.value)
    if result.status is not ToolStatus.OK:
        detail = result.status.value
        if result.error is not None:
            detail = f"{detail}: {result.error.text}"
        detail = note._owner.scrub(detail)
        note.set("atlas.tool.error", detail[:_ERROR_CHARS])
        note.error(detail)


# One exporter for the process. A per-lens provider made shutdown wait on
# the collector, and each lens became its own trace.
_SHARED: ReviewTrace | None = None
_SHARED_ENDPOINT: str | None = None
_HOLDERS = 0
_RETIRED: list[ReviewTrace] = []
_LOCK = threading.Lock()


def validate_export(env: Mapping[str, str]) -> ExportPlan | None:
    """Parse the export settings. Raises ValueError when they are unusable.
    Call this at process start so a bad setting stops the controller before
    a review, instead of inside every lens."""
    return export_plan(env)


def header_values(env: Mapping[str, str]) -> tuple[str, ...]:
    """Collector header values long enough to scrub, as the setting spells
    them and as they are sent. A bad header line yields none;
    ``validate_export`` is what refuses it."""
    try:
        raw = _raw_headers(env.get(HEADERS, "")).values()
    except ValueError:
        return ()
    found: list[str] = []
    for value in (*raw, *map(_decoded, raw)):
        if len(value) >= _MIN_SECRET:
            found.append(value)
        scheme = re.match(r"(?i)^(bearer|basic|token)\s+(\S+)$", value.strip())
        if scheme is not None and len(scheme.group(2)) >= _MIN_SECRET:
            found.append(scheme.group(2))
    return tuple(dict.fromkeys(found))


def _and_headers(scrub: Scrub, env: Mapping[str, str]) -> Scrub:
    secrets = header_values(env)
    if not secrets:
        return scrub

    def wrapped(text: str) -> str:
        return redact(scrub(text), secrets).text

    return wrapped


def shutdown_shared() -> None:
    """Flush the process-wide exporter. The wait is ``_FLUSH_MS``.

    A review that still holds the provider is flushed and left running.
    So is each provider an endpoint change retired while a review held
    it: that review may still write to it, so it is flushed too, stays
    retired, and is shut down by ``release_shared``. Each flush waits up
    to ``_FLUSH_MS``, one after another, and one that returns ``False``,
    raises or outlasts its wait writes one line to stderr
    (``ReviewTrace.flush``). The real shutdown below writes the same
    line when it raises, outlasts its wait, or returns with its export
    worker still running; the export itself is still abandoned.
    A real shutdown clears the provider so the next caller builds a new
    one. ``TracerProvider(shutdown_on_exit=False)`` does not do this, so
    a process that exits inside the batch delay would drop the review span.
    """
    global _SHARED, _SHARED_ENDPOINT
    with _LOCK:
        if _HOLDERS:
            current: ReviewTrace | None = _SHARED
            dying = None
            retired: list[ReviewTrace] = []
            held = list(_RETIRED)
        else:
            current = None
            dying = _SHARED
            _SHARED = None
            _SHARED_ENDPOINT = None
            retired = list(_RETIRED)
            _RETIRED.clear()
            held = []
    if current is not None:
        current.flush()
    for old in held:
        old.flush()
    if dying is not None:
        dying.shutdown()
    for old in retired:
        old.shutdown()


atexit.register(shutdown_shared)


def acquire_shared() -> None:
    """Count one review that holds the process-wide provider."""
    global _HOLDERS
    with _LOCK:
        _HOLDERS += 1


def release_shared() -> None:
    """Drop one hold. A provider replaced while a review held it is shut
    down only after the last hold is gone."""
    global _HOLDERS
    with _LOCK:
        if _HOLDERS:
            _HOLDERS -= 1
        if _HOLDERS:
            return
        retired = list(_RETIRED)
        _RETIRED.clear()
    for old in retired:
        old.shutdown()


def shared_trace(env: Mapping[str, str], scrub: Scrub) -> ReviewTrace:
    """The process-wide trace for ``env``. A later call with the same
    endpoint reuses the provider. The returned object is a scrub view and
    does not shut the provider down. A provider another review still holds
    is not shut down on an endpoint change."""
    global _SHARED, _SHARED_ENDPOINT
    plan = export_plan(env)
    endpoint = "" if plan is None else plan.endpoint
    scrub = _and_headers(scrub, env)
    retiring: ReviewTrace | None = None
    with _LOCK:
        if _SHARED is None or endpoint != _SHARED_ENDPOINT:
            previous = _SHARED
            _SHARED = trace_from_env(env, scrub)
            _SHARED_ENDPOINT = endpoint
            if previous is not None and _HOLDERS:
                _RETIRED.append(previous)
            elif previous is not None:
                retiring = previous
        bodies = False if plan is None else plan.bodies
        view = _SHARED.with_scrub(scrub, bodies=bodies)
    if retiring is not None:
        retiring.shutdown()
    return view


def submit_with_review_context(
    pool: Any, fn: Callable[..., Any], *args: Any, **kwargs: Any
) -> Any:
    """Submit ``fn`` on ``pool`` with this thread's review span.

    A worker thread does not inherit a ``ContextVar``. Copying the context
    is what keeps a lens span under the review span when ``pool_size`` is
    above one.
    """
    ctx = copy_context()
    return pool.submit(ctx.run, partial(fn, *args, **kwargs))


def opening_trace(trace: ReviewTrace | None, scrub: Scrub) -> ReviewTrace:
    """The trace for this lens. A caller-supplied trace is not mutated.
    The process-wide trace is used otherwise, and it is not shut down here."""
    scrub = _and_headers(scrub, os.environ)
    if trace is not None:
        return trace.with_scrub(scrub)
    return shared_trace(os.environ, scrub)
