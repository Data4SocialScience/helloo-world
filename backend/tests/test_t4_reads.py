"""T4 C first contract tests. Exact-version reads inside an app transaction."""

from dataclasses import replace
from datetime import date
from unittest.mock import create_autospec
from uuid import uuid4

import pytest

from app.content.reads import read_card, read_question
from app.records import FamilyScope, FamilyTransaction, Result, Role, family_transaction
from tests.t2_support import REVISION_EXPIRY, STAFF, WORKER, connect, transaction
from tests.test_t4_database import bind, provision
from tests.test_t4_fixes import DUE, SEARCH, hold, make_card, overdue, ready, save
from tests.test_t4_import import LABEL, dependency
from tests.test_t4_lifecycle import move
from tests.test_t4_rights import review


@pytest.mark.database
@pytest.mark.parametrize("stop", ["hold", "withdraw", "overdue"])
def test_F07_AC09_AC12_AC21_recheck_exact_card_before_use(stop):
    with connect() as db:
        scope = FamilyScope(uuid4())
        version, publisher, reviewer, _ = ready(db)
        with family_transaction(db, Role.APP, scope, REVISION_EXPIRY) as tx:
            candidate = read_card(tx, version)
            assert candidate.version_id == version
            assert candidate.claims[0].locked is True
            assert (candidate.age_min_months, candidate.age_max_months) == (60, 191)
            assert read_card(tx, uuid4()) is None
        if stop == "overdue":
            overdue(db, version)
        else:
            with transaction(db, STAFF):
                if stop == "hold":
                    bind(db, reviewer)
                    hold(db, version)
                else:
                    bind(db, publisher)
                    move(db, version, "withdraw", reason="fixture", classification="error")
        with family_transaction(db, Role.APP, scope, REVISION_EXPIRY) as tx:
            assert read_card(tx, version) is None
        if stop == "overdue":
            # Leave no outstanding expiry for the separate batch-order test.
            with transaction(db, WORKER):
                assert db.execute("SELECT content.expire_card(%s)", (version,)).fetchone() == (
                    True,
                )


@pytest.mark.database
def test_F02_AC07_exact_question_and_typed_fact_do_not_coerce_unknown_to_false():
    with connect() as db:
        scope = FamilyScope(uuid4())
        author, _ = provision(db, "author")
        clinician, _ = provision(db, "clinical_reviewer")
        version, fact_version = uuid4(), uuid4()
        key = version.hex
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'question','clinical')", (key,)
            )
        with transaction(db, STAFF):
            bind(db, author)
            fact = dict(key=key, definition=LABEL, value_type="boolean")
            dependency(db, "fact", dict(fact, id=str(fact_version), fact=str(uuid4()), version=1))
            fields = dict(
                key=key,
                category="clinical",
                wording=LABEL,
                fact=dict(fact, fact_version_id=str(fact_version)),
                options=[
                    dict(code="a", label="A", value=False),
                    dict(code="b", label="B", value="unknown"),
                ],
            )
            review(
                db,
                version,
                "create",
                0,
                dict(kind="question", placeholder=False, synthetic=False, fields=fields),
            )
            review(db, version, "submit", 1)
        with family_transaction(db, Role.APP, scope, REVISION_EXPIRY) as tx:
            assert read_question(tx, version, fact_version) is None
        with transaction(db, STAFF):
            bind(db, clinician)
            review(db, version, "approve", 2)
        with family_transaction(db, Role.APP, scope, REVISION_EXPIRY) as tx:
            assert read_question(tx, version, uuid4()) is None
            question = read_question(tx, version, fact_version)
            assert question.version_id == version
            assert question.fact.version_id == fact_version
            assert question.fact.key == key
            assert question.fact.value_type == "boolean"
            assert question.options[0].value is False
            assert question.options[1].value == "unknown"


def candidate_transaction(row):
    tx = create_autospec(FamilyTransaction, instance=True)
    tx.role = Role.APP
    tx.execute.return_value = Result([row], 1)
    return tx


@pytest.mark.parametrize(
    "kind,value,valid",
    [
        ("boolean", False, True),
        ("boolean", 0, False),
        ("number", False, False),
        ("number", 0, True),
        ("code", "a", True),
        ("list", ["a"], False),
    ],
)
def test_F02_AC07_typed_option_mapping(kind, value, valid):
    version, fact = uuid4(), uuid4()
    tx = candidate_transaction(
        (
            version,
            LABEL,
            fact,
            "fixture",
            LABEL,
            kind,
            b"a" * 32,
            date.max,
            1,
            [["a", "A", value], ["b", "B", "unknown"]],
        )
    )
    question = read_question(tx, version, fact)
    if valid:
        assert question.options[0].value is value
        assert question.options[1].value == "unknown"
    else:
        assert question is None


@pytest.mark.parametrize("visible_conditions,valid", [(1, True), (0, False)])
def test_F07_AC03_AC06_pinned_condition_and_variant(visible_conditions, valid):
    version, fact, question, claim = uuid4(), uuid4(), uuid4(), uuid4()
    fields = dict(
        title=LABEL,
        content_class=3,
        disclosure=LABEL,
        age_min_months=60,
        age_max_months=191,
        events=[],
        facets=[],
        contexts=[],
        exclusions=[],
        red_flags=["fixture"],
        techniques=[],
        adaptations=[],
        incompatible_cards=[],
        examples=[LABEL],
        variants=[
            dict(variant="general", conditions=[]),
            dict(variant="less_time", conditions=[1]),
        ],
    )
    claims = [
        dict(
            number=1,
            kind="action",
            locked=True,
            variant="general",
            wording=LABEL,
            claim_id=str(claim),
        )
    ]
    conditions = [
        dict(
            number=1,
            kind="applicability",
            operator="in",
            value=["a", "b"],
            value_type="list",
            exclusion=False,
            caution_claim=None,
            plain_words=LABEL,
            fact_version_id=str(fact),
            question_version_id=str(question),
        )
    ]
    tx = candidate_transaction(
        (
            version,
            uuid4(),
            2,
            b"b" * 32,
            date.max,
            fields,
            claims,
            conditions[:visible_conditions],
            1,
            1,
            1,
        )
    )
    original = tx.execute.return_value.fetchone()
    for index in (8, 9, 10):
        changed = list(original)
        changed[index] += 1
        assert read_card(candidate_transaction(tuple(changed)), version) is None
    card = read_card(candidate_transaction(original), version)
    if valid:
        assert card.claims[0].claim_id == claim
        assert card.conditions[0].fact_version_id == fact
        assert card.conditions[0].question_version_id == question
        assert card.conditions[0].value == ("a", "b")
        assert card.variants[1].conditions == (1,)
        assert card.red_flags == ("fixture",)
    else:
        assert card is None


@pytest.mark.parametrize(
    "options",
    [
        [["a", "A", "unknown"], ["b", "B", "unknown"]],
        [["a", "A", "yes"], ["b", " a ", "unknown"]],
        [["a", "A", "declined"], ["b", "B", "unknown"]],
    ],
)
def test_F02_AC07_ambiguous_question_fails_closed(options):
    version, fact = uuid4(), uuid4()
    tx = candidate_transaction(
        (version, LABEL, fact, "fixture", LABEL, "code", b"a" * 32, date.max, 1, options)
    )
    assert read_question(tx, version, fact) is None


def test_F02_AC07_distinct_unknown_answers_and_private_repr():
    v, f = uuid4(), uuid4()
    options = [["a", "A", False], ["b", "B", "unknown"], ["c", "C", "unknown"]]
    tx = candidate_transaction(
        (v, LABEL, f, "fixture", LABEL, "boolean", b"a" * 32, date.max, 1, options)
    )
    question = read_question(tx, v, f)
    assert [o.value for o in question.options] == [False, "unknown", "unknown"]
    assert LABEL not in repr(question)
    tx = candidate_transaction(
        (v, LABEL, f, "fixture", LABEL, "boolean", b"a" * 32, date.max, 1, options[:1])
    )
    assert read_question(tx, v, f) is None


def test_F07_AC03_AC06_general_needs_locked_caution():
    from app.content.reads import _valid_card
    from tests.test_t4_eligibility import sample

    card = sample("applicability")
    assert "fixture" not in repr(card)
    action = card.claims[0]
    caution = replace(action, kind="caution", number=2, claim_id=uuid4())
    cond = replace(card.conditions[0], exclusion=True, caution_claim=2)
    card = replace(card, conditions=(cond,), claims=(action, caution))
    assert _valid_card(card)
    assert not _valid_card(replace(card, disclosure=None))
    assert not _valid_card(replace(card, claims=(replace(action, locked=False), caution)))
    assert not _valid_card(replace(card, claims=(action, replace(caution, locked=False))))
    assert not _valid_card(replace(card, claims=(action, replace(caution, variant="less_time"))))
    assert not _valid_card(replace(card, conditions=(replace(cond, caution_claim=None),)))
    assert not _valid_card(replace(card, claims=(action,)))


def test_F07_AC01_wrong_connection_never_reads():
    tx = candidate_transaction(None)
    tx.role = None
    assert read_card(tx, uuid4()) is None
    assert read_question(tx, uuid4(), uuid4()) is None
    tx.execute.assert_not_called()


@pytest.mark.database
def test_F07_AC03_AC06_AC12_condition_and_caution_through_family_reader():
    with connect() as db:
        scope = FamilyScope(uuid4())
        author, _ = provision(db, "author", "publisher")
        clinician, _ = provision(db, "clinical_reviewer")
        q, f = uuid4(), uuid4()
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'question','clinical')", (q.hex,)
            )
        with transaction(db, STAFF):
            bind(db, author)
            fact = dict(key=q.hex, definition=LABEL, value_type="boolean")
            dependency(db, "fact", dict(fact, id=str(f), fact=str(uuid4()), version=1))
            fields = dict(
                key=q.hex,
                category="clinical",
                wording=LABEL,
                fact=dict(fact, fact_version_id=str(f)),
                options=[
                    dict(code="a", label="A", value=True),
                    dict(code="b", label="B", value="unknown"),
                ],
            )
            review(
                db,
                q,
                "create",
                0,
                dict(kind="question", placeholder=False, synthetic=False, fields=fields),
            )
            review(db, q, "submit", 1)
            bind(db, clinician)
            review(db, q, "approve", 2)
            v = make_card(db, author)
            snapshot = db.execute(
                """SELECT fields FROM content.draft_revision
                WHERE card_version=%s ORDER BY revision DESC LIMIT 1""",
                (v,),
            ).fetchone()[0]
            snapshot["claims"].append(dict(snapshot["claims"][0], kind="caution", number=2))
            snapshot["conditions"] = [
                dict(
                    number=1,
                    kind="safety_critical",
                    exclusion=True,
                    fact_version_id=str(f),
                    question_version_id=str(q),
                    operator="eq",
                    value=True,
                    caution_claim=2,
                    plain_words=LABEL,
                )
            ]
            save(db, v, snapshot)
            move(db, v, "submit")
            bind(db, clinician)
            move(db, v, "approve", review_date=DUE)
            bind(db, author)
            move(db, v, "publish", SEARCH)

        def read():
            with family_transaction(db, Role.APP, scope, REVISION_EXPIRY) as tx:
                return read_card(tx, v)

        card = read()
        assert card.conditions[0].caution_claim == card.claims[1].number == 2
        assert card.conditions[0].question_version_id == q
        assert card.conditions[0].fact_version_id == f
        assert card.claims[1].locked and card.claims[1].kind == "caution"
        claim = db.execute(
            "SELECT asset FROM content.card_claim WHERE id=%s", (card.claims[1].claim_id,)
        ).fetchone()[0]
        for target, col, value in [
            (v, "placeholder", True),
            (v, "synthetic", True),
            (q, "review_date", date(2001, 1, 1)),
            (claim, "synthetic", True),
            (claim, "approval_state", "unapproved"),
        ]:
            from psycopg import sql

            with db.transaction():
                db.execute("SET LOCAL session_replication_role=replica")
                stmt = sql.SQL("UPDATE content.asset SET {}=%s WHERE id=%s").format(
                    sql.Identifier(col)
                )
                db.execute(stmt, (value, target))
            assert read() is None
            with db.transaction():
                db.execute("SET LOCAL session_replication_role=replica")
                db.execute(
                    stmt,
                    (
                        date.fromisoformat(DUE)
                        if col == "review_date"
                        else "approved"
                        if col == "approval_state"
                        else False,
                        target,
                    ),
                )
            assert read() is not None
