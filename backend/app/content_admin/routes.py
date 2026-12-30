"""Staff endpoints. Authenticate before parsing and recheck inside each mutation."""

import psycopg
from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool

from app.content_admin import assets, cards, detail, queue, rights, selections
from app.content_admin.common import Obj, blocked, identifier, require
from app.content_admin.session import Connection, run, stop_transaction
from app.content_admin.wire import body, canonical
from app.errors import ApiError
from app.routes import SignedIn, Wired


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
            await run_in_threadpool(run, services, identity.subject, check)
            data = await body(
                request, limit=16384 if operation == "restrictSource" else 32 * 1024 * 1024
            )
            require(b"\\u0000" not in canonical(data))

        def work(db: Connection, actor: Obj) -> Obj:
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
                raise ApiError(
                    "conflict", "id_reused" if operation.startswith("create") else "stale_version"
                ) from None
            except (psycopg.errors.NoDataFound, psycopg.errors.ForeignKeyViolation):
                raise ApiError("not_found") from None
            except psycopg.errors.CheckViolation as exc:
                if exc.diag.constraint_name == "setting_sequence":
                    raise ApiError("conflict", "stale_version") from None
                raise blocked(
                    exc.diag.constraint_name or "incomplete_metadata", "/fields"
                ) from None
            except (psycopg.DataError, psycopg.IntegrityError):
                raise ApiError("invalid_input") from None

        runner = stop_transaction if operation == "restrictSource" else run
        return await run_in_threadpool(runner, services, identity.subject, work)

    app.add_api_route("/api/admin/" + path, handle, methods=[method], operation_id=operation)
