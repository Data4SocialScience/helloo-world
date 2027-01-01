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
from dataclasses import InitVar, dataclass, field
from typing import final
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
    Step,
    Stored,
)

_SEAL = object()


@final
@dataclass(frozen=True)
class Releasable:
    """`turn` is the parent's client message id; the answer is saved, and
    `gated` is both its `gated_at` and the family's mark at the gate."""

    turn: UUID
    reply_id: UUID
    conversation_id: UUID
    kind: Kind
    blocks: tuple[Block, ...] = field(repr=False)
    cards: tuple[tuple[str, int], ...]
    child: str | None
    step: Step | None
    label: Label
    gated: Mark
    # Not a field, so a copy with other words cannot be made from an answer.
    seal: InitVar[object]

    def __post_init__(self, seal: object) -> None:
        if seal is not _SEAL:
            raise TypeError("an answer is built only by the release functions")

    def __init_subclass__(cls) -> None:
        raise TypeError("an answer is not subclassed")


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
    selected: str | None = None,
) -> Releasable | Withheld:
    """A fresh answer, immediately before it is written. `selected` is the
    child the parent chose, if any."""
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
        draft.step,
        label,
        notice,
        admitted,
        current,
        selected,
        cleared.consume,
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
    selected: str | None = None,
) -> Releasable | Withheld:
    """A saved answer sent again for the same message."""
    if type(admitted) is not Admitted or admitted.turn != turn:
        return Withheld("admission")
    if type(stored) is not Stored or stored.turn != turn:
        return Withheld("commit")
    # A retry is admitted after any earlier concern, so the gate alone would
    # pass advice written before it. A detection since raises the mark.
    if stored.superseded or admitted.mark > stored.gated:
        return Withheld("superseded_by_safety")
    if detected_since(stored.gated) is not False:
        # Still being recorded, or history unreadable: hidden, not marked.
        return Withheld("safety_unsettled")
    return _gate(
        turn,
        stored.reply_id,
        stored.conversation_id,
        stored.kind,
        stored.blocks,
        stored.cards,
        stored.child,
        stored.step,
        label,
        notice,
        admitted,
        current,
        selected,
        None,
    )


def _gate(
    turn: UUID,
    reply_id: UUID,
    conversation_id: UUID,
    kind: Kind,
    blocks: tuple[Block, ...],
    cards: tuple[tuple[str, int], ...],
    child: str | None,
    step: Step | None,
    label: Label,
    notice: Block,
    admitted: Admitted,
    current: Callable[[Admitted], bool],
    selected: str | None,
    consume: Callable[[], bool] | None,
) -> Releasable | Withheld:
    if selected is not None and child is not None and child != selected:
        return Withheld("another_child")
    if label != "current":
        # G2: advice that no longer holds is withheld; the notice is sent.
        blocks, cards, step = (notice,), (), None
    if current(admitted) is not True:
        return Withheld("superseded_by_safety")
    # A fresh answer spends its clearance here, once.
    if consume is not None and consume() is not True:
        return Withheld("assessment")
    return Releasable(
        turn,
        reply_id,
        conversation_id,
        kind,
        blocks,
        cards,
        child,
        step,
        label,
        admitted.mark,
        _SEAL,
    )
