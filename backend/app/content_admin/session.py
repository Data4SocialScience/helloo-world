"""Staff work uses a separate login and one bounded transaction per operation."""

from collections.abc import Callable
from time import monotonic
from typing import Any
from uuid import UUID

import psycopg
from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool

from app.content_admin.wire import body
from app.core.log import log_event
from app.errors import ApiError
from app.routes import SignedIn, Wired
from app.services import Services

IMPORT_SECONDS = 15

type Connection = psycopg.Connection[Any]
type Session = dict[str, Any]


def run[T](
    services: Services,
    subject: UUID,
    work: Callable[[Connection, Session], T],
    *,
    retry: bool = True,
    importing: bool = False,
    wait_for_import: bool = False,
) -> T:
    connector = services.staff_database
    if connector is None:
        raise ApiError("storage_unavailable")
    deadline = monotonic() + (IMPORT_SECONDS if importing else services.settings.commit_budget_s)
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
                    if importing:
                        # PostgreSQL 17 caps the transaction even across multiple statements.
                        conn.execute(
                            "SELECT set_config('transaction_timeout',%s,true), "
                            "set_config('lock_timeout',%s,true)",
                            (str(remaining), str(remaining)),
                        )
                        # Queue importers separately so an ordinary writer only waits for
                        # the active batch. Acquire before the 0003 content locks.
                        conn.execute("SELECT pg_advisory_xact_lock(70412,0)")
                        conn.execute("SELECT pg_advisory_xact_lock(70411,0)")
                    elif wait_for_import:
                        # Hold the shared gate through commit so an import cannot slip
                        # between the wait and the save or source restriction.
                        if not conn.execute(
                            "SELECT pg_try_advisory_xact_lock_shared(70411,0)"
                        ).fetchone()[0]:
                            start = monotonic()
                            conn.execute(
                                "SELECT set_config('lock_timeout','0',true), "
                                "set_config('statement_timeout',%s,true)",
                                (str((IMPORT_SECONDS + 1) * 1000),),
                            )
                            conn.execute("SELECT pg_advisory_xact_lock_shared(70411,0)")
                            deadline += monotonic() - start
                            conn.execute(
                                "SELECT set_config('lock_timeout',%s,true), "
                                "set_config('statement_timeout',%s,true)",
                                (str(remaining // 4), str(remaining)),
                            )
                    # Read permissions in a fresh statement after the roster lock.
                    conn.execute("SELECT content.actor()")
                    row = conn.execute(
                        "SELECT staff_id,permissions,review_classes FROM content.current_staff()"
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
            if not retry or attempt or monotonic() >= deadline:
                raise ApiError("storage_unavailable") from None
        except psycopg.errors.InsufficientPrivilege:
            raise ApiError("not_allowed") from None
        except psycopg.Error:
            raise ApiError("storage_unavailable") from None
    raise ApiError("storage_unavailable")


def stop_transaction[T](
    services: Services,
    subject: UUID,
    work: Callable[[Connection, Session], T],
    *,
    wait_for_import: bool = False,
) -> T:
    """Escalate uncertain stops without recording free text or request fields."""
    try:
        return run(services, subject, work, wait_for_import=wait_for_import)
    except ApiError as error:
        if error.status == 503:
            alarm(error)
        raise


def alarm(error: ApiError) -> None:
    cause = error.__context__ or error
    state = cause.sqlstate if isinstance(cause, psycopg.Error) else None
    log_event(
        "rights_stop_unconfirmed",
        "error",
        exception=type(cause).__name__,
        sqlstate=state or "none",
    )


def author(conn: Connection, actor: Session) -> None:
    if "author" not in actor["roles"]:
        raise ApiError("not_allowed")


def holds(conn: Connection, parent: UUID) -> list[Session]:
    rows = conn.execute(
        """
        SELECT h.id,h.origin,h.all_versions,h.reason,h.actor,h.placed_at,
               ARRAY(SELECT v.id FROM content.card_version v WHERE v.card=h.card
                     AND (h.all_versions OR EXISTS (
                        SELECT FROM content.restriction_version x
                        WHERE x.restriction=h.id AND x.version=v.id))
                     ORDER BY v.version),
               r.actor,r.resolved_at,r.reason
        FROM content.serving_restriction h LEFT JOIN content.resolution r ON r.restriction=h.id
        WHERE h.card=%s ORDER BY h.placed_at,h.id
    """,
        (parent,),
    ).fetchall()
    result = []
    for key, origin, all_versions, reason, who, when, versions, lifter, lifted, resolution in rows:
        item: Session = dict(
            hold_id=key,
            origin=origin,
            scope="all" if all_versions else "versions",
            reason=reason,
            placed_by=who,
            placed_at=when,
            versions=versions,
        )
        if lifted:
            item.update(lifted_at=lifted, resolution=resolution)
            if lifter:
                item["lifted_by"] = lifter
        result.append(item)
    return result


def add_staff_routes(app: FastAPI) -> None:
    @app.get("/api/admin/session", operation_id="getStaffSession")
    def session(identity: SignedIn, services: Wired, response: Response) -> Session:
        response.headers["Cache-Control"] = "no-store"
        return run(services, identity.subject, lambda _, actor: actor)

    @app.post("/api/admin/cards/{version_id}/rights-stops", operation_id="stopCardRights")
    async def stop(
        version_id: str, identity: SignedIn, services: Wired, request: Request, response: Response
    ) -> Session:
        response.headers["Cache-Control"] = "no-store"
        await run_in_threadpool(stop_transaction, services, identity.subject, author)
        data = await body(request, limit=16_384)
        reason = data.get("reason")
        if (
            set(data) != {"reason"}
            or not isinstance(reason, str)
            or not reason.strip()
            or len(reason) > 500
            or "\x00" in reason
        ):
            raise ApiError("invalid_input")
        try:
            version = UUID(version_id)
        except ValueError:
            raise ApiError("invalid_input") from None

        def apply(conn: Connection, actor: Session) -> tuple[UUID, UUID]:
            author(conn, actor)
            row = conn.execute(
                "SELECT card FROM content.card_version WHERE id=%s", (version,)
            ).fetchone()
            if row is None:
                raise ApiError("not_found")
            issue = conn.execute(
                "SELECT content.stop_card_rights(%s,%s)", (row[0], reason)
            ).fetchone()
            if not issue:
                raise ApiError("storage_unavailable")
            return row[0], issue[0]

        parent, issue_id = await run_in_threadpool(
            stop_transaction, services, identity.subject, apply
        )

        def readback(conn: Connection, actor: Session) -> Session:
            author(conn, actor)
            for item in holds(conn, parent):
                if item["hold_id"] == issue_id:
                    return item
            raise ApiError("storage_unavailable")

        return await run_in_threadpool(stop_transaction, services, identity.subject, readback)
