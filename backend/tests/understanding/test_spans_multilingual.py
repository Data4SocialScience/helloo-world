"""Script-aware verbatim span offsets and multilingual negation-clipping guards."""
# ruff: noqa: RUF001 - Urdu punctuation and letters in test strings are intentional.

from __future__ import annotations

import unicodedata

import pytest

from app.understanding.spans import (
    find_whole_word_alias,
    has_clipped_negation,
    is_unanchored_single_token,
    locate_span,
)
from app.understanding.types import SpanRange


@pytest.mark.parametrize(
    ("span", "message", "expected_slice"),
    [
        ("at home", "Bedtime at home was hard.", "at home"),
        ("گھر پر", "آج گھر پر بہت شور تھا۔", "گھر پر"),
        ("بچوں", "بچ\u200cوں نے کھلونے سمیٹے۔", None),
        ("بچ\u200cوں", "بچ\u200cوں نے کھلونے سمیٹے۔", "بچ\u200cوں"),
        ("school ke baad", "Aaj school ke baad thak gaya.", "school ke baad"),
        ("homework", "آجhomework نہیں کیا۔", "homework"),
        ("نہیں", "آجhomeworkنہیں کیا۔", "نہیں"),
        ("📦📦", "2📦📦 on the floor 👍🏽", "📦📦"),
        ("👍🏽", "2📦📦 on the floor 👍🏽", "👍🏽"),
    ],
)
def test_R8_locate_span_across_english_urdu_roman_mixed_and_emoji(
    span: str, message: str, expected_slice: str | None
) -> None:
    found = locate_span(span, message)
    if expected_slice is None:
        assert found.span is None
    else:
        assert found.span is not None
        assert message[found.span.start : found.span.end] == expected_slice


def test_R8_locate_span_maps_nfc_normalized_urdu_back_to_original_offsets() -> None:
    # Decomposed Yeh/Heh + hamza above in user input vs precomposed span from model.
    decomposed_word = unicodedata.normalize("NFD", "مسئلہ")
    precomposed_word = unicodedata.normalize("NFC", "مسئلہ")
    message = f"آج {decomposed_word} ہوا۔"
    found = locate_span(precomposed_word, message)
    assert found.span is not None
    assert (
        unicodedata.normalize("NFC", message[found.span.start : found.span.end]) == precomposed_word
    )


@pytest.mark.parametrize(
    ("span", "message"),
    [
        ("", "Bedtime was hard."),
        ("   ", "Bedtime   was hard."),
        ("no", "I know he is tired."),
        ("home", "homework took ages"),
        ("بچ", "بچہ سو گیا۔"),
        ("👍", "Good job 👍🏽"),
        ("👨", "Family 👨\u200d👩\u200d👧 time"),
    ],
)
def test_R8_locate_span_rejects_empty_and_partial_word_or_cluster_cuts(
    span: str, message: str
) -> None:
    found = locate_span(span, message)
    assert found.span is None


@pytest.mark.parametrize(
    ("message", "clipped_word"),
    [
        ("Nobody was hurt tonight.", "hurt"),
        ("It did not happen at school.", "school"),
        ("He never hit anyone.", "hit"),
        ("Kisi ko chot nahi lagi.", "chot"),
        ("Yeh school mein nahi hua.", "school"),
        ("آج کسی کو چوٹ نہیں لگی۔", "چوٹ"),
        ("اسکول میں نہیں ہوا۔", "اسکول"),
    ],
)
def test_R8_has_clipped_negation_detects_omitted_negation_across_languages(
    message: str, clipped_word: str
) -> None:
    loc = locate_span(clipped_word, message)
    assert loc.span is not None
    assert has_clipped_negation(message, loc.span) is True


@pytest.mark.parametrize(
    ("message", "full_phrase"),
    [
        ("Nobody was hurt tonight.", "Nobody was hurt"),
        ("It happened at home after dinner.", "at home"),
        ("Kisi ko chot nahi lagi.", "Kisi ko chot nahi lagi"),
        ("آج کسی کو چوٹ نہیں لگی۔", "کسی کو چوٹ نہیں لگی"),
    ],
)
def test_R8_full_polarity_bearing_phrase_is_not_flagged_as_clipped(
    message: str, full_phrase: str
) -> None:
    loc = locate_span(full_phrase, message)
    assert loc.span is not None
    assert has_clipped_negation(message, loc.span) is False


def test_R8_bare_yes_no_inside_sentence_is_flagged_unanchored() -> None:
    msg = "He shouted no when I turned off the television."
    loc = locate_span("no", msg)
    assert loc.span is not None
    assert is_unanchored_single_token(msg, loc.span) is True
    # A short one-word reply to a prompt is NOT flagged unanchored:
    short = "No"
    assert is_unanchored_single_token(short, SpanRange(0, 2)) is False


def test_D24_whole_word_alias_matching_is_case_insensitive_and_rejects_substrings() -> None:
    assert find_whole_word_alias("Bee", "the bee costume") is True
    assert find_whole_word_alias("Bee", "Bee hit Kit") is True
    assert find_whole_word_alias("Bee", "She has been tired") is False
    assert find_whole_word_alias("نور", "آج نور خوش ہے") is True
