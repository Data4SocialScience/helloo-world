// A practice run of Talk in a phone-sized window, for someone who doesn't run
// the app. The parent, the server and every answer are invented: nothing is
// sent anywhere and no AI is used. Close the window to end it.
//
//   npm run build && node browser-tests/practice.ts
import { chromium } from "@playwright/test";
import { preview } from "vite";
import { connect, openAs } from "./fake-services.ts";

declare const process: { env: Record<string, string | undefined> };
/** Set to check that the run starts, without opening a window. */
const check = process.env.PRACTICE_CHECK !== undefined;

const server = await preview({ preview: { host: "127.0.0.1", port: 4175, strictPort: true } });
const origin = "http://127.0.0.1:4175";
const browser = await chromium.launch({ headless: check });
const context = await browser.newContext({
  baseURL: origin,
  viewport: { width: 390, height: 780 },
});
const fake = await connect(context, origin);
const page = await context.newPage();
await openAs(page, fake, fake.addFamily("FAM-A"), "/talk");
await page.getByLabel("Your message").waitFor();
console.log("Practice run open. Type anything; type practice-danger to see urgent help.");
console.log("Close the window to end it.");
if (!check) {
  await page.waitForEvent("close", { timeout: 0 });
}
await browser.close();
await server.close();
