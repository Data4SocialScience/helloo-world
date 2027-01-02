// An answer or urgent help, as the server worded it. The app adds headings and
// buttons, never advice or safety words.
import { useState } from "react";
import { Link } from "react-router";
import type { Child } from "../../api/api";
import { DRAFT, WORDS } from "../../copy/words";
import { Button } from "../../ui/controls";
import type { Talk } from "./store";
import type { Item, Reply, ReplyBlock } from "./thread";

interface Props {
  item: Item;
  reply: Reply;
  talk: Talk;
  children: Child[];
}

const HEADINGS: Partial<Record<string, string>> = WORDS.answerHeadings;

/** Each part under its heading; parts of one kind that follow each other share it. */
function Parts({ blocks }: { blocks: ReplyBlock[] }) {
  return blocks.map((block, at) => {
    const heading = block.type === blocks[at - 1]?.type ? undefined : HEADINGS[block.type];
    return (
      <div key={`${block.type}-${String(at)}`} className={`part part-${block.type}`}>
        {heading && <h2>{heading}</h2>}
        <p dir="auto">{block.text}</p>
      </div>
    );
  });
}

export function ReplyView({ item, reply, talk, children }: Props) {
  return reply.kind === "safety" ? (
    <Help reply={reply} />
  ) : (
    <Answer item={item} reply={reply} talk={talk} children={children} />
  );
}

function Answer({
  item,
  reply,
  talk,
  children,
}: Props & { reply: Exclude<Reply, { kind: "safety" }> }) {
  const alias = children.find((child) => child.id === reply.childId)?.alias;
  const { question } = reply;
  return (
    <div className="card reply">
      {alias !== undefined && <p className="hint">{WORDS.forChild(alias)}</p>}
      <Parts blocks={reply.blocks} />
      {reply.label !== "current" && item.text !== null && (
        <Button
          kind="other"
          onClick={() => {
            talk.ask(item.text ?? "", item.childId);
          }}
        >
          {DRAFT.askAgain}
        </Button>
      )}
      {question && (
        <div className="question">
          <h2>{WORDS.oneQuestion}</h2>
          <p dir="auto">{question.text}</p>
          {question.purpose === "which_child" && item.text !== null && (
            <div className="chips">
              {children.map((child) => (
                <button
                  key={child.id}
                  type="button"
                  className="chip"
                  onClick={() => {
                    talk.ask(item.text ?? "", child.id);
                  }}
                >
                  <bdi>{child.alias}</bdi>
                </button>
              ))}
            </div>
          )}
          {question.purpose === "add_child" && <Link to="/children/new">{WORDS.addChildTitle}</Link>}
          {question.purpose === "fact" && <p className="hint">{WORDS.typeAnswer}</p>}
        </div>
      )}
      {reply.cited && <p className="hint">{DRAFT.reviewedGuidance}</p>}
      <p className="hint">{WORDS.answerSaved}</p>
    </div>
  );
}

/** Calm, plain and first: no alarming colour, as a child may be looking. */
function Help({ reply }: { reply: Extract<Reply, { kind: "safety" }> }) {
  const [skipped, setSkipped] = useState(false);
  const { contacts = [], question, saveStatus } = reply;
  return (
    <section className="card help" aria-label={WORDS.urgentHelp}>
      {reply.blocks.map((block, at) => (
        <p key={at} dir="auto">
          {block.text}
        </p>
      ))}
      {contacts.map(({ name, number }) =>
        number === undefined ? (
          <p key={name}>{name}</p>
        ) : (
          <a key={name} className="button" href={`tel:${number.replace(/[^\d+*#]/g, "")}`}>
            {WORDS.call(name)}
          </a>
        ),
      )}
      {question && !skipped && (
        <div className="question">
          <p dir="auto">{question.text}</p>
          {question.purpose === "country" && (
            <Button
              kind="quiet"
              onClick={() => {
                setSkipped(true);
              }}
            >
              {WORDS.skipQuestion}
            </Button>
          )}
        </div>
      )}
      {saveStatus === "failed" && <p className="hint">{WORDS.notKept}</p>}
      {saveStatus === "saved" && <p className="hint">{WORDS.answerSaved}</p>}
    </section>
  );
}
