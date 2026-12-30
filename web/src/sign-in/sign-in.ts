// The only file that uses Supabase's client. The browser calls the sign-in
// service for signing in and nothing else (founder record 17). The client keeps
// the sign-in in this browser's storage, renews it, and keeps tabs in step.
import {
  AuthClient,
  isAuthApiError,
  isAuthRefreshDiscardedError,
  isAuthRetryableFetchError,
  isAuthSessionMissingError,
  type AuthError,
  type Session,
} from "@supabase/auth-js";
import { fetchInTime } from "../api/time-limit";
import { GOOGLE_RETURN_PAGE, type GoogleReturn } from "./google";
import { ATTEMPT_STORAGE_PREFIX, SIGN_IN_STORAGE_KEY, type SignInSettings } from "./settings";

/** Who signed in. The client also holds a name and photo after Google: never read them. */
export interface Who {
  id: string;
  email: string;
}

export type SendCodeResult = "sent" | "bad_email" | "too_many" | "unavailable";
export type CheckCodeResult = "signed_in" | "wrong" | "too_many" | "unavailable";
export type GoogleResult = "signed_in" | "cancelled" | "failed";

/** The pass for one account's request to our API, or why there is none. */
export type Pass =
  | { state: "ready"; token: string }
  /** The sign-in has ended, so the parent must sign in again. */
  | { state: "ended" }
  /** The service could not be reached. This is not an ended sign-in. */
  | { state: "unavailable" }
  /** Someone else is signed in on this device now. */
  | { state: "someone_else"; who: Who };

export type SignInChange =
  | { kind: "signed_in"; who: Who }
  /** `onPurpose` is false when the service refused to renew the sign-in. */
  | { kind: "signed_out"; onPurpose: boolean };

export interface SignIn {
  /** Who is signed in on this device when the page opens. */
  current: () => Promise<Who | "nobody" | "ended" | "unavailable">;
  onChange: (listener: (change: SignInChange) => void) => void;
  sendCode: (email: string) => Promise<SendCodeResult>;
  checkCode: (email: string, code: string) => Promise<CheckCodeResult>;
  /** The parent went back from a code being checked: its answer may do nothing. */
  giveUpCode: () => void;
  /** The address that starts a Google sign-in, or null when it can't be made. */
  googleAddress: () => Promise<string | null>;
  /** Finishes a Google sign-in on the return page. */
  finishGoogle: (back: GoogleReturn) => Promise<GoogleResult>;
  /** Called when the separate Google window has finished, in the page that waits. */
  onGoogleWindow: (listener: (result: GoogleResult) => void) => () => void;
  /** The pass for `accountId`. After our server refused one, name it to get another. */
  passFor: (accountId: string, refusedToken?: string) => Promise<Pass>;
  /** Ends this device's sign-in. `onPurpose` also clears every other open tab. */
  signOutHere: (onPurpose: boolean) => Promise<void>;
  /**
   * Ends every sign-in of `accountId`, this device's too. "failed" leaves this
   * device signed in; "not_signed_in" has already been told to the listeners. If
   * the parent signs out here meanwhile, the late answer changes nothing here.
   */
  signOutEverywhere: (accountId: string) => Promise<"done" | "failed" | "not_signed_in">;
  close: () => void;
}

/** Tells the parent's other open tabs what the client's own events cannot. */
const TABS_CHANNEL = "parvarish-tabs";

const GOOGLE_RESULTS: readonly GoogleResult[] = ["signed_in", "cancelled", "failed"];

const whoOf = ({ user }: Session): Who => ({ id: user.id, email: user.email ?? "" });

/** No usable answer came, so nothing is known about the sign-in itself. */
function isUnreachable(error: AuthError): boolean {
  // The service says the sign-in is gone; or another tab changed it meanwhile.
  if (isAuthSessionMissingError(error) || isAuthRefreshDiscardedError(error)) {
    return false;
  }
  return isAuthRetryableFetchError(error) || !isAuthApiError(error) || error.status >= 500;
}

/** False too when the browser allows no storage; the client then uses memory. */
function hasStoredSignIn(storageKey: string): boolean {
  try {
    return localStorage.getItem(storageKey) !== null;
  } catch {
    return false;
  }
}

/**
 * Takes the sign-in, and all that the client keeps with it, out of the
 * browser's storage at once. Returns what was there.
 */
function takeStoredSignIn(storageKey: string): Partial<Session> | null {
  try {
    const stored = localStorage.getItem(storageKey);
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith(storageKey)) {
        localStorage.removeItem(key);
      }
    }
    return stored === null ? null : (JSON.parse(stored) as Partial<Session> | null);
  } catch {
    return null;
  }
}

/** Notes a sign-in being checked. False when this browser doesn't keep the note. */
function noteAttempt(key: string): boolean {
  try {
    localStorage.setItem(key, "");
    return localStorage.getItem(key) !== null;
  } catch {
    return false;
  }
}

/** Removes the notes of every sign-in being checked, in any tab or window. */
function removeAttempts(prefix: string): void {
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith(prefix)) {
        localStorage.removeItem(key);
      }
    }
  } catch {
    // Nothing was noted either.
  }
}

/** The client takes this as the service's own refusal, and keeps nothing. */
const givenUp = () =>
  new Response(JSON.stringify({ code: 403, error_code: "given_up", msg: "Given up" }), {
    status: 403,
    headers: { "Content-Type": "application/json" },
  });

/** The two requests whose answer signs someone in. A renewal has its own guard. */
function startsSignIn({ pathname, searchParams }: URL): boolean {
  return pathname.endsWith("/verify") || searchParams.get("grant_type") === "pkce";
}

/**
 * The client deletes the sign-in when a renewal fails with anything but the
 * handful of server errors it knows: also after "too many requests", or a web
 * page from a firewall or a café's sign-on. Only the sign-in service's own
 * refusal may do that, so every other failure is passed on as a 503. The client
 * then keeps the sign-in and tries again.
 */
async function fetchForClient(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const response = await fetchInTime(input, init);
  const { searchParams } = new URL(input instanceof Request ? input.url : input);
  if (response.ok || searchParams.get("grant_type") !== "refresh_token") {
    return response;
  }
  const isJson = response.headers.get("Content-Type")?.includes("application/json") === true;
  const isRefusal = isJson && response.status < 500 && ![408, 425, 429].includes(response.status);
  return isRefusal ? response : new Response(null, { status: 503 });
}

export function createSignIn(
  { address, key }: SignInSettings,
  namespace: "parent" | "staff" = "parent",
): SignIn {
  // Neither the staff session nor its attempt notes may match a parent cleanup prefix.
  const staff = namespace === "staff";
  const storageKey = staff ? "parvarish-staff-sign-in" : SIGN_IN_STORAGE_KEY;
  const attemptPrefix = staff ? "parvarish-staff-attempt-" : ATTEMPT_STORAGE_PREFIX;
  const tabsChannel = staff ? "parvarish-staff-tabs" : TABS_CHANNEL;
  const returnPage = staff ? "/staff/" : GOOGLE_RETURN_PAGE;
  /** The client removes a refused sign-in while it starts, without a word to us. */
  const hadSignIn = hasStoredSignIn(storageKey);
  const client = new AuthClient({
    url: `${address}/auth/v1`,
    headers: { apikey: key },
    storageKey,
    flowType: "pkce",
    // Our one return page finishes a Google sign-in itself.
    detectSessionInUrl: false,
    fetch: (input: RequestInfo | URL, init?: RequestInit) => {
      const address = new URL(input instanceof Request ? input.url : input);
      return startsSignIn(address) ? attempt(input, init) : fetchForClient(input, init);
    },
  });
  const tabs = new BroadcastChannel(tabsChannel);
  const listeners = new Set<(change: SignInChange) => void>();
  const windowListeners = new Set<(result: GoogleResult) => void>();
  const tell = (change: SignInChange) => {
    for (const listener of listeners) {
      listener(change);
    }
  };
  /** Set while this tab signs out; called as soon as the device is clear. */
  let deviceCleared: (() => void) | null = null;
  /** Gives up each sign-in that this page is having checked. */
  const attempts = new Set<() => void>();
  /** Counts the times that someone left on purpose, in this tab or another. */
  let departures = 0;
  /** The request to end every sign-in, while it is out. True if it worked. */
  const endingAll = new Map<string, Promise<boolean>>();

  const giveUpAttempts = () => {
    for (const giveUp of attempts) {
      giveUp();
    }
  };
  const departed = () => {
    departures += 1;
    giveUpAttempts();
  };

  /**
   * Asks the service to sign someone in. If they leave before the answer, in any
   * tab, it signs nobody in: the client gets a refusal at once, and the sign-in
   * that the service may still have made is ended there.
   */
  async function attempt(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const note = `${attemptPrefix}${crypto.randomUUID()}`;
    const isNoted = noteAttempt(note);
    let isGivenUp = false;
    let giveUp: () => void = () => undefined;
    const refusal = new Promise<Response>((resolve) => {
      giveUp = () => {
        isGivenUp = true;
        resolve(givenUp());
      };
    });
    attempts.add(giveUp);

    async function answer(): Promise<Response> {
      const response = await fetchForClient(input, init);
      if (!response.ok) {
        return response;
      }
      const body = (await response.json()) as Partial<Session>;
      // The note is what another tab or window removes, so it decides too.
      if (isGivenUp || (isNoted && localStorage.getItem(note) === null)) {
        endAtService(body).catch(() => undefined);
        return givenUp();
      }
      // Read already, so that the client keeps it before any press can come between.
      return Object.assign(new Response(null, { headers: response.headers }), {
        json: () => Promise.resolve(body),
      });
    }

    try {
      return await Promise.race([answer(), refusal]);
    } finally {
      attempts.delete(giveUp);
      if (isNoted) {
        localStorage.removeItem(note);
      }
    }
  }

  // The callback must not wait for the client: it would wait for itself.
  client.onAuthStateChange((event, session) => {
    if (event === "SIGNED_OUT") {
      if (deviceCleared) {
        deviceCleared();
      } else {
        tell({ kind: "signed_out", onPurpose: false });
      }
    } else if (event !== "INITIAL_SESSION" && session) {
      tell({ kind: "signed_in", who: whoOf(session) });
    }
  });
  // A sign-out on purpose and a refused renewal send other tabs the same event.
  // Only the first may clear what a parent has typed there.
  tabs.onmessage = ({ data }: MessageEvent<unknown>) => {
    if (data === "signed-out") {
      departed();
      tell({ kind: "signed_out", onPurpose: true });
    }
    const result = GOOGLE_RESULTS.find((one) => data === `google ${one}`);
    if (result) {
      for (const listener of windowListeners) {
        listener(result);
      }
    }
  };

  async function passFor(accountId: string, refusedToken?: string): Promise<Pass> {
    let { data, error } = await client.getSession();
    if (data.session && data.session.access_token === refusedToken) {
      const renewed = await client.refreshSession();
      error = renewed.error;
      // Whatever the renewal says, what is stored now decides: another tab may
      // have renewed at the same moment, or signed in as someone else.
      if (!error || !isUnreachable(error)) {
        ({ data } = await client.getSession());
      }
      if (data.session?.access_token === refusedToken) {
        return { state: error && isUnreachable(error) ? "unavailable" : "ended" };
      }
    }
    if (!data.session) {
      // The client does not always announce a refused renewal, so look here.
      return { state: error && isUnreachable(error) ? "unavailable" : "ended" };
    }
    const who = whoOf(data.session);
    return who.id === accountId
      ? { state: "ready", token: data.session.access_token }
      : { state: "someone_else", who };
  }

  /**
   * Tells the service that a sign-in already gone from this device has ended.
   * Nothing waits for it, and nothing it gets back is kept.
   */
  async function endAtService({ access_token, refresh_token, expires_at = 0 }: Partial<Session>) {
    // The default scope would sign the parent out on every device.
    const end = (pass: string) => client.admin.signOut(pass, "local");
    if (access_token !== undefined && expires_at * 1000 > Date.now()) {
      const { error } = await end(access_token);
      if (!error || isUnreachable(error)) {
        return;
      }
    }
    // The service takes only a pass that still works, and this phone's clock may
    // be wrong about that. So ask for one last pass.
    const renewed = await fetchInTime(`${address}/auth/v1/token?grant_type=refresh_token`, {
      method: "POST",
      headers: { apikey: key, "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token }),
    });
    if (renewed.ok) {
      await end(((await renewed.json()) as Session).access_token);
    }
  }

  /** Takes the sign-in off this device, in the press itself. Returns what was there. */
  function clearDevice(onPurpose: boolean): { ended: Partial<Session> | null; cleared: Promise<unknown> } {
    if (onPurpose) {
      // Before the client's own event, so that other tabs know which kind it is.
      tabs.postMessage("signed-out");
      removeAttempts(attemptPrefix);
      departed();
    }
    // First, and in the press itself. With a pass that has run out, the client
    // would try to renew it for half a minute before clearing anything, and the
    // next person to open the app would be signed in as this parent. It would
    // then clear whatever sign-in it found, even the next person's.
    const ended = takeStoredSignIn(storageKey);
    // The client finds nothing now, so it only tells this page and other tabs.
    // Where the browser allows no storage, it clears its own memory here.
    const isClear = new Promise<void>((resolve) => {
      deviceCleared = resolve;
    });
    const cleared = Promise.race([isClear, client.signOut({ scope: "local" })]).finally(() => {
      deviceCleared = null;
    });
    return { ended, cleared };
  }

  return {
    async current() {
      const { data, error } = await client.getSession();
      if (data.session) {
        return whoOf(data.session);
      }
      if (error && isUnreachable(error)) {
        return "unavailable";
      }
      return hadSignIn ? "ended" : "nobody";
    },

    onChange(listener) {
      listeners.add(listener);
    },

    async sendCode(email) {
      const { error } = await client.signInWithOtp({
        email,
        options: { shouldCreateUser: !staff },
      });
      if (!error) {
        return "sent";
      }
      if (isAuthApiError(error) && error.status === 429) {
        return "too_many";
      }
      const isBadEmail =
        error.code === "email_address_invalid" || error.code === "validation_failed";
      return isBadEmail ? "bad_email" : "unavailable";
    },

    async checkCode(email, code) {
      const { error } = await client.verifyOtp({ email, token: code, type: "email" });
      if (!error) {
        return "signed_in";
      }
      if (isUnreachable(error)) {
        return "unavailable";
      }
      return error.status === 429 ? "too_many" : "wrong";
    },

    giveUpCode: giveUpAttempts,

    async googleAddress() {
      const { data, error } = await client.signInWithOAuth({
        provider: "google",
        options: {
          redirectTo: `${window.location.origin}${returnPage}`,
          // Families share devices, so Google always asks which account.
          queryParams: { prompt: "select_account" },
          skipBrowserRedirect: true,
        },
      });
      return error ? null : data.url;
    },

    async finishGoogle({ result: returned, code, inWindow }) {
      let result: GoogleResult = returned === "cancelled" ? "cancelled" : "failed";
      if (code !== undefined) {
        const { error } = await client.exchangeCodeForSession(code);
        result = error ? "failed" : "signed_in";
      }
      if (inWindow) {
        tabs.postMessage(`google ${result}`);
      }
      return result;
    },

    onGoogleWindow(listener) {
      windowListeners.add(listener);
      return () => windowListeners.delete(listener);
    },

    passFor,

    async signOutEverywhere(accountId) {
      const before = departures;
      const pass = await passFor(accountId);
      if (departures !== before) {
        return "not_signed_in";
      }
      if (pass.state === "someone_else") {
        tell({ kind: "signed_in", who: pass.who });
      } else if (pass.state === "ended") {
        tell({ kind: "signed_out", onPurpose: false });
      }
      if (pass.state !== "ready") {
        return pass.state === "unavailable" ? "failed" : "not_signed_in";
      }
      // Not the client's own `signOut`: it takes some refusals for a success, and
      // it clears whoever is signed in here by the time the answer comes.
      const request = client.admin.signOut(pass.token, "global").then(({ error }) => !error);
      endingAll.set(accountId, request);
      const isDone = await request.finally(() => {
        if (endingAll.get(accountId) === request) {
          endingAll.delete(accountId);
        }
      });
      if (isDone && departures === before) {
        await clearDevice(true).cleared;
      }
      return isDone ? "done" : "failed";
    },

    async signOutHere(onPurpose) {
      const { ended, cleared } = clearDevice(onPurpose);
      if (ended) {
        // Signing out everywhere includes this device, and needs the same pass.
        const pending = ended.user && endingAll.get(ended.user.id);
        const isEnded = pending ?? Promise.resolve(false);
        isEnded.then((done) => (done ? undefined : endAtService(ended))).catch(() => undefined);
      }
      await cleared;
    },

    close() {
      listeners.clear();
      tabs.close();
      void client.dispose();
    },
  };
}
