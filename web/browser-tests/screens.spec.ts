import type { Page } from "@playwright/test";
import { emailOf } from "../src/test/fake.ts";
import { openAs } from "./fake-services";
import { checkScreen } from "./screen";
import { expect } from "./test";

const press = (page: Page, name: string) => page.getByRole("button", { name }).click();
const ready = (page: Page, name: string) =>
  expect(page.getByRole("heading", { level: 1, name })).toBeVisible();

checkScreen("choose how to sign in", async (page) => {
  await page.goto("/sign-in");
  await expect(page.getByRole("button", { name: "Continue with Google" })).toBeVisible();
});

checkScreen("a wrong code", async (page) => {
  await page.goto("/sign-in");
  await page.getByLabel("Email address").fill(emailOf("FAM-A"));
  await press(page, "Email me a code");
  await page.getByLabel("Code from the email").fill("000000");
  await press(page, "Sign in");
  await expect(page.getByText("That code didn't work")).toBeVisible();
});

checkScreen("before you start, with a box still to tick", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "consent"), "/");
  await page.getByRole("checkbox").first().check();
  await press(page, "Agree and continue");
  await expect(page.getByText("Please tick this to continue.").first()).toBeVisible();
});

checkScreen("not agreeing", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "consent"), "/");
  await press(page, "I don't agree");
  await ready(page, "You can't continue without agreeing");
});

checkScreen("the saving choice", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "storage"), "/");
  await page.getByRole("radio", { name: "Don't save" }).check();
});

checkScreen("preferences", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "preferences"), "/");
  await expect(page.getByLabel("Until")).toBeVisible();
});

checkScreen("a child form error", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A", "child"), "/");
  await press(page, "Save and continue");
  await expect(page.getByText("Enter a nickname.")).toBeVisible();
});

checkScreen("ready, with a long nickname and an age not covered yet", async (page, fake) => {
  const email = fake.addFamily("FAM-C");
  fake.changeChild(email, "Jo", { alias: "J".repeat(40) });
  await openAs(page, fake, email, "/");
  await expect(page.getByText("We don't cover this age yet")).toBeVisible();
});

checkScreen("the children list", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-B"), "/children");
  await expect(page.getByText("Rue")).toBeVisible();
});

checkScreen("paused, with urgent help open", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-D"), "/");
  await page.getByText("Urgent help").click();
  await expect(page.getByText("URGENT_HELP_CARD")).toBeVisible();
});

checkScreen("settings, after a wording change and in another time zone", async (page, fake) => {
  const email = fake.addFamily("FAM-A");
  fake.setTimeZone(email, "America/Argentina/ComodRivadavia");
  fake.changeWording("not_medical");
  await openAs(page, fake, email, "/settings");
  await expect(page.getByLabel("Until")).toBeVisible();
});

checkScreen("turning saving off", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A"), "/settings");
  await press(page, "Turn saving off");
  await ready(page, "Turn saving off?");
});

checkScreen("signing out on all devices did not work", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A"), "/settings");
  await press(page, "Sign out on all devices");
  fake.signInDown = true;
  await press(page, "Sign out everywhere");
  await expect(page.getByText("That didn't work.")).toBeVisible();
});

checkScreen("sign-in can't be checked", async (page, fake) => {
  fake.cannotCheck = true;
  await openAs(page, fake, fake.addFamily("FAM-A"), "/home");
  await expect(page.getByText("Sign-in isn't working right now")).toBeVisible();
});

checkScreen("the session-expired prompt", async (page, fake) => {
  await openAs(page, fake, fake.addFamily("FAM-A"), "/home");
  await expect(page.getByText("Bee")).toBeVisible();
  fake.endPasses();
  fake.refuseRenewal = true;
  await page.getByRole("link", { name: "See your children" }).click();
  await expect(page.getByRole("dialog", { name: "Please sign in again" })).toBeVisible();
});
