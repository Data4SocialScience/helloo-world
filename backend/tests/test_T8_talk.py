import asyncio
from dataclasses import replace
from types import SimpleNamespace as NS
from uuid import uuid4

from app.guidance.service import FirstAnswer
from app.guidance.talk import ReleaseState, TalkGuidance
from tests.test_T8_answer import example
from tests.test_T8_gate import card


def test_talk_release():
    req = example()
    turn = NS(
        message=uuid4(),
        family=NS(family_id=req.scope.family),
        text=req.message,
        child=req.scope.child,
    )
    cleared = NS(turn=turn.message, held_tier="none")
    ports = NS(Checked=NS, Block=NS, Draft=NS, Finding=NS, NoAnswer=NS)
    saved = []

    def resolve(turn, cards):
        return saved[0]

    adapter = TalkGuidance(
        ports, FirstAnswer("help_now", "v", card.digest), lambda *args: req, resolve, True
    )
    checked = asyncio.run(adapter.answer(turn, None, cleared, req.budget))
    assert checked.turn == turn.message
    assert checked.draft.blocks[0].kind == "action"
    cards = checked.draft.cards
    saved.append(ReleaseState(req.scope, checked.draft.selection, req.reader))
    assert asyncio.run(adapter.label(cards, turn)) == "current"
    assert asyncio.run(adapter.label((("other", 1),), turn)) == "no_longer_fits"
    with req.reader() as reader:
        reader.current = replace(reader.current, card=replace(card, servable=False))
    assert asyncio.run(adapter.label(cards, turn)) == "withdrawn"
    assert adapter.notice("withdrawn").text == "[REVIEWER_COPY: WITHDRAWN]"
    assert asyncio.run(adapter.answer(turn, None, NS(turn=uuid4()), req.budget)).code == "scope"
    assert asyncio.run(adapter.label((), turn)) == "current"
    saved[0] = replace(saved[0], scope=replace(req.scope, child="other"))
    assert asyncio.run(adapter.label(cards, turn)) == "no_longer_fits"
