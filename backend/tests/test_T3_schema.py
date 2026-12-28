"""T3 additions to the schema (migration 0002), proved as the runtime roles.

Specification: backend/migrations/schema.md, "T3 additions · migration 0002",
founder-approved. Each test names the contract point it proves. Written before
the migration (T3 PR 2, phase 1), so every test fails until 0002 exists.
Synthetic data only.
"""

from uuid import uuid4

import pytest
from psycopg import sql

from tests.support import BACKEND
from tests.t2_support import APP, NOW, STAFF, WORKER, connect, heir, rejected, scoped, transaction
from tests.t3_schema_support import (
    AUTH_ADMIN,
    CHECK,
    DENIED,
    FIXED_PATH,
    HOOK_FUNCTION,
    HOOK_SCHEMA,
    INVALID,
    ITEM_KEYS,
    LATER,
    LOOKUP,
    LOOKUP_FUNCTION,
    NAMED_SCHEMA,
    NOT_NULL,
    PROMPT_END,
    PROMPT_START,
    REJECTION,
    STORAGE_WORDING,
    SUPABASE_ROLES,
    T3_TABLES,
    UNIQUE,
    Household,
    call_hook,
    column_privileges,
    function_acl,
    lookup,
    migrate,
    overlap,
    present,
    refused,
    schema_acl,
    signup_event,
    t3_surface,
    table_privileges,
    version_of,
)

pytestmark = pytest.mark.database

TIMESTAMP = "timestamp with time zone"
COLUMNS = {
    "consent_item": {
        ("family_id", "uuid", True),
        ("id", "uuid", True),
        ("item_key", "text", True),
        ("text_version", "bytea", True),
        ("accepted_at", TIMESTAMP, True),
    },
    "settings": {
        ("family_id", "uuid", True),
        ("country", "text", False),
        ("checkins_on", "boolean", True),
        ("prompt_start", "time without time zone", True),
        ("prompt_end", "time without time zone", True),
        ("version", "bigint", True),
        ("updated_at", TIMESTAMP, True),
    },
    "onboarding_step": {
        ("family_id", "uuid", True),
        ("step", "text", True),
        ("outcome", "text", True),
        ("at", TIMESTAMP, True),
    },
}
PRIMARY = {
    "consent_item": ["family_id", "id"],
    "settings": ["family_id"],
    "onboarding_step": ["family_id", "step"],
}
UNIQUE_KEYS = {
    "consent_item": [["family_id", "item_key", "text_version"]],
    "settings": [],
    "onboarding_step": [],
}
# Access for T3: app_runtime's update columns. Insert and read are whole rows.
APP_UPDATES = {
    "consent_item": set(),
    "settings": {"country", "checkins_on", "prompt_start", "prompt_end", "version", "updated_at"},
    "onboarding_step": {"outcome", "at"},
}


def columns(db, relation):
    return {
        (name, kind, notnull, has_default)
        for name, kind, notnull, has_default in db.execute(
            """SELECT a.attname::text, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                      a.atthasdef FROM pg_attribute a
               WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped""",
            (relation,),
        )
    }


def indexes(db, relation):
    """(primary, unique, partial, key columns or expressions) per index."""
    return [
        (primary, unique, partial, list(keys))
        for primary, unique, partial, keys in db.execute(
            """SELECT i.indisprimary, i.indisunique, i.indpred IS NOT NULL,
                      array(SELECT pg_get_indexdef(i.indexrelid, k, true)
                            FROM generate_series(1, i.indnkeyatts) k)
               FROM pg_index i WHERE i.indrelid = %s::regclass""",
            (relation,),
        )
    ]


def policies(db, table):
    return [
        (name, permissive, cmd, sorted(roles), qual, check)
        for name, permissive, cmd, roles, qual, check in db.execute(
            """SELECT policyname::text, permissive, cmd, roles::text[], qual, with_check
               FROM pg_policies WHERE schemaname = 'family' AND tablename = %s
               ORDER BY policyname""",
            (table,),
        )
    ]


def triggers(db, relation):
    return db.execute(
        """SELECT t.tgname::text, p.oid::regprocedure::text, p.prosecdef, p.proconfig
           FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid
           WHERE t.tgrelid = %s::regclass AND NOT t.tgisinternal""",
        (relation,),
    ).fetchall()


def registry_size(db):
    return db.execute("SELECT count(*) FROM family.record").fetchone()[0]


# --- Tables: columns, keys, constraints, forced RLS, policy, guards ----------


def test_T3_tables_have_exactly_the_contract_columns_keys_and_scope():
    """Tables: each new table has the contract's columns and keys, no defaults,
    a cascading root reference, forced RLS with T2's transaction_scope policy,
    the T2 scope guard, and invoker trigger functions with a fixed path."""
    with connect() as db:
        (child_policy,) = [p for p in policies(db, "child") if p[0] == "transaction_scope"]
        for table in T3_TABLES:
            relation = f"family.{table}"
            found = columns(db, relation)
            assert {c[:3] for c in found} == COLUMNS[table], table
            assert not [c for c in found if c[3]], f"{table}: no defaults for policy values"
            keys = indexes(db, relation)
            assert [k[3] for k in keys if k[0]] == [PRIMARY[table]], table
            assert sorted(k[3] for k in keys if k[1] and not k[0]) == UNIQUE_KEYS[table], table
            assert all(k[3][0] == "family_id" for k in keys if k[1]), table
            assert not [k for k in keys if k[1] and k[2]], f"{table}: no partial unique keys"
            assert db.execute(
                """SELECT array(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY
                                k(n, o) JOIN pg_attribute a
                                ON a.attrelid = c.conrelid AND a.attnum = k.n ORDER BY k.o),
                          c.confrelid::regclass::text, c.confdeltype::text
                   FROM pg_constraint c WHERE c.conrelid = %s::regclass AND c.contype = 'f'""",
                (relation,),
            ).fetchall() == [(["family_id"], "family.family", "c")], table
            assert db.execute(
                """SELECT pg_get_userbyid(relowner)::text, relrowsecurity, relforcerowsecurity
                   FROM pg_class WHERE oid = %s::regclass""",
                (relation,),
            ).fetchone() == ("migrator", True, True), table
            assert policies(db, table) == [child_policy], table
            found_triggers = triggers(db, relation)
            assert ("a_scope", "family.check_scope()") in {t[:2] for t in found_triggers}, table
            for name, function, definer, config in found_triggers:
                assert not definer and config == FIXED_PATH, (table, name, function)
        # The changes to T2 objects: the wording version on consent, the
        # nickname rule on child. Nothing else on child changes.
        assert ("wording_version", "bytea", True, False) in columns(db, "family.consent")
        assert ("alias", "text", True, False) in columns(db, "family.child")
        assert db.execute(
            """SELECT indisunique, indpred IS NULL, indrelid::regclass::text,
                      array(SELECT pg_get_indexdef(indexrelid, k, true)
                            FROM generate_series(1, indnkeyatts) k)
               FROM pg_index WHERE indexrelid = 'family.alias_taken'::regclass"""
        ).fetchone() == (True, True, "family.child", ["family_id", "lower(alias)"])
        for name, function, definer, config in triggers(db, "family.child"):
            assert not definer and config == FIXED_PATH, (name, function)


def test_T3_grants_follow_the_access_matrix():
    """Access for T3: app_runtime reads and inserts whole rows and updates only
    the listed columns; consent_item is never updated or deleted; worker,
    staff, sign_in_lookup, the purge fixture and the Supabase roles get
    nothing; no grant to PUBLIC. T2 grants on consent and child are unchanged
    apart from the new wording column."""
    with connect() as db:
        outsiders = [WORKER, STAFF, LOOKUP, "t2_purge"]
        outsiders += sorted(present(db, *SUPABASE_ROLES, AUTH_ADMIN))
        for table in T3_TABLES:
            relation = f"family.{table}"
            every = {c[0] for c in COLUMNS[table]}
            assert table_privileges(db, APP, relation) == {"SELECT", "INSERT"}, table
            assert column_privileges(db, APP, relation, "SELECT") == every, table
            assert column_privileges(db, APP, relation, "INSERT") == every, table
            assert column_privileges(db, APP, relation, "UPDATE") == APP_UPDATES[table], table
            assert not column_privileges(db, APP, relation, "REFERENCES"), table
            for role in outsiders:
                assert not table_privileges(db, role, relation), (table, role)
                for privilege in ("SELECT", "INSERT", "UPDATE", "REFERENCES"):
                    assert not column_privileges(db, role, relation, privilege), (table, role)
            assert not db.execute(
                """SELECT FROM pg_class c, aclexplode(c.relacl) x
                   WHERE c.oid = %s::regclass AND x.grantee = 0
                   UNION ALL SELECT FROM pg_attribute a, aclexplode(a.attacl) x
                   WHERE a.attrelid = %s::regclass AND x.grantee = 0""",
                (relation, relation),
            ).fetchall(), table
        assert "wording_version" in column_privileges(db, APP, "family.consent", "INSERT")
        assert "wording_version" in column_privileges(db, APP, "family.consent", "SELECT")
        assert column_privileges(db, APP, "family.consent", "UPDATE") == {"superseded_at"}
        assert column_privileges(db, WORKER, "family.consent", "SELECT") == {
            "family_id",
            "id",
            "storage_on",
            "superseded_at",
        }
        assert column_privileges(db, APP, "family.child", "UPDATE") == {
            "alias",
            "birth_year",
            "birth_month",
            "reporter",
            "version",
        }


# --- Two families, both directions, as the actual app and worker roles -------


def snapshot(household):
    with scoped(APP, household.family) as db:
        return {
            table: db.execute(
                sql.SQL("SELECT to_jsonb(t)::text FROM {} t ORDER BY 1").format(
                    sql.Identifier("family", table)
                )
            ).fetchall()
            for table in (*T3_TABLES, "consent", "child", "account")
        }


@pytest.mark.parametrize("role", [APP, WORKER])
def test_T3_two_families_cannot_reach_each_other(role):
    """Falsification: two populated families in both directions; broad scans,
    direct and guessed-ID lookups, inserts, updates (including moving rows)
    and deletes reach nothing of the other family; identical keys and the
    same nickname in two families are allowed and reveal nothing; the victim
    is unchanged when read back in a separate transaction."""
    pair = Household().populate(), Household().populate()
    for actor, victim in (pair, pair[::-1]):
        before = snapshot(victim)
        assert all(before.values()), [k for k, v in before.items() if not v]
        with scoped(role, actor.family) as db:
            for table in T3_TABLES:
                relation = sql.Identifier("family", table)
                broad = sql.SQL("SELECT DISTINCT family_id FROM {}").format(relation)
                if role == APP:
                    assert db.execute(broad).fetchall() == [(actor.family,)], table
                    assert not db.execute(
                        broad + sql.SQL(" WHERE family_id = %s"), (victim.family,)
                    ).fetchall(), table
                else:
                    with rejected(db, DENIED):
                        db.execute(broad)
                with rejected(db, DENIED):
                    db.execute(
                        sql.SQL("DELETE FROM {} WHERE family_id = %s").format(relation),
                        (victim.family,),
                    )
                with rejected(db, DENIED):
                    db.execute(
                        sql.SQL("UPDATE {} SET family_id = %s").format(relation),
                        (victim.family,),
                    )
            if role == WORKER:
                with rejected(db, DENIED):
                    actor.agree(db, "not_medical", version_of("worker"))
                with rejected(db, DENIED):
                    db.execute("UPDATE family.settings SET checkins_on = false")
                with rejected(db, DENIED):
                    db.execute("UPDATE family.onboarding_step SET outcome = 'done'")
                with rejected(db, DENIED):
                    db.execute("SELECT alias FROM family.child")
                continue
            guessed = victim.items["adult_caregiver"]
            assert not db.execute(
                "SELECT 1 FROM family.consent_item WHERE id = %s", (guessed,)
            ).fetchall()
            assert (
                db.execute(
                    """UPDATE family.settings SET country = 'GB', version = version + 1
                       WHERE family_id = %s""",
                    (victim.family,),
                ).rowcount
                == 0
            )
            assert (
                db.execute(
                    """UPDATE family.onboarding_step SET outcome = 'done', at = %s
                       WHERE family_id = %s AND step = 'child'""",
                    (LATER, victim.family),
                ).rowcount
                == 0
            )
            assert (
                db.execute(
                    """UPDATE family.child SET alias = 'Guess', version = version + 1
                       WHERE id = %s""",
                    (victim.child,),
                ).rowcount
                == 0
            )
            with rejected(db, DENIED):
                victim.agree(db, "not_medical", version_of("intruder"))
            with rejected(db, DENIED):
                victim.step(db, "preferences", "done")
            with rejected(db, DENIED):
                victim.add(
                    db,
                    "settings",
                    country=None,
                    checkins_on=True,
                    prompt_start=PROMPT_START,
                    prompt_end=PROMPT_END,
                    version=1,
                    updated_at=NOW,
                )
            # A guessed ID reused in one's own family neither fails nor reveals.
            actor.agree(db, "adult_caregiver", version_of(f"reused {victim.family}"), key=guessed)
            # Both families agreed to the same wording, and both have a Sam.
            assert db.execute(
                "SELECT text_version FROM family.consent_item WHERE item_key = 'not_medical'"
            ).fetchall() == [(version_of("not_medical"),)]
            assert db.execute("SELECT alias FROM family.child").fetchall() == [("Sam",)]
        assert snapshot(victim) == before


def test_T3_staff_and_outsiders_refused_at_the_privilege_boundary():
    """Falsification: staff_runtime, sign_in_lookup and the Supabase roles
    can neither read nor write any new table, even with a family scope."""
    household = Household().populate()
    with connect() as db:
        roles = [STAFF, LOOKUP, *sorted(present(db, *SUPABASE_ROLES, AUTH_ADMIN))]
    for role in roles:
        with connect() as db, transaction(db, role, household.family):
            for table in T3_TABLES:
                relation = sql.Identifier("family", table)
                with rejected(db, DENIED):
                    db.execute(sql.SQL("SELECT * FROM {}").format(relation))
                with rejected(db, DENIED):
                    db.execute(sql.SQL("DELETE FROM {}").format(relation))
            with rejected(db, DENIED):
                household.agree(db, "not_medical", version_of("outsider"))


def test_T3_inheriting_identity_and_wrong_scope_are_refused():
    """T2 integrity checks apply to every new table: a role that inherits
    app_runtime without SET ROLE is refused (runtime_identity), and a row for
    another family is refused even as app_runtime."""
    a, b = Household().populate(), Household().populate()
    before = snapshot(a), snapshot(b)
    with connect() as db, heir(db, APP, a.family):
        with refused(db, DENIED, reason="runtime_identity"):
            a.agree(db, "not_medical", version_of("heir"))
        with refused(db, DENIED, reason="runtime_identity"):
            db.execute("UPDATE family.settings SET country = 'GB', version = version + 1")
        with refused(db, DENIED, reason="runtime_identity"):
            db.execute("UPDATE family.onboarding_step SET outcome = 'done', at = now()")
    with scoped(APP, a.family) as db:
        with rejected(db, DENIED):
            b.agree(db, "not_medical", version_of("other scope"))
        with rejected(db, DENIED):
            b.step(db, "child", "done")
    assert (snapshot(a), snapshot(b)) == before


# --- consent_item ------------------------------------------------------------


def test_T3_consent_item_is_append_only_and_versioned():
    """consent_item: only the three item keys; text_version is 32 bytes;
    U(item_key, text_version), so agreeing to the same version again changes
    nothing; a new wording adds a row and keeps the earlier one with its date;
    app_runtime can never update or delete; no registry row."""
    household = Household().started()
    with scoped(APP, household.family) as db:
        assert registry_size(db) == 0
        for item_key in ITEM_KEYS:
            household.agree(db, item_key, version_of(item_key))
        for item_key in ("storage_explanation", "marketing", "ADULT_CAREGIVER", ""):
            with refused(db, CHECK):
                household.agree(db, item_key, version_of(item_key))
        for size in (0, 1, 31, 33, 64):
            with refused(db, CHECK):
                household.agree(db, "not_medical", b"\x01" * size)
        with rejected(db, NOT_NULL, column="text_version"):
            household.agree(db, "not_medical", None)
        with refused(db, UNIQUE):
            household.agree(db, "adult_caregiver", version_of("adult_caregiver"))
        assert (
            db.execute(
                """INSERT INTO family.consent_item
                       (family_id, id, item_key, text_version, accepted_at)
                   VALUES (%s, %s, 'adult_caregiver', %s, %s)
                   ON CONFLICT (family_id, item_key, text_version) DO NOTHING""",
                (household.family, uuid4(), version_of("adult_caregiver"), LATER),
            ).rowcount
            == 0
        )
        household.agree(db, "adult_caregiver", version_of("adult_caregiver v2"), accepted_at=LATER)
        for statement in (
            "UPDATE family.consent_item SET accepted_at = now()",
            "UPDATE family.consent_item SET item_key = item_key",
            "DELETE FROM family.consent_item",
        ):
            with rejected(db, DENIED):
                db.execute(statement)
        assert registry_size(db) == 0
    with scoped(APP, household.family) as db:
        assert db.execute(
            """SELECT text_version, accepted_at FROM family.consent_item
               WHERE item_key = 'adult_caregiver' ORDER BY accepted_at"""
        ).fetchall() == [
            (version_of("adult_caregiver"), NOW),
            (version_of("adult_caregiver v2"), LATER),
        ]
        assert db.execute("SELECT count(*) FROM family.consent_item").fetchone() == (4,)


def test_T3_storage_choice_carries_its_wording_version():
    """consent.wording_version: required, 32 bytes, written with the choice,
    never updated; off and on again under the same wording gives separate
    rows, each traced to the same wording; a new wording keeps the earlier
    rows; the worker cannot read it."""
    household = Household().started()
    first, second, third = (NOW + (LATER - NOW) * n for n in (1, 2, 3))
    on, off, again, reworded = uuid4(), uuid4(), uuid4(), uuid4()
    with scoped(APP, household.family) as db:
        with rejected(db, NOT_NULL, column="wording_version"):
            household.add(
                db,
                "consent",
                id=uuid4(),
                version=1,
                storage_on=True,
                retention_policy="pilot",
                chosen_at=NOW,
            )
        for size in (0, 31, 33):
            with refused(db, CHECK):
                household.choose_storage(db, uuid4(), 1, True, wording=b"\x02" * size)
        household.choose_storage(db, on, 1, True)
        db.execute("UPDATE family.consent SET superseded_at = %s WHERE id = %s", (first, on))
        household.choose_storage(db, off, 2, False, chosen_at=first)
        db.execute("UPDATE family.consent SET superseded_at = %s WHERE id = %s", (second, off))
        household.choose_storage(db, again, 3, True, chosen_at=second)
        with rejected(db, DENIED):
            db.execute(
                "UPDATE family.consent SET wording_version = %s WHERE id = %s",
                (version_of("rewritten"), again),
            )
    with scoped(APP, household.family) as db:
        db.execute("UPDATE family.consent SET superseded_at = %s WHERE id = %s", (third, again))
        household.choose_storage(
            db, reworded, 4, True, wording=version_of("storage wording 2"), chosen_at=third
        )
    with scoped(APP, household.family) as db:
        assert db.execute(
            """SELECT version, storage_on, wording_version, chosen_at
               FROM family.consent ORDER BY version"""
        ).fetchall() == [
            (1, True, STORAGE_WORDING, NOW),
            (2, False, STORAGE_WORDING, first),
            (3, True, STORAGE_WORDING, second),
            (4, True, version_of("storage wording 2"), third),
        ]
        assert db.execute(
            "SELECT count(*) FROM family.record WHERE kind = 'consent'"
        ).fetchone() == (4,)
    with scoped(WORKER, household.family) as db, rejected(db, DENIED):
        db.execute("SELECT wording_version FROM family.consent")


# --- settings ----------------------------------------------------------------


def test_T3_settings_one_row_per_family_with_valid_values():
    """settings: K() one per family; country absent or two upper-case
    letters; prompt start before end; versions start at one; not a registry
    record; app_runtime cannot delete it."""
    household = Household().started()
    good = dict(
        country=None,
        checkins_on=True,
        prompt_start=PROMPT_START,
        prompt_end=PROMPT_END,
        version=1,
        updated_at=NOW,
    )
    with scoped(APP, household.family) as db:
        assert registry_size(db) == 0
        with refused(db, UNIQUE):
            household.add(db, "settings", **good)
        version = 1
        for country in ("PK", "GB", None):
            version += 1
            db.execute("UPDATE family.settings SET country = %s, version = %s", (country, version))
        for country in ("pk", "Pk", "P", "PAK", "P1", "", " PK", "\u00c5B"):
            with refused(db, CHECK):
                db.execute(
                    "UPDATE family.settings SET country = %s, version = version + 1", (country,)
                )
        for start, end in ((PROMPT_END, PROMPT_START), (PROMPT_START, PROMPT_START)):
            with refused(db, CHECK):
                db.execute(
                    """UPDATE family.settings SET prompt_start = %s, prompt_end = %s,
                       version = version + 1""",
                    (start, end),
                )
        with rejected(db, DENIED):
            db.execute("DELETE FROM family.settings")
        assert registry_size(db) == 0
    for overrides in ({"version": 0}, {"version": 2}, {"country": "in"}):
        fresh = Household()
        with pytest.raises(INVALID) as caught, scoped(APP, fresh.family) as db:
            fresh.add(db, "family", created_at=NOW, time_zone="UTC")
            fresh.add(db, "account", id=fresh.account, subject=fresh.subject, created_at=NOW)
            fresh.add(db, "caregiver", id=fresh.caregiver, account=fresh.account, joined_at=NOW)
            fresh.add(db, "settings", **(good | overrides))
        assert caught.value.diag.constraint_name, overrides
    with scoped(APP, household.family) as db:
        assert db.execute(
            "SELECT country, checkins_on, prompt_start, prompt_end, version FROM family.settings"
        ).fetchone() == (None, True, PROMPT_START, PROMPT_END, 4)


def test_T3_settings_version_must_advance_by_exactly_one():
    """settings: a change must send the version read and advance it by exactly
    one; anything else is refused with the fixed, data-free stale_version,
    including a stale writer that omits the version check."""
    household = Household().started()
    with scoped(APP, household.family) as db:
        assert (
            db.execute(
                """UPDATE family.settings SET country = 'PK', checkins_on = false,
                   version = 2, updated_at = %s WHERE version = 1""",
                (LATER,),
            ).rowcount
            == 1
        )
        for statement in (
            "UPDATE family.settings SET version = version",
            "UPDATE family.settings SET version = version + 2",
            "UPDATE family.settings SET version = version - 1",
            "UPDATE family.settings SET country = 'GB'",
            "UPDATE family.settings SET checkins_on = true, updated_at = now()",
        ):
            with refused(db, INVALID, reason="stale_version", data=(household.family, "GB")):
                db.execute(statement)
    with scoped(APP, household.family) as db:
        # A writer that read version 1 is now stale.
        with refused(db, INVALID, reason="stale_version", data=(household.family, "GB")):
            db.execute("UPDATE family.settings SET country = 'GB', version = 2")
        assert (
            db.execute(
                "UPDATE family.settings SET country = 'GB', version = 2 WHERE version = 1"
            ).rowcount
            == 0
        )
    with scoped(APP, household.family) as db:
        assert db.execute(
            "SELECT country, checkins_on, version, updated_at FROM family.settings"
        ).fetchone() == ("PK", False, 2, LATER)


@pytest.mark.parametrize("guarded", [True, False])
def test_T3_settings_stale_writer_refused_under_contention(guarded):
    """Falsification: two writers read version 1 at once; the second waits for
    the first and then changes nothing (with the version check in its WHERE)
    or is refused stale_version (without it)."""
    household = Household().started()

    def first(db):
        db.execute("UPDATE family.settings SET country = 'PK', version = 2 WHERE version = 1")

    def second(db):
        if guarded:
            return db.execute(
                "UPDATE family.settings SET country = 'GB', version = 2 WHERE version = 1"
            ).rowcount
        return db.execute("UPDATE family.settings SET country = 'GB', version = 2").rowcount

    future = overlap(household.family, first, household.family, second)
    if guarded:
        assert future.result(timeout=10) == 0
    else:
        with pytest.raises(INVALID) as caught:
            future.result(timeout=10)
        assert caught.value.diag.constraint_name == "stale_version"
    with scoped(APP, household.family) as db:
        assert db.execute("SELECT country, version FROM family.settings").fetchone() == ("PK", 2)


# --- onboarding_step ---------------------------------------------------------


def test_T3_onboarding_steps_and_the_one_allowed_update():
    """onboarding_step: steps preferences and child, outcomes done and
    skipped, one row per step; the only update is skipped to done, once;
    the step never changes and no row is deleted; not a registry record."""
    household = Household().started()
    later = LATER
    with scoped(APP, household.family) as db:
        for step, outcome in (
            ("consent", "done"),
            ("storage", "done"),
            ("country", "done"),
            ("", "done"),
            ("preferences", "started"),
            ("child", "pending"),
            ("child", ""),
        ):
            with refused(db, CHECK):
                household.step(db, step, outcome)
        household.step(db, "preferences", "done")
        household.step(db, "child", "skipped")
        for step, outcome in (("preferences", "skipped"), ("child", "done")):
            with refused(db, UNIQUE):
                household.step(db, step, outcome)
        for statement in (
            "UPDATE family.onboarding_step SET outcome = 'skipped', at = %s"
            " WHERE step = 'preferences'",
            "UPDATE family.onboarding_step SET outcome = 'done', at = %s"
            " WHERE step = 'preferences'",
            "UPDATE family.onboarding_step SET at = %s WHERE step = 'child'",
            "UPDATE family.onboarding_step SET outcome = 'skipped', at = %s WHERE step = 'child'",
        ):
            with refused(db, INVALID, data=(household.family,)):
                db.execute(statement, (later,))
        with rejected(db, DENIED):
            db.execute("UPDATE family.onboarding_step SET step = 'preferences'")
        with rejected(db, DENIED):
            db.execute("DELETE FROM family.onboarding_step")
        assert (
            db.execute(
                """UPDATE family.onboarding_step SET outcome = 'done', at = %s
                   WHERE step = 'child' AND outcome = 'skipped'""",
                (later,),
            ).rowcount
            == 1
        )
        for statement in (
            "UPDATE family.onboarding_step SET outcome = 'skipped', at = %s WHERE step = 'child'",
            "UPDATE family.onboarding_step SET outcome = 'done', at = %s WHERE step = 'child'",
        ):
            with refused(db, INVALID, data=(household.family,)):
                db.execute(statement, (later + (LATER - NOW),))
        assert registry_size(db) == 0
    with scoped(APP, household.family) as db:
        assert db.execute(
            "SELECT step, outcome, at FROM family.onboarding_step ORDER BY step"
        ).fetchall() == [("child", "done", later), ("preferences", "done", NOW)]


# --- Nickname rule on child (F01-A07) ----------------------------------------

ACCEPTED_ALIASES = (
    "Sam",
    "Zo\u00eb",
    "Anna-Lena",
    "Mary Ann",
    "O\u2019Neil",
    "D'Arcy",
    "\u0632\u06cc\u0646\u0628",
    "Ali 2",
)
REFUSED_ALIASES = (
    " Sam",
    "Sam ",
    "Mary  Ann",
    "Mary\tAnn",
    "Mary\nAnn",
    "Sam\r",
    "\x1bSam",
    "Sam\x7f",
    "Sam\x85",
    "Zoe\u0308",
)


def test_T3_F01_A07_nickname_is_stored_normalised():
    """Nickname rule: the stored alias is NFC, trimmed, has single spaces and
    no control characters, on insert and on correction."""
    household = Household().started()
    with scoped(APP, household.family) as db:
        kept = {alias: household.add_child(db, alias) for alias in ACCEPTED_ALIASES}
        for alias in REFUSED_ALIASES:
            with refused(db, CHECK):
                household.add_child(db, alias)
            with refused(db, CHECK):
                db.execute(
                    "UPDATE family.child SET alias = %s, version = version + 1 WHERE id = %s",
                    (alias, kept["Sam"]),
                )
    with scoped(APP, household.family) as db:
        assert sorted(r[0] for r in db.execute("SELECT alias FROM family.child")) == sorted(
            ACCEPTED_ALIASES
        )


def test_T3_F01_A07_nickname_unique_per_family_ignoring_case():
    """Nickname rule: U(family_id, lower(alias)) refuses the same nickname in
    any case with alias_taken, on insert and on rename; changing only the
    case of one's own nickname is allowed; another family may use it."""
    household, other = Household().started(), Household().started()
    with scoped(APP, household.family) as db:
        household.add_child(db, "Sam")
        household.add_child(db, "\u00c9mile")
        samira = household.add_child(db, "Samira")
    with scoped(APP, household.family) as db:
        for alias in ("Sam", "SAM", "sam", "sAm", "\u00e9mile", "\u00c9MILE"):
            with refused(db, UNIQUE, reason="alias_taken", data=(household.family,)):
                household.add_child(db, alias)
        with refused(db, UNIQUE, reason="alias_taken"):
            db.execute(
                "UPDATE family.child SET alias = 'SAM', version = version + 1 WHERE id = %s",
                (samira,),
            )
        assert (
            db.execute(
                "UPDATE family.child SET alias = 'SAMIRA', version = version + 1 WHERE id = %s",
                (samira,),
            ).rowcount
            == 1
        )
    with scoped(APP, other.family) as db:
        other.add_child(db, "Sam")
        other.add_child(db, "sAMIRA")
    with scoped(APP, household.family) as db:
        assert sorted(r[0] for r in db.execute("SELECT alias FROM family.child")) == [
            "SAMIRA",
            "Sam",
            "\u00c9mile",
        ]


@pytest.mark.parametrize("first_commits", [True, False])
def test_T3_F01_A07_two_tabs_adding_the_same_nickname_leave_one_row(first_commits):
    """Falsification: two concurrent inserts of one nickname (two connections)
    leave one row. The second waits on the first; if the first commits the
    second is refused alias_taken, if it rolls back the second is kept."""
    household = Household().started()

    def first(db):
        household.add_child(db, "Zed")

    def second(db):
        household.add_child(db, "zed")

    future = overlap(household.family, first, household.family, second, commit=first_commits)
    if first_commits:
        with pytest.raises(UNIQUE) as caught:
            future.result(timeout=10)
        assert caught.value.diag.constraint_name == "alias_taken"
    else:
        future.result(timeout=10)
    with scoped(APP, household.family) as db:
        assert db.execute("SELECT alias FROM family.child").fetchall() == [
            ("Zed" if first_commits else "zed",)
        ]


# --- family.signed_in_family and the sign_in_lookup role ---------------------


def test_T3_signed_in_family_returns_only_the_family_id_for_that_subject():
    """sign_in_lookup: for a verified subject the function returns that
    family's ID, in both directions and with or without a bound scope; for
    an unknown subject, a null, a family ID or an account ID it returns
    null; it returns one value and nothing else, whatever the caller's
    search path."""
    a, b = Household().started(), Household().started()
    with scoped(APP) as db:
        for household in (a, b):
            assert lookup(db, household.subject) == household.family
        for unknown in (uuid4(), None, a.family, a.account, a.caregiver):
            assert lookup(db, unknown) is None
        cursor = db.execute("SELECT * FROM family.signed_in_family(%s)", (b.subject,))
        assert len(cursor.description) == 1 and cursor.fetchall() == [(b.family,)]
    for actor, other in ((a, b), (b, a)):
        with scoped(APP, actor.family) as db:
            assert lookup(db, other.subject) == other.family
            db.execute("SET LOCAL search_path = family, public, pg_temp")
            assert lookup(db, actor.subject) == actor.family
    with connect() as db:
        assert db.execute(
            """SELECT prosecdef, provolatile::text, proconfig, pg_get_userbyid(proowner)::text,
                      proretset, prokind::text, pg_get_function_identity_arguments(oid),
                      pg_get_function_result(oid)
               FROM pg_proc WHERE oid = %s::regprocedure""",
            (LOOKUP_FUNCTION,),
        ).fetchone() == (True, "s", FIXED_PATH, LOOKUP, False, "f", "subject uuid", "uuid")


def test_T3_only_app_runtime_may_call_signed_in_family():
    """sign_in_lookup: EXECUTE goes to app_runtime only; worker_runtime,
    staff_runtime, PUBLIC, migrator and the Supabase roles (where they exist)
    are refused, by grant and by an actual call."""
    household = Household().started()
    with connect() as db:
        supabase = sorted(present(db, *SUPABASE_ROLES, AUTH_ADMIN))
        assert function_acl(db, LOOKUP_FUNCTION) == {(LOOKUP, "EXECUTE"), (APP, "EXECUTE")}
        for role in (APP, WORKER, STAFF, "migrator", "t2_purge", *supabase):
            assert db.execute(
                "SELECT has_function_privilege(%s, %s::regprocedure, 'EXECUTE')",
                (role, LOOKUP_FUNCTION),
            ).fetchone() == (role == APP,), role
    for role in (WORKER, STAFF, *supabase):
        with connect() as db, transaction(db, role), rejected(db, DENIED):
            lookup(db, household.subject)


def test_T3_sign_in_lookup_role_reads_two_account_columns_and_nothing_else():
    """sign_in_lookup: a no-login, no-inherit role with no other membership or
    grant; it owns exactly the one function; it can read only account
    (subject, family_id), through its own SELECT policy, and nothing else in
    any schema; it writes nothing. Migrator may hold it only to set the
    function's owner (no inherit, no admin)."""
    a, b = Household().populate(), Household().populate()
    with connect() as db:
        assert (
            db.execute(
                """SELECT rolcanlogin, rolinherit, rolsuper, rolcreaterole, rolcreatedb,
                      rolreplication, rolbypassrls FROM pg_roles WHERE rolname = %s""",
                (LOOKUP,),
            ).fetchone()
            == (False,) * 7
        )
        assert not db.execute(
            "SELECT roleid FROM pg_auth_members WHERE member = %s::regrole", (LOOKUP,)
        ).fetchall()
        for member, admin, inherit in db.execute(
            """SELECT pg_get_userbyid(member)::text, admin_option, inherit_option
               FROM pg_auth_members WHERE roleid = %s::regrole""",
            (LOOKUP,),
        ):
            assert (member, admin, inherit) == ("migrator", False, False)
        assert db.execute(
            "SELECT oid::regprocedure::text FROM pg_proc WHERE proowner = %s::regrole", (LOOKUP,)
        ).fetchall() == [(LOOKUP_FUNCTION,)]
        assert not db.execute(
            """SELECT relname FROM pg_class WHERE relowner = %s::regrole
               UNION ALL SELECT nspname FROM pg_namespace WHERE nspowner = %s::regrole""",
            (LOOKUP, LOOKUP),
        ).fetchall()
        readable = db.execute(
            """SELECT c.oid::regclass::text,
                      has_table_privilege(%s, c.oid,
                          'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'),
                      has_any_column_privilege(%s, c.oid, 'SELECT,INSERT,UPDATE,REFERENCES')
               FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
                 AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                 AND n.nspname NOT LIKE 'pg\\_toast%%' AND n.nspname NOT LIKE 'pg\\_temp%%'
                 AND (has_table_privilege(%s, c.oid,
                          'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                      OR has_any_column_privilege(%s, c.oid, 'SELECT,INSERT,UPDATE,REFERENCES'))""",
            (LOOKUP,) * 4,
        ).fetchall()
        assert readable == [("family.account", False, True)]
        assert column_privileges(db, LOOKUP, "family.account", "SELECT") == {
            "subject",
            "family_id",
        }
        for privilege in ("INSERT", "UPDATE", "REFERENCES"):
            assert not column_privileges(db, LOOKUP, "family.account", privilege)
        for schema in ("family", "content", "ops", "app", "extensions", HOOK_SCHEMA):
            exists = db.execute("SELECT to_regnamespace(%s)", (schema,)).fetchone()[0]
            if exists is None:
                continue
            assert db.execute(
                "SELECT has_schema_privilege(%s, %s, 'USAGE'), "
                "has_schema_privilege(%s, %s, 'CREATE')",
                (LOOKUP, schema, LOOKUP, schema),
            ).fetchone() == (schema == "family", False), schema
        assert not db.execute(
            "SELECT has_schema_privilege(%s, 'public', 'CREATE')", (LOOKUP,)
        ).fetchone()[0]
        assert not db.execute(
            """SELECT p.oid::regprocedure::text FROM pg_proc p
               JOIN pg_namespace n ON n.oid = p.pronamespace
               WHERE n.nspname = ANY(%s) AND p.proowner <> %s::regrole
                 AND has_function_privilege(%s, p.oid, 'EXECUTE')""",
            (["family", "content", "ops", "app", HOOK_SCHEMA], LOOKUP, LOOKUP),
        ).fetchall()
        effective, public, direct = db.execute(
            """SELECT has_database_privilege(%s, d.oid, 'TEMP'),
                      EXISTS (SELECT FROM aclexplode(coalesce(d.datacl, acldefault('d', d.datdba)))
                              WHERE privilege_type = 'TEMPORARY' AND grantee = 0),
                      EXISTS (SELECT FROM aclexplode(coalesce(d.datacl, acldefault('d', d.datdba)))
                              WHERE grantee = %s::regrole)
               FROM pg_database d WHERE datname = current_database()""",
            (LOOKUP, LOOKUP),
        ).fetchone()
        assert not direct and effective == public
        assert not db.execute(
            "SELECT has_database_privilege(%s, current_database(), 'CREATE')", (LOOKUP,)
        ).fetchone()[0]
        assert [p for p in policies(db, "account") if p[0] == LOOKUP] == [
            (LOOKUP, "PERMISSIVE", "SELECT", [LOOKUP], "true", None)
        ]
        assert {p[0] for p in policies(db, "account")} == {
            "transaction_scope",
            LOOKUP,
            "provision_subject",
        }
        assert [p for p in policies(db, "account") if p[0] == "provision_subject"] == [
            ("provision_subject", "PERMISSIVE", "SELECT", ["staff_provisioner"], "true", None)
        ]
        assert db.execute(
            """SELECT attname FROM pg_attribute WHERE attrelid='family.account'::regclass
             AND attnum>0 AND has_column_privilege('staff_provisioner',attrelid,attnum,'SELECT')"""
        ).fetchall() == [("subject",)]
        others = [r for r in (APP, WORKER, STAFF, "t2_purge", *SUPABASE_ROLES) if present(db, r)]
        for role in others:
            assert not db.execute(
                "SELECT pg_has_role(%s, %s, 'MEMBER')", (role, LOOKUP)
            ).fetchone()[0], role
    with connect() as db, transaction(db, LOOKUP):
        assert sorted(
            db.execute(
                "SELECT subject, family_id FROM family.account WHERE subject = ANY(%s)",
                ([a.subject, b.subject],),
            ).fetchall()
        ) == sorted([(a.subject, a.family), (b.subject, b.family)])
        for statement in (
            "SELECT * FROM family.account",
            "SELECT id FROM family.account",
            "SELECT created_at FROM family.account",
            "SELECT * FROM family.caregiver",
            "SELECT * FROM family.child",
            "SELECT * FROM family.settings",
            "SELECT * FROM family.consent_item",
            "SELECT * FROM content.card",
            "SELECT * FROM ops.tombstone",
            "SELECT * FROM app.schema_migrations",
            "UPDATE family.account SET subject = subject",
            "DELETE FROM family.account",
            "SELECT ops.log_gap('evt_lookup', '5_8', 'help_now')",
        ):
            with rejected(db, DENIED):
                db.execute(statement)
        with rejected(db, DENIED):
            db.execute(
                """INSERT INTO family.account (family_id, id, subject, created_at)
                   VALUES (%s, %s, %s, %s)""",
                (a.family, uuid4(), uuid4(), NOW),
            )


@pytest.mark.parametrize("first_commits", [True, False])
def test_T3_two_first_requests_for_one_subject_create_one_family(first_commits):
    """Falsification: two first requests for one subject race; the second waits
    on the unique subject and fails (account_subject_key) if the first
    commits; exactly one family remains, and the lookup returns it."""
    subject = uuid4()
    a, b = Household(subject), Household(subject)
    future = overlap(a.family, a.start, b.family, b.start, commit=first_commits)
    winner, loser = (a, b) if first_commits else (b, a)
    if first_commits:
        with pytest.raises(UNIQUE) as caught:
            future.result(timeout=10)
        assert caught.value.diag.constraint_name == "account_subject_key"
    else:
        future.result(timeout=10)
    with scoped(APP) as db:
        assert lookup(db, subject) == winner.family
    with connect() as db:
        assert db.execute(
            "SELECT family_id FROM family.account WHERE subject = %s", (subject,)
        ).fetchall() == [(winner.family,)]
        assert db.execute(
            "SELECT count(*) FROM family.family WHERE family_id = %s", (loser.family,)
        ).fetchone() == (0,)


# --- The "before user created" sign-up hook (decision C) ---------------------

REFUSED_GOOGLE = (
    "test-parent-1@example.com",
    "test-parent@notgmail.com",
    "test-parent@gmail.com.example.com",
    "test-parent@gmail.com@example.com",
    "test-parent@mail.gmail.com",
    "test-parent@googlemail.co.uk",
    "gmail.com",
    "",
    None,
)
ALLOWED_GOOGLE = (
    "test.parent@gmail.com",
    "Test.Parent@GMAIL.COM",
    "test-parent@googlemail.com",
    "test-parent@GoogleMail.com",
)
ALLOWED_OTHER = (
    ("email", "test-parent-1@example.com"),
    ("email", "test-parent@gmail.com"),
    (None, "test-parent-2@example.com"),
)


@pytest.mark.parametrize("email", REFUSED_GOOGLE)
def test_T3_signup_hook_refuses_google_without_gmail(email):
    """Hook: a new Google user whose address is not Gmail gets Supabase's
    rejection shape with a fixed, data-free message."""
    with connect() as db:
        assert call_hook(db, signup_event("google", email)) == REJECTION


@pytest.mark.parametrize(
    ("provider", "email"),
    [("google", email) for email in ALLOWED_GOOGLE] + list(ALLOWED_OTHER),
)
def test_T3_signup_hook_allows_everyone_else(provider, email):
    """Hook: Gmail addresses through Google, and every other sign-up, are
    allowed with an empty object."""
    with connect() as db:
        assert call_hook(db, signup_event(provider, email)) == {}


def test_T3_signup_hook_has_no_family_access_and_one_caller():
    """Hook: a plain invoker function with a fixed search path, owned by
    migrator, that names no application table; EXECUTE and schema USAGE go
    only to supabase_auth_admin where that role exists, and to no runtime,
    lookup or Supabase client role. Where supabase_auth_admin exists it can
    call the hook and still reads no family data."""
    with connect() as db:
        definition = db.execute(
            """SELECT prosecdef, proconfig, pg_get_userbyid(proowner)::text, proretset,
                      pg_get_function_identity_arguments(oid), pg_get_function_result(oid),
                      prosrc FROM pg_proc WHERE oid = %s::regprocedure""",
            (HOOK_FUNCTION,),
        ).fetchone()
        assert definition[:6] == (False, FIXED_PATH, "migrator", False, "event jsonb", "jsonb")
        assert not NAMED_SCHEMA.search(definition[6])
        assert not db.execute(
            """SELECT FROM pg_depend WHERE classid = 'pg_proc'::regclass
               AND objid = %s::regprocedure AND refclassid = 'pg_class'::regclass""",
            (HOOK_FUNCTION,),
        ).fetchall()
        admin = bool(present(db, AUTH_ADMIN))
        caller = {(AUTH_ADMIN, "EXECUTE")} if admin else set()
        assert function_acl(db, HOOK_FUNCTION) == {("migrator", "EXECUTE")} | caller
        assert db.execute(
            "SELECT pg_get_userbyid(nspowner)::text FROM pg_namespace WHERE nspname = %s",
            (HOOK_SCHEMA,),
        ).fetchone() == ("migrator",)
        usage = {(AUTH_ADMIN, "USAGE")} if admin else set()
        assert (
            schema_acl(db, HOOK_SCHEMA) == {("migrator", "USAGE"), ("migrator", "CREATE")} | usage
        )
        refused_roles = [
            APP,
            WORKER,
            STAFF,
            LOOKUP,
            "t2_purge",
            *sorted(present(db, *SUPABASE_ROLES)),
        ]
        for role in refused_roles:
            assert db.execute(
                """SELECT has_function_privilege(%s, %s::regprocedure, 'EXECUTE'),
                          has_schema_privilege(%s, %s, 'USAGE')""",
                (role, HOOK_FUNCTION, role, HOOK_SCHEMA),
            ).fetchone() == (False, False), role
        if admin:
            for schema in ("family", "content", "ops", "app"):
                assert not db.execute(
                    "SELECT has_schema_privilege(%s, %s, 'USAGE')", (AUTH_ADMIN, schema)
                ).fetchone()[0], schema
    for role in refused_roles:
        with connect() as db, transaction(db, role), rejected(db, DENIED):
            call_hook(db, signup_event("google", "test.parent@gmail.com"))
    if admin:
        with connect() as db, transaction(db, AUTH_ADMIN):
            assert call_hook(db, signup_event("google", "test.parent@gmail.com")) == {}
            assert call_hook(db, signup_event("google", "test-parent-1@example.com")) == REJECTION
            with rejected(db, DENIED):
                db.execute("SELECT subject FROM family.account")


# --- Migration 0002 reruns unchanged -----------------------------------------


def test_T3_migration_0002_is_applied_once_and_reruns_unchanged():
    """Falsification: migration 0002 is recorded once, a rerun applies nothing,
    and the whole access surface (the pinned T2 inventory plus function
    bodies, the hook schema and the lookup role) is unchanged after it."""
    from tests.test_t2_isolation import inventory

    folder = BACKEND / "migrations"
    assert (folder / "0002_onboarding.sql").is_file()
    with connect() as db:
        assert db.execute(
            "SELECT count(*) FROM app.schema_migrations WHERE version = '0002_onboarding.sql'"
        ).fetchone() == (1,)
        before = inventory(db), t3_surface(db)
        assert before[1]["lookup_role"] is not None
    result = migrate(folder)
    assert result.returncode == 0, result.stderr
    assert "applied" not in result.stdout
    with connect() as db:
        assert (inventory(db), t3_surface(db)) == before
