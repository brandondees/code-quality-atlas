"""Per-job inputs a review worker gets from the coordinator (D1232).

A review run needs four things only the coordinator can give it: a
read-only installation token, the installation's tenant credentials,
its review limits, and the operator funding choice made at claim time.
The local runner (`service_run.make_runner`) resolves them in the
coordinator's worker thread just before the child starts. A remote run
(D1230) resolves them at the same point, in `RemoteRunner.__call__`,
keeps them here in a `JobRegistry` under the run's random submit
token (registered before the row exists, so a worker that claims the
run at once still finds them), and serves them on a listener that is not the public one
(`ATLAS_JOB_INPUTS_PORT`, default 8081: on Fly it is reachable only over
the organisation's private network, never through the proxy). The
worker reads the run's token from its claim, asks once, and hands the
answer to the ordinary runner. Neither the Machine's config nor the
database row ever holds a credential.

The answer carries secrets. Nothing here logs it, and `JobInputs` does
not repr its keys.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.funding import FundingChoice
from atlas_reviewer.http import BoundaryError, Transport, UrllibTransport
from atlas_reviewer.installation_store import InstallationStoreError, TenantCredentials
from atlas_reviewer.review_wide import InstallationLimits

JOB_INPUTS_PORT_ENV = "ATLAS_JOB_INPUTS_PORT"
DEFAULT_JOB_INPUTS_PORT = 8081
COORDINATOR_URL_ENV = "ATLAS_COORDINATOR_URL"
INPUTS_PATH = "/inputs"
FETCH_TIMEOUT_S = 10.0
FETCH_MAX_BYTES = 64 * 1024


class JobInputsError(Exception):
    """The worker could not get its run's inputs."""


@dataclass(frozen=True)
class JobInputs:
    """What the local runner would resolve at the start of a run."""

    token: str = field(default="", repr=False)
    tenant: TenantCredentials | None = None
    funding: FundingChoice | None = None
    installation: InstallationLimits = field(default_factory=InstallationLimits)


def inputs_to_json(inputs: JobInputs) -> dict[str, Any]:
    tenant = inputs.tenant
    funding = inputs.funding
    limits = inputs.installation
    return {
        "token": inputs.token,
        "tenant": None
        if tenant is None
        else {"base_url": tenant.base_url, "key": tenant.key, "model": tenant.model},
        "funding": None
        if funding is None
        else {
            "name": funding.name,
            "key": funding.key,
            "providers": list(funding.providers),
            "require_zdr": funding.require_zdr,
            "key_ceiling_usd": str(funding.key_ceiling_usd),
            "byok": funding.byok,
        },
        "installation": {
            "ceiling": None if limits.ceiling is None else str(limits.ceiling),
            "wall_s": limits.wall_s,
            "tier_floor": limits.tier_floor,
        },
    }


def inputs_from_json(raw: object) -> JobInputs:
    """The inputs a coordinator sent. Anything malformed raises
    `JobInputsError`, naming the field and never its value."""
    try:
        if not isinstance(raw, dict):
            raise TypeError("inputs")
        token = raw.get("token", "")
        if not isinstance(token, str):
            raise TypeError("token")
        tenant = _tenant(raw.get("tenant"))
        funding = _funding(raw.get("funding"))
        installation = _limits(raw.get("installation"))
    except TypeError as exc:
        # Every TypeError raised above names its field, never a value.
        raise JobInputsError(
            f"the coordinator sent malformed run inputs (field {exc.args[0]})"
        ) from None
    except (ValueError, InvalidOperation):
        raise JobInputsError(
            "the coordinator sent malformed run inputs (a number)"
        ) from None
    return JobInputs(token, tenant, funding, installation)


def _text(raw: dict[str, Any], name: str) -> str:
    value = raw.get(name)
    if not isinstance(value, str):
        raise TypeError(name)
    return value


def _tenant(raw: object) -> TenantCredentials | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("tenant")
    return TenantCredentials(
        _text(raw, "base_url"), _text(raw, "key"), _text(raw, "model")
    )


def _funding(raw: object) -> FundingChoice | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("funding")
    providers = raw.get("providers")
    if not isinstance(providers, list) or not all(
        isinstance(p, str) for p in providers
    ):
        raise TypeError("providers")
    zdr, byok = raw.get("require_zdr"), raw.get("byok")
    if not isinstance(zdr, bool) or not isinstance(byok, bool):
        raise TypeError("funding flags")
    return FundingChoice(
        _text(raw, "name"),
        _text(raw, "key"),
        tuple(providers),
        zdr,
        Decimal(_text(raw, "key_ceiling_usd")),
        byok,
    )


def _limits(raw: object) -> InstallationLimits:
    if raw is None:
        return InstallationLimits()
    if not isinstance(raw, dict):
        raise TypeError("installation")
    ceiling = raw.get("ceiling")
    wall = raw.get("wall_s")
    floor = raw.get("tier_floor")
    if ceiling is not None and not isinstance(ceiling, str):
        raise TypeError("ceiling")
    if wall is not None and (
        isinstance(wall, bool) or not isinstance(wall, (int, float))
    ):
        raise TypeError("wall_s")
    if floor is not None and not isinstance(floor, str):
        raise TypeError("tier_floor")
    return InstallationLimits(
        None if ceiling is None else Decimal(ceiling),
        None if wall is None else float(wall),
        floor,
    )


Resolver = Callable[[PrEvent, FundingChoice | None], "JobInputs | str"]


def make_resolver(
    env: Mapping[str, str],
    *,
    read_token: Callable[[Mapping[str, str], PrEvent], tuple[str, str]],
    tenant_source: Callable[[], TenantCredentials | None] | None = None,
    limits_source: Callable[[], InstallationLimits] | None = None,
    register_secret: Callable[[str], None] | None = None,
) -> Resolver:
    """Resolve a run's inputs the way `make_runner` does at run start:
    a store that cannot be read, or a token that cannot be minted, is
    the review's failure, named, and never a fallback to the operator
    key. Returns the inputs or the error string."""

    def resolve(event: PrEvent, funding: FundingChoice | None) -> JobInputs | str:
        tenant: TenantCredentials | None = None
        if tenant_source is not None:
            try:
                tenant = tenant_source()
            except InstallationStoreError as exc:
                return f"the tenant path refused: {exc}"
        limits = InstallationLimits()
        if limits_source is not None:
            try:
                limits = limits_source()
            except InstallationStoreError as exc:
                return f"the installation's review limits could not be read: {exc}"
        if tenant is not None and register_secret is not None:
            # As the local runner does before its child starts: the
            # worker's error string comes back through this process's
            # log and poster, whose scrubbers must know the key.
            register_secret(tenant.key)
        token, error = read_token(env, event)
        if error:
            return error
        return JobInputs(token, tenant, None if tenant is not None else funding, limits)

    return resolve


class JobRegistry:
    """The inputs of the runs this coordinator is waiting on, keyed by
    each run's random submit token: only a holder of the token (a worker
    that claimed the row) can read them."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, JobInputs] = {}

    def put(self, token: str, inputs: JobInputs) -> None:
        if len(token) < 32:
            raise ValueError("a run token must be at least 32 characters")
        with self._lock:
            self._runs[token] = inputs

    def drop(self, token: str) -> None:
        with self._lock:
            self._runs.pop(token, None)

    def answer(self, token: str) -> JobInputs | None:
        if len(token) < 32:
            return None
        with self._lock:
            return self._runs.get(token)


def handle_inputs(
    registry: JobRegistry, method: str, path: str, authorization: str
) -> tuple[int, bytes]:
    """One request to the inputs listener. Every refusal is the same 404,
    so the listener does not say which runs it holds."""
    if method != "POST" or path != INPUTS_PATH:
        return 404, b"not found\n"
    scheme, _, token = authorization.partition(" ")
    if scheme != "Bearer":
        return 404, b"not found\n"
    inputs = registry.answer(token.strip())
    if inputs is None:
        return 404, b"not found\n"
    return 200, json.dumps(inputs_to_json(inputs)).encode()


class _InputsHandler(BaseHTTPRequestHandler):
    server: InputsServer
    # A peer that connects and sends nothing must not hold a thread.
    timeout = FETCH_TIMEOUT_S

    def do_POST(self) -> None:
        status, body = handle_inputs(
            self.server.registry,
            "POST",
            self.path,
            self.headers.get("Authorization", ""),
        )
        self.send_response(status)
        self.send_header(
            "Content-Type", "application/json" if status == 200 else "text/plain"
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        # The default writes every request line to stderr; the path holds
        # nothing secret, but one line per worker ask adds nothing either.
        return


class InputsServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], registry: JobRegistry) -> None:
        self.registry = registry
        super().__init__(address, _InputsHandler)


def start_inputs_server(
    registry: JobRegistry, port: int, host: str = "::"
) -> InputsServer:
    """Serve ``registry`` on ``host``:``port`` in a daemon thread."""
    import socket

    class _Dual(InputsServer):
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

    server = _Dual((host, port), registry)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def inputs_port(env: Mapping[str, str]) -> int:
    raw = env.get(JOB_INPUTS_PORT_ENV, "").strip()
    if not raw:
        return DEFAULT_JOB_INPUTS_PORT
    if not raw.isdigit() or not 1 <= int(raw) <= 65535 or int(raw) == 8080:
        raise ValueError(
            f"{JOB_INPUTS_PORT_ENV} must be a port other than 8080, the public one"
        )
    return int(raw)


def fetch_inputs(
    base_url: str,
    token: str,
    *,
    transport: Transport | None = None,
    timeout_s: float = FETCH_TIMEOUT_S,
) -> JobInputs:
    """Ask the coordinator for a run's inputs. Raises `JobInputsError`."""
    http = transport or UrllibTransport(
        max_bytes=FETCH_MAX_BYTES, allowed_schemes=frozenset({"http", "https"})
    )
    url = f"{base_url.rstrip('/')}{INPUTS_PATH}"
    try:
        resp = http.request(
            "POST",
            url,
            {"Authorization": f"Bearer {token}", "Content-Length": "0"},
            b"",
            timeout_s,
        )
    except BoundaryError as exc:
        raise JobInputsError(f"could not reach the coordinator: {exc}") from None
    if resp.status != 200:
        raise JobInputsError(
            f"the coordinator refused the run's inputs (HTTP {resp.status})"
        )
    try:
        raw = json.loads(resp.body)
    except ValueError:
        raise JobInputsError(
            "the coordinator sent run inputs that are not JSON"
        ) from None
    return inputs_from_json(raw)
