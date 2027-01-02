"""The FastAPI application (api/openapi.yaml): liveness, and the routes of
`app.routes`."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import FastAPI, Response
from pydantic import BaseModel, ConfigDict
from starlette.types import ASGIApp, Receive, Scope, Send

from app.content_admin.routes import register as register_staff_operations
from app.content_admin.session import add_staff_routes
from app.profile_routes import add_routes as add_profile_routes
from app.routes import add_routes
from app.services import Services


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


def create_app(services: Services | None = None) -> FastAPI:
    """With no services, every route exists and the protected ones answer 503."""
    # No documentation or schema routes: the contract lists none.
    app = FastAPI(
        title="Parvarish API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.services = services

    # On the event loop, not in the worker thread pool, where requests can
    # wait on Supabase's keys: the host's health check always answers.
    @app.get("/api/health", response_model=Health, operation_id="getHealth")
    async def get_health(response: Response) -> Health:
        response.headers["Cache-Control"] = "no-store"
        return Health(status="ok")

    add_routes(app)
    add_profile_routes(app)
    add_staff_routes(app)
    register_staff_operations(app)
    return app
