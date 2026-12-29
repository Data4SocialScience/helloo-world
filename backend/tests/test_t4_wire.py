"""Approved canonical transfer vector. Never commit a pack document."""

from pathlib import Path

import pytest

from app.content_admin.wire import decode, fingerprint


def test_F07_AC18_transfer_fingerprint():
    schema = Path(__file__).parents[1] / "migrations" / "schema.md"
    raw = schema.read_text(encoding="utf8").rsplit("~~~json", 1)[1].split("~~~", 1)[0]
    expected = "d1ceed077f95f497d1da91d3206c22ff37afe19b8d72a9a22606423dd71a433b"
    assert fingerprint(decode(raw)).hex() == expected


@pytest.mark.parametrize("bad", ['{"x":1,"x":2}', '["\\ud800"]', "1e9999", "NaN"])
def test_F07_AC18_ambiguous_input(bad):
    with pytest.raises(ValueError):
        decode(bad)
