"""The worker pool scaler (plan §7.4, slice 4).

The review workers (D1230) are pre-created, stopped Fly Machines in their
own app (`fly.workers.toml`). A worker claims runs until it has had
nothing to claim for a minute, then exits, and its restart policy
(``never``) leaves the Machine stopped: a stopped Machine bills only its
root filesystem. So scaling in needs no call.

Scaling out is this module. Whenever the coordinator submits a run, and
on each poll while a run still waits for a worker, `PoolScaler.wake`
compares the runs that need a worker (queued, or claimed under a live
lease) with the worker Machines that are running, and starts stopped
ones to cover the difference. The pool size is the number of Machines
the app holds, and the coordinator's own concurrency already bounds the
runs, so neither is a setting here.

The scaler is advisory. A start that fails is logged and tried again at
the next wake; a run no worker claims still fails at the claim wait
(D1230), exactly as with no scaler. While workers are busy with other runs
that wait does not count (#1522).
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Mapping
from urllib.parse import quote, urlsplit

from atlas_reviewer.http import BoundaryError, Transport, UrllibTransport

WORKER_APP_ENV = "ATLAS_WORKER_APP"
WORKER_TOKEN_ENV = "ATLAS_WORKER_FLY_TOKEN"
MACHINES_API_ENV = "ATLAS_MACHINES_API"
DEFAULT_MACHINES_API = "https://api.machines.dev"
API_TIMEOUT_S = 10.0
API_MAX_BYTES = 1024 * 1024
# The least time between two looks at the pool. Every waiting run wakes
# the scaler on each of its polls; this keeps that to one Machines API
# list every few seconds, however many runs wait.
MIN_INTERVAL_S = 5.0
# Machine states that already count as a worker: it is running, or on
# its way up and will claim once it is.
RUNNING_STATES = frozenset({"started", "starting", "created", "replacing"})
STARTABLE_STATES = frozenset({"stopped", "suspended"})


class PoolError(Exception):
    """The Machines API refused or could not be reached."""


class MachinesApi:
    """The two Machines API calls the scaler makes, for one app."""

    def __init__(
        self,
        base_url: str,
        app: str,
        token: str,
        *,
        transport: Transport | None = None,
        timeout_s: float = API_TIMEOUT_S,
    ) -> None:
        parts = urlsplit(base_url)
        # The token goes on every call: plain http only to Fly's private
        # API address (`http://_api.internal:4280`), which travels inside
        # the organisation's WireGuard network.
        if parts.scheme != "https" and not (
            parts.scheme == "http" and (parts.hostname or "").endswith(".internal")
        ):
            raise ValueError(
                f"{MACHINES_API_ENV} must be https, or http to a .internal host"
            )
        self._base = f"{base_url.rstrip('/')}/v1/apps/{quote(app, safe='')}"
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        self._http = transport or UrllibTransport(
            max_bytes=API_MAX_BYTES, allowed_schemes=frozenset({"http", "https"})
        )
        self._timeout_s = timeout_s

    def machines(self) -> list[tuple[str, str]]:
        """Each Machine's id and state."""
        body = self._call("GET", "/machines", None, "list the worker Machines")
        try:
            raw = json.loads(body)
        except ValueError:
            raise PoolError("the Machines API sent a list that is not JSON") from None
        if not isinstance(raw, list):
            raise PoolError("the Machines API sent a list that is not a list")
        found = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            machine_id, state = item.get("id"), item.get("state")
            if isinstance(machine_id, str) and isinstance(state, str):
                found.append((machine_id, state))
        return found

    def start(self, machine_id: str) -> None:
        path = f"/machines/{quote(machine_id, safe='')}/start"
        self._call("POST", path, b"", f"start worker Machine {machine_id}")

    def _call(self, method: str, path: str, body: bytes | None, what: str) -> bytes:
        try:
            resp = self._http.request(
                method, self._base + path, self._headers, body, self._timeout_s
            )
        except BoundaryError as exc:
            raise PoolError(f"could not {what}: {exc}") from None
        if resp.status != 200:
            # The body can echo the request; only the status is named.
            raise PoolError(f"could not {what}: HTTP {resp.status}")
        return resp.body


class PoolScaler:
    """Starts stopped worker Machines while runs wait for one."""

    def __init__(
        self,
        api: MachinesApi,
        demand: Callable[[], int],
        *,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] = lambda line: None,
        min_interval_s: float = MIN_INTERVAL_S,
    ) -> None:
        self._api = api
        self._demand = demand
        self._clock = clock
        self._log = log
        self._min_interval_s = min_interval_s
        self._lock = threading.Lock()
        self._last: float | None = None
        self._short: tuple[int, int] | None = None
        self._thread_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def compare(self, concurrency: int) -> None:
        """Name a service that reviews more at once than the pool has
        Machines: the reviews past that number wait for one (#1522)."""
        try:
            size = len(self._api.machines())
        except PoolError as exc:
            self._log(f"atlas-reviewer: the worker pool was not sized: {exc}")
            return
        if concurrency > size:
            self._log(
                f"atlas-reviewer: ATLAS_REVIEW_CONCURRENCY is {concurrency} and the"
                f" worker pool has {size} Machine(s): a review past the"
                f" first {size} waits until a worker is free"
            )

    def nudge(self) -> None:
        """`wake` on a background thread, so the caller (a run's poll
        loop) never waits on the Machines API. A nudge while a look is
        running, or inside the interval, starts nothing."""
        with self._thread_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            last = self._last
            if last is not None and self._clock() - last < self._min_interval_s:
                return
            self._thread = threading.Thread(
                target=self.wake, name="atlas-pool-scaler", daemon=True
            )
            self._thread.start()

    def wake(self) -> int:
        """Look at the pool, at most once per ``min_interval_s``, and
        start as many stopped Machines as runs lack a worker. Returns
        how many it started. Never raises: a failure is logged, and the
        next wake tries again."""
        # One look at a time: a thread that finds another looking leaves
        # it to that one rather than queue a second look behind it.
        if not self._lock.acquire(blocking=False):
            return 0
        try:
            now = self._clock()
            if self._last is not None and now - self._last < self._min_interval_s:
                return 0
            self._last = now
            return self._scale()
        finally:
            self._lock.release()

    def _scale(self) -> int:
        try:
            need = self._demand()
            machines = self._api.machines()
        except Exception as exc:  # noqa: BLE001 - the scaler is advisory
            self._log(f"atlas-reviewer: the worker pool was not checked: {exc}")
            return 0
        running = sum(1 for _, state in machines if state in RUNNING_STATES)
        stopped = [mid for mid, state in machines if state in STARTABLE_STATES]
        want = max(0, need - running)
        short = (need, len(machines)) if want > len(stopped) else None
        if short is not None and short != self._short:
            # Once per change, not once per look: a saturated pool is
            # looked at every few seconds for as long as runs wait.
            self._log(
                f"atlas-reviewer: {need} review run(s) need a worker and the"
                f" pool has {len(machines)} Machine(s); the rest wait"
            )
        self._short = short
        started = 0
        for machine_id in stopped[:want]:
            try:
                self._api.start(machine_id)
            except PoolError as exc:
                self._log(f"atlas-reviewer: {exc}")
                continue
            started += 1
        if started:
            self._log(f"atlas-reviewer: started {started} worker Machine(s)")
        return started


def pool_from_env(
    env: Mapping[str, str],
    demand: Callable[[], int],
    *,
    log: Callable[[str], None] = lambda line: None,
    transport: Transport | None = None,
) -> PoolScaler | None:
    """The scaler the environment names, or None when ``ATLAS_WORKER_APP``
    is unset (workers are then started some other way). An app without
    its token is a configuration error, raised as `ValueError`."""
    app = env.get(WORKER_APP_ENV, "").strip()
    if not app:
        return None
    token = env.get(WORKER_TOKEN_ENV, "").strip()
    if not token:
        raise ValueError(
            f"{WORKER_APP_ENV} is set but {WORKER_TOKEN_ENV} is not: the"
            " coordinator needs a Fly token for the worker app to start its"
            " Machines"
        )
    base = env.get(MACHINES_API_ENV, "").strip() or DEFAULT_MACHINES_API
    api = MachinesApi(base, app, token, transport=transport)  # may raise ValueError
    return PoolScaler(api, demand, log=log)
