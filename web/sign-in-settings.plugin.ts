import { loadEnv, type Plugin } from "vite";
import { TEST_MODE } from "./src/copy/release-check.ts";
import { FAKE_SIGN_IN, signInSettingProblems, type SignInSettings } from "./src/sign-in/settings.ts";

/**
 * Reads the two sign-in settings, stops a build that lacks them, and puts the
 * content policy into every built page. Set VITE_SIGN_IN_ADDRESS and
 * VITE_SIGN_IN_KEY in the environment. Only the test version falls back to the
 * fake, and a release refuses the fake.
 */
export function signInSettings(): Plugin {
  let settings: SignInSettings = { address: "", key: "" };
  let mode = "";
  const check = (isRelease: boolean) => {
    const problems = signInSettingProblems(settings, isRelease);
    if (problems.length > 0) {
      throw new Error(
        [`The sign-in settings are not ready for mode "${mode}":`, ...problems].join("\n  - "),
      );
    }
  };
  return {
    name: "parvarish-sign-in-settings",
    config({ envDir }, env) {
      mode = env.mode;
      const set = loadEnv(mode, envDir || ".", "VITE_SIGN_IN_");
      const isUnset = !set.VITE_SIGN_IN_ADDRESS && !set.VITE_SIGN_IN_KEY;
      settings =
        mode === TEST_MODE && isUnset
          ? FAKE_SIGN_IN
          : { address: set.VITE_SIGN_IN_ADDRESS ?? "", key: set.VITE_SIGN_IN_KEY ?? "" };
      return {
        define: {
          "import.meta.env.VITE_SIGN_IN_ADDRESS": JSON.stringify(settings.address),
          "import.meta.env.VITE_SIGN_IN_KEY": JSON.stringify(settings.key),
        },
      };
    },
    configureServer() {
      // Vitest starts a server too, in its own mode, and shows no page.
      if (mode !== "test") {
        check(false);
      }
    },
    buildStart: {
      // After the register's check, which has more to say.
      order: "post",
      sequential: true,
      handler() {
        if (this.environment.config.command === "build") {
          check(mode !== TEST_MODE);
        }
      },
    },
    transformIndexHtml: {
      order: "post",
      handler(html, { server }) {
        // The development server needs inline scripts to reload the page.
        if (server) {
          return html;
        }
        // Scripts, styles, pictures and fonts only from our own site;
        // connections only to it and to the sign-in service. The deployment
        // must also send this as a header, with frame-ancestors 'none'.
        const policy = [
          "default-src 'none'",
          "script-src 'self'",
          "style-src 'self'",
          "img-src 'self'",
          `connect-src 'self' ${settings.address}`,
          "base-uri 'none'",
          "form-action 'none'",
        ].join("; ");
        return {
          html,
          tags: [
            {
              tag: "meta",
              attrs: { "http-equiv": "Content-Security-Policy", content: policy },
              injectTo: "head-prepend",
            },
          ],
        };
      },
    },
  };
}
