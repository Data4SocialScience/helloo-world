"""Occurrence diagnostics in original Python string offsets. No attribution or policy."""

from dataclasses import dataclass, field
from typing import Literal
from unicodedata import category, normalize

from app.llm.textcheck import span_in


@dataclass(frozen=True)
class Turn:
    number: int
    role: Literal["parent", "app"]
    text: str = field(repr=False)


@dataclass(frozen=True)
class Match:
    turn: int
    start: int
    end: int
    exact: bool
    whole: bool
    aligned: bool
    t5_any_exact: bool


def _aligned(text: str, i: int) -> bool:
    # Diagnostic only, not full grapheme segmentation.
    if i in (0, len(text)):
        return True
    return (
        category(text[i])[0] != "M"
        and text[i] not in "\u200c\u200d"
        and text[i - 1] not in "\u200c\u200d"
        and not "🏻" <= text[i] <= "🏿"
    )


def _boundary(text: str, i: int) -> bool:
    return i in (0, len(text)) or not all(category(c)[0] in "LNM" for c in text[i - 1 : i + 1])


def _offsets(text: str) -> dict[int, int]:
    # Canonical decomposition length is additive even across combining sequences.
    result = {0: 0}
    width = 0
    for i, char in enumerate(text, 1):
        width += len(normalize("NFD", char))
        result[width] = i
    return result


def _hits(quote: str, text: str) -> set[tuple[int, int]]:
    hits = set[tuple[int, int]]()
    for needle, haystack in [(quote, text), (normalize("NFC", quote), normalize("NFC", text))]:
        original = _offsets(text)
        mapped = {i: original[w] for w, i in _offsets(haystack).items() if w in original}
        at = haystack.find(needle)
        while at >= 0:
            end = at + len(needle)
            if at in mapped and end in mapped:
                a, b = mapped[at], mapped[end]
                if normalize("NFC", text[a:b]) == normalize("NFC", quote):
                    hits.add((a, b))
            at = haystack.find(needle, at + 1)
    return hits


def compare(quote: str, turns: list[Turn]) -> list[Match]:
    matches: list[Match] = []
    if not quote.strip():
        return matches
    for turn in turns:
        if turn.role != "parent":
            continue
        text = turn.text
        strict = span_in(quote, text)
        for a, b in sorted(_hits(quote, text)):
            aligned = _aligned(text, a) and _aligned(text, b)
            whole = aligned and _boundary(text, a) and _boundary(text, b)
            matches.append(Match(turn.number, a, b, text[a:b] == quote, whole, aligned, strict))
    return matches
