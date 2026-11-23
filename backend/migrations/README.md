# Migrations

Numbered plain SQL files (`0001_<name>.sql`, …), applied in order by `make migrate` as the `migrator` role (`backend/scripts/migrate.py`). Each runs in its own transaction.

T1 ships none. Schemas, roles and row-level security are T2, and each needs an approved contract pull request first (`AGENTS.md` §5).
