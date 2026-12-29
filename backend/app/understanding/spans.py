"""Script-aware verbatim span location and negation-clipping checks."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from app.understanding.types import SpanRange

MatchKind = Literal[
    "exact",
    "nfc_normalized",
    "not_found",
    "empty",
    "cuts_cluster_or_word",
]

_ZWNJ = "\u200c"
_ZWJ = "\u200d"

_CLAUSE_SPLIT = frozenset(".!?,;:\u06d4\u060c\u061b\n")
_WORD_RE = re.compile(r"[^\s.!?,;:\u06d4\u060c\u061b\"'()\[\]]+")

_PRE_NEGATION_TOKENS = frozenset(
    {
        "no",
        "not",
        "never",
        "nobody",
        "nothing",
        "neither",
        "none",
        "nowhere",
        "without",
        "dont",
        "don't",
        "don\u2019t",
        "didnt",
        "didn't",
        "didn\u2019t",
        "wasnt",
        "wasn't",
        "wasn\u2019t",
        "isnt",
        "isn't",
        "isn\u2019t",
        "wont",
        "won't",
        "won\u2019t",
        "cant",
        "can't",
        "can\u2019t",
        "nahi",
        "nahin",
        "nai",
        "nhi",
        "nhn",
        "na",
        "mat",
        "bina",
        "baghair",
        "نہیں",
        "نہ",
        "مت",
        "بغیر",
    }
)

_POST_NEGATION_TOKENS = frozenset(
    {
        "nahi",
        "nahin",
        "nai",
        "nhi",
        "nhn",
        "na",
        "mat",
        "baghair",
        "نہیں",
        "نہ",
        "مت",
        "بغیر",
    }
)

_BARE_POLARITY_TOKENS = frozenset(
    {
        "no",
        "yes",
        "nope",
        "yeah",
        "nahi",
        "nahin",
        "nai",
        "nhi",
        "haan",
        "han",
        "ji",
        "نہیں",
        "نہ",
        "ہاں",
        "جی",
    }
)


@dataclass(frozen=True)
class SpanLocation:
    span: SpanRange | None
    match_kind: MatchKind


def _extends(char: str) -> bool:
    code = ord(char)
    return (
        char == _ZWJ
        or unicodedata.category(char)[0] == "M"
        or 0x1F3FB <= code <= 0x1F3FF
        or 0xE0020 <= code <= 0xE007F
        or 0xFE00 <= code <= 0xFE0F
        or 0xE0100 <= code <= 0xE01EF
    )


def _is_regional(char: str) -> bool:
    return "\U0001f1e6" <= char <= "\U0001f1ff"


def _script_group(char: str) -> str | None:
    if char == _ZWNJ:
        return "zwnj"
    code = ord(char)
    cat = unicodedata.category(char)
    if (
        0x0600 <= code <= 0x06FF
        or 0x0750 <= code <= 0x077F
        or 0x08A0 <= code <= 0x08FF
        or 0xFB50 <= code <= 0xFDFF
        or 0xFE70 <= code <= 0xFEFF
    ):
        if cat[0] in ("L", "M", "N"):
            return "arabic"
    if cat[0] == "N":
        return "digit"
    if cat[0] == "L":
        if "LATIN" in unicodedata.name(char, ""):
            return "latin"
        return "other_letter"
    return None


def _same_word_script(left: str, right: str) -> bool:
    gl = _script_group(left)
    gr = _script_group(right)
    if gl is None or gr is None:
        return False
    if gl == gr:
        return True
    return {gl, gr} == {"arabic", "zwnj"}


def _base_before(text: str, index: int) -> str:
    pos = index
    while pos > 0 and _extends(text[pos]) and text[pos] != _ZWJ:
        pos -= 1
    return text[pos]


def _cuts_boundary(text: str, at: int) -> bool:
    if at <= 0 or at >= len(text):
        return False
    before, after = text[at - 1], text[at]
    if _extends(after) or before == _ZWJ:
        return True
    if _same_word_script(_base_before(text, at - 1), after):
        return True
    if _is_regional(before) and _is_regional(after):
        start = at
        while start > 0 and _is_regional(text[start - 1]):
            start -= 1
        return (at - start) % 2 == 1
    return False


def _nfc_with_offsets(message: str) -> tuple[str, dict[int, int]]:
    """Normalize starter+mark clusters to NFC while mapping cluster boundaries
    back to original message indices."""
    nfc_parts: list[str] = []
    nfc_to_orig: dict[int, int] = {0: 0}
    nfc_len = 0
    idx = 0
    total = len(message)
    while idx < total:
        end = idx + 1
        while end < total and unicodedata.combining(message[end]) != 0:
            end += 1
        chunk = unicodedata.normalize("NFC", message[idx:end])
        nfc_parts.append(chunk)
        nfc_len += len(chunk)
        nfc_to_orig[nfc_len] = end
        idx = end
    return "".join(nfc_parts), nfc_to_orig


def locate_span(span: str, message: str) -> SpanLocation:
    if not span or not span.strip():
        return SpanLocation(None, "empty")

    saw_cut = False
    at = message.find(span)
    while at >= 0:
        end = at + len(span)
        if not _cuts_boundary(message, at) and not _cuts_boundary(message, end):
            return SpanLocation(SpanRange(at, end), "exact")
        saw_cut = True
        at = message.find(span, at + 1)

    nfc_span = unicodedata.normalize("NFC", span)
    nfc_msg, nfc_to_orig = _nfc_with_offsets(message)
    at = nfc_msg.find(nfc_span)
    while at >= 0:
        nfc_end = at + len(nfc_span)
        orig_start = nfc_to_orig.get(at)
        orig_end = nfc_to_orig.get(nfc_end)
        if orig_start is not None and orig_end is not None and orig_end > orig_start:
            if not _cuts_boundary(message, orig_start) and not _cuts_boundary(message, orig_end):
                return SpanLocation(SpanRange(orig_start, orig_end), "nfc_normalized")
            saw_cut = True
        at = nfc_msg.find(nfc_span, at + 1)

    return SpanLocation(None, "cuts_cluster_or_word" if saw_cut else "not_found")


def find_whole_word_alias(alias: str, message: str) -> bool:
    norm_alias = unicodedata.normalize("NFC", alias).strip().casefold()
    if not norm_alias:
        return False
    norm_msg = unicodedata.normalize("NFC", message).casefold()
    at = norm_msg.find(norm_alias)
    while at >= 0:
        end = at + len(norm_alias)
        if not _cuts_boundary(norm_msg, at) and not _cuts_boundary(norm_msg, end):
            return True
        at = norm_msg.find(norm_alias, at + 1)
    return False


def _tokens(text: str) -> list[str]:
    return [tok.casefold() for tok in _WORD_RE.findall(unicodedata.normalize("NFC", text))]


def _is_negation_word(token: str) -> bool:
    return token in _PRE_NEGATION_TOKENS or token.endswith(("n't", "n\u2019t"))


def has_clipped_negation(message: str, span: SpanRange) -> bool:
    quoted = message[span.start : span.end]
    quoted_tokens = _tokens(quoted)
    if any(_is_negation_word(tok) for tok in quoted_tokens):
        return False

    clause_start = span.start
    while clause_start > 0 and message[clause_start - 1] not in _CLAUSE_SPLIT:
        clause_start -= 1
    clause_end = span.end
    while clause_end < len(message) and message[clause_end] not in _CLAUSE_SPLIT:
        clause_end += 1

    before_tokens = _tokens(message[clause_start : span.start])[-4:]
    if any(_is_negation_word(tok) for tok in before_tokens):
        return True

    after_tokens = _tokens(message[span.end : clause_end])[:3]
    return any(tok in _POST_NEGATION_TOKENS for tok in after_tokens)


def is_unanchored_single_token(message: str, span: SpanRange) -> bool:
    msg_tokens = _tokens(message)
    if len(msg_tokens) < 3:
        return False
    span_tokens = _tokens(message[span.start : span.end])
    return len(span_tokens) == 1 and span_tokens[0] in _BARE_POLARITY_TOKENS
