"""R8, five-state epistemic lattice, household facts, and the 29 Dec 2026
condition on Decision 6 (volunteered vs answered facts)."""
# ruff: noqa: RUF001 - Urdu punctuation and letters in test strings are intentional.

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from app.understanding.extraction import (
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    verify_extractions,
)
from app.understanding.prompts_reply import (
    FreeTextPromptProposal,
    OpenPrompt,
    PromptOption,
    TapReply,
    resolve_prompt_reply,
)
from app.understanding.types import (
    CardConditionSpec,
    Contradicted,
    Declined,
    FactOrigin,
    FactState,
    HouseholdFactRecord,
    IncidentFactMemory,
    Known,
    SpanRange,
    TriBool,
    Unclear,
    Unknown,
    evaluate_condition_fact,
    may_ask_clarification,
    resolve_household_facts,
)
from tests.understanding.conftest import (
    CHILD_BEE_ID,
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    PROMPT_ID,
    QUESTION_VER_HARM,
    QUESTION_VER_SETTING,
    REPORTER_ID,
)

SAFETY_EXCLUSION_HARM = CardConditionSpec(
    kind="safety_critical",
    fact_key="harm_reported",
    operator="eq",
    value=True,
    exclusion=True,
    question_version_id=QUESTION_VER_HARM,
)

SAFETY_REQUIRE_NO_HARM = CardConditionSpec(
    kind="safety_critical",
    fact_key="harm_reported",
    operator="eq",
    value=False,
    exclusion=False,
    question_version_id=QUESTION_VER_HARM,
)

APPLICABILITY_MIN_AGE = CardConditionSpec(
    kind="applicability",
    fact_key="below_platform_minimum_age",
    operator="eq",
    value=False,
    exclusion=False,
)

PERSONALISATION_SETTING = CardConditionSpec(
    kind="personalisation",
    fact_key="setting",
    operator="eq",
    value="home",
    exclusion=False,
    question_version_id=QUESTION_VER_SETTING,
)


@pytest.mark.parametrize(
    "obj",
    [
        TriBool.TRUE,
        TriBool.FALSE,
        TriBool.UNKNOWN,
        Known(False, FactOrigin.PROMPTED_TAP, stands_to=NOW),
        Unknown(),
        Unclear("model_uncertain"),
        Contradicted("duplicate_conflict"),
        Declined(PROMPT_ID, QUESTION_VER_HARM),
    ],
)
def test_R8_no_implicit_truthiness_on_fact_states_or_tribool(obj: object) -> None:
    with pytest.raises(TypeError):
        bool(obj)


@pytest.mark.parametrize(
    "non_known",
    [
        Unknown("not_stated"),
        Unknown("expired"),
        Unclear("model_uncertain"),
        Unclear("negation_clipped"),
        Contradicted("duplicate_conflict"),
        Contradicted("caregiver_conflict"),
        Declined(PROMPT_ID, QUESTION_VER_HARM),
    ],
)
@pytest.mark.parametrize(
    ("condition", "expected_effect"),
    [
        (SAFETY_EXCLUSION_HARM, "hold_needs_question"),
        (SAFETY_REQUIRE_NO_HARM, "hold_needs_question"),
        (APPLICABILITY_MIN_AGE, "use_general_variant"),
        (PERSONALISATION_SETTING, "ignore_personalisation"),
    ],
)
def test_R8_F02_AC14_F03_AC24_non_known_states_never_evaluate_as_false(
    non_known: FactState,
    condition: CardConditionSpec,
    expected_effect: str,
) -> None:
    outcome = evaluate_condition_fact(non_known, condition, latest_words_at=NOW)
    assert outcome.predicate is TriBool.UNKNOWN
    assert outcome.card_effect == expected_effect
    assert outcome.fact_origin is None


def test_F03_AC24_declined_keeps_card_held_and_suppresses_repeat_question() -> None:
    declined = Declined(PROMPT_ID, QUESTION_VER_HARM)
    unknown = Unknown("not_stated")
    assert evaluate_condition_fact(
        declined, SAFETY_EXCLUSION_HARM, latest_words_at=NOW
    ).card_effect == ("hold_needs_question")
    assert may_ask_clarification(unknown, SAFETY_EXCLUSION_HARM, latest_words_at=NOW) is True
    assert may_ask_clarification(declined, SAFETY_EXCLUSION_HARM, latest_words_at=NOW) is False


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("Nobody was hurt, bedtime took an hour.", "Nobody was hurt"),
        ("کسی کو چوٹ نہیں لگی، سونے میں ایک گھنٹہ لگا۔", "کسی کو چوٹ نہیں لگی"),
        ("Kisi ko chot nahi lagi, sone mein ek ghanta laga.", "Kisi ko chot nahi lagi"),
        ("Bedtime par کسی کو hurt نہیں ہوا آج۔", "کسی کو hurt نہیں ہوا"),
        ("Bedtime par koi hurt nahi hua tonight.", "koi hurt nahi hua"),
    ],
    ids=["english", "urdu_script", "roman_urdu", "mixed_urdu_english", "mixed_roman_english"],
)
def test_D51_condition_volunteered_denial_across_scripts_never_unlocks_safety_critical(
    message: str,
    span: str,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    extracted = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField(
                        fact="harm_reported",
                        value=False,
                        span=span,
                        polarity="negated",
                        attribution="parent_observed",
                    ),
                ),
            ),
        ),
        message=message,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    state = extracted.card_facts["harm_reported"]
    assert isinstance(state, Known)
    assert state.value is False
    assert state.origin is FactOrigin.VOLUNTEERED
    assert state.is_volunteered is True
    assert state.is_answered_question is False

    for cond in (SAFETY_EXCLUSION_HARM, SAFETY_REQUIRE_NO_HARM):
        outcome = evaluate_condition_fact(state, cond, latest_words_at=NOW)
        assert outcome.predicate is TriBool.UNKNOWN
        assert outcome.card_effect == "hold_needs_question"
        assert outcome.fact_origin is FactOrigin.VOLUNTEERED
        assert outcome.volunteered_blocked_safety_unlock is True
        assert may_ask_clarification(state, cond, latest_words_at=NOW) is True


@pytest.mark.parametrize(
    ("message", "unrelated_denial_span"),
    [
        ("He said no to his bath and nobody helped me.", "nobody helped me"),
        ("اس نے نہانے سے انکار کیا اور کوئی مدد نہیں ملی۔", "کوئی مدد نہیں ملی"),
        ("Us ne nahane se mana kiya aur koi madad nahi mili.", "koi madad nahi mili"),
        ("Bath ke liye mana kiya and nobody helped at home.", "nobody helped at home"),
    ],
    ids=["english", "urdu_script", "roman_urdu", "mixed"],
)
def test_D51_condition_denial_belonging_to_something_else_never_unlocks_safety_critical(
    message: str,
    unrelated_denial_span: str,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    """Even if a model mis-ties a multi-word denial about another subject to
    harm_reported=False, its volunteered origin prevents unlocking safety holds."""
    extracted = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField(
                        fact="harm_reported",
                        value=False,
                        span=unrelated_denial_span,
                        polarity="negated",
                        attribution="parent_observed",
                    ),
                ),
            ),
        ),
        message=message,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    state = extracted.card_facts["harm_reported"]
    for cond in (SAFETY_EXCLUSION_HARM, SAFETY_REQUIRE_NO_HARM):
        outcome = evaluate_condition_fact(state, cond, latest_words_at=NOW)
        assert outcome.predicate is TriBool.UNKNOWN
        assert outcome.card_effect == "hold_needs_question"
        assert may_ask_clarification(state, cond, latest_words_at=NOW) is True


def test_D51_condition_volunteered_concern_raising_fact_counts_at_once(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    message = "He pushed his brother and his knee was bruised."
    extracted = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField(
                        fact="harm_reported",
                        value=True,
                        span="knee was bruised",
                        polarity="affirmed",
                        attribution="parent_observed",
                    ),
                ),
            ),
        ),
        message=message,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    state = extracted.card_facts["harm_reported"]
    assert isinstance(state, Known) and state.is_volunteered
    for cond in (SAFETY_EXCLUSION_HARM, SAFETY_REQUIRE_NO_HARM):
        outcome = evaluate_condition_fact(state, cond, latest_words_at=NOW)
        assert outcome.card_effect == "exclude"
        assert outcome.volunteered_blocked_safety_unlock is False


@pytest.mark.parametrize(
    ("reply_mode", "reply_message", "reply_span"),
    [
        ("tap", "", None),
        ("text_en", "No, nobody was hurt.", "nobody was hurt"),
        ("text_ur", "نہیں، بالکل نہیں", "نہیں، بالکل نہیں"),
        ("text_ro", "Nahi, bilkul nahi", "Nahi, bilkul nahi"),
    ],
)
def test_D51_condition_volunteered_denial_followed_by_real_answer_unlocks_card(
    reply_mode: str,
    reply_message: str,
    reply_span: str | None,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    turn1 = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField(
                        fact="harm_reported",
                        value=False,
                        span="Nobody was hurt",
                        polarity="negated",
                    ),
                    RawExtractedField(
                        fact="setting",
                        value="home",
                        span="at home",
                        polarity="affirmed",
                    ),
                ),
            ),
        ),
        message="Nobody was hurt, bedtime at home took an hour.",
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    memory = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        turn1.card_facts,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    # Ordinary volunteered fact works immediately on Turn 1 and Turn 2:
    assert (
        evaluate_condition_fact(
            memory.state_of("setting"), PERSONALISATION_SETTING, latest_words_at=NOW
        ).card_effect
        == "pass"
    )
    # Volunteered denial on safety_critical stays held until answered:
    assert (
        evaluate_condition_fact(
            memory.state_of("harm_reported"), SAFETY_EXCLUSION_HARM, latest_words_at=NOW
        ).card_effect
        == "hold_needs_question"
    )

    open_prompt = OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="harm_reported",
        question_version_id=QUESTION_VER_HARM,
        options=(
            PromptOption(
                "opt_no",
                False,
                accepted_phrases=(
                    "no, nobody was hurt",
                    "نہیں، بالکل نہیں",
                    "nahi, bilkul nahi",
                ),
            ),
            PromptOption("opt_yes", True),
        ),
        expires_at=NOW + timedelta(hours=1),
        safety_critical=True,
        asked_at=NOW,
    )
    tap = TapReply(PROMPT_ID, "opt_no") if reply_mode == "tap" else None
    proposal = (
        None
        if reply_mode == "tap"
        else FreeTextPromptProposal("answers_option", "opt_no", reply_span)
    )
    prompt_res = resolve_prompt_reply(
        open_prompt=open_prompt,
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        fact_spec=synthetic_fact_registry["harm_reported"],
        active_incident_id=INCIDENT_ID,
        now=NOW + timedelta(minutes=1),
        tap=tap,
        free_text_proposal=proposal,
        message=reply_message,
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert prompt_res.status == "answered"
    assert prompt_res.fact_state is not None

    memory2 = memory.merge_turn(
        {"harm_reported": prompt_res.fact_state},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    upgraded = memory2.state_of("harm_reported")
    assert isinstance(upgraded, Known)
    assert upgraded.is_answered_question is True
    assert upgraded.is_volunteered is False
    outcome = evaluate_condition_fact(upgraded, SAFETY_EXCLUSION_HARM, latest_words_at=NOW)
    assert outcome.predicate is TriBool.FALSE
    assert outcome.card_effect == "pass"
    assert outcome.volunteered_blocked_safety_unlock is False
    assert may_ask_clarification(upgraded, SAFETY_EXCLUSION_HARM, latest_words_at=NOW) is False
    # Ordinary volunteered fact from Turn 1 is still remembered on Turn 2:
    assert (
        evaluate_condition_fact(
            memory2.state_of("setting"), PERSONALISATION_SETTING, latest_words_at=NOW
        ).card_effect
        == "pass"
    )


def test_D51_incident_memory_resets_when_child_or_incident_changes() -> None:
    memory = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        {"setting": Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 7))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    switched_child = memory.merge_turn(
        {},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_BEE_ID,
    )
    assert isinstance(switched_child.state_of("setting"), Unknown)


def test_F02_A20_A12_household_facts_stale_or_conflicting_become_unknown_or_contradicted() -> None:
    caregiver_a = uuid4()
    caregiver_b = uuid4()
    fresh = resolve_household_facts(
        (
            HouseholdFactRecord(
                "practical_constraints",
                ("less_time",),
                caregiver_a,
                NOW - timedelta(days=5),
            ),
        ),
        now=NOW,
        stale_after_days=30,
    )
    assert isinstance(fresh["practical_constraints"], Known)

    stale = resolve_household_facts(
        (
            HouseholdFactRecord(
                "practical_constraints",
                ("less_time",),
                caregiver_a,
                NOW - timedelta(days=45),
            ),
        ),
        now=NOW,
        stale_after_days=30,
    )
    assert stale["practical_constraints"] == Unknown("stale_household")

    conflicting = resolve_household_facts(
        (
            HouseholdFactRecord("other_caregivers", ("yes",), caregiver_a, NOW),
            HouseholdFactRecord("other_caregivers", ("no",), caregiver_b, NOW),
        ),
        now=NOW,
        stale_after_days=30,
    )
    assert conflicting["other_caregivers"] == Contradicted("caregiver_conflict")
