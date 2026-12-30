"""Source decisions. Never select operator proof references."""

from uuid import UUID

from app.content_admin.common import Obj, identifier, page, require, shape
from app.content_admin.session import Connection
from app.errors import ApiError


def current(db: Connection, src: UUID) -> Obj:
    row = db.execute(
        """SELECT r.id,r.decision,r.actor,r.reason,r.recorded_at,r.decision_date
       FROM content.source_revision s LEFT JOIN LATERAL (
         SELECT id,decision,actor,reason,recorded_at,decision_date FROM content.rights_revision
         WHERE source_id=s.id ORDER BY sequence DESC LIMIT 1) r ON true WHERE s.id=%s""",
        (src,),
    ).fetchone()
    if row is None:
        raise ApiError("not_found")
    rid, decision, who, why, at, day = row
    result: Obj = dict(
        source_version_id=src, rights_revision=rid, state="unresolved", permitted_uses=[]
    )
    if rid:
        result.update(recorded_at=at, reason=why)
        if decision.get("decision") == "cleared":
            result.update(
                state="cleared", decided_on=day, permitted_uses=decision.get("permitted_uses", [])
            )
        else:
            result.update(state="restricted", restricted_by=who)
    return result


def restrict(db: Connection, src: UUID, data: Obj) -> Obj:
    shape(data, "expected_rights_revision reason")
    expected = data["expected_rights_revision"]
    why = data["reason"]
    require(isinstance(why, str) and why.strip() and len(why) <= 500)
    db.execute(
        "SELECT content.stop_source(%s,%s,%s)",
        (src, identifier(expected) if expected is not None else None, why),
    )
    return current(db, src)


def uses(db: Connection, src: UUID, q: Obj) -> Obj:
    def snapshot() -> tuple[Obj, object]:
        return current(db, src), db.execute(
            """SELECT md5(string_agg(v.id::text||':'||v.revision::text||':'||i.via,
        ',' ORDER BY v.id,i.via)) FROM content.author_impact(%s) i
        JOIN content.card_version v ON v.id=i.version_id""",
            (src,),
        ).fetchone()

    status, stamp = snapshot()
    limit, after, prefix = page(q, f"uses/{src}/{status['rights_revision']}/{stamp}")
    require(not q)
    rows = db.execute(
        """
      SELECT v.id,v.lifecycle,bool_or(i.via='situation'),
        ARRAY(SELECT c.number FROM content.card_claim c JOIN content.evidence e
             ON e.id=c.checked_evidence WHERE (c.card_version,c.revision)=(v.id,v.snapshot_revision)
             AND e.source_id=%s ORDER BY c.number)
      FROM content.author_impact(%s) i JOIN content.card_version v ON v.id=i.version_id
      WHERE (%s::uuid IS NULL OR v.id>%s)
      GROUP BY v.id ORDER BY v.id LIMIT %s""",
        (src, src, after, after, limit + 1),
    ).fetchall()
    if (status, stamp) != snapshot():
        raise ApiError("conflict", "stale_version")
    return dict(
        current=status,
        items=[
            dict(version_id=v, state=s, via_situation=sit, claim_numbers=ns)
            for v, s, sit, ns in rows[:limit]
        ],
        next_cursor=prefix + str(rows[limit - 1][0]) if len(rows) > limit else None,
    )


def evidence(db: Connection, vid: UUID, fields: Obj) -> Obj:
    result: Obj = {"sources": []}
    pointers: dict[str, list[str]] = {}
    for i, claim in enumerate(fields["claims"]):
        if "evidence" in claim:
            src = claim["evidence"]["source_version_id"]
            pointers.setdefault(src, []).append(f"/fields/claims/{i}/evidence")
    sid = fields.get("situation_version_id")
    if sid:
        result["situation"] = situation(db, sid)
        for n, link in enumerate(result["situation"]["evidence"]):
            pointers.setdefault(str(link["source_version_id"]), []).append(
                f"/situation/evidence/{n}"
            )
    rows = db.execute(
        """SELECT DISTINCT s.id,s.external_key,s.metadata,r.id,r.decision,r.decision_date
       FROM content.card_version v JOIN content.evidence e ON e.situation=%s OR EXISTS (
          SELECT FROM content.card_claim c WHERE c.checked_evidence=e.id AND
          (c.card_version,c.revision)=(v.id,v.snapshot_revision))
       JOIN content.source_revision s ON s.id=e.source_id
       JOIN content.rights_revision r ON r.id=e.rights_id WHERE v.id=%s ORDER BY s.id,r.id""",
        (sid, vid),
    ).fetchall()
    for src, key, metadata, rid, decision, day in rows:
        if not metadata.get("url"):
            raise ApiError("storage_unavailable")
        item = {k: metadata[k] for k in ("citation", "url", "population", "limitations", "licence")}
        item.update(
            source_version_id=src,
            source_key=key,
            rights_revision=rid,
            current=current(db, src),
            evidence_pointers=pointers[str(src)],
            flag=decision["flag"],
            permitted_uses=decision.get("permitted_uses", []),
        )
        for k in ("decision", "decision_reference", "notes"):
            if k in decision:
                item[k] = decision[k]
        if day:
            item["decided_on"] = day
        result["sources"].append(item)
    return result


def situation(db: Connection, sid: UUID) -> Obj:
    row = db.execute(
        "SELECT external_key,fields FROM content.situation_revision WHERE id=%s", (sid,)
    ).fetchone()
    if not row or not row[1].get("description") or not row[1].get("risk"):
        raise ApiError("storage_unavailable")
    links: list[Obj] = []
    for src, passage, location in db.execute(
        "SELECT source_id,passage,location FROM content.evidence WHERE situation=%s ORDER BY id",
        (sid,),
    ).fetchall():
        links.append(dict(source_version_id=src, passage=passage, location=location))
    return dict(
        version_id=sid,
        external_id=row[0],
        description=row[1]["description"],
        risk=row[1]["risk"],
        evidence=links,
    )
