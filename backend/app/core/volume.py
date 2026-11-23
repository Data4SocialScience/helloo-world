"""Queue-volume start-up (SR-24 section 2 volume layer; IR-02 in part; IR-07; F03-X19).

At start, before any request is admitted:

1. If `admission.lock` exists, it is opened (never created) and an exclusive
   non-blocking `flock` is taken on it first, held for the life of the
   process. Not obtained: refuse with `admission_lock_held`, admit nothing,
   change nothing (F03-AC45, first part).
2. The volume must already hold `admission.lock` and `boot_counter` from
   earlier starts. If either is missing (volume replaced, wiped, not mounted,
   or never initialised), the start is refused with `queue_volume_reset`,
   unless the operator gives the explicit reset option. A first start on an
   empty volume is treated the same way, so the reset is always recorded.
   With the option and no lock file, the lock file is created, then locked.
3. The boot counter is incremented, written and flushed once.
4. The clean-shutdown marker is removed. If it was absent, the previous
   process did not drain: `unclean_restart` (F03-X17).

On drain, the clean-shutdown marker is written last.

DECISION_PENDING: D46 (single admitting process; built for T1 under the brief,
not approved).

Linux and macOS only: `fcntl.flock` does not exist on Windows.
"""

from __future__ import annotations

import fcntl
import os
from dataclasses import dataclass
from pathlib import Path

LOCK_FILE = "admission.lock"
BOOT_COUNTER_FILE = "boot_counter"
CLEAN_SHUTDOWN_FILE = "clean_shutdown"
_REQUIRED = (LOCK_FILE, BOOT_COUNTER_FILE)
_PRIVATE = 0o600


class VolumeError(Exception):
    pass


class VolumeUnavailable(VolumeError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class VolumeResetRefused(VolumeError):
    def __init__(self, missing: list[str]) -> None:
        super().__init__(",".join(missing))
        self.missing = missing


class ResetOptionNotNeeded(VolumeError):
    pass


class AdmissionLockHeld(VolumeError):
    pass


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_durably(path: Path, text: str) -> None:
    """Write via a temporary file, flush it, rename, and flush the directory."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, _PRIVATE)
    try:
        os.write(fd, text.encode("ascii"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    _fsync_dir(path.parent)


def _open_existing_lock(path: Path) -> int | None:
    """Open the lock file without creating it; None if it does not exist."""
    try:
        return os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise VolumeUnavailable("lock_file_unopenable") from exc


def _lock(fd: int) -> None:
    """Exclusive, non-blocking; closes the descriptor if the lock is not taken."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(fd)
        raise AdmissionLockHeld() from exc
    except OSError as exc:
        os.close(fd)
        raise VolumeUnavailable("lock_failed") from exc


def _read_boot_counter(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not text.isdigit() or int(text) < 1:
        return None
    return int(text)


@dataclass
class QueueVolume:
    path: Path
    boot_number: int
    unclean_restart: bool
    reset_accepted: bool
    _lock_fd: int

    @classmethod
    def open(cls, path: Path, accept_reset: bool) -> QueueVolume:
        if not path.is_dir():
            raise VolumeUnavailable("not_a_directory")

        # If the lock file exists, take the lock before looking at anything
        # else: another process may hold it while it records its own reset
        # (boot_counter not yet written), and this start must then report
        # admission_lock_held, not queue_volume_reset.
        lock_fd = _open_existing_lock(path / LOCK_FILE)
        if lock_fd is not None:
            _lock(lock_fd)
        try:
            missing = [name for name in _REQUIRED if not (path / name).exists()]
            if missing and not accept_reset:
                # Refused before anything is written to the volume.
                raise VolumeResetRefused(missing)
            if not missing and accept_reset:
                # The option must not stay in a start command, where it would
                # silently accept a later reset.
                raise ResetOptionNotNeeded()
        except VolumeError:
            if lock_fd is not None:
                os.close(lock_fd)
            raise

        if lock_fd is None:
            # Recorded reset with no lock file: create it, then lock.
            try:
                lock_fd = os.open(path / LOCK_FILE, os.O_RDWR | os.O_CREAT, _PRIVATE)
            except OSError as exc:
                raise VolumeUnavailable("lock_file_unopenable") from exc
            _lock(lock_fd)

        try:
            marker = path / CLEAN_SHUTDOWN_FILE
            if missing:
                # Volume reset recorded by the operator. The counter restarts
                # at 1; see the T1 pull request, problem report P7.
                boot = 1
                unclean = False
            else:
                previous = _read_boot_counter(path / BOOT_COUNTER_FILE)
                if previous is None:
                    raise VolumeUnavailable("boot_counter_invalid")
                boot = previous + 1
                unclean = not marker.exists()
            os.fchmod(lock_fd, _PRIVATE)
            _write_durably(path / BOOT_COUNTER_FILE, f"{boot}\n")
            if marker.exists():
                marker.unlink()
                _fsync_dir(path)
        except OSError as exc:
            os.close(lock_fd)
            raise VolumeUnavailable("volume_write_failed") from exc
        except VolumeError:
            os.close(lock_fd)
            raise

        return cls(path, boot, unclean, bool(missing), lock_fd)

    def mark_clean_shutdown(self) -> None:
        """Written last on drain (IR-07)."""
        _write_durably(self.path / CLEAN_SHUTDOWN_FILE, f"{self.boot_number}\n")

    def close(self) -> None:
        """Releases the lock (the process exiting releases it too)."""
        os.close(self._lock_fd)
