// T9: the Talk screen against the pretend server. Invented words only.
import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FakeServices, PRACTICE_HELP, type FamilyName } from "../../test/fake";
import { openApp } from "../../test/open-app";

const SEND = "POST /api/messages";

function openTalk(family: FamilyName = "FAM-A", fake = new FakeServices()) {
  const as = fake.addFamily(family);
  return { ...openApp("/talk", { fake, as }), as };
}

type App = ReturnType<typeof openTalk>;

const box = () => screen.findByLabelText<HTMLTextAreaElement>("Your message");
const send = () => screen.getByRole<HTMLButtonElement>("button", { name: "Send" });

async function say(app: App, text: string) {
  await app.user.type(await box(), text);
  await app.user.click(send());
}

const sent = (app: App) =>
  app.fake.bodiesOf(SEND) as { client_message_id: string; text: string; child_id?: string }[];

describe("asking", () => {
  it("F02-S01 opens on a box to type in, with urgent help in reach", async () => {
    openTalk();
    expect(await screen.findByText("What's on your mind?")).toBeDefined();
    expect(screen.getByText("Urgent help")).toBeDefined();
    expect(send().disabled).toBe(true);
  });

  it("shows the words at once, then one answer with its parts named", async () => {
    const app = openTalk();
    const release = app.fake.hold(SEND);
    await say(app, "He screams when I take the tablet");
    expect(screen.getByText("He screams when I take the tablet")).toBeDefined();
    expect(screen.getByText("Sending…")).toBeDefined();
    expect((await box()).value).toBe("");
    release();
    expect(await screen.findByRole("heading", { name: "One thing to try" })).toBeDefined();
    expect(screen.getByRole("heading", { name: "Words you could use" })).toBeDefined();
    expect(screen.getByText("For Bee")).toBeDefined();
    expect(screen.getByText("Built from reviewed guidance")).toBeDefined();
    expect(screen.getByText("Saved")).toBeDefined();
    expect(sent(app)).toHaveLength(1);
  });

  it("AX-01 leaves the parent in the box after sending, and when the answer arrives", async () => {
    const app = openTalk();
    await say(app, "one");
    expect(document.activeElement).toBe(await box());
    await screen.findByRole("heading", { name: "One thing to try" });
    expect(document.activeElement).toBe(await box());
  });

  it("keeps the box open, so that a follow-up can be written while one is answered", async () => {
    const app = openTalk();
    const release = app.fake.hold(SEND);
    await say(app, "first");
    await say(app, "second");
    expect(sent(app).map((one) => one.text)).toEqual(["first", "second"]);
    release();
  });

  it("offers the children to several-child families, and never waits for a choice", async () => {
    const app = openTalk("FAM-B");
    await say(app, "one");
    await app.user.click(await screen.findByRole("button", { name: "Rue" }));
    await say(app, "two");
    await waitFor(() => {
      expect(sent(app)).toHaveLength(2);
    });
    expect(sent(app)[0]?.child_id).toBeUndefined();
    expect(sent(app)[1]?.child_id).toBeDefined();
  });

  it("answers 'which child' by sending the same words again, with the child", async () => {
    const app = openTalk("FAM-B");
    app.fake.talkNext = ["which_child"];
    await say(app, "She won't sleep");
    expect(await screen.findByText("Practice: which child is this about?")).toBeDefined();
    await app.user.click(screen.getAllByRole("button", { name: "Kit" })[0] as HTMLElement);
    await waitFor(() => {
      expect(sent(app)).toHaveLength(2);
    });
    expect(sent(app)[1]).toMatchObject({ text: "She won't sleep" });
    expect(sent(app)[1]?.child_id).toBeDefined();
    expect(sent(app)[1]?.client_message_id).not.toBe(sent(app)[0]?.client_message_id);
  });
});

describe("safety", () => {
  it("shows urgent help, with a number to call, and folds the earlier advice", async () => {
    const app = openTalk();
    await say(app, "one");
    await screen.findByRole("heading", { name: "One thing to try" });
    app.fake.talkNext = ["help"];
    await say(app, "two");
    expect(await screen.findByText(PRACTICE_HELP)).toBeDefined();
    expect(screen.getByRole("link", { name: "Call Practice helpline" }).getAttribute("href")).toBe(
      "tel:0000",
    );
    const fold = screen.getByText("Written before your later message").closest("details");
    expect(fold?.open).toBe(false);
    expect(fold?.textContent).toContain("One thing to try");
  });

  it("keeps help on the screen while the parent looks at another page", async () => {
    const app = openTalk();
    app.fake.talkNext = ["help"];
    const release = app.fake.hold(SEND);
    await say(app, "one");
    await app.router.navigate("/settings");
    release();
    await screen.findByRole("heading", { level: 1, name: "Settings" });
    await app.router.navigate("/talk");
    expect(await screen.findByText(PRACTICE_HELP)).toBeDefined();
  });

  it("stops when saving turns out to be off, but not over help", async () => {
    const app = openTalk();
    app.fake.talkNext = ["help"];
    await say(app, "one");
    await screen.findByText(PRACTICE_HELP);
    app.fake.setStorage(app.as, false);
    await say(app, "two");
    expect(await screen.findByText("Saving is off, so Talk has stopped.")).toBeDefined();
    expect(screen.getByText(PRACTICE_HELP)).toBeDefined();
    expect(screen.queryByLabelText("Your message")).toBeNull();
    expect(app.path()).toBe("/talk");
  });

  it("goes to the paused page when saving is off and nothing must stay", async () => {
    const app = openTalk();
    await box();
    app.fake.setStorage(app.as, false);
    await say(app, "one");
    await screen.findByRole("heading", { level: 1, name: "Parvarish is paused" });
  });
});

describe("when it does not go well", () => {
  it("keeps the words and shows the bundled safety lines when nothing arrives", async () => {
    const app = openTalk();
    await box();
    app.fake.plan(SEND, "down");
    app.fake.plan(SEND, "down");
    await say(app, "one");
    const again = await screen.findByRole("button", { name: "Try again" }, { timeout: 8000 });
    expect(screen.getByText("No answer yet. Your words are kept here.")).toBeDefined();
    expect(screen.getByText("[REVIEWER_COPY: OFFLINE_SAFETY_LINE]")).toBeDefined();
    await app.user.click(again);
    await screen.findByRole("heading", { name: "One thing to try" });
    expect(new Set(sent(app).map((one) => one.client_message_id)).size).toBe(1);
  });

  it("shows the server's own words for a failure, whatever its status", async () => {
    const app = openTalk();
    await box();
    app.fake.plan(SEND, {
      status: 503,
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ code: "model_unavailable", message: "Reviewed words from server." }),
    });
    await say(app, "one");
    expect(await screen.findByText("Reviewed words from server.")).toBeDefined();
    expect(screen.getByText("Not answered")).toBeDefined();
    expect(screen.getByRole("button", { name: "Try again" })).toBeDefined();
  });

  it("keeps words through a reload, and leaves sending them to the parent", async () => {
    const fake = new FakeServices();
    const first = openTalk("FAM-A", fake);
    await box();
    fake.plan(SEND, "down");
    fake.plan(SEND, "down");
    await say(first, "kept words");
    await screen.findByRole("button", { name: "Try again" }, { timeout: 8000 });
    const kept = Object.entries(sessionStorage).filter(([key]) => key.startsWith("parvarish:talk:"));
    expect(kept[0]?.[1]).toContain("kept words");
  });

  it("leaves nothing of the words in the tab after signing out", async () => {
    const app = openTalk();
    await app.user.type(await box(), "typed, not sent");
    expect(JSON.stringify(Object.values(sessionStorage))).toContain("typed, not sent");
    await app.user.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => {
      expect(JSON.stringify(Object.values(sessionStorage))).not.toContain("typed, not sent");
    });
  });
});

describe("reading again", () => {
  it("shows the conversation the server holds", async () => {
    const fake = new FakeServices();
    const app = openTalk("FAM-A", fake);
    await say(app, "earlier words");
    await screen.findByRole("heading", { name: "One thing to try" });
    await app.router.navigate("/settings");
    await app.router.navigate("/talk");
    expect(await screen.findByText("earlier words")).toBeDefined();
    expect(sent(app)).toHaveLength(1);
  });

  it("says so when the history can't be read, and still lets the parent write", async () => {
    const fake = new FakeServices();
    fake.plan("GET /api/conversation", "down");
    openTalk("FAM-A", fake);
    expect(await screen.findByText("Can't load your history right now")).toBeDefined();
    expect(await box()).toBeDefined();
  });
});

describe("marks from elsewhere", () => {
  it("folds earlier advice on the mark an error brings", async () => {
    const app = openTalk();
    await say(app, "one");
    await screen.findByRole("heading", { name: "One thing to try" });
    app.fake.plan(SEND, {
      status: 503,
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        code: "model_unavailable",
        message: "Reviewed words from server.",
        family_safety_mark: { boot: "1", epoch: "1" },
      }),
    });
    await say(app, "two");
    expect(await screen.findByText("Written before your later message")).toBeDefined();
  });

  it("F02-AC78 folds advice in this tab when another tab gets help", async () => {
    const fake = new FakeServices();
    const first = openTalk("FAM-A", fake);
    await say(first, "one");
    await first.tab.findByRole("heading", { name: "One thing to try" });
    const second = openApp("/talk", { fake, as: first.as });
    await second.tab.findByText("one");
    fake.talkNext = ["help"];
    await second.user.type(await second.tab.findByLabelText("Your message"), "two");
    await second.user.click(second.tab.getByRole("button", { name: "Send" }));
    await second.tab.findByText(PRACTICE_HELP);
    expect(await first.tab.findByText("Written before your later message")).toBeDefined();
  });
});
