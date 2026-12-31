"""A staff-only projection of the frozen decision and its exact dependencies."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from app.content_admin.cards import SearchIndex

from app.content_admin import assets, rights
from app.content_admin.common import Obj, identifier
from app.content_admin.queue import summaries
from app.content_admin.session import Connection, holds
from app.errors import ApiError


def detail(db: Connection, actor: Obj, vid: UUID, index: "SearchIndex | None" = None) -> Obj:
    row = db.execute(
        """
       SELECT v.card,d.fields,d.saved_at,v.cycle,a.reviewer,a.approved_at,a.role,
          a.proposed_class,a.changes_step,a.predecessor_id,
          ARRAY(SELECT staff_id FROM content.contributor WHERE card_version=v.id ORDER BY staff_id),
          EXISTS(SELECT FROM content.contributor c
              JOIN content.card_version x ON x.id=c.card_version
             WHERE x.card=v.card AND c.staff_id=%s),content.current_signer_valid(v.id),
             v.revision,content.blocked(v.id)
       FROM content.card_version v
       JOIN content.draft_revision d ON (d.card_version,d.revision)=(v.id,v.snapshot_revision)
       LEFT JOIN content.review_approval a ON (a.card_version,a.cycle)=(v.id,v.cycle)
       WHERE v.id=%s""",
        (actor["staff_id"], vid),
    ).fetchone()
    if not row:
        raise ApiError("not_found")
    (
        parent,
        fields,
        saved,
        cycle,
        signer,
        when,
        role,
        proposal,
        step,
        previous,
        writers,
        prior,
        valid,
        rev,
        unavailable,
    ) = row
    versions = summaries(db, {}, parent)["items"]
    summary = next(v for v in versions if v["version_id"] == str(vid))
    history = [
        r[0]
        for r in db.execute(
            """
       SELECT jsonb_strip_nulls(jsonb_build_object(
        'event_id',t.id,'actor',t.actor_kind,'staff_id',t.staff_id,'at',t.occurred_at,
        'action',t.reason,'reason',t.private_reason,'before',t.from_state,'after',t.to_state,
        'revision',t.revision,'hash',encode(t.reviewed_hash,'hex'),
        'classification',coalesce(w.classification,a.proposed_class),
        'changes_step',coalesce(w.changes_step,a.changes_step),
        'replacement_id',coalesce(w.cross_card_replacement,
          CASE WHEN w.id IS NOT NULL THEN v.replacement_version END)))
       FROM content.content_transition t JOIN content.card_version v ON v.id=t.card_version
       LEFT JOIN content.withdrawal_decision w ON w.id=t.id
       LEFT JOIN content.review_approval a ON t.reason='approve'
         AND (a.card_version,a.cycle)=(t.card_version,t.cycle)
       WHERE t.card_version=%s ORDER BY t.revision""",
            (vid,),
        ).fetchall()
    ]
    issues = holds(db, parent)
    questions = [
        assets.detail(db, actor, identifier(q))
        for q in dict.fromkeys(c["question_version_id"] for c in fields["conditions"])
    ]
    result: Obj = dict(
        summary=summary,
        fields=fields,
        saved_at=saved,
        approval_cycle=cycle,
        contributors=writers,
        history=history,
        versions=versions,
        holds=issues,
        questions=questions,
        actions=[],
        blocks=[],
        issues=[],
        **rights.evidence(db, vid, fields),
    )
    for i, source in enumerate(result["sources"]):
        for field in ("url", "citation", "licence"):
            if source[field] == rights.MISSING:
                result["issues"].append(
                    dict(code="incomplete_metadata", pointer=f"/sources/{i}/{field}")
                )
    for field in ("description", "risk"):
        if result.get("situation", {}).get(field) == rights.MISSING:
            result["issues"].append(dict(code="incomplete_metadata", pointer=f"/situation/{field}"))
    state = summary["state"]
    if signer:
        result.update(approved_by=signer, approved_at=when, approver_role=role)
    if proposal and state in ("approved", "published"):
        result["proposed_class"] = proposal
    if step is not None and state in ("approved", "published"):
        result["changes_step"] = step
    clinical = "clinical_reviewer" in actor["roles"]
    matching = summary["content_class"] in actor["review_classes"]
    reviewer = matching and (clinical or "reviewer" in actor["roles"])
    publisher = "publisher" in actor["roles"]
    author = "author" in actor["roles"]

    def offer(action: str, allowed: bool, code: str | None = None) -> None:
        if (
            not allowed
            and not matching
            and (
                (clinical and action in ("approve", "request_changes", "return_to_draft"))
                or (
                    (clinical or "reviewer" in actor["roles"])
                    and action in ("withdraw", "classify")
                )
            )
        ):
            allowed, code = True, "review_class"
        if not allowed or code:
            result["blocks"].append(
                dict(action=action, code=code if allowed else "role", pointer="/summary")
            )
        else:
            result["actions"].append(action)

    offer("stop_card_rights", author)
    if result["sources"]:
        offer("restrict_source", author)
    offer("hold", clinical)
    active = [h for h in issues if not h.get("lifted_at") and vid in h["versions"]]
    if any(h["origin"] != "rights" for h in active):
        offer("lift_hold", clinical, "prior_contributor" if prior else None)
    if state == "draft":
        offer("edit", author)
        incomplete = (
            not fields.get("examples")
            or not fields.get("licence")
            or not any(
                c["kind"] == "action" and c["variant"] == "general" and c["locked"]
                for c in fields["claims"]
            )
        )
        if incomplete:
            result["issues"].append(dict(code="incomplete_metadata", pointer="/fields"))
        offer("submit", author, "incomplete_metadata" if incomplete else None)
    if state == "in_review":
        offer("request_changes", matching and clinical)
        code = None
        if identifier(actor["staff_id"]) in writers:
            code = "contributor"
        elif summary["synthetic"] or summary["placeholder"]:
            code = "synthetic" if summary["synthetic"] else "placeholder"
        elif unavailable:
            code = (
                "unresolved_hold"
                if any(h["origin"] != "rights" for h in active)
                else "rights_blocked"
            )
        offer("approve", matching and clinical, code)
    if state == "approved":
        offer("return_to_draft", publisher or (clinical and matching))
        reason: str | None = None
        if not valid:
            reason = "approver_invalid"
        elif unavailable:
            reason = (
                "unresolved_hold"
                if any(h["origin"] != "rights" for h in active)
                else "rights_blocked"
            )
        elif (str(previous) if previous else None) != summary.get("published", {}).get(
            "version_id"
        ):
            reason = "predecessor"
        elif summary["review_date"] <= datetime.now(UTC).date().isoformat():
            reason = "overdue"
        elif (
            previous
            and proposal != "safety"
            and db.execute(
                """SELECT FROM content.review_approval WHERE predecessor_id=%s
               AND proposed_class='safety'""",
                (previous,),
            ).fetchone()
        ):
            reason = "clinical_class"
        elif publisher and (not index or not index.prepared(vid, summary["hash"])):
            reason = "index_unavailable"
        offer("publish", publisher, reason)
    if state == "published":
        offer("copy", author)
        offer("withdraw", reviewer or publisher)
    if state == "withdrawn":
        last = next(
            e
            for e in reversed(history)
            if e["action"] in ("withdraw", "replace", "expire", "classify", "confirm_class")
        )
        kind = last["classification"]
        expiry = kind.startswith("expired_")
        confirmed = last["action"] == "confirm_class" or (expiry and last["action"] == "classify")
        result.update(latest_decision_id=last["event_id"], confirmed=confirmed)
        offer("classify", reviewer)
        if not expiry and not confirmed:
            offer(
                "confirm_class",
                clinical and matching if kind in ("safety", "evidence") else publisher,
            )
    for h in active:
        if h["origin"] == "rights" or prior or not clinical:
            code = "role" if not clinical else "prior_contributor" if prior else "unavailable"
            result["blocks"].append(
                dict(action="lift_hold", code=code, pointer="/holds", hold_id=h["hold_id"])
            )
        for action in ("approve", "publish"):
            result["blocks"].append(
                dict(
                    action=action,
                    code="rights_blocked" if h["origin"] == "rights" else "unresolved_hold",
                    pointer="/holds",
                    hold_id=h["hold_id"],
                )
            )
    if db.execute(
        "SELECT revision,content.blocked(id) FROM content.card_version WHERE id=%s", (vid,)
    ).fetchone() != (
        rev,
        unavailable,
    ):
        raise ApiError("conflict", "stale_version")
    return result
