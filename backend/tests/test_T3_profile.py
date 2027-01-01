"""T3 PR 3: settings, onboarding steps and child profiles (F01-S04, S05, S08,
S09; contract getSettings, putSettings, skipOnboardingStep, listChildren,
createChild, updateChild; schema.md "T3 additions"). Synthetic data only.

Test names carry the F01 id they prove where there is one. Sections:
1. Settings the service needs (P_PILOT_COUNTRIES, D01). No database.
2. Pure rules: nicknames and age cover. No database.
3. The HTTP answers that come before the database. No database.
4. The saving gate on every family-data operation.
5. Settings and onboarding (database).
6. Children (database).
7. Logs (SR-21).

The seams these tests use, built in phase 2 (module `app.children`, pure rules
and the recheck hook; the routes call them as `children.<name>`, so a test can
replace them):
- `tidy_alias(text, max_chars) -> str | None`: the NFC nickname to store, or
  None when it is refused;
- `age_months(birth_year, birth_month, today) -> int`: completed months;
- `coverage(months, *, band_5_8, band_9_11, band_12_15)`: "covered",
  "not_covered_yet", "out_of_cohort", or None for under 5;
- `recheck_band(tx, child_id)`: F01-AC10's hook, called inside the saving
  transaction when an edit moves a child to another band. Plans and goals
  arrive later, so it has nothing to recheck yet.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from tests.support import BACKEND
from tests.t3_support import (
    CANARY,
    Parent,
    Untouchable,
    admin_rows,
    assert_error,
    assert_schema,
    bearer,
    client,
    contract,
    database,
    family_of,
    lock_waiters,
    service_login,
    t3_env,
    token,
    unreachable,
    wait_until,
)

ZONE = "Asia/Karachi"
# tests/config/test.env: synthetic pilot countries. DECISION_PENDING: D01
PILOT = ["NZ", "IE"]
OUTSIDE_PILOT = "PK"
HOURS = {"start": "09:00", "end": "20:00"}
# For requests whose date needs no database: always a child of about 8.
EIGHT = date.today().year - 8

# --- the new operations ------------------------------------------------------

EXEMPT = {
    "getHealth",
    "getSession",
    "createAccount",
    "getConsent",
    "acceptConsentItems",
    "chooseStorage",
}
# operationId -> (access rule, needs saving on), as the contract says.
# "current": every item and the storage wording in their current versions.
# "ever": every required item accepted once, in any version (Settings).
GATE: dict[str, tuple[str, bool]] = {
    "getSettings": ("ever", False),
    "putSettings": ("ever", False),
    "skipOnboardingStep": ("current", False),
    "listChildren": ("current", False),
    "createChild": ("current", True),  # decision J
    "updateChild": ("current", False),  # decision J
}

SETTINGS_BODY: dict[str, Any] = {
    "country": None,
    "checkins_on": True,
    "prompt_hours": HOURS,
    "time_zone": ZONE,
    "version": 1,
}


def sample_request(operation: str) -> tuple[str, str, dict[str, Any] | None]:
    """A well-formed request for each gated operation."""
    child = {"id": str(uuid4()), "alias": "Bee", "birth_year": EIGHT, "birth_month": 3}
    return {
        "getSettings": ("GET", "/api/settings", None),
        "putSettings": ("PUT", "/api/settings", SETTINGS_BODY),
        "skipOnboardingStep": ("POST", "/api/onboarding/skip", {"step": "preferences"}),
        "listChildren": ("GET", "/api/children", None),
        "createChild": ("POST", "/api/children", child),
        "updateChild": ("PATCH", f"/api/children/{uuid4()}", {"version": 1, "alias": "Bee"}),
    }[operation]


NEW_OPS = list(GATE)


def _contract_operations() -> dict[str, dict[str, Any]]:
    return {
        op["operationId"]: op
        for item in contract()["paths"].values()
        for method, op in item.items()
        if method in {"get", "put", "post", "delete", "patch"}
    }


# --- 1. Settings the service needs -------------------------------------------


def _problems(env: dict[str, str]) -> list[tuple[str, str, str]]:
    from app.core.config import ConfigError, load_settings

    try:
        load_settings(env, warn=lambda *args, **fields: None)
    except ConfigError as error:
        return [(p.setting, p.kind, p.rule) for p in error.problems]
    return []


def test_T3_pilot_countries_is_a_known_required_setting() -> None:
    from app.core.config import ALL_SETTINGS

    assert "P_PILOT_COUNTRIES" in ALL_SETTINGS
    assert _problems(t3_env()) == []


@pytest.mark.parametrize("value", [None, ""], ids=["absent", "empty"])
def test_T3_F01_A04_missing_pilot_countries_stops_the_start(value: str | None) -> None:
    env = t3_env()
    if value is None:
        env.pop("P_PILOT_COUNTRIES", None)
    else:
        env["P_PILOT_COUNTRIES"] = value
    problems = _problems(env)
    assert [(s, k) for s, k, _ in problems] == [("P_PILOT_COUNTRIES", "missing")], problems
    assert problems[0][2]


@pytest.mark.parametrize(
    "value", ["nz", "NZL", "New Zealand", "NZ IE", "NZ,", "NZ,,IE", "NZ;IE", CANARY]
)
def test_T3_F01_A04_bad_pilot_countries_stops_the_start(value: str) -> None:
    problems = _problems(t3_env(P_PILOT_COUNTRIES=value))
    assert [s for s, _, _ in problems] == ["P_PILOT_COUNTRIES"], problems
    assert problems[0][1] in {"unparseable", "out_of_range"}
    assert problems[0][2] and CANARY not in repr(problems)


@pytest.mark.parametrize("value", ["UK", "ZZ", "NZ,UK"])
def test_T3_F01_A04_well_formed_but_unknown_country_stops_the_start(value: str) -> None:
    """Review of PR 3, m2: only ISO 3166-1 codes the app knows."""
    problems = _problems(t3_env(P_PILOT_COUNTRIES=value))
    assert [(s, k) for s, k, _ in problems] == [("P_PILOT_COUNTRIES", "out_of_range")], problems


def test_T3_pilot_countries_is_listed_for_deployment() -> None:
    render = (BACKEND.parent / "render.yaml").read_text(encoding="utf-8")
    assert re.search(r"- key: P_PILOT_COUNTRIES\s*\n\s*sync: false", render)
    operations = (BACKEND / "OPERATIONS.md").read_text(encoding="utf-8")
    assert "P_PILOT_COUNTRIES" in operations


# --- 2. Pure rules -----------------------------------------------------------

ACCEPTED_ALIASES = [
    "Bee",
    "B",
    "Mary Jane",
    "Mary-Jane",
    "O'Neil",
    "O\u2019Neil",
    "Zo\u00eb",
    "\u0141ukasz",
    "\u0639\u0627\u0626\u0634\u06c1",  # Urdu
    "\u092a\u094d\u0930\u093f\u092f\u093e",  # Devanagari, with marks
    "\u5c0f\u660e",
    "R2 D2",
    "\u0663",  # an Arabic-Indic digit
    "\U00020000",  # a letter outside the basic plane: one character
    "b" * 40,
]

REFUSED_ALIASES: list[tuple[str, str]] = [
    ("empty", ""),
    ("one-space", " "),
    ("only-spaces", "   "),
    ("no-break-space", "Bee\u00a0Ann"),
    ("em-space", "Bee\u2003Ann"),
    ("ideographic-space", "Bee\u3000Ann"),
    ("tab", "Bee\tAnn"),
    ("line-feed", "Bee\nAnn"),
    ("carriage-return", "Bee\r\nAnn"),
    ("trailing-newline", "Bee\n"),
    ("nul", "Bee\u0000"),
    ("delete", "Bee\u007f"),
    ("next-line", "Bee\u0085"),
    ("zero-width-space", "B\u200bee"),
    ("zero-width-joiner", "B\u200dee"),
    ("byte-order-mark", "\ufeffBee"),
    ("right-to-left-override", "Bee\u202e"),
    ("soft-hyphen", "B\u00adee"),
    ("private-use", "Bee\ue000"),
    ("unassigned", "Bee\u0378"),
    ("noncharacter", "Bee\uffff"),
    ("line-separator", "Bee\u2028Ann"),
    ("paragraph-separator", "Bee\u2029Ann"),
    ("variation-selector-16", "Bee\ufe0f"),
    ("variation-selector-1", "Bee\ufe00"),
    ("variation-selector-supplement", "Bee\U000e0100"),
    ("mongolian-variation-selector", "Bee\u180b"),
    ("markup", "<b>Bee</b>"),
    ("exclamation", "Bee!"),
    ("underscore", "Bee_Ann"),
    ("full-stop", "Dr. Bee"),
    ("at-sign", "bee@hive"),
    ("emoji", "\U0001f41d"),
    # Review of PR 3, m1: marks that show nothing, alone or hidden in a name
    ("khmer-inherent-aq", "\u17b4"),
    ("khmer-inherent-aq-inside", "B\u17b4ee"),
    ("khmer-inherent-aa", "Bee\u17b5"),
    ("khitan-filler", "\U00016fe4"),
    ("lone-combining-mark", "\u0301"),
    ("only-marks", "\u0301\u0308"),
    ("mark-between-spaces", " \u0301 "),
    ("too-long", "b" * 41),
]


@pytest.mark.parametrize("alias", ACCEPTED_ALIASES, ids=[ascii(a) for a in ACCEPTED_ALIASES])
def test_T3_F01_AC11_nickname_accepted(alias: str) -> None:
    from app import children

    assert children.tidy_alias(alias, 40) == alias


@pytest.mark.parametrize(
    "alias", [a for _, a in REFUSED_ALIASES], ids=[n for n, _ in REFUSED_ALIASES]
)
def test_T3_F01_AC11_nickname_refused(alias: str) -> None:
    from app import children

    assert children.tidy_alias(alias, 40) is None


# The contract's Alias: stored "NFC, trimmed, single spaces". Ordinary spaces
# (U+0020) at the ends or in a row are tidied, not refused; any other space is.
TIDIED_ALIASES = [
    (" Bee", "Bee"),
    ("Bee ", "Bee"),
    ("Bee  Ann", "Bee Ann"),
    ("  Mary   Jane  ", "Mary Jane"),
    ("b" * 40 + "  ", "b" * 40),
]


@pytest.mark.parametrize("alias, stored", TIDIED_ALIASES, ids=[ascii(a) for a, _ in TIDIED_ALIASES])
def test_T3_F01_AC11_ordinary_spaces_are_tidied(alias: str, stored: str) -> None:
    from app import children

    assert children.tidy_alias(alias, 40) == stored


def test_T3_F01_AC11_nickname_is_normalised_then_counted() -> None:
    from app import children

    decomposed = unicodedata.normalize("NFD", "\u00e9" * 40)
    assert len(decomposed) == 80
    assert children.tidy_alias(decomposed, 40) == "\u00e9" * 40
    assert children.tidy_alias("Bee", 3) == "Bee"
    assert children.tidy_alias("Bees", 3) is None


@pytest.mark.parametrize(
    "birth, today, months",
    [
        ((2021, 3), date(2026, 3, 1), 60),
        ((2021, 3), date(2026, 2, 28), 59),
        ((2010, 12), date(2026, 12, 31), 192),
        ((2011, 1), date(2026, 12, 31), 191),
        ((2026, 12), date(2026, 12, 1), 0),
        ((2027, 1), date(2026, 12, 1), -1),
    ],
)
def test_T3_F01_A02_age_in_completed_months(
    birth: tuple[int, int], today: date, months: int
) -> None:
    from app import children

    assert children.age_months(*birth, today) == months


@pytest.mark.parametrize(
    "months, switches, expected",
    [
        (-1, (True, True, True), None),
        (59, (True, True, True), None),
        (60, (True, False, False), "covered"),
        (107, (True, False, False), "covered"),
        (107, (False, True, True), "not_covered_yet"),
        (108, (False, True, False), "covered"),
        (143, (False, True, False), "covered"),
        (143, (True, False, True), "not_covered_yet"),
        (144, (False, False, True), "covered"),
        (191, (False, False, True), "covered"),
        (191, (True, True, False), "not_covered_yet"),
        (192, (True, True, True), "out_of_cohort"),
        (600, (False, False, False), "out_of_cohort"),
    ],
)
def test_T3_F01_A03_cover_by_age_and_band(
    months: int, switches: tuple[bool, bool, bool], expected: str | None
) -> None:
    from app import children

    five, nine, twelve = switches
    got = children.coverage(months, band_5_8=five, band_9_11=nine, band_12_15=twelve)
    assert got == expected


def test_T3_saved_child_reading_59_months_stays_covered() -> None:
    """Review of PR 3, m2: a child saved at 5 can read as 59 months after the
    family's time zone changes at the turn of a month. It was 5 when saved,
    so it is shown as covered, never as a child under 5."""
    from app.profile_routes import _child_view
    from app.records.children import Child
    from app.services import Services
    from tests.t3_support import Keys
    from tests.t3_support import settings as t3_settings

    services = Services.from_settings(
        t3_settings(), fetch_keys=Keys().fetch, database=Untouchable()
    )
    view = _child_view(services, Child(uuid4(), "Bee", 2021, 3, 1), date(2026, 2, 28))
    assert view["coverage"] == "covered"


# --- 3. Answers that come before the database --------------------------------


def test_T3_the_operations_are_built() -> None:
    operations = _contract_operations()
    for name in NEW_OPS:
        assert "x-status" not in operations[name] and "x-task" not in operations[name], name


# Staff identities are disjoint from families. Pin every staff operation
# explicitly and exercise its separate gate in test_t4_staff.py.
STAFF_ONLY = {
    "changeDraftAccess",
    "createCard",
    "createReviewAsset",
    "getCardVersion",
    "getCreation",
    "getDraftAccess",
    "getReviewAsset",
    "getSourceUses",
    "getStaffSession",
    "listAuthorCatalog",
    "listCards",
    "listReviewAssets",
    "restrictSource",
    "saveCardDraft",
    "saveReviewDraft",
    "stopCardRights",
    "transitionCard",
    "transitionReviewAsset",
}


def test_T3_every_family_data_operation_is_in_the_gate_table() -> None:
    """A new operation must be added to GATE (and so proved below) or to the
    exempt list here."""
    built_or_due = {
        name
        for name, op in _contract_operations().items()
        if op.get("x-status") != "planned" or op.get("x-task") == "T3 PR 3"
    }
    assert built_or_due - EXEMPT == set(GATE) | STAFF_ONLY


def test_T3_every_served_family_data_route_is_in_the_gate_table() -> None:
    from fastapi.routing import APIRoute

    from app.api import create_app

    served = {r.operation_id for r in create_app().routes if isinstance(r, APIRoute)}
    assert served - EXEMPT == set(GATE) | STAFF_ONLY
    assert {
        r.operation_id
        for r in create_app().routes
        if isinstance(r, APIRoute) and r.path.startswith("/api/admin/")
    } == STAFF_ONLY


@pytest.mark.parametrize("operation", NEW_OPS)
def test_T3_no_token_is_401_before_any_database_work(operation: str) -> None:
    db = Untouchable()
    method, path, body = sample_request(operation)
    response = client(database=db).request(method, path, json=body)
    assert_error(response, 401, "not_signed_in")
    assert not db.touched


@pytest.mark.parametrize("operation", NEW_OPS)
def test_T3_database_down_is_503(operation: str) -> None:
    method, path, body = sample_request(operation)
    api = client(database=unreachable())
    response = api.request(method, path, json=body, headers=bearer(token()))
    assert_error(response, 503, "storage_unavailable")


CHILD = {"id": "5d4f0c52-9d3d-4f0e-9f57-3a1f4f7a2b10", "alias": "Bee"}
CHILD |= {"birth_year": EIGHT, "birth_month": 3}

BAD_BODIES: list[tuple[str, str, str, Any]] = [
    ("child-extra-school", "POST", "/api/children", CHILD | {"school": "x"}),
    ("child-extra-photo", "POST", "/api/children", CHILD | {"photo": "x"}),
    ("child-no-id", "POST", "/api/children", {k: v for k, v in CHILD.items() if k != "id"}),
    (
        "child-no-month",
        "POST",
        "/api/children",
        {k: CHILD[k] for k in ("id", "alias", "birth_year")},
    ),
    ("child-bad-id", "POST", "/api/children", CHILD | {"id": "1"}),
    ("child-month-0", "POST", "/api/children", CHILD | {"birth_month": 0}),
    ("child-month-13", "POST", "/api/children", CHILD | {"birth_month": 13}),
    ("child-year-text", "POST", "/api/children", CHILD | {"birth_year": "2018"}),
    ("child-year-true", "POST", "/api/children", CHILD | {"birth_year": True}),
    ("child-alias-null", "POST", "/api/children", CHILD | {"alias": None}),
    ("patch-only-version", "PATCH", f"/api/children/{CHILD['id']}", {"version": 1}),
    ("patch-no-version", "PATCH", f"/api/children/{CHILD['id']}", {"alias": "Bee"}),
    ("patch-version-0", "PATCH", f"/api/children/{CHILD['id']}", {"version": 0, "alias": "Bee"}),
    ("patch-null", "PATCH", f"/api/children/{CHILD['id']}", {"version": 1, "alias": None}),
    ("patch-new-id", "PATCH", f"/api/children/{CHILD['id']}", {"version": 1, "id": CHILD["id"]}),
    ("skip-unknown", "POST", "/api/onboarding/skip", {"step": "storage"}),
    ("skip-empty", "POST", "/api/onboarding/skip", {}),
    ("settings-lower-country", "PUT", "/api/settings", SETTINGS_BODY | {"country": "nz"}),
    ("settings-long-country", "PUT", "/api/settings", SETTINGS_BODY | {"country": "NZL"}),
    (
        "settings-bad-hour",
        "PUT",
        "/api/settings",
        SETTINGS_BODY | {"prompt_hours": {"start": "9:00", "end": "20:00"}},
    ),
    (
        "settings-hour-24",
        "PUT",
        "/api/settings",
        SETTINGS_BODY | {"prompt_hours": {"start": "09:00", "end": "24:00"}},
    ),
    (
        "settings-no-country",
        "PUT",
        "/api/settings",
        {k: v for k, v in SETTINGS_BODY.items() if k != "country"},
    ),
    ("settings-extra", "PUT", "/api/settings", SETTINGS_BODY | {"household": 1}),
    ("settings-checkins-text", "PUT", "/api/settings", SETTINGS_BODY | {"checkins_on": "yes"}),
]


@pytest.mark.parametrize(
    "method, path, body", [c[1:] for c in BAD_BODIES], ids=[c[0] for c in BAD_BODIES]
)
def test_T3_F01_AC08_invalid_body_is_400_before_any_database_work(
    method: str, path: str, body: Any
) -> None:
    db = Untouchable()
    response = client(database=db).request(method, path, json=body, headers=bearer(token()))
    assert_error(response, 400, "invalid_input")
    assert not db.touched


@pytest.mark.parametrize("limit", ["0", "101", "-1", "ten"])
def test_T3_list_limit_out_of_range_is_400(limit: str) -> None:
    response = client().get(f"/api/children?limit={limit}", headers=bearer(token()))
    assert_error(response, 400, "invalid_input")


def test_T3_F01_AC08_child_form_is_exactly_three_facts() -> None:
    """The nickname, birth year and birth month; the id only makes a retry safe."""
    schema = contract()["components"]["schemas"]["ChildCreate"]
    assert set(schema["properties"]) == {"id", "alias", "birth_year", "birth_month"}
    assert schema["additionalProperties"] is False


# --- database helpers --------------------------------------------------------


@pytest.fixture(scope="module")
def login() -> Any:
    with service_login() as conninfo:
        yield conninfo


@pytest.fixture
def api(login: str) -> Any:
    return client(database=database(login))


def account(api: Any, zone: str = ZONE) -> Parent:
    parent = Parent(api)
    assert parent.create(zone).status_code == 201
    return parent


def onboarded(api: Any, zone: str = ZONE, storage_on: bool = True) -> Parent:
    parent = account(api, zone)
    assert parent.accept().status_code == 200
    assert parent.choose(storage_on).status_code == 200
    return parent


def family_today(zone: str = ZONE) -> date:
    return admin_rows("SELECT (now() AT TIME ZONE %s)::date", (zone,))[0][0]  # type: ignore[no-any-return]


def born(months_ago: int, zone: str = ZONE) -> dict[str, int]:
    """The birth year and month of a child this many completed months old."""
    today = family_today(zone)
    index = today.year * 12 + today.month - 1 - months_ago
    return {"birth_year": index // 12, "birth_month": index % 12 + 1}


def child(months: int = 90, alias: str = "Bee", **more: Any) -> dict[str, Any]:
    return {"id": str(uuid4()), "alias": alias, **born(months), **more}


def add(parent: Parent, body: dict[str, Any]) -> dict[str, Any]:
    response = parent.call("POST", "/api/children", body)
    assert response.status_code == 201, response.text
    assert_schema(response.json(), "Child")
    return dict(response.json())


def edit(parent: Parent, child_id: str, **body: Any) -> Any:
    return parent.call("PATCH", f"/api/children/{child_id}", body)


def listed(parent: Parent, query: str = "") -> dict[str, Any]:
    response = parent.call("GET", "/api/children" + query)
    assert response.status_code == 200, response.text
    assert_schema(response.json(), "ChildPage")
    return dict(response.json())


def rows_of(parent: Parent, table: str) -> int:
    assert table in {"child", "record", "revision", "onboarding_step"}
    query = f"SELECT count(*) FROM family.{table} WHERE family_id = %s"  # noqa: S608
    return int(admin_rows(query, (family_of(parent.subject),))[0][0])


def stored_children(parent: Parent) -> list[tuple[str, str, int, int, int]]:
    rows = admin_rows(
        """SELECT id::text, alias, birth_year, birth_month, version FROM family.child
           WHERE family_id = %s ORDER BY alias""",
        (family_of(parent.subject),),
    )
    return [(str(i), str(a), int(y), int(m), int(v)) for i, a, y, m, v in rows]


def steps(parent: Parent) -> dict[str, str]:
    rows = admin_rows(
        "SELECT step, outcome FROM family.onboarding_step WHERE family_id = %s",
        (family_of(parent.subject),),
    )
    return {str(s): str(o) for s, o in rows}


def get_settings(parent: Parent) -> dict[str, Any]:
    response = parent.call("GET", "/api/settings")
    assert response.status_code == 200, response.text
    assert_schema(response.json(), "Settings")
    return dict(response.json())


def put_settings(parent: Parent, **changes: Any) -> Any:
    return parent.call("PUT", "/api/settings", SETTINGS_BODY | changes)


def changed_wording(parent: Parent, login: str, part: str) -> Parent:
    """The same parent, against an app whose item or storage wording changed."""
    from app.consent import Wording, bundled_wording

    base = bundled_wording()
    items, off = dict(base.items), base.off
    if part == "item":
        items["provider_notice"] = "[POLICY_COPY: PROVIDER_NOTICE_V2]"
    else:
        off = ("[POLICY_COPY: STORAGE_OFF_V2]",)
    wording = Wording(items=items, on=base.on, off=off)
    return parent.with_api(client(database=database(login), wording=wording))


def together(holding: str, calls: list[Any]) -> list[Any]:
    """Run the calls so that all have read before any writes: a held lock lets
    them read `holding` and stops their writes until every one is waiting."""
    from psycopg import sql

    from tests.t2_support import connect

    results: list[Any] = []
    threads = [threading.Thread(target=lambda c=c: results.append(c())) for c in calls]
    baseline = lock_waiters()
    with connect() as db, db.transaction():
        db.execute(
            sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(sql.Identifier("family", holding))
        )
        for thread in threads:
            thread.start()
        wait_until(lambda: lock_waiters() >= baseline + len(calls))
    for thread in threads:
        thread.join(30)
    assert len(results) == len(calls)
    return results


# --- 4. The saving gate ------------------------------------------------------

STATES = [
    "no-account",
    "nothing-accepted",
    "some-accepted",
    "items-no-storage",
    "saving-on",
    "saving-off",
    "item-wording-changed",
    "storage-wording-changed",
]


def parent_in(state: str, api: Any, login: str) -> Parent:
    if state == "no-account":
        return Parent(api)
    parent = account(api)
    if state == "nothing-accepted":
        return parent
    if state == "some-accepted":
        assert parent.accept(["adult_caregiver"]).status_code == 200
        return parent
    assert parent.accept().status_code == 200
    if state == "items-no-storage":
        return parent
    assert parent.choose(state != "saving-off").status_code == 200
    if state == "item-wording-changed":
        return changed_wording(parent, login, "item")
    if state == "storage-wording-changed":
        return changed_wording(parent, login, "storage")
    return parent


def expected_refusal(operation: str, state: str) -> str | None:
    rule, needs_storage = GATE[operation]
    if state == "no-account":
        return "account_required"
    if state in ("nothing-accepted", "some-accepted"):
        return "consent_required"
    if rule == "current" and state not in ("saving-on", "saving-off"):
        return "consent_required"
    if needs_storage and state == "saving-off":
        return "storage_off"
    return None


@pytest.mark.database
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("operation", NEW_OPS)
def test_T3_F01_AC01_saving_gate(operation: str, state: str, api: Any, login: str) -> None:
    parent = parent_in(state, api, login)
    method, path, body = sample_request(operation)
    response = parent.call(method, path, body)
    reason = expected_refusal(operation, state)
    if reason is None:
        # updateChild names a child that does not exist: past the gate, 404.
        expected = {"createChild": 201, "updateChild": 404}.get(operation, 200)
        assert response.status_code == expected, response.text
        if expected == 404:  # the contract's answer, not a missing route's
            assert_error(response, 404, "not_found")
        return
    assert_error(response, 403, "not_allowed", reason)
    if state != "no-account":
        assert rows_of(parent, "child") == 0
        assert rows_of(parent, "onboarding_step") == 0


# --- 5. Settings and onboarding ----------------------------------------------


@pytest.mark.database
def test_T3_F01_AC07_settings_before_any_change_hold_no_country(api: Any) -> None:
    parent = onboarded(api)
    got = get_settings(parent)
    assert got["country"] is None and got["country_has_verified_contacts"] is False
    assert got["checkins_on"] is True and got["prompt_hours"] == HOURS
    assert got["time_zone"] == ZONE and got["version"] == 1
    assert got["defaults"] == {"checkins_on": True, "prompt_hours": HOURS}
    assert {*PILOT, OUTSIDE_PILOT, "GB", "US"} <= set(got["country_codes"])
    assert len(got["country_codes"]) == len(set(got["country_codes"]))


@pytest.mark.database
def test_T3_settings_defaults_follow_the_configuration(api: Any, login: str) -> None:
    parent = onboarded(api)
    other = parent.with_api(client(database=database(login), P_DEFAULT_PROMPT_HOURS="08:00-18:00"))
    got = get_settings(other)
    assert got["defaults"]["prompt_hours"] == {"start": "08:00", "end": "18:00"}
    assert got["prompt_hours"] == HOURS  # what was saved does not move


@pytest.mark.database
def test_T3_settings_saved_and_read_back_and_preferences_done(api: Any) -> None:
    parent = onboarded(api)
    hours = {"start": "07:30", "end": "21:15"}
    response = put_settings(
        parent,
        country=PILOT[0],
        checkins_on=False,
        prompt_hours=hours,
        time_zone="Europe/London",
    )
    assert response.status_code == 200, response.text
    assert_schema(response.json(), "Settings")
    got = get_settings(parent)
    assert got == response.json()
    assert got["country"] == PILOT[0] and got["country_has_verified_contacts"] is True
    assert got["checkins_on"] is False and got["prompt_hours"] == hours
    assert got["time_zone"] == "Europe/London" and got["version"] == 2
    assert steps(parent) == {"preferences": "done"}
    assert parent.session()["next_step"] == "child"


@pytest.mark.database
def test_T3_F01_A04_country_outside_the_pilot_is_saved_without_contacts(api: Any) -> None:
    parent = onboarded(api)
    got = put_settings(parent, country=OUTSIDE_PILOT).json()
    assert got["country"] == OUTSIDE_PILOT and got["country_has_verified_contacts"] is False
    cleared = put_settings(parent, country=None, version=2)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["country"] is None
    assert cleared.json()["country_has_verified_contacts"] is False


@pytest.mark.database
def test_T3_settings_stale_version_is_409_and_nothing_changes(api: Any) -> None:
    parent = onboarded(api)
    assert put_settings(parent, checkins_on=False).status_code == 200
    before = get_settings(parent)
    response = put_settings(parent, country=PILOT[0], time_zone="UTC", version=1)
    assert_error(response, 409, "conflict", "stale_version")
    assert get_settings(parent) == before


@pytest.mark.database
def test_T3_settings_two_saves_at_once_record_one(api: Any) -> None:
    parent = onboarded(api)
    results = together(
        "settings",
        [lambda c=c: put_settings(parent.with_api(api), country=c) for c in PILOT],
    )
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    assert get_settings(parent)["version"] == 2


@pytest.mark.database
@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"time_zone": "Mars/Olympus_Mons"}, "time_zone_unknown"),
        ({"time_zone": "Asia/\u0000"}, "time_zone_unknown"),
        ({"country": "ZZ"}, None),
        ({"prompt_hours": {"start": "20:00", "end": "09:00"}}, None),
        ({"prompt_hours": {"start": "09:00", "end": "09:00"}}, None),
    ],
    ids=["zone", "zone-nul", "country", "hours-reversed", "hours-empty"],
)
def test_T3_settings_refused_values_write_nothing(
    api: Any, changes: dict[str, Any], reason: str | None
) -> None:
    parent = onboarded(api)
    before = get_settings(parent)
    assert_error(put_settings(parent, **changes), 400, "invalid_input", reason)
    assert get_settings(parent) == before
    assert steps(parent) == {}


@pytest.mark.database
def test_T3_settings_allowed_while_saving_is_off(api: Any) -> None:
    parent = onboarded(api, storage_on=False)
    assert put_settings(parent, checkins_on=False).status_code == 200
    assert get_settings(parent)["checkins_on"] is False
    assert parent.session()["next_step"] == "done"


@pytest.mark.database
def test_T3_F01_A05_skipped_steps_are_not_asked_again(api: Any) -> None:
    parent = onboarded(api)
    response = parent.call("POST", "/api/onboarding/skip", {"step": "preferences"})
    assert response.status_code == 200, response.text
    assert_schema(response.json(), "Session")
    assert response.json()["next_step"] == "child"
    response = parent.call("POST", "/api/onboarding/skip", {"step": "child"})
    assert response.json()["next_step"] == "done"
    parent.sign_in_again()
    assert parent.session()["next_step"] == "done"
    assert steps(parent) == {"preferences": "skipped", "child": "skipped"}


@pytest.mark.database
def test_T3_F01_AC07_skipping_preferences_infers_no_country(api: Any) -> None:
    parent = onboarded(api)
    parent.call("POST", "/api/onboarding/skip", {"step": "preferences"})
    got = get_settings(parent)
    assert got["country"] is None and got["version"] == 1
    add(parent, child())
    assert parent.session()["next_step"] == "done"
    assert get_settings(parent)["country"] is None


@pytest.mark.database
def test_T3_skipping_again_or_after_done_changes_nothing(api: Any) -> None:
    parent = onboarded(api)
    assert put_settings(parent).status_code == 200
    for _ in range(2):
        for step in ("preferences", "child"):
            response = parent.call("POST", "/api/onboarding/skip", {"step": step})
            assert response.status_code == 200, response.text
    assert steps(parent) == {"preferences": "done", "child": "skipped"}


@pytest.mark.database
def test_T3_a_skipped_step_done_later_is_done(api: Any) -> None:
    parent = onboarded(api)
    for step in ("preferences", "child"):
        parent.call("POST", "/api/onboarding/skip", {"step": step})
    assert put_settings(parent).status_code == 200
    add(parent, child())
    assert steps(parent) == {"preferences": "done", "child": "done"}


# --- 6. Children -------------------------------------------------------------


@pytest.mark.database
def test_T3_add_a_child_and_read_it_back(api: Any) -> None:
    parent = onboarded(api)
    body = child(90)
    got = add(parent, body)
    assert got == body | {"version": 1, "coverage": "covered"}
    assert listed(parent) == {"items": [got], "next_cursor": None}
    assert stored_children(parent) == [
        (body["id"], "Bee", body["birth_year"], body["birth_month"], 1)
    ]
    assert steps(parent) == {"child": "done"}
    assert parent.session()["next_step"] == "preferences"
    assert admin_rows(
        """SELECT count(*) FROM family.child c JOIN family.caregiver g
           ON g.family_id = c.family_id AND g.id = c.reporter WHERE c.id = %s""",
        (body["id"],),
    ) == [(1,)]


@pytest.mark.database
@pytest.mark.parametrize(
    "months", [-1, 0, 48, 59, 192, 204], ids=["future", "new-born", "4", "4y11m", "16", "17"]
)
def test_T3_F01_AC04_A02_outside_5_to_15_writes_nothing(api: Any, months: int) -> None:
    parent = onboarded(api)
    response = parent.call("POST", "/api/children", child(months))
    body = assert_error(response, 400, "invalid_input", "age_out_of_range")
    named = {f["field"] for f in body["fields"]}
    assert named and named <= {"birth_year", "birth_month"}
    assert rows_of(parent, "child") == 0 and rows_of(parent, "record") == rows_of_consent(parent)
    assert steps(parent) == {}


def rows_of_consent(parent: Parent) -> int:
    """The registry rows a parent with no child already has: the consent ones."""
    query = "SELECT count(*) FROM family.consent WHERE family_id = %s"
    return int(admin_rows(query, (family_of(parent.subject),))[0][0])


@pytest.mark.database
@pytest.mark.parametrize("year", [-(10**30), 0, 10**30], ids=["huge-negative", "zero", "huge"])
def test_T3_F01_A02_absurd_birth_year_is_refused_not_a_failure(api: Any, year: int) -> None:
    parent = onboarded(api)
    response = parent.call("POST", "/api/children", child() | {"birth_year": year})
    assert_error(response, 400, "invalid_input")
    assert rows_of(parent, "child") == 0


@pytest.mark.database
@pytest.mark.parametrize(
    "months, cover",
    [
        (60, "covered"),
        (107, "covered"),
        (108, "covered"),
        (143, "covered"),
        (144, "not_covered_yet"),
        (191, "not_covered_yet"),
    ],
)
def test_T3_F01_A03_child_saved_with_its_cover(api: Any, months: int, cover: str) -> None:
    parent = onboarded(api)  # test.env: the 12 to 15 band is off
    assert add(parent, child(months))["coverage"] == cover
    assert listed(parent)["items"][0]["coverage"] == cover


@pytest.mark.database
def test_T3_F01_A03_cover_follows_the_band_switches(api: Any, login: str) -> None:
    parent = onboarded(api)
    add(parent, child(160))
    switched = parent.with_api(
        client(database=database(login), P_BAND_12_15_ENABLED="true", P_BAND_5_8_ENABLED="false")
    )
    assert listed(switched)["items"][0]["coverage"] == "covered"
    assert add(switched, child(70, "Cee"))["coverage"] == "not_covered_yet"


@pytest.mark.database
@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
def test_T3_ages_are_counted_on_the_family_date(
    api: Any, zone: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two zones are 26 hours apart, so their dates always differ."""
    from app import children

    parent = onboarded(api, zone)
    seen: list[date] = []
    real = children.age_months

    def spy(birth_year: int, birth_month: int, today: date) -> int:
        seen.append(today)
        return real(birth_year, birth_month, today)

    monkeypatch.setattr(children, "age_months", spy)
    before = family_today(zone)
    add(parent, {"id": str(uuid4()), "alias": "Bee", **born(90, zone)})
    listed(parent)
    assert seen and set(seen) <= {before, family_today(zone)}


@pytest.mark.database
def test_T3_retry_with_the_same_id_returns_the_same_child(api: Any) -> None:
    parent = onboarded(api)
    body = child(alias=unicodedata.normalize("NFC", "Zo\u00eb"))
    first = add(parent, body)
    for again in (body, body | {"alias": unicodedata.normalize("NFD", body["alias"])}):
        response = parent.call("POST", "/api/children", again)
        assert response.status_code == 200, response.text
        assert response.json() == first
    assert rows_of(parent, "child") == 1 and rows_of(parent, "revision") == 0


@pytest.mark.database
@pytest.mark.parametrize(
    "change",
    [{"alias": "Cee"}, {"alias": "bee"}, {"birth_year": -1}, {"birth_month": 1}],
    ids=["alias", "alias-case", "year", "month"],
)
def test_T3_same_id_with_other_values_is_id_reused(api: Any, change: dict[str, Any]) -> None:
    parent = onboarded(api)
    body = child(90)
    add(parent, body)
    # The birth facts move by one from whatever was saved.
    if "birth_year" in change:
        change = {"birth_year": body["birth_year"] - 1}
    if "birth_month" in change:
        change = {"birth_month": body["birth_month"] % 12 + 1}
    response = parent.call("POST", "/api/children", body | change)
    assert_error(response, 409, "conflict", "id_reused")
    assert stored_children(parent) == [
        (body["id"], "Bee", body["birth_year"], body["birth_month"], 1)
    ]


@pytest.mark.database
def test_T3_retry_sent_twice_at_once_is_one_child(api: Any) -> None:
    parent = onboarded(api)
    body = child()
    results = together(
        "child", [lambda: parent.with_api(api).call("POST", "/api/children", body)] * 2
    )
    assert sorted(r.status_code for r in results) == [200, 201], [r.text for r in results]
    assert results[0].json() == results[1].json()
    assert rows_of(parent, "child") == 1


@pytest.mark.database
@pytest.mark.parametrize("second", ["Bee", "bee", "BEE", " bee "])
def test_T3_F01_A07_nickname_taken_in_the_family(api: Any, second: str) -> None:
    parent = onboarded(api)
    add(parent, child())
    response = parent.call("POST", "/api/children", child(alias=second))
    assert_error(response, 409, "conflict", "alias_taken")
    assert rows_of(parent, "child") == 1


@pytest.mark.database
@pytest.mark.parametrize(
    "first, second",
    [("Zo\u00eb", "ZO\u00cb"), ("\u0141ukasz", "\u0142UKASZ"), ("\u00c9lise", "\u00e9LISE")],
    ids=["diaeresis", "l-stroke", "e-acute"],
)
def test_T3_F01_A07_nickname_taken_ignoring_case_of_any_letter(
    api: Any, first: str, second: str
) -> None:
    """Review of PR 3, m5: the database's case folding covers letters beyond
    English, so two nicknames that differ only in case are one."""
    parent = onboarded(api)
    add(parent, child(alias=first))
    response = parent.call("POST", "/api/children", child(alias=second))
    assert_error(response, 409, "conflict", "alias_taken")
    assert rows_of(parent, "child") == 1


@pytest.mark.database
def test_T3_F01_A07_two_tabs_adding_one_nickname_save_one(api: Any) -> None:
    parent = onboarded(api)
    results = together(
        "child",
        [
            lambda b=b: parent.with_api(api).call("POST", "/api/children", b)
            for b in (child(), child(alias="bee"))
        ],
    )
    assert sorted(r.status_code for r in results) == [201, 409], [r.text for r in results]
    refused = next(r for r in results if r.status_code == 409)
    assert_error(refused, 409, "conflict", "alias_taken")
    assert rows_of(parent, "child") == 1


@pytest.mark.database
def test_T3_F01_A07_rename_to_a_taken_nickname(api: Any) -> None:
    parent = onboarded(api)
    add(parent, child())
    other = add(parent, child(alias="Cee"))
    response = edit(parent, other["id"], version=1, alias="bee")
    assert response.status_code == 409, response.text
    assert_schema(response.json(), "ChildConflict")
    assert response.json()["reason"] == "alias_taken"
    assert listed(parent)["items"][1] == other
    # A child's own nickname in another case is not taken.
    again = edit(parent, other["id"], version=1, alias="CEE")
    assert again.status_code == 200, again.text
    assert again.json()["alias"] == "CEE"


@pytest.mark.database
@pytest.mark.parametrize(
    "alias",
    [
        "",
        "   ",
        "\u00a0Bee",
        "Bee\u2003Ann",
        "Bee\nAnn",
        "<b>Bee</b>",
        "B\u200bee",
        "Bee\ufe0f",
        "b" * 41,
    ],
    ids=[
        "empty",
        "only-spaces",
        "no-break-space",
        "em-space",
        "line",
        "markup",
        "zero-width",
        "selector",
        "long",
    ],
)
def test_T3_F01_AC11_refused_nickname_writes_nothing(api: Any, alias: str) -> None:
    parent = onboarded(api)
    for response in (
        parent.call("POST", "/api/children", child(alias=alias)),
        edit(parent, add(parent, child(alias="Dee"))["id"], version=1, alias=alias),
    ):
        body = assert_error(response, 400, "invalid_input", "alias_invalid")
        assert [f["field"] for f in body["fields"]] == ["alias"]
    assert [row[1] for row in stored_children(parent)] == ["Dee"]
    assert rows_of(parent, "revision") == 0


@pytest.mark.database
def test_T3_F01_AC11_nickname_is_stored_normalised(api: Any) -> None:
    parent = onboarded(api)
    got = add(parent, child(alias="Zoe\u0308"))
    assert got["alias"] == "Zo\u00eb"
    assert stored_children(parent)[0][1] == "Zo\u00eb"
    assert add(parent, child(alias="O\u2019Neil"))["alias"] == "O\u2019Neil"
    assert add(parent, child(alias=" Mary   Jane "))["alias"] == "Mary Jane"
    assert sorted(row[1] for row in stored_children(parent)) == [
        "Mary Jane",
        "O\u2019Neil",
        "Zo\u00eb",
    ]


@pytest.mark.database
def test_T3_children_need_saving_on_only_to_add(api: Any) -> None:
    """Decision J: while saving is off a parent sees and corrects a child."""
    parent = onboarded(api)
    saved = add(parent, child())
    assert parent.choose(False, 1).status_code == 200
    assert listed(parent)["items"] == [saved]
    response = edit(parent, saved["id"], version=1, alias="Cee")
    assert response.status_code == 200, response.text
    assert_error(
        parent.call("POST", "/api/children", child(alias="Dee")),
        403,
        "not_allowed",
        "storage_off",
    )
    assert rows_of(parent, "child") == 1
    assert parent.session()["next_step"] != "child"


@pytest.mark.database
def test_T3_list_is_oldest_profile_first_in_pages(api: Any) -> None:
    parent = onboarded(api)
    # Added youngest last, so age order is not profile order.
    names = ["Cee", "Ay", "Bee", "Dee", "Ee"]
    saved = [add(parent, child(150 - 10 * i, n)) for i, n in enumerate(names)]
    edit(parent, saved[0]["id"], version=1, alias="Zed")  # an edit does not move it
    seen: list[str] = []
    query, pages = "?limit=2", 0
    while True:
        page = listed(parent, query)
        assert len(page["items"]) <= 2
        seen += [item["id"] for item in page["items"]]
        pages += 1
        assert pages <= 4
        if page["next_cursor"] is None:
            break
        query = f"?limit=2&cursor={page['next_cursor']}"
    assert seen == [item["id"] for item in saved]
    assert [item["id"] for item in listed(parent, "?limit=100")["items"]] == seen


@pytest.mark.database
def test_T3_list_default_page_is_20(api: Any) -> None:
    parent = onboarded(api)
    for i in range(21):
        add(parent, child(alias=f"Bee {i}"))
    first = listed(parent)
    assert len(first["items"]) == 20 and first["next_cursor"]
    rest = listed(parent, f"?cursor={first['next_cursor']}")
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None


@pytest.mark.database
@pytest.mark.parametrize("cursor", ["not-a-cursor", "%00", "x" * 201])
def test_T3_bad_cursor_is_400(api: Any, cursor: str) -> None:
    parent = onboarded(api)
    assert_error(parent.call("GET", f"/api/children?cursor={cursor}"), 400, "invalid_input")


@pytest.mark.database
def test_T3_another_family_sees_and_changes_nothing(api: Any) -> None:
    first, second = onboarded(api), onboarded(api)
    body = child()
    saved = add(first, body)
    assert listed(second) == {"items": [], "next_cursor": None}
    response = edit(second, saved["id"], version=1, alias="Cee")
    assert_error(response, 404, "not_found")
    # The same client id is a different child in another family.
    assert add(second, body | {"alias": "Cee"})["alias"] == "Cee"
    assert listed(first)["items"] == [saved]


@pytest.mark.database
def test_T3_F01_X05_stale_edit_shows_the_current_child(api: Any) -> None:
    parent = onboarded(api)
    saved = add(parent, child())
    other_tab = parent.with_api(api)
    first = edit(parent, saved["id"], version=1, alias="Cee")
    assert first.status_code == 200, first.text
    assert_schema(first.json(), "Child")
    assert first.json()["version"] == 2
    stale = edit(other_tab, saved["id"], version=1, alias="Dee")
    assert stale.status_code == 409, stale.text
    assert_schema(stale.json(), "ChildConflict")
    assert stale.json()["reason"] == "stale_version"
    assert stale.json()["current"] == first.json()
    redone = edit(other_tab, saved["id"], version=2, alias="Dee")
    assert redone.status_code == 200 and redone.json()["version"] == 3


@pytest.mark.database
def test_T3_F01_X05_two_edits_at_once_record_one(api: Any) -> None:
    parent = onboarded(api)
    saved = add(parent, child())
    results = together(
        "child",
        [
            lambda a=a: edit(parent.with_api(api), saved["id"], version=1, alias=a)
            for a in ("Cee", "Dee")
        ],
    )
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    won = next(r for r in results if r.status_code == 200).json()
    lost = next(r for r in results if r.status_code == 409).json()
    assert lost["reason"] == "stale_version" and lost["current"] == won
    assert stored_children(parent)[0][4] == 2


@pytest.mark.database
def test_T3_F01_A02_edit_to_under_5_is_refused(api: Any) -> None:
    parent = onboarded(api)
    saved = add(parent, child())
    response = edit(parent, saved["id"], version=1, **born(48))
    assert_error(response, 400, "invalid_input", "age_out_of_range")
    assert listed(parent)["items"] == [saved]
    assert rows_of(parent, "revision") == 0


@pytest.mark.database
def test_T3_child_reading_under_5_can_still_be_renamed(
    api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of PR 3, m2: a saved child that reads as under 5 (after a change
    of time zone) can still have its nickname corrected; only an edit of the
    birth facts is judged by age."""
    from app import children

    parent = onboarded(api)
    saved = add(parent, child(90))
    monkeypatch.setattr(children, "age_months", lambda year, month, today: 59)
    response = edit(parent, saved["id"], version=1, alias="Cee")
    assert response.status_code == 200, response.text
    assert response.json()["alias"] == "Cee"
    assert response.json()["coverage"] == "covered"


@pytest.mark.database
def test_T3_edit_to_16_or_over_is_saved_out_of_cohort(api: Any) -> None:
    """D42."""
    parent = onboarded(api)
    saved = add(parent, child())
    response = edit(parent, saved["id"], version=1, **born(192))
    assert response.status_code == 200, response.text
    assert response.json()["coverage"] == "out_of_cohort"
    assert listed(parent)["items"][0]["coverage"] == "out_of_cohort"


@pytest.mark.database
def test_T3_edit_of_one_fact_keeps_the_others(api: Any) -> None:
    parent = onboarded(api)
    saved = add(parent, child(90))
    month = saved["birth_month"] % 12 + 1
    response = edit(parent, saved["id"], version=1, birth_month=month)
    assert response.status_code == 200, response.text
    assert response.json() == saved | {"birth_month": month, "version": 2}


@pytest.mark.database
def test_T3_correction_keeps_prior_values_for_the_configured_period(api: Any, login: str) -> None:
    """The test period, not a chosen one. DECISION_PENDING: D06"""
    parent = onboarded(api)
    saved = add(parent, child(90))
    other = parent.with_api(client(database=database(login), P_RETENTION_RAW_TEXT="P400D"))
    assert edit(parent, saved["id"], version=1, alias="Cee").status_code == 200
    # A new keeping period is new storage wording: the parent chooses again.
    assert other.choose(True, 1).status_code == 200
    assert edit(other, saved["id"], version=2, alias="Dee").status_code == 200
    rows = admin_rows(
        """SELECT version, prior_values, expires_at FROM family.revision
           WHERE family_id = %s AND record = %s ORDER BY version""",
        (family_of(parent.subject), saved["id"]),
    )
    assert [(r[0], r[1]["alias"]) for r in rows] == [(1, "Bee"), (2, "Cee")]
    assert rows[0][1]["birth_year"] == saved["birth_year"]
    assert rows[0][1]["birth_month"] == saved["birth_month"]
    for row, days in zip(rows, (365, 400), strict=True):
        left = row[2] - datetime.now(UTC)
        assert timedelta(days=days - 1) < left <= timedelta(days=days)


@pytest.mark.database
def test_T3_F01_AC10_recheck_only_when_the_band_changes(
    api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import children

    checked: list[UUID] = []
    monkeypatch.setattr(children, "recheck_band", lambda tx, child_id: checked.append(child_id))
    parent = onboarded(api)
    saved = add(parent, child(90))
    child_id = saved["id"]
    assert edit(parent, child_id, version=1, alias="Cee").status_code == 200
    assert edit(parent, child_id, version=2, **born(100)).status_code == 200  # same band
    assert checked == []
    assert edit(parent, child_id, version=3, **born(120)).status_code == 200  # 9 to 11
    assert checked == [UUID(child_id)]
    assert edit(parent, child_id, version=1, **born(150)).status_code == 409  # not saved
    assert edit(parent, child_id, version=4, **born(48)).status_code == 400
    assert checked == [UUID(child_id)]
    assert edit(parent, child_id, version=4, **born(200)).status_code == 200  # 16
    assert checked == [UUID(child_id)] * 2


@pytest.mark.database
def test_T3_F01_AC10_failed_recheck_saves_nothing(
    api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hook runs inside the saving transaction."""
    import psycopg

    from app import children

    def fail(tx: Any, child_id: UUID) -> None:
        raise psycopg.OperationalError("synthetic")

    parent = onboarded(api)
    saved = add(parent, child(90))
    monkeypatch.setattr(children, "recheck_band", fail)
    response = edit(parent, saved["id"], version=1, **born(120))
    assert_error(response, 503, "storage_unavailable")
    assert listed(parent)["items"] == [saved]


# --- 7. Logs -----------------------------------------------------------------


@pytest.mark.database
def test_T3_no_nickname_in_logs(
    api: Any, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    parent = onboarded(api)
    body = child(alias=CANARY)
    saved = add(parent, body)
    refusals = [
        parent.call("POST", "/api/children", body | {"alias": CANARY + " x"}),  # id reused
        parent.call("POST", "/api/children", child(alias=CANARY)),  # taken
        parent.call("POST", "/api/children", child(alias=CANARY + "!")),
        parent.call("POST", "/api/children", child(48, CANARY)),
        parent.call("POST", "/api/children", child(alias=CANARY) | {CANARY: 1}),
        edit(parent, saved["id"], version=1, alias=CANARY + "\n"),
    ]
    assert edit(parent, saved["id"], version=1, alias=CANARY + " two").status_code == 200
    stale = edit(parent, saved["id"], version=1, alias=CANARY)
    listed(parent)
    parent.with_api(client(database=unreachable())).call("POST", "/api/children", body)
    for response in refusals:
        assert response.status_code in {400, 409}, response.text
        assert CANARY not in response.text
    assert stale.status_code == 409
    captured = capsys.readouterr()
    assert CANARY not in captured.out + captured.err + caplog.text
