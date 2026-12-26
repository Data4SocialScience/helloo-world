"""T3 PR 2: consent items and the storage choice (F01-S02, S03; contract
getConsent, acceptConsentItems, chooseStorage; schema.md "T3 additions").

Guarantees, in this file's order:
1. The consent gate (F01-AC01): what refuses, and why. `consent_required`
   until every required item is accepted in its current version and storage
   is chosen under the current wording; `storage_off` only when saving was
   chosen off, never before a choice (decision J). A pure rule, no database.
2. The bundled wording is placeholder copy with SR-18 metadata, the same
   storage words everywhere (AC03, AC13 at the API level). No database.
3. Recording (database): agreement against the exact text version shown,
   with `text_changed` and nothing recorded; the same version again changes
   nothing; neither storage choice preselected (AC02); each choice carries
   its wording version, also off and on again under the same wording; a
   stale consent version is 409; resuming at the storage step (AC06); a
   failed save leaves the step not done (AC09).
4. A changed wording (database): asks for agreement again, deletes nothing,
   keeps every earlier agreement, and `first_accepted_at` survives.
5. Saving off without accepting changed wording (database; founder, 26 Dec
   2026): off needs every item accepted once, on needs the current versions.
6. Two storage choices at the same moment (database).

Synthetic data only. Wording is placeholder markers, never invented copy.
"""

from __future__ import annotations

import json
import re
import threading
from typing import Any

import pytest

from tests.support import BACKEND
from tests.t3_support import (
    Parent,
    admin_rows,
    assert_error,
    assert_schema,
    client,
    contract,
    database,
    family_of,
    lock_waiters,
    service_login,
    sha256_hex,
    storage_text_version,
    unreachable,
    wait_until,
)

ITEM_KEYS = ["adult_caregiver", "provider_notice", "not_medical"]
MARKER = re.compile(r"^\[POLICY_COPY: [A-Z0-9_]+\]$")
STALE = "f" * 64

# --- 1. The consent gate -----------------------------------------------------

GATE: list[tuple[str, dict[str, Any], bool, str | None]] = [
    # (case, state, needs_storage, expected refusal)
    (
        "nothing-yet",
        dict(items_accepted=False, storage_on=None, storage_wording_current=False),
        False,
        "consent_required",
    ),
    (
        "items-only",
        dict(items_accepted=True, storage_on=None, storage_wording_current=False),
        False,
        "consent_required",
    ),
    (
        "items-only-storage-op",
        dict(items_accepted=True, storage_on=None, storage_wording_current=False),
        True,
        "consent_required",
    ),
    (
        "storage-without-items",
        dict(items_accepted=False, storage_on=True, storage_wording_current=True),
        False,
        "consent_required",
    ),
    (
        "all-on",
        dict(items_accepted=True, storage_on=True, storage_wording_current=True),
        True,
        None,
    ),
    (
        "all-on-no-storage-op",
        dict(items_accepted=True, storage_on=True, storage_wording_current=True),
        False,
        None,
    ),
    (
        "off-for-storage-op",
        dict(items_accepted=True, storage_on=False, storage_wording_current=True),
        True,
        "storage_off",
    ),
    (
        "off-for-other-op",
        dict(items_accepted=True, storage_on=False, storage_wording_current=True),
        False,
        None,
    ),
    (
        "storage-wording-changed",
        dict(items_accepted=True, storage_on=True, storage_wording_current=False),
        False,
        "consent_required",
    ),
    (
        "off-and-wording-changed",
        dict(items_accepted=True, storage_on=False, storage_wording_current=False),
        True,
        "consent_required",
    ),
    (
        "item-wording-changed-while-off",
        dict(items_accepted=False, storage_on=False, storage_wording_current=True),
        True,
        "consent_required",
    ),
]


@pytest.mark.parametrize(
    "state, needs_storage, expected",
    [(s, n, e) for _, s, n, e in GATE],
    ids=[c for c, _, _, _ in GATE],
)
def test_T3_F01_AC01_consent_gate(
    state: dict[str, Any], needs_storage: bool, expected: str | None
) -> None:
    from app.consent import refusal

    assert refusal(**state, needs_storage=needs_storage) == expected


def test_T3_storage_off_only_ever_means_chosen_off() -> None:
    """`storage_off` is never the answer before a choice, whatever else holds."""
    from app.consent import refusal

    for items in (True, False):
        for current in (True, False):
            for needs in (True, False):
                result = refusal(
                    items_accepted=items,
                    storage_on=None,
                    storage_wording_current=current,
                    needs_storage=needs,
                )
                assert result == "consent_required"


# --- 2. The bundled wording --------------------------------------------------

BUNDLE = BACKEND / "app" / "consent" / "wording.json"


def _bundle() -> dict[str, Any]:
    return dict(json.loads(BUNDLE.read_text(encoding="utf-8")))


def test_T3_bundle_holds_every_contract_item_and_both_storage_lists() -> None:
    from app.consent import bundled_wording

    keys = contract()["components"]["schemas"]["ConsentItemKey"]["enum"]
    assert keys == ITEM_KEYS
    wording = bundled_wording()
    assert list(wording.items) == ITEM_KEYS
    assert len(wording.on) >= 1 and len(wording.off) >= 1


def test_T3_bundle_is_placeholder_copy_with_SR18_metadata() -> None:
    """Every text is a `[POLICY_COPY: ...]` marker with unapproved
    placeholder metadata, as the web client's register (web/src/copy)."""
    from app.consent import bundled_wording

    bundle = _bundle()
    entries = {entry["assetId"]: entry for entry in bundle["copy"]}
    for entry in entries.values():
        assert entry["type"] == "POLICY_COPY"
        assert entry["text"] == f"[POLICY_COPY: {entry['assetId']}]"
        assert MARKER.match(entry["text"])
        assert entry["contentHash"] == "sha256:" + sha256_hex(entry["text"])
        assert entry["placeholder"] is True
        assert entry["synthetic"] is False
        assert isinstance(entry["version"], int) and entry["version"] >= 1
        assert entry["approval"] == {
            "state": "unapproved",
            "approverRole": None,
            "approverStaffId": None,
            "approvedAt": None,
        }
    wording = bundled_wording()
    assert set(bundle["items"]) == set(ITEM_KEYS)
    for key in ITEM_KEYS:
        assert wording.items[key] == entries[bundle["items"][key]]["text"]
    assert list(wording.on) == [entries[a]["text"] for a in bundle["storage"]["on"]]
    assert list(wording.off) == [entries[a]["text"] for a in bundle["storage"]["off"]]


def test_T3_F01_AC13_storage_off_words_never_say_nothing_kept_or_anonymous() -> None:
    from app.consent import bundled_wording

    for line in bundled_wording().off:
        assert "nothing is kept" not in line.lower()
        assert "anonymous" not in line.lower()


# --- 3. Recording (database) -------------------------------------------------


@pytest.fixture(scope="module")
def login() -> Any:
    with service_login() as conninfo:
        yield conninfo


@pytest.fixture
def api(login: str) -> Any:
    return client(database=database(login))


def started(api: Any) -> Parent:
    parent = Parent(api)
    assert parent.create().status_code == 201
    return parent


def items_of(consent: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["key"]: item for item in consent["items"]}


def stored_items(parent: Parent) -> list[tuple[str, str]]:
    rows = admin_rows(
        """SELECT item_key, encode(text_version, 'hex') FROM family.consent_item
           WHERE family_id = %s ORDER BY item_key, accepted_at""",
        (family_of(parent.subject),),
    )
    return [(str(k), str(v)) for k, v in rows]


def stored_choices(parent: Parent) -> list[tuple[int, bool, str, bool]]:
    rows = admin_rows(
        """SELECT version, storage_on, encode(wording_version, 'hex'), superseded_at IS NULL
           FROM family.consent WHERE family_id = %s ORDER BY version""",
        (family_of(parent.subject),),
    )
    return [(int(v), bool(o), str(w), bool(c)) for v, o, w, c in rows]


@pytest.mark.database
def test_T3_consent_view_before_any_agreement(api: Any) -> None:
    from app.consent import bundled_wording

    parent = started(api)
    consent = parent.consent()
    wording = bundled_wording()
    assert [item["key"] for item in consent["items"]] == ITEM_KEYS
    for item in consent["items"]:
        assert item["text"] == wording.items[item["key"]]
        assert item["text_version"] == sha256_hex(item["text"])
        assert item["accepted_at"] is None
        assert item.get("first_accepted_at") is None
    storage = consent["storage_wording"]
    assert storage["on"] == list(wording.on)
    assert storage["off"] == list(wording.off)
    assert storage["raw_text_period"] == "P365D"
    assert storage["text_version"] == storage_text_version(
        storage["on"], storage["off"], storage["raw_text_period"]
    )
    # F01-AC02: neither choice is preselected.
    assert consent["storage"] == {"storage_on": None, "version": None, "chosen_at": None}
    assert parent.session()["storage_on"] is None


@pytest.mark.database
def test_T3_F01_AC01_storage_before_the_items_is_consent_required(api: Any) -> None:
    parent = started(api)
    assert_error(parent.choose(True), 403, "not_allowed", "consent_required")
    assert parent.accept(ITEM_KEYS[:2]).status_code == 200
    assert_error(parent.choose(True), 403, "not_allowed", "consent_required")
    assert stored_choices(parent) == []


@pytest.mark.database
def test_T3_accepting_every_item_records_each_with_its_version(api: Any) -> None:
    parent = started(api)
    shown = items_of(parent.consent())
    response = parent.accept()
    assert response.status_code == 200, response.text
    assert_schema(response.json(), "Consent")
    after = items_of(response.json())
    for key in ITEM_KEYS:
        assert after[key]["accepted_at"] is not None
        assert after[key]["first_accepted_at"] == after[key]["accepted_at"]
    assert stored_items(parent) == sorted((k, shown[k]["text_version"]) for k in ITEM_KEYS)
    assert parent.session()["next_step"] == "storage"


@pytest.mark.database
def test_T3_some_items_only_keeps_the_consent_step(api: Any) -> None:
    parent = started(api)
    assert parent.accept(["adult_caregiver"]).status_code == 200
    assert parent.session()["next_step"] == "consent"
    assert parent.accept(["provider_notice", "not_medical"]).status_code == 200
    assert parent.session()["next_step"] == "storage"


@pytest.mark.database
def test_T3_changed_item_text_is_409_and_nothing_is_recorded(api: Any) -> None:
    parent = started(api)
    response = parent.accept(versions={"provider_notice": STALE})
    body = assert_error(response, 409, "conflict", "text_changed")
    assert [f["field"] for f in body["fields"]] == ["provider_notice"]
    assert stored_items(parent) == []
    assert all(item["accepted_at"] is None for item in parent.consent()["items"])


@pytest.mark.database
def test_T3_accepting_the_same_version_again_changes_nothing(api: Any) -> None:
    parent = started(api)
    first = items_of(parent.accept().json())
    rows = stored_items(parent)
    parent.sign_in_again()
    again = parent.accept()
    assert again.status_code == 200
    assert items_of(again.json()) == first
    assert stored_items(parent) == rows


@pytest.mark.database
def test_T3_items_need_an_account(api: Any) -> None:
    parent = Parent(api)
    body = {"items": [{"key": "adult_caregiver", "text_version": STALE}]}
    assert_error(
        parent.call("POST", "/api/consent/items", body), 403, "not_allowed", "account_required"
    )


@pytest.mark.database
def test_T3_first_storage_choice_on(api: Any) -> None:
    parent = started(api)
    parent.accept()
    wording = parent.consent()["storage_wording"]["text_version"]
    response = parent.choose(True)
    assert response.status_code == 200, response.text
    assert_schema(response.json(), "Consent")
    storage = response.json()["storage"]
    assert storage["storage_on"] is True and storage["version"] == 1
    assert storage["chosen_at"] is not None
    session = parent.session()
    assert session["storage_on"] is True
    assert session["next_step"] == "preferences"
    assert stored_choices(parent) == [(1, True, wording, True)]


@pytest.mark.database
def test_T3_off_and_on_again_under_the_same_wording_are_both_recorded(api: Any) -> None:
    """Each choice carries its own wording version; turning saving off
    deletes nothing (D10, for building) and pauses the app."""
    parent = started(api)
    parent.accept()
    wording = parent.consent()["storage_wording"]["text_version"]
    items_before = stored_items(parent)
    assert parent.choose(True, None).json()["storage"]["version"] == 1
    off = parent.choose(False, 1)
    assert off.status_code == 200, off.text
    assert off.json()["storage"] == {
        "storage_on": False,
        "version": 2,
        "chosen_at": off.json()["storage"]["chosen_at"],
    }
    session = parent.session()
    assert session["storage_on"] is False
    assert session["next_step"] == "preferences"  # never `child` while off
    assert stored_items(parent) == items_before
    assert parent.choose(True, 2).json()["storage"]["version"] == 3
    assert stored_choices(parent) == [
        (1, True, wording, False),
        (2, False, wording, False),
        (3, True, wording, True),
    ]


@pytest.mark.database
@pytest.mark.parametrize("sent", [None, 1], ids=["first-choice-again", "older-version"])
def test_T3_stale_consent_version_is_409_and_nothing_is_recorded(
    api: Any, sent: int | None
) -> None:
    parent = started(api)
    parent.accept()
    parent.choose(True, None)
    parent.choose(False, 1)
    before = stored_choices(parent)
    assert_error(parent.choose(True, sent), 409, "conflict", "stale_version")
    assert stored_choices(parent) == before


@pytest.mark.database
def test_T3_version_ahead_of_the_record_is_409(api: Any) -> None:
    parent = started(api)
    parent.accept()
    assert_error(parent.choose(True, 1), 409, "conflict", "stale_version")
    assert stored_choices(parent) == []


@pytest.mark.database
def test_T3_changed_storage_wording_is_409_and_nothing_is_recorded(api: Any) -> None:
    parent = started(api)
    parent.accept()
    assert_error(parent.choose(True, None, STALE), 409, "conflict", "text_changed")
    assert stored_choices(parent) == []
    assert parent.session()["next_step"] == "storage"


@pytest.mark.database
def test_T3_F01_AC06_resumes_at_storage_without_asking_consent_again(api: Any) -> None:
    parent = started(api)
    parent.accept()
    parent.sign_in_again()  # closed the tab; signs in again later
    session = parent.session()
    assert session["next_step"] == "storage"
    assert all(item["accepted_at"] for item in parent.consent()["items"])


@pytest.mark.database
def test_T3_F01_AC09_failed_storage_save_leaves_the_step_not_done(api: Any) -> None:
    parent = started(api)
    parent.accept()
    wording = parent.consent()["storage_wording"]["text_version"]
    down = parent.with_api(client(database=unreachable()))
    assert_error(down.choose(True, None, wording), 503, "storage_unavailable")
    assert parent.session()["next_step"] == "storage"
    assert stored_choices(parent) == []


@pytest.mark.database
def test_T3_F01_AC03_AC13_storage_words_are_the_bundled_ones(api: Any) -> None:
    """One explanation of the storage choice, the same words wherever shown."""
    from app.consent import bundled_wording

    parent = started(api)
    wording = parent.consent()["storage_wording"]
    assert wording["off"] == list(bundled_wording().off)
    for line in wording["off"]:
        assert "nothing is kept" not in line.lower() and "anonymous" not in line.lower()


# --- 4. A changed wording (database) -----------------------------------------


def _changed(**parts: Any) -> Any:
    """The bundled wording with some parts replaced by other placeholder markers."""
    from app.consent import Wording, bundled_wording

    base = bundled_wording()
    items = dict(base.items)
    items.update(parts.get("items", {}))
    return Wording(items=items, on=parts.get("on", base.on), off=parts.get("off", base.off))


@pytest.mark.database
def test_T3_changed_item_wording_asks_again_and_keeps_history(login: str, api: Any) -> None:
    parent = started(api)
    first = items_of(parent.accept().json())
    parent.choose(True)
    rows = stored_items(parent)
    choices = stored_choices(parent)

    changed = parent.with_api(
        client(
            database=database(login),
            wording=_changed(items={"provider_notice": "[POLICY_COPY: PROVIDER_NOTICE_V2]"}),
        )
    )
    session = changed.session()
    assert session["next_step"] == "consent"
    view = items_of(changed.consent())
    notice = view["provider_notice"]
    assert notice["text_version"] == sha256_hex("[POLICY_COPY: PROVIDER_NOTICE_V2]")
    assert notice["accepted_at"] is None
    assert notice["first_accepted_at"] == first["provider_notice"]["first_accepted_at"]
    assert view["adult_caregiver"]["accepted_at"] == first["adult_caregiver"]["accepted_at"]
    # Nothing deleted: every earlier agreement and choice is still there.
    assert stored_items(changed) == rows
    assert stored_choices(changed) == choices

    assert changed.accept(["provider_notice"]).status_code == 200
    again = items_of(changed.consent())["provider_notice"]
    assert again["accepted_at"] is not None
    assert again["first_accepted_at"] == first["provider_notice"]["first_accepted_at"]
    assert len(stored_items(changed)) == len(rows) + 1
    assert set(rows) <= set(stored_items(changed))
    assert changed.session()["next_step"] == "preferences"


@pytest.mark.database
def test_T3_changed_item_wording_refuses_the_old_version(login: str, api: Any) -> None:
    parent = started(api)
    old = items_of(parent.consent())["not_medical"]["text_version"]
    changed = parent.with_api(
        client(
            database=database(login),
            wording=_changed(items={"not_medical": "[POLICY_COPY: NOT_MEDICAL_V2]"}),
        )
    )
    body = assert_error(
        changed.accept(versions={"not_medical": old}), 409, "conflict", "text_changed"
    )
    assert [f["field"] for f in body["fields"]] == ["not_medical"]
    assert stored_items(changed) == []


@pytest.mark.database
def test_T3_changed_storage_wording_asks_for_the_choice_again(login: str, api: Any) -> None:
    parent = started(api)
    parent.accept()
    parent.choose(False)
    choices = stored_choices(parent)
    changed = parent.with_api(
        client(database=database(login), wording=_changed(off=("[POLICY_COPY: STORAGE_OFF_V2]",)))
    )
    session = changed.session()
    assert session["next_step"] == "storage"
    consent = changed.consent()
    assert consent["storage"]["storage_on"] is False and consent["storage"]["version"] == 1
    new_wording = consent["storage_wording"]["text_version"]
    assert new_wording != choices[0][2]
    assert stored_choices(changed) == choices  # nothing deleted

    confirmed = changed.choose(False, 1, new_wording)
    assert confirmed.status_code == 200, confirmed.text
    assert stored_choices(changed) == [
        (1, False, choices[0][2], False),
        (2, False, new_wording, True),
    ]
    assert changed.session()["next_step"] == "preferences"


@pytest.mark.database
def test_T3_new_keeping_period_is_a_new_storage_wording(login: str, api: Any) -> None:
    """The keeping period is part of the wording (contract StorageWording)."""
    parent = started(api)
    parent.accept()
    parent.choose(True)
    longer = parent.with_api(client(database=database(login), P_RETENTION_RAW_TEXT="P400D"))
    wording = longer.consent()["storage_wording"]
    assert wording["raw_text_period"] == "P400D"
    assert wording["text_version"] == storage_text_version(wording["on"], wording["off"], "P400D")
    assert longer.session()["next_step"] == "storage"


# --- 5. Saving off without accepting changed wording (database) --------------


def _item_changed(login: str, parent: Parent) -> Parent:
    wording = _changed(items={"provider_notice": "[POLICY_COPY: PROVIDER_NOTICE_V2]"})
    return parent.with_api(client(database=database(login), wording=wording))


@pytest.mark.database
def test_T3_off_allowed_after_an_item_wording_changed_and_on_refused(login: str, api: Any) -> None:
    parent = started(api)
    parent.accept()
    parent.choose(True)
    items = stored_items(parent)
    first = stored_choices(parent)
    changed = _item_changed(login, parent)
    assert changed.session()["next_step"] == "consent"
    wording = changed.consent()["storage_wording"]["text_version"]

    off = changed.choose(False, 1, wording)
    assert off.status_code == 200, off.text
    assert_schema(off.json(), "Consent")
    assert off.json()["storage"]["storage_on"] is False
    assert stored_choices(changed) == [
        (1, True, first[0][2], False),
        (2, False, wording, True),
    ]
    # Nothing deleted, and the changed item still waits for agreement.
    assert stored_items(changed) == items
    assert changed.session()["next_step"] == "consent"

    assert_error(changed.choose(True, 2, wording), 403, "not_allowed", "consent_required")
    assert len(stored_choices(changed)) == 2
    assert changed.accept(["provider_notice"]).status_code == 200
    assert changed.choose(True, 2, wording).status_code == 200


@pytest.mark.database
def test_T3_off_after_changes_still_needs_the_current_storage_wording(login: str, api: Any) -> None:
    parent = started(api)
    parent.accept()
    parent.choose(True)
    changed = _item_changed(login, parent)
    assert_error(changed.choose(False, 1, STALE), 409, "conflict", "text_changed")
    assert len(stored_choices(changed)) == 1


@pytest.mark.database
@pytest.mark.parametrize("accepted", [[], ITEM_KEYS[:2]], ids=["none", "some"])
def test_T3_off_refused_for_a_parent_who_never_accepted(
    login: str, api: Any, accepted: list[str]
) -> None:
    parent = started(api)
    if accepted:
        assert parent.accept(accepted).status_code == 200
    for who in (parent, _item_changed(login, parent)):
        assert_error(who.choose(False), 403, "not_allowed", "consent_required")
    assert stored_choices(parent) == []


# --- 6. Two storage choices at the same moment (database) --------------------


@pytest.mark.database
@pytest.mark.parametrize("read", [None, 1], ids=["first-choice", "later-choice"])
def test_T3_two_storage_choices_at_once_record_one(api: Any, read: int | None) -> None:
    """A held lock lets both requests read the same version and stops their
    writes until both are waiting."""
    from tests.t2_support import connect

    parent = started(api)
    parent.accept()
    wording = parent.consent()["storage_wording"]["text_version"]
    if read is not None:
        assert parent.choose(True, None, wording).status_code == 200
    results: list[Any] = []

    def choose(storage_on: bool) -> None:
        results.append(parent.with_api(api).choose(storage_on, read, wording))

    threads = [threading.Thread(target=choose, args=(on,)) for on in (True, False)]
    baseline = lock_waiters()
    with connect() as db, db.transaction():
        db.execute("LOCK TABLE family.consent IN EXCLUSIVE MODE")
        for thread in threads:
            thread.start()
        wait_until(lambda: lock_waiters() >= baseline + 2)
    for thread in threads:
        thread.join(30)
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    assert_error(next(r for r in results if r.status_code == 409), 409, "conflict", "stale_version")
    choices = stored_choices(parent)
    assert [c[0] for c in choices] == list(range(1, (read or 0) + 2))
    assert [c[3] for c in choices].count(True) == 1
