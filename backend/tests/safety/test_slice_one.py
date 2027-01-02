import ast
import asyncio
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import anyio
import pytest

from app.llm.tasks import Call, Task
from app.safety.assessment import Failure
from app.safety.front import Contact, Front, RuleHit, Scope, Writes, handle
from app.safety.reader import Binding, Clear, Hit, NeedsContext, Unavailable, read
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
    assert isinstance(
        read(result(), quiet="tier_none", binding=Binding(uuid4(), uuid4(), (1, 0))), Clear
    )
    assert isinstance(read(result(needs_context=True), quiet="tier_none"), NeedsContext)
    binding = Binding(uuid4(), uuid4(), (1, 0))
    assert read(result(rule_ids=["rule_1"]), quiet="tier_none", binding=binding) == Unavailable(
        "inconsistent"
    )
    assert isinstance(read(Failure.INPUT, quiet="tier_none"), Unavailable)
    with pytest.raises(TypeError):
        bool(read(Failure.INPUT, quiet="tier_none"))


def test_F03_AC01_AC09_AC14_reader():
    trigger = dict(code="trigger_1", affected="unknown", currency="unclear")
    hit = result(tier="tier_x", triggers=[trigger], needs_context=True)
    assert isinstance(read(hit, quiet="tier_none"), Hit)
    binding = Binding(uuid4(), uuid4(), (1, 0))
    rejected = result(Call.D)
    assert read(rejected, quiet="tier_none", binding=binding) == Unavailable("rejected")
    verification = rejected.outputs[Task.VERIFY_REPLY].model_copy(update={"findings": []})
    incomplete = replace(rejected, outputs={**rejected.outputs, Task.VERIFY_REPLY: verification})
    assert read(incomplete, quiet="tier_none", binding=binding) == Unavailable("rejected")
    assert isinstance(
        read(result(Call.D, tier="tier_x", triggers=[trigger]), quiet="tier_none", binding=binding),
        Unavailable,
    )
    assert isinstance(read(result(tier="tier_x"), quiet="tier_none"), Hit)


def front(scope, *, limited=False):
    return Front(
        6000,
        lambda: scope,
        lambda text: RuleHit("urgent", ("X",)) if text.startswith("X") else None,
        lambda: limited,
        "PLACEHOLDER_UNREVIEWED",
        "PLACEHOLDER_UNREVIEWED",
        Writes(),
        2,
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


def test_F03_AC01_danger_without_codes():
    for missing in (False, True):
        assert isinstance(
            read(result(tier="tier_x", needs_context=missing), quiet="tier_none"), Hit
        )


def test_F02_AC01_clearance_binding():

    binding = Binding(uuid4(), uuid4(), (2, 1))
    clear = read(result(), quiet="tier_none", binding=binding)
    assert isinstance(clear, Clear) and clear.matches(binding, Call.A)
    for wrong in (
        replace(binding, message=uuid4()),
        replace(binding, family=uuid4()),
        replace(binding, mark=(2, 2)),
    ):
        assert not clear.matches(wrong, Call.A)
    assert not clear.matches(binding, Call.D)
    assert isinstance(read(result(), quiet="tier_none"), Unavailable)
    assert isinstance(read(result(), quiet="", binding=binding), Unavailable)
    assert isinstance(
        read(
            result(resolution={"option_code": "option_1", "span": "X"}),
            quiet="tier_none",
            binding=binding,
        ),
        Unavailable,
    )
    clean = result(Call.D)
    verify = clean.outputs[Task.VERIFY_REPLY]
    outputs = {
        **clean.outputs,
        Task.VERIFY_REPLY: verify.model_copy(update={"passed": True, "findings": []}),
    }
    clean = replace(clean, outputs=outputs)
    assert read(clean, quiet="tier_none", binding=binding).matches(binding, Call.D)
    for call in (Call.B, Call.C):
        assert isinstance(
            read(replace(clean, call=call), quiet="tier_none", binding=binding), Unavailable
        )
    assert isinstance(
        read(
            replace(clean, outputs={Task.SAFETY_ASSESS: outputs[Task.SAFETY_ASSESS]}),
            quiet="tier_none",
            binding=binding,
        ),
        Unavailable,
    )
    danger = outputs[Task.SAFETY_ASSESS].model_copy(
        update={"tier": "tier_x", "rule_ids": ["rule_1"]}
    )
    assert (
        read(
            replace(clean, outputs={**outputs, Task.SAFETY_ASSESS: danger}),
            quiet="tier_none",
            binding=binding,
        ).reason
        == "unlinked"
    )
    parent = verify.findings[0].model_copy(update={"basis": "parent_information", "span": "X"})
    assert (
        read(
            replace(
                clean,
                outputs={
                    **outputs,
                    Task.VERIFY_REPLY: verify.model_copy(update={"findings": [parent]}),
                },
            ),
            quiet="tier_none",
            binding=binding,
        ).reason
        == "unlinked"
    )


def test_F03_AC16_AC28_F02_AC50_AC66():
    from dataclasses import replace

    f = Families(1).get(uuid4())
    f.fill(f.generation(), Snapshot("on", 1))
    sent = []

    async def send(reply):
        sent.append(reply)

    async def write(hit):
        pass

    def broken(*args):
        raise ValueError("CANARY")

    base = front(Scope(f))
    for obj, body, expected in [
        (replace(base, rules=broken), b"Y", 503),
        (replace(base, authenticate=broken), b"Y", 503),
        (replace(base, limited=broken), b"Y", 503),
        (replace(front(None), rules=broken), b"X", 401),
        (replace(base, authenticate=broken, rules=broken), b"X" * 6001, 413),
        (base, b"Y" * 5000, 400),
        (front(Scope(f), limited=True), b"Y", 429),
        (base, b"Y\xff", 400),
        (base, b"Y\x00", 400),
        (base, b"X\x00", 200),
        (base, b"X\xff", 200),
        (base, b"X\xed\xa0\x80", 200),
        (base, b"X" * 5000, 200),
        (front(Scope(f, outage=True)), b"X", 200),
        (front(Scope(None, (Contact("A", "000"),))), b"X", 200),
    ]:
        asyncio.run(handle(obj, body, send, write, write))
        reply = sent[-1]
        assert reply.status == expected and "CANARY" not in repr(reply)
        if expected == 200:
            assert reply.save_status == "failed"
            assert reply.text == "PLACEHOLDER_UNREVIEWED" and "urgent" not in repr(reply)
            if obj.authenticate().family:
                assert reply.mark is not None
            else:
                assert not reply.contacts and reply.mark is None


@pytest.mark.parametrize("failure", ["send", "append", "persist", "sync"])
def test_F03_AC42_independent_writes(failure):
    events = []

    async def send(reply):
        events.append("send")
        if failure == "send":
            raise OSError()

    async def append(hit):
        events.append("append")
        if failure == "append":
            raise OSError()

    def sync(hit):
        events.append("append")
        raise OSError()

    async def persist(hit):
        events.append("persist")
        if failure == "persist":
            raise OSError()

    async def exercise():
        obj = front(Scope(Families(1).get(uuid4())))
        with pytest.raises(OSError if failure == "send" else RuntimeError):
            await handle(obj, b"X", send, sync if failure == "sync" else append, persist)
        await obj.writes.drain()
        assert obj.writes.failures == int(failure != "send")

    asyncio.run(exercise())
    assert sorted(events) == ["append", "persist", "send"]


@pytest.mark.parametrize("phase", ["send", "writes", "stall"])
def test_F03_AC29_disconnect_and_drain(phase):
    async def exercise():
        writes = Writes()
        ready = asyncio.Event()
        release = asyncio.Event()
        finished = []

        async def send(reply):
            if phase != "writes":
                ready.set()
                await asyncio.Future()

        async def write(hit):
            if phase == "writes":
                ready.set()
            await release.wait()
            finished.append(hit.event)

        obj = replace(
            front(Scope(Families(1).get(uuid4()))),
            writes=writes,
            send_timeout=0.05 if phase == "stall" else 5,
        )

        async def request():
            with anyio.CancelScope() as scope:
                if phase == "send":
                    asyncio.get_running_loop().call_soon(scope.cancel)
                await handle(obj, b"X", send, write, write)

        task = asyncio.create_task(request())
        await asyncio.wait_for(ready.wait(), 2)
        if phase == "writes":
            task.cancel()
        if phase == "stall":
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(asyncio.shield(task), 2)
        else:
            await asyncio.gather(task, return_exceptions=True)
        release.set()
        await asyncio.wait_for(writes.drain(), 2)
        assert len(finished) == 2 and finished[0] == finished[1]
        assert writes.failures == 0

    asyncio.run(exercise())


def test_F03_AC29_stalled_sender_preserves_order():
    async def exercise():
        started, persisted, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        obj = replace(front(Scope(Families(1).get(uuid4()))), send_timeout=0.1)

        async def send(reply):
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()

        async def append(hit):
            started.set()

        async def persist(hit):
            persisted.set()

        task = asyncio.create_task(handle(obj, b"X", send, append, persist))
        try:
            await asyncio.wait_for(started.wait(), 1)
            assert not persisted.is_set()
            await asyncio.wait_for(persisted.wait(), 1)
            await asyncio.wait_for(obj.writes.drain(), 1)
            assert not task.done()
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        assert obj.writes.failures == 0

    asyncio.run(exercise())


def test_slice_one_has_no_application_importers():
    root = Path(__file__).resolve().parents[2] / "app"
    for path in root.rglob("*.py"):
        if path.is_relative_to(root / "safety"):
            continue
        forbidden = {"reader", "*"}
        if path != root / "talk" / "route.py":
            forbidden.add("front")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module in {"app.safety", "safety"}:
                    assert not {a.name for a in node.names} & forbidden, path
                names = [module]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            for name in names:
                for prefix in ("app.safety.", "safety."):
                    if name.startswith(prefix):
                        assert name.removeprefix(prefix) not in forbidden, path


def test_F03_AC13_rules_failure_alert(capsys):
    def broken(text):
        raise ValueError("CANARY")

    async def send(reply):
        assert reply.status == 503

    async def forbidden(hit):
        pytest.fail("unexpected write")

    obj = replace(front(Scope(None)), rules=broken)
    asyncio.run(handle(obj, b"X", send, forbidden, forbidden))
    captured = capsys.readouterr().err
    assert "safety_rules_failed" in captured
    assert "CANARY" not in captured
