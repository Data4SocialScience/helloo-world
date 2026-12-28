"""Synthetic file mechanics only. One owner on a private volume, off the event loop.

The caller supplies validated codes and trusted identifiers. Integer references are
local to the fixture, not a release format. Restart requires fresh database checks
for deletion and confirmation and a sweep before any replay.
"""

import hashlib
import os
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.safety.state import Tier

type Identity = tuple[UUID, str, int]


class Entry(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid", hide_input_in_errors=True)
    kind: Literal["concern"] = "concern"
    event: UUID
    boot: int
    epoch: int
    snapshot: Literal["on", "off", "unknown"]
    family: UUID
    conversation: UUID | None = None
    client_hash: str = Field(pattern="^[0-9a-f]{64}$")
    rules: tuple[int, ...]
    tier: Tier
    triggers: tuple[tuple[int, int, int], ...]
    question: int | None = None
    response: int
    bundle: int
    referrals: tuple[UUID, ...] = ()
    observed: int | None = None
    created: int

    @property
    def identity(self) -> Identity:
        return self.family, self.client_hash, self.response


def _line(item: Entry) -> bytes:
    payload = item.model_dump_json().encode()
    return hashlib.sha256(payload).hexdigest().encode() + b" " + payload + b"\n"


def _read(line: bytes) -> Entry | None:
    digest, _, payload = line.removesuffix(b"\n").partition(b" ")
    if not line.endswith(b"\n") or digest != hashlib.sha256(payload).hexdigest().encode():
        return None
    try:
        return Entry.model_validate_json(payload)
    except ValidationError:
        return None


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
        self._temp.unlink(missing_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        _sync_directory(root)
        with self.path.open("rb") as stream:
            for line in stream:
                item = _read(line)
                if item is None:
                    self.corrupt += 1
                else:
                    self._items.setdefault(item.identity, item)
        if self.corrupt:
            self._rewrite(self._items)

    def _check(self) -> None:
        if self._failed:
            raise OSError("queue requires recovery")

    def ordered(self) -> list[Entry]:
        with self._lock:
            self._check()
            return sorted(self._items.values(), key=lambda item: (item.boot, item.epoch))

    def append(self, item: Entry) -> bool:
        # DECISION_PENDING: D47. Only a successful flush is acknowledged.
        with self._lock:
            self._check()
            if (
                item.identity in self._items
                or item.identity in self._removed
                or item.family in self._purged
                or (self._cutoff is not None and item.created <= self._cutoff)
            ):
                return False
            try:
                with self.path.open("ab") as stream:
                    stream.write(_line(item))
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError:
                self._failed = True
                raise
            self._items[item.identity] = item
            return True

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
        except OSError:
            self._failed = True
            raise
        self._items = keep

    def confirm(self, item: Entry) -> None:
        with self._lock:
            self._check()
            if item.identity in self._items:
                self._rewrite({k: v for k, v in self._items.items() if k != item.identity})
            if item.family not in self._purged:
                self._removed[item.identity] = max(
                    item.created, self._removed.get(item.identity, item.created)
                )

    def purge(self, family: UUID) -> None:
        with self._lock:
            self._check()
            self._purged.add(family)
            self._rewrite({k: v for k, v in self._items.items() if v.family != family})
            self._removed = {k: t for k, t in self._removed.items() if k[0] != family}

    def sweep(
        self, *, now: int, alert_age: int, max_age: int
    ) -> tuple[list[UUID], list[tuple[UUID, Tier, int]]]:
        """DECISION_PENDING: D48. Return alert ids and minimal expiry facts."""
        if not 0 < alert_age < max_age:
            raise ValueError("invalid ages")
        with self._lock:
            self._check()
            alerts = []
            expired = []
            keep = self._items.copy()
            for item in sorted(self._items.values(), key=lambda x: x.created):
                age = now - item.created
                if age >= max_age:
                    expired.append((item.event, item.tier, age))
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
