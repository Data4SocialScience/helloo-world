import asyncio
from dataclasses import replace
from threading import Event
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from app.guidance.choosing import Chooser
from app.guidance.ports import CardUnreadable, ContentChanged
from app.guidance.service import FirstAnswer, SafetyHandoff, Unavailable
from app.guidance.talk import ReleaseState, TalkGuidance
from app.llm.budget import ReplyBudget
from app.llm.tasks import Call, Task
from app.talk import ports
from tests.test_T8_answer import example
from tests.test_T8_choosing import BROKEN, LOST, QUESTION, choose, setup
from tests.test_T8_gate import card


def adapter(req, engine):
    turn = NS(
        message=uuid4(),
        family=NS(family_id=req.scope.family),
        child=req.scope.child,
        text=req.message,
    )
    cleared = NS(turn=turn.message, held_tier=req.held_tier)
    return (
        TalkGuidance(
            ports,
            engine,
            lambda *args: req,
            lambda *_: ReleaseState(req.scope, None, req.reader),
            True,
        ),
        turn,
        cleared,
    )


@pytest.mark.parametrize(
    "case",
    [
        "withdrawn",
        "malformed",
        "unreadable",
        "duplicate",
        "late",
        "concern",
        "registry",
        "blank",
        "duplicate_q",
    ],
)
def test_bad_neighbour(case, capsys):
    req, s, lib, fake = setup()
    read = lib.read

    def changed(scope, version, variant="general"):
        snap = read(scope, version, variant)
        if version == "lost":
            if case == "withdrawn" or (case == "late" and fake.requests):
                raise ContentChanged
            if case == "unreadable":
                raise CardUnreadable("private")
            if case == "malformed":
                return replace(snap, card=replace(snap.card, blocks=()))
            if case == "concern":
                return replace(snap, evidence=(replace(snap.evidence[0], concern=True),))
        return snap

    lib.read = changed
    entries = (BROKEN, LOST)
    if case == "duplicate":
        entries += (LOST,)
    if case in ("registry", "blank", "duplicate_q"):
        lib.held = ("lost",)
        entries = (BROKEN, replace(LOST, event="break"))
        s = replace(
            s,
            questions={
                "registry": (),
                "blank": (replace(QUESTION, text=" "),),
                "duplicate_q": (QUESTION, QUESTION),
            }[case],
        )
    result = choose(req, replace(s, entries=entries))
    assert result.cards == (("broken", 1),) and not result.gap and result.offer is None
    if case == "concern":
        assert result.questions == (("f", "q"),) and result.reason == "concern"
    if case != "late":
        assert "PLACEHOLDER_lost" not in fake.requests[0].data
    if case not in ("late", "concern"):
        log = capsys.readouterr().err
        assert "guidance_" in log and "private" not in log


def test_concern_to_real_talk_and_danger():
    req, s, lib, fake = setup()
    lib.current = replace(lib.current, evidence=(replace(lib.current.evidence[0], concern=True),))
    port, turn, clear = adapter(req, Chooser(lambda _: s))
    checked = asyncio.run(port.answer(turn, None, clear, req.budget))
    assert type(checked) is ports.Checked
    d = checked.draft
    assert d.kind == "fallback" and not d.gap and d.blocks and not d.cards
    assert d.reason == "concern" and d.questions == (("f", "q"),) and d.step is None
    fake.script(
        Task.SAFETY_ASSESS,
        dict(tier="hit", rule_ids=[], triggers=[], needs_context=False, resolution=None),
    )
    finding = asyncio.run(port.answer(turn, None, clear, req.budget))
    assert type(finding) is ports.Finding and isinstance(finding.value, SafetyHandoff)
    assert [r.call for r in fake.requests] == [Call.D, Call.D]


@pytest.mark.parametrize("field", ["family", "child", "text", "budget", "tier", "disabled"])
def test_adapter_guards(field):
    req = example()
    port, turn, clear = adapter(req, FirstAnswer("help_now", "v", card.digest))
    budget = req.budget
    if field == "family":
        turn.family.family_id = "another"
    if field == "child":
        turn.child = "another"
    if field == "text":
        turn.text = "another"
    if field == "budget":
        budget = ReplyBudget(10)
    if field == "tier":
        clear.held_tier = "concern"
    if field == "disabled":
        port = replace(port, allow_placeholders=False)
    assert asyncio.run(port.answer(turn, None, clear, budget)) == ports.NoAnswer("scope")


def test_restart_and_notice():
    req = example()
    port, turn, _ = adapter(req, None)
    cards = (("v", 1),)
    from app.guidance.talk import History

    turn.message = req.scope.turn
    history = History(req.scope, "v", False, False)
    port = replace(port, resolve=lambda *_: ReleaseState(req.scope, None, req.reader, history))

    def label():
        return asyncio.run(port.label(cards, turn))

    assert label() == "current"
    with req.reader() as r:
        r.current = replace(
            r.current,
            card=replace(r.current.card, servable=False),
            evidence=(replace(r.current.evidence[0], concern=True),),
        )
        assert label() == "withdrawn"

        def gone(*args):
            raise ContentChanged

        r.read = gone
        assert label() == "withdrawn"
        assert port.notice(label()).text == "[REVIEWER_COPY: WITHDRAWN]"
        turn.child = "other"
        assert label() == "no_longer_fits"
        turn.child = req.scope.child
        turn.family.family_id = "other"
        assert label() == "no_longer_fits"
    with pytest.raises(ValueError):
        port.notice("other")
    with pytest.raises(ValueError):
        asyncio.run(replace(port, allow_placeholders=False).label((), turn))
    with pytest.raises(ValueError):
        replace(port, allow_placeholders=False).notice("current")


def test_no_spurious_offer_or_gap(capsys):
    req, s, _, _ = setup()
    d = choose(req, replace(s, general_question=QUESTION))
    assert d.cards and d.offer is None and "guidance_gap" not in capsys.readouterr().err
    assert choose(replace(req, general="unsafe"), replace(s, entries=())) == Unavailable(
        "general_asset"
    )


def test_event_and_gap(capsys):
    req, s, _, _ = setup(message="xyz", event="turns")
    req = replace(req, lists=replace(req.lists, event_types=frozenset({"turns"})))
    d = asyncio.run(Chooser(lambda _: s, limit=1).answer(req))
    assert d.cards == (("turn", 1),)
    gap = choose(req, replace(s, entries=()))
    assert gap.gap and '"event_type": "turns"' in capsys.readouterr().err


def test_word_only():
    req, s, _, _ = setup(message="x", event="")
    s = replace(s, entries=(replace(LOST, title="x", version="z"), BROKEN))
    assert asyncio.run(Chooser(lambda _: s, limit=1).answer(req)).cards == (("z", 1),)


@pytest.mark.parametrize("stage", [1, 2])
def test_pool_timeout(stage):
    req, s, _, _ = setup()
    req = replace(
        req,
        limits=replace(req.limits, verify_s=0.1, replacement_s=0.1, commit_s=0.1, minimum_s=0.01),
        budget=ReplyBudget(0.7),
    )
    done = Event()
    calls = []

    def read(_):
        calls.append(1)
        if len(calls) == stage:
            done.wait(3)
        return s

    async def run():
        try:
            assert await asyncio.wait_for(Chooser(read).answer(req), 1.5) == Unavailable("deadline")
            assert len(calls) == stage
        finally:
            done.set()

    asyncio.run(run())


def test_deadline_after_last_read():
    req, s, _, _ = setup()
    now = [0]
    calls = []

    def read(_):
        calls.append(1)
        if len(calls) == 2:
            now[0] = 10
        return s

    assert asyncio.run(
        Chooser(read).answer(replace(req, budget=ReplyBudget(10, clock=lambda: now[0])))
    ) == Unavailable("deadline")


def test_restart_actual_release(monkeypatch):
    from app.guidance import talk
    from app.guidance.content import ContentReader
    from app.records import Role
    from app.talk.release import release_stored

    key = uuid4()
    req = example()
    tx = NS(role=Role.APP, scope=NS(family_id=req.scope.family))
    monkeypatch.setattr(talk, "read_card", lambda *_: None)
    monkeypatch.setattr("app.guidance.content.reads.read_card", lambda *_: None)
    from contextlib import nullcontext

    req = replace(
        req, reader=lambda: nullcontext(ContentReader(tx, None, (True, True, True), frozenset()))
    )
    port, turn, _ = adapter(req, None)
    assert talk.saved_card_class(tx, key) == 0
    for cls in (0, 1):
        cards = ((str(key), cls),)
        stored = ports.Stored(
            turn.message,
            uuid4(),
            uuid4(),
            "guidance",
            (ports.Block("action", "card", ("a",), "OLD"),),
            cards,
            turn.child,
            (0, 0),
            False,
        )
        label = asyncio.run(port.label(stored.cards, turn))
        assert label == "withdrawn"
        notice = port.notice(label)
        answer = release_stored(
            turn.message,
            admitted=ports.Admitted(turn.message, (0, 0), None),
            stored=stored,
            label=label,
            notice=notice,
            current=lambda *_: True,
            detected_since=lambda *_: False,
        )
        assert answer.blocks == (notice,) and not answer.cards and answer.step is None


def test_retrieval_urdu():
    from app.guidance.retrieval import _tokens

    assert _tokens("كيا، يه؟ هے\u06d4") == _tokens("کیا یہ ہے")
    assert _tokens("\uff21\uff01\uff22") == "a b"


def test_two_missing():
    from app.guidance.types import Assessment

    req, s, lib, _ = setup()
    lib.assess = lambda *_: Assessment("held", (), (("f", "q"), ("g", "q2")))
    d = choose(req, s)
    assert d.kind == "fallback" and d.offer is None


def test_foreign_concern():
    req, s, lib, _ = setup()
    e = lib.current.evidence[0]
    lib.current = replace(
        lib.current,
        evidence=(replace(e, concern=True, scope=replace(req.scope, family="another")),),
    )
    assert choose(req, s) == Unavailable("evidence_mismatch")


def test_only_bad():
    req, s, lib, fake = setup()
    lib.stopped = ("broken", "turn", "lost")
    d = choose(req, s)
    assert d.kind == "fallback" and not d.gap and d.blocks and not d.cards
    assert [r.call for r in fake.requests] == [Call.D]


def test_catalogue_removal():
    req, s, _, _ = setup()
    states = iter((s, replace(s, entries=(BROKEN,))))
    d = asyncio.run(Chooser(lambda _: next(states)).answer(req))
    assert d.cards == (("broken", 1),)


@pytest.mark.parametrize(
    "reason", ["invalid_condition", "invalid_definition", "missing_safety_definition"]
)
def test_log_codes(reason, capsys):
    req, s, lib, _ = setup()
    snap = lib.current
    if reason == "invalid_definition":
        lib.current = replace(snap, definitions=snap.definitions * 2)
    if reason == "missing_safety_definition":
        lib.current = replace(snap, definitions=(replace(snap.definitions[0], safety=False),))
    if reason == "invalid_condition":
        read = lib.read

        def broken(*args):
            state = read(*args)
            return replace(
                state,
                card=replace(
                    state.card, conditions=(replace(state.card.conditions[0], kind="bad"),)
                ),
            )

        lib.read = broken
    assert choose(req, s).kind == "fallback"
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize("which", ["winner", "held", "concern"])
def test_changed_dependency(which):
    req, s, lib, _ = setup()
    if which == "held":
        lib.held = ("lost",)
        s = replace(s, entries=(BROKEN, replace(LOST, event="break")))
    if which == "concern":
        read = lib.read

        def concerned(scope, version, variant):
            state = read(scope, version, variant)
            if version == "lost":
                return replace(state, evidence=(replace(state.evidence[0], concern=True),))
            return state

        lib.read = concerned
    states = iter((s, replace(s, entries=() if which == "winner" else (BROKEN,))))
    assert asyncio.run(Chooser(lambda _: next(states)).answer(req)) == Unavailable(
        "context_changed"
    )


def test_C_outer_limit(monkeypatch):
    req, s, _, _ = setup()
    started = []

    async def slow(*args, **kwargs):
        started.append(True)
        await asyncio.sleep(2)

    monkeypatch.setattr(Chooser, "_rank", slow)

    async def run():
        result = await asyncio.wait_for(
            Chooser(lambda _: s).answer(replace(req, budget=ReplyBudget(4.45))), 1.5
        )
        assert result == Unavailable("ranking") and started

    asyncio.run(run())


def test_disclosure_failure_logged(capsys):
    from app.guidance.content import assembly
    from app.guidance.gate import prepare

    req = example()
    with req.reader() as reader:

        def broken(*args):
            assembly(
                NS(version_id=uuid4(), claims=(), conditions=(), content_class=3, disclosure=None),
                (),
            )

        reader.read = broken
        version = str(uuid4())
        assert prepare(req.scope, version, card.digest, reader).reason == "missing_disclosure"
    log = capsys.readouterr().err
    assert "missing_disclosure" in log and version in log
