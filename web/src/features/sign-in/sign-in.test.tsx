import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SIGN_IN_STORAGE_KEY } from "../../sign-in/settings";
import { emailOf, FakeServices, GMAIL } from "../../test/fake";
import { openApp } from "../../test/open-app";

const EMAIL = "new-parent@example.test";
/**
 * With the clock held: waits, in real time, until `check` passes. The client
 * makes a code request's proof with real cryptography, which no clock moves.
 */
async function until(check: () => unknown) {
  for (let tries = 0; tries < 200; tries += 1) {
    try {
      check();
      return;
    } catch {
      // React draws only once `act` has ended, so look again after each short wait.
      await act(async () => {
        await new Promise((resolve) => realTimeout(resolve, 10));
        await vi.advanceTimersByTimeAsync(0);
      });
    }
  }
  check();
}
const realTimeout = globalThis.setTimeout;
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
      // The minute starts in an effect, which React may still have to run.
      await act(() => Promise.resolve());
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

describe("M3 signing out with a pass that has run out", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

  /** An open page whose pass has since run out, as after a night in a pocket. */
  async function openThenRunOut() {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    openApp("/home", { fake, as });
    await pass(100);
    expect(screen.getByText("Bee")).toBeDefined();
    const session = fake.startSession(as);
    localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify({ ...session, expires_at: 1 }));
    localStorage.setItem(`${SIGN_IN_STORAGE_KEY}-code-verifier`, "left over");
    return { fake, as };
  }

  const signOut = () => {
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
  };

  async function signInAs(email: string, code: string) {
    fireEvent.click(screen.getByRole("link", { name: "Sign in" }));
    await pass(0);
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: email } });
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await until(() => screen.getByLabelText("Code from the email"));
    fireEvent.change(screen.getByLabelText("Code from the email"), { target: { value: code } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await until(() => screen.getByRole("heading", { name: "You're ready" }));
    await pass(100);
  }

  it("offline: nothing is left on the device from the press itself", async () => {
    const { fake } = await openThenRunOut();
    fake.signInDown = true;
    signOut();
    expect(localStorage).toHaveLength(0);
    await pass(1000);
    expect(screen.getByRole("link", { name: "Create account" })).toBeDefined();

    // The next person opens the app, online again.
    fake.signInDown = false;
    cleanup();
    openApp("/children", { fake });
    await pass(1000);
    expect(screen.getByRole("heading", { name: "Sign in or create an account" })).toBeDefined();
    await pass(60_000);
    expect(localStorage).toHaveLength(0);
    expect(document.body.textContent).not.toContain("Bee");
  });

  it("a renewal already on its way doesn't bring the sign-in back", async () => {
    const { fake } = await openThenRunOut();
    const answered = fake.hold("POST /token");
    fireEvent.click(screen.getByRole("link", { name: "See your children" }));
    await pass(0);
    expect(fake.operations()).toContain("POST /token");
    signOut();
    expect(localStorage).toHaveLength(0);
    answered();
    await pass(60_000);
    expect(localStorage).toHaveLength(0);
    expect(screen.getByRole("link", { name: "Create account" })).toBeDefined();
  });

  it("the last parent's sign-out never ends the next person's sign-in", async () => {
    const { fake } = await openThenRunOut();
    fake.signInDown = true;
    signOut();
    await pass(1000);
    fake.signInDown = false;
    const next = fake.addFamily("FAM-B");
    await signInAs(next, fake.code);
    expect(screen.getByText("Rue")).toBeDefined();
    await pass(60_000);
    expect(localStorage.getItem(SIGN_IN_STORAGE_KEY)).toContain(next);
    expect(screen.getByText("Rue")).toBeDefined();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("online: the service is told too, so the sign-in ends there as well", async () => {
    const { fake, as } = await openThenRunOut();
    signOut();
    await pass(1000);
    const told = fake.seen.find(({ operation }) => operation === "POST /logout");
    expect(told?.email).toBe(as);
    expect(new URL(told?.url ?? "").searchParams.get("scope")).toBe("local");
    expect(localStorage).toHaveLength(0);
  });
});

describe("M4 when the app can't connect", () => {
  const LINE = "[REVIEWER_COPY: LANDING_EMERGENCY_LINE]";

  it.each(["/", "/home", "/sign-in"])("our server is down at %s: the line, and no blame for sign-in", async (path) => {
    const fake = new FakeServices();
    fake.plan("GET /api/session", "down");
    openApp(path, { fake, as: fake.addFamily("FAM-A") });
    await heading("Can't connect right now");
    expect(screen.getByText(LINE)).toBeDefined();
    expect(document.body.textContent).not.toMatch(/sign-in isn't working/i);
    expect(screen.getByText("Parvarish can't be reached right now. Please try again.")).toBeDefined();
  });

  it("sign-in can't be checked: the line, and what is wrong", async () => {
    const fake = new FakeServices();
    fake.cannotCheck = true;
    openApp("/", { fake, as: fake.addFamily("FAM-A") });
    await screen.findByText("Sign-in isn't working right now. Please try again.");
    expect(screen.getByText(LINE)).toBeDefined();
  });

  it("signing in fails: the line is on the sign-in page, at both steps", async () => {
    const app = openApp("/sign-in");
    await heading("Sign in or create an account");
    expect(screen.getByText(LINE)).toBeDefined();
    await askForCode(app);
    await heading("Enter your code");
    expect(screen.getByText(LINE)).toBeDefined();
  });

  describe("and it takes long", () => {
    afterEach(() => {
      vi.useRealTimers();
    });

    it("shows the line while it is still trying", async () => {
      vi.useFakeTimers();
      const fake = new FakeServices();
      fake.hold("GET /api/session");
      openApp("/", { fake, as: fake.addFamily("FAM-A") });
      await act(() => vi.advanceTimersByTimeAsync(4000));
      expect(screen.getByText(LINE)).toBeDefined();
    });
  });
});

describe("m3 a connection that stalls", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });
  const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

  it("a save ends with Not saved, and can be tried again", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    openApp("/settings", { fake, as });
    await pass(100);
    fake.hold("PUT /api/settings");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await pass(30_000);
    expect(screen.getByText("Not saved. Try again.")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await pass(100);
    expect(screen.getByText("Saved.")).toBeDefined();
  });

  it("asking for a code ends too", async () => {
    const fake = new FakeServices();
    fake.hold("POST /otp");
    openApp("/sign-in", { fake });
    await pass(100);
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: EMAIL } });
    fireEvent.click(screen.getByRole("button", { name: "Email me a code" }));
    await until(() => {
      expect(fake.operations()).toContain("POST /otp");
    });
    await pass(30_000);
    expect(screen.getByText("Sign-in isn't working right now. Please try again.")).toBeDefined();
  });
});

it("offline, Continue with Google stays in the app and says so", async () => {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
  const app = openApp("/sign-in");
  await app.user.click(await screen.findByRole("button", { name: "Continue with Google" }));
  await screen.findByText(/^Google sign-in isn't working right now\./);
});
