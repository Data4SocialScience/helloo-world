import { useState } from "react";
import { useAccount } from "../../account/use-account";
import { WORDS } from "../../copy/words";
import { Button, Notice, StillTrying } from "../../ui/controls";

/** Decision G. It says it worked only when the sign-in service said so. */
export function SignOutEverywhere({ onStay }: { onStay: () => void }) {
  const account = useAccount();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function signOut() {
    setBusy(true);
    setFailed(false);
    const result = await account.signOutEverywhere();
    setBusy(false);
    setFailed(result === "failed");
  }

  return (
    <>
      <p>{WORDS.allDevicesText}</p>
      <p>{WORDS.allDevicesDelay}</p>
      {failed && <Notice kind="problem">{WORDS.allDevicesFailed}</Notice>}
      <div className="actions">
        <Button busy={busy && WORDS.signingOut} onClick={() => void signOut()}>
          {WORDS.signOutEverywhere}
        </Button>
        <Button kind="other" onClick={onStay}>
          {WORDS.staySignedIn}
        </Button>
      </div>
      <StillTrying active={busy} />
    </>
  );
}
