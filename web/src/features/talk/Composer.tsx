// Where the parent writes. Send is never held back for a missing choice: the
// words must reach the safety check.
import { useId, useRef } from "react";
import type { Child } from "../../api/api";
import { WORDS } from "../../copy/words";
import type { Talk, TalkState } from "./store";
import { canSend, MAX_CHARS } from "./thread";

/** When the count is shown. */
const NEAR = MAX_CHARS - 500;

interface Props {
  talk: Talk;
  state: TalkState;
  children: Child[];
}

export function Composer({ talk, state, children }: Props) {
  const id = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  const used = Array.from(state.draft).length;
  const ready = canSend(state.draft);
  return (
    <form
      className="composer"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready) {
          talk.send();
          // Back to the box before Send switches off under the parent's focus,
          // which would leave a keyboard nowhere to go from.
          box.current?.focus();
        }
      }}
    >
      {children.length > 1 && (
        <div className="chips" role="group" aria-label={WORDS.about}>
          <span aria-hidden="true">{WORDS.about}:</span>
          {children.map((child) => (
            <button
              key={child.id}
              type="button"
              className="chip"
              aria-pressed={state.childId === child.id}
              onClick={() => {
                talk.choose(state.childId === child.id ? null : child.id);
              }}
            >
              <bdi>{child.alias}</bdi>
            </button>
          ))}
        </div>
      )}
      <label htmlFor={id}>{WORDS.yourMessage}</label>
      <div className="write">
        <textarea
          ref={box}
          id={id}
          rows={2}
          dir="auto"
          value={state.draft}
          onChange={(event) => {
            talk.type(event.target.value);
          }}
        />
        <button type="submit" className="button" disabled={!ready}>
          {WORDS.send}
        </button>
      </div>
      {used > NEAR && <p className="hint">{WORDS.charsUsed(used, MAX_CHARS)}</p>}
    </form>
  );
}
