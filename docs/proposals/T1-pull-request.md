# T1 pull request (backend part)

Branch `t1/foundation`, based on `t1/contract`. Pull request open. Not merged, not deployed.

## Task
- Task and brief: T1 — `docs/briefs/T1.md` (backend part; the `web/` skeleton follows from the frontend owner, `docs/SESSIONS.md` §4)
- Requirements proved (`Rn`): R16 — **not yet**. The backend CI is green (below), but the brief's pipeline also needs the web build, which comes with the frontend part of T1
- Acceptance criteria covered (`F03-ACnn`):
  - **F03-AC44** (TS-10, FX87): passing locally (Windows) and in Linux CI at `e0440e7`; TS-10 run record written (complete, 92 tests)
  - **F03-AC45, first part** (TS-11 case (a), FX88a): passing in Linux CI at `e0440e7`. TS-11 is recorded as partial: the database-lock part is T6
  - **F03-AC47** (TS-12, FX89), **volume-reset part only**: passing in Linux CI at `e0440e7`. TS-12 is recorded as partial, because FX89's unconfirmed queue entries are T6

## Contract and schema
- Contract changed: yes, `api/openapi.yaml` (`GET /health` only)
- Approved by: the founder, 2026-11-22 ("Approve all as proposed"; recorded in `docs/proposals/T1.md` §10)
- Schema: none. Proposal P6's `migrator` role exists only in the local and CI test database (`backend/db/init/`)

## Checks
- [x] **CI green at `e0440e7`:** GitHub Actions runs `45065975146` (push) and `45065976522` (pull request) ran `make setup`, `make db-up`, `make migrate` and `make ci`: **159 passed, 0 failed**, including the 13 queue-volume tests and the 4 database tests. Each run wrote 3 run records (TS-10 complete; TS-11 and TS-12 partial) with `build_id` `e0440e7…`. In the pull-request run, the `tested` field is `refs/pull/1/merge` at `ead7af9…`. Earlier: `9bda1a2`, 141 passed (runs `45062631560`, `45062633550`).
- [ ] `make` itself has **not** been run on the founder's machine, which has no `make`, Docker or WSL. The equivalents were run directly on Windows on 2026-11-23, after the third review round's fixes (below):

| Check | Command run | Result |
|---|---|---|
| check-spec | `python docs/spec/tools/validate_package.py` | exit 0 |
| lint | `ruff check .`, `ruff format --check .` | pass |
| typecheck | `mypy` (strict; platform linux) | no issues in 14 files |
| check-contract | `openapi-spec-validator ../api/openapi.yaml` | OK |
| test | `pytest -m "not linux_only and not database"` | **142 passed, 17 deselected** |
| check-prod-build | `python scripts/check_prod_build.py` | pass |

  The 17 deselected tests did **not run on Windows**: 13 queue-volume tests need `flock` and POSIX signals (Linux), and 4 database tests need `make db-up` (Docker). They run in CI and under WSL2, and are never skipped. They passed in CI at `9bda1a2` and at `e0440e7`.
- [x] `make check-spec` exits 0 (run directly)
- [x] Failing tests written before the implementation: observed failing (`No module named app.__main__`) before any code

## Deliverables (brief)

| # | Deliverable | State |
|---|---|---|
| 1 | Repository layout | Backend part done. `prompts/`, `content/seed/` and `evalsets/` are left to the tasks that fill them; `web/` is the frontend part |
| 2 | Rules files; Makefile; tooling proposal | Done. The proposed `@AGENTS.md` line in `CLAUDE.md` awaits explicit approval |
| 3 | CI pipeline | `.github/workflows/ci.yml` on GitHub Actions; backend green at `e0440e7` (runs `45065975146`, `45065976522`). Web steps come with the frontend part |
| 4 | Contract stub | Done, approved |
| 5 | Empty FastAPI app / React app | FastAPI done; React app is the frontend part |
| 6 | Configuration loader (SR-24 §1, IR-01) | Done; TS-10 cases pass locally and in CI |
| 7 | Queue-volume start-up (IR-02 part, IR-07, F03-X19) | Done; the 13 queue-volume tests pass in Linux CI at `e0440e7` |
| 8 | Deployment configuration | `render.yaml` and `backend/Dockerfile` written; **not validated or built**. Region and plan are invalid placeholders until the founder chooses. The worker block is commented out until T10 builds the worker. Drain delay: P4. Operator runbook for the first deploy on a new or replaced disk: `backend/OPERATIONS.md`. The uv image is pinned by digest and the GitHub Actions by commit SHA |
| 9 | Test-hook framework (IR-04) | Done; the production build check passes. It also fails if production code other than `app/hooks.py` could install a hook registry: `install` under any name or alias, the `_registry` attribute, or either as a string (`getattr`, `setattr`, `vars`). It does not catch names built at run time, `importlib`, `exec` or `eval` |
| 10 | Run records (IR-12) | Writer and `make register-status` done; each record lists the hooks its own scenario hit. The writer runs only on a full, unfiltered `make test`. CI wrote 3 records at `9bda1a2` and at `e0440e7`. From `e0440e7`, `build_id` is the commit under review (for a pull request, its head commit, not GitHub's merge commit), and an extra `tested` field holds the ref and commit actually checked out. No register status has been written from them yet |

## Open items
- `DECISION_PENDING` markers:
  - **D46**: `app/core/config.py` (`P_ADMITTING_PROCESSES`), `app/core/volume.py`, `render.yaml`
  - **D48**: `app/core/config.py` (maximum age within the deletion period)
  - **D32**: `app/core/config.py` (deletion-record retention at least the maximum age)
- Choices made alone (`AGENTS.md` §6), with reasons:
  - **First start on an empty volume** is refused like a replaced volume and needs `--accept-queue-volume-reset`. This is the stricter reading of F03-X19: a process cannot tell a new volume from a replaced one.
  - **The reset option on an intact volume is refused** (exit 64), so the option cannot be left in a start command where it would silently accept a later reset.
  - **Exit codes:** 78 configuration, 73 reset refused, 75 lock held, 74 volume unusable, 69 port not bound (or app start-up failed), 64 usage. Listed in `backend/OPERATIONS.md`.
  - **`startup_complete`** is logged only once uvicorn has bound the port.
  - **The lock comes first:** if `admission.lock` exists it is opened without creating it and locked before the volume is inspected, so a second process reports `admission_lock_held`, never a false `queue_volume_reset`.
  - **Values that cannot be represented** are reported as `unparseable` for their setting: an overflowing duration, an integer too long to convert or too large for a float, and a number of seconds or milliseconds beyond what a duration can hold. These are limits of representation, not policy bounds.
  - **Library logs** (uvicorn, starlette, any other standard-library logger) go through a handler that writes codes only: logger name, level and exception type name; warnings and errors only.
  - **Test hooks:** start-up does not refuse hooks in production (the proposal said it would; dropped, because the process cannot tell production from any other deployment). Instead the build check fails if any production module other than `app/hooks.py` could install a hook registry (deliverable 9).
  - **Every problem is reported** in one start, not only the first. A relation is checked only when all its inputs are valid. An empty value counts as missing.
  - **Infrastructure settings** `QUEUE_VOLUME_PATH`, `PORT` and `BIND_HOST` are required, with no defaults.
  - **The drain returns normally:** uvicorn re-raises SIGTERM after its drain, which ended the process before the marker; the server subclass in `app/server.py` installs the same handlers without re-raising.
  - **The clean-shutdown marker** is written last, only if the server started, the drain was not forced, no request is still in flight, and no request was cancelled at `P_DRAIN_TIMEOUT_S`. Any cancellation counts. Otherwise the process logs `shutdown_incomplete`, and the next start raises `unclean_restart`.
  - **The production image** copies only `backend/app`, installs from the hash-pinned lock file, and runs as a non-root user.
  - **Indirect dependencies:** `fastapi` brings `opentelemetry-api` at runtime. `openapi-spec-validator` brings `pydantic-settings` in dev only; the app does not use it.
- Problem reports raised and their state:
  - **P1** IR-06 outline missing: **unresolved**. No spike was built, and no measurement was run or claimed.
  - **P2, P3, P5, P6**: approved and implemented.
  - **P4** Render's shutdown delay for disk services, and its flush semantics: **open**; needs the founder to ask Render support.
  - **P7 (new)**: see below.
- Specification change-log entries added: none.

### Problem report P7: boot counter after a volume reset
- Task and branch: T1, `t1/foundation`
- Type (§7.1): C — reserved decision (safety ordering)
- Where: F03 §8.1 "Ordering guarantees" (order key = boot number, then family epoch; DR-26); IR-07; F03-X19
- What I was doing: building the boot counter.
- What blocks me: after a recorded volume reset, the old counter is gone, so the new volume's counter restarts at 1. Detection order keys from earlier boots, already in the database, could then compare higher than new ones. Replay and rebuilds sort by that key.
- What I tried: read F03 §8.1, §8.2 and DR-26; nothing says where the counter resumes after a reset.
- Options:
  1. In T6, before admission, seed the counter from the highest boot number recorded in the database. T1 keeps restarting at 1, and nothing uses the key before T6.
  2. Store the boot counter in the database as well as on the volume.
  3. Use a timestamp-based boot number.
- My recommendation: 1, because it needs no schema in T1 and closes the gap where the database is available.
- Blocks: nothing in T1  ·  Must be settled before: T6
- Decision needed from: founder, engineering lead

## Review history
1. **`07599c7`**: backend evaluator, **Needs work** (3 Major, 10 Minor). CI run `45048616657`: 102 passed, 9 failed, all `assert -15 == 0` after SIGTERM (Major 1).
2. **`9bda1a2`**: fixes Majors 1–3 and Minors 1–8 and 10. Re-review in a fresh session: **Solid, minor gaps**. CI: 141 passed, 0 failed.
3. **`e0440e7`** (founder-approved third round): fixes the re-review's Minors 1–4:
   - integer settings that cannot be used as a float, or as a duration in seconds or milliseconds, are `unparseable` (exit 78, value never printed); before, a 401-digit `P_DRAIN_TIMEOUT_S` passed the loader and crashed the drain;
   - the IR-04 build check also catches aliased and relative imports of `install`, star imports from a hooks module, `_registry` assignment, and `getattr`/`setattr`/`vars` with either name;
   - CI records the pull request's head commit as `build_id`, and the checked-out ref and commit in `tested`;
   - this description refreshed.
   Third review in a fresh session: **Strong**. CI: 159 passed, 0 failed (runs `45065975146`, `45065976522`); run records carry `build_id` `e0440e7…` and the `tested` field.
4. **This commit** (coordinator, description only): records the `e0440e7` results. Not a code change.
- Two nits from the third review, which do not block: the IR-04 build check does not catch keyword-argument forms such as `vars(hooks).update(install=x)`, and its docstring does not name them; the "missing" message for time settings says "an integer", not the unit.
- Still open from the re-review: `api/openapi.yaml` still says "PROPOSED" (needs a founder-approved contract change); `make ci` does not itself run setup, db-up and migrate (documented in the Makefile); a stale list of missing files is possible only if two processes start at once with the reset option (negligible with one replica); no process-level test that every stderr line is a code record, or of `shutdown_incomplete` through `python -m app`; the Dockerfile and `render.yaml` have never been built, and nobody has checked that uid 10001 can write to the Render disk; P4.

## Review
- Touches safety, permissions, deletion, retention or prompts: **yes**. It touches safety-ordering configuration and the queue volume (SR-24), the retention relations (D48, D32) and a test-database role (P6).
- Human reviewer: ______
- [x] No `AGENTS.md` §3 blocker introduced:
  - Logs hold codes and setting names only, and a test checks that a canary value is never logged.
  - No setting has a default in code.
  - Test values are synthetic.
  - No advice, prompts or placeholder content.

## Host confirmations (brief), state on 2026-11-22

| Confirm | State |
|---|---|
| Durable, encrypted volume that survives restarts | Documented by Render; confirm on the account |
| What a flush guarantees | **Not documented**; ask Render support (P4, D47) |
| One replica and a recreate strategy | Documented by Render (a disk forces both) |
| Postgres version and `pgvector` | Documented (13–18); check on the real instance |
| `EXECUTE` on advisory-lock functions for runtime roles | **Pending**: needs the instance and T2's roles |
| Rules file each coding tool reads | Recorded in `docs/proposals/T1.md` §8 |
