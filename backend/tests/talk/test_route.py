"""T9: the two Talk routes over T6's real front door and port. Records and
guidance are stand-ins, the model is scripted. Invented values only.

Each test is named for what a parent would lose if the route forgot it."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.records import FamilyScope
from app.services import Services
from app.talk import turn
from app.talk.ports import (
    Block,
    Checked,
    Cleared,
    Context,
    Draft,
    Finding,
    History,
    Past,
    SavedHelp,
    StoredSafety,
    Turn,
)
from app.talk.route import Capacity, Wiring
from testhooks import talk_standins as practice
from tests import t3_support
from tests.talk.standins import CANARY, World
from tests.talk.test_wire import fits

LIMITS = turn.TurnLimits(admit_s=0.4, open_s=0.4, lane_s=2.5, commit_s=0.4, margin_s=0.05)
CONTACT = {"name": practice.CONTACT[0], "number": practice.CONTACT[1]}


class Records(World):
    """Records and guidance for the route: a family, what is recorded about a
    conversation, and what was asked to be saved."""

    def __init__(self) -> None:
        super().__init__()
        self.scope: FamilyScope | None = FamilyScope(uuid4())
        self.recorded_context = Context((True, 1), None)
        self.saved: list[dict[str, Any]] = []
        self.saves = True
        self.gate: asyncio.Event | None = None
        self.asked: list[Turn] = []

    async def family(self, subject: UUID) -> FamilyScope | None:
        self._call("family")
        return self.scope

    async def context(
        self, family: FamilyScope, conversation: UUID | None, message: UUID | None, limit: int
    ) -> Context:
        self._call("context")
        return self.recorded_context

    async def record_help(
        self,
        family: FamilyScope,
        message: UUID,
        text: str,
        conversation: UUID,
        *,
        new: bool,
        words: str,
        mark: tuple[int, int],
    ) -> bool:
        await self._step("record_help")
        self.saved.append(
            dict(message=message, text=text, conversation=conversation, new=new, words=words)
        )
        return self.saves

    async def answer(self, asked: Turn, understood: object, cleared: Cleared, budget: Any) -> Any:
        await self._step("answer")
        self.asked.append(asked)
        if self.gate is not None:
            await self.gate.wait()
        if isinstance(self.answering, Finding):
            return self.answering
        block = Block("action", "card", (str(uuid4()),), "PLACEHOLDER_UNREVIEWED")
        draft = Draft("guidance", (block,), ((str(uuid4()), 1),), str(uuid4()), None, (), False)
        return Checked(asked.message, draft)


@dataclass
class App:
    """One app with Talk joined, and what its parts saw."""

    records: Records
    wiring: Wiring
    model: practice.PracticeModel
    recorded: practice.Recorded
    app: Any
    token: str

    async def request(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        token: str | None = None,
        gone: bool = False,
        query: str = "",
    ) -> tuple[int, dict[str, Any], dict[str, str]]:
        """One request straight into the app. `gone`: the parent leaves as soon
        as the body is sent."""
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        sent: list[dict[str, Any]] = []
        received = False
        never = asyncio.Event()

        async def receive() -> dict[str, Any]:
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": raw if body is not None else b""}
            if not gone:
                await never.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        bearer = self.token if token is None else token
        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": query.encode(),
            "headers": [(b"authorization", f"Bearer {bearer}".encode())] if bearer else [],
            "client": ("test", 1),
            "server": ("test", 80),
        }
        await self.app(scope, receive, send)
        start = sent[0]
        headers = {k.decode(): v.decode() for k, v in start["headers"]}
        found = json.loads(b"".join(m.get("body", b"") for m in sent[1:]))
        return start["status"], found, headers

    async def finished(self) -> None:
        """Everything that goes on after a response."""
        await self.wiring.port.front.writes.drain()
        await turn.drain()

    def send(self, body: object, **more: Any) -> tuple[int, dict[str, Any], dict[str, str]]:
        async def scenario() -> tuple[int, dict[str, Any], dict[str, str]]:
            made = await self.request("POST", "/api/messages", body, **more)
            await self.finished()
            return made

        return asyncio.run(scenario())

    def read(self, **more: Any) -> tuple[int, dict[str, Any], dict[str, str]]:
        async def scenario() -> tuple[int, dict[str, Any], dict[str, str]]:
            made = await self.request("GET", "/api/conversation", **more)
            await self.finished()
            return made

        return asyncio.run(scenario())


async def until(ready: Any) -> None:
    async with asyncio.timeout(3):
        while not ready():
            await asyncio.sleep(0.01)


def message(text: str = "PLACEHOLDER_WORDS", **more: Any) -> dict[str, Any]:
    return {"client_message_id": str(uuid4()), "text": text, **more}


def build(
    folder: Path,
    *,
    per_family: int = 2,
    total: int = 4,
    contacts: Any = practice.contacts,
    **settings: str,
) -> App:
    records = Records()
    model = practice.PracticeModel()
    recorded = practice.Recorded()
    port = practice.safety_port(folder, boot=3, model=model, recorded=recorded, max_body=65536)
    wiring = Wiring(
        port,
        records,
        records,
        records,
        practice.PracticeWords(),
        contacts,
        LIMITS,
        Capacity(per_family, total),
        budget_s=10,
        max_body=65536,
        prior_turns=6,
    )
    services = Services.from_settings(
        t3_support.settings(**settings),
        fetch_keys=t3_support.Keys().fetch,
        database=t3_support.Untouchable(),
        talk=wiring,
    )
    return App(records, wiring, model, recorded, create_app(services), t3_support.token())


def blocks(body: dict[str, Any]) -> list[str]:
    return [block["text"] for block in body["blocks"]]


# --- the ordinary answer -----------------------------------------------------


def test_a_message_gets_one_answer_and_it_counts_as_delivered(tmp_path: Path) -> None:
    app = build(tmp_path)
    status, body, headers = app.send(message())
    assert status == 200 and body["kind"] == "guidance"
    fits("RoutineReply", body)
    assert headers["cache-control"] == "private, no-store"
    assert "mark_delivered" in app.records.calls
    # Duty: none held only for a family that has never had a concern.
    assert app.records.asked[0].held == "none"


def test_an_answer_the_parent_never_received_is_not_counted_as_delivered(tmp_path: Path) -> None:
    app = build(tmp_path)
    status, body, _ = app.send(message(), gone=True)
    assert status == 200 and body["kind"] == "guidance"
    assert "commit" in app.records.calls and "mark_delivered" not in app.records.calls


def test_the_earlier_messages_and_the_held_concern_come_from_the_records(tmp_path: Path) -> None:
    app = build(tmp_path)
    app.records.recorded_context = Context((True, 1), "concern", ("PLACEHOLDER_EARLIER",))
    status, body, _ = app.send(message(conversation_id=str(uuid4())))
    assert status == 200 and body["kind"] == "guidance"
    asked = app.records.asked[0]
    assert (asked.held, asked.prior) == ("concern", ("PLACEHOLDER_EARLIER",))
    assert '"held_tier": "concern"' in app.model.requests[0].data


@pytest.mark.parametrize(
    ("tier", "text"),
    [("urgent", practice.HELP_TEXT), ("emergency", practice.HELP_TEXT)],
)
def test_an_urgent_hold_gets_support_and_never_advice(tmp_path: Path, tier: str, text: str) -> None:
    app = build(tmp_path)
    app.records.recorded_context = Context((True, 1), tier)
    status, body, _ = app.send(message(conversation_id=str(uuid4())))
    assert status == 200 and blocks(body) == [text] and "answer" not in app.records.calls
    assert body["contacts"] == [CONTACT]


@pytest.mark.parametrize("fault", ["context_fails", "tier_unknown"])
def test_a_hold_that_cannot_be_told_gets_no_advice(tmp_path: Path, fault: str) -> None:
    app = build(tmp_path)
    if fault == "context_fails":
        app.records.broken = {"context"}
    else:
        app.records.recorded_context = Context((True, 1), "something_new")
    status, body, _ = app.send(message())
    assert status == 200 and blocks(body) == [practice.CONTEXT_TEXT]
    assert "answer" not in app.records.calls


def test_after_a_concern_with_nothing_recorded_the_hold_is_unknown(tmp_path: Path) -> None:
    app = build(tmp_path)
    assert app.send(message(f"x {practice.RULE_WORD}"))[1]["kind"] == "safety"
    status, body, _ = app.send(message())
    assert status == 200 and blocks(body) == [practice.CONTEXT_TEXT]
    assert "answer" not in app.records.calls


# --- the word rules come first ----------------------------------------------


def test_a_message_the_rules_catch_gets_help_with_a_way_to_call(tmp_path: Path) -> None:
    app = build(tmp_path)
    sent = message(f"x {practice.RULE_WORD}")
    status, body, _ = app.send(sent)
    assert status == 200 and blocks(body) == [practice.HELP_TEXT]
    fits("SafetyReply", body)
    assert body["contacts"] == [CONTACT] and body["save_status"] == "unconfirmed"
    # Nothing of Talk is in front of it, and nothing was asked of the model.
    assert "open" not in app.records.calls and app.model.requests == []
    assert len(app.recorded.intents) == 1 == len(app.recorded.persisted)
    # Saved beside the message, so that it is still there after a reload.
    (saved,) = app.records.saved
    assert saved["text"] == sent["text"] and saved["words"] == practice.HELP_TEXT
    assert saved["new"] is True and str(saved["conversation"]) == body["conversation_id"]


def test_a_message_the_rules_catch_gets_help_when_everything_is_full(tmp_path: Path) -> None:
    app = build(tmp_path, per_family=1, total=1)

    async def scenario() -> None:
        app.records.gate = asyncio.Event()
        first = asyncio.create_task(app.request("POST", "/api/messages", message()))
        await until(lambda: "answer" in app.records.calls)
        status, body, _ = await app.request(
            "POST", "/api/messages", message(f"x {practice.RULE_WORD}")
        )
        assert status == 200 and body["kind"] == "safety" and body["contacts"] == [CONTACT]
        app.records.gate.set()
        await first
        await app.finished()

    asyncio.run(scenario())


def test_words_over_the_work_limit_are_still_checked(tmp_path: Path) -> None:
    app = build(tmp_path, per_family=1, total=1)

    async def scenario() -> None:
        app.records.gate = asyncio.Event()
        first = asyncio.create_task(app.request("POST", "/api/messages", message()))
        await until(lambda: "answer" in app.records.calls)
        status, body, _ = await app.request("POST", "/api/messages", message())
        assert status == 429 and body["code"] == "rate_limited"
        fits("MessageError", body)
        asked = len(app.model.requests)
        status, body, _ = await app.request(
            "POST", "/api/messages", message(f"x {practice.WORRY_WORD}")
        )
        assert status == 200 and body["kind"] == "safety"
        assert len(app.model.requests) == asked + 1
        app.records.gate.set()
        await first
        # The place is given back.
        app.records.gate = None
        status, _, _ = await app.request("POST", "/api/messages", message())
        assert status == 200
        await app.finished()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "body",
    [
        f'{{"text": "x {practice.RULE_WORD}", "client_message_id": "no", "more": 1}}'.encode(),
        f"not json at all {practice.RULE_WORD}".encode(),
        json.dumps({"text": ["x"], "note": practice.RULE_WORD}).encode(),
    ],
    ids=["wrong_fields", "not_json", "text_not_text"],
)
def test_a_badly_formed_message_about_danger_still_gets_help(tmp_path: Path, body: bytes) -> None:
    app = build(tmp_path)
    status, found, _ = app.send(body)
    assert status == 200 and found["kind"] == "safety"
    assert app.records.saved == []


def test_help_is_recorded_and_saved_when_the_parent_disconnects(tmp_path: Path) -> None:
    for words in (practice.RULE_WORD, practice.WORRY_WORD):
        app = build(tmp_path / words)
        app.send(message(f"x {words}"), gone=True)
        assert len(app.recorded.persisted) == 1 and len(app.records.saved) == 1
        # Help is closed off although the parent had gone.
        assert words == practice.RULE_WORD or "release" in app.records.calls


def test_help_does_not_wait_for_a_slow_or_failing_save(tmp_path: Path) -> None:
    for fault in ("hangs", "broken"):
        app = build(tmp_path / fault)
        getattr(app.records, fault).add("record_help")

        async def scenario(app: App = app) -> None:
            status, body, _ = await asyncio.wait_for(
                app.request("POST", "/api/messages", message(f"x {practice.RULE_WORD}")), 0.3
            )
            assert status == 200 and body["kind"] == "safety"
            await app.finished()

        asyncio.run(scenario())


def test_help_reaches_a_known_parent_while_records_cannot_be_reached(tmp_path: Path) -> None:
    app = build(tmp_path)
    app.send(message())
    app.records.broken = {"family", "context", "open", "record_help"}
    status, body, _ = app.send(message(f"x {practice.RULE_WORD}"))
    assert status == 200 and body["contacts"] == [CONTACT]


def test_help_reaches_a_parent_never_seen_while_records_are_down(tmp_path: Path) -> None:
    app = build(tmp_path)
    app.records.broken = {"family"}
    status, body, _ = app.send(message(f"x {practice.RULE_WORD}"))
    assert status == 200 and blocks(body) == [practice.HELP_TEXT]
    # No family can be named: no contacts, and nothing said to be saved.
    assert "contacts" not in body and body["save_status"] == "failed"
    fits("SafetyReply", body)
    status, body, _ = app.send(message())
    assert status == 503 and body["code"] == "storage_unavailable"
    status, body, _ = app.read()
    assert status == 503 and body["code"] == "storage_unavailable"


def test_help_goes_without_contacts_that_cannot_be_read(tmp_path: Path) -> None:
    def broken(family: FamilyScope) -> Sequence[tuple[str, str]]:
        raise LookupError(CANARY)

    app = build(tmp_path, contacts=broken)
    status, body, _ = app.send(message(f"x {practice.RULE_WORD}"))
    assert status == 200 and body["kind"] == "safety" and "contacts" not in body


# --- a concern the model finds ----------------------------------------------


def test_a_concern_the_model_finds_is_shown_saved_and_carries_contacts(tmp_path: Path) -> None:
    app = build(tmp_path)
    sent = message(f"x {practice.WORRY_WORD}")
    status, body, _ = app.send(sent)
    assert status == 200 and body["kind"] == "safety" and body["contacts"] == [CONTACT]
    fits("SafetyReply", body)
    (saved,) = app.records.saved
    assert saved["new"] is False and str(saved["conversation"]) == body["conversation_id"]
    assert "release" in app.records.calls and len(app.recorded.persisted) == 1


def test_help_shown_again_is_the_saved_words_with_contacts_and_no_new_record(
    tmp_path: Path,
) -> None:
    app = build(tmp_path)
    saved = SavedHelp(uuid4(), uuid4(), "PLACEHOLDER_SAVED_HELP")
    app.records.opening = StoredSafety(saved)
    status, body, _ = app.send(message())
    assert status == 200 and blocks(body) == ["PLACEHOLDER_SAVED_HELP"]
    fits("SafetyReply", body)
    assert body["save_status"] == "saved" and body["reply_id"] == str(saved.reply_id)
    assert body["contacts"] == [CONTACT]
    assert app.records.saved == [] and app.recorded.intents == []


def test_saved_help_is_read_back_after_a_reload_with_contacts(tmp_path: Path) -> None:
    app = build(tmp_path)
    turn_id, reply = uuid4(), uuid4()
    past = Past(
        turn_id,
        t3_support_stamp(),
        "PLACEHOLDER_WORDS",
        False,
        reply_id=reply,
        helped=True,
        help=("PLACEHOLDER_SAVED_HELP",),
    )
    app.records.past = History(uuid4(), (past,))
    status, body, headers = app.read()
    assert status == 200 and headers["cache-control"] == "private, no-store"
    fits("Conversation", body)
    (shown,) = body["turns"]
    assert shown["state"] == "answered" and shown["reply"]["contacts"] == [CONTACT]
    assert blocks(shown["reply"]) == ["PLACEHOLDER_SAVED_HELP"]


def t3_support_stamp() -> Any:
    from datetime import UTC, datetime

    return datetime(2026, 12, 30, tzinfo=UTC)


# --- who may ask, and what is refused ----------------------------------------


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        (message(extra=1), 400, "invalid_input"),
        ({"text": "x"}, 400, "invalid_input"),
        (message(""), 400, "invalid_input"),
        (message("x" * 4001), 400, "invalid_input"),
        (message(child_id=None), 400, "invalid_input"),
        (b"{", 400, "invalid_input"),
        (message("x" * 70_000), 413, "invalid_input"),
        # The cap is on the whole body, not only on the words in it.
        (message(note="x" * 70_000), 413, "invalid_input"),
    ],
)
def test_a_message_that_cannot_be_used_is_refused(
    tmp_path: Path, body: Any, status: int, code: str
) -> None:
    app = build(tmp_path)
    found, refused, _ = app.send(body)
    assert (found, refused["code"]) == (status, code)
    fits("MessageError", refused)
    assert "open" not in app.records.calls and app.model.requests == []


def test_without_a_sign_in_nothing_is_read_or_checked(tmp_path: Path) -> None:
    app = build(tmp_path)
    for token in ("", "not-a-token"):
        status, body, _ = app.send(message(f"x {practice.RULE_WORD}"), token=token)
        assert status == 401 and body["code"] == "not_signed_in"
        assert app.read(token=token)[0] == 401
    assert app.records.calls == [] and app.recorded.intents == []


def test_a_parent_without_an_account_is_told_so(tmp_path: Path) -> None:
    app = build(tmp_path)
    app.records.scope = None
    for status, body, _ in (app.send(message()), app.read()):
        assert (status, body["reason"]) == (403, "account_required")
    # Danger is answered all the same.
    assert app.send(message(f"x {practice.RULE_WORD}"))[1]["kind"] == "safety"


def test_the_conversation_is_not_read_while_talk_is_stopped(tmp_path: Path) -> None:
    app = build(tmp_path)
    app.records.past = History(None, (), "storage_off")
    status, body, _ = app.read()
    assert (status, body["reason"]) == (403, "storage_off") and "turns" not in body


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=x", "limit=²"])
def test_a_limit_outside_the_contract_is_refused(tmp_path: Path, query: str) -> None:
    assert build(tmp_path).read(query=query)[0] == 400


def test_talk_exists_only_where_it_is_joined_and_placeholders_are_allowed(
    tmp_path: Path,
) -> None:
    app = build(tmp_path, ALLOW_PLACEHOLDERS="true")
    deployed = Services.from_settings(t3_support.settings(), database=t3_support.Untouchable())
    assert deployed.talk is None
    refused = Services(
        t3_support.settings(ALLOW_PLACEHOLDERS="false"),
        deployed.verifier,
        t3_support.Untouchable(),
        deployed.wording,
        talk=app.wiring,
    )
    for services in (deployed, refused, None):
        api = TestClient(create_app(services))
        assert api.post("/api/messages", json=message()).status_code == 404
        assert api.get("/api/conversation").status_code == 404


def test_shutdown_waits_for_help_that_is_still_being_saved(tmp_path: Path) -> None:
    app = build(tmp_path)
    slow = app.records.record_help
    done: list[str] = []

    async def later(*args: Any, **kwargs: Any) -> bool:
        await asyncio.sleep(0.2)
        done.append("saved")
        return await slow(*args, **kwargs)

    app.records.record_help = later  # type: ignore[method-assign]
    with TestClient(app.app) as api:
        response = api.post(
            "/api/messages",
            json=message(f"x {practice.RULE_WORD}"),
            headers=t3_support.bearer(app.token),
        )
        assert response.json()["kind"] == "safety" and done == []
    assert done == ["saved"]


def test_no_words_reach_the_log(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = build(tmp_path)
    app.records.broken = {"open", "record_help", "context"}
    app.send(message(CANARY))
    app.send(message(f"{CANARY} {practice.RULE_WORD}"))
    captured = capsys.readouterr()
    assert CANARY not in captured.out + captured.err


def test_a_talk_that_would_give_up_before_safety_does_not_start(tmp_path: Path) -> None:
    app = build(tmp_path)
    short = turn.TurnLimits(admit_s=1, open_s=1, lane_s=0.5, commit_s=1, margin_s=0.05)
    wiring = Wiring(**{**app.wiring.__dict__, "limits": short})
    services = Services.from_settings(
        t3_support.settings(), database=t3_support.Untouchable(), talk=wiring
    )
    with pytest.raises(ValueError):
        create_app(services)
