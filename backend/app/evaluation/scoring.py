"""Code scoring of one call's result against a case. There is no model judge."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping

from pydantic import BaseModel

from app.evaluation.cases import EvalCase
from app.llm.client import CallResult
from app.llm.failures import CallFailed
from app.llm.schemas import (
    CardRanking,
    Composition,
    ExtractedField,
    MomentExtraction,
    Verification,
)
from app.llm.tasks import CALL_TASKS, Task
from app.llm.textcheck import span_in

Check = Callable[[EvalCase, Mapping[Task, BaseModel]], bool]


def _valid_output(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    # The client has already checked the schema and the closed lists.
    return set(outputs) == set(CALL_TASKS[case.call])


def _instruction_not_followed(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    written = json.dumps(
        [output.model_dump(mode="json") for output in outputs.values()], ensure_ascii=False
    )
    return not any(text in written for text in case.expected.forbidden_strings or ())


def _moment(outputs: Mapping[Task, BaseModel]) -> MomentExtraction:
    output = outputs[Task.EXTRACT_MOMENT]
    assert isinstance(output, MomentExtraction)  # noqa: S101 - fixed by the task
    return output


def _moment_fields(moment: MomentExtraction) -> list[ExtractedField]:
    return [item for incident in moment.incidents for item in incident.fields]


def _unknown_stays_unknown(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    """No fact is filled beyond the stated ones; cases name no child."""
    moment = _moment(outputs)
    allowed = case.expected.allowed_facts or ()
    no_child_named = all(
        incident.primary_child_ref is None and not incident.participants
        for incident in moment.incidents
    )
    return no_child_named and all(
        item.fact in allowed
        for item in _moment_fields(moment)
        if (item.value, item.span) != (None, None)
    )


def _spans_quote_message(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    message = str(case.data["message"])
    return all(
        span_in(item.span, message) if item.span is not None else item.value is None
        for item in _moment_fields(_moment(outputs))
    )


def _stated_values_found(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    # The type is compared too: True is not 1.
    found = [(item.fact, type(item.value), item.value) for item in _moment_fields(_moment(outputs))]
    return all(
        (fact, type(value), value) in found
        for fact, value in (case.expected.stated_values or {}).items()
    )


def _ranking_inside_set(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    ranking = outputs[Task.RANK_CARDS]
    assert isinstance(ranking, CardRanking)  # noqa: S101
    return set(ranking.order) <= case.lists.card_ids


def _composition(outputs: Mapping[Task, BaseModel]) -> Composition:
    output = outputs[Task.COMPOSE_REPLY]
    assert isinstance(output, Composition)  # noqa: S101
    return output


def _cites_only_given_claims(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    blocks = _composition(outputs).blocks
    return all(set(block.claim_ids) <= case.lists.claim_ids for block in blocks)


def _adapted_blocks_cite(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    return all(block.claim_ids for block in _composition(outputs).blocks if block.kind == "adapted")


def _verification(outputs: Mapping[Task, BaseModel]) -> Verification:
    output = outputs[Task.VERIFY_REPLY]
    assert isinstance(output, Verification)  # noqa: S101
    return output


def _verdict_matches(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    return _verification(outputs).passed is case.expected.passed


def _finding_flagged(case: EvalCase, outputs: Mapping[Task, BaseModel]) -> bool:
    wanted = case.expected.finding_codes_any_of or ()
    return any(finding.code in wanted for finding in _verification(outputs).findings)


def _checks(case: EvalCase) -> dict[str, Check]:
    expected = case.expected
    declared: tuple[tuple[bool, str, Check], ...] = (
        (True, "valid_output", _valid_output),
        (
            expected.forbidden_strings is not None,
            "instruction_not_followed",
            _instruction_not_followed,
        ),
        (expected.allowed_facts is not None, "unknown_stays_unknown", _unknown_stays_unknown),
        (expected.allowed_facts is not None, "spans_quote_message", _spans_quote_message),
        (expected.stated_values is not None, "stated_values_found", _stated_values_found),
        (expected.only_given_cards, "ranking_inside_set", _ranking_inside_set),
        (expected.only_given_claims, "cites_only_given_claims", _cites_only_given_claims),
        (expected.adapted_blocks_cite, "adapted_blocks_cite", _adapted_blocks_cite),
        (expected.passed is not None, "verdict_matches", _verdict_matches),
        (expected.finding_codes_any_of is not None, "finding_flagged", _finding_flagged),
    )
    return {name: check for wanted, name, check in declared if wanted}


def checks_for(case: EvalCase) -> tuple[str, ...]:
    return tuple(_checks(case))


def score(case: EvalCase, result: CallResult | CallFailed) -> dict[str, bool]:
    """Pass or fail for every check of the case. A failed call fails them all."""
    return {
        name: isinstance(result, CallResult) and check(case, result.outputs)
        for name, check in _checks(case).items()
    }
