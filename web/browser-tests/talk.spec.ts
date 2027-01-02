// T9: the Talk screen in a real browser, against the pretend server.
import type { Page } from "@playwright/test";
import { PRACTICE_HELP, type FakeServices } from "../src/test/fake.ts";
import { openAs } from "./fake-services";
import { checkScreen } from "./screen";
import { expect } from "./test";

async function talk(page: Page, fake: FakeServices, family: "FAM-A" | "FAM-B" = "FAM-A") {
  await openAs(page, fake, fake.addFamily(family), "/talk");
  await expect(page.getByLabel("Your message")).toBeVisible();
}

async function say(page: Page, text: string) {
  await page.getByLabel("Your message").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
}

const answered = (page: Page) =>
  expect(page.getByRole("heading", { name: "One thing to try" })).toBeVisible();

checkScreen("Talk, before anything is said, with three children", async (page, fake) => {
  await talk(page, fake, "FAM-B");
  await expect(page.getByText("What's on your mind?")).toBeVisible();
});

checkScreen("Talk, with an answer", async (page, fake) => {
  await talk(page, fake);
  await say(page, "He screams when I take the tablet away");
  await answered(page);
});

checkScreen("Talk, urgent help after folded advice, in Urdu and English", async (page, fake) => {
  await talk(page, fake);
  await say(page, "وہ ٹیبلٹ لینے پر چیختا ہے");
  await answered(page);
  fake.talkNext = ["help"];
  await say(page, "a second message");
  await expect(page.getByText(PRACTICE_HELP)).toBeVisible();
});

checkScreen("Talk, when no answer arrives", async (page, fake) => {
  await talk(page, fake);
  fake.plan("POST /api/messages", {
    status: 503,
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ code: "model_unavailable", message: "Reviewed words from server." }),
  });
  await say(page, "a message");
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await page.getByText("Urgent help", { exact: true }).click();
});
