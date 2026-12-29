import { useEffect, useState } from "react";
import { useAccount } from "../../account/use-account";
import { DRAFT, WORDS } from "../../copy/words";
import type { CheckCodeResult, SendCodeResult } from "../../sign-in/sign-in";
import { Button, Form, Outcome, TextField } from "../../ui/controls";

const NEW_CODE_AFTER_MS = 60_000;

const PROBLEMS: Partial<Record<SendCodeResult | CheckCodeResult, string>> = {
  unavailable: DRAFT.signInDown,
  too_many: WORDS.tooMany,
};

/** Step one of the email code: where to send it. */
export function EmailStep({
  onSent,
  startWith = "",
}: {
  onSent: (email: string) => void;
  startWith?: string;
}) {
  const { signIn } = useAccount();
  const [email, setEmail] = useState(startWith);
  const [errors, setErrors] = useState<{ email?: string }>({});
  const [problem, setProblem] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);

  async function send() {
    const address = email.trim();
    setProblem(undefined);
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(address)) {
      setErrors({ email: WORDS.emailInvalid });
      return;
    }
    setErrors({});
    setBusy(true);
    const result = await signIn.sendCode(address);
    setBusy(false);
    if (result === "sent") {
      onSent(address);
    } else if (result === "bad_email") {
      setErrors({ email: WORDS.emailInvalid });
    } else {
      setProblem(PROBLEMS[result]);
    }
  }

  return (
    <Form errors={errors} onSubmit={() => void send()}>
      <TextField
        label={WORDS.email}
        type="email"
        inputMode="email"
        autoComplete="email"
        autoCapitalize="none"
        spellCheck={false}
        value={email}
        error={errors.email}
        onChange={(event) => {
          setEmail(event.target.value);
        }}
      />
      <Outcome busy={busy} problem={problem} />
      <Button type="submit" busy={busy && WORDS.sending}>
        {WORDS.sendCode}
      </Button>
    </Form>
  );
}

/** Step two: the code from the email. A code, never a link. */
export function CodeStep({ email, onOtherEmail }: { email: string; onOtherEmail: () => void }) {
  const { signIn } = useAccount();
  const [code, setCode] = useState("");
  const [errors, setErrors] = useState<{ code?: string }>({});
  const [problem, setProblem] = useState<string | undefined>();
  const [news, setNews] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(1);
  const [canResend, setCanResend] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => {
      setCanResend(true);
    }, NEW_CODE_AFTER_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [sent]);

  // Going back from this step gives up the code. Its late answer must not sign
  // anyone in on a page the parent has left.
  useEffect(() => () => {
    signIn.giveUpCode();
  }, [signIn]);

  async function check() {
    const digits = code.replace(/\s/g, "");
    setProblem(undefined);
    setNews(undefined);
    // Supabase's own pages mention both six and eight digits.
    if (!/^\d{6,10}$/.test(digits)) {
      setErrors({ code: WORDS.codeInvalid });
      return;
    }
    setErrors({});
    setBusy(true);
    const result = await signIn.checkCode(email, digits);
    setBusy(false);
    if (result === "wrong") {
      setErrors({ code: WORDS.codeWrong });
    } else {
      setProblem(PROBLEMS[result]);
    }
  }

  async function resend() {
    setCanResend(false);
    setProblem(undefined);
    const result = await signIn.sendCode(email);
    if (result === "sent") {
      setNews(WORDS.newCodeSent);
      setSent(sent + 1);
    } else {
      setProblem(PROBLEMS[result] ?? DRAFT.signInDown);
      setCanResend(true);
    }
  }

  return (
    <Form errors={errors} onSubmit={() => void check()}>
      <p>
        {WORDS.codeSentTo} <strong>{email}</strong>.
      </p>
      <TextField
        label={WORDS.code}
        className="code"
        type="text"
        inputMode="numeric"
        autoComplete="one-time-code"
        value={code}
        error={errors.code}
        onChange={(event) => {
          setCode(event.target.value);
        }}
      />
      <Outcome busy={busy} problem={problem} news={news} />
      <Button type="submit" busy={busy && WORDS.checking}>
        {WORDS.signIn}
      </Button>
      <p className="hint">{WORDS.codeWait}</p>
      <div className="actions">
        {/* Its place is kept, so the button below never moves. */}
        <Button
          kind="other"
          onClick={() => void resend()}
          style={{ visibility: canResend ? "visible" : "hidden" }}
        >
          {WORDS.newCode}
        </Button>
        <Button kind="quiet" onClick={onOtherEmail}>
          {WORDS.otherEmail}
        </Button>
      </div>
    </Form>
  );
}
