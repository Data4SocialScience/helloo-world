"""Source decisions. Never select operator proof references."""

from uuid import UUID

from app.content_admin.common import Obj, identifier, page, require, shape
from app.content_admin.session import Connection
from app.errors import ApiError

MISSING = "[missing]"


def source_fields(meta: Obj) -> Obj:
    return {
        k: meta.get(k) or MISSING
        for k in ("citation", "url", "population", "limitations", "licence")
    }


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


def restrict(db: Connection, src: UUID, data: Obj) -> UUID:
    shape(data, "expected_rights_revision reason")
    expected = data["expected_rights_revision"]
    why = data["reason"]
    require(isinstance(why, str) and why.strip() and len(why) <= 500)
    db.execute(
        "SELECT content.stop_source(%s,%s,%s)",
        (src, identifier(expected) if expected is not None else None, why),
    )
    return src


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
    sid = fields.get("situation_version_id")
    if sid:
        result["situation"] = situation(db, sid)
        # Outside comments are context only, pinned to the original imported draft.
        review = db.execute(
            """
            SELECT s.fields#>'{handoff,inventory,prior_review}'
            FROM content.draft_revision d JOIN content.situation_revision s
            ON s.id=(d.fields->>'situation_version_id')::uuid
            WHERE d.card_version=%s AND d.revision=1 AND d.hash=
              decode(s.fields#>>'{handoff,original,fingerprint}','hex')
            """,
            (vid,),
        ).fetchone()
        if (
            review
            and isinstance(review[0], list)
            and all(isinstance(x, str) and x for x in review[0])
        ):
            result["prior_review"] = review[0]
    # A claim and a situation can cite the same source at different decisions.
    # Resolve pointers by the immutable evidence row, never by source alone.
    rows = db.execute(
        """
      WITH links AS (
        SELECT c.checked_evidence AS evidence_id, '/fields/claims/'||
           (claim.pos-1)::text||'/evidence' AS pointer
        FROM content.card_version v JOIN content.card_claim c
          ON (c.card_version,c.revision)=(v.id,v.snapshot_revision)
        JOIN content.draft_revision d ON (d.card_version,d.revision)=(v.id,v.snapshot_revision)
        CROSS JOIN LATERAL jsonb_array_elements(d.fields->'claims') WITH ORDINALITY claim(x,pos)
        WHERE v.id=%s AND (claim.x->>'number')::int=c.number
        UNION ALL
        SELECT id,'/situation/evidence/'||(row_number() OVER (ORDER BY id)-1)::text
        FROM content.evidence WHERE situation=%s
      )
      SELECT s.id,s.external_key,s.metadata,r.id,r.decision,r.decision_date,
          array_agg(l.pointer ORDER BY l.pointer)
      FROM links l JOIN content.evidence e ON e.id=l.evidence_id
      JOIN content.source_revision s ON s.id=e.source_id
      JOIN content.rights_revision r ON r.id=e.rights_id
      GROUP BY s.id,r.id ORDER BY s.id,r.id""",
        (vid, sid),
    ).fetchall()
    for src, key, metadata, rid, decision, day, pointers in rows:
        item = source_fields(metadata)
        item.update(
            source_version_id=src,
            source_key=key,
            rights_revision=rid,
            current=current(db, src),
            evidence_pointers=pointers,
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
    if not row:
        raise ApiError("not_found")
    links: list[Obj] = []
    for src, passage, location in db.execute(
        "SELECT source_id,passage,location FROM content.evidence WHERE situation=%s ORDER BY id",
        (sid,),
    ).fetchall():
        links.append(dict(source_version_id=src, passage=passage, location=location))
    return dict(
        version_id=sid,
        external_id=row[0],
        description=row[1].get("description") or MISSING,
        risk=row[1].get("risk") or MISSING,
        evidence=links,
    )
