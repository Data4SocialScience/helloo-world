import { expect, it } from "vitest";
import { examples, reviewer, uuid } from "../../browser-tests/staff/examples";
import { mergeFields, validSave, assetMoves, effective } from "./writing";
import { complete, matchingReceipt } from "./intake";
import type { Schema } from "./policy";

it("F07-AC03 AC04 rejects a stale, wrong-target or late overwritten save", () => {
  const card = examples()[0];
  if (!card) throw Error();
  card.summary.state = "draft";
  const base = structuredClone(card);
  expect(validSave(base, card, card.fields)).toBe(false);
  card.summary.revision++;
  expect(validSave(base, card, card.fields)).toBe(true);
  for (const delta of [{ state: "in_review" as const }, { hash: "bad" }, { revision: 2.5 }]) {
    expect(validSave(base, { ...card, summary: { ...card.summary, ...delta } }, card.fields)).toBe(false);
  }
  expect(validSave(base, { ...card, saved_at: "" }, card.fields)).toBe(false);
  expect(validSave(base, card, { ...card.fields, title: "Another" })).toBe(false);
  card.summary.version_id = uuid(987);
  expect(validSave(base, card, card.fields)).toBe(false);
});
it("F07-S04 replays only chosen groups including deletions", () => {
  expect(
    mergeFields({ title: "other", notes: "removed", events: ["new"] }, { title: "mine", events: [] }, [
      "notes",
      "title",
    ]),
  ).toEqual({ title: "mine", events: ["new"] });
});
it("F07-AC13 checks global and exact switches separately", () => {
  const target = { scope: "card" as const, version_id: uuid(12) };
  const entry = { target, sequence: 1, enabled: true };
  expect(effective([entry], target)).toBe(true);
  expect(effective([{ ...entry, enabled: false }], target)).toBe(false);
  expect(effective([entry], { ...target, scope: "question" })).toBe(false);
  expect(
    effective(
      [
        { ...entry, target: { scope: "global" } },
        { ...entry, enabled: false },
      ],
      target,
    ),
  ).toBe(true);
});
it("F07-S14 checks asset role, contribution and flags even if the action appears", () => {
  const asset = examples()[0]?.questions[0];
  if (!asset) throw Error();
  Object.assign(asset.summary, {
    state: "in_review",
    required_role: "clinical_reviewer",
    synthetic: false,
    placeholder: false,
  });
  asset.actions = ["approve"];
  asset.contributors = [];
  expect(assetMoves(asset, reviewer)).toContain("approve");
  for (const delta of [{ state: "draft" as const }, { kind: "rule" as const }, { placeholder: true }]) {
    expect(assetMoves({ ...asset, summary: { ...asset.summary, ...delta } }, reviewer)).toEqual([]);
  }
  expect(assetMoves({ ...asset, issues: [{ pointer: "/fields", code: "dependency" }] }, reviewer)).toEqual(
    [],
  );
  expect(assetMoves(asset, { ...reviewer, roles: ["publisher"] })).toEqual([]);
  asset.contributors = [reviewer.staff_id];
  expect(assetMoves(asset, reviewer)).toEqual([]);
  asset.contributors = [];
  asset.summary.synthetic = true;
  expect(assetMoves(asset, reviewer)).toEqual([]);
});
it("F07-AC17 AC22 rejects partial, duplicate, blocked and mismatched import results", () => {
  const a = { card_id: uuid(1), version: 1, fingerprint: "a".repeat(64) };
  const b = { ...a, card_id: uuid(2) };
  const check: Schema["FileCheck"] = {
    ready: [a],
    held: [b],
    blocked: [],
    omitted: [],
    unchanged: [],
    issues: [],
    fingerprint: a.fingerprint,
  };
  expect(complete([a, b], check)).toBe(true);
  expect(complete([a, b], { ...check, omitted: [b] })).toBe(false);
  expect(complete([a, b], { ...check, fingerprint: "bad" })).toBe(false);
  expect(complete([a, b], { ...check, held: [{ ...b, version: 2 }] })).toBe(false);
  expect(complete([a, b], { ...check, held: [a] })).toBe(false);
  expect(complete([a, b], { ...check, held: [] })).toBe(false);
  expect(complete([a, b], { ...check, blocked: [a] })).toBe(false);
  expect(complete([a, b], { ...check, issues: [{ code: "invalid", pointer: "/" }] })).toBe(false);
  const receipt = {
    receipt_id: uuid(3),
    fingerprint: a.fingerprint,
    author_id: reviewer.staff_id,
    committed_at: new Date().toISOString(),
    items: [a, b].map((source) => ({
      source,
      card_id: source.card_id,
      version_id: source.card_id,
      outcome: "created" as const,
      held_at_import: source === b,
    })),
  };
  expect(matchingReceipt(receipt, reviewer, uuid(3), check)).toBe(true);
  for (const delta of [
    { author_id: uuid(81) },
    { fingerprint: "c".repeat(64) },
    { committed_at: "invalid" },
  ]) {
    expect(matchingReceipt({ ...receipt, ...delta }, reviewer, uuid(3), check)).toBe(false);
  }
  for (const delta of [
    { version_id: "bad" },
    { card_id: "bad" },
    { held_at_import: false },
    { outcome: "unchanged" as const },
  ]) {
    expect(
      matchingReceipt(
        { ...receipt, items: receipt.items.map((i) => ({ ...i, ...delta })) },
        reviewer,
        uuid(3),
        check,
      ),
    ).toBe(false);
  }
  expect(matchingReceipt(receipt, reviewer, uuid(4), check)).toBe(false);
  expect(matchingReceipt({ ...receipt, items: [] }, reviewer, uuid(3), check)).toBe(false);
});
