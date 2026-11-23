import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { App } from "./App";

// T1 deliverable 5: an empty React app with no product screens.
describe("App (T1 empty shell)", () => {
  it("renders one main landmark with the product name as its only heading", () => {
    render(<App />);

    const main = screen.getByRole("main");
    expect(main).toBeDefined();
    const headings = screen.getAllByRole("heading");
    expect(headings).toHaveLength(1);
    expect(headings[0]?.textContent).toBe("Parvarish");
    expect(main.contains(headings[0] ?? null)).toBe(true);
  });

  it("has no links, buttons, forms or inputs: no product screen exists yet", () => {
    const { container } = render(<App />);

    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(container.querySelectorAll("form, input, textarea, select")).toHaveLength(0);
  });
});
