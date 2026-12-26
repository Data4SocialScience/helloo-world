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
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal

__all__ = [
    "ContentRefused",
    "Refusal",
    "Wording",
    "bundle_problems",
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


class ContentRefused(Exception):
    """The wording may not be served: (asset id, rule) for each failing entry."""

    def __init__(self, problems: list[tuple[str, str]]) -> None:
        super().__init__(f"{len(problems)} content problem(s)")
        self.problems = problems


# Text that stays a placeholder whatever its metadata says (AGENTS.md section 3).
PLACEHOLDER_MARKERS = (
    "PLACEHOLDER_UNREVIEWED",
    "[REVIEWER_COPY:",
    "[REVIEWER_RULE:",
    "[POLICY_COPY:",
)


@cache
def _bundled() -> dict[str, Any]:
    text = resources.files(__name__).joinpath("wording.json").read_text(encoding="utf-8")
    return dict(json.loads(text))


def bundled_wording() -> Wording:
    return _wording(_bundled())


def _wording(bundle: Mapping[str, Any]) -> Wording:
    text = {entry["assetId"]: entry["text"] for entry in bundle["copy"]}
    return Wording(
        items={key: text[asset] for key, asset in bundle["items"].items()},
        on=tuple(text[asset] for asset in bundle["storage"]["on"]),
        off=tuple(text[asset] for asset in bundle["storage"]["off"]),
    )


def _used_assets(bundle: Mapping[str, Any]) -> list[str]:
    storage = bundle["storage"]
    return [*bundle["items"].values(), *storage["on"], *storage["off"]]


def _well_formed(entry: Any) -> bool:
    """SR-18's required metadata, present and of the right type."""
    if not isinstance(entry, Mapping):
        return False
    approval = entry.get("approval")
    return (
        isinstance(entry.get("assetId"), str)
        and isinstance(entry.get("type"), str)
        and isinstance(entry.get("version"), int)
        and isinstance(entry.get("text"), str)
        and isinstance(entry.get("contentHash"), str)
        and isinstance(entry.get("placeholder"), bool)
        and isinstance(entry.get("synthetic"), bool)
        and isinstance(approval, Mapping)
        and approval.get("state") in ("approved", "unapproved")
        and "reviewDate" in entry
    )


def bundle_problems(
    *, allow_placeholders: bool, bundle: Mapping[str, Any] | None = None
) -> list[tuple[str, str]]:
    """Why the wording may not be served, as (asset id, rule); empty if it may.

    Always: each entry the wording uses has SR-18 metadata ("metadata") and
    its content hash matches its text ("hash"). With placeholders not
    allowed, also: not a placeholder, not synthetic, approved, and no
    placeholder marker in its text (AGENTS.md section 3 rule 8; SR-18).
    """
    source = deepcopy(dict(bundle)) if bundle is not None else _bundled()
    entries = {e.get("assetId"): e for e in source.get("copy", []) if isinstance(e, Mapping)}
    found: list[tuple[str, str]] = []
    for asset in _used_assets(source):
        entry = entries.get(asset)
        if not _well_formed(entry):
            found.append((asset, "metadata"))
            continue
        assert entry is not None  # noqa: S101 - checked by _well_formed
        digest = "sha256:" + hashlib.sha256(entry["text"].encode("utf-8")).hexdigest()
        if entry["contentHash"] != digest:
            found.append((asset, "hash"))
            continue
        if allow_placeholders:
            continue
        if entry["placeholder"]:
            found.append((asset, "placeholder"))
        elif entry["synthetic"]:
            found.append((asset, "synthetic"))
        elif entry["approval"]["state"] != "approved":
            found.append((asset, "unapproved"))
        elif any(marker in entry["text"] for marker in PLACEHOLDER_MARKERS):
            found.append((asset, "marker"))
    return found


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
