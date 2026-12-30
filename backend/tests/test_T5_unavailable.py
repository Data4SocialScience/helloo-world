"""T5-05 and T5-11: provider errors, the unconfigured client, and no fake in the
production code."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.llm.budget import RETRY_CALLS
from app.llm.client import LLMClient
from app.llm.factory import build_client
from app.llm.failures import CallFailed, FailureReason, SafeFailure
from app.llm.prompts import DEFAULT_PROMPTS_DIR, load_prompts
from app.llm.tasks import CALL_TASKS, Call
from app.llm.transport import TransportError, UnconfiguredTransport
from testhooks.fake_llm import Raise, RaiseEcho
from tests.support import BACKEND
from tests.t5_support import (
    client_for,
    fake_for,
    no_network,  # noqa: F401 - autouse fixture
    run,
)

SAFE_FAILURE = dict(
    zip(
        Call,
        (
            SafeFailure.X03,
            SafeFailure.X04,
            SafeFailure.X04,
            SafeFailure.X04,
            SafeFailure.X06,
            SafeFailure.X08,
        ),
        strict=True,
    )
)

ERRORS = [
    TransportError("overloaded", request_id="req-1"),
    ConnectionError("synthetic"),
    OSError("synthetic"),
    TimeoutError("synthetic"),
    RuntimeError("synthetic"),
]


@pytest.mark.parametrize("call", list(Call))
@pytest.mark.parametrize("error", ERRORS, ids=lambda e: type(e).__name__)
def test_T5_05_provider_and_network_errors_are_unavailable(call: Call, error: Exception) -> None:
    fake = fake_for(call)
    for task in CALL_TASKS[call]:
        fake.script(task, Raise(error))
    result = run(client_for(fake), call)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.UNAVAILABLE
    assert result.safe_failure is SAFE_FAILURE[call]
    assert len(fake.requests) == (2 if call in RETRY_CALLS else 1)


def test_T5_05_non_retryable_error_is_not_retried() -> None:
    fake = fake_for(Call.A, safety_assess=Raise(TransportError("bad_key", retryable=False)))
    result = run(client_for(fake), Call.A)
    assert isinstance(result, CallFailed) and result.reason is FailureReason.UNAVAILABLE
    assert len(fake.requests) == 1


def test_T5_05_echoing_exception_is_unavailable() -> None:
    result = run(client_for(fake_for(Call.A, safety_assess=RaiseEcho())), Call.A)
    assert isinstance(result, CallFailed) and result.reason is FailureReason.UNAVAILABLE


@pytest.mark.parametrize("call", list(Call))
@pytest.mark.parametrize("with_prompts", [False, True], ids=["no_prompts", "prompts"])
def test_T5_05_unconfigured_transport_is_unavailable(call: Call, with_prompts: bool) -> None:
    prompts = load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True) if with_prompts else None
    result = run(LLMClient(UnconfiguredTransport(), prompts), call)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.UNAVAILABLE
    assert result.safe_failure is SAFE_FAILURE[call]


@pytest.mark.parametrize("call", list(Call))
def test_T5_11_build_client_without_a_provider_is_unavailable(call: Call) -> None:
    client = build_client()
    assert isinstance(client.transport, UnconfiguredTransport)
    result = run(client, call)
    assert isinstance(result, CallFailed)
    assert result.reason is FailureReason.UNAVAILABLE


def _imported_modules(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("testhooks"):
                names.add(node.value)
    return names


def test_T5_11_app_never_imports_testhooks() -> None:
    files = sorted((BACKEND / "app").rglob("*.py"))
    assert files
    for path in files:
        assert not any(n.split(".")[0] == "testhooks" for n in _imported_modules(path)), path
