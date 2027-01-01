"""What Talk needs from others, as plain values and typed ports. Each owner may
change anything behind its port: safety (T6), understanding (T7), guidance (T8)
and records. A port that is not wired means "unavailable"; stand-ins exist only
in tests.

Every value that lets an answer out names the message it belongs to, so one
message's clearance can never release another's reply.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from app.llm.budget import ReplyBudget
from app.records import FamilyScope

type Mark = tuple[int, int]
type Held = Literal["none", "concern", "urgent", "emergency"]
type Label = Literal[
    "current", "withdrawn", "being_reviewed", "did_not_help", "no_longer_fits", "superseded"
]
type Kind = Literal["guidance", "clarify", "acknowledge", "fallback"]
type Code = Literal[
    "not_allowed",
    "not_found",
    "in_progress",
    "id_reused",
    "model_unavailable",
    "storage_unavailable",
    "rate_limited",
]


@dataclass(frozen=True, repr=False)
class Turn:
    """One signed-in parent's message that met no safety rule at the front door.
    `family` comes only from the verified sign-in; `message` is the parent's own
    client message id."""

    family: FamilyScope
    message: UUID
    text: str
    conversation: UUID | None = None
    child: UUID | None = None
    # The front door already knows that saving cannot be reached.
    outage: bool = False
    # The concern held for this conversation, from verified records. None means
    # it cannot be told, and then safety gives no ordinary answer.
    held: Held | None = None
    # The parent's earlier messages in this conversation, from records.
    prior: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class Admitted:
    """Safety has no unsettled concern for the family. `mark` is the order of
    the family's latest safety detection at that moment, (0, 0) if there has
    never been one; it survives restarts, and only a detection raises it.
    `token` is safety's own."""

    turn: UUID
    mark: Mark
    token: object = field(repr=False)


@dataclass(frozen=True)
class Cleared:
    """The input safety assessment completed for this message and may continue."""

    turn: UUID
    held_tier: Literal["none", "concern"]
    # Safety's own single use: True once, at the gate, and only while the
    # admission and the message are still the ones assessed.
    consume: Callable[[], bool] = field(repr=False, compare=False)


@dataclass(frozen=True)
class Finding:
    """A safety concern, or a message safety cannot read without missing
    context. Only safety looks inside."""

    turn: UUID
    value: object = field(repr=False)


@dataclass(frozen=True)
class Unassessed:
    reason: str


@dataclass(frozen=True)
class SafetyHelp:
    """Safety's reply, and how to tell it the reply was written. Safety owns
    saving: it starts it itself, bounded, and it survives a disconnect."""

    reply: object = field(repr=False)
    delivered: Callable[[], None]


@dataclass(frozen=True)
class Step:
    """The one question an answer may ask (SR-01)."""

    purpose: Literal["which_child", "add_child", "fact"]
    text: str = field(repr=False)
    prompt_id: UUID | None = None
    question_version: UUID | None = None


type Assessment = Cleared | Finding | Unassessed


@dataclass(frozen=True)
class Block:
    """One part of an answer, in the guidance module's words."""

    kind: str
    source: str
    claim_ids: tuple[str, ...]
    text: str = field(repr=False)


@dataclass(frozen=True, repr=False)
class Draft:
    """What guidance composed and its output check passed (T8's shape)."""

    kind: Kind
    blocks: tuple[Block, ...]
    cards: tuple[tuple[str, int], ...]
    child: str | None
    selection: object | None
    context: tuple[tuple[str, int], ...]
    gap: bool
    step: Step | None = None


@dataclass(frozen=True)
class Checked:
    """A draft that passed the output check for this message."""

    turn: UUID
    draft: Draft = field(repr=False)


@dataclass(frozen=True)
class Committed:
    """The checked draft is saved."""

    turn: UUID
    reply_id: UUID
    conversation_id: UUID
    checked: Checked = field(repr=False)


@dataclass(frozen=True)
class Stored:
    """A reply already saved for this message, read back."""

    turn: UUID
    reply_id: UUID
    conversation_id: UUID
    kind: Kind
    blocks: tuple[Block, ...] = field(repr=False)
    cards: tuple[tuple[str, int], ...]
    child: str | None
    gated: Mark
    superseded: bool
    step: Step | None = None


@dataclass(frozen=True)
class SavedHelp:
    """The saved words of help, and where they are saved."""

    reply_id: UUID
    conversation_id: UUID
    text: str = field(repr=False)


@dataclass(frozen=True)
class StoredSafety:
    """This message was already answered with help. Safety decides what a
    retry is sent."""

    value: SavedHelp


@dataclass(frozen=True)
class NoAnswer:
    """Guidance could not give a checked answer. A fixed code, never words."""

    code: str


# What opening a message in records can find.


@dataclass(frozen=True)
class Opened:
    """The family's processing slot is held and the message is saved."""

    conversation_id: UUID
    lease: UUID
    safety_version: int


@dataclass(frozen=True)
class Paused:
    """Saving is off, or agreement is missing. Nothing was written."""

    reason: Literal["account_required", "consent_required", "storage_off"]


@dataclass(frozen=True)
class Busy:
    """The slot is held: by this same message, or by another one."""

    same: bool
    retry_after: int


@dataclass(frozen=True)
class Reused:
    """The id was used before with different words."""


@dataclass(frozen=True)
class Gone:
    """A deleted message, or a conversation that is not this family's."""


type Opening = Opened | Stored | StoredSafety | Paused | Busy | Reused | Gone


@dataclass(frozen=True)
class Past:
    """One message of the conversation, with the answer saved for it, if any.
    `answer` is None for an unanswered message, for help, and once the answer's
    words expired."""

    message: UUID
    received_at: datetime
    text: str | None = field(repr=False)
    answering: bool
    answer: Stored | None = None
    reply_id: UUID | None = None
    help: tuple[str, ...] = field(default=(), repr=False)  # saved words of help
    helped: bool = False
    delivered_at: datetime | None = None
    # A card the answer rests on can no longer be read.
    unreadable: bool = False


@dataclass(frozen=True)
class Context:
    """What is recorded about a conversation before a message in it is checked."""

    saving: tuple[bool, int] | None  # the choice to save, and its version
    tier: str | None  # held for the conversation, or None if nothing is recorded
    prior: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class History:
    conversation_id: UUID | None
    turns: tuple[Past, ...]
    # Why Talk is stopped: saving is off, or agreement is missing. Nothing is read.
    paused: Literal["account_required", "consent_required", "storage_off"] | None = None


# Why a commit saved nothing.


@dataclass(frozen=True)
class LeaseLost:
    """Another request took over the slot."""


@dataclass(frozen=True)
class SafetyMoved:
    """The conversation's safety state changed after the message was assessed."""


@dataclass(frozen=True)
class Changed:
    """A card or a record the answer rests on changed."""


@dataclass(frozen=True)
class Removed:
    """The message was deleted while it was being answered."""


type Commitment = Committed | LeaseLost | SafetyMoved | Changed | Removed


class Safety(Protocol):
    async def admit(self, turn: Turn, wait_s: float) -> Admitted | None:
        """None when an earlier concern is not yet safely recorded."""
        ...

    async def assess(self, turn: Turn, admitted: Admitted, budget: ReplyBudget) -> Assessment:
        """Safety falls back to its own lane when the budget is spent."""
        ...

    async def lane(self, turn: Turn, *, outage: bool) -> Finding | None:
        """The safety check alone, for words that get no routine answer. It
        needs no storage and uses context only where it can be read. `outage`
        means saving is known to be out."""
        ...

    def help(self, finding: Finding) -> SafetyHelp:
        """Raise the concern and build the reply from resident wording. No
        waiting and no I/O: help is never held back by a save."""
        ...

    def late(self, turn: Turn, admitted: Admitted, finding: Finding) -> Finding | Unassessed:
        """What guidance's check of the finished answer found. A Finding is help;
        anything else blocks the answer."""
        ...

    def replay(self, turn: Turn, stored: SavedHelp) -> SafetyHelp:
        """A saved help reply shown again, its contacts rechecked. It is
        history: no new concern is raised and nothing is recorded."""
        ...

    def current(self, admitted: Admitted) -> bool:
        """No concern since this message was admitted. No waiting, no I/O."""
        ...

    def detected_since(self, family: UUID, gated: Mark) -> bool:
        """For a saved answer: a concern, one still being recorded, or history
        that cannot be read. No waiting, no I/O."""
        ...


class Pending(Protocol):
    async def finish(self, cleared: Cleared) -> object: ...

    def cancel(self) -> None: ...


class Understanding(Protocol):
    def start(self, turn: Turn) -> Pending: ...


class Guidance(Protocol):
    async def answer(
        self, turn: Turn, understood: object, cleared: Cleared, budget: ReplyBudget
    ) -> Checked | Finding | NoAnswer: ...

    async def label(self, cards: tuple[tuple[str, int], ...], turn: Turn) -> Label:
        """Whether what an answer rests on may still be shown as current."""
        ...

    def notice(self, label: Label) -> Block:
        """The reviewed words shown in place of advice that no longer holds."""
        ...


class Records(Protocol):
    async def open(self, turn: Turn, admitted: Admitted) -> Opening: ...

    async def commit(
        self,
        turn: Turn,
        opened: Opened,
        checked: Checked,
        understood: object,
        admitted: Admitted,
    ) -> Commitment:
        """One transaction: fence the slot, then save and release it."""
        ...

    async def release(self, turn: Turn, opened: Opened) -> None: ...

    async def mark_superseded(self, turn: Turn, reply_id: UUID) -> None: ...

    async def mark_delivered(self, turn: Turn, reply_id: UUID) -> None:
        """The answer was written to the parent's device (DR-25)."""
        ...

    async def history(self, family: FamilyScope, limit: int) -> History:
        """The latest conversation, oldest message first."""
        ...
