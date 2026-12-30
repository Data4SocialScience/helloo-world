"""Synthetic endpoints exercised through the verified-subject seam."""

from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.content_admin.routes import register
from tests.t2_support import connect
from tests.test_t4_fixes import START, ready


def staff_app(services=None):
    # Activation in the default app must land with the reserved OpenAPI status edits.
    app = create_app(services)
    register(app)
    return app


def client(db, subject):
    services = SimpleNamespace(
        verifier=SimpleNamespace(verify=lambda _: SimpleNamespace(subject=subject)),
        staff_database=SimpleNamespace(connect=lambda: nullcontext(db)),
        settings=SimpleNamespace(commit_budget_s=5),
    )
    return TestClient(staff_app(services), headers={"Authorization": "Bearer fixture"})


def test_F07_AC01_staff_auth_before_parameters():
    assert TestClient(staff_app()).get("/api/admin/cards?limit=bad").status_code == 503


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
        assert publisher.post(acl, json=dict(change, enabled=True)).status_code == 403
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


def check_contract(response, name):
    from pathlib import Path

    import yaml
    from jsonschema import Draft202012Validator

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    spec = yaml.safe_load(
        (Path(__file__).parents[2] / "api/openapi.yaml").read_text(encoding="utf8")
    )
    Draft202012Validator(
        {"components": spec["components"], "$ref": "#/components/schemas/" + name}
    ).validate(response.json())
    return response.json()


@pytest.mark.database
def test_F07_AC04_AC05_AC07_AC08_review_and_prepared_publication():
    from tests.test_t4_database import provision
    from tests.test_t4_fixes import DUE, SEARCH

    with connect() as db:
        a, _ = provision(db, "author", "publisher")
        r, _ = provision(db, "clinical_reviewer")
        author = client(db, a)
        reviewer = client(db, r)
        base = "/api/admin/cards"
        draft = check_contract(
            author.post(base, json=dict(START, request_id=str(uuid4()))), "CardDetail"
        )
        path = base + "/" + draft["summary"]["version_id"]
        fields = draft["fields"]
        fields.update(
            licence="fixture",
            disclosure="fixture",
            examples=["fixture"],
            claims=[
                dict(
                    number=1,
                    kind="action",
                    variant="general",
                    locked=True,
                    wording="fixture",
                    uses_disclosure=True,
                )
            ],
            variants=[dict(variant="general", conditions=[])],
        )
        saved = check_contract(
            author.put(path, json=dict(expected=expected(draft), fields=fields)), "CardDetail"
        )
        step = path + "/transition"
        review = check_contract(
            author.post(step, json=dict(action="submit", expected=expected(saved))), "CardDetail"
        )
        approve = dict(action="approve", expected=expected(review), review_date=DUE)
        assert author.post(step, json=approve).status_code == 403
        approved = check_contract(reviewer.post(step, json=approve), "CardDetail")
        publish = dict(action="publish", expected=expected(approved))
        assert author.post(step, json=publish).status_code == 422

        class Prepared:
            def prepared(self, vid, digest):
                assert str(vid) == draft["summary"]["version_id"]
                return dict(SEARCH, hash=digest)

        author.app.state.content_index = Prepared()
        published = check_contract(author.post(step, json=publish), "CardDetail")
        assert published["summary"]["state"] == "published"
        withdrawn = check_contract(
            author.post(
                step,
                json=dict(
                    action="withdraw",
                    expected=expected(published),
                    reason="fixture",
                    classification="error",
                ),
            ),
            "CardDetail",
        )
        assert withdrawn["confirmed"] is False


@pytest.mark.database
def test_F07_AC03_AC04_asset_registry_and_review():
    from tests.t2_support import transaction
    from tests.test_t4_database import provision
    from tests.test_t4_fixes import DUE

    with connect() as db:
        a, _ = provision(db, "author")
        r, _ = provision(db, "clinical_reviewer")
        author = client(db, a)
        reviewer = client(db, r)
        key = uuid4().hex
        with transaction(db, "migrator"):
            db.execute(
                "INSERT INTO content.asset_registry VALUES (%s,'goal_template','clinical')", (key,)
            )
        check_contract(author.get("/api/admin/catalog?kind=registry"), "CatalogPage")
        base = "/api/admin/assets"
        fields = dict(key=key, category="clinical", behaviour="fixture", criteria="fixture")
        body = dict(
            request_id=str(uuid4()),
            kind="goal_template",
            fields=fields,
            placeholder=False,
            synthetic=False,
        )
        draft = check_contract(author.post(base, json=body), "ReviewDetail")
        path = base + "/" + draft["summary"]["version_id"]
        save = dict(expected=expected(draft), fields=dict(fields, criteria="fixture two"))
        saved = check_contract(author.put(path, json=save), "ReviewDetail")
        step = path + "/transition"
        review = check_contract(
            author.post(step, json=dict(action="submit", expected=expected(saved))), "ReviewDetail"
        )
        approve = dict(action="approve", expected=expected(review), review_date=DUE)
        approved = check_contract(reviewer.post(step, json=approve), "ReviewDetail")
        assert approved["summary"]["state"] == "approved"
        check_contract(author.get(base + "?kind=goal_template"), "ReviewList")


def test_F07_AC01_staged_operations_match_contract_and_require_staff():
    from fastapi.routing import APIRoute

    from tests.test_health_contract import _contract
    from tests.test_t4_staff_guards import services

    svc, db = services()
    app = staff_app(svc)
    http = TestClient(app)
    spec = _contract()["paths"]
    actual = set()
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/admin/"):
            continue
        for method in route.methods:
            actual.add((route.path, method.lower()))
            assert route.operation_id == spec[route.path][method.lower()]["operationId"]
            path = route.path.format(version_id="bad", source_version_id="bad", request_id="bad")
            assert http.request(method, path, content=b"{").status_code == 401
            db.execute.assert_not_called()
    assert actual == {
        (path, verb)
        for path, ops in spec.items()
        if path.startswith("/api/admin/") and not path.startswith("/api/admin/imports")
        for verb in ops
        if verb in ("get", "post", "put")
    }


@pytest.mark.database
def test_F07_AC21_source_cursor_expires_after_stop():
    from tests.test_t4_split import published_set

    with connect() as db:
        a, _, src, allowed, _ = published_set(db)
        author = client(db, a)
        path = f"/api/admin/sources/{src}"
        page = check_contract(author.get(path + "/uses?limit=1"), "SourceUses")
        cursor = page["next_cursor"]
        assert cursor
        check_contract(
            author.post(
                path + "/restrictions",
                json={"expected_rights_revision": str(allowed), "reason": "fixture"},
            ),
            "RightsStatus",
        )
        assert author.get(path + "/uses", params={"cursor": cursor}).status_code == 409
