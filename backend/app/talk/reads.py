"""The conversation read again (GET /api/conversation).

An answer that reached a device before is history and is shown with its label.
One never confirmed is delivered as current on this read, through the same
release point as a fresh one. The family's mark is read last, so that a concern
found while the rest was being read folds what came before it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from app.core.log import log_event
from app.records import FamilyScope
from app.talk.ports import Block, Guidance, Label, Mark, Past, Records, Safety, Stored, Turn
from app.talk.release import Releasable, release_stored
from app.talk.turn import After, TurnLimits, _bounded, _nothing
from app.talk.wire import Contacts, Words, help_body, mark, refusal, released, routine


class Marked(Safety, Protocol):
    def latest_mark(self, family: UUID) -> Mark | None:
        """The family's latest detection, or None while history is unreadable."""
        ...


@dataclass(frozen=True)
class Reading:
    status: int
    body: dict[str, Any] = field(repr=False)
    # Awaited once the body is written: the answers first delivered by this read.
    sent: After = field(default=_nothing, compare=False)


@dataclass(frozen=True)
class _Turn:
    state: str
    reply: dict[str, Any] | None = None
    child: str | None = None
    confirm: UUID | None = None


async def conversation(
    family: FamilyScope,
    safety: Marked,
    guidance: Guidance,
    records: Records,
    words: Words,
    limits: TurnLimits,
    *,
    limit: int,
    contacts: Contacts = (),
) -> Reading:
    """`contacts` are the family's, checked now; saved help carries none."""
    try:
        history = await asyncio.wait_for(records.history(family, limit), limits.open_s)
        if history.paused is not None:
            return Reading(*refusal("not_allowed", words, history.paused))
        family_mark = safety.latest_mark(family.family_id)
        if family_mark is None:
            return Reading(*refusal("storage_unavailable", words))
        ports = (safety, guidance, records, words, limits)
        read = [
            await _read(family, past, history.conversation_id, family_mark, *ports)
            for past in history.turns
        ]
        family_mark = safety.latest_mark(family.family_id) or family_mark
        turns = [
            {
                "client_message_id": str(past.message),
                "received_at": past.received_at.isoformat(),
                "text": past.text,
                "child_id": turn.child,
                "state": turn.state,
                "delivered_at": None
                if past.delivered_at is None
                else past.delivered_at.isoformat(),
                "reply": _help(past, history.conversation_id, family_mark, words, contacts)
                if past.helped
                else turn.reply,
            }
            for past, turn in zip(history.turns, read, strict=True)
        ]
    except Exception as error:  # noqa: BLE001 - nothing may leave this boundary
        log_event("talk_failed", "error", stage="conversation", exception=type(error).__name__)
        return Reading(*refusal("storage_unavailable", words))
    body = {
        "conversation_id": None
        if history.conversation_id is None
        else str(history.conversation_id),
        "turns": turns,
        "next_cursor": None,  # earlier pages arrive with the next step
        "family_safety_mark": mark(family_mark),
    }
    confirm = [(past, turn.confirm) for past, turn in zip(history.turns, read, strict=True)]

    async def sent() -> None:
        for past, reply_id in confirm:
            if reply_id is not None:
                turn = Turn(family, past.message, past.text or "")
                await _bounded(
                    "mark_delivered", records.mark_delivered(turn, reply_id), limits.commit_s
                )

    return Reading(200, body, sent)


def _help(
    past: Past,
    conversation_id: UUID | None,
    family_mark: Mark,
    words: Words,
    contacts: Contacts,
) -> dict[str, Any]:
    """Saved help as history: its words, with the contacts that hold now."""
    if past.reply_id is None or conversation_id is None:
        raise LookupError("saved help without its record")
    return help_body(
        past.help or (words.urgent_help,),
        family_mark=family_mark,
        save_status="saved",
        saved_as=(past.reply_id, conversation_id),
        contacts=contacts,
    )


async def _read(
    family: FamilyScope,
    past: Past,
    conversation_id: UUID | None,
    family_mark: Mark,
    safety: Marked,
    guidance: Guidance,
    records: Records,
    words: Words,
    limits: TurnLimits,
) -> _Turn:
    stored = past.answer
    if past.helped:
        return _Turn("answered")
    if stored is None:
        if past.reply_id is not None:
            return _Turn("answered")  # its words are no longer kept
        return _Turn("answering" if past.answering else "not_answered")
    if past.unreadable:
        return _unshown(past, stored, words, family_mark)
    child = None if stored.child is None else UUID(stored.child)
    turn = Turn(family, past.message, past.text or "", conversation_id, child)
    try:
        label = await asyncio.wait_for(guidance.label(stored.cards, turn), limits.commit_s)
        notice = guidance.notice(label)
        if past.delivered_at is None and past.text is not None:
            admitted = await safety.admit(turn, 0)
            answer = (
                None
                if admitted is None
                else release_stored(
                    past.message,
                    admitted=admitted,
                    stored=stored,
                    label=label,
                    notice=notice,
                    current=safety.current,
                    detected_since=lambda gated: safety.detected_since(family.family_id, gated),
                )
            )
            if isinstance(answer, Releasable):
                return _Turn("answered", released(answer), stored.child, stored.reply_id)
            if answer is None or answer.reason != "superseded_by_safety":
                return _Turn("answering", None, stored.child)  # read again shortly
            await _bounded(
                "mark_superseded",
                records.mark_superseded(turn, stored.reply_id),
                limits.commit_s,
            )
            latest = safety.latest_mark(family.family_id) or family_mark
            return _history(past, stored, label, notice, True, latest)
        overtaken = stored.superseded or family_mark > stored.gated
        return _history(past, stored, label, notice, overtaken, family_mark)
    except Exception as error:  # noqa: BLE001 - one answer that cannot be shown
        log_event("talk_failed", "error", stage="history", exception=type(error).__name__)
        return _unshown(past, stored, words, family_mark)


def _unshown(past: Past, stored: Stored, words: Words, family_mark: Mark) -> _Turn:
    """Advice that cannot be checked is not shown, and the parent is told so."""
    notice = Block("notice", "bundle", (), words.advice_unavailable)
    body = routine(
        kind=stored.kind,
        reply_id=stored.reply_id,
        conversation_id=stored.conversation_id,
        message=past.message,
        child=stored.child,
        parts=(notice,),
        cards=(),
        question=None,
        label="being_reviewed",
        family_mark=family_mark,
        gated=stored.gated,
    )
    return _Turn("answered", body, stored.child)


def _history(
    past: Past,
    stored: Stored,
    label: Label,
    notice: Block,
    overtaken: bool,
    family_mark: Mark,
) -> _Turn:
    """An answer shown as history. Advice that no longer holds gives way to its
    notice; advice overtaken by a concern keeps its words, and the screen folds
    it."""
    parts, cards, question = stored.blocks, stored.cards, stored.step
    if label != "current":
        parts, cards, question = (notice,), (), None
    elif overtaken:
        label = "superseded"
    body = routine(
        kind=stored.kind,
        reply_id=stored.reply_id,
        conversation_id=stored.conversation_id,
        message=past.message,
        child=stored.child,
        parts=parts,
        cards=cards,
        question=question,
        label=label,
        family_mark=family_mark,
        gated=stored.gated,
    )
    return _Turn("answered", body, stored.child)
