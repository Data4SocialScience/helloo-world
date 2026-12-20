"""Queue-volume start-up: SR-24 section 2 (volume layer), IR-02 in part, IR-07, F03-X19.

Owned criteria: F03-AC45 first part (TS-11 case (a), FX88a) and F03-AC47
(TS-12, FX89). These tests use flock and POSIX signals, so they run on Linux
(CI, or WSL2 locally). They are never skipped (AGENTS.md section 3).

FX89 also mentions two unconfirmed queue entries; the queue file and its
entries are built in T6, so T1 covers the volume-reset behaviour only and
TS-12 is recorded as partial (it changes no register status until T6 adds
the queue-entry part).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support import (
    EXIT_LOCK_HELD,
    EXIT_UNAVAILABLE,
    EXIT_USAGE,
    EXIT_VOLUME_RESET,
    EXIT_VOLUME_UNAVAILABLE,
    AppProcess,
    assert_codes_only,
    base_env,
    port_open,
)

pytestmark = pytest.mark.linux_only

RESET = "--accept-queue-volume-reset"

# FX89's two unconfirmed queue entries are built in T6 (the queue file), so
# T1 proves only the volume-reset part of F03-AC47: partial until T6.
TS12_PARTIAL = pytest.mark.scenario("TS-12", partial=True)


def _assert_refused_without_admitting(app: AppProcess) -> None:
    """The process never completed start-up: startup_complete is logged only
    after the port is bound, so its absence means nothing was admitted."""
    codes = app.codes()
    assert "startup_refused" in codes, codes
    assert "startup_complete" not in codes, codes
    assert not port_open(app.port)


def _volume_state(queue: Path) -> tuple[str, bool]:
    return (
        (queue / "boot_counter").read_text(encoding="utf-8"),
        (queue / "clean_shutdown").exists(),
    )


def _app(tmp_path: Path, queue: Path, name: str, args: list[str] | None = None) -> AppProcess:
    return AppProcess(base_env(queue), tmp_path / f"{name}.log", args or [])


def _initialised_volume(tmp_path: Path) -> Path:
    """A volume prepared by one recorded reset and one clean shutdown."""
    queue = tmp_path / "queue"
    queue.mkdir()
    first = _app(tmp_path, queue, "init", [RESET]).start()
    assert first.wait_healthy_or_exit(), first.codes()
    assert first.terminate() == 0
    return queue


@pytest.mark.scenario("TS-11", partial=True)
def test_F03_AC45_second_process_on_same_volume_exits_without_admitting(tmp_path: Path) -> None:
    queue = _initialised_volume(tmp_path)
    first = _app(tmp_path, queue, "first").start()
    try:
        assert first.wait_healthy_or_exit()
        before = _volume_state(queue)
        second = _app(tmp_path, queue, "second").start()
        assert second.wait_healthy_or_exit() is False
        assert second.wait_exit() == EXIT_LOCK_HELD
        assert "admission_lock_held" in second.codes()
        _assert_refused_without_admitting(second)
        # The refused process changed nothing on the volume.
        assert _volume_state(queue) == before
    finally:
        assert first.terminate() == 0


@TS12_PARTIAL
def test_F03_AC47_replaced_volume_is_refused_until_reset_is_recorded(tmp_path: Path) -> None:
    _initialised_volume(tmp_path)
    replaced = tmp_path / "replaced"
    replaced.mkdir()  # the volume swapped for an empty one

    refused = _app(tmp_path, replaced, "refused").start()
    assert refused.wait_healthy_or_exit() is False
    assert refused.wait_exit() == EXIT_VOLUME_RESET
    assert "queue_volume_reset" in refused.codes()
    _assert_refused_without_admitting(refused)
    assert list(replaced.iterdir()) == [], "a refused start writes nothing"

    accepted = _app(tmp_path, replaced, "accepted", [RESET]).start()
    try:
        assert accepted.wait_healthy_or_exit(), accepted.codes()
        assert "queue_volume_reset_accepted" in accepted.codes()
    finally:
        assert accepted.terminate() == 0


@TS12_PARTIAL
@pytest.mark.parametrize("removed", ["admission.lock", "boot_counter"])
def test_F03_AC47_volume_missing_one_file_is_refused(tmp_path: Path, removed: str) -> None:
    queue = _initialised_volume(tmp_path)
    (queue / removed).unlink()
    refused = _app(tmp_path, queue, "refused").start()
    assert refused.wait_healthy_or_exit() is False
    assert refused.wait_exit() == EXIT_VOLUME_RESET
    events = [e for e in refused.events() if e.get("code") == "queue_volume_reset"]
    assert events and removed in str(events[0].get("missing"))
    _assert_refused_without_admitting(refused)


@TS12_PARTIAL
def test_F03_AC47_first_start_on_empty_volume_needs_operator_option(tmp_path: Path) -> None:
    queue = tmp_path / "queue"
    queue.mkdir()
    refused = _app(tmp_path, queue, "refused").start()
    assert refused.wait_healthy_or_exit() is False
    assert refused.wait_exit() == EXIT_VOLUME_RESET
    _assert_refused_without_admitting(refused)
    assert list(queue.iterdir()) == [], "a refused start writes nothing"


def test_reset_option_on_intact_volume_is_refused(tmp_path: Path) -> None:
    """The option cannot stay in a start command and silently accept a later reset."""
    queue = _initialised_volume(tmp_path)
    before = _volume_state(queue)
    again = _app(tmp_path, queue, "again", [RESET]).start()
    assert again.wait_healthy_or_exit() is False
    assert again.wait_exit() == EXIT_USAGE
    assert "queue_volume_reset_option_not_needed" in again.codes()
    _assert_refused_without_admitting(again)
    assert _volume_state(queue) == before


def test_IR07_boot_counter_is_incremented_once_per_start(tmp_path: Path) -> None:
    queue = _initialised_volume(tmp_path)
    assert (queue / "boot_counter").read_text(encoding="utf-8").strip() == "1"
    for expected in (2, 3):
        app = _app(tmp_path, queue, f"boot{expected}").start()
        assert app.wait_healthy_or_exit()
        assert (queue / "boot_counter").read_text(encoding="utf-8").strip() == str(expected)
        assert app.terminate() == 0


def test_IR07_clean_shutdown_marker_is_written_on_drain_and_removed_at_start(
    tmp_path: Path,
) -> None:
    queue = _initialised_volume(tmp_path)
    assert (queue / "clean_shutdown").exists(), "written last on drain"
    app = _app(tmp_path, queue, "next").start()
    try:
        assert app.wait_healthy_or_exit()
        assert not (queue / "clean_shutdown").exists(), "removed at start"
        assert "unclean_restart" not in app.codes()
    finally:
        assert app.terminate() == 0
    assert (queue / "clean_shutdown").exists()


def test_IR07_missing_marker_raises_unclean_restart(tmp_path: Path) -> None:
    queue = _initialised_volume(tmp_path)
    crashed = _app(tmp_path, queue, "crashed").start()
    assert crashed.wait_healthy_or_exit()
    crashed.kill()  # no drain, so no marker
    assert not (queue / "clean_shutdown").exists()

    after = _app(tmp_path, queue, "after").start()
    try:
        assert after.wait_healthy_or_exit()
        assert "unclean_restart" in after.codes()
    finally:
        assert after.terminate() == 0


def test_IR07_unreadable_marker_raises_unclean_restart(tmp_path: Path) -> None:
    queue = _initialised_volume(tmp_path)
    marker = queue / "clean_shutdown"
    marker.chmod(0o000)
    after = _app(tmp_path, queue, "after").start()
    try:
        assert after.wait_healthy_or_exit(), after.codes()
        assert "unclean_restart" in after.codes()
        assert not marker.exists()
    finally:
        assert after.terminate() == 0
    assert marker.read_bytes() == (queue / "boot_counter").read_bytes()


def test_lock_and_counter_files_are_private_to_the_service_user(tmp_path: Path) -> None:
    """F03 section 8.1: written and readable only by the service user."""
    queue = _initialised_volume(tmp_path)
    for name in ("admission.lock", "boot_counter", "clean_shutdown"):
        mode = (queue / name).stat().st_mode & 0o777
        assert mode == 0o600, (name, oct(mode))


@pytest.mark.parametrize("option", [[], [RESET]], ids=["plain", "reset_option"])
def test_lock_is_taken_before_the_volume_is_inspected(tmp_path: Path, option: list[str]) -> None:
    """A second process must not report queue_volume_reset (or record a reset)
    while another process holds admission.lock, even if boot_counter is absent,
    as it is during the first process's own recorded reset."""
    import fcntl
    import os

    queue = tmp_path / "queue"
    queue.mkdir()
    (queue / "admission.lock").touch(mode=0o600)
    holder = os.open(queue / "admission.lock", os.O_RDWR)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        second = _app(tmp_path, queue, "second", option).start()
        assert second.wait_healthy_or_exit() is False
        assert second.wait_exit() == EXIT_LOCK_HELD
        codes = second.codes()
        assert "admission_lock_held" in codes
        assert "queue_volume_reset" not in codes
        assert "queue_volume_reset_accepted" not in codes
        _assert_refused_without_admitting(second)
        assert sorted(p.name for p in queue.iterdir()) == ["admission.lock"]
    finally:
        os.close(holder)


def test_port_in_use_exits_unavailable_without_starting(tmp_path: Path) -> None:
    """startup_complete is logged only once the port is bound; a bind failure
    exits with its own code and leaves no clean-shutdown marker."""
    import socket

    queue = _initialised_volume(tmp_path)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        settings = base_env(queue, port=held.getsockname()[1])
        blocked = AppProcess(settings, tmp_path / "blocked.log").start()
        assert blocked.wait_exit() == EXIT_UNAVAILABLE
    codes = blocked.codes()
    assert "listen_failed" in codes
    assert "startup_refused" in codes
    assert "startup_complete" not in codes
    assert not (queue / "clean_shutdown").exists(), "no clean-shutdown marker"

    after = _app(tmp_path, queue, "after").start()
    try:
        assert after.wait_healthy_or_exit()
        assert "unclean_restart" in after.codes()
    finally:
        assert after.terminate() == 0


# --- Independent T1 review, F5: a stale clean-shutdown marker -----------------


def test_IR07_marker_from_an_earlier_boot_counts_as_unclean(tmp_path: Path) -> None:
    """A marker names the boot that drained. If boot 2 wrote its counter and
    then died before removing boot 1's marker, the marker left on the volume
    is boot 1's: boot 2 did not drain, so the next start is unclean."""
    queue = _initialised_volume(tmp_path)
    assert (queue / "clean_shutdown").read_text(encoding="utf-8").strip() == "1"
    (queue / "boot_counter").write_text("2\n", encoding="utf-8")

    after = _app(tmp_path, queue, "after").start()
    try:
        assert after.wait_healthy_or_exit(), after.codes()
        assert "unclean_restart" in after.codes()
    finally:
        assert after.terminate() == 0


def test_IR07_marker_is_removed_before_the_boot_counter_is_written(tmp_path: Path) -> None:
    """The start fails while writing the new boot counter (its temporary file
    cannot be created). The old marker must already be gone, so the next start
    does not take the failed start for a clean shutdown."""
    queue = _initialised_volume(tmp_path)
    blocker = queue / "boot_counter.tmp"
    blocker.mkdir()

    failed = _app(tmp_path, queue, "failed").start()
    assert failed.wait_healthy_or_exit() is False
    assert failed.wait_exit() == EXIT_VOLUME_UNAVAILABLE
    _assert_refused_without_admitting(failed)
    assert not (queue / "clean_shutdown").exists(), "marker removed before the counter write"

    blocker.rmdir()
    after = _app(tmp_path, queue, "after").start()
    try:
        assert after.wait_healthy_or_exit(), after.codes()
        assert "unclean_restart" in after.codes()
    finally:
        assert after.terminate() == 0


# --- Independent T1 review, F7: a corrupt or oversized boot counter ----------

CORRUPT_COUNTERS: list[tuple[str, bytes]] = [
    ("text", b"garbage\n"),
    ("empty", b""),
    ("zero", b"0\n"),
    ("negative", b"-3\n"),
    ("binary", b"\xff\xfe\x00"),
    # More digits than int() accepts by default (4300): used to raise ValueError
    ("oversized", b"9" * 5000 + b"\n"),
    # Parses, but no real counter gets there; refused rather than carried on
    ("beyond_64_bit", b"9" * 30 + b"\n"),
]


@pytest.mark.parametrize(
    ("case", "content"), CORRUPT_COUNTERS, ids=[c for c, _ in CORRUPT_COUNTERS]
)
def test_IR07_corrupt_boot_counter_exits_volume_unavailable_as_codes_only(
    tmp_path: Path, case: str, content: bytes
) -> None:
    queue = _initialised_volume(tmp_path)
    (queue / "boot_counter").write_bytes(content)
    marker = (queue / "clean_shutdown").read_bytes()

    refused = _app(tmp_path, queue, "refused").start()
    assert refused.wait_healthy_or_exit() is False
    assert refused.wait_exit() == EXIT_VOLUME_UNAVAILABLE
    records = assert_codes_only(refused.log_path.read_text(encoding="utf-8", errors="replace"))
    assert any(
        r["code"] == "queue_volume_unavailable" and r.get("reason") == "boot_counter_invalid"
        for r in records
    ), records
    _assert_refused_without_admitting(refused)
    # Refused before anything on the volume changed.
    assert (queue / "boot_counter").read_bytes() == content
    assert (queue / "clean_shutdown").read_bytes() == marker


def test_IR07_unreadable_boot_counter_refuses_start_without_reset(tmp_path: Path) -> None:
    queue = _initialised_volume(tmp_path)
    counter = queue / "boot_counter"
    before = {p.name: p.read_bytes() for p in queue.iterdir()}
    counter.chmod(0o000)
    try:
        refused = _app(tmp_path, queue, "refused").start()
        assert refused.wait_healthy_or_exit() is False
        assert refused.wait_exit() == EXIT_VOLUME_UNAVAILABLE
        _assert_refused_without_admitting(refused)
        records = assert_codes_only(refused.log_path.read_text(encoding="utf-8"))
        assert [(r["code"], r.get("reason")) for r in records] == [
            ("queue_volume_unavailable", "boot_counter_unreadable"),
            ("startup_refused", "queue_volume_unavailable"),
        ]
    finally:
        counter.chmod(0o600)
    assert {p.name: p.read_bytes() for p in queue.iterdir()} == before


def test_IR07_boot_counter_stat_error_is_unreadable_and_releases_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno
    import os

    from app.core.volume import QueueVolume, VolumeUnavailable

    queue = _initialised_volume(tmp_path)
    before = _volume_state(queue)
    counter = queue / "boot_counter"
    stat = Path.stat

    def fail_counter_stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if path == counter:
            raise OSError(errno.EIO, "synthetic I/O failure")
        return stat(path, follow_symlinks=follow_symlinks)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", fail_counter_stat)
        with pytest.raises(VolumeUnavailable) as raised:
            QueueVolume.open(queue, accept_reset=False)
        assert raised.value.reason == "boot_counter_unreadable"
    assert _volume_state(queue) == before
    retry = QueueVolume.open(queue, accept_reset=False)
    retry.close()


# --- Independent T1 review, F4: the volume must be writable by the service user


@pytest.mark.parametrize("initialised", [False, True], ids=["empty", "initialised"])
@pytest.mark.parametrize("option", [[], [RESET]], ids=["plain", "reset_option"])
def test_IR02_unwritable_volume_exits_volume_unavailable(
    tmp_path: Path, initialised: bool, option: list[str]
) -> None:
    """A mounted disk hides the image's own folder, so the service user may not
    be able to write to it. That is reported as an unusable volume, before the
    reset check, so an operator is never told to record a reset instead."""
    if initialised:
        queue = _initialised_volume(tmp_path)
    else:
        queue = tmp_path / "queue"
        queue.mkdir()
    before = sorted(p.name for p in queue.iterdir())
    queue.chmod(0o500)
    try:
        refused = _app(tmp_path, queue, "refused", option).start()
        assert refused.wait_healthy_or_exit() is False
        assert refused.wait_exit() == EXIT_VOLUME_UNAVAILABLE
        records = assert_codes_only(refused.log_path.read_text(encoding="utf-8"))
        assert any(
            r["code"] == "queue_volume_unavailable" and r.get("reason") == "volume_not_writable"
            for r in records
        ), records
        _assert_refused_without_admitting(refused)
        assert sorted(p.name for p in queue.iterdir()) == before
    finally:
        queue.chmod(0o700)


@pytest.mark.parametrize("option", [False, True], ids=["plain", "reset_option"])
def test_IR02_volume_not_owned_by_the_service_user_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, option: bool
) -> None:
    """Ownership cannot be changed without root in CI, so the process's user id
    is made to differ from the directory owner's instead. The Docker smoke test
    (backend/scripts/smoke_image.sh) checks the real case with uid 10001."""
    import os

    from app.core import volume

    queue = tmp_path / "queue"
    queue.mkdir(mode=0o700)
    # Read before patching: volume.os is the os module itself, so the patch
    # below replaces os.geteuid everywhere for the rest of this test.
    real = os.geteuid()
    assert queue.stat().st_uid == real, "the folder belongs to the test's own user"
    other = real + 1
    monkeypatch.setattr(volume.os, "geteuid", lambda: other)
    with pytest.raises(volume.VolumeUnavailable) as raised:
        volume.QueueVolume.open(queue, accept_reset=option)
    assert raised.value.reason == "volume_not_owned_by_service_user"
    assert list(queue.iterdir()) == []
