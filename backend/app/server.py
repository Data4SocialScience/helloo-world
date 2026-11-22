"""Serving and draining (IR-07).

uvicorn handles SIGTERM by draining, then, as it leaves `capture_signals`,
sends the signal to the process again, which ends it inside `run()` before the
entry point can write the clean-shutdown marker. `DrainingServer` installs the
same handlers but does not raise the signal again, so `run()` returns after
the drain and the entry point decides, from `drain_completed`, whether to
write the marker.

It also reports start-up only once the port is bound: uvicorn exits with
`SystemExit` from `startup()` when it cannot bind, before `on_started` runs.
"""

from __future__ import annotations

import contextlib
import signal
import socket
import threading
from collections.abc import Callable, Generator

import uvicorn
from starlette.types import ASGIApp
from uvicorn.server import HANDLED_SIGNALS

from app.api import InFlight


class DrainingServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, on_started: Callable[[], None]) -> None:
        super().__init__(config)
        self._on_started = on_started

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            self._on_started()

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        # As uvicorn.Server.capture_signals, without raising the captured
        # signals again afterwards.
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        original = {sig: signal.signal(sig, self.handle_exit) for sig in HANDLED_SIGNALS}
        try:
            yield
        finally:
            for sig, handler in original.items():
                signal.signal(sig, handler)


def build_server(
    app: ASGIApp,
    *,
    host: str,
    port: int,
    drain_timeout_s: int,
    on_started: Callable[[], None],
) -> DrainingServer:
    return DrainingServer(
        uvicorn.Config(
            app,
            host=host,
            port=port,
            timeout_graceful_shutdown=drain_timeout_s,
            # Library logs go through app.core.log.route_library_logs (SR-21).
            log_config=None,
            access_log=False,
            server_header=False,
            date_header=False,
        ),
        on_started,
    )


def drain_completed(started: bool, force_exit: bool, app: InFlight) -> bool:
    """The clean-shutdown marker may be written only if the server served,
    the drain was not forced, no request is still in flight, and no request
    was cancelled at the drain timeout."""
    return started and not force_exit and app.count == 0 and app.cancelled == 0
