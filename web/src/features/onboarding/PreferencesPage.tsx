import { useState } from "react";
import type { Settings } from "../../api/api";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { useLoad } from "../../app/use-load";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Form, Notice, SelectField, StillTrying, TextField, Tick } from "../../ui/controls";

const countryName = (code: string) =>
  new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;

/** Step 3 (F01-S04). Nothing here is guessed: no country is ever filled in. */
export function PreferencesPage() {
  const { api, account } = useParent();
  const { data, waiting, again } = useLoad(api.getSettings);
  const [changed, setChanged] = useState(false);
  const [noContactsIn, setNoContactsIn] = useState<string | null>(null);

  if (noContactsIn !== null) {
    return (
      <Page title={WORDS.savedTitle} step={3}>
        {/* DECISION_PENDING: D01, which countries have verified contacts. */}
        <p>{DRAFT.noContactsYet(countryName(noContactsIn))}</p>
        <Button onClick={() => void account.refresh()}>{WORDS.continue}</Button>
      </Page>
    );
  }
  return (
    <Page title={WORDS.preferencesTitle} step={3}>
      <p>{WORDS.preferencesIntro}</p>
      {changed && <Notice>{WORDS.changedElsewhere}</Notice>}
      {data ? (
        <PreferencesForm
          key={data.version}
          settings={data}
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
        />
      ) : (
        waiting
      )}
    </Page>
  );
}

interface PreferencesFormProps {
  settings: Settings;
  onChanged: () => void;
  onSaved: (settings: Settings) => void;
}

function PreferencesForm({ settings, onChanged, onSaved }: PreferencesFormProps) {
  const { api, account } = useParent();
  const [country, setCountry] = useState(settings.country ?? "");
  const [checkinsOn, setCheckinsOn] = useState(settings.checkins_on);
  const [start, setStart] = useState(settings.prompt_hours.start);
  const [end, setEnd] = useState(settings.prompt_hours.end);
  const [errors, setErrors] = useState<{ start?: string; end?: string }>({});
  const { busy, problem, setProblem, run } = useSave();

  async function save() {
    const found = {
      ...(start === "" && { start: WORDS.timeMissing }),
      ...(end === "" ? { end: WORDS.timeMissing } : end <= start && { end: WORDS.endBeforeStart }),
    };
    setErrors(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    const result = await run(() =>
      api.putSettings({
        country: country === "" ? null : country,
        checkins_on: checkinsOn,
        prompt_hours: { start, end },
        time_zone: settings.time_zone,
        version: settings.version,
      }),
    );
    if (result === null) {
      return;
    }
    if ("saved" in result) {
      onSaved(result.saved);
    } else if (result.refusal.code === "conflict") {
      onChanged();
    } else {
      setProblem(DRAFT.notSaved);
    }
  }

  async function skip() {
    if (await run(() => api.skipStep("preferences"))) {
      await account.refresh();
    }
  }

  const countries = settings.country_codes
    .map((code) => ({ code, name: countryName(code) }))
    .sort((a, b) => a.name.localeCompare(b.name));

  return (
    <Form errors={errors} onSubmit={() => void save()}>
      <SelectField
        label={WORDS.country}
        hint={DRAFT.countryUse}
        value={country}
        onChange={(event) => {
          setCountry(event.target.value);
        }}
      >
        <option value="">{WORDS.noCountry}</option>
        {countries.map(({ code, name }) => (
          <option key={code} value={code}>
            {name}
          </option>
        ))}
      </SelectField>
      <Tick
        label={WORDS.checkins}
        hint={WORDS.checkinsHint}
        checked={checkinsOn}
        onChange={setCheckinsOn}
      />
      <fieldset>
        <legend>{WORDS.hours}</legend>
        <div className="pair">
          <TextField
            label={WORDS.from}
            type="time"
            value={start}
            error={errors.start}
            onChange={(event) => {
              setStart(event.target.value);
            }}
          />
          <TextField
            label={WORDS.until}
            type="time"
            value={end}
            error={errors.end}
            onChange={(event) => {
              setEnd(event.target.value);
            }}
          />
        </div>
        <p className="hint">{WORDS.timeZone(settings.time_zone)}</p>
      </fieldset>
      {problem && <Notice kind="problem">{problem}</Notice>}
      <div className="actions">
        <Button type="submit" busy={busy && WORDS.saving}>
          {WORDS.saveAndContinue}
        </Button>
        <Button kind="quiet" busy={busy && WORDS.skip} onClick={() => void skip()}>
          {WORDS.skip}
        </Button>
      </div>
      <StillTrying active={busy} />
    </Form>
  );
}
