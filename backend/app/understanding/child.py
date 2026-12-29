"""Child resolution, two-signal alias disambiguation (SR-07, D24) and age checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal
from uuid import UUID

from app.children import age_months, band
from app.understanding.spans import find_whole_word_alias

ChildOutcome = Literal[
    "resolved",
    "no_profile",
    "ask_which_child",
    "confirm_other_child",
    "age_conflict_cross_band",
    "closed_band",
    "out_of_cohort",
]

_BAND_LABELS: tuple[Literal["5-8", "9-11", "12-15"], ...] = ("5-8", "9-11", "12-15")


@dataclass(frozen=True)
class ChildProfile:
    child_id: UUID
    alias: str = field(repr=False)
    birth_year: int = field(repr=False)
    birth_month: int = field(repr=False)


@dataclass(frozen=True)
class BandSwitches:
    band_5_8: bool
    band_9_11: bool
    band_12_15: bool


@dataclass(frozen=True)
class StatedAgeCheck:
    unit: Literal["years", "months"]
    count: int
    span_verified: bool


@dataclass(frozen=True)
class ParticipantEntry:
    child_id: UUID
    role: Literal["subject", "participant", "sibling"]


@dataclass(frozen=True)
class ChildResolution:
    outcome: ChildOutcome
    active_child: ChildProfile | None = None
    active_age_months: int | None = None
    active_age_band: Literal["5-8", "9-11", "12-15"] | None = None
    other_candidate: ChildProfile | None = None
    candidates: tuple[ChildProfile, ...] = ()
    participants: tuple[ParticipantEntry, ...] = ()
    open_age_conflict_prompt: bool = False
    offer_add_child_notice: bool = False


def _dedup_participants(
    entries: tuple[ParticipantEntry, ...],
    known_ids: frozenset[UUID],
) -> tuple[ParticipantEntry, ...]:
    seen: set[UUID] = set()
    kept: list[ParticipantEntry] = []
    for entry in entries:
        if entry.child_id in known_ids and entry.child_id not in seen:
            seen.add(entry.child_id)
            kept.append(entry)
    return tuple(kept)


def resolve_child(
    *,
    children: tuple[ChildProfile, ...],
    selected_child_id: UUID | None,
    message: str,
    model_primary_child_id: UUID | None,
    model_participants: tuple[ParticipantEntry, ...],
    unprofiled_child_mentioned: bool,
    stated_age: StatedAgeCheck | None,
    today: date,
    bands: BandSwitches,
    age_prompt_already_asked_for: frozenset[UUID] = frozenset(),
) -> ChildResolution:
    if not children:
        return ChildResolution(
            outcome="no_profile",
            offer_add_child_notice=unprofiled_child_mentioned,
        )

    by_id = {child.child_id: child for child in children}
    participants = _dedup_participants(model_participants, frozenset(by_id))

    if selected_child_id is not None and selected_child_id in by_id:
        active = by_id[selected_child_id]
    elif len(children) == 1:
        active = children[0]
    else:
        return ChildResolution(
            outcome="ask_which_child",
            candidates=children,
            participants=participants,
            offer_add_child_notice=unprofiled_child_mentioned,
        )

    months = age_months(active.birth_year, active.birth_month, today)
    band_idx = band(months)
    active_band: Literal["5-8", "9-11", "12-15"] | None = (
        _BAND_LABELS[band_idx] if band_idx in (0, 1, 2) else None
    )

    # D24 / F02-A02: require BOTH a whole-word alias match in the parent's text
    # AND the model's primary_child_id pointing to that other child.
    if (
        model_primary_child_id is not None
        and model_primary_child_id != active.child_id
        and model_primary_child_id in by_id
    ):
        other = by_id[model_primary_child_id]
        if find_whole_word_alias(other.alias, message):
            return ChildResolution(
                outcome="confirm_other_child",
                active_child=active,
                active_age_months=months,
                active_age_band=active_band,
                other_candidate=other,
                participants=participants,
                offer_add_child_notice=unprofiled_child_mentioned,
            )

    if band_idx is None or band_idx >= 3 or active_band is None:
        return ChildResolution(
            outcome="out_of_cohort",
            active_child=active,
            active_age_months=months,
            active_age_band=None,
            participants=participants,
            offer_add_child_notice=unprofiled_child_mentioned,
        )

    is_open = (bands.band_5_8, bands.band_9_11, bands.band_12_15)[band_idx]
    if not is_open:
        return ChildResolution(
            outcome="closed_band",
            active_child=active,
            active_age_months=months,
            active_age_band=active_band,
            participants=participants,
            offer_add_child_notice=unprofiled_child_mentioned,
        )

    outcome: ChildOutcome = "resolved"
    open_age_prompt = False
    if stated_age is not None and stated_age.span_verified:
        if stated_age.unit == "years":
            low_months = stated_age.count * 12
            high_months = stated_age.count * 12 + 11
        else:
            low_months = stated_age.count
            high_months = stated_age.count

        if months < low_months - 1 or months > high_months + 1:
            open_age_prompt = active.child_id not in age_prompt_already_asked_for
            if band(low_months) != band_idx:
                outcome = "age_conflict_cross_band"

    return ChildResolution(
        outcome=outcome,
        active_child=active,
        active_age_months=months,
        active_age_band=active_band,
        participants=participants,
        open_age_conflict_prompt=open_age_prompt,
        offer_add_child_notice=unprofiled_child_mentioned,
    )
