"""SR-11 candidate checks. Facts are scoped by caller and exact fact revision.

Keys are exact fact revision IDs. Scope to the selected child and incident.
An unanswered mention can exclude but never clear a safety requirement.
Preserve unresolved concerns even when their value is unclear.
"""

from collections.abc import Mapping, Set
from dataclasses import dataclass
from math import isfinite
from typing import Literal
from uuid import UUID

from app.children import coverage
from app.content.reads import CardCandidate, Condition, Scalar, read_card
from app.records import FamilyTransaction, Role

type Bands = tuple[bool, bool, bool]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class FactInput:
    """Set answered only for a direct answer to our question in this scope.

    Set concern when this value raises a concern for this fact in the
    selected child and incident. Carry an open concern to every version of
    that fact a card may use, even if unanswered or the value is unknown.

    Supply registry codes, never labels. None, blank, unknown, not_sure and
    declined are unknown. List facts accept one code or a tuple/list/set of
    codes. Empty is unknown. Any matching member satisfies IN.
    """

    value: Scalar | tuple[str, ...] | list[str] | Set[str] | None
    answered: bool
    concern: bool

    def __post_init__(self) -> None:
        if type(self.answered) is not bool or type(self.concern) is not bool:
            raise TypeError("fact_flags_required")
        if isinstance(self.value, (list, Set)):
            object.__setattr__(self, "value", tuple(self.value))


def _known_code(value: object) -> bool:
    return isinstance(value, str) and value.strip().casefold() not in (
        "",
        "unknown",
        "not_sure",
        "declined",
    )


@dataclass(frozen=True, slots=True)
class Decision:
    status: Literal["eligible", "held", "excluded"]
    reason: Literal["current", "unavailable", "age", "exclusion", "condition", "missing_fact"]
    variants: tuple[str, ...] = ()
    questions: tuple[tuple[UUID, UUID], ...] = ()


def _numeric(value: object) -> bool:
    return type(value) is int or (type(value) is float and isfinite(value))


def _match(c: Condition, actual: object) -> bool | None:
    if actual is None or (isinstance(actual, str) and not _known_code(actual)):
        return None
    if c.value_type == "list":
        codes = (actual,) if isinstance(actual, str) else actual
        if not isinstance(codes, tuple) or not codes:
            return None
        known = tuple(v for v in codes if _known_code(v))
        if c.operator == "exists":
            return True if known else None
        if c.operator != "in" or not isinstance(c.value, tuple):
            return None
        if any(v in c.value for v in known):
            return True
        return False if len(known) == len(codes) else None
    if c.value_type == "number":
        if not _numeric(actual):
            return None
    elif c.value_type == "boolean":
        if type(actual) is not bool:
            return None
    elif c.value_type == "code":
        if not isinstance(actual, str) or not actual.strip():
            return None
    else:
        return None
    expected = c.value
    if c.operator == "exists":
        return True
    if c.operator == "eq":
        return actual == expected
    if (
        isinstance(actual, int | float)
        and isinstance(expected, int | float)
        and _numeric(actual)
        and _numeric(expected)
    ):
        if c.operator == "gte":
            return actual >= expected
        if c.operator == "lte":
            return actual <= expected
    return None


def assess(
    card: CardCandidate,
    facts: Mapping[UUID, FactInput],
    *,
    age_months: int,
    bands: Bands,
    active_exclusions: Set[str],
    family_excluded: bool,
) -> Decision:
    """Evaluate a freshly read candidate. Never expose claims in a decision."""
    if any(not isinstance(item, FactInput) for item in facts.values()):
        raise TypeError("fact_input_required")
    if (
        type(age_months) is not int
        or not card.age_min_months <= age_months <= card.age_max_months
        or coverage(
            age_months,
            band_5_8=bands[0] is True,
            band_9_11=bands[1] is True,
            band_12_15=bands[2] is True,
        )
        != "covered"
    ):
        return Decision("excluded", "age")
    if family_excluded or not active_exclusions.isdisjoint(card.exclusions):
        return Decision("excluded", "exclusion")
    missing: dict[tuple[UUID, UUID], None] = {}
    matched: set[int] = set()
    general_only = False
    selectors = {n for v in card.variants if v.variant != "general" for n in v.conditions}
    for c in card.conditions:
        item = facts.get(c.fact_version_id)
        if item is not None and item.concern:
            return Decision("excluded", "condition")
        result = _match(c, item.value if item is not None else None)
        if result is True and c.exclusion:
            return Decision("excluded", "exclusion")
        if c.kind == "safety_critical":
            if result is False and not c.exclusion:
                return Decision("excluded", "condition")
            if result is None or item is None or not item.answered:
                missing[(c.question_version_id, c.fact_version_id)] = None
        elif c.kind == "applicability":
            if result is None:
                general_only = True
            elif not result and not c.exclusion and c.number not in selectors:
                return Decision("excluded", "condition")
        elif c.kind not in ("applicability", "personalisation"):
            return Decision("excluded", "unavailable")
        if result is True:
            matched.add(c.number)
    if missing:
        return Decision("held", "missing_fact", questions=tuple(missing))
    variants = tuple(
        v.variant
        for v in card.variants
        if v.variant == "general"
        or (not general_only and v.conditions and matched.issuperset(v.conditions))
    )
    return Decision("eligible", "current", variants=variants)


def recheck(
    tx: FamilyTransaction,
    version_id: UUID,
    expected_hash: bytes,
    facts: Mapping[UUID, FactInput],
    *,
    age_months: int,
    bands: Bands,
    active_exclusions: Set[str],
) -> Decision:
    """One contributing card, after family locks, through transaction commit.

    The caller must re-read scoped facts and age in this transaction and
    check the chosen variant again. A decision is not a reusable permission.
    """
    if tx.role is not Role.APP:
        return Decision("excluded", "unavailable")
    tx.execute(
        "SELECT pg_advisory_xact_lock_shared(hashtextextended(%s::uuid::text,0))", (version_id,)
    )
    card = read_card(tx, version_id)
    if card is None or card.reviewed_hash != expected_hash:
        return Decision("excluded", "unavailable")
    blocked = tx.execute(
        """SELECT 1 FROM family.exclusion
        WHERE card=%s AND reinstated_at IS NULL""",
        (card.card_id,),
    ).fetchone()
    return assess(
        card,
        facts,
        age_months=age_months,
        bands=bands,
        active_exclusions=active_exclusions,
        family_excluded=blocked is not None,
    )
