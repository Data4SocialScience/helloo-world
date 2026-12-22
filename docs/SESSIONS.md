# Session design — who works where in Claude Code

Status: DRAFT, coordination section added 2026-11-22 (§1a). Works with `AGENTS.md`, signed 2026-11-22 (founder record 4: MVP development approved; stack and release not approved). Commands are for PowerShell on Windows, run from the repository root `parvarish`.

## 1. The roles

| Role | Runs as | Writes | Never writes | Purpose |
|---|---|---|---|---|
| **You (founder)** | — | Approvals in `docs/spec/decisions.md` and the pull requests | — | Choose the task, approve contracts, schemas and reserved decisions, authorize each merge |
| **Backend lead** (role file `backend-owner`) | `claude --worktree be-<task> --agent backend-owner` | `backend/`, `api/openapi.yaml` (contract pull requests only), `prompts/`, `content/seed/`, `evalsets/` | `web/`, `docs/spec/` | Plans each backend task; its database builder and API builder implement (record 13) |
| **Frontend lead** (role file `frontend-owner`) | `claude --worktree fe-<task> --agent frontend-owner` | `web/` | `backend/`, `api/`, `docs/spec/` | Plans each frontend task; its frontend builder implements, against the approved contract (record 13) |
| **Backend evaluator** | `claude --worktree "#<PR>" --agent backend-evaluator` | Nothing in the repository; writes its review in the pull request | Any file | Reviews backend pull requests against the brief, the specification and the blockers |
| **Frontend evaluator** | `claude --worktree "#<PR>" --agent frontend-evaluator` | Nothing in the repository; writes its review in the pull request | Any file | Reviews frontend pull requests: contract, copy, accessibility, safety display rules |
| **Database evaluator** | `claude --worktree "#<PR>" --agent database-evaluator` | Nothing in the repository; writes its review in the pull request | Any file | Also reviews any pull request touching migrations, roles, row-level security or Supabase configuration (record 13) |
| **Integration and test runner** | `claude --worktree qa-<task> --agent qa-runner` | `e2e/`, run records | `backend/app/`, `web/src/`, `docs/spec/` | Runs the cross-stack scenarios (`verification.md` §3) and records results |

**Founder record 13 (2026-12-18):** the organisation is one coordinator and three lanes (frontend, backend, content), each with a lead that plans, builders that implement, and fresh evaluators. Builders are subagents the lead starts from prompts in its plan. The content lead, its research and drafting agents, the academic-clinical-expert gate and the milestone auditor run from `E:\parenting_companion_main_repo\.claude\agents\`, outside this public repository. Every lead keeps a handover file at `E:\parenting_companion_main_repo\coordination\roles\<role>\HANDOVER.md`, updated at every stop. The full organisation and its flowchart: `coordination\AGENT-ORGANISATION.md`.

Changes touching safety, permissions, deletion, retention or prompts **always** get a human review before merge (`AGENTS.md` §6).

The two evaluator roles exist so that work is never graded by the session that wrote it. An evaluator always starts a **fresh session** and never reads the author's conversation.

## 1a. Coordination: who does what between the roles

No new role is added. Coordination is the **founder's** role, carried out on the founder's behalf by the **coordinator**: the main Claude Code session the founder talks to. The coordinator organises the work. It does not decide, approve, merge, deploy or buy.

**Operating model: hybrid (founder's decision, 2026-11-23).** The founder starts the owner sessions as visible Claude Code sessions, from **work orders** written by the coordinator (§1b). The coordinator writes the work orders, checks each result (commits, CI, reviews), posts reviews and keeps the records. Evaluators run in a fresh session: the founder may start one from a work order, or the coordinator may start one as a subagent. Use **one coordinator session per task**. A new task starts with a new coordinator session, which reads the open pull requests and their comments as the handover. This keeps every session's context small.

**Updated by founder record 12 (2026-12-17): owners plan their own work.** For each task:
1. The coordinator writes a **task intent** (§1b): what and why, never how.
2. The owner writes the plan, including the prompts for any agents it uses, in `E:\parenting_companion_main_repo\coordination\plans\T<n>-<role>.md`.
3. The coordinator checks the plan once against the rules and reports "fits" or what is out of bounds. It never redesigns the plan.
4. The founder approves the plan in the founder's own words.
5. The owner builds.

The evaluator's findings go straight to the owner, with no new plan. The coordinator never writes product code, technical plans or implementation steps.

### What the coordinator does, and what stays with the founder

| Job | Coordinator (main session) | Founder |
|---|---|---|
| Choose the next task | Proposes the next brief whose dependencies are done (Technical Design §7 order; `docs/spec/build-order.md`) | Issues the brief into `docs/briefs/` (founder record 4 approves MVP development; each brief is still issued one at a time) |
| Launch the backend and frontend owners | Writes the work order (§1b): the logistics (role, branch, worktree, start command, files owned) and a **task intent** as the first message. Checks the owner's plan once against the rules (founder record 12) | Starts the session from the work order, approves the owner's plan in the founder's own words, and tells the coordinator "plan ready" and when the owner reports |
| File ownership | Assigns it per task using the table below; never lets two sessions write the same file at once (`AGENTS.md` §7.4) | Resolves a conflict the coordinator cannot |
| Independent review | At the tiers in founder record 15 (tier 3 changes, and each task's combined work at its end), writes the evaluator's work order or starts the evaluator as a subagent, always in a **fresh** session at the pull request's commit. Posts the review on the pull request, writes the owner's fix work order, and repeats until "Solid" or "Strong" | Starts the evaluator session when given a work order; reads the verdict; names the human reviewer for safety, permissions, deletion, retention or prompts |
| QA evidence | After the founder merges, writes the test runner's work order; collects its run records into `run-records/` and runs `make register-status` | Starts the test-runner session |
| Status report | After each step, reports: which agents ran, task and branch, commit, commands run with results, review findings, open problem reports | — |
| Approvals, deployments, purchases | **Never.** Prepares the approval request and records the founder's words when given | Approves contracts, schemas, decisions and patches; authorises any deployment or purchase |
| Merges | Merges without asking when founder record 9's conditions hold: CI green at the head commit, a fresh evaluator's Solid or Strong verdict where founder record 15 requires one, and any required human review done. Quotes record 9 on the pull request, merges with a merge commit and logs it. (Record 9 replaced record 5's per-pull-request authorization) | Sets the merge rules; may merge any pull request personally |
| Product code and technical plans | Never writes product code, tests, technical plans or implementation steps, and never writes the prompts for an owner's agents (founder record 12). (Kept as history: the T1 backend part was written by the main session before this section existed, and is independently reviewed) | — |

### File ownership

| Path | Owner | Notes |
|---|---|---|
| `backend/`, `prompts/`, `content/seed/`, `evalsets/` | Backend owner | |
| `api/openapi.yaml`, `backend/migrations/` | Backend owner, **contract pull request only** | Founder approves before code |
| Provider integration for the database, sign-in and API host (Supabase; the VPS deployment configuration, founder record 14, which replaces `render.yaml` when the first deploy is built) | Backend owner | A separate specialist is proposed only if the work outgrows one owner (see below) |
| `web/`; web hosting configuration (`netlify.toml`, if chosen) | Frontend owner | |
| `Makefile`, `.github/workflows/` | Shared: the backend owner by default; the frontend owner adds the web targets and the web CI job | The coordinator hands the file to one owner at a time |
| `e2e/`, `run-records/` | Test runner | Run records are evidence; nobody edits them by hand |
| `docs/SESSIONS.md`, `docs/proposals/`, `docs/briefs/` status lines | Coordinator | Briefs themselves are issued by the founder |
| `docs/spec-change-log.md` | Any role may add a row | The founder approves the entry |
| `AGENTS.md`, `docs/spec/decisions.md` approvals | Founder (the coordinator records the founder's own words on instruction) | |
| `docs/spec/` | Nobody | Read-only (`AGENTS.md` §8, item 4) |

**Supabase.** Its integration is planned by the **backend lead**: connection settings, token verification, roles beside Supabase's own, and closing its automatic REST API. Since founder record 13, the lead's **database builder** implements migrations, roles, row-level security and Supabase configuration, and the **database evaluator** reviews them in addition to the backend evaluator.

### Worktrees and branches

| Session | Branch | Worktree (under `.claude/worktrees/`, ignored by git) |
|---|---|---|
| Backend owner | `t<n>/<short-name>` | `be-t<n>` |
| Frontend owner | `t<n>/<short-name>` (its own branch) | `fe-t<n>` |
| Evaluator | none (detached at the pull request's commit) | `review-t<n>-backend` or `review-t<n>-frontend` |
| Test runner | `qa/t<n>` from merged `main` | `qa-t<n>` |

The GitHub remote exists (`origin`, `Data4SocialScience/helloo-world`, public since 2026-12-16: `AGENTS.md` founder record 8), so `claude --worktree "#<PR>"` can check out a pull request for an evaluator. If a worktree must be made by hand:
- `git worktree add <path> <branch>` for an owner;
- `git worktree add --detach <path> <commit>` for an evaluator.

Each worktree is removed after its pull request merges.

### How roles are started

- **Founder-started session (the default for owners and the test runner):** open a terminal **in the `parvarish` folder**, so the roles load from `.claude/agents/`. Then run the command from the work order (§5).
- **Handover (founder record 13):** a lead session starts by reading its role file, `coordination\roles\<role>\HANDOVER.md`, its plan and the end of its log, and updates the handover at every stop.
- **Coordinator subagent (allowed for evaluators):** the coordinator starts a fresh agent whose first instruction is to read and follow the role file. It gives the agent only the brief, the worktree path and the commit, never the coordinator's conversation. A subagent stops if the app closes; the coordinator then resumes it from its saved transcript.

Either way, the agent reports with: role, task, branch and commit, files changed, commands run with results, findings or problem reports. The founder passes an owner's report to the coordinator (paste it, or say "done"; the coordinator reads the commit and the pull request itself). The coordinator never relays a report as fact without checking the commit and CI.

## 1b. Work orders

A work order is the coordinator's instruction for one session. Each one is short enough to paste, and has these fields:

```text
WORK ORDER <task>-<n>
Role:          backend owner | frontend owner | backend evaluator | frontend evaluator | test runner
Task:          T<n> <part>, brief docs/briefs/T<n>.md
Branch:        t<n>/<short-name> (evaluator: pull request #<PR>, read-only)
Start:         in a terminal opened in the parvarish folder:
               claude --worktree <name> --agent <role>
First message: the task intent (below), never implementation steps
Plan:          E:\parenting_companion_main_repo\coordination\plans\T<n>-<role>.md, written by the owner
Owns:          <files and folders this session may change; everything else is read-only>
Done when:     <commit pushed, pull request opened or updated, CI result, report given>
Then:          tell the coordinator "<task>-<n> done" (and paste the report if there is one)
Do not:        merge, deploy, buy, or change files outside "Owns"
```

**Task intent** (the first message, founder record 12). Short, in plain words:
- **Goal:** what the task achieves, and why it matters to parents.
- **Sources:** the brief, and the decisions and records that apply, by ID.
- **Must hold:** the rules that cannot bend for this task.
- **Done when:** the outcome and its evidence.
- **Out of scope:** what not to do.
- **First step:** "Write your plan to the plan file, then stop with 'plan ready'."

It never names files to edit, functions, libraries or implementation steps. Those are the owner's plan. A **fix work order** after a review only points to the evaluator's findings on the pull request, and needs no new plan.

Rules for work orders:
- One work order per session, and a new session for each evaluator review.
- The first message names the brief and, where they exist, the review or findings to act on. It never pastes the coordinator's conversation.
- If the worktree command creates a branch with another name, the first message tells the session to rename it with `git branch -m <name>`.
- The coordinator numbers work orders per task (`T1-1`, `T1-2`, …) and lists them, with their outcomes, in the task's pull request.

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
0. PLAN         Each owner writes its plan from the coordinator's task intent;
                the coordinator checks it against the rules; you approve it (record 12)
   │
   ▼
1. CONTRACT     Backend owner drafts only the contract and schema change → pull request
                Backend evaluator reviews → you approve → merge
   │
   ▼
2. BUILD        Backend lead (be-<task>)  ──┐  in parallel, separate worktrees, both against
                Frontend lead (fe-<task>) ──┘  the merged contract; each lead's builders implement
   │                                          (the frontend uses a mock built from the contract)
   ▼
3. REVIEW       By risk (founder record 15), one fresh evaluator each time:
                tier 3 changes before merging; each task's combined work at its end
                Owner fixes → coordinator checks them against the findings
                Migrations, roles, RLS or Supabase config → the database evaluator
                Safety, permissions, deletion, retention or prompts → human review (AGENTS.md §6)
   │
   ▼
4. MERGE        The coordinator merges under founder record 9 (CI green,
                Solid or Strong verdict, required human review done); owners never merge
   │
   ▼
5. INTEGRATE    Integration and test runner runs the task's scenarios on merged main
                and writes run records; failures go back to step 2 as a problem report
```

Rules:
- The coordinator (§1a) organises every step above and reports after each one. Approving plans, contracts, schemas and decisions is the founder's.
- One owner per area. Two sessions never edit the same file at the same time (`AGENTS.md` §7.4).
- `api/openapi.yaml` changes only in a contract pull request (step 1). If the frontend needs a change, the frontend owner writes a problem report and the backend owner makes it.
- An evaluator's verdict is advice. Merges follow founder record 9; you set the merge rules.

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

The database evaluator joins the backend evaluator on any task whose pull request touches migrations, roles, row-level security or Supabase configuration: T2 always, and T3, T4, T10, T11 and T13 where they do.

Spikes, such as IR-06, run as a separate backend-owner session on `spike/ir-06` and never merge.

## 5. Starting each session

Replace `<task>` with the task ID, for example `t3`, and `<PR>` with the pull-request number.

| Session | Command | First message |
|---|---|---|
| Backend owner | `claude --worktree be-<task> --agent backend-owner` | `Work on docs/briefs/T<n>.md. Start with the contract step only.` |
| Frontend owner | `claude --worktree fe-<task> --agent frontend-owner` | `Work on the frontend part of docs/briefs/T<n>.md against the merged contract.` |
| Backend evaluator | `claude --worktree "#<PR>" --agent backend-evaluator` | `Review pull request <PR>.` |
| Frontend evaluator | `claude --worktree "#<PR>" --agent frontend-evaluator` | `Review pull request <PR>.` |
| Database evaluator | `claude --worktree "#<PR>" --agent database-evaluator` | `Review pull request <PR>.` |
| Test runner | `claude --worktree qa-<task> --agent qa-runner` | `Run the scenarios for T<n> on main and record the results.` |

When a session ends, Claude Code asks whether to keep the worktree. Keep it while its pull request is open, and remove it after merging.

The founder runs these commands from a work order (§1b), in a terminal opened in the `parvarish` folder. The coordinator may start an evaluator as a subagent instead (§1a).

## 6. What to do when sessions disagree

- **Evaluator against owner:** the owner either fixes the finding or replies in the pull request with the rule that supports its choice. If they still disagree, you decide, or bring it to the project chat.
- **Frontend against backend:** the contract decides. If the contract is wrong, that is a contract pull request.
- **Anyone against the specification:** a `docs/spec-change-log.md` entry (`AGENTS.md` §8, item 4). Nobody edits `docs/spec/`.
