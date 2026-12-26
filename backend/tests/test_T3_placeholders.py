"""T3 PR 2, review M2: placeholder consent wording is never served with
`ALLOW_PLACEHOLDERS` off (AGENTS.md section 3 rule 8; SR-18).

The consent and storage wording is the only served content T3 holds. It is
checked against its SR-18 metadata:
- always: every entry the wording uses has its metadata, and its content hash
  matches its text ("metadata", "hash");
- with ALLOW_PLACEHOLDERS false, also: it is not a placeholder, not
  synthetic, approved, and its text holds no placeholder marker
  ("placeholder", "synthetic", "unapproved", "marker").

A failing check stops the start: `python -m app` exits 78 before the queue
volume is opened, logging each asset id and rule as codes; `Services` refuses
to be built with the bundled wording. T4, T5 and T6 connect their own
content to the same setting later. Synthetic data only; no database.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.support import BACKEND
from tests.t3_support import Keys, Untouchable, settings, t3_env

ASSETS = [
    "CONSENT_ADULT_CAREGIVER",
    "CONSENT_PROVIDER_NOTICE",
    "CONSENT_NOT_MEDICAL",
    "STORAGE_ON_KEPT",
    "STORAGE_ON_KEEPING_PERIOD",
    "STORAGE_OFF_KEPT",
]
EXIT_CONFIG = 78


def _bundled() -> dict[str, Any]:
    path = BACKEND / "app" / "consent" / "wording.json"
    return dict(json.loads(path.read_text(encoding="utf-8")))


def _approved(text_of: Any = lambda asset: f"Synthetic approved wording for {asset}.") -> Any:
    """The bundled layout with synthetic wording marked as approved, as the
    legal reviewer's wording will be."""
    bundle = copy.deepcopy(_bundled())
    for entry in bundle["copy"]:
        text = text_of(entry["assetId"])
        entry["text"] = text
        entry["contentHash"] = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
        entry["placeholder"] = False
        entry["synthetic"] = False
        entry["approval"] = {
            "state": "approved",
            "approverRole": "legal_reviewer",
            "approverStaffId": "staff-synthetic-01",
            "approvedAt": "2026-12-26T00:00:00Z",
        }
        entry["reviewDate"] = "2027-12-26"
    return bundle


def _entry(bundle: dict[str, Any], asset: str) -> dict[str, Any]:
    (found,) = [e for e in bundle["copy"] if e["assetId"] == asset]
    return dict(found)


def _set(bundle: dict[str, Any], asset: str, **fields: Any) -> dict[str, Any]:
    for entry in bundle["copy"]:
        if entry["assetId"] == asset:
            entry.update(fields)
    return bundle


def problems(allow: bool, bundle: dict[str, Any] | None = None) -> list[tuple[str, str]]:
    from app.consent import bundle_problems

    return [tuple(p) for p in bundle_problems(allow_placeholders=allow, bundle=bundle)]  # type: ignore[misc]


def test_T3_bundled_placeholder_wording_is_refused_with_placeholders_off() -> None:
    found = problems(False)
    assert {asset for asset, _ in found} == set(ASSETS), found
    assert ("CONSENT_ADULT_CAREGIVER", "placeholder") in found


def test_T3_bundled_placeholder_wording_passes_with_placeholders_on() -> None:
    assert problems(True) == []


def test_T3_approved_wording_passes_with_placeholders_off() -> None:
    assert problems(False, _approved()) == []


@pytest.mark.parametrize(
    "fields, rule",
    [
        ({"placeholder": True}, "placeholder"),
        ({"synthetic": True}, "synthetic"),
        (
            {
                "approval": {
                    **_entry(_approved(), "STORAGE_OFF_KEPT")["approval"],
                    "state": "unapproved",
                }
            },
            "unapproved",
        ),
    ],
    ids=["placeholder", "synthetic", "unapproved"],
)
def test_T3_each_flag_alone_is_refused_with_placeholders_off(
    fields: dict[str, Any], rule: str
) -> None:
    bundle = _set(_approved(), "STORAGE_OFF_KEPT", **fields)
    assert problems(False, bundle) == [("STORAGE_OFF_KEPT", rule)]
    assert problems(True, bundle) == []


def test_T3_placeholder_marker_in_text_is_refused_whatever_the_metadata_says() -> None:
    """AGENTS.md section 3: `[POLICY_COPY: …]` stays a placeholder."""
    bundle = _approved(
        lambda asset: "[POLICY_COPY: written later]" if asset == "CONSENT_NOT_MEDICAL" else asset
    )
    assert problems(False, bundle) == [("CONSENT_NOT_MEDICAL", "marker")]
    assert problems(True, bundle) == []


@pytest.mark.parametrize("allow", [True, False])
def test_T3_content_hash_mismatch_is_refused_always(allow: bool) -> None:
    bundle = _set(_approved(), "STORAGE_ON_KEPT", text="Changed after approval.")
    assert ("STORAGE_ON_KEPT", "hash") in problems(allow, bundle)


@pytest.mark.parametrize("allow", [True, False])
@pytest.mark.parametrize(
    "field", ["contentHash", "placeholder", "synthetic", "approval", "version"]
)
def test_T3_missing_metadata_is_refused_always(allow: bool, field: str) -> None:
    bundle = _approved()
    for entry in bundle["copy"]:
        if entry["assetId"] == "CONSENT_PROVIDER_NOTICE":
            del entry[field]
    assert ("CONSENT_PROVIDER_NOTICE", "metadata") in problems(allow, bundle)


@pytest.mark.parametrize("allow", [True, False])
def test_T3_wording_naming_a_missing_asset_is_refused_always(allow: bool) -> None:
    bundle = _approved()
    bundle["copy"] = [e for e in bundle["copy"] if e["assetId"] != "STORAGE_ON_KEPT"]
    assert ("STORAGE_ON_KEPT", "metadata") in problems(allow, bundle)


def test_T3_services_refuse_the_bundled_placeholder_wording_with_placeholders_off() -> None:
    from app.consent import ContentRefused
    from app.services import Services

    with pytest.raises(ContentRefused):
        Services.from_settings(
            settings(ALLOW_PLACEHOLDERS="false"), fetch_keys=Keys().fetch, database=Untouchable()
        )
    assert Services.from_settings(
        settings(ALLOW_PLACEHOLDERS="true"), fetch_keys=Keys().fetch, database=Untouchable()
    )


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.mark.usefixtures("restore_logging")
def test_T3_start_is_refused_with_placeholders_off_before_the_queue_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    volume = tmp_path / "queue"
    env = t3_env(ALLOW_PLACEHOLDERS="false", QUEUE_VOLUME_PATH=str(volume))
    for key in list(os.environ):
        if key.startswith("P_") or key in env:
            monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    from app.__main__ import main

    code = main([])
    err = capsys.readouterr().err
    assert code == EXIT_CONFIG, err
    records = [json.loads(line) for line in err.splitlines() if line.strip()]
    refused = {r["asset"] for r in records if r["code"] == "content_refused"}
    assert refused == set(ASSETS), records
    assert records[-1] == {**records[-1], "code": "startup_refused", "reason": "content_refused"}
    assert "startup_complete" not in [r["code"] for r in records]
    assert not volume.exists()
