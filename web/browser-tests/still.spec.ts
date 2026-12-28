// M1 of the task-end review: nothing may move under a parent's finger while a
// page loads. Safari does not hold the view still when content arrives above
// it, so scroll anchoring is off here in every browser.
import type { Locator, Page } from "@playwright/test";
import { openAs } from "./fake-services";
import { expect, test } from "./test";

const title = (page: Page, name: string) => page.getByRole("heading", { level: 1, name });

async function anchoringOff(page: Page) {
  await page.addInitScript(() => {
    document.addEventListener("DOMContentLoaded", () => {
      document.documentElement.style.setProperty("overflow-anchor", "none");
      document.body.style.setProperty("overflow-anchor", "none");
    });
  });
}

/** Every button, link and field of the page itself, with its place on it. */
function controls(page: Page) {
  return page.evaluate(() =>
    [...document.querySelectorAll("main :is(button, a, input, select)")].map((one) => {
      const { top, left } = one.getBoundingClientRect();
      const name = (one.textContent || one.id).trim();
      return `${name} at ${String(Math.round(left))}, ${String(Math.round(top + window.scrollY))}`;
    }),
  );
}

/** Puts the finger down on `target`, lets the reply arrive, and lifts the finger. */
async function pressAcross(page: Page, target: Locator, arrive: () => Promise<void>) {
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  if (!box) {
    throw new Error("nothing to press");
  }
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await arrive();
  await page.mouse.up();
}

for (const [held, shown] of [
  ["GET /api/consent", /^You agreed on/],
  ["GET /api/settings", /^Your time zone/],
] as const) {
  test(`a press on Settings does what was pressed while ${held} arrives`, async ({ page, fake }) => {
    await anchoringOff(page);
    const arrive = fake.hold(held);
    await openAs(page, fake, fake.addFamily("FAM-A"), "/settings");
    await expect.poll(() => fake.operations()).toContain(held);
    const button = page.getByRole("button", { name: "Sign out on all devices" });
    // Signing out never waits for the page.
    await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();
    // A button that is offered must work; or none is offered until the page is whole.
    if (await button.isVisible()) {
      await pressAcross(page, button, async () => {
        arrive();
        await expect(page.getByText(shown).first()).toBeVisible();
      });
    } else {
      arrive();
      await button.click();
    }
    await expect(title(page, "Sign out on all devices?")).toBeVisible();
  });
}

const PAGES = [
  ["Settings", "/settings", "GET /api/consent", "Until"],
  ["Settings, its second part", "/settings", "GET /api/settings", "Until"],
  ["the ready page", "/home", "GET /api/children", "Bee"],
  ["the children list", "/children", "GET /api/children", "Bee"],
] as const;

for (const [name, path, held, last] of PAGES) {
  test(`${name}: no control moves when the reply arrives`, async ({ page, fake }) => {
    await anchoringOff(page);
    const arrive = fake.hold(held);
    await openAs(page, fake, fake.addFamily("FAM-A"), path);
    await expect.poll(() => fake.operations()).toContain(held);
    await expect(page.getByText("One moment…").first()).toBeVisible();
    const before = await controls(page);
    arrive();
    await expect(page.getByLabel(last).or(page.getByText(last, { exact: true })).first()).toBeVisible();
    expect(await controls(page)).toEqual(expect.arrayContaining(before));
  });

  test(`${name}: no control moves when a second try arrives`, async ({ page, fake }) => {
    await anchoringOff(page);
    fake.plan(held, { status: 500, headers: { "content-type": "application/json" }, body: "{}" });
    await openAs(page, fake, fake.addFamily("FAM-A"), path);
    await page.getByText("We couldn't load this").waitFor();
    const arrive = fake.hold(held);
    const asked = fake.operations().length;
    await page.getByRole("button", { name: "Try again" }).click();
    await expect.poll(() => fake.operations().slice(asked)).toContain(held);
    await expect(page.getByText("One moment…").first()).toBeVisible();
    const before = await controls(page);
    arrive();
    await expect(page.getByLabel(last).or(page.getByText(last, { exact: true })).first()).toBeVisible();
    expect(await controls(page)).toEqual(expect.arrayContaining(before));
  });
}

test("Settings: nothing below the form moves when a save is answered", async ({ page, fake }) => {
  await anchoringOff(page);
  await openAs(page, fake, fake.addFamily("FAM-A"), "/settings");
  await page.getByLabel("Until").fill("18:15");
  const arrive = fake.hold("PUT /api/settings");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("button", { name: "Saving…" })).toBeVisible();
  const place = async () => {
    const all = await controls(page);
    return all.filter((one) => one.startsWith("Sign out on") || one.startsWith("Back"));
  };
  const before = await place();
  expect(before).toHaveLength(3);
  arrive();
  await expect(page.getByText("Saved.", { exact: true })).toBeVisible();
  expect(await place()).toEqual(before);
});

test("the code step: nothing moves when a new code can be asked for", async ({ page }) => {
  await page.clock.install();
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill("fam-a@example.test");
  await page.getByRole("button", { name: "Email me a code" }).click();
  const other = page.getByRole("button", { name: "Use a different email" });
  await expect(other).toBeVisible();
  const before = await other.boundingBox();
  await page.clock.fastForward(61_000);
  await expect(page.getByRole("button", { name: "Send a new code" })).toBeVisible();
  expect(await other.boundingBox()).toEqual(before);
});
