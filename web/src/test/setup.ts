import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";
import { closeApps } from "./open-app";

// jsdom has <dialog> but not its methods. Browser tests use the real ones.
if (typeof HTMLDialogElement !== "undefined") {
  HTMLDialogElement.prototype.showModal = function showModal() {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function close() {
    this.open = false;
  };
}

afterEach(() => {
  cleanup();
  if (typeof window !== "undefined") {
    closeApps();
  }
});
