// A practice run of Talk against the real server and a real test database on
// this computer. The parent is invented and so are the card and the AI; only
// the app, the server and the database are real. Closing the browser window
// stops everything this started.
//
//   npm run build && node browser-tests/practice-real.ts <database port>
//
// The database must be running, empty and migrated. PRACTICE_STOP, if set, is a
// command run at the end, to stop that database. It opens in the installed
// Chrome; PRACTICE_BROWSER chooses another channel, PRACTICE_CHECK runs it
// without a window, sends two messages and reports what came back.
import { chromium, type Route } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { preview } from "vite";
import { FAKE_SIGN_IN, SIGN_IN_STORAGE_KEY } from "../src/sign-in/settings.ts";

// The parts of Node used here, beside those in real-api-tests/node.d.ts.
// @types/node is not on the approved list.
declare module "node:child_process" {
  export interface ChildProcess {
    pid?: number;
    exitCode: number | null;
    kill: () => void;
    unref: () => void;
  }
  export function spawn(
    command: string,
    args: readonly string[],
    options: {
      cwd?: string;
      stdio: "ignore" | readonly ("ignore" | "inherit")[];
      detached?: boolean;
      windowsHide?: boolean;
    },
  ): ChildProcess;
  export function execFileSync(
    file: string,
    args: readonly string[],
    options: { cwd?: string; stdio?: "ignore" },
  ): { toString: () => string };
}

declare const process: {
  argv: string[];
  env: Record<string, string | undefined>;
  exit: (code: number) => never;
  platform: string;
  pid: number;
  execPath: string;
};

const databasePort = process.argv[2];
if (databasePort === undefined) {
  throw new Error("Say which port the test database is on.");
}
const check = process.env.PRACTICE_CHECK !== undefined;
const backend = "../backend";
const api = "http://127.0.0.1:8000";
const origin = "http://127.0.0.1:4176";
const email = "practice-parent@example.test";
const NOTE = "Practice run: invented parent, card and AI. Nothing here is advice.";

const started: ChildProcess[] = [];
/**
 * Closing the black window ends this program with no time to tidy up. The
 * servers it started end with it; a helper of its own, which does not, waits
 * for that and stops the database.
 */
function watch() {
  if (process.env.PRACTICE_STOP === undefined) {
    return;
  }
  const code = [
    'const { execSync } = require("node:child_process");',
    "const timer = setInterval(() => {",
    `  try { process.kill(${String(process.pid)}, 0); } catch {`,
    "    clearInterval(timer);",
    '    execSync(process.env.PRACTICE_STOP, { stdio: "ignore", windowsHide: true });',
    "  }",
    "}, 1000);",
  ].join("\n");
  spawn(process.execPath, ["-e", code], {
    stdio: "ignore",
    detached: true,
    windowsHide: true,
  }).unref();
}

/** The backend's own Python, started directly so that it ends with this program. */
function start(args: string[]): ChildProcess {
  const scripts = process.platform === "win32" ? "Scripts/python.exe" : "bin/python";
  const child = spawn(`${backend}/.venv/${scripts}`, ["-m", ...args], {
    cwd: backend,
    stdio: ["ignore", "inherit", "inherit"],
  });
  started.push(child);
  return child;
}

function stopDatabase() {
  const command = process.env.PRACTICE_STOP;
  if (command !== undefined) {
    try {
      execFileSync("cmd", ["/d", "/s", "/c", command], { stdio: "ignore" });
    } catch {
      console.log("The database could not be stopped.");
    }
  }
}

function stopAll() {
  for (const child of started) {
    if (child.pid === undefined || child.exitCode !== null) {
      continue;
    }
    // On Windows the program under the environment's launcher would live on.
    if (process.platform === "win32") {
      try {
        execFileSync("taskkill", ["/T", "/F", "/PID", String(child.pid)], { stdio: "ignore" });
      } catch {
        // Already gone.
      }
    } else {
      child.kill();
    }
  }
}

async function answers(address: string) {
  for (let attempt = 0; attempt < 240; attempt += 1) {
    try {
      if ((await fetch(address)).ok) {
        return;
      }
    } catch {
      // Not yet.
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`${address} never answered`);
}

/** A token from the backend's own test sign-in, as the real server checks it. */
function token(): string {
  const args = ["run", "--no-sync", "python", "-m", "testhooks.signin", "token"];
  args.push("--supabase-url", FAKE_SIGN_IN.address, "--method", "email_code");
  args.push("--user", "practice-parent", "--email", email, "--lifetime=3600");
  return String(execFileSync("uv", args, { cwd: backend })).trim();
}

function session() {
  const access_token = token();
  const claims = (access_token.split(".")[1] ?? "").replaceAll("-", "+").replaceAll("_", "/");
  const { sub } = JSON.parse(atob(claims)) as { sub: string };
  return {
    access_token,
    refresh_token: "practice-renewal",
    token_type: "bearer",
    expires_in: 3600,
    expires_at: Math.floor(Date.now() / 1000) + 3600,
    user: {
      id: sub,
      email,
      aud: "authenticated",
      role: "authenticated",
      app_metadata: {},
      user_metadata: {},
      created_at: "2026-01-05T09:00:00Z",
    },
  };
}

/** Stands for the sign-in service: renewing and signing out, on this computer. */
async function signIn(route: Route) {
  const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
  const path = new URL(route.request().url()).pathname;
  if (route.request().method() === "OPTIONS") {
    await route.fulfill({
      status: 204,
      headers: { ...headers, "access-control-allow-methods": "*" },
    });
  } else if (path.endsWith("/token")) {
    await route.fulfill({ status: 200, headers, json: session() });
  } else {
    await route.fulfill({ status: path.endsWith("/logout") ? 204 : 200, headers, json: {} });
  }
}

async function call(bearer: string, method: string, path: string, body?: object) {
  const response = await fetch(`${api}${path}`, {
    method,
    headers: { authorization: `Bearer ${bearer}`, "content-type": "application/json" },
    ...(body && { body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    throw new Error(`${method} ${path} answered ${String(response.status)}`);
  }
  return (await response.json()) as Record<string, unknown>;
}

/** The sign-up steps, through the real routes, so that Talk can be opened. */
async function signUp(bearer: string) {
  await call(bearer, "POST", "/api/account", { time_zone: "Asia/Karachi" });
  const consent = (await call(bearer, "GET", "/api/consent")) as {
    items: { key: string; text_version: string }[];
    storage_wording: { text_version: string };
  };
  const items = consent.items.map(({ key, text_version }) => ({ key, text_version }));
  await call(bearer, "POST", "/api/consent/items", { items });
  const { text_version } = consent.storage_wording;
  const choice = { storage_on: true, text_version, version: null };
  await call(bearer, "PUT", "/api/consent/storage", choice);
  await call(bearer, "POST", "/api/onboarding/skip", { step: "preferences" });
  const birth_year = new Date().getFullYear() - 8;
  const child = { id: crypto.randomUUID(), alias: "Bee", birth_year, birth_month: 1 };
  await call(bearer, "POST", "/api/children", child);
}

try {
  const keys = new URL(FAKE_SIGN_IN.address).port;
  start(["testhooks.signin", "serve", "--port", keys]);
  await answers(`${FAKE_SIGN_IN.address}/auth/v1/.well-known/jwks.json`);
  start([
    "tests.talk.practice_server",
    "--database-port",
    databasePort,
    "--port",
    new URL(api).port,
    "--sign-in",
    FAKE_SIGN_IN.address,
  ]);
  await answers(`${api}/api/health`);
  watch();

  const first = session();
  await signUp(first.access_token);

  const server = await preview({ preview: { host: "127.0.0.1", port: 4176, strictPort: true } });
  const channel = process.env.PRACTICE_BROWSER ?? "chrome";
  const browser = await chromium.launch({ channel, headless: check });
  const context = await browser.newContext({
    baseURL: origin,
    viewport: { width: 390, height: 780 },
  });
  await context.route(`${FAKE_SIGN_IN.address}/**`, signIn);
  // The test version's own strip says what this run is.
  await context.addInitScript((note) => {
    document.addEventListener("DOMContentLoaded", () => {
      const strip = document.querySelector("#test-version p");
      if (strip) {
        strip.textContent = note;
      }
    });
  }, NOTE);
  const page = await context.newPage();
  await page.goto("/");
  await page.evaluate(
    ([key, value]) => {
      localStorage.setItem(key, value);
    },
    [SIGN_IN_STORAGE_KEY, JSON.stringify(first)] as const,
  );
  await page.goto("/talk");
  await page.getByLabel("Your message").waitFor();

  console.log("");
  console.log("Practice run open. The parent, the card and the AI are invented.");
  console.log("Type invented words. practice-danger shows urgent help from the word rules;");
  console.log("practice-worry shows it from the scripted AI. After urgent help, every later");
  console.log("message is asked to say more: that is how it is built today.");
  console.log("Close the browser window to stop everything.");

  if (check) {
    const say = async (text: string, expected: string) => {
      await page.getByLabel("Your message").fill(text);
      await page.getByRole("button", { name: "Send" }).click();
      await page.getByText(expected).first().waitFor({ timeout: 30_000 });
      console.log(`SAW: ${expected}`);
    };
    await say("He screams at bedtime", "INVENTED CARD: the one thing to try");
    await page.reload();
    await page.getByText("INVENTED CARD: the one thing to try").waitFor();
    console.log("SAW: the answer again after a reload");
    await say("practice-danger", "urgent-help words go here");
    await say("and another thing", "please say more");
    const shot = process.env.PRACTICE_CHECK ?? "";
    if (shot.endsWith(".png")) {
      await page.screenshot({ path: shot, fullPage: true });
    }
  } else {
    await page.waitForEvent("close", { timeout: 0 });
  }
  await browser.close();
  await server.close();
} finally {
  stopAll();
  stopDatabase();
}
process.exit(0);
