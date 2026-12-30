"""Publisher-only draft controls and author selection lists."""

from uuid import UUID

from app.content_admin import rights
from app.content_admin.common import Obj, identifier, page, require, shape
from app.content_admin.session import Connection
from app.errors import ApiError


def receipt(db: Connection, key: UUID) -> Obj:
    row = db.execute(
        """SELECT resource,version_id,created_at FROM content.creation_receipt
        WHERE request_id=%s""",
        (key,),
    ).fetchone()
    if row is None:
        raise ApiError("not_found")
    return dict(request_id=key, resource=row[0], version_id=row[1], created_at=row[2])


_ACCESS = """
WITH latest AS (
    SELECT DISTINCT ON (card_version,question_version)
       CASE WHEN card_version IS NULL THEN 'question' ELSE 'card' END AS scope,
       coalesce(card_version,question_version) AS vid,sequence,allowed,changed_by,changed_at,reason
    FROM content.preview_exception ORDER BY card_version,question_version,sequence DESC
), settings AS (
    SELECT * FROM latest UNION ALL
    SELECT 'global',NULL::uuid,coalesce(s.sequence,0),coalesce(s.enabled,false),
        s.changed_by,s.changed_at,s.reason
    FROM (VALUES(1)) seed(n) LEFT JOIN LATERAL (
        SELECT sequence,enabled,changed_by,changed_at,reason FROM content.setting_change
        WHERE setting='draft_citation' ORDER BY sequence DESC LIMIT 1
    ) s ON true
)
SELECT scope,vid,sequence,allowed,changed_by,changed_at,reason FROM settings
WHERE %s::uuid IS NULL OR vid>%s ORDER BY vid NULLS FIRST LIMIT %s
"""


def entry(row: tuple[object, ...]) -> Obj:
    scope, version, seq, enabled, by, at, why = row
    target: Obj = dict(scope=scope)
    if version:
        target["version_id"] = version
    result: Obj = dict(target=target, sequence=seq, enabled=enabled)
    if by:
        result.update(changed_by=by, changed_at=at, reason=why)
    return result


def access(db: Connection, q: Obj) -> Obj:
    limit, after, prefix = page(q, "access")
    require(not q)
    rows = db.execute(_ACCESS, (after, after, limit + 1)).fetchall()
    return dict(
        items=[entry(row) for row in rows[:limit]],
        next_cursor=prefix + str(rows[limit - 1][1] or UUID(int=0)) if len(rows) > limit else None,
    )


def change(db: Connection, actor: Obj, data: Obj) -> Obj:
    shape(data, "target expected_sequence enabled reason")
    target = data["target"]
    shape(target, "scope", "version_id")
    scope = target["scope"]
    require(scope in ("global", "card", "question"))
    require(("version_id" in target) == (scope != "global"))
    vid = identifier(target["version_id"]) if scope != "global" else None
    seq = data["expected_sequence"]
    why = data["reason"]
    require(type(seq) is int and 0 <= seq < 2**63 - 1 and type(data["enabled"]) is bool)
    require(isinstance(why, str) and 0 < len(why) <= 500 and why.strip())
    args = (seq + 1, data["enabled"], actor["staff_id"], why)
    if scope == "global":
        row = db.execute(
            """INSERT INTO content.setting_change
            (id,setting,sequence,enabled,changed_by,reason)
            VALUES(gen_random_uuid(),'draft_citation',%s,%s,%s,%s)
            RETURNING sequence,enabled,changed_by,changed_at,reason""",
            args,
        ).fetchone()
    else:
        row = db.execute(
            """INSERT INTO content.preview_exception
            (id,card_version,question_version,sequence,allowed,changed_by,reason)
            VALUES(gen_random_uuid(),%s,%s,%s,%s,%s,%s)
            RETURNING sequence,allowed,changed_by,changed_at,reason""",
            (vid if scope == "card" else None, vid if scope == "question" else None, *args),
        ).fetchone()
    if not row:
        raise ApiError("storage_unavailable")
    return entry((scope, vid, *row))


_CATALOG = {
    "registry": """SELECT md5(key)::uuid,key,kind,category FROM content.asset_registry
        WHERE %s::uuid IS NULL OR key>(
            SELECT key FROM content.asset_registry WHERE md5(key)::uuid=%s)
        ORDER BY key LIMIT %s""",
    "fact": """SELECT id,key,definition,value_type FROM content.fact_revision
        WHERE %s::uuid IS NULL OR id>%s ORDER BY id LIMIT %s""",
    "situation": """SELECT id,external_key,fields FROM content.situation_revision
        WHERE %s::uuid IS NULL OR id>%s ORDER BY id LIMIT %s""",
    "source": """SELECT id,external_key,metadata FROM content.source_revision
        WHERE %s::uuid IS NULL OR id>%s ORDER BY id LIMIT %s""",
}


def catalog(db: Connection, q: Obj) -> Obj:
    limit, after, prefix = page(q, "catalog")
    require(set(q) == {"kind"} and q["kind"] in _CATALOG)
    kind = q["kind"]
    rows = db.execute(_CATALOG[kind], (after, after, limit + 1)).fetchall()
    items = []
    for row in rows[:limit]:
        vid, key = row[:2]
        item: Obj
        if kind == "registry":
            item = dict(key=key, kind=row[2], category=row[3])
        elif kind == "fact":
            item = dict(fact_version_id=vid, key=key, definition=row[2], value_type=row[3])
        elif kind == "situation":
            item = rights.situation(db, vid)
        else:
            meta = row[2]
            status = rights.current(db, vid)
            record = db.execute(
                "SELECT decision FROM content.rights_revision WHERE id=%s",
                (status["rights_revision"],),
            ).fetchone()
            if not meta.get("url"):
                raise ApiError("storage_unavailable")
            item = {k: meta[k] for k in ("citation", "url", "population", "limitations", "licence")}
            item.update(
                source_version_id=vid,
                source_key=key,
                current=status,
                rights_revision=status["rights_revision"],
                evidence_pointers=[],
                flag=record[0]["flag"] if record else "unresolved",
                permitted_uses=status["permitted_uses"],
            )
            if record:
                for field in ("decision", "decision_reference", "notes"):
                    if field in record[0]:
                        item[field] = record[0][field]
                if "decided_on" in status:
                    item["decided_on"] = status["decided_on"]
        items.append(item)
    return dict(
        kind=kind,
        items=items,
        next_cursor=prefix + str(rows[limit - 1][0]) if len(rows) > limit else None,
    )
