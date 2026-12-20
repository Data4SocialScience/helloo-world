"""Start-up errors outside the configuration check (independent T1 review, F7).

SR-21 (AGENTS.md section 8 item 1): logs carry ids and codes only. A usage
error (argparse) and any unexpected error after the configuration check must
each leave only code records on stderr, never a traceback or usage text, and
exit with a code documented in backend/OPERATIONS.md.

These tests do not need flock: the usage error happens before the volume
layer is imported, and the unexpected errors are raised from a stand-in for
the volume layer and the server, so they run on every platform.
"""

from __future__ import annotations

import logging
import re
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.support import (
    BACKEND,
    EXIT_SOFTWARE,
    EXIT_USAGE,
    assert_codes_only,
    base_env,
    run_to_exit,
)

CANARY = "CANARY-STARTUP-ERROR-5d1e"


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """main() routes library logs through its own handler; put the root
    logger back afterwards so other tests see pytest's handlers."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_SR21_usage_error_is_a_code_record_and_exits_usage(tmp_path: Path) -> None:
    """argparse would print usage text (with the unknown argument) and exit 2,
    a code the runbook did not list."""
    result = run_to_exit(base_env(tmp_path), args=[f"--{CANARY}"])
    assert result.returncode == EXIT_USAGE, result.stderr
    records = assert_codes_only(result.stderr)
    assert CANARY not in result.stderr and CANARY not in result.stdout
    assert any(
        r["code"] == "startup_refused" and r.get("reason") == "usage_invalid" for r in records
    ), records


@pytest.mark.parametrize("option", ["--a", "--acc", "-h", "--help"])
def test_F03_AC47_SR21_abbreviations_and_help_are_usage_errors(option: str) -> None:
    # An accepted abbreviation would reach configuration validation (exit 78)
    # instead of recording a reset on a real volume.
    result = run_to_exit({}, args=[option])
    assert result.returncode == EXIT_USAGE, result.stderr
    assert result.stdout == ""
    records = assert_codes_only(result.stderr)
    assert [r["code"] for r in records] == ["usage_invalid", "startup_refused"]
    assert records[-1]["reason"] == "usage_invalid"


class _FakeVolume:
    boot_number = 1
    reset_accepted = False
    unclean_restart = False

    def close(self) -> None:
        return None


def _stand_in_volume_module(open_volume: Any) -> types.ModuleType:
    module = types.ModuleType("app.core.volume")

    class VolumeError(Exception):
        pass

    for name in (
        "AdmissionLockHeld",
        "ResetOptionNotNeeded",
        "VolumeResetRefused",
        "VolumeUnavailable",
    ):
        setattr(module, name, type(name, (VolumeError,), {}))
    module.QueueVolume = types.SimpleNamespace(open=open_volume)  # type: ignore[attr-defined]
    return module


def _raise(*_args: object, **_kwargs: object) -> Any:
    raise RuntimeError(CANARY)


@pytest.mark.usefixtures("restore_logging")
@pytest.mark.parametrize("where", ["volume_open", "server_build"])
def test_SR21_unexpected_error_after_configuration_is_a_code_record_and_exits_software(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    where: str,
) -> None:
    for key, value in base_env(tmp_path).items():
        monkeypatch.setenv(key, value)
    if where == "volume_open":
        volume = _stand_in_volume_module(_raise)
    else:
        volume = _stand_in_volume_module(lambda *_a, **_k: _FakeVolume())
        import app.server

        monkeypatch.setattr(app.server, "build_server", _raise)
    monkeypatch.setitem(sys.modules, "app.core.volume", volume)

    from app.__main__ import main

    code = main([])
    captured = capsys.readouterr()
    assert code == EXIT_SOFTWARE, captured.err
    records = assert_codes_only(captured.err)
    assert CANARY not in captured.err and CANARY not in captured.out
    assert any(
        r["code"] == "startup_failed" and r.get("exception") == "RuntimeError" for r in records
    ), records
    assert "startup_complete" not in [r["code"] for r in records]


# Listed here, not imported from app/__main__.py, so the runbook is checked
# against what the tests expect the process to do.
EXIT_CODES = {0, 64, 69, 70, 73, 74, 75, 78}


def test_SR21_every_exit_code_is_documented_in_the_runbook() -> None:
    text = (BACKEND / "OPERATIONS.md").read_text(encoding="utf-8")
    section = text.split("## Exit codes", 1)[1]
    documented = {int(m) for m in re.findall(r"^\|\s*(\d+)\s*\|", section, re.MULTILINE)}
    assert documented == EXIT_CODES
    # argparse's own exit code 2 is mapped to 64, and the runbook says so.
    assert re.search(r"\b2\b", section), "exit code 2 (argparse) is not mentioned"
