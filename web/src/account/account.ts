// Who is using the app and how far they are. It lives outside React, so that
// a sign-in or sign-out in any tab clears the page before anything is drawn.
import { createApi, type Api, type Session } from "../api/api";
import type { SignIn, Who } from "../sign-in/sign-in";

/** Why the sign-in page is shown, when there is something to say. */
export type SignInNotice = "ended" | "use_email_code" | "sign_in_method_not_allowed";

export type AccountState =
  | { status: "checking" }
  | { status: "nobody"; notice?: SignInNotice }
  /** Something could not be reached. Nothing is cleared. */
  | { status: "unavailable" }
  | { status: "ready"; who: Who; session: Session; api: Api };

export interface AccountOptions {
  signIn: SignIn;
  /** Moves this tab to one of our own pages. */
  goTo: (path: string) => Promise<void>;
  /** Starts the page afresh, as the browser's reload button does. */
  reload: () => void;
}

export interface Account {
  getState: () => AccountState;
  subscribe: (listener: () => void) => () => void;
  signIn: SignIn;
  /** Asks the server again where the parent is, for example after a saved step. */
  refresh: () => Promise<void>;
  retry: () => Promise<void>;
  signOut: (goTo?: "/" | "/sign-in") => Promise<void>;
}

export function createAccount({ signIn, goTo, reload }: AccountOptions): Account {
  let state: AccountState = { status: "checking" };
  /** Whose page this is. Null when nobody is signed in. */
  let open: { who: Who; api: Api } | null = null;
  let signInDown = false;
  const listeners = new Set<() => void>();

  const set = (next: AccountState) => {
    state = next;
    for (const listener of listeners) {
      listener();
    }
  };

  /** Clears the page and memory first, then goes to `path`. */
  async function leave(path: string, clearDevice: boolean, notice?: SignInNotice) {
    open = null;
    set({ status: "checking" });
    if (clearDevice) {
      // Only the parent's own sign-out clears what is typed in other tabs.
      await signIn.signOutHere(notice === undefined);
    }
    await goTo(path);
    set({ status: "nobody", ...(notice && { notice }) });
  }

  function enter(who: Who) {
    const api = createApi(signIn, who.id, {
      onEnded: () => {
        if (open?.api === api) {
          void leave("/sign-in", true, "ended");
        }
      },
      onNotAccepted: (reason) => {
        if (open?.api === api) {
          void leave("/sign-in", true, reason);
        }
      },
      onSomeoneElse: (other) => {
        if (open?.api === api) {
          void change(other);
        }
      },
      onStateChanged: () => {
        if (open?.api === api && state.status === "ready") {
          void load();
        }
      },
    });
    open = { who, api };
    return load();
  }

  /** A different account: the earlier one's page goes before anything else. */
  async function change(who: Who) {
    open = null;
    set({ status: "checking" });
    await goTo("/");
    await enter(who);
  }

  async function load() {
    const mine = open;
    if (!mine) {
      return;
    }
    const { who, api } = mine;
    let answer = await api.getSession();
    if (answer.ok && !answer.data.account) {
      answer = await api.createAccount(Intl.DateTimeFormat().resolvedOptions().timeZone);
      if (!answer.ok && answer.why === "refused" && answer.refusal.reason === "time_zone_unknown") {
        answer = await api.createAccount("UTC");
      }
    }
    if (open !== mine || (!answer.ok && answer.why === "signed_out")) {
      return;
    }
    if (answer.ok) {
      set({ status: "ready", who, session: answer.data, api });
    } else {
      signInDown = answer.why === "unavailable" && answer.signInDown === true;
      set({ status: "unavailable" });
    }
  }

  signIn.onChange((news) => {
    if (news.kind === "signed_in") {
      if (!open) {
        set({ status: "checking" });
        void enter(news.who);
      } else if (open.who.id !== news.who.id) {
        void change(news.who);
      }
    } else if (news.onPurpose) {
      // The client's own event may arrive first and look like an ended sign-in.
      if (open || (state.status === "nobody" && state.notice === "ended")) {
        void leave("/", false);
      }
    } else if (open) {
      void leave("/sign-in", false, "ended");
    }
  });

  void signIn.current().then((who) => {
    if (open) {
      return;
    }
    if (who === "unavailable") {
      signInDown = true;
      set({ status: "unavailable" });
    } else if (who === "nobody") {
      set({ status: "nobody" });
    } else {
      void enter(who);
    }
  });

  return {
    getState: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    signIn,
    refresh: load,
    async retry() {
      // The client remembers a failed renewal for a minute; a new page doesn't.
      if (signInDown) {
        reload();
      } else {
        await load();
      }
    },
    signOut: (path = "/") => leave(path, true),
  };
}
