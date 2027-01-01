// T9: what the Talk screen shows and sends next. Invented words only.
import { describe, expect, it } from "vitest";
import {
  canSend,
  empty,
  folded,
  newer,
  step,
  unsent,
  waitingStage,
  type Command,
  type Item,
  type Reply,
  type ReadTurn,
  type State,
  type TalkEvent,
} from "./thread";

const NOW = Date.UTC(2026, 0, 1, 12);
const MINUTE = 60_000;
/** As the server sends them: (0, 0) with no detection, else both above zero. */
const mark = (epoch: string, boot = epoch === "0" ? "0" : "1") => ({ boot, epoch });

const advice = (gatedAt = mark("0")): Reply => ({
  kind: "guidance",
  blocks: [{ type: "action", text: "PLACEHOLDER_UNREVIEWED" }],
  label: "current",
  gatedAt,
});

const help: Reply = {
  kind: "safety",
  blocks: [{ type: "notice", text: "PLACEHOLDER_UNREVIEWED" }],
};

/** Applies the events in turn and keeps the last step's commands. */
function run(...events: TalkEvent[]): { state: State; commands: Command[] } {
  let state = empty;
  let commands: Command[] = [];
  for (const event of events) {
    [state, commands] = step(state, event);
  }
  return { state, commands };
}

const write = (id: string, text = "words"): TalkEvent => ({
  type: "write",
  id,
  text,
  childId: null,
  now: NOW,
});
const answered = (id: string, reply: Reply, safetyMark = mark("0")): TalkEvent => ({
  type: "answered",
  id,
  reply,
  mark: safetyMark,
  conversationId: "c",
});
const refused = (
  id: string,
  code: string,
  more: { reason?: string; message?: string; retryAfter?: number } = {},
): TalkEvent => ({
  type: "refused",
  id,
  code,
  message: more.message ?? "reviewed words",
  ...(more.reason !== undefined && { reason: more.reason }),
  ...(more.retryAfter !== undefined && { retryAfter: more.retryAfter }),
});
const lost = (id: string, offline = false): TalkEvent => ({ type: "unreached", id, offline });

function item(state: State, id: string): Item {
  const found = state.items.find((one) => one.id === id);
  if (!found) {
    throw new Error(`no item ${id}`);
  }
  return found;
}

describe("sending", () => {
  it("shows the words at once and sends them", () => {
    const { state, commands } = run(write("a"));
    expect(item(state, "a")).toMatchObject({ phase: "sending", text: "words" });
    expect(commands).toEqual([{ type: "send", id: "a", delayMs: 0 }]);
  });

  it("ignores a second write with the same identity", () => {
    const { state, commands } = run(write("a"), write("a"));
    expect(state.items).toHaveLength(1);
    expect(commands).toEqual([]);
  });

  it("sends a follow-up at once, without waiting for the first", () => {
    const { commands } = run(write("a"), write("b"));
    expect(commands).toEqual([{ type: "send", id: "b", delayMs: 0 }]);
  });

  it("allows 1 to 4000 characters of any script, counted as the server counts", () => {
    expect(canSend("  ")).toBe(false);
    expect(canSend("م".repeat(4000))).toBe(true);
    expect(canSend("😀".repeat(4000))).toBe(true);
    expect(canSend("a".repeat(4001))).toBe(false);
  });

  it("names the three waits without saying what is being checked", () => {
    expect([0, 999, 1000, 5999, 6000].map(waitingStage)).toEqual([
      "sending",
      "sending",
      "finding",
      "finding",
      "still",
    ]);
  });
});

describe("when it does not go well", () => {
  it("tries once more by itself, with the same identity, then asks the parent", () => {
    const first = run(write("a"), lost("a"));
    expect(first.commands).toEqual([{ type: "send", id: "a", delayMs: 2000 }]);
    const second = run(write("a"), lost("a"), lost("a"));
    expect(second.commands).toEqual([]);
    expect(item(second.state, "a").phase).toBe("no_answer");
  });

  it("keeps words that never left, and sends them when the signal returns", () => {
    expect(item(run(write("a"), lost("a", true)).state, "a").phase).toBe("not_sent");
    const back = run(write("a"), lost("a", true), { type: "online" });
    expect(back.commands).toEqual([
      { type: "send", id: "a", delayMs: 0 },
      { type: "read", delayMs: 0 },
    ]);
    expect(item(back.state, "a").phase).toBe("sending");
  });

  it("waits, then asks again, while the same message is still being answered", () => {
    const { state, commands } = run(
      write("a"),
      refused("a", "in_progress", { reason: "same_message", retryAfter: 3 }),
    );
    expect(commands).toEqual([{ type: "send", id: "a", delayMs: 3000 }]);
    expect(item(state, "a").phase).toBe("sending");
  });

  it("asks again when another request took over", () => {
    const { commands } = run(write("a"), refused("a", "in_progress", { reason: "superseded" }));
    expect(commands).toEqual([{ type: "send", id: "a", delayMs: 1000 }]);
  });

  it("holds a follow-up until the earlier answer arrives, then sends it", () => {
    const busy = refused("b", "in_progress", { reason: "other_message" });
    const held = run(write("a"), write("b"), busy);
    expect(item(held.state, "b").phase).toBe("queued");
    expect(held.commands).toEqual([]);
    const after = run(write("a"), write("b"), busy, answered("a", advice()));
    expect(after.commands).toEqual([{ type: "send", id: "b", delayMs: 0 }]);
  });

  it("asks again later when the busy message is not one on this screen", () => {
    const { commands } = run(
      write("b"),
      refused("b", "in_progress", { reason: "other_message", retryAfter: 4 }),
    );
    expect(commands).toEqual([{ type: "send", id: "b", delayMs: 4000 }]);
  });

  it("lets a waiting follow-up be cancelled, and then never sends it", () => {
    const busy = refused("b", "in_progress", { reason: "other_message" });
    const { state, commands } = run(
      write("a"),
      write("b"),
      busy,
      { type: "cancel", id: "b" },
      answered("a", advice()),
    );
    expect(state.items.map((one) => one.id)).toEqual(["a"]);
    expect(commands).toEqual([]);
  });

  it("keeps the server's reviewed words and offers a retry when it cannot answer", () => {
    const { state, commands } = run(write("a"), refused("a", "model_unavailable"));
    expect(item(state, "a")).toMatchObject({ phase: "no_answer", notice: "reviewed words" });
    expect(commands).toEqual([]);
    const again = run(write("a"), refused("a", "model_unavailable"), { type: "retry", id: "a" });
    expect(again.commands).toEqual([{ type: "send", id: "a", delayMs: 0 }]);
  });

  it.each(["invalid_input", "id_reused", "not_found"])(
    "shows %s and sends nothing by itself",
    (code) => {
      const { state, commands } = run(write("a"), refused("a", code));
      expect(item(state, "a").phase).toBe("refused");
      expect(commands).toEqual([]);
    },
  );

  it("never sends by itself after the sign-in ended", () => {
    const { commands } = run(write("a"), refused("a", "not_signed_in"), { type: "online" });
    expect(commands.filter((one) => one.type === "send")).toEqual([]);
  });

  it("throws away unsent words when saving is off, so nothing goes later", () => {
    const { state, commands } = run(
      write("a"),
      answered("a", advice()),
      write("b"),
      write("c"),
      refused("b", "not_allowed", { reason: "storage_off" }),
      { type: "online" },
    );
    expect(state.paused).toBe(true);
    // The one already on its way stays: it may still bring help.
    expect(state.items.map((one) => one.id)).toEqual(["a", "c"]);
    expect(unsent(state)).toEqual([]);
    expect(commands).toEqual([]);
  });

  it("lists only words the server has not answered", () => {
    const { state } = run(write("a"), answered("a", advice()), write("b", "not yet"));
    expect(unsent(state)).toEqual([{ id: "b", text: "not yet", childId: null }]);
  });
});

describe("safety", () => {
  it("compares marks as whole numbers, boot first", () => {
    expect(newer(mark("10"), mark("9"))).toBe(true);
    expect(newer(mark("1", "2"), mark("9", "1"))).toBe(true);
    expect(newer(mark("9"), mark("9"))).toBe(false);
    expect(newer(mark("9007199254740993"), mark("9007199254740992"))).toBe(true);
  });

  it("folds advice already on screen when a later message gets help", () => {
    const before = run(write("a"), answered("a", advice()));
    expect(folded(before.state, item(before.state, "a"))).toBeNull();
    const after = run(
      write("a"),
      answered("a", advice()),
      write("b"),
      answered("b", help, mark("1")),
    );
    expect(folded(after.state, item(after.state, "a"))).toBe("written_before");
    expect(folded(after.state, item(after.state, "b"))).toBeNull();
  });

  it("folds an older answer that arrives after the help", () => {
    const { state } = run(
      write("a"),
      write("b"),
      answered("b", help, mark("1")),
      answered("a", advice(mark("0")), mark("0")),
    );
    expect(folded(state, item(state, "a"))).toBe("written_before");
  });

  it("folds on a mark seen by another tab, and never lowers it", () => {
    const { state } = run(
      write("a"),
      answered("a", advice()),
      { type: "mark", mark: mark("2") },
      { type: "mark", mark: mark("1") },
      { type: "mark", mark: null },
    );
    expect(state.highest).toEqual(mark("2"));
    expect(folded(state, item(state, "a"))).toBe("written_before");
  });

  it("holds back everything outstanding after help that names no family", () => {
    const unnamed: TalkEvent = {
      type: "answered",
      id: "b",
      reply: help,
      mark: null,
      conversationId: null,
    };
    const { state } = run(
      write("a"),
      answered("a", advice()),
      write("b"),
      write("c"),
      unnamed,
      answered("c", advice()),
      write("d"),
      answered("d", advice()),
    );
    // Shown before, or already on its way: held back for good.
    expect(folded(state, item(state, "a"))).toBe("written_before");
    expect(folded(state, item(state, "c"))).toBe("written_before");
    expect(folded(state, item(state, "d"))).toBeNull();
    expect(folded(state, item(state, "b"))).toBeNull();
  });

  it("folds advice the server says a concern overtook, as written before", () => {
    const { state } = run(
      write("a"),
      answered("a", { ...advice(), label: "superseded" } as Reply),
    );
    expect(folded(state, item(state, "a"))).toBe("written_before");
  });

  it("folds an answer that no longer holds, whatever its mark", () => {
    const { state } = run(
      write("a"),
      answered("a", { ...advice(), label: "withdrawn" } as Reply),
    );
    expect(folded(state, item(state, "a"))).toBe("no_longer_current");
  });
});

describe("reading the conversation again", () => {
  const turn = (id: string, changes: Partial<ReadTurn> = {}): ReadTurn => ({
    id,
    text: "words",
    childId: null,
    receivedAt: NOW - 90 * MINUTE,
    state: "answered",
    deliveredAt: NOW - 90 * MINUTE,
    reply: advice(),
    ...changes,
  });
  const read = (...turns: ReadTurn[]): TalkEvent => ({
    type: "read",
    turns,
    mark: mark("0"),
    conversationId: "c",
    now: NOW,
  });

  it("folds what was read more than 30 minutes ago", () => {
    const { state } = run(
      read(turn("old"), turn("new", { deliveredAt: NOW - 29 * MINUTE, receivedAt: NOW })),
    );
    expect(folded(state, item(state, "old"))).toBe("earlier");
    expect(folded(state, item(state, "new"))).toBeNull();
  });

  it("folds an urgent-help exchange once seen, however recent", () => {
    const { state } = run(read(turn("a", { reply: help, deliveredAt: NOW })));
    expect(folded(state, item(state, "a"))).toBe("earlier");
  });

  it("shows open anything that may never have been seen", () => {
    const { state } = run(
      read(turn("a", { deliveredAt: null }), turn("b", { reply: help, deliveredAt: null })),
    );
    expect(state.items.map((one) => folded(state, one))).toEqual([null, null]);
  });

  it("does not fold what is on screen while the parent is looking at it", () => {
    const { state } = run(
      write("a"),
      answered("a", help, mark("0")),
      read(turn("a", { reply: help, deliveredAt: NOW })),
    );
    expect(folded(state, item(state, "a"))).toBeNull();
  });

  it("shows a message still being answered, and reads again for it", () => {
    const { state, commands } = run(read(turn("a", { state: "answering", reply: null })));
    expect(item(state, "a").phase).toBe("answering");
    expect(commands).toEqual([{ type: "read", delayMs: 2000 }]);
  });

  it("offers a retry for a message never answered, with its own identity", () => {
    const events = [read(turn("a", { state: "not_answered", reply: null }))];
    expect(item(run(...events).state, "a").phase).toBe("no_answer");
    const again = run(...events, { type: "retry", id: "a" });
    expect(again.commands).toEqual([{ type: "send", id: "a", delayMs: 0 }]);
  });

  it("keeps words the server has not got, after the ones it has", () => {
    const { state } = run(write("mine"), lost("mine", true), read(turn("a")));
    expect(state.items.map((one) => one.id)).toEqual(["a", "mine"]);
  });

  it("takes the server's answer for a message this screen was still sending", () => {
    const { state } = run(write("a"), read(turn("a", { deliveredAt: null })));
    expect(item(state, "a")).toMatchObject({ phase: "answered" });
  });
});

const READ_TURN = (id: string, changes: Partial<ReadTurn> = {}): ReadTurn => ({
  id,
  text: "words",
  childId: null,
  receivedAt: NOW,
  state: "answered",
  deliveredAt: null,
  reply: advice(),
  ...changes,
});
const readAgain = (turns: ReadTurn[], safetyMark = mark("0")): TalkEvent => ({
  type: "read",
  turns,
  mark: safetyMark,
  conversationId: "c",
  now: NOW,
});
const gotHelp = [write("a"), answered("a", help, mark("1"))];

describe("urgent help never leaves the screen", () => {
  it.each([
    ["a read that has no reply for it", readAgain([READ_TURN("a", { state: "not_answered", reply: null })])],
    ["a read that shows advice for it", readAgain([READ_TURN("a")])],
    ["late advice for the same message", answered("a", advice())],
    ["a late failure", refused("a", "model_unavailable")],
    ["a lost connection", lost("a")],
    ["a read without it", readAgain([])],
    ["saving being off for another message", refused("b", "not_allowed", { reason: "storage_off" })],
  ])("stays through %s", (_name, later) => {
    const { state } = run(...gotHelp, write("b"), later);
    expect(item(state, "a")).toMatchObject({ phase: "answered", reply: help });
  });

  it("appears for a message still on its way when saving turns out to be off", () => {
    const { state } = run(
      write("a"),
      write("b"),
      refused("b", "not_allowed", { reason: "storage_off" }),
      answered("a", help, mark("1")),
    );
    expect(item(state, "a").reply).toEqual(help);
  });

  it("never sends words again once saving is off", () => {
    const { state, commands } = run(
      write("a"),
      write("b"),
      refused("b", "not_allowed", { reason: "storage_off" }),
      lost("a"),
    );
    expect(commands).toEqual([]);
    expect(state.items).toEqual([]);
  });
});

describe("a waiting message is always sent or shown as not sent", () => {
  const waiting = [
    write("a"),
    write("b"),
    refused("b", "in_progress", { reason: "other_message" }),
  ];

  it.each<[string, TalkEvent[]]>([
    ["the earlier one is lost twice", [lost("a"), lost("a")]],
    ["the earlier one never left", [lost("a", true)]],
    ["the earlier one cannot be answered", [refused("a", "model_unavailable")]],
    ["the earlier one is refused", [refused("a", "invalid_input")]],
    ["a read settles the earlier one", [readAgain([READ_TURN("a")])]],
  ])("is sent when %s", (_name, events) => {
    const { state, commands } = run(...waiting, ...events);
    expect(commands).toContainEqual({ type: "send", id: "b", delayMs: 0 });
    expect(item(state, "b").phase).toBe("sending");
  });

  it.each(["not_signed_in", "rate_limited"])(
    "is kept and shown as not sent after %s",
    (code) => {
      const { state, commands } = run(...waiting, refused("a", code), { type: "online" });
      expect(commands.filter((one) => one.type === "send")).toEqual([]);
      expect(state.items.map((one) => one.phase)).toEqual(["not_sent", "not_sent"]);
      expect(unsent(state).map((one) => one.id)).toEqual(["a", "b"]);
      const again = run(...waiting, refused("a", code), { type: "retry", id: "a" });
      expect(again.commands).toEqual([{ type: "send", id: "a", delayMs: 0 }]);
    },
  );

  it("only cancels a message that is still waiting", () => {
    const { state } = run(write("a"), answered("a", advice()), { type: "cancel", id: "a" });
    expect(state.items.map((one) => one.id)).toEqual(["a"]);
  });

  it("stops asking about the same message and says there is no answer", () => {
    const busy = refused("a", "in_progress", { reason: "same_message" });
    const { state, commands } = run(write("a"), ...Array.from({ length: 16 }, () => busy));
    expect(commands).toEqual([]);
    expect(item(state, "a").phase).toBe("no_answer");
  });

  it("does not restart the same message twice, even once a conversation exists again", () => {
    const { state, commands } = run(
      write("a"),
      answered("a", advice()),
      write("b"),
      refused("b", "not_found"),
      write("c"),
      answered("c", advice()),
      refused("b", "not_found"),
    );
    expect(commands).toEqual([]);
    expect(item(state, "b").phase).toBe("refused");
  });

  it("starts a new conversation once when the one it named is not there", () => {
    const events = [write("a"), answered("a", advice()), write("b"), refused("b", "not_found")];
    const first = run(...events);
    expect(first.state.conversationId).toBeNull();
    expect(first.commands).toEqual([{ type: "send", id: "b", delayMs: 0 }]);
    const second = run(...events, refused("b", "not_found"));
    expect(second.commands).toEqual([]);
    expect(item(second.state, "b").phase).toBe("refused");
    expect(unsent(second.state)).toEqual([]);
  });
});

describe("a phone picked up again", () => {
  const away = (ms: number): TalkEvent[] => [
    { type: "hidden", now: NOW },
    { type: "shown", now: NOW + ms },
  ];
  const read = [write("a"), answered("a", advice()), write("b"), answered("b", help, mark("0"))];

  it("folds what was read, after 30 minutes away, and reads again", () => {
    const { state, commands } = run(...read, ...away(30 * MINUTE));
    expect(state.items.map((one) => folded(state, one))).toEqual(["earlier", "earlier"]);
    expect(commands).toEqual([{ type: "read", delayMs: 0 }]);
  });

  it("folds nothing after a shorter break", () => {
    const { state } = run(...read, ...away(29 * MINUTE));
    expect(state.items.map((one) => folded(state, one))).toEqual([null, null]);
  });

  it("shows open what arrived while nobody was looking", () => {
    const { state } = run(
      write("a"),
      { type: "hidden", now: NOW },
      answered("a", help, mark("1")),
      { type: "shown", now: NOW + 90 * MINUTE },
    );
    expect(folded(state, item(state, "a"))).toBeNull();
  });
});

describe("marks and holding back after a read", () => {
  it("folds older advice on the mark a read brings (F02-AC79)", () => {
    const { state } = run(write("a"), answered("a", advice()), readAgain([], mark("3")));
    expect(folded(state, item(state, "a"))).toBe("written_before");
  });

  it("keeps an answer held back when it is read again", () => {
    const { state } = run(
      write("a"),
      answered("a", advice()),
      write("b"),
      { type: "answered", id: "b", reply: help, mark: null, conversationId: null },
      readAgain([READ_TURN("a")]),
    );
    expect(folded(state, item(state, "a"))).toBe("written_before");
  });
});

// The recheck of 1 January 2027.
const unnamedHelp = (id: string): TalkEvent => ({
  type: "answered",
  id,
  reply: help,
  mark: null,
  conversationId: null,
});

describe("after help that names no family, a new answer never looks old", () => {
  it("shows open the answer to a message that was still waiting", () => {
    const { state } = run(
      write("a"),
      write("b"),
      refused("b", "in_progress", { reason: "other_message" }),
      unnamedHelp("a"),
      answered("b", advice(mark("1")), mark("1")),
    );
    expect(folded(state, item(state, "b"))).toBeNull();
  });

  it("shows open the answer to a message that had never left", () => {
    const { state } = run(
      write("a"),
      write("b"),
      lost("b", true),
      unnamedHelp("a"),
      { type: "online" },
      answered("b", advice(mark("1")), mark("1")),
    );
    expect(folded(state, item(state, "b"))).toBeNull();
  });

  it("still holds back an answer read back while it was being worked on", () => {
    const { state } = run(
      readAgain([READ_TURN("b", { state: "answering", reply: null })]),
      write("a"),
      unnamedHelp("a"),
      readAgain([READ_TURN("b")]),
    );
    expect(folded(state, item(state, "b"))).toBe("written_before");
  });

  it("drops the hold when the parent sends the words again", () => {
    const { state } = run(
      write("a"),
      answered("a", advice()),
      write("b"),
      unnamedHelp("b"),
      { type: "retry", id: "a" },
      answered("a", advice(mark("1")), mark("1")),
    );
    expect(folded(state, item(state, "a"))).toBeNull();
  });
});

describe("a read that is behind, and words kept through a reload", () => {
  it.each([
    ["an answer already shown", [write("a"), answered("a", advice())], "answered"],
    ["a message still on its way", [write("a")], "sending"],
  ])("takes nothing from %s", (_name, before, phase) => {
    const { state } = run(...before, readAgain([READ_TURN("a", { state: "not_answered", reply: null })]));
    expect(item(state, "a").phase).toBe(phase);
  });

  it("keeps what an earlier read brought before what the later one brings", () => {
    const { state } = run(readAgain([READ_TURN("old")]), readAgain([READ_TURN("new")]));
    expect(state.items.map((one) => one.id)).toEqual(["old", "new"]);
  });

  const kept: TalkEvent = { type: "restore", items: [{ id: "a", text: "kept", childId: null }] };

  it("shows kept words as not sent, and sends nothing by itself", () => {
    const { state, commands } = run(kept, { type: "online" });
    expect(item(state, "a")).toMatchObject({ phase: "not_sent", text: "kept" });
    expect(commands.filter((one) => one.type === "send")).toEqual([]);
    expect(unsent(state)).toEqual([{ id: "a", text: "kept", childId: null }]);
    const again = run(kept, { type: "retry", id: "a" });
    expect(again.commands).toEqual([{ type: "send", id: "a", delayMs: 0 }]);
  });

  it("takes the server's answer for kept words it turns out to have", () => {
    const { state } = run(kept, readAgain([READ_TURN("a")]));
    expect(item(state, "a").phase).toBe("answered");
  });

  it("never replaces a message on screen with kept words", () => {
    const { state } = run(write("a", "now"), kept);
    expect(state.items).toHaveLength(1);
    expect(item(state, "a")).toMatchObject({ phase: "sending", text: "now" });
  });
});

describe("guards the first tests did not notice", () => {
  it("never sends the words of urgent help again", () => {
    const { state, commands } = run(...gotHelp, { type: "retry", id: "a" });
    expect(commands).toEqual([]);
    expect(item(state, "a").reply).toEqual(help);
  });

  it("counts the time away from when the screen was first put away", () => {
    const { state } = run(
      write("a"),
      answered("a", advice()),
      { type: "hidden", now: NOW },
      { type: "hidden", now: NOW + 20 * MINUTE },
      { type: "shown", now: NOW + 31 * MINUTE },
    );
    expect(folded(state, item(state, "a"))).toBe("earlier");
  });

  it("keeps a message the server is still answering when saving turns out to be off", () => {
    const { state } = run(
      readAgain([READ_TURN("a", { state: "answering", reply: null })]),
      write("b"),
      refused("b", "not_allowed", { reason: "storage_off" }),
    );
    expect(item(state, "a")).toMatchObject({ phase: "no_answer", text: "words" });
  });

  it("leaves unsaved help where it happened when the conversation is read again", () => {
    const { state } = run(
      write("a"),
      answered("a", help, mark("1")),
      write("b"),
      answered("b", advice(mark("1")), mark("1")),
      readAgain([READ_TURN("b", { reply: advice(mark("1")) })], mark("1")),
    );
    expect(state.items.map((one) => one.id)).toEqual(["a", "b"]);
  });
});
