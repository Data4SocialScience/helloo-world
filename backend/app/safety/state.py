"""Process-local gates for trusted family keys. DECISION_PENDING: D46."""

from dataclasses import dataclass
from threading import Event, Lock
from time import monotonic, time
from typing import Literal
from uuid import UUID, uuid4

type Mark = tuple[int, int]
type Tier = Literal["concern", "urgent", "emergency"]


@dataclass(frozen=True)
class Snapshot:
    mode: Literal["unknown", "on", "off"]
    version: int | None


UNKNOWN = Snapshot("unknown", None)


@dataclass(frozen=True)
class Admission:
    family: UUID
    mark: Mark


@dataclass(frozen=True)
class Evidence:
    codes: tuple[str, ...]
    message: UUID | None
    created: int
    triggers: tuple[tuple[str, str, str], ...]
    observed: int | None


@dataclass(frozen=True)
class Detection:
    family: UUID
    mark: Mark
    event: UUID
    tier: Tier
    evidence: Evidence
    snapshot: Snapshot
    conversation: UUID | None

    @property
    def codes(self) -> tuple[str, ...]:
        return self.evidence.codes + tuple(t[0] for t in self.evidence.triggers)


class Family:
    def __init__(self, key: UUID, boot: int):
        self._key = key
        self._boot = boot
        self._lock = Lock()
        self._epoch = 0
        self._urgent = 0
        self._pending: dict[UUID, Detection] = {}
        self._offline: set[UUID] = set()
        self._changed = Event()
        self._generation = 0
        self._changing = False
        self._uncertain = False
        self._snapshot = UNKNOWN
        self._version = -1

    def snapshot(self) -> Snapshot:
        """Capture once before a model call. A later opt-in cannot authorise old words."""
        with self._lock:
            return self._snapshot

    def generation(self) -> int:
        with self._lock:
            return self._generation

    def fill(self, generation: int, value: Snapshot) -> bool:
        with self._lock:
            if (
                generation != self._generation
                or self._changing
                or self._uncertain
                or value.version is None
                or value.version < self._version
                or (
                    value.version == self._version
                    and self._snapshot != UNKNOWN
                    and value != self._snapshot
                )
            ):
                return False
            self._version = value.version
            self._snapshot = value
            return True

    def begin_change(self) -> None:
        with self._lock:
            if self._changing or self._uncertain:
                raise RuntimeError("concurrent switch")
            self._generation += 1
            self._changing = True
            self._snapshot = UNKNOWN

    def finish_change(self, value: Snapshot | None) -> None:
        """Publish after commit. None fences fills until the writer resolves commit or rollback."""
        with self._lock:
            if not self._changing:
                raise RuntimeError("no switch")
            self._generation += 1
            self._changing = False
            self._uncertain = value is None or value.version is None
            if value and value.version is not None and value.version > self._version:
                self._version = value.version
                self._snapshot = value

    def revalidate(self, generation: int, committed: Snapshot) -> None:
        """Writer only, after the uncertain transaction has definitively settled."""
        with self._lock:
            if (
                not self._uncertain
                or generation != self._generation
                or committed.version is None
                or committed.version < self._version
                or committed.mode == "unknown"
            ):
                raise RuntimeError("unresolved switch")
            self._generation += 1
            self._version = committed.version
            self._snapshot = committed
            self._uncertain = False

    def detect(
        self,
        tier: Tier,
        codes: tuple[str, ...],
        *,
        admitted: Snapshot | None = None,
        conversation: UUID | None = None,
        message: UUID | None = None,
        triggers: tuple[tuple[str, str, str], ...] = (),
        observed: int | None = None,
    ) -> Detection:
        # Prepare entropy outside. Bind the id and order atomically.
        evidence = Evidence(codes, message, int(time()), triggers, observed)
        return self._detect(uuid4(), tier, evidence, admitted, conversation)

    def _detect(
        self,
        event: UUID,
        tier: Tier,
        codes: Evidence,
        admitted: Snapshot | None,
        conversation: UUID | None,
    ) -> Detection:
        with self._lock:
            self._epoch += 1
            if tier in ("urgent", "emergency"):
                self._urgent = self._epoch
            hit = Detection(
                self._key,
                (self._boot, self._epoch),
                event,
                tier,
                codes,
                admitted or self._snapshot,
                conversation,
            )
            self._pending[event] = hit
            return hit

    def last_urgent(self) -> int:
        # DECISION_PENDING: D49. Observation only.
        with self._lock:
            return self._urgent

    def confirm(self, event: UUID) -> None:
        signal = Event()
        with self._lock:
            self._pending.pop(event, None)
            self._offline.discard(event)
            previous, self._changed = self._changed, signal
        previous.set()

    def restore_offline(self, event: UUID) -> None:
        """Startup only, before publishing the registry to any request."""
        with self._lock:
            self._offline.add(event)

    def flushed_offline(self, event: UUID) -> None:
        signal = Event()
        with self._lock:
            if self._pending.pop(event, None) is None:
                return
            self._offline.add(event)
            previous, self._changed = self._changed, signal
        previous.set()

    def observation(self) -> Admission:
        """Read the current order even during a hold. This does not grant admission."""
        with self._lock:
            return Admission(self._key, (self._boot, self._epoch))

    def admit(self, wait_s: float) -> Admission | None:
        """Blocking caller only. None means pending timeout or replay required."""
        deadline = monotonic() + wait_s
        while True:
            with self._lock:
                if self._offline:
                    return None
                if not self._pending:
                    return Admission(self._key, (self._boot, self._epoch))
                changed = self._changed
            left = deadline - monotonic()
            if left <= 0 or not changed.wait(left):
                return None

    def current(self, token: Admission) -> bool:
        if not isinstance(token, Admission):
            return False
        with self._lock:
            return (
                token.family == self._key
                and token.mark == (self._boot, self._epoch)
                and not self._pending
                and not self._offline
            )


class Families:
    def __init__(self, boot: int):
        self._boot = boot
        self._items: dict[UUID, Family] = {}
        self._lock = Lock()

    def get(self, key: UUID) -> Family:
        with self._lock:
            existing = self._items.get(key)
        if existing is not None:
            return existing
        candidate = Family(key, self._boot)
        with self._lock:
            return self._items.setdefault(key, candidate)
