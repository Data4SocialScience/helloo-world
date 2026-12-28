-- Disposable PG17 container only. Runs after 02-foundation.sql as postgres.
-- T3: what the administrator bootstrap provides before migration 0002.
CREATE ROLE sign_in_lookup NOLOGIN NOINHERIT;
-- Migrator sets the lookup function's owner: SET only, no inherit, no admin.
GRANT sign_in_lookup TO migrator WITH INHERIT FALSE, ADMIN FALSE;
CREATE SCHEMA signup AUTHORIZATION migrator;
-- Stand-in for Supabase's auth service role, so CI exercises the hook grants.
CREATE ROLE supabase_auth_admin NOLOGIN;
