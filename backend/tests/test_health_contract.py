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


METHODS = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}


def _contract_ops() -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (path, method.upper()): operation
        for path, item in _contract()["paths"].items()
        for method, operation in item.items()
        if method in METHODS
    }


def _app_ops() -> set[tuple[str, str]]:
    from app.api import create_app

    return {
        (route.path, method)
        for route in create_app().routes
        if isinstance(route, APIRoute)
        for method in route.methods
        if method != "HEAD"
    }


def test_app_routes_equal_contract_operations() -> None:
    """The app serves exactly the contract's built operations. An approved
    operation that no code serves yet carries `x-status: planned` and the
    `x-task` that builds it; that task removes the marker."""
    ops = _contract_ops()
    planned = {key for key, op in ops.items() if op.get("x-status") == "planned"}
    for key in planned:
        assert ops[key].get("x-task"), key
    assert {op.get("x-status") for op in ops.values()} <= {None, "planned"}
    assert _app_ops() == set(ops) - planned


def test_no_planned_operation_is_served() -> None:
    planned = {key for key, op in _contract_ops().items() if op.get("x-status") == "planned"}
    assert not planned & _app_ops()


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
