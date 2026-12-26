"""T3 PR 2 settings fail closed (AGENTS.md section 3 and section 8 item 5; SR-24).

The settings T3 adds, listed here rather than imported, so the test cannot
agree with a wrong implementation by construction:
- SUPABASE_URL: the Supabase project address, from which the API derives the
  token issuer and the key set address (backend/db/SUPABASE.md step 8). https,
  or http on a loopback address for test builds (testhooks/signin.py);
- APP_DATABASE_URL: the API's own database login (a libpq conninfo);
- P_ALIAS_MAX_CHARS: the nickname limit returned in Session.limits (40 for building);
- P_RETENTION_RAW_TEXT: the raw-text keeping period in the storage wording
  (DECISION_PENDING: D06);
- P_DEFAULT_PROMPT_HOURS: HH:MM-HH:MM, the settings default (decision H);
- ALLOW_PLACEHOLDERS: true or false, whether placeholder or unapproved
  content may be served (AGENTS.md section 3 rule 8; SR-18; review M2).

Each must be set; a missing, unparseable or out-of-range value is a
ConfigError naming the setting and its rule, never the value. In process,
through `load_settings`; no database or network.
"""

from __future__ import annotations

import pytest

from tests.t3_support import CANARY, t3_env

T3_SETTINGS = [
    "SUPABASE_URL",
    "APP_DATABASE_URL",
    "P_ALIAS_MAX_CHARS",
    "P_RETENTION_RAW_TEXT",
    "P_DEFAULT_PROMPT_HOURS",
    "ALLOW_PLACEHOLDERS",
]


def _problems(env: dict[str, str]) -> list[tuple[str, str, str]]:
    from app.core.config import ConfigError, load_settings

    try:
        load_settings(env, warn=lambda *args, **fields: None)
    except ConfigError as error:
        return [(p.setting, p.kind, p.rule) for p in error.problems]
    return []


def test_T3_test_configuration_is_complete() -> None:
    from app.core.config import ALL_SETTINGS

    assert set(T3_SETTINGS) <= set(ALL_SETTINGS)
    assert _problems(t3_env()) == []


def test_T3_unknown_setting_warning_not_raised_for_T3_settings() -> None:
    """The P_ settings T3 adds are known: no `config_unknown_setting` for them."""
    from app.core.config import load_settings

    warned: list[str] = []
    load_settings(t3_env(), warn=lambda code, **fields: warned.append(str(fields.get("setting"))))
    assert not set(warned) & set(T3_SETTINGS), warned


@pytest.mark.parametrize("setting", T3_SETTINGS)
@pytest.mark.parametrize("value", [None, ""], ids=["absent", "empty"])
def test_T3_missing_setting_stops_the_start(setting: str, value: str | None) -> None:
    env = t3_env()
    if value is None:
        env.pop(setting)
    else:
        env[setting] = value
    problems = _problems(env)
    assert [(s, k) for s, k, _ in problems] == [(setting, "missing")], problems
    assert all(rule for _, _, rule in problems)


INVALID: list[tuple[str, str, str]] = [
    ("SUPABASE_URL", "supabase", "unparseable"),
    ("SUPABASE_URL", "ftp://project.example.test", "unparseable"),
    ("SUPABASE_URL", "https://project.example.test/auth/v1", "unparseable"),
    ("SUPABASE_URL", "https://project.example.test?x=1", "unparseable"),
    ("SUPABASE_URL", "https://user:pass@project.example.test", "unparseable"),
    ("SUPABASE_URL", "https://", "unparseable"),
    # Plain http only on loopback, for the test key server.
    ("SUPABASE_URL", "http://project.example.test", "out_of_range"),
    ("SUPABASE_URL", "http://10.0.0.1:55480", "out_of_range"),
    ("APP_DATABASE_URL", "not a conninfo", "unparseable"),
    ("P_ALIAS_MAX_CHARS", "forty", "unparseable"),
    ("P_ALIAS_MAX_CHARS", "0", "out_of_range"),
    ("P_ALIAS_MAX_CHARS", "-1", "out_of_range"),
    ("P_RETENTION_RAW_TEXT", "12 months", "unparseable"),
    # Years and months have no fixed length (proposal P5)
    ("P_RETENTION_RAW_TEXT", "P1Y", "unparseable"),
    ("P_RETENTION_RAW_TEXT", "PT0S", "out_of_range"),
    # Review n1: a period no date can be moved by would fail every request.
    ("P_RETENTION_RAW_TEXT", "P999999999D", "out_of_range"),
    ("P_RETENTION_RAW_TEXT", "P36501D", "out_of_range"),
    ("P_DEFAULT_PROMPT_HOURS", "9-20", "unparseable"),
    ("P_DEFAULT_PROMPT_HOURS", "09:00", "unparseable"),
    ("P_DEFAULT_PROMPT_HOURS", "24:00-25:00", "unparseable"),
    ("P_DEFAULT_PROMPT_HOURS", "20:00-09:00", "out_of_range"),
    ("P_DEFAULT_PROMPT_HOURS", "09:00-09:00", "out_of_range"),
    ("ALLOW_PLACEHOLDERS", "yes", "unparseable"),
    ("ALLOW_PLACEHOLDERS", "True", "unparseable"),
]


@pytest.mark.parametrize("setting, value, kind", INVALID, ids=[f"{s}={v}" for s, v, _ in INVALID])
def test_T3_invalid_setting_stops_the_start(setting: str, value: str, kind: str) -> None:
    problems = _problems(t3_env(**{setting: value}))
    assert [(s, k) for s, k, _ in problems] == [(setting, kind)], problems
    assert all(rule for _, _, rule in problems)


@pytest.mark.parametrize(
    "value",
    [
        "https://abcdefghijklmnop.supabase.co",
        "https://project.example.test",
        "http://127.0.0.1:55480",
        "http://localhost:55480",
        "http://[::1]:55480",
    ],
)
def test_T3_supabase_url_accepted(value: str) -> None:
    assert _problems(t3_env(SUPABASE_URL=value)) == []


def test_T3_setting_values_never_appear_in_problems() -> None:
    """SR-21: a database password or address in a bad value is never repeated."""
    env = t3_env(
        APP_DATABASE_URL=f"host=127.0.0.1 password={CANARY} ===",
        SUPABASE_URL=f"http://{CANARY}.example.test",
    )
    problems = _problems(env)
    assert {s for s, _, _ in problems} == {"APP_DATABASE_URL", "SUPABASE_URL"}
    assert CANARY not in repr(problems)


def test_T3_retention_period_up_to_the_bound_is_accepted() -> None:
    assert _problems(t3_env(P_RETENTION_RAW_TEXT="P36500D")) == []


def test_T3_render_blueprint_lists_every_required_setting() -> None:
    """Review m2 (SR-24): a blueprint deploy asks for every required setting.
    PORT alone is provided by the host. Read as text (no YAML library is a
    dependency): the web service's `- key: NAME` lines, before the worker."""
    import re

    from app.core.config import ALL_SETTINGS
    from tests.support import BACKEND

    text = (BACKEND.parent / "render.yaml").read_text(encoding="utf-8")
    web = text[text.index("type: web") :]
    web = web[: web.index("type: worker")] if "type: worker" in web else web
    listed = set(re.findall(r"^\s*- key: ([A-Z0-9_]+)\s*$", web, re.MULTILINE))
    assert set(ALL_SETTINGS) - {"PORT"} <= listed, sorted(set(ALL_SETTINGS) - {"PORT"} - listed)
