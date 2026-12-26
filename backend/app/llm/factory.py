"""The one place that chooses the transport."""

from __future__ import annotations

from app.llm.client import LLMClient
from app.llm.prompts import PromptRegistry


def build_client(prompts: PromptRegistry | None = None) -> LLMClient:
    raise NotImplementedError
