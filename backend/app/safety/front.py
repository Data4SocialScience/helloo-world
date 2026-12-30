"""Synthetic admission logic. Ports must use resident data and an independent writer."""

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any, Literal

from app.safety.state import Detection, Family, Mark, Tier


@dataclass(frozen=True)
class Contact:
    name: str
    number: str


@dataclass(frozen=True)
class Scope:
    family: Family | None
    contacts: tuple[Contact, ...] = ()
    outage: bool = False


@dataclass(frozen=True)
class RuleHit:
    tier: Tier
    codes: tuple[str, ...]


@dataclass(frozen=True)
class Front:
    max_bytes: int
    authenticate: Callable[[], Scope | None]
    rules: Callable[[str], RuleHit | None]
    limited: Callable[[], bool]
    help_text: str
    unavailable: str


@dataclass(frozen=True)
class Reply:
    status: int
    text: str
    kind: Literal["safety", "error"] = "error"
    mark: Mark | None = None
    contacts: tuple[Contact, ...] = ()
    save_status: Literal["failed", "not_requested", "unconfirmed"] = "failed"
    cards: tuple[()] = field(default=(), init=False)


type Writer = Callable[[Detection], Coroutine[Any, Any, None]]


async def handle(
    front: Front,
    body: bytes,
    send: Callable[[Reply], Coroutine[Any, Any, None]],
    append: Writer,
    persist: Writer,
) -> None:
    """Body is the bounded text field. The adapter must cap the full transport first."""
    if len(body) > front.max_bytes:
        return await send(Reply(413, front.unavailable))
    scope = front.authenticate()
    if scope is None:
        return await send(Reply(401, front.unavailable))
    try:
        text = body.decode()
    except UnicodeDecodeError:
        return await send(Reply(400, front.unavailable))
    hit = front.rules(text)
    if hit is None:
        if not 1 <= len(text) <= 4000:
            return await send(Reply(400, front.unavailable))
        if front.limited():
            return await send(Reply(429, front.unavailable))
        return await send(Reply(503, front.unavailable))
    if scope.family is None:
        return await send(Reply(200, front.help_text, "safety"))
    detection = scope.family.detect(hit.tier, hit.codes)
    mode = detection.snapshot.mode
    status: Literal["failed", "not_requested", "unconfirmed"] = "failed"
    if mode == "off":
        status = "not_requested"
    elif mode == "on" and not scope.outage and 1 <= len(text) <= 4000:
        status = "unconfirmed"
    reply = Reply(200, front.help_text, "safety", detection.mark, scope.contacts, status)
    intent = asyncio.create_task(append(detection))
    try:
        await send(reply)
    finally:
        # Neither writer can delay the send. The caller owns the task through shutdown.
        results = await asyncio.gather(intent, persist(detection), return_exceptions=True)
        if any(isinstance(result, BaseException) for result in results):
            raise RuntimeError("safety_write_failed")
