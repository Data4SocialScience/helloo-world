import { Link, useLocation } from "react-router";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { SETTINGS } from "../../app/places";
import { useLoad } from "../../app/use-load";
import { DRAFT, WORDS } from "../../copy/words";
import { Notice } from "../../ui/controls";
import { ChildSummary } from "../children/ChildSummary";
import { newsFrom } from "../children/news";

/** The end of signing up (F01-S06). Talk replaces it in T9. */
export function ReadyPage() {
  const { api } = useParent();
  const news = newsFrom(useLocation().state);
  const { data, isLoading, waiting } = useLoad(api.listChildren);
  return (
    <Page title={WORDS.readyTitle}>
      {news && <Notice>{news}</Notice>}
      {/* Paused stands in for this page while saving is off. */}
      <p className="status">{WORDS.savingOn}</p>
      <h2>{WORDS.yourChildren}</h2>
      {data === null && waiting}
      {data?.length === 0 && <p>{DRAFT.addChildForGuidance}</p>}
      {data?.map((child) => (
        <div key={child.id} className="card">
          <ChildSummary child={child} />
        </div>
      ))}
      {!isLoading && (
        <>
          <p className="hint">{WORDS.talkLater}</p>
          <div className="actions">
            {data?.length === 0 && (
              <Link className="button" to="/children/new">
                {WORDS.addChildTitle}
              </Link>
            )}
            <Link className={data?.length === 0 ? "button other" : "button"} to="/children">
              {WORDS.seeChildren}
            </Link>
            <Link className="button quiet" to={SETTINGS}>
              {WORDS.settingsTitle}
            </Link>
          </div>
        </>
      )}
    </Page>
  );
}
