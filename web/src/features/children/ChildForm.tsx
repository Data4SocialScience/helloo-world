import { useState, type ReactNode } from "react";
import type { Answer, Child, FieldErrors, Refusal } from "../../api/api";
import { useParent } from "../../account/use-account";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Fields, Form, Outcome, SelectField, TextField } from "../../ui/controls";
import { monthName } from "./ChildSummary";

export type ChildDetails = Pick<Child, "alias" | "birth_year" | "birth_month">;
type Errors = Partial<Record<keyof ChildDetails, string>>;

/** The server tidies a nickname the same way before it counts (contract, Alias). */
const tidy = (text: string) => text.normalize("NFC").trim().replace(/\s+/g, " ");

function nicknameError(alias: string, max: number): string | undefined {
  if (alias === "") {
    return WORDS.nicknameMissing;
  }
  // Counted in code points, as the contract says.
  if (Array.from(alias).length > max) {
    return WORDS.nicknameTooLong(max);
  }
  return /^[\p{L}\p{M}\p{N} '’-]+$/u.test(alias) ? undefined : WORDS.nicknameInvalid;
}

/** The server's refusal, beside the field it is about. */
function errorsFrom({ reason, fields = [] }: Refusal, alias: string): Errors {
  if (reason === "alias_taken") {
    return { alias: DRAFT.nicknameTaken(alias) };
  }
  if (reason === "age_out_of_range") {
    return { birth_year: DRAFT.ageOutOfRange };
  }
  const messageFor = (name: string) =>
    fields.find((one: FieldErrors[number]) => one.field === name)?.message;
  const errors: Errors = {};
  for (const name of ["alias", "birth_month", "birth_year"] as const) {
    const message = messageFor(name);
    if (message !== undefined) {
      errors[name] = message;
    }
  }
  if (reason === "alias_invalid") {
    errors.alias ??= WORDS.nicknameInvalid;
  }
  return errors;
}

interface ChildFormProps {
  start?: ChildDetails;
  saveLabel: string;
  save: (details: ChildDetails) => Promise<Answer<Child>>;
  onSaved: () => void;
  /** Deals with a refusal this form can't show beside a field; true when it did. */
  onRefused: (refusal: Refusal) => boolean;
  /** Skip or Cancel. */
  children: ReactNode;
}

/** Exactly three inputs, when adding and when editing (F01-S05, AC08). */
export function ChildForm({ start, saveLabel, save, onSaved, onRefused, children }: ChildFormProps) {
  const { limits } = useParent().session;
  const [alias, setAlias] = useState(start?.alias ?? "");
  const [month, setMonth] = useState(start ? String(start.birth_month) : "");
  const [year, setYear] = useState(start ? String(start.birth_year) : "");
  const [errors, setErrors] = useState<Errors>({});
  const { busy, problem, setProblem, run } = useSave();

  // The server's range, plus the year already saved: editing must never lose it.
  const years = new Set(start ? [start.birth_year] : []);
  for (let one = limits.birth_year_min; one <= limits.birth_year_max; one += 1) {
    years.add(one);
  }

  async function submit() {
    const nickname = tidy(alias);
    const wrongNickname = nicknameError(nickname, limits.alias_max_chars);
    const found: Errors = {
      ...(wrongNickname !== undefined && { alias: wrongNickname }),
      ...(month === "" && { birth_month: WORDS.chooseMonth }),
      ...(year === "" && { birth_year: WORDS.chooseYear }),
    };
    setErrors(found);
    if (Object.keys(found).length > 0) {
      return;
    }
    const details = { alias: nickname, birth_year: Number(year), birth_month: Number(month) };
    const result = await run(() => save(details));
    if (result === null) {
      return;
    }
    if ("saved" in result) {
      onSaved();
      return;
    }
    if (onRefused(result.refusal)) {
      return;
    }
    const refused = errorsFrom(result.refusal, nickname);
    setErrors(refused);
    if (Object.keys(refused).length === 0) {
      setProblem(DRAFT.notSaved);
    }
  }

  return (
    <Form errors={errors} onSubmit={() => void submit()}>
      <Fields locked={busy}>
        <TextField
          label={WORDS.nickname}
          hint={DRAFT.nicknameHint}
          type="text"
          dir="auto"
          autoComplete="off"
          value={alias}
          error={errors.alias}
          onChange={(event) => {
            setAlias(event.target.value);
          }}
        />
        <div className="pair">
          <SelectField
            label={WORDS.birthMonth}
            value={month}
            error={errors.birth_month}
            onChange={(event) => {
              setMonth(event.target.value);
            }}
          >
            <option value="">{WORDS.chooseOne}</option>
            {Array.from({ length: 12 }, (_, i) => i + 1).map((one) => (
              <option key={one} value={one}>
                {monthName(one)}
              </option>
            ))}
          </SelectField>
          <SelectField
            label={WORDS.birthYear}
            value={year}
            error={errors.birth_year}
            onChange={(event) => {
              setYear(event.target.value);
            }}
          >
            <option value="">{WORDS.chooseOne}</option>
            {[...years]
              .sort((a, b) => b - a)
              .map((one) => (
                <option key={one} value={one}>
                  {one}
                </option>
              ))}
          </SelectField>
        </div>
      </Fields>
      <Outcome busy={busy} problem={problem} />
      <div className="actions">
        <Button type="submit" busy={busy && WORDS.saving}>
          {saveLabel}
        </Button>
        {children}
      </div>
    </Form>
  );
}
