"""The order of one message (F02-S03 to S12; SR-17 A6 to A9).

The front door has already capped the size, checked the sign-in and run the
word rules. This module owns no table and writes no wording. A routine answer
leaves only as a `Releasable`; every other way out is a fixed code or safety's
own reply.

One rule stands over the rest: whatever breaks, the safety check still runs and
help still appears. Words that get no routine answer are checked before they
are refused, no step is waited for beyond its time, and help never waits for
storage.

The caller writes the outcome with no `await` after `run`, then awaits
`sent()`. It must not cancel `run` because the parent disconnected; the answer
is then found on the next read.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from math import isfinite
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
    Opening,
    Paused,
    Pending,
    Records,
    Removed,
    Reused,
    Safety,
    SafetyHelp,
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


@dataclass(frozen=True)
class TurnLimits:
    """Waits that do not come out of the reply's own budget (SR-22). No value
    has a default: each is a setting of the deployment."""

    admit_s: float
    open_s: float
    lane_s: float  # safety's own limit for its check, even when the budget is spent
    commit_s: float
    margin_s: float  # scheduling slack on top of a wait safety itself bounds

    def __post_init__(self) -> None:
        if not all(isfinite(value) and value > 0 for value in vars(self).values()):
            raise ValueError("invalid limit")


type After = Callable[[], Awaitable[None]]


async def _nothing() -> None:
    return None


@dataclass(frozen=True)
class Answer:
    answer: Releasable
    sent: After = field(default=_nothing, compare=False)


@dataclass(frozen=True)
class Help:
    reply: object = field(repr=False)
    sent: After = field(default=_nothing, compare=False)
    # The conversation the message was saved in, when it was.
    conversation: UUID | None = None
    # The reply and conversation, for help shown again from where it was saved.
    saved_as: tuple[UUID, UUID] | None = None


@dataclass(frozen=True)
class Concern:
    """A concern was found and safety's reply could not be built. The caller
    sends the bundled urgent help; this is never an ordinary failure."""

    sent: After = field(default=_nothing, compare=False)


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


type Outcome = Answer | Help | Concern | Refused | Failed

# Releases that outlive the request that started them, and safety checks that
# go on when their request is gone.
_late: set[asyncio.Future[object]] = set()
_checks: set[asyncio.Future[object]] = set()
# The messages this process is answering now: their words are being checked.
# After a crash it is empty, so a retry of an unfinished message is checked.
_working: set[tuple[UUID, UUID]] = set()


def _track(work: asyncio.Future[object], among: set[asyncio.Future[object]]) -> None:
    among.add(work)
    work.add_done_callback(among.discard)


async def drain() -> None:
    """On shutdown, once no more messages are admitted: waits for the safety
    checks and the late releases that outlived their requests."""
    while _checks or _late:
        await asyncio.wait({*_checks, *_late})


def _log(stage: str, error: Exception) -> None:
    # The error's type only: its message may hold the parent's words (SR-21).
    log_event("talk_failed", "error", stage=stage, exception=type(error).__name__)


async def _bounded(stage: str, work: Awaitable[None], seconds: float) -> None:
    """Housekeeping: a failure is logged and never changes what was sent."""
    try:
        await asyncio.wait_for(work, seconds)
    except Exception as error:  # noqa: BLE001
        _log(stage, error)


def _finished(check: asyncio.Future[object]) -> None:
    _checks.discard(check)
    if not check.cancelled():
        check.exception()  # read it, so no words reach the loop's own report


async def _safely[T](work: Awaitable[T], seconds: float) -> T:
    """Waits for a safety check without ever cancelling it: a concern found
    after the parent has gone is still recorded."""
    check = asyncio.ensure_future(work)
    _checks.add(check)  # type: ignore[arg-type]
    check.add_done_callback(_finished)  # type: ignore[arg-type]
    return await asyncio.wait_for(asyncio.shield(check), seconds)


def _shown(
    build: Callable[[], SafetyHelp],
    then: After = _nothing,
    *,
    conversation: UUID | None = None,
    saved_as: tuple[UUID, UUID] | None = None,
) -> Help | Concern:
    try:
        made = build()
    except Exception as error:  # noqa: BLE001 - the concern must still be shown
        _log("help", error)
        return Concern(then)

    async def sent() -> None:
        try:
            made.delivered()
        except Exception as error:  # noqa: BLE001
            _log("help_delivered", error)
        await then()

    return Help(made.reply, sent, conversation, saved_as)


def _help(
    ports: Ports, finding: Finding, then: After = _nothing, conversation: UUID | None = None
) -> Help | Concern:
    return _shown(lambda: ports.safety.help(finding), then, conversation=conversation)


def in_background(work: asyncio.Future[object]) -> None:
    """A save that outlives its request; shutdown waits for it (`drain`)."""
    _track(work, _late)


async def unassessed(
    turn: Turn,
    ports: Ports,
    limits: TurnLimits,
    otherwise: Refused | Failed,
    *,
    outage: bool = False,
    then: After = _nothing,
) -> Outcome:
    """Words that will get no routine answer are still checked for safety."""
    try:
        finding = await _safely(
            ports.safety.lane(turn, outage=turn.outage or outage),
            limits.lane_s + limits.margin_s,
        )
    except Exception as error:  # noqa: BLE001 - not assessed, so it is resent
        _log("lane", error)
        return otherwise
    return otherwise if finding is None else _help(ports, finding, then)


def _free_when_opened(
    opening: asyncio.Future[Opening], turn: Turn, ports: Ports, limits: TurnLimits
) -> None:
    """The wait ended but the save went on: free the slot it may still take."""

    def done(task: asyncio.Future[Opening]) -> None:
        if task.cancelled() or task.exception() is not None:
            return
        opened = task.result()
        if isinstance(opened, Opened):
            freeing = asyncio.ensure_future(
                _bounded("release", ports.records.release(turn, opened), limits.commit_s)
            )
            _track(freeing, _late)  # type: ignore[arg-type]

    opening.add_done_callback(done)
    _track(opening, _late)  # type: ignore[arg-type]


async def run(turn: Turn, ports: Ports, budget: ReplyBudget, limits: TurnLimits) -> Outcome:
    admitted: Admitted | None = None
    failed = False
    try:
        admitted = await asyncio.wait_for(
            ports.safety.admit(turn, limits.admit_s), limits.admit_s + limits.margin_s
        )
    except Exception as error:  # noqa: BLE001 - nothing may leave this boundary
        _log("admit", error)
        failed = True
    if admitted is None:
        unreachable = Failed("storage_unavailable")
        return await unassessed(turn, ports, limits, unreachable, outage=failed)
    opening_task = asyncio.ensure_future(ports.records.open(turn, admitted))
    try:
        opening = await asyncio.wait_for(asyncio.shield(opening_task), limits.open_s)
    except asyncio.CancelledError:
        _free_when_opened(opening_task, turn, ports, limits)
        raise
    except Exception as error:  # noqa: BLE001
        _log("open", error)
        _free_when_opened(opening_task, turn, ports, limits)
        unreachable = Failed("storage_unavailable")
        return await unassessed(turn, ports, limits, unreachable, outage=True)
    match opening:
        case Opened():
            return await _process(turn, admitted, opening, ports, budget, limits)
        case Stored():
            return await _again(turn, admitted, opening, ports, limits)
        case StoredSafety(value):
            return _shown(
                lambda: ports.safety.replay(turn, value),
                saved_as=(value.reply_id, value.conversation_id),
            )
        case Busy(True, wait):
            refusal = Refused(409, "in_progress", "same_message", wait)
            if (turn.family.family_id, turn.message) in _working:
                return refusal  # that request is checking these same words
        case Busy(False, wait):
            refusal = Refused(409, "in_progress", "other_message", wait)
        case Paused(reason):
            refusal = Refused(403, "not_allowed", reason)
        case Reused():
            refusal = Refused(409, "id_reused")
        case Gone():
            refusal = Refused(404, "not_found")
    return await unassessed(turn, ports, limits, refusal)


async def _again(
    turn: Turn, admitted: Admitted, stored: Stored, ports: Ports, limits: TurnLimits
) -> Outcome:
    try:
        label = await asyncio.wait_for(ports.guidance.label(stored.cards, turn), limits.commit_s)
        answer = release_stored(
            turn.message,
            admitted=admitted,
            stored=stored,
            label=label,
            notice=ports.guidance.notice(label),
            current=ports.safety.current,
            detected_since=lambda gated: ports.safety.detected_since(turn.family.family_id, gated),
            selected=None if turn.child is None else str(turn.child),
        )
    except Exception as error:  # noqa: BLE001
        _log("replay", error)
        return Failed("model_unavailable")
    if isinstance(answer, Releasable):
        return _answer(turn, ports, limits, answer)
    if answer.reason != "superseded_by_safety":
        return Failed("model_unavailable")
    if not stored.superseded:
        await _mark(turn, ports, limits, stored.reply_id)
    return Failed("model_unavailable", superseded=True)


def _answer(turn: Turn, ports: Ports, limits: TurnLimits, answer: Releasable) -> Answer:
    async def sent() -> None:
        await _bounded(
            "mark_delivered",
            ports.records.mark_delivered(turn, answer.reply_id),
            limits.commit_s,
        )

    return Answer(answer, sent)


async def _mark(turn: Turn, ports: Ports, limits: TurnLimits, reply_id: UUID) -> None:
    await _bounded(
        "mark_superseded", ports.records.mark_superseded(turn, reply_id), limits.commit_s
    )


async def _process(
    turn: Turn,
    admitted: Admitted,
    opened: Opened,
    ports: Ports,
    budget: ReplyBudget,
    limits: TurnLimits,
) -> Outcome:
    """This request holds the slot. It is freed on every way out that did not
    commit, except when another request took it over."""
    pending: Pending | None = None
    holding = True
    stage = "model_unavailable"

    key = (turn.family.family_id, turn.message)
    _working.add(key)

    async def free() -> None:
        await _bounded("release", ports.records.release(turn, opened), limits.commit_s)

    async def unchecked() -> Outcome:
        """The check did not finish: the safety check alone, before failing."""
        nonlocal holding
        outcome = await unassessed(turn, ports, limits, Failed("model_unavailable"), then=free)
        if isinstance(outcome, Help | Concern):
            holding = False  # freed once the help is written
        return outcome

    try:
        try:
            pending = ports.understanding.start(turn)
        except Exception as error:  # noqa: BLE001 - the safety check goes on
            _log("understanding", error)
        # Never cut off by a spent budget: safety then uses its own lane.
        try:
            assessment = await _safely(
                ports.safety.assess(turn, admitted, budget),
                max(budget.time_left(), 0) + limits.lane_s + limits.margin_s,
            )
        except Exception as error:  # noqa: BLE001 - the words are still checked
            _log("assess", error)
            return await unchecked()
        if isinstance(assessment, Finding):
            holding = False
            return _help(ports, assessment, free, opened.conversation_id)
        if type(assessment) is not Cleared or assessment.turn != turn.message:
            return await unchecked()
        if pending is None:
            return Failed("model_unavailable")
        understood = await asyncio.wait_for(pending.finish(assessment), budget.time_left())
        pending = None
        checked = await asyncio.wait_for(
            ports.guidance.answer(turn, understood, assessment, budget), budget.time_left()
        )
        if isinstance(checked, Finding):
            try:
                late = ports.safety.late(turn, admitted, checked)
            except Exception as error:  # noqa: BLE001 - a concern must be shown
                _log("late", error)
                holding = False
                return Concern(free)
            if not isinstance(late, Finding):
                return Failed("model_unavailable")
            holding = False
            return _help(ports, late, free, opened.conversation_id)
        if type(checked) is not Checked or checked.turn != turn.message:
            return Failed("model_unavailable")
        if budget.time_left() <= 0:
            return Failed("model_unavailable")
        stage = "storage_unavailable"
        commitment = await asyncio.wait_for(
            ports.records.commit(turn, opened, checked, understood, admitted), limits.commit_s
        )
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
        label = await asyncio.wait_for(
            ports.guidance.label(checked.draft.cards, turn), limits.commit_s
        )
        answer = release(
            turn.message,
            admitted=admitted,
            cleared=assessment,
            checked=checked,
            committed=commitment,
            label=label,
            notice=ports.guidance.notice(label),
            current=ports.safety.current,
            selected=None if turn.child is None else str(turn.child),
        )
        if isinstance(answer, Releasable):
            return _answer(turn, ports, limits, answer)
        if answer.reason != "superseded_by_safety":
            return Failed("model_unavailable")
        await _mark(turn, ports, limits, commitment.reply_id)
        return Failed("model_unavailable", superseded=True)
    except Exception as error:  # noqa: BLE001 - nothing may leave this boundary
        _log("process", error)
        return Failed(
            "storage_unavailable" if stage == "storage_unavailable" else "model_unavailable"
        )
    finally:
        _working.discard(key)
        if pending is not None:
            try:
                pending.cancel()
            except Exception as error:  # noqa: BLE001 - never replaces the outcome
                _log("cancel", error)
        if holding:
            await asyncio.shield(free())
