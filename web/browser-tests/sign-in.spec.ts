import type { Page } from "@playwright/test";
import { FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "../src/sign-in/settings.ts";
import { emailOf, GMAIL, NAME_CANARY, type FakeServices } from "../src/test/fake.ts";
import { letTabReachLinks } from "./checks";
import { openAs } from "./fake-services";
import { expect, test } from "./test";

const EMAIL = "email-canary@example.test";
const NICKNAME = "Nickname-Canary";
const YEAR = String(new Date().getFullYear() - 8);
const title = (page: Page, name: string) => page.getByRole("heading", { level: 1, name });
const google = (page: Page) => page.getByRole("button", { name: "Continue with Google" });

/** Everything the browser keeps for us, except the sign-in client's own entries. */
function ownStorage(page: Page) {
  return page.evaluate((client) => {
    const entries = (one: Storage) => Object.entries(one) as [string, string][];
    return [...entries(localStorage), ...entries(sessionStorage)]
      .filter(([key]) => !key.startsWith(client))
      .map((entry) => entry.join("="))
      .concat(document.cookie || []);
  }, SIGN_IN_STORAGE_KEY);
}

/** Collects every console line and address, to look for a parent's words in them. */
function listen(page: Page): string[] {
  const heard: string[] = [];
  page.on("console", (line) => heard.push(line.text()));
  page.on("framenavigated", (frame) => heard.push(frame.url()));
  page.on("request", (request) => heard.push(request.url()));
  return heard;
}

async function fillChild(page: Page) {
  await page.getByLabel("Nickname").fill(NICKNAME);
  await page.getByLabel("Birth month").selectOption("3");
  await page.getByLabel("Birth year").selectOption(YEAR);
}

/** A half-filled child form whose sign-in has ended. */
async function endedOverForm(page: Page, fake: FakeServices, email: string) {
  await openAs(page, fake, email, "/children/new");
  await fillChild(page);
  fake.endPasses();
  fake.refuseRenewal = true;
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  fake.refuseRenewal = false;
}

/** Presses Tab until the button or link has focus, then Enter. */
async function pressByKeyboard(page: Page, name: string) {
  const control = page
    .getByRole("button", { name, exact: true })
    .or(page.getByRole("link", { name, exact: true }));
  await control.waitFor();
  await letTabReachLinks(page);
  for (let i = 0; i < 40; i += 1) {
    if (await control.evaluate((one) => one === document.activeElement)) {
      break;
    }
    await page.keyboard.press("Tab");
  }
  await expect(control).toBeFocused();
  await page.keyboard.press("Enter");
}

test("AX-01 the whole sign-up by keyboard alone, leaving nothing of the parent behind", async ({
  page,
  fake,
}) => {
  const heard = listen(page);
  const clean = async () => {
    expect(await ownStorage(page)).toEqual([]);
  };
  const go = (name: string) => pressByKeyboard(page, name);

  await page.goto("/");
  await go("Create account");
  await title(page, "Sign in or create an account").waitFor();
  await page.getByLabel("Email address").focus();
  await page.keyboard.type(EMAIL);
  await page.keyboard.press("Enter");
  await expect(title(page, "Enter your code")).toBeFocused();
  await clean();
  await page.getByLabel("Code from the email").focus();
  await page.keyboard.type(fake.code);
  await page.keyboard.press("Enter");

  await expect(title(page, "Before you start")).toBeFocused();
  await clean();
  await expect(page.getByRole("checkbox")).toHaveCount(3);
  for (const box of await page.getByRole("checkbox").all()) {
    await box.focus();
    await page.keyboard.press("Space");
  }
  await go("Agree and continue");
  await expect(title(page, "Saving your conversations")).toBeFocused();
  await page.getByRole("radio").first().focus();
  await page.keyboard.press("Space");
  await go("Continue");
  await expect(title(page, "Your preferences")).toBeFocused();
  await page.getByRole("button", { name: "Save and continue" }).waitFor();
  await go("Save and continue");
  await expect(title(page, "Add a child")).toBeFocused();
  await page.getByLabel("Nickname").focus();
  await page.keyboard.type(NICKNAME);
  await page.keyboard.press("Tab");
  await page.keyboard.type("March");
  await page.keyboard.press("Tab");
  await page.keyboard.type(YEAR);
  await go("Save and continue");
  await expect(title(page, "You're ready")).toBeFocused();
  await expect(page.getByText(NICKNAME)).toBeVisible();
  await clean();

  // Only the client's own entry holds the email, and nothing holds the child.
  const kept = await page.evaluate(() => JSON.stringify(localStorage));
  expect(kept).toContain(EMAIL);
  expect(kept).not.toContain(NICKNAME);
  expect(await page.evaluate(() => document.body.innerText)).not.toContain(NAME_CANARY);
  expect(heard.join("\n")).not.toMatch(/canary/i);

  // Opening the app again stays signed in; signing out leaves nothing at all.
  await page.reload();
  await expect(page.getByText(NICKNAME)).toBeVisible();
  await go("Sign out");
  await expect(page.getByRole("link", { name: "Create account" })).toBeVisible();
  expect(await page.evaluate(() => localStorage.length + sessionStorage.length)).toBe(0);
});

test("AX-01 Settings, turning saving off and on, and editing a child by keyboard alone", async ({
  page,
  fake,
}) => {
  const email = fake.addFamily("FAM-A");
  await openAs(page, fake, email, "/home");
  await pressByKeyboard(page, "Settings");
  await expect(title(page, "Settings")).toBeFocused();
  await page.getByLabel("Show me check-ins").focus();
  await page.keyboard.press("Space");
  await pressByKeyboard(page, "Save");
  await expect(page.getByText("Saved.")).toBeVisible();
  expect(fake.settingsOf(email)?.checkins_on).toBe(false);

  await pressByKeyboard(page, "Turn saving off");
  await expect(title(page, "Turn saving off?")).toBeFocused();
  await pressByKeyboard(page, "Turn saving off");
  await expect(title(page, "Parvarish is paused")).toBeFocused();
  await pressByKeyboard(page, "Turn saving on");
  await expect(title(page, "Saving your conversations")).toBeFocused();
  await page.getByRole("radio").first().focus();
  await page.keyboard.press("Space");
  await pressByKeyboard(page, "Continue");
  await expect(title(page, "You're ready")).toBeFocused();
  expect(fake.storageOf(email)).toBe(true);

  await pressByKeyboard(page, "See your children");
  await pressByKeyboard(page, "Change Bee's details");
  await expect(title(page, "Change details")).toBeFocused();
  await page.getByLabel("Nickname").focus();
  await page.keyboard.press("End");
  await page.keyboard.type("-Canary");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Bee-Canary")).toBeVisible();
  expect(await ownStorage(page)).toEqual([]);
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain("Bee-Canary");
  expect(page.url()).not.toContain("Canary");
});

test.describe("Google, from the sign-in page", () => {
  test("goes there only when asked, and returns to the page first asked for", async ({
    page,
    fake,
  }) => {
    const email = `parent-a${GMAIL}`;
    await page.goto("/children/new");
    await google(page).waitFor();
    expect(fake.operations()).toEqual([]);
    await google(page).click();

    await expect(page).toHaveTitle("Pretend Google");
    const asked = new URL(page.url()).searchParams;
    expect(asked.get("prompt")).toBe("select_account");
    expect(asked.get("redirect_to")).toBe("http://127.0.0.1:4173/sign-in/google");
    expect(asked.get("code_challenge_method")).toBe("s256");
    const heard = listen(page);
    await page.getByRole("link", { name: email }).click();

    // A new account starts at step 1, whatever page was asked for.
    await expect(title(page, "Before you start")).toBeVisible();
    await expect(page.getByText(email)).toBeVisible();
    expect(await ownStorage(page)).toEqual([]);
    expect(await page.evaluate(() => document.body.innerText)).not.toContain(NAME_CANARY);
    // The one-time code came in the address and must not stay in the history.
    await page.goBack();
    expect(page.url()).not.toContain("code=");
    expect(heard.join("\n")).not.toContain(NAME_CANARY);
  });

  test("a parent who finished signing up lands on the page they asked for", async ({
    page,
    fake,
  }) => {
    fake.gmailFamily("parent-a");
    await page.goto("/children");
    await pressByKeyboard(page, "Continue with Google");
    await page.getByRole("link", { name: `parent-a${GMAIL}` }).click();
    await expect(title(page, "Children")).toBeVisible();
  });

  test("F01-X01 cancelled, failed and an old code each stay calm, with both ways offered", async ({
    page,
  }) => {
    const failed = page.getByText("Google sign-in isn't working right now.");
    for (const [choice, message] of [
      ["Cancel", page.getByText("Google sign-in wasn't finished. Nothing has changed.")],
      ["Fail", failed],
      ["Old code", failed],
    ] as const) {
      await page.goto("/sign-in");
      await google(page).click();
      await page.getByRole("link", { name: choice }).click();
      await expect(message).toBeVisible();
      await expect(google(page)).toBeVisible();
      await expect(page.getByLabel("Email address")).toBeVisible();
      await expect(page.getByText("Raw Google text")).toHaveCount(0);
      expect(new URL(page.url()).search).toBe("");
    }
    // Supabase may refuse a new account that isn't Gmail, so this says it too.
    await expect(failed).toContainText("Gmail");
    await expect(failed).toContainText("email code");
  });

  test("two tabs at once: neither shows an error of its own making, and trying again works", async ({
    page,
    context,
    fake,
  }) => {
    fake.gmailFamily("parent-a");
    const other = await context.newPage();
    for (const tab of [page, other]) {
      await tab.goto("/sign-in");
      await google(tab).click();
      await expect(tab).toHaveTitle("Pretend Google");
    }
    // The second try replaced the first one's one-time secret.
    await page.getByRole("link", { name: `parent-a${GMAIL}` }).click();
    await expect(page.getByText("Google sign-in isn't working right now.")).toBeVisible();
    await expect(page.getByLabel("Email address")).toBeVisible();
    await google(page).click();
    await page.getByRole("link", { name: `parent-a${GMAIL}` }).click();
    await expect(title(page, "You're ready")).toBeVisible();
  });

  test("a Google account that isn't Gmail is signed out at once and told why", async ({ page }) => {
    await page.goto("/sign-in");
    await google(page).click();
    await page.getByRole("link", { name: "fam-a@example.test" }).click();
    await expect(page.getByText("Google sign-in works with Gmail addresses.")).toBeVisible();
    await expect(page.getByLabel("Email address")).toBeVisible();
    expect(await page.evaluate(() => localStorage.length)).toBe(0);
  });
});

test.describe("Google, from the session-expired prompt", () => {
  test("AX-06 opens its own window, and the child form keeps what was typed", async ({
    page,
    fake,
  }) => {
    const email = fake.gmailFamily("parent-a");
    await endedOverForm(page, fake, email);
    const opening = page.waitForEvent("popup");
    await google(page).click();
    const popup = await opening;
    await expect(popup).toHaveTitle("Pretend Google");
    const closing = popup.waitForEvent("close");
    await popup.getByRole("link", { name: email }).click();
    await closing;

    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByLabel("Nickname")).toHaveValue(NICKNAME);
    expect(await ownStorage(page)).toEqual([]);
    await page.getByRole("button", { name: "Save" }).click();
    await expect(page.getByText(NICKNAME)).toBeVisible();
  });

  test("a window closed or cancelled says nothing has changed; a different account clears the form", async ({
    page,
    fake,
  }) => {
    await endedOverForm(page, fake, fake.gmailFamily("parent-a"));
    const message = page.getByText("Google sign-in wasn't finished. Nothing has changed.");

    let opening = page.waitForEvent("popup");
    await google(page).click();
    await (await opening).close();
    await expect(message).toBeVisible();

    opening = page.waitForEvent("popup");
    await google(page).click();
    await expect(message).toHaveCount(0);
    const second = await opening;
    await second.getByRole("link", { name: "Cancel" }).click();
    // It knows that it is the separate window, and closes itself.
    await expect.poll(() => second.isClosed()).toBe(true);
    await expect(message).toBeVisible();
    await expect(page.getByLabel("Nickname")).toHaveValue(NICKNAME);

    opening = page.waitForEvent("popup");
    await google(page).click();
    await (await opening).getByRole("link", { name: `parent-b${GMAIL}` }).click();
    await expect(title(page, "Before you start")).toBeVisible();
    await expect(page.getByLabel("Nickname")).toHaveCount(0);
    // The only try to save was the one that found the sign-in had ended.
    expect(fake.operations().filter((one) => one === "POST /api/children")).toHaveLength(1);
    expect(fake.childrenOf(`parent-b${GMAIL}`)).toEqual([]);
  });

  test("a blocked window points to the email code, and warns before leaving the page", async ({
    page,
    fake,
  }) => {
    await page.addInitScript(() => {
      window.open = () => null;
    });
    await endedOverForm(page, fake, fake.gmailFamily("parent-a"));
    await google(page).click();
    await expect(page.getByText("Your browser stopped the Google window")).toBeVisible();
    await expect(page.getByText("what you've typed here will be lost")).toBeVisible();
    await expect(page.getByLabel("Email address")).toBeVisible();
    await expect(page.getByLabel("Nickname")).toHaveValue(NICKNAME);
    await page.getByRole("button", { name: "Go to Google in this page" }).click();
    await expect(page).toHaveTitle("Pretend Google");
  });
});

/** After leaving, a late answer changes nothing, now or when the app is next opened. */
async function staysOut(page: Page, arrive: () => void) {
  await page.getByRole("button", { name: "Leave without saving" }).click();
  await expect(page.getByRole("link", { name: "Create account" })).toBeVisible();
  // The answer has come once the service is told to end what it made.
  const ended = page.waitForRequest(
    (request) => request.method() === "POST" && request.url().endsWith("/logout?scope=local"),
  );
  arrive();
  await ended;
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
  await page.goto("/children");
  await expect(title(page, "Sign in or create an account")).toBeVisible();
}

test.describe("leaving while a sign-in is still being checked", () => {
  test("an email code: the late answer signs nobody in", async ({ page, fake }) => {
    const email = fake.addFamily("FAM-A");
    await endedOverForm(page, fake, email);
    const arrive = fake.hold("POST /verify");
    await page.getByRole("button", { name: "Email me a code" }).click();
    await page.getByLabel("Code from the email").fill(fake.code);
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect.poll(() => fake.operations()).toContain("POST /verify");
    await staysOut(page, arrive);
  });

  test("the Google window: the late answer signs nobody in", async ({ page, fake }) => {
    const email = fake.gmailFamily("parent-a");
    await endedOverForm(page, fake, email);
    const opening = page.waitForEvent("popup");
    await google(page).click();
    const popup = await opening;
    const renewals = () => fake.operations().filter((one) => one === "POST /token").length;
    const before = renewals();
    const arrive = fake.hold("POST /token");
    await popup.getByRole("link", { name: email }).click();
    await expect.poll(renewals).toBe(before + 1);
    await page.getByRole("button", { name: "Leave without saving" }).click();
    await expect(page.getByRole("link", { name: "Create account" })).toBeVisible();
    arrive();
    // It has nothing left to do, so it closes.
    await expect.poll(() => popup.isClosed()).toBe(true);
    expect(await page.evaluate(() => localStorage.length)).toBe(0);
    await page.goto("/children");
    await expect(title(page, "Sign in or create an account")).toBeVisible();
  });
});

test("Escape does not close the session-expired prompt", async ({ page, fake }) => {
  await endedOverForm(page, fake, fake.addFamily("FAM-A"));
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("three tabs renew in turn without reusing a key, and one sign-out reaches them all", async ({
  page,
  context,
  fake,
}) => {
  await openAs(page, fake, fake.addFamily("FAM-A"), "/children");
  const tabs = [page, await context.newPage(), await context.newPage()];
  for (const tab of tabs) {
    await tab.goto("/children");
    await expect(tab.getByText("Bee")).toBeVisible();
  }
  for (let round = 0; round < 2; round += 1) {
    for (const tab of tabs) {
      fake.endPasses();
      await tab.getByRole("link", { name: /Change|Cancel/ }).click();
      await tab.getByRole("link", { name: "Cancel" }).click();
      await expect(tab.getByText("Bee")).toBeVisible();
    }
  }
  expect(fake.operations().filter((one) => one === "POST /token").length).toBeGreaterThan(5);
  expect(fake.reusedKeys).toBe(0);

  await page.getByRole("button", { name: "Sign out" }).click();
  for (const tab of tabs) {
    await expect(tab.getByRole("link", { name: "Create account" })).toBeVisible();
    await expect(tab.getByText("Bee")).toHaveCount(0);
  }
});

test("a different account in another tab clears this one before drawing anything", async ({
  page,
  context,
  fake,
}) => {
  await openAs(page, fake, fake.addFamily("FAM-A"), "/children/new");
  await fillChild(page);
  fake.addFamily("FAM-B");
  const other = await context.newPage();
  await other.goto("/children");
  await expect(other.getByText("Bee")).toBeVisible();
  // Signing out there would clear this tab by itself, so sign in directly over it.
  await other.evaluate(
    ([key, session, channel]) => {
      localStorage.setItem(key, session);
      const announced: unknown = JSON.parse(session);
      new BroadcastChannel(channel).postMessage({ event: "SIGNED_IN", session: announced });
    },
    [
      SIGN_IN_STORAGE_KEY,
      JSON.stringify(fake.startSession(emailOf("FAM-B"))),
      SIGN_IN_STORAGE_KEY,
    ] as const,
  );
  await expect(title(page, "You're ready")).toBeVisible();
  await expect(page.getByText("Rue")).toBeVisible();
  await expect(page.getByLabel("Nickname")).toHaveCount(0);
  expect(fake.operations()).not.toContain("POST /api/children");
});

test("the content policy blocks a script, picture, style or connection from anywhere else", async ({
  browser,
  baseURL,
}) => {
  // Its own page: the blocked attempts log errors, which every other test forbids.
  const page = await browser.newPage(baseURL === undefined ? {} : { baseURL });
  const left: string[] = [];
  // Chromium also announces a request it then blocks; this sees only real ones.
  await page.route("https://outside.invalid/**", (route) => {
    left.push(route.request().url());
    return route.fulfill({ body: "" });
  });
  await page.goto("/sign-in");
  const blocked = await page.evaluate(async () => {
    const reports: string[] = [];
    document.addEventListener("securitypolicyviolation", (event) => {
      reports.push(event.effectiveDirective);
    });
    const add = (tag: string, values: Record<string, string>) => {
      document.head.append(Object.assign(document.createElement(tag), values));
    };
    add("script", { src: "https://outside.invalid/x.js" });
    add("script", { textContent: "window.injected = true" });
    add("link", { rel: "stylesheet", href: "https://outside.invalid/x.css" });
    new Image().src = "https://outside.invalid/x.png";
    await fetch("https://outside.invalid/x").catch(() => undefined);
    await new Promise((resolve) => setTimeout(resolve, 200));
    return { reports, injected: "injected" in window };
  });
  expect(blocked.injected).toBe(false);
  expect(new Set(blocked.reports.map((one) => one.replace("-elem", "")))).toEqual(
    new Set(["script-src", "style-src", "img-src", "connect-src"]),
  );
  expect(left).toEqual([]);
  // The one other place the page may talk to is the sign-in service.
  expect(FAKE_SIGN_IN.address).not.toBe(baseURL);
  await page.close();
});

test("the hint under a button keeps its distance", async ({ page, fake }) => {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(emailOf("FAM-A"));
  await page.getByRole("button", { name: "Email me a code" }).click();
  const button = await page.getByRole("button", { name: "Sign in" }).boundingBox();
  const hint = await page.getByText("No email yet?").boundingBox();
  expect(fake.operations()).toEqual(["POST /otp"]);
  expect((hint?.y ?? 0) - ((button?.y ?? 0) + (button?.height ?? 0))).toBeGreaterThanOrEqual(12);
});

test("the Google button follows Google's rules: words, colours, outline and logo", async ({
  page,
}) => {
  await page.goto("/sign-in");
  await expect(google(page)).toHaveText("Continue with Google");
  await expect(google(page)).toHaveCSS("background-color", "rgb(255, 255, 255)");
  await expect(google(page)).toHaveCSS("border-top-color", "rgb(116, 119, 117)");
  await expect(google(page)).toHaveCSS("color", "rgb(31, 31, 31)");
  // Google's own file, unaltered: the hash is of the file in its download.
  const logo = await page.evaluate(async () => {
    const image = document.querySelector<HTMLImageElement>("button img");
    const bytes = await (await fetch(image?.src ?? "")).arrayBuffer();
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    return [...digest].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  });
  expect(logo).toBe("2bc2ae8e4c67de66d74bf1deed12cd8f22981270266a487576b671b0b4df361c");
  // As prominent as the email way: the same width and height.
  const sizes = await page
    .getByRole("button", { name: /Continue with Google|Email me a code/ })
    .evaluateAll((all) => all.map((one) => [one.clientWidth, one.getBoundingClientRect().height]));
  expect(sizes[0]).toEqual(sizes[1]);
});
