# SPDX-License-Identifier: MIT
# conftest.py
"""Two jobs. Sitting at the repo root, it makes pytest's rootdir/import-mode
auto-detection anchor here regardless of the directory
pytest is invoked from, letting `tests/*.py` do `from tooling import ...`
without a src-layout or installed package. Most test modules additionally
anchor their own on-disk fixture/fixture-tree paths with their own
`ROOT = Path(__file__).resolve().parent.parent` rather than relying on this
file to fix the process's current working directory, which it does not do
(see #390 for the CWD-dependent modules that lacked their own anchor).

And it keeps every suite off the network (#1498): a test that connects or
sends to anything but this machine fails. Child processes, and C libraries that open
their own sockets (libpq), are not covered."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterator
from typing import Any

import pytest

# Which argument names the destination: `sendto(data[, flags], address)` and
# `sendmsg(buffers[, ancdata[, flags[, address]]])`.
_DESTINATION = {"connect": 0, "connect_ex": 0, "sendto": -1, "sendmsg": 3}


def _is_this_machine(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


@pytest.fixture(autouse=True, scope="session")
def _no_outside_connections() -> Iterator[None]:
    """`pytest.fail` raises a BaseException, so code under test that treats
    any error as "unreachable" cannot turn a real request into a pass."""

    def guarded(real: Callable[..., Any], position: int) -> Callable[..., Any]:
        def call(sock: socket.socket, *args: Any) -> Any:
            internet = sock.family in (socket.AF_INET, socket.AF_INET6)
            # `sendmsg` on a connected socket names no address.
            address = args[position] if len(args) > position else None
            if internet and isinstance(address, tuple):
                host, port = address[:2]
                if isinstance(host, (bytes, bytearray)):
                    host = host.decode("ascii", "replace")
                if not _is_this_machine(host):
                    pytest.fail(
                        f"this test connected to {host}:{port}, outside"
                        " this machine; pass a fake instead (conftest.py, #1498)"
                    )
            return real(sock, *args)

        return call

    with pytest.MonkeyPatch.context() as patch:
        for name, position in _DESTINATION.items():
            real = getattr(socket.socket, name)
            patch.setattr(socket.socket, name, guarded(real, position))
        yield
