import asyncio
from contextlib import nullcontext
from dataclasses import replace

import pytest

from app.guidance.catalogue import Asked, Entry, Question, Scene
from app.guidance.choosing import Chooser
from app.guidance.service import Draft, Unavailable
from app.guidance.types import Assessment
from app.llm.budget import ReplyBudget
from app.llm.client import LLMClient
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.tasks import Call, Task
from testhooks.fake_llm import FakeLLM, RaiseEcho, Raw
from tests.test_T8_answer import example
from tests.test_T8_gate import Reader, card

TURN = Entry(
    "turn", card.digest, "help_now", "turns", "turn taking", ("باری پر جھگڑا ہوا",), "share"
)
BROKEN = Entry(
    "broken",
    card.digest,
    "help_now",
    "break",
    "broken toy",
    ("khilona toot gaya", "broke hers"),
    "repair",
)
LOST = Entry("lost", card.digest, "help_now", "loss", "lost toy", ("khilona kho gaya",), "find")
QUESTION = Question("f", "q", "[REVIEWER_COPY: QUESTION_F]", "[REVIEWER_COPY: WHY_F]", ("Y", "N"))


class Library(Reader):
    held = ()
    stopped = ()

    def read(self, scope, version, variant="general"):
        s = self.current
        blocks = tuple(
            replace(b, version=version, text="PLACEHOLDER_" + version + b.kind) for b in card.blocks
        )
        facts = s.evidence
        if version in self.held:
            facts = (replace(facts[0], origin="unknown", value=None, standing=False),)
        return replace(
            s,
            card=replace(
                card,
                version=version,
                variant=variant,
                blocks=blocks,
                servable=version not in self.stopped,
            ),
            evidence=facts,
        )

    def assess(self, state, facts):
        return Assessment("eligible", (state.card.variant,))


def setup(message="broken toy", event="break", order=("c0",)):
    req = example()
    lib = Library()
    with req.reader() as r:
        lib.current = r.current
    fake = FakeLLM()
    fake.script(Task.RANK_CARDS, dict(order=list(order)))
    fake.script(
        Task.COMPOSE_REPLY,
        dict(blocks=[dict(kind="wrapper", text="unchecked", claim_ids=[])], question=None),
    )
    fake.script(
        Task.SAFETY_ASSESS,
        dict(tier="clear", rule_ids=[], triggers=[], needs_context=False, resolution=None),
    )
    fake.script(Task.VERIFY_REPLY, dict(passed=True, findings=[]))
    req = replace(
        req,
        message=message,
        reader=lambda: nullcontext(lib),
        client=LLMClient(fake, load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True)),
    )
    scene = Scene(req.scope, message, event, (TURN, BROKEN, LOST), (QUESTION,), (), 10)
    return req, scene, lib, fake


def choose(req, scene):
    return asyncio.run(Chooser(lambda scope: scene).answer(req))


@pytest.mark.parametrize(
    ("words", "span", "event", "winner"),
    [
        ("باری پر جھگڑا ہوا", "باری پر جھگڑا ہوا", "turns", "turn"),
        ("Khilona toot gaya", "Khilona toot gaya", "break", "broken"),
        ("Ali lost a toy. Sara broke hers.", "broke hers", "break", "broken"),
        ("The toy is blue.", "The toy is blue.", "", ""),
    ],
)
def test_founder(words, span, event, winner):
    req, s, _, fake = setup(words, event, ("c0",) if winner else ())
    result = choose(req, replace(s, span=span))
    assert isinstance(result, Draft)
    assert result.cards == (((winner, 1),) if winner else ())
    assert result.gap is (not winner)
    assert fake.requests[-1].call == Call.D
    assert "unchecked" not in fake.requests[-1].data
    assert "Ali" not in fake.requests[0].data


def test_F03_AC10():
    req, s, lib, fake = setup()
    lib.held = ("broken",)
    other = replace(BROKEN, version="other")
    result = choose(req, replace(s, entries=(BROKEN, other)))
    assert result.cards == (("other", 1),)
    assert result.offer == QUESTION
    assert "QUESTION_F" in fake.requests[-1].data and "Skip" in fake.requests[-1].data
    assert all("PLACEHOLDER_broken" not in r.data for r in fake.requests)


@pytest.mark.parametrize(
    ("history", "ask"),
    [
        ((), True),
        ((Asked("child", "f", "q", "answered", 9),), True),
        ((Asked("child", "f", "q", "answered", 10),), False),
        ((Asked("child", "f", "old", "answered", 9),), False),
        ((Asked("other", "f", "q", "answered", 9),), False),
        ((Asked("child", "f", "q", "skipped"),), False),
        ((Asked("child", "f", "q", "uncertain"),), False),
        ((Asked("child", "f", "q", "correction"),), False),
        ((Asked("child", "f", "q", "answered", 9), Asked("child", "f", "q", "correction")), False),
    ],
)
def test_F03_AC11_F02_AC21(history, ask):
    req, s, lib, fake = setup()
    lib.held = ("broken",)
    result = choose(req, replace(s, entries=(BROKEN,), history=history))
    assert result.kind == "fallback" and result.blocks and result.gap
    assert result.offer == (QUESTION if ask else None)
    assert [r.call for r in fake.requests] == [Call.D]


@pytest.mark.parametrize("bad", [Raw("bad"), RaiseEcho(), dict(order=["foreign"])])
def test_X06(bad):
    req, s, _, fake = setup()
    fake.script(Task.RANK_CARDS, bad)
    assert choose(req, s) == Unavailable("ranking")
    assert [r.call for r in fake.requests] == [Call.C]


def test_AC59():
    req, s, _, fake = setup()
    assert choose(replace(req, budget=ReplyBudget(4.05)), s) == Unavailable("ranking")
    assert not fake.requests
