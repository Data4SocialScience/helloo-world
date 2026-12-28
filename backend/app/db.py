"""The API's database connections: one new connection for each request.

A connection holds one family scope at a time, so it is never shared between
requests. There is no pool yet (no pool package is approved). The login is the
service's own NOINHERIT identity; it reaches family data only through
`app.records.family_transaction`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict

# libpq's own connect_timeout is unlimited unless the conninfo sets one.
CONNECT_TIMEOUT_S = 5


class Database:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def __repr__(self) -> str:  # never the conninfo: it may hold a password
        return "Database()"

    @contextmanager
    def connect(self) -> Iterator[psycopg.Connection[Any]]:
        extra: dict[str, Any] = {}
        if "connect_timeout" not in conninfo_to_dict(self._conninfo):
            extra["connect_timeout"] = CONNECT_TIMEOUT_S
        # prepare_threshold=None: works behind a transaction-mode pooler.
        with psycopg.connect(
            self._conninfo, autocommit=True, prepare_threshold=None, **extra
        ) as conn:
            yield conn
