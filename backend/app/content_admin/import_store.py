"""Atomic staff-only draft transfer over the existing content entry points."""

from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from app.content_admin.common import Obj, blocked
from app.content_admin.intake import Plan, uid
from app.content_admin.session import Connection
from app.content_admin.wire import fingerprint
from app.errors import ApiError


def receipt(db: Connection, key: UUID) -> Obj:
    header = db.execute(
        """SELECT fingerprint,actor,committed_at FROM content.import_receipt
        WHERE id=%s AND actor=content.actor('author')""",
        (key,),
    ).fetchone()
    if not header:
        raise ApiError("not_found")
    lines = db.execute(
        """SELECT i.external_key,i.version,i.fingerprint,v.card,v.id,l.created,l.held
        FROM content.receipt_line l JOIN content.import_item i ON i.card_version=l.card_version
        JOIN content.card_version v ON v.id=i.card_version
        WHERE l.receipt=%s ORDER BY i.external_key,i.version""",
        (key,),
    ).fetchall()
    if not lines:
        raise ApiError("storage_unavailable")
    return dict(
        receipt_id=key,
        fingerprint=bytes(header[0]).hex(),
        author_id=header[1],
        committed_at=header[2],
        items=[
            dict(
                source=dict(card_id=ext, version=version, fingerprint=bytes(digest).hex()),
                card_id=card,
                version_id=vid,
                outcome="created" if created else "unchanged",
                held_at_import=held,
            )
            for ext, version, digest, card, vid, created, held in lines
        ],
    )


def compare(db: Connection, plan: Plan) -> set[str]:
    """Check identities without writing, including graph changes behind the same card bytes."""
    existing: set[str] = set()
    rows = db.execute(
        """SELECT s.fields#>>'{handoff,original,card_id}',encode(s.fingerprint,'hex')
        FROM content.draft_revision d JOIN content.situation_revision s
        ON s.id=(d.fields->>'situation_version_id')::uuid
        WHERE d.revision=1 AND s.fields#>>'{handoff,original,card_id}'=ANY(%s::text[])""",
        (list(plan.selected),),
    ).fetchall()
    for key, digest in rows:
        if plan.graph.get(key) == digest:
            plan.unchanged.add(key)
        else:
            code = "clinical_hold_review" if key in plan.held else "already_transferred"
            plan.problem(code, "/selection", {key})
            plan.conflict = True
    for (key,) in db.execute(
        """SELECT external_key FROM content.import_item
            WHERE external_key=ANY(%s::text[])""",
        (list(plan.selected),),
    ).fetchall():
        if key not in plan.unchanged and key not in plan.failed:
            plan.problem("already_transferred", "/selection", {key})
            plan.conflict = True
    sources = plan.dependencies.get("source", {})
    rights = {r["source_id"]: r for r in plan.dependencies.get("rights", {}).values()}
    for source_id, external, digest, capture, decision in db.execute(
        """
        SELECT s.id::text,s.external_key,encode(s.fingerprint,'hex'),encode(s.capture_hash,'hex'),
            (SELECT r.id::text FROM content.rights_revision r
             WHERE r.source_id=s.id ORDER BY r.sequence LIMIT 1)
        FROM content.source_revision s WHERE s.external_key=ANY(%s::text[])""",
        ([s["external_key"] for s in sources.values()],),
    ).fetchall():
        if source_id in sources:
            source = sources[source_id]
            if (digest, capture, decision) != (
                source["fingerprint"],
                source["capture_hash"],
                rights[source_id]["id"],
            ):
                plan.problem(
                    "source_revision_review", "/dependencies/sources", plan.refs[source_id]
                )
                plan.conflict = True
            existing.update((source_id, rights[source_id]["id"]))
        else:
            # Never make a new immutable identity to bypass an existing rights decision.
            for ref, src in sources.items():
                if src["external_key"] == external:
                    plan.problem("source_revision_review", "/dependencies/sources", plan.refs[ref])
                    plan.conflict = True
    for (sid,) in db.execute(
        """SELECT id::text FROM content.situation_revision
             WHERE id=ANY(%s::uuid[])""",
        (list(plan.dependencies.get("situation", {})),),
    ).fetchall():
        existing.add(sid)
    facts = plan.dependencies.get("fact", {})
    for fid, key, version, definition, kind, stable in db.execute(
        """SELECT id::text,key,version,
         definition,value_type,fact::text FROM content.fact_revision WHERE key=ANY(%s::text[])""",
        ([f["key"] for f in facts.values()],),
    ).fetchall():
        for ref, f in facts.items():
            if key != f["key"]:
                continue
            if stable != f["fact"] or (
                version == f["version"]
                and (fid, definition, kind) != (ref, f["definition"], f["value_type"])
            ):
                plan.problem("fact_revision_review", "/dependencies/bindings", plan.refs[ref])
                plan.conflict = True
            if fid == ref:
                existing.add(ref)
    registry = {
        r[0]
        for r in db.execute(
            """SELECT key FROM content.asset_registry
        WHERE kind='question' AND category='clinical' AND key=ANY(%s::text[])""",
            (list(plan.questions),),
        ).fetchall()
    }
    for key in plan.questions.keys() - registry:
        plan.problem("question_not_registered", "/dependencies/bindings", plan.refs[key])
    for key, vid, v, fields in db.execute(
        """
        SELECT DISTINCT ON (a.id) d.fields->>'key',a.id::text,a.version,d.fields
        FROM content.asset a JOIN content.asset_decision d ON d.asset=a.id
        WHERE a.kind='question' AND d.fields->>'key'=ANY(%s::text[])
        ORDER BY a.id,d.revision DESC""",
        (list(plan.questions),),
    ).fetchall():
        requested = plan.question_versions[key]
        if v == requested and uid("question", key, v) == vid and fields == plan.questions[key]:
            existing.add(vid)
        elif v == requested:
            plan.problem("question_revision_review", "/dependencies/bindings", plan.refs[key])
            plan.conflict = True
    for key, version in plan.question_versions.items():
        if version != 1 and uid("question", key, version) not in existing:
            plan.problem("question_successor_required", "/dependencies/bindings", plan.refs[key])
    return existing


def rejected_file(plan: Plan) -> ApiError:
    if plan.conflict:
        return ApiError("conflict")
    error = blocked("invalid_input")
    error.body = {"issues": plan.issues}
    return error


def transfer(db: Connection, plan: Plan, key: UUID) -> UUID:
    # Match 0003 lock order. Serialize the whole graph, including shared sources.
    db.execute("SELECT pg_advisory_xact_lock(70408,0)")
    db.execute("SELECT pg_advisory_xact_lock(70405,hashtext(%s))", (str(key),))
    old = db.execute(
        """SELECT fingerprint FROM content.import_receipt
        WHERE id=%s AND actor=content.actor('author')""",
        (key,),
    ).fetchone()
    if old:
        if bytes(old[0]) != plan.digest:
            raise ApiError("conflict", "id_reused")
        return key
    known = compare(db, plan)
    if (
        plan.failed
        or plan.omitted
        or len(plan.items) != len(plan.selected)
        or any(x["severity"] == "blocking" for x in plan.issues)
    ):
        raise rejected_file(plan)
    path = "/dependencies"
    try:
        for group in ("source", "rights", "situation", "situation_evidence", "fact"):
            pending = []
            for ref, doc in sorted(plan.dependencies.get(group, {}).items()):
                if ref in known or (group == "situation_evidence" and doc["situation"] in known):
                    continue
                pending.append(doc)
            if pending:
                path = "/dependencies/" + {
                    "fact": "bindings",
                    "rights": "rights_register",
                    "situation_evidence": "situations",
                }.get(group, group + "s")
                db.execute(
                    """SELECT content.add_dependency(%s,entry)
                    FROM jsonb_array_elements(%s::jsonb) AS t(entry)""",
                    (group, Jsonb(pending)),
                )
        path = "/dependencies/bindings"
        for name, fields in sorted(plan.questions.items()):
            vid = uid("question", name, plan.question_versions[name])
            if vid in known:
                continue
            body = dict(kind="question", placeholder=False, synthetic=False, fields=fields)
            db.execute(
                "SELECT content.review_asset(%s,'create',0,NULL,%s,%s)",
                (vid, Jsonb(body), fingerprint(fields)),
            )
        path = "/dependencies/cards"
        db.execute("SELECT content.import_drafts(%s,%s,%s)", (key, plan.digest, Jsonb(plan.items)))
        db.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except psycopg.errors.UniqueViolation as error:
        if error.diag.constraint_name == "receipt_reused":
            raise ApiError("conflict", "id_reused") from None
        raise ApiError("conflict") from None
    except psycopg.errors.ForeignKeyViolation as error:
        if error.diag.constraint_name == "contributor_verified_editor_fkey":
            raise blocked("unknown_editor", "/dependencies/inventory") from None
        raise blocked("missing_dependency", path) from None
    except (psycopg.errors.CheckViolation, psycopg.errors.NoDataFound, psycopg.DataError) as error:
        codes = {
            "condition_type": "invalid_operand",
            "invalid_snapshot": "invalid_card",
            "invalid_import": "inventory_mismatch",
            "reserved_staff_subject": "invalid_editor",
        }
        raise blocked(
            codes.get(error.diag.constraint_name or "", "dependency_rejected"), path
        ) from None
    except psycopg.errors.SerializationFailure:
        raise ApiError("conflict") from None
    return key
