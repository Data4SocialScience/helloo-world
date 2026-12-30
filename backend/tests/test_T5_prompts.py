"""T5-08: versioned prompts, the manifest, the placeholder gate and provenance."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from app.llm.client import CallResult
from app.llm.failures import CallFailed
from app.llm.prompts import (
    DEFAULT_PROMPTS_DIR,
    PlaceholderPromptRefused,
    PromptError,
    load_prompts,
)
from app.llm.schemas import TASK_SCHEMA_VERSIONS
from app.llm.tasks import CALL_TASKS, Call, Task
from testhooks.fake_llm import Raw
from tests.support import REPO
from tests.t5_support import (
    client_for,
    fake_for,
    no_network,  # noqa: F401 - autouse fixture
    run,
)

_V2_TASKS = frozenset({Task.CLASSIFY_INTENT, Task.EXTRACT_MOMENT, Task.PROPOSE_TAGS})


def _latest_version(task: Task) -> str:
    if task is Task.EXTRACT_MOMENT:
        return "v003"
    return "v002" if task in _V2_TASKS else "v001"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest(root: Path) -> dict[str, str]:
    files = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["files"]
    assert isinstance(files, dict)
    return files


def _copy(tmp_path: Path) -> Path:
    root = tmp_path / "prompts"
    shutil.copytree(DEFAULT_PROMPTS_DIR, root)
    return root


def _write(root: Path, name: str, content: str) -> None:
    """Write a prompt file and record its hash."""
    path = root / name
    path.write_bytes(content.encode("utf-8"))
    files = _manifest(root)
    files[name] = _sha(path)
    (root / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")


def _reviewed(task: str, version: str, body: str, schema_version: int = 1) -> str:
    return (
        f"---\ntask: {task}\nversion: {version}\n"
        f"schema_version: {schema_version}\nstatus: REVIEWED\n---\n{body}\n"
    )


def test_T5_08_manifest_lists_every_prompt_file_with_its_hash() -> None:
    assert DEFAULT_PROMPTS_DIR == REPO / "prompts"
    files = _manifest(DEFAULT_PROMPTS_DIR)
    on_disk = {
        p.relative_to(DEFAULT_PROMPTS_DIR).as_posix() for p in DEFAULT_PROMPTS_DIR.glob("*/*.md")
    }
    expected_files = {f"{task.value}/v001.md" for task in Task} | {
        f"{task.value}/v002.md" for task in _V2_TASKS
    }
    expected_files |= {"extract_moment/v003.md"}
    assert set(files) == on_disk == expected_files
    for name, digest in files.items():
        assert _sha(DEFAULT_PROMPTS_DIR / name) == digest, name


def test_T5_08_placeholder_prompts_load_when_allowed() -> None:
    registry = load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True)
    for task in Task:
        prompt = registry.get(task)
        ver = _latest_version(task)
        assert (prompt.task, prompt.version, prompt.schema_version) == (
            task,
            ver,
            TASK_SCHEMA_VERSIONS[task],
        )
        assert prompt.status == "PLACEHOLDER_UNREVIEWED"
        assert prompt.sha256 == _sha(DEFAULT_PROMPTS_DIR / task.value / f"{ver}.md")
        assert "[REVIEWER_RULE: " in prompt.body
        assert "status:" not in prompt.body


def test_T5_08_placeholder_prompts_are_refused_when_not_allowed() -> None:
    with pytest.raises(PlaceholderPromptRefused):
        load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=False)


def test_T5_08_reviewed_prompts_load_when_placeholders_are_not_allowed(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    for task in Task:
        ver = _latest_version(task)
        _write(
            root,
            f"{task.value}/{ver}.md",
            _reviewed(task.value, ver, "Format only.", TASK_SCHEMA_VERSIONS[task]),
        )
    assert load_prompts(root, allow_placeholders=False).get(Task.RANK_CARDS).status == "REVIEWED"


@pytest.mark.parametrize(
    "content",
    [
        _reviewed("rank_cards", "v001", "[REVIEWER_RULE: RANKING_RULES]"),
        _reviewed("rank_cards", "v001", "[REVIEWER_COPY: X]"),
        _reviewed("rank_cards", "v001", "[POLICY_COPY: X]"),
        _reviewed("rank_cards", "v001", "Format.").replace("REVIEWED", "DRAFT"),
    ],
    ids=["rule_marker", "copy_marker", "policy_marker", "other_status"],
)
def test_T5_08_one_placeholder_refuses_the_set(tmp_path: Path, content: str) -> None:
    root = _copy(tmp_path)
    for task in Task:
        ver = _latest_version(task)
        _write(
            root,
            f"{task.value}/{ver}.md",
            _reviewed(task.value, ver, "Format only.", TASK_SCHEMA_VERSIONS[task]),
        )
    _write(root, "rank_cards/v001.md", content)
    with pytest.raises(PlaceholderPromptRefused):
        load_prompts(root, allow_placeholders=False)


def test_T5_08_edited_version_is_refused(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    path = root / "rank_cards" / "v001.md"
    path.write_bytes(path.read_bytes() + b"- one more line\n")
    with pytest.raises(PromptError):
        load_prompts(root, allow_placeholders=True)


@pytest.mark.parametrize("damage", ["unlisted", "missing", "wrong_header", "task_absent"])
def test_T5_08_inconsistent_prompt_set_is_refused(tmp_path: Path, damage: str) -> None:
    root = _copy(tmp_path)
    if damage == "unlisted":
        (root / "rank_cards" / "v002.md").write_text("x", encoding="utf-8")
    elif damage == "missing":
        (root / "rank_cards" / "v001.md").unlink()
    elif damage == "wrong_header":
        _write(root, "rank_cards/v001.md", _reviewed("compose_reply", "v001", "Format."))
    else:
        (root / "rank_cards" / "v001.md").unlink()
        files = _manifest(root)
        del files["rank_cards/v001.md"]
        (root / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")
    with pytest.raises(PromptError):
        load_prompts(root, allow_placeholders=True)


def test_T5_08_the_highest_version_is_used(tmp_path: Path) -> None:
    root = _copy(tmp_path)
    _write(root, "rank_cards/v002.md", _reviewed("rank_cards", "v002", "Second."))
    prompt = load_prompts(root, allow_placeholders=True).get(Task.RANK_CARDS)
    assert (prompt.version, prompt.body.strip()) == ("v002", "Second.")


@pytest.mark.parametrize("call", list(Call))
def test_T5_08_provenance_is_on_every_result(call: Call) -> None:
    result = run(client_for(fake_for(call)), call)
    assert isinstance(result, CallResult)
    assert [p.task for p in result.provenance] == list(CALL_TASKS[call])
    for item in result.provenance:
        ver = _latest_version(item.task)
        assert item.prompt_version == ver
        assert item.prompt_sha256 == _sha(DEFAULT_PROMPTS_DIR / item.task.value / f"{ver}.md")
        assert (item.model_id, item.model_version) == ("fake-model", "fake-1")


@pytest.mark.parametrize("call", list(Call))
def test_T5_08_provenance_is_on_every_failure(call: Call) -> None:
    fake = fake_for(call)
    fake.script(CALL_TASKS[call][0], Raw("not json"))
    result = run(client_for(fake), call)
    assert isinstance(result, CallFailed)
    assert [p.task for p in result.provenance] == list(CALL_TASKS[call])
    assert all(
        p.prompt_version == _latest_version(p.task) and p.model_version == "fake-1"
        for p in result.provenance
    )
