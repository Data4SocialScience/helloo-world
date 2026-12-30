"""F02-A10, F02-A23, D51 open-prompt tap and free-text attachment tests."""
# ruff: noqa: RUF001 - Urdu punctuation and letters in test strings are intentional.

from __future__ import annotations

from datetime import timedelta

import pytest

from app.understanding.prompts_reply import (
    FreeTextPromptProposal,
    OpenPrompt,
    PromptOption,
    TapReply,
    resolve_prompt_reply,
)
from app.understanding.types import Declined, FactOrigin, Known, Unclear
from tests.understanding.conftest import (
    CHILD_BEE_ID,
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    PROMPT_ID,
    QUESTION_VER_SETTING,
)


def _setting_prompt() -> OpenPrompt:
    return OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="setting",
        question_version_id=QUESTION_VER_SETTING,
        options=(
            PromptOption("opt_home", "home"),
            PromptOption("opt_school", "school"),
        ),
        expires_at=NOW + timedelta(minutes=30),
        asked_at=NOW,
    )


def test_F02_A10_F02_AC21_F03_AC11_tap_reply_attaches_directly_without_model() -> None:
    res = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=TapReply(PROMPT_ID, "opt_home"),
        free_text_proposal=None,
        message="",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert res.status == "answered"
    assert res.fact_key == "setting"
    assert isinstance(res.fact_state, Known)
    assert res.fact_state.value == "home"
    assert res.fact_state.origin is FactOrigin.PROMPTED_TAP
    assert res.fact_state.is_answered_question is True


def test_F03_AC24_tap_skip_records_declined_with_no_fact() -> None:
    res = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=TapReply(PROMPT_ID, "declined"),
        free_text_proposal=None,
        message="",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert res.status == "declined"
    assert res.fact_key == "setting"
    assert isinstance(res.fact_state, Declined)


@pytest.mark.parametrize(
    ("message", "span", "expected_val"),
    [
        ("Mostly at home.", "at home", "home"),
        ("گھر پر ہوتا ہے۔", "گھر پر", "home"),
        ("School mein hota hai.", "School mein", "school"),
    ],
)
def test_F02_A10_free_text_reply_requires_verified_span_and_reviewed_option(
    message: str, span: str, expected_val: str
) -> None:
    res = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=None,
        free_text_proposal=FreeTextPromptProposal("answers_option", f"opt_{expected_val}", span),
        message=message,
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert res.status == "answered"
    assert isinstance(res.fact_state, Known)
    assert res.fact_state.value == expected_val
    assert res.fact_state.origin is FactOrigin.PROMPTED_TEXT
    assert res.fact_state.span is not None


def test_F02_A10_free_text_with_unverified_span_or_ambiguous_requests_confirmation() -> None:
    bad_span = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=None,
        free_text_proposal=FreeTextPromptProposal("answers_option", "opt_home", "fabricated words"),
        message="Sometimes both places.",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert bad_span.status == "needs_confirmation"
    assert isinstance(bad_span.fact_state, Unclear)

    ambiguous = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=None,
        free_text_proposal=FreeTextPromptProposal("ambiguous", None, "both places"),
        message="Sometimes both places.",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert ambiguous.status == "needs_confirmation"
    assert isinstance(ambiguous.fact_state, Unclear)


def test_F02_A23_switching_child_prevents_answering_previous_child_prompt() -> None:
    res = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_BEE_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=None,
        free_text_proposal=FreeTextPromptProposal("answers_option", "opt_home", "at home"),
        message="At home.",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert res.status == "ignored_wrong_child"
    assert res.fact_state is None


def test_F02_A10_expired_prompt_cannot_accept_tap_or_text() -> None:
    res = resolve_prompt_reply(
        open_prompt=_setting_prompt(),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW + timedelta(hours=2),
        tap=TapReply(PROMPT_ID, "opt_home"),
        free_text_proposal=None,
        message="",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert res.status == "invalid_or_expired_tap"
    assert res.fact_state is None
