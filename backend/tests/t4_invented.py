"""Invented pack. No external documents or service calls."""

from hashlib import sha256

from app.content_admin.wire import canonical

PASSAGE = "Invented fixture passage."
HEAD = (
    "Source,Flag,Cards using it,Which cards,Where it is,Title,Link,"
    "Licence note,Decision,Decided by,Decision date,Your notes"
)


def document(key, content):
    body = content if isinstance(content, str) else canonical(content).decode()
    return dict(key=key, body=body, fingerprint=sha256(body.encode()).hexdigest())


def batch(count=1, *, editor="00000000-0000-4000-8000-000000000001", offset=0):
    from app.content_admin.workbook import card_rows, event_row, source_row

    event = dict(
        event_id="EVT-001",
        event_type="fixture",
        definition="fixture",
        age_bands=["5-8"],
        agreed_facets=["F01"],
    )
    tabs = {
        "Cards": [],
        "Claims": [],
        "Conditions": [],
        "Sources": [],
        "Event types": [event_row(event)],
    }
    register = [HEAD]
    deps = dict(
        cards=[],
        sources=[],
        situations=[],
        captures=[],
        inventory=[],
        bindings=[],
        codebook=[
            document("events", dict(events=[event])),
            document("facets", dict(facets=[dict(facet_id="F01", definition="fixture")])),
        ],
    )
    selection = []
    for i in range(offset + 1, offset + count + 1):
        key = f"CARD-{i:03}"
        sid = f"SRC-{i:03}"
        sit = f"SIT-{i:03}"
        url = f"https://fixture.invalid/{i}"
        source = dict(
            schema_version="0.1",
            source_id=sid,
            citation="fixture",
            url=url,
            type="Other",
            population="fixture",
            age_range="fixture",
            outcomes_measured="fixture",
            limitations="fixture",
            licence="fixture",
            added_by="fixture",
            accessed_on="2026-01-01",
            snapshot_file=sid + ".txt",
            notes=None,
        )
        deps["sources"].append(document(sid, source))
        deps["captures"].append(
            document(
                sid,
                f"URL: {url}\nCaptured: 2026-01-01\nMethod: browser\n---\n" + (PASSAGE + " ") * 32,
            )
        )
        register.append(f"{sid},CHECK WORDING,1,{key},fixture,fixture,{url},fixture,,,,fixture")
        tabs["Sources"].append(source_row(source))
        evidence = dict(source_id=sid, passage=PASSAGE, location="fixture")
        situation = dict(
            situation_id=sit,
            age_band="5-8",
            situation="fixture",
            parent_phrasings=["a", "b", "c"],
            domain="school",
            facets=["F01"],
            risk="routine",
            red_flags=[],
            evidence=[evidence],
            evidence_level="listed",
            suggested_priority="Low",
            priority_reason="fixture",
            candidate_card_sources=[],
            notes=None,
        )
        deps["situations"].append(document(sit, situation))
        held = i % 17 == 0
        card = dict(
            card_id=key,
            situation_id=sit,
            version=1,
            status="Draft",
            age_band="5-8",
            situation="fixture",
            content_class=3,
            age_min_months=60,
            age_max_months=107,
            event_types=["EVT-001"],
            facets=["F01"],
            contexts=[],
            exclusions=[],
            red_flags=[],
            bct_codes=[],
            programme_component=None,
            licence="fixture",
            parent_wording_examples=["fixture"],
            class3_disclosure="fixture",
            drafted_by=["AI: fixture"],
            replaces_card_id=None,
            notes="HOLD: fixture" if held else None,
        )
        claims = [
            dict(
                claim_no=n,
                type="Action" if n == 1 else "Caution",
                text="fixture",
                variant="General",
                locked=True,
                notes=None,
                **evidence,
            )
            for n in range(1, 7)
        ]
        conditions = [
            dict(
                condition_no=1,
                kind="Personalisation",
                fact="fixture",
                operator="eq",
                value_type="Yes/No",
                value=False,
                plain_words="fixture",
                question=None,
                answer_options=None,
                notes=None,
            )
        ]
        original = dict(schema_version="0.1", card=card, claims=claims, conditions=conditions)
        doc = document(key, original)
        deps["cards"].append(doc)
        selected = dict(card_id=key, version=1, fingerprint=doc["fingerprint"])
        selection.append(selected)
        for tab, rows in card_rows(original).items():
            tabs[tab].extend(rows)
        issues = (
            [dict(reference="fixture", reason="fixture", note_pointer="/card/notes")]
            if held
            else []
        )
        deps["inventory"].append(
            dict(
                source=selected,
                status="held" if held else "clear",
                issues=issues,
                editors=[editor],
                prior_review=["fixture only"],
            )
        )
        deps["bindings"].append(
            dict(
                source=selected,
                condition_number=1,
                fact_key="fixture",
                definition="fixture",
                value_type="boolean",
                question_key="fixture",
                version=1,
                wording="fixture?",
                options=[
                    dict(code="no", label="No", value=False),
                    dict(code="yes", label="Yes", value=True),
                    dict(code="unknown", label="Unknown", value="unknown"),
                ],
            )
        )
    deps["rights_register"] = document("rights", "\n".join(register) + "\n")
    return dict(
        selection=selection, dependencies=deps, workbook_rows=canonical(dict(tabs=tabs)).decode()
    )
