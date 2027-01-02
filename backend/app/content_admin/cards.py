"""Card write boundary. Publication accepts only server-prepared search evidence."""

from datetime import UTC, datetime
from math import isfinite
from typing import Protocol
from uuid import UUID

from psycopg.errors import NoDataFound
from psycopg.types.json import Jsonb

from app.content_admin.common import Obj, blocked, calendar, guard, identifier, require, shape
from app.content_admin.detail import detail
from app.content_admin.queue import usable
from app.content_admin.session import Connection
from app.content_admin.wire import fingerprint
from app.errors import ApiError


class SearchIndex(Protocol):
    def prepared(self, version: UUID, digest: str) -> Obj | None: ...


ARRAYS = "events facets contexts exclusions red_flags techniques adaptations examples"
BASIC = "title content_class age_min_months age_max_months"
VARIANTS = ("general", "less_time", "no_cost", "multiple_caregivers")


def basics(data: Obj) -> None:
    require(isinstance(data["title"], str) and data["title"].strip())
    require(all(type(data[k]) is int for k in BASIC.split()[1:]))
    require(
        1 <= data["content_class"] <= 5
        and 60 <= data["age_min_months"] <= data["age_max_months"] <= 191
    )


def validate_fields(fields: Obj) -> None:
    """Shared by draft saves and the later intake check before any database write."""
    shape(
        fields,
        BASIC + " " + ARRAYS + " claims variants conditions incompatible_cards",
        "notes licence disclosure programme situation_version_id goal_template_version_id",
    )
    basics(fields)
    for k in ("notes", "licence", "disclosure", "programme"):
        require(isinstance(fields.get(k, ""), str))
    for k in ("situation_version_id", "goal_template_version_id"):
        if k in fields:
            identifier(fields[k])
    for k in ("claims", "conditions", "variants", "incompatible_cards"):
        require(isinstance(fields[k], list))
    for item in fields["incompatible_cards"]:
        identifier(item)
    for k in ARRAYS.split():
        require(
            isinstance(fields[k], list) and all(isinstance(x, str) and x.strip() for x in fields[k])
        )
    general = set()
    previous = 0
    for claim in fields["claims"]:
        shape(claim, "number kind variant wording locked uses_disclosure", "evidence notes")
        require(type(claim["number"]) is int and claim["number"] > previous)
        previous = claim["number"]
        require(
            claim["kind"]
            in ("wording", "action", "explanation", "exclusion", "caution", "uncertainty")
        )
        require(claim["variant"] in VARIANTS and isinstance(claim.get("notes", ""), str))
        require(type(claim["locked"]) is bool and type(claim["uses_disclosure"]) is bool)
        require(isinstance(claim["wording"], str) and claim["wording"].strip())
        if "evidence" in claim:
            link = claim["evidence"]
            shape(link, "source_version_id passage location")
            identifier(link["source_version_id"])
            require(all(isinstance(t, str) and t.strip() for t in link.values()))
        if (
            claim["variant"] == "general"
            and claim["locked"]
            and claim["kind"] in ("exclusion", "caution")
        ):
            general.add(previous)
    seen = set()
    for i, c in enumerate(fields["conditions"]):
        shape(
            c,
            "number kind fact_version_id question_version_id operator value plain_words exclusion",
            "caution_claim notes",
        )
        require(type(c["number"]) is int and c["number"] > 0 and type(c["exclusion"]) is bool)
        if c["number"] in seen:
            raise blocked("duplicate", f"/fields/conditions/{i}/number")
        seen.add(c["number"])
        require(c["kind"] in ("safety_critical", "personalisation", "applicability"))
        require(c["operator"] in ("in", "exists", "eq", "gte", "lte"))
        require(isinstance(c["plain_words"], str) and c["plain_words"].strip())
        require(isinstance(c.get("notes", ""), str))
        identifier(c["fact_version_id"])
        identifier(c["question_version_id"])
        value = c["value"]
        require(
            value is None
            or isinstance(value, (str, int, float))
            or (
                isinstance(value, list)
                and len(value) >= 2
                and all(isinstance(x, str) for x in value)
            )
        )
        if "caution_claim" in c:
            require(type(c["caution_claim"]) is int and c["caution_claim"] > 0)
        if c["exclusion"] and c.get("caution_claim") not in general:
            raise blocked("general_caution_required", f"/fields/conditions/{i}/caution_claim")
    for variant in fields["variants"]:
        shape(variant, "variant conditions")
        require(variant["variant"] in VARIANTS and isinstance(variant["conditions"], list))
        require(all(type(n) is int and n > 0 for n in variant["conditions"]))


def create(db: Connection, actor: Obj, data: Obj) -> UUID:
    shape(data, BASIC + " placeholder synthetic request_id", "copy_from")
    basics(data)
    require(type(data["placeholder"]) is bool and type(data["synthetic"]) is bool)
    payload = {k: v for k, v in data.items() if k != "request_id"}
    if "copy_from" in data:
        guard(data["copy_from"])
        try:
            return start(db, data, payload, bytes.fromhex(data["copy_from"]["hash"]))
        except NoDataFound:
            raise blocked("copy_mismatch", "/copy_from") from None
    else:
        fields = {k: data[k] for k in BASIC.split()}
        fields.update(
            {k: [] for k in (ARRAYS + " claims conditions variants incompatible_cards").split()}
        )
        digest = fingerprint(fields)
    return start(db, data, payload, digest)


def start(db: Connection, data: Obj, payload: Obj, digest: bytes) -> UUID:
    row = db.execute(
        "SELECT content.start_item('card',%s,%s,%s,%s)",
        (identifier(data["request_id"]), Jsonb(payload), fingerprint(data), digest),
    ).fetchone()
    if not row:
        raise ApiError("storage_unavailable")
    return UUID(str(row[0]))


def save(db: Connection, actor: Obj, vid: UUID, data: Obj) -> UUID:
    shape(data, "expected fields")
    guard(data["expected"], vid)
    fields = data["fields"]
    validate_fields(fields)
    for n, claim in enumerate(fields["claims"]):
        if (
            "evidence" in claim
            and not db.execute(
                "SELECT FROM content.rights_revision WHERE source_id=%s LIMIT 1",
                (claim["evidence"]["source_version_id"],),
            ).fetchone()
        ):
            raise blocked("missing_evidence", f"/fields/claims/{n}/evidence")
    bindings: dict[UUID, tuple[UUID, UUID]] = {}
    for i, c in enumerate(fields["conditions"]):
        row = db.execute(
            "SELECT fact FROM content.fact_revision WHERE id=%s", (c["fact_version_id"],)
        ).fetchone()
        if not row:
            raise blocked("question_link", f"/fields/conditions/{i}/fact_version_id")
        pair = (identifier(c["fact_version_id"]), identifier(c["question_version_id"]))
        if bindings.setdefault(row[0], pair) != pair:
            raise blocked("invalid_binding", f"/fields/conditions/{i}/question_version_id")
    db.execute(
        "SELECT content.save_card(%s,%s,%s)",
        (Jsonb(data["expected"]), Jsonb(fields), fingerprint(fields)),
    )
    return vid


def transition(db: Connection, actor: Obj, vid: UUID, data: Obj, index: SearchIndex | None) -> UUID:
    shape(
        data,
        "expected action",
        "reason review_date classification replacement_id hold_id "
        "covered_versions replaces changes_step",
    )
    expected = data["expected"]
    guard(expected, vid)
    action = data["action"]
    require(
        action
        in (
            "submit",
            "request_changes",
            "approve",
            "return_to_draft",
            "publish",
            "withdraw",
            "classify",
            "confirm_class",
            "hold",
            "lift_hold",
        )
    )
    allowed = {
        "submit": "reason",
        "request_changes": "reason",
        "return_to_draft": "reason",
        "approve": "review_date classification changes_step",
        "publish": "replaces classification",
        "withdraw": "reason classification replacement_id",
        "classify": "reason classification changes_step",
        "confirm_class": "reason classification",
        "hold": "reason covered_versions",
        "lift_hold": "reason hold_id",
    }
    shape(data, "expected action", allowed[action])
    if action in ("withdraw", "classify", "confirm_class"):
        require("classification" in data)
    if "reason" in data or action not in ("submit", "approve", "publish"):
        why = data.get("reason")
        require(isinstance(why, str) and why.strip() and len(why) <= 500)
    if action in ("hold", "lift_hold"):
        shape(data, "expected action reason", "covered_versions" if action == "hold" else "hold_id")
        covered = None
        if "covered_versions" in data:
            require(isinstance(data["covered_versions"], list))
            covered = [identifier(x) for x in data["covered_versions"]]
            require(vid in covered and len(set(covered)) == len(covered))
        issue = identifier(data.get("hold_id")) if action == "lift_hold" else None
        if (
            issue
            and not db.execute(
                """SELECT FROM content.serving_restriction h JOIN content.card_version v
               ON v.card=h.card WHERE v.id=%s AND h.id=%s
               AND NOT EXISTS(SELECT FROM content.resolution WHERE restriction=h.id)
               AND (h.all_versions OR EXISTS(SELECT FROM content.restriction_version
                    WHERE restriction=h.id AND version=v.id))""",
                (vid, issue),
            ).fetchone()
        ):
            raise blocked("wrong_hold", "/hold_id")
        db.execute(
            "SELECT content.hold_card(%s,%s,%s,%s,%s)",
            (Jsonb(expected), data["reason"], covered, issue, action),
        )
        return vid
    if "classification" in data:
        require(
            data["classification"]
            in (
                "superseded_minor",
                "superseded_material",
                "safety",
                "evidence",
                "error",
                "expired_no_change",
                "expired_material",
            )
        )
    if "changes_step" in data:
        require(type(data["changes_step"]) is bool)
    if "review_date" in data or action == "approve":
        calendar(data.get("review_date"))
    if "replaces" in data:
        guard(data["replaces"])
    if "replacement_id" in data:
        target = identifier(data["replacement_id"])
        if target == vid or not usable(db, target):
            raise blocked("replacement_unavailable", "/replacement_id")
    search = None
    if action == "withdraw":
        # Never make a safety decision depend on rendering a detail page.
        if expected["state"] != "published":
            raise blocked("wrong_state", "/action")
    else:
        current = detail(db, actor, vid, index)
        if any(current["summary"][k] != v for k, v in expected.items()):
            raise ApiError("conflict", "stale_version")
        role = {"approve": "clinical_reviewer", "publish": "publisher"}.get(action)
        if role and role not in actor["roles"]:
            raise ApiError("not_allowed")
        # Per-hold blocks are visible in every state. Lifting a hold cannot
        # make a published or withdrawn version eligible for approval.
        required = {"approve": "in_review", "publish": "approved"}.get(action)
        if required and current["summary"]["state"] != required:
            raise blocked("wrong_state", "/action")
        if action not in current["actions"]:
            code = next(
                (b["code"] for b in current["blocks"] if b["action"] == action), "wrong_state"
            )
            if code in ("role", "review_class"):
                raise ApiError("not_allowed")
            raise blocked(
                code, "/replaces" if code == "predecessor" and "replaces" in data else "/action"
            )
        if action == "approve" and calendar(data["review_date"]) <= datetime.now(UTC).date():
            raise blocked("overdue", "/review_date")
    if action == "publish":
        if "publisher" not in actor["roles"]:
            raise ApiError("not_allowed")
        item = index.prepared(vid, expected["hash"]) if index else None
        if (
            not item
            or item.get("hash") != expected["hash"]
            or not item.get("embedding")
            or not all(type(x) in (float, int) and isfinite(x) for x in item["embedding"])
        ):
            raise blocked("index_unavailable", "/expected")
        search = Jsonb(item)
    db.execute("SELECT content.move_card(%s,%s)", (Jsonb(data), search))
    return vid
