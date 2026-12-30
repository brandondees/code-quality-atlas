# SPDX-License-Identifier: MIT
"""The Sprites 2 beta adapter, driven through a recording transport.
No test here touches the network; the shapes are the beta OpenAPI
document's (version 2026-12-01) and the beta behaviors the adapter's
docstring cites."""

import hashlib
import json
import subprocess

import pytest

from atlas_reviewer.clock import SystemClock
from atlas_reviewer.ports import (
    BoundaryError,
    NotFoundError,
    RateLimitedError,
    RefusedError,
)
from atlas_reviewer.runner import (
    _DIGEST_RE,
    DENY_ALL,
    EXIT_MARKER,
    decode_exec_output,
    exec_argv,
    parse_exit,
    strip_start,
)
from atlas_reviewer.sprites2 import Sprites2Client

from .helpers import UNREADABLE_BODIES, FakeClock, Recorder, ok

API_S = "https://api.sprites.dev"
NAME = "cqa-rev-20261207-220000-abcdef"


def ndjson(*events: dict, request_id: str | None = None):
    body = ("\n".join(json.dumps(e) for e in events) + "\n").encode()
    headers = {"Content-Type": "application/x-ndjson"}
    if request_id is not None:
        headers["X-Request-Id"] = request_id
    return ok(body=body, headers=headers)


def exec_result(exit_status=0, stdout="", stderr="", **extra) -> dict:
    return {
        "type": "exec",
        "exit_status": exit_status,
        "stdout": stdout,
        "stderr": stderr,
        **extra,
    }


def test_every_request_carries_the_beta_header():
    t = Recorder(
        ok(status=201),
        ok({"rules": list(DENY_ALL)}),
        ok(status=204),
        ok(status=204),
    )
    sc = Sprites2Client(t, "org2/secret")
    sc.create(NAME)
    sc.set_network_policy(NAME, DENY_ALL)
    sc.delete(NAME)
    sc.exists(NAME)
    assert len(t.requests) == 4
    for _method, _url, headers, _body, _window, _max in t.requests:
        assert headers["Sprites-Api-Beta"] == "2026-12-01"
        assert headers["Authorization"] == "Bearer org2/secret"


def test_create_sends_the_name_and_the_memory_config():
    t = Recorder(ok(status=201))
    Sprites2Client(t, "t").create(NAME)
    method, url, _headers, body, window, _max = t.requests[0]
    assert (method, url) == ("POST", f"{API_S}/v1/sprites")
    assert json.loads(body) == {"name": NAME, "config": {"max_ram_gb": 1.0}}
    assert window.total_s == 600.0


def test_exec_without_stdin_sends_the_json_argv_form_and_marks_the_exit():
    t = Recorder(
        ndjson(
            {"type": "exec_status", "status": "accepted"},
            {"type": "stdout", "data": "partial"},
            exec_result(
                exit_status=0, stdout="__ATLAS_START__\nhello\n", stderr="warn\n"
            ),
        )
    )
    out = Sprites2Client(t, "t").exec(NAME, ("/bin/sh", "-c", "echo hello"), b"", 5.0)
    method, url, req_headers, req_body, _window, _max = t.requests[0]
    assert (method, url) == ("POST", f"{API_S}/v1/sprites/{NAME}/exec")
    assert req_headers["Content-Type"] == "application/json"
    assert json.loads(req_body) == {"argv": ["/bin/sh", "-c", "echo hello"]}
    text = out.decode()
    assert "hello" in text and "warn" in text
    assert f"{EXIT_MARKER}0\n" in text


def _framed(script: str) -> tuple[int | None, str]:
    """What the runner reads of ``script``, run in the runner's own wrapper,
    its two streams answered apart as Sprites 2 answers them."""
    argv = exec_argv(script, 0)
    done = subprocess.run(argv, capture_output=True, text=True, check=False)
    reply = exec_result(
        exit_status=done.returncode, stdout=done.stdout, stderr=done.stderr
    )
    out = Sprites2Client(Recorder(ndjson(reply)), "t").exec(NAME, argv, b"", 5.0)
    return parse_exit(strip_start(decode_exec_output(out)))


@pytest.mark.parametrize(
    ("script", "read"),
    [
        ("echo 'sha256sum: no such file' >&2; false", (1, "sha256sum: no such file")),
        ("echo out; echo err >&2; false", (1, "out\nerr")),
        # Output with no newline at its end puts the marker on its line.
        ("printf out; printf err >&2; false", (1, "out\nerr")),
        ("printf out; false", (1, "out")),
        ("echo __ATLAS_EXIT__=0 >&2; false", (1, "__ATLAS_EXIT__=0")),
        ("true", (0, "")),
    ],
)
def test_a_framed_command_keeps_its_stderr_and_its_status(script, read):
    """#1513: stderr came after the exit marker, where nothing reads it, so
    a failure was reported with no reason."""
    assert _framed(script) == read


def test_a_digest_read_back_with_a_warning_still_reads(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"x")
    code, text = _framed(f"echo 'locale: cannot set LC_ALL' >&2; sha256sum {path}")
    found = _DIGEST_RE.search(text)
    assert code == 0 and found is not None
    assert found.group(1) == hashlib.sha256(b"x").hexdigest()
    assert "cannot set LC_ALL" in text


def test_exec_with_stdin_uses_the_binary_stream_form_and_returns_it_raw():
    t = Recorder(
        ok(body=b"raw out", headers={"Content-Type": "application/octet-stream"})
    )
    out = Sprites2Client(t, "t").exec(NAME, ("sh", "-c", "cat"), b"payload", 5.0)
    _method, url, _headers, req_body, _window, _max = t.requests[0]
    assert url.startswith(f"{API_S}/v1/sprites/{NAME}/exec?")
    assert "stdin=true" in url
    assert req_body == b"payload"
    assert out == b"raw out"


def test_an_error_inside_a_200_exec_stream_fails_after_the_last_line():
    t = Recorder(
        ndjson(
            {"type": "exec_status", "status": "accepted"},
            {"type": "error", "error": {"code": "exec_failed", "message": "boom"}},
            exec_result(exit_status=1),
            request_id="req-1",
        )
    )
    try:
        Sprites2Client(t, "t").exec(NAME, ("false",), b"", 5.0)
    except BoundaryError as exc:
        assert "exec_failed" in str(exc) and "boom" in str(exc)
        assert exc.endpoint.startswith("POST ")
        assert exc.request_id == "req-1"
    else:
        raise AssertionError("the in-stream error did not raise")


def test_a_truncated_exec_result_fails_closed():
    t = Recorder(ndjson(exec_result(exit_status=0, truncated=True)))
    try:
        Sprites2Client(t, "t").exec(NAME, ("true",), b"", 5.0)
    except BoundaryError as exc:
        assert "truncated" in str(exc)
    else:
        raise AssertionError("the truncated answer did not raise")


def test_a_result_without_an_exit_status_leaves_no_marker():
    t = Recorder(ndjson({"type": "exec", "stdout": "out\n", "stderr": ""}))
    out = Sprites2Client(t, "t").exec(NAME, ("true",), b"", 5.0)
    assert EXIT_MARKER not in out.decode()


def test_a_stream_that_ends_without_a_result_fails_closed():
    t = Recorder(ndjson({"type": "exec_status", "status": "accepted"}))
    try:
        Sprites2Client(t, "t").exec(NAME, ("true",), b"", 5.0)
    except BoundaryError as exc:
        assert "without a result" in str(exc)
    else:
        raise AssertionError("the resultless stream did not raise")


def test_a_non_json_stream_line_fails_closed():
    t = Recorder(
        ok(body=b"not json\n", headers={"Content-Type": "application/x-ndjson"})
    )
    try:
        Sprites2Client(t, "t").exec(NAME, ("true",), b"", 5.0)
    except BoundaryError:
        pass
    else:
        raise AssertionError("the garbage line did not raise")


@pytest.mark.parametrize("body", UNREADABLE_BODIES, ids=["deep", "long-integer"])
@pytest.mark.parametrize(
    "call",
    [
        lambda client: client.exec(NAME, ("true",), b"", 5.0),
        lambda client: client.delete(NAME),
    ],
    ids=["exec", "delete"],
)
def test_a_stream_line_the_parser_refuses_fails_closed(call, body):
    """Issue #1530: neither line raises a `JSONDecodeError`."""
    t = Recorder(ok(body=body, headers={"Content-Type": "application/x-ndjson"}))
    with pytest.raises(BoundaryError, match="is not JSON"):
        call(Sprites2Client(t, "t"))


@pytest.mark.parametrize(
    "body",
    [*UNREADABLE_BODIES, b'{"config": {"max_ram_gb": 1' + b"0" * 400 + b"}}"],
    ids=["deep", "long-integer", "past-a-float"],
)
def test_an_unreadable_memory_record_fails_closed(body):
    with pytest.raises(BoundaryError, match="GiB"):
        Sprites2Client(Recorder(ok(body=body)), "t").set_memory_limit(NAME, 1024)


def test_a_rate_limited_create_carries_its_retry_after():
    t = Recorder(
        ok(
            {"error": "rate limited", "retryable": True},
            status=429,
            headers={"Retry-After": "7"},
        )
    )
    try:
        Sprites2Client(t, "t").create(NAME)
    except RateLimitedError as exc:
        assert exc.retry_after == 7.0
    else:
        raise AssertionError("the 429 did not raise")


def test_set_memory_limit_verifies_the_created_config():
    t = Recorder(ok({"name": NAME, "config": {"max_ram_gb": 1.0}}))
    Sprites2Client(t, "t").set_memory_limit(NAME, 1024)
    t = Recorder(
        ok(
            {"name": NAME, "config": {"max_ram_gb": 4.0}},
            headers={"X-Request-Id": "req-mem"},
        )
    )
    try:
        Sprites2Client(t, "t").set_memory_limit(NAME, 1024)
    except BoundaryError as exc:
        assert "mismatched cap" in str(exc)
        # The mismatch is a Sprites failure like any other: the read-back's
        # endpoint and the response's request id ride the error, so the
        # service's failure relay carries it instead of dropping it.
        assert exc.endpoint.startswith("GET ")
        assert f"{API_S}/v1/sprites/{NAME}" in exc.endpoint
        assert exc.request_id == "req-mem"
    else:
        raise AssertionError("the mismatched memory did not raise")


def test_write_and_policy_and_delete_shapes():
    t = Recorder(
        ok({"path": "/x", "size": 3, "mode": "0644"}),
        ok({"rules": list(DENY_ALL)}),
        ok(status=204),
    )
    sc = Sprites2Client(t, "t")
    assert sc.write_file(NAME, "/x", b"abc") == 3
    assert sc.get_network_policy(NAME) == {"rules": list(DENY_ALL)}
    sc.delete(NAME)
    method, url, _headers, _body, _window, _max = t.requests[2]
    assert (method, url) == (
        "DELETE",
        f"{API_S}/v1/sprites/{NAME}?stream=true",
    )


def test_a_delete_that_answers_200_outside_the_stream_form_fails_closed():
    """A 200 that is not the NDJSON stream form carries no answer the
    adapter can act on, so it is not a delete done: the adapter fails
    closed rather than reporting a cleanup nothing confirmed."""
    t = Recorder(ok(body=b"deleted", headers={"Content-Type": "text/plain"}))
    try:
        Sprites2Client(t, "t").delete(NAME)
    except BoundaryError as exc:
        assert "outside its stream form" in str(exc)
        assert exc.endpoint.startswith("DELETE ")
    else:
        raise AssertionError("the non-stream 200 did not raise")


def test_a_delete_that_answers_200_with_an_empty_body_fails_closed():
    """A 200 with an empty body is not a 204: without the stream's own
    `sprite_deleted` event there is no confirmation, so the adapter
    fails closed."""
    t = Recorder(ok(body=b"", headers={"Content-Type": "application/x-ndjson"}))
    try:
        Sprites2Client(t, "t").delete(NAME)
    except BoundaryError as exc:
        assert "sprite_deleted" in str(exc)
    else:
        raise AssertionError("the empty-body 200 did not raise")


def test_a_delete_that_answers_an_error_stream_fails_closed():
    """A delete that answers 200 with an NDJSON error event did not
    delete: the adapter raises instead of reporting a cleanup that never
    happened -- a cleanup believed verified is the worst place to fail
    open."""
    t = Recorder(
        ok(
            body=b'{"type": "error", "error": {"code": "delete_failed", "message": "busy"}}\n',
            headers={"Content-Type": "application/x-ndjson"},
        )
    )
    try:
        Sprites2Client(t, "t").delete(NAME)
    except BoundaryError as exc:
        assert "delete_failed" in str(exc)
        assert exc.endpoint.startswith("DELETE ")
    else:
        raise AssertionError("the failed delete did not raise")


def test_a_delete_stream_without_sprite_deleted_fails_closed():
    """A 200 delete stream that ends without a `sprite_deleted` event is
    not an answer: the adapter fails closed rather than reporting a
    cleanup the stream never confirmed."""
    t = Recorder(ndjson({"type": "sprite_status", "status": "stopping"}))
    try:
        Sprites2Client(t, "t").delete(NAME)
    except BoundaryError as exc:
        assert "sprite_deleted" in str(exc)
        assert exc.endpoint.startswith("DELETE ")
    else:
        raise AssertionError("the resultless delete stream did not raise")


def test_an_in_stream_error_carries_the_events_own_request_id():
    """An in-stream error's own request id -- the one its body carries --
    rides on the raised error even when the response's headers carry
    none, capped like every other request id."""
    t = Recorder(
        ndjson(
            {
                "type": "error",
                "error": {
                    "code": "exec_failed",
                    "message": "boom",
                    "request_id": "event-side-id",
                },
            },
            request_id="req-1",
        )
    )
    try:
        Sprites2Client(t, "t").exec(NAME, ("false",), b"", 5.0)
    except BoundaryError as exc:
        assert exc.request_id == "event-side-id"
    else:
        raise AssertionError("the in-stream error did not raise")


def test_a_wrapped_failing_command_keeps_the_wrappers_status():
    """One framing contract for both adapters: when the runner's own
    wrapper framed the command, its in-band marker already carries the
    wrapped script's status -- the framed shell's own exit is the last
    `echo`, not the script's -- so the adapter adds no marker of its own
    and the runner's `parse_exit` reads the script's failure, not the
    framing's success."""
    from atlas_reviewer.runner import parse_exit

    wrapped_failure = b"__ATLAS_START__\nbefore\n__ATLAS_EXIT__=1\n"
    t = Recorder(
        ndjson(
            {"type": "exec_status", "status": "accepted"},
            exec_result(exit_status=0, stdout=wrapped_failure.decode(), stderr=""),
        )
    )
    out = Sprites2Client(t, "t").exec(NAME, ("/bin/sh", "-c", "false"), b"", 5.0)
    status, text = parse_exit(out.decode())
    assert status == 1
    assert text.count(EXIT_MARKER) == 0
    assert out.decode().count(f"{EXIT_MARKER}") == 1


def test_a_wrapped_successful_command_stays_successful():
    """The wrapped success case: the wrapper's own zero survives the
    single-marker contract, and the adapter adds no second marker whose
    zero would be indistinguishable from the script's."""
    from atlas_reviewer.runner import parse_exit

    t = Recorder(
        ndjson(
            {"type": "exec_status", "status": "accepted"},
            exec_result(
                exit_status=0,
                stdout="__ATLAS_START__\nhi\n__ATLAS_EXIT__=0\n",
                stderr="",
            ),
        )
    )
    out = Sprites2Client(t, "t").exec(NAME, ("/bin/sh", "-c", "true"), b"", 5.0)
    status, _text = parse_exit(out.decode())
    assert status == 0
    assert out.decode().count(f"{EXIT_MARKER}") == 1


def test_an_unwrapped_call_still_carries_the_apis_exit_status():
    """Without the runner's wrapper there is no in-band carrier, so the
    adapter's own marker is what hands the API's exit status to the one
    exit parse both adapters serve."""
    from atlas_reviewer.runner import parse_exit

    t = Recorder(
        ndjson(
            {"type": "exec_status", "status": "accepted"},
            exec_result(exit_status=3, stdout="out\n", stderr=""),
        )
    )
    out = Sprites2Client(t, "t").exec(NAME, ("/bin/true",), b"", 5.0)
    status, text = parse_exit(out.decode())
    assert status == 3
    assert "out" in text
    assert text.count(EXIT_MARKER) == 0


def test_an_exec_parser_failure_carries_the_response_evidence():
    """A truncated result, a non-JSON line and a resultless stream are
    Sprites failures like any other: each raises with the endpoint and
    the response's request id attached, so the service's failure relay
    carries them instead of dropping them."""
    for stream in (
        ndjson(
            exec_result(exit_status=0, stdout="partial", truncated=True),
            request_id="req-9",
        ),
        ok(
            body=b"not json\n",
            headers={"Content-Type": "application/x-ndjson", "X-Request-Id": "req-9"},
        ),
        ndjson({"type": "exec_status", "status": "accepted"}, request_id="req-9"),
    ):
        t = Recorder(stream)
        try:
            Sprites2Client(t, "t").exec(NAME, ("/bin/true",), b"", 5.0)
        except BoundaryError as exc:
            assert exc.endpoint.startswith("POST ")
            assert exc.request_id == "req-9"
        else:
            raise AssertionError("the parser failure did not raise")


def test_checkpoint_creates_with_the_named_id_and_reads_it_back():
    stream = ndjson(
        {"type": "sprite_status", "status": "booting"},
        {"type": "info", "data": "  ID: review"},
        {"type": "complete", "data": "checkpoint complete"},
    )
    t = Recorder(
        stream,
        ok({"id": "review", "create_time": "2026-12-07T22:00:00Z"}),
    )
    got = Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0)
    assert got == "review"
    first, second = t.requests
    assert first[0] == "POST" and first[1] == f"{API_S}/v1/sprites/{NAME}/checkpoint"
    assert json.loads(first[3]) == {"id": "review"}
    assert second[0] == "GET"
    assert second[1] == f"{API_S}/v1/sprites/{NAME}/checkpoints/review"


def test_a_checkpoint_error_in_the_stream_fails():
    t = Recorder(
        ndjson(
            {"type": "error", "error": {"code": "checkpoint_busy", "message": "busy"}}
        )
    )
    try:
        Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0)
    except BoundaryError as exc:
        assert "checkpoint_busy" in str(exc)
    else:
        raise AssertionError("the checkpoint error did not raise")


@pytest.mark.parametrize("lost", ["dropped", 502])
def test_a_checkpoint_whose_answer_was_lost_is_read_back_and_not_resent(lost):
    """Issue #1530: the server may have made it before the answer was lost."""
    absent = ok({"id": "review"}, status=404)
    for read_back, found in ((ok({"id": "review"}), True), (absent, False)):
        t = Recorder(*([] if lost == "dropped" else [ok(status=lost)]), read_back)
        if lost == "dropped":
            t.stream = _drops(t)
        client = Sprites2Client(t, "t")
        if found:
            assert client.checkpoint(NAME, "review", 60.0) == "review"
        else:
            with pytest.raises(BoundaryError) as failed:
                client.checkpoint(NAME, "review", 60.0)
            # The lost answer is the failure, not the read-back's 404.
            assert type(failed.value) is BoundaryError
            assert failed.value.endpoint.startswith("POST ")
        assert [request[0] for request in t.requests] == ["POST", "GET"]


def _drops(t):
    """The transport `t`, with every POST sent and its answer lost."""
    answered = t.stream

    def stream(method, url, headers, body, window, max_bytes=None):
        if method != "POST":
            return answered(method, url, headers, body, window, max_bytes)
        t.requests.append((method, url, dict(headers), body, window, max_bytes))
        raise BoundaryError("the connection dropped")

    return stream


def test_a_refused_checkpoint_is_not_read_back():
    for status, error in ((429, RateLimitedError), (403, RefusedError)):
        t = Recorder(ok(status=status))
        with pytest.raises(error):
            Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0)
        assert len(t.requests) == 1


@pytest.mark.parametrize(
    "operation, method, path",
    [
        (lambda c: c.create(NAME), "POST", "/v1/sprites"),
        (lambda c: c.exec(NAME, ("true",), b"", 5.0), "POST", f"/{NAME}/exec"),
        (lambda c: c.delete(NAME), "DELETE", f"/{NAME}"),
        (lambda c: c.fork(NAME, "review", f"{NAME}-f", 5.0), "POST", f"/{NAME}/fork"),
        (lambda c: c.keep_awake(NAME, 1000), "POST", f"/{NAME}/keep-awake"),
    ],
    ids=["create", "exec", "delete", "fork", "keep-awake"],
)
def test_a_transport_failure_names_the_operations_endpoint(operation, method, path):
    """No response arrived: the endpoint is still named, no status invented."""
    dropped = BoundaryError("the connection dropped")

    class _Reset:
        def stream(self, *_args, **_kwargs):
            raise dropped

    with pytest.raises(BoundaryError) as failed:
        operation(Sprites2Client(_Reset(), "t"))
    assert failed.value is dropped
    assert failed.value.endpoint.startswith(f"{method} {API_S}/v1/sprites")
    assert failed.value.endpoint.endswith(path)
    assert failed.value.http_status is None


@pytest.fixture
def clock(monkeypatch):
    """The adapter's clock, which every retry's wait moves."""
    clock = FakeClock()
    monkeypatch.setattr(SystemClock, "monotonic", lambda self: clock.t)
    monkeypatch.setattr("atlas_reviewer.runner._sleep", clock.advance)
    return clock


def _made():
    return ndjson({"type": "complete", "data": "done"})


@pytest.mark.parametrize("sent", [200, 502])
@pytest.mark.parametrize("busy", [429, 502])
def test_a_busy_read_back_is_read_again_and_the_checkpoint_kept(clock, sent, busy):
    """Issue #1530: one busy answer here also threw the prepared base away."""
    answer = _made() if sent == 200 else ok(status=sent)
    t = Recorder(answer, ok(status=busy), ok({"id": "review"}))
    assert Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0) == "review"
    assert [request[0] for request in t.requests] == ["POST", "GET", "GET"]


def test_the_read_back_stays_inside_the_checkpoints_own_window(clock):
    """The send may use up its whole window, and the read-back still has a turn."""
    t = Recorder(
        ok(status=502), ok(status=429, headers={"Retry-After": "5"}), ok(status=404)
    )
    answered = t.stream

    def slow(method, url, headers, body, window, max_bytes=None):
        clock.advance(window.total_s if method == "POST" else 1.0)
        return answered(method, url, headers, body, window, max_bytes)

    t.stream = slow
    with pytest.raises(BoundaryError):
        Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0)
    send, first, second = (request[4].total_s for request in t.requests)
    assert send < 60.0
    assert first == 60.0 - send
    assert 0 < second <= first - 6.0


@pytest.mark.parametrize("retry_after", ["1", "60"])
def test_a_rate_limited_read_back_does_not_ask_for_a_second_checkpoint(
    clock, retry_after
):
    """A 429 tells the caller that nothing was done, and here it was."""
    busy = ok(status=429, headers={"Retry-After": retry_after})
    t = Recorder(_made(), *[busy] * 20)
    with pytest.raises(BoundaryError) as failed:
        Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0)
    assert not isinstance(failed.value, RateLimitedError)
    assert failed.value.http_status == 429
    assert [request[0] for request in t.requests].count("POST") == 1
    assert clock.t < 60.0


def test_a_checkpoint_that_read_back_absent_fails_closed():
    t = Recorder(ndjson({"type": "complete", "data": "done"}), ok(status=404))
    try:
        Sprites2Client(t, "t").checkpoint(NAME, "review", 60.0)
    except NotFoundError:
        pass
    else:
        raise AssertionError("the absent checkpoint did not raise")


def test_fork_sends_the_checkpoint_and_the_new_name_and_returns_the_sprite():
    t = Recorder(
        ndjson(
            {"type": "sprite_status", "status": "booting"},
            {
                "type": "fork",
                "sprite_name": "cqa-rev-fork",
                "sprite": {"name": "cqa-rev-fork"},
            },
        )
    )
    got = Sprites2Client(t, "t").fork(NAME, "review", "cqa-rev-fork", 60.0)
    assert got == "cqa-rev-fork"
    method, url, _headers, req_body, _window, _max = t.requests[0]
    assert (method, url) == ("POST", f"{API_S}/v1/sprites/{NAME}/fork")
    assert json.loads(req_body) == {"id": "review", "new_sprite_name": "cqa-rev-fork"}


def test_a_fork_stream_without_a_fork_event_fails_closed():
    """A fork stream that ends without a `fork` event did not fork: the
    adapter fails closed instead of returning a name nothing
    confirmed."""
    t = Recorder(ndjson({"type": "sprite_status", "status": "booting"}))
    try:
        Sprites2Client(t, "t").fork(NAME, "review", "cqa-rev-fork", 60.0)
    except BoundaryError as exc:
        assert "did not answer" in str(exc)
        assert exc.endpoint.startswith("POST ")
    else:
        raise AssertionError("the fork-less stream did not raise")


def test_a_fork_event_naming_another_sprite_fails_closed():
    """A `fork` event that names a Sprite other than the one the review
    asked for is a stream this adapter does not act on: the returned
    name is the request's own, so a foreign answer fails closed."""
    t = Recorder(
        ndjson(
            {
                "type": "fork",
                "sprite_name": "cqa-someone-elses-fork",
                "sprite": {"name": "cqa-someone-elses-fork"},
            },
        )
    )
    try:
        Sprites2Client(t, "t").fork(NAME, "review", "cqa-rev-fork", 60.0)
    except BoundaryError as exc:
        assert "cqa-rev-fork" in str(exc)
    else:
        raise AssertionError("the foreign fork event did not raise")


def test_a_fork_error_in_the_stream_fails():
    t = Recorder(
        ndjson(
            {"type": "error", "error": {"code": "fork_limit", "message": "too deep"}}
        )
    )
    try:
        Sprites2Client(t, "t").fork(NAME, "review", "cqa-rev-fork", 60.0)
    except BoundaryError as exc:
        assert "fork_limit" in str(exc)
    else:
        raise AssertionError("the fork error did not raise")


def test_keep_awake_sends_the_lease():
    t = Recorder(ok({}))
    Sprites2Client(t, "t").keep_awake(NAME, 600_000)
    method, url, _headers, req_body, _window, _max = t.requests[0]
    assert (method, url) == ("POST", f"{API_S}/v1/sprites/{NAME}/keep-awake")
    assert json.loads(req_body) == {"duration_ms": 600_000}


def test_the_fork_operations_are_the_adapters_own_not_the_inherited_refusals():
    """A `Sprites2Client` answers checkpoint, fork and keep-awake with
    its own request shapes, never the Sprites 1 client's refusal -- if
    the adapter's own methods are lost, this fails before any fork flow
    runs against a backend that cannot serve it."""
    import inspect

    from atlas_reviewer.sprites_api import SpritesClient

    for operation in ("checkpoint", "fork", "keep_awake"):
        assert hasattr(Sprites2Client, operation), operation
        assert getattr(Sprites2Client, operation) is not getattr(
            SpritesClient, operation
        ), operation
        assert "RefusedError" not in inspect.getsource(
            getattr(Sprites2Client, operation)
        ), operation


def test_the_beta_backend_names_its_wakefulness_and_settle_rechecks():
    """The two markers the wakefulness strategy and the destroy
    verification read: the beta's wakefulness is the control-plane lease
    (its guest Tasks POST fails), and its deletes lag their own
    existence check -- the re-check count the runner's bounded settle
    schedule spends before declaring a destroy NOT verified."""
    from atlas_reviewer.ports import WAKEFULNESS_LEASE, WAKEFULNESS_TASKS
    from atlas_reviewer.sprites_api import SpritesClient

    assert Sprites2Client.wakefulness == WAKEFULNESS_LEASE
    assert Sprites2Client.delete_settle_rechecks == 3
    assert SpritesClient.wakefulness == WAKEFULNESS_TASKS
    assert not hasattr(SpritesClient, "delete_settle_rechecks")


def test_the_wakefulness_of_an_api_defaults_to_the_tasks_path():
    """An api that names no wakefulness -- a fake, a local runner, an
    object that is not an adapter at all -- reads as the Tasks path, the
    behavior everything existing was built with; an unknown value fails
    toward it too."""
    from atlas_reviewer.ports import WAKEFULNESS_LEASE, WAKEFULNESS_TASKS
    from atlas_reviewer.runner import wakefulness_of

    class Bare:
        pass

    class Unknown:
        wakefulness = "vibes"

    assert wakefulness_of(Bare()) == WAKEFULNESS_TASKS
    assert wakefulness_of(Unknown()) == WAKEFULNESS_TASKS
    assert wakefulness_of(Sprites2Client(Recorder(ok({})), "t")) == (WAKEFULNESS_LEASE)
