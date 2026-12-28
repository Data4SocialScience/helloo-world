"""The family transaction boundary (T2 PR C; brief section 3; schema.md
"Transaction invariant").

Every family read or write runs inside `family_transaction`. It opens a fresh
transaction on the caller's connection and, before any family statement:

- switches to the runtime role with SET LOCAL ROLE (a service logs in as its
  own NOINHERIT identity; the database refuses an inheriting login's writes);
- binds the trusted family ID, and the app's revision expiry or the worker's
  job lease, as transaction-local settings through bound parameters.

Missing or invalid inputs fail closed with a fixed reason before any SQL runs.
One connection holds one scope at a time, across threads too: use one
connection per thread and per request.

Inside the scope the handle sends one command per call, and only plain reads
and writes (SELECT, INSERT, UPDATE, DELETE, WITH, VALUES, TABLE, MERGE).
Transaction control, SAVEPOINT, SET, RESET, DISCARD, DO, CALL, several
commands at once and any set_config call are refused before they reach the
database, and the transaction rolls back. This text check catches mistakes in
trusted code; it is not a barrier against hostile SQL, which must never reach
the handle. Behind it:

- before commit, the boundary re-reads the role and every binding; any change
  rolls the whole transaction back, earlier writes included (scope_changed).
  It sees final values only, so a change undone before the end is not caught;
- it then fires deferred checks and resets the role and every app setting at
  session level, so whatever ran, none of them outlives the scope;
- if the transaction ended inside the scope, which can happen only through the
  caller's own connection, work before that point may already be committed. The
  boundary reports transaction_ended, never a rollback, and closes the
  connection;
- if a statement failed, the boundary rolls back and asks the database what
  happened to the scope's own transaction (pg_xact_status). Only a committed
  one is transaction_ended (T2 re-check N1). Otherwise the error is re-raised,
  or, when the block swallowed it, reported as transaction_failed, and the
  connection is kept (N2).

The scope ends with the transaction, at commit or rollback, and the handle is
closed with it, so the connection is safe to reuse after commit, rollback or an
error, and a kept handle cannot reach the next scope.

The family ID must come from the authenticated binding (T3), never from
request data: `FamilyScope` accepts only a `uuid.UUID`, never text to parse.
The settings are not authentication; they only carry a decision already made.

There are no savepoints, because three database checks recognise this
transaction's own rows by xmin, and a savepoint would hide them (schema.md
"No savepoints").
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.abc import Params
from psycopg.pq import TransactionStatus

__all__ = [
    "FamilyScope",
    "FamilyTransaction",
    "Result",
    "Role",
    "ScopeError",
    "WorkerLease",
    "family_transaction",
]

Reason = Literal[
    "family_id_invalid",
    "role_invalid",
    "revision_expiry_invalid",
    "revision_expiry_not_allowed",
    "lease_invalid",
    "lease_not_allowed",
    "nested_scope",
    "connection_closed",
    "statement_refused",
    "scope_changed",
    "scope_closed",
    "transaction_ended",
    "transaction_failed",
]

NIL = UUID(int=0)
# Static text or psycopg composition only; values always go in params.
Statement = str | sql.SQL | sql.Composed


class ScopeError(Exception):
    """A family scope was refused. The reason is fixed and holds no data."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


class Role(StrEnum):
    """The runtime roles that may hold a family scope. Staff never do."""

    APP = "app_runtime"
    WORKER = "worker_runtime"


def _trusted_id(value: object) -> bool:
    return type(value) is UUID and value != NIL


@dataclass(frozen=True, slots=True)
class FamilyScope:
    """The authorized family, as the authenticated binding produced it."""

    family_id: UUID

    def __post_init__(self) -> None:
        if not _trusted_id(self.family_id):
            raise ScopeError("family_id_invalid")


@dataclass(frozen=True, slots=True)
class WorkerLease:
    """The job and lease token the worker holds while it finishes a job."""

    job_id: UUID
    lease_token: UUID

    def __post_init__(self) -> None:
        if not (_trusted_id(self.job_id) and _trusted_id(self.lease_token)):
            raise ScopeError("lease_invalid")


_ALLOWED = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE", "WITH", "VALUES", "TABLE", "MERGE"})
# Leading whitespace, line comments and block comments without a nested opener.
_LEADING = re.compile(r"\s+|--[^\n]*(?:\n|\Z)|/\*(?:(?!/\*).)*?\*/", re.S)
_WORD = re.compile(r"[A-Za-z]+")


def _refused(text: str) -> bool:
    """True unless `text` is one plain read or write. No ';' means one command:
    PostgreSQL separates commands only with it, and values go in params."""
    if ";" in text or "set_config" in text.lower():
        return True
    position = 0
    while match := _LEADING.match(text, position):
        position = match.end()
    word = _WORD.match(text, position)
    return word is None or word.group().upper() not in _ALLOWED


class Result:
    """The rows and row count of one statement. No cursor, no connection."""

    __slots__ = ("_rows", "rowcount")

    def __init__(self, rows: list[tuple[Any, ...]], rowcount: int) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows.pop(0) if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        rows, self._rows = self._rows, []
        return rows


class FamilyTransaction:
    """Statements inside one family scope. No transaction control."""

    __slots__ = ("__conn", "role", "scope")

    def __init__(self, conn: psycopg.Connection[Any], role: Role, scope: FamilyScope) -> None:
        self.__conn: psycopg.Connection[Any] | None = conn
        self.role = role
        self.scope = scope

    def _close(self) -> None:
        self.__conn = None

    def execute(self, query: Statement, params: Params | None = None) -> Result:
        conn = self.__conn
        if conn is None:
            raise ScopeError("scope_closed")
        text = query if isinstance(query, str) else query.as_string(conn)
        if _refused(text):
            raise ScopeError("statement_refused")
        if conn.info.transaction_status not in (
            TransactionStatus.INTRANS,
            TransactionStatus.INERROR,
        ):
            conn.close()
            raise ScopeError("transaction_ended")
        cursor = conn.execute(query, params)
        rows = cursor.fetchall() if cursor.description is not None else []
        return Result(list(rows), cursor.rowcount)


def _check(role: object, revision_expires_at: object, lease: object) -> None:
    if type(role) is not Role:
        raise ScopeError("role_invalid")
    if role is Role.APP:
        if (
            type(revision_expires_at) is not datetime
            or revision_expires_at.utcoffset() is None
            or revision_expires_at <= datetime.now(UTC)
        ):
            raise ScopeError("revision_expiry_invalid")
        if lease is not None:
            raise ScopeError("lease_not_allowed")
    else:
        if revision_expires_at is not None:
            raise ScopeError("revision_expiry_not_allowed")
        if lease is not None and type(lease) is not WorkerLease:
            raise ScopeError("lease_invalid")


_NAMES = (
    "app.family_id",
    "app.revision_expires_at",
    "app.job_id",
    "app.lease_token",
    "app.scope_marker",
)
_BIND = sql.SQL("SELECT {}").format(
    sql.SQL(", ").join(
        sql.SQL("set_config({}, %s, true)").format(sql.Literal(name)) for name in _NAMES
    )
)
_MARKER = sql.SQL("SELECT coalesce(current_setting('app.scope_marker', true), '')")
_BOUND = sql.SQL("SELECT current_user::text, {}").format(
    sql.SQL(", ").join(
        sql.SQL("coalesce(current_setting({}, true), '')").format(sql.Literal(name))
        for name in _NAMES
    )
)
# Session level, inside the committing transaction: nothing survives it.
_RESET = sql.SQL("SELECT set_config('role', 'none', false), {}").format(
    sql.SQL(", ").join(
        sql.SQL("set_config({}, '', false)").format(sql.Literal(name)) for name in _NAMES
    )
)

_active: set[int] = set()
_active_lock = threading.Lock()


def _committed(conn: psycopg.Connection[Any], xid: str) -> bool:
    """Roll back whatever is open, then ask what became of the scope's own
    transaction. True means its work is stored."""
    conn.rollback()
    row = conn.execute("SELECT pg_xact_status(%s::xid8)", (xid,)).fetchone()
    conn.rollback()  # the question itself opens a transaction without autocommit
    return row is not None and row[0] == "committed"


def _ended(conn: psycopg.Connection[Any], marker: str) -> bool:
    """True if the scope's transaction is no longer the open one."""
    if conn.info.transaction_status != TransactionStatus.INTRANS:
        return True
    row = conn.execute(_MARKER).fetchone()
    return row is None or row[0] != marker


@contextmanager
def family_transaction(
    conn: psycopg.Connection[Any],
    role: Role,
    scope: FamilyScope,
    revision_expires_at: datetime | None = None,
    *,
    lease: WorkerLease | None = None,
) -> Iterator[FamilyTransaction]:
    """Run one transaction as `role`, scoped to `scope`'s family.

    The app passes the future time its corrections keep prior values until
    (T11 sets the period); the worker passes none, and its lease only when it
    finishes a job. Commits when the block ends; rolls back on any error.
    """
    _check(role, revision_expires_at, lease)
    if type(scope) is not FamilyScope:
        raise ScopeError("family_id_invalid")
    if conn.closed:
        raise ScopeError("connection_closed")
    with _active_lock:
        if id(conn) in _active or conn.info.transaction_status != TransactionStatus.IDLE:
            raise ScopeError("nested_scope")
        _active.add(id(conn))
    try:
        yield from _scope(conn, role, scope, revision_expires_at, lease)
    finally:
        with _active_lock:
            _active.discard(id(conn))


def _scope(
    conn: psycopg.Connection[Any],
    role: Role,
    scope: FamilyScope,
    revision_expires_at: datetime | None,
    lease: WorkerLease | None,
) -> Iterator[FamilyTransaction]:
    marker = str(uuid4())
    values: Sequence[str] = (
        str(scope.family_id),
        revision_expires_at.isoformat() if revision_expires_at is not None else "",
        str(lease.job_id) if lease is not None else "",
        str(lease.lease_token) if lease is not None else "",
        marker,
    )
    handle = FamilyTransaction(conn, role, scope)
    committing = False
    settled = False  # the failed transaction has already been judged
    xid: str | None = None
    try:
        if conn.autocommit:
            conn.execute("BEGIN")
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role.value)))
        conn.execute(_BIND, values)
        row = conn.execute("SELECT pg_current_xact_id()::text").fetchone()
        xid = str(row[0]) if row else None
        try:
            yield handle
        finally:
            handle._close()
        # A statement failed and the block carried on.
        if conn.info.transaction_status == TransactionStatus.INERROR and xid is not None:
            if _committed(conn, xid):
                conn.close()
                raise ScopeError("transaction_ended")
            settled = True
            raise ScopeError("transaction_failed")
        if _ended(conn, marker):
            conn.close()
            raise ScopeError("transaction_ended")
        if conn.execute(_BOUND).fetchone() != (str(role), *values):
            raise ScopeError("scope_changed")
        conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
        conn.execute(_RESET)
        committing = True
        conn.commit()
    except BaseException as error:
        if conn.closed or committing or settled:
            # A failed COMMIT has already rolled the transaction back.
            raise
        if conn.info.transaction_status == TransactionStatus.INERROR:
            if xid is None:
                conn.rollback()
            elif _committed(conn, xid):
                conn.close()
                raise ScopeError("transaction_ended") from error
            raise
        if _ended(conn, marker):
            conn.close()
            if isinstance(error, ScopeError) and error.reason == "transaction_ended":
                raise
            raise ScopeError("transaction_ended") from error
        conn.rollback()
        raise
