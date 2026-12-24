# Supabase operator checklist

Hosted verification is outstanding. Use only a separately authorized synthetic project.
Do not run the disposable init directory there.

1. Disable the Data API. Exclude family, content, ops and app from exposed schemas.
   Verify that browser identities cannot reach any table or routine. Sign-in goes
   through the service boundary. Keep service-role and migration credentials with
   the operator. No runtime uses administrative credentials.
2. Provision migrator, app_runtime, worker_runtime and staff_runtime as separate
   restricted database identities without membership, admin options, ownership
   outside their remit, superuser, BYPASSRLS, replication, CREATEDB or CREATEROLE.
   Only migrator owns the empty private app, family, content and ops schemas.
   Use the project's approved credential process. Leave managed roles unchanged.
3. Enable vector in extensions. Verify schema and type usage for migrator, staff
   and app. Check SR-09 advisory lock privileges and preserve the separate T6
   session lock. Remove direct CREATE and TEMP grants to runtimes only. Preserve
   PUBLIC TEMP and provider defaults. Report any inherited capability, including
   effective TEMP, before asserting isolation. Effective TEMP must be gone before
   hosted sign-off: with it, a runtime could create a temporary trigger whose
   statements run at trigger depth one or more and so meet the checks that rely
   on pg_trigger_depth (registry writes, cleanup deletes, invalidation), within
   its own family. Prefer revoking TEMP from PUBLIC on the database once the
   provider's own roles are confirmed not to need it.
4. Before the runner creates its ledger, remove PUBLIC execution on future
   migrator functions and PUBLIC usage on future migrator types globally for that
   owner, as in the last two statements of the local bootstrap. Check that no
   default grants expose tables, sequences, types or functions, including grants
   specific to any of the four namespaces. Run migrations as migrator only.
5. Inventory actual ownership, ACLs, role flags and all inherited and switchable
   memberships, including pg_read_all_data, service_role, postgres, supabase_admin,
   supabase_read_only_user, authenticator (which can switch to anon, authenticated
   and service_role), supabase_auth_admin, supabase_storage_admin, dashboard_user
   and pgbouncer. Check each path separately for RLS bypass.
   Check PUBLIC and direct grants with has_database_privilege, has_schema_privilege,
   has_any_column_privilege and has_function_privilege. Verify FORCE and policies,
   test the contract's two-family matrix and rerun migrations unchanged. Record
   roles and capabilities only. Stop on extra access or inconclusive checks.
   Services must log in as their own identity and SET LOCAL ROLE to app_runtime
   or worker_runtime: the integrity checks refuse any other identity, including
   one that inherits a runtime role.
6. The D-A retention period and the D-B draft switch are database settings,
   changed only by appending a recorded row as staff_runtime (who, why; the
   database stamps when). Confirm the retention period with legal and clinical
   review before launch (90 days is the founder's placeholder). Before any family
   use, confirm the latest draft_citation row is off, or that none exists, and
   review open preview exceptions.
7. Follow the [D32 restore boundary](../migrations/schema.md) before any cutover.
   Keep traffic closed without independent evidence of a complete current ledger.
   No retention period or restore rehearsal is established by this checklist.
