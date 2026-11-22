"""Apply migrations as the `migrator` role (AGENTS.md section 4.3; proposal P6).

Migrations are numbered plain SQL files in backend/migrations/, applied in
order, each in its own transaction. T1 ships none: schemas are T2. When the
first migration exists, this runner creates its bookkeeping table; until then
it only checks the connection and the role, and changes nothing.

Run: `make migrate` (reads MIGRATOR_DATABASE_URL; no default).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg

BACKEND = Path(__file__).resolve().parents[1]
ROLE = "migrator"


def check_role(current_user: str) -> str | None:
    if current_user != ROLE:
        return f"connected as {current_user!r}; migrations run only as {ROLE!r}"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--migrations", type=Path, default=BACKEND / "migrations")
    args = parser.parse_args(argv)

    url = os.environ.get("MIGRATOR_DATABASE_URL")
    if not url:
        print("migrate: MIGRATOR_DATABASE_URL is required", file=sys.stderr)
        return 78
    files = sorted(args.migrations.glob("*.sql"))

    with psycopg.connect(url, autocommit=True) as conn:
        row = conn.execute("SELECT current_user").fetchone()
        problem = check_role(str(row[0]) if row else "")
        if problem:
            print(f"migrate: {problem}", file=sys.stderr)
            return 1
        if not files:
            print("migrate: no migrations to apply")
            return 0
        conn.execute(
            "CREATE TABLE IF NOT EXISTS app.schema_migrations"
            " (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        applied = {
            r[0] for r in conn.execute("SELECT version FROM app.schema_migrations").fetchall()
        }
        for path in files:
            if path.name in applied:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO app.schema_migrations (version) VALUES (%s)", (path.name,)
                )
            print(f"migrate: applied {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
