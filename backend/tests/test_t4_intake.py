"""F07 whole-file acceptance tests."""

import time
from uuid import uuid4

import pytest

from app.content_admin.wire import canonical, decode
from tests.t2_support import connect, transaction
from tests.t4_invented import batch, document
from tests.test_t4_database import provision
from tests.test_t4_review_api import check_contract, client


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
        other, _ = provision(db, "author")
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
        file = batch(17)
        for row in file["dependencies"]["bindings"]:
            row["question_key"] = key
        base = "/api/admin/imports"
        assert denied.post(base + "/check", content=b"{").status_code == 403
        result = check_contract(api.post(base + "/check", json=file), "FileCheck")
        assert len(result["held"]) == 1
        request = dict(
            receipt_id=str(uuid4()), file=file, checked_fingerprint=result["fingerprint"]
        )
        path = base + "/" + request["receipt_id"]
        assert api.get(path).status_code == 404
        receipt = check_contract(api.post(base, json=request), "ImportReceipt")
        assert api.get(path).json() == receipt == api.post(base, json=request).json()
        assert outsider.get(path).status_code == 404
        assert len(receipt["items"]) == 17
        assert sum(item["held_at_import"] for item in receipt["items"]) == 1
        assert len(api.post(base + "/check", json=file).json()["unchanged"]) == 17
        request["file"]["workbook_rows"] += " "
        assert api.post(base, json=request).status_code == 409
