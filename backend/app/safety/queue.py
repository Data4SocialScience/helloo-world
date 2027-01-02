"""Synthetic file mechanics only. One owner on a private volume, off the event loop.

The caller supplies validated codes and trusted identifiers. Opaque references are
fixture codes, not a release format. Restart requires fresh database checks
for deletion and confirmation and a sweep before any replay.
"""

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.safety.state import Families, Tier

type Identity = tuple[UUID, str, int, Tier]


type Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]


@dataclass(frozen=True)
class Receipt:
    status: Literal["flushed", "duplicate", "confirmed", "purged", "cutoff"]
    holder: UUID | None = field(default=None, repr=False)

    def __bool__(self) -> bool:
        raise TypeError("inspect the append status explicitly")


@dataclass(frozen=True)
class Expiry:
    family: UUID = field(repr=False)
    event: UUID
    tier: Tier
    age: int

    def log_fields(self) -> tuple[UUID, Tier, int]:
        return self.event, self.tier, self.age


class Entry(BaseModel):
    version: Literal[1] = 1
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)
    kind: Literal["concern"] = "concern"
    event: UUID
    boot: int
    epoch: int
    snapshot: Literal["on", "off", "unknown"]
    family: UUID
    conversation: UUID | None = None
    client_hash: str = Field(pattern="^[0-9a-f]{64}$")
    rules: tuple[Code, ...]
    tier: Tier
    triggers: tuple[tuple[Code, Code, Code], ...]
    question: int | None = None
    response: int
    bundle: int
    referrals: tuple[UUID, ...] = ()
    observed: int | None = None
    created: int

    @property
    def identity(self) -> Identity:
        return self.family, self.client_hash, self.response, self.tier


def _line(item: Entry) -> bytes:
    payload = item.model_dump_json().encode()
    return hashlib.sha256(payload).hexdigest().encode() + b" " + payload + b"\n"


def _read(line: bytes) -> tuple[Entry | None, bool]:
    """Only a final, unterminated line may need separator repair."""
    digest, _, payload = line.removesuffix(b"\n").partition(b" ")
    repair = not line.endswith(b"\n")
    if repair and digest == hashlib.sha256(payload[:-1]).hexdigest().encode():
        # One damaged byte instead of LF. Still require a valid record below.
        payload = payload[:-1]
    if digest != hashlib.sha256(payload).hexdigest().encode():
        # A missing separator can join two records. Never compact away a valid suffix.
        if b"}" in payload and b' {"' in payload:
            raise ValueError("queue_framing")
        return None, False
    try:
        return Entry.model_validate_json(payload), repair
    except ValidationError:
        # A rollback may encounter a newer format. Preserve the complete file.
        raise ValueError("queue_format_unknown") from None


def _sync_directory(root: Path) -> None:
    if os.name == "posix":
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


class Queue:
    """Synchronous primitives. Discard the owner after an uncertain I/O failure."""

    def __init__(self, root: Path):
        self.path = root / "concerns"
        self._temp = root / "concerns.tmp"
        self._lock = Lock()
        self._items: dict[Identity, Entry] = {}
        self._removed: dict[Identity, int] = {}
        self._purged: set[UUID] = set()
        self._cutoff: int | None = None
        self._failed = False
        self.corrupt = 0
        self.repaired = 0
        self._temp.unlink(missing_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        _sync_directory(root)
        with self.path.open("rb") as stream:
            for line in stream:
                item, repaired = _read(line)
                self.repaired += int(repaired)
                if item is None:
                    self.corrupt += 1
                else:
                    self._items.setdefault(item.identity, item)
        if self.corrupt or self.repaired:
            self._rewrite(self._items)

    def _check(self) -> None:
        if self._failed:
            raise OSError("queue requires recovery")

    def ordered(self) -> list[Entry]:
        with self._lock:
            self._check()
            return sorted(self._items.values(), key=lambda item: (item.boot, item.epoch))

    def seed(self, families: Families) -> None:
        """Before admission, block each affected family until replay or removal."""
        for item in self.ordered():
            families.get(item.family).restore_offline(item.event)

    def canonical(self, item: Entry) -> Entry:
        """A retry must use the already flushed evidence and original consent."""
        with self._lock:
            self._check()
            return self._items.get(item.identity, item)

    def append(self, item: Entry) -> Receipt:
        # DECISION_PENDING: D47. Only a successful flush is acknowledged.
        with self._lock:
            self._check()
            if item.family in self._purged:
                return Receipt("purged")
            if existing := self._items.get(item.identity):
                return Receipt("duplicate", existing.event)
            if item.identity in self._removed:
                return Receipt("confirmed")
            if self._cutoff is not None and item.created <= self._cutoff:
                return Receipt("cutoff")
            try:
                with self.path.open("ab") as stream:
                    stream.write(_line(item))
                    stream.flush()
                    os.fsync(stream.fileno())
            except BaseException:
                self._failed = True
                raise
            self._items[item.identity] = item
            return Receipt("flushed", item.event)

    def _rewrite(self, keep: dict[Identity, Entry]) -> None:
        try:
            fd = os.open(self._temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as stream:
                for item in keep.values():
                    stream.write(_line(item))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(self._temp, self.path)
            _sync_directory(self.path.parent)
        except BaseException:
            self._failed = True
            raise
        self._items = keep

    def confirm(self, item: Entry) -> UUID:
        with self._lock:
            self._check()
            held = self._items.get(item.identity, item)
            if item.identity in self._items:
                self._rewrite({k: v for k, v in self._items.items() if k != item.identity})
            if item.family not in self._purged:
                self._removed[item.identity] = max(
                    held.created, item.created, self._removed.get(item.identity, item.created)
                )
            return held.event

    def purge(self, family: UUID) -> None:
        with self._lock:
            self._check()
            self._purged.add(family)
            self._rewrite({k: v for k, v in self._items.items() if v.family != family})
            self._removed = {k: t for k, t in self._removed.items() if k[0] != family}

    def sweep(self, *, now: int, alert_age: int, max_age: int) -> tuple[list[UUID], list[Expiry]]:
        """DECISION_PENDING: D48. Return alert ids and minimal expiry facts."""
        if not 0 < alert_age < max_age:
            raise ValueError("invalid ages")
        with self._lock:
            self._check()
            # Allow one clock tick of jitter without moving the cutoff backwards.
            if self._cutoff is not None and now - max_age < self._cutoff - 1:
                raise ValueError("queue_clock_rollback")
            alerts = []
            expired = []
            keep = self._items.copy()
            for item in sorted(self._items.values(), key=lambda x: x.created):
                age = now - item.created
                if age >= max_age:
                    expired.append(Expiry(item.family, item.event, item.tier, age))
                    del keep[item.identity]
                elif age >= alert_age:
                    alerts.append(item.event)
            if expired:
                self._rewrite(keep)
            cutoff = now - max_age
            if self._cutoff is None or cutoff > self._cutoff:
                self._cutoff = cutoff
                self._removed = {k: t for k, t in self._removed.items() if t > cutoff}
            return alerts, expired
