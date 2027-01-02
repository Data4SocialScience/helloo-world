"""Every read and write of family rows for understanding (T7, slice 3).

Fixed SQL inside one family transaction. The content tables are joined only to
name a fact: its key, and the fact behind a revision or a question.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from app.records import FamilyTransaction
from app.understanding.recorded import Answered, Asked, Event, Said, Writes

_CONSENT = "SELECT id FROM family.consent WHERE superseded_at IS NULL AND storage_on FOR SHARE"


@dataclass(frozen=True)
class Message:
    id: UUID
    conversation: UUID
    received_at: datetime
    expires_at: datetime
    version: int


@dataclass(frozen=True)
class Prompt:
    id: UUID
    kind: str
    child: UUID | None
    incident: UUID | None
    question_version: UUID | None
    asked_at: datetime
    expires_at: datetime


def saving(tx: FamilyTransaction) -> bool:
    """Whether the family saves, holding the choice until this transaction ends.
    Taken before the first write, so turning saving off waits and never deadlocks."""
    return tx.execute(_CONSENT).fetchone() is not None


def message(tx: FamilyTransaction, client_message_id: UUID) -> Message | None:
    row = tx.execute(
        "SELECT id, conversation, received_at, expires_at, version FROM family.message"
        " WHERE client_message_id = %s AND text IS NOT NULL",
        (client_message_id,),
    ).fetchone()
    return None if row is None else Message(*row)


def reporter(tx: FamilyTransaction) -> UUID:
    row = tx.execute("SELECT id FROM family.caregiver").fetchone()
    if row is None:
        raise LookupError("the family has no caregiver")
    return row[0]  # type: ignore[no-any-return]


def children(tx: FamilyTransaction) -> list[tuple[UUID, str, int, int]]:
    rows = tx.execute(
        "SELECT id, alias, birth_year, birth_month FROM family.child ORDER BY id"
    ).fetchall()
    return [(row[0], row[1], row[2], row[3]) for row in rows]


def latest_words_at(
    tx: FamilyTransaction, conversation: UUID, excluding: UUID | None = None
) -> datetime:
    row = tx.execute("SELECT family.latest_words_at(%s, %s)", (conversation, excluding)).fetchone()
    if row is None or row[0] is None:
        raise LookupError("no such conversation")
    return row[0]  # type: ignore[no-any-return]


def open_incident(tx: FamilyTransaction, conversation: UUID) -> UUID | None:
    row = tx.execute(
        "SELECT id FROM family.incident WHERE conversation = %s AND closed_at IS NULL"
        " ORDER BY opened_at DESC, id LIMIT 1",
        (conversation,),
    ).fetchone()
    return None if row is None else row[0]


def open_prompt(tx: FamilyTransaction, conversation: UUID) -> Prompt | None:
    """The newest question still waiting. A question past its time is none."""
    row = tx.execute(
        "SELECT id, kind, child, incident, question_version, family.asked_at(id), expires_at"
        " FROM family.prompt WHERE conversation = %s AND outcome = 'open'"
        " AND kind IN ('clarification', 'which_child') AND expires_at > clock_timestamp()"
        " ORDER BY family.asked_at(id) DESC, id LIMIT 1",
        (conversation,),
    ).fetchone()
    return None if row is None else Prompt(*row)


def events(tx: FamilyTransaction, conversation: UUID) -> list[Event]:
    """Everything still kept that was said, asked and answered in a conversation.
    Rows whose words expired hold nothing and are left out."""
    found: list[Event] = []
    rows: list[tuple[Any, ...]] = tx.execute(
        "SELECT coalesce(m.recorded_at, m.received_at), m.id, s.child, s.incident, r.key,"
        " s.value_code, s.concern, s.source, s.span_start, s.span_end"
        " FROM family.stated_fact s"
        " JOIN family.incident i ON (i.family_id, i.id) = (s.family_id, s.incident)"
        " JOIN family.message m ON (m.family_id, m.id) = (s.family_id, s.source_message)"
        " JOIN content.fact_revision r ON r.id = s.fact_revision"
        " WHERE i.conversation = %s AND (s.invalidated_at IS NULL OR s.reason_code = 'replaced')",
        (conversation,),
    ).fetchall()
    for at, source, child, incident, key, code, concern, said_by, start, end in rows:
        span = None if start is None else (start, end)
        found.append(Said(at, source, child, incident, key, code, concern, said_by, span))
    rows = tx.execute(
        "SELECT coalesce(m.recorded_at, m.received_at), m.id, a.child, a.incident, r.key,"
        " a.value_code, a.question_version, a.prompt, a.span_start, a.span_end,"
        " m.answers_prompt IS NOT NULL, family.asked_at(a.prompt)"
        " FROM family.answered_question a"
        " JOIN family.incident i ON (i.family_id, i.id) = (a.family_id, a.incident)"
        " JOIN family.message m ON (m.family_id, m.id) = (a.family_id, a.source_message)"
        " JOIN content.question_version q ON q.id = a.question_version"
        " JOIN content.fact_revision r ON r.id = q.fact_revision"
        " WHERE i.conversation = %s AND a.prompt IS NOT NULL AND a.value_code IS NOT NULL"
        " AND (a.invalidated_at IS NULL OR a.reason_code = 'replaced')",
        (conversation,),
    ).fetchall()
    for at, source, child, incident, key, code, question, prompt, start, end, tap, asked in rows:
        span = None if start is None else (start, end)
        found.append(
            Answered(at, source, child, incident, key, code, question, prompt, span, tap, asked)
        )
    rows = tx.execute(
        "SELECT family.asked_at(p.id), p.child, p.incident, r.key FROM family.prompt p"
        " JOIN content.question_version q ON q.id = p.question_version"
        " JOIN content.fact_revision r ON r.id = q.fact_revision"
        " WHERE p.conversation = %s AND p.kind = 'clarification'"
        " AND p.child IS NOT NULL AND p.incident IS NOT NULL",
        (conversation,),
    ).fetchall()
    found.extend(Asked(*row) for row in rows)
    return found


def _depends(tx: FamilyTransaction, derived: UUID, source: UUID, version: int) -> None:
    tx.execute(
        "INSERT INTO family.dependency (family_id, derived, source, source_version)"
        " VALUES (%s, %s, %s, %s)",
        (tx.scope.family_id, derived, source, version),
    )


def save(tx: FamilyTransaction, source: Message, writes: Writes) -> bool:
    """Keep what one message said, in the transaction that saves its reply.

    False, and nothing written, when saving is off. The database refuses words
    that expired, a closed incident or conversation, and an outdated message.
    """
    if not saving(tx):
        return False
    family = tx.scope.family_id
    incident = writes.incident
    if writes.new_incident:
        tx.execute(
            "INSERT INTO family.incident (family_id, id, conversation, anchor_message,"
            " opened_at, version) VALUES (%s, %s, %s, %s, now(), 1)",
            (family, incident, source.conversation, source.id),
        )
    _save_moments(tx, source, writes)
    if writes.answer is not None:
        _save_answer(tx, source, writes)
    for fact in writes.facts:
        key = uuid4()
        start, end = fact.span if fact.span is not None else (None, None)
        added = tx.execute(
            "INSERT INTO family.stated_fact (family_id, id, child, incident, fact, fact_revision,"
            " value_code, concern, source, source_message, source_version, span_start, span_end,"
            " stated_at, valid_until, version)"
            " SELECT %s, %s, %s, %s, fact, id, %s, %s, %s, %s, %s, %s, %s, now(), %s, 1"
            " FROM content.fact_revision WHERE id = %s",
            (
                family,
                key,
                fact.child,
                incident,
                fact.code,
                fact.concern,
                fact.source,
                source.id,
                source.version,
                start,
                end,
                source.expires_at,
                fact.fact_revision,
            ),
        )
        if added.rowcount != 1:
            raise LookupError("unknown fact revision")
        _depends(tx, key, source.id, source.version)
    if writes.passed_by is not None:
        tx.execute(
            "UPDATE family.prompt SET outcome = 'ignored' WHERE id = %s AND outcome = 'open'",
            (writes.passed_by,),
        )
    return True


def _save_moments(tx: FamilyTransaction, source: Message, writes: Writes) -> None:
    family = tx.scope.family_id
    for moment in writes.moments:
        key = uuid4()
        added = tx.execute(
            "INSERT INTO family.moment (family_id, id, message, reporter, source_label,"
            " reported_at, prompted, entry_type, version)"
            " SELECT %s, %s, %s, id, %s, now(), %s, %s, 1 FROM family.caregiver",
            (family, key, source.id, moment.source_label, moment.prompted, moment.entry_type),
        )
        if added.rowcount != 1:
            raise LookupError("the family has no single caregiver")
        _depends(tx, key, source.id, source.version)
        for child, role in moment.participants:
            tx.execute(
                "INSERT INTO family.moment_participant (family_id, moment, child, role)"
                " VALUES (%s, %s, %s, %s)",
                (family, key, child, role),
            )
        for detail in moment.details:
            tx.execute(
                "INSERT INTO family.extracted_field (family_id, moment, field_code, message,"
                " span_start, span_end, state, source)"
                " VALUES (%s, %s, %s, %s, %s, %s, 'sourced', %s)",
                (family, key, detail.field_code, source.id, *detail.span, detail.source),
            )
        for label in moment.labels:
            label_id = uuid4()
            tx.execute(
                "INSERT INTO family.derived_label (family_id, id, moment, kind, value_code,"
                " abstained, model_version, prompt_version, codebook_version, version,"
                " parent_override, slot_no)"
                " VALUES (%s, %s, %s, %s, %s, false, %s, %s, %s, 1, false, %s)",
                (
                    family,
                    label_id,
                    key,
                    label.kind,
                    label.code,
                    label.model_version,
                    label.prompt_version,
                    label.codebook,
                    label.slot,
                ),
            )
            _depends(tx, label_id, key, 1)


def _save_answer(tx: FamilyTransaction, source: Message, writes: Writes) -> None:
    family = tx.scope.family_id
    answer = writes.answer
    assert answer is not None  # noqa: S101 - the caller checked
    # One current answer per question: the earlier one ends as replaced.
    tx.execute(
        "UPDATE family.answered_question SET invalidated_at = now(), reason_code = 'replaced',"
        " version = version + 1 WHERE invalidated_at IS NULL AND (prompt = %s OR"
        " (child = %s AND incident = %s AND question_version = %s))",
        (answer.prompt, answer.child, answer.incident, answer.question_version),
    )
    key = uuid4()
    start, end = answer.span if answer.span is not None else (None, None)
    added = tx.execute(
        "INSERT INTO family.answered_question (family_id, id, child, incident, fact,"
        " question_version, prompt, source_message, source_version, answered_at, value_code,"
        " span_start, span_end, prompted, version, valid_until)"
        " SELECT %s, %s, %s, %s, fact, id, %s, %s, %s, now(), %s, %s, %s, true, 1, %s"
        " FROM content.question_version WHERE id = %s",
        (
            family,
            key,
            answer.child,
            answer.incident,
            answer.prompt,
            source.id,
            source.version,
            answer.code,
            start,
            end,
            source.expires_at,
            answer.question_version,
        ),
    )
    if added.rowcount != 1:
        raise LookupError("unknown question version")
    _depends(tx, key, source.id, source.version)
    tx.execute(
        "UPDATE family.prompt SET outcome = %s WHERE id = %s",
        ("declined" if answer.code == "declined" else "answered", answer.prompt),
    )


def save_question(
    tx: FamilyTransaction,
    *,
    prompt: UUID,
    reply: UUID,
    conversation: UUID,
    child: UUID | None,
    incident: UUID | None,
    question_version: UUID | None,
    expires_at: datetime,
) -> bool:
    """A question shown with a reply, saved with it. With no child and no
    question version it asks which child is meant. False when saving is off."""
    if not saving(tx):
        return False
    kind = "which_child" if question_version is None else "clarification"
    tx.execute(
        "INSERT INTO family.prompt (family_id, id, conversation, child, reply, incident, kind,"
        " question_version, opened_at, expires_at, outcome)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now(), %s, 'open')",
        (
            tx.scope.family_id,
            prompt,
            conversation,
            child,
            reply,
            incident,
            kind,
            question_version,
            expires_at,
        ),
    )
    return True


@dataclass(frozen=True)
class AskedBefore:
    """One question already put on an incident, for whichever child."""

    child: UUID | None
    fact_key: str
    question_version: UUID
    outcome: str
    asked_at: datetime
    answered_at: datetime | None


def question_history(tx: FamilyTransaction, incident: UUID) -> list[AskedBefore]:
    """Every question put on this incident, oldest first, open ones included.
    T8's limit of one question and one re-check counts from this."""
    rows = tx.execute(
        "SELECT p.child, r.key, p.question_version, p.outcome, family.asked_at(p.id),"
        " a.answered_at FROM family.prompt p"
        " JOIN content.question_version q ON q.id = p.question_version"
        " JOIN content.fact_revision r ON r.id = q.fact_revision"
        " LEFT JOIN family.answered_question a ON (a.family_id, a.prompt) = (p.family_id, p.id)"
        " AND a.invalidated_at IS NULL"
        " WHERE p.incident = %s AND p.kind = 'clarification'"
        " ORDER BY family.asked_at(p.id), p.id",
        (incident,),
    ).fetchall()
    return [AskedBefore(*row) for row in rows]
