"""T8 synthetic workload. Measure SQL calls, never assert a machine speed."""

import asyncio
import os
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from time import perf_counter
from uuid import uuid4

import pytest

from app.guidance.choosing import Chooser
from app.guidance.content import ContentReader
from app.guidance.types import Evidence
from app.llm.budget import ReplyBudget
from app.records import FamilyScope, Role, family_transaction
from tests.t2_support import REVISION_EXPIRY, STAFF, connect, transaction
from tests.test_t4_database import bind, provision
from tests.test_t4_fixes import DIGEST, DUE, SEARCH, hold, make_card, save
from tests.test_t4_import import LABEL, dependency
from tests.test_t4_lifecycle import move
from tests.test_t4_rights import review
from tests.test_T8_answer import STAMP
from tests.test_T8_choosing import BROKEN, LOST, QUESTION, setup


def registry(db, author, clinician, q, f):
    with transaction(db, "migrator"):
        db.execute("INSERT INTO content.asset_registry VALUES (%s,'question','clinical')", (q.hex,))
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


def publish(db, i, author, clinician, q, f):
    with transaction(db, STAFF):
        v = make_card(db, author)
        if i % 4 == 0:
            fields = db.execute(
                "SELECT fields FROM content.draft_revision WHERE card_version=%s "
                "ORDER BY revision DESC LIMIT 1",
                (v,),
            ).fetchone()[0]
            fields["claims"].append(dict(fields["claims"][0], kind="caution", number=2))
            fields["conditions"] = [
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
            save(db, v, fields)
        move(db, v, "submit")
        bind(db, clinician)
        move(db, v, "approve", review_date=DUE)
        bind(db, author)
        move(db, v, "publish", SEARCH)
        if i % 25 == 1:
            bind(db, clinician)
            hold(db, v)
        return replace(
            BROKEN if i % 2 == 0 else LOST,
            version=str(v),
            digest=b"x" * 32 if i % 25 == 2 else DIGEST,
        )


class Unknown:
    open_concerns = frozenset()

    def latest_words_at(self, tx, scope):
        return STAMP

    def state_for(self, scope, definition, *, latest_words_at):
        return Evidence(
            scope,
            definition.revision,
            definition.question_version_id,
            None,
            "unknown",
            False,
            False,
        )

    def require_safety_definitions(self, conditions, definitions):
        assert all(definitions[c.key].safety for c in conditions)


class Counted:
    def __init__(self, tx, counts):
        self.tx = tx
        self.role = tx.role
        self.scope = tx.scope
        self.counts = counts

    def execute(self, sql, params=None):
        self.counts["locks" if "advisory" in str(sql) else "reads"] += 1
        return self.tx.execute(sql, params)


@pytest.mark.database
def test_F02_S09_library(capsys):
    family = FamilyScope(uuid4())
    q, f = uuid4(), uuid4()
    with connect() as db:
        author, _ = provision(db, "author", "publisher")
        clinician, _ = provision(db, "clinical_reviewer")
        registry(db, author, clinician, q, f)
        entries = []
        counts = Counter()

        @contextmanager
        def reader():
            with family_transaction(db, Role.APP, family, REVISION_EXPIRY) as tx:
                yield ContentReader(Counted(tx, counts), Unknown(), (True, True, True), frozenset())

        for size in (143, 500):
            entries.extend(
                publish(db, i, author, clinician, q, f) for i in range(len(entries), size)
            )
            for run in range(int(os.environ.get("T8_MEASURE_RUNS", "1"))):
                req, s, _, _ = setup()
                scope = replace(req.scope, family=str(family.family_id))
                req = replace(
                    req,
                    reader=reader,
                    scope=scope,
                    current_scope=lambda scope=scope: scope,
                    budget=ReplyBudget(300),
                )
                scene = replace(
                    s,
                    scope=scope,
                    entries=tuple(entries),
                    questions=(replace(QUESTION, fact=q.hex, version=str(q)),),
                )
                counts.clear()
                start = perf_counter()
                answer = asyncio.run(Chooser(lambda _, scene=scene: scene).answer(req))
                elapsed = perf_counter() - start
                assert answer.kind == "guidance" and answer.offer == scene.questions[0]
                assert size <= counts["reads"] < size * 5
                with capsys.disabled():
                    print(
                        f"T8_MEASURE size={size} run={run + 1} seconds={elapsed:.3f} "
                        f"reads={counts['reads']} locks={counts['locks']}",
                        flush=True,
                    )
