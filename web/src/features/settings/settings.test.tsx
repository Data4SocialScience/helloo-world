import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SIGN_IN_STORAGE_KEY } from "../../sign-in/settings";
import { FakeServices, type FamilyName } from "../../test/fake";
import { openApp } from "../../test/open-app";

const heading = (name: string) => screen.findByRole("heading", { level: 1, name });
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>("button", { name });
const section = async (name: string) => within(await screen.findByRole("region", { name }));
const DEVICE_ZONE = Intl.DateTimeFormat().resolvedOptions().timeZone;
const OTHER_ZONE = DEVICE_ZONE === "Pacific/Auckland" ? "Asia/Karachi" : "Pacific/Auckland";

function openSettings(family: FamilyName = "FAM-A", address = "/settings") {
  const fake = new FakeServices();
  const as = fake.addFamily(family);
  return { ...openApp(address, { fake, as }), as };
}

const answer = (status: number, body: object, type = "application/json") => ({
  status,
  headers: { "content-type": type },
  body: JSON.stringify(body),
});

describe("reaching Settings (F01-S09)", () => {
  it.each([
    ["You're ready", "FAM-A", "/home"],
    ["Children", "FAM-A", "/children"],
    ["Parvarish is paused", "FAM-D", "/paused"],
  ] as const)("from %s", async (title, family, address) => {
    const { user } = openSettings(family, address);
    await heading(title);
    await user.click(await screen.findByRole("link", { name: "Settings" }));
    await heading("Settings");
  });

  it("F01 section 4: a parent who has never agreed is asked to agree first", async () => {
    const fake = new FakeServices();
    openApp("/settings", { fake, as: fake.addFamily("FAM-A", "consent") });
    await heading("Before you start");
  });
});

describe("F06-S01 what Settings shows", () => {
  it("lists what the parent agreed to and when, saving and for how long", async () => {
    openSettings();
    const agreed = await section("What you agreed to");
    expect(await agreed.findAllByText(/5 January 2026/)).toHaveLength(3);
    expect(agreed.getByText(/PROVIDER_NOTICE/)).toBeDefined();
    const saving = await section("Saving");
    expect(saving.getByText("Saving is on")).toBeDefined();
    expect(saving.getByText("12 months")).toBeDefined();
  });

  it("shows check-ins, hours, country and time zone as they are", async () => {
    openSettings();
    expect((await screen.findByLabelText<HTMLInputElement>(/check-ins/i)).checked).toBe(true);
    expect(screen.getByLabelText<HTMLInputElement>("From").value).toBe("09:00");
    expect(screen.getByLabelText<HTMLInputElement>("Until").value).toBe("20:00");
    expect(screen.getByLabelText<HTMLSelectElement>(/^Country/).value).toBe("");
    expect(screen.getByText(/Asia\/Karachi/)).toBeDefined();
  });

  it("says that the account can't be deleted yet, and offers no button for it", async () => {
    openSettings();
    const account = await section("Delete account");
    expect(account.getByText(/isn't available in this test version/)).toBeDefined();
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
  });

  it("F06-S01 a load that fails can be tried again", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.plan("GET /api/settings", "down");
    const { user } = openApp("/settings", { fake, as });
    await screen.findByText("We couldn't load this. Please try again.");
    await user.click(button("Try again"));
    await screen.findByLabelText("Until");
  });
});

describe("changing check-ins, hours, country and time zone (F06-A12)", () => {
  it("saves, says Saved only then, and can save again", async () => {
    const { user, fake, as } = openSettings();
    await user.click(await screen.findByLabelText(/check-ins/i));
    expect(screen.queryByText("Saved.")).toBeNull();
    await user.click(button("Save"));
    await screen.findByText("Saved.");
    expect(fake.settingsOf(as)).toMatchObject({ checkins_on: false, country: null, version: 2 });

    await user.selectOptions(screen.getByLabelText(/^Country/), "GB");
    expect(screen.queryByText("Saved.")).toBeNull();
    await user.click(button("Save"));
    await screen.findByText("We don't have verified contacts for United Kingdom yet.");
    expect(fake.settingsOf(as)).toMatchObject({ checkins_on: false, country: "GB", version: 3 });
  });

  it("SR-04 a failed save says so, keeps the change on screen, and never says Saved", async () => {
    const { user, fake, as } = openSettings();
    await user.click(await screen.findByLabelText(/check-ins/i));
    fake.plan("PUT /api/settings", "down");
    await user.click(button("Save"));
    await screen.findByText("Not saved. Try again.");
    expect(screen.queryByText("Saved.")).toBeNull();
    expect(screen.getByLabelText<HTMLInputElement>(/check-ins/i).checked).toBe(false);
    expect(fake.settingsOf(as)?.checkins_on).toBe(true);
  });

  it("an answer lost after the server saved: the retry says Saved, and blames nobody", async () => {
    const { user, fake, as } = openSettings();
    await user.click(await screen.findByLabelText(/check-ins/i));
    fake.plan("PUT /api/settings", "lost");
    await user.click(button("Save"));
    await screen.findByText("Not saved. Try again.");
    await user.click(button("Save"));
    await screen.findByText("Saved.");
    expect(screen.queryByText(/changed somewhere else/)).toBeNull();
    expect(fake.settingsOf(as)).toMatchObject({ checkins_on: false, version: 2 });
    // And the next change starts from there.
    await user.click(screen.getByLabelText(/check-ins/i));
    await user.click(button("Save"));
    await screen.findByText("Saved.");
    expect(fake.settingsOf(as)).toMatchObject({ checkins_on: true, version: 3 });
  });

  it("changed in another tab: shows the current values and asks again", async () => {
    const { user, fake, tab } = openSettings();
    await tab.findByLabelText("Until");
    const other = openApp("/settings", { fake });
    await other.user.selectOptions(await other.tab.findByLabelText(/^Country/), "PK");
    await other.user.click(other.tab.getByRole("button", { name: "Save" }));
    await other.tab.findByText("Saved.");
    await user.click(tab.getByLabelText(/check-ins/i));
    await user.click(tab.getByRole("button", { name: "Save" }));
    await tab.findByText(/changed somewhere else/);
    expect(tab.getByLabelText<HTMLSelectElement>(/^Country/).value).toBe("PK");
    expect(tab.getByLabelText<HTMLInputElement>(/check-ins/i).checked).toBe(true);
    await user.click(tab.getByLabelText(/check-ins/i));
    await user.click(tab.getByRole("button", { name: "Save" }));
    await tab.findByText("Saved.");
  });

  it("offers this device's time zone when it differs, with no free text", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.setTimeZone(as, OTHER_ZONE);
    const { user } = openApp("/settings", { fake, as });
    await user.click(await screen.findByRole("button", { name: `Use ${DEVICE_ZONE}` }));
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(fake.settingsOf(as)?.time_zone).toBe(OTHER_ZONE);
    await user.click(button("Save"));
    await screen.findByText("Saved.");
    expect(fake.settingsOf(as)?.time_zone).toBe(DEVICE_ZONE);
    expect(screen.queryByRole("button", { name: /^Use / })).toBeNull();
  });

  it("offers nothing when the time zones are the same", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.setTimeZone(as, DEVICE_ZONE);
    openApp("/settings", { fake, as });
    await screen.findByLabelText("Until");
    expect(screen.queryByRole("button", { name: /^Use / })).toBeNull();
  });

  it("goes back to the saved time zone when the server doesn't know this one", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.setTimeZone(as, OTHER_ZONE);
    const { user } = openApp("/settings", { fake, as });
    await user.click(await screen.findByRole("button", { name: `Use ${DEVICE_ZONE}` }));
    fake.plan(
      "PUT /api/settings",
      answer(400, { code: "invalid_input", message: "x", reason: "time_zone_unknown" }),
    );
    await user.click(button("Save"));
    await screen.findByText("Not saved. We don't know that time zone, so it stays as it was.");
    expect(screen.getByText(new RegExp(`Your time zone: ${OTHER_ZONE}`))).toBeDefined();
  });

  it("AX-06 keeps a change through the session-expired prompt", async () => {
    const { user, fake, as } = openSettings();
    await user.selectOptions(await screen.findByLabelText(/^Country/), "PK");
    fake.endPasses();
    fake.refuseRenewal = true;
    await user.click(button("Save"));
    const prompt = within(await screen.findByRole("dialog"));
    fake.refuseRenewal = false;
    await user.click(prompt.getByRole("button", { name: "Email me a code" }));
    await user.type(await prompt.findByLabelText("Code from the email"), fake.code);
    await user.click(prompt.getByRole("button", { name: "Sign in" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(screen.getByLabelText<HTMLSelectElement>(/^Country/).value).toBe("PK");
    await user.click(button("Save"));
    await screen.findByText("Saved.");
    expect(fake.settingsOf(as)?.country).toBe("PK");
  });
});

describe("F06-S02 turning saving off", () => {
  async function askToTurnOff(app: ReturnType<typeof openSettings>) {
    await app.user.click(await screen.findByRole("button", { name: "Turn saving off" }));
    await heading("Turn saving off?");
  }

  it("confirms first, in the same words as the saving step", async () => {
    const signUp = new FakeServices();
    openApp("/", { fake: signUp, as: signUp.addFamily("FAM-E", "storage") });
    const off = await screen.findByRole("radio", { name: "Don't save" });
    const details = document.getElementById(off.getAttribute("aria-describedby") ?? "");
    const words = [...(details?.querySelectorAll("li") ?? [])].map((one) => one.textContent);
    expect(words.length).toBeGreaterThan(1);

    const app = openSettings();
    await app.user.click(await app.tab.findByRole("button", { name: "Turn saving off" }));
    await app.tab.findByRole("heading", { level: 1, name: "Turn saving off?" });
    const items = [...app.container.querySelectorAll("main li")].map((one) => one.textContent);
    expect(items).toEqual(words);
    expect(app.container.textContent).not.toMatch(/nothing is kept|anonymous/i);
    expect(app.fake.operations()).not.toContain("PUT /api/consent/storage");
  });

  it("says that nothing is deleted, and that deleting what is saved isn't available yet", async () => {
    const app = openSettings();
    await askToTurnOff(app);
    expect(screen.getByText("Nothing is deleted unless you delete it.")).toBeDefined();
    const saved = await section("Delete what's already saved");
    expect(saved.getByText(/isn't available in this test version/)).toBeDefined();
  });

  it("can be left without changing anything", async () => {
    const app = openSettings();
    await askToTurnOff(app);
    await app.user.click(button("Keep saving on"));
    await heading("Settings");
    expect(app.fake.storageOf(app.as)).toBe(true);
  });

  it("then pauses the app", async () => {
    const app = openSettings();
    await askToTurnOff(app);
    await app.user.click(button("Turn saving off"));
    await heading("Parvarish is paused");
    expect(app.fake.storageOf(app.as)).toBe(false);
    expect(app.fake.bodiesOf("PUT /api/consent/storage")).toEqual([
      expect.objectContaining({ storage_on: false, version: 1 }),
    ]);
  });

  it("F06-X01 a failed save leaves saving on, and says so", async () => {
    const app = openSettings();
    await askToTurnOff(app);
    app.fake.plan("PUT /api/consent/storage", "down");
    await app.user.click(button("Turn saving off"));
    await heading("Settings");
    const saving = await section("Saving");
    await saving.findByText("Not changed. Try again.");
    expect(saving.getByText("Saving is on")).toBeDefined();
    expect(app.fake.storageOf(app.as)).toBe(true);
  });

  it("an answer lost after the server saved: shows the truth, not Not changed", async () => {
    const app = openSettings();
    await askToTurnOff(app);
    app.fake.plan("PUT /api/consent/storage", "lost");
    await app.user.click(button("Turn saving off"));
    await heading("Parvarish is paused");
    expect(screen.queryByText("Not changed. Try again.")).toBeNull();
  });

  it("asks again when the words changed while the parent was reading", async () => {
    const app = openSettings();
    await askToTurnOff(app);
    app.fake.changeWording("storage");
    await app.user.click(button("Turn saving off"));
    await screen.findByText("The wording has just changed. Please read it again.");
    await screen.findByText(/changed 1/);
    expect(app.fake.storageOf(app.as)).toBe(true);
    await app.user.click(button("Turn saving off"));
    await heading("Parvarish is paused");
  });
});

describe("Settings stay open", () => {
  it("while saving is off, with the way to turn it on", async () => {
    const { user, fake, as } = openSettings("FAM-D");
    const saving = await section("Saving");
    await saving.findByText("Saving is off, so Parvarish has stopped.");
    await user.click(await screen.findByLabelText(/check-ins/i));
    await user.click(button("Save"));
    await screen.findByText("Saved.");
    expect(fake.settingsOf(as)?.checkins_on).toBe(false);
    await user.click(screen.getByRole("link", { name: "Turn saving on" }));
    await heading("Saving your conversations");
  });

  it("after a wording change, with the first date and a way to read the new words", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.changeWording("not_medical");
    const { user } = openApp("/", { fake, as });
    await heading("Before you start");
    await user.click(await screen.findByRole("link", { name: "Settings" }));
    await heading("Settings");
    const agreed = await section("What you agreed to");
    expect(await agreed.findAllByText(/5 January 2026/)).toHaveLength(3);
    expect(agreed.getAllByText(/wording has changed since/)).toHaveLength(1);
    await user.click(agreed.getByRole("link", { name: "Read the new wording" }));
    await heading("Before you start");
  });

  it("saving can be turned off without agreeing to the new words, but not on again", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.changeWording("not_medical");
    const { user } = openApp("/settings", { fake, as });
    await user.click(await screen.findByRole("button", { name: "Turn saving off" }));
    await heading("Turn saving off?");
    await user.click(button("Turn saving off"));
    await heading("Parvarish is paused");
    expect(fake.storageOf(as)).toBe(false);
    expect(fake.operations()).not.toContain("POST /api/consent/items");

    await user.click(screen.getByRole("link", { name: "Turn saving on" }));
    await heading("Before you start");
    await user.click(await screen.findByRole("checkbox"));
    await user.click(button("Agree and continue"));
    await heading("Saving your conversations");
  });

  it("a parent who does not agree to new words is shown the way to turn saving off", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.changeWording("not_medical");
    const { user } = openApp("/", { fake, as });
    await heading("Before you start");
    await user.click(await screen.findByRole("button", { name: "I don't agree" }));
    await screen.findByText("You can also turn saving off in Settings.");
    await user.click(screen.getByRole("link", { name: "Settings" }));
    await screen.findByRole("button", { name: "Turn saving off" });
  });

  it("after the saving words changed, from the step that asks again", async () => {
    const fake = new FakeServices();
    const as = fake.addFamily("FAM-A");
    fake.changeWording("storage");
    const { user } = openApp("/", { fake, as });
    await heading("Saving your conversations");
    await user.click(await screen.findByRole("link", { name: "Settings" }));
    await heading("Settings");
    await user.click(await screen.findByRole("button", { name: "Turn saving off" }));
    await heading("Turn saving off?");
  });
});

describe("sign out on all devices (decision G)", () => {
  async function ask(app: ReturnType<typeof openSettings>) {
    await app.user.click(await screen.findByRole("button", { name: "Sign out on all devices" }));
    await heading("Sign out on all devices?");
  }

  it("says first that another device may keep working for up to 15 minutes", async () => {
    const app = openSettings();
    await ask(app);
    expect(screen.getByText(/up to 15 minutes/)).toBeDefined();
    expect(app.fake.operations()).not.toContain("POST /logout");
    await app.user.click(button("Stay signed in"));
    await heading("Settings");
  });

  it("ends every sign-in, this one too", async () => {
    const app = openSettings();
    const elsewhere = app.fake.startSession(app.as);
    await ask(app);
    await app.user.click(button("Sign out everywhere"));
    await screen.findByRole("link", { name: "Create account" });
    expect(app.path()).toBe("/");
    expect(localStorage).toHaveLength(0);
    const signOut = app.fake.seen.find(({ operation }) => operation === "POST /logout");
    expect(new URL(signOut?.url ?? "").searchParams.get("scope")).toBe("global");
    // The other device can't renew any more.
    localStorage.setItem(
      SIGN_IN_STORAGE_KEY,
      JSON.stringify({ ...elsewhere, expires_at: Math.floor(Date.now() / 1000) - 1 }),
    );
    const other = openApp("/children", { fake: app.fake });
    await other.tab.findByText("You've been signed out. Please sign in again.");
  });

  it.each([
    ["can't be reached", "down"],
    ["has a fault", answer(500, {})],
    ["is too busy", answer(429, { error_code: "over_request_rate_limit" })],
    // The client alone would take these three for a success.
    ["refuses the pass", answer(401, { error_code: "bad_jwt" })],
    ["is behind a gateway that refuses", answer(403, {}, "text/html")],
    ["isn't found", answer(404, {})],
  ] as const)("when the service %s: says it didn't work and stays signed in", async (_l, planned) => {
    const app = openSettings();
    await ask(app);
    app.fake.plan("POST /logout", planned);
    await app.user.click(button("Sign out everywhere"));
    await screen.findByText(/^That didn't work\./);
    expect(screen.getByText(/still signed in on this device/)).toBeDefined();
    expect(localStorage).toHaveLength(1);
    await app.user.click(button("Stay signed in"));
    await heading("Settings");
    await screen.findByLabelText("Until");
  });

  it("takes this device's other tabs to Welcome", async () => {
    const app = openSettings();
    const second = openApp("/children", { fake: app.fake });
    await second.tab.findByText("Bee");
    await app.user.click(await app.tab.findByRole("button", { name: "Sign out on all devices" }));
    await app.user.click(await app.tab.findByRole("button", { name: "Sign out everywhere" }));
    await second.tab.findByRole("link", { name: "Create account" });
    expect(second.container.textContent).not.toContain("Bee");
  });

  it("signing out on this device only is there too", async () => {
    const app = openSettings();
    await app.user.click(await screen.findByRole("button", { name: "Sign out on this device" }));
    await screen.findByRole("link", { name: "Create account" });
    const signOut = app.fake.seen.find(({ operation }) => operation === "POST /logout");
    expect(new URL(signOut?.url ?? "").searchParams.get("scope")).toBe("local");
  });
});

describe("what is said to be saved is what was saved (SR-04)", () => {
  it("a change made while saving is never called Saved", async () => {
    const { user, fake, as } = openSettings();
    await user.selectOptions(await screen.findByLabelText(/^Country/), "GB");
    const answered = fake.hold("PUT /api/settings");
    await user.click(button("Save"));
    await screen.findByRole("button", { name: "Saving…" });
    await user.click(screen.getByLabelText(/check-ins/i));
    answered();
    await screen.findByText("Saved.");
    const shown = screen.getByLabelText<HTMLInputElement>(/check-ins/i).checked;
    expect(shown).toBe(fake.settingsOf(as)?.checkins_on);
  });

  it("AX-01 pressing Enter in a field keeps the parent in that field", async () => {
    const { user } = openSettings();
    const until = await screen.findByLabelText("Until");
    until.focus();
    await user.keyboard("{Enter}");
    await screen.findByText("Saved.");
    expect(document.activeElement).toBe(until);
  });

  it("AX-05 the place that says Saved is there before the news is", async () => {
    const { user } = openSettings();
    const form = (await screen.findByLabelText("Until")).closest("form");
    const places = within(form as HTMLElement).getAllByRole("status");
    await user.click(button("Save"));
    const news = await screen.findByText("Saved.");
    expect(places.some((one) => one.contains(news))).toBe(true);
  });

  it("Keep saving on can't be pressed once turning it off is on its way", async () => {
    const { user, fake, as } = openSettings();
    await user.click(await screen.findByRole("button", { name: "Turn saving off" }));
    await heading("Turn saving off?");
    const answered = fake.hold("PUT /api/consent/storage");
    await user.click(button("Turn saving off"));
    await user.click(button("Keep saving on"));
    expect(screen.queryByRole("heading", { level: 1, name: "Settings" })).toBeNull();
    answered();
    await heading("Parvarish is paused");
    expect(fake.storageOf(as)).toBe(false);
  });
});

describe("F06-X01 when it is not known whether saving was turned off", () => {
  async function loseTheAnswer(alsoDown: string[]) {
    const app = openSettings();
    await app.user.click(await screen.findByRole("button", { name: "Turn saving off" }));
    await heading("Turn saving off?");
    app.fake.plan("PUT /api/consent/storage", "lost");
    for (const operation of alsoDown) {
      app.fake.plan(operation, "down");
    }
    await app.user.click(button("Turn saving off"));
    await heading("Settings");
    return app;
  }

  it("shows what is true as soon as the server can be asked", async () => {
    await loseTheAnswer(["GET /api/session"]);
    const saving = await section("Saving");
    await saving.findByText("Saving is off, so Parvarish has stopped.");
    expect(screen.queryByText("Not changed. Try again.")).toBeNull();
    expect(screen.queryByText("Saving is on")).toBeNull();
  });

  it("says that it could not be checked, and claims neither", async () => {
    const { user } = await loseTheAnswer(["GET /api/session", "GET /api/consent"]);
    await screen.findByText("We couldn't check whether saving was turned off. Please try again.");
    expect(screen.queryByText("Not changed. Try again.")).toBeNull();
    expect(screen.queryByText("Saving is on")).toBeNull();
    expect(button("Sign out on this device")).toBeDefined();
    await user.click(button("Try again"));
    await screen.findByText("Saving is off, so Parvarish has stopped.");
  });
});

it("signing out stays possible when Settings can't be loaded", async () => {
  const fake = new FakeServices();
  const as = fake.addFamily("FAM-A");
  fake.plan("GET /api/consent", "down");
  const { user } = openApp("/settings", { fake, as });
  await screen.findByText("We couldn't load this. Please try again.");
  await user.click(button("Sign out on all devices"));
  await heading("Sign out on all devices?");
  await user.click(button("Sign out everywhere"));
  await screen.findByRole("link", { name: "Create account" });
  expect(localStorage).toHaveLength(0);
});
