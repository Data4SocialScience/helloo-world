"""Synthetic endpoints exercised through the verified-subject seam."""

from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from tests.t2_support import connect
from tests.test_t4_fixes import START, ready


def client(db, subject):
    services = SimpleNamespace(
        verifier=SimpleNamespace(verify=lambda _: SimpleNamespace(subject=subject)),
        staff_database=SimpleNamespace(connect=lambda: nullcontext(db)),
        settings=SimpleNamespace(commit_budget_s=5),
    )
    return TestClient(create_app(services), headers={"Authorization": "Bearer fixture"})


def test_F07_AC01_staff_auth_before_parameters():
    assert TestClient(create_app()).get("/api/admin/cards?limit=bad").status_code == 503


def expected(detail):
    return {k: detail["summary"][k] for k in ("state", "revision", "hash", "version_id")}


@pytest.mark.database
def test_F07_AC01_AC03_AC12_AC21_recovery_queue_and_stop():
    with connect() as db:
        version, subject, reviewer, _ = ready(db)
        author = client(db, subject)
        clinician = client(db, reviewer)
        base = "/api/admin/cards"
        body = dict(START, request_id=str(uuid4()), synthetic=True)
        created = author.post(base, json=body)
        assert created.status_code == 200
        detail = created.json()
        receipt = "/api/admin/creations/" + body["request_id"]
        assert author.get(receipt).json()["version_id"] == detail["summary"]["version_id"]
        assert clinician.get(receipt).status_code == 403
        assert author.post(base, json=body).json() == detail
        assert author.post(base, json=dict(body, title="other")).status_code == 409
        assert author.get(base + "?state=draft&limit=1").status_code == 200
        path = f"{base}/{version}"
        current = clinician.get(path).json()
        assert current["summary"]["serving_version_id"] == str(version)
        move = dict(action="hold", expected=expected(current), reason="fixture")
        result = clinician.post(path + "/transition", json=move)
        assert result.status_code == 200
        assert result.json()["holds"][0]["versions"] == [str(version)]
        assert "serving_version_id" not in result.json()["summary"]
        assert clinician.post(path + "/transition", json=move).status_code == 409


@pytest.mark.database
def test_F07_AC02_AC03_AC21_author_publisher_boundaries():
    from tests.t2_support import STAFF, transaction
    from tests.test_t4_database import bind, provision
    from tests.test_t4_split import source

    with connect() as db:
        a, _ = provision(db, "author")
        b, _ = provision(db, "publisher")
        author, publisher = client(db, a), client(db, b)
        with transaction(db, STAFF):
            bind(db, a)
            src, first = source(db)
        url = f"/api/admin/sources/{src}"
        assert publisher.get(url + "/uses").status_code == 403
        assert publisher.get("/api/admin/catalog?kind=fact").status_code == 403
        assert author.get(url + "/uses").json()["current"]["rights_revision"] == first
        body = dict(reason="fixture", expected_rights_revision=first)
        assert publisher.post(url + "/restrictions", json=body).status_code == 403
        assert author.post(url + "/restrictions", json=body).json()["state"] == "restricted"
        assert author.post(url + "/restrictions", json=body).status_code == 409
        acl = "/api/admin/draft-access"
        assert author.get(acl).status_code == 403
        version = ready(db)[0]
        change = dict(
            target=dict(scope="card", version_id=str(version)),
            expected_sequence=0,
            enabled=False,
            reason="fixture",
        )
        assert publisher.post(acl, json=change).json()["sequence"] == 1
        assert publisher.post(acl, json=change).status_code == 409
        assert publisher.get(acl).status_code == 200


@pytest.mark.database
def test_F07_AC03_AC06_caution_refused_before_save():
    with connect() as db:
        _, a, _, _ = ready(db)
        author = client(db, a)
        path = "/api/admin/cards"
        draft = author.post(path, json=dict(START, request_id=str(uuid4()))).json()
        url = path + "/" + draft["summary"]["version_id"]
        fields = draft["fields"]
        fields.update(
            claims=[
                dict(
                    number=1,
                    kind="caution",
                    variant="less_time",
                    locked=True,
                    wording="fixture",
                    uses_disclosure=True,
                )
            ],
            conditions=[
                dict(
                    number=1,
                    kind="applicability",
                    question_version_id=str(uuid4()),
                    fact_version_id=str(uuid4()),
                    operator="eq",
                    value=False,
                    plain_words="fixture",
                    exclusion=True,
                    caution_claim=1,
                )
            ],
        )
        result = author.put(url, json=dict(expected=expected(draft), fields=fields))
        assert result.status_code == 422
        assert result.json()["issues"][0]["code"] == "general_caution_required"
        assert expected(author.get(url).json()) == expected(draft)
