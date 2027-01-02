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


def test_not_search_order():
    req, s, _, fake = setup(order=("c1", "c0"))
    result = choose(req, replace(s, entries=(BROKEN, LOST)))
    assert result.cards == (("lost", 1),)
    assert "brokenaction" not in fake.requests[-1].data


def test_C_slow():
    from testhooks.fake_llm import Delay

    req, s, _, fake = setup()
    fake.script(Task.RANK_CARDS, Delay(1, dict(order=["c0"])))
    assert choose(replace(req, budget=ReplyBudget(4.4)), s) == Unavailable("ranking")
    assert [r.call for r in fake.requests] == [Call.C]
    assert fake.cancelled


def test_safety_before_stale_history():
    from app.guidance.service import SafetyHandoff

    req, s, _, fake = setup()
    fake.script(
        Task.SAFETY_ASSESS,
        dict(tier="hit", rule_ids=[], triggers=[], needs_context=False, resolution=None),
    )
    assert isinstance(choose(req, s), SafetyHandoff)


@pytest.mark.parametrize("what", ["family", "incident", "child", "span", "history", "live"])
def test_scope(what):
    req, s, _, fake = setup()
    if what == "live":
        s = replace(s, scope=replace(s.scope, allow_placeholders=False))
        req = replace(req, scope=s.scope)
    elif what == "span":
        s = replace(s, span="foreign")
    elif what == "history":
        s = replace(s, history=None)
    else:
        s = replace(s, scope=replace(s.scope, **{what: "other"}))
    assert isinstance(choose(req, s), Unavailable)
    assert not fake.requests


def test_barrier_failed_step_intent_and_stop():
    req, s, lib, fake = setup()
    both = frozenset({"time", "cost"})
    good = replace(BROKEN, variant="no_cost", satisfies=both)
    lib.stopped = ("stopped",)
    entries = (
        replace(good, version="stopped"),
        replace(good, version="renamed", variant="general"),
        replace(good, version="partial", satisfies=frozenset({"time"})),
        replace(good, version="mismatch", intent="disagreement"),
        good,
    )
    result = choose(
        req,
        replace(s, entries=entries, failed=frozenset({("repair", "general")}), constraints=both),
    )
    assert result.selection.snapshot.card.variant == "no_cost"
    assert all(
        name not in fake.requests[0].data for name in ("stopped", "renamed", "partial", "mismatch")
    )


def test_nearby_held_no_question():
    req, s, lib, _ = setup()
    lib.held = ("turn", "lost")
    d = choose(req, s)
    assert d.cards == (("broken", 1),) and d.offer is None


def test_general_and_correction_shared_cap():
    req, s, _, _ = setup()
    s = replace(s, entries=(), general_question=QUESTION)
    d = choose(req, s)
    assert d.offer == QUESTION and d.gap and len(d.blocks) == 2
    assert choose(req, replace(s, history=(Asked("other", "f", "q", "correction"),))).offer is None


def test_many_held_and_recheck():
    req, s, lib, fake = setup()
    entries = tuple(replace(BROKEN, version=str(i)) for i in range(143))
    lib.held = tuple(c.version for c in entries)
    scene = replace(s, entries=entries)
    d = choose(req, scene)
    assert d.offer == QUESTION and d.blocks and d.gap
    assert fake.requests[-1].data.count("QUESTION_F") == 1
    assert "WHY_F" in fake.requests[-1].data
    assert QUESTION.display.endswith("Y\nN\nSkip")
    assert choose(req, replace(scene, history=(Asked("child", "f", "q", "open"),))).offer is None


def test_interleaved_offer():
    req, s, lib, _ = setup()
    lib.held = ("broken",)
    reads = iter([s, replace(s, history=(Asked("child", "f", "q", "open"),))])
    assert asyncio.run(Chooser(lambda scope: next(reads)).answer(req)) == Unavailable(
        "context_changed"
    )


def test_search_outage_vs_db():
    from app.guidance.choosing import SearchUnavailable

    req, _, _, fake = setup()

    def outage(scope):
        raise SearchUnavailable

    def down(scope):
        raise RuntimeError("private")

    d = asyncio.run(Chooser(outage).answer(req))
    assert d.kind == "fallback" and not d.gap and d.offer is None
    assert asyncio.run(Chooser(down).answer(req)) == Unavailable("dependency")
    assert [r.call for r in fake.requests] == [Call.D]


def test_gap_closed_codes(capsys):
    import json

    req, s, _, _ = setup(message="Private words", event="private", order=())
    d = choose(replace(req, intent="secret"), s)
    assert d.gap
    log = capsys.readouterr().err
    assert "Private" not in log and "secret" not in log and "private" not in log
    rows = [json.loads(line) for line in log.splitlines()]
    (row,) = [r for r in rows if r["code"] == "guidance_gap"]
    assert (
        row["event_type"] == "unknown" and row["intent"] == "unclear" and row["age_band"] == "5_8"
    )
    assert set(row) == {"ts", "level", "code", "event_type", "intent", "age_band"}


def test_gap_log_failure(monkeypatch):
    from app.guidance import gaps

    calls = []

    def fail(code, *args, **kwargs):
        calls.append(code)
        raise OSError()

    monkeypatch.setattr(gaps, "log_event", fail)
    req, s, _, _ = setup(order=())
    assert choose(req, s).gap
    assert calls == ["guidance_gap", "guidance_gap_failed"]


def test_withdrawn_replacement():
    req, s, lib, fake = setup()

    def withdraw():
        lib.stopped = ("broken",)
        return req.scope

    result = choose(replace(req, current_scope=withdraw), s)
    assert result.kind == "fallback" and not result.gap and not result.cards
    assert [r.call for r in fake.requests] == [Call.C, Call.D, Call.D]
    assert "PLACEHOLDER_broken" not in fake.requests[-1].data


def test_no_adjacent_situation():
    req, s, lib, fake = setup()
    lib.held = ("broken",)
    wrong = replace(BROKEN, situation="broken_on_purpose")
    result = choose(req, replace(s, entries=(wrong,), situation="accident"))
    assert result.gap and result.offer is None
    assert [r.call for r in fake.requests] == [Call.D]


def test_wrong_registry_and_missing_purpose():
    req, s, lib, fake = setup()
    lib.held = ("broken",)
    for q in (replace(QUESTION, version="old"), replace(QUESTION, purpose="")):
        result = choose(req, replace(s, entries=(BROKEN,), questions=(q,)))
        assert result.kind == "fallback" and result.offer is None
    assert [r.call for r in fake.requests] == [Call.D, Call.D]


def test_unconfirmed_correction_and_open():
    req, s, lib, _ = setup()
    lib.held = ("broken",)
    for result in ("open", "correction", "uncertain", "skipped"):
        assert (
            choose(
                req, replace(s, entries=(BROKEN,), history=(Asked("child", "f", "q", result, 9),))
            ).offer
            is None
        )
    assert (
        choose(
            req,
            replace(
                s,
                entries=(BROKEN,),
                history=(
                    Asked("child", "f", "q", "answered", 8),
                    Asked("child", "f", "q", "answered", 9),
                ),
            ),
        ).offer
        is None
    )


def test_verified_question_to_talk():
    from types import SimpleNamespace as NS
    from uuid import uuid4

    from app.guidance.talk import TalkGuidance

    req, s, _, fake = setup()
    key = uuid4()
    q = replace(QUESTION, version=str(key))
    scene = replace(s, entries=(), general_question=q)
    ports = NS(Checked=NS, Block=NS, Draft=NS, NoAnswer=NS, Step=NS)
    turn = NS(
        message=uuid4(),
        family=NS(family_id=req.scope.family),
        child=req.scope.child,
        text=req.message,
    )
    adapter = TalkGuidance(ports, Chooser(lambda _: scene), lambda *args: req, None, True)
    reply = asyncio.run(
        adapter.answer(turn, None, NS(turn=turn.message, held_tier="none"), req.budget)
    )
    assert reply.draft.step.text == q.display
    assert reply.draft.step.question_version == key and reply.draft.step.prompt_id
    assert "WHY_F" in fake.requests[-1].data


def test_disabled_before_scene_read():
    req, s, _, _ = setup()
    calls = []

    def read(scope):
        calls.append(scope)
        return replace(s, scope=scope)

    req = replace(req, scope=replace(req.scope, allow_placeholders=False))
    assert asyncio.run(Chooser(read).answer(req)) == Unavailable("scope")
    assert not calls


def test_equal_bindings_only():
    _, s, _, _ = setup()
    other = replace(QUESTION, fact="a", version="q2")
    scene = replace(s, questions=(QUESTION, other))
    assert scene.clarification([("a", "q2"), ("f", "q"), ("f", "q")]) == QUESTION
    assert scene.clarification([("a", "q2"), ("f", "q"), ("f", "older")]) == other


@pytest.mark.parametrize("cap", [3, 5, 10, 16])
def test_recall_at_cap(cap):
    req, s, _, fake = setup(message="Khilona toot gaya")
    distractors = tuple(replace(LOST, version="other" + str(i)) for i in range(15))
    scene = replace(s, event="", entries=(*distractors, replace(BROKEN, version="z")))
    d = asyncio.run(Chooser(lambda _: scene, limit=cap).answer(req))
    assert d.cards == (("z", 1),)
    assert fake.requests[0].data.count("PLACEHOLDER_") == cap * 2


def test_F02_S09_skip_only_unchanged_unconditional_alternatives():
    req, s, lib, fake = setup()
    read = lib.read
    late = []

    def observed(scope, version, variant):
        if fake.requests:
            late.append(version)
        state = read(scope, version, variant)
        if version == "lost":
            return replace(
                state, card=replace(state.card, conditions=()), definitions=(), evidence=()
            )
        return state

    lib.read = observed
    require = lib.require_safety_definitions
    lib.require_safety_definitions = lambda conditions, defs: (
        require(conditions, defs) if conditions else None
    )
    lib.held = ("turn",)
    draft = choose(req, s)
    assert draft.cards == (("broken", 1),)
    assert "broken" in late and "turn" in late and "lost" not in late
