"""The two Talk operations (api/openapi.yaml): POST /api/messages and
GET /api/conversation.

The order is the contract's: the size cap, the sign-in, safety's word rules,
and only then anything else. This is the one module outside safety that uses
safety's front door. The routes are added to the app only when it is given
every part (`Wiring`), which today only test builds can make, and only where
placeholders are allowed.

What the caller writes is decided with no `await` before the write. An ordinary
answer is recorded as delivered only if it was written while the parent was
still there; help is closed off however the write went.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol, cast
from uuid import UUID, uuid4

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app.auth import Identity, NotSignedIn, SignInUnavailable, TokenVerifier
from app.core.log import log_event
from app.errors import ApiError
from app.llm.budget import ReplyBudget
from app.records import FamilyScope
from app.safety import port as safety_port
from app.safety.front import Front, Passed, Reply, handle
from app.safety.front import Scope as Caller
from app.safety.state import Snapshot
from app.talk import adapters, reads, turn, wire
from app.talk.ports import Context, Guidance, Held, Records, Turn, Understanding

CONTRACT_KEYS = frozenset({"client_message_id", "text", "conversation_id", "child_id"})


class Backend(Records, Protocol):
    """Talk's records, and what the route reads and writes beside a message."""

    async def family(self, subject: UUID) -> FamilyScope | None:
        """The signed-in parent's family, or None before there is one."""
        ...

    async def context(
        self, family: FamilyScope, conversation: UUID | None, message: UUID | None, limit: int
    ) -> Context: ...

    async def record_help(
        self,
        family: FamilyScope,
        message: UUID,
        text: str,
        conversation: UUID,
        *,
        new: bool,
        words: str,
        mark: tuple[int, int],
    ) -> bool: ...


class Capacity:
    """How many messages are worked on at once, per family and in all. It stands
    behind the word rules and never in front of a safety check."""

    def __init__(self, per_family: int, total: int) -> None:
        if per_family < 1 or total < 1:
            raise ValueError("invalid limit")
        self._per_family, self._total = per_family, total
        self._working: dict[UUID, int] = {}

    def take(self, family: UUID) -> bool:
        held = self._working.get(family, 0)
        if held >= self._per_family or sum(self._working.values()) >= self._total:
            return False
        self._working[family] = held + 1
        return True

    def give(self, family: UUID) -> None:
        left = self._working.pop(family) - 1
        if left:
            self._working[family] = left


@dataclass(frozen=True)
class Wiring:
    """Every part of Talk. None has a default: a part that is missing means the
    routes do not exist."""

    port: safety_port.Port
    guidance: Guidance
    understanding: Understanding
    backend: Backend
    words: wire.Words
    # The verified contacts for an identified family, from memory: no waiting
    # and no I/O, so that help is never held back by them.
    contacts: Callable[[FamilyScope], wire.Contacts]
    limits: turn.TurnLimits
    capacity: Capacity
    budget_s: float
    max_body: int
    prior_turns: int


@dataclass(frozen=True)
class _Made:
    """A response, and what to do once it is written."""

    status: int
    body: dict[str, Any] = field(repr=False)
    after: turn.After | None = None
    # Help is closed off even if the write failed; an answer counts as
    # delivered only if it did not.
    always: bool = False


@dataclass(frozen=True, repr=False)
class _Sent:
    """What the body held. `text` is what the word rules read."""

    text: bytes
    message: UUID | None = None
    conversation: UUID | None = None
    child: UUID | None = None
    valid: bool = False


def _id(value: object) -> UUID | None:
    try:
        return UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _parse(raw: bytes) -> _Sent:
    """The rules read the text even when the rest of the body is wrong, and the
    whole body when there is no text to pick out."""
    try:
        found = json.loads(raw)
    except (ValueError, RecursionError):
        return _Sent(raw)
    if not isinstance(found, dict) or not isinstance(found.get("text"), str):
        return _Sent(raw)
    text: str = found["text"]
    message = _id(found.get("client_message_id"))
    conversation = _id(found.get("conversation_id"))
    child = _id(found.get("child_id"))
    valid = (
        set(found) <= CONTRACT_KEYS
        and message is not None
        and ("conversation_id" not in found or conversation is not None)
        and ("child_id" not in found or child is not None)
        and 1 <= len(text) <= 4000
        and "\x00" not in text
    )
    encoded = text.encode("utf-8", "surrogatepass")
    return _Sent(encoded, message, conversation, child, valid)


class _Written(Response):
    def __init__(self, made: _Made, gone: asyncio.Future[Any] | None) -> None:
        super().__init__(
            json.dumps(made.body).encode(),
            made.status,
            {"Cache-Control": "private, no-store"},
            media_type="application/json",
        )
        self._made = made
        # Finishes only when the parent has gone.
        self._gone = gone

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        gone = self._gone is not None and self._gone.done()
        written = False
        try:
            await super().__call__(scope, receive, send)
            written = True
        finally:
            if self._gone is not None:
                if not self._gone.done():
                    self._gone.cancel()
                elif not self._gone.cancelled():
                    self._gone.exception()
            if self._made.after is not None and (self._made.always or (written and not gone)):
                await self._made.after()


class Routes:
    def __init__(self, wiring: Wiring, verifier: TokenVerifier) -> None:
        self.wiring = wiring
        self.verifier = verifier
        # Refused at start if Talk would give up before the safety check does.
        self.safety = adapters.Safety(wiring.port, wiring.limits)
        # Kept so that a message about danger is still tied to its family while
        # records cannot be reached.
        self._families: dict[UUID, FamilyScope] = {}

    # --- The message -----------------------------------------------------

    async def send(self, request: Request) -> Response:
        raw = await self._capped(request)
        gone = None if raw is None else asyncio.ensure_future(request.receive())
        try:
            made = await self._message(request, raw)
        except Exception as error:  # noqa: BLE001 - a type only, never the words
            log_event("talk_failed", "error", stage="route", exception=type(error).__name__)
            made = self._refusal("storage_unavailable")
        return _Written(made, gone)

    async def _capped(self, request: Request) -> bytes | None:
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > self.wiring.max_body:
                return None
        return bytes(raw)

    async def _message(self, request: Request, raw: bytes | None) -> _Made:
        if raw is None:
            return self._refusal("invalid_input", status=413)
        identity = await self._signed_in(request)
        if isinstance(identity, _Made):
            return identity
        sent = _parse(raw)
        family, lookup = await self._family(identity)
        gate = None if family is None else self.wiring.port.gates.family(family.family_id)
        # The same front door, told who is asking.
        base = self.wiring.port.front
        caller = Caller(gate, outage=lookup == "unreachable")
        front = Front(
            base.max_bytes,
            lambda: caller,
            base.rules,
            base.limited,
            base.help_text,
            base.unavailable,
            base.writes,
            base.send_timeout,
        )
        try:
            passed = await self._front_door(front, sent.text)
        except Exception as error:  # noqa: BLE001 - it may be help that failed
            log_event("talk_failed", "error", stage="front", exception=type(error).__name__)
            bundled = wire.help_body(
                [self.wiring.words.urgent_help], family_mark=None, save_status="failed"
            )
            return _Made(200, bundled)
        if isinstance(passed, Reply):
            return self._stopped(passed, family, sent, lookup)
        if family is None or sent.message is None or not sent.valid:
            return self._refusal("invalid_input")
        return await self._talk(family, sent, sent.message, passed)

    async def _front_door(self, front: Front, text: bytes) -> Passed | Reply:
        """Safety's own handling. Its reply is taken as soon as it is handed
        over; its records go on being written whatever this request does."""
        loop = asyncio.get_running_loop()
        replied: asyncio.Future[Reply] = loop.create_future()

        async def deliver(reply: Reply) -> None:
            if not replied.done():
                replied.set_result(reply)

        port = self.wiring.port
        task = loop.create_task(handle(front, text, deliver, port.append, port.persist))
        # Read its failure, so that no words reach the loop's own report.
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        turn.in_background(cast("asyncio.Future[object]", task))
        waited: set[asyncio.Future[Any]] = {task, replied}
        await asyncio.wait(waited, return_when=asyncio.FIRST_COMPLETED)
        if replied.done():
            return replied.result()
        passed = task.result()
        if passed is None:
            raise RuntimeError("no reply")
        return passed

    def _stopped(self, reply: Reply, family: FamilyScope | None, sent: _Sent, lookup: str) -> _Made:
        """The front door answered: help from the word rules, or a refusal."""
        if reply.kind == "safety":
            contacts: wire.Contacts = ()
            conversation = None
            if family is not None and reply.mark is not None:
                contacts = self._contacts(family)
                conversation = sent.conversation or uuid4()
                if sent.valid and sent.message is not None:
                    self._keep(
                        family,
                        sent.message,
                        sent.text.decode(),
                        conversation,
                        sent.conversation is None,
                        reply,
                    )
            body = wire.safety(
                reply, self.wiring.words, contacts=contacts, conversation=conversation
            )
            return _Made(200, body)
        if reply.status == 503 and lookup == "none":
            return self._refusal("not_allowed", "account_required")
        if reply.status == 503 and lookup == "reserved":
            return self._refusal("not_allowed")
        codes = {401: "not_signed_in", 429: "rate_limited", 503: "storage_unavailable"}
        return self._refusal(codes.get(reply.status, "invalid_input"), status=reply.status)

    async def _talk(self, family: FamilyScope, sent: _Sent, message: UUID, passed: Passed) -> _Made:
        wiring = self.wiring
        context, read = await self._context(family, sent.conversation, message)
        asked = Turn(
            family,
            message,
            passed.text,
            sent.conversation,
            sent.child,
            outage=passed.outage,
            held=self._held(family, context) if read else None,
            prior=context.prior,
        )
        ports = turn.Ports(self.safety, wiring.understanding, wiring.guidance, wiring.backend)
        if wiring.capacity.take(family.family_id):
            try:
                outcome = await turn.run(asked, ports, ReplyBudget(wiring.budget_s), wiring.limits)
            finally:
                wiring.capacity.give(family.family_id)
        else:
            # No room for an answer: the words are still checked.
            busy = turn.Refused(429, "rate_limited")
            outcome = await turn.unassessed(asked, ports, wiring.limits, busy)
        contacts: wire.Contacts = ()
        if isinstance(outcome, turn.Help | turn.Concern):
            contacts = self._contacts(family)
        if isinstance(outcome, turn.Help) and outcome.saved_as is None:
            reply = cast(Reply, outcome.reply)
            if reply.mark is not None:
                known = outcome.conversation or sent.conversation
                conversation = known or uuid4()
                self._keep(family, message, passed.text, conversation, known is None, reply)
                outcome = turn.Help(outcome.reply, outcome.sent, conversation)
        status, body = wire.respond(outcome, wiring.words, contacts)
        helped = isinstance(outcome, turn.Help | turn.Concern)
        return _Made(status, body, getattr(outcome, "sent", None), helped)

    def _held(self, family: FamilyScope, context: Context) -> Held | None:
        """What is held for the conversation, from its record. With no record,
        "none" only when safety knows the family has never had a concern."""
        if context.tier is None:
            return "none" if self.safety.latest_mark(family.family_id) == (0, 0) else None
        tiers: dict[str, Held] = {
            "routine": "none",
            "concern": "concern",
            "urgent": "urgent",
            "emergency": "emergency",
        }
        return tiers.get(context.tier)

    def _keep(
        self,
        family: FamilyScope,
        message: UUID,
        text: str,
        conversation: UUID,
        new: bool,
        reply: Reply,
    ) -> None:
        """Saves help beside the message, without holding the help back. It goes
        on if the parent disconnects, and shutdown waits for it."""

        async def keep() -> None:
            try:
                saved = await asyncio.wait_for(
                    self.wiring.backend.record_help(
                        family,
                        message,
                        text,
                        conversation,
                        new=new,
                        words=reply.text,
                        mark=cast("tuple[int, int]", reply.mark),
                    ),
                    self.wiring.limits.commit_s,
                )
                if not saved:
                    log_event("talk_help_not_saved", "warning")
            except Exception as error:  # noqa: BLE001 - a type only, never the words
                log_event("talk_failed", "error", stage="keep", exception=type(error).__name__)

        turn.in_background(asyncio.ensure_future(cast(Any, keep())))

    # --- Reading again ---------------------------------------------------

    async def read(self, request: Request) -> Response:
        await request.body()
        gone = asyncio.ensure_future(request.receive())
        try:
            made = await self._conversation(request)
        except Exception as error:  # noqa: BLE001
            log_event("talk_failed", "error", stage="route", exception=type(error).__name__)
            made = self._refusal("storage_unavailable")
        return _Written(made, gone)

    async def _conversation(self, request: Request) -> _Made:
        identity = await self._signed_in(request)
        if isinstance(identity, _Made):
            return identity
        asked = request.query_params.get("limit", "20")
        if not (asked.isascii() and asked.isdigit() and 1 <= int(asked) <= 100):
            return self._refusal("invalid_input")
        family, lookup = await self._family(identity)
        if family is None:
            if lookup == "unreachable":
                return self._refusal("storage_unavailable")
            reason = "account_required" if lookup == "none" else None
            return self._refusal("not_allowed", reason)
        # Tells safety the choice to save, before any message needs it.
        await self._context(family, None, None)
        reading = await reads.conversation(
            family,
            self.safety,
            self.wiring.guidance,
            cast(Records, self.wiring.backend),
            self.wiring.words,
            self.wiring.limits,
            limit=int(asked),
            contacts=self._contacts(family),
        )
        return _Made(reading.status, reading.body, reading.sent)

    # --- Shared ----------------------------------------------------------

    async def _signed_in(self, request: Request) -> Identity | _Made:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return self._refusal("not_signed_in")
        try:
            return await asyncio.to_thread(self.verifier.verify, token.strip())
        except NotSignedIn as error:
            return self._refusal("not_signed_in", error.reason)
        except SignInUnavailable:
            return self._refusal("sign_in_unavailable")

    async def _family(self, identity: Identity) -> tuple[FamilyScope | None, str]:
        """The family, and why there is none: "none", "reserved" or "unreachable"."""
        found = self._families.get(identity.subject)
        if found is not None:
            return found, ""
        try:
            found = await asyncio.wait_for(
                self.wiring.backend.family(identity.subject), self.wiring.limits.admit_s
            )
        except ApiError:
            return None, "reserved"
        except Exception as error:  # noqa: BLE001
            log_event("talk_failed", "error", stage="family", exception=type(error).__name__)
            return None, "unreachable"
        if found is None:
            return None, "none"
        self._families[identity.subject] = found
        # Before the word rules run, so that help can say truly whether it may
        # be saved.
        await self._context(found, None, None)
        return found, ""

    async def _context(
        self, family: FamilyScope, conversation: UUID | None, message: UUID | None
    ) -> tuple[Context, bool]:
        """What is recorded about the conversation, and whether it could be read."""
        try:
            context = await asyncio.wait_for(
                self.wiring.backend.context(family, conversation, message, self.wiring.prior_turns),
                self.wiring.limits.open_s,
            )
        except Exception as error:  # noqa: BLE001
            log_event("talk_failed", "error", stage="context", exception=type(error).__name__)
            return Context(None, None, ()), False
        if context.saving is not None:
            on, version = context.saving
            gate = self.wiring.port.gates.family(family.family_id)
            gate.fill(gate.generation(), Snapshot("on" if on else "off", version))
        return context, True

    def _contacts(self, family: FamilyScope) -> wire.Contacts:
        try:
            return self.wiring.contacts(family)
        except Exception as error:  # noqa: BLE001 - help goes without them
            log_event("talk_failed", "error", stage="contacts", exception=type(error).__name__)
            return ()

    def _refusal(self, code: str, reason: str | None = None, *, status: int | None = None) -> _Made:
        default, body = wire.refusal(code, self.wiring.words, reason)
        return _Made(status or default, body)


def lifespan(
    wiring: Wiring, drain_s: float
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    """On shutdown, once no request is being served: safety's records and Talk's
    unfinished checks and saves are finished, within the drain limit."""

    @asynccontextmanager
    async def run(app: FastAPI) -> AsyncIterator[None]:
        yield
        try:
            async with asyncio.timeout(drain_s):
                await wiring.port.front.writes.drain()
                await turn.drain()
        except TimeoutError:
            log_event("talk_drain_incomplete", "error")

    return run


def add_talk_routes(app: FastAPI, wiring: Wiring, verifier: TokenVerifier) -> Routes:
    routes = Routes(wiring, verifier)
    app.add_route("/api/messages", routes.send, methods=["POST"])
    app.add_route("/api/conversation", routes.read, methods=["GET"])
    return routes
