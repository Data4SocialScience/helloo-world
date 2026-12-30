"""Exact current candidates. Recheck under the final-use locks before serving."""

from dataclasses import dataclass
from datetime import date
from math import isfinite
from uuid import UUID

from app.records import FamilyTransaction, Role

type Scalar = bool | int | float | str


@dataclass(frozen=True, slots=True)
class Fact:
    version_id: UUID
    key: str
    definition: str
    value_type: str


@dataclass(frozen=True, slots=True)
class Option:
    code: str
    label: str
    value: Scalar


@dataclass(frozen=True, slots=True, repr=False)
class QuestionCandidate:
    version_id: UUID
    wording: str
    fact: Fact
    options: tuple[Option, ...]
    reviewed_hash: bytes
    review_date: date
    revision: int


@dataclass(frozen=True, slots=True)
class Claim:
    number: int
    kind: str
    variant: str
    wording: str
    locked: bool
    claim_id: UUID


@dataclass(frozen=True, slots=True)
class Condition:
    number: int
    kind: str
    fact_version_id: UUID
    question_version_id: UUID
    operator: str
    value: Scalar | tuple[str, ...] | None
    exclusion: bool
    caution_claim: int | None
    plain_words: str
    value_type: str


@dataclass(frozen=True, slots=True)
class Variant:
    variant: str
    conditions: tuple[int, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CardCandidate:
    version_id: UUID
    card_id: UUID
    revision: int
    reviewed_hash: bytes
    review_date: date
    age_min_months: int
    age_max_months: int
    content_class: int
    title: str
    claims: tuple[Claim, ...]
    conditions: tuple[Condition, ...]
    variants: tuple[Variant, ...]
    exclusions: tuple[str, ...]
    red_flags: tuple[str, ...]
    events: tuple[str, ...]
    facets: tuple[str, ...]
    contexts: tuple[str, ...]
    techniques: tuple[str, ...]
    adaptations: tuple[str, ...]
    incompatible_cards: tuple[UUID, ...]
    examples: tuple[str, ...]
    goal_template_version_id: UUID | None = None
    programme: str | None = None
    disclosure: str | None = None


_QUESTION = """
SELECT q.id, q.wording, f.id, f.key, f.definition, f.value_type,
       a.hash, a.review_date, q.revision,
       jsonb_agg(jsonb_build_array(o.option_code,o.wording,o.typed_value)
                 ORDER BY o.position)
FROM content.question_version q
JOIN content.asset a ON a.id=q.asset AND a.id=q.id
JOIN content.fact_revision f ON (f.id,f.fact)=(q.fact_revision,q.fact)
JOIN content.question_option o ON o.question_version=q.id
WHERE q.id=%s AND f.id=%s AND q.revision>0
  AND a.kind='question' AND a.approval_state='approved'
  AND NOT a.placeholder AND NOT a.synthetic AND length(a.hash)=32
  AND a.review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date
GROUP BY q.id,f.id,a.id
HAVING count(*)=max(o.position) AND count(*)=count(o.position)
"""


def _scalar(value_type: str, value: object) -> bool:
    if value_type == "number":
        return type(value) is int or (type(value) is float and isfinite(value))
    if value_type == "boolean":
        return type(value) is bool
    return value_type in ("code", "list") and isinstance(value, str) and bool(value.strip())


def read_question(
    tx: FamilyTransaction, version_id: UUID, fact_version_id: UUID
) -> QuestionCandidate | None:
    if tx.role is not Role.APP:
        return None
    row = tx.execute(_QUESTION, (version_id, fact_version_id)).fetchone()
    if row is None:
        return None
    version, wording, fid, key, definition, kind, digest, due, revision, raw = row
    if not isinstance(raw, list) or any(
        not isinstance(item, list)
        or len(item) != 3
        or not isinstance(item[0], str)
        or not isinstance(item[1], str)
        for item in raw
    ):
        return None
    options = tuple(Option(*item) for item in raw)
    if (
        not wording.strip()
        or not key.strip()
        or not definition.strip()
        or len(options) < 2
        # Older approved questions may have distinct labels for uncertainty.
        or not any(o.value == "unknown" for o in options)
        or not any(o.value != "unknown" for o in options)
        or len({o.label.strip().casefold() for o in options}) != len(options)
        or len({o.code for o in options}) != len(options)
        or any(o.value == "declined" or o.code == "declined" for o in options)
        or any(
            not o.code.strip()
            or not o.label.strip()
            or (o.value != "unknown" and not _scalar(kind, o.value))
            for o in options
        )
    ):
        return None
    return QuestionCandidate(
        version, wording, Fact(fid, key, definition, kind), options, digest, due, revision
    )


_CARD = """
SELECT v.id, v.card, d.revision, d.hash, v.review_date, d.runtime_fields,
       (SELECT jsonb_agg(jsonb_build_object(
           'number',c.number,'kind',c.claim_type,'variant',c.variant,
           'wording',c.wording,'locked',c.locked,'claim_id',c.id) ORDER BY c.number)
        FROM content.card_claim c JOIN content.asset ca ON ca.id=c.asset
        WHERE (c.card_version,c.revision)=(v.id,d.revision)
          AND ca.kind='claim' AND ca.approval_state='approved'
          AND ca.review_date=v.review_date AND NOT ca.placeholder AND NOT ca.synthetic
          AND length(ca.hash)=32 AND c.checked_evidence IS NOT NULL),
       (SELECT coalesce(jsonb_agg(jsonb_build_object(
           'number',c.number,'kind',c.class,'fact_version_id',f.id,
           'question_version_id',q.id,'operator',c.operator,'value',c.operand,
           'exclusion',c.exclusion,'caution_claim',paired.number,
           'plain_words',c.plain_words,'value_type',f.value_type) ORDER BY c.number),'[]')
        FROM content.card_condition c
        JOIN content.question_version q ON (q.id,q.fact)=(c.question_version,c.fact)
        JOIN content.fact_revision f ON (f.id,f.fact)=(q.fact_revision,q.fact)
        JOIN content.asset qa ON qa.id=q.asset AND qa.id=q.id
        LEFT JOIN content.card_claim paired ON paired.id=c.caution_claim
            AND paired.revision=c.revision
        WHERE (c.card_version,c.revision)=(v.id,d.revision)
          AND q.revision>0 AND qa.kind='question' AND qa.approval_state='approved'
          AND qa.review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date
          AND NOT qa.placeholder AND NOT qa.synthetic AND length(qa.hash)=32
          AND (c.caution_claim IS NULL OR paired.id IS NOT NULL)),
       (SELECT count(*) FROM content.card_condition c
        WHERE (c.card_version,c.revision)=(v.id,d.revision)),
       (SELECT count(*) FROM content.card_claim c
        WHERE (c.card_version,c.revision)=(v.id,d.revision)),
       (SELECT count(*) FROM content.card_example e JOIN content.asset ea ON ea.id=e.asset
        WHERE (e.card_version,e.revision)=(v.id,d.revision)
          AND ea.kind='example' AND ea.approval_state='approved'
          AND ea.review_date=v.review_date AND NOT ea.placeholder AND NOT ea.synthetic
          AND length(ea.hash)=32)
FROM content.card_version v
JOIN content.card parent ON parent.id=v.card
JOIN content.asset a ON a.id=v.asset AND a.id=v.id
JOIN content.draft_revision d ON (d.card_version,d.revision,d.hash)
                               =(v.id,v.snapshot_revision,a.hash)
JOIN content.card_search s ON s.card_version=v.id AND s.reviewed_hash=d.hash
WHERE v.id=%s AND v.lifecycle='published' AND v.reviewer_id IS NOT NULL
  AND NOT parent.permanent_placeholder AND NOT parent.serving_hold
  AND NOT content.blocked(v.id)
  AND a.kind='card' AND a.approval_state='approved' AND length(a.hash)=32
  AND NOT a.placeholder AND NOT a.synthetic AND a.review_date=v.review_date
  AND v.review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date
  AND EXISTS (SELECT FROM content.card_embedding e WHERE e.card_version=v.id
              AND e.reviewed_hash=d.hash AND length(e.input_hash)=32)
  AND (NOT d.runtime_fields ? 'goal_template_version_id' OR EXISTS (
      SELECT FROM content.asset t JOIN content.asset_decision td
        ON td.asset=t.id AND td.hash=t.hash
      WHERE t.id=(d.runtime_fields->>'goal_template_version_id')::uuid
        AND t.kind='goal_template' AND t.approval_state='approved'
        AND NOT t.placeholder AND NOT t.synthetic AND length(t.hash)=32
        AND t.review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date))
"""


def _valid_operand(condition: Condition) -> bool:
    kind, operator, value = condition.value_type, condition.operator, condition.value
    if operator == "exists":
        return value is None
    if operator == "in":
        return (
            kind == "list"
            and isinstance(value, tuple)
            and len(value) >= 2
            and all(code.strip() for code in value)
        )
    return (
        kind != "list"
        and _scalar(kind, value)
        and (operator == "eq" or (kind == "number" and operator in ("gte", "lte")))
    )


def _valid_card(card: CardCandidate) -> bool:
    variants = {v.variant for v in card.variants}
    numbers = {c.number for c in card.conditions}
    cautions = {c.number for c in card.claims if c.locked and c.kind in ("caution", "exclusion")}
    general_cautions = {
        c.number for c in card.claims if c.variant == "general" and c.number in cautions
    }
    return (
        60 <= card.age_min_months <= card.age_max_months <= 191
        and 1 <= card.content_class <= 5
        and bool(card.title.strip())
        and len(variants) == len(card.variants)
        and len(numbers) == len(card.conditions)
        and bool(card.examples)
        and all(example.strip() for example in card.examples)
        and (card.content_class != 3 or bool(card.disclosure and card.disclosure.strip()))
        and any(v.variant == "general" and not v.conditions for v in card.variants)
        and all(set(v.conditions) <= numbers for v in card.variants)
        and any(c.kind == "action" and c.variant == "general" for c in card.claims)
        and all(
            c.variant in variants
            and c.wording.strip()
            and (c.locked or c.kind not in ("action", "caution", "exclusion"))
            for c in card.claims
        )
        and all(
            c.number > 0
            and _valid_operand(c)
            and c.plain_words.strip()
            and (not c.exclusion or c.caution_claim in cautions)
            and (
                not c.exclusion
                or c.kind == "safety_critical"
                or c.caution_claim in general_cautions
            )
            and (c.caution_claim is None or c.caution_claim in cautions)
            for c in card.conditions
        )
    )


def _strings(values: object) -> tuple[str, ...]:
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("invalid_projection")
    return tuple(values)


def read_card(tx: FamilyTransaction, version_id: UUID) -> CardCandidate | None:
    if tx.role is not Role.APP:
        return None
    row = tx.execute(_CARD, (version_id,)).fetchone()
    if row is None:
        return None
    version, parent, revision, digest, due, fields, claims, conditions, nc, nk, ne = row
    try:
        card = CardCandidate(
            version,
            parent,
            revision,
            digest,
            due,
            claims=tuple(
                Claim(**(claim | {"claim_id": UUID(claim["claim_id"])})) for claim in claims
            ),
            conditions=tuple(
                Condition(
                    **(
                        condition
                        | {
                            "question_version_id": UUID(condition["question_version_id"]),
                            "fact_version_id": UUID(condition["fact_version_id"]),
                            "value": tuple(condition["value"])
                            if isinstance(condition["value"], list)
                            else condition["value"],
                        }
                    )
                )
                for condition in conditions
            ),
            variants=tuple(
                Variant(v["variant"], tuple(v["conditions"])) for v in fields["variants"]
            ),
            incompatible_cards=tuple(UUID(i) for i in fields["incompatible_cards"]),
            goal_template_version_id=UUID(fields["goal_template_version_id"])
            if "goal_template_version_id" in fields
            else None,
            **{
                name: _strings(fields[name])
                for name in (
                    "events",
                    "facets",
                    "contexts",
                    "exclusions",
                    "red_flags",
                    "techniques",
                    "adaptations",
                    "examples",
                )
            },
            title=fields["title"],
            content_class=fields["content_class"],
            age_min_months=fields["age_min_months"],
            age_max_months=fields["age_max_months"],
            programme=fields.get("programme"),
            disclosure=fields.get("disclosure"),
        )
        if (len(card.conditions), len(card.claims), len(card.examples)) != (nc, nk, ne):
            return None
        if not isinstance(fields["variants"], list) or not isinstance(
            fields["incompatible_cards"], list
        ):
            return None
        if any(
            not isinstance(v["conditions"], list)
            or any(type(n) is not int for n in v["conditions"])
            for v in fields["variants"]
        ):
            return None
        if any(
            type(n) is not int
            for n in (
                card.age_min_months,
                card.age_max_months,
                card.content_class,
            )
        ):
            return None
        return card if _valid_card(card) else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
