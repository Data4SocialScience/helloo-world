"""Versioned prompt files and the placeholder gate (AGENTS.md section 3 item 8).

The format is described in prompts/README.md.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from app.llm.schemas import TASK_SCHEMA_VERSIONS
from app.llm.tasks import Task

# The repository's prompts directory. It is not in the production image yet.
DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts"

_NAME = re.compile(r"([a-z_]+)/(v\d{3})\.md")
_FILE = re.compile(r"---\n(.*?)\n---\n(.*)", re.DOTALL)
_HEADER_KEYS = {"task", "version", "schema_version", "status"}
_REVIEWED = "REVIEWED"
_MARKERS = ("[REVIEWER_RULE:", "[REVIEWER_COPY:", "[POLICY_COPY:", "PLACEHOLDER_UNREVIEWED")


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


def _read_manifest(root: Path) -> dict[str, str]:
    try:
        files = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["files"]
        return {str(name): str(digest) for name, digest in files.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise PromptError("the prompt manifest cannot be read") from None


def _read_prompt(root: Path, name: str, digest: str) -> PromptFile:
    match = _NAME.fullmatch(name)
    if match is None or match[1] not in set(Task):
        raise PromptError(f"unexpected prompt file name: {name}")
    content = (root / name).read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise PromptError(f"prompt does not match the manifest: {name}")
    parts = _FILE.fullmatch(content.decode("utf-8", errors="replace"))
    if parts is None:
        raise PromptError(f"prompt has no header: {name}")
    header = {}
    for line in parts[1].splitlines():
        key, _, value = line.partition(":")
        header[key.strip()] = value.strip()
    if (
        set(header) != _HEADER_KEYS
        or (header["task"], header["version"]) != (match[1], match[2])
        or not header["schema_version"].isdecimal()
    ):
        raise PromptError(f"prompt header is wrong: {name}")
    return PromptFile(
        task=Task(match[1]),
        version=match[2],
        schema_version=int(header["schema_version"]),
        status=header["status"],
        sha256=digest,
        body=parts[2],
    )


def load_prompts(root: Path, *, allow_placeholders: bool) -> PromptRegistry:
    """Load the highest version of every task's prompt, or raise PromptError."""
    manifest = _read_manifest(root)
    on_disk = {path.relative_to(root).as_posix() for path in root.glob("*/*.md")}
    if set(manifest) != on_disk:
        raise PromptError("the prompt files and the manifest list differ")
    latest: dict[Task, PromptFile] = {}
    # Sorted names put the highest version of a task last.
    for name in sorted(manifest):
        prompt = _read_prompt(root, name, manifest[name])
        latest[prompt.task] = prompt
    if set(latest) != set(Task):
        raise PromptError("a task has no prompt")
    for prompt in latest.values():
        if prompt.schema_version != TASK_SCHEMA_VERSIONS[prompt.task]:
            raise PromptError(f"prompt is for another output schema: {prompt.task}")
        placeholder = prompt.status != _REVIEWED or any(m in prompt.body for m in _MARKERS)
        if placeholder and not allow_placeholders:
            raise PlaceholderPromptRefused(f"placeholder prompt: {prompt.task}")
    return PromptRegistry(MappingProxyType(latest))
