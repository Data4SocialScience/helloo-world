import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { connect } from "../fake-services";
import { examples, reviewer, uuid } from "./examples";
import type { Schema } from "../../src/staff/policy";

const button = (page: Page, name: string) => page.getByRole("button", { name, exact: true });
async function login(page: Page) {
  await page.getByLabel("Email address").fill("author@example.invalid");
  await button(page, "Send code").click();
  await page.getByLabel("Email code").fill("123456");
  await button(page, "Sign in").click();
}
function draft() {
  const card = examples()[0];
  if (!card) throw Error();
  card.summary.state = "draft";
  card.summary.synthetic = true;
  card.actions = ["edit", "stop_card_rights"];
  card.fields.conditions = [];
  card.fields.claims = [];
  card.fields.variants = [];
  card.fields.incompatible_cards = [];
  return card;
}
test.beforeEach(async ({ page, context, baseURL }) => {
  await connect(context, baseURL ?? "");
  const card = draft();
  await page.route("**/api/admin/**", (route) => {
    const path = new URL(route.request().url()).pathname.split("/").at(-1);
    if (path === "session") return route.fulfill({ json: reviewer });
    if (path === card.summary.version_id) return route.fulfill({ json: card });
    return route.fulfill({ json: { items: path === "cards" ? [card.summary] : [], next_cursor: null } });
  });
  await page.goto("/staff/");
  await login(page);
  await button(page, "New card").waitFor();
});
async function edit(page: Page) {
  await button(page, "Amber").click();
  await button(page, "Edit draft").click();
  return page.getByLabel("Working title");
}
test("F07-S03 AC03 lost creation uses one receipt and no second create", async ({ page }) => {
  const card = draft();
  let id = "",
    writes = 0;
  await page.route("**/api/admin/cards", async (route) => {
    const body = route.request().postDataJSON() as Schema["CardStart"];
    id = body.request_id;
    writes++;
    expect(body.synthetic).toBe(true);
    await route.abort();
  });
  await page.route("**/api/admin/creations/*", (route) => {
    expect(route.request().url()).toContain(id);
    return route.fulfill({
      json: {
        request_id: id,
        resource: "card",
        version_id: card.summary.version_id,
        created_at: card.saved_at,
      },
    });
  });
  await button(page, "New card").click();
  await page.getByLabel("Card title").fill("Amber");
  await page.getByLabel("Content class").selectOption("3");
  await page.getByLabel("Minimum age").fill("60");
  await page.getByLabel("Maximum age").fill("191");
  await page.getByLabel("Permanent placeholder").selectOption("no");
  await expect(button(page, "Create draft")).toBeDisabled();
  await page.getByLabel(/Permanently mark/).check();
  await button(page, "Create draft").click();
  await button(page, "Check creation receipt").click();
  await expect(button(page, "Edit draft")).toBeVisible();
  expect(writes).toBe(1);
});
test("F07-S04 AC04 AX-04 serial saves preserve newer typing at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 });
  const title = await edit(page);
  const card = draft();
  let release: () => void = () => {
    throw Error("No pending write");
  };
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  const writes: Schema["CardSave"][] = [];
  await page.route("**/api/admin/cards/*", async (route) => {
    if (route.request().method() !== "PUT") return route.fallback();
    const save = route.request().postDataJSON() as Schema["CardSave"];
    writes.push(save);
    if (writes.length === 1) await pending;
    card.summary.revision++;
    card.fields = save.fields;
    await route.fulfill({ json: card });
  });
  await title.fill("First");
  await button(page, "Save now").click();
  await expect.poll(() => writes.length).toBe(1);
  await title.fill("Second");
  await expect(button(page, "Save now")).toBeDisabled();
  release();
  await expect.poll(() => writes.length, { timeout: 10000 }).toBe(2);
  await expect(title).toHaveValue("Second");
  await expect(button(page, "Return to saved version")).toBeVisible();
  expect(writes.map((w) => w.fields.title)).toEqual(["First", "Second"]);
  expect(writes.map((w) => w.expected.revision)).toEqual([1, 2]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  expect(results.violations.map((v) => v.id)).toEqual([]);
});
for (const status of [409, 503, 401]) {
  test("F07-AC04 AX-06 protects unsaved text after " + String(status), async ({ page }) => {
    const title = await edit(page);
    const card = draft();
    card.fields.title = "Other writer";
    card.summary.revision++;
    const writes: Schema["CardSave"][] = [];
    await page.route("**/api/admin/cards/*", async (route) => {
      if (route.request().method() === "GET") return route.fulfill({ json: card });
      const data = route.request().postDataJSON() as Schema["CardSave"];
      writes.push(data);
      if (writes.length === 1) return route.fulfill({ status, json: { code: "stale_version" } });
      card.fields = data.fields;
      card.summary.revision++;
      await route.fulfill({ json: card });
    });
    await title.fill("My wording");
    await button(page, "Save now").click();
    if (status === 401) await login(page);
    if (status === 503) await button(page, "Check saved version").click();
    await expect(page.getByText("Other writer", { exact: false }).first()).toBeVisible();
    await page.getByLabel("Reapply my title").check();
    await button(page, "Review selected edits").click();
    await expect(title).toHaveValue("My wording");
    expect(writes.length).toBe(1);
    await button(page, "Save now").click();
    await expect(button(page, "Return to saved version")).toBeVisible();
    expect(writes.map((w) => w.expected.revision)).toEqual([1, 2]);
  });
}
test("F07-AC13 read all access pages before changing a disabled exception", async ({ page }) => {
  let sent: Schema["AccessChange"] | undefined;
  await page.route("**/api/admin/draft-access*", async (route) => {
    if (route.request().method() === "POST") {
      sent = route.request().postDataJSON() as Schema["AccessChange"];
      return route.fulfill({ status: 409, json: { code: "stale_version" } });
    }
    const next = route.request().url().includes("cursor");
    await route.fulfill({
      json: {
        items: [
          next
            ? { target: { scope: "question", version_id: uuid(78) }, enabled: false, sequence: 8 }
            : { target: { scope: "global" }, enabled: true, sequence: 5 },
        ],
        next_cursor: next ? null : "more",
      },
    });
  });
  await button(page, "Internal draft tests").click();
  await page.getByLabel("Scope").selectOption("question");
  await page.getByLabel("Exact version ID").fill(uuid(78));
  await page.getByLabel("Reason for changing access").fill("Practice");
  await button(page, "Review setting change").click();
  await button(page, "Confirm setting").click();
  await expect(page.getByText(/saved record changed/)).toBeVisible();
  expect(sent).toEqual({
    target: { scope: "question", version_id: uuid(78) },
    enabled: true,
    expected_sequence: 8,
    reason: "Practice",
  });
});
test("F07-AC17 planned import never sends a request", async ({ page }) => {
  const imports: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("/admin/imports")) imports.push(r.url());
  });
  await button(page, "Import drafts").click();
  await expect(page.getByText(/Import isn’t available yet/)).toBeVisible();
  await expect(page.locator('input[type="file"]')).toBeDisabled();
  expect(imports).toEqual([]);
});

test("F07-AC21 rights stop reports uncertainty and reads without repeating the stop", async ({ page }) => {
  const card = draft();
  let sends = 0;
  await button(page, "Amber").click();
  await page.route("**/api/admin/cards/*/rights-stops", async (route) => {
    expect(route.request().postDataJSON()).toEqual({ reason: "Practice rights concern" });
    sends++;
    card.summary.held = true;
    await route.abort();
  });
  await page.route("**/api/admin/cards/*", (route) => route.fulfill({ json: card }));
  await button(page, "Stop this entire card").click();
  await expect(button(page, "Confirm immediate rights stop")).toBeDisabled();
  await page.getByLabel("Rights concern reason").fill("Practice rights concern");
  await button(page, "Confirm immediate rights stop").click();
  await expect(page.getByText(/Use may continue. Alert the authorised operator/)).toBeVisible();
  await button(page, "Check restrictions").click();
  await expect(page.getByText(/Verify restrictions/)).toBeVisible();
  expect(sends).toBe(1);
});

test("F07-S14 shared template edit pins the revision and submits only the saved text", async ({ page }) => {
  const item = draft().questions[0];
  if (!item) throw Error();
  const id = item.summary.version_id;
  Object.assign(item.summary, { kind: "template", state: "draft", key: "practice", synthetic: true });
  item.fields = { key: "practice", category: "clinical", wording: "[Practice]" };
  item.actions = ["edit", "submit"];
  item.dependent_versions = [];
  await page.route("**/api/admin/assets?*", (route) =>
    route.fulfill({ json: { items: [item.summary], next_cursor: null } }),
  );
  await page.route("**/api/admin/assets/" + id, async (route) => {
    if (route.request().method() === "PUT") {
      const body = route.request().postDataJSON() as Schema["ReviewSave"];
      expect(body.expected.version_id).toBe(id);
      expect(body.expected.revision).toBe(item.summary.revision);
      item.fields = body.fields;
      item.summary.revision++;
    }
    await route.fulfill({ json: item });
  });
  await page.route("**/api/admin/assets/" + id + "/transition", async (route) => {
    const body = route.request().postDataJSON() as Schema["ReviewMove"];
    expect(body.action).toBe("submit");
    expect(body.expected.revision).toBe(item.summary.revision);
    expect(item.fields.wording).toBe("[Revised practice]");
    item.summary.state = "in_review";
    item.summary.revision++;
    item.actions = [];
    await route.fulfill({ json: item });
  });
  await button(page, "Shared material").click();
  await page.getByRole("button", { name: /practice · Version/ }).click();
  await button(page, "Edit draft").click();
  await page.getByLabel("wording", { exact: true }).fill("[Revised practice]");
  await button(page, "Save now").click();
  await button(page, "Return to saved version").click();
  await button(page, "Submit for review").click();
  await button(page, "Confirm submit for review").click();
  await expect(page.getByText("Recorded · in review", { exact: true })).toBeVisible();
});

test("F07-AC01 AC04 a different staff ID cannot recover an expired draft", async ({ page }) => {
  const title = await edit(page);
  await title.fill("Private unsaved fixture");
  await page.route("**/api/admin/cards/*", (route) => route.fulfill({ status: 401 }), { times: 1 });
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({ json: { ...reviewer, staff_id: uuid(991) } }),
  );
  await button(page, "Save now").click();
  await login(page);
  await button(page, "New card").waitFor();
  await expect(page.getByText("Private unsaved fixture")).toHaveCount(0);
  await expect(await edit(page)).toHaveValue("Amber");
});
