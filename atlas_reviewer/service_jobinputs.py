"""Per-job inputs a review worker gets from the coordinator (D1232).

A review run needs five things only the coordinator can give it: a
read-only installation token, the installation's tenant credentials,
its review limits, the operator funding choice made at claim time, and
the settings the operator put on the service (#1473).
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
database row holds the installation token or a model key. The row does
hold the submit token, and that token is what unlocks them here, so
read access to `atlas_runs` is part of the credential boundary: the
listener answers a token only while its run is claimed under a live
lease and not cancelled (`JobRegistry`'s ``held`` check), so a token
read from a finished, cancelled or lapsed row unlocks nothing.

The installation token is minted again when the worker asks
(``refresh``), so its hour starts at the child's start, not at submit:
a run that waited for a worker does not lose that wait off the token's
life. A refresh that fails keeps the token minted at submit.

The answer carries secrets. Nothing here logs it, and `JobInputs` does
not repr its keys.
"""

from __future__ import annotations

import dataclasses
import json
import math
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.funding import FundingChoice
from atlas_reviewer.http import (
    BoundaryError,
    StreamingTransport,
    StreamWindow,
    UrllibStreamingTransport,
)
from atlas_reviewer.installation_store import InstallationStoreError, TenantCredentials
from atlas_reviewer.review_wide import InstallationLimits
from atlas_reviewer.tenant_provider import go_credentials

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
    # The coordinator's own model key, for an operator run with no named
    # funding source: the local child inherits it from the parent's
    # environment, and a worker holds no model key of its own. Empty on
    # a tenant run and on a funded run (the choice carries its key).
    operator_key: str = field(default="", repr=False)
    # True when `token` was minted for this very answer. A renewal mid-run
    # (issue #1391) must not take the submit-time token for a new one.
    token_is_new: bool = False
    # The service's own review settings (`service_run.CHILD_SETTINGS`), which
    # win over the worker's: names and values, never a credential (#1473).
    settings: Mapping[str, str] = field(default_factory=dict, repr=False)


def inputs_to_json(inputs: JobInputs) -> dict[str, Any]:
    tenant = inputs.tenant
    funding = inputs.funding
    limits = inputs.installation
    return {
        "token": inputs.token,
        "tenant": None
        if tenant is None
        else {
            "base_url": tenant.base_url,
            "key": tenant.key,
            "model": tenant.model,
            "wire_model": tenant.wire_model,
            "session_header": tenant.session_header,
        },
        "funding": None
        if funding is None
        else {
            "name": funding.name,
            "key": funding.key,
            "providers": list(funding.providers),
            "require_zdr": funding.require_zdr,
            "key_ceiling_usd": str(funding.key_ceiling_usd),
            "byok": funding.byok,
            "endpoint": funding.endpoint,
            "wire_model": funding.wire_model,
            "model": funding.model,
        },
        "installation": {
            "ceiling": None if limits.ceiling is None else str(limits.ceiling),
            "wall_s": limits.wall_s,
            "tier_floor": limits.tier_floor,
            "mode_cap": limits.mode_cap,
        },
        "operator_key": inputs.operator_key,
        "token_is_new": inputs.token_is_new,
        "settings": dict(inputs.settings),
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
        operator_key = raw.get("operator_key", "")
        if not isinstance(operator_key, str):
            raise TypeError("operator_key")
        tenant = _tenant(raw.get("tenant"))
        funding = _funding(raw.get("funding"))
        installation = _limits(raw.get("installation"))
        # Absent from a coordinator older than the field.
        settings = raw.get("settings", {})
        if not isinstance(settings, dict) or not all(
            isinstance(value, str) for value in settings.values()
        ):
            raise TypeError("settings")
    except TypeError as exc:
        # Every TypeError raised above names its field, never a value.
        raise JobInputsError(
            f"the coordinator sent malformed run inputs (field {exc.args[0]})"
        ) from None
    except (ValueError, InvalidOperation):
        raise JobInputsError(
            "the coordinator sent malformed run inputs (a number)"
        ) from None
    # Absent from a coordinator older than the field: not known to be new.
    is_new = raw.get("token_is_new") is True
    return JobInputs(
        token, tenant, funding, installation, operator_key, is_new, settings
    )


def _text(raw: dict[str, Any], name: str) -> str:
    value = raw.get(name)
    if not isinstance(value, str):
        raise TypeError(name)
    return value


def _optional_text(raw: dict[str, Any], name: str) -> str:
    """A field a run's inputs gained later: absent is empty, so inputs a
    coordinator wrote before the field existed still read."""
    value = raw.get(name, "")
    if not isinstance(value, str):
        raise TypeError(name)
    return value


def _tenant(raw: object) -> TenantCredentials | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("tenant")
    session = raw.get("session_header", False)
    if not isinstance(session, bool):
        raise TypeError("session_header")
    return TenantCredentials(
        _text(raw, "base_url"),
        _text(raw, "key"),
        _text(raw, "model"),
        _optional_text(raw, "wire_model"),
        session,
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
        _optional_text(raw, "endpoint"),
        _optional_text(raw, "wire_model"),
        _optional_text(raw, "model"),
    )


def _limits(raw: object) -> InstallationLimits:
    if raw is None:
        return InstallationLimits()
    if not isinstance(raw, dict):
        raise TypeError("installation")
    ceiling = raw.get("ceiling")
    wall = raw.get("wall_s")
    floor = raw.get("tier_floor")
    mode_cap = raw.get("mode_cap")
    if ceiling is not None and not isinstance(ceiling, str):
        raise TypeError("ceiling")
    if wall is not None and (
        isinstance(wall, bool) or not isinstance(wall, (int, float))
    ):
        raise TypeError("wall_s")
    if floor is not None and not isinstance(floor, str):
        raise TypeError("tier_floor")
    if mode_cap is not None and not isinstance(mode_cap, str):
        raise TypeError("mode_cap")
    wall_s: float | None = None
    if wall is not None:
        try:
            wall_s = float(wall)
        except OverflowError:
            raise TypeError("wall_s") from None
        if not math.isfinite(wall_s) or wall_s < 0:
            raise TypeError("wall_s")
    return InstallationLimits(
        None if ceiling is None else Decimal(ceiling), wall_s, floor, mode_cap
    )


Resolver = Callable[[PrEvent, FundingChoice | None], "JobInputs | str"]


def make_resolver(
    env: Mapping[str, str],
    *,
    read_token: Callable[[Mapping[str, str], PrEvent], tuple[str, str]],
    tenant_source: Callable[[], TenantCredentials | None] | None = None,
    limits_source: Callable[[], InstallationLimits] | None = None,
    register_secret: Callable[[str], None] | None = None,
    operator_key_env: str = "ATLAS_OPENROUTER_API_KEY",
    settings: Mapping[str, str] | None = None,
) -> Resolver:
    """Resolve a run's inputs the way `make_runner` does at run start:
    a store that cannot be read, or a token that cannot be minted, is
    the review's failure, named, and never a fallback to the operator
    key. Returns the inputs or the error string.

    An operator run with no funding choice carries the coordinator's
    own model key (``operator_key_env``), which a local child inherits;
    a tenant run and a funded run never do. Every run carries
    ``settings``, the service's own (`service_run.sent_settings`)."""
    sent = dict(settings or {})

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
        if tenant is None and funding is not None:
            tenant = go_credentials(funding)
            if tenant is not None:
                if register_secret is not None:
                    register_secret(tenant.key)
                return JobInputs(token, tenant, funding, limits, settings=sent)
        if tenant is not None:
            return JobInputs(token, tenant, None, limits, settings=sent)
        operator_key = "" if funding is not None else env.get(operator_key_env, "")
        return JobInputs(token, None, funding, limits, operator_key, settings=sent)

    return resolve


@dataclass(frozen=True)
class _Entry:
    inputs: JobInputs
    refresh: Callable[[], str] | None


class JobRegistry:
    """The inputs of the runs this coordinator is waiting on, keyed by
    each run's random submit token: only a holder of the token (a worker
    that claimed the row) can read them.

    ``held(token)`` says whether the token's run is claimed now, under a
    live lease, and not cancelled; the registry answers only then, so
    the token stops working at the lease's end, at the cancel, or at the
    result, even before the coordinator's waiting thread drops it. A
    check that fails (the database is down) is a refusal: the worker
    asks again. Without ``held`` (tests), the registry alone decides."""

    def __init__(self, held: Callable[[str], bool] | None = None) -> None:
        self._lock = threading.Lock()
        self._runs: dict[str, _Entry] = {}
        self._held = held

    def put(
        self,
        token: str,
        inputs: JobInputs,
        refresh: Callable[[], str] | None = None,
    ) -> None:
        """``refresh`` mints the run's installation token again at the
        worker's ask; empty or raising keeps the one in ``inputs``."""
        if len(token) < 32:
            raise ValueError("a run token must be at least 32 characters")
        with self._lock:
            self._runs[token] = _Entry(inputs, refresh)

    def drop(self, token: str) -> None:
        with self._lock:
            self._runs.pop(token, None)

    def answer(self, token: str) -> JobInputs | None:
        if len(token) < 32:
            return None
        with self._lock:
            entry = self._runs.get(token)
        if entry is None:
            return None
        if self._held is not None:
            try:
                if not self._held(token):
                    return None
            except Exception:  # noqa: BLE001 - an unanswerable check refuses
                return None
        inputs = entry.inputs
        if entry.refresh is not None and inputs.token:
            try:
                fresh = entry.refresh()
            except Exception:  # noqa: BLE001 - the submit-time token stands
                fresh = ""
            if fresh:
                inputs = dataclasses.replace(inputs, token=fresh, token_is_new=True)
        return inputs


def handle_inputs(
    registry: JobRegistry, method: str, path: str, authorization: str
) -> tuple[int, bytes]:
    """One request to the inputs listener. Every refusal of a GET or a
    POST is the same 404, so the listener does not say which runs it
    holds."""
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

    def _answer(self, method: str) -> None:
        status, body = handle_inputs(
            self.server.registry,
            method,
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

    def do_POST(self) -> None:
        self._answer("POST")

    def do_GET(self) -> None:
        self._answer("GET")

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
    # ASCII digits only: str.isdigit() also passes "²", which int()
    # refuses; and at most five, so int() never meets its digit limit.
    ok = raw.isascii() and raw.isdigit() and len(raw) <= 5
    port = int(raw) if ok else 0
    if not 1 <= port <= 65535 or port == 8080:
        raise ValueError(
            f"{JOB_INPUTS_PORT_ENV} must be a port other than 8080, the public one"
        )
    return port


def fetch_inputs(
    base_url: str,
    token: str,
    *,
    transport: StreamingTransport | None = None,
    timeout_s: float = FETCH_TIMEOUT_S,
) -> JobInputs:
    """Ask the coordinator for a run's inputs. Raises `JobInputsError`.

    ``timeout_s`` bounds the whole exchange, not each read: a peer that
    trickles bytes cannot hold the worker past it."""
    http = transport or UrllibStreamingTransport(
        max_bytes=FETCH_MAX_BYTES, allowed_schemes=frozenset({"http", "https"})
    )
    url = f"{base_url.rstrip('/')}{INPUTS_PATH}"
    try:
        resp = http.stream(
            "POST",
            url,
            {"Authorization": f"Bearer {token}", "Content-Length": "0"},
            b"",
            StreamWindow(total_s=timeout_s),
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
