import type { Page } from "@playwright/test";
import { letTabReachLinks } from "./checks";
import { checkScreen } from "./screen";
import { expect, test } from "./test";

const heading = (page: Page, name: string) => page.getByRole("heading", { level: 1, name });

async function openHome(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Create account" })).toBeVisible();
}

async function openNotFound(page: Page) {
  await page.goto("/no-such-page");
  await expect(heading(page, "Page not found")).toBeVisible();
}

checkScreen("home", openHome);
checkScreen("page not found", openNotFound);

test("AX-01 the skip link appears on the first Tab and moves to the main content", async ({
  page,
}) => {
  await openNotFound(page);
  await letTabReachLinks(page);
  const skipLink = page.getByRole("link", { name: "Skip to main content" });
  await expect(skipLink).not.toBeInViewport();

  await page.keyboard.press("Tab");
  await expect(skipLink).toBeFocused();
  await expect(skipLink).toBeInViewport();

  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Go to the home page" })).toBeFocused();
});

test("AX-01 keyboard navigation moves focus and the title to each new page, and back", async ({
  page,
}) => {
  await openNotFound(page);
  await letTabReachLinks(page);
  await page.getByRole("link", { name: "Go to the home page" }).focus();
  await page.keyboard.press("Enter");

  await expect(heading(page, "Parvarish")).toBeFocused();
  await expect(page).toHaveTitle("Parvarish");
  expect(new URL(page.url()).pathname).toBe("/");

  await page.goBack();
  await expect(heading(page, "Page not found")).toBeFocused();
  await expect(page).toHaveTitle("Page not found | Parvarish");
});

test("motion stops for people who ask for less of it", async ({ page }) => {
  await openHome(page);
  const durations = () =>
    page.getByRole("main").evaluate((main) => {
      main.style.transition = "opacity 5s";
      main.style.animation = "none 5s";
      const style = getComputedStyle(main);
      return [style.transitionDuration, style.animationDuration].map(parseFloat);
    });
  expect(await durations()).toEqual([5, 5]);

  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const seconds of await durations()) {
    expect(seconds).toBeLessThan(0.01);
  }
});
