"""Strict output schemas, one per task, and the closed lists that come in with
each call. No clinical list is held in code (founder record 11): the only fixed
values are those the specification fixes (SR-20 sections 1 and 3, TD section 5).

The answer to a call is one JSON object with one key per task.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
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

# The version of these schemas; a prompt file names the one it was written for.
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class ClosedLists:
    """Allowed values for one call, from reviewed data. An empty set allows
    nothing."""

    tiers: frozenset[str] = field(default_factory=frozenset)
    rule_ids: frozenset[str] = field(default_factory=frozenset)
    trigger_codes: frozenset[str] = field(default_factory=frozenset)
    resolution_options: frozenset[str] = field(default_factory=frozenset)
    intents: frozenset[str] = field(default_factory=frozenset)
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


Tier = Annotated[str, AfterValidator(_check_listed("tiers")), _marked("tiers")]
RuleId = Annotated[str, AfterValidator(_check_listed("rule_ids")), _marked("rule_ids")]
TriggerCode = Annotated[
    str, AfterValidator(_check_listed("trigger_codes")), _marked("trigger_codes")
]
OptionCode = Annotated[
    str, AfterValidator(_check_listed("resolution_options")), _marked("resolution_options")
]
Intent = Annotated[str, AfterValidator(_check_listed("intents")), _marked("intents")]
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


class IntentClassification(_Strict):
    intents: list[Intent] = Field(min_length=1)


class ExtractedField(_Strict):
    fact: Fact
    value: str | int | bool | None
    span: str | None


class MomentExtraction(_Strict):
    fields: list[ExtractedField]
    child_ref: ChildRef | None


class TagProposal(_Strict):
    event_type: EventType | None


def _unique(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise PydanticCustomError("duplicate_item", "an item is repeated")
    return values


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
