"""Staged author-only import routes. No registration in the ordinary app."""

from uuid import UUID

from fastapi import FastAPI, Request, Response
from starlette.concurrency import run_in_threadpool

from app.content_admin.common import Obj, identifier, require
from app.content_admin.import_store import compare, receipt, transfer
from app.content_admin.intake import Plan, prepare
from app.content_admin.pack_shape import errors
from app.content_admin.session import Connection, author, run
from app.content_admin.wire import body
from app.errors import ApiError
from app.routes import SignedIn, Wired


def inspect_batch(db: Connection, actor: Obj, plan: Plan) -> Obj:
    author(db, actor)
    compare(db, plan)
    return plan.report


def register_imports(app: FastAPI) -> None:
    @app.post("/api/admin/imports/check", operation_id="checkDraftFile")
    async def check(
        request: Request, response: Response, identity: SignedIn, services: Wired
    ) -> Obj:
        response.headers["Cache-Control"] = "no-store"
        await run_in_threadpool(run, services, identity.subject, author)
        require(not request.query_params)
        plan = await run_in_threadpool(prepare, await body(request))

        def work(db: Connection, actor: Obj) -> Obj:
            return inspect_batch(db, actor, plan)

        return await run_in_threadpool(run, services, identity.subject, work)

    @app.post("/api/admin/imports", operation_id="commitDraftFile")
    async def commit(
        request: Request, response: Response, identity: SignedIn, services: Wired
    ) -> Obj:
        response.headers["Cache-Control"] = "no-store"
        await run_in_threadpool(run, services, identity.subject, author)
        require(not request.query_params)
        data = await body(request)
        require(await run_in_threadpool(valid_envelope, data))
        key = identifier(data["receipt_id"])
        plan = await run_in_threadpool(prepare, data["file"])
        if plan.digest.hex() != data["checked_fingerprint"]:
            raise ApiError("conflict", "text_changed")

        def write(db: Connection, actor: Obj) -> UUID:
            author(db, actor)
            return transfer(db, plan, key)

        await run_in_threadpool(run, services, identity.subject, write, retry=False, importing=True)
        return await run_in_threadpool(read, services, identity, str(key))

    def read(services: Wired, identity: SignedIn, receipt_id: str) -> Obj:
        def fetch(db: Connection, actor: Obj) -> Obj:
            author(db, actor)
            return receipt(db, identifier(receipt_id))

        return run(services, identity.subject, fetch)

    @app.get("/api/admin/imports/{receipt_id}", operation_id="getImportReceipt")
    def get(receipt_id: str, response: Response, identity: SignedIn, services: Wired) -> Obj:
        response.headers["Cache-Control"] = "no-store"
        return read(services, identity, receipt_id)


def valid_envelope(data: Obj) -> bool:
    return next(errors("FileCommit", data), None) is None
