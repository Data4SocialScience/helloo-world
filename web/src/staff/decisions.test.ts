import { it, expect } from "vitest";
import { allowed, guard } from "./policy";
import { examples, reviewer } from "../../browser-tests/staff/examples";

it("F07-AC04 AC21 AC24 restricts approval without blocking independent publication or withdrawal", () => {
  const cards = examples();
  const find = (title: string) => cards.find((c) => c.summary.title === title && c.summary.version === 2);
  const first = find("Amber");
  const live = find("Slate");
  const ready = find("Copper");
  if (!first || !live || !ready) throw Error("Missing practice case");
  expect(allowed(first, reviewer)).toContain("approve");
  expect(allowed({ ...first, contributors: [reviewer.staff_id] }, reviewer)).not.toContain("approve");
  expect(allowed({ ...first, summary: { ...first.summary, held: true } }, reviewer)).not.toContain("approve");
  expect(allowed({ ...first, summary: { ...first.summary, synthetic: true } }, reviewer)).not.toContain(
    "approve",
  );
  expect(allowed(first, { ...reviewer, review_classes: [] })).not.toContain("approve");
  expect(allowed({ ...live, summary: { ...live.summary, held: true } }, reviewer)).toContain("withdraw");
  expect(allowed({ ...ready, contributors: [reviewer.staff_id] }, reviewer)).toContain("publish");
  expect(
    allowed({ ...ready, contributors: [reviewer.staff_id], approved_by: reviewer.staff_id }, reviewer),
  ).not.toContain("publish");
  expect(guard(first.summary)).toEqual({
    version_id: first.summary.version_id,
    revision: 1,
    state: "in_review",
    hash: first.summary.hash,
  });
});

it("F07-AC03 X02 X05 incomplete evidence or a missing question cannot offer approval", () => {
  const card = examples()[0];
  if (!card) throw Error("Missing case");
  expect(allowed({ ...card, sources: [] }, reviewer)).not.toContain("approve");
  expect(allowed({ ...card, questions: [] }, reviewer)).not.toContain("approve");
  expect(allowed({ ...card, actions: [] }, reviewer)).toEqual([]);
  expect(allowed(card, { ...reviewer, roles: ["author"] })).toEqual([]);
});

it("F07-AC21 AC13 AC07 contributor, role, flag and publication checks are independent", () => {
  const cards = examples();
  const held = cards.find(c => c.summary.title === "Cedar");
  const ready = cards.find(c => c.summary.title === "Copper");
  const card = cards[0];
  if (!held || !ready || !card)
    throw Error();
  expect(allowed(held, reviewer)).toContain("lift_hold");
  expect(allowed({ ...held, contributors: [reviewer.staff_id] }, reviewer)).not.toContain("lift_hold");
  expect(allowed({ ...card, summary: { ...card.summary, placeholder: true } }, reviewer)).not.toContain("approve");
  expect(allowed(card, { ...reviewer, roles: ["reviewer"] })).toEqual([]);
  expect(allowed(ready, { ...reviewer, roles: ["clinical_reviewer"] })).not.toContain("publish");
  expect(allowed({ ...ready, approver_role: "reviewer" }, reviewer)).not.toContain("publish");
  for (const delta of [{ review_date: "2000-01-01" }, { serving_version_id: card.summary.version_id }, { placeholder: true }]) {
    expect(allowed({ ...ready, summary: { ...ready.summary, ...delta } }, reviewer)).not.toContain("publish");
  }
});
