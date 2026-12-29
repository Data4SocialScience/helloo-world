import { useEffect, useRef, useState } from "react";
import { GOOGLE_NOTICES, type Ended, type SignInNotice } from "../../account/account";
import { useAccount } from "../../account/use-account";
import { OneMoment } from "../../app/Waiting";
import { reviewedLine } from "../../copy/register";
import { WORDS } from "../../copy/words";
import { goToGoogle, openGoogleWindow } from "../../sign-in/google";
import { Button, Notice } from "../../ui/controls";
import { GoogleButton, Or } from "./GoogleButton";
import { NOTICES } from "./notices";
import { CodeStep, EmailStep } from "./SignInSteps";

/**
 * Signing in again over the open page, which stays as it is underneath (F01-X02,
 * AX-06). It has no time limit, and Escape does not close it.
 */
export function SignInPrompt({ ended, email }: { ended: Ended; email: string }) {
  const account = useAccount();
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const shown = dialog.current;
    const before = document.activeElement;
    shown?.showModal();
    return () => {
      shown?.close();
      // Back to where the parent was, for example the Save button.
      if (before instanceof HTMLElement) {
        before.focus();
      }
    };
  }, []);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="prompt-title"
      aria-describedby="prompt-text prompt-safety"
      onCancel={(event) => {
        event.preventDefault();
      }}
      onClose={() => {
        // A second Escape closes it in some browsers, whatever we answer.
        dialog.current?.showModal();
      }}
    >
      <h2 id="prompt-title">{WORDS.promptTitle}</h2>
      <p id="prompt-text">{WORDS.promptText}</p>
      <p id="prompt-safety" className="reviewed">{reviewedLine("SESSION_EXPIRED_SAFETY_LINE")}</p>
      {ended.state === "checking" ? (
        <OneMoment />
      ) : (
        <Ways notice={ended.notice} email={email} />
      )}
      <div className="actions">
        <Button kind="quiet" onClick={() => void account.signOut()}>
          {WORDS.promptLeave}
        </Button>
      </div>
    </dialog>
  );
}

/** Both ways to sign in. After a refusal it starts again from here. */
function Ways({ notice, email }: { notice: SignInNotice | undefined; email: string }) {
  const [sentTo, setSentTo] = useState<string | null>(null);
  if (sentTo !== null) {
    return (
      <CodeStep
        email={sentTo}
        onOtherEmail={() => {
          setSentTo(null);
        }}
      />
    );
  }
  return (
    <>
      {notice && <Notice>{NOTICES[notice]}</Notice>}
      <GoogleInWindow />
      <Or />
      <EmailStep startWith={email} onSent={setSentTo} />
    </>
  );
}

/** Google in a separate window, because leaving this page would lose what was typed. */
function GoogleInWindow() {
  const account = useAccount();
  const [opened, setOpened] = useState<Window | null>(null);
  const [isBlocked, setIsBlocked] = useState(false);
  /** Set by the press, and used once the address is ready. */
  const justOpened = useRef<Window | null>(null);

  useEffect(
    () =>
      account.signIn.onGoogleWindow((result) => {
        setOpened(null);
        if (result !== "signed_in") {
          account.showNotice(GOOGLE_NOTICES[result]);
        }
      }),
    [account],
  );

  useEffect(() => {
    if (!opened) {
      return;
    }
    // A closed window sends nothing, so look. A browser may also say "closed"
    // for a window it has cut off from us; signing in there still works, because
    // the sign-in itself arrives through the client.
    const timer = setInterval(() => {
      if (opened.closed) {
        setOpened(null);
        account.showNotice("google_cancelled");
      }
    }, 500);
    return () => {
      clearInterval(timer);
    };
  }, [opened, account]);

  if (isBlocked) {
    return (
      <>
        <Notice>{WORDS.windowBlocked}</Notice>
        <p>{WORDS.leaveWarning}</p>
        <Button
          kind="other"
          onClick={() => {
            void account.signIn.googleAddress().then((address) => {
              if (address === null) {
                account.showNotice("google_failed");
              } else {
                goToGoogle(address, window.location.pathname);
              }
            });
          }}
        >
          {WORDS.googleHere}
        </Button>
      </>
    );
  }
  return (
    <>
      <GoogleButton
        onPress={() => {
          opened?.close();
          justOpened.current = openGoogleWindow();
          setIsBlocked(justOpened.current === null);
          return justOpened.current !== null;
        }}
        onAddress={(address) => {
          justOpened.current?.location.replace(address);
          setOpened(justOpened.current);
        }}
        onNoAddress={() => {
          justOpened.current?.close();
        }}
      />
      {opened && <Notice>{WORDS.finishInWindow}</Notice>}
    </>
  );
}
