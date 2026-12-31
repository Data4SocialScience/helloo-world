# Supabase operator checklist

Use only a separately authorized project with synthetic data until every step
below is signed off. Do not run the disposable init directory there. Never put a
password, key, connection string or project ref in this repository.

**Who can read and change everything.** Supabase staff, and anyone who can sign
in to the Supabase account (the dashboard, its SQL editor, and connectors and
agents that use them), can read, change or delete all data. Row-level security
does not stop them. Protect the account with two-factor authentication and keep
its members to a minimum.

1. **Data API.** Supabase's Data API (PostgREST) exposes only `public` and
   `graphql_public` by default, and `pg_graphql` is not installed. Keep family,
   content, ops, app and signup out of the exposed schemas. Turn the Data API off
   in the dashboard (Project Settings, Data API); there is no SQL for it. Verify
   that browser identities (`anon`, `authenticated`) reach no table or routine of
   ours, in the database and over HTTP. Sign-in goes through the service
   boundary. Keep service-role and migration credentials with the operator. No
   runtime uses administrative credentials.
2. **Our identities.** Provision migrator, app_runtime, worker_runtime and
   staff_runtime as separate restricted database identities without membership,
   admin options, ownership outside their remit, superuser, BYPASSRLS,
   replication, CREATEDB or CREATEROLE. Only migrator owns the private app,
   family, content, ops and signup schemas. Use the project's approved
   credential process. Leave managed roles unchanged.
   - Hosted, the connector and the SQL editor sign in as `postgres`. It is not a
     superuser; it has CREATEROLE, CREATEDB, REPLICATION and BYPASSRLS. To act
     as one of our roles (including `CREATE SCHEMA ... AUTHORIZATION migrator`)
     it needs `GRANT <role> TO postgres WITH SET TRUE, INHERIT FALSE`, taken
     back in the same transaction.
   - On Postgres 16 and later an administrator that is not a superuser also
     holds an admin-only membership in each role it creates (hosted, the grantor
     shows as `supabase_admin`). Record it and confirm it neither inherits nor
     can SET ROLE. It still lets `postgres` give itself any of our roles: this is
     provider access (step 5). Leave it.
   For T3 (migration 0002), the administrator also creates, before migrating:
   - `CREATE SCHEMA signup AUTHORIZATION migrator;` (holds only the sign-up hook);
   - `CREATE ROLE sign_in_lookup NOLOGIN NOINHERIT;` with no other attribute,
     membership or grant;
   - `GRANT sign_in_lookup TO migrator WITH INHERIT FALSE, ADMIN FALSE;`, used
     only to assign the lookup function's owner.
   Before 0006, the administrator also creates the owner of the one function a
   background job reads a message through, with no other attribute, membership
   or grant:
   - `CREATE ROLE job_reader NOLOGIN NOINHERIT NOBYPASSRLS;`
   - `GRANT job_reader TO migrator WITH SET TRUE, INHERIT FALSE, ADMIN FALSE;`
   Before 0003, the operator creates three more confined owners in the
   authorised environment. Run once and verify all four SET-only grants.

       CREATE ROLE staff_lookup NOLOGIN NOINHERIT NOBYPASSRLS;
       CREATE ROLE staff_provisioner NOLOGIN NOINHERIT NOBYPASSRLS;
       CREATE ROLE content_writer NOLOGIN NOINHERIT NOBYPASSRLS;
       GRANT staff_lookup, staff_provisioner, content_writer TO migrator
           WITH SET TRUE, INHERIT FALSE, ADMIN FALSE;
       GRANT USAGE ON SCHEMA extensions TO content_writer;

   Record the admin-only memberships for `postgres` as above. Verify vector
   type USAGE for `content_writer` as in step 3. No runtime gains membership.
   Inventory old versions and holds first. Stop for review if any exist.
   0003 quarantines legacy cards for history without creating editable
   snapshots. Stop services and set a bounded lock_timeout for the transaction.
   Expect exclusive locks on family citation tables, plans, prompts and content,
   a rewrite of card_claim and a trigger lock on family.account. Roll back on
   failure. After inventory verification, populate the approved asset_registry
   (empty rejects all), provision one verified subject per human and test
   revocation. Only on written founder clearance use content.clear_rights as
   migrator with source revision, decision date, private proof pointer, reason
   and the exact latest rights revision the founder reviewed. A stale decision
   requires a new founder review. For an individual card stop, use
   content.clear_card_rights with the specific stop ID, date, proof pointer
   and reason. Never apply one decision to a second stop.
3. **Extensions and runtime capabilities.**
   - Enable vector in extensions and grant USAGE on that schema to migrator,
     staff_runtime and app_runtime. The vector type belongs to `supabase_admin`
     and PUBLIC already has USAGE on it, so a `GRANT USAGE ON TYPE` has no effect
     hosted: verify instead that the three roles can use it.
   - Check SR-09 advisory lock privileges and preserve the separate T6 session
     lock.
   - Remove direct CREATE and TEMP grants on the database from the runtimes.
   - **Close temporary objects** (an operator step run as `postgres`, never a
     migration). By default PUBLIC has TEMP on the database, so every role, ours
     included, can create temporary tables and functions. A runtime with TEMP
     can build a temporary trigger whose statements run at trigger depth one or
     more, and so pass the checks that rely on pg_trigger_depth (registry
     writes, cleanup deletes, invalidation) within the family its setting names.
     Temporary objects also outlive a transaction on a pooled session. Do this
     before any runtime has a login, or end existing runtime sessions afterwards:

         BEGIN;
         GRANT TEMPORARY ON DATABASE postgres TO authenticator, pgbouncer,
             supabase_auth_admin, supabase_storage_admin, supabase_realtime_admin;
         REVOKE TEMPORARY ON DATABASE postgres FROM PUBLIC;
         COMMIT;

     `postgres`, `supabase_admin` and `dashboard_user` keep TEMP without a new
     grant. Our eight roles (migrator, three runtimes and four owners),
     `anon`, `authenticated`, `service_role`, `supabase_etl_admin`,
     `supabase_read_only_user`, `supabase_replication_admin` and
     `supabase_privileged_role` deliberately lose it. TEMP is checked against
     the current role, so a grant to `authenticator` does not cover the roles it
     switches to. Then check Auth, Storage, Realtime and the SQL editor, prove
     that our roles cannot create a temporary table or function, and record it.
     Undo: `GRANT TEMPORARY ON DATABASE postgres TO PUBLIC;`, then revoke the
     explicit grants above.
   - Repeat the "no TEMP" check after every provider upgrade, restore or new
     branch, and before go-live: PUBLIC without TEMP, and
     `has_database_privilege(..., 'TEMP')` false for our roles and the roles
     listed above.
4. **Default privileges.** Before the runner creates its ledger, remove PUBLIC
   execution on future migrator functions and PUBLIC usage on future migrator
   types globally for that owner, as in the last two statements of the local
   bootstrap. Check that no default grants expose tables, sequences, types or
   functions, including grants specific to any of our namespaces. Expect
   Supabase's own default-privilege lines for `postgres`, `supabase_admin` and
   `supabase_auth_admin` on their schemas; they do not touch ours. Run
   migrations as migrator only (step 5a).
5. **Inventory and isolation.** Inventory actual ownership, ACLs, role flags and
   all inherited and switchable memberships, including pg_read_all_data,
   service_role, postgres, supabase_admin, supabase_read_only_user,
   authenticator (which can switch to anon, authenticated and service_role),
   supabase_auth_admin, supabase_storage_admin, dashboard_user and pgbouncer.
   Check each path separately for RLS bypass and for write access.
   - Check PUBLIC and direct grants with has_database_privilege,
     has_schema_privilege, has_any_column_privilege and has_function_privilege.
     Compare our schemas exactly with the pinned inventory
     (`backend/tests/t2_inventory.json`), reading the catalogue with
     `search_path` set to `"$user", public`. Expect provider extras only on the
     `public` and `extensions` schema ACLs and in provider default privileges.
   - Verify FORCE and policies, test the contract's two-family matrix in both
     directions with made-up families, and rerun migrations unchanged. The
     matrix includes `ops.adverse_report` and `ops.severity_history` (private
     through `family.exclusion`); refusals of the right kind (`family_scope`,
     privilege, or the policy's WITH CHECK, also tested on its own with user
     triggers switched off inside a rolled-back block); every foreign key
     between family tables pinning family_id; and fail-closed with no, empty and
     malformed settings on every readable table.
   - Confirm who may call the T3 functions: `family.signed_in_family` only
     app_runtime (and its owner sign_in_lookup); `signup.before_user_created`
     only supabase_auth_admin (and its owner migrator). sign_in_lookup reads only
     `family.account (subject, family_id)` and owns only that function.
   - Record roles and capabilities only. Stop on extra access or inconclusive
     checks.
   - Services must log in as their own identity and SET LOCAL ROLE to
     app_runtime or worker_runtime: the integrity checks refuse any other
     identity, including one that inherits a runtime role. Set the family
     setting only from the verified sign-in: any SQL injection or leaked runtime
     credential can name any family.
   - Check the text collation folds non-ASCII case, which the nickname rule
     relies on: `SELECT lower('É') = 'é';` must return true in the application
     database (record its collation and ctype). Stop if it does not.
   - **Provider access.** These roles pass RLS or can start replication; treat
     each as provider access and confirm the list on every check:
     - `supabase_admin`: superuser; reads and writes everything.
     - `postgres`: BYPASSRLS, pg_read_all_data, and admin on our roles, so one
       GRANT lets it change or delete everything and switch RLS off. It is the
       identity of the connector and the SQL editor.
     - `supabase_etl_admin`: pg_read_all_data and replication.
     - `supabase_read_only_user`: pg_read_all_data.
     - `supabase_replication_admin`: replication.
     - `service_role`: BYPASSRLS. It reaches nothing only because it has no
       grant on our schemas; a single grant would open every family to the
       secret key. Never grant it anything in our schemas.
   - PUBLIC can read `extensions.pg_stat_statements` (a Supabase default). Roles
     with USAGE on `extensions` (migrator, app_runtime, staff_runtime, content_writer) see query
     statistics, but not other roles' query text.
5a. **Migrations.** Our ledger is `app.schema_migrations`, written by
    `backend/scripts/migrate.py` as migrator. Never use a connector's
    `apply_migration` or Supabase's migration history for our files: they write
    Supabase's own ledger. A rerun applies nothing.
    - For production, give migrator a login whose password the founder sets in
      the dashboard and keeps only in a password manager or an encrypted CI
      secret, and run `migrate.py`.
    - On a synthetic staging project, an operator may instead send a merged
      file through the SQL connector, in one transaction that checks the
      SHA-256 of the text in the database against the value computed by tool
      from `git show <merge commit>:backend/migrations/<file>` (not the working
      tree), checks the ledger, runs the text as migrator, writes the ledger row
      and takes back the temporary membership. Keep files small. Review must
      reject `RESET ROLE`, `SET ROLE`, `SET SESSION AUTHORIZATION` and
      transaction control inside a file, because the session is `postgres`.
      Statements that cannot run in a transaction (such as
      `CREATE INDEX CONCURRENTLY`) need another route. Afterwards, compare the
      live inventory with the merge commit and confirm that no temporary SET membership
      is left for `postgres`.
5b. **Go-live checks.** Before any family uses the project: the Data API is off
    (or provably exposes none of our schemas); the "no TEMP" check passes
    (step 3); there is no replication slot, subscription, read replica or ETL
    pipeline, and none of our tables is in `supabase_realtime` or any other
    publication; no grant in our schemas goes to PUBLIC, `anon`,
    `authenticated`, `service_role` or `authenticator`; steps 6 and 7 are done.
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
    - Sign-up hook: a "before user created" hook refuses a new Google user
      whose address is not Gmail, so Supabase keeps no record of them
      (decision C). The function is `signup.before_user_created` (migration
      0002), which only `supabase_auth_admin` may call. Switching it on
      (Postgres hook, schema `signup`) is a hosted step for the operator.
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
