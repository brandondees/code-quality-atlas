# SPDX-License-Identifier: MIT
"""The Postgres queue store (D1225). The fake-connection tests run
everywhere; the ones marked by `needs_db` run against the database
`ATLAS_TEST_DATABASE_URL` names (the `reviewer-queue-postgres` CI job)."""

from __future__ import annotations

import json
import os
import ssl
import uuid
from pathlib import Path

import pytest

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.service import ServiceError, _queue_backend, open_board
from atlas_reviewer.service_pg import (
    MAX_UNSURE,
    MIGRATIONS,
    PgStore,
    QueueConflict,
    backend_from_env,
    connect,
    connect_args,
    migrate,
)
from atlas_reviewer.service_queue import Board, FileStore, JobState, QueueError

from . import crowded_board

DSN = os.environ.get("ATLAS_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not DSN, reason="ATLAS_TEST_DATABASE_URL is not set")
SECRET_DSN = "postgresql://atlas:hunter2-secret@db.internal:5432/atlas"


# -- a fake connection: a dict of rows keyed by queue name -------------------


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn
        self.rowcount = 0
        self._row: object = None

    def execute(self, query, params=()):
        if self.conn.fail_next:
            self.conn.fail_next = False
            raise OSError("connection reset")
        sql = " ".join(query.split())
        rows = self.conn.rows
        writes = sql.startswith(("UPDATE", "INSERT INTO atlas_q"))
        if writes and self.conn.refuse_writes:
            raise OSError("cannot execute UPDATE in a read-only transaction")
        if writes and self.conn.lands_late is not None:
            rows["queue"], self.conn.lands_late = self.conn.lands_late, None
        if sql.startswith("SELECT coalesce"):
            self._row = (self.conn.schema,)
        elif sql.startswith("INSERT INTO atlas_schema"):
            self.conn.schema = params[0]
        elif sql.startswith("SELECT doc, version"):
            row = rows.get(params[0])
            self._row = None if row is None else row[:2]
        elif sql.startswith("SELECT version, write_id"):
            row = rows.get(params[0])
            self._row = None if row is None else row[1:]
        elif sql.startswith("INSERT INTO atlas_queue"):
            name, doc, write_id = params
            self.rowcount = 0 if name in rows else 1
            rows.setdefault(name, (json.loads(doc), 1, write_id))
        elif sql.startswith("UPDATE atlas_queue"):
            doc, write_id, name, version = params
            current = rows.get(name)
            if current is not None and current[1] == version:
                rows[name] = (json.loads(doc), version + 1, write_id)
                self.rowcount = 1
            else:
                self.rowcount = 0
        if self.conn.lose_reply_once and writes:
            self.conn.lose_reply_once = False
            raise OSError("reply lost after commit")

    def fetchone(self):
        return self._row


class _FakeConn:
    def __init__(self) -> None:
        self.rows: dict[str, tuple[object, int, str]] = {}
        self.schema = 0
        self.closed = False
        self.fail_next = False
        self.lose_reply_once = False
        self.refuse_writes = False
        self.lands_late: tuple[object, int, str] | None = None
        self.opened = 0
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return _FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def _connector(conn: _FakeConn):
    def connect_(dsn):
        conn.closed = False
        conn.opened += 1
        return conn

    return connect_


def test_the_store_round_trips_the_document_and_bumps_the_version():
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    assert store.read() is None
    store.write({"jobs": []})
    store.write({"jobs": [], "seen": ["a"]})
    assert conn.rows["queue"][:2] == ({"jobs": [], "seen": ["a"]}, 2)
    assert conn.schema == MIGRATIONS[-1][0]
    again = PgStore("postgresql://x", connector=_connector(conn))
    assert again.read() == {"jobs": [], "seen": ["a"]}


def test_a_second_writer_is_refused_rather_than_overwritten():
    conn = _FakeConn()
    first = PgStore("postgresql://x", connector=_connector(conn))
    second = PgStore("postgresql://x", connector=_connector(conn))
    first.read()
    second.read()
    first.write({"jobs": [], "by": "first"})
    with pytest.raises(QueueConflict):
        second.write({"jobs": [], "by": "second"})
    assert conn.rows["queue"][0] == {"jobs": [], "by": "first"}


def test_a_first_write_racing_another_first_write_is_a_conflict():
    conn = _FakeConn()
    first = PgStore("postgresql://x", connector=_connector(conn))
    second = PgStore("postgresql://x", connector=_connector(conn))
    first.read()
    second.read()
    first.write({"jobs": [], "by": "first"})
    with pytest.raises(QueueConflict):
        second.write({"jobs": [], "by": "second"})


@pytest.mark.parametrize("retry", [{"jobs": [], "n": 1}, {"jobs": [], "n": 0}])
def test_the_write_after_a_lost_reply_is_not_a_conflict(retry):
    """The lost write landed. The Board either retries the same document
    or, having rolled its change back, writes a different one; both
    replace the landed write instead of wedging the queue."""
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    conn.lose_reply_once = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    assert conn.rows["queue"][:2] == ({"jobs": [], "n": 1}, 2)
    store.write(retry)
    store.write({"jobs": [], "n": 2})
    assert conn.rows["queue"][:2] == ({"jobs": [], "n": 2}, 4)


def test_a_landed_write_followed_by_a_failure_before_sending_still_recovers():
    """Write A lands but its reply is lost; write B's connection fails
    before its update reaches the server; write C still finds A."""
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    conn.lose_reply_once = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    real_connector = store._connector

    def refuse(dsn):
        raise OSError("still waking")

    store._connector = refuse
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 2})
    store._connector = real_connector
    store.write({"jobs": [], "n": 3})
    assert conn.rows["queue"][:2] == ({"jobs": [], "n": 3}, 3)


@pytest.mark.parametrize("outage", ["unreachable", "read-only"])
def test_an_outage_of_any_length_after_a_landed_write_still_recovers(outage):
    """Issue #1472's retries save every second for as long as the store is
    down. Each failure was remembered as a write that may have landed, so
    `MAX_UNSURE` of them pushed out the one that had: the store then took its
    own row for another writer's, and refused every save until a restart."""
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    conn.lose_reply_once = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    healthy = store._connector

    def refuse(dsn):
        raise OSError("still down")

    if outage == "unreachable":
        store._connector = refuse
    else:
        conn.refuse_writes = True
    for _ in range(MAX_UNSURE + 1):
        with pytest.raises(QueueError, match="cannot save"):
            store.write({"jobs": [], "n": 2})
    store._connector = healthy
    conn.refuse_writes = False
    store.write({"jobs": [], "n": 3})
    assert conn.rows["queue"][:2] == ({"jobs": [], "n": 3}, 3)


def test_a_lost_write_that_lands_under_the_next_one_is_refused_once_only():
    """The server can still be committing the lost write when the next one
    has checked the row. That one is refused, and the one after it finds the
    landed write."""
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    before = conn.rows["queue"]
    conn.lose_reply_once = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    conn.lands_late, conn.rows["queue"] = conn.rows["queue"], before
    with pytest.raises(QueueConflict):
        store.write({"jobs": [], "n": 2})
    store.write({"jobs": [], "n": 3})
    assert conn.rows["queue"][:2] == ({"jobs": [], "n": 3}, 3)


def test_the_unconfirmed_writes_are_bounded(monkeypatch):
    monkeypatch.setattr("atlas_reviewer.service_pg.MAX_UNSURE", 2)
    conn = _FakeConn()
    conn.refuse_writes = True
    store = PgStore("postgresql://x", connector=_connector(conn))
    for _ in range(5):
        with pytest.raises(QueueError):
            store.write({"jobs": []})
    assert len(store._unsure) == 2


def test_a_lost_reply_whose_write_never_landed_writes_over_the_old_version():
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    conn.fail_next = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    store.write({"jobs": [], "n": 0})
    assert conn.rows["queue"][:2] == ({"jobs": [], "n": 0}, 2)


def test_another_writer_after_a_lost_reply_is_still_a_conflict():
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    other = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    conn.lose_reply_once = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    other.read()
    other.write({"jobs": [], "by": "other"})
    with pytest.raises(QueueConflict):
        store.write({"jobs": [], "n": 0})
    assert conn.rows["queue"][0] == {"jobs": [], "by": "other"}


def test_a_failed_operation_reconnects_on_the_next_one():
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    conn.fail_next = True
    with pytest.raises(QueueError, match="cannot read") as caught:
        store.read()
    assert not isinstance(caught.value, QueueConflict)
    assert conn.closed
    assert conn.rollbacks == 1
    assert store.read() is None
    assert conn.opened == 2


def test_a_close_that_fails_after_a_failure_still_reconnects():
    conn = _FakeConn()

    def broken_close():
        raise OSError("already gone")

    conn.close = broken_close
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    conn.fail_next = True
    with pytest.raises(QueueError):
        store.read()
    assert store.read() is None
    assert conn.opened == 2


def test_a_failed_connect_is_a_queue_error_that_never_names_the_dsn():
    def refuse(dsn):
        raise OSError(f"could not connect to {dsn}")

    store = PgStore(SECRET_DSN, connector=refuse)
    with pytest.raises(QueueError) as caught:
        store.read()
    assert "hunter2" not in str(caught.value)
    assert "hunter2" not in store.where
    with pytest.raises(QueueError, match="cannot save"):
        store.write({"jobs": []})


def test_an_empty_dsn_is_refused():
    with pytest.raises(QueueError, match="DATABASE_URL"):
        PgStore("")


def test_a_board_on_the_store_survives_a_restart():
    conn = _FakeConn()
    board = Board(PgStore("postgresql://x", connector=_connector(conn)))
    board.enqueue(PrEvent("o/r", 7, "a" * 40))
    job = board.claim()
    assert job is not None
    restarted = Board(PgStore("postgresql://x", connector=_connector(conn)))
    # A job left running by a stopped process is queued again (_RELOAD).
    assert restarted.states() == (("a" * 40, JobState.QUEUED),)


ISOLATED = pytest.mark.parametrize(
    ("call", "start"),
    [pytest.param(call, start, id=name) for name, call, start in crowded_board.cases()],
)


@ISOLATED
def test_a_call_for_one_pull_request_leaves_the_others_alone(call, start):
    """`test_service_queue_isolation.py`, on this store (#1470)."""
    crowded_board.check(
        lambda: PgStore("postgresql://x", connector=_connector(_FakeConn())),
        call,
        start,
    )


def test_a_migration_that_fails_on_a_new_connection_closes_it():
    conn = _FakeConn()
    conn.fail_next = True
    store = PgStore("postgresql://x", connector=_connector(conn))
    with pytest.raises(QueueError):
        store.read()
    assert conn.closed
    assert store.read() is None


def test_connect_args_split_the_url():
    args = connect_args("postgresql://u%40x:p%2Fw@db.flycast:6543/atlas%20q")
    assert args == {
        "user": "u@x",
        "password": "p/w",
        "host": "db.flycast",
        "port": 6543,
        "database": "atlas q",
        "timeout": 30,
    }
    bare = connect_args("postgres://u@db")
    assert (bare["password"], bare["port"], bare["database"]) == (None, 5432, None)


@pytest.mark.parametrize(
    ("mode", "check_hostname", "verify"),
    [
        ("require", False, ssl.CERT_NONE),
        ("verify-ca", False, ssl.CERT_REQUIRED),
        ("verify-full", True, ssl.CERT_REQUIRED),
    ],
)
def test_connect_args_follow_libpq_sslmode(mode, check_hostname, verify):
    context = connect_args(f"postgres://u@db/a?sslmode={mode}")["ssl_context"]
    assert context.check_hostname is check_hostname
    assert context.verify_mode == verify


def test_connect_args_disable_turns_tls_off_and_prefer_leaves_it_opportunistic():
    disabled = connect_args("postgres://u@db/a?sslmode=disable")
    assert disabled["ssl_context"] is False
    for mode in ("", "allow", "prefer"):
        query = f"?sslmode={mode}" if mode else ""
        # pg8000's default (None) uses TLS when the server offers it.
        assert "ssl_context" not in connect_args(f"postgres://u@db/a{query}")


def test_a_null_queue_row_is_refused():
    conn = _FakeConn()
    conn.rows["queue"] = (None, 3, "w")
    with pytest.raises(QueueError, match="null"):
        PgStore("postgresql://x", connector=_connector(conn)).read()


@pytest.mark.file_queue
def test_a_queue_file_holding_null_is_refused(tmp_path):
    path = tmp_path / "queue.json"
    path.write_text("null", encoding="utf-8")
    with pytest.raises(QueueError):
        Board(path)


@pytest.mark.parametrize(
    "dsn",
    [
        "mysql://u:hunter2-secret@db/a",
        "postgres:///a",
        "postgres://u:hunter2-secret@db/a?sslmode=bogus",
    ],
)
def test_connect_args_refuse_what_they_cannot_use_without_echoing_it(dsn):
    with pytest.raises(QueueError) as caught:
        connect_args(dsn)
    assert "hunter2" not in str(caught.value)


@pytest.mark.parametrize(
    ("value", "backend"),
    [("", "file"), ("file", "file"), (" Postgres ", "postgres")],
)
def test_the_backend_switch_reads_file_or_postgres(value, backend):
    assert backend_from_env({"ATLAS_QUEUE_BACKEND": value}) == backend


def test_an_unknown_backend_stops_the_boot():
    with pytest.raises(ServiceError, match="ATLAS_QUEUE_BACKEND"):
        _queue_backend({"ATLAS_QUEUE_BACKEND": "redis"})


def test_postgres_without_a_database_url_stops_the_boot():
    with pytest.raises(ServiceError, match="DATABASE_URL"):
        _queue_backend({"ATLAS_QUEUE_BACKEND": "postgres", "DATABASE_URL": " "})
    assert (
        _queue_backend({"ATLAS_QUEUE_BACKEND": "postgres", "DATABASE_URL": SECRET_DSN})
        == "postgres"
    )


def test_postgres_with_the_inbox_off_stops_the_boot():
    env = {"ATLAS_QUEUE_BACKEND": "postgres", "DATABASE_URL": SECRET_DSN}
    with pytest.raises(ServiceError, match="ATLAS_SERVICE_INBOX"):
        _queue_backend(env, inbox=False)
    assert _queue_backend({}, inbox=False) == "file"


class _Config:
    def __init__(self, backend: str, state_dir: Path) -> None:
        self.queue_backend = backend
        self.state_dir = state_dir


@pytest.mark.file_queue
def test_open_board_keeps_the_file_by_default(tmp_path):
    board = open_board(_Config("file", tmp_path), {})
    assert isinstance(board._store, FileStore)
    assert board._store.path == tmp_path / "queue.json"


def test_open_board_uses_the_database_url_on_postgres(tmp_path, monkeypatch):
    opened: list[str] = []

    def fake_connect(dsn):
        opened.append(dsn)
        return _FakeConn()

    monkeypatch.setattr("atlas_reviewer.service_pg.connect", fake_connect)
    board = open_board(_Config("postgres", tmp_path), {"DATABASE_URL": SECRET_DSN})
    assert isinstance(board._store, PgStore)
    assert opened == [SECRET_DSN]
    assert not (tmp_path / "queue.json").exists()


# -- against a real server -------------------------------------------------


@needs_db
def test_migrations_apply_once():
    conn = connect(DSN)
    try:
        migrate(conn)
        assert migrate(conn) == ()
    finally:
        conn.close()


@needs_db
def test_a_real_server_refuses_a_second_writer_and_round_trips():
    name = f"test-{uuid.uuid4()}"
    first = PgStore(DSN, name=name)
    second = PgStore(DSN, name=name)
    assert first.read() is None
    assert second.read() is None
    first.write({"jobs": [], "n": 1})
    with pytest.raises(QueueConflict):
        second.write({"jobs": [], "n": 2})
    assert second.read() == {"jobs": [], "n": 1}
    second.write({"jobs": [], "n": 2})
    with pytest.raises(QueueConflict):
        first.write({"jobs": [], "n": 3})
    assert PgStore(DSN, name=name).read() == {"jobs": [], "n": 2}


@needs_db
def test_calls_for_one_pull_request_leave_the_others_alone_on_a_real_server():
    # One connection for every queue: a store keeps its own open.
    conn = connect(DSN)
    try:
        for _name, call, start in crowded_board.cases():
            crowded_board.check(
                lambda: PgStore(
                    DSN, name=f"test-{uuid.uuid4()}", connector=lambda _dsn: conn
                ),
                call,
                start,
            )
    finally:
        conn.close()


def test_connect_sets_the_statement_bound_and_closes_on_failure(monkeypatch):
    import pg8000.dbapi

    made: list[_FakeConn] = []
    seen: list[str] = []

    def fake_connect(**kwargs):
        conn = _FakeConn()
        conn.fail_next = bool(made)
        made.append(conn)
        return conn

    monkeypatch.setattr(pg8000.dbapi, "connect", fake_connect)

    def execute(self, query, params=()):
        if self.conn.fail_next:
            raise OSError("reset")
        seen.append(query)

    monkeypatch.setattr(_FakeCursor, "execute", execute)
    conn = connect("postgres://u@db/a")
    assert seen == ["SET statement_timeout = 15000"]
    assert conn.commits == 1
    with pytest.raises(OSError):
        connect("postgres://u@db/a")
    assert made[1].closed
