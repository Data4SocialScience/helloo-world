"""One UTF-8 encoding for checked files, receipts and frozen fields."""

import json
from hashlib import sha256
from typing import Any

from fastapi import Request

from app.errors import ApiError


def canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf8")


def fingerprint(value: object) -> bytes:
    return sha256(canonical(value)).digest()


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate")
    return obj


def decode(text: str) -> Any:
    value = json.loads(text, object_pairs_hook=unique)
    canonical(value)  # Reject lone surrogates, overflow and nonfinite tokens at any depth.
    return value


async def body(request: Request, *, limit: int = 32 * 1024 * 1024) -> dict[str, Any]:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            error = ApiError("invalid_input")
            error.status = 413
            raise error
        data.extend(chunk)
    try:
        value = decode(data.decode("utf8"))
        if isinstance(value, dict):
            return value
    except (ValueError, RecursionError):
        pass
    raise ApiError("invalid_input")
