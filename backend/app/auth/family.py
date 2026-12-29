"""The family a verified sign-in may use (schema.md, "Sign-in identity").

The only place a request's `FamilyScope` is built (T2 note n2). The subject
comes from the verified token, never from request data, and the lookup runs
outside any family scope as `app_runtime`, the one role allowed to call it.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import psycopg

from app.errors import ApiError
from app.records import FamilyScope, Role


def signed_in_family(conn: psycopg.Connection[Any], subject: UUID) -> UUID | None:
    """The family ID of this verified subject, or None."""
    with conn.transaction():
        conn.execute(f"SET LOCAL ROLE {Role.APP.value}")
        conn.execute("SELECT pg_advisory_xact_lock(70403, hashtext(%s::uuid::text))", (subject,))
        reserved = conn.execute("SELECT content.staff_reserved(%s)", (subject,)).fetchone()
        if not reserved or reserved[0] is not False:
            raise ApiError("not_allowed")
        row = conn.execute("SELECT family.signed_in_family(%s)", (subject,)).fetchone()
    family_id: UUID | None = row[0] if row else None
    return family_id


def scope_for(conn: psycopg.Connection[Any], subject: UUID) -> FamilyScope | None:
    """The scope of this verified subject's family, or None if it has none."""
    family_id = signed_in_family(conn, subject)
    return None if family_id is None else FamilyScope(family_id)


def new_scope() -> FamilyScope:
    """The scope of a family about to be created: a fresh ID nobody holds."""
    return FamilyScope(uuid4())
