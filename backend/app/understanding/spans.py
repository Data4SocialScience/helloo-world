"""Script-aware verbatim span location, clause-bounded negation-clipping checks,
and hedge/question/wish/reported-speech detectors."""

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
    "case_folded",
]

_ZWNJ = "\u200c"
_ZWJ = "\u200d"

_CLAUSE_SPLIT = frozenset(".!?,;:\u061f\u06d4\u060c\u061b\n")
# An apostrophe inside a word belongs to it, so "didn't" stays one negation.
_LETTERS = r"[^\s.!?,;:\u061f\u06d4\u060c\u061b\"'()\[\]]+"
_WORD_RE = re.compile(rf"{_LETTERS}(?:'{_LETTERS})*")

_ENGLISH_PRE_NEGATIONS = frozenset(
    {
        "not",
        "never",
        "nobody",
        "nothing",
        "neither",
        "none",
        "nowhere",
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
    }
)

_URDU_PRE_NEGATIONS = frozenset(
    {
        "nahi",
        "nahin",
        "nai",
        "nhi",
        "nhn",
        "na",
        "mat",
        "bina",
        "baghair",
        "\u0646\u06c1\u06cc\u06ba",
        "\u0646\u06c1",
        "\u0645\u062a",
        "\u0628\u063a\u06cc\u0631",
    }
)

# Conversational tag "na" / idiom "نہ جانے" are excluded from post-negation;
# post-verbal Urdu/Roman-Urdu negation uses nahi/nahin/نہیں/مت/بغیر.
_POST_NEGATION_TOKENS = frozenset(
    {
        "nahi",
        "nahin",
        "nai",
        "nhi",
        "nhn",
        "mat",
        "baghair",
        "\u0646\u06c1\u06cc\u06ba",
        "\u0645\u062a",
        "\u0628\u063a\u06cc\u0631",
    }
)

_ALL_NEGATION_WORDS = _ENGLISH_PRE_NEGATIONS | _URDU_PRE_NEGATIONS | frozenset({"no", "without"})

_CLAUSE_CONJUNCTIONS = frozenset(
    {
        "and",
        "but",
        "yet",
        "so",
        "aur",
        "magar",
        "lekin",
        "phir",
        "\u0627\u0648\u0631",
        "\u0645\u06af\u0631",
        "\u0644\u06cc\u06a9\u0646",
        "\u067e\u06be\u0631",
    }
)

_SUBJECT_PRONOUNS = frozenset({"i", "he", "she", "they", "we"})

_LOCATIVE_POSTPOSITIONS = frozenset(
    {
        "par",
        "mein",
        "pe",
        "baad",
        "\u067e\u0631",
        "\u0645\u06cc\u06ba",
        "\u067e\u06c1",
        "\u0628\u0639\u062f",
    }
)

_COMPLEMENTIZERS = frozenset({"that", "ke", "keh", "ki", "\u06a9\u06c1"})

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
        "\u0646\u06c1\u06cc\u06ba",
        "\u0646\u06c1",
        "\u06c1\u0627\u06ba",
        "\u062c\u06cc",
    }
)

_HEDGE_WORDS = frozenset(
    {
        "maybe",
        "perhaps",
        "possibly",
        "unsure",
        "uncertain",
        "might",
        "probably",
        "whether",
        "shayad",
        "shayed",
        "\u0634\u0627\u06cc\u062f",
    }
)

_HEDGE_PHRASES = (
    "not sure",
    "no idea",
    "don't know",
    "don\u2019t know",
    "dont know",
    "do not know",
    "if anyone",
    "nahi pata",
    "nahin pata",
    "pata nahi",
    "pata nahin",
    "maloom nahi",
    "nahi maloom",
    "\u067e\u062a\u0627 \u0646\u06c1\u06cc\u06ba",
    "\u067e\u062a\u06c1 \u0646\u06c1\u06cc\u06ba",
    "\u0645\u0639\u0644\u0648\u0645 \u0646\u06c1\u06cc\u06ba",
    "ho sakta",
    "\u06c1\u0648 \u0633\u06a9\u062a\u0627",
)

_QUESTION_LEAD_WORDS = frozenset(
    {
        "was",
        "were",
        "did",
        "is",
        "are",
        "do",
        "does",
        "kya",
        "\u06a9\u06cc\u0627",
    }
)

_WISH_WORDS = frozenset(
    {
        "wish",
        "wished",
        "kash",
        "kaash",
        "\u06a9\u0627\u0634",
    }
)

_HEARSAY_WORDS = frozenset(
    {
        "said",
        "says",
        "told",
        "claims",
        "claimed",
        "kaha",
        "kehta",
        "kehti",
        "bola",
        "boli",
        "bataya",
        "\u06a9\u06c1\u0627",
        "\u06a9\u06c1\u062a\u0627",
        "\u06a9\u06c1\u062a\u06cc",
        "\u0628\u062a\u0627\u06cc\u0627",
        "\u0628\u0648\u0644\u0627",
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

    # Only capitals differ. Skipped where lowering would move the offsets.
    low_msg, low_span = message.lower(), span.lower()
    if len(low_msg) == len(message) and len(low_span) == len(span):
        at = low_msg.find(low_span)
        while at >= 0:
            end = at + len(span)
            if not _cuts_boundary(message, at) and not _cuts_boundary(message, end):
                return SpanLocation(SpanRange(at, end), "case_folded")
            saw_cut = True
            at = low_msg.find(low_span, at + 1)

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


def _is_any_negation(token: str) -> bool:
    return token in _ALL_NEGATION_WORDS or token.endswith(("n't", "n\u2019t"))


def _is_english_pre_negation(token: str) -> bool:
    return token in _ENGLISH_PRE_NEGATIONS or token.endswith(("n't", "n\u2019t"))


def has_negation_in_span(text: str) -> bool:
    return any(_is_any_negation(tok) for tok in _tokens(text))


def has_double_negation_in_span(text: str) -> bool:
    return sum(1 for tok in _tokens(text) if _is_any_negation(tok)) >= 2


def _clause_bounds(message: str, span: SpanRange) -> tuple[int, int]:
    clause_start = span.start
    while clause_start > 0 and message[clause_start - 1] not in _CLAUSE_SPLIT:
        clause_start -= 1
    clause_end = span.end
    while clause_end < len(message) and message[clause_end] not in _CLAUSE_SPLIT:
        clause_end += 1
    return clause_start, clause_end


def _trim_before_at_subclause(raw_before: list[str]) -> list[str]:
    trimmed = list(raw_before)
    for idx in range(len(trimmed) - 1, -1, -1):
        if trimmed[idx] in _CLAUSE_CONJUNCTIONS:
            trimmed = trimmed[idx + 1 :]
            break
    # Unmarked second English clause after a negated predicate ("He is not ok he got hurt"):
    for idx in range(1, len(trimmed)):
        if trimmed[idx] in _SUBJECT_PRONOUNS and any(
            _is_any_negation(t) for t in trimmed[: idx - 1]
        ):
            trimmed = trimmed[idx:]
            break
    return trimmed


def _trim_after_at_subclause(raw_after: list[str]) -> list[str]:
    for idx, tok in enumerate(raw_after):
        if tok in _CLAUSE_CONJUNCTIONS:
            return raw_after[:idx]
    return raw_after


def has_clipped_negation(message: str, span: SpanRange) -> bool:
    quoted = message[span.start : span.end]
    quoted_tokens = _tokens(quoted)
    clause_start, clause_end = _clause_bounds(message, span)

    before_all = _trim_before_at_subclause(_tokens(message[clause_start : span.start]))
    before_window = before_all[-4:]

    # 1. English pre-verbal negations within 4 preceding tokens of the sub-clause:
    if any(_is_english_pre_negation(tok) for tok in before_window):
        return True

    # 2. English determiner "no" within 2 preceding tokens ("no harm", "no visible hurt"),
    #    never across an earlier separate noun ("no nap today tantrum at home"):
    if "no" in before_window[-2:] or "without" in before_window[-2:]:
        return True

    # 3. Urdu / Roman Urdu pre-negation: governs either an embedded complementizer
    #    ("یہ سچ نہیں کہ [کسی کو چوٹ نہیں لگی]") or the immediately following verb/noun,
    #    excluding postpositional locatives after an already-negated verb ("sunta nahi [ghar par]"):
    if (
        len(before_window) >= 2
        and before_window[-2] in _URDU_PRE_NEGATIONS
        and before_window[-1] in _COMPLEMENTIZERS
    ):
        return True
    if before_window and before_window[-1] in _URDU_PRE_NEGATIONS:
        is_locative_adjunct_after_verb = len(before_all) >= 2 and any(
            tok in _LOCATIVE_POSTPOSITIONS for tok in quoted_tokens
        )
        if not is_locative_adjunct_after_verb:
            return True

    # 4. Post-verbal Urdu / Roman Urdu negation: if the span already closes with a
    #    locative postposition ("گھر پر", "ghar par"), negation only governs the
    #    locative when immediately following it ("گھر پر نہیں"), not across a
    #    separate direct object ("گھر پر کھانا نہیں کھایا").
    after_all = _trim_after_at_subclause(_tokens(message[span.end : clause_end]))
    if quoted_tokens and quoted_tokens[-1] in _LOCATIVE_POSTPOSITIONS:
        after_window = after_all[:1]
    else:
        after_window = after_all[:3]
    return any(tok in _POST_NEGATION_TOKENS for tok in after_window)


def has_question_or_hedge(message: str, span: SpanRange) -> bool:
    clause_start, clause_end = _clause_bounds(message, span)
    if clause_end < len(message) and message[clause_end] in ("?", "\u061f"):
        return True

    sub_before = _trim_before_at_subclause(_tokens(message[clause_start : span.start]))
    sub_span = _tokens(message[span.start : span.end])
    sub_after = _trim_after_at_subclause(_tokens(message[span.end : clause_end]))
    sub_tokens = sub_before + sub_span + sub_after
    if not sub_tokens:
        return False

    if sub_tokens[0] in _QUESTION_LEAD_WORDS:
        return True
    if any(tok in _HEDGE_WORDS for tok in sub_tokens):
        return True
    joined = " ".join(sub_tokens)
    return any(phrase in joined for phrase in _HEDGE_PHRASES)


def has_wish_or_hearsay(message: str, span: SpanRange) -> bool:
    clause_start, clause_end = _clause_bounds(message, span)
    sub_before = _trim_before_at_subclause(_tokens(message[clause_start : span.start]))
    sub_span = _tokens(message[span.start : span.end])
    sub_after = _trim_after_at_subclause(_tokens(message[span.end : clause_end]))
    sub_tokens = sub_before + sub_span + sub_after

    if any(tok in _WISH_WORDS for tok in sub_tokens):
        return True
    joined = " ".join(sub_tokens)
    if "if only" in joined:
        return True
    return any(tok in _HEARSAY_WORDS for tok in sub_before)


_BEFORE_PLACE = frozenset({"at", "in", "on", "to", "the", "a", "my", "our", "his", "her", "their"})
_AFTER_NEGATED_PLACE = frozenset(
    {
        "tha",
        "thi",
        "the",
        "hai",
        "hain",
        "balke",
        "\u062a\u06be\u0627",
        "\u062a\u06be\u06cc",
        "\u062a\u06be\u06d2",
        "\u06c1\u06d2",
        "\u06c1\u06cc\u06ba",
        "\u0628\u0644\u06a9\u06c1",
    }
)


def has_adjacent_hedge_or_wish(message: str, span: SpanRange) -> bool:
    """For ordinary facts: a hedge beside the quoted words, or a wish about them."""
    clause_start, clause_end = _clause_bounds(message, span)
    before = _trim_before_at_subclause(_tokens(message[clause_start : span.start]))
    inside = _tokens(message[span.start : span.end])
    after = _trim_after_at_subclause(_tokens(message[span.end : clause_end]))
    if any(tok in _HEDGE_WORDS for tok in before[-2:] + inside + after[:1]):
        return True
    return any(tok in _WISH_WORDS for tok in before + inside + after)


def has_adjacent_place_negation(message: str, span: SpanRange) -> bool:
    """For closed-list ordinary facts: only a negation touching the quoted words.

    "not at home" and "ghar par nahi tha" deny the place; "did not eat at home"
    and "ghar par nahi khata" do not.
    """
    clause_start, clause_end = _clause_bounds(message, span)
    before = _tokens(message[clause_start : span.start])
    while before and before[-1] in _BEFORE_PLACE:
        before.pop()
    if before and _is_english_pre_negation(before[-1]):
        return True
    after = _tokens(message[span.end : clause_end])
    return (
        bool(after)
        and after[0] in _POST_NEGATION_TOKENS
        and (len(after) == 1 or after[1] in _AFTER_NEGATED_PLACE)
    )


def is_unanchored_single_token(message: str, span: SpanRange) -> bool:
    msg_tokens = _tokens(message)
    if len(msg_tokens) < 3:
        return False
    span_tokens = _tokens(message[span.start : span.end])
    return len(span_tokens) == 1 and span_tokens[0] in _BARE_POLARITY_TOKENS
