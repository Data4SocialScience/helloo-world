import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { examples } from "../../browser-tests/staff/examples";
import { Changes } from "./compare";

it("F07-S06 shows only the answers added or removed from a set", () => {
  const [card, older] = examples();
  if (!card || !older) throw Error("Missing practice records");
  for (const item of [card, older]) {
    const rule = item.fields.conditions[0];
    const options = item.questions[0]?.fields.options;
    if (!rule || !options) throw Error("Missing question");
    rule.operator = "in";
    rule.value = ["one", item === older ? "unknown" : "two"];
    options.push({ code: "second", label: "[Option B]", value: "two" });
  }
  render(<Changes older={older} card={card} />);
  expect(screen.queryByText(/Removed 0/)).toBeNull();
  const row = screen.getByText("Condition 1 · Changed").closest("article");
  if (!row) throw Error("Missing comparison");
  const change = within(row);
  expect(change.getByText("Removed").closest("details")).toBeNull();
  expect(change.getByText("Unknown").closest("details")).toBeNull();
  expect(change.getByText("Added").closest("details")).toBeNull();
  expect(change.getByText("[Option B]").closest("details")).toBeNull();
  expect(change.queryByText(/Option A/)).toBeNull();
});
