"""The contract's error answers (`components.schemas.Error`). Messages are
written for the parent and never hold a submitted value (SR-21)."""

from __future__ import annotations

from typing import Any, Literal

Code = Literal[
    "invalid_input",
    "not_signed_in",
    "not_allowed",
    "not_found",
    "conflict",
    "sign_in_unavailable",
    "storage_unavailable",
]

STATUS: dict[Code, int] = {
    "invalid_input": 400,
    "not_signed_in": 401,
    "not_allowed": 403,
    "not_found": 404,
    "conflict": 409,
    "sign_in_unavailable": 503,
    "storage_unavailable": 503,
}
RETRY_AFTER_S = 5

_MESSAGES: dict[str, str] = {
    "invalid_input": "Some of what was sent could not be used.",
    "not_signed_in": "Please sign in.",
    "session_expired": "Your sign-in has ended. Please sign in again.",
    "sign_in_method_not_allowed": "Please sign in with an email code or Google.",
    "use_email_code": "Please sign in with an email code.",
    "not_allowed": "This is not available yet.",
    "account_required": "Please finish creating your account.",
    "consent_required": "Please read and accept the terms of use of your information first.",
    "storage_off": "Saving is off.",
    "time_zone_unknown": "That time zone is not recognised.",
    "conflict": "This changed since you read it. Please look again.",
    "alias_invalid": "Use letters, numbers, spaces, hyphens or apostrophes for the nickname.",
    "alias_taken": "You already have a child with this nickname.",
    "age_out_of_range": "This version covers children aged 5 to 15.",
    "id_reused": "This could not be saved. Please try again.",
    "not_found": "That could not be found.",
    "text_changed": "The wording has changed. Please read it again.",
    "sign_in_unavailable": "Sign-in cannot be checked just now. Please try again shortly.",
    "storage_unavailable": "Your information cannot be reached just now. Please try again shortly.",
}


class ApiError(Exception):
    def __init__(
        self,
        code: Code,
        reason: str | None = None,
        fields: list[str] | None = None,
        *,
        current: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(reason or code)
        self.status = STATUS[code]
        message = _MESSAGES.get(reason or code, _MESSAGES[code])
        body: dict[str, Any] = {"code": code, "message": message}
        if reason is not None:
            body["reason"] = reason
        if fields:
            body["fields"] = [{"field": name, "message": message} for name in fields[:20]]
        if current is not None:  # ChildConflict: what is saved now
            body["current"] = current
        if self.status == 503:
            body["retry_after"] = RETRY_AFTER_S
        self.body = body
