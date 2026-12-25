import { render, screen } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FAKE_SIGN_IN } from "../sign-in/settings";
import { createApp } from "./App";
import { routes } from "./routes";

const CANARY = "Nickname-Canary";

// What a fault in any page would do. The error holds a nickname.
function Broken(): never {
  throw new Error(`Cannot read ${CANARY}`);
}

describe("a page that fails", () => {
  const logged: unknown[] = [];

  beforeEach(() => {
    logged.length = 0;
    for (const level of ["error", "warn", "log"] as const) {
      vi.spyOn(console, level).mockImplementation((...parts: unknown[]) => {
        logged.push(...parts);
      });
    }
    const [root] = routes;
    const broken = [{ ...root, children: [{ path: "broken", Component: Broken }] }] as typeof routes;
    const router = createMemoryRouter(broken, { initialEntries: ["/broken"] });
    const app = createApp({ settings: FAKE_SIGN_IN, createRouter: () => router });
    // main.tsx gives React the same silence; React itself logs errors otherwise.
    render(app.view, { onCaughtError: () => undefined });
  });

  it("shows our own calm page, never the error", async () => {
    await screen.findByRole("heading", { level: 1, name: "Something went wrong" });
    expect(screen.getByRole("link", { name: "Start again" })).toBeDefined();
    expect(document.documentElement.outerHTML).not.toContain(CANARY);
    expect(document.body.textContent).not.toMatch(/Unexpected Application Error|at Broken/);
  });

  it("logs nothing of the error", () => {
    const words = logged.map((part) => (part instanceof Error ? part.message : String(part)));
    expect(words.join()).not.toContain(CANARY);
  });
});
