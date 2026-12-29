// @vitest-environment node
import { build, type InlineConfig, type Plugin } from "vite";
import { describe, expect, it } from "vitest";
import { releaseCheck } from "../../release-check.plugin";
import { register } from "./register";

// Real builds through vite.config.ts, kept in memory.
async function builtPage(config: InlineConfig): Promise<string> {
  const result = await build({ logLevel: "silent", ...config, build: { write: false } });
  const outputs = [result].flat().flatMap((one) => ("output" in one ? one.output : []));
  const page = outputs.find((file) => file.fileName === "index.html");
  return page?.type === "asset" ? String(page.source) : "";
}

const ready = {
  copy: register.copy.map((entry) => ({
    ...entry,
    // Synthetic approval, for this test only.
    text: "Synthetic approved line for tests",
    contentHash: "sha256:8ef2e61581a382e2342503b953938f77d912f7e6ce0368ee8f4a116a7d18c578",
    placeholder: false,
    approval: {
      state: "approved" as const,
      approverRole: "clinical_reviewer" as const,
      approverStaffId: "staff-test-1",
      approvedAt: "2026-01-01T09:00:00Z",
    },
    reviewDate: "9999-12-31",
  })),
  unfinished: [],
};

describe("SR-18 the build", () => {
  it.each(["production", "development", "anything-else"])(
    "stops in mode %s and lists what is not ready",
    async (mode) => {
      const failure = await builtPage({ mode }).then(
        () => "the build succeeded",
        (error: unknown) => String(error),
      );
      expect(failure).toContain(`mode "${mode}"`);
      expect(failure).toContain("LANDING_EMERGENCY_LINE is a placeholder");
      expect(failure).toContain("SESSION_EXPIRED_SAFETY_LINE is a placeholder");
      expect(failure).toContain("OFFLINE_SAFETY_LINE is a placeholder");
      expect(failure).toContain("URGENT_HELP_CARD is a placeholder");
      expect(failure).toContain("delete-saved is unfinished");
      expect(failure).toContain("delete-account is unfinished");
    },
  );

  it("puts the test-version banner in a staging build", async () => {
    await expect(builtPage({ mode: "staging" })).resolves.toContain("Test version");
  });

  it("refuses a staging build whose page has lost the banner", async () => {
    const dropBanner: Plugin = {
      name: "drop-banner",
      enforce: "pre",
      transformIndexHtml: { order: "pre", handler: (html) => html.replace("Test version", "") },
    };
    await expect(builtPage({ mode: "staging", plugins: [dropBanner] })).rejects.toThrow("banner");
  });

  it("removes the banner only from a release that passed the check", async () => {
    const page = await builtPage({ configFile: false, plugins: [releaseCheck(ready)] });
    expect(page).toContain('<div id="root">');
    expect(page).not.toContain("Test version");
  });
});
