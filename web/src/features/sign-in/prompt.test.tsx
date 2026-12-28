import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "../../sign-in/settings";
import { createSignIn } from "../../sign-in/sign-in";
import { emailOf, FakeServices } from "../../test/fake";
import { connect, openApp } from "../../test/open-app";

const YEAR = String(new Date().getFullYear() - 8);
const nickname = () => screen.getByLabelText<HTMLInputElement>("Nickname");
const findPrompt = async () =>
  within(await screen.findByRole("dialog", { name: "Please sign in again" }));

/** A half-filled child form whose sign-in then ends. */
async function endedOverForm() {
  const fake = new FakeServices();
  const as = fake.addFamily("FAM-E");
  const app = openApp("/children/new", { fake, as });
  await app.user.type(await screen.findByLabelText("Nickname"), "Canary");
  await app.user.selectOptions(screen.getByLabelText("Birth month"), "3");
  await app.user.selectOptions(screen.getByLabelText("Birth year"), YEAR);
  fake.endPasses();
  fake.refuseRenewal = true;
  await app.user.click(screen.getByRole("button", { name: "Save" }));
  const prompt = await findPrompt();
  fake.refuseRenewal = false;
  return { ...app, as, prompt };
}

async function signInAgain({ user, prompt, fake }: Awaited<ReturnType<typeof endedOverForm>>, email: string) {
  const field = prompt.getByLabelText("Email address");
  await user.clear(field);
  await user.type(field, email);
  await user.click(prompt.getByRole("button", { name: "Email me a code" }));
  await user.type(await prompt.findByLabelText("Code from the email"), fake.code);
  await user.click(prompt.getByRole("button", { name: "Sign in" }));
}

describe("F01-X02 the session-expired prompt", () => {
  it("AX-06 opens over the page, keeps what was typed, and lets the parent save afterwards", async () => {
    const app = await endedOverForm();
    expect(nickname().value).toBe("Canary");
    expect(app.path()).toBe("/children/new");
    expect(app.prompt.getByText("[REVIEWER_COPY: SESSION_EXPIRED_SAFETY_LINE]")).toBeDefined();

    await signInAgain(app, app.as);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(nickname().value).toBe("Canary");
    expect(screen.getByLabelText<HTMLSelectElement>("Birth month").value).toBe("3");
    expect(app.fake.childrenOf(app.as)).toEqual([]);

    await app.user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByRole("heading", { level: 1, name: "Children" });
    expect(app.fake.childrenOf(app.as)).toHaveLength(1);
  });

  it("fills in the email this page belongs to", async () => {
    const { prompt, as } = await endedOverForm();
    expect(prompt.getByLabelText<HTMLInputElement>("Email address").value).toBe(as);
  });

  it("a different account coming back clears the form and saves nothing", async () => {
    const app = await endedOverForm();
    app.fake.addFamily("FAM-B");
    await signInAgain(app, emailOf("FAM-B"));
    await screen.findByRole("heading", { level: 1, name: "You're ready" });
    expect(screen.queryByDisplayValue("Canary")).toBeNull();
    expect(app.fake.childrenOf(emailOf("FAM-B"))).toHaveLength(3);
    expect(app.fake.childrenOf(app.as)).toEqual([]);
  });

  it("a sign-in our server doesn't accept says why, and still keeps the form", async () => {
    const app = await endedOverForm();
    app.fake.codeMethod = "password";
    await signInAgain(app, app.as);
    await screen.findByText("That way of signing in doesn't work here. Please use an email code.");
    expect(app.prompt.getByLabelText("Email address")).toBeDefined();
    expect(nickname().value).toBe("Canary");
    expect(localStorage).toHaveLength(0);
  });

  it("can be left, which clears the page", async () => {
    const app = await endedOverForm();
    await app.user.click(app.prompt.getByRole("button", { name: "Leave without saving" }));
    await screen.findByRole("link", { name: "Create account" });
    expect(screen.queryByDisplayValue("Canary")).toBeNull();
    expect(localStorage).toHaveLength(0);
  });

  it("a page that was still loading loads after signing in again", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    const app = openApp("/home", { fake, as });
    await screen.findByText("Bee");
    fake.endPasses();
    fake.refuseRenewal = true;
    await app.user.click(screen.getByRole("link", { name: "See your children" }));
    const prompt = await findPrompt();
    fake.refuseRenewal = false;
    await signInAgain({ ...app, as, prompt }, as);
    await screen.findByRole("link", { name: "Change Bee's details" });
  });

  it("shows the page as the account now stands, when that leaves the page open", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    const app = openApp("/home", { fake, as });
    await screen.findByText("Bee");
    fake.endPasses();
    fake.refuseRenewal = true;
    await app.user.click(screen.getByRole("link", { name: "See your children" }));
    const prompt = await findPrompt();
    fake.refuseRenewal = false;
    fake.setStorage(as, false);
    await signInAgain({ ...app, as, prompt }, as);
    await screen.findByRole("link", { name: "Change Bee's details" });
    // Decision J: with saving off now, no child can be added.
    expect(screen.queryByRole("link", { name: "Add a child" })).toBeNull();
  });

  it("keeps a half-filled page even when the account now belongs on another one", async () => {
    const app = await endedOverForm();
    app.fake.setStorage(app.as, false);
    await signInAgain(app, app.as);
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(nickname().value).toBe("Canary");
    // The server has the last word when the parent saves.
    await app.user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByRole("heading", { level: 1, name: "Parvarish is paused" });
    expect(app.fake.childrenOf(app.as)).toEqual([]);
  });

  it("keeps the text in another tab too, when the renewal is refused there", async () => {
    const fake = new FakeServices();
    const first = openApp("/children/new", { fake, as: fake.addFamily("FAM-E") });
    await first.user.type(await first.tab.findByLabelText("Nickname"), "Canary");
    const second = openApp("/children", { fake });
    await second.tab.findByText("Add your first child");
    fake.endPasses();
    fake.refuseRenewal = true;
    await second.user.click(second.tab.getByRole("link", { name: "Add a child" }));
    await second.user.type(second.tab.getByLabelText("Nickname"), "Kit");
    await second.user.selectOptions(second.tab.getByLabelText("Birth month"), "3");
    await second.user.selectOptions(second.tab.getByLabelText("Birth year"), YEAR);
    await second.user.click(second.tab.getByRole("button", { name: "Save" }));
    await second.tab.findByRole("dialog");
    await first.tab.findByRole("dialog");
    expect(first.tab.getByLabelText<HTMLInputElement>("Nickname").value).toBe("Canary");
  });
});

describe("what is not an ended sign-in", () => {
  it("a pass that ran out is renewed without the parent noticing", async () => {
    const fake = new FakeServices();
    const app = openApp("/home", { fake, as: fake.addFamily("FAM-A") });
    await screen.findByText("Bee");
    fake.endPasses();
    await app.user.click(screen.getByRole("link", { name: "See your children" }));
    await screen.findByRole("link", { name: "Change Bee's details" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(fake.operations().filter((one) => one === "POST /token")).toHaveLength(1);
  });

  it("our server unable to check: Not saved, no prompt, nothing cleared", async () => {
    const fake = new FakeServices();
    const app = openApp("/children/new", { fake, as: fake.addFamily("FAM-E") });
    await app.user.type(await screen.findByLabelText("Nickname"), "Canary");
    await app.user.selectOptions(screen.getByLabelText("Birth month"), "3");
    await app.user.selectOptions(screen.getByLabelText("Birth year"), YEAR);
    fake.cannotCheck = true;
    await app.user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Not saved. Try again.");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(nickname().value).toBe("Canary");
    expect(localStorage).toHaveLength(1);
  });

  describe("a renewal that meets a passing fault", () => {
    beforeEach(() => {
      vi.useFakeTimers();
    });
    afterEach(() => {
      vi.useRealTimers();
    });

    /** Long enough for the client's own retries, of about half a minute. */
    const settle = () => act(() => vi.advanceTimersByTimeAsync(45_000));

    /** A sign-in whose pass has run out by the clock: then the client may delete it. */
    function runOut(fake: FakeServices, email: string): string {
      const session = fake.startSession(email);
      localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify({ ...session, expires_at: 1 }));
      return session.refresh_token;
    }

    const FAULTS = [
      { status: 429, as: "json" },
      { status: 429, as: "html" },
      { status: 500, as: "json" },
      { status: 503, as: "html" },
      { status: 507, as: "json" },
      // A firewall or a café's sign-on page, not the sign-in service.
      { status: 403, as: "html" },
    ] as const;

    it.each(FAULTS)("$status ($as) when the app opens keeps the sign-in", async (fault) => {
      const fake = new FakeServices();
      const key = runOut(fake, fake.addFamily("FAM-A"));
      fake.renewalFault = fault;
      openApp("/children", { fake });
      await settle();
      expect(screen.getByText("Sign-in isn't working right now. Please try again.")).toBeDefined();
      expect(localStorage.getItem(SIGN_IN_STORAGE_KEY)).toContain(key);
    });

    it.each(FAULTS)("$status ($as) on an open page keeps the sign-in and the text", async (fault) => {
      const fake = new FakeServices();
      const as = fake.addFamily("FAM-E");
      openApp("/children/new", { fake, as });
      await settle();
      fireEvent.change(nickname(), { target: { value: "Canary" } });
      fireEvent.change(screen.getByLabelText("Birth month"), { target: { value: "3" } });
      fireEvent.change(screen.getByLabelText("Birth year"), { target: { value: YEAR } });
      const key = runOut(fake, as);
      fake.renewalFault = fault;
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
      await settle();
      expect(screen.getByText("Not saved. Try again.")).toBeDefined();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(nickname().value).toBe("Canary");
      expect(localStorage.getItem(SIGN_IN_STORAGE_KEY)).toContain(key);
    });

    const REFUSALS = ["refresh_token_not_found", "session_not_found"];

    it.each(REFUSALS)("a real refusal (%s) when the app opens ends it, and says so", async (code) => {
      const fake = new FakeServices();
      fake.refusalCode = code;
      runOut(fake, fake.addFamily("FAM-A"));
      fake.refuseRenewal = true;
      openApp("/children", { fake });
      await settle();
      expect(screen.getByText("You've been signed out. Please sign in again.")).toBeDefined();
      expect(localStorage).toHaveLength(0);
    });

    it.each(REFUSALS)("a real refusal (%s) on an open page opens the prompt", async (code) => {
      const fake = new FakeServices();
      fake.refusalCode = code;
      const as = fake.addFamily("FAM-A");
      openApp("/home", { fake, as });
      await settle();
      runOut(fake, as);
      fake.refuseRenewal = true;
      fireEvent.click(screen.getByRole("link", { name: "See your children" }));
      await settle();
      expect(screen.getByRole("dialog", { name: "Please sign in again" })).toBeDefined();
    });
  });

  it("uses the pass another tab has just renewed, instead of renewing it again", async () => {
    const fake = new FakeServices();
    connect(fake);
    const old = fake.startSession("fam-a@example.test");
    localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify(old));
    const signIn = createSignIn(FAKE_SIGN_IN);
    const newer = fake.startSession("fam-a@example.test");
    localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify(newer));
    await expect(signIn.passFor(old.user.id, old.access_token)).resolves.toEqual({
      state: "ready",
      token: newer.access_token,
    });
    expect(fake.operations()).not.toContain("POST /token");
    signIn.close();
  });

  describe("with the sign-in service down when the app opens", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    it("says it is still trying, then that it isn't working, and keeps the sign-in", async () => {
      vi.useFakeTimers();
      const fake = new FakeServices();
      const session = fake.startSession(fake.addFamily("FAM-A"));
      localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify({ ...session, expires_at: 1 }));
      fake.signInDown = true;
      openApp("/children", { fake });
      await act(() => vi.advanceTimersByTimeAsync(4000));
      expect(screen.getByText("This is taking longer than usual. Still trying…")).toBeDefined();
      await act(() => vi.advanceTimersByTimeAsync(40_000));
      expect(screen.getByText("Sign-in isn't working right now. Please try again.")).toBeDefined();
      expect(document.body.textContent).not.toMatch(/expired|signed out/i);
      expect(localStorage.getItem(SIGN_IN_STORAGE_KEY)).toContain(session.refresh_token);
    });
  });
});

it("AX-05 the prompt is described by its text and the safety line", async () => {
  await endedOverForm();
  const dialog = screen.getByRole("dialog");
  const described = (dialog.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .map((id) => document.getElementById(id)?.textContent ?? "")
    .join(" ");
  expect(described).toContain("Your sign-in has ended.");
  expect(described).toContain("[REVIEWER_COPY: SESSION_EXPIRED_SAFETY_LINE]");
});
