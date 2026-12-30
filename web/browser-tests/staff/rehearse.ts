// Local practice only. Browser requests outside the preview and fake are blocked.
import { chromium } from "@playwright/test";
import { preview } from "vite";
import { connect } from "../fake-services.ts";
import { practice } from "./practice.ts";

declare const process: { argv: string[] };
const check = process.argv.includes("--check");
const origin = "http://127.0.0.1:4187";
const server = await preview({
  mode: "staging",
  preview: { host: "127.0.0.1", port: 4187, strictPort: true },
});
try {
  const browser = await chromium.launch(check ? {} : { channel: "msedge", headless: false });
  try {
    const context = await browser.newContext({
      viewport: check ? { width: 1366, height: 768 } : null,
      serviceWorkers: "block",
    });
    await context.route("**/*", (route) =>
      new URL(route.request().url()).origin === origin ? route.continue() : route.abort(),
    );
    await connect(context, origin);
    await practice(context);
    const page = await context.newPage();
    await page.goto(origin + "/staff/");
    await page.getByLabel("Email address").fill("review@example.invalid");
    await page.getByRole("button", { name: "Send code" }).click();
    await page.getByLabel("Email code").fill("123456");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await page.getByRole("heading", { name: "Card library" }).waitFor();
    if (check) {
      await page.screenshot({ path: "test-results/library.png" });
      await page.getByRole("button", { name: "Amber" }).click();
      await page.getByRole("heading", { name: "Parent example" }).waitFor();
      await page.screenshot({ path: "test-results/example.png" });
    } else
      await new Promise<void>((resolve) => {
        page.once("close", () => {
          resolve();
        });
      });
  } finally {
    await browser.close();
  }
} finally {
  await server.close();
}
