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
      providers, and manual identity linking.
    - Turn on secure email change, so both the old and the new address must
      confirm.
    - Sign-up hook: a "before user created" hook refuses a new Google user
      whose address is not Gmail, so Supabase keeps no record of them
      (decision C). T3 PR 2 proposes the hook function; switching it on is a
      hosted step for the operator.
    - The API also refuses any token whose sign-in method is not `otp` or
      `email/signup` (email code) or `oauth` (Google), ignoring
      `token_refresh` entries, and any `oauth` sign-in for a non-Gmail
      address. Passwords therefore reach nothing even if one is set.
11. **Addresses.** Set the site URL and an exact allow-list of redirect URLs (our
    sign-in return pages only; no wildcards beyond them). Before outside
    testers, configure a custom SMTP provider: the built-in one sends only to
    our own team, at 2 emails an hour. That needs the founder's authorization.
12. **Hosted checks, with synthetic accounts.**
    - Record the token's `amr` list, `aud`, `role` and `session_id` for: a
      brand-new address by email code, an existing address by email code,
      Google, and each of these after the session has renewed (wait past 15
      minutes). Confirm that the API accepts all of them and refuses a
      password sign-in and a non-Gmail Google sign-in. If the method names
      differ from the contract's list, stop: the contract is updated before
      T3 PR 2 merges.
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
