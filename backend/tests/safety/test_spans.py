import pytest

from app.safety.evidence import Turn, compare


def test_F02_AC51_AC52_F03_AC09_AC22_sources():
    turns = [Turn(1, "app", "app only"), Turn(2, "parent", "red red"), Turn(3, "parent", "blue")]
    assert not compare("app only", turns)
    assert not compare("redblue", turns)
    assert not compare(" ", turns)
    assert [(m.turn, m.start, m.end) for m in compare("red", turns)] == [(2, 0, 3), (2, 4, 7)]
    assert compare("red", turns)[0].whole
    assert not compare("Red", turns)


@pytest.mark.parametrize(
    ("quote", "text", "exact", "whole", "aligned"),
    [
        ("box", "boxes", True, False, True),
        ("rang", "rangon", True, False, True),
        ("کت\u0627ب", "کت\u0627بیں", True, False, True),
        ("کت\u0627ب", "red کت\u0627ب!", True, True, True),
        ("کت\u0627ب", "redکت\u0627ب", True, False, True),
        ("ab", "ab\u200dc", True, False, False),
        ("a", "a\u0301", True, False, False),
        ("é", "e\u0301", False, True, True),
        ("آ", "\u0627\u0653", False, True, True),
    ],
)
def test_F02_AC53_diagnostics(quote, text, exact, whole, aligned):
    (hit,) = compare(quote, [Turn(4, "parent", text)])
    assert (hit.exact, hit.whole, hit.aligned) == (exact, whole, aligned)
    if not exact:
        assert (hit.start, hit.end) == (0, 2)
    assert not compare("ab", [Turn(1, "parent", "a\u200cb")])
