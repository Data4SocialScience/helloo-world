// Saves a phone-sized picture of every screen, for people who don't run the
// app. Not part of CI: `npm run pictures -- <folder>` runs it. Synthetic
// people only (docs/spec/flow-fixtures.md).
import { chromium, type Page } from "@playwright/test";
import { preview } from "vite";
import { FakeServices } from "../src/test/fake.ts";
import { connect, openAs } from "./fake-services.ts";

declare const process: { argv: string[] };
const folder = process.argv[2];
if (folder === undefined) {
  throw new Error("Say which folder to save the pictures in.");
}

const server = await preview({ preview: { host: "127.0.0.1", port: 4174, strictPort: true } });
const origin = "http://127.0.0.1:4174";
const browser = await chromium.launch();
const ONLY = process.argv[3];

/** Opens one screen in a fresh browser and saves it. */
async function picture(
  name: string,
  open: (page: Page, fake: FakeServices) => Promise<void>,
  fullPage = true,
) {
  if (ONLY !== undefined && !name.includes(ONLY)) {
    return;
  }
  const context = await browser.newContext({
    baseURL: origin,
    viewport: { width: 375, height: 760 },
    deviceScaleFactor: 2,
  });
  const fake = await connect(context, origin);
  const page = await context.newPage();
  await open(page, fake);
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${folder ?? ""}/${name}.png`, fullPage });
  await context.close();
}

const press = (page: Page, name: string) => page.getByRole("button", { name }).click();

async function toCode(page: Page) {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill("fam-a@example.test");
  await press(page, "Email me a code");
  await page.getByLabel("Code from the email").waitFor();
}

async function childDetails(page: Page, alias: string, month: string, age: number) {
  await page.getByLabel("Nickname").fill(alias);
  await page.getByLabel("Birth month").selectOption(month);
  await page.getByLabel("Birth year").selectOption(String(new Date().getFullYear() - age));
}

await picture("01-welcome", async (page) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Create account" }).waitFor();
});
await picture("02-choose-how-to-sign-in", async (page) => {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").waitFor();
});
await picture("03-enter-the-code", toCode);
await picture("04-wrong-code", async (page) => {
  await toCode(page);
  await page.getByLabel("Code from the email").fill("000000");
  await press(page, "Sign in");
  await page.getByText("That code didn't work").waitFor();
});
await picture("06-before-you-start", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "consent"), "/");
  await page.getByRole("checkbox").first().check();
});
await picture("07-saving-choice", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "storage"), "/");
  await page.getByRole("radio").first().waitFor();
});
await picture("08-preferences", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "preferences"), "/");
  await page.getByLabel("Until").waitFor();
});
await picture("09-add-a-child", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "child"), "/");
  await childDetails(page, "Bee", "3", 7);
});
await picture("10-child-form-error", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "child"), "/");
  await childDetails(page, "Kit", "1", 16);
  await press(page, "Save and continue");
  await page.getByText("This version covers").waitFor();
});
await picture("11-youre-ready", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A"), "/");
  await page.getByText("Bee").waitFor();
});
await picture("12-age-not-covered-yet", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-C"), "/");
  await page.getByText("Jo", { exact: true }).waitFor();
});
await picture("13-children-list", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-B"), "/children");
  await page.getByText("Rue").waitFor();
});
await picture("14-paused", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-D"), "/");
  await page.getByText("Saving is off").waitFor();
});

await picture(
  "15-session-expired-over-a-half-filled-form",
  async (page, fake) => {
    await openAs(page, fake, fake.addFamily("FAM-E"), "/children/new");
    await childDetails(page, "Kit", "6", 6);
    fake.endPasses();
    fake.refuseRenewal = true;
    await press(page, "Save");
    await page.getByRole("dialog").waitFor();
  },
  false,
);
await picture("05-google-cancelled", async (page) => {
  await page.goto("/sign-in");
  await press(page, "Continue with Google");
  await page.getByRole("link", { name: "Cancel" }).click();
  await page.getByText("wasn't finished").waitFor();
});
await picture("16-sign-in-cant-be-checked", async (page, fake) => {
  fake.cannotCheck = true;
  await openAs(page, fake, fake.addFamily("FAM-A"), "/home");
  await page.getByRole("button", { name: "Try again" }).waitFor();
});

async function settingsFor(page: Page, fake: FakeServices) {
  const email = fake.addFamily("FAM-A");
  fake.setTimeZone(email, "Asia/Dubai");
  await openAs(page, fake, email, "/settings");
  await page.getByLabel("Until").waitFor();
}
await picture("17-settings", settingsFor);
await picture("18-turn-saving-off", async (page, fake) => {
  await settingsFor(page, fake);
  await press(page, "Turn saving off");
  await page.getByRole("button", { name: "Keep saving on" }).waitFor();
});
await picture("19-sign-out-on-all-devices", async (page, fake) => {
  await settingsFor(page, fake);
  await press(page, "Sign out on all devices");
  await page.getByRole("button", { name: "Stay signed in" }).waitFor();
});
await picture("20-all-devices-did-not-work", async (page, fake) => {
  await settingsFor(page, fake);
  await press(page, "Sign out on all devices");
  fake.signInDown = true;
  await press(page, "Sign out everywhere");
  await page.getByText("That didn't work.").waitFor();
});

await browser.close();
await server.close();
