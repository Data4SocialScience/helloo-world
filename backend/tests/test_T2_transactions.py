"""T2 PR C: the typed family transaction boundary (T2-02, brief section 3).

Every family transaction binds the trusted family identity and the runtime role
with transaction-local settings, the scope ends at commit and rollback, missing
or invalid trusted IDs fail closed before any SQL, and a connection is safe to
reuse after commit, rollback or an error. Synthetic data only.
"""

import os
import secrets
import threading
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.records import FamilyScope, Role, ScopeError, WorkerLease, family_transaction
from tests.t2_support import APP, NOW, WORKER, Sample, connect, scoped

ADMIN = os.environ.get("NON_MIGRATOR_DATABASE_URL", "")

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
        db.autocommit = False  # any statement sent would leave a transaction open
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
        (Role.APP, datetime.now(UTC) - timedelta(seconds=1), None, "revision_expiry_invalid"),
        (Role.WORKER, None, (uuid4(), uuid4()), "lease_invalid"),
    ],
    ids=[
        "app-no-expiry",
        "naive-expiry",
        "text-expiry",
        "app-lease",
        "worker-expiry",
        "past-expiry",
        "untyped-lease",
    ],
)
def test_T2_02_invalid_bindings_fail_before_any_sql(role, expiry, lease, reason):
    a = Sample()
    with connect() as db:
        db.autocommit = False  # any statement sent would leave a transaction open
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
    """Review m2: a lease is a typed pair of non-nil UUIDs."""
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
    "scope",
    [lambda s: s.family, lambda s: str(s.family), lambda s: None],
    ids=["bare-uuid", "text", "missing"],
)
def test_T2_02_untyped_scope_argument_fails_before_any_sql(scope):
    """Review m2: the scope argument itself must be a FamilyScope."""
    a = Sample()
    with connect() as db:
        db.autocommit = False
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, scope(a), EXPIRY),
        ):
            pytest.fail("the block must not run")
        assert caught.value.reason == "family_id_invalid"
        assert idle(db) and outside(db) == CLEAN


REFUSED = [
    "COMMIT",
    "commit",
    "END",
    "ROLLBACK",
    "ABORT",
    "BEGIN",
    "START TRANSACTION",
    "SAVEPOINT s",
    "RELEASE s",
    "PREPARE TRANSACTION 'x'",
    "SET ROLE app_runtime",
    "SET LOCAL ROLE worker_runtime",
    "RESET ROLE",
    "SET app.family_id = '{family}'",
    "RESET ALL",
    "DISCARD ALL",
    "DO $$ BEGIN END $$",
    "CALL family.anything()",
    "SELECT 1; COMMIT",
    "UPDATE family.family SET time_zone='UTC'; COMMIT",
    "SELECT 1;",
    "-- a comment\n COMMIT",
    "/* nested /* comment */ SELECT */ COMMIT",
    "SELECT set_config('app.family_id', '{family}', true)",
    "SELECT set_config('app.family_id', '{family}', false)",
    "SELECT SET_CONFIG('role', 'app_runtime', false)",
    "SELECT pg_catalog.set_config('app.lease_token', '', true)",
    "WITH x AS (SELECT set_config('app.job_id', '', true)) SELECT 1",
]


@pytest.mark.parametrize("statement", REFUSED)
def test_T2_02_transaction_and_scope_control_refused_before_sending(statement):
    """Review M1. The handle sends one command per call and only plain
    reads and writes: transaction control, SET/RESET/DISCARD, procedures and
    set_config are refused before they reach the database, and the whole
    transaction rolls back, earlier writes included."""
    a, _ = two_families()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            tx.execute(statement.replace("{family}", str(a.family)))
            pytest.fail("the statement must be refused")
        assert caught.value.reason == "statement_refused"
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            assert tx.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


# The text check is for mistakes in trusted code. A quoted function name
# (U&"\0073et_config" is set_config) gets past it on purpose here, to prove the
# checks behind it.
HIDDEN = 'U&"\\0073et_config"'


@pytest.mark.parametrize(
    "role, setting, value",
    [
        (Role.APP, "app.family_id", "other"),
        (Role.APP, "app.family_id", ""),
        (Role.APP, "app.revision_expires_at", "2099-01-01T00:00:00+00:00"),
        (Role.APP, "role", "worker_runtime"),
        (Role.APP, "role", "none"),
        (Role.WORKER, "app.job_id", str(uuid4())),
        (Role.WORKER, "app.lease_token", str(uuid4())),
    ],
    ids=["rebind-family", "clear-family", "expiry", "switch-role", "reset-role", "job", "lease"],
)
def test_T2_02_scope_changed_inside_is_rolled_back(role, setting, value):
    """A change to the role or any binding that gets past the text check is
    caught before commit, and the whole transaction rolls back, including writes
    made before the change (review m2: expiry, job and lease too)."""
    a, b = two_families()
    lease = WorkerLease(uuid4(), uuid4()) if role is Role.WORKER else None
    expiry = EXPIRY if role is Role.APP else None
    value = str(b.family) if value == "other" else value
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, role, FamilyScope(a.family), expiry, lease=lease) as tx,
        ):
            if role is Role.APP:
                tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            tx.execute(f"SELECT {HIDDEN}(%s, %s, true)", (setting, value))
        assert caught.value.reason == "scope_changed"
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            assert tx.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


@pytest.mark.parametrize(
    "setting",
    ["role", "app.family_id", "app.revision_expires_at", "app.scope_marker"],
)
def test_T2_02_session_level_setting_never_outlives_the_scope(setting):
    """Review M1. A session-level SET of the expected value passes the final
    check, but the boundary resets the role and every app setting at session
    level before it commits, so nothing reaches the connection's next user."""
    a, _ = two_families()
    with connect() as db:
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            value = tx.execute(
                "SELECT current_setting(%s)", ("role" if setting == "role" else setting,)
            ).fetchone()[0]
            tx.execute(f"SELECT {HIDDEN}(%s, %s, false)", (setting, value))
        assert idle(db) and outside(db) == CLEAN
        assert db.execute(
            "SELECT nullif(current_setting('app.scope_marker', true), '')"
        ).fetchone() == (None,)


@pytest.mark.parametrize("autocommit", [True, False])
def test_T2_02_transaction_ended_by_caller_is_reported_and_connection_closed(autocommit):
    """Review M1. If trusted code ends the transaction behind the handle (here
    through the caller's own connection), work before that point may be
    committed. The boundary never reports that as a rollback: it raises
    transaction_ended and closes the connection, so no state outlives it."""
    a = Sample()
    with scoped(APP, a.family) as db:
        a.start(db)
    with connect() as db:
        db.autocommit = autocommit
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            db.execute("COMMIT")
            if not autocommit:
                db.execute("SELECT 1")  # opens a new implicit transaction
        assert caught.value.reason == "transaction_ended"
        assert db.closed
    # Honest: the update before the COMMIT was committed.
    with scoped(APP, a.family) as db:
        assert db.execute("SELECT time_zone FROM family.family").fetchone() == ("Asia/Karachi",)


@pytest.mark.parametrize("autocommit", [True, False])
def test_T2_02_N1_ended_transaction_then_failed_statement_is_transaction_ended(autocommit):
    """T2 re-check N1. The caller's own connection commits the scope's work and
    a later statement on it fails (autocommit off, or the caller begins a new
    transaction). The work before the COMMIT is committed, so this is never
    reported as an ordinary rollback: transaction_ended, connection closed,
    and nothing it set at session level reaches another user."""
    a = Sample()
    with scoped(APP, a.family) as db:
        a.start(db)
    with connect() as db:
        db.autocommit = autocommit
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            db.execute("COMMIT")
            if autocommit:
                db.execute("BEGIN")
            db.execute("SELECT 1/0")
        assert caught.value.reason == "transaction_ended"
        assert db.closed
    # Honest: the update before the COMMIT was committed.
    with scoped(APP, a.family) as db:
        assert db.execute("SELECT time_zone FROM family.family").fetchone() == ("Asia/Karachi",)


def test_T2_02_N2_swallowed_database_error_is_transaction_failed_and_connection_kept():
    """T2 re-check N2. The block catches a database error from the handle and
    ends normally. Nothing was committed, so the boundary rolls back and
    reports transaction_failed, not transaction_ended, and keeps the
    connection clean and usable."""
    a, b = two_families()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            try:
                tx.execute("SELECT 1/0")
            except psycopg.errors.DivisionByZero:
                pass  # the caller's mistake under test
        assert caught.value.reason == "transaction_failed"
        assert not db.closed
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY) as tx:
            assert family(tx) == [b.family]
    with scoped(APP, a.family) as db:
        assert db.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


def test_T2_02_N2_swallowed_unique_violation_is_transaction_failed():
    """The re-check's own case: a caught UniqueViolation (here a second
    account row for the same subject) is a failed transaction, not an ended one."""
    a, b = two_families()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            try:
                tx.execute(
                    "INSERT INTO family.account (family_id, id, subject, created_at)"
                    " VALUES (%s, %s, %s, %s)",
                    (a.family, uuid4(), b.subject, NOW),
                )
            except psycopg.errors.UniqueViolation:
                pass
        assert caught.value.reason == "transaction_failed"
        assert not db.closed
        assert idle(db) and outside(db) == CLEAN


def test_T2_02_N1_failed_statement_without_caller_commit_is_still_a_rollback():
    """The positive control for N1: an error in the scope's own transaction
    rolls back and is re-raised as itself, with the connection kept."""
    a, _ = two_families()
    with connect() as db:
        with (
            pytest.raises(psycopg.errors.DivisionByZero),
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute("UPDATE family.family SET time_zone='Asia/Karachi'")
            tx.execute("SELECT 1/0")
        assert not db.closed
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
            assert tx.execute("SELECT time_zone FROM family.family").fetchone() == ("UTC",)


def test_T2_02_handle_refuses_statements_after_transaction_ended():
    a, _ = two_families()
    with connect() as db:
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            db.execute("COMMIT")
            tx.execute("SELECT family_id FROM family.family")
            pytest.fail("the statement must not run outside the scope")
        assert caught.value.reason == "transaction_ended"
        assert db.closed


@pytest.mark.parametrize("autocommit", [True, False])
def test_T2_02_handle_is_closed_after_its_scope(autocommit):
    """Review M2. A kept handle cannot run statements after its scope ends:
    not outside any scope, and not inside another family's scope."""
    a, b = two_families()
    with connect() as db:
        db.autocommit = autocommit
        with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as kept:
            assert family(kept) == [a.family]
        with pytest.raises(ScopeError) as caught:
            kept.execute("SELECT family_id FROM family.family")
        assert caught.value.reason == "scope_closed"
        assert idle(db)
        with family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY) as tx:
            with pytest.raises(ScopeError) as caught:
                kept.execute("SELECT family_id FROM family.family")
            assert caught.value.reason == "scope_closed"
            assert family(tx) == [b.family]
        with (
            pytest.raises(LookupError),
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as failed,
        ):
            raise LookupError("synthetic failure")
        with pytest.raises(ScopeError) as caught:
            failed.execute("SELECT 1")
        assert caught.value.reason == "scope_closed"


def test_T2_02_results_carry_no_connection():
    """Review m1. A statement returns rows and a row count, not a cursor that
    leads back to the connection (and its savepoints or commit)."""
    a, _ = two_families()
    with connect() as db, family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx:
        for name in ("transaction", "commit", "rollback", "connection", "cursor", "autocommit"):
            assert not hasattr(tx, name), name
        result = tx.execute("SELECT family_id FROM family.family")
        for name in ("connection", "execute", "scroll", "close", "_cursor", "_conn"):
            assert not hasattr(result, name), name
        assert result.rowcount == 1 and result.fetchall() == [(a.family,)]
        assert tx.scope == FamilyScope(a.family) and tx.role is Role.APP


def test_T2_02_failure_at_commit_leaves_connection_reusable():
    """Review m2. A deferred check that fails at the end of the block (here a
    caregiver with no account) rolls back and leaves the connection clean."""
    a, b = two_families()
    with connect() as db:
        with (
            pytest.raises(psycopg.errors.ForeignKeyViolation),
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            tx.execute(
                "INSERT INTO family.caregiver (family_id, id, account, joined_at)"
                " VALUES (%s, %s, %s, %s)",
                (a.family, uuid4(), uuid4(), NOW),
            )
        assert idle(db) and outside(db) == CLEAN
        with family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY) as tx:
            assert family(tx) == [b.family]


def test_T2_02_broken_connection_fails_closed():
    """Review m2. A connection lost inside the scope raises, and the boundary
    then refuses it rather than reporting a scope on a dead connection."""
    a, _ = two_families()
    with connect() as db:
        with (
            pytest.raises(psycopg.OperationalError),
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY) as tx,
        ):
            pid = db.info.backend_pid
            with psycopg.connect(ADMIN, autocommit=True) as admin:
                admin.execute("SELECT pg_terminate_backend(%s)", (pid,))
            tx.execute("SELECT family_id FROM family.family")
        assert db.closed
        with (
            pytest.raises(ScopeError) as caught,
            family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY),
        ):
            pytest.fail("the block must not run")
        assert caught.value.reason == "connection_closed"


def test_T2_02_one_scope_per_connection_across_threads():
    """Review m5. While one thread holds a scope on a connection, another
    thread cannot open a second scope on it."""
    a, b = two_families()
    opened, release = threading.Event(), threading.Event()
    with connect() as db:

        def hold():
            with family_transaction(db, Role.APP, FamilyScope(a.family), EXPIRY):
                opened.set()
                release.wait(10)

        worker = threading.Thread(target=hold)
        worker.start()
        try:
            assert opened.wait(10)
            with (
                pytest.raises(ScopeError) as caught,
                family_transaction(db, Role.APP, FamilyScope(b.family), EXPIRY),
            ):
                pytest.fail("a second scope must not open")
            assert caught.value.reason == "nested_scope"
        finally:
            release.set()
            worker.join(10)
        assert idle(db) and outside(db) == CLEAN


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
