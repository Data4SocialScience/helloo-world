"""Staff refusal order, budgets and coded stop escalation."""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.content_admin import session, wire
from app.errors import ApiError

PATH = f"/api/admin/cards/{uuid4()}/rights-stops"
AUTH = {"Authorization": "Bearer synthetic"}
CANARY = "private-synthetic-reason"


def services(*roles):
    conn = MagicMock()
    conn.info.transaction_status = psycopg.pq.TransactionStatus.IDLE
    staff = uuid4()
    conn.execute.return_value.fetchone.return_value = (staff, roles, [3])
    return SimpleNamespace(
        settings=SimpleNamespace(commit_budget_s=3),
        verifier=SimpleNamespace(verify=lambda _: SimpleNamespace(subject=uuid4())),
        staff_database=SimpleNamespace(connect=lambda: nullcontext(conn)),
    ), conn


def test_F07_AC01_no_token_or_wrong_role():
    for roles in [(), ("clinical_reviewer",), ("publisher",)]:
        svc, conn = services(*roles)
        client = TestClient(create_app(svc))
        assert client.get("/api/admin/session").status_code == 401
        assert client.post(PATH, content=b"{").status_code == 401
        conn.execute.assert_not_called()
        assert client.post(PATH, headers=AUTH, content=b"{").status_code == 403
        if not roles:
            assert client.get("/api/admin/session", headers=AUTH).status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {"reason": "ok", "actor": "x"},
        {"reason": "x" * 501},
        {"reason": "a\0b"},
        {"reason": " "},
    ],
)
def test_F07_AC01_single_invalid_field(payload):
    svc, _ = services("author")
    res = TestClient(create_app(svc)).post(PATH, headers=AUTH, json=payload)
    assert res.status_code == 400


def test_F07_AC01_stop_uses_small_limit():
    svc, _ = services("author")
    response = TestClient(create_app(svc)).post(PATH, headers=AUTH, content=b" " * (16384 + 1))
    assert response.status_code == 413


def test_F07_AC03_import_chunk_limit():
    async def chunks():
        for _ in range(32):
            yield b" " * 1024 * 1024
        yield b"x"
        pytest.fail("read past limit")

    with pytest.raises(ApiError) as exc:
        asyncio.run(wire.body(SimpleNamespace(stream=chunks)))
    assert exc.value.status == 413


@pytest.mark.parametrize("missing", [True, False])
def test_F07_AC21_stop_unconfirmed_is_coded(missing, capsys):
    svc, conn = services("author")
    if missing:
        svc.staff_database = None
    else:
        original = conn.execute.return_value

        def execute(query, *params):
            if "stop_card_rights" in query:
                raise psycopg.errors.LockNotAvailable(CANARY)
            return original

        conn.execute.side_effect = execute
    response = TestClient(create_app(svc)).post(PATH, headers=AUTH, json={"reason": CANARY})
    assert response.status_code == 503
    output = capsys.readouterr().err
    assert "rights_stop_unconfirmed" in output and CANARY not in output + response.text
    if not missing:
        assert "55P03" in output and "LockNotAvailable" in output


def test_F07_AC19_retry_and_deadline(monkeypatch):
    svc, conn = services("author")
    work = MagicMock(side_effect=[psycopg.errors.DeadlockDetected(), 1])
    assert session.run(svc, uuid4(), work) == 1
    assert work.call_count == 2
    work = MagicMock(side_effect=psycopg.errors.LockNotAvailable())
    with pytest.raises(ApiError):
        session.run(svc, uuid4(), work)
    assert work.call_count == 2
    times = iter([0, 0, 4])
    monkeypatch.setattr(session, "monotonic", lambda: next(times))
    with pytest.raises(ApiError):
        session.run(svc, uuid4(), lambda *_: 1)
    assert conn.transaction.return_value.__exit__.call_args.args[0] is ApiError


def test_F07_AC02_actor_lock_before_permission_read():
    svc, conn = services("author")
    session.run(svc, uuid4(), lambda *_: 1)
    statements = [call.args[0] for call in conn.execute.call_args_list]
    assert next(i for i, x in enumerate(statements) if "content.actor()" in x) < next(
        i for i, x in enumerate(statements) if "content.current_staff()" in x
    )
