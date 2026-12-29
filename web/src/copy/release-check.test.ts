// @vitest-environment node
import { describe, expect, it } from "vitest";
import { register, type CopyEntry, type Register } from "./register";
import { buildProblems } from "./release-check";

/** F01-AC12's three lines, and the urgent-help card. */
const REQUIRED = [
  "LANDING_EMERGENCY_LINE",
  "SESSION_EXPIRED_SAFETY_LINE",
  "OFFLINE_SAFETY_LINE",
  "URGENT_HELP_CARD",
];

const NOW = new Date("2026-06-15T12:00:00Z");

// Synthetic: no wording here is real, and nobody approved anything.
const approved: CopyEntry = {
  assetId: "LANDING_EMERGENCY_LINE",
  type: "REVIEWER_COPY",
  version: 1,
  text: "Synthetic approved line for tests",
  contentHash: "sha256:8ef2e61581a382e2342503b953938f77d912f7e6ce0368ee8f4a116a7d18c578",
  placeholder: false,
  synthetic: false,
  approval: {
    state: "approved",
    approverRole: "clinical_reviewer",
    approverStaffId: "staff-test-1",
    approvedAt: "2026-06-01T09:00:00Z",
  },
  reviewDate: "2026-12-31",
};

/** A register that may be released, with `changes` made to its first entry. */
function registerWith(changes: Record<string, unknown> = {}): Register {
  return {
    copy: [
      { ...approved, ...changes },
      ...REQUIRED.slice(1).map((assetId) => ({ ...approved, assetId })),
    ],
    unfinished: [],
  };
}

const withApproval = (changes: Partial<CopyEntry["approval"]>) => ({
  approval: { ...approved.approval, ...changes },
});

const without = (field: string) =>
  Object.fromEntries(Object.entries(approved).filter(([name]) => name !== field));

describe("SR-18 the register", () => {
  it.each(REQUIRED)(
    "holds %s as an unapproved placeholder that shows only its marker",
    (assetId) => {
      expect(register.copy.find((entry) => entry.assetId === assetId)).toMatchObject({
        type: "REVIEWER_COPY",
        text: `[REVIEWER_COPY: ${assetId}]`,
        placeholder: true,
        approval: {
          state: "unapproved",
          approverRole: null,
          approverStaffId: null,
          approvedAt: null,
        },
      });
    },
  );

  it("lists what is still missing after sign-up and Settings", () => {
    expect(register.unfinished.map((feature) => feature.id)).toEqual([
      "delete-account",
      "delete-saved",
      "account-recovery",
      "household-facts",
      "talk",
      "sign-up-wording",
    ]);
  });
});

describe("SR-18 a release build", () => {
  it("is refused today, naming every entry that is not ready", async () => {
    const problems = (await buildProblems(register, "production", NOW)).join("\n");
    for (const id of [...REQUIRED, "delete-account", "delete-saved"]) {
      expect(problems).toContain(id);
    }
  });

  it("is allowed when every entry is approved and nothing is unfinished", async () => {
    await expect(buildProblems(registerWith(), "production", NOW)).resolves.toEqual([]);
  });

  it("is allowed on the review date itself", async () => {
    const lastDay = registerWith({ reviewDate: "2026-06-15" });
    await expect(buildProblems(lastDay, "production", NOW)).resolves.toEqual([]);
  });

  it.each([
    ["a placeholder", { placeholder: true }, "is a placeholder"],
    ["synthetic", { synthetic: true }, "is synthetic"],
    [
      "unapproved",
      withApproval({
        state: "unapproved",
        approverRole: null,
        approverStaffId: null,
        approvedAt: null,
      }),
      "is not approved",
    ],
    ["past its review date", { reviewDate: "2026-06-14" }, "is past its review date"],
    ["without a review date", { reviewDate: null }, "has no review date"],
    ["still showing a marker", { text: "[REVIEWER_COPY: X]" }, "still contains a placeholder"],
  ])("is refused when an entry is %s", async (_label, changes, reason) => {
    const problems = await buildProblems(registerWith(changes), "production", NOW);
    expect(problems).toContainEqual(expect.stringContaining(`LANDING_EMERGENCY_LINE ${reason}`));
  });

  it("is refused while a feature is unfinished", async () => {
    const unfinished = [{ id: "delete-account", missing: "not built yet" }];
    await expect(
      buildProblems({ ...registerWith(), unfinished }, "production", NOW),
    ).resolves.toEqual(["delete-account is unfinished: not built yet"]);
  });

  it.each(["production", "development", "test", "Staging", "staging ", "preview", ""])(
    'treats mode "%s" as a release',
    async (mode) => {
      await expect(buildProblems(register, mode, NOW)).resolves.not.toEqual([]);
    },
  );
});

describe("SR-18 the test version", () => {
  it("may hold today's placeholders and unfinished features", async () => {
    await expect(buildProblems(register, "staging", NOW)).resolves.toEqual([]);
  });
});

// "Missing or malformed metadata fails validation everywhere" (SR-18).
describe.each(["production", "staging"])("SR-18 malformed metadata in a %s build", (mode) => {
  it.each([
    "type",
    "version",
    "text",
    "contentHash",
    "placeholder",
    "synthetic",
    "approval",
    "reviewDate",
  ])("is refused when %s is missing", async (field) => {
    const valid = registerWith();
    const damaged = { ...valid, copy: [without(field), ...valid.copy.slice(1)] };
    const problems = await buildProblems(damaged, mode, NOW);
    expect(problems).toContainEqual(
      expect.stringMatching(new RegExp(`^LANDING_EMERGENCY_LINE .*${field}`)),
    );
  });

  it.each([
    ["an unknown type", { type: "POLICY_COPY" }, "type"],
    ["version 0", { version: 0 }, "version"],
    ["empty text", { text: " " }, "text"],
    ["a flag that is not true or false", { placeholder: "no" }, "placeholder"],
    ["text changed since it was approved", { text: "Changed" }, "contentHash"],
    ["a review date that does not exist", { reviewDate: "2026-02-30" }, "reviewDate"],
    ["an unknown approval state", { approval: { ...approved.approval, state: "ok" } }, "state"],
    ["no approver", withApproval({ approverStaffId: null }), "approverStaffId"],
    ["the wrong approver", withApproval({ approverRole: "product_owner" }), "approverRole"],
    ["no approval time", withApproval({ approvedAt: null }), "approvedAt"],
    ["a future approval", withApproval({ approvedAt: "2026-06-16T09:00:00Z" }), "approvedAt"],
    ["an approver but no approval", withApproval({ state: "unapproved" }), "approval"],
    ["an approved placeholder", { placeholder: true }, "cannot be approved"],
    ["approved synthetic text", { synthetic: true }, "cannot be approved"],
  ])("is refused for %s", async (_label, changes, reason) => {
    const problems = await buildProblems(registerWith(changes), mode, NOW);
    expect(problems).toContainEqual(
      expect.stringMatching(new RegExp(`^LANDING_EMERGENCY_LINE .*${reason}`)),
    );
  });

  it.each(REQUIRED)("F01-AC12 is refused when %s is not in the register", async (assetId) => {
    const valid = registerWith();
    const copy = valid.copy.filter((entry) => entry.assetId !== assetId);
    await expect(buildProblems({ ...valid, copy }, mode, NOW)).resolves.toEqual([
      `${assetId} is missing from the register`,
    ]);
  });

  it("is refused when two entries share an id", async () => {
    const valid = registerWith();
    await expect(
      buildProblems({ ...valid, copy: [...valid.copy, approved] }, mode, NOW),
    ).resolves.toEqual(["LANDING_EMERGENCY_LINE is in the register twice"]);
  });

  it.each([
    ["nothing", undefined],
    ["no lists", {}],
    ["an entry that is not an object", { copy: [null], unfinished: [] }],
    ["an entry with no id", { copy: [without("assetId")], unfinished: [] }],
    ["an unfinished feature with no id", { ...registerWith(), unfinished: [{}] }],
  ])("is refused when the register holds %s", async (_label, damaged) => {
    await expect(buildProblems(damaged, mode, NOW)).resolves.not.toEqual([]);
  });
});
