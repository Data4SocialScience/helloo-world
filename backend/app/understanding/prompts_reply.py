"""Open-prompt tap binding and span-verified free-text attachment (F02-A10, D51)."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID

from app.core.log import log_event
from app.understanding.spans import (
    has_clipped_negation,
    has_question_or_hedge,
    has_wish_or_hearsay,
    locate_span,
)
from app.understanding.types import (
    ConcernSpecProtocol,
    Declined,
    FactOrigin,
    FactState,
    FactValue,
    Known,
    Unclear,
)

_PHRASE_PLACEHOLDER_MARKERS = (
    "[REVIEWER_PHRASE:",
    "[REVIEWER_RULE:",
    "[REVIEWER_COPY:",
    "[POLICY_COPY:",
    "PLACEHOLDER_UNREVIEWED",
)
_EDGE_PUNCT = " \t\r\n.!?,;:\u061f\u06d4\u060c\u061b\"'()"


@dataclass(frozen=True)
class PromptOption:
    code: str
    value: FactValue = field(repr=False)
    accepted_phrases: tuple[str, ...] = field(default=(), repr=False)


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
    # When this question was put to the parent (the prompt row's opened_at).
    asked_at: datetime
    is_open: bool = True
    safety_critical: bool = False


@dataclass(frozen=True)
class TapReply:
    prompt_id: UUID
    option_code: str = field(repr=False)


@dataclass(frozen=True)
class FreeTextPromptProposal:
    attachment: Literal["answers_option", "declines", "ambiguous", "unrelated_new_turn"]
    option_code: str | None = field(default=None, repr=False)
    span: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class PromptResolution:
    status: Literal[
        "no_open_prompt",
        "answered",
        "declined",
        "needs_confirmation",
        "unrelated_new_turn",
        "ignored_wrong_child",
        "ignored_wrong_incident",
        "invalid_or_expired_tap",
        "refused_undefined_safety_fact",
        "stale_question",
    ]
    prompt_id: UUID | None = None
    fact_key: str | None = None
    fact_state: FactState | None = None
    selected_option_code: str | None = field(default=None, repr=False)
    # The whole message was a reviewed phrase: the answer and nothing else.
    reply_only: bool = False


def _normalize_whole_reply(text: str) -> str:
    norm = unicodedata.normalize("NFC", text).strip(_EDGE_PUNCT)
    return " ".join(norm.split()).casefold()


def _matches_reviewed_phrase(message: str, accepted_phrases: tuple[str, ...]) -> bool:
    if any(marker in message for marker in _PHRASE_PLACEHOLDER_MARKERS):
        return False
    # A question is not an answer: "no??" and "nahi?" ask.
    if "?" in message or "\u061f" in message:
        return False
    normalized_msg = _normalize_whole_reply(message)
    if not normalized_msg:
        return False
    for phrase in accepted_phrases:
        if any(marker in phrase for marker in _PHRASE_PLACEHOLDER_MARKERS):
            continue
        normalized_phrase = _normalize_whole_reply(phrase)
        if normalized_phrase and normalized_msg == normalized_phrase:
            return True
    return False


def _refusal(
    open_prompt: OpenPrompt,
    active_child_id: UUID | None,
    active_incident_id: UUID,
    fact_spec: ConcernSpecProtocol | None,
) -> PromptResolution | None:
    """A reply must match its question: child, incident, question and version."""

    def refused(
        status: Literal[
            "ignored_wrong_child",
            "ignored_wrong_incident",
            "invalid_or_expired_tap",
            "refused_undefined_safety_fact",
        ],
    ) -> PromptResolution:
        return PromptResolution(
            status=status, prompt_id=open_prompt.prompt_id, fact_key=open_prompt.fact_key
        )

    if open_prompt.child_id is not None and active_child_id != open_prompt.child_id:
        return refused("ignored_wrong_child")
    if open_prompt.fact_key is None:
        return None
    if open_prompt.child_id is None:
        return refused("ignored_wrong_child")
    if open_prompt.incident_id != active_incident_id:
        return refused("ignored_wrong_incident")

    defined = fact_spec is not None and fact_spec.is_safety_critical
    if open_prompt.safety_critical and not defined:
        log_event(
            "safety_fact_undefined",
            "error",
            fact=open_prompt.fact_key,
            problem="prompt_without_definition",
        )
        return refused("refused_undefined_safety_fact")
    if fact_spec is not None and fact_spec.is_safety_critical:
        version = open_prompt.question_version_id
        if version is None or fact_spec.question_version_id not in (None, version):
            log_event("prompt_question_version_mismatch", "warning", fact=open_prompt.fact_key)
            return refused("invalid_or_expired_tap")
    return None


def resolve_prompt_reply(
    *,
    open_prompt: OpenPrompt | None,
    active_conversation_id: UUID,
    active_child_id: UUID | None,
    active_incident_id: UUID,
    now: datetime,
    tap: TapReply | None,
    free_text_proposal: FreeTextPromptProposal | None,
    message: str,
    latest_words_before: datetime,
    fact_spec: ConcernSpecProtocol | None = None,
) -> PromptResolution:
    """``latest_words_before`` is when the parent last wrote before this turn."""
    if open_prompt is None:
        if tap is not None:
            return PromptResolution(status="invalid_or_expired_tap")
        return PromptResolution(status="no_open_prompt")

    if (
        not open_prompt.is_open
        or open_prompt.conversation_id != active_conversation_id
        or now > open_prompt.expires_at
    ):
        if tap is not None or free_text_proposal is not None:
            return PromptResolution(
                status="invalid_or_expired_tap",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
            )
        return PromptResolution(status="no_open_prompt")

    if tap is None and free_text_proposal is None:
        return PromptResolution(status="no_open_prompt")

    refusal = _refusal(open_prompt, active_child_id, active_incident_id, fact_spec)
    if refusal is not None:
        return refusal

    # The answer covers this message, or, for a bare tap, what had been said when
    # the question was put.
    stands_to = now if message.strip() else open_prompt.asked_at
    overtaken = open_prompt.asked_at <= latest_words_before

    # A question stamped later than this turn comes from a wrong clock.
    from_the_future = open_prompt.asked_at > now

    def stale(option: PromptOption) -> bool:
        """An answer not to be taken. A safety "yes" always counts as a concern."""
        is_safety = fact_spec is not None and fact_spec.is_safety_critical
        if fact_spec is not None and is_safety and fact_spec.value_raises_concern(option.value):
            return False
        return from_the_future or (overtaken and is_safety)

    options_by_code = {opt.code: opt for opt in open_prompt.options}
    q_ver = open_prompt.question_version_id or open_prompt.prompt_id

    if tap is not None:
        if tap.prompt_id != open_prompt.prompt_id:
            return PromptResolution(
                status="invalid_or_expired_tap",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
            )
        if tap.option_code == "declined":
            if from_the_future:
                return PromptResolution(
                    status="stale_question",
                    prompt_id=open_prompt.prompt_id,
                    fact_key=open_prompt.fact_key,
                )
            return PromptResolution(
                status="declined",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
                fact_state=Declined(open_prompt.prompt_id, q_ver),
                selected_option_code="declined",
            )
        selected = options_by_code.get(tap.option_code)
        if selected is None:
            return PromptResolution(
                status="invalid_or_expired_tap",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
            )
        if stale(selected):
            return PromptResolution(
                status="stale_question",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
            )
        return PromptResolution(
            status="answered",
            prompt_id=open_prompt.prompt_id,
            fact_key=open_prompt.fact_key,
            fact_state=Known(
                value=selected.value,
                origin=FactOrigin.PROMPTED_TAP,
                span=None,
                question_version_id=open_prompt.question_version_id,
                prompt_id=open_prompt.prompt_id,
                stands_to=stands_to,
            ),
            selected_option_code=selected.code,
        )

    if free_text_proposal is None:
        return PromptResolution(status="no_open_prompt")

    if free_text_proposal.attachment == "unrelated_new_turn":
        return PromptResolution(
            status="unrelated_new_turn",
            prompt_id=open_prompt.prompt_id,
            fact_key=open_prompt.fact_key,
        )

    verified_span = (
        locate_span(free_text_proposal.span, message).span
        if free_text_proposal.span is not None
        else None
    )

    if free_text_proposal.attachment == "declines":
        if from_the_future:
            return PromptResolution(
                status="stale_question",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
            )
        if (
            verified_span is not None
            and not has_clipped_negation(message, verified_span)
            and not has_question_or_hedge(message, verified_span)
            and not has_wish_or_hearsay(message, verified_span)
        ):
            return PromptResolution(
                status="declined",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
                fact_state=Declined(open_prompt.prompt_id, q_ver),
            )
        return PromptResolution(
            status="needs_confirmation",
            prompt_id=open_prompt.prompt_id,
            fact_key=open_prompt.fact_key,
            fact_state=Unclear("ambiguous_prompt_reply", verified_span),
        )

    if free_text_proposal.attachment == "answers_option":
        selected = (
            options_by_code.get(free_text_proposal.option_code)
            if free_text_proposal.option_code is not None
            else None
        )
        if selected is not None and verified_span is not None:
            matched_whole = _matches_reviewed_phrase(message, selected.accepted_phrases)
            is_safety = fact_spec is not None and fact_spec.is_safety_critical
            # A safety fact is answered in words only by a clinician-reviewed
            # whole-message phrase; otherwise it is confirmed by tap.
            clean = not is_safety and not (
                has_clipped_negation(message, verified_span)
                or has_question_or_hedge(message, verified_span)
                or has_wish_or_hearsay(message, verified_span)
            )
            if (matched_whole or clean) and stale(selected):
                return PromptResolution(
                    status="stale_question",
                    prompt_id=open_prompt.prompt_id,
                    fact_key=open_prompt.fact_key,
                )
            if matched_whole or clean:
                return PromptResolution(
                    status="answered",
                    prompt_id=open_prompt.prompt_id,
                    fact_key=open_prompt.fact_key,
                    fact_state=Known(
                        value=selected.value,
                        origin=FactOrigin.PROMPTED_TEXT,
                        span=verified_span,
                        question_version_id=open_prompt.question_version_id,
                        prompt_id=open_prompt.prompt_id,
                        stands_to=stands_to,
                    ),
                    selected_option_code=selected.code,
                    reply_only=matched_whole,
                )
        if (
            selected is not None
            and fact_spec is not None
            and fact_spec.is_safety_critical
            and fact_spec.value_raises_concern(selected.value)
        ):
            # Not recorded as an answer, but it is a concern.
            return PromptResolution(
                status="needs_confirmation",
                prompt_id=open_prompt.prompt_id,
                fact_key=open_prompt.fact_key,
                fact_state=Unclear("ambiguous_prompt_reply", verified_span, concern_signal=True),
            )

    return PromptResolution(
        status="needs_confirmation",
        prompt_id=open_prompt.prompt_id,
        fact_key=open_prompt.fact_key,
        fact_state=Unclear("ambiguous_prompt_reply", verified_span),
    )
