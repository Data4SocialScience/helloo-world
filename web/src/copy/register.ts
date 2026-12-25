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

export const register: Register = { copy: [], unfinished: [] };
