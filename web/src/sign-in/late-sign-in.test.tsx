// Leaving, while a sign-in is still being checked. Whatever arrives afterwards
// must never sign anyone in: the phone may be in someone else's hands by then.
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { emailOf, FakeServices } from "../test/fake";
import { connect, openApp } from "../test/open-app";
import { FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "./settings";
import { createSignIn, type SignIn } from "./sign-in";

type App = ReturnType<typeof openApp>;

const opened: SignIn[] = [];
afterEach(() => {
  for (const one of opened.splice(0)) {
    one.close();
  }
});

/** Long enough for a late reply to do all it can. */
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 150)));
const stored = () => localStorage.getItem(SIGN_IN_STORAGE_KEY);
const logouts = (fake: FakeServices) =>
  fake.seen.filter(({ operation }) => operation === "POST /logout");

/** Asks for a code and sends it, in whatever sign-in form `within` shows. */
async function sendCode({ user, fake }: App, form: App["tab"], email: string) {
  const field = await form.findByLabelText("Email address");
  await user.clear(field);
  await user.type(field, email);
  await user.click(form.getByRole("button", { name: "Email me a code" }));
  await user.type(await form.findByLabelText("Code from the email"), fake.code);
  await user.click(form.getByRole("button", { name: "Sign in" }));
}

/** The sign-in has ended over an open page, which asks for a new one. */
async function endedOverForm(as?: string) {
  const fake = new FakeServices();
  const email = as === undefined ? fake.addFamily("FAM-A") : fake.gmailFamily(as);
  const app = openApp("/children/new", { fake, as: email });
  await app.user.type(await app.tab.findByLabelText("Nickname"), "Canary");
  await app.user.selectOptions(app.tab.getByLabelText("Birth month"), "3");
  const year = String(new Date().getFullYear() - 8);
  await app.user.selectOptions(app.tab.getByLabelText("Birth year"), year);
  fake.endPasses();
  fake.refuseRenewal = true;
  await app.user.click(app.tab.getByRole("button", { name: "Save" }));
  const prompt = within(await app.tab.findByRole("dialog"));
  fake.refuseRenewal = false;
  return { ...app, email, prompt };
}

/** The same, with a code sent whose answer is still out. */
async function checkingACode() {
  const app = await endedOverForm();
  const arrive = app.fake.hold("POST /verify");
  await sendCode(app, app.prompt, app.email);
  await waitFor(() => {
    expect(app.fake.operations()).toContain("POST /verify");
  });
  return { ...app, arrive };
}

/** The same, with the Google window back from Google and its answer still out. */
async function finishingGoogle() {
  const app = await endedOverForm("parent-a");
  const signInWindow = createSignIn(FAKE_SIGN_IN);
  opened.push(signInWindow);
  const address = (await signInWindow.googleAddress()) ?? "";
  const page = await (await fetch(address)).text();
  const code = new RegExp(`code=([^"&]+)">Use ${app.email}`).exec(page)?.[1] ?? "";
  const arrive = app.fake.hold("POST /token");
  const before = app.fake.operations().filter((one) => one === "POST /token").length;
  const result = signInWindow.finishGoogle({ result: "code", code, returnTo: "/home", inWindow: true });
  await waitFor(() => {
    const now = app.fake.operations().filter((one) => one === "POST /token").length;
    expect(now).toBe(before + 1);
  });
  return { ...app, arrive, result };
}

const leave = (app: Pick<App, "user" | "tab">) =>
  app.user.click(app.tab.getByRole("button", { name: "Leave without saving" }));

describe.each([
  ["an email code", checkingACode],
  ["the Google window", finishingGoogle],
])("leaving while %s is being checked", (_name, begin) => {
  it("the late answer signs nobody in, here or when the app is next opened", async () => {
    const app = await begin();
    await leave(app);
    await app.tab.findByRole("link", { name: "Create account" });
    app.arrive();
    await settle();
    expect(localStorage).toHaveLength(0);
    expect(app.path()).toBe("/");
    expect(app.tab.getByRole("link", { name: "Create account" })).toBeDefined();

    cleanup();
    const next = openApp("/children", { fake: app.fake });
    await next.tab.findByRole("heading", { name: "Sign in or create an account" });
    expect(document.body.textContent).not.toContain("Bee");
  });

  it("another person can sign in at once, and stays the one signed in", async () => {
    const app = await begin();
    const other = app.fake.addFamily("FAM-B");
    await leave(app);
    await app.user.click(await app.tab.findByRole("link", { name: "Sign in" }));
    await sendCode(app, app.tab, other);
    await app.tab.findByText("Rue");
    app.arrive();
    await settle();
    expect(stored()).toContain(other);
    expect(app.tab.getByText("Rue")).toBeDefined();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("leaving in another tab counts too", async () => {
    const app = await begin();
    const second = openApp("/sign-in", { fake: app.fake });
    await second.tab.findByLabelText("Email address");
    // Somebody signs in there and out again, on purpose.
    await sendCode(second, second.tab, app.fake.addFamily("FAM-B"));
    await second.tab.findByText("Rue");
    await second.user.click(second.tab.getByRole("button", { name: "Sign out" }));
    await second.tab.findByRole("link", { name: "Create account" });
    app.arrive();
    await settle();
    expect(localStorage).toHaveLength(0);
    expect(document.body.textContent).not.toContain("Bee");
  });

  it("the sign-in that the service made after all is ended there", async () => {
    const app = await begin();
    await leave(app);
    app.arrive();
    await waitFor(() => {
      expect(logouts(app.fake).at(-1)?.email).toBe(app.email);
    });
    expect(new URL(logouts(app.fake).at(-1)?.url ?? "").searchParams.get("scope")).toBe("local");
  });
});

it("the same parent can sign in again at once after leaving", async () => {
  const app = await checkingACode();
  await leave(app);
  await app.user.click(await app.tab.findByRole("link", { name: "Sign in" }));
  await sendCode(app, app.tab, app.email);
  await app.tab.findByText("Bee");
  app.arrive();
  await settle();
  expect(stored()).toContain(app.email);
  expect(app.tab.getByText("Bee")).toBeDefined();
});

it("without leaving, a slow answer still signs the parent in", async () => {
  const app = await checkingACode();
  app.arrive();
  await waitFor(() => {
    expect(app.tab.queryByRole("dialog")).toBeNull();
  });
  expect(app.tab.getByLabelText<HTMLInputElement>("Nickname").value).toBe("Canary");
  // What the client keeps, and nothing of our own.
  const keys = Object.keys(localStorage);
  expect(keys).toContain(SIGN_IN_STORAGE_KEY);
  expect(keys.filter((key) => !key.startsWith(SIGN_IN_STORAGE_KEY))).toEqual([]);
});

it.each([
  ["choosing a different email", "Use a different email"],
  ["going back", undefined],
])("%s gives up the code that is still being checked", async (_name, button) => {
  const fake = new FakeServices();
  const app = openApp("/", { fake });
  await app.user.click(await app.tab.findByRole("link", { name: "Sign in" }));
  const arrive = fake.hold("POST /verify");
  await sendCode(app, app.tab, fake.addFamily("FAM-A"));
  if (button === undefined) {
    await act(() => app.router.navigate(-1));
  } else {
    await app.user.click(app.tab.getByRole("button", { name: button }));
  }
  arrive();
  await settle();
  expect(stored()).toBeNull();
  expect(document.body.textContent).not.toContain("Bee");
});

describe("signing out here, while all devices are being signed out", () => {
  const UNSURE = /We don't know if your other devices are signed out too/;

  async function interrupted() {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    const app = openApp("/settings", { fake, as });
    await app.user.click(await app.tab.findByRole("button", { name: "Sign out on all devices" }));
    const arrive = fake.hold("POST /logout");
    return { ...app, as, arrive };
  }

  const press = async (app: App) => {
    await app.user.click(await app.tab.findByRole("button", { name: "Sign out everywhere" }));
    await app.tab.findByRole("button", { name: "Signing out…" });
    await app.user.click(app.tab.getByRole("button", { name: "Sign out" }));
  };

  it("clears this phone at once, and says what isn't known", async () => {
    const app = await interrupted();
    await press(app);
    await app.tab.findByText(UNSURE);
    expect(localStorage).toHaveLength(0);
    app.arrive();
    await settle();
    // Asked for once. A second sign-out would end the pass the first one needs.
    expect(logouts(app.fake)).toHaveLength(1);
    expect(app.tab.getByText(UNSURE)).toBeDefined();
  });

  it("the late answer leaves the next person signed in", async () => {
    const app = await interrupted();
    await press(app);
    await app.tab.findByText(UNSURE);
    app.fake.addFamily("FAM-B");
    await sendCode(app, app.tab, emailOf("FAM-B"));
    await app.tab.findByText("Rue");
    app.arrive();
    await settle();
    expect(stored()).toContain(emailOf("FAM-B"));
    expect(app.tab.getByText("Rue")).toBeDefined();
  });

  it("if it fails, this phone's own sign-in is still ended at the service", async () => {
    const app = await interrupted();
    app.fake.plan("POST /logout", { status: 500, headers: {}, body: "{}" });
    await press(app);
    app.arrive();
    await waitFor(() => {
      expect(logouts(app.fake)).toHaveLength(2);
    });
    expect(new URL(logouts(app.fake)[1]?.url ?? "").searchParams.get("scope")).toBe("local");
  });
});

it("a phone whose clock is slow still tells the service", async () => {
  const fake = new FakeServices();
  const as = fake.addFamily("FAM-A");
  const app = openApp("/home", { fake, as });
  await app.tab.findByText("Bee");
  // The pass has run out, and only the service knows.
  const refused = JSON.stringify({ code: 403, error_code: "bad_jwt", msg: "Raw" });
  const headers = { "content-type": "application/json" };
  fake.plan("POST /logout", { status: 403, headers, body: refused });
  await app.user.click(app.tab.getByRole("button", { name: "Sign out" }));
  await waitFor(() => {
    expect(logouts(fake)).toHaveLength(2);
  });
  expect(logouts(fake)[1]?.email).toBe(as);
  expect(localStorage).toHaveLength(0);
});

it("leaving counts where the browser keeps nothing", async () => {
  const fake = new FakeServices();
  vi.spyOn(Storage.prototype, "getItem").mockReturnValue(null);
  vi.spyOn(Storage.prototype, "setItem").mockReturnValue(undefined);
  connect(fake);
  const signIn = createSignIn(FAKE_SIGN_IN);
  opened.push(signIn);
  const arrive = fake.hold("POST /verify");
  const result = signIn.checkCode(fake.addFamily("FAM-A"), fake.code);
  await signIn.signOutHere(true);
  arrive();
  expect(await result).not.toBe("signed_in");
  vi.restoreAllMocks();
});
