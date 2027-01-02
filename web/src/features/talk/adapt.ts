// The server's shapes (api/openapi.yaml) as the screen's state logic reads them.
import type { ConversationTurn, MessageReply } from "../../api/api";
import type { Mark, Question, ReadTurn, Reply } from "./thread";

export interface Arrived {
  reply: Reply;
  /** The family's mark, or null for help that names no family. */
  mark: Mark | null;
  conversationId: string | null;
}

const blocksOf = (reply: MessageReply) => reply.blocks.map(({ type, text }) => ({ type, text }));

export function arrived(reply: MessageReply): Arrived {
  const mark = reply.family_safety_mark ?? null;
  const conversationId = reply.conversation_id ?? null;
  if (reply.kind === "safety") {
    const step = reply.next_step;
    // The one question about a fact carries no purpose; the other asks the country.
    const question: Question | undefined =
      step.type !== "question"
        ? undefined
        : { purpose: "purpose" in step ? step.purpose : "fact", text: step.text };
    return {
      reply: {
        kind: "safety",
        blocks: blocksOf(reply),
        contacts: reply.contacts ?? [],
        saveStatus: reply.save_status,
        ...(question && { question }),
      },
      mark,
      conversationId,
    };
  }
  const step = reply.next_step;
  return {
    reply: {
      kind: reply.kind,
      blocks: blocksOf(reply),
      label: reply.label,
      gatedAt: reply.gated_at,
      childId: reply.child_id,
      cited: reply.cards.length > 0,
      ...(step.type === "question" && { question: { purpose: step.purpose, text: step.text } }),
    },
    mark,
    conversationId,
  };
}

export function turnFrom(turn: ConversationTurn): ReadTurn {
  return {
    id: turn.client_message_id,
    text: turn.text,
    childId: turn.child_id,
    receivedAt: Date.parse(turn.received_at),
    state: turn.state,
    deliveredAt: turn.delivered_at === null ? null : Date.parse(turn.delivered_at),
    reply: turn.reply === null ? null : arrived(turn.reply).reply,
  };
}
