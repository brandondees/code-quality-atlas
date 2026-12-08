# SPDX-License-Identifier: MIT
"""The Sprites 2 beta adapter, driven through a recording transport.
No test here touches the network; the shapes are the beta OpenAPI
document's (version 2026-12-01) and the beta behaviors the adapter's
docstring cites."""

import json

from atlas_reviewer.ports import BoundaryError, RateLimitedError
from atlas_reviewer.runner import DENY_ALL, EXIT_MARKER
from atlas_reviewer.sprites2 import Sprites2Client

from .helpers import Recorder, ok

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
    t = Recorder(ok({"name": NAME, "config": {"max_ram_gb": 4.0}}))
    try:
        Sprites2Client(t, "t").set_memory_limit(NAME, 1024)
    except BoundaryError as exc:
        assert "mismatched cap" in str(exc)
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
