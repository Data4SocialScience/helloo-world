import { useEffect, useRef, type MouseEvent } from "react";
import { Outlet, useLocation } from "react-router";

/** What every page shares: the skip link, and one column of main content. */
export function Shell() {
  const main = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  const shownPath = useRef(pathname);

  // AX-01: a new page starts at its heading, as a page load would, so keyboard
  // and screen-reader users are not left where the old page was. The first
  // page is left to the browser.
  useEffect(() => {
    if (shownPath.current !== pathname) {
      shownPath.current = pathname;
      main.current?.querySelector("h1")?.focus();
    }
  }, [pathname]);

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
      <main id="main" ref={main} tabIndex={-1}>
        <Outlet />
      </main>
    </>
  );
}
