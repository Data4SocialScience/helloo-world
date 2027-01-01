"""Everything the API needs, built from the validated settings. Building it
connects to nothing, so start-up depends on no other service."""

from __future__ import annotations

import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from app.auth import Fetch, TokenVerifier, fetch_json
from app.consent import ContentRefused, Wording, bundle_problems, bundled_wording
from app.core.config import Settings
from app.db import Database

if TYPE_CHECKING:
    from app.talk.route import Wiring


class Connector(Protocol):
    def connect(self) -> AbstractContextManager[Any]: ...


@dataclass(frozen=True)
class Services:
    settings: Settings
    verifier: TokenVerifier
    database: Connector
    wording: Wording
    staff_database: Connector | None = None
    # Talk's parts. Only a test build can make them all today, so a deployment
    # has none and has no Talk routes.
    talk: Wiring | None = None

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        fetch_keys: Fetch | None = None,
        database: Connector | None = None,
        staff_database: Connector | None = None,
        wording: Wording | None = None,
        talk: Wiring | None = None,
    ) -> Services:
        """Each keyword replaces one production part; None keeps it. The
        bundled wording is refused unless it may be served (SR-18)."""
        if wording is None:
            problems = bundle_problems(allow_placeholders=settings.allow_placeholders)
            if problems:
                raise ContentRefused(problems)
        return cls(
            settings=settings,
            verifier=TokenVerifier(
                settings.supabase_url, fetch=fetch_keys or fetch_json, clock=time.monotonic
            ),
            database=database if database is not None else Database(settings.app_database_url),
            staff_database=staff_database,
            wording=wording if wording is not None else bundled_wording(),
            talk=talk,
        )
