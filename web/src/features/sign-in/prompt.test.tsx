import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SIGN_IN_STORAGE_KEY } from "../../sign-in/settings";
import { emailOf, FakeServices } from "../../test/fake";
import { openApp } from "../../test/open-app";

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
