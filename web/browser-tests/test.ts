import { expect, test as base } from "@playwright/test";
import { watchPage } from "./checks";

/**
 * Use this `test` for every screen. A test that would otherwise pass fails if
 * the page asked anything outside the app for anything, or logged an error.
 */
export const test = base.extend({
  page: async ({ page, baseURL }, provide) => {
    const problems = watchPage(page, baseURL);
    await provide(page);
    expect(problems, "requests outside the app, and console errors").toEqual([]);
  },
});

export { expect };
