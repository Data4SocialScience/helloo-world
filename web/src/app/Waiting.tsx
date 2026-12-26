import { useState } from "react";
import { useAccount } from "../account/use-account";
import { DRAFT, WORDS } from "../copy/words";
import { Button, Notice, useSlow } from "../ui/controls";
import { Page, PRODUCT_NAME } from "./Page";

/** While we find out who is signed in. */
export function Checking() {
  return (
    <Page title={PRODUCT_NAME}>
      <OneMoment />
    </Page>
  );
}

export function OneMoment() {
  const isSlow = useSlow(true);
  return (
    <p role="status" className="hint">
      {isSlow ? WORDS.stillTrying : WORDS.oneMoment}
    </p>
  );
}

/** The sign-in could not be checked. It hasn't ended, and nothing is cleared. */
export function Unavailable() {
  const account = useAccount();
  const [busy, setBusy] = useState(false);
  return (
    <Page title={WORDS.unavailableTitle}>
      <Notice kind="problem">{DRAFT.signInDown}</Notice>
      <div className="actions">
        <Button
          busy={busy && WORDS.oneMoment}
          onClick={() => {
            setBusy(true);
            void account.retry().then(() => {
              setBusy(false);
            });
          }}
        >
          {WORDS.tryAgain}
        </Button>
      </div>
    </Page>
  );
}
