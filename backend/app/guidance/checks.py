from .types import Block, Card, Selection


def complete(card: Card) -> bool:
    """Validate the reviewed assembly before exposing any part of it."""
    kinds = {
        "action",
        "caution",
        "explanation",
        "example",
        "script",
        "rationale",
        "wording",
        "exclusion",
        "uncertainty",
        "disclosure",
    }
    return (
        isinstance(card.blocks, tuple)
        and all(
            isinstance(b, Block)
            and b.version == card.version
            and isinstance(b.claim, str)
            and b.claim.strip()
            and isinstance(b.kind, str)
            and b.kind in kinds
            and isinstance(b.text, str)
            and b.text.strip()
            for b in card.blocks
        )
        and len({b.claim for b in card.blocks}) == len(card.blocks)
        and sum(b.kind == "action" for b in card.blocks) == 1
    )


def check_blocks(selected: Selection, proposed: tuple[Block, ...]) -> tuple[Block, ...] | None:
    """Discard the whole proposal on any difference. Only return reviewed originals."""
    card = selected.snapshot.card
    if complete(card) and card.blocks == proposed:
        return card.blocks
    return None
