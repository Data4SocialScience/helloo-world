import type { Page } from "@playwright/test";
import {
  expectControlSizes,
  expectEnglish,
  expectKeyboardReachesEveryControl,
  expectNoAxeViolations,
  expectNoSidewaysScroll,
  WIDTHS,
} from "./checks";
import { expect, test } from "./test";

/**
 * Registers every SR-23 check a machine can make for one screen, or one state
 * of it. `open` brings the page there and waits until it is ready.
 */
export function checkScreen(name: string, open: (page: Page) => Promise<void>): void {
  test.describe(name, () => {
    test.beforeEach(async ({ page }) => {
      await open(page);
    });

    test("AX-04 AX-07 AX-09 fits every width, with controls large enough, in English", async ({
      page,
    }) => {
      await expectEnglish(page);
      for (const width of WIDTHS) {
        await test.step(`${String(width)}px`, async () => {
          await page.setViewportSize({ width, height: 700 });
          await expectNoSidewaysScroll(page);
          await expectControlSizes(page);
        });
      }
    });

    test("AX-01 every control works from the keyboard, with visible focus", async ({ page }) => {
      await expectKeyboardReachesEveryControl(page);
    });

    test("axe finds no violations", async ({ page }) => {
      await expectNoAxeViolations(page);
    });

    test("SR-18 shows that this is a test version", async ({ page }) => {
      await expect(page.getByText("Test version", { exact: true })).toBeInViewport();
    });
  });
}
