"""Versioned prompt files and the placeholder gate (AGENTS.md section 3 item 8)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.llm.tasks import Task

# The repository's prompts directory. It is not in the production image yet.
DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"


class PromptError(Exception):
    """The prompt set cannot be used: a configuration error, not a model one."""


class PlaceholderPromptRefused(PromptError):
    pass


@dataclass(frozen=True)
class PromptFile:
    task: Task
    version: str
    schema_version: int
    status: str
    sha256: str
    body: str = field(repr=False)


@dataclass(frozen=True)
class PromptRegistry:
    prompts: Mapping[Task, PromptFile]

    def get(self, task: Task) -> PromptFile:
        return self.prompts[task]


def load_prompts(root: Path, *, allow_placeholders: bool) -> PromptRegistry:
    raise NotImplementedError
