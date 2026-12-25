"""The family transaction boundary (T2 PR C; brief section 3; schema.md
"Transaction invariant").

Every family read or write runs inside `family_transaction`. It opens a fresh
transaction on the caller's connection and, before any family statement:

- switches to the runtime role with SET LOCAL ROLE (a service logs in as its
  own NOINHERIT identity; the database refuses an inheriting login role);
- binds the trusted family ID, and the app's revision expiry or the worker's
  job lease, as transaction-local settings through bound parameters.

The scope ends with the transaction, at commit or rollback, so the connection
is safe to reuse after commit, rollback or an error. Missing or invalid inputs
fail closed with a fixed reason before any SQL runs. A nested scope, or a
statement that changes the role or family partway through, rolls the whole
transaction back.

The family ID must come from the authenticated binding (T3), never from
request data: `FamilyScope` accepts only a `uuid.UUID`, never text to parse.
The settings are not authentication; they only carry a decision already made.

The handle offers statements only. It has no savepoints, because three
database checks recognise this transaction's own rows by xmin, and a savepoint
would hide them (schema.md "No savepoints").
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.abc import Params
from psycopg.pq import TransactionStatus

__all__ = [
    "FamilyScope",
    "FamilyTransaction",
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
    "scope_changed",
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


class FamilyTransaction:
    """Statements inside one family scope. No transaction control."""

    __slots__ = ("_conn", "role", "scope")

    def __init__(self, conn: psycopg.Connection[Any], role: Role, scope: FamilyScope) -> None:
        self._conn = conn
        self.role = role
        self.scope = scope

    def execute(self, query: Statement, params: Params | None = None) -> psycopg.Cursor[Any]:
        return self._conn.execute(query, params)


def _check(
    role: object,
    revision_expires_at: object,
    lease: object,
) -> None:
    if type(role) is not Role:
        raise ScopeError("role_invalid")
    if role is Role.APP:
        if type(revision_expires_at) is not datetime or revision_expires_at.utcoffset() is None:
            raise ScopeError("revision_expiry_invalid")
        if lease is not None:
            raise ScopeError("lease_not_allowed")
    else:
        if revision_expires_at is not None:
            raise ScopeError("revision_expiry_not_allowed")
        if lease is not None and type(lease) is not WorkerLease:
            raise ScopeError("lease_invalid")


_SETTINGS = sql.SQL(
    "SELECT set_config('app.family_id', %s, true), "
    "set_config('app.revision_expires_at', %s, true), "
    "set_config('app.job_id', %s, true), "
    "set_config('app.lease_token', %s, true)"
)
_BOUND = sql.SQL(
    "SELECT current_user::text, "
    "coalesce(current_setting('app.family_id', true), ''), "
    "coalesce(current_setting('app.revision_expires_at', true), ''), "
    "coalesce(current_setting('app.job_id', true), ''), "
    "coalesce(current_setting('app.lease_token', true), '')"
)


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

    The app passes the revision expiry its corrections keep prior values until
    (T11 sets the period); the worker passes none, and its lease only when it
    finishes a job. Commits when the block ends; rolls back on any error.
    """
    _check(role, revision_expires_at, lease)
    if type(scope) is not FamilyScope:
        raise ScopeError("family_id_invalid")
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise ScopeError("nested_scope")
    expected = (
        str(role),
        str(scope.family_id),
        revision_expires_at.isoformat() if revision_expires_at is not None else "",
        str(lease.job_id) if lease is not None else "",
        str(lease.lease_token) if lease is not None else "",
    )
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role.value)))
        conn.execute(_SETTINGS, expected[1:])
        yield FamilyTransaction(conn, role, scope)
        # Any statement that changed the role or a binding partway through
        # rolls everything back, writes made before the change included.
        if conn.execute(_BOUND).fetchone() != expected:
            raise ScopeError("scope_changed")
