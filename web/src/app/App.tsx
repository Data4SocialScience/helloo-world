import type { ReactElement } from "react";
import type { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import type { SignInSettings } from "../sign-in/settings";

export interface AppOptions {
  settings: SignInSettings;
  router: ReturnType<typeof createMemoryRouter>;
}

export interface App {
  view: ReactElement;
  close: () => void;
}

export function createApp({ router }: AppOptions): App {
  return { view: <RouterProvider router={router} />, close: () => undefined };
}
