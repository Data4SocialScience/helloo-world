import { useState } from "react";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { useLoad } from "../../app/use-load";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Notice } from "../../ui/controls";
import { countryName, SettingsForm } from "../settings/SettingsForm";

/** Step 3 (F01-S04). Nothing here is guessed: no country is ever filled in. */
export function PreferencesPage() {
  const { api, account } = useParent();
  const { data, waiting, again } = useLoad(api.getSettings);
  const [changed, setChanged] = useState(false);
  const [noContactsIn, setNoContactsIn] = useState<string | null>(null);
  const skipping = useSave();

  async function skip() {
    if (await skipping.run(() => api.skipStep("preferences"))) {
      await account.refresh();
    }
  }

  if (noContactsIn !== null) {
    return (
      <Page title={WORDS.savedTitle} step={3}>
        {/* DECISION_PENDING: D01, which countries have verified contacts. */}
        <p>{DRAFT.noContactsYet(countryName(noContactsIn))}</p>
        <div className="actions">
          <Button onClick={() => void account.refresh()}>{WORDS.continue}</Button>
        </div>
      </Page>
    );
  }
  return (
    <Page title={WORDS.preferencesTitle} step={3}>
      <p>{WORDS.preferencesIntro}</p>
      {changed && <Notice>{WORDS.changedElsewhere}</Notice>}
      {data ? (
        <SettingsForm
          key={data.version}
          settings={data}
          saveLabel={WORDS.saveAndContinue}
          onChanged={() => {
            setChanged(true);
            void again();
          }}
          onSaved={(saved) => {
            if (saved.country !== null && !saved.country_has_verified_contacts) {
              setNoContactsIn(saved.country);
            } else {
              void account.refresh();
            }
          }}
        >
          <Button kind="quiet" busy={skipping.busy && WORDS.skip} onClick={() => void skip()}>
            {WORDS.skip}
          </Button>
        </SettingsForm>
      ) : (
        waiting
      )}
      {skipping.problem && <Notice kind="problem">{skipping.problem}</Notice>}
    </Page>
  );
}
