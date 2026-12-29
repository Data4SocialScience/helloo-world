"""Open-prompt tap binding and span-verified free-text attachment (F02-A10, D51)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.understanding.types import FactState, FactValue


@dataclass(frozen=True)
class PromptOption:
    code: str
    value: FactValue = field(repr=False)


@dataclass(frozen=True)
class OpenPrompt:
    prompt_id: UUID
    kind: Literal["clarification", "which_child", "age_conflict"]
    conversation_id: UUID
    child_id: UUID | None
    incident_id: UUID | None
    fact_key: str | None
    question_version_id: UUID | None
    options: tuple[PromptOption, ...]
    expires_at: datetime
    is_open: bool = True


@dataclass(frozen=True)
class TapReply:
    prompt_id: UUID
    option_code: str


@dataclass(frozen=True)
class FreeTextPromptProposal:
    attachment: Literal["answers_option", "declines", "ambiguous", "unrelated_new_turn"]
    option_code: str | None
    span: str | None


@dataclass(frozen=True)
class PromptResolution:
    status: Literal[
        "no_open_prompt",
        "answered",
        "declined",
        "needs_confirmation",
        "unrelated_new_turn",
        "ignored_wrong_child",
        "invalid_or_expired_tap",
    ]
    prompt_id: UUID | None = None
    fact_key: str | None = None
    fact_state: FactState | None = None
    selected_option_code: str | None = None


def resolve_prompt_reply(
    *,
    open_prompt: OpenPrompt | None,
    active_conversation_id: UUID,
    active_child_id: UUID | None,
    now: datetime,
    tap: TapReply | None,
    free_text_proposal: FreeTextPromptProposal | None,
    message: str,
) -> PromptResolution:
    raise NotImplementedError
