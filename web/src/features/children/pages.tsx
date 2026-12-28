import { useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router";
import type { Answer, Child, Refusal } from "../../api/api";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { HOME, SETTINGS } from "../../app/places";
import { useIsOpen } from "../../app/use-is-open";
import { useLoad } from "../../app/use-load";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Notice } from "../../ui/controls";
import { ChildForm, type ChildDetails } from "./ChildForm";
import { ChildSummary } from "./ChildSummary";
import { newsFrom, withNews } from "./news";

export function ChildrenPage() {
  const { api, session } = useParent();
  const news = newsFrom(useLocation().state);
  const { data, isLoading, waiting } = useLoad(api.listChildren);
  // Decision J: while saving is off, a child can be corrected but not added.
  const canAdd = session.storage_on === true;
  return (
    <Page title={WORDS.childrenTitle}>
      {news && <Notice>{news}</Notice>}
      {data === null && waiting}
      {data?.length === 0 && canAdd && <p className="lead">{DRAFT.addFirstChild}</p>}
      {data !== null && data.length > 0 && (
        <ul className="children">
          {data.map((child) => (
            <li key={child.id} className="card">
              <ChildSummary child={child} />
              <Link
                className="button quiet"
                to={`/children/${child.id}`}
                aria-label={WORDS.changeDetailsOf(child.alias)}
              >
                {WORDS.change}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {!isLoading && (
        <div className="actions">
          {data !== null && canAdd && (
            <Link className="button" to="/children/new">
              {WORDS.addChildTitle}
            </Link>
          )}
          <Link className="button quiet" to={SETTINGS}>
            {WORDS.settingsTitle}
          </Link>
          <Link className="button quiet" to={HOME}>
            {WORDS.back}
          </Link>
        </div>
      )}
    </Page>
  );
}

/** Adding a child. One id for the whole form, so a retry never adds a second child. */
function useNewChild() {
  const { api } = useParent();
  const [id] = useState(() => crypto.randomUUID());
  return (details: ChildDetails) => api.createChild({ id, ...details });
}

/** An earlier try was saved, though its answer never arrived. */
const wasSavedEarlier = ({ reason }: Refusal) => reason === "id_reused";

/** Step 4 (F01-S05). */
export function FirstChildPage() {
  const { api, account } = useParent();
  const navigate = useNavigate();
  const save = useNewChild();
  const { busy, problem, run } = useSave();

  async function goOn(news: "saved" | "already_saved") {
    await account.refresh();
    await navigate(HOME, withNews(news));
  }

  return (
    <Page title={WORDS.addChildTitle} step={4}>
      <p>{WORDS.childIntro}</p>
      <ChildForm
        saveLabel={WORDS.saveAndContinue}
        save={save}
        onSaved={() => void goOn("saved")}
        onRefused={(refusal) => {
          if (wasSavedEarlier(refusal)) {
            void goOn("already_saved");
          }
          return wasSavedEarlier(refusal);
        }}
      >
        <Button
          kind="quiet"
          busy={busy && WORDS.skip}
          onClick={() =>
            void run(() => api.skipStep("child")).then((result) =>
              result ? account.refresh() : undefined,
            )
          }
        >
          {WORDS.skip}
        </Button>
      </ChildForm>
      {problem && <Notice kind="problem">{problem}</Notice>}
    </Page>
  );
}

export function NewChildPage() {
  const navigate = useNavigate();
  const isOpen = useIsOpen();
  const save = useNewChild();
  return (
    <Page title={WORDS.addChildTitle}>
      <p>{WORDS.childIntro}</p>
      <ChildForm
        saveLabel={WORDS.save}
        save={save}
        onSaved={() => {
          if (isOpen()) {
            void navigate("/children", withNews("saved"));
          }
        }}
        onRefused={(refusal) => {
          if (wasSavedEarlier(refusal) && isOpen()) {
            void navigate("/children", withNews("already_saved"));
          }
          return wasSavedEarlier(refusal);
        }}
      >
        <Cancel />
      </ChildForm>
    </Page>
  );
}

export function EditChildPage() {
  const { api } = useParent();
  const { childId } = useParams();
  // The contract has no operation for one child, so read the list.
  const { data, waiting } = useLoad(api.listChildren);
  const child = data?.find((one) => one.id === childId);
  if (data !== null && !child) {
    return <Navigate to="/children" replace />;
  }
  return (
    <Page title={WORDS.changeChildTitle}>{child ? <EditChild child={child} /> : waiting}</Page>
  );
}

function EditChild({ child }: { child: Child }) {
  const { api } = useParent();
  const navigate = useNavigate();
  const isOpen = useIsOpen();
  const [current, setCurrent] = useState(child);
  const changedElsewhere = current !== child;

  async function save(details: ChildDetails): Promise<Answer<Child>> {
    const answer = await api.updateChild(current.id, { version: current.version, ...details });
    const newer = !answer.ok && answer.why === "refused" ? answer.refusal.current : undefined;
    // An earlier try was saved, though its answer never arrived: nobody else's change.
    const isOurs =
      newer?.alias === details.alias &&
      newer.birth_year === details.birth_year &&
      newer.birth_month === details.birth_month;
    return isOurs ? { ok: true, data: newer } : answer;
  }
  return (
    <>
      {changedElsewhere && <Notice>{WORDS.changedElsewhere}</Notice>}
      <ChildForm
        key={current.version}
        start={current}
        saveLabel={WORDS.save}
        save={(details) => save(details)}
        onSaved={() => {
          if (isOpen()) {
            void navigate("/children", withNews("saved"));
          }
        }}
        onRefused={({ code, current: newer }) => {
          if (newer) {
            // F01-X05: show the child as it is now, and let the parent redo the change.
            setCurrent(newer);
          } else if (code === "not_found" && isOpen()) {
            void navigate("/children", { replace: true });
          }
          return newer !== undefined || code === "not_found";
        }}
      >
        <Cancel />
      </ChildForm>
    </>
  );
}

function Cancel() {
  return (
    <Link className="button quiet" to="/children">
      {WORDS.cancel}
    </Link>
  );
}
