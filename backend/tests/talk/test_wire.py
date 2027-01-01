"""T9: what a parent reads is the same when a saved answer is read again."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator.readers import read_from_filename

from app.guidance.checks import complete
from app.guidance.types import Block, Card
from app.records.replies import _READ, _STORED
from app.safety.front import Contact, Reply
from app.talk.ports import Admitted, Stored
from app.talk.ports import Block as ReplyBlock
from app.talk.release import Releasable, release_stored
from app.talk.turn import Answer, Concern, Failed, Help, Refused
from app.talk.wire import TYPES, Unsendable, released, respond
from tests.support import CONTRACT

TURN = uuid4()
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
CARD_KINDS = (
    "action",
    "caution",
    "explanation",
    "script",
    "rationale",
    "wording",
    "exclusion",
    "uncertainty",
    "disclosure",
)


def allowed() -> set[str]:
    """The block types the newest migration that names them accepts."""
    found: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.sql")):
        match = re.search(
            r"block_type (?:text NOT NULL CHECK \(block_type )?IN\s*\(([^)]*)\)",
            path.read_text(encoding="utf-8"),
        )
        if match:
            found = set(re.findall(r"'([a-z_]+)'", match[1]))
    return found


def test_the_test_covers_every_kind_a_card_may_hold() -> None:
    def card(kind: str) -> Card:
        blocks = tuple(
            Block("v", claim, used, "x")
            for claim, used in (("1", "action"), ("2", kind))
            if not (claim == "2" and kind == "action")
        )
        return Card("v", b"", 60, 100, None, True, False, (), blocks, (), 1)  # type: ignore[arg-type]

    tried = (*CARD_KINDS, "example", "notice", "safety", "question", "acknowledgement")
    accepted = {kind for kind in tried if complete(card(kind))}
    # An example may be on a card but never in a reply during the pilot.
    assert accepted == {*CARD_KINDS, "example"}


@pytest.mark.parametrize("kind", [*CARD_KINDS, "notice", "acknowledgement", "question", "safety"])
def test_every_part_can_be_saved_and_reads_the_same_after_reopening(kind: str) -> None:
    stored = _STORED[kind]
    assert stored in allowed()
    assert TYPES[_READ.get(stored, stored)] == TYPES[kind]


def test_a_part_that_could_not_be_shown_is_not_saved_either() -> None:
    assert "example" not in TYPES and "example" not in _STORED


def test_every_saved_part_has_a_name_for_the_screen() -> None:
    assert set(_STORED) == set(TYPES)


class Reviewed:
    urgent_help = "PLACEHOLDER_UNREVIEWED_URGENT"
    advice_unavailable = "PLACEHOLDER_UNREVIEWED_NOT_SHOWN"

    def message(self, code: str, reason: str | None) -> str:
        return f"PLACEHOLDER_UNREVIEWED {code} {reason or ''}".strip()


SPEC: dict[str, Any] = dict(read_from_filename(str(CONTRACT))[0])


def fits(schema: str, value: object) -> None:
    document = {"$ref": f"#/components/schemas/{schema}", "components": SPEC["components"]}
    Draft202012Validator(document, format_checker=FormatChecker()).validate(value)


def answer(**changes: Any) -> Releasable:
    values: dict[str, Any] = {
        "admitted": Admitted(TURN, (3, 2), object()),
        "label": "current",
        "notice": ReplyBlock("notice", "bundle", (), "PLACEHOLDER_UNREVIEWED"),
        "current": lambda admitted: True,
        "detected_since": lambda gated: False,
        **changes,
    }
    stored = Stored(
        TURN,
        uuid4(),
        uuid4(),
        "guidance",
        (ReplyBlock("rationale", "card", (str(uuid4()),), "PLACEHOLDER_UNREVIEWED"),),
        ((str(uuid4()), 1),),
        str(uuid4()),
        (3, 2),
        False,
    )
    made = release_stored(TURN, stored=stored, **values)
    assert isinstance(made, Releasable)
    return made


@pytest.mark.parametrize("label", ["current", "withdrawn", "no_longer_fits"])
def test_F02_AC24_a_released_answer_fits_the_contract(label: str) -> None:
    status, body = respond(Answer(answer(label=label)), Reviewed())
    assert status == 200
    fits("RoutineReply", body)
    assert body["withdrawn"] is (label == "withdrawn")
    assert body["gated_at"] == body["family_safety_mark"] == {"boot": "3", "epoch": "2"}


def test_only_the_release_point_makes_an_ordinary_answer() -> None:
    forged = SimpleNamespace(**{name: None for name in ("kind", "turn", "blocks", "cards")})
    with pytest.raises(Unsendable):
        released(forged)  # type: ignore[arg-type]
    assert respond(Answer(forged), Reviewed())[0] == 503  # type: ignore[arg-type]


def test_a_part_with_no_name_for_the_screen_is_not_sent_shortened() -> None:
    unnamed = answer()
    object.__setattr__(unnamed, "blocks", (ReplyBlock("example", "card", (), "x"),))
    status, body = respond(Answer(unnamed), Reviewed())
    assert status == 503 and body["code"] == "model_unavailable" and "blocks" not in body


@pytest.mark.parametrize(
    ("mark", "save_status", "contacts"),
    [
        ((1, 1), "unconfirmed", (Contact("PLACEHOLDER", "000"), Contact("PLACEHOLDER", ""))),
        ((0, 0), "not_requested", ()),
        (None, "unconfirmed", (Contact("PLACEHOLDER", "000"),)),
    ],
    ids=["family", "no_detection", "unknown_family"],
)
def test_F02_AC47_safetys_reply_fits_the_contract(
    mark: tuple[int, int] | None, save_status: Any, contacts: tuple[Contact, ...]
) -> None:
    reply = Reply(200, "PLACEHOLDER_UNREVIEWED", "safety", mark, contacts, save_status)
    status, body = respond(Help(reply), Reviewed())
    assert status == 200
    fits("SafetyReply", body)
    assert body["blocks"][0]["text"] == "PLACEHOLDER_UNREVIEWED"
    if mark is None:
        # A family that cannot be named: no contacts, and never "saved".
        assert "contacts" not in body and body["save_status"] == "failed"
    else:
        assert body["save_status"] == save_status


@pytest.mark.parametrize("reply", [None, object(), Reply(200, "", "safety")])
def test_help_that_cannot_be_shaped_is_still_urgent_help(reply: object) -> None:
    for outcome in (Help(reply), Concern()):
        status, body = respond(outcome, Reviewed())
        assert status == 200 and body["kind"] == "safety"
        assert body["blocks"][0]["text"] == Reviewed.urgent_help
        fits("SafetyReply", body)


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        (Refused(403, "not_allowed", "storage_off"), 403),
        (Refused(404, "not_found"), 404),
        (Refused(409, "in_progress", "other_message", 1), 409),
        (Refused(409, "id_reused"), 409),
        (Failed("model_unavailable"), 503),
        (Failed("model_unavailable", superseded=True), 503),
        (Failed("storage_unavailable"), 503),
    ],
)
def test_every_refusal_and_failure_carries_reviewed_words(
    outcome: Refused | Failed, status: int
) -> None:
    got, body = respond(outcome, Reviewed())
    assert got == status
    fits("MessageError", body)
    if isinstance(outcome, Failed):
        overtaken = "superseded_by_safety" if outcome.superseded else None
        assert body.get("reason") == overtaken
    else:
        assert body.get("reason") == outcome.reason
    assert body["message"].startswith("PLACEHOLDER_UNREVIEWED")


def test_saved_is_said_only_with_the_ids_of_what_is_saved() -> None:
    reply = Reply(200, "PLACEHOLDER_UNREVIEWED", "safety", (1, 1), (), "saved")
    status, body = respond(Help(reply), Reviewed())
    assert status == 200 and body["save_status"] == "unconfirmed"
    fits("SafetyReply", body)
    saved_as = (uuid4(), uuid4())
    body = respond(Help(reply, saved_as=saved_as), Reviewed())[1]
    assert body["save_status"] == "saved" and body["reply_id"] == str(saved_as[0])
    fits("SafetyReply", body)
