"""Synthetic admission logic. Ports must use resident data and an independent writer."""

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Literal
from uuid import UUID

from app.core.log import log_event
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
    message: UUID | None = None
    conversation: UUID | None = None
    observed: int | None = None


@dataclass(frozen=True)
class RuleHit:
    tier: Tier
    codes: tuple[str, ...]


class Writes:
    """One registry per service. Stop admissions before draining on shutdown."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[None]] = set()
        self.failures = 0

    def start(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task.cancelled() or task.exception() is not None:
            self.failures += 1
            log_event("safety_write_failed", "error")

    async def drain(self) -> None:
        while self._tasks:
            await asyncio.wait(self._tasks)


@dataclass(frozen=True)
class Front:
    max_bytes: int
    authenticate: Callable[[], Scope | None]
    rules: Callable[[str], RuleHit | None]
    limited: Callable[[], bool]
    help_text: str
    unavailable: str
    writes: Writes
    send_timeout: float

    def __post_init__(self) -> None:
        if not isfinite(self.send_timeout) or self.send_timeout <= 0:
            raise ValueError("invalid send limit")


@dataclass(frozen=True)
class Reply:
    status: int
    text: str
    kind: Literal["safety", "error"] = "error"
    mark: Mark | None = None
    contacts: tuple[Contact, ...] = ()
    save_status: Literal["failed", "not_requested", "unconfirmed", "saved"] = "failed"
    cards: tuple[()] = field(default=(), init=False)


type Writer = Callable[[Detection], Coroutine[Any, Any, None]]


@dataclass(frozen=True)
class Passed:
    family: Family
    text: str = field(repr=False)
    outage: bool = False


@dataclass(frozen=True)
class Matched:
    scope: Scope
    hit: RuleHit
    valid: bool


def check(front: Front, body: bytes) -> Passed | Matched | Reply:
    """Only a valid, authenticated and scoped miss continues to Talk."""
    if len(body) > front.max_bytes:
        return Reply(413, front.unavailable)
    try:
        scope = front.authenticate()
    except Exception:  # noqa: BLE001 — port errors must never echo submitted values
        log_event("safety_auth_failed", "error")
        return Reply(503, front.unavailable)
    if scope is None:
        return Reply(401, front.unavailable)
    text = body.decode(errors="replace")
    try:
        hit = front.rules(text)
        valid = text.encode() == body and "\x00" not in text and 1 <= len(text) <= 4000
    except Exception:  # noqa: BLE001 — port errors must never echo submitted values
        log_event("safety_rules_failed", "error")
        return Reply(503, front.unavailable)
    try:
        limited = hit is None and valid and front.limited()
    except Exception:  # noqa: BLE001 — port errors must never echo submitted values
        log_event("safety_limit_failed", "error")
        return Reply(503, front.unavailable)
    if hit is None:
        if not valid:
            return Reply(400, front.unavailable)
        if limited:
            return Reply(429, front.unavailable)
        if scope.family is None:
            return Reply(503, front.unavailable)
        return Passed(scope.family, text, scope.outage)
    if scope.family is None:
        return Reply(200, front.help_text, "safety")
    return Matched(scope, hit, valid)


async def handle(
    front: Front,
    body: bytes,
    send: Callable[[Reply], Coroutine[Any, Any, None]],
    append: Writer,
    persist: Writer,
) -> Passed | None:
    """Return a pass to the caller or send a terminal reply."""

    async def deliver(reply: Reply) -> None:
        async with asyncio.timeout(front.send_timeout):
            await send(reply)

    outcome = check(front, body)
    if isinstance(outcome, Passed):
        return outcome
    if isinstance(outcome, Reply):
        await deliver(outcome)
        return None
    scope, hit, valid = outcome.scope, outcome.hit, outcome.valid
    if scope.family is None:
        raise ValueError("unscoped match")
    detection = scope.family.detect(
        hit.tier,
        hit.codes,
        message=scope.message,
        conversation=scope.conversation,
        observed=scope.observed,
    )
    reply, delivered, task = prepare(front, scope, detection, valid, append, persist)
    try:
        await deliver(reply)
    finally:
        delivered.set()
    await asyncio.shield(task)
    return None


def prepare(
    front: Front,
    scope: Scope,
    detection: Detection,
    valid: bool,
    append: Writer,
    persist: Writer,
) -> tuple[Reply, asyncio.Event, asyncio.Task[None]]:
    """Start recording before handing help to the sender. A missing callback is bounded."""
    mode = detection.snapshot.mode
    status: Literal["failed", "not_requested", "unconfirmed"] = "failed"
    if mode == "off":
        status = "not_requested"
    elif mode == "on" and not scope.outage and valid:
        status = "unconfirmed"
    reply = Reply(200, front.help_text, "safety", detection.mark, scope.contacts, status)
    delivered = asyncio.Event()

    async def write(writer: Writer) -> None:
        await writer(detection)

    async def record() -> None:
        intent = asyncio.create_task(write(append))
        # A sender can swallow cancellation. Bound the writer's wait independently.
        try:
            await asyncio.wait_for(delivered.wait(), front.send_timeout)
        except TimeoutError:
            log_event("safety_send_stalled", "error")
        results = await asyncio.gather(intent, write(persist), return_exceptions=True)
        if any(isinstance(result, BaseException) for result in results):
            raise RuntimeError("safety_write_failed")

    return reply, delivered, front.writes.start(record())
