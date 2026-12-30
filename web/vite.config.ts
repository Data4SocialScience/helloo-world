/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import { releaseCheck } from "./release-check.plugin.ts";
import { signInSettings } from "./sign-in-settings.plugin.ts";
import { register } from "./src/copy/register.ts";

// Our API on this machine, where `make run-api` puts it. Only the development
// and preview servers use this. Browser tests never reach it.
const proxy = { "/api": "http://127.0.0.1:8000" };

// No React plugin: it is not on the approved list (docs/proposals/T1.md
// section 3.2). Vite compiles TSX with the automatic JSX runtime set in
// tsconfig.json. No hosting configuration here (not approved for T1).
export default defineConfig({
  plugins: [
    releaseCheck({
      ...register,
      unfinished: [
        ...register.unfinished,
        { id: "staff-review", missing: "Draft staff wording and incomplete staff workflow (T4)" },
      ],
    }),
    signInSettings(),
  ],
  server: { proxy },
  preview: { proxy },
  build: {
    rolldownOptions: { input: ["index.html", "staff/index.html"] },
    outDir: "dist",
    sourcemap: false,
    // The content policy allows files from our own site, not data: addresses.
    assetsInlineLimit: 0,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    testTimeout: 20_000,
    restoreMocks: true,
    // Undo vi.stubGlobal (for example a fetch stub) after every test.
    unstubGlobals: true,
  },
});
