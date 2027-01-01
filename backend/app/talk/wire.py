"""What goes to the parent's device: the contract's shapes (api/openapi.yaml),
made from what may be sent. It writes no words of its own and decides nothing:
an ordinary answer is taken only from a `Releasable`."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, cast
from uuid import UUID

from app.core.log import log_event
from app.talk.ports import Block, Label, Mark, Step
from app.talk.release import Releasable
from app.talk.turn import Answer, Concern, Failed, Help, Outcome, Refused

# How each part and source is named for the screen. A part with no name here is
# never sent: an answer that holds one is a fault, not a shortened answer.
TYPES = {
    "acknowledgement": "acknowledgement",
    "explanation": "explanation",
    "rationale": "explanation",
    "wording": "wording",
    "script": "wording",
    "action": "action",
    "caution": "caution",
    "exclusion": "exclusion",
    "uncertainty": "uncertainty",
    "disclosure": "disclosure",
    "question": "question",
    "notice": "notice",
    "safety": "notice",
}
# Reviewed words are "locked"; only words a model changed are "adapted".
SOURCES = {
    "locked": "locked",
    "card": "locked",
    "bundle": "locked",
    "template": "locked",
    "model": "adapted",
}


class Words(Protocol):
    """Reviewed words, resident on the server. Talk writes none."""

    urgent_help: str
    # Shown where saved advice cannot be shown, so that there is no silent gap.
    advice_unavailable: str

    def message(self, code: str, reason: str | None) -> str: ...


class _Contact(Protocol):
    name: str
    number: str


class _Reply(Protocol):
    """What is read of safety's reply. Only the route may import its front door."""

    text: str
    mark: Mark | None
    contacts: Sequence[_Contact]
    save_status: str


class Unsendable(Exception):
    """An answer that cannot be put into the contract's shape."""


STATUS = {
    "invalid_input": 400,
    "not_signed_in": 401,
    "sign_in_unavailable": 503,
    "not_allowed": 403,
    "not_found": 404,
    "in_progress": 409,
    "id_reused": 409,
    "rate_limited": 429,
    "model_unavailable": 503,
    "storage_unavailable": 503,
}


def mark(value: Mark) -> dict[str, str]:
    return {"boot": str(value[0]), "epoch": str(value[1])}


def blocks(parts: Sequence[Block]) -> list[dict[str, Any]]:
    if not parts or any(p.kind not in TYPES or p.source not in SOURCES for p in parts):
        raise Unsendable
    return [
        {
            "type": TYPES[p.kind],
            "source": SOURCES[p.source],
            "text": p.text,
            "claim_ids": list(p.claim_ids),
        }
        for p in parts
    ]


def step(question: Step | None) -> dict[str, Any]:
    if question is None:
        return {"type": "none"}
    shape: dict[str, Any] = {"type": "question", "purpose": question.purpose, "text": question.text}
    if question.purpose != "fact":
        return shape
    if question.prompt_id is None or question.question_version is None:
        raise Unsendable
    return shape | {
        "prompt_id": str(question.prompt_id),
        "question_version": str(question.question_version),
        "options": [],  # until a tapped answer can be stored
    }


def routine(
    *,
    kind: str,
    reply_id: UUID,
    conversation_id: UUID,
    message: UUID,
    child: str | None,
    parts: Sequence[Block],
    cards: Sequence[tuple[str, int]],
    question: Step | None,
    label: Label,
    family_mark: Mark,
    gated: Mark,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "reply_id": str(reply_id),
        "conversation_id": str(conversation_id),
        "client_message_id": str(message),
        "child_id": child,
        "blocks": blocks(parts),
        "cards": [{"version_id": version, "content_class": held} for version, held in cards],
        "next_step": step(question),
        "save_status": "saved",
        "label": label,
        "withdrawn": label == "withdrawn",
        "family_safety_mark": mark(family_mark),
        "gated_at": mark(gated),
    }


def released(answer: Releasable) -> dict[str, Any]:
    """An ordinary answer, and only ever from the release point."""
    if type(answer) is not Releasable:
        raise Unsendable
    return routine(
        kind=answer.kind,
        reply_id=answer.reply_id,
        conversation_id=answer.conversation_id,
        message=answer.turn,
        child=answer.child,
        parts=answer.blocks,
        cards=answer.cards,
        question=answer.step,
        label=answer.label,
        family_mark=answer.gated,
        gated=answer.gated,
    )


def help_body(
    texts: Sequence[str],
    *,
    family_mark: Mark | None,
    save_status: str,
    contacts: Sequence[tuple[str, str]] = (),
    saved_as: tuple[UUID, UUID] | None = None,  # reply and conversation
    conversation: UUID | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": "safety",
        "blocks": [{"type": "notice", "source": "locked", "text": text} for text in texts],
        "cards": [],
        "next_step": {"type": "none"},
        # Help for a family that cannot be named is never called saved or asked to be.
        "save_status": save_status if family_mark is not None else "failed",
    }
    if family_mark is not None:
        body["family_safety_mark"] = mark(family_mark)
        if contacts:
            body["contacts"] = [
                {"name": name} | ({"number": number} if number else {}) for name, number in contacts
            ]
        if saved_as is not None:
            body["reply_id"], body["conversation_id"] = map(str, saved_as)
        elif conversation is not None:
            body["conversation_id"] = str(conversation)
    return body


type Contacts = Sequence[tuple[str, str]]


def safety(
    reply: object,
    words: Words,
    *,
    contacts: Contacts = (),
    conversation: UUID | None = None,
    saved_as: tuple[UUID, UUID] | None = None,
) -> dict[str, Any]:
    """T6's reply. If it cannot be shaped, the bundled urgent help goes instead.
    `contacts` are the family's, for help that carries none of its own."""
    try:
        made = cast(_Reply, reply)
        if not made.text:
            raise Unsendable
        # "saved" may be said only with the ids of what is saved.
        status = made.save_status
        if status == "saved" and saved_as is None:
            status = "unconfirmed"
        own = [(contact.name, contact.number) for contact in made.contacts]
        return help_body(
            [made.text],
            family_mark=made.mark,
            save_status=status,
            contacts=own or contacts,
            saved_as=saved_as,
            conversation=conversation,
        )
    except Exception as error:  # noqa: BLE001 - help is never replaced by a failure
        log_event("talk_failed", "error", stage="help_body", exception=type(error).__name__)
        return help_body([words.urgent_help], family_mark=None, save_status="failed")


def refusal(
    code: str, words: Words, reason: str | None = None, retry_after: int | None = None
) -> tuple[int, dict[str, Any]]:
    body: dict[str, Any] = {"code": code, "message": words.message(code, reason)}
    if reason is not None:
        body["reason"] = reason
    if retry_after is not None:
        body["retry_after"] = retry_after
    return STATUS[code], body


def respond(outcome: Outcome, words: Words, contacts: Contacts = ()) -> tuple[int, dict[str, Any]]:
    """The status and body for what one message came to. The caller writes it
    with no `await` first, then awaits `outcome.sent()` if it has one."""
    match outcome:
        case Answer(answer):
            try:
                return 200, released(answer)
            except Unsendable:
                log_event("talk_failed", "error", stage="answer_body", exception="Unsendable")
                return refusal("model_unavailable", words)
        case Help(reply, _, conversation, saved_as):
            return 200, safety(
                reply, words, contacts=contacts, conversation=conversation, saved_as=saved_as
            )
        case Concern():
            return 200, help_body([words.urgent_help], family_mark=None, save_status="failed")
        case Refused(_, code, reason, retry_after):
            return refusal(code, words, reason, retry_after)
        case Failed(code, superseded):
            return refusal(code, words, "superseded_by_safety" if superseded else None)
