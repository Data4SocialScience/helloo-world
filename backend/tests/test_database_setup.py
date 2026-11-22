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
    result = _migrate(BACKEND / "migrations")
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
