import { expect, test as base } from "@playwright/test";
import { FAKE_SIGN_IN } from "../src/sign-in/settings.ts";
import type { FakeServices } from "../src/test/fake.ts";
import { watchPage } from "./checks";
import { connect } from "./fake-services";

/** All that the page may ask of the sign-in service: signing in, and nothing else. */
const SIGN_IN_PATHS = ["authorize", "logout", "otp", "token", "verify"].map(
  (path) => `${FAKE_SIGN_IN.address}/auth/v1/${path}`,
);

interface Fixtures {
  /** Answers as the sign-in service and our API, in every tab of this test. */
  fake: FakeServices;
}

/**
 * Use this `test` for every screen. A test that would otherwise pass fails if
 * the page asked anything but the app and the sign-in service for anything, or
 * logged an error.
 */
export const test = base.extend<Fixtures>({
  fake: [
    async ({ context, baseURL }, provide) => {
      await provide(await connect(context, baseURL ?? ""));
    },
    { auto: true },
  ],
  page: async ({ page, baseURL }, provide) => {
    const problems = watchPage(page, baseURL, SIGN_IN_PATHS);
    await provide(page);
    // While the fake still answers, so that no late request reaches a real server.
    await page.close();
    expect(problems, "requests outside the app, and console errors").toEqual([]);
  },
});

export { expect };
