# Stack proposal for review

Status: **S1–S4 DECIDED by the founder on 2026-11-23** ("Yes, approve S1–S4"; `AGENTS.md` founder record 6). S5 (region) is still open.

| ID | Decided | Differs from this proposal |
|---|---|---|
| S1 | GitHub: private repository and Actions | No |
| S2 | Supabase: Postgres and sign-in; free tier for development, Pro before real families | No |
| S3 | **Render static site** for the web client | Yes: Netlify is dropped. One provider fewer, and no monthly limit on production deploys |
| S4 | **Render**: a paid web service with a disk for the API, plus a background worker | Yes: Fly.io for staging is dropped. Render serves staging and the pilot |

The rest of this file is kept unchanged below, as the proposal the founder reviewed.

---

Original status: **PROPOSED, for the founder's decision.** Prepared 2026-11-22 on branch `process/coordination-and-stack`. Nothing has been purchased. No provider-specific code or configuration has been changed because of this proposal. Earlier selections (Render, Auth0; `docs/proposals/T1.md` A5, A6) are **provisional** under `AGENTS.md` founder record 4, and their history is kept there.

Prices and limits come from provider pages checked on 2026-11-22. Treat every figure as "confirm before buying".

---

## 1. Summary

| Layer | Proposed | Main alternative | Decision |
|---|---|---|---|
| Source control and CI | **GitHub**, private repository, GitHub Actions | — | S1 |
| Database | **Supabase Postgres** (`pgvector`, row-level security) | Render Postgres (provisional today) | S2 |
| Sign-in | **Supabase Auth** | Auth0 (provisional today) | S2 |
| Web client hosting | **Netlify** (static React build) | Render static site, Cloudflare Pages | S3 |
| FastAPI API, its safety-queue disk, and the worker | **Render** web service with a persistent disk (paid) | **Fly.io** machine with a volume (pay as you go) | S4 |
| Region | One region for the API host and Supabase together | — | S5 (with legal reviewer) |

The pieces that are free for development already cover all build work. The API host is the only piece that has no usable free option, and it is not needed until a cloud staging environment exists.

---

## 2. Costs: development now, hosting later

### 2.1 Development (now, through the build of T1–T14, synthetic data only)

| Item | Cost | Notes |
|---|---|---|
| GitHub Free: private repository and Actions | **$0** | 2,000 Actions minutes a month for private repositories. One CI run takes a few minutes |
| Your Windows machine | **$0** | Most tests run natively. The Linux-only tests (`flock`) and the database tests run in CI. WSL2 and Docker are optional and free; they only make local runs complete |
| Local test database | **$0** | The `pgvector` Postgres container in `backend/compose.yaml`, used by `make test` with no network. It stays even with Supabase (§3.4) |
| Supabase Free | **$0** | Up to 2 projects. Pauses after 1 week without activity. 500 MB database. No automatic backups. 50,000 sign-in users a month. Enough for a development project with synthetic data |
| Netlify Free | **$0** | 300 credits a month, with a hard cap and no charges. A production deploy costs 15 credits (about 20 a month); preview deploys are free; bandwidth is 20 credits per GB. Commercial-use terms are not stated on the pages checked: confirm |
| API host | **$0 (none)** | Not needed for development: the API runs locally and in CI |

### 2.2 Cloud staging (optional, later; synthetic data only)

Needed only when you want the whole flow on the internet, for example end-to-end sign-in testing after T3.

| Item | Cost |
|---|---|
| Supabase Free, Netlify Free, GitHub Free | $0 |
| API host, Fly.io | shared-cpu-1x: about $2.19 a month (256 MB) to $3.69 (512 MB), plus a volume at about $0.15/GB a month. Fly lists a Free plan with $5 of usage a month, which may cover this: confirm on sign-up |
| API host, Render | Paid instance only, because free services cannot have a disk and sleep after 15 minutes idle. Render pages say "from $7 a month"; I could not confirm which tier that is. Disk $0.25/GB a month |

### 2.3 Pilot with real families (needs the separate release decision)

| Item | Approximate monthly cost |
|---|---|
| Supabase Pro | from $25. Includes 7 days of daily backups. The Technical Design §6 requires daily backups and a rehearsed restore, so the Free plan is not acceptable here |
| Supabase IPv4 add-on | $4, only if the API host cannot reach Supabase over IPv6 and the session pooler is not used (§3.1) |
| Supabase point-in-time recovery | optional; about $100 for 7 days of retention |
| API host with disk | Render from about $7 + $0.25/GB, or Fly.io about $4–7 + $0.15/GB |
| Netlify | likely still Free at pilot traffic; Pro if the credits run out or commercial terms require it |
| GitHub | $0 |
| **Rough total, excluding the model provider** | **about $35–45 a month** |

The model provider (Technical Design: open until T12) and any legal or compliance add-ons are not included.

---

## 3. Supabase: what fits and what to watch

### 3.1 Fits
- Standard Postgres with `pgvector` and row-level security, which the schema design (T2) relies on.
- Supabase Auth signs tokens with asymmetric keys and publishes them at `/auth/v1/.well-known/jwks.json`. FastAPI verifies issuer, audience and signature without provider-specific SDKs, so the backend stays portable.
- Sign-in data sits in the same project and region as family data, which keeps deletion (T13) in one place.

### 3.2 Design points the backend owner must handle (they belong to the tasks named)
1. **Connection mode (T6, SR-24 §2).** The single-process database layer needs a **session-level** advisory lock on a dedicated connection. That works on a direct connection or the session-mode pooler (port 5432). It does **not** work through the transaction-mode pooler. Direct connections are IPv6, or IPv4 with the $4 add-on on paid plans; the shared pooler is IPv4. The host check in T1 must confirm which path the chosen API host uses.
2. **Supabase's automatic REST API (T2, permissions, reserved).** Supabase can expose tables to browsers through its Data API. In our design, the browser talks only to FastAPI. Family and content tables must be outside any exposed schema, or the Data API turned off. This is a permissions decision, so it goes into T2's schema contract for approval. I could not yet confirm the exact setting on Supabase's documentation pages.
3. **Roles (T2).** Supabase has its own roles (`anon`, `authenticated`, `service_role`, `postgres`). T2's `migrator` and runtime roles must sit beside them, with row-level security forced and runtime roles owning nothing (`AGENTS.md` §8, item 2).
4. **Free-plan pause.** A paused development project blocks cloud testing until it is resumed. It does not affect `make test`, which uses the local container.

### 3.3 Change to the Technical Design
Technical Design §2 says "one managed host for API and database". Supabase plus a separate API host is two providers. That row is marked "Open, decided in T1", so your decision settles it. I will record it as a founder decision in `docs/proposals/T1.md`, not as an edit to the Technical Design.

### 3.4 Local development stays provider-neutral
`make test` keeps using the plain `pgvector` Postgres container: no network, no Supabase account. Supabase-specific behaviour (its roles, Auth tokens) is tested with fakes locally and against a Supabase development project in a separate, optional check. The Supabase CLI's local stack is **not** proposed: it would add a dependency and many containers.

---

## 4. Netlify for the web client
- Hosts the static React build from `web/`. The bundled safety lines and urgent-help card ship inside that build and work with no server (CR-29), which suits static hosting.
- Preview deploys per pull request are free.
- Watch: a production deploy costs 15 of the 300 monthly credits, and the free plan pauses the site when credits run out. Batch production deploys.
- Alternatives: a Render static site (free, one provider fewer if Render hosts the API), or Cloudflare Pages.

---

## 5. A host for FastAPI and its persistent queue

The API host must provide everything in the T1 brief's host table:
- a durable, encrypted local volume that survives restarts;
- documented flush behaviour on that volume (D47);
- exactly one instance, with stop-then-start deploys (D46);
- outbound access to the database.

| Host | Durable disk | One instance, recreate deploys | Cost | Verdict |
|---|---|---|---|---|
| **Render** (paid) | Yes, encrypted, survives deploys | Enforced by the platform when a disk is attached | from about $7 + $0.25/GB | **Recommended for the pilot.** The platform enforces two of the three D46 layers. Open items: the fixed shutdown delay and flush behaviour (P4) |
| **Fly.io** | Yes, volumes encrypted by default; one volume per machine | One machine with a volume; deploy strategy to confirm in current docs | about $2–7 + $0.15/GB; Free plan with $5 of usage | **Good for staging**, possibly enough for the pilot. A host failure loses data since the last daily snapshot |
| Oracle Cloud Always Free (a virtual machine) | Yes | You enforce it yourself | $0 | Not recommended: you would run and patch a server holding family data alone |
| Render free, Netlify Functions, Supabase Edge Functions, Cloud Run | No durable local disk, or short-lived functions | — | $0 | **Unsuitable**: the safety queue needs a durable disk (F03 §8.1; launch blocker without one) |

**Region pairing:** put the API host and Supabase in the same region, for example Frankfurt with Supabase `eu-central-1`, or Singapore with `ap-southeast-1`. Every request crosses from the API to the database, and the reply budgets (SR-22) count that time. Where pilot families live (D01) and what the legal reviewer allows decide the region.

---

## 6. Decisions for the founder

| ID | Decision | Recommendation |
|---|---|---|
| S1 | GitHub private repository and Actions for source control and CI | Approve. I still need the repository URL |
| S2 | Supabase for Postgres and sign-in, replacing provisional Render Postgres and Auth0 | Approve for development now; plan Supabase Pro for the pilot |
| S3 | Netlify for the web client | Approve. A Render static site is the fallback |
| S4 | API host for staging and the pilot | Fly.io for an optional staging environment; Render, paid, for the pilot; decide the pilot host before T6 |
| S5 | Region for the API host and Supabase together | Your decision, with the legal reviewer (D01) |

The legal reviewer's points (data-processing agreements and data location for Supabase, Netlify and the API host) are separate from these choices and still open.

---

## 7. What changes in the repository if these are chosen (not done now)

| Change | Owner | When |
|---|---|---|
| A Supabase development project's settings in a backend-only file; JWKS verification in `backend/app/auth` | Backend owner | T3 (sign-in); connection mode in T6 |
| Schemas and roles that sit beside Supabase's roles; Data API exposure closed | Backend owner, in T2's contract pull request (approval needed) | T2 |
| `render.yaml` kept for the API host only; its database block removed; or a `fly.toml` instead | Backend owner | Before cloud staging |
| `netlify.toml` and the web build | Frontend owner | T1 frontend part, or later |
| `docs/proposals/T1.md` A5, A6 marked superseded by S2–S4 | Coordinator | When you decide |

**Independent of this decision, and continuing:** the T1 backend review and its fixes; the T1 frontend skeleton (a static React build that any host can serve); the coordination rules in `docs/SESSIONS.md`.

**Waiting on this decision:** T2's schema contract, because roles and Data API exposure depend on the database provider; and any cloud environment.

---

## Sources (checked 2026-11-22)

- Supabase: [Pricing](https://supabase.com/pricing) · [Free-plan backups](https://supabase.com/kb/faqs/platform/free-plan-backups) · [Monthly active users](https://supabase.com/docs/guides/platform/manage-your-usage/monthly-active-users) · [Connecting to Postgres](https://supabase.com/docs/guides/database/connecting-to-postgres) · [IPv4 add-on](https://supabase.com/docs/guides/platform/manage-your-usage/ipv4) · [Point-in-time recovery](https://supabase.com/docs/guides/platform/manage-your-usage/point-in-time-recovery) · [JWT signing keys](https://supabase.com/docs/guides/auth/signing-keys)
- Netlify: [Credit-based plans](https://docs.netlify.com/manage/accounts-and-billing/billing/billing-for-credit-based-plans/credit-based-pricing-plans/) · [How credits work](https://docs.netlify.com/manage/accounts-and-billing/billing/billing-for-credit-based-plans/how-credits-work/) · [Pricing](https://www.netlify.com/pricing/)
- Render: [Pricing](https://render.com/pricing) · [Persistent disks](https://render.com/docs/disks) · [Deploys](https://render.com/docs/deploys)
- Fly.io: [Resource pricing](https://docs.fly.io/about/pricing) · [Pricing](https://fly.io/pricing/) · [Volume snapshots](https://docs.fly.io/volumes/snapshots)
- GitHub: [Plans and pricing](https://github.com/pricing) · [Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage)
