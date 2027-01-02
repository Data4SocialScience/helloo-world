// Runs the screen's state logic: sends, reads again, keeps unsent words on the
// device and shares safety marks between tabs. There is one for each signed-in
// account, and it lives on while the parent looks at another page, so that an
// answer or help that arrives then is not lost.
import type { Api } from "../../api/api";
import { reviewedLine } from "../../copy/register";
import { arrived, turnFrom } from "./adapt";
import { empty, step, unsent, type Command, type Mark, type State, type TalkEvent } from "./thread";

const KEEP = "parvarish:talk:";

export interface TalkState extends State {
  history: "loading" | "ready" | "failed";
  /** Typed and not sent yet. */
  draft: string;
  /** The child the parent chose, if any. */
  childId: string | null;
}

export interface Talk {
  getState: () => TalkState;
  subscribe: (listener: () => void) => () => void;
  /** The screen came to the front, or was put away. */
  shown: () => void;
  hidden: () => void;
  online: () => void;
  type: (draft: string) => void;
  choose: (childId: string | null) => void;
  send: () => void;
  /** The same words again as a new message, for a child or after old advice. */
  ask: (text: string, childId: string | null) => void;
  retry: (id: string) => void;
  cancel: (id: string) => void;
  dispose: () => void;
}

interface Kept {
  draft: string;
  items: { id: string; text: string; childId: string | null }[];
}

function keptFor(account: string): Kept {
  try {
    const found = JSON.parse(sessionStorage.getItem(KEEP + account) ?? "null") as Partial<Kept> | null;
    return { draft: found?.draft ?? "", items: found?.items ?? [] };
  } catch {
    return { draft: "", items: [] };
  }
}

function createTalk(api: Api, account: string): Talk {
  const kept = keptFor(account);
  let state: TalkState = { ...empty, history: "loading", draft: kept.draft, childId: null };
  const listeners = new Set<() => void>();
  const timers = new Set<ReturnType<typeof setTimeout>>();
  let reading = false;
  let readAgain = false;
  let stopped = false;
  const tabs =
    typeof BroadcastChannel === "undefined"
      ? null
      : new BroadcastChannel(`parvarish-safety:${account}`);

  function set(next: TalkState) {
    state = next;
    try {
      const keep: Kept = { draft: state.paused ? "" : state.draft, items: unsent(state) };
      if (keep.draft === "" && keep.items.length === 0) {
        sessionStorage.removeItem(KEEP + account);
      } else {
        sessionStorage.setItem(KEEP + account, JSON.stringify(keep));
      }
    } catch {
      // No room or not allowed: the words stay on the screen.
    }
    for (const listener of listeners) {
      listener();
    }
  }

  function later(work: () => void, delayMs: number) {
    const timer = setTimeout(() => {
      timers.delete(timer);
      work();
    }, delayMs);
    timers.add(timer);
  }

  function run(command: Command) {
    later(() => {
      void (command.type === "send" ? send(command.id) : read());
    }, command.delayMs);
  }

  function apply(event: TalkEvent) {
    if (stopped) {
      return;
    }
    const seen = state.highest;
    const [next, commands] = step(state, event);
    set({ ...state, ...next });
    // Marks only, never words (CR-28).
    if (state.highest !== seen) {
      tabs?.postMessage(state.highest);
    }
    commands.forEach(run);
  }

  async function send(id: string) {
    const item = state.items.find((one) => one.id === id);
    if (!item || item.text === null || stopped) {
      return;
    }
    const answer = await api.sendMessage({
      client_message_id: id,
      text: item.text,
      ...(state.conversationId !== null && { conversation_id: state.conversationId }),
      ...(item.childId !== null && { child_id: item.childId }),
    });
    if (answer.ok) {
      apply({ type: "answered", id, ...arrived(answer.data) });
    } else if (answer.why === "refused") {
      const { code, reason, message, retry_after, family_safety_mark } = answer.refusal;
      if (family_safety_mark) {
        apply({ type: "mark", mark: family_safety_mark });
      }
      apply({
        type: "refused",
        id,
        code,
        message,
        ...(reason !== undefined && { reason }),
        ...(retry_after !== undefined && { retryAfter: retry_after }),
      });
    } else if (answer.why === "signed_out") {
      const message = reviewedLine("SESSION_EXPIRED_SAFETY_LINE");
      apply({ type: "refused", id, code: "not_signed_in", message });
    } else {
      apply({ type: "unreached", id, offline: !navigator.onLine });
    }
  }

  async function read() {
    if (reading || state.paused || stopped) {
      readAgain = reading;
      return;
    }
    reading = true;
    const answer = await api.readConversation();
    reading = false;
    if (answer.ok) {
      set({ ...state, history: "ready" });
      apply({
        type: "read",
        turns: answer.data.turns.map(turnFrom),
        mark: answer.data.family_safety_mark,
        conversationId: answer.data.conversation_id,
        now: Date.now(),
      });
    } else if (answer.why !== "signed_out") {
      set({ ...state, history: "failed" });
    }
    if (readAgain) {
      readAgain = false;
      await read();
    }
  }

  function write(text: string, childId: string | null) {
    apply({ type: "write", id: crypto.randomUUID(), text, childId, now: Date.now() });
  }

  tabs?.addEventListener("message", (event: MessageEvent<Mark>) => {
    apply({ type: "mark", mark: event.data });
  });
  apply({ type: "restore", items: kept.items });

  return {
    getState: () => state,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    shown() {
      apply({ type: "shown", now: Date.now() });
    },
    hidden() {
      apply({ type: "hidden", now: Date.now() });
    },
    online() {
      apply({ type: "online" });
    },
    type(draft) {
      set({ ...state, draft });
    },
    choose(childId) {
      set({ ...state, childId });
    },
    send() {
      const text = state.draft;
      set({ ...state, draft: "" });
      write(text, state.childId);
    },
    ask: write,
    retry(id) {
      apply({ type: "retry", id });
    },
    cancel(id) {
      apply({ type: "cancel", id });
    },
    dispose() {
      stopped = true;
      timers.forEach(clearTimeout);
      tabs?.close();
    },
  };
}

const talks = new Map<Api, Talk>();

export function talkFor(api: Api, account: string): Talk {
  let talk = talks.get(api);
  if (!talk) {
    talk = createTalk(api, account);
    talks.set(api, talk);
  }
  return talk;
}

/** The parent signed out: nothing they wrote stays in this tab. */
export function forgetTalk() {
  talks.forEach((talk) => {
    talk.dispose();
  });
  talks.clear();
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith(KEEP)) {
      sessionStorage.removeItem(key);
    }
  }
}
