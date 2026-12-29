// Decides whether the web client may be built (SR-18, "Build check"). It fails
// closed: whatever it does not recognise is a problem.
import type { CopyEntry } from "./register";

/** The only mode that may build with placeholders. Every other one is a release. */
export const TEST_MODE = "staging";

/** Wording the client cannot ship without, so deleting an entry never passes. */
const REQUIRED_COPY = [
  "LANDING_EMERGENCY_LINE",
  "SESSION_EXPIRED_SAFETY_LINE",
  "OFFLINE_SAFETY_LINE",
  "URGENT_HELP_CARD",
];

/** SR-18, "Approval role". */
const APPROVER_FOR: Record<CopyEntry["type"], CopyEntry["approval"]["approverRole"]> = {
  REVIEWER_COPY: "clinical_reviewer",
  PRODUCT_COPY: "product_owner",
};

const PLACEHOLDER_MARKER = /\[(REVIEWER|PRODUCT|POLICY)_COPY\b|PLACEHOLDER/;

type Fields = Record<string, unknown>;

interface Problems {
  /** Wrong metadata: stops every build, the test version included. */
  malformed: string[];
  /** Honest but unfinished: stops a release only. */
  notReady: string[];
}

const isFields = (value: unknown): value is Fields =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const isText = (value: unknown): value is string =>
  typeof value === "string" && value.trim() !== "";

/** A real calendar day written YYYY-MM-DD. */
function isDay(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }
  const day = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(day.getTime()) && day.toISOString().startsWith(value);
}

/** A time written YYYY-MM-DDThh:mm:ssZ that has already happened. */
const isPastTime = (value: unknown, now: Date) =>
  typeof value === "string" &&
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value) &&
  isDay(value.slice(0, 10)) &&
  new Date(value) <= now;

async function hashOf(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  const hex = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0"));
  return `sha256:${hex.join("")}`;
}

function checkApproval(entry: Fields, now: Date): Problems {
  const { approval } = entry;
  if (!isFields(approval)) {
    return { malformed: ["has no valid approval"], notReady: [] };
  }
  const { state, approverRole, approverStaffId, approvedAt } = approval;
  if (state === "unapproved") {
    const isBlank = approverRole === null && approverStaffId === null && approvedAt === null;
    return {
      malformed: isBlank ? [] : ["is unapproved, so its other approval fields must be null"],
      notReady: ["is not approved"],
    };
  }
  if (state !== "approved") {
    return { malformed: ["has no valid approval state"], notReady: [] };
  }
  const malformed: string[] = [];
  if (approverRole !== APPROVER_FOR[entry.type as CopyEntry["type"]]) {
    malformed.push("has the wrong approverRole for its type");
  }
  if (!isText(approverStaffId)) {
    malformed.push("has no approverStaffId");
  }
  if (!isPastTime(approvedAt, now)) {
    malformed.push("has no valid approvedAt time in the past");
  }
  if (entry.placeholder === true || entry.synthetic === true) {
    malformed.push("is a placeholder or synthetic, which cannot be approved");
  }
  return { malformed, notReady: [] };
}

async function checkEntry(entry: Fields, now: Date): Promise<Problems> {
  const { type, version, text, contentHash, placeholder, synthetic, reviewDate } = entry;
  const { malformed, notReady } = checkApproval(entry, now);

  if (typeof type !== "string" || !Object.hasOwn(APPROVER_FOR, type)) {
    malformed.push("has no valid type");
  }
  if (!Number.isInteger(version) || (version as number) < 1) {
    malformed.push("has no valid version");
  }
  if (!isText(text)) {
    malformed.push("has no text");
  } else if (contentHash !== (await hashOf(text))) {
    malformed.push(`has a contentHash that does not match its text (${await hashOf(text)})`);
  }
  if (!isText(contentHash)) {
    malformed.push("has no contentHash");
  }
  if (typeof placeholder !== "boolean") {
    malformed.push("does not say whether it is a placeholder");
  }
  if (typeof synthetic !== "boolean") {
    malformed.push("does not say whether it is synthetic");
  }
  if (reviewDate !== null && !isDay(reviewDate)) {
    malformed.push("has no valid reviewDate");
  }

  if (placeholder === true) {
    notReady.push("is a placeholder");
  }
  if (synthetic === true) {
    notReady.push("is synthetic");
  }
  if (placeholder === false && isText(text) && PLACEHOLDER_MARKER.test(text)) {
    notReady.push("still contains a placeholder marker");
  }
  if (reviewDate === null) {
    notReady.push("has no review date");
  } else if (isDay(reviewDate) && reviewDate < now.toISOString().slice(0, 10)) {
    notReady.push("is past its review date");
  }
  return { malformed, notReady };
}

async function checkRegister(register: unknown, now: Date): Promise<Problems> {
  if (!isFields(register) || !Array.isArray(register.copy) || !Array.isArray(register.unfinished)) {
    return { malformed: ["the register has no copy list or no unfinished list"], notReady: [] };
  }
  const all: Problems = { malformed: [], notReady: [] };
  const seen = new Set<string>();

  for (const entry of register.copy as unknown[]) {
    if (!isFields(entry) || !isText(entry.assetId)) {
      all.malformed.push("a copy entry has no assetId");
      continue;
    }
    const { assetId } = entry;
    if (seen.has(assetId)) {
      all.malformed.push(`${assetId} is in the register twice`);
    }
    seen.add(assetId);
    const { malformed, notReady } = await checkEntry(entry, now);
    all.malformed.push(...malformed.map((problem) => `${assetId} ${problem}`));
    all.notReady.push(...notReady.map((problem) => `${assetId} ${problem}`));
  }
  for (const assetId of REQUIRED_COPY) {
    if (!seen.has(assetId)) {
      all.malformed.push(`${assetId} is missing from the register`);
    }
  }
  for (const feature of register.unfinished as unknown[]) {
    if (isFields(feature) && isText(feature.id) && isText(feature.missing)) {
      all.notReady.push(`${feature.id} is unfinished: ${feature.missing}`);
    } else {
      all.malformed.push("an unfinished feature has no id or does not say what is missing");
    }
  }
  return all;
}

/**
 * Why this register may not be built in this mode; empty when it may. Takes
 * `unknown` because a cast or a generated file can get past the compiler.
 */
export async function buildProblems(
  register: unknown,
  mode: string,
  now: Date,
): Promise<string[]> {
  const { malformed, notReady } = await checkRegister(register, now);
  return mode === TEST_MODE ? malformed : [...malformed, ...notReady];
}
