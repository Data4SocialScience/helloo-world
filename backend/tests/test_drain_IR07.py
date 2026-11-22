"""IR-07 drain, in process: when the clean-shutdown marker may be written.

The process-level tests (SIGTERM, the marker on the volume) are in
tests/test_queue_volume.py and need Linux. These run everywhere: they drive
the same server the process uses (app.server.build_server) with a synthetic
ASGI app, because the contract allows no route that could be held open
(api/openapi.yaml lists /health only).
"""

from __future__ import annotations

import asyncio
import signal
import socket
from typing import Any

import pytest
from starlette.types import Receive, Scope, Send

from app.api import InFlight
from app.server import DrainingServer, build_server, drain_completed


async def _lifespan(receive: Receive, send: Send) -> None:
    while True:
        message = await receive()
        if message["type"] == "lifespan.startup":
            await send({"type": "lifespan.startup.complete"})
        elif message["type"] == "lifespan.shutdown":
            await send({"type": "lifespan.shutdown.complete"})
            return


class SyntheticApp:
    """Answers 200 at once, or holds every request until released."""

    def __init__(self, hold: bool) -> None:
        self.hold = hold
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await _lifespan(receive, send)
            return
        self.entered.set()
        if self.hold:
            await self.release.wait()  # never set: held past the drain timeout
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})


async def _serve_one_request(hold: bool) -> tuple[DrainingServer, InFlight]:
    inner = SyntheticApp(hold)
    app = InFlight(inner)
    started = asyncio.Event()
    server = build_server(app, host="127.0.0.1", port=0, drain_timeout_s=1, on_started=started.set)
    serving = asyncio.create_task(server.serve())
    await started.wait()
    port = server.servers[0].sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"GET /synthetic HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n")
    await writer.drain()
    await inner.entered.wait()
    if not hold:
        await reader.read()  # the full response, then the server closes
    server.should_exit = True  # what the SIGTERM handler does
    await serving
    writer.close()
    return server, app


def test_IR07_drain_with_no_request_in_flight_is_clean() -> None:
    server, app = asyncio.run(_serve_one_request(hold=False))
    assert app.count == 0
    assert app.cancelled == 0
    assert drain_completed(server.started, server.force_exit, app) is True


def test_IR07_drain_that_hits_the_timeout_is_not_clean() -> None:
    """A request held past P_DRAIN_TIMEOUT_S is cancelled by uvicorn: no marker."""
    server, app = asyncio.run(_serve_one_request(hold=True))
    assert app.count == 0, "the cancelled request is no longer counted"
    assert app.cancelled == 1, "but its cancellation is recorded"
    assert drain_completed(server.started, server.force_exit, app) is False


def test_IR07_in_flight_records_a_cancelled_request_and_re_raises() -> None:
    async def run() -> InFlight:
        inner = SyntheticApp(hold=True)
        app = InFlight(inner)
        scope: dict[str, Any] = {"type": "http"}

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b""}

        async def send(message: Any) -> None:
            return None

        task = asyncio.create_task(app(scope, receive, send))
        await inner.entered.wait()
        assert app.count == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return app

    app = asyncio.run(run())
    assert (app.count, app.cancelled) == (0, 1)


@pytest.mark.parametrize(
    ("started", "force_exit", "count", "cancelled", "clean"),
    [
        (True, False, 0, 0, True),
        (False, False, 0, 0, False),  # never served
        (True, True, 0, 0, False),  # forced exit skips the drain
        (True, False, 1, 0, False),  # still in flight
        (True, False, 0, 1, False),  # cancelled at the drain timeout
    ],
)
def test_IR07_clean_drain_decision(
    started: bool, force_exit: bool, count: int, cancelled: int, clean: bool
) -> None:
    app = InFlight(SyntheticApp(hold=False))
    app.count = count
    app.cancelled = cancelled
    assert drain_completed(started, force_exit, app) is clean


def test_IR07_captured_signal_is_not_raised_again_after_the_drain() -> None:
    """uvicorn re-raises the captured signal after its drain, which kills the
    process before the marker is written. The server must return normally.

    SIGINT stands in for SIGTERM so the check also runs on Windows: re-raising
    it would surface here as KeyboardInterrupt.
    """
    server = build_server(
        InFlight(SyntheticApp(hold=False)),
        host="127.0.0.1",
        port=0,
        drain_timeout_s=1,
        on_started=lambda: None,
    )
    before = signal.getsignal(signal.SIGTERM)
    try:
        with server.capture_signals():
            assert signal.getsignal(signal.SIGTERM) == server.handle_exit
            assert signal.getsignal(signal.SIGINT) == server.handle_exit
            server.handle_exit(signal.SIGINT, None)
    except KeyboardInterrupt:
        pytest.fail("the captured signal was raised again after the drain")
    assert server.should_exit
    assert signal.getsignal(signal.SIGTERM) == before


def test_startup_is_not_reported_when_the_port_cannot_be_bound() -> None:
    """startup_complete is logged only after the port is bound (on_started)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        calls: list[str] = []
        server = build_server(
            InFlight(SyntheticApp(hold=False)),
            host="127.0.0.1",
            port=port,
            drain_timeout_s=1,
            on_started=lambda: calls.append("started"),
        )
        with pytest.raises(SystemExit):
            server.run()
    assert calls == []
    assert server.started is False
