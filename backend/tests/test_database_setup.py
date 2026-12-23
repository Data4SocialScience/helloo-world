"""`make migrate` and the local test database (proposal P6, approved 2026-11-22).

Needs `make db-up`. MIGRATOR_DATABASE_URL comes from tests/config/database.env.
A missing database is a failure, never a skip.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support import BACKEND

pytestmark = pytest.mark.database


def _url() -> str:
    url = os.environ.get("MIGRATOR_DATABASE_URL")
    assert url, "MIGRATOR_DATABASE_URL is not set; run through `make test`"
    return url


def _migrate(migrations: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/migrate.py", "--migrations", str(migrations)],
        cwd=BACKEND,
        env={**os.environ, "MIGRATOR_DATABASE_URL": _url()},
        capture_output=True,
        text=True,
        check=False,
    )


def test_migrate_runs_as_migrator_and_applies_nothing_in_T1(tmp_path: Path) -> None:
    result = _migrate(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "no migrations" in result.stdout


def test_migrate_refuses_a_role_other_than_migrator(tmp_path: Path) -> None:
    from scripts.migrate import check_role

    assert check_role("migrator") is None
    assert check_role("postgres") is not None


def test_pgvector_is_available_in_the_test_database() -> None:
    import psycopg

    with psycopg.connect(_url()) as conn:
        row = conn.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone()
    assert row is not None


def test_postgres_major_version_matches_the_host_choice() -> None:
    import psycopg

    with psycopg.connect(_url()) as conn:
        version = conn.info.server_version
    assert version // 10000 == 17


# --- Independent T1 review, F9: the runner's apply path, and the role check ---


def _non_migrator_url() -> str:
    url = os.environ.get("NON_MIGRATOR_DATABASE_URL")
    assert url, "NON_MIGRATOR_DATABASE_URL is not set; run through `make test`"
    return url


def _probe_migration(directory: Path) -> tuple[str, str]:
    """A temporary migration creating a uniquely named table. Returns the
    file name (the version recorded) and the table name."""
    import uuid

    table = f"t1_probe_{uuid.uuid4().hex[:12]}"
    name = f"9001_{table}.sql"
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(
        f"CREATE TABLE app.{table} (id integer PRIMARY KEY);\n", encoding="utf-8"
    )
    return name, table


def _state(version: str, table: str) -> tuple[bool, bool, str | None]:
    """(bookkeeping table exists, version recorded, owner of the probe table)."""
    import psycopg

    with psycopg.connect(_url(), autocommit=True) as conn:
        row = conn.execute("SELECT to_regclass('app.schema_migrations')").fetchone()
        bookkeeping = row is not None and row[0] is not None
        recorded = False
        if bookkeeping:
            recorded = (
                conn.execute(
                    "SELECT 1 FROM app.schema_migrations WHERE version = %s", (version,)
                ).fetchone()
                is not None
            )
        owner = conn.execute(
            "SELECT tableowner FROM pg_tables WHERE schemaname = 'app' AND tablename = %s",
            (table,),
        ).fetchone()
    return bookkeeping, recorded, (str(owner[0]) if owner else None)


def _clean_up(version: str, table: str, bookkeeping_before: bool) -> None:
    import psycopg
    from psycopg import sql

    with psycopg.connect(_url(), autocommit=True) as conn:
        conn.execute(sql.SQL("DROP TABLE IF EXISTS app.{}").format(sql.Identifier(table)))
        if conn.execute("SELECT to_regclass('app.schema_migrations')").fetchone() != (None,):
            if bookkeeping_before:
                conn.execute("DELETE FROM app.schema_migrations WHERE version = %s", (version,))
            else:
                conn.execute("DROP TABLE app.schema_migrations")


def test_P6_migrate_applies_a_temporary_migration_as_migrator(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    version, table = _probe_migration(migrations)
    bookkeeping_before, _, _ = _state(version, table)
    try:
        first = _migrate(migrations)
        assert first.returncode == 0, first.stderr
        assert f"applied {version}" in first.stdout
        bookkeeping, recorded, owner = _state(version, table)
        assert bookkeeping and recorded
        assert owner == "migrator", "the migration ran as the migrator role"

        again = _migrate(migrations)
        assert again.returncode == 0, again.stderr
        assert "applied" not in again.stdout, "an applied migration is not applied twice"
    finally:
        _clean_up(version, table, bookkeeping_before)


def test_P6_migrate_refuses_a_connection_not_made_as_migrator(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    version, table = _probe_migration(migrations)
    bookkeeping_before, _, _ = _state(version, table)
    try:
        result = subprocess.run(
            [sys.executable, "scripts/migrate.py", "--migrations", str(migrations)],
            cwd=BACKEND,
            env={**os.environ, "MIGRATOR_DATABASE_URL": _non_migrator_url()},
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 1, result.stdout
        assert "migrations run only as 'migrator'" in result.stderr
        assert "applied" not in result.stdout
        assert _state(version, table) == (bookkeeping_before, False, None), "nothing applied"
    finally:
        _clean_up(version, table, bookkeeping_before)


def test_T2_01_real_migrations_installed_exactly_once() -> None:
    import psycopg

    folder = BACKEND / "migrations"
    expected = sorted(p.name for p in folder.glob("*.sql"))
    assert expected and expected[0].startswith("0001_")
    with psycopg.connect(_url(), autocommit=True) as conn:
        query = "SELECT version, applied_at FROM app.schema_migrations ORDER BY version"
        before = conn.execute(query).fetchall()
        assert [row[0] for row in before] == expected
        result = _migrate(folder)
        assert result.returncode == 0 and "applied" not in result.stdout
        assert conn.execute(query).fetchall() == before


def test_T2_01_failed_version_rolls_back_objects_and_bookkeeping(tmp_path: Path) -> None:
    version, table = _probe_migration(tmp_path)
    before = _state(version, table)
    assert before == (True, False, None)
    with (tmp_path / version).open("a", encoding="utf-8") as script:
        script.write("SELECT 1 / 0;\n")
    try:
        result = _migrate(tmp_path)
        assert result.returncode != 0 and "DivisionByZero" in result.stderr
        assert _state(version, table) == before
    finally:
        _clean_up(version, table, before[0])
