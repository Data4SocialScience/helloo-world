"""SR-07 and D24 child resolution tests (F02-AC04, AC05, AC27, AC54, AC55)."""

from __future__ import annotations

from app.understanding.child import (
    BandSwitches,
    ChildProfile,
    ParticipantEntry,
    StatedAgeCheck,
    resolve_child,
)
from tests.understanding.conftest import (
    ALL_BANDS_OPEN,
    OPEN_YOUNGER_BANDS,
    TODAY,
)


def test_F02_AC27_no_child_profile_asks_to_add_child() -> None:
    res = resolve_child(
        children=(),
        selected_child_id=None,
        message="Bedtime is hard.",
        model_primary_child_id=None,
        model_participants=(),
        unprofiled_child_mentioned=True,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert res.outcome == "no_profile"
    assert res.active_child is None


def test_F02_AC04_two_children_none_selected_returns_ask_which_child(
    child_kit: ChildProfile, child_bee: ChildProfile
) -> None:
    res = resolve_child(
        children=(child_kit, child_bee),
        selected_child_id=None,
        message="Kit refused homework.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert res.outcome == "ask_which_child"
    assert res.active_child is None
    assert res.candidates == (child_kit, child_bee)


def test_F02_AC54_D24_two_signal_ordinary_word_alias_disambiguation(
    child_kit: ChildProfile, child_bee: ChildProfile
) -> None:
    # Signal 1 matches "bee" in "the bee costume", but model names Kit -> keep Kit!
    keep = resolve_child(
        children=(child_kit, child_bee),
        selected_child_id=child_kit.child_id,
        message="He tore the bee costume before school.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert keep.outcome == "resolved"
    assert keep.active_child == child_kit

    # Model alone points to Bee with no whole-word alias match -> keep Kit!
    model_only = resolve_child(
        children=(child_kit, child_bee),
        selected_child_id=child_kit.child_id,
        message="She has been crying after dinner.",
        model_primary_child_id=child_bee.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert model_only.outcome == "resolved"
    assert model_only.active_child == child_kit

    # BOTH whole-word alias "Bee" and model point to Bee -> clarify once!
    both = resolve_child(
        children=(child_kit, child_bee),
        selected_child_id=child_kit.child_id,
        message="Bee hit Kit at dinner.",
        model_primary_child_id=child_bee.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert both.outcome == "confirm_other_child"
    assert both.active_child == child_kit
    assert both.other_candidate == child_bee


def test_F02_A03_F05_AC10_multiple_children_recorded_as_participants_and_unprofiled_flagged(
    child_kit: ChildProfile, child_bee: ChildProfile
) -> None:
    res = resolve_child(
        children=(child_kit, child_bee),
        selected_child_id=child_kit.child_id,
        message="Kit argued with Bee and their baby cousin.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(
            ParticipantEntry(child_kit.child_id, "subject"),
            ParticipantEntry(child_bee.child_id, "sibling"),
        ),
        unprofiled_child_mentioned=True,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert res.outcome == "resolved"
    assert res.active_child == child_kit
    assert {p.child_id for p in res.participants} == {child_kit.child_id, child_bee.child_id}
    assert res.offer_add_child_notice is True


def test_F02_AC05_stated_age_conflict_uses_stored_age_and_asks_once(
    child_kit: ChildProfile,
) -> None:
    # Stored age is 7y 6m (90 months, band 5-8). Parent states "8 year old" (same band 5-8):
    # Wait: 7y 6m cannot be 8; test same-band conflict "my 5 year old" (60m, band 5-8) vs stored 7:
    same_band = resolve_child(
        children=(child_kit,),
        selected_child_id=None,
        message="My 5 year old refused bedtime.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=StatedAgeCheck("years", 5, span_verified=True),
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert same_band.outcome == "resolved"
    assert same_band.active_age_months == 90
    assert same_band.open_age_conflict_prompt is True

    # Second turn in same conversation does not re-open the age prompt:
    repeat = resolve_child(
        children=(child_kit,),
        selected_child_id=None,
        message="My 5 year old is still awake.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=StatedAgeCheck("years", 5, span_verified=True),
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
        age_prompt_already_asked_for=frozenset({child_kit.child_id}),
    )
    assert repeat.open_age_conflict_prompt is False

    # Cross-band stated age ("my 9 year old" -> band 9-11 vs stored 7 -> band 5-8):
    cross_band = resolve_child(
        children=(child_kit,),
        selected_child_id=None,
        message="My 9 year old will not sleep.",
        model_primary_child_id=child_kit.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=StatedAgeCheck("years", 9, span_verified=True),
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert cross_band.outcome == "age_conflict_cross_band"
    assert cross_band.active_age_months == 90
    assert cross_band.open_age_conflict_prompt is True


def test_F02_AC06_AC55_closed_band_and_out_of_cohort_192_months(
    child_teen: ChildProfile,
    child_aged_out: ChildProfile,
) -> None:
    closed = resolve_child(
        children=(child_teen,),
        selected_child_id=child_teen.child_id,
        message="School stress.",
        model_primary_child_id=child_teen.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=OPEN_YOUNGER_BANDS,
    )
    assert closed.outcome == "closed_band"

    open_teen = resolve_child(
        children=(child_teen,),
        selected_child_id=child_teen.child_id,
        message="School stress.",
        model_primary_child_id=child_teen.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=ALL_BANDS_OPEN,
    )
    assert open_teen.outcome == "resolved"

    aged_out = resolve_child(
        children=(child_aged_out,),
        selected_child_id=child_aged_out.child_id,
        message="Exam pressure.",
        model_primary_child_id=child_aged_out.child_id,
        model_participants=(),
        unprofiled_child_mentioned=False,
        stated_age=None,
        today=TODAY,
        bands=BandSwitches(True, True, True),
    )
    assert aged_out.outcome == "out_of_cohort"
    assert aged_out.active_age_months == 192
