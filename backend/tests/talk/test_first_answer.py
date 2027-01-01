"""T9 step 3: a typed problem goes through the real safety port and the real
guidance code to one answer from a made-up card, saved on the disposable test
database, and is read back. The model is scripted. What understanding will
supply (the intent, the child and its facts) is stubbed here and only here."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator.readers import read_from_filename

import app.talk.ports as ports
from app.content.reads import read_card
from app.guidance.content import ContentReader
from app.guidance.gate import prepare
from app.guidance.service import AnswerRequest, FirstAnswer
from app.guidance.talk import ReleaseState, TalkGuidance, still_current
from app.guidance.types import Request
from app.llm.budget import ReplyBudget
from app.llm.tasks import Task
from app.records import FamilyScope, Role, children, family_transaction
from app.talk.reads import Reading, conversation
from app.talk.store import Checks, Store
from app.talk.turn import Answer, Help, Outcome, Ports, Refused, TurnLimits, run
from app.talk.wire import respond
from tests.safety.test_deadlines import LIMITS as CHECK_LIMITS
from tests.support import CONTRACT
from tests.t2_support import REVISION_EXPIRY, connect
from tests.t5_support import LISTS, client_for
from tests.talk.test_adapters import CLEAR, HIT
from tests.talk.test_adapters import Home as SafetyHome
from tests.talk.test_store import Home, scoped
from tests.talk.test_wire import Reviewed
from tests.test_t4_fixes import ready

pytestmark = pytest.mark.database

SPEC: dict[str, Any] = dict(read_from_filename(str(CONTRACT))[0])
GENERAL = "PLACEHOLDER_UNREVIEWED"
# Room for a slow database: these tests are about what happens, not how fast.
LIMITS = TurnLimits(admit_s=5, open_s=15, lane_s=2.5, commit_s=15, margin_s=0.5)


def fits(schema: str, value: object) -> None:
    document = {"$ref": f"#/components/schemas/{schema}", "components": SPEC["components"]}
    Draft202012Validator(document, format_checker=FormatChecker()).validate(value)


class NoFacts:
    """The card has no conditions, so no fact is read."""

    open_concerns: frozenset[str] = frozenset()

    def latest_words_at(self, tx: Any, scope: Any) -> Any:
        raise AssertionError("no fact is read")

    def state_for(self, scope: Any, definition: Any, *, latest_words_at: Any) -> Any:
        raise AssertionError("no fact is read")

    def require_safety_definitions(self, conditions: Any, definitions: Any) -> None:
        assert not conditions and not definitions


class Meant:
    """Stands where understanding will: one intent, with nothing extracted."""

    def __init__(self, intent: str) -> None:
        self.intent = intent

    def start(self, turn: ports.Turn) -> Meant:
        return self

    async def finish(self, cleared: ports.Cleared) -> str:
        return self.intent

    def cancel(self) -> None:
        return None


@pytest.fixture(scope="module")
def card() -> tuple[str, bytes]:
    with connect() as db:
        version, *_ = ready(db)
    with scoped(uuid4()) as tx:
        found = read_card(tx, version)
        assert found is not None
    return str(version), found.reviewed_hash


class World:
    """One family with everything joined that exists: T6's port, T8's answer
    and release, T9's order, records and reading."""

    def __init__(
        self,
        folder: Path,
        card: tuple[str, bytes],
        answer: object = CLEAR,
        intent: str = "help_now",
    ) -> None:
        self.version, self.digest = card
        self.home = Home()
        self.family = self.home.family
        self.safety_home = SafetyHome(folder, answer)
        # The safety port's family is this test family.
        self.safety_home.family = self.family
        self.model = self.safety_home.model
        self.model.script(Task.VERIFY_REPLY, dict(passed=True, findings=[]))
        self.safety = self.safety_home.safety
        self.meant = Meant(intent)
        self.guidance = TalkGuidance(
            ports,
            FirstAnswer("help_now", self.version, self.digest),
            self.build,
            self.resolve,
            True,
        )
        self.records = Store(
            connect,
            Checks(
                refusal=lambda tx: None,
                safety_version=lambda tx, conversation: 0,
                safety_unmoved=lambda tx, conversation, version: True,
                still_current=self.still_holds,
                moments=lambda understood: [],
                card_class=self.card_class,
            ),
            30,
            timedelta(days=30),
            20_000,
            20_000,
        )

    @contextmanager
    def reader(self) -> Iterator[ContentReader]:
        scope = FamilyScope(self.family)
        with connect() as db, family_transaction(db, Role.APP, scope, REVISION_EXPIRY) as tx:
            yield ContentReader(tx, NoFacts(), (True, True, False), frozenset())

    def scope(self, turn: ports.Turn) -> Request:
        child = turn.child or self.home.child
        return Request(
            str(self.family), str(child), "incident", str(turn.message), 100, True, True, True, 1
        )

    def build(
        self, turn: ports.Turn, understood: object, cleared: ports.Cleared, budget: ReplyBudget
    ) -> AnswerRequest:
        request = self.scope(turn)
        return AnswerRequest(
            request,
            self.reader,
            str(understood),
            turn.text,
            (),
            budget,
            CHECK_LIMITS,
            client_for(self.model),
            LISTS,
            lambda found, verdict, message: "clear" if found.tier == "tier_none" else "hit",
            GENERAL,
            False,
            lambda: request,
            held_tier=cleared.held_tier,
        )

    def resolve(self, turn: ports.Turn, cards: tuple[tuple[str, int], ...]) -> ReleaseState:
        request = self.scope(turn)
        with self.reader() as reader:
            selected = prepare(request, self.version, self.digest, reader).selected
        assert selected is not None
        return ReleaseState(request, selected, self.reader)

    def still_holds(self, tx: Any, checked: ports.Checked) -> bool:
        selection: Any = checked.draft.selection
        if selection is None:
            return True
        reader = ContentReader(tx, NoFacts(), (True, True, False), frozenset())
        return still_current(selection, selection.snapshot.request, reader)

    def card_class(self, tx: Any, version: UUID) -> int:
        found = read_card(tx, version)
        assert found is not None
        return found.content_class

    async def once(self, turn: ports.Turn, *, delivered: bool = True) -> Outcome:
        joined = Ports(self.safety, self.meant, self.guidance, self.records)
        outcome = await run(turn, joined, ReplyBudget(20), LIMITS)
        if delivered:
            sent = getattr(outcome, "sent", None)
            if sent is not None:
                await sent()
        await self.safety_home.writes.drain()
        return outcome

    def send(self, turn: ports.Turn, *, delivered: bool = True) -> tuple[int, dict[str, Any]]:
        return respond(asyncio.run(self.once(turn, delivered=delivered)), Reviewed())

    def read(self) -> Reading:
        async def scenario() -> Reading:
            reading = await conversation(
                FamilyScope(self.family),
                self.safety,
                self.guidance,
                self.records,
                Reviewed(),
                LIMITS,
                limit=100,
            )
            await reading.sent()
            return reading

        reading = asyncio.run(scenario())
        assert reading.status == 200
        fits("Conversation", reading.body)
        return reading


def types(body: dict[str, Any]) -> list[str]:
    return [block["type"] for block in body["blocks"]]


def test_F02_AC13_a_typed_problem_gets_one_saved_answer_and_reading_shows_it(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card)
    turn = world.home.turn(held="none")
    status, body = world.send(turn)
    assert status == 200
    fits("RoutineReply", body)
    assert body["kind"] == "guidance" and types(body) == ["action", "disclosure"]
    assert body["child_id"] == str(world.home.child)
    assert [c["version_id"] for c in body["cards"]] == [world.version]
    asked = len(world.model.requests)
    assert asked == 2  # the check of the words, and of the answer

    # Sent twice: the same answer, no second model call, nothing new saved.
    again = world.home.turn(turn.message, held="none")
    assert world.send(again)[1]["reply_id"] == body["reply_id"]
    assert len(world.model.requests) == asked
    assert (world.home.count("message"), world.home.count("reply")) == (1, 1)

    (shown,) = world.read().body["turns"]
    assert shown["state"] == "answered" and shown["text"] == turn.text
    assert shown["delivered_at"] is not None and shown["child_id"] == str(world.home.child)
    for same in ("reply_id", "kind", "blocks", "cards", "child_id", "label", "gated_at"):
        assert shown["reply"][same] == body[same], same


def test_an_answer_not_confirmed_is_delivered_on_reading_and_then_is_history(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card)
    status, body = world.send(world.home.turn(held="none"), delivered=False)
    assert status == 200
    (first,) = world.read().body["turns"]
    assert first["delivered_at"] is None and first["reply"]["label"] == "current"
    assert first["reply"]["blocks"] == body["blocks"]
    (again,) = world.read().body["turns"]
    assert again["delivered_at"] is not None


def test_an_unread_answer_overtaken_by_a_concern_is_not_shown_as_current(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card)
    assert world.send(world.home.turn(held="none"), delivered=False)[0] == 200
    gate = world.safety_home.gates.family(world.family)
    gate.confirm(gate.detect("urgent", ("rule_1",)).event)
    reading = world.read().body
    assert reading["turns"][0]["reply"]["label"] == "superseded"
    assert reading["family_safety_mark"] != reading["turns"][0]["reply"]["gated_at"]


def test_a_problem_no_card_fits_gets_the_general_reply_saved(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card, intent="something_else")
    status, body = world.send(world.home.turn(held="none"))
    assert status == 200
    assert body["kind"] == "fallback" and types(body) == ["notice"] and body["cards"] == []
    (shown,) = world.read().body["turns"]
    assert shown["reply"]["blocks"] == body["blocks"]


def test_a_concern_gets_help_first_and_no_answer_is_saved(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card, HIT)
    outcome = asyncio.run(world.once(world.home.turn(held="none")))
    assert isinstance(outcome, Help)
    status, body = respond(outcome, Reviewed())
    assert status == 200
    fits("SafetyReply", body)
    assert world.home.count("reply") == 0


def test_with_two_children_the_answer_is_for_the_one_chosen(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card)
    second = uuid4()
    with scoped(world.family) as tx:
        children.add_child(tx, children.Child(second, "B", 2017, 1, 1))
    status, body = world.send(world.home.turn(child=second, held="none"))
    assert status == 200 and body["child_id"] == str(second)
    assert world.read().body["turns"][0]["child_id"] == str(second)


def test_the_same_message_sent_twice_at_once_makes_one_answer(
    tmp_path: Path, card: tuple[str, bytes]
) -> None:
    world = World(tmp_path, card)
    turn = world.home.turn(held="none")

    async def scenario() -> list[Outcome]:
        return list(await asyncio.gather(world.once(turn), world.once(turn)))

    outcomes = asyncio.run(scenario())
    answers = [o for o in outcomes if isinstance(o, Answer)]
    assert answers and len({o.answer.reply_id for o in answers}) == 1
    assert all(isinstance(o, Answer | Refused) for o in outcomes)
    assert (world.home.count("message"), world.home.count("reply")) == (1, 1)
