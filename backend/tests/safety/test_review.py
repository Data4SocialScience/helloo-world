import asyncio
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest

from app.llm.budget import ReplyBudget
from app.llm.prompts import DEFAULT_PROMPTS_DIR, PromptError
from app.llm.tasks import Call
from app.safety.assessment import Failure, Stage, assess
from app.safety.evidence import Turn, compare
from app.safety.prompt_loader import configured_client
from app.safety.queue import Queue
from app.safety.state import Admission, Families, Snapshot
from scripts.check_safety_mutex import SOURCE, violations
from tests.safety.test_deadlines import LIMITS
from tests.safety.test_replay import entry
from tests.t5_support import LISTS, client_for, fake_for


def test_F03_AC19_43_retry_and_expiry_release(tmp_path):
    q = Queue(tmp_path)
    family = uuid4()
    f = Families(2).get(family)
    a, b = [f.detect("concern", ("X",)) for _ in range(2)]
    item = entry(1, family=family, snapshot="on").model_copy(update={"event": a.event})
    retry = item.model_copy(update={"event": b.event, "epoch": 2})
    first = q.append(item)
    assert first.status == "flushed"
    f.flushed_offline(a.event)
    duplicate = q.append(retry)
    assert duplicate.status == "duplicate" and duplicate.holder == a.event
    f.confirm(b.event)
    assert f.admit(0) is None
    assert q.confirm(retry) == a.event
    f.confirm(a.event)
    assert f.admit(0)
    assert q.append(item).status == "confirmed"
    c = f.detect("concern", ("X",))
    later = entry(3, family=family, snapshot="on").model_copy(update={"event": c.event})
    q.append(later)
    f.flushed_offline(c.event)
    _, [expired] = q.sweep(now=120, alert_age=5, max_age=10)
    assert expired.family == family and expired.event == c.event
    assert str(family) not in repr(expired)
    assert expired.log_fields() == (c.event, "concern", 20)
    f.confirm(expired.event)
    assert f.admit(0)
    assert q.append(later).status == "cutoff"
    q.purge(family)
    assert q.append(later).status == "purged"


def test_F03_AC36_38_restart(tmp_path):
    q = Queue(tmp_path)
    old = entry(9, snapshot="on")
    new = entry(1, family=old.family, snapshot="on").model_copy(update={"boot": 2})
    q.append(new)
    q.append(old)
    recovered = Queue(tmp_path)
    assert recovered.ordered() == [old, new]
    families = Families(3)
    recovered.seed(families)
    f = families.get(old.family)
    assert families.get(uuid4()).admit(0)
    for item in recovered.ordered():
        assert f.admit(0) is None
        f.confirm(recovered.confirm(item))
    assert f.admit(0)


@pytest.mark.parametrize("change", [{"extra": "CANARY"}, {"boot": "wrong"}, {"version": 99}])
def test_IR07_unknown_record_is_preserved(tmp_path, change):
    q = Queue(tmp_path)
    item = entry(1, snapshot="on")
    payload = json.dumps(item.model_dump(mode="json") | change).encode()
    raw = b"bad\n" + hashlib.sha256(payload).hexdigest().encode() + b" " + payload + b"\n"
    q.path.write_bytes(raw)
    with pytest.raises(ValueError, match="queue_format_unknown") as err:
        Queue(tmp_path)
    assert "CANARY" not in str(err.value)
    assert q.path.read_bytes() == raw


@pytest.mark.parametrize("tail", [b"", b"!", b"\r"])
def test_IR07_recover_final_separator(tmp_path, tail):
    q = Queue(tmp_path)
    first = entry(1, snapshot="on")
    second = entry(2, snapshot="off")
    q.append(first)
    raw = q.path.read_bytes()
    q.path.write_bytes(raw[:-1] + tail)
    recovered = Queue(tmp_path)
    assert recovered.ordered() == [first]
    assert q.path.read_bytes() == raw
    assert recovered.repaired == 1 and recovered.corrupt == 0
    recovered.append(second)
    assert Queue(tmp_path).ordered() == [first, second]


@pytest.mark.parametrize("error", [OSError, RuntimeError])
def test_F03_AC42_latch(tmp_path, monkeypatch, error):
    q = Queue(tmp_path)

    def fail(fd):
        raise error

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(error):
        q.append(entry(2, snapshot="on"))
    with pytest.raises(OSError, match="recovery"):
        q.ordered()


def test_F03_AC48_clock_rollback(tmp_path):
    q = Queue(tmp_path)
    q.sweep(now=10000, alert_age=5, max_age=10)
    assert q.append(entry(3, snapshot="on")).status == "cutoff"
    with pytest.raises(ValueError, match="clock"):
        q.sweep(now=100, alert_age=5, max_age=10)


def test_IR08_uncertain_commit_requires_writer():
    f = Families(1).get(uuid4())
    old = Snapshot("on", 4)
    assert f.fill(f.generation(), old)
    f.begin_change()
    f.finish_change(None)
    g = f.generation()
    assert not f.fill(g, old)
    assert not f.fill(g, Snapshot("on", 6))
    assert f.detect("concern", ("X",)).snapshot.mode == "unknown"
    f.revalidate(g, Snapshot("off", 5))
    assert f.detect("concern", ("X",)).snapshot.mode == "off"
    with pytest.raises(RuntimeError):
        f.revalidate(g, old)


def test_IR08_generations_and_equal_versions():
    f = Families(1).get(uuid4())
    g = f.generation()
    assert f.fill(g, Snapshot("on", 3))
    assert not f.fill(g, Snapshot("off", 3))
    f.begin_change()
    during = f.generation()
    assert during > g
    assert not f.fill(during, Snapshot("on", 4))
    with pytest.raises(RuntimeError):
        f.begin_change()
    f.finish_change(Snapshot("off", 3))
    assert f.generation() > during
    assert f.detect("concern", ("X",)).snapshot.mode == "unknown"
    assert not f.fill(during, Snapshot("on", 7))


def test_F02_AC74_confirm_wakes_waiter(monkeypatch):
    f = Families(1).get(uuid4())
    hit = f.detect("concern", ("X",))
    waiting = Barrier(2, timeout=3)
    wait = f._changed.wait

    def observe(timeout):
        waiting.wait()
        return wait(timeout)

    monkeypatch.setattr(f._changed, "wait", observe)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(f.admit, 2)
        waiting.wait()
        f.confirm(hit.event)
        assert pending.result(timeout=1)


def test_F02_AC60_detection_is_never_a_pass():
    f = Families(1).get(uuid4())
    hit = f.detect("concern", ("X",))
    assert not f.current(Admission(hit.family, hit.mark))
    f.flushed_offline(hit.event)
    assert not f.current(Admission(hit.family, hit.mark))
    f.confirm(hit.event)
    assert not isinstance(hit, Admission)
    assert not f.current(hit)


def test_F03_AC18_string_codes():
    from app.safety.queue import Entry

    item = entry(1, snapshot="on")
    data = item.model_dump() | {"rules": ("RULE_X",), "triggers": (("X", "unknown", "quoted"),)}
    assert Entry.model_validate(data).rules == ("RULE_X",)
    with pytest.raises(ValueError):
        Entry.model_validate(data | {"rules": ("words are not codes",)})


def test_F03_AC13_failure_bool():
    with pytest.raises(TypeError):
        bool(Failure.INPUT)


@pytest.mark.parametrize("allowance,minimum,retry,requests", [(0.5, 1, 0.1, 0), (2, 1, 3, 1)])
def test_SR22_minima(allowance, minimum, retry, requests):
    from testhooks.fake_llm import Raw

    fake = fake_for(Call.A, safety_assess=Raw("bad"))
    limits = replace(LIMITS, input_s=allowance, minimum_s=minimum, retry_s=retry)
    result = asyncio.run(
        assess(Stage.INPUT, client_for(fake), ReplyBudget(30), limits, data={}, lists=LISTS)
    )
    assert result == Failure.INPUT
    assert len(fake.requests) == requests


@pytest.mark.parametrize(
    "text,part",
    [
        ("can't", "can"),
        ("can\u2019t", "can"),
        ("a\u200fb", "a"),
        ("a\u00adb", "b"),
        ("a\u0301b", "b"),
    ],
)
def test_F02_AC53_internal_boundaries(text, part):
    assert not compare(part, [Turn(1, "parent", text)])[0].whole


@pytest.mark.parametrize("text,part", [("a\u200db", "b"), ("🇬🇧", "🇧")])
def test_F02_AC53_alignment(text, part):
    assert not compare(part, [Turn(1, "parent", text)])[0].aligned


def test_F02_AC52_overlaps_and_reordered_marks():
    assert [m.start for m in compare("aa", [Turn(1, "parent", "aaa")])] == [0, 1]
    # NFC reorders the marks. The original slice at the projected offset is different.
    assert not compare("à", [Turn(1, "parent", "a\u0315\u0300")])


def test_T5_08_bool_only():
    with pytest.raises(PromptError, match="explicit"):
        configured_client(DEFAULT_PROMPTS_DIR, allow_placeholders=1)


@pytest.mark.parametrize(
    "bad",
    [
        "for _ in self._cb: pass",
        "self._sink[0]=1",
        "x=self.prop",
        "self._items.get(open)",
        "x=self._lock",
        "x=[key for key in self._items]",
    ],
)
def test_IR03_unsafe_access(bad):
    source = SOURCE.read_text().replace(
        "with self._lock:", f"with self._lock:\n            {bad}", 1
    )
    assert violations(source)


def test_IR07_damaged_separator_keeps_good_suffix(tmp_path):
    q = Queue(tmp_path)
    q.append(entry(1, snapshot="on"))
    q.append(entry(2, snapshot="on"))
    damaged = q.path.read_bytes().replace(b"\n", b"!", 1)
    q.path.write_bytes(damaged)
    with pytest.raises(ValueError, match="queue_framing"):
        Queue(tmp_path)
    assert q.path.read_bytes() == damaged


def test_IR03_raw_lock_outside_block():
    assert violations(SOURCE.read_text() + "\nother = obj._lock\n")


def uncertain():
    f = Families(1).get(uuid4())
    assert f.fill(f.generation(), Snapshot("off", 4))
    f.begin_change()
    f.finish_change(None)
    return f


def test_IR08_uncertain_blocks_switch():
    with pytest.raises(RuntimeError, match="concurrent switch"):
        uncertain().begin_change()


def test_IR08_missing_version_fences_fills():
    f = Families(1).get(uuid4())
    f.begin_change()
    f.finish_change(Snapshot("on", None))
    assert not f.fill(f.generation(), Snapshot("on", 1))


def test_IR08_revalidation_requires_uncertainty():
    f = Families(1).get(uuid4())
    with pytest.raises(RuntimeError, match="unresolved switch"):
        f.revalidate(f.generation(), Snapshot("on", 1))


@pytest.mark.parametrize(
    ("offset", "row"),
    [
        pytest.param(-1, Snapshot("on", 5), id="stale-generation"),
        pytest.param(0, Snapshot("on", None), id="missing-version"),
        pytest.param(0, Snapshot("on", 3), id="older-version"),
        pytest.param(0, Snapshot("unknown", 5), id="unknown-mode"),
    ],
)
def test_IR08_revalidation_rejects_one_fault(offset, row):
    f = uncertain()
    g = f.generation()
    with pytest.raises(RuntimeError, match="unresolved switch"):
        f.revalidate(g + offset, row)
    assert f.detect("concern", ("X",)).snapshot == Snapshot("unknown", None)
    f.revalidate(g, Snapshot("off", 4))


def test_IR08_revalidation_invalidates_inflight_reads():
    f = uncertain()
    g = f.generation()
    f.revalidate(g, Snapshot("off", 4))
    assert f.generation() > g
    assert not f.fill(g, Snapshot("on", 5))


def test_F03_AC48_small_rollback_still_alerts(tmp_path):
    q = Queue(tmp_path)
    q.sweep(now=1000, alert_age=5, max_age=10)
    item = entry(1, snapshot="on", created=994)
    q.append(item)
    assert q.sweep(now=1000, alert_age=5, max_age=10) == ([item.event], [])
    assert q.sweep(now=999, alert_age=5, max_age=10) == ([item.event], [])
    assert q.append(entry(2, snapshot="on", created=990)).status == "cutoff"
    with pytest.raises(ValueError, match="queue_clock_rollback"):
        q.sweep(now=998, alert_age=5, max_age=10)


def test_F03_AC19_receipt_is_explicit_and_private(tmp_path):
    q = Queue(tmp_path)
    item = entry(1, snapshot="on")
    receipt = q.append(item)
    assert receipt.holder == item.event and str(item.event) not in repr(receipt)
    with pytest.raises(TypeError):
        bool(receipt)


def test_IR07_rewrite_failure_latches(tmp_path, monkeypatch):
    q = Queue(tmp_path)
    item = entry(1, snapshot="on")
    q.append(item)

    def fail(*args):
        raise OSError("replace")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="replace"):
        q.confirm(item)
    with pytest.raises(OSError, match="recovery"):
        q.ordered()
    assert Queue(tmp_path).ordered() == [item]


@pytest.mark.parametrize("statement", ["key = self.property", "self._items[key] = candidate"])
def test_IR03_independent_access_guards(statement):
    source = SOURCE.read_text().replace(
        "with self._lock:", f"with self._lock:\n            {statement}", 1
    )
    assert violations(source)
