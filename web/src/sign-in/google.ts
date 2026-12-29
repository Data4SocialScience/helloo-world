// Going to Google and coming back to our one return page. No Google script
// runs here: the browser leaves for the sign-in service's address, and returns.

import { knownReturnPage } from "../app/places";

export const GOOGLE_RETURN_PAGE = "/sign-in/google";

/** What the return page needs, kept for this tab only and removed on return. */
const RETURN_TO = "parvarish-return-to";
const IN_WINDOW = "window";

/** What came back from Google. None of its own text is kept. */
export interface GoogleReturn {
  result: "code" | "cancelled" | "failed";
  code?: string;
  returnTo: string;
  /** This page is the separate window that the session-expired prompt opened. */
  inWindow: boolean;
}

/**
 * Reads the return page's address, and clears it at once: its one-time code
 * must not stay in the address bar or the history. Call it before anything is
 * drawn. Null on every other page.
 */
export function readGoogleReturn(): GoogleReturn | null {
  const { pathname, search, hash } = window.location;
  if (pathname !== GOOGLE_RETURN_PAGE) {
    return null;
  }
  const values = new URLSearchParams(`${search.slice(1)}&${hash.slice(1)}`);
  window.history.replaceState(null, "", GOOGLE_RETURN_PAGE);
  const wanted = sessionStorage.getItem(RETURN_TO);
  sessionStorage.removeItem(RETURN_TO);

  const place = { returnTo: knownReturnPage(wanted), inWindow: wanted === IN_WINDOW };
  const code = values.get("code");
  if (code) {
    return { result: "code", code, ...place };
  }
  // Google says only "access_denied" when the parent cancels. The sign-in
  // service says it too when it refuses an account, but then adds a code.
  const isCancelled = values.get("error") === "access_denied" && !values.has("error_code");
  return { result: isCancelled ? "cancelled" : "failed", ...place };
}

/** Leaves this page for Google. */
export function goToGoogle(address: string, returnTo: string): void {
  sessionStorage.setItem(RETURN_TO, knownReturnPage(returnTo));
  window.location.assign(address);
}

/**
 * Opens an empty window for Google, or null when the browser blocks it. It has
 * to open in the press itself; the address is given to it afterwards.
 */
export function openGoogleWindow(): Window | null {
  // A new window starts with a copy of this tab's session storage.
  sessionStorage.setItem(RETURN_TO, IN_WINDOW);
  const opened = window.open("", "", "popup,width=480,height=680");
  sessionStorage.removeItem(RETURN_TO);
  if (opened) {
    // And its own note as well, so that nothing depends on when the browser copies.
    opened.sessionStorage.setItem(RETURN_TO, IN_WINDOW);
    // The pages it visits must not be able to change this one.
    opened.opener = null;
  }
  return opened;
}
