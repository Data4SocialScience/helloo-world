// Every call to our own API, typed from the contract. One Api belongs to one
// account: if someone else is signed in now, nothing is sent.
import type { SignIn, Who } from "../sign-in/sign-in";
import type { components } from "./contract.generated";
import { fetchInTime } from "./time-limit";

type Schemas = components["schemas"];
export type Session = Schemas["Session"];
export type Consent = Schemas["Consent"];
export type Settings = Schemas["Settings"];
export type SettingsUpdate = Schemas["SettingsUpdate"];
export type Child = Schemas["Child"];
export type FieldErrors = Schemas["FieldErrors"];

/** The Error body, or ChildConflict, which adds the current child. */
export type Refusal = Schemas["Error"] & { current?: Child };

export type Answer<T> =
  | { ok: true; data: T }
  /** The server said no; `refusal` says why. */
  | { ok: false; why: "refused"; refusal: Refusal }
  /**
   * No usable answer: offline, a fault, or "can't check right now".
   * `signInDown`: who could not reach the sign-in service, if that is why.
   */
  | { ok: false; why: "unavailable"; signInDown?: "browser" | "server" }
  /** The sign-in ended. The sign-in prompt is already open over the page. */
  | { ok: false; why: "signed_out" };

export interface ApiEvents {
  /** The sign-in ended, so the parent has to sign in again. */
  onEnded: () => void;
  /** Our server will not accept this way of signing in. */
  onNotAccepted: (reason: "use_email_code" | "sign_in_method_not_allowed") => void;
  onSomeoneElse: (who: Who) => void;
  /** The account's state has changed: consent, saving or the account itself. */
  onStateChanged: () => void;
}

export interface Api {
  getSession: () => Promise<Answer<Session>>;
  createAccount: (timeZone: string) => Promise<Answer<Session>>;
  getConsent: () => Promise<Answer<Consent>>;
  acceptItems: (items: Schemas["ConsentItemsAccept"]["items"]) => Promise<Answer<Consent>>;
  chooseStorage: (choice: Schemas["StorageChoice"]) => Promise<Answer<Consent>>;
  getSettings: () => Promise<Answer<Settings>>;
  putSettings: (settings: Schemas["SettingsUpdate"]) => Promise<Answer<Settings>>;
  skipStep: (step: Schemas["OnboardingSkip"]["step"]) => Promise<Answer<Session>>;
  listChildren: () => Promise<Answer<Child[]>>;
  createChild: (child: Schemas["ChildCreate"]) => Promise<Answer<Child>>;
  updateChild: (id: string, changes: Schemas["ChildUpdate"]) => Promise<Answer<Child>>;
}

const SIGNED_OUT = { ok: false, why: "signed_out" } as const;
const UNAVAILABLE = { ok: false, why: "unavailable" } as const;

async function bodyOf(response: Response): Promise<object | null> {
  try {
    const body: unknown = await response.json();
    return typeof body === "object" ? body : null;
  } catch {
    return null;
  }
}

export function createApi(signIn: SignIn, accountId: string, events: ApiEvents): Api {
  async function call<T>(
    method: "GET" | "POST" | "PUT" | "PATCH",
    path: string,
    body?: object,
    refusedToken?: string,
  ): Promise<Answer<T>> {
    const pass = await signIn.passFor(accountId, refusedToken);
    if (pass.state === "someone_else") {
      events.onSomeoneElse(pass.who);
      return SIGNED_OUT;
    }
    if (pass.state === "ended") {
      events.onEnded();
      return SIGNED_OUT;
    }
    if (pass.state === "unavailable") {
      return { ...UNAVAILABLE, signInDown: "browser" };
    }

    let response: Response;
    try {
      response = await fetchInTime(path, {
        method,
        cache: "no-store",
        headers: {
          Authorization: `Bearer ${pass.token}`,
          ...(body && { "Content-Type": "application/json" }),
        },
        ...(body && { body: JSON.stringify(body) }),
      });
    } catch {
      return UNAVAILABLE;
    }
    const answer = await bodyOf(response);
    if (answer === null || response.status >= 500) {
      const { code } = (answer ?? {}) as Partial<Refusal>;
      return code === "sign_in_unavailable"
        ? { ...UNAVAILABLE, signInDown: "server" }
        : UNAVAILABLE;
    }
    if (response.ok) {
      return { ok: true, data: answer as T };
    }

    const refusal = answer as Refusal;
    const { reason } = refusal;
    if (response.status === 401) {
      if (reason === "use_email_code" || reason === "sign_in_method_not_allowed") {
        events.onNotAccepted(reason);
        return SIGNED_OUT;
      }
      if (refusedToken === undefined) {
        return call<T>(method, path, body, pass.token);
      }
      events.onEnded();
      return SIGNED_OUT;
    }
    if (
      reason === "consent_required" ||
      reason === "storage_off" ||
      reason === "account_required"
    ) {
      events.onStateChanged();
    }
    return { ok: false, why: "refused", refusal };
  }

  return {
    getSession: () => call("GET", "/api/session"),
    createAccount: (time_zone) => call("POST", "/api/account", { time_zone }),
    getConsent: () => call("GET", "/api/consent"),
    acceptItems: (items) => call("POST", "/api/consent/items", { items }),
    chooseStorage: (choice) => call("PUT", "/api/consent/storage", choice),
    getSettings: () => call("GET", "/api/settings"),
    putSettings: (settings) => call("PUT", "/api/settings", settings),
    skipStep: (step) => call("POST", "/api/onboarding/skip", { step }),
    async listChildren() {
      const children: Child[] = [];
      let cursor: string | null = null;
      do {
        const next: string = cursor === null ? "" : `&cursor=${encodeURIComponent(cursor)}`;
        const page: Answer<Schemas["ChildPage"]> = await call(
          "GET",
          `/api/children?limit=100${next}`,
        );
        if (!page.ok) {
          return page;
        }
        children.push(...page.data.items);
        cursor = page.data.next_cursor;
      } while (cursor !== null);
      return { ok: true, data: children };
    },
    createChild: (child) => call("POST", "/api/children", child),
    updateChild: (id, changes) => call("PATCH", `/api/children/${encodeURIComponent(id)}`, changes),
  };
}
