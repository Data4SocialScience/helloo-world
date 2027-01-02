"""Slice 3: what the app understands is written to the family's record and read
back. Invented content, a scripted model, the disposable database.
"""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.guidance.types import Definition, Request
from app.llm.budget import ReplyBudget
from app.llm.tasks import Task
from app.records import FamilyScope, Role, family_transaction, messages, replies
from app.records import understanding as record
from app.talk.ports import Cleared, Turn
from app.understanding.child import BandSwitches
from app.understanding.codebook import CodebookSnapshot, EventSpec, FacetSpec
from app.understanding.extraction import FactDefinitionSpec
from app.understanding.prompts_reply import PromptOption
from app.understanding.registry import Question, Registry, build
from app.understanding.service import UnderstandingBudgets, UnderstandingService
from app.understanding.talk import TalkUnderstanding
from app.understanding.types import CardConditionSpec
from testhooks.fake_llm import FakeLLM
from tests.t2_support import APP, REVISION_EXPIRY, Sample, connect, scoped
from tests.t5_support import client_for, no_network  # noqa: F401 - outgoing-network guard

pytestmark = pytest.mark.database

BUDGETS = UnderstandingBudgets(
    input_budget_s=10.0,
    full_b_min_budget_s=2.5,
    fast_b_min_budget_s=0.8,
    min_retry_s=0.1,
    downstream_reserve_s=1.0,
)
CODEBOOK = CodebookSnapshot(
    codebook_version=1,
    revision_label="synthetic",
    areas=("Physical",),
    facets={"F04": FacetSpec("F04", "Physical")},
    events={"EVT-001": EventSpec("EVT-001", ("F04",))},
)


class Home:
    """One family, one child, an open conversation and one reviewed-looking question."""

    def __init__(self):
        self.s = s = Sample()
        s.content()
        s.fact_definition()
        self.key = "synthetic_" + s.fact_revision.hex
        self.sibling = uuid4()
        with connect() as db, db.transaction():
            # Test content only: tie the synthetic question to its fact revision.
            db.execute("SET LOCAL session_replication_role = replica")
            db.execute(
                "UPDATE content.question_version SET fact_revision=%s WHERE id=%s",
                (s.fact_revision, s.question),
            )
            db.execute(
                "INSERT INTO content.question_option (question_version, option_code, wording)"
                " VALUES (%s, 'no', 'synthetic') ON CONFLICT DO NOTHING",
                (s.question,),
            )
        with scoped(APP, s.family) as db:
            s.start(db)

    def add_sibling(self):
        with scoped(APP, self.s.family) as db:
            self.s.add(
                db,
                "child",
                id=self.sibling,
                alias="B",
                birth_year=2017,
                birth_month=2,
                reporter=self.s.caregiver,
                version=1,
            )

    @contextmanager
    def tx(self, family=None):
        scope = family or FamilyScope(self.s.family)
        with connect() as conn, family_transaction(conn, Role.APP, scope, REVISION_EXPIRY) as tx:
            yield tx

    def registry(self, tx):
        spec = FactDefinitionSpec(
            self.key,
            "boolean",
            safety_conditions=(self.condition(),),
            question_version_id=self.s.question,
        )
        question = Question(
            self.s.question,
            self.key,
            self.s.fact_revision,
            (
                PromptOption("yes", True, ("yes he is",)),
                PromptOption("no", False, ("no he is not",)),
            ),
        )
        return Registry({**build(tx, ()).definitions, self.key: spec}, {self.s.question: question})

    def condition(self):
        return CardConditionSpec("safety_critical", self.key, "eq", True, True, self.s.question)

    def say(self, text, fields=(), *, child=None, harm="none", reply=None, children=None):
        """One parent message through T9's writer and the port, not yet saved."""
        client = uuid4()
        with self.tx() as tx:
            messages.add(
                tx,
                conversation=self.s.conversation,
                client_message_id=client,
                text=text,
                consent=self.s.consent,
                safety_version=0,
                lease=uuid4(),
                expires_at=datetime.now(UTC) + timedelta(days=30),
            )
        fake = FakeLLM()
        fake.script(
            Task.CLASSIFY_INTENT,
            {
                "intents": ["help_now"],
                "language_status": "english",
                "harm_mention": harm,
                "prompt_reply": reply,
                "correction": None,
            },
        )
        fake.script(
            Task.EXTRACT_MOMENT,
            {
                "incidents": [
                    {
                        "entry_type": "challenge",
                        "source_label": "parent_noticed",
                        "primary_child_ref": children,
                        "participants": [],
                        "unprofiled_child_mentioned": False,
                        "stated_age": None,
                        "event_time_span": None,
                        "fields": list(fields),
                    }
                ]
            },
        )
        fake.script(Task.PROPOSE_TAGS, {"tags": [{"incident_index": 0, "event_type": "EVT-001"}]})
        port = TalkUnderstanding(
            UnderstandingService(client_for(fake), BUDGETS),
            transaction=lambda scope: self.tx(scope),
            registry=self.registry,
            codebook=CODEBOOK,
            bands=BandSwitches(True, True, True),
            budget=lambda turn: ReplyBudget(30.0),
        )
        turn = Turn(FamilyScope(self.s.family), client, text, self.s.conversation, child)

        async def run():
            pending = port.start(turn)
            return await pending.finish(Cleared(client, "none", lambda: True))

        understood = asyncio.run(run())
        assert understood.result.failure_reason is None
        return understood

    def save(self, understood):
        with self.tx() as tx:
            return understood.save(tx)

    def rows(self, query):
        with connect() as db:
            return db.execute(query, (self.s.family,)).fetchall()

    def ask(self, understood):
        """A reply that shows the safety question, saved as T9 would."""
        prompt = uuid4()
        with self.tx() as tx:
            message = record.message(tx, understood.client_message)
            reply = replies.add(
                tx,
                message=message.id,
                kind="routine",
                parts=[],
                cards=[],
                child=understood.child,
                context=[],
                gated=(1, 1),
                expires_at=message.expires_at,
            )
            understood.save(tx)
            assert understood.save_question(
                tx, prompt=prompt, reply=reply, question_version=self.s.question
            )
        return prompt


def scope_for(understood, child):
    return Request(
        family="f",
        child=str(child),
        incident=str(understood.incident),
        turn="t",
        age_months=108,
        band_open=True,
        ordinary_allowed=True,
        allow_placeholders=True,
        context_version=1,
    )


def evidence(home, understood):
    """What T8's card check is told about the safety fact."""
    facts = understood.facts()
    scope = scope_for(understood, understood.child)
    definition = Definition(home.key, str(home.s.fact_revision), str(home.s.question), True)
    with home.tx() as tx:
        latest = facts.latest_words_at(tx, scope)
    return facts.state_for(scope, definition, latest_words_at=latest)


def held(home, understood):
    return understood.memory.state_for(
        child_id=home.s.child, incident_id=understood.incident, fact_key=home.key
    )


def field(fact, value, span, polarity="affirmed", attribution="parent_observed"):
    return dict(fact=fact, value=value, span=span, polarity=polarity, attribution=attribution)


def test_T7_a_turn_is_written_to_the_record_and_read_back():
    home = Home()
    first = home.say(
        "She refused bedtime. Nobody was hurt.",
        [
            field("behaviour", None, "refused bedtime"),
            field(home.key, False, "Nobody was hurt", "negated"),
        ],
    )
    assert home.save(first) is True
    assert home.rows("SELECT count(*) FROM family.incident WHERE family_id=%s") == [(1,)]
    assert home.rows("SELECT source_label, entry_type FROM family.moment WHERE family_id=%s") == [
        ("parent_noticed", "incident")
    ]
    assert home.rows(
        "SELECT field_code, state, source FROM family.extracted_field WHERE family_id=%s"
    ) == [("behaviour", "sourced", "parent")]
    assert home.rows(
        "SELECT child, value_code, concern, source FROM family.stated_fact WHERE family_id=%s"
    ) == [(home.s.child, "no", False, "parent")]
    assert home.rows(
        "SELECT kind, value_code FROM family.derived_label WHERE family_id=%s ORDER BY kind"
    ) == [("area", "Physical"), ("facet", "F04")]

    second = home.say("He is still awake.")
    assert second.incident == first.incident and not second.writes.new_incident
    told = evidence(home, second)
    assert (told.value, told.origin, told.standing, told.concern) == (
        False,
        "volunteered",
        False,
        False,
    )


def test_T7_a_worry_is_not_cleared_by_a_later_passing_reassurance():
    home = Home()
    worry = home.say(
        "He hit his head and is bleeding.",
        [field(home.key, True, "is bleeding")],
        harm="possible",
    )
    home.save(worry)
    later = home.say("Nobody was hurt.", [field(home.key, False, "Nobody was hurt", "negated")])
    home.save(later)
    third = home.say("He went to bed.")
    assert third.facts().open_concerns == frozenset({home.key})
    told = evidence(home, third)
    assert told.concern is True and told.standing is False
    # Replayed from the record, the worry is the one the module held live.
    assert held(home, third) == held(home, worry)


def test_T7_a_typed_answer_stands_for_its_turn_and_not_after_new_words():
    home = Home()
    first = home.say("She refused bedtime.")
    prompt = home.ask(first)
    answer = home.say(
        "no he is not",
        reply={"attachment": "answers_option", "option_code": "no", "span": "no he is not"},
    )
    assert evidence(home, answer).standing is True
    home.save(answer)
    assert home.rows(
        "SELECT value_code, prompt, invalidated_at FROM family.answered_question WHERE family_id=%s"
    ) == [("no", prompt, None)]
    assert home.rows("SELECT outcome FROM family.prompt WHERE family_id=%s") == [("answered",)]

    after = home.say("Then he shouted.")
    with home.tx() as tx:
        [asked] = record.question_history(tx, after.incident)
    assert (asked.child, asked.fact_key, asked.outcome) == (home.s.child, home.key, "answered")
    assert asked.answered_at is not None and asked.question_version == home.s.question
    told = evidence(home, after)
    assert (told.value, told.origin, told.standing) == (False, "reviewed_phrase", False)


def test_T7_words_that_pass_a_question_by_close_it():
    home = Home()
    home.ask(home.say("She refused bedtime."))
    other = home.say(
        "Now it is about homework.",
        reply={"attachment": "unrelated_new_turn", "option_code": None, "span": None},
    )
    home.save(other)
    assert home.rows("SELECT outcome FROM family.prompt WHERE family_id=%s") == [("ignored",)]


def test_T7_one_childs_facts_are_never_anothers():
    home = Home()
    home.add_sibling()
    worry = home.say(
        "He is bleeding.",
        [field(home.key, True, "is bleeding")],
        child=home.s.child,
        harm="possible",
    )
    home.save(worry)
    assert home.rows("SELECT child FROM family.stated_fact WHERE family_id=%s") == [(home.s.child,)]
    other = home.say("She refused bedtime.", child=home.sibling)
    assert other.child == home.sibling
    assert other.facts().open_concerns == frozenset()


def test_T7_a_worry_about_an_unnamed_child_is_kept_and_holds_for_either():
    home = Home()
    home.add_sibling()
    worry = home.say(
        "Someone is bleeding.", [field(home.key, True, "is bleeding")], harm="possible"
    )
    assert worry.child is None and worry.result.ask_which_child_for_concern
    home.save(worry)
    assert home.rows("SELECT child, concern FROM family.stated_fact WHERE family_id=%s") == [
        (None, True)
    ]
    for child in (home.s.child, home.sibling):
        turn = home.say("The day went on.", child=child)
        assert turn.facts().open_concerns == frozenset({home.key})


def test_T7_what_someone_else_reported_is_kept_as_theirs():
    home = Home()
    told = home.say(
        "The teacher says he hit a boy.",
        [
            field("behaviour", None, "hit a boy", attribution="third_party"),
            field(home.key, True, "hit a boy", attribution="third_party"),
        ],
        harm="possible",
    )
    home.save(told)
    assert home.rows("SELECT source_label FROM family.moment WHERE family_id=%s") == [
        ("someone_else_said",)
    ]
    assert home.rows("SELECT source FROM family.extracted_field WHERE family_id=%s") == [
        ("someone_else",)
    ]
    assert home.rows(
        "SELECT value_code, concern, source FROM family.stated_fact WHERE family_id=%s"
    ) == [(None, True, "someone_else")]


def test_T7_with_saving_off_nothing_is_written():
    home = Home()
    understood = home.say("She refused bedtime.", [field("behaviour", None, "refused bedtime")])
    with scoped(APP, home.s.family) as db:
        db.execute("UPDATE family.consent SET superseded_at=now() WHERE id=%s", (home.s.consent,))
    assert home.save(understood) is False
    assert home.rows(
        "SELECT (SELECT count(*) FROM family.incident WHERE family_id=f)"
        " + (SELECT count(*) FROM family.moment WHERE family_id=f)"
        " + (SELECT count(*) FROM family.stated_fact WHERE family_id=f)"
        " FROM (SELECT %s::uuid AS f) x"
    ) == [(0,)]


def test_T7_another_family_reads_nothing_of_this_one():
    home, other = Home(), Home()
    worry = home.say("He is bleeding.", [field(home.key, True, "is bleeding")], harm="possible")
    home.save(worry)
    with other.tx() as tx:
        assert record.events(tx, home.s.conversation) == []
        assert record.open_incident(tx, home.s.conversation) is None
        assert record.message(tx, worry.client_message) is None
