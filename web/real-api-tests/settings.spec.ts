import { changeApi, expect, press, test, title } from "./real-api";

const CHANGED = "This was changed somewhere else.";

test("F06-A12 settings are saved, and stay after opening the page again", async ({
  page,
  real,
}) => {
  await real.signedUp(page, "/settings");
  await page.getByLabel("Country (optional)").selectOption({ label: "New Zealand" });
  await page.getByLabel("Until").fill("18:15");
  await press(page, "Save");
  await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
  // A test value: New Zealand counts as having verified contacts (D01).
  await expect(page.getByText("We don't have verified contacts")).toHaveCount(0);
  const saved = await real.settings();
  expect(saved).toMatchObject({ country: "NZ", prompt_hours: { start: "09:00", end: "18:15" } });

  // Again without reading: the page must send the version the server gave it.
  await page.getByRole("checkbox", { name: "Show me check-ins" }).uncheck();
  await press(page, "Save");
  await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
  expect((await real.settings()).version).toBe(saved.version + 1);

  await page.reload();
  await expect(page.getByLabel("Country (optional)")).toHaveValue("NZ");
  await expect(page.getByLabel("Until")).toHaveValue("18:15");
  await expect(page.getByRole("checkbox", { name: "Show me check-ins" })).not.toBeChecked();
  await expect(page.getByText("You agreed on").first()).toBeVisible();
});

test("settings changed on another device are shown, never overwritten", async ({ page, real }) => {
  await real.signedUp(page, "/settings");
  await page.getByLabel("Until").fill("18:15");
  await real.changeSettings({ country: "IE" });
  await press(page, "Save");
  await expect(page.getByText(CHANGED)).toBeVisible();
  await expect(page.getByLabel("Country (optional)")).toHaveValue("IE");
  expect(real.answers).toContain("PUT /api/settings 409");
  expect((await real.settings()).prompt_hours.end).toBe("20:00");
});

test.describe("on a phone in India", () => {
  test.use({ timezoneId: "Asia/Kolkata" });
  // Browsers still use the old name; the database must know whichever they send.
  const INDIA = /^Asia\/(Kolkata|Calcutta)$/;

  test("the time zone is the phone's, and can be set to it again later", async ({ page, real }) => {
    await real.signedUp(page, "/settings");
    expect((await real.settings()).time_zone).toMatch(INDIA);
    await expect(page.getByLabel("Until")).toBeVisible();
    await expect(page.getByText("This device's time zone is")).toHaveCount(0);

    await real.changeSettings({ time_zone: "America/New_York" });
    await page.reload();
    await expect(page.getByText("Your time zone: America/New York")).toBeVisible();
    await page.getByRole("button", { name: /^Use Asia/ }).click();
    await press(page, "Save");
    await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
    expect((await real.settings()).time_zone).toMatch(INDIA);
  });
});

test("F06-S02 saving off: the app pauses, and children can be corrected but not added", async ({
  page,
  real,
}) => {
  await real.signedUp(page, "/settings", [["Bee", 8]]);
  await press(page, "Turn saving off");
  await expect(title(page, "Turn saving off?")).toBeVisible();
  for (const line of (await real.consent()).storage_wording.off) {
    await expect(page.getByText(line, { exact: true })).toBeVisible();
  }
  await press(page, "Turn saving off");
  await expect(title(page, "Parvarish is paused")).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: false, version: 2 });

  await page.getByRole("link", { name: "See your children" }).click();
  await page.getByRole("link", { name: "Change Bee's details" }).click();
  await page.getByLabel("Nickname").fill("Bea");
  await press(page, "Save");
  await expect(page.getByText("Bea", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Add a child" })).toHaveCount(0);

  const birth_year = new Date().getFullYear() - 8;
  const another = { id: crypto.randomUUID(), alias: "Kit", birth_year, birth_month: 1 };
  expect(await real.send("POST", "/api/children", another)).toMatchObject({
    status: 403,
    body: { reason: "storage_off" },
  });
  expect((await real.children()).map(({ alias }) => alias)).toEqual(["Bea"]);
});

test("saving can be turned off while changed wording waits, but not on again", async ({
  page,
  context,
  baseURL,
  real,
}) => {
  await real.signedUp(page, "/home");
  await expect(title(page, "You're ready")).toBeVisible();
  await changeApi(context, baseURL ?? "", "8002");
  await page.reload();
  await expect(title(page, "Before you start")).toBeVisible();
  await expect(page.getByText("Some wording has changed since you agreed.")).toBeVisible();
  // Only the changed item is asked again.
  await expect(page.getByRole("checkbox")).toHaveCount(1);
  await press(page, "I don't agree");
  await expect(page.getByText("You can also turn saving off in Settings.")).toBeVisible();
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByText("The wording has changed since.")).toBeVisible();
  await press(page, "Turn saving off");
  await expect(title(page, "Turn saving off?")).toBeVisible();
  await press(page, "Turn saving off");
  await expect(title(page, "Parvarish is paused")).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: false, version: 2 });
  expect(real.answers).not.toContain("POST /api/consent/items 200");

  await page.getByRole("link", { name: "Turn saving on" }).click();
  await expect(title(page, "Before you start")).toBeVisible();
  await page.getByRole("checkbox").check();
  await press(page, "Agree and continue");
  await expect(title(page, "Saving your conversations")).toBeVisible();
  await page.getByRole("radio", { name: "Save my conversations" }).check();
  await press(page, "Continue");
  await expect(title(page, "You're ready")).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: true, version: 3 });
});

test("signing out on all devices ends here too", async ({ page, real }) => {
  await real.signedUp(page, "/settings");
  await press(page, "Sign out on all devices");
  await press(page, "Sign out everywhere");
  await expect(page.getByRole("link", { name: "Create account" })).toBeVisible();
  // Every device, not only this one: the page alone would look the same.
  const told = real.fake.seen.filter(({ operation }) => operation === "POST /logout");
  expect(told.map(({ url }) => new URL(url).searchParams.get("scope"))).toEqual(["global"]);
  await page.goto("/settings");
  await expect(title(page, "Sign in or create an account")).toBeVisible();
});
