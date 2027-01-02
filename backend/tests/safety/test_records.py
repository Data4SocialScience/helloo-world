"""Disposable PostgreSQL, synthetic codes only."""

import asyncio
from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

import pytest

from app.records import FamilyScope, Role, family_transaction, safety
from app.safety.front import RuleHit, Scope, handle
from app.safety.port import Gates
from app.safety.queue import Queue
from app.safety.recording import Bundle, Recorder
from app.safety.state import Snapshot
from tests.safety.test_port import build, model
from tests.t2_support import APP, NOW, REVISION_EXPIRY, Sample, connect, scoped

pytestmark = pytest.mark.database


@contextmanager
def transaction(family):
    with (
        connect() as db,
        family_transaction(db, Role.APP, FamilyScope(family), REVISION_EXPIRY) as tx,
    ):
        yield tx


def home():
    sample = Sample()
    with scoped(APP, sample.family) as db:
        sample.start(db)
    return sample


def writer(root, boot=1):
    queue = Queue(root)
    return Recorder(
        Gates(boot, None, queue),
        queue,
        transaction,
        {1: Bundle(2, "response_A", {"RULE_X": uuid4()})},
        1,
        120,
        300,
        600,
    )


def test_F03_AC36_front_to_database_and_restart(tmp_path):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        key = sample.family
        family = recorder.gates.family(key)
        assert recorder.gates.admit(key, uuid4(), 0) is None
        history = await recorder.history(key, sample.conversation)
        assert history.held == "none" and history.mark == (0, 0)
        assert family.snapshot() == Snapshot("on", 1)
        assert not recorder.gates.history_known(uuid4())
        port, _, _ = build(tmp_path, model())
        scope = Scope(family, message=uuid4(), conversation=sample.conversation, observed=0)
        front = replace(
            port.front, authenticate=lambda: scope, rules=lambda _: RuleHit("urgent", ("RULE_X",))
        )
        sent = []

        async def send(reply):
            sent.append(reply)
            assert family.admit(0) is None

        for _ in range(2):
            await handle(front, b"CANARY", send, recorder.append, recorder.persist)
            assert not front.writes.failures and family.admit(0)
        assert len(sent) == 2 and not recorder.queue.ordered()
        with transaction(key) as tx:
            assert tx.execute(
                "SELECT tier,rule_ids,observed_version FROM family.safety_event"
            ).fetchall() == [("urgent", [recorder.bundles[1].rules["RULE_X"]], 0)]
            assert not safety.safety_unmoved(tx, sample.conversation, 0)
            assert safety.safety_unmoved(tx, sample.conversation, 1)
        restart = replace(writer(tmp_path, 2), bundles=recorder.bundles)
        value = await restart.history(key, sample.conversation)
        assert (value.mark, value.version, value.held) == ((1, 1), 1, "urgent")
        assert restart.gates.admit(key, uuid4(), 0).mark == (1, 1)

    asyncio.run(run())


def test_F03_AC36_outage_and_ordered_replay(tmp_path):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        key = sample.family
        family = recorder.gates.family(key)
        await recorder.history(key, sample.conversation)
        first = family.detect(
            "emergency",
            (),
            message=uuid4(),
            conversation=sample.conversation,
            triggers=(("X", "selected_child", "current"),),
        )
        second = family.detect(
            "concern", ("RULE_X",), message=uuid4(), conversation=sample.conversation
        )

        def unavailable(_):
            raise OSError("CANARY")

        offline = replace(recorder, transaction=unavailable)
        for hit in (second, first):
            await offline.append(hit)
            with pytest.raises(OSError):
                await offline.persist(hit)
        assert not family.admit(0)
        assert b"CANARY" not in recorder.queue.path.read_bytes()
        restart = replace(writer(tmp_path, 2), bundles=recorder.bundles)
        assert restart.gates.family(key).admit(0) is None
        await restart.recover()
        await restart.recover()
        assert not restart.queue.ordered()
        value = await restart.history(key, sample.conversation)
        assert (value.mark, value.held, value.version) == ((1, 2), "emergency", 2)
        assert restart.gates.admit(key, uuid4(), 0)
        with transaction(key) as tx:
            assert tx.execute("SELECT restored FROM family.safety_context").fetchone() == (True,)
            assert tx.execute(
                "SELECT affected_person,currency,unresolved FROM family.safety_trigger"
            ).fetchall() == [("child", "current", True)]
            assert tx.execute(
                "SELECT family_epoch FROM family.safety_event ORDER BY detected_at,family_epoch"
            ).fetchall() == [(1,), (2,)]

    asyncio.run(run())


@pytest.mark.parametrize("mode", ["off", "unknown", "foreign", "expired"])
def test_F03_AC36_history_only(tmp_path, mode):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        family = recorder.gates.family(sample.family)
        await recorder.history(sample.family, sample.conversation)
        snapshot = Snapshot(mode, None) if mode in ("off", "unknown") else Snapshot("on", 1)
        hit = family.detect(
            "urgent",
            ("RULE_X",),
            admitted=snapshot,
            message=uuid4(),
            conversation=home().conversation if mode == "foreign" else sample.conversation,
        )
        if mode == "expired":
            hit = replace(hit, evidence=replace(hit.evidence, created=hit.evidence.created - 121))
        await recorder.append(hit)
        await recorder.recover()
        with transaction(sample.family) as tx:
            assert tx.execute(
                "SELECT restoration,consent_snapshot FROM family.safety_event"
            ).fetchall() == [("history_only", snapshot.mode)]
            assert not tx.execute("SELECT 1 FROM family.safety_context").fetchall()
        assert family.admit(0)

    asyncio.run(run())


def test_F03_AC19_deletion_and_escalation(tmp_path):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        family = recorder.gates.family(sample.family)
        await recorder.history(sample.family, sample.conversation)
        message = uuid4()
        for tier in ("concern", "emergency"):
            hit = family.detect(
                tier, ("RULE_X",), message=message, conversation=sample.conversation
            )
            await recorder.append(hit)
        assert len(recorder.queue.ordered()) == 2
        with pytest.raises(RuntimeError, match="safety_replay_incomplete"):
            await recorder.recover()
        assert [e.tier for e in recorder.queue.ordered()] == ["emergency"]
        assert family.admit(0) is None
        with scoped(APP, sample.family) as db:
            sample.ledger(db)
        await recorder.recover()
        assert not recorder.queue.ordered()
        with transaction(sample.family) as tx:
            assert tx.execute("SELECT tier FROM family.safety_event").fetchall() == [("concern",)]
        with pytest.raises(ValueError):
            await recorder.history(sample.family, sample.conversation)

    asyncio.run(run())


def test_F03_AC19_same_retry_preserves_first_consent(tmp_path):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        family = recorder.gates.family(sample.family)
        await recorder.history(sample.family, sample.conversation)
        message = uuid4()
        first = family.detect("urgent", ("RULE_X",), message=message, admitted=Snapshot("off", 1))
        later = family.detect(
            "urgent", ("RULE_X",), message=message, conversation=sample.conversation
        )
        await recorder.append(first)
        await recorder.append(later)
        assert not family.admit(0)
        await recorder.persist(later)
        assert family.admit(0)
        with transaction(sample.family) as tx:
            assert tx.execute(
                "SELECT id,consent_snapshot,restoration FROM family.safety_event"
            ).fetchall() == [(first.event, "off", "history_only")]
        assert not recorder.queue.ordered()

    asyncio.run(run())


def test_F03_AC36_already_committed_and_failed_queue(tmp_path, monkeypatch):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        family = recorder.gates.family(sample.family)
        await recorder.history(sample.family, sample.conversation)
        hit = family.detect(
            "urgent", ("RULE_X",), message=uuid4(), conversation=sample.conversation
        )
        await recorder.append(hit)
        with transaction(sample.family) as tx:
            assert (
                safety.record(
                    tx,
                    recorder.queue.ordered()[0],
                    response="response_A",
                    rules=[recorder.bundles[1].rules["RULE_X"]],
                    replay=False,
                    within_lifetime=True,
                )
                == "recorded"
            )
        restart = replace(writer(tmp_path, 2), bundles=recorder.bundles)
        await restart.recover()
        assert not restart.queue.ordered()
        assert (await restart.history(sample.family, sample.conversation)).version == 1
        recorder = restart
        family = recorder.gates.family(sample.family)
        other = family.detect(
            "concern", ("RULE_X",), message=uuid4(), conversation=sample.conversation
        )

        def broken(*args):
            raise OSError("CANARY")

        monkeypatch.setattr(recorder.queue, "canonical", broken)
        monkeypatch.setattr(recorder.queue, "confirm", broken)
        with pytest.raises(OSError):
            await recorder.persist(other)
        assert family.admit(0)
        assert (await recorder.history(sample.family, sample.conversation)).version == 2

    asyncio.run(run())


def test_F03_S07_read_only_recorded_resolution(tmp_path):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        key = sample.family
        await recorder.history(key, sample.conversation)
        family = recorder.gates.family(key)
        hit = family.detect(
            "urgent",
            (),
            message=uuid4(),
            conversation=sample.conversation,
            triggers=(("X", "parent", "current"),),
        )
        await recorder.persist(hit)
        assert (await recorder.history(key, sample.conversation)).held == "urgent"
        with scoped(APP, key) as db:
            db.execute("UPDATE family.safety_context SET tier='routine', safety_state_version=2")
        assert (await recorder.history(key, sample.conversation)).held is None
        with scoped(APP, key) as db:
            sample.add(
                db,
                "safety_event",
                id=sample.resolution,
                conversation=sample.conversation,
                kind="resolution",
                detected_at=NOW,
                rule_ids=[],
                tier="routine",
                action="resolve",
                reason="resolved",
            )
            sample.add(
                db, "event_target", resolution_event=sample.resolution, concern_event=hit.event
            )
            db.execute(
                "UPDATE family.safety_trigger SET unresolved=false WHERE event=%s", (hit.event,)
            )
            db.execute("UPDATE family.safety_context SET safety_state_version=3")
        value = await recorder.history(key, sample.conversation)
        assert (value.held, value.version) == ("none", 3)
        port, turn, _ = build(tmp_path, model())
        port = replace(port, gates=recorder.gates)
        turn = replace(turn, family=key, held_tier=value.held)
        admitted = await port.admit(turn, 0)
        from app.llm.budget import ReplyBudget

        assert (await port.assess(turn, admitted, ReplyBudget(30))).consume(turn, admitted)

    asyncio.run(run())


def test_F03_AC36_retry_loop_and_failed_history(tmp_path):
    async def run():
        sample = home()
        recorder = writer(tmp_path)
        key = sample.family
        family = recorder.gates.family(key)
        hit = family.detect(
            "concern",
            ("RULE_X",),
            message=uuid4(),
            conversation=sample.conversation,
            admitted=Snapshot("on", 1),
        )
        await recorder.append(hit)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        attempts = 0

        @contextmanager
        def flaky(family_id):
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                raise OSError("CANARY")
            with transaction(family_id) as tx:
                yield tx
            loop.call_soon_threadsafe(stop.set)

        retry = replace(recorder, transaction=flaky)
        with pytest.raises(OSError):
            await retry.history(key, sample.conversation)
        assert not retry.gates.history_known(key)
        await asyncio.wait_for(retry.run(stop, interval_s=1), 10)
        assert attempts == 3 and not retry.queue.ordered()
        assert (await retry.history(key, sample.conversation)).held == "concern"
        assert retry.gates.admit(key, uuid4(), 0)

    asyncio.run(run())
