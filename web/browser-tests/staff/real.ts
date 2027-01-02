// Local F07 practice. Only authentication is simulated. Use practice_api.py.
import { chromium, expect, type Browser } from "@playwright/test";
import { preview } from "vite";
import { connect } from "../fake-services.ts";

declare const process: { argv: string[] };
const check = process.argv.includes("--check");
const origin = "http://127.0.0.1:4189";
const api = "http://127.0.0.1:8105";
async function session(browser: Browser, role: "author" | "reviewer") {
  const context = await browser.newContext({
    serviceWorkers: "block",
    viewport: check ? { width: 1366, height: 768 } : null,
  });
  await context.route("**/*", (r) =>
    new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
  );
  await connect(context, origin);
  await context.route(origin + "/api/admin/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (!request.headers().authorization) return route.abort();
    const response = await route.fetch({
      url: api + url.pathname + url.search,
      maxRedirects: 0,
      headers: { authorization: "Bearer practice-" + role },
    });
    await route.fulfill({ response });
  });
  const page = await context.newPage();
  page.setDefaultTimeout(15000);
  await page.goto(origin + "/staff/");
  await page.getByLabel("Email address").fill(role + "@example.invalid");
  await page.getByRole("button", { name: "Send code" }).click();
  await page.getByLabel("Email code").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("heading", { name: "Card library" }).waitFor();
  return page;
}
const server = await preview({
  mode: "staging",
  build: { outDir: "node_modules/.staff-practice" },
  preview: { host: "127.0.0.1", port: 4189, strictPort: true },
});
try {
  const browser = await chromium.launch(check ? {} : { channel: "msedge", headless: false });
  try {
    const author = await session(browser, "author");
    const reviewer = await session(browser, "reviewer");
    if (check) {
      // F07-AC03 AC04 AC16 verify freezing, a genuine refusal to approve a
      // synthetic version, return to draft, guarded save and history readback.
      const click = (name: string) => reviewer.getByRole("button", { name, exact: true }).click();
      await click("[Practice] Amber");
      await expect(reviewer.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);
      await click("Request changes");
      await reviewer.getByLabel("Reason", { exact: true }).fill("Practice correction");
      await click("Request changes for version 1");
      await reviewer.getByText(/Decision recorded · Draft/).waitFor();
      await author.getByRole("button", { name: "[Practice] Amber" }).click();
      await author.getByRole("button", { name: "Edit draft" }).click();
      await author.getByLabel("Working title").fill("[Practice] Revised");
      await author.getByRole("button", { name: "Save now" }).click();
      await author.getByRole("button", { name: "Return to saved version" }).click();
      await author.getByRole("heading", { name: /Revised · Version/ }).waitFor();
      await author.getByRole("button", { name: "Submit for review", exact: true }).click();
      await author.getByRole("button", { name: "Confirm submit for review" }).click();
      await author.getByText("Recorded · in review", { exact: true }).waitFor();
      await reviewer.reload();
      await click("[Practice] Revised");
      await click("Place hold");
      await reviewer.getByLabel("Reason", { exact: true }).fill("Practice only");
      await click("Place hold for version 1");
      await reviewer.getByText(/Decision recorded · In review/).waitFor();
      console.log("F07 real staff review, edit, resubmission and hold passed");
    } else await Promise.race([author, reviewer].map((page) => page.waitForEvent("close", { timeout: 0 })));
  } finally {
    await browser.close();
  }
} finally {
  await server.close();
}
