"""The per-reply retry budget and deadline."""

from __future__ import annotations

import time
from collections.abc import Callable

from app.llm.tasks import Call

# DECISION_PENDING: D35 - which calls may use the single retry per reply.
# Approved by the founder for building on 29 Dec 2026: reserved for safety
# checks (calls A and D); engineering lead confirms before launch. Switching to
# "any call, first come" is this one line: frozenset(Call).
RETRY_CALLS: frozenset[Call] = frozenset({Call.A, Call.D})


class ReplyBudget:
    """One per reply, shared by its calls. `deadline_s` is the time left for the
    whole reply when the budget is created."""

    def __init__(self, deadline_s: float, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ends_at = clock() + deadline_s
        self.retry_used = False

    def time_left(self) -> float:
        return self._ends_at - self._clock()

    def may_retry(self, call: Call) -> bool:
        """Whether the policy gives this call a retry at all."""
        return call in RETRY_CALLS

    def take_retry(self, call: Call) -> bool:
        """True once per reply, for a call named in RETRY_CALLS."""
        if self.retry_used or not self.may_retry(call):
            return False
        self.retry_used = True
        return True
