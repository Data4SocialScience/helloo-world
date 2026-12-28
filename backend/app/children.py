"""Rules for a child's profile (F01-S05, S08; contract `Alias`, `Coverage`):
nicknames, ages in completed months and band cover, and the recheck hook. No
database; `app.records.children` stores the profiles. Never log a nickname."""

from __future__ import annotations

import unicodedata
from datetime import date
from typing import Literal
from uuid import UUID

from app.onboarding import OLDEST_MONTHS, YOUNGEST_MONTHS
from app.records import FamilyTransaction

Coverage = Literal["covered", "not_covered_yet", "out_of_cohort"]

_PUNCTUATION = frozenset("-'\u2019")
# Marks and letters that show nothing (Unicode's default-ignorable letters and
# marks): variation selectors, the combining grapheme joiner, the Hangul
# fillers, the Khmer inherent vowels and the Khitan filler.
_INVISIBLE = frozenset(
    map(
        chr,
        (
            *range(0xFE00, 0xFE10),
            *range(0xE0100, 0xE01F0),
            *range(0x180B, 0x180E),
            0x180F,
            0x034F,
            0x17B4,
            0x17B5,
            0x16FE4,
            0x115F,
            0x1160,
            0x3164,
            0xFFA0,
        ),
    )
)
# The first month of the 9 to 11 and 12 to 15 bands.
_NINE, _TWELVE = 9 * 12, 12 * 12


def _allowed(char: str) -> bool:
    if char == " " or char in _PUNCTUATION:
        return True
    category = unicodedata.category(char)
    return category == "Nd" or (category[0] in "LM" and char not in _INVISIBLE)


def tidy_alias(text: str, max_chars: int) -> str | None:
    """The nickname to store (NFC, ordinary spaces trimmed and single), or
    None when it is refused. Length is counted in code points after tidying."""
    normal = unicodedata.normalize("NFC", text)
    if not all(map(_allowed, normal)):
        return None
    tidied = " ".join(part for part in normal.split(" ") if part)
    # Marks alone show nothing, or only a dotted circle: at least one
    # character must be something other than a mark.
    if not any(char != " " and unicodedata.category(char)[0] != "M" for char in tidied):
        return None
    return tidied if 1 <= len(tidied) <= max_chars else None


def age_months(birth_year: int, birth_month: int, today: date) -> int:
    """Completed months, counting from the birth month."""
    return (today.year - birth_year) * 12 + today.month - birth_month


def band(months: int) -> int | None:
    """0, 1 or 2 for the bands 5-8, 9-11 and 12-15; 3 for 16 or over; None
    under 5."""
    if months < YOUNGEST_MONTHS:
        return None
    return sum(months >= start for start in (_NINE, _TWELVE, OLDEST_MONTHS + 1))


def coverage(months: int, *, band_5_8: bool, band_9_11: bool, band_12_15: bool) -> Coverage | None:
    """None under 5: no such profile is saved."""
    found = band(months)
    if found is None:
        return None
    if months > OLDEST_MONTHS:
        return "out_of_cohort"  # D42
    return "covered" if (band_5_8, band_9_11, band_12_15)[found] else "not_covered_yet"


def recheck_band(tx: FamilyTransaction, child_id: UUID) -> None:
    """F01-AC10: called inside the saving transaction when an edit moves a
    child to another band. Plans and goals arrive later (T10), so there is
    nothing to recheck yet."""
