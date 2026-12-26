import { useState, type ReactNode } from "react";
import type { Settings, SettingsUpdate } from "../../api/api";
import { useParent } from "../../account/use-account";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Form, Notice, SelectField, StillTrying, TextField, Tick } from "../../ui/controls";

export const countryName = (code: string) =>
  new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;

/** One zone may have several names, such as Asia/Calcutta and Asia/Kolkata. */
function sameZone(one: string, other: string): boolean {
  const resolve = (timeZone: string) =>
    new Intl.DateTimeFormat("en", { timeZone }).resolvedOptions().timeZone;
  try {
    return one === other || resolve(one) === resolve(other);
  } catch {
    return false;
  }
}

/** Whether the server's settings are already what the parent wants. */
function holds(now: Settings, wanted: Omit<SettingsUpdate, "version">): boolean {
  return (
    now.country === wanted.country &&
    now.checkins_on === wanted.checkins_on &&
    now.prompt_hours.start === wanted.prompt_hours.start &&
    now.prompt_hours.end === wanted.prompt_hours.end &&
    now.time_zone === wanted.time_zone
  );
}

interface SettingsFormProps {
  settings: Settings;
  saveLabel: string;
  /** On the Settings page the form stays, says Saved, and offers this device's time zone. */
  inSettings?: boolean;
  onSaved?: (settings: Settings) => void;
  /** Saved elsewhere since it was read, so nothing was saved here. */
  onChanged: () => void;
  children?: ReactNode;
}

/** Country, check-ins and hours: step 3 of signing up, and Settings (F01-S04, F06-A12). */
export function SettingsForm({
  settings,
  saveLabel,
  inSettings = false,
  onSaved,
  onChanged,
  children,
}: SettingsFormProps) {
  const { api } = useParent();
  /** The settings as the server last confirmed them. */
  const [saved, setSaved] = useState(settings);
  const [justSaved, setJustSaved] = useState(false);
  const [country, setCountry] = useState(settings.country ?? "");
  const [checkinsOn, setCheckinsOn] = useState(settings.checkins_on);
  const [start, setStart] = useState(settings.prompt_hours.start);
  const [end, setEnd] = useState(settings.prompt_hours.end);
  const [timeZone, setTimeZone] = useState(settings.time_zone);
  const [errors, setErrors] = useState<{ start?: string; end?: string }>({});
  const { busy, problem, setProblem, run } = useSave();
  const deviceZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  async function save() {
    const found = {
      ...(start === "" && { start: WORDS.timeMissing }),
      ...(end === "" ? { end: WORDS.timeMissing } : end <= start && { end: WORDS.endBeforeStart }),
    };
    setErrors(found);
    setJustSaved(false);
    if (Object.keys(found).length > 0) {
      return;
    }
    const wanted = {
      country: country === "" ? null : country,
      checkins_on: checkinsOn,
      prompt_hours: { start, end },
      time_zone: timeZone,
    };
    const result = await run(async () => {
      const answer = await api.putSettings({ ...wanted, version: saved.version });
      if (answer.ok || answer.why !== "refused" || answer.refusal.code !== "conflict") {
        return answer;
      }
      // An earlier try may have been saved, though its answer never arrived.
      const now = await api.getSettings();
      return now.ok && holds(now.data, wanted) ? now : answer;
    });
    if (result === null) {
      return;
    }
    if ("saved" in result) {
      setSaved(result.saved);
      setJustSaved(true);
      onSaved?.(result.saved);
    } else if (result.refusal.code === "conflict") {
      onChanged();
    } else if (result.refusal.reason === "time_zone_unknown") {
      setTimeZone(saved.time_zone);
      setProblem(WORDS.zoneUnknown);
    } else {
      setProblem(DRAFT.notSaved);
    }
  }

  const countries = settings.country_codes
    .map((code) => ({ code, name: countryName(code) }))
    .sort((a, b) => a.name.localeCompare(b.name));
  const noContactsYet =
    saved.country !== null && saved.country === country && !saved.country_has_verified_contacts;

  return (
    <Form errors={errors} onSubmit={() => void save()}>
      {/* Any change after a save means that "Saved." is no longer true. */}
      <div
        onChange={() => {
          setJustSaved(false);
        }}
      >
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
        {/* DECISION_PENDING: D01, which countries have verified contacts. */}
        {inSettings && noContactsYet && (
          <Notice>{DRAFT.noContactsYet(countryName(country))}</Notice>
        )}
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
          <p className="hint">{WORDS.timeZone(timeZone)}</p>
          {inSettings && !sameZone(timeZone, deviceZone) && (
            <div className="zone">
              <p className="hint">{WORDS.deviceZone(deviceZone)}</p>
              <Button
                kind="quiet"
                onClick={() => {
                  setTimeZone(deviceZone);
                  setJustSaved(false);
                }}
              >
                {WORDS.switchZone(deviceZone)}
              </Button>
            </div>
          )}
        </fieldset>
      </div>
      {problem && <Notice kind="problem">{problem}</Notice>}
      {inSettings && justSaved && <Notice>{WORDS.saved}</Notice>}
      <div className="actions">
        <Button type="submit" busy={busy && WORDS.saving}>
          {saveLabel}
        </Button>
        {children}
      </div>
      <StillTrying active={busy} />
    </Form>
  );
}
