// One message and what came of it.
import { useEffect, useState } from "react";
import type { Child } from "../../api/api";
import { reviewedLine } from "../../copy/register";
import { DRAFT, WORDS } from "../../copy/words";
import { Button } from "../../ui/controls";
import { ReplyView } from "./ReplyView";
import type { Talk } from "./store";
import { waitingStage, type Fold, type Item } from "./thread";

/** Refusals after which the same words would never be accepted. */
const NEVER = ["invalid_input", "id_reused", "not_found"];

interface Props {
  item: Item;
  fold: Fold | null;
  paused: boolean;
  talk: Talk;
  children: Child[];
}

export function Exchange({ item, fold, paused, talk, children }: Props) {
  const { phase, reply } = item;
  const answer = reply && (
    <ReplyView item={item} reply={reply} talk={talk} children={children} />
  );
  return (
    <article className="exchange">
      <p className="words">
        <span className="visually-hidden">{WORDS.youWrote}: </span>
        {item.text === null ? (
          <span className="hint">{WORDS.wordsGone}</span>
        ) : (
          <bdi>{item.text}</bdi>
        )}
      </p>
      <div id={`answer-${item.id}`} className="answer">
        {(phase === "sending" || phase === "answering") && <Waiting sent={phase === "sending"} />}
        {phase === "queued" && (
          <>
            <p className="hint">{DRAFT.willSend}</p>
            <Button
              kind="quiet"
              onClick={() => {
                talk.cancel(item.id);
              }}
            >
              {WORDS.cancel}
            </Button>
          </>
        )}
        {(phase === "no_answer" || phase === "not_sent" || phase === "refused") && (
          <Failure item={item} paused={paused} talk={talk} />
        )}
        {answer &&
          (fold === "written_before" ? (
            <details className="folded">
              <summary>{DRAFT.writtenBefore}</summary>
              {answer}
            </details>
          ) : (
            answer
          ))}
      </div>
    </article>
  );
}

/** Neutral lines while waiting. They never say what is being checked. */
function Waiting({ sent }: { sent: boolean }) {
  const [elapsed, setElapsed] = useState(sent ? 0 : 1000);
  useEffect(() => {
    const timers = [1000, 6000].map((at) =>
      setTimeout(() => {
        setElapsed(at);
      }, at),
    );
    return () => {
      timers.forEach(clearTimeout);
    };
  }, []);
  const lines = {
    sending: WORDS.sending,
    finding: WORDS.findingAnswer,
    still: WORDS.stillWorking,
  };
  return (
    <p className="hint" role="status">
      {lines[waitingStage(elapsed)]}
    </p>
  );
}

function Failure({ item, paused, talk }: { item: Item; paused: boolean; talk: Talk }) {
  const { phase, notice, code } = item;
  // Nothing of ours arrived: only the words bundled with the app can be shown.
  const unreached = notice === null && code === null;
  const title =
    phase === "not_sent" ? WORDS.notSent : phase === "no_answer" ? DRAFT.notAnswered : null;
  const again = !paused && item.text !== null && !(code !== null && NEVER.includes(code));
  return (
    <>
      {title && <p className="state">{title}</p>}
      {/* The server's reviewed words, shown unchanged. */}
      {notice !== null && <p className="notice problem">{notice}</p>}
      {unreached && (
        <>
          {phase === "no_answer" && <p>{WORDS.noAnswerYet}</p>}
          <p className="reviewed">{reviewedLine("OFFLINE_SAFETY_LINE")}</p>
          <p className="reviewed">{reviewedLine("URGENT_HELP_CARD")}</p>
        </>
      )}
      {again && (
        <Button
          kind="other"
          onClick={() => {
            talk.retry(item.id);
          }}
        >
          {WORDS.tryAgain}
        </Button>
      )}
    </>
  );
}
