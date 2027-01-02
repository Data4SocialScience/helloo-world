"""Family-scoped safety records through 0005. No clinical decisions or free text."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.records import FamilyTransaction
from app.records.messages import deletion_requested
from app.safety.queue import Entry
from app.safety.state import Mark, Snapshot, Tier

type Held = Literal["none"] | Tier | None
type Outcome = Literal["recorded", "duplicate", "deleted", "purged"]


@dataclass(frozen=True)
class History:
    mark: Mark
    snapshot: Snapshot
    held: Held
    version: int


def safety_version(tx: FamilyTransaction, conversation: UUID) -> int:
    row = tx.execute(
        "SELECT safety_state_version FROM family.safety_context WHERE conversation = %s",
        (conversation,),
    ).fetchone()
    return 0 if row is None else int(row[0])


def safety_unmoved(tx: FamilyTransaction, conversation: UUID, version: int) -> bool:
    # Serialize absent-row creation too. The writer takes this same conversation lock.
    row = tx.execute(
        "SELECT 1 FROM family.conversation WHERE id = %s AND closed_at IS NULL FOR UPDATE",
        (conversation,),
    ).fetchone()
    return row is not None and safety_version(tx, conversation) == version


def history(tx: FamilyTransaction, conversation: UUID | None) -> History:
    """Read only the authenticated family. Missing scope is never an empty history."""
    if (
        not tx.execute("SELECT 1 FROM family.family FOR SHARE").fetchone()
        or deletion_requested(tx)
        or tx.execute("SELECT 1 FROM ops.tombstone WHERE record_kind = 'family'").fetchone()
    ):
        raise ValueError("safety_history_unavailable")
    consent = tx.execute(
        "SELECT storage_on, version FROM family.consent WHERE superseded_at IS NULL FOR SHARE"
    ).fetchone()
    snapshot = (
        Snapshot("unknown", None)
        if consent is None
        else Snapshot("on" if consent[0] else "off", consent[1])
    )
    row = tx.execute(
        "SELECT boot_number, family_epoch FROM family.safety_event WHERE kind = 'concern'"
        " ORDER BY boot_number DESC, family_epoch DESC LIMIT 1"
    ).fetchone()
    mark = (0, 0) if row is None else (row[0], row[1])
    if conversation is None:
        return History(mark, snapshot, "none" if row is None else None, 0)
    state = tx.execute(
        "SELECT s.tier, s.safety_state_version FROM family.conversation c"
        " LEFT JOIN family.safety_context s ON s.conversation = c.id"
        " WHERE c.id = %s AND c.closed_at IS NULL",
        (conversation,),
    ).fetchone()
    if state is None:
        raise ValueError("safety_conversation_unavailable")
    if state[0] is None:
        return History(mark, snapshot, "none" if row is None else None, 0)
    held: Held = state[0]
    if state[0] == "routine":
        # Only a recorded resolution can release earlier active concerns.
        open_concern = tx.execute(
            "SELECT 1 FROM family.safety_event e WHERE e.conversation = %s"
            " AND e.kind = 'concern' AND e.restoration = 'active' AND NOT EXISTS"
            " (SELECT FROM family.event_target t JOIN family.safety_event r"
            " ON r.id = t.resolution_event WHERE t.concern_event = e.id AND r.kind = 'resolution')"
            " UNION ALL SELECT 1 FROM family.safety_trigger WHERE conversation = %s AND unresolved",
            (conversation, conversation),
        ).fetchone()
        held = None if open_concern else "none"
    return History(mark, snapshot, held, state[1])


def record(
    tx: FamilyTransaction,
    item: Entry,
    *,
    response: str,
    rules: list[UUID],
    replay: bool,
    within_lifetime: bool,
) -> Outcome:
    """One transaction per concern. Return only to the caller inside the transaction."""
    if tx.scope.family_id != item.family:
        raise ValueError("safety_scope_mismatch")
    family = tx.execute("SELECT 1 FROM family.family FOR UPDATE").fetchone()
    if (
        deletion_requested(tx)
        or tx.execute("SELECT 1 FROM ops.tombstone WHERE record_kind = 'family'").fetchone()
    ):
        return "purged"
    if family is None:
        raise ValueError("safety_family_unavailable")
    digest = bytes.fromhex(item.client_hash)
    if tx.execute(
        "SELECT 1 FROM ops.tombstone WHERE (record_kind = 'safety_event' AND record_id = %s)"
        " OR sha256(uuid_send(client_message_id)) = %s",
        (item.event, digest),
    ).fetchone():
        return "deleted"
    duplicate = tx.execute(
        "SELECT id, tier, client_message_hash, response_key FROM family.safety_event"
        " WHERE id = %s OR (client_message_hash = %s AND response_key = %s)",
        (item.event, digest, response),
    ).fetchall()
    if duplicate:
        if len(duplicate) != 1 or duplicate[0][1:] != (item.tier, digest, response):
            # 0005 cannot represent a second tier. Keep the file and the fence.
            raise ValueError("safety_retry_conflict")
        return "duplicate"
    tx.execute("SELECT id FROM family.consent WHERE superseded_at IS NULL FOR SHARE")
    conversation = None
    if item.snapshot == "on" and item.conversation is not None:
        owner = tx.execute(
            "SELECT closed_at FROM family.conversation WHERE id = %s FOR UPDATE",
            (item.conversation,),
        ).fetchone()
        if owner is not None and owner[0] is None:
            conversation = item.conversation
    active = conversation is not None and within_lifetime
    tx.execute(
        "INSERT INTO family.safety_event (family_id,id,conversation,kind,detected_at,"
        " boot_number,family_epoch,rule_ids,tier,action,observed_version,client_message_hash,"
        " response_key,consent_snapshot,restoration,reason)"
        " VALUES (%s,%s,%s,'concern',to_timestamp(%s),%s,%s,%s,%s,'respond',%s,%s,%s,%s,%s,%s)",
        (
            item.family,
            item.event,
            conversation,
            item.created,
            item.boot,
            item.epoch,
            rules,
            item.tier,
            item.observed,
            digest,
            response,
            item.snapshot,
            "active" if active else "history_only",
            "replay" if replay else "detected",
        ),
    )
    if active:
        _raise_context(tx, item, replay)
    return "recorded"


def _raise_context(tx: FamilyTransaction, item: Entry, replay: bool) -> None:
    tx.execute(
        "INSERT INTO family.safety_context (family_id,conversation,tier,"
        " safety_state_version,restored)"
        " VALUES (%s,%s,%s,1,%s) ON CONFLICT (family_id,conversation) DO UPDATE SET"
        " tier = CASE WHEN safety_context.tier = 'emergency' OR EXCLUDED.tier = 'emergency'"
        " THEN 'emergency' WHEN safety_context.tier = 'urgent' OR EXCLUDED.tier = 'urgent'"
        " THEN 'urgent' ELSE 'concern' END,"
        " safety_state_version = safety_context.safety_state_version + 1,"
        " restored = safety_context.restored OR EXCLUDED.restored",
        (item.family, item.conversation, item.tier, replay),
    )
    for code, affected, currency in item.triggers:
        tx.execute(
            "INSERT INTO family.safety_trigger (family_id,conversation,event,trigger_code,"
            " affected_person,currency,unresolved) VALUES (%s,%s,%s,%s,%s,%s,true)",
            (
                item.family,
                item.conversation,
                item.event,
                code,
                "child" if affected == "selected_child" else affected,
                currency,
            ),
        )
