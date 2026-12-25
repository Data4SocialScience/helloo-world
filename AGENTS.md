# AGENTS.md — rules for every coding agent

**Status: SIGNED. Development of the documented web-pilot MVP is approved (record 4 below). Stack and provider selection and production release are not approved.** Until signed, an agent may read this file but must not start a task.
Approved by: Founder (approval given in the founder's own words in chat; recorded by the coding agent on the founder's instruction)  Date: 2026-11-22

> **★ PURPOSE: WE ARE BUILDING A COMMERCIAL APP THAT MUST BE GENUINELY STRONG FOR PARENTS (founder record 10).** The pilot is the first step towards a commercial product, not a research demo or a one-off study. Judge every task, card and decision by whether it makes the app more useful and trustworthy for real parents. Do not deviate from this.

**Scope of the first approval (2026-11-22, kept as history; widened by record 4).** It authorized T1 foundation work only. It did **not** approve D46–D49, any other open decision, any patch, any later task, or release.

### Founder records (2026-11-22)

1. **Blueprint draft status.** `docs/blueprint.md` is draft v2.1 and says it is "not yet ready to build from". T1 foundations may proceed anyway: the repository, the pipeline, the `/health` contract stub, the configuration loader, the queue-volume start-up and the test and run-record frameworks. This record does not let any product feature be built from the draft Blueprint.
2. **Windows correction confirmed.** The founder confirms the correction to `docs/spec/tools/` for UTF-8 and path separators, and the `.gitattributes` that keeps LF line endings (`docs/spec-change-log.md`, entry dated 2026-11-19; commit `4fdd696`).
3. **Clarifications.** §6 now says that the defaults §2 explicitly permits are exceptions to its stop rule. §4.4 now says that initial T1 setup is exempt from running the Makefile commands T1 must create.

### Founder record 4 (2026-11-22): MVP development approved

The founder's words: "I approve development of the documented web-pilot MVP, following its task briefs and dependencies. This approves the development scope; final stack/provider selection and production release remain separate decisions."

| Approved | Not approved by this record |
|---|---|
| Developing the first release in Technical Design §1 (tasks T1–T14, §7), one task at a time (since founder record 18, 2026-12-25: in parallel when tasks don't affect each other), each from its brief in `docs/briefs/` and only once the tasks it depends on are done (§7 task order; `docs/spec/build-order.md`) | Final stack and provider selection. Render and Auth0 (T1 proposal A5, A6, approved earlier the same day) are now **provisional**, pending the stack review (`docs/proposals/stack.md`) |
| Feature work under the draft Blueprint, within those briefs. This replaces the limit in record 1 for MVP tasks | Production release, deployment to any environment real families use, and any purchase of services |
| | Any decision ID. D46–D49, D32 and every other open decision in `docs/spec/decisions.md` remain open; approval is recorded there by ID only |
| | Any patch (`Pnn`) or change-log entry |

Unchanged by this record: every contract and schema change still needs a person's approval before code (§5); every change touching safety, permissions, deletion, retention or prompts still needs a human reviewer before merge (§6); nothing merges or deploys without the founder's authorization; agents never approve or merge their own work.

### Founder record 5 (2026-11-23): who performs a merge

The founder's words: "you'll ask me but merge yourself".

- **The coordinator** (`docs/SESSIONS.md` §1a) performs a merge, but only after the founder authorizes **that specific pull request**, in the founder's own words, in chat. Before asking, the coordinator states:
  - the pull request;
  - its head commit;
  - its review verdict;
  - its CI result;
  - its human reviewer, where §6 requires one.

  The coordinator quotes the founder's words in the pull request and then merges with a merge commit.
- **The decision to merge stays the founder's.** An authorization covers one pull request at its stated head commit. Any later commit needs a new authorization. "Continue" or a general approval is never authorization to merge.
- **A pull request that needs a human reviewer** (§6) is not merged until the reviewer is named and has reviewed it.
- **Owners never merge.** An agent never merges on its own decision. Where the coordinator itself wrote code in a pull request, it says so when asking, and the founder may choose to merge that one personally.
- **Unchanged:** nothing deploys without the founder's separate authorization.

### Founder record 6 (2026-11-23): stack decisions S1–S4

The question asked: "Approve S1–S4: GitHub, Supabase (database and sign-in), Render (API, disk, worker, web)?" The founder's words: "Yes, approve S1–S4".

| ID | Decision |
|---|---|
| S1 | **GitHub**, a private repository with GitHub Actions, for source control and CI |
| S2 | **Supabase** for Postgres (with `pgvector` and row-level security) and for parent sign-in. The free tier is for development, with synthetic data only. Supabase Pro is planned before real families, which needs the release decision |
| S3 | **Render static site** for the web client. This replaces Netlify, which was proposed in `docs/proposals/stack.md` |
| S4 | **Render**, a paid web service with a persistent disk, for the FastAPI API and its safety queue, and a Render background worker for the jobs worker. Paid only from the first deployment |

- **Superseded, with their history kept** (`docs/proposals/T1.md` A5, A6; `docs/proposals/stack.md`): Auth0, Render Postgres, Netlify, and Fly.io as a staging host.
- **S3 and S4 were superseded on 2026-12-21 by founder record 14:** our own VPS replaces Render.
- **The backend stays the FastAPI service.** Supabase holds data and sign-in, and the browser talks only to FastAPI. (Since founder record 17, 2026-12-25: except for sign-in.)
- **Not decided by this record:**
  - S5, the region, which needs the pilot countries (D01) and the legal reviewer;
  - any purchase, account creation or deployment, each needing the founder's separate authorization;
  - the production release;
  - every decision ID (D46–D49, D32 and the rest stay open).
- **Provider-specific changes follow the tasks that own them.** For example, `render.yaml` loses its database block, and the Supabase connection and sign-in work lands in T2, T3 and T6.

### Founder record 7 (2026-12-16): T2 decisions, storage required, people, content process

**Decisions,** in the founder's own words (details in `docs/spec/decisions.md` §2):

| ID | Founder's words | Effect |
|---|---|---|
| D08 | "D08, approve" | APPROVED: a parent may accept a step as a plan without creating a goal |
| D32 | "D32, approve" | APPROVED by the founder. Engineering-lead and legal confirmation still needed before launch. Deletion is never switched off; the founder's note about control concerns the storage switch (D10) |
| Storage required | "Yes, storage required" | For the pilot, the app runs only with storage on (`docs/spec-change-log.md`, 2026-12-16). D13 is superseded for the pilot, and D10 narrows to the turn-off flow |
| P07 | "p07, correct" | APPROVED: T2 builds all three schemas |
| P09 | "p09, approve" | APPROVED; its storage-off rows lapse with storage required |
| P12 | "p12, approve" | APPROVED: `reply_context` stores record versions |
| P05 | (explained, not yet decided) | Still open; T2 marks the `cancelled` job state as pending |

**People:**
- **Clinical reviewer:** George, named by the founder. He approves the safety protocol, every safety message, and behaviour and mental-health content. No AI agent replaces this approval.
- **Engineering lead:** not yet named. Needed to co-approve D32 and the SR-24 budget defaults (`docs/spec-change-log.md`, P3).
- **Human reviewer for PR #6:** not yet named.

**Content process:** content lives outside this repository, and nothing here changes the rules in §3.
- Cards, sources and the backlog are drafted in the content workbook and the content agent pack. Approved content reaches the app only through T4 (`docs/spec-change-log.md`, the 2026-11-29 draft importer).
- The SPICES codebook v0.2 (6 areas, 22 facets) was approved by the founder on 2026-11-30 ("Approve v0.2"). It is held in the content pack, and the T7 brief will cite it.
- AI agents draft and check content. An "academic-clinical-expert" agent gates each content batch before it enters the content pack as Draft. That gate is not clinical approval.

**Not decided by this record:** P05; the turn-off flow under D10; S5 and D01; IR-04; IR-06; moving `P_MAX_BODY_BYTES` to T9; D15 and D17 (before T4); D33 and D40 (before T3); D46–D49; any deployment or purchase.

### Founder record 8 (2026-12-16): the repository is public until 31 December 2026

The founder renamed the repository to `Data4SocialScience/helloo-world` and made it **public**, so that GitHub Actions runs without a paid minutes allowance. The coordinator explained what this exposes. The founder's words: "Keep it public", then "i will make it private on 31st december again".

- **It is temporary.** The founder plans to make the repository private again on **31 December 2026**. CI will stop then unless the GitHub Actions billing or spending limit is fixed first (organisation settings, Billing and plans). Everything pushed before that date stays in anyone's copy made while it was public.

- **This replaces the "private repository" in S1 (founder record 6).** The rest of S1 is unchanged. The proposals keep their original wording as history.
- **Rules that follow, for every agent:**
  - Never commit secrets, credentials, tokens, `.env` files, or real or production configuration values.
  - Never commit real family data, personal data, or content text (cards, sources, the backlog), which stays in the content workbook and pack.
  - Write people's roles, not their personal details. Commits use the GitHub no-reply address, never a personal email.
  - Treat the repository as readable by anyone, competitors and people probing the safety design included.
- **Checked on 2026-12-16:** no secrets or credential files anywhere in the history. A personal email appears on earlier commits and stays in their history.
- **Not decided by this record:**
  - **A licence.** With no licence file, all rights stay reserved: public is not open source.
  - **Whether the clinical reviewer agrees to be named publicly** (founder record 7). Until confirmed, prefer "the clinical reviewer" in new text.

### Founder record 9 (2026-12-16): the coordinator merges without asking; every agent keeps a log

The founder's words: "Yes, you can merge every without asking every time."

- **This replaces the per-pull-request authorization in founder record 5.** The coordinator may merge any pull request without asking, when all of these hold:
  - CI is green at the head commit;
  - for code, a fresh evaluator's verdict is Solid or Strong (narrowed on 2026-12-21 by founder record 15: tier 3 changes and a task's last pull request);
  - any human review that `AGENTS.md` §6 or TD §7 requires (safety, permissions, deletion, retention, prompts) has been done by the named reviewer. (Since founder record 16, 2026-12-23: these human reviews are deferred to the end-to-end audit before launch and no longer block a merge.)
- **Unchanged:**
  - owners and other agents never merge;
  - nothing deploys, and no account or purchase is made, without the founder's separate authorization;
  - decisions and approvals still need the founder's own words.
- **The coordinator reports every merge** (pull request, head commit, CI result, review verdict) in its log and its next status report.
- **Every agent keeps a log** at `E:\parenting_companion_main_repo\coordination\logs\<role>.md`, outside this public repository. After each exchange with the founder or the coordinator, it records the date, what was asked, what it did, decisions in the founder's own words, and anything left open. The log is what lets a fresh session of the same role take over. Each role file says so.

### Founder record 10 (2026-12-16): the app is a commercial product, strong for parents

The founder's words: "we are developing an app. It has to be commercialized. It has to have a very strong, like it should be very strong for the parents. So record this commercial purpose in the app, so that the agents don't deviate from what we are actually building."

- **Purpose.** Parvarish is being built as a commercial app. The web pilot is its first step. Every agent works towards a product that real parents will find useful, trustworthy and worth coming back to.
- **What "strong for parents" means in practice:**
  - a parent gets a practical, appropriate answer quickly, without a long interview;
  - the advice is evidence-based and reviewed, and the app is safe for the family;
  - the experience is polished enough that a parent would choose to keep using it.
- **How agents apply it:**
  - when two approaches both meet the rules, prefer the one that is more useful to parents;
  - report work that would leave parents without a useful answer (for example, content that is held in most conversations) as a problem under §7, rather than treating it as acceptable;
  - do not build research-only features, or drop parent-facing quality, unless the founder asks.
- **Unchanged by this record:**
  - safety, child protection, privacy and clinical review come first. Commercial goals never override §3, §8 or a reviewer's decision;
  - stack and provider selection, pricing, the business model, release, deployment, purchases and accounts all still need the founder's separate decision;
  - the licence is still an open decision (founder record 8). Do not add a licence file, open-source or otherwise, without the founder's decision.

### Founder record 11 (2026-12-17): clinical approval is the final gate before release, not a gate on development; keep the architecture and docs modular

The founder's words, with the reviewer's name replaced by the role (founder record 8): "So I think that you should keep the app architecture modular and also the docs. So I have told the earlier moderator that the [clinical reviewer]'s approval should not be any blocker. Everything the agent is done and simulation, we should consider it done. And because we are building it parallel, once the architecture is finalized, I can work on vetting everything from an expert psychologist clinical. So now consider the simulation or the AI based analysis as final and authentic, and but this should be a separate doc that should record it, and just remind me when we have completed the app." Then, asked whether to record it here: "Yes, add the record".

- **No development task waits for clinical approval.** Agents build and test against Draft content and placeholders, as the rest of this file already requires.
- **The AI analyses are the accepted basis for development.** That covers the content-eligibility simulation and the audits of the plan and the pipeline. They are kept outside this repository, because they are confidential. They are not clinical approval, and nothing labels them as such.
- **Clinical vetting comes once the app is complete.** An expert clinical psychologist (the clinical reviewer, or another the founder names) vets the safety protocol and messages, the card conditions and questions, every card, and the wording parents see. The coordinator reminds the founder when the app is complete, using the checklist kept with the coordination records.
- **Modular architecture and docs.** Build clinical rulings as reviewed data or configuration that the code reads, not as code. That covers which facts hold a card, the question wording and the fact names. A later clinical ruling must then need no rebuild. Keep each document focused on one subject, so that a change lands in one place. Contracts and schemas for this still need approval before code (§5).
- **Unchanged:**
  - every rule in §3, including advice only from published, reviewed content, and placeholders never reachable with `ALLOW_PLACEHOLDERS` off;
  - the human code reviewer for changes touching safety, permissions, deletion, retention or prompts (§6). That is engineering review, not clinical review;
  - no real family uses the app, and nothing is released or deployed, before the clinical vetting and the founder's separate release decision (records 4 and 6);
  - "one task at a time" (record 4). Running the development and clinical tracks side by side is not permission to run tasks in parallel. (Replaced by founder record 18, 2026-12-25.)

### Founder record 12 (2026-12-17): the coordinator coordinates; owners plan their own work

The founder's words: "Actually, please record this that you are the coordinator, so define specific responsibility of the coordinator. I don't want the coordinator to involve in the development or other things. What I want, if if I want some front end changes, so you will actually give high level prompt, not specified to the micro level, to the front end and ask the front end to write the prompt for the agents. Similarly, if you want something changed in the back end, so technically you should ask the backend agent to come up with a good plan. I will share the plan with you once approved, then I will share that with the agent. But I have seen that if the coordinator decides what to give to the agents, front end and back end agents, the quality of the work it falls down." The coordinator proposed a refined version of this model. The founder's words: "Record the refined model".

**Why:** an owner holds the code in its context, and the coordinator does not. When the coordinator decides the details, the owner builds the coordinator's guesses, and quality falls.

**The loop for each task** (details in `docs/SESSIONS.md` §1a and §1b):
1. **Task intent.** The coordinator writes a short task intent: the goal and why it matters to parents, the brief and the decisions that apply, the rules that cannot bend, what done looks like, and what is out of scope. It never says how to build anything.
2. **Plan.** The owner plans in its own session. The plan names the subtasks, the files, the tests, the decisions it needs and the risks, plus the prompts for any agents the owner uses. The owner saves it at `E:\parenting_companion_main_repo\coordination\plans\T<n>-<role>.md`, outside this public repository, and stops with "plan ready".
3. **Rules check.** The coordinator checks the plan once, against the brief, this file, the open decisions and the other owner's files. It reports "fits", or lists what is out of bounds. It does not redesign or rewrite the plan: the owner revises it.
4. **Approval.** The founder approves the plan in the founder's own words, recorded in the plan file, and tells the owner to build.
5. **Build.** The owner builds to the plan. A change of substance is written into the plan file and named in the pull request.
6. **Review and merge.** A fresh evaluator reviews each pull request (since founder record 15: only tier 3 changes, plus one review of each task's combined work at its end). The evaluator's findings go straight to the owner, with no new plan and no approval round. The coordinator merges under record 9.

**Founder approval is needed only** for each task's plan, and for the contract and schema step (§5). It is not needed for fixes made from an evaluator's review.

**What the coordinator does:**
- writes task intents and work-order logistics: role, branch, worktree, start command and files owned;
- checks plans against the rules, once;
- checks commits, CI and review verdicts, and merges under record 9;
- keeps the backlog of milestones and tasks (each task's subtasks come from the owner's approved plan), the decision list, the logs and the handover;
- sends content batches to the academic-clinical-expert agent;
- reports status, and reminds the founder when the app is complete (record 11).

**What the coordinator never does:**
- write product code or tests;
- write technical plans, or the prompts for an owner's agents;
- specify how something is implemented, or choose a technical design;
- approve anything on the founder's behalf.

**Unchanged:** owners and evaluators keep their scopes, the contract-first rule (§5), the human reviewer (§6), record 4's task order and record 9's merge conditions. Nothing is deployed or bought without the founder's separate authorization.

### Founder record 13 (2026-12-18): one coordinator, three lanes, independent checks, a handover file for every lead

The founder's words: "I think we need one coordinator, which is you. The coordinator is only responsible to give top level demands, instructions. It cannot, should not make specific plans. So then we would have a front end. In the front end, you can say manager or coordinator, which will make a plan, and a front end agent will develop that plan, and it will review it. Then comes the backend agent, which is like superbase agent. That is only working with the SQL and the superbase thing. It will make the plan, and again there will be an agent that will implement the changes. [...] So then there would be a psychological and sociological agent, or we can call it the clinical expert agent, and it will make a plan. Then other agent will do the research and implement it. And also, I think we need an evaluator, which does the check things occasionally and come back with its own report. [...] Every agent should maintain its own uh, docs, so that if we initiate a handover of a front-end agent when its context uploads, so it should be a very quick thing". The coordinator proposed a refined version in `E:\parenting_companion_main_repo\coordination\AGENT-ORGANISATION.md`. The founder's words: "Record it".

**Why:** planning stays with the agent that holds the work in its context (record 12); small builders keep quality high; no agent checks its own work; and a new session of any lead can restart in minutes.

**The structure** (the full organisation, with its flowchart, is in `coordination\AGENT-ORGANISATION.md`, outside this public repository):
1. **Coordinator.** Unchanged from record 12: task intents only, one rules check per plan, merges under record 9.
2. **Three lanes, each with a lead, builders and fresh evaluators.**
   - **Frontend lane.** The frontend lead (role file `frontend-owner`) plans; a frontend builder implements; the frontend evaluator reviews.
   - **Backend lane.** The backend lead (role file `backend-owner`) plans the whole backend task and owns the contract. Two builders implement: a **database builder** that changes only migrations, database roles, row-level security and Supabase configuration, and an **API builder** for the rest. They never edit the same files at once. The backend evaluator reviews every backend pull request; the **database evaluator** also reviews any pull request that touches migrations, roles, row-level security or Supabase configuration. (Since founder record 15: one evaluator per review, chosen by the work, at the tiers that record sets.)
   - **Content lane.** The content lead, a clinical expert agent, plans content batches and runs a research agent and a drafting agent. A **fresh** academic-clinical-expert agent gates each batch into the content pack as Draft. The content lead never gates its own batches, and no agent gives clinical approval. Content roles live outside this public repository.
3. **Builders** are subagents started by their lead from prompts the lead writes in its plan (record 12). They implement only their part, report to the lead, and keep no state.
4. **Milestone auditor.** At each milestone exit, or when the founder asks, an independent agent reviews the plan, the product, the risks and the market, and changes nothing. Its report stays outside this repository and is listed in `coordination\REVIEWS.md`.
5. **Handover files.** Each lead keeps `E:\parenting_companion_main_repo\coordination\roles\<role>\HANDOVER.md` with six headings: now; plan; decisions; next three actions; traps; last updated. It is updated at every stop (plan ready, pull request opened, each round of fixes, task done), and a stop is not complete until it is updated. A new session of the role reads its role file, that file, its plan and the end of its log, then continues. Builders and evaluators start fresh by design.

**Founder approval is still needed** for each task's plan and for the contract and schema step (§5), as in record 12.

**Unchanged:** record 4's one task at a time (until founder record 18, 2026-12-25); the human reviewer for safety, permissions, deletion, retention and prompts (§6); record 9's merge conditions; record 11's clinical vetting before any family use or release; nothing is deployed or bought without the founder's separate authorization. The role files `backend-owner` and `frontend-owner` keep their names so that running work is not disrupted.

### Founder record 14 (2026-12-21): our own VPS replaces Render

The founder's words: "So the co-owner has still told us that we will develop our own VPS instead of using Render. Record this as a decision."

**Why:** the co-owner, a core developer, chose a virtual private server (VPS) that the team sets up and runs over a managed host.

**The decision:**
- **It replaces S3 and S4 (record 6).** The FastAPI API with its safety-queue disk, the jobs worker and the web client will run on our own VPS, not on Render.
- **Unchanged:**
  - S1, GitHub;
  - S2, Supabase for the database and sign-in: the free tier for development with synthetic data only, and Pro before real families;
  - the backend stays the FastAPI service, shipped as a Docker image, and the browser talks only to FastAPI. (Since founder record 17, 2026-12-25: except for sign-in.)
- **The safety queue's requirements still hold** (D46, F03 §8.1, SR-24 §2):
  - a disk that survives restarts and deploys;
  - exactly one running API process. On Render the platform enforced this; on a VPS the deployment must enforce it.
  - The start-up volume checks merged in T1 apply unchanged.
- **P4 no longer applies as written.** The same questions move to the VPS setup and must be answered before the first deployment:
  - who owns the mounted queue disk;
  - how long a stop waits for the queue to drain.
- **Provider-specific changes follow the task that first deploys.** `render.yaml` is then replaced by the VPS deployment configuration, and the Render lines in `backend/OPERATIONS.md` are rewritten. No code changes now.

**Not decided by this record:**
- the VPS provider and plan;
- the region (S5, which still needs D01 and the legal reviewer);
- who runs the server: operating-system updates, security patches, firewall, TLS certificates, backups of the queue disk, monitoring and alerts;
- the deployment method.

Each purchase, account creation and deployment still needs the founder's separate authorization.

**History kept:** record 6's S3 and S4, and `docs/proposals/stack.md`, remain as superseded history.

### Founder record 15 (2026-12-21): evaluate by risk, not after every small piece

The founder's words: "I don't want to be evaluated after every small task because this will waste my token. The evaluation should come only after uh, major work completion." The coordinator proposed the four tiers below. The founder's words: "So correct. So yes, recorded."

**Why:** each evaluation costs the founder tokens, and the founder runs every evaluation (`coordination\AGENT-PROTOCOL.md` §6). Nothing is deployed and no family uses the app before clinical vetting (record 11), so most small changes carry little risk. Changes that could expose one family's records or weaken safety still need a review before they merge.

**The tiers:**
1. **No evaluator.** CI green at the head commit and the coordinator's check are enough for:
   - documents, plans and non-executable design contracts;
   - configuration pins and one-line fixes;
   - fixes made from an earlier review's findings: the coordinator checks them against the findings list;
   - content fixes after a gate: the coordinator checks them against the expert's issue list.
2. **One evaluation at the end of each task.** When a task's last pull request is ready, one fresh evaluator reviews the task's combined work since the task began: the database evaluator for database work, otherwise the backend or frontend evaluator. One evaluator, not one per pull request and not two. Earlier pull requests of the task may merge under tier 1. The task is not done until the verdict is Solid or Strong; fixes to work already merged come in a fix pull request before the task closes.
3. **Always evaluated before merging, whatever the size:** changes to family isolation, row-level security, roles, grants or permissions; deletion and retention; the safety route; the model's prompts. One fresh evaluator, chosen as in tier 2. The human review in §6 is still required.
4. **Unchanged:** one academic-clinical-expert gate per content batch; the milestone auditor at milestone exits; the founder runs every evaluation from the coordinator's prompts; the §6 human review; the contract and schema approval (§5); nothing deploys without the founder's separate authorization.

**Record 9 is narrowed accordingly.** Its condition "for code, a fresh evaluator's verdict is Solid or Strong" now applies to tier 3 changes and to a task's last pull request (tier 2). Its other conditions are unchanged.

**Applied now:** T2's PR A (the brief and schema contract) is a non-executable design, tier 1: it needs the founder's approval of the contract (§5), but no evaluator (the co-owner's review moved to the pre-launch audit by founder record 16). T2's PR B (migrations, roles and row-level security) is tier 3: the database evaluator reviews it.

### Founder record 16 (2026-12-23): human reviews move to one end-to-end audit before launch

The founder's words: "So you are the coordinator when you seem right. Please merge it. I have talked to my co-owner. We will review at the end when the final app draft is ready. Before launch, we'll do a complete end-to-end audit with the help of the experts. So just focus on quick merging and the right development of the app."

**Why:** the founder wants development to move quickly. Nothing is deployed and no family uses the app before clinical vetting (record 11), so the person-led reviews can be done once, on the final app draft, instead of on every pull request.

**The decision:**
- **The human reviews in §6 and TD §7** (the co-owner's SQL and row-level security review, and review of changes touching safety, permissions, deletion, retention or prompts) **are deferred** to one complete end-to-end audit of the final app draft, with experts, before launch. They no longer block a merge.
- **The coordinator merges** when CI is green and, where founder record 15 requires one, a fresh evaluator's verdict is Solid or Strong. Record 9's human-review condition is replaced by this record.
- **Every pull request that would have needed a human review is listed** in a pre-launch review register kept by the coordinator (outside this repository), so the audit covers each one.
- **Unchanged:** the evaluator tiers (record 15); founder approval of each task's plan and of contract and schema steps (§5); nothing deploys, and no account or purchase is made, without the founder's separate authorization; no family use or release before the end-to-end audit and clinical vetting (record 11).

### Founder record 17 (2026-12-25): Supabase handles sign-in directly; our own server keeps the rest

Asked "Use Supabase for sign-in, and keep our own server for the rest?", the founder said: "Yes, do that". The founder had asked: "The Superbase provides Google sign-in. It provides link sign-in. What's wrong? Why aren't we relying more on the Superbase for some parts?"

**Why:** Supabase already provides email-code and Google sign-in, code limits and sessions. Rebuilding parts of them in FastAPI, only to keep the browser away from Supabase, meant more security code to write and maintain.

**The decision:**
- **The browser may talk to Supabase for sign-in only:** email code, Google, staying signed in and signing out. It uses the publishable key.
- **Everything else still goes only through FastAPI:** consent, the storage choice, settings, children, messages, content, the safety route and every model call. FastAPI checks who the parent is on every request and binds the family itself.
- **This changes one sentence in records 6 and 14:** "the browser talks only to FastAPI" no longer covers sign-in.

**Unchanged:**
- Supabase's Data API stays closed, and no browser reaches a table or function (`backend/migrations/schema.md`, S2).
- Supabase's secret key never reaches the browser or the running service.
- There is no password (`docs/spec/decisions.md`, 25 Dec).
- The FastAPI service, the Postgres schema, the family boundary from T2, and record 14's hosting decision.
- A real Supabase or Google project, a custom email service, a paid plan and a custom domain each need the founder's separate authorization.

**The founder was told these trade-offs:** Supabase's client keeps the sign-in session in the parent's browser; Google's page may show a Supabase address unless a custom domain is bought; and automatic sign-out after a set time needs Supabase's paid plan.

### Founder record 18 (2026-12-25): tasks may run in parallel when they don't affect each other

The founder's words: "Yes, change the rule. We can work parallel as well. If we can work parallel and nothing affects, we can do the parallel work."

**Why:** some tasks depend only on finished work and touch different files. Making them wait for each other slows the app down for no gain.

**The decision:** record 4's "one task at a time" no longer applies. The coordinator may run tasks side by side, in any lane, without asking each time, when all of these hold:
- every task it depends on is done;
- no two running tasks change the same files. Migrations and `api/openapi.yaml` have one task at a time, and a shared file is handed to one task at a time;
- each task has its own lead or agent, worktree, branch and handover file.

If two running tasks turn out to affect each other, the coordinator pauses one and tells the founder.

**Unchanged:** the task dependencies in `docs/spec/build-order.md`; one task per branch and per pull request; founder approval of each task's plan and of contract and schema steps (§5); the evaluator tiers (record 15); the merge conditions (record 9); no family use before clinical vetting (record 11); nothing deployed or bought without the founder's separate authorization.

Project: **Parenting Companion (Parvarish)**, a web pilot for parents of children aged 5 to 15. Three destinations: Talk, Activities, Journey. The engine is a controlled workflow, not an autonomous agent. Advice comes only from reviewed content cards. **The model proposes; code enforces.**

---

## 1. Read first, in this order

1. This file.
2. The brief for your task: `docs/briefs/Tn.md`. **Work only on the task your brief names.**
3. The specification sections your brief cites, in `docs/spec/`. Start with `docs/spec/README.md` for the map.
4. `docs/blueprint.md` §13 (requirements register), and any other section your brief cites.
5. `docs/technical-design.md` §2 (stack), §4 (data), §7 (delivery).

Do not read or build from anything else: older Blueprints, older Technical Designs, documents 01–08, or any earlier specification revision.

---

## 2. Which source wins

A higher source wins over a lower one.

| Rank | Source | Use |
|---|---|---|
| 1 | Founder decisions approved by ID (`Dnn`) in `docs/spec/decisions.md` | Binding. **None is approved yet** |
| 2 | `docs/blueprint.md` (Blueprint v2.1) | What the product must do |
| 3 | `docs/spec/` (flow specification, Revision 6) | Detailed behaviour, where it does not contradict a higher source |
| 4 | `docs/technical-design.md` | How the first release is built, where the specification is silent |

**When the specification and the Technical Design disagree:**
- The specification adds detail and contradicts nothing → follow the specification.
- They contradict each other and the patch (`Pnn`, decisions §8) is approved → follow the specification.
- The patch is not approved → **stop and ask** (§7), naming the conflict `Cnn` and the patch `Pnn`.
- The disagreement is in no list → stop, ask, and propose a change-log entry (§8, item 4).

**Open decisions:**
- **Blocks release** (decisions §3a): build only what does not depend on it. Where the specification gives a default branch (decisions §7), build that branch, mark the code `DECISION_PENDING: Dnn`, and list the marker in the pull request.
- **Permitted default** (§3a): build exactly that default, nothing more permissive.
- A decision is approved only when `decisions.md` records the approval by ID. Never infer approval from a flow, a test, a comment or a message such as "continue".

---

## 3. Non-negotiable rules

Any of these is a **blocker**. If your change would cause one, stop.

1. Advice comes only from published, reviewed content. Never write parenting advice in code, prompts, fixtures or comments.
2. Every incoming message and every proposed reply passes the safety check.
3. A safety response is never delayed by a model, search or storage failure.
4. No score, level, ranking or personality label for a child.
5. An inferred trait or cause is never stored as an observation.
6. A field the parent did not state is stored as unknown, never filled in.
7. Conversation text is never logged. One family can never read another family's records.
8. Placeholder content is never reachable with `ALLOW_PLACEHOLDERS` off.

Also:
- Use only synthetic data in fixtures, tests and evaluation sets.
- Only the `llm` module calls a model provider. Only `records` writes family tables. Only `content_admin` writes content tables. Modules call each other through typed functions, never through each other's tables.
- Text marked `PLACEHOLDER_UNREVIEWED`, `[REVIEWER_COPY: …]`, `[REVIEWER_RULE: …]` or `[POLICY_COPY: …]` stays a placeholder. `DRAFT COPY` may be used as written in local and staging only.
- Test hooks (verification.md IR-04) exist in test builds only.
- Configuration fails closed: there are no default values in code for any SR-24 setting.
- Never weaken, skip or delete a test to make it pass. Report the conflict (§7).

---

## 4. Launching the repository (task T1)

T1 builds this. Later tasks rely on it.

### 4.1 Layout

```text
AGENTS.md                 this file
CLAUDE.md                 points here
docs/
  blueprint.md            Blueprint v2.1
  technical-design.md     Technical Design (b4f0c540)
  spec/                   Revision 6 flow specification, read-only, with tools/
  spec-change-log.md      specification defects found during the build
  briefs/                 one brief per task
api/openapi.yaml          the contract, source of truth
backend/app/              auth, safety, understanding, guidance, records,
                          content_admin, llm, jobs, evaluation
backend/migrations/
backend/tests/
prompts/                  one versioned file per model task
content/seed/             placeholder cards, marked PLACEHOLDER_UNREVIEWED
evalsets/                 synthetic test messages and expected results
web/                      the React client
.github/pull_request_template.md
Makefile                  the commands in §4.3
```

### 4.2 Stack (Technical Design §2; T1 confirms each before it is locked)

Python with FastAPI and Pydantic; Postgres with row-level security and `pgvector`; a jobs table with one worker; React with TypeScript; one model adapter behind an interface; a managed sign-in service; one managed host. Developer tooling (package manager, test runner, linter, type checker, local database container) is **proposed in the T1 pull request and approved there**, because it adds dependencies.

### 4.3 Commands every task uses

T1 defines these Makefile targets. Later tasks may add to them but never change their meaning.

| Command | Does |
|---|---|
| `make setup` | Install pinned backend and web dependencies |
| `make db-up` / `make db-down` | Start or stop the local test database |
| `make migrate` | Apply migrations as the `migrator` role |
| `make test` | Deterministic tests (FakeLLM, test database); no network |
| `make lint` / `make typecheck` | Static checks |
| `make check-spec` | `python3 docs/spec/tools/validate_package.py`; must exit 0 |
| `make run-api` / `make run-web` | Run locally with a test configuration |
| `make ci` | Everything CI runs, in CI's order |

### 4.4 First run, from a clean checkout

1. `make setup`
2. `make db-up && make migrate`
3. `make ci`. Every step is green before any change.
4. Running the API with a missing setting must fail, by design (SR-24). Use the test configuration in `backend/tests/config/` for local runs.

**Exemption for initial T1 setup.** T1 creates the Makefile, so the steps above and §5 step 4 cannot run before T1 has created them. Until a target exists, T1 runs the equivalent check directly (for example `python3 docs/spec/tools/validate_package.py` in place of `make check-spec`) and says so in the pull request. Once T1 has created a target, T1 must run it, and the T1 pull request must show `make ci` green. The exemption ends when T1 merges.

### 4.5 Branches and pull requests

- One task per branch and per pull request: `t1/<short-name>`, `t2/<short-name>`, and so on.
- Spikes go on `spike/<name>` branches and are **never merged**. Their results are recorded as run records, for example IR-06 → TS-20.
- Each pull request uses the template in `.github/pull_request_template.md`.

---

## 5. How to do a task

1. **Contract first.** Write your part of `api/openapi.yaml` and of the schema. Open the pull request with only that, for approval.
2. **Failing test.** Write the tests for the acceptance criteria your brief owns. Each test names its criterion ID, for example `test_F03_AC44_missing_setting_stops_start`. Run them and watch them fail.
3. **Implement** the smallest change that passes.
4. **Check.** `make ci` must be green, including `make check-spec`.
5. **Record.** Scenarios in `docs/spec/verification.md` §3 count as executed only through a run record. Never edit a status by hand.
6. **Open the pull request** with the template filled in.

---

## 6. What you decide alone, and what you never decide

**Decide alone, and record the choice in the pull request:** names, the internal structure of a module, test layout, the wording of developer-facing errors, screen layout within the listed screens, and library versions among approved dependencies.

**Never decide; stop and ask (§7):** the API contract, the database schema, permissions and roles, safety behaviour, retention and deletion, prompts, any new dependency or service, any unapproved patch, and anything marked open, `DECISION_PENDING` or a placeholder.

**Exception — defaults that §2 explicitly permits.** Where §2 tells you what to build while a decision is open, building it is not deciding it, and you do not stop for it. That covers exactly two cases: a **permitted default** listed in `decisions.md` §3a, built exactly as worded and nothing more permissive; and a **default branch** given in `decisions.md` §7 for a decision that blocks release, built with a `DECISION_PENDING: Dnn` marker and listed in the pull request. This exception never approves the decision, never widens the default, and never covers an open item that has no such default.

A person reviews every change touching safety, permissions, deletion, retention or prompts. Since founder record 16 (2026-12-23), that review happens in one end-to-end audit of the final app draft before launch, not before each merge. You write those changes; you never approve them.

---

## 7. When the work is not linear: problems, blockers and questions

Work rarely runs in a straight line. Use this section whenever something blocks you, surprises you, or sends you back to earlier work.

### 7.1 Classify the problem first

| Type | Example | What to do |
|---|---|---|
| **A. Your own bug** | A test you wrote fails | Fix it. No report needed |
| **B. Ambiguity you may resolve** | Two module names would both work | Choose, then record the choice and the reason in the pull request |
| **C. Reserved decision** | The schema needs a field no source lists | **Stop.** Write a problem report (§7.2) and ask |
| **D. Specification defect** | Two rules in `docs/spec/` contradict each other | Add a change-log entry (§8, item 4). Stop if it touches safety, permissions, deletion, retention or prompts; otherwise continue on the safer reading and say so |
| **E. Earlier task is wrong** | T3 reveals that a T2 constraint is missing | Do not fix it inside the current task. Write a problem report naming the earlier task; it becomes its own branch and pull request |
| **F. Environment or host** | The volume cannot be locked on this host | Stop and report. Never work around a missing guarantee |
| **G. Test you cannot pass honestly** | A criterion conflicts with another | Never weaken it. Report it as type D |

Resolve an ambiguity by looking, in order, at the brief, then `docs/spec/`, then the Technical Design, then the Blueprint. Ask only if it is still open.

### 7.2 Problem report: the format for asking for a solution

Put it in the pull request, or in a new issue if no pull request is open. One problem per report.

```markdown
### Problem report: <one-line title>
- Task and branch: T2, t2/schemas
- Type (§7.1): C — reserved decision
- Where: docs/spec/flows/README.md DR-14; technical-design.md §4
- What I was doing: creating the conversation safety-context table
- What blocks me: <one or two sentences, facts only>
- What I tried: <checks run, sources read>
- Options:
  1. <option> — consequence; requirement or decision affected
  2. <option> — consequence; requirement or decision affected
  3. Wait for decision Dnn
- My recommendation: <option number> because <one sentence>
- Blocks: <what cannot continue>  ·  Can continue meanwhile: <what can>
- Decision needed from: founder / engineering lead / clinical reviewer / legal reviewer
```

Rules for asking:
- Give options, a recommendation and its consequences. Never ask an open question such as "what should I do?".
- Cite IDs (`Dnn`, `Cnn`, `Pnn`, `SR-nn`, `F0n-…`, requirement `Rn`) so the reviewer can check the source.
- Never invent a clinical rule, reviewed wording, a legal conclusion, an approval or evidence to get unblocked.
- After asking, continue with work that does not depend on the answer, and list what you continued with.

### 7.3 Going back to earlier work

- Leave a finished task's pull request as it is. Open a new branch, `t2/fix-<short-name>`, for the correction, linked to the problem report.
- If a merged change must be reverted for a blocker in §3, revert first, then report.
- After the fix merges, rebase the current branch and rerun `make ci`.

### 7.4 Working in parallel

- Only tasks whose briefs say they are independent run in parallel.
- Spikes run in parallel by design and never merge.
- Two agents never edit the same migration, the contract file or the same module at once. A conflict there is resolved by a person.

---

## 8. Safety, privacy and records — coding rules

1. **Logs:** ids and codes only. Never message text, reply wording, aliases or free text (SR-21). Tests scan logs for canary strings.
2. **Family scope:** every query runs with the family id set for the transaction (`SET LOCAL`). Row-level security is forced on every family table. Runtime roles own nothing and cannot bypass it.
3. **Safety ordering:** follow `docs/spec/flows/README.md` SR-17 §6 exactly. Never add I/O before a safety response is sent.
4. **Specification defects:** add a row to `docs/spec-change-log.md`: date, file and ID, what is wrong, the proposed fix, raised by. The specification changes only once the entry is approved. Never edit `docs/spec/` directly.
5. **Configuration:** SR-24 settings are validated at start. A missing or invalid value stops the process, with no fallback.

---

## 9. Testing

- **Deterministic tests** use `FakeLLM` and a test database, cover orchestration and rules, and run on every change.
- **Model evaluations** use the real model and judged cases, and run when a prompt or model changes and on a schedule. Fixed fake answers are never evidence of extraction or safety quality.
- A criterion's register status (`docs/spec/build-order.md` §5) moves from `specified` only through a recorded run (IR-12).
- Concurrency and crash criteria use the named test hooks (verification.md IR-04). Never use sleeps to force an ordering.

---

## 10. Pull-request checklist

Filled in through `.github/pull_request_template.md`:

- Task and brief; requirement IDs (`Rn`) proved; criteria (`F0n-ACnn`) covered.
- Contract or schema changed? If yes, approved by: ___.
- `make ci` green, including `make check-spec`.
- `DECISION_PENDING` markers added.
- Choices made alone (§6).
- Problem reports raised and their state.
- Change-log entries added.
- Touches safety, permissions, deletion, retention or prompts? If yes, human reviewer: ___.
- No §3 blocker introduced.
