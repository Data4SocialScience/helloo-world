import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { examples, uuid } from "../../browser-tests/staff/examples";
import type { Api } from "./api";
import { clearUnsent, restore, verified } from "./unsent";
import { CardFieldsEditor, checklist, dependencyChecks, structuralErrors } from "./card-fields";

function sample() {
  const card = examples()[0];
  const question = card?.questions[0];
  const claim = card?.fields.claims[0];
  const condition = card?.fields.conditions[0];
  if (!card || !question || !claim || !condition) throw Error("Synthetic fixture missing");
  card.fields.licence = "Practice";
  return { card, fields: card.fields, question, claim, condition };
}

it("F07-AC03 names each unlocked statement and separates draft from submission requirements", () => {
  const { fields, claim } = sample();
  expect(checklist(fields)).toEqual([]);
  claim.locked = false;
  claim.kind = "caution";
  expect(structuralErrors(fields)).toEqual([]);
  expect(checklist(fields).join(" ")).toMatch(/Statement 1.*lock/i);
  claim.kind = "exclusion";
  expect(checklist(fields).join(" ")).toMatch(/Statement 1.*lock/i);
});

it("F07-X02 requires one source or a class 3 disclosure and retains unfinished passages", () => {
  const { fields, claim } = sample();
  if (!claim.evidence) throw Error("Expected evidence");
  claim.evidence.location = " ";
  expect(structuralErrors(fields).join(" ")).toMatch(/location/i);
  claim.evidence.location = "A";
  claim.uses_disclosure = true;
  expect(checklist(fields)).not.toEqual([]);
  delete claim.evidence;
  expect(checklist(fields)).toEqual([]);
  fields.disclosure = "";
  expect(checklist(fields)).not.toEqual([]);
  fields.disclosure = "[Synthetic]";
  fields.content_class = 2;
  expect(checklist(fields)).not.toEqual([]);
});

it("F07-S04 keeps referenced numbers stable and reports missing selectors and exclusion pairs", () => {
  const { fields, condition, claim } = sample();
  fields.variants.push({ variant: "less_time", conditions: [condition.number] });
  condition.exclusion = true;
  condition.caution_claim = claim.number;
  expect(structuralErrors(fields).join(" ")).toMatch(/caution/i);
  claim.kind = "caution";
  expect(structuralErrors(fields)).toEqual([]);
  fields.claims.shift();
  expect(structuralErrors(fields).join(" ")).toMatch(/caution/i);
  fields.conditions = [];
  expect(checklist(fields).join(" ")).toMatch(/condition 1/i);
});

it("F07-S05 validates the exact fact, native false, list values and review status", () => {
  const { fields, condition, question } = sample();
  const fact = question.fields.fact;
  if (!fact) throw Error("Expected fact");
  condition.kind = "safety_critical";
  fact.value_type = "boolean";
  condition.value = false;
  question.fields.options = [
    { label: "A", code: "a", value: false },
    { label: "Unknown", code: "u", value: "unknown" },
  ];
  const check = () => dependencyChecks(fields, [question], []);
  expect(check()).toEqual([]);
  condition.value = "false";
  expect(check()).not.toEqual([]);
  condition.value = false;
  question.summary.synthetic = true;
  expect(check()).not.toEqual([]);
  question.summary.synthetic = false;
  question.summary.review_date = "2001-01-01";
  expect(check()).not.toEqual([]);
  question.summary.review_date = "2099-01-01";
  condition.operator = "in";
  fact.value_type = "list";
  condition.value = ["one", "two"];
  question.fields.options = [
    { label: "A", code: "a", value: "one" },
    { label: "B", code: "b", value: "two" },
  ];
  expect(check()).toEqual([]);
  condition.value = ["one", "no"];
  expect(check()).not.toEqual([]);
  condition.value = ["one", "two"];
  fact.fact_version_id = uuid(9999);
  expect(check()).not.toEqual([]);
});

it("F07-S05 distinguishes a missing selector from a conditional general version", () => {
  const { fields, claim } = sample();
  claim.variant = "less_time";
  expect(checklist(fields).join(" ")).toMatch(/Add a selector for Less time/);
  fields.variants = [{ variant: "general", conditions: [1] }];
  expect(checklist(fields).join(" ")).toMatch(/Remove conditions from the general version/);
  expect(checklist(fields).join(" ")).toMatch(/Add an unconditional general version/);
});

it("F07-S05 blocks each missing submission requirement and preserves valid incomplete drafts", () => {
  const invalid: ((s: ReturnType<typeof sample>) => void)[] = [
    ({ fields }) => {
      fields.examples = [];
    },
    ({ fields }) => {
      fields.licence = " ";
    },
    ({ fields }) => {
      fields.variants = [];
    },
    ({ fields }) => {
      fields.variants = [{ variant: "general", conditions: [1] }];
    },
    ({ fields }) => {
      fields.variants.push({ variant: "no_cost", conditions: [] });
    },
    ({ fields }) => {
      fields.claims = [];
    },
    ({ claim }) => {
      claim.variant = "multiple_caregivers";
    },
    ({ claim }) => {
      delete claim.evidence;
    },
    ({ claim }) => {
      claim.kind = "action";
      claim.locked = false;
    },
  ];
  for (const change of invalid) {
    const s = sample();
    change(s);
    expect(structuralErrors(s.fields)).toEqual([]);
    expect(checklist(s.fields)).not.toEqual([]);
  }
});

it("F07-S04 holds malformed rows locally through editing", () => {
  const invalid: ((s: ReturnType<typeof sample>) => void)[] = [
    ({ fields }) => {
      fields.title = " ";
    },
    ({ fields }) => {
      fields.content_class = 6;
    },
    ({ fields }) => {
      fields.age_min_months = 59;
    },
    ({ fields }) => {
      fields.age_max_months = 192;
    },
    ({ fields }) => {
      fields.age_min_months = 122;
    },
    ({ fields }) => {
      fields.age_min_months = 88.5;
    },
    ({ fields }) => {
      fields.situation_version_id = "";
    },
    ({ fields }) => {
      fields.goal_template_version_id = "";
    },
    ({ fields }) => {
      fields.events.push(" ");
    },
    ({ fields }) => {
      fields.incompatible_cards.push("");
    },
    ({ fields, claim }) => {
      fields.claims.push(claim);
    },
    ({ claim }) => {
      claim.wording = " ";
    },
    ({ claim }) => {
      if (claim.evidence) claim.evidence.passage = "";
    },
    ({ claim }) => {
      if (claim.evidence) claim.evidence.source_version_id = "";
    },
    ({ fields, condition }) => {
      fields.conditions.push(condition);
    },
    ({ fields, condition }) => {
      fields.conditions.push({ ...condition, number: 2, question_version_id: uuid(450) });
    },
    ({ condition }) => {
      condition.fact_version_id = "";
    },
    ({ condition }) => {
      condition.question_version_id = "";
    },
    ({ condition }) => {
      condition.plain_words = " ";
    },
    ({ condition }) => {
      condition.operator = "exists";
    },
    ({ condition }) => {
      condition.operator = "gte";
    },
    ({ condition }) => {
      condition.operator = "in";
      condition.value = ["one"];
    },
    ({ condition }) => {
      condition.operator = "eq";
      condition.value = null;
    },
  ];
  for (const change of invalid) {
    const s = sample();
    change(s);
    expect(structuralErrors(s.fields)).not.toEqual([]);
  }
});

it("F07-S05 requires approved goal templates and matching questions", () => {
  const { fields, question, condition } = sample();
  fields.goal_template_version_id = uuid(51);
  const goal = { ...question.summary, kind: "goal_template" as const, version_id: uuid(51) };
  expect(dependencyChecks(fields, [question], [goal])).toEqual([]);
  expect(dependencyChecks(fields, [question], [])).not.toEqual([]);
  expect(dependencyChecks(fields, [], [goal])).not.toEqual([]);
  condition.kind = "safety_critical";
  for (const patch of [{ state: "draft" as const }, { placeholder: true }, { review_date: undefined }]) {
    const mismatch = { ...question, summary: { ...question.summary, ...patch } };
    expect(dependencyChecks(fields, [mismatch], [goal])).not.toEqual([]);
  }
});

it("F07-S04 failed catalog reads preserve every draft field and require an explicit retry", async () => {
  const { fields, card } = sample();
  fields.conditions = [];
  const before = structuredClone(fields);
  let available = false;
  const read = vi.fn((path: string) => {
    if (path === "catalog?kind=source") {
      if (!available) return Promise.reject(Error("Synthetic outage"));
      return Promise.resolve({ items: card.sources, next_cursor: null });
    }
    return Promise.resolve({ items: [], next_cursor: null });
  });
  const change = vi.fn();
  render(<CardFieldsEditor fields={fields} change={change} api={{ read } as unknown as Api} issues={[]} />);
  const retry = await screen.findByRole("button", { name: "Try loading sources again" });
  expect(read.mock.calls.filter(([url]) => url === "catalog?kind=source")).toHaveLength(1);
  available = true;
  fireEvent.click(retry);
  await waitFor(() => {
    expect(screen.queryByText("Try loading sources again")).toBeNull();
  });
  expect(read.mock.calls.filter(([url]) => url === "catalog?kind=source")).toHaveLength(2);
  expect(change).not.toHaveBeenCalled();
  expect(fields).toEqual(before);
});

it("F07-S04 links errors, preserves later rows after removal and keeps invalid input in view", async () => {
  verified("synthetic-session", uuid(777));
  const { fields, question, card } = sample();
  fields.examples = ["[One]", "[Two]"];
  const read = vi.fn((path: string) => {
    if (path === "assets/" + question.summary.version_id) return Promise.resolve(question);
    if (path === "catalog?kind=source") return Promise.resolve({ items: card.sources, next_cursor: null });
    if (path === "assets?kind=question")
      return Promise.resolve({ items: [question.summary], next_cursor: null });
    return Promise.resolve({ items: [], next_cursor: null });
  });
  let last = fields;
  function Draft() {
    const [current, set] = useState(fields);
    return (
      <CardFieldsEditor
        fields={current}
        change={(next) => {
          last = next;
          set(next);
        }}
        api={{ read } as unknown as Api}
        issues={[{ code: "missing_evidence", pointer: "/fields/claims/0/evidence" }]}
      />
    );
  }
  const view = render(<Draft />);
  await waitFor(() => {
    expect(read).toHaveBeenCalledWith("assets/" + question.summary.version_id);
  });
  const link = screen.getByRole("link", { name: /supporting evidence/i });
  expect(document.getElementById(link.getAttribute("href")?.slice(1) ?? "")).toBeTruthy();
  const second = screen.getByDisplayValue("[Two]");
  fireEvent.click(screen.getByRole("button", { name: "Remove example 1" }));
  expect(screen.getByDisplayValue("[Two]")).toBe(second);
  expect(last.examples).toEqual(["[Two]"]);
  const minimum = screen.getByLabelText("Minimum age in months");
  fireEvent.change(minimum, { target: { value: "7x" } });
  expect(screen.getByDisplayValue("7x")).toBe(minimum);
  expect(structuralErrors(last)).not.toEqual([]);
  view.unmount();
  verified("synthetic-session", uuid(777));
  const next = render(
    <CardFieldsEditor
      fields={last}
      change={(v) => {
        last = v;
      }}
      api={{ read } as unknown as Api}
      issues={[]}
    />,
  );
  expect(screen.getByDisplayValue("7x")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Minimum age in months"), { target: { value: "70" } });
  expect(last.age_min_months).toBe(70);
  expect(restore("editing-numbers")).toBeUndefined();
  next.unmount();
  clearUnsent();
});
