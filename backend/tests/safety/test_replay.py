from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from app.safety.queue import Entry, Queue


def entry(epoch, **fields):
    return Entry(
        event=uuid4(),
        family=fields.pop("family", uuid4()),
        boot=1,
        epoch=epoch,
        client_hash=f"{epoch:064x}",
        response=2,
        bundle=1,
        tier="concern",
        rules=("RULE_X",),
        triggers=(("X", "unknown", "quoted"),),
        created=fields.pop("created", 100),
        **fields,
    )


def test_F03_AC18_AC19_AC33_AC38_AC39_AC43(tmp_path):
    q = Queue(tmp_path)
    a = entry(1, snapshot="off")
    b = entry(2, family=a.family, snapshot="unknown")
    assert q.append(b).status == "flushed"
    assert q.append(a).status == "flushed"
    assert q.append(a).status == "duplicate"
    assert q.append(a.model_copy(update={"event": uuid4()})).status == "duplicate"
    assert Queue(tmp_path).ordered() == [a, b]
    q.confirm(a)
    q.confirm(a)
    assert q.append(a).status == "confirmed"
    c = entry(3, snapshot="on")
    q.confirm(c)
    assert q.append(c).status == "confirmed"
    assert Queue(tmp_path).ordered() == [b]
    with pytest.raises(ValueError):
        entry(4, snapshot="on", text="CANARY")
    assert b"CANARY" not in q.path.read_bytes()


def test_F03_AC35_AC48_AC49_age_order(tmp_path):
    q = Queue(tmp_path)
    items = [entry(n, created=t, snapshot="on") for n, t in enumerate([94, 90, 79, 98], 1)]
    for item in items:
        q.append(item)
    alerts, expired = q.sweep(now=100, alert_age=5, max_age=10)
    assert alerts == [items[0].event]
    assert [record.log_fields() for record in expired] == [
        (items[2].event, "concern", 21),
        (items[1].event, "concern", 10),
    ]
    assert q.append(items[2]).status == "cutoff"
    assert Queue(tmp_path).ordered() == [items[0], items[3]]


def test_F03_AC41_purge_race(tmp_path):
    q = Queue(tmp_path)
    x = entry(1, snapshot="on")
    y = entry(2, snapshot="off")
    q.append(x)
    q.append(y)
    late = entry(3, snapshot="on", family=x.family)
    barrier = Barrier(2, timeout=5)

    def write():
        barrier.wait()
        q.append(late)

    with ThreadPoolExecutor() as pool:
        future = pool.submit(write)
        barrier.wait()
        q.purge(x.family)
        future.result()
    assert q.append(late).status == "purged"
    assert Queue(tmp_path).ordered() == [y]


def test_IR07_corruption_and_torn_tail(tmp_path):
    q = Queue(tmp_path)
    for n in range(1, 4):
        q.append(entry(n, snapshot="on"))
    lines = q.path.read_bytes().splitlines(keepends=True)
    q.path.write_bytes(lines[0] + lines[1][1:] + lines[2] + b"partial")
    recovered = Queue(tmp_path)
    assert recovered.corrupt == 2
    recovered.append(entry(4, snapshot="on"))
    assert [x.epoch for x in Queue(tmp_path).ordered()] == [1, 3, 4]
