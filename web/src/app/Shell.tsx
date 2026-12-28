import { useLayoutEffect, useRef, type MouseEvent } from "react";
import { SignInPrompt } from "../features/sign-in/SignInPrompt";
import { Navigate, Outlet, useLocation } from "react-router";
import { useAccount, useAccountState } from "../account/use-account";
import { WORDS } from "../copy/words";
import { Button } from "../ui/controls";
import { PRODUCT_NAME } from "./Page";
import { placeFor } from "./places";
import { Checking, Unavailable } from "./Waiting";

/** What every page shares: the skip link, the top bar, and one column of content. */
export function Shell() {
  const main = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  const state = useAccountState();
  const { status } = state;
  const account = useAccount();
  const shown = useRef({ pathname, status });

  // AX-01: a new page starts at its heading, as a page load would, so keyboard
  // and screen-reader users are not left where the old page was. The first
  // page is left to the browser. As the page is drawn, as in Page.
  useLayoutEffect(() => {
    const before = shown.current;
    shown.current = { pathname, status };
    const isBack = before.status === "unavailable" && status !== "unavailable";
    if (before.pathname !== pathname || isBack) {
      main.current?.querySelector("h1")?.focus();
    }
  }, [pathname, status]);

  // Focus moves here in code so that the web address and Back stay unchanged.
  const skipToMain = (event: MouseEvent) => {
    event.preventDefault();
    main.current?.focus();
  };

  return (
    <>
      <a className="button skip-link" href="#main" onClick={skipToMain}>
        Skip to main content
      </a>
      {pathname !== "/" && (
        <header>
          <p className="wordmark">{PRODUCT_NAME}</p>
          {status === "ready" && (
            <Button kind="quiet" onClick={() => void account.signOut()}>
              {WORDS.signOut}
            </Button>
          )}
        </header>
      )}
      <main id="main" ref={main} tabIndex={-1}>
        <Outlet />
      </main>
      {status === "ready" && state.ended && (
        <SignInPrompt ended={state.ended} email={state.who.email} />
      )}
    </>
  );
}

/** Pages that need a signed-in parent, who may be needed elsewhere first. */
export function ParentPages() {
  const state = useAccountState();
  const { pathname } = useLocation();
  if (state.status === "checking") {
    return <Checking />;
  }
  if (state.status === "unavailable") {
    return <Unavailable />;
  }
  if (state.status === "nobody") {
    return <Navigate to="/sign-in" replace state={{ returnTo: pathname }} />;
  }
  const place = placeFor(state.session, pathname);
  if (place !== pathname) {
    // One for each page it leaves: the same one would not go to `place` twice, and
    // a second redirect to it, right after the first, would leave the page empty.
    return <Navigate key={pathname} to={place} replace />;
  }
  return <Outlet key={state.who.id} />;
}
