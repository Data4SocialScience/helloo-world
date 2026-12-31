-- Disposable PG17 container only. Runs after 04-content.sql as postgres.
-- T7: what the administrator bootstrap provides before migration 0006.
CREATE ROLE job_reader NOLOGIN NOINHERIT;
-- Migrator sets the reading function's owner: SET only, no inherit, no admin.
GRANT job_reader TO migrator WITH INHERIT FALSE, ADMIN FALSE;
