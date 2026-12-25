import type { Plugin } from "vite";
import type { Register } from "./src/copy/register";

// Stub: does nothing yet.
export const releaseCheck: (register: Register) => Plugin = () => ({
  name: "parvarish-release-check",
});
