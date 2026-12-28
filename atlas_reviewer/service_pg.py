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

``pg8000`` (pure Python, BSD-3-Clause) is imported lazily, so the file backend never loads it. The
connection string carries a password: it is never logged or put in an
error message; ``where`` names only the queue.
"""

from __future__ import annotations

import json
import ssl
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol
from urllib.parse import parse_qs, unquote, urlsplit

from atlas_reviewer.service_queue import QueueError

BACKEND_ENV = "ATLAS_QUEUE_BACKEND"
DATABASE_URL_ENV = "DATABASE_URL"
BACKENDS = ("file", "postgres")

# The Developer plan pauses after 15 minutes idle and takes up to ~15 s to
# wake on the next connection (plan §7.1), so the connect bound covers a
# wake with room to spare. A statement bound keeps a stuck query from
# holding the queue lock forever.
CONNECT_TIMEOUT_S = 30

# Unconfirmed writes remembered at once. Only a write that was sent counts,
# and one found in the row is confirmed, so an outage of any length keeps the
# write that landed. Reaching this takes that many writes that were sent and
# failed with none of them in the row; past it the oldest are forgotten, and
# one that lands after all shows up as a conflict, the safe side.
MAX_UNSURE = 64
STATEMENT_TIMEOUT_MS = 15_000

# One advisory lock id for the migration runner, so two processes that
# boot together apply each migration once.
_MIGRATION_LOCK = 0x41544C4153  # "ATLAS"

# A migration is one statement or a tuple of them: pg8000 sends each
# statement as its own prepared query, which holds one command.
MIGRATIONS: tuple[tuple[int, str | tuple[str, ...]], ...] = (
    (
        1,
        """
        CREATE TABLE IF NOT EXISTS atlas_queue (
            name text PRIMARY KEY,
            doc jsonb NOT NULL,
            version bigint NOT NULL,
            write_id text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """,
    ),
    (
        # The remote review runs (D1230, `service_dispatch`): one row per
        # review the coordinator hands to a worker, and the run files the
        # worker streams back, in order, as appended chunks.
        2,
        (
            """
            CREATE TABLE IF NOT EXISTS atlas_runs (
                id bigserial PRIMARY KEY,
                token text UNIQUE,
                event jsonb NOT NULL,
                round_log bytea NOT NULL,
                state text NOT NULL DEFAULT 'queued',
                worker text NOT NULL DEFAULT '',
                lease_id text NOT NULL DEFAULT '',
                lease_until timestamptz,
                cancel boolean NOT NULL DEFAULT false,
                result jsonb,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now()
            )
            """,
            (
                "CREATE INDEX IF NOT EXISTS atlas_runs_queued"
                " ON atlas_runs (id) WHERE state = 'queued'"
            ),
            """
            CREATE TABLE IF NOT EXISTS atlas_run_chunks (
                run_id bigint NOT NULL REFERENCES atlas_runs (id) ON DELETE CASCADE,
                seq bigserial,
                name text NOT NULL,
                at_offset bigint NOT NULL,
                data bytea NOT NULL,
                PRIMARY KEY (run_id, seq)
            )
            """,
        ),
    ),
    (
        # The lenses an earlier run of the head finished (#1526). NULL from a
        # coordinator of before this column, which refuses the file back.
        3,
        "ALTER TABLE atlas_runs ADD COLUMN IF NOT EXISTS lens_ledger bytea",
    ),
)


class QueueConflict(QueueError):
    """Another process wrote the queue row since this one read it."""


class _Cursor(Protocol):
    rowcount: int

    def execute(self, query: Any, params: Any = ..., /) -> Any: ...

    def fetchone(self) -> Any: ...


class _Connection(Protocol):
    def cursor(self) -> Any: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def close(self) -> None: ...


Connect = Callable[[str], _Connection]


def connect_args(dsn: str) -> dict[str, Any]:
    """``pg8000.dbapi.connect`` keywords for a ``postgres://`` URL.
    ``sslmode`` follows libpq: ``disable`` never uses TLS (pg8000 needs
    ``ssl_context=False`` for that); unset, ``allow`` and ``prefer`` use
    TLS when the server offers it, unverified (pg8000's default, ``None``;
    Fly's private network is already encrypted); ``require`` insists on
    TLS without checking the certificate, as libpq does; ``verify-ca``
    checks the chain and ``verify-full`` the host name too."""
    url = urlsplit(dsn)
    if url.scheme not in {"postgres", "postgresql"} or not url.hostname:
        raise QueueError(f"{DATABASE_URL_ENV} is not a postgres:// URL")
    query = parse_qs(url.query)
    sslmode = (query.get("sslmode") or [""])[0]
    args: dict[str, Any] = {
        "user": unquote(url.username or ""),
        "password": unquote(url.password) if url.password is not None else None,
        "host": url.hostname,
        "port": url.port or 5432,
        "database": unquote(url.path.lstrip("/")) or None,
        "timeout": CONNECT_TIMEOUT_S,
    }
    if sslmode == "disable":
        args["ssl_context"] = False
        return args
    if sslmode in {"", "allow", "prefer"}:
        return args
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise QueueError(f"{DATABASE_URL_ENV} has an sslmode this store cannot use")
    context = ssl.create_default_context()
    if sslmode != "verify-full":
        context.check_hostname = False
    if sslmode == "require":
        context.verify_mode = ssl.CERT_NONE
    args["ssl_context"] = context
    return args


def connect(dsn: str) -> _Connection:
    """A pg8000 DB-API connection with the statement bound set. Every
    operation is one transaction, committed or rolled back by the
    caller."""
    import pg8000.dbapi  # type: ignore[import-untyped]  # postgres backend only; no stubs

    conn: _Connection = pg8000.dbapi.connect(**connect_args(dsn))
    try:
        cur = conn.cursor()
        cur.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}")
        conn.commit()
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def _transaction(conn: _Connection) -> Iterator[_Cursor]:
    cur = conn.cursor()
    try:
        yield cur
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def migrate(conn: _Connection) -> tuple[int, ...]:
    """Apply every migration the database has not recorded, in order,
    under one advisory lock. Returns the versions applied by this call."""
    applied: list[int] = []
    with _transaction(conn) as cur:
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
            for statement in (sql,) if isinstance(sql, str) else sql:
                cur.execute(statement)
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
        # write id -> version of every write since the last confirmed read
        # or write whose outcome is unknown: it was sent and its connection
        # failed, so it may have committed. Kept as a set, not only the
        # latest, because a later attempt can fail while an earlier one
        # landed (round-2 review of #1225).
        self._unsure: dict[str, int] = {}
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
            self._unsure.clear()
            if row is None:
                self._version = None
                return None
            if row[0] is None:
                raise QueueError(f"the review queue {self.where} holds null")
            self._version = int(row[1])
            return row[0]

    def write(self, doc: dict[str, object]) -> None:
        text = json.dumps(doc)
        write_id = uuid.uuid4().hex
        with self._lock:
            expected = self._version
            sent = False
            try:
                with self._transaction() as cur:
                    self._resolve_unsure(cur)
                    expected = self._version
                    sent = True
                    if expected is None:
                        cur.execute(
                            "INSERT INTO atlas_queue (name, doc, version, write_id)"
                            " VALUES (%s, %s::jsonb, 1, %s)"
                            " ON CONFLICT (name) DO NOTHING",
                            (self._name, text, write_id),
                        )
                    else:
                        cur.execute(
                            "UPDATE atlas_queue SET doc = %s::jsonb,"
                            " version = version + 1, write_id = %s,"
                            " updated_at = now()"
                            " WHERE name = %s AND version = %s",
                            (text, write_id, self._name, expected),
                        )
                    written = cur.rowcount == 1
            except Exception as exc:
                if sent:
                    self._remember_unsure(write_id, (expected or 0) + 1)
                self._drop()
                raise QueueError(f"cannot save the review queue {self.where}") from exc
            if not written:
                # The unconfirmed writes stay: one of them can have landed
                # between the check above and this write.
                raise QueueConflict(
                    f"the review queue {self.where} was changed by another"
                    " process; refusing to overwrite it"
                )
            self._unsure.clear()
            self._version = (expected or 0) + 1

    def _remember_unsure(self, write_id: str, version: int) -> None:
        self._unsure[write_id] = version
        while len(self._unsure) > MAX_UNSURE:
            del self._unsure[next(iter(self._unsure))]

    def _resolve_unsure(self, cur: _Cursor) -> None:
        """Find the version to write over. After writes whose replies were
        lost, the row may hold one of them: if its write id and version
        match any of them, that write landed, its version is this store's
        from here on, and the next write replaces it (the Board may since
        have rolled the change back, so the document need not match). The
        other writes at or below that version can no longer land, so they are
        forgotten. Any other row is left to the compare-and-set to judge."""
        if not self._unsure:
            return
        cur.execute(
            "SELECT version, write_id FROM atlas_queue WHERE name = %s",
            (self._name,),
        )
        row = cur.fetchone()
        if row is None or self._unsure.get(str(row[1])) != int(row[0]):
            return
        landed = self._version = int(row[0])
        self._unsure = {
            write_id: version
            for write_id, version in self._unsure.items()
            if version > landed
        }

    @contextmanager
    def _transaction(self) -> Iterator[_Cursor]:
        if self._conn is None:
            self._conn = _open_migrated(self._connector, self._dsn)
        with _transaction(self._conn) as cur:
            yield cur

    def _drop(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            _close_quietly(conn)


def _open_migrated(connector: Connect | None, dsn: str) -> _Connection:
    """A new connection on a migrated database; one that fails to migrate
    is closed before the error is raised."""
    conn = (connector or connect)(dsn)
    try:
        migrate(conn)
    except Exception:
        _close_quietly(conn)
        raise
    return conn


def _close_quietly(conn: _Connection) -> None:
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
