"""Staff endpoints. Authenticate before parsing and recheck inside each mutation."""

from uuid import UUID

import psycopg
from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool

from app.content_admin import assets, cards, detail, queue, rights, selections
from app.content_admin.common import Obj, blocked, identifier, require
from app.content_admin.session import Connection, alarm, run, stop_transaction
from app.content_admin.wire import body
from app.errors import ApiError
from app.routes import SignedIn, Wired


def contains_null(value: object) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, list):
        return any(contains_null(v) for v in value)
    if isinstance(value, dict):
        return any(contains_null(k) or contains_null(v) for k, v in value.items())
    return False


def register(app: FastAPI) -> None:
    for resource, name in (("cards", "Card"), ("assets", "ReviewAsset")):
        route(app, "GET", resource, "list" + name + "s")
        route(app, "POST", resource, "create" + name, "author")
        version = resource + "/{version_id}"
        route(app, "GET", version, "getCardVersion" if resource == "cards" else "getReviewAsset")
        route(
            app,
            "PUT",
            version,
            "saveCardDraft" if resource == "cards" else "saveReviewDraft",
            "author",
        )
        route(app, "POST", version + "/transition", "transition" + name)
    route(app, "GET", "draft-access", "getDraftAccess", "publisher")
    route(app, "POST", "draft-access", "changeDraftAccess", "publisher")
    route(app, "GET", "catalog", "listAuthorCatalog", "author")
    route(app, "GET", "sources/{source_version_id}/uses", "getSourceUses", "author")
    route(app, "POST", "sources/{source_version_id}/restrictions", "restrictSource", "author")
    route(app, "GET", "creations/{request_id}", "getCreation", "author")


def route(
    app: FastAPI, method: str, path: str, operation: str, permission: str | None = None
) -> None:
    def check(db: Connection, actor: Obj) -> None:
        if permission and permission not in actor["roles"]:
            raise ApiError("not_allowed")

    async def handle(
        identity: SignedIn, services: Wired, request: Request, response: Response
    ) -> Obj:
        response.headers["Cache-Control"] = "no-store"
        data: Obj = {}
        if method != "GET":
            preflight = stop_transaction if operation == "restrictSource" else run
            try:
                await run_in_threadpool(preflight, services, identity.subject, check)
            except ApiError as error:
                # On a roster outage only, classify the signed request for the alarm.
                # Preserve the original refusal and never log the submitted body.
                if operation == "transitionCard" and error.status == 503:
                    try:
                        action = (await body(request)).get("action")
                    except ApiError:
                        action = None
                    if action in ("hold", "withdraw"):
                        alarm(error)
                raise
            data = await body(
                request, limit=16384 if operation == "restrictSource" else 32 * 1024 * 1024
            )
            require(not contains_null(data))

        def work(db: Connection, actor: Obj) -> Obj | UUID:
            check(db, actor)
            q = dict(request.query_params)
            require(
                len(q) == len(request.query_params.multi_items()) and (method == "GET" or not q)
            )
            params = request.path_params
            if params and operation != "getSourceUses":
                require(not q)
            index = getattr(app.state, "content_index", None)
            try:
                if operation == "getCreation":
                    return selections.receipt(db, identifier(params["request_id"]))
                if operation == "listAuthorCatalog":
                    return selections.catalog(db, q)
                if operation == "getDraftAccess":
                    return selections.access(db, q)
                if operation == "changeDraftAccess":
                    if data.get("enabled") is True and not getattr(
                        services.settings, "allow_placeholders", False
                    ):
                        raise ApiError("not_allowed")
                    return selections.change(db, actor, data)
                if "source_version_id" in params:
                    src = identifier(params["source_version_id"])
                    return (
                        rights.uses(db, src, q)
                        if method == "GET"
                        else rights.restrict(db, src, data)
                    )
                vid = identifier(params["version_id"]) if params else None
                if path.startswith("assets"):
                    if method == "GET":
                        return assets.detail(db, actor, vid) if vid else assets.listing(db, q)
                    return assets.write(db, actor, vid, data, method == "PUT")
                if vid is None:
                    return (
                        queue.summaries(db, q) if method == "GET" else cards.create(db, actor, data)
                    )
                if method == "GET":
                    return detail.detail(db, actor, vid, index)
                if method == "PUT":
                    return cards.save(db, actor, vid, data)
                return cards.transition(db, actor, vid, data, index)
            except psycopg.errors.SerializationFailure:
                raise ApiError("conflict", "stale_version") from None
            except psycopg.errors.UniqueViolation:
                if operation == "changeDraftAccess":
                    raise ApiError("conflict", "stale_version") from None
                if operation.startswith("create"):
                    raise ApiError("conflict", "id_reused") from None
                raise blocked("duplicate", "/fields" if method == "PUT" else "/action") from None
            except (psycopg.errors.NoDataFound, psycopg.errors.ForeignKeyViolation):
                raise ApiError("not_found") from None
            except psycopg.errors.CheckViolation as exc:
                if exc.diag.constraint_name == "setting_sequence":
                    raise ApiError("conflict", "stale_version") from None
                pointer = "/action" if operation.startswith("transition") else "/fields"
                code = {
                    "invalid_snapshot": "incomplete_metadata",
                    "search_evidence": "index_unavailable",
                    "question_pinned": "in_use",
                    "asset_in_use": "in_use",
                    "template_approval": "dependency",
                }.get(exc.diag.constraint_name or "", "invalid_input")
                raise blocked(code, pointer) from None
            except (psycopg.DataError, psycopg.IntegrityError):
                raise ApiError("invalid_input") from None

        stopping = operation == "restrictSource" or (
            operation == "transitionCard" and data.get("action") in ("hold", "withdraw")
        )
        runner = stop_transaction if stopping else run
        result = await run_in_threadpool(
            runner,
            services,
            identity.subject,
            work,
            wait_for_import=operation in ("saveCardDraft", "createCard", "restrictSource"),
        )
        if isinstance(result, dict):
            return result
        # A response failure cannot roll back or retry the committed decision.
        key = result

        def readback(db: Connection, actor: Obj) -> Obj:
            check(db, actor)
            if operation == "restrictSource":
                return rights.current(db, key)
            if path.startswith("assets"):
                return assets.detail(db, actor, key)
            return detail.detail(db, actor, key, getattr(app.state, "content_index", None))

        return await run_in_threadpool(runner, services, identity.subject, readback)

    app.add_api_route("/api/admin/" + path, handle, methods=[method], operation_id=operation)
