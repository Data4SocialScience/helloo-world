import { useState } from "react";
import { Link, Navigate, useLocation } from "react-router";
import type { SignInNotice } from "../../account/account";
import { useAccountState } from "../../account/use-account";
import { Checking, Unavailable } from "../../app/Waiting";
import { Page, PRODUCT_NAME } from "../../app/Page";
import { HOME, returnPageFrom } from "../../app/places";
import { reviewedLine } from "../../copy/register";
import { PLANNED, WORDS } from "../../copy/words";
import { Notice } from "../../ui/controls";
import { CodeStep, EmailStep } from "./SignInSteps";

export function Welcome() {
  const { status } = useAccountState();
  if (status === "checking") {
    return <Checking />;
  }
  if (status === "unavailable") {
    return <Unavailable />;
  }
  if (status === "ready") {
    return <Navigate to={HOME} replace />;
  }
  return (
    <div className="welcome">
      <BigAndSmall />
      <Page title={PRODUCT_NAME}>
        <p className="lead">{WORDS.tagline}</p>
        <ul className="points">
          {WORDS.welcomePoints.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
        <div className="actions">
          <Link className="button" to="/sign-in">
            {WORDS.createAccount}
          </Link>
          <Link className="button other" to="/sign-in">
            {WORDS.signIn}
          </Link>
        </div>
        <p className="hint">{WORDS.signInFirst}</p>
        <p className="reviewed">{reviewedLine("LANDING_EMERGENCY_LINE")}</p>
      </Page>
    </div>
  );
}

/** Our own simple shapes, one large and one small. Decoration only. */
function BigAndSmall() {
  return (
    <svg viewBox="0 0 120 64" aria-hidden="true">
      <path d="M0 64a40 40 0 0 1 80 0z" fill="var(--color-button)" />
      <circle cx="40" cy="12" r="10" fill="var(--color-button)" />
      <path d="M68 64a26 26 0 0 1 52 0z" fill="var(--color-warm)" />
      <circle cx="94" cy="28" r="7.5" fill="var(--color-warm)" />
    </svg>
  );
}

const NOTICES: Record<SignInNotice, string> = {
  ended: WORDS.signInEnded,
  use_email_code: PLANNED.useEmailCode,
  sign_in_method_not_allowed: WORDS.methodNotAllowed,
};

export function SignInPage() {
  const state = useAccountState();
  const location = useLocation();
  if (state.status === "checking") {
    return <Checking />;
  }
  if (state.status === "unavailable") {
    return <Unavailable />;
  }
  if (state.status === "ready") {
    return <Navigate to={returnPageFrom(location.state)} replace />;
  }
  return <SignInStart notice={state.notice} />;
}

function SignInStart({ notice }: { notice: SignInNotice | undefined }) {
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  if (sentTo !== null) {
    return (
      <Page title={WORDS.codeTitle}>
        <CodeStep
          email={sentTo}
          onOtherEmail={() => {
            setSentTo(null);
          }}
        />
      </Page>
    );
  }
  return (
    <Page title={WORDS.signInTitle}>
      {notice && <Notice>{NOTICES[notice]}</Notice>}
      <p>{WORDS.signInIntro}</p>
      <EmailStep
        startWith={email}
        onSent={(address) => {
          setEmail(address);
          setSentTo(address);
        }}
      />
      <p className="hint">{WORDS.emailWorksEverywhere}</p>
    </Page>
  );
}
