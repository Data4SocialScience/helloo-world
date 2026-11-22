# T1 pull request (backend part): ready to paste once the GitHub remote exists

Branch `t1/foundation`, based on `t1/contract`. Not merged, not pushed, not deployed.

## Task
- Task and brief: T1 — `docs/briefs/T1.md` (backend part; the `web/` skeleton follows from the frontend owner, `docs/SESSIONS.md` §4)
- Requirements proved (`Rn`): R16 — **not yet**: it is proved when CI is green on this branch, which needs the remote
- Acceptance criteria covered (`F03-ACnn`):
  - **F03-AC44** (TS-10, FX87): written and **passing locally** (Windows)
  - **F03-AC45, first part** (TS-11 case (a), FX88a): written; **not yet run** (needs Linux)
  - **F03-AC47** (TS-12, FX89): written; **not yet run** (needs Linux)

## Contract and schema
- Contract changed: yes, `api/openapi.yaml` (`GET /health` only)
- Approved by: the founder, 2026-11-22 ("Approve all as proposed"; recorded in `docs/proposals/T1.md` §10)
- Schema: none. Proposal P6's `migrator` role exists only in the local and CI test database (`backend/db/init/`)

## Checks
- [ ] `make ci` green: **not run.** This machine has no `make`, Docker or WSL. The equivalents run directly on Windows on 2026-11-22:

| Check | Command run | Result |
|---|---|---|
| check-spec | `python docs/spec/tools/validate_package.py` | exit 0 |
| lint | `ruff check .`, `ruff format --check .` | pass |
| typecheck | `mypy` (strict; platform linux) | no issues in 13 files |
| check-contract | `openapi-spec-validator ../api/openapi.yaml` | OK |
| test | `pytest -m "not linux_only and not database"` | **97 passed, 14 deselected** |
| check-prod-build | `python scripts/check_prod_build.py` | pass |

  The 14 deselected tests are **not run anywhere yet**: 10 queue-volume tests need `flock` (Linux), and 4 database tests need `make db-up` (Docker). They run in CI and under WSL2, and are never skipped.
- [x] `make check-spec` exits 0 (run directly)
- [x] Failing tests written before the implementation: observed failing (`No module named app.__main__`) before any code

## Deliverables (brief)

| # | Deliverable | State |
|---|---|---|
| 1 | Repository layout | Backend part done. `prompts/`, `content/seed/` and `evalsets/` are left to the tasks that fill them; `web/` is the frontend part |
| 2 | Rules files; Makefile; tooling proposal | Done. The proposed `@AGENTS.md` line in `CLAUDE.md` awaits explicit approval |
| 3 | CI pipeline | `.github/workflows/ci.yml` written; **never run** (no remote). Web steps come with the frontend part |
| 4 | Contract stub | Done, approved |
| 5 | Empty FastAPI app / React app | FastAPI done; React app is the frontend part |
| 6 | Configuration loader (SR-24 §1, IR-01) | Done; TS-10 cases pass locally |
| 7 | Queue-volume start-up (IR-02 part, IR-07, F03-X19) | Done; **tests not yet run** |
| 8 | Deployment configuration | `render.yaml` and `backend/Dockerfile` written; **not validated or built**. Region and plan are invalid placeholders until the founder chooses. The worker block is commented out until T10 builds the worker. Drain delay: P4 |
| 9 | Test-hook framework (IR-04) | Done; the production build check passes |
| 10 | Run records (IR-12) | Writer and `make register-status` done. The writer runs only on a full, unfiltered `make test`, so **it has not written a record yet** |

## Open items
- `DECISION_PENDING` markers:
  - **D46**: `app/core/config.py` (`P_ADMITTING_PROCESSES`), `app/core/volume.py`, `render.yaml`
  - **D48**: `app/core/config.py` (maximum age within the deletion period)
  - **D32**: `app/core/config.py` (deletion-record retention at least the maximum age)
- Choices made alone (`AGENTS.md` §6), with reasons:
  - **First start on an empty volume** is refused like a replaced volume and needs `--accept-queue-volume-reset`. This is the stricter reading of F03-X19: a process cannot tell a new volume from a replaced one.
  - **The reset option on an intact volume is refused** (exit 64), so the option cannot be left in a start command where it would silently accept a later reset.
  - **Exit codes:** 78 configuration, 73 reset refused, 75 lock held, 74 volume unusable, 64 usage.
  - **Every problem is reported** in one start, not only the first. A relation is checked only when all its inputs are valid. An empty value counts as missing.
  - **Infrastructure settings** `QUEUE_VOLUME_PATH`, `PORT` and `BIND_HOST` are required, with no defaults.
  - **The clean-shutdown marker** is written only if the server started and no request is still in flight after the drain. Otherwise the process logs `shutdown_incomplete`, and the next start raises `unclean_restart`.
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
