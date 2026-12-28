// The app's own small set of pieces. Every screen is made from these.
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
  type SubmitEvent,
} from "react";
import { WORDS } from "../copy/words";

type Kind = "main" | "other" | "quiet";
const classOf = (kind: Kind) => (kind === "main" ? "button" : `button ${kind}`);

interface ButtonProps extends ComponentProps<"button"> {
  kind?: Kind;
  /** What the button says while its work runs. It keeps focus and ignores presses. */
  busy?: string | false;
}

export function Button({ kind = "main", busy = false, children, onClick, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      className={classOf(kind)}
      aria-disabled={busy === false ? undefined : true}
      onClick={(event) => {
        if (busy !== false) {
          event.preventDefault();
        } else {
          onClick?.(event);
        }
      }}
      {...rest}
    >
      {busy === false ? children : busy}
    </button>
  );
}

/** True once `active` has lasted long enough for a parent to wonder. */
export function useSlow(active: boolean): boolean {
  const [isSlow, setIsSlow] = useState(false);
  useEffect(() => {
    if (!active) {
      return;
    }
    const timer = setTimeout(() => {
      setIsSlow(true);
    }, 3000);
    return () => {
      clearTimeout(timer);
      setIsSlow(false);
    };
  }, [active]);
  return isSlow;
}

/** A message about the page. A problem interrupts a screen reader; news waits. */
export function Notice({ kind = "news", children }: { kind?: "news" | "problem"; children: ReactNode }) {
  return (
    <div className={`notice ${kind}`} role={kind === "problem" ? "alert" : "status"}>
      {children}
    </div>
  );
}

interface OutcomeProps {
  /** The work is running. */
  busy: boolean;
  problem?: string | false | null | undefined;
  news?: string | null | undefined;
}

/**
 * What came of a press, above its button. Its place opens with the press and
 * stays, so that nothing below moves when the answer arrives. Both live regions
 * are there before their words, because some screen readers say only a change.
 */
export function Outcome({ busy, problem, news }: OutcomeProps) {
  const isSlow = useSlow(busy);
  const [isOpen, setIsOpen] = useState(false);
  if (!isOpen && (busy || problem || news)) {
    setIsOpen(true);
  }
  return (
    <div className={isOpen ? "outcome open" : "outcome"}>
      <div role="status">
        {news && <p className="notice news">{news}</p>}
        {isSlow && <p className="hint">{WORDS.stillTrying}</p>}
      </div>
      <div role="alert">{problem && <p className="notice problem">{problem}</p>}</div>
    </div>
  );
}

interface FormProps {
  children: ReactNode;
  /** Changing this to an object with errors moves focus to the first field at fault. */
  errors: object;
  onSubmit: () => void;
}

export function Form({ children, errors, onSubmit }: FormProps) {
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (Object.values(errors).some(Boolean)) {
      form.current?.querySelector<HTMLElement>("[aria-invalid=true]")?.focus();
    }
  }, [errors]);
  return (
    <form
      ref={form}
      noValidate
      onSubmit={(event: SubmitEvent) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      {children}
    </form>
  );
}

/**
 * The fields of a form, locked while a save runs. Otherwise a parent could change
 * one after it was sent, and read "Saved." about what never was (SR-04).
 */
export function Fields({ locked, children }: { locked: boolean; children: ReactNode }) {
  const frame = useRef<HTMLFieldSetElement>(null);
  const hadFocus = useRef<HTMLElement | null>(null);
  // Before the browser takes the focus from a field it has just locked.
  useLayoutEffect(() => {
    const active = document.activeElement;
    if (locked) {
      const isHere = active instanceof HTMLElement && frame.current?.contains(active) === true;
      hadFocus.current = isHere ? active : null;
    } else {
      if (active === document.body || active === hadFocus.current) {
        hadFocus.current?.focus();
      }
      hadFocus.current = null;
    }
  }, [locked]);
  return (
    <fieldset ref={frame} className="fields" role="presentation" disabled={locked}>
      {children}
    </fieldset>
  );
}

interface FieldProps {
  label: string;
  hint?: string | undefined;
  error?: string | undefined;
}

/** What links a field to its label, hint and error (AX-05). */
function useField({ hint, error }: FieldProps) {
  const id = useId();
  const parts = [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean);
  return {
    id,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": parts.length > 0 ? parts.join(" ") : undefined,
  };
}

function FieldFrame({ id, label, hint, error, children }: FieldProps & { id: string; children: ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {hint && (
        <p id={`${id}-hint`} className="hint">
          {hint}
        </p>
      )}
      {children}
      <FieldError id={id} error={error} />
    </div>
  );
}

function FieldError({ id, error }: { id: string; error: string | undefined }) {
  return (
    error && (
      <p id={`${id}-error`} className="field-error">
        {error}
      </p>
    )
  );
}

type TextFieldProps = FieldProps & Omit<ComponentProps<"input">, "id">;

export function TextField({ label, hint, error, ...input }: TextFieldProps) {
  const field = useField({ label, hint, error });
  return (
    <FieldFrame id={field.id} label={label} hint={hint} error={error}>
      <input {...input} {...field} />
    </FieldFrame>
  );
}

type SelectFieldProps = FieldProps & Omit<ComponentProps<"select">, "id">;

export function SelectField({ label, hint, error, children, ...select }: SelectFieldProps) {
  const field = useField({ label, hint, error });
  return (
    <FieldFrame id={field.id} label={label} hint={hint} error={error}>
      <select {...select} {...field}>
        {children}
      </select>
    </FieldFrame>
  );
}

type TickProps = FieldProps & { checked: boolean; onChange: (checked: boolean) => void };

/** A box to tick, with the whole row as its target. */
export function Tick({ label, hint, error, checked, onChange }: TickProps) {
  const field = useField({ label, hint, error });
  return (
    <div className="field">
      <div className="tick card">
        <input
          type="checkbox"
          checked={checked}
          onChange={(event) => {
            onChange(event.target.checked);
          }}
          {...field}
        />
        <div>
          <label htmlFor={field.id}>{label}</label>
          {hint && (
            <p id={`${field.id}-hint`} className="hint">
              {hint}
            </p>
          )}
        </div>
      </div>
      <FieldError id={field.id} error={error} />
    </div>
  );
}

interface ChoiceProps {
  name: string;
  title: string;
  checked: boolean;
  onChoose: () => void;
  children: ReactNode;
}

/** One of several equal choices. Its details are its description, not its name. */
export function Choice({ name, title, checked, onChoose, children }: ChoiceProps) {
  const id = useId();
  return (
    <div className="choice card">
      <input
        type="radio"
        id={id}
        name={name}
        checked={checked}
        onChange={onChoose}
        aria-describedby={`${id}-details`}
      />
      <div>
        <label htmlFor={id}>{title}</label>
        <div id={`${id}-details`}>{children}</div>
      </div>
    </div>
  );
}
