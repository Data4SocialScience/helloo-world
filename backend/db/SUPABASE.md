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
   Only migrator owns the empty private app, family, content, ops and signup
   schemas. Use the project's approved credential process. Leave managed roles
   unchanged.
   For T3 (migration 0002), the administrator also creates, before migrating:
   - `CREATE SCHEMA signup AUTHORIZATION migrator;` (holds only the sign-up hook);
   - `CREATE ROLE sign_in_lookup NOLOGIN NOINHERIT;` with no other attribute,
     membership or grant;
   - `GRANT sign_in_lookup TO migrator WITH INHERIT FALSE, ADMIN FALSE;`, the one
     membership any of these identities holds, used only to set the lookup
     function's owner. On Postgres 16 and later an administrator that is not a
     superuser also holds an admin-only membership in a role it creates; record
     it and confirm it neither inherits nor can SET ROLE.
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
   Check the text collation folds non-ASCII case, which the nickname rule relies
   on: `SELECT lower('É') = 'é';` must return true in the application database
   (record its collation and ctype). Stop if it does not.
6. The D-A retention period and the D-B draft switch are database settings,
   changed only by appending a recorded row as staff_runtime (who, why; the
   database stamps when). Confirm the retention period with legal and clinical
   review before launch (90 days is the founder's placeholder). Before any family
   use, confirm the latest draft_citation row is off, or that none exists, and
   review open preview exceptions.
7. Follow the [D32 restore boundary](../migrations/schema.md) before any cutover.
   Keep traffic closed without independent evidence of a complete current ledger.
   No retention period or restore rehearsal is established by this checklist.

## T3 sign-in set-up (founder record 17; decisions A to J, 25 Dec 2026)

The browser signs in with Supabase directly, using the publishable key. Supabase
holds the sessions; the API only verifies their access tokens. Do this only on an
authorized project, and record what you set and what you saw.

8. **Signing keys.** Use asymmetric JWT signing keys (ES256). Confirm that
   `/auth/v1/.well-known/jwks.json` lists them, and that no legacy shared secret
   is still used to sign. Give the API the project's URL, so it knows the issuer
   and the key address, and no key. When a signing key is revoked, restart the
   API so it drops its cached keys.
9. **Sessions (decision A).** Access-token expiry: 900 seconds (15 minutes).
   Leave refresh-token rotation on, with its reuse detection. Before real
   families, on the paid plan, set the inactivity timeout to 30 days. A copied
   token works for up to 15 minutes after sign-out; that was accepted.
10. **Sign-in methods (review point 1).**
    - Email: on, with "confirm email". Set the code template to show only
      `{{ .Token }}`, with no link, in both the sign-up and sign-in templates.
      Keep the code expiry short (10 minutes).
    - Google: on, with our web OAuth client. Scopes stay at Supabase's
      defaults; Supabase stores a name and photo link (decision D).
    - Everything else off: anonymous sign-ins, phone, other OAuth and SSO
      providers, passkeys, Web3, multi-factor methods and manual identity
      linking. Supabase has no switch that turns passwords off for email
      users; the API refuses `password` sessions (contract `bearerAuth`),
      and step 12 checks that a password sign-up gives no access until the
      emailed code is entered.
    - Turn on secure email change, so both the old and the new address must
      confirm.
    - Sign-up hook: a "before user created" hook refuses a new Google user
      whose address is not Gmail, so Supabase keeps no record of them
      (decision C). The function is `signup.before_user_created` (migration
      0002), which only `supabase_auth_admin` may call. Switching it on
      (Postgres hook, schema `signup`) is a hosted step for the operator.
    - The API refuses any token whose `amr` list holds a method other than
      `otp` or `email/signup` (email code) or `oauth` (Google), wherever it
      stands, ignoring `token_refresh` entries; and any `oauth` sign-in for
      a non-Gmail address. A password therefore reaches nothing even if one
      is set.
11. **Addresses.** Set the site URL and an exact allow-list of redirect URLs (our
    sign-in return pages only; no wildcards beyond them). Before outside
    testers, configure a custom SMTP provider: the built-in one sends only to
    our own team, at 2 emails an hour. That needs the founder's authorization.
12. **Hosted checks, with synthetic accounts.**
    - Record the token's `amr` list, `aud`, `role` and `session_id` for:
      a first sign-in with a brand-new address by email code; a returning
      address by email code; Google, first and returning; and each of
      these after the session has renewed (wait past the 15 minutes, or
      refresh). Confirm that the API accepts all of them. Supabase's source
      (at 513f514) says each shows `otp` or `oauth` and that renewal adds
      nothing.
    - Confirm that a password sign-in is refused by the API, that a
      password sign-up gives no session at all until its emailed code is
      entered ("confirm email" is on), and that a non-Gmail Google sign-in
      leaves no Supabase record and no access.
    - If any `amr` differs from the contract, stop: the contract is updated
      first. When this step runs (before T3 PR 2 merges, or before anyone
      outside the team signs in) is the coordinator's and founder's
      planning decision, because it needs an authorized project.
    - Confirm that the sign-up hook leaves no Supabase record for a refused
      non-Gmail Google sign-in.
    - Confirm that the same Gmail address used by email code and by Google
      reaches the same Supabase user.
    - Confirm that Google shows the account chooser when the web client asks
      for it (`prompt=select_account`).
    - Confirm that the Data API is still closed (step 1).
    - Confirm that `sign_in_lookup` has only its two column reads and its
      function (`schema.md` T3 additions).
13. **Account deletion (T13).** Deleting an account must also delete the
    Supabase user, which deletes its email, identities and sessions. Supabase's
    admin delete needs the secret key, which may not be in the running service.
    T13 proposes a route (a database deletion by a narrow role, or a separate
    tool) for the founder's decision. T13 also removes Supabase records that
    never got a family, after a set period (proposed 7 days). We use no
    Supabase Storage, which would block deletion.
