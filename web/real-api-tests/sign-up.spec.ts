import { agreeToAll, choose, expect, press, signInByCode, test, title } from "./real-api";

const SAVING = "Saving your conversations";
// The step after saving. Its own content comes with the settings operations.
const NEXT = "Your preferences";

test("F01-S01 to S03: an email code, the agreements and the saving choice", async ({
  page,
  real,
}) => {
  await signInByCode(page, real.email("parent"));

  // The words on the page are the server's own.
  await expect(title(page, "Before you start")).toBeVisible();
  const before = await real.consent();
  expect(before.items.length).toBeGreaterThan(0);
  await expect(page.getByRole("checkbox")).toHaveCount(before.items.length);
  for (const { text, accepted_at } of before.items) {
    await expect(page.getByRole("checkbox", { name: text })).not.toBeChecked();
    expect(accepted_at).toBeNull();
  }

  await agreeToAll(page);
  await expect(title(page, SAVING)).toBeVisible();
  const agreed = await real.consent();
  expect(agreed.items.every((item) => item.accepted_at !== null)).toBe(true);
  expect(agreed.storage).toEqual({ storage_on: null, version: null, chosen_at: null });
  for (const line of [...agreed.storage_wording.on, ...agreed.storage_wording.off]) {
    await expect(page.getByText(line, { exact: true }).first()).toBeVisible();
  }
  await expect(page.getByText("365 days")).toBeVisible();
  await expect(page.getByRole("radio")).toHaveCount(2);
  for (const radio of await page.getByRole("radio").all()) {
    await expect(radio).not.toBeChecked();
  }

  await choose(page, "Save my conversations");
  await expect(title(page, NEXT)).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: true, version: 1 });

  await page.reload();
  await expect(title(page, NEXT)).toBeVisible();
  expect(real.answers).toEqual(
    expect.arrayContaining([
      "POST /api/account 201",
      "POST /api/consent/items 200",
      "PUT /api/consent/storage 200",
    ]),
  );
});

test("choosing not to save stops the app, and saving can be turned on again", async ({
  page,
  real,
}) => {
  await signInByCode(page, real.email("parent"));
  await agreeToAll(page);
  await choose(page, "Don't save");
  await expect(title(page, "Parvarish is paused")).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: false, version: 1 });
  await page.reload();
  await expect(title(page, "Parvarish is paused")).toBeVisible();

  await page.getByRole("link", { name: "Turn saving on" }).click();
  await choose(page, "Save my conversations");
  await expect(title(page, NEXT)).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: true, version: 2 });
});

test("signing out and in again finds the same account, and someone else gets their own", async ({
  page,
  real,
}) => {
  await signInByCode(page, real.email("first"));
  await expect(title(page, "Before you start")).toBeVisible();
  const first = await real.session();
  await press(page, "Use a different sign-in");
  await expect(title(page, "Sign in or create an account")).toBeVisible();

  await signInByCode(page, real.email("second"));
  await agreeToAll(page);
  await expect(title(page, SAVING)).toBeVisible();
  const second = await real.session();
  expect(second.account_ref).not.toBe(first.account_ref);

  // A new browser, where nobody is signed in yet.
  await page.evaluate(() => {
    localStorage.clear();
  });
  await signInByCode(page, real.email("first"));
  await expect(title(page, "Before you start")).toBeVisible();
  expect(await real.session()).toEqual(first);
});

test("a choice made in another tab is not overwritten", async ({ page, context, real }) => {
  await signInByCode(page, real.email("parent"));
  await agreeToAll(page);
  await expect(title(page, SAVING)).toBeVisible();
  const other = await context.newPage();
  await other.goto("/");
  await expect(title(other, SAVING)).toBeVisible();
  await choose(page, "Save my conversations");
  await expect(title(page, NEXT)).toBeVisible();

  await choose(other, "Don't save");
  await expect(title(other, NEXT)).toBeVisible();
  expect(real.answers).toContain("PUT /api/consent/storage 409");
  expect((await real.consent()).storage).toMatchObject({ storage_on: true, version: 1 });
});

test("wording that changes under an open page is shown and chosen again", async ({
  page,
  context,
  baseURL,
  real,
}) => {
  await signInByCode(page, real.email("parent"));
  await agreeToAll(page);
  await expect(page.getByText("365 days")).toBeVisible();

  // From here the page talks to the API that has the changed wording.
  const ours = `${baseURL ?? ""}/api/**`;
  await context.route(ours, async (route) => {
    const url = new URL(route.request().url());
    url.port = "8001";
    await route.fulfill({ response: await route.fetch({ url: url.toString() }) });
  });
  await choose(page, "Save my conversations");
  await expect(page.getByText("The wording has just changed.")).toBeVisible();
  await expect(page.getByText("30 days")).toBeVisible();
  expect(real.answers).toContain("PUT /api/consent/storage 409");
  expect((await real.consent()).storage.storage_on).toBeNull();
  await choose(page, "Save my conversations");
  await expect(title(page, NEXT)).toBeVisible();

  // And changed again, for a parent who has chosen: they are asked once more.
  await context.unroute(ours);
  await page.reload();
  await expect(title(page, SAVING)).toBeVisible();
  await expect(page.getByText("This wording has changed since you chose.")).toBeVisible();
  await choose(page, "Save my conversations");
  await expect(title(page, NEXT)).toBeVisible();
  expect((await real.consent()).storage).toMatchObject({ storage_on: true, version: 2 });
});
