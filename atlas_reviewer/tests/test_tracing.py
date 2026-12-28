# SPDX-License-Identifier: MIT
"""OpenInference spans: parentage, redaction, bodies opt-in, export off."""

import json
from decimal import Decimal

import pytest
from opentelemetry.sdk.trace.export import SpanExportResult
from opentelemetry.trace import StatusCode

from atlas_reviewer.attestation import Cause
from atlas_reviewer.bridge import BridgeResult, Status
from atlas_reviewer.call_facts import (
    CallFacts,
    note_cache_wait,
    note_call,
    note_nudge,
    note_page_mask,
    reset_events,
    take_call,
)
from atlas_reviewer.fakes import ScriptedLensModel
from atlas_reviewer.lens_loop import (
    FinalReply,
    ReasoningSetting,
    ToolCalls,
    ToolRequest,
    TurnRequest,
    UserText,
)
from atlas_reviewer.limit_stop import LimitRefused
from atlas_reviewer.ports import BoundaryError, context_target
from atlas_reviewer.pricing import ModelTerms
from atlas_reviewer.prompt import RepoText
from atlas_reviewer.redact import Redactor, redact
from atlas_reviewer.telemetry import Event
from atlas_reviewer.tool_model import _turn
from atlas_reviewer.tracing import (
    export_plan,
    header_values,
    limit_label,
    memory_trace,
)

from .agentic import LENS, READ_ALL, final, finding
from .helpers import fake_token
from .test_openrouter import MODEL_ID

SECRET = fake_token("ghp_")


def scrub(text: str) -> str:
    return redact(text).text


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        self.t += 0.25
        return self.t


class _Model:
    name = "scripted"

    def __init__(self, step, facts=None):
        self.step = step
        self.facts = facts

    def worst_case_usd(self, request: TurnRequest) -> Decimal:
        return Decimal("0.10")

    def turn(self, request: TurnRequest):
        if self.facts is not None:
            note_call(self.facts)
        if isinstance(self.step, Exception):
            raise self.step
        return self.step


class _Bridge:
    def __init__(self, result: BridgeResult) -> None:
        self.result = result
        self.calls = []

    def call(self, tool, args):
        self.calls.append((tool, args))
        return self.result


def _attrs(span):
    return dict(span.attributes or {})


def test_spans_nest_under_the_review_and_omit_bodies_and_secrets():
    clock = _Clock()
    trace, exporter = memory_trace(scrub, clock=clock)
    request = TurnRequest("system " + SECRET, (UserText("look"),), ())
    result = BridgeResult(
        "read_file",
        json.dumps({"path": "a.py", "token": SECRET}),
        Status.OK,
        RepoText("TOKEN = " + SECRET),
        None,
        20,
        20,
        1,
        False,
        0.01,
    )
    try:
        with trace.review("example-org/example-app", 7, "abc") as review:
            with trace.lens(LENS) as lens:
                trace.wrap_model(
                    _Model(
                        FinalReply("done " + SECRET, Decimal("0.020")),
                        CallFacts(
                            "anthropic/claude-sonnet-5.5", 11, 4, 2, "stop", None
                        ),
                    )
                ).turn(request)
                trace.wrap_bridge(_Bridge(result)).call(
                    "read_file", {"path": "a.py", "token": SECRET}
                )
                lens.set("atlas.lens.state", "clean")
            review.set("atlas.review_event", "COMMENT")
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    by_name = {span.name: span for span in spans}
    review_span, lens_span = by_name["review"], by_name["lens"]
    model_span, tool_span = by_name["completion"], by_name["tool"]
    assert lens_span.parent.span_id == review_span.context.span_id
    assert model_span.parent.span_id == lens_span.context.span_id
    assert tool_span.parent.span_id == lens_span.context.span_id
    assert model_span.parent.span_id != tool_span.context.span_id
    model_attrs, tool_attrs = _attrs(model_span), _attrs(tool_span)
    assert model_attrs["openinference.span.kind"] == "LLM"
    assert model_attrs["llm.model_name"] == "anthropic/claude-sonnet-5.5"
    assert model_attrs["llm.token_count.prompt"] == 11
    assert model_attrs["llm.token_count.completion"] == 4
    assert model_attrs["llm.token_count.completion_details.reasoning"] == 2
    assert model_attrs["llm.token_count.total"] == 15
    assert model_attrs["llm.finish_reason"] == "stop"
    assert model_attrs["llm.cost.total"] == pytest.approx(0.02)
    assert Decimal(model_attrs["atlas.cost_usd"]) == Decimal("0.02")
    assert model_attrs["atlas.latency_s"] > 0
    assert "input.value" not in model_attrs
    assert "output.value" not in model_attrs
    assert "input.mime_type" not in model_attrs
    assert "output.mime_type" not in model_attrs
    assert tool_attrs["tool.name"] == "read_file"
    assert tool_attrs["atlas.tool.result_bytes"] == 20
    assert tool_attrs["atlas.tool.status"] == "ok"
    assert SECRET not in json.dumps({k: str(v) for k, v in model_attrs.items()})
    assert SECRET not in json.dumps({k: str(v) for k, v in tool_attrs.items()})
    assert "[REDACTED:" in tool_attrs["tool.parameters"]
    assert _attrs(review_span)["atlas.head_sha"] == "abc"
    assert _attrs(review_span)["session.id"] == "example-org/example-app#7@abc"
    assert json.loads(_attrs(review_span)["metadata"])["pr"] == 7
    assert _attrs(review_span)["atlas.pr"] == 7
    assert isinstance(_attrs(review_span)["atlas.pr"], int)


def test_bodies_are_exported_only_when_asked_and_still_scrubbed():
    trace, exporter = memory_trace(scrub, bodies=True)
    try:
        with trace.lens(LENS):
            trace.wrap_model(
                _Model(FinalReply("answer " + SECRET, Decimal("0.01")))
            ).turn(TurnRequest("prompt " + SECRET, (), ()))
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert "prompt " in attrs["input.value"]
    assert "answer " in attrs["output.value"]
    assert SECRET not in attrs["input.value"]
    assert SECRET not in attrs["output.value"]
    assert "[REDACTED:" in attrs["input.value"]
    assert attrs["input.mime_type"] == "text/plain"
    assert attrs["output.mime_type"] == "text/plain"


def test_the_exporter_timeout_is_the_export_setting_not_the_flush_wait(monkeypatch):
    """D58: at 1 s, every batch export to the busy Phoenix collector timed
    out and dropped its spans on long reviews. The exporter's HTTP timeout
    is raised; the flush wait stays at 1 s (its own test pins it)."""
    import opentelemetry.exporter.otlp.proto.http.trace_exporter as exporter_mod

    from atlas_reviewer import tracing

    built: dict[str, object] = {}

    class Exporter:
        def __init__(self, *, endpoint, headers, timeout=None):
            built["timeout"] = timeout

        def shutdown(self) -> None:
            return None

    monkeypatch.setattr(exporter_mod, "OTLPSpanExporter", Exporter)
    trace = tracing.trace_from_env(
        {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}, scrub
    )
    try:
        assert built["timeout"] == tracing._EXPORT_TIMEOUT_S
        assert built["timeout"] > 1
        assert tracing._FLUSH_MS <= 1000
    finally:
        trace.shutdown()


def test_the_span_names_the_input_bound_the_hint_and_any_nudge():
    """D58's diagnosability: the completion span records how the input
    bound was computed, the reasoning hint the request carried, and which
    harness-injected turn (when any) this completion answers."""
    trace, exporter = memory_trace(scrub)
    model = _Model(
        FinalReply("done", Decimal("0.01")),
        CallFacts(
            "deepseek/deepseek-v4.1-flash",
            11,
            4,
            2,
            "stop",
            None,
            reasoning_hint=8192,
        ),
    )
    model.bound_note = (
        "usage 22914 + 4123 new bytes at 1 token per byte + overhead 64 = 27038"
    )
    try:
        with trace.lens(LENS):
            wrapper = trace.wrap_model(model)
            ask = TurnRequest("system", (), ())
            wrapper.worst_case_usd(ask)
            note_nudge("no-progress")
            wrapper.turn(ask)
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["atlas.input_bound"] == model.bound_note
    assert attrs["atlas.reasoning_hint"] == 8192
    assert attrs["atlas.nudge"] == "no-progress"


def test_the_wrapper_forwards_the_input_bound_and_the_span_names_a_mask():
    """D1085: every production lens model is wrapped, so the loop's page
    mask must reach the model's bound through the wrapper -- a model that
    names none answers None -- and the completion whose request had pages
    masked says so, once."""
    trace, exporter = memory_trace(scrub)
    model = _Model(FinalReply("done", Decimal("0.01")))
    try:
        with trace.lens(LENS):
            wrapper = trace.wrap_model(model)
            ask = TurnRequest("system", (), ())
            assert wrapper.input_tokens_bound(ask) is None
            model.input_tokens_bound = lambda request: 4321
            assert wrapper.input_tokens_bound(ask) == 4321
            note_page_mask("3 page(s), 98304 bytes")
            wrapper.turn(ask)
            wrapper.turn(ask)
    finally:
        trace.shutdown()
    first, second = (
        _attrs(s) for s in exporter.get_finished_spans() if s.name == "completion"
    )
    assert first["atlas.page_mask"] == "3 page(s), 98304 bytes"
    assert "atlas.page_mask" not in second


def test_the_span_names_the_effort_the_request_sent():
    """Parity slice 2 (#970): the effort form's span carries the effort
    the request named, and no hint -- nothing was sent as one."""
    trace, exporter = memory_trace(scrub)
    model = _Model(
        FinalReply("done", Decimal("0.01")),
        CallFacts(
            "anthropic/claude-sonnet-5.5",
            11,
            4,
            2,
            "stop",
            None,
            reasoning_effort="medium",
        ),
    )
    try:
        with trace.lens(LENS):
            wrapper = trace.wrap_model(model)
            ask = TurnRequest("system", (), ())
            wrapper.worst_case_usd(ask)
            wrapper.turn(ask)
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["atlas.reasoning_effort"] == "medium"
    assert "atlas.reasoning_hint" not in attrs


def test_the_spans_never_carry_the_replayed_reasoning():
    """Parity slice 2 (#970): the model's reasoning rides only in memory
    -- the next request's assistant message -- and a trace carries no
    attribute, name or value with it, on the completion span or any
    other."""
    sentinel = "atlas-reasoning-sentinel-3f9c"
    details = [{"id": "rs_1", "format": "unknown", "text": sentinel}]
    trace, exporter = memory_trace(scrub)
    model = _Model(ToolCalls((ToolRequest("diff_stat", {}),), Decimal("0.01"), details))
    try:
        with trace.lens(LENS):
            wrapper = trace.wrap_model(model)
            ask = TurnRequest("system", (), ())
            wrapper.worst_case_usd(ask)
            wrapper.turn(ask)
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    assert spans
    for span in spans:
        rendered = json.dumps(
            {
                "name": span.name,
                "attributes": dict(span.attributes or {}),
                "events": [
                    (event.name, dict(event.attributes or {}))
                    for event in (span.events or [])
                ],
            },
            default=str,
        )
        assert sentinel not in rendered, span.name


def test_the_span_names_a_timeout_retry():
    """Review M2: the completion that follows a timed-out request's one
    retry names the retry on its span."""
    from atlas_reviewer.call_facts import note_timeout_retry

    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            wrapper = trace.wrap_model(_Model(FinalReply("done", Decimal("0.01"))))
            ask = TurnRequest("system", (), ())
            wrapper.worst_case_usd(ask)
            note_timeout_retry()
            wrapper.turn(ask)
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["atlas.timeout_retry"] == 1


def test_the_span_names_a_failed_call_retry():
    """D49 (round-1 review of #654, M-1): the completion that is a failed
    model call's resend names which attempt it is on its span. The lens
    outcome stays silent about a retry that succeeded (D49), so the span
    is where the retry shows."""
    from atlas_reviewer.call_facts import note_call_retry

    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            wrapper = trace.wrap_model(_Model(FinalReply("done", Decimal("0.01"))))
            ask = TurnRequest("system", (), ())
            wrapper.worst_case_usd(ask)
            note_call_retry(2)
            wrapper.turn(ask)
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["atlas.call_retry"] == 2


def test_the_flush_wait_is_bounded_not_the_sdk_ignored_timeout():
    """Review Minor 6: SDK 1.45.2's `force_flush` ignores its timeout, so
    the wait is bounded by a thread join here: `flush` returns in about
    the 1 s join bound while a dead collector's export is still running,
    and a synchronous force_flush call would block for the full stuck
    wait instead (review round 3, m2 asserts the wait)."""
    import threading
    import time

    trace, _exporter = memory_trace(scrub)
    blocked = threading.Event()
    released = threading.Event()

    class Stuck:
        def force_flush(self, timeout_millis=None):
            blocked.set()
            released.wait(5)

    trace._processor = Stuck()
    try:
        start = time.monotonic()
        trace.flush()
        elapsed = time.monotonic() - start
        assert blocked.is_set()
        # flush returned while the flush thread is still blocked on the
        # dead collector.
        assert not released.is_set()
        assert elapsed < 1.5
    finally:
        released.set()
        trace._processor = None
        trace.shutdown()


class _Flusher:
    """A span processor whose forced flush does what the test says."""

    def __init__(self, act):
        self._act = act

    def force_flush(self, timeout_millis=None):
        return self._act()


def _flush_stderr(act, capsys) -> str:
    trace, _exporter = memory_trace(scrub)
    trace._processor = _Flusher(act)
    try:
        trace.flush()
    finally:
        trace._processor = None
        trace.shutdown()
    captured = capsys.readouterr()
    assert captured.out == ""
    return captured.err


def test_a_flush_that_returns_false_writes_one_stderr_line(capsys):
    """Issue #670: `flush` no longer drops a `False` from `force_flush`.

    A `flush` that discarded the result, as it did before, would write
    nothing here. One that warned on every falsy result, or on every
    flush, would write a line for the `None` and `True` cases."""
    assert _flush_stderr(lambda: False, capsys) == (
        "atlas_reviewer: trace flush returned False\n"
    )
    assert _flush_stderr(lambda: True, capsys) == ""
    assert _flush_stderr(lambda: None, capsys) == ""


def test_a_flush_that_raises_names_the_type_and_not_the_message(capsys):
    """The line carries the exception's type name only.

    A line built from `str(exc)` or `repr(exc)` would print the header
    value below. An uncaught raise on the flush thread would reach the
    interpreter's thread hook, which prints the traceback, message
    included, so the whole of stderr is compared."""

    def act():
        raise ConnectionError("Authorization: Bearer sk-live-0123456789abcdef")

    assert _flush_stderr(act, capsys) == (
        "atlas_reviewer: trace flush raised ConnectionError\n"
    )


def test_a_flush_still_running_when_the_wait_ends_writes_one_stderr_line(capsys):
    """A flush that outlives the `_FLUSH_MS` join is reported, once.

    A `flush` that only looked at the returned value would write nothing
    here: the stuck call has returned nothing when the wait ends."""
    import threading

    released = threading.Event()
    try:
        err = _flush_stderr(lambda: released.wait(5), capsys)
    finally:
        released.set()
    assert err == "atlas_reviewer: trace flush did not finish in 1 s\n"


class _StuckBatch:
    """A batch processor whose shutdown returns in time while its export
    worker is still running, or does not return in time at all."""

    def __init__(self, worker, wait):
        self._worker_thread = worker
        self._wait = wait

    def shutdown(self, timeout_millis=None):
        self._wait()


class _BatchHolder:
    def __init__(self, batch):
        self._batch_processor = batch


def _shutdown_stderr(batch, capsys) -> str:
    trace, _exporter = memory_trace(scrub)
    trace.shutdown()
    capsys.readouterr()
    trace._processor = _BatchHolder(batch)
    trace.shutdown()
    captured = capsys.readouterr()
    assert captured.out == ""
    return captured.err


def test_a_shutdown_whose_export_is_stuck_writes_one_stderr_line(capsys):
    """The ordinary exit path, `ReviewTrace.shutdown`, reports a last
    export that did not finish (issue #670).

    A `shutdown` that only bounded the wait, without reporting, would
    write nothing in either case. One that only timed the outer join
    would write nothing in the first: the batch shutdown returns at once
    there, with its worker still exporting."""
    import threading

    released = threading.Event()
    worker = threading.Thread(target=lambda: released.wait(5), daemon=True)
    worker.start()
    try:
        returned = _shutdown_stderr(_StuckBatch(worker, lambda: None), capsys)
        hung = _shutdown_stderr(_StuckBatch(None, lambda: released.wait(5)), capsys)
    finally:
        released.set()
        worker.join()
    assert returned == "atlas_reviewer: trace flush did not finish in 1 s\n"
    assert hung == "atlas_reviewer: trace flush did not finish in 1 s\n"


def test_a_shutdown_that_finishes_writes_nothing(capsys):
    """A `shutdown` that warned whenever it ran, or whenever the batch
    processor had a worker thread at all, would write a line here."""
    import threading

    worker = threading.Thread(target=lambda: None)
    worker.start()
    worker.join()
    assert _shutdown_stderr(_StuckBatch(worker, lambda: None), capsys) == ""
    trace, _exporter = memory_trace(scrub)
    trace.shutdown()
    assert capsys.readouterr().err == ""


def test_a_failed_flush_does_not_raise_when_stderr_cannot_be_written(monkeypatch):
    """The warning is dropped, not raised, on a missing, closed or broken
    stderr.

    A `_warn_flush` that did not catch the failed write would raise it
    out of `flush`, starting with the `AttributeError` from the missing
    stream."""
    import io
    import sys

    class Broken:
        def write(self, text):
            raise BrokenPipeError("stderr is gone")

        def flush(self):
            raise BrokenPipeError("stderr is gone")

    closed = io.StringIO()
    closed.close()
    for stream in (None, closed, Broken()):
        monkeypatch.setattr(sys, "stderr", stream)
        trace, _exporter = memory_trace(scrub)
        trace._processor = _Flusher(lambda: False)
        try:
            trace.flush()
        finally:
            trace._processor = None
            trace.shutdown()


def test_a_completion_without_a_nudge_records_no_nudge_attribute():
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("done", Decimal("0.01")))).turn(
                TurnRequest("system", (), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert "atlas.nudge" not in attrs
    assert "atlas.input_bound" not in attrs


def test_reset_events_clears_call_facts_no_span_consumed():
    """Issue #872: a call's facts that no span took must not finish the
    next span. Facts are noted and left unconsumed, `reset_events` runs,
    and the next traced completion -- a final reply from a model that
    notes no facts of its own -- reports the `stop` a facts-less final
    reply gets, with no token count. Without `_FACTS.set(None)` in
    `reset_events` that span reads the stale facts: their `length`
    finish reason, their model name and their prompt-token count."""
    note_call(CallFacts("stale/model", 11, 4, None, "length", None))
    reset_events()
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("done", Decimal("0.01")))).turn(
                TurnRequest("system", (), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["llm.finish_reason"] == "stop"
    assert attrs["llm.model_name"] == "scripted"
    assert "llm.token_count.prompt" not in attrs
    assert take_call() is None


def test_a_length_stop_is_named_on_the_model_span():
    trace, exporter = memory_trace(scrub)
    try:
        with (
            trace.lens(LENS),
            pytest.raises(BoundaryError, match="output-token limit"),
        ):
            trace.wrap_model(
                _Model(BoundaryError("model turn stopped at the output-token limit"))
            ).turn(TurnRequest("prompt", (), ()))
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["atlas.limit_stop"] == "output-token limit"
    assert attrs["llm.model_name"] == "scripted"


def test_a_bodys_limit_wording_never_marks_the_span_as_a_limit_stop():
    """Fix round 1 on #1044: the body excerpt is provider text, and a
    provider can write "output-token limit" or "prompt bound" about
    anything. The error's message is the controller text the limit
    fallback reads, and the excerpt rides beside it after the ports
    marker -- so a folded message whose tail is the excerpt marks
    nothing, while the excerpt itself still reaches the span."""
    error = BoundaryError("provider refused (body: upstream says output-token limit)")
    error.body_excerpt = "upstream says output-token limit"
    trace, exporter = memory_trace(scrub)
    try:
        with (
            trace.lens(LENS),
            pytest.raises(BoundaryError, match="provider refused"),
        ):
            trace.wrap_model(_Model(error)).turn(TurnRequest("prompt", (), ()))
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert "atlas.limit_stop" not in attrs
    assert attrs["atlas.error_body"] == "upstream says output-token limit"


def test_a_tool_error_is_recorded_without_the_result_body():
    trace, exporter = memory_trace(scrub, bodies=True)
    result = BridgeResult(
        "grep",
        "{}",
        Status.TIMED_OUT,
        RepoText(SECRET),
        redact("stderr " + SECRET),
        0,
        10,
        0,
        True,
        1.0,
    )
    try:
        with trace.lens(LENS):
            trace.wrap_bridge(_Bridge(result)).call("grep", {"pattern": "x"})
    finally:
        trace.shutdown()
    attrs = _attrs(next(s for s in exporter.get_finished_spans() if s.name == "tool"))
    assert attrs["atlas.tool.status"] == "timed out"
    assert "stderr " in attrs["atlas.tool.error"]
    assert SECRET not in attrs["atlas.tool.error"]
    assert "output.value" not in attrs


def test_tool_calls_are_the_completion_body_when_bodies_are_on():
    trace, exporter = memory_trace(scrub, bodies=True)
    reply = ToolCalls((ToolRequest("diff_file", {"path": "a.py"}),), Decimal("0.01"))
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(reply)).turn(
                TurnRequest("sys", (UserText("u"),), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["llm.finish_reason"] == "tool_calls"
    assert "diff_file" in attrs["output.value"]
    assert "sys" in attrs["input.value"] and "u" in attrs["input.value"]
    assert attrs["input.mime_type"] == "text/plain"
    assert json.loads(attrs["output.value"])
    assert attrs["output.mime_type"] == "application/json"


def test_tool_calls_a_scrub_left_unparsable_are_labelled_plain_text():
    """The completion body's label is read off the scrubbed text. A
    redaction that cuts to the end of the string -- what an unterminated
    key block in a tool argument gets -- leaves text that is not JSON,
    and the span says ``text/plain``. Labelling a ToolCalls reply
    ``application/json`` without the check fails here."""
    trace, exporter = memory_trace(lambda text: text.split("CUT")[0], bodies=True)
    reply = ToolCalls((ToolRequest("diff_file", {"path": "a CUT b"}),), Decimal("0.01"))
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(reply)).turn(
                TurnRequest("sys", (UserText("u"),), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert "CUT" not in attrs["output.value"]
    assert attrs["output.mime_type"] == "text/plain"


def test_export_is_off_by_default_and_headers_stay_out_of_repr():
    assert export_plan({}) is None
    assert (
        export_plan({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example:4318"})
        is None
    )
    secret = "Bearer " + SECRET
    plan = export_plan(
        {
            "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal:6006",
            "ATLAS_OTEL_HEADERS": f"Authorization={secret}",
            "ATLAS_OTEL_EXPORT_BODIES": "1",
        }
    )
    assert plan is not None
    assert plan.endpoint == "https://phoenix.internal:6006/v1/traces"
    assert plan.bodies is True
    assert plan.headers["Authorization"] == secret
    assert SECRET not in repr(plan)
    full = export_plan({"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal/v1/traces"})
    assert full is not None
    assert full.endpoint == "https://phoenix.internal/v1/traces"
    with pytest.raises(ValueError, match="without '='") as caught:
        export_plan(
            {
                "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal",
                "ATLAS_OTEL_HEADERS": secret,
            }
        )
    assert SECRET not in str(caught.value)
    with pytest.raises(ValueError, match="user or password"):
        export_plan({"ATLAS_OTEL_ENDPOINT": f"http://user:{SECRET}@phoenix.internal"})


def test_a_bad_endpoint_or_header_name_is_refused_without_echoing_it():
    with pytest.raises(ValueError, match="http\\(s\\) URL"):
        export_plan({"ATLAS_OTEL_ENDPOINT": "phoenix.internal"})
    with pytest.raises(ValueError, match="empty name") as caught:
        export_plan(
            {
                "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal",
                "ATLAS_OTEL_HEADERS": f"={SECRET}",
            }
        )
    assert SECRET not in str(caught.value)


def test_a_header_value_is_percent_decoded_and_scrubbed_in_both_forms():
    """Issue #1387: the collector refused `Bearer%20abc` sent as it stands."""
    env = {
        "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal",
        "ATLAS_OTEL_HEADERS": "Authorization=Bearer%20abc%3Ddefghij,x-list=a%2Cb+c",
    }
    plan = export_plan(env)
    assert plan is not None
    assert plan.headers == {
        "Authorization": "Bearer abc=defghij",
        "x-list": "a,b+c",
    }
    held = header_values(env)
    assert "Bearer abc=defghij" in held
    assert "abc=defghij" in held
    assert "Bearer%20abc%3Ddefghij" in held


@pytest.mark.parametrize("code", ["%0D%0A", "%0a", "%FF", "%E2%82%AC"])
def test_a_header_value_that_cannot_be_sent_is_refused_without_echoing_it(code):
    """The HTTP client's own refusal prints the whole value."""
    env = {
        "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal",
        "ATLAS_OTEL_HEADERS": f"X-Api-Key={SECRET}{code}x",
    }
    with pytest.raises(ValueError, match="cannot be sent") as caught:
        export_plan(env)
    assert SECRET not in str(caught.value)


@pytest.mark.parametrize("space", ["%20", "%09", "%0A", "%C2%A0"])
def test_whitespace_around_a_decoded_header_value_is_dropped(space):
    """`requests` refuses a value that starts with whitespace, and its error,
    which the exporter logs, prints the whole value."""
    env = {
        "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal",
        "ATLAS_OTEL_HEADERS": f"X-Api-Key={space}{SECRET}{space}",
    }
    plan = export_plan(env)
    assert plan is not None
    assert plan.headers == {"X-Api-Key": SECRET}
    assert SECRET in header_values(env)


def test_trace_from_env_hands_the_endpoint_to_the_exporter(monkeypatch):
    import opentelemetry.exporter.otlp.proto.http.trace_exporter as exporter_mod

    built: dict[str, object] = {}

    class Exporter:
        def __init__(
            self,
            *,
            endpoint: str,
            headers: dict[str, str],
            timeout: float | None = None,
        ) -> None:
            built["endpoint"] = endpoint
            built["headers"] = headers

        def export(self, spans: object) -> SpanExportResult:
            return SpanExportResult.SUCCESS

        def shutdown(self) -> None:
            built["shutdown"] = True

        def force_flush(self, timeout_millis: int | None = None) -> bool:
            return True

    monkeypatch.setattr(exporter_mod, "OTLPSpanExporter", Exporter)
    from atlas_reviewer.tracing import trace_from_env

    trace = trace_from_env(
        {
            "ATLAS_OTEL_ENDPOINT": "https://phoenix.internal:6006",
            "ATLAS_OTEL_HEADERS": f"Authorization=Bearer {SECRET}",
        },
        scrub,
    )
    try:
        assert trace.enabled is True
        assert built["endpoint"] == "https://phoenix.internal:6006/v1/traces"
        assert SECRET not in repr(trace)
    finally:
        trace.shutdown()
    assert built.get("shutdown") is True


def test_an_exception_message_is_scrubbed_on_every_span_it_leaves():
    known = "s3cr3tVALUEabcdefghijklmnop"
    redactor = Redactor((known,), (), ())
    trace, exporter = memory_trace(lambda text: redactor(text).text)

    class Boom:
        def call(self, tool: object, args: object) -> BridgeResult:
            raise RuntimeError("bridge " + known)

    try:
        with (
            pytest.raises(RuntimeError),
            trace.review("example-org/example-app", 1, "abc"),
            trace.lens(LENS),
        ):
            trace.wrap_model(_Model(RuntimeError("upstream said key=" + known))).turn(
                TurnRequest("prompt", (), ())
            )
        with (
            trace.review("example-org/example-app", 1, "abc"),
            trace.lens(LENS),
            pytest.raises(RuntimeError),
        ):
            trace.wrap_bridge(Boom()).call("grep", {})  # type: ignore[arg-type]
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    for span in spans:
        assert known not in (span.status.description or "")
        for event in span.events:
            assert known not in str(event.attributes)
    errored = [
        span
        for span in spans
        if span.name in {"review", "lens"} and span.status.status_code.name == "ERROR"
    ]
    assert len(errored) >= 2


def test_a_prompt_bound_and_a_failed_tool_are_errors_on_their_spans():
    trace, exporter = memory_trace(scrub)

    class Boom:
        def call(self, tool: object, args: object) -> BridgeResult:
            raise RuntimeError("bridge down")

    try:
        with trace.lens(LENS):
            with pytest.raises(BoundaryError, match="prompt bound"):
                trace.wrap_model(
                    _Model(BoundaryError("prompt bound 10 exceeds the cap"))
                ).turn(TurnRequest("p", (), ()))
            with pytest.raises(RuntimeError, match="bridge down"):
                trace.wrap_bridge(Boom()).call(None, {"path": "a.py"})  # type: ignore[arg-type]
    finally:
        trace.shutdown()
    model = next(s for s in exporter.get_finished_spans() if s.name == "completion")
    tool = next(s for s in exporter.get_finished_spans() if s.name == "tool")
    assert _attrs(model)["atlas.limit_stop"] == "prompt bound"
    assert tool.status.status_code.name == "ERROR"
    assert "bridge down" in (tool.status.description or "")


def test_trace_from_env_stays_off_without_the_atlas_endpoint(monkeypatch):
    from atlas_reviewer.tracing import opening_trace, trace_from_env

    monkeypatch.delenv("ATLAS_OTEL_ENDPOINT", raising=False)
    disabled = trace_from_env(
        {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.example"}, scrub
    )
    assert disabled.enabled is False
    same = opening_trace(disabled, scrub)
    assert same.enabled is False
    assert same is not disabled
    fresh = opening_trace(None, scrub)
    assert fresh.enabled is False


def test_limit_label_names_a_cap_and_an_output_limit():
    assert limit_label(["the per-lens turn cap was reached"], "") == (
        "the per-lens turn cap was reached"
    )
    assert limit_label([], "model turn stopped at the output-token limit") == (
        "output-token limit"
    )
    assert limit_label(["a finding's quote was not found at the head SHA"], "") == ""


def test_limit_label_reads_its_limits_from_the_cause_values():
    """Each of the five limit causes is its own label.

    A ``_LIMITS`` that held a string no ``Cause`` member carries any
    more (a renamed value) would return "" for that member.
    """
    for cause in (
        Cause.TURN_CAP,
        Cause.CALL_CAP,
        Cause.BUDGET,
        Cause.LENS_CLOCK,
        Cause.REVIEW_CLOCK,
    ):
        assert limit_label([cause.value], "") == cause.value, cause
    assert limit_label([Cause.TOOL_GAP.value], "") == ""


def test_a_length_response_notes_tokens_before_the_stop():
    terms = ModelTerms(
        MODEL_ID,
        Decimal(1),
        Decimal(1),
        Decimal(1),
        Decimal(1),
        Decimal(0),
        200_000,
        8000,
    )
    data = {
        "model": MODEL_ID,
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 4,
            "completion_tokens_details": {"reasoning_tokens": 3},
            "prompt_tokens_details": {"cached_tokens": 6, "cache_write_tokens": 2},
            "cost": "0.01",
            "is_byok": False,
        },
        "provider": "Amazon Bedrock",
        "choices": [{"finish_reason": "length", "message": {"content": "x"}}],
    }
    with pytest.raises(LimitRefused):
        _turn(data, terms, True, MODEL_ID, 8000, ReasoningSetting())
    facts = take_call()
    assert facts is not None
    assert (facts.prompt_tokens, facts.completion_tokens, facts.reasoning_tokens) == (
        10,
        4,
        3,
    )
    assert facts.reasoning_effort == "medium"
    assert (facts.cache_read_tokens, facts.cache_write_tokens) == (6, 2)
    assert facts.provider == "Amazon Bedrock"
    assert facts.provider_endpoint == ""
    assert facts.finish_reason == "length"
    assert facts.limit_stop == "output-token limit"
    assert facts.model == MODEL_ID


def test_the_agentic_loop_emits_one_review_span_around_the_lens(tmp_path):
    from .test_coordinator import review

    trace, exporter = memory_trace(scrub)
    try:
        result, _, _ = review(tmp_path, [READ_ALL, final()], trace=trace)
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    names = [span.name for span in spans]
    assert names.count("review") == 1
    assert names.count("lens") == 1
    assert "tool" in names
    assert "completion" in names
    review_span = next(span for span in spans if span.name == "review")
    lens_span = next(span for span in spans if span.name == "lens")
    tool_span = next(span for span in spans if span.name == "tool")
    assert lens_span.parent.span_id == review_span.context.span_id
    assert tool_span.parent.span_id == lens_span.context.span_id
    assert _attrs(tool_span)["tool.name"] == "diff_file"
    assert _attrs(lens_span)["agent.name"] == LENS
    assert result.trace_id == format(review_span.context.trace_id, "032x")
    from atlas_reviewer.coordinator import status_line

    assert result.trace_id in status_line(result)
    blob = json.dumps(
        [{key: str(value) for key, value in _attrs(span).items()} for span in spans]
    )
    assert SECRET not in blob


def test_pooled_lenses_are_lens_spans_under_one_review_span(tmp_path):
    from .test_coordinator import OTHER, _clean_pair, _lenses

    models = _clean_pair()
    trace, exporter = memory_trace(scrub)
    try:
        result, _ = _lenses(
            tmp_path, [LENS, OTHER], models[0], pool=2, models=models, trace=trace
        )
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    reviews = [span for span in spans if span.name == "review"]
    lenses = [span for span in spans if span.name == "lens"]
    assert len(reviews) == 1 and len(lenses) == 2
    assert {span.parent.span_id for span in lenses} == {reviews[0].context.span_id}
    assert {_attrs(span)["agent.name"] for span in lenses} == {LENS, OTHER}
    assert [_attrs(span)["atlas.lens.state"] for span in lenses] == ["clean", "clean"]
    assert result.trace_id == format(reviews[0].context.trace_id, "032x")


def _memory_shared(monkeypatch):
    from atlas_reviewer import tracing

    trace, exporter = memory_trace(scrub)
    monkeypatch.setattr(tracing, "trace_from_env", lambda env, scrubber: trace)
    monkeypatch.setattr(tracing, "_SHARED", None)
    monkeypatch.setattr(tracing, "_SHARED_ENDPOINT", None)
    monkeypatch.setattr(tracing, "_HOLDERS", 0)
    return trace, exporter


def _approving_review(monkeypatch, picks):
    """The CLI over a dry-run fixture, with a review_lenses that returns a
    clean, fully covered review through the real tracing wrapper. A dry run
    cannot reach APPROVE itself, because its lens reads no file."""
    from atlas_reviewer import cli, coordinator

    from .test_coordinator import clean, lens_result

    class Picks:
        name = "picks"

        def complete(self, prompt):
            return json.dumps({"lenses": picks})

    def approving(event, names, diff, trees, *, redactor, trace=None, **kwargs):
        return coordinator._traced_review(
            event,
            trace,
            redactor,
            lambda active: coordinator.synthesize([lens_result(clean())]),
        )

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    monkeypatch.setattr(cli, "review_lenses", approving)


@pytest.mark.parametrize(
    ("picks", "event"),
    [
        (["reviewing-test-quality"], "APPROVE"),
        (["made-up-lens", "reviewing-test-quality"], "COMMENT"),
    ],
)
def test_the_review_span_records_the_event_the_cli_ends_with(
    tmp_path, monkeypatch, picks, event
):
    from .test_cli import _agentic_on, _fixture_copy

    trace, exporter = _memory_shared(monkeypatch)
    _approving_review(monkeypatch, picks)
    try:
        _, _, err = _agentic_on(tmp_path, _fixture_copy(tmp_path), "--depth", "review")
    finally:
        trace.shutdown()
    assert f"review event: {event};" in err, err
    reviews = [s for s in exporter.get_finished_spans() if s.name == "review"]
    assert len(reviews) == 1
    assert _attrs(reviews[0])["atlas.review_event"] == event


def test_the_picker_runs_inside_the_cli_review_span_and_the_hold_is_released(
    tmp_path, monkeypatch
):
    from atlas_reviewer import cli, tracing

    from .test_cli import _agentic_on, _fixture_copy

    trace, exporter = _memory_shared(monkeypatch)
    inside = []

    class Picks:
        name = "picks"

        def complete(self, prompt):
            inside.append(tracing.current_review() is not None)
            return '{"lenses": ["reviewing-test-quality"]}'

    monkeypatch.setattr(cli, "OfflineProvider", Picks)
    try:
        _agentic_on(tmp_path, _fixture_copy(tmp_path), "--depth", "review")
    finally:
        trace.shutdown()
    assert inside == [True]
    assert tracing._HOLDERS == 0
    reviews = [s for s in exporter.get_finished_spans() if s.name == "review"]
    assert len(reviews) == 1
    # The picker's call is counted as a model call of the review, so the
    # trace holds a completion span for it, under the review span.
    picks = [
        s
        for s in exporter.get_finished_spans()
        if s.name == "completion" and _attrs(s).get("atlas.call") == "lens picker"
    ]
    assert len(picks) == 1
    assert picks[0].parent.span_id == reviews[0].context.span_id
    attrs = _attrs(picks[0])
    assert attrs["openinference.span.kind"] == "LLM"
    assert attrs["llm.model_name"] == "picks"
    assert "llm.cost.total" not in attrs


def test_the_picker_span_carries_the_calls_cost_and_a_failure(monkeypatch):
    """The span's cost is what the call added to the picker's committed
    spend; a call that raises still closes its span, with the error on it
    and whatever it had committed."""
    from decimal import Decimal

    from atlas_reviewer import cli
    from atlas_reviewer.budget import CallRecord, ReviewBudget

    trace, exporter = _memory_shared(monkeypatch)

    class Billed:
        name = "openrouter:some/model"

        def __init__(self, fail=False):
            self.budget = ReviewBudget()
            self.fail = fail

        def complete(self, prompt):
            self.budget.calls.append(CallRecord(Decimal("0.5"), Decimal("0.002")))
            if self.fail:
                raise RuntimeError("the picker call failed")
            return "reply"

    class Harness:
        def __init__(self, provider):
            self.provider = provider

        def pick(self, request):
            return self.provider.complete(request)

    try:
        ok = Billed()
        assert cli._traced_pick(Harness(ok), object(), ok, scrub) == "reply"
        bad = Billed(fail=True)
        with pytest.raises(RuntimeError):
            cli._traced_pick(Harness(bad), object(), bad, scrub)
    finally:
        trace.shutdown()
    spans = [s for s in exporter.get_finished_spans() if s.name == "completion"]
    first, second = [_attrs(s) for s in spans]
    assert first["atlas.call"] == second["atlas.call"] == "lens picker"
    assert first["llm.model_name"] == "openrouter:some/model"
    assert first["atlas.cost_usd"] == second["atlas.cost_usd"] == "0.002"
    assert first["llm.cost.total"] == 0.002
    assert "the picker call failed" in spans[1].status.description


def test_a_continuation_is_a_lens_span_under_the_same_review_span(tmp_path):
    from .agentic import tools
    from .test_coordinator import _lenses

    model = ScriptedLensModel(
        [
            tools(("diff_file", {"path": "calc.py"})),
            final(),
            # The nudged reply ignores the unread-list nudge (D58), so the
            # attempt ends partial and the continuation is a second lens
            # span under the same review span.
            final(),
            tools(("diff_file", {"path": "config/keys.py"})),
            final(),
        ]
    )
    trace, exporter = memory_trace(scrub)
    try:
        result, _ = _lenses(tmp_path, [LENS], model, trace=trace)
    finally:
        trace.shutdown()
    assert [lens.lens for lens in result.lenses] == [LENS, LENS]
    spans = exporter.get_finished_spans()
    review = next(span for span in spans if span.name == "review")
    lenses = sorted(
        (span for span in spans if span.name == "lens"),
        key=lambda span: span.start_time,
    )
    assert len(lenses) == 2
    assert {span.parent.span_id for span in lenses} == {review.context.span_id}
    assert [_attrs(span)["atlas.lens.state"] for span in lenses] == [
        "partial",
        "clean",
    ]
    assert len([span for span in spans if span.name == "review"]) == 1


def test_a_secret_only_the_diff_names_is_scrubbed_from_every_pooled_lens_span(
    tmp_path,
):
    from .agentic import TOKEN
    from .test_coordinator import DIFF, OTHER, _acknowledge, _lenses

    value = "Zq9xKd82mPvLw4RtYb7n"
    leaky_diff = DIFF.replace(f'TOKEN = "{TOKEN}"', f'password = "{value}"')
    assert leaky_diff != DIFF

    def mention(request):
        reply = _acknowledge(request)
        data = json.loads(reply.text)
        data["findings"] = [finding(finding=f"the value {value} is committed")]
        return type(reply)(json.dumps(data), reply.cost_usd)

    models = [
        ScriptedLensModel([READ_ALL, mention]),
        ScriptedLensModel([READ_ALL, mention]),
    ]
    trace, exporter = memory_trace(lambda text: text, bodies=True)
    try:
        _lenses(
            tmp_path, [LENS, OTHER], models[0], pool=2, models=models,
            trace=trace, diff=leaky_diff,
        )  # fmt: skip
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    blob = json.dumps(
        [{key: str(v) for key, v in _attrs(span).items()} for span in spans]
    )
    outputs = [
        str(_attrs(span).get("output.value", ""))
        for span in spans
        if span.name == "completion"
    ]
    assert any("is committed" in text for text in outputs)
    assert value not in blob


def test_a_lens_that_never_started_still_gets_a_span_naming_why(tmp_path):
    from atlas_reviewer.attestation import LensState
    from atlas_reviewer.coordinator import HALTED_REASON
    from atlas_reviewer.ports import ByokRefusedError

    from .test_coordinator import OTHER, _lenses

    def refuse(request):
        raise ByokRefusedError("refusing the review: byok")

    trace, exporter = memory_trace(scrub)
    try:
        _lenses(tmp_path, [LENS, OTHER], ScriptedLensModel([refuse]), trace=trace)
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    review = next(span for span in spans if span.name == "review")
    lenses = {_attrs(s)["agent.name"]: s for s in spans if s.name == "lens"}
    assert set(lenses) == {LENS, OTHER}
    assert all(s.parent.span_id == review.context.span_id for s in lenses.values())
    assert _attrs(lenses[LENS])["atlas.lens.state"] == LensState.FAILED.value
    assert _attrs(lenses[OTHER])["atlas.lens.state"] == LensState.NOT_RUN.value
    assert _attrs(lenses[OTHER])["atlas.lens.reason"] == HALTED_REASON
    assert not any(
        s.parent.span_id == lenses[OTHER].context.span_id for s in spans if s.parent
    )


def test_a_lens_queued_past_the_review_deadline_gets_a_span_naming_the_deadline(
    tmp_path, monkeypatch
):
    from atlas_reviewer import coordinator
    from atlas_reviewer.attestation import LensState
    from atlas_reviewer.coordinator import LATE_REASON

    from .test_coordinator import LIMITS, OTHER, FakeClock, _clean_pair, _lenses

    clock = FakeClock()
    real = coordinator.run_bridge

    def then_late(*args, **kwargs):
        report = real(*args, **kwargs)
        clock.advance(LIMITS.review_wall_s + 1)
        return report

    monkeypatch.setattr(coordinator, "run_bridge", then_late)
    models = _clean_pair()
    trace, exporter = memory_trace(scrub)
    try:
        _lenses(
            tmp_path, [LENS, OTHER], models[0], models=models, clock=clock, trace=trace
        )
    finally:
        trace.shutdown()
    late = next(
        s
        for s in exporter.get_finished_spans()
        if s.name == "lens" and _attrs(s)["agent.name"] == OTHER
    )
    assert _attrs(late)["atlas.lens.state"] == LensState.NOT_RUN.value
    assert _attrs(late)["atlas.lens.reason"] == LATE_REASON


def test_bodies_are_on_only_for_the_value_1_and_http_is_loopback_only():
    base = {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}
    assert export_plan(base).bodies is False
    assert export_plan({**base, "ATLAS_OTEL_EXPORT_BODIES": "0"}).bodies is False
    assert export_plan({**base, "ATLAS_OTEL_EXPORT_BODIES": "true"}).bodies is False
    assert export_plan({**base, "ATLAS_OTEL_EXPORT_BODIES": "1"}).bodies is True
    local = export_plan({"ATLAS_OTEL_ENDPOINT": "http://127.0.0.1:6006"})
    assert local is not None
    assert local.endpoint == "http://127.0.0.1:6006/v1/traces"
    with pytest.raises(ValueError, match="https except for loopback"):
        export_plan({"ATLAS_OTEL_ENDPOINT": "http://phoenix.internal"})


def test_with_scrub_replaces_the_scrubber_and_parameters_stay_json():
    trace, exporter = memory_trace(lambda text: text)
    view = trace.with_scrub(scrub)
    long_secret = {"pattern": "y" * 500, "token": SECRET}
    result = BridgeResult(
        "grep",
        "{}",
        Status.OK,
        RepoText("body"),
        redact("ok"),
        3,
        3,
        0,
        False,
        0.1,
    )
    try:
        with view.lens(LENS):
            view.wrap_bridge(_Bridge(result)).call("grep", long_secret)
    finally:
        trace.shutdown()
    attrs = _attrs(next(s for s in exporter.get_finished_spans() if s.name == "tool"))
    loaded = json.loads(attrs["tool.parameters"])
    assert loaded["truncated"] is True
    assert SECRET not in attrs["tool.parameters"]
    assert SECRET not in attrs["tool.name"]


def test_every_secret_shape_is_scrubbed_on_the_span_paths():
    openrouter = fake_token("sk-or-v1-", 40)
    install = fake_token("ghs_")
    sprites = fake_token("spritekey", 40)
    pem = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        + ("Ab1" * 20)
        + "\n-----END RSA PRIVATE KEY-----"
    )
    secrets = (openrouter, install, sprites, pem)
    redactor = Redactor((sprites,), (), ())

    def scrubber(text: str) -> str:
        return redactor(text).text

    trace, exporter = memory_trace(scrubber, bodies=True)
    blob = " ".join(secrets)
    result = BridgeResult(
        "grep",
        "{}",
        Status.FAILED,
        RepoText("body"),
        redact("err " + blob, (sprites,)),
        0,
        4,
        0,
        False,
        0.1,
    )

    class Boom:
        def call(self, tool: object, args: object) -> BridgeResult:
            raise RuntimeError("down " + blob)

    try:
        with trace.review("o/r", 1, "abc"), trace.lens(LENS):
            trace.wrap_model(
                _Model(FinalReply("answer " + blob, Decimal("0.01")))
            ).turn(TurnRequest("prompt " + blob, (), ()))
            trace.wrap_bridge(_Bridge(result)).call(blob, {"q": blob})
        with (
            pytest.raises(RuntimeError),
            trace.review("o/r", 1, "abc"),
            trace.lens(LENS),
        ):
            trace.wrap_bridge(Boom()).call("grep", {})  # type: ignore[arg-type]
    finally:
        trace.shutdown()
    for span in exporter.get_finished_spans():
        rendered = span.name + (span.status.description or "")
        rendered += json.dumps({key: str(value) for key, value in _attrs(span).items()})
        for secret in secrets:
            assert secret not in rendered


def test_a_worker_thread_keeps_the_review_span():
    from concurrent.futures import ThreadPoolExecutor

    from atlas_reviewer.tracing import current_review, submit_with_review_context

    trace, exporter = memory_trace(scrub)

    def work() -> bool:
        with trace.lens(LENS):
            return current_review() is not None

    try:
        with trace.review("o/r", 1, "abc"), ThreadPoolExecutor(max_workers=1) as pool:
            assert submit_with_review_context(pool, work).result() is True
            assert pool.submit(current_review).result() is None
    finally:
        trace.shutdown()
    spans = exporter.get_finished_spans()
    review_span = next(span for span in spans if span.name == "review")
    lens_span = next(span for span in spans if span.name == "lens")
    assert lens_span.parent.span_id == review_span.context.span_id


def test_ambient_otlp_headers_are_not_visible_while_the_exporter_is_built(
    monkeypatch,
):
    import os

    import opentelemetry.exporter.otlp.proto.http.trace_exporter as exporter_mod

    seen: dict[str, object] = {}

    class Exporter:
        def __init__(
            self,
            *,
            endpoint: str,
            headers: dict[str, str],
            timeout: float | None = None,
        ) -> None:
            seen["ambient"] = os.environ.get("OTEL_EXPORTER_OTLP_HEADERS")
            seen["traces"] = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_HEADERS")

        def shutdown(self) -> None:
            return None

    monkeypatch.setattr(exporter_mod, "OTLPSpanExporter", Exporter)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "Authorization=ambient-secret")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_HEADERS", "X-Token=ambient-secret")
    from atlas_reviewer.tracing import trace_from_env

    trace = trace_from_env({"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}, scrub)
    trace.shutdown()
    assert seen["ambient"] is None
    assert seen["traces"] is None
    assert os.environ["OTEL_EXPORTER_OTLP_HEADERS"] == "Authorization=ambient-secret"


def test_collector_header_values_are_scrubbed(monkeypatch):
    from atlas_reviewer.cli import _Credentials
    from atlas_reviewer.tracing import opening_trace

    token = fake_token("collector", 24)
    monkeypatch.setenv("ATLAS_OTEL_HEADERS", f"X-Api-Key={token}")
    assert token not in _Credentials(
        {"ATLAS_OTEL_HEADERS": f"X-Api-Key={token}"}
    ).scrub("sent " + token)
    trace, exporter = memory_trace(lambda text: text)
    view = opening_trace(trace, lambda text: text)
    result = BridgeResult(
        "grep", "{}", Status.OK, RepoText("body"), redact("ok"), 1, 1, 0, False, 0.1
    )
    try:
        with view.lens(LENS):
            view.wrap_bridge(_Bridge(result)).call("grep", {"pattern": token})
    finally:
        trace.shutdown()
    rendered = json.dumps(
        {
            key: str(value)
            for key, value in _attrs(
                next(s for s in exporter.get_finished_spans() if s.name == "tool")
            ).items()
        }
    )
    assert token not in rendered


def test_process_exit_flushes_spans_to_a_local_sink():
    import os
    import subprocess
    import sys
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    posts: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            posts.append(self.path)
            self.send_response(200)
            self.end_headers()

        def log_message(self, fmt: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    code = (
        "from atlas_reviewer.tracing import opening_trace\n"
        "trace = opening_trace(None, lambda text: text)\n"
        "with trace.review('o/r', 1, 'abc'):\n"
        "    pass\n"
    )
    env = os.environ.copy()
    env["ATLAS_OTEL_ENDPOINT"] = f"http://127.0.0.1:{port}"
    try:
        completed = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            timeout=20,
            check=False,
            capture_output=True,
        )
    finally:
        server.shutdown()
    assert completed.returncode == 0, completed.stderr
    assert posts == ["/v1/traces"]


def test_cache_counts_are_omitted_when_the_reply_does_not_report_them():
    present = CallFacts(
        "m", 10, 4, None, "stop", None, cache_read_tokens=0, cache_write_tokens=3
    )
    absent = CallFacts("m", 10, 4, None, "stop", None)
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), present)).turn(
                TurnRequest("p", (), ())
            )
            trace.wrap_model(_Model(FinalReply("b", Decimal("0.01")), absent)).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    spans = [s for s in exporter.get_finished_spans() if s.name == "completion"]
    reported = _attrs(spans[0])
    assert reported["llm.token_count.prompt_details.cache_read"] == 0
    assert reported["llm.token_count.prompt_details.cache_write"] == 3
    omitted = _attrs(spans[1])
    assert "llm.token_count.prompt_details.cache_read" not in omitted
    assert "llm.token_count.prompt_details.cache_write" not in omitted


def test_the_lens_span_totals_the_calls_cache_reads_and_writes():
    """Speed item 4: a Phoenix query shows one lens's cache reads and
    writes from the lens span itself -- the calls' reported counts sum
    onto `atlas.cache_read_tokens` and `atlas.cache_write_tokens` -- so
    the per-lens totals need no join over the completion spans."""
    first = CallFacts(
        "m", 10, 4, None, "stop", None, cache_read_tokens=6, cache_write_tokens=2
    )
    second = CallFacts(
        "m", 10, 4, None, "stop", None, cache_read_tokens=7, cache_write_tokens=0
    )
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            wrapped = trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), first))
            wrapped.turn(TurnRequest("p", (), ()))
            wrapped = trace.wrap_model(_Model(FinalReply("b", Decimal("0.01")), second))
            wrapped.turn(TurnRequest("p", (), ()))
    finally:
        trace.shutdown()
    lens_span = next(s for s in exporter.get_finished_spans() if s.name == "lens")
    attrs = _attrs(lens_span)
    assert attrs["atlas.cache_read_tokens"] == 13
    assert attrs["atlas.cache_write_tokens"] == 2


def test_a_lens_whose_calls_report_no_cache_counts_carries_no_totals():
    """A scripted model records no facts, so the lens span names no cache
    totals -- the attributes are absent, not zero."""
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")))).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    lens_span = next(s for s in exporter.get_finished_spans() if s.name == "lens")
    attrs = _attrs(lens_span)
    assert "atlas.cache_read_tokens" not in attrs
    assert "atlas.cache_write_tokens" not in attrs


def test_a_reported_zero_total_is_carried_as_a_zero():
    """A reported zero is a fact, not an absence: a call that reports no
    cache reads puts `atlas.cache_read_tokens: 0` on the lens span, the
    way the completion span already distinguishes a reported zero from a
    count the response never named."""
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            zero = CallFacts(
                "m", 10, 4, None, "stop", None, cache_read_tokens=0, cache_write_tokens=0
            )  # fmt: skip
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), zero)).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    lens_span = next(s for s in exporter.get_finished_spans() if s.name == "lens")
    attrs = _attrs(lens_span)
    assert attrs["atlas.cache_read_tokens"] == 0
    assert attrs["atlas.cache_write_tokens"] == 0


def test_unreported_cache_counts_stay_absent_from_the_totals():
    """A call whose response named no cache counts joins nothing: the
    lens span keeps the totals absent, not zero, when no call reported
    them."""
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            unreported = CallFacts("m", 10, 4, None, "stop", None)
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), unreported)).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    lens_span = next(s for s in exporter.get_finished_spans() if s.name == "lens")
    attrs = _attrs(lens_span)
    assert "atlas.cache_read_tokens" not in attrs
    assert "atlas.cache_write_tokens" not in attrs


def test_the_warm_wait_rides_the_completion_span_that_followed_it():
    """Speed item 4: the seconds a first call waited for the review's
    cache write to land are on the completion span that call produced --
    the measurement the decision record reads -- and only on it."""
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            note_cache_wait(1.5)
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")))).turn(
                TurnRequest("p", (), ())
            )
            trace.wrap_model(_Model(FinalReply("b", Decimal("0.01")))).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    spans = [s for s in exporter.get_finished_spans() if s.name == "completion"]
    assert _attrs(spans[0])["atlas.cache_warm_wait_s"] == 1.5
    assert "atlas.cache_warm_wait_s" not in _attrs(spans[1])


def test_the_serving_host_is_scrubbed_and_capped():
    secret = fake_token("zq", 24)
    host = secret + ("x" * 200)
    facts = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider=host,
        provider_endpoint="https://bedrock.example/" + secret,
    )
    trace, exporter = memory_trace(lambda text: redact(text, (secret,)).text)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), facts)).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert secret not in attrs["llm.provider"]
    assert secret not in attrs["atlas.provider_endpoint"]
    assert len(attrs["llm.provider"]) <= 120
    assert attrs["atlas.provider_endpoint"].startswith("https://bedrock.example/")


def test_the_reservation_is_the_worst_case_and_is_omitted_without_one():
    trace, exporter = memory_trace(scrub)
    held = _Model(FinalReply("a", Decimal("0.02")))
    bare = _Model(FinalReply("b", Decimal("0.02")))
    try:
        with trace.lens(LENS):
            wrapped = trace.wrap_model(held)
            assert wrapped.worst_case_usd(TurnRequest("p", (), ())) == Decimal("0.10")
            wrapped.turn(TurnRequest("p", (), ()))
            trace.wrap_model(bare).turn(TurnRequest("p", (), ()))
    finally:
        trace.shutdown()
    spans = [s for s in exporter.get_finished_spans() if s.name == "completion"]
    assert _attrs(spans[0])["atlas.reservation_usd"] == "0.10"
    assert "atlas.reservation_usd" not in _attrs(spans[1])


def test_a_provider_object_keeps_its_endpoint():
    terms = ModelTerms(
        MODEL_ID,
        Decimal(1),
        Decimal(1),
        Decimal(1),
        Decimal(1),
        Decimal(0),
        200_000,
        8000,
    )
    data = {
        "model": MODEL_ID,
        "provider": {"name": "amazon-bedrock", "endpoint": "us-east-1"},
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 4,
            "cost": "0.01",
            "is_byok": False,
        },
        "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
    }
    assert _turn(data, terms, True, MODEL_ID, 8000, ReasoningSetting()).text == "ok"
    facts = take_call()
    assert facts is not None
    assert (facts.provider, facts.provider_endpoint) == ("amazon-bedrock", "us-east-1")
    assert facts.cache_read_tokens is None
    assert facts.cache_write_tokens is None


def test_export_is_not_an_sdk_exit_hook_and_the_flush_is_one_second(monkeypatch):
    from atlas_reviewer import tracing

    assert tracing._FLUSH_MS <= 1000
    seen: dict[str, bool] = {}
    import opentelemetry.sdk.trace as sdk_trace

    real = sdk_trace.TracerProvider

    def wrapped(*args: object, shutdown_on_exit: bool = True, **kwargs: object):
        seen["shutdown_on_exit"] = shutdown_on_exit
        return real(*args, shutdown_on_exit=shutdown_on_exit, **kwargs)

    monkeypatch.setattr(sdk_trace, "TracerProvider", wrapped)
    import opentelemetry.exporter.otlp.proto.http.trace_exporter as exporter_mod

    class Exporter:
        def __init__(
            self,
            *,
            endpoint: str,
            headers: dict[str, str],
            timeout: float | None = None,
        ) -> None:
            return None

        def shutdown(self) -> None:
            return None

    monkeypatch.setattr(exporter_mod, "OTLPSpanExporter", Exporter)
    tracing.trace_from_env({"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}, scrub)
    assert seen["shutdown_on_exit"] is False


def test_main_builds_the_shared_exporter_before_the_handler(tmp_path, monkeypatch):
    from atlas_reviewer import cli, tracing

    saved = (
        tracing._SHARED,
        tracing._SHARED_ENDPOINT,
        tracing._HOLDERS,
        list(tracing._RETIRED),
    )
    seen: dict[str, bool] = {}

    def fake(env: object, scrubber: object) -> tracing.ReviewTrace:
        trace, _exporter = memory_trace(lambda text: text)
        return trace

    def handler(args: object, run: object) -> int:
        seen["ready"] = (
            tracing._SHARED is not None and tracing._SHARED._provider is not None
        )
        return 0

    monkeypatch.setattr(tracing, "trace_from_env", fake)
    monkeypatch.setattr(cli, "_cmd_eval", handler)
    tracing._SHARED = None
    tracing._SHARED_ENDPOINT = None
    tracing._HOLDERS = 0
    tracing._RETIRED.clear()
    try:
        code = cli.main(
            ["eval", "--fixtures", str(tmp_path)],
            env={"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"},
        )
    finally:
        if tracing._SHARED is not None and tracing._SHARED is not saved[0]:
            tracing._SHARED.shutdown()
        tracing._SHARED, tracing._SHARED_ENDPOINT, tracing._HOLDERS = saved[:3]
        tracing._RETIRED[:] = saved[3]
    assert code == 0
    assert seen["ready"] is True


def test_a_scrub_view_shutdown_leaves_the_shared_provider(monkeypatch):
    from atlas_reviewer import tracing

    saved = (
        tracing._SHARED,
        tracing._SHARED_ENDPOINT,
        tracing._HOLDERS,
        list(tracing._RETIRED),
    )
    exporter_box: list[object] = []

    def fake(env: object, scrubber: object) -> tracing.ReviewTrace:
        trace, exporter = memory_trace(scrub)
        exporter_box.append(exporter)
        return trace

    monkeypatch.setattr(tracing, "trace_from_env", fake)
    tracing._SHARED = None
    tracing._SHARED_ENDPOINT = None
    tracing._HOLDERS = 0
    tracing._RETIRED.clear()
    try:
        view = tracing.shared_trace(
            {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}, scrub
        )
        owner = tracing._SHARED
        assert owner is not None and owner._provider is not None
        view.shutdown()
        assert owner._provider is not None
        with view.lens(LENS):
            pass
        assert any(span.name == "lens" for span in exporter_box[0].get_finished_spans())
    finally:
        if tracing._SHARED is not None and tracing._SHARED is not saved[0]:
            tracing._SHARED.shutdown()
        tracing._SHARED, tracing._SHARED_ENDPOINT, tracing._HOLDERS = saved[:3]
        tracing._RETIRED[:] = saved[3]


def test_a_provider_endpoint_drops_userinfo_and_a_known_host_maps():
    secret = "user:s3cret"
    facts = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider="Amazon Bedrock",
        provider_endpoint=f"https://{secret}@bedrock.example/invoke",
    )
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), facts)).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["llm.provider"] == "aws"
    assert attrs["atlas.provider"] == "Amazon Bedrock"
    assert secret not in attrs["atlas.provider_endpoint"]
    assert attrs["atlas.provider_endpoint"] == "https://bedrock.example/invoke"


def test_a_regional_vertex_slug_maps_and_userinfo_stays_off_the_name():
    facts = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider="google-vertex/europe",
        provider_endpoint="https://user@bedrock.example/a@b",
    )
    named = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider="team@amazon.com",
        provider_endpoint="https://h.example/a@b",
    )
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            model = trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), facts))
            model.turn(TurnRequest("p", (), ()))
            trace.wrap_model(_Model(FinalReply("b", Decimal("0.01")), named)).turn(
                TurnRequest("q", (), ())
            )
    finally:
        trace.shutdown()
    spans = [s for s in exporter.get_finished_spans() if s.name == "completion"]
    regional, plain = _attrs(spans[0]), _attrs(spans[1])
    assert regional["llm.provider"] == "google"
    assert regional["atlas.provider"] == "google-vertex/europe"
    assert regional["atlas.provider_endpoint"] == "https://bedrock.example/a@b"
    assert plain["llm.provider"] == "team@amazon.com"
    assert plain["atlas.provider"] == "team@amazon.com"
    assert plain["atlas.provider_endpoint"] == "https://h.example/a@b"


def test_an_unencoded_at_in_userinfo_is_stripped_through_the_last_at():
    facts = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider="amazon-bedrock",
        provider_endpoint="https://us@er:pass@host.example/",
    )
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), facts)).turn(
                TurnRequest("p", (), ())
            )
    finally:
        trace.shutdown()
    attrs = _attrs(
        next(s for s in exporter.get_finished_spans() if s.name == "completion")
    )
    assert attrs["atlas.provider_endpoint"] == "https://host.example/"
    assert "pass" not in attrs["atlas.provider_endpoint"]


def test_a_bare_userinfo_endpoint_is_dropped_and_a_region_stays():
    bare = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider="amazon-bedrock",
        provider_endpoint="user:pass@host.example",
    )
    region = CallFacts(
        "m",
        1,
        1,
        None,
        "stop",
        None,
        provider="amazon-bedrock",
        provider_endpoint="us-east-1",
    )
    trace, exporter = memory_trace(scrub)
    try:
        with trace.lens(LENS):
            trace.wrap_model(_Model(FinalReply("a", Decimal("0.01")), bare)).turn(
                TurnRequest("p", (), ())
            )
            trace.wrap_model(_Model(FinalReply("b", Decimal("0.01")), region)).turn(
                TurnRequest("q", (), ())
            )
    finally:
        trace.shutdown()
    spans = [s for s in exporter.get_finished_spans() if s.name == "completion"]
    dropped, kept = _attrs(spans[0]), _attrs(spans[1])
    assert "atlas.provider_endpoint" not in dropped
    assert "pass" not in "".join(str(value) for value in dropped.values())
    assert kept["atlas.provider_endpoint"] == "us-east-1"


def test_a_bearer_collector_token_is_scrubbed_without_its_prefix(monkeypatch):
    from atlas_reviewer.tracing import opening_trace

    token = fake_token("zq", 24)
    for prefix in ("Bearer ", "bearer ", "Basic ", "token ", "Bearer  "):
        monkeypatch.setenv("ATLAS_OTEL_HEADERS", f"Authorization={prefix}{token}")
        result = BridgeResult(
            "grep",
            "{}",
            Status.FAILED,
            RepoText("body"),
            redact("tool failed " + token),
            0,
            4,
            0,
            False,
            0.1,
        )
        trace, exporter = memory_trace(lambda text: text, bodies=True)
        view = opening_trace(trace, lambda text: text)
        try:
            with view.lens(LENS):
                view.wrap_model(
                    _Model(FinalReply("answer " + token, Decimal("0.01")))
                ).turn(TurnRequest("prompt " + token, (), ()))
                view.wrap_bridge(_Bridge(result)).call("grep", {"pattern": token})
        finally:
            trace.shutdown()
        rendered = ""
        for span in exporter.get_finished_spans():
            rendered += span.status.description or ""
            rendered += json.dumps(
                {key: str(value) for key, value in _attrs(span).items()}
            )
        assert token not in rendered, prefix
        assert "prompt " in rendered


def test_a_tool_error_is_scrubbed_before_it_is_cut():
    token = fake_token("zq", 24)
    prefix = "a" * 177
    result = BridgeResult(
        "grep",
        "{}",
        Status.FAILED,
        RepoText("body"),
        redact(prefix + token),
        0,
        4,
        0,
        False,
        0.1,
    )
    trace, exporter = memory_trace(lambda text: redact(text, (token,)).text)
    try:
        with trace.lens(LENS):
            trace.wrap_bridge(_Bridge(result)).call("grep", {})
    finally:
        trace.shutdown()
    error = _attrs(next(s for s in exporter.get_finished_spans() if s.name == "tool"))[
        "atlas.tool.error"
    ]
    assert token not in error
    assert token[:7] not in error


def test_shutdown_shared_leaves_a_held_provider_and_drops_a_stopped_one(monkeypatch):
    from atlas_reviewer import tracing

    saved = (
        tracing._SHARED,
        tracing._SHARED_ENDPOINT,
        tracing._HOLDERS,
        list(tracing._RETIRED),
    )
    built: list[int] = []

    def fake(env: object, scrubber: object) -> tracing.ReviewTrace:
        built.append(1)
        trace, _exporter = memory_trace(scrub)
        return trace

    monkeypatch.setattr(tracing, "trace_from_env", fake)
    tracing._SHARED = None
    tracing._SHARED_ENDPOINT = None
    tracing._HOLDERS = 0
    tracing._RETIRED.clear()
    try:
        env = {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}
        tracing.acquire_shared()
        tracing.shared_trace(env, scrub)
        owner = tracing._SHARED
        assert owner is not None
        flushed: list[str] = []
        owner.flush = lambda: flushed.append("flush")  # type: ignore[method-assign]
        tracing.shutdown_shared()
        assert flushed == ["flush"]
        assert tracing._SHARED is owner
        tracing.release_shared()
        tracing.shutdown_shared()
        assert tracing._SHARED is None
        assert tracing._SHARED_ENDPOINT is None
        tracing.shared_trace(env, scrub)
        assert built == [1, 1]
    finally:
        if tracing._SHARED is not None and tracing._SHARED is not saved[0]:
            tracing._SHARED.shutdown()
        tracing._SHARED, tracing._SHARED_ENDPOINT, tracing._HOLDERS = saved[:3]
        tracing._RETIRED[:] = saved[3]


def test_shutdown_shared_flushes_a_retired_provider_a_review_still_holds():
    """With a holder, the retired provider is flushed and stays retired.

    A ``shutdown_shared`` that flushed only ``_SHARED`` would leave
    ``old`` unflushed. One that shut the retired provider down, or
    cleared ``_RETIRED``, would stop export under the review that holds
    it, or leave ``release_shared`` nothing to shut down.
    """
    from atlas_reviewer import tracing

    saved = (
        tracing._SHARED,
        tracing._SHARED_ENDPOINT,
        tracing._HOLDERS,
        list(tracing._RETIRED),
    )
    calls: list[str] = []

    def stub(name: str) -> tracing.ReviewTrace:
        trace, _exporter = memory_trace(scrub)
        trace.flush = lambda: calls.append(f"{name} flush")  # type: ignore[method-assign]
        trace.shutdown = lambda: calls.append(f"{name} shutdown")  # type: ignore[method-assign]
        return trace

    old, new = stub("old"), stub("new")
    tracing._SHARED = new
    tracing._SHARED_ENDPOINT = "https://phoenix.internal"
    tracing._HOLDERS = 0
    tracing._RETIRED[:] = [old]
    try:
        tracing.acquire_shared()
        tracing.shutdown_shared()
        assert sorted(calls) == ["new flush", "old flush"]
        assert tracing._SHARED is new
        assert tracing._RETIRED == [old]
        tracing.release_shared()
        assert calls[2:] == ["old shutdown"]
        assert tracing._RETIRED == []
    finally:
        tracing._SHARED, tracing._SHARED_ENDPOINT, tracing._HOLDERS = saved[:3]
        tracing._RETIRED[:] = saved[3]


def test_a_later_caller_gets_its_own_bodies_setting(monkeypatch):
    from atlas_reviewer import tracing

    saved = (
        tracing._SHARED,
        tracing._SHARED_ENDPOINT,
        tracing._HOLDERS,
        list(tracing._RETIRED),
    )

    def fake(env: object, scrubber: object) -> tracing.ReviewTrace:
        trace, _exporter = memory_trace(lambda text: text, bodies=False)
        return trace

    monkeypatch.setattr(tracing, "trace_from_env", fake)
    tracing._SHARED = None
    tracing._SHARED_ENDPOINT = None
    tracing._HOLDERS = 0
    tracing._RETIRED.clear()
    try:
        endpoint = {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}
        off = tracing.shared_trace(endpoint, lambda text: text)
        on = tracing.shared_trace(
            {**endpoint, "ATLAS_OTEL_EXPORT_BODIES": "1"}, lambda text: text
        )
        assert off._bodies is False
        assert on._bodies is True
    finally:
        if tracing._SHARED is not None and tracing._SHARED is not saved[0]:
            tracing._SHARED.shutdown()
        tracing._SHARED, tracing._SHARED_ENDPOINT, tracing._HOLDERS = saved[:3]
        tracing._RETIRED[:] = saved[3]


def test_a_processor_without_a_bounded_flush_fails_closed():
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    trace, _exporter = memory_trace(scrub)
    processor = BatchSpanProcessor(_exporter)
    try:
        processor._batch_processor.shutdown(timeout_millis=1)
    finally:
        processor.shutdown()
    trace._processor = object()
    with pytest.raises(RuntimeError, match="bounded flush"):
        trace.shutdown()


def test_a_dead_collector_does_not_hold_process_exit():
    import os
    import socket
    import subprocess
    import sys
    import threading
    import time

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    port = sock.getsockname()[1]
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        sock.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _addr = sock.accept()
            except TimeoutError:
                continue
            held.append(conn)

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    code = (
        "from atlas_reviewer.tracing import opening_trace\n"
        "trace = opening_trace(None, lambda text: text)\n"
        "with trace.review('o/r', 1, 'abc'):\n"
        "    pass\n"
    )
    env = os.environ.copy()
    env["ATLAS_OTEL_ENDPOINT"] = f"http://127.0.0.1:{port}"
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            timeout=15,
            check=False,
            capture_output=True,
        )
    finally:
        # The join comes before any close: the accept loop times out every
        # 0.2s, so it observes `stop` within that bound -- closing the
        # listening socket while the thread sat inside `accept()` would
        # instead raise `OSError: [Errno 9] Bad file descriptor` in the
        # thread and surface as a PytestUnhandledThreadExceptionWarning,
        # which the pytest config turns into an error. If the thread ever
        # fails to stop within the bound, the closes below still run and
        # the error filter -- not this test's assertions -- is what turns
        # the hang into a visible failure.
        stop.set()
        thread.join(timeout=10)
        sock.close()
        for conn in held:
            conn.close()
    elapsed = time.perf_counter() - started
    assert completed.returncode == 0, completed.stderr
    assert elapsed < 2.5


def test_two_callers_share_one_provider_and_a_hold_blocks_shutdown(monkeypatch):
    from atlas_reviewer import tracing

    saved = (
        tracing._SHARED,
        tracing._SHARED_ENDPOINT,
        tracing._HOLDERS,
        list(tracing._RETIRED),
    )
    built: list[object] = []

    def fake(env: dict[str, str], scrubber: object) -> tracing.ReviewTrace:
        built.append(env.get("ATLAS_OTEL_ENDPOINT", ""))
        trace, _exporter = memory_trace(scrub)
        return trace

    monkeypatch.setattr(tracing, "trace_from_env", fake)
    tracing._SHARED = None
    tracing._SHARED_ENDPOINT = None
    tracing._HOLDERS = 0
    tracing._RETIRED.clear()
    shut: list[str] = []
    try:
        import threading

        env = {"ATLAS_OTEL_ENDPOINT": "https://phoenix.internal"}
        barrier = threading.Barrier(2)

        def once() -> None:
            barrier.wait()
            tracing.shared_trace(env, scrub)

        threads = [threading.Thread(target=once) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert built == ["https://phoenix.internal"]
        tracing.acquire_shared()
        first = tracing._SHARED
        assert first is not None
        first.shutdown = lambda: shut.append("first")  # type: ignore[method-assign]
        tracing.shared_trace({"ATLAS_OTEL_ENDPOINT": "https://other.example"}, scrub)
        assert shut == []
        tracing.release_shared()
        assert shut == ["first"]
    finally:
        tracing._SHARED, tracing._SHARED_ENDPOINT, tracing._HOLDERS = saved[:3]
        tracing._RETIRED[:] = saved[3]


# ------------------------------------------------- Sprite setup spans


def _setup_event(
    phase: str,
    step: str,
    *,
    duration: float = 1.0,
    fields: dict[str, object] | None = None,
    status: str = "ok",
    error: str = "",
):
    return Event(1, phase, step, status, 0.0, duration, fields or {}, error)


def _setup_sink(trace):
    from atlas_reviewer.tracing import TelemetrySpanSink

    return TelemetrySpanSink(trace.tracer, scrub)


def test_setup_events_become_spans_with_their_timings_and_fields():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("create", "create sprite", fields={"attempt": 1}))
    sink.emit(_setup_event("egress", "set deny-all", fields={"rules": 1}))
    sink.emit(_setup_event("exec", "toolchain extract", fields={"stage": "toolchain"}))
    sink.emit(_setup_event("unpack", "tar -xzf", duration=2.0))
    trace.shutdown()
    by_name = {span.name: span for span in exporter.get_finished_spans()}
    assert set(by_name) == {
        "create sprite",
        "set deny-all",
        "toolchain extract",
        "tar -xzf",
    }
    create = by_name["create sprite"]
    attrs = _attrs(create)
    assert attrs["openinference.span.kind"] == "CHAIN"
    assert attrs["atlas.phase"] == "create"
    assert attrs["atlas.attempt"] == 1
    assert by_name["tar -xzf"].end_time - by_name["tar -xzf"].start_time == 2 * 10**9


def test_setup_exec_stages_bridge_staging_and_probe_become_spans():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(
        _setup_event("exec", "collection probe", fields={"stage": "bridge staging"})
    )
    sink.emit(_setup_event("exec", "stdin round-trip", fields={"stage": "probe"}))
    trace.shutdown()
    names = {span.name for span in exporter.get_finished_spans()}
    assert names == {"collection probe", "stdin round-trip"}


def test_events_beyond_setup_mirror_too():
    """The pre-model phases a lens span otherwise hides are not only the
    runner's setup: the body's execs and tools and the teardown mirror
    too, so nothing on the critical path is unnamed."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("model", "diff part 1 of 1"))
    sink.emit(_setup_event("tool", "python-compileall"))
    sink.emit(_setup_event("exec", "tool run", fields={"stage": "bridge"}))
    sink.emit(_setup_event("exec", "poll", fields={"stage": "session"}))
    sink.emit(_setup_event("lens", "not run"))
    sink.emit(_setup_event("destroy", "outcome"))
    trace.shutdown()
    names = {span.name for span in exporter.get_finished_spans()}
    assert names == {
        "diff part 1 of 1",
        "python-compileall",
        "tool run",
        "poll",
        "not run",
        "outcome",
    }


def test_a_failed_setup_event_makes_an_errored_span():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(
        _setup_event(
            "create",
            "create sprite",
            status="error",
            error="create / create sprite failed: Sprites HTTP 500",
        )
    )
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == (
        "create / create sprite failed: Sprites HTTP 500"
    )


def test_a_span_mirrored_under_a_lens_span_carries_the_lens_name():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    try:
        with trace.review("example-org/example-app", 7, "abc"), trace.lens(LENS):
            sink.emit(_setup_event("create", "create sprite"))
    finally:
        trace.shutdown()
    spans = {span.name: span for span in exporter.get_finished_spans()}
    assert spans["create sprite"].parent.span_id == spans["lens"].context.span_id
    assert spans["lens"].parent.span_id == spans["review"].context.span_id
    assert _attrs(spans["create sprite"])["atlas.lens"] == LENS


def test_a_setup_span_secret_shaped_field_value_is_scrubbed():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("create", "create sprite", fields={"note": SECRET}))
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert "[REDACTED:" in _attrs(span)["atlas.note"]


def test_a_thread_started_from_a_context_target_shares_the_reviews_trace():
    """A thread inherits no span context, so an event recorded on one used
    to land in an orphan one-span trace. A target built through
    `context_target` runs under the context the creating thread held --
    the probe threads' shape."""
    import threading

    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    seen: list[str] = []

    def record() -> None:
        sink.emit(_setup_event("destroy", "outcome"))
        seen.append("done")

    try:
        with trace.review("example-org/example-app", 7, "abc") as review:
            review_id = review.trace_id()
            thread = threading.Thread(target=context_target(record))
            thread.start()
            thread.join(5)
    finally:
        trace.shutdown()
    assert seen == ["done"]
    (span,) = [s for s in exporter.get_finished_spans() if s.name == "outcome"]
    assert format(span.context.trace_id, "032x") == review_id


def test_a_field_named_phase_or_lens_cannot_overwrite_the_phase_or_lens():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    try:
        with trace.review("example-org/example-app", 7, "abc"), trace.lens(LENS):
            sink.emit(
                _setup_event("create", "create sprite", fields={"phase": "spoof", "lens": "spoof"})
            )  # fmt: skip
    finally:
        trace.shutdown()
    (span,) = [s for s in exporter.get_finished_spans() if s.name == "create sprite"]
    attrs = _attrs(span)
    assert attrs["atlas.phase"] == "create"
    assert attrs["atlas.lens"] == LENS


def test_an_endpoint_field_value_drops_its_userinfo():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(
        _setup_event(
            "create",
            "create sprite",
            fields={"endpoint": "https://user:secret@host.example/v1/sprites"},
        )
    )
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert _attrs(span)["atlas.endpoint"] == "https://host.example/v1/sprites"


def test_a_tool_phase_event_is_a_tool_span():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("tool", "python-compileall"))
    sink.emit(_setup_event("exec", "toolchain extract", fields={"stage": "toolchain"}))
    trace.shutdown()
    by_name = {span.name: span for span in exporter.get_finished_spans()}
    assert _attrs(by_name["python-compileall"])["openinference.span.kind"] == "TOOL"
    assert _attrs(by_name["toolchain extract"])["openinference.span.kind"] == "CHAIN"


def test_a_review_level_lens_decision_event_names_its_lens():
    """The review-level records -- the delta review's `lens decision`
    events -- run under no lens span, so the event's own `lens` field is
    what says which lens the span is about; without it, N identically
    named spans would be indistinguishable on the trace. The reserved
    `phase` name stays the event's own even there: a field of that name
    cannot supply the attribute outside a lens span either."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(
        _setup_event(
            "delta review",
            "lens decision",
            fields={"lens": LENS, "decision": "reuse", "cites_delta": True, "phase": "spoof"},
        )
    )  # fmt: skip
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    attrs = _attrs(span)
    assert attrs["atlas.lens"] == LENS
    assert attrs["atlas.decision"] == "reuse"
    assert attrs["atlas.cites_delta"] is True
    assert attrs["atlas.phase"] == "delta review"


def test_a_secret_shaped_step_name_is_scrubbed_before_it_names_a_span():
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("setup", f"setup file {fake_token('ghp_')}.txt"))
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert "ghp_" not in span.name
    assert "[REDACTED:" in span.name


def test_an_error_status_without_text_still_makes_an_errored_span():
    """`_history_note` records `status=ERROR` with no error text -- the
    reason rides a field -- and its span must still be errored."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("history", "acquisition", status="error"))
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code == StatusCode.ERROR
    assert not span.status.description


def test_error_text_under_an_ok_status_is_not_an_errored_span():
    """The upload fallback's fs/write-unavailable note carries error text
    under the default OK status: informational, not a failure."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(
        _setup_event(
            "upload", "fs/write unavailable", fields={"http_status": 404},
            error="Sprites HTTP 404 for PUT",
        )
    )  # fmt: skip
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code != StatusCode.ERROR
    # The note is kept, as an attribute: dropping the `elif event.error`
    # branch leaves the span with no trace of the text and fails here.
    assert span.attributes["atlas.error_note"] == "Sprites HTTP 404 for PUT"


def test_an_ok_event_s_error_note_is_scrubbed_and_cut_to_the_error_length():
    """The note is event text like any other the span carries: a secret in
    it is redacted before it is set, and it is cut to the status
    description's length. Setting the raw `event.error` fails the first
    two asserts; dropping the cut fails the last."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(
        _setup_event("upload", "fs/write unavailable", error=f"PUT {SECRET} " + "x" * 400)
    )  # fmt: skip
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    note = span.attributes["atlas.error_note"]
    assert SECRET not in note
    assert "[REDACTED:" in note
    assert len(note) == 200


def test_an_errored_event_carries_its_text_as_the_status_not_as_a_note():
    """Under ERROR the text is the status description only. An
    unconditional `atlas.error_note` would repeat it on every failed span
    that has text and fails here."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("create", "create sprite", status="error", error="boom"))
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert span.status.status_code == StatusCode.ERROR
    assert span.status.description == "boom"
    assert "atlas.error_note" not in span.attributes


def test_an_event_field_cannot_stand_in_for_the_error_note():
    """`error_note` is a reserved field name: an event with no error text
    and a field of that name sets no `atlas.error_note`, so the attribute
    is only ever the event's own error text. Removing the name from the
    reserved set passes the field through and fails here."""
    trace, exporter = memory_trace(scrub)
    sink = _setup_sink(trace)
    sink.emit(_setup_event("upload", "put", fields={"error_note": "from a field"}))
    trace.shutdown()
    (span,) = exporter.get_finished_spans()
    assert "atlas.error_note" not in span.attributes


def test_the_fleet_prepare_spans_land_in_the_review_trace():
    """The base prepare runs on the fleet's own thread, which inherits no
    span context: its spans were their own orphan trace, and the
    review's trace held no record of the prepare -- which is where the
    2026-12-09 live review's failing task hold sat, invisible in the
    trace that was kept. The fleet captures the review's context at
    `start`, so the prepare's events mirror into the review's own
    trace."""
    from atlas_reviewer.bridge_staging import SourceTrees
    from atlas_reviewer.fakes import MemoryLedger
    from atlas_reviewer.fleet import ReviewFleet
    from atlas_reviewer.source_archive import UnpackLimits
    from atlas_reviewer.telemetry import Telemetry
    from atlas_reviewer.tracing import TelemetrySpanSink

    from .agentic import TOP
    from .helpers import FakeClock, LocalSprites, source_tarball

    trace, exporter = memory_trace(lambda text: text)
    sink = TelemetrySpanSink(trace.tracer, lambda text: text)
    trees = SourceTrees(
        source_tarball({"calc.py": b"def total():\n"}, TOP),
        source_tarball({"calc.py": b"def total():\n"}, TOP),
        "0" * 40,
        "1" * 40,
    )
    fleet = ReviewFleet(
        LocalSprites(),
        MemoryLedger(),
        clock=FakeClock(),
        base_name="cqa-rev-20261209-010000-base",
        telemetry=Telemetry(FakeClock(), None, scrub=lambda text: text, mirror=sink),
    )
    try:
        with trace.review("example-org/example-app", 7, "abc") as review:
            review_id = review.trace_id()
            fleet.start(
                trees=trees,
                root="/tmp/atlas-fleet-trace-test",
                unpack=UnpackLimits(max_archive_bytes=10),
                deadline_s=600.0,
            )
            # `base()` waits on the prepare thread -- the spans that
            # thread records must land in this trace, where a live
            # prepare's progress and failure both have to be readable.
            assert fleet.base() is not None
    finally:
        fleet.dispose()
        trace.shutdown()
    assert review_id
    spans = exporter.get_finished_spans()
    mirrored = {span.name for span in spans}
    assert "create sprite" in mirrored, mirrored
    (create,) = [s for s in spans if s.name == "create sprite"]
    assert format(create.context.trace_id, "032x") == review_id
