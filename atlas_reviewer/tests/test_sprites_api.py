# SPDX-License-Identifier: MIT
"""The live Sprites adapter, driven through a recording transport.
No test here touches the network."""

import hashlib
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import pytest

from atlas_reviewer.fakes import PAYLOAD_RE
from atlas_reviewer.http import StreamWindow, UrllibStreamingTransport
from atlas_reviewer.ports import (
    BoundaryError,
    NotFoundError,
    RateLimitedError,
    RefusedError,
)
from atlas_reviewer.runner import (
    DENY_ALL,
    DETACHED_LAUNCH_TAG,
    DETACHED_POLL_BUDGET_S,
    DETACHED_POLL_TAG,
    DETACHED_RC_TAG,
    HOLD_SOCKET_TAG,
)
from atlas_reviewer.sprites_api import (
    CREATE_WINDOW_S,
    EXEC_STDIN_MAX_BYTES,
    REQUEST_ID_MAX_CHARS,
    SpritesClient,
    exec_request,
)

from .helpers import SOURCE_TARBALL, UNREADABLE_BODIES, Recorder, fake_token, ok

API_S = "https://api.sprites.dev"
NAME = "cqa-rev-20261106-230000-abcdef"
# RFC 9110 dates: one in the future the clock can read, one already past.
_HTTP_DATE = "Wed, 21 Oct 2115 07:28:00 GMT"
_PAST_DATE = "Wed, 21 Oct 2015 07:28:00 GMT"


def test_sprites_client_request_shapes():
    t = Recorder(
        *[ok(status=201)],
        ok(status=204),
        ok({"rules": list(DENY_ALL)}),
        ok(status=204),
        ok(body=b"out"),
    )
    sc = SpritesClient(t, "org/1/secret")
    sc.create(NAME)
    sc.set_network_policy(NAME, DENY_ALL)
    assert sc.get_network_policy(NAME) == {"rules": [{"action": "deny", "domain": "*"}]}
    sc.set_memory_limit(NAME, 1024)
    assert sc.exec(NAME, ("sh", "-c", "echo hi"), b"stdin", 5.0) == b"out"
    methods_paths = [(r[0], r[1].split("?")[0]) for r in t.requests]
    assert methods_paths == [
        ("POST", "https://api.sprites.dev/v1/sprites"),
        ("POST", f"https://api.sprites.dev/v1/sprites/{NAME}/policy/network"),
        ("GET", f"https://api.sprites.dev/v1/sprites/{NAME}/policy/network"),
        ("POST", f"https://api.sprites.dev/v1/sprites/{NAME}/policy/resources"),
        ("POST", f"https://api.sprites.dev/v1/sprites/{NAME}/exec"),
    ]
    assert json.loads(t.requests[1][3]) == {
        "rules": [{"action": "deny", "domain": "*"}]
    }
    assert json.loads(t.requests[3][3]) == {"memory": {"limit_mb": 1024}}
    assert [r[4] for r in t.requests[:4]] == [
        StreamWindow(CREATE_WINDOW_S),
        StreamWindow(30.0),
        StreamWindow(30.0),
        StreamWindow(30.0),
    ]
    assert t.requests[2][3] is None
    exec_request = t.requests[4]
    assert exec_request[1].endswith("/exec?cmd=sh&cmd=-c&cmd=echo+hi&stdin=true")
    assert exec_request[2]["Content-Type"] == "application/octet-stream"
    assert exec_request[2]["Content-Length"] == "5"
    assert exec_request[3] == b"stdin"
    assert exec_request[4] == StreamWindow(5.0, None)


def test_create_sends_wait_for_capacity_and_uses_the_longer_window():
    """CreateSpriteRequest's `wait_for_capacity`: the server holds the
    request while it waits for capacity instead of failing at once, so
    the create's own window is the capacity horizon, not the general
    control window -- and never shorter than that window either."""
    t = Recorder(ok(status=201))
    SpritesClient(t, "t").create(NAME)
    method, url, _headers, body, window, _ = t.requests[0]
    assert (method, url) == ("POST", "https://api.sprites.dev/v1/sprites")
    assert json.loads(body) == {"name": NAME, "wait_for_capacity": True}
    assert window == StreamWindow(CREATE_WINDOW_S)


def test_the_create_window_never_shrinks_below_the_general_one():
    t = Recorder(ok(status=201))
    SpritesClient(t, "t", timeout_s=300.0).create(NAME)
    assert t.requests[0][4] == StreamWindow(300.0)


def test_sprites_exec_without_input_has_the_same_shape_with_an_empty_body():
    t = Recorder(ok(body=b"out"))
    SpritesClient(t, "t").exec(NAME, ("true",), b"", 5.0, first_byte_s=2.0)
    method, url, headers, body, window, _ = t.requests[0]
    assert (method, body, window) == ("POST", b"", StreamWindow(5.0, 2.0))
    assert url.endswith("/exec?cmd=true&stdin=true")
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Length"] == "0"


def test_exec_request_is_the_only_shape_and_uses_no_env_dir_path_or_tty():
    with_input = exec_request(API_S, f"/v1/sprites/{NAME}", ("sh", "-c", "x"), b"ab")
    without = exec_request(API_S, f"/v1/sprites/{NAME}", ("sh", "-c", "x"), b"")
    for request in (with_input, without):
        keys = [k for k, _ in parse_qsl(urlsplit(request.url).query)]
        assert keys == ["cmd", "cmd", "cmd", "stdin"]
        assert set(request.headers) == {"Content-Type", "Content-Length", "Connection"}
        assert request.headers["Content-Length"] == str(len(request.body))
    assert (with_input.body, without.body) == (b"ab", b"")


def test_sprites_exec_http_errors_are_checked_like_other_calls():
    with pytest.raises(NotFoundError):
        SpritesClient(Recorder(ok(status=404)), "t").exec(NAME, ("true",), b"", 5.0)
    with pytest.raises(BoundaryError, match="HTTP 500"):
        SpritesClient(Recorder(ok(status=500)), "t").exec(NAME, ("true",), b"", 5.0)


def test_a_failed_response_names_its_evidence_on_the_error():
    """The evidence an incident is reconstructed from: the endpoint, the
    status, and the request id the response named -- on the error itself,
    so the failure telemetry records it whatever call failed."""
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(
            Recorder(ok(status=500, headers={"Fly-Request-Id": "01ABC"})),
            "t",
        ).exec(NAME, ("true",), b"", 5.0)
    exc = caught.value
    assert exc.http_status == 500
    assert exc.request_id == "01ABC"
    assert exc.endpoint == f"POST {API_S}/v1/sprites/{NAME}/exec"
    assert "request id 01ABC" in str(exc)


@pytest.mark.parametrize(
    "headers", [{"fly-request-id": "a"}, {"X-Request-Id": "b"}, {"request-id": "c"}]
)
def test_the_request_id_header_is_read_by_any_of_its_names(headers):
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(Recorder(ok(status=503, headers=headers)), "t").create(NAME)
    assert caught.value.request_id == next(iter(headers.values()))


def test_a_response_without_a_request_id_header_leaves_it_empty():
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(Recorder(ok(status=503)), "t").create(NAME)
    assert caught.value.request_id == ""
    assert caught.value.http_status == 503
    assert caught.value.endpoint == f"POST {API_S}/v1/sprites"


def test_an_error_body_s_retryable_field_rides_the_error():
    """The MessageError body's own `retryable` -- the server's word on
    whether the same request may succeed -- travels on the raised error,
    for the retry loops to honor over the status."""
    body = json.dumps({"error": "control plane unavailable", "retryable": False})
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(Recorder(ok(status=503, body=body.encode())), "t").create(NAME)
    assert caught.value.retryable is False

    body = json.dumps({"error": "busy", "retryable": True})
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(Recorder(ok(status=503, body=body.encode())), "t").create(NAME)
    assert caught.value.retryable is True


@pytest.mark.parametrize(
    "body", [b'{"error": "no such field"}', b"gateway timeout", b""]
)
def test_an_error_body_without_a_readable_retryable_leaves_it_none(body):
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(Recorder(ok(status=503, body=body)), "t").create(NAME)
    assert caught.value.retryable is None


def test_an_oversized_request_id_header_is_capped_not_echoed_whole():
    """A hostile proxy's oversized header does not land verbatim in the
    error's text, an event, or a stderr line."""
    hostile = "x" * 500
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(
            Recorder(ok(status=503, headers={"fly-request-id": hostile})), "t"
        ).create(NAME)
    assert caught.value.request_id == "x" * REQUEST_ID_MAX_CHARS
    assert hostile not in str(caught.value)
    assert hostile not in caught.value.request_id


def test_a_refusal_and_a_missing_resource_carry_the_evidence_too():
    with pytest.raises(RefusedError) as refused:
        SpritesClient(Recorder(ok(status=409)), "t").create(NAME)
    assert refused.value.http_status == 409
    assert refused.value.endpoint == f"POST {API_S}/v1/sprites"
    with pytest.raises(NotFoundError) as missing:
        SpritesClient(Recorder(ok(status=404)), "t").get_network_policy(NAME)
    assert missing.value.http_status == 404


def test_a_rate_limited_response_keeps_its_retry_after_beside_the_evidence():
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(
            Recorder(ok(status=429, headers={"Retry-After": "45"})), "t"
        ).create(NAME)  # fmt: skip
    assert caught.value.retry_after == 45.0
    assert caught.value.http_status == 429


def test_a_transport_failure_names_the_endpoint_without_a_status():
    """A reset connection or an SSL read cut short raised before any
    response arrived: the endpoint is still named, the status is not
    invented."""

    class _Reset:
        def stream(self, *_args, **_kwargs):
            raise BoundaryError(
                f"POST {API_S}/v1/sprites failed: [Errno 104] Connection reset by peer"
            )

    with pytest.raises(BoundaryError) as caught:
        SpritesClient(_Reset(), "t").create(NAME)
    assert caught.value.endpoint == f"POST {API_S}/v1/sprites"
    assert caught.value.http_status is None
    assert caught.value.request_id == ""


def test_a_transport_failure_on_an_exec_names_the_exec_endpoint_too():
    class _Reset:
        def stream(self, *_args, **_kwargs):
            raise BoundaryError(
                f"POST {API_S}/v1/sprites/{NAME}/exec failed: "
                "[Errno 104] Connection reset by peer"
            )

    with pytest.raises(BoundaryError) as caught:
        SpritesClient(_Reset(), "t").exec(NAME, ("true",), b"", 5.0)
    assert caught.value.endpoint == f"POST {API_S}/v1/sprites/{NAME}/exec"
    assert caught.value.http_status is None


def test_a_transport_failure_on_a_file_write_names_the_write_endpoint():
    class _Reset:
        def stream(self, *_args, **_kwargs):
            raise BoundaryError("the connection dropped")

    with pytest.raises(BoundaryError) as caught:
        SpritesClient(_Reset(), "t").write_file(NAME, "/tmp/f", b"x")
    assert caught.value.endpoint.startswith(f"PUT {API_S}/v1/sprites/{NAME}/fs/write")
    assert caught.value.http_status is None


@pytest.mark.parametrize("status", [400, 409, 422])
def test_a_create_answered_with_a_4xx_is_refused(status):
    with pytest.raises(RefusedError, match=f"HTTP {status}"):
        SpritesClient(Recorder(ok(status=status)), "t").create(NAME)


def test_a_create_answered_with_429_is_a_typed_rate_limit():
    with pytest.raises(RateLimitedError, match="HTTP 429"):
        SpritesClient(Recorder(ok(status=429)), "t").create(NAME)


def test_a_429s_retry_after_seconds_are_carried_on_the_error():
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(
            Recorder(ok(status=429, headers={"Retry-After": "45"})), "t"
        ).create(NAME)  # fmt: skip
    assert caught.value.retry_after == 45.0


def test_a_retry_after_header_is_read_regardless_of_case():
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(
            Recorder(ok(status=429, headers={"retry-after": "45"})), "t"
        ).create(NAME)  # fmt: skip
    assert caught.value.retry_after == 45.0


def test_a_garbage_retry_after_is_none_not_a_crash():
    """`²` is a Latin-1 byte `http.client` decodes as-is; `isdigit` accepts
    it and `float` refuses it, so the parser must fall back to None rather
    than raise out of the response check."""
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(
            Recorder(ok(status=429, headers={"Retry-After": "²"})), "t"
        ).create(NAME)
    assert caught.value.retry_after is None


def test_a_retry_after_http_date_is_read_against_the_clock():
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(
            Recorder(ok(status=429, headers={"Retry-After": _HTTP_DATE})), "t"
        ).create(NAME)  # fmt: skip
    assert caught.value.retry_after is not None and caught.value.retry_after > 0


def test_a_retry_after_in_the_past_is_no_wait():
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(
            Recorder(ok(status=429, headers={"Retry-After": _PAST_DATE})), "t"
        ).create(NAME)  # fmt: skip
    assert caught.value.retry_after == 0.0


@pytest.mark.parametrize("header", [None, "soon", "-5", "", "²", "٤٥"])
def test_an_unreadable_retry_after_is_none(header):
    headers = {} if header is None else {"Retry-After": header}
    with pytest.raises(RateLimitedError) as caught:
        SpritesClient(Recorder(ok(status=429, headers=headers)), "t").create(NAME)
    assert caught.value.retry_after is None


def test_a_create_answered_with_a_5xx_is_not_a_refusal():
    with pytest.raises(BoundaryError) as caught:
        SpritesClient(Recorder(ok(status=503)), "t").create(NAME)
    assert not isinstance(caught.value, RefusedError)


@pytest.mark.parametrize(
    "argv,stdin,match",
    [
        ((), b"", "at least one cmd"),
        (("cat",), b"x" * (EXEC_STDIN_MAX_BYTES + 1), "over the documented"),
    ],
)
def test_sprites_exec_refuses_before_sending(argv, stdin, match):
    t = Recorder()
    with pytest.raises(BoundaryError, match=match):
        SpritesClient(t, "t").exec(NAME, argv, stdin, 5.0)
    assert t.requests == []


def test_sprites_delete_and_exists():
    t = Recorder(ok(status=204), ok(status=404), ok(), ok(status=500))
    sc = SpritesClient(t, "org/1/secret")
    sc.delete(NAME)
    assert (t.requests[0][0], t.requests[0][3]) == ("DELETE", None)
    assert sc.exists(NAME) is False
    assert sc.exists(NAME) is True
    with pytest.raises(BoundaryError):
        sc.exists(NAME)


def test_sprites_client_refuses_to_touch_sprites_it_did_not_name():
    sc = SpritesClient(Recorder(), "org/1/secret")
    for call in (sc.create, sc.delete, sc.exists):
        with pytest.raises(BoundaryError, match="refusing"):
            call("web-terminal")


@pytest.mark.parametrize("body", [b"nope", b"[]", b'{"a": "\xff"}', *UNREADABLE_BODIES])
def test_sprites_policy_read_back_must_be_an_object(body):
    with pytest.raises(BoundaryError):
        SpritesClient(Recorder(ok(body=body)), "t").get_network_policy(NAME)


# The handler trickles a response for _TRICKLE_S and only then sets
# `finished`; a bounded call returns with it still unset, so no assertion
# here is a wall-clock bound.
_TRICKLE_S = 3.0


class _TrickleHandler(BaseHTTPRequestHandler):
    def _trickle(self):
        try:
            self.wfile.write(b"HTTP/1.0 204 No Content\r\nX-Slow: ")
            for _ in range(int(_TRICKLE_S / 0.05)):
                self.wfile.write(b"a")
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b"\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            return
        self.server.finished.set()  # type: ignore[attr-defined]

    do_DELETE = do_GET = _trickle

    def log_message(self, *args):
        pass


@pytest.fixture
def trickling_sprites():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _TrickleHandler)
    srv.finished = threading.Event()  # type: ignore[attr-defined]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    client = SpritesClient(
        UrllibStreamingTransport(allowed_schemes=frozenset({"http"})),
        "t",
        api_url=f"http://127.0.0.1:{srv.server_address[1]}",
        timeout_s=0.3,
    )
    yield client, srv.finished
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("call", ["delete", "exists"])
def test_a_trickled_control_plane_response_cannot_outlast_the_client_timeout(
    trickling_sprites, call
):
    """A socket timeout restarts on every byte, so a DELETE or existence
    check trickled a byte at a time could hold cleanup -- and the lock
    the watchdog and final destroy share -- open indefinitely."""
    client, finished = trickling_sprites
    with pytest.raises(BoundaryError, match="within 0.3s"):
        getattr(client, call)(NAME)
    assert not finished.is_set()


class _SpritesServer:
    """Answers a whole review over the real `SpritesClient`, recording every
    request the client builds."""

    def __init__(self):
        self.requests = []
        self.control_headers = []
        self.streams = []
        self.writes = []
        self.files = {}
        self.deleted = False
        self.base = f"{API_S}/v1/sprites/{NAME}"
        self.detached_answer = ""

    def _control(self, method, path, window, body, headers=None):
        self.requests.append((method, path, window, body))
        self.control_headers.append(dict(headers or {}))
        if method == "DELETE":
            self.deleted = True
            return ok(status=204)
        if method == "GET" and path == self.base:
            return ok(status=404 if self.deleted else 200)
        if method == "GET":
            return ok({"rules": list(DENY_ALL)})
        return ok(status=204)

    def stream(self, method, url, headers, body, window, max_bytes=None):
        path = url.split("?")[0]
        if path.endswith("/fs/write"):
            self.writes.append((method, url, dict(headers), body, window))
            target = dict(parse_qsl(urlsplit(url).query))["path"]
            self.files[target] = body
            return ok({"path": target, "size": len(body), "mode": "0644"})
        if not path.endswith("/exec"):
            return self._control(method, path, window, body, headers)
        self.streams.append((method, url, dict(headers), body, window))
        script = [v for k, v in parse_qsl(urlsplit(url).query) if k == "cmd"][-1]
        if HOLD_SOCKET_TAG in script:
            out = f"{HOLD_SOCKET_TAG}present"
        elif DETACHED_LAUNCH_TAG in script:
            payload = PAYLOAD_RE.search(script)
            inner = payload.group(1) if payload else ""
            self.detached_answer = (
                "atlas-probe:present:python3:/usr/bin/python3:/usr/bin/python3.13\n"
                "atlas-probe:present:sh:/usr/bin/sh:/usr/bin/dash"
                if "atlas-probe" in inner
                else "atlas-python:/usr/bin/python3:3.12.3"
                if "atlas-python" in inner
                else str(len(body))
            )
            out = ""
        elif DETACHED_POLL_TAG in script:
            out = f"{DETACHED_RC_TAG}0\n{self.detached_answer}"
        elif "sha256sum " in script:
            # The upload gate's digest read-back: the digest of the bytes
            # this server holds at the named path, or the exit 1 an
            # absent file's sha256sum gives.
            target = re.search(r"sha256sum (\S+)", script).group(1)
            held = self.files.get(target)
            if held is None:
                return ok(body=b"\x01__ATLAS_START__\n__ATLAS_EXIT__=1\n\x03\x00")
            out = f"{hashlib.sha256(held).hexdigest()}  {target}"
        else:
            out = (
                "atlas-probe:present:python3:/usr/bin/python3:/usr/bin/python3.13\n"
                "atlas-probe:present:sh:/usr/bin/sh:/usr/bin/dash"
                if "atlas-probe" in script
                else "atlas-python:/usr/bin/python3:3.12.3"
                if "atlas-python" in script
                else str(len(body))
            )
        return ok(
            body=f"\x01__ATLAS_START__\n{out}\n__ATLAS_EXIT__=0\n\x03\x00".encode()
        )


def _review_over_http(tools, token="org/1/secret"):
    from atlas_reviewer.clock import SystemClock
    from atlas_reviewer.fakes import MemoryLedger
    from atlas_reviewer.runner import RunnerJob, run_disposable

    server = _SpritesServer()
    outcome = run_disposable(
        SpritesClient(server, token),
        MemoryLedger(),
        RunnerJob(SOURCE_TARBALL, tools),
        name=NAME,
        deadline_s=600.0,
        clock=SystemClock(),
    )
    return server, outcome


def test_every_exec_in_a_review_is_built_the_same_way():
    """D28: the tool check and unpack worked live and the tool version
    exec hung. Every exec, whatever its stage, must leave the client in
    one shape: same query keys, headers, minimal `env -i` + `sh -c` wrapper
    and EOF rule. D29: no `dir`/`env` query parameter either; the
    wrapper alone sets the environment."""
    from atlas_reviewer.runner import (
        DEFAULT_TOOLS,
        FIRST_FRAME_BUDGET_S,
        MINIMAL_ENV,
        START_MARKER,
        STDIN_SEND_MIN_BYTES_S,
        TRIVIAL_TOOL,
    )

    server, outcome = _review_over_http((*DEFAULT_TOOLS, TRIVIAL_TOOL))
    assert outcome.report.status.value == "completed"
    # The compileall tool's execs are budgeted past the gateway window, so
    # each is a launch and a poll; the trivial tool's are in-band. The
    # detached execs' holds ride among them: the once-per-run socket
    # probe, then a create and a delete per detached exec.
    assert len(server.streams) == 19
    for method, url, headers, body, window in server.streams:
        query = parse_qsl(urlsplit(url).query)
        argv = [v for k, v in query if k == "cmd"]
        assert method == "POST"
        assert [k for k, _ in query] == ["cmd"] * 8 + ["stdin"]
        assert dict(query)["stdin"] == "true"
        assert set(headers) == {
            "Authorization", "User-Agent", "Content-Type", "Content-Length", "Connection",
        }  # fmt: skip
        assert headers["Content-Type"] == "application/octet-stream"
        assert headers["Content-Length"] == str(len(body))
        assert argv[:7] == ["/usr/bin/env", "-i", *MINIMAL_ENV, "/bin/sh", "-c"]
        assert argv[7].startswith(f"echo {START_MARKER}; ")
        assert argv[7].endswith("; echo __ATLAS_EXIT__=$?")
        feed = f"head -c {len(body)} | {{ " if body else "{ "
        assert argv[7].startswith(f"echo {START_MARKER}; {feed}")
        # A detached launcher closes its background group's stdin too,
        # so its wrapper carries a second `</dev/null`.
        assert argv[7].count("</dev/null") >= (0 if body else 1)
        # Every exec carries a first-byte window (issue #1010); one
        # carrying a body gets the first-frame budget grown by its
        # body's floor-rate send time, the response not starting before
        # the body lands.
        if body:
            assert window.first_byte_s == FIRST_FRAME_BUDGET_S + -(
                -len(body) // STDIN_SEND_MIN_BYTES_S
            )
        else:
            assert window.first_byte_s is not None


def test_a_review_runs_python_tools_only_by_the_resolved_absolute_path():
    from atlas_reviewer.runner import DEFAULT_TOOLS

    server, outcome = _review_over_http(DEFAULT_TOOLS)
    scripts = [
        [v for k, v in parse_qsl(urlsplit(s[1]).query) if k == "cmd"][-1]
        for s in server.streams
    ]
    tool_scripts = [s for s in scripts if "compileall" in s or "--version" in s]
    assert len(tool_scripts) == 2
    assert all("/usr/bin/python3 -I " in s for s in tool_scripts)
    assert not any(" python3 " in s or "/.sprite/bin" in s for s in tool_scripts)
    assert outcome.python is not None
    assert outcome.python.path == "/usr/bin/python3"


def test_a_review_sends_each_exec_its_own_budget_not_the_30s_default():
    from atlas_reviewer.runner import (
        FIRST_FRAME_BUDGET_S,
        PROBE_BUDGET_S,
        ToolSpec,
    )
    from atlas_reviewer.sprite_hold import HOLD_BUDGET_S

    tool = ToolSpec(
        "t", "python3", "{python} -I --version", "{python} -I -c pass", timeout_s=120
    )
    server, outcome = _review_over_http((tool,))
    assert outcome.report.cleanup.value == "destroyed (verified absent)"
    windows = [s[4] for s in server.streams]
    # The tool's execs are budgeted past the gateway window, so each
    # request is a launch or a poll at the detached budget; the tool's
    # own budget is the detached wait's bound, never a request's. The
    # detached execs' holds ride among them: the once-per-run socket
    # probe at the probe budget, then each exec's create and delete at
    # the hold budget -- whose own window is the first-frame cap too,
    # the hold budget being the smaller of the two.
    holds = [
        StreamWindow(HOLD_BUDGET_S, HOLD_BUDGET_S),
        StreamWindow(DETACHED_POLL_BUDGET_S, FIRST_FRAME_BUDGET_S),
        StreamWindow(DETACHED_POLL_BUDGET_S, FIRST_FRAME_BUDGET_S),
        StreamWindow(HOLD_BUDGET_S, HOLD_BUDGET_S),
    ]
    assert windows == [
        StreamWindow(PROBE_BUDGET_S, FIRST_FRAME_BUDGET_S),
        StreamWindow(PROBE_BUDGET_S, FIRST_FRAME_BUDGET_S),
        # The upload rides one fs/write request at the client's own
        # control-plane window (recorded in `server.writes`, not here);
        # the exec beside it is the upload's digest read-back, at the
        # probe budget.
        StreamWindow(PROBE_BUDGET_S, FIRST_FRAME_BUDGET_S),
        StreamWindow(PROBE_BUDGET_S, FIRST_FRAME_BUDGET_S),
        *holds,
        # The unpack's post-verdict archive removal is its own in-band
        # exec, at the probe budget like the other small steps.
        StreamWindow(PROBE_BUDGET_S, FIRST_FRAME_BUDGET_S),
        *holds,
        *holds,
    ]
    assert [s[3] for s in server.streams][:3] == [b"", b"", b""]
    # The upload itself is the one fs/write request: the whole tarball as
    # one octet-stream body at the documented write endpoint.
    assert len(server.writes) == 1
    method, url, headers, body, window = server.writes[0]
    assert method == "PUT"
    assert url.endswith("/fs/write?path=%2Ftmp%2Fatlas-source.tar.gz")
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Length"] == str(len(SOURCE_TARBALL))
    assert body == SOURCE_TARBALL
    assert window == StreamWindow(30.0)
    # The create is the one control call on its own longer window
    # (`wait_for_capacity`'s capacity horizon); every other control call
    # rides the general 30s window.
    assert {r[2] for r in server.requests} == {
        StreamWindow(CREATE_WINDOW_S),
        StreamWindow(30.0),
    }


def test_the_write_window_is_the_smaller_of_the_clients_and_the_callers():
    """The write's window is the client's own, clamped by the caller's
    remaining deadline when one is given -- the digest exec beside the
    write is clamped the same way -- and a deadline past means a window
    of zero: a write cannot outlive the wall it runs inside."""
    t = Recorder(
        ok({"path": "/tmp/x", "size": 2, "mode": "0644"}),
        ok({"path": "/tmp/x", "size": 2, "mode": "0644"}),
        ok({"path": "/tmp/x", "size": 2, "mode": "0644"}),
    )
    client = SpritesClient(t, "t", timeout_s=30.0)
    client.write_file(NAME, "/tmp/x", b"ab")
    client.write_file(NAME, "/tmp/x", b"ab", timeout_s=7.0)
    client.write_file(NAME, "/tmp/x", b"ab", timeout_s=600.0)
    assert [r[4] for r in t.requests] == [
        StreamWindow(30.0),
        StreamWindow(7.0),
        StreamWindow(30.0),
    ]


def test_the_write_response_size_is_a_non_negative_integer_not_a_bool():
    """A `size` the body reports is read only as a non-negative integer:
    a boolean -- `isinstance(True, int)` -- and a negative one are not a
    size, and the caller's digest gate decides instead."""
    for body in (
        b'{"path": "/tmp/x", "size": true, "mode": "0644"}',
        b'{"path": "/tmp/x", "size": -1, "mode": "0644"}',
    ):
        t = Recorder(ok(body=body))
        assert SpritesClient(t, "t").write_file(NAME, "/tmp/x", b"ab") is None
    t = Recorder(ok(body=b'{"path": "/tmp/x", "size": 2, "mode": "0644"}'))
    assert SpritesClient(t, "t").write_file(NAME, "/tmp/x", b"ab") == 2


def test_the_token_goes_only_in_the_authorization_header():
    """The credential boundary at the wire: across a whole review, the
    token is never in an exec's URL (its argv), stdin, or any other
    header, nor in a control-plane path or body."""
    from atlas_reviewer.runner import DEFAULT_TOOLS, TRIVIAL_TOOL

    token = fake_token("sprites_")
    server, outcome = _review_over_http((*DEFAULT_TOOLS, TRIVIAL_TOOL), token)
    assert outcome.report.status.value == "completed"
    exec_headers = [s[2] for s in server.streams]
    write_headers = [w[2] for w in server.writes]
    for headers in (*exec_headers, *write_headers, *server.control_headers):
        assert headers["Authorization"] == f"Bearer {token}"
        assert token not in json.dumps(
            {k: v for k, v in headers.items() if k != "Authorization"}
        )
    for _, url, _, body, _ in (*server.streams, *server.writes):
        assert token not in url
        assert token.encode() not in body
    for _, path, _, body in server.requests:
        assert token not in path
        assert body is None or token.encode() not in body


def test_the_create_window_constant_is_pinned_over_the_general_window():
    """The constant is the contract: the capacity horizon the create's own
    429 schedule already waited out, and always above the 30s general
    control window a default client uses, so a held request can never be
    cut shorter than the window it replaced."""
    assert CREATE_WINDOW_S == 120.0
    assert CREATE_WINDOW_S > 30.0


def test_the_no_fork_refusals_are_typed_refusals():
    """The Sprites 1 adapter answers the fork flow's three operations with
    `RefusedError` -- the typed refusal a 4xx carries -- so the fork
    phase's own mapping turns a fork flow mis-selected onto Sprites 1
    into the same `CreateRefusedError` a refused create raises, and the
    review's bounded fallback speaks one dialect."""
    t = Recorder()
    sc = SpritesClient(t, "t")
    with pytest.raises(RefusedError):
        sc.checkpoint(NAME, "review", 5.0)
    with pytest.raises(RefusedError):
        sc.fork(NAME, "review", "cqa-rev-fork", 5.0)
    with pytest.raises(RefusedError):
        sc.keep_awake(NAME, 60_000)
