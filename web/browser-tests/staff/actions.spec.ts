import { test, expect, type Page } from "@playwright/test";
import { connect } from "../fake-services";
import { examples, reviewer } from "./examples";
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
  const flags = page.getByText("Placeholder — unreviewed");
  await expect(flags).toHaveCount(2);
  await expect(flags.first()).toBeVisible();
  await expect(flags.last()).toBeVisible();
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

function barrier() {
  let release!: () => void;
  const promise = new Promise<void>((resolve) => { release = resolve; });
  return { promise, resolve: release };
}
const resume = (page: Page) => page.evaluate(() => { document.dispatchEvent(new Event("visibilitychange")); });
for (const pending of [true, false]) {
  test("F07-X01 repeated access failures preserve decision " + String(pending), async ({ page }) => {
    const gate = barrier();
    let posts = 0;
    await page.route("**/transition", async (route) => {
      posts++;
      if (pending)
        await gate.promise;
      await route.fallback();
    });
    await button(page, pending ? "Amber" : "Coral").click();
    await button(page, "Request changes").click();
    await page.getByLabel("Reason", { exact: true }).fill("Practice");
    const sent = page.waitForRequest("**/transition");
    await button(page, "Request changes for version 2").click();
    await sent;
    if (!pending)
      await expect(button(page, "Check again")).toBeVisible();
    await page.route("**/admin/session", route => route.fulfill({ status: 503 }), { times: 2 });
    await resume(page);
    await expect(button(page, "Retry")).toBeVisible();
    await expect(page.locator(".staff")).toBeHidden();
    gate.resolve();
    await button(page, "Retry").click();
    await expect(button(page, "Retry")).toBeVisible();
    await expect(page.locator(".staff")).toBeHidden();
    await button(page, "Retry").click();
    await expect(page.getByText(pending ? /Decision recorded · Draft/ : /confirm the result/)).toBeVisible();
    expect(posts).toBe(1);
  });
}

test("F07-S01 page hide and cached Back recheck before showing a changed role", async ({ page }) => {
  await button(page, "Amber").click();
  await expect(button(page, "Approve")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })));
  await expect(page.locator(".staff")).toBeHidden();
  await page.route("**/admin/session", route => route.fulfill({ json: { ...reviewer, roles: ["author"] } }));
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })));
  await expect(page.locator("h1")).toHaveText("Amber · Version 2");
  await expect(page.locator(".staff")).toBeVisible();
  await expect(button(page, "Approve")).toHaveCount(0);
  await expect(page.getByText(/clinical reviewer.*class 3/i).first()).toBeVisible();
});

test("F07-S01 suspended access check conceals card until success", async ({ page }) => {
  await button(page, "Amber").click();
  await expect(button(page, "Approve")).toBeVisible();
  const gate = barrier();
  await page.route("**/admin/session", async (route) => { await gate.promise; await route.fallback(); });
  await resume(page);
  expect(await page.locator(".staff").isVisible()).toBe(false);
  gate.resolve();
  await expect(button(page, "Approve")).toBeVisible();
});
for (const change of ["revision", "cycle", "concern", "permission"]) {
  test("F07-A02 no post after a second reader changes " + change, async ({ page }) => {
    const lift = change === "concern";
    const card = examples().find(c => c.summary.title === (lift ? "Cedar" : "Amber"));
    if (!card)
      throw Error();
    await button(page, card.summary.title).click();
    const action = lift ? "Clear concern" : "Request changes";
    await button(page, action).click();
    if (lift)
      await page.getByLabel("Concern to clear").selectOption({ index: 1 });
    await page.getByLabel("Reason", { exact: true }).fill("Practice");
    if (change === "revision")
      card.summary.revision++;
    if (change === "cycle")
      card.approval_cycle = 2;
    if (lift)
      card.holds.shift();
    if (change === "permission")
      card.actions = [];
    let posts = 0;
    page.on("request", r => { if (r.method() === "POST")
      posts++; });
    await page.route("**/admin/cards/*", route => route.fulfill({ json: card }));
    await button(page, action + " for version 2").click();
    await expect(page.getByText(/changed while/)).toBeVisible();
    expect(posts).toBe(0);
  });
}
for (const issue of ["id", "revision", "lost"]) {
  test("F07-X01 uncertain " + issue + " never replays even when unchanged", async ({ page }) => {
    const card = examples()[0];
    if (!card)
      throw Error();
    if (issue === "id") {
      card.summary.version_id = reviewer.staff_id;
      card.summary.revision++;
    }
    let posts = 0;
    await page.route("**/transition", route => { posts++; return issue === "lost" ? route.abort() : route.fulfill({ json: card }); });
    await button(page, "Amber").click();
    await button(page, "Request changes").click();
    await page.getByLabel("Reason", { exact: true }).fill("Practice");
    await button(page, "Request changes for version 2").click();
    await expect(button(page, "Check again")).toBeFocused();
    await button(page, "Check again").click();
    await expect(page.getByText(/Current record loaded/)).toBeVisible();
    expect(posts).toBe(1);
  });
}

test("F07-A02 stale text survives only on its version until cancelled", async ({ page }) => {
  const click = async (name: string) => button(page, name).click();
  const reason = page.getByLabel("Reason", { exact: true });
  await click("Cloud");
  await click("Request changes");
  await reason.fill("Practice");
  await click("Request changes for version 2");
  await expect.soft(button(page, "Check again")).toBeFocused();
  await click("Check again");
  await expect.soft(page.getByText(/record changed/i)).toBeVisible();
  await click("Back to list");
  await click("Amber");
  await click("Request changes");
  await expect(reason).toHaveValue("");
  await click("Back to list");
  await click("Cloud");
  await click("Request changes");
  await expect(reason).toHaveValue("Practice");
  await click("Cancel");
  await click("Request changes");
  await expect(reason).toHaveValue("");
  await reason.fill("Private");
  await click("Sign out");
  await page.getByLabel("Email address").fill("review@example.invalid");
  await click("Send code");
  await page.getByLabel("Email code").fill("123456");
  await click("Sign in");
  await click("Cloud");
  await click("Request changes");
  await expect(reason).toHaveValue("");
});

test("F07-S06 readable changes, question labels and unapproved warning", async ({ page }) => {
  const [card, old] = examples();
  if (!card || !old || !card.questions[0] || !old.fields.claims[0] || !old.fields.claims[1] || !card.fields.claims[1])
    throw Error();
  card.questions[0].summary.state = "draft";
  old.fields.claims[0].wording = "Earlier wording\nsecond line";
  old.fields.claims[1].wording = card.fields.claims[1].wording;
  await page.route("**/admin/cards/*", route => route.fulfill({ json: route.request().url().endsWith(card.summary.version_id) ? card : old }));
  await button(page, "Amber").click();
  await button(page, "Compare versions").click();
  const diff = page.locator("section").filter({ has: page.getByText("What changed", { exact: true }) }).last();
  await expect.soft(diff.getByText("Statement 1 · Changed")).toBeVisible();
  await expect.soft(diff.getByText(/Earlier wording/).first()).toHaveCSS("white-space", "pre-wrap");
  await expect.soft(diff.getByText(/PENDING\] 2/)).toHaveCount(0);
  await expect.soft(page.getByText(/question is not approved/i).first()).toBeVisible();
  await expect.soft(page.getByText(/Example eq|Conditions 1|one ·/).first()).not.toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "[Option A]" })).toBeVisible();
});

test("F07-X05 S02 flagged records and specific restrictions", async ({ page }) => {
  const card = examples()[0];
  if (!card)
    throw Error();
  card.summary.placeholder = true;
  card.summary.synthetic = true;
  await page.route("**/admin/cards/*", r => r.fulfill({ json: card }));
  await button(page, "Amber").click();
  await expect.soft(page.getByText(/Test or placeholder cards cannot be approved/i).first()).toBeVisible();
  await expect.soft(page.locator(".paper").first()).toContainText("Synthetic");
  await button(page, "Request changes").click();
  await expect(page.locator("#Decision .paper")).toContainText("Placeholder");
});

test("F07-S06 rights identify situation and source", async ({ page }) => {
  await button(page, "Moss").click();
  await expect(page.locator(".warn").filter({ hasText: /Permission for this use/ })).toContainText("Situation reference B");
});

test("F07-S09 S15 hold coverage, serving version and family notice", async ({ page }) => {
  await button(page, "Slate").click();
  await button(page, "Place hold").click();
  await expect.soft(page.locator("#Decision")).toContainText(/shared wording|same wording/);
  await page.getByLabel("Reason", { exact: true }).fill("Practice");
  await button(page, "Place hold for version 2").click();
  await expect.soft(page.locator("#Decision")).toContainText(/Versions covered.*1, 2/);
  await button(page, "Withdraw").click();
  await expect(page.locator("#Decision")).toContainText(/will see a notice/);
});

test("F07-S02 S06 held with live predecessor, readable history and no publisher prompt", async ({ page }) => {
  const card = examples().find(c => c.summary.title === "Pearl");
  if (!card)
    throw Error();
  card.summary.held = true;
  const event = examples().find(c => c.summary.title === "Violet")?.history[0];
  if (!event)
    throw Error();
  card.history = [{ ...event, action: "submit" }];
  await page.route("**/admin/session", r => r.fulfill({ json: { ...reviewer, roles: ["clinical_reviewer"] } }));
  await page.route("**/admin/cards/*", r => r.fulfill({ json: card }));
  await page.reload();
  await button(page, "More cards").click();
  await button(page, "Pearl").click();
  await expect.soft(page.getByText(/Held.*Version 1/).first()).toBeVisible();
  await expect.soft(page.getByText(/Publication unavailable/)).toHaveCount(0);
  await expect.soft(page.getByText("Submitted for review")).toBeVisible();
  expect(await page.locator("main").innerText()).not.toMatch(/00000000-0000|T09:00/);
  await page.getByText("Approval details").click();
  await expect(page.getByText(/00000000-0000/).filter({ hasText: /T09:00/ }).first()).toBeVisible();
});

test("F07-AC06 past date cannot be submitted", async ({ page }) => {
  await button(page, "Amber").click();
  await button(page, "Approve").click();
  await page.getByLabel("Next review date").fill("2000-01-01");
  await expect(button(page, "Approve for version 2")).toBeDisabled();
});

test("F07-S01 a role change during the final read stops an unsent decision", async ({ page }) => {
  await button(page, "Amber").click();
  await button(page, "Request changes").click();
  await page.getByLabel("Reason", { exact: true }).fill("Practice");
  const gate = barrier();
  const read = page.waitForRequest("**/admin/cards/*");
  await page.route("**/admin/cards/*", async (r) => { await gate.promise; await r.fallback(); });
  let posts = 0;
  page.on("request", r => { if (r.method() === "POST")
    posts++; });
  await button(page, "Request changes for version 2").click();
  await read;
  await page.route("**/admin/session", r => r.fulfill({ json: { ...reviewer, roles: ["author"] } }));
  await resume(page);
  await expect(page.getByText(/clinical reviewer assigned to class/i).first()).toBeVisible();
  gate.resolve();
  await expect(button(page, "Back to list")).toBeEnabled();
  expect(posts).toBe(0);
});

async function requestChange(page: Page, title: string) {
  await button(page, title).click();
  await button(page, "Request changes").click();
  await page.getByLabel("Reason", { exact: true }).fill("Private practice note");
  await button(page, "Request changes for version 2").click();
}

for (const refusal of ["403", "staff ID", "no role", "other tab"]) {
  test("F07-X01 follow-up · unconfirmed decision on " + refusal, async ({ page, context }) => {
    const gate = barrier();
    const pending = refusal === "403";
    if (pending) {
      await page.route("**/transition", async (route) => {
        await gate.promise;
        await route.abort();
      });
    }
    const sent = page.waitForRequest("**/transition");
    await requestChange(page, pending ? "Amber" : "Coral");
    await sent;
    if (!pending) await expect(button(page, "Check again")).toBeVisible();
    if (refusal === "other tab") {
      const other = await context.newPage();
      await other.goto("/staff/");
      await button(other, "Sign out").click();
    } else {
      const session = refusal === "no role" ? { ...reviewer, roles: [] } :
        { ...reviewer, staff_id: reviewer.staff_id.replace(/901$/, "902") };
      await page.route("**/admin/session", (r) =>
        refusal === "403" ? r.fulfill({ status: 403 }) : r.fulfill({ json: session }));
      await resume(page);
    }
    try {
      await expect(page.getByLabel("Email address")).toBeVisible();
      await expect(page.locator(".staff")).toHaveCount(0);
      await expect(page.locator("body")).not.toContainText(/Amber|Coral|Private practice note/);
      await expect(page.getByText(/decision wasn’t confirmed.*Use may continue.*another clinician/)).toBeVisible();
    } finally {
      gate.resolve();
    }
  });
}

test("F07-X01 follow-up · confirmed decisions need no warning", async ({ page }) => {
  await requestChange(page, "Amber");
  await expect(page.getByText(/Decision recorded/)).toBeVisible();
  await button(page, "Sign out").click();
  await expect(page.getByLabel("Email address")).toBeVisible();
  await expect(page.getByText(/Use may continue/)).toHaveCount(0);
});

test("F07-S01 follow-up · older access answer cannot replace newer permissions", async ({ page }) => {
  await button(page, "Amber").click();
  await expect(button(page, "Approve")).toBeVisible();
  const first = barrier();
  const ready = barrier();
  let reads = 0;
  await page.route("**/admin/session", async (r) => {
    if (++reads === 1) {
      ready.resolve();
      await first.promise;
      await r.fulfill({ json: reviewer });
    } else await r.fulfill({ json: { ...reviewer, roles: ["author"] } });
  });
  await resume(page);
  await ready.promise;
  await resume(page);
  await expect(page.getByText(/clinical reviewer assigned to class/i).first()).toBeVisible();
  const finished = page.waitForEvent("requestfinished", (r) => r.url().endsWith("/admin/session"));
  first.resolve();
  await finished;
  await page.evaluate(() => new Promise<void>((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => { resolve(); }));
  }));
  await expect(button(page, "Approve")).toHaveCount(0);
});

test("F07-X01 follow-up · Check again after a role change only reads", async ({ page }) => {
  let writes = 0;
  page.on("request", (r) => { if (r.method() === "POST") writes++; });
  await requestChange(page, "Coral");
  await expect(button(page, "Check again")).toBeVisible();
  await page.route("**/admin/session", (r) => r.fulfill({ json: { ...reviewer, roles: ["author"] } }));
  await resume(page);
  await expect(page.getByText("author", { exact: true })).toBeVisible();
  await button(page, "Check again").click();
  await expect(page.getByText(/Current record loaded/)).toBeVisible();
  expect(writes).toBe(1);
});

test("F07-S01 follow-up · no send during access check and no false role change", async ({ page }) => {
  const read = barrier();
  const access = barrier();
  let posts = 0;
  await button(page, "Amber").click();
  await button(page, "Request changes").click();
  await page.getByLabel("Reason", { exact: true }).fill("Practice");
  await page.route("**/admin/cards/*", async (r) => { await read.promise; await r.fallback(); });
  await page.route("**/admin/session", async (r) => { await access.promise; await r.fallback(); });
  page.on("request", (r) => { if (r.method() === "POST") posts++; });
  const started = page.waitForRequest("**/admin/cards/*");
  await button(page, "Request changes for version 2").click();
  await started;
  await resume(page);
  await expect.soft(page.getByText("Checking access…")).toBeVisible();
  await expect(page.locator(".staff")).toBeHidden();
  read.resolve();
  await expect(page.locator(".staff")).toContainText(/No decision sent|Decision recorded/);
  expect(posts).toBe(0);
  access.resolve();
  await expect(page.getByText(/You left the screen before it was sent. No decision sent/)).toBeVisible();
});

test("F07-S06 follow-up · safety removals first and readable list differences", async ({ page }) => {
  const [now, old] = examples();
  if (!now || !old || !old.fields.conditions[0] || !old.fields.variants[0] ||
      !old.sources[0] || !old.fields.claims[0]) throw Error("Missing fixture");
  old.fields.red_flags = ["[Removed alert]", "[Retained alert]"];
  now.fields.red_flags = ["[Retained alert]", "[New alert]"];
  old.fields.exclusions = ["[Earlier exclusion]"];
  old.fields.conditions[0].value = "unknown";
  old.fields.conditions[0].plain_words = "[Earlier condition]";
  old.fields.variants[0].conditions = [1];
  old.fields.claims[0].notes = "[Removed note]";
  old.fields.claims.push({ ...old.fields.claims[0], number: 3, kind: "caution", wording: "[Earlier caution]" });
  old.sources[0].evidence_pointers.push("/fields/claims/2/evidence");
  await page.route("**/admin/cards/*", (r) =>
    r.fulfill({ json: r.request().url().endsWith(now.summary.version_id) ? now : old }));
  await button(page, "Amber").click();
  await expect.soft(page.getByText(/Matches the answer · \[Option A\]/)).toBeVisible();
  await button(page, "Compare versions").click();
  const diff = page.getByRole("heading", { name: "What changed" }).locator("..");
  await expect(diff.getByText(/Unchanged/)).toBeVisible();
  const text = await diff.innerText();
  expect.soft(text).toMatch(/Safety removals[\s\S]*Removed alert[\s\S]*Earlier caution[\s\S]*Statement 1 · Changed/);
  expect.soft(text).toContain("[Earlier exclusion]");
  expect.soft(text).toContain("[New alert]");
  expect.soft(text).not.toMatch(/Retained alert|Source · Practice reference A|evidence_pointers/);
  expect.soft(text).toContain("Condition 1 · [Earlier condition]");
  expect.soft(text).toContain("Unknown");
  expect.soft(text).toContain("[Option A]");
  expect.soft(text).toContain("Statement 3 · Removed");
  expect(text).toContain("[Removed note]");
});

