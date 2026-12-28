"""GET /api/health and the contract (api/openapi.yaml, approved 2026-11-22; moved
from /health by T3 PR 2, agreed with the frontend lead)."""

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
    """The app serves exactly the contract's built operations. An approved
    operation that no code serves yet is marked `x-status: planned`, with the
    `x-task` that builds it; that task removes the mark."""
    from app.api import create_app

    contract_ops = {
        (path, method.upper()): operation
        for path, item in _contract()["paths"].items()
        for method, operation in item.items()
        if method in {"get", "put", "post", "delete", "patch", "options", "head", "trace"}
    }
    app_ops = {
        (route.path, method)
        for route in create_app().routes
        if isinstance(route, APIRoute)
        for method in route.methods
        if method != "HEAD"
    }
    planned = {key for key, op in contract_ops.items() if op.get("x-status") == "planned"}
    assert {op.get("x-status") for op in contract_ops.values()} <= {None, "planned"}
    assert all(contract_ops[key].get("x-task") for key in planned)
    # A built route missing from the contract fails.
    assert app_ops - set(contract_ops) == set()
    # An unmarked operation that is not built fails.
    assert set(contract_ops) - planned - app_ops == set()
    # A marked operation that is built fails, so no mark is left behind.
    assert planned & app_ops == set()


def test_health_is_served_under_api_and_nowhere_else() -> None:
    paths = _contract()["paths"]
    assert "/api/health" in paths and "/health" not in paths
    assert paths["/api/health"]["get"]["operationId"] == "getHealth"
    assert paths["/api/health"]["get"]["security"] == []
    assert _client().get("/health").status_code == 404


def test_health_returns_contract_body_and_no_store() -> None:
    response = _client().get("/api/health")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    schema = _contract()["components"]["schemas"]["Health"]
    body = response.json()
    assert set(body) == set(schema["required"]) == set(schema["properties"])
    assert body["status"] == schema["properties"]["status"]["const"]


def test_no_route_outside_the_contract_is_served() -> None:
    client = _client()
    for path in ("/docs", "/redoc", "/openapi.json", "/", "/health", "/api", "/api/docs"):
        assert client.get(path).status_code == 404, path
