import { useState } from "react";
import { Link, useNavigate } from "react-router";
import type { Consent } from "../../api/api";
import { useParent } from "../../account/use-account";
import { Page } from "../../app/Page";
import { SAVING, SETTINGS } from "../../app/places";
import { useIsOpen } from "../../app/use-is-open";
import { useLoad } from "../../app/use-load";
import { useSave } from "../../app/use-save";
import { DRAFT, WORDS } from "../../copy/words";
import { Button, Fields, Form, Notice, Outcome, Tick } from "../../ui/controls";
import { DeleteAccount } from "./DeleteAccount";

/**
 * Step 1 (F01-S02). DECISION_PENDING: D33. The items and their words are the
 * server's, so adding or removing one needs no new screen.
 */
export function ConsentPage() {
  const { api, who, account, session } = useParent();
  const { data, waiting, reload } = useLoad(api.getConsent);
  const [justChanged, setJustChanged] = useState(false);
  const [declined, setDeclined] = useState(false);

  if (declined) {
    // Settings opens only for a parent who has agreed to everything before.
    const agreedBefore = data?.items.every((item) => item.first_accepted_at) === true;
    return (
      <Page title={WORDS.declinedTitle}>
        <p>{WORDS.declinedText}</p>
        {agreedBefore && session.storage_on && <p>{WORDS.declinedLater}</p>}
        <div className="actions">
          <Button
            onClick={() => {
              setDeclined(false);
            }}
          >
            {WORDS.readAgain}
          </Button>
          {agreedBefore && (
            <Link className="button other" to={SETTINGS}>
              {WORDS.settingsTitle}
            </Link>
          )}
        </div>
        <DeleteAccount />
      </Page>
    );
  }
  return (
    <Page title={WORDS.consentTitle} step={1}>
      <div className="who">
        <p>
          {WORDS.signedInAs} <strong>{who.email}</strong>
        </p>
        <Button kind="quiet" onClick={() => void account.signOut("/sign-in")}>
          {WORDS.otherSignIn}
        </Button>
      </div>
      {justChanged && <Notice>{WORDS.consentJustChanged}</Notice>}
      {data ? (
        <ConsentForm
          consent={data}
          // New words start with every box unticked.
          onTextChanged={() => {
            setJustChanged(true);
            reload();
          }}
          onDecline={() => {
            setDeclined(true);
          }}
        />
      ) : (
        waiting
      )}
    </Page>
  );
}

interface ConsentFormProps {
  consent: Consent;
  onTextChanged: () => void;
  onDecline: () => void;
}

function ConsentForm({ consent, onTextChanged, onDecline }: ConsentFormProps) {
  const { api, session, account } = useParent();
  const navigate = useNavigate();
  const isOpen = useIsOpen();
  const items = consent.items.filter((item) => item.accepted_at === null);
  const changedLater = items.some((item) => item.first_accepted_at);
  const [ticked, setTicked] = useState<readonly string[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const { busy, problem, setProblem, run } = useSave();

  async function agree() {
    const missing = items.filter(({ key }) => !ticked.includes(key));
    setErrors(Object.fromEntries(missing.map(({ key }) => [key, WORDS.tickThis])));
    if (missing.length > 0) {
      return;
    }
    const result = await run(() =>
      api.acceptItems(items.map(({ key, text_version }) => ({ key, text_version }))),
    );
    if (result === null) {
      return;
    }
    if ("refusal" in result) {
      if (result.refusal.reason === "text_changed") {
        onTextChanged();
      } else {
        setProblem(DRAFT.notSaved);
      }
      return;
    }
    if (session.storage_on === false && isOpen()) {
      // They were turning saving back on, so that is where they go next.
      await navigate(SAVING);
    }
    await account.refresh();
  }

  return (
    <Form errors={errors} onSubmit={() => void agree()}>
      {changedLater && <Notice>{WORDS.consentChanged}</Notice>}
      <p>{WORDS.consentIntro}</p>
      <Fields locked={busy}>
        {items.map(({ key, text }) => (
          <Tick
            key={key}
            label={text}
            checked={ticked.includes(key)}
            error={errors[key]}
            onChange={(checked) => {
              setTicked(checked ? [...ticked, key] : ticked.filter((one) => one !== key));
            }}
          />
        ))}
      </Fields>
      <Outcome busy={busy} problem={problem} />
      <div className="actions">
        <Button type="submit" busy={busy && WORDS.saving}>
          {WORDS.agree}
        </Button>
        <Button kind="quiet" busy={busy && WORDS.disagree} onClick={onDecline}>
          {WORDS.disagree}
        </Button>
        {changedLater && (
          <Link className="button quiet" to={SETTINGS}>
            {WORDS.settingsTitle}
          </Link>
        )}
      </div>
    </Form>
  );
}
