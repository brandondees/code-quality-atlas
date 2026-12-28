# SPDX-License-Identifier: MIT
# tests/test_network_guard.py
"""The root conftest.py's guard (#1498): a test that connects anywhere but
this machine fails with a message that says so, whatever the code under
test does with exceptions."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

# Reserved for documentation (RFC 5737): nothing answers there.
OUTSIDE = ("192.0.2.1", 80)


@pytest.mark.parametrize("host", [OUTSIDE[0], b"192.0.2.1", b"\xff"])
@pytest.mark.parametrize("method", ["connect", "connect_ex"])
def test_an_outside_connection_fails_the_test(method: str, host: str | bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        with pytest.raises(pytest.fail.Exception, match="outside this machine"):
            getattr(sock, method)((host, 80))


def test_an_outside_datagram_fails_the_test() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for send in (
            lambda: sock.sendto(b"x", OUTSIDE),
            lambda: sock.sendto(b"x", 0, OUTSIDE),
            lambda: sock.sendmsg([b"x"], [], 0, OUTSIDE),
        ):
            with pytest.raises(pytest.fail.Exception, match="outside this machine"):
                send()


def test_datagrams_to_this_machine_still_go_out() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client,
    ):
        server.bind(("127.0.0.1", 0))
        server.settimeout(5)
        here = server.getsockname()
        client.sendto(b"1", here)
        client.sendto(b"2", 0, here)
        client.sendmsg([b"3"], [], 0, here)
        client.connect(here)
        client.sendmsg([b"4"])  # names no address: the connected one
        assert [server.recv(1) for _ in range(4)] == [b"1", b"2", b"3", b"4"]


def test_the_code_under_test_cannot_swallow_the_failure() -> None:
    def fails_closed() -> bool:
        try:
            socket.create_connection(OUTSIDE, timeout=0.2)
        except Exception:  # noqa: BLE001 -- what a fail-closed probe does
            return False
        return True

    with pytest.raises(pytest.fail.Exception, match=r"192\.0\.2\.1"):
        fails_closed()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", b"127.0.0.1", b"localhost"])
def test_this_machine_stays_reachable(host: str | bytes) -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.connect((host, port))


def test_unix_sockets_stay_reachable(tmp_path: Path) -> None:
    path = str(tmp_path / "s")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen()
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(path)
