# SPDX-License-Identifier: MIT
"""The redelivery pass (plan 2026-12-11, slice 2; hourly since #1524): what
GitHub failed to deliver is asked for again, once or twice, and never what
the service itself refused."""

import json
import stat
import threading
from datetime import UTC, datetime

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from atlas_reviewer import service as service_module
from atlas_reviewer.http import HttpResponse
from atlas_reviewer.ports import BoundaryError
from atlas_reviewer.service import ServiceConfig
from atlas_reviewer.service_redeliver import (
    MAX_ATTEMPTS,
    STATE_FILE,
    Delivery,
    Redeliverer,
    app_jwt,
    start_after,
    to_redeliver,
    transient,
)

API = "https://api.github.com"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC).timestamp()


def _d(ident, guid, minutes_ago, code, event="issue_comment"):
    return Delivery(ident, guid, NOW - minutes_ago * 60, code, event)


# ------------------------------------------------------------- the pick


def test_transient_failures_are_no_response_timeouts_busy_and_5xx():
    assert all(transient(c) for c in (0, 408, 429, 500, 502, 503, 504))
    assert not any(transient(c) for c in (200, 202, 301, 400, 401, 404, 411, 413))


def test_a_guid_that_succeeded_once_is_not_redelivered():
    picked = to_redeliver([_d(1, "g", 30, 502), _d(2, "g", 20, 202)], NOW - 3600, {})
    assert picked == []


def test_the_newest_failed_attempt_is_picked_oldest_guid_first():
    deliveries = [
        _d(5, "late", 5, 0),
        _d(1, "early", 50, 503),
        _d(3, "early", 40, 502),
    ]
    picked = to_redeliver(deliveries, NOW - 3600, {})
    assert [(p.guid, p.id) for p in picked] == [("early", 3), ("late", 5)]


def test_a_refusal_the_service_chose_is_not_redelivered():
    # A bad signature or a body too large gets the same answer again.
    assert to_redeliver([_d(1, "g", 5, 401), _d(2, "h", 5, 413)], NOW - 3600, {}) == []


def test_outside_the_window_or_past_the_attempt_cap_is_left():
    deliveries = [_d(1, "old", 120, 502), _d(2, "tried", 5, 502)]
    picked = to_redeliver(deliveries, NOW - 3600, {"tried": MAX_ATTEMPTS})
    assert picked == []


# ------------------------------------------------------------- the pass


class _Transport:
    def __init__(self, pages, redeliver_status=202):
        self.pages = list(pages)
        self.redeliver_status = redeliver_status
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls.append((method, url, dict(headers)))
        if method == "GET":
            body, link = self.pages.pop(0)
            headers_out = {"Link": link} if link else {}
            return HttpResponse(200, headers_out, json.dumps(body).encode())
        if isinstance(self.redeliver_status, Exception):
            raise self.redeliver_status
        return HttpResponse(self.redeliver_status, {}, b"{}")


def _item(ident, guid, minutes_ago, code, event="issue_comment"):
    at = datetime.fromtimestamp(NOW - minutes_ago * 60, UTC)
    return {
        "id": ident,
        "guid": guid,
        "delivered_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "redelivery": False,
        "duration": 0.1,
        "status": "x",
        "status_code": code,
        "event": event,
        "action": "created",
        "installation_id": 1,
        "repository_id": 2,
    }


def _redeliverer(tmp_path, transport, **kw):
    return Redeliverer(
        transport, lambda: "jwt-token", tmp_path, clock=lambda: NOW, **kw
    )


def test_a_pass_asks_for_the_missed_delivery_and_records_it(tmp_path):
    transport = _Transport(
        [([_item(2, "ok", 3, 202), _item(1, "missed", 4, 502)], None)]
    )
    report = _redeliverer(tmp_path, transport).run()
    assert [d.guid for d in report.asked] == ["missed"]
    posts = [c for c in transport.calls if c[0] == "POST"]
    assert [c[1] for c in posts] == [f"{API}/app/hook/deliveries/1/attempts"]
    assert posts[0][2]["Authorization"] == "Bearer jwt-token"
    state = tmp_path / STATE_FILE
    assert stat.S_IMODE(state.stat().st_mode) == 0o600
    assert json.loads(state.read_text())["guids"]["missed"]["count"] == 1


def test_the_attempt_cap_holds_across_boots_even_when_refused(tmp_path):
    # Mutant: only accepted redeliveries counted -- a delivery GitHub
    # keeps refusing would be asked for on every boot.
    for _boot in range(MAX_ATTEMPTS + 1):
        transport = _Transport([([_item(1, "g", 4, 502)], None)], redeliver_status=422)
        _redeliverer(tmp_path, transport).run()
    assert json.loads((tmp_path / STATE_FILE).read_text())["guids"]["g"]["count"] == (
        MAX_ATTEMPTS
    )


def test_a_transport_error_on_one_redelivery_is_a_refusal(tmp_path):
    transport = _Transport(
        [([_item(1, "g", 4, 0)], None)], redeliver_status=BoundaryError("reset")
    )
    report = _redeliverer(tmp_path, transport).run()
    assert report.asked == ()
    assert [(d.guid, s) for d, s in report.refused] == [("g", 0)]


def test_pages_are_followed_until_the_window_ends(tmp_path):
    page1 = (
        [_item(3, "a", 10, 502)],
        f'<{API}/app/hook/deliveries?per_page=100&cursor=x>; rel="next"',
    )
    page2 = (
        [_item(2, "b", 20, 503), _item(1, "c", 600, 502)],
        f'<{API}/app/hook/deliveries?per_page=100&cursor=y>; rel="next"',
    )
    transport = _Transport([page1, page2])
    report = _redeliverer(tmp_path, transport, lookback_s=3600).run()
    gets = [c for c in transport.calls if c[0] == "GET"]
    # The second page reached past the window, so no third is fetched.
    assert len(gets) == 2
    assert [d.guid for d in report.asked] == ["b", "a"]


def test_a_next_link_to_another_host_is_not_followed(tmp_path):
    page = ([_item(1, "a", 1, 202)], '<https://evil.example/x>; rel="next"')
    transport = _Transport([page])
    _redeliverer(tmp_path, transport).run()
    assert len([c for c in transport.calls if c[0] == "GET"]) == 1


def test_the_per_pass_cap_is_reported(tmp_path):
    items = [_item(i, f"g{i}", 5 + i, 502) for i in range(1, 5)]
    report = _redeliverer(tmp_path, _Transport([(items, None)]), max_per_pass=2).run()
    assert len(report.asked) == 2 and report.capped == 2


def test_a_failed_listing_raises(tmp_path):
    class _Refuse(_Transport):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            return HttpResponse(401, {}, b"{}")

    with pytest.raises(BoundaryError):
        _redeliverer(tmp_path, _Refuse([])).run()


def test_an_unreadable_state_file_starts_fresh(tmp_path):
    (tmp_path / STATE_FILE).write_text("{nope")
    report = _redeliverer(tmp_path, _Transport([([_item(1, "g", 4, 502)], None)])).run()
    assert [d.guid for d in report.asked] == ["g"]


def test_malformed_items_are_skipped(tmp_path):
    page = [
        {
            "id": "1",
            "guid": "g",
            "delivered_at": "2026-12-11T11:50:00Z",
            "status_code": 502,
        },
        {"id": 2, "guid": "h"},
        "junk",
        _item(3, "ok", 4, 502),
    ]
    report = _redeliverer(tmp_path, _Transport([(page, None)])).run()
    assert [d.guid for d in report.asked] == ["ok"]


# --------------------------------------------------------- jwt and boot


def test_app_jwt_is_signed_by_the_app_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    token = app_jwt("123", pem, NOW)
    claims = pyjwt.decode(
        token,
        key.public_key(),
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == "123" and claims["exp"] > claims["iat"]


def test_app_jwt_does_not_echo_a_bad_key():
    with pytest.raises(BoundaryError) as info:
        app_jwt("123", "not-a-key-SECRETVALUE", NOW)
    assert "SECRETVALUE" not in str(info.value)


def test_start_after_logs_the_pass_and_never_raises(tmp_path):
    lines: list[str] = []
    transport = _Transport([([_item(1, "g", 4, 502)], None)])
    thread = start_after(_redeliverer(tmp_path, transport), lines.append, delay_s=0)
    assert isinstance(thread, threading.Thread)
    thread.join(5)
    assert any("1 redelivered" in line and "was 502" in line for line in lines)

    class _Refuse(_Transport):
        def request(self, *a, **k):
            raise BoundaryError("down")

    lines.clear()
    start_after(_redeliverer(tmp_path, _Refuse([])), lines.append, delay_s=0).join(5)
    assert lines == ["atlas-reviewer: redelivery pass failed: down"]

    lines.clear()
    assert start_after(None, lines.append) is None
    assert "redelivery pass is off" in lines[0]


def test_main_builds_the_pass_only_with_app_credentials(tmp_path):
    config = ServiceConfig(
        secret="s" * 20, allowlist=frozenset({"a/b"}), state_dir=tmp_path
    )
    assert service_module._redeliverer(config, {}) is None
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    env = {"ATLAS_GITHUB_APP_ID": "123", "ATLAS_GITHUB_APP_PRIVATE_KEY": pem}
    assert isinstance(service_module._redeliverer(config, env), Redeliverer)
    off = {**env, "ATLAS_SERVICE_REDELIVER": "off"}
    assert service_module._redeliverer(config, off) is None


def test_every_request_carries_a_fresh_jwt(tmp_path):
    # Round 1 on #1223: one JWT for the whole pass could expire midway.
    minted: list[str] = []

    def jwt():
        minted.append(f"t{len(minted)}")
        return minted[-1]

    transport = _Transport([([_item(1, "a", 4, 502), _item(2, "b", 3, 502)], None)])
    Redeliverer(transport, jwt, tmp_path, clock=lambda: NOW).run()
    tokens = [c[2]["Authorization"] for c in transport.calls]
    assert tokens == ["Bearer t0", "Bearer t1", "Bearer t2"]


def test_an_auth_refusal_does_not_spend_a_guids_attempts(tmp_path):
    for _boot in range(MAX_ATTEMPTS + 2):
        transport = _Transport([([_item(1, "g", 4, 502)], None)], redeliver_status=401)
        report = _redeliverer(tmp_path, transport).run()
        assert [d.guid for d, _s in report.refused] == ["g"]
    assert "g" not in json.loads((tmp_path / STATE_FILE).read_text())["guids"]


def test_a_listing_cut_short_by_the_page_cap_is_reported(tmp_path, monkeypatch):
    from atlas_reviewer import service_redeliver

    monkeypatch.setattr(service_redeliver, "MAX_PAGES", 1)
    page = (
        [_item(1, "a", 1, 202)],
        f'<{API}/app/hook/deliveries?per_page=100&cursor=x>; rel="next"',
    )
    report = _redeliverer(tmp_path, _Transport([page])).run()
    assert report.truncated is True
    lines: list[str] = []
    start_after(
        _redeliverer(tmp_path, _Transport([page])), lines.append, delay_s=0
    ).join(5)
    assert "older failures unseen" in lines[0]


def test_a_later_pass_asks_for_a_delivery_that_failed_after_boot(tmp_path):
    """#1524: the service asked only at boot, so what failed while it was up
    stayed lost until a restart."""
    done = threading.Event()
    pages = [([], None), ([], None), ([_item(1, "later", 4, 503)], None)]
    transport = _Transport(pages)
    lines: list[str] = []

    def log(line):
        lines.append(line)
        if "later" in line:
            done.set()

    stop = threading.Event()
    transport.pages += [([], None)] * 1000
    thread = start_after(
        _redeliverer(tmp_path, transport), log, delay_s=0, every_s=0.01, stop=stop
    )
    assert done.wait(5)
    stop.set()
    thread.join(5)
    assert not thread.is_alive()
    # The boot pass and the one that asked; the quiet one between says nothing.
    assert len(lines) == 2 and "0 redelivered" in lines[0]


def test_the_thread_ends_when_the_service_stops_before_the_first_pass(tmp_path):
    stop = threading.Event()
    transport = _Transport([])
    thread = start_after(
        _redeliverer(tmp_path, transport), lambda line: None, delay_s=60, stop=stop
    )
    stop.set()
    thread.join(5)
    assert not thread.is_alive() and transport.calls == []


def test_a_pass_that_dies_midway_has_counted_what_it_asked_for(tmp_path):
    class _Dies(_Transport):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if url.endswith("/3/attempts"):
                raise KeyboardInterrupt
            return super().request(method, url, headers, body, timeout_s)

    items = [_item(i, f"g{i}", 50 - i, 502) for i in range(1, 5)]
    with pytest.raises(KeyboardInterrupt):
        _redeliverer(tmp_path, _Dies([(items, None)])).run()
    guids = json.loads((tmp_path / STATE_FILE).read_text())["guids"]
    # g3 may have reached GitHub, so it counts too.
    assert {g: r["count"] for g, r in guids.items()} == {"g1": 1, "g2": 1, "g3": 1}


def test_a_count_that_cannot_be_saved_asks_for_nothing(tmp_path, monkeypatch):
    transport = _Transport([([_item(1, "g", 4, 502)], None)])
    monkeypatch.setattr(
        "atlas_reviewer.service_redeliver.os.replace",
        lambda *a: (_ for _ in ()).throw(OSError("No space left on device")),
    )
    with pytest.raises(OSError, match="No space"):
        _redeliverer(tmp_path, transport).run()
    assert [c for c in transport.calls if c[0] == "POST"] == []


def test_a_spent_guid_stays_spent_as_its_last_attempt_leaves_the_window(tmp_path):
    """The attempt this service asked for is delivered a little after its
    record was made, so for one pass it is in the window and its record is
    not. Mutant: the record dropped with the window -- the GUID is asked for
    again, every six hours for ever."""
    (tmp_path / STATE_FILE).write_text(
        json.dumps({"guids": {"g": {"count": MAX_ATTEMPTS, "at": NOW - 3601}}})
    )
    transport = _Transport([([_item(1, "g", 59, 502)], None)])
    report = _redeliverer(tmp_path, transport, lookback_s=3600).run()
    assert report.asked == ()


def test_an_auth_refusal_gives_back_only_its_own_attempt(tmp_path):
    for status in (502, 401):
        transport = _Transport([([_item(1, "g", 4, 502)], None)], status)
        _redeliverer(tmp_path, transport).run()
    guids = json.loads((tmp_path / STATE_FILE).read_text())["guids"]
    assert guids["g"]["count"] == 1
