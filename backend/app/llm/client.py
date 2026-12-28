"""LLMClient: the one interface to the model for every later stage.

Logs hold codes and numbers only (SR-21): never the data, the prompt, the
model's output, an exception message or a validation value or path.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass, field

from pydantic import BaseModel

from app.core.log import Field as LogField
from app.core.log import log_event
from app.llm.budget import ReplyBudget
from app.llm.failures import CALL_SAFE_FAILURE, CallFailed, FailureReason, SafeFailure
from app.llm.prompts import PromptRegistry
from app.llm.schemas import ClosedLists, InvalidAnswer, output_schema, parse_answer
from app.llm.tasks import CALL_TASKS, Call, Provenance, Task
from app.llm.textcheck import pack_data
from app.llm.transport import Transport, TransportError, TransportRequest

# Provider-supplied ids and codes are kept only if they cannot be free text.
_SAFE_TOKEN = re.compile(r"[A-Za-z0-9._:/@-]{1,128}")


_INVALID = "invalid_value"


def _token(value: object) -> str:
    return value if isinstance(value, str) and _SAFE_TOKEN.fullmatch(value) else _INVALID


def _count(value: object) -> int | str:
    # type() and not isinstance(): a bool is not a count.
    return value if type(value) is int and value >= 0 else _INVALID


@dataclass(frozen=True)
class _Answer:
    """A provider's response. Only `text` is unchecked: a provider may leave out
    or mistype anything else, so the rest is a safe token or `invalid_value`."""

    text: object = field(repr=False)
    finished: float
    tokens_in: int | str
    tokens_out: int | str
    request_id: str
    model_id: str
    model_version: str


@dataclass(frozen=True)
class _ProviderError:
    """What is kept of an exception from the transport: never its message."""

    code: str | None = None
    request_id: str | None = None
    retryable: bool = True


@dataclass(frozen=True)
class CallResult:
    call: Call
    outputs: Mapping[Task, BaseModel] = field(repr=False)
    provenance: tuple[Provenance, ...]
    attempts: int


@dataclass(frozen=True)
class _Attempt:
    """The outcome of one request. `reason` is None when the answer is valid."""

    reason: FailureReason | None
    latency_ms: int
    answer: _Answer | None = None
    outputs: Mapping[Task, BaseModel] = field(default_factory=dict)
    error: _ProviderError | None = None
    error_codes: tuple[str, ...] = ()

    @property
    def retryable(self) -> bool:
        return self.error is None or self.error.retryable


class LLMClient:
    def __init__(self, transport: Transport, prompts: PromptRegistry | None) -> None:
        self.transport = transport
        self.prompts = prompts
        # Requests given up on, held until their cancellation finishes.
        self._abandoned: set[asyncio.Task[_Answer | _ProviderError]] = set()

    async def run(
        self,
        call: Call,
        *,
        data: Mapping[str, object],
        lists: ClosedLists,
        budget: ReplyBudget,
        time_limit_s: float,
        min_retry_s: float,
    ) -> CallResult | CallFailed:
        """Run one named call. Never raises for a model problem.

        `time_limit_s` covers the whole call, a retry included. A retry starts
        only if at least `min_retry_s` of it is left. The first attempt may use
        all of the limit, so a request that hangs until then is not retried.
        """
        tasks = CALL_TASKS[call]
        safe_failure = CALL_SAFE_FAILURE[call]
        if budget.time_left() <= 0:
            return self._unsent(call, FailureReason.TIMEOUT, SafeFailure.X13)
        if self.prompts is None:
            return self._unsent(call, FailureReason.UNAVAILABLE, safe_failure)
        if time_limit_s <= 0:
            return self._unsent(call, FailureReason.TIMEOUT, safe_failure)

        prompts = {task: self.prompts.get(task) for task in tasks}
        request = TransportRequest(
            call=call,
            tasks=tasks,
            instructions="\n".join(prompts[task].body for task in tasks),
            data=pack_data(data),
            output_schema=output_schema(tasks, lists),
        )
        call_ends = time.monotonic() + time_limit_s
        number = 0
        while True:
            number += 1
            call_left = call_ends - time.monotonic()
            reply_left = budget.time_left()
            attempt = await self._attempt(request, lists, min(call_left, reply_left))
            if attempt.reason is None and budget.time_left() <= 0:
                # Valid, but too late to use (SR-22).
                attempt = _Attempt(FailureReason.TIMEOUT, attempt.latency_ms, answer=attempt.answer)
            self._log(call, number, attempt)
            provenance = tuple(
                Provenance(
                    task=task,
                    prompt_version=prompts[task].version,
                    prompt_sha256=prompts[task].sha256,
                    model_id=attempt.answer.model_id if attempt.answer else None,
                    model_version=attempt.answer.model_version if attempt.answer else None,
                )
                for task in tasks
            )
            reason = attempt.reason
            if reason is None:
                return CallResult(call, attempt.outputs, provenance, number)

            # X13 only when the reply's deadline, not the call's limit, ended it.
            if budget.time_left() <= 0 or (
                reason is FailureReason.TIMEOUT and reply_left <= call_left
            ):
                return CallFailed(call, reason, SafeFailure.X13, provenance)
            left = min(call_ends - time.monotonic(), budget.time_left())
            if (
                number > 1
                or not attempt.retryable
                or not budget.may_retry(call)
                or left <= 0
                or left < min_retry_s
            ):
                return CallFailed(call, reason, safe_failure, provenance)
            if not budget.take_retry(call):
                return CallFailed(call, FailureReason.BUDGET_EXHAUSTED, safe_failure, provenance)

    async def _send(self, request: TransportRequest) -> _Answer | _ProviderError:
        """Errors are returned, not raised: asyncio prints the exception of a
        task still running when the loop closes, and a provider's message may
        repeat the parent's text (SR-21)."""
        try:
            response = await self.transport.send(request)
            finished = time.monotonic()
            return _Answer(
                text=getattr(response, "text", None),
                finished=finished,
                tokens_in=_count(getattr(response, "tokens_in", None)),
                tokens_out=_count(getattr(response, "tokens_out", None)),
                request_id=_token(getattr(response, "request_id", None)),
                model_id=_token(getattr(response, "model_id", None)),
                model_version=_token(getattr(response, "model_version", None)),
            )
        except TransportError as error:
            return _ProviderError(
                code=_token(error.code),
                request_id=None if error.request_id is None else _token(error.request_id),
                retryable=bool(error.retryable),
            )
        except (Exception, BaseExceptionGroup):  # noqa: BLE001 - see above
            return _ProviderError()

    def _abandon(self, task: asyncio.Task[_Answer | _ProviderError]) -> None:
        """Cancel without waiting. A late answer or error is dropped unread."""

        def drop(done: asyncio.Task[_Answer | _ProviderError]) -> None:
            self._abandoned.discard(done)
            if not done.cancelled():
                done.exception()  # marks it retrieved, so asyncio does not print it

        self._abandoned.add(task)
        task.add_done_callback(drop)
        task.cancel()

    async def _attempt(
        self, request: TransportRequest, lists: ClosedLists, timeout_s: float
    ) -> _Attempt:
        started = time.monotonic()

        def elapsed_ms() -> int:
            return int((time.monotonic() - started) * 1000)

        task = asyncio.create_task(self._send(request))
        try:
            done, _ = await asyncio.wait({task}, timeout=timeout_s)
        except asyncio.CancelledError:
            self._abandon(task)
            raise
        if not done:
            self._abandon(task)
            return _Attempt(FailureReason.TIMEOUT, elapsed_ms())
        if task.cancelled():
            return _Attempt(FailureReason.UNAVAILABLE, elapsed_ms())
        answer = task.result()
        if isinstance(answer, _ProviderError):
            return _Attempt(FailureReason.UNAVAILABLE, elapsed_ms(), error=answer)
        if answer.finished - started > timeout_s:
            return _Attempt(FailureReason.TIMEOUT, elapsed_ms())
        try:
            if not isinstance(answer.text, str):
                raise InvalidAnswer(("no_text",))
            outputs = parse_answer(answer.text, request.tasks, lists)
        except InvalidAnswer as invalid:
            codes = invalid.codes
        except Exception:  # noqa: BLE001 - a model's answer must never raise
            codes = ("parse_error",)
        else:
            return _Attempt(None, elapsed_ms(), answer=answer, outputs=outputs)
        return _Attempt(
            FailureReason.INVALID_OUTPUT, elapsed_ms(), answer=answer, error_codes=codes
        )

    def _unsent(self, call: Call, reason: FailureReason, safe_failure: SafeFailure) -> CallFailed:
        """A failure decided before any request: attempt 0."""
        tasks = CALL_TASKS[call]
        log_event(
            "llm_call",
            "warning",
            call=call.value,
            tasks=",".join(tasks),
            attempt=0,
            outcome=reason.value,
        )
        provenance: tuple[Provenance, ...] = ()
        if self.prompts is not None:
            provenance = tuple(
                Provenance(
                    task, self.prompts.get(task).version, self.prompts.get(task).sha256, None, None
                )
                for task in tasks
            )
        return CallFailed(call, reason, safe_failure, provenance)

    def _log(self, call: Call, number: int, attempt: _Attempt) -> None:
        prompts = self.prompts
        tasks = CALL_TASKS[call]
        fields: dict[str, LogField] = {
            "call": call.value,
            "tasks": ",".join(tasks),
            "attempt": number,
            "outcome": "ok" if attempt.reason is None else attempt.reason.value,
            "latency_ms": attempt.latency_ms,
        }
        if prompts is not None:
            fields["prompt_versions"] = ",".join(
                f"{task}:{prompts.get(task).version}" for task in tasks
            )
        answer = attempt.answer
        if answer is not None:
            fields["model_id"] = answer.model_id
            fields["model_version"] = answer.model_version
            fields["request_id"] = answer.request_id
            fields["tokens_in"] = answer.tokens_in
            fields["tokens_out"] = answer.tokens_out
        if attempt.error is not None:
            if attempt.error.code is not None:
                fields["provider_code"] = attempt.error.code
            if attempt.error.request_id is not None:
                fields["request_id"] = attempt.error.request_id
        if attempt.error_codes:
            fields["error_codes"] = ",".join(attempt.error_codes)
        log_event("llm_call", "info" if attempt.reason is None else "warning", **fields)
        if answer is None:
            return
        # A provider counts a combined call once: each task carries the call's
        # figures. Sum `llm_call` events for spend.
        for task in tasks:
            log_event(
                "llm_task_tokens",
                task=task.value,
                call=call.value,
                attempt=number,
                tasks_in_call=len(tasks),
                call_tokens_in=answer.tokens_in,
                call_tokens_out=answer.tokens_out,
                request_id=answer.request_id,
            )
