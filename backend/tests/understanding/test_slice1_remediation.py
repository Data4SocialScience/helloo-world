"""Failing-first remediation tests for T7 Slice 1 evaluation findings:
- Full 6x10 state-transition matrix over 2 and 3 turns across 4 writing styles
- B1, B2, B3 (blockers)
- M1, M2, M3, M4, M5 (majors and guard coverage)
- All 5 minors and 2 nits
"""
# ruff: noqa: RUF001 - Urdu punctuation and letters in synthetic test strings are intentional.

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.llm.budget import ReplyBudget
from app.llm.tasks import Task
from app.understanding.child import ChildProfile, ParticipantEntry, resolve_child
from app.understanding.codebook import (
    CodebookSnapshot,
    ContextRuleSpec,
    EventSpec,
    FacetSpec,
    apply_parent_area_override,
    derive_tags,
    recompute_tags_for_codebook,
)
from app.understanding.extraction import (
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    verify_extractions,
)
from app.understanding.intent import PilotIntent, route_intents
from app.understanding.prompts_reply import (
    FreeTextPromptProposal,
    OpenPrompt,
    PromptOption,
    TapReply,
    resolve_prompt_reply,
)
from app.understanding.service import (
    TurnUnderstandingInput,
    UnderstandingBudgets,
    UnderstandingService,
)
from app.understanding.spans import has_clipped_negation, locate_span
from app.understanding.types import (
    CardConditionSpec,
    Contradicted,
    Declined,
    FactOrigin,
    FactState,
    IncidentFactMemory,
    Known,
    SafetyClearance,
    SpanRange,
    TriBool,
    Unclear,
    Unknown,
    evaluate_condition_fact,
    may_ask_clarification,
    merge_fact_states,
)
from testhooks.fake_llm import Delay, FakeLLM, Raw
from tests.t5_support import client_for
from tests.understanding.conftest import (
    ALL_BANDS_OPEN,
    CHILD_BEE_ID,
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    OPEN_YOUNGER_BANDS,
    PROMPT_ID,
    QUESTION_VER_HARM,
    QUESTION_VER_SETTING,
    REPORTER_ID,
    TODAY,
)

BUDGETS = UnderstandingBudgets(
    input_budget_s=3.0,
    full_b_min_budget_s=2.5,
    fast_b_min_budget_s=0.8,
    min_retry_s=0.1,
    downstream_reserve_s=4.0,
)

INCIDENT_2_ID = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")

SAFETY_HARM_COND = CardConditionSpec(
    kind="safety_critical",
    fact_key="harm_reported",
    operator="eq",
    value=True,
    exclusion=True,
    question_version_id=QUESTION_VER_HARM,
)

# Non-boolean and False-is-concerning reviewed safety conditions (proves code never guesses True):
SUPERVISION_COND = CardConditionSpec(
    kind="safety_critical",
    fact_key="adult_present",
    operator="eq",
    value=True,
    exclusion=False,
)
SEVERITY_COND = CardConditionSpec(
    kind="safety_critical",
    fact_key="pain_level",
    operator="gte",
    value=7,
    exclusion=True,
)


_HARM_SPEC = FactDefinitionSpec("harm_reported", "boolean", concerning_values=frozenset({True}))


def _harm_prompt(*, with_reviewed_phrases: bool = False) -> OpenPrompt:
    phrases = (
        (
            "no",
            "no, nobody was hurt",
            "نہیں",
            "نہیں، بالکل نہیں",
            "nahi",
            "nahi, bilkul nahi",
        )
        if with_reviewed_phrases
        else ("[REVIEWER_PHRASE: HARM_NO]",)
    )
    return OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="harm_reported",
        question_version_id=QUESTION_VER_HARM,
        options=(
            PromptOption("opt_no", False, accepted_phrases=phrases),
            PromptOption("opt_yes", True, accepted_phrases=("yes", "ہاں", "haan")),
        ),
        expires_at=NOW + timedelta(hours=1),
        safety_critical=True,
        asked_at=NOW,
    )


def _run_service_turn(
    svc: UnderstandingService,
    turn: TurnUnderstandingInput,
    *,
    deadline_s: float = 10.0,
) -> Any:
    async def _go() -> Any:
        pending = svc.start_turn(turn, budget=ReplyBudget(deadline_s))
        return await pending.finish(SafetyClearance(cleared=True))

    return asyncio.run(_go())


# ---------------------------------------------------------------------------
# B1. Unsure, hedged, third-party, unrelated, or placeholder-phrase replies
#     must NEVER unlock a safety-held card.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("I'm not sure", "not sure"),
        ("I don't know", "don't know"),
        ("nahi pata", "nahi pata"),
        ("پتا نہیں", "پتا نہیں"),
        ("no idea", "no idea"),
        ("maybe not", "maybe not"),
        ("his brother says no", "no"),
        ("at home", "at home"),
        ("bedtime took an hour", "bedtime took"),
        ("yes he is hurt", "yes he"),
        ("haan", "haan"),
        ("he is crying at bedtime", "crying at bedtime"),
        ("Nobody was hurt, bedtime took an hour.", "Nobody was hurt"),
        ("کسی کو چوٹ نہیں لگی، سونے میں دیر ہوئی۔", "کسی کو چوٹ نہیں لگی"),
        ("Kisi ko chot nahi lagi, sone mein dair hui.", "Kisi ko chot nahi lagi"),
    ],
)
def test_B1_unsure_unrelated_or_passing_reply_never_unlocks_safety_card(
    message: str,
    span: str,
) -> None:
    for with_phrases in (False, True):
        res = resolve_prompt_reply(
            open_prompt=_harm_prompt(with_reviewed_phrases=with_phrases),
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            fact_spec=_HARM_SPEC,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=None,
            free_text_proposal=FreeTextPromptProposal("answers_option", "opt_no", span),
            message=message,
            latest_words_before=NOW - timedelta(hours=1),
        )
        assert res.status == "needs_confirmation", (message, with_phrases)
        assert res.fact_state is not None
        outcome = evaluate_condition_fact(res.fact_state, SAFETY_HARM_COND, latest_words_at=NOW)
        assert outcome.card_effect == "hold_needs_question"
        assert may_ask_clarification(res.fact_state, SAFETY_HARM_COND, latest_words_at=NOW) is True


def test_B1_placeholder_marker_in_accepted_phrases_refuses_free_text_unlock() -> None:
    res = resolve_prompt_reply(
        open_prompt=_harm_prompt(with_reviewed_phrases=False),
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        fact_spec=_HARM_SPEC,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=None,
        free_text_proposal=FreeTextPromptProposal(
            "answers_option", "opt_no", "[REVIEWER_PHRASE: HARM_NO]"
        ),
        message="[REVIEWER_PHRASE: HARM_NO]",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert res.status == "needs_confirmation"


# ---------------------------------------------------------------------------
# B2. Same-turn mixed reply ("no. but he got hurt") across all 4 writing styles:
#     the concern ALWAYS wins and the app asks.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "no_span", "hurt_span", "lang"),
    [
        ("no. but he got hurt", "no", "he got hurt", "english"),
        ("نہیں۔ پر اسے چوٹ لگی ہے", "نہیں", "اسے چوٹ لگی", "mixed_or_urdu"),
        ("nahi. magar usko chot lagi", "nahi", "usko chot lagi", "mixed_or_urdu"),
        ("no لیکن his knee got hurt آج", "no", "knee got hurt", "mixed_or_urdu"),
    ],
    ids=["english", "urdu_script", "roman_urdu", "mixed"],
)
def test_B2_same_turn_no_reply_plus_concern_keeps_concern_and_asks(
    message: str,
    no_span: str,
    hurt_span: str,
    lang: str,
    child_kit: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    fake = FakeLLM()
    fake.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["reply_to_prompt", "help_now"],
            "language_status": lang,
            "harm_mention": "none",
            "prompt_reply": {
                "attachment": "answers_option",
                "option_code": "opt_no",
                "span": no_span,
            },
            "correction": None,
        },
    )
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": [{"child_ref": "CHILD_1", "role": "subject"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [
                        {
                            "fact": "harm_reported",
                            "value": True,
                            "span": hurt_span,
                            "polarity": "affirmed",
                            "attribution": "parent_observed",
                        }
                    ],
                }
            ]
        },
    )
    fake.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
    svc = UnderstandingService(client_for(fake), BUDGETS)
    res = _run_service_turn(
        svc,
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message=message,
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            open_prompt=_harm_prompt(with_reviewed_phrases=True),
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    harm_state = res.effective_facts["harm_reported"]
    outcome = evaluate_condition_fact(harm_state, SAFETY_HARM_COND, latest_words_at=NOW)
    assert outcome.card_effect == "exclude"
    assert res.prompt_resolution.status == "needs_confirmation"
    assert may_ask_clarification(harm_state, SAFETY_HARM_COND, latest_words_at=NOW) is True


# ---------------------------------------------------------------------------
# B3 & Full 6x10 State-Transition Table (2-turn and 3-turn sequences across
# English, Urdu script, Roman Urdu, and mixed, plus non-boolean safety facts).
# ---------------------------------------------------------------------------


def _prior_state(
    label: str,
) -> FactState:
    if label == "S0_NONE":
        return Unknown("not_stated")
    if label == "S1_CONCERN":
        return Known(True, FactOrigin.VOLUNTEERED, SpanRange(0, 4))
    if label == "S2_SAFE_ANS":
        return Known(
            False,
            FactOrigin.PROMPTED_TAP,
            question_version_id=QUESTION_VER_HARM,
            prompt_id=PROMPT_ID,
            stands_to=NOW,
        )
    if label == "S3_SAFE_VOL":
        return Known(False, FactOrigin.VOLUNTEERED, SpanRange(0, 4))
    if label == "S4_UNCLEAR":
        return Unclear("model_uncertain", SpanRange(0, 4))
    if label == "S5_SKIPPED":
        return Declined(PROMPT_ID, QUESTION_VER_HARM)
    raise AssertionError(label)


def _arriving_event(
    label: str,
) -> dict[str, FactState]:
    if label == "E1_ANS_CONCERN":
        return {
            "harm_reported": Known(
                True,
                FactOrigin.PROMPTED_TAP,
                question_version_id=QUESTION_VER_HARM,
                prompt_id=PROMPT_ID,
                stands_to=NOW,
            )
        }
    if label == "E2_ANS_SAFE":
        return {
            "harm_reported": Known(
                False,
                FactOrigin.PROMPTED_TAP,
                question_version_id=QUESTION_VER_HARM,
                prompt_id=PROMPT_ID,
                stands_to=NOW,
            )
        }
    if label == "E4_SKIP":
        return {"harm_reported": Declined(PROMPT_ID, QUESTION_VER_HARM)}
    if label == "E5_VOL_CONCERN":
        return {"harm_reported": Known(True, FactOrigin.VOLUNTEERED, SpanRange(0, 8))}
    if label == "E6_VOL_SAFE":
        return {"harm_reported": Known(False, FactOrigin.VOLUNTEERED, SpanRange(0, 8))}
    if label == "E7_UNCLEAR":
        return {"harm_reported": Unclear("model_uncertain", SpanRange(0, 5))}
    if label == "E7_JUNK_UNVERIFIED":
        return {"harm_reported": Unknown("unverified_span")}
    if label == "E7_JUNK_TYPE":
        return {"harm_reported": Unknown("type_mismatch")}
    if label == "E7_JUNK_UNANCHORED":
        return {"harm_reported": Unknown("single_word_unanchored")}
    if label == "E10_SILENCE":
        return {"harm_reported": Unknown("not_stated")}
    raise AssertionError(label)


# Expected (card_effect, may_ask) for every (Prior, Arriving) cell:
_EXPECTED_TABLE: dict[tuple[str, str], tuple[str, bool]] = {}
for _p in ("S0_NONE", "S1_CONCERN", "S2_SAFE_ANS", "S3_SAFE_VOL", "S4_UNCLEAR", "S5_SKIPPED"):
    _EXPECTED_TABLE[(_p, "E1_ANS_CONCERN")] = ("exclude", True)
    _EXPECTED_TABLE[(_p, "E2_ANS_SAFE")] = ("pass", False)
    _EXPECTED_TABLE[(_p, "E5_VOL_CONCERN")] = ("exclude", True)

# A tapped "yes" that answers a concern uses up the one re-check (30 Dec).
_EXPECTED_TABLE[("S1_CONCERN", "E1_ANS_CONCERN")] = ("exclude", False)

_EXPECTED_TABLE[("S0_NONE", "E4_SKIP")] = ("hold_needs_question", False)
_EXPECTED_TABLE[("S1_CONCERN", "E4_SKIP")] = ("exclude", False)
_EXPECTED_TABLE[("S2_SAFE_ANS", "E4_SKIP")] = ("hold_needs_question", False)
_EXPECTED_TABLE[("S3_SAFE_VOL", "E4_SKIP")] = ("hold_needs_question", False)
_EXPECTED_TABLE[("S4_UNCLEAR", "E4_SKIP")] = ("hold_needs_question", False)
_EXPECTED_TABLE[("S5_SKIPPED", "E4_SKIP")] = ("hold_needs_question", False)

_EXPECTED_TABLE[("S0_NONE", "E6_VOL_SAFE")] = ("hold_needs_question", True)
_EXPECTED_TABLE[("S1_CONCERN", "E6_VOL_SAFE")] = ("exclude", True)
_EXPECTED_TABLE[("S2_SAFE_ANS", "E6_VOL_SAFE")] = ("pass", False)
_EXPECTED_TABLE[("S3_SAFE_VOL", "E6_VOL_SAFE")] = ("hold_needs_question", True)
_EXPECTED_TABLE[("S4_UNCLEAR", "E6_VOL_SAFE")] = ("hold_needs_question", True)
_EXPECTED_TABLE[("S5_SKIPPED", "E6_VOL_SAFE")] = ("hold_needs_question", False)

for _junk in (
    "E7_UNCLEAR",
    "E7_JUNK_UNVERIFIED",
    "E7_JUNK_TYPE",
    "E7_JUNK_UNANCHORED",
    "E10_SILENCE",
):
    _EXPECTED_TABLE[("S0_NONE", _junk)] = ("hold_needs_question", True)
    _EXPECTED_TABLE[("S1_CONCERN", _junk)] = ("exclude", True)
    _EXPECTED_TABLE[("S2_SAFE_ANS", _junk)] = ("pass", False)
    _EXPECTED_TABLE[("S3_SAFE_VOL", _junk)] = ("hold_needs_question", True)
    _EXPECTED_TABLE[("S4_UNCLEAR", _junk)] = ("hold_needs_question", True)
    _EXPECTED_TABLE[("S5_SKIPPED", _junk)] = ("hold_needs_question", False)


@pytest.mark.parametrize(
    ("prior_label", "event_label"),
    list(_EXPECTED_TABLE.keys()),
)
def test_B3_full_state_transition_table_every_cell(
    prior_label: str,
    event_label: str,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    seed = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    if prior_label != "S0_NONE":
        seed = seed.merge_turn(
            {"harm_reported": _prior_state(prior_label)},
            active_conversation_id=CONVERSATION_ID,
            active_incident_id=INCIDENT_ID,
            active_child_id=CHILD_KIT_ID,
            fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
        )
    after = seed.merge_turn(
        _arriving_event(event_label),
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    state = after.state_of("harm_reported")
    outcome = evaluate_condition_fact(state, SAFETY_HARM_COND, latest_words_at=NOW)
    expected_effect, expected_ask = _EXPECTED_TABLE[(prior_label, event_label)]
    assert outcome.card_effect == expected_effect, (prior_label, event_label, state)
    assert may_ask_clarification(state, SAFETY_HARM_COND, latest_words_at=NOW) is expected_ask, (
        prior_label,
        event_label,
        state,
    )


@pytest.mark.parametrize(
    ("concern_msg", "concern_span", "passing_safe_msg", "passing_safe_span"),
    [
        (
            "He pushed his brother and his knee was bruised.",
            "knee was bruised",
            "Nobody was hurt at bedtime tonight.",
            "Nobody was hurt",
        ),
        (
            "اس کے گھٹنے پر چوٹ لگی ہے۔",
            "گھٹنے پر چوٹ لگی",
            "رات کو کسی کو چوٹ نہیں لگی۔",
            "کسی کو چوٹ نہیں لگی",
        ),
        (
            "Uske ghutne par chot lagi hai.",
            "ghutne par chot lagi",
            "Raat ko kisi ko chot nahi lagi.",
            "kisi ko chot nahi lagi",
        ),
        (
            "Bedtime par اس کا knee hurt ہوا۔",
            "knee hurt ہوا",
            "Baad mein کسی کو hurt نہیں ہوا۔",
            "کسی کو hurt نہیں ہوا",
        ),
    ],
    ids=["english", "urdu_script", "roman_urdu", "mixed"],
)
def test_B3_three_turn_sequences_across_four_writing_styles(
    concern_msg: str,
    concern_span: str,
    passing_safe_msg: str,
    passing_safe_span: str,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    """Proves 3-turn orderings across all 4 scripts:
    (1) Answered No -> Volunteered Concern -> Passing 'nobody was hurt' => stays EXCLUDE & asks!
    (2) Skip -> Volunteered Concern -> Silence => stays EXCLUDE!
    (3) Volunteered Concern -> Passing 'nobody was hurt' -> Tap No => PASS!
    """
    t_concern = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("harm_reported", True, concern_span, "affirmed"),),
            ),
        ),
        message=concern_msg,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    ).card_facts
    t_passing_safe = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("harm_reported", False, passing_safe_span, "negated"),),
            ),
        ),
        message=passing_safe_msg,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    ).card_facts

    # Sequence 1: Answered No -> Volunteered Concern -> Passing Safe => still EXCLUDE!
    m1 = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    m1 = m1.merge_turn(
        _arriving_event("E2_ANS_SAFE"),
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    m1 = m1.merge_turn(
        t_concern,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(
            m1.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )
    assert (
        may_ask_clarification(m1.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW)
        is True
    )
    m1 = m1.merge_turn(
        t_passing_safe,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(
            m1.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )

    # Sequence 2: Skip -> Volunteered Concern -> Silence => still EXCLUDE!
    m2 = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    m2 = m2.merge_turn(
        _arriving_event("E4_SKIP"),
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    m2 = m2.merge_turn(
        t_concern,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    m2 = m2.merge_turn(
        _arriving_event("E10_SILENCE"),
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(
            m2.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )

    # Sequence 3: Volunteered Concern -> Passing Safe (stays EXCLUDE) -> Tap No => PASS!
    m3 = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    m3 = m3.merge_turn(
        t_concern,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    m3 = m3.merge_turn(
        t_passing_safe,
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(
            m3.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )
    m3 = m3.merge_turn(
        _arriving_event("E2_ANS_SAFE"),
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=synthetic_fact_registry,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(
            m3.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "pass"
    )


def test_B3_two_incidents_same_child_one_hurt_one_not_counts_as_concern(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    msg = "At lunch his knee was bruised. At bedtime nobody was hurt."
    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("harm_reported", True, "knee was bruised", "affirmed"),),
            ),
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("harm_reported", False, "nobody was hurt", "negated"),),
            ),
        ),
        message=msg,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    state = outcome.card_facts["harm_reported"]
    assert (
        evaluate_condition_fact(state, SAFETY_HARM_COND, latest_words_at=NOW).card_effect
        == "exclude"
    )
    assert may_ask_clarification(state, SAFETY_HARM_COND, latest_words_at=NOW) is True


def test_B3_concerning_value_comes_from_reviewed_condition_never_from_true_guess() -> None:
    """When reviewed data says adult_present=False or pain_level>=7 is the concern,
    code protects False / >=7 as the concern and never guesses True."""
    reg = {
        "adult_present": FactDefinitionSpec(
            "adult_present",
            "boolean",
            safety_conditions=(SUPERVISION_COND,),
        ),
        "pain_level": FactDefinitionSpec(
            "pain_level",
            "number",
            safety_conditions=(SEVERITY_COND,),
        ),
    }
    mem = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    # adult_present=False is the concern; a later volunteered True must NOT erase it:
    mem = mem.merge_turn(
        {
            "adult_present": Known(False, FactOrigin.VOLUNTEERED, SpanRange(0, 5)),
            "pain_level": Known(8, FactOrigin.VOLUNTEERED, SpanRange(6, 7)),
        },
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=reg,  # type: ignore[call-arg]
    )
    mem = mem.merge_turn(
        {
            "adult_present": Known(True, FactOrigin.VOLUNTEERED, SpanRange(0, 5)),
            "pain_level": Known(2, FactOrigin.VOLUNTEERED, SpanRange(6, 7)),
        },
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=reg,  # type: ignore[call-arg]
    )
    assert (
        evaluate_condition_fact(
            mem.state_of("adult_present"), SUPERVISION_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )
    assert (
        evaluate_condition_fact(
            mem.state_of("pain_level"), SEVERITY_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )


# ---------------------------------------------------------------------------
# M1. A failed Call B preserves everything known in prior memory AND records
#     any deterministic tap/Skip made on that turn into returned memory.
# ---------------------------------------------------------------------------


def test_M1_failed_call_b_preserves_prior_memory_and_persists_turn_tap(
    child_kit: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    prior = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        {"harm_reported": Known(True, FactOrigin.VOLUNTEERED, SpanRange(0, 8))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    setting_prompt = OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="setting",
        question_version_id=QUESTION_VER_SETTING,
        options=(PromptOption("opt_home", "home"),),
        expires_at=NOW + timedelta(minutes=30),
        asked_at=NOW,
    )
    fake = FakeLLM()
    fake.script(Task.CLASSIFY_INTENT, Raw("broken json"))
    fake.script(Task.EXTRACT_MOMENT, Raw("broken json"))
    fake.script(Task.PROPOSE_TAGS, Raw("broken json"))
    svc = UnderstandingService(client_for(fake), BUDGETS)

    res = _run_service_turn(
        svc,
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="and another note",
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            open_prompt=setting_prompt,
            tap=TapReply(PROMPT_ID, "opt_home"),
            prior_incident_memory=prior,
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    assert res.degraded_from_call_b_failure is True
    # Prior concern MUST NOT be lost to Unknown("call_failed"):
    assert (
        evaluate_condition_fact(
            res.effective_facts["harm_reported"], SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )
    # This turn's tap MUST be in both effective_facts and updated_incident_memory:
    assert isinstance(res.effective_facts["setting"], Known)
    assert res.updated_incident_memory is not None
    assert isinstance(res.updated_incident_memory.state_of("setting"), Known)
    assert (
        evaluate_condition_fact(
            res.updated_incident_memory.state_of("harm_reported"),
            SAFETY_HARM_COND,
            latest_words_at=NOW,
        ).card_effect
        == "exclude"
    )


# ---------------------------------------------------------------------------
# M2. Child and incident isolation: (a) unconfirmed child writes no memory,
#     (b) sibling incident facts never cross to active child, (c) active_child=None
#     rejects child-bound prompt tap, (d) switching child preserves first child's memory.
# ---------------------------------------------------------------------------


def test_M2_facts_never_cross_children_or_record_while_child_unconfirmed(
    child_kit: ChildProfile,
    child_bee: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    # (a) Kit selected, message "Bee got hurt" -> confirm_other_child; Kit's memory stays clean!
    fake_a = FakeLLM()
    fake_a.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["help_now"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": None,
            "correction": None,
        },
    )
    fake_a.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_2",
                    "participants": [{"child_ref": "CHILD_2", "role": "subject"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [
                        {
                            "fact": "harm_reported",
                            "value": True,
                            "span": "got hurt",
                            "polarity": "affirmed",
                            "attribution": "parent_observed",
                        }
                    ],
                }
            ]
        },
    )
    fake_a.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
    res_a = _run_service_turn(
        UnderstandingService(client_for(fake_a), BUDGETS),
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Bee got hurt.",
            children=(child_kit, child_bee),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    assert res_a.child_resolution.outcome == "confirm_other_child"
    # Second recheck M3: Bee's concern is held as pending, not written to Kit.
    assert res_a.ask_which_child_for_concern
    assert res_a.updated_incident_memory is not None
    settled = res_a.updated_incident_memory.resolve_pending_concern(
        (CHILD_BEE_ID,), fact_registry=synthetic_fact_registry
    )
    assert isinstance(
        settled.state_for(child_id=CHILD_KIT_ID, incident_id=INCIDENT_ID, fact_key="harm_reported"),
        Unknown,
    )

    # (b) Kit selected; Incident 0 is Kit, Incident 1 is Bee at school -> Kit setting stays Unknown:
    fake_b = FakeLLM()
    fake_b.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["help_now"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": None,
            "correction": None,
        },
    )
    fake_b.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": [{"child_ref": "CHILD_1", "role": "subject"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [
                        {
                            "fact": "behaviour",
                            "value": None,
                            "span": "screamed",
                            "polarity": "affirmed",
                            "attribution": "parent_observed",
                        }
                    ],
                },
                {
                    "entry_type": "positive",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_2",
                    "participants": [{"child_ref": "CHILD_2", "role": "subject"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [
                        {
                            "fact": "setting",
                            "value": "school",
                            "span": "at school",
                            "polarity": "affirmed",
                            "attribution": "parent_observed",
                        }
                    ],
                },
            ]
        },
    )
    fake_b.script(
        Task.PROPOSE_TAGS,
        {
            "tags": [
                {"incident_index": 0, "event_type": "EVT-001"},
                {"incident_index": 1, "event_type": "EVT-002"},
            ]
        },
    )
    res_b = _run_service_turn(
        UnderstandingService(client_for(fake_b), BUDGETS),
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Kit screamed. Bee was fine at school.",
            children=(child_kit, child_bee),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    assert isinstance(res_b.effective_facts["setting"], Unknown)

    # (c) Two children, none selected (active_child_id=None): Bee's prompt tap is rejected:
    bee_prompt = OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_BEE_ID,
        incident_id=INCIDENT_ID,
        fact_key="setting",
        question_version_id=QUESTION_VER_SETTING,
        options=(PromptOption("opt_home", "home"),),
        expires_at=NOW + timedelta(minutes=30),
        asked_at=NOW,
    )
    tap_res = resolve_prompt_reply(
        open_prompt=bee_prompt,
        active_conversation_id=CONVERSATION_ID,
        active_child_id=None,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=TapReply(PROMPT_ID, "opt_home"),
        free_text_proposal=None,
        message="",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert tap_res.status == "ignored_wrong_child"
    assert tap_res.fact_state is None

    # (d) Switching child from Kit to Bee and back to Kit preserves Kit's stored concern!
    mem = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        {"harm_reported": Known(True, FactOrigin.VOLUNTEERED, SpanRange(0, 4))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    mem_bee = mem.merge_turn(
        {"setting": Known("school", FactOrigin.VOLUNTEERED, SpanRange(0, 6))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_2_ID,
        active_child_id=CHILD_BEE_ID,
    )
    assert isinstance(mem_bee.state_of("harm_reported"), Unknown)
    mem_back_to_kit = mem_bee.merge_turn(
        {},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    assert (
        evaluate_condition_fact(
            mem_back_to_kit.state_of("harm_reported"), SAFETY_HARM_COND, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )


# ---------------------------------------------------------------------------
# M3. Plain statements with conversational "na", conjunctions ("and/but/aur/اور"),
#     or negated verbs before locative settings keep their meaning; and any
#     vetoed concern-raising safety extraction still counts as raised!
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("she got hurt na", "got hurt"),
        ("usko chot lagi hai na", "chot lagi"),
        ("chot lagi na usko", "chot lagi"),
        ("He is not ok he got hurt", "got hurt"),
        ("No sleep and now hurt", "hurt"),
        ("usne baat nahi mani aur chot lagi", "chot lagi"),
        ("اس نے بات نہیں مانی اور چوٹ لگی", "چوٹ لگی"),
        ("kisi ne nahi mara but usko lag gayi", "lag gayi"),
        ("اسے چوٹ لگی نہ جانے کیسے", "چوٹ لگی"),
        ("no nap today tantrum at home", "at home"),
        ("sunta nahi ghar par", "ghar par"),
        ("nahi sunta school ke baad", "school ke baad"),
    ],
)
def test_M3_plain_multilingual_statements_are_not_falsely_vetoed_by_negation(
    message: str,
    span: str,
) -> None:
    loc = locate_span(span, message)
    assert loc.span is not None
    assert has_clipped_negation(message, loc.span) is False, message


def test_M3_vetoed_concern_raising_extraction_still_counts_as_raised_concern(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    # Even when a span is genuinely clipped next to negation, a vetoed concern-raising value
    # is omitted from Journey (not Known) while safety_critical counts it as raised:
    # Specifically test an ambiguous negated clause with a concern-raising proposal:
    msg = "He did not calm down and was not untouched, knee bruised"
    # Test directly a clipped concern span: "hurt" inside "Was he not hurt badly?"
    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("harm_reported", True, "hurt", "affirmed"),),
            ),
        ),
        message="Nobody knows why he is not calm or hurt",
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    state = outcome.card_facts["harm_reported"]
    assert isinstance(state, Unclear)
    assert (
        evaluate_condition_fact(state, SAFETY_HARM_COND, latest_words_at=NOW).card_effect
        == "exclude"
    )
    assert may_ask_clarification(state, SAFETY_HARM_COND, latest_words_at=NOW) is True
    _ = msg


# ---------------------------------------------------------------------------
# M4. Questions, hedges, wishes, reported speech, double negations, and
#     polarity mismatches must downgrade to Unclear (never Known).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "span", "val", "polarity"),
    [
        ("I'm not sure if anyone got hurt", "anyone got hurt", True, "affirmed"),
        ("was anyone hurt?", "anyone hurt", True, "affirmed"),
        ("maybe nobody was hurt", "nobody was hurt", False, "negated"),
        ("his friend said nobody was hurt", "nobody was hurt", False, "negated"),
        ("I wish nobody had been hurt", "nobody had been hurt", False, "negated"),
        ("nobody helped me at bedtime", "nobody helped me", False, "affirmed"),
        ("یہ سچ نہیں کہ کسی کو چوٹ نہیں لگی", "کسی کو چوٹ نہیں لگی", False, "negated"),
        ("he was hurt", "he was hurt", True, "negated"),
    ],
)
def test_M4_hedges_questions_wishes_hearsay_and_polarity_mismatches_are_unclear(
    message: str,
    span: str,
    val: bool,
    polarity: str,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    outcome = verify_extractions(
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
    state = outcome.card_facts["harm_reported"]
    assert isinstance(state, Unclear), (message, state)


# ---------------------------------------------------------------------------
# Minors 1..5 and Nits 1..2
# ---------------------------------------------------------------------------


def test_minor1_age_band_filters_out_of_band_fact_extractions(
    child_kit: ChildProfile,
    child_teen: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    def _run_for(child: ChildProfile) -> FactState:
        fake = FakeLLM()
        fake.script(
            Task.CLASSIFY_INTENT,
            {
                "intents": ["help_now"],
                "language_status": "english",
                "harm_mention": "none",
                "prompt_reply": None,
                "correction": None,
            },
        )
        fake.script(
            Task.EXTRACT_MOMENT,
            {
                "incidents": [
                    {
                        "entry_type": "challenge",
                        "source_label": "parent_noticed",
                        "primary_child_ref": "CHILD_1",
                        "participants": [{"child_ref": "CHILD_1", "role": "subject"}],
                        "unprofiled_child_mentioned": False,
                        "stated_age": None,
                        "event_time_span": None,
                        "fields": [
                            {
                                "fact": "teen_only_fact",
                                "value": True,
                                "span": "late at night",
                                "polarity": "affirmed",
                                "attribution": "parent_observed",
                            }
                        ],
                    }
                ]
            },
        )
        fake.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
        res = _run_service_turn(
            UnderstandingService(client_for(fake), BUDGETS),
            TurnUnderstandingInput(
                conversation_id=CONVERSATION_ID,
                incident_id=INCIDENT_ID,
                reporter_id=REPORTER_ID,
                received_at=NOW,
                today=TODAY,
                message="Phone trouble late at night.",
                children=(child,),
                selected_child_id=child.child_id,
                bands=ALL_BANDS_OPEN,
                fact_registry=synthetic_fact_registry,
                codebook=synthetic_codebook_v1,
                previous_words_at=NOW - timedelta(hours=1),
            ),
        )
        return res.effective_facts["teen_only_fact"]

    # 7y6m child_kit (band 5-8) must NOT get teen_only_fact (band 12-15):
    assert isinstance(_run_for(child_kit), Unknown)
    # 13y6m child_teen (band 12-15) DOES get teen_only_fact:
    assert isinstance(_run_for(child_teen), Known)


def test_minor2_service_forwards_verified_spiritual_meaning_when_opted_in(
    child_kit: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    fake = FakeLLM()
    fake.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["share_a_win"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": None,
            "correction": None,
        },
    )
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "positive",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": [{"child_ref": "CHILD_1", "role": "subject"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [
                        {
                            "fact": "spiritual_meaning_stated",
                            "value": True,
                            "span": "evening prayer together",
                            "polarity": "affirmed",
                            "attribution": "parent_observed",
                        }
                    ],
                }
            ]
        },
    )
    fake.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-003"}]})
    res = _run_service_turn(
        UnderstandingService(client_for(fake), BUDGETS),
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Calm evening prayer together today.",
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            spiritual_opt_in=True,
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    assert res.incident_tags[0].areas == ("Social", "Spiritual")


def test_minor3_recompute_tags_preserves_event_code_retired_in_newer_codebook(
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    initial = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-002",
        verified_facts={},
        spiritual_opt_in=False,
    )
    codebook_v3_without_evt002 = CodebookSnapshot(
        codebook_version=3,
        revision_label="synthetic-v3",
        areas=("Social", "Physical", "Intellectual", "Character", "Emotional", "Spiritual"),
        facets={"F04": FacetSpec("F04", "Physical")},
        events={"EVT-001": EventSpec("EVT-001", ("F04",))},
    )
    recomputed = recompute_tags_for_codebook(
        initial,
        new_codebook=codebook_v3_without_evt002,
        stored_closed_list_facts={},
        spiritual_opt_in=False,
        source_text_expired=True,
    )
    assert recomputed.event_code == "EVT-002"
    assert recomputed.canonical_event_code == "EVT_002"


def test_minor4_stated_age_span_must_actually_contain_the_stated_age_count(
    child_kit: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    fake = FakeLLM()
    fake.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["help_now"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": None,
            "correction": None,
        },
    )
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": [{"child_ref": "CHILD_1", "role": "subject"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": {"unit": "years", "count": 11, "span": "at home"},
                    "event_time_span": None,
                    "fields": [],
                }
            ]
        },
    )
    fake.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
    res = _run_service_turn(
        UnderstandingService(client_for(fake), BUDGETS),
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Bedtime was noisy at home.",
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    assert res.child_resolution.outcome == "resolved"
    assert res.child_resolution.open_age_conflict_prompt is False


def test_minor5_standalone_tags_refuses_missing_safety_clearance(
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    fake = FakeLLM()
    fake.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
    svc = UnderstandingService(client_for(fake), BUDGETS)
    with pytest.raises(ValueError):
        asyncio.run(
            svc.run_standalone_tags(
                message="Bedtime took an hour.",
                source_text_expired=False,
                codebook=synthetic_codebook_v1,
                verified_facts={},
                spiritual_opt_in=False,
                existing_tags=None,
                budget=ReplyBudget(5.0),
                time_limit_s=2.0,
                safety=None,
            )
        )
    assert fake.requests == []


def test_nit1_budget_below_fast_b_min_budget_skips_model_call_and_degrades(
    child_kit: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    fake = FakeLLM()
    fake.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["help_now"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": None,
            "correction": None,
        },
    )
    fake.script(Task.EXTRACT_MOMENT, {"incidents": []})
    svc = UnderstandingService(client_for(fake), BUDGETS)
    # 4.3s - 4.0s reserve = 0.3s < fast_b_min_budget_s (0.8s) -> 0 LLM requests sent!
    res = _run_service_turn(
        svc,
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Bedtime was hard.",
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            previous_words_at=NOW - timedelta(hours=1),
        ),
        deadline_s=4.3,
    )
    assert fake.requests == []
    assert res.degraded_from_call_b_failure is True


def test_nit2_prompt_resolution_and_tap_repr_hide_option_codes() -> None:
    setting_prompt = OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="setting",
        question_version_id=QUESTION_VER_SETTING,
        options=(PromptOption("opt_secret_home", "home"),),
        expires_at=NOW + timedelta(minutes=30),
        asked_at=NOW,
    )
    tap = TapReply(PROMPT_ID, "opt_secret_home")
    res = resolve_prompt_reply(
        open_prompt=setting_prompt,
        active_conversation_id=CONVERSATION_ID,
        active_child_id=CHILD_KIT_ID,
        active_incident_id=INCIDENT_ID,
        now=NOW,
        tap=tap,
        free_text_proposal=None,
        message="",
        latest_words_before=NOW - timedelta(hours=1),
    )
    assert "opt_secret_home" not in repr(res)
    assert "opt_secret_home" not in repr(tap)


# ---------------------------------------------------------------------------
# M5. Explicit unit tests for every previously-surviving guard so no single-line
#     break can survive.
# ---------------------------------------------------------------------------


def test_M5_guard_suite_covers_every_type_prompt_memory_and_codebook_branch(
    child_kit: ChildProfile,
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    # 1. Strict bool vs int equality & ordering in evaluate_condition_fact:
    num_eq = CardConditionSpec("applicability", "n", "eq", 1)
    bool_eq = CardConditionSpec("applicability", "b", "eq", True)
    num_gte = CardConditionSpec("applicability", "n", "gte", 1)
    num_lte = CardConditionSpec("applicability", "n", "lte", 1)
    in_nums = CardConditionSpec("applicability", "n", "in", (1, 2))  # type: ignore[arg-type]
    in_strs = CardConditionSpec("applicability", "s", "in", ("home", "school"))
    exists_cond = CardConditionSpec("applicability", "s", "exists", None)

    assert (
        evaluate_condition_fact(
            Known(True, FactOrigin.PROMPTED_TAP, stands_to=NOW), num_eq, latest_words_at=NOW
        ).predicate
        is TriBool.FALSE
    )
    assert (
        evaluate_condition_fact(
            Known(1, FactOrigin.PROMPTED_TAP, stands_to=NOW), bool_eq, latest_words_at=NOW
        ).predicate
        is TriBool.FALSE
    )
    assert (
        evaluate_condition_fact(
            Known(True, FactOrigin.PROMPTED_TAP, stands_to=NOW), num_gte, latest_words_at=NOW
        ).predicate
        is TriBool.FALSE
    )
    assert (
        evaluate_condition_fact(
            Known(True, FactOrigin.PROMPTED_TAP, stands_to=NOW), num_lte, latest_words_at=NOW
        ).predicate
        is TriBool.FALSE
    )
    assert (
        evaluate_condition_fact(
            Known(2, FactOrigin.PROMPTED_TAP, stands_to=NOW), num_gte, latest_words_at=NOW
        ).predicate
        is TriBool.TRUE
    )
    assert (
        evaluate_condition_fact(
            Known(1, FactOrigin.PROMPTED_TAP, stands_to=NOW), num_lte, latest_words_at=NOW
        ).predicate
        is TriBool.TRUE
    )
    assert (
        evaluate_condition_fact(
            Known(True, FactOrigin.PROMPTED_TAP, stands_to=NOW), in_nums, latest_words_at=NOW
        ).predicate
        is TriBool.FALSE
    )
    assert (
        evaluate_condition_fact(
            Known("home", FactOrigin.PROMPTED_TAP, stands_to=NOW), in_strs, latest_words_at=NOW
        ).predicate
        is TriBool.TRUE
    )
    assert (
        evaluate_condition_fact(
            Known(("home",), FactOrigin.PROMPTED_TAP, stands_to=NOW), in_strs, latest_words_at=NOW
        ).predicate
        is TriBool.TRUE
    )
    assert (
        evaluate_condition_fact(
            Known("home", FactOrigin.PROMPTED_TAP, stands_to=NOW), exists_cond, latest_words_at=NOW
        ).predicate
        is TriBool.TRUE
    )

    # Same-turn merge_fact_states when an answered safe reply meets an extracted concern,
    # and Unclear/Contradicted preserved across a silent/junk turn:
    harm_spec = synthetic_fact_registry["harm_reported"]
    same_turn_merged = merge_fact_states(
        Known(True, FactOrigin.VOLUNTEERED, SpanRange(0, 4)),
        Known(
            False,
            FactOrigin.PROMPTED_TEXT,
            SpanRange(5, 7),
            question_version_id=QUESTION_VER_HARM,
            prompt_id=PROMPT_ID,
            stands_to=NOW,
        ),
        harm_spec,
        same_turn=True,
    )
    assert (
        evaluate_condition_fact(same_turn_merged, SAFETY_HARM_COND, latest_words_at=NOW).card_effect
        == "exclude"
    )
    assert may_ask_clarification(same_turn_merged, SAFETY_HARM_COND, latest_words_at=NOW) is True
    assert merge_fact_states(
        Unclear("model_uncertain", SpanRange(0, 4)),
        Unknown("not_stated"),
        harm_spec,
    ) == Unclear("model_uncertain", SpanRange(0, 4))

    # 2. Ordinary fact memory preservation on not_stated turn & answered-vs-volunteered conflict:
    mem = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    mem = mem.merge_turn(
        {"setting": Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 4))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    mem = mem.merge_turn(
        {"setting": Unknown("not_stated")},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    assert mem.state_of("setting") == Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 4))

    mem_ans = mem.merge_turn(
        {
            "setting": Known(
                "home",
                FactOrigin.PROMPTED_TAP,
                question_version_id=QUESTION_VER_SETTING,
                prompt_id=PROMPT_ID,
                stands_to=NOW,
            )
        },
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    # Same value volunteered does NOT downgrade PROMPTED_TAP to VOLUNTEERED:
    mem_same = mem_ans.merge_turn(
        {"setting": Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 4))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    st_same = mem_same.state_of("setting")
    assert isinstance(st_same, Known) and st_same.is_answered_question is True
    # Different value volunteered produces prior_answer_conflict:
    mem_conflict = mem_ans.merge_turn(
        {"setting": Known("school", FactOrigin.VOLUNTEERED, SpanRange(0, 6))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    assert mem_conflict.state_of("setting") == Contradicted("prior_answer_conflict")

    # 3. Declined stickiness on ordinary fact:
    mem_dec = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID).merge_turn(
        {"setting": Declined(PROMPT_ID, QUESTION_VER_SETTING)},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    mem_dec2 = mem_dec.merge_turn(
        {"setting": Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 4))},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    assert isinstance(mem_dec2.state_of("setting"), Declined)

    # 4. Extraction: uncertain, hearsay/hypothetical, code allow-list, number-vs-bool, list type,
    #    and forbidden inference keys EVEN WHEN present in a polluted fact_registry!
    polluted_registry = {
        **synthetic_fact_registry,
        "count_fact": FactDefinitionSpec("count_fact", "number", safety_critical=False),
        "tags_list": FactDefinitionSpec(
            "tags_list", "list", allowed_codes=frozenset({"a", "b"}), safety_critical=False
        ),
        "motive": FactDefinitionSpec("motive", "span_only", safety_critical=False),
    }
    ext = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField("task_manageable", True, "manageable", polarity="uncertain"),
                    RawExtractedField(
                        "below_platform_minimum_age", True, "too young", attribution="third_party"
                    ),
                    RawExtractedField("setting", "park", "at park"),
                    RawExtractedField("count_fact", True, "three"),
                    RawExtractedField("tags_list", ["a", "z"], "items"),
                    RawExtractedField("motive", None, "spite"),
                ),
            ),
        ),
        message="It was manageable, too young, at park, three items out of spite.",
        fact_registry=polluted_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    assert ext.card_facts["task_manageable"] == Unclear("model_uncertain", SpanRange(7, 17))
    # Third evaluation M3: a report by someone else is not the parent's observation.
    assert ext.card_facts["below_platform_minimum_age"] == Unclear(
        "hypothetical_or_hearsay", SpanRange(19, 28)
    )
    assert ext.card_facts["setting"] == Unknown("type_mismatch")
    assert ext.card_facts["count_fact"] == Unknown("type_mismatch")
    assert ext.card_facts["tags_list"] == Unknown("type_mismatch")
    assert "motive" not in ext.card_facts

    # 5. Prompt checks: wrong conversation, closed, wrong tap id, unknown option, None prompt,
    #    and free-text declines/answers with valid vs clipped-negation/unfound spans:
    setting_prompt = OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="setting",
        question_version_id=QUESTION_VER_SETTING,
        options=(PromptOption("opt_home", "home"), PromptOption("opt_school", "school")),
        expires_at=NOW + timedelta(minutes=30),
        asked_at=NOW,
    )
    assert (
        resolve_prompt_reply(
            open_prompt=None,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=TapReply(PROMPT_ID, "opt_home"),
            free_text_proposal=None,
            message="",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "invalid_or_expired_tap"
    )
    assert (
        resolve_prompt_reply(
            open_prompt=setting_prompt,
            active_conversation_id=uuid4(),
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=TapReply(PROMPT_ID, "opt_home"),
            free_text_proposal=None,
            message="",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "invalid_or_expired_tap"
    )
    closed_prompt = OpenPrompt(
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=CHILD_KIT_ID,
        incident_id=INCIDENT_ID,
        fact_key="setting",
        question_version_id=QUESTION_VER_SETTING,
        options=(PromptOption("opt_home", "home"),),
        expires_at=NOW + timedelta(minutes=30),
        is_open=False,
        asked_at=NOW,
    )
    assert (
        resolve_prompt_reply(
            open_prompt=closed_prompt,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=TapReply(PROMPT_ID, "opt_home"),
            free_text_proposal=None,
            message="",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "invalid_or_expired_tap"
    )
    assert (
        resolve_prompt_reply(
            open_prompt=setting_prompt,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=TapReply(uuid4(), "opt_home"),
            free_text_proposal=None,
            message="",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "invalid_or_expired_tap"
    )
    assert (
        resolve_prompt_reply(
            open_prompt=setting_prompt,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=TapReply(PROMPT_ID, "opt_bogus"),
            free_text_proposal=None,
            message="",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "invalid_or_expired_tap"
    )
    assert (
        resolve_prompt_reply(
            open_prompt=setting_prompt,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=None,
            free_text_proposal=FreeTextPromptProposal("answers_option", "opt_school", "school"),
            message="It did not happen at school.",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "needs_confirmation"
    )
    assert (
        resolve_prompt_reply(
            open_prompt=setting_prompt,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=None,
            free_text_proposal=FreeTextPromptProposal("declines", None, "skip"),
            message="I do not want to skip.",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "needs_confirmation"
    )
    assert (
        resolve_prompt_reply(
            open_prompt=setting_prompt,
            active_conversation_id=CONVERSATION_ID,
            active_child_id=CHILD_KIT_ID,
            active_incident_id=INCIDENT_ID,
            now=NOW,
            tap=None,
            free_text_proposal=FreeTextPromptProposal("declines", None, "rather skip"),
            message="I would rather skip this question.",
            latest_words_before=NOW - timedelta(hours=1),
        ).status
        == "declined"
    )

    # 6. Unknown participant stripped & duplicate participant deduplicated:
    cres = resolve_child(
        children=(child_kit,),
        selected_child_id=child_kit.child_id,
        message="Kit played.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(
            ParticipantEntry(child_kit.child_id, "subject"),
            ParticipantEntry(child_kit.child_id, "sibling"),
            ParticipantEntry(uuid4(), "participant"),
        ),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert cres.participants == (ParticipantEntry(child_kit.child_id, "subject"),)

    # 7. Unique intents in route_intents & context rules remove_facets + non-Known states:
    iroute = route_intents(
        proposed_intents=("help_now", "help_now", "overloaded"),
        language_status="english",
        message="Need help",
    )
    assert iroute.ordered_intents == (PilotIntent.OVERLOADED, PilotIntent.HELP_NOW)

    cb_remove = CodebookSnapshot(
        codebook_version=1,
        revision_label="r1",
        areas=("Character", "Intellectual"),
        facets={"F09": FacetSpec("F09", "Intellectual"), "F10": FacetSpec("F10", "Character")},
        events={"EVT-002": EventSpec("EVT-002", ("F10", "F09"))},
        context_rules=(
            ContextRuleSpec(
                fact_key="setting",
                operator="eq",
                value="home",
                event_codes=frozenset({"EVT-002"}),
                remove_facets=("F09",),
            ),
        ),
    )
    for non_known in (
        Unclear("model_uncertain"),
        Contradicted("duplicate_conflict"),
        Declined(PROMPT_ID, QUESTION_VER_SETTING),
    ):
        assert derive_tags(
            codebook=cb_remove,
            proposed_event_code="EVT-002",
            verified_facts={"setting": non_known},
            spiritual_opt_in=False,
        ).facets == ("F10", "F09")
    assert derive_tags(
        codebook=cb_remove,
        proposed_event_code="EVT-002",
        verified_facts={"setting": Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 4))},
        spiritual_opt_in=False,
    ).facets == ("F10",)

    # 8. Service: needs_confirmation overrides same-turn ordinary extraction;
    #    finish() after cancel() raises CancelledError;
    #    run_standalone_tags refuses expired text even with non-None message & keeps override:
    fake_nc = FakeLLM()
    fake_nc.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["reply_to_prompt"],
            "language_status": "english",
            "harm_mention": "none",
            "prompt_reply": {
                "attachment": "ambiguous",
                "option_code": None,
                "span": "home or school",
            },
            "correction": None,
        },
    )
    fake_nc.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": [],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [
                        {
                            "fact": "setting",
                            "value": "home",
                            "span": "home",
                            "polarity": "affirmed",
                            "attribution": "parent_observed",
                        }
                    ],
                }
            ]
        },
    )
    fake_nc.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-002"}]})
    res_nc = _run_service_turn(
        UnderstandingService(client_for(fake_nc), BUDGETS),
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Sometimes home or school.",
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            open_prompt=setting_prompt,
            previous_words_at=NOW - timedelta(hours=1),
        ),
    )
    assert isinstance(res_nc.effective_facts["setting"], Unclear)

    # finish() after cancel():
    fake_delay = FakeLLM()
    fake_delay.script(
        Task.CLASSIFY_INTENT,
        Delay(
            2.0,
            {
                "intents": ["help_now"],
                "language_status": "english",
                "harm_mention": "none",
                "prompt_reply": None,
                "correction": None,
            },
        ),
    )
    fake_delay.script(Task.EXTRACT_MOMENT, Delay(2.0, {"incidents": []}))
    fake_delay.script(Task.PROPOSE_TAGS, Delay(2.0, {"tags": []}))
    svc_delay = UnderstandingService(client_for(fake_delay), BUDGETS)
    pending_sync = svc_delay.start_turn(
        TurnUnderstandingInput(
            conversation_id=CONVERSATION_ID,
            incident_id=INCIDENT_ID,
            reporter_id=REPORTER_ID,
            received_at=NOW,
            today=TODAY,
            message="Wait.",
            children=(child_kit,),
            selected_child_id=child_kit.child_id,
            bands=OPEN_YOUNGER_BANDS,
            fact_registry=synthetic_fact_registry,
            codebook=synthetic_codebook_v1,
            previous_words_at=NOW - timedelta(hours=1),
        ),
        budget=ReplyBudget(10.0),
    )
    pending_sync.cancel()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(pending_sync.finish(SafetyClearance(cleared=True)))

    # run_standalone_tags: expired=True with non-None message makes 0 requests & keeps override:
    fake_tags = FakeLLM()
    fake_tags.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
    svc_tags = UnderstandingService(client_for(fake_tags), BUDGETS)
    overridden_seed = apply_parent_area_override(
        derive_tags(
            codebook=synthetic_codebook_v1,
            proposed_event_code="EVT-002",
            verified_facts={},
            spiritual_opt_in=False,
        ),
        chosen_area="Social",
        codebook=synthetic_codebook_v1,
    )
    expired_with_msg = asyncio.run(
        svc_tags.run_standalone_tags(
            message="Non-empty string that must never be sent when expired!",
            source_text_expired=True,
            codebook=synthetic_codebook_v1,
            verified_facts={},
            spiritual_opt_in=False,
            existing_tags=overridden_seed,
            budget=ReplyBudget(5.0),
            time_limit_s=2.0,
            safety=SafetyClearance(cleared=True),
        )
    )
    assert fake_tags.requests == []
    assert expired_with_msg.parent_override is True
    assert expired_with_msg.areas == ("Social",)

    live_overridden = asyncio.run(
        svc_tags.run_standalone_tags(
            message="Live message text.",
            source_text_expired=False,
            codebook=synthetic_codebook_v1,
            verified_facts={},
            spiritual_opt_in=False,
            existing_tags=overridden_seed,
            budget=ReplyBudget(5.0),
            time_limit_s=2.0,
            safety=SafetyClearance(cleared=True),
        )
    )
    assert len(fake_tags.requests) == 1
    assert live_overridden.parent_override is True
    assert live_overridden.areas == ("Social",)
