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
