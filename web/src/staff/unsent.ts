// One tab, one unfinished reason. Never store a decision or use browser storage.
let owner = "";
let unfinished: { key: string; text: string } | undefined;

export function clearUnsent() {
  owner = "";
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
