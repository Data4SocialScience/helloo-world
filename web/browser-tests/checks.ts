import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

// Reusable checks for every screen (SR-23). Each one is proved able to fail
// in checks.spec.ts. Import `test` from ./test.ts to get the network and
// console checks on every test without asking for them.

/** Small phone, common phone, tablet, desktop (AX-04). */
export const WIDTHS = [320, 375, 768, 1280] as const;

const MIN_CONTROL_PX = 24;
const MIN_BUTTON_HEIGHT_PX = 44;

interface Control {
  label: string;
  width: number;
  height: number;
  /** A button, or a link styled as one with the `button` class. */
  isButton: boolean;
  disabled: boolean;
  /** Radio buttons in one group are one Tab stop, so they share a key. */
  tabStop: string;
}

interface ControlState {
  controls: Control[];
  /** The focused control's position in `controls`, or -1. */
  active: number;
  /** A description of whatever has focus, or null when nothing has. */
  activeLabel: string | null;
}

/** Everything a person can operate that is currently shown. */
function readControls(page: Page): Promise<ControlState> {
  return page.evaluate(() => {
    const describe = (el: Element) => {
      const text = (el.getAttribute("aria-label") ?? el.textContent).trim().slice(0, 40);
      return `${el.tagName.toLowerCase()}: ${text || (el.getAttribute("name") ?? el.id)}`;
    };
    const selector = [
      "a[href]",
      "button",
      "input:not([type=hidden])",
      "select",
      "textarea",
      "summary",
      "[contenteditable=true]",
      "[role=button]",
      "[role=link]",
      "[role=checkbox]",
      "[role=radio]",
      "[role=switch]",
      "[role=tab]",
      "[tabindex]:not([tabindex='-1'])",
    ].join(",");
    // An open modal dialog makes the page behind it out of reach, on purpose.
    const shown = document.querySelector("dialog:modal") ?? document;
    const elements = [...shown.querySelectorAll<HTMLElement>(selector)].filter(
      (el) =>
        el.checkVisibility({ opacityProperty: true, visibilityProperty: true }) &&
        el.getClientRects().length > 0,
    );
    const focused = document.activeElement;
    return {
      controls: elements.map((el, index) => {
        const box = el.getBoundingClientRect();
        const isRadio = el instanceof HTMLInputElement && el.type === "radio" && el.name !== "";
        return {
          label: describe(el),
          width: box.width,
          height: box.height,
          isButton: el.matches(
            "button, [role=button], a.button, input[type=submit], input[type=button], input[type=reset]",
          ),
          disabled: el.matches(":disabled"),
          tabStop: isRadio ? `radio:${el.name}` : String(index),
        };
      }),
      active: elements.findIndex((el) => el === focused),
      activeLabel: focused === null || focused === document.body ? null : describe(focused),
    };
  });
}

/** AX-04: nothing scrolls sideways, leaves the page sideways or is cut off. */
export async function expectNoSidewaysScroll(page: Page): Promise<void> {
  const problems = await page.evaluate(() => {
    const found: string[] = [];
    const root = document.documentElement;
    const width = root.clientWidth;
    if (root.scrollWidth > width) {
      found.push(`page is ${String(root.scrollWidth)}px wide in a ${String(width)}px window`);
    }
    for (const el of document.body.querySelectorAll("*")) {
      if (!el.checkVisibility({ visibilityProperty: true })) {
        continue;
      }
      const name = `${el.tagName.toLowerCase()}: ${el.textContent.trim().slice(0, 40)}`;
      const box = el.getBoundingClientRect();
      if (box.width > 0 && (box.left < -0.5 || box.right > width + 0.5)) {
        found.push(`${name} is outside the window`);
      }
      if (el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== "visible") {
        found.push(`${name} cuts off or scrolls its content`);
      }
    }
    return found;
  });
  expect(problems, "AX-04 sideways scrolling").toEqual([]);
}

/** AX-07: every control is at least 24px each way, and buttons are 44px high. */
export async function expectControlSizes(page: Page): Promise<void> {
  const { controls } = await readControls(page);
  const problems = controls.flatMap(({ label, width, height, isButton }) => {
    const minHeight = isButton ? MIN_BUTTON_HEIGHT_PX : MIN_CONTROL_PX;
    // Browsers lay out in fractions of a pixel.
    const fits = width > MIN_CONTROL_PX - 0.05 && height > minHeight - 0.05;
    return fits ? [] : [`${label} is ${width.toFixed(1)}x${height.toFixed(1)}px`];
  });
  expect(problems, "AX-07 control sizes").toEqual([]);
}

/** AX-09: the page declares English. */
export async function expectEnglish(page: Page): Promise<void> {
  const lang = await page.evaluate(() => document.documentElement.lang);
  expect(lang, "AX-09 page language").toBe("en");
}

/** An axe scan with every default rule and no exclusions. */
export async function expectNoAxeViolations(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).analyze();
  const problems = violations.map(
    ({ id, help, nodes }) => `${id}: ${help} (${nodes.map((n) => n.target.join(" ")).join(", ")})`,
  );
  expect(problems, "axe violations").toEqual([]);
}

/**
 * Playwright adds a style of its own to a WebKit page while it takes a
 * screenshot, and our content policy rightly refuses it. Only then is that
 * message not the page's fault.
 */
const beingPhotographed = new WeakSet<Page>();
const REFUSED_STYLE = /^Refused to apply a stylesheet because/;

/**
 * Counts the pixels around the focused element that change by at least 3:1
 * contrast when it loses focus. This sees what a person sees: an outline that
 * is declared but transparent, clipped, covered or too faint counts as nothing.
 */
async function focusIndicator(
  page: Page,
): Promise<{ changed: number; needed: number; onScreen: boolean }> {
  const element = await page.evaluateHandle(() => document.activeElement as HTMLElement);
  // A browser may scroll the focused control into view a moment after the key
  // press. Wait until it is on screen and has kept still for two frames, or the
  // pictures show another part of the page. One that never arrives is a fault.
  const onScreen = await element.evaluate(async (el) => {
    const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
    const until = performance.now() + 2000;
    let last = Number.NaN;
    let still = 0;
    while (performance.now() < until) {
      const { top, bottom } = el.getBoundingClientRect();
      const isIn = bottom > 0 && top < innerHeight && (top >= 0 || bottom <= innerHeight);
      still = isIn && top === last ? still + 1 : 0;
      if (still === 2) {
        return true;
      }
      last = top;
      await frame();
    }
    return false;
  });
  const area = await element.evaluate((el) => {
    const margin = 8;
    const box = el.getBoundingClientRect();
    const x = Math.max(0, Math.floor(box.left - margin));
    const y = Math.max(0, Math.floor(box.top - margin));
    return {
      x,
      y,
      width: Math.min(document.documentElement.clientWidth, Math.ceil(box.right + margin)) - x,
      height: Math.min(document.documentElement.clientHeight, Math.ceil(box.bottom + margin)) - y,
      // About one pixel all the way round the element.
      perimeter: 2 * (box.width + box.height),
    };
  });
  const { perimeter, ...clip } = area;
  if (clip.width <= 0 || clip.height <= 0) {
    return { changed: 0, needed: perimeter, onScreen };
  }
  const shoot = async () => {
    beingPhotographed.add(page);
    // Playwright returns a Node Buffer; @types/node is not an approved package.
    const png = (await page
      .screenshot({ clip, animations: "disabled" })
      .finally(() => beingPhotographed.delete(page))) as unknown as {
      toString(encoding: "base64"): string;
    };
    return png.toString("base64");
  };

  const focused = await shoot();
  await element.evaluate((el) => {
    el.blur();
  });
  const unfocused = await shoot();
  await element.evaluate((el) => {
    el.focus({ preventScroll: true });
  });

  const changed = await page.evaluate(
    async ([first, second]) => {
      const luminances = async (png: string) => {
        const bytes = Uint8Array.from(atob(png), (char) => char.charCodeAt(0));
        const image = await createImageBitmap(new Blob([bytes], { type: "image/png" }));
        const canvas = document.createElement("canvas");
        canvas.width = image.width;
        canvas.height = image.height;
        const context = canvas.getContext("2d");
        if (context === null) {
          throw new Error("no 2D canvas");
        }
        context.drawImage(image, 0, 0);
        const { data } = context.getImageData(0, 0, image.width, image.height);
        const linear = (value = 0) => {
          const c = value / 255;
          return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        };
        const result: number[] = [];
        for (let i = 0; i < data.length; i += 4) {
          result.push(
            0.2126 * linear(data[i]) + 0.7152 * linear(data[i + 1]) + 0.0722 * linear(data[i + 2]),
          );
        }
        return result;
      };
      const before = await luminances(first);
      const after = await luminances(second);
      return before.filter((a, i) => {
        const b = after[i] ?? a;
        return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) >= 3;
      }).length;
    },
    [focused, unfocused] as const,
  );
  return { changed, needed: perimeter, onScreen };
}

/**
 * Safari's Tab skips links unless the person turns on "Press Tab to highlight
 * each item on a webpage", and some WebKit builds copy that default. That is
 * the person's setting, not the page's fault, so where links are skipped this
 * turns the setting on in effect: links the page left alone become Tab stops.
 * A link the page took out of the order (tabindex="-1") stays out and fails.
 * Call it after a page loads, before pressing Tab.
 */
export async function letTabReachLinks(page: Page): Promise<void> {
  if (page.context().browser()?.browserType().name() !== "webkit") {
    return;
  }
  const probe = await page.context().newPage();
  await probe.setContent(`<a href="#x">link</a>`);
  await probe.keyboard.press("Tab");
  const reachesLinks = await probe.evaluate(() => document.activeElement?.tagName === "A");
  await probe.close();
  if (!reachesLinks) {
    await page.evaluate(() => {
      for (const link of document.querySelectorAll("a[href]:not([tabindex])")) {
        link.setAttribute("tabindex", "0");
      }
    });
  }
}

/**
 * AX-01: pressing Tab reaches every enabled control, and each one shows a
 * focus indicator that can really be seen. Returns the order they were reached.
 */
export async function expectKeyboardReachesEveryControl(page: Page): Promise<string[]> {
  await letTabReachLinks(page);
  const { controls } = await readControls(page);
  const missing = new Map(
    controls.filter((c) => !c.disabled).map(({ tabStop, label }) => [tabStop, label]),
  );
  const order: string[] = [];
  const problems: string[] = [];

  // Twice round is enough even when focus starts in the middle of the page.
  for (let press = 0; press < controls.length * 2 + 5 && missing.size > 0; press += 1) {
    await page.keyboard.press("Tab");
    const { active, activeLabel } = await readControls(page);
    const control = controls[active];
    if (activeLabel === null || control === undefined || !missing.delete(control.tabStop)) {
      continue;
    }
    order.push(control.label);
    const { changed, needed, onScreen } = await focusIndicator(page);
    if (!onScreen) {
      problems.push(`${control.label} is not on the screen when it has focus`);
    } else if (changed < needed) {
      problems.push(
        `${control.label} has no visible focus: ${String(changed)} of ${needed.toFixed(0)}px`,
      );
    }
  }

  problems.push(...[...missing.values()].map((label) => `${label} cannot be reached with Tab`));
  expect(problems, "AX-01 keyboard use").toEqual([]);
  return order;
}

/**
 * Records every request that leaves `origin`, and every console or page error,
 * from now on. Call it before the first navigation. Addresses that start with
 * one of `alsoAllowed` are the sign-in service's, and so are not a problem.
 */
export function watchPage(page: Page, origin = "", alsoAllowed: readonly string[] = []): string[] {
  const problems: string[] = [];
  const appHost = new URL(origin).host;
  const isSignIn = (address: string) =>
    alsoAllowed.some((one) => address === one || address.startsWith(`${one}?`));
  const checkAddress = (address: string) => {
    const url = new URL(address);
    const isNetwork = ["http:", "https:", "ws:", "wss:"].includes(url.protocol);
    if (isNetwork && url.host !== appHost && !isSignIn(address)) {
      problems.push(`request left the app: ${url.origin}`);
    }
  };
  page.on("request", (request) => {
    checkAddress(request.url());
  });
  page.on("websocket", (socket) => {
    checkAddress(socket.url());
  });
  page.on("console", (message) => {
    const isPlaywrights = beingPhotographed.has(page) && REFUSED_STYLE.test(message.text());
    // The browser's own line for an answer such as 401, which the app deals with.
    const from = message.location().url;
    const isAnswer =
      message.text().startsWith("Failed to load resource") &&
      (isSignIn(from) || from.startsWith(`${origin}/api/`));
    if (message.type() === "error" && !isPlaywrights && !isAnswer) {
      problems.push(`console error: ${message.text()}`);
    }
  });
  page.on("pageerror", (error) => {
    problems.push(`page error: ${error.message}`);
  });
  return problems;
}
