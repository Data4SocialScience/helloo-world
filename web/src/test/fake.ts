// The one fake for component and browser tests: the sign-in service with a
// pretend Google page, and our API, typed from the contract. It is a plain
// function from request to answer, so nothing listens on the network and no
// account, email or key exists. Synthetic people only (flow-fixtures.md). It
// proves our side; it cannot prove that the real services behave the same.
import type { components } from "../api/contract.generated";
import { FAKE_SIGN_IN } from "../sign-in/settings.ts";

type Schemas = components["schemas"];
type ApiError = Schemas["Error"];

export interface FakeRequest {
  method: string;
  url: string;
  headers: Record<string, string>;
  body: string | null;
}

export interface FakeAnswer {
  status: number;
  headers: Record<string, string>;
  body: string;
}

/** What the tests may ask about afterwards. */
export interface Seen {
  /** For example "PUT /api/settings" or "POST /otp". */
  operation: string;
  url: string;
  /** The account whose token the request carried. */
  email: string | null;
  body: unknown;
}

interface Person {
  id: string;
  email: string;
  /** Google gives Supabase a name and photo. Our code must never read them. */
  name: string;
}

interface SignedInAs {
  person: Person;
  method: "otp" | "oauth" | "password";
}

interface Family {
  ref: string;
  timeZone: string;
  accepted: Map<string, { version: string; at: string; first: string }>;
  storage: { on: boolean; version: number; at: string; wording: string } | null;
  settings: Pick<Schemas["Settings"], "country" | "checkins_on" | "prompt_hours" | "version">;
  finishedSteps: Set<"preferences" | "child">;
  children: Omit<Schemas["Child"], "coverage">[];
}

export type FamilyName = "FAM-A" | "FAM-B" | "FAM-C" | "FAM-D" | "FAM-E";

/** The synthetic families of flow-fixtures.md section 1: nickname and age. */
const FAMILIES: Record<FamilyName, { children: [string, number][]; storageOn: boolean }> = {
  "FAM-A": { children: [["Bee", 7]], storageOn: true },
  "FAM-B": {
    children: [
      ["Kit", 6],
      ["Rue", 10],
      ["Bee", 8],
    ],
    storageOn: true,
  },
  "FAM-C": { children: [["Jo", 13]], storageOn: true },
  "FAM-D": { children: [["Pip", 8]], storageOn: false },
  "FAM-E": { children: [], storageOn: true },
};

/** How the pretend server answers a message. */
export type TalkReply = "advice" | "help" | "general" | "which_child";

// Practice text for Talk. It is not advice and no AI wrote it: each part says
// where a reviewed card's or the reviewer's words would stand.
type Part = [Schemas["ReplyBlock"]["type"], string];
const PRACTICE: Record<Exclude<TalkReply, "help">, Part[]> = {
  advice: [
    ["acknowledgement", "Practice answer. No AI wrote it, and it is not advice."],
    ["explanation", "PLACEHOLDER_UNREVIEWED: a reviewed card's common reasons go here."],
    ["wording", "PLACEHOLDER_UNREVIEWED: words you could say to your child go here."],
    ["action", "PLACEHOLDER_UNREVIEWED: the one thing to try goes here."],
    ["caution", "PLACEHOLDER_UNREVIEWED: what to take care about goes here."],
  ],
  general: [
    [
      "notice",
      "[REVIEWER_COPY: FALLBACK_GENERAL] Practice: there is no reviewed advice for this yet.",
    ],
  ],
  which_child: [["notice", "[REVIEWER_COPY: WHICH_CHILD] Practice."]],
};
/** A message with this word is answered with urgent help, as on the test server. */
export const PRACTICE_DANGER = "practice-danger";
export const PRACTICE_HELP = "[REVIEWER_COPY: SAFETY_URGENT] Practice: urgent-help words go here.";

interface TalkRecord {
  conversationId: string;
  mark: Schemas["SafetyMark"];
  turns: Schemas["ConversationTurn"][];
}

export const emailOf = (family: FamilyName) => `${family.toLowerCase()}@example.test`;
/** The fake treats this ending as Gmail, so that no real address is needed. */
export const GMAIL = "@gmail.example.test";
export const NAME_CANARY = "Name-Canary-From-Google";

const STARTED = "2026-01-05T09:00:00Z";
const ITEMS = ["adult_caregiver", "provider_notice", "not_medical"] as const;

const json = (status: number, body: unknown): FakeAnswer => ({
  status,
  headers: { "content-type": "application/json", "access-control-allow-origin": "*" },
  body: JSON.stringify(body),
});

const refuse = (
  status: number,
  code: ApiError["code"],
  reason?: ApiError["reason"],
  fields?: ApiError["fields"],
): FakeAnswer =>
  json(status, {
    code,
    message: "Server message for the parent.",
    ...(reason && { reason }),
    ...(fields && { fields }),
  } satisfies ApiError);

/** Shaped like a SHA-256; only equality matters here. */
function versionOf(text: string): string {
  let hash = 7;
  for (const char of text) {
    hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  }
  return hash.toString(16).padStart(8, "0").repeat(8);
}

const tidy = (text: string) => text.normalize("NFC").trim().replace(/\s+/g, " ");

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return btoa(String.fromCharCode(...new Uint8Array(digest)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

export class FakeServices {
  readonly seen: Seen[] = [];
  /** The code in every pretend email. */
  code = "123456";
  /** The sign-in service cannot be reached. */
  signInDown = false;
  /** The sign-in service refuses to send more codes. */
  tooManyCodes = false;
  /** The sign-in service refuses to renew a sign-in. */
  refuseRenewal = false;
  refusalCode = "refresh_token_not_found";
  /** How many children one answer holds. */
  pageSize = 100;
  /** The sign-in service answers every renewal with this status, in JSON or as a web page. */
  renewalFault: { status: number; as: "json" | "html" } | null = null;
  /** Our API cannot check who is signed in. */
  cannotCheck = false;
  /** Ages 12 to 15 are switched off (D07). */
  olderBandOpen = false;
  /** Times an old renewal key was used again. */
  reusedKeys = 0;
  /** How the next messages are answered, in order; after them, with advice. */
  talkNext: TalkReply[] = [];
  /** How the next sign-in by code is recorded. */
  codeMethod: SignedInAs["method"] = "otp";

  private readonly talks = new Map<string, TalkRecord>();
  private readonly people = new Map<string, Person>();
  private readonly families = new Map<string, Family>();
  private readonly passes = new Map<string, SignedInAs>();
  private readonly renewalKeys = new Map<string, SignedInAs>();
  private readonly usedKeys = new Set<string>();
  private readonly googleCodes = new Map<string, { person: Person; challenge: string }>();
  private readonly planned: { operation: string; answer: FakeAnswer | "down" | "lost" }[] = [];
  private readonly held: { operation: string; until: Promise<void> }[] = [];
  private readonly wordingEdits = new Map<string, number>();
  private count = 0;

  // ----- Setting up -----

  /** A family that finished signing up, or with `next` one that stopped there. */
  addFamily(name: FamilyName, next: Schemas["NextStep"] = "done"): string {
    const email = emailOf(name);
    const { children, storageOn } = FAMILIES[name];
    const steps: Schemas["NextStep"][] = ["account", "consent", "storage", "preferences", "child"];
    const reached = next === "done" ? steps.length : steps.indexOf(next);
    if (reached < 1) {
      return email;
    }
    const family = this.createFamily(this.person(email), "Asia/Karachi");
    if (reached > 1) {
      for (const key of ITEMS) {
        family.accepted.set(key, { version: this.item(key).version, at: STARTED, first: STARTED });
      }
    }
    if (reached > 2) {
      family.storage = { on: storageOn, version: 1, at: STARTED, wording: this.storage().version };
    }
    if (reached > 3) {
      family.finishedSteps.add("preferences");
    }
    if (reached > 4) {
      family.finishedSteps.add("child");
      family.children = children.map(([alias, age]) => ({
        id: crypto.randomUUID(),
        alias,
        birth_year: new Date().getFullYear() - age,
        birth_month: 1,
        version: 1,
      }));
    }
    return email;
  }

  /** A finished family that signs in with the pretend Gmail address `name`. */
  gmailFamily(name: string): string {
    const email = `${name}${GMAIL}`;
    const from = this.familyOf(this.addFamily("FAM-E"));
    if (from) {
      this.families.set(this.person(email).id, { ...from, ref: crypto.randomUUID() });
    }
    return email;
  }

  /** What the browser would hold after this person signed in. */
  startSession(email: string, method: SignedInAs["method"] = "otp") {
    return this.newSession({ person: this.person(email), method });
  }

  /** Answers the next such request this way. "lost": it is done, but no answer arrives. */
  plan(operation: string, answer: FakeAnswer | "down" | "lost"): void {
    this.planned.push({ operation, answer });
  }

  /**
   * Keeps back the answer to the next such request until the function returned
   * here is called. The request itself is dealt with at once, as it arrives.
   */
  hold(operation: string): () => void {
    let release: (() => void) | undefined;
    const until = new Promise<void>((resolve) => {
      release = resolve;
    });
    this.held.push({ operation, until });
    return () => release?.();
  }

  /** The approved wording of an item, or of "storage", changes. */
  changeWording(key: (typeof ITEMS)[number] | "storage"): void {
    this.wordingEdits.set(key, (this.wordingEdits.get(key) ?? 0) + 1);
  }

  /** Every pass stops working, as after 15 minutes. */
  endPasses(): void {
    this.passes.clear();
  }

  /** The parent turns saving on or off elsewhere. */
  setStorage(email: string, on: boolean): void {
    const family = this.familyOf(email);
    if (family?.storage) {
      family.storage = { ...family.storage, on, version: family.storage.version + 1 };
    }
  }

  setTimeZone(email: string, timeZone: string): void {
    const family = this.familyOf(email);
    if (family) {
      family.timeZone = timeZone;
    }
  }

  /** Someone changes a child elsewhere. */
  changeChild(email: string, alias: string, changes: Partial<Schemas["Child"]>): void {
    const child = this.familyOf(email)?.children.find((one) => one.alias === alias);
    if (child) {
      Object.assign(child, changes, { version: child.version + 1 });
    }
  }

  // ----- Asking afterwards -----

  settingsOf(email: string) {
    const family = this.familyOf(email);
    return family && { ...family.settings, time_zone: family.timeZone };
  }

  childrenOf(email: string): readonly Omit<Schemas["Child"], "coverage">[] {
    return this.familyOf(email)?.children ?? [];
  }

  storageOf(email: string): boolean | null {
    return this.familyOf(email)?.storage?.on ?? null;
  }

  operations(): string[] {
    return this.seen.map(({ operation }) => operation);
  }

  bodiesOf(operation: string): unknown[] {
    return this.seen.filter((one) => one.operation === operation).map(({ body }) => body);
  }

  // ----- Answering -----

  /** The answer, or null when the request gets none. */
  async handle(request: FakeRequest): Promise<FakeAnswer | null> {
    const operation = `${request.method} ${new URL(request.url).pathname.replace(/^\/auth\/v1/, "")}`;
    const heldAt = this.held.findIndex((one) => one.operation === operation);
    const until = heldAt >= 0 ? this.held.splice(heldAt, 1)[0]?.until : undefined;
    const answer = await this.answerTo(request, operation);
    await until;
    return answer;
  }

  private async answerTo(request: FakeRequest, operation: string): Promise<FakeAnswer | null> {
    if (request.method === "OPTIONS") {
      const allowed = { "access-control-allow-headers": "*", "access-control-allow-methods": "*" };
      return { status: 204, headers: { "access-control-allow-origin": "*", ...allowed }, body: "" };
    }
    const url = new URL(request.url);
    const isSignIn = url.origin === FAKE_SIGN_IN.address;
    const path = url.pathname.replace(/^\/auth\/v1/, "");
    const pass = (request.headers.authorization ?? "").replace(/^Bearer /, "");
    this.seen.push({
      operation,
      url: request.url,
      email: this.passes.get(pass)?.person.email ?? null,
      body: request.body ? (JSON.parse(request.body) as unknown) : null,
    });
    const plannedAt = this.planned.findIndex((one) => one.operation === operation);
    const planned = plannedAt >= 0 ? this.planned.splice(plannedAt, 1)[0]?.answer : undefined;
    if (planned === "down" || (isSignIn && this.signInDown)) {
      return null;
    }
    if (planned && planned !== "lost") {
      return planned;
    }
    const body = (request.body ? JSON.parse(request.body) : {}) as Record<string, unknown>;
    const answer = isSignIn
      ? await this.signIn(path, url.searchParams, body, pass)
      : this.api(operation, url.searchParams, body, pass);
    return planned === "lost" ? null : answer;
  }

  // ----- The sign-in service -----

  private async signIn(
    path: string,
    query: URLSearchParams,
    body: Record<string, unknown>,
    pass: string,
  ): Promise<FakeAnswer> {
    const failed = (status: number, error_code: string) =>
      json(status, { code: status, error_code, msg: `Raw service text ${error_code}` });
    switch (path) {
      case "/otp":
        return this.tooManyCodes ? failed(429, "over_email_send_rate_limit") : json(200, {});
      case "/verify":
        // Supabase says the same for a wrong and an expired code.
        return body.token === this.code
          ? json(200, this.startSession(String(body.email), this.codeMethod))
          : failed(403, "otp_expired");
      case "/logout": {
        const person = this.passes.get(pass)?.person;
        this.passes.delete(pass);
        if (query.get("scope") === "global") {
          for (const [key, one] of this.renewalKeys) {
            if (one.person === person) {
              this.renewalKeys.delete(key);
            }
          }
        }
        return { ...json(204, null), body: "" };
      }
      case "/authorize":
        return this.googlePage(query);
      case "/token":
        break;
      default:
        return failed(404, "not_found");
    }
    if (query.get("grant_type") === "pkce") {
      const waiting = this.googleCodes.get(String(body.auth_code));
      this.googleCodes.delete(String(body.auth_code));
      return waiting && (await sha256(String(body.code_verifier))) === waiting.challenge
        ? json(200, this.newSession({ person: waiting.person, method: "oauth" }))
        : failed(400, "bad_code_verifier");
    }
    if (this.renewalFault) {
      const { status, as } = this.renewalFault;
      return as === "json"
        ? failed(status, "over_request_rate_limit")
        : { status, headers: { "content-type": "text/html" }, body: "<p>Raw gateway page</p>" };
    }
    const key = String(body.refresh_token);
    const signedIn = this.renewalKeys.get(key);
    if (this.usedKeys.has(key)) {
      this.reusedKeys += 1;
    }
    if (!signedIn || this.refuseRenewal) {
      return failed(400, this.refusalCode);
    }
    this.renewalKeys.delete(key);
    this.usedKeys.add(key);
    return json(200, this.newSession(signedIn));
  }

  /** Stands for Supabase's redirect and Google's own pages, in one page of links. */
  private googlePage(query: URLSearchParams): FakeAnswer {
    const back = (values: Record<string, string>) => {
      const url = new URL(query.get("redirect_to") ?? "");
      url.search = new URLSearchParams(values).toString();
      return url.toString().replace(/&/g, "&amp;");
    };
    const choices = [`parent-a${GMAIL}`, `parent-b${GMAIL}`, "fam-a@example.test"].map((email) => {
      this.count += 1;
      const code = `google-code-${String(this.count)}`;
      const challenge = query.get("code_challenge") ?? "";
      this.googleCodes.set(code, { person: this.person(email), challenge });
      return `<a href="${back({ code })}">Use ${email}</a>`;
    });
    const refused = { error: "server_error", error_code: "unexpected_failure" };
    return {
      status: 200,
      headers: { "content-type": "text/html" },
      body: `<!doctype html><html lang="en"><title>Pretend Google</title><h1>Pretend Google</h1>
        ${choices.join("<br>")}<br>
        <a href="${back({ error: "access_denied", error_description: "Raw Google text" })}">Cancel</a><br>
        <a href="${back({ ...refused, error_description: "Raw Google text" })}">Fail</a><br>
        <a href="${back({ code: "never-issued" })}">Old code</a></html>`,
    };
  }

  private person(email: string): Person {
    const known = this.people.get(email);
    if (known) {
      return known;
    }
    const person = { id: crypto.randomUUID(), email, name: NAME_CANARY };
    this.people.set(email, person);
    return person;
  }

  private newSession(signedIn: SignedInAs) {
    this.count += 1;
    const access_token = `pass-${String(this.count)}`;
    const refresh_token = `renewal-${String(this.count)}`;
    this.passes.set(access_token, signedIn);
    this.renewalKeys.set(refresh_token, signedIn);
    const { id, email, name } = signedIn.person;
    return {
      access_token,
      refresh_token,
      token_type: "bearer",
      expires_in: 900,
      expires_at: Math.floor(Date.now() / 1000) + 900,
      user: {
        id,
        email,
        aud: "authenticated",
        role: "authenticated",
        app_metadata: {},
        user_metadata: { full_name: name, avatar_url: "https://photo.invalid/x.png" },
        created_at: STARTED,
      },
    };
  }

  // ----- Our API -----

  private familyOf(email: string): Family | undefined {
    const person = this.people.get(email);
    return person && this.families.get(person.id);
  }

  private createFamily(person: Person, timeZone: string): Family {
    const family: Family = {
      ref: crypto.randomUUID(),
      timeZone,
      accepted: new Map(),
      storage: null,
      settings: {
        country: null,
        checkins_on: true,
        prompt_hours: { start: "09:00", end: "20:00" },
        version: 1,
      },
      finishedSteps: new Set(),
      children: [],
    };
    this.families.set(person.id, family);
    return family;
  }

  private edited(key: string, text: string): string {
    const edits = this.wordingEdits.get(key) ?? 0;
    return edits === 0 ? text : `${text} (changed ${String(edits)})`;
  }

  private item(key: (typeof ITEMS)[number]) {
    const text = this.edited(
      key,
      {
        adult_caregiver: "[POLICY_COPY: ADULT_CAREGIVER] I am an adult caring for this child.",
        provider_notice:
          "[POLICY_COPY: PROVIDER_NOTICE] My messages are sent to the model provider in order to answer.",
        not_medical:
          "[POLICY_COPY: NOT_MEDICAL] This is not a medical or diagnostic product.",
      }[key],
    );
    return { text, version: versionOf(text) };
  }

  // DECISION_PENDING D02, D06, D10, D40: the wording and the period are test values.
  private storage() {
    const on = [
      this.edited("storage", "[POLICY_COPY: STORAGE_EXPLANATION]"),
      "Messages and replies, for the time shown below",
      "Moments, plans, goals and check-ins, until you delete them",
      "The conversation's safety codes, with no text",
    ];
    const off = [
      this.edited("storage", "[POLICY_COPY: STORAGE_EXPLANATION]"),
      "The app stops until saving is on again",
      "Kept until you delete them: the account, any child profile, the consent record and any safety event (codes, no text)",
    ];
    const raw_text_period = "P12M";
    return { on, off, raw_text_period, version: versionOf([...on, ...off].join()) };
  }

  private nextStep(family: Family | undefined): Schemas["NextStep"] {
    if (!family) {
      return "account";
    }
    if (ITEMS.some((key) => family.accepted.get(key)?.version !== this.item(key).version)) {
      return "consent";
    }
    if (family.storage?.wording !== this.storage().version) {
      return "storage";
    }
    if (!family.finishedSteps.has("preferences")) {
      return "preferences";
    }
    return family.storage.on && !family.finishedSteps.has("child") ? "child" : "done";
  }

  private session(family: Family | undefined): Schemas["Session"] {
    const year = new Date().getFullYear();
    return {
      account: family !== undefined,
      ...(family && { account_ref: family.ref }),
      next_step: this.nextStep(family),
      storage_on: family?.storage?.on ?? null,
      limits: { alias_max_chars: 40, birth_year_min: year - 16, birth_year_max: year - 5 },
      family_safety_mark: null,
    };
  }

  private consent(family: Family): Schemas["Consent"] {
    const { version: text_version, ...wording } = this.storage();
    return {
      items: ITEMS.map((key) => {
        const { text, version } = this.item(key);
        const accepted = family.accepted.get(key);
        return {
          key,
          text,
          text_version: version,
          accepted_at: accepted?.version === version ? accepted.at : null,
          first_accepted_at: accepted?.first ?? null,
        };
      }),
      storage_wording: { ...wording, text_version },
      storage: {
        storage_on: family.storage?.on ?? null,
        version: family.storage?.version ?? null,
        chosen_at: family.storage?.at ?? null,
      },
    };
  }

  private settings(family: Family): Schemas["Settings"] {
    return {
      ...family.settings,
      country_codes: ["AE", "AU", "CA", "GB", "IN", "PK", "US"],
      // A test value: no contact has been verified anywhere (D01).
      country_has_verified_contacts: family.settings.country === "PK",
      time_zone: family.timeZone,
      defaults: { checkins_on: true, prompt_hours: { start: "09:00", end: "20:00" } },
    };
  }

  private ageInMonths(child: { birth_year: number; birth_month: number }): number {
    const now = new Date();
    return (now.getFullYear() - child.birth_year) * 12 + now.getMonth() + 1 - child.birth_month;
  }

  private child(child: Omit<Schemas["Child"], "coverage">): Schemas["Child"] {
    const months = this.ageInMonths(child);
    const covered = months < 144 || this.olderBandOpen;
    return {
      ...child,
      coverage: months >= 192 ? "out_of_cohort" : covered ? "covered" : "not_covered_yet",
    };
  }

  private childProblem(
    family: Family,
    wanted: Omit<Schemas["Child"], "coverage" | "version">,
    isNew: boolean,
  ): FakeAnswer | null {
    if (!/^[\p{L}\p{M}\p{N} '’-]{1,40}$/u.test(wanted.alias)) {
      const message = "Use letters, numbers, spaces, hyphens and apostrophes only.";
      return refuse(400, "invalid_input", "alias_invalid", [{ field: "alias", message }]);
    }
    const same = (one: string) => one.toLocaleLowerCase() === wanted.alias.toLocaleLowerCase();
    if (family.children.some((one) => one.id !== wanted.id && same(one.alias))) {
      const message = "This nickname is already used.";
      return refuse(409, "conflict", "alias_taken", [{ field: "alias", message }]);
    }
    const months = this.ageInMonths(wanted);
    if (months < 60 || (isNew && months >= 192)) {
      const message = "This version covers children aged 5 to 15.";
      return refuse(400, "invalid_input", "age_out_of_range", [{ field: "birth_year", message }]);
    }
    return null;
  }

  private api(
    operation: string,
    query: URLSearchParams,
    body: Record<string, unknown>,
    pass: string,
  ): FakeAnswer {
    if (this.cannotCheck) {
      return json(503, {
        code: "sign_in_unavailable",
        message: "Server message for the parent.",
        retry_after: 5,
      } satisfies ApiError);
    }
    const signedIn = this.passes.get(pass);
    if (!signedIn) {
      return refuse(401, "not_signed_in", "session_expired");
    }
    if (signedIn.method === "password") {
      return refuse(401, "not_signed_in", "sign_in_method_not_allowed");
    }
    if (signedIn.method === "oauth" && !signedIn.person.email.endsWith(GMAIL)) {
      return refuse(401, "not_signed_in", "use_email_code");
    }
    const existing = this.families.get(signedIn.person.id);
    if (operation === "GET /api/session") {
      return json(200, this.session(existing));
    }
    if (operation === "POST /api/account") {
      if (existing) {
        return json(200, this.session(existing));
      }
      try {
        new Intl.DateTimeFormat("en", { timeZone: String(body.time_zone) });
      } catch {
        return refuse(400, "invalid_input", "time_zone_unknown");
      }
      return json(201, this.session(this.createFamily(signedIn.person, String(body.time_zone))));
    }
    if (!existing) {
      return refuse(403, "not_allowed", "account_required");
    }
    return this.familyApi(operation, query, body, existing);
  }

  private familyApi(
    operation: string,
    query: URLSearchParams,
    body: Record<string, unknown>,
    family: Family,
  ): FakeAnswer {
    const now = new Date().toISOString();
    const step = this.nextStep(family);
    const consentMissing = refuse(403, "not_allowed", "consent_required");
    switch (operation) {
      case "GET /api/consent":
        return json(200, this.consent(family));
      case "POST /api/consent/items": {
        const { items } = body as unknown as Schemas["ConsentItemsAccept"];
        const stale = items.filter((one) => one.text_version !== this.item(one.key).version);
        if (stale.length > 0) {
          const fields = stale.map(({ key }) => ({ field: key, message: "Changed." }));
          return refuse(409, "conflict", "text_changed", fields);
        }
        for (const { key, text_version } of items) {
          const first = family.accepted.get(key)?.first ?? now;
          family.accepted.set(key, { version: text_version, at: now, first });
        }
        return json(200, this.consent(family));
      }
      case "PUT /api/consent/storage": {
        const choice = body as unknown as Schemas["StorageChoice"];
        // Saving on needs today's words agreed to; off, any earlier agreement.
        const hasAgreed = choice.storage_on
          ? step !== "consent"
          : family.accepted.size >= ITEMS.length;
        if (!hasAgreed) {
          return consentMissing;
        }
        if (choice.text_version !== this.storage().version) {
          return refuse(409, "conflict", "text_changed");
        }
        if (choice.version !== (family.storage?.version ?? null)) {
          return refuse(409, "conflict", "stale_version");
        }
        family.storage = {
          on: choice.storage_on,
          version: (choice.version ?? 0) + 1,
          at: now,
          wording: choice.text_version,
        };
        return json(200, this.consent(family));
      }
      case "GET /api/settings":
      case "PUT /api/settings": {
        if (family.accepted.size < ITEMS.length) {
          return consentMissing;
        }
        if (operation.startsWith("PUT")) {
          const { time_zone, ...update } = body as unknown as Schemas["SettingsUpdate"];
          if (update.version !== family.settings.version) {
            return refuse(409, "conflict", "stale_version");
          }
          family.settings = { ...update, version: update.version + 1 };
          family.timeZone = time_zone;
          family.finishedSteps.add("preferences");
        }
        return json(200, this.settings(family));
      }
    }
    if (step === "consent" || step === "storage") {
      return consentMissing;
    }
    if (operation === "POST /api/onboarding/skip") {
      family.finishedSteps.add(body.step as "preferences" | "child");
      return json(200, this.session(family));
    }
    if (operation === "GET /api/conversation") {
      return family.storage?.on ? this.conversation(family) : refuse(403, "not_allowed", "storage_off");
    }
    if (operation === "POST /api/messages") {
      return family.storage?.on
        ? this.message(family, body as unknown as Schemas["MessageInput"])
        : refuse(403, "not_allowed", "storage_off");
    }
    if (operation === "GET /api/children") {
      const from = Number(query.get("cursor") ?? 0);
      const upTo = from + this.pageSize;
      const items = family.children.slice(from, upTo).map((one) => this.child(one));
      const next_cursor = upTo < family.children.length ? String(upTo) : null;
      return json(200, { items, next_cursor } satisfies Schemas["ChildPage"]);
    }
    if (operation === "POST /api/children") {
      return this.addChild(family, body as unknown as Schemas["ChildCreate"]);
    }
    const childId = /^PATCH \/api\/children\/(.+)$/.exec(operation)?.[1];
    const found = family.children.find((one) => one.id === childId);
    if (!found) {
      return refuse(404, "not_found");
    }
    const { version, ...changes } = body as unknown as Schemas["ChildUpdate"];
    if (version !== found.version) {
      return json(409, {
        code: "conflict",
        message: "Server message for the parent.",
        reason: "stale_version",
        current: this.child(found),
      } satisfies Schemas["ChildConflict"]);
    }
    const wanted = { ...found, ...changes, alias: tidy(changes.alias ?? found.alias) };
    const problem = this.childProblem(family, wanted, false);
    if (problem) {
      return problem;
    }
    Object.assign(found, wanted, { version: version + 1 });
    return json(200, this.child(found));
  }

  private talkOf(family: Family): TalkRecord {
    let talk = this.talks.get(family.ref);
    if (!talk) {
      talk = { conversationId: crypto.randomUUID(), mark: { boot: "0", epoch: "0" }, turns: [] };
      this.talks.set(family.ref, talk);
    }
    return talk;
  }

  /** A message sent twice is answered once, with the same answer. */
  private message(family: Family, sent: Schemas["MessageInput"]): FakeAnswer {
    const talk = this.talkOf(family);
    const before = talk.turns.find((one) => one.client_message_id === sent.client_message_id);
    if (before?.reply) {
      return json(200, before.reply);
    }
    const danger = sent.text.toLowerCase().includes(PRACTICE_DANGER);
    const how = this.talkNext.shift() ?? (danger ? "help" : "advice");
    if (how === "help") {
      talk.mark = { boot: "1", epoch: String(Number(talk.mark.epoch) + 1) };
    }
    const reply = this.reply(family, talk, sent, how);
    const now = new Date().toISOString();
    talk.turns.push({
      client_message_id: sent.client_message_id,
      received_at: now,
      text: sent.text,
      child_id: sent.child_id ?? null,
      state: "answered",
      delivered_at: now,
      reply,
    });
    return json(200, reply);
  }

  private reply(
    family: Family,
    talk: TalkRecord,
    sent: Schemas["MessageInput"],
    how: TalkReply,
  ): Schemas["SafetyReply"] | Schemas["RoutineReply"] {
    if (how === "help") {
      return {
        kind: "safety",
        blocks: [{ type: "notice", source: "locked", text: PRACTICE_HELP }],
        cards: [],
        contacts: [{ name: "Practice helpline", number: "0000" }],
        next_step: { type: "none" },
        save_status: "saved",
        family_safety_mark: talk.mark,
        conversation_id: talk.conversationId,
        reply_id: crypto.randomUUID(),
      };
    }
    const only = family.children.length === 1 ? family.children[0]?.id : undefined;
    const advice = how === "advice";
    return {
      kind: advice ? "guidance" : how === "general" ? "fallback" : "clarify",
      reply_id: crypto.randomUUID(),
      conversation_id: talk.conversationId,
      client_message_id: sent.client_message_id,
      child_id: how === "which_child" ? null : (sent.child_id ?? only ?? null),
      blocks: PRACTICE[how].map(([type, text]) => ({
        type,
        source: "locked" as const,
        text,
        claim_ids: [],
      })),
      cards: advice ? [{ version_id: crypto.randomUUID(), content_class: 1 }] : [],
      next_step:
        how === "which_child"
          ? { type: "question", purpose: "which_child", text: "Practice: which child is this about?" }
          : { type: "none" },
      save_status: "saved",
      label: "current",
      withdrawn: false,
      family_safety_mark: talk.mark,
      gated_at: talk.mark,
    };
  }

  private conversation(family: Family): FakeAnswer {
    const talk = this.talkOf(family);
    return json(200, {
      conversation_id: talk.turns.length > 0 ? talk.conversationId : null,
      turns: talk.turns,
      next_cursor: null,
      family_safety_mark: talk.mark,
    } satisfies Schemas["Conversation"]);
  }

  private addChild(family: Family, wanted: Schemas["ChildCreate"]): FakeAnswer {
    if (!family.storage?.on) {
      return refuse(403, "not_allowed", "storage_off");
    }
    const child = { ...wanted, alias: tidy(wanted.alias), version: 1 };
    const existing = family.children.find((one) => one.id === child.id);
    if (existing) {
      const isRetry =
        existing.alias === child.alias &&
        existing.birth_year === child.birth_year &&
        existing.birth_month === child.birth_month;
      return isRetry
        ? json(200, this.child(existing))
        : refuse(409, "conflict", "id_reused");
    }
    const problem = this.childProblem(family, child, true);
    if (problem) {
      return problem;
    }
    family.children.push(child);
    family.finishedSteps.add("child");
    return json(201, this.child(child));
  }
}
