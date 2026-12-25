import type { ReactElement } from "react";
import type { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { createAccount } from "../account/account";
import { AccountContext } from "../account/use-account";
import type { SignInSettings } from "../sign-in/settings";
import { createSignIn } from "../sign-in/sign-in";
import { noteFault } from "./faults";

export interface AppOptions {
  settings: SignInSettings;
  router: ReturnType<typeof createMemoryRouter>;
}

export interface App {
  view: ReactElement;
  close: () => void;
}

/** The whole app, for one browser tab. */
export function createApp({ settings, router }: AppOptions): App {
  const signIn = createSignIn(settings);
  const account = createAccount({
    signIn,
    goTo: (path) => router.navigate(path, { replace: true }),
    reload: () => {
      window.location.reload();
    },
  });
  return {
    view: (
      <AccountContext value={account}>
        {/* No transitions: an address must never be drawn later than the account it
            belongs to, or a page would show for the wrong one. */}
        <RouterProvider router={router} onError={noteFault} useTransitions={false} />
      </AccountContext>
    ),
    close: () => {
      signIn.close();
    },
  };
}
