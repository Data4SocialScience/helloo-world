"""Regression cases for the pre-import handoff and staff refusals."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.content_admin import cards
from app.content_admin.intake import prepare
from app.content_admin.wire import canonical, decode
from app.errors import ApiError
from tests.t4_invented import batch, document
from tests.test_t4_decisions import guard
from tests.test_t4_review_api import staff_app
from tests.test_t4_staff_guards import AUTH, services


def change(file, group, **fields):
    docs = file["dependencies"][group]
    obj = decode(docs[0]["body"])
    obj.update(fields)
    docs[0] = document(docs[0]["key"], obj)
    if group == "sources":
        book = decode(file["workbook_rows"])
        book["tabs"]["Sources"][0]["M"] = obj["notes"]
        file["workbook_rows"] = canonical(book).decode()


@pytest.mark.parametrize("group", ["sources", "situations"])
def test_F07_AC21_dependency_hold(group):
    file = batch(2)
    change(file, group, notes="Please hold the page.")
    assert not prepare(file).failed
    change(file, group, notes="Look again. H o L d  : unresolved")
    plan = prepare(file)
    assert plan.failed == {"CARD-001"}
    assert any(
        i["code"] == "dependency_hold" and i["pointer"] == f"/dependencies/{group}/0/body/notes"
        for i in plan.issues
    )


def test_F07_AC03_writer_handoff():
    file = batch()
    file["dependencies"]["inventory"][0]["editors"] = []
    plan = prepare(file)
    assert plan.failed == {"CARD-001"}
    assert plan.issues[0]["code"] == "missing_editors"


def test_F07_AC03_safety_ai_and_short_evidence():
    file = batch()
    evidence = decode(file["dependencies"]["situations"][0]["body"])["evidence"]
    evidence[0]["passage"] = "I"
    change(file, "situations", risk="safety_adjacent", evidence=evidence)
    assert {i["code"] for i in prepare(file).issues} == {
        "clinical_draft_required",
        "unverified_passage",
    }


@pytest.mark.parametrize("action", ["approve", "publish"])
def test_F07_AC01_role_before_stage(action, monkeypatch):
    db = MagicMock()
    vid = uuid4()
    summary = guard(vid)
    monkeypatch.setattr(cards, "detail", lambda *_: dict(summary=summary, actions=[], blocks=[]))
    move = dict(action=action, expected=summary)
    if action == "approve":
        move["review_date"] = "2099-01-01"
    with pytest.raises(ApiError) as refusal:
        cards.transition(db, dict(roles=["author"]), vid, move, None)
    assert refusal.value.status == 403
    db.execute.assert_not_called()


@pytest.mark.parametrize("action", ["hold", "withdraw", "submit"])
@pytest.mark.parametrize("during_write", [False, True])
def test_F07_AC21_only_unconfirmed_stops_alarm(action, during_write, capsys, monkeypatch):
    svc, _ = services("author", "clinical_reviewer", "publisher")
    if during_write:
        monkeypatch.setattr(
            cards, "transition", MagicMock(side_effect=ApiError("storage_unavailable"))
        )
    else:
        svc.staff_database = None
    response = TestClient(staff_app(svc)).post(
        f"/api/admin/cards/{uuid4()}/transition",
        headers=AUTH,
        json=dict(action=action, reason="private-fixture"),
    )
    assert response.status_code == 503
    log = capsys.readouterr().err
    assert ("rights_stop_unconfirmed" in log) == (action != "submit")
    assert "private-fixture" not in log


@pytest.mark.database
def test_F07_AC16_AC21_concurrent_import_save_and_source_stop(monkeypatch):
    import time
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app.content_admin import import_store
    from app.content_admin.import_api import register_imports
    from tests.t2_support import STAFF, connect, transaction
    from tests.test_t4_database import bind, provision
    from tests.test_t4_fixes import START
    from tests.test_t4_review_api import client, expected
    from tests.test_t4_split import source

    with connect() as db, connect() as db2, connect() as db3, connect() as db4:
        author, _ = provision(db, "author")
        _, editor = provision(db, "clinical_reviewer")
        key = uuid4().hex
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'question','clinical')", (key,)
            )
        with transaction(db, STAFF):
            bind(db, author)
            src, first = source(db)
        a, b, save, stop = [client(c, author) for c in (db, db2, db3, db4)]
        register_imports(a.app)
        register_imports(b.app)
        base = "/api/admin/imports"
        cards_path = "/api/admin/cards"
        draft = save.post(cards_path, json=dict(START, request_id=str(uuid4()))).json()
        draft["fields"]["title"] = "edited fixture"
        file = batch(1, editor=str(editor), offset=750)
        file["dependencies"]["bindings"][0]["question_key"] = key
        request = dict(
            file=file, checked_fingerprint=prepare(file).digest.hex(), receipt_id=str(uuid4())
        )
        locked, release = Event(), Event()
        original = import_store.compare

        def pause(conn, plan):
            if conn is db:
                locked.set()
                assert release.wait(10)
            return original(conn, plan)

        monkeypatch.setattr(import_store, "compare", pause)
        for http in (a, b, save, stop):
            http.app.state.services.settings.commit_budget_s = 1
        with ThreadPoolExecutor(4) as pool:
            one = pool.submit(a.post, base, json=request)
            assert locked.wait(10)
            two = pool.submit(b.post, base, json=dict(request, receipt_id=str(uuid4())))
            put = pool.submit(
                save.put,
                cards_path + "/" + draft["summary"]["version_id"],
                json=dict(expected=expected(draft), fields=draft["fields"]),
            )
            halt = pool.submit(
                stop.post,
                f"/api/admin/sources/{src}/restrictions",
                json=dict(expected_rights_revision=first, reason="fixture"),
            )
            # Observe both ordinary writers actually waiting behind the first import.
            with connect() as observer:
                until = time.monotonic() + 4
                while time.monotonic() < until:
                    if (
                        observer.execute("""SELECT count(*) FROM pg_locks WHERE
                        locktype='advisory' AND classid=70411 AND objid=0 AND
                        mode='ShareLock' AND NOT granted""").fetchone()[0]
                        == 2
                    ):
                        break
                    time.sleep(0.02)
                else:
                    release.set()
                    pytest.fail("both writers must wait for the active import")
            # Hold the import past the ordinary one-second request budget.
            time.sleep(1.25)
            release.set()
            responses = [f.result() for f in (one, two, put, halt)]
        assert [r.status_code for r in responses] == [200] * 4
        created, unchanged, saved, stopped = [r.json() for r in responses]
        assert created["items"][0]["outcome"] == "created"
        assert unchanged["items"][0]["outcome"] == "unchanged"
        assert created["items"][0]["version_id"] == unchanged["items"][0]["version_id"]
        assert saved["fields"]["title"] == "edited fixture"
        assert stopped["state"] == "restricted" and stopped["rights_revision"] != first
