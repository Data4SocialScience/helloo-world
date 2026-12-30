from dataclasses import dataclass, field
from datetime import date

type Value = bool | int | float | str | tuple[str, ...] | None


@dataclass(frozen=True, repr=False)
class Request:
    family: str
    child: str
    incident: str
    turn: str
    age_months: int
    band_open: bool
    ordinary_allowed: bool
    allow_placeholders: bool
    context_version: int


@dataclass(frozen=True)
class Condition:
    key: str
    revision: str
    question: str
    kind: str
    operator: str = ""
    operand: Value = None
    exclusion: bool = False
    value_type: str = ""


@dataclass(frozen=True)
class Definition:
    key: str
    revision: str
    question_version_id: str
    safety: bool


@dataclass(frozen=True)
class Evidence:
    """Current T7 state bound to this read, including explicit unknowns."""

    scope: Request
    revision: str
    question: str
    value: Value = field(repr=False)
    origin: str
    standing: bool
    concern: bool


@dataclass(frozen=True)
class Fact:
    value: Value = field(repr=False)
    answered: bool
    concern: bool


@dataclass(frozen=True)
class Block:
    version: str
    claim: str
    kind: str
    text: str = field(repr=False)

    @property
    def storage_kind(self) -> str:
        """Proposed T9 projection onto reply_block. Display always uses kind."""
        return {
            "notice": "acknowledgement",
            "disclosure": "caution",
            "exclusion": "caution",
            "uncertainty": "caution",
            "rationale": "explanation",
            "wording": "script",
        }.get(self.kind, self.kind)

    @property
    def source(self) -> str:
        return "bundle" if self.kind == "notice" else "card"

    @property
    def claim_ids(self) -> tuple[str, ...]:
        return () if self.kind in ("notice", "disclosure") else (self.claim,)


@dataclass(frozen=True)
class Card:
    """One complete reviewed assembly, including required cautions and disclosures."""

    version: str
    digest: bytes
    age_min: int
    age_max: int
    review_date: date
    servable: bool
    placeholder: bool
    conditions: tuple[Condition, ...]
    blocks: tuple[Block, ...]
    required_cautions: tuple[str, ...]
    content_class: int
    variant: str = "general"


@dataclass(frozen=True, repr=False)
class Snapshot:
    request: Request
    card: Card
    definitions: tuple[Definition, ...]
    evidence: tuple[Evidence, ...]
    family_excluded: bool
    today: date


@dataclass(frozen=True)
class Assessment:
    status: str
    variants: tuple[str, ...]
    questions: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Selection:
    snapshot: Snapshot = field(repr=False)


@dataclass(frozen=True)
class GateResult:
    reason: str
    selected: Selection | None = None
    questions: tuple[tuple[str, str], ...] = ()
