import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest

from app.llm.budget import ReplyBudget
from app.llm.tasks import Call, Task
from app.safety.front import Front, Scope, Writes
from app.safety.port import Gates, Port, StoredHelp, Turn, Unassessed
from app.safety.queue import Queue
from app.safety.state import Snapshot
from tests.safety.test_deadlines import LIMITS, Transport
from tests.safety.test_replay import entry
from tests.t5_support import ANSWERS, LISTS, client_for, fake_for


def test_F02_AC79_F03_AC36_restart_marks(tmp_path):
    key, other = uuid4(), uuid4()
    queue = Queue(tmp_path)
    saved = entry(3, family=key, snapshot="on")
    queue.append(saved)
    gates = Gates(4, {key: (2, 9)}, queue)
    assert gates.admit(key, uuid4(), 0) is None
    fresh = gates.admit(other, uuid4(), 0)
    assert fresh.mark == (0, 0)
    assert not gates.detected_since(other, (0, 0))
    gates.family(key).confirm(queue.confirm(saved))
    old = gates.admit(key, uuid4(), 0)
    assert old.mark == (2, 9)
    assert not gates.detected_since(key, old.mark)
    assert gates.detected_since(key, (1, 3))
    assert not gates.current(replace(old, turn=uuid4()))
    hit = gates.family(key).detect("urgent", ("X",))
    assert not gates.current(old)
    assert gates.detected_since(key, old.mark)
    gates.family(key).confirm(hit.event)
    assert gates.admit(key, uuid4(), 0).mark == (4, 1)
    assert gates.current(fresh)
    assert not gates.detected_since(key, hit.mark)
    assert gates.detected_since(key, (99, 1))
    assert Gates(5, {key: hit.mark}, Queue(tmp_path)).admit(key, uuid4(), 0).mark == hit.mark


def test_F03_AC36_queued_highest(tmp_path):
    q = Queue(tmp_path)
    item = entry(8, snapshot="on")
    q.append(item)
    gates = Gates(3, {}, q)
    assert gates.detected_since(item.family, (0, 0))
    gates.family(item.family).confirm(q.confirm(item))
    assert gates.admit(item.family, uuid4(), 0).mark == (1, 8)


def build(tmp_path, transport, *, outage=False, fail=False):
    gates = Gates(3, {}, Queue(tmp_path))
    key = uuid4()
    scope = Scope(gates.family(key), outage=outage)
    turn = Turn(key, uuid4(), "CANARY", outage=outage, held_tier="none")
    calls = []

    async def append(detection):
        calls.append(("intent", detection))

    async def persist(detection):
        calls.append(("persist", detection))
        if fail:
            raise OSError("CANARY")

    front = Front(
        65536,
        lambda: scope,
        lambda _: None,
        lambda: False,
        "PLACEHOLDER_UNREVIEWED",
        "PLACEHOLDER_UNREVIEWED",
        Writes(),
        0.05,
    )
    port = Port(
        gates,
        front,
        client_for(transport),
        LISTS,
        LIMITS,
        "tier_none",
        {"tier_x": "urgent"},
        append,
        persist,
        "PLACEHOLDER_UNREVIEWED_CONTEXT",
    )
    return port, turn, calls


def model(**fields):
    data = {**ANSWERS[Task.SAFETY_ASSESS], "triggers": [], "resolution": None, **fields}
    return fake_for(Call.A, safety_assess=data)


@pytest.mark.parametrize("outage", [True, False])
def test_F02_AC45_AC47_lane_interrupts(tmp_path, outage):
    async def run():
        fake = model(tier="tier_x", needs_context=True)
        port, turn, calls = build(tmp_path, fake, outage=outage, fail=True)
        port = replace(port, front=replace(port.front, send_timeout=5))
        family = port.gates.family(turn.family)
        assert family.fill(family.generation(), Snapshot("on", 1))
        first = port.gates.admit(turn.family, uuid4(), 0)
        finding = await port.lane(turn)
        assert finding.turn == turn.message and "CANARY" not in repr(finding)
        assert not port.gates.current(first)
        assert port.detected_since(turn.family, first.mark)
        help = port.help(finding)
        assert help.reply.kind == "safety" and help.reply.mark == (3, 1)
        assert help.reply.save_status == ("failed" if outage else "unconfirmed")
        assert len(fake.requests) == 1
        assert not calls
        help.delivered()
        help.delivered()
        await asyncio.wait_for(port.front.writes.drain(), 1)
        assert [a for a, _ in calls] == ["intent", "persist"]
        assert port.front.writes.failures == 1
        assert port.gates.admit(turn.family, uuid4(), 0) is None

    asyncio.run(run())


def test_F02_AC49_failed_lane_never_clears(tmp_path):
    async def hang(request):
        await asyncio.Future()

    async def run():
        port, turn, calls = build(tmp_path, Transport(hang))
        port = replace(port, limits=replace(LIMITS, lane_s=0.05, minimum_s=0.01))
        assert await asyncio.wait_for(port.lane(turn), 1) is None
        assert not calls
        assert isinstance(
            await port.assess(turn, await port.admit(turn, 0), ReplyBudget(0)),
            Unassessed,
        )

    asyncio.run(run())


def test_F02_AC01_one_message_only(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model())
        admitted = await port.admit(turn, 0)
        clear = await port.assess(turn, admitted, ReplyBudget(30))
        assert clear.matches(turn, admitted)
        assert not clear.matches(turn, replace(admitted))
        assert not port.current(replace(admitted, mark=(1, 1)))
        for wrong in (
            replace(turn, message=uuid4()),
            replace(turn, family=uuid4()),
            replace(turn, text="OTHER"),
        ):
            assert not clear.matches(wrong, admitted)
            assert isinstance(await port.assess(wrong, admitted, ReplyBudget(30)), Unassessed)
        port.gates.family(turn.family).detect("urgent", ("X",))
        assert not clear.matches(turn, admitted)
        assert not calls

    asyncio.run(run())


def test_F03_AC29_help_without_callback(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        finding = await port.lane(turn)
        assert port.help(finding).reply.kind == "safety"
        await asyncio.wait_for(port.front.writes.drain(), 1)
        assert [a for a, _ in calls] == ["intent", "persist"]

    asyncio.run(run())


def test_F02_AC47_pending_and_failed_open(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"), outage=True)
        port.gates.family(turn.family).detect("urgent", ("X",))
        assert await port.admit(turn, 0) is None
        finding = await port.lane(turn)
        assert port.help(finding).reply.mark == (3, 2)
        port.help(finding).delivered()
        await port.front.writes.drain()
        assert len(calls) == 2

    asyncio.run(run())


def test_F02_AC45_slow_ordinary_work_and_failing_help_writer(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        started = asyncio.Event()
        release = asyncio.Event()

        async def stalled(hit):
            started.set()
            await release.wait()
            raise OSError("CANARY")

        port = replace(port, append=stalled)
        admitted = await port.admit(turn, 0)
        finding = await port.assess(turn, admitted, ReplyBudget(30))
        assert not port.current(admitted)
        help = port.help(finding)
        assert help.reply.kind == "safety"
        await asyncio.wait_for(started.wait(), 1)
        assert not calls
        help.delivered()
        await asyncio.wait_for(asyncio.sleep(0), 1)
        release.set()
        await port.front.writes.drain()
        assert [name for name, _ in calls] == ["persist"]
        assert port.front.writes.failures == 1

    asyncio.run(run())


def test_F03_AC26_missing_context_and_invalid_boot(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(needs_context=True))
        finding = await port.lane(turn)
        assert port.help(finding).reply.kind == "safety"
        assert not calls
        assert not port.detected_since(turn.family, (0, 0))
        with pytest.raises(ValueError):
            replace(port, tiers={})
        with pytest.raises(ValueError):
            replace(port, context_prompt="")
        assert port.help(finding).reply.mark == (0, 0)

    asyncio.run(run())


def test_F02_AC45_detection_during_assessment(tmp_path):
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        fake = model()

        async def slow(request):
            started.set()
            await release.wait()
            return await fake.send(request)

        port, turn, calls = build(tmp_path, Transport(slow))
        admitted = await port.admit(turn, 0)
        task = asyncio.create_task(port.assess(turn, admitted, ReplyBudget(30)))
        await asyncio.wait_for(started.wait(), 1)
        other = replace(port, client=client_for(model(tier="tier_x")))
        finding = await other.lane(replace(turn, message=uuid4()))
        assert other.help(finding).reply.kind == "safety"
        other.help(finding).delivered()
        release.set()
        assert isinstance(await task, Unassessed)
        await port.front.writes.drain()
        assert len(calls) == 2

    asyncio.run(run())


def test_F03_AC26_context_prompt_is_separate(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(needs_context=True))
        port = replace(port, context_prompt="PLACEHOLDER_UNREVIEWED_CONTEXT")
        result = await port.lane(turn)
        assert port.help(result).reply.text == "PLACEHOLDER_UNREVIEWED_CONTEXT"
        assert not calls

    asyncio.run(run())


def test_F02_AC47_outage_queues_without_words(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"), outage=True, fail=True)
        queue = Queue(tmp_path)

        async def write(hit):
            item = entry(hit.mark[1], family=hit.family, snapshot=hit.snapshot.mode)
            item = item.model_copy(update={"event": hit.event, "boot": hit.mark[0]})
            assert queue.append(item).status == "flushed"
            port.gates.family(hit.family).flushed_offline(hit.event)

        port = replace(port, append=write)
        finding = await port.lane(turn)
        help = port.help(finding)
        assert help.reply.save_status == "failed"
        help.delivered()
        await port.front.writes.drain()
        assert b"CANARY" not in queue.path.read_bytes()
        assert len(queue.ordered()) == 1
        assert [name for name, _ in calls] == ["persist"]
        restarted = Gates(4, {}, Queue(tmp_path))
        assert restarted.admit(turn.family, uuid4(), 0) is None
        assert restarted.detected_since(turn.family, (0, 0))

    asyncio.run(run())


def test_F02_AC49_broken_model_and_clean_lane(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model())
        assert await port.lane(turn) is None
        assert not calls

        async def broken(request):
            raise RuntimeError("CANARY")

        port = replace(port, client=client_for(Transport(broken)))
        assert await port.lane(turn) is None
        assert isinstance(
            await port.assess(turn, await port.admit(turn, 0), ReplyBudget(30)), Unassessed
        )
        assert not calls

    asyncio.run(run())


def test_F02_AC47_model_hit_with_no_permission(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        finding = await port.lane(turn)
        assert port.help(finding).reply.save_status == "failed"
        port.help(finding).delivered()
        await port.front.writes.drain()
        assert calls[-1][1].snapshot.mode == "unknown"

    asyncio.run(run())


@pytest.mark.parametrize(
    "before,after,status", [("on", "off", "unconfirmed"), ("off", "on", "not_requested")]
)
def test_F02_AC75_AC76_lane_consent_switch(tmp_path, before, after, status):
    async def run():
        fake = model(tier="tier_x")
        started, release = asyncio.Event(), asyncio.Event()

        async def slow(request):
            started.set()
            await release.wait()
            return await fake.send(request)

        port, turn, calls = build(tmp_path, Transport(slow))
        family = port.gates.family(turn.family)
        assert family.fill(family.generation(), Snapshot(before, 1))
        task = asyncio.create_task(port.lane(turn))
        await asyncio.wait_for(started.wait(), 1)
        family.begin_change()
        family.finish_change(Snapshot(after, 2))
        help = port.help(await task) if task.done() else None
        release.set()
        assert help is None
        help = port.help(await task)
        assert help.reply.save_status == status
        help.delivered()
        await port.front.writes.drain()
        assert calls[-1][1].snapshot == Snapshot(before, 1)

    asyncio.run(run())


def test_F02_AC66_invalid_model_hit_never_promises_save(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        family = port.gates.family(turn.family)
        assert family.fill(family.generation(), Snapshot("on", 1))
        for text in ("X" * 4001, "X\x00", "X\ud800", ""):
            finding = await port.lane(replace(turn, text=text))
            help = port.help(finding)
            assert help.reply.save_status == "failed"
            help.delivered()
        await port.front.writes.drain()
        assert len(calls) == 8

    asyncio.run(run())


def test_F03_AC42_failed_intent_does_not_abandon_persistence(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        release = asyncio.Event()
        started = asyncio.Event()

        async def fail(hit):
            raise OSError("CANARY")

        async def persist(hit):
            started.set()
            await release.wait()
            calls.append(("persist", hit))

        port = replace(port, append=fail, persist=persist)
        finding = await port.lane(turn)
        port.help(finding).delivered()
        await asyncio.wait_for(started.wait(), 1)
        draining = asyncio.create_task(port.front.writes.drain())
        try:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(asyncio.shield(draining), 0.05)
        finally:
            release.set()
            await draining
        assert [name for name, _ in calls] == ["persist"]
        assert port.front.writes.failures == 1

    asyncio.run(run())


def test_F02_AC45_earlier_turn_still_gets_help(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        admitted = await port.admit(turn, 0)
        second = await port.lane(replace(turn, message=uuid4()))
        assert port.help(second).reply.kind == "safety"
        result = await port.assess(turn, admitted, ReplyBudget(30))
        assert port.help(result).reply.mark == (3, 2)
        assert not port.current(admitted)
        port.help(second).delivered()
        port.help(result).delivered()
        await port.front.writes.drain()
        assert len(calls) == 4

    asyncio.run(run())


@pytest.mark.parametrize("queued", [False, True])
def test_F03_AC26_followup_gets_help_while_blocked(tmp_path, queued):
    async def run():
        port, turn, calls = build(tmp_path, model(needs_context=True))
        port = replace(port, gates=Gates(3, {turn.family: (2, 7)}, Queue(tmp_path)))
        family = port.gates.family(turn.family)
        hit = family.detect("urgent", ("X",))
        if queued:
            family.flushed_offline(hit.event)
        finding = await port.lane(turn)
        reply = port.help(finding).reply
        assert reply.text == port.context_prompt and reply.mark == hit.mark
        assert not reply.cards and not calls
        assert await port.admit(turn, 0) is None

    asyncio.run(run())


def test_F03_AC36_restart_without_database(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"), outage=True)
        gates = Gates(3, None, Queue(tmp_path))
        port = replace(port, gates=gates)
        other = uuid4()
        assert gates.admit(other, uuid4(), 0) is None
        assert gates.detected_since(other, (0, 0))
        finding = await port.lane(turn)
        assert port.help(finding).reply.kind == "safety"
        port.help(finding).delivered()
        await port.front.writes.drain()
        assert len(calls) == 2
        gates.load({other: (2, 9)})
        with pytest.raises(RuntimeError):
            gates.load({})
        assert gates.admit(other, uuid4(), 0).mark == (2, 9)
        assert not gates.detected_since(other, (2, 9))
        assert gates.detected_since(other, (0, 0))
        assert gates.admit(turn.family, uuid4(), 0) is None

    asyncio.run(run())


def test_F03_AC36_bad_mark_isolated(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        gates = Gates(3, {turn.family: (3, 1)}, Queue(tmp_path))
        port = replace(port, gates=gates)
        assert gates.admit(uuid4(), uuid4(), 0).mark == (0, 0)
        assert await port.admit(turn, 0) is None
        assert gates.detected_since(turn.family, (0, 0))
        finding = await port.lane(turn)
        assert port.help(finding).reply.kind == "safety"
        port.help(finding).delivered()
        await port.front.writes.drain()
        assert len(calls) == 2

    asyncio.run(run())


def test_F02_AC45_spent_budget_still_checks(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        result = await port.assess(turn, await port.admit(turn, 0), ReplyBudget(0))
        assert port.help(result).reply.kind == "safety"
        port.help(result).delivered()
        await port.front.writes.drain()
        assert len(calls) == 2

    asyncio.run(run())


def test_F02_AC45_invalid_configuration(tmp_path):
    port, _, _ = build(tmp_path, model())
    with pytest.raises(ValueError):
        replace(port, limits=replace(LIMITS, lane_s=LIMITS.minimum_s))
    with pytest.raises(ValueError):
        replace(port, tiers={"tier_x": "URGENT"})
    with pytest.raises(ValueError):
        Gates(0, {}, Queue(tmp_path))


def test_F02_AC76_assessment_uses_original_consent(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        family = port.gates.family(turn.family)
        assert family.fill(family.generation(), Snapshot("on", 1))
        admitted = await port.admit(turn, 0)
        family.begin_change()
        family.finish_change(Snapshot("off", 2))
        help = port.help(await port.assess(turn, admitted, ReplyBudget(30)))
        assert help.reply.save_status == "unconfirmed"
        help.delivered()
        await port.front.writes.drain()
        assert calls[-1][1].snapshot == Snapshot("on", 1)

    asyncio.run(run())


def test_F02_AC01_consume_once(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model())
        admitted = await port.admit(turn, 0)
        cleared = await port.assess(turn, admitted, ReplyBudget(30))
        assert not cleared.consume(replace(turn, message=uuid4()), admitted)
        assert cleared.consume(turn, admitted)
        assert not cleared.consume(turn, admitted)
        assert isinstance(await port.assess(turn, admitted, ReplyBudget(30)), Unassessed)
        assert not calls

    asyncio.run(run())


def test_F03_AC26_unloaded_context_and_recovery(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(needs_context=True), outage=True)
        gates = Gates(3, None, Queue(tmp_path))
        port = replace(port, gates=gates)
        reply = port.help(await port.lane(turn)).reply
        assert reply.text == port.context_prompt and reply.mark is None
        assert not calls
        hit = gates.family(turn.family).detect("urgent", ("X",))
        gates.family(turn.family).confirm(hit.event)
        gates.load({turn.family: hit.mark})
        assert gates.admit(turn.family, uuid4(), 0).mark == hit.mark
        assert not gates.detected_since(turn.family, hit.mark)

    asyncio.run(run())


def test_F02_AC76_expired_budget_preserves_consent(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(tier="tier_x"))
        family = port.gates.family(turn.family)
        assert family.fill(family.generation(), Snapshot("off", 1))
        admitted = await port.admit(turn, 0)
        family.begin_change()
        family.finish_change(Snapshot("on", 2))
        help = port.help(await port.assess(turn, admitted, ReplyBudget(0)))
        assert help.reply.save_status == "not_requested"
        help.delivered()
        await port.front.writes.drain()
        assert calls[-1][1].snapshot == Snapshot("off", 1)

    asyncio.run(run())


def test_F02_AC74_waiters_leave_other_families_free(tmp_path):
    async def run():
        port, turn, _ = build(tmp_path, model())
        family = port.gates.family(turn.family)
        hit = family.detect("urgent", ("X",))
        waiting = asyncio.create_task(port.admit(turn, 1))
        await asyncio.sleep(0)
        assert not waiting.done()
        assert await port.admit(replace(turn, family=uuid4()), 0)
        family.confirm(hit.event)
        assert (await asyncio.wait_for(waiting, 1)).mark == hit.mark
        assert await port.admit(turn, 0)

    asyncio.run(run())


def test_F02_AC49_spent_budget_cannot_release(tmp_path):
    async def run():
        fake = model()
        port, turn, calls = build(tmp_path, fake)
        result = await port.assess(turn, await port.admit(turn, 0), ReplyBudget(0))
        assert result == Unassessed("budget")
        assert len(fake.requests) == 1 and not calls

    asyncio.run(run())


def test_F03_AC26_queued_mark_without_database(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(needs_context=True))
        queue = Queue(tmp_path)
        queue.append(entry(4, family=turn.family, snapshot="on"))
        port = replace(port, gates=Gates(3, None, queue))
        reply = port.help(await port.lane(turn)).reply
        assert reply.mark == (1, 4) and not calls
        with pytest.raises(ValueError):
            port.replay(turn, StoredHelp(turn.family, turn.message, "saved"))
        assert await port.admit(turn, 0) is None

    asyncio.run(run())


def test_F03_AC26_live_mark_while_history_unknown(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model(needs_context=True))
        port = replace(port, gates=Gates(3, None, Queue(tmp_path)))
        hit = port.gates.family(turn.family).detect("urgent", ("X",))
        assert port.help(await port.lane(turn)).reply.mark == hit.mark
        assert not calls

    asyncio.run(run())


@pytest.mark.parametrize("held", ["none", "urgent"])
def test_F02_AC45_partial_budget_retries_safety_only(tmp_path, held):
    async def run():
        fake = model(tier="tier_x")
        calls_made = 0

        async def slow_first(request):
            nonlocal calls_made
            calls_made += 1
            if calls_made == 1:
                await asyncio.Future()
            return await fake.send(request)

        port, turn, calls = build(tmp_path, Transport(slow_first))
        turn = replace(turn, held_tier=held)
        port = replace(port, limits=replace(LIMITS, minimum_s=0.01, lane_s=0.5))
        admitted = await port.admit(turn, 0)
        result = await port.assess(turn, admitted, ReplyBudget(6.06))
        assert port.help(result).reply.kind == "safety"
        assert calls_made == 2
        port.help(result).delivered()
        await port.front.writes.drain()
        assert len(calls) == 2

    asyncio.run(run())


def test_F03_AC36_unavailable_history_never_waits(tmp_path):
    async def run():
        port, turn, _ = build(tmp_path, model(tier="tier_x"))
        for marks in (None, {turn.family: (4, 2)}):
            gates = Gates(3, marks, Queue(tmp_path))
            service = replace(port, gates=gates)
            assert await asyncio.wait_for(service.admit(turn, 5), 0.2) is None
            finding = await service.lane(turn)
            assert service.help(finding).reply.kind == "safety"
            service.help(finding).delivered()
            await service.front.writes.drain()

    asyncio.run(run())


def test_F03_AC36_queued_mark_wins_and_zero_is_invalid(tmp_path):
    q = Queue(tmp_path)
    item = entry(5, snapshot="on").model_copy(update={"boot": 2})
    q.append(item)
    bad = entry(0, snapshot="on").model_copy(update={"boot": 0})
    q.append(bad)
    gates = Gates(3, {item.family: (2, 3)}, q)
    for row in (item, bad):
        gates.family(row.family).confirm(q.confirm(row))
    assert gates.admit(item.family, uuid4(), 0).mark == (2, 5)
    assert gates.detected_since(item.family, (2, 3))
    assert gates.admit(bad.family, uuid4(), 0) is None
    assert gates.observed_mark(bad.family) is None


def test_F02_AC01_fresh_admission_rejects_changed_words(tmp_path):
    async def run():
        fake = model()
        port, turn, calls = build(tmp_path, fake)
        admitted = await port.admit(turn, 0)
        assert await port.assess(
            replace(turn, text="OTHER"), admitted, ReplyBudget(30)
        ) == Unassessed("stale")
        assert not fake.requests and not calls
        assert (await port.assess(turn, admitted, ReplyBudget(30))).matches(turn, admitted)

    asyncio.run(run())


def test_F03_AC08_held_support_and_clearance(tmp_path):
    async def run():
        port, turn, calls = build(tmp_path, model())
        for held in ("none", "concern", "urgent", "emergency"):
            current = replace(turn, held_tier=held)
            admitted = await port.admit(current, 0)
            result = await port.assess(current, admitted, ReplyBudget(30))
            if held in ("none", "concern"):
                assert result.held_tier == held and result.consume(current, admitted)
            else:
                assert port.help(result).reply.kind == "safety"
                assert port.help(result).reply.mark == (0, 0)
                assert port.help(result).reply.text == port.front.help_text
                reused = await port.assess(current, admitted, ReplyBudget(30))
                assert port.help(reused).reply.text == port.front.help_text
                changed = await port.assess(
                    replace(current, text="OTHER"), admitted, ReplyBudget(30)
                )
                assert port.help(changed).reply.text == port.front.help_text
            assert not calls

    asyncio.run(run())


def test_F03_AC09_output_handoff(tmp_path):
    from tests.safety.test_slice_one import result

    async def run():
        port, turn, calls = build(tmp_path, model())
        admitted = await port.admit(turn, 0)
        clear = await port.assess(turn, admitted, ReplyBudget(30))
        paired = await asyncio.to_thread(result, Call.D, tier="tier_x", rule_ids=["rule_1"])
        assessment = paired.outputs[Task.SAFETY_ASSESS]
        verdict = paired.outputs[Task.VERIFY_REPLY]
        finding = verdict.findings[0].model_copy(
            update={"basis": "parent_information", "code": "safety_flag", "span": "CANARY"}
        )
        verified = verdict.model_copy(update={"findings": [finding]})
        assert port.route(assessment, verified, turn.text) == "hit"
        assert port.route(assessment, verified, "OTHER") == "unavailable"
        assert port.route(assessment, verdict, turn.text) == "unavailable"
        assert (
            port.route(
                assessment,
                verified.model_copy(update={"findings": [finding, verdict.findings[0]]}),
                turn.text,
            )
            == "hit"
        )
        assert (
            port.route(assessment.model_copy(update={"needs_context": True}), verified, turn.text)
            == "hit"
        )
        assert (
            port.route(assessment.model_copy(update={"needs_context": True}), verdict, turn.text)
            == "needs_context"
        )
        context = port.handoff(
            turn,
            admitted,
            "needs_context",
            assessment.model_copy(update={"needs_context": True}),
            verdict,
        )
        assert port.help(context).reply.text == port.context_prompt
        assert not calls
        assert isinstance(
            port.handoff(replace(turn, text="OTHER"), admitted, "hit", assessment, verified),
            Unassessed,
        )
        assert port.handoff(
            replace(turn, message=uuid4()), admitted, "hit", assessment, verified
        ) == Unassessed("stale")
        other = replace(turn, text="CANARY again")
        assert port.handoff(other, admitted, "hit", assessment, verified) == Unassessed("stale")
        mixed = verified.model_copy(update={"findings": [verdict.findings[0], finding]})
        late = port.handoff(turn, admitted, "hit", assessment, mixed)
        assert not clear.matches(turn, admitted)
        assert isinstance(port.handoff(turn, admitted, "hit", assessment, verified), Unassessed)
        assert port.help(late).reply.kind == "safety"
        assert not port.help(late).reply.cards
        port.help(late).delivered()
        await port.front.writes.drain()
        assert [name for name, _ in calls] == ["intent", "persist"]

    asyncio.run(run())


def test_F02_AC79_replay_is_history(tmp_path):

    port, turn, calls = build(tmp_path, model())
    stored = StoredHelp(turn.family, turn.message, "PLACEHOLDER_UNREVIEWED_CONTEXT")
    with pytest.raises(ValueError):
        port.replay(turn, replace(stored, text=" "))
    before = port.gates.observed_mark(turn.family)
    for _ in range(2):
        help = port.replay(turn, stored)
        assert help.reply.text == stored.text and help.reply.save_status == "saved"
        assert help.reply.mark == before and not help.reply.contacts
        help.delivered()
    assert not calls and port.gates.observed_mark(turn.family) == before
    with pytest.raises(ValueError):
        port.replay(replace(turn, family=uuid4()), stored)
    with pytest.raises(ValueError):
        port.replay(replace(turn, message=uuid4()), stored)


def test_F02_AC01_front_pass_only_on_valid_scoped_miss(tmp_path):
    from app.safety.front import Passed, check

    port, turn, calls = build(tmp_path, model())
    front = port.front
    passed = check(front, turn.text.encode())
    assert isinstance(passed, Passed) and passed.text == turn.text
    assert "CANARY" not in repr(passed)
    outage = check(
        replace(front, authenticate=lambda: Scope(passed.family, outage=True)), turn.text.encode()
    )
    assert isinstance(outage, Passed) and outage.outage
    assert check(front, b"\xff").status == 400
    assert check(replace(front, limited=lambda: True), b"Y").status == 429
    assert check(replace(front, authenticate=lambda: Scope(None)), b"Y").status == 503
    assert check(replace(front, authenticate=lambda: None), b"Y").status == 401
    assert not calls


def test_F03_AC09_real_t8_handoff_and_context(tmp_path):
    from app.guidance.service import SafetyHandoff
    from tests.test_T8_answer import answer, example

    async def run():
        port, turn, calls = build(tmp_path, model())
        admitted = await port.admit(turn, 0)
        assert (await port.assess(turn, admitted, ReplyBudget(30))).matches(turn, admitted)
        for needs in (True, False):
            fake = fake_for(
                Call.D,
                safety_assess=dict(
                    tier="tier_x", rule_ids=[], triggers=[], needs_context=needs, resolution=None
                ),
                verify_reply=dict(
                    passed=False,
                    findings=[
                        dict(
                            code="safety_flag",
                            basis="parent_information",
                            span="CANARY" if not needs else "OTHER",
                        )
                    ],
                ),
            )
            request = replace(
                example(), message=turn.text, route=port.route, client=client_for(fake), lists=LISTS
            )
            handoff = await answer(request)
            assert isinstance(handoff, SafetyHandoff)
            outcome = port.handoff(
                turn, admitted, handoff.route, handoff.assessment, handoff.verification
            )
            help = port.help(outcome)
            assert help.reply.kind == "safety" and not help.reply.cards
            assert help.reply.text == (port.context_prompt if needs else port.front.help_text)
            help.delivered()
            await port.front.writes.drain()
            assert len(calls) == (0 if needs else 2)

    asyncio.run(run())


def test_F02_AC52_d_source_and_rejected_drafts(tmp_path):
    from tests.safety.test_slice_one import result

    port, turn, calls = build(tmp_path, model())
    paired = result(Call.D, tier="tier_x")
    assessment = paired.outputs[Task.SAFETY_ASSESS]
    verdict = paired.outputs[Task.VERIFY_REPLY]
    finding = verdict.findings[0].model_copy(
        update={"basis": "parent_information", "span": "PARENT"}
    )
    verified = verdict.model_copy(update={"findings": [finding]})
    assert port.route(assessment, verified, turn.text, prior_parent_turns=("PARENT",)) == "hit"
    assert port.route(assessment, verified, turn.text) == "unavailable"
    assert port.route(assessment, verified, "PAR", prior_parent_turns=("ENT",)) == "unavailable"
    comma = verified.model_copy(update={"findings": [finding.model_copy(update={"span": ","})]})
    assert port.route(assessment, comma, "Yes, please") == "unavailable"
    assert port.route(assessment, verified, "PARENTS") == "unavailable"
    composed = verified.model_copy(update={"findings": [finding.model_copy(update={"span": "é"})]})
    assert port.route(assessment, composed, "e\u0301") == "unavailable"
    assert port.route(assessment, verified, "PARENT\u0301") == "unavailable"
    assert port.route(assessment, verified, "PARENT", prior_parent_turns=()) == "hit"
    assert port.route(assessment, verdict, "PARENT") == "unavailable"
    assert (
        port.route(assessment.model_copy(update={"tier": "tier_none"}), verified, "PARENT")
        == "unavailable"
    )
    assert (
        port.route(assessment.model_copy(update={"tier": "bad"}), verified, "PARENT")
        == "unavailable"
    )
    assert (
        port.route(
            assessment,
            verified.model_copy(
                update={"findings": [finding.model_copy(update={"basis": "reviewed_text_fit"})]}
            ),
            "PARENT",
        )
        == "unavailable"
    )
    assert not calls


def test_F02_AC01_front_handle_continues_once(tmp_path):
    from app.safety.front import Passed, handle

    async def run():
        port, turn, calls = build(tmp_path, model())
        sent = []

        async def send(reply):
            sent.append(reply)

        passed = await handle(port.front, turn.text.encode(), send, port.append, port.persist)
        assert isinstance(passed, Passed) and passed.family is port.gates.family(turn.family)
        assert not sent and not calls
        front = replace(port.front, rules=lambda _: RuleHit("urgent", ("X",)))
        assert await handle(front, turn.text.encode(), send, port.append, port.persist) is None
        assert len(sent) == 1 and sent[0].kind == "safety" and len(calls) == 2

    from app.safety.front import RuleHit

    asyncio.run(run())


def test_F03_AC08_unknown_held_state_waits_for_context(tmp_path, capsys):
    async def run():
        port, turn, calls = build(tmp_path, model())
        turn = replace(turn, held_tier=None)
        result = await port.assess(turn, await port.admit(turn, 0), ReplyBudget(30))
        assert port.help(result).reply.text == port.context_prompt
        assert not calls

    asyncio.run(run())
    captured = capsys.readouterr()
    assert "safety_held_tier_unknown" in captured.out + captured.err
    assert "CANARY" not in captured.out + captured.err


def test_F02_AC52_output_clear_requires_full_pass(tmp_path):
    from tests.safety.test_slice_one import result

    port, turn, _ = build(tmp_path, model())
    pair = result(Call.D)
    assessment = pair.outputs[Task.SAFETY_ASSESS]
    verdict = pair.outputs[Task.VERIFY_REPLY]
    clean = verdict.model_copy(update={"passed": True, "findings": []})
    assert port.route(assessment, clean, turn.text) == "clear"
    assert (
        port.route(assessment.model_copy(update={"triggers": [object()]}), clean, turn.text)
        == "unavailable"
    )
    assert port.route(assessment, verdict, turn.text) == "unavailable"
    assert (
        port.route(assessment.model_copy(update={"tier": "tier_x"}), clean, turn.text)
        == "unavailable"
    )
    assert (
        port.route(assessment.model_copy(update={"rule_ids": ["rule_1"]}), clean, turn.text)
        == "unavailable"
    )
    assert (
        port.route(assessment.model_copy(update={"resolution": object()}), clean, turn.text)
        == "unavailable"
    )
    assert (
        port.route(assessment, clean.model_copy(update={"passed": False}), turn.text)
        == "unavailable"
    )
    assert (
        port.route(assessment, clean.model_copy(update={"findings": verdict.findings}), turn.text)
        == "unavailable"
    )


@pytest.mark.parametrize("held", ["urgent", "emergency"])
@pytest.mark.parametrize("failure", ["down", "timeout"])
def test_held_support_when_check_fails(tmp_path, held, failure):
    async def broken(request):
        if failure == "timeout":
            await asyncio.sleep(10)
        raise RuntimeError("CANARY")

    async def run():
        port, turn, calls = build(tmp_path, Transport(broken))
        turn = replace(turn, held_tier=held)
        admitted = await port.admit(turn, 0)
        result = await port.assess(turn, admitted, ReplyBudget(30))
        assert port.help(result).reply.text == port.front.help_text
        offline = replace(port, gates=Gates(3, None, Queue(tmp_path)))
        assert await offline.admit(turn, 0) is None
        assert offline.help(await offline.lane(turn)).reply.text == port.front.help_text
        assert not calls

    asyncio.run(run())
