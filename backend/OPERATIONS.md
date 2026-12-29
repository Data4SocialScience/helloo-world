# API operations runbook (T1)

Status: DRAFT, for the T1 pull request. Nothing is deployed. Covers the
queue-volume start-up only (SR-24 §2 volume layer; IR-07; F03-X19; SR-18).

The API is started as `python -m app` (the image's default command). Every
SR-24 setting must be set; a missing or invalid one stops the start with exit
78, naming the setting and the rule in the log, never the value.

## The disk must belong to the service user

The image runs as uid 10001 (`parvarish`). The host's disk is mounted over
the image's folder, which hides that folder and its owner, so the process
checks at every start that the mounted folder is **owned by uid 10001 and
writable by it**. If not, it exits 74 with `queue_volume_unavailable` and
reason `volume_not_owned_by_service_user` or `volume_not_writable`, before
it looks at anything on the disk, so it never asks for a reset on a disk it
cannot use. It never changes the owner itself.

Fix the disk's owner or permissions on the host, then deploy again. Whether
Render mounts its disks with an owner the service user can have is not yet
confirmed (problem report in the T1-13 pull request); this must be settled
before the first deploy.

## First deploy on a new disk, or after a disk is replaced

A process cannot tell a new disk from a replaced or wiped one, so both are
refused until an operator records the reset (F03-X19). Without that, the
first deploy exits 73 with `queue_volume_reset` and the host restarts it
again and again.

1. Deploy as usual. Check the log for `queue_volume_reset` and exit code 73.
   If the disk was replaced, unconfirmed safety-queue entries on the old disk
   are lost for good; record this, with the time, before going on.
2. Change the start command, once, to:

   ```text
   python -m app --accept-queue-volume-reset
   ```

   On Render this is the service's Docker Command (or `dockerCommand` in
   `render.yaml`). Deploy.
3. Check the log for `queue_volume_reset_accepted` (with `boot` 1) and then
   `startup_complete`.
4. **Remove the option at once**: set the start command back to
   `python -m app` and deploy again. The option is refused on an intact
   volume (exit 64, `queue_volume_reset_option_not_needed`), so it cannot be
   left in place to accept a later reset silently. Any restart while it is
   still set fails the same way until it is removed.

After a reset the boot counter restarts at 1 (problem report P7 in the T1
pull request; to be settled before T6).

## Log codes to know

| Code | Meaning | What to do |
|---|---|---|
| `startup_complete` | Settings valid, volume locked, port bound | Nothing |
| `unclean_restart` | The previous process did not finish its drain: it was killed, crashed, could not bind its port, or its drain timed out | Look at the previous process's last log lines. From T6, unconfirmed queue entries are replayed |
| `shutdown_clean` | Drain finished with no request in flight or cancelled; the clean-shutdown marker was written last | Nothing |
| `shutdown_incomplete` | The drain stopped with requests still in flight, or requests were cancelled when `P_DRAIN_TIMEOUT_S` ran out. No marker is written, so the next start logs `unclean_restart` | If it recurs, the host's stop delay or `P_DRAIN_TIMEOUT_S` is too short (proposal P4) |
| `admission_lock_held` | Another process holds `admission.lock` on the same disk (F03-AC45). Nothing was admitted or changed | Make sure only one instance runs (`numInstances: 1`) and that deploys stop the old instance first |
| `queue_volume_reset` | `admission.lock` or `boot_counter` is missing | See the section above |
| `queue_volume_unavailable` | The disk cannot be used. Nothing was admitted | Check `reason`. For `boot_counter_unreadable` or `boot_counter_invalid`, see below. For `not_a_directory`, `volume_not_owned_by_service_user`, `volume_not_writable`, `lock_file_unopenable`, `lock_failed` or `volume_write_failed`, check the mount, ownership and permissions on the host |
| `listen_failed` | The port could not be bound | Check `PORT` and `BIND_HOST`, and that nothing else uses the port |
| `usage_invalid` | An unknown or malformed command-line argument, including abbreviations, `-h` and `--help`. The argument is not logged | Use `python -m app`. Only for a reset, add the full `--accept-queue-volume-reset` option once |
| `startup_failed` | An unexpected error after the configuration check and before `startup_complete`. Only the exception type is logged (`exception`), never a traceback | Report it with the exception type and the boot number; it is a defect |
| `process_failed` | An unexpected error after `startup_complete`. No clean-shutdown marker is written, so the next start logs `unclean_restart` | As for `startup_failed` |
| `library_log` | A warning or error from uvicorn or starlette, as codes only (logger name, level, exception type) | Look at `logger` and `exception` |

### Boot counter failures

- `boot_counter_unreadable` means a permission or I/O error prevented the
  service from checking or reading the counter. Fix access or storage on the
  host, then retry normally. **Do not remove the counter or record a reset.**
  The next start needs the original counter to detect an unclean restart.
- `boot_counter_invalid` means the counter was read but was corrupt or
  oversized. It must hold a decimal number from 1 to 2^63 - 2 in at most
  32 bytes. Treat this as a replaced disk, record it, remove `boot_counter`
  and follow the reset steps above.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Drained and stopped |
| 64 | Usage: an unknown or malformed argument (`usage_invalid`), or `--accept-queue-volume-reset` given on an intact volume |
| 69 | The port could not be bound, or the app failed its own start-up |
| 70 | Unexpected error after the configuration check (`startup_failed` or `process_failed`) |
| 73 | Queue volume reset refused: the operator option is needed |
| 74 | Queue volume unusable (directory, ownership, permission, lock or I/O failure, unreadable, corrupt or oversized counter) |
| 75 | Admission lock held by another process |
| 78 | Configuration invalid (`config_invalid`), or content that may not be served with `ALLOW_PLACEHOLDERS` false (`content_refused`) |

Exit code 2, which Python's `argparse` uses for a usage error, is never
returned: usage errors are mapped to 64 and logged as `usage_invalid`
without the usage text. Every failure leaves only code records on stderr.

# Family database transactions (T2)

Status: DRAFT, for the T2 PR C pull request. Nothing is deployed, and no
service connects to a database yet: sign-in (T3), endpoints and the worker
come later. This section covers the boundary they will all use,
`app.records.family_transaction`, and how to check it.

## What the boundary guarantees

Every family read or write runs inside one `family_transaction`. At its start,
before any family statement, it:

- switches to the runtime role with `SET LOCAL ROLE` (`app_runtime` for the
  API, `worker_runtime` for the worker; staff never get a family scope);
- binds the trusted family ID, and either the app's revision expiry or the
  worker's job lease, as transaction-local settings through bound parameters.

The role and settings end with the transaction, at commit or rollback, and
the transaction handle is closed with it, so a connection is safe to reuse
afterwards, including after an error. Invalid inputs are refused with a fixed
reason (`ScopeError.reason`) before any SQL runs. These include a family ID
that is not a UUID object or is nil, a role other than the two runtime roles,
and a revision expiry that is missing, naive or not in the future.

**One connection, one thread, one request.** A connection holds one scope at a
time; a second scope on it, from the same or another thread, is refused
(`nested_scope`).

**What runs inside.** The handle sends one command per call, and only plain
reads and writes. Transaction control, `SAVEPOINT`, `SET`, `RESET`,
`DISCARD`, `DO`, `CALL`, several commands at once and any `set_config` call
are refused before they reach the database (`statement_refused`), and the
transaction rolls back. A statement returns its rows and row count, never a
cursor or the connection. This check catches mistakes in trusted code. It is
not a barrier against hostile SQL, which must never reach the handle. Behind
it:

- Before commit, the boundary re-reads the role and every binding. A change
  rolls the whole transaction back, earlier writes included
  (`scope_changed`). It sees final values only, so a change undone before the
  end is not caught.
- It then runs the deferred checks and resets the role and every `app.*`
  setting at session level, so none of them outlives the scope.
- If the transaction ended inside the scope (only possible through the
  caller's own connection), work before that point may already be committed.
  The boundary reports `transaction_ended`, never a rollback, and closes the
  connection.

There are no savepoints. Three database checks recognise the transaction's
own rows by xmin, and a savepoint would hide them
(`backend/migrations/schema.md`, "No savepoints").

**The family ID is not authentication.** The settings only carry a decision
that sign-in (T3) has already made. Code must never build a `FamilyScope` from
request data, and never give the browser SQL.

## Role separation

| Identity | Logs in | Can do |
|---|---|---|
| Service login (one per service) | Yes | Nothing by itself. `NOINHERIT` member of its runtime role; reaches family data only through `SET LOCAL ROLE` inside the boundary |
| `app_runtime`, `worker_runtime` | No | What the T2 contract grants, within the bound family |
| `staff_runtime` | No | Approved content work only; refused on every family table |
| `migrator` | Yes | Migrations only (`make migrate`); never a service |
| Administrator, `postgres`, `service_role` | — | Never used at runtime |

The database refuses the *writes* of a login role that inherits a runtime
role without switching to it (`runtime_identity`). Such a login could still
read family rows through the inherited grants once a family is bound, so
`NOINHERIT` is required, not just advised. On PostgreSQL 16 and later,
inheritance is stored per membership: changing an existing login to
`NOINHERIT` does not change memberships already granted.

## Checking it locally

The local test database runs in Docker (`backend/compose.yaml`, synthetic
credentials only):

```text
make setup-backend
make db-up
make migrate
make test        # includes tests/test_T2_transactions.py
make lint
make typecheck
make ci          # the full CI set
make db-down
```

On a machine without Docker or Make, GitHub CI is the evidence: the backend
job runs these same targets against a disposable PostgreSQL 17 with pgvector.

`test_T2_transactions.py` creates a throwaway `NOINHERIT` login, with a
random password, inside the test database. It proves that the login can
reach nothing alone, can reach only its bound family through the boundary,
and has nothing left over after commit, rollback or an error. Then it drops
the login.

## Hosted verification (needs the founder's approval first)

Nothing here has been run against a hosted project. Before any family uses
the app, with the operator's approval:

1. Follow `backend/db/SUPABASE.md` steps 1 to 6 (roles, effective grants,
   the managed roles, Data API closed, the D-A and D-B settings).
2. Create one login per service, `NOINHERIT`, a member only of its runtime
   role, with no other grants. Store its secret in the host's secret store,
   never in the repository. Check every membership in `pg_auth_members`:
   `inherit_option` must be false and `set_option` true.
3. Connect as that login and confirm a direct family query is refused. Then
   run a synthetic read through the boundary more than five times, alternating
   between two synthetic families, and confirm each sees only its own family.
   Remove the synthetic families afterwards.
4. If a connection pooler is used, it must run in session or transaction
   mode, keeping each transaction on one server connection. The boundary
   resets the role and every `app.*` setting at session level before each
   commit, so a pooled connection carries no scope between transactions. In
   transaction mode, psycopg prepares a statement after five uses by default.
   Either connect with `prepare_threshold=None` or confirm that the pooler
   supports prepared statements. Otherwise reads fail with "prepared statement
   does not exist" once step 3 has passed.

## Rollback limits and outstanding evidence

- Rolling back PR C means removing `backend/app/records/`: no service calls
  it yet. It changes no migration and no grant.
- Not yet proven: hosted role attributes and effective memberships, pooler
  behaviour on the host, and the T6 session lock (which stays separate from
  this boundary). Sign-in binding the family is T3's.
- The revision expiry the app passes is the retention period's job (T11).
  The boundary only requires a future time with a time zone.
- `FamilyScope` checks the type of the ID, not where it came from. T3 must be
  the only place that builds one.

# Sign-in and consent (T3 PR 2)

Status: DRAFT. Nothing is deployed.

## Settings

All required; there are no defaults. A bad one stops the start (exit 78) and
the value is never logged.

| Setting | Rule | Meaning |
|---|---|---|
| `SUPABASE_URL` | `https://<host>`, nothing after it; `http` only on `127.0.0.1`, `localhost` or `[::1]` | The Supabase project. The API takes the token issuer (`/auth/v1`) and the public keys (`/auth/v1/.well-known/jwks.json`) from it |
| `APP_DATABASE_URL` | A PostgreSQL connection string | The API's own `NOINHERIT` login, a member of `app_runtime` only. A secret: host's secret store |
| `P_ALIAS_MAX_CHARS` | Integer above zero | Nickname limit |
| `P_RETENTION_RAW_TEXT` | ISO 8601 duration in days and smaller, above zero and at most `P36500D` (D06 not decided; the bound is only what a date can hold) | Keeping period in the storage wording. **Changing it is a wording change: every parent is asked to choose storage again** |
| `P_DEFAULT_PROMPT_HOURS` | `HH:MM-HH:MM`, start before end | New families' prompt hours |
| `P_PILOT_COUNTRIES` | ISO 3166-1 alpha-2 codes separated by commas, such as `NZ,IE` (D01 not decided) | Countries with verified safety contacts. A parent may still declare any country; guidance never depends on it |
| `ALLOW_PLACEHOLDERS` | `true` or `false` | Whether placeholder, synthetic or unapproved content may be served (AGENTS.md §3 rule 8, SR-18). `true` only in local runs, tests and staging; **`false` wherever real families use the app** |

## Content check at start (SR-18)

Before the queue volume is opened, the API checks the consent and storage
wording it serves (`app/consent/wording.json`). Every entry must have its SR-18
metadata and a matching content hash. With `ALLOW_PLACEHOLDERS` false, each
must also be approved, not a placeholder, not synthetic, and free of
placeholder markers such as `[POLICY_COPY: …]`. Otherwise the API logs one
`content_refused` record per entry (asset id and rule), then
`startup_refused` with reason `content_refused`, and exits 78. Today's wording
is placeholder copy, so a start with `ALLOW_PLACEHOLDERS` false is refused
until the legal reviewer's approved wording replaces it.

| Rule | Meaning |
|---|---|
| `metadata` | The entry is missing, or its metadata is incomplete |
| `hash` | The content hash does not match the text |
| `placeholder`, `synthetic`, `unapproved`, `marker` | Not servable with `ALLOW_PLACEHOLDERS` false |

The API never holds a Supabase secret or service-role key. It makes no database
connection at start-up, so `/api/health` does not report the database.

## Signing keys

The API keeps the project's public keys in memory, fetches them again after
10 minutes, and at most once every 30 seconds for a token naming a key it does
not hold. If the fetch fails it keeps the last good keys, logs
`jwks_refresh_failed`, and tries again no sooner than 30 seconds later. Requests
that arrive during a fetch wait for it (at most 6 seconds) and use its result,
so an outage costs one fetch at a time; `/api/health` never waits for one.

**Revoking a signing key** (for example after a leak): revoke it in Supabase,
then **restart the API**. A running process accepts the revoked key until its
next successful fetch (up to 10 minutes, longer while the key address is
failing).

| Code | Meaning | What to do |
|---|---|---|
| `jwks_refresh_failed` | The key address did not give a usable key set. Only the exception type is logged | If it persists, check `SUPABASE_URL` and Supabase's status. With no cached keys, sign-in answers 503 `sign_in_unavailable` |
| `storage_failed` | A database error; the parent got 503 `storage_unavailable`. Only the exception type and SQLSTATE are logged | Check the database and the login's grants. `42501` or `42883` usually means a missing grant or migration |

## Signing in locally, without Supabase (test builds only)

The fake sign-in (`testhooks/signin.py`) is not in the production image. A
test-build API trusts its key only because `SUPABASE_URL` points at its key
server, as `tests/config/test.env` does. The API needs Linux, macOS or WSL2 (the queue volume uses
`flock`). From `backend/`:

```text
# terminal 1: the key server (loopback only)
uv run python -m testhooks.signin serve --port 55480

# terminal 2: the API with the test configuration and a migrated database.
# APP_DATABASE_URL must name a NOINHERIT login that is a member of app_runtime;
# the value in test.env is synthetic and no such login exists until you create it.
set -a; . tests/config/test.env; set +a
export APP_DATABASE_URL='<that login>'
mkdir -p -m 700 ../.local/queue
QUEUE_VOLUME_PATH="$PWD/../.local/queue" PORT=8000 BIND_HOST=127.0.0.1 uv run python -m app

# a signed-in token for a synthetic parent; send it as "Authorization: Bearer <token>"
uv run python -m testhooks.signin token --supabase-url http://127.0.0.1:55480 --user parent-a
```

The first start on a new queue folder needs `--accept-queue-volume-reset` once
(see "First deploy" above). Add `--method google` to the token command for a
Google sign-in. The same `--user` is the same parent.

### Staff connector (T4)
Set STAFF_DATABASE_URL only to a dedicated restricted NOINHERIT login able to assume staff_runtime and no family roles. Do not reuse APP_DATABASE_URL. With no staff connector the staff API fails closed. The family API checks reserved subjects separately. Staff transactions divide the configured commit budget between lock waits and idle limits and retry a deadlock or lock timeout at most once.
