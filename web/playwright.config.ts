import { defineConfig } from "@playwright/test";

const origin = "http://127.0.0.1:4173";

// Browser and accessibility tests (SR-23), run against the built app. The
// server command builds first, so a stale dist/ can never be tested.
export default defineConfig({
  testDir: "browser-tests",
  outputDir: "test-results",
  fullyParallel: true,
  workers: "100%",
  // A flaky test must be fixed, never retried into passing.
  retries: 0,
  forbidOnly: true,
  // WebKit takes screenshots slowly on Windows.
  timeout: 60_000,
  reporter: "list",
  use: { baseURL: origin, viewport: { width: 375, height: 667 } },
  projects: [
    { name: "chromium", use: { browserName: "chromium" } },
    { name: "webkit", use: { browserName: "webkit" } },
  ],
  webServer: {
    command: "npm run build && npm run preview",
    url: origin,
    reuseExistingServer: false,
  },
});
