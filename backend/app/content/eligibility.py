"""SR-11 candidate checks. Facts are scoped by caller and exact fact revision.

The caller supplies only resolved, current facts. Omit stale, contradicted,
declined and unverified observations. This module neither ranks nor composes.
"""

from collections.abc import Mapping, Set
from dataclasses import dataclass
from math import isfinite
from typing import Literal
from uuid import UUID

from app.children import coverage
from app.content.reads import CardCandidate, Condition, read_card
from app.records import FamilyTransaction, Role

type Bands = tuple[bool, bool, bool]


@dataclass(frozen=True, slots=True)
class Decision:
    status: Literal["eligible", "held", "excluded"]
    reason: Literal["current", "unavailable", "age", "exclusion", "condition", "missing_fact"]
    variants: tuple[str, ...] = ()
    questions: tuple[tuple[UUID, UUID], ...] = ()


def _numeric(value: object) -> bool:
    return type(value) is int or (type(value) is float and isfinite(value))


def _match(c: Condition, actual: object) -> bool | None:
    if actual is None or (isinstance(actual, str) and actual in ("", "unknown", "declined")):
        return None
    if c.value_type == "number":
        if not _numeric(actual):
            return None
    elif c.value_type == "boolean":
        if type(actual) is not bool:
            return None
    elif c.value_type in ("code", "list"):
        # Fixed options supply one reviewed code, even for the IN operator.
        if not isinstance(actual, str) or not actual.strip():
            return None
    else:
        return None
    expected = c.value
    if c.operator == "exists":
        return True
    if c.operator == "eq":
        return actual == expected
    if c.operator == "in" and isinstance(expected, tuple):
        return actual in expected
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
    facts: Mapping[UUID, object],
    *,
    age_months: int,
    bands: Bands,
    active_exclusions: Set[str],
    family_excluded: bool,
) -> Decision:
    """Evaluate a freshly read candidate. Never expose claims in a decision."""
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
    for c in card.conditions:
        result = _match(c, facts.get(c.fact_version_id))
        if result is True and c.exclusion:
            return Decision("excluded", "exclusion")
        if c.kind == "safety_critical":
            if result is None:
                missing[(c.question_version_id, c.fact_version_id)] = None
            elif not result and not c.exclusion:
                return Decision("excluded", "condition")
        elif c.kind == "applicability" and result is None:
            general_only = True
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
    facts: Mapping[UUID, object],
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
