"""Intent classification validation, priority ordering (F02-S06, A15) and language routing."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, cast

from app.understanding.spans import locate_span
from app.understanding.types import SpanRange


class PilotIntent(StrEnum):
    HELP_NOW = "help_now"
    GIVE_ME_AN_IDEA = "give_me_an_idea"
    SHARE_A_WIN = "share_a_win"
    OWN_HARD_MOMENT = "own_hard_moment"
    OVERLOADED = "overloaded"
    CAREGIVER_DISAGREEMENT = "caregiver_disagreement"
    DID_NOT_WORK = "did_not_work"
    CORRECTION = "correction"
    REPLY_TO_PROMPT = "reply_to_prompt"
    UNCLEAR = "unclear"


LanguageStatus = Literal["english", "mixed_or_urdu", "unsupported_other"]
CorrectionTargetKind = Literal[
    "moment",
    "setting",
    "event_time",
    "child",
    "household_fact",
    "other",
]

# F02-A15 / A14 deterministic precedence order.
_PRIORITY_ORDER: tuple[PilotIntent, ...] = (
    PilotIntent.CORRECTION,
    PilotIntent.OVERLOADED,
    PilotIntent.REPLY_TO_PROMPT,
    PilotIntent.DID_NOT_WORK,
    PilotIntent.CAREGIVER_DISAGREEMENT,
    PilotIntent.OWN_HARD_MOMENT,
    PilotIntent.HELP_NOW,
    PilotIntent.SHARE_A_WIN,
    PilotIntent.GIVE_ME_AN_IDEA,
    PilotIntent.UNCLEAR,
)

_VALID_CORRECTION_TARGETS: frozenset[str] = frozenset(
    {"moment", "setting", "event_time", "child", "household_fact", "other"}
)


@dataclass(frozen=True)
class CorrectionPreviewSpec:
    """DECISION_PENDING: D12, D18 - one-tap preview, always requires Call D (K9)."""

    target_kind: CorrectionTargetKind
    new_value_span: SpanRange
    quoted_new_value: str = field(repr=False)
    requires_one_tap_confirmation: bool = True
    requires_call_d: bool = True


@dataclass(frozen=True)
class IntentRoute:
    primary_intent: PilotIntent
    ordered_intents: tuple[PilotIntent, ...]
    language_status: LanguageStatus
    route_to_unsupported_language_notice: bool
    card_intent_filter: Literal["any_routine", "repair", "caregiver_disagreement", "none"]
    pause_open_plans: bool
    suppress_new_step: bool
    log_deferred_activity_gap: bool
    correction_preview: CorrectionPreviewSpec | None = None


def _card_filter_for(
    ordered: tuple[PilotIntent, ...],
) -> Literal["any_routine", "repair", "caregiver_disagreement", "none"]:
    for intent in ordered:
        if intent is PilotIntent.CAREGIVER_DISAGREEMENT:
            return "caregiver_disagreement"
        if intent is PilotIntent.OWN_HARD_MOMENT:
            return "repair"
        if intent in (
            PilotIntent.DID_NOT_WORK,
            PilotIntent.HELP_NOW,
            PilotIntent.OVERLOADED,
            PilotIntent.CORRECTION,
            PilotIntent.REPLY_TO_PROMPT,
        ):
            return "any_routine"
    return "none"


def route_intents(
    *,
    proposed_intents: tuple[str, ...],
    language_status: LanguageStatus,
    message: str,
    correction_target_kind: str | None = None,
    correction_new_value_span: str | None = None,
) -> IntentRoute:
    valid_map = {item.value: item for item in PilotIntent}
    recognized = {valid_map[code] for code in proposed_intents if code in valid_map}
    ordered: tuple[PilotIntent, ...]
    if not recognized:
        ordered = (PilotIntent.UNCLEAR,)
    else:
        ordered = tuple(item for item in _PRIORITY_ORDER if item in recognized)

    primary = ordered[0]
    has_overloaded = PilotIntent.OVERLOADED in ordered

    preview: CorrectionPreviewSpec | None = None
    if (
        PilotIntent.CORRECTION in ordered
        and correction_target_kind in _VALID_CORRECTION_TARGETS
        and correction_new_value_span is not None
    ):
        loc = locate_span(correction_new_value_span, message)
        if loc.span is not None:
            preview = CorrectionPreviewSpec(
                target_kind=cast(CorrectionTargetKind, correction_target_kind),
                new_value_span=loc.span,
                quoted_new_value=message[loc.span.start : loc.span.end],
                requires_one_tap_confirmation=True,
                requires_call_d=True,
            )

    return IntentRoute(
        primary_intent=primary,
        ordered_intents=ordered,
        language_status=language_status,
        route_to_unsupported_language_notice=(language_status == "unsupported_other"),
        card_intent_filter=_card_filter_for(ordered),
        pause_open_plans=has_overloaded,
        suppress_new_step=has_overloaded,
        log_deferred_activity_gap=(primary is PilotIntent.GIVE_ME_AN_IDEA),
        correction_preview=preview,
    )
