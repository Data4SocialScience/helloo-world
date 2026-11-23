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
    AppProcess,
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
