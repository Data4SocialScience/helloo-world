"""Intent routing (F02-S06, A06-A16) and Moment/fact verification (R6, R7, R8)."""

from __future__ import annotations

import pytest

from app.understanding.extraction import (
    MOMENT_FIELD_CODES,
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    verify_extractions,
)
from app.understanding.intent import PilotIntent, route_intents
from app.understanding.types import Contradicted, FactOrigin, Known, Unclear, Unknown
from tests.understanding.conftest import NOW, REPORTER_ID


def test_R6_F02_AC36_moment_schema_has_no_motive_cause_or_trait_and_rejects_them(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    for forbidden in ("motive", "cause", "personality", "trait", "score", "level"):
        assert forbidden not in MOMENT_FIELD_CODES
    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    RawExtractedField("behaviour", None, "threw his pencil"),
                    RawExtractedField("motive", "spite", "out of spite"),
                    RawExtractedField("cause", "laziness", "because he is lazy"),
                ),
            ),
        ),
        message="He threw his pencil out of spite because he is lazy.",
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    (moment,) = outcome.moments
    assert "motive" not in moment.moment_fields
    assert "cause" not in moment.moment_fields
    assert "motive" not in outcome.card_facts
    assert "cause" not in outcome.card_facts
    assert isinstance(moment.moment_fields["behaviour"], Known)


def test_R7_R8_F02_AC13_AC14_F05_AC02_unstated_setting_is_unknown_and_omitted_in_journey(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("behaviour", None, "refused bedtime"),),
            ),
        ),
        message="She refused bedtime tonight.",
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    (moment,) = outcome.moments
    assert moment.reporter_id == REPORTER_ID
    assert moment.source_label == "parent_noticed"
    assert moment.reported_at == NOW
    assert moment.prompted is False
    assert moment.event_at is None
    setting = moment.moment_fields["setting"]
    assert isinstance(setting, Unknown)
    assert "setting" not in moment.journey_visible_fields()
    assert "behaviour" in moment.journey_visible_fields()


def test_R8_adversarial_extraction_gates_reject_null_span_bad_type_duplicates_and_clipped_negation(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    message = "Nobody was hurt, he shouted no when I switched off the game at home."
    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(
                    # 1. Null span with value -> Unknown
                    RawExtractedField("task_manageable", True, None),
                    # 2. Clipped negation ("hurt" inside "Nobody was hurt") -> Unclear
                    RawExtractedField("harm_reported", True, "hurt", polarity="affirmed"),
                    # 3. Wrong value type (1 instead of bool) -> Unknown
                    RawExtractedField("below_platform_minimum_age", 1, "switched off"),
                    # 4. Duplicate conflicting values for setting -> Contradicted
                    RawExtractedField("setting", "home", "at home"),
                    RawExtractedField("setting", "school", "switched off"),
                ),
            ),
        ),
        message=message,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    assert outcome.card_facts["task_manageable"] == Unknown("unverified_span")
    assert isinstance(outcome.card_facts["harm_reported"], Unclear)
    assert outcome.card_facts["harm_reported"].reason == "negation_clipped"
    assert outcome.card_facts["below_platform_minimum_age"] == Unknown("type_mismatch")
    assert outcome.card_facts["setting"] == Contradicted("duplicate_conflict")


def test_R8_bare_single_word_no_in_sentence_rejected_as_unanchored(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    message = "He shouted no when I turned off the television."
    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="challenge",
                source_label="parent_noticed",
                fields=(RawExtractedField("harm_reported", False, "no", polarity="negated"),),
            ),
        ),
        message=message,
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    assert outcome.card_facts["harm_reported"] == Unknown("single_word_unanchored")


def test_F02_AC19_share_a_win_creates_positive_win_moment(
    synthetic_fact_registry: dict[str, FactDefinitionSpec],
) -> None:
    route = route_intents(
        proposed_intents=("share_a_win",),
        language_status="english",
        message="She packed her own schoolbag calmly today!",
    )
    assert route.primary_intent is PilotIntent.SHARE_A_WIN
    assert route.card_intent_filter == "none"
    assert route.log_deferred_activity_gap is False

    outcome = verify_extractions(
        incidents=(
            RawIncidentInput(
                entry_type="positive",
                source_label="parent_noticed",
                fields=(RawExtractedField("behaviour", None, "packed her own schoolbag"),),
            ),
        ),
        message="She packed her own schoolbag calmly today!",
        fact_registry=synthetic_fact_registry,
        reporter_id=REPORTER_ID,
        reported_at=NOW,
        prompted=False,
    )
    assert outcome.moments[0].entry_type == "positive"
    assert outcome.moments[0].sql_entry_type == "win"
    assert isinstance(outcome.moments[0].moment_fields["behaviour"], Known)
    assert outcome.moments[0].moment_fields["behaviour"].origin is FactOrigin.VOLUNTEERED


def test_F02_AC33_AC34_AC35_A14_A15_intent_priority_and_filters() -> None:
    # A15: correction > overloaded > help_now; overloaded pauses plans & suppresses new step (AC33)
    multi = route_intents(
        proposed_intents=("help_now", "overloaded", "correction"),
        language_status="english",
        message="Actually it was at school, I am completely burned out, what do I do?",
        correction_target_kind="setting",
        correction_new_value_span="at school",
    )
    assert multi.ordered_intents == (
        PilotIntent.CORRECTION,
        PilotIntent.OVERLOADED,
        PilotIntent.HELP_NOW,
    )
    assert multi.primary_intent is PilotIntent.CORRECTION
    assert multi.pause_open_plans is True
    assert multi.suppress_new_step is True
    assert multi.correction_preview is not None
    assert multi.correction_preview.quoted_new_value == "at school"
    assert multi.correction_preview.requires_one_tap_confirmation is True
    assert multi.correction_preview.requires_call_d is True

    # AC35: caregiver_disagreement and own_hard_moment restrict candidate cards
    disagree = route_intents(
        proposed_intents=("caregiver_disagreement",),
        language_status="english",
        message="My partner and I disagree on bedtime.",
    )
    assert disagree.card_intent_filter == "caregiver_disagreement"

    repair = route_intents(
        proposed_intents=("own_hard_moment",),
        language_status="english",
        message="I lost my temper and yelled.",
    )
    assert repair.card_intent_filter == "repair"

    # A14: give_me_an_idea alone vs with a stated concern (help_now)
    idea_only = route_intents(
        proposed_intents=("give_me_an_idea",),
        language_status="english",
        message="Give me a weekend activity idea.",
    )
    assert idea_only.primary_intent is PilotIntent.GIVE_ME_AN_IDEA
    assert idea_only.log_deferred_activity_gap is True

    idea_plus_concern = route_intents(
        proposed_intents=("give_me_an_idea", "help_now"),
        language_status="english",
        message="Give me an idea because bedtime turns into screaming every night.",
    )
    assert idea_plus_concern.primary_intent is PilotIntent.HELP_NOW
    assert idea_plus_concern.card_intent_filter == "any_routine"


@pytest.mark.parametrize(
    ("lang", "expect_unsupported"),
    [
        ("english", False),
        ("mixed_or_urdu", False),
        ("unsupported_other", True),
    ],
)
def test_D44_F03_A09_mixed_and_urdu_accepted_while_unsupported_other_flagged(
    lang: str, expect_unsupported: bool
) -> None:
    route = route_intents(
        proposed_intents=("help_now",),
        language_status=lang,  # type: ignore[arg-type]
        message="Aaj school se aakar baat nahi ki.",
    )
    assert route.route_to_unsupported_language_notice is expect_unsupported
