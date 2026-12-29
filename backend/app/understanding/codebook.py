"""Data-driven SPICES codebook, Matrix Q, context rules, DR-09 scope and D34 overrides."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from app.llm.tasks import Provenance
from app.understanding.types import (
    CardConditionSpec,
    ConditionOperator,
    FactState,
    Known,
    TriBool,
    evaluate_condition_fact,
)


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
        areas = tuple(str(area) for area in payload["areas"])
        area_set = frozenset(areas)

        facets: dict[str, FacetSpec] = {}
        for item in payload["facets"]:
            facet = FacetSpec(
                facet_id=str(item["facet_id"]),
                area=str(item["area"]),
                requires_spiritual_opt_in=bool(item.get("requires_spiritual_opt_in", False)),
            )
            if facet.area not in area_set:
                raise ValueError(f"facet area not in codebook areas: {facet.area}")
            facets[facet.facet_id] = facet

        events: dict[str, EventSpec] = {}
        for item in payload["events"]:
            default_facets = tuple(str(fid) for fid in item.get("default_facets", ()))
            for fid in default_facets:
                if fid not in facets:
                    raise ValueError(f"event references unknown facet: {fid}")
            raw_bands = item.get("age_bands")
            age_bands = (
                frozenset(str(b) for b in raw_bands)
                if raw_bands is not None
                else frozenset({"5-8", "9-11", "12-15"})
            )
            event = EventSpec(
                event_code=str(item["event_code"]),
                default_facets=default_facets,
                age_bands=age_bands,
                scope_kind=str(item.get("scope_kind", "in_scope")),
            )
            events[event.event_code] = event

        rules: list[ContextRuleSpec] = []
        for item in payload.get("context_rules", ()):
            raw_events = item.get("event_codes")
            rules.append(
                ContextRuleSpec(
                    fact_key=str(item["fact_key"]),
                    operator=item["operator"],
                    value=item.get("value"),
                    event_codes=(
                        frozenset(str(ec) for ec in raw_events) if raw_events is not None else None
                    ),
                    add_facets=tuple(str(fid) for fid in item.get("add_facets", ())),
                    remove_facets=tuple(str(fid) for fid in item.get("remove_facets", ())),
                )
            )

        return cls(
            codebook_version=int(payload["codebook_version"]),
            revision_label=str(payload["revision_label"]),
            areas=areas,
            facets=MappingProxyType(facets),
            events=MappingProxyType(events),
            context_rules=tuple(rules),
        )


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
    parent_override_area: str | None = field(default=None, repr=False)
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
    if proposed_event_code is None or proposed_event_code not in codebook.events:
        return DerivedTagSet(
            codebook_version=codebook.codebook_version,
            abstained=True,
            event_code=None,
            canonical_event_code=None,
            facets=(),
            areas=(),
            scope_kind="in_scope",
            is_app_suggestion=True,
            parent_override=False,
            parent_override_area=None,
            provenance=provenance,
        )

    event = codebook.events[proposed_event_code]
    active_facets = list(event.default_facets)

    for rule in codebook.context_rules:
        if rule.event_codes is not None and proposed_event_code not in rule.event_codes:
            continue
        state = verified_facts.get(rule.fact_key)
        if not isinstance(state, Known):
            continue
        cond = CardConditionSpec(
            kind="applicability",
            fact_key=rule.fact_key,
            operator=rule.operator,
            value=rule.value,
        )
        if evaluate_condition_fact(state, cond).predicate is TriBool.TRUE:
            if rule.remove_facets:
                remove_set = frozenset(rule.remove_facets)
                active_facets = [fid for fid in active_facets if fid not in remove_set]
            for fid in rule.add_facets:
                if fid in codebook.facets and fid not in active_facets:
                    active_facets.append(fid)

    visible_facets: list[str] = []
    for fid in active_facets:
        spec = codebook.facets.get(fid)
        if spec is None:
            continue
        if spec.requires_spiritual_opt_in and not (spiritual_opt_in and explicit_spiritual_meaning):
            continue
        visible_facets.append(fid)

    derived_areas = tuple(dict.fromkeys(codebook.facets[fid].area for fid in visible_facets))
    return DerivedTagSet(
        codebook_version=codebook.codebook_version,
        abstained=False,
        event_code=event.event_code,
        canonical_event_code=event.canonical_sql_code,
        facets=tuple(visible_facets),
        areas=derived_areas,
        scope_kind=event.scope_kind,
        is_app_suggestion=True,
        parent_override=False,
        parent_override_area=None,
        provenance=provenance,
    )


def apply_parent_area_override(
    tags: DerivedTagSet,
    *,
    chosen_area: str | None,
    codebook: CodebookSnapshot,
) -> DerivedTagSet:
    if chosen_area is not None and chosen_area not in codebook.areas:
        raise ValueError(f"unknown SPICES area: {chosen_area}")
    areas = () if chosen_area is None else (chosen_area,)
    return DerivedTagSet(
        codebook_version=tags.codebook_version,
        abstained=tags.abstained,
        event_code=tags.event_code,
        canonical_event_code=tags.canonical_event_code,
        facets=tags.facets,
        areas=areas,
        scope_kind=tags.scope_kind,
        is_app_suggestion=False,
        parent_override=True,
        parent_override_area=chosen_area,
        provenance=tags.provenance,
    )


def recompute_tags_for_codebook(
    existing: DerivedTagSet,
    *,
    new_codebook: CodebookSnapshot,
    stored_closed_list_facts: Mapping[str, FactState],
    spiritual_opt_in: bool,
    source_text_expired: bool,
) -> DerivedTagSet:
    # DECISION_PENDING: P14 - pure codebook recomputation re-derives facets/areas
    # from the frozen event_code and closed-list facts without calling a model;
    # retired event codes retain their historical event_code rather than dropping
    # to None, and parent overrides always survive (D34).
    _ = source_text_expired
    if existing.event_code is not None and existing.event_code not in new_codebook.events:
        recomputed = DerivedTagSet(
            codebook_version=new_codebook.codebook_version,
            abstained=True,
            event_code=existing.event_code,
            canonical_event_code=existing.canonical_event_code,
            facets=(),
            areas=(),
            scope_kind=existing.scope_kind,
            is_app_suggestion=True,
            parent_override=False,
            parent_override_area=None,
            provenance=existing.provenance,
        )
    else:
        recomputed = derive_tags(
            codebook=new_codebook,
            proposed_event_code=existing.event_code,
            verified_facts=stored_closed_list_facts,
            spiritual_opt_in=spiritual_opt_in,
            explicit_spiritual_meaning=False,
            provenance=existing.provenance,
        )
    if existing.parent_override:
        chosen = (
            existing.parent_override_area
            if existing.parent_override_area in new_codebook.areas
            else None
        )
        return apply_parent_area_override(
            recomputed,
            chosen_area=chosen,
            codebook=new_codebook,
        )
    return recomputed
