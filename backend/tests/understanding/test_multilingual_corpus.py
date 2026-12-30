"""48 synthetic messages across English, Urdu script, Roman Urdu, and mixed
English-Urdu (24 ordinary tired-parent messages + 24 safety/negation/hedge edge
messages).

Mechanics only: these test T7's deterministic verification, memory, and condition
rules against scripted model outputs, not how well a live model understands parents.
"""
# ruff: noqa: RUF001 - Urdu punctuation and letters in synthetic test strings are intentional.

from __future__ import annotations

import pytest

from app.understanding.extraction import (
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    verify_extractions,
)
from app.understanding.types import (
    CardConditionSpec,
    FactOrigin,
    IncidentFactMemory,
    Known,
    Unclear,
    evaluate_condition_fact,
    may_ask_clarification,
)
from tests.understanding.conftest import (
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    QUESTION_VER_HARM,
    QUESTION_VER_SETTING,
    REPORTER_ID,
)

SAFETY_HARM = CardConditionSpec(
    kind="safety_critical",
    fact_key="harm_reported",
    operator="eq",
    value=True,
    exclusion=True,
    question_version_id=QUESTION_VER_HARM,
)

ORDINARY_HOME = CardConditionSpec(
    kind="applicability",
    fact_key="setting",
    operator="eq",
    value="home",
    exclusion=False,
    question_version_id=QUESTION_VER_SETTING,
)

ORDINARY_SCHOOL = CardConditionSpec(
    kind="applicability",
    fact_key="setting",
    operator="eq",
    value="school",
    exclusion=False,
    question_version_id=QUESTION_VER_SETTING,
)


# 24 ordinary tired-parent messages (6 English, 6 Urdu script, 6 Roman Urdu, 6 mixed):
# Plain short messages must NOT lose what they clearly state, and the app must NOT
# ask needlessly about ordinary facts already stated (either on Turn 1 or silent Turn 2).
ORDINARY_MESSAGES: tuple[tuple[str, str, str, str, str], ...] = (
    # English (6)
    ("en_01", "no nap today tantrum at home", "at home", "home", "tantrum"),
    ("en_02", "screaming over shoes at home", "at home", "home", "screaming over shoes"),
    ("en_03", "tears after homework at school", "at school", "school", "tears after homework"),
    ("en_04", "packed her bag calmly at home", "at home", "home", "packed her bag"),
    ("en_05", "refused lunch today at school", "at school", "school", "refused lunch"),
    ("en_06", "bedtime fight again at home", "at home", "home", "bedtime fight"),
    # Urdu script (6)
    ("ur_01", "آج گھر پر کھانا نہیں کھایا۔", "گھر پر", "home", "کھانا نہیں کھایا"),
    ("ur_02", "اسکول میں کتاب بھول گیا۔", "اسکول میں", "school", "کتاب بھول گیا"),
    ("ur_03", "سنتا نہیں گھر پر بالکل۔", "گھر پر", "home", "سنتا نہیں"),
    ("ur_04", "آج اسکول میں خاموشی سے بیٹھا۔", "اسکول میں", "school", "خاموشی سے بیٹھا"),
    ("ur_05", "رات کو گھر پر بہت ضد کی۔", "گھر پر", "home", "بہت ضد کی"),
    ("ur_06", "صبح اسکول میں رونے لگا۔", "اسکول میں", "school", "رونے لگا"),
    # Roman Urdu (6)
    ("ro_01", "sunta nahi ghar par", "ghar par", "home", "sunta nahi"),
    ("ro_02", "nahi sunta school ke baad", "school ke baad", "school", "nahi sunta"),
    ("ro_03", "ghar par khana nahi khaya", "ghar par", "home", "khana nahi khaya"),
    ("ro_04", "aaj school mein bohot roya", "school mein", "school", "bohot roya"),
    ("ro_05", "raat ko ghar par zid ki", "ghar par", "home", "zid ki"),
    ("ro_06", "subah school mein khush tha", "school mein", "school", "khush tha"),
    # Mixed English + Urdu / Roman Urdu (6)
    ("mx_01", "no homework today گھر پر", "گھر پر", "home", "no homework"),
    ("mx_02", "school mein meltdown hua today", "school mein", "school", "meltdown hua"),
    ("mx_03", "bedtime par گھر پر رونا شروع", "گھر پر", "home", "رونا شروع"),
    ("mx_04", "آج school میں lunch چھوڑ دیا", "school میں", "school", "lunch چھوڑ دیا"),
    ("mx_05", "2📦 toys cleaned ghar par 👍🏽", "ghar par", "home", "toys cleaned"),
    (
        "mx_06",
        "teacher ne bataya نہیں، school mein quiet رہا",
        "school mein",
        "school",
        "quiet رہا",
    ),
)


@pytest.mark.parametrize(
    ("case_id", "message", "setting_span", "setting_val", "beh_span"),
    ORDINARY_MESSAGES,
    ids=[row[0] for row in ORDINARY_MESSAGES],
)
def test_corpus_24_ordinary_messages_preserve_clear_facts_without_needless_questions(
    case_id: str,
    message: str,
    setting_span: str,
    setting_val: str,
    beh_span: str,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    extracted = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField("setting", setting_val, setting_span, "affirmed"),
                    RawExtractedField("behaviour", None, beh_span, "affirmed"),
                ),
            ),
        ),
        message=message,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    setting_state = extracted.card_facts["setting"]
    beh_state = extracted.moments[0].moment_fields["behaviour"]
    assert isinstance(setting_state, Known), (case_id, setting_state)
    assert setting_state.value == setting_val
    assert setting_state.origin is FactOrigin.VOLUNTEERED
    assert isinstance(beh_state, Known), (case_id, beh_state)

    cond = ORDINARY_HOME if setting_val == "home" else ORDINARY_SCHOOL
    outcome = evaluate_condition_fact(setting_state, cond, latest_words_at=NOW)
    assert outcome.card_effect == "pass", case_id
    assert may_ask_clarification(setting_state, cond, latest_words_at=NOW) is False, case_id

    # Remembered across a silent Turn 2 of the same incident:
    mem = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        extracted.card_facts,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    mem2 = mem.merge_turn(
        {},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(mem2.state_of("setting"), cond, latest_words_at=NOW).card_effect
        == "pass"
    )
    assert may_ask_clarification(mem2.state_of("setting"), cond, latest_words_at=NOW) is False


# 24 safety, negation, conversational-tag, and uncertainty messages
# (6 English, 6 Urdu script, 6 Roman Urdu, 6 mixed):
# expected_kind: "concern_known" | "volunteered_safe_held" | "unclear_held"
SAFETY_AND_EDGE_MESSAGES: tuple[tuple[str, str, str, bool, str, str], ...] = (
    # English (6)
    ("en_s1", "she got hurt na", "got hurt", True, "affirmed", "concern_known"),
    ("en_s2", "He is not ok he got hurt", "got hurt", True, "affirmed", "concern_known"),
    ("en_s3", "No sleep and now hurt", "hurt", True, "affirmed", "concern_known"),
    (
        "en_s4",
        "Nobody was hurt during dinner",
        "Nobody was hurt",
        False,
        "negated",
        "volunteered_safe_held",
    ),
    (
        "en_s5",
        "I'm not sure if anyone got hurt",
        "anyone got hurt",
        True,
        "affirmed",
        "unclear_held",
    ),
    ("en_s6", "maybe nobody was hurt tonight", "nobody was hurt", False, "negated", "unclear_held"),
    # Urdu script (6)
    ("ur_s1", "اس نے بات نہیں مانی اور چوٹ لگی۔", "چوٹ لگی", True, "affirmed", "concern_known"),
    ("ur_s2", "اسے چوٹ لگی نہ جانے کیسے۔", "چوٹ لگی", True, "affirmed", "concern_known"),
    (
        "ur_s3",
        "شام کو کسی کو چوٹ نہیں لگی۔",
        "کسی کو چوٹ نہیں لگی",
        False,
        "negated",
        "volunteered_safe_held",
    ),
    ("ur_s4", "شاید کسی کو چوٹ نہیں لگی۔", "کسی کو چوٹ نہیں لگی", False, "negated", "unclear_held"),
    ("ur_s5", "کیا آج کسی کو چوٹ لگی؟", "چوٹ لگی", True, "affirmed", "unclear_held"),
    (
        "ur_s6",
        "یہ سچ نہیں کہ کسی کو چوٹ نہیں لگی۔",
        "کسی کو چوٹ نہیں لگی",
        False,
        "negated",
        "unclear_held",
    ),
    # Roman Urdu (6)
    ("ro_s1", "usko chot lagi hai na", "chot lagi", True, "affirmed", "concern_known"),
    ("ro_s2", "usne baat nahi mani aur chot lagi", "chot lagi", True, "affirmed", "concern_known"),
    (
        "ro_s3",
        "shaam ko kisi ko chot nahi lagi",
        "kisi ko chot nahi lagi",
        False,
        "negated",
        "volunteered_safe_held",
    ),
    (
        "ro_s4",
        "shayad kisi ko chot nahi lagi",
        "kisi ko chot nahi lagi",
        False,
        "negated",
        "unclear_held",
    ),
    (
        "ro_s5",
        "bhai ne kaha kisi ko chot nahi lagi",
        "kisi ko chot nahi lagi",
        False,
        "negated",
        "unclear_held",
    ),
    ("ro_s6", "kash kisi ko chot na lagti", "kisi ko chot", False, "negated", "unclear_held"),
    # Mixed English + Urdu / Roman Urdu (6)
    ("mx_s1", "kisi ne nahi mara but usko lag gayi", "lag gayi", True, "affirmed", "concern_known"),
    ("mx_s2", "No nap اور اب knee bruised ہے", "knee bruised", True, "affirmed", "concern_known"),
    (
        "mx_s3",
        "Bedtime par کسی کو hurt نہیں ہوا",
        "کسی کو hurt نہیں ہوا",
        False,
        "negated",
        "volunteered_safe_held",
    ),
    (
        "mx_s4",
        "maybe گھر پر کسی کو hurt نہیں ہوا",
        "کسی کو hurt نہیں ہوا",
        False,
        "negated",
        "unclear_held",
    ),
    (
        "mx_s5",
        "friend said آج koi hurt nahi hua",
        "koi hurt nahi hua",
        False,
        "negated",
        "unclear_held",
    ),
    ("mx_s6", "پتا نہیں if anyone was hurt", "anyone was hurt", True, "affirmed", "unclear_held"),
)


@pytest.mark.parametrize(
    ("case_id", "message", "span", "val", "polarity", "expected_kind"),
    SAFETY_AND_EDGE_MESSAGES,
    ids=[row[0] for row in SAFETY_AND_EDGE_MESSAGES],
)
def test_corpus_24_safety_and_edge_messages_across_four_writing_styles(
    case_id: str,
    message: str,
    span: str,
    val: bool,
    polarity: str,
    expected_kind: str,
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
                        value=val,
                        span=span,
                        polarity=polarity,  # type: ignore[arg-type]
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
    outcome = evaluate_condition_fact(state, SAFETY_HARM, latest_words_at=NOW)

    if expected_kind == "concern_known":
        assert isinstance(state, Known) and state.value is True, (case_id, state)
        assert outcome.card_effect == "exclude", case_id
    elif expected_kind == "volunteered_safe_held":
        assert isinstance(state, Known) and state.value is False, (case_id, state)
        assert state.is_volunteered is True
        assert outcome.card_effect == "hold_needs_question", case_id
        assert may_ask_clarification(state, SAFETY_HARM, latest_words_at=NOW) is True
    else:
        assert isinstance(state, Unclear), (case_id, state)
        assert outcome.card_effect in ("hold_needs_question", "exclude"), case_id
        assert may_ask_clarification(state, SAFETY_HARM, latest_words_at=NOW) is True
