"""The order of one message (F02-S03 to S12; SR-17 A6 to A9).

The front door has already capped the size, checked the sign-in and run the
word rules. This module owns no table and writes no wording. A routine answer
leaves only as a `Releasable`; every other way out is a fixed code or safety's
own reply.

Safety help is never made to wait for storage: a `Help` outcome carries the
housekeeping the caller runs after writing it. A caller must not cancel `run`
because the parent disconnected; the answer is then found on the next read.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.core.log import log_event
from app.llm.budget import ReplyBudget
from app.talk.ports import (
    Admitted,
    Busy,
    Changed,
    Checked,
    Cleared,
    Code,
    Committed,
    Finding,
    Gone,
    Guidance,
    LeaseLost,
    Opened,
    Paused,
    Pending,
    Records,
    Removed,
    Reused,
    Safety,
    SafetyMoved,
    Stored,
    StoredSafety,
    Turn,
    Understanding,
)
from app.talk.release import Releasable, release, release_stored

# How long a client waits before it asks again (CR-19).
BUSY_RETRY_S = 1


@dataclass(frozen=True)
class Ports:
    safety: Safety
    understanding: Understanding
    guidance: Guidance
    records: Records


async def _nothing() -> None:
    return None


@dataclass(frozen=True)
class Answer:
    answer: Releasable


@dataclass(frozen=True)
class Help:
    reply: object = field(repr=False)
    sent: Callable[[], Awaitable[None]] = field(default=_nothing, compare=False)


@dataclass(frozen=True)
class Refused:
    status: int
    code: Code
    reason: str | None = None
    retry_after: int | None = None


@dataclass(frozen=True)
class Failed:
    code: Code
    superseded: bool = False


type Outcome = Answer | Help | Refused | Failed


def _log(stage: str, error: Exception) -> None:
    # The error's type only: its message may hold the parent's words (SR-21).
    log_event("talk_failed", "error", stage=stage, exception=type(error).__name__)


async def run(turn: Turn, ports: Ports, budget: ReplyBudget) -> Outcome:
    try:
        admitted = await ports.safety.admit(turn)
        if admitted is None:
            return Failed("storage_unavailable")
        opening = await ports.records.open(turn, admitted)
    except Exception as error:  # noqa: BLE001 - nothing may leave this boundary
        _log("open", error)
        return Failed("storage_unavailable")
    match opening:
        case Paused(reason):
            return Refused(403, "not_allowed", reason)
        case Reused():
            return Refused(409, "id_reused")
        case Gone():
            return Refused(404, "not_found")
        case Busy(True, wait):
            return Refused(409, "in_progress", "same_message", wait)
        case Busy(False, wait):
            return await _second(turn, ports, wait)
        case StoredSafety(value):
            return Help(await ports.safety.help(Finding(turn.message, value)))
        case Stored():
            return await _again(turn, admitted, opening, ports)
        case Opened():
            return await _process(turn, admitted, opening, ports, budget)
    return Failed("storage_unavailable")


async def _second(turn: Turn, ports: Ports, wait: int) -> Outcome:
    """Another message holds the slot: safety only, never a routine answer."""
    try:
        finding = await ports.safety.lane(turn)
        if finding is not None:
            return Help(await ports.safety.help(finding))
    except Exception as error:  # noqa: BLE001 - not assessed, so it is resent
        _log("lane", error)
    return Refused(409, "in_progress", "other_message", wait)


async def _again(turn: Turn, admitted: Admitted, stored: Stored, ports: Ports) -> Outcome:
    try:
        label = await ports.guidance.label(stored.cards, turn)
        answer = release_stored(
            turn.message,
            admitted=admitted,
            stored=stored,
            label=label,
            notice=ports.guidance.notice(label),
            current=ports.safety.current,
            detected_since=lambda mark: ports.safety.detected_since(turn.family.family_id, mark),
        )
    except Exception as error:  # noqa: BLE001
        _log("replay", error)
        return Failed("model_unavailable")
    if isinstance(answer, Releasable):
        return Answer(answer)
    if answer.reason != "superseded_by_safety":
        return Failed("model_unavailable")
    if not stored.superseded:
        await _mark(turn, ports, stored.reply_id)
    return Failed("model_unavailable", superseded=True)


async def _process(
    turn: Turn, admitted: Admitted, opened: Opened, ports: Ports, budget: ReplyBudget
) -> Outcome:
    """This request holds the slot. It is freed on every way out that did not
    commit, except when another request took it over."""
    pending: Pending | None = None
    holding = True
    stage = "model_unavailable"

    async def free() -> None:
        try:
            await ports.records.release(turn, opened)
        except Exception as error:  # noqa: BLE001 - the lease expires by itself
            _log("release", error)

    try:
        pending = ports.understanding.start(turn)
        assessment = await ports.safety.assess(turn)
        if isinstance(assessment, Finding):
            reply = await ports.safety.help(assessment)
            holding = False
            return Help(reply, free)
        if type(assessment) is not Cleared or assessment.turn != turn.message:
            return Failed("model_unavailable")
        understood = await pending.finish(assessment)
        pending = None
        checked = await ports.guidance.answer(turn, understood, assessment, budget)
        if isinstance(checked, Finding):
            reply = await ports.safety.help(checked)
            holding = False
            return Help(reply, free)
        if type(checked) is not Checked or checked.turn != turn.message:
            return Failed("model_unavailable")
        stage = "storage_unavailable"
        commitment = await ports.records.commit(turn, opened, checked, understood, admitted)
        if isinstance(commitment, LeaseLost):
            holding = False
            return Refused(409, "in_progress", "superseded", BUSY_RETRY_S)
        if isinstance(commitment, Removed):
            return Refused(404, "not_found")
        if isinstance(commitment, SafetyMoved):
            return Failed("model_unavailable", superseded=True)
        if isinstance(commitment, Changed) or not isinstance(commitment, Committed):
            return Failed("model_unavailable")
        holding = False  # the commit released the slot
        stage = "model_unavailable"
        label = await ports.guidance.label(checked.draft.cards, turn)
        answer = release(
            turn.message,
            admitted=admitted,
            cleared=assessment,
            checked=checked,
            committed=commitment,
            label=label,
            notice=ports.guidance.notice(label),
            current=ports.safety.current,
        )
        if isinstance(answer, Releasable):
            return Answer(answer)
        if answer.reason != "superseded_by_safety":
            return Failed("model_unavailable")
        await _mark(turn, ports, commitment.reply_id)
        return Failed("model_unavailable", superseded=True)
    except Exception as error:  # noqa: BLE001 - nothing may leave this boundary
        _log("process", error)
        return Failed(
            "storage_unavailable" if stage == "storage_unavailable" else "model_unavailable"
        )
    finally:
        if pending is not None:
            pending.cancel()
        if holding:
            await asyncio.shield(free())


async def _mark(turn: Turn, ports: Ports, reply_id: UUID) -> None:
    try:
        await ports.records.mark_superseded(turn, reply_id)
    except Exception as error:  # noqa: BLE001 - the gate already withheld it
        _log("mark_superseded", error)
