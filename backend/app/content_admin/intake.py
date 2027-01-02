"""Pure preflight over exact supplied documents. No I/O or implicit selection."""

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from uuid import UUID, uuid5

from app.content_admin import assets, cards, workbook
from app.content_admin.common import Obj
from app.content_admin.pack_shape import errors
from app.content_admin.wire import canonical, decode, fingerprint
from app.errors import ApiError

NAMESPACE = UUID("1326d601-bef0-44fc-b756-ac3898625441")
HOLD = re.compile(r"(?i)\bh\s*o\s*l\s*d\b")
DEPENDENCY_HOLD = re.compile(HOLD.pattern + r"\s*:")
UNSAFE = re.compile(
    r"(?i)\+?\d[\d ()-]{6,}\d|\b(?:911|999|112|988|111|000|helpline|hotline|"
    r"childline|samaritans|emergency services|police|social services|"
    r"child protective services|crisis line)\b"
)
TABS = ("Cards", "Claims", "Conditions", "Sources", "Event types")
TYPES = {"Yes/No": "boolean", "Code": "code", "Number": "number", "List": "list"}
REGISTER = (
    "Source,Flag,Cards using it,Which cards,Where it is,Title,Link,Licence note,"
    "Decision,Decided by,Decision date,Your notes"
).split(",")


def uid(*parts: object) -> str:
    return str(uuid5(NAMESPACE, fingerprint(parts).hex()))


def normal(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    table = str.maketrans(
        {
            chr(n): char
            for char, numbers in (
                ("'", [8216, 8217, 700, 8242]),
                ('"', [8220, 8221, 8222, 8223, 8243]),
                ("-", [8211, 8212, 8722]),
            )
            for n in numbers
        }
    )
    return " ".join(text.translate(table).split())


@dataclass
class Plan:
    selected: dict[str, Obj]
    digest: bytes
    issues: list[Obj] = field(default_factory=list)
    omitted: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    unchanged: set[str] = field(default_factory=set)
    items: list[Obj] = field(default_factory=list)
    dependencies: dict[str, dict[str, Obj]] = field(default_factory=dict)
    questions: dict[str, Obj] = field(default_factory=dict)
    question_versions: dict[str, int] = field(default_factory=dict)
    graph: dict[str, str] = field(default_factory=dict)
    paths: dict[tuple[str, str], str] = field(default_factory=dict)
    refs: dict[str, set[str]] = field(default_factory=dict)
    held: set[str] = field(default_factory=set)
    conflict: bool = False

    def problem(
        self,
        code: str,
        path: str,
        keys: set[str] | None = None,
        *,
        row: int | None = None,
        information: bool = False,
    ) -> None:
        affected = keys if keys is not None else set(self.selected)
        if not information:
            self.failed.update(affected)
        issue: Obj = dict(
            code=code, pointer=path, severity="information" if information else "blocking"
        )
        if affected:
            issue["affected_cards"] = sorted(affected)
        if row:
            issue["row"] = row
        self.issues.append(issue)

    def dependency(self, kind: str, doc: Obj, key: str) -> None:
        target = self.dependencies.setdefault(kind, {})
        if target.setdefault(doc["id"], doc) != doc:
            self.problem("dependency_conflict", "/dependencies", {key})
        self.refs.setdefault(doc["id"], set()).add(key)

    @property
    def report(self) -> Obj:
        out: Obj = dict(
            fingerprint=self.digest.hex(),
            ready=[],
            held=[],
            blocked=[],
            omitted=[],
            unchanged=[],
            issues=self.issues,
        )
        for key, selected in self.selected.items():
            state = (
                "omitted"
                if key in self.omitted
                else "blocked"
                if key in self.failed
                else "unchanged"
                if key in self.unchanged
                else "held"
                if key in self.held
                else "ready"
            )
            out[state].append(selected)
        return out


def parse_document(raw: str) -> Obj:
    value = decode(raw)
    if not isinstance(value, dict) or contains_null(value):
        raise ValueError("invalid_document")
    return value


def contains_null(value: object) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, list):
        return any(contains_null(x) for x in value)
    if isinstance(value, dict):
        return any(contains_null(k) or contains_null(v) for k, v in value.items())
    return False


def read_register(raw: str) -> dict[str, Obj]:
    reader = csv.DictReader(io.StringIO(raw.removeprefix("\ufeff"), newline=""), strict=True)
    if reader.fieldnames != REGISTER:
        raise ValueError("invalid_header")
    rows = {}
    for row in reader:
        key = row["Source"]
        if not key or key in rows or None in row or None in row.values() or not row["Flag"].strip():
            raise ValueError("ambiguous_register")
        rows[key] = dict(row)
    return rows


def prepare(file: Obj) -> Plan:
    if next(errors("DraftFile", file), None) is not None or contains_null(file):
        raise ApiError("invalid_input")
    deps = file["dependencies"]
    plan = Plan({s["card_id"]: s for s in file["selection"]}, fingerprint(file))
    if len(plan.selected) != len(file["selection"]):
        raise ApiError("invalid_input")
    docs: dict[str, dict[str, Obj]] = {}
    original: dict[str, dict[str, Obj]] = {}
    faults: list[tuple[str, str, str]] = []
    for group in ("cards", "situations", "sources", "captures", "codebook", "rights_register"):
        docs[group] = {}
        original[group] = {}
        entries = [deps[group]] if group == "rights_register" else deps[group]
        for n, doc in enumerate(entries):
            key = doc["key"]
            path = f"/dependencies/{group}" + ("" if group == "rights_register" else f"/{n}")
            if key in docs[group] or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", key):
                plan.problem("duplicate_or_invalid_key", path + "/key")
                continue
            plan.paths[group, key] = path + "/body"
            docs[group][key] = doc
            raw = doc["body"]
            if sha256(raw.encode()).hexdigest() != doc["fingerprint"]:
                faults.append((key, "fingerprint_mismatch", path + "/fingerprint"))
            if group in ("captures", "rights_register"):
                continue
            try:
                value = parse_document(raw)
                if group != "codebook":
                    name = group[:-1]
                    if name == "situation" and "situations" in value:
                        if (
                            value.get("schema_version") != "0.1"
                            or not isinstance(value["situations"], list)
                            or len(value["situations"]) != 1
                        ):
                            raise ValueError
                        plan.paths[group, key] += "/situations/0"
                        value = value["situations"][0]
                    invalid = list(errors(name, value))
                    if invalid:
                        for pointer in invalid:
                            faults.append((key, "invalid_original", path + "/body" + pointer))
                        continue
                    actual = value["card"]["card_id"] if name == "card" else value[name + "_id"]
                    if actual != key or key.endswith("-000"):
                        raise ValueError
                original[group][key] = value
            except (ValueError, RecursionError):
                faults.append((key, "invalid_original", path + "/body"))
    try:
        register = read_register(deps["rights_register"]["body"])
    except (ValueError, csv.Error):
        register = {}
        plan.problem("invalid_rights_register", "/dependencies/rights_register/body")
    try:
        book = parse_document(file["workbook_rows"])["tabs"]
        if not isinstance(book, dict) or set(book) != set(TABS):
            raise ValueError
    except (ValueError, KeyError, RecursionError):
        book = {}
        plan.problem("invalid_workbook", "/workbook_rows")
    expected: dict[str, list[Obj]] = {t: [] for t in TABS}
    by_ref: dict[str, set[str]] = {}

    def link(k: str, card: str) -> None:
        by_ref.setdefault(k, set()).add(card)

    inventory: dict[str, Obj] = {}
    bindings: dict[tuple[str, int], Obj] = {}
    for group in ("inventory", "bindings"):
        for n, row in enumerate(deps[group]):
            key = row["source"]["card_id"]
            if plan.selected.get(key) != row["source"]:
                plan.problem(
                    "inventory_mismatch",
                    f"/dependencies/{group}/{n}/source",
                    {key} if key in plan.selected else None,
                )
            elif group == "inventory":
                plan.paths[group, key] = f"/dependencies/inventory/{n}"
                if key in inventory:
                    plan.problem("duplicate", f"/dependencies/inventory/{n}", {key})
                inventory[key] = row
            else:
                pair = key, row["condition_number"]
                if pair in bindings:
                    plan.problem("ambiguous_binding", f"/dependencies/bindings/{n}", {key})
                bindings[pair] = row
    events: dict[str, Obj] = {}
    facets: set[str] = set()
    for doc in original["codebook"].values():
        try:
            if not ({"events", "facets"} & doc.keys()):
                raise ValueError
            for facet in doc.get("facets", []):
                fid = facet["facet_id"]
                if fid in facets or not re.fullmatch("F[0-9]{2}", fid):
                    raise ValueError
                facets.add(fid)
            for event in doc.get("events", []):
                eid = event["event_id"]
                if eid in events or not re.fullmatch("EVT-[0-9]{3}", eid):
                    raise ValueError
                workbook.event_row(event)
                if not event["event_type"] or not event["definition"]:
                    raise ValueError
                events[eid] = event
        except (TypeError, ValueError, KeyError, AttributeError):
            plan.problem("invalid_codebook", "/dependencies/codebook")
    if not facets or not events:
        plan.problem("missing_codebook", "/dependencies/codebook")
    situations = original["situations"]
    sources = original["sources"]
    direct: set[str] = set()
    needed: set[str] = set()
    used_situations: set[str] = set()
    used_events: set[str] = set()
    source_ids: dict[str, str] = {}
    captures: dict[str, str] = {}
    for key, sel in plan.selected.items():
        link(key, key)
        data = original["cards"].get(key)
        if not data:
            plan.omitted.add(key)
            plan.problem("omitted", "/dependencies/cards", {key})
            continue
        c = data["card"]
        if (
            c["version"] != sel["version"]
            or docs["cards"][key]["fingerprint"] != sel["fingerprint"]
        ):
            plan.problem("fingerprint_mismatch", "/selection", {key})
        sit = c["situation_id"]
        if sit:
            link(sit, key)
            used_situations.add(sit)
        for cl in data["claims"]:
            if cl["source_id"]:
                direct.add(cl["source_id"])
                link(cl["source_id"], key)
        for ev in situations.get(sit, {}).get("evidence", []):
            link(ev["source_id"], key)
            needed.add(ev["source_id"])
        for event_id in c["event_types"]:
            used_events.add(event_id)
            link(event_id, key)
        try:
            for tab, rows in workbook.card_rows(data).items():
                expected[tab].extend(rows)
        except TypeError:
            plan.problem("invalid_operand", "/dependencies/cards", {key})
    needed.update(direct)
    for key, code, path in faults:
        plan.problem(code, path, by_ref.get(key))
    for group, allowed in (
        ("cards", set(plan.selected)),
        ("situations", used_situations),
        ("sources", needed),
        ("captures", needed),
    ):
        if set(docs[group]) - allowed:
            plan.problem("undeclared_record", f"/dependencies/{group}")
    if set(register) - needed:
        plan.problem("undeclared_record", "/dependencies/rights_register")
    for group, keys in (("situations", used_situations), ("sources", needed)):
        for key in sorted(keys):
            record = original[group].get(key)
            if record and DEPENDENCY_HOLD.search(record["notes"] or ""):
                plan.problem("dependency_hold", plan.paths[group, key] + "/notes", by_ref[key])
    for sid in sorted(needed):
        users = by_ref[sid]
        source = sources.get(sid)
        capture = docs["captures"].get(sid)
        right = register.get(sid)
        if source and sid in direct:
            expected["Sources"].append(workbook.source_row(source))
        if not source or not capture or not right:
            plan.problem("missing_source_capture_or_rights", "/dependencies/sources", users)
            continue
        if source["snapshot_file"] != sid + ".txt" or right["Link"] != source["url"]:
            plan.problem("source_mismatch", "/dependencies/rights_register", users)
        lines = capture["body"].splitlines()
        try:
            if (
                len(lines) < 4
                or lines[0] != "URL: " + source["url"]
                or not re.fullmatch("Captured: [0-9]{4}-[0-9]{2}-[0-9]{2}", lines[1])
                or not re.fullmatch("Method: .+", lines[2])
            ):
                raise ValueError
            date.fromisoformat(lines[1][10:])
            date.fromisoformat(source["accessed_on"])
        except ValueError:
            plan.problem("capture_header", plan.paths["captures", sid], users)
        captures[sid] = normal("\n".join(lines[4:] if lines[3:4] == ["---"] else lines[3:]))
        if len(captures[sid]) < 500:
            plan.problem("capture_too_short", plan.paths["captures", sid], users)
        digest = docs["sources"][sid]["fingerprint"]
        src = source_ids[sid] = uid("source", sid, digest)
        for key in users:
            plan.dependency(
                "source",
                dict(
                    id=src,
                    external_key=sid,
                    fingerprint=digest,
                    capture_hash=capture["fingerprint"],
                    metadata=source,
                ),
                key,
            )
            plan.dependency(
                "rights",
                dict(
                    id=uid("rights", src, right),
                    source_id=src,
                    fingerprint=fingerprint(right).hex(),
                    reason="Imported rights pending operator review",
                    decision=dict(flag=right["Flag"], decision="restricted", register=right),
                ),
                key,
            )
    for eid in sorted(used_events):
        if eid not in events:
            plan.problem("unknown_event", "/dependencies/codebook", by_ref[eid])
        else:
            expected["Event types"].append(workbook.event_row(events[eid]))
    reconcile(plan, book, expected, by_ref)
    for key, data in original["cards"].items():
        if key not in plan.selected:
            continue
        card_plan(
            plan,
            key,
            data,
            inventory.get(key),
            bindings,
            situations,
            facets,
            source_ids,
            register,
            captures,
            docs,
        )
    for key, number in bindings:
        if not any(
            c["condition_no"] == number
            for c in original["cards"].get(key, {}).get("conditions", [])
        ):
            plan.problem("unused_binding", "/dependencies/bindings", {key})
    return plan


def reconcile(
    plan: Plan, book: Obj, expected: dict[str, list[Obj]], refs: dict[str, set[str]]
) -> None:
    for tab, rows in expected.items():
        path = "/workbook_rows/tabs/" + tab
        if not isinstance(book.get(tab), list):
            plan.problem("missing_tab", path)
            continue
        remaining = {workbook.identity(tab, row): row for row in rows}
        for n, row in enumerate(book[tab]):
            if not isinstance(row, dict) or not isinstance(row.get("A"), str):
                plan.problem("invalid_row", path, row=n + 1)
                continue
            wanted = remaining.pop(workbook.identity(tab, row), None)
            if wanted is None:
                plan.problem("duplicate_or_undeclared_row", path, refs.get(row["A"]), row=n + 1)
            elif canonical(wanted) != canonical(row):
                for col in wanted:
                    if col not in row or canonical(wanted[col]) != canonical(row[col]):
                        plan.problem(
                            "workbook_mismatch", f"{path}/{n}/{col}", refs.get(row["A"]), row=n + 1
                        )
                if row.keys() - wanted.keys():
                    plan.problem("extra_column", path, refs.get(row["A"]), row=n + 1)
        for row in remaining.values():
            if tab == "Cards":
                plan.omitted.add(row["A"])
            plan.problem("omitted", path, refs.get(row["A"]))


def card_plan(
    plan: Plan,
    key: str,
    data: Obj,
    inventory: Obj | None,
    bindings: dict[tuple[str, int], Obj],
    situations: dict[str, Obj],
    facets: set[str],
    source_ids: dict[str, str],
    register: dict[str, Obj],
    captures: dict[str, str],
    docs: dict[str, dict[str, Obj]],
) -> None:
    c = data["card"]

    def fail(code: str, field: str) -> None:
        path = plan.paths["cards", key]
        if field.startswith("situation/"):
            path = plan.paths["situations", c["situation_id"]]
            field = field.removeprefix("situation/")
        plan.problem(code, path + "/" + field.lstrip("/"), {key})

    if not inventory:
        plan.problem("inventory_mismatch", "/dependencies/inventory", {key})
        return
    inventory_path = plan.paths["inventory", key]
    # The handoff must identify at least one accountable human, even for AI drafts.
    if not inventory["editors"]:
        plan.problem("missing_editors", inventory_path + "/editors", {key})
    held = inventory["status"] == "held"
    issues = inventory["issues"]
    markers = []
    for path, record in [
        ("/card/notes", c),
        *((f"/claims/{i}/notes", x) for i, x in enumerate(data["claims"])),
        *((f"/conditions/{i}/notes", x) for i, x in enumerate(data["conditions"])),
    ]:
        if HOLD.search(record["notes"] or ""):
            markers.append(path)
    if (
        held != bool(issues)
        or set(markers) != {x["note_pointer"] for x in issues}
        or len({x["reference"] for x in issues}) != len(issues)
        or len(set(inventory["editors"])) != len(inventory["editors"])
    ):
        plan.problem("inventory_mismatch", inventory_path, {key})
    if held:
        plan.held.add(key)
        plan.problem("held_import", inventory_path, {key}, information=True)
    sid = c["situation_id"]
    situation = situations.get(sid)
    if not situation:
        fail("missing_situation", "card/situation_id")
        return
    lo, hi = workbook.BANDS[c["age_band"]]
    if (
        not lo <= c["age_min_months"] <= c["age_max_months"] <= hi
        or situation["age_band"] != c["age_band"]
    ):
        fail("age_band", "card/age_band")
    if (set(c["facets"]) | set(situation["facets"])) - facets:
        fail("unknown_facet", "card/facets")
    if (situation["risk"] == "safety_adjacent" or c["content_class"] == 5) and any(
        name.strip().casefold().startswith("ai:") for name in c["drafted_by"]
    ):
        fail("clinical_draft_required", "card/drafted_by")
    if c["content_class"] == 3 and not (c["class3_disclosure"] or "").strip():
        fail("missing_disclosure", "card/class3_disclosure")
    if not set(c["exclusions"]) <= {x["fact"] for x in data["conditions"]}:
        fail("unmapped_exclusion", "card/exclusions")
    if c["replaces_card_id"]:
        fail("unmapped_replacement", "card/replaces_card_id")
    for text in [c["situation"], c["class3_disclosure"] or "", *c["parent_wording_examples"]]:
        if UNSAFE.search(text):
            fail("contact_in_text", "card")
    links = []
    selected_sources = set()

    def check_evidence(x: Obj, path: str) -> Obj:
        source = x["source_id"]
        passage = x["passage"]
        selected_sources.add(source)
        if (
            not passage
            or not x["location"]
            or not x["location"].strip()
            or sum(ch.isalnum() for ch in normal(passage)) < 2
            or ("..." in normal(passage) or normal(passage) not in captures.get(source, ""))
        ):
            fail("unverified_passage", path + "/passage")
        return dict(
            source_version_id=source_ids.get(source), passage=passage, location=x["location"]
        )

    for n, ev in enumerate(situation["evidence"]):
        links.append(check_evidence(ev, f"situation/evidence/{n}"))
    claims = []
    for n, x in enumerate(data["claims"]):
        kind = x["type"].lower()
        if kind in ("action", "exclusion", "caution") and not x["locked"]:
            fail("lock_required", f"claims/{n}/locked")
        if x["variant"] != "General":
            fail("variant_binding_required", f"claims/{n}/variant")
        if UNSAFE.search(x["text"]):
            fail("contact_in_text", f"claims/{n}/text")
        claim: Obj = dict(
            number=x["claim_no"],
            kind=kind,
            variant="general",
            locked=x["locked"],
            wording=x["text"],
            uses_disclosure=not x["source_id"],
        )
        if x["source_id"]:
            claim["evidence"] = check_evidence(x, f"claims/{n}")
        elif c["content_class"] != 3 or x["passage"] is not None or x["location"] is not None:
            fail("missing_evidence", f"claims/{n}/source_id")
        if x["notes"] is not None:
            claim["notes"] = x["notes"]
        claims.append(claim)
    if not any(x["kind"] == "action" and x["locked"] for x in claims):
        fail("general_action_required", "claims")
    mapped = []
    conditions = []
    facts: dict[str, tuple[str, str]] = {}
    for i, cond in enumerate(data["conditions"]):
        num = cond["condition_no"]
        binding = bindings.get((key, num))
        if not binding:
            fail("question_link", f"conditions/{i}")
            continue
        mapped.append(binding)
        try:
            condition = bind_question(plan, key, cond, binding)
            pair = condition["fact_version_id"], condition["question_version_id"]
            if facts.setdefault(cond["fact"], pair) != pair:
                fail("invalid_binding", f"conditions/{i}/fact")
            if (cond["fact"] in c["exclusions"]) != condition["exclusion"]:
                fail("exclusion_pair_required", f"conditions/{i}")
            conditions.append(condition)
        except (ValueError, ApiError):
            fail("invalid_binding", f"conditions/{i}")
    if not selected_sources <= source_ids.keys():
        return
    # One immutable context per selected original. Keep private handoff data
    # out of runtime_fields, separate from review and serving decisions.
    provenance = dict(
        original=plan.selected[key],
        inventory=inventory,
        bindings=mapped,
        drafted_by=c["drafted_by"],
        situation_digest=docs["situations"][sid]["fingerprint"],
        codebook={k: v["fingerprint"] for k, v in docs["codebook"].items()},
        sources={
            s: [source_ids[s], docs["captures"][s]["fingerprint"], fingerprint(register[s]).hex()]
            for s in sorted(selected_sources)
        },
    )
    graph = plan.graph[key] = fingerprint(provenance).hex()
    situation_id = uid("situation", sid, graph)
    plan.dependency(
        "situation",
        dict(
            id=situation_id,
            external_key=sid,
            fingerprint=graph,
            fields=dict(situation, description=situation["situation"], handoff=provenance),
        ),
        key,
    )
    for i, link in enumerate(links):
        src = link["source_version_id"]
        plan.dependency(
            "situation_evidence",
            dict(
                id=uid("link", situation_id, i),
                source_id=src,
                rights_id=uid("rights", src, register[situation["evidence"][i]["source_id"]]),
                situation=situation_id,
                passage=link["passage"],
                location=link["location"],
            ),
            key,
        )
    fields: Obj = dict(
        title=c["situation"],
        content_class=c["content_class"],
        situation_version_id=situation_id,
        age_min_months=c["age_min_months"],
        age_max_months=c["age_max_months"],
        events=c["event_types"],
        facets=c["facets"],
        contexts=c["contexts"],
        exclusions=c["exclusions"],
        red_flags=c["red_flags"],
        techniques=c["bct_codes"],
        examples=c["parent_wording_examples"],
        licence=c["licence"],
        claims=claims,
        conditions=conditions,
        variants=[dict(variant="general", conditions=[])],
        adaptations=[],
        incompatible_cards=[],
    )
    for prop, external in (
        ("notes", "notes"),
        ("disclosure", "class3_disclosure"),
        ("programme", "programme_component"),
    ):
        if c[external] is not None:
            fields[prop] = c[external]
    try:
        cards.validate_fields(fields)
    except ApiError as exc:
        for issue in exc.body.get("issues", [dict(code="invalid_input", pointer="/fields")]):
            fail(issue["code"], issue["pointer"].removeprefix("/fields/"))
    plan.items.append(
        dict(
            external_key=key,
            version=c["version"],
            fingerprint=plan.selected[key]["fingerprint"],
            status=inventory["status"],
            issues=issues,
            editors=inventory["editors"],
            fields=fields,
        )
    )


def bind_question(plan: Plan, key: str, c: Obj, b: Obj) -> Obj:
    kind = b["value_type"]
    name = b["question_key"]
    fact = b["fact_key"]
    v = b["version"]
    fact_id = uid("fact", fact, v)
    question_id = uid("question", name, v)
    if c["fact"] != fact or (c["question"] and c["question"] != b["wording"]):
        raise ValueError
    if c["kind"] == "Safety-critical" and (not c["question"] or not c["answer_options"]):
        raise ValueError
    if c["answer_options"] and canonical(c["answer_options"]) != canonical(
        [dict(label=x["label"], value=x["value"]) for x in b["options"]]
    ):
        raise ValueError
    op, value = c["operator"], c["value"]
    if op == "exists":
        if value is not None or c["value_type"] is not None:
            raise ValueError
    elif TYPES.get(c["value_type"]) != kind or not (
        (kind == "number" and op in ("eq", "lte", "gte") and type(value) in (int, float))
        or (kind == "boolean" and op == "eq" and type(value) is bool)
        or (kind == "code" and op == "eq" and isinstance(value, str) and value.strip())
        or (
            kind == "list"
            and op == "in"
            and isinstance(value, list)
            and len(value) >= 2
            and all(isinstance(x, str) and x.strip() for x in value)
        )
    ):
        raise ValueError
    definition = dict(
        fact_version_id=fact_id, key=fact, definition=b["definition"], value_type=kind
    )
    fields = dict(
        key=name, category="clinical", fact=definition, wording=b["wording"], options=b["options"]
    )
    assets.validate(fields)
    answers = [o["value"] for o in b["options"] if o["value"] != "unknown"]
    if op == "eq" and value not in answers:
        raise ValueError
    if op == "in" and (len(set(value)) != len(value) or not set(value) <= set(answers)):
        raise ValueError
    if (op == "gte" and max(answers) < value) or (op == "lte" and min(answers) > value):
        raise ValueError
    if any(
        isinstance(o["value"], str)
        and o["value"] != "unknown"
        and o["value"].strip().casefold() in ("unknown", "not_sure", "declined")
        for o in b["options"]
    ):
        raise ValueError
    if (
        plan.questions.setdefault(name, fields) != fields
        or plan.question_versions.setdefault(name, v) != v
    ):
        plan.problem(
            "ambiguous_binding", "/dependencies/bindings", plan.refs.get(name, set()) | {key}
        )
    plan.refs.setdefault(name, set()).add(key)
    plan.dependency(
        "fact",
        dict(
            id=fact_id,
            fact=uid("fact", fact),
            key=fact,
            definition=b["definition"],
            value_type=kind,
            version=v,
        ),
        key,
    )
    item: Obj = dict(
        number=c["condition_no"],
        kind=c["kind"].lower().replace("-", "_"),
        fact_version_id=fact_id,
        question_version_id=question_id,
        operator=op,
        value=value,
        plain_words=c["plain_words"],
        exclusion="caution_claim" in b,
    )
    if "caution_claim" in b:
        item["caution_claim"] = b["caution_claim"]
    if c["notes"] is not None:
        item["notes"] = c["notes"]
    return item
