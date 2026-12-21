# Migrations

T1's runner applies numbered plain SQL files in lexical order as `migrator`, one transaction per file with its version in `app.schema_migrations`. No executable migration ships in the [T2 contract](schema.md).

After schema approval, the proposed first file is `0001_foundation.sql`. Bootstrap roles and empty namespaces separately before migration. Keep all S0 tables, constraints, grants and forced policies in the same initial transaction. Never rewrite applied versions. Each subsequent change needs its own approved contract, forward migration and test. Stop on drift or partial prerequisites. Recover a failed transaction by fixing the unapplied proposal and retesting from a clean database. Never reset a live volume.

See the [T2 brief](../../docs/briefs/T2.md) for acceptance and sequencing.
