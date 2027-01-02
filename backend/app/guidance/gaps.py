"""Count verified synthetic coverage misses using closed codes only."""

from app.core.log import log_event

_INTENTS = frozenset(
    (
        "help_now",
        "give_me_an_idea",
        "share_a_win",
        "own_hard_moment",
        "overloaded",
        "caregiver_disagreement",
        "did_not_work",
        "correction",
        "reply",
        "unclear",
    )
)


def count_gap(event: str, age: int, intent: str, events: frozenset[str]) -> None:
    """events is the configured codebook, never populated from a request."""
    band = "5_8" if age < 108 else "9_11" if age < 144 else "12_15"
    try:
        log_event(
            "guidance_gap",
            event_type=event if event in events else "unknown",
            age_band=band,
            intent=intent if intent in _INTENTS else "unclear",
        )
    except Exception:  # noqa: BLE001 - telemetry failure cannot cost the checked answer
        try:
            log_event("guidance_gap_failed", "warning")
        except Exception:  # noqa: BLE001 - even stderr can fail
            return
