from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from app.safety.state import Families, Snapshot


def family():
    return Families(7).get(uuid4())


def test_F02_AC60_AC61_F03_AC29_gate_interleaving():
    registry = Families(3)
    key = uuid4()
    a, b = registry.get(key), registry.get(uuid4())
    first = a.admit(0)
    assert a.current(first)
    barrier = Barrier(2, timeout=5)

    def later():
        barrier.wait()
        hit = registry.get(key).detect("urgent", ("X1",))
        barrier.wait()
        return hit

    with ThreadPoolExecutor() as pool:
        task = pool.submit(later)
        barrier.wait()
        barrier.wait()
        assert not a.current(first)
        assert first.mark < task.result().mark
        assert a.admit(0) is None
        assert b.current(b.admit(0))
        assert not b.current(first)


def test_F03_AC38_AC43_F02_AC74_pending_and_reverse_commit():
    a = family()
    start = Barrier(3, timeout=5)

    def detect():
        start.wait()
        return a.detect("emergency", ("X3",))

    with ThreadPoolExecutor(2) as pool:
        tasks = [pool.submit(detect) for _ in range(2)]
        start.wait()
        x, y = sorted((t.result() for t in tasks), key=lambda h: h.mark)
        assert x.mark == (7, 1) and y.mark == (7, 2)
        assert x.event != y.event
        a.confirm(y.event)
        a.flushed_offline(y.event)
        assert a.admit(0) is None
        a.flushed_offline(x.event)
        assert a.admit(0) is None
        a.confirm(x.event)
        assert a.admit(0).mark == y.mark
        z = a.detect("concern", ("X2",))
        assert a.last_urgent() == 2
        assert a.admit(0.001) is None
        wait = pool.submit(a.admit, 5)
        a.confirm(z.event)
        assert wait.result().mark == (7, 3)


def test_IR08_F02_AC75_AC76_AC77_late_fill():
    a = family()
    missing = a.detect("concern", ("X1",))
    old = a.generation()
    assert a.fill(old, Snapshot("on", 2))
    before = a.detect("urgent", ("X2",))
    a.begin_change()
    changing = a.detect("urgent", ("X3",))
    late = a.generation()
    assert not a.fill(old, Snapshot("on", 2))
    a.finish_change(Snapshot("off", 3))
    assert not a.fill(late, Snapshot("on", 2))
    assert not a.fill(a.generation(), Snapshot("on", 2))
    after = a.detect("urgent", ("X4",))
    a.begin_change()
    a.finish_change(Snapshot("on", 4))
    assert missing.snapshot == changing.snapshot == Snapshot("unknown", None)
    assert before.snapshot == Snapshot("on", 2)
    assert after.snapshot == Snapshot("off", 3)
    a.begin_change()
    a.finish_change(None)
    assert a.detect("urgent", ("X1",)).snapshot.mode == "unknown"
    assert a.detect("concern", ("X5",), admitted=before.snapshot).snapshot == before.snapshot


def test_F02_AC74_IR08_wait_rechecks_and_stale_read(monkeypatch):
    a = family()
    first = a.detect("urgent", ("X9",))
    read = Barrier(2, timeout=5)
    resume = Barrier(2, timeout=5)

    def delayed():
        generation = a.generation()
        read.wait()
        resume.wait()
        return a.fill(generation, Snapshot("on", 1))

    # Observe actual entry into wait. A second detection must still block.
    waiting = Barrier(2, timeout=5)
    original = a._changed.wait

    def observe(timeout):
        waiting.wait()
        return original(timeout)

    monkeypatch.setattr(a._changed, "wait", observe)
    with ThreadPoolExecutor(2) as pool:
        stale = pool.submit(delayed)
        read.wait()
        pending = pool.submit(a.admit, 5)
        waiting.wait()
        a.begin_change()
        second = a.detect("concern", ("X3",))
        a.finish_change(Snapshot("off", 2))
        a.confirm(first.event)
        a.flushed_offline(second.event)
        resume.wait()
        assert pending.result() is None
        assert not stale.result()
        assert second.snapshot.mode == "unknown"
        assert a.detect("concern", ("X1",)).snapshot.mode == "off"
