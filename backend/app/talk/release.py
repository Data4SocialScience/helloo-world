"""The single place an ordinary answer is released (SR-02, SR-09 G2 and G7).

Nothing else may build a `Releasable`, and only a `Releasable` is ever sent as
an ordinary answer. A fresh answer needs all of: an admission, a clear input
assessment, a draft that passed the output check, a commit of that same draft,
and the safety gate. A saved answer sent again needs the admission, the stored
record and the same gate. Every ingredient must belong to this message.

The safety gate is asked last, with no `await` between it and the caller's
write.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.talk.ports import (
    Admitted,
    Block,
    Checked,
    Cleared,
    Committed,
    Kind,
    Label,
    Mark,
    Stored,
)

_SEAL = object()


@dataclass(frozen=True)
class Releasable:
    turn: UUID
    reply_id: UUID
    conversation_id: UUID
    kind: Kind
    blocks: tuple[Block, ...] = field(repr=False)
    cards: tuple[tuple[str, int], ...]
    child: str | None
    label: Label
    gated: Mark
    seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.seal is not _SEAL:
            raise TypeError("an answer is built only by the release functions")


@dataclass(frozen=True)
class Withheld:
    """Why nothing may be sent: a fixed code, never content."""

    reason: str


def release(
    turn: UUID,
    *,
    admitted: object,
    cleared: object,
    checked: object,
    committed: object,
    label: Label,
    notice: Block,
    current: Callable[[Admitted], bool],
) -> Releasable | Withheld:
    """A fresh answer, immediately before it is written."""
    if type(admitted) is not Admitted or admitted.turn != turn:
        return Withheld("admission")
    if type(cleared) is not Cleared or cleared.turn != turn:
        return Withheld("assessment")
    if type(checked) is not Checked or checked.turn != turn:
        return Withheld("output_check")
    if type(committed) is not Committed or committed.turn != turn or committed.checked != checked:
        return Withheld("commit")
    draft = checked.draft
    return _gate(
        turn,
        committed.reply_id,
        committed.conversation_id,
        draft.kind,
        draft.blocks,
        draft.cards,
        draft.child,
        label,
        notice,
        admitted,
        current,
    )


def release_stored(
    turn: UUID,
    *,
    admitted: object,
    stored: object,
    label: Label,
    notice: Block,
    current: Callable[[Admitted], bool],
    detected_since: Callable[[Mark], bool],
) -> Releasable | Withheld:
    """A saved answer sent again for the same message."""
    if type(admitted) is not Admitted or admitted.turn != turn:
        return Withheld("admission")
    if type(stored) is not Stored or stored.turn != turn:
        return Withheld("commit")
    # A retry is admitted after any earlier concern, so the gate alone would
    # pass advice written before it.
    if stored.superseded or detected_since(stored.gated) is not False:
        return Withheld("superseded_by_safety")
    return _gate(
        turn,
        stored.reply_id,
        stored.conversation_id,
        stored.kind,
        stored.blocks,
        stored.cards,
        stored.child,
        label,
        notice,
        admitted,
        current,
    )


def _gate(
    turn: UUID,
    reply_id: UUID,
    conversation_id: UUID,
    kind: Kind,
    blocks: tuple[Block, ...],
    cards: tuple[tuple[str, int], ...],
    child: str | None,
    label: Label,
    notice: Block,
    admitted: Admitted,
    current: Callable[[Admitted], bool],
) -> Releasable | Withheld:
    if label != "current":
        # G2: advice that no longer holds is withheld; the notice is sent.
        blocks, cards = (notice,), ()
    if current(admitted) is not True:
        return Withheld("superseded_by_safety")
    return Releasable(
        turn,
        reply_id,
        conversation_id,
        kind,
        blocks,
        cards,
        child,
        label,
        admitted.mark,
        _SEAL,
    )
