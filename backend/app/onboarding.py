"""The next sign-up step (F01-A01; contract `NextStep`), worked out from what
is stored, and the cohort's birth years. Pure rules: no database."""

from __future__ import annotations

from datetime import date
from typing import Literal

NextStep = Literal["account", "consent", "storage", "preferences", "child", "done"]

# The pilot cohort in completed months: aged 5 to 15.
YOUNGEST_MONTHS = 5 * 12
OLDEST_MONTHS = 16 * 12 - 1


def next_step(
    *,
    items_accepted: bool,
    storage_on: bool | None,
    storage_wording_current: bool,
    steps: frozenset[str],
    has_child: bool,
) -> NextStep:
    """For a family that exists. Skipped steps count as complete."""
    if not items_accepted:
        return "consent"
    if storage_on is None or not storage_wording_current:
        return "storage"
    if "preferences" not in steps:
        return "preferences"
    # No child step while saving is off: adding a child is refused (decision J).
    if storage_on and not has_child and "child" not in steps:
        return "child"
    return "done"


def birth_years(today: date) -> tuple[int, int]:
    """The earliest and latest birth year that can be in the cohort this month."""
    month = today.year * 12 + today.month - 1
    return (month - OLDEST_MONTHS) // 12, (month - YOUNGEST_MONTHS) // 12
