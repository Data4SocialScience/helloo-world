"""T4 C first contract tests. Exact-version reads inside an app transaction."""

from uuid import uuid4

import pytest

from app.records import FamilyScope, Role, family_transaction
from tests.t2_support import REVISION_EXPIRY, STAFF, connect, transaction
from tests.test_t4_database import bind, provision
from tests.test_t4_fixes import hold, overdue, ready
from tests.test_t4_import import LABEL, dependency
from tests.test_t4_lifecycle import move
from tests.test_t4_rights import review

pytestmark = pytest.mark.database


@pytest.mark.parametrize("stop", ["hold", "withdraw", "overdue"])
def test_F07_AC09_AC12_AC21_recheck_exact_card_before_use(stop):
    from app.content.reads import read_card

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


def test_F02_AC07_exact_question_and_typed_fact_do_not_coerce_unknown_to_false():
    from app.content.reads import read_question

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
