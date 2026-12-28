"""Configuration contract (SR-24 section 1; IR-01; F03-AC44).

Every setting is required. There is no default value in code for any of them
(AGENTS.md section 3). Any missing, unparseable, out-of-range or
relation-breaking value is reported by setting name and rule, never by value,
and the process does not start.

Bounds below are the ones SR-24 section 1 proposes; the values themselves are
set by their owners in each deployment.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import time, timedelta
from typing import Literal
from urllib.parse import urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict
from pydantic import BaseModel, ConfigDict

from app.countries import COUNTRY_CODES

Kind = Literal["missing", "unparseable", "out_of_range", "relation"]


@dataclass(frozen=True)
class Problem:
    setting: str
    kind: Kind
    rule: str


class ConfigError(Exception):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__(f"{len(problems)} configuration problem(s)")
        self.problems = problems


class Settings(BaseModel):
    """Validated settings. No field has a default."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    # SR-24 section 1
    admitting_processes: int  # DECISION_PENDING: D46 (exactly 1)
    safety_pending_wait_ms: int
    safety_queue_alert_age: timedelta
    safety_queue_max_age: timedelta  # DECISION_PENDING: D48
    deletion_period: timedelta
    deletion_record_retention: timedelta  # DECISION_PENDING: D32
    processing_lease_s: int
    drain_timeout_s: int
    singleton_check_s: int
    band_5_8_enabled: bool
    band_9_11_enabled: bool
    band_12_15_enabled: bool
    # Inputs to SR-24 relations, required at start (proposal P3, approved 2026-11-22)
    admission_budget_s: int
    reply_deadline_s: int
    commit_budget_s: int
    # Sign-in, consent and the database (T3)
    supabase_url: str
    app_database_url: str
    alias_max_chars: int
    retention_raw_text: timedelta  # DECISION_PENDING: D06
    default_prompt_hours: tuple[time, time]
    pilot_countries: frozenset[str]  # DECISION_PENDING: D01
    # Content (AGENTS.md section 3 rule 8; SR-18): whether placeholder,
    # synthetic or unapproved content may be served. False wherever real
    # families use the app.
    allow_placeholders: bool
    # Infrastructure, also required with no default
    queue_volume_path: str
    port: int
    bind_host: str


INTEGER = "integer"
DURATION = "duration"
BOOLEAN = "boolean"
ABSOLUTE_PATH = "absolute path"
TEXT = "text"
URL = "url"
CONNINFO = "conninfo"
HOURS = "hours"
COUNTRIES = "countries"

# setting -> (field, type)
SR24_SETTINGS: dict[str, tuple[str, str]] = {
    "P_ADMITTING_PROCESSES": ("admitting_processes", INTEGER),
    "P_SAFETY_PENDING_WAIT_MS": ("safety_pending_wait_ms", INTEGER),
    "P_SAFETY_QUEUE_ALERT_AGE": ("safety_queue_alert_age", DURATION),
    "P_SAFETY_QUEUE_MAX_AGE": ("safety_queue_max_age", DURATION),
    "P_DELETION_PERIOD": ("deletion_period", DURATION),
    "P_DELETION_RECORD_RETENTION": ("deletion_record_retention", DURATION),
    "P_PROCESSING_LEASE_S": ("processing_lease_s", INTEGER),
    "P_DRAIN_TIMEOUT_S": ("drain_timeout_s", INTEGER),
    "P_SINGLETON_CHECK_S": ("singleton_check_s", INTEGER),
    "P_BAND_5_8_ENABLED": ("band_5_8_enabled", BOOLEAN),
    "P_BAND_9_11_ENABLED": ("band_9_11_enabled", BOOLEAN),
    "P_BAND_12_15_ENABLED": ("band_12_15_enabled", BOOLEAN),
}
RELATION_INPUTS: dict[str, tuple[str, str]] = {
    "P_ADMISSION_BUDGET_S": ("admission_budget_s", INTEGER),
    "P_REPLY_DEADLINE_S": ("reply_deadline_s", INTEGER),
    "P_COMMIT_BUDGET_S": ("commit_budget_s", INTEGER),
}
T3_SETTINGS: dict[str, tuple[str, str]] = {
    "SUPABASE_URL": ("supabase_url", URL),
    "APP_DATABASE_URL": ("app_database_url", CONNINFO),
    "P_ALIAS_MAX_CHARS": ("alias_max_chars", INTEGER),
    "P_RETENTION_RAW_TEXT": ("retention_raw_text", DURATION),  # DECISION_PENDING: D06
    "P_DEFAULT_PROMPT_HOURS": ("default_prompt_hours", HOURS),
    "ALLOW_PLACEHOLDERS": ("allow_placeholders", BOOLEAN),
    "P_PILOT_COUNTRIES": ("pilot_countries", COUNTRIES),  # DECISION_PENDING: D01
}
INFRASTRUCTURE: dict[str, tuple[str, str]] = {
    "QUEUE_VOLUME_PATH": ("queue_volume_path", ABSOLUTE_PATH),
    "PORT": ("port", INTEGER),
    "BIND_HOST": ("bind_host", TEXT),
}
ALL_SETTINGS = {**SR24_SETTINGS, **RELATION_INPUTS, **T3_SETTINGS, **INFRASTRUCTURE}
# Plain http is allowed only here, for the test key server.
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def _between(low: int, high: int | None) -> Callable[[object], bool]:
    return lambda v: isinstance(v, int) and v >= low and (high is None or v <= high)


def _positive_duration(v: object) -> bool:
    return isinstance(v, timedelta) and v > timedelta(0)


def _secure_url(v: object) -> bool:
    if not isinstance(v, str):
        return False
    parts = urlsplit(v)
    return parts.scheme == "https" or parts.hostname in _LOOPBACK


# The longest keeping period a date can be moved by in any request: a limit
# of representation (review n1), not a choice of period. DECISION_PENDING: D06
_LONGEST_PERIOD = timedelta(days=36500)


def _keeping_period(v: object) -> bool:
    return _positive_duration(v) and isinstance(v, timedelta) and v <= _LONGEST_PERIOD


def _ordered_hours(v: object) -> bool:
    return isinstance(v, tuple) and v[0] < v[1]


def _known_countries(v: object) -> bool:
    return isinstance(v, frozenset) and v <= frozenset(COUNTRY_CODES)


# Standalone ranges: setting -> (check, rule text)
_RANGES: dict[str, tuple[Callable[[object], bool], str]] = {
    "P_ADMITTING_PROCESSES": (_between(1, 1), "exactly 1 (D46)"),  # DECISION_PENDING: D46
    "P_SAFETY_PENDING_WAIT_MS": (_between(100, 5000), "100 to 5000"),
    "P_SAFETY_QUEUE_ALERT_AGE": (_positive_duration, "greater than zero"),
    "P_DELETION_PERIOD": (_positive_duration, "greater than zero"),
    "P_SINGLETON_CHECK_S": (_between(1, 30), "1 to 30"),
    "P_ADMISSION_BUDGET_S": (_between(1, None), "greater than zero"),
    "P_REPLY_DEADLINE_S": (_between(1, None), "greater than zero"),
    "P_COMMIT_BUDGET_S": (_between(1, None), "greater than zero"),
    "PORT": (_between(1, 65535), "1 to 65535"),
    "SUPABASE_URL": (_secure_url, "https, or http on a loopback address"),
    "P_ALIAS_MAX_CHARS": (_between(1, None), "greater than zero"),
    "P_RETENTION_RAW_TEXT": (_keeping_period, "greater than zero and at most P36500D"),
    "P_DEFAULT_PROMPT_HOURS": (_ordered_hours, "start before end"),
    "P_PILOT_COUNTRIES": (_known_countries, "ISO 3166-1 alpha-2 codes only"),
}

_COUNTRIES_RE = re.compile(r"[A-Z]{2}(,[A-Z]{2})*")
_INTEGER_RE = re.compile(r"-?[0-9]+")
# ISO 8601 durations with days, hours, minutes and seconds only (proposal P5):
# years and months have no fixed length; weeks are written as days.
_DURATION_RE = re.compile(
    r"P(?!$)(?:(?P<d>[0-9]+)D)?(?:T(?=[0-9])(?:(?P<h>[0-9]+)H)?(?:(?P<m>[0-9]+)M)?(?:(?P<s>[0-9]+)S)?)?"
)

_HOURS_RE = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])")

# Integer settings that are a number of seconds or milliseconds. Each must
# also be usable as one: as a float (uvicorn's drain timeout is one) and as a
# duration. This is a limit of representation, not a policy bound.
_TIME_UNITS: dict[str, str] = {
    "P_SAFETY_PENDING_WAIT_MS": "milliseconds",
    "P_PROCESSING_LEASE_S": "seconds",
    "P_DRAIN_TIMEOUT_S": "seconds",
    "P_SINGLETON_CHECK_S": "seconds",
    "P_ADMISSION_BUDGET_S": "seconds",
    "P_REPLY_DEADLINE_S": "seconds",
    "P_COMMIT_BUDGET_S": "seconds",
}

_TYPE_RULES = {
    INTEGER: "an integer",
    DURATION: "an ISO 8601 duration in days, hours, minutes and seconds, such as P30D or PT12H",
    BOOLEAN: "true or false",
    ABSOLUTE_PATH: "an absolute path",
    TEXT: "non-empty text",
    URL: "an http or https address with a host and nothing after it",
    CONNINFO: "a PostgreSQL connection string",
    HOURS: "two times of day as HH:MM-HH:MM",
    COUNTRIES: "two-letter country codes separated by commas",
}


def _rule(name: str, kind: str) -> str:
    unit = _TIME_UNITS.get(name)
    if unit is not None:
        return f"an integer number of {unit} that a duration can hold"
    if kind == INTEGER:
        return "an integer that a floating-point number can hold"
    return _TYPE_RULES[kind]


def _parse(name: str, kind: str, raw: str) -> object | None:
    """The parsed value, or None if the text is not a value of this type.

    A value that matches the syntax but cannot be represented (an integer
    too long to convert or too large for a float, a number of seconds or a
    duration beyond what a duration can hold) is not a value of the type
    either: it is reported as unparseable, never raised, because a traceback
    would print it (SR-21), and because it would fail later, where it is
    used (uvicorn's drain timeout).
    """
    try:
        return _parse_or_raise(name, kind, raw)
    except (ValueError, OverflowError, psycopg.ProgrammingError):
        return None


def _parse_or_raise(name: str, kind: str, raw: str) -> object | None:
    if kind == INTEGER:
        if not _INTEGER_RE.fullmatch(raw):
            return None
        value = int(raw)
        float(value)  # OverflowError beyond a float
        unit = _TIME_UNITS.get(name)
        if unit is not None:
            timedelta(**{unit: value})  # OverflowError beyond a duration
        return value
    if kind == DURATION:
        m = _DURATION_RE.fullmatch(raw)
        if m is None:
            return None
        parts = {k: int(v) if v else 0 for k, v in m.groupdict().items()}
        return timedelta(days=parts["d"], hours=parts["h"], minutes=parts["m"], seconds=parts["s"])
    if kind == BOOLEAN:
        return {"true": True, "false": False}.get(raw)
    if kind == ABSOLUTE_PATH:
        return raw if os.path.isabs(raw) else None
    if kind == TEXT:
        return raw
    if kind == URL:
        return _parse_url(raw)
    if kind == CONNINFO:
        return raw if conninfo_to_dict(raw) else None
    if kind == HOURS:
        m = _HOURS_RE.fullmatch(raw)
        if m is None:
            return None
        h1, m1, h2, m2 = (int(part) for part in m.groups())
        return (time(h1, m1), time(h2, m2))
    if kind == COUNTRIES:
        return frozenset(raw.split(",")) if _COUNTRIES_RE.fullmatch(raw) else None
    raise AssertionError(f"unknown setting type {kind}")


def _parse_url(raw: str) -> str | None:
    """A project address: scheme and host, with no path, query or user."""
    if any(c.isspace() or not c.isprintable() for c in raw) or "?" in raw or "#" in raw:
        return None
    parts = urlsplit(raw)  # ValueError on a malformed host
    _ = parts.port  # ValueError on a malformed port
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
        or parts.path not in ("", "/")
    ):
        return None
    return raw.rstrip("/")


def _default_warn(code: str, **fields: str) -> None:
    from app.core.log import log_event

    log_event(code, "warning", **fields)


def load_settings(env: Mapping[str, str], warn: Callable[..., None] = _default_warn) -> Settings:
    """Validate every setting and return them, or raise ConfigError listing every problem."""
    problems: list[Problem] = []
    values: dict[str, object] = {}

    for name in sorted(k for k in env if k.startswith("P_") and k not in ALL_SETTINGS):
        warn("config_unknown_setting", setting=name)

    for name, (_, kind) in ALL_SETTINGS.items():
        raw = env.get(name)
        if raw is None or raw == "":
            problems.append(Problem(name, "missing", f"required; expected {_TYPE_RULES[kind]}"))
            continue
        parsed = _parse(name, kind, raw)
        if parsed is None:
            problems.append(Problem(name, "unparseable", f"expected {_rule(name, kind)}"))
            continue
        bound = _RANGES.get(name)
        if bound is not None and not bound[0](parsed):
            problems.append(Problem(name, "out_of_range", bound[1]))
            continue
        values[name] = parsed

    problems.extend(_relations(values))
    if problems:
        raise ConfigError(problems)
    return Settings.model_validate(
        {field: values[name] for name, (field, _) in ALL_SETTINGS.items()}
    )


def _relations(v: Mapping[str, object]) -> list[Problem]:
    """SR-24 section 1 relations, checked only when every input is valid."""
    out: list[Problem] = []

    def check(setting: str, inputs: tuple[str, ...], ok: Callable[[], bool], rule: str) -> None:
        if all(i in v for i in inputs) and not ok():
            out.append(Problem(setting, "relation", rule))

    def i(name: str) -> int:
        value = v[name]
        if not isinstance(value, int):
            raise TypeError(name)
        return value

    def d(name: str) -> timedelta:
        value = v[name]
        if not isinstance(value, timedelta):
            raise TypeError(name)
        return value

    check(
        "P_SAFETY_PENDING_WAIT_MS",
        ("P_SAFETY_PENDING_WAIT_MS", "P_ADMISSION_BUDGET_S"),
        lambda: i("P_SAFETY_PENDING_WAIT_MS") <= i("P_ADMISSION_BUDGET_S") * 1000,
        "no more than P_ADMISSION_BUDGET_S x 1000 (SR-22)",
    )
    check(
        "P_SAFETY_QUEUE_ALERT_AGE",
        ("P_SAFETY_QUEUE_ALERT_AGE", "P_SAFETY_QUEUE_MAX_AGE"),
        lambda: d("P_SAFETY_QUEUE_ALERT_AGE") < d("P_SAFETY_QUEUE_MAX_AGE"),
        "less than P_SAFETY_QUEUE_MAX_AGE",
    )
    # DECISION_PENDING: D48
    check(
        "P_SAFETY_QUEUE_MAX_AGE",
        ("P_SAFETY_QUEUE_MAX_AGE", "P_DELETION_PERIOD"),
        lambda: d("P_SAFETY_QUEUE_MAX_AGE") <= d("P_DELETION_PERIOD"),
        "no longer than P_DELETION_PERIOD (D48)",
    )
    # DECISION_PENDING: D32
    check(
        "P_DELETION_RECORD_RETENTION",
        ("P_DELETION_RECORD_RETENTION", "P_SAFETY_QUEUE_MAX_AGE"),
        lambda: d("P_DELETION_RECORD_RETENTION") >= d("P_SAFETY_QUEUE_MAX_AGE"),
        "at least P_SAFETY_QUEUE_MAX_AGE (D32)",
    )
    check(
        "P_PROCESSING_LEASE_S",
        ("P_PROCESSING_LEASE_S", "P_REPLY_DEADLINE_S", "P_COMMIT_BUDGET_S"),
        lambda: i("P_PROCESSING_LEASE_S") >= i("P_REPLY_DEADLINE_S") + i("P_COMMIT_BUDGET_S") + 1,
        "at least P_REPLY_DEADLINE_S + P_COMMIT_BUDGET_S + 1 (SR-17 section 3)",
    )
    # SR-24 also adds the measured queue flush (IR-06) to this bound before
    # launch; that measurement does not exist yet (proposal P1).
    check(
        "P_DRAIN_TIMEOUT_S",
        ("P_DRAIN_TIMEOUT_S", "P_PROCESSING_LEASE_S"),
        lambda: i("P_DRAIN_TIMEOUT_S") >= i("P_PROCESSING_LEASE_S"),
        "at least P_PROCESSING_LEASE_S",
    )
    return out
