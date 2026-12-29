import { useCallback, useEffect, useId, useState, type ReactNode } from "react";
import { Link, Navigate } from "react-router";
import type { Answer, Consent, Settings } from "../../api/api";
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

type View =
  /** `triedTurningOff`: turning saving off did not clearly work (F06-X01). */
  | { name: "all"; triedTurningOff: boolean }
  | { name: "turn_off"; consent: Consent }
  | { name: "all_devices" };

const TITLES = {
  all: WORDS.settingsTitle,
  turn_off: WORDS.turnOffTitle,
  all_devices: WORDS.allDevicesTitle,
};

/** F01-S09, F06-S01. Open while saving is off, and while new wording waits. */
export function SettingsPage() {
  const { api } = useParent();
  const [view, setView] = useState<View>({ name: "all", triedTurningOff: false });

  return (
    <Page title={TITLES[view.name]}>
      {view.name === "all" && (
        <AllSettings
          triedTurningOff={view.triedTurningOff}
          onTurnOff={(consent) => {
            setView({ name: "turn_off", consent });
          }}
          onAllDevices={() => {
            setView({ name: "all_devices" });
          }}
        />
      )}
      {view.name === "turn_off" && (
        <TurnSavingOff
          consent={view.consent}
          onTextChanged={async () => {
            const answer = await api.getConsent();
            if (answer.ok) {
              setView({ name: "turn_off", consent: answer.data });
            }
          }}
          onDone={(result) => {
            setView({ name: "all", triedTurningOff: result === "unclear" });
          }}
        />
      )}
      {view.name === "all_devices" && (
        <SignOutEverywhere
          onStay={() => {
            setView({ name: "all", triedTurningOff: false });
          }}
        />
      )}
    </Page>
  );
}

interface Everything {
  consent: Consent;
  /** Null when only this part could not be read. */
  settings: Settings | null;
}

const hasNeverAgreed = ({ items }: Consent) => items.some((item) => !item.first_accepted_at);

interface AllSettingsProps {
  triedTurningOff: boolean;
  onTurnOff: (consent: Consent) => void;
  onAllDevices: () => void;
}

/**
 * Drawn once and whole: the buttons at the end would otherwise move while the
 * parts above them arrive. The bar at the top always offers Sign out.
 */
function AllSettings({ triedTurningOff, onTurnOff, onAllDevices }: AllSettingsProps) {
  const { api, who, session, account } = useParent();
  const read = useCallback(async (): Promise<Answer<Everything>> => {
    const consent = await api.getConsent();
    if (!consent.ok) {
      return consent;
    }
    if (hasNeverAgreed(consent.data)) {
      return { ok: true, data: { consent: consent.data, settings: null } };
    }
    const settings = await api.getSettings();
    if (!settings.ok && settings.why === "signed_out") {
      return settings;
    }
    return { ok: true, data: { consent: consent.data, settings: settings.ok ? settings.data : null } };
  }, [api]);
  const { data, isLoading, waiting, reload } = useLoad(
    read,
    triedTurningOff ? WORDS.savingNotChecked : undefined,
  );

  // The rest of the app must not go on with what this page shows to be old.
  const savingIsNews =
    data !== null && data.consent.storage.storage_on !== session.storage_on;
  useEffect(() => {
    if (savingIsNews) {
      void account.recheck();
    }
  }, [savingIsNews, account]);

  if (isLoading) {
    return waiting;
  }
  if (data && hasNeverAgreed(data.consent)) {
    // Settings opens once the parent has agreed for the first time (F01 section 4).
    return <Navigate to={CONSENT} replace />;
  }
  return (
    <>
      {data ? (
        <>
          <Section title={WORDS.savingSection}>
            <SavingNow
              consent={data.consent}
              triedTurningOff={triedTurningOff}
              onTurnOff={() => {
                onTurnOff(data.consent);
              }}
            />
          </Section>
          <Section title={WORDS.preferencesTitle}>
            {data.settings ? (
              <SettingsForm inSettings settings={data.settings} saveLabel={WORDS.save} />
            ) : (
              <>
                <Notice kind="problem">{WORDS.loadFailed}</Notice>
                <Button onClick={reload}>{WORDS.tryAgain}</Button>
              </>
            )}
          </Section>
          <Section title={WORDS.agreedSection}>
            <Agreed consent={data.consent} />
          </Section>
        </>
      ) : (
        <div className="section">{waiting}</div>
      )}
      <Section title={WORDS.accountSection}>
        <p>
          {WORDS.signedInAs} <strong>{who.email}</strong>
        </p>
        <div className="actions">
          <Button kind="other" onClick={() => void account.signOut()}>
            {WORDS.signOutHere}
          </Button>
          <Button kind="other" onClick={onAllDevices}>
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
    </>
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
  triedTurningOff: boolean;
  onTurnOff: () => void;
}

/** DECISION_PENDING: D06 and D10. */
function SavingNow({ consent, triedTurningOff, onTurnOff }: SavingNowProps) {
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
      {/* The server has just said that saving is still on. */}
      {triedTurningOff && storage.storage_on && (
        <Notice kind="problem">{DRAFT.notChanged}</Notice>
      )}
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
