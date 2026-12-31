"""Local recall only. A search position can never authorise an answer."""

from collections import Counter
from dataclasses import dataclass

from .catalogue import Entry, Scene
from .types import Selection


@dataclass(frozen=True, repr=False)
class Candidate:
    entry: Entry
    selection: Selection

    @property
    def text(self) -> str:
        return " ".join(
            (
                self.entry.title,
                *dict.fromkeys(self.entry.examples),
                *(b.text for b in self.selection.snapshot.card.blocks),
            )
        ).casefold()


def _grams(text: str) -> set[str]:
    return {text[i : i + 3] for i in range(len(text) - 2)}


def shortlist(scene: Scene, items: list[Candidate], limit: int) -> list[Candidate]:
    """Fuse tied ranks equally. Broaden weak matches up to the caller's cap."""
    query = scene.span.casefold()
    words = set(query.split())
    grams = _grams(query)
    tokens = [set(c.text.split()) for c in items]
    frequency = Counter(word for group in tokens for word in group)
    scores = [
        [sum(1 / frequency[w] for w in sorted(group & words)) for group in tokens],
        [float(len(grams & _grams(c.text))) for c in items],
        [float(bool(scene.event) and scene.event == c.entry.event) for c in items],
    ]
    fused = [0.0] * len(items)
    for signal in scores:
        for rank, value in enumerate(sorted(set(signal), reverse=True), 1):
            if value > 0:
                for i, score in enumerate(signal):
                    if score == value:
                        fused[i] += 1 / (60 + rank)
    order = sorted(
        range(len(items)), key=lambda i: (-fused[i], items[i].entry.version, items[i].entry.variant)
    )
    return [items[i] for i in order[:limit]]
