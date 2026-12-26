"""Helpers for quoted spans and for packing parent text as data."""

from __future__ import annotations

from collections.abc import Mapping


def span_in(span: str, text: str) -> bool:
    """True if `span` is quoted word for word from `text`: exact characters,
    cutting neither a word nor a multi-codepoint character."""
    raise NotImplementedError


def pack_data(data: Mapping[str, object]) -> str:
    """The data block: one JSON object that no string inside it can close."""
    raise NotImplementedError
