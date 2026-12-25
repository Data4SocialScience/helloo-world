"""Shared helpers for the T3 API tests (identity and consent). Synthetic data only.

The application modules T3 PR 2 adds (`app.auth`, `app.services`, `app.db`,
`app.consent`) are imported inside the helpers, never at module level, so a
missing module fails each test on its own instead of the collection.

The seams the tests use, built in phase 2:
- `app.services.Services.from_settings(settings, *, fetch_keys=None,
  database=None, wording=None)`: everything the API needs; each keyword
  replaces one production part (None keeps it);
- `app.api.create_app(services)`;
- `app.auth.TokenVerifier(supabase_url, *, fetch, clock)` with `.verify(token)`,
  and the errors `NotSignedIn` (`.reason`) and `SignInUnavailable`;
- `app.db.Database(conninfo)` with `.connect()`, a context manager giving one
  connection;
- `app.consent.Wording(items=..., on=..., off=...)` and `bundled_wording()`.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import secrets
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from testhooks import signin
from tests.support import CONTRACT, TEST_ENV, free_port, read_env_file

# The test build's Supabase address (tests/config/test.env). Nothing listens
# there unless a test starts `python -m testhooks.signin serve`.
SUPABASE_URL = read_env_file(TEST_ENV)["SUPABASE_URL"]
ISSUER = SUPABASE_URL + "/auth/v1"
JWKS_URL = ISSUER + "/.well-known/jwks.json"

# Canary strings: none may appear in any log line or response (SR-21).
CANARY = "canary-t3-5c1e"
CANARY_EMAIL = f"{CANARY}@example.test"
CANARY_GMAIL = f"parvarish-synthetic-{CANARY}@gmail.com"

ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("GET", "/api/session", None),
    ("POST", "/api/account", {"time_zone": "Asia/Karachi"}),
    ("GET", "/api/consent", None),
    (
        "POST",
        "/api/consent/items",
        {"items": [{"key": "adult_caregiver", "text_version": "0" * 64}]},
    ),
    (
        "PUT",
        "/api/consent/storage",
        {"storage_on": True, "text_version": "0" * 64, "version": None},
    ),
]


# --- the contract ------------------------------------------------------------


def contract() -> dict[str, Any]:
    from openapi_spec_validator.readers import read_from_filename

    spec, _ = read_from_filename(str(CONTRACT))
    return dict(spec)


def assert_schema(body: Any, name: str) -> None:
    """`body` is valid against `components.schemas[name]` of the contract."""
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    resource = Resource.from_contents(contract(), default_specification=DRAFT202012)
    registry = Registry().with_resource("urn:parvarish:contract", resource)
    schema = {"$ref": f"urn:parvarish:contract#/components/schemas/{name}"}
    Draft202012Validator(schema, registry=registry).validate(body)


def assert_error(
    response: Any, status: int, code: str, reason: str | None = None
) -> dict[str, Any]:
    """A contract error: status, the Error schema, the code and, if given, the reason."""
    assert response.status_code == status, (response.status_code, response.text)
    body = response.json()
    assert_schema(body, "Error")
    assert body["code"] == code, body
    if reason is not None:
        assert body.get("reason") == reason, body
    if code in {"sign_in_unavailable", "storage_unavailable"}:
        assert isinstance(body.get("retry_after"), int) and body["retry_after"] >= 1, body
    assert "set-cookie" not in response.headers
    return dict(body)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def storage_text_version(on: list[str], off: list[str], period: str) -> str:
    """The contract's StorageWording.text_version, computed independently."""
    canonical = json.dumps(
        {"on": on, "off": off, "raw_text_period": period},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return sha256_hex(canonical)


# --- settings and the app ----------------------------------------------------


def unreachable_database_url() -> str:
    """A conninfo nobody answers on: the database is down."""
    return f"postgresql://parvarish_nobody@127.0.0.1:{free_port()}/parvarish_none?connect_timeout=2"


def t3_env(**overrides: str) -> dict[str, str]:
    env = read_env_file(TEST_ENV)
    env["QUEUE_VOLUME_PATH"] = str(Path(tempfile.gettempdir()) / "parvarish-unused-queue")
    env["PORT"] = "8000"
    env["BIND_HOST"] = "127.0.0.1"
    env["APP_DATABASE_URL"] = unreachable_database_url()
    env.update(overrides)
    return env


def settings(**overrides: str) -> Any:
    from app.core.config import load_settings

    return load_settings(t3_env(**overrides), warn=lambda *args, **fields: None)


class Keys:
    """Supabase's key endpoint, faked: counts fetches and can be down."""

    def __init__(self, document: dict[str, Any] | None = None) -> None:
        self.document = document if document is not None else signin.key_set()
        self.calls: list[str] = []
        self.down = False

    def fetch(self, url: str) -> Any:
        self.calls.append(url)
        if self.down:
            raise ConnectionError("synthetic: the key endpoint is down")
        return copy.deepcopy(self.document)


class Clock:
    """A monotonic clock the test moves."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def verifier(keys: Keys, clock: Clock | None = None) -> Any:
    from app.auth import TokenVerifier

    return TokenVerifier(SUPABASE_URL, fetch=keys.fetch, clock=clock or Clock())


class Untouchable:
    """A database the request must never reach (the token is checked first)."""

    def __init__(self) -> None:
        self.touched = False

    @contextmanager
    def connect(self) -> Iterator[Any]:
        self.touched = True
        raise AssertionError("the request reached the database")
        yield  # pragma: no cover


class Sentinel:
    """A database whose connection is an inert marker object, for spies."""

    def __init__(self) -> None:
        self.connection = object()

    @contextmanager
    def connect(self) -> Iterator[Any]:
        yield self.connection


def unreachable() -> Any:
    from app.db import Database

    return Database(unreachable_database_url())


def client(
    *,
    keys: Keys | None = None,
    database: Any = None,
    wording: Any = None,
    **setting_overrides: str,
) -> TestClient:
    from app.services import Services

    from app.api import create_app

    services = Services.from_settings(
        settings(**setting_overrides),
        fetch_keys=(keys or Keys()).fetch,
        database=database if database is not None else Untouchable(),
        wording=wording,
    )
    return TestClient(create_app(services))


def call(api: TestClient, method: str, path: str, body: Any = None, **kwargs: Any) -> Any:
    return api.request(method, path, json=body, **kwargs)


# --- tokens ------------------------------------------------------------------


def token(**claim_overrides: Any) -> str:
    """A valid email-code token for a fresh synthetic parent, with overrides.
    A value of `...` removes the claim."""
    payload = signin.claims(supabase_url=SUPABASE_URL)
    for name, value in claim_overrides.items():
        if value is ...:
            payload.pop(name, None)
        else:
            payload[name] = value
    return signin.sign(payload)


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


class Parent:
    """One synthetic parent: one Supabase subject, signing in again and again."""

    def __init__(
        self,
        api: TestClient,
        *,
        subject: UUID | None = None,
        method: signin.Method = "email_code",
        email: str | None = None,
    ) -> None:
        self.api = api
        self.subject = subject or uuid4()
        self.method: signin.Method = method
        self.email = email
        self.session_id = uuid4()

    def token(self, **claim_overrides: Any) -> str:
        payload = signin.claims(
            supabase_url=SUPABASE_URL,
            subject=self.subject,
            method=self.method,
            email=self.email,
            session_id=self.session_id,
        )
        payload.update(claim_overrides)
        return signin.sign(payload)

    def sign_in_again(self) -> None:
        """A new Supabase session for the same parent (a new tab or device)."""
        self.session_id = uuid4()

    def call(self, method: str, path: str, body: Any = None) -> Any:
        return self.api.request(method, path, json=body, headers=bearer(self.token()))

    def with_api(self, api: TestClient) -> Parent:
        other = Parent(api, subject=self.subject, method=self.method, email=self.email)
        other.session_id = self.session_id
        return other

    def session(self) -> dict[str, Any]:
        response = self.call("GET", "/api/session")
        assert response.status_code == 200, response.text
        body = response.json()
        assert_schema(body, "Session")
        return dict(body)

    def create(self, time_zone: str = "Asia/Karachi") -> Any:
        return self.call("POST", "/api/account", {"time_zone": time_zone})

    def consent(self) -> dict[str, Any]:
        response = self.call("GET", "/api/consent")
        assert response.status_code == 200, response.text
        body = response.json()
        assert_schema(body, "Consent")
        return dict(body)

    def accept(self, keys: list[str] | None = None, versions: dict[str, str] | None = None) -> Any:
        current = {item["key"]: item["text_version"] for item in self.consent()["items"]}
        chosen = keys if keys is not None else list(current)
        versions = versions or {}
        items = [{"key": k, "text_version": versions.get(k, current[k])} for k in chosen]
        return self.call("POST", "/api/consent/items", {"items": items})

    def choose(
        self, storage_on: bool, version: int | None = None, text_version: str | None = None
    ) -> Any:
        if text_version is None:
            text_version = self.consent()["storage_wording"]["text_version"]
        body = {"storage_on": storage_on, "text_version": text_version, "version": version}
        return self.call("PUT", "/api/consent/storage", body)


# --- the test database (CI only) ---------------------------------------------


@contextmanager
def service_login() -> Iterator[str]:
    """A throwaway login shaped like the deployed API's identity: NOINHERIT,
    a member of app_runtime only, no privilege of its own. Yields its
    conninfo; dropped afterwards. Disposable test database only."""
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    admin = os.environ["NON_MIGRATOR_DATABASE_URL"]
    params = conninfo_to_dict(admin)
    assert params["host"] == "127.0.0.1" and params["dbname"] == "parvarish_test"
    name = "t3_api_" + secrets.token_hex(4)
    password = secrets.token_urlsafe(24)
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute(
            sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(password)
            )
        )
        db.execute(sql.SQL("GRANT app_runtime TO {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(admin, user=name, password=password)
    finally:
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = %s",
                (name,),
            )
            db.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))


def database(conninfo: str) -> Any:
    from app.db import Database

    return Database(conninfo)


def admin_rows(query: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    """Read as the test container's superuser, to check what was stored."""
    from tests.t2_support import connect

    with connect() as db:
        return list(db.execute(query, params).fetchall())


def family_of(subject: UUID) -> UUID | None:
    rows = admin_rows("SELECT family_id FROM family.account WHERE subject = %s", (subject,))
    assert len(rows) <= 1
    return rows[0][0] if rows else None


def lock_waiters() -> int:
    """Backends of the test database waiting on a lock."""
    rows = admin_rows(
        """SELECT count(*) FROM pg_stat_activity
           WHERE datname = 'parvarish_test' AND wait_event_type = 'Lock'"""
    )
    return int(rows[0][0])


def wait_until(condition: Any, timeout: float = 20) -> None:
    """Wait for an observable condition (not a sleep that forces an order)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("condition not reached")
