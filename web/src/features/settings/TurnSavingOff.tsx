import { useState } from "react";
import { useNavigate } from "react-router";
import type { Answer, Consent } from "../../api/api";
import { useParent } from "../../account/use-account";
import { PAUSED } from "../../app/places";
import { useSave } from "../../app/use-save";
import { WORDS } from "../../copy/words";
import { Button, Notice, Outcome } from "../../ui/controls";
import { StorageExplanation } from "../onboarding/StorageExplanation";

interface TurnSavingOffProps {
  consent: Consent;
  /** Reads the new words, which the parent then sees here. */
  onTextChanged: () => Promise<void>;
  /** Back to Settings, which reads again whether saving is on. */
  onDone: (result: "kept" | "unclear") => void;
}

const isNewText = (answer: Answer<Consent>) =>
  !answer.ok && answer.why === "refused" && answer.refusal.reason === "text_changed";

/**
 * The confirmation (F06-S02), in the saving step's own words. DECISION_PENDING:
 * D10: the app stops, and nothing is deleted unless the parent deletes it.
 */
export function TurnSavingOff({ consent, onTextChanged, onDone }: TurnSavingOffProps) {
  const { api, account } = useParent();
  const navigate = useNavigate();
  const { busy, problem, run } = useSave();
  const [textChanged, setTextChanged] = useState(false);

  async function turnOff() {
    const result = await run(async () => {
      const answer = await api.chooseStorage({
        storage_on: false,
        text_version: consent.storage_wording.text_version,
        version: consent.storage.version,
      });
      if (isNewText(answer)) {
        await onTextChanged();
      }
      return answer;
    });
    if (result && "refusal" in result && result.refusal.reason === "text_changed") {
      setTextChanged(true);
      return;
    }
    // Ask what is true now: the answer may be lost although the choice was saved.
    await account.recheck();
    const now = account.getState();
    if (now.status !== "ready" || now.ended) {
      return;
    }
    if (now.session.storage_on === false) {
      await navigate(PAUSED);
    } else {
      onDone("unclear");
    }
  }

  return (
    <>
      {textChanged && <Notice>{WORDS.consentJustChanged}</Notice>}
      <p>{WORDS.turnOffIntro}</p>
      <div className="card">
        <StorageExplanation wording={consent.storage_wording} on={false} />
      </div>
      <p>{WORDS.nothingDeleted}</p>
      <Outcome busy={busy} problem={problem} />
      <div className="actions">
        <Button busy={busy && WORDS.saving} onClick={() => void turnOff()}>
          {WORDS.turnSavingOff}
        </Button>
        <Button
          kind="other"
          busy={busy && WORDS.keepSavingOn}
          onClick={() => {
            onDone("kept");
          }}
        >
          {WORDS.keepSavingOn}
        </Button>
      </div>
      {/* Named and explained, but not offered: T13 builds it (register: delete-saved). */}
      <section className="aside" aria-label={WORDS.deleteSaved}>
        <h2>{WORDS.deleteSaved}</h2>
        <p>{WORDS.deleteSavedUnavailable}</p>
      </section>
    </>
  );
}
