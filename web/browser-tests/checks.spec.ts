import { expect, test } from "@playwright/test";
import {
  expectControlSizes,
  expectEnglish,
  expectKeyboardReachesEveryControl,
  expectNoAxeViolations,
  expectNoSidewaysScroll,
  watchPage,
} from "./checks";

// Proves that each check in checks.ts can fail. Every page here is good apart
// from the faults named in the test.
function testPage({ body = "", lang = "en" } = {}): string {
  return `<!doctype html><html lang="${lang}"><head><title>Test page</title><style>
    body { margin: 0; padding: 16px; background: #fff; color: #111; font: 18px sans-serif; }
    a, button, input { display: inline-block; min-width: 44px; min-height: 44px; }
    button { margin: 8px }
    :focus-visible { outline: 3px solid #111; outline-offset: 2px; }
  </style></head><body><main><h1>Test page</h1><button>One</button>
    <a href="#two">Two</a> <label>Three <input name="three"></label>${body}</main></body></html>`;
}

/** What a check says when it fails, or "" if it wrongly passes. */
function reportOf(check: Promise<unknown>): Promise<string> {
  return check.then(
    () => "",
    (error: unknown) => String(error),
  );
}

test("the checks pass on a good page", async ({ page }) => {
  await page.setContent(testPage());

  await expectNoSidewaysScroll(page);
  await expectControlSizes(page);
  await expectEnglish(page);
  await expectNoAxeViolations(page);
  expect(await expectKeyboardReachesEveryControl(page)).toEqual([
    "button: One",
    "a: Two",
    "input: three",
  ]);
});

test("AX-04 check reports sideways scrolling, content off the edge and cut-off text", async ({
  page,
}) => {
  await page.setContent(
    testPage({
      body: `<div style="width: 900px">Wide</div>
        <p style="margin-left: -60px">Left</p>
        <p style="width: 90px; overflow: hidden; white-space: nowrap">Cut off long text</p>`,
    }),
  );
  const report = await reportOf(expectNoSidewaysScroll(page));
  expect(report).toContain("in a 375px window");
  expect(report).toContain("div: Wide is outside the window");
  expect(report).toContain("p: Left is outside the window");
  expect(report).toContain("p: Cut off long text cuts off or scrolls its content");
});

test("AX-07 check reports a control under 24px and a button under 44px high", async ({ page }) => {
  await page.setContent(
    testPage({
      body: `<a href="#x" style="min-height: 0; min-width: 0; width: 20px; height: 30px">x</a>
        <button style="min-height: 0; height: 30px">Short</button>`,
    }),
  );
  const report = await reportOf(expectControlSizes(page));
  expect(report).toContain("a: x is 20.0x30.0px");
  expect(report).toMatch(/button: Short is [\d.]+x30\.0px/);
  expect(report).not.toContain("button: One");
});

test("AX-09 check reports a page in another language", async ({ page }) => {
  await page.setContent(testPage({ lang: "ur" }));
  expect(await reportOf(expectEnglish(page))).toContain("AX-09 page language");
});

test("axe check reports low contrast", async ({ page }) => {
  await page.setContent(testPage({ body: `<p style="color: #bbb">Faint</p>` }));
  expect(await reportOf(expectNoAxeViolations(page))).toContain("color-contrast");
});

test("AX-01 check reports a control that Tab cannot reach", async ({ page }) => {
  await page.setContent(
    testPage({
      body: `<button tabindex="-1">Skipped</button> <a href="#x" tabindex="-1">Lost</a>`,
    }),
  );
  const report = await reportOf(expectKeyboardReachesEveryControl(page));
  expect(report).toContain("button: Skipped cannot be reached with Tab");
  expect(report).toContain("a: Lost cannot be reached with Tab");
});

test("AX-01 check reports a focus outline that cannot really be seen", async ({ page }) => {
  await page.setContent(
    testPage({
      body: `<style>
          .none:focus-visible { outline: none }
          .transparent:focus-visible { outline-color: transparent }
          .same:focus-visible { outline-color: #fff }
          .faint:focus-visible { outline-color: #ddd }
          .clipped { clip-path: inset(0) }
        </style>
        <button class="none">Removed</button> <button class="transparent">Transparent</button>
        <button class="same">Same colour</button> <button class="faint">Faint</button>
        <button class="clipped">Clipped</button>`,
    }),
  );
  const report = await reportOf(expectKeyboardReachesEveryControl(page));
  for (const name of ["Removed", "Transparent", "Same colour", "Faint", "Clipped"]) {
    expect(report).toContain(`button: ${name} has no visible focus`);
  }
  expect(report).not.toContain("button: One");
});

test("AX-01 check waits for a late scroll, and reports a control that stays off the screen", async ({
  page,
}) => {
  // Focus brings no scroll here; the page itself scrolls later, or never.
  const pageWith = (script: string) =>
    testPage({
      body: `<div style="height: 3000px"></div><button id="far">Far</button>
        <script>far.addEventListener("focus", () => {
          const back = () => scrollTo(0, 0); back(); requestAnimationFrame(back); ${script}
        });</script>`,
    });
  await page.setContent(pageWith("setTimeout(() => far.scrollIntoView(), 300);"));
  expect(await reportOf(expectKeyboardReachesEveryControl(page))).toBe("");

  await page.setContent(pageWith("setInterval(back, 5);"));
  expect(await reportOf(expectKeyboardReachesEveryControl(page))).toContain(
    "button: Far is not on the screen when it has focus",
  );
});

test("the watcher reports a request that leaves the app", async ({ page, baseURL }) => {
  const problems = watchPage(page, baseURL);
  // Answered here, so nothing really leaves the machine.
  await page.route("https://outside.invalid/**", (route) => route.fulfill({ body: "" }));
  // Not our own page: its content policy would stop the request first.
  await page.setContent(testPage());
  await page.evaluate(() => fetch("https://outside.invalid/x", { mode: "no-cors" }));
  expect(problems).toEqual(["request left the app: https://outside.invalid"]);
});

test("the watcher allows only the sign-in paths it was given", async ({ page, baseURL }) => {
  const problems = watchPage(page, baseURL, ["https://sign-in.invalid/token"]);
  await page.route("https://sign-in.invalid/**", (route) => route.fulfill({ body: "" }));
  await page.setContent(testPage());
  await page.evaluate(async () => {
    await fetch("https://sign-in.invalid/token?grant_type=x", { mode: "no-cors" });
    await fetch("https://sign-in.invalid/tokens", { mode: "no-cors" });
  });
  expect(problems).toEqual(["request left the app: https://sign-in.invalid"]);
});

test("the watcher reports console errors and uncaught errors", async ({ page, baseURL }) => {
  const problems = watchPage(page, baseURL);
  const uncaught = page.waitForEvent("pageerror");
  await page.setContent(
    `<script>console.error("logged fault"); setTimeout(() => { throw new Error("uncaught fault"); });</script>`,
  );
  await uncaught;
  expect(problems).toEqual(["console error: logged fault", "page error: uncaught fault"]);
});
