"""Staff identity and transaction boundaries on synthetic subjects."""

from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from tests.t2_support import connect
from tests.test_t4_database import provision


def test_F07_AC01_staff_requires_authentication():
    assert TestClient(create_app()).get("/api/admin/session").status_code == 503
    assert TestClient(create_app()).post("/api/admin/cards/bad/rights-stops").status_code == 503


@pytest.mark.database
def test_F07_AC01_AC02_reused_connection_resets_on_success_and_failure():
    from app.content_admin.session import run

    with connect() as db:
        subject, staff = provision(db, "author")
        identity = SimpleNamespace(subject=subject)
        connector = SimpleNamespace(connect=lambda: nullcontext(db))
        services = SimpleNamespace(
            verifier=SimpleNamespace(verify=lambda _: identity),
            database=connector,
            staff_database=connector,
            settings=SimpleNamespace(commit_budget_s=2),
        )
        client = TestClient(create_app(services), headers={"Authorization": "Bearer fixture"})
        path = "/api/admin/session"
        assert client.get(path).json() == {
            "staff_id": str(staff),
            "roles": ["author"],
            "review_classes": [3],
        }
        assert client.get("/api/session").status_code == 403
        from tests.test_t4_fixes import ready

        version, *_ = ready(db)
        stop = f"/api/admin/cards/{version}/rights-stops"
        assert client.post(stop, json={"reason": " ", "author": "x"}).status_code == 400
        response = client.post(stop, json={"reason": "fixture"})
        assert response.status_code == 200
        assert response.json()["versions"] == [str(version)]
        assert response.json()["placed_by"] == str(staff)

        def clean():
            assert db.execute(
                "SELECT current_user=session_user,"
                " nullif(current_setting('app.staff_subject',true),'')"
            ).fetchone() == (True, None)

        clean()

        def fail(conn, actor):
            for key in ("lock_timeout", "idle_in_transaction_session_timeout", "statement_timeout"):
                assert (
                    0
                    < int(
                        conn.execute(
                            "SELECT setting FROM pg_settings WHERE name=%s", (key,)
                        ).fetchone()[0]
                    )
                    <= 2000
                )
            raise ValueError("synthetic")

        with pytest.raises(ValueError):
            run(services, subject, fail)
        clean()
        identity.subject = uuid4()
        assert client.post("/api/admin/cards/bad/rights-stops", content=b"{").status_code == 403
        assert client.get(path).status_code == 403
        clean()
