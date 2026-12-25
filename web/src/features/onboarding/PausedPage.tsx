import { Link } from "react-router";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { SETTINGS } from "../../app/places";
import { reviewedLine } from "../../copy/register";
import { DRAFT, WORDS } from "../../copy/words";
import { DeleteAccount } from "./DeleteAccount";

/** Saving is off (16 December decision). DECISION_PENDING: D10. */
export function PausedPage() {
  const { session } = useParent();
  const mustAgreeFirst = session.next_step === "consent";
  const canSeeChildren = !mustAgreeFirst && session.next_step !== "storage";
  return (
    <Page title={WORDS.pausedTitle}>
      <p className="lead">{DRAFT.paused}</p>
      {canSeeChildren && <p>{WORDS.pausedText}</p>}
      <div className="actions">
        <Link className="button" to={mustAgreeFirst ? "/start/consent" : "/start/saving"}>
          {WORDS.turnSavingOn}
        </Link>
        {canSeeChildren && (
          <Link className="button other" to="/children">
            {WORDS.seeChildren}
          </Link>
        )}
        <Link className="button quiet" to={SETTINGS}>
          {WORDS.settingsTitle}
        </Link>
      </div>
      <details className="card">
        <summary>{WORDS.urgentHelp}</summary>
        <p className="reviewed">{reviewedLine("URGENT_HELP_CARD")}</p>
      </details>
      <DeleteAccount />
    </Page>
  );
}
