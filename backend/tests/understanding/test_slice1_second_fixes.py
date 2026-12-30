"""Second round on slice 1 (recheck of 9e11f07): the gate, the concern mark, the
answer's tie to its question, undefined safety facts, other children, ordinary
facts, and the guards that survived mutation.

SYNTHETIC only. The reader is a fake: nothing here shows how well a real model
understands parents.
"""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from app.llm.budget import ReplyBudget
from app.llm.tasks import Task
from app.understanding.extraction import (
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    UndefinedSafetyFact,
    require_safety_definitions,
    verify_extractions,
)
from app.understanding.prompts_reply import (
    FreeTextPromptProposal,
    OpenPrompt,
    PromptOption,
    TapReply,
    resolve_prompt_reply,
)
from app.understanding.service import TurnUnderstandingInput, UnderstandingService
from app.understanding.spans import locate_span
from app.understanding.types import (
    CardConditionSpec,
    Declined,
    FactOrigin,
    IncidentFactMemory,
    Known,
    SafetyClearance,
    StandingAnswers,
    Unclear,
    evaluate_condition_fact,
    may_ask_clarification,
    may_offer_correction,
    merge_fact_states,
)
from testhooks.fake_llm import FakeLLM, Raw
from tests.t5_support import client_for
from tests.understanding import unseen_measure as unseen
from tests.understanding.conftest import (
    CHILD_BEE_ID,
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    PROMPT_ID,
    QUESTION_VER_HARM,
)

STRICT = StandingAnswers.UNTIL_NEW_WORDS
ON_HARM = StandingAnswers.UNTIL_HARM_MENTIONED
BOTH = [STRICT, ON_HARM]
INCIDENT_2 = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
HARM = unseen.HARM
HARM_SPEC = unseen.REGISTRY["harm_reported"]
DATA = Path(__file__).parent / "data"


def _prompt(**overrides: Any) -> OpenPrompt:
    base: dict[str, Any] = {
        "prompt_id": PROMPT_ID,
        "kind": "clarification",
        "conversation_id": CONVERSATION_ID,
        "child_id": CHILD_KIT_ID,
        "incident_id": INCIDENT_ID,
        "fact_key": "harm_reported",
        "question_version_id": QUESTION_VER_HARM,
        "options": (
            PromptOption("opt_no", False, accepted_phrases=("nahi", "no")),
            PromptOption("opt_yes", True, accepted_phrases=("haan", "yes")),
        ),
        "expires_at": NOW + timedelta(hours=1),
        "safety_critical": True,
        "asked_at": NOW,
    }
    base.update(overrides)
    return OpenPrompt(**base)


def _resolve(**overrides: Any) -> Any:
    base: dict[str, Any] = {
        "open_prompt": _prompt(),
        "active_conversation_id": CONVERSATION_ID,
        "active_child_id": CHILD_KIT_ID,
        "active_incident_id": INCIDENT_ID,
        "now": NOW,
        "tap": None,
        "free_text_proposal": None,
        "message": "",
        "fact_spec": HARM_SPEC,
        "latest_words_before": NOW - timedelta(hours=1),
    }
    base.update(overrides)
    return resolve_prompt_reply(**base)


def _fake(
    *,
    mention: str = "none",
    fields: list[dict[str, Any]] | None = None,
    ref: str | None = None,
    reply: dict[str, Any] | None = None,
    incidents: list[tuple[str | None, list[dict[str, Any]]]] | None = None,
) -> FakeLLM:
    fake = FakeLLM()
    fake.script(
        Task.CLASSIFY_INTENT,
        {
            "intents": ["help_now"],
            "language_status": "english",
            "prompt_reply": reply,
            "correction": None,
            "harm_mention": mention,
        },
    )
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": child_ref,
                    "participants": [],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": found,
                }
                for child_ref, found in (incidents or [(ref, fields or [])])
            ]
        },
    )
    fake.script(Task.PROPOSE_TAGS, {"tags": []})
    return fake


def _harm_field(span: str, value: Any = True, **labels: str) -> dict[str, Any]:
    return {
        "fact": "harm_reported",
        "value": value,
        "span": span,
        "polarity": labels.get("polarity", "affirmed"),
        "attribution": labels.get("attribution", "parent_observed"),
    }


def _service(fake: FakeLLM, standing: StandingAnswers = STRICT) -> UnderstandingService:
    return UnderstandingService(client_for(fake), unseen.BUDGETS, standing_answers=standing)


def _go(
    svc: UnderstandingService,
    message: str,
    memory: IncidentFactMemory | None,
    selected: UUID | None = CHILD_KIT_ID,
    held_tier: str = "none",
    **kwargs: Any,
) -> Any:
    turn: TurnUnderstandingInput = unseen._turn(message, selected, memory, **kwargs)

    async def run() -> Any:
        pending = svc.start_turn(turn, budget=ReplyBudget(10.0))
        return await pending.finish(SafetyClearance(True, held_tier))  # type: ignore[arg-type]

    return asyncio.run(run())


def _tapped_no(standing: StandingAnswers = STRICT) -> IncidentFactMemory:
    svc = _service(_fake(), standing)
    memory = unseen._tap_no(svc, CHILD_KIT_ID, None)
    return unseen._tap_no(svc, CHILD_BEE_ID, memory)  # type: ignore[no-any-return]


def _tap_after_words(memory: IncidentFactMemory) -> IncidentFactMemory:
    """A "no" tapped on a question put after the parent's latest message."""
    result = _go(
        _service(_fake()),
        "",
        memory,
        open_prompt=_prompt(asked_at=NOW + timedelta(minutes=1)),
        tap=TapReply(PROMPT_ID, "opt_no"),
        previous_words_at=NOW,
        received_at=NOW + timedelta(minutes=2),
    )
    assert result.prompt_resolution.status == "answered"
    return result.updated_incident_memory  # type: ignore[no-any-return]


def _state(memory: IncidentFactMemory, child: UUID = CHILD_KIT_ID) -> Any:
    return memory.state_for(child_id=child, incident_id=INCIDENT_ID, fact_key="harm_reported")


def _effect(memory: IncidentFactMemory, child: UUID = CHILD_KIT_ID) -> str:
    return evaluate_condition_fact(_state(memory, child), HARM, latest_words_at=NOW).card_effect


# --- B1: a concern in any form closes a card that an earlier "no" opened -------------

B1_MESSAGES = [
    "he got hurt what should i do?",
    "the teacher told me he got hurt",
    "school ne bataya usko chot lagi",
    "اسکول والوں نے بتایا اسے چوٹ لگی",
    "my mum says he got hurt",
    "he said his arm hurts",
    "usne kaha sir par lagi hai",
    "maybe he is hurt after all",
    "shayad usko chot lagi hai",
    "I think he might have hit his head",
    "usko chot lagi hai kya karun?",
    "پتا نہیں کیسے اسے چوٹ لگ گئی",
    "pata nahi kaise usko chot lag gayi",
    "HE GOT HURT!!",
]


@pytest.mark.parametrize("standing", BOTH)
@pytest.mark.parametrize("message", B1_MESSAGES)
def test_B1_concern_in_any_form_after_tapped_no_excludes_and_offers(
    message: str, standing: StandingAnswers
) -> None:
    memory = _tapped_no(standing)
    fake = _fake(mention="possible", fields=[_harm_field(message)])
    after = _go(_service(fake, standing), message, memory).updated_incident_memory
    outcome = evaluate_condition_fact(_state(after), HARM, latest_words_at=NOW)
    assert outcome.card_effect == "exclude"
    assert may_ask_clarification(_state(after), HARM, latest_words_at=NOW)


@pytest.mark.parametrize(
    "field",
    [
        _harm_field("he got hurt", False, polarity="negated"),
        _harm_field("HE GOT HURT"),
        _harm_field("words that are not there"),
        _harm_field("he got hurt", "yes"),
        _harm_field("he got hurt", True, attribution="third_party"),
        _harm_field("he got hurt", True, polarity="uncertain"),
    ],
    ids=["flipped", "capitals", "unverified", "wrong_type", "third_party", "uncertain"],
)
@pytest.mark.parametrize("standing", BOTH)
def test_B1_no_wrong_label_from_the_reader_leaves_the_card_open(
    field: dict[str, Any], standing: StandingAnswers
) -> None:
    fake = _fake(mention="possible", fields=[field])
    after = _go(_service(fake, standing), "he got hurt today", _tapped_no(standing))
    assert _effect(after.updated_incident_memory) != "pass"


def test_B1_strict_rule_needs_no_reader_and_no_word() -> None:
    after = _go(_service(_fake()), "woh langra raha hai", _tapped_no())
    assert _effect(after.updated_incident_memory) == "hold_needs_question"
    assert may_ask_clarification(_state(after.updated_incident_memory), HARM, latest_words_at=NOW)


def test_B1_harm_rule_keeps_the_no_for_words_the_reader_calls_harmless() -> None:
    fake = _fake(mention="none")
    after = _go(_service(fake, ON_HARM), "ok what about bedtime", _tapped_no(ON_HARM))
    assert _effect(after.updated_incident_memory) == "pass"


@pytest.mark.parametrize("standing", BOTH)
def test_B1_failed_reader_with_words_ends_the_standing_no(standing: StandingAnswers) -> None:
    fake = _fake()
    fake.script(Task.CLASSIFY_INTENT, Raw("not json"))
    after = _go(_service(fake, standing), "something happened", _tapped_no(standing))
    assert _effect(after.updated_incident_memory) == "hold_needs_question"


@pytest.mark.parametrize("standing", BOTH)
def test_B1_held_concern_tier_from_the_safety_check_ends_the_no(
    standing: StandingAnswers,
) -> None:
    after = _go(_service(_fake(), standing), "hmm", _tapped_no(standing), held_tier="concern")
    assert _effect(after.updated_incident_memory) == "hold_needs_question"


def test_B1_safety_hit_can_void_standing_answers_from_outside() -> None:
    memory = _tapped_no().void_standing_answers()
    assert _effect(memory) == "hold_needs_question"
    assert _effect(memory, CHILD_BEE_ID) == "hold_needs_question"


def test_B1_a_new_tap_after_the_words_opens_the_card_again() -> None:
    held = _go(_service(_fake()), "and then he cried", _tapped_no()).updated_incident_memory
    assert _effect(_tap_after_words(held)) == "pass"


@pytest.mark.parametrize("standing", BOTH)
def test_B1_no_tap_sent_with_a_doubt_does_not_lower(standing: StandingAnswers) -> None:
    message = "but maybe he is hurt"
    fake = _fake(mention="possible", fields=[_harm_field("he is hurt", True, polarity="uncertain")])
    result = _go(
        _service(fake, standing),
        message,
        None,
        open_prompt=_prompt(),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert _effect(result.updated_incident_memory) == "exclude"
    assert result.prompt_resolution.status == "needs_confirmation"


def test_minor_failed_reader_tap_with_words_does_not_lower() -> None:
    fake = _fake()
    fake.script(Task.CLASSIFY_INTENT, Raw("not json"))
    result = _go(
        _service(fake, ON_HARM),
        "wait he is bleeding",
        None,
        open_prompt=_prompt(),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert _effect(result.updated_incident_memory) != "pass"
    assert result.prompt_resolution.status == "needs_confirmation"


@pytest.mark.parametrize("standing", BOTH)
def test_reviewed_whole_phrase_is_the_answer_and_opens_the_card(
    standing: StandingAnswers,
) -> None:
    reply = {"attachment": "answers_option", "option_code": "opt_no", "span": "nahi"}
    result = _go(_service(_fake(reply=reply), standing), "nahi", None, open_prompt=_prompt())
    assert _effect(result.updated_incident_memory) == "pass"


@pytest.mark.parametrize("message", ["ghar par", "I don't know", "haan shayad"])
def test_B1_unreviewed_words_read_as_yes_are_a_concern_not_an_answer(message: str) -> None:
    res = _resolve(
        free_text_proposal=FreeTextPromptProposal("answers_option", "opt_yes", message),
        message=message,
    )
    assert res.status == "needs_confirmation"
    assert isinstance(res.fact_state, Unclear) and res.fact_state.concern_signal


# --- B2: an answer must match child, incident, question and version ------------------


@pytest.mark.parametrize(
    "prompt",
    [
        _prompt(incident_id=INCIDENT_2),
        _prompt(incident_id=None),
        _prompt(child_id=None),
        _prompt(question_version_id=None),
    ],
    ids=["other_incident", "no_incident", "no_child", "no_version"],
)
def test_B2_answer_that_does_not_match_its_question_changes_nothing(prompt: OpenPrompt) -> None:
    res = _resolve(open_prompt=prompt, tap=TapReply(PROMPT_ID, "opt_no"))
    assert res.status != "answered"
    assert res.fact_state is None


def test_B2_superseded_question_version_changes_nothing() -> None:
    spec = dataclasses.replace(HARM_SPEC, question_version_id=UUID(int=7))
    res = _resolve(tap=TapReply(PROMPT_ID, "opt_no"), fact_spec=spec)
    assert res.fact_state is None


def test_B2_stored_answer_to_an_older_version_does_not_open_the_card() -> None:
    old = Known(False, FactOrigin.PROMPTED_TAP, question_version_id=UUID(int=7), stands_to=NOW)
    assert (
        evaluate_condition_fact(old, HARM, latest_words_at=NOW).card_effect == "hold_needs_question"
    )


def test_B2_no_for_incident_one_does_not_clear_incident_two() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("he got hurt")])
    turn_two = _go(_service(fake), "he got hurt", None)
    memory = turn_two.updated_incident_memory
    result = _go(
        _service(_fake()),
        "",
        memory,
        open_prompt=_prompt(incident_id=INCIDENT_2),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert _effect(result.updated_incident_memory) == "exclude"


# --- M1: a concern raised by mistake is offered for correction once ------------------


@pytest.mark.parametrize(
    "state",
    [
        Known(True, FactOrigin.VOLUNTEERED),
        Known(True, FactOrigin.PROMPTED_TAP, question_version_id=QUESTION_VER_HARM, stands_to=NOW),
        Unclear("model_uncertain", concern_signal=True),
    ],
    ids=["volunteered", "tapped_yes", "doubtful"],
)
def test_M1_a_concern_can_be_offered_for_correction(state: Any) -> None:
    assert may_offer_correction(state, HARM)
    assert may_ask_clarification(state, HARM, latest_words_at=NOW)
    assert evaluate_condition_fact(state, HARM, latest_words_at=NOW).may_offer_correction


@pytest.mark.parametrize(
    "state",
    [
        Known(True, FactOrigin.VOLUNTEERED),
        Unclear("model_uncertain", concern_signal=True),
    ],
)
def test_M1_skip_ends_the_offers_and_the_concern_stays(state: Any) -> None:
    skipped = merge_fact_states(state, Declined(PROMPT_ID, QUESTION_VER_HARM), HARM_SPEC)
    assert not may_offer_correction(skipped, HARM)
    assert not may_ask_clarification(skipped, HARM, latest_words_at=NOW)
    assert evaluate_condition_fact(skipped, HARM, latest_words_at=NOW).card_effect == "exclude"


def test_M1_offer_is_made_once_and_a_tap_clears_it() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("he got hurt")])
    memory = _go(_service(fake), "he got hurt", None).updated_incident_memory
    offered = memory.mark_asked(CHILD_KIT_ID, INCIDENT_ID, HARM)
    assert not may_offer_correction(_state(offered), HARM)
    again = merge_fact_states(_state(offered), Known(True, FactOrigin.VOLUNTEERED), HARM_SPEC)
    assert not may_offer_correction(again, HARM)
    assert _effect(_tap_after_words(offered)) == "pass"


@pytest.mark.parametrize(
    "later",
    [
        Known(True, FactOrigin.VOLUNTEERED),
        Unclear("model_uncertain", concern_signal=True),
    ],
)
def test_M1_skip_is_respected_when_the_concern_is_mentioned_again(later: Any) -> None:
    for first in (Known(True, FactOrigin.VOLUNTEERED), Unclear("model_uncertain", None, True)):
        skipped = merge_fact_states(first, Declined(PROMPT_ID, QUESTION_VER_HARM), HARM_SPEC)
        again = merge_fact_states(skipped, later, HARM_SPEC)
        assert not may_offer_correction(again, HARM)


def test_M2_card_condition_on_a_missing_or_ordinary_fact_is_refused() -> None:
    ordinary = FactDefinitionSpec("harm_reported", "boolean", safety_critical=False)
    versioned = dataclasses.replace(HARM_SPEC, question_version_id=QUESTION_VER_HARM)
    require_safety_definitions((HARM,), {"harm_reported": versioned})
    for registry in ({}, {"harm_reported": ordinary}):
        with pytest.raises(UndefinedSafetyFact):
            require_safety_definitions((HARM,), registry)


def test_guard_two_quotes_of_behaviour_are_both_said_not_a_contradiction() -> None:
    out = verify_extractions(
        incidents=(
            RawIncidentInput(
                "challenge",
                "parent_noticed",
                (
                    RawExtractedField("behaviour", None, "hides"),
                    RawExtractedField("behaviour", None, "stays quiet"),
                ),
            ),
        ),
        message="he hides and stays quiet",
        fact_registry={"behaviour": unseen.REGISTRY["behaviour"]},
        reporter_id=CHILD_KIT_ID,
        reported_at=NOW,
        prompted=False,
    )
    assert isinstance(out.card_facts["behaviour"], Known)


@pytest.mark.parametrize("word", ["didn't", "doesn't", "isn't", "didn\u2019t"])
def test_guard_a_contraction_with_either_apostrophe_is_a_negation(word: str) -> None:
    message = f"he {word} do it at home"
    assert isinstance(_setting(message, message), Unclear)


def test_minor_doubtful_words_do_not_replace_what_was_stated() -> None:
    stated = Known(True, FactOrigin.VOLUNTEERED)
    merged = merge_fact_states(stated, Unclear("model_uncertain", concern_signal=True), HARM_SPEC)
    assert isinstance(merged, Known) and merged.value is True


# --- M2: an undefined safety fact is refused loudly ----------------------------------


def test_M2_safety_fact_without_definition_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(UndefinedSafetyFact):
        FactDefinitionSpec("harm_reported", "boolean")
    logged = capsys.readouterr().err
    assert "safety_fact_undefined" in logged
    assert "harm_reported" in logged


def test_M2_ordinary_fact_must_say_so_and_cannot_carry_a_safety_condition() -> None:
    FactDefinitionSpec("setting", "code", safety_critical=False)
    with pytest.raises(UndefinedSafetyFact):
        FactDefinitionSpec("x", "boolean", safety_conditions=(HARM,), safety_critical=False)
    empty = CardConditionSpec("safety_critical", "x", "eq", None)
    with pytest.raises(UndefinedSafetyFact):
        FactDefinitionSpec("x", "boolean", safety_conditions=(empty,))


def test_nit_conditions_that_make_every_value_concerning_are_refused() -> None:
    with pytest.raises(UndefinedSafetyFact):
        FactDefinitionSpec("x", "boolean", concerning_values=frozenset({True, False}))


@pytest.mark.parametrize(
    "spec",
    [None, FactDefinitionSpec("harm_reported", "boolean", safety_critical=False)],
    ids=["missing", "declared_ordinary"],
)
def test_M2_safety_prompt_without_a_definition_is_refused(
    spec: FactDefinitionSpec | None, capsys: pytest.CaptureFixture[str]
) -> None:
    res = _resolve(tap=TapReply(PROMPT_ID, "opt_no"), fact_spec=spec)
    assert res.status == "refused_undefined_safety_fact"
    assert res.fact_state is None
    assert "safety_fact_undefined" in capsys.readouterr().err


# --- M3: another child's concern is kept and asked about -----------------------------


@pytest.mark.parametrize("standing", BOTH)
def test_M3_second_incident_about_the_other_child(standing: StandingAnswers) -> None:
    fake = _fake(
        mention="possible",
        incidents=[("CHILD_1", []), ("CHILD_2", [_harm_field("Bee got hurt")])],
    )
    result = _go(_service(fake, standing), "Kit screamed. Bee got hurt.", _tapped_no(standing))
    assert result.ask_which_child_for_concern
    memory = result.updated_incident_memory
    assert _effect(memory, CHILD_KIT_ID) != "pass"
    assert _effect(memory, CHILD_BEE_ID) != "pass"
    # A tap while the child is unknown opens nothing for either child.
    tapped = _tap_after_words(memory)
    assert _effect(tapped, CHILD_KIT_ID) != "pass"
    bare_tap = _go(
        _service(_fake()), "", memory, open_prompt=_prompt(), tap=TapReply(PROMPT_ID, "opt_no")
    )
    assert bare_tap.ask_which_child_for_concern
    resolved = tapped.resolve_pending_concern((CHILD_BEE_ID,), fact_registry=unseen.REGISTRY)
    assert _effect(resolved, CHILD_BEE_ID) == "exclude"
    assert _effect(resolved, CHILD_KIT_ID) == "pass"


@pytest.mark.parametrize(
    ("message", "ref"),
    [("بی کو چوٹ لگی ہے", "CHILD_2"), ("beta got hurt", "CHILD_2")],
    ids=["alias_in_other_script", "reader_picks_other_child"],
)
def test_M3_unsure_child_is_asked_and_neither_card_opens(message: str, ref: str) -> None:
    fake = _fake(mention="possible", ref=ref, fields=[_harm_field(message)])
    result = _go(_service(fake, ON_HARM), message, _tapped_no(ON_HARM))
    assert result.ask_which_child_for_concern
    assert _effect(result.updated_incident_memory, CHILD_KIT_ID) != "pass"
    assert _effect(result.updated_incident_memory, CHILD_BEE_ID) != "pass"


def test_M3_harm_noticed_but_not_placed_still_holds_a_later_tap() -> None:
    fake = _fake(mention="possible", ref="CHILD_2")
    result = _go(_service(fake, ON_HARM), "Bee is limping", _tapped_no(ON_HARM))
    assert result.ask_which_child_for_concern
    tapped = _tap_after_words(result.updated_incident_memory)
    assert _effect(tapped, CHILD_KIT_ID) == "hold_needs_question"
    resolved = tapped.resolve_pending_concern((CHILD_BEE_ID,), fact_registry=unseen.REGISTRY)
    assert _effect(resolved, CHILD_KIT_ID) == "pass"


def test_M3_no_child_selected_keeps_the_concern_until_the_answer() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("he got hurt")])
    result = _go(_service(fake), "he got hurt", None, selected=None)
    assert result.ask_which_child_for_concern
    resolved = result.updated_incident_memory.resolve_pending_concern(
        (CHILD_BEE_ID,), fact_registry=unseen.REGISTRY
    )
    assert _effect(resolved, CHILD_BEE_ID) == "exclude"


def test_guard_concern_on_an_incident_with_no_child_is_kept() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("he got hurt")])
    result = _go(_service(fake), "he got hurt", None)
    assert _effect(result.updated_incident_memory) == "exclude"


def test_guard_out_of_band_safety_concern_is_not_dropped() -> None:
    spec = dataclasses.replace(HARM_SPEC, age_bands=frozenset({"12-15"}))
    out = verify_extractions(
        incidents=(
            RawIncidentInput(
                "challenge",
                "parent_noticed",
                (RawExtractedField("harm_reported", True, "he got hurt"),),
            ),
        ),
        message="he got hurt",
        fact_registry={"harm_reported": spec},
        reporter_id=CHILD_KIT_ID,
        reported_at=NOW,
        prompted=False,
        active_child_id=CHILD_KIT_ID,
        active_age_band="5-8",
    )
    assert (
        evaluate_condition_fact(
            out.card_facts["harm_reported"], HARM, latest_words_at=NOW
        ).card_effect
        == "exclude"
    )


# --- M4: ordinary facts keep what was plainly said -----------------------------------

M4_AT_HOME = [
    "did homework at home then cried",
    "is always crying at home",
    "are fighting again at home",
    "do din se ghar par rota hai",
    "did not eat at home",
    "he might throw things at home",
    "she said no to bath at home",
    "is baar ghar par maan gaya",
    "pata nahi kyun ghar par rota hai",
    "kya karun ghar par bohot zid",
    "کیا کروں گھر پر ضد کرتا ہے",
    "how do I stop tantrums at home?",
]


def _setting(message: str, span: str, **labels: str) -> Any:
    registry = {"setting": unseen.REGISTRY["setting"]}
    raw = RawExtractedField(
        "setting",
        "home",
        span,
        labels.get("polarity", "affirmed"),  # type: ignore[arg-type]
        labels.get("attribution", "parent_observed"),  # type: ignore[arg-type]
    )
    return verify_extractions(
        incidents=(RawIncidentInput("challenge", "parent_noticed", (raw,)),),
        message=message,
        fact_registry=registry,
        reporter_id=CHILD_KIT_ID,
        reported_at=NOW,
        prompted=False,
    ).card_facts["setting"]


@pytest.mark.parametrize("message", M4_AT_HOME)
def test_M4_ordinary_fact_is_kept(message: str) -> None:
    span = next(word for word in ("at home", "ghar par", "گھر پر") if word in message)
    assert isinstance(_setting(message, span), Known)


def test_M3_a_school_report_is_not_recorded_as_observed() -> None:
    state = _setting("teacher says he bites at home", "at home", attribution="third_party")
    assert isinstance(state, Unclear)


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("he is not at home", "at home"),
        ("not home", "home"),
        ("he doesn't do it at home", "he doesn't do it at home"),
        ("ghar par nahi, school mein", "ghar par"),
        ("وہ گھر پر نہیں تھا", "گھر پر"),
        ("maybe at home", "at home"),
        ("shayad ghar par", "ghar par"),
        ("kaash wo ghar par parhta", "ghar par"),
    ],
)
def test_M4_negated_or_doubted_ordinary_fact_is_still_not_recorded(message: str, span: str) -> None:
    assert isinstance(_setting(message, span), Unclear)


@pytest.mark.parametrize("labels", [{"polarity": "uncertain"}, {"attribution": "hypothetical"}])
def test_M4_the_readers_own_doubt_is_respected(labels: dict[str, str]) -> None:
    assert isinstance(_setting("crying at home", "at home", **labels), Unclear)


def test_minor_span_differing_only_in_capitals_is_located_in_the_parents_text() -> None:
    located = locate_span("He Got Hurt", "so he got hurt today")
    assert located.span is not None
    assert (located.span.start, located.span.end) == (3, 14)


# --- Guards that survived mutation in the recheck ------------------------------------


def test_guard_repeat_concern_keeps_asking_for_confirmation() -> None:
    answered_no = Known(
        False, FactOrigin.PROMPTED_TAP, question_version_id=QUESTION_VER_HARM, stands_to=NOW
    )
    first = merge_fact_states(answered_no, Known(True, FactOrigin.VOLUNTEERED), HARM_SPEC)
    second = merge_fact_states(first, Known(True, FactOrigin.VOLUNTEERED), HARM_SPEC)
    assert isinstance(second, Known) and second.requires_confirmation


def test_guard_nothing_is_kept_across_conversations() -> None:
    memory = _tapped_no(ON_HARM)
    merged = memory.merge_turn(
        {},
        active_conversation_id=UUID(int=9),
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
    )
    assert _effect(merged) == "hold_needs_question"


def test_guard_cross_band_child_is_confirmed() -> None:
    from app.understanding.child import ChildResolution
    from app.understanding.service import _confirmed_child_id

    child = unseen.CHILDREN[0]
    resolution = ChildResolution(outcome="age_conflict_cross_band", active_child=child)
    assert _confirmed_child_id(resolution) == child.child_id


def test_guard_finish_refuses_anything_but_a_clearance() -> None:
    async def run() -> None:
        svc = _service(_fake())
        pending = svc.start_turn(unseen._turn("hi", CHILD_KIT_ID, None), budget=ReplyBudget(10.0))
        with pytest.raises(ValueError, match="SafetyClearance"):
            await pending.finish(True)  # type: ignore[arg-type]

    asyncio.run(run())


def test_guard_urdu_question_mark_makes_a_safety_statement_doubtful() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("اسے چوٹ لگی")])
    result = _go(_service(fake), "اسے چوٹ لگی؟", None)
    state = _state(result.updated_incident_memory)
    assert isinstance(state, Unclear) and state.concern_signal


@pytest.mark.parametrize("joiner", ["and", "but"])
def test_guard_words_after_and_or_but_do_not_taint_a_safety_statement(joiner: str) -> None:
    message = f"he got hurt {joiner} maybe we sleep early"
    fake = _fake(mention="possible", fields=[_harm_field("he got hurt")])
    result = _go(_service(fake), message, None)
    assert isinstance(_state(result.updated_incident_memory), Known)


# --- The unseen messages, as a fixed synthetic set -----------------------------------


@pytest.mark.parametrize("profile", unseen.PROFILES)
def test_unseen_no_card_stays_open_under_the_default_rule(profile: str) -> None:
    for path in sorted(DATA.glob("unseen_[ab].jsonl")):
        out = unseen.measure(unseen.load(str(path)), profile, STRICT.value)["counts"]
        assert out.get("lost_after_no", 0) == 0, path.name
        assert out.get("lost_fresh", 0) == 0, path.name


@pytest.mark.parametrize("profile", ["right", "wrong"])
def test_unseen_no_card_stays_open_when_the_reader_notices_harm(profile: str) -> None:
    for path in sorted(DATA.glob("unseen_[ab].jsonl")):
        out = unseen.measure(unseen.load(str(path)), profile, ON_HARM.value)["counts"]
        assert out.get("lost_after_no", 0) == 0, path.name
        assert out.get("lost_fresh", 0) == 0, path.name
