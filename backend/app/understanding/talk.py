"""T9's `talk.ports.Understanding` over the family's record.

`start` reads the record and begins the model call beside the safety check.
`finish` returns what was understood, which T9's commit saves with the reply and
T8 reads its facts from. Nothing is written before that commit.
"""

import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from app.llm.budget import ReplyBudget
from app.records import FamilyScope, FamilyTransaction
from app.records import understanding as record
from app.records.children import family_today
from app.talk.ports import Cleared, Turn
from app.understanding.child import BandSwitches, ChildProfile
from app.understanding.codebook import CodebookSnapshot
from app.understanding.guidance_port import RecordedFacts
from app.understanding.prompts_reply import OpenPrompt
from app.understanding.recorded import Writes, replay, writes
from app.understanding.registry import Registry
from app.understanding.service import (
    PendingUnderstanding,
    TurnUnderstandingInput,
    UnderstandingService,
    UnderstandingTurnResult,
)
from app.understanding.types import IncidentFactMemory, SafetyClearance

_CONFIRMED = frozenset({"resolved", "age_conflict_cross_band"})


class NotSaved(Exception):
    """The message is not in the record, so there is nothing to understand it by."""


@dataclass(frozen=True)
class _Context:
    message: record.Message
    incident: UUID
    new_incident: bool
    prompt: record.Prompt | None
    registry: Registry = field(repr=False)
    memory: IncidentFactMemory = field(repr=False)
    turn: TurnUnderstandingInput = field(repr=False)


@dataclass(frozen=True)
class Understood:
    """One message understood. `child` is None while it is not certain which."""

    result: UnderstandingTurnResult = field(repr=False)
    conversation: UUID
    incident: UUID
    child: UUID | None
    client_message: UUID
    writes: Writes = field(repr=False)
    registry: Registry = field(repr=False)
    memory: IncidentFactMemory = field(repr=False)

    def facts(self) -> RecordedFacts:
        """T8's view, for the confirmed child."""
        if self.child is None:
            raise NotSaved("no confirmed child")
        return RecordedFacts(
            self.memory, self.child, self.incident, self.conversation, self.registry
        )

    def save(self, tx: FamilyTransaction) -> bool:
        """In T9's commit, after its locks: everything this message said."""
        message = record.message(tx, self.client_message)
        if message is None:
            return False
        return record.save(tx, message, self.writes)

    def save_question(
        self, tx: FamilyTransaction, *, prompt: UUID, reply: UUID, question_version: UUID | None
    ) -> bool:
        """After `save`: a question the reply shows. No version: which child?"""
        message = record.message(tx, self.client_message)
        if message is None:
            return False
        which = question_version is None
        return record.save_question(
            tx,
            prompt=prompt,
            reply=reply,
            conversation=self.conversation,
            child=None if which else self.child,
            incident=None if which else self.incident,
            question_version=question_version,
            expires_at=message.expires_at,
        )


@dataclass(frozen=True)
class TalkUnderstanding:
    service: UnderstandingService
    # A family transaction of the application's role, opened for one read.
    transaction: Callable[[FamilyScope], AbstractContextManager[FamilyTransaction]]
    # The facts a message may state: `registry.build` over the card versions.
    registry: Callable[[FamilyTransaction], Registry]
    codebook: CodebookSnapshot = field(repr=False)
    bands: BandSwitches
    # T9's `start` carries no budget; this gives the call its own.
    budget: Callable[[Turn], ReplyBudget]
    # The number the deployment gives the model, to store a label it proposed.
    model_version: int | None = None

    def start(self, turn: Turn) -> "_Pending":
        return _Pending(self, turn)

    def load(self, turn: Turn) -> _Context:
        with self.transaction(turn.family) as tx:
            message = record.message(tx, turn.message)
            if message is None:
                raise NotSaved
            conversation = message.conversation
            registry = self.registry(tx)
            children = tuple(ChildProfile(*row) for row in record.children(tx))
            incident = record.open_incident(tx, conversation)
            new_incident = incident is None
            incident = incident or uuid4()
            prompt = record.open_prompt(tx, conversation)
            opened = None if prompt is None else _opened(prompt, conversation, registry)
            memory = replay(
                record.events(tx, conversation),
                conversation=conversation,
                incident=incident,
                child=None,
                registry=registry,
            )
            # Both times are the database's: this message's own, and before it.
            words_at = record.latest_words_at(tx, conversation)
            understanding = TurnUnderstandingInput(
                conversation_id=conversation,
                incident_id=incident,
                reporter_id=record.reporter(tx),
                received_at=words_at,
                today=family_today(tx),
                message=turn.text,
                children=children,
                selected_child_id=(
                    turn.child if any(c.child_id == turn.child for c in children) else None
                ),
                bands=self.bands,
                fact_registry=registry.definitions,
                codebook=self.codebook,
                previous_words_at=record.latest_words_at(tx, conversation, message.id),
                open_prompt=opened,
                prior_incident_memory=memory,
            )
        return _Context(
            message,
            incident,
            new_incident,
            None if opened is None else prompt,
            registry,
            memory,
            understanding,
        )


def _opened(prompt: record.Prompt, conversation: UUID, registry: Registry) -> OpenPrompt | None:
    question = None
    if prompt.question_version is not None:
        question = registry.questions.get(prompt.question_version)
    if prompt.kind == "clarification" and question is None:
        return None  # its wording is no longer the reviewed one
    spec = None if question is None else registry.definitions.get(question.fact_key)
    return OpenPrompt(
        prompt_id=prompt.id,
        kind="clarification" if question is not None else "which_child",
        conversation_id=conversation,
        child_id=prompt.child,
        incident_id=prompt.incident,
        fact_key=None if question is None else question.fact_key,
        question_version_id=prompt.question_version,
        options=() if question is None else question.options,
        expires_at=prompt.expires_at,
        asked_at=prompt.asked_at,
        safety_critical=spec is not None and spec.safety_critical,
    )


class _Pending:
    def __init__(self, port: TalkUnderstanding, turn: Turn) -> None:
        self._port = port
        self._turn = turn
        self._call: PendingUnderstanding | None = None
        self._task = asyncio.create_task(self._begin())
        self._task.add_done_callback(_seen)

    async def _begin(self) -> tuple[_Context, PendingUnderstanding]:
        context = await asyncio.to_thread(self._port.load, self._turn)
        self._call = self._port.service.start_turn(
            context.turn, budget=self._port.budget(self._turn)
        )
        return context, self._call

    async def finish(self, cleared: Cleared) -> Understood:
        # T9's own release gate spends `cleared.consume`; it is not touched here.
        context, call = await self._task
        result = await call.finish(SafetyClearance(True, cleared.held_tier))
        resolved = result.child_resolution
        child = (
            resolved.active_child.child_id
            if resolved.outcome in _CONFIRMED and resolved.active_child is not None
            else None
        )
        prompt = context.prompt
        kept = writes(
            result,
            incident=context.incident,
            new_incident=context.new_incident,
            child=child,
            open_prompt=(
                None
                if prompt is None
                else (prompt.id, prompt.child, prompt.incident, prompt.question_version)
            ),
            registry=context.registry,
            model_version=self._port.model_version,
        )
        return Understood(
            result=result,
            conversation=context.message.conversation,
            incident=context.incident,
            child=child,
            client_message=self._turn.message,
            writes=kept,
            registry=context.registry,
            memory=result.updated_incident_memory or context.memory,
        )

    def cancel(self) -> None:
        self._task.cancel()
        if self._call is not None:
            self._call.cancel()


def _seen(done: "asyncio.Task[tuple[_Context, PendingUnderstanding]]") -> None:
    if not done.cancelled():
        done.exception()
