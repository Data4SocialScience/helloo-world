"""F03-AC44 / TS-10 / FX87: configuration failures stop the start (SR-24 section 1, IR-01).

Each case starts the real process (`python -m app`) once with one setting
missing, unparseable, out of range, or breaking its relation, and checks that
it exits nonzero, names the setting and the rule in the log, never opens the
queue volume, and never admits a request.

The settings below are listed from docs/spec/flows/README.md SR-24 section 1
on purpose, not imported from the application, so the test cannot agree with
a wrong implementation by construction.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.support import (
    EXIT_CONFIG,
    base_env,
    log_events,
    port_open,
    run_to_exit,
)

# Partial (review finding F2). Missing rule: SR-24 section 1 requires
# P_DELETION_PERIOD to equal the period stated in
# [POLICY_COPY: DELETION_TIMELINE]. That copy is a placeholder, so the rule
# cannot be built or tested yet (AGENTS.md section 3). docs/spec/build-order.md
# also assigns F03-AC44 to T1 + T6. TS-10 records stay "complete": false and
# change no register status until both are in place.
pytestmark = pytest.mark.scenario("TS-10", partial=True)

INTEGER = [
    "P_ADMITTING_PROCESSES",
    "P_SAFETY_PENDING_WAIT_MS",
    "P_PROCESSING_LEASE_S",
    "P_DRAIN_TIMEOUT_S",
    "P_SINGLETON_CHECK_S",
    # Relation inputs, required at start (proposal P3, approved 2026-11-22)
    "P_ADMISSION_BUDGET_S",
    "P_REPLY_DEADLINE_S",
    "P_COMMIT_BUDGET_S",
]
DURATION = [
    "P_SAFETY_QUEUE_ALERT_AGE",
    "P_SAFETY_QUEUE_MAX_AGE",
    "P_DELETION_PERIOD",
    "P_DELETION_RECORD_RETENTION",
]
BOOLEAN = ["P_BAND_5_8_ENABLED", "P_BAND_9_11_ENABLED", "P_BAND_12_15_ENABLED"]
INFRASTRUCTURE = ["QUEUE_VOLUME_PATH", "PORT", "BIND_HOST"]
REQUIRED = INTEGER + DURATION + BOOLEAN + INFRASTRUCTURE

UNPARSEABLE: list[tuple[str, str]] = (
    [(s, "ten") for s in INTEGER]
    + [(s, "1.5") for s in ("P_SAFETY_PENDING_WAIT_MS", "P_SINGLETON_CHECK_S")]
    + [(s, "ten") for s in DURATION]
    # Years and months have no fixed length (proposal P5, approved)
    + [("P_DELETION_PERIOD", "P1M"), ("P_SAFETY_QUEUE_MAX_AGE", "P1Y")]
    + [(s, "yes") for s in BOOLEAN]
    + [("P_BAND_12_15_ENABLED", "False")]
    + [("PORT", "ten"), ("QUEUE_VOLUME_PATH", "relative/queue")]
)

OUT_OF_RANGE: list[tuple[str, str]] = [
    ("P_ADMITTING_PROCESSES", "2"),
    ("P_ADMITTING_PROCESSES", "0"),
    ("P_SAFETY_PENDING_WAIT_MS", "50"),  # FX87
    ("P_SAFETY_PENDING_WAIT_MS", "5001"),
    ("P_SAFETY_QUEUE_ALERT_AGE", "PT0S"),
    ("P_DELETION_PERIOD", "PT0S"),
    ("P_SINGLETON_CHECK_S", "0"),
    ("P_SINGLETON_CHECK_S", "31"),
    ("P_ADMISSION_BUDGET_S", "0"),
    ("P_REPLY_DEADLINE_S", "0"),
    ("P_COMMIT_BUDGET_S", "0"),
    ("PORT", "0"),
    ("PORT", "65536"),
]

# (setting whose rule breaks, overrides). Test values: ADMISSION_BUDGET_S=2,
# ALERT=PT1H, MAX=P7D, DELETION_PERIOD=P30D, RETENTION=P30D,
# REPLY_DEADLINE_S=10, COMMIT_BUDGET_S=2, LEASE=15, DRAIN=20.
RELATION: list[tuple[str, dict[str, str]]] = [
    ("P_SAFETY_PENDING_WAIT_MS", {"P_ADMISSION_BUDGET_S": "1", "P_SAFETY_PENDING_WAIT_MS": "1500"}),
    ("P_SAFETY_QUEUE_ALERT_AGE", {"P_SAFETY_QUEUE_ALERT_AGE": "P7D"}),
    # FX87: maximum age longer than the deletion period
    (
        "P_SAFETY_QUEUE_MAX_AGE",
        {"P_SAFETY_QUEUE_MAX_AGE": "P31D", "P_DELETION_RECORD_RETENTION": "P31D"},
    ),
    # FX87: deletion-record retention shorter than the maximum age
    ("P_DELETION_RECORD_RETENTION", {"P_DELETION_RECORD_RETENTION": "P6D"}),
    ("P_PROCESSING_LEASE_S", {"P_PROCESSING_LEASE_S": "12"}),
    ("P_DRAIN_TIMEOUT_S", {"P_DRAIN_TIMEOUT_S": "14"}),
]


def _start_and_check(
    tmp_path: Path, overrides: dict[str, str | None], setting: str, kind: str
) -> None:
    queue = tmp_path / "queue"
    queue.mkdir()
    settings: dict[str, str | None] = dict(base_env(queue))
    settings.update(overrides)
    raw_port = settings.get("PORT")
    port = int(raw_port) if raw_port and raw_port.isdigit() else 0

    result = run_to_exit(settings)

    assert result.returncode == EXIT_CONFIG, result.stderr
    problems = [e for e in log_events(result.stderr) if e.get("code") == "config_invalid"]
    named = [(e.get("setting"), e.get("kind")) for e in problems]
    assert (setting, kind) in named, named
    assert all(e.get("rule") for e in problems), "every problem names its rule"
    codes = [e.get("code") for e in log_events(result.stderr)]
    assert "startup_refused" in codes
    # Nothing admitted: start-up never completed (logged only once the port is bound).
    assert "startup_complete" not in codes
    # Validation happens before the queue is opened: nothing written to the volume.
    assert list(queue.iterdir()) == []
    # And the port is not open after the process exited.
    if 0 < port < 65536:
        assert not port_open(port)


@pytest.mark.parametrize("setting", REQUIRED)
def test_F03_AC44_missing_setting_stops_start(tmp_path: Path, setting: str) -> None:
    _start_and_check(tmp_path, {setting: None}, setting, "missing")


@pytest.mark.parametrize("setting", REQUIRED)
def test_F03_AC44_empty_setting_counts_as_missing(tmp_path: Path, setting: str) -> None:
    _start_and_check(tmp_path, {setting: ""}, setting, "missing")


@pytest.mark.parametrize(("setting", "value"), UNPARSEABLE)
def test_F03_AC44_unparseable_setting_stops_start(tmp_path: Path, setting: str, value: str) -> None:
    _start_and_check(tmp_path, {setting: value}, setting, "unparseable")


@pytest.mark.parametrize(("setting", "value"), OUT_OF_RANGE)
def test_F03_AC44_out_of_range_setting_stops_start(
    tmp_path: Path, setting: str, value: str
) -> None:
    _start_and_check(tmp_path, {setting: value}, setting, "out_of_range")


@pytest.mark.parametrize(("setting", "overrides"), RELATION, ids=[r[0] for r in RELATION])
def test_F03_AC44_broken_relation_stops_start(
    tmp_path: Path, setting: str, overrides: dict[str, str]
) -> None:
    _start_and_check(tmp_path, dict(overrides), setting, "relation")


def test_F03_AC44_log_never_contains_a_setting_value(tmp_path: Path) -> None:
    """SR-24 section 1: the log names the setting and rule, never the value."""
    canary = "CANARY-SETTING-VALUE-7f3a"
    queue = tmp_path / "queue"
    queue.mkdir()
    settings: dict[str, str | None] = dict(base_env(queue))
    settings["P_SAFETY_QUEUE_MAX_AGE"] = canary
    result = run_to_exit(settings)
    assert result.returncode == EXIT_CONFIG
    assert canary not in result.stderr
    assert canary not in result.stdout


# Values that look like their type but cannot be represented: a duration
# beyond what a duration can hold, or an integer too long to convert. Each
# must be reported as unparseable for its setting, never crash the loader,
# and never be printed (SR-24 section 1; SR-21).
HUGE_INTEGER = "31415926535" + "8" * 4989  # 5,000 digits
OVERFLOWING: list[tuple[str, str, str]] = [
    ("P_DELETION_PERIOD", "P1000000000D", "1000000000"),
    ("P_SAFETY_QUEUE_MAX_AGE", "PT99999999999999999999S", "99999999999999999999"),
    ("P_SAFETY_QUEUE_ALERT_AGE", "P999999999DT99999999999H", "99999999999"),
    ("P_DELETION_RECORD_RETENTION", "P" + HUGE_INTEGER + "D", "31415926535"),
    ("P_PROCESSING_LEASE_S", HUGE_INTEGER, "31415926535"),
    ("PORT", HUGE_INTEGER, "31415926535"),
    # Integers that parse but cannot be used as a number of seconds: 401
    # digits are beyond a float (uvicorn's drain timeout crashed on one), and
    # 10^20 seconds is beyond what a duration can hold. No policy bound is
    # implied: these are limits of representation only.
    ("P_DRAIN_TIMEOUT_S", "27182818284" + "5" * 390, "27182818284"),
    ("P_PROCESSING_LEASE_S", "16180339887" + "4" * 390, "16180339887"),
    ("P_SAFETY_PENDING_WAIT_MS", "14142135623" + "7" * 390, "14142135623"),
    ("P_DRAIN_TIMEOUT_S", "173205080756887729352", "173205080756887729352"),
    ("P_REPLY_DEADLINE_S", "223606797749978969640", "223606797749978969640"),
    ("P_COMMIT_BUDGET_S", "264575131106459059050", "264575131106459059050"),
]


@pytest.mark.parametrize(
    ("setting", "value", "canary"), OVERFLOWING, ids=[f"{s}-{c}" for s, _, c in OVERFLOWING]
)
def test_F03_AC44_unrepresentable_value_is_unparseable_and_never_printed(
    tmp_path: Path, setting: str, value: str, canary: str
) -> None:
    queue = tmp_path / "queue"
    queue.mkdir()
    settings: dict[str, str | None] = dict(base_env(queue))
    settings[setting] = value

    result = run_to_exit(settings)

    assert result.returncode == EXIT_CONFIG, result.returncode
    named = [
        (e.get("setting"), e.get("kind"))
        for e in log_events(result.stderr)
        if e.get("code") == "config_invalid"
    ]
    assert (setting, "unparseable") in named, named
    for output in (result.stdout, result.stderr):
        assert value not in output
        assert canary not in output
    assert list(queue.iterdir()) == []


def test_F03_AC44_unknown_p_setting_is_warned_and_ignored(tmp_path: Path) -> None:
    """SR-24 section 1: unknown P_ settings are logged as a warning and ignored."""
    from app.core.config import load_settings

    queue = tmp_path / "queue"
    env = base_env(queue)
    env["P_NOT_A_REAL_SETTING"] = "1"
    warnings: list[dict[str, object]] = []
    load_settings(env, warn=lambda code, **fields: warnings.append({"code": code, **fields}))
    assert {"code": "config_unknown_setting", "setting": "P_NOT_A_REAL_SETTING"} in warnings


def test_F03_AC44_valid_test_configuration_loads(tmp_path: Path) -> None:
    from app.core.config import load_settings

    settings = load_settings(base_env(tmp_path / "queue"))
    assert settings.admitting_processes == 1
    assert settings.band_12_15_enabled is False
