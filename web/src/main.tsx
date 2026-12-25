import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter } from "react-router";
import { createApp } from "./app/App";
import { noteFault, silenceRawFaults } from "./app/faults";
import { routes } from "./app/routes";
import "./ui/base.css";

const rootElement = document.getElementById("root");
if (rootElement === null) {
  throw new Error("index.html has no #root element");
}
silenceRawFaults();

// Both settings are checked when the app is built (sign-in-settings.plugin.ts).
const settings = {
  address: import.meta.env.VITE_SIGN_IN_ADDRESS,
  key: import.meta.env.VITE_SIGN_IN_KEY,
};
// The app reads and clears a return from Google before the router sees the address.
const app = createApp({ settings, createRouter: () => createBrowserRouter(routes) });

// The router's own boundary shows the error page, and React must not print faults.
createRoot(rootElement, {
  onCaughtError: () => undefined,
  onUncaughtError: noteFault,
  onRecoverableError: noteFault,
}).render(<StrictMode>{app.view}</StrictMode>);
