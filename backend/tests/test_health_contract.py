"""GET /health and the contract (api/openapi.yaml, approved 2026-11-22)."""

from __future__ import annotations

from typing import Any

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from openapi_spec_validator import validate
from openapi_spec_validator.readers import read_from_filename

from tests.support import CONTRACT


def _contract() -> dict[str, Any]:
    spec, _ = read_from_filename(str(CONTRACT))
    return dict(spec)


def _client() -> TestClient:
    from app.api import create_app

    return TestClient(create_app())


def test_contract_is_valid_openapi() -> None:
    validate(_contract())


def test_app_routes_equal_contract_operations() -> None:
    from app.api import create_app

    contract_ops = {
        (path, method.upper())
        for path, item in _contract()["paths"].items()
        for method in item
        if method in {"get", "put", "post", "delete", "patch", "options", "head", "trace"}
    }
    app_ops = {
        (route.path, method)
        for route in create_app().routes
        if isinstance(route, APIRoute)
        for method in route.methods
        if method != "HEAD"
    }
    assert app_ops == contract_ops


def test_health_returns_contract_body_and_no_store() -> None:
    response = _client().get("/health")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    schema = _contract()["components"]["schemas"]["Health"]
    body = response.json()
    assert set(body) == set(schema["required"]) == set(schema["properties"])
    assert body["status"] == schema["properties"]["status"]["const"]


def test_no_route_outside_the_contract_is_served() -> None:
    client = _client()
    for path in ("/docs", "/redoc", "/openapi.json", "/"):
        assert client.get(path).status_code == 404, path
