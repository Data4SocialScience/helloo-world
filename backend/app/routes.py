"""The T3 PR 2 operations (api/openapi.yaml): session, account and consent.

Every request is judged in this order: the token, then the body, then the
database. So a refused sign-in is 401 whatever else is wrong, and nothing
reaches the database for a request that will be refused without it. The family
is the verified subject's, never one named in the request.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.auth import Identity, NotSignedIn, SignInUnavailable, family
from app.consent import item_version, period_text, refusal, storage_version
from app.core.log import log_event
from app.errors import ApiError
from app.onboarding import birth_years, next_step
from app.records import (
    FamilyScope,
    FamilyTransaction,
    Role,
    ScopeError,
    account,
    family_transaction,
)
from app.records import consent as records
from app.services import Services

MAX_BODY_BYTES = 16_384
TextVersion = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AccountCreate(_Body):
    time_zone: str = Field(min_length=1, max_length=64)


class AcceptedItem(_Body):
    # DECISION_PENDING: D33 (the required items)
    key: Literal["adult_caregiver", "provider_notice", "not_medical"]
    text_version: TextVersion


class ConsentItemsAccept(_Body):
    items: list[AcceptedItem] = Field(min_length=1, max_length=10)


class StorageChoice(_Body):
    storage_on: bool
    text_version: TextVersion
    version: int | None = Field(ge=1)  # required: null for the first choice


def _services(request: Request) -> Services:
    services: Services | None = request.app.state.services
    if services is None:  # fail closed: nothing can be checked
        raise ApiError("sign_in_unavailable")
    return services


Wired = Annotated[Services, Depends(_services)]


def _signed_in(request: Request, services: Wired) -> Identity:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError("not_signed_in")
    try:
        return services.verifier.verify(token.strip())
    except NotSignedIn as error:
        raise ApiError("not_signed_in", error.reason) from None
    except SignInUnavailable:
        raise ApiError("sign_in_unavailable") from None


SignedIn = Annotated[Identity, Depends(_signed_in)]


def _body[T: _Body](model: type[T]) -> Callable[..., Coroutine[Any, Any, T]]:
    """Reads and checks the body, only for a signed-in request."""

    async def read(request: Request, identity: SignedIn) -> T:
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY_BYTES:
                raise ApiError("invalid_input")
        try:
            return model.model_validate_json(bytes(raw))
        except ValidationError as error:
            # Only the contract's own field names: an unknown name is the
            # sender's text.
            named = {
                str(e["loc"][0])
                for e in error.errors(include_url=False, include_input=False)
                if e["loc"] and e["loc"][0] in model.model_fields
            }
            raise ApiError("invalid_input", fields=sorted(named)) from None

    return read


@contextmanager
def _database(services: Services) -> Iterator[psycopg.Connection[Any]]:
    """A connection for this request. A database failure is 503; only the
    error's type and SQLSTATE are logged, never its detail (SR-21)."""
    try:
        with services.database.connect() as conn:
            yield conn
    except (psycopg.Error, ScopeError) as error:
        state = error.sqlstate if isinstance(error, psycopg.Error) else None
        log_event(
            "storage_failed", "error", exception=type(error).__name__, sqlstate=state or "none"
        )
        raise ApiError("storage_unavailable") from None


@contextmanager
def _transaction(
    services: Services, conn: psycopg.Connection[Any], scope: FamilyScope
) -> Iterator[FamilyTransaction]:
    # The expiry of any prior values a correction keeps. Nothing here corrects
    # a record; T11 sets the period. DECISION_PENDING: D06
    expires = datetime.now(UTC) + services.settings.retention_raw_text
    with family_transaction(conn, Role.APP, scope, expires) as tx:
        yield tx


def _existing_family(conn: psycopg.Connection[Any], identity: Identity) -> FamilyScope:
    scope = family.scope_for(conn, identity.subject)
    if scope is None:
        raise ApiError("not_allowed", "account_required")
    return scope


def _period(services: Services) -> str:
    return period_text(services.settings.retention_raw_text)


def _items_accepted(services: Services, record: records.ConsentRecord) -> bool:
    return all(
        record.accepted_at(key, item_version(text)) is not None
        for key, text in services.wording.items.items()
    )


def _items_ever_accepted(services: Services, record: records.ConsentRecord) -> bool:
    return all(record.first_accepted_at(key) is not None for key in services.wording.items)


def _storage_current(services: Services, record: records.ConsentRecord) -> bool:
    return record.choice is not None and record.choice.wording_version == storage_version(
        services.wording, _period(services)
    )


def _limits(services: Services, today: date) -> dict[str, int]:
    earliest, latest = birth_years(today)
    return {
        "alias_max_chars": services.settings.alias_max_chars,
        "birth_year_min": earliest,
        "birth_year_max": latest,
    }


def _session(
    services: Services, conn: psycopg.Connection[Any], scope: FamilyScope | None
) -> dict[str, Any]:
    if scope is None:
        return {
            "account": False,
            "next_step": "account",
            "storage_on": None,
            "limits": _limits(services, datetime.now(UTC).date()),
            "family_safety_mark": None,
        }
    with _transaction(services, conn, scope) as tx:
        progress = account.read_progress(tx)
        record = records.read_consent(tx)
    storage_on = record.choice.storage_on if record.choice else None
    return {
        "account": True,
        "account_ref": str(progress.account_ref),
        "next_step": next_step(
            items_accepted=_items_accepted(services, record),
            storage_on=storage_on,
            storage_wording_current=_storage_current(services, record),
            steps=progress.steps,
            has_child=progress.has_child,
        ),
        "storage_on": storage_on,
        "limits": _limits(services, progress.today),
        "family_safety_mark": None,  # reserved for T6 (CR-30)
    }


def _time(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


def _consent_view(services: Services, record: records.ConsentRecord) -> dict[str, Any]:
    wording = services.wording
    period = _period(services)
    choice = record.choice
    return {
        "items": [
            {
                "key": key,
                "text": text,
                "text_version": item_version(text),
                "accepted_at": _time(record.accepted_at(key, item_version(text))),
                "first_accepted_at": _time(record.first_accepted_at(key)),
            }
            for key, text in wording.items.items()
        ],
        "storage_wording": {
            "on": list(wording.on),
            "off": list(wording.off),
            "raw_text_period": period,
            "text_version": storage_version(wording, period),
        },
        "storage": {
            "storage_on": choice.storage_on if choice else None,
            "version": choice.version if choice else None,
            "chosen_at": _time(choice.chosen_at) if choice else None,
        },
    }


def get_session(identity: SignedIn, services: Wired) -> dict[str, Any]:
    with _database(services) as conn:
        return _session(services, conn, family.scope_for(conn, identity.subject))


def create_account(
    identity: SignedIn,
    body: Annotated[AccountCreate, Depends(_body(AccountCreate))],
    services: Wired,
) -> JSONResponse:
    with _database(services) as conn:
        scope = family.scope_for(conn, identity.subject)
        if scope is not None:
            return JSONResponse(_session(services, conn, scope), 200)
        if "\x00" in body.time_zone:
            raise ApiError("invalid_input", "time_zone_unknown", ["time_zone"])
        scope = family.new_scope()
        try:
            with _transaction(services, conn, scope) as tx:
                account.create_family(
                    tx,
                    identity.subject,
                    body.time_zone,
                    services.settings.default_prompt_hours,
                )
        except psycopg.errors.CheckViolation as error:
            if error.diag.constraint_name != "family_time_zone":
                raise
            raise ApiError("invalid_input", "time_zone_unknown", ["time_zone"]) from None
        except psycopg.errors.UniqueViolation:
            # Another request for this sign-in created the family first.
            scope = family.scope_for(conn, identity.subject)
            if scope is None:
                raise
            return JSONResponse(_session(services, conn, scope), 200)
        return JSONResponse(_session(services, conn, scope), 201)


def get_consent(identity: SignedIn, services: Wired) -> dict[str, Any]:
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        with _transaction(services, conn, scope) as tx:
            record = records.read_consent(tx)
    return _consent_view(services, record)


def accept_consent_items(
    identity: SignedIn,
    body: Annotated[ConsentItemsAccept, Depends(_body(ConsentItemsAccept))],
    services: Wired,
) -> dict[str, Any]:
    current = {key: item_version(text) for key, text in services.wording.items.items()}
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        changed: list[str] = sorted(
            {i.key for i in body.items if i.text_version != current.get(i.key)}
        )
        if changed:  # nothing is recorded
            raise ApiError("conflict", "text_changed", changed)
        with _transaction(services, conn, scope) as tx:
            records.record_agreements(tx, {i.key: i.text_version for i in body.items})
            record = records.read_consent(tx)
    return _consent_view(services, record)


def choose_storage(
    identity: SignedIn,
    body: Annotated[StorageChoice, Depends(_body(StorageChoice))],
    services: Wired,
) -> dict[str, Any]:
    with _database(services) as conn:
        scope = _existing_family(conn, identity)
        try:
            with _transaction(services, conn, scope) as tx:
                record = records.read_consent(tx)
                # The required items come first; the choice itself may be new.
                # Off needs each accepted once, in any version, so it never
                # waits for changed wording (founder, 26 Dec 2026).
                accepted = _items_accepted if body.storage_on else _items_ever_accepted
                blocked = refusal(
                    items_accepted=accepted(services, record),
                    storage_on=body.storage_on,
                    storage_wording_current=True,
                    needs_storage=False,
                )
                if blocked:
                    raise ApiError("not_allowed", blocked)
                wording = storage_version(services.wording, _period(services))
                if body.text_version != wording:
                    raise ApiError("conflict", "text_changed")
                if body.version != (record.choice.version if record.choice else None):
                    raise ApiError("conflict", "stale_version")
                records.record_choice(tx, record.choice, body.storage_on, wording)
                record = records.read_consent(tx)
        except (records.StaleChoice, psycopg.errors.UniqueViolation):
            # Another request recorded a choice at the same moment.
            raise ApiError("conflict", "stale_version") from None
    return _consent_view(services, record)


def _error_response(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ApiError)  # noqa: S101 - registered for ApiError only
    return JSONResponse(error.body, error.status)


def add_routes(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _error_response)
    app.get("/api/session", operation_id="getSession")(get_session)
    app.post("/api/account", operation_id="createAccount")(create_account)
    app.get("/api/consent", operation_id="getConsent")(get_consent)
    app.post("/api/consent/items", operation_id="acceptConsentItems")(accept_consent_items)
    app.put("/api/consent/storage", operation_id="chooseStorage")(choose_storage)
