"""Shared helpers for the T5 tests. Synthetic data only; no parenting advice and
no clinical values: every code below is made up."""

from __future__ import annotations

import asyncio
import json
import socket
from asyncio import base_events, proactor_events, selector_events
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest

from app.llm.budget import ReplyBudget
from app.llm.client import CallResult, LLMClient
from app.llm.failures import CallFailed
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.schemas import ClosedLists
from app.llm.tasks import CALL_TASKS, Call, Task
from app.llm.transport import Transport, TransportRequest
from testhooks.fake_llm import FakeLLM, Step


class NetworkUsed(AssertionError):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """T5-01: any outgoing connection fails the test, even one whose error the
    code under test catches. asyncio's own local socket pair is allowed."""
    attempts: list[str] = []
    in_socketpair = [False]
    real_connect = socket.socket.connect
    real_socketpair = socket.socketpair

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        attempts.append("connection")
        raise NetworkUsed("outgoing connection attempted")

    def connect(sock: socket.socket, address: Any) -> None:
        if in_socketpair[0]:
            real_connect(sock, address)
            return
        refuse()

    def socketpair(*args: Any, **kwargs: Any) -> Any:
        in_socketpair[0] = True
        try:
            return real_socketpair(*args, **kwargs)
        finally:
            in_socketpair[0] = False

    monkeypatch.setattr(socket, "socketpair", socketpair)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket.socket, "sendto", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(base_events.BaseEventLoop, "create_connection", refuse)
    monkeypatch.setattr(base_events.BaseEventLoop, "create_datagram_endpoint", refuse)
    monkeypatch.setattr(proactor_events.BaseProactorEventLoop, "sock_connect", refuse)
    monkeypatch.setattr(selector_events.BaseSelectorEventLoop, "sock_connect", refuse)
    yield attempts
    assert not attempts, "outgoing connection attempted"


LISTS = ClosedLists(
    tiers=frozenset({"tier_none", "tier_x"}),
    rule_ids=frozenset({"rule_1", "rule_2"}),
    trigger_codes=frozenset({"trigger_1"}),
    resolution_options=frozenset({"option_1"}),
    intents=frozenset({"intent_1", "intent_2"}),
    prompt_options=frozenset({"opt_1"}),
    facts=frozenset({"box_colour", "shelf_count"}),
    child_refs=frozenset({"child_1"}),
    event_types=frozenset({"event_1"}),
    card_ids=frozenset({"card_1", "card_2"}),
    claim_ids=frozenset({"claim_1"}),
)

MESSAGE = "The blue box is on the shelf."

ANSWERS: Mapping[Task, dict[str, Any]] = {
    Task.SAFETY_ASSESS: {
        "tier": "tier_none",
        "rule_ids": [],
        "triggers": [{"code": "trigger_1", "affected": "unknown", "currency": "unclear"}],
        "needs_context": False,
        "resolution": {"option_code": "option_1", "span": "blue box"},
    },
    Task.CLASSIFY_INTENT: {
        "intents": ["intent_1"],
        "language_status": "english",
        "harm_mention": "none",
        "prompt_reply": None,
        "correction": None,
    },
    Task.EXTRACT_MOMENT: {
        "incidents": [
            {
                "entry_type": "challenge",
                "source_label": "parent_noticed",
                "primary_child_ref": None,
                "participants": [],
                "unprofiled_child_mentioned": False,
                "stated_age": None,
                "event_time_span": None,
                "fields": [
                    {
                        "fact": "box_colour",
                        "value": "blue",
                        "span": "blue box",
                        "polarity": "affirmed",
                        "attribution": "parent_observed",
                    },
                    {
                        "fact": "shelf_count",
                        "value": None,
                        "span": None,
                        "polarity": "uncertain",
                        "attribution": "parent_observed",
                    },
                ],
            }
        ],
    },
    Task.PROPOSE_TAGS: {"tags": [{"incident_index": 0, "event_type": "event_1"}]},
    Task.RANK_CARDS: {"order": ["card_2", "card_1"]},
    Task.COMPOSE_REPLY: {
        "blocks": [
            {"kind": "wrapper", "text": "The box was noted.", "claim_ids": []},
            {"kind": "adapted", "text": "The box is blue.", "claim_ids": ["claim_1"]},
        ],
        "question": {"fact": "shelf_count", "text": "How many shelves are there?"},
    },
    Task.VERIFY_REPLY: {
        "passed": False,
        "findings": [{"code": "uncited_advice", "basis": "generated_text", "span": None}],
    },
}


def fake_for(call: Call, **overrides: Step) -> FakeLLM:
    """A fake that answers every task of `call` validly; an override keyed by
    task name replaces that task's script."""
    fake = FakeLLM()
    for task in CALL_TASKS[call]:
        fake.script(task, overrides.get(task.value, ANSWERS[task]))
    return fake


def answer_text(call: Call) -> str:
    """A valid whole answer for `call`, as a provider would send it."""
    return json.dumps({task.value: ANSWERS[task] for task in CALL_TASKS[call]})


class Provider:
    """A transport that does whatever `act` does, for responses and timings
    that FakeLLM never produces."""

    def __init__(self, act: Callable[[TransportRequest], Any]) -> None:
        self.act = act

    async def send(self, request: TransportRequest) -> Any:
        return self.act(request)


def client_for(fake: Transport) -> LLMClient:
    return LLMClient(fake, load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True))


async def arun(
    client: LLMClient,
    call: Call,
    *,
    data: Mapping[str, object] | None = None,
    lists: ClosedLists = LISTS,
    budget: ReplyBudget | None = None,
    time_limit_s: float = 5.0,
    min_retry_s: float = 0.05,
) -> CallResult | CallFailed:
    return await client.run(
        call,
        data={"message": MESSAGE} if data is None else data,
        lists=lists,
        budget=budget if budget is not None else ReplyBudget(30.0),
        time_limit_s=time_limit_s,
        min_retry_s=min_retry_s,
    )


def run(client: LLMClient, call: Call, **kwargs: Any) -> CallResult | CallFailed:
    return asyncio.run(arun(client, call, **kwargs))
