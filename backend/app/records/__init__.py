"""Family transaction boundary (T2 PR C). Placeholder before the tests' red run:
it opens a plain transaction and binds nothing, so the tests show what is missing."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

import psycopg


class Role(StrEnum):
    APP = "app_runtime"
    WORKER = "worker_runtime"
    STAFF = "staff_runtime"


class ScopeError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class FamilyScope:
    family_id: UUID


@dataclass(frozen=True)
class WorkerLease:
    job_id: UUID
    lease_token: UUID


@contextmanager
def family_transaction(
    conn: psycopg.Connection[Any],
    role: Role,
    scope: FamilyScope,
    revision_expires_at: datetime | None = None,
    *,
    lease: WorkerLease | None = None,
) -> Iterator[psycopg.Connection[Any]]:
    with conn.transaction():
        yield conn
