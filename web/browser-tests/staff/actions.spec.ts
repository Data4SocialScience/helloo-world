import { test, expect, type Page } from "@playwright/test";
import { connect } from "../fake-services";
import { practice } from "./practice";
import { SIGN_IN_STORAGE_KEY } from "../../src/sign-in/settings";

function button(page: Page, name: string) {
  return page.getByRole("button", { name, exact: true });
}

test.beforeEach(async ({ page, context, baseURL }) => {
  await connect(context, baseURL ?? "");
  await practice(context);
  await page.goto("/staff/");
  await page.getByLabel("Email address").fill("review@example.invalid");
  await button(page, "Send code").click();
  await page.getByLabel("Email code").fill("123456");
  await button(page, "Sign in").click();
  await expect(page.getByRole("heading", { name: "Card library" })).toBeVisible();
});

test("F07-AC06 AC07 AC11 AC16 AC24 approval, publication and withdrawal are separate", async ({ page }) => {
  const click = async (name: string) => button(page, name).click();
  await click("Amber");
  await click("Approve");
  await expect(button(page, "Approve for version 2")).toBeDisabled();
  await page.getByLabel("Next review date").fill("2099-01-01");
  await page.keyboard.press("Escape");
  await expect(button(page, "Approve")).toBeVisible();
  await click("Approve");
  await page.getByLabel("Next review date").fill("2099-01-01");
  await click("Approve for version 2");
  await expect(page.getByText(/Decision recorded · Approved/)).toBeVisible();
  await expect(page.getByText(/No serving version shown/)).toBeVisible();
  await click("Return to draft");
  await page.getByLabel("Reason", { exact: true }).fill("Practice return");
  await click("Return to draft for version 2");
  await expect(page.getByText(/Decision recorded · Draft/)).toBeVisible();
  await click("Back to list");
  await click("Copper");
  await click("Publish");
  await click("Publish for version 2");
  await expect(page.getByText(/Decision recorded · Published/)).toBeVisible();
  await click("Withdraw");
  await page.getByLabel("Reason", { exact: true }).fill("Practice withdrawal");
  await expect(button(page, "Withdraw for version 2")).toBeDisabled();
  await page.getByLabel("Reason class").selectOption("error");
  await click("Withdraw for version 2");
  await expect(page.getByText(/Decision recorded · Withdrawn/)).toBeVisible();
  await expect(button(page, "Publish")).toHaveCount(0);
});

test("F07-AC05 X01 stale and lost responses require readback without replay", async ({ page }) => {
  let posts = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/transition")) posts++;
  });
  for (const name of ["Cloud", "Coral"]) {
    await button(page, name).click();
    await button(page, "Request changes").click();
    await page.getByLabel("Reason", { exact: true }).fill("Practice");
    await button(page, "Request changes for version 2").click();
    await expect(page.getByText(name === "Cloud" ? /changed while/ : /confirm the result/)).toBeVisible();
    await expect(page.getByText(/Decision recorded/)).toHaveCount(0);
    await button(page, "Check again").click();
    await expect(page.getByText(/Current record loaded/)).toBeVisible();
    await expect(page.locator(".tag").first()).toContainText(name === "Cloud" ? "In review" : "Draft");
    await button(page, "Back to list").click();
  }
  expect(posts).toBe(2);
});

test("F07-AC21 S15 each cause needs its own decision", async ({ page }) => {
  await button(page, "Held").click();
  await button(page, "Cedar").click();
  await button(page, "Clear concern").click();
  await page.getByLabel("Concern to clear").selectOption({ index: 1 });
  await page.getByLabel("Reason", { exact: true }).fill("Practice resolution");
  await button(page, "Clear concern for version 2").click();
  await expect(page.getByText(/1 open concern/)).toBeVisible();
  await expect(button(page, "Approve")).toHaveCount(0);
  await button(page, "Back to list").click();
  await button(page, "All cards").click();
  await button(page, "Slate").click();
  await button(page, "Place hold").click();
  await page.getByLabel("Reason", { exact: true }).fill("Practice hold");
  await button(page, "Place hold for version 2").click();
  await expect(page.getByText(/Held. Approval/)).toBeVisible();
  await expect(button(page, "Withdraw")).toBeVisible();
});

test("F07-S02 S06 A04 restrictions, reused questions, longer variants and older publication", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  for (const name of ["Linen", "Moss", "Violet"]) {
    await button(page, name).click();
    if (name === "Linen") {
      await page.getByLabel("Variant", { exact: true }).selectOption("no_cost");
      await expect(page.getByRole("link", { name: "Statement 7" })).toBeVisible();
      await expect(page.getByText(/Question Practice/)).toBeVisible();
    } else if (name === "Moss") {
      await expect(page.getByText(/Permission for this use/)).toBeVisible();
      await expect(page.getByText(/Rights stop unavailable/)).toBeVisible();
      await expect(button(page, "Approve")).toHaveCount(0);
    } else await expect(page.getByText("[Earlier correction]")).toBeVisible();
    await button(page, "Back to list").click();
  }
  await button(page, "More cards").click();
  await button(page, "Pearl").click();
  await expect(page.getByText(/In use · Version 1/)).toBeVisible();
  await expect(button(page, "Publish")).toHaveCount(0);
  await button(page, "Back to list").click();
  await button(page, "Fern").click();
  await expect(page.getByText("Placeholder — unreviewed")).toBeVisible();
});

test("F07-AC01 same browser parent survives staff logout, Google callback and revoked access", async ({
  page,
  context,
}) => {
  await page.evaluate((key) => {
    localStorage.setItem(key, "parent sentinel");
  }, SIGN_IN_STORAGE_KEY);
  await button(page, "Sign out").click();
  await button(page, "Continue with Google").click();
  await page.getByRole("link", { name: /Use parent-a/ }).click();
  await expect(button(page, "Amber")).toBeVisible();
  expect(page.url()).toMatch(/\/staff\/$/);
  await context.route("**/api/admin/cards/*", (route) =>
    route.fulfill({ status: 403, json: { code: "not_allowed" } }),
  );
  await button(page, "Amber").click();
  await expect(page.getByText("Access unavailable.")).toBeVisible();
  expect(await page.evaluate((key) => localStorage.getItem(key), SIGN_IN_STORAGE_KEY)).toBe(
    "parent sentinel",
  );
});

test("F07-A02 a different predecessor invalidates an open approval before POST", async ({ page }) => {
  let writes = 0;
  page.on("request", (request) => {
    if (request.method() === "POST") writes++;
  });
  await button(page, "More cards").click();
  await button(page, "Quartz").click();
  await button(page, "Approve").click();
  await page.getByLabel("Next review date").fill("2099-01-01");
  await page.getByLabel("Reason class").selectOption("superseded_material");
  await button(page, "Approve for version 2").click();
  await expect(page.getByText(/changed while you were reading/)).toBeVisible();
  await expect(button(page, "Approve for version 2")).toHaveCount(0);
  expect(writes).toBe(0);
});

test("F07-S01 tab resume rechecks revoked staff before revealing the record", async ({ page, context }) => {
  await button(page, "Amber").click();
  await expect(page.getByRole("heading", { name: "Amber · Version 2" })).toBeVisible();
  await context.route("**/api/admin/session", (route) =>
    route.fulfill({ status: 403, json: { code: "not_allowed" } }),
  );
  await page.evaluate(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect(page.getByText("Access unavailable.")).toBeVisible();
  await expect(page.getByText("Population A", { exact: false })).toHaveCount(0);
});

for (const same of [true, false]) {
  test(
    "AX-06 F07-S01 expiry keeps an unsent reason only for the same staff login · " + String(same),
    async ({ page, context }) => {
      await button(page, "Amber").click();
      await button(page, "Request changes").click();
      await page.getByLabel("Reason", { exact: true }).fill("Unsent practice note");
      await context.route("**/api/admin/cards/*", (route) => route.fulfill({ status: 401 }), { times: 1 });
      await button(page, "Request changes for version 2").click();
      await page.getByLabel("Email address").fill(same ? "review@example.invalid" : "other@example.invalid");
      await button(page, "Send code").click();
      await page.getByLabel("Email code").fill("123456");
      await button(page, "Sign in").click();
      await button(page, "Amber").click();
      await expect(button(page, "Request changes for version 2")).toHaveCount(0);
      await button(page, "Request changes").click();
      await expect(page.getByLabel("Reason", { exact: true })).toHaveValue(
        same ? "Unsent practice note" : "",
      );
    },
  );
}
