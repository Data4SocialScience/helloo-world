"""Script-aware verbatim span location and negation-clipping checks."""

from __future__ import annotations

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


@dataclass(frozen=True)
class SpanLocation:
    span: SpanRange | None
    match_kind: MatchKind


def locate_span(span: str, message: str) -> SpanLocation:
    raise NotImplementedError


def find_whole_word_alias(alias: str, message: str) -> bool:
    raise NotImplementedError


def has_clipped_negation(message: str, span: SpanRange) -> bool:
    raise NotImplementedError


def is_unanchored_single_token(message: str, span: SpanRange) -> bool:
    raise NotImplementedError
