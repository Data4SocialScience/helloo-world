"""T2 PR C: the typed family transaction boundary (T2-02, brief section 3).

Every family transaction binds the trusted family identity and the runtime role
with transaction-local settings, the scope ends at commit and rollback, missing
or invalid trusted IDs fail closed before any SQL, and a connection is safe to
reuse after commit, rollback or an error. Synthetic data only.
"""

import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.records import FamilyScope, Role, ScopeError, WorkerLease, family_transaction
from tests.t2_support import APP, NOW, WORKER, Sample, connect, scoped

pytestmark = pytest.mark.database

EXPIRY = datetime.now(UTC) + timedelta(days=30)


def bound(tx):
    """The identity and scope a statement inside the transaction runs with."""
    return tx.execute(
        """SELECT current_user::text,
                  nullif(current_setting('app.family_id', true), ''),
                  nullif(current_setting('app.revision_expires_at', true), ''),
                  nullif(current_setting('app.job_id', true), ''),
                  nullif(current_setting('app.lease_token', true), '')"""
    ).fetchone()


def outside(db):
    """What is left on the connection once the transaction has ended. Without
    autocommit this read opens a transaction of its own; it is closed again, as
    the boundary refuses to bind a scope inside caller state (nested_scope)."""
    state = db.execute(
        """SELECT current_user::text = session_user::text,
                  nullif(current_setting('app.family_id', true), ''),
                  nullif(current_setting('app.revision_expires_at', true), ''),
                  nullif(current_setting('app.job_id', true), ''),
                  nullif(current_setting('app.lease_token', true), '')"""
    ).fetchone()
    if not db.autocommit:
        db.rollback()
    return state


CLEAN = (True, None, None, None, None)


def family(tx):
    return [row[0] for row in tx.execute("SELECT family_id FROM family.family").fetchall()]


def two_families():
    a, b = Sample(), Sample()
    for s in (a, b):
        with scoped(APP, s.family) as db:
            s.start(db)
    return a, b


def idle(db):
    return db.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


@pytest.mark.parametrize("autocommit", [True, False])
def test_T2_02_binds_role_and_family_then_clears_at_commit(autocommit):
    a, b = two_families()
    with connect() as db:
        db.autocommit = autocommit
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            role, scope, expiry, job, lease = bound(tx)
            assert (role, scope, job, lease) == (APP, str(a.family), None, None)
            assert datetime.fromisoformat(expiry) == EXPIRY
            assert family(tx) == [a.family]
        assert idle(db)
        assert outside(db) == CLEAN
        # Reuse after commit: the next scope sees only its own family.
        with family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY) as tx:
            assert family(tx) == [b.family]
        assert outside(db) == CLEAN


def test_T2_02_commit_persists_and_rollback_discards():
    a = Sample()
    with connect() as db:
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            a.start(tx)
        with (
            pytest.raises(LookupError),
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            raise LookupError("synthetic failure")
        assert idle(db)
        assert outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            assert tx.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


def test_T2_02_connection_reusable_after_database_error():
    a, b = two_families()
    with connect() as db:
        with (
            pytest.raises(psycopg.errors.InsufficientPrivilege),
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            # A row for another family fails the scope's write check.
            tx.execute(
                "INSERT INTO family.family (family_id, created_at, time_zone) VALUES (%s,%s,%s)",
                (uuid4(), NOW, "UTC"),
            )
        assert idle(db)
        assert outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY) as tx:
            assert family(tx) == [b.family]


def test_T2_02_worker_binds_lease_only_for_its_transaction():
    a, _ = two_families()
    lease = WorkerLease(job_id=uuid4(), lease_token=uuid4())
    with connect() as db:
        with family_transaction(db, Role.WORKER, FamilyScope(a.family), lease=lease) as tx:
            assert bound(tx) == (
                WORKER,
                str(a.family),
                None,
                str(lease.job_id),
                str(lease.lease_token),
            )
        assert outside(db) == CLEAN
        with family_transaction(db, Role.WORKER, FamilyScope(a.family)) as tx:
            assert bound(tx) == (WORKER, str(a.family), None, None, None)


@pytest.mark.parametrize(
    "value",
    [None, "", str(uuid4()), uuid4().bytes, uuid4().int, UUID(int=0)],
    ids=["missing", "empty", "string", "bytes", "integer", "nil"],
)
def test_T2_02_untrusted_family_ids_fail_closed(value):
    """Only a UUID object, as an authenticated binding produces it, is a scope.
    Request text is never parsed into authority."""
    with pytest.raises(ScopeError) as caught:
        FamilyScope(value)
    assert caught.value.reason == "family_id_invalid"


@pytest.mark.parametrize(
    "role",
    ["app_runtime", "staff_runtime", "postgres", None],
    ids=["role-text", "staff", "superuser", "missing"],
)
def test_T2_02_only_typed_runtime_roles_open_family_scope(role):
    a = Sample()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, role, FamilyScope(a.family), EXPIRY),
        ):
            pytest.fail("the block must not run")
        assert caught.value.reason == "role_invalid"
        assert idle(db) and outside(db) == CLEAN
    assert {member.value for member in Role} == {APP, WORKER}


@pytest.mark.parametrize(
    "role, expiry, lease, reason",
    [
        (Role.APP, None, None, "revision_expiry_invalid"),
        (Role.APP, datetime(2030, 1, 1), None, "revision_expiry_invalid"),
        (Role.APP, "2030-01-01T00:00:00+00:00", None, "revision_expiry_invalid"),
        (Role.APP, EXPIRY, WorkerLease(uuid4(), uuid4()), "lease_not_allowed"),
        (Role.WORKER, EXPIRY, None, "revision_expiry_not_allowed"),
    ],
    ids=["app-no-expiry", "naive-expiry", "text-expiry", "app-lease", "worker-expiry"],
)
def test_T2_02_invalid_bindings_fail_before_any_sql(role, expiry, lease, reason):
    a = Sample()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, role, FamilyScope(a.family), expiry, lease=lease),
        ):
            pytest.fail("the block must not run")
        assert caught.value.reason == reason
        assert idle(db) and outside(db) == CLEAN


@pytest.mark.parametrize(
    "lease",
    [(uuid4(), str(uuid4())), (str(uuid4()), uuid4()), (UUID(int=0), uuid4())],
    ids=["text-token", "text-job", "nil-job"],
)
def test_T2_02_invalid_worker_lease_fails_closed(lease):
    with pytest.raises(ScopeError) as caught:
        WorkerLease(*lease)
    assert caught.value.reason == "lease_invalid"


def test_T2_02_nested_scope_refused_and_outer_rolled_back():
    a, b = two_families()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            with family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY):
                pytest.fail("a nested scope must not open")
        assert caught.value.reason == "nested_scope"
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            assert tx.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


def test_T2_02_open_caller_transaction_refused():
    """A scope is bound only on a fresh transaction, never inside caller state."""
    a = Sample()
    with connect() as db:
        db.autocommit = False
        db.execute("SELECT 1")
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY),
        ):
            pytest.fail("the block must not run")
        assert caught.value.reason == "nested_scope"
        db.rollback()


@pytest.mark.parametrize(
    "change",
    [
        lambda tx, other: tx.execute(
            "SELECT set_config('app.family_id', %s, true)", (str(other.family),)
        ),
        lambda tx, other: tx.execute("SELECT set_config('app.family_id', '', true)"),
        lambda tx, other: tx.execute("RESET ROLE"),
        lambda tx, other: tx.execute("SET LOCAL ROLE worker_runtime"),
    ],
    ids=["rebind-family", "clear-family", "reset-role", "switch-role"],
)
def test_T2_02_scope_changed_inside_is_rolled_back(change):
    """A statement that rebinds the family or the role makes the whole
    transaction roll back, including writes made before the change."""
    a, b = two_families()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            change(tx, b)
        assert caught.value.reason == "scope_changed"
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            assert tx.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


def test_T2_02_typed_surface_has_no_savepoint_or_connection_escape():
    """The transaction handle offers statements only: no savepoints (PR B's
    xmin checks), no commit or rollback, no access to the raw connection."""
    a, _ = two_families()
    with connect() as db, family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
        for name in ("transaction", "commit", "rollback", "connection", "cursor", "autocommit"):
            assert not hasattr(tx, name), name
        assert tx.scope == FamilyScope(a.family) and tx.role is Role.APP


@pytest.fixture
def service_login():
    """A throwaway login role shaped like a deployed service identity: NOINHERIT
    member of the runtime roles, no privileges of its own. Dropped afterwards."""
    admin = os.environ["NON_MIGRATOR_DATABASE_URL"]
    params = conninfo_to_dict(admin)
    assert params["host"] == "127.0.0.1" and params["dbname"] == "parvarish_test"
    name = "t2_service_" + secrets.token_hex(4)
    password = secrets.token_urlsafe(24)
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute(
            sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(password)
            )
        )
        db.execute(sql.SQL("GRANT app_runtime, worker_runtime TO {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(admin, user=name, password=password)
    finally:
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))


def test_T2_02_service_login_works_only_through_the_boundary(service_login):
    a, b = two_families()
    with psycopg.connect(service_login) as db:
        # Without the boundary the login holds no privilege of its own.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT family_id FROM family.family")
        db.rollback()
        for s in (a, b):
            with family_transaction(db, Role.APP, FamilyScope(s.family), EXPIRY) as tx:
                assert family(tx) == [s.family]
            assert outside(db) == CLEAN
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT family_id FROM family.family")
        db.rollback()
