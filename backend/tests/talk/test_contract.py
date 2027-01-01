"""T9: the shapes of the two Talk operations. Invented values only."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator.readers import read_from_filename

from tests.support import CONTRACT

SPEC: dict[str, Any] = dict(read_from_filename(str(CONTRACT))[0])
MARK = {"boot": "1", "epoch": "1"}


def ok(schema: str, value: object) -> bool:
    document = {"$ref": f"#/components/schemas/{schema}", "components": SPEC["components"]}
    return Draft202012Validator(document, format_checker=FormatChecker()).is_valid(value)


def safety(**changes: object) -> dict[str, object]:
    return {
        "kind": "safety",
        "blocks": [{"type": "notice", "source": "locked", "text": "placeholder"}],
        "cards": [],
        "next_step": {"type": "none"},
        "save_status": "failed",
        **changes,
    }


def routine(**changes: object) -> dict[str, object]:
    return {
        "kind": "guidance",
        "reply_id": str(uuid4()),
        "conversation_id": str(uuid4()),
        "client_message_id": str(uuid4()),
        "child_id": str(uuid4()),
        "blocks": [
            {"type": "action", "source": "locked", "text": "x", "claim_ids": [str(uuid4())]}
        ],
        "cards": [{"version_id": str(uuid4()), "content_class": 1}],
        "next_step": {"type": "none"},
        "save_status": "saved",
        "label": "current",
        "withdrawn": False,
        "family_safety_mark": MARK,
        "gated_at": MARK,
        **changes,
    }


def without(value: dict[str, object], key: str) -> dict[str, object]:
    return {name: item for name, item in value.items() if name != key}


def test_F02_AC24_no_answer_can_carry_an_internal_finding() -> None:
    for internal in ("tier", "rule_ids", "intent", "confidence", "verification"):
        assert not ok("RoutineReply", routine(**{internal: "x"}))
        assert not ok("SafetyReply", safety(**{internal: "x"}))


def test_a_routine_answer_needs_its_gate_and_a_saved_record() -> None:
    assert ok("RoutineReply", routine())
    for required in ("gated_at", "family_safety_mark", "label", "reply_id"):
        assert not ok("RoutineReply", without(routine(), required))
    for status in ("failed", "not_requested", "unconfirmed"):
        assert not ok("RoutineReply", routine(save_status=status))
    assert not ok("RoutineReply", routine(kind="safety"))


def test_withdrawn_and_cardless_answers_cannot_pass_as_current_advice() -> None:
    assert not ok("RoutineReply", routine(withdrawn=True))
    assert ok("RoutineReply", routine(withdrawn=True, label="withdrawn"))
    for kind in ("fallback", "clarify", "acknowledge"):
        assert not ok("RoutineReply", routine(kind=kind))
        assert ok("RoutineReply", routine(kind=kind, cards=[]))


def test_help_for_an_unknown_family_carries_no_number_mark_or_record() -> None:
    assert ok("SafetyReply", safety())
    assert not ok("SafetyReply", safety(contacts=[{"name": "placeholder"}]))
    assert not ok("SafetyReply", safety(contacts=[{"name": "placeholder", "number": "000"}]))
    assert ok("SafetyReply", safety(contacts=[{"name": "placeholder"}], family_safety_mark=MARK))
    assert not ok("SafetyReply", safety(save_status="unconfirmed"))
    assert not ok("SafetyReply", safety(conversation_id=str(uuid4())))
    assert ok(
        "SafetyReply",
        safety(contacts=[{"name": "placeholder", "number": "000"}], family_safety_mark=MARK),
    )


def test_saved_is_claimed_only_with_its_records() -> None:
    assert not ok("SafetyReply", safety(save_status="saved", family_safety_mark=MARK))
    assert ok(
        "SafetyReply",
        safety(
            save_status="saved",
            family_safety_mark=MARK,
            reply_id=str(uuid4()),
            conversation_id=str(uuid4()),
        ),
    )


def test_a_message_is_1_to_4000_characters_of_any_script() -> None:
    message = {"client_message_id": str(uuid4()), "text": "م" * 4000}
    assert ok("MessageInput", message)
    assert not ok("MessageInput", message | {"text": "م" * 4001})
    assert not ok("MessageInput", message | {"text": ""})
    assert not ok("MessageInput", without(message, "text"))
    assert not ok("MessageInput", message | {"family_id": str(uuid4())})


@pytest.mark.parametrize("letter", ["a", "م", "😀", "\x01"])
def test_every_allowed_message_fits_the_largest_body(letter: str) -> None:
    cap = SPEC["paths"]["/api/messages"]["post"]["x-max-body-bytes"]
    message = {
        "client_message_id": str(uuid4()),
        "conversation_id": str(uuid4()),
        "child_id": str(uuid4()),
        "text": letter * 4000,
    }
    for escaped in (True, False):
        assert len(json.dumps(message, ensure_ascii=escaped).encode()) <= cap


def test_refusals_carry_only_their_own_reasons() -> None:
    def error(code: str, **more: object) -> dict[str, object]:
        return {"code": code, "message": "placeholder", **more}

    assert not ok("MessageError", error("in_progress"))
    assert ok("MessageError", error("in_progress", reason="same_message"))
    assert ok("MessageError", error("not_signed_in", reason="use_email_code"))
    assert ok("MessageError", error("not_allowed", reason="storage_off"))
    assert ok("MessageError", error("not_allowed"))
    assert ok("MessageError", error("storage_unavailable", reason="superseded_by_safety"))
    assert not ok("MessageError", error("rate_limited", reason="other_message"))
    assert not ok("MessageError", error("not_allowed", reason="superseded"))


def test_talk_operations_need_sign_in_and_are_never_cached() -> None:
    for path, method in (("/api/messages", "post"), ("/api/conversation", "get")):
        operation = SPEC["paths"][path][method]
        assert operation["security"] == [{"bearerAuth": []}]
        assert operation["responses"]["200"]["headers"]["Cache-Control"]["schema"]["const"] == (
            "private, no-store"
        )


def test_a_family_with_no_concern_has_the_zero_mark_and_no_other_boot_zero() -> None:
    assert ok("SafetyMark", {"boot": "0", "epoch": "0"})
    assert ok("SafetyMark", {"boot": "2", "epoch": "1"})
    assert not ok("SafetyMark", {"boot": "2", "epoch": "0"})
    assert not ok("SafetyMark", {"boot": "0", "epoch": "1"})
    assert not ok("SafetyMark", {"boot": "01", "epoch": "0"})


def test_no_option_is_offered_until_a_tap_can_be_sent() -> None:
    question = {
        "type": "question",
        "prompt_id": str(uuid4()),
        "question_version": str(uuid4()),
        "text": "placeholder",
        "options": [],
    }
    option = {"option_code": "yes", "label": "placeholder"}
    assert ok("SafetyStep", question | {"allow_skip": False})
    assert not ok("SafetyStep", question | {"allow_skip": False, "options": [option]})
    assert ok("ReplyStep", question | {"purpose": "fact"})
    assert not ok("ReplyStep", question | {"purpose": "fact", "options": [option]})
