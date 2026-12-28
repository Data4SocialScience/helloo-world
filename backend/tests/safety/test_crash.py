import multiprocessing
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import pytest

from app.safety.queue import Queue
from tests.safety.test_replay import entry


def child(root, stage, ready):
    q = Queue(root)

    def stop(*args):
        ready.set()
        Event().wait()

    if stage == "rewrite":
        os.replace = stop
        q.purge(q.ordered()[0].family)
    if stage == "before":
        # Pause inside append before the buffer is flushed to the OS.
        original = Path.open

        @contextmanager
        def pause(path, mode):
            with original(path, mode) as stream:
                yield Buffered(stream)

        class Buffered:
            def __init__(self, stream):
                self.write = stream.write

            def flush(self):
                stop()

        Path.open = pause
    q.append(entry(2, snapshot="on"))
    stop()


@pytest.mark.parametrize("stage", ["before", "after", "rewrite"])
def test_F03_AC36_AC37_IR07_kill(tmp_path, stage):
    q = Queue(tmp_path)
    first = entry(1, snapshot="on")
    q.append(first)
    ctx = multiprocessing.get_context("spawn")
    ready = ctx.Event()
    process = ctx.Process(target=child, args=(tmp_path, stage, ready))
    process.start()
    try:
        assert ready.wait(15)
    finally:
        process.kill()
        process.join(10)
    assert process.exitcode
    recovered = Queue(tmp_path)
    assert recovered.ordered()[0] == first
    assert len(recovered.ordered()) == (2 if stage == "after" else 1)
    assert list(tmp_path.iterdir()) == [q.path]


def test_F03_AC42_flush_failure(tmp_path, monkeypatch):
    q = Queue(tmp_path)

    def fail(fd):
        raise OSError

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError):
        q.append(entry(1, snapshot="on"))
