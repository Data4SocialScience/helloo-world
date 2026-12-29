"""Intent classification validation, priority ordering (F02-S06, A15) and language routing."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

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


@dataclass(frozen=True)
class CorrectionPreviewSpec:
    """DECISION_PENDING: D12, D18 - one-tap preview, always requires Call D (K9)."""

    target_kind: Literal["moment", "setting", "event_time", "child", "household_fact", "other"]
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


def route_intents(
    *,
    proposed_intents: tuple[str, ...],
    language_status: LanguageStatus,
    message: str,
    correction_target_kind: str | None = None,
    correction_new_value_span: str | None = None,
) -> IntentRoute:
    raise NotImplementedError
