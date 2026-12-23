"""Catalog and isolation proofs across every application table."""

from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from tests.t2_support import (
    APP,
    CATALOG,
    CONTENT,
    FAMILY,
    SCOPED,
    STAFF,
    WORKER,
    Sample,
    connect,
    rejected,
    scoped,
    transaction,
)

pytestmark = pytest.mark.database
DENIED = psycopg.errors.InsufficientPrivilege


def test_T2_01_catalog_matches_approved_inventory_and_family_keys():
    with connect() as db:
        rows = db.execute("""SELECT n.nspname,t.relname,pg_get_userbyid(t.relowner),
            t.relrowsecurity,t.relforcerowsecurity,
            EXISTS(SELECT FROM pg_policy p WHERE p.polrelid=t.oid),
            EXISTS(SELECT FROM pg_constraint c WHERE c.conrelid=t.oid AND c.contype='p')
            FROM pg_class t JOIN pg_namespace n ON t.relnamespace=n.oid
            WHERE n.nspname IN ('family','content','ops') AND t.relkind IN ('r','p')""")
        actual = {}
        for schema, table, owner, rls, forced, policy, key in rows:
            actual.setdefault(schema, set()).add(table)
            assert owner == "migrator" and key, table
            if (schema, table) in SCOPED or table in {"adverse_report", "severity_history"}:
                assert rls and forced and policy, table
        assert actual == {k: set(v) for k, v in CATALOG.items()}
        assert db.execute("SELECT extname FROM pg_extension WHERE extname='vector'").fetchone()
        assert not db.execute("""SELECT conrelid::regclass,conname FROM pg_constraint
            WHERE connamespace='family'::regnamespace AND
            (contype='p' OR (contype='f' AND confrelid IN
            (SELECT oid FROM pg_class WHERE relnamespace='family'::regnamespace)))
            AND (SELECT attname FROM pg_attribute
                   WHERE attrelid=conrelid AND attnum=conkey[1]) <> 'family_id'""").fetchall()
        assert not db.execute("""SELECT relname FROM pg_class c
            WHERE c.relnamespace='family'::regnamespace AND c.relkind='r'
              AND NOT EXISTS (SELECT FROM pg_attribute a WHERE a.attrelid=c.oid
              AND a.attname='family_id' AND a.attnotnull AND a.atttypid='uuid'::regtype)
            """).fetchall()


def test_T2_02_functions_and_grants():
    with connect() as db:
        functions = db.execute("""SELECT p.proname,p.prosecdef,p.proconfig FROM pg_proc p
            JOIN pg_trigger t ON t.tgfoid=p.oid WHERE NOT t.tgisinternal AND
            p.pronamespace IN ('family'::regnamespace,'ops'::regnamespace,'content'::regnamespace)
            """).fetchall()
        assert functions
        for name, definer, settings in functions:
            assert not definer and "search_path=pg_catalog, pg_temp" in settings, name
        for role in (APP, WORKER, STAFF):
            flags = db.execute(
                """SELECT rolsuper,rolcreaterole,rolcreatedb,
                       rolreplication,rolbypassrls FROM pg_roles WHERE rolname=%s""",
                (role,),
            )
            assert flags.fetchone() == (False,) * 5
            assert not db.execute(
                """SELECT rolname FROM pg_roles WHERE rolname<>%s
                AND pg_has_role(%s,oid,'MEMBER')""",
                (role, role),
            ).fetchall()
            assert not db.execute(
                """SELECT FROM pg_class WHERE relowner=%s::regrole
                 UNION ALL SELECT FROM pg_namespace WHERE nspowner=%s::regrole
                 UNION ALL SELECT FROM pg_proc WHERE proowner=%s::regrole""",
                (role,) * 3,
            ).fetchall()
            assert not db.execute(
                """SELECT FROM pg_class c WHERE relkind='r' AND
                   relnamespace IN ('family'::regnamespace,'content'::regnamespace,
                                    'ops'::regnamespace,'app'::regnamespace)
                   AND has_table_privilege(%s,oid,'TRUNCATE,TRIGGER,REFERENCES')""",
                (role,),
            ).fetchall()
            # Database-wide PUBLIC defaults are an operator check. Detect unexpected
            # direct grants separately and report inherited TEMP without broad revokes.
            effective, public, direct = db.execute(
                """SELECT
                has_database_privilege(%s,d.oid,'TEMP'),
                EXISTS (SELECT FROM aclexplode(coalesce(d.datacl,acldefault('d',d.datdba)))
                        WHERE privilege_type='TEMPORARY' AND grantee=0),
                EXISTS (SELECT FROM aclexplode(coalesce(d.datacl,acldefault('d',d.datdba)))
                        WHERE privilege_type='TEMPORARY' AND grantee=%s::regrole)
                FROM pg_database d WHERE datname=current_database()""",
                (role, role),
            ).fetchone()
            assert not direct and effective == public
            for schema in (*CATALOG, "app", "public"):
                assert not db.execute(
                    "SELECT has_schema_privilege(%s,%s,'CREATE')", (role, schema)
                ).fetchone()[0]
            with transaction(db, role):
                with rejected(db, DENIED):
                    db.execute("SELECT * FROM app.schema_migrations")
        for role in ("anon", "authenticated", "service_role"):
            with transaction(db, role):
                for schema, relations in CATALOG.items():
                    for name in relations:
                        with rejected(db, DENIED):
                            db.execute(
                                sql.SQL("SELECT * FROM {}").format(sql.Identifier(schema, name))
                            )


def test_F07_AC02_staff_denied_every_family_table():
    with scoped(STAFF, uuid4()) as db:
        for table in FAMILY:
            with rejected(db, DENIED):
                db.execute(sql.SQL("SELECT * FROM family.{}").format(sql.Identifier(table)))


@pytest.fixture(scope="module")
def pair():
    return Sample().populate(), Sample().populate()


def snapshot(family):
    with scoped(APP, family) as db:
        return {
            (schema, table): db.execute(
                sql.SQL("SELECT to_jsonb(t)::text FROM {} t ORDER BY 1").format(
                    sql.Identifier(schema, table)
                )
            ).fetchall()
            for schema, table in SCOPED
        }


@pytest.mark.parametrize("role", [APP, WORKER])
def test_T2_02_cross_family_matrix(role, pair):
    for actor, victim in (pair, pair[::-1]):
        before = snapshot(victim.family)
        assert all(before.values()), [k for k, v in before.items() if not v]
        with scoped(role, actor.family) as db:
            for (schema, name), rows in before.items():
                table = sql.Identifier(schema, name)
                rel = f"{schema}.{name}"
                can_read = db.execute(
                    "SELECT has_column_privilege(current_user,%s,'family_id','SELECT')", (rel,)
                ).fetchone()[0]
                broad = sql.SQL("SELECT DISTINCT family_id FROM {}").format(table)
                if can_read:
                    assert db.execute(broad).fetchall() == [(actor.family,)], rel
                    assert not db.execute(
                        broad + sql.SQL(" WHERE family_id=%s"), (victim.family,)
                    ).fetchall()
                else:
                    assert role == WORKER
                    with rejected(db, DENIED):
                        db.execute(broad)
                with rejected(db, DENIED):
                    db.execute(
                        sql.SQL(
                            "INSERT INTO {0} SELECT * FROM "
                            "jsonb_populate_record(NULL::{0},%s::jsonb)"
                        ).format(table),
                        (rows[0][0],),
                    )
                for verb in ("UPDATE", "DELETE"):
                    columns = db.execute(
                        """SELECT attname FROM pg_attribute
                        WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped
                        AND has_column_privilege(current_user,attrelid,attnum,'UPDATE')
                        AND has_column_privilege(current_user,attrelid,attnum,'SELECT')""",
                        (rel,),
                    ).fetchall()
                    if verb == "UPDATE":
                        col = sql.Identifier(columns[0][0] if columns else "family_id")
                        query = sql.SQL("UPDATE {0} SET {1}={1} WHERE family_id=%s").format(
                            table, col
                        )
                    else:
                        query = sql.SQL("DELETE FROM {} WHERE family_id=%s").format(table)
                    try:
                        with db.transaction():
                            assert db.execute(query, (victim.family,)).rowcount == 0, rel
                    except DENIED:
                        assert not can_read or (
                            not columns
                            if verb == "UPDATE"
                            else not db.execute(
                                "SELECT has_table_privilege(current_user,%s,'DELETE')", (rel,)
                            ).fetchone()[0]
                        )
                with rejected(db, (DENIED, psycopg.IntegrityError)):
                    db.execute(
                        sql.SQL("UPDATE {} SET family_id=%s WHERE family_id=%s").format(table),
                        (victim.family, actor.family),
                    )
        assert snapshot(victim.family) == before


@pytest.mark.parametrize("role", [APP, WORKER])
def test_T2_02_context_fails_closed_and_ends_with_transaction(pair, role):
    first, second = pair
    with connect() as db:
        for setting in (None, "", "not-a-uuid"):
            try:
                with transaction(db, role, setting):
                    assert db.execute("SELECT family_id FROM family.job").fetchall() == []
            except psycopg.errors.InvalidTextRepresentation:
                assert setting is not None
        with transaction(db, role, first.family):
            assert db.execute("SELECT family_id FROM family.job").fetchall() == [(first.family,)]
        assert db.execute("SELECT nullif(current_setting('app.family_id',true),'')").fetchone() == (
            None,
        )
        with pytest.raises(psycopg.errors.DivisionByZero), transaction(db, role, second.family):
            assert db.execute("SELECT family_id FROM family.job").fetchall() == [(second.family,)]
            db.execute("SELECT 1/0")
        assert db.execute("SELECT nullif(current_setting('app.family_id',true),'')").fetchone() == (
            None,
        )
        with transaction(db, "migrator", first.family):
            assert db.execute("SELECT family_id FROM family.job").fetchall() == []


@pytest.mark.parametrize("role", [APP, WORKER])
def test_T2_02_runtime_cannot_edit_content(role):
    with scoped(role, uuid4()) as db:
        for table in CONTENT:
            assert not db.execute(
                """SELECT has_any_column_privilege(current_user,c.oid,
                'INSERT,UPDATE') OR has_table_privilege(current_user,c.oid,'DELETE') FROM pg_class c
                JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='content' AND c.relname=%s""",
                (table,),
            ).fetchone()[0]
