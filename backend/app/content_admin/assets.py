"""Review assets stay versioned independently of the cards that reference them."""

from uuid import UUID, uuid5

from psycopg.types.json import Jsonb

from app.content_admin.common import Obj, blocked, calendar, guard, identifier, page, require, shape
from app.content_admin.session import Connection
from app.content_admin.wire import fingerprint
from app.errors import ApiError

KINDS = ("question", "goal_template", "template", "bundle_entry", "referral_contact", "rule")


def listing(db: Connection, q: Obj, parent: UUID | None = None) -> Obj:
    limit, after, prefix = page(q, "assets")
    require(set(q) <= {"kind"} and q.get("kind", "question") in KINDS)
    kind = q.get("kind")
    rows = db.execute(
        """
      SELECT jsonb_strip_nulls(jsonb_build_object('version_id',a.id,'revision',d.revision,
       'hash',encode(a.hash,'hex'),'state',d.state,'review_date',a.review_date,
       'next_check_date',a.next_check_date,'placeholder',a.placeholder,'synthetic',a.synthetic,
       'asset_id',a.asset_id,'version',a.version,'kind',a.kind,'key',d.fields->>'key',
       'required_role',CASE WHEN d.fields->>'category'='clinical' THEN 'clinical_reviewer'
         ELSE 'product_owner' END))
      FROM content.asset a JOIN LATERAL (
        SELECT fields,revision,state FROM content.asset_decision WHERE asset=a.id
        ORDER BY revision DESC LIMIT 1) d ON true
      WHERE (%s::uuid IS NULL OR a.asset_id=%s) AND (%s::text IS NULL OR a.kind=%s)
       AND (%s::uuid IS NULL OR a.id>%s) ORDER BY a.id LIMIT %s""",
        (parent, parent, kind, kind, after, after, None if parent else limit + 1),
    ).fetchall()
    items = [r[0] for r in rows]
    if not parent and len(items) > limit:
        return dict(items=items[:limit], next_cursor=prefix + items[limit - 1]["version_id"])
    return dict(items=items, next_cursor=None)


def detail(db: Connection, actor: Obj, vid: UUID) -> Obj:
    row = db.execute(
        """SELECT a.asset_id,a.approver_staff_id,a.approved_at,a.approver_role,
      d.fields,ARRAY(SELECT DISTINCT e.actor FROM content.asset_decision e
        JOIN content.asset x ON x.id=e.asset WHERE x.asset_id=a.asset_id
        AND e.action IN ('create','edit') ORDER BY e.actor),
      ARRAY(SELECT DISTINCT r.card_version FROM content.draft_revision r WHERE
        r.fields->>'goal_template_version_id'=a.id::text OR EXISTS(
          SELECT FROM content.card_condition c WHERE c.question_version=a.id
          AND c.card_version=r.card_version) ORDER BY r.card_version)
      FROM content.asset a JOIN LATERAL (SELECT fields FROM content.asset_decision
        WHERE asset=a.id ORDER BY revision DESC LIMIT 1) d ON true WHERE a.id=%s""",
        (vid,),
    ).fetchone()
    if not row:
        raise ApiError("not_found")
    parent, signer, at, role, fields, contributors, links = row
    versions = listing(db, {}, parent)["items"]
    summary = next(s for s in versions if s["version_id"] == str(vid))
    history = []
    before = "draft"
    saved = None
    for rev, state, action, who, when, digest, reason in db.execute(
        """SELECT revision,state,action,actor,occurred_at,encode(hash,'hex'),reason
           FROM content.asset_decision WHERE asset=%s ORDER BY revision""",
        (vid,),
    ).fetchall():
        event: Obj = dict(
            event_id=uuid5(vid, str(rev)),
            actor="staff",
            staff_id=who,
            at=when,
            action=action,
            before=before,
            after=state,
            revision=rev,
            hash=digest,
        )
        if reason:
            event["reason"] = reason
        if action in ("create", "edit"):
            saved = when
        history.append(event)
        before = state
    actions = []
    blocks = []
    if history[-1]["revision"] != summary["revision"] or history[-1]["hash"] != summary["hash"]:
        raise ApiError("conflict", "stale_version")
    roles = actor["roles"]
    for action in {
        "draft": ["edit", "submit"],
        "in_review": ["request_changes", "approve"],
        "approved": ["return_to_draft", "successor"],
    }[before]:
        required = (
            "author" if action in ("edit", "submit", "successor") else summary["required_role"]
        )
        code = None
        if required not in roles and not (action == "return_to_draft" and "publisher" in roles):
            code = "role"
        elif summary["kind"] == "rule":
            code = "unavailable"
        elif action in ("return_to_draft", "edit") and links:
            code = "in_use"
        elif action == "approve":
            if identifier(actor["staff_id"]) in contributors:
                code = "contributor"
            elif summary["placeholder"] or summary["synthetic"]:
                code = "placeholder" if summary["placeholder"] else "synthetic"
        if code:
            blocks.append(dict(action=action, code=code, pointer="/summary"))
        else:
            actions.append(action)
    result: Obj = dict(
        summary=summary,
        fields=fields,
        dependent_versions=links,
        history=history,
        contributors=contributors,
        saved_at=saved,
        versions=versions,
        actions=actions,
        blocks=blocks,
        issues=[],
    )
    if db.execute(
        "SELECT max(revision) FROM content.asset_decision WHERE asset=%s", (vid,)
    ).fetchone() != (summary["revision"],):
        raise ApiError("conflict", "stale_version")
    if signer:
        result.update(approved_by=signer, approved_at=at, approver_role=role)
    return result


def validate(fields: Obj) -> None:
    shape(
        fields,
        "key category",
        "wording fact options country service verified_date behaviour criteria",
    )
    for key, value in fields.items():
        if key not in ("fact", "options"):
            require(isinstance(value, str) and value.strip())
    require(fields["category"] in ("clinical", "product_copy") and fields["key"].strip())
    if "verified_date" in fields:
        calendar(fields["verified_date"])
    if "fact" in fields or "options" in fields:
        require("fact" in fields and isinstance(fields.get("options"), list))
        f = fields["fact"]
        shape(f, "fact_version_id key definition value_type")
        identifier(f["fact_version_id"])
        require(all(isinstance(v, str) and v.strip() for v in f.values()))
        kind = f["value_type"]
        require(kind in ("boolean", "number", "code", "list"))
        codes = set()
        labels = set()
        unknown = 0
        for option in fields["options"]:
            shape(option, "code label value")
            code, label, value = option["code"], option["label"], option["value"]
            require(
                isinstance(code, str) and code.strip() and code not in codes and code != "declined"
            )
            require(
                isinstance(label, str) and label.strip() and label.strip().casefold() not in labels
            )
            codes.add(code)
            labels.add(label.strip().casefold())
            if value == "unknown":
                unknown += 1
            elif kind == "boolean":
                require(type(value) is bool)
            elif kind == "number":
                require(type(value) in (int, float))
            else:
                require(isinstance(value, str) and value.strip() and value != "declined")
        require(unknown == 1 and len(codes) >= 2)


def write(db: Connection, actor: Obj, vid: UUID | None, data: Obj, edit: bool) -> UUID:
    if vid is None:
        shape(data, "request_id kind placeholder synthetic fields", "predecessor")
        require(data["kind"] in KINDS)
        require(type(data["placeholder"]) is bool and type(data["synthetic"]) is bool)
        if data["kind"] == "rule":
            raise blocked("unavailable")
        if "predecessor" in data:
            guard(data["predecessor"])
        validate(data["fields"])
        payload = {k: v for k, v in data.items() if k != "request_id"}
        row = db.execute(
            "SELECT content.start_item('asset',%s,%s,%s,%s)",
            (
                identifier(data["request_id"]),
                Jsonb(payload),
                fingerprint(data),
                fingerprint(data["fields"]),
            ),
        ).fetchone()
        if not row:
            raise ApiError("storage_unavailable")
        return UUID(str(row[0]))
    shape(
        data,
        "expected fields" if edit else "action expected",
        "" if edit else "review_date next_check_date reason",
    )
    expected = data["expected"]
    guard(expected, vid)
    old = detail(db, actor, vid)
    summary = old["summary"]
    if any(summary[k] != v for k, v in expected.items()):
        raise ApiError("conflict", "stale_version")
    action = "edit" if edit else data["action"]
    require(action in ("edit", "submit", "approve", "request_changes", "return_to_draft"))
    require(edit == (action == "edit"))
    if action not in old["actions"]:
        code = next((b["code"] for b in old["blocks"] if b["action"] == action), "wrong_state")
        if code == "role":
            raise ApiError("not_allowed")
        raise blocked(code, "/expected/state" if edit else "/action")
    if summary["kind"] == "rule":
        raise blocked("unavailable")
    due = None
    reason = data.get("reason")
    if "reason" in data:
        require(isinstance(reason, str) and reason.strip() and len(reason) <= 500)
    if action in ("request_changes", "return_to_draft"):
        require(reason)
    date_key = "next_check_date" if summary["kind"] == "referral_contact" else "review_date"
    require(
        set(data.keys() & {"review_date", "next_check_date"})
        == ({date_key} if action == "approve" else set())
    )
    if action == "approve":
        due = calendar(data[date_key])
    if edit:
        validate(data["fields"])
    digest = bytes.fromhex(expected["hash"])
    db.execute(
        "SELECT content.review_asset(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            vid,
            action,
            expected["revision"],
            digest,
            Jsonb({"fields": data["fields"]}) if edit else None,
            fingerprint(data["fields"]) if edit else digest,
            due,
            reason,
        ),
    )
    return vid
