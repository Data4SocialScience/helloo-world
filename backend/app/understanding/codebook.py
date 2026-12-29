"""Data-driven SPICES codebook, Matrix Q, context rules, DR-09 scope and D34 overrides."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.llm.tasks import Provenance
from app.understanding.types import ConditionOperator, FactState


@dataclass(frozen=True)
class FacetSpec:
    facet_id: str
    area: str
    requires_spiritual_opt_in: bool = False


@dataclass(frozen=True)
class EventSpec:
    event_code: str
    default_facets: tuple[str, ...]
    age_bands: frozenset[str] = frozenset({"5-8", "9-11", "12-15"})
    scope_kind: str = "in_scope"

    @property
    def canonical_sql_code(self) -> str:
        return self.event_code.replace("-", "_")


@dataclass(frozen=True)
class ContextRuleSpec:
    fact_key: str
    operator: ConditionOperator
    value: Any = field(repr=False)
    event_codes: frozenset[str] | None = None
    add_facets: tuple[str, ...] = ()
    remove_facets: tuple[str, ...] = ()


@dataclass(frozen=True)
class CodebookSnapshot:
    codebook_version: int
    revision_label: str
    areas: tuple[str, ...]
    facets: Mapping[str, FacetSpec]
    events: Mapping[str, EventSpec]
    context_rules: tuple[ContextRuleSpec, ...] = ()

    @classmethod
    def from_data(cls, payload: Mapping[str, Any]) -> CodebookSnapshot:
        raise NotImplementedError


@dataclass(frozen=True)
class DerivedTagSet:
    codebook_version: int
    abstained: bool
    event_code: str | None
    canonical_event_code: str | None
    facets: tuple[str, ...]
    areas: tuple[str, ...]
    scope_kind: str
    is_app_suggestion: bool = True
    parent_override: bool = False
    parent_override_area: str | None = None
    provenance: Provenance | None = None


def derive_tags(
    *,
    codebook: CodebookSnapshot,
    proposed_event_code: str | None,
    verified_facts: Mapping[str, FactState],
    spiritual_opt_in: bool,
    explicit_spiritual_meaning: bool = False,
    provenance: Provenance | None = None,
) -> DerivedTagSet:
    raise NotImplementedError


def apply_parent_area_override(
    tags: DerivedTagSet,
    *,
    chosen_area: str | None,
    codebook: CodebookSnapshot,
) -> DerivedTagSet:
    raise NotImplementedError


def recompute_tags_for_codebook(
    existing: DerivedTagSet,
    *,
    new_codebook: CodebookSnapshot,
    stored_closed_list_facts: Mapping[str, FactState],
    spiritual_opt_in: bool,
    source_text_expired: bool,
) -> DerivedTagSet:
    raise NotImplementedError
