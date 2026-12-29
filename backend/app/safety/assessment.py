"""SR-22 accounting only. A valid result still needs routing by the caller."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto
from math import isfinite

from app.llm.budget import ReplyBudget
from app.llm.client import CallResult, LLMClient
from app.llm.schemas import ClosedLists
from app.llm.tasks import Call


class Stage(Enum):
    INPUT = auto()
    LANE = auto()
    VERIFY = auto()
    REPLACEMENT = auto()


class Failure(Enum):
    def __bool__(self) -> bool:
        raise TypeError("match failure or inspect the complete result explicitly")

    INPUT = auto()
    BUSY = auto()
    OUTPUT = auto()


@dataclass(frozen=True)
class Limits:
    input_s: float
    lane_s: float
    verify_s: float
    replacement_s: float
    commit_s: float
    minimum_s: float
    retry_s: float

    def __post_init__(self) -> None:
        if not all(isfinite(x) and x > 0 for x in vars(self).values()):
            raise ValueError("invalid budget")

    def window(self, stage: Stage) -> tuple[float, float, Failure]:
        remaining = self.commit_s + self.replacement_s
        match stage:
            case Stage.INPUT:
                return self.input_s, remaining + self.verify_s, Failure.INPUT
            case Stage.LANE:
                return self.lane_s, 0, Failure.BUSY
            case Stage.VERIFY:
                return self.verify_s, remaining, Failure.OUTPUT
            case Stage.REPLACEMENT:
                return self.replacement_s, self.commit_s, Failure.OUTPUT


async def assess(
    stage: Stage,
    client: LLMClient,
    budget: ReplyBudget,
    limits: Limits,
    *,
    data: Mapping[str, object],
    lists: ClosedLists,
) -> CallResult | Failure:
    """Enter at stage start. X13 follows the incomplete stage, including the busy lane."""
    cap, reserve, failure = limits.window(stage)
    left = budget.time_left()
    allowance = min(cap, left - reserve)
    if not isfinite(left) or allowance < limits.minimum_s:
        return failure
    call = Call.A if stage in (Stage.INPUT, Stage.LANE) else Call.D
    loop = asyncio.get_running_loop()
    end = loop.time() + allowance
    try:
        async with asyncio.timeout_at(end):
            result = await client.run(
                call,
                data=data,
                lists=lists,
                budget=budget,
                time_limit_s=allowance,
                min_retry_s=limits.retry_s,
            )
    except TimeoutError:
        return failure
    if (
        not isinstance(result, CallResult)
        or loop.time() >= end
        or budget.time_left() <= left - allowance
    ):
        return failure
    return result
