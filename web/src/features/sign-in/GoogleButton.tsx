import { useEffect, useState } from "react";
import { useAccount } from "../../account/use-account";
import { PLANNED, WORDS } from "../../copy/words";
import googleG from "./google-logo/google-g.png";

interface GoogleButtonProps {
  /** Runs in the press itself, for what a browser allows only then. False stops here. */
  onPress?: () => boolean;
  /** Google's address is ready to go to. */
  onAddress: (address: string) => void;
  /** The address could not be made, so there is nowhere to go. */
  onNoAddress?: () => void;
}

/**
 * Our own button under Google's branding rules, with Google's own logo file and
 * no Google script. The system font stands in for Google's, which we don't host.
 */
export function GoogleButton({ onPress, onAddress, onNoAddress }: GoogleButtonProps) {
  const { signIn, showNotice } = useAccount();
  const [busy, setBusy] = useState(false);

  // Back from Google may show this same page again, still waiting to leave.
  useEffect(() => {
    const wake = () => {
      setBusy(false);
    };
    window.addEventListener("pageshow", wake);
    return () => {
      window.removeEventListener("pageshow", wake);
    };
  }, []);

  async function start() {
    if (busy) {
      return;
    }
    showNotice(undefined);
    if (!navigator.onLine) {
      // Leaving now would end on the browser's own error page.
      showNotice("google_failed");
      return;
    }
    if (onPress?.() === false) {
      return;
    }
    setBusy(true);
    const address = await signIn.googleAddress();
    if (address === null) {
      onNoAddress?.();
      showNotice("google_failed");
      setBusy(false);
    } else {
      onAddress(address);
      // Leaving the page takes a moment. A window opens at once.
      if (onPress) {
        setBusy(false);
      }
    }
  }

  return (
    <>
      <button
        type="button"
        className="button google"
        aria-disabled={busy || undefined}
        onClick={() => void start()}
      >
        <img src={googleG} alt="" width="40" height="40" />
        <span>{PLANNED.continueWithGoogle}</span>
      </button>
      <p className="hint">{WORDS.gmailOnly}</p>
    </>
  );
}

export function Or() {
  return (
    <p className="or">
      <span>{WORDS.or}</span>
    </p>
  );
}
