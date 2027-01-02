// Who is using the app and how far they are. It lives outside React, so that
// a sign-in or sign-out in any tab clears the page before anything is drawn.
import { createApi, type Api, type Session } from "../api/api";
import { placeFor } from "../app/places";
import { forgetTalk } from "../features/talk/store";
import type { GoogleReturn } from "../sign-in/google";
import type { GoogleResult, SignIn, SignInChange, Who } from "../sign-in/sign-in";

/** Why the sign-in page is shown, when there is something to say. */
export type SignInNotice =
  | "ended"
  | "use_email_code"
  | "sign_in_method_not_allowed"
  | "google_cancelled"
  | "google_failed"
  | "others_unknown";

/** Over a page whose sign-in ended: asking for a new one, or checking it. */
export type Ended = { state: "asking"; notice?: SignInNotice } | { state: "checking" };

export type AccountState =
  | { status: "checking" }
  | { status: "nobody"; notice?: SignInNotice }
  /** Something could not be reached: sign-in, or our own server. Nothing is cleared. */
  | { status: "unavailable"; signInDown: boolean }
  /** While `ended` is set, the page stays as it is under the sign-in prompt. */
  | { status: "ready"; who: Who; session: Session; api: Api; ended?: Ended };

export const GOOGLE_NOTICES = {
  cancelled: "google_cancelled",
  failed: "google_failed",
} as const;

export interface AccountOptions {
  signIn: SignIn;
  /** What came back from Google, if this is the return page. */
  googleReturn: GoogleReturn | null;
  /** Moves this tab to one of our own pages. */
  goTo: (path: string) => Promise<void>;
  /** The page this tab is on. */
  currentPath: () => string;
  /** Starts the page afresh, as the browser's reload button does. */
  reload: () => void;
}

export interface Account {
  getState: () => AccountState;
  subscribe: (listener: () => void) => () => void;
  signIn: SignIn;
  googleReturn: GoogleReturn | null;
  /** Finishes a return from Google. The same answer however often it is asked. */
  finishGoogle: () => Promise<GoogleResult>;
  /** Says what became of a Google sign-in on this device. */
  showNotice: (notice: SignInNotice | undefined) => void;
  /** Asks the server again where the parent is, for example after a saved step. */
  refresh: () => Promise<void>;
  /** The same, but leaves the open page alone when the server can't be reached. */
  recheck: () => Promise<void>;
  retry: () => Promise<void>;
  signOut: (goTo?: "/" | "/sign-in") => Promise<void>;
  /** On every device. When it fails, the parent stays signed in here. */
  signOutEverywhere: () => Promise<"done" | "failed" | "not_signed_in">;
}

export function createAccount({
  signIn,
  googleReturn,
  goTo,
  currentPath,
  reload,
}: AccountOptions): Account {
  let state: AccountState = { status: "checking" };
  /** Whose page this is. Null when nobody is signed in. */
  let open: { who: Who; api: Api } | null = null;
  /** The client could not renew the sign-in, and remembers that. */
  let renewalFailed = false;
  /** Set while the service is asked to sign out every device. */
  const endingAll = new Map<string, Promise<unknown>>();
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
    // The parent's own sign-out. An ended sign-in keeps unsent words for its return.
    if (notice === undefined || notice === "others_unknown") {
      forgetTalk();
    }
    if (clearDevice) {
      // Only the parent's own sign-out clears what is typed in other tabs.
      await signIn.signOutHere(notice === undefined || notice === "others_unknown");
    }
    await goTo(path);
    set({ status: "nobody", ...(notice && { notice }) });
  }

  /** The parent's own sign-out, in this tab or another. */
  function leaveOnPurpose(path: string, clearDevice: boolean) {
    // Never let them believe that the other devices are signed out as well.
    return open && endingAll.has(open.who.id)
      ? leave("/sign-in", clearDevice, "others_unknown")
      : leave(path, clearDevice);
  }

  /** The sign-in ended under an open page: keep the page, and ask again over it. */
  async function askAgain(clearDevice: boolean, notice?: SignInNotice) {
    if (state.status !== "ready") {
      await leave("/sign-in", clearDevice, notice ?? "ended");
      return;
    }
    if (state.ended?.state !== "asking") {
      set({ ...state, ended: { state: "asking", ...(notice && { notice }) } });
      if (clearDevice) {
        // An ended sign-in may still lie in the browser's storage.
        await signIn.signOutHere(false);
      }
    }
  }

  /** The same parent signed in again: check it, then uncover their page. */
  async function comeBack(api: Api) {
    if (state.status !== "ready") {
      return;
    }
    set({ ...state, ended: { state: "checking" } });
    const answer = await api.getSession();
    // Otherwise the server did not accept it, and askAgain has said why.
    if (open?.api === api && (answer.ok || answer.why !== "signed_out")) {
      const { status, who, session } = state;
      // The account may have moved on meanwhile, for example with saving turned
      // off elsewhere. Show it as it is now, unless that would take the parent to
      // another page and lose what they typed: then the page stays as it was, and
      // the server decides when they save.
      const path = currentPath();
      const staysOpen = answer.ok && placeFor(answer.data, path) === path;
      set({ status, who, session: staysOpen ? answer.data : session, api });
    }
  }

  function enter(who: Who) {
    const api = createApi(signIn, who.id, {
      onEnded: () => {
        if (open?.api === api) {
          void askAgain(true);
        }
      },
      onNotAccepted: (reason) => {
        if (open?.api === api) {
          void (isEnded() ? askAgain(true, reason) : leave("/sign-in", true, reason));
        }
      },
      onSomeoneElse: (other) => {
        if (open?.api === api) {
          void change(other);
        }
      },
      onStateChanged: () => {
        if (open?.api === api && state.status === "ready") {
          void load(true);
        }
      },
    });
    open = { who, api };
    return load();
  }

  const isEnded = () => state.status === "ready" && state.ended !== undefined;

  /** A different account: the earlier one's page goes before anything else. */
  async function change(who: Who) {
    open = null;
    set({ status: "checking" });
    await goTo("/");
    await enter(who);
  }

  /** `keepPage`: if the server can't be reached, leave the open page alone. */
  async function load(keepPage = false) {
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
    } else if (!keepPage) {
      const down = answer.why === "unavailable" ? answer.signInDown : undefined;
      renewalFailed = down === "browser";
      set({ status: "unavailable", signInDown: down !== undefined });
    }
  }

  function onSignInChange(news: SignInChange) {
    if (news.kind === "signed_in") {
      if (!open) {
        set({ status: "checking" });
        void enter(news.who);
      } else if (open.who.id !== news.who.id) {
        void change(news.who);
      } else if (isEnded()) {
        void comeBack(open.api);
      }
    } else if (news.onPurpose) {
      // The client's own event may arrive first and look like an ended sign-in.
      if (open || (state.status === "nobody" && state.notice === "ended")) {
        void leaveOnPurpose("/", false);
      }
    } else if (open) {
      // The client has cleared the device already.
      void askAgain(false);
    }
  }

  async function start() {
    signIn.onChange(onSignInChange);
    const who = await signIn.current();
    if (open) {
      return;
    }
    if (who === "unavailable") {
      renewalFailed = true;
      set({ status: "unavailable", signInDown: true });
    } else if (who === "nobody") {
      set({ status: "nobody" });
    } else if (who === "ended") {
      set({ status: "nobody", notice: "ended" });
    } else {
      await enter(who);
    }
  }

  function showNotice(notice: SignInNotice | undefined) {
    if (state.status === "nobody") {
      set({ status: "nobody", ...(notice && { notice }) });
    } else if (state.status === "ready" && state.ended?.state === "asking") {
      set({ ...state, ended: { state: "asking", ...(notice && { notice }) } });
    }
  }

  async function finish(back: GoogleReturn): Promise<GoogleResult> {
    const result = await signIn.finishGoogle(back);
    if (result !== "signed_in" && !back.inWindow) {
      await started;
      showNotice(GOOGLE_NOTICES[result]);
    }
    return result;
  }

  // The separate Google window only finishes the sign-in. The page that opened
  // it hears of that and does the rest.
  const started = googleReturn?.inWindow ? Promise.resolve() : start();
  const finished = googleReturn && finish(googleReturn);

  return {
    getState: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    signIn,
    googleReturn,
    finishGoogle: () => finished ?? Promise.resolve("failed"),
    showNotice,
    refresh: () => load(),
    recheck: () => load(true),
    async retry() {
      // The client remembers a failed renewal for a minute; a new page doesn't.
      if (renewalFailed) {
        reload();
      } else {
        await load();
      }
    },
    signOut: (path = "/") => leaveOnPurpose(path, true),
    async signOutEverywhere() {
      const mine = open;
      if (!mine) {
        return "not_signed_in";
      }
      const id = mine.who.id;
      const request = signIn.signOutEverywhere(id);
      endingAll.set(id, request);
      const result = await request.finally(() => {
        if (endingAll.get(id) === request) {
          endingAll.delete(id);
        }
      });
      // The parent may have left meanwhile, and someone else come.
      if (result === "done" && open === mine) {
        await leave("/", false);
      }
      return result;
    },
  };
}
