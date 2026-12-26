"""The one place that chooses the transport."""

from __future__ import annotations

from app.llm.client import LLMClient
from app.llm.prompts import PromptRegistry
from app.llm.transport import UnconfiguredTransport


def build_client(prompts: PromptRegistry | None = None) -> LLMClient:
    """No provider is chosen yet, so every call is `unavailable` and fails safe.

    Prompts are optional because they are not in the production image yet.
    """
    return LLMClient(UnconfiguredTransport(), prompts)
