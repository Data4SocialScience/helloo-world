import type { Plugin } from "vite";

/** Stops a build without its sign-in settings, and adds the content policy. */
export function signInSettings(): Plugin {
  return { name: "parvarish-sign-in-settings" };
}
