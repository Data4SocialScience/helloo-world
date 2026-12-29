// @vitest-environment node
import { build, loadConfigFromFile, type InlineConfig } from "vite";
import { describe, expect, it } from "vitest";
import { signInSettings } from "../../sign-in-settings.plugin";
import { FAKE_SIGN_IN, signInSettingProblems } from "./settings";

const REAL = { address: "https://project.supabase.co", key: "sb_publishable_abc123" };

describe("the sign-in settings of a release", () => {
  it("are accepted when they are a real address and a publishable key", () => {
    expect(signInSettingProblems(REAL, true)).toEqual([]);
  });

  it.each([
    ["a missing address", { address: "" }, "VITE_SIGN_IN_ADDRESS is missing"],
    ["a missing key", { key: "" }, "VITE_SIGN_IN_KEY is missing"],
    ["the fake address", { address: FAKE_SIGN_IN.address }, "fake or local"],
    ["an address without https", { address: "http://project.supabase.co" }, "fake or local"],
    ["a reserved address", { address: "https://sign-in.example" }, "fake or local"],
    ["an address with a path", { address: `${REAL.address}/auth/v1` }, "not a plain address"],
    ["the fake key", { key: FAKE_SIGN_IN.key }, "fake key"],
    ["a secret key", { key: "sb_secret_abc123" }, "not a publishable key"],
  ])("are refused with %s", (_label, changes, reason) => {
    const problems = signInSettingProblems({ ...REAL, ...changes }, true);
    expect(problems.join()).toContain(reason);
  });

  it("the test version may use the fake, but never a missing setting or a secret key", () => {
    expect(signInSettingProblems(FAKE_SIGN_IN, false)).toEqual([]);
    expect(signInSettingProblems({}, false)).toHaveLength(2);
    expect(signInSettingProblems({ ...REAL, key: "sb_secret_x" }, false)).toHaveLength(1);
  });
});

async function pageOf(config: InlineConfig): Promise<string> {
  const result = await build({ logLevel: "silent", ...config, build: { write: false } });
  const outputs = [result].flat().flatMap((one) => ("output" in one ? one.output : []));
  const page = outputs.find((file) => file.fileName === "index.html");
  return page?.type === "asset" ? String(page.source) : "";
}

describe("a build", () => {
  it("is refused as a release when the settings are missing", async () => {
    const release = pageOf({ configFile: false, mode: "production", plugins: [signInSettings()] });
    await expect(release).rejects.toThrow("VITE_SIGN_IN_ADDRESS is missing");
  });

  it("carries the content policy: our own site, and the one sign-in address for connections", async () => {
    const page = await pageOf({ mode: "staging" });
    const policy = /http-equiv="Content-Security-Policy"\s+content="([^"]+)"/.exec(page)?.[1]?.replaceAll("&#39;", "'") ?? "";
    expect(Object.fromEntries(policy.split("; ").map((one) => one.split(/ (.*)/).slice(0, 2)))).toEqual({
        "default-src": "'none'",
        "script-src": "'self'",
        "style-src": "'self'",
        "img-src": "'self'",
        "connect-src": `'self' ${FAKE_SIGN_IN.address}`,
        "base-uri": "'none'",
        "form-action": "'none'",
      });
    expect(page.indexOf("Content-Security-Policy")).toBeLessThan(page.indexOf("<script"));
    expect(page).not.toMatch(/<script(?![^>]*src=)|<style|data:/);
  });
});

it("passes /api to a local API address from the development and preview servers", async () => {
  const loaded = await loadConfigFromFile({ command: "serve", mode: "staging" });
  expect(loaded?.config.server?.proxy).toEqual({ "/api": "http://127.0.0.1:8000" });
  expect(loaded?.config.preview?.proxy).toEqual({ "/api": "http://127.0.0.1:8000" });
});

it("only src/sign-in imports the sign-in service's client", () => {
  const files = import.meta.glob("/src/**/*.{ts,tsx}", {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const users = Object.entries(files)
    .filter(([, text]) => /from "@supabase\//.test(text))
    .map(([path]) => path);
  expect(users).toEqual(["/src/sign-in/sign-in.ts"]);
});
