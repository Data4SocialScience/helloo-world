// What the Talk screen shows and what it sends next, as plain data: no React,
// no network and no words of its own. Each step takes what happened and returns
// the new state and what to do. The screen adapts the server's shapes to these.

/** The order of safety detections (CR-30), as two whole numbers in text. */
export interface Mark {
  boot: string;
  epoch: string;
}

export interface ReplyBlock {
  type: string;
  text: string;
}

export interface Contact {
  name: string;
  /** Present only where a callable number was verified. */
  number?: string | undefined;
}

/** The one question an answer may ask. */
export interface Question {
  purpose: "which_child" | "add_child" | "fact" | "country";
  text: string;
}

export type Reply =
  | {
      kind: "guidance" | "clarify" | "acknowledge" | "fallback";
      blocks: ReplyBlock[];
      /** Anything but "current" is history. */
      label: string;
      gatedAt: Mark;
      childId?: string | null;
      question?: Question;
      /** A reviewed card stands behind it. */
      cited?: boolean;
    }
  | {
      kind: "safety";
      blocks: ReplyBlock[];
      contacts?: Contact[];
      question?: Question;
      saveStatus?: "saved" | "not_requested" | "failed" | "unconfirmed";
    };

export type Phase =
  | "sending"
  /** Waits for an earlier answer (another message is being answered). */
  | "queued"
  /** Never reached the server. */
  | "not_sent"
  /** Reached it, or may have: no answer yet. The parent can try again. */
  | "no_answer"
  | "refused"
  /** Read back while the server is still working on it. */
  | "answering"
  | "answered";

export interface Item {
  /** The message's own identity, reused by every retry. */
  id: string;
  /** Null once the words are no longer kept. */
  text: string | null;
  childId: string | null;
  phase: Phase;
  reply: Reply | null;
  /** The server's reviewed words for a failure or a refusal. */
  notice: string | null;
  code: string | null;
  /** How often the server could not be reached for it. */
  unreached: number;
  /** Folded when Talk was opened again: read before. */
  readBefore: boolean;
  /** Its answer has been on the screen while the parent could look. */
  seen: boolean;
  /** How often the server has said to ask again. */
  asked: number;
  /** Sent again in a new conversation once. */
  restarted: boolean;
  /** Held back after help that could not name the family. */
  heldBack: boolean;
  /** Only this screen has it so far. */
  local: boolean;
}

export interface State {
  items: Item[];
  /** The newest safety mark seen, from any response or tab. */
  highest: Mark | null;
  conversationId: string | null;
  /** Saving is off: Talk has stopped. */
  paused: boolean;
  /** When the screen was last put away, or null while it is in front. */
  hiddenAt: number | null;
}

export interface ReadTurn {
  id: string;
  text: string | null;
  childId: string | null;
  receivedAt: number;
  state: "answering" | "not_answered" | "answered";
  /** When the answer is known to have reached a device. */
  deliveredAt: number | null;
  reply: Reply | null;
}

export type TalkEvent =
  | { type: "write"; id: string; text: string; childId: string | null; now: number }
  /** Words kept on the device from before the page was reloaded. */
  | { type: "restore"; items: { id: string; text: string; childId: string | null }[] }
  | {
      type: "answered";
      id: string;
      reply: Reply;
      mark: Mark | null;
      conversationId: string | null;
    }
  | {
      type: "refused";
      id: string;
      code: string;
      reason?: string;
      message: string;
      retryAfter?: number;
    }
  | { type: "unreached"; id: string; offline: boolean }
  | { type: "retry"; id: string }
  | { type: "cancel"; id: string }
  | { type: "online" }
  /** The screen was put away, or brought back. */
  | { type: "hidden"; now: number }
  | { type: "shown"; now: number }
  | { type: "mark"; mark: Mark | null }
  | {
      type: "read";
      turns: ReadTurn[];
      mark: Mark;
      conversationId: string | null;
      now: number;
    };

export type Command =
  | { type: "send"; id: string; delayMs: number }
  /** Read the conversation again. */
  | { type: "read"; delayMs: number };

export const empty: State = {
  items: [],
  highest: null,
  conversationId: null,
  paused: false,
  hiddenAt: null,
};

export const MAX_CHARS = 4000;
/** An exchange read longer ago than this is folded when Talk is opened again. */
export const FOLD_AFTER_MS = 30 * 60_000;
const RETRY_MS = 2000;
const BUSY_MS = 1000;
const READ_AGAIN_MS = 2000;
/** Then the parent is told there is no answer yet, and may try again. */
const MAX_ASKS = 15;
/** Refusals after which the same words would never be accepted. */
const NEVER = ["invalid_input", "id_reused", "not_found"];

/** Counted as the server counts: Unicode code points. */
export const canSend = (text: string) => text.trim() !== "" && Array.from(text).length <= MAX_CHARS;

/** Which neutral line to show while waiting. It never says what is checked. */
export const waitingStage = (elapsedMs: number) =>
  elapsedMs < 1000 ? "sending" : elapsedMs < 6000 ? "finding" : "still";

export function newer(one: Mark, other: Mark): boolean {
  const [boot, against] = [BigInt(one.boot), BigInt(other.boot)];
  return boot === against ? BigInt(one.epoch) > BigInt(other.epoch) : boot > against;
}

const highest = (seen: Mark | null, mark: Mark | null): Mark | null =>
  mark !== null && (seen === null || newer(mark, seen)) ? mark : seen;

export type Fold =
  /** Advice from before a safety concern: it no longer looks current. */
  | "written_before"
  | "no_longer_current"
  /** Already read, and a child may be looking. */
  | "earlier";

/** Why an exchange is shown folded, or null when it is shown open. */
export function folded(state: State, item: Item): Fold | null {
  const { reply } = item;
  if (reply && reply.kind !== "safety") {
    const overtaken = state.highest !== null && newer(state.highest, reply.gatedAt);
    if (item.heldBack || overtaken || reply.label === "superseded") {
      return "written_before";
    }
    if (reply.label !== "current") {
      return "no_longer_current";
    }
  }
  return item.readBefore ? "earlier" : null;
}

/** Words the server has not answered: all that is worth keeping on the device. */
export const unsent = (state: State) =>
  state.paused
    ? []
    : state.items
        .filter((item) => item.local && item.phase !== "answered")
        .filter((item) => !NEVER.includes(item.code ?? ""))
        .flatMap(({ id, text, childId }) => (text === null ? [] : [{ id, text, childId }]));

const blank = {
  reply: null,
  notice: null,
  code: null,
  unreached: 0,
  readBefore: false,
  seen: false,
  asked: 0,
  restarted: false,
  heldBack: false,
};

const send = (id: string, delayMs = 0): Command => ({ type: "send", id, delayMs });

const change = (state: State, id: string, changes: Partial<Item>): State => ({
  ...state,
  items: state.items.map((item) => (item.id === id ? { ...item, ...changes } : item)),
});

const helped = (item: Item | undefined) => item?.reply?.kind === "safety";

/**
 * After any step: a message waiting for an earlier one goes as soon as none is
 * on its way, however the earlier one ended. With saving off nothing is sent.
 */
export function step(state: State, event: TalkEvent): [State, Command[]] {
  const [next, commands] = apply(state, event);
  if (next.paused) {
    return [next, []]; // nothing is sent or read while Talk is stopped
  }
  const waiting = next.items.find((item) => item.phase === "queued");
  const onItsWay = next.items.some(
    (item) => item.phase === "sending" || item.phase === "answering",
  );
  if (!waiting || onItsWay) {
    return [next, commands];
  }
  return [change(next, waiting.id, { phase: "sending" }), [...commands, send(waiting.id)]];
}

function apply(state: State, event: TalkEvent): [State, Command[]] {
  switch (event.type) {
    case "write": {
      if (state.items.some((item) => item.id === event.id)) {
        return [state, []];
      }
      const { id, text, childId } = event;
      const item: Item = { ...blank, id, text, childId, phase: "sending", local: true };
      return [{ ...state, items: [...state.items, item] }, [send(id)]];
    }
    case "restore": {
      const known = new Set(state.items.map((item) => item.id));
      // Nothing of them goes by itself: the parent decides.
      const kept = event.items
        .filter((item) => !known.has(item.id))
        .map((item): Item => ({ ...blank, ...item, phase: "not_sent", code: "kept", local: true }));
      return [{ ...state, items: [...state.items, ...kept] }, []];
    }
    case "mark":
      return [{ ...state, highest: highest(state.highest, event.mark) }, []];
    case "hidden":
      return [{ ...state, hiddenAt: state.hiddenAt ?? event.now }, []];
    case "shown":
      return shown(state, event.now);
    case "online": {
      // Words that never left go by themselves; those held for a reason wait
      // for the parent.
      const due = (item: Item) => item.phase === "not_sent" && item.code === null;
      const items = state.items.map((item) =>
        due(item) ? { ...item, phase: "sending" as const } : item,
      );
      return [
        { ...state, items },
        [...state.items.filter(due).map((item) => send(item.id)), { type: "read", delayMs: 0 }],
      ];
    }
    case "cancel":
      return [
        {
          ...state,
          items: state.items.filter((item) => item.id !== event.id || item.phase !== "queued"),
        },
        [],
      ];
    case "retry": {
      const found = state.items.find((item) => item.id === event.id);
      if (!found || found.text === null || helped(found)) {
        return [state, []];
      }
      const fresh = { notice: null, code: null, unreached: 0, asked: 0, heldBack: false };
      return [change(state, event.id, { phase: "sending", ...fresh }), [send(event.id)]];
    }
    case "read":
      return read(state, event);
    default:
      return settle(state, event);
  }
}

/**
 * The screen is in front again. After 30 minutes away it counts as opened
 * again: what had been seen is folded. Nothing folds while it is being read.
 */
function shown(state: State, now: number): [State, Command[]] {
  const reopened = state.hiddenAt !== null && now - state.hiddenAt >= FOLD_AFTER_MS;
  const items = state.items.map((item) =>
    item.reply === null
      ? item
      : { ...item, readBefore: item.readBefore || (reopened && item.seen), seen: true },
  );
  return [{ ...state, items, hiddenAt: null }, [{ type: "read", delayMs: 0 }]];
}

/**
 * What the server holds, with what only this screen has: unsent words after it,
 * and help the server does not hold where it was, before what came later. What
 * the server sent before and no longer lists is older than what it lists.
 */
function merged(before: Item[], held: Item[]): Item[] {
  const items = [...held];
  const known = new Set(held.map((item) => item.id));
  const older: Item[] = [];
  before.forEach((item, at) => {
    if (known.has(item.id)) {
      return;
    }
    if (!item.local && !helped(item)) {
      older.push(item);
      return;
    }
    const later = helped(item)
      ? before.slice(at + 1).find((one) => known.has(one.id))
      : undefined;
    const place = later === undefined ? items.length : items.findIndex((one) => one.id === later.id);
    items.splice(place, 0, item);
  });
  return [...older, ...items];
}

/** What a request for one message came to. */
function settle(
  state: State,
  event: Extract<TalkEvent, { type: "answered" | "refused" | "unreached" }>,
): [State, Command[]] {
  const item = state.items.find((one) => one.id === event.id);
  if (!item) {
    return [state, []];
  }
  if (event.type === "answered") {
    // Help that names no family: nothing already asked may look current.
    const unnamed = event.reply.kind === "safety" && event.mark === null;
    const items = state.items.map((one) => {
      if (one.id === event.id) {
        // Urgent help is never replaced by anything that arrives later.
        const reply = helped(one) && event.reply.kind !== "safety" ? one.reply : event.reply;
        const seen = state.hiddenAt === null;
        return { ...one, phase: "answered" as const, reply, seen, notice: null, code: null };
      }
      // Only what was already asked: words still here get a fresh answer.
      const asked = one.reply !== null || one.phase === "sending" || one.phase === "answering";
      return unnamed && asked ? { ...one, heldBack: true } : one;
    });
    return [
      {
        ...state,
        items,
        highest: highest(state.highest, event.mark),
        conversationId: event.conversationId ?? state.conversationId,
      },
      [],
    ];
  }
  if (helped(item)) {
    return [state, []];
  }
  if (event.type === "unreached") {
    if (state.paused) {
      return [{ ...state, items: state.items.filter((one) => one.id !== item.id) }, []];
    }
    const unreached = item.unreached + 1;
    if (event.offline) {
      return [change(state, item.id, { phase: "not_sent", unreached, code: null }), []];
    }
    if (unreached === 1) {
      return [change(state, item.id, { unreached }), [send(item.id, RETRY_MS)]];
    }
    return [change(state, item.id, { phase: "no_answer", unreached }), []];
  }
  return refuse(state, item, event);
}

function refuse(
  state: State,
  item: Item,
  event: Extract<TalkEvent, { type: "refused" }>,
): [State, Command[]] {
  const { code, reason, retryAfter } = event;
  const wait = retryAfter === undefined ? BUSY_MS : retryAfter * 1000;
  const failed = { notice: event.message, code };
  if (code === "not_allowed" && reason !== undefined) {
    // Saving is off or agreement is missing: words not already on their way
    // are dropped, never sent later (SR-05). One on its way may still bring
    // help.
    // One being read back stays too, with its words: it can no longer be read.
    const items = state.items
      .filter(
        (one) =>
          one.phase === "answered" ||
          one.phase === "answering" ||
          (one.phase === "sending" && one.id !== item.id),
      )
      .map((one) => (one.phase === "answering" ? { ...one, phase: "no_answer" as const } : one));
    return [{ ...state, items, paused: true }, []];
  }
  if (state.paused) {
    return [{ ...state, items: state.items.filter((one) => one.id !== item.id) }, []];
  }
  if (code === "in_progress") {
    const earlier = state.items.some((one) => one.id !== item.id && one.phase === "sending");
    if (reason === "other_message" && earlier) {
      return [change(state, item.id, { phase: "queued", ...failed }), []];
    }
    const asked = item.asked + 1;
    if (asked > MAX_ASKS) {
      return [change(state, item.id, { phase: "no_answer", asked, ...failed }), []];
    }
    return [change(state, item.id, { asked }), [send(item.id, wait)]];
  }
  if (code === "not_found" && state.conversationId !== null && !item.restarted) {
    // The conversation it named is gone: the words go into a new one, once.
    const next = change(state, item.id, { restarted: true });
    return [{ ...next, conversationId: null }, [send(item.id)]];
  }
  if (code === "not_signed_in" || code === "rate_limited") {
    // Nothing goes by itself; every waiting message is shown as not sent.
    const items = state.items.map((one) =>
      one.id === item.id || one.phase === "queued"
        ? { ...one, phase: "not_sent" as const, ...failed }
        : one,
    );
    return [{ ...state, items }, []];
  }
  const phase: Phase = /unavailable$/.test(code) ? "no_answer" : "refused";
  return [change(state, item.id, { phase, ...failed }), []];
}

function read(state: State, event: Extract<TalkEvent, { type: "read" }>): [State, Command[]] {
  const already = new Map(state.items.map((item) => [item.id, item]));
  const items: Item[] = event.turns.map((turn) => {
    const shownBefore = already.get(turn.id);
    if (shownBefore && helped(shownBefore) && turn.reply?.kind !== "safety") {
      return shownBefore;
    }
    // A read that is behind takes nothing away: an answer already shown stays,
    // and a request still on its way settles itself.
    const ahead =
      shownBefore !== undefined &&
      (shownBefore.reply !== null ||
        shownBefore.phase === "sending" ||
        shownBefore.phase === "queued");
    if (turn.reply === null && ahead) {
      return shownBefore;
    }
    // Folding is decided when something first appears, never under the
    // parent's eyes.
    const readBefore = shownBefore
      ? shownBefore.readBefore
      : turn.reply !== null &&
        turn.deliveredAt !== null &&
        (turn.reply.kind === "safety" || event.now - turn.deliveredAt > FOLD_AFTER_MS);
    const phase: Phase =
      turn.state === "answered"
        ? "answered"
        : turn.state === "answering"
          ? "answering"
          : "no_answer";
    return {
      ...blank,
      id: turn.id,
      text: turn.text,
      childId: turn.childId,
      phase,
      reply: turn.reply,
      readBefore,
      seen: shownBefore?.seen === true || (turn.reply !== null && state.hiddenAt === null),
      heldBack: shownBefore?.heldBack ?? false,
      local: false,
    };
  });
  const next: State = {
    ...state,
    items: merged(state.items, items),
    highest: highest(state.highest, event.mark),
    conversationId: event.conversationId,
  };
  const busy = items.some((item) => item.phase === "answering");
  return [next, busy ? [{ type: "read", delayMs: READ_AGAIN_MS }] : []];
}
