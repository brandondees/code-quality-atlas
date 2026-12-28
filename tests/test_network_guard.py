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


@pytest.mark.parametrize("method", ["connect", "connect_ex"])
def test_an_outside_connection_fails_the_test(method: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        with pytest.raises(pytest.fail.Exception, match="outside this machine"):
            getattr(sock, method)(OUTSIDE)


def test_the_code_under_test_cannot_swallow_the_failure() -> None:
    def fails_closed() -> bool:
        try:
            socket.create_connection(OUTSIDE, timeout=0.2)
        except Exception:  # noqa: BLE001 -- what a fail-closed probe does
            return False
        return True

    with pytest.raises(pytest.fail.Exception, match=r"192\.0\.2\.1"):
        fails_closed()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_this_machine_stays_reachable(host: str) -> None:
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
