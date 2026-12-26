# SPDX-License-Identifier: MIT
"""The tenant endpoint's egress guard (config slice S10, D81 §4): a
user-supplied base URL is user-controlled egress, so the model calls to
it are HTTPS-only and can never reach a private, link-local, loopback,
or metadata address -- over IPv4 *and* IPv6.

The check runs at connect time and pins the address it checked for the
connection: every address the hostname resolves to is validated against
the blocked set first, then the socket connects to one of the allowed
addresses while the TLS handshake still presents the original hostname
(SNI and certificate verification), so a DNS rebinding double -- a
resolver that answers a public address to the checker and a private one
to the connector -- has nothing to rebind to. A hostname that resolves
to any blocked address is refused whole: the connection never races
round-robin against the check.

The blocked set is the plan's §4 list -- the RFC 1918 ranges,
`127.0.0.0/8`, `169.254.0.0/16` (link-local and the cloud metadata
service on it), `0.0.0.0/8`, the carrier-grade `100.64.0.0/10`, the
ULA `fc00::/7`, link-local `fe80::/10`, `::1`, the unspecified `::`,
and all IPv4-mapped IPv6 `::ffff:0:0/96` -- and goes beyond it, on the
owner's round-1 call: the IPv4-embedding IPv6 forms an HTTPS endpoint
has no business on -- IPv4-compatible `::/96`, 6to4 `2002::/16`, NAT64
`64:ff9b::/96` and `64:ff9b:1::/48`, Teredo `2001::/32` -- plus the
discard-only `100::/64`, the retired site-local `fec0::/10`, IPv6
multicast `ff00::/8`, and the IPv4 multicast, benchmarking and reserved
ranges. Redirects are refused
rather than re-checked: the transport never follows one, and the tenant
provider refuses a 3xx answer by name.

Responses are model replies: untrusted under the existing pipeline, and
bounded by the same byte cap and timeouts every other request runs
under.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

from atlas_reviewer.http import (
    HttpResponse,
    WallClock,
    check_headers,
    read_body,
    transport_error,
)
from atlas_reviewer.ports import BoundaryError

BLOCKED_V4 = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
)
BLOCKED_V6 = (
    # ::/96 is the IPv4-compatible form's whole range, subsuming the
    # unspecified address ::/128; ::1 keeps its own entry because it has
    # bits beyond the /96 prefix.
    ipaddress.ip_network("::/96"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::ffff:0:0/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("100::/64"),
    ipaddress.ip_network("2001::/32"),
    ipaddress.ip_network("2002::/16"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fec0::/10"),
    ipaddress.ip_network("ff00::/8"),
)
# The DNS label limit (RFC 1035): a longer label, or an empty one, is a
# host no resolver can use.
_MAX_DNS_LABEL_CHARS = 63


class EgressRefused(BoundaryError):
    """The endpoint's address is in the blocked set, or the URL is not
    HTTPS. The review fails with this named; nothing falls back."""


class LookupUnavailable(EgressRefused):
    """The name lookup could not be made just now, which says nothing about
    the address. The transport raises it as `RequestNotSent`."""


class RequestNotSent(BoundaryError):
    """No connection was opened, for a reason that can pass. A model call may
    be tried again, and unlike a lost connection it owes nothing: its
    reservation is released, not held."""


@dataclass(frozen=True)
class Pinned:
    """One validated, resolved address: the family and socket address a
    connection may use, checked against the blocked set at resolution
    time."""

    family: int
    sockaddr: tuple[str, int]


def blocked_reason(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> str | None:
    """Why the address is unreachable for a tenant endpoint, or None.
    The reason names the blocked range -- fixed text, the same words
    every refusal carries. An IPv4-mapped address is caught by
    `::ffff:0:0/96` itself, so a resolver that answers a v4 address in
    v6-mapped form meets the same checks the v4 address would."""
    networks = BLOCKED_V6 if address.version == 6 else BLOCKED_V4
    for network in networks:
        if address in network:
            return f"egress refused: the endpoint's address is in {network}"
    return None


def resolve_and_check(host: str, port: int) -> Pinned:
    """Resolve `host` and check every address the resolver answers with.

    Any blocked address refuses the host whole -- the connection must
    never race a round-robin resolver -- and the returned `Pinned` is
    the one allowed address the socket connects to, so the address the
    check approved is the address that connects. A resolver failure is
    the named refusal it is here, not a silent retry."""
    if host == "":
        raise EgressRefused("egress refused: the endpoint names no host")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        passing = exc.errno == socket.EAI_AGAIN
        raise (LookupUnavailable if passing else EgressRefused)(
            f"egress refused: the endpoint's host does not resolve ({exc})"
        ) from exc
    except ValueError:
        # A name the resolver can't be asked for, `UnicodeError` among them.
        raise EgressRefused(
            "egress refused: the endpoint's host is not a usable name"
        ) from None
    allowed: list[Pinned] = []
    for family, _type, _proto, _canonname, sockaddr in infos:
        address = ipaddress.ip_address(sockaddr[0])
        reason = blocked_reason(address)
        if reason is not None:
            raise EgressRefused(reason)
        entry = Pinned(family, (str(sockaddr[0]), int(sockaddr[1])))
        if not any(pinned.sockaddr == entry.sockaddr for pinned in allowed):
            allowed.append(entry)
    if not allowed:
        raise EgressRefused("egress refused: the endpoint's host has no address")
    return allowed[0]


def check_url(url: str) -> SplitResult:
    """The URL-level half of the guard: HTTPS only, a hostname of usable
    DNS labels, a port in range, and no userinfo. Returns the parts it
    judged, so no caller parses the URL again. Run before anything
    resolves; the address-level half runs per connection."""
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises when it is not a number or out of range
    except ValueError:
        raise EgressRefused(
            "egress refused: the endpoint's URL is not a usable host and port"
        ) from None
    if parts.scheme != "https":
        raise EgressRefused(
            "egress refused: the tenant endpoint must be an https:// URL"
        )
    if not parts.hostname:
        raise EgressRefused("egress refused: the tenant endpoint names no host")
    if parts.username is not None or parts.password is not None:
        raise EgressRefused(
            "egress refused: the tenant endpoint must not carry userinfo"
        )
    # The C resolver would cut the name at a NUL and look up what is left.
    if any(c.isspace() or not c.isprintable() for c in parts.hostname):
        raise EgressRefused(
            "egress refused: the endpoint's host holds a space or a control character"
        )
    if any(
        not 0 < len(label) <= _MAX_DNS_LABEL_CHARS
        for label in parts.hostname.split(".")
    ):
        raise EgressRefused(
            "egress refused: the endpoint's host has an empty or over-long DNS label"
        )
    return parts


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """An HTTPS connection to the address the egress check approved.

    `connect` skips the class's own DNS resolution -- which is the
    rebinding hole: a second resolution could answer a different
    address -- and connects the socket to the pinned address instead,
    then wraps TLS with the original hostname so SNI and certificate
    verification still name the endpoint the caller asked for."""

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float,
        pinned: Pinned,
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(host, port, timeout=timeout)
        self._pinned = pinned
        self._tls = context if context is not None else ssl.create_default_context()

    def connect(self) -> None:
        sock = socket.socket(self._pinned.family, socket.SOCK_STREAM)
        if self.timeout is not None and self.timeout > 0:
            sock.settimeout(self.timeout)
        try:
            sock.connect(self._pinned.sockaddr)
        except BaseException:
            # The connect failed before the TLS wrap set self.sock, so
            # the caller's close sees no socket to close: close the raw
            # one here.
            sock.close()
            raise
        try:
            self.sock = self._tls.wrap_socket(sock, server_hostname=self.host)
        except (OSError, ValueError):
            sock.close()
            raise


def _target(parts: SplitResult) -> str:
    return f"{parts.path or '/'}{'?' + parts.query if parts.query else ''}"


Connect = Callable[[str, int, float, Pinned], PinnedHTTPSConnection]


def _default_connect(host: str, port: int, timeout: float, pinned: Pinned):
    return PinnedHTTPSConnection(host, port, timeout, pinned)


class TenantEndpointTransport:
    """The transport a tenant model call runs on: the URL-level check,
    the pinned connect, the timeout for the whole exchange, and the byte cap.
    Redirects are never followed -- a 3xx reaches the caller, and the
    provider refuses it by name."""

    def __init__(self, max_bytes: int, *, connect: Connect | None = None) -> None:
        self._max_bytes = max_bytes
        self._connect = connect if connect is not None else _default_connect

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_s: float,
        max_bytes: int | None = None,
    ) -> HttpResponse:
        parts = check_url(url)
        check_headers(method, url, headers)
        host = parts.hostname or ""
        port = parts.port if parts.port is not None else 443
        cap = self._max_bytes if max_bytes is None else min(max_bytes, self._max_bytes)
        with WallClock(timeout_s) as clock:
            try:
                pinned = resolve_and_check(host, port)
            except LookupUnavailable as exc:
                raise RequestNotSent(str(exc)) from exc
            conn = self._connect(host, port, timeout_s, pinned)
            clock.watch(conn)
            return self._exchange(
                conn, method, url, _target(parts), headers, body, cap, clock
            )

    def _exchange(
        self,
        conn: PinnedHTTPSConnection,
        method: str,
        url: str,
        target: str,
        headers: Mapping[str, str],
        body: bytes | None,
        cap: int,
        clock: WallClock,
    ) -> HttpResponse:
        resp: http.client.HTTPResponse | None = None
        try:
            conn.request(method, target, body=body, headers=dict(headers))
            resp = conn.getresponse()
            data = read_body(resp, cap, url)
            clock.check()
            return HttpResponse(resp.status, dict(resp.getheaders()), data)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            error = transport_error(method, url, clock.cause(exc))
            if resp is not None and not 200 <= resp.status < 300:
                # The endpoint's verdict arrived even though its words did
                # not, so a refused key is still one (`http.answered`).
                error.cut_answer = HttpResponse(
                    resp.status, dict(resp.getheaders()), b""
                )
                error.http_status = resp.status
            raise error from exc
        finally:
            conn.close()
