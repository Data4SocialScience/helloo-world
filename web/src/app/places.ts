// Which page a signed-in parent belongs on. The server decides the step; this
// only turns its answer into one of our own addresses.
import type { Session } from "../api/api";

export const HOME = "/home";
export const PAUSED = "/paused";
export const SAVING = "/start/saving";
const CONSENT = "/start/consent";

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

/** Pages a parent may be sent back to after signing in. Nothing else is remembered. */
const RETURN_PAGES = [HOME, "/children", "/children/new"];

/** The page first asked for, if it is on our list. */
export function returnPageFrom(state: unknown): string {
  const wanted =
    typeof state === "object" && state !== null && "returnTo" in state ? state.returnTo : null;
  return RETURN_PAGES.find((page) => page === wanted) ?? HOME;
}
