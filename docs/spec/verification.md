# Verification — document checks, implementation requirements, behavioural test scenarios

Status: **Revision 6, 19 November 2026.** NEW. This is a **specification-only package**: no product code exists, so **no behavioural test has been executed**. The three sections below are kept separate on purpose:

| Kind | What it proves | Where | State |
|---|---|---|---|
| **Document checks** | The documents are internally consistent: references resolve, IDs are unique, the register matches the criteria, stale wording is absent | §1; `tools/validate_package.py` | Run on every revision; result in [flow-audit.md §4](flow-audit.md#4-final-consistency-pass) |
| **Implementation requirements** | Nothing yet. They state what the code, build and deployment must provide so the behaviour can be built and tested | §2, IR-01 to IR-12 | Not implemented |
| **Behavioural test scenarios** | Nothing yet. Each becomes evidence only when it runs against built code and its result is recorded | §3, TS-01 to TS-20 | **Not executed** |

A passing document check is never evidence of behaviour. A criterion's register status (build-order §5) moves from `specified` only with a recorded run.

## 1. Document checks

Run from the package root: `python3 tools/validate_package.py`. It exits 1 on any hard failure. It checks:

- the file tree, including this file;
- that IDs are unique; that every step, criterion, decision, conflict, rule, CR/DR, AX, patch, audit case, finding, fixture, G, K, IR and TS reference resolves; ranges; links and anchors;
- that each file's status names the current revision;
- that stale wording from earlier revisions is absent outside the audit record;
- that every open decision is classified in decisions §3a, and that D46–D49 appear in §3b with every row filled;
- that every SR-24 setting is in the parameter table;
- that the register rows equal the criteria and that the register has not drifted from the flows;
- that each Revision 4, 5 and 6 finding names criteria that exist;
- that every scenario in §3 is marked **Not executed** unless a run record exists, and names criteria and fixtures that exist.

It cannot tell whether any rule is correct, or whether code will follow it.

## 2. Implementation requirements

| ID | Requirement | Needed by |
|---|---|---|
| IR-01 | Startup validation of every SR-24 §1 setting before the queue is opened or any request admitted; exit nonzero with the setting and rule named; no fallback values | SR-24 §1; F03-X20 |
| IR-02 | The three single-process layers of SR-24 §2: one replica and a recreate strategy in the deployment; `flock` on `admission.lock`; the `admission_singleton` session advisory lock on a dedicated connection, checked every `P_SINGLETON_CHECK_S` | D46; SR-24 §2 |
| IR-03 | The family mutex guards only in-memory compare-and-set work (epoch, pending records, last urgent epoch, consent cache flags). A code check fails the build if I/O is called while it is held | SR-09; SR-17 §6 |
| IR-04 | Named test hooks, compiled into test builds only, with a build check that they are absent from production: `after_epoch_raise`, `after_response_written`, `before_intent_flush`, `after_intent_flush`, `before_persist_commit`, `plan_after_confirmation_point`, `plan_before_commit`, `plan_after_commit`, `plan_hold_txn_fail`, `cut_singleton_connection`, `queue_write_fail` | §3 |
| IR-05 | Counters and alerts, ids only, no text: `unclean_restart`, `safety_event_unrecorded`, `safety_event_expired_unreplayed`, queue alert age, `queue_volume_reset`, `superseded_by_safety`, `pending_wait_timeout`, `admission_singleton_conflict` | SR-17 §6; F03 §8.2; SR-24 |
| IR-06 | Measure, on the target host, the distribution (median, 99th percentile, maximum) of (a) time from the first safety-response byte to the intent flush completing, and (b) one local append-and-flush. These are the evidence D47 needs; until measured, the window is unknown | D47 |
| IR-07 | Queue file: append-only, one checksum per entry, flushed per entry; boot counter file incremented and flushed once at start; clean-shutdown marker written last during drain and removed at start | F03 §8.1, §8.2 |
| IR-08 | Consent cache protocol: load on first settings read; the storage-switch endpoint marks `changing` under the family mutex before its transaction and stores the new value after commit | SR-17 §7 |
| IR-09 | The post-commit plan check (F04-S04 step 10) and the A30 response, with the hold written in the same request | F04 §5.1 |
| IR-10 | Safety persistence takes the family row `FOR UPDATE` first when the tier rises to urgent or emergency | SR-09 lock table |
| IR-11 | Every API response for a family carries `family_safety_mark`; every routine reply carries `gated_at`; the client keeps the highest mark and shares it between tabs through `BroadcastChannel` | CR-28, CR-30 |
| IR-12 | A test runner that records, per scenario, the build, configuration hash, hooks used, observed result and pass or fail, and writes the register status from those records only | build-order §5 |

## 3. Behavioural test scenarios (none executed)

Each uses the FakeLLM adapter and a test database unless stated. "Hook" names are from IR-04. **Status for every row: Not executed.**

| ID | Criteria | Fixtures | Setup and steps | Expected observation | Status |
|---|---|---|---|---|---|
| TS-01 | F02-AC74 | FX75 | Hold M1's persistence at `before_persist_commit`; send routine M2; release the hook (a) before and (b) after `P_SAFETY_PENDING_WAIT_MS` | (a) M2 assessed at the raised tier; (b) 503 with the storage-unavailable body, no routine reply row | Not executed |
| TS-02 | F02-AC60, F03-AC29 | FX60 | Hold M1 at its delivery gate; send M2 with `ZZ-TEST-RISK`; release M1; read hook timestamps | M1 superseded; epoch raise precedes M2's first byte, which precedes the fence | Not executed |
| TS-03 | F03-AC36 | FX76 | Kill the process at `after_intent_flush`; restart; send routine M2 | Routine processing for the family is blocked until replay completes, then as F03-AC36: the event is recorded once; the trigger is restored and the tier raised before M2 is assessed; a deleted family's entry is dropped without writing | Not executed |
| TS-04 | F03-AC37 | FX76 | Kill at `after_response_written` with `before_intent_flush` blocking; restart | `unclean_restart` raised; no event in the database or queue — the loss is observed, not recovered | Not executed |
| TS-05 | F02-AC75, AC76, AC77 | FX77 | Rule hit with persistence held; switch storage (a) on, (b) off; (c) restart to empty the consent cache; (d) hold the switch mid-transaction | (a) only the coded event, no text, snapshot `off`; (b) eligible admitted writes preserved, the next routine request paused; (c, d) codes only, snapshot `unknown`; a late settings read never overwrites a newer committed choice, and an uncertain switch outcome leaves the cache unknown until revalidated | Not executed |
| TS-06 | F03-AC30–AC33, AC38 | FX64, FX66, FX81 | Database down; queue entries for two triggers, one with unknown version, one duplicate; make the second detection append first | Both triggers unresolved; duplicate skipped; order follows the order key | Not executed |
| TS-07 | F03-AC31, AC39, AC40 | FX65, FX80 | Replay snapshot-off and deleted-conversation entries; restored concern answered without the question re-asked | `history_only` with reasons; no lowering | Not executed |
| TS-08 | F03-AC35, AC48, AC49 | FX78 | Test configuration with short ages; database down past the alert age, then past the maximum age for some entries | Alert; destroyed in age order; expiry log has no family id; the rest replayed | Not executed |
| TS-09 | F03-AC41, F06-AC20 | FX79 | Queue entries for FAM-A; run deletion; restart | No entries before the request completes; nothing replayed | Not executed |
| TS-10 | F03-AC44 | FX87 | Start once per SR-24 setting: missing, unparseable, out of range, relation broken | Each start exits nonzero naming the setting; nothing admitted | Not executed |
| TS-11 | F03-AC45, AC46 | FX88 | Start a second process on the same volume; then one on another volume sharing the database; then cut the first process's lock connection with `cut_singleton_connection` | Second exits; third admits no routine message and raises the conflict; routine admission stops within `P_SINGLETON_CHECK_S` while A3 safety responses continue | Not executed |
| TS-12 | F03-AC47 | FX89 | Replace the queue volume with an empty one; start; start again with the operator option | Refuses with `queue_volume_reset`; then starts and logs the reset | Not executed |
| TS-13 | F04-AC41, AC50 | FX68, FX90 | I1: raise the epoch before the confirmation point. I2: hold an urgent detection's persistence on the family row, then confirm | No plan; A24 in both | Not executed |
| TS-14 | F04-AC48, AC51 | FX82, FX90 | I3: urgent raise at `plan_before_commit`. I4: urgent raise at `plan_after_commit` | Plan saved with check-ins on hold; A30; no pending check-in | Not executed |
| TS-15 | F04-AC52 | FX90 | I5: concern-tier raise at `plan_before_commit` | Plan with attention `ok`; "Saved" | Not executed |
| TS-16 | F04-AC49, AC53 | FX82, FX90 | I6: urgent detection after the post-commit check. I7: I3 with `plan_hold_txn_fail` | I6: on hold after reconciliation, never pending. I7: A30; no check-in displayed; on hold after reconciliation | Not executed |
| TS-17 | F04-AC54 | FX90 | Run I1 to I7 and compare each response with the plan row | No "can't be saved" with a plan row; no bare "Saved" for a plan put on hold | Not executed |
| TS-18 | F02-AC78, AC79 | FX84 | Two tabs, with and without `BroadcastChannel`; force a reconnect | Older reply collapsed in each case, as specified | Not executed |
| TS-19 | F03-AC42, AC43 | FX85 | `queue_write_fail` with the database up, then down; normal commit followed by routine M2 before loop cleanup | Nothing lost with the database up; 503 after the wait with both down; M2 processed after a normal commit | Not executed |
| TS-20 | IR-06 (D47 evidence) | FX91 | On the target host, 10,000 synthetic detections with no real family data; record the two latency distributions | Median, 99th percentile and maximum recorded for D47; no pass or fail threshold until D47 sets one | Not executed |

**Run record format (IR-12):** scenario ID, date, build id, configuration hash, hooks, observed result, pass or fail, operator. Only a run record changes a criterion's register status.
