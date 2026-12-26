"""Synthetic fixtures for the T3 additions to the schema (migration 0002).

Builds on tests/t2_support.py without changing it. Every object migration 0002
adds is named only inside SQL, so this module imports before the migration
exists and each test then fails on its own. Synthetic data only: no real
names, no real addresses, no reviewed wording.
"""

import hashlib
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import time, timedelta
from queue import Queue
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from tests.support import BACKEND
from tests.t2_support import APP, NOW, connect, insert, refusal, scoped, transaction

# Error classes, as in the T2 tests.
DENIED = psycopg.errors.InsufficientPrivilege
CHECK = psycopg.errors.CheckViolation
UNIQUE = psycopg.errors.UniqueViolation
NOT_NULL = psycopg.errors.NotNullViolation
INVALID = (psycopg.IntegrityError, psycopg.errors.RaiseException)

# Contract names (schema.md, "T3 additions · migration 0002").
T3_TABLES = ("consent_item", "settings", "onboarding_step")
ITEM_KEYS = ("adult_caregiver", "provider_notice", "not_medical")
STEPS = ("preferences", "child")
OUTCOMES = ("done", "skipped")
LOOKUP = "sign_in_lookup"
LOOKUP_FUNCTION = "family.signed_in_family(uuid)"
SUPABASE_ROLES = ("anon", "authenticated", "service_role")
FIXED_PATH = ["search_path=pg_catalog, pg_temp"]

# The "before user created" hook: name and schema proposed by this PR.
HOOK_SCHEMA = "signup"
HOOK_NAME = "before_user_created"
HOOK_FUNCTION = f"{HOOK_SCHEMA}.{HOOK_NAME}(jsonb)"
AUTH_ADMIN = "supabase_auth_admin"
REJECTION = {"error": {"http_code": 400, "message": "use_email_code"}}

# Building defaults (decision H): 09:00 to 20:00, check-ins on.
PROMPT_START = time(9)
PROMPT_END = time(20)
LATER = NOW + timedelta(minutes=5)


def version_of(label: str) -> bytes:
    """A 32-byte SHA-256 of synthetic placeholder wording, as text_version."""
    return hashlib.sha256(f"PLACEHOLDER_UNREVIEWED {label}".encode()).digest()


STORAGE_WORDING = version_of("storage wording 1")


class Household:
    """One synthetic family as T3 creates it. Fresh IDs for every instance."""

    def __init__(self, subject: UUID | None = None) -> None:
        self.family = uuid4()
        self.account = uuid4()
        self.caregiver = uuid4()
        self.subject = subject or uuid4()
        self.consent = uuid4()
        self.child = uuid4()
        self.items: dict[str, UUID] = {}

    def add(self, db: psycopg.Connection[Any], table: str, **fields: Any) -> Any:
        return insert(db, "family." + table, family_id=self.family, **fields)

    def start(self, db: psycopg.Connection[Any]) -> None:
        """POST /api/account: family, account, caregiver and settings together."""
        self.add(db, "family", created_at=NOW, time_zone="UTC")
        self.add(db, "account", id=self.account, subject=self.subject, created_at=NOW)
        self.add(db, "caregiver", id=self.caregiver, account=self.account, joined_at=NOW)
        self.add(
            db,
            "settings",
            country=None,
            checkins_on=True,
            prompt_start=PROMPT_START,
            prompt_end=PROMPT_END,
            version=1,
            updated_at=NOW,
        )

    def choose_storage(
        self,
        db: psycopg.Connection[Any],
        key: UUID,
        version: int,
        storage_on: bool,
        *,
        wording: bytes = STORAGE_WORDING,
        chosen_at: Any = NOW,
    ) -> None:
        self.add(
            db,
            "consent",
            id=key,
            version=version,
            storage_on=storage_on,
            retention_policy="pilot",
            chosen_at=chosen_at,
            wording_version=wording,
        )

    def agree(
        self,
        db: psycopg.Connection[Any],
        item_key: str,
        text_version: bytes,
        *,
        key: UUID | None = None,
        accepted_at: Any = NOW,
    ) -> UUID:
        key = key or uuid4()
        self.add(
            db,
            "consent_item",
            id=key,
            item_key=item_key,
            text_version=text_version,
            accepted_at=accepted_at,
        )
        return key

    def step(self, db: psycopg.Connection[Any], step: str, outcome: str, at: Any = NOW) -> None:
        self.add(db, "onboarding_step", step=step, outcome=outcome, at=at)

    def add_child(self, db: psycopg.Connection[Any], alias: str, key: UUID | None = None) -> UUID:
        key = key or uuid4()
        self.add(
            db,
            "child",
            id=key,
            alias=alias,
            birth_year=2019,
            birth_month=5,
            reporter=self.caregiver,
            version=1,
        )
        return key

    def started(self) -> "Household":
        with scoped(APP, self.family) as db:
            self.start(db)
        return self

    def populate(self) -> "Household":
        """A row in every T3 table, a storage choice and a child called Sam."""
        with scoped(APP, self.family) as db:
            self.start(db)
            self.choose_storage(db, self.consent, 1, True)
            for item_key in ITEM_KEYS:
                self.items[item_key] = self.agree(db, item_key, version_of(item_key))
            self.step(db, "preferences", "done")
            self.step(db, "child", "skipped")
            self.add_child(db, "Sam", self.child)
        return self


@contextmanager
def refused(
    db: psycopg.Connection[Any],
    error: Any = INVALID,
    reason: str | None = None,
    data: tuple[Any, ...] = (),
) -> Iterator[None]:
    """As t2_support.rejected, and the refusal must carry a fixed reason.

    A reason names the constraint or guard that must refuse it. Data are
    synthetic values that must not appear in the error's message, detail,
    hint or context (for guards raised by the schema's own functions).
    """
    with pytest.raises(error) as caught, db.transaction():
        yield
        db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    name = refusal(caught.value)
    assert name, "a refusal must name a fixed constraint or guard"
    if reason is not None:
        assert name == reason
    diag = caught.value.diag
    text = " ".join(
        part
        for part in (diag.message_primary, diag.message_detail, diag.message_hint, diag.context)
        if part
    )
    for value in data:
        assert str(value) not in text, "the refusal carries row data"


def lookup(db: psycopg.Connection[Any], subject: UUID | None) -> Any:
    return db.execute("SELECT family.signed_in_family(%s)", (subject,)).fetchone()[0]  # type: ignore[index]


def call_hook(db: psycopg.Connection[Any], event: Any) -> Any:
    query = sql.SQL("SELECT {}(%s)").format(sql.Identifier(HOOK_SCHEMA, HOOK_NAME))
    return db.execute(query, (Jsonb(event),)).fetchone()[0]  # type: ignore[index]


def signup_event(provider: str | None, email: str | None) -> dict[str, Any]:
    """The hook input Supabase documents: the new user under "user", its
    provider in app_metadata. Synthetic values only (192.0.2.0/24 is a
    documentation range)."""
    app_metadata = {} if provider is None else {"provider": provider, "providers": [provider]}
    return {
        "metadata": {
            "uuid": str(uuid4()),
            "time": NOW.isoformat(),
            "name": "before-user-created",
            "ip_address": "192.0.2.1",
        },
        "user": {
            "id": str(uuid4()),
            "aud": "authenticated",
            "role": "",
            "email": email,
            "phone": "",
            "app_metadata": app_metadata,
            "user_metadata": {},
            "identities": [],
            "is_anonymous": False,
        },
    }


def present(db: psycopg.Connection[Any], *names: str) -> set[str]:
    """The roles among these that exist on this database."""
    rows = db.execute("SELECT rolname::text FROM pg_roles WHERE rolname = ANY(%s)", (list(names),))
    return {row[0] for row in rows}


TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")


def table_privileges(db: psycopg.Connection[Any], role: str, relation: str) -> set[str]:
    return {
        privilege
        for privilege in TABLE_PRIVILEGES
        if db.execute(
            "SELECT has_table_privilege(%s, %s::regclass, %s)", (role, relation, privilege)
        ).fetchone()[0]  # type: ignore[index]
    }


def column_privileges(
    db: psycopg.Connection[Any], role: str, relation: str, privilege: str
) -> set[str]:
    rows = db.execute(
        """SELECT a.attname::text FROM pg_attribute a
           WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped
             AND has_column_privilege(%s, a.attrelid, a.attnum, %s)""",
        (relation, role, privilege),
    )
    return {row[0] for row in rows}


def acl(db: psycopg.Connection[Any], query: str, *args: Any) -> set[tuple[str, str]]:
    """(grantee, privilege) pairs from an aclexplode query; PUBLIC by name."""
    return {(str(grantee), str(privilege)) for grantee, privilege in db.execute(query, args)}


def function_acl(db: psycopg.Connection[Any], function: str) -> set[tuple[str, str]]:
    return acl(
        db,
        """SELECT CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee)::text END,
                  x.privilege_type FROM pg_proc p,
                  aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) x
           WHERE p.oid = %s::regprocedure""",
        function,
    )


def schema_acl(db: psycopg.Connection[Any], schema: str) -> set[tuple[str, str]]:
    return acl(
        db,
        """SELECT CASE WHEN x.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee)::text END,
                  x.privilege_type FROM pg_namespace n,
                  aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) x
           WHERE n.nspname = %s""",
        schema,
    )


def wait_until_blocked(holder: psycopg.Connection[Any], pid: int, future: Future[Any]) -> None:
    """Return once the backend `pid` waits on the holder's transaction."""
    deadline = monotonic() + 10
    while (
        holder.info.backend_pid
        not in holder.execute("SELECT pg_blocking_pids(%s)", (pid,)).fetchone()[0]  # type: ignore[index]
    ):
        if future.done():
            future.result()
            pytest.fail("the second transaction finished without waiting for the first")
        if monotonic() >= deadline:
            pytest.fail("no lock wait on the first transaction was observed")


def overlap(
    first_family: UUID,
    first: Callable[[psycopg.Connection[Any]], Any],
    second_family: UUID,
    second: Callable[[psycopg.Connection[Any]], Any],
    *,
    commit: bool = True,
) -> Future[Any]:
    """Two app transactions on two connections, deterministically overlapping.

    The first runs and stays open; the second starts on another connection
    and must be seen waiting on the first; then the first commits (or rolls
    back). Returns the second's future: its result or its error.
    """
    ready: Queue[int] = Queue()

    def contend() -> Any:
        with scoped(APP, second_family) as db:
            db.execute("SET LOCAL lock_timeout = '20s'")
            ready.put(db.info.backend_pid)
            return second(db)

    with ThreadPoolExecutor(max_workers=1) as pool, connect() as conn:
        with transaction(conn, APP, first_family) as holder:
            first(holder)
            future = pool.submit(contend)
            wait_until_blocked(holder, ready.get(timeout=10), future)
            if not commit:
                raise psycopg.Rollback()
        return future


def migrate(folder: Any) -> subprocess.CompletedProcess[str]:
    """Run the T1 migration runner as migrator against the test database."""
    url = os.environ.get("MIGRATOR_DATABASE_URL")
    assert url, "MIGRATOR_DATABASE_URL is not set; run through `make test`"
    return subprocess.run(
        [sys.executable, "scripts/migrate.py", "--migrations", str(folder)],
        cwd=BACKEND,
        env={**os.environ, "MIGRATOR_DATABASE_URL": url},
        capture_output=True,
        text=True,
        check=False,
    )


APPLICATION_SCHEMAS = ("family", "content", "ops", "app", HOOK_SCHEMA)


def t3_surface(db: psycopg.Connection[Any]) -> dict[str, Any]:
    """What the T2 inventory does not pin: function bodies in every
    application schema (the hook's schema included), the hook schema's ACL,
    and the sign_in_lookup role's flags and memberships."""
    functions = {
        name: [owner, definer, volatility, config, digest]
        for name, owner, definer, volatility, config, digest in db.execute(
            """SELECT p.oid::regprocedure::text, pg_get_userbyid(p.proowner)::text, p.prosecdef,
                      p.provolatile::text, p.proconfig, md5(p.prosrc)
               FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
               WHERE n.nspname = ANY(%s)""",
            (list(APPLICATION_SCHEMAS),),
        )
    }
    role = db.execute(
        """SELECT rolcanlogin, rolinherit, rolsuper, rolcreaterole, rolcreatedb,
                  rolreplication, rolbypassrls FROM pg_roles WHERE rolname = %s""",
        (LOOKUP,),
    ).fetchone()
    memberships = sorted(
        " ".join(map(str, row))
        for row in db.execute(
            """SELECT pg_get_userbyid(roleid)::text, pg_get_userbyid(member)::text,
                      admin_option, inherit_option, set_option FROM pg_auth_members
               WHERE roleid = %s::regrole OR member = %s::regrole""",
            (LOOKUP, LOOKUP),
        )
    )
    return {
        "functions": functions,
        "hook_schema": sorted(schema_acl(db, HOOK_SCHEMA)),
        "lookup_role": role,
        "lookup_memberships": memberships,
    }


NAMED_SCHEMA = re.compile(r"\b(family|content|ops|app)\s*\.", re.IGNORECASE)
