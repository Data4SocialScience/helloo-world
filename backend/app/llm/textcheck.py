"""Helpers for quoted spans and for packing parent text as data."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping

_ZWNJ = "\u200c"
_ZWJ = "\u200d"
# Characters that could look like the end of a data block, and surrogates,
# which cannot be encoded. They only ever occur inside JSON strings.
_ESCAPE = re.compile("[<>&`\u0085\u2028\u2029\ud800-\udfff]")


def _is_word(char: str) -> bool:
    return char in (_ZWNJ, _ZWJ) or unicodedata.category(char)[0] in "LNM"


def _extends(char: str) -> bool:
    """True if `char` belongs to the character before it."""
    return (
        char == _ZWJ
        or unicodedata.category(char)[0] == "M"
        or "\U0001f3fb" <= char <= "\U0001f3ff"  # skin tone
        or "\U000e0020" <= char <= "\U000e007f"  # flag tags
    )


def _is_regional(char: str) -> bool:
    return "\U0001f1e6" <= char <= "\U0001f1ff"


def _cuts(text: str, at: int) -> bool:
    """True if the boundary before text[at] splits a word or a character."""
    if at == 0 or at == len(text):
        return False
    before, after = text[at - 1], text[at]
    if _extends(after) or before == _ZWJ or (_is_word(before) and _is_word(after)):
        return True
    if _is_regional(before) and _is_regional(after):  # flags are pairs
        start = at
        while start > 0 and _is_regional(text[start - 1]):
            start -= 1
        return (at - start) % 2 == 1
    return False


def span_in(span: str, text: str) -> bool:
    """True if `span` is quoted word for word from `text`: exact characters,
    cutting neither a word nor a multi-codepoint character."""
    if not span.strip():
        return False
    at = text.find(span)
    while at >= 0:
        if not _cuts(text, at) and not _cuts(text, at + len(span)):
            return True
        at = text.find(span, at + 1)
    return False


def pack_data(data: Mapping[str, object]) -> str:
    """The data block: one JSON object that no string inside it can close.

    Raises ValueError or TypeError, also out of `LLMClient.run`, for data that
    is not JSON (NaN, a set). That is a bug in the caller, not a model problem.
    """
    packed = json.dumps(dict(data), ensure_ascii=False, allow_nan=False)
    return _ESCAPE.sub(lambda match: f"\\u{ord(match.group()):04x}", packed)
