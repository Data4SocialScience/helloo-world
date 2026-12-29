import { useState } from "react";
import { useAccount, useAccountState } from "../account/use-account";
import { reviewedLine } from "../copy/register";
import { DRAFT, WORDS } from "../copy/words";
import { Button, Notice, useSlow } from "../ui/controls";
import { Page, PRODUCT_NAME } from "./Page";

/**
 * The landing page's line (F01-X01). It is on every page that a parent without
 * a working connection or sign-in may be left on, because nothing else opens.
 */
export function EmergencyLine() {
  return <p className="reviewed">{reviewedLine("LANDING_EMERGENCY_LINE")}</p>;
}

/** While we find out who is signed in. */
export function Checking() {
  const isSlow = useSlow(true);
  return (
    <Page title={PRODUCT_NAME}>
      <OneMoment />
      {isSlow && <EmergencyLine />}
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

/** Sign-in, or our own server, could not be reached. It hasn't ended, and nothing is cleared. */
export function Unavailable() {
  const account = useAccount();
  const state = useAccountState();
  const signInDown = state.status === "unavailable" && state.signInDown;
  const [busy, setBusy] = useState(false);
  return (
    <Page title={WORDS.unavailableTitle}>
      <Notice kind="problem">{signInDown ? DRAFT.signInDown : WORDS.serverDown}</Notice>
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
      <EmergencyLine />
    </Page>
  );
}
