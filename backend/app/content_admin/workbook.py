"""Regenerate workbook export cells from the typed pack, without reading files."""

from typing import Any

from app.content_admin.common import Obj
from app.content_admin.wire import canonical

BANDS = {"5-8": (60, 107), "9-11": (108, 143), "12-15": (144, 191)}
LABELS = [
    "",
    "1 Evidence, brief delivery",
    "2 Developmental information",
    "3 Expert practical suggestion",
    "4 Activity, no claim",
    "5 Safety or out of scope",
]


def band(value: str) -> str:
    return value.replace("-", "\u2013")


def text(value: Any) -> Any:
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, list):
        return " | ".join(value)
    return value


def card_rows(data: Obj) -> dict[str, list[Obj]]:
    c = data["card"]
    ref = {"A": c["card_id"], "B": c["version"]}
    row = dict(
        ref,
        D=c["status"],
        E=band(c["age_band"]),
        F=c["situation"],
        G=LABELS[c["content_class"]],
        H=c["age_min_months"],
        I=c["age_max_months"],
        P=c["programme_component"],
        R=None,
        S=None,
        T=None,
        U=c["licence"],
        V=text(c["parent_wording_examples"]),
        W=c["class3_disclosure"],
        X=", ".join(c["drafted_by"]),
        Y=c["replaces_card_id"],
        Z=c["notes"],
    )
    for col, key in zip(
        "JKLMNO", "event_types facets contexts exclusions red_flags bct_codes".split(), strict=True
    ):
        row[col] = ", ".join(c[key]) or None
    claims = [
        dict(
            ref,
            C=x["claim_no"],
            E=x["type"],
            F=x["text"],
            G=x["variant"],
            H="Locked" if x["locked"] else "Adaptable",
            I=x["source_id"],
            J=x["passage"],
            K=x["location"],
            L=x["notes"],
        )
        for x in data["claims"]
    ]
    conditions = []
    for x in data["conditions"]:
        options = " | ".join(
            f"{a['label']} = {text(a['value'])}" for a in (x["answer_options"] or [])
        )
        conditions.append(
            dict(
                ref,
                C=x["condition_no"],
                E=x["kind"],
                F=x["fact"],
                G=x["operator"],
                H=x["value_type"],
                I=text(x["value"]),
                J=x["plain_words"],
                K=x["question"],
                L=options or None,
                M=x["notes"],
            )
        )
    return {"Cards": [row], "Claims": claims, "Conditions": conditions}


def source_row(source: Obj) -> Obj:
    keys = "source_id citation url type population age_range outcomes_measured limitations licence "
    keys += "added_by accessed_on notes"
    return {col: source[key] for col, key in zip("ACDEFGHIJKLM", keys.split(), strict=True)}


def event_row(event: Obj) -> Obj:
    row = dict(
        A=event["event_id"],
        C=event["event_type"],
        D=event["definition"],
        E=", ".join(map(band, event.get("age_bands", []))) or None,
        F=text(event.get("how_parents_say_it", [])) or None,
        J=event.get("context_rules"),
        K=event.get("status"),
        L=event.get("notes"),
    )
    for col, key in zip("GHI", ("coder1_facets", "coder2_facets", "agreed_facets"), strict=True):
        row[col] = ", ".join(event.get(key, [])) or None
    return row


def identity(tab: str, row: Obj) -> bytes:
    cols = {"Cards": "AB", "Claims": "ABC", "Conditions": "ABC"}.get(tab, "A")
    return canonical([row.get(k) for k in cols])
