"""Shared request and cursor checks, after staff authentication."""

from datetime import date
from typing import Any
from uuid import UUID

from app.content_admin.wire import fingerprint
from app.errors import ApiError

type Obj = dict[str, Any]


def require(test: object) -> None:
    if not test:
        raise ApiError("invalid_input")


def identifier(value: object) -> UUID:
    if isinstance(value, str):
        try:
            key = UUID(value)
            if str(key) == value.lower():
                return key
        except ValueError:
            pass
    raise ApiError("invalid_input")


def calendar(value: object) -> date:
    if isinstance(value, str):
        try:
            day = date.fromisoformat(value)
            if day.isoformat() == value:
                return day
        except ValueError:
            pass
    raise ApiError("invalid_input")


def shape(data: object, required: str, optional: str = "") -> None:
    require(
        isinstance(data, dict)
        and set(required.split()) <= data.keys() <= set((required + " " + optional).split())
    )


def guard(data: Obj, vid: UUID | None = None) -> None:
    shape(data, "version_id state revision hash")
    key = identifier(data["version_id"])
    require(vid is None or vid == key)
    require(data["state"] in ("draft", "in_review", "approved", "published", "withdrawn"))
    require(type(data["revision"]) is int and data["revision"] > 0)
    h = data["hash"]
    require(isinstance(h, str) and len(h) == 64 and set(h) <= set("0123456789abcdef"))


def blocked(code: str, pointer: str = "") -> ApiError:
    error = ApiError("invalid_input")
    error.status = 422
    error.body = {"issues": [{"code": code, "pointer": pointer}]}
    return error


def page(query: Obj, namespace: str) -> tuple[int, UUID | None, str]:
    size = query.pop("limit", "20")
    require(size.isascii() and size.isdecimal() and len(size) <= 3 and 1 <= int(size) <= 100)
    cursor = query.pop("cursor", None)
    prefix = fingerprint([namespace, query]).hex() + "."
    if cursor is None:
        return int(size), None, prefix
    if not cursor.startswith(prefix) and namespace.startswith("uses/"):
        raise ApiError("conflict", "stale_version")
    require(cursor.startswith(prefix))
    return int(size), identifier(cursor[len(prefix) :]), prefix
