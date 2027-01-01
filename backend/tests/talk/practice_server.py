"""A practice run of Talk on a laptop: the real routes and a real test
database, with an invented card and a scripted model. Test code only; started by
web/browser-tests/practice-real.ts.

    python -m tests.talk.practice_server --database-port 55433 --port 8000 \
        --sign-in http://127.0.0.1:9999

It needs an empty, migrated test database on this computer (database
parvarish_test) and the test sign-in's key server at `--sign-in`.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

import uvicorn
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.api import create_app
from app.content.reads import read_card
from app.core.config import load_settings
from app.services import Services
from testhooks import talk_standins as practice
from tests.support import TEST_ENV, read_env_file
from tests.t2_support import connect
from tests.talk.test_store import scoped
from tests.test_t4_database import bind, provision
from tests.test_t4_fixes import DUE, SEARCH, STAFF, make_card, move, save, transaction

DATABASE_ENV = TEST_ENV.with_name("database.env")
# Each part says what it is, so that nothing on screen can be taken for advice.
CLAIMS = (
    ("explanation", "INVENTED CARD: a reviewed card's common reasons would show here."),
    ("script", "INVENTED CARD: words you could say to your child would show here."),
    ("action", "INVENTED CARD: the one thing to try would show here."),
    ("caution", "INVENTED CARD: what to take care about would show here."),
)


def invented_card() -> tuple[UUID, bytes]:
    """Published through the normal staff steps, as the database tests do."""
    with connect() as db:
        author, _ = provision(db, "author", "publisher", "clinical_reviewer")
        reviewer, _ = provision(db, "clinical_reviewer")
        with transaction(db, STAFF):
            version = make_card(db, author)
            fields = db.execute(
                "SELECT fields FROM content.draft_revision WHERE card_version=%s", (version,)
            ).fetchone()[0]
            fields.update(
                licence="invented",
                examples=["INVENTED example for a practice run."],
                variants=[dict(variant="general", conditions=[])],
                disclosure="INVENTED CARD for a practice run. The AI is invented too.",
                claims=[
                    dict(
                        number=number,
                        kind=kind,
                        variant="general",
                        wording=wording,
                        locked=True,
                        uses_disclosure=True,
                    )
                    for number, (kind, wording) in enumerate(CLAIMS, 1)
                ],
            )
            save(db, version, fields)
            move(db, version, "submit")
            bind(db, reviewer)
            move(db, version, "approve", review_date=DUE)
            bind(db, author)
            move(db, version, "publish", SEARCH)
    with scoped(uuid4()) as tx:
        found = read_card(tx, version)
    if found is None:
        raise RuntimeError("the invented card cannot be read")
    return version, found.reviewed_hash


def app_login(admin: str) -> str:
    """A login made on the spot, with only what the deployed API would have."""
    name = "practice_api_" + secrets.token_hex(4)
    password = secrets.token_urlsafe(24)
    with connect() as db:
        db.execute(
            sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(password)
            )
        )
        db.execute(sql.SQL("GRANT app_runtime TO {}").format(sql.Identifier(name)))
    return make_conninfo(admin, user=name, password=password)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.talk.practice_server")
    parser.add_argument("--database-port", type=int, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--sign-in", required=True)
    args = parser.parse_args(argv)

    admin = read_env_file(DATABASE_ENV)["NON_MIGRATOR_DATABASE_URL"]
    params = conninfo_to_dict(admin) | {"port": str(args.database_port)}
    if params["host"] != "127.0.0.1" or params["dbname"] != "parvarish_test":
        raise SystemExit("only the local test database")
    admin = make_conninfo(**params)
    os.environ["NON_MIGRATOR_DATABASE_URL"] = admin

    with tempfile.TemporaryDirectory() as folder:
        environment = read_env_file(TEST_ENV) | {
            "APP_DATABASE_URL": app_login(admin),
            "SUPABASE_URL": args.sign_in,
            "QUEUE_VOLUME_PATH": folder,
            "BIND_HOST": "127.0.0.1",
            "PORT": str(args.port),
        }
        base = Services.from_settings(load_settings(environment))
        talk = practice.wiring(base, card=invented_card(), queue=Path(folder) / "safety")
        services = Services(base.settings, base.verifier, base.database, base.wording, talk=talk)
        print("practice server ready", flush=True)
        uvicorn.run(
            create_app(services),
            host="127.0.0.1",
            port=args.port,
            log_level="warning",
            access_log=False,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
