import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SIGN_IN_STORAGE_KEY } from "../../sign-in/settings";
import { emailOf, FakeServices, GMAIL } from "../../test/fake";
import { openApp } from "../../test/open-app";

const EMAIL = "new-parent@example.test";
const heading = (name: string) => screen.findByRole("heading", { level: 1, name });

async function askForCode(app: ReturnType<typeof openApp>, email = EMAIL) {
  await app.user.type(await app.tab.findByLabelText("Email address"), email);
  await app.user.click(app.tab.getByRole("button", { name: "Email me a code" }));
}

async function signIn(app: ReturnType<typeof openApp>, email = EMAIL) {
  await askForCode(app, email);
  await app.user.type(await app.tab.findByLabelText("Code from the email"), app.fake.code);
  await app.user.click(app.tab.getByRole("button", { name: "Sign in" }));
}

describe("welcome", () => {
  it("F01-X01 says that signing in comes first, and keeps the reviewer's line a marked placeholder", async () => {
    openApp("/");
    await heading("Parvarish");
    expect(screen.getByText("[REVIEWER_COPY: LANDING_EMERGENCY_LINE]")).toBeDefined();
    expect(screen.getByText(/You need to sign in before you can use/)).toBeDefined();
    expect(screen.getByRole("link", { name: "Create account" }).getAttribute("href")).toBe(
      "/sign-in",
    );
    expect(screen.getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe("/sign-in");
  });
});

it("welcome does not suggest that the app works without saving", async () => {
  openApp("/");
  await heading("Parvarish");
  expect(document.body.textContent).not.toMatch(/choose whether/i);
  expect(screen.getByText("No password to remember")).toBeDefined();
});

describe("F01-S01 signing in with an emailed code", () => {
  it("creates one account for a new email, with the browser's time zone, and starts step 1", async () => {
    const app = openApp("/sign-in");
    await signIn(app);
    await heading("Before you start");
    expect(app.fake.bodiesOf("POST /api/account")).toEqual([
      { time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone },
    ]);
    expect(app.fake.bodiesOf("POST /otp")).toEqual([
      expect.objectContaining({ email: EMAIL, create_user: true }),
    ]);
  });

  it("F01-S07 takes a returning parent to where they belong, without a new account", async () => {
    const fake = new FakeServices();
    const app = openApp("/sign-in", { fake });
    await signIn(app, fake.addFamily("FAM-A"));
    await heading("You're ready");
    expect(fake.operations()).not.toContain("POST /api/account");
  });

  it("falls back to UTC once when the server does not know the time zone", async () => {
    const fake = new FakeServices();
    const answer = {
      status: 400,
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ code: "invalid_input", message: "x", reason: "time_zone_unknown" }),
    };
    fake.plan("POST /api/account", answer);
    const app = openApp("/sign-in", { fake });
    await signIn(app);
    await heading("Before you start");
    expect(fake.bodiesOf("POST /api/account").at(-1)).toEqual({ time_zone: "UTC" });
    expect(fake.bodiesOf("POST /api/account")).toHaveLength(2);
  });

  it("AX-05 links an email mistake to its field and sends nothing", async () => {
    const app = openApp("/sign-in");
    await askForCode(app, "not-an-email");
    const field = screen.getByLabelText("Email address");
    expect(field.getAttribute("aria-invalid")).toBe("true");
    expect(document.getElementById(field.getAttribute("aria-describedby") ?? "")?.textContent).toBe(
      "Enter your full email address, for example name@example.com.",
    );
    expect(document.activeElement).toBe(field);
    expect(app.fake.operations()).not.toContain("POST /otp");
  });

  it("F01-X01 says so when sign-in isn't working, keeps the email, and clears nothing", async () => {
    const fake = new FakeServices();
    fake.signInDown = true;
    const app = openApp("/sign-in", { fake });
    await askForCode(app);
    await screen.findByText("Sign-in isn't working right now. Please try again.");
    expect(screen.getByLabelText<HTMLInputElement>("Email address").value).toBe(EMAIL);
    expect(document.body.textContent).not.toMatch(/expired/i);
  });

  it("asks the parent to wait after too many codes", async () => {
    const fake = new FakeServices();
    fake.tooManyCodes = true;
    const app = openApp("/sign-in", { fake });
    await askForCode(app);
    await screen.findByText("Too many tries. Please wait a few minutes, then try again.");
  });
});

describe("the code", () => {
  it("one message covers a wrong and an expired code, linked to the field", async () => {
    const app = openApp("/sign-in");
    await askForCode(app);
    const field = await screen.findByLabelText("Code from the email");
    await app.user.type(field, "000000");
    await app.user.click(screen.getByRole("button", { name: "Sign in" }));
    const message = await screen.findByText(
      "That code didn't work. It may be mistyped or too old. Check it, or ask for a new one.",
    );
    expect(field.getAttribute("aria-describedby")).toContain(message.id);
    expect(document.activeElement).toBe(field);
    expect(document.body.textContent).not.toContain("Raw service text");
  });

  it.each([
    ["six digits", "123456"],
    ["eight digits", "12345678"],
    ["ten digits", "1234567890"],
    ["spaces from the email", " 123 456 "],
  ])("accepts %s", async (_label, typed) => {
    const app = openApp("/sign-in");
    app.fake.code = typed.replace(/\s/g, "");
    await askForCode(app);
    await app.user.type(await screen.findByLabelText("Code from the email"), typed);
    await app.user.click(screen.getByRole("button", { name: "Sign in" }));
    await heading("Before you start");
  });

  it.each(["12345", "12345678901", "12a456"])("does not send %s", async (typed) => {
    const app = openApp("/sign-in");
    await askForCode(app);
    await app.user.type(await screen.findByLabelText("Code from the email"), typed);
    await app.user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("Enter the code from the email. It has only digits, at least 6.");
    expect(app.fake.operations()).not.toContain("POST /verify");
  });

  it("lets the phone fill the code in", async () => {
    const app = openApp("/sign-in");
    await askForCode(app);
    const field = await screen.findByLabelText("Code from the email");
    expect(field.getAttribute("autocomplete")).toBe("one-time-code");
    expect(field.getAttribute("inputmode")).toBe("numeric");
  });

  describe("a new code", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    it("can be asked for after a minute", async () => {
      const app = openApp("/sign-in");
      const field = await screen.findByLabelText("Email address");
      await app.user.type(field, EMAIL);
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
      act(() => {
        screen.getByRole("button", { name: "Email me a code" }).click();
      });
      await vi.waitFor(() => screen.getByLabelText("Code from the email"));
      expect(screen.queryByRole("button", { name: "Send a new code" })).toBeNull();
      act(() => {
        vi.advanceTimersByTime(60_000);
      });
      act(() => {
        screen.getByRole("button", { name: "Send a new code" }).click();
      });
      await vi.waitFor(() => screen.getByText("We've sent a new code. Use the newest email."));
      expect(app.fake.bodiesOf("POST /otp")).toHaveLength(2);
    });
  });
});

describe("a sign-in our server does not accept", () => {
  it("use_email_code: signs out on this device, says why kindly, and offers the email code", async () => {
    const fake = new FakeServices();
    // As if Google had just sent back an account that isn't Gmail.
    localStorage.setItem(
      SIGN_IN_STORAGE_KEY,
      JSON.stringify(fake.startSession("someone@example.test", "oauth")),
    );
    openApp("/children", { fake });
    await screen.findByText(
      "Google sign-in works with Gmail addresses. Please use an email code instead.",
    );
    expect(screen.getByLabelText("Email address")).toBeDefined();
    expect(localStorage).toHaveLength(0);
    expect(fake.operations()).toContain("POST /logout");
  });

  it("sign_in_method_not_allowed: the same, without naming Google", async () => {
    const fake = new FakeServices();
    fake.codeMethod = "password";
    const app = openApp("/sign-in", { fake });
    await signIn(app);
    await screen.findByText("That way of signing in doesn't work here. Please use an email code.");
    expect(localStorage).toHaveLength(0);
  });

  it("accepts a Google sign-in with a Gmail address", async () => {
    const fake = new FakeServices();
    const email = `parent-a${GMAIL}`;
    localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify(fake.startSession(email, "oauth")));
    openApp("/", { fake });
    await heading("Before you start");
  });
});

describe('"can\'t check right now" is not "expired"', () => {
  it("shows it calmly, clears nothing, and continues after Try again", async () => {
    const fake = new FakeServices();
    fake.cannotCheck = true;
    const app = openApp("/children", { fake, as: fake.addFamily("FAM-A") });
    await screen.findByText("Sign-in isn't working right now. Please try again.");
    expect(document.body.textContent).not.toMatch(/expired|sign in again/i);
    expect(localStorage).toHaveLength(1);

    fake.cannotCheck = false;
    await app.user.click(screen.getByRole("button", { name: "Try again" }));
    await heading("Children");
  });
});

describe("signing out", () => {
  it.each([
    ["up", false],
    ["down", true],
  ])("ends this device's sign-in only, with the service %s", async (_label, down) => {
    const fake = new FakeServices();
    const app = openApp("/children", { fake, as: fake.addFamily("FAM-A") });
    await heading("Children");
    fake.signInDown = down;
    await app.user.click(screen.getByRole("button", { name: "Sign out" }));

    await screen.findByRole("link", { name: "Create account" });
    expect(app.path()).toBe("/");
    expect(document.body.textContent).not.toContain("Bee");
    expect(localStorage).toHaveLength(0);
    const signOut = fake.seen.find(({ operation }) => operation === "POST /logout");
    expect(new URL(signOut?.url ?? "").searchParams.get("scope")).toBe("local");
  });

  it("takes every other tab to Welcome as well", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    const first = openApp("/children", { fake, as });
    await first.tab.findByText("Bee");
    const second = openApp("/children", { fake });
    await second.tab.findByText("Bee");
    await first.user.click(first.tab.getByRole("button", { name: "Sign out" }));
    await second.tab.findByRole("link", { name: "Create account" });
    expect(second.container.textContent).not.toContain("Bee");
  });
});

describe("a different account in another tab", () => {
  it("clears the first page and sends nothing from it under the new account", async () => {
    const fake = new FakeServices();
    const first = openApp("/children/new", { fake, as: fake.addFamily("FAM-A") });
    await first.user.type(await first.tab.findByLabelText("Nickname"), "Canary");

    // The other tab signs in. This one has not been told yet when Save is pressed.
    const other = fake.addFamily("FAM-E");
    localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify(fake.startSession(other)));
    const [month, year] = screen.getAllByRole("combobox");
    await first.user.selectOptions(month as HTMLElement, "3");
    await first.user.selectOptions(year as HTMLElement, String(new Date().getFullYear() - 8));
    await first.user.click(first.tab.getByRole("button", { name: "Save" }));

    await heading("You're ready");
    expect(screen.queryByDisplayValue("Canary")).toBeNull();
    expect(fake.operations()).not.toContain("POST /api/children");
    expect(fake.childrenOf(other)).toEqual([]);
  });

  it("clears the page as soon as the other tab signs in", async () => {
    const fake = new FakeServices();
    const first = openApp("/children", { fake, as: fake.addFamily("FAM-A") });
    await first.tab.findByText("Bee");
    fake.addFamily("FAM-B");
    const asked = fake.seen.length;

    const second = openApp("/children", { fake, as: emailOf("FAM-B") });
    await second.tab.findByText("Rue");
    // The client announces a sign-in; a page load alone is not one.
    await second.user.click(second.tab.getByRole("button", { name: "Sign out" }));
    await signInAt(second, emailOf("FAM-B"));
    await first.tab.findByRole("heading", { level: 1, name: "You're ready" });
    await waitFor(() => {
      expect(first.container.textContent).toContain("Rue");
    });
    const later = fake.seen.slice(asked).filter(({ operation }) => operation.includes("/api/"));
    expect(new Set(later.map(({ email }) => email))).toEqual(new Set([emailOf("FAM-B")]));
  });
});

async function signInAt(app: ReturnType<typeof openApp>, email: string) {
  await app.user.click(await app.tab.findByRole("link", { name: "Sign in" }));
  await signIn(app, email);
}
