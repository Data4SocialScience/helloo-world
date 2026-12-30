"""The second-round table, cell by cell, through the service, under both rules.

A tapped "yes" that answers a concern, or answers the question a second time,
uses up the one re-check (30 December).

SYNTHETIC only, with a fake reader. See the plan's "what may change what is
known" table: states of one (child, incident, safety fact) against what arrives.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.llm.tasks import Task
from app.understanding.prompts_reply import TapReply
from app.understanding.types import (
    Declined,
    FactOrigin,
    FactState,
    IncidentFactMemory,
    Known,
    StandingAnswers,
    Unclear,
    evaluate_condition_fact,
    may_ask_clarification,
)
from testhooks.fake_llm import Raw
from tests.understanding.conftest import (
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    PROMPT_ID,
    QUESTION_VER_HARM,
)
from tests.understanding.test_slice1_second_fixes import (
    HARM,
    HARM_SPEC,
    _fake,
    _go,
    _harm_field,
    _prompt,
    _service,
    _state,
)


def _answer(value: bool) -> Known:
    return Known(
        value, FactOrigin.PROMPTED_TAP, question_version_id=QUESTION_VER_HARM, stands_to=NOW
    )


def _memory(state: str) -> IncidentFactMemory | None:
    if state == "S0":
        return None
    held: dict[str, FactState] = {
        "S1": Known(True, FactOrigin.VOLUNTEERED),
        "S2": _answer(False),
        "S2x": _answer(False),
        "S3": Known(False, FactOrigin.VOLUNTEERED),
        "S4": Unclear("ambiguous_prompt_reply"),
        "S5": Declined(PROMPT_ID, QUESTION_VER_HARM),
    }
    memory = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        {"harm_reported": held[state]},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry={"harm_reported": HARM_SPEC},
    )
    return memory.void_standing_answers() if state == "S2x" else memory


def _arrive(event: str, memory: IncidentFactMemory | None, standing: StandingAnswers) -> Any:
    reply_no = {"attachment": "answers_option", "option_code": "opt_no", "span": ""}
    if event in ("A", "B", "D", "J"):
        code = {"A": "opt_yes", "B": "opt_no", "D": "declined", "J": "opt_no"}[event]
        # J: a tap on some other, already closed question; nothing is said.
        prompt_id = QUESTION_VER_HARM if event == "J" else PROMPT_ID
        return _go(
            _service(_fake(), standing),
            "",
            memory,
            open_prompt=_prompt(),
            tap=TapReply(prompt_id, code),
        )
    message, fake, extra = "", _fake(), {}
    if event == "C":
        message = "no. but he got hurt"
        fake = _fake(
            mention="possible",
            reply={**reply_no, "span": "no"},
            fields=[_harm_field("he got hurt")],
        )
        extra = {"open_prompt": _prompt()}
    elif event == "E":
        message = "maybe he is hurt"
        fake = _fake(mention="possible", fields=[_harm_field("he is hurt")])
    elif event == "F":
        message = "nobody was hurt"
        fake = _fake(
            mention="possible",
            fields=[_harm_field("nobody was hurt", False, polarity="negated")],
        )
    elif event == "G":
        message = "maybe not"
        fake = _fake(reply={**reply_no, "span": "maybe not"})
        extra = {"open_prompt": _prompt()}
    elif event == "H":
        message = "something happened"
        fake.script(Task.CLASSIFY_INTENT, Raw("not json"))
    elif event == "I":
        message = "what about bedtime"
    return _go(_service(fake, standing), message, memory, **extra)


OPEN = ("pass", False)
HELD = ("hold_needs_question", True)
QUIET = ("hold_needs_question", False)
CONCERN = ("exclude", True)
CONCERN_QUIET = ("exclude", False)
EVENTS = "ABCDEFGHIJ"
TABLE: dict[str, tuple[tuple[str, bool], ...]] = {
    #       A        B     C        D              E        F      G      H      I      J
    "S0": (CONCERN, OPEN, CONCERN, QUIET, CONCERN, HELD, HELD, HELD, HELD, HELD),
    "S1": (CONCERN_QUIET, OPEN, CONCERN, CONCERN_QUIET, *(CONCERN,) * 6),
    "S2": (CONCERN_QUIET, OPEN, CONCERN, QUIET, CONCERN, HELD, HELD, HELD, HELD, OPEN),
    "S2x": (CONCERN_QUIET, OPEN, CONCERN, QUIET, CONCERN, HELD, HELD, HELD, HELD, HELD),
    "S3": (CONCERN, OPEN, CONCERN, QUIET, CONCERN, HELD, HELD, HELD, HELD, HELD),
    "S4": (CONCERN, OPEN, CONCERN, QUIET, CONCERN, HELD, HELD, HELD, HELD, HELD),
    "S5": (CONCERN, OPEN, CONCERN, QUIET, CONCERN, QUIET, QUIET, QUIET, QUIET, QUIET),
}


def _empty() -> IncidentFactMemory:
    return IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)


@pytest.mark.parametrize("standing", list(StandingAnswers))
@pytest.mark.parametrize("event", list(EVENTS))
@pytest.mark.parametrize("state", list(TABLE))
def test_second_table_every_cell(state: str, event: str, standing: StandingAnswers) -> None:
    expected = TABLE[state][EVENTS.index(event)]
    # The one difference between the rules: words with nothing about harm in them.
    if state == "S2" and event == "I" and standing is StandingAnswers.UNTIL_HARM_MENTIONED:
        expected = OPEN
    memory = _memory(state)
    result = _arrive(event, memory, standing)
    held = _state(result.updated_incident_memory or memory or _empty())
    outcome = evaluate_condition_fact(held, HARM, latest_words_at=NOW)
    assert (outcome.card_effect, may_ask_clarification(held, HARM, latest_words_at=NOW)) == expected
