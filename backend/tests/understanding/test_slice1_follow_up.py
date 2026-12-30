"""The follow-up to #48: the recheck's minors 1, 2, 5, 6 and three nits.

SYNTHETIC only, with a fake reader: nothing here shows how well a real model
understands parents.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.tasks import Task
from app.understanding.prompts_reply import FreeTextPromptProposal, TapReply
from app.understanding.types import FactOrigin, Known, evaluate_condition_fact
from tests.understanding.conftest import NOW, PROMPT_ID, QUESTION_VER_HARM
from tests.understanding.test_slice1_last_fixes import _behaviour
from tests.understanding.test_slice1_second_fixes import (
    HARM,
    _effect,
    _fake,
    _go,
    _harm_field,
    _prompt,
    _resolve,
    _service,
    _state,
)

SECOND = timedelta(seconds=1)


# --- Minor 1: a question about how to handle a behaviour keeps the behaviour ---------


def test_minor1_the_prompt_keeps_behaviours_in_help_questions() -> None:
    prompt = load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True).get(Task.EXTRACT_MOMENT)
    assert prompt.version == "v003"
    assert "a question whether something happened" in prompt.body
    assert 'asks how to handle is "parent_observed"' in prompt.body


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("Why does he keep hitting his sister?", "hitting his sister"),
        ("How do I stop her biting?", "biting"),
    ],
)
def test_minor1_the_code_keeps_a_behaviour_asked_about(message: str, span: str) -> None:
    assert isinstance(_behaviour(message, span), Known)


# --- Minor 2: a question stamped in the future -----------------------------------------


def test_minor2_a_safe_answer_to_a_future_question_is_refused() -> None:
    future = _prompt(asked_at=NOW + SECOND)
    tapped = _resolve(open_prompt=future, tap=TapReply(PROMPT_ID, "opt_no"))
    typed = _resolve(
        open_prompt=future,
        free_text_proposal=FreeTextPromptProposal("answers_option", "opt_no", "nahi"),
        message="nahi",
    )
    skipped = _resolve(open_prompt=future, tap=TapReply(PROMPT_ID, "declined"))
    for res in (tapped, typed, skipped):
        assert res.status == "stale_question"
        assert res.fact_state is None


def test_minor2_a_yes_to_a_future_question_still_counts_as_a_concern() -> None:
    res = _resolve(open_prompt=_prompt(asked_at=NOW + SECOND), tap=TapReply(PROMPT_ID, "opt_yes"))
    assert res.status == "answered"


def test_nit_a_question_put_at_the_same_instant_as_newer_words_is_refused() -> None:
    res = _resolve(
        open_prompt=_prompt(asked_at=NOW - SECOND),
        latest_words_before=NOW - SECOND,
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert res.status == "stale_question"


# --- Nit: household information never answers a safety question ------------------------


def test_nit_a_household_value_never_opens_a_card_held_for_safety() -> None:
    state = Known(False, FactOrigin.PROFILE_OR_HOUSEHOLD, question_version_id=QUESTION_VER_HARM)
    outcome = evaluate_condition_fact(state, HARM, latest_words_at=NOW)
    assert outcome.card_effect == "hold_needs_question"


# --- Minor 5 and 6: the words the recheck names ----------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "he was not really hurt",
        "she didn't bleed a lot",
        "only slightly hurt, not deep",
        "halki si chot, khoon nahi",
        "no real major damage",
        "the cut is not deep",
    ],
)
def test_minor6_a_denied_degree_is_still_a_possible_concern(message: str) -> None:
    fake = _fake(mention="possible", fields=[_harm_field(message, False, polarity="negated")])
    result = _go(_service(fake), message, None)
    assert _effect(result.updated_incident_memory) == "exclude"


@pytest.mark.parametrize(
    "word", ["choti", "apa", "آپی", "chhotu", "bhaiya", "cousin", "my kids", "the two of them"]
)
def test_minor5_more_family_words_ask_which_child(word: str) -> None:
    message = f"{word} got hurt"
    fake = _fake(mention="possible", fields=[_harm_field(message)])
    result = _go(_service(fake), message, None)
    assert result.ask_which_child_for_concern
    assert _state(result.updated_incident_memory) is not None


# --- Nit: "never once seen him" is a denial --------------------------------------------


@pytest.mark.parametrize("message", ["I have never once seen him steal money"])
def test_nit_a_behaviour_never_seen_is_not_recorded(message: str) -> None:
    state: Any = _behaviour(message, "steal money")
    assert not isinstance(state, Known)
