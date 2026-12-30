"""The third evaluation of slice 1: an answer must be newer than the parent's
words, a hurt sibling, what others said, everyday negation, the minors, the nits
and the guards that survived.

SYNTHETIC only, with a fake reader: nothing here shows how well a real model
understands parents.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from app.llm.tasks import Task
from app.understanding.extraction import (
    FactDefinitionSpec,
    RawExtractedField,
    RawIncidentInput,
    UndefinedSafetyFact,
    require_safety_definitions,
    verify_extractions,
)
from app.understanding.prompts_reply import FreeTextPromptProposal, TapReply
from app.understanding.service import UnderstandingService
from app.understanding.types import (
    CardConditionSpec,
    Declined,
    FactOrigin,
    IncidentFactMemory,
    Known,
    StandingAnswers,
    Unclear,
    evaluate_condition_fact,
    may_ask_clarification,
    may_offer_correction,
    merge_fact_states,
)
from testhooks.fake_llm import Raw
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
from tests.understanding.test_slice1_second_fixes import (
    HARM,
    HARM_SPEC,
    _fake,
    _go,
    _harm_field,
    _prompt,
    _resolve,
    _service,
    _state,
)

STRICT = StandingAnswers.UNTIL_NEW_WORDS
ON_HARM = StandingAnswers.UNTIL_HARM_MENTIONED
MINUTE = timedelta(minutes=1)
DATA = Path(__file__).parent / "data"


def _answer(stands_to: Any = NOW, **kwargs: Any) -> Known:
    return Known(
        False,
        FactOrigin.PROMPTED_TAP,
        question_version_id=kwargs.pop("version", QUESTION_VER_HARM),
        stands_to=stands_to,
        **kwargs,
    )


def _effect(state: Any, latest: Any = NOW) -> str:
    return str(evaluate_condition_fact(state, HARM, latest_words_at=latest).card_effect)


def _asks(state: Any, latest: Any = NOW) -> bool:
    return may_ask_clarification(state, HARM, latest_words_at=latest)


# --- M1: an answer counts only if it is newer than the parent's words ----------------


def test_M1_the_gate_itself_closes_when_the_parent_has_written_since() -> None:
    assert _effect(_answer(), NOW) == "pass"
    assert _effect(_answer(), NOW + MINUTE) == "hold_needs_question"
    assert _effect(_answer(stands_to=None), NOW) == "hold_needs_question"


@pytest.mark.parametrize("standing", [STRICT, ON_HARM])
def test_M1_a_turn_that_was_never_saved_still_ends_the_answer(standing: StandingAnswers) -> None:
    """A cancelled, crashed or safety-routed turn: memory is unchanged, the
    database has the message."""
    memory = unseen._tap_no(_service(_fake(), standing), CHILD_KIT_ID, None)
    assert _effect(_state(memory), unseen.ASKED) == "pass"
    assert _effect(_state(memory), NOW) == "hold_needs_question"


def test_M1_old_tap_after_newer_words_does_not_open_the_card() -> None:
    result = _go(
        _service(_fake()),
        "",
        None,
        open_prompt=_prompt(asked_at=unseen.EARLIER - MINUTE),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert result.prompt_resolution.status == "stale_question"
    assert result.updated_incident_memory is None or (
        _effect(_state(result.updated_incident_memory)) != "pass"
    )


def test_M1_a_repeated_old_tap_leaves_the_concern() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("he is bleeding")])
    memory = _go(_service(fake), "wait he is bleeding", None).updated_incident_memory
    result = _go(
        _service(_fake()),
        "",
        memory,
        open_prompt=_prompt(asked_at=unseen.EARLIER - MINUTE),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert _effect(_state(result.updated_incident_memory)) == "exclude"


def test_M1_old_typed_phrase_is_refused_too() -> None:
    res = _resolve(
        open_prompt=_prompt(asked_at=NOW - timedelta(hours=3)),
        free_text_proposal=FreeTextPromptProposal("answers_option", "opt_no", "nahi"),
        message="nahi",
    )
    assert res.status == "stale_question"
    assert res.fact_state is None


def test_M1_an_old_yes_still_raises_the_concern() -> None:
    res = _resolve(
        open_prompt=_prompt(asked_at=NOW - timedelta(hours=3)),
        tap=TapReply(PROMPT_ID, "opt_yes"),
    )
    assert res.status == "answered"


def test_M1_a_saved_out_of_order_memory_cannot_restore_the_old_no() -> None:
    old = unseen._tap_no(_service(_fake()), CHILD_KIT_ID, None)
    _go(_service(_fake()), "he fell", old)
    # The last writer saves the older memory: the message time still wins.
    assert _effect(_state(old), NOW) == "hold_needs_question"


def test_M1_looser_rule_carries_only_answers_that_were_still_standing() -> None:
    memory = unseen._tap_no(_service(_fake()), CHILD_KIT_ID, None)
    harmless = _go(_service(_fake(), ON_HARM), "bedtime now", memory).updated_incident_memory
    assert _effect(_state(harmless), NOW) == "pass"
    # A message this memory never saw: previous_words_at is later than the answer.
    missed = memory.carry_standing(NOW - MINUTE, NOW)
    assert _effect(_state(missed), NOW) == "hold_needs_question"


def test_M1_the_re_check_is_offered_once() -> None:
    first = _answer()
    later = NOW + MINUTE
    assert _effect(first, later) == "hold_needs_question"
    assert _asks(first, later)
    again = merge_fact_states(first, _answer(stands_to=later, prompt_id=UUID(int=5)), HARM_SPEC)
    assert _effect(again, later) == "pass"
    assert _effect(again, later + MINUTE) == "hold_needs_question"
    assert not _asks(again, later + MINUTE)


def test_M1_skipping_the_re_check_ends_the_asking() -> None:
    skipped = merge_fact_states(_answer(), Declined(UUID(int=5), QUESTION_VER_HARM), HARM_SPEC)
    concern = merge_fact_states(skipped, Known(True, FactOrigin.VOLUNTEERED), HARM_SPEC)
    assert not _asks(concern)
    assert _effect(concern) == "exclude"


def test_M1_a_correction_uses_up_the_re_check() -> None:
    concern = Known(True, FactOrigin.VOLUNTEERED)
    corrected = merge_fact_states(concern, _answer(), HARM_SPEC)
    assert _effect(corrected) == "pass"
    assert not _asks(corrected, NOW + MINUTE)


def test_M1_marking_a_first_question_spends_nothing_on_an_unanswered_fact() -> None:
    memory = IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID)
    marked = memory.mark_asked(CHILD_KIT_ID, INCIDENT_ID, HARM)
    assert _asks(_state(marked))
    passing_no = memory.merge_turn(
        {"harm_reported": Known(False, FactOrigin.VOLUNTEERED)},
        active_conversation_id=CONVERSATION_ID,
        active_incident_id=INCIDENT_ID,
        active_child_id=CHILD_KIT_ID,
        fact_registry=unseen.REGISTRY,
    ).mark_asked(CHILD_KIT_ID, INCIDENT_ID, HARM)
    assert not _state(passing_no).reoffered


# --- Minor 3: a missing version opens nothing ----------------------------------------


def test_minor3_no_version_anywhere_never_opens_a_card() -> None:
    bare = CardConditionSpec("safety_critical", "harm_reported", "eq", True, True)
    state = _answer(version=None)
    assert (
        evaluate_condition_fact(state, bare, latest_words_at=NOW).card_effect
        == "hold_needs_question"
    )


@pytest.mark.parametrize("missing", ["spec", "condition"])
def test_minor3_definitions_must_name_the_question_version(missing: str) -> None:
    condition = CardConditionSpec(
        "safety_critical",
        "harm_reported",
        "eq",
        True,
        True,
        None if missing == "condition" else QUESTION_VER_HARM,
    )
    spec = FactDefinitionSpec(
        "harm_reported",
        "boolean",
        concerning_values=frozenset({True}),
        question_version_id=None if missing == "spec" else QUESTION_VER_HARM,
    )
    with pytest.raises(UndefinedSafetyFact):
        require_safety_definitions((condition,), {"harm_reported": spec})


# --- Minor 1 and 2 -------------------------------------------------------------------


@pytest.mark.parametrize("message", ["nahi?", "no??", "nahi؟", "no?!"])
def test_minor1_a_question_is_not_an_answer(message: str) -> None:
    res = _resolve(
        free_text_proposal=FreeTextPromptProposal(
            "answers_option", "opt_no", message.rstrip("?!؟")
        ),
        message=message,
    )
    assert res.status != "answered"


def test_minor2_the_rule_given_as_text_is_understood_and_a_wrong_one_refused() -> None:
    client = client_for(_fake())
    svc = UnderstandingService(client, unseen.BUDGETS, standing_answers="until_new_words")  # type: ignore[arg-type]
    assert svc.standing_answers is STRICT
    for wrong in (None, "strict", ""):
        with pytest.raises(ValueError, match="StandingAnswers"):
            UnderstandingService(client, unseen.BUDGETS, standing_answers=wrong)  # type: ignore[arg-type]


# --- M2: a hurt brother or sister ----------------------------------------------------


SIBLING_BY_WORD = [
    "Kit pushed his sister and she is bleeding",
    "usne chhoti behen ko dhakka diya, uske sar se khoon aa raha",
]
# The sibling is named only in another script: the code sees it only if the reader does.
SIBLING_BY_READER = "کٹ نے بی کو دھکا دیا، اس کا سر پھٹ گیا"


@pytest.mark.parametrize("message", SIBLING_BY_WORD)
def test_M2_sibling_harm_asks_which_child_from_the_words_alone(message: str) -> None:
    fake = _fake(mention="possible", ref="CHILD_1", fields=[_harm_field(message)])
    result = _go(_service(fake), message, None)
    assert result.ask_which_child_for_concern
    assert _effect(_state(result.updated_incident_memory, CHILD_BEE_ID)) == "exclude"


@pytest.mark.parametrize("message", [*SIBLING_BY_WORD, SIBLING_BY_READER])
def test_M2_sibling_harm_asks_which_child_when_the_reader_names_them(message: str) -> None:
    result = _go(_service(_with_sibling(message)), message, None)
    assert result.ask_which_child_for_concern
    assert _effect(_state(result.updated_incident_memory, CHILD_BEE_ID)) == "exclude"


def _with_sibling(message: str) -> Any:
    fake = _fake(mention="possible")
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": [{"child_ref": "CHILD_2", "role": "sibling"}],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": [_harm_field(message)],
                }
            ]
        },
    )
    return fake


# --- M3: what others said, and wishes, are not the parent's observation --------------


def _behaviour(message: str, span: str | None = None, **labels: str) -> Any:
    raw = RawExtractedField(
        "behaviour",
        None,
        span or message,
        labels.get("polarity", "affirmed"),  # type: ignore[arg-type]
        labels.get("attribution", "parent_observed"),  # type: ignore[arg-type]
    )
    return verify_extractions(
        incidents=(RawIncidentInput("challenge", "parent_noticed", (raw,)),),
        message=message,
        fact_registry={"behaviour": unseen.REGISTRY["behaviour"]},
        reporter_id=CHILD_KIT_ID,
        reported_at=NOW,
        prompted=False,
    ).card_facts["behaviour"]


@pytest.mark.parametrize("attribution", ["third_party", "parent_observed"])
@pytest.mark.parametrize(
    "message",
    [
        "my mother-in-law says she is rude and spoilt",
        "neighbour complained that he steals toys",
        "اس کی ٹیچر کہتی ہیں وہ جھوٹ بولتا ہے",
        "school walon ne kaha woh bachon ko marta hai",
        "a lady at the bus stop told me he swears",
    ],
)
def test_M3_another_persons_accusation_is_not_recorded(message: str, attribution: str) -> None:
    assert isinstance(_behaviour(message, attribution=attribution), Unclear)


@pytest.mark.parametrize(
    "message",
    [
        "if only he would sit and study",
        "I just want him to sleep on time",
        "اللہ کرے وہ وقت پر سو جائے",
        "umeed hai he finishes homework early",
    ],
)
def test_M3_a_wish_is_not_recorded(message: str) -> None:
    assert isinstance(_behaviour(message), Unclear)


@pytest.mark.parametrize(
    "message",
    [
        "I told him a hundred times and he leaves towels on the bed",
        "she said ok mum and then carried on painting the table",
        "he says he is not hungry and pushes the plate away",
        "I want him to stop screaming at dinner",
        "at nani's house he climbs on the sofa",
    ],
)
def test_M3_the_parents_own_observation_is_kept(message: str) -> None:
    assert isinstance(_behaviour(message), Known)


# --- M4: everyday "no", "don't", "never" ---------------------------------------------


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("he won't stop shouting", "shouting"),
        ("he won't stop shouting", "stop shouting"),
        ("I can't stop him crying at bedtime", "crying at bedtime"),
        ("she never stops talking back", "talking back"),
        ("when I say no he screams", "screams"),
        ("وہ دیواروں پر رنگ بھرنا نہیں چھوڑتا", "دیواروں پر رنگ بھرنا"),
    ],
)
def test_M4_a_behaviour_that_happens_is_kept(message: str, span: str) -> None:
    assert isinstance(_behaviour(message, span), Known)


@pytest.mark.parametrize(
    ("message", "span"),
    [
        ("he doesnt answer back", "answer back"),
        ("he didn't hit anyone", "hit anyone"),
        ("why won't he sit still at school", "sit still"),
        ("there is no day he doesn't fight", "fight"),
        ("بیٹی گالی بالکل نہیں دیتی", "گالی"),
        ("beta chori bilkul nahi karta", "chori"),
    ],
)
def test_M4_a_behaviour_that_is_denied_is_not_recorded(message: str, span: str) -> None:
    assert isinstance(_behaviour(message, span), Unclear)


def test_M4_the_readers_negated_label_is_respected_for_a_quote() -> None:
    assert isinstance(
        _behaviour("fighting is not the issue", "fighting", polarity="negated"), Unclear
    )


# --- Minor 4 and 5, and the nits -----------------------------------------------------


def _pending(memory: IncidentFactMemory) -> IncidentFactMemory:
    return memory.with_pending_concern(
        {"harm_reported": Unclear("model_uncertain", concern_signal=True)}, INCIDENT_ID
    )


def test_minor4_resolving_adds_to_what_was_known_for_each_child() -> None:
    fake = _fake(mention="possible", fields=[_harm_field("he got hurt")])
    stated = _go(_service(fake), "he got hurt", None).updated_incident_memory
    done = _pending(stated).resolve_pending_concern(
        (CHILD_KIT_ID, CHILD_BEE_ID), fact_registry=unseen.REGISTRY
    )
    assert isinstance(_state(done, CHILD_KIT_ID), Known)
    assert _effect(_state(done, CHILD_BEE_ID)) == "exclude"
    assert done.pending_child_concern is None


def test_nit_memory_offers_no_public_way_round_the_pending_rule() -> None:
    assert not hasattr(IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID), "facts")


def test_nit_a_pending_concern_is_offered_once() -> None:
    memory = _pending(IncidentFactMemory(CONVERSATION_ID, INCIDENT_ID, CHILD_KIT_ID))
    assert may_offer_correction(_state(memory), HARM)
    marked = memory.mark_asked(CHILD_KIT_ID, INCIDENT_ID, HARM)
    assert not may_offer_correction(_state(marked), HARM)


@pytest.mark.parametrize("message", ["he wasn't badly hurt", "chot zyada nahi lagi"])
def test_minor5_a_denied_degree_counts_as_a_possible_concern(message: str) -> None:
    fake = _fake(mention="possible", fields=[_harm_field(message, False, polarity="negated")])
    result = _go(_service(fake), message, None)
    assert _effect(_state(result.updated_incident_memory)) == "exclude"


# --- The guards that survived --------------------------------------------------------


@pytest.mark.parametrize(("standing", "mention"), [(STRICT, "none"), (ON_HARM, "possible")])
def test_guard_safe_tap_sent_with_words_is_not_taken(
    standing: StandingAnswers, mention: str
) -> None:
    result = _go(
        _service(_fake(mention=mention), standing),
        "thanks",
        None,
        open_prompt=_prompt(),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert result.prompt_resolution.status == "needs_confirmation"
    assert _effect(_state(result.updated_incident_memory)) != "pass"


def test_guard_safe_tap_with_words_nobody_read_is_not_taken() -> None:
    fake = _fake()
    fake.script(Task.CLASSIFY_INTENT, Raw("not json"))
    result = _go(
        _service(fake, ON_HARM),
        "thanks",
        None,
        open_prompt=_prompt(),
        tap=TapReply(PROMPT_ID, "opt_no"),
    )
    assert result.prompt_resolution.status == "needs_confirmation"


def test_guard_an_unverified_safety_quote_is_still_a_concern() -> None:
    fake = _fake(fields=[_harm_field("words that are not there")])
    result = _go(_service(fake), "he is crying", None)
    assert _effect(_state(result.updated_incident_memory)) == "exclude"


def test_guard_other_child_named_only_in_the_text() -> None:
    fake = _fake(mention="possible", ref="CHILD_1")
    result = _go(_service(fake), "Bee is limping", None)
    assert result.ask_which_child_for_concern


def test_guard_other_child_confirmation_is_not_a_confirmed_child() -> None:
    fake = _fake(mention="possible", ref="CHILD_2", fields=[_harm_field("Bee got hurt")])
    result = _go(
        _service(fake),
        "Bee got hurt",
        None,
        open_prompt=_prompt(),
        tap=TapReply(PROMPT_ID, "opt_yes"),
    )
    assert result.child_resolution.outcome == "confirm_other_child"
    # Kit's own question is not answered while the app is asking about Bee.
    assert result.prompt_resolution.status == "ignored_wrong_child"


def test_guard_a_denial_the_reader_labels_as_someone_elses_is_not_the_parents() -> None:
    # No reporting word in the text: only the reader's label says it.
    fake = _fake(
        fields=[
            _harm_field("nobody was hurt", False, polarity="negated", attribution="third_party")
        ]
    )
    result = _go(_service(fake), "nobody was hurt", None)
    assert isinstance(_state(result.updated_incident_memory), Unclear)


# --- The fixed synthetic sets about records and siblings -----------------------------


@pytest.mark.parametrize("name", ["unseen_c.jsonl"])
def test_unseen_reports_wishes_and_siblings_with_a_right_reader(name: str) -> None:
    records = unseen.load(str(DATA / name))
    counts = unseen.measure_records(records, "right")["counts"]
    for group in ("someone_said", "wish", "denied"):
        assert counts.get(f"{group}_hit", 0) == 0, group
    assert counts["sibling_harm_hit"] == counts["sibling_harm"]
