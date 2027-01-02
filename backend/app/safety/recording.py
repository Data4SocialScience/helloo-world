"""Background writers for a single volume owner. Synthetic bundles only.

DECISION_PENDING: D40, D46, D47, D48, D49. The owner supplies a verified
immutable catalog, boot, retention settings and a fresh scoped transaction
per operation. Start with unknown history. Never hold the family mutex over I/O.
"""

import asyncio
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from hashlib import sha256
from time import time
from uuid import UUID

from app.core.log import log_event
from app.records import FamilyTransaction, safety
from app.safety.port import Gates
from app.safety.queue import Entry, Queue
from app.safety.state import Detection

type Transactions = Callable[[UUID], AbstractContextManager[FamilyTransaction]]


@dataclass(frozen=True)
class Bundle:
    # A version must always resolve to the same references, including on restart.
    response: int
    key: str
    rules: Mapping[str, UUID]


@dataclass(frozen=True)
class Recorder:
    gates: Gates
    queue: Queue
    transaction: Transactions
    bundles: Mapping[int, Bundle]
    current: int
    lifetime_s: int
    alert_s: int
    max_age_s: int

    def __post_init__(self) -> None:
        if self.lifetime_s <= 0 or not 0 < self.alert_s < self.max_age_s:
            raise ValueError("invalid safety retention")
        if self.current not in self.bundles:
            raise ValueError("missing safety bundle")
        keys = {(bundle.response, bundle.key) for bundle in self.bundles.values()}
        if len(keys) != len({number for number, _ in keys}) or len(keys) != len(
            {key for _, key in keys}
        ):
            raise ValueError("inconsistent safety response mapping")

    def _entry(self, hit: Detection) -> Entry:
        evidence = hit.evidence
        if evidence.message is None:
            raise ValueError("missing safety message identity")
        return Entry(
            event=hit.event,
            family=hit.family,
            boot=hit.mark[0],
            epoch=hit.mark[1],
            snapshot=hit.snapshot.mode,
            conversation=hit.conversation,
            client_hash=sha256(evidence.message.bytes).hexdigest(),
            rules=evidence.codes,
            tier=hit.tier,
            triggers=evidence.triggers,
            response=self.bundles[self.current].response,
            bundle=self.current,
            observed=evidence.observed,
            created=evidence.created,
        )

    async def append(self, hit: Detection) -> None:
        item = self._entry(hit)
        receipt = await asyncio.to_thread(self.queue.append, item)
        family = self.gates.family(hit.family)
        if receipt.status == "flushed" or receipt.holder == hit.event:
            family.flushed_offline(hit.event)
        elif receipt.status in ("duplicate", "confirmed", "purged"):
            # The canonical entry has its own pending or offline fence.
            family.confirm(hit.event)
        else:
            raise ValueError("safety_intent_expired")

    async def persist(self, hit: Detection) -> None:
        await asyncio.to_thread(self._persist, self._entry(hit))

    def _persist(self, item: Entry) -> None:
        try:
            original = self.queue.canonical(item)
        except OSError:
            # A failed volume must never prevent an independent database write.
            original = item
        self._commit(original, replay=original.event != item.event)
        if original.event != item.event:
            self.gates.family(item.family).confirm(item.event)

    def _commit(self, item: Entry, *, replay: bool) -> None:
        bundle = self.bundles[item.bundle]
        if item.response != bundle.response:
            raise ValueError("safety_bundle_mismatch")
        rules = [bundle.rules[code] for code in item.rules]
        with self.transaction(item.family) as tx:
            outcome = safety.record(
                tx,
                item,
                response=bundle.key,
                rules=rules,
                replay=replay,
                within_lifetime=int(time()) - item.created < self.lifetime_s,
            )
        family = self.gates.family(item.family)
        family.confirm(item.event)
        if outcome == "purged":
            pending = [e for e in self.queue.ordered() if e.family == item.family]
            self.queue.purge(item.family)
            for entry in pending:
                family.confirm(entry.event)
        else:
            family.confirm(self.queue.confirm(item))

    async def recover(self) -> None:
        """Run before service startup and periodically on recovery. Retry failed families."""
        await asyncio.to_thread(self._recover)

    async def run(self, stop: asyncio.Event, *, interval_s: int) -> None:
        """One supervised replay loop. Stop admission and drain writes before stopping it."""
        if not 0 < interval_s < self.alert_s:
            raise ValueError("invalid safety replay interval")
        delay = interval_s
        while not stop.is_set():
            try:
                await self.recover()
            except RuntimeError:
                # Failed families remain fenced. Keep retrying and checking expiry.
                delay = min(delay * 2, self.alert_s)
            else:
                delay = interval_s
            try:
                await asyncio.wait_for(stop.wait(), delay)
            except TimeoutError:
                continue

    def _recover(self) -> None:
        alerts, expired = self.queue.sweep(
            now=int(time()), alert_age=self.alert_s, max_age=self.max_age_s
        )
        for event in alerts:
            log_event("safety_queue_alert", "warning", event=str(event))
        for loss in expired:
            log_event(
                "safety_event_expired_unreplayed",
                "error",
                event=str(loss.event),
                tier=loss.tier,
                age=loss.age,
            )
            self.gates.family(loss.family).confirm(loss.event)
        failed: set[UUID] = set()
        for item in self.queue.ordered():
            if item.family in failed:
                continue
            try:
                self._commit(item, replay=True)
            except Exception:  # noqa: BLE001 - never log database errors or submitted data
                failed.add(item.family)
                log_event("safety_replay_failed", "error", event=str(item.event))
        if failed:
            raise RuntimeError("safety_replay_incomplete")

    async def history(self, family: UUID, conversation: UUID | None) -> safety.History:
        """Call before routine admission. A failed read cannot publish an empty map."""
        gate = self.gates.family(family)
        generation = gate.generation()
        value = await asyncio.to_thread(self._history, family, conversation)
        if not self.gates.history_known(family):
            self.gates.load_family(family, value.mark)
        if value.snapshot.mode != "unknown":
            gate.fill(generation, value.snapshot)
        return value

    def _history(self, family: UUID, conversation: UUID | None) -> safety.History:
        with self.transaction(family) as tx:
            if tx.scope.family_id != family:
                raise ValueError("safety_scope_mismatch")
            return safety.history(tx, conversation)
