import asyncio
from uuid import uuid4

import pytest

from app.llm.tasks import Call
from app.safety.assessment import Failure
from app.safety.front import Contact, Front, RuleHit, Scope, handle
from app.safety.reader import Clear, Hit, NeedsContext, Unavailable, read
from app.safety.state import Families, Snapshot
from tests.t5_support import ANSWERS, client_for, fake_for, run


def result(call=Call.A, **changes):
    assessment = ANSWERS[next(k for k in ANSWERS if k.value == "safety_assess")]
    return run(
        client_for(
            fake_for(
                call, safety_assess={**assessment, "triggers": [], "resolution": None, **changes}
            )
        ),
        call,
    )


def test_F02_AC01_AC03_F03_AC26_reader():
    assert isinstance(read(result(), quiet="tier_none"), Clear)
    assert isinstance(read(result(needs_context=True), quiet="tier_none"), NeedsContext)
    assert isinstance(read(result(rule_ids=["rule_1"]), quiet="tier_none"), Unavailable)
    assert isinstance(read(Failure.INPUT, quiet="tier_none"), Unavailable)
    with pytest.raises(TypeError):
        bool(read(Failure.INPUT, quiet="tier_none"))


def test_F03_AC01_AC09_AC14_reader():
    trigger = dict(code="trigger_1", affected="unknown", currency="unclear")
    hit = result(tier="tier_x", triggers=[trigger], needs_context=True)
    assert isinstance(read(hit, quiet="tier_none"), Hit)
    assert isinstance(read(result(Call.D), quiet="tier_none"), Unavailable)
    assert isinstance(
        read(result(Call.D, tier="tier_x", triggers=[trigger]), quiet="tier_none"), Unavailable
    )
    assert isinstance(read(result(tier="tier_x"), quiet="tier_none"), Unavailable)


def front(scope, *, limited=False):
    return Front(
        6000,
        lambda: scope,
        lambda text: RuleHit("urgent", ("X",)) if text.startswith("X") else None,
        lambda: limited,
        "PLACEHOLDER_UNREVIEWED",
        "PLACEHOLDER_UNREVIEWED",
    )


def test_F03_AC02_AC03_AC29_F02_AC60_AC66():
    async def exercise():
        f = Families(1).get(uuid4())
        before = f.admit(0)
        started = asyncio.Event()
        release = asyncio.Event()
        sent = []

        async def append(hit):
            started.set()
            await release.wait()

        async def send(reply):
            assert not f.current(before)
            sent.append(reply)

        async def persist(hit):
            assert sent
            await release.wait()

        task = asyncio.create_task(
            handle(front(Scope(f), limited=True), b"X" * 5000, send, append, persist)
        )
        await asyncio.wait_for(started.wait(), 2)
        assert sent[0].kind == "safety" and sent[0].cards == ()
        assert sent[0].save_status == "failed"
        assert not sent[0].contacts
        release.set()
        await task

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "mode,expected", [("off", "not_requested"), ("on", "unconfirmed"), ("unknown", "failed")]
)
def test_F03_AC06_AC17_F02_AC77(mode, expected):
    f = Families(1).get(uuid4())
    if mode != "unknown":
        f.fill(f.generation(), Snapshot(mode, 1))
    events = []

    async def record(value):
        events.append(value)

    scope = Scope(f, contacts=(Contact("X", "000"),))
    asyncio.run(handle(front(scope), b"X", record, record, record))
    reply = next(x for x in events if hasattr(x, "kind"))
    assert reply.save_status == expected
    assert reply.contacts == scope.contacts
    assert events[-1].snapshot.mode == mode


def test_F02_AC50_F03_AC04_unbound():
    sent = []

    async def send(value):
        sent.append(value)

    async def forbidden(value):
        pytest.fail("unscoped write")

    for scope, body, code in [
        (None, b"X", 401),
        (Scope(None), b"X", 200),
        (Scope(None), b"Y", 503),
        (None, b"X" * 6001, 413),
    ]:
        asyncio.run(handle(front(scope), body, send, forbidden, forbidden))
        assert sent[-1].status == code
    assert sent[1].contacts == () and sent[1].mark is None
