import { render, screen, waitFor } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it } from "vitest";
import { routes } from "./routes";

function open(address: string) {
  render(<RouterProvider router={createMemoryRouter(routes, { initialEntries: [address] })} />);
}

beforeEach(() => {
  document.title = "";
});

describe("home", () => {
  it("shows only the product name: no product screen exists yet", () => {
    open("/");

    const main = screen.getByRole("main");
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Parvarish"]);
    expect(main.textContent).toBe("Parvarish");
    expect(document.querySelectorAll("form, input, textarea, select, button")).toHaveLength(0);
  });

  it("titles the document with the product name", () => {
    open("/");
    expect(document.title).toBe("Parvarish");
  });
});

describe("an address that does not exist", () => {
  it("says so, in the heading and the document title", () => {
    open("/no-such-page");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Page not found");
    expect(document.title).toBe("Page not found | Parvarish");
  });

  it("does not repeat the address, which could hold something private", () => {
    open("/private-canary");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Page not found");
    expect(document.documentElement.outerHTML).not.toContain("private-canary");
  });
});

describe("AX-01 moving between pages", () => {
  it("moves focus to the new page's heading and changes the title", async () => {
    open("/no-such-page");
    await userEvent.click(screen.getByRole("link", { name: "Go to the home page" }));

    const heading = await screen.findByRole("heading", { level: 1, name: "Parvarish" });
    await waitFor(() => {
      expect(document.activeElement).toBe(heading);
    });
    expect(document.title).toBe("Parvarish");
  });

  it("starts Tab at a link that skips to the main content", async () => {
    open("/");
    // The first page leaves focus alone, so Tab starts at the top.
    expect(document.activeElement).toBe(document.body);
    await userEvent.tab();
    expect(document.activeElement?.textContent).toBe("Skip to main content");
  });
});
