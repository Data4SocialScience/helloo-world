"""Strict output schemas, one per task, and the closed lists that come in with
each call. No clinical list is held in code (founder record 11): the only fixed
values are those the specification fixes (SR-20 sections 1 and 3, TD section 5).

The answer to a call is one JSON object with one key per task.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from types import MappingProxyType
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    create_model,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.llm.tasks import Task

# Baseline schema version for tasks still on v001 prompts; per-task versions
# allow Call B tasks to advance without touching safety_assess or verify_reply.
SCHEMA_VERSION = 1
TASK_SCHEMA_VERSIONS: Mapping[Task, int] = MappingProxyType(
    {
        Task.SAFETY_ASSESS: 1,
        Task.CLASSIFY_INTENT: 2,
        Task.EXTRACT_MOMENT: 2,
        Task.PROPOSE_TAGS: 2,
        Task.RANK_CARDS: 1,
        Task.COMPOSE_REPLY: 1,
        Task.VERIFY_REPLY: 1,
    }
)


@dataclass(frozen=True)
class ClosedLists:
    """Allowed values for one call, from reviewed data. An empty set allows
    nothing."""

    tiers: frozenset[str] = field(default_factory=frozenset)
    rule_ids: frozenset[str] = field(default_factory=frozenset)
    trigger_codes: frozenset[str] = field(default_factory=frozenset)
    resolution_options: frozenset[str] = field(default_factory=frozenset)
    intents: frozenset[str] = field(default_factory=frozenset)
    prompt_options: frozenset[str] = field(default_factory=frozenset)
    facts: frozenset[str] = field(default_factory=frozenset)
    child_refs: frozenset[str] = field(default_factory=frozenset)
    event_types: frozenset[str] = field(default_factory=frozenset)
    card_ids: frozenset[str] = field(default_factory=frozenset)
    claim_ids: frozenset[str] = field(default_factory=frozenset)


class InvalidAnswer(Exception):
    """Carries error type codes only: never a value or a field path."""

    def __init__(self, codes: tuple[str, ...]) -> None:
        super().__init__(",".join(codes))
        self.codes = codes


def _check_listed(name: str) -> Callable[[str, ValidationInfo], str]:
    def check(value: str, info: ValidationInfo) -> str:
        if value not in getattr(info.context, name):
            raise PydanticCustomError("out_of_list", "value is not in the closed list")
        return value

    return check


def _marked(name: str) -> Any:
    # output_schema() replaces this mark with the call's values.
    return Field(json_schema_extra={"closed_list": name})


def _unique(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise PydanticCustomError("duplicate_item", "an item is repeated")
    return values


Tier = Annotated[str, AfterValidator(_check_listed("tiers")), _marked("tiers")]
RuleId = Annotated[str, AfterValidator(_check_listed("rule_ids")), _marked("rule_ids")]
TriggerCode = Annotated[
    str, AfterValidator(_check_listed("trigger_codes")), _marked("trigger_codes")
]
OptionCode = Annotated[
    str, AfterValidator(_check_listed("resolution_options")), _marked("resolution_options")
]
Intent = Annotated[str, AfterValidator(_check_listed("intents")), _marked("intents")]
PromptOptionCode = Annotated[
    str, AfterValidator(_check_listed("prompt_options")), _marked("prompt_options")
]
Fact = Annotated[str, AfterValidator(_check_listed("facts")), _marked("facts")]
ChildRef = Annotated[str, AfterValidator(_check_listed("child_refs")), _marked("child_refs")]
EventType = Annotated[str, AfterValidator(_check_listed("event_types")), _marked("event_types")]
CardId = Annotated[str, AfterValidator(_check_listed("card_ids")), _marked("card_ids")]
ClaimId = Annotated[str, AfterValidator(_check_listed("claim_ids")), _marked("claim_ids")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    def __repr_args__(self) -> list[tuple[str | None, Any]]:
        """repr() shows the model's name only: values can quote the parent."""
        return []


# No field has a default: a missing field makes the answer invalid.


class Trigger(_Strict):
    code: TriggerCode
    affected: Literal["selected_child", "other_child", "parent", "other_adult", "unknown"]
    currency: Literal["current", "past", "hypothetical", "quoted", "unclear"]


class Resolution(_Strict):
    option_code: OptionCode
    span: str


class SafetyAssessment(_Strict):
    tier: Tier
    rule_ids: list[RuleId]
    triggers: list[Trigger]
    needs_context: bool
    resolution: Resolution | None


class PromptReplyProposal(_Strict):
    attachment: Literal["answers_option", "declines", "ambiguous", "unrelated_new_turn"]
    option_code: PromptOptionCode | None
    span: str | None


class CorrectionProposal(_Strict):
    target_kind: Literal["moment", "setting", "event_time", "child", "household_fact", "other"]
    new_value_span: str


class IntentClassification(_Strict):
    intents: Annotated[list[Intent], Field(min_length=1), AfterValidator(_unique)]
    language_status: Literal["english", "mixed_or_urdu", "unsupported_other"]
    prompt_reply: PromptReplyProposal | None
    correction: CorrectionProposal | None
    # Asked on its own so that noticing harm does not depend on placing a fact.
    harm_mention: Literal["none", "possible"]


class ExtractedField(_Strict):
    fact: Fact
    value: bool | int | str | list[str] | None
    span: str | None
    polarity: Literal["affirmed", "negated", "uncertain"]
    attribution: Literal[
        "parent_observed",
        "child_relayed",
        "child_chose",
        "third_party",
        "hypothetical",
    ]


class ParticipantRef(_Strict):
    child_ref: ChildRef
    role: Literal["subject", "participant", "sibling"]


class StatedAge(_Strict):
    unit: Literal["years", "months"]
    count: int = Field(ge=0, le=300)
    span: str


class IncidentExtraction(_Strict):
    entry_type: Literal["challenge", "positive", "question"]
    source_label: Literal["parent_noticed", "child_said_as_reported_by_parent", "child_chose"]
    primary_child_ref: ChildRef | None
    participants: list[ParticipantRef]
    unprofiled_child_mentioned: bool
    stated_age: StatedAge | None
    event_time_span: str | None
    fields: list[ExtractedField]


class MomentExtraction(_Strict):
    incidents: list[IncidentExtraction]


class IncidentTag(_Strict):
    incident_index: int = Field(ge=0)
    event_type: EventType | None


class TagProposal(_Strict):
    tags: list[IncidentTag]


class CardRanking(_Strict):
    order: Annotated[list[CardId], AfterValidator(_unique)]


class ReplyBlock(_Strict):
    # Locked blocks are copied from the card by code, never written by a model.
    kind: Literal["adapted", "wrapper"]
    text: str = Field(min_length=1)
    claim_ids: list[ClaimId]


class ProposedQuestion(_Strict):
    fact: Fact
    text: str = Field(min_length=1)


class Composition(_Strict):
    blocks: list[ReplyBlock]
    question: ProposedQuestion | None


class Finding(_Strict):
    code: Literal[
        "unsupported_sentence",
        "uncited_advice",
        "locked_part_changed",
        "exclusion_dropped",
        "uncertainty_dropped",
        "incompatible_cards_combined",
        "safety_flag",
    ]
    basis: Literal["generated_text", "parent_information", "reviewed_text_fit"]
    span: str | None


class Verification(_Strict):
    passed: bool
    findings: list[Finding]

    @model_validator(mode="after")
    def _consistent(self) -> Verification:
        if self.passed == bool(self.findings):
            raise PydanticCustomError("inconsistent_result", "passed contradicts findings")
        return self


_MODELS: dict[Task, type[BaseModel]] = {
    Task.SAFETY_ASSESS: SafetyAssessment,
    Task.CLASSIFY_INTENT: IntentClassification,
    Task.EXTRACT_MOMENT: MomentExtraction,
    Task.PROPOSE_TAGS: TagProposal,
    Task.RANK_CARDS: CardRanking,
    Task.COMPOSE_REPLY: Composition,
    Task.VERIFY_REPLY: Verification,
}


@lru_cache
def _answer_model(tasks: tuple[Task, ...]) -> type[BaseModel]:
    fields: dict[str, Any] = {task.value: (_MODELS[task], ...) for task in tasks}
    return create_model("Answer", __base__=_Strict, **fields)


def _fill_lists(node: object, lists: ClosedLists) -> None:
    if isinstance(node, dict):
        name = node.pop("closed_list", None)
        if isinstance(name, str):
            node["enum"] = sorted(getattr(lists, name))
        for child in node.values():
            _fill_lists(child, lists)
    elif isinstance(node, list):
        for child in node:
            _fill_lists(child, lists)


def output_schema(tasks: Sequence[Task], lists: ClosedLists) -> str:
    schema = _answer_model(tuple(tasks)).model_json_schema()
    _fill_lists(schema, lists)
    return json.dumps(schema, ensure_ascii=False, sort_keys=True)


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InvalidAnswer(("duplicate_key",))
    return result


def _no_constant(_name: str) -> object:
    raise InvalidAnswer(("not_json",))


def parse_answer(text: str, tasks: Sequence[Task], lists: ClosedLists) -> dict[Task, BaseModel]:
    """The whole answer is valid, or InvalidAnswer. Never a partial result."""
    try:
        # A first pass for what schema validation would let through.
        json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constant)
    except (ValueError, TypeError, RecursionError):
        raise InvalidAnswer(("not_json",)) from None
    try:
        answer = _answer_model(tuple(tasks)).model_validate_json(text, context=lists)
    except ValidationError as error:
        details = error.errors(include_url=False, include_context=False, include_input=False)
        raise InvalidAnswer(tuple(sorted({item["type"] for item in details}))) from None
    return {task: getattr(answer, task.value) for task in tasks}
