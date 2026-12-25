// The only file that uses Supabase's client. The browser calls the sign-in
// service for signing in and nothing else (founder record 17). The client keeps
// the sign-in in this browser's storage, renews it, and keeps tabs in step.
import {
  AuthClient,
  isAuthApiError,
  isAuthRetryableFetchError,
  type AuthError,
  type Session,
} from "@supabase/auth-js";
import { SIGN_IN_STORAGE_KEY, type SignInSettings } from "./settings";

/** Who signed in. The client also holds a name and photo after Google: never read them. */
export interface Who {
  id: string;
  email: string;
}

export type SendCodeResult = "sent" | "bad_email" | "too_many" | "unavailable";
export type CheckCodeResult = "signed_in" | "wrong" | "too_many" | "unavailable";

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
  current: () => Promise<Who | "nobody" | "unavailable">;
  onChange: (listener: (change: SignInChange) => void) => void;
  sendCode: (email: string) => Promise<SendCodeResult>;
  checkCode: (email: string, code: string) => Promise<CheckCodeResult>;
  /** The pass for `accountId`; `renew` asks for a new one first. */
  passFor: (accountId: string, renew?: boolean) => Promise<Pass>;
  /** Ends this device's sign-in. `onPurpose` also clears every other open tab. */
  signOutHere: (onPurpose: boolean) => Promise<void>;
  close: () => void;
}

/** Tells the parent's other open tabs what the client's own events cannot. */
const TABS_CHANNEL = "parvarish-tabs";

const whoOf = ({ user }: Session): Who => ({ id: user.id, email: user.email ?? "" });

const isUnreachable = (error: AuthError) =>
  isAuthRetryableFetchError(error) || !isAuthApiError(error) || error.status >= 500;

export function createSignIn({ address, key }: SignInSettings): SignIn {
  const client = new AuthClient({
    url: `${address}/auth/v1`,
    headers: { apikey: key },
    storageKey: SIGN_IN_STORAGE_KEY,
    flowType: "pkce",
    // Our one return page finishes a Google sign-in itself.
    detectSessionInUrl: false,
  });
  const tabs = new BroadcastChannel(TABS_CHANNEL);
  const listeners = new Set<(change: SignInChange) => void>();
  const tell = (change: SignInChange) => {
    for (const listener of listeners) {
      listener(change);
    }
  };
  /** Set while this tab signs out; called as soon as the device is clear. */
  let deviceCleared: (() => void) | null = null;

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
      tell({ kind: "signed_out", onPurpose: true });
    }
  };

  return {
    async current() {
      const { data, error } = await client.getSession();
      if (data.session) {
        return whoOf(data.session);
      }
      return error && isAuthRetryableFetchError(error) ? "unavailable" : "nobody";
    },

    onChange(listener) {
      listeners.add(listener);
    },

    async sendCode(email) {
      const { error } = await client.signInWithOtp({ email });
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

    async passFor(accountId, renew = false) {
      const { data, error } = renew ? await client.refreshSession() : await client.getSession();
      if (!data.session) {
        // The client does not always announce a refused renewal, so look here.
        return { state: error && isAuthRetryableFetchError(error) ? "unavailable" : "ended" };
      }
      const who = whoOf(data.session);
      return who.id === accountId
        ? { state: "ready", token: data.session.access_token }
        : { state: "someone_else", who };
    },

    async signOutHere(onPurpose) {
      if (onPurpose) {
        // Before the client's own event, so that other tabs know which kind it is.
        tabs.postMessage("signed-out");
      }
      // The client clears this device before it tells the service, so a slow or
      // unreachable service does not keep the parent waiting.
      const cleared = new Promise<void>((resolve) => {
        deviceCleared = resolve;
      });
      // The default scope would sign the parent out on every device.
      await Promise.race([cleared, client.signOut({ scope: "local" })]);
      deviceCleared = null;
    },

    close() {
      listeners.clear();
      tabs.close();
      void client.dispose();
    },
  };
}
