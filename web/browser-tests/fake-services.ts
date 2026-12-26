import type { BrowserContext, Page, Route } from "@playwright/test";
import { FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "../src/sign-in/settings.ts";
import { FakeServices } from "../src/test/fake.ts";

/** Answers for the sign-in service and our API in every tab of this browser. */
export async function connect(context: BrowserContext, origin: string): Promise<FakeServices> {
  const fake = new FakeServices();
  const answer = async (route: Route) => {
    const request = route.request();
    const answered = await fake.handle({
      method: request.method(),
      url: request.url(),
      headers: request.headers(),
      body: request.postData(),
    });
    await (answered ? route.fulfill(answered) : route.abort("connectionrefused"));
  };
  await context.route(`${origin}/api/**`, answer);
  await context.route(`${FAKE_SIGN_IN.address}/**`, answer);
  return fake;
}

/** Opens a page as if this person had signed in on this device before. */
export async function openAs(
  page: Page,
  fake: FakeServices,
  email: string,
  address: string,
): Promise<void> {
  await page.goto("/");
  await page.evaluate(
    ([key, session]) => {
      localStorage.setItem(key, session);
    },
    [SIGN_IN_STORAGE_KEY, JSON.stringify(fake.startSession(email))] as const,
  );
  await page.goto(address);
}
