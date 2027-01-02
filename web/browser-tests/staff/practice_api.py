"""Local F07 rehearsal only. Run from backend, with the isolated T4-D cluster."""
import os
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from psycopg.conninfo import conninfo_to_dict
from app.api import create_app
from tests.t2_support import connect, transaction, STAFF
from tests.test_t4_database import provision
from tests.test_t4_fixes import make_card, move

line = next(s for s in Path("tests/config/database.env").read_text().splitlines()
            if s.startswith("NON_MIGRATOR_DATABASE_URL="))
dsn = line.split("=", 1)[1].replace(":55432/", ":55445/")
params = conninfo_to_dict(dsn)
if (params["host"], params["port"], params["dbname"]) != ("127.0.0.1", "55445", "parvarish_test"):
    raise RuntimeError("Use the isolated staff practice database only")
os.environ["NON_MIGRATOR_DATABASE_URL"] = dsn
with connect() as db:
    author, _ = provision(db, "author", "publisher")
    reviewer, _ = provision(db, "clinical_reviewer")
    with transaction(db, STAFF):
        draft = make_card(db, author, title="[Practice] Blue", synthetic=True)
        review = make_card(db, author, title="[Practice] Amber", synthetic=True)
        move(db, review, "submit")


def verify(token):
    return SimpleNamespace(subject={"practice-author": author, "practice-reviewer": reviewer}[token])


services = SimpleNamespace(
    verifier=SimpleNamespace(verify=verify),
    staff_database=SimpleNamespace(connect=connect),
    settings=SimpleNamespace(commit_budget_s=5, allow_placeholders=True),
)
uvicorn.run(create_app(services), host="127.0.0.1", port=8105, access_log=False)
