"""Consent wording and the consent gate (F01-S02, S03; contract `Consent`).

The wording is bundled with the app in `wording.json`: placeholder copy with
SR-18 metadata until the legal reviewer writes it. A text's version is the
SHA-256 of its exact words, so agreement is recorded against what was shown.
This module holds no family data; `app.records.consent` stores the choices.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import cache
from importlib import resources
from typing import Literal

__all__ = [
    "Refusal",
    "Wording",
    "bundled_wording",
    "item_version",
    "period_text",
    "refusal",
    "storage_version",
]

Refusal = Literal["consent_required", "storage_off"]


@dataclass(frozen=True)
class Wording:
    """The words shown: each required item, and both storage lists."""

    items: Mapping[str, str]  # DECISION_PENDING: D33 (the required items)
    on: Sequence[str]
    off: Sequence[str]


@cache
def bundled_wording() -> Wording:
    bundle = json.loads(
        resources.files(__name__).joinpath("wording.json").read_text(encoding="utf-8")
    )
    text = {entry["assetId"]: entry["text"] for entry in bundle["copy"]}
    return Wording(
        items={key: text[asset] for key, asset in bundle["items"].items()},
        on=tuple(text[asset] for asset in bundle["storage"]["on"]),
        off=tuple(text[asset] for asset in bundle["storage"]["off"]),
    )


def item_version(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def period_text(period: timedelta) -> str:
    """The keeping period as an ISO 8601 duration in one spelling, so that
    equal settings give one wording version."""
    hours, seconds = divmod(period.seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    clock = "".join(f"{n}{unit}" for n, unit in ((hours, "H"), (minutes, "M"), (seconds, "S")) if n)
    days = f"{period.days}D" if period.days else ""
    return "P" + days + (f"T{clock}" if clock else "")


def storage_version(wording: Wording, raw_text_period: str) -> str:
    """SHA-256 over the canonical JSON of both lists and the period."""
    canonical = json.dumps(
        {"on": list(wording.on), "off": list(wording.off), "raw_text_period": raw_text_period},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return item_version(canonical)


def refusal(
    *,
    items_accepted: bool,
    storage_on: bool | None,
    storage_wording_current: bool,
    needs_storage: bool,
) -> Refusal | None:
    """Why a family-data operation is refused, or None (F01-AC01).

    `storage_off` only ever means that saving was chosen off, under the
    current wording, for an operation that needs it (decision J).
    """
    if not items_accepted or storage_on is None or not storage_wording_current:
        return "consent_required"
    if needs_storage and not storage_on:
        return "storage_off"
    return None
