"""Moment and card-fact extraction post-processing (R6, R7, R8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.understanding.child import ParticipantEntry
from app.understanding.types import FactState

MOMENT_FIELD_CODES: frozenset[str] = frozenset(
    {
        "behaviour",
        "antecedent",
        "consequence",
        "setting",
        "people",
        "frequency",
        "parent_response",
    }
)

SourceLabel = Literal[
    "parent_noticed",
    "child_said_as_reported_by_parent",
    "child_chose",
]
EntryType = Literal["challenge", "positive", "question"]
SqlEntryType = Literal["incident", "win", "observation"]


@dataclass(frozen=True)
class FactDefinitionSpec:
    fact_key: str
    value_type: Literal["boolean", "number", "code", "list", "span_only"]
    allowed_codes: frozenset[str] = frozenset()
    age_bands: frozenset[str] = frozenset({"5-8", "9-11", "12-15"})


@dataclass(frozen=True)
class RawExtractedField:
    fact: str
    value: str | int | bool | list[str] | None = field(repr=False)
    span: str | None = field(repr=False)
    polarity: Literal["affirmed", "negated", "uncertain"] = "affirmed"
    attribution: Literal[
        "parent_observed",
        "child_relayed",
        "child_chose",
        "third_party",
        "hypothetical",
    ] = "parent_observed"


@dataclass(frozen=True)
class RawIncidentInput:
    entry_type: EntryType
    source_label: SourceLabel
    fields: tuple[RawExtractedField, ...]
    participants: tuple[ParticipantEntry, ...] = ()
    event_time_span: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class VerifiedMoment:
    reporter_id: UUID
    source_label: SourceLabel
    entry_type: EntryType
    sql_entry_type: SqlEntryType
    event_at: datetime | None
    reported_at: datetime
    prompted: bool
    participants: tuple[ParticipantEntry, ...]
    moment_fields: Mapping[str, FactState] = field(repr=False)

    def journey_visible_fields(self) -> dict[str, FactState]:
        """F05-AC02: details not stated are omitted from Journey projection."""
        raise NotImplementedError


@dataclass(frozen=True)
class ExtractionOutcome:
    moments: tuple[VerifiedMoment, ...]
    card_facts: Mapping[str, FactState] = field(repr=False)


def verify_extractions(
    *,
    incidents: tuple[RawIncidentInput, ...],
    message: str,
    fact_registry: Mapping[str, FactDefinitionSpec],
    reporter_id: UUID,
    reported_at: datetime,
    prompted: bool,
) -> ExtractionOutcome:
    raise NotImplementedError
