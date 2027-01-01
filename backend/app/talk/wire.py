"""What goes to the parent's device: the contract's shapes (api/openapi.yaml),
made from what may be sent. It writes no words of its own and decides nothing:
an ordinary answer is taken only from a `Releasable`."""

from __future__ import annotations

# How each part and source is named for the screen. A part with no name here is
# never sent: an answer that holds one is a fault, not a shortened answer.
TYPES = {
    "acknowledgement": "acknowledgement",
    "explanation": "explanation",
    "rationale": "explanation",
    "wording": "wording",
    "script": "wording",
    "action": "action",
    "caution": "caution",
    "exclusion": "exclusion",
    "uncertainty": "uncertainty",
    "disclosure": "disclosure",
    "question": "question",
    "notice": "notice",
    "safety": "notice",
}
# Reviewed words are "locked"; only words a model changed are "adapted".
SOURCES = {
    "locked": "locked",
    "card": "locked",
    "bundle": "locked",
    "template": "locked",
    "model": "adapted",
}
