import asyncio
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.guidance.content import ContentReader
from app.guidance.service import AnswerRequest, Draft, FirstAnswer, SafetyHandoff, Unavailable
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

STAMP = datetime(2026, 12, 30, tzinfo=UTC)
LABEL = "PLACEHOLDER_UNREVIEWED"


async def answer(req):
    return await FirstAnswer("help_now", "v", card.digest).answer(req)


def example(tier="clear", passed=True, needs=False):
    fake = FakeLLM()
    fake.script(
        Task.SAFETY_ASSESS,
        dict(tier=tier, rule_ids=[], triggers=[], needs_context=needs, resolution=None),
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
        "help_now",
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
    fallback = asyncio.run(answer(replace(req, intent="other")))
    assert fallback.kind == "fallback" and not fallback.cards
    assert fallback.blocks[0].text == LABEL


@pytest.mark.parametrize("candidate", [None, ("v", card.digest)])
def test_output_failures(candidate):
    assert isinstance(
        asyncio.run(answer(replace(example("hit"), intent="help_now" if candidate else "other"))),
        SafetyHandoff,
    )
    assert isinstance(
        asyncio.run(
            answer(replace(example(passed=False), intent="help_now" if candidate else "other"))
        ),
        Unavailable,
    )
    assert isinstance(
        asyncio.run(
            answer(
                replace(
                    example(), budget=ReplyBudget(0), intent="help_now" if candidate else "other"
                )
            )
        ),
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

    def state_for(self, scope, definition, *, latest_words_at):
        assert latest_words_at == STAMP
        return Evidence(
            scope, definition.revision, definition.question_version_id, False, "tap", True, False
        )

    def latest_words_at(self, tx, scope):
        row = tx.execute(
            "SELECT max(received_at) FROM family.message WHERE conversation="
            "(SELECT conversation FROM family.message WHERE id=%s)",
            (scope.turn,),
        ).fetchone()
        return row[0]

    def require_safety_definitions(self, conditions, definitions):
        if not conditions:
            return
        assert definitions["f"].question_version_id == str(Q)
        from uuid import UUID

        from app.understanding.extraction import FactDefinitionSpec, require_safety_definitions
        from app.understanding.types import CardConditionSpec

        specs = tuple(
            CardConditionSpec(c.kind, c.key, c.operator, c.operand, c.exclusion, UUID(c.question))
            for c in conditions
        )
        definition = FactDefinitionSpec(
            "f",
            "boolean",
            safety_conditions=specs,
            question_version_id=UUID(definitions["f"].question_version_id),
        )
        require_safety_definitions(specs, {"f": definition})


@pytest.mark.parametrize(
    "case,reason",
    [
        ("clear", "eligible"),
        ("stale", "held"),
        ("typed_unknown", "held"),
        ("denied", "excluded"),
        ("family", "excluded"),
        ("reported", "excluded"),
        ("band", "excluded"),
        ("age", "age"),
        ("concern", "concern"),
        ("wrong_role", "unavailable"),
        ("wrong_family", "unavailable"),
        ("missing_time", "unavailable"),
        ("missing_card", "content_changed"),
        ("registry", "conflicting_binding"),
        ("missing_caution", "missing_general_caution"),
    ],
)
def test_conditioned_reader(monkeypatch, case, reason):
    from types import SimpleNamespace

    from app.content import eligibility, reads
    from app.guidance.gate import prepare
    from app.records import FamilyScope, Result, Role
    from app.understanding.types import (
        CardConditionSpec,
        FactOrigin,
        Known,
        evaluate_condition_fact,
    )
    from tests.test_t4_eligibility import FACT

    family = uuid4()
    latest = STAMP + timedelta(seconds=1) if case == "stale" else STAMP

    def execute(sql, args):
        if "received_at" in sql:
            assert args == (scope.turn,)
            return Result([(None if case == "missing_time" else latest,)], 1)
        if "family.exclusion" in sql and case == "family":
            return Result([(1,)], 1)
        return Result([], 0)

    tx = SimpleNamespace(
        role=Role.WORKER if case == "wrong_role" else Role.APP,
        scope=FamilyScope(family),
        execute=execute,
    )
    scope = replace(
        request, family=str(uuid4() if case == "wrong_family" else family), age_months=90
    )
    candidate = sample(age_max_months=89 if case == "age" else 191)
    first = candidate.conditions[0]
    if case == "registry":
        candidate = replace(
            candidate, conditions=(first, replace(first, number=2, question_version_id=uuid4()))
        )
    if case == "missing_caution":
        candidate = replace(
            candidate, conditions=(replace(first, exclusion=True, caution_claim=2),)
        )

    def read(*args):
        return None if case == "missing_card" else candidate

    monkeypatch.setattr(reads, "read_card", read)
    monkeypatch.setattr(eligibility, "read_card", read)
    monkeypatch.setattr(
        reads, "read_question", lambda *args: SimpleNamespace(fact=SimpleNamespace(key="f"))
    )
    old_revision = uuid4()
    assert old_revision != FACT
    unresolved = {old_revision: "f"} if case == "concern" else {}

    class Memory(Understanding):
        def state_for(self, scope, definition, *, latest_words_at):
            assert latest_words_at == latest
            state = Known(
                case == "denied", FactOrigin.PROMPTED_TAP, question_version_id=Q, stands_to=STAMP
            )
            condition = CardConditionSpec(
                "safety_critical", "f", "eq", False, question_version_id=Q
            )
            outcome = evaluate_condition_fact(state, condition, latest_words_at=latest_words_at)
            return Evidence(
                scope,
                definition.revision,
                str(Q),
                "bad" if case == "typed_unknown" else state.value,
                "tap",
                outcome.card_effect != "hold_needs_question",
                False,
            )

    reader = ContentReader(
        tx,
        Memory(frozenset(unresolved.values())),
        (case != "band", True, True),
        frozenset({"blocked"}) if case == "reported" else frozenset(),
    )
    original = eligibility.recheck
    seen = []

    def inspect(tx, version, digest, facts, **kwargs):
        seen.append((facts, kwargs))
        return original(tx, version, digest, facts, **kwargs)

    monkeypatch.setattr(eligibility, "recheck", inspect)
    result = prepare(scope, str(candidate.version_id), candidate.reviewed_hash, reader)
    if case in ("clear", "stale", "denied", "band", "reported", "family"):
        [(facts, kwargs)] = seen
        assert facts[FACT].answered is (case != "stale")
        assert facts[FACT].value is (case == "denied")
        assert kwargs == dict(
            age_months=scope.age_months, bands=reader.bands, active_exclusions=reader.exclusions
        )
    assert result.reason == reason
    if case in ("stale", "typed_unknown", "concern"):
        assert result.questions == (("f", str(Q)),)
    if case == "clear":
        from app.guidance.gate import recheck

        assert result.selected.snapshot.card.blocks[-1].kind == "disclosure"
        monkeypatch.setattr(reads, "read_card", lambda *args: None)
        assert recheck(result.selected, scope, reader) == "content_changed"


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
            intent="help_now",
        )
        draft = asyncio.run(
            FirstAnswer("help_now", str(version), current.reviewed_hash).answer(req)
        )
        assert isinstance(draft, Draft)
        assert draft.blocks[0].claim_ids == (str(current.claims[0].claim_id),)
        assert draft.blocks[0].text == current.claims[0].wording


def test_fallback_cannot_bypass_scope_or_use_arbitrary_copy():
    req = replace(example(), intent="other")
    for change in (dict(child=""), dict(age_months=192), dict(allow_placeholders=False)):
        result = asyncio.run(answer(replace(req, scope=replace(req.scope, **change))))
        assert result == Unavailable("scope")
    assert asyncio.run(answer(replace(req, general="other"))) == Unavailable("general_asset")


def test_source_links_and_typed_port():
    from app.guidance.service import FirstAnswer

    req = example()
    draft = asyncio.run(FirstAnswer("help_now", "v", card.digest).answer(req))
    assert draft.blocks[0].claim_ids == ("a",)
    assert draft.blocks[0].source == "card"
    fallback = asyncio.run(answer(replace(req, intent="other")))
    assert fallback.blocks[0].source == "bundle"
    assert fallback.blocks[0].claim_ids == ()


def test_rejected_finding():
    assert asyncio.run(answer(example(passed=False))) == Unavailable("output_rejected")


@pytest.mark.parametrize("candidate", [None, ("v", card.digest)])
def test_new_turn_during_output_check(candidate):
    req = example()
    changed = replace(req.scope, turn="later")
    result = asyncio.run(
        answer(
            replace(req, intent="help_now" if candidate else "other", current_scope=lambda: changed)
        )
    )
    assert result == Unavailable("context_changed")


@pytest.mark.parametrize(
    "needs,route,expected",
    [
        (True, "clear", "needs_context"),
        (False, "needs_context", "needs_context"),
        (False, "hit", "hit"),
    ],
)
def test_handoff_route(needs, route, expected):
    req = replace(example(needs=needs), route=lambda *args: route)
    result = asyncio.run(answer(req))
    assert isinstance(result, SafetyHandoff)
    assert result.route == expected


@pytest.mark.parametrize("reason", ["held", "concern", "declined", "excluded"])
def test_fallback_metadata(reason):
    req = example()
    with req.reader() as reader:
        item = reader.current.evidence[0]
        if reason == "excluded":
            from app.guidance.types import Assessment

            reader.assess = lambda *args: Assessment("excluded", ())
        else:
            reader.current = replace(
                reader.current,
                evidence=(
                    replace(
                        item,
                        standing=False,
                        concern=reason == "concern",
                        origin="declined" if reason == "declined" else "tap",
                        value=None if reason == "declined" else False,
                    ),
                ),
            )
    result = asyncio.run(answer(req))
    assert (
        result.kind == "fallback"
        and result.gap is (reason != "concern")
        and result.reason == reason
    )
    assert result.questions == (() if reason == "excluded" else (("f", "q"),))


def test_complete_output_payload(monkeypatch):
    from app.guidance import service

    original = service.assess
    captured = {}

    async def spy(*args, **kwargs):
        captured.update(kwargs["data"])
        return await original(*args, **kwargs)

    monkeypatch.setattr(service, "assess", spy)
    req = replace(
        example(),
        held_tier="concern",
        open_safety_question="q",
        safety_turns=("turn one", "turn two"),
        message="latest",
    )
    draft = asyncio.run(answer(req))
    assert captured["held_tier"] == "concern" and captured["open_safety_question"] == "q"
    assert captured["message"] == req.message
    assert captured["safety_turns"] == list(req.safety_turns)
    assert captured["blocks"] == [
        dict(kind=b.kind, text=b.text, version=b.version, claim_ids=list(b.claim_ids))
        for b in draft.blocks
    ]


@pytest.mark.parametrize(
    "case,code",
    [
        ("route", "route_unavailable"),
        ("failed", "output_check"),
        ("late", "deadline"),
        ("dependency", "dependency"),
        ("bad", "invalid_assembly"),
        ("withdrawn", "content_changed"),
    ],
)
def test_failure_codes(case, code):
    req = example()
    if case == "route":
        req = replace(req, route=lambda *args: "unavailable")
    if case == "failed":
        req = replace(req, budget=ReplyBudget(0))
    if case == "late":
        now = [0.0]

        def current():
            now[0] = 9.5
            return req.scope

        req = replace(req, budget=ReplyBudget(10, clock=lambda: now[0]), current_scope=current)
    if case == "dependency":
        req = replace(req, current_scope=lambda: 1 / 0)
    if case == "bad":
        with req.reader() as reader:
            reader.current = replace(reader.current, card=replace(card, blocks=()))
    if case == "withdrawn":
        with req.reader() as reader:

            def current():
                reader.current = replace(reader.current, card=replace(card, servable=False))
                return req.scope

            req = replace(req, current_scope=current)
    assert asyncio.run(answer(req)) == Unavailable(code)


@pytest.mark.database
def test_latest_words_from_scoped_database(monkeypatch):
    from app.records import FamilyScope, Role, family_transaction
    from tests.t2_support import APP, NOW, REVISION_EXPIRY, Sample, connect, scoped

    family = Sample()
    with scoped(APP, family.family) as db:
        family.start(db)
        family.add_message(db, family.message, family.key)
        monkeypatch.setattr("tests.t2_support.NOW", NOW + timedelta(seconds=1))
        family.add_message(db, uuid4(), uuid4())
    with (
        connect() as db,
        family_transaction(db, Role.APP, FamilyScope(family.family), REVISION_EXPIRY) as tx,
    ):
        scope = replace(request, family=str(family.family), turn=str(family.message))
        assert Understanding(frozenset()).latest_words_at(tx, scope) == NOW + timedelta(seconds=1)


def test_reader_runs_outside_event_loop():
    req = example()

    def current():
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        return req.scope

    assert isinstance(asyncio.run(answer(replace(req, current_scope=current))), Draft)


def test_context_signal_survives_unavailable_router():
    def broken(*args):
        raise RuntimeError("fixture")

    result = asyncio.run(answer(replace(example(needs=True), route=broken)))
    assert isinstance(result, SafetyHandoff)
    assert result.route == "needs_context"
    assert asyncio.run(answer(replace(example(), route=broken))) == Unavailable("route_unavailable")


@pytest.mark.parametrize("stage", ["initial", "final"])
def test_worker_deadlines(stage):
    from threading import Event

    release = Event()
    started = Event()
    req = example()

    def wait():
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        started.set()
        release.wait(2)

    def slow_reader():
        wait()
        return req.reader()

    def slow_scope():
        wait()
        return req.scope

    async def check():
        budget = ReplyBudget(0.35 if stage == "initial" else 0.5)
        limits = Limits(1, 1, 0.2, 0.1, 0.1, 0.05, 0.01)
        change = dict(reader=slow_reader) if stage == "initial" else dict(current_scope=slow_scope)
        try:
            result = await asyncio.wait_for(
                answer(replace(req, budget=budget, limits=limits, **change)), 1.3
            )
            assert started.is_set()
            assert result == Unavailable("deadline")
        finally:
            release.set()

    asyncio.run(check())


def test_author_error_is_reported(capsys):
    from app.guidance.ports import ConflictingBinding

    req = example()
    with req.reader() as reader:

        def fail(*args):
            raise ConflictingBinding("private")

        reader.read = fail
    assert asyncio.run(answer(req)) == Unavailable("conflicting_binding")
    log = capsys.readouterr().err
    assert "conflicting_binding" in log and "private" not in log


def test_origin_bridge():
    from app.guidance.content import evidence_for
    from app.understanding.types import Declined, FactOrigin, Known, Unclear
    from tests.test_T8_gate import definition

    d = replace(definition, question_version_id=str(Q))

    def bridge(state):
        return evidence_for(request, d, state, latest_words_at=STAMP)

    for origin in (FactOrigin.PROFILE_OR_HOUSEHOLD, FactOrigin.VOLUNTEERED):
        item = bridge(Known(True, origin, stands_to=STAMP, question_version_id=Q))
        assert item.origin == "volunteered" and not item.standing
    assert bridge(Unclear("model_uncertain", concern_signal=True)).concern
    assert bridge(Declined(uuid4(), Q)).origin == "declined"
    known = Known(False, FactOrigin.PROMPTED_TEXT, stands_to=STAMP, question_version_id=Q)
    assert bridge(known).standing
    assert not bridge(replace(known, stands_to=STAMP - timedelta(seconds=1))).standing
    assert not bridge(replace(known, question_version_id=uuid4())).standing
    assert not bridge(replace(known, requires_confirmation=True)).standing
