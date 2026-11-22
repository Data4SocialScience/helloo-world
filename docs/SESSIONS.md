# Session design — who works where in Claude Code

Status: DRAFT, coordination section added 2026-11-22 (§1a). Works with `AGENTS.md`, signed 2026-11-22 (founder record 4: MVP development approved; stack and release not approved). Commands are for PowerShell on Windows, run from the repository root `parvarish`.

## 1. The six roles

| Role | Runs as | Writes | Never writes | Purpose |
|---|---|---|---|---|
| **You (founder)** | — | Approvals in `docs/spec/decisions.md` and the pull requests | — | Choose the task, approve contracts, schemas and reserved decisions, merge |
| **Backend owner** | `claude --worktree be-<task> --agent backend-owner` | `backend/`, `api/openapi.yaml` (contract pull requests only), `prompts/`, `content/seed/`, `evalsets/` | `web/`, `docs/spec/` | Builds the API, database, safety route, jobs |
| **Frontend owner** | `claude --worktree fe-<task> --agent frontend-owner` | `web/` | `backend/`, `api/`, `docs/spec/` | Builds the React client against the approved contract |
| **Backend evaluator** | `claude --worktree "#<PR>" --agent backend-evaluator` | Nothing in the repository; writes its review in the pull request | Any file | Reviews backend pull requests against the brief, the specification and the blockers |
| **Frontend evaluator** | `claude --worktree "#<PR>" --agent frontend-evaluator` | Nothing in the repository; writes its review in the pull request | Any file | Reviews frontend pull requests: contract, copy, accessibility, safety display rules |
| **Integration and test runner** | `claude --worktree qa-<task> --agent qa-runner` | `e2e/`, run records | `backend/app/`, `web/src/`, `docs/spec/` | Runs the cross-stack scenarios (`verification.md` §3) and records results |

Independent review sits outside Claude Code: bring each evaluator report and pull request to the Claude project chat for a specification review. Changes touching safety, permissions, deletion, retention or prompts **always** go there before you merge.

The two evaluator roles exist so that work is never graded by the session that wrote it. An evaluator always starts a **fresh session** and never reads the author's conversation.

## 1a. Coordination: who does what between the roles

No new role is added. Coordination is the **founder's** role, carried out on the founder's behalf by the **coordinator**: the main Claude Code session the founder talks to. The coordinator organises the work. It does not decide, approve, merge, deploy or buy.

### What the coordinator does, and what stays with the founder

| Job | Coordinator (main session) | Founder |
|---|---|---|
| Choose the next task | Proposes the next brief whose dependencies are done (Technical Design §7 order; `docs/spec/build-order.md`) | Issues the brief into `docs/briefs/` (founder record 4 approves MVP development; each brief is still issued one at a time) |
| Launch the backend and frontend owners | Creates each owner's branch and worktree, starts the session (§5) with the brief and the file list it owns, and gives it nothing from its own conversation beyond the brief | — |
| File ownership | Assigns it per task using the table below; never lets two sessions write the same file at once (`AGENTS.md` §7.4) | Resolves a conflict the coordinator cannot |
| Independent review | Requests the evaluator for every pull request, in a **fresh** session on a read-only worktree at the pull request's commit; sends findings back to the owner; repeats until "Solid" or "Strong" | Reads the verdict; names the human reviewer for safety, permissions, deletion, retention or prompts |
| QA evidence | After the founder merges, starts the test runner on merged `main`; collects its run records into `run-records/` and runs `make register-status` | — |
| Status report | After each step, reports: which agents ran, task and branch, commit, commands run with results, review findings, open problem reports | — |
| Approvals, merges, deployments, purchases | **Never.** Prepares the approval request and records the founder's words when given | Approves contracts, schemas, decisions and patches; merges; authorises any deployment or purchase |
| Product code | Does not write it once owners exist; it delegates. (Exception kept as history: the T1 backend part was written by the main session before this section existed and is independently reviewed) | — |

### File ownership

| Path | Owner | Notes |
|---|---|---|
| `backend/`, `prompts/`, `content/seed/`, `evalsets/` | Backend owner | |
| `api/openapi.yaml`, `backend/migrations/` | Backend owner, **contract pull request only** | Founder approves before code |
| Provider integration for the database, sign-in and API host (Supabase, if chosen; `render.yaml` or `fly.toml`) | Backend owner | A separate specialist is proposed only if the work outgrows one owner (see below) |
| `web/`; web hosting configuration (`netlify.toml`, if chosen) | Frontend owner | |
| `Makefile`, `.github/workflows/` | Shared: the backend owner by default; the frontend owner adds the web targets and the web CI job | The coordinator hands the file to one owner at a time |
| `e2e/`, `run-records/` | Test runner | Run records are evidence; nobody edits them by hand |
| `docs/SESSIONS.md`, `docs/proposals/`, `docs/briefs/` status lines | Coordinator | Briefs themselves are issued by the founder |
| `docs/spec-change-log.md` | Any role may add a row | The founder approves the entry |
| `AGENTS.md`, `docs/spec/decisions.md` approvals | Founder (the coordinator records the founder's own words on instruction) | |
| `docs/spec/` | Nobody | Read-only (`AGENTS.md` §8, item 4) |

**Supabase, if selected.** Its integration goes to the **backend owner**: connection settings, token verification, roles beside Supabase's own, and closing its automatic REST API. A separate specialist is proposed only if two or more tasks in a row are blocked on Supabase work the backend owner cannot finish within its task, or if the founder wants Supabase changes reviewed apart from backend code. Neither is true today.

### Worktrees and branches

| Session | Branch | Worktree (under `.claude/worktrees/`, ignored by git) |
|---|---|---|
| Backend owner | `t<n>/<short-name>` | `be-t<n>` |
| Frontend owner | `t<n>/<short-name>` (its own branch) | `fe-t<n>` |
| Evaluator | none (detached at the pull request's commit) | `review-t<n>-backend` or `review-t<n>-frontend` |
| Test runner | `qa/t<n>` from merged `main` | `qa-t<n>` |

With no GitHub remote yet, `--worktree "#<PR>"` cannot fetch a pull request. The coordinator then creates the worktree itself:
- `git worktree add <path> <branch>` for an owner;
- `git worktree add --detach <path> <commit>` for an evaluator.

It removes each worktree after the merge.

### How the coordinator starts a role

- **As a separate session** (preferred once Claude Code is opened in `parvarish`, where the roles load from `.claude/agents/`): the commands in §5.
- **As a subagent of the coordinator session:** when the session was opened in a parent folder, the role names are not loaded as agent types. The coordinator then starts a fresh general-purpose agent whose first instruction is to read and follow the role file in `.claude/agents/`. It gives the agent only the brief, the worktree path and the commit, never the coordinator's conversation.

Either way, the agent reports back with: role, task, branch and commit, files changed, commands run with results, findings or problem reports. The coordinator relays that report to the founder unedited in substance.

## 2. One-time setup

1. Follow the **Bootstrap** in `README.md`. A coding agent can do it: git init, move the role files into `.claude/agents/`, the first commit, the validator check, and the remote only if you name it.
2. Sign `AGENTS.md`, then commit the signature.
3. Run `claude` once in `parvarish` and accept the workspace-trust prompt. Worktree sessions refuse to start until you have.
4. Check the roles loaded: type `/agents`, or `@` and look for the five roles.

## 3. The loop for every task

```text
You pick the task brief
   │
   ▼
1. CONTRACT     Backend owner drafts only the contract and schema change → pull request
                Backend evaluator reviews → you approve → merge
   │
   ▼
2. BUILD        Backend owner (be-<task>)  ──┐  in parallel, separate worktrees,
                Frontend owner (fe-<task>) ──┘  both against the merged contract
   │                                          (the frontend uses a mock built from the contract)
   ▼
3. REVIEW       Each pull request → its evaluator, in a fresh session
                Owner fixes → evaluator re-reviews, until "Solid" or "Strong"
                Safety, permissions, deletion, retention or prompts → Claude project chat
   │
   ▼
4. MERGE        You merge (an agent never merges its own work)
   │
   ▼
5. INTEGRATE    Integration and test runner runs the task's scenarios on merged main
                and writes run records; failures go back to step 2 as a problem report
```

Rules:
- The coordinator (§1a) starts every step above except the founder's own (approve, merge), and reports after each one.
- One owner per area. Two sessions never edit the same file at the same time (`AGENTS.md` §7.4).
- `api/openapi.yaml` changes only in a contract pull request (step 1). If the frontend needs a change, the frontend owner writes a problem report and the backend owner makes it.
- An evaluator's verdict is advice. Only you merge.

## 4. Which roles each task needs

| Task | Backend owner | Frontend owner | Evaluators | Test runner |
|---|---|---|---|---|
| T1 repository and stack | Yes: repository, CI, configuration, API skeleton | Yes, after the backend part merges: `web/` skeleton and its CI step | Both | No |
| T2 schemas | Yes | No | Backend | No |
| T3 sign-in, consent, child | Yes | Yes | Both | Yes |
| T4 content and review screen | Yes | Yes (review screen) | Both | Yes |
| T5 model adapter | Yes | No | Backend | No |
| T6 safety route | Yes | Yes (bundled safety lines, urgent-help card) | Both | **Yes**: TS-01 to TS-12, TS-19 |
| T7, T8 understanding and guidance | Yes | No | Backend | Yes |
| T9 messages and Talk | Yes | Yes (Talk screen, CR-28 display rules) | Both | Yes: TS-18 |
| T10 plans and check-ins | Yes | Yes | Both | Yes: TS-13 to TS-17 |
| T11 Journey; T13 deletion; T14 settings | Yes | Yes | Both | Yes |
| T12 evaluation gates | Yes | No | Backend | Yes |

Spikes, such as IR-06, run as a separate backend-owner session on `spike/ir-06` and never merge.

## 5. Starting each session

Replace `<task>` with the task ID, for example `t3`, and `<PR>` with the pull-request number.

| Session | Command | First message |
|---|---|---|
| Backend owner | `claude --worktree be-<task> --agent backend-owner` | `Work on docs/briefs/T<n>.md. Start with the contract step only.` |
| Frontend owner | `claude --worktree fe-<task> --agent frontend-owner` | `Work on the frontend part of docs/briefs/T<n>.md against the merged contract.` |
| Backend evaluator | `claude --worktree "#<PR>" --agent backend-evaluator` | `Review pull request <PR>.` |
| Frontend evaluator | `claude --worktree "#<PR>" --agent frontend-evaluator` | `Review pull request <PR>.` |
| Test runner | `claude --worktree qa-<task> --agent qa-runner` | `Run the scenarios for T<n> on main and record the results.` |

When a session ends, Claude Code asks whether to keep the worktree. Keep it while its pull request is open, and remove it after merging.

The coordinator runs these commands, or starts the same role as a subagent (§1a). Until a GitHub remote exists, replace `"#<PR>"` with a worktree the coordinator creates at the pull request's commit.

## 6. What to do when sessions disagree

- **Evaluator against owner:** the owner either fixes the finding or replies in the pull request with the rule that supports its choice. If they still disagree, you decide, or bring it to the project chat.
- **Frontend against backend:** the contract decides. If the contract is wrong, that is a contract pull request.
- **Anyone against the specification:** a `docs/spec-change-log.md` entry (`AGENTS.md` §8, item 4). Nobody edits `docs/spec/`.
