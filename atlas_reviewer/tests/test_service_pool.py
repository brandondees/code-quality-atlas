"""The worker pool scaler (plan §7.4) and the worker app's Fly config."""

from __future__ import annotations

import json
import threading
import tomllib
from pathlib import Path

import pytest

from atlas_reviewer import service_pool as sp
from atlas_reviewer.http import BoundaryError, HttpResponse

ROOT = Path(__file__).resolve().parents[2]
WORKERS = tomllib.loads((ROOT / "fly.workers.toml").read_text(encoding="utf-8"))


class _Transport:
    def __init__(self, machines=None, *, status=200, start_status=200, error=None):
        self.machines = machines or []
        self.status = status
        self.start_status = start_status
        self.error = error
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method, url, headers, body, timeout_s, max_bytes=None):
        self.calls.append((method, url, dict(headers)))
        if self.error is not None:
            raise self.error
        if method == "GET":
            return HttpResponse(self.status, {}, json.dumps(self.machines).encode())
        return HttpResponse(self.start_status, {}, b"{}")


def _api(transport):
    return sp.MachinesApi(
        "https://api.example/", "workers", "fly-tok", transport=transport
    )


def _machines(*states):
    return [{"id": f"m{i}", "state": state} for i, state in enumerate(states)]


def test_the_api_lists_machines_and_starts_one():
    transport = _Transport(
        [*_machines("stopped", "started"), {"id": 3}, "junk", {"id": "x", "state": 1}]
    )
    api = _api(transport)
    assert api.machines() == [("m0", "stopped"), ("m1", "started")]
    api.start("m0")
    assert [(m, u) for m, u, _ in transport.calls] == [
        ("GET", "https://api.example/v1/apps/workers/machines"),
        ("POST", "https://api.example/v1/apps/workers/machines/m0/start"),
    ]
    assert transport.calls[0][2]["Authorization"] == "Bearer fly-tok"


@pytest.mark.parametrize(
    ("transport", "message"),
    [
        (
            _Transport(error=BoundaryError("down")),
            "could not list the worker Machines: down",
        ),
        (_Transport(status=401), "HTTP 401"),
    ],
)
def test_api_failures_are_pool_errors(transport, message):
    with pytest.raises(sp.PoolError, match=message):
        _api(transport).machines()


def test_a_list_that_is_not_a_list_is_a_pool_error():
    class Garbled(_Transport):
        def __init__(self, body):
            super().__init__()
            self.body = body

        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            return HttpResponse(200, {}, self.body)

    with pytest.raises(sp.PoolError, match="not JSON"):
        _api(Garbled(b"nope")).machines()
    with pytest.raises(sp.PoolError, match="not a list"):
        _api(Garbled(b"{}")).machines()


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _scaler(transport, demand, clock=None, lines=None):
    return sp.PoolScaler(
        _api(transport),
        demand,
        clock=clock or _Clock(),
        log=(lines if lines is not None else []).append,
    )


def _started(transport):
    return [u.rsplit("/", 2)[-2] for m, u, _ in transport.calls if m == "POST"]


def test_the_scaler_starts_one_machine_per_run_without_a_worker():
    # Three runs need a worker; one Machine already runs, one is on its way.
    transport = _Transport(
        _machines("started", "starting", "stopped", "stopped", "stopped")
    )
    lines: list[str] = []
    assert _scaler(transport, lambda: 3, lines=lines).wake() == 1
    assert _started(transport) == ["m2"]
    assert lines == ["atlas-reviewer: started 1 worker Machine(s)"]


def test_the_scaler_starts_nothing_when_the_running_workers_cover_the_runs():
    transport = _Transport(_machines("started", "stopped"))
    assert _scaler(transport, lambda: 1).wake() == 0
    assert _started(transport) == []
    transport = _Transport(_machines("stopped"))
    assert _scaler(transport, lambda: 0).wake() == 0


def test_a_full_pool_names_the_runs_left_waiting_once_per_change():
    transport = _Transport(_machines("started", "stopped", "destroyed"))
    lines: list[str] = []
    clock = _Clock()
    need = [4]
    scaler = _scaler(transport, lambda: need[0], clock=clock, lines=lines)
    assert scaler.wake() == 1
    assert "4 review run(s) need a worker and the pool has 3 Machine(s)" in lines[0]
    transport.machines = _machines("started", "started", "destroyed")
    shortfall = [line for line in lines if "need a worker" in line]
    for step in (1, 2):  # still short by the same runs: no new line
        clock.now = step * sp.MIN_INTERVAL_S
        scaler.wake()
    assert [line for line in lines if "need a worker" in line] == shortfall
    need[0] = 5  # the shortfall changed: named again
    clock.now = 3 * sp.MIN_INTERVAL_S
    scaler.wake()
    assert "5 review run(s)" in lines[-1]
    need[0] = 1  # covered: nothing to say, and a later shortfall is new
    clock.now = 4 * sp.MIN_INTERVAL_S
    scaler.wake()
    need[0] = 5
    clock.now = 5 * sp.MIN_INTERVAL_S
    scaler.wake()
    assert sum("5 review run(s)" in line for line in lines) == 2


def test_a_failed_start_is_logged_and_the_rest_still_start():
    class OneFails(_Transport):
        def request(self, method, url, headers, body, timeout_s, max_bytes=None):
            if url.endswith("/m0/start"):
                self.calls.append((method, url, dict(headers)))
                return HttpResponse(412, {}, b"")
            return super().request(method, url, headers, body, timeout_s)

    transport = OneFails(_machines("stopped", "suspended"))
    lines: list[str] = []
    assert _scaler(transport, lambda: 2, lines=lines).wake() == 1
    assert _started(transport) == ["m0", "m1"]
    assert "could not start worker Machine m0: HTTP 412" in lines[0]


def test_a_pool_that_cannot_be_read_is_logged_never_raised():
    lines: list[str] = []
    down = _Transport(error=BoundaryError("down"))
    assert _scaler(down, lambda: 1, lines=lines).wake() == 0
    assert "the worker pool was not checked" in lines[0]

    def no_db():
        raise RuntimeError("db down")

    lines.clear()
    assert _scaler(_Transport(_machines("stopped")), no_db, lines=lines).wake() == 0
    assert "db down" in lines[0]


def test_the_scaler_looks_at_most_once_per_interval():
    transport = _Transport(_machines("stopped", "stopped"))
    clock = _Clock()
    need = [1]
    scaler = _scaler(transport, lambda: need[0], clock=clock)
    assert scaler.wake() == 1
    need[0] = 2
    clock.now = sp.MIN_INTERVAL_S - 0.1
    assert scaler.wake() == 0  # too soon: no look at all
    assert sum(1 for m, *_ in transport.calls if m == "GET") == 1
    clock.now = sp.MIN_INTERVAL_S
    assert scaler.wake() == 2


def test_a_wake_while_another_looks_leaves_it_to_that_one():
    entered, release = threading.Event(), threading.Event()

    def slow_demand():
        entered.set()
        release.wait(5)
        return 0

    scaler = _scaler(_Transport(), slow_demand)
    first = threading.Thread(target=scaler.wake)
    first.start()
    assert entered.wait(5)
    assert scaler.wake() == 0  # returns at once instead of queueing
    release.set()
    first.join(5)


def test_a_nudge_looks_on_its_own_thread_and_never_twice_at_once():
    entered, release = threading.Event(), threading.Event()
    callers = []

    def slow_demand():
        callers.append(threading.current_thread().name)
        entered.set()
        release.wait(5)
        return 0

    clock = _Clock()
    scaler = _scaler(_Transport(), slow_demand, clock=clock)
    scaler.nudge()  # returns at once
    assert entered.wait(5)
    scaler.nudge()  # a look is running: no second thread
    release.set()
    scaler._thread.join(5)
    assert callers == ["atlas-pool-scaler"]
    scaler.nudge()  # inside the interval: nothing starts
    assert not scaler._thread.is_alive() and callers == ["atlas-pool-scaler"]
    clock.now = sp.MIN_INTERVAL_S
    scaler.nudge()
    scaler._thread.join(5)
    assert len(callers) == 2


def test_the_token_never_goes_over_plain_http_off_the_private_network():
    for base in (
        "http://api.example",
        "ftp://x.internal",
        "http://evil.internal.example",
    ):
        with pytest.raises(ValueError, match="must be https"):
            sp.MachinesApi(base, "w", "t", transport=_Transport())
    sp.MachinesApi("http://_api.internal:4280", "w", "t", transport=_Transport())


def test_the_scaler_comes_from_the_environment():
    assert sp.pool_from_env({}, lambda: 0) is None
    with pytest.raises(ValueError, match="ATLAS_WORKER_FLY_TOKEN"):
        sp.pool_from_env({sp.WORKER_APP_ENV: "w"}, lambda: 0)
    transport = _Transport(_machines("stopped"))
    scaler = sp.pool_from_env(
        {
            sp.WORKER_APP_ENV: "w",
            sp.WORKER_TOKEN_ENV: "t",
            sp.MACHINES_API_ENV: "http://_api.internal:4280",
        },
        lambda: 1,
        transport=transport,
    )
    assert scaler is not None and scaler.wake() == 1
    assert transport.calls[0][1] == "http://_api.internal:4280/v1/apps/w/machines"
    default = sp.pool_from_env(
        {sp.WORKER_APP_ENV: "w", sp.WORKER_TOKEN_ENV: "t"}, lambda: 1
    )
    assert default is not None
    assert default._api._base == "https://api.machines.dev/v1/apps/w"


# -- fly.workers.toml -----------------------------------------------------------


def test_the_worker_app_runs_the_worker_and_stays_stopped_when_idle():
    assert WORKERS["app"] == "atlas-reviewer-workers"
    assert WORKERS["processes"] == {"worker": "worker"}
    # An idle worker exits 0; any policy that restarts it keeps it billing.
    assert WORKERS["restart"] == [{"policy": "never", "processes": ["worker"]}]


def test_the_worker_app_takes_no_inbound_traffic_and_has_no_volume():
    assert "http_service" not in WORKERS
    assert "services" not in WORKERS
    assert "mounts" not in WORKERS


def test_the_worker_reaches_the_services_private_inputs_port():
    service = tomllib.loads((ROOT / "fly.service.toml").read_text(encoding="utf-8"))
    url = WORKERS["env"]["ATLAS_COORDINATOR_URL"]
    assert url == f"http://{service['app']}.internal:8081"
    # The inputs port is never one the service publishes (D1232).
    assert service["http_service"]["internal_port"] != 8081
    # Every other setting both files carry has one value (#1473): the
    # service's is what a worker's review runs on.
    own = {"ATLAS_REVIEWER_STATE_DIR"}
    shared = (WORKERS["env"].keys() & service["env"].keys()) - own
    assert {"ATLAS_MODEL_STRONG", "ATLAS_MODEL_STRONG_WALL_FACTOR"} <= shared
    assert {k: WORKERS["env"][k] for k in shared} == {
        k: service["env"][k] for k in shared
    }


def test_the_worker_vm_size():
    assert WORKERS["vm"] == [
        {"size": "shared-cpu-2x", "memory": "2048mb", "processes": ["worker"]}
    ]


@pytest.mark.parametrize(
    ("concurrency", "transport", "said"),
    [
        (3, _Transport(_machines("stopped", "started")), "CONCURRENCY is 3"),
        (2, _Transport(_machines("stopped", "started")), None),
        (3, _Transport(status=401), "was not sized: could not list"),
    ],
)
def test_the_boot_names_a_concurrency_above_the_pool(concurrency, transport, said):
    lines: list[str] = []
    _scaler(transport, lambda: 0, lines=lines).compare(concurrency)
    assert [said in line for line in lines] == ([True] if said else [])
