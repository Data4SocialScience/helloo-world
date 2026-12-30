"""T7 Slice 1: intent classification, span-verified fact extraction, child
resolution, open-prompt attachment, and data-driven SPICES tagging.

Safety assessment belongs to T6 and always runs first (SR-02). No routine
understanding output is released without an explicit SafetyClearance token.
"""

from app.understanding.types import (
    CardConditionSpec,
    ConcernSpecProtocol,
    ConditionOutcome,
    Contradicted,
    Declined,
    FactOrigin,
    FactState,
    IncidentFactMemory,
    Known,
    SafetyClearance,
    SpanRange,
    StandingAnswers,
    TriBool,
    Unclear,
    Unknown,
    evaluate_condition_fact,
    may_ask_clarification,
    may_offer_correction,
    merge_fact_states,
)

__all__ = [
    "CardConditionSpec",
    "ConcernSpecProtocol",
    "ConditionOutcome",
    "Contradicted",
    "Declined",
    "FactOrigin",
    "FactState",
    "IncidentFactMemory",
    "Known",
    "SafetyClearance",
    "SpanRange",
    "StandingAnswers",
    "TriBool",
    "Unclear",
    "Unknown",
    "evaluate_condition_fact",
    "may_ask_clarification",
    "may_offer_correction",
    "merge_fact_states",
]
