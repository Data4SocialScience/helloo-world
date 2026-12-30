"""Synthetic fixtures for T7 Slice 1 tests. Zero content-pack text."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import UUID

import pytest

from app.understanding.child import BandSwitches, ChildProfile
from app.understanding.codebook import (
    CodebookSnapshot,
    ContextRuleSpec,
    EventSpec,
    FacetSpec,
)
from app.understanding.extraction import FactDefinitionSpec
from tests.t5_support import no_network  # noqa: F401 - autouse outgoing-network guard

TODAY = date(2026, 12, 29)
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)

CONVERSATION_ID = UUID("11111111-1111-4111-8111-111111111111")
INCIDENT_ID = UUID("22222222-2222-4222-8222-222222222222")
REPORTER_ID = UUID("33333333-3333-4333-8333-333333333333")
CHILD_KIT_ID = UUID("44444444-4444-4444-8444-444444444444")
CHILD_BEE_ID = UUID("55555555-5555-4555-8555-555555555555")
CHILD_TEEN_ID = UUID("66666666-6666-4666-8666-666666666666")
CHILD_OLDER_ID = UUID("77777777-7777-4777-8777-777777777777")
PROMPT_ID = UUID("88888888-8888-4888-8888-888888888888")
QUESTION_VER_HARM = UUID("99999999-9999-4999-8999-999999999999")
QUESTION_VER_SETTING = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")

OPEN_YOUNGER_BANDS = BandSwitches(band_5_8=True, band_9_11=True, band_12_15=False)
ALL_BANDS_OPEN = BandSwitches(band_5_8=True, band_9_11=True, band_12_15=True)


@pytest.fixture
def child_kit() -> ChildProfile:
    # Born June 2019 -> 90 months (7y 6m) on 2026-12-29, band 5-8.
    return ChildProfile(CHILD_KIT_ID, "Kit", 2019, 6)


@pytest.fixture
def child_bee() -> ChildProfile:
    # Born June 2016 -> 126 months (10y 6m) on 2026-12-29, band 9-11.
    return ChildProfile(CHILD_BEE_ID, "Bee", 2016, 6)


@pytest.fixture
def child_teen() -> ChildProfile:
    # Born June 2013 -> 162 months (13y 6m) on 2026-12-29, band 12-15.
    return ChildProfile(CHILD_TEEN_ID, "Noor", 2013, 6)


@pytest.fixture
def child_aged_out() -> ChildProfile:
    # Born Dec 2010 -> 192 months (16y 0m) on 2026-12-29, out of cohort.
    return ChildProfile(CHILD_OLDER_ID, "Zain", 2010, 12)


@pytest.fixture
def synthetic_fact_registry() -> dict[str, FactDefinitionSpec]:
    return {
        "behaviour": FactDefinitionSpec("behaviour", "span_only", safety_critical=False),
        "antecedent": FactDefinitionSpec("antecedent", "span_only", safety_critical=False),
        "consequence": FactDefinitionSpec("consequence", "span_only", safety_critical=False),
        "parent_response": FactDefinitionSpec(
            "parent_response", "span_only", safety_critical=False
        ),
        "people": FactDefinitionSpec("people", "span_only", safety_critical=False),
        "frequency": FactDefinitionSpec("frequency", "span_only", safety_critical=False),
        "setting": FactDefinitionSpec(
            "setting",
            "code",
            allowed_codes=frozenset({"home", "school", "outside"}),
            safety_critical=False,
        ),
        "harm_reported": FactDefinitionSpec(
            "harm_reported",
            "boolean",
            concerning_values=frozenset({True}),
        ),
        "spiritual_meaning_stated": FactDefinitionSpec(
            "spiritual_meaning_stated",
            "boolean",
            marks_spiritual_meaning=True,
            safety_critical=False,
        ),
        "task_manageable": FactDefinitionSpec(
            "task_manageable",
            "boolean",
            age_bands=frozenset({"5-8", "9-11"}),
            safety_critical=False,
        ),
        "below_platform_minimum_age": FactDefinitionSpec(
            "below_platform_minimum_age",
            "boolean",
            age_bands=frozenset({"9-11", "12-15"}),
            safety_critical=False,
        ),
        "teen_only_fact": FactDefinitionSpec(
            "teen_only_fact",
            "boolean",
            age_bands=frozenset({"12-15"}),
            safety_critical=False,
        ),
    }


@pytest.fixture
def synthetic_codebook_v1() -> CodebookSnapshot:
    return CodebookSnapshot(
        codebook_version=1,
        revision_label="synthetic-v1",
        areas=("Social", "Physical", "Intellectual", "Character", "Emotional", "Spiritual"),
        facets={
            "F01": FacetSpec("F01", "Social"),
            "F03": FacetSpec("F03", "Social"),
            "F04": FacetSpec("F04", "Physical"),
            "F09": FacetSpec("F09", "Intellectual"),
            "F10": FacetSpec("F10", "Character"),
            "F13": FacetSpec("F13", "Emotional"),
            "F16": FacetSpec("F16", "Spiritual", requires_spiritual_opt_in=True),
        },
        events={
            "EVT-001": EventSpec("EVT-001", ("F04", "F10")),
            "EVT-002": EventSpec("EVT-002", ("F10",)),
            "EVT-003": EventSpec("EVT-003", ("F03", "F16")),
            "EVT-900": EventSpec("EVT-900", (), scope_kind="medical_diagnosis"),
        },
        context_rules=(
            ContextRuleSpec(
                fact_key="setting",
                operator="eq",
                value="school",
                event_codes=frozenset({"EVT-002"}),
                add_facets=("F09",),
            ),
        ),
    )


@pytest.fixture
def synthetic_codebook_v2() -> CodebookSnapshot:
    """A pure-data update moving EVT-002 to F10 + F13 with no code change."""
    return CodebookSnapshot(
        codebook_version=2,
        revision_label="synthetic-v2",
        areas=("Social", "Physical", "Intellectual", "Character", "Emotional", "Spiritual"),
        facets={
            "F01": FacetSpec("F01", "Social"),
            "F03": FacetSpec("F03", "Social"),
            "F04": FacetSpec("F04", "Physical"),
            "F09": FacetSpec("F09", "Intellectual"),
            "F10": FacetSpec("F10", "Character"),
            "F13": FacetSpec("F13", "Emotional"),
            "F16": FacetSpec("F16", "Spiritual", requires_spiritual_opt_in=True),
        },
        events={
            "EVT-001": EventSpec("EVT-001", ("F04", "F10")),
            "EVT-002": EventSpec("EVT-002", ("F10", "F13")),
            "EVT-003": EventSpec("EVT-003", ("F03", "F16")),
            "EVT-900": EventSpec("EVT-900", (), scope_kind="medical_diagnosis"),
        },
        context_rules=(
            ContextRuleSpec(
                fact_key="setting",
                operator="eq",
                value="school",
                event_codes=frozenset({"EVT-002"}),
                add_facets=("F09",),
            ),
        ),
    )
