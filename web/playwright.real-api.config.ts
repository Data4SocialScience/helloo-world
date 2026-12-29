import { defineConfig } from "@playwright/test";
import { FAKE_SIGN_IN } from "./src/sign-in/settings.ts";

// The screens against the real API and a real test database, in a test build.
// Run it with `make web-real-api-test`, which makes the API's database login.
// It starts everything else itself, on this machine only.
declare const process: { env: Record<string, string | undefined> };
if (!process.env.APP_DATABASE_URL) {
  throw new Error("APP_DATABASE_URL is missing. Run `make web-real-api-test`.");
}

const origin = "http://127.0.0.1:4173";
// The backend's test key server stands where the page expects the sign-in
// service, so that both sides use one address, as they will with Supabase.
const keysPort = new URL(FAKE_SIGN_IN.address).port;

/** Our API, with the backend's test settings and a new, empty queue folder. */
const api = (port: string, settings: Record<string, string> = {}, prepare = "") => ({
  command: [
    'export BACKEND="$PWD"',
    "set -a; . ./tests/config/test.env; set +a",
    `export ${Object.entries({
      SUPABASE_URL: FAKE_SIGN_IN.address,
      BIND_HOST: "127.0.0.1",
      PORT: port,
      ...settings,
    })
      .map((pair) => pair.join("="))
      .join(" ")}`,
    // test.env has its own value, for a login that does not exist.
    'export APP_DATABASE_URL="$REAL_API_DATABASE_URL"',
    prepare,
    'QUEUE_VOLUME_PATH="$(mktemp -d)" exec uv run --project "$BACKEND" --no-sync python -m app --accept-queue-volume-reset',
  ].join("\n"),
  cwd: "../backend",
  env: { REAL_API_DATABASE_URL: process.env.APP_DATABASE_URL ?? "" },
  url: `http://127.0.0.1:${port}/api/health`,
  reuseExistingServer: false,
  stdout: "pipe" as const,
});

export default defineConfig({
  testDir: "real-api-tests",
  outputDir: "test-results",
  fullyParallel: true,
  workers: "100%",
  retries: 0,
  forbidOnly: true,
  timeout: 60_000,
  reporter: "list",
  use: { baseURL: origin, viewport: { width: 375, height: 667 } },
  projects: [
    { name: "chromium", use: { browserName: "chromium" } },
    { name: "webkit", use: { browserName: "webkit" } },
  ],
  webServer: [
    {
      command: `exec uv run --no-sync python -m testhooks.signin serve --port ${keysPort}`,
      cwd: "../backend",
      url: `${FAKE_SIGN_IN.address}/auth/v1/.well-known/jwks.json`,
      reuseExistingServer: false,
    },
    api("8000"),
    // The same database, after a change of wording: of the saving choice
    // (backend/OPERATIONS.md), and of something the parent agreed to.
    api("8001", { P_RETENTION_RAW_TEXT: "P30D" }),
    api(
      "8002",
      {},
      'copy="$(mktemp -d)"; python3 ../web/real-api-tests/changed_wording.py "$copy"; cd "$copy"',
    ),
    { command: "npm run build && npm run preview", url: origin, reuseExistingServer: false },
  ],
});
