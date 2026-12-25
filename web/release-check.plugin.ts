import type { Plugin } from "vite";
import type { Register } from "./src/copy/register.ts";
import { buildProblems, TEST_MODE } from "./src/copy/release-check.ts";

// index.html always carries the banner, and only this plugin takes it out,
// after a release has passed the check. So a build with placeholders and no
// banner cannot happen by leaving something out: without this plugin, without
// a mode, or in the dev server, the banner stays.
const BANNER = /\s*<aside id="test-version"[^>]*>\s*<p>Test version<\/p>\s*<\/aside>/g;

/** Stops a build whose wording or features are not ready for its mode (SR-18). */
export function releaseCheck(register: Register): Plugin {
  let mode = "";
  return {
    name: "parvarish-release-check",
    apply: "build",
    configResolved(config) {
      mode = config.mode;
    },
    async buildStart() {
      const problems = await buildProblems(register, mode, new Date());
      if (problems.length > 0) {
        this.error(
          [
            `This build cannot be made in mode "${mode}". Not ready, in src/copy/register.ts:`,
            ...problems.map((problem) => `  - ${problem}`),
            `Only "npm run build" (mode "${TEST_MODE}") may hold placeholders; it shows a "Test version" banner.`,
          ].join("\n"),
        );
      }
    },
    transformIndexHtml: {
      order: "post",
      handler(html) {
        if (html.match(BANNER)?.length !== 1) {
          throw new Error(`index.html must hold the test-version banner exactly once.`);
        }
        return mode === TEST_MODE ? html : html.replace(BANNER, "");
      },
    },
  };
}
