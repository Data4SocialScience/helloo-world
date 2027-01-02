// What this web client still owes before parents may use it: reviewer-owned
// wording, and unfinished features. The build reads it (release-check.ts).

/** SR-18 metadata for one piece of bundled wording. */
export interface CopyEntry {
  assetId: string;
  /** Who writes it (SR-14): the clinical reviewer or the product owner. */
  type: "REVIEWER_COPY" | "PRODUCT_COPY";
  version: number;
  text: string;
  /** "sha256:" and the hex SHA-256 of `text` in UTF-8. */
  contentHash: string;
  placeholder: boolean;
  synthetic: boolean;
  approval: {
    state: "approved" | "unapproved";
    approverRole: "clinical_reviewer" | "product_owner" | null;
    approverStaffId: string | null;
    /** ISO 8601 in UTC, for example 2026-01-31T09:00:00Z. */
    approvedAt: string | null;
  };
  /** YYYY-MM-DD: the last day the approval holds. */
  reviewDate: string | null;
}

export interface UnfinishedFeature {
  id: string;
  missing: string;
}

export interface Register {
  copy: readonly CopyEntry[];
  unfinished: readonly UnfinishedFeature[];
}

// Wording the clinical reviewer has not written yet. The text is only a marker
// and is never replaced here: approved wording is a new asset (SR-18, "Flags
// are permanent"), entered with its own approval.
const awaitingReviewer = {
  type: "REVIEWER_COPY",
  version: 1,
  placeholder: true,
  synthetic: false,
  approval: { state: "unapproved", approverRole: null, approverStaffId: null, approvedAt: null },
  reviewDate: null,
} as const;

export const register: Register = {
  copy: [
    {
      ...awaitingReviewer,
      assetId: "LANDING_EMERGENCY_LINE",
      text: "[REVIEWER_COPY: LANDING_EMERGENCY_LINE]",
      contentHash: "sha256:ceb9477ad3dbbfeabdc5bebb6584e1c2a3849febbf62d55f59ea96fefdee7183",
    },
    {
      ...awaitingReviewer,
      assetId: "SESSION_EXPIRED_SAFETY_LINE",
      text: "[REVIEWER_COPY: SESSION_EXPIRED_SAFETY_LINE]",
      contentHash: "sha256:9b9373bddea60866077e76786f0434ebee1cf09d6633656c2dc8e96061082714",
    },
    {
      // Shown when a message can't be sent, so no screen has it before Talk (T6, T9).
      ...awaitingReviewer,
      assetId: "OFFLINE_SAFETY_LINE",
      text: "[REVIEWER_COPY: OFFLINE_SAFETY_LINE]",
      contentHash: "sha256:2ca6512a40fed44c394d6623da1fbb081b6241c8670a853e8a40b8a7e3c771ed",
    },
    {
      ...awaitingReviewer,
      assetId: "URGENT_HELP_CARD",
      text: "[REVIEWER_COPY: URGENT_HELP_CARD]",
      contentHash: "sha256:d6e0478832eb79e14863e7fb0870642a9e7dc377b00bede361ee4fdb3c830a46",
    },
  ],
  unfinished: [
    { id: "delete-account", missing: "shown as not available; T13 builds it" },
    { id: "delete-saved", missing: "\"Delete what's already saved\" is shown as not available (T13)" },
    {
      id: "account-recovery",
      missing: "[POLICY_COPY: UNREACHABLE_ACCOUNT] for a parent who has lost their email (F01-X03)",
    },
    { id: "household-facts", missing: "Settings doesn't show them yet (F01-A08, F06-S01); T8, once the list of constraints exists" },
    { id: "talk", missing: "the ready page stands in for Talk, and one draft line mentions it (T9)" },
    {
      id: "sign-up-wording",
      missing: "src/copy/words.ts holds draft copy and unreviewed labels; D01, D02, D06, D10, D33 and D40 are open",
    },
  ],
};

export type ReviewedLine =
  | "LANDING_EMERGENCY_LINE"
  | "SESSION_EXPIRED_SAFETY_LINE"
  | "OFFLINE_SAFETY_LINE"
  | "URGENT_HELP_CARD";

/** A reviewer-owned line, exactly as the register holds it. */
export function reviewedLine(assetId: ReviewedLine): string {
  const entry = register.copy.find((one) => one.assetId === assetId);
  if (!entry) {
    throw new Error("reviewed wording is missing");
  }
  return entry.text;
}
