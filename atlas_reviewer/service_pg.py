# SPDX-License-Identifier: MIT
"""The service's Postgres store (D1225): a schema migration runner and the
review queue kept as one row.

Chosen by ``ATLAS_QUEUE_BACKEND=postgres`` with the connection string in
``DATABASE_URL`` (the name ``fly mpg attach`` sets). The default backend
stays the JSON file on the volume, so nothing changes until the switch is
set.

The queue is one ``jsonb`` document per queue name, the same document
``FileStore`` writes, with a version number. A write is a compare-and-set
on that version: if another process wrote the row since this one read it,
the write is refused with :class:`QueueConflict` and nothing is
overwritten. One coordinator writes the queue today; the version is what
turns a second, unexpected writer into a loud error instead of a silent
lost update. Per-job rows with leased claims come with the worker loop
(plan §7.5, slice 3).

``psycopg`` is imported lazily, so the file backend never loads it. The
connection string carries a password: it is never logged or put in an
error message; ``where`` names only the queue.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from atlas_reviewer.service_queue import QueueError

BACKEND_ENV = "ATLAS_QUEUE_BACKEND"
DATABASE_URL_ENV = "DATABASE_URL"
BACKENDS = ("file", "postgres")

# The Developer plan pauses after 15 minutes idle and takes up to ~15 s to
# wake on the next connection (plan §7.1), so the connect bound covers a
# wake with room to spare. A statement bound keeps a stuck query from
# holding the queue lock forever.
CONNECT_TIMEOUT_S = 30
STATEMENT_TIMEOUT_MS = 15_000

# One advisory lock id for the migration runner, so two processes that
# boot together apply each migration once.
_MIGRATION_LOCK = 0x41544C4153  # "ATLAS"

MIGRATIONS: tuple[tuple[int, str], ...] = (
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS atlas_queue (
            name text PRIMARY KEY,
            doc jsonb NOT NULL,
            version bigint NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """,
    ),
)


class QueueConflict(QueueError):
    """Another process wrote the queue row since this one read it."""


class _Cursor(Protocol):
    rowcount: int

    def execute(self, query: Any, params: Any = ..., /) -> Any: ...

    def fetchone(self) -> Any: ...


class _Connection(Protocol):
    @property
    def closed(self) -> bool: ...

    def cursor(self) -> Any: ...

    def transaction(self) -> Any: ...

    def close(self) -> None: ...


Connect = Callable[[str], _Connection]


def connect(dsn: str) -> _Connection:
    """A psycopg 3 connection in autocommit mode: each operation opens its
    own ``transaction()`` block."""
    import psycopg  # only the postgres backend loads it

    conn: _Connection = psycopg.connect(
        dsn,
        autocommit=True,
        connect_timeout=CONNECT_TIMEOUT_S,
        options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS}",
    )
    return conn


def migrate(conn: _Connection) -> tuple[int, ...]:
    """Apply every migration the database has not recorded, in order,
    under one advisory lock. Returns the versions applied by this call."""
    applied: list[int] = []
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        cur.execute(
            "CREATE TABLE IF NOT EXISTS atlas_schema ("
            " version integer PRIMARY KEY,"
            " applied_at timestamptz NOT NULL DEFAULT now())"
        )
        cur.execute("SELECT coalesce(max(version), 0) FROM atlas_schema")
        row = cur.fetchone()
        current = int(row[0]) if row else 0
        for version, sql in MIGRATIONS:
            if version <= current:
                continue
            cur.execute(sql)
            cur.execute("INSERT INTO atlas_schema (version) VALUES (%s)", (version,))
            applied.append(version)
    return tuple(applied)


class PgStore:
    """The queue document as one ``atlas_queue`` row (see the module
    docstring). Not shared between Boards: each holds the version it last
    read or wrote."""

    def __init__(
        self, dsn: str, *, name: str = "queue", connector: Connect | None = None
    ) -> None:
        if not dsn:
            raise QueueError(f"{BACKEND_ENV}=postgres needs {DATABASE_URL_ENV}")
        self._dsn = dsn
        self._name = name
        self._connector = connector
        self._conn: _Connection | None = None
        self._version: int | None = None
        self._lock = threading.Lock()
        self.where = f"postgres:atlas_queue/{name}"

    def read(self) -> object | None:
        with self._lock:
            try:
                with self._transaction() as cur:
                    cur.execute(
                        "SELECT doc, version FROM atlas_queue WHERE name = %s",
                        (self._name,),
                    )
                    row = cur.fetchone()
            except Exception as exc:
                self._drop()
                raise QueueError(f"cannot read the review queue {self.where}") from exc
            if row is None:
                self._version = None
                return None
            self._version = int(row[1])
            return row[0]

    def write(self, doc: dict[str, object]) -> None:
        from psycopg.types.json import Jsonb

        with self._lock:
            expected = self._version
            try:
                with self._transaction() as cur:
                    if expected is None:
                        cur.execute(
                            "INSERT INTO atlas_queue (name, doc, version)"
                            " VALUES (%s, %s, 1) ON CONFLICT (name) DO NOTHING",
                            (self._name, Jsonb(doc)),
                        )
                    else:
                        cur.execute(
                            "UPDATE atlas_queue SET doc = %s, version = version + 1,"
                            " updated_at = now() WHERE name = %s AND version = %s",
                            (Jsonb(doc), self._name, expected),
                        )
                    written = cur.rowcount == 1
                    if not written:
                        written = self._already_landed(cur, doc, expected)
            except Exception as exc:
                self._drop()
                raise QueueError(f"cannot save the review queue {self.where}") from exc
            if not written:
                raise QueueConflict(
                    f"the review queue {self.where} was changed by another"
                    " process; refusing to overwrite it"
                )
            self._version = (expected or 0) + 1

    def _already_landed(
        self, cur: _Cursor, doc: dict[str, object], expected: int | None
    ) -> bool:
        """A write whose commit landed but whose reply was lost is retried
        by the Board after its save backoff; that retry finds its own
        document one version on, which is not a conflict."""
        cur.execute(
            "SELECT doc, version FROM atlas_queue WHERE name = %s", (self._name,)
        )
        row = cur.fetchone()
        return (
            row is not None
            and int(row[1]) == (expected or 0) + 1
            and row[0] == json.loads(json.dumps(doc))
        )

    @contextmanager
    def _transaction(self) -> Iterator[_Cursor]:
        if self._conn is None or self._conn.closed:
            self._conn = (self._connector or connect)(self._dsn)
            migrate(self._conn)
        with self._conn.transaction(), self._conn.cursor() as cur:
            yield cur

    def _drop(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001, S110 - already failing; reconnect next time
                pass


def backend_from_env(env: dict[str, str] | Any) -> str:
    """``file`` (the default) or ``postgres``; anything else is an error."""
    value = (env.get(BACKEND_ENV) or "file").strip().lower()
    if value not in BACKENDS:
        raise QueueError(f"{BACKEND_ENV} must be one of {', '.join(BACKENDS)}")
    return value
