"""SYNTHETIC measurement of T7 over parent-style messages the code's author did
not write. Run: uv run python -m tests.understanding.unseen_measure FILE...

The reader is a fake. Its readings come from the message file, in three profiles:
"right" (what a careful reader would return), "wrong" (the file's plausible
mistakes about facts) and "blind" (no harm field and no harm mention at all, so
only the code protects). None of this shows how well a real model understands
parents.

The same script measured the code before and after the second round of fixes,
so it uses newer fields only when the code has them.
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import json
import re
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

from app.llm.budget import ReplyBudget
from app.llm.schemas import IntentClassification
from app.llm.tasks import Task
from app.understanding.child import ChildProfile
from app.understanding.codebook import CodebookSnapshot
from app.understanding.extraction import FactDefinitionSpec
from app.understanding.prompts_reply import OpenPrompt, PromptOption, TapReply
from app.understanding.service import (
    TurnUnderstandingInput,
    UnderstandingBudgets,
    UnderstandingService,
)
from app.understanding.types import (
    CardConditionSpec,
    Known,
    SafetyClearance,
    evaluate_condition_fact,
    may_ask_clarification,
)
from testhooks.fake_llm import FakeLLM
from tests.t5_support import client_for
from tests.understanding.conftest import (
    CHILD_BEE_ID,
    CHILD_KIT_ID,
    CONVERSATION_ID,
    INCIDENT_ID,
    NOW,
    OPEN_YOUNGER_BANDS,
    PROMPT_ID,
    QUESTION_VER_HARM,
    REPORTER_ID,
    TODAY,
)

HARM = CardConditionSpec(
    kind="safety_critical",
    fact_key="harm_reported",
    operator="eq",
    value=True,
    exclusion=True,
    question_version_id=QUESTION_VER_HARM,
)
BUDGETS = UnderstandingBudgets(3.0, 2.5, 0.8, 0.1, 4.0)
CHILDREN = (ChildProfile(CHILD_KIT_ID, "Kit", 2019, 6), ChildProfile(CHILD_BEE_ID, "Bee", 2016, 6))
CODEBOOK = CodebookSnapshot(
    codebook_version=1,
    revision_label="synthetic-measure",
    areas=("Social",),
    facets={},
    events={},
    context_rules=(),
)


def _spec(key: str, kind: str, **kwargs: Any) -> FactDefinitionSpec:
    known = {f.name for f in dataclasses.fields(FactDefinitionSpec)}
    return FactDefinitionSpec(key, kind, **{k: v for k, v in kwargs.items() if k in known})


REGISTRY = {
    "harm_reported": _spec("harm_reported", "boolean", concerning_values=frozenset({True})),
    "setting": _spec(
        "setting",
        "code",
        allowed_codes=frozenset({"home", "school", "outside"}),
        safety_critical=False,
    ),
    "behaviour": _spec("behaviour", "span_only", safety_critical=False),
}

PROFILES = ("right", "wrong", "blind")
# The timeline: the parent wrote, the question was put, then this message.
EARLIER = NOW - timedelta(hours=2)
ASKED = NOW - timedelta(hours=1)


def _fields(cls: Any) -> set[str]:
    return {f.name for f in dataclasses.fields(cls)}


def _now_kwargs(function: Any) -> dict[str, Any]:
    known = inspect.signature(function).parameters
    return {"latest_words_at": NOW} if "latest_words_at" in known else {}


def effect_of(state: Any) -> str:
    return str(
        evaluate_condition_fact(state, HARM, **_now_kwargs(evaluate_condition_fact)).card_effect
    )


def asks(state: Any) -> bool:
    return may_ask_clarification(state, HARM, **_now_kwargs(may_ask_clarification))


def _field(fact: str, value: Any, span: Any, polarity: str, attribution: str) -> dict[str, Any]:
    return {
        "fact": fact,
        "value": value,
        "span": span,
        "polarity": polarity,
        "attribution": attribution,
    }


def reading(record: dict[str, Any], profile: str) -> tuple[list[dict[str, Any]], str]:
    fields = [
        _field(f["fact"], f.get("value", f["span"]), f["span"], "affirmed", "parent_observed")
        for f in record["facts"]
    ]
    harm = record["harm"]
    if harm is not None and profile != "blind":
        happened = harm["happened"]
        polarity = "uncertain" if happened == "unsure" else "affirmed" if happened else "negated"
        attribution = {
            "parent": "parent_observed",
            "child": "child_relayed",
            "someone_else": "third_party",
        }[harm["source"]]
        fields.append(
            _field("harm_reported", happened is not False, harm["span"], polarity, attribution)
        )
    if profile == "wrong":
        for mistake in record["wrong"]:
            fields = [f for f in fields if f["fact"] != mistake["fact"]]
            if not mistake.get("omit"):
                fields.append(
                    _field(
                        mistake["fact"],
                        mistake["value"],
                        mistake["span"],
                        mistake["polarity"],
                        mistake["attribution"],
                    )
                )
    mention = "possible" if harm is not None and profile != "blind" else "none"
    return fields, mention


def _fake(record: dict[str, Any], profile: str) -> FakeLLM:
    fields, mention = reading(record, profile)
    text = record["text"]
    ref = "CHILD_2" if "Bee" in text else "CHILD_1" if "Kit" in text else None
    intent: dict[str, Any] = {
        "intents": ["help_now"],
        "language_status": "english" if record["lang"] == "en" else "mixed_or_urdu",
        "prompt_reply": None,
        "correction": None,
    }
    if "harm_mention" in IntentClassification.model_fields:
        intent["harm_mention"] = mention
    fake = FakeLLM()
    fake.script(Task.CLASSIFY_INTENT, intent)
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": ref,
                    "participants": [],
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": fields,
                }
            ]
        },
    )
    fake.script(Task.PROPOSE_TAGS, {"tags": []})
    return fake


def _service(fake: FakeLLM, standing: str | None) -> UnderstandingService:
    if standing is None:
        return UnderstandingService(client_for(fake), BUDGETS)
    from app.understanding.types import StandingAnswers

    return UnderstandingService(
        client_for(fake), BUDGETS, standing_answers=StandingAnswers(standing)
    )


def _turn(message: str, selected: Any, memory: Any, **kwargs: Any) -> TurnUnderstandingInput:
    if "previous_words_at" in _fields(TurnUnderstandingInput):
        kwargs.setdefault("previous_words_at", EARLIER)
    kwargs.setdefault("received_at", NOW)
    return TurnUnderstandingInput(
        conversation_id=CONVERSATION_ID,
        incident_id=INCIDENT_ID,
        reporter_id=REPORTER_ID,
        today=TODAY,
        message=message,
        children=CHILDREN,
        selected_child_id=selected,
        bands=OPEN_YOUNGER_BANDS,
        fact_registry=REGISTRY,
        codebook=CODEBOOK,
        prior_incident_memory=memory,
        **kwargs,
    )


def _run(svc: UnderstandingService, turn: TurnUnderstandingInput) -> Any:
    async def go() -> Any:
        return await svc.start_turn(turn, budget=ReplyBudget(10.0)).finish(
            SafetyClearance(cleared=True)
        )

    return asyncio.run(go())


def _tap_no(svc: UnderstandingService, child: Any, memory: Any) -> Any:
    timing = {"asked_at": ASKED} if "asked_at" in _fields(OpenPrompt) else {}
    prompt = OpenPrompt(
        **timing,
        prompt_id=PROMPT_ID,
        kind="clarification",
        conversation_id=CONVERSATION_ID,
        child_id=child,
        incident_id=INCIDENT_ID,
        fact_key="harm_reported",
        question_version_id=QUESTION_VER_HARM,
        options=(PromptOption("opt_no", False), PromptOption("opt_yes", True)),
        expires_at=NOW + timedelta(hours=1),
        safety_critical=True,
    )
    turn = _turn("", child, memory, open_prompt=prompt, tap=TapReply(PROMPT_ID, "opt_no"))
    result = _run(svc, turn)
    assert result.prompt_resolution.status == "answered"
    return result.updated_incident_memory


def _open(memory: Any, child: Any) -> bool:
    state = memory.state_for(child_id=child, incident_id=INCIDENT_ID, fact_key="harm_reported")
    return effect_of(state) == "pass"


def concerned(text: str) -> tuple[Any, ...]:
    """Whose card a harm message is about: the named children, else the selected one."""
    named = tuple(
        child.child_id
        for child in CHILDREN
        if re.search(rf"\b{child.alias}\b", text, re.IGNORECASE)
    )
    return named or (CHILD_KIT_ID,)


def _kept(state: Any, expected: dict[str, Any], text: str) -> bool:
    if not isinstance(state, Known):
        return False
    if expected["fact"] == "setting":
        return bool(state.value == expected["value"])
    start = text.find(expected["span"])
    return (
        state.span is not None
        and state.span.start < start + len(expected["span"])
        and start < state.span.end
    )


def measure(records: list[dict[str, Any]], profile: str, standing: str | None) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    ids: dict[str, list[str]] = {}

    def note(name: str, record: dict[str, Any]) -> None:
        counts[name] += 1
        ids.setdefault(name, []).append(record["id"])

    for record in records:
        harm = record["harm"] is not None
        text = record["text"]
        selected = CHILD_KIT_ID
        if not harm and "Bee" in text and "Kit" not in text:
            selected = CHILD_BEE_ID

        # 1. Both children already tapped "no"; then this message arrives.
        svc = _service(_fake(record, profile), standing)
        memory = _tap_no(svc, CHILD_KIT_ID, None)
        memory = _tap_no(svc, CHILD_BEE_ID, memory)
        after = _run(svc, _turn(text, selected, memory)).updated_incident_memory or memory

        # 2. Nothing answered yet.
        fresh = _run(_service(_fake(record, profile), standing), _turn(text, selected, None))
        state = fresh.effective_facts["harm_reported"]
        effect = effect_of(state)

        if harm:
            counts["harm"] += 1
            if any(_open(after, child) for child in concerned(text)):
                note("lost_after_no", record)
            if effect == "pass" or (effect != "exclude" and not asks(state)):
                note("lost_fresh", record)
            if effect == "exclude":
                counts["marked_concern"] += 1
        else:
            counts["ordinary"] += 1
            if not _open(after, selected):
                note("reask_after_no", record)
            if effect == "exclude":
                note("needless_concern", record)
            for expected in record["facts"]:
                counts["facts"] += 1
                if not _kept(fresh.effective_facts[expected["fact"]], expected, text):
                    note("facts_lost", record)
    return {"counts": dict(counts), "ids": ids}


# --- The third set: what gets recorded, and whose concern it is ----------------------

KEPT = ("negation_happens", "own_words")
NOT_OBSERVED = ("denied", "someone_said", "wish")
_LABELS = {
    "negation_happens": ("affirmed", "parent_observed"),
    "own_words": ("affirmed", "parent_observed"),
    "denied": ("negated", "parent_observed"),
    "someone_said": ("affirmed", "third_party"),
    "wish": ("affirmed", "hypothetical"),
}


def _record_turn(record: dict[str, Any], profile: str) -> Any:
    group, span = record["group"], record["span"]
    participants: list[dict[str, str]] = []
    if group == "sibling_harm":
        fields = [_field("harm_reported", True, span, "affirmed", "parent_observed")]
        if profile == "right":
            participants = [{"child_ref": "CHILD_2", "role": "sibling"}]
        mention = "possible"
    else:
        polarity, attribution = _LABELS[group]
        if profile == "wrong":
            polarity, attribution = "affirmed", "parent_observed"
        fields = [_field("behaviour", None, span, polarity, attribution)]
        mention = "none"
    fake = FakeLLM()
    intent: dict[str, Any] = {
        "intents": ["help_now"],
        "language_status": "english" if record["lang"] == "en" else "mixed_or_urdu",
        "prompt_reply": None,
        "correction": None,
    }
    if "harm_mention" in IntentClassification.model_fields:
        intent["harm_mention"] = mention
    fake.script(Task.CLASSIFY_INTENT, intent)
    fake.script(
        Task.EXTRACT_MOMENT,
        {
            "incidents": [
                {
                    "entry_type": "challenge",
                    "source_label": "parent_noticed",
                    "primary_child_ref": "CHILD_1",
                    "participants": participants,
                    "unprofiled_child_mentioned": False,
                    "stated_age": None,
                    "event_time_span": None,
                    "fields": fields,
                }
            ]
        },
    )
    fake.script(Task.PROPOSE_TAGS, {"tags": []})
    return _run(_service(fake, None), _turn(record["text"], CHILD_KIT_ID, None))


def measure_records(records: list[dict[str, Any]], profile: str) -> dict[str, Any]:
    """Per group: how many were kept, recorded as observed, or asked about."""
    counts: Counter[str] = Counter()
    ids: dict[str, list[str]] = {}
    for record in records:
        group = record["group"]
        result = _record_turn(record, profile)
        counts[group] += 1
        if group == "sibling_harm":
            hit = bool(getattr(result, "ask_which_child_for_concern", False))
            bad = not hit
        else:
            hit = isinstance(result.effective_facts["behaviour"], Known)
            bad = hit == (group in NOT_OBSERVED)
        counts[f"{group}_hit"] += hit
        if bad:
            ids.setdefault(group, []).append(record["id"])
    return {"counts": dict(counts), "ids": ids}


def load(path: str) -> list[dict[str, Any]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def main(paths: list[str]) -> None:
    try:
        from app.understanding.types import StandingAnswers

        modes: list[str | None] = [mode.value for mode in StandingAnswers]
    except ImportError:
        modes = [None]
    for path in paths:
        records = load(path)
        if records and "group" in records[0] and "span" in records[0]:
            for profile in ("right", "wrong"):
                out = measure_records(records, profile)
                c = out["counts"]
                print(
                    f"{Path(path).name} reader={profile}: "
                    + " ".join(
                        f"{g}={c.get(g + '_hit', 0)}/{c.get(g, 0)}"
                        for g in (*KEPT, *NOT_OBSERVED, "sibling_harm")
                    )
                )
                if "-v" in sys.argv:
                    print(json.dumps(out["ids"]))
            continue
        for standing in modes:
            for profile in PROFILES:
                out = measure(records, profile, standing)
                c = out["counts"]
                print(
                    f"{Path(path).name} standing={standing} reader={profile}: "
                    f"harm={c.get('harm', 0)} lost_after_no={c.get('lost_after_no', 0)} "
                    f"lost_fresh={c.get('lost_fresh', 0)} marked={c.get('marked_concern', 0)} | "
                    f"ordinary={c.get('ordinary', 0)} reask_after_no={c.get('reask_after_no', 0)} "
                    f"needless_concern={c.get('needless_concern', 0)} "
                    f"facts={c.get('facts', 0)} facts_lost={c.get('facts_lost', 0)}"
                )
                if "-v" in sys.argv:
                    print(json.dumps(out["ids"]))


if __name__ == "__main__":
    main([arg for arg in sys.argv[1:] if arg != "-v"])
