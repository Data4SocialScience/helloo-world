"""Explicit opt-in to a configured prompt set. No fallback on load failure."""

from pathlib import Path

from app.llm.client import LLMClient
from app.llm.factory import build_client
from app.llm.prompts import PromptError, load_prompts


def configured_client(root: Path, *, allow_placeholders: bool) -> LLMClient:
    if type(allow_placeholders) is not bool:
        raise PromptError("explicit placeholder policy required")
    prompts = load_prompts(root, allow_placeholders=allow_placeholders)
    return build_client(prompts)
