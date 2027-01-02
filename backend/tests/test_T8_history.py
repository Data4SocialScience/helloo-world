"""Decision 107 is confined to delivered history."""

import asyncio
from dataclasses import replace

import pytest

from app.guidance.ports import ReaderFailure
from app.guidance.service import Unavailable
from app.guidance.talk import History, ReleaseState
from tests.test_T8_answer import answer, example
from tests.test_T8_choosing import BROKEN, LOST, QUESTION, choose, setup
from tests.test_T8_fixes import adapter


@pytest.mark.parametrize("error", [ReaderFailure, RuntimeError])
@pytest.mark.parametrize("late", [True, False])
def test_family_read_failure(error, late):
    req, s, lib, fake = setup()
    read = lib.read

    def fail(scope, version, variant):
        if version == "lost" and (not late or fake.requests):
            raise error("private")
        return read(scope, version, variant)

    lib.read = fail
    result = choose(req, s)
    assert result == Unavailable("dependency")
    if not late:
        assert not fake.requests


@pytest.mark.parametrize("extra", [True, False])
def test_bad_binding_is_local(extra):
    req, s, lib, _ = setup()
    read = lib.read

    def broken(scope, version, variant):
        snap = read(scope, version, variant)
        if version == "lost":
            d = snap.definitions[0]
            return replace(
                snap, definitions=(d, replace(d, key="extra", revision="new")) if extra else [d]
            )
        return snap

    lib.read = broken
    assert choose(req, s).cards == (("broken", 1),)


def test_concern_precedes_ordinary_offer():
    req, s, lib, _ = setup()
    lib.held = ("broken",)
    read = lib.read

    def concern(scope, version, variant):
        snap = read(scope, version, variant)
        if version == "lost":
            return replace(snap, evidence=(replace(snap.evidence[0], concern=True),))
        return snap

    lib.read = concern
    d = choose(req, replace(s, entries=(BROKEN, LOST), general_question=QUESTION))
    assert d.reason == "concern" and d.questions and d.offer is None


def test_two_versions_cannot_pass_on_first():
    req = example()
    port, turn, _ = adapter(req, None)
    turn.message = req.scope.turn
    history = History(req.scope, "v", False, False)
    port = replace(port, resolve=lambda *_: ReleaseState(req.scope, None, req.reader, history))
    assert asyncio.run(port.label((("v", 1),), turn)) == "current"
    assert asyncio.run(port.label((("v", 1), ("other", 1)), turn)) != "current"


@pytest.mark.parametrize(
    ("case", "label"),
    [
        ("thank you", "current"),
        ("withdrawn", "withdrawn"),
        ("relevant concern", "no_longer_fits"),
        ("changed fact", "no_longer_fits"),
        ("missing comparison", "no_longer_fits"),
        ("unknown concern", "no_longer_fits"),
        ("wrong version", "no_longer_fits"),
        ("wrong scope", "no_longer_fits"),
        ("active concern", "no_longer_fits"),
    ],
)
def test_decision_107(case, label):
    req = replace(example(), message="thank you")
    port, turn, _ = adapter(req, None)
    with req.reader() as reader:
        state = reader.current
        reader.current = replace(
            state,
            card=replace(state.card, servable=case != "withdrawn"),
            evidence=(
                replace(state.evidence[0], standing=False, concern=case == "active concern"),
            ),
        )
    turn.message = req.scope.turn
    history = History(
        replace(req.scope, child="other") if case == "wrong scope" else req.scope,
        "other" if case == "wrong version" else "v",
        None if case == "unknown concern" else case == "relevant concern",
        None if case == "missing comparison" else case == "changed fact",
    )
    port = replace(port, resolve=lambda *_: ReleaseState(req.scope, None, req.reader, history))
    assert asyncio.run(port.label((("v", 1),), turn)) == label
    if case == "thank you":
        assert asyncio.run(answer(req)).reason == "held"


def test_missing_history_cannot_imply_unchanged():
    req = example()
    port, turn, _ = adapter(req, None)
    assert asyncio.run(port.label((("v", 1),), turn)) != "current"


def test_disclosure_is_not_a_citable_claim():
    req, s, lib, fake = setup()
    read = lib.read

    def disclosed(scope, version, variant):
        state = read(scope, version, variant)
        card = state.card
        extra = replace(card.blocks[0], kind="disclosure", claim="not_a_source", text="PLACEHOLDER")
        return replace(state, card=replace(card, content_class=3, blocks=(*card.blocks, extra)))

    lib.read = disclosed
    assert choose(req, s).cards
    assert "not_a_source" not in fake.requests[0].data


def test_reader_is_not_a_catalogue_outage():
    from app.guidance.choosing import SearchUnavailable

    req, s, _, fake = setup()

    def reader():
        raise SearchUnavailable()

    assert choose(replace(req, reader=reader), s) == Unavailable("dependency")
    assert not fake.requests
