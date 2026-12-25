import { useState } from "react";
import { Link, useNavigate } from "react-router";
import type { Consent } from "../../api/api";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { PAUSED, SETTINGS } from "../../app/places";
import { useLoad } from "../../app/use-load";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Choice, Form, Notice, StillTrying } from "../../ui/controls";
import { StorageExplanation } from "./StorageExplanation";

const NO_ERRORS = {};

/** Step 2 (F01-S03), and also turning saving back on from Paused. */
export function SavingPage() {
  const { api, session } = useParent();
  const { data, waiting, again } = useLoad(api.getConsent);
  const [news, setNews] = useState<string | null>(null);
  // From Paused this is one question, not a step of signing up.
  const isSignUp = session.storage_on === null;
  return (
    <Page title={WORDS.savingTitle} {...(isSignUp && { step: 2 })}>
      {news && <Notice>{news}</Notice>}
      {data ? (
        <SavingForm
          key={`${data.storage_wording.text_version} ${String(data.storage.version)}`}
          consent={data}
          onChanged={(words) => {
            setNews(words);
            void again();
          }}
        />
      ) : (
        waiting
      )}
    </Page>
  );
}

interface SavingFormProps {
  consent: Consent;
  onChanged: (words: string) => void;
}

function SavingForm({ consent, onChanged }: SavingFormProps) {
  const { api, session, account } = useParent();
  const navigate = useNavigate();
  const { storage_wording: wording, storage } = consent;
  // Never preselected, also not when the parent chose before (D10, F01-AC02).
  const [choice, setChoice] = useState<boolean | null>(null);
  const { busy, problem, setProblem, run } = useSave();
  const wordingChanged = session.next_step === "storage" && storage.version !== null;

  async function save() {
    if (choice === null) {
      return;
    }
    const result = await run(() =>
      api.chooseStorage({
        storage_on: choice,
        text_version: wording.text_version,
        version: storage.version,
      }),
    );
    if (result === null) {
      return;
    }
    if ("refusal" in result) {
      if (result.refusal.reason === "text_changed") {
        onChanged(WORDS.consentJustChanged);
      } else if (result.refusal.code === "conflict") {
        // Chosen in another tab, or an earlier try was saved after all.
        onChanged(WORDS.changedElsewhere);
        await account.refresh();
      } else {
        setProblem(DRAFT.notSaved);
      }
      return;
    }
    await account.refresh();
    if (!choice) {
      await navigate(PAUSED, { replace: true });
    }
  }

  return (
    <Form errors={NO_ERRORS} onSubmit={() => void save()}>
      {wordingChanged && <Notice>{WORDS.savingChanged}</Notice>}
      <p id="saving-intro">{WORDS.savingIntro}</p>
      <div role="radiogroup" aria-labelledby="saving-intro">
        {[true, false].map((on) => (
          <Choice
            key={String(on)}
            name="saving"
            title={on ? WORDS.saveOn : WORDS.saveOff}
            checked={choice === on}
            onChoose={() => {
              setChoice(on);
            }}
          >
            <StorageExplanation wording={wording} on={on} />
          </Choice>
        ))}
      </div>
      {problem && <Notice kind="problem">{problem}</Notice>}
      <Button type="submit" disabled={choice === null} busy={busy && WORDS.saving}>
        {WORDS.continue}
      </Button>
      <StillTrying active={busy} />
      {wordingChanged && (
        <div className="actions">
          <Link className="button quiet" to={SETTINGS}>
            {WORDS.settingsTitle}
          </Link>
        </div>
      )}
    </Form>
  );
}
