"""Child resolution, two-signal alias disambiguation (SR-07, D24) and age checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

ChildOutcome = Literal[
    "resolved",
    "no_profile",
    "ask_which_child",
    "confirm_other_child",
    "age_conflict_cross_band",
    "closed_band",
    "out_of_cohort",
]


@dataclass(frozen=True)
class ChildProfile:
    child_id: UUID
    alias: str
    birth_year: int
    birth_month: int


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
    raise NotImplementedError
