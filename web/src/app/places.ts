// Which page a signed-in parent belongs on. The server decides the step; this
// only turns its answer into one of our own addresses.
import type { Session } from "../api/api";

export const HOME = "/home";
export const PAUSED = "/paused";
export const SETTINGS = "/settings";
export const SAVING = "/start/saving";
export const CONSENT = "/start/consent";

const STEP_PAGES: Record<Session["next_step"], string | null> = {
  // The account is created as soon as the parent signs in.
  account: null,
  consent: CONSENT,
  storage: SAVING,
  preferences: "/start/preferences",
  child: "/start/child",
  done: null,
};

/** The page to show when `path` is asked for: itself, or where to go instead. */
export function placeFor({ storage_on, next_step }: Session, path: string): string {
  // The page itself sends a parent who has never agreed to do so first.
  if (path === SETTINGS && next_step !== "account") {
    return path;
  }
  // Saving off means Paused, whatever the next step is.
  if (storage_on === false) {
    const canSeeChildren = next_step !== "consent" && next_step !== "storage";
    const isOpen =
      path === SAVING ||
      (path === CONSENT && next_step === "consent") ||
      (canSeeChildren && path.startsWith("/children") && path !== "/children/new");
    return isOpen ? path : PAUSED;
  }
  const step = STEP_PAGES[next_step];
  if (step !== null) {
    return step;
  }
  return path.startsWith("/start/") || path === PAUSED ? HOME : path;
}

/** The only pages a parent may be sent back to after signing in. Never an outside address. */
const RETURN_PAGES = [HOME, "/children", "/children/new", SETTINGS];

/** `page` if it is on our list, and otherwise the ready page. */
export const knownReturnPage = (page: unknown) => RETURN_PAGES.find((one) => one === page) ?? HOME;

/** The page first asked for, as ParentPages noted it. */
export function returnPageFrom(state: unknown): string {
  return knownReturnPage(
    typeof state === "object" && state !== null && "returnTo" in state ? state.returnTo : null,
  );
}
