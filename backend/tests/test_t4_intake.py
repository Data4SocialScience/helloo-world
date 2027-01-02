"""F07 whole-file acceptance tests."""

import time
from uuid import uuid4

import pytest

from app.content_admin.wire import canonical, decode
from tests.t2_support import connect, transaction
from tests.t4_invented import batch, document
from tests.test_t4_database import provision
from tests.test_t4_review_api import check_contract, client, expected


def test_F07_AC03_AC16_full_size():
    from app.content_admin.intake import prepare

    file = batch(143)
    start = time.perf_counter()
    plan = prepare(file)
    print("preflight", len(canonical(file)), time.perf_counter() - start)
    assert len(plan.report["ready"]) == 135, plan.report["issues"][:3]
    assert len(plan.report["held"]) == 8
    assert len(plan.items) == 143
    assert plan.items[0]["fields"]["claims"][0]["wording"] == "fixture"
    assert plan.questions["fixture"]["options"][0]["value"] is False


def test_F07_AC03_AC16_all_defects_at_once():
    from app.content_admin.intake import prepare

    file = batch(13)
    deps = file["dependencies"]
    deps["bindings"] = deps["bindings"][3:]
    for i in (3, 4):
        doc = deps["captures"][i]
        deps["captures"][i] = document(doc["key"], doc["body"][:100])
    for i in range(5, 12):
        deps["bindings"].append(deps["bindings"][i - 3])
    book = decode(file["workbook_rows"])
    book["tabs"]["Cards"].pop()
    file["workbook_rows"] = canonical(book).decode()
    report = prepare(file).report
    assert len(report["blocked"]) == 12
    assert len(report["omitted"]) == 1
    captures = {i["pointer"] for i in report["issues"] if i["code"] == "capture_too_short"}
    assert captures == {"/dependencies/captures/3/body", "/dependencies/captures/4/body"}
    codes = {i["code"] for i in report["issues"]}
    assert {"question_link", "capture_too_short", "ambiguous_binding", "omitted"} <= codes


def test_F07_AC03_AC21_stripped_hold_and_tamper():
    from app.content_admin.intake import prepare

    file = batch(17)
    file["dependencies"]["inventory"][-1].update(status="clear", issues=[])
    file["dependencies"]["sources"][0]["body"] += " "
    report = prepare(file).report
    assert {"inventory_mismatch", "fingerprint_mismatch"} <= {i["code"] for i in report["issues"]}
    assert len(report["blocked"]) == 2


@pytest.mark.database
def test_F07_AC03_AC16_receipt_and_actor():
    from app.content_admin.import_api import register_imports

    with connect() as db:
        author, _ = provision(db, "author")
        other, editor = provision(db, "author", "clinical_reviewer")
        publisher, _ = provision(db, "publisher")
        key = uuid4().hex
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'question','clinical')", (key,)
            )
        api = client(db, author)
        outsider = client(db, other)
        denied = client(db, publisher)
        for http in (api, outsider, denied):
            register_imports(http.app)
            http.app.state.services.settings.commit_budget_s = 2
        file = batch(143, editor=str(editor))
        for row in file["dependencies"]["bindings"]:
            row["question_key"] = key
        base = "/api/admin/imports"
        assert denied.post(base + "/check", content=b"{").status_code == 403
        result = check_contract(api.post(base + "/check", json=file), "FileCheck")
        assert len(result["held"]) == 8
        request = dict(
            receipt_id=str(uuid4()), file=file, checked_fingerprint=result["fingerprint"]
        )
        path = base + "/" + request["receipt_id"]
        assert api.get(path).status_code == 404
        from copy import deepcopy

        broken = deepcopy(request)
        broken["file"]["dependencies"]["inventory"][-1]["editors"] = [str(uuid4())]
        broken["checked_fingerprint"] = api.post(base + "/check", json=broken["file"]).json()[
            "fingerprint"
        ]
        assert api.post(base, json=broken).status_code == 422
        assert api.get(path).status_code == 404
        assert len(api.post(base + "/check", json=file).json()["ready"]) == 135
        start = time.perf_counter()
        response = api.post(base, json=request)
        print("143-card commit incl validation and response", time.perf_counter() - start)
        receipt = check_contract(response, "ImportReceipt")
        page = check_contract(
            api.get("/api/admin/cards/" + receipt["items"][0]["version_id"]), "CardDetail"
        )
        assert str(editor) in page["contributors"]
        assert page["prior_review"] == ["fixture only"]
        assert page["summary"]["state"] == "draft"
        step = "/api/admin/cards/" + page["summary"]["version_id"] + "/transition"
        submitted = api.post(step, json=dict(action="submit", expected=expected(page)))
        assert submitted.status_code == 200, submitted.text
        refused = outsider.post(
            step,
            json=dict(
                action="approve", expected=expected(submitted.json()), review_date="2099-01-01"
            ),
        )
        assert refused.status_code == 422 and refused.json()["issues"][0]["code"] == "contributor"
        assert api.get(path).json() == receipt == api.post(base, json=request).json()
        assert outsider.get(path).status_code == 404
        assert len(receipt["items"]) == 143
        assert sum(item["held_at_import"] for item in receipt["items"]) == 8
        assert len(api.post(base + "/check", json=file).json()["unchanged"]) == 143
        request["file"]["workbook_rows"] += " "
        assert api.post(base, json=request).status_code == 409
        request["checked_fingerprint"] = api.post(base + "/check", json=file).json()["fingerprint"]
        refused = api.post(base, json=request)
        assert refused.status_code == 409 and refused.json()["reason"] == "id_reused"
        assert api.get(path).json() == receipt


def test_F07_AC03_AC16_check_never_writes_and_failed_read_can_recover():
    from datetime import UTC, datetime
    from unittest.mock import MagicMock

    import psycopg
    from fastapi.testclient import TestClient

    from app.api import create_app
    from app.content_admin.import_api import register_imports
    from tests.test_t4_staff_guards import AUTH, services

    svc, conn = services("author")
    app = create_app(svc)
    base = "/api/admin/imports"
    http = TestClient(app, headers=AUTH)
    assert http.post(base + "/check", json={}).status_code == 404
    register_imports(app)
    staff, card, version = uuid4(), uuid4(), uuid4()
    writes = []
    reads = []

    def execute(sql, *args):
        row = MagicMock()
        row.fetchone.return_value = None
        row.fetchall.return_value = []
        if "current_staff" in sql:
            row.fetchone.return_value = (staff, ["author"], [3])
        if "asset_registry" in sql:
            row.fetchall.return_value = [("fixture",)]
        if any(k in sql for k in ("add_dependency", "review_asset", "import_drafts")):
            writes.append(sql)
        if "fingerprint,actor,committed_at" in sql:
            reads.append(sql)
            if len(reads) == 1:
                assert conn.transaction.return_value.__exit__.call_args.args[0] is None
                raise psycopg.OperationalError()
            row.fetchone.return_value = (
                bytes.fromhex(result["fingerprint"]),
                staff,
                datetime.now(UTC),
            )
        if "receipt_line" in sql:
            row.fetchall.return_value = [("CARD-001", 1, bytes(32), card, version, True, False)]
        return row

    conn.execute.side_effect = execute
    file = batch(1)
    result = check_contract(http.post(base + "/check", json=file), "FileCheck")
    request = dict(receipt_id=str(uuid4()), file=file, checked_fingerprint="0" * 64)
    assert http.post(base, json=request).status_code == 409
    file["dependencies"]["bindings"].clear()
    request["checked_fingerprint"] = http.post(base + "/check", json=file).json()["fingerprint"]
    assert http.post(base, json=request).status_code == 422
    assert not writes
    request.update(file=batch(1), checked_fingerprint=result["fingerprint"])
    assert http.post(base, json=request).status_code == 503
    receipt = check_contract(http.get(base + "/" + request["receipt_id"]), "ImportReceipt")
    assert str(version) == receipt["items"][0]["version_id"]
    assert sum("import_drafts" in sql for sql in writes) == 1


def test_F07_AC03_refuse_unreachable_answer_and_workbook_edit():
    from app.content_admin.intake import prepare

    file = batch(1)
    file["dependencies"]["bindings"][0]["options"].pop(0)
    book = decode(file["workbook_rows"])
    book["tabs"]["Claims"][0]["Z"] = "changed"
    file["workbook_rows"] = canonical(book).decode()
    issues = prepare(file).issues
    assert "invalid_binding" in {i["code"] for i in issues}
    assert any(
        i.get("row") == 1 and i["code"] in ("extra_column", "workbook_mismatch") for i in issues
    )


def test_F07_AC16_situation_passage_points_to_the_source_document():
    from app.content_admin.intake import prepare

    file = batch(1)
    situations = file["dependencies"]["situations"]
    record = decode(situations[0]["body"])
    record["evidence"][0]["passage"] = "absent from this capture"
    situations[0] = document(situations[0]["key"], record)
    issue = next(i for i in prepare(file).issues if i["code"] == "unverified_passage")
    assert issue["pointer"] == "/dependencies/situations/0/body/evidence/0/passage"
    assert issue["affected_cards"] == ["CARD-001"]
