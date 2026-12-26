import { useId, useState, type ReactNode } from "react";
import { Link, Navigate } from "react-router";
import type { Consent } from "../../api/api";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { CONSENT, HOME, SAVING } from "../../app/places";
import { useLoad } from "../../app/use-load";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Notice } from "../../ui/controls";
import { DeleteAccount } from "../onboarding/DeleteAccount";
import { StorageExplanation } from "../onboarding/StorageExplanation";
import { SettingsForm } from "./SettingsForm";
import { SignOutEverywhere } from "./SignOutEverywhere";
import { TurnSavingOff } from "./TurnSavingOff";

/** F01-S09, F06-S01. Open while saving is off, and while new wording waits. */
export function SettingsPage() {
  const { api, who, account } = useParent();
  const consent = useLoad(api.getConsent);
  const [view, setView] = useState<"all" | "turn_off" | "all_devices">("all");
  const [notChanged, setNotChanged] = useState(false);
  const { data } = consent;

  if (data?.items.some((item) => !item.first_accepted_at)) {
    // Settings opens once the parent has agreed for the first time (F01 section 4).
    return <Navigate to={CONSENT} replace />;
  }
  if (view === "turn_off" && data) {
    return (
      <Page title={WORDS.turnOffTitle}>
        <TurnSavingOff
          consent={data}
          onTextChanged={consent.again}
          onDone={(result) => {
            setView("all");
            setNotChanged(result === "not_changed");
            void consent.again();
          }}
        />
      </Page>
    );
  }
  if (view === "all_devices") {
    return (
      <Page title={WORDS.allDevicesTitle}>
        <SignOutEverywhere
          onStay={() => {
            setView("all");
          }}
        />
      </Page>
    );
  }
  return (
    <Page title={WORDS.settingsTitle}>
      <Section title={WORDS.savingSection}>
        {data ? (
          <SavingNow
            consent={data}
            notChanged={notChanged}
            onTurnOff={() => {
              setNotChanged(false);
              setView("turn_off");
            }}
          />
        ) : (
          consent.waiting
        )}
      </Section>
      <Section title={WORDS.preferencesTitle}>{data && <OtherSettings />}</Section>
      <Section title={WORDS.agreedSection}>{data && <Agreed consent={data} />}</Section>
      <Section title={WORDS.accountSection}>
        <p>
          {WORDS.signedInAs} <strong>{who.email}</strong>
        </p>
        <div className="actions">
          <Button kind="other" onClick={() => void account.signOut()}>
            {WORDS.signOutHere}
          </Button>
          <Button
            kind="other"
            onClick={() => {
              setView("all_devices");
            }}
          >
            {WORDS.signOutAll}
          </Button>
        </div>
      </Section>
      <DeleteAccount />
      <div className="actions">
        <Link className="button quiet" to={HOME}>
          {WORDS.back}
        </Link>
      </div>
    </Page>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section className="section" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}

interface SavingNowProps {
  consent: Consent;
  /** A try to turn saving off failed (F06-X01). */
  notChanged: boolean;
  onTurnOff: () => void;
}

/** DECISION_PENDING: D06 and D10. */
function SavingNow({ consent, notChanged, onTurnOff }: SavingNowProps) {
  const { session } = useParent();
  const { storage, storage_wording } = consent;
  // Only for saving on. Off never waits for new wording (founder, 26 December
  // 2026, for now; the legal reviewer confirms before launch).
  const mustAgreeFirst = session.next_step === "consent";
  if (storage.storage_on === null) {
    return (
      <Link className="button other" to={SAVING}>
        {WORDS.chooseSaving}
      </Link>
    );
  }
  return (
    <>
      {notChanged && <Notice kind="problem">{DRAFT.notChanged}</Notice>}
      <p className={storage.storage_on ? "status" : ""}>
        {storage.storage_on ? WORDS.savingOn : DRAFT.paused}
      </p>
      <StorageExplanation wording={storage_wording} on={storage.storage_on} />
      <div className="actions">
        {!storage.storage_on ? (
          <Link className="button" to={mustAgreeFirst ? CONSENT : SAVING}>
            {WORDS.turnSavingOn}
          </Link>
        ) : (
          <Button kind="other" onClick={onTurnOff}>
            {WORDS.turnSavingOff}
          </Button>
        )}
      </div>
    </>
  );
}

function OtherSettings() {
  const { api } = useParent();
  const { data, waiting, again } = useLoad(api.getSettings);
  const [changed, setChanged] = useState(false);
  return (
    <>
      {changed && <Notice>{WORDS.changedElsewhere}</Notice>}
      {data ? (
        <SettingsForm
          key={data.version}
          inSettings
          settings={data}
          saveLabel={WORDS.save}
          onSaved={() => {
            setChanged(false);
          }}
          onChanged={() => {
            setChanged(true);
            void again();
          }}
        />
      ) : (
        waiting
      )}
    </>
  );
}

const dayOf = (time: string) =>
  new Intl.DateTimeFormat("en-GB", { dateStyle: "long" }).format(new Date(time));

/** Each item with the day the parent first agreed. DECISION_PENDING: D33. */
function Agreed({ consent }: { consent: Consent }) {
  const hasNewWords = consent.items.some((item) => item.accepted_at === null);
  return (
    <>
      <ul className="agreed">
        {consent.items.map(({ key, text, accepted_at, first_accepted_at }) => {
          const since = first_accepted_at ?? accepted_at;
          return (
            <li key={key}>
              {text}
              <p className="hint">
                {since && WORDS.agreedOn(dayOf(since))}
                {accepted_at === null && ` ${WORDS.wordingChangedSince}`}
              </p>
            </li>
          );
        })}
      </ul>
      {hasNewWords && (
        <Link className="button other" to={CONSENT}>
          {WORDS.readNewWording}
        </Link>
      )}
    </>
  );
}
