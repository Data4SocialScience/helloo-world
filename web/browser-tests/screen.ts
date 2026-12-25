import type { Page } from "@playwright/test";
import type { FakeServices } from "../src/test/fake.ts";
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
 * of it. `open` brings the page there and waits until it is ready. It is one
 * test, so that the page is opened once; `soft` steps report every fault.
 */
export function checkScreen(
  name: string,
  open: (page: Page, fake: FakeServices) => Promise<void>,
): void {
  test(`${name}: SR-23 checks`, async ({ page, fake }) => {
    await open(page, fake);

    await test.step("SR-18 shows that this is a test version", async () => {
      await page.evaluate(() => {
        window.scrollTo(0, 0);
      });
      await expect(page.getByText("Test version", { exact: true })).toBeInViewport();
    });
    await test.step("axe finds no violations", async () => {
      await expectNoAxeViolations(page);
    });
    await test.step("AX-04 AX-07 AX-09 fits every width, in English", async () => {
      await expectEnglish(page);
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 700 });
        await expectNoSidewaysScroll(page);
        await expectControlSizes(page);
      }
      await page.setViewportSize({ width: 375, height: 667 });
    });
    await test.step("AX-01 every control works from the keyboard, with visible focus", async () => {
      await expectKeyboardReachesEveryControl(page);
    });
  });
}
