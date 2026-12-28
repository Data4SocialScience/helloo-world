import { render, within } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { vi } from "vitest";
import { createApp, type App } from "../app/App";
import { routes } from "../app/routes";
import { FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "../sign-in/settings";
import { FakeServices } from "./fake";

const openApps = new Set<App>();

/** Lets go of every open app, so one test's tabs cannot reach the next test's. */
export function closeApps(): void {
  for (const app of openApps) {
    app.close();
  }
  openApps.clear();
  localStorage.clear();
  sessionStorage.clear();
}

/** Every request in this test is answered by the fake; nothing uses the network. */
export function connect(fake: FakeServices): void {
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const asked = fake.handle({
      method: init.method ?? "GET",
      url: new URL(input, window.location.origin).toString(),
      headers: Object.fromEntries(new Headers(init.headers).entries()),
      body: typeof init.body === "string" ? init.body : null,
    });
    // As in a browser, a request that is given up ends at once.
    const givenUp = new Promise<never>((_resolve, reject) => {
      init.signal?.addEventListener("abort", () => {
        reject(new DOMException("Aborted", "AbortError"));
      });
    });
    const answer = await Promise.race([asked, givenUp]);
    if (answer === null) {
      throw new TypeError("Failed to fetch");
    }
    const { status, headers, body } = answer;
    return new Response(status === 204 ? null : body, { status, headers });
  });
}

interface Options {
  fake?: FakeServices;
  /** Already signed in on this device with this email. */
  as?: string;
}

/** Opens the whole app, as one browser tab. Open it twice for two tabs. */
export function openApp(address: string, { fake = new FakeServices(), as }: Options = {}) {
  connect(fake);
  if (as !== undefined) {
    localStorage.setItem(SIGN_IN_STORAGE_KEY, JSON.stringify(fake.startSession(as)));
  }
  const router = createMemoryRouter(routes, { initialEntries: [address] });
  const app = createApp({ settings: FAKE_SIGN_IN, createRouter: () => router });
  openApps.add(app);
  const { container } = render(app.view);
  return {
    fake,
    router,
    tab: within(container),
    container,
    user: userEvent.setup(),
    path: () => router.state.location.pathname,
  };
}
