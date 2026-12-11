# SPDX-License-Identifier: MIT
"""The Postgres queue store (D1225). The fake-connection tests run
everywhere; the ones marked by `needs_db` run against the database
`ATLAS_TEST_DATABASE_URL` names (the `reviewer-queue-postgres` CI job)."""

from __future__ import annotations

import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest

from atlas_reviewer.domain import PrEvent
from atlas_reviewer.service import ServiceError, _queue_backend, open_board
from atlas_reviewer.service_pg import (
    MIGRATIONS,
    PgStore,
    QueueConflict,
    backend_from_env,
    connect,
    migrate,
)
from atlas_reviewer.service_queue import Board, FileStore, JobState, QueueError

DSN = os.environ.get("ATLAS_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not DSN, reason="ATLAS_TEST_DATABASE_URL is not set")
SECRET_DSN = "postgresql://atlas:hunter2-secret@db.internal:5432/atlas"


# -- a fake connection: a dict of rows keyed by queue name -------------------


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self.conn = conn
        self.rowcount = 0
        self._row: object = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=()):
        if self.conn.fail_next:
            self.conn.fail_next = False
            raise OSError("connection reset")
        sql = " ".join(query.split())
        rows = self.conn.rows
        if sql.startswith("SELECT coalesce"):
            self._row = (self.conn.schema,)
        elif sql.startswith("INSERT INTO atlas_schema"):
            self.conn.schema = params[0]
        elif sql.startswith("SELECT doc, version"):
            self._row = rows.get(params[0])
        elif sql.startswith("INSERT INTO atlas_queue"):
            name, doc = params
            self.rowcount = 0 if name in rows else 1
            rows.setdefault(name, (json.loads(json.dumps(doc.obj)), 1))
        elif sql.startswith("UPDATE atlas_queue"):
            doc, name, version = params
            current = rows.get(name)
            if current is not None and current[1] == version:
                rows[name] = (json.loads(json.dumps(doc.obj)), version + 1)
                self.rowcount = 1
            else:
                self.rowcount = 0
        if self.conn.lose_reply_once and sql.startswith(
            ("UPDATE", "INSERT INTO atlas_q")
        ):
            self.conn.lose_reply_once = False
            raise OSError("reply lost after commit")

    def fetchone(self):
        return self._row


class _FakeConn:
    def __init__(self) -> None:
        self.rows: dict[str, tuple[object, int]] = {}
        self.schema = 0
        self.closed = False
        self.fail_next = False
        self.lose_reply_once = False
        self.opened = 0

    def cursor(self):
        return _FakeCursor(self)

    @contextmanager
    def transaction(self):
        yield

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
    assert conn.rows["queue"] == ({"jobs": [], "seen": ["a"]}, 2)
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


def test_a_retry_of_a_write_whose_reply_was_lost_is_not_a_conflict():
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    store.write({"jobs": []})
    conn.lose_reply_once = True
    with pytest.raises(QueueError):
        store.write({"jobs": [], "n": 1})
    # The update did land; the Board's retry writes the same document.
    store.write({"jobs": [], "n": 1})
    store.write({"jobs": [], "n": 2})
    assert conn.rows["queue"] == ({"jobs": [], "n": 2}, 3)


def test_a_failed_operation_reconnects_on_the_next_one():
    conn = _FakeConn()
    store = PgStore("postgresql://x", connector=_connector(conn))
    store.read()
    conn.fail_next = True
    with pytest.raises(QueueError, match="cannot read") as caught:
        store.read()
    assert not isinstance(caught.value, QueueConflict)
    assert conn.closed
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
