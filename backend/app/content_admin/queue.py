"""Select the highest matching version per identity, then look up live metadata."""

from uuid import UUID

from app.content_admin.common import Obj, calendar, page, require
from app.content_admin.session import Connection

_BANDS = {"5-8": (60, 107), "9-11": (108, 143), "12-15": (144, 191)}

_USABLE = """p.review_date>(clock_timestamp() AT TIME ZONE 'UTC')::date
    AND NOT pa.placeholder AND NOT pa.synthetic AND pa.approval_state='approved'
    AND NOT content.blocked(p.id)
    AND EXISTS (SELECT FROM content.card_search s WHERE s.card_version=p.id
        AND s.reviewed_hash=pa.hash)
    AND NOT EXISTS (SELECT FROM content.card_condition c
        JOIN content.asset q ON q.id=c.question_version
        WHERE (c.card_version,c.revision)=(p.id,p.snapshot_revision)
          AND (q.approval_state<>'approved' OR q.placeholder OR q.synthetic OR q.review_date IS NULL
             OR q.review_date<=(clock_timestamp() AT TIME ZONE 'UTC')::date))"""

_SUMMARY = """
WITH matches AS (
 SELECT v.id,v.card,v.version,v.lifecycle,v.revision,v.review_date,a.placeholder,a.synthetic,
        encode(d.hash,'hex') digest,d.fields->>'title' title,
        (d.fields->>'content_class')::int class,holds.held,
        row_number() OVER (PARTITION BY v.card ORDER BY v.version DESC) AS position
 FROM content.card_version v
 JOIN content.asset a ON a.id=v.asset
 JOIN content.draft_revision d ON (d.card_version,d.revision)=(v.id,v.snapshot_revision)
 CROSS JOIN LATERAL (SELECT EXISTS (
    SELECT FROM content.serving_restriction h WHERE h.card=v.card
    AND h.origin IN ('clinician','import','migration')
    AND NOT EXISTS(SELECT FROM content.resolution r WHERE r.restriction=h.id)
    AND (h.all_versions OR EXISTS(SELECT FROM content.restriction_version rv
         WHERE rv.restriction=h.id AND rv.version=v.id))) AS held) holds
 WHERE (%(parent)s::uuid IS NULL OR v.card=%(parent)s)
 AND (%(after)s::uuid IS NULL OR v.card>%(after)s)
 AND (%(state)s::text IS NULL OR v.lifecycle=%(state)s)
 AND (%(class)s::int IS NULL OR (d.fields->>'content_class')::int=%(class)s)
 AND (%(placeholder)s::boolean IS NULL OR a.placeholder=%(placeholder)s)
 AND (%(held)s::boolean IS NULL OR holds.held=%(held)s)
 AND (%(due)s::date IS NULL OR (v.lifecycle IN ('approved','published')
     AND v.review_date<=%(due)s))
 AND (d.fields->>'age_min_months')::int<=%(high)s
 AND (d.fields->>'age_max_months')::int>=%(low)s
)
SELECT jsonb_strip_nulls(jsonb_build_object(
 'version_id',m.id,'card_id',m.card,'version',m.version,'state',m.lifecycle,
 'revision',m.revision,'hash',m.digest,'title',m.title,'content_class',m.class,
 'placeholder',m.placeholder,'synthetic',m.synthetic,'review_date',m.review_date,'held',m.held,
 'latest_version_id',latest.id,'latest_version',latest.version,
 'published',CASE WHEN p.id IS NOT NULL THEN jsonb_build_object(
    'version_id',p.id,'revision',p.revision,'hash',encode(pa.hash,'hex'),'state',p.lifecycle) END,
 'published_review_date',p.review_date,
 'serving_version_id',CASE WHEN live.ok THEN p.id END,
 'serving_version',CASE WHEN live.ok THEN p.version END))
FROM matches m
JOIN LATERAL (SELECT id,version FROM content.card_version WHERE card=m.card
              ORDER BY version DESC LIMIT 1) latest ON true
LEFT JOIN content.card_version p ON p.card=m.card AND p.lifecycle='published'
    AND p.revision IS NOT NULL
LEFT JOIN content.asset pa ON pa.id=p.asset
CROSS JOIN LATERAL (SELECT @usable@ AS ok) live
WHERE m.position=1 OR %(parent)s::uuid IS NOT NULL
ORDER BY m.card,m.version DESC LIMIT %(size)s
""".replace("@usable@", _USABLE)


def summaries(db: Connection, q: Obj, parent: UUID | None = None) -> Obj:
    size, after, prefix = page(q, "cards")
    require(set(q) <= set("state age_band content_class placeholder held due_by".split()))
    require(q.get("state", "draft") in ("draft", "in_review", "approved", "published", "withdrawn"))
    require(q.get("age_band", "5-8") in _BANDS)
    low, high = _BANDS.get(q.get("age_band", ""), (60, 191))
    require(q.get("content_class", "1") in ("1", "2", "3", "4", "5"))
    flags = {None: None, "true": True, "false": False}
    require(q.get("held") in flags and q.get("placeholder") in flags)
    params = {
        "parent": parent,
        "size": None if parent else size + 1,
        "after": after,
        "low": low,
        "high": high,
        "state": q.get("state"),
        "class": int(q["content_class"]) if "content_class" in q else None,
        "due": calendar(q["due_by"]) if "due_by" in q else None,
        "held": flags[q.get("held")],
        "placeholder": flags[q.get("placeholder")],
    }
    rows = [r[0] for r in db.execute(_SUMMARY, params).fetchall()]
    if not parent and len(rows) > size:
        return dict(items=rows[:size], next_cursor=prefix + rows[size - 1]["card_id"])
    return dict(items=rows, next_cursor=None)


def usable(db: Connection, vid: UUID) -> bool:
    query = (
        "SELECT 1 FROM content.card_version p JOIN content.asset pa ON pa.id=p.asset "
        "WHERE p.id=%s AND p.lifecycle='published' AND p.revision IS NOT NULL AND @usable@".replace(
            "@usable@", _USABLE
        )
    )
    return db.execute(query, (vid,)).fetchone() is not None
