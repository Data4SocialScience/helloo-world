import shutil

import pytest

from app.llm.prompts import DEFAULT_PROMPTS_DIR, PlaceholderPromptRefused, PromptError
from app.llm.transport import UnconfiguredTransport
from app.safety.prompt_loader import configured_client


def test_T5_08_11_explicit_policy(tmp_path):
    root = tmp_path / "fixtures"
    with pytest.raises(PromptError):
        configured_client(root, allow_placeholders=True)
    shutil.copytree(DEFAULT_PROMPTS_DIR, root)
    with pytest.raises(PlaceholderPromptRefused):
        configured_client(root, allow_placeholders=False)
    client = configured_client(root, allow_placeholders=True)
    assert client.prompts and isinstance(client.transport, UnconfiguredTransport)
    file = next(root.glob("*/*.md"))
    file.write_bytes(b"changed")
    with pytest.raises(PromptError):
        configured_client(root, allow_placeholders=True)
    file.unlink()
    with pytest.raises(PromptError):
        configured_client(root, allow_placeholders=True)
