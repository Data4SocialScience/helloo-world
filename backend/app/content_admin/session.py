"""Staff work uses a separate login and one bounded transaction per operation."""

from collections.abc import Callable
from time import monotonic
from typing import Any
from uuid import UUID

import psycopg
from fastapi import FastAPI, Response

from app.errors import ApiError
from app.routes import SignedIn, Wired
from app.services import Services

type Connection = psycopg.Connection[Any]
type Session = dict[str, Any]


def run[T](services: Services, subject: UUID, work: Callable[[Connection, Session], T]) -> T:
    connector = services.staff_database
    if connector is None:
        raise ApiError("storage_unavailable")
    deadline = monotonic() + services.settings.commit_budget_s
    for attempt in range(2):
        try:
            with connector.connect() as conn:
                if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                    raise ApiError("storage_unavailable")
                with conn.transaction():
                    remaining = int((deadline - monotonic()) * 1000)
                    if remaining < 4:
                        raise ApiError("storage_unavailable")
                    conn.execute("SET LOCAL ROLE staff_runtime")
                    conn.execute(
                        """SELECT set_config('lock_timeout',%s,true),
                           set_config('idle_in_transaction_session_timeout',%s,true),
                           set_config('statement_timeout',%s,true),
                           set_config('app.staff_subject',%s,true)""",
                        (str(remaining // 4), str(remaining // 2), str(remaining), str(subject)),
                    )
                    row = conn.execute(
                        """SELECT staff_id,permissions,review_classes FROM content.current_staff()
                           WHERE staff_id=content.actor()"""
                    ).fetchone()
                    if not row or not row[1]:
                        raise ApiError("not_allowed")
                    result = work(
                        conn, dict(staff_id=str(row[0]), roles=row[1], review_classes=row[2])
                    )
                    if monotonic() >= deadline:
                        raise ApiError("storage_unavailable")
                return result
        except (psycopg.errors.DeadlockDetected, psycopg.errors.LockNotAvailable):
            if attempt or monotonic() >= deadline:
                break
        except psycopg.errors.InsufficientPrivilege:
            raise ApiError("not_allowed") from None
        except psycopg.Error:
            raise ApiError("storage_unavailable") from None
    raise ApiError("storage_unavailable")


def add_staff_routes(app: FastAPI) -> None:
    @app.get("/api/admin/session", operation_id="getStaffSession")
    def session(identity: SignedIn, services: Wired, response: Response) -> Session:
        response.headers["Cache-Control"] = "no-store"
        return run(services, identity.subject, lambda _, actor: actor)
