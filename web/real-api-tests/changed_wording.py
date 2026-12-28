"""Copies the API to a folder and changes the words of one thing parents agree
to, as a later version of the app would. For the real-API run only."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

app = Path(sys.argv[1]) / "app"
shutil.copytree("app", app)
wording = app / "consent" / "wording.json"
bundle = json.loads(wording.read_text(encoding="utf-8"))
(entry,) = (one for one in bundle["copy"] if one["assetId"] == "CONSENT_NOT_MEDICAL")
entry["text"] += " (changed for this test)"
entry["contentHash"] = "sha256:" + hashlib.sha256(entry["text"].encode("utf-8")).hexdigest()
wording.write_text(json.dumps(bundle), encoding="utf-8")
