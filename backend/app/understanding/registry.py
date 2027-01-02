"""Fact definitions for one turn, built from T4's typed readers.

The facts are those the given card versions ask about, and the moment's own
details. A card or question that cannot be read adds nothing: T8 then finds no
definition for it and refuses the card.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from uuid import UUID

from app.content.reads import QuestionCandidate, read_card, read_question
from app.records import FamilyTransaction
from app.understanding.extraction import (
    MOMENT_FIELD_CODES,
    FactDefinitionSpec,
    UndefinedSafetyFact,
)
from app.understanding.prompts_reply import PromptOption
from app.understanding.types import CardConditionSpec, FactValue, strict_equals


@dataclass(frozen=True)
class Question:
    version_id: UUID
    fact_key: str
    fact_revision: UUID
    options: tuple[PromptOption, ...] = field(repr=False)


@dataclass(frozen=True)
class Registry:
    definitions: Mapping[str, FactDefinitionSpec] = field(repr=False)
    # Current reviewed questions, by question version.
    questions: Mapping[UUID, Question] = field(repr=False)

    def question_for(self, fact_key: str) -> Question | None:
        spec = self.definitions.get(fact_key)
        if spec is None or spec.question_version_id is None:
            return None
        return self.questions.get(spec.question_version_id)

    def code_for(self, fact_key: str, value: FactValue) -> str | None:
        """The token a stated value is stored as; None when it has none."""
        question = self.question_for(fact_key)
        if question is not None:
            for option in question.options:
                if strict_equals(option.value, value):
                    return option.code
        if type(value) is bool:
            return "true" if value else "false"
        return value if type(value) is str else None

    def value_for(self, fact_key: str, code: str) -> FactValue | None:
        question = self.question_for(fact_key)
        if question is not None:
            for option in question.options:
                if option.code == code:
                    return option.value
        spec = self.definitions.get(fact_key)
        if spec is None:
            return None
        if spec.value_type == "boolean":
            return {"true": True, "false": False}.get(code)
        return code if spec.value_type == "code" else None


# The details a moment is described by. Ordinary, quoted, never a card's fact.
_DETAILS = {
    code: FactDefinitionSpec(code, "span_only", safety_critical=False)
    for code in sorted(MOMENT_FIELD_CODES)
}


def _typed(value: object) -> str | int | bool | tuple[str, ...]:
    if isinstance(value, float):
        return int(value)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    assert isinstance(value, (str, int, bool))  # noqa: S101 - T4 checks operands
    return value


def build(tx: FamilyTransaction, card_versions: Iterable[UUID]) -> Registry:
    conditions: dict[str, list[CardConditionSpec]] = {}
    kinds: dict[str, str] = {}
    safety: set[str] = set()
    versions: dict[str, set[UUID]] = {}
    questions: dict[UUID, Question] = {}
    allowed: dict[str, set[str]] = {}
    read: dict[tuple[UUID, UUID], QuestionCandidate | None] = {}
    for card_version in card_versions:
        card = read_card(tx, card_version)
        if card is None:
            continue
        for condition in card.conditions:
            key = (condition.question_version_id, condition.fact_version_id)
            if key not in read:
                read[key] = read_question(tx, *key)
            question = read[key]
            if question is None:
                continue
            name = question.fact.key
            kinds[name] = question.fact.value_type
            versions.setdefault(name, set()).add(question.version_id)
            questions[question.version_id] = Question(
                question.version_id,
                name,
                question.fact.version_id,
                tuple(PromptOption(o.code, _typed(o.value)) for o in question.options),
            )
            if question.fact.value_type in ("code", "list"):
                allowed.setdefault(name, set()).update(str(o.value) for o in question.options)
            if condition.kind == "safety_critical":
                safety.add(name)
                conditions.setdefault(name, []).append(
                    CardConditionSpec(
                        "safety_critical",
                        name,
                        condition.operator,  # type: ignore[arg-type]
                        None if condition.value is None else _typed(condition.value),
                        condition.exclusion,
                        question.version_id,
                    )
                )

    definitions: dict[str, FactDefinitionSpec] = dict(_DETAILS)
    for name, value_type in kinds.items():
        # Two current wordings of one question: no answer to either opens a card.
        current = next(iter(versions[name])) if len(versions[name]) == 1 else None
        try:
            definitions[name] = FactDefinitionSpec(
                name,
                value_type,  # type: ignore[arg-type]
                frozenset(allowed.get(name, ())),
                safety_conditions=tuple(conditions.get(name, ())),
                safety_critical=name in safety,
                question_version_id=current,
            )
        except UndefinedSafetyFact:
            # Logged by the constructor. With no definition T8 refuses the card.
            definitions.pop(name, None)
    return Registry(MappingProxyType(definitions), MappingProxyType(questions))
