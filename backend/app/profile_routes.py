"""The T3 PR 3 operations (api/openapi.yaml): settings, skipping a sign-up
step, and children. Judged as in `app.routes`: the token, then what was sent,
then the database. Every operation passes `app.consent.refusal()` in its own
transaction before it reads or writes family data. Never log a nickname."""

from __future__ import annotations

import base64
from datetime import datetime, time
from typing import Annotated, Any, Literal, Self
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import Field, model_validator

from app import children
from app.consent import refusal
from app.countries import COUNTRY_CODES
from app.errors import ApiError
from app.onboarding import YOUNGEST_MONTHS
from app.records import FamilyTransaction, consent
from app.records import children as child_records
from app.records import settings as settings_records
from app.routes import (
    SignedIn,
    Wired,
    _Body,
    _body,
    _database,
    _existing_family,
    _items_accepted,
    _items_ever_accepted,
    _session,
    _storage_current,
    _transaction,
)
from app.services import Services

DEFAULT_LIMIT, MAX_LIMIT, MAX_CURSOR = 20, 100, 200
Hour = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
# A limit of representation, not of age: the cohort is judged in months.
Year = Annotated[int, Field(ge=1900, le=9999)]
Month = Annotated[int, Field(ge=1, le=12)]
Version = Annotated[int, Field(ge=1)]


class PromptHours(_Body):
    start: Hour
    end: Hour


class SettingsUpdate(_Body):
    country: str | None = Field(pattern=r"^[A-Z]{2}$")  # required: null for none
    checkins_on: bool
    prompt_hours: PromptHours
    time_zone: str = Field(min_length=1, max_length=64)
    version: Version


class OnboardingSkip(_Body):
    step: Literal["preferences", "child"]


class ChildCreate(_Body):
    id: UUID
    alias: str
    birth_year: Year
    birth_month: Month


class ChildUpdate(_Body):
    version: Version
    alias: str | None = None
    birth_year: Year | None = None
    birth_month: Month | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        """The contract: at least one fact beside the version, none of them null."""
        sent = self.model_fields_set - {"version"}
        if not sent or any(getattr(self, name) is None for name in sent):
            raise ValueError("nothing to change")
        return self


# --- the saving gate ---------------------------------------------------------


def _require_consent(services: Services, tx: FamilyTransaction, *, needs_storage: bool) -> None:
    """F01-AC01: every item and the storage choice under the current wording."""
    record = consent.read_consent(tx)
    blocked = refusal(
        items_accepted=_items_accepted(services, record),
        storage_on=record.choice.storage_on if record.choice else None,
        storage_wording_current=_storage_current(services, record),
        needs_storage=needs_storage,
    )
    if blocked:
        raise ApiError("not_allowed", blocked)


def _require_agreed_once(services: Services, tx: FamilyTransaction) -> None:
    """Settings (contract): every item accepted once, in any version. No
    storage choice is needed, so that part of the gate is passed as met."""
    blocked = refusal(
        items_accepted=_items_ever_accepted(services, consent.read_consent(tx)),
        storage_on=True,
        storage_wording_current=True,
        needs_storage=False,
    )
    if blocked:
        raise ApiError("not_allowed", blocked)


# --- settings and onboarding -------------------------------------------------


def _hours(start: time, end: time) -> dict[str, str]:
    return {"start": f"{start:%H:%M}", "end": f"{end:%H:%M}"}


def _settings_view(services: Services, saved: settings_records.Preferences) -> dict[str, Any]:
    return {
        "country": saved.country,
        "country_codes": list(COUNTRY_CODES),
        # DECISION_PENDING: D01 (the pilot countries)
        "country_has_verified_contacts": saved.country in services.settings.pilot_countries,
        "checkins_on": saved.checkins_on,
        "prompt_hours": _hours(saved.prompt_start, saved.prompt_end),
        "time_zone": saved.time_zone,
        "defaults": {
            "checkins_on": True,
            "prompt_hours": _hours(*services.settings.default_prompt_hours),
        },
        "version": saved.version,
    }


def get_settings(identity: SignedIn, services: Wired) -> dict[str, Any]:
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        with _transaction(services, conn, scope) as tx:
            _require_agreed_once(services, tx)
            saved = settings_records.read_settings(tx)
    return _settings_view(services, saved)


def put_settings(
    identity: SignedIn,
    body: Annotated[SettingsUpdate, Depends(_body(SettingsUpdate))],
    services: Wired,
) -> dict[str, Any]:
    if body.country is not None and body.country not in COUNTRY_CODES:
        raise ApiError("invalid_input", fields=["country"])
    start = time.fromisoformat(body.prompt_hours.start)
    end = time.fromisoformat(body.prompt_hours.end)
    if not start < end:
        raise ApiError("invalid_input", fields=["prompt_hours"])
    unknown_zone = ApiError("invalid_input", "time_zone_unknown", ["time_zone"])
    if "\x00" in body.time_zone:
        raise unknown_zone
    new = settings_records.Preferences(
        body.country, body.checkins_on, start, end, body.time_zone, body.version
    )
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        try:
            with _transaction(services, conn, scope) as tx:
                _require_agreed_once(services, tx)
                current = settings_records.read_settings(tx)
                if current.version != new.version or not settings_records.save_settings(tx, new):
                    raise ApiError("conflict", "stale_version")
                settings_records.mark_done(tx, "preferences")
                saved = settings_records.read_settings(tx)
        except psycopg.errors.CheckViolation as error:
            if error.diag.constraint_name != "family_time_zone":
                raise
            raise unknown_zone from None
    return _settings_view(services, saved)


def skip_onboarding_step(
    identity: SignedIn,
    body: Annotated[OnboardingSkip, Depends(_body(OnboardingSkip))],
    services: Wired,
) -> dict[str, Any]:
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        with _transaction(services, conn, scope) as tx:
            _require_consent(services, tx, needs_storage=False)
            settings_records.mark_skipped(tx, body.step)
        return _session(services, conn, scope)


# --- children ----------------------------------------------------------------


def _alias(services: Services, text: str) -> str:
    tidied = children.tidy_alias(text, services.settings.alias_max_chars)
    if tidied is None:
        raise ApiError("invalid_input", "alias_invalid", ["alias"])
    return tidied


def _child_view(services: Services, child: child_records.Child, today: Any) -> dict[str, Any]:
    months = children.age_months(child.birth_year, child.birth_month, today)
    cover = children.coverage(
        # A saved child can read as a month short of 5 after a change of time
        # zone at the turn of a month; it was 5 when saved.
        max(months, YOUNGEST_MONTHS),
        band_5_8=services.settings.band_5_8_enabled,
        band_9_11=services.settings.band_9_11_enabled,
        band_12_15=services.settings.band_12_15_enabled,
    )
    return {
        "id": str(child.id),
        "alias": child.alias,
        "birth_year": child.birth_year,
        "birth_month": child.birth_month,
        "version": child.version,
        "coverage": cover,
    }


def _age_refused() -> ApiError:
    return ApiError("invalid_input", "age_out_of_range", ["birth_year", "birth_month"])


def _encode_cursor(added: datetime, child_id: UUID) -> str:
    text = f"{added.isoformat()}|{child_id}"
    return base64.urlsafe_b64encode(text.encode("ascii")).decode("ascii")


def _page_request(request: Request) -> tuple[int, tuple[datetime, UUID] | None]:
    """The limit and cursor, refused as 400 before any database work."""
    limit_text = request.query_params.get("limit", str(DEFAULT_LIMIT))
    if not (limit_text.isascii() and limit_text.isdigit() and len(limit_text) <= 3):
        raise ApiError("invalid_input", fields=["limit"])
    limit = int(limit_text)
    if not 1 <= limit <= MAX_LIMIT:
        raise ApiError("invalid_input", fields=["limit"])
    cursor = request.query_params.get("cursor")
    if cursor is None:
        return limit, None
    refused = ApiError("invalid_input", fields=["cursor"])
    if not 1 <= len(cursor) <= MAX_CURSOR:
        raise refused
    try:
        text = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")
        moment, _, child_id = text.partition("|")
        added = datetime.fromisoformat(moment)
        after = (added, UUID(child_id))
    except ValueError:
        raise refused from None
    if added.tzinfo is None:
        raise refused
    return limit, after


def list_children(request: Request, identity: SignedIn, services: Wired) -> dict[str, Any]:
    limit, after = _page_request(request)
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        with _transaction(services, conn, scope) as tx:
            _require_consent(services, tx, needs_storage=False)
            today = child_records.family_today(tx)
            found = child_records.list_children(tx, after, limit + 1)
    page = found[:limit]
    return {
        "items": [_child_view(services, child, today) for child, _ in page],
        "next_cursor": (
            _encode_cursor(page[-1][1], page[-1][0].id) if len(found) > limit else None
        ),
    }


def _retry(
    services: Services, existing: child_records.Child, sent: child_records.Child, today: Any
) -> JSONResponse:
    """The id is already a child: the same three facts are a retry."""
    if (existing.alias, existing.birth_year, existing.birth_month) != (
        sent.alias,
        sent.birth_year,
        sent.birth_month,
    ):
        raise ApiError("conflict", "id_reused")
    return JSONResponse(_child_view(services, existing, today), 200)


def create_child(
    identity: SignedIn,
    body: Annotated[ChildCreate, Depends(_body(ChildCreate))],
    services: Wired,
) -> JSONResponse:
    new = child_records.Child(
        body.id, _alias(services, body.alias), body.birth_year, body.birth_month, 1
    )
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        try:
            with _transaction(services, conn, scope) as tx:
                _require_consent(services, tx, needs_storage=True)  # decision J
                today = child_records.family_today(tx)
                existing = child_records.read_child(tx, new.id)
                if existing is not None:
                    return _retry(services, existing, new, today)
                months = children.age_months(new.birth_year, new.birth_month, today)
                cover = children.coverage(months, band_5_8=True, band_9_11=True, band_12_15=True)
                if cover in (None, "out_of_cohort"):
                    raise _age_refused()
                child_records.add_child(tx, new)
                settings_records.mark_done(tx, "child")
        except psycopg.errors.UniqueViolation as error:
            # The nickname is taken, or another request used the id first.
            with _transaction(services, conn, scope) as tx:
                _require_consent(services, tx, needs_storage=True)  # decision J
                existing = child_records.read_child(tx, new.id)
                today = child_records.family_today(tx)
            if existing is not None:
                return _retry(services, existing, new, today)
            if error.diag.constraint_name == "alias_taken":
                raise ApiError("conflict", "alias_taken", ["alias"]) from None
            raise ApiError("conflict", "id_reused") from None  # another record's id
    return JSONResponse(_child_view(services, new, today), 201)


def update_child(
    child_id: str,
    identity: SignedIn,
    body: Annotated[ChildUpdate, Depends(_body(ChildUpdate))],
    services: Wired,
) -> dict[str, Any]:
    try:
        key = UUID(child_id)
    except ValueError:
        raise ApiError("invalid_input", fields=["child_id"]) from None
    alias = None if body.alias is None else _alias(services, body.alias)
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        try:
            # The prior values are kept until the transaction's expiry
            # (P_RETENTION_RAW_TEXT). DECISION_PENDING: D06
            with _transaction(services, conn, scope) as tx:
                _require_consent(services, tx, needs_storage=False)  # decision J
                today = child_records.family_today(tx)
                current = child_records.read_child(tx, key)
                if current is None:
                    raise ApiError("not_found")
                new = child_records.Child(
                    current.id,
                    current.alias if alias is None else alias,
                    body.birth_year or current.birth_year,
                    body.birth_month or current.birth_month,
                    current.version,
                )
                saved = False
                if current.version == body.version:
                    was = children.age_months(current.birth_year, current.birth_month, today)
                    now = children.age_months(new.birth_year, new.birth_month, today)
                    born = (new.birth_year, new.birth_month)
                    moved = born != (current.birth_year, current.birth_month)
                    if moved and now < YOUNGEST_MONTHS:
                        raise _age_refused()
                    saved = child_records.correct_child(tx, new)
                if not saved:
                    latest = child_records.read_child(tx, key)
                    assert latest is not None  # noqa: S101 - no child is deleted (D31)
                    raise ApiError(
                        "conflict",
                        "stale_version",
                        current=_child_view(services, latest, today),
                    )
                if moved and children.band(was) != children.band(now):
                    children.recheck_band(tx, key)
        except psycopg.errors.UniqueViolation as error:
            if error.diag.constraint_name != "alias_taken":
                raise
            raise ApiError("conflict", "alias_taken", ["alias"]) from None
    stored = child_records.Child(
        new.id, new.alias, new.birth_year, new.birth_month, new.version + 1
    )
    return _child_view(services, stored, today)


def add_routes(app: FastAPI) -> None:
    app.get("/api/settings", operation_id="getSettings")(get_settings)
    app.put("/api/settings", operation_id="putSettings")(put_settings)
    app.post("/api/onboarding/skip", operation_id="skipOnboardingStep")(skip_onboarding_step)
    app.get("/api/children", operation_id="listChildren")(list_children)
    app.post("/api/children", operation_id="createChild")(create_child)
    app.patch("/api/children/{child_id}", operation_id="updateChild")(update_child)
