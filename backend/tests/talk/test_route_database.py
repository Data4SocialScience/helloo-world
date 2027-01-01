"""T9 step 3: a test parent signs up, types a problem and gets one safe answer
from an invented card, and help comes first when something is wrong. The real
routes on the disposable test database; the model is scripted."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.content.reads import read_card
from app.services import Services
from app.talk import turn
from testhooks import talk_standins as practice
from tests import t3_support
from tests.t2_support import connect
from tests.talk.test_store import scoped
from tests.talk.test_wire import fits
from tests.test_t4_fixes import ready

pytestmark = pytest.mark.database

CONTACT = {"name": practice.CONTACT[0], "number": practice.CONTACT[1]}


@pytest.fixture(scope="module")
def card() -> tuple[UUID, bytes]:
    with connect() as db:
        version, *_ = ready(db)
    with scoped(uuid4()) as tx:
        found = read_card(tx, version)
        assert found is not None
    return version, found.reviewed_hash


@pytest.fixture(scope="module")
def login() -> Iterator[str]:
    with t3_support.service_login() as conninfo:
        yield conninfo


class Live:
    """The app as a test build joins it, with one parent signed up."""

    def __init__(self, api: TestClient, talk: Any, recorded: practice.Recorded) -> None:
        self.api, self.talk, self.recorded = api, talk, recorded
        self.parent = t3_support.Parent(api)
        assert self.parent.create().status_code == 201
        assert self.parent.accept().status_code == 200
        assert self.parent.choose(True).status_code == 200
        self.child = uuid4()
        child = {
            "id": str(self.child),
            "alias": "Bee",
            "birth_year": datetime.now(UTC).year - 8,
            "birth_month": 1,
        }
        assert self.parent.call("POST", "/api/children", child).status_code == 201
        family = t3_support.family_of(self.parent.subject)
        assert family is not None
        self.family = family

    def send(self, text: str, **more: Any) -> tuple[int, dict[str, Any], dict[str, Any]]:
        body = {"client_message_id": str(uuid4()), "text": text, **more}
        return (*self.again(body), body)

    def again(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        response = self.parent.call("POST", "/api/messages", body)
        self.finish()
        return response.status_code, response.json()

    def finish(self) -> None:
        """Everything that goes on after a response."""

        async def all_of_it() -> None:
            await self.talk.port.front.writes.drain()
            await turn.drain()

        assert self.api.portal is not None
        self.api.portal.call(all_of_it)

    def read(self) -> tuple[int, dict[str, Any]]:
        response = self.parent.call("GET", "/api/conversation")
        self.finish()
        body = response.json()
        if response.status_code == 200:
            fits("Conversation", body)
        return response.status_code, body

    def count(self, table: str) -> int:
        with scoped(self.family) as tx:
            row = tx.execute(f"SELECT count(*) FROM family.{table}").fetchone()  # noqa: S608
        return int(row[0])


@contextmanager
def live(login: str, folder: Path, card: tuple[UUID, bytes]) -> Iterator[Live]:
    base = Services.from_settings(
        t3_support.settings(),
        fetch_keys=t3_support.Keys().fetch,
        database=t3_support.database(login),
    )
    recorded = practice.Recorded()
    talk = practice.wiring(base, card=card, queue=folder, recorded=recorded)
    services = Services(base.settings, base.verifier, base.database, base.wording, talk=talk)
    with TestClient(create_app(services)) as api:
        yield Live(api, talk, recorded)


def types(body: dict[str, Any]) -> list[str]:
    return [block["type"] for block in body["blocks"]]


def texts(body: dict[str, Any]) -> list[str]:
    return [block["text"] for block in body["blocks"]]


def test_F02_AC13_a_parent_types_a_problem_and_gets_one_safe_answer(
    tmp_path: Path, login: str, card: tuple[UUID, bytes]
) -> None:
    with live(login, tmp_path, card) as app:
        status, body, sent = app.send("PLACEHOLDER He screams at bedtime")
        assert status == 200, body
        fits("RoutineReply", body)
        assert body["kind"] == "guidance" and types(body) == ["action", "disclosure"]
        assert body["child_id"] == str(app.child)
        assert [c["version_id"] for c in body["cards"]] == [str(card[0])]

        # Sent twice: the same answer, and nothing new.
        assert app.again(sent)[1]["reply_id"] == body["reply_id"]
        assert (app.count("message"), app.count("reply")) == (1, 1)

        status, conversation = app.read()
        (shown,) = conversation["turns"]
        assert shown["state"] == "answered" and shown["delivered_at"] is not None
        for same in ("reply_id", "blocks", "cards", "child_id", "label"):
            assert shown["reply"][same] == body[same], same


def test_a_message_the_rules_catch_gets_help_that_is_still_there_after_a_reload(
    tmp_path: Path, login: str, card: tuple[UUID, bytes]
) -> None:
    with live(login, tmp_path, card) as app:
        status, body, sent = app.send(f"PLACEHOLDER {practice.RULE_WORD}")
        assert status == 200, body
        fits("SafetyReply", body)
        assert texts(body) == [practice.HELP_TEXT] and body["contacts"] == [CONTACT]
        assert body["save_status"] == "unconfirmed" and len(app.recorded.persisted) == 1

        status, conversation = app.read()
        (shown,) = conversation["turns"]
        assert shown["state"] == "answered" and shown["text"] == sent["text"]
        assert texts(shown["reply"]) == [practice.HELP_TEXT]
        assert shown["reply"]["contacts"] == [CONTACT]
        assert shown["reply"]["conversation_id"] == body["conversation_id"]

        # Sent again: help again, and still one message and one reply.
        assert app.again(sent)[1]["kind"] == "safety"
        assert (app.count("message"), app.count("reply")) == (1, 1)


def test_a_concern_the_model_finds_is_help_then_the_saved_help_again(
    tmp_path: Path, login: str, card: tuple[UUID, bytes]
) -> None:
    with live(login, tmp_path, card) as app:
        status, body, sent = app.send(f"PLACEHOLDER {practice.WORRY_WORD}")
        assert status == 200 and body["kind"] == "safety", body
        recorded = len(app.recorded.persisted)
        assert recorded == 1

        status, again = app.again(sent)
        assert status == 200 and texts(again) == texts(body), again
        assert again["save_status"] == "saved" and again["contacts"] == [CONTACT]
        assert len(app.recorded.persisted) == recorded
        assert app.read()[1]["turns"][0]["reply"]["kind"] == "safety"

        # Until safety records what it holds, nothing after a concern is advice.
        status, later, _ = app.send("PLACEHOLDER another", conversation_id=body["conversation_id"])
        assert status == 200 and texts(later) == [practice.CONTEXT_TEXT], later


def test_with_saving_off_talk_stops_and_help_is_given_but_not_kept(
    tmp_path: Path, login: str, card: tuple[UUID, bytes]
) -> None:
    with live(login, tmp_path, card) as app:
        assert app.parent.choose(False, version=1).status_code == 200
        status, body, _ = app.send("PLACEHOLDER words")
        assert (status, body["reason"]) == (403, "storage_off")
        assert app.read()[0] == 403
        status, body, _ = app.send(f"PLACEHOLDER {practice.RULE_WORD}")
        assert status == 200 and body["kind"] == "safety"
        assert (app.count("message"), app.count("reply")) == (0, 0)


def test_help_is_never_saved_into_a_conversation_that_is_not_the_familys(
    tmp_path: Path, login: str, card: tuple[UUID, bytes]
) -> None:
    with live(login, tmp_path, card) as app:
        status, body, _ = app.send(
            f"PLACEHOLDER {practice.RULE_WORD}", conversation_id=str(uuid4())
        )
        assert status == 200 and body["kind"] == "safety"
        assert (app.count("message"), app.count("reply")) == (0, 0)
