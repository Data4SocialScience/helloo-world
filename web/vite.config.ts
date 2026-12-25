/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import { releaseCheck } from "./release-check.plugin.ts";
import { register } from "./src/copy/register.ts";

// No React plugin: it is not on the approved list (docs/proposals/T1.md
// section 3.2). Vite compiles TSX with the automatic JSX runtime set in
// tsconfig.json. No hosting configuration here (not approved for T1).
export default defineConfig({
  plugins: [releaseCheck(register)],
  build: {
    outDir: "dist",
    sourcemap: false,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    restoreMocks: true,
    // Undo vi.stubGlobal (for example a fetch stub) after every test.
    unstubGlobals: true,
  },
});
