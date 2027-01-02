// One tab, one unfinished reason. Never store a decision or use browser storage.
let owner = "";
const drafts = new Map<string, unknown>();
export function restore<T>(key: string, fallback?: T): T | undefined {
  return (drafts.get(key) as T | undefined) ?? fallback;
}
export function retain(key: string, value?: unknown) {
  if (value === undefined) drafts.delete(key);
  else if (owner) drafts.set(key, value);
}
export function hasDrafts() {
  return drafts.size > 0;
}
let unfinished: { key: string; text: string } | undefined;

export function clearDrafts() {
  drafts.clear();
}
export function clearUnsent() {
  owner = "";
  drafts.clear();
  unfinished = undefined;
}
export function verified(subject: string, staffId: string) {
  const identity = JSON.stringify([subject, staffId]);
  if (owner !== identity) clearUnsent();
  owner = identity;
}
export function remember(key: string, text: string) {
  if (owner) unfinished = text ? { key, text } : undefined;
}
export function recall(key: string) {
  return unfinished?.key === key ? unfinished.text : "";
}
