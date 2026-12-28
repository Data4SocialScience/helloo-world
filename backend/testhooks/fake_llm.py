"""FakeLLM: a scripted Transport for tests (T5). Never packaged into the
production wheel. Its fixed answers are never evidence of model quality
(AGENTS.md section 9).

Script each task with steps, one consumed per attempt; the last one repeats:

    fake.script(Task.RANK_CARDS, Raw("not json"), {"order": []})

A dict is that task's structured answer. In a combined call the answers are
put together under their task names.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass

from app.llm.tasks import Task
from app.llm.transport import TransportRequest, TransportResponse


@dataclass(frozen=True)
class Raw:
    """Replaces the whole response text."""

    text: str


@dataclass(frozen=True)
class Raise:
    error: Exception


@dataclass(frozen=True)
class RaiseEcho:
    """Raises `kind` with a message that repeats the whole prompt and data."""

    kind: type[Exception] = RuntimeError


@dataclass(frozen=True)
class Delay:
    seconds: float
    then: Step
    # A transport that swallows cancellation and answers late anyway.
    ignore_cancel: bool = False


Step = dict[str, object] | Raw | Raise | RaiseEcho | Delay


class NotScripted(Exception):
    pass


class FakeLLM:
    def __init__(
        self,
        *,
        tokens_in: int = 11,
        tokens_out: int = 7,
        model_id: str = "fake-model",
        model_version: str = "fake-1",
    ) -> None:
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.model_id = model_id
        self.model_version = model_version
        self.requests: list[TransportRequest] = []
        self.cancelled = 0
        self._scripts: dict[Task, list[Step]] = {}

    def script(self, task: Task, *steps: Step) -> None:
        if not steps:
            raise ValueError("at least one step is needed")
        self._scripts[task] = list(steps)

    def _next(self, task: Task) -> Step:
        steps = self._scripts.get(task)
        if not steps:
            raise NotScripted(task.value)
        return steps.pop(0) if len(steps) > 1 else steps[0]

    async def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        number = len(self.requests)
        steps = {task: self._next(task) for task in request.tasks}
        seconds, ignore_cancel = 0.0, False
        for task, step in steps.items():
            while isinstance(step, Delay):
                seconds = max(seconds, step.seconds)
                ignore_cancel = ignore_cancel or step.ignore_cancel
                step = step.then
            steps[task] = step
        await self._wait(seconds, ignore_cancel)

        answer: dict[str, object] = {}
        raw: str | None = None
        for task, step in steps.items():
            if isinstance(step, Raise):
                raise step.error
            if isinstance(step, RaiseEcho):
                raise step.kind(f"provider rejected: {request.instructions} {request.data}")
            if isinstance(step, Raw):
                raw = step.text
            elif isinstance(step, dict):
                answer[task.value] = step
        return TransportResponse(
            text=raw if raw is not None else json.dumps(answer, ensure_ascii=False),
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            request_id=f"fake-req-{number}",
            model_id=self.model_id,
            model_version=self.model_version,
        )

    async def _wait(self, seconds: float, ignore_cancel: bool) -> None:
        if seconds <= 0:
            return
        loop = asyncio.get_running_loop()
        ends_at = loop.time() + seconds
        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            self.cancelled += 1
            if not ignore_cancel:
                raise
            await asyncio.sleep(max(0.0, ends_at - loop.time()))
