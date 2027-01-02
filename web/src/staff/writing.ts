import { AccessInterrupted, Failure, type Api } from "./api";
import { guard, issueText, type Detail, type Schema, type Staff } from "./policy";

export type Asset = Schema["ReviewDetail"];
export type RecordDetail = Detail | Asset;
export type Fields = RecordDetail["fields"];
export type Context = { api: Api; staff: Staff };
export const uuidPattern = /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i;
export const digest = /^[\da-f]{64}$/;
export function same(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b))
    return false;
  const x = a as Record<string, unknown>,
    y = b as Record<string, unknown>;
  return [...new Set([...Object.keys(x), ...Object.keys(y)])].every((k) => same(x[k], y[k]));
}
export function mergeFields<T extends object>(current: T, mine: Partial<T>, selected: string[]): T {
  const result = { ...current };
  for (const key of selected as (keyof T)[]) {
    if (mine[key] === undefined) Reflect.deleteProperty(result, key);
    else result[key] = mine[key];
  }
  return result;
}
export function validRecord(d: RecordDetail, id: string) {
  return (
    uuidPattern.test(id) &&
    d.summary.version_id === id &&
    digest.test(d.summary.hash) &&
    Number.isSafeInteger(d.summary.revision) &&
    Array.isArray(d.actions) &&
    Array.isArray(d.history) &&
    !!d.saved_at &&
    !!d.fields
  );
}
export function validSave(base: RecordDetail, result: RecordDetail, fields: Fields) {
  return (
    validRecord(result, base.summary.version_id) &&
    result.summary.state === "draft" &&
    result.summary.revision === base.summary.revision + 1 &&
    same(fields, result.fields)
  );
}
export function assetMoves(d: Asset, staff: Staff) {
  const s = d.summary;
  if (s.kind === "rule") return [];
  return d.actions.filter((action) => {
    if (action === "submit") return s.state === "draft" && staff.roles.includes("author");
    if (action === "return_to_draft")
      return (
        s.state === "approved" &&
        !d.dependent_versions.length &&
        (staff.roles.includes("publisher") || staff.roles.includes(s.required_role))
      );
    if (s.state !== "in_review" || !staff.roles.includes(s.required_role)) return false;
    return (
      action === "request_changes" ||
      (action === "approve" &&
        !s.placeholder &&
        !s.synthetic &&
        !d.contributors.includes(staff.staff_id) &&
        !d.issues.length)
    );
  });
}
export function effective(rows: Schema["AccessEntry"][], target: Schema["AccessTarget"]) {
  return rows.some((r) => r.enabled && (r.target.scope === "global" || same(r.target, target)));
}
export function refusal(e: unknown) {
  if (e instanceof AccessInterrupted) return "Access changed. Nothing sent. Refresh before continuing.";
  if (!(e instanceof Failure)) return "";
  if (e.status === 409)
    return e.reused
      ? "This reference was already used for different data. Stop and check the record."
      : "The saved record changed. Reload and compare before trying again.";
  if (e.status === 400) return "Refused. Check required fields and their formats.";
  if (e.status === 404) return "Record unavailable. Check the selected references.";
  if (e.status === 413) return "Too large. Reduce the input and check again.";
  if (e.status === 422)
    return e.issues.map((i) => issueText(i) + " " + i.pointer).join(" ") || "Refused. Check the fields.";
  return "";
}
export const unknownResult = "We couldn’t confirm the result. Check the saved record before deciding again.";
export async function loadRecord(api: Api, resource: string, id: string) {
  if (!uuidPattern.test(id)) throw new Failure(404);
  const data = resource === "cards" ? await api.detail(id) : await api.read<Asset>("assets/" + id);
  if (!validRecord(data, id)) throw new Failure();
  return data;
}
export function unchanged(a: RecordDetail, b: RecordDetail) {
  return (
    same(guard(a.summary), guard(b.summary)) &&
    same(a.fields, b.fields) &&
    same(a.actions, b.actions) &&
    same(a.contributors, b.contributors) &&
    same(a.issues, b.issues) &&
    ("dependent_versions" in a && "dependent_versions" in b
      ? same(a.dependent_versions, b.dependent_versions)
      : "sources" in a &&
        "sources" in b &&
        same(a.sources, b.sources) &&
        same(a.questions, b.questions) &&
        same(a.holds, b.holds))
  );
}
