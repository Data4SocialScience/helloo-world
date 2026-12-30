import asyncio
from contextlib import nullcontext
from dataclasses import replace
from uuid import uuid4

import pytest

from app.guidance.content import ContentReader
from app.guidance.service import AnswerRequest, Draft, SafetyHandoff, Unavailable, answer
from app.guidance.types import Evidence
from app.llm.budget import ReplyBudget
from app.llm.client import LLMClient
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.schemas import ClosedLists
from app.llm.tasks import Task
from app.safety.assessment import Limits
from testhooks.fake_llm import FakeLLM
from tests.test_t4_eligibility import Q, sample
from tests.test_T8_gate import Reader, card, request

LABEL = "PLACEHOLDER_UNREVIEWED"


def example(tier="clear", passed=True):
    fake = FakeLLM()
    fake.script(
        Task.SAFETY_ASSESS,
        dict(tier=tier, rule_ids=[], triggers=[], needs_context=False, resolution=None),
    )
    fake.script(
        Task.VERIFY_REPLY,
        dict(
            passed=passed,
            findings=[]
            if passed
            else [dict(code="unsupported_sentence", basis="generated_text", span=None)],
        ),
    )
    client = LLMClient(fake, load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True))
    reader = Reader()
    scope = replace(request, allow_placeholders=True)
    reader.current = replace(
        reader.current,
        request=scope,
        evidence=(replace(reader.current.evidence[0], scope=scope),),
        card=replace(card, blocks=tuple(replace(b, text=LABEL) for b in card.blocks)),
    )
    return AnswerRequest(
        scope,
        lambda: nullcontext(reader),
        ("v", card.digest),
        LABEL,
        (),
        ReplyBudget(10),
        Limits(1, 1, 2, 1, 1, 0.1, 0.1),
        client,
        ClosedLists(tiers=frozenset({"clear", "hit"})),
        lambda safety, verification, message: safety.tier,
        LABEL,
        False,
        lambda: scope,
    )


def test_checked_answer_and_general():
    req = example()
    draft = asyncio.run(answer(req))
    assert isinstance(draft, Draft)
    assert [b.kind for b in draft.blocks] == ["action", "caution"]
    assert draft.selection is not None
    fallback = asyncio.run(answer(replace(req, candidate=None)))
    assert fallback.kind == "fallback" and not fallback.cards
    assert fallback.blocks[0].text == LABEL


@pytest.mark.parametrize("candidate", [None, ("v", card.digest)])
def test_output_failures(candidate):
    assert isinstance(
        asyncio.run(answer(replace(example("hit"), candidate=candidate))), SafetyHandoff
    )
    assert isinstance(
        asyncio.run(answer(replace(example(passed=False), candidate=candidate))), Unavailable
    )
    assert isinstance(
        asyncio.run(answer(replace(example(), budget=ReplyBudget(0), candidate=candidate))),
        Unavailable,
    )


def test_late_withdrawal():
    req = example()
    readers = [req.reader().__enter__(), req.reader().__enter__()]
    stopped = Reader()
    stopped.current = replace(readers[0].current, card=replace(card, servable=False))
    readers[1] = stopped
    assert isinstance(
        asyncio.run(answer(replace(req, reader=lambda: nullcontext(readers.pop(0))))), Unavailable
    )


class Understanding:
    def __init__(self, concerns):
        self.open_concerns = concerns

    def state_for(self, scope, definition):
        return Evidence(
            scope, definition.revision, definition.question_version_id, False, "tap", True, False
        )

    def require_safety_definitions(self, conditions, definitions):
        if not conditions:
            return
        assert definitions["f"].question_version_id == str(Q)
        assert conditions[0].operator == "eq"


def test_concern_from_older_revision(monkeypatch):
    from types import SimpleNamespace

    from app.content import reads
    from app.guidance.gate import prepare
    from app.records import FamilyScope, Role

    family = uuid4()
    tx = SimpleNamespace(role=Role.APP, scope=FamilyScope(family))
    scope = replace(request, family=str(family))
    candidate = sample()
    monkeypatch.setattr(reads, "read_card", lambda *args: candidate)
    monkeypatch.setattr(
        reads, "read_question", lambda *args: SimpleNamespace(fact=SimpleNamespace(key="f"))
    )
    reader = ContentReader(tx, Understanding(frozenset({"f"})), (True, True, True), frozenset())
    result = prepare(scope, str(candidate.version_id), candidate.reviewed_hash, reader)
    assert result.reason == "concern"
    assert result.questions == (("f", str(Q)),)


@pytest.mark.database
def test_database_card(monkeypatch):
    from app.content.reads import read_card
    from app.guidance.gate import prepare, recheck
    from app.records import FamilyScope, Role, family_transaction
    from tests import test_t4_fixes
    from tests.t2_support import REVISION_EXPIRY, connect
    from tests.test_t4_fixes import ready

    original_save = test_t4_fixes.save

    def marked_save(db, version, fields):
        fields["disclosure"] = LABEL
        fields["claims"][0]["wording"] = LABEL
        original_save(db, version, fields)

    monkeypatch.setattr(test_t4_fixes, "save", marked_save)
    with connect() as db:
        family = FamilyScope(uuid4())
        version, *_ = ready(db)
        with family_transaction(db, Role.APP, family, REVISION_EXPIRY) as tx:
            current = read_card(tx, version)
            reader = ContentReader(tx, Understanding(frozenset()), (True, True, True), frozenset())
            scope = replace(request, family=str(family.family_id))
            selection = prepare(scope, str(version), current.reviewed_hash, reader).selected
            assert selection is not None
            assert recheck(selection, scope, reader) == "current"

        from contextlib import contextmanager

        @contextmanager
        def fresh():
            with family_transaction(db, Role.APP, family, REVISION_EXPIRY) as scoped:
                yield ContentReader(
                    scoped, Understanding(frozenset()), (True, True, True), frozenset()
                )

        req = replace(
            example(),
            scope=replace(scope, allow_placeholders=True),
            current_scope=lambda: replace(scope, allow_placeholders=True),
            reader=fresh,
            candidate=(str(version), current.reviewed_hash),
        )
        draft = asyncio.run(answer(req))
        assert isinstance(draft, Draft)
        assert draft.blocks[0].claim_ids == (str(current.claims[0].claim_id),)
        assert draft.blocks[0].text == current.claims[0].wording


def test_fallback_cannot_bypass_scope_or_use_arbitrary_copy():
    req = replace(example(), candidate=None)
    for change in (dict(child=""), dict(age_months=192), dict(allow_placeholders=False)):
        result = asyncio.run(answer(replace(req, scope=replace(req.scope, **change))))
        assert result == Unavailable("scope")
    assert asyncio.run(answer(replace(req, general="other"))) == Unavailable("general_asset")


def test_source_links_and_typed_port():
    from app.guidance.service import FirstAnswer

    req = example()
    draft = asyncio.run(FirstAnswer().answer(req))
    assert draft.blocks[0].claim_ids == ("a",)
    assert draft.blocks[0].source == "card"
    fallback = asyncio.run(answer(replace(req, candidate=None)))
    assert fallback.blocks[0].source == "bundle"
    assert fallback.blocks[0].claim_ids == ()


def test_rejected_finding():
    assert asyncio.run(answer(example(passed=False))) == Unavailable("output_rejected")


@pytest.mark.parametrize("candidate", [None, ("v", card.digest)])
def test_new_turn_during_output_check(candidate):
    req = example()
    changed = replace(req.scope, turn="later")
    result = asyncio.run(answer(replace(req, candidate=candidate, current_scope=lambda: changed)))
    assert result == Unavailable("context_changed")
