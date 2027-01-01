"""Test builds only: the parts of Talk that don't exist yet, and everything
invented. The production build holds no module of this package
(scripts/check_prod_build.py), so a deployment cannot join Talk from these.

What is invented here: the word rules, the model's answers, what the parent
means (understanding is not built), the reviewed words, the emergency contact,
and safety's record writers (they note that they were called).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from app.guidance.content import Understanding as Facts_
from app.guidance.service import FirstAnswer
from app.guidance.types import Condition, Definition, Evidence, Request
from app.llm.client import LLMClient
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.schemas import ClosedLists
from app.llm.tasks import Task
from app.llm.transport import Transport, TransportRequest, TransportResponse
from app.records import FamilyScope, FamilyTransaction
from app.safety.assessment import Limits
from app.safety.front import Front, RuleHit, Writes
from app.safety.port import Gates, Port
from app.safety.queue import Queue
from app.safety.state import Detection
from app.services import Services
from app.talk import ports
from app.talk.compose import Composition, Facts
from app.talk.route import Capacity, Wiring
from app.talk.turn import TurnLimits

# Words a test parent types to see what happens. Neither is a real rule.
RULE_WORD = "practice-danger"  # the invented word rule catches it
WORRY_WORD = "practice-worry"  # the scripted model calls it a concern
INTENT = "practice_help_now"
PLACEHOLDER = "PLACEHOLDER_UNREVIEWED"
HELP_TEXT = "[REVIEWER_COPY: SAFETY_URGENT] Practice: urgent-help words go here."
CONTEXT_TEXT = "[REVIEWER_COPY: CONTEXT_LOST_SAFETY_PROMPT] Practice: please say more."
CONTACT = ("Practice helpline (invented)", "0000")
LISTS = ClosedLists(
    tiers=frozenset({"tier_none", "tier_concern"}), rule_ids=frozenset({"practice_rule"})
)


class PracticeModel(Transport):
    """A scripted model: a concern only where the parent typed the worry word."""

    def __init__(self) -> None:
        self.requests: list[TransportRequest] = []

    async def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        worried = WORRY_WORD in str(json.loads(request.data).get("message", "")).lower()
        answers: dict[str, object] = {}
        for task in request.tasks:
            if task is Task.SAFETY_ASSESS:
                answers[task.value] = {
                    "tier": "tier_concern" if worried else "tier_none",
                    "rule_ids": ["practice_rule"] if worried else [],
                    "triggers": [],
                    "needs_context": False,
                    "resolution": None,
                }
            else:
                answers[task.value] = {"passed": True, "findings": []}
        return TransportResponse(json.dumps(answers), 1, 1, "practice", "practice", "1")


@dataclass(frozen=True)
class Meant:
    intent: str
    incident: str


class _Pending:
    def __init__(self, turn: ports.Turn) -> None:
        self.turn = turn

    async def finish(self, cleared: ports.Cleared) -> Meant:
        return Meant(INTENT, str(self.turn.message))

    def cancel(self) -> None:
        return None


class PracticeUnderstanding:
    """One intent for every message. Nothing is understood."""

    def start(self, turn: ports.Turn) -> _Pending:
        return _Pending(turn)


class NoFacts(Facts_):
    """The invented card has no conditions, so no fact is ever read."""

    open_concerns: frozenset[str] = frozenset()

    def latest_words_at(self, tx: FamilyTransaction, scope: Request) -> Any:
        raise LookupError("no fact is known")

    def state_for(
        self, scope: Request, definition: Definition, *, latest_words_at: Any
    ) -> Evidence:
        raise LookupError("no fact is known")

    def require_safety_definitions(
        self, conditions: tuple[Condition, ...], definitions: Mapping[str, Definition]
    ) -> None:
        if conditions or definitions:
            raise LookupError("no fact is known")


class PracticeWords:
    urgent_help = HELP_TEXT
    advice_unavailable = "[REVIEWER_COPY: ADVICE_UNAVAILABLE] Practice placeholder."

    def message(self, code: str, reason: str | None) -> str:
        return f"[REVIEWER_COPY: {(reason or code).upper()}] {PLACEHOLDER}"


@dataclass
class Recorded:
    """Stands where safety's writers will be: it notes what would be recorded,
    and then tells safety it is recorded, as a writer must. Without that, safety
    gives the family no further answer."""

    intents: list[Detection] = field(default_factory=list)
    persisted: list[Detection] = field(default_factory=list)
    confirm: Callable[[Detection], None] = lambda detection: None

    async def append(self, detection: Detection) -> None:
        self.intents.append(detection)

    async def persist(self, detection: Detection) -> None:
        self.persisted.append(detection)
        self.confirm(detection)


def rules(text: str) -> RuleHit | None:
    return RuleHit("urgent", ("practice_rule",)) if RULE_WORD in text.lower() else None


def contacts(family: FamilyScope) -> Sequence[tuple[str, str]]:
    return (CONTACT,)


def safety_port(
    queue: Path, *, boot: int, model: Transport, recorded: Recorded, max_body: int
) -> Port:
    """T6's real port and front door over the invented parts. The history is
    empty, which is true of a new test database that no writer fills."""
    front = Front(
        max_body,
        lambda: None,  # the route names the caller for each request
        rules,
        lambda: False,
        HELP_TEXT,
        f"[REVIEWER_COPY: UNAVAILABLE] {PLACEHOLDER}",
        Writes(),
        5.0,
    )
    queue.mkdir(parents=True, exist_ok=True)
    gates = Gates(boot, {}, Queue(queue))
    recorded.confirm = lambda found: gates.family(found.family).confirm(found.event)
    return Port(
        gates,
        front,
        LLMClient(model, load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True)),
        LISTS,
        Limits(
            input_s=4,
            lane_s=2,
            verify_s=3,
            replacement_s=2,
            commit_s=1,
            minimum_s=1,
            retry_s=1,
        ),
        "tier_none",
        {"tier_concern": "concern"},
        recorded.append,
        recorded.persist,
        CONTEXT_TEXT,
    )


def wiring(
    services: Services,
    *,
    card: tuple[UUID, bytes],
    queue: Path,
    model: Transport | None = None,
    recorded: Recorded | None = None,
    boot: int = 1,
) -> Wiring:
    """Every part of Talk for a test database holding one invented card."""
    max_body = 65536  # the contract's largest message body
    port = safety_port(
        queue,
        boot=boot,
        model=model or PracticeModel(),
        recorded=recorded or Recorded(),
        max_body=max_body,
    )
    composition = Composition(
        services.database.connect,
        services.settings,
        services.wording,
        Facts(NoFacts(), lambda understood: ()),
        port,
        PLACEHOLDER,
        statement_timeout_ms=10_000,
        lock_timeout_ms=5_000,
    )
    version, digest = card
    return Wiring(
        port,
        composition.guidance(FirstAnswer(INTENT, str(version), digest)),
        PracticeUnderstanding(),
        composition.store(),
        PracticeWords(),
        contacts,
        TurnLimits(
            admit_s=services.settings.safety_pending_wait_ms / 1000,
            open_s=services.settings.admission_budget_s * 5,  # room for a slow test database
            lane_s=port.limits.lane_s,
            commit_s=services.settings.commit_budget_s * 5,
            margin_s=0.5,
        ),
        Capacity(per_family=2, total=8),
        budget_s=services.settings.reply_deadline_s,
        max_body=max_body,
        prior_turns=6,
    )
