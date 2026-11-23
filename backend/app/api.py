"""The FastAPI application. T1: `GET /health` only (api/openapi.yaml)."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import FastAPI, Response
from pydantic import BaseModel, ConfigDict
from starlette.types import ASGIApp, Receive, Scope, Send


class Health(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok"]


class InFlight:
    """Counts requests being handled, and requests cancelled before they
    finished, so the entry point knows whether a drain completed (IR-07).

    uvicorn cancels requests still running when the graceful-shutdown limit
    (P_DRAIN_TIMEOUT_S) is reached; the count then falls to zero anyway, so a
    cancellation is recorded separately. Any cancellation counts: treating a
    drain as incomplete when unsure only costs an `unclean_restart` log.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.count = 0
        self.cancelled = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        self.count += 1
        try:
            await self.app(scope, receive, send)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.count -= 1


def create_app() -> FastAPI:
    # No documentation or schema routes: the contract lists /health only.
    app = FastAPI(
        title="Parvarish API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/health", response_model=Health, operation_id="getHealth")
    def get_health(response: Response) -> Health:
        response.headers["Cache-Control"] = "no-store"
        return Health(status="ok")

    return app
