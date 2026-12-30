"""Data-driven SPICES codebook, Matrix Q, context rules, DR-09 and D34 overrides."""

from __future__ import annotations

from app.understanding.codebook import (
    CodebookSnapshot,
    apply_parent_area_override,
    derive_tags,
    recompute_tags_for_codebook,
)
from app.understanding.types import FactOrigin, Known, SpanRange, Unknown


def test_codebook_from_data_and_version_swap_require_zero_code_changes(
    synthetic_codebook_v1: CodebookSnapshot,
    synthetic_codebook_v2: CodebookSnapshot,
) -> None:
    loaded = CodebookSnapshot.from_data(
        {
            "codebook_version": 9,
            "revision_label": "v0.9-data",
            "areas": ["Social", "Physical"],
            "facets": [{"facet_id": "F01", "area": "Social"}],
            "events": [{"event_code": "EVT-777", "default_facets": ["F01"]}],
            "context_rules": [],
        }
    )
    assert loaded.codebook_version == 9
    tags_9 = derive_tags(
        codebook=loaded,
        proposed_event_code="EVT-777",
        verified_facts={},
        spiritual_opt_in=False,
    )
    assert (tags_9.facets, tags_9.areas, tags_9.canonical_event_code) == (
        ("F01",),
        ("Social",),
        "EVT_777",
    )

    v1_tags = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-002",
        verified_facts={},
        spiritual_opt_in=False,
    )
    v2_tags = derive_tags(
        codebook=synthetic_codebook_v2,
        proposed_event_code="EVT-002",
        verified_facts={},
        spiritual_opt_in=False,
    )
    assert v1_tags.areas == ("Character",)
    assert v2_tags.areas == ("Character", "Emotional")


def test_context_rules_apply_only_on_known_facts_and_spiritual_respects_opt_in(
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    # Unknown setting must NOT fire school context rule:
    unknown_setting = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-002",
        verified_facts={"setting": Unknown("not_stated")},
        spiritual_opt_in=False,
    )
    assert unknown_setting.facets == ("F10",)

    # Known setting='school' adds F09 (Intellectual):
    known_school = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-002",
        verified_facts={"setting": Known("school", FactOrigin.VOLUNTEERED, SpanRange(0, 6))},
        spiritual_opt_in=False,
    )
    assert known_school.facets == ("F10", "F09")
    assert known_school.areas == ("Character", "Intellectual")

    # EVT-003 has F03 + F16 (Spiritual): F16 hidden unless opt-in and explicit meaning.
    ordinary_thanks = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-003",
        verified_facts={},
        spiritual_opt_in=False,
        explicit_spiritual_meaning=False,
    )
    assert ordinary_thanks.facets == ("F03",)
    assert ordinary_thanks.areas == ("Social",)

    opted_in_meaning = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-003",
        verified_facts={},
        spiritual_opt_in=True,
        explicit_spiritual_meaning=True,
    )
    assert opted_in_meaning.facets == ("F03", "F16")
    assert opted_in_meaning.areas == ("Social", "Spiritual")


def test_DR09_F03_S12_F05_AC03_out_of_scope_event_and_suggestion_marker(
    synthetic_codebook_v1: CodebookSnapshot,
) -> None:
    out = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-900",
        verified_facts={},
        spiritual_opt_in=False,
    )
    assert out.scope_kind == "medical_diagnosis"
    assert out.is_app_suggestion is True
    assert out.parent_override is False


def test_D34_F05_AC08_AC13_parent_override_survives_recompute_and_expired_freezes_event(
    synthetic_codebook_v1: CodebookSnapshot,
    synthetic_codebook_v2: CodebookSnapshot,
) -> None:
    initial = derive_tags(
        codebook=synthetic_codebook_v1,
        proposed_event_code="EVT-002",
        verified_facts={"setting": Known("home", FactOrigin.VOLUNTEERED, SpanRange(0, 4))},
        spiritual_opt_in=False,
    )
    overridden = apply_parent_area_override(
        initial, chosen_area="Social", codebook=synthetic_codebook_v1
    )
    assert overridden.parent_override is True
    assert overridden.is_app_suggestion is False
    assert overridden.areas == ("Social",)

    # F05-AC08: codebook re-applied -> parent's choice stays!
    after_v2 = recompute_tags_for_codebook(
        overridden,
        new_codebook=synthetic_codebook_v2,
        stored_closed_list_facts={"setting": Known("school", FactOrigin.PROFILE_OR_HOUSEHOLD)},
        spiritual_opt_in=False,
        source_text_expired=True,
    )
    assert after_v2.parent_override is True
    assert after_v2.areas == ("Social",)

    # F05-AC13: non-overridden entry whose source text expired -> event_code frozen,
    # code-derived areas recomputed from corrected closed-list setting ('school') with 0 LLM calls!
    recomputed_expired = recompute_tags_for_codebook(
        initial,
        new_codebook=synthetic_codebook_v2,
        stored_closed_list_facts={"setting": Known("school", FactOrigin.PROFILE_OR_HOUSEHOLD)},
        spiritual_opt_in=False,
        source_text_expired=True,
    )
    assert recomputed_expired.event_code == "EVT-002"
    assert recomputed_expired.facets == ("F10", "F13", "F09")
    assert recomputed_expired.areas == ("Character", "Emotional", "Intellectual")
