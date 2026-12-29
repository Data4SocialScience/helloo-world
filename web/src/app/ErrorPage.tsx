import { WORDS } from "../copy/words";
import { Page } from "./Page";

/**
 * Replaces the router's own error page, which shows the raw error. An error's
 * text can hold a nickname, so this never reads it.
 */
export function ErrorPage() {
  return (
    <main id="main">
      <Page title={WORDS.errorTitle}>
        <p>{WORDS.errorText}</p>
        {/* A full page load, because what is in memory may be damaged. */}
        <a className="button" href="/">
          {WORDS.startAgain}
        </a>
      </Page>
    </main>
  );
}
